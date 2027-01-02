"""Beobachtet, wo ein Programm fräst und woran es dabei vorbeifährt (:mod:`core.work_place`)."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final, Literal, NamedTuple

from core.tool_data import ToolData
from core.work_place import (
    AROUND_MM,
    BEYOND_MM,
    CLEARANCE_MM,
    LOWER_MM,
    MOST_AREAS,
    OVERLAP_MM,
    Area,
    Leg,
    Meeting,
    Point,
    Program,
    Whereabouts,
    WorkPlace,
    WorkPlaces,
    Zero,
    closest,
    gathered,
    grounds_beside,
    is_mere_overrun,
    is_same_corner,
    is_same_zero,
    less_around,
    wider_of,
)

_SAME_MM: Final = 0.001
_MOST_LEGS: Final = 30
"""So viele verschiedene Stücke Weg je Teil. Alle weiteren gelten als eines, das irgendwo liegt."""
_MOST_SITES: Final = 10
_MOST_LEFT_PARTS: Final = 30
"""So viele Teile, an denen es fertig ist. Danach fragt der Dialog ohnehin schon."""
_MOST_AT_ONCE_MM: Final = 20.0
"""So tief geht es zum ersten Schnitt an einem Teil höchstens im Vorschub hinab, samt der Luft
darüber."""
_STRAIGHT_ON: Final = 0.7
"""Biegt es weiter ab als 45°, beginnt eine neue Bahn. Das ist der Kosinus davon."""
_ASLANT: Final = 0.1
"""Eine Bahn, die nur so wenig schräg liegt, läuft nur in ihrer Richtung über."""
_FULL: Final = 0.9
"""So viel vom Rechteck darum muss ein Teil füllen, damit darin kein Platz für ein anderes ist."""
_NONE_YET: Final = -math.inf
"""So hoch wie nichts."""
_NOWHERE: Final = ((math.inf, -math.inf), (math.inf, -math.inf))
_THIS_ONE: Final = Program("")
"""Das Programm, dessen Fahrten es gerade verfolgt. Wie es heißt, spielt hier keine Rolle."""


class Trace:
    """Verfolgt die Fahrten eines Programms und hält jede gegen die bekannten Arbeitsplätze.

    SAFETY: Every move, from where the machine really stands to the end of the program. What it
    means to do there does not count: A tool that is parked, homed or changed comes down again
    somewhere, and the next part may lie behind another one (B-306).
    """

    def __init__(self, known: WorkPlaces | None = None, held: ToolData | None = None) -> None:
        """``held``: Im Probelauf steht Z ganz oben, und dieses Werkzeug steckt die ganze Zeit."""
        self._known = WorkPlaces(is_complete=True) if known is None else known
        self._held = held
        self._others = [_Other(place) for place in self._known.known]
        self._watched = list(self._others)
        """Ohne die, von denen nichts mehr dasteht, weil es dort selbst gefräst hat."""
        self._nth = 0
        self._descent = _Descent(1, _NONE_YET)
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
        self._left_parts: list[_LeftPart] = []
        """Daran hat es gefräst, und danach zählte ein anderer Nullpunkt."""
        self._over_the_top: dict[float, _Legs] = {}
        """Ganz oben zur Seite, je Länge des Werkzeugs, mit dem es das tat."""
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
        self._crossed_since = 0
        """Mit dieser Fahrt."""
        self._came_mm = math.inf
        """Und so hoch, wenn auch die vom Start zählt oder die vom Nullpunkt davor."""
        self._ways: list[_Way] = []
        """So fährt es an jedem Nullpunkt, bis es dort zum ersten Mal schneidet."""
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
        self._parked_at: float = math.inf
        """Mit dieser Fahrt ging es zum ersten Mal an einen Platz der Maschine. Wo es begann, ist
        danach gleich."""
        self.first_cut_at: int | None = None
        """So viele Stellen der Bahn liegen vor dem ersten Schnitt. Fest steht das am Ende."""
        self.first_cut_from: tuple[int, Zero] | None = None
        """Und von diesem Nullpunkt aus zählt es dort, samt seinem System."""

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
        at: int = 0,
    ) -> None:
        """Verfolge eine Fahrt. Alle Lagen sind die der wirklichen Spitze. ``at``: So viele Stellen
        der Bahn sind davor aufgezeichnet.

        ``names`` sagt, ob sie X und Y an eine Stelle fährt, für die der Nullpunkt zählt, oder
        ``None``, wenn für sie keiner zählt, ``names_height``, ob sie selbst sagt, wie hoch sie
        endet. Danach zu fragen kostet Zeit, nach ``goes_by_machine`` nicht.
        """
        self._nth += 1
        end = points[-1]
        if is_sideways and self._held is not None:
            self.cross_at_the_top(line, begin, points, self._held)
        elif is_sideways and begins_on_top and ends_on_top:
            self.cross_at_the_top(line, begin, points, tool)
        if kind == "feed" and begins_on_top and ends_on_top:
            kind = "rapid"  # Ganz oben fräst niemand.
        stays_down = is_sideways and end[2] <= begin[2] + _SAME_MM
        if stays_down and kind == "rapid":
            self._came_down_to(begin[2])
        if zero is not self._zero:
            self._work_from(system, zero, begin, begins_on_top=begins_on_top)
        if kind == "probe":
            # Dorthin wollte es, und es tastet nur.
            self._ways[-1].legs.forget_since(self._descent.since)
        if tool is not self._tool:
            self._take(tool)
        lowest_mm = end[2] if len(points) == 1 else min(point[2] for point in points)
        falls = lowest_mm < begin[2] - _SAME_MM
        goes = is_sideways or falls
        descent = self._descent
        rises = end[2] > begin[2] + _SAME_MM
        if is_sideways or rises:
            self._descent = _Descent(self._nth + 1, end[2])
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
        is_ramp = patch is not None and patch.is_ramp and kind == "feed" and is_sideways
        is_going_on = is_ramp and end[2] < begin[2] - _SAME_MM
        if (
            patch is not None
            and not is_going_on
            and patch.is_left_by(begin[2], lowest_mm, is_sideways=is_sideways)
        ):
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
            self._came_mm = math.inf if ends_on_top else end[2]
            self._crossed_mm = self._came_mm if self._chose_height else math.inf
            self._crossed_since = self._nth
        if kind == "feed":
            if patch is None:
                patch = _Patch(self._nth, self._has_arrived, self._unmeasured, entry_mm)
                patch.line, patch.begins_at, patch.at = line, begin, at
                patch.crossed_mm, patch.came_mm = self._crossed_mm, self._came_mm
                patch.came_with, patch.came_named_mm = self._crossed_since, self._crossed_mm
                patch.shown_mm = begin[2] if had_chosen_height and falls else math.inf
                patch.radius_mm, patch.most_mm = self._radius_mm, -tool.length_mm
                if self._radius_mm <= AROUND_MM:  # Bei einem schmalen spielt es keine Rolle.
                    patch.overrun_mm = (self._radius_mm, self._radius_mm)
                patch.settled_since, descent.patch = descent.since, patch
                patch.plunged_from_mm = patch.begun_mm = begin[2]
                if abs(begin[2] - zero[2]) <= CLEARANCE_MM:
                    # SAFETY: Beside the part it has gone down with a rapid, right to the zero
                    # point. So that one may be the table, and it cuts a plate through (B-355).
                    patch.begun_mm = max(begin[2], descent.from_mm)
                patch.air_mm, self._air_mm = self._air_mm, _NONE_YET
                self._patch = patch
            patch.add(begin, points, is_sideways=is_sideways)
        is_cut = is_cut and self._has_arrived
        if is_cut and not self._has_cut and patch is not None:
            self._has_cut, self._ways[-1].settled_since = True, patch.settled_since
        if not self._has_cut and kind != "probe" and not (begins_on_top and ends_on_top):
            self._keep(self._ways[-1].legs, line, begin, points)
        if self._watched and kind != "probe" and not (begins_on_top and ends_on_top):
            lowest_mm = min(begin[2], lowest_mm)
            leads_to = patch if kind == "feed" else None if is_sideways else descent
            self._look_around(line, begin, points, lowest_mm, is_cut=is_cut, leads_to=leads_to)

    def cross_at_the_top(
        self, line: int, begin: Point, points: Sequence[Point], tool: ToolData
    ) -> None:
        """Halte eine Fahrt zur Seite gegen die bekannten Teile, während Z ganz oben steht.

        SAFETY: There is nothing higher to go to, and nobody asked. But a long tool still reaches
        down into a high part. „Sicher anfahren“ led it 20 mm deep through one that had just been
        milled (B-392). What stands there and is unknown nobody can tell, so only known ones count.

        Ohne Länge weiß niemand, wo die Spitze steht. Dann gilt sie als die der leeren Spindel, und
        so hoch reicht kein Teil.
        """
        legs = self._over_the_top.setdefault(tool.length_mm, _Legs())
        here = (*begin[:2], -tool.length_mm)
        for x, y, *_ in points:
            there = (x, y, -tool.length_mm)
            leg = Leg(line, here, there, tool.diameter_mm / 2)
            for other in self._others:
                other.is_crossed_at_the_top(self._nth, leg)
            if self._held is None:
                legs.add(self._nth, leg)  # Im Probelauf ist das jede Fahrt.
            here = there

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
            self._parked_at = min(self._parked_at, self._nth)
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

    def _work_from(self, system: int, zero: Zero, begin: Point, *, begins_on_top: bool) -> None:
        """Ab jetzt zählt dieser Nullpunkt.

        Wer X, Y und Z genullt hat, beginnt oft gleich dort mit dem Vorschub. Das Programm nennt X
        und Y dann nicht. SAFETY: That holds for this zero point only. Whoever goes on to another
        one has yet to get there.
        """
        self._close_patch()
        self._air_mm = _NONE_YET
        if self._zero is not None and is_same_zero(self._zero, zero):
            self._zero = zero
            return
        begins_here = self._nth == 1 and math.dist(begin[:2], zero[:2]) <= _SAME_MM
        if begins_here or (self._begins_at_zero and not self._has_cut):
            self._is_placed, self._has_arrived = (begins_here, begins_here), False
        self._leave_part(begin[2] if self._came_up and not begins_on_top else math.inf)
        if self._zero is not None and abs(zero[2] - self._zero[2]) > LOWER_MM:
            # SAFETY: „Z5“ of the flat part is a height inside the high one.
            self._chose_height, self._crossed_mm = False, math.inf
        self._zero, self._begins_at_zero, self._has_cut = zero, begins_here, False
        self._ways = [way for way in self._ways if way.legs.found]
        self._ways = [*self._ways[: _MOST_LEFT_PARTS - 1], _Way(self._nth)]
        if zero not in self._sites and len(self._sites) < _MOST_SITES:
            self._sites[zero] = _Site(system, zero)
        self._site = self._sites.get(zero, self._site)

    def _leave_part(self, height_mm: float) -> None:
        """Was es an diesem Nullpunkt gefräst hat, steht noch da, wenn gleich ein anderer zählt. So
        hoch ist es davon aufgestiegen.

        SAFETY: Whoever puts two programs into one file goes on with „G0 Z5“ after „G55“. That is
        5 mm above the flat part, and 35 mm inside the high one which it has just milled (B-325).
        """
        site = self._site
        if self._left is not None and self._left.air_mm == _NONE_YET and height_mm < math.inf:
            self._left.air_mm = height_mm
        cuts = site.cuts(self._level_mm)
        if not site.is_milled_anew or not any(patch.is_named for patch in cuts):
            return
        site.is_milled_anew = False
        self._watched = [other for other in self._watched if not other.is_left_at(site)]
        self._left_parts = [
            other for other in self._left_parts if other.legs.found or other in self._watched
        ]
        if len(self._left_parts) == _MOST_LEFT_PARTS:
            return
        left = _LeftPart(site, self._level_mm)
        left.is_passed_with(self._radius_mm, self._unmeasured)
        self._left_parts.append(left)
        self._watched.append(left)

    def _take(self, tool: ToolData) -> None:
        self._tool, self._radius_mm = tool, tool.diameter_mm / 2
        # SAFETY: Without a length nobody knows where the tip is. That goes for an empty spindle as
        # well: After a restart LinuxCNC does not know what is in it.
        self._unmeasured = None if tool.length_mm else tool.number
        for other in (*self._others, *self._left_parts):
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
            self._left.shown_mm = min(self._left.shown_mm, height_mm)
            self._left.crossed_mm = min(self._left.crossed_mm, height_mm)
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
        self._site.is_milled_anew = True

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
        way = Area.around(begin, *points)
        (x_low, x_high), (y_low, y_high) = way.x, way.y
        # Das läuft für jede Fahrt und jedes bekannte Teil. Die meisten sind weit weg.
        for other in self._watched:
            if lowest_mm >= other.alert_mm:
                continue
            (x_min, x_max), (y_min, y_max) = other.outline if is_cut else other.reach
            if x_high < x_min or x_low > x_max or y_high < y_min or y_low > y_max:
                continue
            place = other.place
            is_from_here = other.is_at(site)
            is_zeroed_for_this = place.program is None and place.system == site.system
            if is_zeroed_for_this and other.alert_mm == math.inf:
                continue  # Hier fräst es gleich, und wie hoch das Teil ist, zeigt nur Z.
            is_its_own = is_from_here or is_zeroed_for_this
            # Ob es schneidet, zeigt sich erst mit der nächsten Fahrt nach oben. Bis dahin genügt je
            # Stelle ein Stück.
            is_seen = is_its_own and is_unclear and other.seen_in is leads_to
            here = begin
            for there in points:
                if is_cut:
                    other.is_milled_at(there)
                if not (is_seen or (is_its_own and is_cut)):
                    leg = self._leg(line, here, there)
                    if other.meets(leg, is_cut=is_cut):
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
        own_cuts = [(site, patch) for site in sites for patch in site.cuts(level_mm)]
        own = [(site, patch) for site, patch in own_cuts if patch.is_named]
        found = [
            *self._meets_others(own),
            *self._meets_left_parts(own),
            *self._meets_own(own),
            *self._meets_an_edge(own),
            *self._meets_unknown(_ground_of(own)),
            *self._meets_at_the_top(own),
            *self._meets_its_own_at_the_top(sites),
        ]
        found.sort(key=lambda one: one[0])
        places = tuple(site.as_place(level_mm) for site in sites)
        if own_cuts:
            site, first = min(own_cuts, key=lambda one: one[1].since)
            self.first_cut_at, self.first_cut_from = first.at, (site.system, site.zero)
        return Whereabouts(places, tuple(meeting for _, meeting in found), _first_of(own_cuts))

    def _meets_others(self, own: Sequence[tuple[_Site, _Patch]]) -> Iterator[tuple[int, Meeting]]:
        shown = self._shown_before(own)
        own_ground = _ground_of(own, shown)
        for other in self._others:
            home = self._ground_since(other.place, own, has_overrun=True)
            place = other.place.clear_of(self._ground_since(other.place, own, has_overrun=False))
            if place is None:
                continue
            rest: WorkPlace | None = place
            is_set_elsewhere = self._is_set_elsewhere(place, own)
            ground = [] if is_set_elsewhere else _ground_of(own, shown, beside=place)
            rest_ground = [] if is_set_elsewhere else own_ground
            since = shown_mm = math.inf
            for site, patch in [] if is_set_elsewhere else own:
                is_here = _has_zeroed(place, site, patch)
                if is_here or place.without(patch.place) is not place:
                    since, shown_mm = min(since, patch.since), min(shown_mm, patch.passed_mm)
                    rest = rest and rest.without(patch.place, site.corner_for(patch))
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
                    # SAFETY: From the same zero point it may not come lower than its top, even if
                    # it goes on like that afterwards: Then it has forgotten the length of its tool.
                    is_known = is_from_here and place.top_mm is not None
                    is_own = is_replaced and shown_mm < math.inf and not is_known
                    deeper_mm = _deeper_over(place, leg, ground, air_mm, home=home, is_own=is_own)
                # SAFETY: What it does not mill itself still stands there, even its own part beside
                # its cuts.
                if rest is not None:
                    here = [patch for _, patch in own if patch.holds(leg)]
                    if here:
                        beside_mm = _deeper_in_a_cut(rest, leg, here, air_mm)
                    else:
                        beside_mm = _deeper_over(rest, leg, rest_ground, air_mm, home=home)
                    deeper_mm = max(deeper_mm, beside_mm)
                if deeper_mm > LOWER_MM:
                    yield nth, self._meeting(nth, leg, place, deeper_mm)

    def _meets_at_the_top(
        self, own: Sequence[tuple[_Site, _Patch]]
    ) -> Iterator[tuple[int, Meeting]]:
        """Nenne die Teile, die bis zu einer Spitze hinaufreichen, die ganz oben daran vorbeifährt.

        Im Probelauf fräst niemand, und so steht dort die ganze Zeit dasselbe.
        """
        for other in self._others:
            if other.crossed_at_the_top is None:
                continue
            nth, leg = other.crossed_at_the_top
            place = other.place.clear_of(self._ground_since(other.place, own, has_overrun=False))
            is_replaced = self._held is None and any(
                patch.since <= nth and other.place.without(patch.place) is not other.place
                for _, patch in own
            )
            if place is None or is_replaced or self._known.is_free(leg):
                continue
            is_own = any(other.is_at(site) for site, _ in own)
            yield nth, other.meeting_at_the_top(leg, place, is_own=is_own)

    def _meets_its_own_at_the_top(self, sites: Iterable[_Site]) -> Iterator[tuple[int, Meeting]]:
        """Nenne, was es selbst fräst und was bis zu einer solchen Spitze hinaufreicht.

        SAFETY: It mills the high part with a short tool, and then goes across to the flat one with
        a long one (B-400). In a dry run nobody changes the tool, so the long one may be in all the
        time, and it goes wherever the program mills.
        """
        for site in sites:
            part = _LeftPart(site, self._level_mm)
            if self._held is not None:
                first = min(site.cuts(self._level_mm), key=lambda patch: patch.since)
                at = (*first.begins_at[:2], -self._held.length_mm)
                crossings = [(first.since, Leg(first.line, at, at, self._held.diameter_mm / 2))]
            else:
                found = (one[:2] for legs in self._over_the_top.values() for one in legs.found)
                crossings = sorted(found, key=lambda one: one[0])
            for nth, leg in crossings:
                part.is_crossed_at_the_top(nth, leg)
            if part.crossed_at_the_top is not None:
                nth, leg = part.crossed_at_the_top
                yield nth, part.meeting_at_the_top(leg, part.place, is_own=True)

    def _shown_before(self, own: Sequence[tuple[_Site, _Patch]]) -> _Ground:
        """Nenne, wo an seinen Nullpunkten schon ein Programm vor ihm gefräst hat. Auch dort steht
        sein Teil, und mancher Bohrer fährt darüber von Ecke zu Ecke."""
        zeros = {site.zero for site, _ in own}
        return [
            _Spot(zero, area, inside.wider(min(place.radius_mm, AROUND_MM)))
            for place in (known.without_edges() for known in self._known.known)
            if place.program is not None
            for zero in zeros
            if is_same_zero(zero, place.zero)
            for area, inside in zip(place.areas, place.places, strict=True)
        ]

    def _ground_since(
        self, place: WorkPlace, own: Sequence[tuple[_Site, _Patch]], *, has_overrun: bool
    ) -> list[Area]:
        """Nenne, wo sicher das Teil dieses Programms steht und nicht mehr das andere: An dessen
        Nullpunktsystem ist seither neu genullt. ``has_overrun``: Und wo ein Messerkopf dabei über
        das Teil hinausläuft. Dort steht vielleicht noch das andere (B-351).

        Whoever clamps one part after the other in the same vice has a new one each time, and the
        holes of the one before are gone. SAFETY: What lies beside may still stand there. And only
        who has touched or milled it right here has a new one here. Whoever has forgotten X and Y
        has set Z at another place, and the program goes to the old one.
        """
        sites = [site for site in self._sites.values() if site.system == place.system]
        if any(is_same_zero(site.zero, place.zero) for site in sites):
            return []
        found: list[Area] = []
        for site in sites:
            cuts = [patch.as_place(site.system, site.zero) for one, patch in own if one is site]
            here = [
                known.without_edges()
                for known in self._known.known
                if known.system == site.system and is_same_zero(known.zero, site.zero)
            ]
            touched, milled = (
                [area for one in ones for area in (one.areas if has_overrun else one.places)]
                for ones in (here, cuts)
            )
            zero = Area.around(site.zero)
            areas = [zero, *touched, *milled]
            inside = [zero, *(area for one in (*here, *cuts) for area in one.places_in_it)]
            grounds = grounds_beside(place, areas, inside) if cuts else []
            found += [
                one.wider(AROUND_MM) for one in grounds if any(one.holds(area) for area in touched)
            ]
        return found

    def _is_set_elsewhere(self, place: WorkPlace, own: Sequence[tuple[_Site, _Patch]]) -> bool:
        """Melde, ob Z an der Ecke dieses Teils weit weg von dort neu gesetzt ist, wo das Programm
        fräst.

        SAFETY: Then he has clamped the new part somewhere else and forgotten X and Y. Where the
        program mills, this one still stands.
        """
        for site in self._sites.values():
            is_reset = is_same_corner(place.zero, site.zero) and place.system == site.system
            if not is_reset or is_same_zero(place.zero, site.zero):
                continue
            touched = [
                area
                for known in self._known.known
                if known.program is None and is_same_zero(known.zero, site.zero)
                for area in known.areas
            ]
            cuts = [patch.area for one, patch in own if one is site]
            is_near = any(cut.apart_from(area) <= BEYOND_MM for cut in cuts for area in touched)
            if touched and cuts and not is_near:
                return True
        return False

    def _meets_left_parts(
        self, own: Sequence[tuple[_Site, _Patch]]
    ) -> Iterator[tuple[int, Meeting]]:
        """Vergleiche den Weg an einem zweiten Nullpunkt mit dem, was es an einem davor gefräst
        hat."""
        ground = _ground_of(own)
        for other in self._left_parts:
            place = replace(other.place, program=None)
            for nth, leg, is_from_here, cut in other.legs.found:
                is_cut = cut is not None and self._is_part_of_a_cut(cut)
                if is_cut or self._known.is_free(leg):
                    continue
                air_mm = place.air_for(leg, is_from_here=is_from_here)
                deeper_mm = _deeper_over(place, leg, ground, air_mm)
                if deeper_mm > LOWER_MM:
                    yield nth, self._meeting(nth, leg, place, deeper_mm, is_own=True, is_done=True)

    def _is_part_of_a_cut(self, one: _Patch | _Descent) -> bool:
        """Melde, ob ein Stück Weg ein Schnitt ist oder zu einem hinabführt. Weiß niemand, wie hoch
        es fährt, gilt jeder Vorschub am eigenen Teil als Schnitt."""
        patch = _patch_of(one)
        if patch is None:
            return False
        is_known = self._level_mm > _NONE_YET or patch.is_decided
        return patch.is_cut(self._level_mm) if is_known else True

    def _meets_own(self, own: Sequence[tuple[_Site, _Patch]]) -> Iterator[tuple[int, Meeting]]:
        """Vergleiche den Weg zum ersten Schnitt an jedem Nullpunkt mit dem, was es von seinem
        eigenen Teil später selbst zeigt.

        SAFETY: Two parts of different height in one program. It ends above the high one, and at the
        next start it comes down from there to the height of the flat one. Or it goes from the flat
        one to the high one, and names its height there only when it has arrived.
        """
        for way in self._ways:
            later = [(site, patch) for site, patch in own if patch.since >= way.since]
            if not later:
                continue
            first = min((patch for _, patch in later), key=lambda patch: patch.since)
            for nth, leg, *_ in way.legs.found:
                if nth >= min(first.settled_since, way.settled_since):
                    break  # Hier geht es zum ersten Schnitt hinab, so tief es will.
                if self._known.is_free(leg):
                    continue
                deeper_mm, site = _deeper_than_later(nth, leg, later, first)
                if site is not None and deeper_mm > LOWER_MM:
                    place = site.as_place(self._level_mm)
                    yield nth, self._meeting(nth, leg, place, deeper_mm, is_own=True)

    def _meets_an_edge(self, own: Sequence[tuple[_Site, _Patch]]) -> Iterator[tuple[int, Meeting]]:
        """Vergleiche, wie hoch es an seinem Teil fährt, mit der Kante, an der er genullt hat.

        SAFETY: The next part is higher, he zeroes X and Y at its edges and forgets Z. There the tip
        stood higher than the program ever goes between its cuts (B-336).
        """
        for known in self._known.known:
            if known.program is not None or known.free_above_mm is not None:
                continue
            for site in {id(site): site for site, _ in own}.values():
                if known.system != site.system or not is_same_zero(known.zero, site.zero):
                    continue
                place = site.as_place(self._level_mm)
                edge_mm, free_mm = known.flank_mm, place.free_above_mm
                if edge_mm is None or free_mm is None or known.tool != place.tool:
                    continue
                first = min((one for at, one in own if at is site), key=lambda one: one.since)
                (x, y), _ = first.area.corners
                leg = Leg(first.line, (x, y, free_mm), (x, y, free_mm), first.radius_mm, known.tool)
                if edge_mm - free_mm > LOWER_MM:
                    yield first.since, self._meeting(first.since, leg, known, edge_mm - free_mm)

    def _meets_unknown(self, ground: _Ground) -> Iterator[tuple[int, Meeting]]:
        if self._known.is_complete:
            return
        home = [spot.area.wider(AROUND_MM) for spot in ground]
        for nth, leg, *_ in self._approach.found:
            is_at_home = all(any(area.has(at) for area in home) for at in (leg.begin, leg.end))
            if not (is_at_home or self._known.is_free(leg)):
                yield nth, self._meeting(nth, leg, None, math.inf)

    def _meeting(
        self,
        nth: int,
        leg: Leg,
        place: WorkPlace | None,
        deeper_mm: float,
        *,
        is_own: bool = False,
        is_done: bool = False,
    ) -> Meeting:
        return Meeting(
            leg,
            place,
            None if deeper_mm == math.inf else deeper_mm,
            is_own=is_own,
            is_early=nth <= min(self._arrived_at, self._parked_at),
            is_done=is_done,
        )


def _first_of(cuts: Sequence[tuple[_Site, _Patch]]) -> Point | None:
    """Nenne, wo es zum ersten Mal schneidet, und wie tief es an dieser Stelle je kommt.

    Auch eine Stelle, an die der Bediener das Werkzeug gestellt hat. Ob das Programm sie selbst
    nennt, zeigt sich erst, wenn man es von woanders beginnen lässt (:mod:`core.run_beginning`).
    Manches kommt im Vorschub herunter und taucht dann weiter ein. Steht es dabei schon über der
    Stelle, sind das zwei Schnitte, sonst nur einer. So tief wie der tiefste ist es in beiden
    Fällen.
    """
    if not cuts:
        return None
    _, first = min(cuts, key=lambda one: one[1].since)
    x, y, _ = first.begins_at
    here = [patch.lowest_mm for _, patch in cuts if patch.area.has((x, y))]
    return x, y, min([first.lowest_mm, *here])


class _Spot(NamedTuple):
    """Eine Stelle vom eigenen Grund."""

    zero: Zero
    area: Area
    """Wo es dort fräst, und das Stück bis zum Nullpunkt."""
    swept: Area
    """Und so weit reicht dabei der Fräser, ohne den Überlauf. Dort steht kein anderes Teil."""


_Ground = Sequence[_Spot]
"""Sein eigener Grund."""


def _ground_of(
    own: Sequence[tuple[_Site, _Patch]], shown: _Ground = (), *, beside: WorkPlace | None = None
) -> _Ground:
    """Nenne seinen eigenen Grund. ``shown``: Dort hat ein Programm vor ihm am selben Nullpunkt
    gefräst. ``beside``: Nur den, wo sicher nicht dieses Teil steht.

    SAFETY: Somebody has just zeroed Z there, and nobody knows how far that part reaches. It may be
    the new one at the very place where this program always mills.
    """
    touched = () if beside is None or beside.is_outlined else beside.areas
    milled = [(patch.area, site.spot(patch)) for site, patch in own]
    milled += [(spot.area, spot) for spot in shown]
    return [
        spot for cut, spot in milled if all(cut.apart_from(area) > BEYOND_MM for area in touched)
    ]


def _deeper_over(
    place: WorkPlace,
    leg: Leg,
    ground: _Ground,
    air_mm: float | None,
    *,
    home: Sequence[Area] = (),
    is_own: bool = False,
) -> float:
    """Nenne, wie viel tiefer ein Stück Weg an einem Teil vorbeiführt, als dort Luft war.

    Über eigenem Grund zählt vom anderen nur, was zwischen seinem Nullpunkt und dem liegt, was daran
    gefräst ist.

    ``home``: Hier steht sicher schon sein eigenes und nicht mehr das andere.

    ``is_own``: Dort fräst das Programm selbst, am selben Nullpunkt. Über dem, was es davon selbst
    fräst, gilt :func:`_deeper_than_later`.
    """
    reach = _reach_up_to(ground, place, leg.radius_mm)
    part = leg.within(reach)
    if part is None:
        return 0.0
    areas = [reach]
    outline = None if is_own else Area.around_all(place.areas)
    is_at_home = any(area.has(leg.begin) and area.has(leg.end) for area in home)
    if is_at_home or _stays_at_home(part, ground, outline):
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


def _reach_up_to(ground: _Ground, place: WorkPlace, radius_mm: float) -> Area:
    """Nenne, wo die Mitte eines Werkzeugs dem anderen Teil zu nahe kommt, siehe
    :meth:`WorkPlace.reach`. Durch das eigene reicht keines hindurch (B-357)."""
    reach, known = place.reach(radius_mm), Area.around_all(place.areas)
    (x_min, x_max), (y_min, y_max) = reach.x, reach.y
    for own in (spot.swept for spot in ground):
        if own.y[0] <= known.y[1] and own.y[1] >= known.y[0]:
            if own.x[0] >= known.x[1]:
                x_max = min(x_max, own.x[0] + radius_mm - _SAME_MM)
            elif own.x[1] <= known.x[0]:
                x_min = max(x_min, own.x[1] - radius_mm + _SAME_MM)
        if own.x[0] <= known.x[1] and own.x[1] >= known.x[0]:
            if own.y[0] >= known.y[1]:
                y_max = min(y_max, own.y[0] + radius_mm - _SAME_MM)
            elif own.y[1] <= known.y[0]:
                y_min = max(y_min, own.y[1] - radius_mm + _SAME_MM)
    return Area((x_min, x_max), (y_min, y_max))


def _deeper_in_a_cut(
    rest: WorkPlace, leg: Leg, here: Iterable[_Patch], air_mm: float | None
) -> float:
    """Nenne, wie viel tiefer es durch das führt, was vom anderen noch dasteht, wenn es dabei an
    einer Stelle bleibt, an der es selbst fräst.

    Dort steht sein Teil. Vom anderen zählt nur, was davon gefräst ist, denn wo jemand das vorige an
    einer Kante berührt hat, geht jetzt oft die Kontur des nächsten entlang.

    SAFETY: But where a face mill runs over its edges, every known spot counts (B-342, B-351).
    """
    strips = [strip for patch in here for strip in patch.area.minus(patch.place)]
    pieces = [
        piece
        for area, milled in zip(rest.solid(leg.radius_mm), rest.areas, strict=True)
        for way in ([leg] if milled.size_mm > _SAME_MM else [leg.within(one) for one in strips])
        if way is not None and (piece := way.within(area)) is not None
    ]
    return max(
        (math.inf if air_mm is None else air_mm - piece.lowest_mm for piece in pieces), default=0.0
    )


def _deeper_than_later(
    nth: int, leg: Leg, own: Sequence[tuple[_Site, _Patch]], first: _Patch
) -> tuple[float, _Site | None]:
    """Nenne, wie viel tiefer es über sein eigenes Teil fährt als später zwischen den Schnitten, und
    an welchem Nullpunkt das liegt.

    Über einer Stelle und rund um sie zählt, wie hoch es dort fuhr. Zwischen ihr und dem Nullpunkt
    genügt es, so hoch zu sein wie über einer davon. Zeigt es an der ersten nicht, wie hoch die ist,
    dann vielleicht der Nullpunkt.

    SAFETY: The way to the first one does not excuse itself, only what it did before.
    """
    found: list[tuple[float, _Site | None]] = [(0.0, None)]
    falls = leg.end[2] < leg.begin[2] - _SAME_MM
    comes_down = falls and nth == first.came_with and first.came_named_mm < math.inf
    alike = []
    for site, patch in own:
        if patch is first and comes_down and patch.tool == leg.tool:
            found.append((_deeper_on_its_way_down(leg, site, patch), site))
            continue
        passed_mm = patch.passed_mm
        if patch is first:
            came_mm = patch.came_named_mm if nth < patch.came_with else math.inf
            passed_mm = min(patch.shown_mm, came_mm)
        if passed_mm == math.inf and patch is first:
            top_mm = _top_of(site.zero, [patch])
            passed_mm = _NONE_YET if top_mm is None else top_mm
        elif passed_mm == math.inf:
            passed_mm = patch.came_mm
        if patch.tool == leg.tool:
            alike.append((site, patch.area, passed_mm))
    for site, area, passed_mm in alike:
        part = leg.within(area.wider(BEYOND_MM + leg.radius_mm))
        if part is not None:
            found.append((passed_mm - part.lowest_mm, site))
    for at in (leg.begin, leg.end):
        here = [
            (passed_mm - at[2], site)
            for site, area, passed_mm in alike
            if site.ground_around(area).wider(AROUND_MM).has(at)
        ]
        if here:
            found.append(min(here, key=lambda one: one[0]))
    return max(found, key=lambda one: one[0])


def _deeper_on_its_way_down(leg: Leg, site: _Site, first: _Patch) -> float:
    """Nenne, wie viel tiefer als seine Oberseite es schräg über das hinabfährt, was es gleich
    fräst.

    Daneben darf es so tief sein, wie es will, denn dort beginnt der Schnitt. SAFETY: From above the
    part or from its other side the very same line leads through it.
    """
    top_mm = _top_of(site.zero, [first])
    part = leg.without_its_end(AROUND_MM).within(first.area)
    return 0.0 if top_mm is None or part is None else top_mm - part.lowest_mm


def _has_zeroed(place: WorkPlace, site: _Site, patch: _Patch) -> bool:
    """Melde, ob jemand an dem Teil, an dem es hier fräst, dafür genullt hat."""
    is_for_it = place.program is None and place.is_at(site.system, site.zero)
    return is_for_it and patch.as_place(site.system, site.zero).is_touched_by(place)


def _stays_at_home(leg: Leg, ground: _Ground, other: Area | None) -> bool:
    """Melde, ob ein Stück Weg über eigenem Grund bleibt.

    SAFETY: Over its own ground only what has really been milled there counts, for two parts may
    stand side by side, and right beside it the other one begins. And between two parts of its own a
    high one may stand. So what lies between the two ends must not swallow the other part.
    """
    ends = [[spot[:2] for spot in ground if spot.area.has(at)] for at in (leg.begin, leg.end)]
    for zero, area in ends[0]:
        for other_zero, other_area in ends[1]:
            if zero != other_zero or area.apart_from(other_area) > BEYOND_MM:
                continue
            if other is None or not Area.around_all((area, other_area)).swallows(other):
                return True
    return False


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
        self._solid: list[Area] = []
        """Was von :attr:`stands` ein Fräser mit diesem Werkzeug trifft."""
        self.reach = self.outline = _NOWHERE
        """Hier kommt eine Fahrt ihm vielleicht zu nahe, und hier ein Schnitt."""
        self.crossed_at_the_top: tuple[int, Leg] | None = None
        """Mit dieser Fahrt kommt ihm zum ersten Mal eine Spitze zu nahe, obwohl Z ganz oben
        steht."""

    def is_passed_with(self, radius_mm: float, unmeasured: int | None) -> None:
        """Ab jetzt fährt es mit diesem Werkzeug."""
        self._radius_mm = radius_mm
        self._look_at(self._beside)
        air_mm = self.place.free_above_mm if self.place.tool == unmeasured else None
        self.alert_mm = math.inf if air_mm is None else air_mm - LOWER_MM

    def is_crossed_at_the_top(self, nth: int, leg: Leg) -> None:
        """Merke dir, ob dieses Stück Weg ganz oben trotzdem tiefer liegt als das Teil."""
        place, height_mm = self.place, self.place.height_mm
        if self.crossed_at_the_top is not None or height_mm is None or place.tool is not None:
            return
        if leg.lowest_mm >= height_mm - LOWER_MM:
            return
        if leg.within(place.reach(leg.radius_mm)) is not None:
            self.crossed_at_the_top = nth, leg

    def meeting_at_the_top(self, leg: Leg, place: WorkPlace, *, is_own: bool) -> Meeting:
        """Nenne, was der Startdialog dazu fragt. ``place``: Davon steht noch das da."""
        height_mm = self.place.height_mm
        assert height_mm is not None
        deeper_mm = height_mm - leg.lowest_mm
        return Meeting(leg, place, deeper_mm, is_own=is_own, is_early=False, is_at_the_top=True)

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

    def is_at(self, site: _Site) -> bool:
        """Melde, ob das Teil an diesem Nullpunkt gefräst oder genullt ist."""
        return self.place.is_at(site.system, site.zero)

    def is_left_at(self, site: _Site) -> bool:
        """Melde, ob es selbst daran gefräst hat, an diesem Nullpunkt."""
        return False

    def is_done(self, milled: Area | None) -> None:
        """Damit ist es fertig. ``milled``: Hier hat es gefräst."""
        if self._beside is self.stands:
            return
        if milled is not None and self.stands is not None:
            self.stands = self.stands.without(milled)
        self._look_at(self.stands)

    def _look_at(self, place: WorkPlace | None) -> None:
        self._beside = place
        self._solid = [] if self.stands is None else self.stands.solid(self._radius_mm)
        self.reach = self.outline = _NOWHERE
        if self._solid:
            outline = Area.around_all(self._solid)
            self.outline = outline.x, outline.y
        if place is not None:
            reach = place.reach(self._radius_mm)
            self.reach = reach.x, reach.y

    def meets(self, leg: Leg, *, is_cut: bool) -> bool:
        """Melde, ob ein Stück Weg dort zu tief ist.

        Wo es fräst, ist sein eigener Grund. Dann zählt nur, was dort wirklich gefräst ist, aber
        davon alles: Ob es sein eigenes Teil ist oder nur der Überlauf, zeigt sich erst am Ende.
        """
        areas = self._solid if is_cut else [Area(*self.reach)]
        return not all(self.place.is_missed_by(leg, area) for area in areas)


class _LeftPart(_Other):
    """Ein Teil, an dem es selbst gefräst hat, bevor ein anderer Nullpunkt zählte."""

    def __init__(self, site: _Site, level_mm: float) -> None:
        place = site.as_place(level_mm)
        if place.solid_until_mm is not None:
            # So hoch fuhr es eben noch darüber. Zuerst kam es vielleicht von weiter oben.
            free_mm = max(min(one.free_mm, one.crossed_mm) for one in site.cuts(level_mm))
            place = replace(place, free_above_mm=None if free_mm == math.inf else free_mm)
        super().__init__(replace(place, program=_THIS_ONE))
        self.site = site

    def is_at(self, site: _Site) -> bool:
        """Melde, ob es dasselbe Teil ist. Lagen, die sich nur in Z unterscheiden, sind eines."""
        return is_same_corner(self.place.zero, site.zero)

    def is_left_at(self, site: _Site) -> bool:
        """Melde, ob es an diesem Nullpunkt gefräst ist."""
        return self.site is site


@dataclass
class _Way:
    """Der Weg zum ersten Schnitt, seit ein Nullpunkt zählt."""

    since: int
    legs: _Legs = field(default_factory=_Legs)
    settled_since: float = math.inf
    """Seit dieser Fahrt ging es nur noch zu ihm hinab."""


@dataclass
class _Descent:
    """Seit dieser Fahrt geht es an derselben Stelle nur noch hinab."""

    since: int
    from_mm: float
    """So hoch stand es davor."""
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
    does not show how high this one is, for the first may go 5 mm deep at once. And whoever begins
    to plunge far above it cuts a thick plate through at once, perhaps down to the table (B-343).
    """
    z_mm = zero[2]
    if any(
        patch.first_cut_mm > z_mm + _SAME_MM or patch.begun_mm > z_mm + _MOST_AT_ONCE_MM
        for patch in cuts
    ):
        return None
    return max(z_mm, *(patch.solid_until_mm for patch in cuts))


