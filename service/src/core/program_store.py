"""Sichere, service-eigene Ablage fuer hochgeladene CNC-Programme.

Die HTTP-Schicht arbeitet ausschliesslich mit :class:`ProgramStore`. Dadurch
bleiben Dateinamenpruefung, UTF-8-Pruefung und atomisches Ersetzen an genau
einer Stelle und der LinuxCNC-Adapter erhaelt nur bereits gepruefte Pfade.
"""

from __future__ import annotations

import os
import re
import stat
import tempfile
import threading
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, Literal

from core.durable import sync_directory
from core.stored_text import is_to_write, readable_version_at, require_seen
from core.unsafe_code import first_unsafe_line

ProgramStoreReason = Literal["invalid_params", "not_found", "program_invalid", "internal_error"]

DEFAULT_PROGRAM_DIRECTORY: Final[Path] = Path.home() / ".xoriancnc" / "programs"
DEFAULT_MAX_PROGRAM_SIZE_BYTES: Final[int] = 1024 * 1024
_PROGRAM_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class ProgramStoreError(RuntimeError):
    """Basisfehler der Programmablage mit HTTP-kompatiblem Grund."""

    def __init__(self, message: str, *, reason: ProgramStoreReason) -> None:
        super().__init__(message)
        self.reason = reason


class InvalidProgramNameError(ProgramStoreError):
    """Der angefragte Programmname ist nicht als sicherer Dateiname nutzbar."""

    def __init__(self, message: str = "Der Programmname ist ungültig.") -> None:
        super().__init__(message, reason="invalid_params")


class InvalidProgramContentError(ProgramStoreError):
    """Der Programmtext ist nicht UTF-8-kodiert oder zu gross."""

    def __init__(self, message: str, version: str | None = None) -> None:
        super().__init__(message, reason="invalid_params")
        self.version = version
        """Die Fassung, falls er schon so in der Ablage liegt. Ohne sie ließe er sich nicht einmal
        löschen."""


class UnsafeProgramError(ProgramStoreError):
    """Der Programmtext schreibt Dateien oder führt Befehle des Rechners aus."""

    def __init__(self, line: int, reason: str) -> None:
        super().__init__(
            f"Diese Zeile ist gesperrt. {reason} Gespeichert ist nichts.", reason="program_invalid"
        )
        self.line = line


class ProgramNotFoundError(ProgramStoreError):
    """Das angefragte Programm existiert nicht in der service-eigenen Ablage."""

    def __init__(self, name: str) -> None:
        super().__init__(f"Das Programm '{name}' wurde nicht gefunden.", reason="not_found")


@dataclass(frozen=True)
class ProgramDescriptor:
    """Metadaten eines gespeicherten Programms gemaess ``program.schema.json``."""

    name: str
    size_bytes: int
    modified_at: str

    def as_document(self) -> dict[str, object]:
        """Forme die Metadaten in das HTTP-JSON-Teildokument um."""
        return {
            "name": self.name,
            "size_bytes": self.size_bytes,
            "modified_at": self.modified_at,
        }


