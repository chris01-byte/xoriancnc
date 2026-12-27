"""Welche Nullpunkte der Bediener kennt, und was ein Programm daran verstellt hat.

Ein Programm kann alles verstellen, wovon aus LinuxCNC eine Stelle misst: das gewählte
Nullpunktsystem, jeden Nullpunkt samt Drehung, eine Verschiebung mit G52 oder G92 und die festen
Stellen von G28 und G30. Nach einem „Stopp“ bleibt es so stehen, am Ende des Programms alles außer
der Wahl des Systems. Das nächste Programm führe damit los, vielleicht quer durchs Teil (B-124).

SAFETY: The numbers do not tell who has set them. So only what the operator names, with a button or
a typed line, counts as known (``Act``). Whatever else is different stays unknown until he confirms
it in the start dialog or sets it himself. And what he has named counts only once LinuxCNC has
carried it out to its end. Cut off by a stop, or without an answer, nobody knows how far it came.

SAFETY: With G52 and G92 there is no telling. One shift moves all the systems, and he thinks of one
of them, perhaps not even of the one in force. With G92 he measures or zeroes, and G92.1 takes away
more than he may think of. Nine reviews found a gap in every rule that tried to guess, or to
conclude it from his last line. So for each zero point the shift is remembered with which he has
last set it or seen a program work there, and any other one that he has typed since. That one stays
until he sees the zero point again, even if he takes it back, and as long as it is there, somebody
is asked. Only what he types in one go (``_Go``) counts by its result. That costs one question after
every shift he types, and leaves none to guess.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from operator import mul
from typing import Any, Final, Literal

from core.machine.offsets import Offsets, Vector
from core.state_machine import COORDINATE_SYSTEMS

SYSTEM: Final = 5220
"""Unter dieser Nummer legt LinuxCNC ab, welches Nullpunktsystem gilt."""
_SHIFT_COUNTS: Final = 5210
"""Steht hier 0, gilt keine Verschiebung, auch wenn LinuxCNC noch eine aufhebt."""
_SAME: Final = 0.001
_PARAMETER: Final = re.compile(rb"^(\d+)\s+(\S+)", re.MULTILINE)
# Die nächsten gibt es nur hier, nicht in LinuxCNC.
_SUSPENDED: Final = 10_000
_LAST_SYSTEM: Final = 20_010
_ZEROED: Final = 20_020
"""Dahinter folgt je Nullpunktsystem eine Nummer."""
# SAFETY: Up to 140,000 other versions have used them for something else. If these change their
# meaning, they get new numbers. Read wrongly, an older note would hide a shift from the operator.
_TYPED: Final = (200_000, 210_000, 220_000)
"""Dahinter folgt je Nullpunkt seine Nummer in LinuxCNC. So viele merkt sich der Service je System,
und hier steht nur etwas, wenn es sie gibt."""
_SHIFTED: Final = 230_000
_UNCLEAR: Final = 240_000
_UNCLEAR_SHIFT: Final = 250_000
ELSEWHERE_MM: Final = 10_000.0
"""So weit weg liegt keine Null an einer Maschine."""


def shift_number(axis: int) -> int:
    """Nenne den Parameter für die Verschiebung dieser Achse durch G52 oder G92, 0 für X."""
    return 5211 + axis


def suspended_number(axis: int) -> int:
    """Nenne die Nummer für eine Verschiebung, die ausgesetzt ist (G92.2). G92.3 holt sie zurück."""
    return shift_number(axis) + _SUSPENDED


def origin_number(system: int, axis: int) -> int:
    """Nenne den Parameter für einen Nullpunkt, 1 für G54 und 0 für X."""
    return 5201 + 20 * system + axis


def rotation_number(system: int) -> int:
    """Nenne den Parameter für die Drehung eines Nullpunktsystems."""
    return 5210 + 20 * system


def fixed_place_number(code: int, axis: int) -> int:
    """Nenne den Parameter für die Stelle, an die G28 oder G30 diese Achse fährt."""
    return {28: 5161, 30: 5181}[code] + axis


SHIFTS: Final = tuple(shift_number(axis) for axis in range(3))
SUSPENDED_SHIFTS: Final = tuple(suspended_number(axis) for axis in range(3))
FIXED_PLACES: Final = {
    code: tuple(fixed_place_number(code, axis) for axis in range(3)) for code in (28, 30)
}
_SYSTEMS: Final = range(1, len(COORDINATE_SYSTEMS) + 1)
_ORIGINS: Final = {
    origin_number(system, axis): (system, axis) for system in _SYSTEMS for axis in range(3)
}
NUMBERS: Final = (
    *FIXED_PLACES[28],
    *FIXED_PLACES[30],
    *SHIFTS,
    SYSTEM,
    *_ORIGINS,
    *map(rotation_number, _SYSTEMS),
    *SUSPENDED_SHIFTS,
)


def numbers_of(system: int) -> tuple[int, ...]:
    """Nenne alles, was zu einem Nullpunktsystem gehört: drei Achsen und die Drehung."""
    return (*(origin_number(system, axis) for axis in range(3)), rotation_number(system))


@dataclass(frozen=True)
class ZeroPoints:
    """Alles, wovon aus eine Stelle im Programm zählt, in mm und Grad."""

    values: Mapping[int, float] = field(default_factory=dict)
    """Nach der Nummer, unter der LinuxCNC es ablegt. Was fehlt, ist 0, und es gilt G54."""

    def __post_init__(self) -> None:
        given = {number: self.values[number] for number in NUMBERS if number in self.values}
        complete = {**dict.fromkeys(NUMBERS, 0.0), SYSTEM: 1.0, **given}
        object.__setattr__(self, "values", complete)

    @classmethod
    def read(cls, content: bytes) -> ZeroPoints:
        """Lies sie aus dem Inhalt der Parameterdatei von LinuxCNC."""
        found = _parameters_in(content)
        values = {number: found[number] for number in NUMBERS if number in found}
        if not found.get(_SHIFT_COUNTS):
            values |= {n + _SUSPENDED: values.pop(n) for n in SHIFTS if n in values}
        return cls(values)

    def with_offsets(self, offsets: Offsets) -> ZeroPoints:
        """Setze ein, was laut Status gerade gilt."""
        system = offsets.system
        ours = (*offsets.origin, offsets.rotation_deg)
        return ZeroPoints(
            {
                **self.values,
                SYSTEM: float(system),
                **dict(zip(SHIFTS, offsets.g92, strict=True)),
                **dict(zip(numbers_of(system), ours, strict=True)),
            }
        )

    @property
    def system(self) -> int:
        """Nenne das Nullpunktsystem, das gilt, 1 für G54."""
        return round(self[SYSTEM]) or 1

    def offsets(self, system: int | None = None, tool: Vector = (0.0, 0.0, 0.0)) -> Offsets:
        """Nenne, was in einem System zwischen Programm und Achsen liegt, sonst in dem, das gilt."""
        system = system or self.system
        x, y, z, rotation = (self[number] for number in numbers_of(system))
        shift = (self[SHIFTS[0]], self[SHIFTS[1]], self[SHIFTS[2]])
        return Offsets(system, (x, y, z), rotation, shift, tool)

    def zero_of(self, system: int) -> Vector:
        """Nenne, wo in diesem System die Null liegt, eine Verschiebung eingerechnet."""
        return self.offsets(system).zero_point

    def written_into(self, content: bytes) -> bytes:
        """Setze sie in den Inhalt der Parameterdatei von LinuxCNC ein."""
        counts = any(self[number] for number in SHIFTS)
        # Eine ausgesetzte Verschiebung steht an derselben Stelle. Beides zugleich gibt es nicht.
        shift = SHIFTS if counts else SUSPENDED_SHIFTS
        values = {
            **{number: self[number] for number in NUMBERS if number < _SUSPENDED},
            **{number: self[source] for number, source in zip(SHIFTS, shift, strict=True)},
            _SHIFT_COUNTS: float(counts),
        }
        lines = {**_lines_in(content), **{n: b"%.6f" % value for n, value in values.items()}}
        return b"".join(b"%d\t%s\n" % (number, lines[number]) for number in sorted(lines))

    def __getitem__(self, number: int) -> float:
        return self.values[number]

    def changed_from(self, other: ZeroPoints) -> frozenset[int]:
        """Nenne alles, was hier anders ist."""
        return frozenset(n for n in NUMBERS if abs(self[n] - other[n]) > _SAME)

    def taking(self, numbers: Iterable[int], other: ZeroPoints) -> ZeroPoints:
        """Übernimm diese Werte von dort."""
        return ZeroPoints({**self.values, **{number: other[number] for number in numbers}})

    def with_system(self, system: int) -> ZeroPoints:
        """Wähle ein anderes Nullpunktsystem, 1 für G54."""
        return ZeroPoints({**self.values, SYSTEM: float(system)})

    def with_place(self, number: int, other: ZeroPoints) -> ZeroPoints:
        """Übernimm einen Nullpunkt in seiner Achse von dort. So setzt ihn LinuxCNC auch: In einem
        gedrehten System lässt „G10 L20 X0“ die gedrehte Y-Achse, wo sie war."""
        system, _ = _ORIGINS[number]
        steps = [other[each] - self[each] for each in numbers_of(system)[:3]]
        return self.moved(number, sum(map(mul, steps, self._along(number))))

    def moved(self, number: int, distance_mm: float) -> ZeroPoints:
        """Schiebe einen Nullpunkt in seiner Achse, in einem gedrehten System in der gedrehten."""
        numbers = numbers_of(_ORIGINS[number][0])[:3]
        return ZeroPoints(
            {
                **self.values,
                **{
                    each: self[each] + distance_mm * part
                    for each, part in zip(numbers, self._along(number), strict=True)
                },
            }
        )

    def with_elsewhere(self, numbers: Iterable[int]) -> ZeroPoints:
        """Schiebe diese Nullpunkte dorthin, wo sicher keiner liegt."""
        points = self
        for number in numbers:
            points = points.moved(number, ELSEWHERE_MM)
        return points

    def _along(self, number: int) -> Vector:
        """Nenne die Richtung, in die eine Achse eines Nullpunktsystems in der Maschine zeigt."""
        system, axis = _ORIGINS[number]
        x, y, z = (float(other == axis) for other in range(3))
        return Offsets(rotation_deg=self[rotation_number(system)], g92=(x, y, z)).zero_point


@dataclass(frozen=True)
class SystemUse:
    """So benutzt ein Programm ein Nullpunktsystem."""

    system: int
    """1 ist G54."""
    line: int
    """Hier fährt es zum ersten Mal an eine Stelle darin."""
    is_chosen: bool
    """Das Programm hat es selbst gewählt. Sonst gilt, was die Maschine beim Start hat."""
    begins_without: tuple[int, ...] = ()
    """In diesen Achsen, 0 für X, arbeitet es darin zuerst ohne die Verschiebung vom Start: Es hat
    sie zurückgenommen oder eine eigene bestimmt (G52, G92)."""
    ends_without: tuple[int, ...] = ()
    """Und in diesen zuletzt."""
    alternates: tuple[int, ...] = ()
    """In diesen wechselt es mehr als einmal zwischen mit ihr und ohne sie (G92.2, G92.3)."""
    axes: tuple[int, ...] = (0, 1, 2)
    """Diese Achsen fährt es darin an Stellen, für die der Nullpunkt zählt."""
    leaves_without: tuple[int, ...] = ()
    """In diesen gilt die vom Start nicht mehr, wenn das Programm zu Ende ist, gleich in welchem
    System und ob es danach noch fährt."""

    @property
    def ever_without(self) -> frozenset[int]:
        """Nenne die Achsen, in denen es irgendwann ohne die vom Start arbeitet."""
        return frozenset((*self.begins_without, *self.ends_without, *self.alternates))

    @property
    def never_with(self) -> frozenset[int]:
        """Nenne die Achsen, in denen es nie mit ihr arbeitet."""
        return frozenset(self.begins_without) & {*self.ends_without} - {*self.alternates}


@dataclass(frozen=True)
class Act:
    """Was der Bediener mit einem Knopf oder einer getippten Zeile an Nullpunkten setzt."""

    system: int
    """In diesem Nullpunktsystem arbeitet er dabei, 1 ist G54."""
    chooses_system: bool = False
    numbers: frozenset[int] = frozenset()
    """Was unter diesen Nummern steht, legt er selbst fest."""
    places: frozenset[int] = frozenset()
    """Diese Nullpunkte legt er dorthin, wo das Werkzeug gerade steht. Steht auch die Verschiebung
    dieser Achse unter ``numbers``, war es G92, und eigentlich verschiebt er damit alle."""
    is_computed: bool = False
    """Die Zeile rechnet mit Werten, die er dabei nicht sieht."""

    @property
    def zeroes(self) -> frozenset[int]:
        """Nenne die Nullpunkte, die er wirklich dorthin legt, wo er steht, nicht mit G92."""
        return frozenset(n for n in self.places if _shift_for(n) not in self.numbers)

    @property
    def is_g92(self) -> bool:
        """Melde, ob er mit G92 sagt, dass die Null hier liegt. Vielleicht misst er nur."""
        return self.places != self.zeroes

    @property
    def origins(self) -> frozenset[int]:
        """Nenne alle Nullpunkte, die er setzt, gleich auf welche Weise."""
        return self.zeroes | self.numbers & _ORIGINS.keys()

    def only(self, changed: Collection[int], now: ZeroPoints) -> Act:
        """Nenne nur, was sich davon geändert hat."""
        places = {
            number
            for number in self.places
            if {_shift_for(number), *_carrying(number, now)} & {*changed}
        }
        return Act(self.system, numbers=self.numbers & {*changed}, places=frozenset(places))


_ByHand = Mapping[int, tuple[Vector, ...]]
"""Je Nullpunktsystem Verschiebungen, die galten, nachdem er etwas eingegeben hatte, die letzte
zuerst.

