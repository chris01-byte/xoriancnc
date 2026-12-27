"""Das Gedächtnis der Nullpunkte gegen ein Modell dessen, was der Bediener wissen kann (ADR-0026).

Einzelne Abläufe stehen in ``test_zero_points.py``. Zehn Gegenprüfungen fanden aber jedes Mal
weitere, an die niemand gedacht hatte. Deshalb würfelt dieser Test: Jemand nullt mit Knöpfen, tippt
Zeilen, wählt Systeme, startet neu und fährt Programme, die etwas verstellt stehen lassen. Manches
davon lehnt LinuxCNC ab, manches scheitert, stoppt jemand, oder die Antwort bleibt aus.

SAFETY: The ninth review found that this model and the service had the same rule, and the rule had
the gap. The tenth found three more. So two things are checked here. The dialog asks exactly when
:class:`Rule` says so. And the rule leaves nobody out: The one who works here is many people at once
(:class:`Idea`). They type the same lines and think something else of them. Whenever a program goes
past the place where zero lies for one of them, the rule has to ask. What the dialog says has to be
enough to tell where zero lies in every system the program goes to. And whoever follows its advice
gets there.

Ohne LinuxCNC. Wie es rechnet, steht in :func:`_carry_out` und ist am echten gemessen.
"""

from __future__ import annotations

import random
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import chain, pairwise, product
from typing import Final, Literal, NamedTuple

import pytest

from core.machine.offsets import Offsets, Vector
from core.preview.job import StartState
from core.preview.program_text import ProgramText
from core.typed_line import act_of
from core.zero_points import (
    SHIFTS,
    SUSPENDED_SHIFTS,
    SYSTEM,
    Act,
    Confirmed,
    Known,
    SystemUse,
    ZeroPointMemory,
    ZeroPoints,
    numbers_of,
    origin_number,
    rotation_number,
    shift_number,
)
from core.zero_questions import Leftover, explain, leftovers
from tests.fakes import let_him_know
from tests.recorder_rig import begin_line, choose_system, inches, make_recorder

SEQUENCES = 500
SYSTEMS = (1, 2, 3)
AXES = range(3)
ORIGINS: dict[int, Vector] = {
    1: (100.0, 100.0, -25.0),
    2: (200.0, 100.0, -25.0),
    3: (150.0, 60.0, -20.0),
}
NO_SHIFT: Vector = (0.0, 0.0, 0.0)

LEFT_BY_PROGRAMS = (
    *("G52 X60", "G52 Z-6", "G52 Y30 Z-3", "G52 X0 Y0 Z0", "G92 X5", "G92 Z2", "G92.1"),
    *("G10 L2 P1 X145", "G10 L2 P1 Z-31", "G10 L2 P2 X245", "G10 L2 P2 Z-31", "G55", "G56"),
    *("G10 L20 P1 X10", "G10 L20 P2 Y0", "G10 L2 P1 R30", "G10 L2 P2 R15", "G92.2", "G92.3"),
    # Stellt zurück, was ein früheres verstellt hat.
    *("G10 L2 P1 X100 Y100 Z-25 R0", "G10 L2 P2 X200 Y100 Z-25 R0"),
)
CHANGES = ("G52 X0 Y0 Z0", "G52 X0 Y0 Z0", "G92.1", "G52 X0", "G52 Z0", "G92.2", "G92.3")
"""So nimmt ein Programm eine Verschiebung zurück oder holt sie wieder."""

Spot = tuple[int, int]
"""Ein Nullpunktsystem und darin eine Achse, in einem gedrehten die gedrehte."""
Fate = Literal["done", "refused", "failed", "open"]
"""Was aus einem Kommando wurde. ``open``: Jemand hat es gestoppt, oder die Antwort blieb aus."""


def _turned(place: Sequence[float], degrees: float) -> Vector:
    x, y, z = place
    return Offsets(rotation_deg=degrees, g92=(x, y, z)).zero_point


def _minus(one: Sequence[float], other: Sequence[float]) -> list[float]:
    return [mine - theirs for mine, theirs in zip(one, other, strict=True)]


def _is_close(one: float, other: float) -> bool:
    return abs(one - other) <= 1e-3


def _values(points: ZeroPoints, numbers: Iterable[int]) -> list[float]:
    return [points[number] for number in numbers]


def _name(system: int) -> str:
    return f"G{53 + system}"


def _carry_out(line: str, before: ZeroPoints, tool: Vector) -> ZeroPoints:
    """Rechne wie LinuxCNC, auch in gedrehten Systemen."""
    values, words = dict(before.values), line.split()
    if words[0] in {"G54", "G55", "G56"}:
        values[SYSTEM] = float(int(words.pop(0)[1:]) - 53)
    now = ZeroPoints(values)
    if not words or words[0] in {"G0", "G1"}:
        return now
    nothing = dict.fromkeys((*SHIFTS, *SUSPENDED_SHIFTS), 0.0)
    shift, held = _values(now, SHIFTS), _values(now, SUSPENDED_SHIFTS)
    if words[0] == "G92.1":
        return ZeroPoints({**values, **nothing})
    if words[0] == "G92.2":
        put_by = shift if any(shift) else held
        put_by_there = dict(zip(SUSPENDED_SHIFTS, put_by, strict=True))
        return ZeroPoints({**values, **nothing, **put_by_there})
    if words[0] == "G92.3":
        again = held if any(held) else shift
        return ZeroPoints({**values, **nothing, **dict(zip(SHIFTS, again, strict=True))})
    named = {"XYZ".index(word[0]): _value(word[1:], now) for word in words if word[0] in "XYZ"}

    def stands_at(system: int) -> Vector:
        return replace(now.offsets(system), g92=NO_SHIFT).work_position(tool)

    if words[0] in {"G52", "G92"}:
        place = stands_at(now.system)
        for axis, value in named.items():
            shift[axis] = value if words[0] == "G52" else place[axis] - value
        return ZeroPoints({**values, **nothing, **dict(zip(SHIFTS, shift, strict=True))})
    system = int(words[2][1:]) or now.system
    if words[1] == "L2":
        values |= {origin_number(system, axis): value for axis, value in named.items()}
        values |= {rotation_number(system): float(word[1:]) for word in words if word[0] == "R"}
        return ZeroPoints(values)
    place, step = stands_at(system), [0.0, 0.0, 0.0]
    for axis, value in named.items():
        step[axis] = place[axis] - shift[axis] - value
    moved = _turned(step, now[rotation_number(system)])
    values |= {origin_number(system, a): now[origin_number(system, a)] + moved[a] for a in AXES}
    return ZeroPoints(values)


def _holds_any(points: ZeroPoints) -> bool:
    """Melde, ob eine Verschiebung gilt oder ausgesetzt ist."""
    return any(_values(points, (*SHIFTS, *SUSPENDED_SHIFTS)))


def _taken_back(line: str, *, held_any: bool) -> set[int]:
    """Nenne die Achsen, in denen diese Zeile höchstens eine Verschiebung zurücknimmt."""
    code, *words = line.split()
    if code == "G92.3" and not held_any:
        return {*AXES}  # Es gibt nichts zurückzuholen.
    if code == "G52":
        return {"XYZ".index(word[0]) for word in words if float(word[1:]) == 0.0}
    return {*AXES} if code in {"G92.1", "G92.2"} else set()


def _value(text: str, now: ZeroPoints) -> float:
    if not text.startswith("["):
        return float(text)
    number, amount = text.strip("[]#").split("+")
    return now[int(number)] + float(amount)


# ---- Das Programm --------------------------------------------------------------------------------


class Part(NamedTuple):
    """Ein Abschnitt eines Programms."""

    system: int
    """Dieses wählt es dafür, 0: keines, es bleibt bei dem, das gilt."""
    change: str
    """Mit diesem Satz ändert es zuerst die Verschiebung. Leer: gar nicht."""
    cuts: bool
    """Hier fräst es: Zuerst fährt es in seine Höhe, dann im Vorschub tiefer. Sonst fährt es nur im
    Eilgang, etwa nach oben."""


