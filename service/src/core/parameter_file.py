"""Nullpunkte und Parameter von LinuxCNC: Arbeitskopie im Speicher, Sicherung auf der Platte.

LinuxCNC schreibt seine Parameterdatei bei jedem Wechsel der Betriebsart, jeder MDI-Zeile und jedem
Werkzeugwechsel und wartet jedes Mal, bis sie auf der Platte ist (``fdatasync`` in
``Interp::save_parameters``). Ist die Platte gerade beschäftigt, steht ``milltask`` so lange. Nach
0,3 s schaltet dann die Freigabekette ab, und das Werkstück ist verloren (ADR-0024).

Im Speicher kostet das Schreiben nichts. Auf die Platte bringt die Datei der Service, auf den
niemand wartet.

SAFETY: Nach einem Abbruch schreibt LinuxCNC hinein, was es schon gelesen hatte. Ein nie erreichtes
``G92`` wäre sonst nach Not-Aus und Ausschalten des Rechners für immer der Nullpunkt. Neben der
Datei von LinuxCNC liegt deshalb eine zweite mit dem, was laut Maschinenprozess gilt. Sie folgt
jeder Änderung sofort, und nur sie kommt auf die Platte und in den nächsten Lauf.

Daneben merkt sich der Service, mit welchem Nullpunktsystem zuletzt gearbeitet wurde und wie weit
G52 und G92 dabei alles verschoben: LinuxCNC selbst weiß nach ``M2`` nur noch von G54, und nach
einem Stopp bleibt eine Verschiebung einfach stehen. Verlauf, Rücknahme und Rückfrage nach einem
Absturz kommen mit LP-10.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import stat
import tempfile
import threading
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

from core.durable import sync_directory
from core.errors import SimulatorRuntimeError
from core.machine.offsets import Offsets, Vector
from core.operation_log import LOGGER_NAME, FaultLog
from core.state_machine import COORDINATE_SYSTEMS

_LOGGER = logging.getLogger(LOGGER_NAME)
# Liegt unter Linux immer im Speicher. LinuxCNC selbst braucht es auch.
_MEMORY = Path("/dev/shm")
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
        self._run_directory = self._directory
        self._seen: object = None
        """Daran ist zu erkennen, ob sich seit dem letzten Blick etwas geändert hat."""
        self._content: bytes | None = None
        """Steht so in ``_valid``."""
        self._saved: bytes | None = None
        # ``open`` und ``close`` kommen aus verschiedenen Threads, manchmal zugleich.
        self._lock = threading.Lock()
        self._stopping = threading.Event()
        self._threads: list[threading.Thread] = []
        self._faults = FaultLog(_LOGGER)
        # Diese drei liest auch der übrige Service.
        self._watching = threading.Lock()
        self._parameters: dict[int, bytes] | None = None
        self._changed_at: dict[str, datetime] = {}
        self._version = 0
        self._start_store = stored.with_suffix(".wcs")
        """Womit zuletzt ein Programm begann: das Nullpunktsystem, darunter die Verschiebung."""
        self._last_wcs: str | None = None
        self._last_shift: Vector | None = None
        self._saved_start: bytes | None = None

    @property
    def path(self) -> Path:
        """Nenne die Datei, die LinuxCNC benutzt."""
        return self._run_directory / self._stored.name

    @property
    def _valid(self) -> Path:
        """Dieselbe Datei mit den Nullpunkten, die gelten. Auch sie liegt im Speicher."""
        return self._directory / f"{self._stored.name}.valid"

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

    @property
    def last_shift(self) -> Vector | None:
        """Nenne, wie weit G52 und G92 beim letzten Start alles verschoben, ``None`` ohne einen."""
        with self._watching:
            return self._last_shift

    def remember_shift(self, shift: Vector) -> None:
        """Merke es dir. Auf die Platte kommt es mit der nächsten Sicherung."""
        with self._watching:
            self._last_shift = shift

    @property
    def _last_start(self) -> bytes | None:
        with self._watching:
            wcs, shift = self._last_wcs, self._last_shift
        if wcs is None:
            return None
        lines = [wcs] if shift is None else [wcs, " ".join(f"{value:.6f}" for value in shift)]
        return "\n".join(lines).encode("ascii")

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
                self._directory = self._run_directory = self._stored.parent
            link.unlink(missing_ok=True)
            link.symlink_to(self._run_directory, target_is_directory=True)
            self.read()
            self._recall_last_start()
            for work, seconds in (
                (self._follow, _LOOK_EVERY_SECONDS),
                # SAFETY: On its own. A disk that hangs must not keep the valid copy from following.
                (self._save, _SAVE_EVERY_SECONDS),
            ):
                thread = threading.Thread(target=self._repeat, args=(work, seconds), daemon=True)
                self._threads.append(thread)
                thread.start()

    def close(self) -> None:
        """Sichere den letzten Stand. Erst aufrufen, wenn LinuxCNC beendet ist."""
        with self._lock:
            if not self._threads:
                return
            self._stopping.set()
            for thread in self._threads:
                thread.join()
            self._threads.clear()
            followed, saved = self._follow(), self._save(last=True)
            if followed and saved and self._has_copy:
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
        source = self._stored
        if self._is_usable(self._valid):
            source = self._valid
            # SAFETY: First to the disk, then away with it. If there is no room in the memory below,
            # LinuxCNC works on the disk, and by the next start this copy would be an old one.
            with suppress(OSError):
                _write(self._stored, source.read_bytes())
                source.unlink()
                source = self._stored
        if source.exists() and not self._is_usable(source):
            # SAFETY: LinuxCNC would take 0 for whatever is missing.
            raise StoredParametersError(source)
        # SAFETY: Every run has its own directory. After a crash of the service LinuxCNC still ends,
        # and then it writes once more what it has read ahead. That must not reach this file.
        self._run_directory = Path(tempfile.mkdtemp(prefix="run-", dir=self._directory))
        if source.exists():
            shutil.copyfile(source, self.path)
        self._follow()
        self._save()

    @staticmethod
    def _is_usable(path: Path) -> bool:
        return path.exists() and _LAST_ALWAYS_WRITTEN in _parameters_in(path.read_bytes())

    @property
    def _has_copy(self) -> bool:
        """Melde, ob LinuxCNC im Speicher schreibt. Sonst schreibt es selbst auf die Platte."""
        return self._directory != self._stored.parent

    def _repeat(self, work: Callable[[], bool], seconds: float) -> None:
        while not self._stopping.wait(seconds):
            work()

    def _follow(self) -> bool:
        """Halte fest, was jetzt gilt, falls sich etwas geändert hat. Melde, ob das ging."""
        try:
            stamp = self.path.stat()
            seen = (self._offsets(), stamp.st_ino, stamp.st_mtime_ns, stamp.st_size)
            if seen == self._seen:
                return True
            content = self._corrected(self.path.read_bytes())
            self._notice(content)
            if content != self._content:
                if self._has_copy:
                    _replace(self._valid, content)
                self._content = content
            self._seen = seen
        except FileNotFoundError:
            pass  # LinuxCNC hat noch keine geschrieben.
        except (OSError, ParametersLostError) as error:
            self._faults.report("Die Nullpunkte ließen sich nicht festhalten", error)
            return False
        return True

    def _save(self, *, last: bool = False) -> bool:
        """Bringe auf die Platte, was gilt. Melde, ob sie auf dem Stand ist."""
        content, start = self._content, self._last_start
        try:
            if content is not None and content != self._saved and (self._has_copy or last):
                _write(self._stored, content)
                self._saved = content
            if start is not None and start != self._saved_start:
                _write(self._start_store, start)
                self._saved_start = start
        except OSError as error:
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

    def _recall_last_start(self) -> None:
        try:
            stored = self._start_store.read_bytes()
        except OSError:
            return
        wcs, _, shift = stored.decode("ascii", errors="replace").strip().partition("\n")
        if wcs in COORDINATE_SYSTEMS:
            self._saved_start = stored
            self.remember_wcs(wcs)
            # Bis zu dieser Fassung stand dort nur das Nullpunktsystem.
            with suppress(ValueError):
                x, y, z = map(float, shift.split())
                self.remember_shift((x, y, z))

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
