"""Ob sich die Spindel dreht, wo ein Programm schneidet, und wie schnell sie dabei läuft."""

from __future__ import annotations

import math
from typing import Final

from core.preview.job import SpindleSpeed
from core.preview.program_text import Block

_SAME_HEIGHT_MM: Final = 0.001
_TURNING: Final = frozenset({3, 4})
"""M3 oder M4 gilt."""


class SpindleWatch:
    """Verfolgt die Spindel durch ein Programm.

    SAFETY: LinuxCNC says nothing about any of it. M6 switches the spindle off, and a program that
    forgets the next M3 pushes a cutter at rest through the part. With S0 it waits for ever in front
    of the cut, and after M3 without an S the spindle turns as fast as in the program before.

    What counts is not the word but what happens with it. „M3“ and „S12000“ in the next line are
    fine, for nothing moves in between.

    Not every feed cuts: Some programs only know feeds, and park like that behind their last M5.
    But free for sure is only what lies as high as every place from which the program went down to
    a cut. A rapid at rest proves nothing. It may pass beside the part, as deep as the next cut, or
    go down between the walls of a pocket (B-224).
    """

    def __init__(self) -> None:
        self.off_from_start_line: int | None = None
        """Hier schneidet es, bevor es die Spindel zum ersten Mal selbst schaltet."""
        self.off_line: int | None = None
        """Hier schneidet es, und ausgeschaltet hat es sie selbst."""
        self.standing_line: int | None = None
        """Hier schneidet es mit ``S0``."""
        self.unnamed_speed_line: int | None = None
        """Hier schaltet es sie ein, und sie dreht mit einer Drehzahl, die es nicht genannt hat."""
        self.unnamed_feed_line: int | None = None
        """Ebenso, und ein Vorschub wartet auf sie."""
        self.slowest: SpindleSpeed | None = None
        self.fastest: SpindleSpeed | None = None
        self._names_speed = False
        self._has_switched = False
        self._on_line = self._speed_line = 0
        self._moves: list[tuple[float, float, bool, bool]] = []
        self._came_from_mm = math.inf
        """Von dort fuhr es zuletzt hinab. Am Anfang weiß niemand, wie hoch das Teil ist."""
        self._stands_on_top = False
        self._reaches_mm = -math.inf
        """Bis dorthin reicht vielleicht das Teil: von dort fuhr es zu einem Schnitt hinab."""
        self._at_rest: dict[bool, list[tuple[int, float]]] = {True: [], False: []}
        """Zeilen, in denen es im Vorschub fuhr und die Spindel stand, jede tiefer als die davor.
        Der Schlüssel sagt, ob es sie da schon einmal selbst geschaltet hatte."""
        self._plunges: list[tuple[int, float, float, bool]] = []
        """Die letzten Zeilen, in denen es mit stehender Spindel im Vorschub nur hinabfuhr. Ob es
        ein Schnitt war, zeigt erst die nächste Fahrt."""
        self._read_ahead: list[tuple[int, int, float, int]] = []
        """Zeilen, die sie schalten, während frühere Fahrten noch ausstehen, und was vorher galt."""

    def read(self, line: int, block: Block, code: int, rpm: float, *, is_ahead: bool) -> None:
        """Merke dir, was ein Satz von der Spindel verlangt. ``code`` und ``rpm`` gelten vor ihm.

        ``is_ahead`` sagt, dass LinuxCNC noch Fahrten zurückhält: Mit Fräserradiuskorrektur kennt es
        ihr Ende erst, wenn es die nächsten gelesen hat, auch über ein ``M5`` hinweg.
        """
        switches = block.has("m", 3.0, 4.0, 5.0, 6.0)
        if is_ahead and (switches or block.has("s")):
            self._read_ahead.append((line, code, rpm, self._speed_line))
        if block.has("s"):
            self._names_speed, self._speed_line = True, line
        if block.has("m", 3.0, 4.0):
            self._on_line = self._speed_line = line
        self._has_switched = self._has_switched or switches

    def catch_up(self) -> None:
        """LinuxCNC hält keine Fahrt mehr zurück."""
        self._read_ahead.clear()

    def move(self, begins_mm: float, ends_mm: float, *, is_sideways: bool, is_rapid: bool) -> None:
        """Merke dir eine Fahrt der laufenden Zeile. Die Höhen sind die der wirklichen Spitze."""
        if is_sideways or abs(ends_mm - begins_mm) > _SAME_HEIGHT_MM:
            self._moves.append((begins_mm, ends_mm, is_sideways, is_rapid))

    def lift_for_change(self) -> None:
        """Vor ``M6`` fährt Z ganz nach oben."""
        self._count_plunges()
        self._stands_on_top = True

    def probe(self) -> None:
        """Es tastet. Wer dafür im Vorschub herunterkommt, schneidet nicht."""
        self._plunges.clear()

    def end_line(self, line: int, code: int, rpm: float) -> None:
        """Beurteile eine Zeile, in der Zeit vergeht.

        ``code`` und ``rpm`` gelten nach ihr. LinuxCNC schaltet die Spindel vor der Fahrt, auch wenn
        beides im selben Satz steht.
        """
        speed_line = self._speed_line
        for changed_at, *before in self._read_ahead:
            if line < changed_at:
                code, rpm, speed_line = before
                break
        is_on = code in _TURNING
        if is_on and not self._names_speed:
            self.unnamed_speed_line = self.unnamed_speed_line or self._on_line
            if any(not is_rapid for *_, is_rapid in self._moves):
                self.unnamed_feed_line = self.unnamed_feed_line or self._on_line
        elif is_on and rpm != 0:
            self._note_speed(SpindleSpeed(abs(rpm), speed_line))
        turns = is_on and (rpm != 0 or not self._names_speed)
        for begins_mm, ends_mm, is_sideways, is_rapid in self._moves:
            if is_on and not turns and not is_rapid:
                # Bei jedem Vorschub wartet LinuxCNC auf sie, auch nach oben.
                self.standing_line = self.standing_line or line
            self._judge(
                line, begins_mm, ends_mm, is_sideways=is_sideways, is_rapid=is_rapid, is_on=is_on
            )
        self._moves.clear()

    def finish(self) -> None:
        """Das Programm ist zu Ende. Erst jetzt steht fest, wie hoch das Teil vielleicht reicht."""
        self._count_plunges()
        free_mm = self._reaches_mm - _SAME_HEIGHT_MM
        self.off_from_start_line, self.off_line = (
            next((line for line, height_mm in self._at_rest[own] if height_mm < free_mm), None)
            for own in (False, True)
        )

    def _judge(
        self,
        line: int,
        begins_mm: float,
        ends_mm: float,
        *,
        is_sideways: bool,
        is_rapid: bool,
        is_on: bool,
    ) -> None:
        if self._stands_on_top:
            # Erst jetzt steht fest, wie weit das neue Werkzeug herabreicht.
            self._came_from_mm, self._stands_on_top = begins_mm, False
        falls = ends_mm < begins_mm - _SAME_HEIGHT_MM
        plunges = falls and not is_sideways and not is_rapid
        if self._plunges and (is_on or not plunges):
            glides = is_sideways and is_rapid and not falls
            if not (plunges or glides):
                self._count_plunges()
            # Sonst kam es nur langsam bis in die Nähe: Die Spindel läuft jetzt, und es fährt weiter
            # hinab, oder es geht dort im Eilgang zur Seite.
            self._plunges.clear()
        if falls:
            self._came_from_mm = begins_mm
        if is_rapid:
            return
        if is_sideways or (is_on and falls):
            self._reaches_mm = max(self._reaches_mm, self._came_from_mm)
        if is_on:
            return
        if is_sideways:
            self._note_rest(line, min(begins_mm, ends_mm), self._has_switched)
        elif falls:
            self._plunges.append((line, ends_mm, begins_mm, self._has_switched))

    def _count_plunges(self) -> None:
        """Bei stehender Spindel hinab ins Teil: Das war ein Schnitt."""
        for line, height_mm, from_mm, has_switched in self._plunges:
            self._reaches_mm = max(self._reaches_mm, from_mm)
            self._note_rest(line, height_mm, has_switched)
        self._plunges.clear()

    def _note_rest(self, line: int, height_mm: float, has_switched: bool) -> None:
        lines = self._at_rest[has_switched]
        if not lines or height_mm < lines[-1][1]:
            lines.append((line, height_mm))

    def _note_speed(self, now: SpindleSpeed) -> None:
        if self.slowest is None or now.rpm < self.slowest.rpm:
            self.slowest = now
        if self.fastest is None or now.rpm > self.fastest.rpm:
            self.fastest = now
