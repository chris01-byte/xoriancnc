"""Lässt den LinuxCNC-Interpreter ein Programm lesen, ohne LinuxCNC zu berühren.

Nur für den Vorschauprozess. Hier und in ``core.machine`` steht der einzige Bezug zu LinuxCNC.
"""

from __future__ import annotations

import ctypes
import importlib
import os
import re
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, Final, Protocol

from core.preview.job import (
    PARAMETER_FILE,
    PROGRAM_FILE,
    ParameterUse,
    PreviewError,
    PreviewJob,
    StartState,
    Summary,
    Unsupported,
    UsedTool,
    Vector,
)
from core.preview.program_text import ProgramText
from core.preview.recorder import InterpreterView, Limits, Recorder
from core.state_machine import COORDINATE_SYSTEMS, PROGRAM_START_CODES
from core.tool_data import ToolData

_TOOL_TABLE_FILE: Final = "tools.tbl"
_MISSING_TOOL: Final = re.compile(r"Requested tool (\d+) not found in the tool table")
_MISSING_SUBPROGRAM: Final = re.compile(r"EOF in file:.* seeking o-word: o<(.*)> from line: \d+")

# So zählt LinuxCNC seine Einheiten.
_INCHES: Final = 1

# Wer so einen Wert liest, bekommt von LinuxCNC einen Fehler.
_UNKNOWN: Final = b"nan"
_UNKNOWN_WAS_READ: Final = "Calculation resulted in 'not a number'"
_PARAMETER_LINE: Final = re.compile(rb"^(\d+)\s+(\S+)", re.MULTILINE)
_PARAMETERS_END: Final = 5600
# Diese Parameter pflegt LinuxCNC: G28, G30, G92 und Nullpunkte, Werkzeug, Lage. In der Vorschau
# stimmen sie mit der Maschine überein.
_KEPT_BY_LINUXCNC: Final = (
    range(5161, 5170),
    range(5181, 5190),
    range(5210, 5391),
    range(5400, 5414),
    range(5420, 5429),
    range(5599, 5600),
)


class ToolLookup(Protocol):
    """Werkzeugdaten, in denen der Interpreter nachschlägt."""

    def load(self, numbers: Sequence[int]) -> dict[int, int]:
        """Lade diese Werkzeuge. Zurück kommt, unter welcher Nummer LinuxCNC sie jetzt führt."""


class PrivateToolData:
    """Werkzeugdaten im Format von LinuxCNC, die nur dieser Prozess benutzt.

    LinuxCNC legt sie in einer Datei im Heimatordner ab, samt einer Sperre für alle Prozesse.

    SAFETY: Never share the file of a running LinuxCNC. This process may be killed at any moment.
    If it held the lock just then, milltask would hang and the machine would lose its release.
    """

    def __init__(self, directory: Path) -> None:
        self._table = directory / _TOOL_TABLE_FILE
        # SAFETY: The file is truncated when it is created. In the real home directory that would
        # crash the running LinuxCNC. LinuxCNC takes the place from this variable alone.
        os.environ["HOME"] = str(directory)
        try:
            library = ctypes.CDLL("libtooldata.so.0")
            # So heißen in C++ tool_mmap_creator, tooldata_load und tooldata_find_index_for_tool.
            create = library["_Z17tool_mmap_creatorPK13EMC_TOOL_STATi"]
            self._load = library["_Z13tooldata_loadPKcPPc"]
            self._find = library["_Z28tooldata_find_index_for_tooli"]
        except (OSError, AttributeError) as error:
            raise _unavailable() from error
        create(None, 0)

    def load(self, numbers: Sequence[int]) -> dict[int, int]:
        """Lade diese Werkzeuge. Zurück kommt, unter welcher Nummer LinuxCNC sie jetzt führt."""
        lines = [f"T{number} P{place}\n" for place, number in enumerate(numbers, start=1)]
        self._table.write_text("".join(lines), encoding="ascii")
        if self._load(os.fsencode(self._table), None) != 0:
            raise _unavailable()
        return {self._find(number): number for number in numbers}


