"""Nullpunkte und Parameter von LinuxCNC: Arbeitskopie im Speicher, Sicherung auf der Platte.

LinuxCNC schreibt seine Parameterdatei bei jedem Wechsel der Betriebsart, jeder MDI-Zeile und jedem
Werkzeugwechsel und wartet jedes Mal, bis sie auf der Platte ist (``fdatasync`` in
``Interp::save_parameters``). Ist die Platte gerade beschäftigt, steht ``milltask`` so lange. Nach
0,3 s schaltet dann die Freigabekette ab, und das Werkstück ist verloren (ADR-0024).

Im Speicher kostet das Schreiben nichts. Auf die Platte bringt die Datei der Service, auf den
niemand wartet.

SAFETY: Nach einem Abbruch schreibt LinuxCNC hinein, was es schon gelesen hatte. Ein nie erreichtes
``G92`` wäre sonst nach Not-Aus und Ausschalten des Rechners für immer der Nullpunkt. Auf die Platte
kommt deshalb, was laut Maschinenprozess gilt.

Daneben merkt sich der Service, mit welchem Nullpunktsystem zuletzt gearbeitet wurde: LinuxCNC
selbst weiß nach ``M2`` nur noch von G54. Verlauf, Rücknahme und Rückfrage nach einem Absturz kommen
mit LP-10.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import stat
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from core.errors import SimulatorRuntimeError
from core.machine.offsets import Offsets
from core.operation_log import LOGGER_NAME, FaultLog
from core.state_machine import COORDINATE_SYSTEMS

_LOGGER = logging.getLogger(LOGGER_NAME)
# Liegt unter Linux immer im Speicher. LinuxCNC selbst braucht es auch.
_MEMORY = Path("/dev/shm")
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


class ParametersLostError(SimulatorRuntimeError):
    """LinuxCNC konnte seine Nullpunkte nicht aufschreiben."""

    def __init__(self) -> None:
        super().__init__(
            "LinuxCNC konnte seine Nullpunkte nicht speichern, weil der Arbeitsspeicher voll ist. "
            "Geprüft werden kann so nichts. Bitte den Rechner neu starten und die Nullpunkte "
            "nachsehen."
        )


class ParameterFile:
    """Hält die Datei, die LinuxCNC benutzt, und sichert jede Änderung nach ``stored``."""

    def __init__(
        self,
        stored: Path,
        memory: Path = _MEMORY,
        offsets: Callable[[], Offsets | None] = lambda: None,
    ) -> None:
        """``offsets`` nennt, was gilt, auch noch nach dem Ende von LinuxCNC."""
        self._stored = stored
        self._offsets = offsets
        owner = hashlib.sha256(os.fsencode(stored)).hexdigest()[:16]
        self._directory = memory / f"xoriancnc-{os.getuid()}-{owner}"
        self._saved: bytes | None = None
        # ``open`` und ``close`` kommen aus verschiedenen Threads, manchmal zugleich.
        self._lock = threading.Lock()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None
        self._faults = FaultLog(_LOGGER)
        # Diese drei liest auch der übrige Service.
        self._watching = threading.Lock()
        self._parameters: dict[int, bytes] | None = None
        self._changed_at: dict[str, datetime] = {}
        self._version = 0
        self._wcs_store = stored.with_suffix(".wcs")
        self._last_wcs: str | None = None
        self._saved_wcs: str | None = None

    @property
    def path(self) -> Path:
        """Nenne die Datei, die LinuxCNC benutzt."""
        return self._directory / self._stored.name

    @property
    def _valid(self) -> Path:
        """Dieselbe Datei mit den Nullpunkten, die gelten. Auch sie liegt im Speicher.

        Stirbt der Service im Lauf, schreibt LinuxCNC beim Beenden noch einmal seinen eigenen Stand.
        """
        return self._directory / f"{self._stored.name}.valid"

    @property
    def version(self) -> int:
        """Zählt Änderungen, die eine Bahn verschieben können. Hinkt höchstens 0,25 s nach."""
        with self._watching:
            return self._version

    def read(self) -> bytes:
        """Liefere den jetzigen Inhalt. Solange LinuxCNC noch keinen schrieb, ist er leer.

        SAFETY: A file with holes would mean zero point 0 for whatever is missing. The check would
        calculate with that, the machine with the real one.
        """
        for path in (self.path, self._stored):
            try:
                content = path.read_bytes()
            except FileNotFoundError:
                continue
            content = self._corrected(content)
            self._notice(content)
            return content
        return b""

    def origin_changed_at(self, wcs: str) -> datetime | None:
        """Sage, wann sich dieser Nullpunkt zuletzt änderte, ``None``, wenn vor dem Start."""
        with self._watching:
            moments = [self._changed_at[name] for name in (wcs, _G92) if name in self._changed_at]
        return max(moments, default=None)

    @property
    def last_wcs(self) -> str | None:
        """Nenne das Nullpunktsystem, mit dem zuletzt gearbeitet wurde."""
        with self._watching:
            return self._last_wcs

    def remember_wcs(self, wcs: str) -> None:
        """Merke es dir. Auf die Platte kommt es mit der nächsten Sicherung."""
        with self._watching:
            self._last_wcs = wcs

    def open(self, link: Path) -> None:
        """Lege die Arbeitskopie an und verweise von ``link`` auf ihren Ordner."""
        with self._lock:
            try:
                self._fill_memory()
            except OSError as error:
                # Lieber so als gar nicht: Dann ist es wie ohne Arbeitskopie.
                _LOGGER.warning(
                    "Die Nullpunkte bleiben auf der Platte (%s). Stockt sie, schaltet sich die "
                    "Maschine ab.",
                    error,
                )
                self._directory = self._stored.parent
            link.unlink(missing_ok=True)
            link.symlink_to(self._directory, target_is_directory=True)
            self.read()
            self._recall_wcs()
            self._thread = threading.Thread(target=self._keep_saving, daemon=True)
            self._thread.start()

    def close(self) -> None:
        """Sichere den letzten Stand. Erst aufrufen, wenn LinuxCNC beendet ist."""
        with self._lock:
            if self._thread is None:
                return
            self._stopping.set()
            self._thread.join()
            self._thread = None
            if self._save(last=True) and self._directory != self._stored.parent:
                shutil.rmtree(self._directory, ignore_errors=True)

    def _fill_memory(self) -> None:
        self._stored.parent.mkdir(parents=True, exist_ok=True)
        self._directory.mkdir(mode=0o700, exist_ok=True)
        # In diesem Ordner darf jeder etwas anlegen.
        found = self._directory.lstat()
        if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid():
            raise PermissionError(f"{self._directory} gehört jemand anderem")
        # Kam der vorige Service nicht mehr zum Sichern, liegt hier noch eine Datei, und sie ist die
        # neuere. Unvollständig oder gar nicht da, zählt die von der Platte.
        if self._is_usable(self._valid):
            shutil.copyfile(self._valid, self.path)
        elif self._stored.exists():
            shutil.copyfile(self._stored, self.path)
        self._save()

    @staticmethod
    def _is_usable(path: Path) -> bool:
        return path.exists() and _LAST_ALWAYS_WRITTEN in _parameters_in(path.read_bytes())

    def _keep_saving(self) -> None:
        while not self._stopping.wait(_SAVE_EVERY_SECONDS):
            self._save()

    def _save(self, *, last: bool = False) -> bool:
        """Sichere die Arbeitskopie, falls sie neu ist. Melde, ob die Platte auf dem Stand ist."""
        try:
            content = self._corrected(self.path.read_bytes())
            self._notice(content)
            # Ohne Arbeitskopie schreibt LinuxCNC selbst auf die Platte, solange es läuft.
            has_copy = self._directory != self._stored.parent
            if content != self._saved and (has_copy or last):
                if has_copy:
                    _replace(self._valid, content)
                _write(self._stored, content)
                self._saved = content
            wcs = self.last_wcs
            if wcs is not None and wcs != self._saved_wcs:
                _write(self._wcs_store, wcs.encode("ascii"))
                self._saved_wcs = wcs
        except FileNotFoundError:
            pass  # LinuxCNC hat noch keine geschrieben.
        except (OSError, ParametersLostError) as error:
            self._faults.report("Die Nullpunkte ließen sich nicht sichern", error)
            return False
        return True

    def _corrected(self, content: bytes) -> bytes:
        """Setze das aktive Nullpunktsystem und G92 ein, die laut Maschinenprozess gelten."""
        offsets = self._offsets()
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

    def _recall_wcs(self) -> None:
        try:
            stored = self._wcs_store.read_text(encoding="ascii", errors="replace").strip()
        except OSError:
            return
        if stored in COORDINATE_SYSTEMS:
            self._saved_wcs = stored
            self.remember_wcs(stored)

    def _notice(self, content: bytes) -> None:
        """Merke dir, welcher Nullpunkt sich seit dem letzten Mal geändert hat."""
        parameters = _parameters_in(content)
        if _LAST_ALWAYS_WRITTEN not in parameters:
            raise ParametersLostError
        # Welches System gilt, sagt schon der Status.
        parameters.pop(_ACTIVE_SYSTEM, None)
        with self._watching:
            before, self._parameters = self._parameters, parameters
            if before is None or before == parameters:
                return
            self._version += 1
            now = datetime.now(UTC)
            for name, numbers in _ORIGINS.items():
                if any(before.get(number) != parameters.get(number) for number in numbers):
                    self._changed_at[name] = now


def _parameters_in(content: bytes) -> dict[int, bytes]:
    return {int(number): value for number, value in _PARAMETER.findall(content)}


def _write(path: Path, content: bytes) -> None:
    """Ersetze eine Datei auf der Platte, ohne dass je eine halbe zu sehen ist."""
    _replace(path, content, wait_for_the_disk=True)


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
