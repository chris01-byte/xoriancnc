"""Wer etwas berührt, und wohin dort keine Achse weiterfährt (ADR-0031).

SAFETY: LinuxCNC and the realtime part stop an axis only where a contact begins. Every further step
went on into the part, twelve of them 12 mm (B-364). Which way that is, the last command does not
tell: The axis may still have been braking when the next one turned it around, and then the way out
was blocked and the one into the part was free (B-376). So it comes from the way she has really
gone.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Mapping
from typing import Final

from core.machine.offsets import Vector
from core.machine.probe_signal import RELEASED_AFTER_SECONDS
from core.state_machine import AXES, AxisName

# SAFETY: So late somebody here may see a contact: one tick, and a little for a slow probe. By then
# the axis may have been turned around, but it is still further than it was so long ago.
_LOOKS_BACK_SECONDS: Final = 0.06
# Mehr als jede Rundung und weniger als jede Fahrt.
_HAS_MOVED_MM: Final = 1e-6
# Ist die Achse so weit zurück, drückt dort nichts mehr. Dann klemmt er, oder ein Kabel ist ab.
_PRESSES_NO_LONGER_MM: Final = 20.0
_AT_THE_END_MM: Final = 0.01
# So nah an der Stelle, an der er eben frei wurde, drückt vielleicht noch dasselbe.
_MAY_BE_THE_SAME_MM: Final = 1.0

Way = tuple[AxisName, int]
"""Eine Achse und 1 oder -1."""


class Heading:
    """Sagt aus dem Weg der letzten Augenblicke, wohin die Achsen gerade fahren."""

    def __init__(self) -> None:
        self._places: deque[tuple[float, Vector]] = deque()

    def observe(self, now: float, here: Vector) -> None:
        """Kommt in jedem Takt."""
        self._places.append((now, here))
        while len(self._places) > 1 and now - self._places[1][0] >= _LOOKS_BACK_SECONDS:
            self._places.popleft()

    def forget(self) -> None:
        """Beginne von vorn. Was davor war, ist keine Fahrt."""
        self._places.clear()

    @property
    def ways(self) -> frozenset[Way]:
        """Nenne, wohin sie fahren. Leer, wenn sie stehen.

        SAFETY: Up does not count. Nothing ever is in the way there, and it is the one way out that
        always works. When the cable broke while Z went up, only the way down was left, and there
        nothing would have stopped the axis any more (B-376).
        """
        if not self._places:
            return frozenset()
        (_, then), (_, now) = self._places[0], self._places[-1]
        ways = {
            (axis, 1 if to > since else -1)
            for axis, since, to in zip(AXES, then, now, strict=True)
            if abs(to - since) > _HAS_MOVED_MM
        }
        return frozenset(ways - {("z", 1)})


class ContactWatch:
    """Verfolgt das Signal eines der beiden, und wohin die Achsen fuhren, als es kam."""

    def __init__(self, end_of: Callable[[AxisName, int], float]) -> None:
        self._end_of = end_of
        """Dort endet der Verfahrweg einer Achse in dieser Richtung."""
        self.is_tripped = False
        """Auch solange er noch prellt."""
        self._free_since = math.inf
        self._furthest: dict[Way, float] = {}
        """In diese Richtungen drückt vielleicht etwas dagegen, und so weit kam die Achse darin."""
        self._left_at: Mapping[Way, float] = {}
        """Und hier wurde er beim letzten Mal wieder frei."""
        self._free_at: Vector = (0.0, 0.0, 0.0)
        """Hier stand die Spindel, als er zuletzt aufging."""

    @property
    def blocked(self) -> frozenset[Way]:
        """Nenne, wohin keine Achse weiterfährt, bis er wieder frei ist."""
        return frozenset(self._furthest)

    def observe(self, now: float, ways: frozenset[Way], here: Vector, *, is_tripped: bool) -> None:
        """Kommt in jedem Takt. Kontakte prellen, also ist er erst nach einer Weile wieder frei."""
        if not is_tripped:
            if math.isinf(self._free_since):
                self._free_since, self._free_at = now, here
            if self.is_tripped and now - self._free_since >= RELEASED_AFTER_SECONDS:
                self.is_tripped = False
                self._left_at = {way: self._free_at[AXES.index(way[0])] for way in self._furthest}
                self._furthest = {}
            return
        if not self.is_tripped:
            # SAFETY: On its way off the part he may close once more. Blocking only that way would
            # leave nothing but the one into the part. So both, and there is always the one up.
            same = {
                way
                for way, place in self._left_at.items()
                if abs(here[AXES.index(way[0])] - place) <= _MAY_BE_THE_SAME_MM
            }
            self._furthest = {way: here[AXES.index(way[0])] for way in ways | same}
        self.is_tripped, self._free_since = True, math.inf
        for way, furthest in tuple(self._furthest.items()):
            axis, sign = way
            place = here[AXES.index(axis)]
            is_back = (furthest - place) * sign >= _PRESSES_NO_LONGER_MM
            if is_back or (place - self._end_of(axis, -sign)) * sign <= _AT_THE_END_MM:
                # Und dabei bleibt es, auch wenn die Achse wieder dorthin fährt.
                del self._furthest[way]
            elif (place - furthest) * sign > 0:
                self._furthest[way] = place
