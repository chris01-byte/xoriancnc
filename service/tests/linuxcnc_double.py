"""Nachbildung des Python-Moduls ``linuxcnc`` für Tests ohne LinuxCNC.

Sie verhält sich, wie es an LinuxCNC 2.9.4 gemessen wurde (LP-3), soweit der Maschinenprozess
darauf baut:

* Beim Joggen bleibt alles „fertig, in Position", nur die Geschwindigkeit zeigt die Bewegung.
* Im Einzelsatz hält es erst vor einem Satz mit anderer Zeile. ``task_paused`` bleibt auch nach dem
  Ende stehen. „Weiter" ohne Pause davor setzt einen alten Lesezustand ein, dann liest es hinter
  dem Programmende weiter.
* Ein Fehler im Programm schaltet die Spindel nicht aus.
* Ein Moduswechsel nach MDI oder Auto bricht ab. Der Abbruch eines Jogs bremst.
* „Pause" hält auch eine MDI-Zeile an, und „Weiter" führt sie zu Ende. Wer dazwischen eine neue
  eingibt, lässt die Maschine trotz der Pause fahren (LP-12). Kommt die Pause beim letzten Bremsen,
  ist die Zeile trotzdem fertig. Gemerkt ist dann „liest noch", auch über einen Moduswechsel hinweg,
  und „Weiter" liest in Auto das Programm.
* Der Interpreter liest voraus und rechnet nach einem Abbruch mit anderen Versätzen, als der Status
  nennt. ``G55`` übergeht er, wenn er selbst schon damit rechnet.
* Eine Suchfahrt mit ``G38.3`` merkt sich, wo der Taster auslöste, und bremst dann nur mit halber
  Beschleunigung. Bei jeder anderen Fahrt ist eine Berührung ein Fehler, und beim Joggen hält sie
  die Achse an (LP-11).
* Holt niemand die Meldungen ab, nimmt es kein Kommando mehr an, sobald der Puffer voll ist.
  Hier ist er es schon nach 25, wie in der Vorgabe von LinuxCNC.

Was die Nachbildung nicht kann, prüfen die Integrationstests am echten LinuxCNC.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from core.machine.offsets import Offsets

INI = "/run/20261223-140211/xoriancnc.ini"
# Wie im Simulatorprofil. Aus 25 mm/s bremst eine Achse also in 0,083 s.
ACCELERATIONS = (300.0, 300.0, 200.0)
# So lange liest der Interpreter nach einem Einzelschritt, bevor eine Bewegung ansteht.
READING_SECONDS = 0.03
# So spät bemerkt LinuxCNC gewöhnlich, dass die Not-Aus-Kette offen ist.
ESTOP_NOTICED_SECONDS = 0.06
MESSAGES_WITHOUT_READER = 25
LONGEST_LINE = 254
LEAVES_AFTER_SECONDS = 0.1
MEASURES_FOR_SECONDS = 0.1
LEAVING_MM_PER_SECOND = 10.0
RAPID_MM_PER_SECOND = 25.0
# So lange meldet der Echtzeitteil den Taster noch als ausgelöst, wenn er schon frei ist.
RELEASED_AFTER_SECONDS = 0.05
NO_LIMIT_OVERRIDDEN = ((False, False),) * 3


class LinuxCncError(Exception):
    """Entspricht ``linuxcnc.error``."""


@dataclass(frozen=True)
class Move:
    """Ein Satz, der X fährt, und Z, falls er es nennt."""

    line: int
    x: float
    speed: float = 25.0
    waits_for_spindle: float = 0.0
    """So lange steht die Achse noch, obwohl die Bewegung schon ansteht."""
    z: float | None = None


@dataclass(frozen=True)
class Dwell:
    """``G4``"""

    line: int
    seconds: float


@dataclass(frozen=True)
class Stop:
    """``M0``"""

    line: int


@dataclass(frozen=True)
class ToolChange:
    """``M6``"""

    line: int
    tool: int


@dataclass(frozen=True)
class Fault:
    """Ein Satz, den LinuxCNC beim Lesen ablehnt, also schon beim Start des Programms."""

    line: int
    text: str = "Bad character 'Q' used"
    after: tuple[str, ...] = ()
    """Modale G-Codes, die er vorher schon gelesen hat."""


@dataclass(frozen=True)
class Spindle:
    """``M3 S…``"""

    line: int
    speed: float = 3000.0


@dataclass(frozen=True)
class Length:
    """``G43.1 Z…``"""

    line: int
    length_mm: float


@dataclass(frozen=True)
class End:
    """``M2``. Ohne diesen Satz endet ein Programm wie eines mit ``%``: Die Spindel dreht weiter."""

    line: int


Block = Move | Dwell | Stop | ToolChange | Fault | Spindle | Length | End


@dataclass
class Travel:
    target: float
    speed: float
    braking: float | None = None
    """So stark bremst es gerade, in mm/s²."""
    speeding_up: float = 0.0
    """So stark beschleunigt es noch, bis es bremst, in mm/s²."""


@dataclass
class Joint:
    """Ein Gelenk, das sofort losfährt und auf einer Rampe bremst."""

    acceleration: float
    position: float = 0.0
    homed: bool = False
    homing: bool = False
    travel: Travel | None = None
    home_switch: bool = False
    """Der Referenzschalter ist ausgelöst."""
    leaving_since: float | None = None
    """Seitdem will es in der Referenzfahrt zuerst vom Schalter weg."""
    searching: bool = False
    """Es ist in der Referenzfahrt an der Reihe und sucht seinen Schalter."""
    measuring: bool = False
    """Es hat ihn gefunden und misst ihn noch einmal langsam."""
    motor_offset: float = 0.0
    """Um so viel verschiebt LinuxCNC seine Koordinate gegen den Motor."""
    lower_limit: float = -math.inf
    """Hier und darunter ist der untere Endschalter ausgelöst."""
    upper_limit: float = math.inf
    shares_limits: bool = False
    """Beide Endschalter hängen an einem Eingang."""

    @property
    def tripped(self) -> tuple[bool, bool]:
        """Der untere und der obere Endschalter, wie LinuxCNC sie sieht."""
        lower, upper = self.position <= self.lower_limit, self.position >= self.upper_limit
        return (lower or upper,) * 2 if self.shares_limits else (lower, upper)

    @property
    def arrives_while_braking(self) -> bool:
        """Melde, ob es auch dann noch ankommt, wenn es ab jetzt bremst."""
        if self.travel is None:
            return True
        braking_mm = self.travel.speed**2 / (2 * self.acceleration)
        return abs(self.travel.target - self.position) <= braking_mm

    def brake(self, *, share: float = 1.0) -> None:
        """Beginne mit diesem Anteil der Beschleunigung zu bremsen, wenn es das nicht schon tut."""
        if self.travel is not None and self.travel.braking is None:
            self.travel.braking = self.acceleration * share

    @property
    def velocity(self) -> float:
        if self.travel is None:
            return 0.0
        return self.travel.speed if self.travel.target >= self.position else -self.travel.speed


_MODE_GROUPS = {
    3: (170, 180, 190),
    5: (200, 210),
    6: (900, 910),
    7: (930, 940, 950),
    10: (980, 990),
    11: (610, 611, 640),
    14: (901, 911),
    15: (70, 80),
}
_START_MODES = {3: 170, 5: 210, 6: 900, 7: 940, 10: 980, 11: 640, 14: 911, 15: 80}


@dataclass
class Interpreter:
    """Womit die nächste Zeile rechnet. Der Status nennt, was zuletzt ausgeführt wurde."""

    system: int = 1
    origins: dict[int, list[float]] = field(
        default_factory=lambda: {index: [0.0] * 9 for index in range(1, 10)}
    )
    rotation: float = 0.0
    tool_offset: tuple[float, ...] = (0.0,) * 9
    g92: tuple[float, ...] = (0.0,) * 9
    modes: dict[int, int] = field(default_factory=lambda: dict(_START_MODES))
    """Modale G-Codes nach ihrer Stelle in ``stat.gcodes``."""
    tolerance: tuple[float, float] = (0.0, 0.0)
    """``P`` und ``Q`` vom letzten ``G64``, in mm."""

    @property
    def unit_mm(self) -> float:
        """So lang ist die Einheit, die gilt."""
        return 25.4 if self.modes[5] == 200 else 1.0

    def set_tolerance(self, line: str) -> None:
        """Ein ``G64`` ohne ``P`` nimmt sie weg."""
        if match := re.search(r"\bG64\b(?: P([\d.]+) Q([\d.]+))?", line):
            unit_mm = 1.0 if "G21" in line else self.unit_mm
            self.tolerance = (float(match[1] or 0) * unit_mm, float(match[2] or 0) * unit_mm)

    def set_mode(self, word: str) -> None:
        """Verstehe etwa ``G91``. Andere Wörter ändern hier nichts."""
        code = round(float(word[1:]) * 10) if re.fullmatch(r"G[\d.]+", word) else None
        for index, group in _MODE_GROUPS.items():
            if code in group:
                self.modes[index] = code


@dataclass(frozen=True)
class ToolEntry:
    """Ein Eintrag von ``stat.tool_table``. Freie Plätze haben die Nummer -1."""

    id: int = -1
    zoffset: float = 0.0
    diameter: float = 0.0
    xoffset: float = 0.0
    yoffset: float = 0.0


class LinuxCncDouble:
    """Das Modul, sein ``stat``, sein ``command`` und sein ``error_channel`` in einem Objekt."""

    STATE_ESTOP, STATE_ESTOP_RESET, STATE_OFF, STATE_ON = 1, 2, 3, 4
    MODE_MANUAL, MODE_AUTO, MODE_MDI = 1, 2, 3
    INTERP_IDLE, INTERP_READING, INTERP_PAUSED, INTERP_WAITING = 1, 2, 3, 4
    EXEC_DONE, EXEC_WAITING_FOR_MOTION, EXEC_WAITING_FOR_DELAY = 2, 3, 8
    TRAJ_MODE_FREE, TRAJ_MODE_COORD, TRAJ_MODE_TELEOP = 1, 2, 3
    JOG_STOP, JOG_CONTINUOUS, JOG_INCREMENT = 0, 1, 2
    AUTO_RUN, AUTO_PAUSE, AUTO_RESUME, AUTO_STEP = 0, 1, 2, 3
    NML_ERROR, NML_TEXT, NML_DISPLAY = 1, 2, 3
    OPERATOR_ERROR, OPERATOR_TEXT, OPERATOR_DISPLAY = 11, 12, 13
    error = LinuxCncError
    version = "2.9.4"

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self.rotation_xy = 0.0
        self._updated_at = clock()
        self.calls: list[tuple[object, ...]] = []
        self.ignored: set[str] = set()
        """Kommandos, die LinuxCNC annimmt und die nichts bewirken."""
        self.refused: set[str] = set()
        """Kommandos, bei denen das Python-Modul einen Fehler wirft."""
        self.takes: dict[str, float] = {}
        """So lange hält ein Kommando den Aufrufer auf."""
        self.pass_time: Callable[[float], None] = lambda _seconds: None
        self.released: Callable[[], bool] = lambda: True
        """Lässt die Freigabekette die Achsen frei?"""
        self.braking: Callable[[], bool] = lambda: False
        """Hält die Freigabekette Jogs an?"""
        self.braking_share = 1.0
        """Mit so viel ihrer Beschleunigung bremst LinuxCNC Programme und Zeilen."""
        self.estop_chain_closed: Callable[[], bool] = lambda: True
        self.overlooks_estop = False
        self._estop_open_since: float | None = None
        self.programs: dict[str, Sequence[Block]] = {}
        self.messages: list[tuple[int, str]] = []
        self.unsaid: list[tuple[int, str]] = []
        """Meldungen, für die kein Platz ist. Solange hängt milltask."""
        self.unreadable = 0
        self.limits = [(0.0, 400.0), (0.0, 300.0), (-120.0, 0.0)]
        self.overridden: tuple[tuple[bool, bool], ...] = NO_LIMIT_OVERRIDDEN
        """Über diese Endschalter sieht LinuxCNC hinweg, bis der nächste Jog zu Ende ist."""
        self._overriding = False
        self.homing_seconds = 0.3
        self.references: list[int] = []
        """Jede Achse, sooft sie eine neue Referenz bekam."""
        self.homes_where_it_stands: set[int] = set()
        """Diese Gelenke haben keinen Referenzschalter und keine Nummer in der Referenzfahrt."""
        self.stuck_in_homing: set[int] = set()
        """Diese Gelenke hält LinuxCNC nach manchen Fehlern weiter für unterwegs."""
        self.mismeasured_mm = 0.0
        """So weit neben dem ersten Mal löst ein loser Referenzschalter beim Nachmessen aus."""

        self.ini_filename = INI
        self.g5x_index = 1
        self.optional_stop = True
        self.task_state = self.STATE_ESTOP
        self.task_mode = self.MODE_MANUAL
        self.motion_mode = self.TRAJ_MODE_FREE
        self.joints = 3
        self.axes = [Joint(acceleration) for acceleration in ACCELERATIONS]
        self.volatile_home = True
        self.file = ""
        self.motion_line = self.current_line = 0
        self.task_paused = 0
        self.spindle_speed = 0.0
        self.speed_read_ahead = 0.0
        """Diese Drehzahl nennt es nach einem Abbruch noch einmal, denn sein ``M5`` war noch nicht
        gelesen. Eingeschaltet ist sie damit nicht."""
        self.speed_word = 0.0
        """Das letzte ``S``, das der Interpreter gelesen hat."""
        self.kept_speed: float | None = None
        self.parameters: dict[int, float] = {}
        """Was jemand mit ``#5161=…`` gesetzt hat."""
        """Mit dieser Drehzahl lief die Spindel, als ein Programm mit ``M70`` alles merken ließ.
        ``M72`` stellt es wieder her, auch lange nach seinem Ende."""
        self._only_names_the_speed = False
        self.flood = self.mist = 0
        self.block_delete = True
        self.touches: Callable[[tuple[float, float, float]], bool] = lambda _place: False
        """Berührt der Taster an dieser Stelle etwas?"""
        self.probe_val = self.probe_tripped = 0
        self.probed_position: Sequence[float] = (0.0,) * 9
        self._searching = False
        self._free_for = RELEASED_AFTER_SECONDS
        self.ripple_mm: Sequence[float] = (0.0,) * 16
        """So weit liegt die gemessene Lage jedes Gelenks neben der verlangten."""
        self.feed_override_enabled = True
        """Nach ``M50 P0`` wirkt der Regler für den Vorschub nicht."""
        self.lines: list[str] = []
        """Jede Zeile, die jemand eingegeben hat."""
        self.feedrate_value = self.rapidrate_value = self.spindle_value = 1.0
        self.spindle_override_enabled = True
        self.interpreter = Interpreter()
        self.g5x_offset: Sequence[float] = [0.0] * 9
        self.tool_offset: Sequence[float] = (0.0,) * 9
        self.g92_offset: Sequence[float] = (0.0,) * 9
        self.read_ahead: Callable[[Interpreter], None] = lambda _interpreter: None
        """Was der Interpreter bei einem Abbruch schon gelesen hat oder wohin er zurückfällt."""
        self.tool_file: Sequence[ToolEntry] = ()
        """Was in der Datei steht. Gelesen wird sie erst mit ``load_tool_table``."""
        self.tool_table: tuple[ToolEntry, ...] = (ToolEntry(),)
        self.keeps_its_tool = False
        """``M61`` ändert nichts, und niemand sagt etwas dazu."""
        self.requested_tool: int | None = None
        self.tool_confirmed = False
        self.tools_taken: list[int] = []
        self._named_at = float("inf")
        """Erst dann nennt der Status das Werkzeug, das LinuxCNC genommen hat."""

        self._interp = self.INTERP_IDLE
        self._resumes_reading = self._reads_on = False
        self._blocks: list[Block] = []
        self._block_until: float | None = None
        self._stepping = False
        self._stepped_line = 0
        self._step_at = 0.0
        self._motion_step = False
        self._mdi_moving = False
        self._way_left: dict[int, tuple[float, float]] = {}
        """So geht eine angehaltene MDI-Zeile weiter: Ziel und Geschwindigkeit je Achse."""
        self._last_read_line = 0
        self._homing_until: dict[int, float] = {}

    # ---- Modul ---------------------------------------------------------------------------------

    def stat(self) -> LinuxCncDouble:
        return self

    def command(self) -> CommandDouble:
        return CommandDouble(self)

    def error_channel(self) -> ErrorChannelDouble:
        return ErrorChannelDouble(self)

    # ---- stat ----------------------------------------------------------------------------------

    def poll(self) -> None:
        if self.unreadable > 0:
            self.unreadable -= 1
            raise LinuxCncError("emcStatusBuffer invalid")
        self._update()

    @property
    def joint(self) -> tuple[dict[str, float], ...]:
        joints = [
            {
                "velocity": axis.velocity,
                "homing": int(axis.homing),
                "min_hard_limit": int(axis.tripped[0]),
                "max_hard_limit": int(axis.tripped[1]),
                "override_limits": int(any(any(pair) for pair in self.overridden)),
            }
            for axis in self.axes
        ]
        return (*joints, *({"velocity": 0.0, "homing": 0} for _ in range(13)))

    @property
    def joint_actual_position(self) -> tuple[float, ...]:
        return (*(axis.position for axis in self.axes), *(0.0 for _ in range(13)))

    @property
    def joint_position(self) -> tuple[float, ...]:
        """Die verlangte Lage. An einer Karte schwingt die gemessene um sie herum."""
        return tuple(
            actual - ripple
            for actual, ripple in zip(self.joint_actual_position, self.ripple_mm, strict=True)
        )

    @property
    def current_vel(self) -> float:
        return math.hypot(*(axis.velocity for axis in self.axes))

    @property
    def homed(self) -> tuple[int, ...]:
        return (*(int(axis.homed) for axis in self.axes), *(0 for _ in range(13)))

    @property
    def position(self) -> tuple[float, ...]:
        return (*(axis.position for axis in self.axes), *(0.0 for _ in range(6)))

    actual_position = position

    @property
    def axis(self) -> tuple[dict[str, float], ...]:
        return tuple(
            {"min_position_limit": low - 0.0001, "max_position_limit": high + 0.0001}
            for low, high in self.limits
        )

    @property
    def interp_state(self) -> int:
        return self._interp

    @property
    def exec_state(self) -> int:
        if self._blocks and isinstance(self._blocks[0], Dwell) and self._block_until is not None:
            return self.EXEC_WAITING_FOR_DELAY
        if self._mdi_moving or (self._blocks and self._interp != self.INTERP_PAUSED):
            return self.EXEC_WAITING_FOR_MOTION
        return self.EXEC_DONE

    @property
    def inpos(self) -> bool:
        return self.queue == 0

    @property
    def queue(self) -> int:
        # Beim Joggen bleibt die Schlange leer.
        moving = self._mdi_moving or (
            bool(self._blocks)
            and isinstance(self._blocks[0], Move)
            and (self._block_until is not None or self._travels)
        )
        return int(moving)

    @property
    def gcodes(self) -> tuple[int, ...]:
        """Die nennt LinuxCNC im Stillstand nach dem Interpreter, nicht nach dem Status."""
        codes = [self.interpreter_line, 800, *(-1,) * 15]
        for index, code in self.interpreter.modes.items():
            codes[index] = code
        codes[8] = (540, 550, 560, 570, 580, 590, 591, 592, 593)[self.interpreter.system - 1]
        return tuple(codes)

    interpreter_line = 200
    """Zeile 200, damit niemand sie mit G20 verwechselt."""
    dtg = (0.0,) * 9
    tool_in_spindle = 0
    turning_code = 3
    """``M3`` oder ``M4``"""
    is_switched_on_without_speed = False
    """``M3``, ohne dass ein ``S`` gilt."""

    @property
    def mcodes(self) -> tuple[int, ...]:
        """Vorn steht die Nummer eines Satzes, hier eine, die wie ``M3`` aussieht."""
        is_on = self.spindle_speed > 0 or self.is_switched_on_without_speed
        return (3, -1, self.turning_code if is_on else 5, -1)

    @property
    def settings(self) -> tuple[float, ...]:
        interpreter = self.interpreter
        tolerance = (value / interpreter.unit_mm for value in interpreter.tolerance)
        return (0.0, 600.0, self.speed_word, *tolerance)

    @property
    def feedrate(self) -> float:
        return self.feedrate_value

    @property
    def rapidrate(self) -> float:
        return self.rapidrate_value

    @property
    def spindle(self) -> tuple[dict[str, float], ...]:
        # Ein ``enabled`` heißt in LinuxCNC nur, dass es eine Drehzahl gibt.
        has_speed = int(self.spindle_speed > 0)
        return (
            {
                "enabled": has_speed,
                "speed": self.spindle_speed,
                "direction": 0 if self._only_names_the_speed else has_speed,
                "override": self.spindle_value,
                "override_enabled": self.spindle_override_enabled,
            },
        )

    # ---- Ablauf ----------------------------------------------------------------------------------

    def _update(self) -> None:
        now = self._clock()
        elapsed, self._updated_at = now - self._updated_at, now
        while self.unsaid and len(self.messages) < MESSAGES_WITHOUT_READER:
            self.messages.append(self.unsaid.pop(0))
        if self.estop_chain_closed():
            self._estop_open_since = None
        elif self._estop_open_since is None:
            self._estop_open_since = now
        open_for = 0.0 if self._estop_open_since is None else now - self._estop_open_since
        noticed = open_for >= ESTOP_NOTICED_SECONDS and not self.overlooks_estop
        if noticed and self.task_state != self.STATE_ESTOP:
            self.lose_power(self.STATE_ESTOP)
        if self.task_state == self.STATE_ON and not self.released():
            # Hier schaltet der Echtzeitteil ab. LinuxCNC verwirft dabei keine Referenz.
            self.lose_power(self.STATE_ESTOP_RESET, by_linuxcnc=False)
        if self.task_state == self.STATE_ON:
            self._watch_the_limits()
        jogging = self.motion_mode == self.TRAJ_MODE_TELEOP and not self._mdi_moving
        if jogging and self.braking():
            for axis in self.axes:
                axis.brake()
        for index, axis in enumerate(self.axes):
            until = self._homing_until.get(index)
            is_her_turn = until is not None and now >= until - self.homing_seconds
            axis.searching = is_her_turn and not axis.home_switch
            axis.measuring = axis.searching and now >= until - MEASURES_FOR_SECONDS
            if is_her_turn and axis.home_switch:
                self._leave_the_switch(index, axis, now, elapsed)
                continue
            axis.leaving_since = None
            if until is not None and now >= until:
                del self._homing_until[index]
                axis.homing, axis.travel, axis.position = False, None, 0.0
                axis.measuring = False
                axis.motor_offset += self.mismeasured_mm
                self.give_reference(index)
        self._go_on(elapsed)
        if now >= self._named_at:
            self.tool_in_spindle, self._named_at = self.tools_taken[-1], float("inf")
        if self._mdi_moving and self.requested_tool is not None and self.tool_confirmed:
            self._take_tool(now)
        stands = all(axis.travel is None for axis in self.axes)
        is_done = stands and not self._way_left
        if self._mdi_moving and is_done and self.requested_tool is None:
            self._mdi_moving, self._interp = False, self.INTERP_IDLE
        if self.task_state == self.STATE_ON:
            self._run_blocks(now)

    def _go_on(self, elapsed: float) -> None:
        """Fahre weiter und fühle dabei so oft nach, wie es der Echtzeitteil tut."""
        steps = max(1, round(elapsed / 0.001)) if any(axis.travel for axis in self.axes) else 1
        for _ in range(steps):
            for index, axis in enumerate(self.axes):
                if not (axis.home_switch and index in self._homing_until):
                    self._travel(axis, elapsed / steps)
            self._feel(elapsed / steps)
        if self._searching and all(axis.travel is None for axis in self.axes):
            self._searching, self.probed_position = False, self.position

    def _feel(self, elapsed: float) -> None:
        x, y, z = (axis.position for axis in self.axes)
        was_tripped = self.probe_val
        self._free_for = 0.0 if self.touches((x, y, z)) else self._free_for + elapsed
        self.probe_val = int(self._free_for < RELEASED_AFTER_SECONDS)
        if self.probe_val and self._searching:
            self._searching, self.probe_tripped = False, 1
            self.probed_position = self.position
            for axis in self.axes:
                axis.brake(share=0.5)
        elif self.probe_val and not was_tripped and any(axis.travel for axis in self.axes):
            if self._mdi_moving or self._blocks:
                self.report("Probe tripped during non-probe move.")
                self.abort_motion()
            elif not any(axis.homing for axis in self.axes):
                self.report("Jog aborted by jog-stop")
                for axis in self.axes:
                    axis.brake()

    def give_reference(self, index: int) -> None:
        """Eine Achse ist referenziert. Mit der letzten wechselt LinuxCNC in den Achsbetrieb."""
        self.axes[index].homed = True
        self.references.append(index)
        if all(axis.homed for axis in self.axes):
            self.motion_mode = self.TRAJ_MODE_TELEOP

    def _watch_the_limits(self) -> None:
        """Schalte aus, sobald ein Endschalter auslöst, über den LinuxCNC nicht hinwegsieht."""
        if self._overriding and all(axis.travel is None for axis in self.axes):
            # Der Jog, für den die Ausnahme galt, ist zu Ende.
            self.overridden, self._overriding = NO_LIMIT_OVERRIDDEN, False
        for index, (axis, overridden) in enumerate(zip(self.axes, self.overridden, strict=True)):
            counts = [now and not past for now, past in zip(axis.tripped, overridden, strict=True)]
            if any(counts) and not axis.homing:
                self.report(f"joint {index} on limit switch error")
                self.lose_power(self.STATE_ESTOP_RESET)
                return

    def _leave_the_switch(self, index: int, axis: Joint, now: float, elapsed: float) -> None:
        """Steht ein Gelenk auf seinem Schalter, wartet LinuxCNC 0,1 s und fährt dann weg."""
        if axis.leaving_since is None:
            axis.leaving_since = now
        elif now - axis.leaving_since > LEAVES_AFTER_SECONDS:
            axis.position += LEAVING_MM_PER_SECOND * elapsed
        self._homing_until[index] = now + self.homing_seconds

    @staticmethod
    def _travel(axis: Joint, elapsed: float) -> None:
        travel = axis.travel
        if travel is None or axis.homing:
            return
        remaining = travel.target - axis.position
        if travel.braking is not None:
            slower = max(0.0, travel.speed - travel.braking * elapsed)
            step = (travel.speed + slower) / 2 * elapsed
            axis.position += step if remaining > 0 else -step
            travel.speed = slower
            if slower == 0.0:
                axis.travel = None
            return
        travel.speed += travel.speeding_up * elapsed
        step = travel.speed * elapsed
        if abs(remaining) <= step + 1e-9:
            axis.position, axis.travel = travel.target, None
        else:
            axis.position += step if remaining > 0 else -step

    def _run_blocks(self, now: float) -> None:
        while self._blocks and (self._interp != self.INTERP_PAUSED or self._motion_step):
            block = self._blocks[0]
            if self._block_until is None and self._waits_for_step(block, now):
                return
            if isinstance(block, Fault):
                # Schon beim Start gemeldet. Bis hierher wurde noch gefahren.
                self._blocks.clear()
                break
            if isinstance(block, End) and not self._reads_on:
                self._blocks.clear()
                self.spindle_speed = 0.0
                break
            if isinstance(block, Stop):
                self._pause()
                self._blocks.pop(0)
                return
            if isinstance(block, Spindle):
                self.spindle_speed, self._only_names_the_speed = block.speed, False
            elif isinstance(block, Length):
                self.tool_offset = (0.0, 0.0, block.length_mm, *(0.0,) * 6)
                self.interpreter.tool_offset = self.tool_offset
            elif isinstance(block, ToolChange):
                if self.requested_tool is None and self._block_until is None:
                    self.requested_tool, self._block_until = block.tool, now
                    return
                if not self.tool_confirmed:
                    return
                self._take_tool(now)
            elif isinstance(block, Move | Dwell) and not self._finish(block, now):
                return
            self._blocks.pop(0)
            self._block_until = None
            if self._motion_step:
                self._motion_step = False
                return
        in_auto = self.task_mode == self.MODE_AUTO and not self._mdi_moving
        if in_auto and not self._blocks and self._interp != self.INTERP_PAUSED:
            self._interp = self.INTERP_IDLE

    def _waits_for_step(self, block: Block, now: float) -> bool:
        """Lies den nächsten Satz ein und halte an, wenn er eine andere Zeile hat."""
        if self._motion_step:
            return False
        if self._stepping and now < self._step_at:
            return True
        self.current_line = block.line
        return self._stepping and block.line != self._stepped_line

    def _pause(self) -> None:
        """Merke dir, wie es weitergeht. Nur hier erneuert LinuxCNC diesen Merker."""
        self._resumes_reading = False
        self._interp, self.task_paused = self.INTERP_PAUSED, 1

    def _take_tool(self, now: float) -> None:
        """Nimm die Bestätigung. Ihren Speicher löscht der Echtzeitteil im selben Augenblick."""
        assert self.requested_tool is not None
        self.tools_taken.append(self.requested_tool)
        self._named_at = now + 0.1
        self.requested_tool, self.tool_confirmed = None, False

    def _finish(self, block: Move | Dwell, now: float) -> bool:
        """Beginne den Satz oder prüfe, ob er fertig ist."""
        ways = [(self.axes[0], block.x)] if isinstance(block, Move) else []
        if isinstance(block, Move) and block.z is not None:
            ways.append((self.axes[2], block.z))
        if isinstance(block, Dwell):
            if self._block_until is None:
                self._block_until = now + block.seconds
            return now >= self._block_until
        if self._block_until is None:
            self._block_until = now + block.waits_for_spindle
            # Während sie fährt, liest LinuxCNC schon den nächsten Satz ein.
            self.current_line = self._blocks[1].line if len(self._blocks) > 1 else block.line
        if not self._travels and any(axis.position != place for axis, place in ways):
            if now >= self._block_until:
                self.motion_line = block.line
                for axis, place in ways:
                    if axis.position != place:
                        axis.travel = Travel(place, block.speed)
            return False
        self.motion_line = block.line
        return not self._travels

    @property
    def _travels(self) -> bool:
        return any(axis.travel is not None for axis in self.axes)

    @property
    def read_line(self) -> int:
        """Bis wohin er vorausgelesen hat: bis zum nächsten Werkzeugwechsel oder bis zum Ende.

        Das nennt er auch noch lange nach dem Programm, während eine MDI-Zeile fährt.
        """
        for block in self._blocks:
            if isinstance(block, ToolChange):
                return block.line
        return self._blocks[-1].line if self._blocks else self._last_read_line

    def abort_everything(self) -> None:
        self.abort_motion()
        self.spindle_speed, self.flood, self.mist = self.speed_read_ahead, 0, 0
        self._only_names_the_speed = True

    def abort_motion(self) -> None:
        """Mehr bricht ein Wechsel der Betriebsart nicht ab. Die Spindel dreht weiter."""
        share = self.braking_share if self._blocks or self._mdi_moving else 1.0
        if self.task_mode != self.MODE_MANUAL:
            self.read_ahead(self.interpreter)
        for index, axis in enumerate(self.axes):
            if axis.homing:
                axis.homing, axis.leaving_since, axis.searching = False, None, False
                self._homing_until.pop(index, None)
                axis.travel = None
            else:
                axis.brake(share=share)
        self._blocks.clear()
        self._block_until, self._mdi_moving, self._way_left = None, False, {}
        self._interp, self.task_paused = self.INTERP_IDLE, 0
        self.requested_tool, self.tool_confirmed = None, False
        self._stepping = self._motion_step = self._searching = False

    def lose_power(self, state: int, *, by_linuxcnc: bool = True) -> None:
        """Schalte aus. Nur wenn LinuxCNC selbst ausschaltet, verwirft es die Referenz."""
        self.abort_everything()
        self.task_state = state
        for axis in self.axes:
            axis.travel = None
            if by_linuxcnc and self.volatile_home:
                axis.homed = False

    def report(self, text: str, kind: int = OPERATOR_ERROR) -> None:
        full = len(self.messages) >= MESSAGES_WITHOUT_READER
        (self.unsaid if full else self.messages).append((kind, text))