@dataclass(frozen=True)
class Program:
    """Ein Programm, so weit es hier zählt: Wo arbeitet es, und was macht es mit der
    Verschiebung?"""

    parts: tuple[Part, ...]
    axes: tuple[int, ...]

    def stages(self, now: ZeroPoints) -> list[ZeroPoints]:
        """Nenne für jeden Abschnitt, was in ihm gilt."""
        stages = []
        for part in self.parts:
            now = now.with_system(part.system or now.system)
            now = _carry_out(part.change, now, NO_SHIFT) if part.change else now
            stages.append(now)
        return stages

    def way(self, now: ZeroPoints) -> list[float]:
        """So fährt es: Zwei Stände, die hier gleich sind, führen an dieselben Stellen."""
        way: list[float] = []
        for stage in self.stages(now):
            turned = stage[rotation_number(stage.system)]
            zero = _turned(stage.zero_of(stage.system), -turned)
            way += [zero[axis] for axis in self.axes]
            way.append(turned if {0, 1} & {*self.axes} else 0.0)
        return way

    def goes_the_same_way(self, one: ZeroPoints, other: ZeroPoints) -> bool:
        return all(map(_is_close, self.way(one), self.way(other)))

    def uses(self, now: ZeroPoints) -> tuple[SystemUse, ...]:
        """Nenne die Systeme, in denen es arbeitet. Dass die Vorschau dasselbe sagt, prüft
        ``test_the_preview_sees_the_same_systems``."""
        own, has_chosen, before = set[int](), False, now
        parts, choices = dict[int, list[set[int]]](), dict[int, bool]()
        cuts: dict[int, set[int]] = {}
        for (system, change, is_cut), stage in zip(self.parts, self.stages(now), strict=True):
            if change == "G92.3":
                # Was es zurückholt, ist die vom Start, wenn es dieselbe ist.
                moved = {axis for axis in AXES if stage[SHIFTS[axis]] != before[SHIFTS[axis]]}
                own |= moved
                own -= {axis for axis in moved if stage[SHIFTS[axis]] == now[SHIFTS[axis]]}
            elif change.startswith("G52"):
                own |= {"XYZ".index(word[0]) for word in change.split()[1:]}
            elif change:
                own |= {*AXES}
            has_chosen, before = has_chosen or system != 0, stage
            parts.setdefault(stage.system, []).append({*own})
            choices.setdefault(stage.system, has_chosen)
            if is_cut:
                cuts.setdefault(stage.system, set()).update({*self.axes} - own)
        uses = []
        for system, each in parts.items():
            begins, ends, alternates = [], [], []
            for axis in AXES:
                # In einer Achse, die es gar nicht fährt, zählt, was am Ende gilt.
                states = [axis in (some if axis in self.axes else own) for some in each]
                changes = sum(one is not other for one, other in pairwise(states))
                begins += [axis] if states[0] else []
                ends += [axis] if states[-1] else []
                alternates += [axis] if changes > 1 else []
            without = (tuple(begins), tuple(ends), tuple(alternates))
            leaves, cuts_with = tuple(sorted(own)), tuple(sorted(cuts.get(system, ())))
            where = (self.axes, leaves, system in cuts, cuts_with)
            uses.append(SystemUse(system, 1, choices[system], *without, *where))
        return tuple(uses)

    def shifts_in(self, system: int, axis: int, now: ZeroPoints) -> list[float]:
        """Nenne der Reihe nach, was von der Verschiebung beim Start übrig ist, wenn es in diesem
        System fährt."""
        here = [stage for stage in self.stages(now) if stage.system == system]
        shifts, at_start = [stage[SHIFTS[axis]] for stage in here], now[SHIFTS[axis]]
        return [shift if _is_close(shift, at_start) else 0.0 for shift in shifts]

    def works_at(self, now: ZeroPoints) -> Iterable[ZeroPoints]:
        """Nenne für jedes System, was gilt, wenn es zum ersten Mal mit der Verschiebung vom Start
        darin fräst, und tut es das nie, zum ersten Mal überhaupt."""
        stages = self.stages(now)
        for system in dict.fromkeys(stage.system for stage in stages):
            here = [stage for stage in stages if stage.system == system]
            cuts = [
                stage
                for part, stage in zip(self.parts, stages, strict=True)
                if part.cuts and stage.system == system
            ]
            here, shifts = cuts or here, {SHIFTS[axis] for axis in self.axes}
            yield next((one for one in here if not one.changed_from(now) & shifts), here[0])

    @property
    def lines(self) -> list[str]:
        """So steht es in der Datei."""
        lines = []
        for number, (system, change, cuts) in enumerate(self.parts, start=1):
            lines += [_name(system)] if system else []
            lines += [change] if change else []
            above, below = (
                " ".join(f"{'XYZ'[axis]}{z if axis == 2 else x}" for axis in self.axes)
                for x, z in ((number, 1 - 40 * number), (number + 0.5, -40 * number))
            )
            lines += [f"G0 {above}", f"G1 F1000 {below}"] if cuts else [f"G0 {below}"]
        return lines


def random_programs(seed: int, number: int) -> list[tuple[Program, ZeroPoints]]:
    """Würfle Programme aus, und was beim Start jeweils gilt."""
    dice, amounts = random.Random(seed), (60.0, 30.0, 4.0)
    origins = {origin_number(s, a): ORIGINS[s][a] for s in SYSTEMS for a in AXES}
    found = []
    for _ in range(number):
        numbers = dice.choice([SHIFTS, SHIFTS, SHIFTS, SUSPENDED_SHIFTS])
        shift = dict(zip(numbers, amounts, strict=True))
        start = ZeroPoints({**origins, **shift, SYSTEM: float(dice.choice(SYSTEMS))})
        found.append((_some_program(dice, max_parts=4), start))
    return found


def _some_program(dice: random.Random, max_parts: int) -> Program:
    def some_change(chance: float) -> str:
        return dice.choice(CHANGES) if dice.random() < chance else ""

    parts = [Part(dice.choice([0, *SYSTEMS]), some_change(0.3), dice.random() < 0.8)]
    for _ in range(dice.randrange(max_parts)):
        parts.append(Part(dice.choice(SYSTEMS), some_change(0.3), dice.random() < 0.7))
    return Program(tuple(parts), dice.choice([(0, 1, 2), (0, 1, 2), (0, 1), (2,), (0, 2)]))


# ---- Der Bediener --------------------------------------------------------------------------------


SPOTS: Final = tuple(product(SYSTEMS, AXES))
Meaning = Literal["the system in force", "the one he works in", "every system"]


Quirk = Literal["", "two shifts", "adds up", "ends with the power", "hears half of it"]
"""Was manche noch glauben. An anderen Steuerungen sind G52 und G92 zwei verschiedene
Verschiebungen, und G52 endet mit dem Ausschalten. Mancher meint, „G52 X60“ zähle vom vorigen Teil
aus. Und einer weiß nicht, was am zweiten Gerät eingegeben wird."""


class Idea:
    """So denkt jemand über Verschiebungen. Ansehen kann man es ihm nicht."""

    def __init__(
        self,
        means: Meaning,
        *,
        only_undoes_g92: bool = False,
        adds: bool = False,
        quirk: Quirk = "",
    ) -> None:
        self.means = means
        """Dafür gibt er eine Verschiebung ein."""
        self.only_undoes_g92 = only_undoes_g92
        """Mit G92 misst er, und danach nimmt er es zurück. Dass „G92.1“ auch sein G52 mitnimmt,
        weiß er nicht."""
        self.adds = adds
        """Nennt er die Zahl eines Nullpunkts (G10 L2), rechnet er die Verschiebung dazu."""
        self.quirk = quirk
        self.shifts: dict[Spot, float] = dict.fromkeys(SPOTS, 0.0)
        """Mit dieser Verschiebung rechnet er."""
        self.by_g52: dict[Spot, float] = dict.fromkeys(SPOTS, 0.0)
        """So viel davon kommt für ihn von G52. Das zählt nur bei ``two shifts``."""
        self.suspended: dict[Spot, float] = dict.fromkeys(SPOTS, 0.0)
        self.doubts: set[Spot] = set()
        """Hier weiß er es selbst nicht."""
        self.is_here: set[Spot] = set()
        """Hier hat er mit G92 gesagt, wo die Null liegt."""
        self.before_g92: tuple[dict[Spot, float], set[Spot], set[Spot]] | None = None

    def counts_on(self, spot: Spot, shift: float) -> None:
        """Er hat gesehen, dass die Null mit dieser Verschiebung dort liegt."""
        self.shifts[spot] = self.by_g52[spot] = shift
        self.suspended[spot] = 0.0
        self.is_here.discard(spot)
        self.doubts.discard(spot)
        if self.before_g92:
            shifts, doubts, is_here = self.before_g92
            shifts[spot] = shift
            doubts.discard(spot)
            is_here.discard(spot)

    def learns_the_origin(self, spot: Spot, shift: float) -> None:
        """Der Dialog hat ihm gesagt, dass die Null nicht mehr dort liegt, wo er sie mit G92
        hingelegt hat, und so ist es ihm recht. Es bleibt die Verschiebung, die gilt."""
        states = [(self.shifts, self.is_here)]
        if self.before_g92:
            states.append((self.before_g92[0], self.before_g92[2]))
        for shifts, is_here in states:
            if spot in is_here:
                shifts[spot] = shift
                is_here.discard(spot)

    def _meant(self, axis: int, here: int, mine: int) -> list[Spot]:
        systems = {"the system in force": (here,), "the one he works in": (mine,)}
        return [(system, axis) for system in systems.get(self.means, SYSTEMS)]

    def types(self, line: str, shifts: Mapping[int, float], here: int, mine: int) -> None:
        """Die Zeile ist ausgeführt, und in diesen Achsen gilt jetzt das."""
        if line.startswith("G92 "):
            self.before_g92 = dict(self.shifts), {*self.doubts}, {*self.is_here}
        for axis, shift in shifts.items():
            is_undone = not line.startswith("G92 ") and _is_close(shift, 0.0)
            if self.quirk != "two shifts" or not is_undone:
                self.is_here -= {*SPOTS[axis::3]}
            if self.only_undoes_g92 and self.before_g92 and is_undone:
                # Er denkt, jetzt sei alles wie vor dem Messen.
                before, doubts, is_here = self.before_g92
                for spot in SPOTS[axis::3]:
                    self.shifts[spot] = before[spot]
                    (self.doubts.add if spot in doubts else self.doubts.discard)(spot)
                self.is_here |= is_here & {*SPOTS[axis::3]}
                continue
            for spot in self._meant(axis, here, mine):
                self._takes_it_for(spot, line.split()[0], shift)
                self.doubts.discard(spot)

    def _takes_it_for(self, spot: Spot, code: str, shift: float) -> None:
        """So viel gilt für ihn danach in diesem Nullpunktsystem. ``shift`` gilt wirklich."""
        if self.quirk == "adds up" and code == "G52":
            self.shifts[spot] += shift
        elif self.quirk != "two shifts":
            self.shifts[spot] = shift
        elif code == "G52":
            self.shifts[spot] += shift - self.by_g52[spot]
            self.by_g52[spot] = shift
        elif code == "G92":
            self.shifts[spot] = shift
        else:  # G92.1, G92.2 und G92.3 sind für ihn nur für G92 da.
            suspended = self.shifts[spot] - self.by_g52[spot]
            if code != "G92.3":
                self.is_here.discard(spot)
                self.shifts[spot] = self.by_g52[spot]
                self.suspended[spot] = suspended if code == "G92.2" else 0.0
            else:
                self.shifts[spot] += self.suspended[spot]
                self.suspended[spot] = 0.0

    def is_cut_off(
        self, line: str, axes: Iterable[int], here: int, mine: int, takes_back: Collection[int]
    ) -> None:
        """Die Zeile lief nicht bis zum Ende, oder niemand weiß es. In ``takes_back`` nahm sie
        höchstens etwas zurück."""
        if line.startswith("G92 "):
            self.before_g92 = dict(self.shifts), {*self.doubts}, {*self.is_here}
        self.doubts |= {
            spot
            for axis in axes
            for spot in self._meant(axis, here, mine)
            # Nimmt er zurück, wo er keine kennt, gilt für ihn danach so oder so keine.
            if axis not in takes_back or _is_some(self.shifts[spot])
        }

    def sleeps_over_it(self) -> None:
        """Der Rechner war aus."""
        if self.quirk == "ends with the power":
            self.shifts = dict.fromkeys(SPOTS, 0.0)
            self.is_here.clear()
            self.before_g92 = None


