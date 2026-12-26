"""Persistente Profilentwürfe und kontrollierte Aktivierung für den Assistenten."""

from __future__ import annotations

import json
import os
import re
import socket
import stat
import tempfile
import threading
import tomllib
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, Protocol

from config.profile import MachineProfile, ProfileValidationError, load_profile
from core.durable import sync_directory
from core.errors import plain_reason

DEFAULT_PROFILE_DIRECTORY: Final[Path] = Path.home() / ".xoriancnc" / "profiles"
MAX_PROFILE_BYTES: Final[int] = 1024 * 1024
_PROFILE_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
_ISSUE_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^- (?P<path>\$[^:]*): Expected (?P<expected>.*?); found (?P<found>.*?)(?:\. |\.$)",
    re.MULTILINE,
)

ProfileReason = Literal["invalid_params", "not_found", "profile_invalid", "busy", "internal_error"]


class ProfileStoreError(RuntimeError):
    """API-kompatibler Fehler für die service-eigene Profilablage."""

    def __init__(self, message: str, *, reason: ProfileReason) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class ProfileDescriptor:
    """Listenmetadaten eines gespeicherten Maschinenprofils."""

    name: str
    draft: bool
    active: bool

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``profile-management.schema.json``."""
        return {"name": self.name, "draft": self.draft, "active": self.active}


@dataclass(frozen=True)
class ProfileValidationIssue:
    """Maschinenlesbarer Fehler eines vollständigen Profilchecks."""

    path: str
    expected: str
    found: str
    message: str

    def as_document(self) -> dict[str, str]:
        """Liefere die API-Darstellung des Fehlers."""
        return {
            "path": self.path,
            "expected": self.expected,
            "found": self.found,
            "message": self.message,
        }


@dataclass(frozen=True)
class ProfileValidationResult:
    """Vollständiges Ergebnis der Schema- und Semantikprüfung."""

    name: str
    errors: tuple[ProfileValidationIssue, ...]

    @property
    def valid(self) -> bool:
        """Melde, ob das Profil LinuxCNC starten darf."""
        return not self.errors

    def as_document(self) -> dict[str, object]:
        """Liefere das API-Dokument für ``POST /validate``."""
        return {
            "v": 1,
            "name": self.name,
            "valid": self.valid,
            "errors": [issue.as_document() for issue in self.errors],
        }


@dataclass(frozen=True)
class ProfileActivationResult:
    """Antwort auf den Auftrag zur Aktivierung. Das Ergebnis folgt im Status."""

    name: str
    status: Literal["accepted", "rejected"]
    reason: str | None = None
    message: str | None = None

    def as_document(self) -> dict[str, object]:
        """Liefere die vertragliche Antwort."""
        document: dict[str, object] = {"v": 1, "name": self.name, "status": self.status}
        if self.reason is not None:
            document["reason"] = self.reason
        if self.message is not None:
            document["message"] = self.message
        return document


class ProfileActivator(Protocol):
    """Wechselt die laufende Steuerung im Hintergrund auf ein geprüftes Profil."""

    @property
    def activating(self) -> str | None:
        """Nenne das Profil, auf das die Steuerung gerade wechselt."""

    def activate_profile(
        self, name: str, profile: MachineProfile, on_ready: Callable[[], object]
    ) -> ProfileActivationResult:
        """Beginne den Wechsel oder lehne ihn ab.

        ``on_ready`` wird genau dann aufgerufen, wenn die Steuerung mit dem Profil bereit ist.
        """


@dataclass(frozen=True)
class ControllerDetection:
    """Reine, niemals schreibende Karten-Erkennung."""

    type: Literal["sim", "mesa"]
    board: Literal["7i95", "7i76e"] | None
    reachable: bool
    firmware: str | None
    target_check: bool
    message: str

    def as_document(self, name: str) -> dict[str, object]:
        """Liefere die Antwort der Aktion ``controller.detect``."""
        return {
            "v": 1,
            "action": "controller.detect",
            "name": name,
            "controller": {
                "type": self.type,
                "board": self.board,
                "reachable": self.reachable,
                "firmware": self.firmware,
                "target_check": self.target_check,
                "message": self.message,
            },
        }


ControllerDetector = Callable[[str, str | None, str | None], ControllerDetection]


class ProfileStore:
    """Speichere TOML-Profile und Entwurfsmetadaten atomar in einer Ablage."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = (root or DEFAULT_PROFILE_DIRECTORY).expanduser().resolve()
        self._state_path = self._root / ".profiles.json"

    @property
    def root(self) -> Path:
        """Gib das kanonische Profilverzeichnis zurück."""
        return self._root

    def initialize(self, initial_profile_path: Path) -> str:
        """Registriere genau einmal das beim Dienststart übergebene aktive Profil.

        Ein ungültiges wird nicht registriert. Danach startete der Service sonst mit keinem mehr.

        SAFETY: Only on the very first start. If somebody has already worked with other profiles,
        the given one may have the wrong limits, and nobody would hear about it.
        """
        active = self.remembered_name()
        if active is not None:
            return active
        source = initial_profile_path.expanduser().resolve()
        name = _profile_name_from_path(source)
        load_profile(source)
        try:
            text = source.read_text(encoding="utf-8")
        except OSError as error:
            raise ProfileStoreError(
                "Das Startprofil konnte nicht in die Profilablage übernommen werden.",
                reason="internal_error",
            ) from error
        known = self._names()
        if known and (known != [name] or self.read(name) != text):
            raise ProfileStoreError(
                f"Welches Profil gilt, steht nicht mehr in {self._state_path}.",
                reason="internal_error",
            )
        self._write_text(name, text)
        drafts = set(self._read_state()["drafts"])
        drafts.discard(name)
        self._write_state(active=name, drafts=drafts)
        return name

    def list(self) -> list[ProfileDescriptor]:
        """Liefere reguläre TOML-Profile mit gespeicherten Statusmarkierungen."""
        state = self._state()
        active = state["active"]
        drafts = set(state["drafts"])
        descriptors = [
            ProfileDescriptor(name=name, draft=name in drafts, active=name == active)
            for name in self._names()
        ]
        return sorted(descriptors, key=lambda descriptor: (not descriptor.active, descriptor.name))

    def descriptor(self, name: str) -> ProfileDescriptor:
        """Liefere den Status eines einzelnen gespeicherten Profils."""
        self._require_existing(name)
        state = self._state()
        return ProfileDescriptor(
            name=name,
            draft=name in state["drafts"],
            active=name == state["active"],
        )

    def read(self, name: str) -> str:
        """Lies unverändertes TOML aus der gesicherten Ablage."""
        path = self._require_existing(name)
        try:
            return path.read_text(encoding="utf-8")
        except OSError as error:
            raise ProfileStoreError(
                "Das Maschinenprofil konnte nicht gelesen werden.", reason="internal_error"
            ) from error

    def put(self, name: str, text: str) -> ProfileDescriptor:
        """Speichere auch unvollständiges TOML atomar als Entwurf."""
        _validate_profile_name(name)
        if (
            not isinstance(text, str)
            or "\x00" in text
            or len(text.encode("utf-8")) > MAX_PROFILE_BYTES
        ):
            raise ProfileStoreError("Der Profiltext ist ungültig.", reason="invalid_params")
        state = self._state()
        if name == state["active"]:
            # SAFETY: The file backing the running profile must remain rollback-safe.
            raise ProfileStoreError(
                "Das aktive Profil ist schreibgeschützt; bitte als Entwurf speichern.",
                reason="invalid_params",
            )
        self._write_text(name, text)
        drafts = set(state["drafts"])
        drafts.add(name)
        self._write_state(active=state["active"], drafts=drafts)
        return self.descriptor(name)

    def mark_active(self, name: str) -> ProfileDescriptor:
        """Setze den aktiven Namen erst nach erfolgreichem Laufzeitneustart."""
        self._require_existing(name)
        state = self._state()
        drafts = set(state["drafts"])
        drafts.discard(name)
        self._write_state(active=name, drafts=drafts)
        return self.descriptor(name)

    def remembered_name(self) -> str | None:
        """Nenne das zuletzt aktivierte Profil, ``None``, wenn es noch nie eines gab.

        SAFETY: Also when its file is missing. Otherwise another machine profile would silently take
        its place, with other limits and other zero points.
        """
        active = self._read_state()["active"]
        return active if isinstance(active, str) else None

    def active_name(self) -> str:
        """Gib den dauerhaft registrierten aktiven Profilnamen zurück."""
        active = self._read_state()["active"]
        if not isinstance(active, str):
            raise ProfileStoreError(
                "Es ist kein aktives Profil registriert.", reason="internal_error"
            )
        return active

    def path_for(self, name: str) -> Path:
        """Gib den vorhandenen sicheren TOML-Pfad eines Profilnamens zurück."""
        return self._require_existing(name)

    def _names(self) -> list[str]:
        self._ensure_root()
        names: list[str] = []
        for path in self._root.glob("*.toml"):
            try:
                file_status = path.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISREG(file_status.st_mode) and _PROFILE_NAME_PATTERN.fullmatch(path.stem):
                names.append(path.stem)
        return names

    def _path_for(self, name: str) -> Path:
        _validate_profile_name(name)
        return self._root / f"{name}.toml"

    def _require_existing(self, name: str) -> Path:
        path = self._path_for(name)
        try:
            file_status = path.stat(follow_symlinks=False)
        except FileNotFoundError as error:
            raise ProfileStoreError(
                "Das Maschinenprofil wurde nicht gefunden.", reason="not_found"
            ) from error
        except OSError as error:
            raise ProfileStoreError(
                f"{path} ist nicht zu erreichen. {plain_reason(error)}", reason="internal_error"
            ) from error
        if not stat.S_ISREG(file_status.st_mode):
            raise ProfileStoreError(
                "Das Maschinenprofil ist keine reguläre Datei.", reason="invalid_params"
            )
        return path

    def _ensure_root(self) -> None:
        try:
            self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as error:
            raise ProfileStoreError(
                f"Der Ordner {self._root} lässt sich nicht anlegen. {plain_reason(error)}",
                reason="internal_error",
            ) from error

    def _state(self) -> dict[str, object]:
        """Lies den Stand. Ist er unlesbar, gilt kein Profil, und alle sind Entwürfe.

        So lässt sich unter „Konfiguration“ trotzdem eines aktivieren, und das schreibt ihn neu.
        """
        try:
            return self._read_state()
        except ProfileStoreError:
            return {"active": None, "drafts": self._names()}

    def _read_state(self) -> dict[str, object]:
        self._ensure_root()
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"active": None, "drafts": []}
        except (OSError, ValueError) as error:
            reason = plain_reason(error) if isinstance(error, OSError) else "Sie ist beschädigt."
            raise self._unknown_state(reason) from error
        active = raw.get("active") if isinstance(raw, Mapping) else 0
        drafts = raw.get("drafts") if isinstance(raw, Mapping) else None
        if (
            not isinstance(drafts, list)
            or (active is not None and not _is_profile_name(active))
            or not all(_is_profile_name(name) for name in drafts)
        ):
            raise self._unknown_state("Sie ist beschädigt.")
        return {"active": active, "drafts": list(dict.fromkeys(drafts))}

    def _unknown_state(self, reason: str) -> ProfileStoreError:
        return ProfileStoreError(
            f"Welches Profil gilt, steht in {self._state_path}, und die Datei ist nicht zu lesen. "
            f"{reason}",
            reason="internal_error",
        )

    def _write_state(self, *, active: str | None, drafts: set[str]) -> None:
        document = {"active": active, "drafts": sorted(drafts)}
        self._atomic_write(self._state_path, json.dumps(document, ensure_ascii=False) + "\n")

    def _write_text(self, name: str, text: str) -> None:
        self._atomic_write(self._path_for(name), text)

    def _atomic_write(self, path: Path, text: str) -> None:
        self._ensure_root()
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=self._root
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb", closefd=True) as temporary_file:
                os.fchmod(temporary_file.fileno(), 0o600)
                temporary_file.write(text.encode("utf-8"))
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, path)
            with suppress(OSError):
                sync_directory(self._root)
        except OSError as error:
            raise ProfileStoreError(
                "Das Maschinenprofil konnte nicht sicher gespeichert werden.",
                reason="internal_error",
            ) from error
        finally:
            temporary_path.unlink(missing_ok=True)


