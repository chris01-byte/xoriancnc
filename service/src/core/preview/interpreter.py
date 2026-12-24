"""Lässt den LinuxCNC-Interpreter ein Programm lesen, ohne LinuxCNC zu berühren.

Nur für den Vorschauprozess. Hier und in ``core.machine`` steht der einzige Bezug zu LinuxCNC.
"""

from __future__ import annotations

import ctypes
import importlib
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, Final, Protocol

from core.preview.job import (
    PARAMETER_FILE,
    PROGRAM_FILE,
    PreviewError,
    PreviewJob,
    StartState,
    Summary,
    UsedTool,
)
from core.preview.program_text import ProgramText
from core.preview.recorder import LimitReached, Limits, Recorder
from core.state_machine import COORDINATE_SYSTEMS, PROGRAM_START_CODES
from core.tool_data import ToolData

_TOOL_TABLE_FILE: Final = "tools.tbl"
_MISSING_TOOL: Final = re.compile(r"Requested tool (\d+) not found in the tool table")
_MISSING_SUBPROGRAM: Final = re.compile(r"EOF in file:.* seeking o-word: o<(.*)> from line: \d+")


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


def interpret(
    job: PreviewJob,
    directory: Path,
    *,
    limits: Limits | None = None,
    load_module: Callable[[str], Any] = importlib.import_module,
    tool_lookup: Callable[[Path], ToolLookup] = PrivateToolData,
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
    known = {tool.number: tool for tool in job.tools}
    missing: dict[int, UsedTool] = {}
    while True:
        index = lookup.load([*known, *missing])
        tools = {
            place: known.get(number, ToolData(number, 0.0, 0.0)) for place, number in index.items()
        }
        recorder = Recorder(
            job.start,
            tools,
            job.dynamics,
            job.max_deviation_mm,
            str(directory / PARAMETER_FILE),
            rounds_corners=not text.limits_corner_rounding,
            cancels_compensation=text.cancels_compensation,
            limits=limits,
        )
        fault = _parse(gcode, directory / PROGRAM_FILE, recorder, job)
        if fault is None:
            return recorder, replace(
                recorder.finish(missing.values()),
                tool_table_line=text.first_tool_setting(),
                unset_parameter=text.first_unset_parameter(),
            )
        absent = _MISSING_TOOL.search(str(fault))
        number = int(absent[1]) if absent else 0
        if not absent or number in missing or number in known:
            raise fault
        # Rechne mit Länge 0 weiter. So nennt die Startprüfung alle fehlenden Werkzeuge zugleich,
        # und der Rest des Programms ist trotzdem geprüft.
        missing[number] = UsedTool(number, recorder.line)


def _parse(gcode: Any, program: Path, recorder: Recorder, job: PreviewJob) -> PreviewError | None:
    """Lass den Interpreter laufen. Zurück kommt, woran er gescheitert ist."""
    start_codes = _start_codes(job.start)
    try:
        code, _ = gcode.parse(str(program), recorder, start_codes)
    except (Exception, KeyboardInterrupt) as error:
        # Ein KeyboardInterrupt ist hier die Antwort von LinuxCNC auf ``check_abort``.
        cause = recorder.failure or error
        if isinstance(cause, LimitReached):
            raise PreviewError(str(cause), reason="preview_limit") from error
        if isinstance(cause, MemoryError):
            raise cause from error
        message = f"Die Vorschau ist unerwartet gescheitert: {cause!r}"
        raise PreviewError(message, reason="internal_error") from error
    if code <= gcode.MIN_ERROR:
        return None
    # Die Zeile, die LinuxCNC dazu nennt, ist bei Lesefehlern die nächste.
    return PreviewError(_explained(str(gcode.strerror(code)).strip()), line=recorder.line)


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
