"""Aufsicht des Service über die Steuerung: starten, beobachten, beenden (ADR-0023).

Ein eigener Thread liest den Maschinenprozess. Der Zustand stimmt deshalb auch dann, wenn der
übrige Service gerade beschäftigt ist.
"""

from __future__ import annotations

import os
import re
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import deque
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import IO, Literal, cast

from core.configuration import MACHINE_PROCESS_LAUNCHER
from core.errors import SimulatorRuntimeError, SimulatorStartupError
from core.machine.channel import SOCKET_TYPE, MessageChannel
from core.machine.supervision import processes_of, running_instances
from core.operation_log import journal_only, record
from core.state_machine import ControlState

STARTUP_TIMEOUT_SECONDS = 20.0
# Der Maschinenprozess meldet sich alle 40 ms, unter Volllast mit Lücken bis 71 ms.
SILENT_AFTER_SECONDS = 0.5

_OUTPUT_FILE = "linuxcnc.log"
_OUTPUT_LINES = 20
_OUTPUT_LINE_LENGTH = 300
_CONFIGURATION_ERROR = re.compile(r"\.(?:hal|tcl|ini):\d+: ")
_POLL_SECONDS = 0.05
_RESPONSE_TIMEOUT_SECONDS = 1.0
# Diese Antwort kommt erst nach dem Ausschalten, gewöhnlich nach 0,3 s.
_DISABLED_TIMEOUT_SECONDS = 2.0
_PREVIOUS_INSTANCE_SECONDS = 10.0
_ORDERLY_END_SECONDS = 8.0
_FROZEN_END_SECONDS = 1.0
_ORPHANED_END_SECONDS = 4.0
_FORCED_END_SECONDS = 3.0
# Mit einer dieser Variablen fragt das Startskript in einem Fenster nach, statt aufzuräumen.
_DESKTOP_VARIABLES = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY")

NO_RELEASE: Mapping[str, object] = {
    "granted": False,
    "heartbeat": False,
    "card": None,
    "drives": None,
    "estop_chain": False,
}


