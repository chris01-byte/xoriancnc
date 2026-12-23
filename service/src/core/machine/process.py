"""Der Maschinenprozess: fester Takt zwischen LinuxCNC und Service (ADR-0023).

Regeln für jede Änderung an diesem Modul:

* Kein Takt wartet auf eine Bewegung. ``wait_complete()`` ist verboten.
* Mehrschrittiges ist ein Ablauf: ein Generator, der je Takt einen Schritt macht und für
  alles eine Frist hat. Es läuft höchstens einer, ein neuer ersetzt ihn.
* Keine Netzwerk- und keine Dateiarbeit.
* Das Lebenszeichen kommt zuletzt und nur aus :meth:`MachineProcess.tick`.
"""

from __future__ import annotations

import contextlib
import sys
import time
import traceback
from collections.abc import Callable, Generator, Mapping
from types import ModuleType
from typing import Protocol

from core.machine.release_chain import BRAKE_AFTER_SECONDS, RELEASE_ENDS_AFTER_SECONDS

TICK_SECONDS = 0.02
_STATUS_EVERY_TICKS = 2

# SAFETY: The realtime part samples every millisecond. A signal that changes back within that time
# never happened for it, neither a heartbeat nor the arming. So a late tick is not made up for at
# once, and every level is held long enough.
_MINIMUM_PAUSE_SECONDS = 0.005
_HOLD_LEVEL_SECONDS = 0.02

# ``set_optional_stop`` quittiert milltask in jedem Zustand in höchstens 35 ms (P06). Das Python-
# Modul von LinuxCNC gibt nach 5 s auf, ohne einen Fehler zu melden.
_CALL_INTERVAL_SECONDS = 0.2
_CALL_FAILED_AFTER_SECONDS = 4.0

# LinuxCNC fragt die Not-Aus-Kette alle 10 ms ab und reagiert gewöhnlich nach 60 ms.
_ESTOP_LIMIT_SECONDS = 0.5
# So viele Lebenszeichen darf der Echtzeitteil schuldig bleiben, zusammen 0,3 s.
_BEATS_WITHOUT_ECHO = 15

_READY_TIMEOUT_SECONDS = 15.0
_TROUBLE_LIMIT_SECONDS = 1.0
_STANDSTILL_MM_PER_SECOND = 1e-6

# Nach einem Ausfall so lange bleiben, bis die Freigabekette sicher abgeschaltet hat. Erst danach
# darf LinuxCNC den Echtzeitteil entladen.
_LINGER_SECONDS = 2 * RELEASE_ENDS_AFTER_SECONDS

# So lange darf eine Achse beim Ausschalten bremsen, bevor sie stromlos wird.
_BRAKE_BEFORE_OFF_SECONDS = 0.5

# Anhalten und ausschalten. Danach endet der Prozess in jedem Fall, und mit ihm LinuxCNC.
_STANDSTILL_TIMEOUT_SECONDS = 1.0
_SHUT_DOWN_LIMIT_SECONDS = 3.0

# SAFETY: A command that waited in the socket while this process was stuck is no longer what the
# operator wants. The service has reported it as failed long ago.
COMMAND_EXPIRES_AFTER_SECONDS = 0.5

EXIT_REQUESTED = 0
EXIT_NOT_READY = 3
EXIT_CONTROL_FAILED = 4

Sequence = Generator[None, None, None]


class ControlFailedError(Exception):
    """Die Steuerung ist ausgefallen oder gar nicht erst bereit. Der Text nennt die Ursache."""


class _SequenceError(Exception):
    """Ein Ablauf ist gescheitert. Der Text geht an den Bediener."""


class Channel(Protocol):
    """Verbindung zum Service, siehe ``core.machine.channel``."""

    @property
    def closed(self) -> bool: ...

    def send(self, message: Mapping[str, object], *, droppable: bool = False) -> None: ...

    def flush(self) -> None: ...

    def receive(self) -> list[dict[str, object]]: ...


class ReleaseChain(Protocol):
    """Anschluss an die Freigabekette, siehe ``core.machine.pins``."""

    def beat(self) -> None: ...

    def arm(self, active: bool) -> None: ...

    @property
    def heartbeat_seen(self) -> bool: ...

    @property
    def braking(self) -> bool: ...

    @property
    def released(self) -> bool: ...

    @property
    def heartbeat_echo(self) -> bool: ...

    @property
    def estop_chain_closed(self) -> bool: ...