RULE_SPOTS: Final = tuple(product((*SYSTEMS, 4), AXES))
"""In G57 fährt hier nie ein Programm. Aber auch dort gilt, was er eingibt."""


class Rule:
    """Wann der Dialog nach einer Verschiebung fragt (ADR-0026).

    Seit er den Nullpunkt zuletzt gesehen hat, hat jemand eine Verschiebung gesetzt, oder er kannte
    ihn verschoben, und jemand hat sie zurückgenommen.
    """

    def __init__(self) -> None:
        self.seen: dict[Spot, float] = dict.fromkeys(RULE_SPOTS, 0.0)
        self.is_open: set[Spot] = set()
        self.is_unclear: set[Spot] = set()
        """Hier weiß niemand, was gelten soll: Die letzte Zeile dazu lief nicht bis zum Ende."""
        self.typed: dict[Spot, set[float]] = {spot: set() for spot in RULE_SPOTS}
        """Alles, was seither eingegeben oder gelesen worden ist."""
        self.vague: set[Spot] = set()
        """Hier ist offen, ob der Service die Zahl kennt, die er genannt hat."""
        self.in_force: Vector = NO_SHIFT
        self.had: dict[int, list[Vector]] = {system: [] for system, _ in RULE_SPOTS}
        """Diese drei galten zuletzt nach einer Zeile oder standen im Dialog, die letzte zuerst. Wo
        er die Null seither gesehen hat, steht darin, was er gesehen hat."""

    def types(
        self,
        line: str,
        shifts: Mapping[int, float | None],
        *,
        held_any: bool,
    ) -> None:
        """``shifts`` gilt danach, ``None``: Niemand weiß es. ``held_any``: Davor galt eine, oder
        eine war ausgesetzt."""
        takes_back = _taken_back(line, held_any=held_any)
        for axis, shift in shifts.items():
            for spot in RULE_SPOTS[axis::3]:
                if axis not in takes_back or _is_some(self.seen[spot]):
                    self.is_open.add(spot)
                (self.is_unclear.add if shift is None else self.is_unclear.discard)(spot)
                self.typed[spot] |= set() if shift is None else {shift}
        for system in self.had if None not in shifts.values() else ():
            self._had(system, self.in_force)

    def _had(self, system: int, shift: Vector) -> None:
        others = [each for each in self.had[system] if each != shift]
        self.had[system] = [shift, *others][:3]

    def sees(self, spot: Spot, shift: float) -> None:
        self.seen[spot], self.typed[spot] = shift, set()
        for some in (self.is_open, self.is_unclear, self.vague):
            some.discard(spot)
        system, axis = spot
        self.had[system] = [
            *dict.fromkeys(_with_axis(each, axis, shift) for each in self.had[system])
        ]

    def names_the_number(self, spot: Spot) -> None:
        if _is_some(self.seen[spot]):
            self.is_open.add(spot)
            self.typed[spot].add(self.seen[spot])
        self.vague.discard(spot)
        self.seen[spot] = 0.0

    def reads(self, system: int, shift: Vector) -> None:
        """Davon steht etwas im Dialog, und vielleicht rechnet er danach damit."""
        for axis in AXES:
            spot = (system, axis)
            if not _is_close(self.seen[spot], shift[axis]):
                self.is_open.add(spot)
                self.typed[spot].add(shift[axis])
        self._had(system, shift)

    def restarts(self) -> None:
        """Von einer, die ein Programm stehen ließ, weiß er nichts. Die endet für ihn auch nicht."""
        self.is_open |= {
            spot
            for spot in RULE_SPOTS
            if _is_some(self.in_force[spot[1]]) or _is_some(self.seen[spot])
        }

    def may_know(self, system: int) -> list[Vector]:
        """Nenne die Verschiebungen, die der Dialog für dieses System nennen kann."""
        x, y, z = (self.seen[system, axis] for axis in AXES)
        return [(x, y, z), *self.had[system]]