class ModuleView:
    """Blick in den Interpreter des Moduls ``gcode``, und was das Modul ihm antwortet.

    Im Betrieb antwortet LinuxCNC. Das Modul kennt nur das Ende der letzten Geraden und die
    Längenkorrektur in der Einheit, in der sie gesetzt wurde. Beides wird hier nachgetragen.
    """

    def __init__(self, gcode: Any) -> None:
        try:
            # PyDLL, weil der Aufruf aus einem Rückruf kommt und selbst wieder Python ruft.
            library = ctypes.PyDLL(gcode.__file__)
            # So heißt in C++ STRAIGHT_TRAVERSE. Es ist der einzige Weg, die Lage zu setzen.
            self._traverse = library["_Z17STRAIGHT_TRAVERSEiddddddddd"]
            self._waiting_offset = (ctypes.c_double * 9).in_dll(library, "tool_offset")
            # Danach fragen Programme mit ``#<_task>``. Auf der Maschine steht hier 1.
            ctypes.c_int.in_dll(library, "_task").value = 1
        except (OSError, AttributeError, ValueError) as error:
            raise _unavailable() from error
        self._traverse.argtypes = (ctypes.c_int, *(ctypes.c_double,) * 9)
        self._traverse.restype = None

    @property
    def _interpreter(self) -> Any:
        # Jeder Durchgang hat einen eigenen, und der vorige ist dann gelöscht. Also nie merken.
        return sys.modules["interpreter"].this

    @property
    def in_inches(self) -> bool:
        """Melde, ob er gerade in Zoll rechnet."""
        return self._interpreter.length_units == _INCHES

    @property
    def position(self) -> Vector:
        """Nenne die Lage, von der aus er den nächsten Weg berechnet."""
        interpreter = self._interpreter
        return interpreter.current_x, interpreter.current_y, interpreter.current_z

    @property
    def tool_offset(self) -> Vector:
        """Nenne die Längenkorrektur, mit der er rechnet."""
        offset = self._interpreter.tool_offset
        return offset.x, offset.y, offset.z

    def tell_position(self, line: int, position: Vector) -> None:
        """Hier steht die Spitze, wenn er danach fragt."""
        self._traverse(line, *position, *(0.0,) * 6)

    def tell_tool_offset(self, offset: Vector) -> None:
        """Diese Längenkorrektur gilt, sobald das Programm die Einheit wechselt."""
        self._waiting_offset[0], self._waiting_offset[1], self._waiting_offset[2] = offset

    def move_to(self, position: Vector) -> None:
        """Rechne ab jetzt von hier aus weiter, ohne dass sich etwas bewegt."""
        interpreter = self._interpreter
        interpreter.current_x, interpreter.current_y, interpreter.current_z = position


