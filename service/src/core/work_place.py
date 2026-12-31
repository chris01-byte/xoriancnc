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
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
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
LOWER_MM: Final = 0.5
"""So viel tiefer darf es sein. Zwei Schraubstöcke sind nie genau gleich hoch."""
MOST_AREAS: Final = 30
"""So viele Rechtecke je Arbeitsplatz. Danach wachsen die nächsten zusammen."""
MOST_PLACES: Final = 20
MOST_WAYS: Final = 60
_SAME_MM: Final = 0.01
_EVERYWHERE: Final = (-math.inf, math.inf)


@dataclass(frozen=True)
class Area:
    """Ein Rechteck in X und Y, in Maschinenkoordinaten."""

    x: tuple[float, float]
    y: tuple[float, float]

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
        return cls((float(x_min), float(x_max)), (float(y_min), float(y_max)))

    @property
    def corners(self) -> tuple[tuple[float, float], tuple[float, float]]:
        """Nenne zwei Ecken, die sich gegenüberliegen."""
        return (self.x[0], self.y[0]), (self.x[1], self.y[1])

    @property
    def size_mm(self) -> float:
        """Nenne seinen halben Umfang. So hat auch eine Linie eine Größe."""
        return (self.x[1] - self.x[0]) + (self.y[1] - self.y[0])

    def grown_by(self, other: Area) -> float:
        """Nenne, wie viel größer beide zusammen sind als das größere davon."""
        return Area.around_all((self, other)).size_mm - max(self.size_mm, other.size_mm)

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

    def has(self, place: Sequence[float]) -> bool:
        """Melde, ob eine Stelle darin liegt."""
        return all(
            low - _SAME_MM <= at <= high + _SAME_MM
            for (low, high), at in zip((self.x, self.y), place[:2], strict=True)
        )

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

    def swallows(self, other: Area) -> bool:
        """Melde, ob das andere wenigstens zur Hälfte darin liegt."""
        return all(
            min(one[1], two[1]) - max(one[0], two[0]) >= (two[1] - two[0]) / 2 - _SAME_MM
            for one, two in ((self.x, other.x), (self.y, other.y))
        )


