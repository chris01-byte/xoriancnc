"""Lässt den LinuxCNC-Interpreter ein Programm lesen, ohne LinuxCNC zu berühren.

Nur für den Vorschauprozess. Hier und in ``core.machine`` steht der einzige Bezug zu LinuxCNC.
"""

from __future__ import annotations

import ctypes
import importlib
import os
import re
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from itertools import zip_longest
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
from core.preview.recorder import LimitReached, Limits, MachineMemory, Recorder
from core.state_machine import COORDINATE_SYSTEMS, PROGRAM_START_CODES
from core.tool_data import ToolData

_TOOL_TABLE_FILE: Final = "tools.tbl"
_MISSING_TOOL: Final = re.compile(r"Requested tool (\d+) not found in the tool table")
_MISSING_SUBPROGRAM: Final = re.compile(r"EOF in file:.* seeking o-word: o<(.*)> from line: \d+")

# Womit der zweite Durchgang rechnet. Keine ganze Zahl, damit auch Vergleiche auffallen.
_OTHER_VALUE: Final = 7.5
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
# Namen, die LinuxCNC selbst vergibt. Setzen lassen sie sich nicht.
_NAMES_OF_LINUXCNC: Final = """
_vmajor _vminor _line _motion_mode _plane _ccomp _metric _imperial _absolute _incremental
_inverse_time _units_per_minute _units_per_rev _coord_system _tool_offset _retract_r_plane
_retract_old_z _control_mode _spindle_rpm_mode _spindle_css_mode _ijk_absolute_mode
_lathe_diameter_mode _lathe_radius_mode _spindle_on _spindle_cw _mist _flood _speed_override
_feed_override _adaptive_feed _feed_hold _feed _rpm _current_tool _current_pocket _selected_pocket
_selected_tool _x _y _z _a _b _c _u _v _w _abs_x _abs_y _abs_z _abs_a _abs_b _abs_c _value
_value_returned _task _call_level _remap_level
"""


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


class ModuleMemory:
    """Was das Modul ``gcode`` dem Interpreter über die Maschine sagt.

    Im Betrieb antwortet LinuxCNC. Das Modul kennt nur das Ende der letzten Geraden und die
    Längenkorrektur in der Einheit, in der sie gesetzt wurde. Beides wird hier nachgetragen.
    """

    def __init__(self, gcode: Any) -> None:
        try:
            # PyDLL, weil der Aufruf aus einem Rückruf kommt und selbst wieder Python ruft.
            library = ctypes.PyDLL(gcode.__file__)
            # So heißt in C++ STRAIGHT_TRAVERSE. Es ist der einzige Weg, die Lage zu setzen.
            self._traverse = library["_Z17STRAIGHT_TRAVERSEiddddddddd"]
            self._tool_offset = (ctypes.c_double * 9).in_dll(library, "tool_offset")
            # Danach fragen Programme mit ``#<_task>``. Auf der Maschine steht hier 1.
            ctypes.c_int.in_dll(library, "_task").value = 1
        except (OSError, AttributeError, ValueError) as error:
            raise _unavailable() from error
        self._traverse.argtypes = (ctypes.c_int, *(ctypes.c_double,) * 9)
        self._traverse.restype = None

    def set_position(self, line: int, position: Vector) -> None:
        """Hier steht die Spitze, in den Koordinaten und in der Einheit des Programms."""
        self._traverse(line, *position, *(0.0,) * 6)

    def set_tool_offset(self, offset: Vector) -> None:
        """Diese Längenkorrektur gilt, sobald das Programm die Einheit wechselt."""
        self._tool_offset[0], self._tool_offset[1], self._tool_offset[2] = offset