@dataclass
class ErrorChannelDouble:
    """``linuxcnc.error_channel``"""

    machine: LinuxCncDouble

    def poll(self) -> tuple[int, str] | None:
        return self.machine.messages.pop(0) if self.machine.messages else None


@dataclass
class CommandDouble:
    """``linuxcnc.command``: Jedes Kommando wird vermerkt und wirkt sofort, wenn es darf."""

    machine: LinuxCncDouble

    def __getattr__(self, name: str) -> Callable[..., None]:
        action = getattr(self, f"_do_{name}")
        machine = self.machine

        def send(*arguments: object) -> None:
            for argument in arguments:
                if isinstance(argument, str) and len(argument.encode("utf-8")) > LONGEST_LINE:
                    raise ValueError("MDI commands limited to 254 characters")
            if name != "set_optional_stop":
                machine.calls.append((name, *arguments))
            machine.pass_time(5.0 if machine.unsaid else machine.takes.get(name, 0.0))
            label = f"{name} {arguments[0]}" if arguments else name
            if machine.refused & {name, label}:
                raise LinuxCncError(f"{name} refused")
            machine._update()
            if not machine.ignored & {name, label}:
                action(*arguments)

        return send

    def _do_set_optional_stop(self, _value: object) -> None:
        return

    def _do_set_block_delete(self, active: bool) -> None:
        self.machine.block_delete = active

    def _do_state(self, state: int) -> None:
        machine = self.machine
        if state == machine.STATE_ON:
            if machine.task_state != machine.STATE_ESTOP:
                machine.task_state = state
        elif state == machine.STATE_ESTOP_RESET:
            machine.abort_everything()
            machine.task_state = state
            # Ob die Kette offen ist, sieht LinuxCNC erst danach wieder nach.
            machine._estop_open_since = None
        elif machine.task_state != machine.STATE_ESTOP:
            machine.lose_power(machine.STATE_ESTOP_RESET)

    def _do_mode(self, mode: int) -> None:
        machine = self.machine
        if any(axis.travel for axis in machine.axes) and not machine._mdi_moving:
            machine.report("Ignoring task mode change while jogging")
            return
        if machine.task_mode == machine.MODE_AUTO and machine.interp_state != machine.INTERP_IDLE:
            machine.report("Can't switch mode while mode is AUTO and interpreter is not IDLE")
            return
        if mode != machine.MODE_MANUAL:
            machine.abort_motion()
            machine.motion_mode = machine.TRAJ_MODE_COORD
        elif all(axis.homed for axis in machine.axes):
            machine.motion_mode = machine.TRAJ_MODE_TELEOP
        else:
            machine.motion_mode = machine.TRAJ_MODE_FREE
        machine.task_mode, machine.motion_line = mode, 0

    def _do_teleop_enable(self, active: int) -> None:
        machine = self.machine
        machine.motion_mode = machine.TRAJ_MODE_TELEOP if active else machine.TRAJ_MODE_FREE

    def _do_home(self, joint: int) -> None:
        machine = self.machine
        if machine.motion_mode != machine.TRAJ_MODE_FREE:
            machine.report("must be in joint mode to home")
            return
        in_turn = [index for index in range(3) if index not in machine.homes_where_it_stands]
        joints = in_turn if joint == -1 else [joint]
        for order, index in enumerate(joints, start=1):
            axis = machine.axes[index]
            if index in machine.homes_where_it_stands:
                machine.give_reference(index)
                continue
            axis.homed, axis.homing = False, True
            axis.travel = Travel(-1000.0, 10.0)
            machine._homing_until[index] = machine._clock() + order * machine.homing_seconds

    def _do_unhome(self, joint: int) -> None:
        machine = self.machine
        joints = range(len(machine.axes)) if joint < 0 else (joint,)
        for index in joints:
            if index in machine.stuck_in_homing:
                machine.report(f"Cannot unhome while homing, joint {index}")
                return
        for index in joints:
            machine.axes[index].homed = False

    def _do_jog(self, kind: int, joint_mode: bool, index: int, *values: float) -> None:
        machine = self.machine
        axis, (lowest, highest) = machine.axes[index], machine.limits[index]
        if joint_mode != (machine.motion_mode == machine.TRAJ_MODE_FREE):
            machine.report("Mode is TELEOP, cannot jog joint" if joint_mode else "Not in TELEOP")
            return
        if kind == machine.JOG_STOP:
            axis.brake()
            return
        speed = values[0]
        # Sind beide übergangen, weiß LinuxCNC nicht, welche Richtung die falsche ist.
        if axis.tripped[speed > 0] and machine.overridden[index] != (True, True):
            end = "max" if speed > 0 else "min"
            machine.report(f"Can't jog joint {index} further past {end} hard limit.")
            return
        machine._overriding = any(any(pair) for pair in machine.overridden)
        if kind == machine.JOG_CONTINUOUS:
            axis.travel = Travel(highest if speed > 0 else lowest, abs(speed))
            return
        target = axis.position + (values[1] if speed > 0 else -values[1])
        if not axis.homed or lowest <= target <= highest:
            axis.travel = Travel(target, abs(speed))

    def _do_override_limits(self) -> None:
        """Sieh bis zum Ende des nächsten Jogs über alles hinweg, was gerade ausgelöst ist.

        In einer anderen Betriebsart verwirft es milltask, ohne etwas zu sagen.
        """
        if self.machine.task_mode != self.machine.MODE_MANUAL:
            return
        self.machine.overridden = tuple(axis.tripped for axis in self.machine.axes)
        self.machine._overriding = False

    def _do_abort(self) -> None:
        self.machine.abort_everything()

    def _do_mdi(self, line: str) -> None:
        machine = self.machine
        machine.lines.append(line)
        machine.interpreter.set_tolerance(line)
        if machine.interpreter.modes[15] == 70:
            # LinuxCNC halbiert jedes X schon beim Lesen, auch wenn in derselben Zeile G8 steht.
            line = re.sub(r"\bX(-?[\d.]+)", lambda x: f"X{float(x[1]) / 2.0:.9f}", line)
        if machine.task_mode == machine.MODE_MDI and "M48" in line:
            machine.feed_override_enabled = True
        if machine.task_mode != machine.MODE_MDI:
            machine.report("Must be in MDI mode to issue MDI command")
        elif machine.block_delete and line.lstrip().startswith("/"):
            return
        elif match := re.fullmatch(r"M5(?: S(\d+))?", line):
            machine.spindle_speed = machine.speed_read_ahead = 0.0
            machine.is_switched_on_without_speed = False
            if match[1] is not None:
                machine.speed_word = float(match[1])
        elif line == "M71":
            machine.kept_speed = None
        elif match := re.fullmatch(r"M50 P([01])", line):
            machine.feed_override_enabled = match[1] == "1"
        elif match := re.fullmatch(r"M([34]) S([\d.]+)", line):
            machine.turning_code, machine.speed_word = int(match[1]), float(match[2])
            self._turn_spindle()
        elif match := re.fullmatch(r"(G38\.3|G53 G[01])((?: [XYZ]-?[\d.]+)+)(?: F([\d.]+))?", line):
            self._go(match[1], dict(re.findall(r"([XYZ])(-?[\d.]+)", match[2])), match[3])
        elif match := re.search(r"\bG10 L20 P(\d+)", line):
            for word in line.split():
                machine.interpreter.set_mode(word)
            millimetres = 25.4 if machine.interpreter.modes[5] == 200 else 1.0
            origin = machine.interpreter.origins[int(match[1])]
            for name, value in re.findall(r"([XYZ])(-?[\d.]+)", line):
                index = "XYZ".index(name)
                shift = machine.g92_offset[index] + machine.tool_offset[index]
                origin[index] = machine.position[index] - shift - float(value) * millimetres
            if int(match[1]) == machine.interpreter.system:
                machine.g5x_offset = tuple(origin)
        elif numbers := re.findall(r"#(\d+)=(-?[\d.]+)", line):
            machine.parameters |= {int(number): float(value) for number, value in numbers}
        elif match := re.fullmatch(r"G10 L1 P(\d+) Z(-?[\d.]+)", line):
            changed = ToolEntry(int(match[1]), float(match[2]))
            others = [tool for tool in machine.tool_table[1:] if tool.id != changed.id]
            machine.tool_table = (machine.tool_table[0], *others, changed)
        elif match := re.fullmatch(r"M61 Q(\d+) (?:G43 H\d+|G49)", line):
            tool = next(
                (one for one in machine.tool_table if one.id == int(match[1])), ToolEntry(0)
            )
            machine.tool_in_spindle = int(match[1])
            interpreter = machine.interpreter
            interpreter.tool_offset = (0.0, 0.0, tool.zoffset, *(0.0,) * 6)
            machine.tool_offset = interpreter.tool_offset
        elif match := re.fullmatch(r"M61 Q(\d+)", line):
            # Die Korrektur in der Länge ändert das nicht.
            number = int(match[1])
            if number and number not in {tool.id for tool in machine.tool_table[1:]}:
                machine.report(f"Requested tool {number} not found in the tool table")
            elif not machine.keeps_its_tool:
                machine.tool_in_spindle = number
        elif match := re.fullmatch(r"G43 H(\d+)", line):
            length = next(one.zoffset for one in machine.tool_table if one.id == int(match[1]))
            machine.interpreter.tool_offset = (0.0, 0.0, length, *(0.0,) * 6)
            machine.tool_offset = machine.interpreter.tool_offset
        elif re.search(r"\bG(?:[78]\b|40|49|43\.1|52|64|92\.2|10 L2 |[29][01]\b)", line):
            self._set_offsets(line)
        elif match := re.fullmatch(r"(?:M61 Q\d+ )?S(\d+)", line):
            machine.speed_word = float(match[1])
        elif match := re.fullmatch(r"T(\d+) M6( M3)?(?: S(\d+))?", line):
            machine.requested_tool = int(match[1])
            if match[3] is not None:
                machine.speed_word = float(match[3])
            if match[2] is not None:
                self._turn_spindle()
            machine._mdi_moving, machine._interp = True, machine.INTERP_READING
        elif match := re.fullmatch(r"O<CHANGE> CALL \[(\d+)\] \[(\d+)\]", line):
            # Darin steht ein Wechsel und dann M3 mit dieser Drehzahl.
            machine.requested_tool, machine.speed_word = int(match[1]), float(match[2])
            self._turn_spindle()
            machine._mdi_moving, machine._interp = True, machine.INTERP_READING
        elif line == "O<TURN> CALL":  # Darin steht nur M3.
            self._turn_spindle()
        elif match := re.fullmatch(r"G5([4-9])", line):
            self._select_system(int(match[1]) - 3)
        elif match := re.search(r"\bX(-?[\d.]+)", line):
            target = float(match[1])
            if target > machine.limits[0][1]:
                machine.report("Linear move on line 0 would exceed X's positive limit")
                return
            machine.axes[0].travel = Travel(target, 25.0)
            machine._mdi_moving, machine._interp = True, machine.INTERP_READING
        elif not re.match(r"[GM] ?\d|#<", line, re.IGNORECASE):
            machine.report("Bad character used")

    def _go(self, code: str, words: dict[str, str], feed: str | None) -> None:
        """Fahre im Suchgang oder im Eilgang. Beides rechnet so um wie LinuxCNC."""
        machine = self.machine
        targets = {"XYZ".index(axis): float(value) for axis, value in words.items()}
        speed = RAPID_MM_PER_SECOND
        if code == "G53 G0":
            # ``M50 P0`` nimmt auch den Regler für den Eilgang weg.
            speed *= machine.rapidrate_value if machine.feed_override_enabled else 1.0
            machine.current_line = -1
        if code == "G53 G1":
            assert feed is not None and machine.interpreter.modes[6] == 900
            speed = float(feed) / 60.0
            speed *= machine.feedrate_value if machine.feed_override_enabled else 1.0
        if code == "G38.3":
            assert feed is not None and len(targets) == 3
            assert machine.interpreter.modes[5] == 210 and machine.interpreter.modes[6] == 900
            offsets, place = Offsets.of(machine), [targets[index] for index in range(3)]
            here = offsets.work_position(machine.position[:3])
            # Zurück in die Maschine: Der Weg im Programm, gedreht wie der Nullpunkt.
            way = [target - now for target, now in zip(place, here, strict=True)]
            angle = math.radians(offsets.rotation_deg)
            turned = (
                way[0] * math.cos(angle) - way[1] * math.sin(angle),
                way[0] * math.sin(angle) + way[1] * math.cos(angle),
                way[2],
            )
            targets = {index: machine.position[index] + turned[index] for index in range(3)}
            speed = float(feed) / 60.0
            speed *= machine.feedrate_value if machine.feed_override_enabled else 1.0
            machine._searching, machine.probe_tripped = True, 0
        for index, target in targets.items():
            low, high = machine.limits[index]
            if not low - 0.0001 <= target <= high + 0.0001:
                machine._searching = False
                name = "Probe" if code == "G38.3" else "Linear"
                machine.report(f"{name} move on line 0 would exceed {'XYZ'[index]}'s limit")
                return
            if abs(target - machine.axes[index].position) > 1e-6:
                machine.axes[index].travel = Travel(target, speed)
        machine._mdi_moving, machine._interp = True, machine.INTERP_READING

    def _turn_spindle(self) -> None:
        machine = self.machine
        machine.spindle_speed, machine._only_names_the_speed = machine.speed_word, False
        machine.is_switched_on_without_speed = machine.speed_word == 0.0

    def _select_system(self, system: int) -> None:
        machine, interpreter = self.machine, self.machine.interpreter
        if system != interpreter.system:
            interpreter.system = machine.g5x_index = system
            machine.g5x_offset = tuple(interpreter.origins[system])

    def _set_offsets(self, line: str) -> None:
        """Verstehe die Zeilen, die nur Versätze setzen. Erst danach nennt sie auch der Status."""
        machine, interpreter = self.machine, self.machine.interpreter
        words = line.split()
        values = dict(re.findall(r"\b([XYZR])(-?[\d.]+)", line))
        vector = (*(float(values.get(axis, 0)) for axis in "XYZ"), *(0.0,) * 6)
        for word in words:
            interpreter.set_mode(word)
            if match := re.fullmatch(r"G5([4-9])", word):
                self._select_system(int(match[1]) - 3)
        named = next((int(word[1:]) for word in words if re.fullmatch(r"P\d", word)), 0)
        if "L2" in words:
            # Was eine Zeile nicht nennt, bleibt, wie es ist.
            before = interpreter.origins[named]
            vector = (
                *(float(values.get(axis, before[index])) for index, axis in enumerate("XYZ")),
                *(0.0,) * 6,
            )
        if "L2" in words and named != interpreter.system:
            interpreter.origins[named] = list(vector)
        elif "L2" in words:
            interpreter.origins[interpreter.system] = list(vector)
            interpreter.rotation = float(values.get("R", interpreter.rotation))
            machine.g5x_index, machine.g5x_offset = interpreter.system, vector
            machine.rotation_xy = interpreter.rotation
            machine.g92_offset = interpreter.g92  # auch wenn G10 es gar nicht nennt
        if "G49" in words or "G43.1" in words:
            interpreter.tool_offset = machine.tool_offset = vector
        if "G92.2" in words:
            interpreter.g92 = machine.g92_offset = vector
        if "G52" in words:
            # Was eine Zeile nicht nennt, bleibt verschoben.
            before = machine.g92_offset
            shift = (float(values.get(axis, before[index])) for index, axis in enumerate("XYZ"))
            interpreter.g92 = machine.g92_offset = (*shift, *(0.0,) * 6)

    def _do_auto(self, how: int, *_line: int) -> None:
        machine = self.machine
        paused = machine._interp == machine.INTERP_PAUSED
        in_mdi = machine.task_mode == machine.MODE_MDI
        if in_mdi and how == machine.AUTO_PAUSE:
            self._hold_the_line()
        elif in_mdi and how == machine.AUTO_RESUME:
            self._go_on_with_the_line()
        elif how == machine.AUTO_PAUSE:
            machine._pause()
            self._hold()
        elif how == machine.AUTO_RESUME and machine._resumes_reading and not machine._blocks:
            self._open(stepping=False)
        elif how == machine.AUTO_RESUME:
            machine._reads_on = machine._resumes_reading and not paused
            machine._interp, machine.task_paused = machine.INTERP_WAITING, 0
            machine._stepping = machine._motion_step = False
        elif machine._interp == machine.INTERP_IDLE:
            self._open(stepping=how == machine.AUTO_STEP)
        elif how == machine.AUTO_RUN:
            machine.report(
                "can't do that (EMC_TASK_PLAN_RUN) in auto mode with the interpreter waiting"
            )
        else:
            machine._stepping, machine.task_paused = True, 1
            if paused and machine._block_until is not None:
                # Mitten in einer Bewegung angehalten: Der Schritt führt sie nur zu Ende.
                machine._motion_step = True
                return
            machine._interp = machine.INTERP_WAITING
            machine._stepped_line = machine.current_line
            machine._step_at = machine._clock() + READING_SECONDS

    def _hold(self) -> None:
        # Beim Weiterfahren beginnt der Satz mit dem Rest seines Weges.
        machine = self.machine
        for axis in machine.axes:
            axis.brake(share=machine.braking_share)

    def _hold_the_line(self) -> None:
        """Halte eine MDI-Zeile an. Ohne eine bleibt der Interpreter dabei, dass nichts ansteht."""
        machine = self.machine
        machine.task_paused = 1
        if machine._interp == machine.INTERP_PAUSED:
            return
        machine._resumes_reading = machine._mdi_moving
        if not machine._mdi_moving:
            return
        machine._interp = machine.INTERP_PAUSED
        on_their_way = [(at, axis) for at, axis in enumerate(machine.axes) if axis.travel]
        if all(axis.arrives_while_braking for _, axis in on_their_way):
            return
        machine._way_left = {
            at: (axis.travel.target, axis.travel.speed) for at, axis in on_their_way if axis.travel
        }
        self._hold()

    def _go_on_with_the_line(self) -> None:
        machine = self.machine
        machine.task_paused = 0
        if machine._interp == machine.INTERP_PAUSED:
            machine._interp = machine.INTERP_READING
            for index, (target, speed) in machine._way_left.items():
                machine.axes[index].travel = Travel(target, speed)
            machine._way_left = {}

    def _open(self, *, stepping: bool) -> None:
        machine = self.machine
        blocks = machine.programs.get(machine.file)
        if blocks is None:
            machine.report(f"Unable to open file <{machine.file}>")
            return
        for block in blocks:
            if isinstance(block, Fault):
                machine.report(block.text)
                for word in block.after:
                    machine.interpreter.set_mode(word)
        machine._blocks, machine._block_until = list(blocks), None
        machine._last_read_line = blocks[-1].line if blocks else 0
        machine._stepping, machine._motion_step = stepping, False
        machine.current_line = 0
        # Ein Start im Einzelsatz merkt sich „liest noch“. Das gilt, bis wieder jemand anhält.
        machine._resumes_reading, machine._reads_on = stepping, False
        machine.task_paused = int(stepping)
        machine._interp = machine.INTERP_PAUSED if stepping else machine.INTERP_WAITING

    def _do_program_open(self, path: str) -> None:
        if path in self.machine.programs:
            self.machine.file = path
        else:
            self.machine.report(f"can't open {path}")

    def _do_load_tool_table(self) -> None:
        machine = self.machine
        loaded = next(
            (tool for tool in machine.tool_file if tool.id == machine.tool_in_spindle), None
        )
        machine.tool_table = (loaded or ToolEntry(), *machine.tool_file)

    def _do_feedrate(self, factor: float) -> None:
        self.machine.feedrate_value = factor

    def _do_rapidrate(self, factor: float) -> None:
        self.machine.rapidrate_value = factor

    def _do_spindleoverride(self, factor: float, _spindle: int) -> None:
        self.machine.spindle_value = factor

    def _do_set_spindle_override(self, active: int, _spindle: int) -> None:
        self.machine.spindle_override_enabled = bool(active)
