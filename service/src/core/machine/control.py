"""Aufsicht des Service über die Steuerung: starten, beobachten, beenden (ADR-0023).

Ein eigener Thread liest den Maschinenprozess und den Starter. Der Zustand stimmt deshalb auch dann,
wenn der übrige Service gerade beschäftigt ist. LinuxCNC selbst startet und beendet nur der Starter
(ADR-0033).
"""

from __future__ import annotations

import errno
import os
import re
import select
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from collections.abc import Mapping, Sequence
from concurrent.futures import Future
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import IO, Literal, Protocol, cast

from core.errors import SimulatorRuntimeError, SimulatorStartupError, plain_reason
from core.linuxcnc_messages import says_nothing, why_no_start
from core.machine.channel import SOCKET_TYPE, FileChannel, MessageChannel, as_file, content_of
from core.machine.order import StartOrder
from core.machine.starter import LONGEST_END_SECONDS, PREVIOUS_INSTANCE_SECONDS
from core.operation_log import Severity, journal_only, record
from core.state_machine import ControlState, RejectionReason
from core.tool_data import ToolsInUse

STARTUP_TIMEOUT_SECONDS = 20.0
# Der Maschinenprozess meldet sich alle 40 ms, unter Volllast mit Lücken bis 87 ms.
SILENT_AFTER_SECONDS = 0.5
"""Schweigt der Maschinenprozess so lange, ist er ausgefallen. Bei einer schweren Maschine später,
siehe ``release_chain.Timing``."""

_OUTPUT_LINES = 20
_START_LINES = 500
"""So viele merkt sich ein Start, um danach zu sagen, woran es lag."""
_OUTPUT_LINE_LENGTH = 300
_CONFIGURATION_ERROR = re.compile(r"\.(?:hal|tcl|ini):\d+: ")
_POLL_SECONDS = 0.05
_STARTER_ANSWERS_WITHIN_SECONDS = 5.0
_ASKS_AGAIN_AFTER_SECONDS = 0.3
_STARTER_IS_LATE_SECONDS = 5.0
"""So viel länger als der Starter selbst wartet die Aufsicht auf sein Ende."""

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


class StarterAccess(Protocol):
    """Der Weg zu einem Starter."""

    def open(self) -> socket.socket:
        """Verbinde dich mit einem neuen. Er begleitet genau einen Lauf."""

    def leave(self) -> str | None:
        """Er ist fertig. Nenne, falls bekannt, woran er gescheitert ist."""


