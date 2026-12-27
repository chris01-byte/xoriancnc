"""Das Gedächtnis der Nullpunkte gegen ein Modell dessen, was der Bediener glauben kann (ADR-0037).

Einzelne Abläufe stehen in ``test_zero_points.py``. Zwölf Gegenprüfungen fanden aber jedes Mal
weitere, an die niemand gedacht hatte. Deshalb würfelt dieser Test: Jemand nullt mit Knöpfen, tippt
Zeilen, wählt Systeme, startet neu und fährt Programme, die selbst nullen oder etwas verstellt
stehen lassen. Manches davon lehnt LinuxCNC ab, manches scheitert, stoppt jemand, oder die Antwort
bleibt aus.

SAFETY: The one who works here is many people at once (:class:`Idea`). They type the same lines and
think something else of them, as it is with other controls. If a program starts without a question,
zero has to lie where every one of them expects it. And so that the dialog does not ask all the
time, it asks only for a reason that :class:`Seen` keeps on its own. What it says has to be true,
and whoever follows its advice has to get there without the same question once more.

Ohne LinuxCNC. Wie es rechnet, steht in :func:`_carry_out` und ist am echten gemessen.
"""

from __future__ import annotations

import random
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import product
from typing import Final, Literal, NamedTuple

import pytest

from core.machine.offsets import Offsets, Vector
from core.preview.job import StartState
from core.preview.program_text import ProgramText, may_shift
from core.typed_line import act_of
from core.zero_points import (
    SHIFTS,
    SUSPENDED_SHIFTS,
    SYSTEM,
    Act,
    Confirmed,
    Known,
    LastingShift,
    SystemUse,
    ZeroPointMemory,
    ZeroPoints,
    numbers_of,
    origin_number,
    rotation_number,
)
from core.zero_questions import (
    Leftover,
    Scene,
    explain,
    leftovers,
    no_start_with_shift,
    that_matter,
)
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
OWN_ZEROS = ("G92 X0 Y0 Z0", "G92 X0 Y0 Z0", "G92 X0 Y0", "G92 Z0")
"""So nullt eines selbst, dort, wo das Werkzeug gerade steht."""
COPIES = ("G52 X60", "G52 Y30 Z-3")
"""So fräst eines ein zweites Teil, oder es bereitet das nächste darauf vor."""
AFTERWARDS = (*COPIES, "G92.1", "G52 X0 Y0 Z0")
"""Das tut eines noch nach seiner letzten Fahrt."""
ONLY_SHIFTS = (*AFTERWARDS, "G92 X0 Y0 Z0", "G92 Z0")
"""Und das eine Datei, in der sonst nichts steht."""

Spot = tuple[int, int]
"""Ein Nullpunktsystem und darin eine Achse, in einem gedrehten die gedrehte."""
SPOTS: Final = tuple(product(SYSTEMS, AXES))
Fate = Literal["done", "refused", "failed", "open"]
"""Was aus einem Kommando wurde. ``open``: Jemand hat es gestoppt, oder die Antwort blieb aus."""


def _turned(place: Sequence[float], degrees: float) -> Vector:
    x, y, z = place
    return Offsets(rotation_deg=degrees, g92=(x, y, z)).zero_point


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


def _value(text: str, now: ZeroPoints) -> float:
    if not text.startswith("["):
        return float(text)
    number, amount = text.strip("[]#").split("+")
    return now[int(number)] + float(amount)


# ---- Das Programm --------------------------------------------------------------------------------


Kind = Literal["cuts", "approaches", "passes"]
"""``cuts``: im Vorschub unter seine Null. ``approaches``: im Vorschub, aber nur bis über das Teil.
``passes``: im Eilgang, etwa nach oben."""


class Part(NamedTuple):
    """Ein Abschnitt eines Programms."""

    system: int
    """Dieses wählt es dafür, 0: keines, es bleibt bei dem, das gilt."""
    change: str
    """Mit diesem Satz ändert es zuerst die Verschiebung. Leer: gar nicht."""
    kind: Kind


class Stage(NamedTuple):
    """Was in einem Abschnitt gilt."""

    zero: ZeroPoints
    own: frozenset[int]
    """Diese Achsen hat das Programm selbst genullt. Für sie zählt kein Nullpunkt."""
    stood_at: Vector
    """Dort stand das Werkzeug, bevor der Abschnitt losfuhr."""


