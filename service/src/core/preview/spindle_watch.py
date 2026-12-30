"""Ob sich die Spindel dreht, wo ein Programm im Vorschub fährt, und wie schnell sie dabei läuft."""

from __future__ import annotations

from typing import Final, NamedTuple

from core.preview.job import SpindleSpeed
from core.preview.program_text import Block

_TURNING: Final = frozenset({3, 4})
"""M3 oder M4 gilt."""


class _Held(NamedTuple):
    """Was für die Spindel gilt, während ein Satz fährt."""

    code: int
    rpm: float
    named: float | None
    """Die Drehzahl, die das Programm zuletzt genannt hat. Meist ist es dieselbe."""
    speed_line: int
    """Hier hat es sie genannt oder die Spindel damit eingeschaltet."""
    on_line: int
    """Hier hat es sie mit diesem Werkzeug zuletzt eingeschaltet, 0 heißt gar nicht."""
    has_switched: bool
    """Es hat sie schon selbst geschaltet. Davor gilt, was jemand von Hand eingestellt hat."""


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

    SAFETY: Whether a speed is meant for this tool is decided by its value and not by the words in
    between. At the end of a subprogram M73 brings the old one back without a word (B-242).
    """

    def __init__(self, tool: int = 0, *, brings_speeds_back: bool = False) -> None:
        """``tool`` steckt beim Start. ``brings_speeds_back`` heißt, dass es ``M72`` oder ``M73``
        benutzt."""
        self.off_from_start_line: int | None = None
        """Hier schneidet es vielleicht, bevor es die Spindel zum ersten Mal selbst schaltet."""
        self.off_line: int | None = None
        """Hier schneidet es vielleicht, und ausgeschaltet hat es sie selbst."""
        self.standing_from_start_line: int | None = None
        """Hier fährt es im Vorschub mit ``S0``, bevor es die Spindel selbst schaltet."""
        self.standing_line: int | None = None
        """Hier fährt es im Vorschub mit ``S0``."""
        self.unnamed_speed_line: int | None = None
        """Hier schaltet es sie ein, und sie dreht mit einer Drehzahl, die es nicht genannt hat."""
        self.unnamed_feed_line: int | None = None
        """Ebenso, und ein Vorschub wartet auf sie."""
        self.carried_speed: SpindleSpeed | None = None
        """Hier dreht sie so schnell wie mit dem Werkzeug davor, und für dieses hat das Programm die
        Drehzahl nie genannt."""
        self.slowest: SpindleSpeed | None = None
        self.fastest: SpindleSpeed | None = None

        self._tool = tool
        self._brings_speeds_back = brings_speeds_back
        self._named_for: dict[float, set[int]] = {}
        """Für welche Werkzeuge das Programm eine Drehzahl genannt hat."""
        self._named: float | None = None
        self._has_cut_with_it = False
        """Mit der zuletzt genannten ist es schon im Vorschub gefahren."""
        self._computes_speed = False
        """Der Satz davor berechnet eine. Welche es ist, zeigt erst der Stand nach ihm."""
        self._has_switched = False
        self._on_line = self._speed_line = 0
        self._feeds = self._may_cut = False
        self._reading: int | None = None
        """Diese Zeile liest LinuxCNC gerade, und es hält vielleicht Fahrten zurück."""
        self._read_ahead: dict[int, set[_Held]] = {}
        """Was in Zeilen galt, deren Fahrt vielleicht noch aussteht."""
        self._has_released = False
        """LinuxCNC hat welche freigegeben, und zwar immer alle auf einmal."""

    def read(self, line: int, block: Block, code: int, rpm: float, *, is_ahead: bool) -> None:
        """Merke dir, was ein Satz von der Spindel verlangt. ``code`` und ``rpm`` gelten vor ihm.

        ``is_ahead`` sagt, dass LinuxCNC vielleicht Fahrten zurückhält: Mit Fräserradiuskorrektur
        kennt es ihr Ende erst, wenn es die nächsten gelesen hat, auch über ein ``M5`` hinweg.

        SAFETY: The number of a line does not tell whether it was read before the M5. A loop jumps
        back, and the second pass cut with the spindle at rest (B-241). So every line keeps what was
        in force when it was read, once for each pass. Without jumps the numbers rise. There only
        the lines that switch the spindle come here, and for the others the one before them counts.
        """
        held = self._held(code, rpm)
        if self._has_released and not self._feeds:
            self.catch_up()
        if self._reading is not None:
            self._read_ahead.setdefault(self._reading, set()).add(held)
        self._reading = line if is_ahead else None
        if block.has("s"):
            self._speed_line = line
            named = block.number("s")
            self._computes_speed = named is None
            if named is not None:
                self._name(abs(named))
        if block.has("m", 3.0, 4.0):
            self._on_line = self._speed_line = line
        self._has_switched = self._has_switched or block.has("m", 3.0, 4.0, 5.0, 6.0)

    def change_tool(self, number: int) -> None:
        """Ein Werkzeug kommt in die Spindel, und LinuxCNC schaltet sie dafür aus."""
        self._tool, self._on_line = number, 0
        if self._named is not None and not self._has_cut_with_it:
            # So schreiben es viele: zuerst das S für das nächste Werkzeug, dann der Wechsel.
            self._named_for[self._named].add(number)

    def catch_up(self) -> None:
        """LinuxCNC hält keine Fahrt mehr zurück."""
        self._read_ahead.clear()
        self._has_released = False

    def feed(self, *, may_cut: bool) -> None:
        """Die laufende Zeile fährt im Vorschub. Geradewegs nach oben schneidet sie dabei nichts."""
        self._feeds = True
        self._may_cut = self._may_cut or may_cut

    def end_line(self, line: int, code: int, rpm: float) -> None:
        """Beurteile eine Zeile, in der Zeit vergeht.

        ``code`` und ``rpm`` gelten nach dem Satz, den LinuxCNC gerade gelesen hat. Es schaltet die
        Spindel vor der Fahrt, auch wenn beides im selben Satz steht.
        """
        now = self._held(code, rpm)
        if not self._read_ahead:
            self._judge(line, now)
        else:
            for held in sorted(self._held_in(line, now), key=lambda each: each.speed_line):
                self._judge(line, held)
            self._has_released = self._has_released or line != self._reading
        self._feeds = self._may_cut = False

    def _held_in(self, line: int, now: _Held) -> set[_Held]:
        """Nenne, was in dieser Zeile galt, als LinuxCNC sie las. In einer Schleife kann es mehreres
        sein."""
        held = self._read_ahead.get(line)
        if held is not None:
            return held | {now} if line == self._reading else held
        if self._reading is None or line >= self._reading:
            return {now}
        before = max((read for read in self._read_ahead if read < line), default=None)
        return {now} if before is None else self._read_ahead[before]

    def _held(self, code: int, rpm: float) -> _Held:
        rpm = abs(rpm)
        if self._computes_speed:
            self._computes_speed = False
            if not (self._brings_speeds_back and rpm in self._named_for):
                self._name(rpm)
            # SAFETY: Otherwise M73 may already have brought the old one back, and it would pass for
            # the one that was calculated for the new tool.
        return _Held(code, rpm, self._named, self._speed_line, self._on_line, self._has_switched)

    def _name(self, rpm: float) -> None:
        self._named, self._has_cut_with_it = rpm, False
        self._named_for.setdefault(rpm, set()).add(self._tool)

    def _judge(self, line: int, held: _Held) -> None:
        tools = self._named_for.get(held.rpm)
        if held.code not in _TURNING:
            if self._may_cut and held.has_switched:
                self.off_line = self.off_line or line
            elif self._may_cut:
                self.off_from_start_line = self.off_from_start_line or line
            if self._feeds and not held.has_switched and held.rpm == 0 and tools is not None:
                self.standing_from_start_line = self.standing_from_start_line or line
            return
        is_named = held.rpm == held.named
        if self._feeds and held.rpm == self._named:
            self._has_cut_with_it = True
        begins = held.on_line if is_named or tools is None else 0
        if tools is None:
            self.unnamed_speed_line = self.unnamed_speed_line or begins or line
            if self._feeds:
                self.unnamed_feed_line = self.unnamed_feed_line or begins or line
        elif held.rpm != 0:
            if self._tool not in tools and self.carried_speed is None:
                self.carried_speed = SpindleSpeed(held.rpm, begins or line)
            self._note_speed(held.rpm, held.speed_line if is_named else line)
        elif self._feeds:
            # Bei jedem Vorschub wartet LinuxCNC auf sie, auch nach oben.
            self.standing_line = self.standing_line or line

    def _note_speed(self, rpm: float, line: int) -> None:
        if self.slowest is None or rpm < self.slowest.rpm:
            self.slowest = SpindleSpeed(rpm, line)
        if self.fastest is None or rpm > self.fastest.rpm:
            self.fastest = SpindleSpeed(rpm, line)
