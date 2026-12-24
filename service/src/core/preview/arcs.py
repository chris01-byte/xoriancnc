"""Kreisbögen: ihre Gestalt und was der Bahnplaner von LinuxCNC aus ihnen macht.

Der Planer rechnet jeden Bogen aus Anfang, Ende und Mitte neu (``pmCircleInit``). Ob das ein voller
Kreis ist oder gar kein Weg, entscheidet er an wenigen Nanometern.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Final

from core.preview.job import Vector

TURN: Final = 2 * math.pi
_NOWHERE_MM: Final = 1e-6

_FULL_CIRCLE: Final = 1e-8
"""So nahe beieinander sind für den Planer Anfang und Ende eines vollen Kreises."""

# Er bestimmt den Winkel eines Bogens über den Arkuskosinus. Der ist nahe 0, 180 und 360 Grad nur
# auf 4e-8 rad genau, sonst fast so genau wie jede andere Rechnung.
_WORST_ANGLE: Final = 5e-8
_LAST_DIGIT: Final = 1e-15
# So wenig entscheidet noch nichts, denn es bleibt unter der Grenze für volle Kreise.
_HARMLESS: Final = _FULL_CIRCLE / 2
_ROUNDING_MM: Final = 1e-9


@dataclass(frozen=True, slots=True)
class Arc:
    """Ein Bogen in Maschinenkoordinaten, auch als Schraube oder flache Spirale.

    ``P(w) = middle + r(w)·(u·cos(w) + v·sin(w)) + rise·(w - begin)``, ``r`` wächst gleichmäßig.
    """

    middle: Vector
    u: Vector
    v: Vector
    rise: Vector
    """Weg senkrecht zum Bogen je Radiant."""
    begin: float
    sweep: float
    radius: float
    growth: float
    """Um so viel wächst der Halbmesser je Radiant."""

    def at(self, turned: float) -> Vector:
        """Nenne den Punkt nach diesem Winkel."""
        radius, angle = self.radius + self.growth * turned, self.begin + turned
        cosine, sine = radius * math.cos(angle), radius * math.sin(angle)
        m, u, v, rise = self.middle, self.u, self.v, self.rise
        return (
            m[0] + u[0] * cosine + v[0] * sine + rise[0] * turned,
            m[1] + u[1] * cosine + v[1] * sine + rise[1] * turned,
            m[2] + u[2] * cosine + v[2] * sine + rise[2] * turned,
        )

    def outward(self, turned: float) -> Vector:
        """Nenne die Richtung von der Mitte zum Punkt nach diesem Winkel."""
        cosine, sine = math.cos(self.begin + turned), math.sin(self.begin + turned)
        return (
            self.u[0] * cosine + self.v[0] * sine,
            self.u[1] * cosine + self.v[1] * sine,
            self.u[2] * cosine + self.v[2] * sine,
        )

    def heading(self, turned: float) -> Vector:
        """Nenne die Fahrtrichtung in der Ebene des Bogens nach diesem Winkel."""
        return self.outward(turned + math.copysign(TURN / 4, self.sweep))

    def turning_points(self, axis: int) -> Iterator[float]:
        """Nenne die Winkel, bei denen diese Achse umkehrt.

        Von vielen Umdrehungen zählen nur die erste und die letzte: Dazwischen wandern die
        Umkehrpunkte gleichmäßig in eine Richtung.
        """
        amplitude = math.hypot(self.u[axis], self.v[axis])
        radius = min(self.radius, self.radius + self.growth * self.sweep) * amplitude
        rise = self.rise[axis]
        if radius < _NOWHERE_MM or abs(rise) >= radius:
            return  # Sie steht, oder sie wird nur schneller und langsamer.
        top = math.atan2(self.v[axis], self.u[axis]) - self.begin
        low, high = min(0.0, self.sweep), max(0.0, self.sweep)
        growth = self.growth * amplitude
        # Steigung und Wachstum schieben den höchsten und den tiefsten Punkt ein wenig weiter.
        highest = top + math.asin(max(-1.0, min(1.0, (rise + growth) / radius)))
        lowest = top + math.pi - math.asin(max(-1.0, min(1.0, (rise - growth) / radius)))
        for angle in (highest, lowest):
            begin = angle + math.ceil((low - angle) / TURN) * TURN
            if begin <= high:
                yield begin
                yield begin + math.floor((high - begin) / TURN) * TURN


class PlannedEnd:
    """Verfolgt, wie weit der Planer neben dem Ende des letzten Wegs liegen kann.

    Dort beginnt für ihn der nächste. Ist das ein voller Kreis, liegen Anfang und Ende dann nicht
    mehr am selben Ort, und je nachdem auf welcher Seite, fährt er ihn oder nur das winzige Stück
    dazwischen (B-92).
    """

    def __init__(self) -> None:
        self._miss_mm = 0.0
        self._beyond = False
        """Es liegt sicher in Fahrtrichtung dahinter."""
        self._heading: Vector = (0.0, 0.0, 0.0)

    def follow_straight(self) -> None:
        """Eine Gerade endet genau dort, wo sie soll."""
        self._miss_mm = 0.0

    def follow_arc(self, arc: Arc, gap_mm: float) -> bool:
        """Nimm den nächsten Bogen auf und melde, ob der Planer ihn fährt wie programmiert.

        ``gap_mm`` ist der Abstand von Anfang und Ende in der Ebene. Verglichen mit dem Quelltext
        des Planers an 40 Millionen vollen Kreisen in zufälligen Ketten.
        """
        radius, miss = max(arc.radius, _NOWHERE_MM), self._miss_mm
        closed = gap_mm < _ROUNDING_MM
        driven = (
            min(miss, miss * radius) <= _HARMLESS
            or gap_mm >= _ROUNDING_MM + 2 * miss
            or (closed and self._beyond and _dot(arc.heading(0.0), self._heading) > -1e-6)
        )

        turned = math.fmod(abs(arc.sweep), TURN)
        # So weit liegt das Ende neben der Geraden durch Anfang und Mitte.
        aside = abs(math.sin(turned)) * radius
        is_half = math.cos(turned) < 0 and (aside + miss) * max(radius, 1.0) < _HARMLESS
        self._beyond = False
        if closed and miss <= _HARMLESS:
            # Den erkennt er und rechnet mit genau 360 Grad.
            self._miss_mm = miss + radius * _LAST_DIGIT
        elif is_half and sorted(map(abs, arc.outward(0.0)))[1] < _ROUNDING_MM:
            # Entlang einer Achse kommt genau -1 heraus.
            self._miss_mm = miss + aside + radius * _LAST_DIGIT
        else:
            nearest = max(aside - 2 * miss, _ROUNDING_MM / 1000)
            self._miss_mm = radius * min(_WORST_ANGLE, _LAST_DIGIT * radius / nearest)
            if nearest * radius < 2 * _FULL_CIRCLE:
                # Knapp unter 180 Grad hält er für knapp darüber.
                self._miss_mm += 2 * (aside + miss)
            self._beyond = is_half
        self._heading = arc.heading(arc.sweep)
        return driven


def swept_angle(start: tuple[float, float], end: tuple[float, float], turns: int) -> float:
    """Bestimme den überstrichenen Winkel, mit den Grenzen des Bahnplaners.

    SAFETY: An end that lies on the same ray as the start is a full circle, also if its radius is a
    little different. LinuxCNC allows about 0.03 mm for that.
    """
    direction = -1 if turns < 0 else 1
    angle = (math.atan2(end[1], end[0]) - math.atan2(start[1], start[0])) * direction % TURN
    small = angle < 1.0 and math.hypot(*start) ** 2 * math.sin(angle) < _FULL_CIRCLE
    if small or math.dist(start, end) < _FULL_CIRCLE:
        angle = TURN
    return direction * (angle + TURN * (max(abs(turns), 1) - 1))


def arc_steps(radius: float, sweep: float, max_deviation: float) -> int:
    """So viele Sehnen braucht der Bogen, um höchstens ``max_deviation`` abzuweichen."""
    if radius <= max_deviation:
        return max(3, math.ceil(sweep / math.pi * 2))
    return max(3, math.ceil(sweep / (2 * math.acos(1 - max_deviation / radius))))


def _dot(one: Vector, other: Vector) -> float:
    return math.fsum(a * b for a, b in zip(one, other, strict=True))
