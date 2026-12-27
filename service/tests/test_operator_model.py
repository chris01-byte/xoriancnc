"""Das Gedächtnis der Nullpunkte gegen ein Modell dessen, was der Bediener meint (ADR-0026).

Einzelne Abläufe stehen in ``test_zero_points.py``. Fünf Gegenprüfungen fanden aber jedes Mal
weitere, an die niemand gedacht hatte. Deshalb würfelt dieser Test: Jemand nullt mit Knöpfen, tippt
Zeilen, wählt Systeme, startet neu und fährt Programme, die etwas verstellt stehen lassen.
:class:`Mind` führt mit, wo er die Null erwartet.

SAFETY: Whenever a program goes somewhere else than he expects, the dialog has to ask. And if it
goes where he expects, it must not: Nobody reads the tenth needless question.

Ohne LinuxCNC. Wie es rechnet, steht in :func:`_carry_out` und ist am echten gemessen.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, replace

import pytest

from core.machine.offsets import Offsets, Vector
from core.typed_line import act_of
from core.zero_points import (
    SHIFTS,
    SUSPENDED_SHIFTS,
    SYSTEM,
    Act,
    FirstSystem,
    Known,
    ZeroPointMemory,
    ZeroPoints,
    numbers_of,
    origin_number,
    rotation_number,
    shift_number,
)
from core.zero_questions import Leftover, Use, explain, leftovers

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
    *("G10 L20 P1 X10", "G10 L20 P2 Y0", "G10 L2 P1 R30", "G10 L2 P2 R15"),
)

Spot = tuple[int, int]
"""Ein Nullpunktsystem und darin eine Achse, in einem gedrehten die gedrehte."""


def _turned(place: Sequence[float], degrees: float) -> Vector:
    x, y, z = place
    return Offsets(rotation_deg=degrees, g92=(x, y, z)).zero_point


def _minus(one: Sequence[float], other: Sequence[float]) -> list[float]:
    return [mine - theirs for mine, theirs in zip(one, other, strict=True)]


def _carry_out(line: str, before: ZeroPoints, tool: Vector) -> ZeroPoints:
    """Rechne wie LinuxCNC, auch in gedrehten Systemen."""
    values, words = dict(before.values), line.split()
    if words[0] in {"G54", "G55", "G56"}:
        values[SYSTEM] = float(int(words.pop(0)[1:]) - 53)
    now = ZeroPoints(values)
    if not words:
        return now
    named = {"XYZ".index(word[0]): _value(word[1:], now) for word in words if word[0] in "XYZ"}
    if words[0] == "G92.1":
        return ZeroPoints({**values, **dict.fromkeys((*SHIFTS, *SUSPENDED_SHIFTS), 0.0)})
    if words[0] == "G52":
        return ZeroPoints({**values, **{SHIFTS[axis]: value for axis, value in named.items()}})

    def stands_at(system: int) -> Vector:
        return replace(now.offsets(system), g92=NO_SHIFT).work_position(tool)

    if words[0] == "G92":
        place = stands_at(now.system)
        return ZeroPoints({**values, **{SHIFTS[a]: place[a] - x for a, x in named.items()}})
    system = int(words[2][1:]) or now.system
    if words[1] == "L2":
        values |= {origin_number(system, axis): value for axis, value in named.items()}
        values |= {rotation_number(system): float(word[1:]) for word in words if word[0] == "R"}
        return ZeroPoints(values)
    place, step = stands_at(system), [0.0, 0.0, 0.0]
    for axis, value in named.items():
        step[axis] = place[axis] - now[SHIFTS[axis]] - value
    moved = _turned(step, now[rotation_number(system)])
    values |= {origin_number(system, a): now[origin_number(system, a)] + moved[a] for a in AXES}
    return ZeroPoints(values)


def _value(text: str, now: ZeroPoints) -> float:
    if not text.startswith("["):
        return float(text)
    number, amount = text.strip("[]#").split("+")
    return now[int(number)] + float(amount)


@dataclass(frozen=True)
class Program:
    """Ein Programm, so weit es hier zählt: Wo arbeitet es, und nimmt es die Verschiebung zurück?"""

    parts: tuple[tuple[int, bool], ...]
    """Je Abschnitt das System, 0 für das, das gilt, und ob er mit ``G52 X0 Y0 Z0`` beginnt."""
    axes: tuple[int, ...]

    def stages(self, now: ZeroPoints) -> list[ZeroPoints]:
        """Nenne für jeden Abschnitt, was in ihm gilt."""
        stages = []
        for system, takes_back in self.parts:
            if takes_back:
                now = now.taking((*SHIFTS, *SUSPENDED_SHIFTS), ZeroPoints())
            now = now.with_system(system or now.system)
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
        return all(abs(gap) <= 1e-3 for gap in _minus(self.way(one), self.way(other)))

    def systems(self, now: ZeroPoints) -> tuple[int, ...]:
        return tuple(dict.fromkeys(stage.system for stage in self.stages(now)))


class Mind:
    """Was der Bediener meint: je System den Nullpunkt und die Verschiebung, mit der er rechnet."""

    def __init__(self) -> None:
        self.origins = {system: list(place) for system, place in ORIGINS.items()}
        self.turned = dict.fromkeys(SYSTEMS, 0.0)
        self.shifts = {system: [0.0, 0.0, 0.0] for system in SYSTEMS}
        self.amounts = {system: [0.0, 0.0, 0.0] for system in SYSTEMS}
        """Was er davon selbst mit G52 genannt hat."""
        self.system = 1
        self.in_force = [0.0, 0.0, 0.0]
        self.set_shifted: set[Spot] = set()
        """Hier hat er genullt, solange etwas verschoben war."""
        self.zeroed: set[Spot] = set()
        self.unsure: set[Spot] = set()
        """Hier ist auch eine Frage recht, wenn alles stimmt."""
        self.either: set[Spot] = set()
        """Hier kann er zweierlei meinen. Dann ist beides recht."""

    def zero_of(self, system: int) -> list[float]:
        shift = _turned(self.shifts[system], self.turned[system])
        return [place + more for place, more in zip(self.origins[system], shift, strict=True)]

    def _is_sure_of(self, spot: Spot) -> None:
        self.unsure.discard(spot)
        self.either.discard(spot)

    def zeroes_here(self, spot: Spot, tool: Vector, *, names_the_shift: float | None) -> None:
        """Hier, wo das Werkzeug steht, ist in dieser Achse null."""
        system, axis = spot
        if names_the_shift is not None:
            self.in_force[axis] = names_the_shift
        shift = self.in_force[axis]
        away = _turned(_minus(tool, self.origins[system]), -self.turned[system])
        step = [0.0, 0.0, 0.0]
        step[axis] = away[axis] - shift
        moved = _turned(step, self.turned[system])
        self.origins[system] = [a + b for a, b in zip(self.origins[system], moved, strict=True)]
        self.shifts[system][axis] = shift
        (self.set_shifted.add if shift else self.set_shifted.discard)(spot)
        if names_the_shift is not None or not shift:
            self.amounts[system][axis] = 0.0
        self._is_sure_of(spot)
        self.zeroed.add(spot)

    def names_the_number(self, spot: Spot, value: float) -> None:
        """Das ist die Zahl dieses Nullpunkts (G10 L2)."""
        system, axis = spot
        self.origins[system][axis] = value
        self._is_sure_of(spot)
        if spot in self.set_shifted:
            self.set_shifted.discard(spot)
            self.shifts[system][axis] = self.amounts[system][axis]
        self.zeroed.add(spot)

    def shifts_by(self, here: int, amounts: dict[int, float]) -> None:
        """Um diesen Betrag ist ab jetzt alles verschoben (G52, G92.1)."""
        for axis, amount in amounts.items():
            for system in SYSTEMS:
                spot = (system, axis)
                counted_on = self.shifts[system][axis] or spot in self.set_shifted
                if system != here and (amount or not counted_on):
                    continue  # An die anderen Systeme denkt er nur, wenn es ganz weg ist.
                if spot in self.set_shifted:
                    # Meint er noch die Stelle, an der er genullt hat, oder den neuen Betrag?
                    self.unsure.add(spot)
                    self.either.add(spot)
                self.shifts[system][axis] = self.amounts[system][axis] = amount
            self.in_force[axis] = amount

    def turns(self, system: int, degrees: float) -> None:
        """Er dreht ein System und erwartet die Null weiter dort, wo er sie gesetzt hat."""
        place, before = self.zero_of(system), self.turned[system]
        self.turned[system] = degrees
        both = {(system, 0), (system, 1)}
        is_doubtful = any(self.shifts[system][:2]) or both & (self.either | self.unsure)
        if degrees == before or not is_doubtful:
            return
        self.unsure |= both
        if both & self.set_shifted:
            shift = _turned(self.shifts[system], degrees)
            self.origins[system] = _minus(place, shift)

    def learns(
        self, asked: Sequence[Leftover], now: ZeroPoints, program: Program, use: Use
    ) -> None:
        """Das hat ihm der Dialog gezeigt, und er hat es bestätigt."""
        if not asked:
            return
        shift = [0.0, 0.0, 0.0] if use.keeps_shift is False else [now[n] for n in SHIFTS]
        by_numbers = {numbers_of(system): system for system in SYSTEMS}
        for one in asked:
            if one.numbers == (SYSTEM,):
                self.system = now.system
            elif one.numbers == SHIFTS:
                self.in_force = [now[number] for number in SHIFTS]
                for system in use.systems:
                    self.shifts[system], self.amounts[system] = list(shift), list(shift)
            elif one.numbers in by_numbers:
                system = by_numbers[one.numbers]
                *origin, self.turned[system] = (now[number] for number in one.numbers)
                self.origins[system] = origin
                # Der Satz nannte auch, was unklar ist. Fährt dieses Programm dort nicht, bleibt
                # offen, ob er sich damit abgefunden hat.
                self.either |= {(system, axis) for axis in AXES} & self.unsure
        about_the_shift = any(one.numbers == SHIFTS for one in asked)
        for spot in ((system, axis) for system in use.systems for axis in program.axes):
            system, axis = spot
            if spot in self.unsure and not about_the_shift:
                # Das war ihm unklar. Jetzt kennt er es so, wie dieses Programm es benutzt.
                self.shifts[system][axis] = shift[axis]
            self._is_sure_of(spot)
            if not self.shifts[system][axis]:
                self.set_shifted.discard(spot)

    def expects(self, program: Program, now: ZeroPoints) -> tuple[bool, bool]:
        """Melde, ob es fährt, wohin er meint, und ob er sich dabei ganz sicher ist."""
        fits = is_sure = True
        for (system, _), stage in zip(program.parts, program.stages(now), strict=True):
            mine = system or self.system
            gap = _minus(stage.zero_of(stage.system), self.zero_of(mine))
            off = _turned(gap, -self.turned[mine])
            turned = abs(stage[rotation_number(stage.system)] - self.turned[mine]) > 1e-3
            for axis in program.axes:
                together = {(mine, 0), (mine, 1)} if self.turned[mine] and axis != 2 else set()
                is_sure = is_sure and not self.unsure & {(mine, axis), *together}
                wrong = abs(off[axis]) > 1e-3 or (turned and axis != 2)
                fits = fits and (not wrong or (mine, axis) in self.either)
        return fits, is_sure


class Day:
    """Ein Tag an der Maschine, aus Würfen."""

    def __init__(self, dice: random.Random) -> None:
        self.dice = dice
        self.now = ZeroPoints({origin_number(s, a): ORIGINS[s][a] for s in SYSTEMS for a in AXES})
        self.memory, self.mind = ZeroPointMemory(), Mind()
        self.memory.confirm(Known.all_of(self.now))
        self.tool: Vector = (120.0, 110.0, -30.0)
        self.log: list[str] = []

    def goes_on(self) -> None:
        doings = [self.types, self.zeroes, self.starts]
        others = [self.moves, self.chooses, self.leaves_something, self.switches_off]
        self.dice.choices(doings + others, weights=[4, 2, 2, 1, 1, 1, 1])[0]()

    # ---- Was der Bediener tut ----------------------------------------------------------------

    def moves(self) -> None:
        """Fahre irgendwohin, auf die angezeigte Null oder auf die, die er meint."""
        x, y, z = self.dice.choice(
            [
                (self.dice.randint(80, 220), self.dice.randint(60, 140), -self.dice.randint(0, 60)),
                self.now.zero_of(self.now.system),
                self.mind.zero_of(self.now.system),
            ]
        )
        self.tool = (float(x), float(y), float(z))

    def zeroes(self) -> None:
        """Drücke „auf 0 setzen“."""
        axis, system = self.dice.randrange(3), self.now.system
        act = Act(system, places=frozenset({origin_number(system, axis)}))
        known = self.memory.begins(act, self.now, frozenset())
        lines = [f"G10 L20 P{system} {'XYZ'[axis]}0"]
        clears = shift_number(axis) in self.now.changed_from(known.points)
        if clears and self.now[SHIFTS[axis]]:
            lines.insert(0, f"G52 {'XYZ'[axis]}0")
        before = self.now
        self._sets(act, *lines)
        if clears or not before[SHIFTS[axis]]:
            self.mind.in_force[axis] = 0.0  # Für die anderen Systeme hat er nichts gesagt.
        self._thinks_it_is_here((system, axis), before, was_foreign=False)
        self.log.append(f"nullt {'XYZ'[axis]} in G{53 + system}")

    def chooses(self) -> None:
        system = self.dice.choice(SYSTEMS)
        self._types(f"G{53 + system}")
        self.mind.system = system

    def types(self) -> None:
        """Gib eine Zeile ein, die Nullpunkte setzt."""
        dice, mind, before = self.dice, self.mind, self.now
        here = before.system
        place = dice.choice([0, *SYSTEMS])
        system = place or here
        axes = dice.sample(AXES, dice.choice([1, 1, 1, 2, 3]))
        kind = dice.choice(["L20", "L2", "G92", "G52", "G52", "G52", "back", "turn", "computes"])
        if kind == "L20":
            foreign = {a for a in axes if abs(before[SHIFTS[a]] - mind.in_force[a]) > 1e-3}
            self._types(f"G10 L20 P{place} " + " ".join(f"{'XYZ'[axis]}0" for axis in axes))
            for axis in axes:
                if not before[SHIFTS[axis]]:
                    mind.in_force[axis] = 0.0
                was_foreign = axis in foreign and before[SHIFTS[axis]] != 0
                self._thinks_it_is_here((system, axis), before, was_foreign=was_foreign)
        elif kind == "G92":
            self._types("G92 " + " ".join(f"{'XYZ'[axis]}0" for axis in axes))
            for axis in axes:
                shift = self.now[SHIFTS[axis]]
                self._thinks_it_is_here((here, axis), before, was_foreign=False, names=shift)
        elif kind == "L2":
            values = {
                axis: float(dice.randint(90, 180) * (-0.2 if axis == 2 else 1)) for axis in axes
            }
            words = " ".join(f"{'XYZ'[axis]}{value:g}" for axis, value in values.items())
            self._types(f"G10 L2 P{place} {words}")
            for axis, value in values.items():
                mind.names_the_number((system, axis), value)
            self._hangs_on_both(system, before, axes)
        elif kind == "G52":
            amounts = {axis: float(dice.choice([60, 30, -5, 0])) for axis in axes}
            words = " ".join(f"{'XYZ'[axis]}{amount:g}" for axis, amount in amounts.items())
            self._types(f"G52 {words}")
            mind.shifts_by(here, amounts)
        elif kind == "back":
            self._types(dice.choice(["G92.1", "G52 X0 Y0 Z0"]))
            mind.shifts_by(here, dict.fromkeys(AXES, 0.0))
        elif kind == "turn":
            degrees = dice.choice([0.0, 15.0])
            self._types(f"G10 L2 P{place} R{degrees:g}")
            mind.turns(system, degrees)
        else:
            axis, number = axes[0], origin_number(system, axes[0])
            known = self.memory.look(before)
            is_doubtful = before.changed_from(known.points) - {SYSTEM} | known.unclear
            self._types(f"G10 L2 P{system} {'XYZ'[axis]}[#{number}+60]")
            mind.names_the_number((system, axis), mind.origins[system][axis] + 60.0)
            if is_doubtful:
                mind.unsure.add((system, axis))
            self._hangs_on_both(system, before, [axis])
        if {(here, axis) for axis in AXES} <= mind.zeroed:
            mind.system = here

    def _hangs_on_both(self, system: int, before: ZeroPoints, named: Sequence[int]) -> None:
        """Gedreht hängen X und Y beide an jeder Zahl. Nennt er nur eine, ist beides unklar."""
        turned = self.mind.turned[system] or before[rotation_number(system)]
        if turned and len({0, 1} & {*named}) == 1:
            self.mind.unsure |= {(system, 0), (system, 1)}

    def switches_off(self) -> None:
        """Schalte den Rechner aus und wieder ein. Was er kennt, steht auf der Platte."""
        self.memory.follow(self.now)
        known = self.memory.known
        assert known is not None
        self.memory = ZeroPointMemory()
        self.memory.recall(Known.from_text(known.as_text()))
        self.mind.zeroed.clear()
        assert self.memory.look(self.now).as_text() == known.as_text()
        self.log.append("startet neu")

    def _types(self, line: str) -> None:
        act = act_of(line, self.now)
        self.memory.begins(act, self.now, frozenset())
        self._sets(act, line)
        self.log.append(f"tippt {line}")

    def _sets(self, act: Act, *lines: str) -> None:
        """LinuxCNC führt es aus. Der Service und ein zweites Gerät sehen dazwischen hin."""
        before = self.now
        for line in lines:
            self.now = _carry_out(line, self.now, self.tool)
            if self.dice.random() < 0.3:
                self.memory.follow(self.now)
            if self.dice.random() < 0.1:
                self.memory.look(self.now)
        self.memory.done(act)
        if self.dice.random() < 0.3:
            self.memory.follow(before)  # In der Datei steht noch das Alte.
        if self.dice.random() < 0.7:
            self.memory.follow(self.now)

    def _thinks_it_is_here(
        self, spot: Spot, before: ZeroPoints, *, was_foreign: bool, names: float | None = None
    ) -> None:
        system, axis = spot
        self.mind.zeroes_here(spot, self.tool, names_the_shift=names)
        turned = abs(before[rotation_number(system)] - self.mind.turned[system]) > 1e-3
        if turned and axis != 2:
            self.mind.unsure |= {(system, 0), (system, 1)}
        if was_foreign:
            self.mind.unsure.add(spot)
        if {(self.now.system, one) for one in AXES} <= self.mind.zeroed:
            self.mind.system = self.now.system

    # ---- Programme ---------------------------------------------------------------------------

    def leaves_something(self) -> None:
        """Ein Programm läuft und verstellt etwas. Manchmal scheitert schon der Start daran."""
        lines = self.dice.choices(LEFT_BY_PROGRAMS, k=self.dice.randint(1, 3))
        if self.dice.random() < 0.2:
            self.memory.look(self.now)  # Geprüft hat er es vorher.
            self.memory.program_begins()
            self.log.append("ein Start scheitert")
        elif not self.starts():
            return
        for line in lines:
            self.now = _carry_out(line, self.now, self.tool)
            self.log.append(f"   das Programm: {line}")
            if self.dice.random() < 0.3:
                self.memory.follow(self.now)
        if self.dice.random() < 0.5:
            self.now = self.now.with_system(1)

    def starts(self) -> bool:
        """Prüfe ein Programm und starte es. Zurück kommt, ob es lief."""
        dice, now = self.dice, self.now
        parts = [(dice.choice([0, *SYSTEMS]), dice.random() < 0.3)]
        for _ in range(dice.choice([0, 0, 0, 1, 2])):
            parts.append((dice.choice(SYSTEMS), dice.random() < 0.2))
        axes = dice.choice([(0, 1, 2), (0, 1, 2), (0, 1), (2,), (0, 2)])
        program = Program(tuple(parts), axes)
        known = self.memory.look(now)
        asked, use = _check(program, now, known)
        fits, is_sure = self.mind.expects(program, now)
        story = "\n".join([*self.log, f"startet {program}"])
        assert fits or asked, f"Niemand fragt, und es fährt woandershin:\n{story}"
        questions = [explain(one, now, known, use) for one in asked]
        assert not asked or not fits or not is_sure, f"{questions} ist unnötig:\n{story}"
        for question in questions:
            assert ": ." not in question and "um (" not in question and "gilt ." not in question
        if asked and dice.random() < 0.4:
            return False  # Er bricht ab.
        first = FirstSystem(parts[0][0] or now.system, 1, is_chosen=parts[0][0] != 0)
        numbers = [number for one in asked for number in one.numbers]
        kept = use.keeps_shift is not False
        self.memory.program_begins()
        self.memory.confirm(known.confirming(now, numbers, use.systems, first, keeps_shift=kept))
        self.mind.zeroed.clear()
        self.mind.learns(asked, now, program, use)
        takes_back = {takes_back for _, takes_back in parts}
        if takes_back == {False, True} and any(any(self.mind.shifts[s]) for s in use.systems):
            # Erst mitten im Programm zurückgenommen: Was danach zählt, ist offen.
            self.mind.unsure |= {(system, axis) for system in use.systems for axis in AXES}
            self.mind.either |= self.mind.unsure
        self.now = program.stages(now)[-1].with_system(1)
        self.log.append(f"fährt {program}" + (f", bestätigt {questions}" if questions else ""))
        return True


def _check(program: Program, now: ZeroPoints, known: Known) -> tuple[list[Leftover], Use]:
    """Prüfe wie der Service. Den Vergleich der Wege macht dort die Vorschau."""
    found = leftovers(now, known)
    systems = program.systems(now)
    if not found or program.goes_the_same_way(known.believed, now):
        return [], Use(systems, None)
    matters = [one for one in found if not program.goes_the_same_way(one.put_right, now)]
    without_shift = now.taking(SHIFTS, ZeroPoints())
    keeps_shift = not program.goes_the_same_way(without_shift, now)
    return matters or list(found), Use(systems, keeps_shift)


@pytest.mark.parametrize("seed", range(4))
def test_the_dialog_asks_whenever_a_program_goes_elsewhere_and_only_then(seed: int) -> None:
    dice = random.Random(seed)
    for _ in range(SEQUENCES):
        day = Day(dice)
        for _ in range(dice.randint(3, 14)):
            day.goes_on()
