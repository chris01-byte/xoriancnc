"""Das Gedächtnis der Nullpunkte gegen ein Modell dessen, was der Bediener wissen kann (ADR-0026).

Einzelne Abläufe stehen in ``test_zero_points.py``. Acht Gegenprüfungen fanden aber jedes Mal
weitere, an die niemand gedacht hatte. Deshalb würfelt dieser Test: Jemand nullt mit Knöpfen, tippt
Zeilen, wählt Systeme, startet neu und fährt Programme, die etwas verstellt stehen lassen. Manches
davon lehnt LinuxCNC ab, manches scheitert, stoppt jemand, oder die Antwort bleibt aus.
:class:`Mind` führt mit, an welchen Stellen die Null für ihn liegen kann.

SAFETY: Whenever a program goes past one of these places, the dialog has to ask, and otherwise it
must not: Nobody reads the tenth needless question. What it says has to be enough to tell where zero
lies in every system the program works in, because whatever he confirms, he is not asked again. And
whoever follows its advice must be rid of the question.

Ohne LinuxCNC. Wie es rechnet, steht in :func:`_carry_out` und ist am echten gemessen.
"""

from __future__ import annotations

import random
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import chain
from typing import Literal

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
    if not words or words[0] == "G0":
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


def _value(text: str, now: ZeroPoints) -> float:
    if not text.startswith("["):
        return float(text)
    number, amount = text.strip("[]#").split("+")
    return now[int(number)] + float(amount)


# ---- Das Programm --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Program:
    """Ein Programm, so weit es hier zählt: Wo arbeitet es, und was macht es mit der
    Verschiebung?"""

    parts: tuple[tuple[int, str], ...]
    """Je Abschnitt das System, 0 für das, das gilt, und der Satz, mit dem es sie ändert."""
    axes: tuple[int, ...]

    def stages(self, now: ZeroPoints) -> list[ZeroPoints]:
        """Nenne für jeden Abschnitt, was in ihm gilt."""
        stages = []
        for system, change in self.parts:
            now = now.with_system(system or now.system)
            now = _carry_out(change, now, NO_SHIFT) if change else now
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
        for (system, change), stage in zip(self.parts, self.stages(now), strict=True):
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
        uses = []
        for system, each in parts.items():
            # In einer Achse, die es gar nicht fährt, zählt, was am Ende gilt.
            phases = [[axis in some for some in each] for axis in AXES]
            for axis in {*AXES} - {*self.axes}:
                phases[axis] = [axis in own]
            first = tuple(axis for axis in AXES if phases[axis][0])
            later = tuple(axis for axis in AXES if True in phases[axis] and axis not in first)
            back = tuple(axis for axis in AXES if True in phases[axis] and not phases[axis][-1])
            uses.append(SystemUse(system, 1, choices[system], first, later, back, self.axes))
        return tuple(uses)

    def shifts_in(self, system: int, now: ZeroPoints) -> tuple[Vector, Vector]:
        """Nenne, was in diesem System von der Verschiebung beim Start zuerst und zuletzt gilt."""
        at_start, stages = _values(now, SHIFTS), self.stages(now)
        here = [stage for stage in stages if stage.system == system]
        found = []
        for stage in (here[0], here[-1]):
            # In einer Achse, die es gar nicht fährt, zählt, was am Ende gilt.
            shift = [(stage if axis in self.axes else stages[-1])[SHIFTS[axis]] for axis in AXES]
            x, y, z = (
                mine if _is_close(mine, then) else 0.0
                for mine, then in zip(shift, at_start, strict=True)
            )
            found.append((x, y, z))
        return found[0], found[1]

    @property
    def lines(self) -> list[str]:
        """So steht es in der Datei."""
        lines = []
        for number, (system, change) in enumerate(self.parts, start=1):
            lines += [_name(system)] if system else []
            lines += [change] if change else []
            lines.append("G0 " + " ".join(f"{'XYZ'[axis]}{number}" for axis in self.axes))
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

    parts = [(dice.choice([0, *SYSTEMS]), some_change(0.3))]
    for _ in range(dice.randrange(max_parts)):
        parts.append((dice.choice(SYSTEMS), some_change(0.3)))
    return Program(tuple(parts), dice.choice([(0, 1, 2), (0, 1, 2), (0, 1), (2,), (0, 2)]))


# ---- Der Bediener --------------------------------------------------------------------------------


