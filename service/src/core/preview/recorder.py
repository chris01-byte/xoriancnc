"""Zeichnet auf, welche Bewegungen der LinuxCNC-Interpreter ausgibt.

Der Interpreter ruft die öffentlichen Methoden von :class:`Recorder` selbst auf, mit Längen in
Zoll. Namen und Reihenfolge der Argumente legt LinuxCNC fest (``gcodemodule.cc``).
"""

from __future__ import annotations

import math
import time
from array import array
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import wraps
from typing import Any, Final, Literal

from core.preview.job import (
    Dynamics,
    Extent,
    Seconds,
    StartState,
    Summary,
    UsedTool,
    Vector,
    WrongLength,
)
from core.preview.timing import Corner, Move, Stopwatch
from core.state_machine import SKIPS_OPTIONAL_BLOCKS
from core.tool_data import ToolData

_MM: Final = 25.4
_NOWHERE_MM: Final = 1e-6
"""Kürzere Wege sind Rundung."""
_SAME_LENGTH_MM: Final = 0.01

# So zählt LinuxCNC die aktiven G-Codes, in Zehnteln.
_EXACT_PATH_MODES: Final = frozenset({610, 611})
_CANNED_CYCLES: Final = frozenset({730, 810, 820, 830, 840, 850, 860, 870, 880, 890})
_FEED_PER_REVOLUTION: Final = 950
# Achsen der Bogenebene und die senkrecht dazu, nach der Zählung von LinuxCNC.
_PLANES: Final[Mapping[int, tuple[int, int, int]]] = {1: (0, 1, 2), 2: (1, 2, 0), 3: (2, 0, 1)}

_NO_TOOL: Final = (-1, *((0.0,) * 12), 0)
_TOO_LONG: Final = (
    "Die Vorschau wurde nach {seconds:.0f} s abgebrochen. Das Programm ist endlos oder sehr groß."
)
_TOO_MANY: Final = (
    "Die Vorschau hat mehr als {points} Punkte. Das Programm ist endlos oder sehr groß."
)


@dataclass(frozen=True)
class Limits:
    """Wann die Aufzeichnung aufgibt."""

    seconds: float = 15.0
    points: int = 2_000_000


