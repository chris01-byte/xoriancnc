"""Ein Vorschauprozess ohne LinuxCNC.

Statt ``gcode`` und ``libtooldata`` steht hier ein winziger Interpreter. Er ruft den Aufzeichner so
auf wie ``gcodemodule.cc``, in Zoll und mit denselben Eigenheiten. Alles andere ist echt: Prozess,
Grenzen, Dateien.

Was er sonst noch kann, sind die Unfälle, die der Service überstehen muss: ``CRASH``, ``HANG``,
``EAT`` und ``EXIT``.
"""

from __future__ import annotations

import os
import re
import signal
import sys
import time
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

MM = 25.4
_WORD = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")
_PARAMETER = re.compile(r"#(\d+)")
_SETS = re.compile(r"(\?)?#(\d+)=([-+]?\d*\.?\d+)")
MISSING_TOOL = "Requested tool {} not found in the tool table"


_NO_STATE = ("motion_mode", "path_mode", "feed_mode", "speed")


class FakeGcode:
    """Versteht Geraden, Bögen in XY, Werkzeugwechsel, G43, G4, G38.2, M100 und M2.

    ``#100=30`` setzt einen Parameter, ``?#100=30`` nur dann, wenn er 0 ist.
    """

    MIN_ERROR = 3

    def __init__(self, index: dict[int, int]) -> None:
        self._index = index
        """Werkzeugnummer nach Platz, so wie LinuxCNC die Tabelle zählt."""
        self.positions: list[tuple[float, ...]] = []
        """Alle Lagen, die der Aufzeichner gemeldet hat."""
        self.tool_offset = (0.0, 0.0, 0.0)
        self._error = ""
        self.start_codes: list[str] = []

    def strerror(self, _code: int) -> str:
        return self._error

    def parse(self, path: str, canon: Any, start_codes: list[str]) -> tuple[int, int]:
        self.start_codes = start_codes
        self._canon = canon
        canon.next_line(
            SimpleNamespace(sequence_number=0, units=200, **dict.fromkeys(_NO_STATE, 0))
        )
        canon.set_g5x_offset(1, *(0.0,) * 9)
        canon.set_g92_offset(*(0.0,) * 9)
        canon.set_xy_rotation(0.0)
        self._place = dict.fromkeys("XYZ", 0.0)
        offset = dict.fromkeys("XYZ", 0.0)
        for code in start_codes:
            words = dict(_WORD.findall(code))
            if code.startswith("G43.1"):
                offset = {axis: float(words[axis]) for axis in "XYZ"}
                canon.tool_offset(*(offset[axis] / MM for axis in "XYZ"), *(0.0,) * 6)
            if code.startswith("G53"):
                # G53 meint die Achse. Weitergegeben wird, wo dann die Spitze ist.
                self._place = {axis: float(words[axis]) - offset[axis] for axis in "XYZ"}
                self._go(canon.straight_traverse)
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        saved = Path(canon.parameter_file).read_text(encoding="ascii").split()
        values = {name: float(value) for name, value in zip(saved[::2], saved[1::2], strict=False)}
        state = {"motion_mode": 800, "path_mode": 640, "feed_mode": 940, "speed": 0.0}
        state["units"] = 210
        number = 0
        begin = time.monotonic()
        while number < len(lines):
            number += 1
            line = lines[number - 1]
            canon.next_line(SimpleNamespace(sequence_number=number, **state))
            if time.monotonic() > begin + 0.05 and canon.check_abort():
                raise KeyboardInterrupt("Load aborted")
            if match := _SETS.fullmatch(line):
                if not match[1] or not values.get(match[2]):
                    values[match[2]] = float(match[3])
                continue
            line = _PARAMETER.sub(lambda found: str(values.get(found[1], 0.0)), line)
            words = dict(_WORD.findall(line))
            if line == "AGAIN":  # eine Endlosschleife
                number = 0
            elif line in {"M2", "M99"}:
                return 1, number
            elif line == "CRASH":
                os.kill(os.getpid(), signal.SIGSEGV)
            elif line == "EXIT":
                sys.exit(1)
            elif line == "HANG":
                time.sleep(60)
            elif line == "EAT":
                bytearray(2 * 1024**3)
            elif not self._block(canon, line, words):
                return 5, number + 1
        self._error = "File ended with no percent sign or program end"
        return 5, number + 1

    def set_position(self, _line: int, position: tuple[float, ...]) -> None:
        """Das Modul ruft dabei STRAIGHT_TRAVERSE auf, und das meldet eine Bewegung."""
        self.positions.append(position)
        self._canon.straight_traverse(*(value / MM for value in position), *(0.0,) * 6)

    def set_tool_offset(self, offset: tuple[float, float, float]) -> None:
        self.tool_offset = offset

    def _block(self, canon: Any, line: str, words: dict[str, str]) -> bool:
        """Führe einen Satz aus. Scheitert er, steht der Grund in ``strerror``."""
        code = words.get("G") if "G49" not in line else "49"
        if "F" in words:
            canon.set_feed_rate(float(words["F"]) / MM)
        places = {number: place for place, number in self._index.items()} | {0: 0}
        for tool in (int(words[letter]) for letter in "TH" if letter in words):
            if tool not in places:
                self._error = MISSING_TOOL.format(tool)
                return False
        if "T" in words:
            canon.change_tool(places[int(words["T"])])
        if code == "43":
            # Ohne H zählt das Werkzeug in der Spindel, und das liegt auf Platz 0.
            length = float(str(canon.get_tool(places[int(words.get("H", 0))])[3]))
            canon.tool_offset(0.0, 0.0, length / MM, *(0.0,) * 6)
        elif code == "49":
            canon.tool_offset(*(0.0,) * 9)
        elif code == "4":
            canon.dwell(float(words["P"]))
        elif code in {"0", "1", "38.2"}:
            self._place |= {axis: float(words[axis]) for axis in "XYZ" if axis in words}
            moves = {"0": "straight_traverse", "1": "straight_feed", "38.2": "straight_probe"}
            self._go(getattr(canon, moves[code]))
        elif code in {"2", "3"}:
            center = [self._place["X"] + float(words["I"]), self._place["Y"] + float(words["J"])]
            self._place |= {axis: float(words[axis]) for axis in "XYZ" if axis in words}
            end = [self._place[axis] / MM for axis in "XYZ"]
            turn = -1 if code == "2" else 1
            canon.arc_feed(
                end[0], end[1], center[0] / MM, center[1] / MM, turn, end[2], *(0.0,) * 6
            )
        elif words.get("M", "").startswith("1") and len(words["M"]) == 3:
            canon.user_defined_function(int(words["M"]) - 100, 0.0, 0.0)
        elif code not in {None, "10"}:
            self._error = "Unknown g code used"
            return False
        return True

    def _go(self, move: Any) -> None:
        move(*(self._place[axis] / MM for axis in "XYZ"), *(0.0,) * 6)


class FakeToolData:
    """Zählt die Werkzeuge wie LinuxCNC: in der Reihenfolge der Tabelle, nicht nach Taschen."""

    def __init__(self, _directory: Path) -> None:
        self.index: dict[int, int] = {}

    def load(self, numbers: Any) -> dict[int, int]:
        self.index.clear()
        self.index.update(enumerate(numbers, start=1))
        return dict(self.index)


def doubles() -> dict[str, Any]:
    """Liefere, was ``interpret`` statt LinuxCNC benutzen soll."""
    lookup = FakeToolData(Path())
    return {
        "load_module": lambda _name: FakeGcode(lookup.index),
        "tool_lookup": lambda _directory: lookup,
        # Das Modul und sein Gedächtnis sind hier dasselbe.
        "machine_memory": lambda gcode: gcode,
    }


if __name__ == "__main__":
    from core.preview import interpreter, worker

    worker.interpret = partial(interpreter.interpret, **doubles())
    sys.exit(worker.main(sys.argv[1:]))
