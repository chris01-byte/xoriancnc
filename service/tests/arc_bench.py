"""Prüfstand für Bögen: Was zeichnet die Vorschau auf, und was macht der Bahnplaner daraus?"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, Final

from core.preview.job import Unsupported
from core.preview.program_text import ProgramText
from tests.planner_double import plan_arc
from tests.recorder_rig import arc_to, begin_line, inches, make_recorder

PLANES = {17: (0, 1, 2), 18: (2, 0, 1), 19: (1, 2, 0)}
Point = tuple[float, float]
Chain = list[tuple[Point, Point, int]]
"""Ende, Mitte und Drehsinn jedes Bogens. Der letzte ist ein voller Kreis."""

LOST: Final[dict[str, tuple[Chain, dict[str, Any]]]] = {
    "back again": (
        [((-5.406, -4.896), (-2.703, -2.448), 1), ((-5.406, -4.896), (-3.907, -3.538), -1)],
        {},
    ),
    "after two halves in a rotated system": (
        [
            ((-11.7, 0.0), (-5.85, 0.0), 1),
            ((0.0, 0.0), (-5.85, 0.0), 1),
            ((0.0, 0.0), (-5.85, 0.0), 1),
        ],
        {"turned": -27.0},
    ),
    "standing upright in a rotated system": (
        [
            ((-20.54, 0.0), (-10.27, 0.0), 1),
            ((0.0, 0.0), (-10.27, 0.0), 1),
            ((0.0, 0.0), (-10.27, 0.0), 1),
        ],
        {"turned": 27.5, "plane": 19},
    ),
    "the second of two circles": (
        [
            ((-4.384, 4.526), (-2.192, 2.263), 1),
            ((-4.384, 4.526), (-2.192, 2.263), 1),
            ((-4.384, 4.526), (-2.192, 2.263), 1),
        ],
        {},
    ),
    "after not quite 180 degrees": (
        [((-1.076, -105.199), (-0.538, -52.599), 1), ((-1.076, -105.199), (-0.974, -95.2), 1)],
        {},
    ),
    "after a half that began a trifle off": (
        [
            ((6.264, 12.436), (3.132, 6.218), 1),
            ((133.276, -7.606), (69.77, 2.415), 1),
            ((133.276, -7.606), (69.77, 2.415), 1),
        ],
        {},
    ),
    "a small one after a large one": (
        [
            ((-208.302, 0.428), (-104.151, 0.214), 1),
            ((-205.589, 0.422), (-206.946, 0.425), 1),
            ((-205.589, 0.422), (-206.945, 0.425), 1),
        ],
        {},
    ),
    "after a flat spiral": (
        [((-0.006, 0.008), (-40.163, 53.724), 1), ((-0.006, 0.008), (-40.169, 53.732), 1)],
        {},
    ),
    "after a spiral that ends on the ray it began on": (
        [((0.0084, 0.0112), (21.0, 28.0), 1), ((0.0084, 0.0112), (21.008, 28.011), 1)],
        {},
    ),
    "one that ends a little further out": (
        [((-5.406, -4.896), (-2.703, -2.448), 1), ((-5.405, -4.896), (-0.406, -4.896), -1)],
        {},
    ),
    "after a tiny half": (
        [
            ((0.822, 13.218), (0.411, 6.609), 1),
            ((0.81, 13.028), (0.816, 13.123), 1),
            ((0.81, 13.028), (-1.283, -20.117), 1),
        ],
        {},
    ),
}
"""Zu jeder Ursache ein Beispiel. Alle Zahlen könnten aus einem CAM kommen."""


class ArcBench:
    """Zeichnet einen Weg auf und rechnet ihn daneben so, wie die Maschine es täte.

    Punkte und Mitten zählen in der Ebene. ``zoom`` ist die Einheit des Programms in mm.
    """

    def __init__(self, turned: float = 0.0, plane: int = 17, zoom: float = 1.0) -> None:
        self.recorder = make_recorder(text=ProgramText(b"G33.1 K1\n" * 20))
        self.line = 1
        self._cosine, self._sine = math.cos(math.radians(turned)), math.sin(math.radians(turned))
        self._zoom = zoom
        self._first, self._second, self._normal = PLANES[plane]
        self.recorder.set_g5x_offset(1, *inches(151.234, 142.567, -40.0), *(0.0,) * 6)
        self.recorder.set_xy_rotation(turned)
        self.recorder.set_plane({17: 1, 19: 2, 18: 3}[plane])
        self.at: Point = (0.0, 0.0)
        self._planner = (0.0, 0.0, 0.0)
        self.line_to(0.0, 0.0)

    @property
    def reported(self) -> bool:
        """Melde, ob die Vorschau einen Kreis gefunden hat, auf den kein Verlass ist."""
        found = self.recorder.unsupported
        assert found is None or found == Unsupported("lost_circle", self.line)
        return found is not None

    def line_to(self, first: float, second: float) -> None:
        self._next_line()
        self.at = (first, second)
        place = self._machine(self.at)
        if max(abs(new - old) for new, old in zip(place, self._planner, strict=True)) >= 1e-7:
            self._planner = place  # Kürzere Wege schickt LinuxCNC nicht an den Planer.
        point = self._program(self.at)
        self.recorder.straight_feed(*inches(*(value * self._zoom for value in point)), *(0.0,) * 6)

    def arc(self, end: Point, center: Point, direction: int) -> bool:
        """Fahre einen Bogen und melde, ob die Maschine ihn so fährt wie programmiert."""
        self._next_line()
        normal = self._turned(self._program((0.0, 0.0), 1.0 * direction))
        ends, middle = self._machine(end), self._machine(center)
        wanted = plan_arc(self._machine(self.at), ends, middle, normal)
        driven = plan_arc(self._planner, ends, middle, normal)
        scaled = [value * self._zoom for value in (*end, *center)]
        arc_to(self.recorder, (*scaled[:2], 0.0), scaled[2:], direction)
        self.at, self._planner = end, driven.end
        return abs(driven.angle - wanted.angle) < 1.0

    def tap(self) -> None:
        """Schneide hier ein Gewinde. Das Ende davon merkt sich der Planer nicht."""
        self._next_line()
        x, y, z = self._program(self.at)
        self.recorder.rigid_tap(*inches(x * self._zoom, y * self._zoom, z * self._zoom - 5.0))

    def _next_line(self) -> None:
        self.line += 1
        begin_line(self.recorder, self.line)

    def _program(self, point: Point, normal: float = 0.0) -> tuple[float, float, float]:
        values = [0.0, 0.0, 0.0]
        values[self._first], values[self._second], values[self._normal] = *point, normal
        return values[0], values[1], values[2]

    def _turned(self, vector: Sequence[float]) -> tuple[float, float, float]:
        x, y, z = vector
        return x * self._cosine - y * self._sine, x * self._sine + y * self._cosine, z

    def _machine(self, point: Point) -> tuple[float, float, float]:
        x, y, z = self._turned([value * self._zoom for value in self._program(point)])
        return x + 151.234, y + 142.567, z - 40.0
