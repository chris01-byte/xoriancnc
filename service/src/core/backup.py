"""Sicherung und Zurückspielen aller Daten, die jemand eingerichtet hat (ADR-0033).

Zurückgespielt wird in zwei Schritten. Zuerst kommt die Sicherung ganz in einen Ordner neben den
Daten und wird dort geprüft. Getauscht wird erst, wenn der Service das nächste Mal startet, bevor er
irgendetwas davon öffnet. Fällt dabei der Strom aus, geht es beim nächsten Start weiter.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import tarfile
import uuid
import zlib
from collections.abc import Iterator, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import IO, Any, Final, Literal

from core.configuration import PARAMETER_FILE_NAME
from core.custom_hal import CUSTOM_HAL_FILE
from core.durable import sync_directory
from core.errors import SimulatorRuntimeError, plain_reason
from core.machine_data import NOTES_FILE_NAME
from core.machine_notes import Notes
from core.parameter_file import folder_in_memory
from core.state_machine import COORDINATE_SYSTEMS, RejectionReason
from core.tool_table import DEFAULT_TOOL_TABLE_FILENAME

DATA_FORMAT: Final = 1
"""Aufbau der Daten. Wer etwas so ändert, dass eine ältere Version es nicht mehr lesen kann, zählt
hier weiter. Danach geht ein Rückweg nur noch mit den Daten von damals."""
KIND: Final = "xoriancnc-backup"
SUFFIX: Final = ".xoriancnc.tar.gz"
LARGEST_BYTES: Final = 256 * 1024 * 1024

_REPLACED: Final = ("machines", "profiles", "programs")
_LOG: Final = "log"
_MANIFEST: Final = "manifest.json"
_CUSTOM_HAL: Final = "etc/custom.hal"
# Nur halb geschrieben, oder gilt nur, solange die Steuerung läuft.
_PASSING: Final = re.compile(r".*\.(?:saving|new|tmp|open)|\..*\.tmp")
_LARGEST_UNPACKED_BYTES: Final = 2 * 1024 * 1024 * 1024
_MOST_ENTRIES: Final = 100_000

_STAGE: Final = "restore"
_DATA: Final = "data"
_BEFORE: Final = "before"
_PLAN: Final = "plan.json"
_DECIDED: Final = "decided.json"
_BACKUPS: Final = "backups"
_KEEPS: Final = 5

_ORIGIN_OF_G54: Final = 5221
_NUMBERS_PER_SYSTEM: Final = 20

Proofs = Literal["kept", "taken_over", "missing"]


class BackupError(SimulatorRuntimeError):
    """Diese Sicherung lässt sich nicht schreiben, lesen oder zurückspielen."""

    def __init__(self, message: str, reason: RejectionReason = "invalid_params") -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class Origin:
    """Woher eine Sicherung stammt."""

    release: str
    machine: str
    active_profile: str | None


@dataclass(frozen=True)
class Change:
    """Was sich in einem Bereich ändert."""

    area: Literal["profiles", "zero_points", "tools", "programs"]
    new: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()
    gone: tuple[str, ...] = ()

    @classmethod
    def between(
        cls,
        area: Literal["profiles", "zero_points", "tools", "programs"],
        now: Mapping[str, object],
        then: Mapping[str, object],
    ) -> Change:
        """Vergleiche zwei Stände."""
        return cls(
            area,
            tuple(name for name in then if name not in now),
            tuple(name for name in then if name in now and now[name] != then[name]),
            tuple(name for name in now if name not in then),
        )

    def __bool__(self) -> bool:
        return bool(self.new or self.changed or self.gone)


@dataclass(frozen=True)
class Restoration:
    """Eine geprüfte Sicherung, die neben den jetzigen Daten liegt."""

    created_at: str
    release: str
    machine: str
    active_before: str | None
    active_after: str | None
    is_this_machine: bool
    changes: tuple[Change, ...]
    proofs: Proofs
    has_other_hal_lines: bool
    basis: str
    """Prüfsumme der jetzigen Daten. Ändert sich daran etwas, stimmt der Vergleich nicht mehr."""
    plan_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def as_document(self) -> dict[str, object]:
        """Liefere die Form ``restore_plan`` aus ``backup.schema.json``."""
        return {
            "v": 1,
            "plan_id": self.plan_id,
            "created_at": self.created_at,
            "release": self.release,
            "machine": self.machine,
            "is_this_machine": self.is_this_machine,
            "active_profile": {"before": self.active_before, "after": self.active_after},
            "changes": [
                {
                    "area": change.area,
                    "new": list(change.new),
                    "changed": list(change.changed),
                    "gone": list(change.gone),
                }
                for change in self.changes
            ],
            "proofs": self.proofs,
            "has_other_hal_lines": self.has_other_hal_lines,
        }


def backup_name(machine: str, at: datetime | None = None) -> str:
    """Nenne eine Datei so, dass man sie in einem Jahr noch zuordnen kann."""
    readable = re.sub(r"[^A-Za-z0-9]+", "-", machine.translate(_SPELLED_OUT)).strip("-")
    time = (at or datetime.now()).strftime("%Y-%m-%d-%H%M%S")
    return f"{readable[:40] or 'maschine'}-{time}{SUFFIX}"


_SPELLED_OUT: Final = str.maketrans(
    {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"}
)


# ---- Sichern -------------------------------------------------------------------------------------


def write_backup(
    root: Path, target: IO[bytes], origin: Origin, custom_hal: Path = CUSTOM_HAL_FILE
) -> None:
    """Schreibe alles unter ``root`` nach ``target``, was jemand eingerichtet hat.

    Jede Datei ersetzt der Service immer als Ganzes. Deshalb geht das auch, während er arbeitet.
    """
    digests: dict[str, str] = {}
    with tarfile.open(fileobj=target, mode="w:gz", format=tarfile.PAX_FORMAT) as archive:
        for path in _files_in(root):
            name = path.relative_to(root).as_posix()
            with suppress(FileNotFoundError):  # Gerade eben gelöscht.
                digests[name] = _add(archive, path, name)
        with suppress(OSError):
            digests[_CUSTOM_HAL] = _add(archive, custom_hal, _CUSTOM_HAL)
        manifest = {
            "v": 1,
            "kind": KIND,
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "data_format": DATA_FORMAT,
            "release": origin.release,
            "machine": origin.machine,
            "active_profile": origin.active_profile,
            "files": digests,
        }
        text = json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8")
        entry = tarfile.TarInfo(_MANIFEST)
        entry.size = len(text)
        archive.addfile(entry, io.BytesIO(text))


def _files_in(root: Path) -> Iterator[Path]:
    for area in (*_REPLACED, _LOG):
        for path in sorted((root / area).rglob("*")):
            is_link = path.is_symlink()
            if (is_link or path.is_file()) and not _PASSING.fullmatch(path.name):
                yield path


def _add(archive: tarfile.TarFile, path: Path, name: str) -> str:
    """Nimm eine Datei auf und nenne ihre Prüfsumme."""
    entry = tarfile.TarInfo(name)
    if path.is_symlink():
        # Eine Maschine, die jemand umbenannt hat, ist ein Verweis auf ihren Ordner (ADR-0030).
        entry.type, entry.linkname = tarfile.SYMTYPE, os.readlink(path)
        archive.addfile(entry)
        return _digest_of_link(entry.linkname)
    with path.open("rb") as file:
        found = os.fstat(file.fileno())
        # Das Protokoll wächst dabei weiter. Es zählt, was jetzt darin steht.
        entry.size, entry.mtime, entry.mode = found.st_size, int(found.st_mtime), 0o600
        reader = _Hashing(file, found.st_size)
        archive.addfile(entry, reader)
        return reader.digest


class _Hashing:
    """Liest genau so viele Byte wie verlangt und bildet dabei die Prüfsumme."""

    def __init__(self, file: IO[bytes], size: int) -> None:
        self._file, self._left, self._sum = file, size, hashlib.sha256()

    def read(self, size: int = -1) -> bytes:
        part = self._file.read(self._left if size < 0 else min(size, self._left))
        self._left -= len(part)
        self._sum.update(part)
        return part

    @property
    def digest(self) -> str:
        return self._sum.hexdigest()


def _digest_of_link(target: str) -> str:
    return hashlib.sha256(f"-> {target}".encode()).hexdigest()


def keep_backup(root: Path, origin: Origin) -> Path:
    """Sichere den jetzigen Stand in den eigenen Ordner, bevor ihn jemand ersetzt."""
    folder = root / _BACKUPS
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / backup_name(f"{origin.machine} vor dem Zurückspielen")
    with path.open("wb") as file:
        write_backup(root, file, origin)
        file.flush()
        os.fsync(file.fileno())
    sync_directory(folder)
    for old in sorted(folder.glob(f"*{SUFFIX}"), key=lambda file: file.stat().st_mtime)[:-_KEEPS]:
        old.unlink(missing_ok=True)
    return path


# ---- Prüfen und vergleichen ----------------------------------------------------------------------


def unpack(
    source: IO[bytes],
    root: Path,
    active_profile: str | None,
    machine_folder: str | None = None,
    custom_hal: Path = CUSTOM_HAL_FILE,
) -> Restoration:
    """Prüfe eine Sicherung ganz und lege sie neben die jetzigen Daten. Geändert ist noch nichts.

    ``machine_folder`` ist der Name des Ordners der Maschine, die gerade gilt.
    """
    stage = root / _STAGE
    shutil.rmtree(stage, ignore_errors=True)
    data = stage / _DATA
    try:
        for area in (*_REPLACED, _LOG):
            (data / area).mkdir(mode=0o700, parents=True)
        manifest = _unpack_into(source, data)
        proofs = _settle_proofs(root, data)
        restoration = Restoration(
            created_at=str(manifest["created_at"]),
            release=str(manifest["release"]),
            machine=str(manifest["machine"]),
            active_before=active_profile,
            active_after=manifest["active_profile"],
            is_this_machine=machine_folder is not None
            and os.path.lexists(data / "machines" / machine_folder),
            changes=tuple(filter(None, _changes(root, data, machine_folder))),
            proofs=proofs,
            has_other_hal_lines=_text_of(data.parent / _CUSTOM_HAL) != _text_of(custom_hal),
            basis=fingerprint(root),
        )
        plan = {"plan_id": restoration.plan_id, "basis": restoration.basis}
        plan |= {"created_at": restoration.created_at}
        (stage / _PLAN).write_text(json.dumps(plan), encoding="utf-8")
        return restoration
    except BackupError:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    except (OSError, tarfile.TarError, EOFError, zlib.error, ValueError, KeyError) as error:
        shutil.rmtree(stage, ignore_errors=True)
        if isinstance(error, OSError) and error.errno is not None:
            raise BackupError(
                f"Die Sicherung lässt sich nicht auspacken. {plain_reason(error)}",
                "internal_error",
            ) from error
        raise BackupError("Das ist keine vollständige Sicherung von XorianCNC.") from error


def fingerprint(root: Path) -> str:
    """Kennzeichne alles, was ein Zurückspielen ersetzen würde."""
    digest = hashlib.sha256()
    for area in _REPLACED:
        for name, content in _contents_of(root / area).items():
            digest.update(f"{area}/{name}\0{content}\0".encode())
    return digest.hexdigest()


def _unpack_into(source: IO[bytes], data: Path) -> Mapping[str, Any]:
    """Packe aus und prüfe dabei jeden Eintrag.

    SAFETY: The file comes from outside. Nothing in it may lead out of this folder, and nothing
    counts unless the list at the end names it.
    """
    digests: dict[str, str] = {}
    manifest: Mapping[str, Any] | None = None
    size = 0
    with tarfile.open(fileobj=source, mode="r|gz") as archive:
        for count, entry in enumerate(archive):
            size += max(entry.size, 0)
            if count > _MOST_ENTRIES or size > _LARGEST_UNPACKED_BYTES:
                raise BackupError("Die Sicherung ist zu groß.")
            if manifest is not None:
                raise BackupError("Hinter dem Verzeichnis der Sicherung steht noch etwas.")
            if entry.name == _MANIFEST:
                manifest = _manifest_in(archive.extractfile(entry))
                continue
            if entry.name in digests:
                raise BackupError(f"„{entry.name}“ steht zweimal in der Sicherung.")
            digests[entry.name] = _unpack_entry(archive, entry, data)
    if manifest is None:
        raise BackupError(
            "Die Sicherung ist nicht vollständig. Vielleicht kam der Stick zu früh heraus."
        )
    if digests != manifest["files"]:
        raise BackupError("Die Sicherung ist beschädigt: Die Prüfsummen passen nicht.")
    return manifest


def _manifest_in(file: IO[bytes] | None) -> Mapping[str, Any]:
    document = json.loads(file.read()) if file is not None else {}
    if document.get("kind") != KIND:
        raise BackupError("Das ist keine Sicherung von XorianCNC.")
    if document["data_format"] > DATA_FORMAT:
        raise BackupError(
            f"Die Sicherung stammt aus einer neueren Version ({document['release']}). Zuerst "
            "XorianCNC aktualisieren.",
            "not_available",
        )
    return dict(document)


def _unpack_entry(archive: tarfile.TarFile, entry: tarfile.TarInfo, data: Path) -> str:
    name = PurePosixPath(entry.name)
    is_known = name.parts[:1] and name.parts[0] in {*_REPLACED, _LOG} and len(name.parts) > 1
    if not is_known and entry.name != _CUSTOM_HAL:
        raise BackupError(f"„{entry.name}“ gehört nicht in eine Sicherung.")
    if ".." in name.parts or name.is_absolute() or str(name) != entry.name:
        raise BackupError(f"„{entry.name}“ führt aus der Sicherung hinaus.")
    target = (data.parent if entry.name == _CUSTOM_HAL else data) / name
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if entry.issym():
        link = PurePosixPath(entry.linkname)
        if len(name.parts) != 2 or name.parts[0] != "machines" or len(link.parts) != 1:
            raise BackupError(f"Der Verweis „{entry.name}“ führt aus der Sicherung hinaus.")
        if link.name in {"", "..", "."}:
            raise BackupError(f"Der Verweis „{entry.name}“ führt aus der Sicherung hinaus.")
        target.symlink_to(link.name)
        return _digest_of_link(entry.linkname)
    content = archive.extractfile(entry) if entry.isreg() else None
    if content is None:
        raise BackupError(f"„{entry.name}“ ist keine Datei.")
    digest = hashlib.sha256()
    # Ein Verweis davor darf nicht bestimmen, wohin geschrieben wird.
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as file:
        while part := content.read(1024 * 1024):
            digest.update(part)
            file.write(part)
    return digest.hexdigest()


def _settle_proofs(root: Path, data: Path) -> Proofs:
    """Bereite die Notizen zu jeder Maschine vor und sage, welche Nachweise danach gelten.

    SAFETY: A proof says how this machine is wired, not how it was when somebody saved the data. So
    the proofs of today stay, and another machine never gets any from a file. Only on a computer
    without any, for example a new one after the old has broken, those of the backup count.
    """
    here = {
        folder.name: notes
        for folder in _machines_in(root)
        if (notes := _notes_in(folder)) is not None and (notes.proofs or notes.corrections)
    }
    result: Proofs = "kept" if here else "taken_over"
    for folder in _machines_in(data):
        notes = _notes_in(folder)
        if notes is None:
            continue  # Ohne lesbare Notiz fragt der Startdialog ohnehin nach allem.
        today = here.get(folder.name)
        if today is not None:
            notes = replace(notes, proofs=today.proofs, corrections=today.corrections)
        elif here and (notes.proofs or notes.corrections):
            notes, result = replace(notes, proofs={}, corrections={}), "missing"
        (folder / NOTES_FILE_NAME).write_bytes(replace(notes, is_restored=True).as_text())
    return result


def _machines_in(root: Path) -> list[Path]:
    folder = root / "machines"
    found = folder.iterdir() if folder.is_dir() else ()
    return sorted(path for path in found if path.is_dir() and not path.is_symlink())


def _notes_in(folder: Path) -> Notes | None:
    with suppress(OSError):
        return Notes.from_text((folder / NOTES_FILE_NAME).read_bytes())
    return None


def _contents_of(folder: Path) -> dict[str, str]:
    """Nenne je Datei ihre Prüfsumme."""
    found = {}
    for path in sorted(folder.rglob("*")) if folder.is_dir() else ():
        if _PASSING.fullmatch(path.name):
            continue
        with suppress(OSError):
            name = path.relative_to(folder).as_posix()
            if path.is_symlink():
                found[name] = _digest_of_link(os.readlink(path))
            elif path.is_file():
                found[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def _changes(root: Path, data: Path, machine: str | None) -> Iterator[Change]:
    """Vergleiche, was jetzt da ist, mit dem, was in der Sicherung steht."""
    for area, suffix in (("profiles", ".toml"), ("programs", "")):
        now, then = (
            {
                name.removesuffix(suffix): digest
                for name, digest in _contents_of(place / area).items()
                if not name.startswith(".")
            }
            for place in (root, data)
        )
        yield Change.between(area, now, then)
    for kind, look in (("zero_points", _zero_points_in), ("tools", _tools_in)):
        now, then = (
            {
                f"{name}{_called(folder.name, machine)}": value
                for folder in _machines_in(place)
                for name, value in look(folder).items()
            }
            for place in (root, data)
        )
        yield Change.between(kind, now, then)


def _called(folder: str, machine: str | None) -> str:
    """Nenne die Maschine nur, wenn es nicht die ist, die gerade gilt."""
    return "" if folder == machine else f" ({folder.rpartition('-')[0] or folder})"


def _zero_points_in(folder: Path) -> dict[str, object]:
    """Nenne je Nullpunktsystem, in dem etwas anderes als 0 steht, seine Werte."""
    values = {}
    for line in (_text_of(folder / PARAMETER_FILE_NAME) or b"").split(b"\n"):
        number, _, value = line.partition(b"\t")
        with suppress(ValueError):
            values[int(number)] = round(float(value), 3)
    found: dict[str, object] = {}
    for place, system in enumerate(COORDINATE_SYSTEMS):
        first = _ORIGIN_OF_G54 + _NUMBERS_PER_SYSTEM * place
        origin = [values.get(number, 0.0) for number in range(first, first + 10)]
        if any(origin):
            found[system.upper()] = origin
    return found


def _tools_in(folder: Path) -> dict[str, object]:
    with suppress(ValueError, KeyError, TypeError):
        document = json.loads(_text_of(folder / DEFAULT_TOOL_TABLE_FILENAME) or b"{}")
        return {f"T{tool['tool']}": tool for tool in document.get("tools", ())}
    return {}


def _text_of(path: Path) -> bytes | None:
    with suppress(OSError):
        return path.read_bytes()
    return None


# ---- Zurückspielen -------------------------------------------------------------------------------


def decide(root: Path, origin: Origin, plan_id: str | None = None) -> Path:
    """Sichere den jetzigen Stand und lege fest, dass der nächste Start die Daten tauscht.

    ``plan_id`` nennt, was geprüft und gezeigt wurde. Zurück kommt die Sicherung mit dem Stand von
    eben.
    """
    stage = root / _STAGE
    plan = {}
    with suppress(OSError, ValueError):
        plan = json.loads((stage / _PLAN).read_text(encoding="utf-8"))
    if not plan or plan_id not in (None, plan["plan_id"]) or fingerprint(root) != plan["basis"]:
        raise BackupError(
            "Seit der Prüfung hat sich etwas geändert. Bitte die Sicherung noch einmal prüfen.",
            "check_outdated",
        )
    try:
        kept = keep_backup(root, origin)
        os.sync()  # Erst muss alles Neue auf der Platte stehen, dann darf es gelten.
        with (stage / _DECIDED).open("w", encoding="utf-8") as file:
            json.dump({"created_at": plan["created_at"], "kept_as": str(kept)}, file)
            file.flush()
            os.fsync(file.fileno())
        sync_directory(stage)
    except OSError as error:
        (stage / _DECIDED).unlink(missing_ok=True)
        raise BackupError(
            f"Der jetzige Stand lässt sich nicht sichern. {plain_reason(error)} Geändert ist "
            "nichts.",
            "internal_error",
        ) from error
    return kept


def finish_restore(root: Path) -> Mapping[str, str] | None:
    """Tausche die Daten, falls das beschlossen ist. Nenne dann, woher sie stammen.

    Gehört an den Anfang des Service, bevor er etwas davon öffnet. Was ein Stromausfall unterbrochen
    hat, geht hier weiter: Jeder Ordner ist entweder noch der alte oder schon der neue.
    """
    stage = root / _STAGE
    try:
        note = json.loads((stage / _DECIDED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # Nur geprüft und nie beschlossen.
        shutil.rmtree(stage, ignore_errors=True)
        return None
    (stage / _BEFORE).mkdir(mode=0o700, exist_ok=True)
    for area in _REPLACED:
        new, now = stage / _DATA / area, root / area
        if not new.exists():
            continue  # Schon getauscht.
        if now.exists():
            now.rename(stage / _BEFORE / area)
        new.rename(now)
    log = root / _LOG
    log.mkdir(mode=0o700, exist_ok=True)
    for month in (stage / _DATA / _LOG).glob("*"):
        if not (log / month.name).exists():
            month.rename(log / month.name)
    # SAFETY: After a crash of the service a copy of the zero points is still in memory, and the
    # next start would take it for the newer one.
    for folder in _machines_in(root):
        shutil.rmtree(folder_in_memory(folder / PARAMETER_FILE_NAME), ignore_errors=True)
    for place in (log, root):
        sync_directory(place)
    (stage / _DECIDED).unlink()
    sync_directory(stage)
    shutil.rmtree(stage, ignore_errors=True)
    return {str(name): str(value) for name, value in note.items()}
