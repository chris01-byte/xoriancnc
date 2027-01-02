"""Womit jemand Z genullt hat, und ob dieses Werkzeug für LinuxCNC noch so lang ist (ADR-0030).

SAFETY: The length of a tool is part of the zero point it has set in Z. If LinuxCNC calculates with
a shorter one afterwards, either the length or the zero point is wrong, and both go too deep. Only
who has put another cutter under the same number may go on, and nobody but him knows (B-311).

So a shorter length waits: With the longer one the tip never stands deeper than the screen says,
whichever of the two is true (B-377).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final

from core.state_machine import COORDINATE_SYSTEMS
from core.texts import decimal_text
from core.tool_data import SAY_WHAT_IS_IN_IT, ToolData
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

    @property
    def wcs(self) -> str:
        """Nenne das Nullpunktsystem so, wie es auf dem Bildschirm steht."""
        return COORDINATE_SYSTEMS[self.system - 1].upper()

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
class OtherLength:
    """Mit diesem Werkzeug rechnet LinuxCNC jetzt anders als beim Nullen."""

    zeroed: ZeroedWith
    length_mm: float

    @property
    def deeper_mm(self) -> float:
        """Nenne, um wie viel zu tief es kommt, wenn noch derselbe Fräser steckt."""
        return self.zeroed.length_mm - self.length_mm

    @property
    def text(self) -> str:
        """Sage dem Bediener, was daran nicht passt."""
        where = "tiefer" if self.deeper_mm > 0 else "höher"
        return (
            f"T{self.zeroed.tool} ist für die Steuerung {_exact(self.length_mm)} mm lang. Z in "
            f"{self.zeroed.wcs} ist aber mit {_exact(self.zeroed.length_mm)} mm genullt. Ist es "
            f"noch derselbe Fräser, steht die Spitze {_exact(abs(self.deeper_mm))} mm {where}, "
            "als Z anzeigt. Dann bitte Z neu setzen."
        )

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``status.schema.json``."""
        return {
            "tool": self.zeroed.tool,
            "zeroed_length_mm": self.zeroed.length_mm,
            "length_mm": self.length_mm,
        }


@dataclass(frozen=True)
class NewLength:
    """Das Werkzeug in der Spindel steht jetzt mit einer anderen Länge in der Tabelle."""

    tool: int
    length_mm: float
    in_force_mm: float
    """Damit rechnete LinuxCNC bisher."""
    counts: bool
    """Die neue gilt sofort."""
    wcs: str
    """Das geltende Nullpunktsystem."""
    zeroed: tuple[ZeroedWith, ...]
    """Z ist mit ihm genullt, und die neue Länge passt nicht dazu."""

    @property
    def is_harmless(self) -> bool:
        """Melde, ob niemand etwas tun muss."""
        return self.counts and not self.zeroed

    @property
    def text(self) -> str:
        """Sage dem Bediener, womit die Steuerung jetzt rechnet und was nicht mehr passt."""
        places = " und ".join(f"in {one.wcs} mit {_exact(one.length_mm)} mm" for one in self.zeroed)
        is_now = f"T{self.tool} ist jetzt {_exact(self.length_mm)} mm lang"
        if self.counts:
            is_now += ", und so rechnet die Steuerung ab sofort."
            if not self.zeroed:
                return is_now
            return (
                f"{is_now} Z ist damit aber {places} genullt. Ist es noch derselbe Fräser, dort "
                "bitte neu setzen."
            )
        why = (
            f"Z ist aber {places} genullt."
            if self.zeroed
            else f"Womit Z in {self.wcs} genullt ist, weiß hier aber niemand."
        )
        return (
            f"{is_now}. {why} Damit die Spitze nicht zu tief steht, rechnet die Steuerung vorerst "
            f"mit {_exact(self.in_force_mm)} mm weiter. Bitte {SAY_WHAT_IS_IN_IT}, und danach "
            "dort Z neu setzen."
        )


def with_new(known: Iterable[ZeroedWith], new: ZeroedWith) -> tuple[ZeroedWith, ...]:
    """Halte fest, womit eben genullt wurde. Das Neueste steht vorn."""
    others = (one for one in known if not one.is_at_the_same_zero_as(new))
    return (new, *others)[:MOST]


