"""Wo das Werkzeug zuletzt war, und ob das nächste Programm dort hineinfährt (ADR-0030).

SAFETY: In G54 a high part is clamped, in G55 a flat one. Many programs begin with „G0 Z5“ and go
to X and Y only after that. While the tool still stands above the high part, that is 35 mm into it
(B-130, B-292, B-297). Where the parts are and how high, nobody tells the service. What it knows of
the last one: at which zero point the tool worked, above which height it was free there, and where
it milled. Comparing no more than the zero points in Z left a way around the question each time.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from core.machine.offsets import Offsets

Zero = tuple[float, float, float, float]
"""Wo ein Nullpunkt liegt: X, Y und Z in Maschinenkoordinaten und die Drehung, samt G52 und G92."""

MOST_ZEROS: Final = 50
"""Mehr merkt sich niemand. Mit „G52 Z…“ in jeder Lage wären es Tausende."""
CLEARANCE_MM: Final = 1.0
"""So hoch über dem, was die Spitze berührt, ist sicher Luft."""

_SAME: Final = 0.01
_BESIDE_MM: Final = 0.01
_LOWER_MM: Final = 0.5
"""So viel tiefer darf es sein. Zwei Schraubstöcke sind nie genau gleich hoch."""
_AROUND_MM: Final = 5.0
"""So weit um eine Stelle, an der gefräst oder genullt wird, ist es wohl noch dasselbe Teil."""


@dataclass(frozen=True)
class Area:
    """Ein Rechteck in X und Y, in Maschinenkoordinaten."""

    x: tuple[float, float]
    y: tuple[float, float]

    @classmethod
    def around(cls, *places: Sequence[float], width_mm: float) -> Area:
        """Nenne das Rechteck um diese Stellen, an jeder Seite um so viel breiter."""
        x, y = ([place[axis] for place in places] for axis in range(2))
        return cls(
            (min(x) - width_mm, max(x) + width_mm),
            (min(y) - width_mm, max(y) + width_mm),
        )

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> Area:
        """Lies es aus JSON."""
        (x_min, x_max), (y_min, y_max) = document["x"], document["y"]
        return cls((float(x_min), float(x_max)), (float(y_min), float(y_max)))

    def reaching(self, zero: Zero | None) -> Area:
        """Nenne, wie weit ein Teil wohl reicht, das hier gefräst wird: bis zu seinem Nullpunkt und
        etwas darüber hinaus.

        SAFETY: A plate with one hole in its middle is larger than the hole. And whoever moves the
        tool over his part goes to its zero point, not to the first hole.
        """
        corners = [(self.x[0], self.y[0]), (self.x[1], self.y[1])]
        return Area.around(*corners, *([] if zero is None else [zero]), width_mm=_AROUND_MM)

    def has(self, place: Sequence[float]) -> bool:
        """Melde, ob eine Stelle darin liegt."""
        return all(
            low - _BESIDE_MM <= at <= high + _BESIDE_MM
            for (low, high), at in zip((self.x, self.y), place[:2], strict=True)
        )


@dataclass(frozen=True)
class WorkPlace:
    """Hier hat das Werkzeug zuletzt gearbeitet, oder hier hat jemand damit genullt."""

    zero: Zero
    free_above_mm: float | None = None
    """Ab dieser Höhe der Spitze war dort Luft. ``None``: Das weiß niemand."""
    area: Area | None = None
    """Dort steht wohl das Teil. ``None``: Das weiß niemand."""

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> WorkPlace:
        """Lies es aus JSON."""
        free_above_mm, area = document["free_above_mm"], document["area"]
        return cls(
            _zero_from(document["zero"]),
            None if free_above_mm is None else float(free_above_mm),
            None if area is None else Area.from_document(area),
        )


@dataclass(frozen=True)
class EarlyMove:
    """So fährt ein Programm los, bevor es ganz oben an seinen Platz gefahren ist: hinab oder zur
    Seite."""

    zero: Zero | None
    """Von hier aus zählt es dabei. ``None``: In Maschinenkoordinaten."""
    line: int
    lowest_mm: float
    """So tief kommt die Spitze dabei höchstens."""

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> EarlyMove:
        """Lies es aus JSON."""
        zero = document["zero"]
        return cls(
            None if zero is None else _zero_from(zero), document["line"], document["lowest_mm"]
        )


@dataclass(frozen=True)
class Whereabouts:
    """Wo ein Programm arbeitet, soweit man es seiner Bahn ansieht."""

    zeros: tuple[Zero, ...] = ()
    """Von diesen Nullpunkten aus zählt, wohin es fährt, ohne Reihenfolge."""
    ends_at: tuple[Zero, ...] = ()
    """An einem davon steht es am Ende. Leer: Das hängt davon ab, wo es am Anfang stand."""
    free_above_mm: float | None = None
    """So hoch fuhr es höchstens über sein Teil, ohne ganz oben zu sein."""
    area: Area | None = None
    """Dort fräst es, an Stellen, die es selbst nennt."""
    early: tuple[EarlyMove, ...] = ()
    """So fährt es los, höchstens eines je Nullpunkt."""

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> Whereabouts:
        """Lies es aus JSON."""
        area = document["area"]
        return cls(
            tuple(map(_zero_from, document["zeros"])),
            tuple(map(_zero_from, document["ends_at"])),
            document["free_above_mm"],
            None if area is None else Area.from_document(area),
            tuple(map(EarlyMove.from_document, document["early"])),
        )

    def place(self, zero: Zero) -> WorkPlace:
        """Nenne, was man danach über sein Teil an diesem Nullpunkt weiß."""
        return WorkPlace(zero, self.free_above_mm, self.area)


Places = tuple[WorkPlace, ...] | None
"""An einer davon steht das Werkzeug. ``None``: Das weiß niemand."""


def zero_in(offsets: Offsets) -> Zero:
    """Nenne den Nullpunkt, der mit diesen Verschiebungen gilt."""
    x, y, z = (one + other for one, other in zip(offsets.origin, offsets.g92, strict=True))
    return x, y, z, offsets.rotation_deg


def during(before: Places, work: Whereabouts | None) -> Places:
    """Nenne, wo das Werkzeug steht, solange ein Programm läuft und wenn es nicht fertig wird.

    SAFETY: Stopped while it was starting, it stands where it stood before, at the high part. Then
    the next start did not ask any more. ``None`` for ``work``: Nobody knows where it goes.
    """
    if before is None or work is None or len(work.zeros) >= MOST_ZEROS:
        return None
    places = tuple(dict.fromkeys((*before, *map(work.place, work.zeros))))
    return places if len(places) < 2 * MOST_ZEROS else None


def after(before: Places, work: Whereabouts | None) -> Places:
    """Nenne, wo es steht, wenn das Programm bis zu seinem Ende gelaufen ist.

    Wer nur die Spindel warm laufen lässt oder in Maschinenkoordinaten fährt, lässt es bei dem Teil,
    bei dem es war.
    """
    if work is None or not work.ends_at:
        return during(before, work)
    return tuple(map(work.place, work.ends_at))


def touching(zero: Zero, tip: Sequence[float], *, touches_top: bool) -> Places:
    """Nenne, wo es steht, wenn jemand eben mit ihm genullt hat.

    ``touches_top``: Er hat Z genullt, und die Spitze steht auf dem Teil oder auf einem Endmaß
    darauf. An einer Kante steht sie tiefer als seine Oberseite.
    """
    free_above_mm = tip[2] + CLEARANCE_MM if touches_top else None
    return (WorkPlace(zero, free_above_mm, Area.around(tip, width_mm=0.0)),)


def what_may_hit(work: Whereabouts, places: Places, stands_at: Sequence[float]) -> EarlyMove | None:
    """Nenne, womit ein Programm beim Losfahren in etwas fahren kann, woran das Werkzeug zuletzt
    war.

    SAFETY: Only three reasons let it go without a question, and each has to hold for every place
    where the tool may be. It is the same zero point, so its own part. Or it does not come lower
    than what was free there. Or somebody has already moved the tool to the part of this program,
    and that is somewhere else.
    """
    for early in work.early:
        is_there = work.area is not None and work.area.reaching(early.zero).has(stands_at)
        if places is None:
            if not is_there:
                return early
        elif any(_is_in_the_way(place, early, stands_at, is_there=is_there) for place in places):
            return early
    return None


def _is_in_the_way(
    place: WorkPlace, early: EarlyMove, stands_at: Sequence[float], *, is_there: bool
) -> bool:
    if early.zero is not None and _is_same(place.zero, early.zero):
        return False
    if place.free_above_mm is not None and early.lowest_mm >= place.free_above_mm - _LOWER_MM:
        return False
    is_at_the_other = place.area is None or place.area.reaching(place.zero).has(stands_at)
    return is_at_the_other or not is_there


def _zero_from(values: Sequence[Any]) -> Zero:
    x, y, z, rotation = map(float, values)
    return x, y, z, rotation


def _is_same(one: Zero, other: Zero) -> bool:
    return all(abs(here - there) <= _SAME for here, there in zip(one, other, strict=True))