def _heights_of(zero: Zero, cuts: Sequence[_Patch]) -> dict[str, Any]:
    """Nenne, wie hoch das Teil nach den Schnitten höchstens ist und wo seine Oberseite. Taucht es
    vor dem ersten weit hinab, dann auch, wo es damit begann."""
    begun = [one.begun_mm for one in cuts if one.begun_mm > one.first_cut_mm + _MOST_AT_ONCE_MM]
    return {
        "solid_until_mm": max(patch.solid_until_mm for patch in cuts),
        "begun_mm": max(begun, default=None),
        "top_mm": _top_of(zero, cuts),
    }


def _is_reached(zero: Zero, cuts: Iterable[_Patch]) -> bool:
    """Melde, ob eine Spitze, die hier fräst, je bis zum Nullpunkt hinaufkommt.

    Before anybody has zeroed Z, its zero point lies where the nose of the spindle is at the very
    top. No part reaches up there, and nobody has to be asked about it (B-396).
    """
    return zero[2] <= max(patch.most_mm for patch in cuts) + _SAME_MM


def _patch_of(one: _Patch | _Descent) -> _Patch | None:
    """Nenne die Stelle, an der es schneidet oder zu der es hinabgeht."""
    return one.patch if isinstance(one, _Descent) else one


class _Patch:
    """Hier fräst es an einem Stück: vom Eintauchen, bis es darüber hinweg zur Seite fährt."""

    __slots__ = (
        "_back_after_mm",
        "_began_at",
        "_cut_before_mm",
        "_enclosed_mm2",
        "_flat_mm",
        "_heading",
        "_highest_mm",
        "_is_cut",
        "_is_one",
        "_pass_began",
        "_way_mm",
        "_x",
        "_y",
        "air_mm",
        "at",
        "begins_at",
        "begun_mm",
        "came_mm",
        "came_named_mm",
        "came_with",
        "crossed_mm",
        "is_named",
        "leads_deeper",
        "line",
        "lowest_mm",
        "most_mm",
        "overrun_mm",
        "passed_mm",
        "plunged_from_mm",
        "radius_mm",
        "settled_since",
        "shown_mm",
        "since",
        "tool",
    )

    def __init__(self, since: int, is_named: bool, tool: int | None, passed_mm: float) -> None:
        self.since = self.settled_since = since
        self.line = 0
        self.begins_at: Point = (0.0, 0.0, 0.0)
        """Hier beginnt es hinabzugehen."""
        self.at = 0
        """So viele Stellen der Bahn liegen davor."""
        self.is_named = is_named
        """An einer Stelle, die es selbst nennt. Wo der Bediener das Werkzeug hingestellt hat, zählt
        nicht."""
        self.leads_deeper = False
        """Von hier ging es gleich noch tiefer. Dann fuhr es vielleicht nur dorthin, und war es ein
        Schnitt, deckt der nächste meist dieselbe Fläche ab."""
        self.tool = tool
        self.passed_mm = passed_mm
        """So tief kam es dort, ohne zu schneiden."""
        self.shown_mm = math.inf
        """So tief war es dort, abgesehen von der Fahrt dorthin."""
        self.crossed_mm = math.inf
        """So tief fuhr es dorthin oder von dort zur Seite, ohne zu schneiden."""
        self.came_mm = self.came_named_mm = math.inf
        """So tief kam es dorthin, auch wenn es diese Höhe nicht selbst genannt hat. Und so tief,
        falls doch."""
        self.came_with = since
        """Mit dieser Fahrt kam es dorthin."""
        self.most_mm = 0.0
        """So hoch kommt die Spitze dieses Werkzeugs, wenn Z ganz oben steht."""
        self.radius_mm = 0.0
        self.overrun_mm = (0.0, 0.0)
        """So weit reichen seine Bahnen in X und in Y vielleicht über das Teil hinaus."""
        self.lowest_mm = math.inf
        self.plunged_from_mm = _NONE_YET
        self.begun_mm = _NONE_YET
        """So hoch begann es hier zuletzt, zum ersten Schnitt hinabzugehen."""
        self.air_mm = _NONE_YET
        """So hoch fuhr es kurz davor. Weiß das niemand, dann so hoch wie danach."""
        self._highest_mm = _NONE_YET
        """So hoch schnitt es seitwärts."""
        self._flat_mm = _NONE_YET
        """So hoch, ohne sich dabei zu senken."""
        self._cut_before_mm = _NONE_YET
        """Und so hoch an derselben Stelle davor."""
        self._is_cut: bool | None = None
        """``None``: Wie hoch es davor fuhr, weiß niemand."""
        self._x = self._y = (math.inf, -math.inf)
        self._pass_began = self._heading = (0.0, 0.0)
        """Hier begann die Bahn, auf der es gerade fährt, und in diese Richtung."""
        self._began_at: Point | None = None
        """Von hier an schnitt es eben weiter. Eine Rampe hinab zählt nicht dazu."""
        self._way_mm = 0.0
        """So weit fuhr es seitdem."""
        self._back_after_mm = 0.0
        """Nach so viel davon war es zuletzt wieder am Anfang."""
        self._enclosed_mm2 = 0.0
        """Diese Fläche liegt darin, je nach Drehsinn mit Minus."""
        self._is_one: bool | None = None
        """Ob es ein einziges Teil zeigt, falls es schon mehrere Bahnen umfasst."""

    @property
    def area(self) -> Area:
        """Nenne das Rechteck darum."""
        return Area(self._x, self._y, is_one=self._goes_around)

    @property
    def _goes_around(self) -> bool:
        """Melde, ob es einmal um das ganze Rechteck herumfuhr. Dabei kommt es wieder dorthin, wo es
        begann. Und wer eine Fläche plant oder ausräumt, überstreicht sie ganz.

        SAFETY: In the free corner of an L-shaped plate another part may stand.
        """
        if self._is_one is not None:
            return self._is_one
        wide_mm = 2 * self.radius_mm
        x_mm, y_mm = self._x[1] - self._x[0], self._y[1] - self._y[0]
        if wide_mm <= 0.0 or self._back_after_mm <= x_mm + y_mm:
            return False
        if abs(self._enclosed_mm2) < _FULL * x_mm * y_mm:
            return False
        return self._way_mm * wide_mm < (x_mm + wide_mm) * (y_mm + wide_mm) / 2

    @property
    def place(self) -> Area:
        """Nenne, wo davon wohl sein Teil steht, wie :attr:`WorkPlace.places`."""
        return self.area.without_overrun(less_around(self.overrun_mm))

    def is_mere_overrun_of(self, cuts: Iterable[_Patch]) -> bool:
        """Melde, ob es neben diesen nichts mehr über das Teil sagt, siehe
        :func:`core.work_place.is_mere_overrun`."""
        inside = self.area.without_overrun(self.overrun_mm)
        return is_mere_overrun(inside, (o.area for o in cuts if o.radius_mm < self.radius_mm))

    def holds(self, leg: Leg) -> bool:
        """Melde, ob ein Stück Weg ganz darin liegt."""
        area = self.area
        return area.has(leg.begin) and area.has(leg.end)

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
    def is_ramp(self) -> bool:
        """Melde, ob es dort bis jetzt nur schräg hinabfuhr."""
        return self.has_gone_sideways and self._flat_mm == _NONE_YET

    @property
    def cut_mm(self) -> float:
        """Nenne, wie hoch es dort höchstens schnitt."""
        return self._highest_mm if self.has_gone_sideways else self.lowest_mm

    @property
    def first_cut_mm(self) -> float:
        """Nenne, wie hoch hier und an allem, was dazugehört, sicher schon Material war.

        A ramp and a helix begin in the air above the part. So they count only with their end.
        """
        flat_mm = self._flat_mm if self._flat_mm > _NONE_YET else self.lowest_mm
        return max(flat_mm, self._cut_before_mm)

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
            if points[-1][2] >= begin[2] - _SAME_MM:
                self._flat_mm = max(self._flat_mm, *(point[2] for point in points))
            x_min, x_max = min(x_min, begin[0]), max(x_max, begin[0])
            y_min, y_max = min(y_min, begin[1]), max(y_max, begin[1])
        elif not self.has_gone_sideways:
            self.begun_mm = begin[2]  # Manches CAM kommt erst schnell herunter und taucht dann ein.
        for x, y, z in points:
            x_min, x_max = min(x_min, x), max(x_max, x)
            y_min, y_max = min(y_min, y), max(y_max, y)
            self.lowest_mm = min(self.lowest_mm, z)
            if is_sideways:
                self._highest_mm = max(self._highest_mm, z)
        self._x, self._y = (x_min, x_max), (y_min, y_max)
        if is_sideways:
            self._measure(begin, points)
        if is_sideways and self.radius_mm > AROUND_MM:
            self._follow_pass(begin, points)

    def _measure(self, begin: Point, points: Sequence[Point]) -> None:
        """Miss, wie weit es fährt und wann es dabei wieder an seinen Anfang kommt."""
        here = begin
        for there in points:
            if abs(there[2] - here[2]) <= _SAME_MM:
                x, y, _ = self._began_at = self._began_at or here
                self._way_mm += math.dist(here[:2], there[:2])
                ahead = (here[0] - x) * (there[1] - y) - (there[0] - x) * (here[1] - y)
                self._enclosed_mm2 += ahead / 2
                if math.dist(self._began_at[:2], there[:2]) <= max(2 * self.radius_mm, OVERLAP_MM):
                    self._back_after_mm = self._way_mm
            here = there

    def _follow_pass(self, begin: Point, points: Sequence[Point]) -> None:
        """Merke dir, in welcher Richtung eine Bahn länger ist als der Fräser breit.

        An ihren Enden läuft er dann vielleicht über das Teil hinaus. Der Schritt zur nächsten Bahn
        ist kürzer, und die äußersten liegen quer dazu noch auf dem Teil.
        """
        x, y, _ = begin
        for x_end, y_end, _ in points:
            way_mm = math.hypot(x_end - x, y_end - y)
            along_mm = (x_end - x) * self._heading[0] + (y_end - y) * self._heading[1]
            if way_mm > _SAME_MM and along_mm < _STRAIGHT_ON * way_mm:
                self._pass_began = x, y
                self._heading = (x_end - x) / way_mm, (y_end - y) / way_mm
            x_mm, y_mm = abs(x_end - self._pass_began[0]), abs(y_end - self._pass_began[1])
            if math.hypot(x_mm, y_mm) >= 2 * self.radius_mm:
                aslant_mm = _ASLANT * (x_mm + y_mm)
                over = tuple(self.radius_mm if one > aslant_mm else 0.0 for one in (x_mm, y_mm))
                self.overrun_mm = wider_of((self.overrun_mm, over))
            x, y = x_end, y_end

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
            **_heights_of(zero, [self]),
            tool=self.tool,
            radius_mm=self.radius_mm,
            overrun_mm=self.overrun_mm,
            is_zero_reached=_is_reached(zero, [self]),
        )
        return _with_height(place, [self]) if self.free_mm < math.inf else place

    def join(self, other: _Patch) -> None:
        """Umfasse auch das andere."""
        both = self.area.joined_with(other.area)
        self._is_one = both.is_one
        self._x, self._y = both.x, both.y
        self.air_mm = max(self.air_mm, other.air_mm)
        self.radius_mm = min(self.radius_mm, other.radius_mm)
        self.most_mm = max(self.most_mm, other.most_mm)
        self.overrun_mm = wider_of((self.overrun_mm, other.overrun_mm))
        self.lowest_mm = min(self.lowest_mm, other.lowest_mm)
        self.passed_mm = min(self.passed_mm, other.passed_mm)
        self.shown_mm = min(self.shown_mm, other.shown_mm)
        self.crossed_mm = min(self.crossed_mm, other.crossed_mm)
        self.came_mm = min(self.came_mm, other.came_mm)
        self.begun_mm = max(self.begun_mm, other.begun_mm)
        self.plunged_from_mm = max(self.solid_until_mm, other.solid_until_mm)
        self._cut_before_mm = max(self.first_cut_mm, other.first_cut_mm)
        self._highest_mm = _NONE_YET
        self.leads_deeper = self.leads_deeper and other.leads_deeper
        if other.since < self.since:
            self.begins_at = other.begins_at
        self.since = min(self.since, other.since)
        self.settled_since = min(self.settled_since, other.settled_since)