@dataclass(frozen=True)
class Program:
    """Ein Programm, so weit es hier zählt: Wo arbeitet es, und was macht es mit der
    Verschiebung?"""

    parts: tuple[Part, ...]
    axes: tuple[int, ...]
    end: str = ""
    """Das tut es noch, wenn es nicht mehr fährt."""
    tool: Vector = NO_SHIFT
    """Hier steht das Werkzeug beim Start."""

    def walk(self, now: ZeroPoints) -> list[Stage]:
        """Nenne für jeden Abschnitt, was in ihm gilt. Ein letzter ohne Fahrt gehört zu ``end``."""
        own, suspended, tool, stages = frozenset[int](), frozenset[int](), self.tool, []
        for number, part in enumerate((*self.parts, Part(0, self.end, "passes")), start=1):
            before, now = now, now.with_system(part.system or now.system)
            if now.system != before.system:
                own = suspended = frozenset()  # Dieselbe Verschiebung führt jetzt woandershin.
            code, named = part.change.split(" ")[0], _named_in(part.change)
            now = _carry_out(part.change, now, tool) if part.change else now
            if code == "G92.3" and _has_moved(now.shift, before.shift):
                own = suspended
            suspended = own if code == "G92.2" else suspended
            own = {"G92": own | named, "G52": own - named}.get(code, own)
            own = frozenset() if code in {"G92.1", "G92.2"} else own
            stages.append(Stage(now, own, tool))
            tool = _goes_to(now, tool, self._last_place(number, part.kind))
        return stages

    def stages(self, now: ZeroPoints) -> list[ZeroPoints]:
        """Nenne für jeden Abschnitt, in dem es fährt, was in ihm gilt."""
        return [stage.zero for stage in self.walk(now)[:-1]]

    def after(self, now: ZeroPoints) -> ZeroPoints:
        """Nenne, was gilt, wenn es zu seinem Ende gelaufen ist. Danach wählt M2 nur noch G54."""
        return self.walk(now)[-1].zero

    def lasting_shift(self, now: ZeroPoints) -> LastingShift | None:
        """Nenne die Verschiebung, mit der danach vielleicht noch jemand rechnet."""
        cuts, zeroed, own_zero = True, set[int](), NO_SHIFT
        before = now
        for part, stage in zip((*self.parts, None), self.walk(now), strict=True):
            change = part.change if part else self.end
            has_moved = _has_moved(stage.zero.shift, before.shift)
            if change and (has_moved or not change.startswith("G92.3")):
                cuts = False
            if change.startswith("G92 "):
                zeroed, own_zero = zeroed | _named_in(change), stage.zero.shift
            cuts = cuts or (part is not None and part.kind != "passes")
            before = stage.zero
        if not cuts and _has_moved(before.shift, NO_SHIFT):
            return LastingShift(shift=before.shift)  # Damit fräst es nicht mehr selbst.
        return LastingShift(tuple(sorted(zeroed)), own_zero) if zeroed else None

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
        choices, has_chosen, zeroed = dict[int, bool](), False, set[int]()
        # Je System die Achsen, die es dort fährt, im Vorschub fährt und bis unter die Null fährt.
        axes, feeds, at_zero = (dict[int, set[int]]() for _ in range(3))
        deeper = set[int]()
        for part, stage in zip(self.parts, self.walk(now), strict=False):
            has_chosen, system = has_chosen or part.system != 0, stage.zero.system
            zeroed |= _named_in(part.change) if part.change.startswith("G92 ") else set()
            counts = {*self.axes} - stage.own
            if not counts:
                continue  # Hier hängt nichts an einem Nullpunkt.
            choices.setdefault(system, has_chosen)
            axes.setdefault(system, set()).update(counts)
            if part.kind != "passes":
                feeds.setdefault(system, set()).update(counts)
                deeper |= {system} if 2 in counts else set()
            if part.kind == "cuts" and 2 in counts:
                at_zero.setdefault(system, set()).update(counts)
        # Ohne Z kommt es nirgends tiefer. Dann zählt jede Fahrt im Vorschub, außer es hat selbst
        # genullt und fräst wohl dort.
        others = {s: some - zeroed for s, some in feeds.items() if s in deeper or not deeper}
        cut = {s: some for s, some in (at_zero or others).items() if some}
        return tuple(
            SystemUse(
                system,
                1,
                is_chosen,
                (*sorted(axes[system]),),
                cuts=system in cut,
                not_cut=(*sorted(axes[system] - cut[system]),) if system in cut else (),
            )
            for system, is_chosen in choices.items()
        )

    def spots(self, now: ZeroPoints) -> set[Spot]:
        return {(use.system, axis) for use in self.uses(now) for axis in use.axes}

    def _last_place(self, number: int, kind: Kind) -> dict[int, float]:
        """Dort steht es am Ende eines Abschnitts, nach seinen eigenen Koordinaten."""
        if number > len(self.parts):
            return {}
        sideways = float(number) if kind == "passes" else number + 0.5
        height = {"cuts": -40.0 * number, "approaches": 9.5 - number, "passes": 99.0 - number}
        return {axis: height[kind] if axis == 2 else sideways for axis in self.axes}

    @property
    def lines(self) -> list[str]:
        """So steht es in der Datei."""

        def to(places: Mapping[int, float]) -> str:
            return " ".join(f"{'XYZ'[axis]}{value:g}" for axis, value in places.items())

        lines = []
        for number, (system, change, kind) in enumerate(self.parts, start=1):
            lines += [_name(system)] if system else []
            lines += [change] if change else []
            ends = self._last_place(number, kind)
            above = {"cuts": 1.0 - 40 * number, "approaches": 90.0 - number, "passes": ends.get(2)}
            begins = {axis: above[kind] if axis == 2 else float(number) for axis in self.axes}
            lines += [f"G0 {to(begins)}"]
            lines += [f"G1 F900 {to(ends)}"] if kind != "passes" else []
        return [*lines, *([self.end] if self.end else [])]


def _goes_to(now: ZeroPoints, tool: Vector, places: Mapping[int, float]) -> Vector:
    """Fahre nur diese Achsen, auf diese Koordinaten."""
    offsets = now.offsets()
    x, y, z = (places.get(axis, here) for axis, here in enumerate(offsets.work_position(tool)))
    shift = offsets.g92
    return replace(offsets, g92=(x + shift[0], y + shift[1], z + shift[2])).zero_point


def random_programs(seed: int, number: int) -> list[tuple[Program, ZeroPoints]]:
    """Würfle Programme aus, und was beim Start jeweils gilt."""
    dice, amounts = random.Random(seed), (60.0, 30.0, 4.0)
    origins = {origin_number(s, a): ORIGINS[s][a] for s in SYSTEMS for a in AXES}
    found = []
    for _ in range(number):
        numbers = dice.choice([(), SHIFTS, SUSPENDED_SHIFTS])
        shift = dict(zip(numbers, amounts, strict=False))
        start = ZeroPoints({**origins, **shift, SYSTEM: float(dice.choice(SYSTEMS))})
        found.append((_some_program(dice, max_parts=4), start))
    return found


def _some_program(dice: random.Random, max_parts: int, tool: Vector = NO_SHIFT) -> Program:
    if dice.random() < 0.07:
        return Program((), (0, 1, 2), dice.choice(ONLY_SHIFTS), tool)

    def some_part(*systems: int) -> Part:
        change = dice.choice(CHANGES) if dice.random() < 0.3 else ""
        change = dice.choice(COPIES) if dice.random() < 0.05 else change
        change = dice.choice(OWN_ZEROS) if dice.random() < 0.1 else change
        kinds: tuple[Kind, ...] = ("cuts", "approaches", "passes")
        return Part(dice.choice(systems), change, dice.choices(kinds, weights=[7, 1, 2])[0])

    parts = [some_part(0, *SYSTEMS)]
    parts += [some_part(*SYSTEMS) for _ in range(dice.randrange(max_parts))]
    axes, end = dice.choice([(0, 1, 2), (0, 1, 2), (0, 1), (2,), (0, 2)]), ""
    if dice.random() < 0.05:
        parts += [Part(0, dice.choice(COPIES), "passes")]
    if dice.random() < 0.15:
        end = dice.choice(AFTERWARDS)
    return Program(tuple(parts), axes, end, tool)


def _named_in(line: str) -> frozenset[int]:
    return frozenset("XYZ".index(axis) for axis in re.findall(r"([XYZ])-?\d", line))


def _has_moved(one: Vector, other: Vector) -> bool:
    return not all(map(_is_close, one, other))


# ---- Was jemand glauben kann ---------------------------------------------------------------------


