"""Ein Vorschauprozess ohne LinuxCNC.

Statt ``gcode`` und ``libtooldata`` steht hier ein winziger Interpreter. Er ruft den Aufzeichner so
auf wie ``gcodemodule.cc``, in Zoll und mit denselben Eigenheiten. Alles andere ist echt: Prozess,
Grenzen, Dateien.

Was er sonst noch kann, sind die Unfälle, die der Service überstehen muss: ``CRASH``, ``HANG``,
``NAP``, ``EAT`` und ``EXIT``.
"""

from __future__ import annotations

import math
import os
import re
import signal
import sys
import time
from collections.abc import Mapping
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from core.preview.program_text import MARK

MM = 25.4
_WORD = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")
_COMMENT = re.compile(r"\([^)]*\)")
_ANNOUNCED = re.compile(rf"\(msg,({MARK}\d*)\)$")
_PARAMETER = re.compile(r"#(\d+)")
_SETS = re.compile(r"(\?)?#(\d+)=([-+]?\d*\.?\d+)")
_HERE = re.compile(r"=#542([0-2])$")
MISSING_TOOL = "Requested tool {} not found in the tool table"
NOT_A_NUMBER = "Calculation resulted in 'not a number'"


_NO_STATE = dict.fromkeys(
    ("motion_mode", "path_mode", "feed_mode", "distance_mode", "speed", "spindle"), 0
)


def _state(number: int, state: Mapping[str, float]) -> SimpleNamespace:
    """Was LinuxCNC zu Beginn einer Zeile über sich sagt. Bei den G-Codes steht an erster Stelle
    keiner, sondern die Nummer der Zeile."""
    return SimpleNamespace(sequence_number=number, gcodes=(number, 970), **state)