class Mind:
    """Was der Bediener weiß, und an welchen Stellen die Null deshalb für ihn liegen kann.

    Er hat sie zuletzt irgendwo hingelegt oder gezeigt bekommen. Seither hat er vielleicht eine
    Verschiebung eingegeben. Ob er dabei an dieses System dachte, weiß niemand, also zählt beides.
    """

    def __init__(self) -> None:
        self.clock = 1
        self.origins = {system: list(place) for system, place in ORIGINS.items()}
        self.turned = dict.fromkeys(SYSTEMS, 0.0)
        self.system = 1
        self.in_force, self.suspended = [0.0] * 3, [0.0] * 3
        """Diese Verschiebungen gelten, soweit er weiß."""
        self.sights: dict[Spot, tuple[int, float]] = {
            (s, a): (0, 0.0) for s in SYSTEMS for a in AXES
        }
        """Wann er einen Nullpunkt zuletzt gesetzt oder gezeigt bekommen hat, und mit welcher
        Verschiebung."""
        self.typed: dict[int, tuple[int, float]] = {axis: (0, 0.0) for axis in AXES}
        """Wann er zuletzt eine eingegeben hat, und welche."""
        self.adds: dict[Spot, float] = {}
        """Hier hat er die Zahl des Nullpunkts genannt, und damit rechnete er davor."""
        self.here: dict[Spot, tuple[int, float]] = {}
        """Wann er mit G92 gesagt hat, dass die Null hier liegt, wo er steht, und wo das ist."""
        self.cut_off = dict.fromkeys(AXES, 0)
        """Wann seine letzte Zeile zu dieser Verschiebung nicht zu Ende lief."""
        self.looked: dict[Spot, int] = {}
        """Wann er diesen Nullpunkt zuletzt mit dem Werkzeug gesetzt oder bestätigt hat."""
        self.doubts: set[Spot] = set()
        """Wo diese Nullpunkte liegen, kann er nicht wissen."""
        self.unsure: set[Spot] = set()
        """Hier ist auch eine Frage recht, wenn alles stimmt."""
        self.zeroed: set[Spot] = set()

    def doubts_the_shift(self, spot: Spot) -> bool:
        cleared = max(self.typed[spot[1]][0], self.looked.get(spot, 0))
        return self.cut_off[spot[1]] > cleared

    def shifts_in_mind(self, spot: Spot) -> set[float]:
        """Mit einer dieser Verschiebungen rechnet er hier."""
        when, seen = self.sights[spot]
        typed_when, typed = self.typed[spot[1]]
        return {seen, typed if typed_when > when else self.adds.get(spot, seen)}

    def places_in_mind(self, spot: Spot) -> list[float]:
        """An einer dieser Stellen liegt die Null für ihn, längs ihrer Achse."""
        system, axis = spot
        origin = _turned(self.origins[system], -self.turned[system])[axis]
        places = [origin + shift for shift in self.shifts_in_mind(spot)]
        when, here = self.here.get(spot, (0, 0.0))
        if when > self.sights[spot][0] and when == self.typed[axis][0]:
            places.append(here)
        return places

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

    def _sees(self, spot: Spot, shift: float) -> None:
        self.sights[spot] = self.clock, shift
        self.looked[spot] = self.clock
        self.adds.pop(spot, None)

    def _is_sure(self, spot: Spot) -> None:
        self.doubts.discard(spot)
        self.unsure.discard(spot)

    def names_the_number(self, spot: Spot, value: float) -> None:
        """Das ist die Zahl dieses Nullpunkts (G10 L2)."""
        system, axis = spot
        self.origins[system][axis] = value
        when, seen = self.sights[spot]
        typed_when, typed = self.typed[axis]
        self.adds[spot] = typed if typed_when > when else self.adds.get(spot, seen)
        self.sights[spot] = self.clock, 0.0
        self._is_sure(spot)

    def shifts_by(self, axes: Iterable[int], now: ZeroPoints) -> None:
        """Er hat eine Verschiebung eingegeben oder zurückgenommen, gleich auf welche Weise."""
        for axis in axes:
            self.in_force[axis] = now[SHIFTS[axis]]
            self.typed[axis] = self.clock, now[SHIFTS[axis]]
        self.suspended = _values(now, SUSPENDED_SHIFTS)

    def turns(self, system: int, degrees: float) -> None:
        """Er dreht ein System. Eine verschobene Null wandert dabei."""
        both = {(system, 0), (system, 1)}
        wanders = any(
            spot in self.doubts
            or self.doubts_the_shift(spot)
            or any(not _is_close(shift, 0.0) for shift in self.shifts_in_mind(spot))
            for spot in both
        )
        if degrees != self.turned[system]:
            self.doubts |= both if wanders else set()
            for spot in both:
                self.here.pop(spot, None)  # Wo die Achsen jetzt hinzeigen, hat er selbst bestimmt.
        self.turned[system] = degrees

    def knows_all(self, now: ZeroPoints) -> bool:
        """Melde, ob alles so gilt, wie er es kennt. Dann kann er damit rechnen."""
        mine = [*self.in_force, *self.suspended]
        numbers = [*SHIFTS, *SUSPENDED_SHIFTS]
        for system in SYSTEMS:
            mine += [*self.origins[system], self.turned[system]]
            numbers += numbers_of(system)
        is_as_known = all(map(_is_close, mine, _values(now, numbers)))
        # Eine Zeile, die nicht zu Ende lief, betrifft auch G57 bis G59.3. Dort sieht er nie hin.
        is_clear = all(self.cut_off[axis] <= self.typed[axis][0] for axis in AXES)
        return is_as_known and is_clear and not self.doubts

    def expects(self, program: Program, now: ZeroPoints) -> tuple[bool, bool]:
        """Melde, ob der Dialog fragen muss, und ob er es darf."""
        must = may = False
        for (system, _), stage in zip(program.parts, program.stages(now), strict=True):
            mine = system or self.system
            zero = _turned(stage.zero_of(stage.system), -self.turned[mine])
            turned = not _is_close(stage[rotation_number(stage.system)], self.turned[mine])
            for axis in program.axes:
                spot = (mine, axis)
                is_elsewhere = any(
                    not _is_close(place, zero[axis]) for place in self.places_in_mind(spot)
                )
                must = must or is_elsewhere or (turned and axis != 2)
                must = must or spot in self.doubts or self.doubts_the_shift(spot)
                together = {(mine, 0), (mine, 1)} if self.turned[mine] and axis != 2 else {spot}
                may = may or bool(self.unsure & together)
        return must, must or may

    def confirms(
        self, questions: Mapping[tuple[int, ...], str], program: Program, now: ZeroPoints
    ) -> None:
        """Er startet so. Was ihm der Dialog gezeigt hat, kennt er jetzt."""
        numbers = questions.keys()
        used = {stage.system for stage in program.stages(now)}
        if SHIFTS in numbers:
            for system in used:
                is_told = self._reads(questions[SHIFTS], system, now, program)
                assert is_told, f"{_name(system)}: {questions[SHIFTS]}"
            self.in_force = _values(now, SHIFTS)
            for system in used:
                _, last = program.shifts_in(system, now)
                for axis in AXES:
                    self._sees((system, axis), last[axis])
        if SUSPENDED_SHIFTS in numbers:
            self.suspended = _values(now, SUSPENDED_SHIFTS)
        if (SYSTEM,) in numbers:
            self.system = now.system
        for system in SYSTEMS:
            if numbers_of(system) not in numbers:
                continue
            self._reads_where_the_origin_is(questions[numbers_of(system)], system, now)
            *self.origins[system], self.turned[system] = _values(now, numbers_of(system))
            for axis in AXES:
                self.here.pop((system, axis), None)
            for axis in program.axes if system in used else ():
                # Fährt es dort nicht, hat er auch nicht nachgesehen.
                self._is_sure((system, axis))
        self.zeroed.clear()

    # ---- Was der Dialog sagt -----------------------------------------------------------------

    def _reads(self, text: str, system: int, now: ZeroPoints, program: Program) -> bool:
        """Melde, ob der Text ihm sagt, mit welcher Verschiebung dieses System arbeitet."""
        seen = [self.sights[system, axis][1] for axis in AXES]
        turned = now[rotation_number(system)]
        in_force = _amounts_in(re.search(rf"(?:Alles ist um|Jetzt gilt) {_AMOUNTS}", text))
        does = re.search(r"Dieses Programm nimmt (.*?)\.", text)
        parts = re.findall(
            rf"(?:das|sie|{_AMOUNTS} davon) (zeitweise )?zurück", does[1] if does else ""
        )
        taken_back, for_a_while = set[int](), set[int]()
        for amounts, how in parts:
            axes = {*_amounts_in(re.search(_AMOUNTS, amounts))} if amounts else {*AXES}
            (for_a_while if how else taken_back).update(axes)
        found = re.search(
            rf"(?:Für {_name(system)} galt .*?Der Nullpunkt|Der Nullpunkt {_name(system)}) liegt "
            r"dadurch (zuerst )?woanders: (?:zuerst (.*?), dann )?(.*? mm)\.",
            text,
        )
        if found:
            gaps = [
                _turned([_distances_in(found[n]).get(a, 0.0) for a in AXES], -turned)
                for n in (2, 3)
            ]
        about = re.match(r"Ob für (.*?) eine Verschiebung gelten soll", text)
        unclear = self._unclear_axes(system, turned)
        assert not unclear or (about and _name(system) in about[1]), text
        is_named = _name(system) in about[1] if about else text.startswith("Alles")
        is_shifted = any(not _is_close(seen[axis], 0.0) for axis in {*AXES} - unclear)
        is_for_all = is_named and not taken_back and not is_shifted
        actual = program.shifts_in(system, now)
        for axis in program.axes:
            # Fährt es dazwischen ohne sie, muss auch das da stehen.
            is_left_out = any(
                stage.system == system and _is_close(stage[SHIFTS[axis]], 0.0)
                for stage in program.stages(now)
            )
            if is_left_out and not _is_close(now[SHIFTS[axis]], 0.0):
                assert axis in taken_back | for_a_while, text
        for axis in AXES:
            told: list[set[float]]
            if axis in unclear:
                there = in_force.get(axis, 0.0)
                told = [{there, 0.0} if axis in taken_back | for_a_while else {there}] * 2
            elif found and found[1]:
                told = [{seen[axis] + gaps[1][axis]}, {seen[axis]}]
            elif found and found[2]:
                told = [{seen[axis] + gaps[0][axis]}, {seen[axis] + gaps[1][axis]}]
            elif found:
                last = seen[axis] + gaps[1][axis]
                told = [{seen[axis], last}, {last}]
            else:
                told = [{in_force.get(axis, 0.0) if is_for_all else seen[axis]}] * 2
            for says, is_so in zip(told, actual, strict=True):
                if not any(abs(shift - is_so[axis]) <= 2e-3 for shift in says):
                    return False
            if not self._reads_of_the_typed_one(text, (system, axis), now):
                return False
        return True

    def _unclear_axes(self, system: int, turned: float) -> set[int]:
        """Nenne die Achsen, in denen er nicht weiß, ob eine Verschiebung gilt."""
        unclear = {axis for axis in AXES if self.doubts_the_shift((system, axis))}
        return unclear | ({0, 1} if turned and unclear & {0, 1} else set())

    def _reads_of_the_typed_one(self, text: str, spot: Spot, now: ZeroPoints) -> bool:
        """Zählt er auf eine, die er eingegeben hat und die nicht mehr gilt, muss der Text sie
        nennen."""
        if self.doubts_the_shift(spot):
            return True
        told = _amounts_in(re.search(rf"Zuletzt eingegeben .*? um {_AMOUNTS} ", text))
        others = self.shifts_in_mind(spot) - {self.sights[spot][1]}
        return all(
            abs(told.get(spot[1], 0.0) - shift) <= 2e-3
            for shift in others
            if not _is_close(shift, now[SHIFTS[spot[1]]]) and not _is_close(shift, 0.0)
        )

    def _reads_where_the_origin_is(self, text: str, system: int, now: ZeroPoints) -> None:
        """Der Satz muss sagen, um wie viel er verstellt ist und was daran unklar ist."""
        name, unclear = _name(system), {a for a in AXES if (system, a) in self.doubts}
        doubt = re.search(rf"Ob der Nullpunkt {name} in (.*?) stimmt, ist unklar", text)
        in_doubt = {"XYZ".index(axis) for axis in re.findall("[XYZ]", doubt[1])} if doubt else set()
        moved = re.search(rf"Der Nullpunkt {name} ist verstellt: (.*?)\. Das war", text)
        told = _distances_in(moved[1]) if moved else {}
        assert unclear <= in_doubt, text
        origin = _values(now, numbers_of(system)[:3])
        for axis in {*AXES} - in_doubt:
            gap = origin[axis] - self.origins[system][axis]
            assert abs(told.get(axis, 0.0) - gap) <= 2e-3, text
        is_turned = not _is_close(now[rotation_number(system)], self.turned[system])
        assert is_turned is (moved is not None and "gedreht um" in moved[1]), text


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
        self.memory.confirm(Known.all_of(self.now))
        self.tool: Vector = (120.0, 110.0, -30.0)
        self.log: list[str] = []

    def goes_on(self) -> None:
        self.mind.clock += 1
        doings = [self.types, self.zeroes, self.starts]
        others = [self.moves, self.chooses, self.measures, self.checks]
        accidents = [self.leaves_something, self.switches_off]
        weights = [4, 2, 2, 1, 1, 1, 0.5, 1, 1]
        self.dice.choices(doings + others + accidents, weights=weights)[0]()

    # ---- Was der Bediener tut ----------------------------------------------------------------

    def moves(self) -> None:
        """Fahre irgendwohin, auf die angezeigte Null oder auf eine, die er meint."""
        here = self.now.system
        thought = [self.dice.choice(self.mind.places_in_mind((here, axis))) for axis in AXES]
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
            can_know = mind.knows_all(before)
            fate = self._types(f"G10 L2 P{system} {'XYZ'[axis]}[#{number}+60]")
            if fate == "done" and not can_know:
                mind.doubts |= {*self._hanging_on([(system, axis)], before)}
                mind.zeroed.add((system, axis))
            else:
                value = mind.origins[system][axis] + 60.0
                self._names_numbers(fate, system, {axis: value}, before)
        if kind in {"L20", "L2", "computes"} and {(here, axis) for axis in AXES} <= mind.zeroed:
            mind.system = here

    def _shifts(self, line: str) -> None:
        """Gib eine Verschiebung ein oder nimm sie zurück."""
        before, here, mind = self.now, self.now.system, self.mind
        named = ["XYZ".index(word[0]) for word in line.split()[1:]]
        axes = named or AXES
        mind.clock += 1
        fate = self._types(line)
        if fate == "done":
            mind.shifts_by(axes, self.now)
        for axis in named if fate == "done" and line.startswith("G92") else ():
            # Er sagt damit, dass die Null hier liegt, wenigstens in dem System, das gilt.
            place = _turned(self.tool, -mind.turned[here])[axis]
            mind.here[here, axis] = mind.clock, place
            hangs_on = {
                origin_number(here, one) for _, one in self._hanging_on([(here, axis)], before)
            }
            mine = [*mind.origins[here], mind.turned[here]]
            theirs = dict(zip(numbers_of(here), mine, strict=True))
            if any(not _is_close(before[number], theirs[number]) for number in hangs_on):
                mind.unsure.add((here, axis))
            if axis != 2 and not _is_close(before[rotation_number(here)], mind.turned[here]):
                mind.unsure.add((here, axis))
        for axis in axes:
            has_moved = SHIFTS[axis] in self.now.changed_from(before)
            if fate == "open" or (fate == "failed" and has_moved):
                mind.cut_off[axis] = mind.clock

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

    def switches_off(self) -> None:
        """Schalte den Rechner aus und wieder ein. Was er kennt, steht auf der Platte."""
        self.memory.follow(self.now, self.finished)
        known = self.memory.known
        assert known is not None
        self.memory = ZeroPointMemory()
        self.memory.recall(Known.from_text(known.as_text()))
        self.mind.zeroed.clear()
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
                self.memory.program_begins()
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
            self.memory.look(self.now, self.finished)  # Geprüft hat er es vorher.
            self.memory.program_begins()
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

    def starts(self) -> bool:
        """Prüfe ein Programm und starte es. Zurück kommt, ob es lief."""
        dice, now = self.dice, self.now
        program = _some_program(dice, max_parts=dice.choice([1, 1, 3]))
        known, uses = self.memory.look(now, self.finished), program.uses(now)
        asked = _check(program, now, known)
        must, may = self.mind.expects(program, now)
        story = "\n".join([*self.log, f"startet {program}"])
        assert asked or not must, f"Niemand fragt, und er kann es nicht wissen:\n{story}"
        questions = [explain(one, now, known, uses, is_guess=False) for one in asked]
        assert not asked or may, f"{questions} ist unnötig:\n{story}"
        for question in questions:
            assert not re.search(r"  |: \.|um \(|gilt \.", question), question
        self._advice_helps(program, known, story)
        if asked and dice.random() < 0.4:
            return False  # Er bricht ab.
        try:
            numbers = [one.numbers for one in asked]
            self.mind.confirms(dict(zip(numbers, questions, strict=True)), program, now)
        except AssertionError as error:
            raise AssertionError(f"Der Dialog sagt nicht, wo die Null liegt:\n{story}") from error
        self.memory.program_begins()
        self.memory.confirm(known.confirming(now, chain.from_iterable(numbers), uses))
        self.now = program.stages(now)[-1].with_system(1)
        self.log.append(f"fährt {program}" + (f", bestätigt {questions}" if questions else ""))
        return True

    def _advice_helps(self, program: Program, known: Known, story: str) -> None:
        """Wer dem Rat folgt, muss die Fragen los sein, spätestens nach dem dritten Mal."""
        advised = Advised(program, self.now, known)
        text = " ".join(advised.asked())
        if self.now.system == known.points.system:
            for how, again in re.findall(r"Soll sie (\w*) ?gelten, in MDI G21 (G52 .*?) ein", text):
                shifted = Advised(program, self.now, known)
                shifted.types(again)
                left = [
                    one
                    for one in shifted.asked()
                    # Hat er sie noch nie bestätigt, fragt der Dialog danach. Sonst ist alles gut.
                    if one.startswith(("Für", "Alles") if how else ("Zuletzt", "Ob für"))
                    or "zurückgenommen" in one
                ]
                assert not left, f"„{again}“ hilft nicht, danach: {left}\n{story}"
        for _ in range(3):
            advised.follows(" ".join(advised.asked()))
        left = advised.asked()
        assert not left, f"{advised.did} hilft nicht, danach: {left}\n{story}"
        if program.parts[0][0] == 0:
            # Es wählt selbst keines. Dann muss am Ende wieder dasselbe gelten.
            assert advised.now.system == self.now.system, f"{advised.did}\n{story}"