Meaning = Literal["the system in force", "the one he works in", "every system"]
Quirk = Literal[
    "",
    "a new line replaces the old one",
    "it adds up",
    "G92.1 undoes only G92",
    "two shifts",
    "it still comes on top",
    "M30 ends it",
    "the power ends it",
    "G10 counts in steps",
    "P0 is for every system",
    "P1 is another register",
    "P1 is the one in force",
    "what a program zeroes stays",
]
"""Was an anderen Steuerungen so ist oder was sich jemand so vorstellt."""


class Idea:
    """So denkt jemand über getippte Zeilen. Ansehen kann man es ihm nicht."""

    def __init__(self, means: Meaning, quirk: Quirk = "") -> None:
        self.means = means
        """Dafür gibt er eine Verschiebung ein."""
        self.quirk = quirk
        self.base: dict[Spot, float] = {}
        """Hier liegt für ihn der Nullpunkt, entlang der Achse, so wie sie zuletzt gedreht war."""
        self.extra: dict[Spot, float] = dict.fromkeys(SPOTS, 0.0)
        """Und so viel kommt für ihn dazu."""
        self.by_g92: dict[Spot, float] = dict.fromkeys(SPOTS, 0.0)
        """Das ist sein Anteil von G92, wenn er zwei Verschiebungen kennt."""
        self.before_g92: dict[Spot, float] = dict.fromkeys(SPOTS, 0.0)
        self.suspended: dict[Spot, float] = dict.fromkeys(SPOTS, 0.0)

    def place(self, spot: Spot) -> float:
        """Hier erwartet er die Null."""
        two = self.by_g92[spot] if self.quirk == "two shifts" else 0.0
        return self.base[spot] + self.extra[spot] + two

    def sees(self, spot: Spot, place: float) -> None:
        """Er hat gesehen, wo die Null liegt."""
        self.base[spot], self.extra[spot] = place, 0.0
        self.by_g92[spot] = self.before_g92[spot] = self.suspended[spot] = 0.0

    def zeroes(self, spot: Spot, place: float, *, is_told: bool) -> None:
        """Er hat die Null mit dem Knopf hierher gelegt."""
        extra = 0.0 if is_told or self.quirk != "it still comes on top" else self.extra[spot]
        self.sees(spot, place)
        self.extra[spot] = extra

    def _meant(self, here: int, mine: int) -> tuple[int, ...]:
        systems = {"the system in force": (here,), "the one he works in": (mine,)}
        return systems.get(self.means, SYSTEMS)

    def sees_it_zero_itself(
        self, axes: Iterable[int], here: int, mine: int, tool: Mapping[Spot, float]
    ) -> None:
        """Ein Programm hat mit G92 genullt, wo das Werkzeug stand."""
        if self.quirk == "what a program zeroes stays":
            for spot in product(self._meant(here, mine), axes):
                self.sees(spot, tool[spot])

    def types(self, line: str, here: int, mine: int, tool: Mapping[Spot, float]) -> None:
        """Er denkt, diese Zeile sei jetzt ausgeführt. Es gilt ``here``, und er arbeitet in
        ``mine``. ``tool``: Dort steht das Werkzeug, in jedem System entlang der Achsen."""
        code, *words = line.split()
        named = {"XYZ".index(word[0]): word[1:] for word in words if word[0] in "XYZ"}
        if code == "G10":
            self._names_origins(words, named, here, tool)
            return
        for spot in product(self._meant(here, mine), AXES):
            self._shifts(code, spot, named, tool[spot])

    def _shifts(self, code: str, spot: Spot, named: Mapping[int, str], tool: float) -> None:
        has_two = self.quirk == "two shifts"
        if code == "G92":
            self.before_g92[spot] = self.extra[spot]
            if spot[1] in named:
                shifts = self.by_g92 if has_two else self.extra
                shifts[spot] += tool - self.place(spot)
        elif code == "G52":
            is_whole = self.quirk == "a new line replaces the old one"
            if spot[1] in named or is_whole:
                amount = float(named.get(spot[1], 0.0))
                is_more = self.quirk == "it adds up" and amount
                self.extra[spot] = amount + (self.extra[spot] if is_more else 0.0)
        elif code == "G92.1":
            if has_two:
                self.by_g92[spot] = 0.0
            elif self.quirk == "G92.1 undoes only G92":
                self.extra[spot] = self.before_g92[spot]
            else:
                self.extra[spot] = 0.0
        elif code == "G92.2":
            self.suspended[spot] = self.extra[spot] or self.suspended[spot]
            self.extra[spot] = 0.0
        elif code == "G92.3":
            self.extra[spot] = self.suspended[spot] or self.extra[spot]

    def _names_origins(
        self, words: Sequence[str], named: Mapping[int, str], here: int, tool: Mapping[Spot, float]
    ) -> None:
        place = int(words[1][1:])
        if place == 1 and self.quirk == "P1 is the one in force":
            place = here
        is_for_all = self.quirk == "P0 is for every system" and words[:2] == ["L2", "P0"]
        systems = SYSTEMS if is_for_all else (place or here,)
        for spot in product(systems, named):
            text = named[spot[1]]
            if words[0] == "L20":
                if self.quirk != "P1 is another register":
                    self.sees(spot, tool[spot])
            elif "#" in text:  # [#5221+60]
                self.base[spot] += float(text.strip("[]").split("+")[1])
            elif self.quirk == "G10 counts in steps" or len(systems) > 1:
                self.base[spot] += float(text)
            else:
                self.base[spot] = float(text)


def _ideas() -> list[Idea]:
    quirks: tuple[Quirk, ...] = Quirk.__args__  # type: ignore[attr-defined]
    meanings: tuple[Meaning, ...] = Meaning.__args__  # type: ignore[attr-defined]
    return [Idea(means, quirk) for means, quirk in product(meanings, quirks)]


Reason = Literal["shift", "typed", "read", "unclear"]
Question = tuple[Leftover, str]
"""Eine Frage im Startdialog, und wie sie dort steht."""


