"""Persistente Profilentwürfe und kontrollierte Aktivierung für den Assistenten."""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import os
import re
import stat
import tempfile
import threading
import tomllib
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from concurrent.futures import Future
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from types import EllipsisType
from typing import Any, Final, Literal, Protocol, TypeVar, cast

from config.cards import CARDS, is_card_address
from config.issues import ProfileIssue
from config.profile import (
    MachineIdentity,
    MachineProfile,
    ProfileValidationError,
    ProfileWarning,
    checked_profile,
    load_profile,
    still_marked,
)
from config.profile_text import EMPTY_PROFILE, ProfileTextError, changed, given
from core.card_detection import ask_for_name
from core.durable import sync_directory
from core.errors import plain_reason
from core.machine_data import MachineFacts, is_another_machine, will_measure_otherwise

_Result = TypeVar("_Result")

DEFAULT_PROFILE_DIRECTORY: Final[Path] = Path.home() / ".xoriancnc" / "profiles"
MAX_PROFILE_BYTES: Final[int] = 256 * 1024
"""Beim Aktivieren kommt der Text noch einmal, dann in JSON und bis zu doppelt so lang."""
TOO_LONG: Final = f"Der Profiltext ist länger als {MAX_PROFILE_BYTES // 1024} KiB."
_SPELLED_OUT: Final[Mapping[str, str]] = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}
_NOBODY_CHOSE: Final = "Es ist noch kein Profil aktiviert."
_WAITS_FOR_THE_FILE_SECONDS: Final = 3.0
"""So lange darf ein Datenträger brauchen, bis er anläuft. Klemmt er, hinge sonst der Service."""
_NOTHING_KNOWN: Final[Mapping[str, object]] = {
    "active": None,
    "drafts": [],
    "from_file": None,
    "settled_file": None,
    "activating": None,
    "in_force": None,
}
"""So beginnt der Stand der Ablage. ``settled_file`` ist die Datei vom Start, wie sie war, als
zuletzt feststand, was gilt: wo sie liegt, was darin stand, und ob sie da schon fehlte.
``activating`` nennt das Profil, auf das die Steuerung wechselt. ``in_force`` ist, was jemand
aktiviert hat: die Prüfsumme der Werte, die Warnungen, die er dazu bestätigt hat, und der
Wortlaut."""
_PROFILE_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
ProfileReason = Literal[
    "invalid_params",
    "not_found",
    "profile_invalid",
    "confirmation_required",
    "busy",
    "table_outdated",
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
    changed_by_hand: bool = False
    """Die Datei des aktiven Profils lautet anders als das, womit die Maschine arbeitet."""
    file_missing: bool = False
    """Seine Datei gibt es nicht mehr. Die Maschine arbeitet weiter damit, bis sie neu startet."""

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``profile-management.schema.json``."""
        return {
            "name": self.name,
            "draft": self.draft,
            "active": self.active,
            "changed_by_hand": self.changed_by_hand,
            "file_missing": self.file_missing,
        }


@dataclass(frozen=True)
class ProfileValidationResult:
    """Ergebnis der vollständigen Prüfung: Fehler, oder wenn keiner da ist, die Warnungen."""

    name: str
    errors: tuple[ProfileIssue, ...] = ()
    warnings: tuple[ProfileWarning, ...] = ()
    machine: MachineFacts | None = None
    """Deren Nullpunkte und Werkzeuge danach gelten."""
    confirmed: Collection[str] = ()
    """Diese Warnungen hat jemand für das geltende Profil derselben Maschine schon bestätigt."""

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
                {
                    "id": warning.id,
                    "path": warning.path,
                    "message": warning.message,
                    "confirmed": warning.id in self.confirmed,
                    **({"asks_for_identity": True} if warning.asks_for_identity else {}),
                }
                for warning in self.warnings
            ],
            "machine": None if self.machine is None else self.machine.as_document(),
        }


@dataclass(frozen=True)
class ProfileContent:
    """Der Inhalt eines Profils, wie ihn die Seiten unter „Konfiguration“ zeigen (ADR-0042)."""

    descriptor: ProfileDescriptor
    sha256: str
    validation: ProfileValidationResult
    values: Mapping[str, object]
    unreadable: str | None = None

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``profile-management.schema.json``."""
        return {
            "v": 1,
            "profile": self.descriptor.as_document(),
            "sha256": self.sha256,
            "values": _without_what_json_lacks(self.values),
            "unreadable": self.unreadable,
            "validation": self.validation.as_document(),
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

    def refusal(self) -> tuple[str, str] | None:
        """Sage mit Grund und Meldung, warum gerade kein Wechsel geht. Wartet auf nichts."""

    def machines(self, profile: MachineProfile) -> tuple[MachineFacts, MachineFacts]:
        """Nenne die Maschine, die das Profil beschreibt, und die, die gerade gilt."""

    def is_the_same_machine(self, profile: MachineProfile) -> None:
        """Das Profil beschreibt die, die gerade gilt, nur unter einem neuen Namen."""

    def activate_profile(
        self,
        name: str,
        profile: MachineProfile,
        on_ready: Callable[[], object],
        on_failed: Callable[[], object],
    ) -> ProfileActivationResult:
        """Beginne den Wechsel oder lehne ihn ab.

        ``on_ready`` wird genau dann aufgerufen, wenn die Steuerung mit dem Profil bereit ist,
        ``on_failed``, wenn sie danach wieder mit dem vorherigen arbeitet oder gar nicht. Endet der
        Service vorher, kommt keines von beiden.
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


@dataclass(frozen=True)
class _FirstFile:
    """Die Datei vom Start, und was darin stand, als zuletzt jemand nachsah."""

    path: Path
    content: bytes | None
    """``None`` heißt: Sie fehlt oder ist nicht zu lesen."""
    is_named: bool
    """Jemand hat sie beim Start genannt. Sonst ist es die, mit der ein neuer Rechner beginnt."""
    is_part_of_the_program: bool

    @property
    def place(self) -> str | None:
        """Nenne, wo sie liegt. ``None`` heißt: beim Programm, gleich in welchem Ordner."""
        return None if self.is_part_of_the_program else str(self.path)

    @property
    def digest(self) -> str | None:
        """Es zählen ihre Werte. Steht noch ein TODO darin, gilt sie nicht, und ohne ist sie eine
        andere."""
        if self.content is None:
            return None
        is_unfinished = b"TODO" in self.content
        return _sha256(self.content) if is_unfinished else _digest_of_values(self.content)

    def says(self, values: bytes) -> bool:
        """Melde, ob darin dieselben Werte stehen."""
        return self.content is not None and _digest_of_values(self.content) == _digest_of_values(
            values
        )

    def record(self, before: Mapping[str, object] | None) -> dict[str, object]:
        """So steht sie in den Metadaten, sobald nichts zu entscheiden ist. Fehlt sie, bleibt
        stehen, was zuletzt darin stand: Unverändert wieder da, ist sie dieselbe."""
        is_known = self.content is None and before is not None and before["path"] == self.place
        return {
            "path": self.place,
            "sha256": before["sha256"] if before is not None and is_known else self.digest,
            "is_missing": self.content is None,
        }


class ProfileStore:
    """Speichere TOML-Profile und Entwurfsmetadaten atomar in einer Ablage."""

    def __init__(
        self,
        root: Path | None = None,
        *,
        program_file: Path | None = None,
        is_by_hand: bool = False,
    ) -> None:
        """``program_file`` ist das Profil, das zum Programm gehört. Es ändert sich mit manchem
        Update und nicht, weil jemand etwas will. ``is_by_hand`` heißt, dass jemand den Service
        selbst gestartet hat und nicht als eingerichteten Dienst."""
        self._root = (root or DEFAULT_PROFILE_DIRECTORY).expanduser().resolve()
        self._program_file = None if program_file is None else program_file.expanduser().resolve()
        self._state_path = self._root / ".profiles.json"
        self.writing = threading.RLock()
        """Hält, wer hier schreibt oder daraus gerade ein Profil aktiviert. Wiedereintretend, falls
        ein Aktivator schon während des Aufrufs fertig meldet."""
        self._is_by_hand = is_by_hand
        self._first: _FirstFile | None = None
        self._awaits_a_decision = False
        """Welches Profil gilt, steht nicht fest, obwohl schon eines galt."""
        self._has_decided = False
        """Seit dem Start hat jemand ein Profil aktiviert."""
        self._interrupted: object = None
        """Dieses Aktivieren war vor dem jetzigen schon nicht zu Ende gekommen."""

    @property
    def root(self) -> Path:
        """Gib das kanonische Profilverzeichnis zurück."""
        return self._root

    def initialize(self, first: Path | None) -> str:
        """Registriere genau einmal das beim Dienststart übergebene aktive Profil. ``None`` heißt:
        Niemand hat eines genannt.

        Ein ungültiges wird nicht registriert. Danach startete der Service sonst mit keinem mehr.

        SAFETY: Only on the very first start. If somebody has already worked with other profiles,
        the given one may have the wrong limits, and nobody would hear about it. And only without
        warnings. Otherwise it is a draft until somebody has read them. Whoever corrects the file
        instead gets the corrected one, as long as nobody has changed the draft.
        """
        with self.writing:
            self._first = self._look_at(first)
            return self._register(self._first)

    def _look_at(self, first: Path | None) -> _FirstFile:
        path = self._program_file if first is None else first.expanduser().resolve()
        assert path is not None, "Ohne --profile braucht es die Datei, die zum Programm gehört."
        return _FirstFile(path, _bytes_in_time(path), first is not None, path == self._program_file)

    def _register(self, first: _FirstFile) -> str:
        state, known, source = self._read_state(), self._names(), first.path
        if isinstance(state["active"], str):
            return state["active"]
        name = profile_name_of(source)
        instead = self.what_counts_instead_of(source if first.is_named else None)
        if instead is not None:
            raise ProfileStoreError(instead, reason="confirmation_required")
        warnings, text = _in_time(
            source, lambda path: (load_profile(path).warnings, _text_of(path))
        )
        is_the_same = known == [name] and self.read(name) == text
        if known and state["from_file"] is None and not is_the_same:
            raise ProfileStoreError(
                f"Welches Profil gilt, steht nicht mehr in {self._state_path}.",
                reason="internal_error",
            )
        self._write_text(name, text)
        if warnings:
            self._write_state(active=None, drafts={name}, from_file=name, activating=None)
            raise ProfileStoreError(
                f"Das Profil „{name}“ ist erst ein Entwurf. {_unread(warnings)}",
                reason="confirmation_required",
            )
        self._write_state(
            active=name,
            drafts=set(),
            settled_file=first.record(None),
            activating=None,
            in_force=_stand_of(text.encode("utf-8"), warnings),
        )
        return name

    def what_counts_instead_of(self, first: Path | None) -> str | None:
        """Sage, was statt der Datei vom ersten Start zählt, ``None``, wenn sie noch zählt.

        SAFETY: It may name other limits or other steps per millimetre than the draft that somebody
        is about to confirm (B-228).
        """
        state, known = self._read_state(), self._names()
        if state["active"] is not None or set(known).isdisjoint(state["drafts"]):
            return None
        if first is None:
            return _NOBODY_CHOSE
        name = profile_name_of(first)
        if state["from_file"] == name:
            return None
        if name not in known:
            return f"{_NOBODY_CHOSE} {first} zählt nicht, denn es gibt schon andere Entwürfe."
        if self.read(name) == _in_time(first, _text_of):
            return _NOBODY_CHOSE
        return (
            f"{_NOBODY_CHOSE} {first} zählt nicht mehr, nur noch der Entwurf „{name}“, und der "
            "lautet anders."
        )

    @property
    def corrected_file(self) -> Path | None:
        """Nenne die Datei vom Start, wenn sie inzwischen anders lautet, solange jemand entscheiden
        muss, welches Profil gilt.

        SAFETY: Somebody has corrected it and is about to confirm the old values of the draft
        (B-245).
        """
        file = self._first
        if file is None or not (self._awaits_a_decision or self._state()["active"] is None):
            return None
        return file.path if _bytes_in_time(file.path) not in (file.content, None) else None

    def what_is_undecided(self, first: Path | None) -> list[str]:
        """Nenne, warum nicht feststeht, dass das aktive Profil noch gilt.

        SAFETY: The file named at the start counts only once. Whoever changed a limit in it or named
        the simulator, to try something without danger, moved the machine with the old values (B-31,
        B-263). To say so was not enough: The message got lost, it came without a reason, or an
        activation of something else silenced it (B-258, B-264). And a file that cannot be read may
        have changed as well (B-274).
        """
        return self._reasons_to_ask(self._look_at(first))

    def _reasons_to_ask(self, file: _FirstFile) -> list[str]:
        state = self._read_state()
        if state["active"] is None:
            return []
        reasons = self._reasons_in_the_store(state)
        if self._says_something_else(file, state):
            settled, is_missing = state["settled_file"], file.content is None
            if settled is not None and settled["path"] != file.place:
                reasons.append(
                    f"Beim Start ist eine andere Profildatei genannt als bisher: {file.path}."
                )
                reasons += ["Sie fehlt oder ist nicht zu lesen."] if is_missing else []
            elif is_missing:
                reasons.append(f"Die Profildatei {file.path} fehlt oder ist nicht zu lesen.")
            elif settled is None or settled["sha256"] in (file.digest, None):
                reasons.append(
                    f"Die Profildatei {file.path} lautet anders als das Profil, das gilt."
                )
            else:
                reasons.append(f"Die Profildatei {file.path} ist geändert.")
        return reasons

    def _reasons_in_the_store(self, state: Mapping[str, object]) -> list[str]:
        """Nenne, was am aktiven Profil selbst noch zu entscheiden ist, gleich welche Datei jemand
        beim Start genannt hat."""
        reasons, begun, name = list[str](), state["activating"], str(state["active"])
        if begun is not None:
            # SAFETY: The service ended in the middle of it. The operator takes the new profile for
            # active, and the old one would start (B-266).
            reasons.append(f"Das Aktivieren von „{begun}“ ist nicht zu Ende gekommen.")
        if self._is_changed_by_hand(state):
            # SAFETY: On the screen it is write-protected, for an editor it is not. The machine
            # would move with limits that nobody has read, and the page showed them as in force.
            return [
                *reasons,
                f"Das Profil „{name}“ ist in der Ablage geändert, seit es jemand aktiviert hat.",
            ]
        unseen = self._unconfirmed(name, state)
        if unseen:
            # SAFETY: A new version knows a danger in it that nobody has read about.
            reasons.append(_unread(unseen))
        return reasons

    def _is_changed_by_hand(self, state: Mapping[str, object]) -> bool:
        """Melde, ob in der Datei des aktiven Profils andere Werte stehen als beim Aktivieren."""
        in_force = state["in_force"]
        if state["active"] is None or not isinstance(in_force, Mapping):
            return False
        content = _bytes_if_there(self._path_for(str(state["active"])))
        return content is not None and _digest_of_values(content) != in_force["sha256"]

    def _unconfirmed(self, name: str, state: Mapping[str, object]) -> list[ProfileWarning]:
        """Nenne die Warnungen, die zum aktiven Profil noch niemand bestätigt hat."""
        in_force = state["in_force"]
        confirmed = in_force["confirmed"] if isinstance(in_force, Mapping) else []
        return [one for one in self._warnings_of(name) if one.id not in confirmed]

    def _warnings_of(self, name: str) -> tuple[ProfileWarning, ...]:
        try:
            return load_profile(self._path_for(name)).warnings
        except ProfileValidationError:
            return ()  # Dann startet damit ohnehin nichts, und dort steht, warum.

    def _says_something_else(self, file: _FirstFile, state: Mapping[str, object]) -> bool:
        """Melde, ob mit der Datei etwas gemeint ist, wozu noch niemand etwas gesagt hat."""
        if not file.is_named:
            return False
        in_force = self._content_in_force(state)
        if in_force is not None and file.says(in_force):
            return False
        moves_a_machine = in_force is None or not _is_for_the_simulator(in_force)
        if self._is_by_hand and moves_a_machine and not self._has_decided:
            # SAFETY: Whoever names a file by hand means it now, whatever somebody decided last
            # week. When the simulator was named again, the real machine moved without a word
            # (B-276).
            return True
        settled = state["settled_file"]
        is_as_before = file.is_part_of_the_program and (settled is None or settled["path"] is None)
        if is_as_before and (file.content is None or _is_for_the_simulator(file.content)):
            return False  # Das Programm bringt sie mit, und manches Update ändert sie.
        if settled is None or settled["path"] != file.place:
            return True
        if file.content is None:
            return not settled["is_missing"]
        return file.digest != settled["sha256"]

    def open_question(self) -> str | None:
        """Steht nach ``initialize`` nicht fest, welches Profil gilt, sage, was zu tun ist, und lege
        den Inhalt der Datei als Entwurf bereit."""
        file = self._first
        assert file is not None
        with self.writing:
            reasons, state = self._reasons_to_ask(file), self._read_state()
            self._awaits_a_decision = bool(reasons)
            self._keep_for_the_next_look(file, state, is_settled=not reasons)
            if not reasons:
                return None
            is_about_the_file = self._says_something_else(file, state)
            return " ".join(
                [
                    *reasons,
                    "Die Steuerung startet erst, wenn jemand entschieden hat, welches Profil gilt.",
                    f"Bisher galt „{state['active']}“.",
                    *([self._offer(file)] if is_about_the_file else []),
                    "Unter „Konfiguration“ das richtige prüfen und aktivieren.",
                ]
            )

    @property
    def asks_only_by_hand(self) -> bool:
        """Melde, ob es ohne ``--profile`` nichts zu entscheiden gäbe. Der Dienst nennt immer eine
        Datei, und niemand an der Maschine kann das ändern."""
        return self._is_by_hand and not self._reasons_in_the_store(self._read_state())

    def _keep_for_the_next_look(
        self, file: _FirstFile, state: Mapping[str, object], *, is_settled: bool
    ) -> None:
        """Halte fest, womit der nächste Start die Datei vergleicht."""
        before = state["settled_file"]
        now = before
        if file.is_named and is_settled:
            now = file.record(before)
        elif file.is_named and file.content is not None and before is not None:
            # SAFETY: The question stays, even if the file is gone again at the next start (B-274).
            now = before | {"is_missing": before["is_missing"] and before["path"] != file.place}
        stand = state["in_force"]
        is_complete = isinstance(stand, Mapping) and stand["text"] is not None
        if is_settled and state["active"] is not None and not is_complete:
            stand = self._stand_now(str(state["active"]))  # Früher hielt das niemand fest.
        if (now, stand) != (before, state["in_force"]):
            with suppress(ProfileStoreError):
                self._write_state(**state | {"settled_file": now, "in_force": stand})

    def _stand_now(self, name: str) -> dict[str, object] | None:
        content = _bytes_if_there(self._path_for(name))
        return None if content is None else _stand_of(content, self._warnings_of(name))

    def _offer(self, file: _FirstFile) -> str:
        """Sage, in welchem Profil der Inhalt der Datei steht. Gibt es keines, lege einen Entwurf
        an."""
        if file.content is None:
            return "Ist sie wieder da, sieht „Steuerung neu starten“ noch einmal nach."
        try:
            name = self._same_as(file) or self._draft_of(file)
            is_draft = self.descriptor(name).draft
        except ProfileStoreError as error:
            return f"Der Inhalt der Datei ließ sich nicht als Entwurf ablegen. {error}"
        if is_draft:
            return f"Der Inhalt der Datei liegt als Entwurf „{name}“ bereit."
        return f"Dasselbe steht schon im Profil „{name}“."

    def _same_as(self, file: _FirstFile) -> str | None:
        """Nenne ein Profil mit denselben Werten. Unter einem neuen Namen fehlten seine Werkzeuge
        und Nullpunkte."""
        for name in sorted(self._names(), key=lambda name: (name != file.path.stem.lower(), name)):
            there = replace(file, content=_bytes_if_there(self._path_for(name)))
            if there.digest == file.digest:
                return name
        return None

    def _draft_of(self, file: _FirstFile) -> str:
        assert file.content is not None
        try:
            text = re.sub(r"\r\n?", "\n", file.content.decode("utf-8"))
        except UnicodeDecodeError as error:
            raise ProfileStoreError(
                "Sie ist nicht in UTF-8 gespeichert.", reason="invalid_params"
            ) from error
        state, known, wanted = self._read_state(), self._names(), profile_name_of(file.path)
        name = state["from_file"]
        if name is None or re.fullmatch(rf"{wanted}(-\d+)?", name) is None:
            name = _free_name(wanted, known)  # Unter dem eigenen steht meist, was bisher galt.
        self.put(name, text)
        self._write_state(**state | {"drafts": {*state["drafts"], name}, "from_file": name})
        return name

    def _content_in_force(self, state: Mapping[str, object]) -> bytes | None:
        """Nenne den Inhalt des aktiven Profils. Ist seine Datei weg, gilt, womit es aktiviert
        ist."""
        name = str(state["active"])
        if self._is_readable(name):
            return _bytes_if_there(self._path_for(name))
        text = self._activated_text(state)
        return None if text is None else text.encode()

    def _is_readable(self, name: str) -> bool:
        """Melde, ob in der Datei eines Profils überhaupt etwas zu lesen ist."""
        with suppress(ProfileStoreError):
            return bool(self.read(name).strip())
        return False

    def list(self) -> list[ProfileDescriptor]:
        """Liefere reguläre TOML-Profile mit gespeicherten Statusmarkierungen, und das aktive auch
        ohne seine Datei.

        SAFETY: Without it the page said that no profile was in force and the control stayed off,
        while the machine stood ready to move (B-318).
        """
        state = self._state()
        active = state["active"]
        names = {*self._names(), *([] if active is None else [active])}
        descriptors = [self._describe(name, state) for name in names]
        return sorted(descriptors, key=lambda descriptor: (not descriptor.active, descriptor.name))

    def descriptor(self, name: str) -> ProfileDescriptor:
        """Liefere den Status eines einzelnen gespeicherten Profils."""
        self._require_existing(name)
        return self._describe(name, self._state())

    def _describe(self, name: str, state: Mapping[str, Any]) -> ProfileDescriptor:
        is_active = name == state["active"]
        is_missing = is_active and not self._is_readable(name)
        is_changed = is_active and not is_missing and self._is_changed_by_hand(state)
        return ProfileDescriptor(name, name in state["drafts"], is_active, is_changed, is_missing)

    def read(self, name: str) -> str:
        """Lies unverändertes TOML aus der gesicherten Ablage."""
        return _text_of(self._require_existing(name))

    def read_activated(self, name: str) -> str:
        """Nenne den Wortlaut, mit dem jemand das aktive Profil aktiviert hat.

        SAFETY: That is what the machine works with. Whoever compares his draft with the file that
        somebody has changed since sees no difference where there is one.
        """
        state = self._state()
        text = self._activated_text(state) if name == state["active"] else None
        if text is None:
            self._require_existing(name)
            raise ProfileStoreError(
                f"Mit welchem Wortlaut „{name}“ aktiviert wurde, ist nicht bekannt.",
                reason="not_found",
            )
        return text

    def confirmed_for(self, machine: MachineIdentity) -> Collection[str]:
        """Nenne die Warnungen, die jemand für das geltende Profil bestätigt hat.

        SAFETY: Only for the same machine. What somebody accepts at one he may not want at another.
        """
        in_force = self._state()["in_force"]
        if not isinstance(in_force, Mapping) or self.machine_in_force != machine:
            return ()
        return cast(Collection[str], in_force["confirmed"])

    @property
    def machine_in_force(self) -> MachineIdentity | None:
        """Nenne die Maschine, für die zuletzt ein Profil galt, soweit bekannt.

        SAFETY: Not from the file. If somebody has changed the name in there, nobody would say that
        its zero points and tools stay behind with the old one.
        """
        text = self._activated_text(self._state())
        with suppress(ValueError, LookupError, TypeError):
            values = tomllib.loads(text or "")
            name, kind = values["machine"]["name"], values["controller"]["type"]
            return MachineIdentity(str(name), kind == "sim")
        return None

    @staticmethod
    def _activated_text(state: Mapping[str, object]) -> str | None:
        in_force = state["in_force"]
        text = in_force["text"] if isinstance(in_force, Mapping) else None
        return text if isinstance(text, str) else None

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

    def delete(self, name: str) -> None:
        """Lösche einen Entwurf, auch einen, der sich nicht mehr lesen lässt.

        SAFETY: Never a profile that is in force or ever was. It is what somebody comes back to
        after a trial, and no other copy of it exists.
        """
        path, state = self._require_existing(name), self._state()
        if name not in state["drafts"]:
            raise ProfileStoreError(
                f"„{name}“ gilt oder galt schon einmal und ist geschützt. Löschen lassen sich nur "
                "Entwürfe.",
                reason="invalid_params",
            )
        # Zuerst die Datei: Fehlt danach nur der Vermerk, ist ein neuer Entwurf wieder einer.
        try:
            path.unlink()
        except OSError as error:
            raise ProfileStoreError(
                f"„{name}“ lässt sich nicht löschen. {plain_reason(error)}", reason="internal_error"
            ) from error
        from_file = None if state["from_file"] == name else state["from_file"]
        left = {*state["drafts"]} - {name}
        self._write_state(**state | {"drafts": left, "from_file": from_file})

    def mark_active(
        self, name: str, stand: Mapping[str, object] | None = None
    ) -> ProfileDescriptor:
        """Setze den aktiven Namen erst nach erfolgreichem Laufzeitneustart. ``stand`` nennt, was
        jemand geprüft und bestätigt hat, ohne Angabe alles, was jetzt dasteht."""
        self._require_existing(name)
        state = self._state()
        drafts = set(state["drafts"])
        drafts.discard(name)
        settled = state["settled_file"]
        if self._first is not None and self._first.is_named:
            settled = self._first.record(settled)
        self._write_state(
            active=name,
            drafts=drafts,
            settled_file=settled,
            activating=None,
            in_force=stand or self._stand_now(name),
        )
        self._awaits_a_decision, self._has_decided = False, True
        return self.descriptor(name)

    def begin_activation(self, name: str) -> None:
        """Vermerke, auf welches Profil die Steuerung jetzt wechselt."""
        try:
            state = self._read_state()
        except ProfileStoreError:
            return  # Nach einem Abbruch startet dann ohnehin keine Steuerung.
        self._interrupted = state["activating"]
        self._write_state(**state | {"activating": name})

    def give_up_activation(self) -> None:
        """Vermerke, dass es wieder ist wie davor. War da schon eine Frage offen, bleibt sie es."""
        with suppress(ProfileStoreError):
            self._write_state(**self._read_state() | {"activating": self._interrupted})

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

    def exists(self, name: str) -> bool:
        """Melde, ob es ein Profil dieses Namens gibt."""
        return self._path_for(name).exists() or name in self._state()["drafts"]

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
        settled, begun = raw.get("settled_file"), raw.get("activating")
        return {
            "active": active,
            "drafts": list(dict.fromkeys(drafts)),
            "from_file": name if is_untouched else None,
            "settled_file": _file_record(settled),
            "activating": begun if _is_profile_name(begun) else None,
            "in_force": _stand_record(raw.get("in_force")),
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
        settled_file: Mapping[str, object] | None = None,
        activating: str | EllipsisType | None = ...,
        in_force: Mapping[str, object] | None = None,
    ) -> None:
        """Ohne die letzten drei bleibt es bei dem, was dazu schon dasteht."""
        origin, before = None, self._state()
        if from_file is not None:
            origin = {"name": from_file, "sha256": self._digest(from_file)}
        document = {
            "active": active,
            "drafts": sorted(drafts),
            "from_file": origin,
            "settled_file": settled_file or before["settled_file"],
            "activating": before["activating"] if activating is ... else activating,
            "in_force": in_force or before["in_force"],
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
        temporary_path: Path | None = None
        try:
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=f".{path.name}.", suffix=".tmp", dir=self._root
            )
            temporary_path = Path(temporary_name)
            with os.fdopen(descriptor, "wb", closefd=True) as temporary_file:
                os.fchmod(temporary_file.fileno(), 0o600)
                temporary_file.write(text.encode("utf-8"))
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, path)
            with suppress(OSError):
                sync_directory(self._root)
        except OSError as error:
            text = "Das Maschinenprofil konnte nicht sicher gespeichert werden."
            raise ProfileStoreError(
                f"{text} {plain_reason(error)}", reason="internal_error"
            ) from error
        finally:
            if temporary_path is not None:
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

    def read_activated(self, name: str) -> str:
        """Nenne den Wortlaut, mit dem das aktive Profil aktiviert ist."""
        return self._store.read_activated(name)

    def put(self, name: str, text: str) -> ProfileDescriptor:
        """Speichere einen Entwurf unabhängig von seiner Vollständigkeit. Darf im Thread laufen."""
        with self._writing:
            if name == self._activator.activating:
                # SAFETY: The machine would run with other limits than the file that is about to be
                # marked as active, and the next start of the service would silently use that file.
                raise ProfileStoreError("Das Profil wird gerade aktiviert.", reason="busy")
            return self._store.put(name, text)

    def delete(self, name: str) -> None:
        """Lösche einen Entwurf. Darf im Thread laufen."""
        with self._writing:
            if name == self._activator.activating:
                raise ProfileStoreError("Das Profil wird gerade aktiviert.", reason="busy")
            self._store.delete(name)

    def validate(self, name: str) -> ProfileValidationResult:
        """Prüfe ein gespeichertes Profil vollständig, ohne es zu aktivieren."""
        path = self._store.path_for(name)
        try:
            return self._found(name, load_profile(path))
        except ProfileValidationError as error:
            return ProfileValidationResult(name, errors=error.issues)

    def _found(self, name: str, profile: MachineProfile) -> ProfileValidationResult:
        machine, warnings = self._what_follows(profile)
        return ProfileValidationResult(
            name,
            warnings=warnings,
            machine=machine,
            confirmed=self._store.confirmed_for(profile.identity),
        )

    def content(self, name: str) -> ProfileContent:
        """Nenne, was in einem Profil steht, auch wenn noch etwas fehlt, und was die Prüfung sagt.

        SAFETY: What stands next to a TODO is left out, here and for the check. It is only an
        example, and the check names the field as missing.
        """
        text, descriptor = self._store.read(name), self._store.descriptor(name)
        digest = _sha256(text.encode("utf-8"))
        try:
            found = given(text)
        except ProfileTextError as error:
            return ProfileContent(descriptor, digest, self.validate(name), {}, str(error))
        marked = (still_marked(found.marked_lines),) if found.marked_lines else ()
        try:
            checked = self._found(name, checked_profile(found.values, self._store.path_for(name)))
            if marked:
                checked = ProfileValidationResult(name, errors=marked)
        except ProfileValidationError as error:
            checked = ProfileValidationResult(name, errors=(*marked, *error.issues))
        return ProfileContent(descriptor, digest, checked, found.values)

    def change(
        self,
        name: str,
        source: str | None,
        based_on: str | None,
        changes: Sequence[tuple[str, object]],
    ) -> ProfileContent:
        """Trage einzelne Angaben in einen Entwurf ein oder lege ihn damit an.

        ``source`` ist das Profil, von dem es losgeht, ``None`` ein leeres. ``based_on`` ist die
        Prüfsumme, die der Bediener von ihm vor sich hatte.
        """
        with self._writing:
            if source != name and self._store.exists(name):
                raise ProfileStoreError(
                    f"„{name}“ gibt es schon. Bitte einen anderen Namen wählen.",
                    reason="invalid_params",
                )
            text = EMPTY_PROFILE if source is None else self._store.read(source)
            if source is not None and _sha256(text.encode("utf-8")) != based_on:
                # SAFETY: Somebody else has changed it meanwhile, and nobody would have read that.
                raise ProfileStoreError(
                    f"„{source}“ lautet inzwischen anders. Bitte neu laden und noch einmal ändern.",
                    reason="table_outdated",
                )
            try:
                self.put(name, changed(text, changes))
            except ProfileTextError as error:
                raise ProfileStoreError(str(error), reason="invalid_params") from error
            return self.content(name)

    def _what_follows(
        self, profile: MachineProfile
    ) -> tuple[MachineFacts, tuple[ProfileWarning, ...]]:
        """Nenne die Maschine, deren Daten danach gelten, und was zu bestätigen ist."""
        machine, in_force = self._activator.machines(profile)
        found = (is_another_machine(machine, in_force), will_measure_otherwise(profile, machine))
        return machine, (*(one for one in found if one is not None), *profile.warnings)

    def activate(
        self,
        name: str,
        content: str,
        confirmed: Collection[str] = (),
        *,
        is_the_same_machine: bool = False,
    ) -> ProfileActivationResult:
        """Beginne den Wechsel auf ein vollständiges Profil, dessen Warnungen bestätigt sind.

        ``content`` ist der Wortlaut, den der Bediener geprüft hat. Als aktiv gilt es erst, wenn die
        Steuerung damit wirklich läuft. ``is_the_same_machine`` ist seine Antwort auf die Warnung,
        dass es zu ihrem Namen noch keine Daten gibt.
        """
        # SAFETY: First of all. What follows reads and writes, and with a disk that hangs nobody got
        # a „Stopp“ through for 8 s (B-273). While the machine is off, nothing moves meanwhile.
        refusal = self._activator.refusal()
        if refusal is not None:
            return ProfileActivationResult(name, "rejected", *refusal)
        # SAFETY: Never while a draft is being written, for the same reason as above. Without
        # waiting: Whoever holds the lock may be waiting for the disk.
        if not self._writing.acquire(blocking=False):
            raise ProfileStoreError("Gerade wird ein Profil gespeichert.", reason="busy")
        try:
            return self._activate(name, content, confirmed, is_the_same_machine)
        finally:
            self._writing.release()

    def _activate(
        self, name: str, content: str, confirmed: Collection[str], is_the_same_machine: bool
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
        _, warnings = self._what_follows(profile)
        unseen = [warning for warning in warnings if warning.id not in confirmed]
        if unseen:
            return ProfileActivationResult(
                name=name,
                status="rejected",
                reason="confirmation_required",
                message=_unread(unseen),
            )
        if is_the_same_machine and any(one.asks_for_identity for one in warnings):
            try:
                self._activator.is_the_same_machine(profile)
            except OSError as error:
                # SAFETY: Without them it would start at zero, and he has said that it must not.
                raise ProfileStoreError(
                    f"Die Daten der Maschine ließen sich nicht mitnehmen. {plain_reason(error)}",
                    reason="internal_error",
                ) from error
        is_accepted = False
        stand = _stand_of(content.encode("utf-8"), profile.warnings)
        self._store.begin_activation(name)
        try:
            answer = self._activator.activate_profile(
                name, profile, lambda: self._mark_active(name, stand), self._give_up
            )
            is_accepted = answer.status == "accepted"
            return answer
        finally:
            if not is_accepted:
                self._give_up()

    def _give_up(self) -> None:
        with self._writing:
            self._store.give_up_activation()

    def _mark_active(self, name: str, stand: Mapping[str, object]) -> None:
        # SAFETY: A draft that was being saved just then wrote the old name back. The machine ran
        # with the new limits, and the next start of the service would have used the old ones.
        with self._writing:
            self._store.mark_active(name, stand)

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


def _free_name(wanted: str, taken: Collection[str]) -> str:
    """Hänge eine Nummer an, wenn es den Namen schon gibt."""
    if wanted not in taken:
        return wanted
    numbered = (f"{wanted[:60]}-{number}" for number in itertools.count(2))
    return next(name for name in numbered if name not in taken)


def _text_of(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ProfileStoreError(
            f"{path} lässt sich nicht lesen.", reason="internal_error"
        ) from error


def _is_for_the_simulator(content: bytes) -> bool:
    with suppress(ValueError):
        controller = tomllib.loads(content.decode("utf-8")).get("controller")
        return isinstance(controller, Mapping) and controller.get("type") == "sim"
    return False


def _digest_of_values(content: bytes) -> str:
    """Zwei Dateien mit denselben Werten haben dieselbe Prüfsumme, auch wenn Kommentare,
    Reihenfolge oder Zeilenenden anders sind. Was kein TOML ist, zählt Zeichen für Zeichen."""
    with suppress(ValueError):  # Auch falsches UTF-8 und falsches TOML sind solche.
        values = _with_plain_numbers(tomllib.loads(content.decode("utf-8")))
        content = json.dumps(values, sort_keys=True, default=str).encode()
    return _sha256(content)


def _without_what_json_lacks(value: Any) -> Any:
    """In TOML gibt es auch ein Datum und Unendlich. Beides passt in kein Feld, und die Prüfung
    nennt es."""
    if isinstance(value, Mapping):
        plain = {name: _without_what_json_lacks(one) for name, one in value.items()}
        return {name: one for name, one in plain.items() if one is not None}
    if isinstance(value, list):
        return [_without_what_json_lacks(one) for one in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value if isinstance(value, str | int | float) else None


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _with_plain_numbers(value: object) -> object:
    """320 und 320.0 meinen dasselbe."""
    if isinstance(value, dict):
        return {key: _with_plain_numbers(each) for key, each in value.items()}
    if isinstance(value, list):
        return [_with_plain_numbers(each) for each in value]
    return float(value) if type(value) is int else value


def _stand_of(content: bytes, warnings: Iterable[ProfileWarning]) -> dict[str, object]:
    """So steht in den Metadaten, was jemand aktiviert und dazu bestätigt hat."""
    return {
        "sha256": _digest_of_values(content),
        "confirmed": sorted(warning.id for warning in warnings),
        "text": content.decode("utf-8", errors="replace"),
    }


def _stand_record(value: object) -> dict[str, object] | None:
    """Gib es zurück, wenn es zu gebrauchen ist. Ohne zählt keine Warnung als bestätigt."""
    if not isinstance(value, dict) or not isinstance(value.get("sha256"), str):
        return None
    confirmed = value.get("confirmed")
    if not isinstance(confirmed, list) or not all(isinstance(one, str) for one in confirmed):
        return None
    text = value.get("text")
    return {
        "sha256": value["sha256"],
        "confirmed": confirmed,
        "text": text if isinstance(text, str) else None,
    }


def _file_record(value: object) -> dict[str, object] | None:
    """Gib zurück, was in den Metadaten zur Datei vom Start steht, wenn es zu gebrauchen ist."""
    if not isinstance(value, dict):
        return None
    for key in ("path", "sha256"):
        if value.get(key, 0) is not None and not isinstance(value[key], str):
            return None
    return {key: value.get(key) for key in ("path", "sha256")} | {
        "is_missing": value.get("is_missing") is True
    }


def _bytes_if_there(path: Path) -> bytes | None:
    """Lies eine Datei in jeder Kodierung, auch in einer, die hier nicht gilt."""
    try:
        return path.read_bytes()
    except OSError:
        return None


def _bytes_in_time(path: Path) -> bytes | None:
    """Lies eine Datei, oder gib ``None`` zurück, wenn sie fehlt oder nicht antwortet."""
    with suppress(ProfileStoreError):
        return _in_time(path, _bytes_if_there)
    return None


def _in_time(path: Path, read: Callable[[Path], _Result]) -> _Result:
    """Lies eine Datei, die sonst wo liegt, etwa auf einem Stick oder im Netz.

    SAFETY: With a medium that hangs the service would wait for ever, and nobody would see a screen.
    """
    found: Future[_Result] = Future()

    def look() -> None:
        try:
            found.set_result(read(path))
        except Exception as error:
            found.set_exception(error)

    # Der Thread bleibt dann übrig. Er darf niemanden daran hindern, den Service zu beenden.
    threading.Thread(target=look, daemon=True).start()
    try:
        return found.result(_WAITS_FOR_THE_FILE_SECONDS)
    except TimeoutError as error:
        raise ProfileStoreError(
            f"{path} antwortet nicht. Antwortet sie wieder, sieht „Steuerung neu starten“ noch "
            "einmal nach.",
            reason="internal_error",
        ) from error


def _is_profile_name(name: object) -> bool:
    return isinstance(name, str) and _PROFILE_NAME_PATTERN.fullmatch(name) is not None


def _validate_profile_name(name: str) -> None:
    if not _is_profile_name(name):
        raise ProfileStoreError("Der Profilname ist ungültig.", reason="invalid_params")
