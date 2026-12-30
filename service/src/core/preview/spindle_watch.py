"""Ob sich die Spindel dreht, wo ein Programm im Vorschub fährt, und wie schnell sie dabei läuft."""

from __future__ import annotations

from typing import Final, NamedTuple

from core.preview.job import SpindleSpeed
from core.preview.program_text import Block

_TURNING: Final = frozenset({3, 4})
"""M3 oder M4 gilt."""
MOST_PLACES: Final = 7
"""So viele Stellen derselben Art merkt sich die Wache. Mehr liest niemand."""


class _Held(NamedTuple):
    """Was für die Spindel gilt, während ein Satz fährt."""

    code: int
    rpm: float
    is_named: bool
    """Das Programm hat diese Drehzahl schon einmal genannt."""
    is_meant: bool
    """Und zwar für das Werkzeug, das jetzt steckt."""
    is_doubtful: bool
    """Das aber nur, wenn die Spindel beim Start noch stand."""
    is_latest: bool
    """Es ist die zuletzt genannte."""
    is_direction_meant: bool
    """Auch die Drehrichtung hat es für dieses Werkzeug genannt."""
    speed_line: int
    """Hier hat es sie genannt oder die Spindel damit eingeschaltet."""
    on_line: int
    """Hier hat es sie mit diesem Werkzeug zuletzt eingeschaltet, 0 heißt gar nicht."""
    off_line: int
    """Hier hat es sie zuletzt ausgeschaltet. 0 heißt: Das war kein Wort, sondern ``M73``."""
    switches: int
    """So oft hat es sie schon selbst geschaltet. Bei 0 gilt, was von Hand eingestellt ist."""
    is_known: bool = True
    """Sonst weiß niemand, welche Drehzahl es ist, und nur die Richtung zählt."""