@dataclass(frozen=True)
class ControlFailure:
    """Warum die Steuerung nicht läuft, und was LinuxCNC zuletzt ausgegeben hat."""

    cause: str
    output: tuple[str, ...] = ()
    during: Literal["start", "operation"] = "start"
    """Ob sie vorher schon lief. Nur dann hat die Freigabekette etwas abzuschalten."""

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``status.schema.json``."""
        return {"cause": self.cause, "during": self.during, "output": list(self.output)}

    @property
    def summary(self) -> str:
        """Nenne zur Ursache auch die Stelle, an der LinuxCNC die Konfiguration bemängelt."""
        place = next((line for line in self.output if _CONFIGURATION_ERROR.search(line)), None)
        return self.cause if place is None else f"{self.cause} {place}"


class ControlUnavailableError(SimulatorRuntimeError):
    """Die Steuerung ist nicht bereit, das Kommando hat sie nicht erreicht."""


class _ControlEndedError(Exception):
    """Beendet die Aufsicht. Der Text nennt die Ursache, leer heißt: wie verlangt."""


class Control:
    """Ein Lauf der Steuerung, von ``start`` bis ``stop``. Ein Neustart ist ein neues Objekt."""

    def __init__(
        self,
        ini_path: Path,
        *,
        executable: str = "linuxcnc",
        startup_timeout_seconds: float = STARTUP_TIMEOUT_SECONDS,
    ) -> None:
        self._ini_path = ini_path
        self._run_directory = ini_path.parent
        self._executable = executable
        self._startup_timeout_seconds = startup_timeout_seconds
        # Ein eigener Ordner statt des Laufordners: Ein Socketpfad darf höchstens 107 Zeichen lang
        # sein. mkdtemp legt ihn so an, dass nur der Dienstbenutzer hineinsieht.
        self._socket_directory: Path | None = None
        self._process: subprocess.Popen[bytes] | None = None
        self._machine_process: int | None = None
        """Ein ``pidfd``. Anders als eine Nummer meint es nie einen anderen Prozess."""
        self._channel: MessageChannel | None = None
        self._thread: threading.Thread | None = None

        # Alles ab hier schützt diese Bedingung.
        self._changed = threading.Condition()
        self._state: ControlState = "starting"
        self._failure: ControlFailure | None = None
        self._stop_requested = False
        self._was_connected = False
        self._silent = False
        self._orphaned = False
        self._last_message_at = 0.0
        self._release: Mapping[str, object] = NO_RELEASE
        self._longest_gap_ms = 0.0
        self._responses: dict[str, Mapping[str, object]] = {}
        self._events: list[dict[str, str]] = []

        self._output_file: IO[bytes] | None = None
        self._output_rest = b""
        self._output: deque[str] = deque(maxlen=_OUTPUT_LINES)

    # ---- Sicht des Service -------------------------------------------------------------------

    @property
    def state(self) -> ControlState:
        """Melde, ob die Steuerung startet, bereit oder ausgefallen ist."""
        with self._changed:
            return self._state

    @property
    def failure(self) -> ControlFailure | None:
        """Nenne die Ursache, solange die Steuerung ausgefallen ist."""
        with self._changed:
            return self._failure

    @property
    def release(self) -> dict[str, object]:
        """Liefere die Freigabekette, wie der Maschinenprozess sie zuletzt gemeldet hat."""
        with self._changed:
            return dict(self._release if self._state == "connected" else NO_RELEASE)

    @property
    def longest_gap_ms(self) -> float:
        """Nenne die längste Lücke im Lebenszeichen seit der Bereitschaft."""
        with self._changed:
            return self._longest_gap_ms

    def start(self) -> None:
        """Beginne den Start. Die Bereitschaft zeigt ``state``."""
        if self._thread is not None:
            raise SimulatorRuntimeError("This control has already been started.")
        self._thread = threading.Thread(target=self._supervise, name="control", daemon=True)
        self._thread.start()

    def wait_until_connected(self) -> None:
        """Warte auf die Bereitschaft oder scheitere mit der Ursache."""
        with self._changed:
            self._changed.wait_for(lambda: self._state != "starting")
            if self._state == "connected":
                return
            failure = self._failure or ControlFailure("Der Start wurde abgebrochen.")
        raise SimulatorStartupError("\n".join((failure.cause, *failure.output)))

    def enable(self) -> None:
        """Lass den Maschinenprozess einschalten. Er meldet sich, falls es scheitert."""
        # SAFETY: Only the machine process may switch on, because it re-arms the release chain.
        self._request("enable", _RESPONSE_TIMEOUT_SECONDS)

    def disable(self) -> None:
        """Lass den Maschinenprozess alles anhalten und ausschalten. Kehrt erst danach zurück."""
        # SAFETY: On the same way as switching on. Sent directly to LinuxCNC it could be overtaken
        # by the last step of a running enable sequence.
        self._request("disable", _DISABLED_TIMEOUT_SECONDS)

    def _request(self, name: str, timeout_seconds: float) -> None:
        identifier = uuid.uuid4().hex
        with self._changed:
            channel = self._channel
            if self._state != "connected" or channel is None:
                raise ControlUnavailableError("Die Steuerung ist nicht bereit.")
            channel.send(
                {
                    "type": "command",
                    "id": identifier,
                    "name": name,
                    "sent_at": time.monotonic(),
                }
            )
            self._changed.wait_for(
                lambda: identifier in self._responses or self._state != "connected",
                timeout=timeout_seconds,
            )
            response = self._responses.pop(identifier, None)
        if response is None:
            raise ControlUnavailableError("Der Maschinenprozess hat nicht geantwortet.")
        if response["status"] != "accepted":
            raise ControlUnavailableError(str(response["message"]))

    def drain_events(self) -> list[dict[str, str]]:
        """Liefere Meldungen des Maschinenprozesses und Ausfälle genau einmal."""
        with self._changed:
            events, self._events = self._events, []
        return events

    def stop(self) -> None:
        """Halte die Maschine an, schalte aus und beende LinuxCNC. Kehrt erst danach zurück."""
        with self._changed:
            self._stop_requested = True
            if self._thread is None:
                self._state = "failed"
            self._changed.notify_all()
        if self._thread is not None:
            self._thread.join()

    # ---- Aufsicht im eigenen Thread ------------------------------------------------------------

    def _supervise(self) -> None:
        try:
            self._launch()
            self._watch()
        except _ControlEndedError as end:
            self._fail(str(end))
        except Exception as error:
            self._fail(f"Unerwarteter Fehler beim Beaufsichtigen der Steuerung: {error!r}")
        finally:
            with self._changed:
                # SAFETY: Whatever went wrong above, nobody may take this control for ready.
                self._state = "failed"
                self._changed.notify_all()
            self._clean_up()

    def _launch(self) -> None:
        """Starte LinuxCNC und nimm die Verbindung des Maschinenprozesses an."""
        self._check_stop()
        executable = shutil.which(self._executable)
        if executable is None:
            raise _ControlEndedError("LinuxCNC ist auf diesem Rechner nicht installiert.")
        self._wait_for_previous_instance()
        self._socket_directory = Path(tempfile.mkdtemp(prefix="xorian-"))
        socket_path = self._socket_directory / "machine"
        self._write_launcher(socket_path)
        environment = {
            name: value for name, value in os.environ.items() if name not in _DESKTOP_VARIABLES
        }
        deadline = time.monotonic() + self._startup_timeout_seconds
        with socket.socket(socket.AF_UNIX, SOCKET_TYPE) as listener:
            listener.bind(str(socket_path))
            listener.listen(1)
            listener.settimeout(_POLL_SECONDS)
            # Eine Datei statt einer Pipe: Stirbt der Service, darf LinuxCNC beim Aufräumen nicht
            # an einer geschlossenen Ausgabe scheitern.
            output_path = self._run_directory / _OUTPUT_FILE
            with output_path.open("wb") as output:
                # Einmal geöffnet und behalten: Gehen dem Service die Dateinummern aus, darf die
                # Aufsicht nicht daran scheitern.
                self._output_file = output_path.open("rb", buffering=0)
                self._process = subprocess.Popen(
                    [executable, "-r", str(self._ini_path)],
                    cwd=self._run_directory,
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=output,
                    env=environment,
                    start_new_session=True,
                )
            record("control", "info", f"LinuxCNC startet mit {self._ini_path}.")
            while self._channel is None:
                with suppress(TimeoutError):
                    connection, _ = listener.accept()
                    self._channel = MessageChannel(connection)
                self._check_progress(deadline)
        # Es gibt nur diese eine Verbindung. So bleibt auch nach kill -9 kein Ordner liegen.
        self._remove_socket_directory()
        while self.state == "starting":
            self._check_progress(deadline)
            self._read_messages()

    def _check_progress(self, deadline: float) -> None:
        """Prüfe während des Starts, ob das Warten noch Sinn hat."""
        self._check_stop()
        self._read_output()
        exit_code = self._require_process().poll()
        if exit_code is not None:
            # Was der Maschinenprozess zuletzt gemeldet hat, sagt mehr als ein Exit-Code.
            for message in self._channel.receive() if self._channel is not None else ():
                self._handle(message)
            raise _ControlEndedError(
                f"LinuxCNC hat sich beim Start beendet (Exit-Code {exit_code})."
            )
        if time.monotonic() > deadline:
            raise _ControlEndedError(
                f"LinuxCNC war nach {self._startup_timeout_seconds:g} s nicht bereit."
            )

    def _watch(self) -> None:
        """Beobachte die laufende Steuerung bis zu ihrem Ende."""
        while True:
            self._check_stop()
            # SAFETY: First the clock, then the socket. If this thread was stuck, the messages are
            # already waiting and there was no silence. A false alarm would abort a program.
            asked_at = time.monotonic()
            answered = self._read_messages()
            if self._require_process().poll() is not None:
                # Lägen Ausfall oder Ende schon im Socket, stünde das jetzt fest. Das Startskript
                # ist also vor dem Maschinenprozess gestorben, und niemand räumt auf.
                self._orphaned = True
                raise _ControlEndedError("Das Startskript von LinuxCNC hat sich beendet.")
            if not answered and asked_at - self._last_message_at > SILENT_AFTER_SECONDS:
                # Nur ein Maschinenprozess ohne Takt schweigt so lange. Die Freigabekette hat dann
                # schon ausgelöst. Zurück kommt er nicht: Niemand wüsste, was inzwischen lief.
                self._silent = True
                raise _ControlEndedError("Die Steuerung antwortet nicht.")
            self._read_output()

    def _check_stop(self) -> None:
        with self._changed:
            if self._stop_requested:
                raise _ControlEndedError

    def _read_messages(self) -> bool:
        """Verarbeite, was der Maschinenprozess geschickt hat. Melde, ob es etwas gab."""
        channel = self._channel
        if channel is None:
            return False
        select.select([channel], [], [], _POLL_SECONDS)
        messages = channel.receive()
        for message in messages:
            self._handle(message)
        if channel.closed:
            raise _ControlEndedError("Der Maschinenprozess hat sich beendet.")
        return bool(messages)

    def _handle(self, message: Mapping[str, object]) -> None:
        kind = message["type"]
        if kind == "event":
            text = str(message["message"])
            if message["name"] == "control_failed":
                raise _ControlEndedError(text)
            with self._changed:
                self._events.append({"name": str(message["name"]), "message": text})
            return
        if kind == "ready":
            with suppress(OSError):
                self._machine_process = os.pidfd_open(cast(int, message["pid"]))
            record("control", "info", f"Steuerung bereit, LinuxCNC {message['linuxcnc_version']}.")
        with self._changed:
            self._last_message_at = time.monotonic()
            if kind == "ready":
                self._state, self._was_connected = "connected", True
            elif kind == "status":
                self._release = dict(message["release"])  # type: ignore[call-overload]
                self._longest_gap_ms = float(message["longest_gap_ms"])  # type: ignore[arg-type]
            elif kind == "response":
                self._responses[str(message["id"])] = message
            self._changed.notify_all()

    def _fail(self, cause: str) -> None:
        """Halte den Ausfall fest. Ohne Ursache war das Ende verlangt.

        Wer auf den Zustand wartet, findet den Eintrag im Protokoll schon vor.
        """
        self._read_last_output()
        during: Literal["start", "operation"] = "operation" if self._was_connected else "start"
        failure = ControlFailure(cause, tuple(self._output), during)
        if cause:
            record("control", "error", failure.summary, output=list(failure.output))
        with self._changed:
            self._state = "failed"
            self._release = NO_RELEASE
            if cause:
                self._failure = failure
                self._events.append({"name": "control_failed", "message": failure.summary})
            self._changed.notify_all()

    # ---- Ende ------------------------------------------------------------------------------------

    def _clean_up(self) -> None:
        """Beende die Verbindung und warte, bis LinuxCNC aufgeräumt hat."""
        with self._changed:
            channel, self._channel = self._channel, None
            if channel is not None:
                # SAFETY: The end of the connection makes the machine process stop and switch off.
                channel.close()
        process = self._process
        if process is not None:
            # Eine Steuerung ohne Antwort nimmt auch das Ende der Verbindung nicht wahr.
            self._end_process(
                process, _FROZEN_END_SECONDS if self._silent else _ORDERLY_END_SECONDS
            )
            self._read_last_output()
            record(
                "control",
                "info",
                f"LinuxCNC beendet, Exit-Code {process.returncode}.",
                longest_gap_ms=self._longest_gap_ms,
            )
        with self._changed:
            if self._failure is not None:
                self._failure = replace(self._failure, output=tuple(self._output))
        if self._output_file is not None:
            self._output_file.close()
        if self._machine_process is not None:
            os.close(self._machine_process)
        self._remove_socket_directory()

    def _remove_socket_directory(self) -> None:
        if self._socket_directory is not None:
            shutil.rmtree(self._socket_directory, ignore_errors=True)

    def _end_process(self, process: subprocess.Popen[bytes], patience_seconds: float) -> None:
        if self._orphaned:
            # Der Maschinenprozess hält noch an und schaltet aus. Danach räumt niemand mehr auf.
            if self._machine_process is not None:
                select.select([self._machine_process], [], [], _ORPHANED_END_SECONDS)
            self._end_group(process)
            return
        with suppress(subprocess.TimeoutExpired):
            process.wait(patience_seconds)
            return
        record("control", "warning", "LinuxCNC beendet sich nicht von selbst und wird abgebrochen.")
        if self._machine_process is not None:
            # Zuerst nur der Maschinenprozess. Ist er weg, räumt LinuxCNC selbst auf, auch den
            # Echtzeitteil.
            with suppress(ProcessLookupError):
                signal.pidfd_send_signal(self._machine_process, signal.SIGKILL)
            with suppress(subprocess.TimeoutExpired):
                process.wait(_ORDERLY_END_SECONDS)
                return
        self._end_group(process)

    def _end_group(self, process: subprocess.Popen[bytes]) -> None:
        """Beende alles, was zu diesem Lauf gehört, und entlade den Echtzeitteil."""
        for number in (signal.SIGTERM, signal.SIGKILL):
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, number)
            # Manches löst sich von der Gruppe, trägt aber die INI dieses Laufs in den Argumenten.
            for pid in processes_of(str(self._ini_path)):
                with suppress(ProcessLookupError, PermissionError):
                    os.kill(pid, number)
            if self._run_ended(process):
                break
        # Der Echtzeitteil gehört root und nimmt kein Signal an, nur diese Aufforderung.
        with suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                ["halrun", "-U"],
                cwd=self._run_directory,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=_ORDERLY_END_SECONDS,
                check=False,
            )

    def _run_ended(self, process: subprocess.Popen[bytes]) -> bool:
        """Warte, bis von diesem Lauf nichts mehr übrig ist, das auf Signale hört."""
        deadline = time.monotonic() + _FORCED_END_SECONDS
        while time.monotonic() < deadline:
            process.poll()
            try:
                os.killpg(process.pid, 0)
            except (ProcessLookupError, PermissionError):
                # Ohne Berechtigung bleibt nur der Echtzeitteil, er gehört root.
                if not processes_of(str(self._ini_path)):
                    return True
            time.sleep(_POLL_SECONDS)
        return False

    # ---- Handgriffe ------------------------------------------------------------------------------

    def _wait_for_previous_instance(self) -> None:
        """Beende nie ein fremdes LinuxCNC, und lass ein eigenes erst zu Ende kommen.

        Das Startskript beendet jedes laufende LinuxCNC. Ein fremdes fährt vielleicht gerade.
        Ein eigenes ohne Service schaltet sich in etwa zwei Sekunden selbst ab.
        """
        deadline = time.monotonic() + _PREVIOUS_INSTANCE_SECONDS
        while instances := running_instances():
            self._check_stop()
            for ini in instances.values():
                if not (Path(ini).parent / MACHINE_PROCESS_LAUNCHER).is_file():
                    self._output.append(ini)
                    raise _ControlEndedError("Auf diesem Rechner läuft schon ein anderes LinuxCNC.")
            if time.monotonic() > deadline:
                record(
                    "control", "warning", "Ein früherer Lauf endet nicht. LinuxCNC räumt ihn weg."
                )
                return
            time.sleep(_POLL_SECONDS)

    def _write_launcher(self, socket_path: Path) -> None:
        """Schreibe das Programm, das LinuxCNC als DISPLAY startet.

        Das Startskript stellt ``-ini`` vor alle Argumente, deshalb genügt kein Eintrag in der INI.
        """
        source = Path(__file__).resolve().parents[2]
        command = shlex.join(
            [sys.executable, "-P", "-u", "-m", "core.machine", "--socket", str(socket_path)]
        )
        launcher = self._run_directory / MACHINE_PROCESS_LAUNCHER
        launcher.write_text(
            "#!/bin/sh\n"
            "# Generated by XorianCNC for this start only (ADR-0023).\n"
            f"PYTHONPATH={shlex.quote(str(source))}${{PYTHONPATH:+:$PYTHONPATH}}\n"
            "export PYTHONPATH\n"
            f'exec {command} "$@"\n',
            encoding="utf-8",
        )
        launcher.chmod(0o700)

    def _read_last_output(self) -> None:
        # SAFETY: A failure must become known and everything must be cleaned up, whatever happens
        # to the output.
        with suppress(Exception):
            self._read_output()

    def _read_output(self) -> None:
        """Gib neue Zeilen von LinuxCNC weiter und merke dir die letzten."""
        if self._output_file is None:
            return
        try:
            data = self._output_file.read()
        except OSError:
            return  # Eine unlesbare Ausgabe ist kein Grund, ein laufendes Programm abzubrechen.
        *lines, self._output_rest = (self._output_rest + data).split(b"\n")
        for line in lines:
            text = line.decode("utf-8", errors="replace").strip()[:_OUTPUT_LINE_LENGTH]
            if text:
                self._output.append(text)
                journal_only(f"LinuxCNC: {text}")

    def _require_process(self) -> subprocess.Popen[bytes]:
        if self._process is None:
            raise SimulatorRuntimeError("LinuxCNC has not been started.")
        return self._process