@dataclass
class Seen:
    """Was er zuletzt gesehen hat, und weshalb der Dialog danach fragen darf. Das führt dieses
    Modell selbst mit, ohne den Service."""

    origins: dict[int, Vector]
    turned: dict[int, float] = field(default_factory=lambda: dict.fromkeys(SYSTEMS, 0.0))
    since: dict[Spot, set[Reason]] = field(default_factory=lambda: {spot: set() for spot in SPOTS})
    shifts: dict[int, list[Vector]] = field(default_factory=lambda: {s: [] for s in SYSTEMS})
    """Um diese Verschiebungen ging es seither in getippten Zeilen, die letzte zuerst."""
    systems: set[int] = field(default_factory=lambda: {1})
    """Mit einem von diesen rechnet er, wenn ein Programm keines wählt. Mehrere sind es, wenn beim
    Wählen eine Fehlermeldung kam oder jemand es gestoppt hat."""
    zeroed: set[Spot] = field(default_factory=set)
    """Hier hat er seit dem letzten Start den Knopf gedrückt."""
    told: ZeroPoints | None = None
    """Bei diesem Stand hat ihm der Dialog zuletzt etwas über Verschiebungen gesagt."""

    def along(self, place: Sequence[float], spot: Spot) -> float:
        return _turned(place, -self.turned[spot[0]])[spot[1]]

    def is_moved(self, spot: Spot, now: ZeroPoints) -> bool:
        """Melde, ob der Nullpunkt anders liegt, als er ihn gesehen hat."""
        system, axis = spot
        if axis != 2 and not _is_close(now[rotation_number(system)], self.turned[system]):
            return True
        mine = self.along(self.origins[system], spot)
        return not _is_close(self.along(_values(now, numbers_of(system)[:3]), spot), mine)

    def asks_for(self, spots: Iterable[Spot], now: ZeroPoints) -> set[Spot]:
        """Hier hat der Dialog einen Grund zu fragen."""
        return {spot for spot in spots if self.since[spot] or self.is_moved(spot, now)}

    def forgets_shifts(self) -> None:
        """Wo keine Frage nach Verschiebungen mehr offen ist, zählen auch die alten nicht mehr."""
        for system in SYSTEMS:
            if not any("shift" in self.since[system, axis] for axis in AXES):
                self.shifts[system] = []

    def hanging_on(self, spot: Spot, now: ZeroPoints) -> set[Spot]:
        """Nenne auch die andere Achse, wenn beide an einer Zahl hängen."""
        system, axis = spot
        is_turned = now[rotation_number(system)] or self.turned[system]
        return {(system, 0), (system, 1)} if axis != 2 and is_turned else {spot}


# ---- Ein Tag an der Maschine ---------------------------------------------------------------------


