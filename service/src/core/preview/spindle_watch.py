"""Ob sich die Spindel dreht, wo ein Programm im Vorschub fährt, und wie schnell sie dabei läuft."""

from __future__ import annotations

from typing import Final

from core.preview.job import SpindleSpeed
from core.preview.program_text import Block

_TURNING: Final = frozenset({3, 4})
"""M3 oder M4 gilt."""


class SpindleWatch:
    """Verfolgt die Spindel durch ein Programm.

    SAFETY: LinuxCNC says nothing about any of it. M6 switches the spindle off, and a program that
    forgets the next M3 pushes a cutter at rest through the part. With S0 it waits for ever in front
    of the cut. And after M3 without an S the spindle turns as fast as in the program before, or as
    with the tool before.

    What counts is not the word but what happens with it. „M3“ and „S12000“ in the next line are
    fine, for nothing moves in between.

    SAFETY: Every feed sideways or down counts as a cut. No program says how high the part is. Twice
    its heights were taken for a hint, and each time there was a way for a cutter at rest to go
    through the part without a question (B-224, B-235).
    """

    def __init__(self) -> None:
        self.off_from_start_line: int | None = None
        """Hier schneidet es vielleicht, bevor es die Spindel zum ersten Mal selbst schaltet."""
        self.off_line: int | None = None
        """Hier schneidet es vielleicht, und ausgeschaltet hat es sie selbst."""
        self.standing_line: int | None = None
        """Hier fährt es im Vorschub mit ``S0``."""
        self.unnamed_speed_line: int | None = None
        """Hier schaltet es sie ein, und sie dreht mit einer Drehzahl, die es nicht genannt hat."""
        self.unnamed_feed_line: int | None = None
        """Ebenso, und ein Vorschub wartet auf sie."""
        self.carried_speed: SpindleSpeed | None = None
        """Hier schaltet es sie nach einem Werkzeugwechsel ein, und sie dreht so schnell wie mit dem
        Werkzeug davor."""
        self.slowest: SpindleSpeed | None = None
        self.fastest: SpindleSpeed | None = None
        self._names_speed = False
        self._has_cut_with_speed = self._carries_speed = False
        """Mit der letzten Drehzahl ist es schon im Vorschub gefahren, und zwar mit einem anderen
        Werkzeug."""
        self._has_switched = False
        self._on_line = self._speed_line = 0
        self._feeds = self._may_cut = False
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
        if block.has("m", 6.0):
            self._carries_speed = self._has_cut_with_speed
        if block.has("s"):
            self._names_speed, self._speed_line = True, line
            self._has_cut_with_speed = self._carries_speed = False
        if block.has("m", 3.0, 4.0):
            self._on_line = self._speed_line = line
        self._has_switched = self._has_switched or switches

    def catch_up(self) -> None:
        """LinuxCNC hält keine Fahrt mehr zurück."""
        self._read_ahead.clear()

    def feed(self, *, may_cut: bool) -> None:
        """Die laufende Zeile fährt im Vorschub. Geradewegs nach oben schneidet sie dabei nichts."""
        self._feeds = True
        self._may_cut = self._may_cut or may_cut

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
        feeds, may_cut = self._feeds, self._may_cut
        self._feeds = self._may_cut = False
        if code not in _TURNING:
            if may_cut and self._has_switched:
                self.off_line = self.off_line or line
            elif may_cut:
                self.off_from_start_line = self.off_from_start_line or line
            return
        self._has_cut_with_speed = self._has_cut_with_speed or feeds
        if not self._names_speed:
            self.unnamed_speed_line = self.unnamed_speed_line or self._on_line
            if feeds:
                self.unnamed_feed_line = self.unnamed_feed_line or self._on_line
        elif rpm != 0:
            now = SpindleSpeed(abs(rpm), speed_line)
            if self._carries_speed:
                self.carried_speed = self.carried_speed or now
            self._note_speed(now)
        elif feeds:
            # Bei jedem Vorschub wartet LinuxCNC auf sie, auch nach oben.
            self.standing_line = self.standing_line or line

    def _note_speed(self, now: SpindleSpeed) -> None:
        if self.slowest is None or now.rpm < self.slowest.rpm:
            self.slowest = now
        if self.fastest is None or now.rpm > self.fastest.rpm:
            self.fastest = now