class OwnStarter:
    """Startet den Starter als eigenes Programm, überall dort, wo es nur ein Konto gibt."""

    def __init__(
        self,
        runs: Path,
        memory: Path,
        *,
        executable: str = "linuxcnc",
        extra_hal: Sequence[str] = (),
    ) -> None:
        self._arguments = [
            *("--runs", str(runs)),
            *("--memory", str(memory)),
            *("--executable", executable),
            *(f"--extra-hal={line}" for line in extra_hal),
        ]
        self._process: subprocess.Popen[bytes] | None = None

    def open(self) -> socket.socket:
        """Starte ihn. Seine Standardeingabe ist die Verbindung."""
        ours, theirs = socket.socketpair(socket.AF_UNIX, SOCKET_TYPE)
        places = [str(Path(__file__).resolve().parents[2]), os.environ.get("PYTHONPATH", "")]
        command = [sys.executable, "-P", "-u", "-m", "core.machine.starter", *self._arguments]
        with theirs:
            # Eine eigene Sitzung: Strg+C im Terminal gilt dem Service, und der hält zuerst an.
            self._process = subprocess.Popen(
                command,
                stdin=theirs,
                env={**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, places))},
                start_new_session=True,
            )
        return ours

    def leave(self) -> str | None:
        """Hol ihn ab."""
        process, self._process = self._process, None
        if process is None:
            return None
        try:
            code = process.wait(_STARTER_IS_LATE_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            code = process.wait()
        return f"Exit-Code {code}" if code else None


class InstalledStarter:
    """Der Starter gehört einem anderen Konto. systemd startet ihn, sobald sich der Service mit
    diesem Socket verbindet."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def open(self) -> socket.socket:
        """Verbinde dich."""
        connection = socket.socket(socket.AF_UNIX, SOCKET_TYPE)
        try:
            connection.connect(str(self._path))
        except OSError:
            connection.close()
            raise
        return connection

    def leave(self) -> str | None:
        """Abholen wird ihn systemd, und woran er scheitert, steht dort im Journal."""
        return None


class Control:
    """Ein Lauf der Steuerung, von ``start`` bis ``stop``. Ein Neustart ist ein neues Objekt."""

    def __init__(
        self,
        order: StartOrder,
        starter: StarterAccess,
        *,
        startup_timeout_seconds: float = STARTUP_TIMEOUT_SECONDS,
        silent_after_seconds: float = SILENT_AFTER_SECONDS,
    ) -> None:
        self._order = order
        self._access = starter
        self._silent_after_seconds = max(silent_after_seconds, SILENT_AFTER_SECONDS)
        self._startup_timeout_seconds = startup_timeout_seconds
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
        self._script_ended = False
        self._exit_code: int | None = None
        self._disk_is_full = False
        self._last_message_at = 0.0
        self._status: Mapping[str, object] | None = None
        self._status_at = 0.0
        self._tools: ToolsInUse | None = None
        self._waiting: dict[str, Future[Answer]] = {}
        self._events: list[dict[str, object]] = []
        self._starter: FileChannel | None = None
        self._asked: dict[str, Future[Mapping[str, object]]] = {}
        self._ini: str | None = None
        self._place: Path | None = None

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

    def wait_until_launched(self) -> Path:
        """Warte, bis LinuxCNC startet, und nenne den Ordner mit seinen Nullpunkten."""
        with self._changed:
            self._changed.wait_for(lambda: self._place is not None or self._state != "starting")
            if self._place is not None:
                return self._place
        self.wait_until_connected()  # scheitert mit der Ursache
        raise AssertionError("unreachable")

    @property
    def ini(self) -> str | None:
        """Nenne die INI, mit der LinuxCNC läuft."""
        with self._changed:
            return self._ini

    def put_program(self, name: str, content: bytes) -> Path:
        """Lass den Starter eine Laufkopie anlegen und nenne ihren Pfad."""
        return Path(str(self._ask_starter("program", content, name=name)["path"]))

    def forget_program(self, path: Path) -> None:
        """Diese Laufkopie braucht niemand mehr."""
        with self._changed:
            if self._starter is not None:
                self._starter.send({"type": "program_forgotten", "path": str(path)})

    def replace_tool_file(self, content: bytes) -> bytes:
        """Ersetze die Datei, aus der LinuxCNC die Tabelle lädt. Zurück kommt ihr alter Inhalt.

        Laden muss sie danach der Maschinenprozess.
        """
        return content_of(self._ask_starter("tool_table", content).get(FileChannel.ATTACHED))

    def _ask_starter(self, kind: str, content: bytes, **fields: object) -> Mapping[str, object]:
        """Bitte den Starter um etwas und warte auf die Antwort. Nie aus der Ereignisschleife."""
        identifier = uuid.uuid4().hex
        answer: Future[Mapping[str, object]] = Future()
        with self._changed:
            if self._starter is None or self._state != "connected":
                raise ControlUnavailableError("Die Steuerung ist nicht bereit.")
            self._asked[identifier] = answer
            self._starter.send_with(as_file(content), {"type": kind, "id": identifier, **fields})
        try:
            return answer.result(_STARTER_ANSWERS_WITHIN_SECONDS)
        except TimeoutError as error:
            raise SimulatorRuntimeError("Der Starter von LinuxCNC antwortet nicht.") from error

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
        """Gib einem Starter den Auftrag und warte, bis der Maschinenprozess bereit ist."""
        deadline = time.monotonic() + self._startup_timeout_seconds + PREVIOUS_INSTANCE_SECONDS
        starter = self._hand_over_the_order()
        while self._place is None:
            self._wait_for_news()
            self._check_progress(deadline)
            if starter.closed and self._place is None:
                # Räumt noch einer vom letzten Mal auf, endet die neue Verbindung ohne ein Wort.
                # Zwei Läufe zugleich gibt es nie.
                self._check_starter()
                time.sleep(_ASKS_AGAIN_AFTER_SECONDS)
                starter = self._hand_over_the_order()
        # Erst ab hier läuft die Frist für LinuxCNC selbst.
        deadline = time.monotonic() + self._startup_timeout_seconds
        while self.state == "starting":
            self._read_messages()
            self._check_progress(deadline)

    def _hand_over_the_order(self) -> FileChannel:
        self._check_stop()
        try:
            starter = FileChannel(self._access.open())
        except OSError as error:
            raise _ControlEndedError(
                f"Der Starter von LinuxCNC ist nicht zu erreichen. {plain_reason(error)}"
            ) from error
        with self._changed:
            self._starter = starter
            starter.send_with(as_file(self._order.as_text()), {"type": "start"})
        return starter

    def _check_starter(self) -> None:
        """Sage, warum ein Starter endete, der nichts gesagt hat."""
        reason = self._access.leave()
        if reason is not None:
            raise _ControlEndedError(f"Der Starter von LinuxCNC hat sich beendet ({reason}).")

    def _check_progress(self, deadline: float) -> None:
        """Prüfe während des Starts, ob das Warten noch Sinn hat."""
        self._check_stop()
        self._read_output()
        self._read_starter()
        if self._exit_code is not None:
            # Was der Maschinenprozess zuletzt gemeldet hat, sagt mehr als ein Exit-Code.
            for message in self._channel.receive() if self._channel is not None else ():
                self._handle(message)
            cause = f"LinuxCNC hat sich beim Start beendet (Exit-Code {self._exit_code})."
            if self._disk_is_full:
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
            self._read_starter()
            # Lägen Ausfall oder Ende schon im Socket, stünde das jetzt fest.
            if self._script_ended:
                raise _ControlEndedError("Das Startskript von LinuxCNC hat sich beendet.")
            if self._starter is not None and self._starter.closed:
                raise _ControlEndedError("Der Starter von LinuxCNC hat sich beendet.")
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

    def _wait_for_news(self) -> None:
        """Warte kurz, bis eine der beiden Verbindungen etwas hat."""
        channels = [self._channel, self._starter]
        waiting = [channel for channel in channels if channel is not None and not channel.closed]
        if not waiting:
            time.sleep(_POLL_SECONDS)
            return
        select.select(waiting, [], [], _POLL_SECONDS)

    def _read_messages(self) -> bool:
        """Verarbeite, was der Maschinenprozess geschickt hat. Melde, ob es etwas gab."""
        self._wait_for_news()
        channel = self._channel
        if channel is None:
            return False
        messages = channel.receive()
        for message in messages:
            self._handle(message)
        if channel.closed:
            raise _ControlEndedError("Der Maschinenprozess hat sich beendet.")
        return bool(messages)

    def _read_starter(self) -> None:
        """Verarbeite, was der Starter geschickt hat."""
        starter = self._starter
        if starter is None or starter.closed:
            return
        with self._changed:
            starter.flush()
        for message in starter.receive():
            self._heed(message)

    def _heed(self, message: Mapping[str, object]) -> None:
        kind, attached = message["type"], message.get(FileChannel.ATTACHED)
        if "id" in message:
            self._pass_on(message)
        elif kind == "launched":
            # Einmal geöffnet und behalten: Gehen dem Service die Dateinummern aus, darf die
            # Aufsicht nicht daran scheitern.
            self._output_file = os.fdopen(cast(int, attached), "rb", buffering=0)
            record("control", "info", f"LinuxCNC startet mit {message['ini']}.")
            with self._changed:
                self._ini, self._place = str(message["ini"]), Path(str(message["parameters"]))
                self._changed.notify_all()
        elif kind == "connected":
            with self._changed:
                self._channel = MessageChannel(socket.socket(fileno=cast(int, attached)))
        elif kind == "note":
            record("control", cast(Severity, message["severity"]), str(message["message"]))
        elif kind == "script_ended":
            self._script_ended = True
        elif kind == "ended":
            self._disk_is_full = bool(message["disk_is_full"])
            self._exit_code = cast(int, message["exit_code"])
        elif kind == "refused":
            self._output.extend(map(str, cast(list[object], message["details"])))
            raise _ControlEndedError(str(message["message"]))

    def _pass_on(self, message: Mapping[str, object]) -> None:
        """Gib eine Antwort des Starters an den weiter, der ihn gebeten hat."""
        with self._changed:
            answer = self._asked.pop(str(message["id"]), None)
        if answer is None or not answer.set_running_or_notify_cancel():
            return
        if message["type"] == "refused":
            answer.set_exception(SimulatorRuntimeError(str(message["message"])))
        else:
            answer.set_result(message)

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
            waiting = [*self._waiting.values(), *self._asked.values()]
            self._waiting, self._asked = {}, {}
        for answer in waiting:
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
        """Beende die Verbindung und warte, bis der Starter aufgeräumt hat."""
        with self._changed:
            channel, self._channel = self._channel, None
            if channel is not None:
                # SAFETY: The end of the connection makes the machine process stop and switch off.
                channel.close()
            starter = self._starter
            if starter is not None:
                # Eine Steuerung ohne Antwort nimmt auch das Ende der Verbindung nicht wahr.
                starter.send({"type": "end", "is_silent": self._silent})
        if starter is not None:
            self._wait_for_the_end(starter)
            starter.close()
            self._access.leave()
            self._read_last_output()
        if self._exit_code is not None:
            record(
                "control",
                "info",
                f"LinuxCNC beendet, Exit-Code {self._exit_code}.",
                longest_gap_ms=self._status["longest_gap_ms"] if self._status else 0.0,
            )
        with self._changed:
            if self._failure is not None:
                self._failure = replace(self._failure, output=self._told())
        if self._output_file is not None:
            self._output_file.close()

    def _wait_for_the_end(self, starter: FileChannel) -> None:
        """Warte, bis der Starter seine Seite schließt. Dann ist von LinuxCNC nichts mehr übrig."""
        deadline = time.monotonic() + LONGEST_END_SECONDS + _STARTER_IS_LATE_SECONDS
        while not starter.closed:
            if time.monotonic() > deadline:
                record("control", "warning", "Der Starter von LinuxCNC endet nicht.")
                return
            select.select([starter], [], [], _POLL_SECONDS)
            with suppress(_ControlEndedError):
                self._read_starter()

    # ---- Handgriffe ------------------------------------------------------------------------------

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