class Day:
    """Ein Tag an der Maschine, aus Würfen."""

    def __init__(self, dice: random.Random) -> None:
        self.dice = dice
        self.now = ZeroPoints({origin_number(s, a): ORIGINS[s][a] for s in SYSTEMS for a in AXES})
        self.finished: str | None = None
        self.memory, self.ideas, self.seen = ZeroPointMemory(), _ideas(), Seen(dict(ORIGINS))
        for idea in self.ideas:
            idea.base = {spot: ORIGINS[spot[0]][spot[1]] for spot in SPOTS}
        let_him_know(self.memory, Known(self.now))
        self.tool: Vector = (120.0, 110.0, -30.0)
        self.log: list[str] = []

    def goes_on(self) -> None:
        doings = [self.types, self.shifts, self.zeroes, self.starts, self.moves, self.chooses]
        others = [
            self.starts_blindly,
            self.leaves_something,
            self.switches_off,
            self.loses_the_note,
        ]
        weights = [2, 3, 3, 3, 1, 1, 0.3, 1.5, 0.5, 0.1]
        self.dice.choices(doings + others, weights=weights)[0]()

    # ---- Was der Bediener tut ----------------------------------------------------------------

    def moves(self) -> None:
        """Fahre irgendwohin, auf die angezeigte Null oder auf eine, die er meint."""
        dice, here = self.dice, self.now.system
        thought = [dice.choice(self.ideas).place((here, axis)) for axis in AXES]
        anywhere = (dice.randint(80, 220), dice.randint(60, 140), -dice.randint(0, 60))
        places = [anywhere, self.now.zero_of(here), _turned(thought, self.seen.turned[here])]
        x, y, z = dice.choice(places)
        self.tool = (float(x), float(y), float(z))

    def zeroes(self) -> None:
        """Drücke „auf 0 setzen“, für eine Achse oder für alle."""
        self.moves()
        for axis in self.dice.choice([(0,), (1,), (2,), (0, 1, 2), (0, 1, 2)]):
            self._zeroes(axis)

    def _zeroes(self, axis: int) -> None:
        before, seen, spot = self.now, self.seen, (self.now.system, axis)
        is_told = seen.told is not None
        act = Act(spot[0], places=frozenset({origin_number(*spot)}))
        lines = [f"G10 L20 P{spot[0]} {'XYZ'[axis]}0"]
        if before[SHIFTS[axis]]:
            lines.insert(0, f"G52 {'XYZ'[axis]}0")
        fate = self._sets(act, lines, f"nullt {'XYZ'[axis]} in {_name(spot[0])}")
        is_foreign = axis != 2 and not _is_close(
            before[rotation_number(spot[0])], seen.turned[spot[0]]
        )
        if fate == "done" and is_told:
            seen.since[spot].discard("shift")
            seen.forgets_shifts()
        if fate == "done" and not is_foreign:
            seen.since[spot] &= {"shift"}
            along = [seen.along(seen.origins[spot[0]], (spot[0], each)) for each in AXES]
            along[axis] = seen.along(self.tool, spot)
            seen.origins[spot[0]] = _turned(along, seen.turned[spot[0]])
            for idea in self.ideas:
                idea.zeroes(spot, along[axis], is_told=is_told)
        elif fate in {"done", "open"} or (fate == "failed" and self.now.changed_from(before)):
            seen.since[spot].add("unclear")
        if fate == "done":
            seen.zeroed.add(spot)
            if {(spot[0], each) for each in AXES} <= seen.zeroed:
                seen.systems = {spot[0]}

    def chooses(self) -> None:
        system, before = self.dice.choice(SYSTEMS), self.now
        fate = self._types(_name(system))
        if fate == "done":
            self.seen.systems = {system}
        elif fate == "open" or (fate == "failed" and self.now.changed_from(before)):
            self.seen.systems |= {system}

    def types(self) -> None:
        """Gib eine Zeile ein, die Nullpunkte setzt."""
        dice, before = self.dice, self.now
        place = dice.choice([0, *SYSTEMS])
        system = place or before.system
        axes = dice.sample(AXES, dice.choice([1, 1, 2, 3]))
        kind = dice.choice(["L20", "L2", "L2", "the same", "turn", "computes"])
        mode = dice.choice(["", "G91 "])
        if kind == "turn":
            line = f"G10 L2 P{place} R{dice.choice([0, 15])}"
        elif kind == "L20":
            line = f"G10 L20 P{place} " + " ".join(f"{'XYZ'[axis]}0" for axis in axes)
        elif kind == "computes":
            number = origin_number(system, axes[0])
            line = f"G10 L2 P{system} {'XYZ'[axes[0]]}[#{number}+60]"
        else:
            values = {
                axis: before[origin_number(system, axis)]
                if kind == "the same"
                else dice.choice([-0.2, dice.randint(90, 180) * (-0.2 if axis == 2 else 1)])
                for axis in axes
            }
            words = " ".join(f"{'XYZ'[axis]}{value:.6f}" for axis, value in values.items())
            line = f"G10 L2 P{place} {words}"
        fate = self._types(line, mode)
        if fate in {"done", "open"} or (fate == "failed" and self.now.changed_from(before)):
            # „L2 P0“ ist an anderen Steuerungen der Versatz für alle Systeme, und manche schreiben
            # immer „P1“ und meinen das, das gilt.
            systems = SYSTEMS if "L2 P0" in line else {system, before.system}
            named = {"turn": [0, 1], "computes": axes[:1]}.get(kind, axes)
            for spot in product(systems, named):
                for each in self.seen.hanging_on(spot, self.now):
                    self.seen.since[each].add("typed")
            for axis in axes if kind == "L20" else ():
                # Genullt unter einer Verschiebung, liegt die Null daneben, sobald sie weg ist.
                together = {0, 1} if axis != 2 and self.now[rotation_number(system)] else {axis}
                if any(before.shift[each] for each in together):
                    self.seen.since[system, axis].add("unclear")

    def shifts(self) -> None:
        """Gib eine Verschiebung ein oder nimm sie zurück, für ein zweites Teil oder zum Messen."""
        dice = self.dice
        axes = dice.sample(AXES, dice.choice([1, 1, 1, 2, 3]))
        amounts = " ".join(f"{'XYZ'[axis]}{dice.choice([60, 30, -5, 0])}" for axis in axes)
        here = " ".join(f"{'XYZ'[axis]}0" for axis in axes)
        lines = [f"G52 {amounts}", f"G52 {amounts}", f"G92 {here}", "G92.1", "G92.1"]
        lines += ["G52 X0 Y0 Z0", "G92.2", "G92.3"]
        self._shifts(dice.choice(lines))

    def _shifts(self, line: str) -> None:
        before, seen = self.now, self.seen
        sets = (
            line.startswith("G92 ")
            or line == "G92.3"
            or bool(re.search(r"G52.*[XYZ]-?[1-9]", line))
        )
        is_told = seen.told is not None and not _differ(seen.told, before)
        fate = self._types(line)
        if fate == "refused" or (fate == "failed" and not self.now.changed_from(before)):
            seen.told = None if sets else seen.told
            return
        is_undone = is_told and not self.now.is_shifted
        if sets or (before.is_shifted and not is_undone):
            now = self.now
            shifts = [now.shift, now.suspended_shift, before.shift, before.suspended_shift]
            for spot in SPOTS:
                seen.since[spot].add("shift")
            for system in SYSTEMS:
                seen.shifts[system] = [
                    *(shift for shift in shifts if not _is_in(shift, [NO_SHIFT])),
                    *seen.shifts[system],
                ]
        seen.told = None if sets else seen.told

    def loses_the_note(self) -> None:
        """Ein Update merkt sich etwas Neues, und die alte Notiz zählt nicht mehr."""
        self.memory = ZeroPointMemory()
        self.memory.recall(None)
        origins = {}
        for system in SYSTEMS:
            x, y, z = _values(self.now, numbers_of(system)[:3])
            origins[system] = (x, y, z)
        self.seen = Seen(origins)
        for spot in SPOTS:
            self.seen.since[spot] |= {"unclear", "shift"}
        self.log.append("bekommt ein Update, und die Notiz ist weg")

    def switches_off(self) -> None:
        """Schalte den Rechner aus und wieder ein. Was er kennt, steht auf der Platte."""
        self.memory.follow(self.now, self.finished)
        known = self.memory.known
        assert known is not None
        self.memory = ZeroPointMemory()
        self.memory.recall(Known.from_text(known.as_text()))
        self.seen.zeroed.clear()
        self.seen.told = None
        for idea in self.ideas:
            if idea.quirk == "the power ends it":
                idea.extra = dict.fromkeys(SPOTS, 0.0)
        assert self.memory.look(self.now, self.finished).as_text() == known.as_text()
        self.log.append("startet neu")

    # ---- Was LinuxCNC daraus macht -----------------------------------------------------------

    def _types(self, line: str, mode: str = "") -> Fate:
        """Gib sie ein. Wurde nichts daraus, sagt es ihm eine Meldung. Bricht jemand sie ab, glaubt
        er das eine oder das andere."""
        here, mine = self.now.system, self.dice.choice(sorted(self.seen.systems))
        tool = {spot: self.seen.along(self.tool, spot) for spot in SPOTS}
        act = act_of(mode + line, self.now)
        fate = self._sets(act, [line], f"tippt {mode}{line}", is_typed=True)
        if fate == "done" or (fate == "open" and self.dice.random() < 0.5):
            for idea in self.ideas if line.startswith(("G10", "G52", "G92")) else ():
                if idea.quirk != "G10 counts in steps" or mode or not line.startswith("G10"):
                    idea.types(line, here, mine, tool)
        return fate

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
        """Jemand drückt im zweiten Fenster etwas, und LinuxCNC ist beschäftigt und lehnt es ab."""
        if self.dice.random() < 0.2:
            if self.dice.random() < 0.3:
                self._sends_a_start()
            else:
                line = self.dice.choice(["G54", "G92.1", "G10 L2 P1 X1"])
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
        self.seen.told = None

    def starts(self) -> bool:
        """Prüfe ein Programm und starte es. Zurück kommt, ob es lief."""
        dice, now = self.dice, self.now
        program = self._some_program(dice.choice([1, 1, 3]))
        story = "\n".join([*self.log, f"startet {program}"])
        known, uses = self.memory.look(now, self.finished), program.uses(now)
        try:
            is_blocked, asked = _check(program, now, known)
            assert is_blocked is not program.goes_the_same_way(now, now.without_shift)
            if is_blocked or now.shift != NO_SHIFT:
                self._is_told()
            if is_blocked:
                self._follows_the_block(no_start_with_shift(now), program)
                return False
            scene = Scene(now, known, uses, is_only_question=len(asked) == 1)
            questions = [(one, explain(one, scene)) for one in asked]
            self._reads(program, questions)
            self._nobody_is_surprised(program, asked)
            _the_advice_helps(program, now, known, questions, dice)
        except AssertionError as error:
            raise AssertionError(f"{error}\n\nDavor:\n{story}") from error
        if any(one.code == "shift_changed" for one in asked):
            self._is_told()
        if asked and dice.random() < 0.4:
            self.log.append(f"bricht ab: {[text for _, text in questions]}")
            return False
        numbers = frozenset(number for one in asked for number in one.numbers)
        lasting = program.lasting_shift(now)
        started = Confirmed(
            known.confirming(now, numbers, uses).after_shift(lasting),
            known.having_read(now, numbers).after_shift(lasting),
        )
        stops = dice.random() < 0.25
        self._learns(program, asked, uses, stops=stops)
        self._hears_of(program, lasting, stops=stops)
        self._runs(program, started, f"bestätigt {[text for _, text in questions]}", stops=stops)
        return True

    def _some_program(self, max_parts: int) -> Program:
        """Würfle eines aus. Was es verschiebt, nimmt es zurück, bevor es in einem anderen System
        fährt. Sonst führe es dort an Stellen, die niemand meint."""
        while True:
            program = _some_program(self.dice, max_parts, self.tool)
            system, is_shifted, has_shifted = 0, False, False
            for part in program.parts:
                is_shifted = is_shifted and part.change not in {"G92.1", "G92.2", "G52 X0 Y0 Z0"}
                goes_astray = is_shifted and part.system not in {0, system}
                if goes_astray or (has_shifted and part.change == "G92.3"):
                    break
                if part.change in {*OWN_ZEROS, *COPIES}:
                    is_shifted = has_shifted = True
                system = part.system or system
            else:
                return program

    def _hears_of(self, program: Program, lasting: LastingShift | None, *, stops: bool) -> None:
        """Das Programm nullt selbst oder verschiebt für das nächste. Was er davon hält, ist seine
        Sache. Stoppt er es, war es vielleicht noch nicht so weit."""
        seen, mine = self.seen, self.dice.choice(sorted(self.seen.systems))
        parts = (*program.parts, Part(0, program.end, "passes"))
        for number, (part, stage) in enumerate(zip(parts, program.walk(self.now), strict=True)):
            tool = {spot: seen.along(stage.stood_at, spot) for spot in SPOTS}
            here = stage.zero.system
            is_last = number == len(program.parts) - (0 if program.end else 1)
            if part.change.startswith("G92 ") and (not stops or self.dice.random() < 0.5):
                for idea in self.ideas:
                    idea.sees_it_zero_itself(_named_in(part.change), here, mine, tool)
            # Damit fräst es nicht mehr. Dann meint er es wohl für das nächste.
            if part.change and part.kind == "passes" and is_last and not stops:
                for idea in self.ideas:
                    idea.types(part.change, here, mine, tool)
        if lasting is None:
            return
        for spot in product(SYSTEMS, lasting.axes):
            seen.since[spot].add("shift")
        for system in SYSTEMS if _has_moved(lasting.shift or NO_SHIFT, NO_SHIFT) else ():
            seen.shifts[system] = [*filter(None, [lasting.shift]), *seen.shifts[system]]

    def _is_told(self) -> None:
        self.seen.told = self.now
        self.memory.tells_about_shifts(self.now)

    def _follows_the_block(self, text: str, program: Program) -> None:
        """Der Satz nennt genau, was gilt. Danach tippt er vielleicht „G92.1“."""
        said = re.search(r"Verschiebung um (.*? mm) (?:\(G52|ist mit G92\.2)", text)
        assert said, text
        real = self.now.shift if any(self.now.shift) else self.now.suspended_shift
        assert _is_in(_shift_in(said[1]), [real]), text
        self.log.append(f"startet {program} nicht: {text}")
        if self.dice.random() < 0.7:
            self._shifts("G92.1")

    def _nobody_is_surprised(self, program: Program, asked: Sequence[Leftover]) -> None:
        """# SAFETY: Ohne eine Frage muss die Null liegen, wo sie jeder erwartet."""
        reasons, seen = set[Spot](), self.seen
        for spot, place, angle in self._meets(program):
            system, axis = spot
            if axis != 2 and not _is_close(seen.turned[system], angle):
                reasons.add(spot)
            if place is None:
                continue
            if seen.since[spot] or not _is_close(seen.along(seen.origins[system], spot), place):
                reasons.add(spot)
            for idea in () if asked else self.ideas:
                assert _is_close(idea.place(spot), place), (
                    f"{idea.means}, {idea.quirk}: In {spot} erwartet er {idea.place(spot)}, und es "
                    f"ist {place}"
                )
        assert asked or not reasons, f"Niemand fragt: {reasons}"
        assert reasons or not asked, f"Die Frage hat keinen Grund: {asked}"

    def _meets(self, program: Program) -> Iterable[tuple[Spot, float | None, float]]:
        """Nenne jeden Nullpunkt, mit dem er rechnet, und wo entlang dieser Achse das Programm
        stattdessen seine Null hat, und die Drehung dort. Wählt es selbst kein System, rechnet er
        vielleicht mit einem anderen als dem, das gilt. ``None``: Es hat dort selbst genullt."""
        now = self.now.without_shift
        for system in self.seen.systems:
            both = zip(program.walk(now.with_system(system)), program.walk(now), strict=True)
            for (mine, real), axis in product([*both][:-1], program.axes):
                spot, there = (mine.zero.system, axis), real.zero.system
                # Seine eigenen Kopien kennt das Programm selbst. Es zählt, wovon sie ausgehen.
                place = self.seen.along(_values(now, numbers_of(there)[:3]), spot)
                yield spot, None if axis in real.own else place, now[rotation_number(there)]

    def _reads(self, program: Program, questions: Sequence[Question]) -> None:
        """Was der Dialog sagt, muss stimmen, und zu jedem Grund muss er etwas sagen."""
        now, seen, said = self.now, self.seen, set[Spot]()
        spots = program.spots(now)
        for one, text in questions:
            assert not re.search(r"  |: \.|um \(|gilt \.|um  ", text), text
            if one.code == "shift_changed":
                named = {spot for spot in spots if "shift" in seen.since[spot]}
                origins = re.search(r"immer ohne, dieses .*? (G5.*?) aus\.", text)
                assert origins, text
                systems = {*re.findall(r"G5\d", origins[1])}
                assert systems == {_name(system) for system, _ in named}, text
                amounts = [
                    _shift_in(each)
                    for each in re.findall(r"um ((?:[XYZ] -?[\d,]+ mm(?:, )?)+)", text)
                ]
                latest = [seen.shifts[system][0] for system, _ in named if seen.shifts[system]]
                assert all(_is_in(shift, amounts) for shift in latest), text
                every = [shift for system, _ in named for shift in seen.shifts[system]]
                assert all(_is_in(shift, every) for shift in amounts), text
                said |= named
            elif one.code == "origin_changed":
                system = next(s for s in range(1, 10) if one.numbers == numbers_of(s))
                said |= {(system, axis) for axis in AXES}
                if system in SYSTEMS:
                    self._reads_where_it_is(text, system)
        is_silent = seen.asks_for(spots, now) - said if questions else set()
        assert not is_silent, f"Zu {is_silent} sagt niemand etwas: {questions}"

    def _reads_where_it_is(self, text: str, system: int) -> None:
        """Der Satz muss sagen, um wie viel er verstellt ist und was daran unklar ist."""
        now, seen = self.now, self.seen
        doubt = re.search(r"Ob der Nullpunkt G5\d in (.*?) stimmt, ist unklar", text)
        in_doubt = _axes_in(doubt[1]) if doubt else set()
        moved = re.search(r"Der Nullpunkt G5\d ist verstellt: (.*?)\. Das war", text)
        told = {
            "XYZ".index(axis): float(amount.replace(",", "."))
            for axis, amount in re.findall(r"([XYZ]) um (-?[\d,]+) mm", moved[1] if moved else "")
        }
        stays = re.search(r"Der Nullpunkt G5\d liegt in (.*?), wo er zuletzt", text)
        assert {axis for axis in AXES if "unclear" in seen.since[system, axis]} <= in_doubt, text
        for axis in {*AXES} - in_doubt:
            gap = now[origin_number(system, axis)] - seen.origins[system][axis]
            assert abs(told.get(axis, 0.0) - gap) <= 2e-3, text
            is_said = (
                axis in told or axis in _axes_in(stays[1] if stays else "") or "gedreht" in text
            )
            is_turned = (
                axis != 2 and bool(told.keys() & {0, 1}) and bool(now[rotation_number(system)])
            )
            assert is_said or is_turned or not seen.since[system, axis] - {"shift"}, text
        for axis in _axes_in(stays[1]) if stays else ():
            assert not seen.is_moved((system, axis), now) and axis not in in_doubt, text
        is_turned = not _is_close(now[rotation_number(system)], seen.turned[system])
        assert is_turned is ("gedreht um" in text), text

    def _learns(
        self,
        program: Program,
        asked: Sequence[Leftover],
        uses: Sequence[SystemUse],
        *,
        stops: bool,
    ) -> None:
        """Was er gelesen und was er gesehen hat. Dabei zählt nur, wonach der Dialog gefragt hat."""
        now, seen = self.now, self.seen
        sees = {(use.system, axis) for use in uses for axis in use.cut_axes}
        for one in asked:
            if one.numbers == (SYSTEM,) and not stops:
                seen.systems = {now.system}
            for system in SYSTEMS:
                if one.numbers != numbers_of(system):
                    continue
                moved = {spot for spot in SPOTS if spot[0] == system and seen.is_moved(spot, now)}
                looked_at = set() if stops else {spot for spot in sees if spot[0] == system}
                for spot in moved - looked_at:
                    for each in seen.hanging_on(spot, now):
                        seen.since[each].add("read")
                self._looks_at(looked_at, moved)
        if any(one.code == "shift_changed" for one in asked) and not stops:
            for spot in sees:
                seen.since[spot].discard("shift")
            seen.forgets_shifts()
        if not stops:
            for idea, spot in product(self.ideas, sees):
                if not seen.since[spot]:
                    idea.sees(spot, seen.along(now.without_shift.zero_of(spot[0]), spot))
        for idea in self.ideas:
            if idea.quirk == "M30 ends it" and not stops:
                idea.extra = dict.fromkeys(SPOTS, 0.0)

    def _looks_at(self, spots: set[Spot], moved: set[Spot]) -> None:
        """Er hat diese Achsen beim Fräsen gesehen und weiß jetzt, wo ihr Nullpunkt liegt."""
        now, seen = self.now, self.seen
        for system in {system for system, _ in spots}:
            real, axes = _values(now, numbers_of(system)[:3]), {a for s, a in spots if s == system}
            is_turned = bool(now[rotation_number(system)] or seen.turned[system])
            learned = axes | ({0, 1} if is_turned and axes & {0, 1} else set())
            if axes & {0, 1}:
                seen.turned[system] = now[rotation_number(system)]
            x, y, z = (real[a] if a in learned else seen.origins[system][a] for a in AXES)
            seen.origins[system] = (x, y, z)
            for axis in axes:
                seen.since[system, axis] &= {"shift"}
            for axis in learned - axes:
                # Die Zahl kennt er jetzt, hingesehen hat er nicht.
                has_moved = moved & {(system, 0), (system, 1)}
                seen.since[system, axis] |= {"unclear"} if has_moved else set()

    def starts_blindly(self) -> None:
        """Ohne Vorschau weiß der Service nicht, wo das Programm arbeitet."""
        now, program = self.now, self._some_program(3)
        if now.is_shifted:
            return  # Dann startet nichts.
        known = self.memory.look(now, self.finished)
        scene = Scene(now, known, (SystemUse(now.system, 1, is_chosen=False),), is_guess=True)
        for one in leftovers(now, known):
            text = explain(one, scene)
            assert one.numbers != SHIFTS or not re.search(r"G5\d(?!\d)", text.replace("G52", "")), (
                text
            )
        for spot in SPOTS:
            if self.seen.is_moved(spot, now):
                self.seen.since[spot].add("read")
        lasting = LastingShift() if may_shift("\n".join(program.lines).encode()) else None
        read = known.having_read(now).after_shift(lasting)
        stops = self.dice.random() < 0.25
        self._hears_of(program, lasting, stops=stops)
        for idea in self.ideas:
            if idea.quirk == "M30 ends it" and not stops:
                idea.extra = dict.fromkeys(SPOTS, 0.0)
        self._runs(program, Confirmed(read, read), "ohne Vorschau", stops=stops)

    def _runs(self, program: Program, started: Confirmed, how: str, *, stops: bool) -> None:
        self.memory.program_begins(started)
        run = f"{program}, {len(self.log)}"
        if not stops or self.dice.random() < 0.8:  # Sonst geht die Antwort verloren.
            self.memory.accepted(run)
        if stops:
            self.now = self.dice.choice([self.now, *program.stages(self.now)])
        else:
            self.now, self.finished = program.after(self.now).with_system(1), run
        self.seen.zeroed.clear()
        self.seen.told = None
        self.log.append(f"fährt {program}, {how}{', und stoppt' if stops else ''}")


