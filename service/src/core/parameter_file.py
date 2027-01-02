"""Nullpunkte und Parameter von LinuxCNC: Arbeitskopie im Speicher, Sicherung auf der Platte.

LinuxCNC schreibt seine Parameterdatei bei jedem Wechsel der Betriebsart, jeder MDI-Zeile und jedem
Werkzeugwechsel und wartet jedes Mal, bis sie auf der Platte ist (``fdatasync`` in
``Interp::save_parameters``). Ist die Platte gerade beschäftigt, steht ``milltask`` so lange. Nach
0,3 s schaltet dann die Freigabekette ab, und das Werkstück ist verloren (ADR-0024).

Im Speicher kostet das Schreiben nichts. Den Ordner dafür legt der Starter an
(:mod:`core.machine.starter`), und der Service liest dort nur. Er bringt die Datei dann auf die
Platte, denn auf ihn wartet niemand.

SAFETY: Nach einem Abbruch schreibt LinuxCNC hinein, was es schon gelesen hatte. Ein nie erreichtes
``G92`` wäre sonst nach Not-Aus und Ausschalten des Rechners für immer der Nullpunkt. Neben der
Datei von LinuxCNC liegt deshalb eine zweite mit dem, was laut Maschinenprozess gilt. Sie folgt
jeder Änderung sofort, und nur sie kommt auf die Platte und in den nächsten Lauf.

Daneben liegt, was davon der Bediener kennt, siehe :mod:`core.zero_points`, und was sich der Service
sonst zur Maschine merkt (:mod:`core.machine_notes`). Alles davon kommt auf demselben Weg auf die
Platte.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import stat
import threading
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from core.durable import sync_directory
from core.errors import SimulatorRuntimeError, plain_reason
from core.machine.offsets import Offsets
from core.machine_notes import MachineNotes, Notes
from core.operation_log import LOGGER_NAME, FaultLog
from core.state_machine import COORDINATE_SYSTEMS
from core.work_place import WorkPlaces
from core.zero_history import Record, ZeroHistory
from core.zero_points import Doubt, Known, ZeroPointMemory, ZeroPoints

_LOGGER = logging.getLogger(LOGGER_NAME)
# Liegt unter Linux immer im Speicher. LinuxCNC selbst braucht es auch.
MEMORY = Path("/dev/shm")
_LOOK_EVERY_SECONDS = 0.02
_SAVE_EVERY_SECONDS = 0.25

# So nummeriert LinuxCNC seine Parameter: 5210 bis 5219 ist G92, 5220 das aktive Nullpunktsystem,
# und ab 5221 folgt je System ein Block von 20.
_PARAMETER = re.compile(rb"^(\d+)\s+(\S+)", re.MULTILINE)
_ACTIVE_SYSTEM = 5220
_G92 = "g92"
# LinuxCNC schreibt sechs Stellen. Was näher beieinander liegt, ist gerundet.
_ROUNDING = 2e-6
# LinuxCNC schreibt seine Parameter der Reihe nach. Fehlt der letzte, passte die Datei nicht mehr in
# den Speicher. Es bemerkt das selbst nicht und legt auch eine leere an.
_LAST_ALWAYS_WRITTEN = 5390


_MEASURED_ON_THE_TABLE: Mapping[str, Any] = {
    "length_reference": None,
    "toolsetter_reference": None,
    "places": WorkPlaces(),
}
"""So wenig weiß der Service noch, wenn dieselbe Zahl vielleicht eine andere Stelle meint."""


class ParametersLostError(SimulatorRuntimeError):
    """LinuxCNC konnte seine Nullpunkte nicht aufschreiben."""

    def __init__(self) -> None:
        super().__init__(
            "LinuxCNC konnte seine Nullpunkte nicht speichern, weil der Arbeitsspeicher voll ist. "
            "Geprüft werden kann so nichts. Bitte den Rechner neu starten und die Nullpunkte "
            "nachsehen."
        )


class StoredParametersError(SimulatorRuntimeError):
    """Die gesicherten Nullpunkte sind beschädigt."""

    def __init__(self, path: Path) -> None:
        super().__init__(
            f"Die gesicherten Nullpunkte in {path} sind unvollständig. Bitte aus einer Sicherung "
            "zurückspielen oder umbenennen und die Steuerung neu starten. Ohne diese Datei stehen "
            "alle Nullpunkte auf 0."
        )


@dataclass
class _Kept:
    """Etwas, das neben den Nullpunkten auf die Platte kommt, sobald es sich ändert."""

    path: Path
    current: Callable[[], Any]
    """``None``: Noch gibt es nichts."""
    saved: Any = None

    def save(self) -> None:
        now = self.current()
        if now is not None and now != self.saved:
            _write(self.path, now.as_text())
            self.saved = now


class ParameterFile:
    """Hält die Datei, die LinuxCNC benutzt, und sichert jede Änderung nach ``stored``."""

    def __init__(
        self,
        stored: Path,
        memory: Path = MEMORY,
        in_force: Callable[[], tuple[Offsets | None, object]] = lambda: (None, None),
        measured_with: str | None = None,
    ) -> None:
        """``in_force`` nennt, was gilt, auch noch nach dem Ende von LinuxCNC, und aus demselben
        Status die letzte MDI-Zeile, die bis zu ihrem Ende gelaufen ist. ``measured_with``
        kennzeichnet die Achsen, siehe ``machine_data.measured_with``."""
        self._stored = stored
        self._in_force = in_force
        self._measured_with = measured_with
        self._directory = folder_in_memory(stored, memory)
        self._path: Path | None = None
        self._seen: object = None
        """Daran ist zu erkennen, ob sich seit dem letzten Blick etwas geändert hat."""
        self._content: bytes | None = None
        """Was gilt. So steht es auch in ``_valid``, außer dort war kein Platz."""
        self._is_copy_behind = False
        self._saved: bytes | None = None
        # ``open`` und ``close`` kommen aus verschiedenen Threads, manchmal zugleich.
        self._lock = threading.Lock()
        self._stopping = threading.Event()
        self._saving = threading.Lock()
        self._threads: list[threading.Thread] = []
        self._faults = FaultLog(_LOGGER)
        # Diese beiden liest auch der übrige Service.
        self._watching = threading.Lock()
        self._parameters: dict[int, bytes] | None = None
        self._version = 0
        self.zero_points = ZeroPointMemory()
        """Was der Bediener kennt. Bei jedem Blick in die Datei folgt es ihr."""
        self.history = ZeroHistory()
        """Was sich wann wodurch geändert hat. Auch er folgt ihr."""
        self._not_followed: str | None = None
        self._not_saved: str | None = None
        self._is_ready = False
        """Die Steuerung lief damit. Davor hat niemand etwas ändern können."""
        self._lost_power = False
        """Beim vorigen Mal ging der Rechner einfach aus."""
        self.notes = MachineNotes()
        self._known = _Kept(stored.with_suffix(".known"), lambda: self.zero_points.known)
        self._notes = _Kept(stored.with_suffix(".notes"), lambda: self.notes.now)
        self._history = _Kept(stored.with_suffix(".history"), lambda: self.history.record)
        # Steht nur da, solange die Steuerung läuft. Ist er beim nächsten Start noch da, ging der
        # Rechner einfach aus.
        self._left_open = stored.with_suffix(".open")

    @property
    def problem(self) -> str | None:
        """Sage, warum sich gerade nichts festhalten oder sichern lässt."""
        return self._not_followed or self._not_saved

    @property
    def path(self) -> Path | None:
        """Nenne die Datei, die LinuxCNC benutzt. An der Maschine gehört sie einem anderen Konto."""
        return self._path

    @property
    def _valid(self) -> Path:
        """Dieselbe Datei mit den Nullpunkten, die gelten, in einem eigenen Ordner im Speicher."""
        return self._directory / _valid_name(self._stored)

    @property
    def version(self) -> int:
        """Zählt Änderungen, die eine Bahn verschieben können."""
        with self._watching:
            return self._version

    def read(self) -> bytes:
        """Liefere den jetzigen Inhalt. Solange LinuxCNC noch keinen schrieb, ist er leer.

        SAFETY: A file with holes would mean zero point 0 for whatever is missing. The check would
        calculate with that, the machine with the real one.
        """
        for path in filter(None, (self.path, self._stored)):
            try:
                content = path.read_bytes()
            except FileNotFoundError:
                continue
            offsets, finished = self._in_force()
            content = _corrected(content, offsets)
            self._notice(content, finished)
            return content
        return b""

    def stored_notes(self) -> Notes:
        """Lies die Notizen vom letzten Mal, schon bevor ``open`` sie braucht."""
        with suppress(OSError):
            return Notes.from_text(self._notes.path.read_bytes()) or Notes()
        return Notes()

    def prepare(self) -> bytes:
        """Erinnere dich an das letzte Mal und nenne, womit LinuxCNC beginnen soll."""
        with self._lock:
            self._recall()
            try:
                self._directory.mkdir(mode=0o700, exist_ok=True)
                # In diesem Ordner darf jeder etwas anlegen.
                found = self._directory.lstat()
                if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid():
                    raise PermissionError(f"{self._directory} gehört jemand anderem")
                return self._begin_with()
            except OSError as error:
                # Lieber so als gar nicht: Dann steht auf der Platte erst am Ende, was gilt.
                _LOGGER.warning("Die Nullpunkte lassen sich nicht zwischenspeichern (%s).", error)
                self._directory = self._stored.parent
                return self._begin_with()

    def open(self, place: Path) -> None:
        """Folge ab jetzt der Datei, die LinuxCNC in den Ordner ``place`` schreibt."""
        with self._lock:
            self._path = place / self._stored.name
            self._leave_a_mark()
            self._follow()
            self._save()
            for work, seconds in (
                (self._follow, _LOOK_EVERY_SECONDS),
                # SAFETY: On its own. A disk that hangs must not keep the valid copy from following.
                (self._save, _SAVE_EVERY_SECONDS),
            ):
                thread = threading.Thread(target=self._repeat, args=(work, seconds), daemon=True)
                self._threads.append(thread)
                thread.start()

    def control_is_ready(self) -> None:
        """Die Steuerung läuft. Ab jetzt gilt, was hier steht, auch über den nächsten Neustart.

        SAFETY: Not before. An activation that failed had noted the axes of the new profile. The old
        one ran again, and all of its zero points and the reference height were in doubt.
        """
        self._is_ready = True

    def save_now(self) -> str | None:
        """Sichere sofort und nenne, was dagegen spricht. Kann auf die Platte warten."""
        self._save()
        return self._not_saved

    def close(self) -> None:
        """Sichere den letzten Stand. Erst aufrufen, wenn LinuxCNC beendet ist."""
        with self._lock:
            if not self._threads:
                return
            self._stopping.set()
            for thread in self._threads:
                thread.join()
            self._threads.clear()
            followed, saved = self._follow(), self._save()
            if followed and saved:
                if self._is_ready or not self._lost_power:  # Sonst hat noch niemand davon gehört.
                    self._left_open.unlink(missing_ok=True)
                if self._has_copy:
                    shutil.rmtree(self._directory, ignore_errors=True)

    def _begin_with(self) -> bytes:
        """Lies, was zuletzt galt, und bringe es auf die Platte, falls es dort noch fehlt."""
        self._stored.parent.mkdir(parents=True, exist_ok=True)
        # Kam der vorige Service nicht mehr zum Sichern, liegt hier noch eine Datei, und sie ist die
        # neuere. Unvollständig oder gar nicht da, zählt die von der Platte.
        if _is_usable(self._valid):
            content = self._valid.read_bytes()
            # SAFETY: First to the disk, then away with it. Otherwise this copy would be an old one
            # by the next start.
            with suppress(OSError):
                _write(self._stored, content)
                self._valid.unlink()
            return content
        if not self._stored.exists():
            return b""
        if not _is_usable(self._stored):
            # SAFETY: LinuxCNC would take 0 for whatever is missing.
            raise StoredParametersError(self._stored)
        return self._stored.read_bytes()

    @property
    def _has_copy(self) -> bool:
        """Melde, ob das, was gilt, auch im Speicher liegt. Dort übersteht es einen Absturz."""
        return self._directory != self._stored.parent

    def _repeat(self, work: Callable[[], bool], seconds: float) -> None:
        while not self._stopping.wait(seconds):
            work()

    def _follow(self) -> bool:
        """Halte fest, was jetzt gilt, falls sich etwas geändert hat. Melde, ob das ging."""
        path = self.path
        if path is None:
            return True
        try:
            stamp, (offsets, finished) = path.stat(), self._in_force()
            seen = (offsets, finished, stamp.st_ino, stamp.st_mtime_ns, stamp.st_size)
            if seen == self._seen and not self.zero_points.is_behind:
                return True
            content = _corrected(path.read_bytes(), offsets)
            self._notice(content, finished)
            if content != self._content or self._is_copy_behind:
                # Zuerst das hier: Auf die Platte kommt es auch, wenn im Speicher kein Platz ist.
                self._content = content
                self._keep_copy(content)
            self._seen = seen
        except FileNotFoundError:
            pass  # LinuxCNC hat noch keine geschrieben.
        except (OSError, ParametersLostError) as error:
            self._faults.report("Die Nullpunkte ließen sich nicht festhalten", error)
            self._not_followed = str(error)
            return False
        self._not_followed = None
        return True

    def _keep_copy(self, content: bytes) -> None:
        """Lege im Speicher ab, was gilt.

        SAFETY: Or nothing at all. After a crash this copy counts as the newer one, and an old one
        would take back what has reached the disk meanwhile.
        """
        if not self._has_copy:
            return
        self._is_copy_behind = True
        try:
            _replace(self._valid, content)
        except OSError:
            with suppress(OSError):
                self._valid.unlink(missing_ok=True)
            raise
        self._is_copy_behind = False

    def _save(self) -> bool:
        """Bringe auf die Platte, was gilt. Melde, ob sie auf dem Stand ist."""
        if not self._is_ready:
            return True
        with self._saving:
            content = self._content
            try:
                if content is not None and content != self._saved:
                    _write(self._stored, content)
                    self._saved = content
                for kept in (self._known, self._history, self._notes):
                    kept.save()
            except OSError as error:
                self._faults.report("Die Nullpunkte ließen sich nicht sichern", error)
                self._not_saved = (
                    f"Die letzten Änderungen stehen noch nicht auf der Platte. "
                    f"{plain_reason(error)} Geht jetzt der Strom weg, fehlen sie."
                )
                return False
            self._not_saved = None
            return True

    def _recall(self) -> None:
        """Beginne mit dem, was vom letzten Mal dasteht."""
        with suppress(OSError):
            self._known.saved = Known.from_text(self._known.path.read_bytes())
        # SAFETY: Zero points without a readable note are nobody's. Only where there are none yet,
        # there is nothing to forget.
        is_first_time = not self._stored.exists() and not self._valid.exists()
        doubt = self._doubt()
        self.zero_points.recall(self._known.saved, is_first_time=is_first_time, doubt=doubt)
        with suppress(OSError):
            self._history.saved = Record.from_text(self._history.path.read_bytes())
        self.history.recall(self._history.saved, has_other_axes=doubt == "axes")

    def _doubt(self) -> Doubt | None:
        """Sage, warum jeder Nullpunkt noch einmal zu bestätigen ist, falls es einen Grund gibt."""
        # SAFETY: The copy in memory outlives a crash of the service. If it is gone as well, the
        # computer went out, and what was set last may be missing.
        self._lost_power = self._left_open.exists() and not _is_usable(self._valid)
        found = None
        with suppress(OSError):
            found = self._notes.path.read_bytes()
        self._notes.saved = None if found is None else Notes.from_text(found)
        notes = self._notes.saved or Notes()
        self.notes.recall(notes)
        self.notes.change(measured_with=self._measured_with, is_from_older=False, is_restored=False)
        if notes.is_restored:
            # SAFETY: The backup may be weeks old. Since then somebody has clamped another part.
            self.notes.change(**_MEASURED_ON_THE_TABLE)
            return "restored"
        if notes.is_from_older:
            # SAFETY: He went back to the older version, chose G55 there and came back. The zero
            # points of the day of the update were in force again, without a word (B-309).
            self.notes.change(**_MEASURED_ON_THE_TABLE)
            return "older"
        # Ohne Notizen stammt alles aus einer Fassung, in der jedes Profil seine eigenen Daten
        # hatte. Sie sind mit denselben Achsen gemessen.
        if found is not None and notes.measured_with != self._measured_with:
            # SAFETY: The fixed point lies at another height then, and every length measured against
            # the old one would be off. And nobody knows any more where the parts stand.
            self.notes.change(**_MEASURED_ON_THE_TABLE)
            return "axes"
        if self._lost_power:
            # Was in der letzten Sekunde dazukam, steht vielleicht nicht auf der Platte.
            self.notes.change(places=replace(notes.places, is_complete=False))
            return "power"
        return None

    def _leave_a_mark(self) -> None:
        """Vermerke auf der Platte, dass die Steuerung läuft."""
        try:
            self._left_open.touch()
            sync_directory(self._left_open.parent)
        except OSError as error:
            self._faults.report("Dass die Steuerung läuft, ließ sich nicht vermerken", error)

    def _notice(self, content: bytes, finished: object) -> None:
        """Halte fest, was sich seit dem letzten Mal geändert hat."""
        parameters = _parameters_in(content)
        if _LAST_ALWAYS_WRITTEN not in parameters:
            raise ParametersLostError
        now = ZeroPoints.read(content)
        self.zero_points.follow(now, finished)
        self.history.follow(now)
        # Welches System gilt, sagt schon der Status.
        parameters.pop(_ACTIVE_SYSTEM, None)
        with self._watching:
            before, self._parameters = self._parameters, parameters
            if before is not None and before != parameters:
                self._version += 1


def folder_in_memory(stored: Path, memory: Path = MEMORY) -> Path:
    """Nenne den Ordner, in dem LinuxCNC statt auf der Platte arbeitet."""
    owner = hashlib.sha256(os.fsencode(stored)).hexdigest()[:16]
    return memory / f"xoriancnc-{os.getuid()}-{owner}"


def newest_copy(stored: Path, memory: Path = MEMORY) -> Path:
    """Nenne die Datei mit dem letzten Stand: die auf der Platte oder, wenn der Service nicht mehr
    zum Sichern kam, die im Speicher."""
    valid = folder_in_memory(stored, memory) / _valid_name(stored)
    return valid if _is_usable(valid) else stored


def _valid_name(stored: Path) -> str:
    return f"{stored.name}.valid"


def _is_usable(path: Path) -> bool:
    return path.exists() and _LAST_ALWAYS_WRITTEN in _parameters_in(path.read_bytes())


def _corrected(content: bytes, offsets: Offsets | None) -> bytes:
    """Setze das aktive Nullpunktsystem und G92 ein, die laut Maschinenprozess gelten."""
    if offsets is None:
        return content
    origin, shift = _ORIGINS[offsets.wcs], _ORIGINS[_G92]
    wanted: dict[int, float] = {
        _ACTIVE_SYSTEM: offsets.system,
        **dict(zip(origin, offsets.origin, strict=False)),
        origin[-1]: offsets.rotation_deg,
        shift[0]: float(any(offsets.g92)),
    }
    if any(offsets.g92):
        wanted |= zip(shift[1:], offsets.g92, strict=False)

    def correct(line: re.Match[bytes]) -> bytes:
        value = wanted.get(int(line[1]))
        if value is None or abs(float(line[2]) - value) < _ROUNDING:
            return line[0]
        return b"%s\t%.6f" % (line[1], value)

    return _PARAMETER.sub(correct, content)


def _parameters_in(content: bytes) -> dict[int, bytes]:
    return {int(number): value for number, value in _PARAMETER.findall(content)}


def _write(path: Path, content: bytes) -> None:
    """Ersetze eine Datei auf der Platte, ohne dass je eine halbe zu sehen ist."""
    _replace(path, content, wait_for_the_disk=True)
    with suppress(OSError):
        sync_directory(path.parent)


def _replace(path: Path, content: bytes, *, wait_for_the_disk: bool = False) -> None:
    temporary = path.with_name(f"{path.name}.saving")
    with temporary.open("wb") as file:
        file.write(content)
        if wait_for_the_disk:
            file.flush()
            os.fsync(file.fileno())
    temporary.replace(path)


_ORIGINS = {
    _G92: range(5210, 5220),
    **{
        wcs: range(5221 + 20 * place, 5231 + 20 * place)
        for place, wcs in enumerate(COORDINATE_SYSTEMS)
    },
}
"""Zu jedem Nullpunkt die Parameter, die ihn beschreiben: neun Achsen, am Ende die Drehung. Bei G92
steht zuerst, ob es gilt, und dann kommen die Achsen."""
