"""Der Starter begleitet genau einen Lauf von LinuxCNC, bis nichts mehr davon übrig ist (ADR-0033).

An der Maschine läuft er unter dem Konto, das LinuxCNC starten darf, und systemd startet ihn, sobald
sich der Service mit dem Socket verbindet. Auf einem Entwicklungsrechner startet ihn der Service
selbst. In beiden Fällen ist die Verbindung seine Standardeingabe.

SAFETY: This account may start the realtime part, and that runs with the rights of the system. So
nothing that the service sends is ever run or named as a module. The service sends values, and every
file LinuxCNC reads is written here, after the same checks.
"""

from __future__ import annotations

import argparse
import os
import select
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Final

from config.profile import ProfileValidationError
from core.card_detection import ask_for_name
from core.configuration import (
    MACHINE_PROCESS_LAUNCHER,
    PARAMETER_DIRECTORY,
    PARAMETER_FILE_NAME,
    GeneratedConfiguration,
    generate_machine_configuration,
)
from core.custom_hal import CUSTOM_HAL_FILE, read_custom_hal
from core.errors import SimulatorRuntimeError, plain_reason
from core.machine.channel import SOCKET_TYPE, FileChannel, as_file, content_of
from core.machine.order import StartOrder, check_tool_table
from core.machine.run_directory import create_run_directory
from core.machine.supervision import hal_is_open, processes_of, running_instances
from core.run_copy import CopyFolder

OUTPUT_FILE: Final = "linuxcnc.log"
_FULL_BELOW_BYTES: Final = 1024 * 1024
"""Ist weniger Platz frei, gilt die Platte als voll."""
_POLL_SECONDS: Final = 0.05
_LOOKS_AGAIN_AFTER_SECONDS: Final = 0.5
"""So lange wartet er höchstens auf eine Nachricht, bevor er nach allem anderen sieht."""
# SAFETY: The machine process first stops the machine, and nobody may cut that short. A heavy one
# needs 4 s for braking alone. After that LinuxCNC still tidies up.
ORPHANED_END_SECONDS = 11.0
ORDERLY_END_SECONDS = 15.0
PREVIOUS_INSTANCE_SECONDS = 17.0
FROZEN_END_SECONDS = 1.0
_TIDY_UP_SECONDS: Final = 8.0
_FORCED_END_SECONDS: Final = 3.0
LONGEST_END_SECONDS: Final = ORDERLY_END_SECONDS + 2 * _TIDY_UP_SECONDS + 2 * _FORCED_END_SECONDS
"""Länger braucht er nie, um aufzuräumen."""
_JUST_SWITCHED_ON_SECONDS: Final = 120.0
_CARD_COMES_UP_SECONDS: Final = 15.0
# Mit einer dieser Variablen fragt das Startskript in einem Fenster nach, statt aufzuräumen.
_DESKTOP_VARIABLES: Final = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY")
# Sonst übersetzt LinuxCNC auf einem deutschen Rechner selbst, zum Teil falsch, und nichts erkennt
# seine Meldungen mehr. LANGUAGE ginge LC_ALL vor.
_ENGLISH: Final = {"LC_ALL": "C.UTF-8"}
_LANGUAGE_VARIABLE: Final = "LANGUAGE"


class _RefusedError(SimulatorRuntimeError):
    """Daraus wird nichts. Was ``details`` nennt, hilft beim Suchen."""

    def __init__(self, message: str, *details: str) -> None:
        super().__init__(message)
        self.details = details