def interpret(
    job: PreviewJob,
    directory: Path,
    *,
    limits: Limits | None = None,
    load_module: Callable[[str], Any] = importlib.import_module,
    tool_lookup: Callable[[Path], ToolLookup] = PrivateToolData,
    interpreter_view: Callable[[Any], InterpreterView] = ModuleView,
) -> tuple[Recorder, Summary]:
    """Lies das Programm aus ``directory`` und zeichne seine Bahn auf."""
    lookup = tool_lookup(directory)
    try:
        gcode = load_module("gcode")
    except ImportError as error:
        raise _unavailable() from error
    text = ProgramText(job.program)
    too_long = text.line_that_prevents_opening()
    if too_long is not None:
        raise PreviewError(
            "Diese Zeile ist zu lang. LinuxCNC öffnet das Programm deshalb nicht.", line=too_long
        )
    reading = _Reading(
        job, directory, text, gcode, lookup, interpreter_view(gcode), limits or Limits()
    )
    known = {tool.number for tool in job.tools}
    missing: dict[int, UsedTool] = {}
    while True:
        try:
            recorder = reading.run(missing)
            break
        except _MissingToolError as fault:
            if fault.tool.number in missing or fault.tool.number in known:
                raise
            # Rechne mit Länge 0 weiter. So nennt die Startprüfung alle fehlenden Werkzeuge
            # zugleich, und der Rest des Programms ist trotzdem geprüft. Jeder Anlauf kostet Zeit,
            # deshalb zählen ab jetzt auch die, die nur im Text stehen.
            missing[fault.tool.number] = fault.tool
            for tool in text.tools():
                if tool.number > 0 and tool.number not in known:
                    missing.setdefault(tool.number, tool)
        except PreviewError as fault:
            fault.missing_tools = tuple(missing.values())
            raise
    open_values = (text.first_open_value(), recorder.inherited_value, reading.unset_parameter)
    return recorder, replace(
        recorder.finish(missing.values()),
        unsupported=recorder.unsupported or _repeat(text, recorder.line),
        unset_parameter=min(
            (use for use in open_values if use is not None),
            key=lambda use: use.line,
            default=None,
        ),
    )


def _repeat(text: ProgramText, last_line: int) -> Unsupported | None:
    """Finde ein ``M99``, mit dem das Hauptprogramm von vorn beginnt.

    SAFETY: Here the preview ends. The machine begins again, with every relative move further away.
    """
    block = text.block(last_line)
    if block is None or not block.has("m", 99.0) or text.begins_with_percent:
        return None
    return Unsupported("repeat", last_line)


class _MissingToolError(PreviewError):
    """Der Interpreter kennt dieses Werkzeug nicht."""

    def __init__(self, message: str, tool: UsedTool) -> None:
        super().__init__(message, line=tool.line)
        self.tool = tool


class _UnknownValueError(PreviewError):
    """Das Programm liest einen Wert, der von früher stammt."""


class _Reading:
    """Alles, was für jeden Durchgang durch dasselbe Programm gleich bleibt."""

    def __init__(
        self,
        job: PreviewJob,
        directory: Path,
        text: ProgramText,
        gcode: Any,
        lookup: ToolLookup,
        view: InterpreterView,
        limits: Limits,
    ) -> None:
        self._job = job
        self._program = directory / PROGRAM_FILE
        self._program.write_bytes(text.with_marks())
        self._parameters = directory / PARAMETER_FILE
        self._initial_parameters = self._parameters.read_bytes()
        self._text = text
        self._gcode = gcode
        self._lookup = lookup
        self._view = view
        self._limits = limits
        self._deadline = time.process_time() + limits.seconds
        """Gilt für alle Durchgänge zusammen."""
        self.unset_parameter: ParameterUse | None = None
        """Hier las das Programm zum ersten Mal einen Wert, den es nicht selbst gesetzt hat."""

    def run(self, missing: Iterable[int]) -> Recorder:
        """Lass den Interpreter das Programm lesen.

        SAFETY: Whether a program sets a value before it reads it depends on conditions and loops.
        „#100=30“ under „if #100 EQ 0“ looked fine, and the machine went to the 120 of an earlier
        run (B-83). Values of unknown origin are therefore no numbers at first, and LinuxCNC itself
        stops at the line that reads one, whatever it is needed for.
        """
        if self.unset_parameter is None:
            try:
                return self._read(missing, _without_earlier_values(self._initial_parameters))
            except _UnknownValueError as fault:
                line = fault.line or 1
                self.unset_parameter = ParameterUse(self._text.only_parameter_in(line), line)
        return self._read(missing, self._initial_parameters)

    def _read(self, missing: Iterable[int], parameters: bytes) -> Recorder:
        job = self._job
        known = {tool.number: tool for tool in job.tools}
        tools = {
            place: known.get(number, ToolData(number, 0.0, 0.0))
            for place, number in self._lookup.load([*known, *missing]).items()
        }
        self._parameters.write_bytes(parameters)
        self._view.tell_tool_offset((0.0, 0.0, 0.0))
        recorder = Recorder(
            job.start,
            tools,
            job.dynamics,
            job.max_deviation_mm,
            str(self._parameters),
            self._text,
            self._view,
            limits=self._limits,
            deadline=self._deadline,
        )
        self._parse(recorder, _start_codes(job.start))
        return recorder

    def _parse(self, recorder: Recorder, start_codes: list[str]) -> None:
        try:
            code, _ = self._gcode.parse(str(self._program), recorder, start_codes)
        except (Exception, KeyboardInterrupt) as error:
            # Ein KeyboardInterrupt ist hier die Antwort von LinuxCNC auf ``check_abort``.
            cause = recorder.failure or error
            if isinstance(cause, PreviewError | MemoryError):
                raise cause from error
            message = f"Die Vorschau ist unerwartet gescheitert: {cause!r}"
            raise PreviewError(message, reason="internal_error") from error
        if code <= self._gcode.MIN_ERROR:
            return
        # Die Zeile, die LinuxCNC dazu nennt, ist bei Lesefehlern die nächste.
        text = str(self._gcode.strerror(code)).strip()
        absent = _MISSING_TOOL.search(text)
        if absent is not None:
            raise _MissingToolError(_explained(text), UsedTool(int(absent[1]), recorder.line))
        if _UNKNOWN_WAS_READ in text:
            raise _UnknownValueError(_explained(text), line=recorder.line)
        raise PreviewError(_explained(text), line=recorder.line)


