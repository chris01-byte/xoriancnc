"""Persistente Profilentwürfe und kontrollierte Aktivierung für den Assistenten."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
import threading
import tomllib
from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, Protocol

from config.cards import CARDS, is_card_address
from config.issues import ProfileIssue
from config.profile import (
    MachineProfile,
    ProfileValidationError,
    ProfileWarning,
    load_profile,
)
from core.card_detection import ask_for_name
from core.durable import sync_directory
from core.errors import plain_reason

DEFAULT_PROFILE_DIRECTORY: Final[Path] = Path.home() / ".xoriancnc" / "profiles"
MAX_PROFILE_BYTES: Final[int] = 256 * 1024
"""Beim Aktivieren kommt der Text noch einmal, dann in JSON und bis zu doppelt so lang."""
TOO_LONG: Final = f"Der Profiltext ist länger als {MAX_PROFILE_BYTES // 1024} KiB."
_SPELLED_OUT: Final[Mapping[str, str]] = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}
_NOBODY_CHOSE: Final = "Es ist noch kein Profil aktiviert."
_NOTHING_KNOWN: Final[Mapping[str, object]] = {
    "active": None,
    "drafts": [],
    "from_file": None,
    "file_seen": None,
}
"""So beginnt der Stand der Ablage. ``file_seen`` ist die Prüfsumme der Datei vom Start, wie sie
lautete, als sie übernommen oder danach ein Profil aktiviert wurde. Was seither geändert ist, sagt
jeder Start."""
_PROFILE_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
ProfileReason = Literal[
    "invalid_params",
    "not_found",
    "profile_invalid",
    "confirmation_required",
    "busy",
    "internal_error",
]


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
class ProfileValidationResult:
    """Ergebnis der vollständigen Prüfung: Fehler, oder wenn keiner da ist, die Warnungen."""

    name: str
    errors: tuple[ProfileIssue, ...] = ()
    warnings: tuple[ProfileWarning, ...] = ()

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
            "errors": [
                {
                    "path": issue.path,
                    "expected": issue.expected,
                    "found": issue.found,
                    "message": issue.message,
                }
                for issue in self.errors
            ],
            "warnings": [
                {"id": warning.id, "path": warning.path, "message": warning.message}
                for warning in self.warnings
            ],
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

    @property
    def uses_a_card(self) -> bool:
        """Melde, ob die Steuerung gerade mit einer Karte spricht."""

    def activate_profile(
        self, name: str, profile: MachineProfile, on_ready: Callable[[], object]
    ) -> ProfileActivationResult:
        """Beginne den Wechsel oder lehne ihn ab.

        ``on_ready`` wird genau dann aufgerufen, wenn die Steuerung mit dem Profil bereit ist.
        """


@dataclass(frozen=True)
class ControllerDetection:
    """Wer sich unter der Adresse aus dem Profil meldet."""

    type: Literal["sim", "mesa"]
    message: str
    board: str | None = None
    card: str | None = None
    matches: bool | None = None

    def as_document(self, name: str) -> dict[str, object]:
        """Liefere die Antwort der Aktion ``controller.detect``."""
        return {
            "v": 1,
            "action": "controller.detect",
            "name": name,
            "controller": {
                "type": self.type,
                "board": self.board,
                "card": self.card,
                "matches": self.matches,
                "message": self.message,
            },
        }


AsksForName = Callable[[str], str | None]


class ProfileStore:
    """Speichere TOML-Profile und Entwurfsmetadaten atomar in einer Ablage."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = (root or DEFAULT_PROFILE_DIRECTORY).expanduser().resolve()
        self._state_path = self._root / ".profiles.json"
        self.writing = threading.RLock()
        """Hält, wer hier schreibt oder daraus gerade ein Profil aktiviert. Wiedereintretend, falls
        ein Aktivator schon während des Aufrufs fertig meldet."""
        self._first: tuple[Path, bytes | None] | None = None
        """Die Datei vom Start, und was darin stand, als zuletzt jemand nachsah."""

    @property
    def root(self) -> Path:
        """Gib das kanonische Profilverzeichnis zurück."""
        return self._root

    def initialize(self, initial_profile_path: Path) -> str:
        """Registriere genau einmal das beim Dienststart übergebene aktive Profil.

        Ein ungültiges wird nicht registriert. Danach startete der Service sonst mit keinem mehr.

        SAFETY: Only on the very first start. If somebody has already worked with other profiles,
        the given one may have the wrong limits, and nobody would hear about it. And only without
        warnings. Otherwise it is a draft until somebody has read them. Whoever corrects the file
        instead gets the corrected one, as long as nobody has changed the draft.
        """
        with self.writing:
            first = initial_profile_path.expanduser().resolve()
            self._first = first, _bytes_if_there(first)
            return self._register(first)

    def _register(self, source: Path) -> str:
        state, known = self._read_state(), self._names()
        if isinstance(state["active"], str):
            return state["active"]
        name = profile_name_of(source)
        instead = self.what_counts_instead_of(source)
        if instead is not None:
            raise ProfileStoreError(instead, reason="confirmation_required")
        warnings, text = load_profile(source).warnings, _text_of(source)
        is_the_same = known == [name] and self.read(name) == text
        if known and state["from_file"] is None and not is_the_same:
            raise ProfileStoreError(
                f"Welches Profil gilt, steht nicht mehr in {self._state_path}.",
                reason="internal_error",
            )
        self._write_text(name, text)
        if warnings:
            self._write_state(active=None, drafts={name}, from_file=name)
            raise ProfileStoreError(
                f"Das Profil „{name}“ ist erst ein Entwurf. {_unread(warnings)}",
                reason="confirmation_required",
            )
        self._write_state(active=name, drafts=set())
        return name

    def what_counts_instead_of(self, first: Path) -> str | None:
        """Sage, was statt der Datei vom ersten Start zählt, ``None``, wenn sie noch zählt.

        SAFETY: It may name other limits or other steps per millimetre than the draft that somebody
        is about to confirm (B-228).
        """
        state, known = self._read_state(), self._names()
        name = profile_name_of(first)
        counts = state["active"] is not None or state["from_file"] == name
        if counts or set(known).isdisjoint(state["drafts"]):
            return None
        if name not in known:
            return f"{_NOBODY_CHOSE} {first} zählt nicht, denn es gibt schon andere Entwürfe."
        if self.read(name) == _text_of(first):
            return _NOBODY_CHOSE
        return (
            f"{_NOBODY_CHOSE} {first} zählt nicht mehr, nur noch der Entwurf „{name}“, und der "
            "lautet anders."
        )

    @property
    def corrected_file(self) -> Path | None:
        """Nenne die Datei vom Start, wenn sie inzwischen anders lautet und noch kein Profil gilt.

        SAFETY: Somebody has corrected it and is about to confirm the old values of the draft
        (B-245).
        """
        if self._first is None or self._state()["active"] is not None:
            return None
        file, content = self._first
        return file if _bytes_if_there(file) not in (content, None) else None

    def note_on(self, name: str, first: Path) -> str | None:
        """Sieh in der Datei vom Start nach, und sage, wenn dort eine Änderung nicht wirkt.

        SAFETY: Somebody lowers a limit in it, and the machine still drives with the old one (B-31).
        Every start says so until somebody activates a profile: Told only once, it got lost whenever
        nobody was looking (B-258). How to take the file over comes with the versions of a profile
        in LP-10.
        """
        file = first.expanduser().resolve()
        content = _bytes_if_there(file)
        self._first = file, content
        if content is None:
            return None
        try:
            seen, in_force = self._read_state()["file_seen"], self.read(name)
            if seen is None:
                # Gerade übernommen, oder die Ablage ist von vor dem Update. Ob dann die Datei
                # geändert ist oder das Profil weiterentwickelt, weiß niemand mehr.
                with self.writing:
                    self._write_state(**self._read_state() | {"file_seen": self._seen})
        except ProfileStoreError:
            return None
        text = re.sub(r"\r\n?", "\n", content.decode("utf-8", errors="replace"))
        # Installiert jemand ohne eigene Datei, ist es die vom Simulator. Die ändert manches Update.
        is_of_another_machine = _is_for_the_simulator(text) and not _is_for_the_simulator(in_force)
        if seen in (None, self._seen) or text == in_force or is_of_another_machine:
            return None
        return (
            f"Die geänderte Profildatei wirkt nicht: {file} zählt nur beim allerersten Start. Wer "
            "die Änderung will, trägt sie unter „Konfiguration“ ein und aktiviert sie."
        )

    @property
    def _seen(self) -> str | None:
        """Die Prüfsumme der Datei vom Start, wie sie beim letzten Nachsehen lautete."""
        content = None if self._first is None else self._first[1]
        return None if content is None else hashlib.sha256(content).hexdigest()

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
        return _text_of(self._require_existing(name))

    def put(self, name: str, text: str) -> ProfileDescriptor:
        """Speichere auch unvollständiges TOML atomar als Entwurf.

        SAFETY: Never over a profile that is in force or ever was. It is what somebody comes back to
        after a trial, and no other copy of it exists.
        """
        _validate_profile_name(name)
        if not isinstance(text, str) or "\x00" in text:
            raise ProfileStoreError("Der Profiltext ist ungültig.", reason="invalid_params")
        if len(text.encode("utf-8")) > MAX_PROFILE_BYTES:
            raise ProfileStoreError(TOO_LONG, reason="invalid_params")
        state = self._state()
        if name == state["active"]:
            raise ProfileStoreError(
                "Das aktive Profil ist schreibgeschützt; bitte als Entwurf speichern.",
                reason="invalid_params",
            )
        if name not in state["drafts"]:
            if name in self._names():
                raise ProfileStoreError(
                    f"„{name}“ galt schon einmal und ist schreibgeschützt; bitte unter einem "
                    "anderen Namen speichern.",
                    reason="invalid_params",
                )
            # Zuerst der Vermerk: Fehlt danach der Text, gibt es das Profil einfach nicht.
            self._write_state(active=state["active"], drafts={*state["drafts"], name})
        self._write_text(name, text)
        return self.descriptor(name)

    def mark_active(self, name: str) -> ProfileDescriptor:
        """Setze den aktiven Namen erst nach erfolgreichem Laufzeitneustart."""
        self._require_existing(name)
        state = self._state()
        drafts = set(state["drafts"])
        drafts.discard(name)
        self._write_state(active=name, drafts=drafts, file_seen=self._seen)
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
        """Lies den Stand. Ist er unlesbar, gilt kein Profil, und keines ist ein Entwurf.

        So lässt sich unter „Konfiguration“ trotzdem eines aktivieren, und das schreibt ihn neu.

        SAFETY: Nobody knows any more which ones were in force. As drafts, the right one could be
        overwritten, even after the next activation.
        """
        try:
            return self._read_state()
        except ProfileStoreError:
            return dict(_NOTHING_KNOWN)

    def _read_state(self) -> dict[str, object]:
        self._ensure_root()
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return dict(_NOTHING_KNOWN)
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
        # Der Entwurf aus der Datei vom ersten Start, solange ihn noch niemand geändert hat, auch
        # nicht von Hand in der Ablage.
        origin = raw.get("from_file")
        name = origin.get("name") if isinstance(origin, dict) else None
        is_untouched = name in drafts and origin.get("sha256") == self._digest(name)
        return {
            "active": active,
            "drafts": list(dict.fromkeys(drafts)),
            "from_file": name if is_untouched else None,
            "file_seen": raw.get("file_seen"),
        }

    def _unknown_state(self, reason: str) -> ProfileStoreError:
        return ProfileStoreError(
            f"Welches Profil gilt, steht in {self._state_path}, und die Datei ist nicht zu lesen. "
            f"{reason}",
            reason="internal_error",
        )

    def _write_state(
        self,
        *,
        active: str | None,
        drafts: Collection[str],
        from_file: str | None = None,
        file_seen: str | None = None,
    ) -> None:
        origin = from_file and {"name": from_file, "sha256": self._digest(from_file)}
        document = {
            "active": active,
            "drafts": sorted(drafts),
            "from_file": origin,
            "file_seen": file_seen or self._state()["file_seen"],
        }
        self._atomic_write(self._state_path, json.dumps(document, ensure_ascii=False) + "\n")

    def _digest(self, name: str) -> str | None:
        try:
            return hashlib.sha256(self._path_for(name).read_bytes()).hexdigest()
        except OSError:
            return None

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
        ask_for_name: AsksForName = ask_for_name,
    ) -> None:
        self._store = store
        self._activator = activator
        self._ask_for_name = ask_for_name
        self._writing = store.writing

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
            profile = load_profile(path)
        except ProfileValidationError as error:
            return ProfileValidationResult(name, errors=error.issues)
        return ProfileValidationResult(name, warnings=profile.warnings)

    def activate(
        self, name: str, content: str, confirmed: Collection[str] = ()
    ) -> ProfileActivationResult:
        """Beginne den Wechsel auf ein vollständiges Profil, dessen Warnungen bestätigt sind.

        ``content`` ist der Wortlaut, den der Bediener geprüft hat. Als aktiv gilt es erst, wenn die
        Steuerung damit wirklich läuft.
        """
        # SAFETY: Never while a draft is being written, for the same reason as above. Without
        # waiting: Whoever holds the lock may be waiting for the disk.
        if not self._writing.acquire(blocking=False):
            raise ProfileStoreError("Gerade wird ein Profil gespeichert.", reason="busy")
        try:
            return self._activate(name, content, confirmed)
        finally:
            self._writing.release()

    def _activate(
        self, name: str, content: str, confirmed: Collection[str]
    ) -> ProfileActivationResult:
        path = self._store.path_for(name)
        corrected = self._store.corrected_file
        if corrected is not None:
            return ProfileActivationResult(
                name=name,
                status="rejected",
                reason="confirmation_required",
                message=f"{corrected} lautet inzwischen anders. Zuerst die Steuerung neu starten: "
                "Danach steht unter „Konfiguration“, was gilt.",
            )
        if self._store.read(name) != content:
            # SAFETY: A page only knows what it has sent itself. Somebody left it, came back and
            # saved something else. That was activated then, and nobody had asked for it (B-251).
            return ProfileActivationResult(
                name=name,
                status="rejected",
                reason="confirmation_required",
                message=f"„{name}“ lautet inzwischen anders als das, was geprüft ist. Bitte unter "
                "„Konfiguration“ noch einmal prüfen.",
            )
        try:
            profile = load_profile(path)
        except ProfileValidationError:
            return ProfileActivationResult(
                name=name,
                status="rejected",
                reason="profile_invalid",
                message="Das Maschinenprofil ist noch nicht vollständig validiert.",
            )
        # SAFETY: Checked here and not only on the screen. Whoever has read the warnings of an
        # earlier draft has not seen the ones of this file.
        unseen = [warning for warning in profile.warnings if warning.id not in confirmed]
        if unseen:
            return ProfileActivationResult(
                name=name,
                status="rejected",
                reason="confirmation_required",
                message=_unread(unseen),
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
        kind, board, address = (controller.get(key) for key in ("type", "board", "ip"))
        if kind == "sim":
            return ControllerDetection("sim", "Der Simulator braucht keine Karte.")
        if kind != "mesa":
            raise ProfileStoreError("Der Steuerungstyp ist ungültig.", reason="invalid_params")
        if board not in CARDS or not is_card_address(address):
            text = "Dafür braucht das Profil einen Kartentyp und eine Adresse im eigenen Netz."
            return ControllerDetection("mesa", text)
        if self._activator.uses_a_card:
            # SAFETY: A second program that talks to the card takes answers away from the driver.
            # LinuxCNC would count them as lost and switch the machine off.
            text = (
                "Die Steuerung spricht gerade selbst mit ihrer Karte. Solange fragt der Service "
                "nicht nach."
            )
            return ControllerDetection("mesa", text, board)
        card, found = CARDS[board], self._ask_for_name(address)
        if found is None:
            text = (
                f"Unter {address} antwortet keine Karte. Strom, Netzwerkkabel und Adresse prüfen."
            )
            return ControllerDetection("mesa", text, board)
        if found in card.own_names:
            return ControllerDetection(
                "mesa", f"Unter {address} meldet sich eine {found}. Das passt.", board, found, True
            )
        text = f"Unter {address} meldet sich eine {found}, im Profil steht {card.label}."
        return ControllerDetection("mesa", text, board, found, False)


def _unread(warnings: Sequence[ProfileWarning]) -> str:
    """Sage, wie viele Warnungen noch zu bestätigen sind, und nenne die erste."""
    count = "eine Warnung" if len(warnings) == 1 else f"{len(warnings)} Warnungen"
    return f"Zu diesem Profil gibt es noch {count} zu bestätigen. Die erste: {warnings[0].message}"


def profile_name_of(path: Path) -> str:
    """Nenne den Namen, unter dem diese Datei zum Profil wird, oder sage, wie sie heißen müsste."""
    name = path.stem.lower()
    if _is_profile_name(name):
        return name
    spelled = "".join(_SPELLED_OUT.get(letter, letter) for letter in name)
    better = re.sub(r"[^a-z0-9]+", "-", spelled).strip("-")
    if not better[:1].isalpha():
        better = f"profil-{better}".strip("-")
    raise ProfileStoreError(
        f"„{path.name}“ geht nicht als Name für ein Profil: nur Kleinbuchstaben ohne Umlaute, "
        f"Ziffern und Bindestriche, vorn ein Buchstabe. Bitte umbenennen, etwa in "
        f"„{better[:64]}.toml“.",
        reason="invalid_params",
    )


def _text_of(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ProfileStoreError(
            f"{path} lässt sich nicht lesen.", reason="internal_error"
        ) from error


def _is_for_the_simulator(text: str) -> bool:
    try:
        controller = tomllib.loads(text).get("controller")
    except tomllib.TOMLDecodeError:
        return False
    return isinstance(controller, Mapping) and controller.get("type") == "sim"


def _bytes_if_there(path: Path) -> bytes | None:
    """Lies eine Datei in jeder Kodierung, auch in einer, die hier nicht gilt."""
    try:
        return path.read_bytes()
    except OSError:
        return None


def _is_profile_name(name: object) -> bool:
    return isinstance(name, str) and _PROFILE_NAME_PATTERN.fullmatch(name) is not None


def _validate_profile_name(name: str) -> None:
    if not _is_profile_name(name):
        raise ProfileStoreError("Der Profilname ist ungültig.", reason="invalid_params")