class Starter:
    """Startet LinuxCNC einmal, erfüllt dabei Bitten des Service und räumt danach auf."""

    def __init__(
        self,
        service: FileChannel,
        runs: Path,
        memory: Path,
        *,
        executable: str = "linuxcnc",
        extra_hal: Sequence[str] = (),
    ) -> None:
        """Unter ``runs`` bekommt jeder Lauf seinen Ordner, ``memory`` liegt im Arbeitsspeicher.

        ``extra_hal`` gibt es nur auf der eigenen Kommandozeile, für Tests, und nie vom Service.
        """
        self._service = service
        self._runs = runs
        self._memory = memory
        self._executable = executable
        self._extra_hal = extra_hal
        self._generated: GeneratedConfiguration | None = None
        self._copies = CopyFolder(memory)
        self._script: subprocess.Popen[bytes] | None = None
        self._script_end = -1
        self._listener: socket.socket | None = None
        self._socket_directory: Path | None = None
        self._machine_process: int | None = None
        """Ein ``pidfd``. Anders als eine Nummer meint es nie einen anderen Prozess."""
        self._is_to_end = False
        self._is_silent = False
        self._stop_requested = False

    def run(self) -> int:
        """Nimm den Auftrag an, starte LinuxCNC, begleite den Lauf und räume auf."""
        try:
            order = self._await_order()
            if order is None:
                return 0  # Der Service ist schon wieder weg.
            self._launch(order)
        except (SimulatorRuntimeError, ProfileValidationError, OSError) as error:
            details = list(error.details) if isinstance(error, _RefusedError) else []
            self._service.send(
                {"type": "refused", "message": _reason_of(error), "details": details}
            )
        else:
            self._accompany()
        finally:
            self._finish()
            self._service.flush()
            self._service.close()
        return 0

    def request_stop(self) -> None:
        """Beende den Lauf geordnet. Darf aus einem Signalhandler kommen."""
        self._stop_requested = True

    # ---- Start -------------------------------------------------------------------------------

    def _await_order(self) -> StartOrder | None:
        while not self._service.closed and not self._stop_requested:
            select.select([self._service], [], [], _LOOKS_AGAIN_AFTER_SECONDS)
            for message in self._service.receive():
                if message["type"] != "start":
                    raise _RefusedError("Der Starter erwartet zuerst einen Auftrag.")
                return StartOrder.from_text(content_of(message.get(FileChannel.ATTACHED)))
        return None

    def _launch(self, order: StartOrder) -> None:
        """Schreibe alles, was LinuxCNC liest, und starte es."""
        profile = order.checked_profile()
        executable = shutil.which(self._executable)
        if executable is None:
            raise _RefusedError("LinuxCNC ist auf diesem Rechner nicht installiert.")
        own_lines = read_custom_hal() if profile.has_card else ()
        if own_lines:
            self._tell("info", f"Eigene HAL-Zeilen aus {CUSTOM_HAL_FILE}: {len(own_lines)}.")
        self._wait_for_previous_instance()
        if profile.has_card and profile.controller_ip is not None:
            _wait_for_card(profile.controller_ip)
        directory = create_run_directory(self._runs)
        place = self._make_room(directory)
        if order.parameters:
            (place / PARAMETER_FILE_NAME).write_text(order.parameters, encoding="utf-8")
        self._copies = CopyFolder(place)
        self._generated = generated = generate_machine_configuration(
            profile,
            directory,
            order.tool_table,
            (*own_lines, *self._extra_hal),
            order.last_tools,
        )
        # Ein eigener Ordner statt des Laufordners: Ein Socketpfad darf höchstens 107 Zeichen lang
        # sein. mkdtemp legt ihn so an, dass nur dieses Konto hineinsieht.
        self._socket_directory = Path(tempfile.mkdtemp(prefix="xorian-"))
        socket_path = self._socket_directory / "machine"
        _write_launcher(directory, socket_path, self._copies.folder)
        self._listener = socket.socket(socket.AF_UNIX, SOCKET_TYPE)
        self._listener.bind(str(socket_path))
        self._listener.listen(1)
        self._listener.setblocking(False)
        left_out = (*_DESKTOP_VARIABLES, _LANGUAGE_VARIABLE)
        environment = _ENGLISH | {
            name: value
            for name, value in os.environ.items()
            if name not in left_out and name not in _ENGLISH
        }
        # Eine Datei statt einer Pipe: Stirbt diese Seite, darf LinuxCNC beim Aufräumen nicht an
        # einer geschlossenen Ausgabe scheitern.
        output_path = directory / OUTPUT_FILE
        with output_path.open("wb") as output:
            self._script = subprocess.Popen(
                [executable, "-r", str(generated.ini_path)],
                cwd=directory,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=output,
                env=environment,
                start_new_session=True,
            )
        self._script_end = os.pidfd_open(self._script.pid)
        self._service.send_with(
            os.open(output_path, os.O_RDONLY | os.O_CLOEXEC),
            {"type": "launched", "ini": str(generated.ini_path), "parameters": str(place)},
        )

    def _make_room(self, directory: Path) -> Path:
        """Lege den Ordner an, in den LinuxCNC seine Nullpunkte schreibt.

        Er liegt im Arbeitsspeicher, denn LinuxCNC wartet nach jeder Änderung auf den Datenträger
        (:mod:`core.parameter_file`). Der vom letzten Mal bleibt bis jetzt liegen, damit der Service
        ihn nach dem Ende noch lesen kann.

        SAFETY: Every run has its own. After a crash of the service LinuxCNC still ends, and then it
        writes once more what it has read ahead. That must not reach the next run.
        """
        link = directory / PARAMETER_DIRECTORY
        try:
            self._memory.mkdir(mode=0o700, parents=True, exist_ok=True)
            # In /dev/shm darf jeder etwas anlegen.
            found = self._memory.lstat()
            if not self._memory.is_dir() or self._memory.is_symlink():
                raise NotADirectoryError(f"{self._memory} ist kein Ordner")
            if found.st_uid != os.geteuid():
                raise PermissionError(f"{self._memory} gehört jemand anderem")
            for earlier in self._memory.glob("run-*"):
                shutil.rmtree(earlier, ignore_errors=True)
            place = self._memory / f"run-{os.urandom(6).hex()}"
            place.mkdir()
            link.symlink_to(place, target_is_directory=True)
        except OSError as error:
            # Lieber so als gar nicht.
            self._tell(
                "warning",
                f"Die Nullpunkte bleiben auf der Platte ({error}). Stockt sie, schaltet sich die "
                "Maschine ab.",
            )
            link.unlink(missing_ok=True)
            link.mkdir()
            return link
        return place

    def _wait_for_previous_instance(self) -> None:
        """Beende nie ein fremdes LinuxCNC, und lass ein eigenes erst zu Ende kommen.

        Das Startskript beendet jedes laufende LinuxCNC. Ein fremdes fährt vielleicht gerade.
        Ein eigenes ohne Service schaltet sich in etwa zwei Sekunden selbst ab.
        """
        if hal_is_open():
            # SAFETY: Both would share the realtime part and the card. And cleaning up after the
            # start that fails would end the other one, whatever it is moving.
            raise _RefusedError(
                "In einem Terminal dieses Rechners ist noch „halrun“ offen. Dort „exit“ eingeben, "
                "dann neu starten."
            )
        deadline = time.monotonic() + PREVIOUS_INSTANCE_SECONDS
        while instances := running_instances():
            if self._service.closed or self._stop_requested:
                raise _RefusedError("Der Start wurde abgebrochen.")
            for ini in instances.values():
                if not (Path(ini).parent / MACHINE_PROCESS_LAUNCHER).is_file():
                    raise _RefusedError("Auf diesem Rechner läuft schon ein anderes LinuxCNC.", ini)
            if time.monotonic() > deadline:
                self._tell("warning", "Ein früherer Lauf endet nicht. LinuxCNC räumt ihn weg.")
                return
            time.sleep(_POLL_SECONDS)

    # ---- Im Lauf -----------------------------------------------------------------------------

    def _accompany(self) -> None:
        """Erfülle Bitten des Service, bis eine Seite den Lauf beendet."""
        script = self._require_script()
        while not (self._is_to_end or self._stop_requested):
            self._service.flush()
            for message in self._service.receive():
                self._fulfil(message)
            if self._service.closed:
                return
            self._greet_machine_process()
            if script.poll() is not None:
                return
            watched: list[object] = [self._service, self._script_end]
            if self._listener is not None:
                watched.append(self._listener)
            select.select(watched, [], [], _LOOKS_AGAIN_AFTER_SECONDS)

    def _greet_machine_process(self) -> None:
        """Nimm die Verbindung des Maschinenprozesses an und gib sie an den Service weiter."""
        if self._listener is None:
            return
        try:
            connection, _ = self._listener.accept()
        except BlockingIOError:
            return
        pid, _, _ = struct.unpack(
            "3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        with suppress(OSError):
            self._machine_process = os.pidfd_open(pid)
        # SAFETY: Nothing of it stays here. If the service dies, this connection has to end, for
        # that is what makes the machine process stop.
        self._service.send_with(connection.detach(), {"type": "connected"})
        # Es gibt nur diese eine Verbindung. So bleibt auch nach kill -9 kein Ordner liegen.
        self._stop_listening()

    def _fulfil(self, message: Mapping[str, object]) -> None:
        """Erfülle eine Bitte oder sage, warum nicht. Am Lauf ändert keine Ablehnung etwas."""
        kind, attached = message["type"], message.get(FileChannel.ATTACHED)
        if kind == "end":
            self._is_to_end, self._is_silent = True, bool(message["is_silent"])
            return
        if kind == "program_forgotten":
            self._copies.forget(Path(str(message["path"])))
            return
        try:
            content = content_of(attached)
            if kind == "program":
                path = self._copies.put(str(message["name"]), content)
                self._service.send({"type": "done", "id": message["id"], "path": str(path)})
            elif kind == "tool_table":
                check_tool_table(content.decode("utf-8"))
                previous = self._replace_tool_table(content)
                self._service.send_with(as_file(previous), {"type": "done", "id": message["id"]})
        except (SimulatorRuntimeError, OSError, ValueError) as error:
            text = _reason_of(error, "Der Arbeitsspeicher")
            self._service.send({"type": "refused", "id": message["id"], "message": text})

    def _replace_tool_table(self, content: bytes) -> bytes:
        """Ersetze die Datei, aus der LinuxCNC die Tabelle lädt. Zurück kommt ihr alter Inhalt."""
        assert self._generated is not None
        path = self._generated.tool_table_path
        previous = path.read_bytes()
        new = path.with_suffix(".new")
        new.write_bytes(content)
        new.replace(path)
        return previous

    # ---- Ende --------------------------------------------------------------------------------

    def _finish(self) -> None:
        """Warte, bis LinuxCNC aufgeräumt hat, und hilf erst nach, wenn es das nicht tut."""
        script = self._script
        if script is not None:
            if script.poll() is None:
                self._end_in_order(script)
            elif self._machine_process is not None and not _has_ended(self._machine_process):
                # Das Startskript ist vor dem Maschinenprozess gestorben. Der hält noch an und
                # schaltet aus, danach räumt niemand mehr auf.
                self._service.send({"type": "script_ended"})
                select.select([self._machine_process], [], [], ORPHANED_END_SECONDS)
                self._end_group(script)
            self._service.send(
                {
                    "type": "ended",
                    "exit_code": script.returncode,
                    "disk_is_full": shutil.disk_usage(self._runs).free < _FULL_BELOW_BYTES,
                }
            )
            os.close(self._script_end)
        self._copies.forget_all()
        self._stop_listening()
        if self._machine_process is not None:
            os.close(self._machine_process)

    def _end_in_order(self, script: subprocess.Popen[bytes]) -> None:
        if self._stop_requested and self._machine_process is not None:
            # Seine Verbindung gehört dem Service. Der weiß vielleicht noch nichts davon.
            with suppress(ProcessLookupError):
                signal.pidfd_send_signal(self._machine_process, signal.SIGTERM)
        with suppress(subprocess.TimeoutExpired):
            script.wait(FROZEN_END_SECONDS if self._is_silent else ORDERLY_END_SECONDS)
            return
        self._tell("warning", "LinuxCNC beendet sich nicht von selbst und wird abgebrochen.")
        if self._machine_process is not None:
            # Zuerst nur der Maschinenprozess. Ist er weg, räumt LinuxCNC selbst auf, auch den
            # Echtzeitteil.
            with suppress(ProcessLookupError):
                signal.pidfd_send_signal(self._machine_process, signal.SIGKILL)
            with suppress(subprocess.TimeoutExpired):
                script.wait(_TIDY_UP_SECONDS)
                return
        self._end_group(script)

    def _end_group(self, script: subprocess.Popen[bytes]) -> None:
        """Beende alles, was zu diesem Lauf gehört, und entlade den Echtzeitteil."""
        assert self._generated is not None
        ini = str(self._generated.ini_path)

        def remaining() -> list[int]:
            script.poll()  # holt das Startskript selbst ab
            return processes_of(ini, script.pid)

        for number in (signal.SIGTERM, signal.SIGKILL):
            for pid in remaining():
                with suppress(ProcessLookupError, PermissionError):
                    os.kill(pid, number)
            deadline = time.monotonic() + _FORCED_END_SECONDS
            while remaining() and time.monotonic() < deadline:
                time.sleep(_POLL_SECONDS)
        # Der Echtzeitteil gehört root und nimmt kein Signal an, nur diese Aufforderung.
        with suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                ["halrun", "-U"],
                cwd=self._generated.runtime_directory,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=_TIDY_UP_SECONDS,
                check=False,
            )
        if script.returncode is None:
            script.returncode = -signal.SIGKILL

    def _stop_listening(self) -> None:
        if self._listener is not None:
            self._listener.close()
            self._listener = None
        if self._socket_directory is not None:
            shutil.rmtree(self._socket_directory, ignore_errors=True)

    def _tell(self, severity: str, message: str) -> None:
        self._service.send({"type": "note", "severity": severity, "message": message})

    def _require_script(self) -> subprocess.Popen[bytes]:
        if self._script is None:
            raise SimulatorRuntimeError("LinuxCNC has not been started.")
        return self._script