class Mind:
    """Was der Bediener weiß, und an welchen Stellen die Null deshalb für ihn liegen kann."""

    def __init__(self) -> None:
        self.origins = {system: list(place) for system, place in ORIGINS.items()}
        self.turned = dict.fromkeys(SYSTEMS, 0.0)
        self.system = 1
        self.in_force, self.suspended = [0.0] * 3, [0.0] * 3
        """Diese Verschiebungen gelten, soweit er weiß."""
        self.lost_track: set[int] = set()
        """In diesen Achsen weiß er es nicht: Seine letzte Zeile dazu lief nicht bis zum Ende."""
        meanings: tuple[Meaning, ...] = (
            "the system in force",
            "the one he works in",
            "every system",
        )
        quirks: tuple[Quirk, ...] = (
            *("two shifts", "adds up"),
            *("ends with the power", "hears half of it"),
        )
        self.ideas = [
            Idea(means, only_undoes_g92=undoes, adds=adds)
            for means, undoes, adds in product(meanings, (False, True), (False, True))
        ]
        self.ideas += [Idea(means, quirk=quirk) for means, quirk in product(meanings, quirks)]
        self.rule = Rule()
        self.g92_in = 0
        """In diesem System hat er zuletzt mit G92 genullt, und das gilt noch."""
        self.doubts: set[Spot] = set()
        """Wo diese Nullpunkte liegen, kann er nicht wissen."""
        self.has_read: set[Spot] = set()
        """Von diesen hat ihm ein Dialog gesagt, dass sie woanders liegen, und er war einverstanden.
        Gefräst hat er dort seither nicht. Vielleicht denkt er an die eine Stelle, vielleicht an die
        andere."""
        self.unsure: set[Spot] = set()
        """Hier ist auch eine Frage recht, wenn alles stimmt."""
        self.zeroed: set[Spot] = set()
        self.last_places: dict[Spot, tuple[float, float]] = {}
        """Dort lag die Null, als zuletzt ein Programm hier fräste, längs ihrer Achse, und so war
        das System gedreht. Es fehlt, wenn er seither etwas getan hat, das daran etwas ändert."""

    def place_in_mind(self, spot: Spot, idea: Idea) -> float:
        """Dort liegt sie für ihn, längs ihrer Achse."""
        system, axis = spot
        return _turned(self.origins[system], -self.turned[system])[axis] + idea.shifts[spot]

    def zeroes_here(self, spot: Spot, tool: Vector, shift: float) -> None:
        """Hier, wo das Werkzeug steht, ist in dieser Achse null. ``shift`` gilt dabei."""
        system, axis = spot
        place = _turned(tool, -self.turned[system])[axis]
        step = [0.0, 0.0, 0.0]
        step[axis] = place - shift - _turned(self.origins[system], -self.turned[system])[axis]
        moved = _turned(step, self.turned[system])
        self.origins[system] = [a + b for a, b in zip(self.origins[system], moved, strict=True)]
        self._sees(spot, shift)
        self._is_sure(spot)
        if _is_close(shift, 0.0):
            self.in_force[axis] = 0.0
            self.rule.in_force = _with_axis(self.rule.in_force, axis, 0.0)

    def _sees(self, spot: Spot, shift: float) -> None:
        self.rule.sees(spot, shift)
        for idea in self.ideas:
            idea.counts_on(spot, shift)

    def _is_sure(self, spot: Spot) -> None:
        for some in (self.doubts, self.has_read, self.unsure):
            some.discard(spot)

    def names_the_number(self, spot: Spot, value: float) -> None:
        """Das ist die Zahl dieses Nullpunkts (G10 L2)."""
        system, axis = spot
        self.origins[system][axis] = value
        self.rule.names_the_number(spot)
        for idea in self.ideas:
            # Mit G92 sagte er, dass hier null ist. Das gilt nicht mehr, nur noch die Verschiebung.
            shift = self.in_force[axis] if spot in idea.is_here else idea.shifts[spot]
            idea.shifts[spot] = idea.by_g52[spot] = shift * idea.adds
            if idea.before_g92:
                idea.before_g92[0][spot] *= idea.adds
        self.moves_himself([spot])
        self._is_sure(spot)

    def moves_himself(self, spots: Iterable[Spot]) -> None:
        """Mit G92 sagte er, dass hier null ist. Jetzt verstellt er den Nullpunkt selbst."""
        for idea in self.ideas:
            idea.is_here -= {*spots}
            if idea.before_g92:
                idea.before_g92[2].difference_update(spots)

    def shifts_by(
        self,
        line: str,
        axes: Iterable[int],
        before: ZeroPoints,
        now: ZeroPoints,
        tool: Vector,
        *,
        is_heard: bool,
    ) -> None:
        """Jemand hat eine Verschiebung eingegeben oder zurückgenommen, gleich auf welche Weise.
        ``is_heard``: Es geschah nicht an einem zweiten Gerät."""
        shifts, here = {axis: now[SHIFTS[axis]] for axis in axes}, now.system
        for axis, shift in shifts.items():
            self.in_force[axis] = shift
        self.suspended = _values(now, SUSPENDED_SHIFTS)
        self.lost_track -= shifts.keys()
        x, y, z = self.in_force
        self.rule.in_force = x, y, z
        self.rule.types(line, shifts, held_any=_holds_any(before))
        self.g92_in = here if line.startswith("G92 ") else 0
        for idea in self.ideas:
            if idea.quirk == "hears half of it" and not is_heard:
                continue
            idea.types(line, shifts, here, self.system)
            is_for_his = idea.means == "the one he works in"
            if line.startswith("G92 ") and (not is_for_his or idea.quirk == "two shifts"):
                # Er sagt damit, dass die Null hier liegt, wenigstens in dem System, das gilt.
                system = self.system if is_for_his else here
                place = _turned(tool, -self.turned[system])
                origin = _turned(self.origins[system], -self.turned[system])
                idea.shifts |= {(system, axis): place[axis] - origin[axis] for axis in shifts}
                idea.is_here |= {(system, axis) for axis in shifts}

    def is_cut_off(self, line: str, axes: Collection[int], before: ZeroPoints) -> None:
        """Seine Zeile zu einer Verschiebung lief nicht zu Ende."""
        self.rule.types(line, dict.fromkeys(axes), held_any=_holds_any(before))
        self.g92_in = 0
        self.lost_track |= {*axes}
        for idea in self.ideas:
            takes_back = _taken_back(line, held_any=_holds_any(before))
            idea.is_cut_off(line, axes, before.system, self.system, takes_back)

    def turns(self, system: int, degrees: float) -> None:
        """Er dreht ein System. Eine verschobene Null wandert dabei."""
        both = {(system, 0), (system, 1)}
        wanders = any(
            spot in self.doubts | self.has_read
            or any(
                spot in idea.doubts or not _is_close(idea.shifts[spot], 0.0) for idea in self.ideas
            )
            for spot in both
        )
        if degrees != self.turned[system]:
            self.moves_himself(both)
            self.doubts |= both if wanders else set()
            is_open = both & (self.rule.is_open | self.rule.is_unclear)
            self.unsure |= (
                both if is_open or any(_is_some(self.rule.seen[spot]) for spot in both) else set()
            )
        self.turned[system] = degrees

    def forgets(self, spots: Iterable[Spot]) -> None:
        """Daran hat er seit dem letzten Lauf etwas geändert."""
        for spot in spots:
            self.last_places.pop(spot, None)

    def knows_all(self, now: ZeroPoints) -> bool:
        """Melde, ob alles so gilt, wie er es kennt. Dann kann er damit rechnen."""
        mine = [*self.in_force, *self.suspended]
        numbers = [*SHIFTS, *SUSPENDED_SHIFTS]
        for system in SYSTEMS:
            mine += [*self.origins[system], self.turned[system]]
            numbers += numbers_of(system)
        is_as_known = all(map(_is_close, mine, _values(now, numbers)))
        return is_as_known and not (self.doubts or self.has_read or self.lost_track)

    def expects(self, program: Program, now: ZeroPoints) -> tuple[bool, bool, bool]:
        """Melde, ob sich hier jemand irren kann, ob die Regel fragt, und ob eine Frage auch sonst
        recht wäre."""
        may_be_wrong = asks = is_fine = False
        for part, stage in zip(program.parts, program.stages(now), strict=True):
            mine = part.system or self.system
            zero = _turned(stage.zero_of(stage.system), -self.turned[mine])
            origin = _turned(self.origins[mine], -self.turned[mine])
            turned = not _is_close(stage[rotation_number(stage.system)], self.turned[mine])
            for axis in program.axes:
                spot = (mine, axis)
                is_doubtful = spot in self.doubts | self.has_read or (turned and axis != 2)
                may_be_wrong |= is_doubtful or any(
                    spot in idea.doubts or not _is_close(self.place_in_mind(spot, idea), zero[axis])
                    for idea in self.ideas
                )
                there = origin[axis] + self.rule.seen[spot]
                asks |= is_doubtful or not _is_close(there, zero[axis])
                asks |= spot in self.rule.is_open | self.rule.is_unclear
                together = {(mine, 0), (mine, 1)} if self.turned[mine] and axis != 2 else {spot}
                is_fine |= bool(self.unsure & together)
        return may_be_wrong, asks, is_fine

    def drives(
        self, program: Program, now: ZeroPoints, *, is_asked: bool, stops: bool = False
    ) -> None:
        """Ein Programm fährt. Hat er seit dem letzten nichts geändert, liegt die Null dort, wo sie
        lag, oder jemand hat ihn gefragt. ``stops``: Wie weit es kam, weiß niemand."""
        # Denkt er an ein anderes System, und dort läge sie zufällig ebenso, fragt niemand.
        is_asked = is_asked or (program.parts[0].system == 0 and self.system != now.system)
        cuts_in = {use.system for use in program.uses(now) if use.cuts}
        for stage in program.works_at(now):
            turned = stage[rotation_number(stage.system)]
            zero = _turned(stage.zero_of(stage.system), -turned)
            for axis in program.axes:
                spot, place = (stage.system, axis), (zero[axis], turned if axis != 2 else 0.0)
                last = self.last_places.get(spot, place)
                assert is_asked or all(map(_is_close, last, place)), f"{spot}: {last}, {place}"
                if stage.system in cuts_in and not stops:
                    self.last_places[spot] = place

    def confirms(
        self,
        questions: Mapping[tuple[int, ...], str],
        program: Program,
        now: ZeroPoints,
        *,
        stops: bool,
    ) -> None:
        """Er startet so. Was ihm der Dialog gezeigt hat, kennt er, wenn es bis zum Ende läuft."""
        numbers = questions.keys()
        used = {stage.system for stage in program.stages(now)}
        for system in used:
            if SHIFTS in numbers:
                self._reads(questions[SHIFTS], system, now, program)
            if numbers_of(system) in numbers:
                self._reads_where_the_origin_is(questions[numbers_of(system)], system, now)
        if stops:
            self.only_reads(numbers, program.uses(now), now)
            return
        for system in used:
            if numbers_of(system) in numbers:
                self._is_told_where(system, now)
        if SHIFTS in numbers:
            self._forgets_g92(now)
            x, y, z = self.in_force = _values(now, SHIFTS)
            self.rule.in_force = x, y, z
            self.lost_track.clear()
            for use in program.uses(now):
                for axis in program.axes if use.cuts else ():
                    # Gesehen hat er sie, wenn es irgendwann mit ihr fräst, auch wenn es sie dann
                    # zurücknimmt. Gilt keine, gibt es nichts zurückzunehmen.
                    if axis in use.cuts_with or not _is_some(self.in_force[axis]):
                        self._sees((use.system, axis), self.in_force[axis])
                self._reads_about(use, now)
        if SUSPENDED_SHIFTS in numbers:
            x, y, z = self.suspended = _values(now, SUSPENDED_SHIFTS)
            for system in used:
                self.rule.reads(system, (x, y, z))
            for idea, spot in product(self.ideas, product(used, AXES)):
                if idea.adds and _is_some(self.suspended[spot[1]]):
                    idea.shifts[spot] = self.suspended[spot[1]]
        if (SYSTEM,) in numbers:
            self.system = now.system
        for system in used:
            if numbers_of(system) not in numbers:
                continue
            is_cut = any(use.cuts for use in program.uses(now) if use.system == system)
            only_passes = "fräst dieses Programm nicht" in questions[numbers_of(system)]
            assert only_passes is not is_cut, questions[numbers_of(system)]
            if is_cut:
                self._knows_the_origin(system, program.axes, now)
        self.zeroed.clear()

    def only_reads(
        self, numbers: Collection[tuple[int, ...]], uses: Iterable[SystemUse], now: ZeroPoints
    ) -> None:
        """Er hat ja gesagt, und ob er etwas davon gesehen hat, weiß niemand. Vielleicht denkt er
        danach an das, was im Dialog stand, vielleicht an das von davor."""
        for use in uses:
            system = use.system
            if SHIFTS in numbers:
                self._reads_about(use, now)
            if SUSPENDED_SHIFTS in numbers:
                x, y, z = _values(now, SUSPENDED_SHIFTS)
                self.rule.reads(system, (x, y, z))
            for shifts in {SHIFTS, SUSPENDED_SHIFTS} & {*numbers}:
                for idea, axis in product(self.ideas, AXES):
                    if not _is_close(idea.shifts[system, axis], now[shifts[axis]]):
                        idea.doubts.add((system, axis))
            if numbers_of(system) in numbers:
                self._is_told_where(system, now)
        self.zeroed.clear()

    def _reads_about(self, use: SystemUse, now: ZeroPoints) -> None:
        """Im Dialog steht, was beim Start gilt, und auch, was dieses Programm zurücknimmt."""
        in_force = _values(now, SHIFTS)
        x, y, z = (0.0 if axis in use.leaves_without else in_force[axis] for axis in AXES)
        self.rule.reads(use.system, (x, y, z))
        x, y, z = in_force
        self.rule.reads(use.system, (x, y, z))

    def _is_told_where(self, system: int, now: ZeroPoints) -> None:
        """Der Dialog sagt ihm, dass dieser Nullpunkt woanders liegt."""
        turned = now[rotation_number(system)]
        mine = _turned(self.origins[system], -self.turned[system])
        there = _turned(_values(now, numbers_of(system)[:3]), -turned)
        for axis in AXES:
            is_turned = axis != 2 and not _is_close(turned, self.turned[system])
            if is_turned or not _is_close(mine[axis], there[axis]):
                self.has_read.add((system, axis))

    def _forgets_g92(self, now: ZeroPoints) -> None:
        """Gilt nicht mehr die Verschiebung, mit der er genullt hat, ist das vorbei."""
        if not all(map(_is_close, _values(now, SHIFTS), self.in_force)):
            self.g92_in = 0

    def _knows_the_origin(self, system: int, axes: Iterable[int], now: ZeroPoints) -> None:
        """Er hat gesehen, wo er liegt, aber nur, wo das Programm auch fährt."""
        turned = now[rotation_number(system)]
        is_turned = {0, 1} & {*axes} and (turned or self.turned[system])
        numbers = {*axes} | ({0, 1} if is_turned else set())
        x, y, _, rotation = numbers_of(system)
        mine = [*self.origins[system][:2], self.turned[system]]
        if is_turned and not all(map(_is_close, mine, _values(now, (x, y, rotation)))):
            self.doubts |= {(system, axis) for axis in (0, 1)}  # Bis auf die, die es fährt.
        before = _turned(self.origins[system], -self.turned[system])
        for axis in numbers:
            self.origins[system][axis] = now[origin_number(system, axis)]
        learns = {*axes}
        if {0, 1} & numbers and not _is_close(turned, self.turned[system]):
            self.turned[system] = turned
            learns |= {0, 1}  # Die Achsen zeigen anderswohin, als er dachte.
        for axis in axes:
            self._is_sure((system, axis))
        way = _minus(_turned(self.origins[system], -self.turned[system]), before)
        for idea, axis in product(self.ideas, AXES):
            if axis in learns:
                idea.learns_the_origin((system, axis), self.in_force[axis])
            elif (system, axis) in idea.is_here:
                idea.shifts[system, axis] -= way[axis]

    # ---- Was der Dialog sagt -----------------------------------------------------------------

    def _reads(self, text: str, system: int, now: ZeroPoints, program: Program) -> None:
        """Lies heraus, mit welchen Verschiebungen das Programm in diesem System fährt."""
        name, turned, in_force = _name(system), now[rotation_number(system)], _values(now, SHIFTS)
        holds = re.search(rf"(?:Alles ist um|Jetzt gilt) {_AMOUNTS}", text)
        told = _amounts_in(holds)
        for axis in AXES if holds else ():
            assert _is_near(told.get(axis, 0.0), in_force[axis]), text
        taken_back, for_a_while, gone = self._reads_what_it_takes_back(text, name)
        shifted = {axis for axis in AXES if not _is_close(in_force[axis], 0.0)}
        if text.startswith(("Alles", "Ob")):
            assert gone & shifted == {*program.uses(now)[0].leaves_without} & shifted, text
        about = re.match(r"Ob für (.*?) eine Verschiebung gelten soll", text)
        unclear = {axis for axis in AXES if (system, axis) in self.rule.is_unclear}
        unclear |= {0, 1} if turned and unclear & {0, 1} else set()
        if not about or name not in about[1]:
            unclear = set()  # Seine letzte Zeile lief zu Ende. Dann genügt, was jetzt gilt.
        found = re.search(
            rf"(?:Für {name} galt .*?Der Nullpunkt|Der Nullpunkt {name}) liegt dadurch "
            r"(?:(zuerst|zuletzt|zeitweise) )?woanders: (.*?)\. (?=[A-Z])",
            text,
        )
        for axis in program.axes:
            seen, drives = self.rule.seen[system, axis], program.shifts_in(system, axis, now)
            if not _is_close(in_force[axis], 0.0):
                phases = [not _is_close(shift, 0.0) for shift in drives]
                changes = sum(one is not other for one, other in pairwise(phases))
                is_for_a_while = changes > 1 or (not phases[0] and phases[-1])
                named = for_a_while if is_for_a_while else taken_back | for_a_while
                assert all(phases) or axis in named, text
            if (system, axis) in self.rule.vague:
                continue
            if axis in unclear:
                assert holds or all(_is_close(shift, 0.0) for shift in in_force), text
                continue
            gaps = [round(shift - seen, 3) for shift in drives]
            if found:
                self._reads_where_zero_is(found, axis, turned, gaps, text)
            elif text.startswith(("Alles", "Ob")) and " liegt dadurch " not in text:
                # Der erste Satz sagt es für alle, und der zweite, wenn es sie gleich zurücknimmt.
                # Kennt er sie schon verschoben, hat sich nichts geändert.
                there = 0.0 if axis in taken_back else in_force[axis]
                expected = {there} if _is_close(seen, 0.0) else {0.0}
                # Hier fährt es immer ohne sie, und erst später gilt sie wieder.
                expected |= {0.0} if axis in for_a_while else set()
                assert all(any(_is_near(gap, one) for one in expected) for gap in gaps), text
            else:
                assert not any(gaps), text
        self._reads_what_he_has_typed(text, system, program)
        self._reads_what_else_he_must_know(text, system, now, program)

    def _reads_what_else_he_must_know(
        self, text: str, system: int, now: ZeroPoints, program: Program
    ) -> None:
        """Was manche falsch verstehen, muss dort stehen, und nur, wenn es stimmt."""
        in_force, uses = _values(now, SHIFTS), program.uses(now)
        shifted = {axis for axis in AXES if _is_some(in_force[axis])}
        takes_back = {axis for use in uses for axis in use.ever_without | {*use.leaves_without}}
        assert ("nicht zurück" in text) is bool(shifted and not takes_back & shifted), text
        # G52 und G92 zählen nie zusammen. Das weiß nicht jeder, dem eine davon fehlt.
        assert ("ersetzen einander" in text) is ("Eingegeben oder" in text), text

        (use,) = (one for one in uses if one.system == system)
        is_open = any((system, axis) in self.rule.is_open for axis in program.axes)
        is_unclear = any((system, axis) in self.rule.is_unclear for axis in AXES)
        seen = [self.rule.seen[system, axis] for axis in AXES]
        is_vague = any((system, axis) in self.rule.vague for axis in AXES)
        is_as_seen = all(map(_is_close, seen, in_force)) and not is_unclear and not is_vague
        held = re.search(rf"Für ([G5\d und]+) galt die um {_AMOUNTS} schon, als", text)
        if held:
            told = _amounts_in(re.search(_AMOUNTS, held[2]))
            assert all(_is_near(told.get(axis, 0.0), in_force[axis]) for axis in AXES), text
        has_held = is_open and is_as_seen and shifted and not use.ever_without & shifted
        assert (held is not None and _name(system) in held[1]) is bool(has_held), text
        typed = re.search(r"Seit in ([G5\d und]+) zuletzt genullt", text)
        if typed and _name(system) in typed[1]:
            assert is_open and (is_as_seen or is_vague) and not shifted, text
        elif is_open and is_as_seen and not shifted:
            assert "Eingegeben oder bestätigt war" in text, text

        self._reads_where_g92_has_shown_zero(text, use, now, is_open=is_open)
        passes = re.search(r"In ([G5\d und]+) fräst dieses Programm nicht", text)
        is_named = passes is not None and _name(system) in passes[1]
        assert not (is_named and use.cuts), text
        assert is_named or use.cuts or not is_open, text

    def _reads_where_g92_has_shown_zero(
        self, text: str, use: SystemUse, now: ZeroPoints, *, is_open: bool
    ) -> None:
        """Er denkt vielleicht, dass die Null überall dort liegt, wo er mit G92 genullt hat."""
        found = re.search(r"Mit G92 genullt ist (G5\d)\.", text)
        told = re.search(rf"In {_name(use.system)} liegt die Null woanders: (.*?)\. ", text)
        is_his = all(map(_is_close, _values(now, SHIFTS), self.in_force))
        if not self.g92_in or not is_his:
            assert not found and not told, text
            return
        assert not found or found[1] == _name(self.g92_in), text
        way = _minus(now.zero_of(use.system), now.zero_of(self.g92_in))
        if told:
            ways = _distances_in(told[1])
            assert all(_is_near(ways.get(axis, 0.0), way[axis]) for axis in AXES), text
        matters = {*use.axes} - use.never_cuts_with
        if use.cuts and is_open and any(abs(way[axis]) > 2e-3 for axis in matters):
            assert found and told, text

    @staticmethod
    def _reads_what_it_takes_back(text: str, name: str) -> tuple[set[int], set[int], set[int]]:
        """Nenne die Achsen, in denen das Programm sie laut Text in diesem System zurücknimmt, ganz
        und nur zeitweise, und die, in denen sie danach nicht mehr gilt."""
        does = re.search(r"Dieses Programm nimmt (.*?)\. (?=[A-Z])", text)
        parts = re.findall(
            rf"(?:das|sie|{_AMOUNTS} davon) (?:in ((?:G5\d(?: und )?)+) )?"
            "(zeitweise |am Ende )?zurück",
            does[1] if does else "",
        )
        taken_back, for_a_while, gone = set[int](), set[int](), set[int]()
        for amounts, systems, how in parts:
            axes = {*_amounts_in(re.search(_AMOUNTS, amounts))} if amounts else {*AXES}
            gone |= set() if how == "zeitweise " else axes
            if how != "am Ende " and (not systems or name in systems):
                (for_a_while if how else taken_back).update(axes)
        return taken_back, for_a_while, gone

    @staticmethod
    def _reads_where_zero_is(
        found: re.Match[str], axis: int, turned: float, gaps: Sequence[float], text: str
    ) -> None:
        """Vergleiche, um wie viel sie laut Text woanders liegt, mit dem, was wirklich gilt."""
        places = re.split(r", (?:dann|teils) ", re.sub(r"^(?:zuerst|teils) ", "", found[2]))
        ways = [_distances_in(place) for place in places]
        told = [_turned([way.get(a, 0.0) for a in AXES], -turned)[axis] for way in ways]
        if found[1]:
            told = [0.0, *told] if found[1] == "zuletzt" else [*told, 0.0]
        if found[1] == "zeitweise" or "teils" in found[2]:
            assert all(any(_is_near(gap, one) for one in told) for gap in gaps), text
            assert all(any(_is_near(gap, one) for gap in gaps) for one in told), text
            return
        assert _is_near(gaps[0], told[0]) and _is_near(gaps[-1], told[-1]), text
        changes = sum(not _is_near(one, other) for one, other in pairwise(gaps))
        assert changes == int(not _is_near(told[0], told[-1])), text

    def _reads_what_he_has_typed(self, text: str, system: int, program: Program) -> None:
        """Nennt der Text eine, die er eingegeben hat, muss das stimmen."""
        found = re.search(
            r"Eingegeben oder bestätigt war (?:auch )?eine Verschiebung(.*?)\. ", text
        )
        if not found:
            return
        own = re.search(rf", für [^,]*{_name(system)}\b[^,]*? um {_AMOUNTS}", found[1])
        told = _amounts_in(own or (None if ", für" in found[1] else re.search(_AMOUNTS, found[1])))
        for axis, shift in told.items():
            spot = (system, axis)
            # Was er schon kannte, galt mit der eingegebenen weiter.
            some = {*self.rule.typed[spot], self.rule.seen[spot]}
            assert any(_is_near(one, shift) for one in some), text

    def _reads_where_the_origin_is(self, text: str, system: int, now: ZeroPoints) -> None:
        """Der Satz muss sagen, um wie viel er verstellt ist und was daran unklar ist."""
        name, unclear = _name(system), {a for a in AXES if (system, a) in self.doubts}
        has_read = {a for a in AXES if (system, a) in self.has_read}
        doubt = re.search(rf"Ob der Nullpunkt {name} in (.*?) stimmt, ist unklar", text)
        in_doubt = {"XYZ".index(axis) for axis in re.findall("[XYZ]", doubt[1])} if doubt else set()
        moved = re.search(rf"Der Nullpunkt {name} ist verstellt: (.*?)\. Das war", text)
        told = _distances_in(moved[1]) if moved else {}
        assert unclear <= in_doubt, text
        origin = _values(now, numbers_of(system)[:3])
        back = re.search(rf"Der Nullpunkt {name} liegt in (.*?) wieder, wo er zuletzt", text)
        is_back = {"XYZ".index(axis) for axis in re.findall("[XYZ]", back[1])} if back else set()
        for axis in {*AXES} - in_doubt:
            gap = origin[axis] - self.origins[system][axis]
            assert _is_near(told.get(axis, 0.0), gap), text
            assert not (axis in is_back and told.get(axis)), text
        assert is_back <= has_read, text
        assert not has_read - in_doubt or told or is_back or "gedreht um" in text, text
        is_turned = not _is_close(now[rotation_number(system)], self.turned[system])
        assert is_turned is (moved is not None and "gedreht um" in moved[1]), text


