"""Das Gedächtnis der Nullpunkte gegen ein Modell dessen, was der Bediener meint (ADR-0026).

Einzelne Abläufe stehen in ``test_zero_points.py``. Sechs Gegenprüfungen fanden aber jedes Mal
weitere, an die niemand gedacht hatte. Deshalb würfelt dieser Test: Jemand nullt mit Knöpfen, tippt
Zeilen, wählt Systeme, startet neu und fährt Programme, die etwas verstellt stehen lassen. Manches
davon lehnt LinuxCNC ab, manches scheitert, stoppt jemand, oder die Antwort bleibt aus.
:class:`Mind` führt mit, wo er die Null erwartet.

SAFETY: Whenever a program goes somewhere else than he expects, or he cannot know, the dialog has to
ask. And if it goes where he expects, it must not: Nobody reads the tenth needless question. Whoever
follows its advice must be rid of the question.

Ohne LinuxCNC. Wie es rechnet, steht in :func:`_carry_out` und ist am echten gemessen.
"""

from __future__ import annotations

import copy
import math
import random
import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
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
    *("G10 L20 P1 X10", "G10 L20 P2 Y0", "G10 L2 P1 R30", "G10 L2 P2 R15"),
)

Spot = tuple[int, int]
"""Ein Nullpunktsystem und darin eine Achse, in einem gedrehten die gedrehte."""
Fate = Literal["done", "refused", "failed", "open"]
"""Was aus einem Kommando wurde. ``open``: Jemand hat es gestoppt, oder die Antwort blieb aus."""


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
    if words[0] == "G0":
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


def _gaps_since_g92(question: str, system: str) -> dict[int, float]:
    """Lies, wie weit die Null laut Dialog von der Stelle weg liegt, an der sie vor G92 lag.
    ``nan``: Er sagt, dass sich das nicht sagen lässt. Was fehlt, davon sagt er nichts."""
    gaps = {}
    if found := re.search(rf"In ([XYZ, und]*) liegt {system} damit wieder dort,", question):
        gaps = {"XYZ".index(axis): 0.0 for axis in re.findall("[XYZ]", found[1])}
    if found := re.search(rf"wo er vor G92 lag, liegt {system} nicht mehr: (.*? mm)\.", question):
        gaps = _read_distances(found[1])
    if found := re.search(rf"Wo {system} in ([XYZ, und]*) vor G92 lag, lässt sich", question):
        gaps |= {"XYZ".index(axis): math.nan for axis in re.findall("[XYZ]", found[1])}
    return gaps


def _read_distances(text: str) -> dict[int, float]:
    found = re.findall(r"([XYZ]) um (-?[\d,]+) mm", text)
    return {"XYZ".index(axis): float(value.replace(",", ".")) for axis, value in found}


def _distances_in(question: str, system: str) -> dict[int, float]:
    """Lies, um wie viel der Nullpunkt dieses Systems laut Dialog durch eine Verschiebung woanders
    liegt, je Achse."""
    told = re.search(rf"(?:Für {system} galt .*?woanders|gilt für {system}): (.*? mm)\.", question)
    return {} if told is None else _read_distances(told[1])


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

    def uses(self, now: ZeroPoints) -> tuple[SystemUse, ...]:
        """Nenne die Systeme, in denen es arbeitet. Dass die Vorschau dasselbe sagt, prüft
        ``test_the_preview_sees_the_same_systems``."""
        has_own = has_chosen = False
        parts, choices = dict[int, set[bool]](), dict[int, bool]()
        for (system, takes_back), stage in zip(self.parts, self.stages(now), strict=True):
            has_own, has_chosen = has_own or takes_back, has_chosen or system != 0
            parts.setdefault(stage.system, set()).add(has_own)
            choices.setdefault(stage.system, has_chosen)
        uses = []
        for system, with_own in parts.items():
            # Auch in einer Achse, die es gar nicht fährt, hat es sie danach zurückgenommen.
            with_first = {*self.axes} if False in with_own else set()
            own_shift = tuple(axis for axis in AXES if has_own and axis not in with_first)
            changing = self.axes if len(with_own) == 2 else ()
            chosen = choices[system]
            uses.append(SystemUse(system, 1, chosen, own_shift, changing, self.axes))
        return tuple(uses)

    @property
    def lines(self) -> list[str]:
        """So steht es in der Datei."""
        lines = []
        for number, (system, takes_back) in enumerate(self.parts, start=1):
            lines += [f"G{53 + system}"] if system else []
            lines += ["G52 X0 Y0 Z0"] if takes_back else []
            lines.append("G0 " + " ".join(f"{'XYZ'[axis]}{number}" for axis in self.axes))
        return lines