def _write_launcher(directory: Path, socket_path: Path, programs: Path) -> None:
    """Schreibe das Programm, das LinuxCNC als DISPLAY startet.

    Das Startskript stellt ``-ini`` vor alle Argumente, deshalb genügt kein Eintrag in der INI.
    """
    source = Path(__file__).resolve().parents[2]
    command = [sys.executable, "-P", "-u", "-m", "core.machine"]
    command += ["--programs", str(programs), "--socket", str(socket_path)]
    launcher = directory / MACHINE_PROCESS_LAUNCHER
    launcher.write_text(
        "#!/bin/sh\n"
        "# Generated by XorianCNC for this start only (ADR-0023).\n"
        f"PYTHONPATH={shlex.quote(str(source))}${{PYTHONPATH:+:$PYTHONPATH}}\n"
        "export PYTHONPATH\n"
        f'exec {shlex.join(command)} "$@"\n',
        encoding="utf-8",
    )
    launcher.chmod(0o700)


def _wait_for_card(address: str) -> None:
    """Gib der Karte Zeit, wenn der Rechner gerade erst eingeschaltet ist.

    Beide bekommen zur gleichen Zeit Strom, und auch der Netzwerkanschluss braucht einen Augenblick.
    Meldet sie sich nicht, versucht es LinuxCNC trotzdem und sagt dann, woran es liegt.
    """
    with suppress(OSError, ValueError):
        uptime = float(Path("/proc/uptime").read_text(encoding="ascii").split()[0])
        deadline = time.monotonic() + _CARD_COMES_UP_SECONDS
        while uptime < _JUST_SWITCHED_ON_SECONDS and time.monotonic() < deadline:
            if ask_for_name(address) is not None:
                return
            time.sleep(_POLL_SECONDS)