def _with_axis(shift: Vector, axis: int, value: float) -> Vector:
    x, y, z = (value if each == axis else old for each, old in enumerate(shift))
    return x, y, z


def _is_some(shift: float) -> bool:
    """LinuxCNC rechnet mit Kommazahlen. Ein Milliardstel ist keine Verschiebung."""
    return not _is_close(shift, 0.0)


def _is_near(told: float, real: float) -> bool:
    """Der Text rundet auf Tausendstel."""
    return abs(told - real) <= 2e-3


_AMOUNTS = r"((?:[XYZ] -?[\d,]+ mm(?:, )?)+)"


def _distances_in(text: str | None) -> dict[int, float]:
    """Lies „X um 60 mm, Z um -4 mm“."""
    found = re.findall(r"([XYZ]) um (-?[\d,]+) mm", text or "")
    return {"XYZ".index(axis): float(value.replace(",", ".")) for axis, value in found}


def _amounts_in(found: re.Match[str] | None) -> dict[int, float]:
    """Lies „X 60 mm, Z -4 mm“."""
    amounts = re.findall(r"([XYZ]) (-?[\d,]+) mm", found[1] or "") if found else []
    return {"XYZ".index(axis): float(value.replace(",", ".")) for axis, value in amounts}


class Day:
    """Ein Tag an der Maschine, aus Würfen."""

    def __init__(self, dice: random.Random) -> None:
        self.dice = dice
        self.now = ZeroPoints({origin_number(s, a): ORIGINS[s][a] for s in SYSTEMS for a in AXES})
        self.finished: str | None = None
        self.memory, self.mind = ZeroPointMemory(), Mind()
        let_him_know(self.memory, Known.all_of(self.now))
        self.tool: Vector = (120.0, 110.0, -30.0)
        self.log: list[str] = []

    def goes_on(self) -> None:
        doings = [self.types, self.zeroes, self.starts]
        others = [self.moves, self.chooses, self.measures, self.checks, self.starts_blindly]
        accidents = [self.leaves_something, self.switches_off, self.loses_the_note]
        weights = [4, 2, 2, 1, 1, 1, 0.5, 0.3, 1, 1, 0.1]
        self.dice.choices(doings + others + accidents, weights=weights)[0]()

    # ---- Was der Bediener tut ----------------------------------------------------------------

    def moves(self) -> None:
        """Fahre irgendwohin, auf die angezeigte Null oder auf eine, die er meint."""
        here, idea = self.now.system, self.dice.choice(self.mind.ideas)
        thought = [self.mind.place_in_mind((here, axis), idea) for axis in AXES]
        x, y, z = self.dice.choice(
            [
                (self.dice.randint(80, 220), self.dice.randint(60, 140), -self.dice.randint(0, 60)),
                self.now.zero_of(here),
                _turned(thought, self.mind.turned[here]),
            ]
        )
        self.tool = (float(x), float(y), float(z))

    def zeroes(self) -> None:
        """Drücke „auf 0 setzen“."""
        axis, system, before = self.dice.randrange(3), self.now.system, self.now
        act = Act(system, places=frozenset({origin_number(system, axis)}))
        known = self.memory.look(self.now, self.finished)
        is_foreign = shift_number(axis) in self.now.changed_from(known.points)
        assert is_foreign is not _is_close(self.now[SHIFTS[axis]], self.mind.in_force[axis])
        lines = [f"G10 L20 P{system} {'XYZ'[axis]}0"]
        if is_foreign and self.now[SHIFTS[axis]]:
            lines.insert(0, f"G52 {'XYZ'[axis]}0")  # Nur eine fremde nimmt der Knopf zurück.
        fate = self._sets(act, lines, f"nullt {'XYZ'[axis]} in {_name(system)}")
        if SHIFTS[axis] in self.now.changed_from(before):
            self.mind.forgets(SPOTS[axis::3])
        if fate == "done":
            self._thinks_it_is_here([(system, axis)], before)
        self._doubts_about(fate, [(system, axis)], before)

    def chooses(self) -> None:
        system = self.dice.choice(SYSTEMS)
        if self._types(_name(system)) in {"done", "open"}:
            self.mind.system = system

    def measures(self) -> None:
        """Stelle die Anzeige mit G92 auf 0, fahre weg, lies ab und nimm es zurück."""
        axes = self.dice.sample(AXES, self.dice.choice([1, 1, 2]))
        for axis in axes:
            self._shifts(f"G92 {'XYZ'[axis]}0")
            if self.dice.random() < 0.3:
                self._types("G0 X5")
            self.moves()
        if self.dice.random() < 0.1:
            self.checks()
        back = " ".join(f"{'XYZ'[axis]}0" for axis in axes)
        self._shifts(self.dice.choice(["G92.1", "G52 X0 Y0 Z0", f"G52 {back}"]))

    def checks(self) -> None:
        """Öffne den Startdialog und schließe ihn wieder."""
        self.memory.look(self.now, self.finished)
        self.log.append("lässt prüfen")

    def types(self) -> None:
        """Gib eine Zeile ein, die Nullpunkte setzt."""
        dice, mind, before = self.dice, self.mind, self.now
        here, place = before.system, dice.choice([0, *SYSTEMS])
        system = place or here
        axes = dice.sample(AXES, dice.choice([1, 1, 1, 2, 3]))
        spots = [(system, axis) for axis in axes]
        kind = dice.choice(["L20", "L2", "G92", "G52", "G52", "G52", "back", "turn", "computes"])
        if kind == "L20":
            fate = self._types(f"G10 L20 P{place} " + " ".join(f"{'XYZ'[a]}0" for a in axes))
            if fate == "done":
                self._thinks_it_is_here(spots, before)
            self._doubts_about(fate, spots, before)
        elif kind == "G92":
            self._shifts("G92 " + " ".join(f"{'XYZ'[axis]}0" for axis in axes))
        elif kind == "L2":
            values = {
                axis: float(dice.randint(90, 180) * (-0.2 if axis == 2 else 1)) for axis in axes
            }
            words = " ".join(f"{'XYZ'[axis]}{value:g}" for axis, value in values.items())
            fate = self._types(f"G10 L2 P{place} {words}")
            self._names_numbers(fate, system, values, before)
        elif kind == "G52":
            amounts = [(axis, dice.choice([60, 30, -5, 0])) for axis in axes]
            self._shifts("G52 " + " ".join(f"{'XYZ'[axis]}{amount}" for axis, amount in amounts))
        elif kind == "back":
            lines = ["G92.1", "G92.1", "G52 X0 Y0 Z0", "G92.2", "G92.3"]
            self._shifts(dice.choice(lines))
        elif kind == "turn":
            degrees = dice.choice([0.0, 15.0])
            fate = self._types(f"G10 L2 P{place} R{degrees:g}")
            if fate == "done":
                mind.turns(system, degrees)
            has_turned = rotation_number(system) in self.now.changed_from(before)
            if fate == "open" or (fate == "failed" and has_turned):
                mind.doubts |= {(system, 0), (system, 1)}
        else:
            axis, number = axes[0], origin_number(system, axes[0])
            can_know, is_unclear = mind.knows_all(before), bool(mind.rule.is_unclear)
            fate = self._types(f"G10 L2 P{system} {'XYZ'[axis]}[#{number}+60]")
            if fate == "done" and not can_know:
                hangs_on = self._hanging_on([(system, axis)], before)
                mind.doubts |= {*hangs_on}
                mind.moves_himself(hangs_on)
                mind.zeroed.add((system, axis))
            else:
                value = mind.origins[system][axis] + 60.0
                self._names_numbers(fate, system, {axis: value}, before)
                if fate == "done" and is_unclear:
                    # Womit die Zeile rechnet, liest der Service nicht heraus.
                    mind.unsure |= {*self._hanging_on([(system, axis)], before)}
                    mind.rule.vague.add((system, axis))
        if kind in {"L20", "L2", "computes"} and {(here, axis) for axis in AXES} <= mind.zeroed:
            mind.system = here

    def _shifts(self, line: str) -> None:
        """Gib eine Verschiebung ein oder nimm sie zurück."""
        before, here, mind = self.now, self.now.system, self.mind
        axes = ["XYZ".index(word[0]) for word in line.split()[1:]] or [*AXES]
        fate = self._types(line)
        if fate == "done":
            is_heard = self.dice.random() < 0.5
            mind.shifts_by(line, axes, before, self.now, self.tool, is_heard=is_heard)
        for axis in axes if fate == "done" and line.startswith("G92 ") else ():
            hangs_on = {
                origin_number(here, one) for _, one in self._hanging_on([(here, axis)], before)
            }
            mine = [*mind.origins[here], mind.turned[here]]
            theirs = dict(zip(numbers_of(here), mine, strict=True))
            if any(not _is_close(before[number], theirs[number]) for number in hangs_on):
                mind.unsure.add((here, axis))
            if axis != 2 and not _is_close(before[rotation_number(here)], mind.turned[here]):
                mind.unsure.add((here, axis))
        moved = [axis for axis in axes if SHIFTS[axis] in self.now.changed_from(before)]
        cut_off = {"open": axes, "failed": moved}.get(fate, [])
        if cut_off:
            mind.is_cut_off(line, cut_off, before)
        for axis in axes if fate in {"done", "open"} else moved:
            mind.forgets(SPOTS[axis::3])

    def _names_numbers(
        self, fate: Fate, system: int, values: dict[int, float], before: ZeroPoints
    ) -> None:
        if fate == "done":
            for axis, value in values.items():
                self.mind.names_the_number((system, axis), value)
                self.mind.zeroed.add((system, axis))
            is_turned = self.mind.turned[system] or before[rotation_number(system)]
            if is_turned and len({0, 1} & {*values}) == 1:
                # Gedreht hängen X und Y beide an jeder Zahl. Nennt er nur eine, ist beides unklar.
                self.mind.doubts |= {(system, 0), (system, 1)}
        spots = [(system, axis) for axis in values]
        self._doubts_about(fate, self._hanging_on(spots, before), before)

    def _hanging_on(self, spots: Iterable[Spot], before: ZeroPoints) -> list[Spot]:
        """Nenne auch die andere Achse, wenn beide an einer Zahl hängen."""
        both = {
            (s, one) for s, a in spots if a != 2 and before[rotation_number(s)] for one in (0, 1)
        }
        return [*{*spots} | both]

    def _doubts_about(self, fate: Fate, spots: Iterable[Spot], before: ZeroPoints) -> None:
        for system, axis in spots:
            hangs_on = {
                origin_number(system, one) for _, one in self._hanging_on([(system, axis)], before)
            }
            has_moved = bool(self.now.changed_from(before) & {*hangs_on, SHIFTS[axis]})
            if fate == "open" or (fate == "failed" and has_moved):
                self.mind.doubts.add((system, axis))
                self.mind.moves_himself([(system, axis)])

    def _thinks_it_is_here(self, spots: Iterable[Spot], before: ZeroPoints) -> None:
        for spot in spots:
            system, axis = spot
            if axis != 2 and not _is_close(
                before[rotation_number(system)], self.mind.turned[system]
            ):
                self.mind.doubts.add(spot)  # Gedreht war es von einem Programm.
            else:
                self.mind.zeroes_here(spot, self.tool, self.now[SHIFTS[axis]])
            self.mind.zeroed.add(spot)
        if {(self.now.system, one) for one in AXES} <= self.mind.zeroed:
            self.mind.system = self.now.system

    def loses_the_note(self) -> None:
        """Ein Update merkt sich etwas Neues, und die alte Notiz zählt nicht mehr."""
        self.memory, mind = ZeroPointMemory(), Mind()
        self.memory.recall(None)
        mind.origins = {s: _values(self.now, numbers_of(s)[:3]) for s in SYSTEMS}
        mind.doubts = {*SPOTS}
        mind.rule.is_open, mind.rule.is_unclear = {*RULE_SPOTS}, {*RULE_SPOTS}
        for idea in mind.ideas:
            idea.doubts = {*SPOTS}
        mind.last_places = self.mind.last_places
        self.mind = mind
        self.log.append("bekommt ein Update, und die Notiz ist weg")

    def switches_off(self) -> None:
        """Schalte den Rechner aus und wieder ein. Was er kennt, steht auf der Platte."""
        self.memory.follow(self.now, self.finished)
        known = self.memory.known
        assert known is not None
        self.memory = ZeroPointMemory()
        self.memory.recall(Known.from_text(known.as_text()))
        self.mind.zeroed.clear()
        self.mind.rule.restarts()
        for idea in self.mind.ideas:
            idea.sleeps_over_it()
        known = known.after_a_restart()
        assert self.memory.look(self.now, self.finished).as_text() == known.as_text()
        self.log.append("startet neu")

    # ---- Was LinuxCNC daraus macht -----------------------------------------------------------

    def _types(self, line: str) -> Fate:
        return self._sets(act_of(line, self.now), [line], f"tippt {line}", is_typed=True)

    def _sets(self, act: Act, lines: Sequence[str], what: str, *, is_typed: bool = False) -> Fate:
        """LinuxCNC führt es aus, oder auch nicht. Dazwischen sieht der Service hin, und ein zweites
        Gerät funkt dazwischen."""
        fates: tuple[Fate, ...] = ("done", "refused", "failed", "open")
        (fate,) = self.dice.choices(fates, weights=[82, 6, 6, 6])
        before = self.now
        self.memory.begins(act, before, frozenset(), self.finished)
        line = f"{what}, {len(self.log)}"
        self._somebody_looks()
        if fate == "refused":
            self.memory.refused()
            self.log.append(f"{what} (abgelehnt)")
            return fate
        if is_typed and fate != "failed":
            self.memory.accepted(line)
            self._second_device_disturbs()
        carried_out = lines if fate == "done" else lines[: self.dice.randint(0, len(lines))]
        for each in carried_out:
            self.now = _carry_out(each, self.now, self.tool)
            self._somebody_looks()
        if fate == "failed":
            self.memory.failed()
        elif fate == "done" and is_typed:
            self.finished = line
        elif fate == "done":
            self.memory.done()
        if self.dice.random() < 0.3:
            self.memory.follow(before, self.finished)  # In der Datei steht noch das Alte.
        self._second_device_disturbs()
        if self.dice.random() < 0.7:
            self.memory.follow(self.now, self.finished)
        if fate != "done":
            how = "scheitert" if fate == "failed" else "gestoppt oder ohne Antwort"
            what += f" ({how}, ausgeführt: {list(carried_out)})"
        self.log.append(what)
        if fate == "failed":
            act = act.only(self.now.changed_from(before), self.now)
        others = act.origins | act.numbers - {*SHIFTS, *SUSPENDED_SHIFTS}
        for system, axis in SPOTS:
            # Gedreht hängen X und Y an beiden Zahlen.
            x, y, z, rotation = numbers_of(system)
            if others & ({z} if axis == 2 else {x, y, rotation}):
                self.mind.forgets([(system, axis)])
        return fate

    def _somebody_looks(self) -> None:
        if self.dice.random() < 0.3:
            self.memory.follow(self.now, self.finished)
        if self.dice.random() < 0.1:
            self.memory.look(self.now, self.finished)

    def _second_device_disturbs(self) -> None:
        """Jemand drückt dort etwas, und LinuxCNC lehnt es ab, weil es beschäftigt ist."""
        if self.dice.random() < 0.2:
            if self.dice.random() < 0.3:
                self._sends_a_start()
            else:
                line = self.dice.choice(["G54", "G52 X5", "G92.1", "G10 L2 P1 X1"])
                self.memory.begins(act_of(line, self.now), self.now, frozenset(), self.finished)
            self._somebody_looks()
            self.memory.refused()

    # ---- Programme ---------------------------------------------------------------------------

    def leaves_something(self) -> None:
        """Ein Programm läuft und verstellt etwas. Manchmal scheitert schon der Start daran."""
        lines = self.dice.choices(LEFT_BY_PROGRAMS, k=self.dice.randint(1, 3))
        if self.dice.random() < 0.2:
            self._sends_a_start()
            self.log.append("ein Start scheitert")
        elif not self.starts():
            return
        for line in lines:
            self.now = _carry_out(line, self.now, self.tool)
            self.log.append(f"   das Programm: {line}")
            if self.dice.random() < 0.3:
                self.memory.follow(self.now, self.finished)
        if self.dice.random() < 0.5:
            self.now = self.now.with_system(1)

    def _sends_a_start(self) -> None:
        """Ein Start geht hinaus, zu dem es nichts zu fragen gab."""
        known = self.memory.look(self.now, self.finished)
        self.memory.program_begins(Confirmed(known, known))

    def starts(self) -> bool:
        """Prüfe ein Programm und starte es. Zurück kommt, ob es lief."""
        dice, now = self.dice, self.now
        program = _some_program(dice, max_parts=dice.choice([1, 1, 3]))
        known, uses = self.memory.look(now, self.finished), program.uses(now)
        asked = _check(program, now, known)
        may_be_wrong, asks, is_fine = self.mind.expects(program, now)
        story = "\n".join([*self.log, f"startet {program}"])
        assert asks or not may_be_wrong, f"Die Regel vergisst jemanden:\n{story}"
        assert asked or not asks, f"Niemand fragt, und er kann es nicht wissen:\n{story}"
        questions = [explain(one, now, known, uses, is_guess=False) for one in asked]
        assert not asked or asks or is_fine, f"{questions} ist unnötig:\n{story}"
        for question in questions:
            assert not re.search(r"  |: \.|um \(|gilt \.", question), question
        self._advice_helps(program, known, story)
        if asked and dice.random() < 0.4:
            return False  # Er bricht ab.
        numbers, stops = [one.numbers for one in asked], dice.random() < 0.25
        try:
            self.mind.drives(program, now, is_asked=bool(asked), stops=stops)
            texts = dict(zip(numbers, questions, strict=True))
            self.mind.confirms(texts, program, now, stops=stops)
        except AssertionError as error:
            raise AssertionError(f"{error}\n\nDavor:\n{story}") from error
        every = frozenset(chain.from_iterable(numbers))
        learned = known.confirming(now, every, uses)
        is_in_mind = (
            program.parts[0].system != 0
            or (SYSTEM,) in numbers
            or known.points.system == now.system
        )
        # Macht nichts für sich einen Unterschied, nur alles zusammen, fragt der Dialog auch nach
        # einer ausgesetzten, die dieses Programm gar nicht zurückholt.
        is_too_much = SUSPENDED_SHIFTS in numbers
        # Wo es nicht fräst, hat er nichts gesehen.
        sees_all = all(part.cuts and not part.change for part in program.parts)
        if is_in_mind and not is_too_much and sees_all:
            again = [
                explain(one, now, learned, uses, is_guess=False)
                for one in _check(program, now, learned)
            ]
            assert not again, f"Das hat er gerade bestätigt: {again}\n{story}"
        until_then = known.having_read(now, every, uses)
        self._runs(
            program,
            Confirmed(learned, until_then),
            f"bestätigt {questions}" if questions else "ohne Frage",
            stops=stops,
        )
        return True

    def starts_blindly(self) -> None:
        """Ohne Vorschau weiß der Service nicht, wo das Programm arbeitet."""
        now, program = self.now, _some_program(self.dice, max_parts=3)
        known = self.memory.look(now, self.finished)
        guess = (SystemUse(now.system, 1, is_chosen=False),)
        for one in leftovers(now, known):
            text = explain(one, now, known, guess, is_guess=True)
            assert one.numbers != SHIFTS or "neu setzen" not in text, text
        x, y, z = _values(now, SHIFTS)
        self.mind.rule.reads(4, (x, y, z))
        everything = [SHIFTS, SUSPENDED_SHIFTS, *map(numbers_of, SYSTEMS)]
        any_use = [SystemUse(system, 1, is_chosen=False) for system in SYSTEMS]
        self.mind.only_reads(everything, any_use, now)
        self.mind.drives(program, now, is_asked=True)
        read = known.having_read(now)
        self._runs(
            program,
            Confirmed(read, read),
            "ohne Vorschau",
            stops=self.dice.random() < 0.25,
        )

    def _runs(self, program: Program, started: Confirmed, how: str, *, stops: bool) -> None:
        self.memory.program_begins(started)
        run = f"{program}, {len(self.log)}"
        if not stops or self.dice.random() < 0.8:  # Sonst geht die Antwort verloren.
            self.memory.accepted(run)
        stages = program.stages(self.now)
        if stops:
            self.now = self.dice.choice([self.now, *stages])
        else:
            self.now, self.finished = stages[-1].with_system(1), run
        self.mind.zeroed.clear()
        self.log.append(f"fährt {program}, {how}{', und stoppt' if stops else ''}")

    def _advice_helps(self, program: Program, known: Known, story: str) -> None:
        """Wer weiß, wo die Null liegen soll, und dem Rat folgt, kommt dort an."""
        used = {stage.system for stage in program.stages(self.now)}
        mind = self.mind
        if program.parts[0].system == 0 and mind.system != self.now.system:
            return  # Er denkt an ein anderes. Danach fragt der Dialog auch, und das zuerst.
        wishes = {
            tuple(
                (s, _turned([mind.place_in_mind((s, a), idea) for a in AXES], mind.turned[s]))
                for s in sorted(used)
            )
            for idea in mind.ideas
        }
        for wish in sorted(wishes):
            advised = Advised(program, self.now, known, dict(wish))
            for _ in range(5):
                if advised.is_there() or not advised.follows():
                    break
            ends = f"{advised.did} hilft nicht, danach: {advised.asked()}\n{wish}\n{story}"
            assert advised.is_there() or not advised.has_had_it(self.now, mind.rule), ends
            if program.parts[0].system == 0:
                # Es wählt selbst keines. Dann muss am Ende wieder dasselbe gelten.
                assert advised.now.system == self.now.system, ends