def gathered(areas: Iterable[Area]) -> tuple[Area, ...]:
    """Fasse zusammen, was ineinander liegt, und behalte höchstens ``MOST_AREAS``."""
    found: list[Area] = []
    for area in areas:
        grown = [(one.grown_by(area), at) for at, one in enumerate(found)]
        least_mm, at = min(grown, default=(0.0, -1))
        if at >= 0 and (least_mm <= _SAME_MM or len(found) >= MOST_AREAS):
            found[at] = Area.around_all((found[at], area))
        else:
            found.append(area)
    return tuple(found)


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

    def goes_along(self, way: Leg) -> bool:
        """Melde, ob es dort verläuft, wo ein anderes schon verlief, mit keinem breiteren Werkzeug
        und nicht tiefer."""
        return (
            (self.tool, self.is_anywhere) == (way.tool, way.is_anywhere)
            and self.radius_mm <= way.radius_mm + _SAME_MM
            and all(
                Area.around(there).wider(AROUND_MM).has(here) and here[2] >= there[2] - LOWER_MM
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
    def corner(self) -> tuple[Area, ...]:
        """Nenne seinen Nullpunkt, falls es bis dorthin reicht."""
        return (Area.around(self.zero),) if self.reaches_zero else ()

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

    def is_missed_by(self, leg: Leg, within: Area | None = None) -> bool:
        """Melde, ob ein Stück Weg daran vorbeiführt oder darüber hinweg."""
        part = leg.within(self.reach(leg.radius_mm) if within is None else within)
        if part is None:
            return True
        air_mm = self.air_for(leg)
        return air_mm is not None and part.lowest_mm >= air_mm - LOWER_MM

    def is_below(self, leg: Leg) -> bool:
        """Melde, ob ein Stück Weg höher liegt als jeder Schnitt an diesem Teil und als sein
        Nullpunkt. Das Teil selbst reicht dann wohl nicht bis dorthin, höchstens was es hält."""
        if self.solid_until_mm is None or self.tool != leg.tool:
            return False
        return leg.lowest_mm >= max(self.solid_until_mm, self.zero[2] + CLEARANCE_MM)

    def without(self, milled: Area) -> WorkPlace | None:
        """Nenne, was davon noch dasteht, wenn hier ein anderes gefräst ist. ``None``: Nichts mehr.

        SAFETY: From one zero point a program may mill parts in two vices. Whoever puts another one
        into the right vice leaves the high one in the left where it is (B-306).
        """
        left = tuple(area for area in self.areas if not milled.is_same_spot(area))
        if left == self.areas:
            return self
        # Woran jemand nur genullt hat, ist ein Teil, auch wenn er es an drei Kanten berührt hat.
        return self.only(left) if left and self.is_outlined else None

    def only(self, areas: tuple[Area, ...], beside: tuple[Area, ...] = ()) -> WorkPlace:
        """Nenne davon nur diese Stellen. Die anderen und ``beside`` gehören zu einem anderen Teil.
        Am Nullpunkt steht das, was ihm am nächsten liegt."""
        zero = Area.around(self.zero)
        nearest = min((*self.areas, *beside), key=lambda area: area.apart_from(zero))
        return replace(self, areas=areas, reaches_zero=self.reaches_zero and nearest in areas)

    def takes_over(self, other: WorkPlace) -> bool:
        """Melde, ob hier jetzt dieses Teil steht und nicht mehr das andere, oder ob beide eines
        sind."""
        if other.program is None and _is_near(self, other) and self.is_touched_by(other):
            return True
        is_one_part = other.program is not None and is_same_zero(self.zero, other.zero)
        if is_one_part and self.apart_from(other) <= BEYOND_MM:
            return True
        return all(any(one.is_same_spot(area) for one in self.areas) for area in other.areas)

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
        here = [] if self.is_outlined else [one for one in others if _is_near(self, one)]
        near = [one for one in here if one.is_touched_by(self)]
        if not near:
            return replace(self, is_outlined=True) if here and is_finished else self
        areas = gathered((*self.areas, *(area for one in near for area in one.areas)))
        radius_mm = min(one.radius_mm for one in near)
        return replace(self, areas=areas, is_outlined=True, radius_mm=radius_mm)

    def _top_like(self, touched: WorkPlace) -> float | None:
        """Nenne die Oberseite, an der jemand genullt hat, falls sie auch hier gilt.

        SAFETY: Whoever has milled above it was at another part as well, and that one is higher.
        """
        if touched.top_mm is None or self.solid_until_mm is None:
            return None
        is_one = self.solid_until_mm <= touched.top_mm + CLEARANCE_MM + _SAME_MM
        return touched.top_mm if is_one else None

    def joined_with(self, other: WorkPlace) -> WorkPlace:
        """Nenne dieses Teil und was von dem anderen, das es übernimmt, noch gilt.

        So weit wie das andere reicht es wohl auch. Und haben zwei Programme am selben Nullpunkt
        gefräst, zählt das vorsichtigere: Vielleicht fuhr es wegen einer Spannpratze so hoch.
        """
        radius_mm = min(self.radius_mm, other.radius_mm) if other.is_outlined else self.radius_mm
        areas = gathered((*self.areas, *other.areas))
        new = replace(self, areas=areas, radius_mm=radius_mm)
        if other.program == self.program or not is_same_zero(self.zero, other.zero):
            return new
        if self.tool != other.tool:
            return new if other.program is None else replace(new, **_NO_HEIGHTS)
        if other.program is None:
            return new if self.top_mm is not None else replace(new, top_mm=self._top_like(other))
        return replace(
            new,
            free_above_mm=_higher(self.free_above_mm, other.free_above_mm),
            solid_until_mm=_higher(self.solid_until_mm, other.solid_until_mm),
            top_mm=_higher(self.top_mm, other.top_mm),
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
        )


@dataclass(frozen=True)
class Whereabouts:
    """Wo ein Programm fräst und woran es dabei vorbeifährt, soweit man es seiner Bahn ansieht."""

    places: tuple[WorkPlace, ...] = ()
    """Hier fräst es, ein Eintrag je Nullpunkt."""
    meetings: tuple[Meeting, ...] = ()
    """Danach fragt der Startdialog, der Reihe nach."""

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> Whereabouts:
        """Lies es aus JSON."""
        return cls(
            tuple(map(WorkPlace.from_document, document["places"])),
            tuple(map(Meeting.from_document, document["meetings"])),
        )


@dataclass(frozen=True)
class DrivenWay:
    """Hier fuhr dieses Programm nach einer Bestätigung schon einmal, bis zu seinem Ende."""

    program: Program
    leg: Leg

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> DrivenWay:
        """Lies es aus JSON."""
        return cls(Program.from_document(document["program"]), Leg.from_document(document["leg"]))


@dataclass(frozen=True)
class WorkPlaces:
    """Alles, was der Service vom Tisch weiß."""

    known: tuple[WorkPlace, ...] = ()
    """Das neueste zuletzt."""
    free_ways: tuple[DrivenWay, ...] = ()
    is_complete: bool = False
    """``False``: Dort steht vielleicht noch mehr, etwa nach einem Update."""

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

    def with_begun(self, work: Whereabouts | None, program: Program) -> WorkPlaces:
        """Nenne, was gilt, sobald ein Programm läuft. ``None``: Wo es fräst, weiß niemand.

        SAFETY: Its own parts and all of those before. If it is stopped at once, they still stand
        there. And whoever has just confirmed that nothing unknown is in its way has looked.
        """
        if work is None:
            return replace(self, is_complete=False)
        own = _done_by(program, work)
        places = self._places_with(own, lambda place: place.program == program)
        return WorkPlaces(
            tuple(place.outlined_by(own, is_finished=False) for place in places),
            self._ways_past(own, program),
            self.is_complete or any(meeting.place is None for meeting in work.meetings),
        )

    def with_finished(self, work: Whereabouts, program: Program) -> WorkPlaces:
        """Nenne, was gilt, wenn es bis zu seinem Ende gelaufen ist.

        Wo es selbst gefräst hat, steht jetzt sein Teil. Und wo es nach einer Bestätigung unversehrt
        vorbeikam, ist der Weg frei.
        """
        driven = tuple(DrivenWay(program, meeting.leg) for meeting in work.meetings)
        before = (way for way in self.free_ways if way not in driven)
        own = _done_by(program, work)
        places = self._places_with(own, lambda _: True)
        return WorkPlaces(
            tuple(place.outlined_by(own, is_finished=True) for place in places),
            (*before, *driven)[-MOST_WAYS:],
            self.is_complete,
        )

    def with_touch(
        self,
        system: int,
        zero: Zero,
        tip: Point,
        *,
        is_top: bool,
        radius_mm: float = 0.0,
        tool: int | None = None,
    ) -> WorkPlaces:
        """Nenne, was gilt, wenn jemand eben mit dem Werkzeug genullt hat.

        ``is_top``: In Z. Dann steht die Spitze auf dem Teil oder auf einem Endmaß darauf. An einer
        Kante steht sie tiefer als seine Oberseite, und was von deren Höhe bekannt war, bleibt.

        SAFETY: Only the part at this very spot gets the new height. Whoever sets G55 with the tool
        on the high part of G54 does not take that one off the table. And from one zero point a
        program may have milled a second part, which is as high as before.
        """
        new = WorkPlace(system, zero, (Area.around(tip),), tool=tool, is_outlined=False)
        here: list[WorkPlace] = []
        others: list[WorkPlace] = []
        for place in self.known:
            near = _touched_with(new, place, radius_mm) if place.system == system else ()
            far = tuple(area for area in place.areas if area not in near)
            if near:
                here.append(place.only(near))
            if far:
                others.append(place.only(far, new.areas) if place.system == system else place)
        if is_top:
            # Stand er dabei tiefer als Z0, etwa auf einer Stufe, ist das Teil wohl so hoch wie Z0.
            top_mm = max(tip[2], zero[2])
            new = replace(new, free_above_mm=top_mm + CLEARANCE_MM, top_mm=top_mm)
        elif here:
            known = next((one for one in reversed(here) if one.free_above_mm is not None), here[-1])
            new = replace(
                new,
                free_above_mm=known.free_above_mm,
                solid_until_mm=known.solid_until_mm,
                top_mm=known.top_mm,
                tool=known.tool,
            )
        outlined = [place for place in here if place.is_outlined]
        new = replace(
            new,
            areas=gathered((*(area for place in here for area in place.areas), *new.areas)),
            is_outlined=bool(outlined),
            radius_mm=min((place.radius_mm for place in outlined), default=0.0),
        )
        return replace(
            self,
            known=(*others, new)[-MOST_PLACES:],
            free_ways=self._ways_past((new,), None),
        )

    def _places_with(
        self, own: Iterable[WorkPlace], may_go: Callable[[WorkPlace], bool]
    ) -> tuple[WorkPlace, ...]:
        """Nenne alle bekannten und diese. Ersetzt wird davon nur, was darf."""
        new, others = list(own), []
        for place in self.known:
            at = next((n for n, one in enumerate(new) if one.takes_over(place)), None)
            if not may_go(place):
                others.append(place)
            elif at is None:
                others.append(_rest_of(place, new))
            else:
                new[at] = new[at].joined_with(place)
        return (*others, *new)[-MOST_PLACES:]

    def _ways_past(
        self, new: Sequence[WorkPlace], program: Program | None
    ) -> tuple[DrivenWay, ...]:
        """Nenne die freien Wege, auf denen auch jetzt nichts steht.

        SAFETY: The high part was gone, and the way through its place was free. Whoever mills there
        again has clamped another one. Only the ways of the program itself remain, it went them with
        its own parts on the table, and those above everything that is milled there. Otherwise two
        vices of the same height would ask in every cycle, if one CAM travels higher than the other.
        """
        return tuple(
            way
            for way in self.free_ways
            if way.program == program
            or all(place.is_missed_by(way.leg) or place.is_below(way.leg) for place in new)
        )


_NO_HEIGHTS: Final[dict[str, Any]] = {
    "free_above_mm": None,
    "solid_until_mm": None,
    "top_mm": None,
}


def zero_in(offsets: Offsets) -> Zero:
    """Nenne den Nullpunkt, der mit diesen Verschiebungen gilt."""
    x, y, z = (one + other for one, other in zip(offsets.origin, offsets.g92, strict=True))
    return x, y, z, offsets.rotation_deg


def is_same_zero(one: Zero, other: Zero) -> bool:
    """Melde, ob es derselbe Nullpunkt ist."""
    return all(abs(here - there) <= _SAME_MM for here, there in zip(one, other, strict=True))


def _done_by(program: Program, work: Whereabouts) -> tuple[WorkPlace, ...]:
    return tuple(replace(place, program=program) for place in work.places)


def _rest_of(place: WorkPlace, new: Iterable[WorkPlace]) -> WorkPlace:
    """Nenne, was von einem Teil neben diesen noch dasteht."""
    for one in new:
        for area in one.areas:
            place = place.without(area) or place
    return place


def _touched_with(new: WorkPlace, place: WorkPlace, radius_mm: float) -> tuple[Area, ...]:
    """Nenne, was von diesem Teil dort liegt, wo eben jemand genullt hat."""
    (tip, *_) = new.areas
    if place.is_outlined:
        # Daneben steht vielleicht schon das nächste. Berührt ist, was hier oder am nächsten liegt.
        nearest_mm = min(area.apart_from(tip) for area in place.areas)
        wide_mm = max(AROUND_MM + radius_mm, min(nearest_mm, BEYOND_MM + radius_mm)) + _SAME_MM
        return tuple(area for area in place.areas if area.apart_from(tip) <= wide_mm)
    # Erst X, dann Y, dann Z: Bis dahin liegt der Nullpunkt irgendwo, und wie hoch das Teil ist, hat
    # noch niemand gesagt.
    is_this = _is_near(place, new) or place.free_above_mm is None
    return place.areas if is_this else ()


def _is_near(one: WorkPlace, other: WorkPlace) -> bool:
    """Melde, ob es dasselbe Nullpunktsystem ist und noch an derselben Ecke liegt."""
    return one.system == other.system and Area.around(one.zero).wider(AROUND_MM).has(other.zero)


def _point_from(values: Sequence[Any]) -> Point:
    x, y, z = map(float, values)
    return x, y, z


def _zero_from(values: Sequence[Any]) -> Zero:
    x, y, z, rotation = map(float, values)
    return x, y, z, rotation


def _height_from(value: Any) -> float | None:
    return None if value is None else float(value)


def _higher(one_mm: float | None, other_mm: float | None) -> float | None:
    """Nenne die größere Höhe. Weiß es bei einer niemand, weiß es niemand."""
    return None if one_mm is None or other_mm is None else max(one_mm, other_mm)


def _number_from(value: Any) -> int | None:
    return None if value is None else int(value)
