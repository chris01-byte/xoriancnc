"""Fräst ein Programm dasselbe, gleich wo es beginnt? (ADR-0032)

SAFETY: The first cut alone says too little. „#1=#5420“ and „G28.1“ keep the place where the tool
stood, and a later cut goes there (B-391) or begins there (B-399). And a search with G38 goes down
right under the tool (B-398). Two whole ways are too much for a summary, so all moves with a feed go
into a few sums. One that lies elsewhere changes them.
"""

from __future__ import annotations

import math
from array import array
from collections.abc import Sequence
from dataclasses import dataclass
from operator import mul
from typing import Any, Final

from core.work_place import Point

_SAME_MM: Final = 0.01
_ROUNDING: Final = 1e-9
"""So genau rechnet die Summe über Millionen Stellen, im Verhältnis zu ihrer Größe."""
_MOST_FIRST: Final = 8


@dataclass(frozen=True)
class Cuts:
    """Wohin es ab dem ersten Schnitt im Vorschub fährt und wonach es tastet, in wenigen Zahlen."""

    place: tuple[float, float]
    """Über dieser Stelle geht es zum ersten Schnitt hinab."""
    count: int
    sums: tuple[float, ...]
    """Je Achse die Summe, die der Quadrate und die, in der jede Stelle so oft zählt, wie noch
    welche folgen, sie selbst eingeschlossen."""
    first: tuple[Point, ...]
    """Die ersten stehen auch einzeln da."""

    @classmethod
    def of(cls, place: tuple[float, float], points: Sequence[float]) -> Cuts:
        """Fasse zusammen. ``points`` sind X, Y und Z aller Stellen hintereinander."""
        axes = [points[axis::3] for axis in range(3)]
        count = len(axes[0])
        remaining = range(count, 0, -1)
        sums = (
            *map(sum, axes),
            *(sum(map(mul, axis, axis)) for axis in axes),
            *(sum(map(mul, axis, remaining)) for axis in axes),
        )
        x, y, z = (axis[:_MOST_FIRST] for axis in axes)
        return cls(place, count, sums, tuple(zip(x, y, z, strict=True)))

    @classmethod
    def from_document(cls, document: dict[str, Any]) -> Cuts:
        """Lies es aus JSON."""
        x, y = document["place"]
        first = tuple((point[0], point[1], point[2]) for point in document["first"])
        return cls((x, y), document["count"], tuple(document["sums"]), first)

    def are_same_as(self, other: Cuts) -> bool:
        """Melde, ob beide ab dem ersten Schnitt an dieselben Stellen fahren.

        Steht das Werkzeug schon über der Stelle, geht es dort vielleicht mit einer Fahrt mehr im
        Vorschub hinab. Fahrten, die nur das tun, dürfen sich unterscheiden.
        """
        others = {other.count - n: sums for n, sums in enumerate(other._without_the_way_down())}
        return any(
            self.count - n in others and _are_close(sums, others[self.count - n], self.count - n)
            for n, sums in enumerate(self._without_the_way_down())
        )

    def _without_the_way_down(self) -> list[tuple[float, ...]]:
        """Nenne die Summen, wenn am Anfang keine, eine, zwei … Fahrten fehlen."""
        found, sums = [self.sums], self.sums
        for n, point in enumerate(self.first):
            if any(abs(one - at) > _SAME_MM for one, at in zip(point, self.place, strict=False)):
                break
            counts = self.count - n
            gone = (*point, *map(mul, point, point), *(value * counts for value in point))
            sums = tuple(one - less for one, less in zip(sums, gone, strict=True))
            found.append(sums)
        return found


def leads_sideways(begin: Sequence[float], end: Sequence[float]) -> bool:
    """Melde, ob es auch darauf ankommt, wo eine Fahrt beginnt. Geht es gerade hinab, sagt ihr Ende
    alles."""
    return math.dist(begin[:2], end[:2]) > _SAME_MM


def cuts_since(
    points: array[float],
    feeds: Sequence[tuple[int, int]],
    place: tuple[float, float],
    searches: Sequence[float] = (),
) -> Cuts:
    """Sammle die Stellen aller Vorschubfahrten. ``feeds`` nennt je Fahrt die erste und die nach der
    letzten, gezählt in ``points``. ``searches`` sind X, Y und Z der Suchfahrten, auch derer vor dem
    ersten Schnitt."""
    places = array("d")
    for begin, end in feeds:
        places.extend(points[3 * begin : 3 * end])
    places.extend(searches)
    return Cuts.of(place, places)


def _are_close(one: tuple[float, ...], other: tuple[float, ...], count: int) -> bool:
    """Vergleiche die Summen. In den letzten drei zählt jede Stelle bis zu ``count`` mal."""
    scales = (1.0,) * 6 + (max(1.0, float(count)),) * 3
    return all(
        abs(mine - theirs) <= scale * _SAME_MM + _ROUNDING * max(abs(mine), abs(theirs))
        for mine, theirs, scale in zip(one, other, scales, strict=True)
    )
