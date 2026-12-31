"""Beobachtet, wo ein Programm fräst und woran es dabei vorbeifährt (:mod:`core.work_place`)."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from typing import Final, Literal

from core.tool_data import ToolData
from core.work_place import (
    AROUND_MM,
    BEYOND_MM,
    CLEARANCE_MM,
    LOWER_MM,
    MOST_AREAS,
    Area,
    Leg,
    Meeting,
    Point,
    Whereabouts,
    WorkPlace,
    WorkPlaces,
    Zero,
    gathered,
    is_same_zero,
)

_SAME_MM: Final = 0.001
_MOST_LEGS: Final = 30
"""So viele verschiedene Stücke Weg je Teil. Alle weiteren gelten als eines, das irgendwo liegt."""
_MOST_SITES: Final = 10
_NONE_YET: Final = -math.inf
"""So hoch wie nichts."""


class Trace:
    """Verfolgt die Fahrten eines Programms und hält jede gegen die bekannten Arbeitsplätze.

    SAFETY: Every move, from where the machine really stands to the end of the program. What it
    means to do there does not count: A tool that is parked, homed or changed comes down again
    somewhere, and the next part may lie behind another one (B-306).
    """

    def __init__(self, known: WorkPlaces | None = None) -> None:
        self._known = WorkPlaces(is_complete=True) if known is None else known
        self._others = [_Other(place) for place in self._known.known]
        self._watched = list(self._others)
        """Ohne die, von denen nichts mehr dasteht, weil es dort selbst gefräst hat."""
        self._nth = 0
        self._descent = _Descent(1)
        self._came_up = False
        """Hierher kam es von weiter unten."""
        self._is_from_top = False
        """Hierher kam es von ganz oben, und seither fuhr es weder hoch noch im Vorschub."""
        self._tool: ToolData | None = None
        self._radius_mm = 0.0
        self._unmeasured: int | None = None
        self._zero: Zero | None = None
        self._sites: dict[Zero, _Site] = {}
        self._site = _Site(0, (0.0, 0.0, 0.0, 0.0))
        self._patch: _Patch | None = None
        self._left: _Patch | None = None
        """Hier kam es eben heraus. Wie hoch es von dort zur Seite fährt, zeigt sich erst."""
        self._chose_height = False
        """Es fährt in einer Höhe, die es selbst nennt, und nicht in der vom Start."""
        self._air_mm = _NONE_YET
        """So hoch fuhr es seit dem letzten Schnitt, ohne ganz oben zu sein. Das zählt erst, wenn
        noch einer kommt: Am Ende fahren viele nur zum Umspannen hoch."""
        self._level_mm = _NONE_YET
        """So hoch fuhr es höchstens zwischen zwei Schnitten."""
        self._crossed_mm = math.inf
        """So hoch fuhr es zuletzt zur Seite, ohne zu schneiden, falls es diese Höhe selbst nennt.
        Die vom Start zeigt nicht, wie hoch das Teil ist."""
        self._first = _Legs()
        """So fährt es, bis es zum ersten Mal schneidet."""
        self._approach = _Legs()
        """So kommt es an eine Stelle, die es selbst nennt, vom Start und von jedem Platz der
        Maschine aus, etwa dem zum Wechseln."""
        self._is_placed = (False, False)
        """X und Y stehen an einer solchen."""
        self._begins_at_zero = False
        """Es beginnt genau dort, wo sein Nullpunkt liegt, und fräst noch nicht."""
        self._has_cut = False
        self._has_arrived = False
        self._arrived_at: float = math.inf

    # ---- Beobachten --------------------------------------------------------------------------

    def lift_for_change(self) -> None:
        """Vor ``M6`` fährt Z ganz nach oben, und danach steckt vielleicht ein anderes."""
        self._close_patch()
        self._chose_height, self._air_mm = True, _NONE_YET

    def follow(
        self,
        line: int,
        begin: Point,
        points: Sequence[Point],
        *,
        kind: Literal["rapid", "feed", "probe"],
        is_sideways: bool,
        begins_on_top: bool,
        ends_on_top: bool,
        system: int,
        zero: Zero,
        tool: ToolData,
        names: Callable[[], tuple[bool, bool] | None],
        names_height: Callable[[], bool],
        goes_by_machine: bool,
    ) -> None:
        """Verfolge eine Fahrt. Alle Lagen sind die der wirklichen Spitze.

        ``names`` sagt, ob sie X und Y an eine Stelle fährt, für die der Nullpunkt zählt, oder
        ``None``, wenn für sie keiner zählt, ``names_height``, ob sie selbst sagt, wie hoch sie
        endet. Danach zu fragen kostet Zeit, nach ``goes_by_machine`` nicht.
        """
        self._nth += 1
        end = points[-1]
        if kind == "feed" and begins_on_top and ends_on_top:
            kind = "rapid"  # Ganz oben fräst niemand.
        stays_down = is_sideways and end[2] <= begin[2] + _SAME_MM
        if stays_down and kind == "rapid":
            self._came_down_to(begin[2])
        if kind == "probe":
            self._first.forget_since(self._descent.since)  # Dorthin wollte es, und es tastet nur.
        if zero is not self._zero:
            self._work_from(system, zero, begin)
        if tool is not self._tool:
            self._take(tool)
        lowest_mm = end[2] if len(points) == 1 else min(point[2] for point in points)
        falls = lowest_mm < begin[2] - _SAME_MM
        goes = is_sideways or falls
        descent = self._descent
        rises = end[2] > begin[2] + _SAME_MM
        if is_sideways or rises:
            self._descent = _Descent(self._nth + 1)
        came_up, self._came_up = self._came_up, rises
        is_from_top, self._is_from_top = (
            self._is_from_top,
            kind == "rapid" and not rises and (begins_on_top or self._is_from_top),
        )
        if self._has_arrived and is_sideways and goes_by_machine:
            self._close_patch()
            self._has_arrived = False
        if not self._has_arrived:
            is_on_top = begins_on_top, ends_on_top
            was_here = all(self._is_placed)
            self._come_closer(line, begin, points, names(), goes, is_sideways, is_on_top)
            if self._has_arrived:
                self._arrive(begin[2] if stays_down else math.inf)
                if is_sideways and kind == "feed" and not was_here:
                    kind = "rapid"  # So kommt es erst hierher, auch wenn es das im Vorschub tut.
        had_chosen_height = self._chose_height
        self._chose_height = had_chosen_height or names_height()
        if not goes:
            return
        patch = self._patch
        is_as_deep_as_the_cut = patch is not None and begin[2] <= patch.cut_mm + _SAME_MM
        if patch is not None and patch.is_left_by(begin[2], lowest_mm, is_sideways=is_sideways):
            patch.leads_deeper = lowest_mm < patch.lowest_mm - _SAME_MM
            self._close_patch()
            patch = None
        if is_sideways and patch is None:
            is_out = (kind == "rapid" or came_up) and not begins_on_top
            self._cross(begin[2] if is_out else math.inf)
        entry_mm = self._crossed_mm
        if had_chosen_height and (not is_sideways or (falls and entry_mm == math.inf)):
            entry_mm = min(entry_mm, begin[2])  # So hoch steht es davor, auch bei einer Rampe.
        # SAFETY: There is air where it goes on fast, where it begins to plunge, and where it has
        # come up to. But the depth it reached beside the part is no height to travel at, neither
        # with a feed nor straight from the very top, and not between two layers either.
        is_in_the_air = falls or came_up or (kind == "rapid" and not is_from_top)
        is_beside = begins_on_top or is_as_deep_as_the_cut
        if is_in_the_air and had_chosen_height and not is_beside:
            self._note(begin[2])
        # SAFETY: Some CAM writes every move as a feed, also those above the part. Only what is
        # lower than where it travels is a cut.
        level_mm = self._level_so_far(patch)
        is_cut = kind == "feed" and lowest_mm < level_mm - _SAME_MM
        is_travel = kind != "feed" or (level_mm > _NONE_YET and not is_cut)
        if is_sideways and is_travel and patch is None:
            is_known = self._chose_height and not ends_on_top
            self._crossed_mm = end[2] if is_known else math.inf
        if kind == "feed":
            if patch is None:
                patch = _Patch(self._nth, self._has_arrived, self._unmeasured, entry_mm)
                patch.radius_mm = self._radius_mm
                patch.settled_since, descent.patch = descent.since, patch
                patch.plunged_from_mm = begin[2]
                patch.air_mm, self._air_mm = self._air_mm, _NONE_YET
                self._patch = patch
            patch.add(begin, points, is_sideways=is_sideways)
        is_cut = is_cut and self._has_arrived
        self._has_cut = self._has_cut or is_cut
        if not self._has_cut and kind != "probe" and not (begins_on_top and ends_on_top):
            self._keep(self._first, line, begin, points)
        if self._watched and kind != "probe" and not (begins_on_top and ends_on_top):
            lowest_mm = min(begin[2], lowest_mm)
            leads_to = patch if kind == "feed" else None if is_sideways else descent
            self._look_around(line, begin, points, lowest_mm, is_cut=is_cut, leads_to=leads_to)

    def _keep(self, legs: _Legs, line: int, begin: Point, points: Sequence[Point]) -> None:
        here = begin
        for there in points:
            legs.add(self._nth, self._leg(line, here, there))
            here = there

    def _come_closer(
        self,
        line: int,
        begin: Point,
        points: Sequence[Point],
        named: tuple[bool, bool] | None,
        goes: bool,
        is_sideways: bool,
        is_on_top: tuple[bool, bool],
    ) -> None:
        """Verfolge, wie es zu seinem Teil kommt.

        SAFETY: Naming only X is not enough, and neither is a place in machine coordinates: That is
        the one for changing tools. Whoever comes down from the very top at a place of its own has
        arrived without passing anything.
        """
        if is_sideways and named is None:
            self._is_placed = (False, False)
        x, y = named or (False, False)
        begins_on_top, ends_on_top = is_on_top
        stays_above = begins_on_top and (ends_on_top or all(self._is_placed))
        if goes and not stays_above:
            self._keep(self._approach, line, begin, points)
        self._is_placed = (x or self._is_placed[0], y or self._is_placed[1])
        self._has_arrived = all(self._is_placed) and not (begins_on_top and ends_on_top)

    def _arrive(self, height_mm: float) -> None:
        """Hier steht es zum ersten Mal, wo es selbst will. So hoch fuhr es dorthin."""
        self._arrived_at = min(self._arrived_at, self._nth)
        self._came_down_to(height_mm)
        if self._patch is not None:
            self._patch.leads_deeper = not self._patch.has_gone_sideways
        self._close_patch()

    def _came_down_to(self, height_mm: float) -> None:
        """So hoch fährt es zur Seite weiter. Kam es davor nur im Vorschub herunter, war das kein
        Schnitt."""
        if self._patch is not None and self._patch.is_only_a_way_to(height_mm):
            self._air_mm, self._patch = max(self._air_mm, self._patch.air_mm), None

    def _work_from(self, system: int, zero: Zero, begin: Point) -> None:
        """Ab jetzt zählt dieser Nullpunkt.

        Wer X, Y und Z genullt hat, beginnt oft gleich dort mit dem Vorschub. Das Programm nennt X
        und Y dann nicht. SAFETY: That holds for this zero point only. Whoever goes on to another
        one has yet to get there.
        """
        begins_here = self._nth == 1 and math.dist(begin[:2], zero[:2]) <= _SAME_MM
        if begins_here or (self._begins_at_zero and not self._has_cut):
            self._begins_at_zero = begins_here
            self._is_placed, self._has_arrived = (begins_here, begins_here), False
        self._close_patch()
        self._zero, self._air_mm = zero, _NONE_YET
        if zero not in self._sites and len(self._sites) < _MOST_SITES:
            self._sites[zero] = _Site(system, zero)
        self._site = self._sites.get(zero, self._site)

    def _take(self, tool: ToolData) -> None:
        self._tool, self._radius_mm = tool, tool.diameter_mm / 2
        # SAFETY: Without a length nobody knows where the tip is. That goes for an empty spindle as
        # well: After a restart LinuxCNC does not know what is in it.
        self._unmeasured = None if tool.length_mm else tool.number
        for other in self._others:
            other.is_passed_with(self._radius_mm, self._unmeasured)

    def _leg(self, line: int, begin: Point, end: Point) -> Leg:
        return Leg(line, begin, end, self._radius_mm, self._unmeasured)

    def _note(self, height_mm: float) -> None:
        self._air_mm = max(self._air_mm, height_mm)

    def _level_so_far(self, patch: _Patch | None) -> float:
        """Nenne, wie hoch es fuhr, bevor es hierher kam. Was nicht tiefer liegt, ist kein Schnitt.

        SAFETY: Here, and not anywhere in the program. With two parts of different height the way
        over the flat one is lower than all the others, and with a feed it looked like a cut.
        """
        before_mm = self._air_mm if patch is None else patch.air_mm
        return self._level_mm if before_mm == _NONE_YET else before_mm

    def _cross(self, height_mm: float) -> None:
        """Es fährt zur Seite, ohne zu schneiden. So hoch war also auch Luft, wo es herauskam."""
        if self._left is not None:
            self._left.passed_mm = min(self._left.passed_mm, height_mm)
            if height_mm < math.inf and self._left.air_mm == _NONE_YET:
                self._left.air_mm = height_mm
        self._left = None

    def _close_patch(self) -> None:
        patch, self._patch = self._patch, None
        if patch is None:
            return
        is_cut = patch.decide(self._level_mm)
        if is_cut:
            self._level_mm = max(self._level_mm, patch.air_mm)
        else:
            self._air_mm = max(self._air_mm, patch.air_mm)
        milled = patch.area if is_cut and patch.is_named else None
        for other in self._watched:
            other.is_done(milled)
            if is_cut:
                other.legs.forget_way_to(patch)
        self._watched = [other for other in self._watched if other.stands is not None]
        self._left = self._site.keep(patch, self._level_mm)

    def _look_around(
        self,
        line: int,
        begin: Point,
        points: Sequence[Point],
        lowest_mm: float,
        *,
        is_cut: bool,
        leads_to: _Patch | _Descent | None,
    ) -> None:
        """Merke dir, woran diese Fahrt tiefer vorbeiführt, als dort Luft war. ``leads_to``: Sie ist
        vielleicht ein Schnitt oder führt gerade zu ihm hinab. Das zeigt sich am Ende."""
        site = self._site
        is_unclear = self._level_so_far(self._patch) == _NONE_YET and isinstance(leads_to, _Patch)
        for other in self._watched:
            if lowest_mm >= other.alert_mm:
                continue
            place = other.place
            is_from_here = is_same_zero(place.zero, site.zero)
            is_zeroed_for_this = place.program is None and place.system == site.system
            if is_zeroed_for_this and other.alert_mm == math.inf:
                continue  # Hier fräst es gleich, und wie hoch das Teil ist, zeigt nur Z.
            is_its_own = is_from_here or is_zeroed_for_this
            # Ob es schneidet, zeigt sich erst mit der nächsten Fahrt nach oben. Bis dahin genügt je
            # Stelle ein Stück.
            is_seen = is_its_own and is_unclear and other.seen_in is leads_to
            here = begin
            for there in points:
                if other.may_meet(here, there, is_cut=is_cut):
                    if is_cut:
                        other.is_milled_at(there)
                    leg = self._leg(line, here, there)
                    is_known = is_seen or (is_its_own and is_cut)
                    if not is_known and other.meets(leg, is_cut=is_cut):
                        # SAFETY: It may go down as fast and deep as it likes to where it mills,
                        # but not onto the very spot where the tip has just stood.
                        lands = isinstance(leads_to, _Descent) and other.is_touched_at(there)
                        cut = leads_to if is_its_own and not lands else None
                        other.legs.add(self._nth, leg, is_from_here=is_from_here, cut=cut)
                        other.seen_in, is_seen = leads_to, is_its_own and is_unclear
                here = there

    # ---- Zusammenfassen ----------------------------------------------------------------------

    def result(self) -> Whereabouts:
        """Fasse zusammen."""
        self._close_patch()
        # So hoch fuhr es auch nach dem letzten Schnitt. Ob dort Luft bleibt, sagt das nicht.
        self._level_mm = level_mm = max(self._level_mm, self._air_mm)
        sites = [site for site in self._sites.values() if site.cuts(level_mm)]
        own = [(site, patch) for site in sites for patch in site.cuts(level_mm) if patch.is_named]
        found = [
            *self._meets_others(own),
            *self._meets_own(own),
            *self._meets_unknown(_ground_of(own)),
        ]
        found.sort(key=lambda one: one[0])
        places = tuple(site.as_place(level_mm) for site in sites)
        return Whereabouts(places, tuple(meeting for _, meeting in found))

    def _meets_others(self, own: Sequence[tuple[_Site, _Patch]]) -> Iterator[tuple[int, Meeting]]:
        own_ground = _ground_of(own)
        for other in self._others:
            place = rest = other.place
            ground = _ground_of(own, beside=place)
            since = shown_mm = math.inf
            for site, patch in own:
                is_here = _has_zeroed(place, site, patch)
                if is_here or place.without(patch.area) is not place:
                    since, shown_mm = min(since, patch.since), min(shown_mm, patch.passed_mm)
                    rest = rest and rest.without(patch.area)
            is_replaced = since < math.inf and place.program is not None
            for nth, leg, is_from_here, cut in other.legs.found:
                if cut is not None and self._is_part_of_a_cut(cut):
                    continue
                if self._known.is_free(leg):
                    continue
                # Sobald es dort fräst, steht dort sein eigenes, und wie hoch das ist, zeigt es
                # selbst. Hat vorher nur jemand genullt, liegt bis dahin vielleicht noch ein Endmaß
                # da.
                is_gone = nth >= since or (is_replaced and not is_from_here)
                air_mm = place.air_for(leg, is_from_here=is_from_here)
                deeper_mm = 0.0
                if not is_gone:
                    is_own = is_replaced and shown_mm < math.inf
                    deeper_mm = _deeper_over(place, leg, ground, air_mm, is_own=is_own)
                # SAFETY: What it does not mill itself still stands there, even its own part beside
                # its cuts.
                if rest is not None and not _stays_on_one(leg, own):
                    deeper_mm = max(deeper_mm, _deeper_over(rest, leg, own_ground, air_mm))
                if deeper_mm > LOWER_MM:
                    yield nth, self._meeting(nth, leg, place, deeper_mm)

    def _is_part_of_a_cut(self, one: _Patch | _Descent) -> bool:
        """Melde, ob ein Stück Weg ein Schnitt ist oder zu einem hinabführt. Weiß niemand, wie hoch
        es fährt, gilt jeder Vorschub am eigenen Teil als Schnitt."""
        patch = _patch_of(one)
        if patch is None:
            return False
        is_known = self._level_mm > _NONE_YET or patch.is_decided
        return patch.is_cut(self._level_mm) if is_known else True

    def _meets_own(self, own: Sequence[tuple[_Site, _Patch]]) -> Iterator[tuple[int, Meeting]]:
        """Vergleiche den Anfang mit dem, was es von seinem eigenen Teil selbst zeigt.

        SAFETY: Two parts of different height in one program. It ends above the high one, and at the
        next start it comes down from there to the height of the flat one.
        """
        if not own:
            return
        first = min((patch for _, patch in own), key=lambda patch: patch.since)
        for nth, leg, *_ in self._first.found:
            if nth >= first.settled_since:
                break  # Hier geht es zum ersten Schnitt hinab, so tief es will.
            if self._known.is_free(leg):
                continue
            deeper_mm, site = _deeper_than_later(leg, own, first)
            if site is not None and deeper_mm > LOWER_MM:
                place = site.as_place(self._level_mm)
                yield nth, self._meeting(nth, leg, place, deeper_mm, is_own=True)

    def _meets_unknown(self, ground: _Ground) -> Iterator[tuple[int, Meeting]]:
        if self._known.is_complete:
            return
        home = [area.wider(AROUND_MM) for _, area in ground]
        for nth, leg, *_ in self._approach.found:
            is_at_home = all(any(area.has(at) for area in home) for at in (leg.begin, leg.end))
            if not (is_at_home or self._known.is_free(leg)):
                yield nth, self._meeting(nth, leg, None, math.inf)

    def _meeting(
        self, nth: int, leg: Leg, place: WorkPlace | None, deeper_mm: float, *, is_own: bool = False
    ) -> Meeting:
        return Meeting(
            leg,
            place,
            None if deeper_mm == math.inf else deeper_mm,
            is_own=is_own,
            is_early=nth <= self._arrived_at,
        )


_Ground = Sequence[tuple[Zero, Area]]
"""Sein eigener Grund: je Stelle, an der es fräst, ihr Nullpunkt und das Rechteck bis dorthin."""


def _ground_of(own: Sequence[tuple[_Site, _Patch]], *, beside: WorkPlace | None = None) -> _Ground:
    """Nenne seinen eigenen Grund. ``beside``: Nur den, wo sicher nicht dieses Teil steht.

    SAFETY: Somebody has just zeroed Z there, and nobody knows how far that part reaches. It may be
    the new one at the very place where this program always mills.
    """
    touched = () if beside is None or beside.is_outlined else beside.areas
    return [
        (site.zero, site.ground(patch))
        for site, patch in own
        if all(patch.area.apart_from(area) > BEYOND_MM for area in touched)
    ]


def _deeper_over(
    place: WorkPlace,
    leg: Leg,
    ground: _Ground,
    air_mm: float | None,
    *,
    is_own: bool = False,
) -> float:
    """Nenne, wie viel tiefer ein Stück Weg an einem Teil vorbeiführt, als dort Luft war.

    Über eigenem Grund zählt vom anderen nur, was zwischen seinem Nullpunkt und dem liegt, was daran
    gefräst ist.

    ``is_own``: Dort fräst das Programm selbst, am selben Nullpunkt. Über dem, was es davon selbst
    fräst, gilt :func:`_deeper_than_later`.
    """
    reach = place.reach(leg.radius_mm)
    part = leg.within(reach)
    if part is None:
        return 0.0
    areas = [reach]
    outline = None if is_own else Area.around_all(place.areas)
    # Wie weit reicht, woran jemand nur genullt hat, weiß niemand. Zwischen zwei eigenen Stellen
    # steht es vielleicht.
    if _stays_at_home(part, ground, outline, is_one_spot=not place.is_outlined):
        # Der Nullpunkt liegt meist an seiner Kante, eine Bahn außen herum schon jenseits davon.
        corner = [area.wider(leg.radius_mm) for area in place.corner]
        solid = [] if is_own else place.solid(leg.radius_mm)
        areas = [Area.around_all((area, *corner)) for area in solid]
    return max(
        (
            math.inf if air_mm is None else air_mm - piece.lowest_mm
            for area in areas
            if (piece := leg.within(area)) is not None
        ),
        default=0.0,
    )


def _deeper_than_later(
    leg: Leg, own: Sequence[tuple[_Site, _Patch]], first: _Patch
) -> tuple[float, _Site | None]:
    """Nenne, wie viel tiefer es über sein eigenes Teil fährt als später zwischen den Schnitten, und
    an welchem Nullpunkt das liegt.

    Über einer Stelle und rund um sie zählt, wie hoch es dort fuhr. Zwischen ihr und dem Nullpunkt
    genügt es, so hoch zu sein wie über einer davon. Zeigt es an der ersten nicht, wie hoch die ist,
    dann vielleicht der Nullpunkt.
    """
    worst: tuple[float, _Site | None] = (0.0, None)
    alike = []
    for site, patch in own:
        passed_mm = patch.passed_mm
        if patch is first and passed_mm == math.inf:
            top_mm = _top_of(site.zero, [patch])
            passed_mm = _NONE_YET if top_mm is None else top_mm
        if patch.tool == leg.tool:
            alike.append((site, patch.area, passed_mm))
    for site, area, passed_mm in alike:
        part = leg.within(area.wider(BEYOND_MM + leg.radius_mm))
        if part is not None:
            worst = max(worst, (passed_mm - part.lowest_mm, site), key=lambda one: one[0])
    for at in (leg.begin, leg.end):
        here = [
            (passed_mm - at[2], site)
            for site, area, passed_mm in alike
            if site.ground_around(area).wider(AROUND_MM).has(at)
        ]
        if here:
            worst = max(worst, min(here, key=lambda one: one[0]), key=lambda one: one[0])
    return worst


def _has_zeroed(place: WorkPlace, site: _Site, patch: _Patch) -> bool:
    """Melde, ob jemand an dem Teil, an dem es hier fräst, dafür genullt hat."""
    is_for_it = place.program is None and is_same_zero(place.zero, site.zero)
    return is_for_it and patch.as_place(site.system, site.zero).is_touched_by(place)


def _stays_on_one(leg: Leg, own: Sequence[tuple[_Site, _Patch]]) -> bool:
    """Melde, ob ein Stück Weg ganz an einer Stelle bleibt, an der es selbst fräst. Dort steht dann
    sein Teil und kein anderes."""
    return any(patch.area.has(leg.begin) and patch.area.has(leg.end) for _, patch in own)


def _stays_at_home(leg: Leg, ground: _Ground, other: Area | None, *, is_one_spot: bool) -> bool:
    """Melde, ob ein Stück Weg über eigenem Grund bleibt.

    SAFETY: Over its own ground only what has really been milled there counts, for two parts may
    stand side by side, and right beside it the other one begins. And between two parts of its own a
    high one may stand. So what lies between the two ends must not swallow the other part.
    """
    ends = [[(zero, area) for zero, area in ground if area.has(at)] for at in (leg.begin, leg.end)]
    if is_one_spot:
        return any(one in ends[1] for one in ends[0])
    return any(
        zero == other_zero
        and area.apart_from(other_area) <= BEYOND_MM
        and (other is None or not Area.around_all((area, other_area)).swallows(other))
        for zero, area in ends[0]
        for other_zero, other_area in ends[1]
    )


class _Legs:
    """Stücke vom Weg, jedes nur einmal."""

    def __init__(self) -> None:
        self.found: list[tuple[int, Leg, bool, _Patch | _Descent | None]] = []
        """Je Stück, das wievielte es war, ob dabei der Nullpunkt des anderen Teils galt und zu
        welcher Stelle es gehört, falls es dort vielleicht schneidet."""

    def add(
        self,
        nth: int,
        leg: Leg,
        *,
        is_from_here: bool = False,
        cut: _Patch | _Descent | None = None,
    ) -> None:
        """Nimm eines dazu."""
        if len(self.found) == _MOST_LEGS:
            nth, last, was_from_here, _ = self.found[-1]
            self.found[-1] = nth, last.joined_with(leg), is_from_here and was_from_here, None
        elif not any(leg.goes_along(one) for _, one, *_ in self.found):
            self.found.append((nth, leg, is_from_here, cut))

    def forget_way_to(self, patch: _Patch) -> None:
        """Lass weg, was dort schnitt oder dorthin hinabführte. Neben dem Teil darf es dabei so tief
        sein, wie es will."""
        self.found = [one for one in self.found if one[3] is None or _patch_of(one[3]) is not patch]

    def forget_since(self, nth: int) -> None:
        """Lass weg, was seit dieser Fahrt dazukam."""
        while self.found and self.found[-1][0] >= nth:
            self.found.pop()


class _Other:
    """Ein bekannter Arbeitsplatz und was daran vorbeiführt."""

    def __init__(self, place: WorkPlace) -> None:
        self.place = place
        self.legs = _Legs()
        self.alert_mm = math.inf
        """Darunter ist dort vielleicht keine Luft mehr."""
        self.seen_in: _Patch | _Descent | None = None
        """An dieser Stelle fuhr es zuletzt im Vorschub oder hinab daran vorbei."""
        self.stands: WorkPlace | None = place
        """Was davon noch dasteht. Wo es selbst gefräst hat, steht jetzt sein Teil."""
        self._beside: WorkPlace | None = place
        """Und davon das, woran es nicht gerade selbst fräst. Ob es dasselbe Stück vom Tisch ist
        oder nur derselbe Spalt zwischen zwei Teilen, zeigt sich erst, wenn es damit fertig ist."""
        self._radius_mm = 0.0
        self._reach = self._outline = place.reach()
        self._areas: list[Area] = []

    def is_passed_with(self, radius_mm: float, unmeasured: int | None) -> None:
        """Ab jetzt fährt es mit diesem Werkzeug."""
        self._radius_mm = radius_mm
        self._look_at(self._beside)
        air_mm = self.place.free_above_mm if self.place.tool == unmeasured else None
        self.alert_mm = math.inf if air_mm is None else air_mm - LOWER_MM

    def is_touched_at(self, at: Point) -> bool:
        """Melde, ob genau hier eben jemand genullt hat, ohne dass schon ein Programm dort war."""
        return not self.place.is_outlined and any(
            area.wider(CLEARANCE_MM).has(at) for area in self.place.areas
        )

    def is_milled_at(self, at: Point) -> None:
        """Hier fräst es selbst, und vielleicht hat dort schon jemand gefräst oder genullt."""
        beside = self._beside
        if beside is None or not any(area.has(at) for area in beside.areas):
            return
        left = tuple(area for area in beside.areas if not area.has(at))
        self._look_at(beside.only(left) if left and beside.is_outlined else None)

    def is_done(self, milled: Area | None) -> None:
        """Damit ist es fertig. ``milled``: Hier hat es gefräst."""
        if self._beside is self.stands:
            return
        if milled is not None and self.stands is not None:
            self.stands = self.stands.without(milled)
        self._look_at(self.stands)

    def _look_at(self, place: WorkPlace | None) -> None:
        self._beside = place
        if place is not None:
            self._reach = place.reach(self._radius_mm)
            self._areas = place.solid(self._radius_mm)
            self._outline = Area.around_all(self._areas)

    def may_meet(self, begin: Point, end: Point, *, is_cut: bool) -> bool:
        """Schließe schnell aus, was weit daneben liegt. Das trifft fast jede Fahrt."""
        if self._beside is None:
            return False
        within = self._outline if is_cut else self._reach
        (x_min, x_max), (y_min, y_max) = within.x, within.y
        return (
            max(begin[0], end[0]) >= x_min
            and min(begin[0], end[0]) <= x_max
            and max(begin[1], end[1]) >= y_min
            and min(begin[1], end[1]) <= y_max
        )

    def meets(self, leg: Leg, *, is_cut: bool) -> bool:
        """Melde, ob ein Stück Weg dort zu tief ist.

        Wo es fräst, ist sein eigener Grund. Dann zählt nur, was dort wirklich gefräst ist.
        """
        if self._beside is None:
            return False
        areas = self._areas if is_cut else [self._reach]
        return not all(self.place.is_missed_by(leg, area) for area in areas)


@dataclass
class _Descent:
    """Seit dieser Fahrt geht es an derselben Stelle nur noch hinab."""

    since: int
    patch: _Patch | None = None
    """Und dort beginnt es dann im Vorschub."""


def _with_height(place: WorkPlace, cuts: Iterable[_Patch]) -> WorkPlace:
    """Nenne dazu, ab welcher Höhe an all diesen Stellen Luft ist: 1 mm über dem Nullpunkt oder
    höher, denn meist liegt der auf dem Teil.

    SAFETY: Whoever travels below the zero point may mill at another part, and the zero point lies
    on the one beside.
    """
    free_mm = max(patch.free_mm for patch in cuts)
    return replace(
        place,
        free_above_mm=max(free_mm, place.zero[2] + CLEARANCE_MM),
        reaches_zero=free_mm >= place.zero[2],
    )


def _top_of(zero: Zero, cuts: Iterable[_Patch]) -> float | None:
    """Nenne die Oberseite des Teils, falls der Nullpunkt darauf liegt.

    SAFETY: Whoever mills above the zero point has it on the table or on another part. Then a cut
    does not show how high this one is, for the first may go 5 mm deep at once.
    """
    z_mm = zero[2]
    if any(patch.first_cut_mm > z_mm + _SAME_MM for patch in cuts):
        return None
    return max(z_mm, *(patch.solid_until_mm for patch in cuts))


def _patch_of(one: _Patch | _Descent) -> _Patch | None:
    """Nenne die Stelle, an der es schneidet oder zu der es hinabgeht."""
    return one.patch if isinstance(one, _Descent) else one


class _Patch:
    """Hier fräst es an einem Stück: vom Eintauchen, bis es darüber hinweg zur Seite fährt."""

    __slots__ = (
        "_cut_before_mm",
        "_highest_mm",
        "_is_cut",
        "_x",
        "_y",
        "air_mm",
        "is_named",
        "leads_deeper",
        "lowest_mm",
        "passed_mm",
        "plunged_from_mm",
        "radius_mm",
        "settled_since",
        "since",
        "tool",
    )

    def __init__(self, since: int, is_named: bool, tool: int | None, passed_mm: float) -> None:
        self.since = self.settled_since = since
        self.is_named = is_named
        """An einer Stelle, die es selbst nennt. Wo der Bediener das Werkzeug hingestellt hat, zählt
        nicht."""
        self.leads_deeper = False
        """Von hier ging es gleich noch tiefer. Dann fuhr es vielleicht nur dorthin, und war es ein
        Schnitt, deckt der nächste meist dieselbe Fläche ab."""
        self.tool = tool
        self.passed_mm = passed_mm
        """So tief kam es dort, ohne zu schneiden."""
        self.radius_mm = 0.0
        self.lowest_mm = math.inf
        self.plunged_from_mm = _NONE_YET
        self.air_mm = _NONE_YET
        """So hoch fuhr es kurz davor. Weiß das niemand, dann so hoch wie danach."""
        self._highest_mm = _NONE_YET
        """So hoch schnitt es seitwärts."""
        self._cut_before_mm = _NONE_YET
        """Und so hoch an derselben Stelle davor."""
        self._is_cut: bool | None = None
        """``None``: Wie hoch es davor fuhr, weiß niemand."""
        self._x = self._y = (math.inf, -math.inf)

    @property
    def area(self) -> Area:
        """Nenne das Rechteck darum."""
        return Area(self._x, self._y)

    @property
    def solid_until_mm(self) -> float:
        """Nenne, wie hoch das Teil hier höchstens ist: bis zum höchsten Schnitt, und wo es nur
        eintaucht, bis dorthin, wo es damit begann."""
        if self._highest_mm > _NONE_YET:
            return self._highest_mm + CLEARANCE_MM
        return self.plunged_from_mm

    @property
    def has_gone_sideways(self) -> bool:
        """Melde, ob es dort zur Seite fuhr und nicht nur hinab."""
        return self._highest_mm > _NONE_YET

    @property
    def cut_mm(self) -> float:
        """Nenne, wie hoch es dort höchstens schnitt."""
        return self._highest_mm if self.has_gone_sideways else self.lowest_mm

    @property
    def first_cut_mm(self) -> float:
        """Nenne das auch für alles, was davon dazugehört."""
        return max(self.cut_mm, self._cut_before_mm)

    @property
    def is_decided(self) -> bool:
        """Melde, ob schon klar ist, ob es dort fräst."""
        return self._is_cut is not None

    def decide(self, level_mm: float) -> bool:
        """Es ist hier fertig. Entscheide, ob es gefräst hat, und melde es."""
        if self.air_mm > _NONE_YET:
            self._is_cut = self.lowest_mm < self.air_mm - _SAME_MM
        elif level_mm > _NONE_YET:
            self._is_cut = self.is_cut(level_mm)
        return self.is_cut(level_mm)

    def is_cut(self, level_mm: float) -> bool:
        """Melde, ob es dort fräst: tiefer, als es kurz davor fuhr. Weiß das niemand, dann tiefer
        als sonst irgendwo, oder ohne von dort noch weiter hinabzufahren."""
        if self._is_cut is not None:
            return self._is_cut
        is_known = level_mm > _NONE_YET
        return is_known and (self.lowest_mm < level_mm - _SAME_MM or not self.leads_deeper)

    def add(self, begin: Point, points: Sequence[Point], *, is_sideways: bool) -> None:
        """Hier fräst es weiter.

        SAFETY: From where the move begins. A slot milled with a single line, after a plunge beside
        the part, was nothing but a point at its far end.
        """
        (x_min, x_max), (y_min, y_max) = self._x, self._y
        if is_sideways:
            x_min, x_max = min(x_min, begin[0]), max(x_max, begin[0])
            y_min, y_max = min(y_min, begin[1]), max(y_max, begin[1])
        for x, y, z in points:
            x_min, x_max = min(x_min, x), max(x_max, x)
            y_min, y_max = min(y_min, y), max(y_max, y)
            self.lowest_mm = min(self.lowest_mm, z)
            if is_sideways:
                self._highest_mm = max(self._highest_mm, z)
        self._x, self._y = (x_min, x_max), (y_min, y_max)

    def is_only_a_way_to(self, height_mm: float) -> bool:
        """Melde, ob es hier nur im Vorschub herunterkam und so tief im Eilgang weiterfährt. Aus
        einem Loch heraus ginge das nicht."""
        return not self.has_gone_sideways and height_mm <= self.lowest_mm + _SAME_MM

    def is_left_by(self, begins_mm: float, lowest_mm: float, *, is_sideways: bool) -> bool:
        """Melde, ob es mit dieser Fahrt an einer anderen Stelle weitergeht."""
        if self.has_gone_sideways and (not is_sideways or lowest_mm < self.lowest_mm - _SAME_MM):
            return True  # Es taucht noch einmal ein. Davor fuhr es vielleicht nur.
        return min(begins_mm, lowest_mm) > self.cut_mm + _SAME_MM

    @property
    def free_mm(self) -> float:
        """Nenne, ab wo dort Luft ist. Unendlich: Das weiß niemand."""
        return max(self.air_mm, self.solid_until_mm) if self.air_mm > _NONE_YET else math.inf

    def as_place(self, system: int, zero: Zero) -> WorkPlace:
        """Nenne, was man allein von dieser Stelle über das Teil weiß."""
        place = WorkPlace(
            system,
            zero,
            (self.area,),
            solid_until_mm=self.solid_until_mm,
            top_mm=_top_of(zero, [self]),
            tool=self.tool,
            radius_mm=self.radius_mm,
        )
        return _with_height(place, [self]) if self.free_mm < math.inf else place

    def join(self, other: _Patch) -> None:
        """Umfasse auch das andere."""
        both = Area.around_all((self.area, other.area))
        self._x, self._y = both.x, both.y
        self.air_mm = max(self.air_mm, other.air_mm)
        self.radius_mm = min(self.radius_mm, other.radius_mm)
        self.lowest_mm = min(self.lowest_mm, other.lowest_mm)
        self.passed_mm = min(self.passed_mm, other.passed_mm)
        self.plunged_from_mm = max(self.solid_until_mm, other.solid_until_mm)
        self._cut_before_mm = max(self.first_cut_mm, other.first_cut_mm)
        self._highest_mm = _NONE_YET
        self.leads_deeper = self.leads_deeper and other.leads_deeper
        self.since = min(self.since, other.since)
        self.settled_since = min(self.settled_since, other.settled_since)


class _Site:
    """Ein Nullpunkt, an dem es fräst."""

    def __init__(self, system: int, zero: Zero) -> None:
        self.system = system
        self.zero = zero
        self.patches: list[_Patch] = []

    def keep(self, patch: _Patch, level_mm: float) -> _Patch:
        """Merke dir, wo es eben gefräst hat. Was ineinander liegt, wird eines."""
        is_cut = patch.is_cut(level_mm)
        alike = [
            one
            for one in self.patches
            if (one.is_named, one.tool, one.is_cut(level_mm), one.is_decided)
            == (patch.is_named, patch.tool, is_cut, patch.is_decided)
        ]
        grown_mm, apart_mm, at = min(
            (
                (one.area.grown_by(patch.area), abs(one.lowest_mm - patch.lowest_mm), n)
                for n, one in enumerate(alike)
            ),
            default=(0.0, 0.0, -1),
        )
        # SAFETY: As long as nobody knows how high it travels, a way there may look like a cut. Then
        # the two must not become one, only because the way leads over the part.
        is_one = grown_mm <= _SAME_MM and (is_cut or apart_mm <= _SAME_MM)
        if at < 0 or (not is_one and len(alike) < MOST_AREAS):
            self.patches.append(patch)
            return patch
        alike[at].join(patch)
        return alike[at]

    def ground(self, patch: _Patch) -> Area:
        """Nenne, was dort sein eigener Grund ist: der Schnitt, und am Nullpunkt auch das Stück bis
        dorthin.

        SAFETY: From one zero point it may mill at two parts, or only at the one beside. What lies
        between them is not its own.
        """
        is_here = patch.area.apart_from(Area.around(self.zero)) <= BEYOND_MM
        return self.ground_around(patch.area) if is_here else patch.area

    def ground_around(self, area: Area) -> Area:
        """Nenne das Stück von seinem Teil, das zu dieser Stelle gehört: bis zum Nullpunkt."""
        return Area.around_all((area, Area.around(self.zero)))

    def cuts(self, level_mm: float) -> list[_Patch]:
        """Nenne, wo es fräst. Sieht nichts nach einem Schnitt aus, dann dort, von wo aus es nicht
        weiter hinabging, und in den Lagen darüber.

        SAFETY: Not where it only goes along with a feed. Such a way across the table would take
        every part off it that it passes.
        """
        lowest = [patch for patch in self.patches if not patch.leads_deeper]
        return [patch for patch in self.patches if patch.is_cut(level_mm)] or [
            patch for patch in self.patches if any(one.area.holds(patch.area) for one in lowest)
        ]

    def as_place(self, level_mm: float) -> WorkPlace:
        """Nenne, was man danach über das Teil an diesem Nullpunkt weiß.

        SAFETY: From one zero point it may mill at two parts. How high it travels over one of them
        says nothing about the other.
        """
        cuts = self.cuts(level_mm)
        areas = gathered(patch.area for patch in cuts)
        radius_mm = min(patch.radius_mm for patch in cuts)
        place = WorkPlace(self.system, self.zero, areas, radius_mm=radius_mm)
        tools = {patch.tool for patch in cuts}
        if len(tools) > 1:
            return place
        known = [patch for patch in cuts if patch.free_mm < math.inf]
        is_known = bool(known) and all(
            patch.free_mm < math.inf or any(patch.area.is_same_spot(one.area) for one in known)
            for patch in cuts
        )
        place = replace(
            place,
            solid_until_mm=max(patch.solid_until_mm for patch in cuts),
            top_mm=_top_of(self.zero, cuts),
            tool=tools.pop(),
        )
        return _with_height(place, known) if is_known else place