class LimitReached(Exception):  # noqa: N818 - kein Fehler des Programms
    """Eine Grenze ist erreicht. Der Text geht an den Bediener."""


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
        *,
        rounds_corners: bool,
        cancels_compensation: Callable[[int], bool] = lambda _line: False,
        limits: Limits | None = None,
        clock: Callable[[], float] = time.monotonic,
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
        self._rounds_corners = rounds_corners
        self._cancels_compensation = cancels_compensation
        self._limits = limits or Limits()
        self._clock = clock
        self._deadline = clock() + self._limits.seconds
        self._stopwatch = Stopwatch()

        self.line = 1
        """Zeile, die der Interpreter gerade liest."""
        self._state: Any = None
        self._plane = _PLANES[1]
        self._feed_mm_min = 0.0
        self._cosine, self._sine = 1.0, 0.0
        self._wcs: Vector = (0.0, 0.0, 0.0)
        self._g92: Vector = (0.0, 0.0, 0.0)
        self._tool_offset: Vector = (0.0, 0.0, 0.0)
        self._compensated = any(start.tool_offset_mm)
        self._tip: Vector = (0.0, 0.0, 0.0)
        self._begun = False

        self._lowest = list(start.position_mm)
        self._highest = list(start.position_mm)
        self._lowest_lines: list[int | None] = [None, None, None]
        self._highest_lines: list[int | None] = [None, None, None]
        self._used: dict[int, UsedTool] = {}
        self._without_length: dict[int, UsedTool] = {}
        self._wrong_lengths: dict[int, WrongLength] = {}
        self._first_length: WrongLength | None = None
        """Mit welcher Länge das erste Werkzeug arbeitet, ob richtig oder falsch."""
        self._noted: Literal["rapid", "feed"] | None = None
        """Bis zu dieser Bewegungsart ist das jetzige Werkzeug samt Länge vermerkt."""
        self._probing_line: int | None = None
        self._early_dwell_seconds = 0.0
        """Verweilen, bevor sich das erste Mal etwas bewegt."""

    def finish(self, missing_tools: Iterable[UsedTool] = ()) -> Summary:
        """Schließe die Aufzeichnung ab und fasse zusammen. Die Dauer steht danach in den Pfaden."""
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
            missing_tools=tuple(missing_tools),
            without_length=tuple(self._without_length.values()),
            wrong_lengths=tuple(self._wrong_lengths.values()),
            probing_line=self._probing_line,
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
        self.failure = LimitReached(_TOO_LONG.format(seconds=self._limits.seconds))
        return True

    # ---- Zustand -----------------------------------------------------------------------------

    def next_line(self, state: Any) -> None:
        """Eine neue Zeile beginnt. ``state`` nennt die Betriebsarten nach der vorigen."""
        self._state = state
        self.line = max(1, int(state.sequence_number))

    def set_g5x_offset(self, _index: int, x: float, y: float, z: float, *_: float) -> None:
        """Ein Nullpunktsystem gilt."""
        self._wcs = (x * _MM, y * _MM, z * _MM)

    def set_g92_offset(self, x: float, y: float, z: float, *_: float) -> None:
        """Eine Verschiebung durch G92 gilt."""
        self._g92 = (x * _MM, y * _MM, z * _MM)

    def set_xy_rotation(self, degrees: float) -> None:
        """Das Nullpunktsystem ist um Z gedreht."""
        self._cosine, self._sine = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))

    def tool_offset(self, x: float, y: float, z: float, *_: float) -> None:
        """Eine andere Längenkorrektur gilt. Die Achsen stehen, nur die Spitze ist woanders."""
        offset = (x * _MM, y * _MM, z * _MM)
        if self._begun:
            # SAFETY: With a tool of length 0 LinuxCNC calls G43 „G49“. That is the very case the
            # operator has to be warned of, so only the line itself can tell.
            self._compensated = any(offset) or not self._cancels_compensation(self.line)
        tip, old = self._tip, self._tool_offset
        self._tip = tuple(  # type: ignore[assignment]
            t + before - after for t, before, after in zip(tip, old, offset, strict=True)
        )
        self._tool_offset = offset
        self._noted = None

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
        self._stopwatch.stand()
        tool = self._tools.get(index, ToolData(0, 0.0, 0.0)) if index else ToolData(0, 0.0, 0.0)
        self._tools[0] = tool
        self._noted = None
        if tool.number > 0:
            self._used.setdefault(tool.number, UsedTool(tool.number, self.line))

    def dwell(self, seconds: float) -> None:
        """Die Maschine verweilt."""
        self._stopwatch.stand()
        if self.paths:
            self.paths[-1].dwell_seconds += max(0.0, seconds)
        else:
            self._early_dwell_seconds += max(0.0, seconds)

    def comment(self, _text: str) -> None:
        """Kommentare bewegen nichts."""

    def message(self, _text: str) -> None:
        """Meldungen bewegen nichts."""

    def user_defined_function(self, _number: int, _p: float, _q: float) -> None:
        """Eigene M-Befehle bewegen nichts."""

    # ---- Bewegungen --------------------------------------------------------------------------

    @_remembering
    def straight_traverse(self, x: float, y: float, z: float, *_: float) -> None:
        """Eilgang."""
        end = self._machine_position((x * _MM, y * _MM, z * _MM))
        if not self._begun:
            # Die erste Bewegung kommt noch nicht aus dem Programm. Sie stellt nur die Lage her.
            self._begun, self._tip = True, end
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
        self._straight("feed", self._machine_position((x * _MM, y * _MM, z * _MM)))

    @_remembering
    def rigid_tap(self, x: float, y: float, z: float) -> None:
        """Gewinde hinein und wieder heraus."""
        start, end = self._tip, self._machine_position((x * _MM, y * _MM, z * _MM))
        self._straight("feed", end)
        self._straight("feed", start)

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
        radius = math.hypot(*reach)
        begin = math.atan2(reach[1], reach[0])
        sweep = _sweep(
            begin, reach, (end[first] - center[first], end[second] - center[second]), turns
        )

        # In Maschinenkoordinaten: P(w) = middle + u·cos(w) + v·sin(w) + rise·(w - begin)
        u, v, rise = [0.0] * 3, [0.0] * 3, [0.0] * 3
        u[first], v[second] = radius, radius
        rise[normal] = (end[normal] - start[normal]) / sweep if sweep else 0.0
        middle = self._machine_position((center[0], center[1], center[2]))
        u, v, rise = (list(self._turned(vector)) for vector in (u, v, rise))
        self._stretch_arc(middle, u, v, rise, begin, sweep)

        steps = _arc_steps(radius, abs(sweep), self._max_deviation_mm)
        self._check_limits(steps)
        points: list[Vector] = []
        for step in range(1, steps):
            turned = sweep * step / steps
            cosine, sine = math.cos(begin + turned), math.sin(begin + turned)
            points.append(
                (
                    middle[0] + u[0] * cosine + v[0] * sine + rise[0] * turned,
                    middle[1] + u[1] * cosine + v[1] * sine + rise[1] * turned,
                    middle[2] + u[2] * cosine + v[2] * sine + rise[2] * turned,
                )
            )
        points.append(self._machine_position((end[0], end[1], end[2])))
        height = end[normal] - start[normal]
        length = math.hypot(radius * sweep, height)
        # Im Bogen kommt jede Achse der Ebene einmal in die Fahrtrichtung.
        shares = [1.0, 1.0, 1.0]
        shares[normal] = abs(height) / length if length > _NOWHERE_MM else 0.0
        self._curve(points, length, radius, (shares[0], shares[1], shares[2]))

    # ---- Aufzeichnen -------------------------------------------------------------------------

    def _straight(self, motion: Literal["rapid", "feed"], end: Vector) -> None:
        start = self._tip
        direction = (end[0] - start[0], end[1] - start[1], end[2] - start[2])
        length = math.sqrt(
            direction[0] * direction[0] + direction[1] * direction[1] + direction[2] * direction[2]
        )
        if length < _NOWHERE_MM:
            return
        self._check_limits(1)
        path = self._path(motion)
        self.points.extend(end)
        path.length_mm += length
        self._tip = end
        self._stretch(end)
        unit = (direction[0] / length, direction[1] / length, direction[2] / length)
        speed, acceleration = self._allowed(unit)
        if motion == "feed":
            speed = min(speed, self._feed_mm_s())
        self._stopwatch.add(
            Move(length, speed, acceleration, unit, unit, self._corner(), path.charge)
        )

    def _curve(self, points: list[Vector], length: float, radius: float, shares: Vector) -> None:
        if length < _NOWHERE_MM:
            return
        start = self._tip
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
        speed = min(speed, self._feed_mm_s(), math.sqrt(acceleration * max(radius, _NOWHERE_MM)))
        self._stopwatch.add(
            Move(length, speed, acceleration, first, last, self._corner(), path.charge)
        )

    def _path(self, motion: Literal["rapid", "feed"]) -> Path:
        """Setze den letzten Pfad fort oder beginne einen neuen am jetzigen Ort."""
        tool, last = max(0, self._tools[0].number), self.paths[-1] if self.paths else None
        if self._noted != motion and self._noted != "feed":
            self._note_tool(works=motion == "feed")
            self._noted = motion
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

    def _note_tool(self, *, works: bool) -> None:
        """Merke dir, mit welchem Werkzeug und welcher Länge das Programm ab hier fährt."""
        tool, offset = self._tools[0], self._tool_offset[2]
        used = UsedTool(max(0, tool.number), self.line)
        if used.number > 0:
            self._used.setdefault(used.number, used)
        if self._compensated and offset == 0:
            self._without_length.setdefault(used.number, used)
        if works and (tool.length_mm > 0 or offset != 0):
            # SAFETY: With a single tool and no G43 the zero point is set with that tool, its length
            # does not matter. But the tips of all tools have to be off by the same amount. If not,
            # a G43 is missing after the change, and the longer tool plunges by the difference. An
            # active offset has to be that of the tool in any case, T5 with G43 H7 is wrong alone.
            # Rapids do not count: Many programs approach first and compensate after that.
            now = WrongLength(used.number, self.line, offset, tool.length_mm)
            first = self._first_length = self._first_length or now
            differs = abs(now.excess_mm - first.excess_mm) > _SAME_LENGTH_MM
            if differs or (offset != 0 and abs(now.excess_mm) > _SAME_LENGTH_MM):
                wrong = now if abs(now.excess_mm) > _SAME_LENGTH_MM else first
                self._wrong_lengths.setdefault(wrong.number, wrong)

    def _stretch(self, tip: Vector) -> None:
        """Merke dir, wie weit die Achsen kommen."""
        for axis in range(3):
            self._reach(axis, tip[axis] + self._tool_offset[axis])

    def _stretch_arc(
        self,
        middle: Vector,
        u: list[float],
        v: list[float],
        rise: list[float],
        begin: float,
        sweep: float,
    ) -> None:
        """Rechne den äußersten Punkt des Bogens je Achse genau aus.

        SAFETY: LinuxCNC checks only the end point of an arc before it moves. An arc that bulges
        over the travel limit is stopped behind the limit, 2 mm in our measurement (B-74).
        """
        low, high = min(begin, begin + sweep), max(begin, begin + sweep)
        for axis in range(3):
            amplitude = math.hypot(u[axis], v[axis])
            if amplitude < _NOWHERE_MM:
                continue
            top = math.atan2(v[axis], u[axis])
            offset = middle[axis] + self._tool_offset[axis]
            # Steigt die Achse zugleich an, liegt der äußerste Punkt höchstens so weit draußen.
            climb = rise[axis] * sweep
            if _passes(top, low, high):
                self._reach(axis, offset + amplitude + max(0.0, climb))
            if _passes(top + math.pi, low, high):
                self._reach(axis, offset - amplitude + min(0.0, climb))

    def _reach(self, axis: int, position: float) -> None:
        if position < self._lowest[axis]:
            self._lowest[axis], self._lowest_lines[axis] = position, self.line
        if position > self._highest[axis]:
            self._highest[axis], self._highest_lines[axis] = position, self.line

    def _check_limits(self, points: int) -> None:
        if len(self.points) // 3 + points > self._limits.points:
            text = f"{self._limits.points:,}".replace(",", ".")
            self.failure = LimitReached(_TOO_MANY.format(points=text))
        elif self._clock() >= self._deadline:
            self.failure = LimitReached(_TOO_LONG.format(seconds=self._limits.seconds))
        if self.failure is not None:
            raise self.failure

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

    def _feed_mm_s(self) -> float:
        feed = self._feed_mm_min
        if self._state.feed_mode == _FEED_PER_REVOLUTION:
            feed *= abs(self._state.speed)
        # Ohne Vorschub lehnt LinuxCNC die Bewegung ab. Hier geht es nur um die Dauer.
        return max(feed / 60.0, _NOWHERE_MM)

    def _corner(self) -> Corner:
        state = self._state
        if state.path_mode in _EXACT_PATH_MODES or state.motion_mode in _CANNED_CYCLES:
            return "exact"
        return "free" if self._rounds_corners else "tolerance"