def _differ(one: ZeroPoints, other: ZeroPoints) -> bool:
    """Melde, ob nicht mehr dieselbe Verschiebung gilt oder ausgesetzt ist."""
    return bool(one.changed_from(other) & {*SHIFTS, *SUSPENDED_SHIFTS})


def _axes_in(text: str) -> set[int]:
    return {"XYZ".index(letter) for letter in re.findall("[XYZ]", text)}


def _shift_in(text: str) -> Vector:
    """Lies „X 60 mm, Z -4 mm“."""
    found = {a: float(v.replace(",", ".")) for a, v in re.findall(r"([XYZ]) (-?[\d,]+)", text)}
    return found.get("X", 0.0), found.get("Y", 0.0), found.get("Z", 0.0)


def _is_in(shift: Vector, others: Iterable[Vector]) -> bool:
    """Der Text rundet auf Tausendstel."""
    return any(
        all(abs(one - other) <= 2e-3 for one, other in zip(shift, each, strict=True))
        for each in others
    )


def _check(program: Program, now: ZeroPoints, known: Known) -> tuple[bool, list[Leftover]]:
    """Prüfe wie der Service. Den Vergleich der Wege macht dort die Vorschau. Zuerst kommt, ob eine
    Verschiebung den Start sperrt."""
    if now.is_shifted and not program.goes_the_same_way(now.without_shift, now):
        return True, []

    def differs_at(points: ZeroPoints) -> int | None:
        return None if program.goes_the_same_way(points, now) else 1

    found = leftovers(now, known)
    altogether = [differs_at(belief) for belief in known.beliefs]
    single = [differs_at(one.put_right) for one in found]
    return False, [one for one, _ in that_matter(found, altogether, single)]


