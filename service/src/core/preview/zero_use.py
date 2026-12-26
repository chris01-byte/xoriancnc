"""Mit welchen Nullpunkten rechnet ein Programm, die es nicht selbst gesetzt hat?

Danach richtet sich die Startprüfung: Hat ein früheres Programm einen davon verstellt, fragt sie.
Was dieses Programm vorher selbst setzt oder zurücknimmt, zählt nicht (ADR-0026).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

from core.preview.program_text import Block
from core.zero_points import (
    FIXED_PLACES,
    SHIFTS,
    SUSPENDED_SHIFTS,
    FirstSystem,
    ZeroPoints,
    fixed_place_number,
    numbers_of,
    origin_number,
    rotation_number,
    shift_number,
    suspended_number,
)

_CHOOSES_SYSTEM: Final = (54.0, 55.0, 56.0, 57.0, 58.0, 59.0, 59.1, 59.2, 59.3)
_FIXED: Final = ((28.0, 28.1, 28), (30.0, 30.1, 30))
"""Damit fährt es an eine feste Stelle, damit legt es sie fest."""
# Der Interpreter rechnet in Zoll. Zurück in Millimetern stimmt es nicht mehr ganz.
_SAME: Final = 1e-4


class ZeroUse:
    """Verfolgt ein Programm Satz für Satz.

    SAFETY: A value counts as the one from the start as long as it is the same and no line has set
    it. LinuxCNC reports every value again whenever a program chooses a system, so such a report
    alone says nothing. A computed word hides what it sets, then it counts as well: A question too
    many is better than one too few.
    """

    def __init__(self, start: ZeroPoints) -> None:
        self._start = start
        self._own: set[int] = set()
        """Das hat ein Satz selbst gesetzt."""
        self._chooses = False
        self._settled: set[int] = set()
        self.lines: dict[int, int] = {}
        """Je Parameter die erste Zeile, die mit dem Wert vom Start rechnet."""
        self.first: FirstSystem | None = None

    def take_note(self, block: Block, system: int, line: int) -> None:
        """Ein Satz kommt an die Reihe. ``system`` gilt noch davor."""
        if block.has("g", *_CHOOSES_SYSTEM):
            self._chooses = True
        named = [axis for axis, letter in enumerate("xyz") if block.has(letter)]
        for goes, stores, code in _FIXED:
            if block.has("g", goes):
                for axis in named or range(3):  # Ohne eine Achse fahren alle.
                    self._use(fixed_place_number(code, axis), line)
            elif block.has("g", stores):
                self._own.update(FIXED_PLACES[code])
        if block.has("g", 52.0, 92.0):
            if block.has("g", 92.0):
                # SAFETY: G92 keeps the distance to the zero point that holds now. After G55 that
                # distance is off by as much as the zero point of G54 was.
                for axis in self._measured_axes(named, system, line):
                    self._use(origin_number(system, axis), line)
            for axis in named:
                self._own |= {shift_number(axis), suspended_number(axis)}
        elif block.has("g", 92.1):
            self._own.update(SHIFTS, SUSPENDED_SHIFTS)
        elif block.has("g", 92.2):
            self._own.update(SHIFTS)
        elif block.has("g", 92.3):
            for axis in range(3):
                if suspended_number(axis) not in self._own:
                    # Vielleicht hat es selbst ausgesetzt, was beim Start galt.
                    self.lines.setdefault(suspended_number(axis), line)
                    self.lines.setdefault(shift_number(axis), line)
        elif block.has("g", 10.0) and block.has("l", 2.0, 20.0):
            self._set_origin(block, named, system, line)

    def _set_origin(self, block: Block, named: Sequence[int], system: int, line: int) -> None:
        place = block.number("p") if block.has("p") else 0.0
        if place is None:
            return
        target = round(place) or system
        if block.has("l", 20.0):
            # SAFETY: „G10 L20“ calculates with the shift that still holds. If the program takes it
            # back only afterwards, its zero point is off by as much.
            needed = self._measured_axes(named, target, line)
            for axis in needed:
                self._use(shift_number(axis), line)
                if needed != {*named}:
                    self._use(origin_number(target, axis), line)
        self._own.update(origin_number(target, axis) for axis in named)
        if block.has("r"):
            self._own.add(rotation_number(target))

    def _measured_axes(self, named: Sequence[int], system: int, line: int) -> set[int]:
        """Nenne die Achsen, deren Lage zählt, wenn ein Satz dort nullt, wo sie gerade stehen.

        X und Y hängen von der Drehung ab, und gedreht jede auch von der anderen.
        """
        axes, rotation = {*named}, rotation_number(system)
        if axes & {0, 1}:
            self._use(rotation, line)
            if rotation in self._own or self._start[rotation] != 0:
                axes |= {0, 1}
        return axes

    def is_settled(self, system: int) -> bool:
        """Melde, ob es in diesem Nullpunktsystem nichts mehr zu erfahren gibt."""
        return system in self._settled

    def move(self, placed: Sequence[bool], now: ZeroPoints, line: int) -> None:
        """Eine Bewegung stellt diese Achsen an eine Stelle, für die der Nullpunkt zählt."""
        axes = {axis for axis in range(3) if placed[axis]}
        if not axes:
            return
        system = now.system
        if self.first is None:
            chosen = self._chooses or system != self._start.system
            self.first = FirstSystem(system, line, chosen)
        if axes & {0, 1}:
            self._use_if_kept(rotation_number(system), now, line)
            if now[rotation_number(system)] != 0:
                axes |= {0, 1}  # Gedreht hängt jede von beiden an der anderen.
        for axis in axes:
            self._use_if_kept(shift_number(axis), now, line)
            self._use_if_kept(origin_number(system, axis), now, line)
        if self.lines.keys() | self._own >= {*SHIFTS, *numbers_of(system)}:
            self._settled.add(system)

    def with_reads(self, reads: Mapping[int, int]) -> tuple[tuple[int, int], ...]:
        """Nenne alles, womit es rechnet. ``reads`` sind Parameter, die sein Text selbst nennt."""
        return tuple(
            (number, min(lines))
            for number in sorted({*self.lines, *reads})
            if (lines := [found[number] for found in (self.lines, reads) if number in found])
        )

    def _use_if_kept(self, number: int, now: ZeroPoints, line: int) -> None:
        if abs(now[number] - self._start[number]) <= _SAME:
            self._use(number, line)

    def _use(self, number: int, line: int) -> None:
        if number not in self._own:
            self.lines.setdefault(number, line)