class ProgramStore:
    """Verwalte Programme unter ``~/.xoriancnc/programs`` ohne Pfad-Escapes.

    ``root`` ist vor allem fuer Tests injizierbar. Alle Schreibvorgaenge werden
    in derselben Ablage vorbereitet, geflusht und anschliessend mit
    :func:`os.replace` atomisch veroeffentlicht.
    """

    def __init__(
        self,
        root: Path | None = None,
        *,
        max_size_bytes: int = DEFAULT_MAX_PROGRAM_SIZE_BYTES,
    ) -> None:
        if max_size_bytes <= 0:
            message = "max_size_bytes must be greater than zero."
            raise ValueError(message)
        configured_root = (root or DEFAULT_PROGRAM_DIRECTORY).expanduser()
        self._root = configured_root.resolve()
        self._max_size_bytes = max_size_bytes
        self._writing = threading.Lock()

    @property
    def root(self) -> Path:
        """Gib das kanonische Ablageverzeichnis zurueck."""
        return self._root

    @property
    def max_size_bytes(self) -> int:
        """Gib die maximale Groesse eines einzelnen Programms in Bytes zurueck."""
        return self._max_size_bytes

    def list(self) -> list[ProgramDescriptor]:
        """Liefere alle regulaeren, vertraglich benannten Programme sortiert."""
        root = self._ensure_root()
        descriptors: list[ProgramDescriptor] = []
        with os.scandir(root) as entries:
            for entry in entries:
                if not _PROGRAM_NAME_PATTERN.fullmatch(entry.name):
                    continue
                try:
                    entry_stat = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    # Ein paralleles delete darf eine Auflistung nicht scheitern lassen.
                    continue
                if not stat.S_ISREG(entry_stat.st_mode):
                    continue
                descriptors.append(_descriptor_from_stat(entry.name, entry_stat))
        return sorted(descriptors, key=lambda descriptor: descriptor.name)

    def put(self, name: str, text: str | bytes, seen: str | None = None) -> ProgramDescriptor:
        """Speichere ``text`` nach allen Prüfungen atomisch ab. Darf im Thread laufen.

        ``seen`` ist die Fassung, die er ersetzen soll. Ohne sie legt er nur an (ADR-0044).
        """
        data = self._validated_content(text)
        # SAFETY: Preview, start and MDI refuse such lines, too. What is never stored cannot find a
        # way around them one day.
        unsafe = first_unsafe_line(data.decode("utf-8"))
        if unsafe is not None:
            raise UnsafeProgramError(*unsafe)
        root = self._ensure_root()
        target = self._target_for_name(name)
        self._reject_unsafe_existing_target(target)
        with self._writing:
            if is_to_write(name, target, data.decode("utf-8"), seen):
                self._write(root, target, data)
        return self._describe(target)

    @staticmethod
    def _write(root: Path, target: Path, data: bytes) -> None:
        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{target.name}.",
            suffix=".tmp",
            dir=root,
            text=False,
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(file_descriptor, "wb", closefd=True) as temporary_file:
                os.fchmod(temporary_file.fileno(), 0o600)
                temporary_file.write(data)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, target)
            with suppress(OSError):
                sync_directory(root)
        except OSError as error:
            message = "Das Programm konnte nicht sicher gespeichert werden."
            raise ProgramStoreError(message, reason="internal_error") from error
        finally:
            temporary_path.unlink(missing_ok=True)

    @staticmethod
    def _describe(target: Path) -> ProgramDescriptor:
        try:
            target_stat = target.stat(follow_symlinks=False)
        except FileNotFoundError as error:
            message = "Das gespeicherte Programm ist nicht mehr verfügbar."
            raise ProgramStoreError(message, reason="internal_error") from error
        if not stat.S_ISREG(target_stat.st_mode):
            message = "Das gespeicherte Programm ist keine reguläre Datei."
            raise ProgramStoreError(message, reason="internal_error")
        return _descriptor_from_stat(target.name, target_stat)

    def read(self, name: str) -> str:
        """Lies einen gespeicherten Programmtext als strikt dekodiertes UTF-8."""
        target = self.path_for(name)
        try:
            file_descriptor = _open_regular_readonly(target)
        except FileNotFoundError as error:
            raise ProgramNotFoundError(name) from error
        except OSError as error:
            message = "Das Programm konnte nicht sicher gelesen werden."
            raise InvalidProgramNameError(message) from error

        try:
            with os.fdopen(file_descriptor, "rb", closefd=True) as program_file:
                data = program_file.read(self._max_size_bytes + 1)
        except OSError as error:
            message = "Das Programm konnte nicht gelesen werden."
            raise ProgramStoreError(message, reason="internal_error") from error
        if len(data) > self._max_size_bytes:
            message = "Das gespeicherte Programm überschreitet die erlaubte Größe."
            raise InvalidProgramContentError(message, readable_version_at(target))
        try:
            decoded = data.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            message = "Das gespeicherte Programm ist nicht gültig als UTF-8 kodiert."
            raise InvalidProgramContentError(message, readable_version_at(target)) from error
        if "\x00" in decoded:
            message = "Das gespeicherte Programm enthält ein Null-Byte."
            raise InvalidProgramContentError(message, readable_version_at(target))
        return decoded

    def path_for(self, name: str) -> Path:
        """Gib einen vorhandenen, regulaeren und nicht verlinkten Programmpfad aus."""
        self._ensure_root()
        target = self._target_for_name(name)
        try:
            target_stat = target.stat(follow_symlinks=False)
        except FileNotFoundError as error:
            raise ProgramNotFoundError(name) from error
        if not stat.S_ISREG(target_stat.st_mode):
            message = "Der Programmname verweist nicht auf eine reguläre Datei."
            raise InvalidProgramNameError(message)
        self._assert_within_root(target)
        return target

    def delete(self, name: str, seen: str | None = None) -> None:
        """Lösche genau ein gespeichertes Programm, niemals ein Verzeichnisziel, und nur in der
        Fassung, die jemand gesehen hat (ADR-0044).
        """
        target = self.path_for(name)
        try:
            with self._writing:
                require_seen(name, target, seen)
                target.unlink()
            with suppress(OSError):
                sync_directory(self._root)
        except FileNotFoundError as error:
            raise ProgramNotFoundError(name) from error
        except OSError as error:
            message = "Das Programm konnte nicht gelöscht werden."
            raise ProgramStoreError(message, reason="internal_error") from error

    def _ensure_root(self) -> Path:
        try:
            self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as error:
            message = "Die Programmablage konnte nicht erstellt werden."
            raise ProgramStoreError(message, reason="internal_error") from error
        if not self._root.is_dir():
            message = "Die Programmablage ist kein Verzeichnis."
            raise ProgramStoreError(message, reason="internal_error")
        return self._root

    @staticmethod
    def check_name(name: str) -> None:
        """Lehne einen unzulässigen Programmnamen ab, ob es das Programm gibt oder nicht."""
        if not isinstance(name, str) or not _PROGRAM_NAME_PATTERN.fullmatch(name):
            raise InvalidProgramNameError()

    def _target_for_name(self, name: str) -> Path:
        self.check_name(name)
        target = self._root / name
        self._assert_within_root(target)
        return target

    def _assert_within_root(self, target: Path) -> None:
        """Weise Links und alle Aufloesungen ausserhalb der Ablage ab."""
        if target.parent != self._root:
            raise InvalidProgramNameError()
        try:
            target.resolve(strict=False).relative_to(self._root)
        except ValueError as error:
            message = "Der Programmname darf die Programmablage nicht verlassen."
            raise InvalidProgramNameError(message) from error
        if target.is_symlink():
            message = "Symbolische Links sind in der Programmablage nicht zulässig."
            raise InvalidProgramNameError(message)

    def _reject_unsafe_existing_target(self, target: Path) -> None:
        """Verhindere, dass ein Upload einer Link-Datei eine Bedeutung gibt."""
        if target.exists() or target.is_symlink():
            self._assert_within_root(target)
            try:
                target_stat = target.stat(follow_symlinks=False)
            except FileNotFoundError:
                return
            if not stat.S_ISREG(target_stat.st_mode):
                message = "Der Programmname verweist nicht auf eine reguläre Datei."
                raise InvalidProgramNameError(message)

    def _validated_content(self, text: str | bytes) -> bytes:
        if isinstance(text, str):
            data = text.encode("utf-8")
        elif isinstance(text, bytes):
            try:
                text.decode("utf-8", errors="strict")
            except UnicodeDecodeError as error:
                message = "Der Programmtext muss UTF-8-kodiert sein."
                raise InvalidProgramContentError(message) from error
            data = text
        else:
            message = "Der Programmtext muss Text oder UTF-8-Bytes enthalten."
            raise InvalidProgramContentError(message)
        if len(data) > self._max_size_bytes:
            message = f"Der Programmtext darf höchstens {self._max_size_bytes} Bytes enthalten."
            raise InvalidProgramContentError(message)
        if b"\x00" in data:
            message = "Der Programmtext darf keine Null-Bytes enthalten."
            raise InvalidProgramContentError(message)
        return data


def _descriptor_from_stat(name: str, file_stat: os.stat_result) -> ProgramDescriptor:
    return ProgramDescriptor(
        name=name,
        size_bytes=file_stat.st_size,
        modified_at=_utc_timestamp(file_stat.st_mtime),
    )


def _utc_timestamp(timestamp: float) -> str:
    return (
        datetime.fromtimestamp(timestamp, tz=UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _open_regular_readonly(path: Path) -> int:
    flags = os.O_RDONLY
    no_follow = getattr(os, "O_NOFOLLOW", 0)
    file_descriptor = os.open(path, flags | no_follow)
    file_stat = os.fstat(file_descriptor)
    if stat.S_ISREG(file_stat.st_mode):
        return file_descriptor
    os.close(file_descriptor)
    message = "Der Programmname verweist nicht auf eine reguläre Datei."
    raise InvalidProgramNameError(message)
