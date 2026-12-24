"""Was der Interpreter einer Vorschau nicht meldet, steht im Text des Programms.

LinuxCNC meldet ihr Bewegungen, aber kein ``T``, kein ``M66`` und keinen Wechsel der Einheit. Der
Interpreter liest deshalb eine Abschrift: Sätze, auf die es ankommt, enden dort mit einer Marke, und
die meldet er, bevor er den Satz ausführt.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Final, Literal

from core.preview.job import ParameterUse, PreviewError, UsedTool
from core.run_copy import for_linuxcnc

MARK: Final = "\x02"
"""Dieses Zeichen steht in keinem Programm."""
# Gewöhnliche Kommentare meldet LinuxCNC bei Fräserradiuskorrektur erst einige Sätze später.
_MARK_COMMENT: Final = f"(msg,{MARK})".encode("ascii")

# LinuxCNC liest Zeilen bis 252 Byte, dazu den Zeilenumbruch.
_LONGEST_LINE: Final = 252
_NO_CODE: Final = re.compile(rb"\([^)]*\)|;.*|\s")
_BEFORE_SEMICOLON: Final = re.compile(rb"((?:[^(;]|\([^)]*\))*);")
_NAMES: Final = re.compile(rb"(?<=<)[^>]*")
# Ein P hinter G64 ist die Bahntoleranz. Ohne sie rundet LinuxCNC jede Ecke, so weit es will.
_PATH_TOLERANCE: Final = re.compile(rb"g0*64(?![.\d]).*p")

# Jeder Satz mit M oder T oder mit einem anderen G als 0 bis 3. Eine harmlose Zeile darf auffallen.
_WATCHED: Final = re.compile(rb"[mt]|g(?!0*[0-3](?![\d.]))")
_O_WORD: Final = re.compile(rb"/?(?:n[\d.]*)?o")
_BRACKETS: Final = re.compile(rb"\[[^\[\]]*\]")
_PARAMETERS: Final = re.compile(rb"#+(?:<[^>]*>|\d+|@)")
_FUNCTIONS: Final = re.compile(
    rb"(?:abs|acos|asin|atan|cos|exists|exp|fix|fup|ln|round|sin|sqrt|tan)@(?:/@)?"
)
_WORD: Final = re.compile(rb"([a-z])([-+]?(?:\d+\.?\d*|\.\d+))?")

_READ: Final = re.compile(rb"#(\d+)(?!\d|=)")
_READ_BY_NUMBER: Final = re.compile(rb"#[\[#]")
# Das misst erst die Maschine: G38 und M66.
_MEASURED: Final = re.compile(rb"#(?:506[1-9]|5070|5399)(?!\d|=)")
_NAMED: Final = re.compile(rb"(exists\[)?#<([^>\[]+)>")
# Diese Werte gibt LinuxCNC vor, aber wie es sie beim Start vorfindet, weiß die Vorschau nicht.
_AS_FOUND: Final = frozenset(
    b"_spindle_on _spindle_cw _mist _flood _speed_override _feed_override _adaptive_feed "
    b"_feed_hold _selected_tool _selected_pocket _current_pocket".split()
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


class ProgramText:
    """Ein Programm, Zeile für Zeile so gezählt wie von LinuxCNC."""

    def __init__(self, program: bytes) -> None:
        self._original = for_linuxcnc(program).split(b"\n")
        self._lines = [_NO_CODE.sub(b"", line).lower() for line in self._original]
        """Ohne Kommentare, Leerzeichen und Großbuchstaben."""
        self._codes = [_NAMES.sub(b"", line) if b"<" in line else line for line in self._lines]
        """Auch ohne Namen: In ``#<t1>`` steht kein Werkzeug."""
        self._watched = bytearray(
            _WATCHED.search(line) is not None and _O_WORD.match(line) is None
            for line in self._codes
        )
        self._blocks: dict[int, Block] = {}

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
            block = self._blocks[number] = _parsed(self._codes[number - 1])
        return block

    def tools(self) -> Iterator[UsedTool]:
        """Nenne jedes T mit seiner Zeile, ausgeführt oder nicht."""
        for number, watched in enumerate(self._watched, start=1):
            block = self.block(number) if watched else None
            for letter, value in block.words if block is not None else ():
                if letter == "t" and value is not None:
                    yield UsedTool(round(value), number)

    @property
    def limits_corner_rounding(self) -> bool:
        """Melde, ob es LinuxCNC eine Bahntoleranz vorgibt."""
        return any(_PATH_TOLERANCE.search(line) for line in self._codes)

    @property
    def begins_with_percent(self) -> bool:
        """Melde, ob ``%`` das Programm einrahmt. Ein ``M99`` wiederholt es dann nicht."""
        return self._original[0].strip() == b"%"

    def first_open_value(self) -> ParameterUse | None:
        """Finde einen Wert, der erst im Lauf feststeht und den der Interpreter trotzdem nennt.

        SAFETY: The machine takes the branch that belongs to its own value. „#5399“ after M66 was 0
        in the preview and 1 on the machine (B-83).
        """
        for number, line in enumerate(self._lines, start=1):
            if b"#" not in line:
                continue
            measured = _MEASURED.search(line)
            if measured is not None:
                return ParameterUse(measured[0].decode("ascii"), number)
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


def _parsed(code: bytes) -> Block:
    """Zerlege einen Satz. Berechnetes wird dabei zu ``@``."""
    while True:
        shorter = _BRACKETS.sub(b"@", code)
        if shorter == code:
            break
        code = shorter
    code = _FUNCTIONS.sub(b"@", _PARAMETERS.sub(b"@", code))
    # LinuxCNC nimmt auch 61.00001 für M61.
    return Block(
        tuple(
            (letter.decode("ascii"), round(float(number), 2) if number else None)
            for letter, number in _WORD.findall(code)
        )
    )
