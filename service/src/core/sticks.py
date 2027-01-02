"""USB-Sticks am Rechner der Maschine (ADR-0033).

Die Dateiauswahl eines Browsers läge dort über „Stopp“. Deshalb liest und schreibt der Service. Das
Einhängen übernimmt das System, siehe ``deploy/system``.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import IO, Final

from core.backup import SUFFIX
from core.durable import sync_directory
from core.errors import SimulatorRuntimeError, plain_reason
from core.state_machine import RejectionReason

STICKS: Final = Path("/run/xoriancnc-usb")
"""Je Stick ein Ordner, daneben eine Datei ``….label`` mit seinem Namen."""
PROGRAM_SUFFIXES: Final = (".ngc", ".nc", ".cnc", ".tap", ".gcode", ".txt")

_STICK: Final = re.compile(r"[a-z0-9]{1,32}")
_NAME: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_MOST_FILES: Final = 2000
_MOST_ENTRIES: Final = 20_000
_DEEPEST: Final = 4


class StickError(SimulatorRuntimeError):
    """Der Stick lässt sich nicht lesen oder beschreiben."""

    def __init__(self, message: str, reason: RejectionReason = "internal_error") -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class StickFile:
    """Eine Datei darauf."""

    path: str
    size_bytes: int
    modified_at: datetime

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``stick.schema.json``."""
        return {
            "path": self.path,
            "size_bytes": self.size_bytes,
            "modified_at": self.modified_at.isoformat(timespec="seconds"),
        }


class Sticks:
    """Alle Sticks, die gerade stecken."""

    def __init__(
        self, folder: Path = STICKS, is_mounted: Callable[[Path], bool] = os.path.ismount
    ) -> None:
        self._folder = folder
        self._is_mounted = is_mounted

    def documents(self) -> list[dict[str, object]]:
        """Liefere je Stick die Form aus ``stick.schema.json``. Kann auf den Stick warten."""
        found = []
        for place in self._places():
            with suppress(OSError):  # Gerade eben herausgezogen.
                files, is_complete = _files_on(place)
                space = os.statvfs(place)
                found.append(
                    {
                        "id": place.name,
                        "label": self._label_of(place),
                        "free_bytes": space.f_bavail * space.f_frsize,
                        "is_writable": os.access(place, os.W_OK),
                        "files": [file.as_document() for file in files],
                        "is_complete": is_complete,
                    }
                )
        return found

    def find(self, stick: str, path: str) -> Path:
        """Nenne den Ort einer Datei. Es gibt nur, was auch die Liste zeigt.

        SAFETY: The name comes from a browser. It never leads anywhere else on this computer, and a
        link on the stick does not either.
        """
        place = self._place_of(stick)
        wanted = PurePosixPath(path)
        file = place / wanted
        if wanted.is_absolute() or ".." in wanted.parts or not _is_wanted(wanted.name):
            raise StickError("Diese Datei gibt es auf dem Stick nicht.", "not_found")
        if file.resolve() != file or not file.is_file():
            raise StickError("Diese Datei gibt es auf dem Stick nicht.", "not_found")
        return file

    def write(self, stick: str, name: str, source: IO[bytes]) -> StickFile:
        """Schreibe eine Datei ganz oben auf den Stick und lies sie noch einmal.

        Erst dann steht sie wirklich darauf, und der Stick darf heraus. Das dauert, also nie in der
        Ereignisschleife.
        """
        place = self._place_of(stick)
        if not _NAME.fullmatch(name):
            raise StickError("Dieser Name geht auf dem Stick nicht.", "invalid_params")
        target, half = place / name, place / f".{name}.teil"
        digest = hashlib.sha256()
        try:
            with half.open("wb") as file:
                while part := source.read(1024 * 1024):
                    digest.update(part)
                    file.write(part)
                file.flush()
                os.fsync(file.fileno())
                os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            if _digest_of(half) != digest.hexdigest():
                raise StickError("Der Stick gibt etwas anderes zurück, als geschrieben wurde.")
            if target.exists() and _digest_of(target) != digest.hexdigest():
                raise StickError(
                    f"Auf dem Stick steht schon eine andere Datei „{name}“.", "text_outdated"
                )
            half.replace(target)
            with suppress(OSError):
                sync_directory(place)
            return _described(target, place)
        except OSError as error:
            raise StickError(
                f"Auf den Stick lässt sich nicht schreiben. {plain_reason(error, 'Der Stick')}"
            ) from error
        finally:
            with suppress(OSError):
                half.unlink(missing_ok=True)

    def _places(self) -> list[Path]:
        with suppress(OSError):
            return sorted(
                place
                for place in self._folder.iterdir()
                if _STICK.fullmatch(place.name) and self._is_mounted(place)
            )
        return []

    def _place_of(self, stick: str) -> Path:
        place = next((place for place in self._places() if place.name == stick), None)
        if place is None:
            raise StickError("Dieser Stick steckt nicht mehr.", "not_found")
        return place

    def _label_of(self, place: Path) -> str:
        with suppress(OSError):
            text = place.with_name(f"{place.name}.label").read_text("utf-8", errors="replace")
            return text.strip()[:64] or place.name
        return place.name


def _files_on(place: Path) -> tuple[list[StickFile], bool]:
    """Suche, was die Oberfläche gebrauchen kann, das Neueste zuerst."""
    found: list[StickFile] = []
    for count, file in enumerate(_walk(place, _DEEPEST)):
        if count >= _MOST_ENTRIES or len(found) >= _MOST_FILES:
            return _newest_first(found), False
        if file is not None and _is_wanted(file.name):
            with suppress(OSError):
                found.append(_described(file, place))
    return _newest_first(found), True


def _newest_first(files: list[StickFile]) -> list[StickFile]:
    return sorted(files, key=lambda file: file.modified_at, reverse=True)


def _walk(folder: Path, depth: int) -> Iterator[Path | None]:
    """Gehe alle Ordner durch, ohne einem Verweis zu folgen. ``None`` steht für alles andere."""
    with os.scandir(folder) as entries:
        for entry in entries:
            is_hidden = entry.name.startswith((".", "$")) or entry.name.startswith("System Volume")
            if is_hidden or entry.is_symlink():
                yield None
            elif entry.is_file(follow_symlinks=False):
                yield Path(entry.path)
            elif depth > 1 and entry.is_dir(follow_symlinks=False):
                with suppress(OSError):
                    yield from _walk(Path(entry.path), depth - 1)


def _is_wanted(name: str) -> bool:
    return name.lower().endswith((*PROGRAM_SUFFIXES, SUFFIX))


def _described(file: Path, place: Path) -> StickFile:
    status = file.stat()
    return StickFile(
        file.relative_to(place).as_posix(),
        status.st_size,
        datetime.fromtimestamp(status.st_mtime, UTC),
    )


def _digest_of(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()