SAFETY: Always all three axes together. Told to type „G52 X60 Y30“ because of two lines that were
never in force together, he would mill at a place that he has never thought of.
"""


@dataclass(frozen=True)
class _Go:
    """Verschiebungen, die er in einem Zug eingibt, Zeile um Zeile im selben System und dazwischen
    höchstens gefahren. Alle meinen dasselbe, und deshalb zählt davon nur das Ergebnis."""

    system: int
    typed: _ByHand
    """Diese hatte er schon vorher eingegeben."""
    unclear_shift: frozenset[int]
    named: frozenset[int] = frozenset()
    """In diesen Achsen hat er dabei etwas eingegeben. Ihre Parameter in LinuxCNC."""


@dataclass(frozen=True)
class Known:
    """Was der Bediener kennt."""

    points: ZeroPoints
    """So steht es in LinuxCNC, soweit er weiß. Das System ist das, mit dem er rechnet, wenn ein
    Programm selbst keines wählt, die Verschiebung die, von der er weiß, dass sie gilt."""
    last_system: int = 0
    """Dieses hat er zuletzt gewählt oder darin einen Nullpunkt gesetzt. 0: Seither hat er ein
    Programm bestätigt, das in einem anderen arbeitet."""
    zeroed: frozenset[int] = frozenset()
    """In diesen hat er seit dem letzten Start Nullpunkte gesetzt."""
    shifts: Mapping[int, float] = field(default_factory=dict)
    """Mit dieser Verschiebung kennt er einen Nullpunkt, nach dessen Nummer: Sie galt, als er ihn
    dorthin legte, wo er stand, oder er hat ein Programm bestätigt, das dort mit ihr arbeitet."""
    typed: _ByHand = field(default_factory=dict)
    """Und diese anderen hat er seither eingegeben. Ob er dabei an dieses System dachte, weiß
    niemand. Sie bleiben hier, auch wenn er sie zurückgenommen hat."""
    unclear: frozenset[int] = frozenset()
    """Wo diese liegen, weiß er nicht sicher: Als er sie setzte oder drehte, galt noch anderes, oder
    LinuxCNC kam damit vielleicht nicht bis zum Ende."""
    unclear_shift: frozenset[int] = frozenset()
    """Und ob bei diesen eine Verschiebung gilt: Seine letzte Zeile dazu lief vielleicht nicht bis
    zum Ende, oder sie rechnete mit etwas, das er nicht sieht."""
    set_by_hand: frozenset[int] = field(default=frozenset(), compare=False)
    """Diese Nullpunkte hat er seit dem letzten Start gesetzt. Das steht nicht in der Datei."""
    go: _Go | None = field(default=None, compare=False)
    """In diesem Zug gibt er gerade Verschiebungen ein. Auch das steht nicht in der Datei."""

    def __post_init__(self) -> None:
        shifts = {number: value for number, value in self.shifts.items() if not _is_nothing(value)}
        typed: dict[int, tuple[Vector, ...]] = {}
        for system, others in self.typed.items():
            found: list[Vector] = []
            for shift in others:
                if not any(
                    _is_close(shift, known) for known in (_shift_in(system, shifts), *found)
                ):
                    found.append(shift)
            typed |= {system: tuple(found)} if found else {}
        object.__setattr__(self, "shifts", shifts)
        object.__setattr__(self, "typed", typed)

    @classmethod
    def all_of(cls, now: ZeroPoints) -> Known:
        """Alles, was gerade gilt, ist ihm recht."""
        return cls(now, shifts={n: now[SHIFTS[axis]] for n, (_, axis) in _ORIGINS.items()})

    @classmethod
    def forgotten(cls, now: ZeroPoints) -> Known:
        """Er kannte einmal etwas, aber die Notiz dazu ist weg oder von einer anderen Fassung.

        SAFETY: Then nobody can tell what of ``now`` a program has moved. Taken for known, the next
        one drilled 45 mm off without a question, after an update of the service (B-164).
        """
        everything = frozenset(_ORIGINS)
        return replace(cls.at_first(now), unclear=everything, unclear_shift=everything)

    @classmethod
    def at_first(cls, now: ZeroPoints) -> Known:
        """LinuxCNC läuft hier zum ersten Mal.

        SAFETY: Whether a shift, a rotation or another system is anybody's intention, nobody can
        tell.
        """
        doubtful = (SYSTEM, *SHIFTS, *SUSPENDED_SHIFTS, *map(rotation_number, _SYSTEMS))
        return cls(now.taking(doubtful, ZeroPoints()))

    @property
    def shifted_systems(self) -> frozenset[int]:
        """Nenne die Systeme, in denen er vielleicht an eine Verschiebung denkt."""
        by_number = {_ORIGINS[number][0] for number in (*self.shifts, *self.unclear_shift)}
        return frozenset(by_number | self.typed.keys())

    def shift_in(self, system: int) -> Vector:
        """Nenne die Verschiebung, mit der er dieses System zuletzt gesehen hat."""
        return _shift_in(system, self.shifts)

    def typed_in(self, system: int) -> tuple[Vector, ...]:
        """Nenne jede andere, die er seither vielleicht dafür eingegeben hat, die letzte zuerst."""
        return self.typed.get(system, ())

    @property
    def may_be_shifted_otherwise(self) -> frozenset[int]:
        """Nenne die Nullpunkte, für die er seither eine andere eingegeben hat."""
        return frozenset(
            number
            for number, (system, axis) in _ORIGINS.items()
            for shift in self.typed_in(system)
            if not _is_nothing(shift[axis] - self.shifts.get(number, 0.0))
        )

    @property
    def belief(self) -> ZeroPoints:
        """Nenne den Stand, an den er denkt, siehe ``shifted`` und ``trusted``."""
        return self.shifted(self.trusted.taking(SUSPENDED_SHIFTS, ZeroPoints()))

    def shifted(self, points: ZeroPoints) -> ZeroPoints:
        """Rechne in jeden Nullpunkt die Verschiebung ein, mit der er ihn zuletzt gesehen hat.

        SAFETY: Where he has typed another one since, he may think of that one, and where a shift is
        unclear, of any. Zero surely lies elsewhere then, and somebody is asked.
        """
        unsure = self.may_be_shifted_otherwise | self.unclear_shift
        return _with_each_shift(points, self.shifts).with_elsewhere(unsure)

    @property
    def trusted(self) -> ZeroPoints:
        """Wie ``points``, nur liegt alles Unklare sicher woanders.

        SAFETY: Otherwise a zero point that is off by the length of another tool, but happens to
        have the same number as before, would count as right.
        """
        return self.points.with_elsewhere(self.unclear)

    def working_in(self, act: Act) -> Known:
        """Merke dir nur, in welchem Nullpunktsystem er damit arbeitet."""
        systems = {_ORIGINS[number][0] for number in act.origins}
        last = (
            act.system if act.chooses_system or act.system in systems else max(systems, default=0)
        )
        return replace(
            self,
            points=self.points.with_system(act.system) if act.chooses_system else self.points,
            last_system=last or self.last_system,
            zeroed=self.zeroed | systems,
        )

    def meaning(self, act: Act) -> Known:
        """Alle drei Achsen gerade hier genullt: Dieses meint er, auch wenn er es nie wählte."""
        set_by_hand = self.set_by_hand | act.origins
        here = {origin_number(act.system, axis) for axis in range(3)}
        is_all = bool(act.origins) and here <= set_by_hand
        return replace(
            self,
            points=self.points.with_system(act.system) if is_all else self.points,
            set_by_hand=set_by_hand,
        )

    def in_a_go(self, act: Act) -> Known:
        """Halte fest, was er schon vorher eingegeben hatte, bevor das hier dazukommt.

        SAFETY: Whatever else he sets, or a system he chooses, ends the go. He may think of another
        system after that. And G92 begins a new one: Whoever measures takes it back with G92.1 and
        thinks that everything is as before. But his own G52 is gone as well (B-158, B-161).
        """
        named = act.numbers & {*SHIFTS}
        if not named:
            sets_nothing = act.numbers <= {*SUSPENDED_SHIFTS} and not act.places
            is_done = act.chooses_system or not sets_nothing
            return replace(self, go=None) if is_done else self
        go = self.go
        if go is None or go.system != act.system or act.chooses_system or act.is_g92:
            go = _Go(act.system, self.typed, self.unclear_shift)
        return replace(self, go=replace(go, named=go.named | named))

    def doubting(self, act: Act, now: ZeroPoints) -> Known:
        """Nenne, was er kennt, wenn niemand sagen kann, was davon gilt."""
        named = {number for number in _ORIGINS if _shift_for(number) in act.numbers}
        turned = {
            number
            for number, (system, axis) in _ORIGINS.items()
            if axis != 2 and rotation_number(system) in act.numbers
        }
        hangs_on_it = {n for n in _ORIGINS if act.numbers & {*_carrying(n, now)}}
        return replace(
            self.in_a_go(act),
            unclear=self.unclear | act.zeroes | hangs_on_it | turned,
            unclear_shift=self.unclear_shift | named,
        )

    def after(
        self, act: Act, now: ZeroPoints, wrong_axes: frozenset[int], *, is_doubtful: bool
    ) -> Known:
        """Nenne, was er kennt, wenn er das gesetzt hat und jetzt ``now`` gilt.

        SAFETY: In ``wrong_axes`` the offset of another tool is in force. A zero point set there is
        off by the difference, and the next G43 plunges the tool. ``is_doubtful``: His line
        calculates with numbers that are not the ones he knows. What comes out, he does not see.
        """
        known = self.in_a_go(act).working_in(act).meaning(act)
        if is_doubtful:
            return known.doubting(act, now)
        points = known.points.taking(act.numbers, now)
        named = act.numbers & _ORIGINS.keys()
        shifts = {number: shift for number, shift in self.shifts.items() if number not in named}
        unclear = {*(self.unclear | self._turned_away(points)) - act.numbers}
        unclear |= _half_named(act, now, points)
        if act.numbers & {*SHIFTS}:
            known = known._with_typed(act, _shift_of(points))
        # SAFETY: He names the number of an origin (G10 L2). Then he knows it without a shift, or he
        # adds the one he counted on so far. If the program takes that one back, he is asked.
        known = replace(known, shifts=shifts)
        for system in {_ORIGINS[number][0] for number in named}:
            known = known._and_typed(system, self.shift_in(system))
        typed, unclear_shift = dict(known.typed), {*known.unclear_shift}
        for number in act.places:
            shift = _shift_for(number)
            is_reliable = _is_reliable(number, now, points, wrong_axes)
            if is_reliable and number not in act.zeroes:
                # SAFETY: With G92 he names the place where he stands. If a program has moved the
                # origin there, and the display already shows zero, no number changes. Once another
                # program has put the origin back, nothing would tell that he meant this place.
                is_reliable = not _is_nothing(now[shift] - shifts.get(number, 0.0)) or _same(
                    now, points, *_carrying(number, now)
                )
            if not is_reliable:
                unclear.add(number)
            if not is_reliable or number not in act.zeroes:
                continue
            unclear.discard(number)
            unclear_shift.discard(number)
            points = points.with_place(number, now)
            shifts[number] = now[shift]
            system, axis = _ORIGINS[number]
            typed[system] = _agreeing(typed.get(system, ()), axis, now[shift])
            if _is_nothing(now[shift]):
                # Der Knopf hat eine Verschiebung aus einem Programm zurückgenommen.
                points = points.taking([shift], now)
        return replace(
            known,
            points=points,
            shifts=shifts,
            typed=typed,
            unclear=frozenset(unclear),
            unclear_shift=frozenset(unclear_shift),
        )

    def _with_typed(self, act: Act, believed: Vector) -> Known:
        """Er hat eine Verschiebung eingegeben, und ``believed`` gilt jetzt, soweit er weiß.
        Schreibe auf, woran er in jedem System außer der gesehenen noch denken kann.

        SAFETY: At the end of a go either this one counts for him, or he meant another system, and
        what he had typed before still counts.
        """
        assert self.go is not None
        unclear_shift = {*self.unclear_shift}
        for number, (_, axis) in _ORIGINS.items():
            if SHIFTS[axis] in act.numbers:
                is_as_seen = _is_nothing(believed[axis] - self.shifts.get(number, 0.0))
                stays = is_as_seen and number in self.go.unclear_shift
                (unclear_shift.add if stays else unclear_shift.discard)(number)
        known = replace(self, typed=self.go.typed, unclear_shift=frozenset(unclear_shift))
        for system in _SYSTEMS:
            seen, before = self.shift_in(system), known.typed_in(system)
            x, y, z = (
                # Wovon er nie etwas eingegeben hat, davon weiß er vielleicht nichts.
                shift
                if SHIFTS[axis] in self.go.named
                or any(_is_nothing(shift - other[axis]) for other in before)
                else seen[axis]
                for axis, shift in enumerate(believed)
            )
            known = known._and_typed(system, (x, y, z))
        return known

    def _and_typed(self, system: int, shift: Vector) -> Known:
        """Merke dir auch diese.

        SAFETY: There is room for a few only. If one falls out, no sentence can name it any more. So
        wherever it differs from what he has seen, it is unclear whether one shall hold.
        """
        if _is_close(shift, self.shift_in(system)):
            return self
        room, seen = len(_TYPED) - 1, self.shift_in(system)
        others = [each for each in self.typed_in(system) if not _is_close(each, shift)]
        lost = {
            origin_number(system, axis)
            for each in others[room:]
            for axis in range(3)
            if not _is_nothing(each[axis] - seen[axis])
        }
        typed = {**self.typed, system: (shift, *others[:room])}
        return replace(self, typed=typed, unclear_shift=self.unclear_shift | lost)

    def _turned_away(self, points: ZeroPoints) -> frozenset[int]:
        """Nenne, was sich bewegt, wenn er Nullpunktsysteme so dreht wie dort.

        SAFETY: LinuxCNC turns around the origin and takes the shift along. So a zero that he knows
        shifted goes away from its place, by 15 mm for 60 mm and 15 degrees. That holds even if a
        program has already taken the shift back. And what was unclear in one axis is so in both.
        """
        turned, unclear = points.changed_from(self.points), self.unclear | self.unclear_shift
        shifted = self.shifts.keys() | self.may_be_shifted_otherwise
        return frozenset(
            number
            for number, (system, axis) in _ORIGINS.items()
            if axis != 2
            and rotation_number(system) in turned
            and (shifted | unclear) & {*numbers_of(system)[:2]}
        )

    def expects(self, system: int) -> bool:
        """Melde, ob es ihn nicht wundert, wenn ein Programm selbst dieses System wählt."""
        both = {system, self.last_system} <= self.zeroed  # etwa zwei Schraubstöcke
        return self.last_system in {0, system} or both

    def confirming(self, now: ZeroPoints, asked: Iterable[int], uses: Sequence[SystemUse]) -> Known:
        """Nenne, was er kennt, wenn er ein Programm so startet.

        ``asked`` sind die Parameter, nach denen der Dialog gefragt hat, weil es auf sie ankommt.
        ``uses`` sind die Nullpunktsysteme, in denen es arbeitet, der Reihe nach.

        SAFETY: Nobody has shown him the rest. Stopped twice, a third program ran without a word
        with what the first had left behind.
        """
        asked, use_of = {*asked}, {use.system: use for use in uses}
        shifts, typed, unclear_shift = dict(self.shifts), dict(self.typed), {*self.unclear_shift}
        # SAFETY: Where this program does not go, he has not looked. It drills in Z only, and the
        # next one goes 45 mm beside the part in X.
        looked_at = {origin_number(use.system, axis) for use in uses for axis in use.axes}
        for number in looked_at if asked & {*SHIFTS} else ():
            # Der Dialog hat ihm für jedes dieser Systeme gesagt, wo die Null mit ihr liegt.
            system, axis = _ORIGINS[number]
            # SAFETY: He has seen the program work with it, even if it takes it back at its end and
            # then only parks. What it leaves then is not what the part was milled with (B-162).
            is_without = axis in use_of[system].never_with
            shifts[number] = 0.0 if is_without else now[SHIFTS[axis]]
            typed[system] = _agreeing(typed.get(system, ()), axis, shifts[number])
            unclear_shift.discard(number)
        elsewhere, unclear = {n for s in _SYSTEMS for n in numbers_of(s)}, {*self.unclear}
        for number in asked & looked_at:
            system, axis = _ORIGINS[number]
            behind = {*_carrying(number, now), *_carrying(number, self.points)}
            behind |= {rotation_number(system)} if axis != 2 else set()
            elsewhere -= behind
            # SAFETY: In a rotated system X and Y hang on the same numbers. It goes in X only, and
            # by learning these he would seem to have looked at Y as well.
            unclear |= behind & _ORIGINS.keys() if behind & now.changed_from(self.points) else set()
        known = replace(
            self,
            points=self.points.taking(asked - elsewhere, now),
            shifts=shifts,
            typed=typed,
            unclear=frozenset(unclear - (asked & looked_at)),
            unclear_shift=frozenset(unclear_shift),
            set_by_hand=frozenset(),
            go=None,
        )
        for system, use in use_of.items():
            # Auch das hat er gelesen: was in den übrigen Achsen gilt und was das Programm mit
            # G92.3 zurückholt. Danach denkt er vielleicht daran.
            if asked & {*SHIFTS}:
                told = (_shift_of(now),)
                for axis in use.axes:
                    told = _agreeing(told, axis, known.shift_in(system)[axis])
                known = known._and_typed(system, *told)
            if asked & {*SUSPENDED_SHIFTS}:
                known = known._and_typed(system, _shift_of(now, SUSPENDED_SHIFTS))
        if not use_of:
            return known
        if self.last_system in use_of and self.zeroed <= {self.last_system}:
            return replace(known, zeroed=frozenset())
        # SAFETY: Several vices prepared, or one confirmed that he had not used last. From now on
        # only what he sets after this start counts. Yesterday's zero point in the other vice is no
        # reason to start the program for it today.
        return replace(known, last_system=0, zeroed=frozenset())

    def starting_blindly(self, now: ZeroPoints) -> Known:
        """Nenne, was er kennt, wenn er ein Programm startet, von dem niemand sagen kann, was es
        benutzt.

        SAFETY: He was asked about everything, and his yes says nothing about a system in which the
        program may not even work. So nothing gets clear by it (B-163). But wherever something is
        different now, he may have seen the program work with it, and count on that next time.
        """
        changed = now.changed_from(self.points)
        moved = {
            number
            for number, (system, axis) in _ORIGINS.items()
            if number in changed or (axis != 2 and rotation_number(system) in changed)
        }
        known = replace(self, unclear=self.unclear | moved, set_by_hand=frozenset(), go=None)
        for system in _SYSTEMS:
            known = known._and_typed(system, _shift_of(now))
        return known

    def as_text(self) -> bytes:
        """Schreibe es auf, so wie LinuxCNC seine Parameter."""
        values = {
            **self.points.values,
            _SHIFT_COUNTS: 1.0,
            _LAST_SYSTEM: float(self.last_system),
            **{_ZEROED + system: float(system in self.zeroed) for system in _SYSTEMS},
            **{
                place + number: shift[axis]
                for number, (system, axis) in _ORIGINS.items()
                for place, shift in zip(_TYPED, self.typed_in(system), strict=False)
            },
            **{_SHIFTED + number: self.shifts.get(number, 0.0) for number in _ORIGINS},
            **{_UNCLEAR + number: float(number in self.unclear) for number in _ORIGINS},
            **{_UNCLEAR_SHIFT + number: float(number in self.unclear_shift) for number in _ORIGINS},
        }
        return b"".join(b"%d\t%.6f\n" % (number, values[number]) for number in sorted(values))

    @classmethod
    def from_text(cls, content: bytes) -> Known | None:
        """Lies es wieder. Fehlt das Ende, ist es nichts wert."""
        found = _parameters_in(content)
        if _UNCLEAR_SHIFT + max(_ORIGINS) not in found or _LAST_SYSTEM not in found:
            return None
        unclear, unclear_shift = (
            frozenset(number for number in _ORIGINS if found.get(place + number))
            for place in (_UNCLEAR, _UNCLEAR_SHIFT)
        )
        return cls(
            ZeroPoints.read(content),
            round(found[_LAST_SYSTEM]),
            frozenset(system for system in _SYSTEMS if found.get(_ZEROED + system)),
            shifts={number: found.get(_SHIFTED + number, 0.0) for number in _ORIGINS},
            typed={
                system: tuple(
                    _shift_in(system, {n: found[place + n] for n in numbers_of(system)[:3]})
                    for place in _TYPED
                    if place + origin_number(system, 0) in found
                )
                for system in _SYSTEMS
            },
            unclear=unclear,
            unclear_shift=unclear_shift,
        )


@dataclass(frozen=True)
class _Doing:
    """Etwas, das der Bediener setzt, und wie es davor stand."""

    act: Act
    start: ZeroPoints
    before: Known
    wrong_axes: frozenset[int]
    result: Literal["open", "done", "failed"] = "open"
    """``open``: LinuxCNC ist noch dabei, oder niemand weiß, wie weit es kam."""
    line: str | None = None
    """Unter dieser Kennung nennt der Maschinenprozess eine MDI-Zeile, die zu Ende ist."""

    def known(self, now: ZeroPoints) -> Known:
        """Nenne, was er kennt, wenn jetzt ``now`` gilt."""
        act, before = self.act, self.before
        if self.result == "failed":
            # Das hat ihm eine Meldung gesagt. Nur wo sich doch etwas geändert hat, ist es unklar.
            return before.doubting(act.only(now.changed_from(self.start), now), now)
        if self.result == "open":
            return before.working_in(act).doubting(act, now)
        unclear = before.unclear | before.unclear_shift
        unknown = self.start.changed_from(before.points) - {SYSTEM} | unclear
        is_doubtful = act.is_computed and bool(unknown)
        return before.after(act, now, self.wrong_axes, is_doubtful=is_doubtful)


class ZeroPointMemory:
    """Weiß, was der Bediener zuletzt gewählt, gesetzt oder bestätigt hat.

    Bei jedem Blick gilt ``now``, und ``finished`` ist die letzte MDI-Zeile, die bis zu ihrem Ende
    gelaufen ist.

    SAFETY: Both come from the same status. Together with older numbers, a line that has just come
    to its end would seem to have set those.
    """

    def __init__(self) -> None:
        # Der Service liest die Parameterdatei nebenher und führt zugleich Kommandos aus.
        self._lock = threading.Lock()
        self._known: Known | None = None
        self._begins_with: Callable[[ZeroPoints], Known] = Known.at_first
        """Damit beginnt er, solange noch nichts bekannt ist."""
        self._doing: _Doing | None = None
        """Das hat er zuletzt gesetzt."""
        self._set_aside: _Doing | None = None
        """Und das davor, falls LinuxCNC mit dem Letzten gar nicht erst beginnt."""
        self._followed: _Doing | None = None

    @property
    def known(self) -> Known | None:
        """Nenne, was der Bediener kennt, ``None`` vor dem ersten Blick."""
        with self._lock:
            return self._known

    def recall(self, known: Known | None, *, is_first_time: bool = False) -> None:
        """LinuxCNC beginnt neu. ``known`` stammt vom letzten Mal, ``None``: Es gibt keine Notiz.
        ``is_first_time``: Auch LinuxCNC hat hier noch nichts aufgeschrieben.

        SAFETY: Whatever is different then is not his doing. When it is ended in the middle of a
        program, LinuxCNC writes down what it has read ahead.
        """
        with self._lock:
            known = self._known or known
            self._known = known and replace(known, set_by_hand=frozenset(), go=None)
            self._doing = self._set_aside = self._followed = None
            self._begins_with = Known.at_first if is_first_time else Known.forgotten

    def look(self, now: ZeroPoints, finished: object = None) -> Known:
        """Nenne, was der Bediener kennt."""
        with self._lock:
            return self._look(now, finished)

    def follow(self, now: ZeroPoints, finished: object = None) -> None:
        """Nimm nebenher auf, was nach seiner letzten Handlung gilt."""
        self.look(now, finished)

    @property
    def is_behind(self) -> bool:
        """Melde, ob er etwas gesetzt hat, das der nächste Blick erst noch aufnehmen muss.

        Das kann auch sein, ohne dass sich dabei eine Zahl geändert hat.
        """
        with self._lock:
            return self._doing is not None and self._doing is not self._followed

    # ---- Was der Bediener tut --------------------------------------------------------------------
    # Zwischen ``begins`` und dem, was daraus wurde, darf nichts anderes beginnen.

    def begins(
        self, act: Act, now: ZeroPoints, wrong_axes: frozenset[int], finished: object = None
    ) -> Known:
        """Der Bediener setzt gleich etwas, noch gilt ``now``. Liefere, was er bis dahin kennt.

        SAFETY: From here on it counts as unclear. If the answer gets lost, it may be in force.
        """
        with self._lock:
            known = self._look(now, finished)
            self._set_aside = self._doing
            self._doing = _Doing(act, now, known, wrong_axes)
            self._known = self._doing.known(now)
            return known

    def refused(self) -> None:
        """LinuxCNC hat damit gar nicht erst begonnen. Es zählt weiter, was davor kam.

        SAFETY: That may still be on its way. A button on a second device, refused because the first
        was busy with „G52 X60“, made the memory forget that shift.
        """
        with self._lock:
            if self._doing is not None:
                self._known = self._doing.before
            self._doing, self._set_aside = self._set_aside, None

    def failed(self) -> None:
        """LinuxCNC hat es begonnen und nicht ausgeführt, und der Bediener weiß es."""
        self._ends(result="failed")

    def accepted(self, line: str | None) -> None:
        """Eine MDI-Zeile läuft. Dass sie zu Ende kam, sagt später erst ``finished``.

        SAFETY: „G4 P1 G92.1“, stopped in its pause, leaves the shift in force.
        """
        self._ends(line=line)

    def done(self) -> None:
        """LinuxCNC hat es ausgeführt. Das zählt auch, wenn sich dabei keine Zahl geändert hat."""
        self._ends(result="done")

    def program_begins(self) -> None:
        """Ein Start geht hinaus. Ab jetzt ändert vielleicht ein Programm, was sich ändert.

        SAFETY: Even if it fails. LinuxCNC reads ahead, and what stands far below is set by then.
        """
        with self._lock:
            self._doing, self._set_aside = None, self._doing
            self._known = self._known and replace(self._known, go=None)

    def confirm(self, known: Known) -> None:
        """Der Bediener hat ein Programm gestartet. Das kennt er jetzt, siehe ``confirming``."""
        with self._lock:
            self._known = known
            self._doing = self._set_aside = self._followed = None

    def _look(self, now: ZeroPoints, finished: object) -> Known:
        if self._known is None:
            self._known = self._begins_with(now)
        if self._doing is not None:
            self._followed = self._doing = _as_it_stands(self._doing, finished)
            # Jedes Mal neu ab dem Stand davor: Die Zahlen kommen manchmal erst später an.
            self._known = self._doing.known(now)
        return self._known

    def _ends(self, **result: Any) -> None:
        with self._lock:
            self._set_aside = None
            if self._doing is not None:  # Sonst hat LinuxCNC inzwischen neu begonnen.
                self._doing = replace(self._doing, **result)


def _as_it_stands(doing: _Doing, finished: object) -> _Doing:
    """Trage nach, dass seine MDI-Zeile zu Ende gelaufen ist."""
    if doing.line is None or doing.line != finished:
        return doing
    return replace(doing, result="done", line=None)


def _shift_for(number: int) -> int:
    """Nenne die Verschiebung, die einen Nullpunkt in seiner Achse bewegt."""
    return SHIFTS[_ORIGINS[number][1]]


def _carrying(number: int, now: ZeroPoints) -> tuple[int, ...]:
    """Nenne die Zahlen, an denen dieser Nullpunkt hängt. Gedreht hängen X und Y an beiden."""
    system, axis = _ORIGINS[number]
    return tuple(origin_number(system, one) for one in now.offsets(system).axes_together(axis))


def _half_named(act: Act, now: ZeroPoints, known: ZeroPoints) -> frozenset[int]:
    """Nenne die Nullpunkte gedrehter Systeme, von denen er nur eine der beiden Zahlen nennt.

    SAFETY: Both axes hang on both numbers there. „G10 L2 P1 X161“ moves the zero in Y as well, even
    if he has just set it with the tool. Whether the system is turned, or only for him, is the same.
    """
    pairs = [
        numbers_of(system)[:2]
        for system in _SYSTEMS
        if now[rotation_number(system)] or known[rotation_number(system)]
    ]
    return frozenset(number for pair in pairs if len(act.numbers & {*pair}) == 1 for number in pair)


def _is_reliable(
    number: int, now: ZeroPoints, known: ZeroPoints, wrong_axes: frozenset[int]
) -> bool:
    """Melde, ob die Null dort liegt, wo der Bediener sie gerade hinlegen wollte.

    SAFETY: „G10 L20“ calculates with the rotation and the tool offset that are in force. If a
    program has left them behind, the zero point is off as soon as they are gone. The shift is no
    matter here: Zero lies where he stands, and once the shift is gone, somebody is asked.
    """
    system, axis = _ORIGINS[number]
    if wrong_axes & now.offsets(system).axes_together(axis):
        return False
    return axis == 2 or _same(now, known, rotation_number(system))


def _shift_of(points: ZeroPoints, numbers: Sequence[int] = SHIFTS) -> Vector:
    x, y, z = (points[number] for number in numbers)
    return x, y, z


def _agreeing(shifts: Iterable[Vector], axis: int, value: float) -> tuple[Vector, ...]:
    """Setze in dieser Achse überall dasselbe ein. Dort hat er die Null gerade gesehen."""
    found = []
    for shift in shifts:
        x, y, z = (value if each == axis else old for each, old in enumerate(shift))
        found.append((x, y, z))
    return tuple(found)


def _shift_in(system: int, shifts: Mapping[int, float]) -> Vector:
    x, y, z = (shifts.get(origin_number(system, axis), 0.0) for axis in range(3))
    return x, y, z


def _with_each_shift(points: ZeroPoints, shifts: Mapping[int, float]) -> ZeroPoints:
    """Lege jeden Nullpunkt dorthin, wo mit seiner eigenen Verschiebung die Null läge."""
    values = dict(points.values)
    for system in _SYSTEMS:
        zero = replace(points.offsets(system), g92=_shift_in(system, shifts)).zero_point
        values |= {origin_number(system, axis): zero[axis] for axis in range(3)}
    return ZeroPoints({**values, **dict.fromkeys(SHIFTS, 0.0)})


def _is_nothing(value: float) -> bool:
    return abs(value) <= _SAME


def _is_close(one: Vector, other: Vector) -> bool:
    return all(_is_nothing(mine - theirs) for mine, theirs in zip(one, other, strict=True))


def _same(one: ZeroPoints, other: ZeroPoints, *numbers: int) -> bool:
    return all(abs(one[number] - other[number]) <= _SAME for number in numbers)


def _lines_in(content: bytes) -> dict[int, bytes]:
    return {int(number): value for number, value in _PARAMETER.findall(content)}


def _parameters_in(content: bytes) -> dict[int, float]:
    found: dict[int, float] = {}
    for number, value in _PARAMETER.findall(content):
        with suppress(ValueError):
            found[int(number)] = float(value)
    return found
