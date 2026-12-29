"""Aufsicht des Service über die Steuerung: starten, beobachten, beenden (ADR-0023).

Ein eigener Thread liest den Maschinenprozess. Der Zustand stimmt deshalb auch dann, wenn der
übrige Service gerade beschäftigt ist.
"""

from __future__ import annotations

import errno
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
from concurrent.futures import Future
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import IO, Literal, cast

from core.configuration import MACHINE_PROCESS_LAUNCHER
from core.errors import SimulatorRuntimeError, SimulatorStartupError, plain_reason
from core.linuxcnc_messages import says_nothing, why_no_start
from core.machine.channel import SOCKET_TYPE, MessageChannel
from core.machine.supervision import hal_is_open, processes_of, running_instances
from core.operation_log import journal_only, record
from core.state_machine import ControlState, RejectionReason
from core.tool_data import ToolsInUse

STARTUP_TIMEOUT_SECONDS = 20.0
# Der Maschinenprozess meldet sich alle 40 ms, unter Volllast mit Lücken bis 87 ms.
SILENT_AFTER_SECONDS = 0.5
"""Schweigt der Maschinenprozess so lange, ist er ausgefallen. Bei einer schweren Maschine später,
siehe ``release_chain.Timing``."""

_OUTPUT_FILE = "linuxcnc.log"
_OUTPUT_LINES = 20
_START_LINES = 500
"""So viele merkt sich ein Start, um danach zu sagen, woran es lag."""
_OUTPUT_LINE_LENGTH = 300
_CONFIGURATION_ERROR = re.compile(r"\.(?:hal|tcl|ini):\d+: ")
_POLL_SECONDS = 0.05
_FULL_BELOW_BYTES = 1024 * 1024
"""Ist weniger Platz frei, gilt die Platte als voll."""
# SAFETY: The machine process first stops the machine, and nobody may cut that short. A heavy one
# needs 4 s for braking alone. After that LinuxCNC still tidies up.
_ORPHANED_END_SECONDS = 11.0
_ORDERLY_END_SECONDS = 15.0
_PREVIOUS_INSTANCE_SECONDS = 17.0
_FROZEN_END_SECONDS = 1.0
_TIDY_UP_SECONDS = 8.0
_FORCED_END_SECONDS = 3.0
# Mit einer dieser Variablen fragt das Startskript in einem Fenster nach, statt aufzuräumen.
_DESKTOP_VARIABLES = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY")
# Sonst übersetzt LinuxCNC auf einem deutschen Rechner selbst, zum Teil falsch, und nichts erkennt
# seine Meldungen mehr. LANGUAGE ginge LC_ALL vor.
_ENGLISH = {"LC_ALL": "C.UTF-8"}
_LANGUAGE_VARIABLE = "LANGUAGE"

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


