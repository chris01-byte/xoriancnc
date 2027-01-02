"""Der Maschinenprozess: fester Takt zwischen LinuxCNC und Service (ADR-0023).

Regeln für jede Änderung an diesem Modul:

* Kein Takt wartet auf eine Bewegung, siehe ``driver``.
* Keine Netzwerk- und keine Dateiarbeit.
* Das Lebenszeichen kommt zuletzt und nur aus :meth:`MachineProcess.tick`.
"""

from __future__ import annotations

import sys
import time
import traceback
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from pathlib import PurePath
from types import ModuleType
from typing import Protocol

from core.machine.driver import Braking, ControlFailedError, Driver
from core.machine.dry_run import ZHolder
from core.machine.homing_watch import HomingRoom
from core.machine.operations import HomeSwitches, Operations, ReleaseChain
from core.machine.probing import ProbeSetup
from core.machine.release_chain import BRAKE_AFTER_SECONDS, CARD_FAILED, CARD_SILENT, Timing
from core.machine.release_proof import UnprovenChainError
from core.machine.tool_change import ToolChanger
from core.state_machine import STOPPING_ACTIONS, AxisName
from core.texts import seconds_text

TICK_SECONDS = 0.02
_STATUS_EVERY_TICKS = 2

# SAFETY: The realtime part samples every millisecond. A heartbeat that changes back within that
# time never happened for it. So a late tick is not made up for at once.
_MINIMUM_PAUSE_SECONDS = 0.005

# SAFETY: Every command to LinuxCNC takes up to 50 ms. Whatever the service sends, the heartbeat has
# to come in time: Once a tick has lasted this long, commands wait for the next one.
_COMMANDS_UNTIL_SECONDS = 0.04

# ``set_optional_stop`` quittiert milltask in jedem Zustand in höchstens 35 ms (P06). Das Python-
# Modul von LinuxCNC gibt nach 5 s auf, ohne einen Fehler zu melden.
_CALL_INTERVAL_SECONDS = 0.2
_CALL_FAILED_AFTER_SECONDS = 4.0
# Solange milltask Meldungen ausgibt, lebt er und kann nicht antworten.
_CALL_POSTPONED_SECONDS = 1.0

# LinuxCNC fragt die Not-Aus-Kette alle 10 ms ab und reagiert gewöhnlich nach 60 ms.
_ESTOP_LIMIT_SECONDS = 0.5

# So viele Lebenszeichen darf der Echtzeitteil schuldig bleiben, zusammen 0,3 s.
_BEATS_WITHOUT_ECHO = 15

_READY_TIMEOUT_SECONDS = 15.0
_TROUBLE_LIMIT_SECONDS = 1.0

# So viel länger nach einem Ausfall bleiben, als die Freigabekette zum Abschalten braucht. Erst
# danach darf LinuxCNC den Echtzeitteil entladen.
_LINGER_SECONDS = 0.3

# SAFETY: So long it may take to stop and switch off, counted from the moment when the machine stops
# becoming slower: A heavy one needs 4 s for braking alone. After that the process ends in any case,
# and LinuxCNC with it, without a ramp.
_SHUT_DOWN_LIMIT_SECONDS = 3.0

EXIT_REQUESTED = 0
EXIT_NOT_READY = 3
EXIT_CONTROL_FAILED = 4