def random_programs(seed: int, number: int) -> list[tuple[Program, ZeroPoints]]:
    """Würfle Programme aus, und was beim Start jeweils gilt."""
    dice = random.Random(seed)
    shift = dict(zip(SHIFTS, (60.0, 30.0, 4.0), strict=True))
    origins = {origin_number(s, a): ORIGINS[s][a] for s in SYSTEMS for a in AXES}
    return [
        (
            _some_program(dice, max_parts=4),
            ZeroPoints({**origins, **shift, SYSTEM: float(dice.choice(SYSTEMS))}),
        )
        for _ in range(number)
    ]


def _some_program(dice: random.Random, max_parts: int) -> Program:
    parts = [(dice.choice([0, *SYSTEMS]), dice.random() < 0.3)]
    for _ in range(dice.randrange(max_parts)):
        parts.append((dice.choice(SYSTEMS), dice.random() < 0.2))
    return Program(tuple(parts), dice.choice([(0, 1, 2), (0, 1, 2), (0, 1), (2,), (0, 2)]))


class Mind:
    """Was der Bediener meint: je System den Nullpunkt und die Verschiebung, mit der er rechnet."""

    def __init__(self) -> None:
        self.origins = {system: list(place) for system, place in ORIGINS.items()}
        self.turned = dict.fromkeys(SYSTEMS, 0.0)
        self.shifts = {(system, axis): 0.0 for system in SYSTEMS for axis in AXES}
        self.amounts = dict(self.shifts)
        """Was er davon selbst mit G52 genannt hat."""
        self.system = 1
        self.in_force = [0.0, 0.0, 0.0]
        self.ties: dict[Spot, float] = {}
        """Hier hat er genullt, solange diese Verschiebung galt. Nur mit ihr liegt die Null dort."""
        self.revoked: set[Spot] = set()
        """Hier rechnete er mit einer Verschiebung und hat sie selbst zurückgenommen. Vielleicht
        weiß er das, vielleicht nicht. Gefragt werden muss er in jedem Fall."""
        self.before_measuring: Mind | None = None
        """So dachte er vor dem letzten G92, und seither hat er nichts anderes getan."""
        self.before_g92: dict[Spot, float] = {}
        """Hier hat er mit G92 genullt. Vielleicht denkt er noch an diese Stelle, an der die Null
        davor lag. ``nan``: Auch davor war sie unklar. ``inf``: Zwei Stellen kamen in Frage."""
        self.tried: set[Spot] = set()
        """Und hier ist er danach mit einem Programm gefahren oder hat es im Dialog bestätigt."""
        self.stood: dict[Spot, tuple[float, float]] = {}
        """Unter dieser Verschiebung hat er hier genullt, und dort liegt die Null ohne sie. Nennt
        der Dialog sie, denkt er wieder daran, auch wenn er glaubt, alles sei wie vorher."""
        self.zeroed: set[Spot] = set()
        self.doubts: set[Spot] = set()
        """Wo diese Nullpunkte liegen, kann er nicht wissen."""
        self.shift_doubts: set[Spot] = set()
        """Und hier nicht, ob eine Verschiebung gilt."""
        self.unsure: set[Spot] = set()
        """Hier ist auch eine Frage recht, wenn alles stimmt."""

    def shift_of(self, system: int) -> list[float]:
        return [self.shifts[system, axis] for axis in AXES]

    def zero_of(self, system: int) -> list[float]:
        shift = _turned(self.shift_of(system), self.turned[system])
        return [place + more for place, more in zip(self.origins[system], shift, strict=True)]

    def _place_along(self, spot: Spot) -> float:
        """Dort liegt die Null für ihn, längs ihrer Achse."""
        return _turned(self.zero_of(spot[0]), -self.turned[spot[0]])[spot[1]]

    def _origin_along(self, spot: Spot) -> float:
        system, axis = spot
        return _turned(self.origins[system], -self.turned[system])[axis]

    def _moves_origin(self, spot: Spot, place: float) -> None:
        system, axis = spot
        step = [0.0, 0.0, 0.0]
        step[axis] = place - self._origin_along(spot)
        moved = _turned(step, self.turned[system])
        self.origins[system] = [a + b for a, b in zip(self.origins[system], moved, strict=True)]

    def cannot_know(self, spot: Spot) -> bool:
        """Melde, ob ihm der Dialog auf jeden Fall etwas dazu sagen muss."""
        return self._is_loose(spot) or spot in self.doubts | self.shift_doubts

    def _is_loose(self, spot: Spot) -> bool:
        """Er hat selbst eine andere Verschiebung genannt als die, unter der er genullt hat. Meint
        er noch die Stelle von damals, oder rechnet er mit?"""
        return self.ties.get(spot, self.shifts[spot]) != self.shifts[spot]

    def zeroes_here(self, spot: Spot, tool: Vector, shift: float, *, with_g92: bool) -> None:
        """Hier, wo das Werkzeug steht, ist in dieser Achse null. ``shift`` gilt dabei."""
        system, axis = spot
        shift = 0.0 if abs(shift) <= 1e-3 else shift  # In gedrehten Systemen bleibt ein Rest.
        if with_g92 and shift:
            place = self._place_along(spot)
            if (
                spot in self.doubts | self.shift_doubts
                or self._may_have_lost(spot)
                or (self.turned[system] and axis != 2)
            ):
                place = math.nan
            elif self._is_loose(spot):
                place = math.inf
            if spot in self.tried:
                self.before_g92.pop(spot, None)
                self.tried.discard(spot)
            self.before_g92.setdefault(spot, place)
        else:
            self.before_g92.pop(spot, None)
        origin = _turned(tool, -self.turned[system])[axis] - shift
        self._moves_origin(spot, origin)
        self.stood[spot] = shift, origin
        self.shifts[spot] = shift
        self.ties.pop(spot, None)
        if shift:
            self.ties[spot] = shift
        if with_g92 or not shift:
            self.amounts[spot] = 0.0
        for some in (self.doubts, self.shift_doubts, self.unsure, self.revoked):
            some.discard(spot)
        self.zeroed.add(spot)

    def zeroes_somewhere(self, spot: Spot) -> None:
        """Dabei galt etwas, von dem er nichts weiß. Wo die Null jetzt liegt, kann er nicht wissen,
        und mit einer Verschiebung rechnet er deshalb auch nicht."""
        self.before_g92.pop(spot, None)
        self.doubts.add(spot)
        self.zeroed.add(spot)

    def names_the_number(self, spot: Spot, value: float) -> None:
        """Das ist die Zahl dieses Nullpunkts (G10 L2)."""
        system, axis = spot
        self.origins[system][axis] = value
        self.doubts.discard(spot)
        self.unsure.discard(spot)
        self.stood.pop(spot, None)
        self.before_g92.pop(spot, None)
        if self.ties.pop(spot, None) is not None:
            self.shifts[spot] = self.amounts[spot]
        self.zeroed.add(spot)

    def shifts_by(self, here: int, amounts: dict[int, float]) -> None:
        """Um diesen Betrag ist ab jetzt alles verschoben (G52, G92.1)."""
        torn = set()
        if not any(amounts.values()):
            # Hat er unter ihr genullt, überblickt er nicht, was alles daran hing.
            torn = {s for s, axis in self.ties if axis in amounts and self.in_force[axis]}
        for axis, amount in amounts.items():
            for spot in ((system, axis) for system in SYSTEMS):
                if spot[0] != here and amount:
                    # An die anderen Systeme denkt er nur, wenn es ganz weg ist oder wieder gilt.
                    if abs(self.counted_on(spot) - amount) <= 1e-3:
                        self.revoked.discard(spot)
                    continue
                self.shift_doubts.discard(spot)
                if spot[0] in torn:
                    self.revoked.add(spot)
                    continue
                self.revoked.discard(spot)
                self.shifts[spot] = self.amounts[spot] = amount
            self.in_force[axis] = amount

    def turns(self, system: int, degrees: float) -> None:
        """Er dreht ein System. Eine verschobene Null wandert dabei."""
        both = {(system, 0), (system, 1)}
        wanders = any(self.shifts[spot] or self.cannot_know(spot) for spot in both)
        if degrees != self.turned[system] and wanders:
            self.doubts |= both
        if degrees != self.turned[system]:
            self.stood = {spot: v for spot, v in self.stood.items() if spot[0] != system}
        self.turned[system] = degrees

    def counted_on(self, spot: Spot) -> float:
        """Mit dieser Verschiebung rechnete er hier zuletzt."""
        return self.ties.get(spot, self.shifts[spot])

    def _may_have_lost(self, spot: Spot) -> bool:
        return spot in self.revoked and bool(self.counted_on(spot))

    def loses_the_shift(self, now: Sequence[float]) -> None:
        """Für ihn ist alles wie vor dem Messen. Weg ist aber auch, was davor galt."""
        for spot in self.shifts:
            if abs(self.counted_on(spot) - now[spot[1]]) > 1e-3:
                self.revoked.add(spot)
        self.in_force = list(now)

    def counts_on_a_shift(self, axis: int) -> set[Spot]:
        spots = {(system, axis) for system in SYSTEMS}
        return {spot for spot in spots if self.shifts[spot] or spot in self.ties}

    def learns(
        self,
        asked: Sequence[tuple[Leftover, str]],
        now: ZeroPoints,
        axes: Collection[int],
        uses: Sequence[SystemUse],
    ) -> None:
        """Das hat ihm der Dialog gezeigt, und er hat es bestätigt."""
        for use in uses:
            self.tried |= {(use.system, axis) for axis in use.axes}  # Damit arbeitet er jetzt.
        by_numbers = {numbers_of(system): system for system in SYSTEMS}
        for one, question in asked:
            if one.numbers == (SYSTEM,):
                self.system = now.system
            elif one.numbers == SHIFTS:
                self.in_force = [now[number] for number in SHIFTS]
                for use in uses:
                    self.tried |= {(use.system, axis) for axis in AXES}
                    told = _distances_in(question, f"G{53 + use.system}")
                    for axis, shift in enumerate(use.shift_from(self.in_force)):
                        spot = (use.system, axis)
                        shift_then, origin = self.stood.get(spot, (math.inf, 0.0))
                        if axis in told and abs(shift - told[axis] - shift_then) <= 1e-3:
                            # Um so viel liegt sie weg von der Stelle, an der er genullt hat.
                            self._moves_origin(spot, origin)
                        self._takes_the_shift_for(spot, shift)
            elif one.numbers in by_numbers:
                self._learns_the_origin(by_numbers[one.numbers], now, axes, uses)

    def _learns_the_origin(
        self, system: int, now: ZeroPoints, axes: Collection[int], uses: Sequence[SystemUse]
    ) -> None:
        """Der Satz sagt, um wie viel er verstellt ist und was daran unklar ist."""
        *origin, turned = (now[number] for number in numbers_of(system))
        spots = [(system, axis) for axis in AXES]
        for spot in spots:
            self.stood.pop(spot, None)
        self.turned[system], self.origins[system] = turned, origin
        in_force = [now[number] for number in SHIFTS]
        used = {use.system: use.shift_from(in_force) for use in uses}
        for spot in spots:
            axis = spot[1]
            if spot in self.doubts and system in used and axis in axes:
                # Jetzt kennt er sie so, wie dieses Programm sie benutzt. Fährt es dort nicht, hat
                # er auch nicht nachgesehen.
                self.shifts[spot] = used[system][axis]
                self._hangs_on(spot, used[system][axis])
                self.doubts.discard(spot)

    def _takes_the_shift_for(self, spot: Spot, shift: float) -> None:
        self.shifts[spot] = self.amounts[spot] = shift
        self.shift_doubts.discard(spot)
        self.revoked.discard(spot)
        if spot in self.ties:
            self._hangs_on(spot, shift)

    def _hangs_on(self, spot: Spot, shift: float) -> None:
        """Nur mit dieser Verschiebung liegt die Null dort. Ohne eine ist vergessen, wo sie vor G92
        lag, denn dann weiß er wieder, wo der Nullpunkt selbst liegt."""
        self.ties[spot] = shift
        if not shift:
            del self.ties[spot]
            self.before_g92.pop(spot, None)

    def expects(self, program: Program, now: ZeroPoints) -> tuple[bool, bool]:
        """Melde, ob der Dialog fragen muss, und ob er es darf."""
        must = may = False
        for (system, _), stage in zip(program.parts, program.stages(now), strict=True):
            mine = system or self.system
            gap = _minus(stage.zero_of(stage.system), self.zero_of(mine))
            off = [*_turned(gap, -self.turned[mine])]
            turned = abs(stage[rotation_number(stage.system)] - self.turned[mine]) > 1e-3
            for axis in program.axes:
                spot = (mine, axis)
                if self._is_loose(spot):
                    # Nur wenn es genau dorthin fährt, wo er genullt hat, geht es auch ohne Frage.
                    off[axis] += self.shifts[spot] - self.ties[spot]
                    may = True
                is_elsewhere = abs(off[axis]) > 1e-3 or (turned and axis != 2)
                must = must or is_elsewhere or spot in self.doubts | self.shift_doubts
                must = must or self._may_have_lost(spot)
                together = {(mine, 0), (mine, 1)} if self.turned[mine] and axis != 2 else set()
                may = may or bool(self.unsure & {spot, *together})
        return must, must or may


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
        doings = [self.types, self.zeroes, self.starts]
        others = [self.moves, self.chooses, self.measures, self.checks]
        accidents = [self.leaves_something, self.switches_off]
        weights = [4, 2, 2, 1, 1, 1, 0.5, 1, 1]
        self.dice.choices(doings + others + accidents, weights=weights)[0]()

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
        axis, system, before = self.dice.randrange(3), self.now.system, self.now
        act = Act(system, places=frozenset({origin_number(system, axis)}))
        known = self.memory.look(self.now, self.finished)
        lines = [f"G10 L20 P{system} {'XYZ'[axis]}0"]
        clears = shift_number(axis) in self.now.changed_from(known.points)
        if clears and self.now[SHIFTS[axis]]:
            lines.insert(0, f"G52 {'XYZ'[axis]}0")
        fate = self._sets(act, lines, f"nullt {'XYZ'[axis]} in G{53 + system}")
        spot = (system, axis)
        if fate == "done":
            if clears or not before[SHIFTS[axis]]:
                self.mind.in_force[axis] = 0.0  # Für die anderen Systeme hat er nichts gesagt.
            self._thinks_it_is_here([spot], before, foreign=set())
        elif fate == "open" or (fate == "failed" and self._has_moved(spot, before)):
            self.mind.doubts.add(spot)

    def chooses(self) -> None:
        system = self.dice.choice(SYSTEMS)
        if self._types(f"G{53 + system}") in {"done", "open"}:
            self.mind.system = system

    def measures(self) -> None:
        """Stelle die Anzeige mit G92 auf 0, fahre weg, lies ab und nimm es zurück."""
        axes = self.dice.sample(AXES, self.dice.choice([1, 1, 2]))
        for axis in axes:
            self._zeroes_with_g92([axis])
            if self.dice.random() < 0.3:
                self._types("G0 X5")
            self.moves()
        if self.dice.random() < 0.1:
            self.checks()
        back = " ".join(f"{'XYZ'[axis]}0" for axis in axes)
        self._takes_back(self.dice.choice(["G92.1", "G52 X0 Y0 Z0", f"G52 {back}"]))

    def checks(self) -> None:
        """Öffne den Startdialog und schließe ihn wieder."""
        self._wants_to_start()
        self.log.append("lässt prüfen")

    def _wants_to_start(self) -> Known:
        """Ab jetzt will er mit der Null arbeiten, die er mit G92 gelegt hat."""
        self.mind.before_measuring = None
        return self.memory.wants_to_start(self.now, self.finished)

    def _zeroes_with_g92(self, axes: Sequence[int]) -> None:
        before, here, mind = self.now, self.now.system, self.mind
        remembered = copy.deepcopy(mind)
        remembered.before_measuring = None
        fate = self._types("G92 " + " ".join(f"{'XYZ'[axis]}0" for axis in axes))
        if fate == "done":
            for axis in axes:
                mind.in_force[axis] = self.now[SHIFTS[axis]]
            spots = [(here, axis) for axis in axes]
            self._thinks_it_is_here(spots, before, foreign=set(), with_g92=True)
            mind.before_measuring = remembered
        self._doubts_about_the_shift(fate, here, axes, before)

    def _takes_back(self, line: str) -> None:
        """Nimm eine Verschiebung zurück, oder wenigstens in den Achsen, die da stehen."""
        before, here, remembered = self.now, self.now.system, self.mind.before_measuring
        axes = AXES if line == "G92.1" else ["XYZ".index(word[0]) for word in line.split()[1:]]
        fate = self._types(line)
        if fate == "done":
            left = [abs(self.now[number]) > 1e-3 for number in SHIFTS]
            then = [0.0] * 3 if remembered is None else remembered.in_force
            as_then = [abs(self.now[SHIFTS[axis]] - then[axis]) <= 1e-3 for axis in AXES]
            is_all = all(same or not some for same, some in zip(as_then, left, strict=True))
            if remembered is not None and is_all:
                # Er hat nur gemessen. Für ihn ist alles wie vorher.
                self.mind = remembered
                self.mind.loses_the_shift([self.now[number] for number in SHIFTS])
                return
            self.mind.shifts_by(here, dict.fromkeys(axes, 0.0))
            self.mind.before_measuring = remembered
        self._doubts_about_the_shift(fate, here, axes, before)

    def types(self) -> None:
        """Gib eine Zeile ein, die Nullpunkte setzt."""
        dice, mind, before = self.dice, self.mind, self.now
        here = before.system
        place = dice.choice([0, *SYSTEMS])
        system = place or here
        axes = dice.sample(AXES, dice.choice([1, 1, 1, 2, 3]))
        spots = [(system, axis) for axis in axes]
        kind = dice.choice(["L20", "L2", "G92", "G52", "G52", "G52", "back", "turn", "computes"])
        if kind == "L20":
            foreign = {a for a in axes if abs(before[SHIFTS[a]] - mind.in_force[a]) > 1e-3}
            fate = self._types(f"G10 L20 P{place} " + " ".join(f"{'XYZ'[a]}0" for a in axes))
            if fate == "done":
                for axis in axes:
                    if not before[SHIFTS[axis]]:
                        mind.in_force[axis] = 0.0
                self._thinks_it_is_here(spots, before, foreign=foreign)
            self._doubts_about(fate, spots, before)
        elif kind == "G92":
            self._zeroes_with_g92(axes)
        elif kind == "L2":
            values = {
                axis: float(dice.randint(90, 180) * (-0.2 if axis == 2 else 1)) for axis in axes
            }
            words = " ".join(f"{'XYZ'[axis]}{value:g}" for axis, value in values.items())
            fate = self._types(f"G10 L2 P{place} {words}")
            if fate == "done":
                for axis, value in values.items():
                    mind.names_the_number((system, axis), value)
                self._hangs_on_both(system, before, axes)
            self._doubts_about(fate, self._hanging_on(spots, before), before)
        elif kind == "G52":
            amounts = {axis: float(dice.choice([60, 30, -5, 0])) for axis in axes}
            words = " ".join(f"{'XYZ'[axis]}{amount:g}" for axis, amount in amounts.items())
            if not any(amounts.values()):
                self._takes_back(f"G52 {words}")
            else:
                fate = self._types(f"G52 {words}")
                if fate == "done":
                    mind.shifts_by(here, amounts)
                self._doubts_about_the_shift(fate, here, axes, before)
        elif kind == "back":
            self._takes_back(dice.choice(["G92.1", "G52 X0 Y0 Z0"]))
        elif kind == "turn":
            degrees = dice.choice([0.0, 15.0])
            fate = self._types(f"G10 L2 P{place} R{degrees:g}")
            if fate == "done":
                mind.turns(system, degrees)
            has_turned = (
                abs(self.now[rotation_number(system)] - before[rotation_number(system)]) > 0
            )
            if fate == "open" or (fate == "failed" and has_turned):
                mind.doubts |= {(system, 0), (system, 1)}
        else:
            axis, number = axes[0], origin_number(system, axes[0])
            known = self.memory.look(before, self.finished)
            unclear = known.unclear | known.unclear_shift
            is_doubtful = before.changed_from(known.points) - {SYSTEM} | unclear
            fate = self._types(f"G10 L2 P{system} {'XYZ'[axis]}[#{number}+60]")
            if fate == "done" and is_doubtful:
                mind.doubts |= {*self._hanging_on([(system, axis)], before)}
                mind.zeroed.add((system, axis))
            elif fate == "done":
                mind.names_the_number((system, axis), mind.origins[system][axis] + 60.0)
                self._hangs_on_both(system, before, [axis])
            self._doubts_about(fate, self._hanging_on([(system, axis)], before), before)
        if kind in {"L20", "L2", "computes"} and {(here, axis) for axis in AXES} <= mind.zeroed:
            mind.system = here

    def _is_turned(self, system: int, before: ZeroPoints) -> bool:
        return bool(self.mind.turned[system] or before[rotation_number(system)])

    def _hangs_on_both(self, system: int, before: ZeroPoints, named: Sequence[int]) -> None:
        """Gedreht hängen X und Y beide an jeder Zahl. Nennt er nur eine, ist beides unklar."""
        if self._is_turned(system, before) and len({0, 1} & {*named}) == 1:
            self.mind.doubts |= {(system, 0), (system, 1)}

    def _hanging_on(self, spots: Iterable[Spot], before: ZeroPoints) -> list[Spot]:
        """Nenne auch die andere Achse, wenn beide an einer Zahl hängen."""
        both = {
            (s, one) for s, a in spots if a != 2 and before[rotation_number(s)] for one in (0, 1)
        }
        return [*{*spots} | both]

    def _has_moved(self, spot: Spot, before: ZeroPoints) -> bool:
        """Melde, ob sich trotzdem etwas geändert hat, woran diese Null hängt."""
        system, axis = spot
        numbers = {origin_number(system, one) for _, one in self._hanging_on([spot], before)}
        return bool(self.now.changed_from(before) & {*numbers, SHIFTS[axis]})

    def _doubts_about(self, fate: Fate, spots: Iterable[Spot], before: ZeroPoints) -> None:
        for spot in spots:
            if fate == "open" or (fate == "failed" and self._has_moved(spot, before)):
                self.mind.doubts.add(spot)

    def _doubts_about_the_shift(
        self, fate: Fate, here: int, axes: Iterable[int], before: ZeroPoints
    ) -> None:
        for axis in axes:
            has_moved = SHIFTS[axis] in self.now.changed_from(before)
            if fate == "open" or (fate == "failed" and has_moved):
                self.mind.shift_doubts |= {(here, axis), *self.mind.counts_on_a_shift(axis)}

    def switches_off(self) -> None:
        """Schalte den Rechner aus und wieder ein. Was er kennt, steht auf der Platte."""
        self.memory.follow(self.now, self.finished)
        known = self.memory.known
        assert known is not None
        self.memory = ZeroPointMemory()
        self.memory.recall(Known.from_text(known.as_text()))
        self.mind.zeroed.clear()
        self.mind.before_measuring = None
        assert self.memory.look(self.now, self.finished).as_text() == known.as_text()
        self.log.append("startet neu")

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
        if act != Act(act.system) and (
            fate in {"done", "open"} or self.now.changed_from(before) - {SYSTEM}
        ):
            self.mind.before_measuring = None  # Nach G92 setzt der Aufrufer es wieder.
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

    def _thinks_it_is_here(
        self,
        spots: Iterable[Spot],
        before: ZeroPoints,
        *,
        foreign: Collection[int],
        with_g92: bool = False,
    ) -> None:
        """``foreign`` sind die Achsen, in denen dabei eine fremde Verschiebung galt."""
        for spot in spots:
            system, axis = spot
            turned = abs(before[rotation_number(system)] - self.mind.turned[system]) > 1e-3
            if (turned and axis != 2) or (axis in foreign and before[SHIFTS[axis]]):
                self.mind.zeroes_somewhere(spot)
                if with_g92:
                    self.mind.shift_doubts.discard(spot)  # Dass eine gilt, weiß er jetzt.
            else:
                self.mind.zeroes_here(spot, self.tool, self.now[SHIFTS[axis]], with_g92=with_g92)
        if {(self.now.system, one) for one in AXES} <= self.mind.zeroed:
            self.mind.system = self.now.system

    # ---- Programme ---------------------------------------------------------------------------

    def leaves_something(self) -> None:
        """Ein Programm läuft und verstellt etwas. Manchmal scheitert schon der Start daran."""
        lines = self.dice.choices(LEFT_BY_PROGRAMS, k=self.dice.randint(1, 3))
        if self.dice.random() < 0.2:
            self._wants_to_start()  # Geprüft hat er es vorher.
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

    def _says_where_zero_was(self, text: str, uses: Sequence[SystemUse], story: str) -> None:
        """# SAFETY: Vielleicht hat er mit G92 nur gemessen. Dann denkt er an die Stelle von davor,
        und der Abstand zu der von G92 sagt ihm nichts (B-158)."""
        for use in uses:
            system, name = use.system, f"G{53 + use.system}"
            is_named = f"Für {name} galt zuletzt" in text or f"Dasselbe gilt für {name}" in text
            if self.now[rotation_number(system)] or not is_named:
                continue
            away = _distances_in(text, name)
            then = {a: p for (s, a), p in self.mind.before_g92.items() if s == system and a in away}
            told = _gaps_since_g92(text, name)
            if math.inf in then.values():
                continue
            # Entweder zählt, was am Anfang gilt, oder was gilt, sobald es sie zurückgenommen hat.
            at_first = use.shift_from([self.now[number] for number in SHIFTS])
            later = [0.0 if a in use.changing_shift else at_first[a] for a in AXES]
            right = []
            for shift in (at_first, (later[0], later[1], later[2])):
                place = replace(self.now.offsets(system), g92=shift).zero_point
                gaps = {axis: place[axis] - p for axis, p in then.items()}
                is_off = any(abs(gap) > 1e-3 for gap in gaps.values() if not math.isnan(gap))
                # Liegt eine woanders, nennt er nur die, die woanders liegen.
                right.append(
                    {a: gap for a, gap in gaps.items() if not (is_off and abs(gap) <= 1e-3)}
                )
            is_right = any(told == pytest.approx(gaps, abs=2e-3, nan_ok=True) for gaps in right)
            assert is_right, f"{text}\n{told} statt {right}\n{story}"

    def _advice_helps(self, program: Program, known: Known, story: str) -> None:
        """Wer dem Rat folgt, muss die Fragen los sein, spätestens nach dem zweiten Mal."""
        advised = Advised(program, self.now, known)
        texts = " ".join(advised.asked()) if self.now.system == known.points.system else ""
        for again in re.findall(r"in MDI G21 (G52 .*?) eingeben", texts):
            shifted = Advised(program, self.now, known)
            shifted.types(again)
            left = [text for text in shifted.asked() if text.startswith(("Für", "Alles", "Ob für"))]
            assert not left, f"„{again}“ hilft nicht, danach: {left}\n{story}"
        for _ in range(2):
            advised.follows(" ".join(advised.asked()))
        left = advised.asked()
        assert not left, f"{advised.did} hilft nicht, danach: {left}\n{story}"

    def starts(self) -> bool:
        """Prüfe ein Programm und starte es. Zurück kommt, ob es lief."""
        dice, now = self.dice, self.now
        program = _some_program(dice, max_parts=dice.choice([1, 1, 3]))
        axes = program.axes
        known, uses = self._wants_to_start(), program.uses(now)
        asked = _check(program, now, known)
        must, may = self.mind.expects(program, now)
        story = "\n".join([*self.log, f"startet {program}"])
        assert asked or not must, f"Niemand fragt, und er kann es nicht wissen:\n{story}"
        questions = [explain(one, now, known, uses, is_guess=False) for one in asked]
        assert not asked or may, f"{questions} ist unnötig:\n{story}"
        for question in questions:
            assert not re.search(r"  |: \.|um \(|gilt \.", question), question
        self._says_where_zero_was(" ".join(questions), uses, story)
        self._advice_helps(program, known, story)
        if asked and dice.random() < 0.4:
            return False  # Er bricht ab.
        numbers = [number for one in asked for number in one.numbers]
        self.memory.program_begins()
        self.memory.confirm(known.confirming(now, numbers, uses))
        self.mind.zeroed.clear()
        self.mind.learns(list(zip(asked, questions, strict=True)), now, axes, uses)
        self.now = program.stages(now)[-1].with_system(1)
        self.log.append(f"fährt {program}" + (f", bestätigt {questions}" if questions else ""))
        return True