def _sweep(begin: float, start: tuple[float, float], end: tuple[float, float], turns: int) -> float:
    """Bestimme den überstrichenen Winkel. Enden, die zusammenfallen, sind ein voller Kreis."""
    turn = -2 * math.pi if turns < 0 else 2 * math.pi
    more = turn * (max(abs(turns), 1) - 1)
    if math.dist(start, end) < _NOWHERE_MM:
        return turn + more
    angle = math.atan2(end[1], end[0]) - begin
    if angle * turn < 0:
        angle += turn
    return angle + more


def _arc_steps(radius: float, sweep: float, max_deviation: float) -> int:
    """So viele Sehnen braucht der Bogen, um höchstens ``max_deviation`` abzuweichen."""
    if radius <= max_deviation:
        return max(3, math.ceil(sweep / math.pi * 2))
    return max(3, math.ceil(sweep / (2 * math.acos(1 - max_deviation / radius))))


def _passes(angle: float, low: float, high: float) -> bool:
    """Melde, ob ein Bogen von ``low`` bis ``high`` diese Richtung überstreicht."""
    turn = 2 * math.pi
    return angle + math.ceil((low - angle) / turn) * turn <= high


def _unit(start: Vector, end: Vector) -> Vector:
    length = math.dist(start, end)
    if length < _NOWHERE_MM:
        return (1.0, 0.0, 0.0)
    return (
        (end[0] - start[0]) / length,
        (end[1] - start[1]) / length,
        (end[2] - start[2]) / length,
    )