def _without_earlier_values(parameters: bytes) -> bytes:
    """Mache alles unlesbar, was LinuxCNC nicht selbst pflegt."""
    known = {int(number): value for number, value in _PARAMETER_LINE.findall(parameters)}
    values = known | {
        number: _UNKNOWN for number in range(1, _PARAMETERS_END) if not _is_own(number)
    }
    return b"".join(b"%d\t%s\n" % (number, values[number]) for number in sorted(values))


def _is_own(number: int) -> bool:
    return any(number in group for group in _KEPT_BY_LINUXCNC)


def _explained(text: str) -> str:
    """Erkläre, was an dieser Vorschau liegt. Alles andere bleibt im Wortlaut von LinuxCNC."""
    absent = _MISSING_SUBPROGRAM.search(text)
    if absent is not None:
        return (
            f"Das Unterprogramm „{absent[1]}“ steht nicht in diesem Programm. Unterprogramme in "
            "eigenen Dateien gibt es nicht."
        )
    if "#<_hal[" in text:
        return (
            "Das Programm liest HAL-Pins. Ihre Werte gibt es erst im Lauf, nicht in der Vorschau."
        )
    return text or "LinuxCNC kann das Programm nicht lesen."


def _start_codes(start: StartState) -> list[str]:
    """Bringe den Interpreter in den Zustand, in dem das Programm auf der Maschine begänne."""
    if start.wcs not in COORDINATE_SYSTEMS:
        raise PreviewError("Das Nullpunktsystem ist unbekannt.", reason="invalid_params")
    offset = " ".join(
        f"{axis}{value:.6f}" for axis, value in zip("XYZ", start.tool_offset_mm, strict=True)
    )
    place = " ".join(
        f"{axis}{value:.6f}" for axis, value in zip("XYZ", start.position_mm, strict=True)
    )
    return [
        PROGRAM_START_CODES,
        start.wcs.upper(),
        f"G43.1 {offset}" if any(start.tool_offset_mm) else "G49",
        # SAFETY: Without its place a program that begins with a relative move, or leaves out an
        # axis, would seem to go somewhere else.
        f"G53 G0 {place}",
        # Auf der Maschine gelten danach keine Bewegungsart und kein Vorschub.
        "G80 F0",
    ]


def _unavailable() -> PreviewError:
    return PreviewError(
        "Der Vorschauinterpreter von LinuxCNC fehlt auf diesem Rechner.", reason="internal_error"
    )
