"""Welche Nullpunkte der Bediener kennt, und was ein Programm daran verstellt hat.

Ein Programm kann alles verstellen, wovon aus LinuxCNC eine Stelle misst: das gewählte
Nullpunktsystem, jeden Nullpunkt samt Drehung, eine Verschiebung mit G52 oder G92 und die festen
Stellen von G28 und G30. Nach einem „Stopp“ bleibt es so stehen, am Ende des Programms alles außer
der Wahl des Systems. Das nächste Programm führe damit los, vielleicht quer durchs Teil (B-124).

SAFETY: The numbers do not tell who has set them. So only what the operator names, with a button or
a typed line, counts as known (``Act``). Whatever else is different stays unknown until he confirms
it in the start dialog or sets it himself. And what he has named counts only once LinuxCNC has
carried it out to its end. Cut off by a stop, or without an answer, nobody knows how far it came.

SAFETY: He knows where zero is, not how LinuxCNC adds it up from an origin and a shift. One shift
moves all the systems, but he thinks of the one he works in. So both are remembered apart, and the
shift for each system. If a program drops it there, it starts somewhere he does not expect.

SAFETY: With G52 he names an amount, and counts from the zero point he knows. If a program has moved
that one, he does not end up where he wants to. With G92 he names the place itself, and nothing says
where zero is once that shift is gone. Only if he takes it back himself right away, he has just
measured something, and thinks that all is as it was before. G92.1 also drops a G52 of his from
before, though, and that he may not notice.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Collection, Iterable, Mapping, Sequence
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
_COVERED: Final = 25_000
"""Dahinter folgt ein Nullpunkt mit seiner Nummer in LinuxCNC, aber nur, wenn er dazugehört, ebenso
beim nächsten."""
_TRIED: Final = 26_000
_AMOUNT: Final = 30_000
"""Dahinter folgt je Nullpunkt seine Nummer in LinuxCNC, ebenso beim nächsten."""
_TIED: Final = 40_000
_UNCLEAR: Final = 50_000
_UNCLEAR_SHIFT: Final = 60_000
_REVOKED: Final = 70_000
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

    def place_of(self, number: int) -> float:
        """Nenne, wo die Null in einer Achse eines Nullpunktsystems liegt, längs dieser Achse."""
        return sum(map(mul, self.zero_of(_ORIGINS[number][0]), self._along(number)))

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
    own_shift: tuple[int, ...] = ()
    """In diesen Achsen, 0 für X, hat es schon vorher selbst eine Verschiebung bestimmt (G52, G92)
    oder die vom Start zurückgenommen. In allen anderen arbeitet es mit der vom Start."""
    changing_shift: tuple[int, ...] = ()
    """In diesen davon arbeitet es zuerst mit der vom Start und später mit einer eigenen."""
    axes: tuple[int, ...] = (0, 1, 2)
    """Diese Achsen fährt es darin an Stellen, für die der Nullpunkt zählt."""

    def shift_from(self, at_start: Sequence[float]) -> Vector:
        """Nenne, was in diesem System von der Verschiebung beim Start übrig ist."""
        x, y, z = (0.0 if axis in self.own_shift else at_start[axis] for axis in range(3))
        return x, y, z


@dataclass(frozen=True)
class Act:
    """Was der Bediener mit einem Knopf oder einer getippten Zeile an Nullpunkten setzt."""

    system: int
    """In diesem Nullpunktsystem arbeitet er dabei, 1 ist G54."""
    chooses_system: bool = False
    numbers: frozenset[int] = frozenset()
    """Was unter diesen Nummern steht, legt er selbst fest. Eine Verschiebung ist dabei ein Betrag:
    Die Null, die er kennt, wandert mit."""
    places: frozenset[int] = frozenset()
    """Diese Nullpunkte legt er dorthin, wo das Werkzeug gerade steht."""
    is_computed: bool = False
    """Die Zeile rechnet mit Werten, die er dabei nicht sieht."""

    @property
    def origins(self) -> frozenset[int]:
        """Nenne alle Nullpunkte, die er setzt, gleich auf welche Weise."""
        return self.places | self.numbers & _ORIGINS.keys()

    @property
    def sets_nothing(self) -> bool:
        """Melde, ob gar kein Nullpunkt davon abhängt."""
        return not (self.numbers or self.places or self.chooses_system)

    @property
    def is_g92(self) -> bool:
        """Melde, ob er damit nichts tut, als eine Anzeige mit G92 auf eine Zahl zu stellen."""
        shifts = self.numbers - {*SUSPENDED_SHIFTS}
        is_all = not (self.chooses_system or self.is_computed)
        return bool(self.places) and is_all and shifts == {*map(_shift_for, self.places)}

    def takes_a_shift_back(self, now: ZeroPoints) -> bool:
        """Melde, ob er damit nur sagt, dass eine Verschiebung nicht mehr gilt (G92.1, G52 X0)."""
        shifts = self.numbers & {*SHIFTS}
        return bool(shifts) and not self.origins and all(_is_nothing(now[n]) for n in shifts)

    def only(self, changed: Collection[int], now: ZeroPoints) -> Act:
        """Nenne nur, was sich davon geändert hat."""
        places = {
            number
            for number in self.places
            if {_shift_for(number), *_carrying(number, now)} & {*changed}
        }
        return Act(self.system, numbers=self.numbers & {*changed}, places=frozenset(places))


@dataclass(frozen=True)
class Known:
    """Was der Bediener kennt."""

    points: ZeroPoints
    """So steht es in LinuxCNC, soweit er weiß. Das System ist das, mit dem er rechnet, wenn ein
    Programm selbst keines wählt."""
    last_system: int = 0
    """Dieses hat er zuletzt gewählt oder darin einen Nullpunkt gesetzt. 0: Seither hat er ein
    Programm bestätigt, das in einem anderen arbeitet."""
    zeroed: frozenset[int] = frozenset()
    """In diesen hat er seit dem letzten Start Nullpunkte gesetzt."""
    amounts: Mapping[int, float] = field(default_factory=dict)
    """Um diesen Betrag hat er selbst verschoben, während er mit einem Nullpunkt arbeitete, nach
    dessen Nummer. LinuxCNC kennt nur eine Verschiebung für alle."""
    tied: Mapping[int, float] = field(default_factory=dict)
    """Diese Verschiebung galt, als er einen Nullpunkt dorthin legte, wo er stand."""
    covered: Mapping[int, float] = field(default_factory=dict)
    """Diese davon hat er mit G92 dorthin gelegt. Hier steht, wo die Null davor lag, denn vielleicht
    denkt er noch an diese Stelle. ``ELSEWHERE_MM`` heißt: Das weiß niemand."""
    tried: frozenset[int] = frozenset()
    """Und mit diesen davon hat er schon ein Programm gestartet oder sie im Dialog bestätigt. Sonst
    hat er vielleicht nur gemessen."""
    unclear: frozenset[int] = frozenset()
    """Wo diese liegen, weiß er nicht sicher: Als er sie setzte oder drehte, galt noch anderes, oder
    LinuxCNC kam damit vielleicht nicht bis zum Ende."""
    unclear_shift: frozenset[int] = frozenset()
    """Und ob bei diesen eine Verschiebung gilt: Seine letzte Zeile dazu lief vielleicht nicht bis
    zum Ende, oder sie rechnete mit etwas, das er nicht sieht."""
    revoked: frozenset[int] = frozenset()
    """Die Verschiebung, mit der er bei diesen rechnete, hat er selbst zurückgenommen, vielleicht
    ohne es zu merken. Ob sie für ihn noch gilt, kann niemand wissen."""
    # Das nächste steht nicht in der Datei. Nach einem Neustart weiß es niemand mehr.
    set_by_hand: frozenset[int] = field(default=frozenset(), compare=False)
    """Diese Nullpunkte hat er seit dem letzten Start gesetzt."""
    before_g92: Known | None = field(default=None, compare=False)
    """Das kannte er, bevor er mit G92 genullt hat. Es gilt nur, solange er danach nichts anderes
    tut."""

    def __post_init__(self) -> None:
        for name in ("amounts", "tied"):
            given: Mapping[int, float] = getattr(self, name)
            some = {number: value for number, value in given.items() if not _is_nothing(value)}
            object.__setattr__(self, name, some)
        covered = {number: place for number, place in self.covered.items() if number in self.tied}
        object.__setattr__(self, "covered", covered)
        object.__setattr__(self, "tried", self.tried & covered.keys())
        shifted = self.tied.keys() | self.amounts.keys()
        object.__setattr__(self, "revoked", self.revoked & shifted)

    @classmethod
    def all_of(cls, now: ZeroPoints) -> Known:
        """Alles, was gerade gilt, ist ihm recht."""
        return cls(now, amounts={n: now[SHIFTS[axis]] for n, (_, axis) in _ORIGINS.items()})

    def shift_in(self, system: int) -> Vector:
        """Nenne die Verschiebung, mit der er in diesem System rechnet."""
        numbers = (origin_number(system, axis) for axis in range(3))
        x, y, z = (self.tied.get(n, self.amounts.get(n, 0.0)) for n in numbers)
        return x, y, z

    def is_tied(self, systems: Iterable[int]) -> bool:
        """Melde, ob er in einem davon genullt hat, während eine Verschiebung galt."""
        return any(self.tied.keys() & {*numbers_of(system)} for system in systems)

    def has_tried(self, system: int) -> bool:
        """Melde, ob er mit der Verschiebung, die er in diesem System kennt, auch arbeiten will."""
        return not (self.covered.keys() - self.tried) & {*numbers_of(system)}

    def shifted(self, points: ZeroPoints) -> ZeroPoints:
        """Rechne in jeden Nullpunkt die Verschiebung ein, mit der er dort rechnet. Ist sie unklar,
        liegt er sicher woanders."""
        values = dict(points.values)
        for system in _SYSTEMS:
            zero = replace(points.offsets(system), g92=self.shift_in(system)).zero_point
            values |= {origin_number(system, axis): zero[axis] for axis in range(3)}
        shifted = ZeroPoints({**values, **dict.fromkeys(SHIFTS, 0.0)})
        return shifted.with_elsewhere(self.unclear_shift | self.revoked)

    @property
    def believed(self) -> ZeroPoints:
        """Nenne den Stand, bei dem alles dort läge, wo er es kennt."""
        return self.shifted(self.trusted).taking(SUSPENDED_SHIFTS, ZeroPoints())

    @property
    def trusted(self) -> ZeroPoints:
        """Wie ``points``, nur liegt alles Unklare sicher woanders.

        SAFETY: Otherwise a zero point that is off by the shift of a program, but happens to have
        the same number as before, would count as right.
        """
        return self.points.with_elsewhere(self.unclear)

    def working_in(self, act: Act, now: ZeroPoints) -> Known:
        """Merke dir nur, in welchem Nullpunktsystem er damit arbeitet."""
        systems = {_ORIGINS[number][0] for number in act.origins}
        if not all(_is_nothing(now[number]) for number in act.numbers & {*SHIFTS}):
            systems.add(act.system)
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

    def doubting(self, act: Act, now: ZeroPoints) -> Known:
        """Nenne, was er kennt, wenn niemand sagen kann, was davon gilt."""
        unclear, unclear_shift = set[int](), set[int]()
        for number, (system, axis) in _ORIGINS.items():
            if SHIFTS[axis] in act.numbers:
                # Rechnet er auch in einem anderen System mit einer, dachte er dabei auch daran.
                if system == act.system or not _is_nothing(self.shift_in(system)[axis]):
                    unclear_shift.add(number)
            elif number in act.places:
                unclear.add(number)
            if act.numbers & {*_carrying(number, now)} or (
                axis != 2 and rotation_number(system) in act.numbers
            ):
                unclear.add(number)
        return replace(
            self,
            unclear=self.unclear | unclear,
            unclear_shift=self.unclear_shift | unclear_shift,
            before_g92=None if unclear or unclear_shift else self.before_g92,
        )

    def after(
        self, act: Act, now: ZeroPoints, wrong_axes: frozenset[int], *, is_doubtful: bool
    ) -> Known:
        """Nenne, was er kennt, wenn er das gesetzt hat und jetzt ``now`` gilt.

        SAFETY: In ``wrong_axes`` the offset of another tool is in force. A zero point set there is
        off by the difference, and the next G43 plunges the tool. ``is_doubtful``: His line
        calculates with numbers that are not the ones he knows. What comes out, he does not see.
        """
        known = self.working_in(act, now).meaning(act)
        if is_doubtful:
            return known.doubting(act, now)
        takes_back = act.takes_a_shift_back(now)
        before = None if act.chooses_system else self.before_g92
        if (
            takes_back
            and before is not None
            and all(_is_nothing(now[n]) or _same(now, before.points, n) for n in SHIFTS)
        ):
            return before._losing_the_shift(now)
        points, amounts = known.points.taking(act.numbers, now), dict(self.amounts)
        # Nennt er die Zahl eines Nullpunkts selbst (G10 L2), kennt er ihn auch unverschoben.
        tied = {number: value for number, value in self.tied.items() if number not in act.numbers}
        covered, tried = dict(self.covered), {*self.tried}
        unclear_shift, revoked = {*self.unclear_shift}, {*self.revoked}
        unclear = {*(self.unclear | self._turned_away(points)) - act.numbers}
        unclear |= _half_named(act, now)
        torn = self._torn_by(act) if takes_back else frozenset()
        for number, (system, axis) in _ORIGINS.items():
            shift = SHIFTS[axis]
            if shift not in act.numbers:
                continue
            with_g92 = origin_number(act.system, axis) in act.places
            if system != act.system and (with_g92 or not _is_nothing(now[shift])):
                # SAFETY: In the other systems a new shift moves things that he does not think of.
                # Only that it is gone, he knows for all of them, or that the old one is back.
                if not with_g92 and _is_nothing(self.shift_in(system)[axis] - now[shift]):
                    revoked.discard(number)
                continue
            unclear_shift.discard(number)
            if system in torn:
                revoked.add(number)
                continue
            revoked.discard(number)
            amounts[number] = 0.0 if with_g92 else now[shift]  # Mit G92 nennt er eine Stelle.
        for number in act.places:
            shift = _shift_for(number)
            if _is_nothing(now[shift]):
                # Hier liegt die Null, und keine Verschiebung gilt. Weiß er noch von einer, die ein
                # Programm zurückgenommen hat, ist sie damit erledigt.
                points = points.taking([shift], now)
            if not _is_reliable(number, now, points, wrong_axes):
                unclear.add(number)
                covered.pop(number, None)
                continue
            unclear.discard(number)
            unclear_shift.discard(number)
            revoked.discard(number)
            points = points.with_place(number, now)
            tied[number] = now[shift]
            if _is_nothing(now[shift]):
                amounts[number] = 0.0
            if shift not in act.numbers:
                covered.pop(number, None)
            elif number not in covered or number in tried:
                tried.discard(number)
                is_straight = _is_straight(number, self.points) and _is_straight(number, now)
                place = self.believed.place_of(number) if is_straight else ELSEWHERE_MM
                covered[number] = place
        return replace(
            known,
            points=points,
            amounts=amounts,
            tied=tied,
            covered=covered,
            tried=frozenset(tried),
            unclear=frozenset(unclear),
            unclear_shift=frozenset(unclear_shift),
            revoked=frozenset(revoked),
            # SAFETY: Whoever does anything else in between, works with his zero from G92. Once it
            # is gone, somebody has to ask. Also after a second G92: The first may have been meant.
            before_g92=(
                replace(self, before_g92=None) if act.is_g92 else before if takes_back else None
            ),
        )

    def _losing_the_shift(self, now: ZeroPoints) -> Known:
        """Er hat nur gemessen, und für ihn ist alles wie davor. Er hat aber alles zurückgenommen.

        SAFETY: Also a G52 of his from before. Perhaps he knows, perhaps not. So somebody has to ask
        in any case, even if a program has left the very same amount in the meantime.
        """
        revoked = {
            number
            for number, (system, axis) in _ORIGINS.items()
            if not _is_nothing(self.shift_in(system)[axis] - now[SHIFTS[axis]])
        }
        points = self.points.taking((*SHIFTS, *SUSPENDED_SHIFTS), now)
        return replace(self, points=points, revoked=self.revoked | revoked)

    def _torn_by(self, act: Act) -> frozenset[int]:
        """Nenne die Systeme, in denen ein Nullpunkt an der Verschiebung hing, die er zurücknimmt.

        SAFETY: There he may not know what he does. He milled at G52 X60, zeroed Y with G92, and
        G92.1 dropped both. So nothing of it is forgotten, and the dialog names all the axes. If he
        types it once more, he means it.
        """
        return frozenset(
            _ORIGINS[number][0]
            for number in self.tied
            if _shift_for(number) in act.numbers
            and not _is_nothing(self.points[_shift_for(number)])
        )

    def _turned_away(self, points: ZeroPoints) -> frozenset[int]:
        """Nenne, was sich bewegt, wenn er Nullpunktsysteme so dreht wie dort.

        SAFETY: LinuxCNC turns around the origin and takes the shift along. So a zero that he knows
        shifted goes away from its place, by 15 mm for 60 mm and 15 degrees. That holds even if a
        program has already taken the shift back. And what was unclear in one axis is so in both.
        """
        turned, unclear = points.changed_from(self.points), self.unclear | self.unclear_shift
        return frozenset(
            number
            for number, (system, axis) in _ORIGINS.items()
            if axis != 2
            and rotation_number(system) in turned
            and (any(self.shift_in(system)[:2]) or unclear & {*numbers_of(system)[:2]})
        )

    def expects(self, system: int) -> bool:
        """Melde, ob es ihn nicht wundert, wenn ein Programm selbst dieses System wählt."""
        both = {system, self.last_system} <= self.zeroed  # etwa zwei Schraubstöcke
        return self.last_system in {0, system} or both

    def confirming(self, now: ZeroPoints, asked: Iterable[int], uses: Sequence[SystemUse]) -> Known:
        """Nenne, was er kennt, wenn er ein Programm so startet.

        ``asked`` sind die Parameter, nach denen der Dialog gefragt hat. ``uses`` sind die
        Nullpunktsysteme, in denen es arbeitet, der Reihe nach.

        SAFETY: Nobody has shown him the rest. Stopped twice, a third program ran without a word
        with what the first had left behind.
        """
        asked, use_of = {*asked}, {use.system: use for use in uses}
        points, amounts, tied = self.points.taking(asked, now), dict(self.amounts), dict(self.tied)
        # SAFETY: Where this program does not go, he has not looked. What was unclear there stays.
        looked_at = {origin_number(use.system, axis) for use in uses for axis in use.axes}
        settled = self.unclear & asked & looked_at
        unclear_shift, revoked = {*self.unclear_shift}, {*self.revoked}
        tried = self.tried | looked_at
        shift = [now[number] for number in SHIFTS]
        if asked & {*SHIFTS}:
            for number, (system, axis) in _ORIGINS.items():
                if system in use_of:
                    tried |= {number}  # Der Dialog hat ihm alle Achsen genannt.
                    # Hat das Programm sie schon zurückgenommen, rechnet er mit keiner.
                    amounts[number] = use_of[system].shift_from(shift)[axis]
                    unclear_shift.discard(number)
                    revoked.discard(number)
                    if number in tied:
                        tied[number] = amounts[number]
        for number in settled:
            # SAFETY: Now he knows it as this program uses it. Whether it is right without the shift
            # as well, nobody has shown him. Perhaps he had set it while that one was in force.
            system, axis = _ORIGINS[number]
            tied[number] = use_of[system].shift_from(shift)[axis]
        known = replace(
            self,
            points=points,
            amounts=amounts,
            tied=tied,
            tried=tried,
            unclear=self.unclear - settled,
            unclear_shift=frozenset(unclear_shift),
            revoked=frozenset(revoked),
            set_by_hand=frozenset(),
            before_g92=None,
        )
        if not use_of:
            return known
        if self.last_system in use_of and self.zeroed <= {self.last_system}:
            return replace(known, zeroed=frozenset())
        # SAFETY: Several vices prepared, or one confirmed that he had not used last. From now on
        # only what he sets after this start counts. Yesterday's zero point in the other vice is no
        # reason to start the program for it today.
        return replace(known, last_system=0, zeroed=frozenset())

    def as_text(self) -> bytes:
        """Schreibe es auf, so wie LinuxCNC seine Parameter."""
        values = {
            **self.points.values,
            _SHIFT_COUNTS: 1.0,
            _LAST_SYSTEM: float(self.last_system),
            **{_ZEROED + system: float(system in self.zeroed) for system in _SYSTEMS},
        }
        for place, shifts in ((_AMOUNT, self.amounts), (_TIED, self.tied)):
            values |= {place + number: shifts.get(number, 0.0) for number in _ORIGINS}
        values |= {_COVERED + number: place for number, place in self.covered.items()}
        values |= {_TRIED + number: 1.0 for number in self.tried}
        for place, some in (
            (_UNCLEAR, self.unclear),
            (_UNCLEAR_SHIFT, self.unclear_shift),
            (_REVOKED, self.revoked),
        ):
            values |= {place + number: float(number in some) for number in _ORIGINS}
        return b"".join(b"%d\t%.6f\n" % (number, values[number]) for number in sorted(values))

    @classmethod
    def from_text(cls, content: bytes) -> Known | None:
        """Lies es wieder. Fehlt das Ende, ist es nichts wert."""
        found = _parameters_in(content)
        if _REVOKED + max(_ORIGINS) not in found or _LAST_SYSTEM not in found:
            return None
        zeroed = frozenset(system for system in _SYSTEMS if found.get(_ZEROED + system))
        amounts, tied = (
            {number: found.get(place + number, 0.0) for number in _ORIGINS}
            for place in (_AMOUNT, _TIED)
        )
        some = (
            frozenset(number for number in _ORIGINS if found.get(place + number))
            for place in (_TRIED, _UNCLEAR, _UNCLEAR_SHIFT, _REVOKED)
        )
        covered = {n: found[_COVERED + n] for n in _ORIGINS if _COVERED + n in found}
        last = round(found[_LAST_SYSTEM])
        return cls(ZeroPoints.read(content), last, zeroed, amounts, tied, covered, *some)


@dataclass(frozen=True)
class _Doing:
    """Etwas, das der Bediener setzt, und wie es davor stand."""

    act: Act
    start: ZeroPoints
    before: Known
    wrong_axes: frozenset[int]
    result: Literal["open", "done", "failed"] = "open"
    """``open``: LinuxCNC ist noch dabei, oder niemand weiß, wie weit es kam."""
    wants_to_start: bool = False
    """Seither hat er ein Programm prüfen lassen."""
    line: str | None = None
    """Unter dieser Kennung nennt der Maschinenprozess eine MDI-Zeile, die zu Ende ist."""

    def known(self, now: ZeroPoints) -> Known:
        """Nenne, was er kennt, wenn jetzt ``now`` gilt.

        SAFETY: Whoever has a program checked wants to work with his zero from G92. The dialog may
        tell him to type G92.1 and to zero anew. If he forgets the second, somebody has to ask.
        """
        known = self._known(now)
        return replace(known, before_g92=None) if self.wants_to_start else known

    def _known(self, now: ZeroPoints) -> Known:
        act, before = self.act, self.before
        if act.sets_nothing:
            return before  # Meist eine Zeile, die nur fährt.
        if self.result == "failed":
            # Das hat ihm eine Meldung gesagt. Nur wo sich doch etwas geändert hat, ist es unklar.
            return before.doubting(act.only(now.changed_from(self.start), now), now)
        if self.result == "open":
            return replace(before.working_in(act, now).doubting(act, now), before_g92=None)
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

    def recall(self, known: Known | None) -> None:
        """LinuxCNC beginnt neu. ``known`` stammt vom letzten Mal.

        SAFETY: Whatever is different then is not his doing. When it is ended in the middle of a
        program, LinuxCNC writes down what it has read ahead.
        """
        with self._lock:
            known = self._known or known
            # SAFETY: What he has only measured, nobody takes back after this.
            self._known = known and replace(known, set_by_hand=frozenset(), before_g92=None)
            self._doing = self._set_aside = self._followed = None

    def look(self, now: ZeroPoints, finished: object = None) -> Known:
        """Nenne, was der Bediener kennt."""
        with self._lock:
            return self._look(now, finished)

    def wants_to_start(self, now: ZeroPoints, finished: object = None) -> Known:
        """Der Bediener lässt ein Programm prüfen. Liefere, was er kennt."""
        with self._lock:
            if self._doing is not None:
                self._doing = replace(self._doing, wants_to_start=True)
            return self._look(now, finished)

    def follow(self, now: ZeroPoints, finished: object = None) -> None:
        """Nimm nebenher auf, was nach seiner letzten Handlung gilt."""
        with self._lock:
            if self._known is not None:
                self._look(now, finished)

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

    def confirm(self, known: Known) -> None:
        """Der Bediener hat ein Programm gestartet. Das kennt er jetzt, siehe ``confirming``."""
        with self._lock:
            self._known = known
            self._doing = self._set_aside = self._followed = None

    def _look(self, now: ZeroPoints, finished: object) -> Known:
        if self._known is None:
            # SAFETY: The very first look. Whether a shift, a rotation or another system is
            # anybody's intention, nobody can tell any more.
            doubtful = (SYSTEM, *SHIFTS, *SUSPENDED_SHIFTS, *map(rotation_number, _SYSTEMS))
            self._known = Known(now.taking(doubtful, ZeroPoints()))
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


def _half_named(act: Act, now: ZeroPoints) -> frozenset[int]:
    """Nenne die Nullpunkte gedrehter Systeme, von denen er nur eine der beiden Zahlen nennt.

    SAFETY: Both axes hang on both numbers there. „G10 L2 P1 X161“ moves the zero in Y as well, even
    if he has just set it with the tool.
    """
    pairs = [numbers_of(system)[:2] for system in _SYSTEMS if now[rotation_number(system)]]
    return frozenset(number for pair in pairs if len(act.numbers & {*pair}) == 1 for number in pair)


def _is_reliable(
    number: int, now: ZeroPoints, known: ZeroPoints, wrong_axes: frozenset[int]
) -> bool:
    """Melde, ob die Null dort liegt, wo der Bediener sie gerade hinlegen wollte.

    SAFETY: „G10 L20“ calculates with the shift and the rotation that are in force. If a program has
    left them behind, the zero point is off as soon as they are gone.
    """
    system, axis = _ORIGINS[number]
    if wrong_axes & now.offsets(system).axes_together(axis):
        return False
    return _same(now, known, SHIFTS[axis]) and (
        axis == 2 or _same(now, known, rotation_number(system))
    )


def _is_straight(number: int, points: ZeroPoints) -> bool:
    """Melde, ob ein Nullpunkt längs der Achse der Maschine zählt. In einem gedrehten System liegt
    X nach der nächsten Drehung in einer anderen Richtung."""
    system, axis = _ORIGINS[number]
    return axis == 2 or _is_nothing(points[rotation_number(system)])


def _is_nothing(value: float) -> bool:
    return abs(value) <= _SAME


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
