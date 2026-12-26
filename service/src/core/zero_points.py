"""Welche Nullpunkte der Bediener kennt, und was ein Programm daran verstellt hat.

Ein Programm kann alles verstellen, wovon aus LinuxCNC eine Stelle misst: das gewählte
Nullpunktsystem, jeden Nullpunkt samt Drehung, eine Verschiebung mit G52 oder G92 und die festen
Stellen von G28 und G30. Nach einem „Stopp“ bleibt es so stehen, am Ende des Programms alles außer
der Wahl des Systems. Das nächste Programm führe damit los, vielleicht quer durchs Teil (B-124).

SAFETY: The values do not tell who has set them, so this module watches when they change. From the
moment the operator acts, by a button or a typed line, it was he, and he knows. Whatever changes
between the start of a program, or of LinuxCNC, and his next command is not his doing. It stays
unknown until he confirms it in the start dialog or sets it himself.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Final

from core.machine.offsets import Offsets
from core.state_machine import COORDINATE_SYSTEMS

SYSTEM: Final = 5220
"""Unter dieser Nummer legt LinuxCNC ab, welches Nullpunktsystem gilt."""
_SHIFT_COUNTS: Final = 5210
"""Steht hier 0, gilt keine Verschiebung, auch wenn LinuxCNC noch eine aufhebt."""
_SAME: Final = 0.001
_PARAMETER: Final = re.compile(rb"^(\d+)\s+(\S+)", re.MULTILINE)
# Die nächsten gibt es nur hier, nicht in LinuxCNC.
_SUSPENDED: Final = 10_000
_BY_HAND: Final = 20_000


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

    def __getitem__(self, number: int) -> float:
        return self.values[number]

    def changed_from(self, other: ZeroPoints) -> frozenset[int]:
        """Nenne alles, was hier anders ist."""
        return frozenset(n for n in NUMBERS if abs(self[n] - other[n]) > _SAME)

    def taking(self, numbers: Iterable[int], other: ZeroPoints) -> ZeroPoints:
        """Übernimm diese Werte von dort."""
        return ZeroPoints({**self.values, **{number: other[number] for number in numbers}})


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
    """Darin auch das Nullpunktsystem, mit dem er rechnet, wenn ein Programm selbst keines wählt."""
    system_by_hand: int = 0
    """Dieses hat er zuletzt gewählt, oder darin einen Nullpunkt gesetzt. 0: Seither hat er ein
    Programm bestätigt, das in einem anderen arbeitet."""

    def as_text(self) -> bytes:
        """Schreibe es auf, so wie LinuxCNC seine Parameter."""
        values = {**self.points.values, _SHIFT_COUNTS: 1.0, _BY_HAND: float(self.system_by_hand)}
        return b"".join(b"%d\t%.6f\n" % (number, values[number]) for number in sorted(values))

    @classmethod
    def from_text(cls, content: bytes) -> Known | None:
        """Lies es wieder. Fehlt das Ende, ist es nichts wert."""
        by_hand = _parameters_in(content).get(_BY_HAND)
        return None if by_hand is None else cls(ZeroPoints.read(content), round(by_hand))


class ZeroPointMemory:
    """Weiß, was der Bediener zuletzt gewählt, gesetzt oder bestätigt hat."""

    def __init__(self) -> None:
        # Der Service liest die Parameterdatei nebenher und führt zugleich Kommandos aus.
        self._lock = threading.Lock()
        self._known: Known | None = None
        self._seen: ZeroPoints | None = None
        """So war es beim letzten Blick, solange der Bediener handelt."""
        self._chosen: frozenset[int] = frozenset()
        self._before_the_start: int | None = None
        """Mit diesem Stand ging ein Start hinaus. Ein Status davon ist älter als das Programm."""

    @property
    def known(self) -> Known | None:
        """Nenne, was der Bediener kennt, ``None`` vor dem ersten Blick."""
        with self._lock:
            return self._known

    def recall(self, known: Known | None) -> None:
        """LinuxCNC beginnt neu. ``known`` stammt vom letzten Mal.

        SAFETY: It always begins in G54, whatever the operator was working in. That is not his
        doing.
        """
        with self._lock:
            self._known = self._known or known
            self._seen = self._before_the_start = None

    def program_begins(self, revision: int) -> None:
        """Ab jetzt ändert ein Programm, was sich ändert. Es ist für diesen Stand geprüft."""
        with self._lock:
            self._seen, self._before_the_start = None, revision

    def program_refused(self) -> None:
        """Es begann doch nicht."""
        with self._lock:
            self._before_the_start = None

    def look(self, now: ZeroPoints, revision: int) -> Known:
        """Der Bediener handelt. Liefere, was er kennt.

        Nur aufrufen, wenn laut demselben Status kein Programm läuft, und immer, bevor er einen
        Nullpunkt ändert: Was bis hierher anders wurde, war er nicht.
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
        origins = changed & _ORIGINS.keys()
        points = self._known.points.taking(changed - origins, now)
        # SAFETY: „G10 L20“ calculates with the shift and the rotation that are still there. If a
        # program has left them behind, the zero point is wrong as soon as they are gone.
        unknown = now.changed_from(points)
        reliable = [
            number
            for number in origins
            for system, axis in (_ORIGINS[number],)
            if shift_number(axis) not in unknown
            and (axis == 2 or rotation_number(system) not in unknown)
        ]
        by_hand = self._known.system_by_hand
        if SYSTEM in changed:
            by_hand = now.system
        elif origins:
            by_hand = _ORIGINS[max(origins)][0]
        self._known = Known(points.taking(reliable, now), by_hand)

    def choose(self, *numbers: int) -> None:
        """Der Bediener hat das ausdrücklich gesetzt, auch wenn es vorher schon so war."""
        with self._lock:
            self._chosen |= set(numbers)

    def confirm(
        self, known: Known, now: ZeroPoints, numbers: Iterable[int], first: FirstSystem | None
    ) -> None:
        """Der Bediener hat ein Programm gestartet. ``known`` kannte er bei der Prüfung.

        Bekannt ist jetzt auch, womit es rechnet. Was es nicht benutzt, hat ihm niemand gezeigt.
        ``first`` ist das erste Nullpunktsystem, in dem es arbeitet.
        """
        points, by_hand = known.points.taking(numbers, now), known.system_by_hand
        if first is not None:
            if not first.is_chosen:
                # SAFETY: Only then. After a stop in a G55 that a program had chosen itself, the
                # next one would run in it, and nobody expects that.
                points = points.taking([SYSTEM], now)
            if first.system != by_hand:
                by_hand = 0
        with self._lock:
            self._known = Known(points, by_hand)


def _parameters_in(content: bytes) -> dict[int, float]:
    found: dict[int, float] = {}
    for number, value in _PARAMETER.findall(content):
        with suppress(ValueError):
            found[int(number)] = float(value)
    return found
