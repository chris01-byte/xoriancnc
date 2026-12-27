"""Welche Nullpunkte der Bediener kennt, und was ein Programm daran verstellt hat.

Ein Programm kann alles verstellen, wovon aus LinuxCNC eine Stelle misst: das gewählte
Nullpunktsystem, jeden Nullpunkt samt Drehung, eine Verschiebung mit G52 oder G92 und die festen
Stellen von G28 und G30. Nach einem „Stopp“ bleibt es so stehen, am Ende des Programms alles außer
der Wahl des Systems. Das nächste Programm führe damit los, vielleicht quer durchs Teil (B-124).

SAFETY: The numbers do not tell who has set them. So only what the operator names, with a button or
a typed line, counts as known (``Act``). Whatever else is different stays unknown until he confirms
it in the start dialog or sets it himself.

SAFETY: He knows where zero is, not how LinuxCNC adds it up from an origin and a shift. One shift
moves all the systems, but he thinks of the one he works in. So both are remembered apart, and the
shift for each system. If a program drops it there, it starts somewhere he does not expect.

SAFETY: With G52 he names an amount, and counts from the zero point he knows. If a program has moved
that one, he does not end up where he wants to. With G92 he names the place itself, and nothing says
where zero is once that shift is gone.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from operator import mul
from typing import Final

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
_AMOUNT: Final = 30_000
"""Dahinter folgt je Nullpunkt seine Nummer in LinuxCNC, ebenso beim nächsten."""
_TIED: Final = 40_000
_UNCLEAR: Final = 50_000
_ELSEWHERE_MM: Final = 10_000.0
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

    def _along(self, number: int) -> Vector:
        """Nenne die Richtung, in die eine Achse eines Nullpunktsystems in der Maschine zeigt."""
        system, axis = _ORIGINS[number]
        x, y, z = (float(other == axis) for other in range(3))
        return Offsets(rotation_deg=self[rotation_number(system)], g92=(x, y, z)).zero_point


@dataclass(frozen=True)
class FirstSystem:
    """In diesem Nullpunktsystem fährt ein Programm zum ersten Mal an eine Stelle."""

    system: int
    """1 ist G54."""
    line: int
    is_chosen: bool
    """Das Programm hat es selbst gewählt. Sonst gilt, was die Maschine beim Start hat."""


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
    """Diese Verschiebung galt, als er einen Nullpunkt dorthin legte, wo er stand. Wo die Null ohne
    sie liegt, hat er nie gesehen."""
    unclear: frozenset[int] = frozenset()
    """Wo diese liegen, weiß er nicht sicher: Als er sie setzte oder drehte, galt noch anderes."""

    def __post_init__(self) -> None:
        for name in ("amounts", "tied"):
            given: Mapping[int, float] = getattr(self, name)
            some = {number: value for number, value in given.items() if not _is_nothing(value)}
            object.__setattr__(self, name, some)

    @classmethod
    def all_of(cls, now: ZeroPoints) -> Known:
        """Alles, was gerade gilt, ist ihm recht."""
        return cls(now, amounts={n: now[SHIFTS[axis]] for n, (_, axis) in _ORIGINS.items()})

    def shift_in(self, system: int) -> Vector:
        """Nenne die Verschiebung, mit der er in diesem System rechnet."""
        numbers = (origin_number(system, axis) for axis in range(3))
        x, y, z = (self.tied.get(n, self.amounts.get(n, 0.0)) for n in numbers)
        return x, y, z

    def shifted(self, points: ZeroPoints) -> ZeroPoints:
        """Rechne in jeden Nullpunkt die Verschiebung ein, mit der er dort rechnet."""
        values = dict(points.values)
        for system in _SYSTEMS:
            zero = replace(points.offsets(system), g92=self.shift_in(system)).zero_point
            values |= {origin_number(system, axis): zero[axis] for axis in range(3)}
        return ZeroPoints({**values, **dict.fromkeys(SHIFTS, 0.0)})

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
        points = self.points
        for number in self.unclear:
            points = points.moved(number, _ELSEWHERE_MM)
        return points

    def after(
        self, act: Act, now: ZeroPoints, wrong_axes: frozenset[int], *, is_doubtful: bool
    ) -> Known:
        """Nenne, was er kennt, wenn er das gesetzt hat und jetzt ``now`` gilt.

        SAFETY: In ``wrong_axes`` the offset of another tool is in force. A zero point set there is
        off by the difference, and the next G43 plunges the tool. ``is_doubtful``: His line
        calculates with numbers that are not the ones he knows. What comes out, he does not see.
        """
        systems = {_ORIGINS[number][0] for number in act.origins}
        shifts = act.numbers & {*SHIFTS}
        if not all(_is_nothing(now[number]) for number in shifts):
            systems.add(act.system)
        last = (
            act.system if act.chooses_system or act.system in systems else max(systems, default=0)
        )
        known = replace(
            self,
            points=self.points.with_system(act.system) if act.chooses_system else self.points,
            last_system=last or self.last_system,
            zeroed=self.zeroed | systems,
        )
        if is_doubtful:
            moved = {number for number in _ORIGINS if _moves(act, number, now)}
            return replace(known, unclear=self.unclear | act.places | moved)
        points, amounts = known.points.taking(act.numbers, now), dict(self.amounts)
        # Nennt er die Zahl eines Nullpunkts selbst (G10 L2), kennt er ihn auch unverschoben.
        tied = {number: value for number, value in self.tied.items() if number not in act.numbers}
        unclear = {*(self.unclear | self._turned_away(points)) - act.numbers}
        unclear |= _half_named(act, now)
        for number, (system, axis) in _ORIGINS.items():
            shift = SHIFTS[axis]
            is_here = system == act.system
            if shift not in shifts:
                continue
            if origin_number(act.system, axis) in act.places:
                if is_here:
                    amounts[number] = 0.0  # Mit G92 nennt er keinen Betrag.
            elif is_here or _is_nothing(now[shift]):
                # SAFETY: In the other systems a new shift moves things that he does not think of.
                # Only that it is gone, he knows for all of them.
                amounts[number] = now[shift]
        for number in act.places:
            shift = SHIFTS[_ORIGINS[number][1]]
            if _is_nothing(now[shift]):
                # Hier liegt die Null, und keine Verschiebung gilt. Weiß er noch von einer, die ein
                # Programm zurückgenommen hat, ist sie damit erledigt.
                points = points.taking([shift], now)
            if not _is_reliable(number, now, points, wrong_axes):
                unclear.add(number)
                continue
            unclear.discard(number)
            points = points.with_place(number, now)
            tied[number] = now[shift]
            if _is_nothing(now[shift]):
                amounts[number] = 0.0
        return replace(known, points=points, amounts=amounts, tied=tied, unclear=frozenset(unclear))

    def _turned_away(self, points: ZeroPoints) -> frozenset[int]:
        """Nenne, was sich bewegt, wenn er Nullpunktsysteme so dreht wie dort.

        SAFETY: LinuxCNC turns around the origin and takes the shift along. So a zero that he knows
        shifted goes away from its place, by 15 mm for 60 mm and 15 degrees. That holds even if a
        program has already taken the shift back. And what was unclear in one axis is so in both.
        """
        turned = points.changed_from(self.points)
        return frozenset(
            number
            for number, (system, axis) in _ORIGINS.items()
            if axis != 2
            and rotation_number(system) in turned
            and (any(self.shift_in(system)[:2]) or self.unclear & {*numbers_of(system)[:2]})
        )

    def expects(self, system: int) -> bool:
        """Melde, ob es ihn nicht wundert, wenn ein Programm selbst dieses System wählt."""
        both = {system, self.last_system} <= self.zeroed  # etwa zwei Schraubstöcke
        return self.last_system in {0, system} or both

    def confirming(
        self,
        now: ZeroPoints,
        asked: Iterable[int],
        systems: Iterable[int],
        first: FirstSystem | None,
        *,
        keeps_shift: bool,
    ) -> Known:
        """Nenne, was er kennt, wenn er ein Programm so startet.

        ``asked`` sind die Parameter, nach denen der Dialog gefragt hat. ``systems`` sind die
        Nullpunktsysteme, in denen es arbeitet. ``keeps_shift``: Es fährt mit der Verschiebung, die
        beim Start gilt, und nimmt sie nicht zuerst zurück.

        SAFETY: Nobody has shown him the rest. Stopped twice, a third program ran without a word
        with what the first had left behind.
        """
        asked, systems = {*asked}, {*systems}
        points, amounts, tied = self.points.taking(asked, now), dict(self.amounts), dict(self.tied)
        if asked & {*SHIFTS}:
            for number, (system, axis) in _ORIGINS.items():
                if system in systems:
                    amounts[number] = now[SHIFTS[axis]] if keeps_shift else 0.0
                    if number in tied:
                        tied[number] = amounts[number]
        unclear = self.unclear - asked
        known = replace(self, points=points, amounts=amounts, tied=tied, unclear=unclear)
        if first is None:
            return known
        if self.last_system in systems and self.zeroed <= {self.last_system}:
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
            **{_AMOUNT + number: self.amounts.get(number, 0.0) for number in _ORIGINS},
            **{_TIED + number: self.tied.get(number, 0.0) for number in _ORIGINS},
            **{_UNCLEAR + number: float(number in self.unclear) for number in _ORIGINS},
        }
        return b"".join(b"%d\t%.6f\n" % (number, values[number]) for number in sorted(values))

    @classmethod
    def from_text(cls, content: bytes) -> Known | None:
        """Lies es wieder. Fehlt das Ende, ist es nichts wert."""
        found = _parameters_in(content)
        if _UNCLEAR + max(_ORIGINS) not in found or _LAST_SYSTEM not in found:
            return None
        zeroed = frozenset(system for system in _SYSTEMS if found.get(_ZEROED + system))
        amounts, tied = (
            {number: found.get(place + number, 0.0) for number in _ORIGINS}
            for place in (_AMOUNT, _TIED)
        )
        unclear = frozenset(number for number in _ORIGINS if found.get(_UNCLEAR + number))
        last = round(found[_LAST_SYSTEM])
        return cls(ZeroPoints.read(content), last, zeroed, amounts, tied, unclear)


class ZeroPointMemory:
    """Weiß, was der Bediener zuletzt gewählt, gesetzt oder bestätigt hat."""

    def __init__(self) -> None:
        # Der Service liest die Parameterdatei nebenher und führt zugleich Kommandos aus.
        self._lock = threading.Lock()
        self._known: Known | None = None
        self._act: Act | None = None
        """Das hat er zuletzt gesetzt."""
        self._before: Known | None = None
        """Das kannte er davor."""
        self._wrong_axes: frozenset[int] = frozenset()
        self._is_doubtful = False
        self._is_done = False
        self._is_behind = False
        self._zeroed: set[int] = set()
        """Alle Nullpunkte, die er seit dem letzten Start gesetzt hat."""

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
            self._known = self._known or known
            self._end_the_act()
            self._zeroed.clear()

    def look(self, now: ZeroPoints) -> Known:
        """Nenne, was der Bediener kennt. ``now`` gilt gerade."""
        with self._lock:
            return self._look(now)

    def begins(self, act: Act, now: ZeroPoints, wrong_axes: frozenset[int]) -> Known:
        """Der Bediener setzt gleich etwas, noch gilt ``now``. Liefere, was er bis dahin kennt."""
        with self._lock:
            known = self._look(now)
            self._act, self._before, self._wrong_axes = act, known, wrong_axes
            unknown = now.changed_from(known.points) - {SYSTEM} | known.unclear
            self._is_doubtful = act.is_computed and bool(unknown)
            self._is_done = self._is_behind = False
            return known

    def done(self, act: Act) -> None:
        """LinuxCNC hat es ausgeführt. Das zählt auch, wenn sich dabei keine Zahl geändert hat."""
        with self._lock:
            # Setzt inzwischen ein zweites Gerät etwas, bleibt dieses hier unbekannt.
            if act is self._act:
                self._is_done = self._is_behind = True
                self._zeroed |= act.origins

    def follow(self, now: ZeroPoints) -> None:
        """Nimm nebenher auf, was nach seiner letzten Handlung gilt."""
        with self._lock:
            self._follow(now)

    @property
    def is_behind(self) -> bool:
        """Melde, ob er etwas gesetzt hat, das der nächste Blick erst noch aufnehmen muss."""
        with self._lock:
            return self._is_behind

    def program_begins(self) -> None:
        """Ein Start geht hinaus. Ab jetzt ändert vielleicht ein Programm, was sich ändert.

        SAFETY: Even if it fails. LinuxCNC reads ahead, and what stands far below is set by then.
        """
        with self._lock:
            self._end_the_act()

    def confirm(self, known: Known) -> None:
        """Der Bediener hat ein Programm gestartet. Das kennt er jetzt, siehe ``confirming``."""
        with self._lock:
            self._known = known
            self._end_the_act()
            self._zeroed.clear()

    def _look(self, now: ZeroPoints) -> Known:
        if self._known is None:
            # SAFETY: The very first look. Whether a shift, a rotation or another system is
            # anybody's intention, nobody can tell any more.
            doubtful = (SYSTEM, *SHIFTS, *SUSPENDED_SHIFTS, *map(rotation_number, _SYSTEMS))
            self._known = Known(now.taking(doubtful, ZeroPoints()))
        self._follow(now)
        return self._known

    def _follow(self, now: ZeroPoints) -> None:
        """Rechne jedes Mal neu ab dem Stand davor: Die Zahlen kommen manchmal erst später an."""
        act, before = self._act, self._before
        if act is None or before is None or not self._is_done:
            return
        self._is_behind = False
        known = before.after(act, now, self._wrong_axes, is_doubtful=self._is_doubtful)
        if {origin_number(act.system, axis) for axis in range(3)} <= self._zeroed:
            # Alle drei Achsen gerade hier genullt: Dieses meint er, auch wenn er es nie wählte.
            known = replace(known, points=known.points.with_system(act.system))
        self._known = known

    def _end_the_act(self) -> None:
        self._act = self._before = None
        self._is_done = self._is_behind = False


def _moves(act: Act, number: int, now: ZeroPoints) -> bool:
    """Melde, ob diese Null von einer Zahl abhängt, die er dabei setzt."""
    system, axis = _ORIGINS[number]
    together = now.offsets(system).axes_together(axis)
    turns = axis != 2 and rotation_number(system) in act.numbers
    shifts = system == act.system and SHIFTS[axis] in act.numbers
    return any(origin_number(system, one) in act.numbers for one in together) or turns or shifts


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