def _the_advice_helps(
    program: Program,
    now: ZeroPoints,
    known: Known,
    questions: Sequence[Question],
    dice: random.Random,
) -> None:
    """Wer allen Ratschlägen wörtlich und der Reihe nach folgt, hat jede Null danach dort, wo er sie
    haben will, und liest dieselbe Frage nicht noch einmal."""
    asked = [(one, text) for one, text in questions if one.code != "wcs_changed"]
    if not asked:
        return
    wish = {s: (150.0 + dice.randint(-9, 9), 90.0, -20.0 - s) for s in SYSTEMS}
    start, did = now.system, []
    for _, text in asked:
        # „ihn“ ist der Nullpunkt, um den es in diesem Satz geht.
        parts, about = list[str](), re.findall(r"Nullpunkt (G5\d)", text)[:1]
        steps = r"((?:G5\d(?: und )?)+) wählen|(G10 L2 P\d R[-.\d]+) eingeben|neu setzen"
        for choose, line in re.findall(steps, text):
            if choose:
                parts = re.findall(r"G5\d", choose)
                now = now.with_system(int(parts[0][1:]) - 53)
            elif line:
                before, now = now, _carry_out(line, now, NO_SHIFT)
                known = known.typing(act_of(line, before), before, now, is_told=False)
                did.append(line)
            for name in parts or about if not choose and not line else ():
                # Wählt er davor nichts, gilt noch das, was gilt. Dort setzt der Knopf.
                place = wish[int(name[1:]) - 53]
                now = now.with_system(int(name[1:]) - 53) if parts else now
                for axis in AXES:
                    act = Act(now.system, places=frozenset({origin_number(now.system, axis)}))
                    lines = [f"G52 {'XYZ'[axis]}0", f"G10 L20 P{now.system} {'XYZ'[axis]}0"]
                    for each in lines:
                        now = _carry_out(each, now, place)
                    known = known.zeroing(act, now, is_told=True)
                did.append(f"nullt {name} in {_name(now.system)}")
    is_blocked, again = _check(program, now, known)
    left = [explain(one, Scene(now, known, program.uses(now))) for one in again]
    if any(not use.is_chosen for use in program.uses(now)):
        assert now.system == start, f"{did}: Am Ende gilt ein anderes System."
    kept = [text for one, text in zip(again, left, strict=True) if one.code != "wcs_changed"]
    assert not is_blocked and not kept, f"{did} hilft nicht, danach: {kept}, davor: {questions}"
    asked_about = {number for one, _ in asked for number in one.numbers}
    for system, axis in program.spots(now):
        there = _turned(wish[system], -now[rotation_number(system)])[axis]
        here = _turned(now.zero_of(system), -now[rotation_number(system)])[axis]
        is_there = _is_close(here, there) or origin_number(system, axis) not in asked_about
        assert is_there, f"{did}: {_name(system)} liegt bei {here}"


