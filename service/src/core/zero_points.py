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
more than he may think of. Ten reviews found a gap in every rule that tried to guess what he means,
or that made an exception. So there is none. For each zero point the shift is remembered with which
he has last seen it: he has set it with the tool, or a program that he has confirmed has cut there
and has run to its end. Any shift that somebody types after that opens it again (``typed_since``),
in every system, even if the line changes nothing or is taken back. As long as it is open, somebody
is asked. That costs one question after every shift that is typed, and leaves none to guess.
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
_G92_IN: Final = 20_030
# SAFETY: Up to 140,000 other versions have used them for something else. If these change their
# meaning, they get new numbers. Read wrongly, an older note would hide a shift from the operator.
_TYPED: Final = (200_000, 210_000, 220_000)
"""Dahinter folgt je Nullpunkt seine Nummer in LinuxCNC. So viele merkt sich der Service je System,
und hier steht nur etwas, wenn es sie gibt."""
_SHIFTED: Final = 230_000
_UNCLEAR: Final = 240_000
_UNCLEAR_SHIFT: Final = 250_000
_TYPED_SINCE: Final = 260_000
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
    cuts: bool = True
    """Es fräst hier auch. Sonst fährt es nur im Eilgang, gerade nach oben oder parkt."""
    cuts_with: tuple[int, ...] = (0, 1, 2)
    """In diesen Achsen gilt dabei irgendwann die vom Start."""

    @property
    def ever_without(self) -> frozenset[int]:
        """Nenne die Achsen, in denen es irgendwann ohne die vom Start arbeitet."""
        return frozenset((*self.begins_without, *self.ends_without, *self.alternates))

    @property
    def never_with(self) -> frozenset[int]:
        """Nenne die Achsen, in denen es nie mit ihr arbeitet."""
        return frozenset(self.begins_without) & {*self.ends_without} - {*self.alternates}

    @property
    def never_cuts_with(self) -> frozenset[int]:
        """Nenne die Achsen, in denen es nie mit ihr fräst, auch wenn es mit ihr hochfährt. Fräst es
        hier gar nicht, zählt, wie es fährt."""
        if not self.cuts:
            return self.never_with
        return self.never_with | frozenset(self.axes) - {*self.cuts_with}

    def shows(self, axis: int, shift: float) -> bool:
        """Melde, ob man an seiner Arbeit sieht, wo die Null mit der Verschiebung vom Start liegt.

        SAFETY: Up in G54 and then off to the part in G55, it has shown nothing about the part in
        G54 (B-167). And if it takes a shift back before it cuts, it says nothing about the next
        program, which does not. Without any shift there is none to take back.
        """
        is_with_it = _is_nothing(shift) or axis not in self.never_cuts_with
        return self.cuts and axis in self.axes and is_with_it


_ANY_USE: Final = tuple(SystemUse(system, 1, is_chosen=False) for system in _SYSTEMS)
"""Ohne Vorschau weiß niemand, worin ein Programm arbeitet."""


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
    sets_shifts: frozenset[int] = frozenset()
    """Diese Verschiebungen setzt er. Die übrigen unter ``numbers`` nimmt er zurück."""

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
        return Act(
            self.system,
            numbers=self.numbers & {*changed},
            places=frozenset(places),
            sets_shifts=self.sets_shifts & {*changed},
        )