class FakeGcode:
    """Versteht Geraden, auch mit G91, G53, G28 und G30, Bögen in XY, Werkzeugwechsel, G43, G4,
    G38.2, G52 und G92 mit G10 L20, M100 und M2.

    ``#100=30`` setzt einen Parameter, ``?#100=30`` nur dann, wenn er 0 ist, und ``#100=#5420``
    merkt sich, wo das Werkzeug gerade steht. Es gibt ein einziges Unterprogramm, von ``o1 sub`` bis
    ``o1 endsub``. Das Modul und der Blick in seinen Interpreter sind hier dasselbe. Er rechnet
    immer in Millimetern.
    """

    MIN_ERROR = 3
    in_inches = False

    def __init__(self, index: dict[int, int]) -> None:
        self._index = index
        """Werkzeugnummer nach Platz, so wie LinuxCNC die Tabelle zählt."""
        self.positions: list[tuple[float, ...]] = []
        """Alle Lagen, die der Aufzeichner gemeldet hat."""
        self.forgotten = 0
        """So oft sollte er vergessen, was von früher stammt."""
        self._error = ""
        self.start_codes: list[str] = []

    def strerror(self, _code: int) -> str:
        return self._error

    def parse(self, path: str, canon: Any, start_codes: list[str]) -> tuple[int, int]:
        self._caller: int | None = None
        code, line = self._read(path, canon, start_codes)
        if code > self.MIN_ERROR and self._caller is not None:
            # Beim Aufräumen kehrt LinuxCNC zum Aufruf zurück und nennt dessen Zeile.
            canon.next_line(_state(self._caller, _NO_STATE))
        return code, line

    def _read(self, path: str, canon: Any, start_codes: list[str]) -> tuple[int, int]:
        self.start_codes = start_codes
        self._canon = canon
        self._place = dict.fromkeys("XYZ", 0.0)
        """Wo der Interpreter die Spitze glaubt."""
        self._offset = dict.fromkeys("XYZ", 0.0)
        self._shift = self._suspended = dict.fromkeys("XYZ", 0.0)
        self._origin = dict.fromkeys("XYZ", 0.0)
        """Der Nullpunkt vom Start. Ein Programm kann ihn hier nicht ändern."""
        self._turned_by = 0.0
        """Und so weit ist er gedreht, im Bogenmaß."""
        self._selected = 0
        canon.next_line(_state(0, _NO_STATE))
        canon.set_g5x_offset(1, *(0.0,) * 9)
        canon.set_g92_offset(*(0.0,) * 9)
        canon.set_xy_rotation(0.0)
        for code in start_codes:
            words = dict(_WORD.findall(code))
            if "G10 L2" in code:
                self._origin = {axis: float(words[axis]) for axis in "XYZ"}
                system = int(words["P"])
                canon.set_g5x_offset(system, *self._in_inches(self._origin), *(0.0,) * 6)
                degrees = float(words.get("R", 0.0))
                self._turned_by = math.radians(degrees)
                canon.set_xy_rotation(degrees)
            if code.startswith("G43.1"):
                self._compensate(canon, {axis: float(words[axis]) for axis in "XYZ"})
            if code.startswith("G52"):
                self._move_zero(canon, {axis: float(words[axis]) for axis in "XYZ"})
            if code.startswith("G53"):
                self._go(canon.straight_traverse, self._from_machine(words))
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        saved = Path(canon.parameter_file).read_text(encoding="ascii").split()
        values = {name: float(value) for name, value in zip(saved[::2], saved[1::2], strict=False)}
        state = {"motion_mode": 800, "path_mode": 640, "feed_mode": 940, "speed": 0.0}
        state |= {"distance_mode": 900, "spindle": 5}
        self._state, number = state, 0
        begin = time.monotonic()
        while number < len(lines):
            number += 1
            self._number, line = number, lines[number - 1]
            canon.next_line(_state(number, state))
            if time.monotonic() > begin + 0.05 and canon.check_abort():
                raise KeyboardInterrupt("Load aborted")
            announced = _ANNOUNCED.search(line)
            if announced is not None:
                canon.message(announced[1])
            line = _COMMENT.sub("", line).strip()
            line = _HERE.sub(lambda here: f"={self._place['XYZ'[int(here[1])]]:.9f}", line)
            sets = _SETS.fullmatch(line)
            read = [sets[2]] if sets and sets[1] else [] if sets else _PARAMETER.findall(line)
            if any(math.isnan(values.get(parameter, 0.0)) for parameter in read):
                self._error = NOT_A_NUMBER
                return 5, number + 1
            if sets:
                if not sets[1] or not values.get(sets[2]):
                    values[sets[2]] = float(sets[3])
                continue
            line = _PARAMETER.sub(lambda found: _written(values.get(found[1], 0.0)), line)
            words = dict(_WORD.findall(line))
            if line == "AGAIN":  # eine Endlosschleife
                number = 0
            elif line == "o1 sub":
                number = _place_of("o1 endsub", lines)
            elif line == "o1 call":
                self._caller, number = number, _place_of("o1 sub", lines)
            elif line == "o1 endsub":
                assert self._caller is not None
                number, self._caller = self._caller, None
            elif line in {"M2", "M99"}:
                return 1, number
            elif line == "CRASH":
                os.kill(os.getpid(), signal.SIGSEGV)
            elif line == "EXIT":
                sys.exit(1)
            elif line == "HANG":
                time.sleep(60)
            elif line == "NAP":
                time.sleep(0.3)
            elif line == "EAT":
                bytearray(2 * 1024**3)
            elif not self._block(canon, line, words):
                return 5, number + 1
        self._error = "File ended with no percent sign (%) or program end (M2)"
        return 5, number + 1

    @property
    def position(self) -> tuple[float, ...]:
        return tuple(self._place[axis] for axis in "XYZ")

    @property
    def programmed_position(self) -> tuple[float, ...]:
        """Fräserradiuskorrektur gibt es hier nicht."""
        return self.position

    @property
    def is_compensating(self) -> bool:
        return False

    @property
    def spindle(self) -> tuple[int, float]:
        return int(self._state["spindle"]), self._state["speed"]

    @property
    def tool_offset(self) -> tuple[float, ...]:
        return tuple(self._offset[axis] for axis in "XYZ")

    def tell_position(self, _line: int, position: tuple[float, ...]) -> None:
        """Das Modul ruft dabei STRAIGHT_TRAVERSE auf, und das meldet eine Bewegung."""
        self.positions.append(position)
        self._canon.straight_traverse(*(value / MM for value in position), *(0.0,) * 6)

    def tell_tool_offset(self, offset: tuple[float, float, float]) -> None:
        """Danach fragte er erst bei einem Wechsel der Einheit."""

    def move_to(self, position: tuple[float, ...]) -> None:
        self._place = dict(zip("XYZ", position, strict=True))

    def forget_earlier_values(self) -> None:
        """Benannte Werte gibt es hier nicht."""
        self.forgotten += 1

    def _block(self, canon: Any, line: str, words: dict[str, str]) -> bool:
        """Führe einen Satz aus. Scheitert er, steht der Grund in ``strerror``."""
        # Stehen zwei in einem Satz, zählt sonst das letzte.
        code = next((name for name in ("49", "53") if f"G{name}" in line), words.get("G"))
        if "F" in words:
            canon.set_feed_rate(float(words["F"]) / MM)
        # Von Spindel und Drehzahl meldet das Modul nichts, sie stehen nur im Zustand.
        self._state["speed"] = float(words.get("S", self._state["speed"]))
        # In „M6 M3“ wechselt LinuxCNC zuerst, danach dreht sie sich.
        changes = ("M", "6") in _WORD.findall(line)
        if changes or words.get("M") in {"3", "4", "5"}:
            self._state["spindle"] = int(words["M"]) if words["M"] in {"3", "4"} else 5
        places = {number: place for place, number in self._index.items()} | {0: 0}
        for tool in (int(words[letter]) for letter in "TH" if letter in words):
            if tool not in places:
                self._error = MISSING_TOOL.format(tool)
                return False
        if "T" in words:
            self._selected = places[int(words["T"])]
        if changes:
            # TOOL_CHANGE_QUILL_UP: Zuerst fährt Z auf Maschinennull. Dafür nennt LinuxCNC die Zeile
            # -1 und danach wieder die richtige.
            canon.next_line(_state(-1, self._state))
            self._go(canon.straight_traverse, self._place | self._from_machine({"Z": "0"}))
            canon.next_line(_state(self._number, self._state))
            canon.change_tool(self._selected)
        if code == "43":
            # Ohne H zählt das Werkzeug in der Spindel, und das liegt auf Platz 0.
            length = float(str(canon.get_tool(places[int(words.get("H", 0))])[3]))
            self._compensate(canon, {"X": 0.0, "Y": 0.0, "Z": length})
        elif code == "49":
            self._compensate(canon, dict.fromkeys("XYZ", 0.0))
        elif code == "4":
            canon.dwell(float(words["P"]))
        elif code in {"0", "1", "38.2"}:
            moves = {"0": "straight_traverse", "1": "straight_feed", "38.2": "straight_probe"}
            target = self._target(words)
            if self._in_steps(line):
                steps = {axis: float(words.get(axis, 0.0)) for axis in "XYZ"}
                target = {axis: self._place[axis] + steps[axis] for axis in "XYZ"}
            self._go(getattr(canon, moves[code]), target)
        elif code in {"2", "3"}:
            center = [self._place["X"] + float(words["I"]), self._place["Y"] + float(words["J"])]
            target = self._target(words)
            end = [target[axis] / MM for axis in "XYZ"]
            turn = -1 if code == "2" else 1
            canon.arc_feed(
                end[0], end[1], center[0] / MM, center[1] / MM, turn, end[2], *(0.0,) * 6
            )
            self._place = target
        elif words.get("M", "").startswith("1") and len(words["M"]) == 3:
            canon.user_defined_function(int(words["M"]) - 100, 0.0, 0.0)
        elif code in {"52", "92", "92.1", "92.2", "92.3"} or "G10 L20" in line:
            nothing, before = dict.fromkeys("XYZ", 0.0), self._shift
            if code == "52":
                named = {axis: float(words[axis]) for axis in "XYZ" if axis in words}
                self._move_zero(canon, before | named)
            elif code in {"92.1", "92.2"}:
                self._move_zero(canon, nothing)
                self._suspended = before if code == "92.2" else nothing
            elif code == "92.3":
                self._move_zero(canon, self._suspended)
            else:
                there, here = self._place, self._target(words)
                shift = {axis: before[axis] + there[axis] - here[axis] for axis in "XYZ"}
                self._move_zero(canon, shift)
        elif code == "53":
            named = {axis: words[axis] for axis in "XYZ" if axis in words}
            self._go(canon.straight_traverse, self._place | self._from_machine(named))
        elif code in {"28", "30"}:
            # Erst an die genannte Stelle, dann diese Achsen auf Maschinennull, ohne eine alle.
            named = {axis: "0" for axis in "XYZ" if axis in words} or dict.fromkeys("XYZ", "0")
            self._go(canon.straight_traverse, self._target(words))
            self._go(canon.straight_traverse, self._place | self._from_machine(named))
        elif code not in {None, "10", "61", "64", "90", "91"}:
            self._error = "Unknown g code used"
            return False
        self._state["distance_mode"] = 910 if self._in_steps(line) else 900
        return True

    def _move_zero(self, canon: Any, shift: dict[str, float]) -> None:
        """Eine andere Verschiebung gilt. Die Achsen bleiben stehen."""
        canon.set_g92_offset(*self._in_inches(shift), *(0.0,) * 6)
        self._place = {axis: self._place[axis] + self._shift[axis] - shift[axis] for axis in "XYZ"}
        self._shift = shift

    def _from_machine(self, words: dict[str, str]) -> dict[str, float]:
        """G53 meint die Achse. Weitergegeben wird, wo dann die Spitze ist."""
        if self._turned_by:
            return self._from_turned_machine(words)
        return {
            axis: float(place) - self._offset[axis] - self._origin[axis] - self._shift[axis]
            for axis, place in words.items()
            if axis in "XYZ"
        }

    def _from_turned_machine(self, words: dict[str, str]) -> dict[str, float]:
        """Gedreht hängt jede Stelle in X auch an Y. Deshalb zählen immer beide Achsen."""
        sine, cosine = math.sin(self._turned_by), math.cos(self._turned_by)
        x, y, z = (self._place[axis] + self._shift[axis] for axis in "XYZ")
        here = {"X": x * cosine - y * sine, "Y": x * sine + y * cosine, "Z": z}
        there = {
            axis: float(words[axis]) - self._offset[axis] - self._origin[axis]
            if axis in words
            else here[axis]
            for axis in "XYZ"
        }
        x, y = there["X"], there["Y"]
        there |= {"X": x * cosine + y * sine, "Y": y * cosine - x * sine}
        return {axis: there[axis] - self._shift[axis] for axis in "XYZ"}

    @staticmethod
    def _in_inches(places: dict[str, float]) -> tuple[float, ...]:
        return tuple(places[axis] / MM for axis in "XYZ")

    def _in_steps(self, line: str) -> bool:
        """Melde, ob ab diesem Satz G91 gilt. Der Zustand nennt es erst mit dem nächsten."""
        return "G91" in line or (self._state["distance_mode"] == 910 and "G90" not in line)

    def _compensate(self, canon: Any, offset: dict[str, float]) -> None:
        """Die Achsen bleiben stehen. Nur die Spitze ist danach woanders."""
        canon.tool_offset(*(offset[axis] / MM for axis in "XYZ"), *(0.0,) * 6)
        self._place = {
            axis: self._place[axis] + self._offset[axis] - offset[axis] for axis in "XYZ"
        }
        self._offset = offset

    def _target(self, words: dict[str, str]) -> dict[str, float]:
        return self._place | {axis: float(words[axis]) for axis in "XYZ" if axis in words}

    def _go(self, move: Any, target: dict[str, float]) -> None:
        move(*(target[axis] / MM for axis in "XYZ"), *(0.0,) * 6)
        self._place = target  # Bis dahin steht er noch am Anfang, so wie LinuxCNC.


def _written(value: float) -> str:
    """Schreibe eine Zahl so kurz, wie sie auch im Programm stünde: 0 und nicht 0.000."""
    return f"{value:.9f}".rstrip("0").rstrip(".")


def _place_of(wanted: str, lines: list[str]) -> int:
    """Nenne die Nummer der Zeile, ab 1 gezählt."""
    return 1 + [_COMMENT.sub("", line).strip() for line in lines].index(wanted)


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
        "interpreter_view": lambda gcode: gcode,
    }


if __name__ == "__main__":
    from core.preview import interpreter, worker

    worker.interpret = partial(interpreter.interpret, **doubles())
    sys.exit(worker.main(sys.argv[1:]))