@dataclass(frozen=True)
class Answer:
    """Antwort des Maschinenprozesses auf ein Kommando."""

    reason: RejectionReason | None = None
    """Warum er es abgelehnt hat. ``None`` heißt angenommen."""
    message: str | None = None
    begun: bool = True
    """Ohne das hat er nichts davon begonnen. Sonst kann es etwas bewirkt haben, auch abgelehnt."""
    id: str | None = field(default=None, compare=False)
    """Unter dieser Kennung nennt der Status eine MDI-Zeile oder ein Programm, sobald es zu Ende
    gelaufen ist."""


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
        silent_after_seconds: float = SILENT_AFTER_SECONDS,
    ) -> None:
        self._ini_path = ini_path
        self._silent_after_seconds = max(silent_after_seconds, SILENT_AFTER_SECONDS)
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
        self._ready = False
        self._failure: ControlFailure | None = None
        self._stop_requested = False
        self._was_connected = False
        self._silent = False
        self._orphaned = False
        self._last_message_at = 0.0
        self._status: Mapping[str, object] | None = None
        self._status_at = 0.0
        self._tools: ToolsInUse | None = None
        self._waiting: dict[str, Future[Answer]] = {}
        self._events: list[dict[str, object]] = []

        self._output_file: IO[bytes] | None = None
        self._output_rest = b""
        self._output: deque[str] = deque(maxlen=_OUTPUT_LINES)
        self._start_output: list[str] = []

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
    def status(self) -> Mapping[str, object] | None:
        """Liefere, was der Maschinenprozess zuletzt gemeldet hat, aber nie nach einem Ausfall."""
        with self._changed:
            return self._status if self._state == "connected" else None

    @property
    def measured_at(self) -> float | None:
        """Nenne die Zeit, zu der ``status`` gemessen wurde, ``None`` ohne gültigen Status.

        SAFETY: If this thread hangs, the state stays ``connected`` and ``status`` gets old. Only
        this time shows it, also for what piled up meanwhile and is read late.
        """
        with self._changed:
            return self._status_at if self._state == "connected" else None

    @property
    def last_status(self) -> Mapping[str, object] | None:
        """Liefere die letzte Meldung, auch nach einem Ausfall.

        SAFETY: Only to save the zero points that were valid then. It says nothing about what the
        machine is doing.
        """
        with self._changed:
            return self._status

    @property
    def tools(self) -> ToolsInUse | None:
        """Liefere die Werkzeuge, mit denen LinuxCNC rechnet, mindestens so neu wie ``status``.

        ``None``, solange noch keine Meldung kam. Nach einem Ausfall gilt die letzte.
        """
        with self._changed:
            return self._tools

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

    def request(
        self, name: str, params: Mapping[str, object], sent_at: float | None = None
    ) -> Future[Answer]:
        """Schicke dem Maschinenprozess ein Kommando, ohne auf die Antwort zu warten.

        Ab ``sent_at`` zählt, ob es zu spät kommt. Ohne Angabe ist das jetzt.
        Fällt die Steuerung vorher aus, scheitert die Antwort mit ``ControlUnavailableError``.
        """
        identifier = uuid.uuid4().hex
        answer: Future[Answer] = Future()
        with self._changed:
            channel = self._channel
            if self._state != "connected" or channel is None:
                raise ControlUnavailableError("Die Steuerung ist nicht bereit.")
            self._waiting[identifier] = answer
            channel.send(
                {
                    "type": "command",
                    "id": identifier,
                    "name": name,
                    "params": dict(params),
                    "sent_at": time.monotonic() if sent_at is None else sent_at,
                }
            )
        return answer

    def drain_events(self) -> list[dict[str, object]]:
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
            self._refuse_waiting()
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
        left_out = (*_DESKTOP_VARIABLES, _LANGUAGE_VARIABLE)
        environment = _ENGLISH | {
            name: value
            for name, value in os.environ.items()
            if name not in left_out and name not in _ENGLISH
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
            cause = f"LinuxCNC hat sich beim Start beendet (Exit-Code {exit_code})."
            if shutil.disk_usage(self._run_directory).free < _FULL_BELOW_BYTES:
                # LinuxCNC selbst sagt davon nichts.
                cause = f"{plain_reason(OSError(errno.ENOSPC, ''))} {cause}"
            raise _ControlEndedError(cause)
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
            if not answered and asked_at - self._last_message_at > self._silent_after_seconds:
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
            if message["name"] == "control_failed":
                raise _ControlEndedError(str(message["message"]))
            with self._changed:
                self._events.append(dict(message))
            return
        if kind == "response":
            self._resolve(message)
            return
        if kind == "ready":
            with suppress(OSError):
                self._machine_process = os.pidfd_open(cast(int, message["pid"]))
            record("control", "info", f"Steuerung bereit, LinuxCNC {message['linuxcnc_version']}.")
        with self._changed:
            self._last_message_at = time.monotonic()
            if kind == "ready":
                self._ready = True
            elif kind == "tools":
                self._tools = ToolsInUse.from_document(message)
            else:
                # SAFETY: A time in the future would make old values look new.
                measured_at = float(cast(float, message["measured_at"]))
                self._status = message
                self._status_at = min(measured_at, self._last_message_at)
            if self._ready and self._status is not None and self._state == "starting":
                # Bereit heißt auch: Es gibt schon Werte, die jemand anzeigen darf.
                self._state, self._was_connected = "connected", True
            self._changed.notify_all()

    def _resolve(self, response: Mapping[str, object]) -> None:
        with self._changed:
            self._last_message_at = time.monotonic()
            answer = self._waiting.pop(str(response["id"]), None)
        if answer is not None and answer.set_running_or_notify_cancel():
            reason = cast(RejectionReason | None, response["reason"])
            text, begun = cast(str | None, response["message"]), cast(bool, response["begun"])
            answer.set_result(Answer(reason, text, begun, str(response["id"])))

    def _refuse_waiting(self) -> None:
        """Lass niemanden auf eine Antwort warten, die nicht mehr kommt. Neue Fragen gibt es dann
        keine mehr."""
        with self._changed:
            waiting, self._waiting = self._waiting, {}
        for answer in waiting.values():
            if answer.set_running_or_notify_cancel():
                answer.set_exception(ControlUnavailableError("Die Steuerung ist ausgefallen."))

    def _fail(self, cause: str) -> None:
        """Halte den Ausfall fest. Ohne Ursache war das Ende verlangt.

        Wer auf den Zustand wartet, findet den Eintrag im Protokoll schon vor.
        """
        self._read_last_output()
        during: Literal["start", "operation"] = "operation" if self._was_connected else "start"
        if cause and during == "start" and (reason := why_no_start(self._start_output)):
            cause = f"{reason} {cause}"
        failure = ControlFailure(cause, self._told(), during)
        if cause:
            record("control", "error", failure.summary, output=list(failure.output))
        with self._changed:
            self._state = "failed"
            if cause:
                self._failure = failure
                self._events.append(
                    {"name": "control_failed", "severity": "error", "message": failure.summary}
                )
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
                longest_gap_ms=self._status["longest_gap_ms"] if self._status else 0.0,
            )
        with self._changed:
            if self._failure is not None:
                self._failure = replace(self._failure, output=self._told())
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
                process.wait(_TIDY_UP_SECONDS)
                return
        self._end_group(process)

    def _end_group(self, process: subprocess.Popen[bytes]) -> None:
        """Beende alles, was zu diesem Lauf gehört, und entlade den Echtzeitteil."""
        for number in (signal.SIGTERM, signal.SIGKILL):
            for pid in self._remaining(process):
                with suppress(ProcessLookupError, PermissionError):
                    os.kill(pid, number)
            deadline = time.monotonic() + _FORCED_END_SECONDS
            while self._remaining(process) and time.monotonic() < deadline:
                time.sleep(_POLL_SECONDS)
        # Der Echtzeitteil gehört root und nimmt kein Signal an, nur diese Aufforderung.
        with suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                ["halrun", "-U"],
                cwd=self._run_directory,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=_TIDY_UP_SECONDS,
                check=False,
            )

    def _remaining(self, process: subprocess.Popen[bytes]) -> list[int]:
        process.poll()  # holt das Startskript selbst ab
        return processes_of(str(self._ini_path), process.pid)

    # ---- Handgriffe ------------------------------------------------------------------------------

    def _wait_for_previous_instance(self) -> None:
        """Beende nie ein fremdes LinuxCNC, und lass ein eigenes erst zu Ende kommen.

        Das Startskript beendet jedes laufende LinuxCNC. Ein fremdes fährt vielleicht gerade.
        Ein eigenes ohne Service schaltet sich in etwa zwei Sekunden selbst ab.
        """
        if hal_is_open():
            # SAFETY: Both would share the realtime part and the card. And cleaning up after the
            # start that fails would end the other one, whatever it is moving.
            raise _ControlEndedError(
                "In einem Terminal dieses Rechners ist noch „halrun“ offen. Dort „exit“ eingeben, "
                "dann neu starten."
            )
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
            if not text:
                continue
            journal_only(f"LinuxCNC: {text}")
            if says_nothing(text):
                continue
            self._output.append(text)
            if not self._was_connected and len(self._start_output) < _START_LINES:
                self._start_output.append(text)

    def _told(self) -> tuple[str, ...]:
        """Nenne die letzten Zeilen und davor die, an der LinuxCNC gescheitert ist."""
        lines = tuple(self._output)
        failed_at = next(filter(_CONFIGURATION_ERROR.search, self._start_output), None)
        if failed_at is None or failed_at in lines:
            return lines
        return (failed_at, *lines[-(_OUTPUT_LINES - 1) :])

    def _require_process(self) -> subprocess.Popen[bytes]:
        if self._process is None:
            raise SimulatorRuntimeError("LinuxCNC has not been started.")
        return self._process