_ByHand = Mapping[int, tuple[Vector, ...]]
"""Je Nullpunktsystem Verschiebungen, die galten, nachdem er etwas eingegeben hatte, die letzte
zuerst.

SAFETY: Always all three axes together. Told to type „G52 X60 Y30“ because of two lines that were
never in force together, he would mill at a place that he has never thought of.
"""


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
    """Mit dieser Verschiebung hat er einen Nullpunkt zuletzt gesehen, nach dessen Nummer: Sie galt,
    als er ihn dorthin legte, wo er stand, oder er hat ein Programm bestätigt, das dort mit ihr
    fräst."""
    typed_since: frozenset[int] = frozenset()
    """Seither hat jemand eine eingegeben. Ob er dabei an dieses System dachte und was er danach
    erwartet, weiß niemand. Das bleibt so, bis er den Nullpunkt wieder sieht."""
    typed: _ByHand = field(default_factory=dict)
    """Und das waren die letzten davon, für den Satz im Dialog. Ob er fragt, hängt nicht daran."""
    g92_in: int = 0
    """In diesem System hat er zuletzt mit G92 gesagt, dass die Null hier liegt, und das gilt noch.
    0: in keinem."""
    unclear: frozenset[int] = frozenset()
    """Wo diese liegen, weiß er nicht sicher: Als er sie setzte oder drehte, galt noch anderes, oder
    LinuxCNC kam damit vielleicht nicht bis zum Ende."""
    only_read: frozenset[int] = frozenset()
    """Dass diese woanders liegen, stand in einem Dialog, und er hat ja gesagt. Gesehen hat er es
    nicht. Vielleicht rechnet er jetzt damit, vielleicht weiter mit der Stelle davor."""
    unclear_shift: frozenset[int] = frozenset()
    """Und ob bei diesen eine Verschiebung gilt: Seine letzte Zeile dazu lief vielleicht nicht bis
    zum Ende, oder sie rechnete mit etwas, das er nicht sieht."""
    set_by_hand: frozenset[int] = field(default=frozenset(), compare=False)
    """Diese Nullpunkte hat er seit dem letzten Start gesetzt. Das steht nicht in der Datei."""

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
        object.__setattr__(self, "only_read", self.only_read - self.unclear)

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
        return replace(
            cls.at_first(now),
            unclear=everything,
            unclear_shift=everything,
            typed_since=everything,
        )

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
        numbers = {*self.shifts} | self.typed_since | self.unclear_shift
        return frozenset(_ORIGINS[number][0] for number in numbers)

    def shift_in(self, system: int) -> Vector:
        """Nenne die Verschiebung, mit der er dieses System zuletzt gesehen hat."""
        return _shift_in(system, self.shifts)

    def typed_in(self, system: int) -> tuple[Vector, ...]:
        """Nenne jede andere, die er seither vielleicht dafür eingegeben hat, die letzte zuerst."""
        return self.typed.get(system, ())

    @property
    def belief(self) -> ZeroPoints:
        """Nenne den Stand, an den er denkt, siehe ``shifted`` und ``trusted``."""
        return self.shifted(self.trusted.taking(SUSPENDED_SHIFTS, ZeroPoints()))

    def shifted(self, points: ZeroPoints) -> ZeroPoints:
        """Rechne in jeden Nullpunkt die Verschiebung ein, mit der er ihn zuletzt gesehen hat.

        SAFETY: Where somebody has typed one since, or where it is unclear which shall hold, he may
        think of any. Zero surely lies elsewhere then, and somebody is asked.
        """
        unsure = self.typed_since | self.unclear_shift
        return _with_each_shift(points, self.shifts).with_elsewhere(unsure)

    @property
    def trusted(self) -> ZeroPoints:
        """Wie ``points``, nur liegt sicher woanders, was unklar ist oder was er nur gelesen hat.

        SAFETY: Otherwise a zero point that is off by the length of another tool, but happens to
        have the same number as before, would count as right.
        """
        return self.points.with_elsewhere(self.unclear | self.only_read)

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

    def opened_by(self, act: Act) -> frozenset[int]:
        """Nenne die Nullpunkte, bei denen er nach diesem Satz an eine andere Verschiebung denken
        kann.

        SAFETY: That is all of them, whatever the line does. „G52 X60“ for the second part, with the
        same shift still in force when he zeroed the first: Nothing changes, and it drilled into the
        first part once more (B-166). Only who takes a shift back and has never seen the zero point
        with one knows as much as before. Otherwise following the advice of the dialog would bring
        the next question.
        """
        return frozenset(
            number
            for number in _ORIGINS
            if (shift := _shift_for(number)) in act.sets_shifts
            or (shift in act.numbers and number in self.shifts)
        )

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
            self,
            unclear=self.unclear | act.zeroes | hangs_on_it | turned,
            unclear_shift=self.unclear_shift | named,
            typed_since=self.typed_since | self.opened_by(act),
            g92_in=0 if named else self.g92_in,
        )

    def after(
        self, act: Act, now: ZeroPoints, wrong_axes: frozenset[int], *, is_doubtful: bool
    ) -> Known:
        """Nenne, was er kennt, wenn er das gesetzt hat und jetzt ``now`` gilt.

        SAFETY: In ``wrong_axes`` the offset of another tool is in force. A zero point set there is
        off by the difference, and the next G43 plunges the tool. ``is_doubtful``: His line
        calculates with numbers that are not the ones he knows. What comes out, he does not see.
        """
        known = self.working_in(act).meaning(act)
        if is_doubtful:
            return known.doubting(act, now)
        points = known.points.taking(act.numbers, now)
        named = act.numbers & _ORIGINS.keys()
        shifts = {number: shift for number, shift in self.shifts.items() if number not in named}
        unclear = {*(self.unclear | self._turned_away(points)) - act.numbers}
        unclear |= _half_named(act, now, points)
        only_read = {*self.only_read - act.numbers}
        if act.numbers & {*SHIFTS}:
            known = known._having_typed(act, _shift_of(points))
        # SAFETY: He names the number of an origin (G10 L2). Then he knows it without a shift, or he
        # adds the one he counted on so far. Nobody can tell, so somebody is asked.
        typed_since = {*(self.typed_since | self.opened_by(act) | named & self.shifts.keys())}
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
            for doubts in (unclear, only_read, unclear_shift, typed_since):
                doubts.discard(number)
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
            only_read=frozenset(only_read),
            unclear_shift=frozenset(unclear_shift),
            typed_since=frozenset(typed_since),
        )

    def _having_typed(self, act: Act, believed: Vector) -> Known:
        """Er hat eine Verschiebung eingegeben, und ``believed`` gilt jetzt, soweit er weiß.
        Schreibe für den Dialog auf, woran er in jedem System außer der gesehenen denken kann."""
        known = replace(
            self,
            # Seine Zeile lief bis zum Ende. Was sie nennt, gilt jetzt.
            unclear_shift=frozenset(
                number for number in self.unclear_shift if _shift_for(number) not in act.numbers
            ),
            g92_in=act.system if act.is_g92 else 0,
        )
        for system in _SYSTEMS:
            seen, before = self.shift_in(system), self.typed_in(system)
            x, y, z = (
                # Wovon er nie etwas eingegeben hat, davon weiß er vielleicht nichts.
                shift
                if SHIFTS[axis] in act.numbers
                or any(_is_nothing(shift - other[axis]) for other in before)
                else seen[axis]
                for axis, shift in enumerate(believed)
            )
            known = known._and_typed(system, (x, y, z))
        return known

    def _and_typed(self, system: int, shift: Vector) -> Known:
        """Merke dir für den Dialog auch diese. Es ist nur Platz für die letzten."""
        if _is_close(shift, self.shift_in(system)):
            return self
        others = [each for each in self.typed_in(system) if not _is_close(each, shift)]
        return replace(self, typed={**self.typed, system: (shift, *others)[: len(_TYPED)]})

    def _turned_away(self, points: ZeroPoints) -> frozenset[int]:
        """Nenne, was sich bewegt, wenn er Nullpunktsysteme so dreht wie dort.

        SAFETY: LinuxCNC turns around the origin and takes the shift along. So a zero that he knows
        shifted goes away from its place, by 15 mm for 60 mm and 15 degrees. That holds even if a
        program has already taken the shift back. And what was unclear in one axis is so in both.
        """
        turned = points.changed_from(self.points)
        unclear = self.unclear | self.only_read | self.unclear_shift
        shifted = self.shifts.keys() | self.typed_since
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
        """Nenne, was er kennt, wenn er ein Programm so startet und es bis zu seinem Ende läuft.

        ``asked`` sind die Parameter, nach denen der Dialog gefragt hat, weil es auf sie ankommt.
        ``uses`` sind die Nullpunktsysteme, in denen es arbeitet, der Reihe nach.

        SAFETY: Nobody has shown him the rest. Stopped twice, a third program ran without a word
        with what the first had left behind.
        """
        asked, known = {*asked}, self
        if asked & {*SHIFTS} & now.changed_from(self.points):
            # Es ist nicht mehr die, mit der er die Null gezeigt hat.
            known = replace(known, g92_in=0)
        for use in uses if asked & {*SHIFTS} else ():
            # Der Dialog hat ihm für jedes dieser Systeme gesagt, wo die Null mit ihr liegt.
            known = known._having_read(use, _shift_of(now))
        # SAFETY: Where this program does not cut, he has not looked. It drills in Z only, and the
        # next one goes 45 mm beside the part in X.
        looked_at = {
            origin_number(use.system, axis) for use in uses if use.cuts for axis in use.axes
        }
        elsewhere, unclear = {n for s in _SYSTEMS for n in numbers_of(s)}, {*self.unclear}
        for number in asked & looked_at:
            behind = self._behind(number, now)
            elsewhere -= behind
            # SAFETY: In a rotated system X and Y hang on the same numbers. It goes in X only, and
            # by learning these he would seem to have looked at Y as well.
            unclear |= behind & _ORIGINS.keys() if behind & now.changed_from(self.points) else set()
        known = replace(
            known,
            points=self.points.taking(asked - elsewhere, now),
            unclear=frozenset(unclear - (asked & looked_at)),
            # Was ihm der Dialog sonst noch gesagt hat, hat er nur gelesen.
            only_read=(self.only_read | self._told(now, asked)) - (asked & looked_at),
            set_by_hand=frozenset(),
        )
        for use in uses if asked & {*SUSPENDED_SHIFTS} else ():
            # Was das Programm mit G92.3 zurückholt, hat er auch gelesen.
            known = known._may_count_on(use.system, _shift_of(now, SUSPENDED_SHIFTS))
        works_in = {use.system for use in uses if use.cuts} or {use.system for use in uses}
        if not works_in:
            return known
        if self.last_system in works_in and self.zeroed <= {self.last_system}:
            return replace(known, zeroed=frozenset())
        # SAFETY: Several vices prepared, or one confirmed that he had not used last. From now on
        # only what he sets after this start counts. Yesterday's zero point in the other vice is no
        # reason to start the program for it today.
        return replace(known, last_system=0, zeroed=frozenset())

    def _behind(self, number: int, now: ZeroPoints) -> set[int]:
        """Nenne alle Zahlen, an denen die Lage dieses Nullpunkts hängt, für ihn oder jetzt."""
        system, axis = _ORIGINS[number]
        turns_with = {rotation_number(system)} if axis != 2 else set()
        return {*_carrying(number, now), *_carrying(number, self.points)} | turns_with

    def _having_read(self, use: SystemUse, shift: Vector) -> Known:
        """Er startet ein Programm und hat gelesen, wo in diesem System die Null liegt. ``shift``
        gilt beim Start."""
        shifts, typed = dict(self.shifts), self.typed_in(use.system)
        seen = {axis for axis in range(3) if use.shows(axis, shift[axis])}
        for axis in seen:
            shifts[origin_number(use.system, axis)] = shift[axis]
            typed = _agreeing(typed, axis, shift[axis])
        numbers = {origin_number(use.system, axis) for axis in seen}
        known = replace(
            self,
            shifts=shifts,
            typed={**self.typed, use.system: typed},
            unclear_shift=self.unclear_shift - numbers,
            typed_since=self.typed_since - numbers,
        )
        # Auch von den übrigen Achsen hat er gelesen, was gilt.
        return known._has_read_about(use, shift)

    def _has_read_about(self, use: SystemUse, shift: Vector) -> Known:
        """Er hat gelesen, was beim Start gilt und was dieses Programm davon zurücknimmt. Danach
        rechnet er mit dem einen oder dem anderen."""
        x, y, z = (0.0 if axis in use.leaves_without else shift[axis] for axis in range(3))
        return self._may_count_on(use.system, (x, y, z))._may_count_on(use.system, shift)

    def _may_count_on(self, system: int, shift: Vector) -> Known:
        """Von dieser Verschiebung hat er gelesen. Danach rechnet er vielleicht mit ihr."""
        others = {
            origin_number(system, axis)
            for axis, seen in enumerate(self.shift_in(system))
            if not _is_nothing(shift[axis] - seen)
        }
        known = replace(self, typed_since=self.typed_since | others)
        return known._and_typed(system, shift)

    def after_a_restart(self) -> Known:
        """Nenne, was er kennt, wenn LinuxCNC neu beginnt.

        SAFETY: A shift stays in force. With other controls G52 ends with the power, and he may
        count on that. So he is asked once more in every system that it moves.
        """
        moved = {n for n in _ORIGINS if not _is_nothing(self.points[_shift_for(n)])}
        return replace(
            self,
            typed_since=self.typed_since | moved | self.shifts.keys(),
            set_by_hand=frozenset(),
        )

    def having_read(
        self,
        now: ZeroPoints,
        asked: Iterable[int] = NUMBERS,
        uses: Sequence[SystemUse] = _ANY_USE,
    ) -> Known:
        """Nenne, was er kennt, wenn er nur weiß, was im Dialog stand. Der hat nach ``asked``
        gefragt, und das Programm arbeitet in ``uses``. Was hier fehlt, ist ohne Vorschau alles.

        SAFETY: He has said yes, and nobody can tell what he has seen after that. Without a preview
        the program may not even work in the system he was asked about (B-163). And he may have
        stopped it, because the tool went somewhere else or before it came to the second vice
        (B-169). So nothing gets clear by it. But wherever something is different now, he may count
        on that next time.
        """
        asked = {*asked}
        only_read = self.only_read | self._told(now, asked)
        known = replace(self, only_read=only_read, set_by_hand=frozenset())
        for use in uses if asked & {*SHIFTS} else ():
            known = known._has_read_about(use, _shift_of(now))
        for use in uses if asked & {*SUSPENDED_SHIFTS} else ():
            known = known._may_count_on(use.system, _shift_of(now, SUSPENDED_SHIFTS))
        return known

    def _told(self, now: ZeroPoints, asked: Collection[int]) -> frozenset[int]:
        """Nenne die Nullpunkte, von denen ihm der Dialog sagt, dass sie woanders liegen."""
        changed = now.changed_from(self.points)
        return frozenset(n for n in _ORIGINS if n in asked and self._behind(n, now) & changed)

    def as_text(self) -> bytes:
        """Schreibe es auf, so wie LinuxCNC seine Parameter."""
        values = {
            **self.points.values,
            _SHIFT_COUNTS: 1.0,
            _LAST_SYSTEM: float(self.last_system),
            _G92_IN: float(self.g92_in),
            **{_ZEROED + system: float(system in self.zeroed) for system in _SYSTEMS},
            **{
                place + number: shift[axis]
                for number, (system, axis) in _ORIGINS.items()
                for place, shift in zip(_TYPED, self.typed_in(system), strict=False)
            },
            **{_SHIFTED + number: self.shifts.get(number, 0.0) for number in _ORIGINS},
            # Was er nur gelesen hat, ist nach einem Neustart auch nur unklar.
            **{_UNCLEAR + n: float(n in self.unclear | self.only_read) for n in _ORIGINS},
            **{_UNCLEAR_SHIFT + number: float(number in self.unclear_shift) for number in _ORIGINS},
            **{_TYPED_SINCE + number: float(number in self.typed_since) for number in _ORIGINS},
        }
        return b"".join(b"%d\t%.6f\n" % (number, values[number]) for number in sorted(values))

    @classmethod
    def from_text(cls, content: bytes) -> Known | None:
        """Lies es wieder. Fehlt das Ende, ist es nichts wert."""
        found = _parameters_in(content)
        if _TYPED_SINCE + max(_ORIGINS) not in found or _LAST_SYSTEM not in found:
            return None
        unclear, unclear_shift, typed_since = (
            frozenset(number for number in _ORIGINS if found.get(place + number))
            for place in (_UNCLEAR, _UNCLEAR_SHIFT, _TYPED_SINCE)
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
            typed_since=typed_since,
            g92_in=round(found.get(_G92_IN, 0.0)),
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
        unclear = before.unclear | before.only_read | before.unclear_shift
        unknown = self.start.changed_from(before.points) - {SYSTEM} | unclear
        is_doubtful = act.is_computed and bool(unknown)
        return before.after(act, now, self.wrong_axes, is_doubtful=is_doubtful)


@dataclass(frozen=True)
class Confirmed:
    """Ein Programm, wie der Bediener es im Dialog bestätigt hat.

    SAFETY: What he has read is not what he has seen. If he stops it, because the tool goes
    somewhere else or before it comes to the second vice, the next start has to ask again (B-169).
    """

    learned: Known
    """Das kennt er, wenn es bis zu seinem Ende gelaufen ist, siehe ``Known.confirming``."""
    until_then: Known
    """Und das bis dahin, siehe ``Known.having_read``."""
    line: str | None = None
    """Unter dieser Kennung nennt es der Maschinenprozess, wenn es zu Ende gelaufen ist."""
    result: Literal["open", "done"] = "open"

    def known(self, _: ZeroPoints) -> Known:
        """Nenne, was er davon weiß."""
        return self.learned if self.result == "done" else self.until_then


class ZeroPointMemory:
    """Weiß, was der Bediener zuletzt gewählt, gesetzt oder bestätigt hat.

    Bei jedem Blick gilt ``now``, und ``finished`` ist die MDI-Zeile oder das Programm, das zuletzt
    bis zu seinem Ende gelaufen ist.

    SAFETY: Both come from the same status. Together with older numbers, a line that has just come
    to its end would seem to have set those.
    """

    def __init__(self) -> None:
        # Der Service liest die Parameterdatei nebenher und führt zugleich Kommandos aus.
        self._lock = threading.Lock()
        self._known: Known | None = None
        self._begins_with: Callable[[ZeroPoints], Known] = Known.at_first
        """Damit beginnt er, solange noch nichts bekannt ist."""
        self._doing: _Doing | Confirmed | None = None
        """Das hat er zuletzt gesetzt oder gestartet."""
        self._set_aside: _Doing | Confirmed | None = None
        """Und das davor, falls LinuxCNC mit dem Letzten gar nicht erst beginnt."""
        self._before: Known | None = None
        """So viel kannte er bis dahin."""
        self._followed: _Doing | Confirmed | None = None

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
            self._known = known and known.after_a_restart()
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
            self._set_aside, self._doing = self._doing, _Doing(act, now, known, wrong_axes)
            self._before, self._known = known, self._doing.known(now)
            return known

    def refused(self) -> None:
        """LinuxCNC hat damit gar nicht erst begonnen. Es zählt weiter, was davor kam.

        SAFETY: That may still be on its way. A button on a second device, refused because the first
        was busy with „G52 X60“, made the memory forget that shift.
        """
        with self._lock:
            if self._doing is not None:  # Sonst hat LinuxCNC inzwischen neu begonnen.
                self._known = self._before
            self._doing, self._set_aside = self._set_aside, None

    def failed(self) -> None:
        """LinuxCNC hat es begonnen und nicht ausgeführt, und der Bediener weiß es."""
        self._ends(result="failed")

    def accepted(self, line: str | None) -> None:
        """Eine MDI-Zeile oder ein Programm läuft. Dass es zu Ende kam, sagt später erst
        ``finished``. Ohne Kennung kam die Antwort nicht an, und das erfährt niemand.

        SAFETY: „G4 P1 G92.1“, stopped in its pause, leaves the shift in force.
        """
        self._ends(line=line)

    def done(self) -> None:
        """LinuxCNC hat es ausgeführt. Das zählt auch, wenn sich dabei keine Zahl geändert hat."""
        self._ends(result="done")

    def program_begins(self, started: Confirmed) -> None:
        """Ein Start geht hinaus. Ab jetzt ändert vielleicht ein Programm, was sich ändert.

        SAFETY: Even if it fails. LinuxCNC reads ahead, and what stands far below is set by then.
        """
        with self._lock:
            self._set_aside, self._doing = self._doing, started
            self._before, self._known = self._known, started.until_then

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


def _as_it_stands(doing: _Doing | Confirmed, finished: object) -> _Doing | Confirmed:
    """Trage nach, dass seine MDI-Zeile oder sein Programm zu Ende gelaufen ist."""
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
