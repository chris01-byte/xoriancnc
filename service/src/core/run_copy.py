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
from pathlib import Path
from typing import Final, Literal

from core.errors import CommandRejectedError

SourceState = Literal["unchanged", "changed", "deleted"]

_FOLDER = "programs"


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


class RunCopies:
    """Legt Laufkopien an. Es gibt immer nur die des geladenen Programms."""

    def __init__(self, place: Callable[[], Path]) -> None:
        """``place`` nennt den Ordner, in dem auch LinuxCNC seine Dateien hat."""
        self._place = place

    def create(self, name: str, content: bytes, source: Path) -> RunCopy:
        """Lege eine Kopie an. Die bisherige bleibt, bis :meth:`keep_only` sie entfernt."""
        copy = RunCopy(name, self._folder / os.urandom(4).hex() / name, content, source)
        try:
            copy.path.parent.mkdir(parents=True, mode=0o700)
            copy.path.write_bytes(for_linuxcnc(content))
            copy.path.chmod(0o400)
        except OSError as error:
            self.remove(copy)
            raise CommandRejectedError(
                "internal_error",
                f"Das Programm passt nicht in den Arbeitsspeicher ({error.strerror}).",
            ) from error
        return copy

    def keep_only(self, copy: RunCopy) -> None:
        """Entferne alle anderen. Erst aufrufen, wenn LinuxCNC diese hier geöffnet hat."""
        for folder in self._folder.glob("*"):
            if folder != copy.path.parent:
                shutil.rmtree(folder, ignore_errors=True)

    def remove(self, copy: RunCopy) -> None:
        """Entferne eine Kopie, die LinuxCNC nie geöffnet hat."""
        shutil.rmtree(copy.path.parent, ignore_errors=True)

    @property
    def _folder(self) -> Path:
        return self._place() / _FOLDER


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
