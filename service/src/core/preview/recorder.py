"""Zeichnet auf, welche Bewegungen der LinuxCNC-Interpreter ausgibt.

Der Interpreter ruft die öffentlichen Methoden von :class:`Recorder` selbst auf, mit Längen in
Zoll. Namen und Reihenfolge der Argumente legt LinuxCNC fest (``gcodemodule.cc``).
"""

from __future__ import annotations

import math
import time
from array import array
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import wraps
from typing import Any, Final, Literal, Protocol

from core.preview.approach import Approach
from core.preview.arcs import TURN, Arc, PlannedEnd, arc_steps, swept_angle
from core.preview.cuts import Cuts, cuts_since, leads_sideways
from core.preview.job import (
    Dynamics,
    Extent,
    OtherZero,
    PreviewError,
    Seconds,
    SidewaysOffset,
    SlantingMove,
    StartState,
    Summary,
    Unsupported,
    UnsupportedKind,
    UsedTool,
    Vector,
    WrongLength,
)
from core.preview.program_text import MARK, SYSTEM_CODES, Block, HeightSource, ProgramText
from core.preview.spindle_watch import SpindleWatch
from core.preview.timing import Move, Stopwatch
from core.preview.whereabouts import Trace
from core.preview.zero_height import ZeroHeight
from core.state_machine import SKIPS_OPTIONAL_BLOCKS
from core.tool_data import ToolData
from core.work_place import Point, Whereabouts, WorkPlaces, Zero, in_the_program
from core.zero_points import LastingShift, SystemUse

_MM: Final = 25.4
_NOWHERE_MM: Final = 1e-6
"""Kürzere Wege sind Rundung."""
_SAME_LENGTH_MM: Final = 0.01
_SAME_PLACE_MM: Final = 0.001
_ON_TOP_MM: Final = 0.01
"""So knapp unter Maschinennull steht Z ganz oben (ADR-0027)."""
_NEVER_MM: Final = float("-inf")

# So nahe an 360 Grad ist es für LinuxCNC ein voller Kreis, wo es Bögen durch Geraden ersetzt.
_WHOLE_TURN: Final = 1e-5

# So zählt LinuxCNC die aktiven G-Codes, in Zehnteln.
_EXACT_PATH_MODES: Final = frozenset({610, 611})
_ARC_MODES: Final = frozenset({20, 30})
_TURNING_CYCLES: Final = (70.0, 71.0, 71.1, 71.2, 72.0, 72.1, 72.2)
_TURNS: Final = (3, 4)
"""Der Code der Spindel nach ``M3`` und ``M4``."""
_UNFINISHED_CYCLES: Final = (87.0, 88.0)
_TAPPING_CYCLES: Final = (74.0, 84.0)
_CANNED_CYCLES: Final = frozenset({730, 810, 820, 830, 840, 850, 860, 870, 880, 890})
_UNFINISHED_MODES: Final = frozenset({870, 880})
_TAPPING_MODES: Final = frozenset({740, 840})
_SURFACE_SPEED: Final = 960
"""So nennt LinuxCNC G96."""
_THREADS: Final = (33.0, 33.1, 76.0)
"""Hier bestimmt die Spindel, wie schnell die Achse fährt."""
_THREAD_MODES: Final = frozenset({330, 331, 760})
_SPLINES: Final = (5.0, 5.1, 5.2, 5.3)
_FEED_PER_REVOLUTION: Final = 950
_COUNTS_IN_STEPS: Final = 910
# Achsen der Bogenebene und die senkrecht dazu, nach der Zählung von LinuxCNC.
_PLANES: Final[Mapping[int, tuple[int, int, int]]] = {1: (0, 1, 2), 2: (1, 2, 0), 3: (2, 0, 1)}

_NO_TOOL: Final = (-1, *((0.0,) * 12), 0)
_TOO_LONG: Final = (
    "Die Vorschau wurde nach {seconds:.0f} s abgebrochen. Das Programm ist endlos oder sehr groß."
)
_TOO_MANY: Final = (
    "Die Vorschau hat mehr als {points} Punkte. Das Programm ist endlos oder sehr groß."
)


_LOST_TRACK: Final = (
    "Ab hier ist nicht sicher, wo LinuxCNC die Werkzeugspitze vermutet. Ein Fehler im Programm ist "
    "das nicht."
)
_NO_FEED: Final = "Hier gilt noch kein Vorschub (F). LinuxCNC bricht das Programm deshalb ab."


class InterpreterView(Protocol):
    """Blick in den Interpreter. Alles gilt in den Koordinaten und in der Einheit des Programms."""

    @property
    def in_inches(self) -> bool:
        """Melde, ob er gerade in Zoll rechnet."""

    @property
    def position(self) -> Vector:
        """Nenne die Lage, von der aus er den nächsten Weg berechnet."""

    @property
    def tool_offset(self) -> Vector:
        """Nenne die Längenkorrektur, mit der er rechnet."""

    @property
    def programmed_position(self) -> Vector:
        """Nenne das Ende des letzten Wegs so, wie es im Programm steht."""

    @property
    def is_compensating(self) -> bool:
        """Melde, ob die Fräserradiuskorrektur gerade eingeschaltet ist."""

    @property
    def spindle(self) -> tuple[int, float]:
        """Nenne 3, 4 oder 5 für ``M3``, ``M4`` oder ``M5`` und die Drehzahl."""

    def tell_position(self, line: int, position: Vector) -> None:
        """Hier steht die Spitze, wenn er danach fragt."""

    def tell_tool_offset(self, offset: Vector) -> None:
        """Diese Längenkorrektur gilt, sobald das Programm die Einheit wechselt."""

    def move_to(self, position: Vector) -> None:
        """Rechne ab jetzt von hier aus weiter, ohne dass sich etwas bewegt."""

    def forget_earlier_values(self) -> None:
        """Mache unlesbar, was auf der Maschine noch vom vorigen Programm stammt."""


@dataclass(frozen=True)
class Limits:
    """Wann die Aufzeichnung aufgibt."""

    seconds: float = 15.0
    """Rechenzeit. Was der Rechner sonst noch tut, macht ein Programm nicht größer."""
    points: int = 2_000_000


@dataclass(frozen=True, slots=True)
class _HeldLength:
    """Womit das Programm einen Nullpunkt setzt: Werkzeug, 0 für keines, und Abstand der Spitze."""

    number: int
    excess_mm: float
    """Um so viel steht die Spitze tiefer, als LinuxCNC rechnet."""


_BY_MACHINE: Final = 0
"""Dafür, wo diese Achse steht, zählt kein Nullpunktsystem."""


@dataclass(slots=True)
class Path:
    """Aufeinanderfolgende Bewegungen gleicher Art aus derselben Zeile."""

    motion: Literal["rapid", "feed"]
    line: int
    tool: int
    first_point: int
    """Stelle des ersten Punkts in ``Recorder.points``, gezählt in Punkten."""
    length_mm: float = 0.0
    seconds: float = 0.0
    dwell_seconds: float = 0.0

    def charge(self, seconds: float) -> None:
        """Nimm die geschätzte Dauer einer Bewegung auf."""
        self.seconds += seconds


def _remembering(method: Callable[..., None]) -> Callable[..., None]:
    """Merke dir, woran eine Bewegung scheiterte. LinuxCNC macht daraus nur „interp_error“."""

    @wraps(method)
    def wrapped(recorder: Recorder, *arguments: float) -> None:
        try:
            method(recorder, *arguments)
        except Exception as error:
            recorder.failure = recorder.failure or error
            raise

    return wrapped


