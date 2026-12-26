"""Welche Nullpunkte der Bediener kennt, und was ein Programm daran verstellt hat.

Ein Programm kann alles verstellen, wovon aus LinuxCNC eine Stelle misst: das gewählte
Nullpunktsystem, jeden Nullpunkt samt Drehung, eine Verschiebung mit G52 oder G92 und die festen
Stellen von G28 und G30. Nach einem „Stopp“ bleibt es so stehen, am Ende des Programms alles außer
der Wahl des Systems. Das nächste Programm führe damit los, vielleicht quer durchs Teil (B-124).

SAFETY: The values do not tell who has set them, so this module watches when they change. From the
moment the operator acts, by a button or a typed line, it was he, and he knows. Whatever changes
between the start of a program, or of LinuxCNC, and his next command is not his doing. It stays
unknown until he confirms it in the start dialog or sets it himself.

SAFETY: He knows where zero is, not how LinuxCNC adds it up from an origin and a shift. A zero point
that he has set with G92, or while G52 was still in force, is only right together with that shift.
So the sum is remembered. If a program drops the shift, it starts somewhere he does not expect.

SAFETY: With G52 he names an amount, and counts from the zero point he knows. If a program has moved
that one, he does not end up where he wants to. With G92 he names the place itself.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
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
_HERE: Final = 20_040
_CARRIED: Final = 30_000


def shift_number(axis: int) -> int:
    """Nenne den Parameter für die Verschiebung dieser Achse durch G52 oder G92, 0 für X."""
    return 5211 + axis


def suspended_number(axis: int) -> int:
    """Nenne die Nummer für eine Verschiebung, die ausgesetzt ist (G92.2). G92.3 holt sie zurück."""
    return shift_number(axis) + _SUSPENDED


def here_number(axis: int) -> int:
    """Nenne die Nummer dafür, dass die Null in dieser Achse genau hier liegen soll (G92)."""
    return _HERE + axis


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

    def with_zero(self, system: int, axes: Iterable[int], other: ZeroPoints) -> ZeroPoints:
        """Lege die Null in diesem System dorthin, wo sie dort wirklich liegt."""
        zero = other.zero_of(system)
        return ZeroPoints(
            {**self.values, **{origin_number(system, axis): zero[axis] for axis in axes}}
        )


@dataclass(frozen=True)
class FirstSystem:
    """In diesem Nullpunktsystem fährt ein Programm zum ersten Mal an eine Stelle."""

    system: int
    """1 ist G54."""
    line: int
    is_chosen: bool
    """Das Programm hat es selbst gewählt. Sonst gilt, was die Maschine beim Start hat."""


@dataclass(frozen=True)
class Known:
    """Was der Bediener kennt."""

    points: ZeroPoints
    """Unter den Nummern der Nullpunkte steht hier, wo die Null wirklich liegt, unter denen der
    Verschiebung, von welcher er weiß. Eingerechnet ist sie schon. Das System ist das, mit dem er
    rechnet, wenn ein Programm selbst keines wählt."""
    last_system: int = 0
    """Dieses hat er zuletzt gewählt oder darin einen Nullpunkt gesetzt. 0: Seither hat er ein
    Programm bestätigt, das in einem anderen arbeitet."""
    zeroed: frozenset[int] = frozenset()
    """In diesen hat er seit dem letzten Start Nullpunkte gesetzt."""
    carried: Mapping[int, float] = field(default_factory=dict)
    """So weit liegt eine Null, unter ihrer Nummer, nur wegen einer Verschiebung woanders, deren
    Betrag er kennt. Nimmt er sie zurück, weiß er auch, wo die Null danach liegt."""

    def __post_init__(self) -> None:
        moved = {number: value for number, value in self.carried.items() if abs(value) > _SAME}
        object.__setattr__(self, "carried", moved)

    @classmethod
    def all_of(cls, now: ZeroPoints) -> Known:
        """Alles, was gerade gilt, ist ihm recht."""
        known = cls(now.taking(SHIFTS, ZeroPoints()))
        return known.confirmed_shift(now, {system: range(3) for system in _SYSTEMS})

    @property
    def believed(self) -> ZeroPoints:
        """Nenne den Stand, bei dem alles dort läge, wo er es kennt."""
        return self.points.taking((*SHIFTS, *SUSPENDED_SHIFTS), ZeroPoints())

    def with_zero(self, system: int, axes: Iterable[int], now: ZeroPoints) -> Known:
        """Er hat die Null in diesen Achsen dorthin gelegt, wo sie jetzt wirklich liegt."""
        numbers = {origin_number(system, axis) for axis in axes}
        carried = {number: self.carried[number] for number in self.carried.keys() - numbers}
        points = self.points.with_zero(system, axes, now)
        return replace(self, points=points, carried=carried)

    def confirmed_shift(self, now: ZeroPoints, axes: Mapping[int, Iterable[int]]) -> Known:
        """Er hat nur die Verschiebung bestätigt. In diesen Achsen kannte er die Null ohne sie."""
        points, carried = self.points.taking(SHIFTS, now), dict(self.carried)
        for system, ours in axes.items():
            points = points.with_zero(system, ours, now)
        for number in _ORIGINS:
            carried[number] = carried.get(number, 0.0) + points[number] - self.points[number]
        return replace(self, points=points, carried=carried)

    def with_shift(self, now: ZeroPoints, axes: frozenset[int]) -> Known:
        """Er hat die Verschiebung in diesen Achsen auf einen Betrag gesetzt oder zurückgenommen.

        SAFETY: He counts from the zero point he knows, not from the one that is there. In the other
        systems a new shift moves things that he does not think of. Only that it is gone, he knows
        for all of them.
        """
        numbers = [SHIFTS[axis] for axis in axes]
        points = self.points.taking(numbers, now)
        values, carried = dict(points.values), dict(self.carried)
        for system in _SYSTEMS:
            ours = {
                origin_number(system, other): other
                for axis in axes
                for other in points.offsets(system).axes_together(axis)
            }
            if system != now.system and (
                any(points[number] for number in numbers) or not self.carried.keys() & ours.keys()
            ):
                continue
            by_shift = points.taking(_ORIGINS, ZeroPoints()).zero_of(system)
            for number, axis in ours.items():
                values[number] += by_shift[axis] - carried.get(number, 0.0)
                carried[number] = by_shift[axis]
        return replace(self, points=ZeroPoints(values), carried=carried)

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
    ) -> Known:
        """Nenne, was er kennt, wenn er ein Programm so startet.

        ``asked`` sind die Parameter, nach denen der Dialog gefragt hat. ``systems`` sind die
        Nullpunktsysteme, in denen es arbeitet.

        SAFETY: Nobody has shown him the rest. Stopped twice, a third program ran without a word
        with what the first had left behind.
        """
        asked, systems = {*asked}, {*systems}
        known = replace(self, points=self.points.taking(asked - _ORIGINS.keys(), now))
        with_shift = bool(asked & {*SHIFTS})
        alone = now.taking(SHIFTS, ZeroPoints())
        shown = {_ORIGINS[number][0] for number in asked & _ORIGINS.keys()}
        if with_shift:
            # SAFETY: He knows about the shift. An origin that is moved as well, in an axis that
            # this program does not use, stays unknown.
            shifted = {
                system: [axis for axis in range(3) if self._is_known(system, axis, alone)]
                for system in systems - shown
            }
            known = known.confirmed_shift(now, shifted)
        for system in shown:
            known = known.with_zero(system, range(3), now if with_shift else alone)
        if first is None:
            return known
        if self.last_system in systems and self.zeroed <= {self.last_system}:
            return replace(known, zeroed=frozenset())
        # SAFETY: Several vices prepared, or one confirmed that he had not used last. From now on
        # only what he sets after this start counts. Yesterday's zero point in the other vice is no
        # reason to start the program for it today.
        return replace(known, last_system=0, zeroed=frozenset())

    def _is_known(self, system: int, axis: int, now: ZeroPoints) -> bool:
        """Melde, ob die Null dort liegt, wo der Bediener sie kennt."""
        believed = self.believed
        turned = axis != 2 and not _same(now, believed, rotation_number(system))
        here, there = now.zero_of(system)[axis], believed.zero_of(system)[axis]
        return not turned and abs(here - there) <= _SAME

    def as_text(self) -> bytes:
        """Schreibe es auf, so wie LinuxCNC seine Parameter."""
        values = {
            **self.points.values,
            _SHIFT_COUNTS: 1.0,
            _LAST_SYSTEM: float(self.last_system),
            **{_ZEROED + system: float(system in self.zeroed) for system in _SYSTEMS},
            **{_CARRIED + number: self.carried.get(number, 0.0) for number in _ORIGINS},
        }
        return b"".join(b"%d\t%.6f\n" % (number, values[number]) for number in sorted(values))

    @classmethod
    def from_text(cls, content: bytes) -> Known | None:
        """Lies es wieder. Fehlt das Ende, ist es nichts wert."""
        found = _parameters_in(content)
        if _CARRIED + max(_ORIGINS) not in found or _LAST_SYSTEM not in found:
            return None
        zeroed = frozenset(system for system in _SYSTEMS if found.get(_ZEROED + system))
        carried = {number: found.get(_CARRIED + number, 0.0) for number in _ORIGINS}
        return cls(ZeroPoints.read(content), round(found[_LAST_SYSTEM]), zeroed, carried)


class ZeroPointMemory:
    """Weiß, was der Bediener zuletzt gewählt, gesetzt oder bestätigt hat."""

    def __init__(self) -> None:
        # Der Service liest die Parameterdatei nebenher und führt zugleich Kommandos aus.
        self._lock = threading.Lock()
        self._known: Known | None = None
        self._seen: ZeroPoints | None = None
        """So war es beim letzten Blick, solange der Bediener handelt."""
        self._chosen: frozenset[int] = frozenset()
        self._here: frozenset[int] = frozenset()
        """In diesen Achsen legt seine letzte Zeile die Null genau dorthin, wo er steht."""
        self._wrong_axes: frozenset[int] = frozenset()
        self._is_computed = False
        self._zeroed: set[tuple[int, int]] = set()
        """Alles, was er seit dem letzten Start genullt hat, nach System und Achse."""
        self._before_the_start: int | None = None
        """Mit diesem Stand ging ein Start hinaus. Ein Status davon ist älter als das Programm."""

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
            self._seen = self._before_the_start = None
            self._zeroed.clear()

    def program_begins(self, revision: int) -> None:
        """Ab jetzt ändert ein Programm, was sich ändert. Es ist für diesen Stand geprüft."""
        with self._lock:
            self._seen, self._before_the_start = None, revision
            self._zeroed.clear()

    def program_refused(self) -> None:
        """Es begann doch nicht."""
        with self._lock:
            self._before_the_start = None

    def look(
        self,
        now: ZeroPoints,
        revision: int,
        *,
        wrong_axes: frozenset[int],
        is_computed: bool | None = None,
    ) -> Known:
        """Der Bediener handelt, oder er prüft ein Programm. Liefere, was er kennt.

        Nur aufrufen, wenn laut demselben Status kein Programm läuft, und immer, bevor er einen
        Nullpunkt ändert: Was bis hierher anders wurde, war er nicht.

        SAFETY: In ``wrong_axes`` the offset of another tool is in force. A zero point set there now
        is off by the difference, and the next G43 plunges the tool. Whoever looks has to say it: A
        check by a second device would take the doubt away. If ``is_computed``, his line calculates
        with values that are perhaps not the ones he knows, and he does not see what comes out.
        ``None`` means a check. It changes nothing about the line that is perhaps still on its way.
        """
        with self._lock:
            if self._known is None:
                # SAFETY: The very first look. Whether a shift, a rotation or another system is
                # anybody's intention, nobody can tell any more.
                doubtful = (SYSTEM, *SHIFTS, *SUSPENDED_SHIFTS, *map(rotation_number, _SYSTEMS))
                self._known = Known(now.taking(doubtful, ZeroPoints()))
            if revision != self._before_the_start:
                # SAFETY: Otherwise this status is older than the start. The program runs, and what
                # it changes from now on would count as the doing of the operator.
                self._seen = self._seen or now
                self._follow(now)
            self._wrong_axes = wrong_axes
            if is_computed is not None:
                self._here, self._is_computed = frozenset(), is_computed
            return self._known

    def follow(self, now: ZeroPoints) -> None:
        """Nimm nebenher auf, was gilt. Solange der Bediener handelt, hat er es so gewollt."""
        with self._lock:
            self._follow(now)

    def _follow(self, now: ZeroPoints) -> None:
        if self._seen is None or self._known is None:
            return
        changed = now.changed_from(self._seen) | self._chosen
        self._seen, self._chosen = now, frozenset()
        if self._is_computed or not changed:
            return
        known = self._known
        shifted = frozenset(
            axis
            for axis, number in enumerate(SHIFTS)
            if number in changed and not _same(now, known.points, number)
        )
        here = frozenset(axis for axis in self._here if SHIFTS[axis] in changed)
        if shifted - here:
            known = known.with_shift(now, shifted - here)
        known = replace(known, points=known.points.taking(changed - _ORIGINS.keys(), now))
        zeroed = [_ORIGINS[number] for number in sorted(changed & _ORIGINS.keys())]
        # In all the other systems G92 moves things that nobody has looked at.
        zeroed += [(now.system, axis) for axis in sorted(here)]
        for system, axis in zeroed:
            if self._is_reliable(system, axis, now, known.points):
                known = known.with_zero(system, [axis], now)
        self._zeroed.update(zeroed)
        if {(now.system, axis) for axis in range(3)} <= self._zeroed:
            # Alle drei Achsen gerade hier genullt: Dieses meint er, auch wenn er es nie wählte.
            known = replace(known, points=known.points.taking([SYSTEM], now))
        systems = {system for system, _ in zeroed}
        if any(now[SHIFTS[axis]] for axis in shifted):
            systems.add(now.system)
        last = now.system if SYSTEM in changed or now.system in systems else max(systems, default=0)
        self._known = replace(
            known, last_system=last or known.last_system, zeroed=known.zeroed | systems
        )

    def _is_reliable(self, system: int, axis: int, now: ZeroPoints, points: ZeroPoints) -> bool:
        """Melde, ob die Null dort liegt, wo der Bediener sie jetzt hinlegen wollte.

        SAFETY: „G10 L20“ calculates with the shift and the rotation that are still there, „G10 L2“
        does not. If a program has left them behind, nobody can tell which of both he meant.
        """
        together = now.offsets(system).axes_together(axis)
        numbers = [SHIFTS[one] for one in together]
        if axis != 2:
            numbers.append(rotation_number(system))
        return not together & self._wrong_axes and _same(now, points, *numbers)

    def choose(self, *numbers: int) -> None:
        """Der Bediener hat das ausdrücklich gesetzt, auch wenn es vorher schon so war."""
        with self._lock:
            self._here |= {axis for axis in range(3) if here_number(axis) in numbers}
            self._chosen |= {*numbers} - {here_number(axis) for axis in range(3)}

    @property
    def is_behind(self) -> bool:
        """Melde, ob er etwas gesetzt hat, das der nächste Blick erst noch aufnehmen muss."""
        with self._lock:
            return bool(self._chosen)

    def confirm(self, known: Known) -> None:
        """Der Bediener hat ein Programm gestartet. Das kennt er jetzt, siehe ``confirming``."""
        with self._lock:
            self._known = known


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
