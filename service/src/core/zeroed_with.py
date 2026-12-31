"""Womit jemand Z genullt hat, und ob dieses Werkzeug für LinuxCNC noch so lang ist (ADR-0030).

SAFETY: The length of a tool is part of the zero point it has set in Z. If LinuxCNC calculates with
a shorter one afterwards, either the length or the zero point is wrong, and both go too deep. Only
who has put another cutter under the same number may go on, and nobody but him knows (B-311).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final

from core.tool_data import ToolData
from core.zero_points import ZeroPoints, origin_number

MOST: Final = 30
"""So viele merkt sich der Service. Nimmt jemand ein Nullen zurück, gilt wieder ein älteres."""
NEGLIGIBLE_MM: Final = 0.5
"""So viel kürzer trägt ein, wer einen abgenutzten Fräser nachstellt, und genau das will er."""
_SAME_MM: Final = 0.001


@dataclass(frozen=True)
class ZeroedWith:
    """Einmal Nullen von Z mit dem Knopf."""

    system: int
    """1 ist G54."""
    origin_mm: float
    """Dort lag der Nullpunkt danach."""
    tool: int
    length_mm: float
    """Mit dieser Länge rechnete LinuxCNC dabei, 0 ohne Längenkorrektur."""

    def is_at_the_same_zero_as(self, other: ZeroedWith) -> bool:
        """Melde, ob beide denselben Nullpunkt meinen."""
        return self.system == other.system and self._lies_at(other.origin_mm)

    def holds(self, zero: ZeroPoints) -> bool:
        """Melde, ob dieser Nullpunkt noch gilt."""
        return self._lies_at(zero[origin_number(self.system, 2)])

    def _lies_at(self, origin_mm: float) -> bool:
        return abs(self.origin_mm - origin_mm) <= _SAME_MM

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> ZeroedWith:
        """Lies es aus den Notizen."""
        return cls(
            int(document["system"]),
            float(document["origin_mm"]),
            int(document["tool"]),
            float(document["length_mm"]),
        )


@dataclass(frozen=True)
class Shortened:
    """Mit diesem Werkzeug rechnet LinuxCNC jetzt kürzer als beim Nullen."""

    zeroed: ZeroedWith
    length_mm: float

    @property
    def deeper_mm(self) -> float:
        """Nenne, um wie viel zu tief es kommt, wenn noch derselbe Fräser steckt."""
        return self.zeroed.length_mm - self.length_mm


def with_new(known: Iterable[ZeroedWith], new: ZeroedWith) -> tuple[ZeroedWith, ...]:
    """Halte fest, womit eben genullt wurde. Das Neueste steht vorn."""
    others = (one for one in known if not one.is_at_the_same_zero_as(new))
    return (new, *others)[:MOST]


def is_zeroed_with(
    known: Iterable[ZeroedWith], zero: ZeroPoints, system: int, tool: int, length_mm: float
) -> bool:
    """Melde, ob Z in diesem Nullpunktsystem mit diesem Werkzeug und dieser Länge genullt ist."""
    zeroed = next((one for one in known if one.system == system and one.holds(zero)), None)
    if zeroed is None or zeroed.tool != tool:
        return False
    return abs(zeroed.length_mm - length_mm) <= _SAME_MM


def shortened(
    known: Sequence[ZeroedWith],
    zero: ZeroPoints,
    tools: Mapping[int, ToolData],
    systems: Iterable[int],
) -> tuple[Shortened, ...]:
    """Finde in diesen Nullpunktsystemen, was mit einem längeren Werkzeug genullt ist."""
    found = []
    for system in systems:
        zeroed = next((one for one in known if one.system == system and one.holds(zero)), None)
        if zeroed is None or zeroed.tool not in tools:
            continue
        now = Shortened(zeroed, tools[zeroed.tool].length_mm)
        if now.deeper_mm > NEGLIGIBLE_MM:
            found.append(now)
    return tuple(found)


def accept(known: Iterable[ZeroedWith], confirmed: Iterable[Shortened]) -> tuple[ZeroedWith, ...]:
    """Er hat es bestätigt, und ein Programm kam damit bis zum Ende. Ab jetzt gilt diese Länge."""
    lengths = {one.zeroed: one.length_mm for one in confirmed}
    return tuple(replace(one, length_mm=lengths.get(one, one.length_mm)) for one in known)
