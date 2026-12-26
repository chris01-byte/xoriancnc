"""Fährt ein Programm von zwei Ständen der Maschine aus denselben Weg?

SAFETY: This is how the start check finds out whether anything matters that an earlier program has
left behind. Following single values through a program failed again and again: G92 measures from one
zero point and moves all the others, M72 brings a system back, a rotation also turns relative
moves. So the program is read twice, and only where the machine would really go counts (ADR-0026).
"""

from __future__ import annotations

from array import array
from bisect import bisect_right
from collections.abc import Sequence
from operator import sub
from typing import Final, Protocol

_SAME_MM: Final = 0.001
_AT_ONCE: Final = 3000


class _Path(Protocol):
    @property
    def line(self) -> int: ...
    @property
    def first_point(self) -> int: ...


class Way:
    """Der Weg eines Programms durch die Maschine. Alles andere kostete zu viel Speicher."""

    def __init__(self, points: array[float], paths: Sequence[_Path]) -> None:
        self._points = points
        self._begins = array("l", [3 * path.first_point for path in paths])
        self._lines = array("l", [path.line for path in paths])

    def first_difference(self, other: Way) -> int | None:
        """Nenne die Zeile, ab der beide auseinandergehen, ``None``, wenn sie es nie tun."""
        mine, theirs = self._points, other._points
        for begin in range(0, min(len(mine), len(theirs)), _AT_ONCE):
            some = mine[begin : begin + _AT_ONCE]
            distances = [*map(abs, map(sub, some, theirs[begin : begin + _AT_ONCE]))]
            if max(distances) > _SAME_MM:
                return self._line_at(
                    begin + next(i for i, distance in enumerate(distances) if distance > _SAME_MM)
                )
        if len(mine) != len(theirs):
            longer = self if len(mine) > len(theirs) else other
            return longer._line_at(min(len(mine), len(theirs)))
        return None

    def _line_at(self, place: int) -> int:
        return self._lines[max(0, bisect_right(self._begins, place) - 1)]