def newest(known: Iterable[ZeroedWith], zero: ZeroPoints, system: int) -> ZeroedWith | None:
    """Nenne, womit Z in diesem Nullpunktsystem genullt ist, falls es jemand weiß."""
    return next((one for one in known if one.system == system and one.holds(zero)), None)


def new_length(
    known: Sequence[ZeroedWith], zero: ZeroPoints, tool: int, in_force_mm: float, length_mm: float
) -> NewLength:
    """Sage, ob LinuxCNC gleich mit der neuen Länge des Werkzeugs rechnen darf, das steckt.

    SAFETY: The length to compare with is the one from zeroing. In two steps, 0.3 mm and then the
    rest, the new one came into force, and the tip stood 4 mm in the part. And in every system: G54
    was in force, and „G55 G0 Z5“ went into the part just as deep (B-377).
    """
    does_not_fit = tuple(
        one
        for system in range(1, len(COORDINATE_SYSTEMS) + 1)
        if (one := newest(known, zero, system)) is not None
        and one.tool == tool
        and abs(one.length_mm - length_mm) > NEGLIGIBLE_MM
    )
    would_be_too_deep = any(one.length_mm > length_mm for one in does_not_fit)
    origin_mm, shift_mm = zero[origin_number(zero.system, 2)], zero.shift[2]
    # Wo noch nie jemand genullt hat, arbeitet auch niemand.
    is_unknown = bool(shift_mm) or (origin_mm != 0 and newest(known, zero, zero.system) is None)
    may_be_too_deep = is_unknown and in_force_mm - length_mm > NEGLIGIBLE_MM
    return NewLength(
        tool,
        length_mm,
        in_force_mm,
        counts=length_mm >= in_force_mm or not (would_be_too_deep or may_be_too_deep),
        wcs=COORDINATE_SYSTEMS[zero.system - 1].upper(),
        zeroed=does_not_fit,
    )


def doubt_about_z(
    known: Sequence[ZeroedWith],
    zero: ZeroPoints,
    tool: int,
    in_force_mm: float,
    tools: Mapping[int, ToolData],
) -> OtherLength | None:
    """Nenne, warum der Istwert von Z im geltenden Nullpunktsystem vielleicht nicht stimmt.

    ``tool`` steckt, und mit ``in_force_mm`` rechnet LinuxCNC. Auch ein anderes Werkzeug kommt dann
    falsch heraus: Lag die Länge daneben, mit der genullt ist, liegt der Nullpunkt es auch.
    """
    zeroed = None if zero.shift[2] else newest(known, zero, zero.system)
    if zeroed is None:
        return None
    if zeroed.tool == tool:
        now = OtherLength(zeroed, in_force_mm)
    elif zeroed.tool in tools:
        now = OtherLength(zeroed, tools[zeroed.tool].length_mm)
    else:
        return None
    return now if abs(now.deeper_mm) > NEGLIGIBLE_MM else None


def shortened(
    known: Sequence[ZeroedWith],
    zero: ZeroPoints,
    tools: Mapping[int, ToolData],
    systems: Iterable[int],
) -> tuple[OtherLength, ...]:
    """Finde in diesen Nullpunktsystemen, was mit einem längeren Werkzeug genullt ist."""
    found = []
    for system in systems:
        zeroed = newest(known, zero, system)
        if zeroed is None or zeroed.tool not in tools:
            continue
        now = OtherLength(zeroed, tools[zeroed.tool].length_mm)
        if now.deeper_mm > NEGLIGIBLE_MM:
            found.append(now)
    return tuple(found)


def accept(known: Iterable[ZeroedWith], confirmed: Iterable[OtherLength]) -> tuple[ZeroedWith, ...]:
    """Er hat es bestätigt, und ein Programm kam damit bis zum Ende. Ab jetzt gilt diese Länge."""
    lengths = {one.zeroed: one.length_mm for one in confirmed}
    return tuple(replace(one, length_mm=lengths.get(one, one.length_mm)) for one in known)


def _exact(value_mm: float) -> str:
    return decimal_text(round(value_mm, 3))