class _Pause(NamedTuple):
    """Ein Satz wartet, und niemand meldet, wie lange. ``code``, ``rpm`` und ``switches`` gelten
    dabei. ``None`` heißt: Was es ist, rechnet LinuxCNC erst aus."""

    line: int
    code: int | None
    rpm: float | None
    switches: int
    is_judged: bool = False
    """Was dabei falsch war, ist schon gemeldet."""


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

    SAFETY: A speed is meant for a tool only if the program names it while this tool is in the
    spindle, or in the line that changes it. One from before that line counts as long as the tool
    has none of its own, and only if nothing has turned with it yet. What the tool once had does not
    count, and neither does the word M73, which brings an old speed back in silence. Whoever tried
    to find out more precisely what a program means let a cutter run as fast as another one (B-242,
    B-247, B-260). The same goes for M3 and M4: M72 let a cutter turn backwards (B-269).
    """

    def __init__(self, *, brings_speeds_back: bool = False) -> None:
        """``brings_speeds_back`` heißt, dass das Programm ``M72`` oder ``M73`` benutzt."""
        self.off_from_start_line: int | None = None
        """Hier schneidet es vielleicht, bevor es die Spindel zum ersten Mal selbst schaltet."""
        self.off_lines: list[int] = []
        """Hier schneidet es vielleicht, und ausgeschaltet hat es sie selbst. Je Mal eine Zeile."""
        self.off_since: int | None = None
        """Dort hat es sie vor der ersten davon ausgeschaltet, ``None``, wenn das ``M73`` war."""
        self.standing_from_start_line: int | None = None
        """Hier fährt es im Vorschub mit ``S0``, bevor es die Spindel selbst schaltet."""
        self.standing_line: int | None = None
        """Hier fährt es im Vorschub mit ``S0``."""
        self.unnamed_speed_line: int | None = None
        """Hier schaltet es sie ein, und sie dreht mit einer Drehzahl, die es nicht genannt hat."""
        self.unnamed_feed_line: int | None = None
        """Ebenso, und ein Vorschub wartet auf sie."""
        self.carried_speeds: list[SpindleSpeed] = []
        """Hier dreht sie so schnell wie mit dem Werkzeug davor, und für dieses hat das Programm die
        Drehzahl nicht genannt. Je Wechsel eine Zeile."""
        self.carried_from_start: SpindleSpeed | None = None
        """Ebenso, aber nur, wenn jemand die Spindel schon vor dem Start eingeschaltet hat."""
        self.carried_directions: list[int] = []
        """Hier dreht sie links oder rechts herum wie mit dem Werkzeug davor, und für dieses hat das
        Programm die Richtung nicht genannt. Je Wechsel eine Zeile."""
        self.slowest: SpindleSpeed | None = None
        """Die kleinste Drehzahl, die das Programm nennt, auch wenn sich nichts damit dreht."""
        self.fastest: SpindleSpeed | None = None
        self.lost_speed_line: int | None = None
        """Hier vergeht Zeit mit einer berechneten Drehzahl, und welche es war, erfährt niemand."""

        self.brings_speeds_back = brings_speeds_back
        self._named: set[float] = set()
        """Jede Drehzahl, die das Programm schon genannt hat,"""
        self._meant: set[float] = set()
        """und davon die für das Werkzeug in der Spindel."""
        self._latest: float | None = None
        self._is_unused = False
        """Mit der zuletzt genannten hat sich noch nichts gedreht."""
        self._is_unused_at_start = False
        """Auch dann nicht, wenn die Spindel beim Start schon lief."""
        self._from_before: float | None = None
        """Vor dem Wechsel genannt. Es gilt, bis das Programm eine für das neue Werkzeug nennt."""
        self._is_doubtful = False
        self._keeps_the_start = False
        """``M70`` oder ``M73`` hat sich eine Drehzahl gemerkt, die nicht vom Programm kommt."""
        self._computed_in: int | None = None
        """Diese Zeile berechnet eine. Welche es ist, zeigt erst der Stand nach ihr. 0 heißt: Gleich
        danach gilt vielleicht schon wieder eine andere."""
        self._computed_while: int | None = None
        """Ebenso, wenn in ihr auch Zeit vergeht."""
        self._directions: set[int] = set()
        """``M3`` und ``M4``, soweit genannt, seit dieses Werkzeug in der Spindel steckt."""
        self._speeds_here: set[float] = set()
        self._directions_here: set[int] = set()
        """Beides so, wie es in der Zeile steht, die LinuxCNC gerade liest."""
        self._pauses: list[_Pause] = []
        """Ein Satz kann mit ``M66`` warten und danach noch mit ``M0``."""
        self._switches = self._changes = 0
        self._was_turning = False
        self._may_stop_line = 0
        """Die zuletzt gelesene Zeile, wenn in ihr etwas steht, das die Spindel anhält."""
        self._on_line = self._off_line = self._speed_line = 0
        self._feeds = self._may_cut = False
        self._stood: set[int] = set()
        """So oft war sie schon geschaltet, als sie bei einem Schnitt stand."""
        self._carried: set[tuple[int, float]] = set()
        """Nach so vielen Wechseln lief sie mit einer alten Drehzahl, und mit welcher."""
        self._turned: set[int] = set()
        """Nach so vielen Wechseln lief sie in einer alten Richtung."""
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
        held = self._held(code, rpm, line)
        if self._has_released and not self._feeds:
            self.catch_up()
        if self._reading is not None:
            self._read_ahead.setdefault(self._reading, set()).add(held)
        self._reading = line if is_ahead else None
        self._keeps_the_start |= block.has("m", 70.0, 73.0) and not held.is_named
        self._speeds_here = set()
        if block.has("s"):
            self._speed_line = line
            speed = block.number("s")
            if speed is None:
                self._computed_in = 0 if block.has("m", 72.0, 98.0, 99.0) else line
                self._computed_while = line if _takes_time(block) else None
            else:
                self._speeds_here = {abs(speed)}
                self._name(abs(speed))
        self._directions_here = {code for code in _TURNING if block.has("m", float(code))}
        self._directions |= self._directions_here
        if self._directions_here:
            self._on_line = self._speed_line = line
        if block.has("m", 66.0):  # Noch bevor dieser Satz die Spindel schaltet.
            self._wait_for_an_input(line, block, code, rpm)
        stops = block.has("m", 5.0, 6.0)
        # Nach „T5 M6 M3“ dreht sie wieder.
        may_stop = (stops and not self._directions_here) or block.has("m", 72.0)
        self._may_stop_line = line if may_stop else 0
        if stops and self._switches == 0:
            self._off_line = line  # Vielleicht lief sie schon von Hand.
        self._switches += stops or bool(self._directions_here)
        if block.has("m", 0.0, 1.0, 60.0):
            self._pauses.append(_Pause(line, *_during(block, code, rpm), self._switches))

    def _wait_for_an_input(self, line: int, block: Block, code: int, rpm: float) -> None:
        """Beurteile das Warten mit ``M66``.

        SAFETY: LinuxCNC waits before it carries out M3, M5 or M6 of the same line, only the S comes
        first. In „M66 M5“ the old cutter turned for three seconds, and its speed passed for one
        that nothing had turned with (B-271).
        """
        speed = block.number("s") if block.has("s") else rpm
        if speed is None:
            # Welche es ist, steht erst danach fest, und dann steckt vielleicht schon das nächste
            # Werkzeug. Für dieses hier ist sie gemeint, nur die Richtung vielleicht nicht.
            self._judge_turning(line, self._with(code, 0.0)._replace(is_known=False))
            self._pauses.append(_Pause(line, code, None, self._switches, is_judged=True))
            return
        during = self._with(code, abs(speed))
        self._note_time(during)
        self._judge_turning(line, during)

    def change_tool(self, *, is_another: bool) -> None:
        """LinuxCNC schaltet die Spindel aus und verlangt ein Werkzeug, vielleicht dasselbe."""
        self._on_line = 0
        if not is_another:
            return
        self._changes += 1
        # Was in seiner Zeile steht, gilt dem neuen, auch ein S, das erst danach feststeht.
        self._meant, self._directions = {*self._speeds_here}, {*self._directions_here}
        # So schreiben es viele: zuerst das S für das nächste Werkzeug, dann der Wechsel.
        self._from_before = self._latest if self._is_unused else None
        self._is_doubtful = not self._is_unused_at_start

    def catch_up(self) -> None:
        """LinuxCNC hält keine Fahrt mehr zurück."""
        self._read_ahead.clear()
        self._has_released = False

    def feed(self, *, may_cut: bool) -> None:
        """Die laufende Zeile fährt im Vorschub. Geradewegs nach oben schneidet sie dabei nichts."""
        self._feeds = True
        self._may_cut = self._may_cut or may_cut

    def end_line(self, line: int, code: int, rpm: float, *, following: int = 0) -> None:
        """Beurteile eine Zeile, in der Zeit vergeht. ``following`` beginnt gerade.

        ``code`` und ``rpm`` gelten nach dem Satz, den LinuxCNC gerade gelesen hat. Es schaltet die
        Spindel vor der Fahrt, auch wenn beides im selben Satz steht.
        """
        if self._is_amid(line, following):
            now = self._with(code, rpm)
        else:
            now = self._held(code, rpm, following)
        if not self._read_ahead:
            self._judge(line, now)
        else:
            for held in sorted(self._held_in(line, now), key=lambda each: each.speed_line):
                self._judge(line, held)
            self._has_released = self._has_released or line != self._reading
        self._feeds = self._may_cut = False

    def _is_amid(self, line: int, following: int) -> bool:
        """Melde, ob LinuxCNC vielleicht noch in dem Satz steckt, der eine Drehzahl berechnet.

        SAFETY: Before a pause it lets the moves go that it has held back, and tells the state of
        before this block with them. The old speed passed for the calculated one, and the next tool
        turned with one that nobody knew (B-288). The next block tells it for sure.
        """
        computed = self._computed_in
        return bool(self._read_ahead and computed and line != computed and following <= computed)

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

    def _held(self, code: int, rpm: float, beginning: int) -> _Held:
        """``beginning`` ist die Zeile, vor der es gilt."""
        rpm = abs(rpm)
        self._notice_stop(code)
        is_known = True
        if self._computed_in is not None:
            # SAFETY: Later on M73 may already have brought the old one back, and it would pass for
            # the one that was calculated for the new tool.
            is_right_after = beginning == self._computed_in + 1
            is_new = rpm not in self._named and not (rpm == 0.0 and self._keeps_the_start)
            self._from_before = self._computed_in = None
            if is_right_after or not self.brings_speeds_back or is_new:
                self._name(rpm)
            else:
                # Welche es war, weiß niemand. Die jetzige steht vielleicht gar nicht dort.
                self._latest, is_known = None, False
                # SAFETY: It turned that fast, and maybe the spindle cannot (B-290).
                self.lost_speed_line = self.lost_speed_line or self._computed_while
        # SAFETY: Behind the pause a subprogram may end, and M73 brings an old state back. The
        # question would name the pause and not the cut (B-269). And with one place for two pauses
        # nobody noticed what had turned during the first (B-284).
        pauses, self._pauses = self._pauses, []
        for pause in pauses:
            during = self._with(
                code if pause.code is None else pause.code, rpm if pause.rpm is None else pause.rpm
            )._replace(switches=pause.switches)
            if pause.code is not None and pause.rpm is None:
                during = during._replace(is_known=is_known)
            self._note_time(during)
            if not pause.is_judged:
                self._judge_turning(pause.line, during)
        return self._with(code, rpm)

    def _with(self, code: int, rpm: float) -> _Held:
        """Nenne zu diesem Stand, was das Programm davon für das jetzige Werkzeug verlangt hat."""
        is_from_before = rpm == self._from_before and rpm not in self._meant
        return _Held(
            code=code,
            rpm=rpm,
            is_named=rpm in self._named,
            is_meant=rpm in self._meant or is_from_before,
            is_doubtful=is_from_before and self._is_doubtful,
            is_latest=rpm == self._latest,
            is_direction_meant=code in self._directions,
            speed_line=self._speed_line,
            on_line=self._on_line,
            off_line=self._off_line,
            switches=self._switches,
        )

    def _notice_stop(self, code: int) -> None:
        """Bemerke, dass sie steht. ``code`` gilt jetzt.

        SAFETY: M72 and the end of a subprogram with M73 switch it off as well, and no word tells.
        So nobody heard of the cut after it, only of an earlier one through the air (B-269).
        """
        is_turning = code in _TURNING
        if self._was_turning and not is_turning:
            self._switches += 1
            self._off_line = self._may_stop_line
        self._was_turning = is_turning

    def _name(self, rpm: float) -> None:
        self._named.add(rpm)
        self._meant.add(rpm)
        self._latest, self._from_before = rpm, None
        self._is_unused = self._is_unused_at_start = True
        if rpm == 0.0:
            return
        # SAFETY: Whether anything turns with it does not matter. With a spindle that somebody had
        # switched on by hand, or only in a pause, nobody asked about a speed it does not have
        # (B-287).
        speed = SpindleSpeed(rpm, self._speed_line)
        if self.slowest is None or rpm < self.slowest.rpm:
            self.slowest = speed
        if self.fastest is None or rpm > self.fastest.rpm:
            self.fastest = speed

    def _note_time(self, held: _Held) -> None:
        """Es vergeht Zeit. Was sich dabei schon dreht, war nicht für das nächste Werkzeug."""
        is_turning = held.code in _TURNING
        if held.rpm == self._latest:
            self._is_unused = self._is_unused and not is_turning
            # Bis das Programm sie selbst schaltet, läuft sie vielleicht schon von Hand.
            if is_turning or held.switches == 0:
                self._is_unused_at_start = False
        if is_turning and held.rpm == self._from_before:
            self._meant.add(held.rpm)

    def _judge(self, line: int, held: _Held) -> None:
        self._note_time(held)
        if held.code not in _TURNING:
            if self._may_cut and held.switches == 0:
                self.off_from_start_line = self.off_from_start_line or line
            elif self._may_cut and held.switches not in self._stood:
                self._stood.add(held.switches)
                if not self.off_lines:
                    self.off_since = held.off_line or None
                if len(self.off_lines) < MOST_PLACES and line not in self.off_lines:
                    self.off_lines.append(line)
            if self._feeds and held.switches == 0 and held.rpm == 0 and held.is_named:
                self.standing_from_start_line = self.standing_from_start_line or line
            return
        self._judge_turning(line, held)
        if not held.is_named:
            if self._feeds:
                self.unnamed_feed_line = self.unnamed_feed_line or held.on_line or line
        elif held.rpm == 0.0 and self._feeds:
            # Bei jedem Vorschub wartet LinuxCNC auf sie, auch nach oben.
            self.standing_line = self.standing_line or line

    def _judge_turning(self, line: int, held: _Held) -> None:
        """Merke dir, wenn sie sich dreht, wie es nur für ein anderes Werkzeug gemeint war, oder so
        schnell, wie es das Programm gar nicht gesagt hat."""
        # SAFETY: In the preview no speed is in force at the start, on the machine the last one from
        # MDI. Once M72 or M73 has brought that back, it looks like an S0 of the program (B-287).
        stands = held.is_known and held.is_named and held.rpm == 0.0
        if held.code not in _TURNING or (stands and not self._keeps_the_start):
            return
        if not held.is_direction_meant and self._changes not in self._turned:
            self._turned.add(self._changes)
            if len(self.carried_directions) < MOST_PLACES and line not in self.carried_directions:
                self.carried_directions.append(line)
        if not held.is_known:
            return
        if not held.is_named or stands:
            # SAFETY: In a pause as well. „M3“, then „M0“ and only then the S: A big cutter turned
            # as fast as the last one in MDI, and somebody may have stood beside it (B-284).
            self.unnamed_speed_line = self.unnamed_speed_line or held.on_line or line
            return
        speed = SpindleSpeed(held.rpm, (held.on_line if held.is_latest else 0) or line)
        if not held.is_meant:
            self._note_carried(speed)
        elif held.is_doubtful:
            self.carried_from_start = self.carried_from_start or speed

    def _note_carried(self, speed: SpindleSpeed) -> None:
        if (self._changes, speed.rpm) in self._carried:
            return
        self._carried.add((self._changes, speed.rpm))
        known = {each.line for each in self.carried_speeds}
        if len(known) < MOST_PLACES and speed.line not in known:
            self.carried_speeds.append(speed)


def _takes_time(block: Block) -> bool:
    """Melde, ob ein Satz auch fährt oder wartet."""
    return block.has("xyzijk") or block.has("g", 4.0) or block.has("m", 0.0, 1.0, 60.0, 66.0)


def _during(block: Block, code: int, rpm: float) -> tuple[int | None, float | None]:
    """Nenne, was gilt, während dieser Satz wartet. ``code`` und ``rpm`` gelten vor ihm."""
    if block.has("m", 72.0):
        return None, None
    named = [word for word in (3, 4, 5) if block.has("m", float(word))]
    if named or block.has("m", 6.0):
        code = named[0] if named else 5
    if not block.has("s"):
        return code, abs(rpm)
    speed = block.number("s")
    return code, None if speed is None else abs(speed)