class ProfileManager:
    """Verbindet Ablage, vollständige Validierung und Laufzeitaktivierung."""

    def __init__(
        self,
        store: ProfileStore,
        activator: ProfileActivator,
        *,
        detector: ControllerDetector | None = None,
    ) -> None:
        self._store = store
        self._activator = activator
        self._detector = detector or _detect_controller
        # Wiedereintretend, falls ein Aktivator schon während des Aufrufs fertig meldet.
        self._writing = threading.RLock()

    def list(self) -> list[ProfileDescriptor]:
        """Liefere alle Profile einschließlich Entwurfs- und Aktivstatus."""
        return self._store.list()

    def descriptor(self, name: str) -> ProfileDescriptor:
        """Liefere den Status eines Profils."""
        return self._store.descriptor(name)

    def read(self, name: str) -> str:
        """Lies TOML unverändert."""
        return self._store.read(name)

    def put(self, name: str, text: str) -> ProfileDescriptor:
        """Speichere einen Entwurf unabhängig von seiner Vollständigkeit. Darf im Thread laufen."""
        with self._writing:
            if name == self._activator.activating:
                # SAFETY: The machine would run with other limits than the file that is about to be
                # marked as active, and the next start of the service would silently use that file.
                raise ProfileStoreError("Das Profil wird gerade aktiviert.", reason="busy")
            return self._store.put(name, text)

    def validate(self, name: str) -> ProfileValidationResult:
        """Prüfe ein gespeichertes Profil vollständig, ohne es zu aktivieren."""
        path = self._store.path_for(name)
        try:
            load_profile(path)
        except ProfileValidationError as error:
            return ProfileValidationResult(name=name, errors=_issues_from_error(str(error)))
        return ProfileValidationResult(name=name, errors=())

    def activate(self, name: str) -> ProfileActivationResult:
        """Beginne den Wechsel auf ein vollständiges Profil.

        Als aktiv gilt es erst, wenn die Steuerung damit wirklich läuft.
        """
        # SAFETY: Never while a draft is being written, for the same reason as above. Without
        # waiting: Whoever holds the lock may be waiting for the disk.
        if not self._writing.acquire(blocking=False):
            raise ProfileStoreError("Gerade wird ein Profil gespeichert.", reason="busy")
        try:
            return self._activate(name)
        finally:
            self._writing.release()

    def _activate(self, name: str) -> ProfileActivationResult:
        path = self._store.path_for(name)
        try:
            profile = load_profile(path)
        except ProfileValidationError:
            return ProfileActivationResult(
                name=name,
                status="rejected",
                reason="profile_invalid",
                message="Das Maschinenprofil ist noch nicht vollständig validiert.",
            )
        return self._activator.activate_profile(name, profile, lambda: self._mark_active(name))

    def _mark_active(self, name: str) -> None:
        # SAFETY: A draft that was being saved just then wrote the old name back. The machine ran
        # with the new limits, and the next start of the service would have used the old ones.
        with self._writing:
            self._store.mark_active(name)

    def detect(self, name: str) -> ControllerDetection:
        """Führe die lesende Aktion ``controller.detect`` für einen Entwurf aus."""
        raw_text = self._store.read(name)
        try:
            document = tomllib.loads(raw_text)
        except tomllib.TOMLDecodeError as error:
            raise ProfileStoreError(
                "Der Entwurf ist kein gültiges TOML.", reason="invalid_params"
            ) from error
        controller = document.get("controller") if isinstance(document, Mapping) else None
        if not isinstance(controller, Mapping):
            raise ProfileStoreError("Der Entwurf enthält keine Steuerung.", reason="invalid_params")
        controller_type = controller.get("type")
        board = controller.get("board")
        ip = controller.get("ip")
        if controller_type not in {"sim", "mesa"}:
            raise ProfileStoreError("Der Steuerungstyp ist ungültig.", reason="invalid_params")
        if board is not None and board not in {"7i95", "7i76e"}:
            raise ProfileStoreError("Die Mesa-Karte ist ungültig.", reason="invalid_params")
        return self._detector(
            controller_type,
            board if isinstance(board, str) else None,
            ip if isinstance(ip, str) else None,
        )


