"""Welche Nullpunkte der Bediener kennt, und was seither daran anders ist (ADR-0026, ADR-0037).

Ein Programm kann alles verstellen, wovon aus LinuxCNC eine Stelle misst: das gewählte
Nullpunktsystem, jeden Nullpunkt samt Drehung, eine Verschiebung mit G52 oder G92 und die festen
Stellen von G28 und G30. Nach einem „Stopp“ bleibt es so stehen, am Ende des Programms alles außer
der Wahl des Systems. Das nächste Programm führe damit los, vielleicht quer durchs Teil (B-124).

SAFETY: The numbers do not tell who has set them, and a typed line does not tell what somebody
expects of it. With other controls „G91 G10 L2 P1 Y-0.2“ moves the origin by 0.2 mm, here it moves
it to -0.2 (B-173). So nothing is guessed. A zero point is known if he has set it with a button,
where the tool stands, or if a program that he has confirmed has cut there and has run to its end.
Whatever else is different is one question, and so is every line about zero points that somebody
has typed, even if no number has changed. A program that zeroes itself with G92 counts like that.

SAFETY: A shift is never part of what he knows. G52 and G92 move all the systems at once, and what
somebody means by it, eleven reviews could not settle: Every rule had a gap. So no program starts
while it would go somewhere else because of one (``core.zero_questions``).
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from itertools import product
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
# SAFETY: Up to 140,000 and at 230,000 and 250,000 other versions have used them for something else.
# If these change their meaning, they get new numbers. Read wrongly, an older note would hide a
# question from the operator.
_SHIFTS_NAMED: Final = (200_000, 210_000, 220_000)
"""Dahinter folgt je Nullpunkt seine Nummer in LinuxCNC. So viele merkt sich der Service je System,
und hier steht nur etwas, wenn es sie gibt."""
_UNCLEAR: Final = 240_000
_MAYBE_SHIFTED: Final = 260_000
_DOUBTED: Final = 270_000
_MAYBE_IN: Final = 280_000
"""Dahinter folgt je Nullpunktsystem eine Nummer."""
Doubt = Literal["power", "axes", "older", "restored"]
"""Warum niemand mehr sicher sagen kann, ob ein Nullpunkt stimmt: Der Rechner ging aus, ohne dass
die Steuerung beendet war, im Profil sind Achsen geändert, zwischendurch lief eine ältere Fassung
(ADR-0030), oder er stammt aus einer Sicherung (ADR-0033)."""
_DOUBTS: Final[Mapping[Doubt, float]] = {"power": 2.0, "axes": 3.0, "older": 4.0, "restored": 5.0}
"""Das steht in der Notiz statt der 1. Eine ältere Fassung liest es genauso als „unklar“."""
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
_ANY_SHIFTS: Final = (*SHIFTS, *SUSPENDED_SHIFTS)
FIXED_PLACES: Final = {
    code: tuple(fixed_place_number(code, axis) for axis in range(3)) for code in (28, 30)
}
_SYSTEMS: Final = range(1, len(COORDINATE_SYSTEMS) + 1)
_ORIGINS: Final = {
    origin_number(system, axis): (system, axis) for system in _SYSTEMS for axis in range(3)
}
_FIXED: Final = frozenset((*FIXED_PLACES[28], *FIXED_PLACES[30]))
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

    @property
    def systems_in_use(self) -> tuple[int, ...]:
        """Nenne die Nullpunktsysteme, in denen etwas anderes als 0 steht, 1 für G54."""
        return tuple(s for s in _SYSTEMS if any(self[number] for number in numbers_of(s)))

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

    @property
    def shift(self) -> Vector:
        """Nenne die Verschiebung durch G52 oder G92, die gilt."""
        return _vector(self, SHIFTS)

    @property
    def suspended_shift(self) -> Vector:
        """Nenne eine, die mit G92.2 ausgesetzt ist. G92.3 holt sie zurück."""
        return _vector(self, SUSPENDED_SHIFTS)

    @property
    def is_shifted(self) -> bool:
        """Melde, ob eine gilt oder ausgesetzt ist."""
        return any(abs(self[number]) > _SAME for number in _ANY_SHIFTS)

    @property
    def without_shift(self) -> ZeroPoints:
        """Nenne denselben Stand nach „G92.1“."""
        return self.taking(_ANY_SHIFTS, ZeroPoints())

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
        """Schiebe diese Nullpunkte und festen Stellen dorthin, wo sicher keine liegt.

        SAFETY: Each system by a distance of its own. „G92 X0“ in G54 and then G55: Such a program
        depends only on how far the two are apart, and moved alike they would seem to be right.
        """
        points = self
        for number in numbers:
            if number in _FIXED:
                there = {number: points[number] + ELSEWHERE_MM}
                points = ZeroPoints({**points.values, **there})
            else:
                points = points.moved(number, ELSEWHERE_MM * _ORIGINS[number][0])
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
    axes: tuple[int, ...] = (0, 1, 2)
    """Diese Achsen, 0 für X, fährt es darin an Stellen, für die der Nullpunkt zählt."""
    cuts: bool = True
    """Es fräst hier auch. Sonst fährt es nur im Eilgang, gerade nach oben oder parkt."""
    not_cut: tuple[int, ...] = ()
    """Mit diesen seiner Achsen aber nicht. An eine Stelle hier kamen sie nur beim Anfahren."""

    @property
    def cut_axes(self) -> tuple[int, ...]:
        """Nenne die Achsen, mit denen es hier fräst."""
        return tuple(axis for axis in self.axes if self.cuts and axis not in self.not_cut)


@dataclass(frozen=True)
class LastingShift:
    """Eine Verschiebung aus einem Programm, mit der danach vielleicht noch jemand rechnet."""

    axes: tuple[int, ...] = (0, 1, 2)
    shift: Vector | None = None
    """``None``: Niemand weiß, um wie viel."""


@dataclass(frozen=True)
class Act:
    """Was der Bediener mit einem Knopf oder einer getippten Zeile an Nullpunkten setzt."""

    system: int
    """In diesem Nullpunktsystem arbeitet er dabei, 1 ist G54."""
    chooses_system: bool = False
    places: frozenset[int] = frozenset()
    """Diese Nullpunkte legt er dorthin, wo das Werkzeug gerade steht."""
    numbers: frozenset[int] = frozenset()
    """Und von diesen nennt er die Zahl (G10 L2), auch von einer Drehung."""
    fixed: frozenset[int] = frozenset()
    """Diese festen Stellen legt er hierher (G28.1, G30.1)."""
    is_typed: bool = False
    sets_shift: bool = False
    """Er setzt eine Verschiebung, oder der Zeile ist nicht anzusehen, ob sie es tut."""
    takes_shift_back: bool = False

    @property
    def origins(self) -> frozenset[int]:
        """Nenne alle Nullpunkte, die er vielleicht setzt, gleich auf welche Weise."""
        return self.places | self.numbers & _ORIGINS.keys()

    @property
    def sets_in(self) -> int:
        """In diesem System setzt er sicher einen. 0: in keinem, oder niemand weiß, in welchem."""
        systems = {_ORIGINS[number][0] for number in self.origins}
        return systems.pop() if len(systems) == 1 else 0


@dataclass(frozen=True)
class Known:
    """Was der Bediener kennt. Eine Verschiebung ist nie dabei."""

    points: ZeroPoints
    """Dort liegen die Nullpunkte und festen Stellen, soweit er weiß. Das System ist das, mit dem er
    rechnet, wenn ein Programm selbst keines wählt."""
    last_system: int = 0
    """Dieses hat er zuletzt gewählt oder darin einen Nullpunkt gesetzt. 0: Seither hat er ein
    Programm bestätigt, das in einem anderen arbeitet."""
    zeroed: frozenset[int] = frozenset()
    """In diesen hat er seit dem letzten Start Nullpunkte gesetzt."""
    maybe_in: frozenset[int] = frozenset()
    """Mit einem von diesen rechnet er vielleicht auch: Als er es wählte, kam eine Fehlermeldung,
    oder niemand weiß, wie weit es kam."""
    unclear: frozenset[int] = frozenset()
    """Wo diese liegen, weiß er nicht sicher: Als er sie setzte, galt noch anderes, oder LinuxCNC
    kam damit vielleicht nicht bis zum Ende."""
    doubted: frozenset[int] = frozenset()
    """Seit er diese zuletzt gesehen hat, stand in einem Dialog oder in einer Zeile in MDI (G10)
    etwas anderes. Vielleicht rechnet er jetzt damit, vielleicht weiter mit der Stelle davor."""
    maybe_shifted: frozenset[int] = frozenset()
    """Seit er diese zuletzt gesehen hat, hat jemand in MDI eine Verschiebung eingegeben oder
    zurückgenommen, oder ein Programm hat selbst genullt. An welches System er dabei dachte und was
    er danach erwartet, weiß niemand."""
    shifts: Mapping[int, tuple[Vector, ...]] = field(default_factory=dict)
    """Und um diese ging es dabei, je System, die letzte zuerst. Ob er fragt, hängt nicht daran."""
    why: Mapping[int, Doubt] = field(default_factory=dict)
    """Was ihm zu diesen unklaren oder bezweifelten der Dialog als Grund nennt. Auch daran hängt
    keine Frage."""
    set_by_hand: frozenset[int] = field(default=frozenset(), compare=False)
    """Diese Nullpunkte hat er seit dem letzten Start gesetzt. Das steht nicht in der Datei."""

    def __post_init__(self) -> None:
        still_open = {_ORIGINS[number][0] for number in self.maybe_shifted}
        shifts = {s: some for s, some in self.shifts.items() if some and s in still_open}
        object.__setattr__(self, "points", self.points.without_shift)
        object.__setattr__(self, "doubted", self.doubted - self.unclear)
        object.__setattr__(self, "shifts", shifts)
        in_doubt = self.unclear | self.doubted
        why = {number: doubt for number, doubt in self.why.items() if number in in_doubt}
        object.__setattr__(self, "why", why)

    @classmethod
    def forgotten(cls, now: ZeroPoints) -> Known:
        """Er kannte einmal etwas, aber die Notiz dazu ist weg oder von einer anderen Fassung.

        SAFETY: Then nobody can tell what of ``now`` a program has moved. Taken for known, the next
        one drilled 45 mm off without a question, after an update of the service (B-164).
        """
        everything = frozenset(_ORIGINS)
        return replace(cls.at_first(now), unclear=everything, maybe_shifted=everything)

    @classmethod
    def at_first(cls, now: ZeroPoints) -> Known:
        """LinuxCNC läuft hier zum ersten Mal.

        SAFETY: Whether a rotation or another system is anybody's intention, nobody can tell.
        """
        return cls(now.taking((SYSTEM, *map(rotation_number, _SYSTEMS)), ZeroPoints()))

    def in_doubt(self, why: Doubt) -> Known:
        """Nenne, was er kennt, wenn keine Stelle mehr sicher ist. Er bestätigt jede einmal."""
        return replace(
            self,
            unclear=frozenset(_ORIGINS),
            doubted=self.doubted | _FIXED,
            why={**self.why, **dict.fromkeys((*_ORIGINS, *_FIXED), why)},
        )

    @property
    def trusted(self) -> ZeroPoints:
        """Wie ``points``, nur liegt sicher woanders, was unklar ist oder woran er zweifeln kann.

        SAFETY: Otherwise a zero point that has the same number as before would count as right.
        """
        return self.points.with_elsewhere(self.unclear | self.doubted)

    @property
    def beliefs(self) -> tuple[ZeroPoints, ...]:
        """Nenne, womit er rechnet. Ohne eine Frage startet ein Programm nur, wenn es von jedem
        dieser Stände aus denselben Weg fährt wie von hier."""
        belief = self.points.with_elsewhere(self.unclear | self.doubted | self.maybe_shifted)
        return tuple(belief.with_system(system) for system in self.systems)

    @property
    def systems(self) -> tuple[int, ...]:
        """Nenne die Nullpunktsysteme, mit denen er rechnet, wenn ein Programm keines wählt."""
        return tuple(dict.fromkeys((self.points.system, *sorted(self.maybe_in))))

    # ---- Was er setzt ----------------------------------------------------------------------------

    def working_in(self, act: Act, *, is_done: bool) -> Known:
        """Merke dir nur, in welchem Nullpunktsystem er damit arbeitet.

        SAFETY: He stops „G55 G1 X60“ on its way, or it fails at the limit, and G55 is in force all
        the same. Or he stops „G4 P5 G55“ before it is. He may count on either (B-177).
        """
        last = act.system if act.chooses_system else act.sets_in
        known = replace(
            self, last_system=last or self.last_system, zeroed=self.zeroed | {act.sets_in} - {0}
        )
        if not act.chooses_system:
            return known
        if not is_done:
            return replace(known, maybe_in=self.maybe_in | {act.system})
        return known.reckoning_with(act.system)

    def reckoning_with(self, system: int) -> Known:
        """Er meint sicher dieses Nullpunktsystem, wenn ein Programm keines wählt."""
        return replace(self, points=self.points.with_system(system), maybe_in=frozenset())

    def zeroing(self, act: Act, now: ZeroPoints, *, is_told: bool) -> Known:
        """Er hat Nullpunkte mit einem Knopf dorthin gelegt, wo das Werkzeug steht.

        SAFETY: „G10 L20“ calculates with the rotation that is in force. If a program has left it
        behind, the zero point is off as soon as it is gone. A shift is gone before, the button sees
        to that. But if somebody has typed one, he may think that it still comes on top (B-171).
        ``is_told``: Only after the start dialog has said that programs go without it, he knows.
        """
        set_by_hand = self.set_by_hand | act.places
        here = {origin_number(act.system, axis) for axis in range(3)}
        points, unclear, doubted = self.points, {*self.unclear}, {*self.doubted}
        for number in act.places:
            system, axis = _ORIGINS[number]
            if axis != 2 and not _same(now, points, rotation_number(system)):
                unclear.add(number)
                continue
            points = points.with_place(number, now)
            unclear.discard(number)
            doubted.discard(number)
        known = replace(
            self,
            points=points,
            unclear=frozenset(unclear),
            doubted=frozenset(doubted),
            maybe_shifted=self.maybe_shifted - act.places if is_told else self.maybe_shifted,
            set_by_hand=set_by_hand,
        )
        # Alle drei Achsen gerade hier genullt: Dieses meint er, auch wenn er es nie wählte.
        return known.reckoning_with(act.system) if here <= set_by_hand else known

    def typing(self, act: Act, before: ZeroPoints, now: ZeroPoints, *, is_told: bool) -> Known:
        """Er hat eine Zeile eingegeben. ``before`` galt davor, und jetzt gilt ``now``.

        SAFETY: Whatever it does to zero points, the next start asks. Even if it has not come to its
        end, if it has changed nothing, and if he takes it back at once: He tidies up „an old G92“,
        and his own G52 is gone with it (B-165). ``is_told``: Only who takes back the very shift
        that the start dialog has just named knows that there is none any more. Otherwise following
        its advice would bring the next question.

        SAFETY: „G10 L20 P1 X-3“ sets G54, even if G55 is in force. Some always type P1 and mean the
        system they work in, so that one counts as well (B-180).
        """
        turns = {s for s in _SYSTEMS if rotation_number(s) in act.numbers}
        spots = {_ORIGINS[number] for number in act.origins} | {*product(turns, (0, 1))}
        spots |= {(act.system, axis) for _, axis in spots}
        named = {n for spot in spots for n in self._moving_with(origin_number(*spot), now)}
        known = replace(self, doubted=self.doubted | named)
        is_undone = is_told and not now.is_shifted
        if not act.sets_shift and not (
            act.takes_shift_back and before.is_shifted and not is_undone
        ):
            return known
        every = (now.shift, now.suspended_shift, before.shift, before.suspended_shift)
        return known._after_shifts(range(3), every)

    def after_shift(self, lasting: LastingShift | None) -> Known:
        """Nenne, was er kennt, wenn ein Programm mit dieser Verschiebung begonnen hat.

        SAFETY: The first program zeroes itself with „G92 X0 Y0 Z0“ at the part of today. For him
        that is the zero point now. The next one, for the same part, started from the one of
        yesterday without a word (B-178).
        """
        if lasting is None:
            return self
        return self._after_shifts(lasting.axes, () if lasting.shift is None else (lasting.shift,))

    def _after_shifts(self, axes: Iterable[int], shifts: Iterable[Vector]) -> Known:
        """Um diese ging es, und in diesen Achsen rechnet er vielleicht noch damit, überall."""
        every = {origin_number(*spot) for spot in product(_SYSTEMS, axes)}
        return replace(
            self,
            maybe_shifted=self.maybe_shifted | every,
            shifts={s: _latest((*shifts, *self.shifts.get(s, ()))) for s in _SYSTEMS},
        )

    def _moving_with(self, number: int, now: ZeroPoints) -> set[int]:
        """Nenne die Nullpunkte, die mit diesem wandern. Gedreht hängen X und Y an beiden Zahlen,
        auch wenn er mit „G10 L2 P1 X161“ nur eine davon nennt."""
        return {*_carrying(number, now), *_carrying(number, self.points)}

    # ---- Ein Programm ----------------------------------------------------------------------------

    def expects(self, system: int) -> bool:
        """Melde, ob es ihn nicht wundert, wenn ein Programm selbst dieses System wählt."""
        both = {system, self.last_system} <= self.zeroed  # etwa zwei Schraubstöcke
        return self.last_system in {0, system} or both

    def confirming(self, now: ZeroPoints, asked: Iterable[int], uses: Sequence[SystemUse]) -> Known:
        """Nenne, was er kennt, wenn er ein Programm so startet und es bis zu seinem Ende läuft.

        ``asked`` sind die Parameter, nach denen der Dialog gefragt hat, weil es auf sie ankommt.
        ``uses`` sind die Nullpunktsysteme, in denen es arbeitet, der Reihe nach.

        SAFETY: Nobody has shown him the rest. Stopped twice, a third program ran without a word
        with what the first had left behind. And where this program does not cut, he has not looked:
        It drills in Z only, and the next one goes 45 mm beside the part in X (B-162, B-167).
        """
        asked = {*asked}
        looked_at = {origin_number(use.system, axis) for use in uses for axis in use.cut_axes}
        takes, unclear = asked & _FIXED, {*self.unclear}
        for number in asked & looked_at:
            behind = self._behind(number, now)
            takes |= asked & behind
            # SAFETY: In a rotated system X and Y hang on the same numbers. It goes in X only, and
            # by learning these he would seem to have looked at Y as well.
            unclear |= behind & _ORIGINS.keys() if behind & now.changed_from(self.points) else set()
        seen = asked & (looked_at | _FIXED)
        known = replace(
            self,
            points=self.points.taking(takes, now),
            unclear=frozenset(unclear - seen),
            # Was ihm der Dialog sonst noch gesagt hat, hat er nur gelesen.
            doubted=(self.doubted | self._told(now, asked)) - seen,
            maybe_shifted=self.maybe_shifted - (looked_at if asked & {*SHIFTS} else set()),
            set_by_hand=frozenset(),
        )
        known = known.reckoning_with(now.system) if SYSTEM in asked else known
        works_in = {use.system for use in uses if use.cuts} or {use.system for use in uses}
        if not works_in:
            return known
        if self.last_system in works_in and self.zeroed <= {self.last_system}:
            return replace(known, zeroed=frozenset())
        # SAFETY: Several vices prepared, or one confirmed that he had not used last. From now on
        # only what he sets after this start counts. Yesterday's zero point in the other vice is no
        # reason to start the program for it today.
        return replace(known, last_system=0, zeroed=frozenset())

    def having_read(self, now: ZeroPoints, asked: Iterable[int] = NUMBERS) -> Known:
        """Nenne, was er kennt, wenn er nur weiß, was im Dialog stand. Der hat nach ``asked``
        gefragt, ohne Vorschau nach allem.

        SAFETY: He has said yes, and nobody can tell what he has seen after that. Without a preview
        the program may not even work in the system he was asked about (B-163). And he may have
        stopped it, because the tool went somewhere else or before it came to the second vice
        (B-169). So nothing gets clear by it. But wherever something is different now, he may count
        on that next time.
        """
        return replace(
            self, doubted=self.doubted | self._told(now, {*asked}), set_by_hand=frozenset()
        )

    def _told(self, now: ZeroPoints, asked: Collection[int]) -> frozenset[int]:
        """Nenne, wovon ihm der Dialog sagt, dass es woanders liegt."""
        changed = now.changed_from(self.points)
        return frozenset(
            number
            for number in (*_ORIGINS, *_FIXED)
            if number in asked and self._behind(number, now) & changed
        )

    def _behind(self, number: int, now: ZeroPoints) -> set[int]:
        """Nenne alle Zahlen, an denen diese Lage hängt, für ihn oder jetzt."""
        if number in _FIXED:
            return {number}
        system, axis = _ORIGINS[number]
        return self._moving_with(number, now) | ({rotation_number(system)} if axis != 2 else set())

    def after_a_restart(self) -> Known:
        """Nenne, was er kennt, wenn LinuxCNC neu beginnt. Eine Verschiebung gilt danach weiter,
        aber mit ihr startet nichts."""
        return replace(self, set_by_hand=frozenset())

    # ---- Die Notiz -------------------------------------------------------------------------------

    def as_text(self) -> bytes:
        """Schreibe es auf, so wie LinuxCNC seine Parameter."""
        values = {
            **self.points.values,
            _LAST_SYSTEM: float(self.last_system),
            **{_ZEROED + system: float(system in self.zeroed) for system in _SYSTEMS},
            **{_MAYBE_IN + system: float(system in self.maybe_in) for system in _SYSTEMS},
            **{
                place + number: shift[axis]
                for number, (system, axis) in _ORIGINS.items()
                for place, shift in zip(_SHIFTS_NAMED, self.shifts.get(system, ()), strict=False)
            },
            **{_UNCLEAR + number: self._mark(number, self.unclear) for number in _ORIGINS},
            **{_MAYBE_SHIFTED + n: float(n in self.maybe_shifted) for n in _ORIGINS},
            **{_DOUBTED + n: self._mark(n, self.doubted) for n in (*_FIXED, *_ORIGINS)},
        }
        return b"".join(b"%d\t%.6f\n" % (number, values[number]) for number in sorted(values))

    def _mark(self, number: int, marked: Collection[int]) -> float:
        if number not in marked:
            return 0.0
        why = self.why.get(number)
        return 1.0 if why is None else _DOUBTS[why]

    @classmethod
    def from_text(cls, content: bytes) -> Known | None:
        """Lies es wieder. Fehlt das Ende, ist es nichts wert."""
        found = _parameters_in(content)
        if _MAYBE_IN + max(_SYSTEMS) not in found or _LAST_SYSTEM not in found:
            return None

        def marked(place: int) -> frozenset[int]:
            return frozenset(n for n in (*_ORIGINS, *_FIXED) if found.get(place + n))

        whys = {value: doubt for doubt, value in _DOUBTS.items()}
        marks = {n: found.get(p + n) for p in (_UNCLEAR, _DOUBTED) for n in marked(p)}
        return cls(
            ZeroPoints.read(content),
            last_system=round(found[_LAST_SYSTEM]),
            zeroed=frozenset(system for system in _SYSTEMS if found.get(_ZEROED + system)),
            maybe_in=frozenset(system for system in _SYSTEMS if found.get(_MAYBE_IN + system)),
            unclear=marked(_UNCLEAR),
            doubted=marked(_DOUBTED),
            maybe_shifted=marked(_MAYBE_SHIFTED),
            shifts={
                system: tuple(
                    (found[place + x], found[place + y], found[place + z])
                    for place in _SHIFTS_NAMED
                    if place + x in found
                )
                for system in _SYSTEMS
                for x, y, z in [numbers_of(system)[:3]]
            },
            why={n: whys[value] for n, value in marks.items() if value in whys},
        )


@dataclass(frozen=True)
class _Doing:
    """Etwas, das der Bediener setzt, und wie es davor stand."""

    act: Act
    start: ZeroPoints
    before: Known
    wrong_axes: frozenset[int]
    """In diesen Achsen gilt der Versatz eines anderen Werkzeugs."""
    is_told: bool
    """Der Startdialog hatte ihm davor gesagt, welche Verschiebung gilt oder eingegeben war und dass
    Programme ohne sie fahren."""
    result: Literal["open", "done", "failed"] = "open"
    """``open``: LinuxCNC ist noch dabei, oder niemand weiß, wie weit es kam."""
    line: str | None = None
    """Unter dieser Kennung nennt der Maschinenprozess eine MDI-Zeile, die zu Ende ist."""

    def known(self, now: ZeroPoints) -> Known:
        """Nenne, was er kennt, wenn jetzt ``now`` gilt."""
        act = self.act
        if self.result == "failed" and not now.changed_from(self.start):
            return self.before  # Das hat ihm eine Meldung gesagt.
        known = self.before.working_in(act, is_done=self.result == "done")
        if not act.is_typed:
            if self.result == "done":
                return known.zeroing(act, now, is_told=self.is_told)
            return replace(known, unclear=known.unclear | act.places)
        known = known.typing(act, self.start, now, is_told=self.is_told)
        if self.result == "done":
            known = replace(known, points=known.points.taking(act.fixed, now))
        else:
            known = replace(known, doubted=known.doubted | act.fixed)
        # SAFETY: „G10 L20“ calculates with what is in force. The length may be the one of another
        # tool, and the next G43 plunges the tool. Or there is a shift, and as soon as it is gone,
        # and no program starts with one, the zero point is off by just as much (B-181). The button
        # is refused for the first and takes back the second, a typed line does neither.
        off = self.wrong_axes | {axis for axis in range(3) if abs(self.start.shift[axis]) > _SAME}
        wrong = {number for number in act.places if off & {*_axes_with(number, now)}}
        return replace(known, unclear=known.unclear | wrong)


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
        self._told: ZeroPoints | None = None
        """Bei diesem Stand hat ihm der Startdialog zuletzt etwas über eine Verschiebung gesagt."""
        self._followed: _Doing | Confirmed | None = None

    @property
    def known(self) -> Known | None:
        """Nenne, was der Bediener kennt, ``None`` vor dem ersten Blick."""
        with self._lock:
            return self._known

    def recall(
        self, known: Known | None, *, is_first_time: bool = False, doubt: Doubt | None = None
    ) -> None:
        """LinuxCNC beginnt neu. ``known`` stammt vom letzten Mal, ``None``: Es gibt keine Notiz.
        ``is_first_time``: Auch LinuxCNC hat hier noch nichts aufgeschrieben. ``doubt``: Deshalb ist
        keine Stelle mehr sicher.

        SAFETY: Whatever is different then is not his doing. When it is ended in the middle of a
        program, LinuxCNC writes down what it has read ahead.
        """
        with self._lock:
            known = self._known or known
            self._known = known and known.after_a_restart()
            if self._known is not None and doubt is not None:
                self._known = self._known.in_doubt(doubt)
            self._doing = self._set_aside = self._followed = self._told = None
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

    def tells_about_shifts(self, now: ZeroPoints) -> None:
        """Der Startdialog sagt dem Bediener gleich, welche Verschiebung gilt oder eingegeben war,
        und dass Programme ohne sie fahren."""
        with self._lock:
            self._told = now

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
            is_told = self._told is not None and (
                not act.is_typed or _same(self._told, now, *_ANY_SHIFTS)
            )
            self._told = None if act.sets_shift else self._told
            self._set_aside, self._doing = self._doing, _Doing(act, now, known, wrong_axes, is_told)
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
            self._before, self._known, self._told = self._known, started.until_then, None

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


def _latest(shifts: Iterable[Vector]) -> tuple[Vector, ...]:
    """Nenne die letzten davon, jede nur einmal."""
    found: list[Vector] = []
    for shift in shifts:
        is_nothing = all(abs(value) <= _SAME for value in shift)
        if not is_nothing and not any(_is_close(shift, other) for other in found):
            found.append(shift)
    return tuple(found[: len(_SHIFTS_NAMED)])


def _axes_with(number: int, now: ZeroPoints) -> tuple[int, ...]:
    """Nenne die Achsen, an denen dieser Nullpunkt hängt. Gedreht hängen X und Y an beiden."""
    system, axis = _ORIGINS[number]
    return tuple(now.offsets(system).axes_together(axis))


def _carrying(number: int, now: ZeroPoints) -> tuple[int, ...]:
    """Nenne die Zahlen, an denen dieser Nullpunkt hängt."""
    system, _ = _ORIGINS[number]
    return tuple(origin_number(system, axis) for axis in _axes_with(number, now))


def _vector(points: ZeroPoints, numbers: Sequence[int]) -> Vector:
    x, y, z = (points[number] for number in numbers)
    return x, y, z


def _is_close(one: Vector, other: Vector) -> bool:
    return all(abs(mine - theirs) <= _SAME for mine, theirs in zip(one, other, strict=True))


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