class Channel(Protocol):
    """Verbindung zum Service, siehe ``core.machine.channel``."""

    @property
    def closed(self) -> bool: ...

    def send(self, message: Mapping[str, object], *, droppable: bool = False) -> None: ...

    def flush(self) -> None: ...

    def receive(self) -> list[dict[str, object]]: ...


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
        tools: ToolChanger,
        switches: HomeSwitches,
        z_holder: ZHolder,
        watch: Watch,
        channel: Channel,
        ini: str,
        accelerations: Sequence[float],
        fastest_mm_s: Sequence[float],
        homing_rooms: Mapping[AxisName, HomingRoom],
        timing: Timing,
        resting_speed: float,
        probe: ProbeSetup | None = None,
        *,
        programs: PurePath,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._linuxcnc = linuxcnc
        self._stat = linuxcnc.stat()
        self._command = linuxcnc.command()
        self._chain = chain
        self._timing = timing
        self._watch = watch
        self._channel = channel
        self._ini = ini
        self._clock = clock
        self._sleep = sleep
        self._driver = Driver(linuxcnc, self._stat, self._command, accelerations, clock)
        self._outbox: deque[Mapping[str, object]] = deque()
        self._operations = Operations(
            self._driver,
            chain,
            tools,
            switches,
            z_holder,
            homing_rooms,
            timing,
            resting_speed,
            probe or ProbeSetup(),
            fastest_mm_s,
            self._outbox.append,
            programs,
        )
        self._inbox: deque[dict[str, object]] = deque()
        self._stop_requested = False
        self._shutting_down: Braking | None = None
        self._ends_at: float | None = None
        self._exit_code: int | None = None
        self._ticks = 0
        self._measured_at = 0.0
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
        end = self._shutting_down
        if end is not None and end.seconds_since_slower() >= _SHUT_DOWN_LIMIT_SECONDS:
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
            if self._operations.withholds_heartbeat:
                self._last_beat = None  # Diese Lücke ist Absicht.
            else:
                self._beat()

    def _work(self) -> None:
        began_at = self._clock()
        self._receive()
        ended = self._watch.ended()
        if ended:
            names = " und ".join(ended)
            raise ControlFailedError(f"{names} hat sich beendet.")
        self._driver.collect_messages()
        self._call_milltask()
        self._measured_at = self._clock()
        self._stat.poll()
        self._check_realtime()
        self._check_card()
        self._check_estop()
        # Kommandos gelten erst jetzt, geprüft gegen den Status dieses Taktes.
        self._operations.observe()
        self._carry_out_commands(began_at + _COMMANDS_UNTIL_SECONDS)
        self._operations.advance()
        if self._operations.shut_down_complete:
            self._exit_code = EXIT_REQUESTED
        self._observe_release()
        self._report()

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
        if self._chain.condition("card") is False:
            return self._why_the_card_is_lost
        # Vor dem ersten Durchlauf des Interpreters steht hier 0 (B-23).
        if self._stat.g5x_index < 1:
            return "Der Interpreter ist nicht initialisiert."
        return None

    def _prove_release_chain(self) -> None:
        """Beweise vor dem ersten Einschalten, dass die Kette wirkt.

        SAFETY: If the card or a drive reports a fault right now, that cannot be shown completely.
        Then ``machine.enable`` proves it before it switches on for the first time.
        """
        operations = self._operations
        try:
            for _ in operations.prove_release_chain():
                self._sleep(TICK_SECONDS)
        except UnprovenChainError as error:
            self._check_card()
            raise ControlFailedError(str(error)) from error

    # ---- Takt ----------------------------------------------------------------------------------

    def _receive(self) -> None:
        self._inbox.extend(self._channel.receive())
        # SAFETY: The end of the service comes first. No command may delay or replace it.
        if (self._channel.closed or self._stop_requested) and self._shutting_down is None:
            self._shutting_down = Braking(self._driver)
            self._operations.shut_down()

    def _carry_out_commands(self, until: float) -> None:
        """Führe die Kommandos in ihrer Reihenfolge aus, solange der Takt Zeit dafür hat."""
        while self._inbox:
            if self._clock() >= until:
                if not any(command["name"] in STOPPING_ACTIONS for command in self._inbox):
                    return
                # SAFETY: A stop never waits. What was sent before it must not begin after it.
                while self._inbox[0]["name"] not in STOPPING_ACTIONS:
                    self._operations.refuse(
                        self._inbox.popleft(), "Ein Stopp hat das Kommando überholt."
                    )
            self._operations.execute(self._inbox.popleft())

    def _call_milltask(self) -> None:
        """Rufe milltask. Hängt er, hängt dieser Takt, und das Lebenszeichen bleibt aus."""
        now = self._clock()
        silent_for = now - self._called_at
        if silent_for < _CALL_INTERVAL_SECONDS:
            return
        if self._driver.ticks_without_message < 2 and silent_for < _CALL_POSTPONED_SECONDS:
            return
        self._driver.adjust("set_optional_stop", self._stat.optional_stop)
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

    def _check_card(self) -> None:
        """Beende die Steuerung, sobald die Karte ausgefallen ist.

        SAFETY: The axes stand already, the card is part of the release chain. But her driver never
        speaks with her again until LinuxCNC starts anew, and her pins keep what they said last: a
        released E-stop, free limit switches, drives in order. Nobody may see that or rely on it.
        """
        if self._chain.condition("card") is False:
            raise ControlFailedError(self._why_the_card_is_lost)

    @property
    def _why_the_card_is_lost(self) -> str:
        return CARD_SILENT if self._chain.card_is_silent else CARD_FAILED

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

    def _observe_release(self) -> None:
        """Melde, wenn die Kette ausgelöst hat, obwohl die Steuerung wieder läuft."""
        released = self._chain.released and not self._operations.withholds_heartbeat
        if self._was_released and not released and not self._operations.withholds_heartbeat:
            cause = self._operations.obstacle_to_release()
            if cause is None:
                gap = seconds_text(self._clock() - (self._last_beat or self._clock()))
                cause = f"Das Lebenszeichen blieb {gap} aus."
            text = (
                f"Die Freigabekette hat Achsen und Spindel abgeschaltet: {cause} Zum "
                "Weiterarbeiten neu einschalten und referenzieren."
            )
            self._outbox.append(_event("release_lost", text))
        self._was_released = released

    def _beat(self) -> None:
        self._chain.beat()
        self._beats_without_echo += 1
        now = self._clock()
        if self._last_beat is not None:
            gap = now - self._last_beat
            self._longest_gap = max(self._longest_gap, gap)
            if gap > BRAKE_AFTER_SECONDS:
                # Für das Protokoll: Hat LinuxCNC gestockt oder der Rechner diesen Prozess?
                waited = seconds_text(self._driver.waited_seconds)
                text = (
                    f"Lebenszeichen {seconds_text(gap)} ausgeblieben, davon {waited} in LinuxCNC."
                )
                print(text, file=sys.stderr, flush=True)
        self._last_beat = now
        self._driver.waited_seconds = 0.0

    def _report(self) -> None:
        """Schicke den Status, danach Antworten und Ereignisse.

        Wer eine Antwort bekommt, soll ihre Wirkung im Status schon sehen.
        """
        tools = self._operations.new_tools()
        if tools is not None:
            # SAFETY: Before the status with the new revision. A check for that revision would
            # otherwise use the old lengths and still count.
            self._channel.send(tools)
        if self._outbox or self._ticks % _STATUS_EVERY_TICKS == 0:
            self._channel.send(self._status(), droppable=True)
        self._send_outbox()

    def _send_outbox(self) -> None:
        while self._outbox:
            self._channel.send(self._outbox.popleft())

    def _status(self) -> dict[str, object]:
        return {
            "type": "status",
            "measured_at": self._measured_at,
            "activity": self._operations.activity,
            "machine": self._operations.document(),
            "release": {
                "granted": self._chain.released,
                "heartbeat": self._chain.heartbeat_seen,
                "card": self._chain.condition("card"),
                "drives": self._chain.condition("drives"),
                "estop_chain": self._chain.estop_chain_closed,
            },
            "inputs": self._chain.inputs,
            "longest_gap_ms": round(self._longest_gap * 1000.0, 1),
        }

    # ---- Ausfall -------------------------------------------------------------------------------

    def _fail(self, cause: str) -> None:
        """Gib kein Lebenszeichen mehr und ende, sobald die Freigabekette abgeschaltet hat."""
        self._ends_at = self._clock() + self._timing.release_ends_after + _LINGER_SECONDS
        self._operations.abandon()
        self._send_outbox()
        self._announce_failure(cause)

    def _announce_failure(self, cause: str) -> None:
        print(f"Maschinenprozess: {cause}", file=sys.stderr, flush=True)
        self._channel.send(_event("control_failed", cause))


def _event(name: str, message: str) -> dict[str, object]:
    return {"type": "event", "name": name, "severity": "error", "message": message}