def _detect_controller(
    controller_type: str, board: str | None, ip_address: str | None
) -> ControllerDetection:
    """Erkenne den Simulator deterministisch und frage Mesa nur lesend über TCP an."""
    if controller_type == "sim":
        return ControllerDetection(
            type="sim",
            board=None,
            reachable=True,
            firmware="sim",
            target_check=False,
            message="Simulator-Steuerung erkannt.",
        )
    if board not in {"7i95", "7i76e"} or ip_address is None:
        return ControllerDetection(
            type="mesa",
            board=board if board in {"7i95", "7i76e"} else None,
            reachable=False,
            firmware=None,
            target_check=True,
            message="Mesa-Profil benötigt Karte und IPv4-Adresse für die Erkennung.",
        )
    reachable = _mesa_tcp_reachable(ip_address)
    return ControllerDetection(
        type="mesa",
        board=board,
        reachable=reachable,
        firmware=None,
        target_check=True,
        message=(
            "Mesa-Steuerung erreichbar; Firmware am Zielsystem gegen die reale Karte prüfen."
            if reachable
            else (
                "Mesa-Steuerung nicht erreichbar; IP, Verkabelung und Firmware "
                "am Zielsystem prüfen."
            )
        ),
    )


def _mesa_tcp_reachable(ip_address: str) -> bool:
    """Teste nur eine Netzwerkverbindung, ohne eine Mesa-Karte zu schreiben."""
    try:
        with socket.create_connection((ip_address, 27181), timeout=0.25):
            return True
    except OSError:
        return False


def _issues_from_error(message: str) -> tuple[ProfileValidationIssue, ...]:
    issues = tuple(
        ProfileValidationIssue(
            path=match.group("path"),
            expected=match.group("expected"),
            found=match.group("found"),
            message=match.group(0)[2:],
        )
        for match in _ISSUE_PATTERN.finditer(message)
    )
    if issues:
        return issues
    found = "unvollständiger oder ungültiger Entwurf"
    if "TODO" in message:
        found = "unaufgelöster TODO-Platzhalter"
    elif "invalid TOML" in message:
        found = "ungültiges TOML"
    return (
        ProfileValidationIssue(
            path="$",
            expected="vollständiges Maschinenprofil",
            found=found,
            message=message,
        ),
    )


def _profile_name_from_path(path: Path) -> str:
    name = path.stem.lower()
    _validate_profile_name(name)
    return name


def _is_profile_name(name: object) -> bool:
    return isinstance(name, str) and _PROFILE_NAME_PATTERN.fullmatch(name) is not None


def _validate_profile_name(name: str) -> None:
    if not _is_profile_name(name):
        raise ProfileStoreError("Der Profilname ist ungültig.", reason="invalid_params")