def _check(program: Program, now: ZeroPoints, known: Known) -> list[Leftover]:
    """Prüfe wie der Service. Den Vergleich der Wege macht dort die Vorschau."""
    found = leftovers(now, known)
    if not found or program.goes_the_same_way(known.belief, now):
        return []
    return [one for one in found if not program.goes_the_same_way(one.put_right, now)] or [*found]


class Advised:
    """Er weiß, wo die Null liegen soll, und tut dafür wörtlich, was der Dialog rät."""

    def __init__(
        self, program: Program, now: ZeroPoints, known: Known, wish: Mapping[int, Vector]
    ) -> None:
        self.program, self.now, self.known, self.wish = program, now, known, wish
        self.did: list[str] = []

    def is_there(self) -> bool:
        """Melde, ob das Programm sie dort hat, wo er will. Wo es noch hinfährt, nachdem es selbst
        seine Verschiebung zurückgenommen hat, zählt nicht."""
        for stage in self.program.works_at(self.now):
            way = _minus(stage.zero_of(stage.system), self.wish[stage.system])
            along = _turned(way, -stage[rotation_number(stage.system)])
            if any(not _is_near(along[axis], 0.0) for axis in self.program.axes):
                return False
        return True

    def has_had_it(self, now: ZeroPoints, rule: Rule) -> bool:
        """Melde, ob dafür überall dieselbe Verschiebung gelten müsste und ob sie das schon einmal
        tat. Sonst denkt er an etwas, das kein Satz kennen kann."""

        def may_know(system: int, place: Vector) -> list[Vector]:
            offsets = replace(now.offsets(system), g92=NO_SHIFT)
            way = _minus(place, offsets.zero_point)
            needed = _turned(way, -now[rotation_number(system)])
            return [
                shift
                for shift in rule.may_know(system)
                if all(_is_near(needed[axis], shift[axis]) for axis in self.program.axes)
            ]

        first, *others = (may_know(system, place) for system, place in self.wish.items())
        return any(
            all(
                any(all(_is_near(one[a], shift[a]) for a in self.program.axes) for one in other)
                for other in others
            )
            for shift in first
        )

    def asked(self) -> str:
        """Nenne die Fragen, außer der nach dem gewählten System. Dazu rät der Dialog nichts."""
        uses = self.program.uses(self.now)
        return " ".join(
            explain(one, self.now, self.known, uses, is_guess=False)
            for one in _check(self.program, self.now, self.known)
            if one.numbers != (SYSTEM,)
        )

    def types(self, line: str, act: Act | None = None) -> None:
        before, act = self.now, act or act_of(line, self.now)
        self.now = _carry_out(line, before, tool=self.wish.get(before.system, NO_SHIFT))
        self.known = self.known.after(act, self.now, frozenset(), is_doubtful=False)
        self.did.append(line)

    def zeroes(self, axis: int) -> None:
        """Fahre dorthin, wo die Null liegen soll, und drücke den Knopf. Eine fremde Verschiebung
        nimmt er zurück."""
        system, letter = self.now.system, "XYZ"[axis]
        if SHIFTS[axis] in self.now.changed_from(self.known.points):
            self.now = _carry_out(f"G52 {letter}0", self.now, NO_SHIFT)
        act = Act(system, places=frozenset({origin_number(system, axis)}))
        self.types(f"G10 L20 P{system} {letter}0", act)

    def follows(self) -> bool:
        """Tu das Erste davon, was hilft. ``False``: Zu nichts davon hat er Grund."""
        questions = self.asked()
        lines = re.findall(
            r"Soll [^.]*? gelten, in MDI (?:G21 )?(G52 [^a-z]*?|G92\.1) ein", questions
        )
        if "das richtige G52" in questions:
            system, place = next(iter(self.wish.items()))
            offsets = replace(self.now.offsets(system), g92=NO_SHIFT)
            shift = _turned(_minus(place, offsets.zero_point), -self.now[rotation_number(system)])
            lines += ["G52 " + " ".join(f"{'XYZ'[axis]}{shift[axis]:.4f}" for axis in AXES)]
        for line in lines:
            tried = Advised(self.program, self.now, self.known, self.wish)
            tried.types(line)
            if tried.is_there():
                self.now, self.known = tried.now, tried.known
                self.did.append(line)
                return True
        if "neu setzen" not in questions:
            # Was gilt, will er nicht. Danach hilft ihm vielleicht der nächste Satz.
            self.types("G92.1")
            return "G92.1" in lines
        if "in MDI G92.1 eingeben, " in questions:
            self.types("G92.1")
        for line in sorted({*re.findall(r"G10 L2 P\d R0", questions)}):
            self.types(line)
        for choose, what, back in re.findall(
            r"(?:((?:G5\d(?: und )?)+) wählen, )?(\S+(?: und Y)?|den Nullpunkt) neu setzen"
            r"(?:, wieder (G5\d) wählen)?",
            questions,
        ):
            # Die Knöpfe setzen nur den Nullpunkt, der gerade gilt.
            for system in re.findall(r"G5\d", choose) or [None]:
                if system:
                    self.types(system)
                for axis in AXES if what != "X und Y" else (0, 1):
                    self.zeroes(axis)
            if back:
                self.types(back)
        return True


