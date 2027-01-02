"""Laufkopie: die eine, unveränderliche Fassung eines Programms, die LinuxCNC öffnet (ADR-0026).

Sie liegt im Arbeitsspeicher. LinuxCNC liest sie während des Laufs, und eine stockende Festplatte
hielte sonst die Maschine an.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path, PurePath
from typing import Final, Literal, Protocol

from core.errors import CommandRejectedError, SimulatorRuntimeError, plain_reason
from core.unsafe_code import first_unsafe_line

SourceState = Literal["unchanged", "changed", "deleted"]

_FOLDER: Final = "programs"
_BLOCKED: Final = "blocked"


def _in_a_thread(look: Callable[[], None]) -> None:
    # Hängt die Platte, soll der Service trotzdem enden können.
    threading.Thread(target=look, name="source", daemon=True).start()


_BLANK_LINES_BEFORE_PERCENT: Final = re.compile(rb"((?:[^\S\n]*\n)+)([^\S\n]*%[^\S\n]*)(?=\n|\Z)")


def for_linuxcnc(content: bytes) -> bytes:
    """Stelle ein ``%`` hinter Leerzeilen in die erste Zeile. Alle anderen behalten ihre Nummer.

    LinuxCNC zählt sonst erst ab dem ``%``. Jede Zeile, die es nennt, wäre eine andere.
    """
    match = _BLANK_LINES_BEFORE_PERCENT.match(content)
    if match is None:
        return content
    return match[2] + b"\n" + match[1][:-1] + content[match.end() :]


@dataclass(frozen=True)
class RunCopy:
    """Ein geladenes Programm."""

    name: str
    path: Path
    content: bytes = field(repr=False)
    source: Path
    """Die gespeicherte Datei, aus der die Kopie entstand."""
    loaded_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @cached_property
    def checksum(self) -> str:
        """Kennzeichne die Fassung."""
        return hashlib.sha256(self.content).hexdigest()

    @cached_property
    def total_lines(self) -> int:
        """Zähle die Zeilen so wie LinuxCNC."""
        return max(1, self.content.count(b"\n") + (not self.content.endswith(b"\n")))


class CopyPlace(Protocol):
    """Wo LinuxCNC seine Programme öffnet. An der Maschine gehört der Ordner einem anderen Konto."""

    def put(self, name: str, content: bytes) -> Path:
        """Lege eine Kopie an und nenne ihren Pfad."""

    def forget(self, path: Path) -> None:
        """Entferne sie."""


class CopyFolder:
    """Der Ordner im Arbeitsspeicher, aus dem LinuxCNC seine Programme öffnet (ADR-0033).

    SAFETY: A text with a blocked command goes into a folder of its own, and the machine process
    never starts anything from there. So that does not depend on the service alone, which is the one
    that others can reach.
    """

    def __init__(self, place: Path) -> None:
        self.folder = place / _FOLDER

    def put(self, name: str, content: bytes) -> Path:
        """Lege eine Kopie an."""
        # Nie ein Pfad: Der Name kommt von einem anderen Konto.
        if PurePath(name).name != name or name in {"", ".."}:
            raise ValueError(f"Kein Name eines Programms: {name}")
        is_blocked = first_unsafe_line(content.decode("utf-8", errors="replace")) is not None
        folder = self.folder / _BLOCKED if is_blocked else self.folder
        path = folder / os.urandom(4).hex() / name
        try:
            path.parent.mkdir(parents=True, mode=0o700)
            path.write_bytes(for_linuxcnc(content))
            path.chmod(0o400)
        except OSError:
            self.forget(path)
            raise
        return path

    def forget(self, path: Path) -> None:
        """Entferne eine Kopie samt ihrem Ordner. Was keine ist, bleibt."""
        if may_be_opened(str(path), self.folder) and path.parent != self.folder:
            shutil.rmtree(path.parent, ignore_errors=True)

    def forget_all(self) -> None:
        """Entferne alle. Nach dem Lauf öffnet sie niemand mehr."""
        shutil.rmtree(self.folder, ignore_errors=True)


def may_be_opened(path: str, folder: PurePath) -> bool:
    """Melde, ob LinuxCNC diese Datei öffnen darf: nur eine Laufkopie, nie etwas anderes.

    Nachgesehen wird dabei nicht: Im Takt des Maschinenprozesses wartet niemand auf eine Datei.
    """
    wanted = PurePath(path)
    return wanted.is_relative_to(folder) and wanted != folder and ".." not in wanted.parts


def may_be_started(path: str, folder: PurePath) -> bool:
    """Melde, ob sie auch laufen darf."""
    return may_be_opened(path, folder) and not PurePath(path).is_relative_to(folder / _BLOCKED)


class RunCopies:
    """Legt Laufkopien an. Es gibt immer nur die des geladenen Programms."""

    def __init__(self, place: CopyPlace) -> None:
        self._place = place
        self._paths: set[Path] = set()

    def create(self, name: str, content: bytes, source: Path) -> RunCopy:
        """Lege eine Kopie an. Die bisherige bleibt, bis :meth:`keep_only` sie entfernt."""
        try:
            path = self._place.put(name, content)
        except OSError as error:
            reason = plain_reason(error, "Der Arbeitsspeicher")
            raise CommandRejectedError(
                "internal_error", f"Das Programm lässt sich nicht laden. {reason}"
            ) from error
        except SimulatorRuntimeError as error:
            raise CommandRejectedError(
                "internal_error", f"Das Programm lässt sich nicht laden. {error}"
            ) from error
        self._paths.add(path)
        return RunCopy(name, path, content, source)

    def keep_only(self, copy: RunCopy) -> None:
        """Entferne alle anderen. Erst aufrufen, wenn LinuxCNC diese hier geöffnet hat."""
        for path in self._paths - {copy.path}:
            self._place.forget(path)
        self._paths = {copy.path}

    def remove(self, copy: RunCopy) -> None:
        """Entferne eine Kopie, die LinuxCNC nie geöffnet hat."""
        self._place.forget(copy.path)
        self._paths.discard(copy.path)


class SourceWatch:
    """Vergleicht die gespeicherte Datei mit der Laufkopie, ohne sie jedes Mal zu lesen."""

    def __init__(
        self,
        copy: RunCopy,
        clock: Callable[[], float],
        every_seconds: float = 1.0,
        in_background: Callable[[Callable[[], None]], object] = _in_a_thread,
    ) -> None:
        self._copy = copy
        self._clock = clock
        self._every_seconds = every_seconds
        self._in_background = in_background
        self._looking = False
        self._looked_at = float("-inf")
        self._seen: tuple[int, int, int] | None = None
        self._state: SourceState = "unchanged"

    @property
    def state(self) -> SourceState:
        """Sage, was seit dem Laden aus der Datei geworden ist.

        SAFETY: Asked for every status. A disk that takes its time must not hold up a stop, so this
        never waits for the file and tells what was seen last.
        """
        now = self._clock()
        if not self._looking and now - self._looked_at >= self._every_seconds:
            self._looked_at, self._looking = now, True
            self._in_background(self._look)
        return self._state

    def look_again(self) -> None:
        """Sieh beim nächsten Mal sofort nach, weil der Service die Datei gerade geändert hat."""
        self._looked_at = float("-inf")

    def _look(self) -> None:
        try:
            self._compare(self._copy.source)
        finally:
            self._looking = False

    def _compare(self, source: Path) -> None:
        try:
            found = source.stat()
            seen = (found.st_mtime_ns, found.st_size, found.st_ino)
            if seen != self._seen:
                same = source.read_bytes() == self._copy.content
                self._state, self._seen = ("unchanged" if same else "changed"), seen
        except FileNotFoundError:
            self._state, self._seen = "deleted", None
        except OSError:
            pass  # Gerade nicht lesbar. Der letzte Stand gilt weiter.
