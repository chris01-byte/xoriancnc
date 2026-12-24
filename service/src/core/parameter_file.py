"""Nullpunkte und Parameter von LinuxCNC: Arbeitskopie im Speicher, Sicherung auf der Platte.

LinuxCNC schreibt seine Parameterdatei bei jedem Wechsel der Betriebsart, jeder MDI-Zeile und jedem
Werkzeugwechsel und wartet jedes Mal, bis sie auf der Platte ist (``fdatasync`` in
``Interp::save_parameters``). Ist die Platte gerade beschäftigt, steht ``milltask`` so lange. Nach
0,3 s schaltet dann die Freigabekette ab, und das Werkstück ist verloren (ADR-0024).

Im Speicher kostet das Schreiben nichts. Auf die Platte bringt die Datei der Service, auf den
niemand wartet. Verlauf, Rücknahme und Rückfrage nach einem Absturz kommen mit LP-10.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import stat
import threading
from pathlib import Path

from core.operation_log import LOGGER_NAME, FaultLog

_LOGGER = logging.getLogger(LOGGER_NAME)
# Liegt unter Linux immer im Speicher. LinuxCNC selbst braucht es auch.
_MEMORY = Path("/dev/shm")
_SAVE_EVERY_SECONDS = 0.25


class ParameterFile:
    """Hält die Datei, die LinuxCNC benutzt, und sichert jede Änderung nach ``stored``."""

    def __init__(self, stored: Path, memory: Path = _MEMORY) -> None:
        self._stored = stored
        owner = hashlib.sha256(os.fsencode(stored)).hexdigest()[:16]
        self._directory = memory / f"xoriancnc-{os.getuid()}-{owner}"
        self._saved: bytes | None = None
        # ``open`` und ``close`` kommen aus verschiedenen Threads, manchmal zugleich.
        self._lock = threading.Lock()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None
        self._faults = FaultLog(_LOGGER)

    @property
    def path(self) -> Path:
        """Nenne die Datei, die LinuxCNC benutzt."""
        return self._directory / self._stored.name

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
            if self._directory != self._stored.parent:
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
            if self._save():
                shutil.rmtree(self._directory, ignore_errors=True)

    def _fill_memory(self) -> None:
        self._stored.parent.mkdir(parents=True, exist_ok=True)
        self._directory.mkdir(mode=0o700, exist_ok=True)
        # In diesem Ordner darf jeder etwas anlegen.
        found = self._directory.lstat()
        if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid():
            raise PermissionError(f"{self._directory} gehört jemand anderem")
        if self.path.exists() and self.path.stat().st_size > 0:
            # Der vorige Service kam nicht mehr zum Sichern. Diese Datei ist also die neuere.
            self._save()
        elif self._stored.exists():
            shutil.copyfile(self._stored, self.path)

    def _keep_saving(self) -> None:
        while not self._stopping.wait(_SAVE_EVERY_SECONDS):
            self._save()

    def _save(self) -> bool:
        """Sichere die Arbeitskopie, falls sie neu ist. Melde, ob die Platte auf dem Stand ist."""
        try:
            content = self.path.read_bytes()
            if content and content != self._saved:
                temporary = self._stored.with_suffix(".saving")
                with temporary.open("wb") as file:
                    file.write(content)
                    file.flush()
                    os.fsync(file.fileno())
                temporary.replace(self._stored)
                self._saved = content
        except FileNotFoundError:
            pass  # LinuxCNC hat noch keine geschrieben.
        except OSError as error:
            self._faults.report("Die Nullpunkte ließen sich nicht sichern", error)
            return False
        return True