def test_the_preview_sees_the_same_systems() -> None:
    """# SAFETY: Darauf baut hier alles. Der echte Interpreter tut es in
    ``test_checked_path.py``."""
    for program, start in random_programs(seed=1, number=600):
        text, now, at = "\n".join(program.lines), start, dict.fromkeys(AXES, 0.0)
        tool = NO_SHIFT
        begins_at = StartState(offsets=start.offsets())
        recorder = make_recorder(text=ProgramText(text.encode()), start=begins_at)
        for number, line in enumerate(program.lines, start=1):
            before, now = now, _carry_out(line, now, tool)
            begin_line(recorder, number)
            if line.startswith(("G0", "G1 ")):
                at |= {
                    "XYZ".index(word[0]): float(word[1:])
                    for word in line.split()
                    if word[0] in "XYZ"
                }
                move = recorder.straight_feed if line[1] == "1" else recorder.straight_traverse
                move(*inches(at[0], at[1], at[2]), *(0.0,) * 6)
                tool = _goes_to(now, tool, {axis: at[axis] for axis in program.axes})
            elif line.startswith(("G52", "G92")):
                recorder.set_g92_offset(*inches(*now.shift), *(0.0,) * 6)
            elif now.system != before.system:
                choose_system(recorder, now.system)
        summary = recorder.finish()
        assert tuple(replace(use, line=1) for use in summary.systems) == program.uses(start), text
        found, expected = summary.lasting_shift, program.lasting_shift(start)
        assert (found is None) is (expected is None), text
        if found is not None and expected is not None:
            assert found.axes == expected.axes and found.shift and expected.shift, text
            assert not _has_moved(found.shift, expected.shift), text


@pytest.mark.parametrize("seed", range(4))
def test_nobody_is_surprised_by_a_program_that_starts_without_a_question(seed: int) -> None:
    dice = random.Random(seed)
    for _ in range(SEQUENCES):
        day = Day(dice)
        for _ in range(dice.randint(3, 14)):
            day.goes_on()
