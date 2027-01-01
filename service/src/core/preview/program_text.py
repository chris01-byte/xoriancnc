"""Was der Interpreter einer Vorschau nicht meldet, steht im Text des Programms.

LinuxCNC meldet ihr Bewegungen, aber kein ``T``, kein ``M66`` und keinen Wechsel der Einheit. Der
Interpreter liest deshalb eine Abschrift: Sätze, auf die es ankommt, enden dort mit einer Marke, und
die meldet er, bevor er den Satz ausführt.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise
from typing import Final, Literal

from core.preview.job import ParameterUse, PreviewError, Unsupported, UsedTool
from core.run_copy import for_linuxcnc
from core.state_machine import COORDINATE_SYSTEMS

HeightSource = Literal["work", "machine"]
"""Eine Höhe über dem Nullpunkt des Werkstücks oder eine feste Stelle der Maschine."""

MARK: Final = "\x02"
"""Dieses Zeichen steht in keinem Programm. Folgt eine Zahl, kommt als Nächstes diese Zeile."""
SYSTEM_CODES: Final = tuple(float(wcs.removeprefix("g")) for wcs in COORDINATE_SYSTEMS)
"""Mit diesen G-Codes wählt ein Satz sein Nullpunktsystem, zuerst G54."""
# Gewöhnliche Kommentare meldet LinuxCNC bei Fräserradiuskorrektur erst einige Sätze später.
_MARK_COMMENT: Final = f"(msg,{MARK})".encode("ascii")

# LinuxCNC liest Zeilen bis 252 Byte, dazu den Zeilenumbruch.
_LONGEST_LINE: Final = 252
_NO_CODE: Final = re.compile(rb"\([^)]*\)|;.*|\s")
_BEFORE_SEMICOLON: Final = re.compile(rb"((?:[^(;]|\([^)]*\))*);")
_NAMES: Final = re.compile(rb"(?<=<)[^>]*")
_PLUS: Final = re.compile(rb"([a-z])\++(?=[\d.])")
_FUNCTION: Final = rb"(?:abs|acos|asin|atan|cos|exists|exp|fix|fup|ln|round|sin|sqrt|tan)"
# So beginnt ein Wert, den LinuxCNC erst ausrechnet, etwa in „Z[…]“, „Z#1“ oder „Z-ABS[…]“.
_COMPUTED: Final = rb"[-+]*(?:[\[#]|" + _FUNCTION + rb"\[)"

# Jeder Satz mit T und mit jedem G oder M, das nicht als harmlos bekannt ist. Eine harmlose Zeile
# darf auffallen. Fielen alle auf, brauchte ein großes Programm die doppelte Zeit. Nicht harmlos ist
# auch, was die Lage der Spitze ohne eine Bewegung ändert, etwa G52 oder M2: Vorher wird noch
# verglichen. G28 und G30 fahren an eine Stelle, die ein anderes Programm verstellt haben kann, und
# M3 nimmt ohne ein S dessen Drehzahl. Nach M5 steht die Spindel, bei M0 läuft sie vielleicht warm,
# und bei G95 bestimmt sie den Vorschub.
_WATCHED: Final = re.compile(
    rb"t"
    rb"|(?<![a-z])s(?:[.\d]|" + _COMPUTED + rb"|[-+])"
    rb"|g(?!0*(?:[0-4]|1[7-9]|53|8[0-3569]|9[01346-9])(?!\d))"
    rb"|m(?!0*(?:[7-9]|48|49|5[0-2]|6[2-578])(?![\d.]))"
)
# Zerlegte Sätze bleiben im Speicher, bis es so viele sind.
_REMEMBERED_BLOCKS: Final = 10_000
_CALL: Final = re.compile(rb"^/?(?:n[\d.]*)?o.*call|m0*98(?!\d)")
_O_WORD: Final = re.compile(rb"/?(?:n[\d.]*)?o")
# Dahinter darf keine Marke stehen.
_CONTROL_OR_FRAME: Final = re.compile(rb"%|/?(?:n[\d.]*)?o")
_CONTROL: Final = re.compile(rb"/?(?:n[\d.]*)?(?:o|m9[89])")
_JUMP: Final = re.compile(rb"^/?(?:n[\d.]*)?o|m0*9[89](?!\d)")
_BRACKETS: Final = re.compile(rb"\[[^\[\]]*\]")
_PARAMETERS: Final = re.compile(rb"#+(?:<[^>]*>|\d+|@)")
_FUNCTIONS: Final = re.compile(_FUNCTION + rb"@(?:/@)?")
_WORD: Final = re.compile(rb"([a-z])([-+]?(?:\d+\.?\d*|\.\d+))?")

_READ: Final = re.compile(rb"#(\d+)(?!\d|=)")
_READ_BY_NUMBER: Final = re.compile(rb"#[\[#]")
# Das misst erst die Maschine: G38 und M66.
_MEASURED: Final = re.compile(rb"#0*(506[1-9]|5070|5399)(?!\d|=)")
_MEASURES: Final = re.compile(rb"g0*38\.|m0*66(?!\d)")
# Eine berechnete Nummer kann jede sein.
_COMPENSATION: Final = re.compile(rb"g(?:0*4[12](?!\d)|\D)")
_INCHES: Final = re.compile(rb"g(?:0*20(?!\d)|\D)")
_SETS_SYSTEM: Final = re.compile(rb"g(?:0*10(?!\d)|\D)")
_SETS_ZERO: Final = re.compile(rb"g(?:0*(?:10|92)(?!\d)|\D)")
# Für ein Programm ohne Vorschau. Auch ein Kommentar darf auffallen.
_MAY_SHIFT: Final = re.compile(
    rb"g[ \t+]*(?:0*(?:52|92)(?!\d|\.0*[1-9])|" + _COMPUTED + rb")|m[ \t+]*0*98(?!\d)"
    rb"|^[ \t]*o.*call",
    re.IGNORECASE | re.MULTILINE,
)


def _lines_that_may_name(word: bytes) -> re.Pattern[bytes]:
    """Finde Zeilen mit diesem Wort. Ob es wirklich dasteht, sagt erst der zerlegte Satz.

    Leerzeichen und Kommentare dürfen darin überall stehen, vor der Nummer auch Nullen und
    Vorzeichen.
    """
    gap = rb"(?:[ \t]|\([^)\n]*\))*"
    code = re.sub(rb"(?<=\d)(?=\d)", lambda _: gap, word).replace(
        b"~", rb"(?:[ \t0+-]|\([^)\n]*\))*"
    )
    return re.compile(rb"^.*%b.*$" % code, re.IGNORECASE | re.MULTILINE)


_MAY_NEED_THE_SPINDLE: Final = _lines_that_may_name(rb"[mg]~(?:4|19|33|74|76|84|95|96)(?!\d)")
# LinuxCNC rechnet die Nummer auch aus, sogar mit einer Funktion.
_MAY_RELEASE_THE_BRAKE: Final = _lines_that_may_name(rb"m~(?:53|[\[#a-z])")
_MAY_CHANGE_TOOLS: Final = _lines_that_may_name(rb"m~(?:61?(?!\d)|[\[#a-z])")
_MAY_PROBE: Final = _lines_that_may_name(rb"g~(?:38(?!\d)|[\[#a-z])")
_MAY_NAME_A_SPEED: Final = _lines_that_may_name(rb"s~[\d.\[#a-z]")
# Auch Winkel und Radius. Das X in FIX und XOR ist keines.
_SIDEWAYS: Final = re.compile(rb"(?<![a-z])[xy@^](?!or)")
_HEIGHT: Final = re.compile(rb"(?<![a-z])z")
_ANY_AXIS: Final = re.compile(rb"(?<![a-z])[xyz]")
_AXES: Final = tuple(re.compile(rb"(?<![a-z])%c(?!or)" % axis) for axis in b"xyz")
_COMPUTED_AXES: Final = tuple(re.compile(rb"(?<![a-z])%c" % axis + _COMPUTED) for axis in b"xyz")
_COMPUTED_HEIGHT: Final = _COMPUTED_AXES[2]
_COMPUTED_SPEED: Final = re.compile(rb"(?<![a-z])s" + _COMPUTED)
_POLAR: Final = re.compile(rb"[@^]")
# Wer davon etwas nennt, fährt. Steht kein G dabei, gilt das letzte.
_ANY_PLACE: Final = re.compile(rb"(?<![a-z])[xyzijk](?!or)|[@^]")
# Hier sind es nur Zahlen, und nichts bewegt sich. Bei G92.1 fährt LinuxCNC dorthin.
_SETS_NUMBERS: Final = re.compile(rb"g0*(?:10|52|92)(?![\d.])")
# Hier liest LinuxCNC vor, wo die Achsen gerade stehen.
_READS_POSITION: Final = re.compile(rb"#(?:0*(?:542[0-8]|502[1-9])(?!\d)|<_(?:abs_)?[xyzabcuvw]>)")
_MACHINE_COORDINATES: Final = re.compile(rb"g0*53(?![\d.])")
_FIXED_PLACE: Final = re.compile(rb"g0*(?:28|30)(?![\d.])")
_GOES_BY_MACHINE: Final = re.compile(rb"g0*(?:28|30|53)(?![\d.])")
_DISTANCE_MODE: Final = re.compile(rb"g0*9([01])(?![\d.])")
# Damit sagt ein Satz selbst, wie er fährt. Alles Berechnete kann es auch.
_MOTION: Final = re.compile(
    rb"g(?:0*(?:[0-3]|5(?:\.\d)?|28|30|33(?:\.1)?|38\.\d|7[3-6]|8\d)(?!\d)|\D)"
)
_RESTORES_MODES: Final = re.compile(rb"m0*7[023](?!\d)")
# Jeder Bogen mit Mittelpunkt hat einen dieser Buchstaben. Ein Kreis mit R kann nicht voll sein.
_ARC: Final = re.compile(rb"[ijk]")
_NAMED: Final = re.compile(rb"(exists\[)?#<([^>\[]+)>")
# Diese Werte gibt LinuxCNC vor, aber wie es sie beim Start vorfindet, weiß die Vorschau nicht.
_AS_FOUND: Final = frozenset(
    b"_spindle_on _spindle_cw _mist _flood _speed_override _feed_override _adaptive_feed "
    b"_feed_hold _rpm _selected_tool _selected_pocket _current_pocket _value_returned".split()
)


@dataclass(frozen=True, slots=True)
class Block:
    """Die Wörter eines Satzes. ``None`` heißt: Der Wert ist berechnet, hier kennt ihn niemand."""

    words: tuple[tuple[str, float | None], ...]

    def has(self, letters: str, *numbers: float | None) -> bool:
        """Melde, ob eines dieser Wörter vorkommt, ohne ``numbers`` mit beliebigem Wert."""
        return any(
            letter in letters and (not numbers or number in numbers)
            for letter, number in self.words
        )

    def number(self, letter: str) -> float | None:
        """Nenne den Wert des ersten Wortes mit diesem Buchstaben."""
        return next((number for name, number in self.words if name == letter), None)

    @property
    def units(self) -> Literal[20, 21] | None:
        """Nenne die Einheit, auf die dieser Satz umschaltet: 20 für Zoll, 21 für Millimeter."""
        if self.has("g", 20.0):
            return 20
        return 21 if self.has("g", 21.0) else None

    @property
    def straightens_below(self) -> float:
        """Nenne die Abweichung, bis zu der ``G64`` Bögen durch Geraden ersetzt.

        Sie zählt in der Einheit des Programms. Steht dort etwas Berechnetes, ist sie unendlich.
        """
        for letter in "qp":
            if self.has("g", 64.0) and self.has(letter):
                value = self.number(letter)
                return math.inf if value is None else value
        return 0.0


def may_shift(program: bytes) -> bool:
    """Melde, ob ein Programm vielleicht selbst nullt oder verschiebt (G52, G92). Steht es in einem
    Unterprogramm oder ist es berechnet, sieht man es ihm nicht an."""
    return _MAY_SHIFT.search(program) is not None


def line_that_releases_the_brake(program: bytes) -> int | None:
    """Nenne die erste Zeile mit ``M53 P0``.

    SAFETY: It switches off ``motion.feed-hold``. After an M49 nothing would brake the axes any more
    before the release chain takes their release (B-198).
    """
    text = for_linuxcnc(program)
    for match in _MAY_RELEASE_THE_BRAKE.finditer(text):
        block = ProgramText(match.group()).block(1)
        # Ohne P schaltet M53 ihn ein. Rechnet LinuxCNC etwas davon erst aus, ist es None.
        if block is not None and block.has("m", 53.0, None) and block.has("p", 0.0, None):
            return text.count(b"\n", 0, match.start()) + 1
    return None


def line_that_probes(program: bytes) -> int | None:
    """Nenne die erste Zeile, in der ein Programm vielleicht antastet (``G38.2`` bis ``G38.5``)."""
    text = for_linuxcnc(program)
    for match in _MAY_PROBE.finditer(text):
        block = ProgramText(match.group()).block(1)
        if block is not None and block.has("g", 38.2, 38.3, 38.4, 38.5, None):
            return text.count(b"\n", 0, match.start()) + 1
    return None


def changes_tools(program: bytes) -> bool:
    """Melde, ob irgendwo in einem Programm vielleicht ein ``M6`` oder ``M61`` steht."""
    found = _MAY_CHANGE_TOOLS.finditer(for_linuxcnc(program))
    blocks = (ProgramText(line.group()).block(1) for line in found)
    # Rechnet LinuxCNC die Nummer erst aus, ist sie None.
    return any(block is not None and block.has("m", 6.0, 61.0, None) for block in blocks)


def speeds_in(program: bytes) -> set[float | None]:
    """Nenne jede Drehzahl (``S``), die in einem Programm steht. ``None`` heißt: Eine rechnet
    LinuxCNC erst aus."""
    found = _MAY_NAME_A_SPEED.finditer(for_linuxcnc(program))
    blocks = (ProgramText(line.group()).block(1) for line in found)
    return {
        number
        for block in blocks
        if block is not None
        for letter, number in block.words
        if letter == "s"
    }


@dataclass(frozen=True)
class SpindleUse:
    """Was ein Programm von der Spindel verlangt, je die erste Zeile."""

    reverse_line: int | None = None
    """``M4``"""
    tapping_cycle_line: int | None = None
    """``G74`` und ``G84`` kehren sie am Ende des Gewindes um."""
    synchronized_line: int | None = None
    """Eine Achse folgt ihrer Drehung: ``G33``, ``G33.1``, ``G76``, ``G95``."""
    surface_speed_line: int | None = None
    """``G96``: Ihre Drehzahl folgt dem Abstand zu X0."""
    orient_line: int | None = None
    """``M19``: Sie soll an einer festen Stelle stehen bleiben."""


def spindle_use(program: bytes) -> SpindleUse:
    """Lies aus dem Text, was ein Programm von der Spindel verlangt.

    Für ein Programm ohne Vorschau: Ob eine Zeile je an die Reihe kommt, weiß dann niemand.
    """
    text, found = for_linuxcnc(program), dict[str, int]()
    number, counted_until = 1, 0
    for match in _MAY_NEED_THE_SPINDLE.finditer(text):
        number += text.count(b"\n", counted_until, match.start())
        counted_until = match.start()
        block = ProgramText(match.group()).block(1)
        if block is None:
            continue
        if block.has("m", 4.0):
            found.setdefault("reverse_line", number)
        if block.has("g", 74.0, 84.0):
            found.setdefault("tapping_cycle_line", number)
        if block.has("g", 33.0, 33.1, 76.0, 95.0):
            found.setdefault("synchronized_line", number)
        if block.has("g", 96.0):
            found.setdefault("surface_speed_line", number)
        if block.has("m", 19.0):
            found.setdefault("orient_line", number)
    return SpindleUse(**found)


class ProgramText:
    """Ein Programm, Zeile für Zeile so gezählt wie von LinuxCNC."""

    def __init__(self, program: bytes) -> None:
        self._original = for_linuxcnc(program).split(b"\n")
        self._lines = [_NO_CODE.sub(b"", line).lower() for line in self._original]
        """Ohne Kommentare, Leerzeichen und Großbuchstaben."""
        self._codes = [_without_names_and_plus(line) for line in self._lines]
        """In ``#<t1>`` steht kein Werkzeug, und ``M+53`` ist ``M53``."""
        self._watched = bytearray(
            _WATCHED.search(line) is not None and _O_WORD.match(line) is None
            for line in self._codes
        )
        self._goes_by_machine = bytearray(
            _GOES_BY_MACHINE.search(code) is not None for code in self._codes
        )
        self._blocks: dict[int, Block] = {}
        self._reads_position = any(_READS_POSITION.search(line) for line in self._lines)
        self.reads_places = self._reads_position or any(_MEASURED.search(c) for c in self._codes)
        """Es liest, wo das Werkzeug steht oder etwas angetastet hat, und kann damit rechnen."""
        self.compensates = any(_COMPENSATION.search(line) for line in self._codes)
        """Es benutzt die Fräserradiuskorrektur."""
        self.may_mislead = self.compensates or any(_SETS_SYSTEM.search(c) for c in self._codes)
        """LinuxCNC kann die Maschine danach woanders vermuten, als sie steht."""
        zeroes = [
            number
            for number, code in enumerate(self._codes, start=1)
            if self._watched[number - 1] and _SETS_ZERO.search(code) is not None
        ]
        repeats = bool(zeroes) and any(_CONTROL.match(code) for code in self._codes)
        self.zeroes_until = len(self._codes) if repeats else max(zeroes, default=0)
        """Danach setzt kein Satz mehr einen Nullpunkt dorthin, wo die Achsen gerade stehen."""
        self.brings_modes_back = any(_RESTORES_MODES.search(line) for line in self._codes)
        """Es benutzt ``M72`` oder ``M73``. Danach gelten auch Spindel und Drehzahl von vorher."""
        if self.brings_modes_back:
            self._watch_computed_speeds()
        if self.compensates:
            self._watch_what_waits()

    def line_that_prevents_opening(self) -> int | None:
        """Nenne eine überlange Zeile am Anfang.

        Beim Öffnen liest LinuxCNC bis zur ersten Zeile, in der etwas steht. Ist sie zu lang, lädt
        es das Programm nicht. Spätere bemerkt der Interpreter selbst.
        """
        for number, line in enumerate(self._original, start=1):
            if len(line) > _LONGEST_LINE:
                return number
            if line.strip():
                return None
        return None

    def with_marks(self) -> bytes:
        """Liefere die Abschrift für den Interpreter, mit denselben Zeilennummern."""
        return b"\n".join(
            self._marked(number) if watched else line
            for number, (line, watched) in enumerate(
                zip(self._original, self._watched, strict=True), start=1
            )
        )

    def _watch_computed_speeds(self) -> None:
        """Markiere auch die Zeile nach jeder berechneten Drehzahl, selbst eine leere.

        Welche es ist, zeigt erst der Stand danach, und später gilt vielleicht schon wieder die von
        vorher.
        """
        for index, (before, line) in enumerate(pairwise(self._codes), start=1):
            if _COMPUTED_SPEED.search(before) is not None and _CONTROL_OR_FRAME.match(line) is None:
                self._watched[index] = 1

    def _watch_what_waits(self) -> None:
        """Markiere mehr Sätze: Mit Fräserradiuskorrektur kommt eine Fahrt erst, wenn LinuxCNC die
        nächsten gelesen hat.

        Das sind jeder Bogen und der Satz nach ihm, und jeder Satz eines Programms, das springt. Nur
        so steht dort fest, in welcher Reihenfolge es sie liest. Bei allen anderen steigen die
        Nummern, und jede Marke kostet Zeit.
        """
        jumps = any(_JUMP.search(line) for line in self._codes)
        after_arc = False
        for index, line in enumerate(self._codes):
            is_arc = _ARC.search(line) is not None
            matters = jumps or is_arc or after_arc
            if matters and line and _CONTROL_OR_FRAME.match(line) is None:
                self._watched[index] = 1
            after_arc = is_arc

    @property
    def coarsest_restored_mm(self) -> float:
        """Nenne die gröbste Bahntoleranz, die ``M72`` oder das Ende einer ``M73`` zurückholen kann.

        Das Vorschaumodul meldet davon nichts.
        """
        if not self.brings_modes_back:
            return 0.0
        found = [self.block(n) for n, line in enumerate(self._codes, start=1) if b"64" in line]
        coarsest = max((block.straightens_below for block in found if block is not None), default=0)
        in_inches = any(_INCHES.search(line) for line in self._codes)
        return coarsest * (25.4 if in_inches else 1.0)

    def _marked(self, number: int) -> bytes:
        line = self._original[number - 1]
        if len(line) > _LONGEST_LINE:
            return line  # Die lehnt LinuxCNC ab, und das soll auch die Vorschau.
        code = _BEFORE_SEMICOLON.match(line)
        marked = (line if code is None else code[1]) + _MARK_COMMENT
        if len(marked) > _LONGEST_LINE:
            marked = self._lines[number - 1] + _MARK_COMMENT
        if len(marked) > _LONGEST_LINE:
            raise PreviewError("Diese Zeile ist zu lang für die Vorschau.", line=number)
        return marked

    def block(self, number: int) -> Block | None:
        """Nenne die Wörter eines Satzes mit Marke, ``None`` für jeden anderen."""
        if not 0 < number <= len(self._watched) or not self._watched[number - 1]:
            return None
        block = self._blocks.get(number)
        if block is None:
            if len(self._blocks) >= _REMEMBERED_BLOCKS:
                self._blocks.clear()
            block = self._blocks[number] = _parsed(self._codes[number - 1])
        return block

    def names_x_or_y(self, number: int) -> bool:
        """Melde, ob ein Satz sagt, wohin X oder Y fahren soll."""
        return (
            0 < number <= len(self._codes) and _SIDEWAYS.search(self._codes[number - 1]) is not None
        )

    def may_compute_height_from_position(self, number: int) -> bool:
        """Melde, ob ein Satz seine Höhe daraus berechnen kann, wo die Maschine gerade steht."""
        return (
            self._reads_position
            and 0 < number <= len(self._codes)
            and _COMPUTED_HEIGHT.search(self._codes[number - 1]) is not None
        )

    def axes_placed_by(self, number: int, *, in_steps: bool) -> tuple[bool, bool, bool]:
        """Melde je Achse, ob ein Satz sie an eine Stelle fährt, für die der Nullpunkt zählt."""
        if not 0 < number <= len(self._codes):
            return False, False, False
        code = self._codes[number - 1]
        mode = _DISTANCE_MODE.search(code)
        counts_steps = in_steps if mode is None else mode[1] == b"1"
        if counts_steps or _MACHINE_COORDINATES.search(code) is not None:
            return False, False, False
        x, y, z = (axis.search(code) is not None for axis in _AXES)
        is_polar = _POLAR.search(code) is not None
        return x or is_polar, y or is_polar, z

    def axes_by_machine(self, number: int) -> tuple[bool, bool, bool]:
        """Melde je Achse, ob ein Satz sie an eine Stelle fährt, für die kein Nullpunkt zählt: mit
        G53 in Maschinenkoordinaten, mit G28 und G30 an eine feste, oder an eine, die er vielleicht
        aus einer gemessenen berechnet."""
        if not 0 < number <= len(self._codes):
            return False, False, False
        code = self._codes[number - 1]
        goes_home = _FIXED_PLACE.search(code) is not None
        if not goes_home and _MACHINE_COORDINATES.search(code) is None:
            if not self.reads_places:
                return False, False, False
            x, y, z = (axis.search(code) is not None for axis in _COMPUTED_AXES)
            return x, y, z
        # Mit G28 und G30 ohne jede Achse fahren alle.
        is_all = goes_home and _ANY_AXIS.search(code) is None
        x, y, z = (is_all or axis.search(code) is not None for axis in _AXES)
        return x, y, z

    def goes_by_machine(self, number: int) -> bool:
        """Melde, ob ein Satz an eine Stelle fährt, für die kein Nullpunkt zählt."""
        return 0 < number <= len(self._codes) and self._goes_by_machine[number - 1] == 1

    def calls_another(self, number: int) -> bool:
        """Melde, ob ein Satz ein Unterprogramm aufruft. Was darin steht, sieht man ihm nicht an."""
        return 0 < number <= len(self._codes) and _CALL.search(self._codes[number - 1]) is not None

    def may_hit_something(self, number: int) -> bool:
        """Melde, ob ein Satz vielleicht eine Achse dorthin bewegt, wo etwas im Weg sein kann.

        Nicht dazu zählt ``G53 G0 Z0``, ganz nach oben, und auch kein Werkzeugwechsel: Dabei fährt Z
        zuerst dorthin.
        """
        if not 0 < number <= len(self._codes):
            return False
        code = self._codes[number - 1]
        if self.calls_another(number) or _FIXED_PLACE.search(code) is not None:
            return True
        if _ANY_PLACE.search(code) is None or _SETS_NUMBERS.search(code) is not None:
            return False
        block = _parsed(code)
        goes_up_only = (
            block.has("g", 53.0)
            and block.number("z") == 0.0
            and all(letter in "fgnz" for letter, _ in block.words)
        )
        return not goes_up_only

    def goes_on_as_before(self, number: int) -> bool:
        """Melde, ob ein Satz Achsen nennt, aber nicht, wie sie fahren. Das steht dann davor."""
        if not 0 < number <= len(self._codes):
            return False
        code = self._codes[number - 1]
        names_axes = _ANY_AXIS.search(code) or _POLAR.search(code)
        return names_axes is not None and _MOTION.search(code) is None

    def height_of(self, number: int, *, in_steps: bool) -> HeightSource | None:
        """Nenne, worauf sich die Höhe bezieht, auf die ein Satz Z fährt.

        ``None`` heißt: Er nennt keine, oder er zählt sie vom jetzigen Ort aus. ``in_steps`` heißt:
        Vor ihm gilt G91.
        """
        if not 0 < number <= len(self._codes):
            return None
        code = self._codes[number - 1]
        goes_home = _FIXED_PLACE.search(code) is not None
        if _HEIGHT.search(code) is None:
            # Mit G28 und G30 ohne jede Achse fahren alle.
            return "machine" if goes_home and _ANY_AXIS.search(code) is None else None
        if _MACHINE_COORDINATES.search(code) is not None:
            return "machine"
        mode = _DISTANCE_MODE.search(code)
        is_absolute = not in_steps if mode is None else mode[1] == b"0"
        if is_absolute:
            return "work"  # Auch G28 fährt dann zuerst dorthin.
        return "machine" if goes_home else None

    def height_after(self, number: int, *, in_steps: bool) -> HeightSource | None:
        """Nenne, worauf sich die Höhe bezieht, auf der Z nach einem Satz steht.

        ``G28 Z5`` fährt zuerst auf Z5 und endet an der festen Stelle.
        """
        source = self.height_of(number, in_steps=in_steps)
        if source == "work" and _FIXED_PLACE.search(self._codes[number - 1]) is not None:
            return "machine"
        return source

    def is_control(self, number: int) -> bool:
        """Melde, ob hier ein Unterprogramm oder eine Schleife beginnt oder endet.

        Solche Zeilen meldet der Interpreter erst, nachdem er dabei alles Mögliche geändert hat.
        """
        return (
            0 < number <= len(self._codes) and _CONTROL.match(self._codes[number - 1]) is not None
        )

    def with_every_line_announced(self) -> bytes:
        """Liefere das Programm mit einer Meldung vor jeder Zeile, die deren Nummer nennt."""
        first = 1 if self.begins_with_percent else 0
        lines = self._original[:first]
        for number, line in enumerate(self._original[first:], start=first + 1):
            lines += (b"(msg,%s%d)" % (MARK.encode("ascii"), number), line)
        return b"\n".join(lines)

    @property
    def has_calls(self) -> bool:
        """Melde, ob es Unterprogramme aufruft."""
        return any(_CALL.search(line) for line in self._codes)

    def counted_call(self) -> Unsupported | None:
        """Finde ein ``M98`` mit ``L``. Aufrufe führt der Interpreter aus, ohne die Marke zu melden.

        SAFETY: LinuxCNC keeps the count of an aborted loop, also for the next program. That one
        lifted Z four times instead of six, and its rapid went 4 mm deeper than checked (B-87).
        """
        for number, line in enumerate(self._codes, start=1):
            if line == b"%" and number > 1 and self.begins_with_percent:
                break  # Weiter liest LinuxCNC nicht.
            if b"98" in line and b"l" in line and not line.startswith(b"/"):
                block = self.block(number)
                if block is not None and block.has("m", 98.0) and block.has("l"):
                    return Unsupported("counted_call", number)
        return None

    def tools(self) -> Iterator[UsedTool]:
        """Nenne jedes T mit seiner Zeile, ausgeführt oder nicht."""
        for number, watched in enumerate(self._watched, start=1):
            block = self.block(number) if watched else None
            for letter, value in block.words if block is not None else ():
                if letter == "t" and value is not None:
                    yield UsedTool(round(value), number)

    @property
    def begins_with_percent(self) -> bool:
        """Melde, ob ``%`` das Programm einrahmt. Ein ``M99`` wiederholt es dann nicht."""
        return self._original[0].strip() == b"%"

    def first_open_value(self) -> ParameterUse | None:
        """Finde einen Wert, der erst im Lauf feststeht und den der Interpreter trotzdem nennt.

        SAFETY: The machine takes the branch that belongs to its own value. „#5399“ after M66 was 0
        in the preview and 1 on the machine (B-83).
        """
        measures = any(_MEASURES.search(line) for line in self._codes)
        for number, line in enumerate(self._lines, start=1):
            if b"#" not in line:
                continue
            measured = _MEASURED.search(line)
            if measured is not None:
                return ParameterUse(f"#{measured[1].decode('ascii')}", number)
            if measures and _READ_BY_NUMBER.search(line) is not None:
                # Welcher Parameter gemeint ist, zeigt erst die Rechnung. Es kann der Messwert sein.
                return ParameterUse(None, number)
            for exists, name in _NAMED.findall(line):
                # Auch Namen behält LinuxCNC über das Programmende hinaus.
                if name in _AS_FOUND or exists:
                    return ParameterUse(f"#<{name.decode('utf-8', errors='replace')}>", number)
        return None

    def only_parameter_in(self, number: int) -> str | None:
        """Nenne den Parameter, den eine Zeile liest, wenn es nur einer sein kann."""
        line = self._lines[number - 1]
        found = {int(parameter) for parameter in _READ.findall(line)}
        if len(found) != 1 or _READ_BY_NUMBER.search(line) is not None:
            return None
        return f"#{found.pop()}"


def _without_names_and_plus(line: bytes) -> bytes:
    if b"<" in line:
        line = _NAMES.sub(b"", line)
    return _PLUS.sub(rb"\1", line) if b"+" in line else line


def _parsed(code: bytes) -> Block:
    """Zerlege einen Satz. Berechnetes wird dabei zu ``@``."""
    while True:
        shorter = _BRACKETS.sub(b"@", code)
        if shorter == code:
            break
        code = shorter
    code = _FUNCTIONS.sub(b"@", _PARAMETERS.sub(b"@", code))
    return Block(
        tuple(
            (letter.decode("ascii"), _value(letter, number) if number else None)
            for letter, number in _WORD.findall(code)
        )
    )


def _value(letter: bytes, number: bytes) -> float:
    # LinuxCNC nimmt auch 61.00001 für M61. Eine Bahntoleranz zählt dagegen genau.
    return round(float(number), 2) if letter in b"gmtl" else float(number)
