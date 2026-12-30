"""Beobachtet, wo ein Programm arbeitet und wie es dorthin kommt (:mod:`core.work_place`)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Final

from core.work_place import CLEARANCE_MM, MOST_ZEROS, Area, EarlyMove, Whereabouts, Zero

_SAME_HEIGHT_MM: Final = 0.001


class Trace:
    """Verfolgt die Fahrten eines Programms.

    SAFETY: It arrives where it works by going to an X and a Y of its own while Z is at the very
    top. Whoever comes down before that comes down where the tool happens to stand. Naming only X is
    not enough, and neither is a place in machine coordinates: That is the one for changing tools.
    """

    def __init__(self) -> None:
        self._zeros: dict[Zero, None] = {}
        self._x_from: Zero | None = None
        """Von hier aus zählte X, als das Programm es zuletzt an eine Stelle fuhr."""
        self._y_from: Zero | None = None
        self._free_above_mm: float | None = None
        self._x: tuple[float, float] | None = None
        self._y: tuple[float, float] | None = None
        self._early: dict[Zero | None, EarlyMove] = {}
        self._is_placed = (False, False)
        """X und Y stehen an einer Stelle, die das Programm nennt."""
        self._has_arrived = False

    def follow(
        self,
        line: int,
        begins_mm: float,
        ends_mm: float,
        *,
        is_sideways: bool,
        begins_on_top: bool,
        ends_on_top: bool,
        zero: Zero,
        zero_mm: float,
        named: Callable[[], tuple[bool, bool, bool]],
    ) -> None:
        """Verfolge eine Fahrt. Alle Höhen sind die der wirklichen Spitze, ``zero_mm`` die bei Z0.

        ``named`` sagt, ob sie X und Y an eine Stelle fährt, für die der Nullpunkt zählt, und ob er
        bei ihr überhaupt zählt.

        SAFETY: A program that travels at the very top only and comes down beside the part tells
        nothing about its height. It is at least as high as the zero point, for most people use the
        top of the part.
        """
        falls = ends_mm < begins_mm - _SAME_HEIGHT_MM
        if is_sideways and not begins_on_top:
            self._was_free(begins_mm)
        if (is_sideways or falls) and not ends_on_top:
            self._was_free(ends_mm)
        if self._has_arrived and self._x_from is self._y_from is zero:
            return  # So sind es bei langen Programmen fast alle, und Neues ist nicht zu erfahren.
        x, y, counts = named()
        if counts:
            if len(self._zeros) < MOST_ZEROS:
                self._zeros.setdefault(zero)
            self._was_free(zero_mm + CLEARANCE_MM)
        self._x_from = zero if x else self._x_from
        self._y_from = zero if y else self._y_from
        if self._has_arrived:
            return
        goes_by_itself = is_sideways and not (x or y)
        if begins_on_top and ends_on_top and goes_by_itself:
            self._is_placed = (False, False)
            return
        stays_above = begins_on_top and (ends_on_top or all(self._is_placed))
        if (is_sideways or falls) and not stays_above:
            source = zero if counts else None
            lowest_mm = min(begins_mm, ends_mm)
            known = self._early.get(source)
            if known is not None:
                line, lowest_mm = known.line, min(known.lowest_mm, lowest_mm)
            self._early[source] = EarlyMove(source, line, lowest_mm)
        self._is_placed = (x or self._is_placed[0], y or self._is_placed[1])
        self._has_arrived = all(self._is_placed) and not (begins_on_top and ends_on_top)

    def mill(self, points: Iterable[Sequence[float]]) -> None:
        """Hier fräst es. Wo der Bediener das Werkzeug hingestellt hat, zählt nicht."""
        if not self._has_arrived:
            return
        for x, y, *_ in points:
            self._x = _stretched(self._x, x)
            self._y = _stretched(self._y, y)

    def result(self) -> Whereabouts:
        """Fasse zusammen."""
        ends_at: tuple[Zero, ...] = ()
        if self._x_from is not None and self._y_from is not None:
            ends_at = tuple(dict.fromkeys((self._x_from, self._y_from)))
        area = None if self._x is None or self._y is None else Area(self._x, self._y)
        early = tuple(self._early.values())
        return Whereabouts(tuple(self._zeros), ends_at, self._free_above_mm, area, early)

    def _was_free(self, height_mm: float) -> None:
        if self._free_above_mm is None or height_mm > self._free_above_mm:
            self._free_above_mm = height_mm


def _stretched(range_: tuple[float, float] | None, at: float) -> tuple[float, float]:
    if range_ is None:
        return at, at
    low, high = range_
    return (at, high) if at < low else (low, at) if at > high else range_
