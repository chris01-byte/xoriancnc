"""Was der Maschinenprozess mit LinuxCNC tut: Kommandos prüfen, ausführen, verfolgen (ADR-0025).

Mehrschrittiges ist ein Vorgang: ein Generator, der je Takt einen Schritt macht. Es läuft
höchstens einer. Was scheitert, wirft :class:`OperationError`, und :meth:`Operations._conduct`
hält dann die Maschine an. Das gilt für jeden Vorgang, auch für neue.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import PurePath
from typing import Any, Literal, Protocol, cast

from core.linuxcnc_messages import says_nothing_new
from core.machine import readings
from core.machine.activity import ProgramRun, activity_of
from core.machine.driver import (
    ControlFailedError,
    Driver,
    OperationError,
    Steps,
    UnsafeStateError,
)
from core.machine.dry_run import UP, DryRun, ZHolder
from core.machine.homing_watch import HomingRoom, HomingSample, HomingWatch
from core.machine.jogs import HeldJogs
from core.machine.note_limit import NoteLimit
from core.machine.offsets import Offsets, Vector, interpreter_uses_another_system, modes_of
from core.machine.probing import Kind, ProbeSetup, Probing
from core.machine.release_chain import Timing
from core.machine.release_proof import ReleaseProof, UnprovenChainError
from core.machine.setup_mode import SetupMode, into_joint_mode
from core.machine.tool_change import ToolChange, ToolChanger
from core.preview.program_text import ProgramText
from core.run_copy import may_be_opened, may_be_started
from core.state_machine import (
    AXES,
    COORDINATE_SYSTEMS,
    KEEPS_THE_CHECK_VALID,
    PROBING_ACTIONS,
    PROGRAM_START_CODES,
    SKIPS_OPTIONAL_BLOCKS,
    STOPPING_ACTIONS,
    Activity,
    AxisName,
    MachineState,
    ProgramState,
    RejectionReason,
    RunMode,
    check_command,
)
from core.texts import code_number, decimal_text, seconds_text
from core.tool_data import (
    SAY_WHAT_IS_IN_IT,
    AbortedChange,
    ToolData,
    ToolsInUse,
    may_be_in,
    tools_from,
    wrong_axes,
)
from core.unsafe_code import first_unsafe_line
from core.zero_points import fixed_place_number

# SAFETY: A command that waited while this process was stuck is no longer what the operator wants.
COMMAND_EXPIRES_AFTER_SECONDS = 0.5

# SAFETY: Second and third step of the stop ladder. The first of these counts from the moment when
# the axes stop becoming slower.
_ABORT_MARGIN_SECONDS = 0.35
_OFF_TIMEOUT_SECONDS = 0.4

# SAFETY: The realtime part samples every millisecond, so every level is held long enough.
_HOLD_LEVEL_SECONDS = 0.02

# So lange darf zwischen zwei Achsgruppen der Referenzfahrt alles stillstehen.
_HOMING_PAUSE_SECONDS = 0.5
_TOLERANCE_MM = 0.001
_ON_TOP_MM = 0.01
# So weit darf eine Achse neben dem geprüften Bereich liegen, etwa durch Rundung im Bogen.
_RANGE_MARGIN_MM = 0.1
_TIDY_AGAIN_SECONDS = 5.0
_REMEMBERED_ERRORS = 10
_ESTOP_ACTIVE = "Der Not-Aus steht noch an."
_LEAVES_A_LIMIT_BY_MM = 5.0
_FEELS_FOR_THE_WAY_BY_MM = 1.0
_STILL_MEANT_SECONDS = 1.0
"""So lange nach dem Loslassen des Knopfes rechnet jemand noch damit, dass die Achse losfährt."""
_Z_IS_FREE_WITHIN_SECONDS = 0.5
"""So lange braucht die Sperre des Probelaufs höchstens, bis sie sich ohne Strom löst."""
_DRIVES_RECOVER_WITHIN_SECONDS = 3.0
"""So lange brauchen Antriebe höchstens, bis sie nach dem Einschalten ihre Störung zurücknehmen."""

# So viele Byte nimmt LinuxCNC für eine MDI-Zeile an.
_LONGEST_LINE = 254

# Was der offene Vorgang schon tut, muss nicht noch einmal beginnen.
_ALREADY_COVERED_BY: Mapping[str, frozenset[str]] = {
    "program.stop": frozenset({"program.stop"}),
    "machine.disable": frozenset({"program.stop", "machine.disable"}),
}
_WORKS_WITHOUT_POWER = frozenset(
    {
        "axis.leave_limit",
        "machine.enable",
        "machine.disable",
        "program.stop",
        "program.load",
        "tool.table.update",
    }
)
# Hier hat LinuxCNC vielleicht schon getan, was ein Stopp unterbricht.
_SETS_THE_ZERO_POINT = frozenset(
    {"wcs.zero_axis", "wcs.set_active", "wcs.take_back", "probe.apply"}
)
_JOGS = frozenset({"jog.start", "jog.increment", "setup.step"})
_NEEDS_A_RESTING_SPINDLE = frozenset({"setup.enter", "spindle.try"})
# SAFETY: Whoever sets up stands at the machine. Nobody else may send an axis on a long way then.
_BELONGS_TO_THE_SETUP_MODE = frozenset({"setup.step", "axis.home"})
# Auf dem Weg zum Anfang eines Programms halten sie die Fahrt dorthin an, nicht das Programm.
_PAUSES = frozenset({"program.pause", "program.resume"})
# Danach läuft ein Programm weiter, oder der Einrichtbetrieb. Alle anderen Vorgänge enden mit einer
# bereiten Maschine.
_GOES_ON = frozenset(
    {"program.start", "program.pause", "program.resume", "setup.enter", "setup.step"}
)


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

    def condition(self, name: str) -> bool | None: ...

    @property
    def card_is_silent(self) -> bool: ...

    @property
    def inputs(self) -> Mapping[str, bool]: ...

    def tell_about_the_probe(self, *, is_in: bool, may_be_in: bool) -> None: ...


class HomeSwitches(Protocol):
    """Die Referenzschalter, wie LinuxCNC sie sieht, siehe ``core.machine.pins``."""

    def home_switch_tripped(self, joint: int) -> bool: ...

    def homing(self, joint: int) -> HomingSample: ...


@dataclass
class _Program:
    """Das geladene Programm und was aus ihm geworden ist."""

    name: str
    path: str
    state: ProgramState = "loaded"
    mode: RunMode | None = None
    """So lief es zuletzt. ``None``: noch gar nicht."""
    line: int | None = None
    travelled_mm: float = 0.0


@dataclass
class _Operation:
    """Der offene Vorgang."""

    name: str
    steps: Steps
    waiting: list[object] = field(default_factory=list)
    """Kommandos, die noch auf ihre Antwort warten."""
    needs_power: bool = False
    line: object = None
    """Kennung des Kommandos, falls es eine MDI-Zeile ist. Beantwortet ist sie vor ihrem Ende."""
    is_on_hold: bool = False
    """Der Bediener hat die Fahrt zum Anfang des Programms angehalten."""
    is_held_by_linuxcnc: bool = False
    """Und LinuxCNC weiß davon. Nur dann lässt es sich auch wieder weiterfahren."""
    has_stopped: bool = False
    """Alles steht, und was er noch tut, bewegt nichts mehr. Ein Stopp ist damit schon erfüllt."""

    @property
    def cannot_be_undone(self) -> bool:
        """Melde, ob ein Stopp hier nichts mehr aufhält: LinuxCNC liest die Tabelle schon."""
        return self.name == "tool.table.update"


class Operations:
    """Nimmt Kommandos an, führt den offenen Vorgang weiter und verfolgt Jogs und Programm."""

    def __init__(
        self,
        driver: Driver,
        chain: ReleaseChain,
        tools: ToolChanger,
        switches: HomeSwitches,
        z_holder: ZHolder,
        homing_rooms: Mapping[AxisName, HomingRoom],
        timing: Timing,
        resting_speed: float,
        probe: ProbeSetup,
        fastest_mm_s: Sequence[float],
        send: Callable[[Mapping[str, object]], None],
        programs: PurePath,
    ) -> None:
        """``programs`` ist der Ordner mit den Laufkopien. Nur von dort öffnet LinuxCNC etwas."""
        self._driver = driver
        self._programs = programs
        self._setup = SetupMode(driver, fastest_mm_s)
        self._resting_speed = resting_speed
        """Diese Drehzahl gilt nach jedem Lauf."""
        self._chain = chain
        self._proof = ReleaseProof(chain, timing, driver.clock, self.obstacle_to_release)
        self._is_chain_proven = False
        self.withholds_heartbeat = False
        """Gerade beweist jemand, dass die Freigabekette ohne Lebenszeichen abschaltet."""
        self._switches = switches
        self._homing_rooms = homing_rooms
        self._send = send
        self._jogs = HeldJogs(driver, self._report_deadman)
        self._tool_change = ToolChange(tools, driver.clock)
        self._dry_run = DryRun(driver, z_holder, tools, self._enter)
        self._probing = Probing(driver, lambda: chain.inputs, self._enter, probe)
        self._probe_would_turn = False
        self._notes = NoteLimit(driver.clock)
        self._told: deque[str] = deque(maxlen=_REMEMBERED_ERRORS)
        """Was LinuxCNC seit dem letzten Kommando des Bedieners schon an Fehlern gemeldet hat."""
        self._operation: _Operation | None = None
        self._interrupted: _Operation | None = None
        """Vorgang, der nach dem Stopp noch zu Ende geht."""
        self._tools: ToolsInUse | None = None
        """Womit LinuxCNC rechnet, so wie der Service es weiß."""
        self._tools_unsent = False
        self._program: _Program | None = None
        self._run: ProgramRun | None = None
        self._run_interrupted = False
        """Seit dem letzten Lauf war Z nicht ganz oben."""
        """Der letzte Lauf endete, bevor sein Programm zu Ende war."""
        self._checked_range: Mapping[str, Any] | None = None
        self._single_block = False
        self._revision = 0
        self._aligned = True
        """Der Interpreter rechnet mit den Versätzen, die der Status nennt."""
        self._alignment_failed = False
        self._to_restore: Offsets | None = None
        """Diese Versätze gelten, bis der nächste Abgleich gelungen ist."""
        self._finished_command: object = None
        """Kennung der MDI-Zeile oder des Programms, das zuletzt bis zu seinem Ende lief."""
        self._start_command: object = None
        """Und die, mit der zuletzt ein Programm begann."""
        """Kennung der letzten MDI-Zeile, die niemand vor ihrem Ende abgebrochen hat."""
        self._typed_modes: str | None = None
        """Modale G-Codes des Bedieners, die ein Abbruch verstellt haben kann."""
        self._spindle_should_turn = False
        self._spindle_switched_at: float | None = None
        self._tidy_after = float("-inf")
        self._ending = False
        self._shut_down_complete = False

    # ---- Sicht des Taktes --------------------------------------------------------------------

    @property
    def activity(self) -> Activity:
        """Nenne, was die Maschine gerade tut."""
        name = self._operation.name if self._operation is not None else None
        activity = activity_of(
            self._driver.now,
            quiet_ticks=self._driver.quiet_ticks,
            held_ticks=self._driver.held_ticks,
            sequence=name,
            jogging=bool(self._jogs),
            setup=self._setup.is_on,
            program_active=self._run is not None or name == "program.start",
            on_hold=self._operation is not None and self._operation.is_on_hold,
        )
        # SAFETY: As long as Z is held LinuxCNC is wrong about where she is. Nothing may begin then.
        return "moving" if activity == "idle" and self._dry_run.is_held else activity

    @property
    def _tool_in_spindle(self) -> int:
        """Nenne das Werkzeug, das wirklich steckt. Im Probelauf wechselt niemand."""
        tool = self._dry_run.tool
        return readings.tool_in_spindle(self._driver.stat) if tool is None else tool

    @property
    def shut_down_complete(self) -> bool:
        """Melde, ob nach ``shut_down`` alles Mögliche getan ist."""
        return self._shut_down_complete

    def observe(self) -> None:
        """Nimm den frisch gelesenen Status auf. Kommt in jedem Takt zuerst."""
        # Im Probelauf hält sie der Echtzeitteil zurück.
        shall_turn = readings.spindle_shall_turn(self._driver.stat) and not self._dry_run.is_held
        if shall_turn != self._spindle_should_turn:
            self._spindle_should_turn = shall_turn
            self._spindle_switched_at = self._driver.clock()
        confirmed = None
        if self._dry_run.is_on:
            self._watch_the_dry_run()
        else:
            confirmed = self._tool_change.observe(self._tool_in_spindle)
        for text in self._driver.observe(tool_change=self._tool_change.waiting):
            if self._notes.admit():
                self._event("linuxcnc_message", "info", text)
        omitted = self._notes.omitted()
        if omitted:
            text = f"{omitted} weitere Meldungen des Programms ausgelassen."
            self._event("notes_omitted", "info", text)
        if self._run is not None:
            self._run.observe(self._driver.now, readings.commanded_position(self._driver.stat))
            if self._driver.errors:
                self._run.interrupt("failed")
            self._watch_range()
        if confirmed is not None:
            command_id, taken = confirmed
            self._respond(command_id, None if taken else "not_executed")
            if not taken:
                self._stop_by_itself("LinuxCNC nimmt die Bestätigung des Werkzeugs nicht an.")
        self._watch_the_probe(shall_turn=shall_turn)
        if self._run_interrupted and self._stands_on_top:
            self._run_interrupted = False  # Jetzt ist der Fräser auf jeden Fall heraus.
        aborted = self._tool_change.new_abort()
        if aborted is not None:
            self._report_aborted_change(aborted)
        if not self._driver.powered:
            self._aligned = self._alignment_failed = False
            self._typed_modes = None
            self._dry_run.let_go()
            self._setup.end()
        elif self._setup.is_forgotten and self._operation is None:
            self._leave_setup()
            self._event(
                "setup_ended",
                "info",
                "Der Einrichtbetrieb ist zu Ende: Fünf Minuten lang hat ihn niemand benutzt.",
            )
        # SAFETY: The realtime part stops a jog where a contact begins, but the command for a second
        # axis may arrive just after that. It went on along the part with full speed (B-362).
        # LinuxCNC has already said why the first one stands.
        self._jogs.end_faster_than(self._probing.jog_limit_mm_min)
        disobedient = self._jogs.watch()
        if disobedient is not None:
            self._stop_by_itself(
                f"Der Jog der Achse {disobedient.upper()} endet nicht, alles wird abgebrochen."
            )

    def _watch_the_dry_run(self) -> None:
        """Achte darauf, dass Z steht, und bestätige jeden Werkzeugwechsel selbst."""
        fault = self._dry_run.find_fault()
        if fault is not None:
            # SAFETY: Whatever is wrong there, the program is going to full depth right now.
            self._stop_by_itself(f"{fault} Die Maschine wird ausgeschaltet.", switch_off=True)
            return
        try:
            wanted = self._dry_run.pass_tool_change()
        except OperationError as error:
            self._stop_by_itself(str(error))
            return
        if wanted is not None and self._notes.admit():
            # SAFETY: First what to do. On a phone nobody reads farther than this.
            stays = self._dry_run.tool
            stays_in = f"bleibt T{stays} in der Spindel" if stays else "bleibt die Spindel leer"
            what = f"T{wanted}" if wanted else "eine leere Spindel"
            text = f"Nicht wechseln: Im Probelauf {stays_in}. Hier verlangt das Programm {what}."
            self._event("tool_change_passed", "info", text)

    def _watch_the_probe(self, *, shall_turn: bool) -> None:
        """Verfolge die Taster, und dass die Spindel mit einem darin nicht drehen soll.

        SAFETY: The realtime part keeps her from turning. But a program would wait for her speed for
        ever, and nobody would know why.
        """
        probing, is_told = self._probing, self._tool_change.is_told
        probing.observe()
        if probing.tool is None:
            return
        in_spindle = self._tool_in_spindle
        last_tools = () if is_told else probing.last_tools
        # SAFETY: He puts it in while LinuxCNC still waits. And with „T99“ and then „M6 M3“ the
        # spindle was released for some milliseconds, until somebody here saw the change.
        is_in = self._tool_change.wanted == probing.tool or may_be_in(
            probing.tool, in_spindle, self._tool_change.aborted, last_tools
        )
        probing.may_hold_the_probe = is_in
        self._chain.tell_about_the_probe(is_in=is_in, may_be_in=is_in or not is_told)
        if shall_turn and is_in and not self._probe_would_turn:
            why = f"Mit T{probing.tool}, dem Taster, dreht sich die Spindel nicht."
            if in_spindle != probing.tool:
                why = (
                    f"Vielleicht steckt noch T{probing.tool}, der Taster. Die Spindel dreht sich "
                    f"erst, wenn das feststeht. Bitte {SAY_WHAT_IS_IN_IT}."
                )
            self._stop_by_itself(why)
        self._probe_would_turn = shall_turn and is_in

    def _report_aborted_change(self, aborted: AbortedChange) -> None:
        """Sage, womit LinuxCNC weiter rechnet.

        SAFETY: Whoever has already put in T2 and then stops has T2 in the spindle, but LinuxCNC
        goes on with the length of T1. It never asks for T1 again.
        """
        wanted, in_spindle = aborted.wanted[-1], aborted.in_spindle
        change = f"Der Wechsel auf T{wanted}" if wanted else "Das Leeren der Spindel"
        goes_on = f"T{in_spindle}" if in_spindle else "einer leeren Spindel"
        self._event(
            "tool_change_aborted",
            "warning",
            f"{change} wurde abgebrochen. LinuxCNC rechnet weiter mit {goes_on}. Bitte nachsehen "
            f"und {SAY_WHAT_IS_IN_IT}.",
        )

    def _watch_range(self) -> None:
        """Beende das Programm, sobald eine Achse weiter fährt, als die Startprüfung sagte.

        SAFETY: The last net. Whatever preview and check do not know about LinuxCNC, the axis stops
        soon after leaving the range the operator has seen, at 3000 mm/min after about 10 mm.
        """
        wanted = self._checked_range
        if self._run is None or wanted is None:
            return
        position = readings.commanded_position(self._driver.stat)
        for axis, place in zip(AXES, position, strict=True):
            low, high = wanted["min"][axis], wanted["max"][axis]
            if not low - _RANGE_MARGIN_MM <= place <= high + _RANGE_MARGIN_MM:
                self._stop_by_itself(
                    f"Achse {axis.upper()} verlässt den geprüften Bereich von {_mm(low)} bis "
                    f"{_mm(high)} mm. Das Programm ist abgebrochen."
                )
                return

    def advance(self) -> None:
        """Führe den offenen Vorgang einen Schritt weiter oder beginne, was von selbst folgt."""
        if self._operation is None:
            self._begin_what_follows()
        operation = self._operation
        if operation is None:
            self._forward_errors()
            return
        try:
            if operation.needs_power and not self._driver.powered:
                operation.needs_power = False
                operation.steps.throw(OperationError("Abgebrochen, die Maschine ging dabei aus."))
            else:
                next(operation.steps)
        except StopIteration:
            self._close(operation, None)
        except OperationError as error:
            self._close(operation, error)
        except self._driver.linuxcnc.error as error:
            self._close(operation, _not_accepted(error))
        except ControlFailedError as error:
            # Den Ausfall meldet der Takt. Hier fehlt nur die Antwort auf das Kommando.
            self._drop_operation(str(error))
            raise

    def execute(self, message: Mapping[str, Any]) -> None:
        """Prüfe ein Kommando gegen den Zustand dieses Taktes und beginne es."""
        name, command_id = message["name"], message["id"]
        # Wer es noch einmal versucht, bekommt auch denselben Grund noch einmal.
        self._told.clear()
        # SAFETY: A time in the future would prolong every deadline that counts from it.
        sent_at = min(float(message["sent_at"]), self._driver.clock())
        reason: RejectionReason | None = None
        text: str | None = None
        if self._ending:
            reason, text = "control_failed", "Die Steuerung wird gerade beendet."
        elif name not in STOPPING_ACTIONS:
            # SAFETY: Stopping needs no permission and never comes too late.
            age = self._driver.clock() - sent_at
            if age > COMMAND_EXPIRES_AFTER_SECONDS:
                reason = "not_executed"
                late = seconds_text(age, digits=1)
                text = f"Das Kommando kam {late} zu spät und wurde verworfen."
            else:
                reason = check_command(name, self._state())
        if reason is None:
            reason, text = self._obstacle_to(name, message["params"]) or (None, None)
        if reason is not None:
            self._respond(command_id, reason, text, begun=False)
            return
        if name not in KEEPS_THE_CHECK_VALID:
            self._revision += 1
        try:
            self._start(name, message["params"], command_id, sent_at)
        except self._driver.linuxcnc.error as error:
            self._respond(command_id, "not_executed", str(_not_accepted(error)))
        except OperationError as error:
            self._respond(command_id, error.reason, str(error))

    def _obstacle_to(
        self, name: str, params: Mapping[str, Any]
    ) -> tuple[RejectionReason, str | None] | None:
        """Nenne, was außer der Tätigkeit noch gegen ein Kommando spricht. Dann beginnt es nicht."""
        against: tuple[RejectionReason, str | None] | None = None
        if name in PROBING_ACTIONS:
            against = self._obstacle_to_probing(_kind_of(name))
        elif name == "mdi.execute":
            unusable, block = _why_unusable(params["line"]), params["line"].encode("utf-8")
            if unusable is not None:
                against = "invalid_params", unusable
            elif ProgramText(block).may_hit_something(1):
                against = _not_available(self._probing.obstacle_to_moving())
        elif name == "program.start":
            against = _not_available(self._probing.obstacle_to_moving())
            if params["revision"] != self._revision:
                # SAFETY: Compared in the very tick that starts the program. Nothing can come
                # between.
                against = "check_outdated", None
        elif name == "machine.park_and_disable":
            against = self._obstacle_to_parking(params["max_tool_mm"])
        elif name in _NEEDS_A_RESTING_SPINDLE and readings.spindle_is_switched_on(
            self._driver.stat
        ):
            # SAFETY: Whoever sets up has his hands in the machine.
            against = "busy", "Die Spindel ist eingeschaltet. Bitte zuerst „Stopp“ drücken."
        elif name == "spindle.try" and not self._spindle_has_come_to_rest(params["coasts_s"]):
            # SAFETY: Refused and not put off. Else she would begin to turn when nobody expects it.
            against = "busy", "Die Spindel läuft noch aus. Bitte gleich noch einmal drücken."
        elif name in _BELONGS_TO_THE_SETUP_MODE:
            against = self._setup.obstacle_to(params.get("owner"))
        if against is None and name in _JOGS:
            sign = int(_signed(params["direction"], 1))
            against = _not_available(self._probing.obstacle_to_jogging(params["axis"], sign))
        return against

    def refuse(self, message: Mapping[str, Any], why: str) -> None:
        """Lehne ein Kommando ab, ohne es zu prüfen."""
        self._respond(message["id"], "not_executed", why, begun=False)

    def new_tools(self) -> dict[str, object] | None:
        """Liefere die Werkzeugtabelle von LinuxCNC genau einmal nach jeder Änderung."""
        if self._tools is None:
            self._notice_tools()
        if self._tools is None or not self._tools_unsent:
            return None
        self._tools_unsent = False
        return {"type": "tools", **self._tools.as_document()}

    def _notice_tools(self) -> bool:
        """Sieh nach, ob LinuxCNC mit anderen Werkzeugen rechnet, als der Service weiß."""
        tools = readings.tools_in_use(self._driver.stat)
        if tools == self._tools:
            return False
        self._tools, self._tools_unsent = tools, True
        self._revision += 1
        return True

    def document(self) -> dict[str, object]:
        """Liefere den Teil des Status, den LinuxCNC und dieses Modul kennen."""
        program, run, offsets = self._program, self._run, self._offsets
        aborted = self._tool_change.aborted
        return {
            **readings.machine_document(
                self._driver.linuxcnc,
                self._driver.stat,
                offsets,
                tool=self._tool_in_spindle,
                spindle_is_held_back=self._dry_run.is_held,
                spindle_switched_at=self._spindle_switched_at,
            ),
            "z_lock": self._dry_run.document(),
            "offsets": offsets.as_document(),
            "homed": self._homed(),
            "home_switches": {
                axis: self._switches.home_switch_tripped(joint) for joint, axis in enumerate(AXES)
            },
            "revision": self._revision,
            "finished_command": self._finished_command,
            "program": {
                "state": program.state if program is not None else "none",
                "mode": program.mode if program is not None else None,
                "name": program.name if program is not None else None,
                "path": program.path if program is not None else None,
                "line": run.line if run is not None else program.line if program else None,
                "single_block": self._single_block,
                "travelled_mm": (run or program).travelled_mm if program is not None else 0.0,
            },
            "tool_change": self._tool_change.document(),
            "aborted_change": aborted.as_document() if aborted is not None else None,
            "tool_told": self._tool_change.is_told,
            "run_interrupted": self._run_interrupted,
            "setup": self._setup.document(),
            "probing": self._probing.document(),
        }

    @property
    def _stands_on_top(self) -> bool:
        """Melde, ob Z so hoch steht, wie es geht. Dort liegt Maschinennull (ADR-0027)."""
        if not self._driver.now.all_homed:
            return False
        return readings.commanded_position(self._driver.stat)[2] > -_ON_TOP_MM

    @property
    def _offsets(self) -> Offsets:
        """Nenne die Versätze, mit denen die nächste Bewegung rechnet."""
        return self._to_restore or Offsets.of(self._driver.stat)

    def shut_down(self) -> None:
        """Halte an und schalte aus. Danach kommt kein Kommando mehr durch."""
        self._ending = True
        self._begin("shut_down", self._shut_down())

    def abandon(self) -> None:
        """Vergiss nach einem Ausfall alles. Anhalten kann jetzt nur noch die Freigabekette."""
        self._ending = True
        if self._run is not None:
            self._run.interrupt("failed")
        for _ in range(2):
            self._drop_operation("Die Steuerung ist ausgefallen.")
            self._operation, self._interrupted = self._interrupted, None
        self._jogs.forget()
        self._end_run()

    def _homed(self) -> dict[AxisName, bool]:
        # SAFETY: Without power an axis can be moved or sink. A reference counts only while the
        # machine is on (E8).
        now = self._driver.now
        return {
            axis: self._driver.powered and homed
            for axis, homed in zip(AXES, now.homed, strict=True)
        }

    def _state(self) -> MachineState:
        return MachineState(
            activity=self.activity,
            homed=self._homed(),
            program_state=self._program.state if self._program is not None else "none",
            occupied=self._operation is not None,
            starts_a_program=self._operation is not None
            and self._operation.name == "program.start",
        )

    # ---- Kommandos ---------------------------------------------------------------------------

    def _start(
        self, name: str, params: Mapping[str, Any], command_id: object, sent_at: float
    ) -> None:
        """Führe ein geprüftes Kommando sofort aus oder beginne seinen Vorgang."""
        reason: RejectionReason | None = None
        running = self._operation
        if running is not None and name in _ALREADY_COVERED_BY.get(running.name, ()):
            # SAFETY: Pressing stop again and again must not start the ladder anew each time. Its
            # last steps would never come.
            if running.has_stopped and name == "program.stop":
                self._respond(command_id, None)
            else:
                running.waiting.append(command_id)
            return
        if name == "machine.enable" and self._driver.powered and self._chain.released:
            pass  # Schon ein. Ein laufendes Programm bleibt unberührt.
        elif name == "jog.start":
            velocity = _signed(params["direction"], self._jog_speed(params["velocity_mm_min"]))
            reason = self._jogs.start(params["owner"], params["axis"], velocity, sent_at)
        elif name == "jog.renew":
            reason = self._jogs.renew(params["owner"], params["axis"], sent_at)
        elif name == "jog.stop":
            self._jogs.stop(axis=params.get("axis"), owner=params.get("owner"))
        elif name == "override.set":
            self._set_override(params["target"], params["value"] / 100.0)
        elif name == "program.set_single_block":
            self._single_block = params["enabled"]
        elif name == "tool_change.confirm":
            if self._tool_change.confirm(params["request"], params["tool"], command_id):
                return  # Die Antwort folgt, sobald LinuxCNC die Bestätigung genommen hat.
            reason = "wrong_program_state"
        elif name in _PAUSES and running is not None:
            self._hold_the_way(running, name == "program.pause")
        elif name == "setup.leave":
            if self._setup.leaves(params.get("owner")):
                self._leave_setup()
        else:
            if name == "program.start":
                self._start_command = command_id
            steps = self._conduct(self._steps_for(name, params), keeps_running=name in _GOES_ON)
            self._begin(name, steps, command_id, needs_power=name not in _WORKS_WITHOUT_POWER)
            if self._operation is not None and name == "mdi.execute":
                self._operation.line = command_id
            return
        self._respond(command_id, reason)

    def _hold_the_way(self, start: _Operation, hold: bool) -> None:
        """Halte die Fahrt zum Anfang des Programms an, oder lass sie weitergehen.

        SAFETY: Whoever presses „Pause“ wants the machine to stand, whether it is the program that
        moves her or still the way there (B-382). LinuxCNC pauses a typed line as well, but it
        executes the next one in spite of that. So the next one waits in ``_enter``.
        """
        driver, linuxcnc = self._driver, self._driver.linuxcnc
        start.is_on_hold = hold
        if self._run is None:
            return  # Noch gleicht es nur ab. Bevor etwas fährt, wartet es.
        # Wer es gestartet hat, wartet noch auf die Antwort, und die Pause dauert vielleicht lange.
        self._accept_early()
        if hold:
            start.is_held_by_linuxcnc = True
            driver.run_program(linuxcnc.AUTO_PAUSE)
        elif not hold and start.is_held_by_linuxcnc:
            # SAFETY: Never without the pause before. It would go on as at some earlier one.
            start.is_held_by_linuxcnc = False
            driver.run_program(linuxcnc.AUTO_RESUME)

    @property
    def _is_on_hold(self) -> bool:
        """Melde, ob der Bediener die Fahrt zum Anfang des Programms angehalten hat."""
        return self._run is not None and self._operation is not None and self._operation.is_on_hold

    def _while_on_hold(self) -> Steps:
        """Warte, bis der Bediener „Fortsetzen“ sagt."""
        while self._is_on_hold:
            yield

    def _leave_setup(self) -> None:
        """Beende den Einrichtbetrieb. Ein Schritt, der noch fährt, kommt an sein Ende."""
        self._setup.end()
        self._tidy_after = float("-inf")

    def _jog_speed(self, wanted_mm_min: float) -> float:
        """Nenne die Geschwindigkeit eines Jogs in mm/s. Mit dem Taster ist sie begrenzt."""
        return min(wanted_mm_min, self._probing.jog_limit_mm_min) / 60.0

    def _steps_for(self, name: str, params: Mapping[str, Any]) -> Steps:
        if name in PROBING_ACTIONS:
            return self._probe(_kind_of(name), params)
        match name:
            case "machine.enable":
                return self._enable()
            case "machine.disable":
                return self._stop(switch_off=True)
            case "program.stop":
                return self._stop(outcome=params.get("outcome", "aborted"))
            case "axis.leave_limit":
                return self._leave_limit(
                    params["axis"], params["direction"], is_proven=params["is_proven"]
                )
            case "machine.park_and_disable":
                return self._park(params)
            case "spindle.try":
                return self._try_the_spindle(params["direction"], params["rpm"], params["seconds"])
            case "setup.enter":
                return self._setup.begin(params["owner"])
            case "setup.step":
                return self._setup.step(
                    params["axis"], params["direction"], params["distance_mm"], self._accept_early
                )
            case "axis.home":
                return self._home(params["axis"], params.get("on_switch", ()))
            case "jog.increment":
                return self._step(**params)
            case "mdi.execute":
                return self._mdi(params["line"])
            case "wcs.set_active":
                return self._select_wcs(params["wcs"])
            case "wcs.zero_axis":
                return self._zero_axis(params["axis"], params["wcs"], params["position_mm"])
            case "wcs.take_back":
                return self._restore(params["place"], params["values"])
            case "program.load":
                return self._load(params["name"], params["path"])
            case "program.start":
                return self._start_program(params)
            case "program.pause":
                return self._pause_program()
            case "program.resume":
                return self._resume_program()
            case "tool.table.update":
                return self._load_tool_table(
                    tools_from(params["tools"]), length_counts=params["length_counts"]
                )
            case "tool.set_in_spindle":
                return self._name_tool(params["tool"], params["length_mm"])
            case "probe.apply":
                return self._apply_probed(params["wcs"], params["zero"])
        raise ControlFailedError(f"Der Maschinenprozess kennt {name!r} nicht.")

    def _set_override(self, target: str, factor: float) -> None:
        if target == "feed":
            self._driver.adjust("feedrate", factor)
        elif target == "rapid":
            self._driver.adjust("rapidrate", factor)
        else:
            self._driver.adjust("spindleoverride", factor, 0)

    # ---- Anhalten ----------------------------------------------------------------------------

    def _halt(self, *, switch_off: bool = False) -> Steps:
        """Stopp-Leiter ab Stufe 2: abbrechen, ausschalten, Freigabe nehmen lassen."""
        driver = self._driver
        self._jogs.forget()
        self._setup.end()
        if self._operation is not None:
            # Ab hier wartet niemand mehr auf „Fortsetzen“. Der Abbruch hebt auch die Pause auf.
            self._operation.is_on_hold = self._operation.is_held_by_linuxcnc = False
        # SAFETY: Only now the net has done its work. After an error LinuxCNC goes on moving up to
        # the faulty line, and without the net nobody would watch that.
        self._checked_range = None
        stat = driver.stat
        speaks_of_the_spindle = (
            driver.spindle_or_coolant_on or readings.speed_word(stat) != self._resting_speed
        )
        if self._run is not None or driver.now.mode != "manual" or speaks_of_the_spindle:
            if self._run is None and self._aligned:
                self._typed_modes = modes_of(driver.stat)
            self._aligned = False
            # Der Abbruch kann auch den Status verstellen, etwa auf das System des vorigen Laufs.
            self._to_restore = self._offsets
        # SAFETY: A failed step must never prevent the next one.
        with suppress(driver.linuxcnc.error):
            driver.send("abort")
        # SAFETY: Brake first, even for switching off: An axis that loses its power at speed loses
        # steps. But never wait for an axis that does not stop.
        yield from driver.wait_while_braking(self._at_rest, _ABORT_MARGIN_SECONDS)
        # SAFETY: An axis was about to leave her limit switch. LinuxCNC watches it again only at the
        # end of that jog, and if she had not set off yet, there is none. Until then the machine
        # must not stay on (B-211). It may still be going on right now.
        switch_off = switch_off or readings.looks_past_limits(driver.stat)
        if not self._at_rest() and not switch_off:
            self._report_failure("Der Abbruch wirkt nicht, die Maschine wird ausgeschaltet.")
            switch_off = True
        if not switch_off:
            return
        with suppress(driver.linuxcnc.error):
            driver.send("state", driver.linuxcnc.STATE_OFF)
        yield from driver.wait_at_most(lambda: not driver.powered, _OFF_TIMEOUT_SECONDS)
        if driver.powered:
            # SAFETY: The last step. Without a heartbeat the realtime part takes the release away,
            # even if LinuxCNC ignores every command.
            raise ControlFailedError("LinuxCNC hat die Maschine nicht ausgeschaltet.")

    def _at_rest(self) -> bool:
        """Melde, ob alles steht und nichts mehr aussteht.

        Stehende Achsen allein genügen nicht: Nach einer Verweilzeit führe ein Programm weiter.
        """
        return not self._driver.powered or self._driver.quiet_ticks > 0

    def _stop_by_itself(self, why: str, *, switch_off: bool = False) -> None:
        """Halte ohne Kommando an, weil etwas nicht wirkt."""
        self._report_failure(why)
        if self._run is not None:
            self._run.interrupt("failed")
        self._begin("program.stop", self._conduct(self._halt(switch_off=switch_off)))

    def _stop(
        self, *, switch_off: bool = False, outcome: Literal["aborted", "failed"] = "aborted"
    ) -> Steps:
        if self._run is not None:
            self._run.interrupt(outcome)
        yield from self._halt(switch_off=switch_off)

    def _shut_down(self) -> Steps:
        # SAFETY: Runs when the service is gone. Whatever happens, the process ends afterwards.
        with suppress(ControlFailedError):
            yield from self._halt(switch_off=True)
        self._shut_down_complete = True

    # ---- Einschalten und Referenz ------------------------------------------------------------

    def prove_release_chain(self) -> Iterator[None]:
        """Beweise bei ausgeschalteter Maschine, dass die Kette wirkt, soweit es gerade geht."""
        self.withholds_heartbeat = True
        try:
            if self.obstacle_to_release() is None:
                self._is_chain_proven = yield from self._proof.complete()
            else:
                yield from self._proof.holds_back()
        finally:
            self.withholds_heartbeat = False

    def obstacle_to_release(self) -> str | None:
        """Nenne, was an den Antrieben die Freigabe verhindert. Ohne Karte endet die Steuerung."""
        if self._chain.condition("drives") is False:
            faults = [name for name, active in self._chain.inputs.items() if active]
            axes = [name[0].upper() for name in faults if name[1:] == "-fault"]
            names = [f"der Antrieb {axis}" for axis in axes]
            names += ["der Antrieb der Spindel"] if "spindle-fault" in faults else []
            who = " oder ".join(names) if len(names) > 1 else "".join(names)
            verb = "meldet eine Störung. Hat er Strom?"
            return f"{who[:1].upper()}{who[1:]} {verb}" if who else "Ein Antrieb war gestört."
        return None

    def _enable(self, *, past_limits: bool = False) -> Steps:
        """Schalte ein. Das ist der einzige Weg, die Freigabekette neu zu schärfen.

        Mit ``past_limits`` achtet LinuxCNC bis zum Ende des nächsten Jogs nicht auf die
        Endschalter, die schon ausgelöst sind.
        """
        driver, chain, linuxcnc = self._driver, self._chain, self._driver.linuxcnc
        if self._dry_run.is_held:
            # SAFETY: With a spindle command that stands for ever, for one because milltask is dead,
            # it does not let go. Switched on, LinuxCNC would be wrong about Z.
            yield from driver.wait_for(
                lambda: not self._dry_run.is_held,
                _Z_IS_FREE_WITHIN_SECONDS,
                "Z ist noch vom Probelauf gesperrt. Bitte die Steuerung neu starten.",
            )
        driver.send("state", linuxcnc.STATE_ESTOP_RESET)
        yield from driver.wait_for(
            lambda: driver.now.power != "estop", 1.0, _ESTOP_ACTIVE, "estop_active"
        )
        yield from self._require_closed_estop_chain()
        if not past_limits:
            yield from self._require_free_limits()
        # Nach einem Not-Aus bekommen die Antriebe gerade erst wieder Strom.
        yield from driver.wait_at_most(
            lambda: self.obstacle_to_release() is None, _DRIVES_RECOVER_WITHIN_SECONDS
        )
        obstacle = self.obstacle_to_release()
        if obstacle is None and not self._is_chain_proven:
            # SAFETY: At the start of LinuxCNC the drives had no power, so nobody has ever seen this
            # chain switch off. Now it can be shown, and before that nothing moves.
            try:
                yield from self.prove_release_chain()
            except UnprovenChainError as error:
                raise OperationError(str(error)) from error
            obstacle = self.obstacle_to_release()
            if obstacle is None and not self._is_chain_proven:
                obstacle = (
                    "Beim Prüfen der Freigabekette fiel ein Antrieb kurz aus. Bitte noch einmal "
                    "einschalten."
                )
        if obstacle is not None:
            raise OperationError(obstacle)
        # SAFETY: Every switching on starts without a reference (E8). VOLATILE_HOME alone is not
        # enough: If the realtime part switched off by itself, LinuxCNC keeps it.
        yield from self._forget_references(range(len(driver.now.homed)))
        if not chain.released:
            # SAFETY: Only a chain that has tripped is armed again. The HAL watchdog restarts on a
            # rising edge, and while disarmed it does not watch the heartbeat at all.
            chain.arm(False)
            held_since = driver.clock()
            while driver.clock() - held_since < _HOLD_LEVEL_SECONDS:
                yield
            chain.arm(True)
            yield from driver.wait_for(
                lambda: chain.released, 0.5, "Die Freigabekette gibt die Maschine nicht frei."
            )
        yield from self._require_closed_estop_chain()
        if past_limits:
            yield from self._look_past_limits()
        driver.send("state", linuxcnc.STATE_ON)
        yield from driver.wait_at_most(lambda: driver.powered, 1.0)
        if driver.powered:
            return
        in_estop = driver.now.power == "estop"
        # SAFETY: Reported as failed, so it must not switch on later after all.
        driver.send("state", linuxcnc.STATE_OFF)
        if in_estop:
            raise OperationError(_ESTOP_ACTIVE, "estop_active")
        raise OperationError("LinuxCNC hat die Maschine nicht eingeschaltet.")

    def _forget_references(self, joints: Iterable[int]) -> Steps:
        """Lass LinuxCNC die Referenz dieser Gelenke verwerfen."""
        driver = self._driver
        referenced = [joint for joint in joints if driver.now.homed[joint]]
        for joint in referenced:
            # Einzeln, denn nach mancher gescheiterten Referenzfahrt hält LinuxCNC ein Gelenk
            # weiter für unterwegs und verweigert es für alle. Dann ginge die Maschine nie an.
            driver.send("unhome", joint)
        if referenced:
            yield from driver.wait_for(
                lambda: not any(driver.now.homed[joint] for joint in referenced),
                0.5,
                "LinuxCNC verwirft die alte Referenz nicht.",
            )

    def _require_closed_estop_chain(self) -> Steps:
        """Lehne das Einschalten ab, solange die Not-Aus-Kette offen ist.

        SAFETY: LinuxCNC leaves the E-stop even then and notices the open chain only 60 ms later.
        In between it would switch on.
        """
        if self._chain.estop_chain_closed:
            return
        # So nennt der Status gleich nach der Antwort wieder den Not-Aus.
        yield from self._driver.wait_at_most(lambda: self._driver.now.power == "estop", 0.5)
        raise OperationError(_ESTOP_ACTIVE, "estop_active")

    def _require_free_limits(self) -> Steps:
        """Lehne das Einschalten ab, solange ein Endschalter ausgelöst ist.

        SAFETY: LinuxCNC may still look past a switch because an earlier way off it was interrupted
        before the axis set off. Asked again while no switch is tripped, it watches all of them.
        """
        driver = self._driver
        tripped = _names(readings.axes_on_a_limit(driver.stat))
        if tripped:
            raise OperationError(
                f"Endschalter ausgelöst: Achse {tripped}. Bitte zuerst von dort wegfahren."
            )
        if readings.looks_past_limits(driver.stat):
            driver.send("override_limits")
            yield from driver.wait_for(
                lambda: not readings.looks_past_limits(driver.stat),
                1.0,
                "LinuxCNC achtet nicht auf alle Endschalter.",
            )

    def _look_past_limits(self) -> Steps:
        """Lass LinuxCNC beim nächsten Jog über die ausgelösten Endschalter hinwegsehen.

        SAFETY: It takes the command in manual mode only, and it watches the switches again only at
        the end of a joint jog. After a jog or a program it is still moving in axes or on a path.
        Then the axis would not move at all, with the machine on and a tripped switch ignored.
        """
        driver = self._driver
        driver.send("mode", driver.linuxcnc.MODE_MANUAL)
        yield from driver.wait_for(
            lambda: (
                driver.now.mode == "manual" and readings.moves_joints(driver.linuxcnc, driver.stat)
            ),
            1.0,
            "LinuxCNC wechselt nicht in den Gelenkbetrieb.",
        )
        driver.send("override_limits")
        yield from driver.wait_for(
            lambda: readings.looks_past_limits(driver.stat),
            0.5,
            "LinuxCNC gibt den Weg vom Endschalter nicht frei.",
        )

    def _leave_limit(self, axis: AxisName, direction: str, *, is_proven: bool) -> Steps:
        """Fahre eine Achse von ihrem Endschalter weg und lass die Maschine danach eingeschaltet.

        SAFETY: Slowly, a few millimetres and only away from the switch. If more than one switch
        reports, they may hang on one input. Then only the operator knows which axis stands where,
        and it is 1 mm at a time. So it is while nobody has seen yet which way she really goes
        (``is_proven``). LinuxCNC looks past the tripped switches only for this one jog, and if
        anything about it fails, the machine goes off again.
        """
        driver, name, begun = self._driver, axis.upper(), self._driver.clock()
        joint = AXES.index(axis)
        at_min, at_max = readings.limits_of(driver.stat, joint)
        if not (at_min or at_max):
            raise OperationError(f"Achse {name} steht auf keinem Endschalter.", "not_available")
        if at_min != at_max and at_min != (direction == "plus"):
            # SAFETY: LinuxCNC allows it neither way. But an axis that goes the wrong way round can
            # get off only like this, and somebody has to hear how else.
            text = (
                f"In dieser Richtung führe Achse {name} weiter auf ihren Endschalter."
                if is_proven
                else f"In dieser Richtung fährt LinuxCNC Achse {name} auf diesem Endschalter "
                "nicht. Führt nur sie weg, läuft der Antrieb verkehrt herum, oder der Endschalter "
                "sitzt am anderen Ende. Dann seinen Strom abschalten und die Achse von Hand "
                "wegdrehen. Was es ist, zeigt die Inbetriebnahme."
            )
            raise OperationError(text, "limit_violation")
        goes_all_the_way = is_proven and readings.tripped_limits(driver.stat) == 1
        yield from self._enable(past_limits=True)
        if driver.clock() - begun > _STILL_MEANT_SECONDS:
            # SAFETY: The drives were still starting, or the chain had to prove itself. The button
            # is long released, and nobody expects an axis to set off any more.
            raise UnsafeStateError(
                "Das Einschalten hat zu lange gedauert, die Achse ist nicht gefahren. Bitte den "
                "Knopf noch einmal halten."
            )
        begins_at = driver.stat.joint_actual_position[joint]
        velocity = _signed(direction, self._setup.slowly(joint))
        distance = _LEAVES_A_LIMIT_BY_MM if goes_all_the_way else _FEELS_FOR_THE_WAY_BY_MM
        driver.jog(driver.linuxcnc.JOG_INCREMENT, True, joint, velocity, distance)
        self._accept_early()
        yield from driver.until_settled(tolerant=True)
        way = abs(driver.stat.joint_actual_position[joint] - begins_at)
        still_on = readings.axes_on_a_limit(driver.stat)
        if way < distance - _ON_TOP_MM:
            in_estop = _ESTOP_ACTIVE if not self._chain.estop_chain_closed else None
            why = self.obstacle_to_release() or in_estop
            why = why or (f"Endschalter ausgelöst: Achse {_names(still_on)}." if still_on else "")
            raise UnsafeStateError(f"Achse {name} fuhr nur {_mm(way)} mm weit. {why}".rstrip())
        if still_on and axis not in still_on:
            raise UnsafeStateError(
                f"Achse {name} ist frei. Noch ausgelöst ist ein Endschalter von Achse "
                f"{_names(still_on)}. Bitte auch von dort wegfahren."
            )
        if still_on and not goes_all_the_way:
            raise UnsafeStateError(
                f"Achse {name} ist {distance:g} mm gefahren, und es ist noch ein Endschalter "
                "ausgelöst. Bitte an der Maschine nachsehen, welche Achse darauf steht."
            )
        if still_on:
            raise UnsafeStateError(
                f"Der Endschalter der Achse {name} ist nach {distance:g} mm noch ausgelöst. Bitte "
                "nachsehen und noch einmal von ihm wegfahren."
            )
        if readings.looks_past_limits(driver.stat):
            raise UnsafeStateError("LinuxCNC achtet nicht wieder auf alle Endschalter.")
        driver.raise_on_error()

    def _obstacle_to_parking(self, max_tool_mm: float) -> tuple[RejectionReason, str] | None:
        """Nenne, warum die Maschine jetzt nicht parken darf. Dann fährt auch nichts los.

        SAFETY: The height of the place is meant for the empty spindle. A longer tool would touch
        down first, and LinuxCNC knows nothing of it unless somebody has said what is in. A length
        of zero means that nobody has measured it, not that the tool is short (B-406).
        """
        if not self._tool_change.is_told or self._tool_change.aborted is not None:
            text = f"Es steht nicht fest, was in der Spindel steckt. Bitte {SAY_WHAT_IS_IN_IT}."
            return "wrong_tool", text
        stat = self._driver.stat
        number, tool = self._tool_in_spindle, readings.tools_in_use(stat).spindle
        length_mm = 0.0 if tool is None else tool.length_mm
        against = None
        if number and max_tool_mm <= 0.0:
            against = f"In der Spindel steckt T{number}. Zum Parken darf dort keines stecken."
        elif number and length_mm <= 0.0:
            against = (
                f"Wie lang T{number} ist, weiß niemand: In der Werkzeugtabelle steht "
                f"{_exact(length_mm)} mm."
            )
        elif number and length_mm > max_tool_mm + _TOLERANCE_MM:
            against = (
                f"T{number} ist {_exact(length_mm)} mm lang. Zum Parken dürfen es höchstens "
                f"{_exact(max_tool_mm)} mm sein."
            )
        if against is not None:
            return "wrong_tool", f"{against} Bitte zuerst herausnehmen und {SAY_WHAT_IS_IN_IT}."
        for what, factor in (("Eilgang", stat.rapidrate), ("Vorschub", stat.feedrate)):
            if factor <= 0.0:
                # SAFETY: Z would stand still and go down as soon as somebody turns it up.
                text = f"Der Regler für den {what} steht auf 0 %. Bitte zuerst aufdrehen."
                return "not_available", text
        return _not_available(self._probing.obstacle_to_moving())

    def _park(self, params: Mapping[str, Any]) -> Steps:
        """Fahre dorthin, wo Z ohne Strom nichts trifft, und schalte erst dann aus (ADR-0043).

        SAFETY: One after the other, and to the side only at the very top. Whatever fails on the
        way leaves the machine on: Switched off half way down, Z would sink onto just anything.
        """
        try:
            yield from self._go_to_the_parking_place(params)
        except OperationError as error:
            state = "noch ein" if self._driver.powered else "aus"
            text = f"{error} Nicht geparkt, die Maschine ist {state}."
            raise OperationError(text, error.reason) from error
        if self._operation is not None:
            self._operation.needs_power = False  # Ab hier soll sie ja ausgehen.
        yield from self._halt(switch_off=True)
        self._event("parked", "info", "Geparkt, die Maschine ist aus.")

    def _go_to_the_parking_place(self, params: Mapping[str, Any]) -> Steps:
        driver = self._driver
        if not self._aligned:
            yield from self._align_interpreter()
        # Wie beim Antasten: Danach gilt wieder, was der Bediener eingestellt hat.
        self._typed_modes = modes_of(driver.stat)
        self._to_restore, self._aligned = self._offsets, False
        yield from self._enter(f"M5 S{self._resting_speed:.15g}")
        yield from self._enter("M9")
        # SAFETY: Otherwise inches or G91 of the operator would count.
        yield from self._enter(PROGRAM_START_CODES)
        self._accept_early()
        yield from self._go(UP, {2: 0.0})
        if params["x_mm"] is not None:
            x, y = params["x_mm"], params["y_mm"]
            yield from self._go(f"G53 G0 X{code_number(x)} Y{code_number(y)}", {0: x, 1: y})
        while not self._spindle_has_come_to_rest(params["spindle_coasts_s"]):
            yield
        z, feed = params["z_mm"], params["down_mm_min"]
        yield from self._go(f"G53 G1 Z{code_number(z)} F{code_number(feed)}", {2: z})

    def _go(self, line: str, places: Mapping[int, float]) -> Steps:
        """Fahre diese Zeile und sieh nach, ob die Achsen wirklich angekommen sind."""
        yield from self._enter(line)
        yield from self._driver.until_settled()
        position = readings.commanded_position(self._driver.stat)
        for index, place in places.items():
            if abs(position[index] - place) > _TOLERANCE_MM:
                raise OperationError(f"{AXES[index].upper()} ist nicht angekommen.")

    def _spindle_has_come_to_rest(self, coasts_s: float) -> bool:
        """Melde, ob sie seit dem Ausschalten so lange Zeit zum Auslaufen hatte, wie sie braucht."""
        if self._spindle_should_turn:
            return False
        since = self._spindle_switched_at
        return since is None or self._driver.clock() - since >= coasts_s

    def _try_the_spindle(self, direction: str, rpm: float, seconds: float) -> Steps:
        """Lass die Spindel kurz laufen und schalte sie wieder aus.

        SAFETY: It goes off by itself. Nobody has to think of it while he looks which way round.
        """
        yield from self._issue(f"{'M3' if direction == 'cw' else 'M4'} S{code_number(rpm)}")
        self._accept_early()
        until = self._driver.clock() + seconds
        while self._driver.clock() < until:
            self._driver.raise_on_error()
            yield
        yield from self._enter(f"M5 S{self._resting_speed:.15g}")
        yield from self._driver.until_settled()

    def _home(self, target: str, on_switch: Collection[AxisName]) -> Steps:
        """Lass Achsen ihren Referenzschalter suchen. Eine ohne Schalter gilt dort, wo sie steht."""
        driver = self._driver
        joints = range(len(AXES)) if target == "all" else (AXES.index(cast(AxisName, target)),)
        searching = [joint for joint in joints if AXES[joint] in self._homing_rooms]
        self._setup.end()
        yield from into_joint_mode(driver)
        # SAFETY: An old reference must never pass for the new one. As soon as all axes have one,
        # LinuxCNC goes back to moving in axes and refuses the rest: With the old ones still in
        # force only X got her new place, and the others looked referenced as well (B-210).
        yield from self._forget_references(joints)
        if searching:
            # Bei allen Achsen gilt die Reihenfolge aus dem Profil (HOME_SEQUENCE).
            driver.send("home", -1 if target == "all" else searching[0])
            yield from self._watch_homing(searching, on_switch)
        for joint in joints:
            if joint in searching:
                continue
            # SAFETY: LinuxCNC takes her for referenced at once, wherever she stands. So nothing
            # does that but this line, after all the others. With a number in HOME_SEQUENCE her turn
            # would come even after a stop, for LinuxCNC goes on to the next number (B-191).
            driver.send("home", joint)
            yield from driver.wait_for(
                partial(self._is_homed, [joint]), 1.0, f"Achse {AXES[joint].upper()} blieb offen."
            )

    def _is_homed(self, joints: Collection[int]) -> bool:
        now = self._driver.now
        return not now.homing and all(now.homed[joint] for joint in joints)

    def _watch_homing(self, joints: Collection[int], on_switch: Collection[AxisName]) -> Steps:
        """Beaufsichtige die Fahrt, bis diese Gelenke ihren Schalter gefunden haben."""
        driver, is_done = self._driver, partial(self._is_homed, joints)
        yield from driver.wait_for(
            lambda: driver.now.homing or is_done(), 1.0, "Die Referenzfahrt beginnt nicht."
        )
        self._accept_early()
        paused_since: float | None = None
        watch = HomingWatch(on_switch, self._homing_rooms)
        while True:
            driver.raise_on_error()
            for joint, axis in enumerate(AXES):
                if axis in self._homing_rooms:
                    watch.check(axis, self._switches.homing(joint), driver.clock())
            # SAFETY: Only after a last look. The end may come between two ticks.
            if is_done():
                return
            if driver.now.homing:
                paused_since = None
            elif paused_since is None:
                paused_since = driver.clock()
            elif driver.clock() - paused_since > _HOMING_PAUSE_SECONDS:
                raise OperationError("Die Referenzfahrt wurde nicht vollständig beendet.")
            yield

    # ---- Bewegungen --------------------------------------------------------------------------

    def _step(
        self, axis: AxisName, direction: str, distance_mm: float, velocity_mm_min: float
    ) -> Steps:
        driver, index = self._driver, AXES.index(axis)
        target = driver.stat.position[index] + _signed(direction, distance_mm)
        # SAFETY: LinuxCNC takes the direction from the sign of the velocity alone. A negative
        # distance on top would turn the step around (B-66).
        velocity = _signed(direction, self._jog_speed(velocity_mm_min))
        driver.jog(driver.linuxcnc.JOG_INCREMENT, False, index, velocity, distance_mm)
        self._accept_early()
        yield from driver.until_settled()
        if abs(driver.stat.position[index] - target) > _TOLERANCE_MM:
            raise OperationError(f"Der Schritt der Achse {axis.upper()} wurde nicht ausgeführt.")

    def _mdi(self, line: str) -> Steps:
        changes = self._tool_change.count
        block = ProgramText(line.encode("utf-8")).block(1)
        names_speed = block is not None and block.has("s")
        yield from self._issue(line)
        self._accept_early()
        yield from self._driver.until_settled()
        has_changed = self._tool_change.count != changes
        if _NAMES_THE_TOOL.match(_code_of(line)):
            # Auch wenn es dasselbe ist wie vorher: Jetzt hat jemand nachgesehen.
            self._tool_change.settle()
            # SAFETY: Whoever puts in T2 by hand names it with M61, and „M3“ turned it as fast as T1
            # (B-289). While the spindle turns nobody puts in anything, only the number was wrong.
            has_changed = not readings.spindle_is_switched_on(self._driver.stat)
        # Ein Relais kennt nur eine Drehzahl. Sie gilt auch für das neue Werkzeug.
        yield from self._leave_no_foreign_speed(
            is_new_tool=has_changed and not names_speed and self._resting_speed == 0.0
        )

    def _leave_no_foreign_speed(self, *, is_new_tool: bool) -> Steps:
        """Lass nach einer getippten Zeile keine Drehzahl stehen, die für ein anderes Werkzeug
        gemeint war, und keine Spindel, die ohne Drehzahl eingeschaltet ist, etwa von einem
        Unterprogramm oder mit ``M3 S[#1]``.

        SAFETY: Otherwise the next „M3“ turns the big cutter as fast as the small one before it. In
        a program somebody is asked about that, here nobody (B-244). And with M3 and no speed the
        next feed would wait for ever, and an S alone would set the spindle going (B-250, B-268).
        """
        stat = self._driver.stat
        has_speed, is_on = readings.speed_word(stat) != 0.0, readings.spindle_is_switched_on(stat)
        if not (is_new_tool if has_speed else is_on):
            return
        yield from self._enter("M5 S0")
        yield from self._driver.until_settled()
        if is_on:
            self._report_failure(_IS_OFF_AGAIN)

    def _select_wcs(self, wcs: str) -> Steps:
        yield from self._issue(wcs.upper())
        yield from self._driver.until_settled()
        if self._driver.stat.g5x_index != COORDINATE_SYSTEMS.index(wcs) + 1:
            raise OperationError(f"LinuxCNC hat {wcs.upper()} nicht übernommen.")

    def _zero_axis(self, axis: AxisName, wcs: str, position_mm: float) -> Steps:
        """Lege den Nullpunkt so, dass diese Achse hier ``position_mm`` hat.

        SAFETY: In the system that somebody has named, not in the one that happens to be in force.
        After every program that is G54 (B-176).
        """
        stat, index = self._driver.stat, AXES.index(axis)
        spindle, aborted = readings.tools_in_use(stat).spindle, self._tool_change.aborted
        wrong = wrong_axes(self._offsets.tool, spindle, aborted)
        if index not in wrong and self._offsets.wcs != wcs:
            yield from self._select_wcs(wcs)
        offsets = self._offsets
        if wrong & {index, *offsets.axes_together(index)}:
            raise OperationError(_wrong_offset(axis, offsets.tool, spindle, aborted))
        if offsets.g92[index] != 0:
            # SAFETY: G10 L20 calculates with a shift by G52 or G92. No program starts with one
            # (ADR-0037), and once it is gone, the zero point would be off by just as much (B-129).
            yield from self._issue(f"G52 {axis.upper()}0")
            yield from self._driver.until_settled()
        line = f"G10 L20 P{stat.g5x_index} {axis.upper()}{code_number(position_mm)}"
        yield from self._issue_in_millimetres(line)
        yield from self._driver.until_settled()
        # Der Bediener startet gleich mit diesem Nullpunkt. Ein alter wäre gefährlich (B-27).
        place = Offsets.of(stat).work_position(readings.commanded_position(stat))
        if abs(place[index] - position_mm) > _TOLERANCE_MM or offsets.wcs != wcs:
            raise OperationError(f"Der Nullpunkt der Achse {axis.upper()} wurde nicht gesetzt.")

    def _apply_probed(self, wcs: str, zero: Mapping[AxisName, float]) -> Steps:
        """Lege den Nullpunkt dieser Achsen an eine gemessene Stelle, in Maschinenkoordinaten.

        SAFETY: Not „here is zero“. Since the contact the axes have moved on.
        """
        if self._offsets.wcs != wcs:
            yield from self._select_wcs(wcs)
        if self._offsets.rotation_deg:
            raise OperationError(
                f"{wcs.upper()} ist gedreht. Angetastete Stellen gelten nur ungedreht.",
                "not_available",
            )
        stat, places = self._driver.stat, {AXES.index(axis): mm for axis, mm in zero.items()}
        shifted = [axis for axis in zero if self._offsets.g92[AXES.index(axis)] != 0]
        if shifted:
            # SAFETY: As in zeroing with the button: No program starts with such a shift, and once
            # it is gone, the zero point would be off by just as much (B-129).
            yield from self._issue("G52 " + " ".join(f"{axis.upper()}0" for axis in shifted))
            yield from self._driver.until_settled()
        words = " ".join(f"{axis.upper()}{code_number(mm)}" for axis, mm in zero.items())
        yield from self._issue_in_millimetres(f"G10 L2 P{stat.g5x_index} {words}")
        yield from self._driver.until_settled()
        offsets = Offsets.of(stat)
        is_there = all(
            abs(offsets.zero_point[at] - mm) <= _TOLERANCE_MM for at, mm in places.items()
        )
        if offsets.wcs != wcs or not is_there:
            raise OperationError(f"Der Nullpunkt in {wcs.upper()} wurde nicht gesetzt.")

    def _restore(self, place: str, values: Mapping[str, float]) -> Steps:
        """Lass an dieser Stelle genau diese Werte gelten, in Maschinenkoordinaten."""
        words = {name: code_number(value) for name, value in values.items()}
        if place in COORDINATE_SYSTEMS:
            system = COORDINATE_SYSTEMS.index(place) + 1
            yield from self._issue_in_millimetres(
                f"G10 L2 P{system} X{words['x']} Y{words['y']} Z{words['z']} "
                f"R{words['rotation_deg']}"
            )
        else:
            # G28.1 nähme die Stelle, an der die Maschine gerade steht. LinuxCNC führt sie in mm,
            # gleich in welcher Einheit das Programm rechnet.
            first = fixed_place_number(int(place.removeprefix("g")), 0)
            yield from self._issue(
                " ".join(f"#{first + index}={words[axis]}" for index, axis in enumerate(AXES))
            )
        yield from self._driver.until_settled()

    def _issue_in_millimetres(self, line: str) -> Steps:
        """Gib eine Zeile mit Maßen in mm ein, auch wenn gerade Zoll gelten.

        SAFETY: After a typed G20 the „X-3“ of the operator would be 76 mm, and after a G7 1.5 mm.
        And his own next line still counts as he has typed it.
        """
        if not self._aligned:
            yield from self._align_interpreter()
        others = {"G7", "G20"} & {*modes_of(self._driver.stat).split()}
        if "G7" in others:
            # SAFETY: LinuxCNC halves every X while it reads the line. In one with „G8“ it would
            # still do so.
            yield from self._enter("G8")
        yield from self._enter(f"G21 {line}")
        if others:
            yield from self._enter(" ".join(sorted(others)))

    def _issue(self, line: str) -> Steps:
        """Gib eine G-Code-Zeile ein. Lehnt LinuxCNC sie ab, scheitert der Vorgang damit."""
        if not self._aligned:
            yield from self._align_interpreter()
        yield from self._enter(line)

    def _enter(self, line: str) -> Steps:
        yield from self._driver.switch_mode("mdi")
        # SAFETY: Last of all. In a pause LinuxCNC would execute it nevertheless, and the axes move.
        yield from self._while_on_hold()
        self._driver.send("mdi", line)
        yield
        self._driver.raise_on_error()

    def _align_interpreter(self) -> Steps:
        """Lass den Interpreter von LinuxCNC mit den Versätzen rechnen, die der Status nennt.

        SAFETY: He reads far ahead of the motion. After an abort LinuxCNC sets him back to the mark
        of some earlier move, even one of another program, after an E-stop not at all. From then on
        he calculates with another zero point or tool length than the status shows and the start
        check uses, or in G91, inches or inverse time. The next program, or the next typed line,
        went somewhere else (B-81).
        """
        driver = self._driver
        # SAFETY: Remembered until it has worked. While these lines run the status shows for some
        # 50 ms what LinuxCNC had read ahead. A stop just then took that for the zero point of the
        # operator.
        wanted = self._to_restore = self._offsets
        modes = self._typed_modes or PROGRAM_START_CODES
        tool = self._dry_run.tool
        if not self._aligned:
            # SAFETY: The spindle stands since the abort, but he still believes in the M3 he has
            # read ahead. The next S would have started it (B-207). The speed is just as strange:
            # from the program before, or from a line behind the next tool change. With S0 nobody
            # starts it without naming one (B-225). Not before every program: One that has been
            # switched on by hand goes on turning.
            yield from self._enter(f"M5 S{self._resting_speed:.15g}")
            # SAFETY: What M70 has kept outlives its program, the turning spindle included. Then
            # „M72“ in MDI switched it on (B-236).
            yield from self._enter("M71")
        if tool is not None:
            if tool and _tool_with(tool, readings.tools_in_use(driver.stat).tools) is None:
                # SAFETY: LinuxCNC refuses to name a tool that is not in the table, and then nothing
                # would work any more (B-394). With an empty spindle in its mind it asks for every
                # one, and somebody has to say what is in.
                tool, self._tool_change.is_told = 0, False
            # SAFETY: In the dry run nobody has changed it, but he believes so. He would never ask
            # for the one the next program begins with, and go with its length and another cutter.
            yield from self._enter(f"M61 Q{tool}")
        for line in wanted.lines_to_restore(modes):
            yield from self._enter(line)
        yield from driver.until_settled()
        is_right = tool is None or readings.tool_in_spindle(driver.stat) == tool
        if not is_right or not wanted.restored(driver.stat, modes):
            raise OperationError(
                "LinuxCNC übernimmt Nullpunkt, Werkzeuglänge oder modale G-Codes nicht wie "
                "angezeigt. Bitte die Steuerung neu starten."
            )
        self._aligned, self._to_restore, self._typed_modes = True, None, None
        self._dry_run.tool = None
        self._revision += 1

    # ---- Antasten ----------------------------------------------------------------------------

    def _obstacle_to_probing(self, kind: Kind) -> tuple[RejectionReason, str] | None:
        """Nenne, warum dieser Ablauf jetzt nicht beginnen darf."""
        if not self._tool_change.is_told or self._tool_change.aborted is not None:
            # SAFETY: Every contact is calculated with the length and the ball of this tool.
            text = f"Es steht nicht fest, was in der Spindel steckt. Bitte {SAY_WHAT_IS_IN_IT}."
            return "wrong_tool", text
        return self._probing.obstacle_to(kind)

    def _probe(self, kind: Kind, params: Mapping[str, Any]) -> Steps:
        """Führe einen Antastablauf aus. Danach gilt wieder, was der Bediener eingestellt hat."""
        if not self._aligned:
            yield from self._align_interpreter()
        # SAFETY: From here on LinuxCNC has other modes, and the feed override does nothing. However
        # this ends, _settle brings both back, as after every abort.
        self._typed_modes = modes_of(self._driver.stat)
        self._to_restore, self._aligned = self._offsets, False
        yield from self._enter(PROGRAM_START_CODES)
        yield from self._probing.run(kind, params, self._accept_early)

    # ---- Programm und Werkzeugtabelle --------------------------------------------------------

    def _load(self, name: str, path: str) -> Steps:
        if not may_be_opened(path, self._programs):
            raise OperationError("Nur eine Laufkopie lässt sich laden.", "invalid_params")
        self._driver.send("program_open", path)
        yield
        self._driver.raise_on_error()
        yield from self._driver.wait_for(
            lambda: self._driver.stat.file == path,
            1.0,
            "LinuxCNC hat das Programm nicht geöffnet.",
        )
        self._program = _Program(name, path)

    def _start_program(self, params: Mapping[str, Any]) -> Steps:
        driver, program, mode = self._driver, self._program, cast(RunMode, params["mode"])
        if program is None:
            raise OperationError("Es ist kein Programm geladen.", "program_not_loaded")
        if not may_be_started(program.path, self._programs):
            # SAFETY: The start dialog has said so long ago. This is for the case that somebody has
            # taken over the service and asks here directly (ADR-0033).
            raise OperationError("Das Programm enthält gesperrte Befehle.", "start_blocked")
        if driver.stat.file != program.path:
            # SAFETY: Only this process loads programs. Should another interface of LinuxCNC have
            # done it, nobody has checked what would run now.
            raise OperationError("LinuxCNC hat eine andere Datei geöffnet. Bitte neu laden.")
        driver.send("set_block_delete", SKIPS_OPTIONAL_BLOCKS)
        yield
        if self._notice_tools():
            raise OperationError(
                "Die Werkzeuglängen in LinuxCNC haben sich geändert. Bitte neu prüfen.",
                "check_outdated",
            )
        checked = Offsets.of(driver.stat)
        # SAFETY: Always, not only after an abort. What was checked is what LinuxCNC has to use, for
        # whatever reason it may have come to think otherwise. Every program begins with the same
        # modes as its preview (B-67).
        self._typed_modes = None
        yield from self._align_interpreter()
        if not checked.same_as(Offsets.of(driver.stat)):
            raise OperationError(
                "Nullpunkt oder Werkzeuglänge haben sich geändert. Bitte neu prüfen.",
                "check_outdated",
            )
        before = (program.state, program.mode, program.line)
        self._run = run = ProgramRun(params["height_confirmed"], mode)
        # SAFETY: On the way there the range of the last program still counted. It ends with it.
        self._checked_range = None
        program.state, program.mode, program.line = "active", mode, None
        # Erst jetzt: Wer die Antwort bekommt, rechnet damit, dass ein Programm läuft (B-401).
        if mode != "normal" or self._is_on_hold:
            self._accept_early()
        if mode != "normal":
            yield from self._go_to_the_beginning(params["begin_at"])
        if mode == "z_locked":
            yield from self._dry_run.begin()
        # SAFETY: Before the mode changes. With „resume“ LinuxCNC takes up again what it did at the
        # pause, and that was reading, namely the typed line. It keeps this in mind beyond a change
        # of its mode, and in auto it would read the program. The spindle would turn before anybody
        # has started it (B-397).
        yield from self._while_on_hold()
        yield from driver.switch_mode("auto")
        yield from self._while_on_hold()
        run.begins()
        self._checked_range = params["checked_range"]
        # SAFETY: From here LinuxCNC reads the program, and it may end in inches. Even if it never
        # moves, its G20 is none that the operator has typed.
        self._aligned = False
        # Im Einzelsatz hält LinuxCNC vor der ersten Zeile an.
        linuxcnc = driver.linuxcnc
        driver.run_program(
            *((linuxcnc.AUTO_STEP,) if self._single_block else (linuxcnc.AUTO_RUN, 0))
        )
        yield
        if driver.errors and driver.now.quiet:
            # Es ist nie gelaufen, also gilt auch nichts davon. Steht der Fehler weiter hinten,
            # fährt es dagegen bis dorthin.
            self._run, self._to_restore = None, checked
            program.state, program.mode, program.line = before
            driver.raise_on_error()
        if params["tool_confirmed"]:
            self._tool_change.settle()

    def _go_to_the_beginning(self, begin_at: Mapping[AxisName, float] | None) -> Steps:
        """Fahre Z ganz nach oben und dann X und Y dorthin, wo das Programm beginnt.

        SAFETY: One after the other, and Z first. Nobody knows what stands beside the tool.
        """
        driver = self._driver
        yield from self._enter(UP)
        yield from driver.until_settled()
        if not self._stands_on_top:
            raise OperationError("Z ist nicht ganz oben angekommen.")
        if begin_at is None:
            return
        places = {AXES.index(axis): begin_at[axis] for axis in ("x", "y")}
        yield from self._enter(
            "G53 G0 " + " ".join(f"{'XYZ'[at]}{code_number(mm)}" for at, mm in places.items())
        )
        yield from driver.until_settled()
        position = readings.commanded_position(driver.stat)
        if any(abs(position[at] - mm) > _TOLERANCE_MM for at, mm in places.items()):
            raise OperationError("X und Y sind nicht über dem ersten Schnitt angekommen.")

    def _pause_program(self) -> Steps:
        self._driver.run_program(self._driver.linuxcnc.AUTO_PAUSE)
        yield

    def _resume_program(self) -> Steps:
        driver, linuxcnc = self._driver, self._driver.linuxcnc
        if self._single_block:
            driver.run_program(linuxcnc.AUTO_STEP)
        else:
            # SAFETY: LinuxCNC goes on as it was at the last pause. After single steps that is
            # long ago, and it would read on behind the end of the program. So pause here first.
            yield from self._pause_program()
            driver.run_program(linuxcnc.AUTO_RESUME)
        yield

    def _end_program(self) -> Steps:
        """Schließe einen Programmlauf ab. Danach drehen Spindel und Kühlmittelpumpe nicht mehr."""
        failed = self._run is not None and self._run.outcome == "failed"
        if self._run is not None and self._driver.powered:
            # Was jetzt noch kommt, etwa ein Not-Aus beim Aufräumen, macht das Teil nicht kaputt.
            self._run.complete()
        # SAFETY: LinuxCNC only stops reading at a fault. The spindle would go on turning while the
        # status says „ready“, just as after a program without M2.
        if self._driver.powered and (failed or self._driver.spindle_or_coolant_on):
            yield from self._halt()
        yield from self._settle()

    def _load_tool_table(self, tools: Sequence[ToolData], *, length_counts: bool) -> Steps:
        driver = self._driver
        number = self._tool_in_spindle
        before = _tool_with(number, readings.tools_in_use(driver.stat).tools)
        driver.send("load_tool_table")
        yield from driver.wait_at_most(lambda: driver.settled, 2.0)
        # SAFETY: Proven by what LinuxCNC calculates with. The answer decides which table the
        # operator sees, and a wrong length plunges the tool.
        if not readings.tools_in_use(driver.stat).holds(tools):
            driver.raise_on_error()
            raise OperationError("LinuxCNC hat die Werkzeugtabelle nicht übernommen.")
        now = _tool_with(number, tools)
        if length_counts and before is not None and now is not None:
            yield from self._let_the_new_length_count(before, now)

    def _let_the_new_length_count(self, before: ToolData, now: ToolData) -> Steps:
        """Rechne mit der neuen Länge des Werkzeugs, das steckt, falls bisher seine alte galt.

        SAFETY: LinuxCNC goes on with the old one until somebody names the tool again. A tool had
        just been measured, the screen said Z 15, and its tip stood 18 mm deep in the part.
        """
        offsets = self._offsets
        followed, wanted = (
            replace(offsets, tool=(tool.x_mm, tool.y_mm, tool.length_mm)) for tool in (before, now)
        )
        if not followed.same_as(offsets) or wanted.same_as(offsets):
            return
        if not self._driver.powered or not self._driver.now.all_homed:
            # Zeilen nimmt LinuxCNC erst nach der Referenzfahrt wieder an.
            self._to_restore, self._aligned = wanted, False
            return
        yield from self._issue(f"G43 H{now.number}")
        yield from self._driver.until_settled()
        if not wanted.same_as(Offsets.of(self._driver.stat)):
            raise OperationError(
                f"LinuxCNC rechnet noch mit der alten Länge von T{now.number}. Bitte "
                f"{SAY_WHAT_IS_IN_IT}."
            )

    def _name_tool(self, tool: int, length_mm: float) -> Steps:
        """Sag LinuxCNC, welches Werkzeug steckt und wie lang es ist.

        SAFETY: Both in one line. After „M61 Q3“ alone the length of the tool before stays in force,
        and the next move went 20 mm too deep.
        """
        is_new = self._tool_in_spindle != tool
        yield from self._issue(f"M61 Q{tool} " + (f"G43 H{tool}" if tool else "G49"))
        yield from self._driver.until_settled()
        stat = self._driver.stat
        offset = Offsets.of(stat).tool
        if readings.tool_in_spindle(stat) != tool or abs(offset[2] - length_mm) > _TOLERANCE_MM:
            raise OperationError(
                f"LinuxCNC hat {f'T{tool}' if tool else 'die leere Spindel'} nicht übernommen."
            )
        self._tool_change.settle()
        # SAFETY: Whoever puts in T2 by hand, and „M3“ turned it as fast as T1 (B-289).
        turns = readings.spindle_is_switched_on(stat)
        yield from self._leave_no_foreign_speed(
            is_new_tool=is_new and not turns and self._resting_speed == 0.0
        )

    # ---- Ein Vorgang von Anfang bis Ende -----------------------------------------------------

    def _begin(
        self, name: str, steps: Steps, command_id: object = None, *, needs_power: bool = False
    ) -> None:
        """Beginne einen Vorgang. Ersetzt wird ein offener nur, um anzuhalten oder auszuschalten."""
        waiting = [command_id] if command_id is not None else []
        if self._operation is not None and self._operation.name == "program.stop":
            # Wer anhalten wollte, bekommt es auch, wenn jemand dabei ausschaltet. „Nicht
            # ausgeführt" wäre falsch und schickte ihn zum Not-Aus.
            waiting = [*self._operation.waiting, *waiting]
            self._operation.waiting = []
        if self._operation is not None and self._operation.cannot_be_undone:
            # SAFETY: Calling it refused would be a lie. The new lengths come into force anyway.
            self._interrupted, self._operation = self._operation, None
        self._drop_operation("Stopp oder Ausschalten hat den Vorgang beendet.")
        # Was LinuxCNC vorher gemeldet hat, ist keine Antwort auf diesen Vorgang.
        self._forward_errors()
        self._operation = _Operation(name, steps, waiting, needs_power)

    def _drop_operation(self, why: str) -> None:
        operation, self._operation = self._operation, None
        if operation is not None:
            operation.steps.close()
            if operation.name in _SETS_THE_ZERO_POINT:
                why += " Ob der neue Nullpunkt schon gilt, steht in der Anzeige."
            for command_id in operation.waiting:
                self._respond(command_id, "not_executed", why)

    def _conduct(self, steps: Steps, *, keeps_running: bool = False) -> Steps:
        """Führe ``steps`` aus und hinterlasse die Maschine bereit oder im Programmlauf."""
        fault: OperationError | None = None
        # Endet ein Programm mit einer Störung, sagt das schon seine eigene Meldung.
        was_turning = self._run is None and readings.spindle_shall_turn(self._driver.stat)
        try:
            yield from steps
        except OperationError as error:
            fault = error
            if error.original is not None:
                # Was LinuxCNC dazu noch nachschiebt, kommt schon beim Anhalten.
                self._told.append(error.original)
        except self._driver.linuxcnc.error as error:
            fault = _not_accepted(error)
        try:
            if fault is not None:
                # SAFETY: Whatever failed, nothing may go on moving. This covers every operation.
                if self._run is not None:
                    self._run.interrupt("failed")
                yield from self._halt(switch_off=isinstance(fault, UnsafeStateError))
            if fault is not None or not keeps_running:
                yield from self._settle()
        except OperationError:
            # Der Grund bleibt der erste Fehler. Nach manchem der Referenzfahrt nimmt LinuxCNC
            # keinen Abbruch mehr an, und die Maschine geht beim Anhalten aus. Klemmt etwas anderes,
            # meldet es der nächste Versuch aufzuräumen.
            if fault is None:
                raise
        if fault is None:
            return
        if was_turning and self._driver.powered:
            # SAFETY: Halting stops the spindle, and LinuxCNC does so itself after a wrong line.
            # „Rejected“ sounds as if nothing had happened, and after a typing error the next G1
            # went with a cutter at rest (B-270). First, for the line on the screen is short.
            raise OperationError(
                f"Die Spindel ist dabei ausgegangen. {fault}", fault.reason
            ) from fault
        raise fault

    def _settle(self) -> Steps:
        """Warte auf Ruhe, kehre zum Handbetrieb zurück und schließe den Programmlauf ab."""
        driver = self._driver
        offset = self._dry_run.take_offset()
        if offset is not None:
            # SAFETY: Also without power. Then it waits until after homing, and until then the
            # status names what is really in.
            self._to_restore = replace(self._offsets, tool=offset)
            self._aligned = False
        # Meldungen von LinuxCNC ändern hier nichts mehr. Der Bediener bekommt sie danach.
        try:
            if driver.powered:
                yield from driver.until_settled(tolerant=True)
                yield from self._align_if_possible()
                if self._dry_run.is_open and self._operation is not None:
                    # SAFETY: Everything stands, and only the axis LinuxCNC imagines is still on
                    # her way. That takes seconds. Whoever has pressed „Stopp“ must not be sent to
                    # the E-stop because of her (B-381), and she is no line of the program (B-383).
                    self._end_run()
                    self._accept_early()
                    self._operation.has_stopped = True
                yield from self._let_go_of_z()
                yield from driver.switch_mode("manual")
                if driver.now.all_homed and not driver.now.teleop:
                    driver.send("teleop_enable", 1)
                    yield from driver.wait_for(
                        lambda: driver.now.teleop,
                        1.0,
                        "LinuxCNC wechselt nicht in den Achsbetrieb.",
                    )
                yield from driver.until_settled(tolerant=True)
        finally:
            self._end_run()

    def _let_go_of_z(self) -> Steps:
        """Beende den Probelauf. Danach stimmt wieder, was LinuxCNC über Z glaubt.

        SAFETY: If that does not work, nobody knows what LinuxCNC thinks. Without power it takes
        over the real place, so the machine is switched off.
        """
        if not self._dry_run.is_open:
            return
        try:
            yield from self._dry_run.end()
            return
        except OperationError as error:
            why = str(error)
        except self._driver.linuxcnc.error as error:
            why = str(_not_accepted(error))
        if self._driver.powered:
            yield from self._halt(switch_off=True)
            raise OperationError(
                f"Z ließ sich nach dem Probelauf nicht freigeben. Die Maschine ist aus. {why}"
            )

    def _align_if_possible(self) -> Steps:
        """Gleiche den Interpreter ab, sobald LinuxCNC MDI-Zeilen annimmt."""
        if self._aligned or not self._driver.now.all_homed:
            return
        # Was LinuxCNC vorher gemeldet hat, ist keine Antwort auf diese Zeilen.
        self._forward_errors()
        try:
            yield from self._align_interpreter()
            return
        except OperationError as error:
            failure = error
        except self._driver.linuxcnc.error as error:
            failure = _not_accepted(error)
        # Kein Grund, das Anhalten selbst als gescheitert zu melden. Vor der nächsten Zeile und vor
        # dem nächsten Programm muss es aber gelingen.
        self._alignment_failed = True
        if self._driver.powered:
            # Ausgeschaltet kann es nicht gelingen. Das weiß der Bediener, er hat es getan.
            self._report_failure(str(failure))

    def _begin_what_follows(self) -> None:
        """Beginne, was ohne Kommando geschehen muss: Programmende, Rückkehr auf Manuell."""
        driver = self._driver
        if self._run is not None:
            if driver.settled or not driver.powered:
                self._begin("program_end", self._end_program())
            return
        if not driver.settled or not driver.powered or self._setup.is_on:
            return
        if interpreter_uses_another_system(driver.stat):
            self._aligned = False
        untidy = (
            not driver.now.ready_for_the_operator
            or self._dry_run.is_open
            or (driver.now.all_homed and not self._aligned and not self._alignment_failed)
        )
        if untidy and driver.clock() >= self._tidy_after:
            self._tidy_after = driver.clock() + _TIDY_AGAIN_SECONDS
            self._begin("tidy_up", self._settle())

    def _close(self, operation: _Operation, error: OperationError | None) -> None:
        self._operation, self._interrupted = self._interrupted, None
        if error is None and operation.line is not None:
            self._finished_command = operation.line
        if self._driver.settled:
            # Solange LinuxCNC noch liest, steht dort für Augenblicke gar nichts.
            self._notice_tools()
        reason, text = (None, None) if error is None else (error.reason, str(error))
        for command_id in operation.waiting:
            self._respond(command_id, reason, text)
        if text is not None and not operation.waiting:
            # Zuletzt der Grund: Die Meldungszeile zeigt die jüngste Störung.
            self._forward_errors()
            self._report_failure(text)

    def _end_run(self) -> None:
        run, program = self._run, self._program
        if run is None or program is None:
            return
        self._run = None
        # SAFETY: Kept when somebody loads another program, and also when one runs to its end that
        # only warms up the spindle or lifts the cutter by a millimetre. It is still in the part. A
        # dry run changes nothing about it, and at the very top it is out anyway.
        if run.mode != "z_locked" and (run.outcome != "finished" or run.height_confirmed):
            self._run_interrupted = run.outcome != "finished"
        if run.outcome == "finished":
            # SAFETY: Nothing else tells that the operator has seen the whole of it. Stopped before
            # it came to the second vice, it has shown nothing there.
            self._finished_command = self._start_command
        program.state, program.line = run.outcome, run.line
        program.travelled_mm = run.travelled_mm
        severity, text = (_DRY_OUTCOMES if run.mode == "z_locked" else _OUTCOMES)[run.outcome]
        where = f" in Zeile {run.line}" if run.line is not None else ""
        self._event(
            "program_ended",
            severity,
            text.format(name=program.name, where=where),
            {"program": program.name, "outcome": run.outcome, "line": run.line},
        )

    # ---- Nachrichten -------------------------------------------------------------------------

    def _accept_early(self) -> None:
        """Beantworte das Kommando schon beim Beginn. Scheitert es später, folgt eine Meldung."""
        if self._operation is not None:
            waiting, self._operation.waiting = self._operation.waiting, []
            for command_id in waiting:
                self._respond(command_id, None)

    def _respond(
        self,
        command_id: object,
        reason: RejectionReason | None,
        message: str | None = None,
        *,
        begun: bool = True,
    ) -> None:
        """``begun``: Es kann schon etwas bewirkt haben, auch wenn es abgelehnt ist."""
        self._send(
            {
                "type": "response",
                "id": command_id,
                "status": "accepted" if reason is None else "rejected",
                "reason": reason,
                "message": message,
                "begun": begun,
            }
        )

    def _forward_errors(self) -> None:
        """Gib dem Bediener die Fehler weiter, die kein Vorgang ausgewertet hat.

        Oben auf dem Bildschirm steht der jüngste. Ein Echo davon darf den Grund nicht verdecken.
        """
        for text in self._driver.errors:
            if not says_nothing_new(text, self._told):
                self._event("linuxcnc_message", "error", text)
            self._told.append(text)
        self._driver.errors.clear()

    def _report_deadman(self, axis: AxisName) -> None:
        self._event(
            "deadman_stop",
            "warning",
            f"Achse {axis.upper()} angehalten: Der Jog wurde nicht mehr erneuert.",
        )

    def _report_failure(self, message: str) -> None:
        self._event("sequence_failed", "error", message)

    def _event(
        self, name: str, severity: str, message: str, data: Mapping[str, object] | None = None
    ) -> None:
        event: dict[str, object] = {
            "type": "event",
            "name": name,
            "severity": severity,
            "message": message,
        }
        if data is not None:
            event["data"] = data
        self._send(event)


_OUTCOMES: Mapping[str, tuple[str, str]] = {
    "finished": ("info", "Programm „{name}“ ist fertig."),
    "aborted": (
        "warning",
        "Programm „{name}“ wurde{where} vom Bediener beendet. Das Teil ist nicht fertig.",
    ),
    "failed": (
        "error",
        "Programm „{name}“ wurde{where} durch eine Störung beendet. Das Teil ist nicht fertig.",
    ),
}


_DRY_OUTCOMES: Mapping[str, tuple[str, str]] = {
    "finished": ("info", "Der Probelauf von „{name}“ ist zu Ende. Gefräst ist noch nichts."),
    "aborted": ("warning", "Der Probelauf von „{name}“ wurde{where} vom Bediener beendet."),
    "failed": ("error", "Der Probelauf von „{name}“ wurde{where} durch eine Störung beendet."),
}


_IS_OFF_AGAIN = (
    "Die Spindel ist wieder aus, denn für dieses Werkzeug ist keine Drehzahl genannt. Bitte neu "
    "einschalten, etwa mit M3 S12000."
)

# M99 wiederholt ein Programm. Ohne Programm dreht sich LinuxCNC damit endlos im Kreis.
_REPEATS = re.compile(r"M0*99(\.0*)?(?![.\d])", re.IGNORECASE)
# Eine Zeile mit „/“ davor überliest LinuxCNC.
_NAMES_THE_TOOL = re.compile(r"(?!/).*M0*61(\.0*)?(?![.\d])", re.IGNORECASE)


def _not_available(why: str | None) -> tuple[RejectionReason, str] | None:
    return None if why is None else ("not_available", why)


def _kind_of(action: str) -> Kind:
    return cast(Kind, action.removeprefix("probe."))


def _code_of(line: str) -> str:
    """Lass von einer Zeile nur den Code übrig, ohne Kommentare, Namen und Leerzeichen."""
    return re.sub(r"\([^)]*\)|<[^>]*>|;.*|\s", "", line)


def _why_unusable(line: str) -> str | None:
    """Sage, warum eine MDI-Zeile gar nicht erst an LinuxCNC gehen darf."""
    if len(line.encode("utf-8")) > _LONGEST_LINE:
        return f"Die Zeile ist zu lang. Es passen {_LONGEST_LINE} Zeichen, Umlaute zählen doppelt."
    if _REPEATS.search(_code_of(line)):
        return "M99 gibt es nur im Programm."
    unsafe = first_unsafe_line(line)
    return f"Diese Zeile ist gesperrt. {unsafe[1]}" if unsafe is not None else None


def _wrong_offset(
    axis: AxisName, offset: Vector, spindle: ToolData | None, aborted: AbortedChange | None
) -> str:
    """Sage, warum sich eine Achse jetzt nicht nullen lässt, und was vorher einzugeben ist."""
    if axis != "z":
        places = ", ".join(
            f"{name.upper()} {_exact(mm)} mm" for name, mm in zip("xy", offset[:2], strict=True)
        )
        return (
            f"Es gilt ein Versatz zur Seite: {places} (G43.1 oder G43.2). Bitte "
            f"{SAY_WHAT_IS_IN_IT}. Dann {axis.upper()} nullen."
        )
    says = "Es gilt keine Längenkorrektur"
    if offset[2] != 0:
        says = f"Es gilt eine Länge von {_exact(offset[2])} mm"
    if aborted is not None:
        says += ", aber der letzte Werkzeugwechsel ist abgebrochen."
    elif spindle is None:
        says += ", aber laut Steuerung steckt kein Werkzeug."
    else:
        length = _exact(spindle.length_mm)
        says += f", aber T{spindle.number} in der Spindel ist {length} mm lang."
    return f"{says} Bitte {SAY_WHAT_IS_IN_IT}. Dann Z nullen."


def _exact(value: float) -> str:
    return decimal_text(round(value, 3))


def _mm(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def _names(axes: Sequence[AxisName]) -> str:
    """Nenne die Achsen für einen Satz, etwa „X und Y“."""
    names = [axis.upper() for axis in axes]
    return " und ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _signed(direction: str, value: float) -> float:
    return value if direction == "plus" else -value


def _tool_with(number: int, tools: Iterable[ToolData]) -> ToolData | None:
    return next((tool for tool in tools if tool.number == number), None)


def _not_accepted(error: Exception) -> OperationError:
    return OperationError(f"LinuxCNC hat ein Kommando nicht angenommen: {error}")