def _check(program: Program, now: ZeroPoints, known: Known) -> list[Leftover]:
    """Prüfe wie der Service. Den Vergleich der Wege macht dort die Vorschau."""
    found = leftovers(now, known)
    if not found or program.goes_the_same_way(known.believed, now):
        return []
    matters = [one for one in found if not program.goes_the_same_way(one.put_right, now)]
    return matters or list(found)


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
        if "G92.1" in questions:
            self.types("G92.1")
        for line in sorted({*re.findall(r"G10 L2 P\d R0", questions)}):
            self.types(line)
        if "setzen" in questions:
            for use in self.program.uses(self.now):
                self.types(f"G{53 + use.system}")
                for axis in AXES:
                    self.zeroes(axis)


def test_the_preview_sees_the_same_systems() -> None:
    """# SAFETY: Darauf baut hier alles. Die Vorschau hielt schon einen Wechsel nach G55 für eine
    eigene Verschiebung, das Modell nicht. Deshalb fiel ihm nicht auf, dass nach einer Bestätigung
    niemand mehr nach der seinen fragte (B-157). Der echte Interpreter tut es in
    ``test_checked_path.py``."""
    for program, now in random_programs(seed=1, number=300):
        text = "\n".join(program.lines)
        start = StartState(offsets=now.offsets())
        recorder = make_recorder(text=ProgramText(text.encode()), start=start)
        system = now.system
        for number, line in enumerate(program.lines, start=1):
            begin_line(recorder, number)
            if line.startswith("G0"):
                recorder.straight_traverse(*inches(*(float(number),) * 3), *(0.0,) * 6)
            elif line.startswith("G52"):
                recorder.set_g92_offset(*(0.0,) * 9)
            elif int(line[1:]) - 53 != system:
                system = int(line[1:]) - 53
                choose_system(recorder, system)
        seen = recorder.finish().systems
        assert tuple(replace(use, line=1) for use in seen) == program.uses(now), text


@pytest.mark.parametrize("seed", range(4))
def test_the_dialog_asks_whenever_a_program_goes_elsewhere_and_only_then(seed: int) -> None:
    dice = random.Random(seed)
    for _ in range(SEQUENCES):
        day = Day(dice)
        for _ in range(dice.randint(3, 14)):
            day.goes_on()