class Watch(Protocol):
    """Aufsicht über die LinuxCNC-Prozesse, siehe ``core.machine.supervision``."""

    def find(self) -> tuple[str, ...]: ...

    def ended(self) -> tuple[str, ...]: ...


class MachineProcess:
    """Überwacht LinuxCNC und gibt das Lebenszeichen, solange alles in Ordnung ist."""

    def __init__(
        self,
        linuxcnc: ModuleType,
        chain: ReleaseChain,
        watch: Watch,
        channel: Channel,
        ini: str,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._linuxcnc = linuxcnc
        self._stat = linuxcnc.stat()
        self._command = linuxcnc.command()
        self._chain = chain
        self._watch = watch
        self._channel = channel
        self._ini = ini
        self._clock = clock
        self._sleep = sleep
        self._sequence: Sequence | None = None
        self._stop_requested = False
        self._stop_deadline: float | None = None
        self._ends_at: float | None = None
        self._exit_code: int | None = None
        self._ticks = 0
        self._called_at = float("-inf")
        self._trouble_since: float | None = None
        self._last_beat: float | None = None
        self._longest_gap = 0.0
        self._was_released = False
        self._last_echo = False
        self._beats_without_echo = 0
        self._estop_opened_at: float | None = None

    # ---- Leben des Prozesses -----------------------------------------------------------------

    def run(self, pid: int) -> int:
        """Warte auf LinuxCNC, prüfe die Freigabekette und halte dann den Takt bis zum Ende."""
        try:
            self._wait_until_ready()
            self._prove_release_chain()
        except ControlFailedError as error:
            self._announce_failure(str(error))
            return EXIT_NOT_READY
        self._channel.send(
            {
                "type": "ready",
                "ini": self._ini,
                "pid": pid,
                "linuxcnc_version": str(self._linuxcnc.version),
            }
        )
        next_tick = self._clock()
        while self._exit_code is None:
            self.tick()
            now = self._clock()
            next_tick = max(next_tick + TICK_SECONDS, now + _MINIMUM_PAUSE_SECONDS)
            self._sleep(next_tick - now)
        self._channel.flush()
        return self._exit_code

    def request_stop(self) -> None:
        """Beende die Steuerung geordnet. Darf aus einem Signalhandler kommen."""
        self._stop_requested = True

    @property
    def exit_code(self) -> int | None:
        """Gib den Exit-Code zurück, sobald der Prozess enden soll."""
        return self._exit_code

    def tick(self) -> None:
        """Führe einen Takt aus."""
        self._ticks += 1
        self._channel.flush()
        if self._ends_at is not None:
            if self._clock() >= self._ends_at:
                self._exit_code = EXIT_CONTROL_FAILED
            return
        # SAFETY: Outside of the sequence, so that a failing step cannot keep the machine alive
        # after the service is gone.
        if self._stop_deadline is not None and self._clock() >= self._stop_deadline:
            self._exit_code = EXIT_REQUESTED
            return
        try:
            self._work()
        except self._linuxcnc.error as error:
            # Ein einzelner Aussetzer kostet nur dieses Lebenszeichen, ein dauernder den Betrieb.
            now = self._clock()
            self._trouble_since = self._trouble_since or now
            if now - self._trouble_since > _TROUBLE_LIMIT_SECONDS:
                self._fail(f"LinuxCNC ist nicht mehr lesbar: {error}")
        except ControlFailedError as error:
            self._fail(str(error))
        except Exception as error:
            traceback.print_exc()
            self._fail(f"Unerwarteter Fehler im Maschinenprozess: {error!r}")
        else:
            self._trouble_since = None
            # SAFETY: Only here and only last. A tick that failed, hangs or never happens gives no
            # heartbeat, and the realtime part stops the machine without any program (ADR-0024).
            self._beat()

    def _work(self) -> None:
        self._receive()
        ended = self._watch.ended()
        if ended:
            names = " und ".join(ended)
            raise ControlFailedError(f"{names} hat sich beendet.")
        self._call_milltask()
        self._stat.poll()
        self._check_realtime()
        self._check_estop()
        self._advance()
        self._observe_release()
        if self._ticks % _STATUS_EVERY_TICKS == 0:
            self._channel.send(self._status(), droppable=True)

    # ---- Bereitschaft ------------------------------------------------------------------------

    def _wait_until_ready(self) -> None:
        deadline = self._clock() + _READY_TIMEOUT_SECONDS
        while (missing := self._what_is_missing()) is not None:
            if self._channel.closed or self._stop_requested:
                raise ControlFailedError("Der Start wurde abgebrochen.")
            if self._clock() > deadline:
                raise ControlFailedError(f"LinuxCNC wurde nicht bereit: {missing}")
            self._sleep(TICK_SECONDS)
        self._call_milltask()

    def _what_is_missing(self) -> str | None:
        """Nenne, was bis zur Bereitschaft noch fehlt."""
        self._channel.receive()
        absent = self._watch.find()
        ended = self._watch.ended()
        if ended:
            names = " und ".join(ended)
            raise ControlFailedError(f"{names} hat sich beim Start beendet.")
        if absent:
            return f"{', '.join(absent)} läuft nicht."
        try:
            self._stat.poll()
        except self._linuxcnc.error as error:
            return f"Der Status ist nicht lesbar ({error})."
        if self._stat.ini_filename != self._ini:
            return "Der Status gehört nicht zu dieser INI."
        # Vor dem ersten Durchlauf des Interpreters steht hier 0 (B-23).
        if self._stat.g5x_index < 1:
            return "Der Interpreter ist nicht initialisiert."
        return None

    def _prove_release_chain(self) -> None:
        """Beweise vor dem ersten Einschalten, dass die Kette freigibt und wieder abschaltet.

        LinuxCNC steht dabei im Not-Aus, es bewegt sich nichts. Geprüft wird an den Pins von
        LinuxCNC selbst, damit auch eigene HAL-Zeilen die Kette nicht unbemerkt überbrücken.
        """
        chain = self._chain
        chain.arm(False)
        self._expect(lambda: chain.heartbeat_seen, 0.5, "empfängt kein Lebenszeichen", beating=True)
        self._expect(lambda: not chain.released, 0.1, "gibt frei, ohne scharf zu sein")
        chain.arm(True)
        self._expect(
            lambda: chain.released and not chain.braking, 0.5, "gibt nicht frei", beating=True
        )
        # SAFETY: From here on without a heartbeat. Both stages have to act on their own.
        self._expect(
            lambda: chain.braking, BRAKE_AFTER_SECONDS + 0.15, "bremst nicht ohne Lebenszeichen"
        )
        self._expect(
            lambda: not chain.released,
            RELEASE_ENDS_AFTER_SECONDS + 0.15,
            "schaltet nicht ab ohne Lebenszeichen",
        )
        for _ in range(3):
            chain.beat()
            self._sleep(TICK_SECONDS)
        self._expect(lambda: not chain.released, 0.0, "schaltet sich selbst wieder ein")
        chain.arm(False)

    def _expect(
        self, condition: Callable[[], bool], seconds: float, fault: str, *, beating: bool = False
    ) -> None:
        deadline = self._clock() + seconds
        while not condition():
            if self._clock() > deadline:
                raise ControlFailedError(f"Die Freigabekette {fault}.")
            if beating:
                self._chain.beat()
            self._sleep(TICK_SECONDS)

    # ---- Takt ----------------------------------------------------------------------------------

    def _receive(self) -> None:
        messages = self._channel.receive()
        # SAFETY: The end of the service comes first. No command may delay or replace it.
        if (self._channel.closed or self._stop_requested) and self._stop_deadline is None:
            self._stop_deadline = self._clock() + _SHUT_DOWN_LIMIT_SECONDS
            self._sequence = self._shut_down()
        for message in messages:
            self._answer(message)

    def _answer(self, message: Mapping[str, object]) -> None:
        identifier, name = message.get("id"), message.get("name")
        age = self._clock() - float(message["sent_at"])  # type: ignore[arg-type]
        if self._stop_deadline is not None:
            self._respond(identifier, "Die Steuerung wird gerade beendet.")
        elif name == "disable":
            # SAFETY: Switching off never comes too late, and it replaces a running enable
            # sequence, whose last step would switch on again.
            self._sequence = self._disable(identifier)
        elif age > COMMAND_EXPIRES_AFTER_SECONDS:
            fault = f"Das Kommando kam {age:.1f} s zu spät und wurde verworfen."
            self._respond(identifier, fault)
        else:
            self._respond(identifier, self._begin(name))

    def _respond(self, identifier: object, fault: str | None) -> None:
        self._channel.send(
            {
                "type": "response",
                "id": identifier,
                "status": "accepted" if fault is None else "rejected",
                "message": fault,
            }
        )

    def _begin(self, name: object) -> str | None:
        """Beginne ein Kommando. Zurück kommt der Grund, falls es nicht geht."""
        if name != "enable":
            return f"Der Maschinenprozess kennt {name!r} nicht."
        if self._stat.task_state != self._linuxcnc.STATE_ON or not self._chain.released:
            self._sequence = self._enable()
        return None

    def _call_milltask(self) -> None:
        """Rufe milltask. Hängt er, hängt dieser Takt, und das Lebenszeichen bleibt aus."""
        now = self._clock()
        if now - self._called_at < _CALL_INTERVAL_SECONDS:
            return
        self._command.set_optional_stop(self._stat.optional_stop)
        self._called_at = self._clock()
        if self._called_at - now > _CALL_FAILED_AFTER_SECONDS:
            raise ControlFailedError("milltask antwortet nicht.")

    def _check_realtime(self) -> None:
        """Verlange, dass der Echtzeitteil jedes Lebenszeichen zurückgibt."""
        echo = self._chain.heartbeat_echo
        if echo != self._last_echo:
            self._last_echo, self._beats_without_echo = echo, 0
        elif self._beats_without_echo > _BEATS_WITHOUT_ECHO:
            # SAFETY: A standing servo thread keeps its outputs and would simply go on later. Only
            # ending LinuxCNC takes the outputs away.
            raise ControlFailedError("Der Echtzeitteil von LinuxCNC steht.")

    def _check_estop(self) -> None:
        """Verlange, dass LinuxCNC eine offene Not-Aus-Kette bemerkt."""
        if self._stat.task_state != self._linuxcnc.STATE_ON:
            self._estop_opened_at = None
            return
        now = self._clock()
        if self._estop_opened_at is None:
            if not self._chain.estop_chain_closed:
                self._estop_opened_at = now
            return
        # SAFETY: Without this the program goes on while the drives have no power, and the machine
        # moves as soon as the E-stop is released. A short opening counts, the contactor has
        # dropped out even if the contact is closed again.
        if now - self._estop_opened_at > _ESTOP_LIMIT_SECONDS:
            raise ControlFailedError("LinuxCNC hat den Not-Aus nicht bemerkt.")

    def _advance(self) -> None:
        """Führe den laufenden Ablauf einen Schritt weiter."""
        if self._sequence is None:
            return
        try:
            next(self._sequence)
        except StopIteration:
            self._sequence = None
        except _SequenceError as error:
            self._sequence = None
            self._event("sequence_failed", str(error))
        except self._linuxcnc.error as error:
            # Ein Ablauf, den ein Fehler verlässt, ist zu Ende. Ohne Meldung merkte es niemand.
            self._sequence = None
            self._event("sequence_failed", f"LinuxCNC hat ein Kommando nicht angenommen: {error}")
            raise

    def _observe_release(self) -> None:
        """Melde, wenn die Kette ausgelöst hat, obwohl die Steuerung wieder läuft."""
        released = self._chain.released
        if self._was_released and not released and self._sequence is None:
            gap = self._clock() - (self._last_beat or self._clock())
            self._event(
                "release_lost",
                "Die Freigabekette hat Achsen und Spindel abgeschaltet: Das Lebenszeichen blieb "
                f"{gap:.2f} s aus. Zum Weiterarbeiten neu einschalten und referenzieren.",
            )
        self._was_released = released

    def _beat(self) -> None:
        self._chain.beat()
        self._beats_without_echo += 1
        now = self._clock()
        if self._last_beat is not None:
            self._longest_gap = max(self._longest_gap, now - self._last_beat)
        self._last_beat = now

    def _status(self) -> dict[str, object]:
        return {
            "type": "status",
            "release": {
                "granted": self._chain.released,
                "heartbeat": self._chain.heartbeat_seen,
                "card": None,
                "drives": None,
                "estop_chain": self._chain.estop_chain_closed,
            },
            "longest_gap_ms": round(self._longest_gap * 1000.0, 1),
        }

    # ---- Abläufe -------------------------------------------------------------------------------

    def _enable(self) -> Sequence:
        """Schalte ein. Das ist der einzige Weg, die Freigabekette neu zu schärfen."""
        linuxcnc = self._linuxcnc
        self._command.state(linuxcnc.STATE_ESTOP_RESET)
        yield from self._wait_for(
            lambda: self._stat.task_state != linuxcnc.STATE_ESTOP, 1.0, "Der Not-Aus steht noch an."
        )
        if not self._chain.released:
            # SAFETY: Only a chain that has tripped is armed again. The HAL watchdog restarts on a
            # rising edge, and while disarmed it does not watch the heartbeat at all.
            self._chain.arm(False)
            held_since = self._clock()
            while self._clock() - held_since < _HOLD_LEVEL_SECONDS:
                yield
            self._chain.arm(True)
            yield from self._wait_for(
                lambda: self._chain.released, 0.5, "Die Freigabekette gibt die Maschine nicht frei."
            )
        self._command.state(linuxcnc.STATE_ON)
        yield from self._wait_at_most(lambda: self._stat.task_state == linuxcnc.STATE_ON, 1.0)
        # Bei offener Hardwarekette verlässt LinuxCNC den Not-Aus nur für einen Augenblick.
        if self._stat.task_state == linuxcnc.STATE_ESTOP:
            raise _SequenceError("Der Not-Aus steht noch an.")
        if self._stat.task_state != linuxcnc.STATE_ON:
            raise _SequenceError("LinuxCNC hat die Maschine nicht eingeschaltet.")

    def _disable(self, identifier: object) -> Sequence:
        """Brich jede Bewegung ab, schalte nach dem Bremsen aus und bestätige erst dann."""
        # SAFETY: A failed step must not prevent the next one.
        with contextlib.suppress(self._linuxcnc.error):
            self._command.abort()
        # SAFETY: Brake first. An axis that loses its power at speed loses steps, and nobody would
        # notice. But never wait for an axis that does not stop.
        yield from self._wait_at_most(self._stands_still, _BRAKE_BEFORE_OFF_SECONDS)
        with contextlib.suppress(self._linuxcnc.error):
            self._command.state(self._linuxcnc.STATE_OFF)
        yield from self._wait_at_most(lambda: self._stat.task_state != self._linuxcnc.STATE_ON, 1.0)
        if self._stat.task_state == self._linuxcnc.STATE_ON:
            fault = "LinuxCNC hat die Maschine nicht ausgeschaltet."
            self._respond(identifier, fault)
            # SAFETY: Without a heartbeat the realtime part takes the release away. That works
            # even if LinuxCNC ignores every command.
            raise ControlFailedError(fault)
        self._respond(identifier, None)

    def _shut_down(self) -> Sequence:
        """Halte geregelt an, schalte aus und beende den Prozess. LinuxCNC räumt danach auf."""
        # SAFETY: Runs when the service is gone. A failed step must not prevent the next one.
        with contextlib.suppress(self._linuxcnc.error):
            self._command.abort()
        yield from self._wait_at_most(self._stands_still, _STANDSTILL_TIMEOUT_SECONDS)
        with contextlib.suppress(self._linuxcnc.error):
            self._command.state(self._linuxcnc.STATE_OFF)
        yield from self._wait_at_most(lambda: self._stat.task_state != self._linuxcnc.STATE_ON, 0.5)
        self._exit_code = EXIT_REQUESTED

    def _wait_for(self, condition: Callable[[], bool], seconds: float, fault: str) -> Sequence:
        """Warte über Takte hinweg auf ``condition`` oder scheitere mit ``fault``."""
        yield from self._wait_at_most(condition, seconds)
        if not condition():
            raise _SequenceError(fault)

    def _wait_at_most(self, condition: Callable[[], bool], seconds: float) -> Sequence:
        yield
        deadline = self._clock() + seconds
        while not condition() and self._clock() < deadline:
            yield

    def _stands_still(self) -> bool:
        return all(abs(joint["velocity"]) < _STANDSTILL_MM_PER_SECOND for joint in self._joints())

    def _joints(self) -> list[Mapping[str, float]]:
        return list(self._stat.joint[: self._stat.joints])

    # ---- Ausfall -------------------------------------------------------------------------------

    def _fail(self, cause: str) -> None:
        """Gib kein Lebenszeichen mehr und ende, sobald die Freigabekette abgeschaltet hat."""
        self._sequence = None
        self._ends_at = self._clock() + _LINGER_SECONDS
        self._announce_failure(cause)

    def _announce_failure(self, cause: str) -> None:
        print(f"Maschinenprozess: {cause}", file=sys.stderr, flush=True)
        self._event("control_failed", cause)

    def _event(self, name: str, message: str) -> None:
        self._channel.send({"type": "event", "name": name, "message": message})