def _check(program: Program, now: ZeroPoints, known: Known) -> list[Leftover]:
    """Prüfe wie der Service. Den Vergleich der Wege macht dort die Vorschau."""

    def goes_as_from(states: Iterable[ZeroPoints]) -> bool:
        return all(program.goes_the_same_way(state, now) for state in states)

    found = leftovers(now, known)
    if not found or goes_as_from(known.beliefs):
        return []
    return [one for one in found if not goes_as_from(one.put_right)] or list(found)


class Advised:
    """Er tut wörtlich, was der Dialog rät, statt zu bestätigen."""

    def __init__(self, program: Program, now: ZeroPoints, known: Known) -> None:
        self.program, self.now, self.known = program, now, known
        self.did: list[str] = []

    def asked(self) -> list[str]:
        """Nenne die Fragen, außer der nach dem gewählten System. Dazu rät der Dialog nichts."""
        uses = self.program.uses(self.now)
        asked = _check(self.program, self.now, self.known)
        return [
            explain(one, self.now, self.known, uses, is_guess=False)
            for one in asked
            if one.numbers != (SYSTEM,)
        ]

    def types(self, line: str, act: Act | None = None) -> None:
        before, act = self.now, act or act_of(line, self.now)
        self.now = _carry_out(line, before, tool=(131.0, 97.0, -12.0))
        self.known = self.known.after(act, self.now, frozenset(), is_doubtful=False)
        self.did.append(line)

    def zeroes(self, axis: int) -> None:
        """Drücke den Knopf. Eine fremde Verschiebung nimmt er zurück."""
        system, letter = self.now.system, "XYZ"[axis]
        if SHIFTS[axis] in self.now.changed_from(self.known.points):
            self.now = _carry_out(f"G52 {letter}0", self.now, NO_SHIFT)
        act = Act(system, places=frozenset({origin_number(system, axis)}))
        self.types(f"G10 L20 P{system} {letter}0", act)

    def follows(self, questions: str) -> None:
        if wanted := re.search(r"Soll sie gelten, in MDI G21 (G52 .*?) eingeben", questions):
            self.types(wanted[1])
            return
        if "G92.1" in questions:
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


def test_the_preview_sees_the_same_systems() -> None:
    """# SAFETY: Darauf baut hier alles. Die Vorschau hielt schon einen Wechsel nach G55 für eine
    eigene Verschiebung, das Modell nicht. Deshalb fiel ihm nicht auf, dass nach einer Bestätigung
    niemand mehr nach der seinen fragte (B-157). Der echte Interpreter tut es in
    ``test_checked_path.py``."""
    for program, start in random_programs(seed=1, number=600):
        text, now = "\n".join(program.lines), start
        begins_at = StartState(offsets=start.offsets())
        recorder = make_recorder(text=ProgramText(text.encode()), start=begins_at)
        for number, line in enumerate(program.lines, start=1):
            before, now = now, _carry_out(line, now, NO_SHIFT)
            begin_line(recorder, number)
            if line.startswith("G0"):
                recorder.straight_traverse(*inches(*(float(number),) * 3), *(0.0,) * 6)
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
