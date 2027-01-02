"""Was auf dem Tisch steht, soweit der Service es weiß (ADR-0030).

SAFETY: In G54 a high part is clamped, in G55 a flat one. Many programs begin with „G0 Z5“ and go
to X and Y only after that. If the tool stands above the high part or passes it on its way, that is
35 mm into it (B-130, B-292, B-297, B-306). Where the parts are and how high, nobody tells the
service. But it knows where every program has milled, and above which height there was only air. The
check holds every single move against that (:mod:`core.preview.whereabouts`). The versions before
knew nothing but the last part and guessed what somebody meant, and each of them left a way past the
question.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final

from core.machine.offsets import Offsets

Zero = tuple[float, float, float, float]
"""Wo ein Nullpunkt liegt: X, Y und Z in Maschinenkoordinaten und die Drehung, samt G52 und G92."""
Point = tuple[float, float, float]
"""Eine Lage der Spitze in Maschinenkoordinaten."""

CLEARANCE_MM: Final = 1.0
"""So hoch über dem, was die Spitze berührt, ist sicher Luft."""
AROUND_MM: Final = 5.0
"""So weit um sein eigenes Teil fährt ein Programm auf eigenem Grund."""
BEYOND_MM: Final = 50.0
"""So weit reicht ein anderes Teil vielleicht noch über alles hinaus, was daran gefräst ist: Eine
Nut an der vorderen Kante verrät nicht, wie breit es ist."""
OVERLAP_MM: Final = 15.0
"""So weit überdecken sich zwei Schnitte höchstens, wenn ihre Teile nebeneinander stehen."""
LOWER_MM: Final = 0.5
"""So viel tiefer darf es sein. Zwei Schraubstöcke sind nie genau gleich hoch."""
MOST_AREAS: Final = 30
"""So viele Rechtecke je Arbeitsplatz. Danach wachsen die nächsten zusammen."""
MOST_PLACES: Final = 60
"""So viele Teile. Jede Kopie in einem Nest zählt einzeln."""
MOST_WAYS: Final = 60
_SAME_WAY_MM: Final = 2.0
"""So weit neben einem Weg ist es noch derselbe."""
_BESIDE_AN_EDGE_MM: Final = 15.0
"""So weit steht die Mitte eines Werkzeugs höchstens neben der Kante, die es berührt. Weiter weg ist
ein Laserkreuz neben der Spindel."""
_SAME_MM: Final = 0.01
_EVERYWHERE: Final = (-math.inf, math.inf)


@dataclass(frozen=True)
class Area:
    """Ein Rechteck in X und Y, in Maschinenkoordinaten."""

    x: tuple[float, float]
    y: tuple[float, float]
    is_edge: bool = False
    """Hier hat nur ein Programm davor gefräst, von einem anderen Nullpunkt aus. So weit reicht das
    Teil wohl. Ob dort wirklich dieses steht und nicht das daneben, weiß aber niemand."""
    is_one: bool = False
    """Eine Bahn ging außen herum. Hier steht dann ein einziges Teil. Wer eine Fläche plant, hat
    vielleicht zwei nebeneinander."""

    @classmethod
    def around(cls, *places: Sequence[float]) -> Area:
        """Nenne das kleinste Rechteck um diese Stellen."""
        x, y = ([place[axis] for place in places] for axis in range(2))
        return cls((min(x), max(x)), (min(y), max(y)))

    @classmethod
    def around_all(cls, areas: Iterable[Area]) -> Area:
        """Nenne das kleinste Rechteck um diese Rechtecke."""
        return cls.around(*(corner for area in areas for corner in area.corners))

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> Area:
        """Lies es aus JSON."""
        (x_min, x_max), (y_min, y_max) = document["x"], document["y"]
        return cls(
            (float(x_min), float(x_max)),
            (float(y_min), float(y_max)),
            bool(document.get("is_edge", False)),
            bool(document.get("is_one", False)),
        )

    @property
    def corners(self) -> tuple[tuple[float, float], tuple[float, float]]:
        """Nenne zwei Ecken, die sich gegenüberliegen."""
        return (self.x[0], self.y[0]), (self.x[1], self.y[1])

    @property
    def size_mm(self) -> float:
        """Nenne seinen halben Umfang. So hat auch eine Linie eine Größe."""
        return (self.x[1] - self.x[0]) + (self.y[1] - self.y[0])

    def joined_with(self, other: Area) -> Area:
        """Nenne das kleinste Rechteck um beide. Liegt eines im anderen, bleibt es, was dieses
        ist."""
        both = Area.around_all((self, other))
        is_one = any(one.is_one and one.holds(both) for one in (self, other))
        return replace(both, is_edge=self.is_edge, is_one=is_one)

    def grown_by(self, other: Area) -> float:
        """Nenne, wie viel größer beide zusammen sind als das größere davon."""
        # Ausgeschrieben, denn das läuft für jeden Schnitt eines Programms dreißigmal.
        (x_min, x_max), (y_min, y_max) = self.x, self.y
        (x_low, x_high), (y_low, y_high) = other.x, other.y
        both_mm = max(x_max, x_high) - min(x_min, x_low) + max(y_max, y_high) - min(y_min, y_low)
        return both_mm - max(x_max - x_min + y_max - y_min, x_high - x_low + y_high - y_low)

    def holds(self, other: Area) -> bool:
        """Melde, ob das andere ganz darin liegt."""
        return Area.around_all((self, other)).size_mm <= self.size_mm + _SAME_MM

    def apart_from(self, other: Area) -> float:
        """Nenne, wie weit das andere davon weg liegt, in der weiteren der beiden Achsen."""
        return max(
            max(one[0] - two[1], two[0] - one[1], 0.0)
            for one, two in ((self.x, other.x), (self.y, other.y))
        )

    def wider(self, width_mm: float) -> Area:
        """Nenne dasselbe, an jeder Seite um so viel breiter."""
        (x_min, x_max), (y_min, y_max) = self.x, self.y
        return Area((x_min - width_mm, x_max + width_mm), (y_min - width_mm, y_max + width_mm))

    def without_overrun(self, overrun_mm: tuple[float, float]) -> Area:
        """Nenne dasselbe ohne den Überlauf an seinen Enden: So weit fährt ein Fräser dort in X und
        in Y über das Teil hinaus. Eine Bahn, die kürzer ist, als er breit ist, liegt ganz darauf.
        """
        x, y = (
            (low + over_mm, high - over_mm) if high - low > 2 * over_mm else (low, high)
            for (low, high), over_mm in zip((self.x, self.y), overrun_mm, strict=True)
        )
        return replace(self, x=x, y=y)

    def has(self, place: Sequence[float]) -> bool:
        """Melde, ob eine Stelle darin liegt."""
        (x_min, x_max), (y_min, y_max) = self.x, self.y
        return (
            x_min - _SAME_MM <= place[0] <= x_max + _SAME_MM
            and y_min - _SAME_MM <= place[1] <= y_max + _SAME_MM
        )

    def minus(self, hole: Area) -> list[Area]:
        """Nenne, was davon außerhalb des anderen liegt: höchstens links, rechts, vorn und hinten
        ein Rechteck."""
        (x_min, x_max), (y_min, y_max) = self.x, self.y
        x, y = (max(x_min, hole.x[0]), min(x_max, hole.x[1])), hole.y
        if x[0] > x[1] or y[0] > y_max or y[1] < y_min:
            return [self]
        beside = [replace(self, x=one) for one in ((x_min, x[0]), (x[1], x_max))]
        ahead = [replace(self, x=x, y=one) for one in ((y_min, y[0]), (y[1], y_max))]
        return [
            *(one for one in beside if one.x[1] - one.x[0] > _SAME_MM),
            *(one for one in ahead if one.y[1] - one.y[0] > _SAME_MM),
        ]

    def common_with(self, other: Area) -> Area | None:
        """Nenne, was in beiden liegt. ``None``: Nichts."""
        x, y = (
            (max(one[0], two[0]), min(one[1], two[1]))
            for one, two in ((self.x, other.x), (self.y, other.y))
        )
        return None if x[0] > x[1] or y[0] > y[1] else Area(x, y)

    def is_same_spot(self, other: Area) -> bool:
        """Melde, ob beide an derselben Stelle liegen.

        SAFETY: Two parts side by side are milled around, and both cutters pass through the same
        gap. So a narrow strip does not count: Of the smaller one at least half has to lie in the
        other.
        """
        return all(
            min(one[1], two[1]) - max(one[0], two[0])
            >= min(one[1] - one[0], two[1] - two[0]) / 2 - _SAME_MM
            for one, two in ((self.x, other.x), (self.y, other.y))
        )

    def leaves_no_room_for(self, other: Area) -> bool:
        """Melde, ob hier ein anderes Teil steht als dort: Beide überdecken sich, und dieses ragt
        heraus.

        Two parts do not stand in the same place. SAFETY: But what is milled may reach a bit beyond
        its part, with a way into the cut for example.
        """
        overlap_mm = [
            min(one[1], two[1]) - max(one[0], two[0])
            for one, two in ((self.x, other.x), (self.y, other.y))
        ]
        is_there = self.is_same_spot(other) or min(overlap_mm) >= OVERLAP_MM
        return is_there and not other.wider(AROUND_MM).holds(self)

    def swallows(self, other: Area) -> bool:
        """Melde, ob das andere wenigstens zur Hälfte darin liegt."""
        return all(
            min(one[1], two[1]) - max(one[0], two[0]) >= (two[1] - two[0]) / 2 - _SAME_MM
            for one, two in ((self.x, other.x), (self.y, other.y))
        )


def grounds_of(areas: Iterable[Area]) -> list[Area]:
    """Fasse zusammen, was so nah beieinander liegt, dass dazwischen kein anderes Teil steht."""
    found: list[Area] = []
    for area in areas:
        near, far = [area], []
        for one in found:
            (near if one.apart_from(area) <= BEYOND_MM else far).append(one)
        found = [*far, Area.around_all(near)]
    return found


def grounds_beside(other: WorkPlace, areas: Iterable[Area], inside: Iterable[Area]) -> list[Area]:
    """Fasse sie ebenso zusammen, aber nicht über das andere Teil hinweg, falls es dazwischen steht.

    ``inside``: Davon liegt das sicher auf dem eigenen Teil und nicht nur dicht daneben.

    SAFETY: The gap between two flat parts may hold a narrow high one, with a zero point of its own.
    Perhaps it sticks out in front, and only its holes lie between them (B-341, B-354). Whoever
    clamps one part after the other in the same vice has them all at one corner.
    """
    single = list(areas)
    if any(area.wider(AROUND_MM).has(other.zero) for area in inside):
        return grounds_of(single)
    return [
        one
        for ground in grounds_of(single)
        for one in (
            [area for area in single if ground.holds(area)]
            if ground.has(other.zero) or any(ground.holds(spot) for spot in other.areas)
            else [ground]
        )
    ]


def gathered(areas: Iterable[Area]) -> tuple[Area, ...]:
    """Fasse zusammen, was ineinander liegt, und behalte höchstens ``MOST_AREAS``.

    SAFETY: Never across a wide gap, for another part may stand there (B-339). If there are too many
    of them, the two closest ones become one. And what is only an edge does not become own ground,
    nor the other way round (B-350).
    """
    found: list[Area] = []
    for area in areas:
        grown = [
            (one.grown_by(area), at) for at, one in enumerate(found) if one.is_edge == area.is_edge
        ]
        least_mm, at = min(grown, default=(0.0, -1))
        is_full = len(found) >= MOST_AREAS
        if at >= 0 and (least_mm <= _SAME_MM or (is_full and least_mm <= BEYOND_MM)):
            found[at] = found[at].joined_with(area)
            continue
        if is_full:
            one, two = closest(found)
            found[one] = found[one].joined_with(found.pop(two))
        found.append(area)
    return tuple(found)


def closest(areas: Sequence[Area]) -> tuple[int, int]:
    """Nenne die zwei einer Art, die zusammen am wenigsten größer werden, das vordere zuerst."""
    return min(
        (
            (one, two)
            for two in range(len(areas))
            for one in range(two)
            if areas[one].is_edge == areas[two].is_edge
        ),
        key=lambda pair: areas[pair[0]].grown_by(areas[pair[1]]),
    )


@dataclass(frozen=True)
class Leg:
    """Ein gerades Stück vom Weg der Spitze."""

    line: int
    begin: Point
    end: Point
    radius_mm: float = 0.0
    """So breit ist das Werkzeug zu jeder Seite."""
    tool: int | None = None
    """Dieses Werkzeug steckt, und in der Tabelle hat es keine Länge. Die Höhen sind dann die der
    Spindelnase und nur mit demselben Werkzeug zu vergleichen."""
    is_anywhere: bool = False
    """Es sind viele Stücke irgendwo in dem Rechteck zwischen ``begin`` und ``end``, keines tiefer
    als diese beiden."""

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> Leg:
        """Lies es aus JSON."""
        return cls(
            int(document["line"]),
            _point_from(document["begin"]),
            _point_from(document["end"]),
            float(document["radius_mm"]),
            _number_from(document["tool"]),
            bool(document["is_anywhere"]),
        )

    @property
    def lowest_mm(self) -> float:
        """Nenne, wie tief die Spitze dabei kommt."""
        return min(self.begin[2], self.end[2])

    def within(self, area: Area) -> Leg | None:
        """Nenne das Stück davon, das über diesem Rechteck liegt. ``None``: Es führt vorbei."""
        begin, end = self.begin, self.end
        if self.is_anywhere:
            box = Area.around(begin, end)
            x = max(box.x[0], area.x[0]), min(box.x[1], area.x[1])
            y = max(box.y[0], area.y[0]), min(box.y[1], area.y[1])
            if x[0] > x[1] or y[0] > y[1]:
                return None
            return replace(self, begin=(x[0], y[0], begin[2]), end=(x[1], y[1], end[2]))
        entry, exit_ = 0.0, 1.0
        for (low, high), here, there in zip((area.x, area.y), begin, end, strict=False):
            if here == there:
                if not low <= here <= high:
                    return None
                continue
            one, other = (low - here) / (there - here), (high - here) / (there - here)
            entry, exit_ = max(entry, min(one, other)), min(exit_, max(one, other))
        if entry > exit_:
            return None
        return replace(self, begin=self._at(entry), end=self._at(exit_))

    def _at(self, share: float) -> Point:
        (x, y, z), (x_end, y_end, z_end) = self.begin, self.end
        return x + (x_end - x) * share, y + (y_end - y) * share, z + (z_end - z) * share

    def without_its_end(self, length_mm: float) -> Leg:
        """Nenne das Stück davor, das so weit vor seinem Ende aufhört."""
        way_mm = math.dist(self.begin[:2], self.end[:2])
        return replace(self, end=self._at(1.0 - length_mm / way_mm if way_mm > length_mm else 0.0))

    def goes_along(self, way: Leg) -> bool:
        """Melde, ob es dort verläuft, wo ein anderes schon verlief, mit keinem breiteren Werkzeug
        und nicht tiefer."""
        return (
            (self.tool, self.is_anywhere) == (way.tool, way.is_anywhere)
            and self.radius_mm <= way.radius_mm + _SAME_MM
            and all(
                Area.around(there).wider(_SAME_WAY_MM).has(here) and here[2] >= there[2] - LOWER_MM
                for here, there in ((self.begin, way.begin), (self.end, way.end))
            )
        )

    def joined_with(self, other: Leg) -> Leg:
        """Fasse beide zusammen: irgendwo hier, so tief wie das tiefere."""
        ends = (self.begin, self.end, other.begin, other.end)
        (x_min, y_min), (x_max, y_max) = Area.around(*ends).corners
        lowest_mm = min(end[2] for end in ends)
        return Leg(
            self.line,
            (x_min, y_min, lowest_mm),
            (x_max, y_max, lowest_mm),
            max(self.radius_mm, other.radius_mm),
            self.tool,
            is_anywhere=True,
        )


@dataclass(frozen=True)
class Program:
    """Ein Programm, an seinem Inhalt zu erkennen.

    SAFETY: Many save every part under the same name. What the last „job.ngc“ passed without harm,
    this one may hit (B-306).
    """

    name: str
    digest: str = ""

    @classmethod
    def of(cls, name: str, content: bytes) -> Program:
        """Nenne es mit seiner Prüfsumme."""
        return cls(name, hashlib.sha256(content).hexdigest()[:16])

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> Program:
        """Lies es aus JSON."""
        return cls(str(document["name"]), str(document["digest"]))


@dataclass(frozen=True)
class WorkPlace:
    """Hier steht wohl ein Teil: Ein Programm hat daran gefräst, oder jemand hat daran genullt."""

    system: int
    """1 für G54 bis 9 für G59.3"""
    zero: Zero
    areas: tuple[Area, ...]
    """Hier wurde gefräst, oder hier stand das Werkzeug beim Nullen."""
    free_above_mm: float | None = None
    """Ab dieser Höhe der Spitze war dort Luft. ``None``: Das weiß niemand."""
    solid_until_mm: float | None = None
    """Höchstens bis hierher reicht es, soweit man es den Schnitten ansieht."""
    top_mm: float | None = None
    """Hier ist seine Oberseite: Dort hat jemand genullt, oder der Nullpunkt liegt darauf. ``None``:
    Das weiß niemand. Es gilt nur am selben Nullpunkt, denn dort ist es fast immer dasselbe Teil."""
    tool: int | None = None
    """Beides gilt nur mit diesem Werkzeug, siehe :attr:`Leg.tool`."""
    program: Program | None = None
    """Dieses hat hier zuletzt gefräst. ``None``: Zuletzt hat hier jemand genullt."""
    is_outlined: bool = True
    """``False``: Hier hat jemand nur genullt. Wie weit das Teil reicht, weiß dann niemand."""
    reaches_zero: bool = True
    """``False``: Am Nullpunkt steht ein anderes. Von dort aus ist es nur auch gefräst."""
    radius_mm: float = 0.0
    """So breit war zu jeder Seite das schmalste Werkzeug, das hier gefräst hat."""
    overrun_mm: tuple[float, float] = (0.0, 0.0)
    """So weit reichen die Bahnen des breitesten in X und in Y vielleicht über das Teil hinaus."""
    edge_mm: float | None = None
    """So hoch stand die Spitze höchstens, als jemand hier zuletzt X oder Y nullte. ``None``: Das
    war noch nicht, oder inzwischen hat hier ein Programm gefräst."""
    flank_mm: float | None = None
    """Und so hoch, als sie dabei eine Kante mit ihrer Seite berührte. Bis dorthin reicht das Teil
    also. Wer X und Y von oben anpeilt, sagt das nicht."""
    is_z_set: bool = False
    """Hier hat jemand auch Z genullt. Bis dahin richtet er sein Teil noch ein."""
    z_set_at: tuple[float, float] | None = None
    """Und dort stand die Spitze dabei. ``None``: Das weiß niemand."""
    begun_mm: float | None = None
    """So hoch begann es hier, weit auf einmal hinabzugehen. Kein Schnitt zeigt dann, ob das Teil
    bis dorthin reicht. ``None``: Das tat es nicht."""
    is_zero_reached: bool = True
    """``False``: Bis zu seinem Nullpunkt kam hier nie eine Spitze hinauf, selbst ganz oben nicht.
    Dann liegt er auf keinem Teil. Meist ist Z noch nie genullt."""

    @property
    def spots(self) -> list[tuple[float, float]]:
        """Nenne, wo ein Bediener es auf dem Tisch wiederfindet: die Mitte von allem, was nah
        beieinander liegt, in X und Y der Maschine.

        SAFETY: From one zero point a program may mill two parts. In the middle between them there
        is nothing, and whoever looks there believes that both are gone.
        """
        own = [area for area in self.areas if not area.is_edge] or self.areas
        middles = [
            ((ground.x[0] + ground.x[1]) / 2.0, (ground.y[0] + ground.y[1]) / 2.0)
            for ground in grounds_of(own)
        ]
        return sorted(middles) or [(self.zero[0], self.zero[1])]

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> WorkPlace:
        """Lies es aus JSON."""
        program = document["program"]
        return cls(
            int(document["system"]),
            _zero_from(document["zero"]),
            tuple(map(Area.from_document, document["areas"])),
            _height_from(document["free_above_mm"]),
            _height_from(document["solid_until_mm"]),
            _height_from(document["top_mm"]),
            _number_from(document["tool"]),
            None if program is None else Program.from_document(program),
            bool(document["is_outlined"]),
            bool(document["reaches_zero"]),
            float(document["radius_mm"]),
            _overrun_from(document),
            _height_from(document.get("edge_mm")),
            _height_from(document.get("flank_mm")),
            bool(document.get("is_z_set", False)),
            _spot_from(document.get("z_set_at")),
            _height_from(document.get("begun_mm")),
            bool(document.get("is_zero_reached", True)),
        )

    def reach(self, radius_mm: float = 0.0) -> Area:
        """Nenne, wo die Mitte eines Werkzeugs dem Teil zu nahe kommt.

        SAFETY: A plate with one hole in its middle is larger than the hole. So the part goes on to
        its zero point, and a bit beyond everything. And from a corner that somebody has touched it
        may go anywhere.
        """
        if not self.is_outlined:
            return Area(_EVERYWHERE, _EVERYWHERE)
        return Area.around_all((*self.areas, *self.corner)).wider(BEYOND_MM + radius_mm)

    @property
    def height_mm(self) -> float | None:
        """Nenne, ab welcher Höhe dort Luft ist, und weiß das niemand, wie hoch das Teil mindestens
        ist. ``None``: Auch das nicht, oder nur der Nullpunkt sagt es, und der liegt nicht darauf.
        """
        if not self.is_zero_reached:
            return None
        heights = (self.free_above_mm, self.top_mm, self.solid_until_mm)
        return next((height for height in heights if height is not None), None)

    @property
    def corner(self) -> tuple[Area, ...]:
        """Nenne seinen Nullpunkt, falls es bis dorthin reicht."""
        return (Area.around(self.zero),) if self.reaches_zero else ()

    @property
    def places_in_it(self) -> list[Area]:
        """Nenne, wo sicher dieses Teil steht. Wer außen herum oder mit einem Messerkopf fräst,
        fährt weit daneben."""
        return [area.without_overrun(self.overrun_mm) for area in self.areas]

    @property
    def places(self) -> list[Area]:
        """Nenne, wo wohl dieses Teil steht und kein anderes.

        SAFETY: A face mill runs far over its edges, and there the next one may stand. That one is
        not gone only because its holes lie under the way (B-342).
        """
        return [area.without_overrun(less_around(self.overrun_mm)) for area in self.areas]

    def told_beyond(self, other: WorkPlace) -> tuple[Area, ...]:
        """Nenne seine Stellen ohne die, die neben denen des anderen nichts mehr über das Teil
        sagen, siehe :func:`is_mere_overrun`."""
        if self.radius_mm <= other.radius_mm:
            return self.areas
        return tuple(
            area
            for area, inside in zip(self.areas, self.places_in_it, strict=True)
            if not is_mere_overrun(inside, other.areas)
        )

    def solid(self, radius_mm: float) -> list[Area]:
        """Nenne, wo die Mitte eines Werkzeugs das trifft, was hier gefräst oder berührt ist.

        Um eine einzelne Stelle herum ist das so weit, wie es breit ist, sonst so viel, wie es
        breiter ist als das Werkzeug von damals: Eine Kontur liegt schon neben dem Teil.
        """
        wider_mm = max(0.0, radius_mm - self.radius_mm)
        return [area.wider(wider_mm if area.size_mm else radius_mm) for area in self.areas]

    def air_for(self, leg: Leg, *, is_from_here: bool = False) -> float | None:
        """Nenne, ab welcher Höhe dort für dieses Werkzeug Luft war. ``None``: Das weiß niemand.

        ``is_from_here``: Das Stück Weg zählt vom selben Nullpunkt. Dann genügt es, höher zu sein
        als das Teil: Zwei Programme fahren oft verschieden hoch darüber.
        """
        if self.tool != leg.tool:
            return None
        top_mm = self.top_mm if is_from_here else None
        if top_mm is None or self.free_above_mm is None:
            return self.free_above_mm if top_mm is None else top_mm
        return min(self.free_above_mm, top_mm)

    def is_at(self, system: int, zero: Zero) -> bool:
        """Melde, ob dieses Teil an diesem Nullpunkt steht. Hat nur jemand genullt, vielleicht Z
        zuerst, lagen X und Y dabei noch woanders."""
        is_for_it = self.program is None and self.system == system and not self.is_outlined
        x, y = zero[:2] if is_for_it else self.zero[:2]
        return is_same_zero((x, y, *self.zero[2:]), zero)

    def may_be(self, own: WorkPlace) -> bool:
        """Melde, ob das vielleicht dasselbe Teil ist wie das eigene, nur von einem anderen
        Nullpunkt aus gefräst.

        SAFETY: After the first program of a job comes the second, with a zero point of its own. The
        part is still there, and it bears the name of the first. It may reach this far beyond both.
        """
        return any(
            here.apart_from(there) <= BEYOND_MM for here in self.places for there in own.places
        )

    def is_at_one_of(self, zeros: Collection[tuple[int, Zero]]) -> bool:
        """Melde, ob es an einem dieser Nullpunkte steht, jeweils mit seinem System."""
        return any(self.is_at(system, zero) for system, zero in zeros)

    def is_missed_by(self, leg: Leg, within: Area | None = None) -> bool:
        """Melde, ob ein Stück Weg daran vorbeiführt oder darüber hinweg."""
        part = leg.within(self.reach(leg.radius_mm) if within is None else within)
        if part is None:
            return True
        air_mm = self.air_for(leg)
        return air_mm is not None and part.lowest_mm >= air_mm - LOWER_MM

    def is_below(self, leg: Leg) -> bool:
        """Melde, ob ein Stück Weg höher liegt als dieses Teil. Dort ist dann höchstens etwas, was
        es hält.

        SAFETY: A cut does not show how high it is. The first contour may go 40 mm deep at once.
        """
        if self.solid_until_mm is None or self.top_mm is None or self.tool != leg.tool:
            return False
        return leg.lowest_mm >= max(self.solid_until_mm, self.top_mm + CLEARANCE_MM)

    def is_milled_below(self, leg: Leg) -> bool:
        """Melde, ob ein Stück Weg über allem liegt, was hier gefräst ist, und über dem Nullpunkt,
        falls der auf dem Teil liegt."""
        if self.solid_until_mm is None or self.tool != leg.tool:
            return False
        if self.top_mm is not None:
            return leg.lowest_mm >= self.zero[2] + CLEARANCE_MM
        begun_mm = self.solid_until_mm if self.begun_mm is None else self.begun_mm
        return leg.lowest_mm >= max(self.solid_until_mm, begun_mm)

    def without(self, milled: Area, corner: Iterable[Area] = ()) -> WorkPlace | None:
        """Nenne, was davon noch dasteht, wenn hier ein anderes gefräst ist. ``None``: Nichts mehr.
        ``corner``: Der Nullpunkt des anderen, falls es bis dorthin reicht.

        SAFETY: From one zero point a program may mill parts in two vices. Whoever puts another one
        into the right vice leaves the high one in the left where it is (B-306). The same goes for
        two that are faced in one go: What lies further off than the new part may reach still stands
        (B-338). And if the new one lies only where a face mill has run over the edge of this one,
        this one has lost nothing but its overrun (B-351).
        """
        near = _around_cut(milled, corner)
        left: tuple[Area, ...] = ()
        for area, inside in zip(self.areas, self.places, strict=True):
            if area.is_one and milled.leaves_no_room_for(inside):
                continue
            if milled.is_same_spot(inside):
                left += tuple(inside.minus(near))
            else:
                left += (inside if milled.is_same_spot(area) else area,)
        if left == self.areas:
            return self
        # Woran jemand nur genullt hat, ist ein Teil, auch wenn er es an drei Kanten berührt hat.
        return self.only(left) if left and self.is_outlined else None

    def edges_of(self, other: WorkPlace) -> list[Area]:
        """Nenne, was :meth:`without` vom anderen wegnimmt und was jetzt wohl zu diesem gehört.

        SAFETY: Whoever drills a part from a second zero point, or turns it over, mills only a few
        spots of it. Where its edges are, only the program before has shown (B-350).
        """
        if self.is_second_height_of(other):
            return []
        return [
            piece
            for milled in self.places
            for inside in other.places
            if milled.is_same_spot(inside)
            and not (inside.is_one and milled.leaves_no_room_for(inside))
            and (piece := inside.common_with(_around_cut(milled, self.corner))) is not None
        ]

    def reaching(self, edges: Sequence[Area], radius_mm: float) -> WorkPlace:
        """Nenne dieses Teil samt diesen Rändern, gefräst mit einem so breiten Werkzeug."""
        if not edges:
            return self
        return replace(
            self,
            areas=_with_edges(self.areas, (replace(edge, is_edge=True) for edge in edges)),
            radius_mm=min(self.radius_mm, radius_mm),
        )

    def without_edges(self) -> WorkPlace:
        """Nenne davon nur, woran von diesem Nullpunkt aus jemand gearbeitet hat.

        SAFETY: Only there surely stands this part. Two were faced in one go, and the right one is
        another one now: What it gets as its edges lies on the left one as well (B-350).
        """
        return replace(self, areas=tuple(area for area in self.areas if not area.is_edge))

    def before(self, other: WorkPlace) -> WorkPlace | None:
        """Nenne, was davon noch dasteht, seit am selben Nullpunktsystem das andere genullt oder
        gefräst ist. ``None``: Nichts mehr.

        Whoever has zeroed anew has another part in front of him, and that one stands where he has
        touched and milled it. SAFETY: The one before may still stand beside it. And after the
        first touch at the new one, X and Y still count from the corner of the one before.
        """
        if self.system != other.system or is_same_zero(self.zero, other.zero):
            return self
        corner = () if other.program is None else other.corner
        own = other.without_edges()
        inside = (*own.places_in_it, *corner)
        return self.clear_of(grounds_beside(self, (*own.areas, *corner), inside))

    def clear_of(self, grounds: Iterable[Area]) -> WorkPlace | None:
        """Nenne, was davon nicht auf diesem Grund steht. ``None``: Nichts.

        SAFETY: From a large one only what the new one may reach is gone, see :meth:`without`: Both
        of them may be small and stand where a plate has been (B-353).
        """
        there = list(grounds)
        left: tuple[Area, ...] = ()
        for area, inside in zip(self.areas, self.places_in_it, strict=True):
            pieces = [area]
            for ground in there:
                if not ground.is_same_spot(inside):
                    continue
                if area.is_one:
                    pieces = []
                else:
                    near = ground.wider(BEYOND_MM)
                    pieces = [piece for one in pieces for piece in one.minus(near)]
            left += tuple(pieces)
        if left == self.areas:
            return self
        return self.only(left) if left and self.is_outlined else None

    def only(self, areas: tuple[Area, ...], beside: tuple[Area, ...] = ()) -> WorkPlace:
        """Nenne davon nur diese Stellen. Die anderen und ``beside`` gehören zu einem anderen Teil.
        Am Nullpunkt steht das, was ihm am nächsten liegt."""
        zero = Area.around(self.zero)
        nearest = min((*self.areas, *beside), key=lambda area: area.apart_from(zero))
        is_there = nearest in areas or any(area.has(self.zero) for area in areas)
        return replace(self, areas=areas, reaches_zero=self.reaches_zero and is_there)

    def takes_over(self, other: WorkPlace) -> bool:
        """Melde, ob hier jetzt dieses Teil steht und nicht mehr das andere, oder ob beide eines
        sind."""
        if other.program is None and self.is_set_up_with(other) and self.is_touched_by(other):
            return True
        if other.program is None:
            return all(any(one.swallows(area) for one in self.areas) for area in other.areas)
        return is_same_zero(self.zero, other.zero) and self.apart_from(other) <= BEYOND_MM

    def is_second_height_of(self, other: WorkPlace) -> bool:
        """Melde, ob beides ein Teil ist und hier nur ein zweiter Nullpunkt liegt, tiefer an genau
        derselben Ecke. Höher oder ein wenig daneben steht das nächste im selben Schraubstock."""
        here_mm, there_mm = self.free_above_mm, other.free_above_mm
        is_lower = here_mm is not None and there_mm is not None and here_mm < there_mm - LOWER_MM
        is_there = self.system != other.system and is_same_corner(self.zero, other.zero)
        return is_there and is_lower

    def is_set_up_with(self, touched: WorkPlace) -> bool:
        """Melde, ob diese Berührung beim Einrichten dieses Teils dazugehört."""
        return _is_near(self, touched) or touched.is_at(self.system, self.zero)

    def apart_from(self, other: WorkPlace) -> float:
        """Nenne, wie nah eine Stelle davon einer vom anderen kommt."""
        return min(one.apart_from(two) for one in self.areas for two in other.areas)

    def is_touched_by(self, other: WorkPlace) -> bool:
        """Melde, ob jemand wohl an diesem Teil genullt hat.

        SAFETY: From its zero point a program may mill at the part beside only. That one is lower
        then, and nobody but who has touched the high one says how high it is.
        """
        apart_mm = self.apart_from(other)
        if apart_mm <= AROUND_MM + self.radius_mm:
            return True
        if apart_mm > BEYOND_MM or self.tool != other.tool or not self.reaches_zero:
            return False
        return _higher(self.free_above_mm, other.free_above_mm) in (None, self.free_above_mm)

    def outlined_by(self, others: Iterable[WorkPlace], *, is_finished: bool) -> WorkPlace:
        """Nenne dieses Teil und wie weit es reicht, falls von seinem Nullpunkt aus gefräst ist.

        SAFETY: From there a program may mill at another part only. How high this one is still says
        nobody but who has touched it.
        """
        here = [] if self.is_outlined else [one for one in others if one.is_set_up_with(self)]
        near = [one for one in here if one.is_touched_by(self)]
        if not near:
            return replace(self, is_outlined=True) if here and is_finished else self
        return replace(
            self,
            zero=near[0].zero,
            areas=gathered((*self.areas, *(area for one in near for area in one.areas))),
            is_outlined=True,
            radius_mm=min(one.radius_mm for one in near),
            overrun_mm=wider_of(one.overrun_mm for one in near),
        )

    def _top_like(self, touched: WorkPlace) -> float | None:
        """Nenne die Oberseite, an der jemand genullt hat, falls sie auch hier gilt.

        SAFETY: Whoever has milled above it was at another part as well, and that one is higher. And
        whoever has cut a plate through at once has perhaps touched the table beside it (B-343). In
        the middle of what is milled there was the part.
        """
        if touched.top_mm is None or self.solid_until_mm is None:
            return None
        at = touched.z_set_at
        is_on_it = at is not None and any(area.has(at) for area in self.places_in_it)
        is_one = self.solid_until_mm <= touched.top_mm + CLEARANCE_MM + _SAME_MM
        return touched.top_mm if is_one and (is_on_it or self.begun_mm is None) else None

    def joined_with(self, other: WorkPlace) -> WorkPlace:
        """Nenne dieses Teil und was von dem anderen, das es übernimmt, noch gilt.

        So weit wie das andere reicht es wohl auch. Und haben zwei Programme am selben Nullpunkt
        gefräst, zählt das vorsichtigere: Vielleicht fuhr es wegen einer Spannpratze so hoch.
        """
        radius_mm = min(self.radius_mm, other.radius_mm) if other.is_outlined else self.radius_mm
        told = [(self, self.told_beyond(other)), (other, other.told_beyond(self))]
        new = replace(
            self,
            areas=_with_edges(
                [area for _, areas in told for area in areas if not area.is_edge],
                [area for _, areas in told for area in areas if area.is_edge],
            ),
            radius_mm=radius_mm,
            overrun_mm=wider_of(one.overrun_mm for one, areas in told if areas),
        )
        if other.program == self.program or not is_same_zero(self.zero, other.zero):
            return new
        new = replace(
            new,
            z_set_at=self.z_set_at or other.z_set_at,
            is_zero_reached=self.is_zero_reached or other.is_zero_reached,
        )
        if self.tool != other.tool:
            return new if other.program is None else replace(new, **_NO_HEIGHTS)
        top_mm = self._top_like(other) if self.top_mm is None else self.top_mm
        if other.program is None:
            return replace(new, top_mm=top_mm)
        free_mm = _higher(self.free_above_mm, other.free_above_mm)
        return replace(
            new,
            free_above_mm=free_mm,
            solid_until_mm=_higher(self.solid_until_mm, other.solid_until_mm),
            begun_mm=_highest((self.begun_mm, other.begun_mm)),
            top_mm=_higher(top_mm, other.top_mm),
            # Danach fragt der Dialog: nach dem, dessen Höhe zählt.
            program=self.program if free_mm == self.free_above_mm else other.program,
        )


@dataclass(frozen=True)
class Meeting:
    """Auf diesem Stück Weg steht vielleicht etwas."""

    leg: Leg
    place: WorkPlace | None = None
    """Dieses Teil. ``None``: Was dort steht, weiß niemand."""
    deeper_mm: float | None = None
    """So viel tiefer kommt die Spitze, als dort Luft war. ``None``: Wo die beginnt, weiß
    niemand."""
    is_own: bool = False
    """Es ist sein eigenes Teil, und später fährt es dort höher."""
    is_early: bool = True
    """Es ist noch auf dem Weg zu seinem Teil. Danach hilft es nicht mehr, woanders zu beginnen."""
    is_done: bool = False
    """Es ist sein eigenes Teil, und es hat daran gefräst. Jetzt zählt ein anderer Nullpunkt."""
    is_at_the_top: bool = False
    """Z steht dabei ganz oben. Höher geht es nicht, und so hilft nur ein anderer Weg."""

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> Meeting:
        """Lies es aus JSON."""
        place, deeper_mm = document["place"], document["deeper_mm"]
        return cls(
            Leg.from_document(document["leg"]),
            None if place is None else WorkPlace.from_document(place),
            None if deeper_mm is None else float(deeper_mm),
            bool(document["is_own"]),
            bool(document["is_early"]),
            bool(document["is_done"]),
            bool(document["is_at_the_top"]),
        )


@dataclass(frozen=True)
class Whereabouts:
    """Wo ein Programm fräst und woran es dabei vorbeifährt, soweit man es seiner Bahn ansieht."""

    places: tuple[WorkPlace, ...] = ()
    """Hier fräst es, ein Eintrag je Nullpunkt."""
    meetings: tuple[Meeting, ...] = ()
    """Danach fragt der Startdialog, der Reihe nach."""
    first_cut: Point | None = None
    """Hier schneidet es zum ersten Mal: Dort steht die Spindel in X und Y, wenn es hinabgeht, und
    so tief kommt die Spitze dort. ``None``: Es schneidet nirgends."""

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> Whereabouts:
        """Lies es aus JSON."""
        first_cut = document["first_cut"]
        return cls(
            tuple(map(WorkPlace.from_document, document["places"])),
            tuple(map(Meeting.from_document, document["meetings"])),
            None if first_cut is None else _point_from(first_cut),
        )


@dataclass(frozen=True)
class DrivenWay:
    """Hier fuhr dieses Programm nach einer Bestätigung schon einmal, bis zu seinem Ende."""

    program: Program
    leg: Leg
    is_own: bool = False
    """Über sein eigenes Teil, bevor es daran fräst. Dort steht es bei jedem Lauf."""

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> DrivenWay:
        """Lies es aus JSON."""
        return cls(
            Program.from_document(document["program"]),
            Leg.from_document(document["leg"]),
            bool(document.get("is_own", False)),
        )


@dataclass(frozen=True)
class WorkPlaces:
    """Alles, was der Service vom Tisch weiß."""

    known: tuple[WorkPlace, ...] = ()
    """Das neueste zuletzt."""
    free_ways: tuple[DrivenWay, ...] = ()
    is_complete: bool = False
    """``False``: Dort steht vielleicht noch mehr, etwa nach einem Update."""
    in_one_go: tuple[int, ...] = field(default=(), compare=False)
    """In diesen Nullpunktsystemen hat jemand Z eben nacheinander genullt, ohne dass dazwischen ein
    Programm lief. Dann steckt wohl noch derselbe Fräser. Nach einem Neustart weiß das niemand."""

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> WorkPlaces:
        """Lies es aus JSON."""
        return cls(
            tuple(map(WorkPlace.from_document, document["known"])),
            tuple(map(DrivenWay.from_document, document["free_ways"])),
            bool(document["is_complete"]),
        )

    def is_free(self, leg: Leg) -> bool:
        """Melde, ob auf diesem Weg schon einmal nichts stand und seither nichts dazukam."""
        return any(leg.goes_along(way.leg) for way in self.free_ways)

    def with_begun(
        self, work: Whereabouts | None, program: Program, *, has_looked: bool
    ) -> WorkPlaces:
        """Nenne, was gilt, sobald ein Programm läuft. ``None``: Wo es fräst, weiß niemand.

        SAFETY: Its own parts and all of those before. If it is stopped at once, they still stand
        there. ``has_looked``: He has just confirmed that nothing unknown is in its way.
        """
        if work is None:
            return replace(self, is_complete=False, in_one_go=())
        own = _done_by(program, work)
        places = self._places_with(own, lambda place: place.program == program)
        return WorkPlaces(
            tuple(place.outlined_by(own, is_finished=False) for place in places),
            self._ways_past(own, program),
            self.is_complete or has_looked,
        ).kept()

    def with_finished(self, work: Whereabouts, program: Program) -> WorkPlaces:
        """Nenne, was gilt, wenn es bis zu seinem Ende gelaufen ist.

        Wo es selbst gefräst hat, steht jetzt sein Teil. Und wo es nach einer Bestätigung unversehrt
        vorbeikam, ist der Weg frei.
        """
        # SAFETY: What it mills itself stands there again next time. A dry run without the parts
        # does not show that the way over them is free (B-340, B-352).
        driven = tuple(
            DrivenWay(program, meeting.leg, meeting.is_own)
            for meeting in work.meetings
            if not meeting.is_own or (meeting.place and meeting.place.is_milled_below(meeting.leg))
        )
        before = (way for way in self.free_ways if way not in driven)
        own = _done_by(program, work)
        places = self._places_with(own, lambda _: True)
        return WorkPlaces(
            tuple(place.outlined_by(own, is_finished=True) for place in places),
            (*before, *driven)[-MOST_WAYS:],
            self.is_complete,
        ).kept()

    def with_zero_taken_back(self, system: int) -> WorkPlaces:
        """Nenne, was gilt, wenn jemand ein Nullen in diesem Nullpunktsystem zurücknimmt.

        SAFETY: Beside the high part he has pressed Z instead of X. Where the tip stood is not its
        top then. And how high it was known to be before, that zeroing has replaced (B-329).
        """
        return replace(
            self,
            known=tuple(
                replace(place, **_NO_HEIGHTS)
                if place.system == system and place.program is None
                else place
                for place in self.known
            ),
            in_one_go=tuple(one for one in self.in_one_go if one != system),
        )

    def without(self, gone: Collection[WorkPlace]) -> WorkPlaces:
        """Nenne, was gilt, wenn diese Teile nicht mehr auf dem Tisch stehen.

        SAFETY: Only these, and nobody claims that there is air now. What somebody has milled or
        touched since then is not among them any more, so it stays. And whoever does not know what
        else stands there still asks for it.
        """
        return replace(self, known=tuple(place for place in self.known if place not in gone))

    def kept(self) -> WorkPlaces:
        """Nenne davon so viele, wie er sich merkt.

        SAFETY: What it has to forget still stands on the table (B-333).
        """
        if len(self.known) <= MOST_PLACES:
            return self
        return replace(self, known=self.known[-MOST_PLACES:], is_complete=False)

    def with_touch(
        self,
        system: int,
        zero: Zero,
        tip: Point,
        *,
        is_top: bool,
        is_edge: bool = False,
        radius_mm: float = 0.0,
        tool: int | None = None,
    ) -> WorkPlaces:
        """Nenne, was gilt, wenn jemand eben mit dem Werkzeug genullt hat.

        ``is_top``: In Z. Dann steht die Spitze auf dem Teil oder auf einem Endmaß darauf. Sonst
        bleibt, was von seiner Höhe bekannt war. ``is_edge``: Sie berührt eine Kante mit ihrer
        Seite. Dann steht sie tiefer als die Oberseite, siehe :func:`is_beside_an_edge`.

        SAFETY: Only the part at this very spot gets the new height. Whoever sets G55 with the tool
        on the high part of G54 does not take that one off the table. And from one zero point a
        program may have milled a second part, which is as high as before.
        """
        new = WorkPlace(
            system,
            zero,
            (Area.around(tip),),
            tool=tool,
            is_outlined=False,
            is_zero_reached=is_top,
        )
        here: list[WorkPlace] = []
        others: list[WorkPlace] = []
        for place in self.known:
            near: tuple[Area, ...] = ()
            if place.system == system:
                extent = _extent_of(place, self.known)
                near = _touched_with(new, place, extent, radius_mm)
            far = tuple(area for area in place.areas if area not in near)
            if near:
                here.append(place.only(near))
            if far:
                others.append(place.only(far, new.areas) if place.system == system else place)
        # Wer Z zuerst nullt, hat schon gezeigt, wie hoch das Teil ist, auch wenn X und Y da noch
        # von woanders zählten. Genauer als jedes Programm davor.
        first = [one for one in others if one.program is None and one.is_at(system, zero)]
        shown = sorted((*reversed(here), *reversed(first)), key=lambda one: one.program is not None)
        if is_top:
            # Stand er dabei tiefer als Z0, etwa auf einer Stufe, ist das Teil wohl so hoch wie Z0.
            top_mm = max(tip[2], zero[2])
            free_mm = top_mm + CLEARANCE_MM
            new = replace(new, free_above_mm=free_mm, top_mm=top_mm, z_set_at=tip[:2])
        elif known := next((one for one in shown if one.free_above_mm is not None), None):
            new = replace(
                new,
                free_above_mm=known.free_above_mm,
                solid_until_mm=known.solid_until_mm,
                begun_mm=known.begun_mm,
                top_mm=known.top_mm,
                z_set_at=known.z_set_at,
                tool=known.tool,
                is_zero_reached=known.is_zero_reached,
            )
        same = [one for one in here if one.tool == new.tool]
        edges, flanks = [one.edge_mm for one in same], [one.flank_mm for one in same]
        if not is_top and tool == new.tool:
            edges.append(tip[2])
            flanks.append(tip[2] if is_edge else None)
        edge_mm, flank_mm = _highest(edges), _highest(flanks)
        # SAFETY: He has set Z on the table beside it, and for X and Y the tip stood higher. How
        # high the part is, nobody knows then (B-328).
        free_mm = new.free_above_mm
        if edge_mm is not None and free_mm is not None and edge_mm > free_mm:
            new = replace(new, **_NO_HEIGHTS)
        outlined = [place for place in here if place.is_outlined]
        # Vielleicht ist es schon das nächste. Was einmal außen herum ging, zeigt dann nicht mehr,
        # dass dort ein einziges steht.
        before_it = [replace(area, is_one=False) for place in here for area in place.areas]
        new = replace(
            new,
            areas=gathered((*before_it, *new.areas)),
            is_outlined=bool(outlined),
            radius_mm=min((place.radius_mm for place in outlined), default=0.0),
            overrun_mm=wider_of(place.overrun_mm for place in outlined),
            edge_mm=edge_mm,
            flank_mm=flank_mm,
            is_z_set=is_top or any(place.is_z_set for place in (*here, *first)),
        )
        ways = self._ways_past((new,), None)
        before = () if system in self.in_one_go else self.in_one_go
        if is_top and tool is not None:
            # SAFETY: Without a length nobody sees that another cutter is in it. What was measured
            # with the one before may lie as much deeper as this one is longer (B-331). Only between
            # two parts that he zeroes in one go he has hardly changed it.
            others = [
                replace(place, **_NO_HEIGHTS)
                if place.tool == tool and (place.program or place.system not in before)
                else place
                for place in others
            ]
            ways = tuple(way for way in ways if way.leg.tool != tool)
        left = (place.before(new) for place in others)
        return replace(
            self,
            known=(*(place for place in left if place is not None), new),
            free_ways=ways,
            in_one_go=(*before, system) if is_top else self.in_one_go,
        ).kept()

    def _places_with(
        self, own: Sequence[WorkPlace], may_go: Callable[[WorkPlace], bool]
    ) -> tuple[WorkPlace, ...]:
        """Nenne alle bekannten und diese. Ersetzt wird davon nur, was darf, und nur dort, wo eben
        gefräst ist: Was dabei an Rändern dazukommt, nimmt nichts anderes vom Tisch."""
        new, others = list(own), []
        for place in self.known:
            at = next((n for n, one in enumerate(own) if one.takes_over(place)), None)
            if not may_go(place):
                others.append(place)
            elif at is None:
                rest = _rest_of(place, own)
                others += [] if rest is None else [rest]
                edges = [one.edges_of(place) for one in own]
                new = [
                    one.reaching(shared, place.radius_mm)
                    for one, shared in zip(new, edges, strict=True)
                ]
            else:
                new[at] = new[at].joined_with(place)
        return (*others, *new)

    def _ways_past(
        self, new: Sequence[WorkPlace], program: Program | None
    ) -> tuple[DrivenWay, ...]:
        """Nenne die freien Wege, auf denen auch jetzt nichts steht.

        SAFETY: The high part was gone, and the way through its place was free. Whoever mills there
        again has clamped another one, and be it with the same file in the other vice (B-340). Only
        the ways of the program over its own part remain, it went them with that one on the table,
        and those above everything that is milled there. Otherwise two vices of the same height
        would ask in every cycle, if one CAM travels higher than the other.
        """
        return tuple(
            way
            for way in self.free_ways
            if (way.is_own and way.program == program)
            or all(place.is_missed_by(way.leg) or place.is_below(way.leg) for place in new)
        )


_NO_HEIGHTS: Final[dict[str, Any]] = {
    "free_above_mm": None,
    "solid_until_mm": None,
    "begun_mm": None,
    "top_mm": None,
}


def is_mere_overrun(inside: Area, others: Iterable[Area]) -> bool:
    """Melde, ob eine geplante Fläche nur mit ihrem Überlauf über das hinausreicht, was ein
    schmalerer Fräser am selben Teil umrandet hat. Dann endet das Teil dort (B-357)."""
    return any(area.wider(AROUND_MM).holds(inside) for area in others)


def is_beside_an_edge(number_mm: float) -> bool:
    """Melde, ob das Werkzeug mit seiner Seite an einer Kante steht, wenn X oder Y hier diese Zahl
    ist. Bei 0 steht es über ihr, und bei einer großen Zahl leuchtet dort ein Laserkreuz."""
    return 0.0 < abs(number_mm) <= _BESIDE_AN_EDGE_MM


def wider_of(overruns: Iterable[tuple[float, float]]) -> tuple[float, float]:
    """Nenne den größten Überlauf in X und den größten in Y."""
    x, y = zip((0.0, 0.0), *overruns, strict=True)
    return max(x), max(y)


def less_around(overrun_mm: tuple[float, float]) -> tuple[float, float]:
    """Nenne davon nur, was weiter reicht als ein Programm um sein eigenes Teil fährt."""
    x_mm, y_mm = overrun_mm
    return max(0.0, x_mm - AROUND_MM), max(0.0, y_mm - AROUND_MM)


def in_the_program(zero: Zero, x_mm: float, y_mm: float) -> tuple[float, float]:
    """Rechne eine Stelle der Maschine so um, wie sie im Programm stünde."""
    angle, x, y = math.radians(zero[3]), x_mm - zero[0], y_mm - zero[1]
    return (
        x * math.cos(angle) + y * math.sin(angle),
        y * math.cos(angle) - x * math.sin(angle),
    )


def zero_in(offsets: Offsets) -> Zero:
    """Nenne den Nullpunkt, der mit diesen Verschiebungen gilt."""
    return *offsets.zero_point, offsets.rotation_deg


def is_same_corner(one: Zero, other: Zero) -> bool:
    """Melde, ob sich zwei Nullpunkte höchstens in Z unterscheiden."""
    return is_same_zero((*one[:2], 0.0, one[3]), (*other[:2], 0.0, other[3]))


def is_same_zero(one: Zero, other: Zero) -> bool:
    """Melde, ob es derselbe Nullpunkt ist."""
    return all(abs(here - there) <= _SAME_MM for here, there in zip(one, other, strict=True))


def _done_by(program: Program, work: Whereabouts) -> tuple[WorkPlace, ...]:
    return tuple(replace(place, program=program) for place in work.places)


def _rest_of(place: WorkPlace, new: Iterable[WorkPlace]) -> WorkPlace | None:
    """Nenne, was von einem Teil neben diesen noch dasteht. ``None``: Nichts mehr.

    SAFETY: The second zero point of a part lies at the same corner, only deeper, perhaps on the
    floor of its pocket. Whoever mills from there has not put another one in its place (B-349).
    """
    for one in new:
        if one.is_second_height_of(place):
            continue
        left = place.before(one)
        # Woran jemand nur genullt hat, das bleibt, solange nicht alle Stellen davon gefräst sind.
        for area in one.places if place.is_outlined else ():
            left = left and left.without(area, one.corner)
        if left is None:
            return None
        place = left
    return place


def _with_edges(own: Sequence[Area], edges: Iterable[Area]) -> tuple[Area, ...]:
    """Fasse beides zusammen. Zeigt eine Bahn außen herum, dass hier ein anderes Teil steht als
    früher, fällt dessen Rand weg."""
    outlines = [area for area in own if area.is_one]
    kept = (one for one in edges if not any(area.leaves_no_room_for(one) for area in outlines))
    return gathered((*own, *kept))


def _around_cut(milled: Area, corner: Iterable[Area]) -> Area:
    """Nenne, wie weit ein Teil hier wohl reicht: vom Schnitt bis zu seinem Nullpunkt und noch ein
    Stück darüber hinaus."""
    return Area.around_all((milled, *corner)).wider(BEYOND_MM)


def _extent_of(place: WorkPlace, known: Iterable[WorkPlace]) -> Area:
    """Nenne, wie weit das Teil nach allem reicht, was am selben Nullpunkt gefräst und berührt ist.

    Hat dort jemand nur genullt, zählt der Nullpunkt nicht mit: Nach Z liegt er in X und Y noch an
    der Ecke des vorigen Teils.
    """
    same = [one for one in known if _is_near(one, place) and _is_level(one, place)]
    return Area.around_all(
        area
        for one in same
        for area in (*one.places_in_it, *(one.corner if one.is_outlined else ()))
    )


def _touched_with(
    new: WorkPlace, place: WorkPlace, extent: Area, radius_mm: float
) -> tuple[Area, ...]:
    """Nenne, was von diesem Teil dort liegt, wo eben jemand genullt hat. ``extent``: So weit reicht
    es, siehe :func:`_extent_of`."""
    if not place.is_outlined and not place.is_z_set:
        return place.areas  # Erst X, dann Y, dann Z: Bis dahin liegt der Nullpunkt irgendwo.
    # At the corner of the last part and on its place he touches the same one or its successor.
    # SAFETY: Everywhere else the next one may stand right beside it, where the cutter for the last
    # one has already been. After Z or the first edge there, the rest still counts from the corner
    # of the last one.
    (tip, *_) = new.areas
    if not _is_near(place, new) or not extent.wider(AROUND_MM + radius_mm).has(tip.corners[0]):
        return ()
    if place.program is None:
        return place.areas  # Eben hat er hier schon X oder Y genullt.
    # The nearest cut belongs to it.
    nearest_mm = min(area.apart_from(tip) for area in place.areas)
    wide_mm = max(AROUND_MM + radius_mm, min(nearest_mm, BEYOND_MM + radius_mm)) + _SAME_MM
    return tuple(area for area in place.areas if area.apart_from(tip) <= wide_mm)


def _is_level(one: WorkPlace, other: WorkPlace) -> bool:
    """Melde, ob für beide dasselbe Z gilt."""
    return abs(one.zero[2] - other.zero[2]) <= _SAME_MM


def _is_near(one: WorkPlace, other: WorkPlace) -> bool:
    """Melde, ob es dasselbe Nullpunktsystem ist und noch an derselben Ecke liegt."""
    return one.system == other.system and Area.around(one.zero).wider(AROUND_MM).has(other.zero)


def _point_from(values: Sequence[Any]) -> Point:
    x, y, z = map(float, values)
    return x, y, z


def _zero_from(values: Sequence[Any]) -> Zero:
    x, y, z, rotation = map(float, values)
    return x, y, z, rotation


def _overrun_from(document: Mapping[str, Any]) -> tuple[float, float]:
    """Lies den Überlauf. Ein Vermerk von vor diesem Stand kennt keine Richtung."""
    wide_mm = document.get("widest_mm", document["radius_mm"])
    x, y = document.get("overrun_mm", (wide_mm, wide_mm))
    return float(x), float(y)


def _spot_from(values: Sequence[Any] | None) -> tuple[float, float] | None:
    return None if values is None else (float(values[0]), float(values[1]))


def _height_from(value: Any) -> float | None:
    return None if value is None else float(value)


def _higher(one_mm: float | None, other_mm: float | None) -> float | None:
    """Nenne die größere Höhe. Weiß es bei einer niemand, weiß es niemand."""
    return None if one_mm is None or other_mm is None else max(one_mm, other_mm)


def _highest(heights: Iterable[float | None]) -> float | None:
    """Nenne die größte davon, die jemand weiß."""
    return max((one for one in heights if one is not None), default=None)


def _number_from(value: Any) -> int | None:
    return None if value is None else int(value)