def _has_ended(process: int) -> bool:
    return bool(select.select([process], [], [], 0)[0])


def _reason_of(error: Exception, place: str = "Die Festplatte") -> str:
    if not isinstance(error, OSError):
        return str(error)
    where = f" ({error.filename})" if error.filename else ""
    return f"{plain_reason(error, place)}{where}"


def main(arguments: Sequence[str] | None = None) -> int:
    """Begleite den Lauf, den die Verbindung an der Standardeingabe verlangt."""
    parser = argparse.ArgumentParser(description="Start LinuxCNC for XorianCNC, once.")
    parser.add_argument("--runs", type=Path, required=True, help="Folder for one folder per run.")
    parser.add_argument("--memory", type=Path, required=True, help="Folder in memory.")
    parser.add_argument("--executable", default="linuxcnc")
    parser.add_argument("--extra-hal", action="append", default=[], metavar="LINE")
    options = parser.parse_args(arguments)
    starter = Starter(
        FileChannel(socket.socket(fileno=os.dup(0))),
        options.runs,
        options.memory,
        executable=options.executable,
        extra_hal=options.extra_hal,
    )
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: starter.request_stop())
    os.close(0)
    os.open(os.devnull, os.O_RDONLY)  # Sonst bekäme die nächste geöffnete Datei die Nummer 0.
    return starter.run()


if __name__ == "__main__":
    sys.exit(main())