def interpret(
    job: PreviewJob,
    directory: Path,
    *,
    limits: Limits | None = None,
    load_module: Callable[[str], Any] = importlib.import_module,
    tool_lookup: Callable[[Path], ToolLookup] = PrivateToolData,
    machine_memory: Callable[[Any], MachineMemory] = ModuleMemory,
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
        job, directory, text, gcode, lookup, machine_memory(gcode), limits or Limits()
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
    unset = text.first_unset_parameter()
    if unset is None and text.reads_parameters:
        unset = reading.dependence_on_earlier_values(recorder, missing)
    return recorder, replace(
        recorder.finish(missing.values()),
        unsupported=_first_unsupported(text, recorder),
        tool_table_line=text.first_tool_setting(),
        unset_parameter=unset,
    )


def _first_unsupported(text: ProgramText, recorder: Recorder) -> Unsupported | None:
    """Nenne den ersten Befehl, mit dem die Bahn nicht zu prüfen ist."""
    found = [recorder.unsupported] if recorder.unsupported is not None else []
    # SAFETY: The preview learns nothing of M61. It would go on with the length of the old tool.
    line = text.first_tool_number_setting()
    if line is not None:
        found.append(Unsupported("tool_number", line))
    if text.repeats(recorder.line):
        # SAFETY: Here the preview ends. The machine begins again, with every relative move further
        # away.
        found.append(Unsupported("repeat", recorder.line))
    return min(found, key=lambda unsupported: unsupported.line, default=None)


class _MissingToolError(PreviewError):
    """Der Interpreter kennt dieses Werkzeug nicht."""

    def __init__(self, message: str, tool: UsedTool) -> None:
        super().__init__(message, line=tool.line)
        self.tool = tool


class _Reading:
    """Alles, was für jeden Durchgang durch dasselbe Programm gleich bleibt."""

    def __init__(
        self,
        job: PreviewJob,
        directory: Path,
        text: ProgramText,
        gcode: Any,
        lookup: ToolLookup,
        memory: MachineMemory,
        limits: Limits,
    ) -> None:
        self._job = job
        self._program = directory / PROGRAM_FILE
        self._parameters = directory / PARAMETER_FILE
        self._initial_parameters = self._parameters.read_bytes()
        self._text = text
        self._gcode = gcode
        self._lookup = lookup
        self._memory = memory
        self._limits = limits
        self._deadline = time.monotonic() + limits.seconds
        """Gilt für alle Durchgänge zusammen."""

    def run(self, missing: Iterable[int], *, other_values: bool = False) -> Recorder:
        """Lass den Interpreter das Programm einmal lesen.

        Mit ``other_values`` steht überall, wo etwas von früher stehen kann, etwas anderes als 0.
        """
        job = self._job
        known = {tool.number: tool for tool in job.tools}
        tools = {
            place: known.get(number, ToolData(number, 0.0, 0.0))
            for place, number in self._lookup.load([*known, *missing]).items()
        }
        start_codes = _start_codes(job.start)
        parameters = self._initial_parameters
        if other_values:
            parameters = _with_other_values(parameters)
            names = self._text.parameter_names().difference(_NAMES_OF_LINUXCNC.split())
            start_codes += [f"#<{name}>={_OTHER_VALUE}" for name in sorted(names)]
        self._parameters.write_bytes(parameters)
        self._memory.set_tool_offset((0.0, 0.0, 0.0))
        recorder = Recorder(
            job.start,
            tools,
            job.dynamics,
            job.max_deviation_mm,
            str(self._parameters),
            self._text,
            self._memory,
            limits=self._limits,
            deadline=self._deadline,
        )
        self._parse(recorder, start_codes)
        return recorder

    def dependence_on_earlier_values(
        self, recorder: Recorder, missing: Iterable[int]
    ) -> ParameterUse | None:
        """Lies noch einmal, mit anderen Werten von früher, und vergleiche.

        SAFETY: Whether a program sets a value before it reads it depends on conditions and loops.
        „#100=30“ under „if #100 EQ 0“ looked fine, and the machine went to the 120 of an earlier
        run (B-84).
        """
        try:
            other = self.run(missing, other_values=True)
        except PreviewError as error:
            return ParameterUse(None, error.line or 1)
        line = _first_difference(recorder, other)
        return ParameterUse(None, line) if line is not None else None

    def _parse(self, recorder: Recorder, start_codes: list[str]) -> None:
        try:
            code, _ = self._gcode.parse(str(self._program), recorder, start_codes)
        except (Exception, KeyboardInterrupt) as error:
            # Ein KeyboardInterrupt ist hier die Antwort von LinuxCNC auf ``check_abort``.
            cause = recorder.failure or error
            if isinstance(cause, LimitReached):
                raise PreviewError(str(cause), reason="preview_limit") from error
            if isinstance(cause, MemoryError):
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
        raise PreviewError(_explained(text), line=recorder.line)


def _with_other_values(parameters: bytes) -> bytes:
    """Setze jeden Parameter, den LinuxCNC nicht selbst pflegt, auf einen anderen Wert als 0."""
    kept = {int(number): value for number, value in _PARAMETER_LINE.findall(parameters)}
    other = str(_OTHER_VALUE).encode("ascii")
    values = kept | {number: other for number in range(1, _PARAMETERS_END) if not _is_own(number)}
    return b"".join(b"%d\t%s\n" % (number, values[number]) for number in sorted(values))


def _is_own(number: int) -> bool:
    return any(number in group for group in _KEPT_BY_LINUXCNC)


def _first_difference(some: Recorder, other: Recorder) -> int | None:
    """Nenne die erste Zeile, in der sich zwei Durchgänge unterscheiden."""
    lines = []
    for mine, theirs in zip_longest(some.conditions, other.conditions):
        if mine != theirs:
            lines.append((mine or theirs)[0])
            break
    if some.points != other.points or len(some.paths) != len(other.paths):
        lines.append(_first_different_path(some, other))
    return min(lines, default=None)


def _first_different_path(some: Recorder, other: Recorder) -> int:
    ends = [
        [*(path.first_point for path in recorder.paths[1:]), len(recorder.points) // 3]
        for recorder in (some, other)
    ]
    for index, (mine, theirs) in enumerate(zip(some.paths, other.paths, strict=False)):
        same = (mine.motion, mine.line, mine.tool) == (theirs.motion, theirs.line, theirs.tool)
        begin = 3 * mine.first_point
        end, their_end = 3 * ends[0][index], 3 * ends[1][index]
        if not same or end != their_end or some.points[begin:end] != other.points[begin:end]:
            return mine.line
    longer = max(some.paths, other.paths, key=len)
    return longer[min(len(some.paths), len(other.paths))].line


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
