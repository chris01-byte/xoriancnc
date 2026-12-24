"""Was der Interpreter einer Vorschau nicht verrät, steht nur im Text des Programms.

Hier wird gesucht, nicht verstanden. Eine harmlose Zeile darf auffallen, eine gefährliche nicht
fehlen.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Final, Literal

from core.preview.job import ParameterUse, UsedTool

# LinuxCNC liest Zeilen bis 252 Byte, dazu den Zeilenumbruch.
_LONGEST_LINE: Final = 252
_NO_CODE: Final = re.compile(rb"\([^)]*\)|;.*|\s")
# Ein P hinter G64 ist die Bahntoleranz. Ohne sie rundet LinuxCNC jede Ecke, so weit es will.
_PATH_TOLERANCE: Final = re.compile(rb"g0*64(?![.\d]).*p")
_NO_COMPENSATION: Final = re.compile(rb"g0*49(?![.\d])")
# Eine Nummer kann auch berechnet sein, etwa G[5+5] oder L#100.
_G10: Final = re.compile(rb"g(?:\+?0*10(?:\.0*)?(?![.\d])|[\[#])")
_L1_L10_L11: Final = re.compile(rb"l(?:\+?0*1[01]?(?:\.0*)?(?![.\d])|[\[#])")
_UNITS: Final = re.compile(rb"g0*2([01])(?![.\d])")
_TOOL: Final = re.compile(rb"t(\d+)(?![.\d])")
_ANY_TOOL: Final = re.compile(rb"t[\d\[#+.]")
_SETS_TOOL_NUMBER: Final = re.compile(rb"m0*61(?![.\d])")
_REPEATS: Final = re.compile(rb"m0*99(?![.\d])")
_THREAD_PITCH: Final = re.compile(rb"g0*33\.1(?!\d).*k(\d*\.?\d+)")
_NAME: Final = re.compile(rb"#<([^>\[]+)>")
_NAMES: Final = re.compile(rb"(?<=<)[^>]*")

_SUBPROGRAM: Final = re.compile(rb"o.*sub")
_READ: Final = re.compile(rb"#(\d+)(?!\d|=)")
_ASSIGNED: Final = re.compile(rb"#(\d+)=(.*?)(?=#\d+=|$)")
_READ_BY_NUMBER: Final = re.compile(rb"#(?:\[|#)")
_ASSIGNED_BY_NUMBER: Final = re.compile(rb"#(?:\[.*?\]|#\d+)=")
_ARGUMENTS: Final = range(1, 31)
# Eigene Parameter, Antastergebnisse und M66. Alle übrigen setzt LinuxCNC selbst, oder sie stehen
# in seiner Parameterdatei.
_FORGOTTEN: Final = (_ARGUMENTS, range(31, 5001), range(5061, 5071), range(5399, 5400))


class ProgramText:
    """Ein Programm ohne Kommentare, Leerzeichen und Großbuchstaben, Zeile für Zeile."""

    def __init__(self, program: bytes) -> None:
        self._original = program.split(b"\n")
        self._lines = [_NO_CODE.sub(b"", line).lower() for line in self._original]
        self._words = [_NAMES.sub(b"", line) if b"<" in line else line for line in self._lines]
        """Ohne Namen: In ``#<t1>`` steht kein Werkzeug."""
        self._units = {
            number: 20 if match[1] == b"0" else 21
            for number, line in enumerate(self._words, start=1)
            if (match := _UNITS.search(line)) is not None
        }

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

    @property
    def limits_corner_rounding(self) -> bool:
        """Melde, ob es LinuxCNC eine Bahntoleranz vorgibt."""
        return any(_PATH_TOLERANCE.search(line) for line in self._words)

    def units_named_in(self, number: int) -> Literal[20, 21] | None:
        """Nenne die Einheit, auf die diese Zeile umschaltet: 20 für Zoll, 21 für Millimeter."""
        return self._units.get(number)  # type: ignore[return-value]

    def cancels_compensation(self, number: int) -> bool:
        """Melde, ob ein ``G49`` in dieser Zeile die Längenkorrektur aufhebt."""
        return _NO_COMPENSATION.search(self._line(number)) is not None

    def repeats(self, number: int) -> bool:
        """Melde, ob in dieser Zeile ein ``M99`` steht."""
        return _REPEATS.search(self._line(number)) is not None

    def thread_pitch(self, number: int) -> float | None:
        """Nenne die Steigung eines ``G33.1`` in der Einheit des Programms."""
        match = _THREAD_PITCH.search(self._line(number))
        return float(match[1]) if match is not None else None

    def names_a_tool_until(self, number: int) -> bool:
        """Melde, ob bis zu dieser Zeile irgendwo ein T steht."""
        return any(_ANY_TOOL.search(line) for line in self._words[:number])

    def first_tool_number_setting(self) -> int | None:
        """Nenne die erste Zeile mit ``M61``."""
        lines = enumerate(self._words, start=1)
        return next((n for n, line in lines if _SETS_TOOL_NUMBER.search(line)), None)

    def tools(self) -> Iterator[UsedTool]:
        """Nenne jedes T mit seiner Zeile, ausgeführt oder nicht."""
        for number, line in enumerate(self._words, start=1):
            for match in _TOOL.finditer(line):
                yield UsedTool(int(match[1]), number)

    def _line(self, number: int) -> bytes:
        return self._words[number - 1] if number <= len(self._words) else b""

    def first_tool_setting(self) -> int | None:
        """Nenne die erste Zeile, die eine Werkzeuglänge ändert.

        SAFETY: LinuxCNC tells the preview nothing about it. After the next tool change the
        machine would use the new length, the preview still the old one.
        """
        for number, line in enumerate(self._words, start=1):
            if _L1_L10_L11.search(line) and _G10.search(line):
                return number
        return None

    @property
    def reads_parameters(self) -> bool:
        """Melde, ob irgendwo ein ``#`` steht."""
        return any(b"#" in line for line in self._lines)

    def parameter_names(self) -> set[str]:
        """Nenne alle Parameter mit Namen, ohne die aus INI und HAL."""
        names = (name for line in self._lines for name in _NAME.findall(line))
        return {name.decode("utf-8", errors="replace") for name in names}

    def first_unset_parameter(self) -> ParameterUse | None:
        """Finde einen Parameter, den das Programm liest, aber nie selbst setzt.

        SAFETY: On the machine it still has the value of an earlier program or MDI line. The
        preview takes 0, and the machine might go somewhere else than what was checked.
        """
        known = set(self._assigned())
        if any(_SUBPROGRAM.search(line) for line in self._lines):
            known.update(_ARGUMENTS)  # Die bekommt es beim Aufruf.
        by_number = any(_ASSIGNED_BY_NUMBER.search(line) for line in self._lines)
        for number, line in enumerate(self._lines, start=1):
            if b"#" not in line:
                continue
            for parameter in _read(line):
                if parameter not in known and any(parameter in group for group in _FORGOTTEN):
                    return ParameterUse(f"#{parameter}", number)
            if not by_number and _READ_BY_NUMBER.search(line):
                return ParameterUse("#[…]", number)
        return None

    def _assigned(self) -> Iterator[int]:
        for line in self._lines:
            for match in _ASSIGNED.finditer(line):
                parameter = int(match[1])
                # „#100=[#100+1]“ zählt weiter, was von früher noch dasteht.
                if parameter not in _read(match[2]):
                    yield parameter


def _read(code: bytes) -> list[int]:
    return [int(number) for number in _READ.findall(code)]