def test_the_preview_sees_the_same_systems() -> None:
    """# SAFETY: Darauf baut hier alles. Die Vorschau hielt schon einen Wechsel nach G55 für eine
    eigene Verschiebung, das Modell nicht. Deshalb fiel ihm nicht auf, dass nach einer Bestätigung
    niemand mehr nach der seinen fragte (B-157). Der echte Interpreter tut es in
    ``test_checked_path.py``."""
    for program, start in random_programs(seed=1, number=600):
        text, now, at = "\n".join(program.lines), start, dict.fromkeys(AXES, 0.0)
        begins_at = StartState(offsets=start.offsets())
        recorder = make_recorder(text=ProgramText(text.encode()), start=begins_at)
        for number, line in enumerate(program.lines, start=1):
            before, now = now, _carry_out(line, now, NO_SHIFT)
            begin_line(recorder, number)
            if line.startswith(("G0", "G1 ")):
                at |= {
                    "XYZ".index(word[0]): float(word[1:])
                    for word in line.split()
                    if word[0] in "XYZ"
                }
                move = recorder.straight_feed if line[1] == "1" else recorder.straight_traverse
                move(*inches(at[0], at[1], at[2]), *(0.0,) * 6)
            elif line.startswith(("G52", "G92")):
                recorder.set_g92_offset(*inches(*_values(now, SHIFTS)), *(0.0,) * 6)
            elif now.system != before.system:
                choose_system(recorder, now.system)
        seen = recorder.finish().systems
        assert tuple(replace(use, line=1) for use in seen) == program.uses(start), text


@pytest.mark.parametrize("seed", range(4))
def test_the_dialog_asks_whenever_a_program_goes_elsewhere_and_only_then(seed: int) -> None:
    dice = random.Random(seed)
    for _ in range(SEQUENCES):
        day = Day(dice)
        for _ in range(dice.randint(3, 14)):
            day.goes_on()