class _Site:
    """Ein Nullpunkt, an dem es fräst."""

    def __init__(self, system: int, zero: Zero) -> None:
        self.system = system
        self.zero = zero
        self.patches: list[_Patch] = []
        self.is_milled_anew = False
        """Hier hat es gefräst, seit zuletzt ein anderer Nullpunkt galt."""

    def keep(self, patch: _Patch, level_mm: float) -> _Patch:
        """Merke dir, wo es eben gefräst hat. Was ineinander liegt, wird eines."""
        is_cut, area = patch.is_cut(level_mm), patch.area
        alike = [
            one
            for one in self.patches
            if (one.is_named, one.tool, one.is_cut(level_mm), one.is_decided)
            == (patch.is_named, patch.tool, is_cut, patch.is_decided)
        ]
        grown_mm, apart_mm, at = min(
            (
                (one.area.grown_by(area), abs(one.lowest_mm - patch.lowest_mm), n)
                for n, one in enumerate(alike)
            ),
            default=(0.0, 0.0, -1),
        )
        # SAFETY: As long as nobody knows how high it travels, a way there may look like a cut. Then
        # the two must not become one, only because the way leads over the part. And never do two
        # become one across a wide gap, for another part may stand there (B-339).
        is_one = grown_mm <= _SAME_MM and (is_cut or apart_mm <= _SAME_MM)
        is_full = len(alike) >= MOST_AREAS
        if at >= 0 and (is_one or (is_full and grown_mm <= BEYOND_MM)):
            alike[at].join(patch)
            return alike[at]
        if is_full:
            one, two = closest([other.area for other in alike])
            alike[one].join(alike[two])
            self.patches.remove(alike[two])
        self.patches.append(patch)
        return patch

    def corner_for(self, patch: _Patch) -> tuple[Area, ...]:
        """Nenne den Nullpunkt, falls das Teil hier bis dorthin reicht."""
        return patch.as_place(self.system, self.zero).corner

    def ground(self, patch: _Patch) -> Area:
        """Nenne, was dort sein eigener Grund ist: der Schnitt, und am Nullpunkt auch das Stück bis
        dorthin.

        SAFETY: From one zero point it may mill at two parts, or only at the one beside. What lies
        between them is not its own.
        """
        return self.ground_around(patch.area) if self._is_here(patch) else patch.area

    def spot(self, patch: _Patch) -> _Spot:
        """Nenne dazu auch, wie weit der Fräser auf dem eigenen Teil reicht."""
        swept = patch.place.wider(min(patch.radius_mm, AROUND_MM))
        if self._is_here(patch):
            swept = self.ground_around(swept)
        return _Spot(self.zero, self.ground(patch), swept)

    def _is_here(self, patch: _Patch) -> bool:
        """Melde, ob es so nah am Nullpunkt fräst, dass dort wohl dasselbe Teil steht."""
        return patch.area.apart_from(Area.around(self.zero)) <= BEYOND_MM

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
        told = [one for one in cuts if not one.is_mere_overrun_of(cuts)]
        place = WorkPlace(
            self.system,
            self.zero,
            gathered(patch.area for patch in told),
            radius_mm=min(patch.radius_mm for patch in told),
            overrun_mm=wider_of(patch.overrun_mm for patch in told),
            is_zero_reached=_is_reached(self.zero, cuts),
        )
        tools = {patch.tool for patch in cuts}
        if len(tools) > 1:
            return place
        known = [patch for patch in cuts if patch.free_mm < math.inf]
        is_known = bool(known) and all(
            patch.free_mm < math.inf or any(patch.area.is_same_spot(one.area) for one in known)
            for patch in cuts
        )
        place = replace(place, **_heights_of(self.zero, cuts), tool=tools.pop())
        return _with_height(place, known) if is_known else place
