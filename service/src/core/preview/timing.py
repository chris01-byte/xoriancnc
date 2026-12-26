"""Schätzt, wie lange LinuxCNC für die Bahn braucht.

Gerechnet wird wie in seinem Bahnplaner, nur gröber: Er fährt über flache Ecken hinweg und bremst
vor scharfen. Je Achse gelten Geschwindigkeit und Beschleunigung des Profils.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Literal

from core.preview.job import Vector

# Bis zu diesem Kosinus zwischen zwei Richtungen, etwa 37 Grad, fährt LinuxCNC ohne Halt durch.
_FLAT_CORNER: Final = 0.8
_STRAIGHT_ON: Final = 0.999999

Corner = Literal["exact", "tolerance", "free"]
"""Was an einer scharfen Ecke geschieht: anhalten, anhalten innerhalb der Toleranz (``G64 P``) oder
Bremsen und Anfahren überlappen lassen (``G64`` ohne ``P``)."""


@dataclass(slots=True)
class Move:
    """Eine Bewegung aus dem Interpreter."""

    length_mm: float
    speed_mm_s: float
    """Höchste erlaubte Geschwindigkeit."""
    acceleration_mm_s2: float
    first_direction: Vector
    last_direction: Vector
    corner: Corner
    """Wie die Maschine in diese Bewegung hineinfährt."""
    charge: Callable[[float], None]
    """Nimmt die Dauer in Sekunden entgegen."""
    overlaps: bool = False
    """Bremsen und Anfahren überlappen sich mit einer Nachbarin. Der Bahnplaner hält dafür die
    Hälfte der Beschleunigung zurück."""


class Stopwatch:
    """Verteilt die Dauer auf die Bewegungen, sobald feststeht, wo die Maschine anhält."""

    def __init__(self) -> None:
        self._chain: list[Move] = []
        self._braking_seconds = 0.0
        """So lange bremst die letzte Kette bis zum Stillstand."""
        self._overlaps = False

    def add(self, move: Move) -> None:
        """Hänge eine Bewegung an."""
        if self._chain:
            previous = self._chain[-1].last_direction
            cosine = sum(a * b for a, b in zip(previous, move.first_direction, strict=True))
            if cosine < (_STRAIGHT_ON if move.corner == "exact" else _FLAT_CORNER):
                self._chain[-1].overlaps |= move.corner == "free"
                move.overlaps = move.corner == "free"
                self.stand()
                self._overlaps = move.overlaps
        self._chain.append(move)

    def stand(self) -> None:
        """Hier hält die Maschine an, etwa zum Verweilen oder am Ende."""
        chain, self._chain = self._chain, []
        if not chain:
            self._overlaps = False
            return
        for move in chain:
            if move.overlaps:
                move.acceleration_mm_s2 /= 2
        speeds = _corner_speeds(chain)
        for index, move in enumerate(chain):
            entry, leave, acceleration = speeds[index], speeds[index + 1], move.acceleration_mm_s2
            peak = min(
                move.speed_mm_s,
                math.sqrt((entry * entry + leave * leave) / 2 + acceleration * move.length_mm),
            )
            speeding_up = (peak - entry) / acceleration
            braking = (peak - leave) / acceleration
            ramps_mm = (2 * peak * peak - entry * entry - leave * leave) / (2 * acceleration)
            seconds = speeding_up + braking + max(0.0, move.length_mm - ramps_mm) / peak
            if index == 0 and self._overlaps:
                seconds -= min(self._braking_seconds, speeding_up)
            self._braking_seconds = braking
            move.charge(seconds)
        self._overlaps = False


def _corner_speeds(chain: list[Move]) -> list[float]:
    """Bestimme die Geschwindigkeit an jeder Ecke einer Kette, die im Stand beginnt und endet."""
    speeds = [0.0] * (len(chain) + 1)
    for index in range(1, len(chain)):
        before = chain[index - 1]
        speeds[index] = min(
            before.speed_mm_s,
            chain[index].speed_mm_s,
            math.sqrt(speeds[index - 1] ** 2 + 2 * before.acceleration_mm_s2 * before.length_mm),
        )
    for index in range(len(chain) - 1, 0, -1):
        after = chain[index]
        speeds[index] = min(
            speeds[index],
            math.sqrt(speeds[index + 1] ** 2 + 2 * after.acceleration_mm_s2 * after.length_mm),
        )
    return speeds