class Recorder:
    """Sammelt Pfade, Ausdehnung, Werkzeuge und Dauer eines Programms."""

    def __init__(
        self,
        start: StartState,
        tools: Mapping[int, ToolData],
        dynamics: Dynamics,
        max_deviation_mm: float,
        parameter_file: str,
        text: ProgramText,
        view: InterpreterView,
        *,
        limits: Limits,
        deadline: float,
        earlier_values_unknown: bool = False,
        clock: Callable[[], float] = time.process_time,
        known: WorkPlaces | None = None,
    ) -> None:
        self.parameter_file = parameter_file
        """Von hier liest der Interpreter Nullpunkte und Parameter, und hierhin schreibt er sie."""
        self.points = array("d")
        self.paths: list[Path] = []
        self.failure: Exception | None = None
        """Was die Aufzeichnung beendet hat."""
        self._tools = dict(tools)
        self._tools[0] = start.spindle or ToolData(start.tool, 0.0, 0.0)
        self._dynamics = dynamics
        self._max_deviation_mm = max_deviation_mm
        self._text = text
        self._view = view
        self._earlier_values_unknown = earlier_values_unknown
        self._limits = limits
        self._clock = clock
        self._deadline = deadline
        self._stopwatch = Stopwatch()
        self._untimed: list[tuple[Move, float | None, bool] | None] = []
        """Bewegungen dieser Zeile. Ob sie an Ecken anhält und wie ihr Vorschub zählt, steht erst
        fest, wenn die Zeile zu Ende ist. ``None`` heißt: Hier steht die Maschine."""

        self.line = 1
        """Zeile, die der Interpreter gerade liest."""
        self.announced: int | None = None
        """Dieselbe Zeile, wenn die Abschrift jede ankündigt."""
        self._sequence = 0
        """Dasselbe, wie LinuxCNC zählt. 0 ist noch vor dem Programm."""
        self._state: Any = None
        self._marked: tuple[int, Block] | None = None
        """Der letzte Satz mit einer Marke und seine Zeile."""
        self._told_in_inches: bool | None = None
        """Für diese Einheit weiß das Modul, wo die Spitze steht."""
        self._answering = False
        """LinuxCNC ruft gerade zurück, weil es eine Lage erfährt. Es fährt nicht."""
        self._position_asked = False
        """Der Interpreter hat das Modul nach der Lage gefragt."""
        self._tool_selected = False
        self._clears_for_change = False
        """Z fährt nach oben, damit jemand das Werkzeug wechseln kann."""
        self._asks_after: int | None = None
        """Nach diesem Satz fragt LinuxCNC die Maschine, wo sie steht."""
        self._cuts_corners = False
        """``G64`` ohne ``P``: LinuxCNC rundet jede Ecke, so weit es will. Am Anfang gilt eines."""
        self._cuts_corners_since = 0
        self._rounding_line: int | None = None
        """Dasselbe, aber erst wenn sich danach etwas bewegt hat."""
        self._straightens_below_mm = self._restored_mm = text.coarsest_restored_mm
        """``G64 P``: Bögen, die nicht weiter von einer Geraden abweichen, ersetzt es dadurch."""
        self._arc_before: tuple[int, Vector] | None = None
        """War der Satz davor ein Bogen, seine Zeile und wo er im Programm beginnt."""
        self._circles_wanted: Counter[int] = Counter()
        """So oft verlangt eine Zeile einen vollen Kreis. Nur bei Fräserradiuskorrektur."""
        self._circles_seen: Counter[int] = Counter()
        self._plane = _PLANES[1]
        self._feed_mm_min = 0.0
        self._rotation_deg = 0.0
        self._cosine, self._sine = 1.0, 0.0
        self._wcs: Vector = (0.0, 0.0, 0.0)
        self._g92: Vector = (0.0, 0.0, 0.0)
        self._tool_offset: Vector = (0.0, 0.0, 0.0)
        self._compensated = any(start.offsets.tool)
        self._tip: Vector = (0.0, 0.0, 0.0)
        self._planned_end = PlannedEnd()
        self._begun = False

        self._lowest = list(start.position_mm)
        self._highest = list(start.position_mm)
        self._lowest_lines: list[int | None] = [None, None, None]
        self._highest_lines: list[int | None] = [None, None, None]
        self._used: dict[int, UsedTool] = {}
        self._first_tool: int | None = None
        self._tool_changes = 0
        self._without_length: dict[int, UsedTool] = {}
        self._wrong_lengths: dict[int, WrongLength] = {}
        self._uncompensated: dict[int, UsedTool] = {}
        self._first_length: WrongLength | None = None
        """Mit welcher Länge das erste Werkzeug arbeitet, ob richtig oder falsch."""
        self._tool_noted = self._length_noted = False
        """Ob das jetzige Werkzeug vermerkt ist, und ob auch die Länge, mit der es arbeitet."""
        self._descended_from_mm = self._plunged_from_mm = self._cut_at_mm = _NEVER_MM
        """Von hier fuhr das Werkzeug zuletzt hinab, höchstens von hier tauchte es ein, und
        höchstens hier schnitt es seitwärts."""
        self._slanting: dict[int, float] = {}
        """Zeilen, in denen X und Y mitfahren, ohne genannt zu sein, und wie weit."""
        self._slanting_in_air: dict[int, float] = {}
        self._approach = Approach(on_top=start.position_mm[2] > -_ON_TOP_MM)
        in_spindle = self._tools[0]
        self._trace = Trace(known, held=in_spindle if start.is_z_held else None)
        if start.came_from_mm is not None:
            x, y = start.came_from_mm
            self._trace.cross_at_the_top(0, (x, y, 0.0), [start.position_mm], in_spindle)
        self._zero: Zero | None = None
        """Der Nullpunkt, der jetzt gilt. ``None``: Er hat sich geändert."""
        self._start = start.position_mm
        self._zero_line: int | None = None
        self._zero_height_line: int | None = None
        self._system = self._first_system_in_force = start.offsets.system
        """Von hier aus zählt jetzt, was das Programm an Stellen nennt."""
        self._chooses_system = False
        self._systems: dict[int, SystemUse] = {}
        """Hier arbeitet es, der Reihe nach."""
        self._axes_in: dict[int, set[int]] = {}
        """In diesen Achsen, je System."""
        self._nothing_new_in: int | None = None
        """In diesem System fuhr es schon jede Achse, und dort fräst es sicher."""
        self._placed_in: list[int | None] = [None, None, None]
        """In welchem System jede Achse an ihre jetzige Stelle kam. ``None``: Dort steht sie seit
        dem Start."""
        self._top_in: dict[int, float] = {}
        """Je System die höchste Stelle, an die es dort selbst fährt."""
        self._deepest_in: dict[int, float] = {}
        """Je System die tiefste, an die es dort im Vorschub fährt."""
        self._feeds_in: dict[int, set[int]] = {}
        """In diesen fährt es überhaupt im Vorschub, gleich in welcher Höhe, und mit welchen Achsen
        steht es dabei dort an seiner Stelle?"""
        self._reaches_zero_in: dict[int, set[int]] = {}
        """Ebenso, wo es dabei bis auf seine Null hinunterkommt."""
        self._cuts_with_shift = True
        """Seit es die Verschiebung gesetzt hat, die gilt, fuhr es im Vorschub."""
        self._own_axes: set[int] = set()
        """Für diese zählt gerade kein Nullpunkt: Das Programm hat sie selbst genullt."""
        self._suspended_own_axes: set[int] = set()
        """Und für diese wieder, wenn es mit G92.3 zurückholt, was G92.2 ausgesetzt hat."""
        self._zeroed_axes: set[int] = set()
        """Diese hat es überhaupt irgendwann selbst genullt,"""
        self._own_zero: Vector | None = None
        """zuletzt mit dieser Verschiebung."""
        self._zero_height = ZeroHeight()
        self._first_length_mm = self._tools[0].length_mm
        self._zeroed_otherwise: dict[int, OtherZero] = {}
        self._probing_line: int | None = None
        self._tapping_line: int | None = None
        self._tapping_cycle_line: int | None = None
        self._spindle = SpindleWatch(brings_speeds_back=text.brings_modes_back)
        self._turning: dict[int, UsedTool] = {}
        """Mit diesen Werkzeugen dreht sich die Spindel, je das erste Mal."""
        self._feeding: dict[int, UsedTool] = {}
        """Mit diesen fährt es im Vorschub, je das erste Mal."""
        self._searches = array("d")
        """Dorthin führt jede Suchfahrt, und wenn sie zur Seite geht, auch, wo sie beginnt."""
        self._probes_with: set[int] = set()
        self._starts_turning = 0
        """In dieser Zeile steht zuletzt ``M3`` oder ``M4``."""
        self._surface_speed_line: int | None = None
        self._orient_line: int | None = None
        self._reverse_line: int | None = None
        self._synchronized_line: int | None = None
        self._sideways_offset: SidewaysOffset | None = None
        self._tool_table_line: int | None = None
        self.unsupported: Unsupported | None = None
        """Der erste Befehl, mit dem die Bahn nicht zu prüfen ist."""
        self._early_dwell_seconds = 0.0
        """Verweilen, bevor sich das erste Mal etwas bewegt."""

    def finish(self, missing_tools: Iterable[UsedTool] = ()) -> Summary:
        """Schließe die Aufzeichnung ab und fasse zusammen. Die Dauer steht danach in den Pfaden."""
        self._end_line(self._state)
        for line, wanted in self._circles_wanted.items():
            if self._circles_seen[line] < wanted:
                # SAFETY: With cutter compensation LinuxCNC takes the start of an arc from the move
                # before it, and the end from the arc itself. If they are not quite the same point,
                # nothing is left of a full circle, and a helix plunges straight down (B-93).
                self.unsupported = self.unsupported or Unsupported("compensated_circle", line)
                break
        if self._view.is_compensating:
            # SAFETY: With cutter compensation LinuxCNC holds moves back until it knows the next
            # ones. Only G40 and M2 let them go, a „%“ does not: The last cuts are missing.
            self._refuse("open_compensation")
        self._stopwatch.stand()
        feed = math.fsum(path.seconds for path in self.paths if path.motion == "feed")
        rapid = math.fsum(path.seconds for path in self.paths if path.motion == "rapid")
        extents = [
            Extent(low, high, low_line, high_line)
            for low, high, low_line, high_line in zip(
                self._lowest, self._highest, self._lowest_lines, self._highest_lines, strict=True
            )
        ]
        return Summary(
            extents=(extents[0], extents[1], extents[2]),
            tools=tuple(self._used.values()),
            first_tool=self._first_tool,
            tool_changes=self._tool_changes,
            missing_tools=tuple(missing_tools),
            without_length=tuple(self._without_length.values()),
            wrong_lengths=tuple(self._wrong_lengths.values()),
            sideways_offset=self._sideways_offset,
            uncompensated=tuple(self._uncompensated.values()),
            low_start_line=self._approach.low_start_line,
            low_start_line_after_a_stop=self._approach.low_start_line_after_a_stop,
            whereabouts=self._trace.result(),
            cuts=self._cuts(),
            zero_from_start_line=self._zero_line,
            height_from_start_line=self._zero_height_line,
            zeroed_otherwise=tuple(self._zeroed_otherwise.values()),
            lasting_shift=self._lasting_shift(),
            systems=self._systems_used(),
            probing_line=self._probing_line,
            tapping_line=self._tapping_line,
            tapping_cycle_line=self._tapping_cycle_line,
            spindle_off_from_start_line=self._spindle.off_from_start_line,
            spindle_off_lines=tuple(self._spindle.off_lines),
            spindle_off_since=self._spindle.off_since,
            restores_spindle=self._spindle.brings_speeds_back,
            spindle_speed_line=self._spindle.unnamed_speed_line,
            spindle_speed_feed_line=self._spindle.unnamed_feed_line,
            standing_spindle_line=self._spindle.standing_line,
            standing_from_start_line=self._spindle.standing_from_start_line,
            carried_speeds=tuple(self._spindle.carried_speeds),
            carried_from_start=self._spindle.carried_from_start,
            carried_direction_lines=tuple(self._spindle.carried_directions),
            slowest_speed=self._spindle.slowest,
            fastest_speed=self._spindle.fastest,
            turning_tools=tuple(self._turning.values()),
            feeding_tools=tuple(
                tool for tool in self._feeding.values() if tool.number not in self._probes_with
            ),
            lost_speed_line=self._spindle.lost_speed_line,
            orient_line=self._orient_line,
            reverse_line=self._reverse_line,
            synchronized_line=self._synchronized_line,
            surface_speed_line=self._surface_speed_line,
            slanting_move=_first(self._slanting),
            slanting_move_in_air=_first(self._slanting_in_air),
            rounding_line=self._rounding_line,
            unsupported=self.unsupported,
            tool_table_line=self._tool_table_line,
            seconds=Seconds(
                feed,
                rapid,
                math.fsum(path.dwell_seconds for path in self.paths)
                if self.paths
                else self._early_dwell_seconds,
            ),
        )

    # ---- Was der Interpreter fragt -----------------------------------------------------------

    def get_tool(self, index: int) -> tuple[object, ...]:
        """Liefere ein Werkzeug, 0 ist das in der Spindel. Hier rechnet LinuxCNC in mm."""
        tool = self._tools.get(index)
        if tool is None:
            return _NO_TOOL
        offset = (tool.x_mm, tool.y_mm, tool.length_mm, *((0.0,) * 6))
        return (tool.number, *offset, tool.diameter_mm, 0.0, 0.0, 0)

    def get_axis_mask(self) -> int:
        """Es gibt die Achsen X, Y und Z."""
        return 0b111

    def get_external_length_units(self) -> float:
        """Die Maschine rechnet in Millimetern."""
        return 1.0

    def get_external_angular_units(self) -> float:
        """Die Maschine rechnet in Grad."""
        return 1.0

    def get_block_delete(self) -> bool:
        """Überspringe Sätze mit einem Schrägstrich am Anfang genau so wie die Maschine."""
        return SKIPS_OPTIONAL_BLOCKS

    def check_abort(self) -> bool:
        """Melde, ob die Zeit um ist. Danach fragt LinuxCNC auch ohne jede Bewegung."""
        if self._clock() < self._deadline:
            return False
        self.failure = self._too_long()
        return True

    # ---- Zustand -----------------------------------------------------------------------------

    @_remembering
    def next_line(self, state: Any) -> None:
        """Eine neue Zeile beginnt. ``state`` nennt die modalen G-Codes nach der vorigen."""
        was_clearing, self._clears_for_change = self._clears_for_change, state.sequence_number < 0
        if self._clears_for_change:
            # Ohne eigene Zeile fährt nur Z vor einem Werkzeugwechsel nach oben. In einer Schleife
            # aus einem einzigen Satz ist das der nächste Durchgang.
            self._notice_lost_move()
            return
        if was_clearing:
            # Derselbe Satz geht weiter. Das Modul hat sich die Lage von oben gemerkt, in der
            # Einheit von vorher. Vergleichen lässt sich erst, wenn der Satz zu Ende ist.
            self._tell()
            return
        self._end_line(state)
        if self._text.compensates and not self._view.is_compensating:
            self._spindle.catch_up()
        if self._sequence > 0:
            self._notice_cycle(state)
        self._state = state
        self._sequence = int(state.sequence_number)
        self.line = max(1, self._sequence)
        self._verify()
        if self._view.in_inches != self._told_in_inches:
            self._tell()

    def set_g5x_offset(self, index: int, x: float, y: float, z: float, *_: float) -> None:
        """Ein Nullpunktsystem gilt."""
        origin = (x * _MM, y * _MM, z * _MM)
        if index != self._system or math.dist(origin, self._wcs) > _SAME_PLACE_MM:
            # Dieselbe Verschiebung führt jetzt woandershin.
            self._own_axes = self._suspended_own_axes = set()
        self._system, self._wcs, self._zero = index, origin, None
        self._length_noted = False
        self._tell_position()

    def set_g92_offset(self, x: float, y: float, z: float, *_: float) -> None:
        """Eine Verschiebung gilt, durch G52 oder G92. LinuxCNC nennt sie auch, wenn das Programm
        nur ein anderes Nullpunktsystem wählt."""
        shift = (x * _MM, y * _MM, z * _MM)
        if self._begun:
            self._note_shift(shift)
        self._g92, self._zero = shift, None
        self._length_noted = False
        self._tell_position()

    def set_xy_rotation(self, degrees: float) -> None:
        """Das Nullpunktsystem ist um Z gedreht."""
        self._rotation_deg, self._zero = degrees, None
        self._cosine, self._sine = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
        self._tell_position()

    def tool_offset(self, x: float, y: float, z: float, *_: float) -> None:
        """Eine andere Längenkorrektur gilt. Die Achsen stehen, nur die Spitze ist woanders."""
        offset = (x * _MM, y * _MM, z * _MM)
        if self._begun:
            # SAFETY: With a tool of length 0 LinuxCNC calls G43 „G49“. That is the very case the
            # operator has to be warned of, so only the line itself can tell.
            block = self._block
            self._compensated = any(offset) or (
                block is not None and block.has("g", 43.0, 43.1, 43.2)
            )
        tip, old = self._tip, self._tool_offset
        self._tip = tuple(  # type: ignore[assignment]
            t + before - after for t, before, after in zip(tip, old, offset, strict=True)
        )
        self._tool_offset = offset
        self._tool_noted = self._length_noted = False
        self._tell()

    def set_plane(self, plane: int) -> None:
        """Bögen liegen in dieser Ebene."""
        self._plane = _PLANES.get(plane, _PLANES[1])

    def set_feed_rate(self, rate: float) -> None:
        """Ein Vorschub gilt, je Minute oder je Umdrehung."""
        self._feed_mm_min = rate * _MM

    def set_traverse_rate(self, _rate: float) -> None:
        """Eilgänge fahren so schnell, wie das Profil es erlaubt."""

    def change_tool(self, index: int) -> None:
        """Ein Werkzeug kommt in die Spindel."""
        self._untimed.append(None)
        if not self._tool_selected:
            # Beim ersten Wechsel käme, was von Hand vorgewählt war. Jeden weiteren lehnt LinuxCNC
            # mitten im Programm ab.
            self._refuse("tool_change")
        self._tool_selected = False
        tool = self._tools.get(index, ToolData(0, 0.0, 0.0)) if index else ToolData(0, 0.0, 0.0)
        is_another = tool.number != self._tools[0].number
        if index == 0 or is_another:
            # Ein Werkzeug, das schon steckt, verlangt LinuxCNC nicht. Eine leere Spindel immer.
            self._tool_changes += 1
        self._zero_height.tool_changed(tool.length_mm - self._tools[0].length_mm)
        self._tools[0] = tool
        self._spindle.change_tool(is_another=is_another)
        if self._starts_turning == self.line:
            self._note_turning()  # „T5 M6 M3“ wechselt zuerst.
        self._tool_noted = self._length_noted = False
        if tool.number > 0:
            self._used.setdefault(tool.number, UsedTool(tool.number, self.line))
        self._asks_after = self._sequence
        self._position_asked = True

    def dwell(self, seconds: float) -> None:
        """Die Maschine verweilt."""
        self._untimed.append(None)
        if self.paths:
            self.paths[-1].dwell_seconds += max(0.0, seconds)
        else:
            self._early_dwell_seconds += max(0.0, seconds)

    def comment(self, _text: str) -> None:
        """Kommentare bewegen nichts."""

    @_remembering
    def message(self, text: str) -> None:
        """Eine Meldung des Programms bewegt nichts. Eine Marke kündigt einen Satz an."""
        if text.startswith(MARK) and text != MARK:
            self.announced = int(text[len(MARK) :])
        block = self._text.block(self._sequence) if text == MARK else None
        if block is None:
            return
        self._marked = (self._sequence, block)
        if self._text.compensates:
            self._expect_circle(block)
        self._foresee(block)
        self._tell()

    def user_defined_function(self, _number: int, _p: float, _q: float) -> None:
        """Eigene M-Befehle gibt es hier nicht. LinuxCNC bräche mitten im Programm ab."""
        self._refuse("user_code")

    def note_missing_end(self) -> None:
        """Der Interpreter hat alles gelesen, aber kein Programmende gefunden."""
        self._refuse("no_end")

    def _foresee(self, block: Block) -> None:
        """Erkenne an seinen Wörtern, was ein Satz bewirkt, ohne es zu melden."""
        self._chooses_system = self._chooses_system or block.has("g", *SYSTEM_CODES)
        table = block.has("g", 10.0)
        if (
            block.has("m", None)
            or (block.has("g", None) and block.has("dlpq"))
            or (table and block.has("l", None))
        ):
            self._refuse("computed_code")
        if block.has("t"):
            self._tool_selected = True
        if block.has("m", 61.0):
            # SAFETY: From here the preview would go on with the length of the old tool.
            self._refuse("tool_number")
        if table:
            if block.has("l", 0.0):
                # SAFETY: LinuxCNC drops every feed move that is still waiting, in this line and
                # before it.
                self._refuse("tool_table_reload")
            elif block.has("l", 1.0, 10.0, 11.0) and self._tool_table_line is None:
                # SAFETY: After the next change the machine uses the new length, the preview still
                # the old one.
                self._tool_table_line = self.line
        if block.has("g", 92.0) or (table and block.has("l", 20.0)):
            self._notice_zero(block)
        self._follow_zero(block)
        if block.has("m", 66.0):
            self._asks_after = self._sequence
            if not (block.has("xyz") or block.has("g", 28.0, 30.0)):
                # Die Maschine wartet, und danach fragt LinuxCNC, wo sie steht. Nach einem G40 ohne
                # Weg ist das nicht der Punkt, den das Programm genannt hat.
                self._view.move_to(self._told_position())
        if block.has("g", *_TURNING_CYCLES):
            self._refuse("turning_cycle")
        if block.has("g", *_UNFINISHED_CYCLES):
            # SAFETY: G88 stops at the bottom, so that somebody lifts the tool by hand. Nobody can
            # jog there, and the next rapid goes sideways in the hole. G87 plunges beside it.
            self._refuse("unfinished_cycle")
        if block.has("g", *_TAPPING_CYCLES) and self._tapping_cycle_line is None:
            self._tapping_cycle_line = self.line
        if block.has("m", 4.0) and self._reverse_line is None:
            self._reverse_line = self.line
        if block.has("m", 19.0) and self._orient_line is None:
            self._orient_line = self.line
        if block.has("m", 3.0, 4.0):
            self._starts_turning = self.line
            if not block.has("m", 6.0):
                self._note_turning()
        is_ahead = self._text.compensates
        self._spindle.read(self.line, block, *self._view.spindle, is_ahead=is_ahead)
        if block.has("g", *_SPLINES):
            # SAFETY: LinuxCNC leaves straight ones out and begins the next rapid at their start,
            # 9.5 mm beside the checked path. Points of a G5.2 without G5.3 go into the next
            # program (B-89). The preview calculates splines in another way than the machine.
            self._refuse("spline")
        if block.has("g", 61.0, 61.1, 64.0):
            blends = block.has("g", 64.0)
            self._cuts_corners = blends and (not block.has("p") or block.number("p") == 0)
            self._cuts_corners_since = self.line
            tolerance = block.straightens_below * self._unit_mm(block)
            self._straightens_below_mm = max(tolerance, self._restored_mm)

    def _notice_cycle(self, state: Any) -> None:
        """Erkenne an den modalen G-Codes, was ein Satz war. Berechnetes verrät sein Text nicht.

        SAFETY: „G[80+7]“ got past the lock, and nobody asked about „G[80+4]“.
        """
        # An erster Stelle steht die Nummer der Zeile, und auch 960 ist eine.
        if _SURFACE_SPEED in state.gcodes[1:] and self._surface_speed_line is None:
            self._surface_speed_line = self.line
        if state.motion_mode in _UNFINISHED_MODES:
            self._refuse("unfinished_cycle")
        elif state.motion_mode in _TAPPING_MODES and self._tapping_cycle_line is None:
            self._tapping_cycle_line = self.line

    def _notice_zero(self, block: Block) -> None:
        """Bemerke, wenn der Nullpunkt davon abhängt, wo die Maschine beim Start steht.

        SAFETY: „G92 Z0“ at the beginning is fine if somebody has just put the tool onto the
        workpiece. After a stop in the pocket everything runs too deep by that depth.
        """
        for axis, letter in enumerate("xyz"):
            stands_at = self._tip[axis] + self._tool_offset[axis]
            counts = abs(stands_at - self._start[axis]) <= _SAME_PLACE_MM
            if letter == "z":
                # Nach „G53 G0 Z0“ zählt es nicht mehr, auch wenn Z schon dort stand (B-395).
                if counts and not self._zero_height.is_placed_in_the_machine:
                    self._zero_height.back_at_start(
                        self._tools[0].length_mm - self._first_length_mm
                    )
                counts = self._zero_height.stands_as_at_start  # Auch ein paar Schritte daneben.
            if counts and block.has(letter):
                self._zero_line = self._zero_line or self.line
                if letter == "z":
                    self._zero_height_line = self._zero_height_line or self.line

    def _follow_zero(self, block: Block) -> None:
        """Rechne mit, woher die Null in Z nach diesem Satz kommt."""
        height, system, held = self._zero_height, self._system, self._held_length
        if block.has("g", 92.1):
            height.set_shift()
        elif block.has("g", 92.2):
            height.suspend_shift()
        elif block.has("g", 92.3):
            height.restore_shift()
        elif not block.has("z"):
            return
        elif block.has("g", 52.0):
            height.set_shift()
        elif block.has("g", 92.0):
            height.shift_to_here(system, held.excess_mm, held.number)
        elif block.has("g", 10.0) and block.has("l", 2.0, 20.0):
            place = block.number("p") if block.has("p") else 0.0
            target = None if place is None else round(place) or system
            if target is None or block.has("l", 2.0):
                height.set_origin(target)
            else:
                height.origin_to_here(target, held.excess_mm, held.number)

    def _follow_height(self) -> None:
        """Merke dir, wovon die Höhe abhängt, auf der die Spitze jetzt steht."""
        if self._sequence > self._text.zeroes_until:
            return  # Danach nullt dort niemand mehr.
        source = self._text.height_after(self._sequence, in_steps=self._in_steps)
        if self._clears_for_change or source == "machine":
            self._zero_height.placed_in_the_machine()
        elif source == "work" and not self._text.may_compute_height_from_position(self._sequence):
            self._zero_height.placed_from_zero(self._system, self._held_length.excess_mm)

    @property
    def _held_length(self) -> _HeldLength:
        tool = self._tools[0]
        return _HeldLength(max(0, tool.number), tool.length_mm - self._tool_offset[2])

    def _expect_circle(self, block: Block) -> None:
        """Merke dir, ob der Satz vor diesem einen vollen Kreis verlangte."""
        scale = self._unit_mm(None)
        x, y, z = self._view.programmed_position
        here = (x * scale, y * scale, z * scale)
        if self._arc_before is not None and self._state.motion_mode in _ARC_MODES:
            line, start = self._arc_before
            first, second, _ = self._plane
            if math.dist((start[first], start[second]), (here[first], here[second])) < _NOWHERE_MM:
                self._circles_wanted[line] += 1
        self._arc_before = (self._sequence, here) if block.has("ijk") else None

    def _unit_mm(self, block: Block | None) -> float:
        """Nenne die Einheit, in der ein Satz rechnet. Er kann sie selbst umschalten."""
        named = block.units if block is not None else None
        return _MM if (self._view.in_inches if named is None else named == 20) else 1.0

    def _refuse(self, kind: UnsupportedKind) -> None:
        self.unsupported = self.unsupported or Unsupported(kind, self.line)

    # ---- Was der Interpreter über die Maschine erfährt ------------------------------------------

    @property
    def _block(self) -> Block | None:
        """Nenne den laufenden Satz, wenn er eine Marke hat."""
        marked = self._marked
        return marked[1] if marked is not None and marked[0] == self._sequence else None

    def _tell(self) -> None:
        """Halte die Längenkorrektur in der anderen Einheit bereit. Gefragt wird beim Umschalten."""
        self._told_in_inches = self._view.in_inches
        scale = 1.0 if self._told_in_inches else 1 / _MM
        x, y, z = self._tool_offset
        self._view.tell_tool_offset((x * scale, y * scale, z * scale))
        self._tell_position()

    def _tell_position(self) -> None:
        """Trage dem Modul nach, wo die Spitze steht, sooft es davon nichts mitbekommt.

        SAFETY: The interpreter asks after a tool change, and the module only knows the end of the
        last straight move, in the zero point and unit of that time. Every relative move, and every
        axis a line leaves out, went somewhere else than on the machine (B-82).
        """
        if self._begun:
            self._answering = True
            try:
                self._view.tell_position(self._sequence, self._told_position())
            finally:
                self._answering = False

    def _told_position(self) -> Vector:
        """Nenne die Lage der Spitze so, wie das Programm nach dieser Zeile rechnet."""
        scale = 1 / self._unit_mm(self._block)
        x, y, z = self._program_position(self._tip)
        return x * scale, y * scale, z * scale

    def _verify(self) -> None:
        """Vergleiche nach jeder Zeile, was der Interpreter vom Modul erfahren hat.

        SAFETY: He computes every move from that. Whatever combination of commands made the module
        give a wrong answer, the preview gives up here instead of showing a path that LinuxCNC does
        not take.
        """
        if self._text.is_control(self._sequence):
            return  # Hier stellt M73 beim Verlassen Versätze zurück. Die nächste Zeile zeigt es.
        self._compare(self._view.tool_offset, self._tool_offset)
        if self._position_asked:
            self._position_asked = False
            self._compare(self._view.position, self._program_position(self._tip))

    def _compare(self, his: Vector, mine_mm: Vector) -> None:
        scale = _MM if self._view.in_inches else 1.0
        for value, truth in zip(his, mine_mm, strict=True):
            if abs(value * scale - truth) > _SAME_PLACE_MM:
                raise PreviewError(_LOST_TRACK, line=self.line, reason="internal_error")

    # ---- Bewegungen --------------------------------------------------------------------------

    @_remembering
    def straight_traverse(self, x: float, y: float, z: float, *_: float) -> None:
        """Eilgang."""
        if self._answering:
            return
        end = self._machine_position((x * _MM, y * _MM, z * _MM))
        if not self._begun:
            # Die erste Bewegung kommt noch nicht aus dem Programm. Sie stellt nur die Lage her.
            self._begun, self._tip = True, end
            if self._earlier_values_unknown:
                self._view.forget_earlier_values()
            return
        self._straight("rapid", end)

    @_remembering
    def straight_feed(self, x: float, y: float, z: float, *_: float) -> None:
        """Gerade im Vorschub."""
        self._straight("feed", self._machine_position((x * _MM, y * _MM, z * _MM)))

    @_remembering
    def straight_probe(self, x: float, y: float, z: float, *_: float) -> None:
        """Antastfahrt. Wo sie endet, weiß erst die Maschine, hier am Ende des Suchwegs."""
        if self._probing_line is None:
            self._probing_line = self.line
        self._probes_with.add(self._number_in_the_spindle)
        # SAFETY: This is no cut, even if the search goes below the zero point. And where it ends,
        # no zero point has put the tool.
        start, end = self._tip, self._machine_position((x * _MM, y * _MM, z * _MM))
        self._straight("feed", end, is_probe=True)
        self._searches.extend((*start, *end) if leads_sideways(start, end) else end)
        self._stands_on_its_own(axis for axis in range(3) if self._names_axis(axis))

    @_remembering
    def rigid_tap(self, x: float, y: float, z: float) -> None:
        """Gewinde hinein und wieder heraus."""
        if self._tapping_line is None:
            self._tapping_line = self.line
        pitch = (self._block.number("k") if self._block is not None else None) or 0.0
        pitch *= _MM if self._view.in_inches else 1.0
        start, end = self._tip, self._machine_position((x * _MM, y * _MM, z * _MM))
        self._straight("feed", end, pitch)
        self._straight("feed", start, pitch)

    @_remembering
    def arc_feed(
        self,
        first_end: float,
        second_end: float,
        first_center: float,
        second_center: float,
        turns: int,
        normal_end: float,
        *_: float,
    ) -> None:
        """Bogen oder Schraube in der aktiven Ebene. ``turns`` zählt gegen den Uhrzeigersinn."""
        first, second, normal = self._plane
        start = self._program_position(self._tip)
        end = [0.0, 0.0, 0.0]
        end[first], end[second], end[normal] = first_end * _MM, second_end * _MM, normal_end * _MM
        center = list(start)
        center[first], center[second] = first_center * _MM, second_center * _MM
        reach = (start[first] - center[first], start[second] - center[second])
        leave = (end[first] - center[first], end[second] - center[second])
        radius, growth = math.hypot(*reach), math.hypot(*leave) - math.hypot(*reach)
        sweep = swept_angle(reach, leave, turns)
        height = end[normal] - start[normal]
        if abs(turns) > 1 and self._plane is _PLANES[1]:
            # SAFETY: LinuxCNC looks at the last turn only. If that is short, a helix of three turns
            # became a plunge of 6 mm (B-88).
            last_turn = abs(sweep) % TURN
            if last_turn < _WHOLE_TURN:
                last_turn += TURN
            if radius * (1 - math.cos(last_turn / 2)) < self._straightens_below_mm:
                self._refuse("several_turns")

        u, v, rise = [0.0] * 3, [0.0] * 3, [0.0] * 3
        u[first], v[second], rise[normal] = 1.0, 1.0, height / sweep
        arc = Arc(
            self._machine_position((center[0], center[1], center[2])),
            self._turned(u),
            self._turned(v),
            self._turned(rise),
            math.atan2(reach[1], reach[0]),
            sweep,
            radius,
            growth / sweep,
        )
        self._circles_seen[self.line] += abs(sweep) > math.pi
        aside = abs(reach[0] * leave[1] - reach[1] * leave[0]) / max(radius, _NOWHERE_MM)
        if not self._planned_end.follow_arc(arc, aside):
            # SAFETY: The bore was never cut, and the next tool met solid material (B-92).
            self._refuse("lost_circle")
        self._stretch_arc(arc)

        steps = arc_steps(radius, abs(sweep), self._max_deviation_mm)
        self._check_limits(steps)
        points = [arc.at(sweep * step / steps) for step in range(1, steps)]
        points.append(self._machine_position((end[0], end[1], end[2])))
        length = math.hypot((radius + growth / 2) * sweep, height)
        # Im Bogen kommt jede Achse der Ebene einmal in die Fahrtrichtung.
        shares = [1.0, 1.0, 1.0]
        shares[normal] = abs(height) / length if length > _NOWHERE_MM else 0.0
        self._curve(points, length, radius, (shares[0], shares[1], shares[2]))
        self._tell_position()

    # ---- Aufzeichnen -------------------------------------------------------------------------

    def _straight(
        self,
        motion: Literal["rapid", "feed"],
        end: Vector,
        pitch_mm: float = 0.0,
        *,
        is_probe: bool = False,
    ) -> None:
        self._check_limits(1)
        if motion == "feed":
            self._begin_feed()
        start = self._tip
        self._note_length()
        self._note_sideways_offset()
        cuts = motion == "feed" and not is_probe and _may_cut(start, end)
        self._note_system(end, cuts=cuts)
        self._follow_approach([end], is_rapid=motion == "rapid", is_probe=is_probe)
        self._follow_height()
        if self._text.may_mislead:
            self._notice_slant(end)
            self._note_height([end], cuts=motion == "feed")
        direction = (end[0] - start[0], end[1] - start[1], end[2] - start[2])
        length = math.sqrt(
            direction[0] * direction[0] + direction[1] * direction[1] + direction[2] * direction[2]
        )
        if not pitch_mm:
            # Das Ende einer Gewindebohrung merkt sich der Bahnplaner nicht.
            self._planned_end.follow_straight(direction)
        if length < _NOWHERE_MM:
            self._tip = end  # Von dort geht es weiter, auch wenn nichts zu zeichnen ist.
            return
        path = self._path(motion)
        self.points.extend(end)
        path.length_mm += length
        self._tip = end
        self._stretch(end)
        unit = (direction[0] / length, direction[1] / length, direction[2] / length)
        speed, acceleration = self._allowed(unit)
        move = Move(length, speed, acceleration, unit, unit, "exact", path.charge)
        feed = None if motion == "rapid" else pitch_mm or self._feed_mm_min
        self._untimed.append((move, feed, pitch_mm > 0))

    def _curve(self, points: list[Vector], length: float, radius: float, shares: Vector) -> None:
        self._begin_feed()
        self._note_length()
        self._note_sideways_offset()
        self._note_system(points[-1], cuts=True)
        if length < _NOWHERE_MM:
            self._tip = points[-1]
            return
        start = self._tip
        self._follow_approach(points, is_rapid=False, is_arc=True)
        if self._text.may_mislead:
            self._notice_slant(points[-1])
            self._note_height(points, cuts=True)
        path = self._path("feed")
        for point in points:
            self.points.extend(point)
        path.length_mm += length
        self._tip = points[-1]
        self._stretch(points[-1])
        before_last = points[-2] if len(points) > 1 else start
        first, last = _unit(start, points[0]), _unit(before_last, points[-1])
        speed, acceleration = self._allowed(shares)
        # Im Bogen begrenzt die Fliehkraft die Geschwindigkeit.
        speed = min(speed, math.sqrt(acceleration * max(radius, _NOWHERE_MM)))
        move = Move(length, speed, acceleration, first, last, "exact", path.charge)
        self._untimed.append((move, self._feed_mm_min, False))

    def _note_height(self, points: list[Vector], *, cuts: bool) -> None:
        """Merke dir, wie hoch das Werkstück höchstens reicht, soweit man es den Wegen ansieht."""
        start, end = self._tip, points[-1]
        descends = end[2] < start[2]
        if descends:
            self._descended_from_mm = self._height(start)
        # Ein voller Kreis endet, wo er beginnt.
        is_sideways = len(points) > 1 or end[:2] != start[:2]
        if cuts and is_sideways:
            self._cut_at_mm = max(self._cut_at_mm, *(self._height(point) for point in points))
        if cuts and (is_sideways or descends):
            self._plunged_from_mm = max(self._plunged_from_mm, self._descended_from_mm)

    def _follow_approach(
        self,
        points: Sequence[Vector],
        *,
        is_rapid: bool,
        is_arc: bool = False,
        is_probe: bool = False,
    ) -> None:
        if self._clears_for_change:
            self._approach.lift_for_change()
            self._trace.lift_for_change()
            return
        start, end = self._tip, points[-1]
        begins_mm, ends_mm = self._height(start), self._height(end)
        # Ein voller Kreis endet, wo er beginnt.
        is_sideways = is_arc or math.dist(end[:2], start[:2]) > _SAME_PLACE_MM
        rises_mm = ends_mm - begins_mm
        if not (is_rapid or is_probe) and (is_sideways or abs(rises_mm) > _SAME_PLACE_MM):
            goes_on = is_sideways or rises_mm < 0
            # Ganz oben, wo Werkzeuge gewechselt werden, ist nichts. Ein Bogen taucht vielleicht
            # zwischen seinen Enden ein.
            stays_on_top = self._is_on_top(start) and all(map(self._is_on_top, points))
            self._spindle.feed(may_cut=goes_on and not stays_on_top)
        self._approach.follow(
            self.line,
            begins_mm,
            ends_mm,
            is_sideways=is_sideways,
            is_rapid=is_rapid,
            ends_on_top=self._is_on_top(end),
            is_own_height=self._is_own_height,
        )
        self._trace.follow(
            self.line,
            self._real(start),
            [self._real(point) for point in points],
            kind="rapid" if is_rapid else "probe" if is_probe else "feed",
            is_sideways=is_sideways,
            begins_on_top=self._is_on_top(start),
            ends_on_top=self._is_on_top(end),
            system=self._system,
            zero=self._zero_in_force,
            tool=self._tools[0],
            names=self._names_here,
            names_height=self._is_own_height,
            goes_by_machine=self._text.goes_by_machine(self._sequence),
            at=len(self.points) // 3,
        )

    def first_cut(self, where: Whereabouts) -> tuple[int, int, float, float] | None:
        """Nenne Zeile, Nullpunktsystem und Stelle des ersten Schnitts, so wie sie im Programm
        stünde."""
        since, origin = self._trace.first_cut_at, self._trace.first_cut_from
        if since is None or origin is None or where.first_cut is None:
            return None
        (system, zero), (x, y, _) = origin, where.first_cut
        return self._path_at(since).line, system, *in_the_program(zero, x, y)

    def _path_at(self, point: int) -> Path:
        """Nenne den Pfad, zu dem diese Stelle der Bahn gehört."""
        return self.paths[self._index_at(point)]

    def _index_at(self, point: int) -> int:
        return max(0, bisect_right(self.paths, point, key=lambda path: path.first_point) - 1)

    def _cuts(self) -> Cuts | None:
        """Fasse zusammen, wohin es ab dem ersten Schnitt im Vorschub fährt und wonach es tastet."""
        since, paths, points = self._trace.first_cut_at, self.paths, self.points
        if since is None:
            return None
        first = self._index_at(since)
        ends = [path.first_point for path in paths[first + 1 :]] + [len(points) // 3]
        feeds, before = [], "feed"  # Wo der erste Schnitt beginnt, darf verschieden sein.
        for path, end in zip(paths[first:], ends, strict=True):
            if path.motion == "feed":
                # Die erste Stelle eines Pfads ist die, an der das Werkzeug schon steht.
                begin = max(path.first_point + 1, since)
                here, there = 3 * begin - 3, 3 * begin
                if before != "feed" and leads_sideways(
                    points[here:there], points[there : there + 3]
                ):
                    begin -= 1
                feeds.append((begin, end))
            before = path.motion
        begins = since if paths[first].first_point == since else since - 1
        x, y = points[3 * begins : 3 * begins + 2]
        return cuts_since(points, feeds, (x, y), self._searches)

    @property
    def _zero_in_force(self) -> Zero:
        if self._zero is None:
            x, y, z = (one + other for one, other in zip(self._wcs, self._g92, strict=True))
            self._zero = (x, y, z, self._rotation_deg)
        return self._zero

    def _names_here(self) -> tuple[bool, bool] | None:
        """Melde, ob dieser Satz X und Y an eine Stelle fährt, für die der Nullpunkt zählt.
        ``None``: Für ihn zählt keiner.

        SAFETY: „G28 X0 Y0“ names a place, but goes on to the one of the machine.
        """
        if any(self._text.axes_by_machine(self._sequence)):
            return None
        x, y, _ = self._placed_axes
        return x, y

    @property
    def _in_steps(self) -> bool:
        """Melde, ob vor diesem Satz G91 gilt."""
        return bool(self._state.distance_mode == _COUNTS_IN_STEPS)

    @property
    def _names_height(self) -> HeightSource | None:
        """Nenne, worauf sich die Höhe bezieht, auf die dieser Satz fährt."""
        source = self._text.height_of(self._sequence, in_steps=self._in_steps)
        if source is None and self._plane[2] == 2 and any(self._placed_axes) and self._drills_on:
            return "work"
        return source

    @property
    def _drills_on(self) -> bool:
        """Melde, ob hier ein Bohrzyklus weitergeht. Bis in welche Tiefe, steht weiter oben."""
        return self._state.motion_mode in _CANNED_CYCLES and self._text.goes_on_as_before(
            self._sequence
        )

    @property
    def _placed_axes(self) -> tuple[bool, bool, bool]:
        """Nenne die Achsen, die dieser Satz an eine Stelle fährt, für die der Nullpunkt zählt."""
        return self._text.axes_placed_by(self._sequence, in_steps=self._in_steps)

    def _is_own_height(self) -> bool:
        """Melde, ob das Programm sie selbst wählt und nicht vom Start aus zählt."""
        source = self._names_height
        if source is None or self._text.may_compute_height_from_position(self._sequence):
            return False
        return source == "machine" or not self._zero_height.zero(self._system).start

    def _is_on_top(self, point: Vector) -> bool:
        """Melde, ob die Achse Z dort ganz oben steht."""
        return point[2] + self._tool_offset[2] > -_ON_TOP_MM

    def _height(self, point: Vector) -> float:
        """Nenne die Höhe der wirklichen Spitze. ``G49`` und ein anderes ``H`` ändern sie nicht."""
        return point[2] + self._tool_offset[2] - self._tools[0].length_mm

    def _real(self, point: Vector) -> Point:
        """Nenne, wo die wirkliche Spitze dann ist, in Maschinenkoordinaten."""
        x, y, _ = self._tool_offset
        return point[0] + x, point[1] + y, self._height(point)

    def _stays_above(self, end: Vector) -> bool:
        """Melde, ob der ganze Weg höher liegt als jeder Schnitt und jedes Eintauchen davor."""
        begins, ends = self._height(self._tip), self._height(end)
        descends = ends < begins - _SAME_PLACE_MM
        if not self.paths or (descends and self._cut_at_mm == _NEVER_MM):
            return False  # Wo das Werkstück beginnt, weiß noch niemand.
        lowest = min(begins, ends)
        return lowest > self._cut_at_mm and lowest > self._plunged_from_mm - _SAME_PLACE_MM

    def _notice_slant(self, end: Vector) -> None:
        """Bemerke, wenn X und Y mitfahren, obwohl der Satz keine von beiden nennt.

        SAFETY: After a G40 without a move LinuxCNC takes the programmed point for the place where
        the machine stands. The next move goes there, even if it only names Z, and even if it is the
        way up before a tool change: as a rapid through the finished contour (B-105). The same
        happens after a new rotation while G52 or G92 is active, it does not turn their shift. Above
        the workpiece that does no harm. But this is only a conclusion from the cuts before, and it
        was wrong twice. So it is never left out, only said with less weight.
        """
        sideways = math.dist(end[:2], self._tip[:2])
        if sideways <= _SAME_PLACE_MM:
            return
        if not self._clears_for_change:
            if self._view.is_compensating or self._text.names_x_or_y(self._sequence):
                return
            scale = self._unit_mm(None)
            x, y, z = self._view.position
            believed = self._machine_position((x * scale, y * scale, z * scale))
            if math.dist(end[:2], believed[:2]) > _SAME_PLACE_MM:
                return  # G28 und G30 ohne Achse fahren mit Absicht woandershin.
        lines = self._slanting_in_air if self._stays_above(end) else self._slanting
        lines.setdefault(self.line, sideways)

    def _begin_feed(self) -> None:
        """Merke dir, womit es fährt, und gib auf, wo LinuxCNC es auch täte."""
        if self._feed_mm_min == 0 and not self._cuts_a_thread:
            # Nach einem Wechsel der Einheit nennt das Modul dem Interpreter irgendeinen Vorschub.
            raise PreviewError(_NO_FEED, line=self.line)
        number = self._number_in_the_spindle
        if number not in self._feeding:
            self._feeding[number] = UsedTool(number, self.line)

    @property
    def _cuts_a_thread(self) -> bool:
        return self._state.motion_mode in _THREAD_MODES or self._names(*_THREADS)

    def _names(self, *codes: float) -> bool:
        """Melde, ob einer dieser G-Codes in der laufenden Zeile steht."""
        block = self._block
        return block is not None and block.has("g", *codes)

    def _notice_synchronized(self) -> None:
        """Bemerke eine Fahrt, die nur vorankommt, solange LinuxCNC die Spindel drehen sieht."""
        feeds = any(item is not None and item[1] is not None for item in self._untimed)
        if feeds and self._synchronized_line is None:
            self._synchronized_line = self.line

    def _path(self, motion: Literal["rapid", "feed"]) -> Path:
        """Setze den letzten Pfad fort oder beginne einen neuen am jetzigen Ort."""
        tool, last = max(0, self._tools[0].number), self.paths[-1] if self.paths else None
        # Was nur noch herausgenommen wird, benutzt das Programm nicht.
        if not self._tool_noted and not self._clears_for_change:
            self._note_tool()
        if (
            last is not None
            and last.motion == motion
            and last.line == self.line
            and last.tool == tool
            and self.points[-3:] == array("d", self._tip)
        ):
            return last
        path = Path(motion, self.line, tool, len(self.points) // 3)
        if last is None:
            path.dwell_seconds = self._early_dwell_seconds
        self.paths.append(path)
        self.points.extend(self._tip)
        return path

    def _note_tool(self) -> None:
        """Merke dir, mit welchem Werkzeug das Programm ab hier fährt."""
        self._tool_noted = True
        used = UsedTool(max(0, self._tools[0].number), self.line)
        if self._first_tool is None and self._tool_changes == 0:
            self._first_tool = used.number
        if used.number > 0:
            self._used.setdefault(used.number, used)

    @property
    def _number_in_the_spindle(self) -> int:
        """Nenne das Werkzeug, 0 für keines oder eines, das LinuxCNC nicht kennt."""
        return max(0, self._tools[0].number)

    def _note_turning(self) -> None:
        """Merke dir, womit sich die Spindel ab hier dreht."""
        number = self._number_in_the_spindle
        self._turning.setdefault(number, UsedTool(number, self.line))

    def _note_length(self) -> None:
        """Merke dir, mit welcher Länge das Werkzeug arbeitet, sobald es darauf ankommt.

        SAFETY: That is the first height above the workpiece, in a rapid as well: „G0 Z5“ without
        the length of a 50 mm tool goes to -45 (B-119). Moves that only go sideways do not count,
        nor do places of the machine and steps from where the tool stands.
        """
        if self._length_noted or self._clears_for_change or self._names_height != "work":
            return
        self._length_noted = True
        tool, offset = self._tools[0], self._tool_offset[2]
        used = UsedTool(max(0, tool.number), self.line)
        if self._compensated and offset == 0:
            self._without_length.setdefault(used.number, used)
        zero = self._zero_height.zero(self._system)
        if zero.start:
            self._compare_with_zero(_HeldLength(zero.tool, zero.excess_mm))
            if not zero.earlier:
                return
        if offset == 0 and not self._compensated and (tool.length_mm != 0 or used.number == 0):
            self._uncompensated.setdefault(used.number, used)
        if tool.length_mm != 0 or offset != 0:
            # SAFETY: With a single tool and no G43 the zero point is set with that tool, its length
            # does not matter. But the tips of all tools have to be off by the same amount. If not,
            # a G43 is missing after the change, and the longer tool plunges by the difference. An
            # active offset has to be that of the tool in any case, T5 with G43 H7 is wrong alone.
            now = WrongLength(used.number, self.line, offset, tool.length_mm)
            first = self._first_length = self._first_length or now
            differs = abs(now.excess_mm - first.excess_mm) > _SAME_LENGTH_MM
            if differs or (offset != 0 and abs(now.excess_mm) > _SAME_LENGTH_MM):
                wrong = now if abs(now.excess_mm) > _SAME_LENGTH_MM else first
                self._wrong_lengths.setdefault(wrong.number, wrong)

    def _compare_with_zero(self, zeroed: _HeldLength) -> None:
        """Vergleiche mit der Länge, bei der das Programm seinen Nullpunkt gesetzt hat.

        SAFETY: Somebody has put the tip onto the workpiece, so how long that tool is does not
        matter. But from then on the tip has to be off by just as much. With the next tool, or with
        a G49 in between, it is not.
        """
        held = self._held_length
        deeper: float | None = held.excess_mm - zeroed.excess_mm
        if held.number != zeroed.number and 0 in (held.number, zeroed.number):
            deeper = None
        if deeper is None or abs(deeper) > _SAME_LENGTH_MM:
            other = OtherZero(held.number, self.line, deeper)
            self._zeroed_otherwise.setdefault(held.number, other)

    def _note_sideways_offset(self) -> None:
        """Merke dir, wo eine Längenkorrektur die Spitze zur Seite verschiebt.

        SAFETY: „G43.1 X5“ stays in force when its program ends. The next one went 5 mm beside its
        path, and the length was right.
        """
        x, y, _ = self._tool_offset
        if self._sideways_offset is not None or not (x or y) or not any(self._placed_axes[:2]):
            return
        tool = self._tools[0]
        if max(abs(x - tool.x_mm), abs(y - tool.y_mm)) > _SAME_LENGTH_MM:
            self._sideways_offset = SidewaysOffset(self.line, x, y)

    def _note_system(self, end: Vector, *, cuts: bool) -> None:
        """Merke dir, in welchen Nullpunktsystemen das Programm fährt und fräst."""
        system = self._system
        if cuts:
            self._cuts_with_shift = True
        if system == self._nothing_new_in:
            return
        self._nothing_new_in = None  # Kommt es dorthin zurück, zählt jeder Satz wieder.
        placed, by_machine = self._placed_axes, self._text.axes_by_machine(self._sequence)
        if self._clears_for_change:
            placed, by_machine = (False, False, False), (False, False, True)
        if self._own_axes:
            x, y, z = (is_so and axis not in self._own_axes for axis, is_so in enumerate(placed))
            placed = x, y, z
        for axis in range(3):
            if by_machine[axis]:
                self._placed_in[axis] = _BY_MACHINE
            elif placed[axis]:
                self._placed_in[axis] = system
        if placed[2]:
            self._top_in[system] = max(end[2], self._top_in.get(system, end[2]))
        if cuts:
            self._note_cut(end[2])
        if not any(placed):
            return
        if system not in self._systems:
            is_chosen = self._chooses_system or system != self._first_system_in_force
            self._systems[system] = SystemUse(system, self.line, is_chosen)
        axes = self._axes_in.setdefault(system, set())
        axes.update(axis for axis in range(3) if placed[axis])
        # Ein Programm hat Millionen von Sätzen. Mehr als das hier gibt es über keines zu wissen.
        is_all = len(axes) == 3 and self._placed_in == [system] * 3
        if is_all and self._goes_deeper_in(system):
            is_all = len(self._reaches_zero_in.get(system, ())) == 3
            self._nothing_new_in = system if is_all else None

    def _stands_on_its_own(self, axes: Iterable[int]) -> None:
        """Dass diese Achsen stehen, wo sie stehen, hängt an keinem Nullpunkt mehr."""
        self._nothing_new_in = None
        for axis in axes:
            self._placed_in[axis] = _BY_MACHINE

    def _names_axis(self, axis: int) -> bool:
        """Melde, ob dieser Satz sie nennt. Ist das nicht zu sehen, vielleicht."""
        return self._block is None or self._block.has("xyz"[axis])

    def _note_shift(self, shift: Vector) -> None:
        """Merke dir, ob mit dieser Verschiebung nach dem Programm vielleicht noch jemand rechnet.

        SAFETY: Whatever a program zeroes with G92 is the zero point of this part. The next program
        does not know of it, and the operator may not know that. It does not matter where the tool
        stands, whether there was a zero point already, and whether the program tidies up: A part
        that was measured with a probe came out right, and the next program went 5 mm too deep
        (B-178, B-183). „G52 X[#5420]“ does the same. Copies of its own with G52 do not count.
        """
        block, is_new = self._block or Block(()), math.dist(shift, self._g92) > _SAME_PLACE_MM
        named = {axis for axis, letter in enumerate("xyz") if block.has(letter)}
        if block.has("g", 92.0) or (is_new and block.has("g", None)):
            zeroed = named
        elif block.has("g", 52.0):
            may_be = named if self._text.reads_places else set()
            zeroed = {axis for axis in may_be if block.number("xyz"[axis]) is None}
        elif is_new or block.has("g", 92.1, 92.2):
            zeroed, named = set(), {0, 1, 2}
            if block.has("g", 92.3):
                zeroed = self._suspended_own_axes
            elif block.has("g", 92.2):
                self._suspended_own_axes = self._own_axes
        else:
            return  # Es wählt nur ein anderes System, und LinuxCNC nennt sie noch einmal.
        self._cuts_with_shift = False
        self._own_axes = self._own_axes - named | zeroed
        self._stands_on_its_own(zeroed)
        if zeroed:
            self._own_zero = shift
            self._zeroed_axes |= zeroed

    def _lasting_shift(self) -> LastingShift | None:
        """Nenne die Verschiebung, mit der nach dem Programm vielleicht noch jemand rechnet.

        SAFETY: Also one at its end under which it does not cut any more. „G52 X60“ and „G0 Z20“
        after the first part are meant for the second one (B-184).
        """
        # Wo der Taster etwas berührt, weiß erst die Maschine.
        is_known = self._probing_line is None
        if not self._cuts_with_shift and math.hypot(*self._g92) > _SAME_PLACE_MM:
            return LastingShift(shift=self._g92 if is_known else None)
        if self._own_zero is not None:
            axes = tuple(sorted(self._zeroed_axes))
            return LastingShift(axes, self._own_zero if is_known else None)
        return None

    def _note_cut(self, height: float) -> None:
        """Hier fräst es vielleicht. Merke dir, in welchem System das Werkzeug an seine Stelle kam.

        SAFETY: Only if that is one and the same in all axes, and the height is not one of the
        machine. A program for G55 that goes back to the corner of G54 at its end, high above the
        part, has cut nothing there (B-167).
        """
        systems = {place for place in self._placed_in if place not in (None, _BY_MACHINE)}
        if len(systems) != 1:
            return
        (system,) = systems
        axes = [axis for axis in range(3) if self._placed_in[axis] == system]
        self._feeds_in.setdefault(system, set()).update(axes)
        if self._placed_in[2] != system:
            return  # So hoch steht das Werkzeug seit dem Start, oder die Höhe ist von der Maschine.
        self._deepest_in[system] = min(height, self._deepest_in.get(system, height))
        if height - self._wcs[2] - self._g92[2] <= _SAME_PLACE_MM:
            self._reaches_zero_in.setdefault(system, set()).update(axes)

    def _goes_deeper_in(self, system: int) -> bool:
        """Melde, ob es dort im Vorschub tiefer kommt, als es dort schon einmal stand.

        SAFETY: A feed alone is no cut. „G1 Z20“ brings the tool down to a height above the part,
        and many a program parks that way.
        """
        deepest = self._deepest_in.get(system, math.inf)
        return deepest < self._top_in.get(system, -math.inf) - _SAME_PLACE_MM

    def _systems_used(self) -> tuple[SystemUse, ...]:
        """Nenne die Systeme, in denen es fährt, der Reihe nach, und ob es dort auch fräst.

        SAFETY: For sure it cuts where it comes down to its own zero, which lies on top of most
        parts. „G0 Z18“ and then „G1 Z12“ is an approach in two steps, but it would count as a cut
        (B-175). Only where no system comes that far, deeper is enough, and where none goes deeper,
        any feed: It will cut somewhere. Except in an axis that the program zeroes itself, there it
        cuts from a zero of its own.

        SAFETY: And it has cut only with the axes that stand at a place of this system meanwhile.
        „G0 Z10“ in G54 is an approach, if it then zeroes Z itself. That made a height count as seen
        that somebody had moved by 5 mm (B-185).
        """
        deeper = {system for system in self._systems if self._goes_deeper_in(system)}
        at_zero = {s: axes for s, axes in self._reaches_zero_in.items() if s in deeper}
        others = {s: axes - self._zeroed_axes for s, axes in self._feeds_in.items()}
        cut = at_zero or {s: axes for s, axes in others.items() if s in deeper or not deeper}
        uses = []
        for use in self._systems.values():
            axes, with_these = self._axes_in[use.system], cut.get(use.system, set())
            not_cut = tuple(sorted(axes - with_these)) if with_these else ()
            axes_used = tuple(sorted(axes))
            uses.append(replace(use, axes=axes_used, cuts=bool(with_these), not_cut=not_cut))
        return tuple(uses)

    def _stretch(self, tip: Vector) -> None:
        """Merke dir, wie weit die Achsen kommen."""
        for axis in range(3):
            self._reach(axis, tip[axis] + self._tool_offset[axis])

    def _stretch_arc(self, arc: Arc) -> None:
        """Rechne den äußersten Punkt des Bogens je Achse genau aus.

        SAFETY: LinuxCNC checks only the end point of an arc before it moves. An arc that bulges
        over the travel limit is stopped behind the limit, 2 mm in our measurement (B-74).
        """
        for axis in range(3):
            for turned in arc.turning_points(axis):
                self._reach(axis, arc.at(turned)[axis] + self._tool_offset[axis])

    def _reach(self, axis: int, position: float) -> None:
        if position < self._lowest[axis]:
            self._lowest[axis], self._lowest_lines[axis] = position, self.line
        if position > self._highest[axis]:
            self._highest[axis], self._highest_lines[axis] = position, self.line

    def _check_limits(self, points: int) -> None:
        if len(self.points) // 3 + points > self._limits.points:
            text = f"{self._limits.points:,}".replace(",", ".")
            raise PreviewError(_TOO_MANY.format(points=text), reason="preview_limit")
        if self._clock() >= self._deadline:
            raise self._too_long()

    def _too_long(self) -> PreviewError:
        text = _TOO_LONG.format(seconds=self._limits.seconds)
        return PreviewError(text, reason="preview_limit")

    # ---- Umrechnen ---------------------------------------------------------------------------

    def _machine_position(self, position: Vector) -> Vector:
        """Rechne Programmkoordinaten um in die Lage der Werkzeugspitze auf der Maschine."""
        g92, wcs = self._g92, self._wcs
        x, y = position[0] + g92[0], position[1] + g92[1]
        return (
            x * self._cosine - y * self._sine + wcs[0],
            x * self._sine + y * self._cosine + wcs[1],
            position[2] + g92[2] + wcs[2],
        )

    def _program_position(self, position: Vector) -> Vector:
        """Rechne zurück in Programmkoordinaten."""
        g92, wcs = self._g92, self._wcs
        x, y = position[0] - wcs[0], position[1] - wcs[1]
        return (
            x * self._cosine + y * self._sine - g92[0],
            -x * self._sine + y * self._cosine - g92[1],
            position[2] - wcs[2] - g92[2],
        )

    def _turned(self, vector: list[float]) -> Vector:
        x, y, z = vector
        return (x * self._cosine - y * self._sine, x * self._sine + y * self._cosine, z)

    # ---- Geschwindigkeit ---------------------------------------------------------------------

    def _allowed(self, direction: Vector) -> tuple[float, float]:
        """Nenne Geschwindigkeit und Beschleunigung, die alle Achsen in dieser Richtung schaffen.

        ``direction`` nennt je Achse ihren Anteil an der Fahrt.
        """
        speed = acceleration = float("inf")
        limits = zip(
            direction,
            self._dynamics.velocities_mm_s,
            self._dynamics.accelerations_mm_s2,
            strict=True,
        )
        for part, axis_speed, axis_acceleration in limits:
            share = abs(part)
            if share > _NOWHERE_MM:
                speed = min(speed, axis_speed / share)
                acceleration = min(acceleration, axis_acceleration / share)
        return speed, acceleration

    def _end_line(self, state: Any) -> None:
        """Schließe die laufende Zeile ab. ``state`` gilt nach ihr."""
        if not self._untimed:
            return
        self._notice_lost_move()
        following = int(state.sequence_number)
        self._spindle.end_line(self.line, state.spindle, state.speed, following=following)
        if state.spindle in _TURNS:
            self._note_turning()  # Auch M72 und M73 schalten sie ein.
        self._time_moves(state)

    def _notice_lost_move(self) -> None:
        """Bemerke einen Vorschub, den LinuxCNC auslässt.

        SAFETY: LinuxCNC holds a feed move back until the next one. After a tool change, and after
        M66, it asks where the machine stands and forgets what is waiting. „T5 M6 G1 Z-5“ stayed at
        Z-30, and the next rapid went through the workpiece (B-86).
        """
        last = self._untimed[-1] if self._untimed else None
        if self._asks_after == self._sequence and last is not None and last[1] is not None:
            self._refuse("lost_move")

    def _time_moves(self, state: Any) -> None:
        """Gib die Bewegungen einer Zeile an die Uhr. ``state`` gilt, nachdem sie zu Ende ist."""
        if state.path_mode in _EXACT_PATH_MODES or state.motion_mode in _CANNED_CYCLES:
            corner = "exact"
        else:
            corner = "free" if self._cuts_corners else "tolerance"
            if self._cuts_corners and self._rounding_line is None:
                self._rounding_line = self._cuts_corners_since
        by_the_turn = state.feed_mode == _FEED_PER_REVOLUTION
        if by_the_turn or state.motion_mode in _THREAD_MODES or self._names(*_THREADS, 95.0):
            self._notice_synchronized()
        for item in self._untimed:
            if item is None:
                self._stopwatch.stand()
                continue
            move, feed, is_pitch = item
            if feed is not None:
                feed_mm_min = feed * abs(state.speed) if by_the_turn or is_pitch else feed
                # Ohne Vorschub lehnt LinuxCNC die Bewegung ab. Hier geht es nur um die Dauer.
                if feed_mm_min > 0:
                    move.speed_mm_s = min(move.speed_mm_s, feed_mm_min / 60.0)
            move.corner = corner  # type: ignore[assignment]
            self._stopwatch.add(move)
        self._untimed.clear()


def _first(lines: Mapping[int, float]) -> SlantingMove | None:
    """Fasse die Zeilen mit einer schrägen Fahrt zusammen."""
    for line, sideways in lines.items():
        return SlantingMove(line, sideways, len(lines) - 1)
    return None


def _may_cut(start: Vector, end: Vector) -> bool:
    """Melde, ob ein Weg im Vorschub fräsen kann. Gerade nach oben zieht es das Werkzeug heraus."""
    return end[2] < start[2] - _SAME_PLACE_MM or math.dist(start[:2], end[:2]) > _SAME_PLACE_MM


def _unit(start: Vector, end: Vector) -> Vector:
    length = math.dist(start, end)
    if length < _NOWHERE_MM:
        return (1.0, 0.0, 0.0)
    return (
        (end[0] - start[0]) / length,
        (end[1] - start[1]) / length,
        (end[2] - start[2]) / length,
    )
