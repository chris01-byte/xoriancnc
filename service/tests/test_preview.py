"""Der Vorschauprozess von innen: Interpreterlauf, Aufzeichnung und Dokument."""

from __future__ import annotations

import io
import json
import math
import random
from array import array
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import fields, replace
from datetime import UTC, datetime
from itertools import pairwise
from operator import sub
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from api.schemas import ApiSchemaValidator
from core.machine.offsets import Offsets
from core.preview.cuts import Cuts
from core.preview.interpreter import interpret
from core.preview.job import (
    PARAMETER_FILE,
    PROGRAM_FILE,
    Dynamics,
    Extent,
    OtherZero,
    ParameterUse,
    PreviewError,
    PreviewJob,
    Seconds,
    SidewaysOffset,
    SlantingMove,
    SpindleSpeed,
    StartState,
    Summary,
    ToolData,
    Unsupported,
    UsedTool,
    Vector,
    WrongLength,
    job_from_options,
)
from core.preview.program_text import (
    MARK,
    Block,
    ProgramText,
    SpindleUse,
    line_that_releases_the_brake,
    may_shift,
    spindle_use,
)
from core.preview.recorder import Limits, Recorder
from core.preview.spindle_watch import SpindleWatch
from core.preview.worker import write_document, write_route
from core.route import Route
from core.state_machine import COORDINATE_SYSTEMS, PROGRAM_START_CODES, SKIPS_OPTIONAL_BLOCKS
from core.work_place import (
    Area,
    DrivenWay,
    Leg,
    Meeting,
    Program,
    Whereabouts,
    WorkPlace,
    WorkPlaces,
)
from core.zero_points import (
    LastingShift,
    SystemUse,
)
from tests.preview_double import MM, FakeGcode, doubles
from tests.recorder_rig import (
    View,
    arc_to,
    begin_line,
    choose_system,
    inches,
    make_recorder,
    state_of,
)

TOOLS = (ToolData(5, 50.0, 6.0), ToolData(7, 70.0, 8.0), ToolData(9, 0.0, 3.0))
START = StartState(position_mm=(5.0, 6.0, -2.0))


def _interpret(
    directory: Path,
    text: str,
    *,
    limits: Limits | None = None,
    using: dict[str, Any] | None = None,
    **options: Any,
) -> tuple[Recorder, Summary]:
    job = PreviewJob("part.ngc", text.encode(), **{"tools": TOOLS, "start": START, **options})
    (directory / PROGRAM_FILE).write_bytes(job.program)
    (directory / PARAMETER_FILE).write_bytes(job.parameters)
    return interpret(job, directory, limits=limits, **(using or doubles()))


def _holding(tool: int, offset_mm: float) -> StartState:
    """Der Start mit diesem Werkzeug in der Spindel, 0 für keines, und dieser Längenkorrektur."""
    spindle = next((entry for entry in TOOLS if entry.number == tool), None)
    offsets = Offsets(tool=(0.0, 0.0, offset_mm))
    return replace(START, tool=tool, spindle=spindle, offsets=offsets)


def _module(directory: Path, text: str) -> FakeGcode:
    """Rechne eine Vorschau und liefere das Modul, mit dem sie gerechnet hat."""
    using = doubles()
    gcode = using["load_module"]("gcode")
    _interpret(directory, text, using={**using, "load_module": lambda _name: gcode})
    return gcode


def _count_passes(directory: Path, text: str) -> int:
    """Zähle, wie oft der Interpreter das Programm dafür lesen muss."""
    passes: list[str] = []

    class Counted(FakeGcode):
        def parse(self, path: str, canon: Any, start_codes: list[str]) -> tuple[int, int]:
            passes.append(path)
            return super().parse(path, canon, start_codes)

    counted = doubles()
    index = counted["tool_lookup"](directory).index
    counted["load_module"] = lambda _name: Counted(index)
    _interpret(directory, text, using=counted)
    return len(passes)


def _points(recorder: Recorder, index: int) -> list[tuple[float, float, float]]:
    """Nenne die Punkte eines Pfads, gerundet auf Mikrometer."""
    ends = [*(path.first_point for path in recorder.paths), len(recorder.points) // 3]
    values = [round(value, 3) for value in recorder.points[3 * ends[index] : 3 * ends[index + 1]]]
    return list(zip(values[::3], values[1::3], values[2::3], strict=True))


# ---- Anfangszustand ------------------------------------------------------------------------------


def test_the_path_begins_where_the_machine_stands(tmp_path: Path) -> None:
    """# SAFETY: Ein Programm, das Y und Z nicht nennt, behält deren Lage."""
    recorder, summary = _interpret(tmp_path, "G1 X20 F600\nM2\n")

    assert _points(recorder, 0) == [(5.0, 6.0, -2.0), (20.0, 6.0, -2.0)]
    assert [(extent.min_mm, extent.max_mm) for extent in summary.extents] == [
        (5.0, pytest.approx(20.0)),
        (6.0, pytest.approx(6.0)),
        (-2.0, pytest.approx(-2.0)),
    ]


@pytest.mark.parametrize(("system", "wcs"), list(enumerate(COORDINATE_SYSTEMS, start=1)))
def test_the_interpreter_begins_like_the_machine(tmp_path: Path, system: int, wcs: str) -> None:
    """# SAFETY: Mit denselben Zeilen wie die Maschine. Mit einem liegen gebliebenen G91 oder G20
    führe es woandershin (B-67), mit dem Nullpunkt aus der Parameterdatei manchmal auch."""
    gcode = FakeGcode({})
    offsets = Offsets(system, (10.0, 20.5, -5.0), 30.0, (1.0, 0.0, 0.0), (0.0, 0.0, 12.5))
    start = StartState((1.0, 2.0, -3.0), offsets)
    (tmp_path / PROGRAM_FILE).write_text("M2\n")
    (tmp_path / PARAMETER_FILE).write_text("")

    interpret(
        PreviewJob("part.ngc", b"M2\n", start=start),
        tmp_path,
        **{**doubles(), "load_module": lambda _name: gcode},
    )

    place = f"{wcs.upper()} G10 L2 P{system}"
    assert gcode.start_codes == [
        "G40",
        f"{PROGRAM_START_CODES} M48",
        f"{place} X10.000000000 Y20.500000000 Z-5.000000000 R30.000000000",
        "G43.1 X0.000000000 Y0.000000000 Z12.500000000",
        "G52 X1.000000000 Y0.000000000 Z0.000000000",
        "G53 G0 X1.000000000 Y2.000000000 Z-3.000000000",
        "G80 F0",
    ]


# ---- Werkzeuge -----------------------------------------------------------------------------------


def test_tools_have_their_own_number_and_length(tmp_path: Path) -> None:
    """LinuxCNC zählt Werkzeuge nach ihrem Platz in der Tabelle, nicht nach der Tasche (B-72)."""
    text = "T7 M6\nG43\nG0 Z-80\nT5 M6\nG43\nG0 Z-70\nM2\n"

    recorder, summary = _interpret(tmp_path, text)

    assert summary.tools == (UsedTool(7, 1), UsedTool(5, 4))
    # Vor jedem Wechsel fährt Z noch mit dem alten Werkzeug nach oben.
    assert [(path.line, path.tool) for path in recorder.paths] == [(1, 0), (3, 7), (4, 7), (6, 5)]
    # Die Achse steht um die Werkzeuglänge höher als die Spitze.
    assert summary.extents[2].min_mm == pytest.approx(-20.0)
    assert _points(recorder, 2) == [(5.0, 6.0, -80.0), (5.0, 6.0, -70.0)]
    assert _points(recorder, 3) == [(5.0, 6.0, -50.0), (5.0, 6.0, -70.0)]


@pytest.mark.parametrize(
    ("text", "changes"),
    [
        ("G0 X1", 0),
        ("T5 M6\nG0 X1\nT7 M6\nT0 M6", 3),
        ("T9 M6\nT5 M6\nT5 M6", 1),  # Was schon steckt, verlangt LinuxCNC nicht,
        ("T0 M6\nT0 M6", 2),  # eine leere Spindel dagegen jedes Mal.
    ],
)
def test_the_operator_learns_how_often_the_program_waits(
    tmp_path: Path, text: str, changes: int
) -> None:
    start = replace(START, tool=9, spindle=ToolData(9, 0.0, 3.0))
    _, summary = _interpret(tmp_path, f"{text}\nM2\n", start=start)

    assert summary.tool_changes == changes
    assert Summary.from_document(json.loads(summary.as_json())) == summary


@pytest.mark.parametrize(
    ("in_spindle", "text", "first"),
    [
        (9, "G0 X1\nT5 M6", 9),
        (0, "G0 X1\nT5 M6", 0),
        (9, "T9 M6\nG0 X1", 9),  # Vor dem Wechsel fährt nur Z nach oben.
        # Hier fragt LinuxCNC, bevor sich etwas bewegt. Bei X 5 steht es schon.
        (9, "T5 M6\nG0 X1", None),
        (9, "G0 X5\nT5 M6\nG1 X1 F600", None),
        (0, "T0 M6\nG0 X1", None),
        (9, "T5 M6", None),
    ],
)
def test_the_tool_that_moves_before_anybody_is_asked_is_known(
    tmp_path: Path, in_spindle: int, text: str, first: int | None
) -> None:
    """# SAFETY: Nach einem abgebrochenen Wechsel steckt es vielleicht gar nicht (B-104)."""
    start = replace(START, tool=in_spindle, spindle=ToolData(in_spindle, 0.0, 3.0))
    _, summary = _interpret(tmp_path, f"{text}\nM2\n", start=start)

    assert summary.first_tool == first
    assert Summary.from_document(json.loads(summary.as_json())) == summary


def test_a_tool_that_is_only_taken_out_is_not_used(tmp_path: Path) -> None:
    """Der Bericht zählte es sonst zu den Werkzeugen des Programms und warnte vor seiner Länge."""
    start = replace(START, tool=9, spindle=ToolData(9, 0.0, 3.0))

    recorder, summary = _interpret(tmp_path, "G43\nT5 M6\nG43\nG1 Z-60 F600\nM2\n", start=start)

    assert [(path.line, path.tool) for path in recorder.paths] == [(2, 9), (4, 5)]
    assert summary.tools == (UsedTool(5, 2),)
    assert (summary.without_length, summary.wrong_lengths) == ((), ())


@pytest.mark.parametrize(
    ("before", "found"),
    [
        ("T9 M6\nG43", UsedTool(9, 3)),
        ("T9 M6\nG43 (nicht G49)", UsedTool(9, 3)),
        ("T5 M6\nG43 H9", UsedTool(5, 3)),  # die Länge eines anderen, und das hat keine
        ("(leere Spindel)\nG43", UsedTool(0, 3)),  # so ist es nach jedem Neustart
        ("T9 M6\nG40 G49 G80", None),  # steht am Anfang fast jedes Programms
        ("T9 M6\n", None),
        ("T5 M6\nG43", None),
    ],
)
def test_compensating_without_a_length_is_noticed(
    tmp_path: Path, before: str, found: UsedTool | None
) -> None:
    """# SAFETY: LinuxCNC nennt G43 mit der Länge 0 selbst „G49“. Die Warnung blieb so aus."""
    _, summary = _interpret(tmp_path, f"{before}\nG0 Z-10\nM2\n")

    assert summary.without_length == (() if found is None else (found,))


@pytest.mark.parametrize(
    ("first", "second", "found"),
    [
        ("G43", "G43", ()),
        ("G43", "", (WrongLength(7, 7, 50.0, 70.0),)),  # G43 gilt nach dem Wechsel weiter
        ("G43", "G43 H5", (WrongLength(7, 7, 50.0, 70.0),)),
        ("G43", "G49", (WrongLength(7, 7, 0.0, 70.0),)),
        # Ganz ohne G43 stimmt der Nullpunkt nur für das erste.
        ("", "", (WrongLength(7, 7, 0.0, 70.0),)),
        # Hier ist das zweite richtig und das erste nicht.
        ("", "G43", (WrongLength(5, 3, 0.0, 50.0),)),
    ],
)
def test_a_length_that_belongs_to_another_tool_is_noticed(
    tmp_path: Path, first: str, second: str, found: tuple[WrongLength, ...]
) -> None:
    """# SAFETY: Das längere Werkzeug tauchte um den Unterschied zu tief ein."""
    text = f"F600\nT5 M6 {first}\nG1 Z-60\nT7 M6\n{second}\nG0 X20\nG1 Z-70\nG1 X30\nM2\n"

    _, summary = _interpret(tmp_path, text)

    assert [
        (wrong.number, wrong.line, round(wrong.offset_mm, 6), wrong.length_mm)
        for wrong in summary.wrong_lengths
    ] == [(wrong.number, wrong.line, wrong.offset_mm, wrong.length_mm) for wrong in found]


@pytest.mark.parametrize(
    ("before", "found"),
    [
        ("T5 M6\nG43 H7", WrongLength(5, 3, 70.0, 50.0)),
        ("T9 M6\nG43 H7", WrongLength(9, 3, 70.0, 0.0)),
        ("(leere Spindel)\nG43 H7", WrongLength(0, 3, 70.0, 0.0)),
    ],
)
def test_a_wrong_h_is_noticed_without_any_other_tool(
    tmp_path: Path, before: str, found: WrongLength
) -> None:
    """# SAFETY: Ein vertipptes H ist auch dann falsch, wenn es nur ein Werkzeug gibt."""
    _, summary = _interpret(tmp_path, f"{before}\nG1 Z-60 F600\nM2\n")

    (wrong,) = summary.wrong_lengths
    assert (wrong.number, wrong.line, wrong.length_mm) == (found.number, 3, found.length_mm)
    assert wrong.offset_mm == pytest.approx(found.offset_mm)


@pytest.mark.parametrize(
    ("in_spindle", "offset_mm", "text", "found"),
    [
        # Nach dem Wechsel gilt noch die Länge des vorigen: im Eilgang 20 mm zu tief.
        (5, 50.0, "G92 X0 Y0 Z0\nG0 Z5\nT7 M6\nG0 Z5", [(7, 4, 20.0)]),
        (5, 50.0, "G10 L20 P1 Z0\nG0 Z5\nT7 M6\nG0 Z5", [(7, 4, 20.0)]),
        (5, 50.0, "G10 L20 P0 Z0\nG0 Z5\nT7 M6\nG0 Z5", [(7, 4, 20.0)]),
        (5, 0.0, "G92 Z0\nG0 Z5\nT7 M6\nG0 Z5", [(7, 4, 20.0)]),  # ganz ohne G43
        (5, 50.0, "G92 Z0\nG49\nG0 Z5", [(5, 3, 50.0)]),
        (5, 0.0, "G92 Z0\nG43\nG0 Z5", [(5, 3, -50.0)]),  # zu hoch
        # Was beim Nullen steckte, wusste niemand.
        (0, 0.0, "G92 Z0\nG0 Z5\nT7 M6\nG0 Z5", [(7, 4, None)]),
        (0, 0.0, "G92 Z0\nG0 Z5", []),
        (5, 0.0, "G92 Z0\nG0 Z5", []),
        (5, 50.0, "G92 Z0\nG0 Z5\nT7 M6\nG43\nG0 Z5", []),
        (5, 0.0, "G92 Z0\nT7 M6\nT5 M6\nG0 Z5", []),
    ],
)
def test_after_zeroing_every_tool_has_to_fit_the_new_zero_point(
    tmp_path: Path,
    in_spindle: int,
    offset_mm: float,
    text: str,
    found: list[tuple[int, int, float | None]],
) -> None:
    """# SAFETY: Ein „G92 Z0“ am Anfang schaltete die Prüfung der Längen für den Rest ab. Gemessen
    fuhr das zweite Werkzeug 25 mm unter die Oberseite, im Eilgang."""
    _, summary = _interpret(tmp_path, f"{text}\nM2\n", start=_holding(in_spindle, offset_mm))

    assert [
        (other.number, other.line, other.deeper_mm and round(other.deeper_mm, 6))
        for other in summary.zeroed_otherwise
    ] == found
    assert (summary.wrong_lengths, summary.uncompensated) == ((), ())


@pytest.mark.parametrize(
    "text",
    [
        "G10 L20 P2 Z0\nG0 Z5",  # ein anderes System
        "G92 Z0\nG92.1\nG0 Z5",
        "G92 Z0\nG52 Z0\nG0 Z5",
        "G92 Z0\nG92.2\nG0 Z5",
        "G92 X0 Y0\nG0 Z5",
        # G10 L20 ändert hier gar nichts: Die Null liegt durch G92 schon da. Ohne die Verschiebung
        # gilt wieder die, die jemand vorher gesetzt hat.
        "G92 Z0\nG10 L20 P1 Z0\nG52 Y0 Z0\nG0 Z5",
        "G92 Z0\nG10 L20 P0 Z0\nG91 G0 Z1\nG90\nG92.1\nG0 Z5",
        "G92 Z0\nG10 L2 P1 Z-3\nG0 Z5",
    ],
)
def test_where_the_program_does_not_zero_the_usual_rules_apply(tmp_path: Path, text: str) -> None:
    """# SAFETY: Ohne Längenkorrektur weiß nur der Bediener, ob der alte Nullpunkt passt."""
    _, summary = _interpret(tmp_path, f"{text}\nM2\n", start=_holding(5, 0.0))

    assert [tool.number for tool in summary.uncompensated] == [5]
    assert summary.zeroed_otherwise == ()


@pytest.mark.parametrize(
    "text",
    [
        "G92 Z0\nG0 Z5\nG92 Z20\nG0 Z5",
        "G92 Z0\nG92.2\nG92.3\nG0 Z5",
        "G10 L20 P1 Z0\nG92 Z0\nG52 Z0\nG0 Z5",
        "G92 Z0\nG10 L20 P1 Z0\nG0 Z9\nG10 L20 P1 Z0\nG0 Z5",
        "G91 G0 Z5\nG90\nG92 Z0\nG0 Z5",
    ],
)
def test_a_zero_point_counted_from_the_start_needs_no_length(tmp_path: Path, text: str) -> None:
    """Jemand hat die Spitze dorthin gestellt. Danach fragt der Dialog, nicht nach der Länge."""
    _, summary = _interpret(tmp_path, f"{text}\nM2\n", start=_holding(5, 0.0))

    assert (summary.uncompensated, summary.zeroed_otherwise) == ((), ())
    assert summary.zero_from_start_line is not None


def test_a_zero_point_belongs_to_its_own_system() -> None:
    """# SAFETY: Danach in G55 zählt, was dort jemand gesetzt hat."""
    text = ProgramText(b"G10 L20 P1 Z0\nG55\nG0 Z5\nG54\nG0 Z5")
    start = StartState(tool=5, spindle=ToolData(5, 50.0, 6.0))
    recorder = make_recorder(text=text, start=start)
    for line in (2, 3):
        begin_line(recorder, line)
        choose_system(recorder, 2)
    recorder.straight_traverse(*inches(0.0, 0.0, 5.0), *(0.0,) * 6)
    assert [tool.line for tool in recorder.finish().uncompensated] == [3]

    again = make_recorder(text=text, start=start)
    begin_line(again, 5)
    again.straight_traverse(*inches(0.0, 0.0, 5.0), *(0.0,) * 6)
    assert again.finish().uncompensated == ()


def test_the_systems_a_program_works_in_are_known() -> None:
    """Danach richtet sich, was der Bediener mit einem Start bestätigt, und welchen Nullpunkt der
    Dialog zeigt. Was nur in Maschinenkoordinaten fährt oder in Schritten, zählt nicht."""
    text = ProgramText(
        b"G53 G0 Z0\nG91 G0 X5\nG90\nG55\nG0 X10\nG56\nG53 G0 Z0\nG54\nG0 X1\nG55 X2"
    )
    start = StartState(offsets=Offsets(3))
    recorder = make_recorder(text=text, start=start)
    systems = {4: 2, 6: 3, 8: 1, 10: 2}
    for line in range(1, 11):
        begin_line(recorder, line)
        if line in systems:
            choose_system(recorder, systems[line])
        if line in {1, 2, 5, 7, 9, 10}:
            recorder.straight_traverse(*inches(float(line), 0.0, 0.0), *(0.0,) * 6)
    summary = recorder.finish()
    assert summary.systems == (_passes(2, 5, is_chosen=True), _passes(1, 9, is_chosen=True))


def _passes(system: int, line: int, *, is_chosen: bool) -> SystemUse:
    """In diesem System fährt es nur im Eilgang und nur in X."""
    return SystemUse(system, line, is_chosen, axes=(0,), cuts=False)


def _cuts_of(lines: str) -> dict[int, bool]:
    """Fahre das und nenne je System, ob es dort fräst."""
    return {use.system: use.cuts for use in _systems_after(lines)}


def _systems_after(lines: str, shift: float = 0.0) -> tuple[SystemUse, ...]:
    return _summary_after(lines, (0.0, 0.0, shift)).systems


def _summary_after(lines: str, starts_with: Vector = (0.0, 0.0, 0.0)) -> Summary:
    return _Machine(lines, starts_with).run()


class _Machine:
    """Fährt ein paar G-Codes und meldet sie dem Aufzeichner wie LinuxCNC. Alle Nullpunkte liegen
    bei 0, und dort steht auch das Werkzeug."""

    def __init__(self, lines: str, shift: Vector) -> None:
        self.program = [line.strip() for line in lines.split(";")]
        text = ProgramText("\n".join(self.program).encode())
        start = StartState((0.0, 0.0, 0.0), Offsets(1, g92=shift))
        self.recorder = make_recorder(text=text, start=start)
        self.at, self.touched = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
        self.shift, self.suspended, self.in_steps = [*shift], [0.0, 0.0, 0.0], False

    def run(self) -> Summary:
        for number, line in enumerate(self.program, start=1):
            begin_line(self.recorder, number, distance_mode=910 if self.in_steps else 900)
            words = line.split()
            if words[0] in {"G90", "G91"}:
                self.in_steps = words.pop(0) == "G91"
            if words and words[0] in {"G54", "G55"}:
                choose_system(self.recorder, int(words.pop(0)[1:]) - 53)
            if words:
                self._carry_out(number, *words)
        return self.recorder.finish()

    def _carry_out(self, number: int, code: str, *words: str) -> None:
        recorder = self.recorder
        if code in {"G0", "G1"}:
            self._goes(words)
            self._tells(recorder.straight_feed if code == "G1" else recorder.straight_traverse)
        elif code == "G53":
            self._goes(words[1:], from_places=(0.0, 0.0, 0.0))
            self._tells(recorder.straight_traverse)
        elif code == "G28":
            for axis in ["XYZ".index(word[0]) for word in words] or range(3):
                self.at[axis] = 100.0
            self._tells(recorder.straight_traverse)
        elif code == "G38.2":
            self._goes(words)
            self.touched = [*map(sub, self.at, self.shift)]
            self._tells(recorder.straight_probe)
        elif code == "G2":
            self._goes(words[:2])
            x, y, z = map(sub, self.at, self.shift)
            arc_to(recorder, (x, y, z), (x, y + 5.0), -1)
        elif code == "M6":
            begin_line(recorder, -1)
            self.at[2] = 100.0
            self._tells(recorder.straight_traverse)
            begin_line(recorder, number)  # Danach geht derselbe Satz weiter.
        elif code.startswith(("G52", "G92", "G[90+2]")):
            self._shifts(code, words)
            recorder.set_g92_offset(*inches(*self.shift), *(0.0,) * 6)

    def _goes(self, words: Iterable[str], from_places: Sequence[float] | None = None) -> None:
        begins = self.at if self.in_steps else from_places or self.shift
        for axis, value in self._read(words):
            self.at[axis] = begins[axis] + value

    def _shifts(self, code: str, words: Iterable[str]) -> None:
        if code == "G92.2":
            self.suspended = self.shift if any(self.shift) else self.suspended
        elif code == "G92.3":
            self.shift = self.suspended if any(self.suspended) else self.shift
        if code in {"G92.1", "G92.2"}:
            self.shift = [0.0, 0.0, 0.0]
        for axis, value in self._read(words):
            self.shift[axis] = value if code == "G52" else self.at[axis] - value

    def _read(self, words: Iterable[str]) -> Iterator[tuple[int, float]]:
        """Lies „X5“ und „Z[#5063+3]“, also die Stelle, an der es etwas berührt hat. „#5420“ ist
        die, an der es steht."""
        here = map(sub, self.at, self.shift)
        known = {f"#542{axis}": place for axis, place in enumerate(here)}
        known |= {f"#506{axis}": place for axis, place in enumerate(self.touched, start=1)}
        for word in words:
            parts = word[1:].strip("[]").split("+")
            values = [known[part] if part in known else float(part) for part in parts]
            yield "XYZ".index(word[0]), sum(values)

    def _tells(self, move: Callable[..., None]) -> None:
        move(*inches(*map(sub, self.at, self.shift)), *(0.0,) * 6)


@pytest.mark.parametrize(
    ("lines", "cuts"),
    [
        ("G0 X10 Y30; G0 Z5; G1 Z-2; G0 Z20", {1: True}),
        # Zuerst nach oben, im Eilgang oder nicht. Gefräst wird erst in G55.
        ("G0 Z20; G55; G0 X10 Y30; G0 Z5; G1 Z-2; G0 Z20", {1: False, 2: True}),
        ("G1 Z20; G55; G0 X10 Y30; G0 Z5; G1 Z-2; G0 Z20", {1: False, 2: True}),
        # Wie tief es dabei steht, sagt die Maschine. Über Z in G54 sieht dann niemand etwas.
        ("G0 Z99; G53 G0 Z-5; G1 X5; G55; G0 X10 Y30 Z5; G1 Z-2", {1: False, 2: True}),
        # Steht das Werkzeug ganz oben, geht es dabei nach unten.
        ("G1 Z-20; G55; G0 X10 Y30; G0 Z-35; G1 Z-42; G0 Z-20", {1: False, 2: True}),
        # Auch langsam zieht es das Werkzeug dabei nur heraus.
        ("G0 X10 Y30 Z50; G0 Z5; G1 Z20; G55; G0 X10 Y30 Z5; G1 Z-2", {1: False, 2: True}),
        ("G0 X10 Y30 Z50; G0 Z5; G1 Z20; G55; G0 X10 Y30 Z30; G1 Z8", {1: False, 2: True}),
        ("G0 Z20; G1 X50 Y50; G55; G0 X10 Y30; G0 Z5; G1 Z-2; G0 Z20", {1: False, 2: True}),
        ("G0 Z20; G2 X9 Y0 I5; G55; G0 X10 Y30; G0 Z5; G1 Z-2; G0 Z20", {1: False, 2: True}),
        # In zwei Stufen an das Teil heran, und dann erst nach G55 (B-175).
        ("G0 Z18; G1 Z12; G55; G0 X10 Y30; G0 Z5; G1 Z-2; G0 Z20", {1: False, 2: True}),
        ("G1 Z18; G1 X5 Y5; G1 Z12; G1 X9; G55; G1 X10 Y30; G1 Z5; G1 Z-2", {1: False, 2: True}),
        # Liegt die Null auf dem Tisch, kommt es nie bis zu ihr. Dann genügt, dass es tiefer geht.
        ("G0 X10 Y30 Z30; G1 Z12; G0 Z30; G55; G0 X10 Y30 Z30; G1 Z8", {1: True, 2: True}),
        ("G0 Z30; G55; G0 X10 Y30 Z30; G1 Z8", {1: False, 2: True}),
        ("G0 Z30; G1 X50 Y50; G55; G0 X10 Y30 Z30; G1 Z8", {1: False, 2: True}),
        # Genau auf der Null zählt auch, eine Handbreit darüber nicht.
        ("G0 X10 Y30 Z5; G1 Z0; G0 Z5; G55; G0 X10 Y30 Z5; G1 Z0.1", {1: True, 2: False}),
        # Seine eigene Verschiebung zählt dabei mit, nach oben und nach unten.
        ("G52 Z20; G0 X10 Y30 Z5; G1 Z-2; G52 Z0; G55; G0 X10 Y30 Z5; G1 Z-2", {1: True, 2: True}),
        ("G52 Z-9; G0 X10 Y30 Z9; G1 Z5; G52 Z0; G55; G0 X10 Y30 Z5; G1 Z-2", {1: False, 2: True}),
        # Am Ende parkt es in G54, gleich wie, und in welcher Höhe.
        ("G55; G0 X10 Y30 Z5; G1 Z-2; G0 Z20; G54; G0 X0 Y0", {2: True, 1: False}),
        ("G55; G0 X10 Y30 Z5; G1 Z-2; G0 Z20; G54; G1 X0 Y0", {2: True, 1: False}),
        ("G55; G0 X10 Y30 Z5; G1 Z-2; G0 Z20; G54; G1 X0 Y0 Z15", {2: True, 1: False}),
        ("G55; G0 X10 Y30 Z5; G1 Z-2; G54; G0 Z20; G1 X0 Y0", {2: True, 1: False}),
        ("G55; G0 X10 Y30 Z5; G1 Z-2; G53 G0 Z90; G54; G1 X0 Y0", {2: True, 1: False}),
        ("G55; G0 X10 Y30 Z5; G1 Z-2; G91 G28 Z0; G90 G54; G1 X0 Y0", {2: True, 1: False}),
        ("G55; G0 X10 Y30 Z5; G1 Z-2; M6; G54; G1 X0 Y0", {2: True, 1: False}),
        # Von der Seite ins Teil, ohne dass es davor im Vorschub nach unten geht.
        (
            "G0 X-9 Y0 Z-1; G1 X99; G0 Z20; G55; G0 X-9 Y0 Z-1; G2 X9 Y0 I9; G0 Z20",
            {1: True, 2: True},
        ),
        # Es kennt nur die eine Höhe. Dann fräst es wohl dort.
        ("G0 X-9 Y0 Z-1; G1 X99; G53 G0 Z90", {1: True}),
        # Es fährt im Vorschub an, bevor es selbst eine Höhe wählt.
        ("G1 X50 Y50; G55; G0 X10 Y30; G0 Z5; G1 Z-2", {1: False, 2: True}),
        ("G1 X50 Y50; G0 Z20; G55; G0 X10 Y30; G0 Z5; G1 Z-2", {1: False, 2: True}),
        # Es wählt nie eine, oder erst beim Wegfahren. Dann fräst es, wo Z von Hand steht.
        ("G1 X10 Y10; G1 X20", {1: True}),
        ("G1 X10 Y10; G1 X20; G0 Z20", {1: True}),
        # Nach X und Y in Maschinenkoordinaten hat er von G54 nur die Höhe gesehen.
        ("G53 G0 X10 Y30; G0 Z5; G1 Z-2", {1: True}),
        ("G0 X10 Y30 Z5; G91 G1 Z-7", {1: True}),
        # X und Y stammen aus G54, die Höhe aus G55. Was davon er gesehen hat, weiß niemand.
        ("G0 X10 Y30; G55; G0 Z5; G1 Z-2", {1: False, 2: False}),
        ("G0 X10 Y30 Z5; G1 Z-2; G1 X20 Y5; G55; G1 Z-3", {1: True, 2: False}),
        # In G55 war es schon einmal. Diesmal kommt die Höhe aber aus G54.
        (
            "G0 X10 Y30 Z5; G1 Z-2; G55; G0 X10 Y30 Z5; G54; G0 X10 Y30 Z5; G1 Z-2; G55; G1 X20 Y5",
            {1: True, 2: False},
        ),
        # Eine Fahrt, die nirgends hinführt, zeigt auch nichts.
        ("G0 Z20; G1 Z20; G55; G0 X10 Y30 Z5; G1 Z-2", {1: False, 2: True}),
    ],
)
def test_where_a_program_cuts_is_known(lines: str, cuts: dict[int, bool]) -> None:
    """# SAFETY: Nur dort hat er gesehen, wo die Null liegt. Ein Programm für G55 fuhr in G54 nur
    hoch. Danach galt G54 als bestätigt, und das nächste lief dort still 4 mm zu tief (B-167)."""
    assert _cuts_of(lines) == cuts


@pytest.mark.parametrize("up", ["G53 G0 Z90", "G91 G28 Z0; G90", "G28", "M6"])
def test_a_height_of_the_machine_is_not_one_of_the_program(up: str) -> None:
    """# SAFETY: Erst fährt es in G54 hoch, dann in eine Höhe, für die kein Nullpunkt zählt, und in
    der weiter. Vom Teil in G54 hat dabei niemand etwas gesehen (B-167)."""
    assert _cuts_of(f"G0 Z20; {up}; G1 X50 Y50; G55; G0 X10 Y30 Z5; G1 Z-2") == {1: False, 2: True}
    assert _cuts_of(f"G55; G0 X10 Z5; G1 Z-2; {up}; G54; G1 X0 Y0") == {2: True, 1: False}
    # Auch wenn die Höhe der Maschine unter der liegt, auf der es in G54 schon stand.
    assert _cuts_of(f"G0 Z120; {up}; G1 X50 Y50; G55; G0 X10 Y30 Z5; G1 Z-2") == {1: False, 2: True}
    assert _cuts_of(f"G0 Z120; {up}; G1 X50 Y50; G55; G0 X10 Y30 Z30; G1 Z8") == {1: False, 2: True}
    # Von ihr aus geht es in G54 zwar hinunter. Aber dort ist es die erste Höhe, noch kein Schnitt.
    assert _cuts_of(f"{up}; G1 X50 Y50 Z20; G55; G0 X10 Y30 Z30; G1 Z8") == {1: False, 2: True}
    # Und was darunter im Vorschub fuhr, ist dadurch noch nicht tief.
    assert _cuts_of(f"G0 Z20; G1 X50 Y50; {up}; G55; G0 X10 Y30 Z5; G1 Z-2") == {1: False, 2: True}
    # Kommt es sonst nirgends hin, fräst es wohl dort, wo Z von der Maschine steht.
    assert _cuts_of(f"G0 X10 Y30; {up}; G0 X5 Y5; G1 X50 Y50") == {1: True}


ALL_AXES = (0, 1, 2)
CUT = "G0 X10 Y30 Z5; G1 Z-2; G0 Z5"


@pytest.mark.parametrize(
    ("lines", "axes", "shift"),
    [
        # Als Null gilt, wo das Werkzeug beim Start steht, auch wenn es danach selbst aufräumt.
        (f"G92 X-50 Y-10 Z-5; {CUT}", ALL_AXES, (50.0, 10.0, 5.0)),
        (f"G92 X-50 Y-10 Z-5; {CUT}; G92.1", ALL_AXES, (50.0, 10.0, 5.0)),
        (f"G92 Z-5; {CUT}", (2,), (0.0, 0.0, 5.0)),
        # Oder eine Stelle der Maschine oder in G54. Woher das Werkzeug kam, ist gleichgültig.
        (f"G53 G0 X50 Y10; G92 X0 Y0; {CUT}", (0, 1), (50.0, 10.0, 0.0)),
        ("G0 X50; G92 X0; G1 X5", (0,), (50.0, 0.0, 0.0)),
        (f"{CUT}; G92 X0 Y0; {CUT}; G92.1", (0, 1), (10.0, 30.0, 0.0)),
        # Oder eine angetastete, absolut oder in Schritten. Wo die liegt, weiß noch niemand.
        ("G0 X10 Y30 Z5; G38.2 Z-7; G92 Z0; G1 X5", (2,), None),
        ("G0 X10 Y30 Z5; G91 G38.2 Z-7; G90; G92 Z0; G1 X5; G92.1", (2,), None),
        ("G0 X10 Y30 Z5; G38.2 Z-7; G0 Z[#5063+3]; G92 Z3; G1 X5", (2,), None),
        ("G0 X10 Y30 Z5; G38.2 Z-7; G52 X60", ALL_AXES, None),
        # „Hier ist null“ geht auch so.
        ("G91 G0 X50; G90; G52 X[#5420]; G1 X5", (0,), (50.0, 0.0, 0.0)),
        # Auch wenn dort schon ein Nullpunkt liegt. Einen anderen gibt es ja auch noch.
        (f"G92 X0 Y0 Z0; {CUT}", ALL_AXES, (0.0, 0.0, 0.0)),
        ("G92 Y0; G0 X5", (1,), (0.0, 0.0, 0.0)),
        # Was berechnet ist, steht nicht da.
        ("G[90+2] X-50; G1 X5", (0,), (50.0, 0.0, 0.0)),
        # Damit fräst es selbst nicht mehr. Sie ist also für das nächste (B-184).
        ("G52 X60", ALL_AXES, (60.0, 0.0, 0.0)),
        ("G52 X60; G53 G0 Z0", ALL_AXES, (60.0, 0.0, 0.0)),
        (f"{CUT}; G52 X60; G0 Z20", ALL_AXES, (60.0, 0.0, 0.0)),
        (f"{CUT}; {CUT}; G52 X60; G0 X0 Y0", ALL_AXES, (60.0, 0.0, 0.0)),
        (f"{CUT}; G52 X60; G55; G0 X0 Y0", ALL_AXES, (60.0, 0.0, 0.0)),
        (f"{CUT}; G0 X1; G52 Y30", ALL_AXES, (0.0, 30.0, 0.0)),
        (f"G92 Z-5; {CUT}; G52 X60", ALL_AXES, (60.0, 0.0, 5.0)),
    ],
)
def test_a_program_that_zeroes_itself_is_known(
    lines: str, axes: tuple[int, ...], shift: Vector | None
) -> None:
    """# SAFETY: Für den Bediener ist das vielleicht der Nullpunkt, der von da an gilt. Das nächste
    Programm weiß davon nichts und fuhr 50 mm daneben, nach dem Antasten 5 mm zu tief (B-178,
    B-183)."""
    lasting = _summary_after(lines).lasting_shift
    assert lasting is not None and lasting.axes == axes
    assert lasting.shift == (None if shift is None else pytest.approx(shift))


@pytest.mark.parametrize("lines", ["G52 X60", f"G52 X60; {CUT}; G52 X60"])
def test_a_file_that_sets_the_same_shift_once_more_means_it(lines: str) -> None:
    """# SAFETY: „G52 X60“ gilt noch von vorher, und seine Datei für das zweite Teil setzt es noch
    einmal. Dabei ändert sich nichts, und trotzdem rechnet er danach damit."""
    lasting = _summary_after(lines, (60.0, 0.0, 0.0)).lasting_shift
    assert lasting is not None and lasting.axes == ALL_AXES
    assert lasting.shift == pytest.approx((60.0, 0.0, 0.0))


@pytest.mark.parametrize(
    "lines",
    [
        # Auch wenn die letzte Verschiebung stehen bleibt.
        f"G52 X60; {CUT}; G52 X120; {CUT}",
        f"{CUT}; {CUT}; G52 X60; {CUT}; G0 X1; G52 X0; G0 X5",
        f"{CUT}; {CUT}; G52 X60; G0 X10 Y30 Z5; G1 Z-2; G0 Z20",
        # Eine berechnete auch, solange dabei niemand fragt, wo das Werkzeug steht.
        f"G52 X[60+0]; {CUT}",
        # Beim Wechsel des Systems nennt LinuxCNC sie noch einmal.
        f"G52 X60; {CUT}; G55; G53 G0 Z90",
        "G52 X60; G52 X0",
        "G38.2 Z-7; G0 Z5",
        "G52 X60; G92.2",
        "G53 G0 Z90",
        CUT,
    ],
)
@pytest.mark.parametrize("starts_with", [(0.0, 0.0, 0.0), (60.0, 0.0, 0.0)])
def test_copies_of_its_own_are_no_zero_point_for_the_next(lines: str, starts_with: Vector) -> None:
    """Sonst käme nach jedem Programm mit zwei Teilen eine Frage. Was schon beim Start galt, hat es
    nicht gesetzt."""
    assert _summary_after(lines, starts_with).lasting_shift is None


@pytest.mark.parametrize(
    ("text", "may"),
    [
        ("G21 G90\nG92 X0 Y0\nM2", True),
        ("g 092 x0", True),
        ("G17G92.0Z0", True),
        ("N10 G52 X60", True),
        ("G[90+2] X0", True),
        ("G#1 X0", True),
        ("M98 P100", True),
        ("o<two> call [1]", True),
        ("(nullt mit G92)", True),
        # Zum Warmlaufen, und so beginnen viele.
        ("G21 G90 G92.1\nM3 S5000\nG4 P600", False),
        ("G92.2\nG920 X1\nM980\nG1 X52 Y92 F1200", False),
    ],
)
def test_without_a_preview_the_text_tells_whether_it_may_shift(text: str, may: bool) -> None:
    assert may_shift(text.encode()) is may


def test_a_computed_choice_of_a_system_is_no_zeroing() -> None:
    """LinuxCNC nennt dabei die Verschiebung noch einmal. Sie ist dieselbe wie davor."""
    recorder = make_recorder(text=ProgramText(b"G#1 X5"))
    choose_system(recorder, 2)
    recorder.straight_traverse(*inches(5.0, 0.0, 0.0), *(0.0,) * 6)
    assert recorder.finish().lasting_shift is None


def test_only_the_axes_that_go_to_a_place_of_the_system_count() -> None:
    """Nach X und Y in Maschinenkoordinaten hat er von G54 nur die Höhe gesehen."""
    (use,) = _systems_after("G53 G0 X10 Y30; G0 Z5; G1 Z-2")
    assert (use.axes, use.cuts) == ((2,), True)
    vices = _systems_after("G0 X10; G55; G0 X10 Y30 Z5; G1 Z-2; G54; G0 Y5")
    assert {use.system: (use.axes, use.cuts) for use in vices} == {
        1: ((0, 1), False),
        2: ((0, 1, 2), True),
    }


@pytest.mark.parametrize(
    ("lines", "uses"),
    [
        # Mit eigener Null ist gleichgültig, wo G54 liegt. Gesehen hat er davon auch nichts.
        (f"G92 X-50 Y-10 Z-5; {CUT}", {}),
        (f"G92 X0 Y0 Z0; {CUT}", {}),
        (f"G92 X-50 Y-10 Z-5; {CUT}; G54 X5; G92.3; {CUT}", {}),
        (f"G92 X-50 Y-10 Z-5; G92.2; G92.3; {CUT}", {}),
        # Z nullt es selbst, X und Y nicht.
        (f"G92 Z-5; {CUT}", {1: ((0, 1), (0, 1))}),
        # Danach nimmt es das zurück, in einer Achse oder ganz.
        (f"G92 X-50 Y-10 Z-5; {CUT}; G92.1; G0 X0 Y0", {1: ((0, 1), ())}),
        (f"G92 X-50 Y-10 Z-5; {CUT}; G92.2; {CUT}", {1: (ALL_AXES, ALL_AXES)}),
        (f"G92 X0 Y0 Z0; {CUT}; G92.1; {CUT}", {1: (ALL_AXES, ALL_AXES)}),
        (f"G92 X0 Y0; {CUT}; G52 X0; {CUT}", {1: ((0, 2), (0, 2))}),
        # In G55 führt dieselbe Verschiebung woandershin.
        (f"G92 X-50 Y-10 Z-5; {CUT}; G55; {CUT}", {2: (ALL_AXES, ALL_AXES)}),
        (f"G92 X-50 Y-10 Z-5; G92.2; G55; G92.3; {CUT}", {2: (ALL_AXES, ALL_AXES)}),
        # Vor dem Nullen fährt es in G54 nur an, im Eilgang oder nicht (B-185).
        (f"G0 X10 Y30; G92 X0 Y0; {CUT}", {1: (ALL_AXES, (2,))}),
        (f"G0 X10 Y30; G0 Z10; G53 G0 Z3; G92 Z0; {CUT}", {1: (ALL_AXES, (0, 1))}),
        (f"G0 X10 Y30 Z30; G1 Z10; G53 G0 Z3; G92 Z0; {CUT}", {1: (ALL_AXES, (0, 1))}),
        (f"G0 Z10; G92 X0 Y0 Z0; {CUT}", {1: ((2,), ())}),
        # Danach fräst es noch eines ohne eigene Null, und dabei sieht er G54.
        (f"{CUT}; G0 X50; G92 X0; {CUT}", {1: (ALL_AXES, ALL_AXES)}),
        # Antasten ist kein Fräsen, auch wenn es unter die Null sucht (B-183).
        ("G0 X10 Y30 Z5; G38.2 Z-7; G92 Z0; G0 X5 Z5; G1 Z-2", {1: (ALL_AXES, (0, 1))}),
        ("G0 X10 Y30 Z5; G91 G38.2 Z-7; G90; G92 Z0; G1 Z-2", {1: (ALL_AXES, (0, 1))}),
        ("G0 X10 Y30 Z5; G38.2 Z-7; G0 Z5", {1: (ALL_AXES, ())}),
        # Und wo es nach dem Messwert hinfährt, hängt an keinem Nullpunkt.
        ("G0 X10 Y30 Z5; G38.2 Z-7; G0 Z[#5063+3]; G1 X5", {1: (ALL_AXES, (0, 1))}),
        ("G0 X10 Y30 Z5; G38.2 Z-7; G1 X5", {1: (ALL_AXES, (0, 1))}),
        ("G0 X10 Y30 Z5; G38.2 Z-7; G0 Z5; G1 Z-2", {1: (ALL_AXES, ALL_AXES)}),
    ],
)
def test_where_a_program_has_zeroed_itself_no_zero_point_counts(
    lines: str, uses: dict[int, tuple[tuple[int, ...], tuple[int, ...]]]
) -> None:
    """# SAFETY: Sonst gälte G54 als gesehen, und gefräst hat es am Teil von heute (B-178). Genannt
    sind je System die Achsen, die es darin fährt, und die, mit denen es darin fräst."""
    found = _summary_after(lines).systems
    assert {use.system: (use.axes, use.cut_axes) for use in found} == uses


def test_the_shortcut_for_long_programs_sees_no_cut_too_many(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ein Programm hat Millionen von Sätzen. Steht fest, was es in einem System tut, sieht die
    Vorschau dort nicht mehr jeden an. # SAFETY: Dass ihr dabei ein Schnitt entgeht, kostet eine
    Frage. Einer zu viel, und es kommt keine."""
    dice = random.Random(8)
    lines = (
        *("G54", "G55", "G92.1", "G52 Z-4", "G52 Z3", "G53 G0 Z90", "G91 G28 Z0", "G90", "M6"),
        *("G52 X60", "G52 X0"),
        *("G0 X10 Y30", "G0 Z5", "G1 Z-2", "G1 X20 Y5", "G1 Z20", "G0 X10 Y30 Z5", "G1 X5 Z-3"),
    )
    programs = ["; ".join(dice.choices(lines, k=dice.randint(4, 30))) for _ in range(400)]
    quickly = [_summary_after(program, (0.0, 0.0, -4.0)) for program in programs]

    def never_rests(recorder: Recorder, name: str, value: object) -> None:
        object.__setattr__(recorder, name, None if name == "_nothing_new_in" else value)

    monkeypatch.setattr(Recorder, "__setattr__", never_rests)
    seen_whole = 0
    for program, summary in zip(programs, quickly, strict=True):
        found, whole = summary.systems, _summary_after(program, (0.0, 0.0, -4.0))
        exactly = whole.systems
        assert summary.lasting_shift == whole.lasting_shift, program
        assert [replace(use, cuts=True, not_cut=()) for use in found] == [
            replace(use, cuts=True, not_cut=()) for use in exactly
        ], program
        for one, other in zip(found, exactly, strict=True):
            assert {*one.cut_axes} <= {*other.cut_axes}, program
        seen_whole += found == exactly
    assert seen_whole > 390


def test_an_arc_cuts() -> None:
    recorder = make_recorder(text=ProgramText(b"G2 X10 Y0 I5"))
    arc_to(recorder, (10.0, 0.0, 0.0), (5.0, 0.0), -1)
    (use,) = recorder.finish().systems
    assert (use.cuts, use.axes) == (True, (0, 1))


@pytest.mark.parametrize("text", [b"G0 X5", b"G55\nG0 X5"])
def test_a_program_works_where_the_machine_is_unless_it_chooses(text: bytes) -> None:
    recorder = make_recorder(text=ProgramText(text), start=StartState(offsets=Offsets(2)))
    last = 1 + text.count(b"\n")
    for line in range(1, last + 1):
        begin_line(recorder, line)
    recorder.straight_traverse(*inches(5.0, 0.0, 0.0), *(0.0,) * 6)
    # Auch wer G55 noch einmal wählt, hat selbst gewählt.
    assert recorder.finish().systems == (_passes(2, last, is_chosen=last == 2),)


def test_a_computed_choice_is_a_choice() -> None:
    """„G#1“ nennt kein System, aber hinterher gilt ein anderes als beim Start."""
    recorder = make_recorder(text=ProgramText(b"G#1\nG0 X5"))
    begin_line(recorder, 1)
    choose_system(recorder, 2)
    begin_line(recorder, 2)
    recorder.straight_traverse(*inches(5.0, 0.0, 0.0), *(0.0,) * 6)
    assert recorder.finish().systems == (_passes(2, 2, is_chosen=True),)


_DRILLS = 810
"""So nennt LinuxCNC die Bewegungsart G81."""


@pytest.mark.parametrize(
    ("line", "mode", "depth_counts"),
    [
        (b"X2", _DRILLS, True),
        (b"@5 ^30", _DRILLS, True),
        (b"X2", 0, False),
        (b"G0 X2", _DRILLS, False),
        (b"G91 X2", _DRILLS, False),
        (b"M8", _DRILLS, False),
    ],
)
def test_a_drilling_cycle_goes_on_without_naming_its_depth(
    line: bytes, mode: int, depth_counts: bool
) -> None:
    """# SAFETY: Nach G55 oder einem Werkzeugwechsel bohrt „X2“ mit dem anderen Nullpunkt und der
    anderen Länge weiter. Nach beidem fragte niemand, weil dort kein Z steht."""
    start = StartState(tool=5, spindle=TOOLS[0])
    text = ProgramText(b"G81 X1 Z-5 R2\nT7 M6\n" + line)
    recorder = make_recorder(text=text, start=start, tools={1: TOOLS[1]})
    begin_line(recorder, 2, motion_mode=_DRILLS)
    recorder.change_tool(1)
    begin_line(recorder, 3, motion_mode=mode)
    recorder.straight_traverse(*inches(2.0, 0.0, 0.0), *(0.0,) * 6)
    assert bool(recorder.finish().uncompensated) is depth_counts


def test_choosing_a_system_keeps_a_zero_point_set_with_g92() -> None:
    """# SAFETY: LinuxCNC meldet dabei dieselbe Verschiebung noch einmal. Danach galt der Nullpunkt
    nicht mehr als mit T5 gesetzt, und T7 kam ohne ein Wort 20 mm tiefer."""
    text = ProgramText(b"G92 Z0\nG55\nT7 M6\nG0 Z5")
    start = StartState(tool=5, spindle=TOOLS[0])
    recorder = make_recorder(text=text, start=start, tools={1: TOOLS[1]})
    begin_line(recorder, 1)
    recorder.set_g92_offset(*(0.0,) * 9)
    begin_line(recorder, 2)
    choose_system(recorder, 2)
    begin_line(recorder, 3)
    recorder.change_tool(1)
    begin_line(recorder, 4)
    recorder.straight_traverse(*inches(0.0, 0.0, 5.0), *(0.0,) * 6)
    assert recorder.finish().zeroed_otherwise == (OtherZero(7, 4, 20.0),)


@pytest.mark.parametrize(
    ("zeroes", "asks_in_g55"),
    [
        # Von hier aus gilt das auch in G55: Beide Nullpunkte sind auf dieselbe Art gesetzt.
        (b"G92 Z0\nG4 P0", False),
        (b"G92 Z0\nG10 L20 P1 Z0", False),
        # Hier misst G92 von einem Nullpunkt aus, den das Programm gerade erst gesetzt hat. Über den
        # von G55 sagt das nichts.
        (b"G10 L20 P1 Z0\nG92 Z0", True),
        (b"G10 L20 P1 Z0\nG4 P0", True),
        # Beides zusammen verschiebt G55 zweimal. Dort passt dann gar nichts mehr.
        (b"G10 L20 P2 Z0\nG92 Z0", True),
        # Auch 9 mm höher zählt alles noch von der Stelle, an die jemand die Spitze gestellt hat.
        (b"G92 Z0\nG10 L20 P1 Z0\nG0 Z9\nG92 Z0", False),
    ],
)
def test_zeroing_twice_says_nothing_about_another_system(zeroes: bytes, asks_in_g55: bool) -> None:
    """# SAFETY: Ohne G43 kam T5 in G55 um seine ganze Länge zu tief, 50 mm, und niemand fragte."""
    text = ProgramText(zeroes + b"\nG0 Z5\nG55\nG0 Z5")
    recorder = make_recorder(text=text, start=StartState(tool=5, spindle=TOOLS[0]))
    last = zeroes.count(b"\n") + 4
    for line, height in ((n, float(n)) for n in range(1, last + 1)):
        begin_line(recorder, line)
        if line == last - 1:
            choose_system(recorder, 2)
        elif line in {3, last}:
            recorder.straight_traverse(*inches(0.0, 0.0, height), *(0.0,) * 6)
    lines = [tool.line for tool in recorder.finish().uncompensated]
    assert (last in lines or 5 in lines) is asks_in_g55


@pytest.mark.parametrize(
    ("text", "line", "feed_line"),
    [
        ("G0 X9\nM3\nG1 X10", 2, 2),
        # Auch ohne Schnitt: Der große Fräser vertrüge die Drehzahl des kleinen nicht.
        ("M4\nG4 P9\nM5", 1, None),
        ("M3 G0 X9\nS1000", 1, None),
        # Gilt keine, steht sie nur bis zum S. Auf sie wartet erst ein Vorschub (B-226).
        ("M3\nG0 X9\nS1000\nG1 X8", 1, None),
        ("M3\nG0 X9\nG1 X8\nM5\nM3\nG1 X7", 1, 1),
        # Dazwischen geschieht nichts. Das sperrte jeden Start nach einem Neustart (B-213).
        ("M4\nS1000\nG1 X9", None, None),
        ("M3 S1000\nG1 X9", None, None),
        ("S1000\nM3\nG1 X9", None, None),
        ("S1000 M3\nM5\nM3\nG1 X9", None, None),
        ("M5\nM8\nG0 X9", None, None),
        ("M3", None, None),
        # Ohne Spindel braucht es keine. Sonst wäre jedes Schleppmesser gesperrt.
        ("G1 X9", None, None),
        ("M3\nM5\nG1 X9", None, None),
    ],
)
def test_a_program_that_names_no_speed_takes_the_one_of_the_last(
    tmp_path: Path, text: str, line: int | None, feed_line: int | None
) -> None:
    """# SAFETY: LinuxCNC behält sie über das Ende hinaus. Der große Fräser liefe so schnell wie der
    kleine davor, und nach einem Neustart gar nicht."""
    summary = _interpret(tmp_path, f"F99 {text}\nM2\n")[1]
    assert (summary.spindle_speed_line, summary.spindle_speed_feed_line) == (line, feed_line)


@pytest.mark.parametrize(
    ("text", "slowest", "fastest", "standing"),
    [
        ("S900 M3\nG0 X9\nS1200\nG0 X8\nS600\nG1 X7\nS900", (600, 5), (1200, 3), None),
        ("S900\nM4\nG4 P1\nM5", (900, 1), (900, 1), None),
        # Jede zählt, auch wenn sich damit nichts zu drehen scheint. Vielleicht hat jemand die
        # Spindel von Hand eingeschaltet, oder sie dreht nur in einer Pause damit (B-287).
        ("S500\nG1 X9", (500, 1), (500, 1), None),
        ("M3 S500\nM0\nS9000\nG1 X9", (500, 1), (9000, 3), None),
        ("S7 M5\nG0 X1\nS5 M3\nS900\nG0 X9\nM5 S6", (5, 3), (900, 4), None),
        ("S0 M3\nG1 X9", None, None, 2),
        ("S0 M3\nG0 X9\nG1 Z9", None, None, 3),
        ("S900 M3\nG1 X9\nS0\nG1 X8\nG1 X7", (900, 1), (900, 1), 4),
        ("S0\nM5\nS900 M3\nG1 X9", (900, 3), (900, 3), None),
        ("S0 M5\nG1 X9", None, None, None),
        # Mit S0 anhalten, warten, weiter: Dabei schneidet nichts (B-213).
        ("S900 M3\nG1 X9\nS0\nM0\nS900\nG1 X8\nS0", (900, 1), (900, 1), None),
        # Eine von früher gilt für dieses Programm nicht als seine.
        ("M3\nG0 X9", None, None, None),
        ("G0 X9", None, None, None),
    ],
)
def test_every_speed_a_program_names_is_noticed(
    tmp_path: Path,
    text: str,
    slowest: tuple[float, int] | None,
    fastest: tuple[float, int] | None,
    standing: int | None,
) -> None:
    """# SAFETY: Was die Spindel nicht kann, ändert LinuxCNC still, und mit S0 steht sie."""
    summary = _interpret(tmp_path, f"F99 {text}\nM2\n")[1]
    assert summary.slowest_speed == (None if slowest is None else SpindleSpeed(*slowest))
    assert summary.fastest_speed == (None if fastest is None else SpindleSpeed(*fastest))
    assert summary.standing_spindle_line == standing


def test_a_calculated_speed_is_noticed_as_well(tmp_path: Path) -> None:
    """Welche es ist, sagt erst der Stand nach ihrer Zeile."""
    summary = _interpret(tmp_path, "#1=500\nF99 S#1\nG1 X9\nS900\nM2\n")[1]
    assert (summary.slowest_speed, summary.fastest_speed) == (
        SpindleSpeed(500.0, 2),
        SpindleSpeed(900.0, 4),
    )


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("M70\nS0\nM72\nM3\nG0 X9", 4),
        ("o<a> sub\nM73\nS0\no<a> endsub\no<a> call\nM3\nG0 X9", 6),
        ("M70\nS0\nM72\nM3 G4 P1\nS900\nG1 X9", 4),
        # Hier merkt sich das Programm nur, was es selbst verlangt hat.
        ("S900 M3\nM70\nG0 X9\nS0\nM0\nM72\nG1 X8", None),
        ("S0\nM70\nM3\nG0 X9\nM72", None),
        ("M70\nM72\nS900 M3\nG1 X9", None),
    ],
)
def test_a_speed_from_before_the_start_comes_back_after_s0(
    tmp_path: Path, text: str, line: int | None
) -> None:
    """# SAFETY: In der Vorschau gilt beim Start keine Drehzahl, auf der Maschine die letzte aus
    MDI. Nennt das Programm irgendwo ``S0`` und holt danach mit ``M72`` oder ``M73`` den Stand vom
    Start zurück, sah das wie sein eigenes ``S0`` aus, und niemand fragte (B-287)."""
    assert _interpret(tmp_path, f"F99 {text}\nM2\n")[1].spindle_speed_line == line


@pytest.mark.parametrize("in_a_loop", [False, True])
def test_the_preview_knows_when_linuxcnc_holds_a_move_back(in_a_loop: bool) -> None:
    """So meldet das echte Modul die letzte Fahrt mit Radiuskorrektur: nach dem M5, mit ihrer Zeile
    und dem Stand von danach."""
    text = ProgramText(b"S900 M3\nG41 D1\nG1 X9\nM5\nG40\nG1 X8")
    view = View()
    recorder = make_recorder(text=text, view=view)

    def cuts(x_mm: float) -> None:
        recorder.straight_feed(*inches(x_mm, 0.0, -1.0), *(0.0,) * 6)

    begin_line(recorder, 1)
    begin_line(recorder, 2, spindle=3, speed=900.0)
    view.is_compensating = True
    begin_line(recorder, 3, spindle=3, speed=900.0)
    begin_line(recorder, 4, spindle=3, speed=900.0)
    begin_line(recorder, 5, spindle=5, speed=900.0)
    recorder.next_line(state_of(3, spindle=5, speed=900.0))
    cuts(9.0)
    view.is_compensating = False
    begin_line(recorder, 6, spindle=5, speed=900.0)
    if in_a_loop:
        # Nichts ist mehr zurückgehalten. Zeile 3 kommt noch einmal, jetzt ohne Spindel.
        recorder.next_line(state_of(3, spindle=5, speed=900.0))
        cuts(5.0)
        begin_line(recorder, 6, spindle=5, speed=900.0)
    summary = recorder.finish()
    assert summary.spindle_off_lines == ((3,) if in_a_loop else ())
    assert summary.spindle_off_from_start_line is None


def test_a_move_held_back_belongs_to_the_spindle_of_its_line() -> None:
    """Mit Fräserradiuskorrektur kommt eine Fahrt erst, wenn LinuxCNC die nächsten gelesen hat, auch
    ein M5. Das Beispiel von Gmoccapy hätte sonst ohne Grund gefragt."""
    watch, reads, cuts = _watching(b"S900 M3\nG1 X9\nS0\nG1 X8\nM5\nG40")
    reads(1, 5, 0.0)
    reads(3, 3, 900.0)
    cuts(2, 3, 0.0)
    assert (watch.standing_line, watch.slowest) == (None, SpindleSpeed(900.0, 1))
    reads(5, 3, 0.0)
    cuts(4, 5, 0.0)
    assert (watch.standing_line, watch.off_lines) == (4, [])
    watch.catch_up()
    cuts(4, 5, 0.0)
    assert watch.off_lines == [4]


@pytest.mark.parametrize("passes", [1, 2])
def test_a_loop_reads_the_same_line_with_another_spindle(passes: int) -> None:
    """# SAFETY: „G41“, dann eine Schleife mit Kontur und „M5“ am Ende. Der zweite Durchgang fuhr
    mit stehender Spindel durch das Teil, denn seine Nummer liegt vor der des M5 (B-241)."""
    watch, reads, cuts = _watching(b"S900 M3\nG1 X1\nG1 X9\nG1 X8\nM5\nG40")
    reads(1, 5, 0.0)
    code = 3
    for _ in range(passes):
        reads(3, code, 900.0)
        reads(4, code, 900.0)
        cuts(3, code, 900.0)
        reads(5, code, 900.0)
        code = 5
    reads(6, 5, 900.0)
    cuts(4, 5, 900.0)
    assert watch.off_lines == ([] if passes == 1 else [3])


@pytest.mark.parametrize("waits_for_all", [False, True])
def test_every_pass_of_a_loop_counts_with_its_own_spindle(waits_for_all: bool) -> None:
    """# SAFETY: Im ersten Durchgang lief sie, im zweiten nicht mehr. Die Fahrten aus beiden kommen
    vielleicht erst danach an, oder die zweite, während LinuxCNC noch bei ihrer Zeile ist."""
    watch, reads, cuts = _watching(b"S900 M3\nG41\nG1 X9\nG1 X8\nM5\nG40")
    reads(1, 5, 0.0)
    for line in (3, 4, 5):
        reads(line, 3, 900.0)
    reads(3, 5, 900.0)
    if waits_for_all:
        reads(4, 5, 900.0)
    cuts(3, 5, 900.0)
    assert watch.off_lines == [3]


def test_in_a_loop_of_one_line_only_the_interpreter_knows_the_spindle() -> None:
    """# SAFETY: Das Modul nennt den Stand nur, wenn die Zeile wechselt. Hier hält der erste
    Durchgang die Spindel mit S0 an, und der letzte schaltet sie wieder ein."""
    view = View()
    text = b"S900 M3\nG41 D1\no1 repeat [2]\nG1 X#1 S#2\no1 endrepeat\nG40"
    recorder = make_recorder(text=ProgramText(text), view=view)
    begin_line(recorder, 1)
    begin_line(recorder, 2, spindle=3, speed=900.0)
    view.is_compensating = True
    begin_line(recorder, 4, spindle=3, speed=900.0)
    view.turns = 3, 0.0
    recorder.message(MARK)
    recorder.straight_feed(*inches(9.0, 0.0, -1.0), *(0.0,) * 6)
    begin_line(recorder, 6, spindle=3, speed=900.0)
    assert recorder.finish().standing_spindle_line == 4


def test_what_held_before_the_last_release_is_over() -> None:
    """Im ersten Durchgang fährt der Satz im Eilgang, und die Spindel steht noch. Danach läuft sie.
    Sonst fragte der Startdialog ohne Grund."""
    watch, reads, cuts = _watching(b"#1=0\nG41\nG#1 X9\n#1=1\nS900 M3\nG40")
    reads(3, 5, 0.0)
    reads(5, 5, 0.0)
    watch.end_line(3, 5, 0.0)
    reads(3, 3, 900.0)
    reads(5, 3, 900.0)
    cuts(3, 3, 900.0)
    assert (watch.off_from_start_line, watch.off_lines) == (None, [])


@pytest.mark.parametrize(
    ("work", "is_lost"),
    [
        ("S#1 M0", True),
        ("S#1 G4 P1", True),
        ("S#1 G1 X8", True),
        ("M66 P0 L3 Q1 S#1 M72", True),
        # Hier vergeht damit keine Zeit.
        ("S#1", False),
        ("S#1 M4", False),
    ],
)
@pytest.mark.parametrize("from_start", [False, True], ids=["S900", "vom Start"])
def test_a_calculated_speed_that_nobody_learns_is_noticed(
    work: str, is_lost: bool, from_start: bool
) -> None:
    """# SAFETY: Am Ende des Unterprogramms holt ``M73`` die alte zurück, bevor jemand sieht, welche
    herauskam. Hat die Spindel sie nicht, drehte sie so lange anders, und niemand fragte (B-290)."""
    program = ProgramText(f"{'M4' if from_start else 'S900 M3'}\nM73\n{work}".encode())
    before = 0.0 if from_start else 900.0
    watch = SpindleWatch(brings_speeds_back=True)
    for line, code, rpm in ((1, 5, 0.0), (2, 3, before), (3, 3, before)):
        watch.read(line, program.block(line) or Block(()), code, rpm, is_ahead=False)
    # Weiter geht es hinter dem Aufruf. Dort gilt schon wieder, was vor ihm galt.
    watch.read(9, Block(()), 3, before, is_ahead=False)
    assert watch.lost_speed_line == (3 if is_lost else None)
    # Folgt im Unterprogramm noch ein Satz, sagt er es.
    watch = SpindleWatch(brings_speeds_back=True)
    for line, code, rpm in ((1, 5, 0.0), (2, 3, before), (3, 3, before), (4, 3, 500.0)):
        watch.read(line, program.block(line) or Block(()), code, rpm, is_ahead=False)
    assert (watch.lost_speed_line, watch.slowest) == (None, SpindleSpeed(500.0, 3))


def test_a_calculated_speed_is_in_force_only_behind_its_block() -> None:
    """# SAFETY: Vor einer Pause gibt LinuxCNC frei, was es mit Radiuskorrektur zurückhielt, und das
    mitten im Satz. Dazu meldet es noch die alte Drehzahl. Sie galt als die berechnete, und das
    nächste Werkzeug lief mit der, die niemand kannte (B-288)."""
    watch, reads, cuts = _watching(b"S900 M3\nG1 X9\nG1 X8\nS[900+1] M1\nG1 X7\nT5 M6 M3\nG1 X6")
    reads(1, 5, 0.0)
    for line in (2, 3, 4):
        reads(line, 3, 900.0)
    cuts(2, 3, 900.0, following=3)
    cuts(3, 3, 901.0, following=5)
    reads(5, 3, 901.0)
    cuts(5, 3, 901.0, following=6)
    reads(6, 3, 901.0)
    watch.change_tool(is_another=True)
    reads(7, 3, 901.0)
    cuts(7, 3, 901.0, following=8)
    assert (watch.slowest, watch.fastest) == (SpindleSpeed(900.0, 1), SpindleSpeed(901.0, 4))
    assert watch.unnamed_speed_line is None
    assert watch.carried_speeds == [SpindleSpeed(901.0, 7)]


def test_a_block_that_moves_itself_tells_what_it_calculated() -> None:
    """In einer Schleife folgt auf den letzten Satz eine frühere Zeile. Fuhr er selbst, gilt seine
    Drehzahl trotzdem schon. Sonst fragte es ohne Grund."""
    watch, reads, cuts = _watching(b"S900 M3\nG1 X9\nS[900+1] G1 X8")
    reads(1, 5, 0.0)
    reads(2, 3, 900.0)
    reads(3, 3, 900.0)
    cuts(2, 3, 900.0, following=3)
    cuts(3, 3, 901.0, following=2)
    assert watch.fastest == SpindleSpeed(901.0, 3)
    assert watch.unnamed_speed_line is None


def _watching(text: bytes) -> tuple[SpindleWatch, Callable[..., None], Callable[..., None]]:
    """Eine Spindelwache in einem Programm mit Radiuskorrektur, und was LinuxCNC ihr meldet: Es hat
    eine Zeile gelesen, und die Fahrt einer Zeile kommt an."""
    program, watch = ProgramText(text), SpindleWatch()

    def reads(line: int, code: int, rpm: float) -> None:
        watch.read(line, program.block(line) or Block(()), code, rpm, is_ahead=True)

    def cuts(line: int, code: int, rpm: float, *, following: int = 0) -> None:
        watch.feed(may_cut=True)
        watch.end_line(line, code, rpm, following=following)

    return watch, reads, cuts


@pytest.mark.parametrize(
    ("text", "from_start", "later"),
    [
        ("G0 Z5\nG0 X9\nG1 Z-1\nG1 X8", 3, None),
        ("G1 X9\nM3 S900\nG1 X8", 1, None),
        ("M3 S900\nG0 Z5\nG1 Z-1\nG0 Z5\nT5 M6\nG0 Z5\nG0 X9\nG1 Z-1\nG1 X8", None, 8),
        ("M3 S900\nG1 X9\nM5\nG1 X8", None, 4),
        ("G1 X9\nM3 S900\nG1 X8\nM5\nG1 X7\nG1 X6", 1, 5),
        # Auch wenn sie beim Start schon lief: M6 und M5 schalten sie aus.
        ("T5 M6\nG0 X9\nG1 Z-1\nG1 X8", None, 3),
        ("M5\nG1 X9", None, 2),
        # Im selben Satz schaltet LinuxCNC zuerst.
        ("M3 S900\nG1 X9\nM5 G1 X8", None, 3),
        ("G1 X9 M3 S900\nG1 X8", None, None),
        # Im Eilgang und geradewegs nach oben schneidet nichts.
        ("M3 S900\nG1 Z-9\nM5\nG1 Z-5\nG0 X9\nG0 X5 Z-9\nG1 Z-4", None, None),
        # Beim Antasten steht sie mit Absicht. Danach fragt ein eigener Befund.
        ("G38.2 X9\nG38.2 Z-9\nG0 Z-5", None, None),
        # Wie hoch das Teil reicht, steht nirgends. Jeder Schluss aus den Höhen im Programm ließ
        # irgendwo einen stehenden Fräser durch das Teil (B-224, B-235).
        ("M3 S900\nG1 Z-9\nG1 Z-3\nM5\nG1 X9", None, 5),
        ("G0 X-9\nG0 Z-4\nG0 Y9\nG1 X9", 4, None),
        ("G1 Z-6\nG0 X9 Z-3", 1, None),
        ("G1 Z-6\nM3 S900\nG1 Z-9", 1, None),
        ("M3 S900\nG0 Z-9\nG1 Z-10\nG1 X9\nM5\nG0 Z-4\nG1 Z-5\nG1 X5", None, 7),
        ("M3 S900\nG1 Z-9\nM5\nG1 X9 Z-3", None, 4),
        # Nur ganz oben, wo Werkzeuge gewechselt werden, ist sicher nichts.
        ("T5 M6\nG1 X9\nG0 Z-1\nM3 S900\nG1 X8", None, None),
        ("T5 M6\nG43\nG1 X9", None, None),
        ("M3 S900\nG1 Z-9\nM5\nG53 G0 Z0\nG1 X0 Y9", None, None),
        ("G53 G0 Z0\nG1 X9\nG1 X5 Z-1", 3, None),
        ("G53 G0 Z0\nG1 X9\nG1 Z-1", 3, None),
        ("G1 X9 Z0", 1, None),
    ],
)
def test_a_cut_without_the_spindle_is_noticed(
    tmp_path: Path, text: str, from_start: int | None, later: int | None
) -> None:
    """# SAFETY: M6 schaltet sie aus. Wer danach das M3 vergisst, schiebt einen stehenden Fräser
    durch das Teil, und LinuxCNC sagt nichts (B-213)."""
    summary = _interpret(tmp_path, f"F99 {text}\nM2\n")[1]
    assert summary.spindle_off_from_start_line == from_start
    assert summary.spindle_off_lines[:1] == (() if later is None else (later,))


def test_a_program_may_begin_at_the_very_top_without_the_spindle(tmp_path: Path) -> None:
    """Dort steht Z nach der Referenzfahrt. Sonst fragte es bei jedem Start (B-235)."""
    for height, line in ((0.0, None), (-1.0, 1)):
        start = replace(START, position_mm=(5.0, 6.0, height))
        summary = _interpret(tmp_path, "F99 G1 X9\nM3 S900\nM2\n", start=start)[1]
        assert summary.spindle_off_from_start_line == line


@pytest.mark.parametrize(("plane", "turns", "line"), [(1, -1, None), (3, 1, None), (3, -1, 1)])
def test_an_arc_may_dip_between_its_ends(plane: int, turns: int, line: int | None) -> None:
    """# SAFETY: In G18 und G19 beginnt und endet er vielleicht ganz oben und taucht dazwischen ein
    (B-235)."""
    recorder = make_recorder(text=ProgramText(b"G2 X10 I5"))
    begin_line(recorder, 1)
    recorder.set_plane(plane)
    in_plane = {1: ((10.0, 0.0, 0.0), (5.0, 0.0)), 3: ((0.0, 10.0, 0.0), (0.0, 5.0))}
    arc_to(recorder, *in_plane[plane], turns)
    assert min(recorder.points[2::3]) == pytest.approx(0.0 if line is None else -5.0, abs=0.01)
    assert recorder.finish().spindle_off_from_start_line == line


@pytest.mark.parametrize(
    ("text", "carried"),
    [
        ("S900 M3\nG1 X9\nT5 M6\nM3\nG0 X8", (900, 4)),
        ("S900 M3\nG1 X9\nT5 M6\nG0 X8\nM4\nG4 P1", (900, 5)),
        ("S900 M3\nG1 X9\nT5 M6\nS500 M3\nG1 X8\nT7 M6\nM3\nG1 X7", (500, 7)),
        ("T5 M6\nS900 M3\nG1 X9\nT7 M6\nS500 M3\nG1 X8\nT5 M6\nM3\nG1 X7", (500, 8)),
        # Neu genannt, bevor sich etwas bewegt, wo auch immer.
        ("S900 M3\nG1 X9\nT5 M6\nM3\nS500\nG0 X8", None),
        ("S900 M3\nG1 X9\nT5 M6 S500\nM3\nG0 X8", None),
        ("S900 M3\nG1 X9\nM5\nS500\nT5 M6\nM3\nG0 X8", None),
        ("S900 M3\nG1 X9\nS500\nT5 M6\nM3\nG0 X8", None),
        ("S900\nT5 M6\nM3\nG1 X9", None),
        # Dasselbe Werkzeug darf so schnell weiterlaufen, auch wenn es noch einmal verlangt wird.
        ("S900 M3\nG1 X9\nM5\nM3\nG1 X8", None),
        ("T5 M6\nS500 M3\nG1 X8\nT5 M6\nM3\nG1 X7", None),
        ("S900 M3\nG1 X9\nT5 M6\nG0 X8", None),
        # Kommt ein Werkzeug zurück, zählt nicht, was früher für es galt.
        ("T5 M6\nS900 M3\nG1 X9\nT7 M6\nS900 M3\nG1 X8\nT5 M6\nM3\nG1 X7", (900, 8)),
        # Vor dem Wechsel genannt, war sie nur für das nächste gemeint (B-247).
        ("T5 M6\nS600 M3\nG1 X9\nT7 M6 S900\nM3\nG1 X8\nT5 M6\nM3\nG1 X7", (900, 8)),
        ("T5 M6\nS600 M3\nG1 X9\nM5\nS900\nT7 M6\nM3\nG1 X8\nT5 M6\nM3\nG1 X7", (900, 10)),
        # Und auch das nur, wenn sich bis dahin nichts damit gedreht hat: Hier läuft sie warm.
        ("S900 M3\nG4 P1\nM5\nT5 M6\nM3\nG1 X9", (900, 5)),
        ("S900 M3\nM0\nM5\nT5 M6\nM3\nG1 X9", (900, 5)),
        ("S900\nM3\nM1\nT5 M6\nM3\nG1 X9", (900, 5)),
        ("S900 M3\nG0 X4\nT5 M6\nM3\nG1 X9", (900, 4)),
        ("S900 M3\nT5 M6\nM3\nG1 X9", None),
        ("S900\nG0 X4\nM0\nT5 M6\nM3\nG1 X9", None),
        # Auch beim Warten auf einen Eingang läuft sie warm (B-262).
        ("S900 M3\nM66 P0 L3 Q2\nM5\nT5 M6\nM3\nG1 X9", (900, 5)),
        # Und in einer Pause dreht das neue Werkzeug schon mit der alten.
        ("S900 M3\nG1 X9\nT5 M6\nM3\nM0\nS500\nG1 X8", (900, 4)),
        ("S900 M3\nG1 X9\nT5 M6\nS500 M3\nM0\nG1 X8", None),
    ],
)
def test_the_speed_of_the_tool_before_is_noticed(
    tmp_path: Path, text: str, carried: tuple[float, int] | None
) -> None:
    """# SAFETY: Ohne ein neues S liefe der große Fräser so schnell wie der kleine davor, und
    LinuxCNC sagt nichts (B-237)."""
    summary = _interpret(tmp_path, f"F99 {text}\nM2\n")[1]
    assert summary.carried_speeds == (() if carried is None else (SpindleSpeed(*carried),))


@pytest.mark.parametrize(
    ("text", "standing", "carried"),
    [
        (
            "M5\nG1 X1\nG1 X2\nS900 M3\nG1 X3\nT5 M6\nG0 Z-4\nG1 X4\nS900 M3\nG1 X5\nM5\nG1 X6",
            (2, 8, 12),
            (),
        ),
        ("S900 M3\nG1 X9\nT5 M6\nM3\nG0 X8\nG0 X7\nT7 M6\nM3\nG1 X6", (), (4, 8)),
        # Mehr als ein paar Zeilen liest niemand.
        ("S900 M3\n" + "M5\nG1 X9\nG1 X8\nM3\n" * 9, (3, 7, 11, 15, 19, 23, 27), ()),
    ],
)
def test_every_place_is_named_and_not_only_the_first(
    tmp_path: Path, text: str, standing: tuple[int, ...], carried: tuple[int, ...]
) -> None:
    """# SAFETY: Wer die erste bestätigt, weil es dort durch die Luft geht, erfuhr von den übrigen
    nichts (B-248)."""
    summary = _interpret(tmp_path, f"F99 {text}\nM2\n")[1]
    assert summary.spindle_off_lines == standing
    assert tuple(speed.line for speed in summary.carried_speeds) == carried


@pytest.mark.parametrize("speed", ["S500", "S#1"])
def test_a_subprogram_that_restores_its_modes_brings_the_old_speed_back(speed: str) -> None:
    """# SAFETY: Mit M73 gilt an seinem Ende wieder das S von davor. T5 hatte dort sein eigenes
    bekommen und schnitt danach mit der Drehzahl von T7, ohne Frage (B-242)."""
    text = f"S900 M3\nG1 X9\no1 call\nG1 X8\nM2\no1 sub\nM73\nT5 M6\n{speed} M3\no1 endsub"
    program = ProgramText(text.encode())
    recorder = make_recorder(text=program, tools={1: TOOLS[0]}, start=_holding(7, 0.0))
    for number, spindle, rpm in ((1, 5, 0.0), (2, 3, 900.0), (7, 3, 900.0), (8, 3, 900.0)):
        begin_line(recorder, number, spindle=spindle, speed=rpm)
        if number == 2:
            recorder.straight_feed(*inches(9.0, 0.0, -1.0), *(0.0,) * 6)
    recorder.change_tool(1)
    begin_line(recorder, 9, spindle=5, speed=900.0)
    begin_line(recorder, 4, spindle=3, speed=900.0)
    recorder.straight_feed(*inches(8.0, 0.0, -1.0), *(0.0,) * 6)
    assert recorder.finish().carried_speeds == (SpindleSpeed(900.0, 4),)


def _played(
    lines: list[str],
    restored: Mapping[int, tuple[int, float]],
    *,
    order: Iterable[int] = (),
) -> SpindleWatch:
    """Eine Spindelwache nach einem Programm mit M72 oder M73. ``restored`` nennt, was nach einer
    Zeile wieder gilt, und ``order`` die Zeilen, wie LinuxCNC sie liest."""
    program = ProgramText("\n".join(lines).encode())
    watch, code, rpm = SpindleWatch(brings_speeds_back=True), 5, 0.0
    for line in order or range(1, len(lines) + 1):
        words = lines[line - 1].split()
        block = program.block(line)
        if block is not None:
            watch.read(line, block, code, rpm, is_ahead=False)
        for word in words:
            rpm = {"S#1": 500.0, "S#2": 900.0}.get(word, rpm)
            rpm = float(word[1:]) if word[0] == "S" and word[1:].isdigit() else rpm
            code = {"M3": 3, "M4": 4, "M5": 5, "M6": 5}.get(word, code)
        if "M6" in words:
            watch.change_tool(is_another=True)
        if "G1" in words:
            watch.feed(may_cut=True)
            watch.end_line(line, code, rpm, following=line + 1)
        code, rpm = restored.get(line, (code, rpm))
    return watch


@pytest.mark.parametrize(
    ("lines", "restored", "turned"),
    [
        # „M72“ holt mit der Drehzahl auch die Richtung zurück. Beide Werkzeuge laufen mit 900.
        (["S900 M4", "G1", "M70", "T5 M6", "S900 M3", "M72", "G1", "G1"], {6: (4, 900.0)}, [7]),
        (["S900 M4", "G1", "M70", "T5 M6 M3 S900", "M72", "G1"], {5: (4, 900.0)}, [6]),
        # Auch ganz ohne ein M3 für das neue, in einer Pause und an jeder Stelle.
        (["S900 M4", "M70", "T5 M6 S900", "M72", "M0", "G1"], {4: (4, 900.0)}, [5]),
        (
            ["M4 S900", "M70", "T5 M6 S900", "M72", "G1", "T7 M6 S900", "M72", "G1"],
            {4: (4, 900.0), 7: (4, 900.0)},
            [5, 8],
        ),
        (["M4", "G1", "M70", "T5 M6", "M3", "M72", "G1"], {6: (4, 0.0)}, [7]),
        # Für dieses Werkzeug genannt, wo auch immer.
        (["S900 M3", "M70", "T5 M6 M4 S900", "M3", "M72", "G1"], {5: (4, 900.0)}, []),
        (["T5 M6", "S900 M4", "M70", "M3", "G1", "M72", "G1"], {6: (4, 900.0)}, []),
        (["S900 M4", "G1", "M70", "T5 M6", "M72", "G0"], {5: (4, 900.0)}, []),
        # Mit S0 steht sie.
        (["S0 M4", "M70", "T5 M6", "M3 S900", "M72", "G1"], {5: (4, 0.0)}, []),
    ],
)
def test_a_cutter_never_turns_the_way_of_another_one_unnoticed(
    lines: list[str], restored: dict[int, tuple[int, float]], turned: list[int]
) -> None:
    """# SAFETY: Drehzahl und S stimmten, aber T5 schnitt links herum, ohne Frage (B-269)."""
    assert _played(lines, restored).carried_directions == turned


@pytest.mark.parametrize(
    ("lines", "restored", "turned", "carried"),
    [
        # Nach der Pause endet das Unterprogramm. Erst danach dreht sie falsch.
        (["S900 M4", "G1", "T5 M6 S900", "M0", "G1"], {4: (4, 900.0)}, [5], []),
        (["S900 M3", "G1", "T5 M6", "S500 M3", "M66", "G1"], {5: (3, 900.0)}, [], [6]),
        # Was in seinem eigenen Satz steht, gilt in der Pause schon.
        (["S900 M3", "G1", "T5 M6", "M3", "M5 M0", "S500 M3", "G1"], {}, [], []),
        (["S900 M3", "G1", "T5 M6 M0", "S500 M3", "G1"], {}, [], []),
        (["S900 M3", "G1", "T5 M6", "S500 M3 M0", "G1"], {}, [], []),
        (["S900 M4", "M70", "T5 M6 S900", "M72 M0", "M5", "G1"], {4: (4, 900.0)}, [4], []),
        # M66 wartet vor jedem M3, M5 und M6 seines Satzes. T1 dreht dabei noch, und S900 gehört ihm
        # (B-271). Nur das S gilt schon.
        (["S900 M3", "M66 M5", "T5 M6", "M3", "G1"], {}, [], [4]),
        (["S900 M3", "M66 T5 M6", "M3", "G1"], {}, [], [3]),
        (["S900 M3", "G1", "M5", "S500", "M66 T5 M6", "M3", "G1"], {}, [], []),
        (["S900 M3", "G1", "T5 M6", "M66 S500 M3", "G1"], {}, [], []),
        (["S900 M3", "G1", "T5 M6", "M3", "M66 S500", "G1"], {}, [], []),
        (["S900 M3", "G1", "T5 M6", "M3", "M66 S#1", "G1"], {}, [], []),
        (["S900 M3", "G1", "T5 M6", "M3", "M66", "S500", "G1"], {}, [], [4]),
        (["S900 M4", "M66 S#1 T5 M6", "M3", "G1"], {}, [], []),
        (["S900 M4", "M66 S#1 T5 M6", "T7 M6", "M3", "G1"], {}, [], [4]),
        # Beim Warten dreht noch T5, und zwar in der Richtung, die M72 von T1 zurückholt.
        (
            ["S900 M3", "M70", "T5 M6", "M72", "M66 S#1 T7 M6", "S500 M4", "G1"],
            {4: (3, 900.0)},
            [5],
            [],
        ),
        # Ebenso, wenn das Programm irgendwo S0 nennt.
        (
            ["S0", "S900 M3", "M70", "T5 M6", "M72", "M66 S#1 M5", "S500 M4", "G1"],
            {5: (3, 900.0)},
            [6],
            [],
        ),
        # Erst M72 bringt hier die alte Drehzahl, und in der Pause dreht T5 damit.
        (
            ["S900 M3", "M70", "T5 M6", "S500 M3", "M72 S#1 M0", "M5", "G1"],
            {5: (3, 900.0)},
            [],
            [5],
        ),
        (["S900 M3", "M66 S#1", "T5 M6", "M3", "G1"], {}, [], [4]),
        (["S900 M3", "G1", "T5 M6", "M3", "M66 S500 M0", "G1"], {}, [], []),
        (["S900 M3", "G1", "T5 M6", "S500", "M66 M3 M0", "S600", "G1"], {}, [], []),
        # Ein Satz kann zweimal warten, vor M5 und danach. Nur beim ersten Mal dreht T1 noch
        # (B-284).
        (["S900 M3", "M66 S#1 M5 M0", "T5 M6", "M3", "G1"], {}, [], [4]),
        (["S900 M3", "M66 S#1 T5 M6 M0", "T7 M6", "M3", "G1"], {}, [], [4]),
        (["S900 M4", "M66 S#1 M5 M60", "S600", "T5 M6", "M3", "G1"], {}, [], []),
        # Und hier erst beim zweiten Mal T5, mit dem Stand, den M72 gerade zurückholt.
        (
            ["S900 M4", "M70", "T5 M6", "S500 M3", "M66 S#1 M72 M0", "M5", "G1"],
            {5: (4, 900.0)},
            [5],
            [5],
        ),
    ],
)
def test_in_a_pause_counts_what_is_in_force_there(
    lines: list[str],
    restored: dict[int, tuple[int, float]],
    turned: list[int],
    carried: list[int],
) -> None:
    """# SAFETY: Welcher Stand das war, sieht die Wache erst nach dem Satz. Da gilt vielleicht ein
    anderer, und die Frage zeigte auf die Pause statt auf den Schnitt (B-269) oder fehlte ganz."""
    watch = _played(lines, restored)
    assert (watch.carried_directions, [speed.line for speed in watch.carried_speeds]) == (
        turned,
        carried,
    )


@pytest.mark.parametrize(
    ("lines", "unnamed"),
    [
        # Bis zum S dreht sie so schnell, wie zuletzt jemand in MDI eingegeben hat.
        (["M3", "M0", "S900", "G1"], 1),
        (["T5 M6", "M3", "M66", "S900", "G1"], 2),
        (["M3 M0", "S900", "G1"], 1),
        (["M66 M3", "S900", "G1"], None),
        (["M66 M3 M0", "S900", "G1"], 1),
        # Kommt das S noch vor dem Warten, ist es ihres, auch ein berechnetes.
        (["M3", "S900", "M0", "G1"], None),
        (["M3", "S900 M66", "G1"], None),
        (["M3", "S#1 M66", "G1"], None),
        (["M3", "S#1 M0", "G1"], None),
        (["M3 S#1 M66 M0", "G1"], None),
        # Sie steht.
        (["M3", "M5", "M0", "S900 M3", "G1"], None),
        (["M3", "M5 M66 M0", "S900 M3", "G1"], 1),
        (["M66", "S900 M3", "G1"], None),
    ],
)
def test_a_pause_before_the_first_speed_is_noticed(lines: list[str], unnamed: int | None) -> None:
    """# SAFETY: „M3“, dann „M0“ und erst danach „S3000“: In der Pause drehte ein großer Fräser mit
    den 20000 von vorhin, und neben ihm stand vielleicht jemand (B-284)."""
    watch = _played(lines, {})
    assert (watch.unnamed_speed_line, watch.unnamed_feed_line) == (unnamed, None)


@pytest.mark.parametrize("waits", ["M66 S#1", "S#1 M0"])
def test_the_question_names_the_cut_and_not_the_wait_before_it(waits: str) -> None:
    """Beim Warten dreht T5 mit S500. Danach endet das Unterprogramm, und M73 holt S900 zurück."""
    lines = ["S900 M3", "G1", "T5 M6", "S600 M3", waits, "M2", "G1"]
    watch = _played(lines, {5: (3, 900.0)}, order=[1, 2, 3, 4, 5, 7])
    assert watch.carried_speeds == [SpindleSpeed(900.0, 7)]


def test_a_spindle_switched_on_by_hand_turns_during_the_wait_as_well() -> None:
    """Läuft sie beim Start schon, dreht T0 beim Warten mit S500. T5 kommt dazwischen nur vorbei."""
    watch = _played(["M66 S#1 T5 M6", "T7 M6", "M3", "G1"], {})
    assert watch.carried_speeds == []
    assert watch.carried_from_start == SpindleSpeed(500.0, 3)
    # Wechselt das Programm nur einmal, ist es eben das S für T5.
    assert _played(["M66 S#1 T5 M6", "M3", "G1"], {}).carried_from_start is None


def test_only_the_first_places_of_the_old_direction_are_named() -> None:
    lines = ["S900 M4", "M70", *["T5 M6 S900", "M72", "G1"] * 9]
    watch = _played(lines, dict.fromkeys(range(4, 30, 3), (4, 900.0)))
    assert watch.carried_directions == [5, 8, 11, 14, 17, 20, 23]
    # In einer Schleife ist es jedes Mal dieselbe.
    watch = _played(lines[:5], {4: (4, 900.0)}, order=[1, 2, *[3, 4, 5] * 9])
    assert watch.carried_directions == [5]


@pytest.mark.parametrize(
    ("lines", "order", "restored", "places", "since"),
    [
        # Das M5 des Unterprogramms ist die Parkfahrt. „M72“ schaltet danach noch einmal aus.
        (["M70", "S900 M3", "M5", "G1", "M72", "G1", "G1"], [], {4: (3, 900.0), 5: (5, 0.0)},
         [4, 6], 3),
        (["M70", "S900 M3", "G1", "M72", "G1"], [], {4: (5, 0.0)}, [5], 4),
        # Hier war es das Ende eines Unterprogramms mit M73. Danach sucht niemand ein M5.
        (["M73", "S900 M3", "G1", "G1"], [], {3: (5, 0.0)}, [4], None),
        (["M5", "M73", "S900 M3", "G1", "G1"], [], {4: (5, 0.0)}, [5], None),
        (["M73", "T5 M6 M3 S900", "G1", "G1"], [], {3: (5, 0.0)}, [4], None),
        # In einer Schleife steht es weiter unten.
        (["S900 M3", "G1", "M5"], [1, 2, 3, 2, 3], {}, [2], 3),
        # Lief sie von Hand, war es das erste, das sie ausschaltet.
        (["G0", "T5 M6", "G1"], [], {}, [3], 2),
        (["M5", "G0", "M5", "G1"], [], {}, [4], 1),
        # Und genannt ist immer das vor der ersten Stelle.
        (["S900 M3", "M5", "G1", "M3", "M5", "G1"], [], {}, [3, 6], 2),
    ],
)  # fmt: skip
def test_a_spindle_that_stops_without_a_word_is_noticed(
    lines: list[str],
    order: list[int],
    restored: dict[int, tuple[int, float]],
    places: list[int],
    since: int | None,
) -> None:
    """# SAFETY: Genannt war nur die erste Stelle, eine Parkfahrt. Der Schnitt nach M72 fuhr 20 mm
    mit stehender Spindel, und wer die Parkfahrt bestätigt hatte, wusste nichts davon (B-269)."""
    watch = _played(lines, restored, order=order)
    assert (watch.off_lines, watch.off_since) == (places, since)


def test_a_move_released_in_the_middle_of_a_block_hides_no_stop() -> None:
    """„M5 G1 X8“ mit Radiuskorrektur: Der Satz ist gelesen, da kommt erst die Fahrt davor an, und
    noch gilt M3. Danach nannte die Frage keine Zeile, in der die Spindel ausging."""
    program = ProgramText(b"S900 M3\nG1 X9\nM5 G1 X8")
    watch = SpindleWatch()
    for line, code in ((1, 5), (3, 3)):
        watch.read(line, program.block(line) or Block(()), code, 900.0, is_ahead=True)
    watch.feed(may_cut=True)
    watch.end_line(2, 3, 900.0, following=3)
    watch.feed(may_cut=True)
    watch.end_line(3, 5, 900.0, following=4)
    assert (watch.off_lines, watch.off_since) == ([3], 3)


@pytest.mark.parametrize("restores", [True, False])
def test_the_dialog_learns_that_the_spindle_may_go_on_as_by_hand(
    tmp_path: Path, restores: bool
) -> None:
    """Sonst hieß es „die Spindel steht“, und sie lief so weiter, wie sie jemand eingeschaltet
    hatte."""
    text = f"{'M70' if restores else 'G4 P0'}\nM5\nF99 G1 X9\n{'M72' if restores else 'M0'}\nM2\n"
    assert _interpret(tmp_path, text)[1].restores_spindle is restores


def test_the_question_never_shows_a_line_with_the_right_speed() -> None:
    """# SAFETY: Wechselprogramm mit M73 und „S#1 M3“: Die Frage zeigte auf diese Zeile, und bei
    zwei Werkzeugen stand nur sie da. Der zweite Schnitt blieb verschwiegen (B-269)."""
    lines = ["S900 M3", "G1", "T5 M6", "S#1 M3", "G1", "G1"]
    watch = _played(lines, {4: (3, 900.0)}, order=[1, 2, 3, 4, 5, 3, 4, 6])
    assert watch.carried_speeds == [SpindleSpeed(900.0, 5), SpindleSpeed(900.0, 6)]


@pytest.mark.parametrize(
    ("change", "is_own"),
    [
        (["S900 M3", "T5 M6"], False),
        # Was in der Zeile des Wechsels steht, gehört dem neuen Werkzeug, wie in MDI.
        (["S900 T5 M6"], True),
        (["S400 M3", "G1 X1", "S#2 T5 M6"], True),
    ],
    ids=["davor", "in der Zeile", "berechnet"],
)
@pytest.mark.parametrize(
    ("own", "carried"),
    [
        # T5 hat sein eigenes S bekommen. Das von davor holt nur noch M73 zurück.
        (["S500 M3"], [900.0]),
        (["S#1 M3"], [900.0]),
        (["S500 M3", "G1 X9", "S600"], [900.0]),
        (["S#1 M3 M72"], [900.0]),
        # Hier lief T5 schon damit, bevor es ein anderes bekam. Dann ist es seines.
        (["M3", "G1 X9", "S500"], []),
        (["M3", "M0", "S500"], []),
        # Oder es bekam gar kein anderes.
        (["M3"], []),
    ],
)
def test_a_speed_from_before_the_change_counts_until_the_tool_has_its_own(
    change: list[str], is_own: bool, own: list[str], carried: list[float]
) -> None:
    """# SAFETY: „S900 M3“, dann ein Unterprogramm mit M73, das T5 einwechselt und S500 nennt. An
    dessen Ende gilt wieder S900. Weil sich damit noch nichts gedreht hatte, galt es als gemeint,
    und T5 schnitt so schnell wie das Werkzeug davor (B-260)."""
    # Mit der letzten Zeile endet das Unterprogramm. Nur wenn T5 ein eigenes hatte, gilt danach ein
    # anderes.
    lines = [*change, *own, "G0 X2", "G1 X1"]
    back = {line: (3, 900.0) for line, text in enumerate(lines, start=1) if "M72" in text}
    watch = _played(lines, {**back, len(lines) - 1: (3, 900.0)})
    assert [speed.rpm for speed in watch.carried_speeds] == ([] if is_own else carried)


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("S900\nG1 X9\nT5 M6\nM3\nG1 X8", 4),
        ("S900\nG4 P1\nT5 M6\nG0 X8\nM3 G1 X7", 5),
        # Das M5 kommt erst nach dem Warten (B-271).
        ("S900 M66 P0 L3 Q2 M5\nT5 M6\nM3\nG1 X8", 3),
        # Nichts bewegt sich damit, oder T5 bekommt ein eigenes.
        ("S900\nT5 M6\nM3\nG1 X9", None),
        ("S900\nG1 X9\nT5 M6\nS500 M3\nG1 X8", None),
        ("S900\n#1=500\nG1 X9\nS#1 T5 M6\nM3\nG1 X8", None),
        ("G1 X9\nS900\nT5 M6\nM3\nG1 X8", None),
        # Ab hier schaltet das Programm sie selbst.
        ("S900\nM5\nG0 X9\nT5 M6\nM3\nG1 X8", None),
        ("S900 M3\nG1 X9\nT5 M6\nM3\nG1 X8", None),
    ],
)
def test_a_spindle_that_somebody_has_switched_on_turns_with_the_speed_as_well(
    tmp_path: Path, text: str, line: int | None
) -> None:
    """# SAFETY: Läuft sie schon beim Start, schneidet T1 mit dem S des Programms, auch ohne M3.
    Danach ist es nicht mehr für das nächste Werkzeug gemeint (B-262)."""
    summary = _interpret(tmp_path, f"F99 {text}\nM2\n")[1]
    assert summary.carried_from_start == (None if line is None else SpindleSpeed(900.0, line))


@pytest.mark.parametrize("brings_back", [True, False])
def test_a_calculated_speed_is_maybe_the_old_one(brings_back: bool) -> None:
    """# SAFETY: Welche Drehzahl „S#1“ war, zeigt erst der Stand danach. Benutzt das Programm M73,
    ist das vielleicht schon wieder die alte."""
    program = ProgramText(b"S900 M3\nG1 X9\nT5 M6\nS#1 M3\nG1 X8")
    watch = SpindleWatch(brings_speeds_back=brings_back)
    for line, code, rpm in ((1, 5, 0.0), (3, 3, 900.0), (4, 5, 900.0)):
        block = program.block(line)
        assert block is not None
        watch.read(line, block, code, rpm, is_ahead=False)
        if line == 1:
            watch.feed(may_cut=True)
            watch.end_line(2, 3, 900.0)
        elif line == 3:
            watch.change_tool(is_another=True)
    watch.end_line(5, 3, 900.0)
    assert bool(watch.carried_speeds) is brings_back


def test_a_calculated_speed_for_the_next_tool_leaves_the_one_before_it_behind() -> None:
    """# SAFETY: „S#1 T5 M6“ in einem Unterprogramm mit M73. Beim Wechsel steht das neue S noch
    nicht fest. So galt das alte auch für T5, als M73 es am Ende zurückholte (B-247)."""
    program = ProgramText(b"S900 M3\nS#1 T5 M6\nM3\nG1 X8")
    watch = SpindleWatch(brings_speeds_back=True)
    for line, code, rpm in ((1, 5, 0.0), (2, 3, 900.0), (3, 5, 500.0), (4, 3, 500.0)):
        watch.read(line, program.block(line) or Block(()), code, rpm, is_ahead=False)
        if line == 2:
            watch.change_tool(is_another=True)
            watch.end_line(2, 5, 500.0, following=3)
    watch.end_line(4, 3, 500.0)
    assert watch.carried_speeds == []
    watch.end_line(5, 3, 900.0)
    assert watch.carried_speeds == [SpindleSpeed(900.0, 5)]


def test_a_calculated_speed_of_the_tool_itself_stays_its_own() -> None:
    """„S#1“ erst nach dem Wechsel, danach ein anderes: Holt M73 das erste zurück, ist es trotzdem
    eines für dieses Werkzeug. Sonst fragte es ohne Grund."""
    program = ProgramText(b"T5 M6\nS#1\nS600 M3\nG1 X8")
    watch = SpindleWatch(brings_speeds_back=True)
    for line, code, rpm in ((1, 5, 0.0), (2, 5, 0.0), (3, 5, 500.0)):
        watch.read(line, program.block(line) or Block(()), code, rpm, is_ahead=False)
        if line == 1:
            watch.change_tool(is_another=True)
    watch.end_line(4, 3, 600.0)
    watch.end_line(5, 3, 500.0)
    assert watch.carried_speeds == []


def test_a_block_that_brings_the_old_speed_back_itself_tells_nothing() -> None:
    """# SAFETY: „S#1 M72“: Gleich danach gilt schon wieder die Drehzahl von T7."""
    program = ProgramText(b"S900 M3\nG1 X9\nT5 M6\nM3 S#1 M72\nG1 X8")
    watch = SpindleWatch(brings_speeds_back=True)
    for line, code, rpm in ((1, 5, 0.0), (3, 3, 900.0), (4, 5, 900.0)):
        watch.read(line, program.block(line) or Block(()), code, rpm, is_ahead=False)
        if line == 1:
            watch.end_line(2, 3, 900.0)
        elif line == 3:
            watch.change_tool(is_another=True)
    watch.read(5, Block(()), 3, 900.0, is_ahead=False)
    watch.end_line(5, 3, 900.0)
    assert watch.carried_speeds == [SpindleSpeed(900.0, 5)]


@pytest.mark.parametrize("between", ["", "\n", "\n(Schlichten)"])
def test_the_next_line_tells_what_was_calculated(tmp_path: Path, between: str) -> None:
    """Sonst fragte es bei jedem Start, sobald irgendwo M73 steht und zwei Werkzeuge gleich schnell
    laufen."""
    work = "S#1 M3" + between + "\nG1 X"
    text = f"M73\n#1=900\nF99 T5 M6\n{work}9\nT7 M6\n{work}8\nM2\n"
    assert _interpret(tmp_path, text)[1].carried_speeds == ()
    # Auch wenn in dem Satz schon Zeit vergeht.
    turn = f"{between}\nM3\nG1 X"
    text = f"M73\n#1=900\nF99 S#1 T5 M6{turn}9\nS#1 T7 M6{turn}8\nM2\n"
    assert _interpret(tmp_path, text)[1].carried_speeds == ()


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("S0\nG1 X9\nM3 S900\nG1 X8", 2),
        ("S0\nG0 X9\nG1 Z9", 3),
        ("S0\nG0 X9", None),
        ("G1 X9", None),
        ("S900\nG1 X9", None),
        ("S0\nM5\nG1 X9", None),
        ("S900 M3\nG1 X9\nS0\nG1 X8", None),
        # Es ist schon da und fährt nirgends hin. Der Eilgang danach wartet auf nichts.
        ("S0\nG1 X5\nG0 X9", None),
    ],
)
def test_a_spindle_that_somebody_has_switched_on_is_told_to_stand(
    tmp_path: Path, text: str, line: int | None
) -> None:
    """# SAFETY: Läuft sie schon beim Start, bleibt sie mit S0 stehen, und der Vorschub wartet ohne
    Ende (B-243)."""
    assert _interpret(tmp_path, f"F99 {text}\nM2\n")[1].standing_from_start_line == line


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("G0 X9\nM53 P0", 2),
        ("m053p0.", 1),
        ("G1 X9 M 5 3 P 0", 1),
        ("M53 P#1", 1),  # Den Wert rechnet erst LinuxCNC aus.
        ("M[50+3] P0", 1),
        ("G0 X9\nm #7 p[0]", 2),
        ("M5(hier)3 (und) P0", 1),
        # LinuxCNC liest ein Vorzeichen, eine Funktion und gerundet (B-227).
        ("M+53 P0", 1),
        ("G0 X9\nM (a) + 0 5(b)3 P+0", 2),
        ("M--53 P0", 1),
        ("MABS[53] P0", 1),
        ("M [#1] Q0\n#1=53 G0 X9", None),
        ("M53\nM53 P1", None),
        ("(M53 P0)\nG0 X9 ; M53 P0", None),
        ("M530 P0\nM5\nM3 P0", None),
        ("", None),
    ],
)
def test_nothing_takes_the_brake_away(text: str, line: int | None) -> None:
    """# SAFETY: Nach M49 ist ``feed-hold`` der einzige Eingang, über den die Freigabekette ein
    Programm geregelt bremst. M53 P0 schaltet ihn ab (B-198)."""
    assert line_that_releases_the_brake(text.encode()) == line


@pytest.mark.parametrize(("text", "line"), [("G0 X9\nS900 M4\nM4", 2), ("S900 M3\nM5", None)])
def test_a_spindle_that_shall_turn_left_is_noticed(
    tmp_path: Path, text: str, line: int | None
) -> None:
    """# SAFETY: Kann sie das nicht, steht sie, und der Vorschub wartet ohne Ende auf sie."""
    assert _interpret(tmp_path, f"{text}\nM2\n")[1].reverse_line == line


@pytest.mark.parametrize(
    ("text", "turning"),
    [
        ("S900 M3\nG1 X9 F99", ((9, 1),)),
        ("T5 M6\nS900 M3\nG1 X9 F99\nT7 M6\nG0 X5", ((5, 2),)),
        ("S900 M3\nG1 X9 F99\nT5 M6\nG0 X5", ((9, 1),)),
        # In einem Satz wechselt LinuxCNC zuerst.
        ("T5 M6 S900 M3\nG1 X9 F99", ((5, 1),)),
        ("T5 M6\nM4 S900\nT7 M6\nM3\nM3", ((5, 2), (7, 4))),
        ("G1 X9 F99\nM5\n(M3)", ()),
        # Auch ohne ein Wort danach steht M3 da, und sie dreht sich.
        ("M3 S900", ((9, 1),)),
    ],
)
def test_the_preview_knows_what_turns_in_the_spindle(
    tmp_path: Path, text: str, turning: tuple[tuple[int, int], ...]
) -> None:
    """# SAFETY: Danach entscheidet sich, ob ein Programm den Taster drehen würde (ADR-0031)."""
    summary = _interpret(tmp_path, f"{text}\nM2\n", start=_holding(9, 0.0))[1]
    assert summary.turning_tools == tuple(UsedTool(number, line) for number, line in turning)
    assert Summary.from_document(json.loads(summary.as_json())) == summary


@pytest.mark.parametrize(
    ("text", "feeding"),
    [
        ("G0 Z-3\nG1 X9 F99\nG1 X5", ((9, 2),)),
        ("G0 X9", ()),
        # Wer mit ihm antastet, fährt dazwischen auch im Vorschub zurück.
        ("G38.2 Z-9 F99\nG1 Z2\nG38.2 Z-9 F9", ()),
        ("G1 Z2 F99\nG38.2 Z-9", ()),
        ("G38.2 Z-9 F99\nT5 M6\nG1 X9 F99", ((5, 3),)),
        ("T5 M6\nG1 X9 F99\nT7 M6\nG1 X5 F99", ((5, 2), (7, 4))),
    ],
)
def test_the_preview_knows_what_mills(
    tmp_path: Path, text: str, feeding: tuple[tuple[int, int], ...]
) -> None:
    """# SAFETY: Danach entscheidet sich, ob ein Programm mit dem Taster fräsen würde (B-363)."""
    summary = _interpret(tmp_path, f"{text}\nM2\n", start=_holding(9, 0.0))[1]
    assert summary.feeding_tools == tuple(UsedTool(number, line) for number, line in feeding)
    assert Summary.from_document(json.loads(summary.as_json())) == summary


def test_an_oriented_spindle_is_noticed(tmp_path: Path) -> None:
    """# SAFETY: M19 hält sie an. LinuxCNC meldet der Vorschau weiter M3 (B-227)."""
    summary = _interpret(tmp_path, "F99 S900 M3\nG1 X9\nM+19 R0\nG1 X8\nm019 R90\nM2\n")[1]
    assert summary.orient_line == 3
    assert _interpret(tmp_path, "S900 M3\nG0 X9\nM2\n")[1].orient_line is None


def test_a_speed_by_the_distance_is_noticed() -> None:
    """# SAFETY: „G96 S200“ galt als 200 U/min. Bei X1 wären es 20000 (B-214)."""
    recorder = make_recorder(text=ProgramText(b"G97 S900 M3\nG[90+6] S200\nG1 X9\nG0 Z9"))
    begin_line(recorder, 1)
    begin_line(recorder, 2)
    begin_line(recorder, 3, spindle_mode=960)
    begin_line(recorder, 4, spindle_mode=960)
    assert recorder.finish().surface_speed_line == 2


def test_the_number_of_a_line_is_no_code(tmp_path: Path) -> None:
    """LinuxCNC stellt sie den G-Codes voran. In Zeile 960 galt sie als G96, und der Startdialog
    sperrte jedes längere Programm."""
    lines = "".join(f"G1 X{number % 7 + 1}\n" for number in range(1000))
    _, summary = _interpret(tmp_path, f"F99 S900 M3\n{lines}M2\n")
    assert summary.surface_speed_line is None
    assert summary == replace(summary, synchronized_line=None, tapping_cycle_line=None)


@pytest.mark.parametrize(
    ("text", "after", "line"),
    [
        ("G95 F0.1\nG1 X9\nG94", [{"feed_mode": 950}, {"feed_mode": 950}], 2),
        ("G95 G1 X9 F0.1", [], 1),
        ("G[95] G1 X9 F0.1\nG94", [{"feed_mode": 950}], 1),
        ("G33 Z-9 K1", [], 1),
        ("G[30+3] Z-9 K1\nG0 Z9", [{"motion_mode": 330}], 1),
        ("G76 Z-9 P1\nG0 Z9", [{"motion_mode": 760}], 1),
        # Zurück auf mm je Minute, bevor etwas fährt.
        ("G95 F0.1\nG94 G1 X9 F99\nG0 X1", [{"feed_mode": 950}, {}], None),
        ("G1 X9 F99\nG93 G1 X1 F2\nG94", [{}, {"feed_mode": 930}], None),
    ],
)
def test_a_feed_in_step_with_the_spindle_is_noticed(
    text: str, after: list[dict[str, int]], line: int | None
) -> None:
    """# SAFETY: Ohne Drehgeber sieht LinuxCNC die Spindel stehen, und die Achse mit ihr."""
    recorder = make_recorder(text=ProgramText(text.encode()))
    lines = text.split("\n")
    for number, codes in enumerate(lines, start=1):
        begin_line(recorder, number, **(after[number - 2] if number > 1 else {}))
        if "X" in codes or "Z" in codes:
            move = recorder.straight_traverse if "G0 " in codes else recorder.straight_feed
            move(*inches(float(number), 0.0, 0.0), *(0.0,) * 6)
    assert recorder.finish().synchronized_line == line


def test_a_rigid_tap_follows_the_spindle_as_well() -> None:
    recorder = make_recorder(text=ProgramText(b"G33.1 Z-9 K1\nG0 Z9"))
    begin_line(recorder, 1)
    recorder.rigid_tap(*inches(0.0, 0.0, -9.0))
    begin_line(recorder, 2, motion_mode=331)
    summary = recorder.finish()
    assert (summary.tapping_line, summary.synchronized_line) == (1, 1)


@pytest.mark.parametrize(
    ("offset", "own", "text", "found"),
    [
        ((5.0, 0.0, 50.0), 0.0, "G0 Z5\nG0 X9", SidewaysOffset(2, 5.0, 0.0)),
        ((0.0, -3.0, 50.0), 0.0, "G0 Y9 Z5", SidewaysOffset(1, 0.0, -3.0)),
        # Sie gehört zum Werkzeug. Woher es den Versatz hat, fragt schon jemand anderes.
        ((4.0, 0.0, 50.0), 4.0, "G0 X9 Z5", None),
        ((0.0, 0.0, 50.0), 4.0, "G0 X9 Z5", None),
        ((5.0, 0.0, 50.0), 0.0, "G49\nG0 X9", None),
        ((5.0, 0.0, 50.0), 0.0, "G0 Z5\nG91 G0 X9", None),
    ],
)
def test_an_offset_left_over_may_push_the_tool_sideways(
    tmp_path: Path,
    offset: Vector,
    own: float,
    text: str,
    found: SidewaysOffset | None,
) -> None:
    """# SAFETY: „G43.1 X5“ gilt nach dem Programm weiter. Das nächste fuhr 5 mm daneben, und die
    Länge passte."""
    tool = ToolData(5, 50.0, 6.0, x_mm=own)
    start = StartState(offsets=Offsets(tool=offset), tool=5, spindle=tool)
    _, summary = _interpret(tmp_path, f"{text}\nM2\n", tools=(tool,), start=start)
    assert summary.sideways_offset == found


def test_leaving_a_subprogram_may_restore_g49() -> None:
    """Mit ``M73`` gilt danach wieder, was vorher galt. Es hieß „fährt mit G43, Länge 0“."""
    text = ProgramText(b"T5 M6\nG43\nM99\nG0 Z10")
    recorder = make_recorder(text=text, tools={1: ToolData(5, 50.0, 6.0)})
    recorder.change_tool(1)
    begin_line(recorder, 2)
    recorder.tool_offset(*inches(0.0, 0.0, 50.0), *(0.0,) * 6)
    begin_line(recorder, 3)
    recorder.tool_offset(*(0.0,) * 9)
    begin_line(recorder, 4)
    recorder.straight_traverse(*inches(0.0, 0.0, 10.0), *(0.0,) * 6)

    assert recorder.finish().without_length == ()


def test_approaching_before_the_length_applies_is_no_mistake(tmp_path: Path) -> None:
    """So beginnt fast jedes Programm aus einem CAM: erst über das Werkstück, dann G43."""
    part = "G0 X10 Y10\nG43 Z-20\nG1 Z-30 F600\nG0 Z-20\n"
    second = part.replace("X10", "X30")

    _, summary = _interpret(tmp_path, f"T5 M6\n{part}T7 M6\n{second}M2\n")
    assert (summary.without_length, summary.wrong_lengths) == ((), ())

    # Hat das erste die Länge 0, galt auch das zweite als eines ohne Länge.
    _, summary = _interpret(tmp_path, f"T9 M6\n{part}T7 M6\n{second}M2\n")
    assert (summary.without_length, summary.wrong_lengths) == ((UsedTool(9, 4),), ())


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("T5 M6\nG1 Z-10 F600\nT5 M6\nG1 Z-20", (UsedTool(5, 2),)),
        ("T5 M6\nG43\nG1 Z-60 F600", ()),
        ("T5 M6\nG0 X9\nG43\nG1 Z-60 F600", ()),  # Eilgang vorher zählt nicht.
        ("T5 M6\nG43\nG49\nG1 Z-10 F600", (UsedTool(5, 4),)),
        ("T9 M6\nG1 Z-10 F600", ()),  # Laut Tabelle hat es keine Länge.
        # Nach einem Neustart weiß LinuxCNC nicht, was in der Spindel steckt. Niemand fragte, und
        # das Programm von gestern fuhr um die ganze Länge tiefer.
        ("G1 Z-10 F600", (UsedTool(0, 1),)),
        ("G0 X9\nG0 Z10", (UsedTool(0, 2),)),
        # Wo es auf keine Höhe über dem Werkstück ankommt, ist die Länge gleich.
        ("T5 M6\nG1 X10 F600\nG53 G0 Z-5\nG91 G1 Z-3\nG0 X4", ()),
        ("T5 M6\nG91\nG0 Z-3\nG90 G1 Z-10 F600", (UsedTool(5, 4),)),
    ],
)
def test_a_length_that_the_program_does_not_use_is_noticed(
    tmp_path: Path, text: str, found: tuple[UsedTool, ...]
) -> None:
    """Mit einem einzigen Werkzeug kann das richtig sein: Der Nullpunkt ist dann mit ihm gesetzt."""
    _, summary = _interpret(tmp_path, f"{text}\nM2\n")

    assert (summary.uncompensated, summary.wrong_lengths) == (found, ())


@pytest.mark.parametrize(
    ("in_spindle", "offset_mm", "text", "wrong", "unused"),
    [
        # G49 im Kopf, dann „G0 Z5“: Die Spitze steht 45 mm unter der Oberseite, im Eilgang.
        (5, 50.0, "G49\nG0 Z5\nT5 M6\nG43\nG0 Z-60\nG1 Z-61 F600", (5, 2), (5, 2)),
        (5, 50.0, "G49\nG0 Z5\nG43\nG0 Z-60\nG1 Z-61 F600", (5, 2), (5, 2)),
        # Nach dem Wechsel gilt noch die Länge des vorigen.
        (7, 70.0, "T5 M6\nG0 X20\nG0 Z-60\nG43\nG1 Z-61 F600", (5, 3), None),
        # Erst am Ende, mit laufender Spindel.
        (5, 50.0, "T7 M6\nG43\nG0 Z-80\nG49\nG0 Z20", (7, 5), (7, 5)),
        (5, 50.0, "G49\nG0 Z10\nG0 X0", None, (5, 2)),
        # In MDI steht nur „M61 Q5“, das G43 fehlt.
        (5, 0.0, "G0 Z5\nG43\nG1 Z-61 F600", (5, 1), (5, 1)),
    ],
    ids=[
        *("G49 before the change", "G49 before G43", "the length of the last tool"),
        *("G49 at the end", "G49 and never G43", "only M61"),
    ],
)
def test_a_rapid_down_needs_the_length_just_like_a_cut(
    tmp_path: Path,
    in_spindle: int,
    offset_mm: float,
    text: str,
    wrong: tuple[int, int] | None,
    unused: tuple[int, int] | None,
) -> None:
    """# SAFETY: Eilgänge zählten nicht. Gemessen stand die Spitze bis 60 mm im Werkstück."""
    _, summary = _interpret(tmp_path, f"{text}\nM2\n", start=_holding(in_spindle, offset_mm))

    assert [(found.number, found.line) for found in summary.wrong_lengths] == [wrong] * bool(wrong)
    assert [(found.number, found.line) for found in summary.uncompensated] == [unused] * bool(
        unused
    )


@pytest.mark.parametrize(
    ("line", "in_steps", "source"),
    [
        (b"G0 Z5", False, "work"),
        (b"N10 g 1 x1 z[#3]", False, "work"),
        (b"G0 Z5", True, None),  # Vorher gilt G91.
        (b"G90 G0 Z5", True, "work"),
        (b"G91 G0 Z5", False, None),
        (b"G91.1 G0 Z5", False, "work"),  # Das betrifft nur die Mitte von Bögen.
        (b"G0 X5", False, None),
        (b"G1 X1 F#<z_feed>", False, None),  # Ein Name ist keine Achse.
        (b"G53 G0 Z0", False, "machine"),
        (b"G0 G53 Z0", True, "machine"),
        (b"G28", False, "machine"),
        (b"G30", True, "machine"),
        (b"G28 X0", False, None),
        (b"G91 G28 Z0", False, "machine"),
        (b"G28 Z0", False, "work"),  # Mit G90 fährt es zuerst auf Z0 über dem Werkstück.
        (b"G81 X1 Z-5 R2", False, "work"),
        (b"(G0 Z5)", False, None),
    ],
)
def test_the_text_says_what_a_height_refers_to(
    line: bytes, in_steps: bool, source: str | None
) -> None:
    assert ProgramText(line).height_of(1, in_steps=in_steps) == source
    assert ProgramText(line).height_of(0, in_steps=in_steps) is None


@pytest.mark.parametrize(
    ("text", "number", "found"),
    [
        (b"G0 Z[#5422+5]", 1, True),
        (b"G0 Z[#<_z>+5]", 1, True),
        (b"G0 Z#<_abs_z>", 1, True),
        (b"#1=#5422\nG0 Z[#1+5]", 2, True),  # Wohin der Wert wandert, verfolgt hier niemand.
        (b"#1=#5422\nG0 Z5", 2, False),
        (b"#1=5\nG0 Z#1", 2, False),
        (b"#1=#54221\nG0 Z#1", 2, False),
        (b"#1=#5422\nG0 X#1", 2, False),
        # Auch mit einer Funktion gleich hinter dem Buchstaben (B-249).
        (b"G0 Z FIX[#5422+5]", 1, True),
        (b"G0 Z-ABS[#5422]", 1, True),
        (b"G0 X FIX[#5422]", 1, False),
    ],
)
def test_a_height_computed_from_the_position_is_no_height_of_the_program(
    text: bytes, number: int, found: bool
) -> None:
    """# SAFETY: „G0 Z[#5422+5]“ hebt nur 5 mm ab, auch aus 20 mm Tiefe."""
    assert ProgramText(text).may_compute_height_from_position(number) == found


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("G92 Z0\nG0 Z5", 1),
        ("(Anfang)\nG92 X0 Y0", 2),
        ("G10 L20 P1 Z0\nG0 Z5", 1),
        ("G0 X9\nG92 Z0", 2),  # Z steht noch, wo es beim Start stand.
        ("G0 X9\nG92 X0", None),
        ("G0 Z5\nG92 Z0", None),
        ("G10 L2 P1 Z0\nG0 Z5", None),
    ],
)
def test_a_zero_point_taken_from_the_start_is_noticed(
    tmp_path: Path, text: str, line: int | None
) -> None:
    """# SAFETY: Nach einem „Stopp“ in 5 mm Tiefe lief danach alles 5 mm zu tief."""
    _, summary = _interpret(tmp_path, f"{text}\nM2\n")
    assert summary.zero_from_start_line == line


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("G92 X0 Y0\nG10 L20 P2 Z0\nG0 Z5", 2),
        ("G92 X0\nG0 Z5", None),
        ("G92 Z0\nG92 Z0", 1),
        ("G0 Z5\nG92 X0 Y0 Z0", None),
    ],
)
def test_where_its_height_comes_from_is_told_apart(
    tmp_path: Path, text: str, line: int | None
) -> None:
    """# SAFETY: Im Probelauf steht nur Z woanders als beim echten Start. Die Null, auch eine, die
    dieses Programm gar nicht benutzt, läge danach ganz oben."""
    _, summary = _interpret(tmp_path, f"{text}\nM2\n")
    assert summary.height_from_start_line == line


def test_nothing_is_lost_on_the_way_from_the_preview_process() -> None:
    """# SAFETY: Fehlte ein Feld, fragte bei „G84“ niemand mehr nach dem Ausgleichsfutter."""
    extent = Extent(-1.0, 2.0, 3, 4)
    tool, wrong = UsedTool(5, 6), WrongLength(7, 8, 9.0, 10.0)
    slanting = SlantingMove(11, 12.0, 13)
    area = Area((9.0, 10.0), (11.0, 12.0))
    place = WorkPlace(
        2,
        (1.0, 2.0, 3.0, 4.0),
        (area,),
        free_above_mm=-66.0,
        solid_until_mm=-67.0,
        top_mm=-68.0,
        tool=5,
        program=Program("part.ngc", "1f"),
        is_outlined=False,
        reaches_zero=False,
        radius_mm=6.0,
    )
    leg = Leg(48, (13.0, 14.0, 15.0), (16.0, 17.0, 18.0), 19.0, 20, True)
    summary = Summary(
        extents=(extent, replace(extent, min_mm=-2.0), replace(extent, min_mm=-3.0)),
        tools=(tool,),
        first_tool=14,
        tool_changes=15,
        missing_tools=(replace(tool, line=16),),
        without_length=(replace(tool, line=17),),
        wrong_lengths=(wrong,),
        uncompensated=(replace(tool, line=18),),
        low_start_line=19,
        low_start_line_after_a_stop=20,
        whereabouts=Whereabouts(
            (place,),
            (Meeting(leg, place, 70.0, True, False, False, True), Meeting(leg)),
            (71.0, 72.0, 73.0),
        ),
        cuts=Cuts((75.0, 76.0), 77, tuple(map(float, range(78, 87))), ((87.0, 88.0, 89.0),)),
        zero_from_start_line=21,
        height_from_start_line=74,
        zeroed_otherwise=(OtherZero(33, 34, 35.0), OtherZero(36, 37, None)),
        lasting_shift=LastingShift((0, 2), (43.0, 44.0, 45.0)),
        systems=(SystemUse(38, 39, True, axes=(1,), cuts=False),),
        differences=(None, 42),
        probing_line=22,
        tapping_line=23,
        tapping_cycle_line=24,
        slanting_move=slanting,
        slanting_move_in_air=replace(slanting, line=25),
        rounding_line=26,
        spindle_off_from_start_line=55,
        spindle_off_lines=(56, 57),
        spindle_off_since=65,
        restores_spindle=True,
        spindle_speed_line=44,
        spindle_speed_feed_line=58,
        standing_spindle_line=50,
        standing_from_start_line=57,
        carried_speeds=(SpindleSpeed(60.0, 61), SpindleSpeed(60.0, 62)),
        carried_from_start=SpindleSpeed(60.0, 63),
        carried_direction_lines=(66, 67),
        turning_tools=(replace(tool, line=69),),
        feeding_tools=(replace(tool, line=70),),
        slowest_speed=SpindleSpeed(51.0, 52),
        fastest_speed=SpindleSpeed(53.0, 54),
        lost_speed_line=68,
        orient_line=59,
        reverse_line=48,
        synchronized_line=49,
        surface_speed_line=57,
        sideways_offset=SidewaysOffset(45, 46.0, 47.0),
        unsupported=Unsupported("no_end", 27),
        tool_table_line=28,
        unset_parameter=ParameterUse("#100", 29),
        seconds=Seconds(30.0, 31.0, 32.0),
    )
    nothing = Summary(summary.extents)
    unset = [
        field.name
        for field in fields(Summary)
        if field.name != "extents" and getattr(summary, field.name) == getattr(nothing, field.name)
    ]
    assert unset == [], "Neue Felder gehören auch hierher."

    assert Summary.from_document(json.loads(summary.as_json())) == summary
    assert Summary.from_document(json.loads(nothing.as_json())) == nothing


def test_two_tools_need_the_same_reference_whatever_the_sign(tmp_path: Path) -> None:
    """# SAFETY: Wer von der Spindelnase nach unten misst, hat negative Längen. Da blieb die Warnung
    aus."""
    tools = (ToolData(5, -50.0, 6.0), ToolData(7, -70.0, 8.0))
    text = "F600\nT5 M6\nG1 Z-10\nT7 M6\nG1 Z-20\nM2\n"

    _, summary = _interpret(tmp_path, text, tools=tools)

    assert summary.wrong_lengths == (WrongLength(7, 5, 0.0, -70.0),)
    assert summary.uncompensated == (UsedTool(5, 3), UsedTool(7, 5))


# ---- Der Text des Programms ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "words"),
    [
        ("G1 X10 M6", (("g", 1.0), ("x", 10.0), ("m", 6.0))),
        ("m 0 6 1 . q-5", (("m", 61.0), ("q", -5.0))),
        ("M61.00001", (("m", 61.0),)),  # LinuxCNC lässt so viel Abstand zur ganzen Zahl
        ("G[10+#1] L#<_l> M#[2*[3]]", (("g", None), ("l", None), ("m", None))),
        ("T-sin[30]*2 M ##5 (M61) ; M99", (("t", None), ("m", None))),
        ("Tatan[1]/[2]", (("t", None),)),
        ("#<t1>=[#2 MOD 3] #3=5", ()),
        ("o1 while [#1 LT 3]", None),
        ("N10 o<m6> call [1]", None),
        ("G0 X#1 (T5 M6)", None),
        # Sätze, die in fast jeder Zeile stehen können und nichts Verstecktes tun.
        ("G01 Y2", None),
        ("G90 G1 X1 M8", None),
        ("G53 G0 X[abs[cos[30]]] M09", None),
        ("G91.1 M48 M68", None),
        # So ähnlich sehen welche aus, die auffallen müssen.
        ("G10 L0", (("g", 10.0), ("l", 0.0))),
        ("G5.1 X1", (("g", 5.1), ("x", 1.0))),
        ("G49 M66", (("g", 49.0), ("m", 66.0))),
        ("X1 M03 S#1", (("x", 1.0), ("m", 3.0), ("s", None))),
        # Danach glaubt der Interpreter die Spitze woanders, ohne dass sich etwas bewegt.
        ("G52 X1", (("g", 52.0), ("x", 1.0))),
        ("G59.1", (("g", 59.1),)),
        ("G92.1", (("g", 92.1),)),
        ("G43 G41", (("g", 43.0), ("g", 41.0))),
        ("M02", (("m", 2.0),)),
        ("G+43 X+1 M++53", (("g", 43.0), ("x", 1.0), ("m", 53.0))),
        ("G+1 X+1 M+8", None),
        ("M30", (("m", 30.0),)),
        ("M100", (("m", 100.0),)),
        ("M[3]", (("m", None),)),
    ],
)
def test_a_block_is_read_like_linuxcnc_reads_it(
    line: str, words: tuple[tuple[str, float | None], ...] | None
) -> None:
    """Gewöhnliche Geraden brauchen das nicht. Es wären in großen Programmen zu viele."""
    assert ProgramText(line.encode()).block(1) == (None if words is None else Block(words))


@pytest.mark.parametrize("line", ["S FIX[900.5]", "sabs[-900]", "S SIN[#1]", "S-ABS[9]", "M1"])
def test_whatever_concerns_the_spindle_is_noticed(line: str) -> None:
    """Auch eine Drehzahl aus einer Funktion, und eine Pause, in der sie vielleicht läuft."""
    block = ProgramText(line.encode()).block(1)
    assert block is not None
    assert block.words == ((("m", 1.0),) if line == "M1" else (("s", None),))


def test_the_marks_stand_where_linuxcnc_reports_them() -> None:
    """Hinter einem Semikolon gälte die Marke als Teil des Kommentars, und niemand meldete sie."""
    mark = f"(msg,{MARK})"
    long = "M6" + " " * 247
    program = f"T5 M6\r\nG1 X1\n\nM6 (a;b) ; aus\n(M6)\no1 if [#1 LT 2]\n{long}\nM{'0' * 252}\nM2"

    lines = ProgramText(program.encode()).with_marks().decode().split("\n")

    assert lines == [
        f"T5 M6\r{mark}",
        "G1 X1",
        "",
        f"M6 (a;b) {mark}",
        "(M6)",
        "o1 if [#1 LT 2]",
        f"m6{mark}",
        f"M{'0' * 252}",  # LinuxCNC liest sie nicht, und das soll auch die Vorschau melden
        f"M2{mark}",
    ]
    with pytest.raises(PreviewError, match="zu lang") as error:
        ProgramText(f"\nM{'0' * 248}6".encode()).with_marks()
    assert error.value.line == 2


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("G0 X1\n(M4 Schraube)\nm 04 s900\nG95\n", SpindleUse(3, None, 4)),
        ("; G33\n\nG84 Z-9 R2\nG 033.1 Z1 K1\nG76 P1", SpindleUse(None, 3, 4)),
        ("G74 Z-9\r\nM3 S1 m4", SpindleUse(2, 1, None)),
        ("G97 S1 M3\n(G96)\ng 096 d9 s2\nG96", SpindleUse(surface_speed_line=3)),
        ("M20\nM 1(a)9 R0", SpindleUse(orient_line=2)),
        ("M+4\nG+84 Z1\nG+33 Z1\nG+96 S2", SpindleUse(1, 2, 3, 4)),
        ("G(x)9 5 (M4)\nG(M4)1", SpindleUse(None, None, 1)),
        ("M40 M3\nG0 X4\nG43 H4\nT4 M6\nG1 X#4 M5\nG91.1", SpindleUse()),
        ("#<m4> = 1\n(G95, siehe M4)\nG1 X[#<m4> + 4]", SpindleUse()),
    ],
)
def test_the_text_tells_what_a_program_wants_of_the_spindle(
    text: str, expected: SpindleUse
) -> None:
    """In Kommentaren ist M4 meist eine Schraube."""
    assert spindle_use(text.encode()) == expected


def test_a_percent_sign_below_blank_lines_does_not_shift_the_numbers(tmp_path: Path) -> None:
    """LinuxCNC zählt ab dem ``%``. Befunde und Warnungen gehörten dann zu anderen Zeilen."""
    text = "\n \n%\nT9 M6\nG43\nG0 Z-10\nM2\n%\n"

    recorder, summary = _interpret(tmp_path, text)

    assert (tmp_path / PROGRAM_FILE).read_text().startswith("%\n\n \nT9 M6")
    assert summary.without_length == (UsedTool(9, 6),)
    assert [path.line for path in recorder.paths] == [4, 6]


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("G10 L1 P5 Z14", 3),
        ("g 1 0 l 1 1 p5 z#5063", 3),
        ("G10 P5 Z0 L10.", 3),
        ("G10 L2 P1 Z14", None),
        ("G10 L20 P1 Z0", None),
        ("G1 X10 (G10 L1)", None),
        ("X10 ; G10 L1", None),
    ],
)
def test_a_program_that_changes_tools_is_noticed(line: str, found: int | None) -> None:
    """# SAFETY: Nach dem nächsten Wechsel führe die Maschine anders als die Vorschau."""
    recorder = make_recorder(text=ProgramText(f"G0 X1\n\n{line}".encode()))

    begin_line(recorder, 3)

    summary = recorder.finish()
    assert (summary.tool_table_line, recorder.unsupported) == (found, None)


@pytest.mark.parametrize(
    ("program", "name", "line"),
    [
        ("M66 P0 L3 Q5\no1 if [#5399 EQ 1]\nG0 X1\no1 endif", "#5399", 2),
        ("#5399=0\nM66 P0 L0\nG0 X#5399", "#5399", 3),
        ("G38.2 Z-9 F50\nG0 Z#5063", "#5063", 2),
        ("o1 if [EXISTS[#<_Shift>]]\nG0 X1\no1 endif", "#<_shift>", 1),
        ("G0 X1\no1 if [#<_spindle_on> EQ 1]", "#<_spindle_on>", 2),
        ("o1 call\no2 if [#<_value_returned> EQ 1]", "#<_value_returned>", 2),
        ("G0 X1\nG0 X[#<_rpm>/100]", "#<_rpm>", 2),
        # LinuxCNC versteht mehr als eine Schreibweise.
        ("M66 P0 L0\nG0 X#05399", "#5399", 2),
        ("G0 X1\nM066 P0 L0\nG0 X#[5000+399]", None, 3),
        ("G38.3 Z-9 F50\nG0 Z##7", None, 2),
    ],
)
def test_a_value_that_only_the_machine_knows_is_noticed(
    program: str, name: str | None, line: int
) -> None:
    """# SAFETY: Der Interpreter nennt irgendetwas dafür, und die Maschine nimmt den anderen Weg."""
    assert ProgramText(program.encode()).first_open_value() == ParameterUse(name, line)


@pytest.mark.parametrize(
    "program",
    [
        "G0 X#5221 Y#5161 Z#5403",  # Nullpunkt, G28 und Werkzeuglänge kennt die Vorschau.
        "G0 X[#<_x>+1] Y#<_abs_y>",
        "#5399=0",
        "G0 X1 (Tiefe #5063) ; #5399",
        "#<depth>=3\nG1 Z-#<depth> F100",
        "G0 X#100",  # Ob es den vorher setzt, weiß nur der Interpreter.
        "#1=5\nG0 X#[100+#1]",  # Ohne G38 und M66 misst die Maschine nichts.
    ],
)
def test_what_the_preview_knows_is_no_reason_to_ask(program: str) -> None:
    assert ProgramText(program.encode()).first_open_value() is None


def test_offsets_in_x_and_y_count_as_well(tmp_path: Path) -> None:
    tool = ToolData(5, 50.0, 6.0, 1.5, -2.5)
    (tmp_path / PROGRAM_FILE).write_text("M2\n")
    (tmp_path / PARAMETER_FILE).write_text("")
    recorder, _ = _interpret(tmp_path, "M2\n", tools=(tool,))

    assert recorder.get_tool(1)[:5] == (5, 1.5, -2.5, 50.0, 0.0)


def test_the_tool_in_the_spindle_counts_from_the_first_move(tmp_path: Path) -> None:
    start = replace(START, tool=5, offsets=Offsets(tool=(0.0, 0.0, 50.0)))

    recorder, summary = _interpret(tmp_path, "G0 X10\nM2\n", start=start)

    assert [(tool.number, tool.line) for tool in summary.tools] == [(5, 1)]
    assert _points(recorder, 0)[0] == (5.0, 6.0, -52.0)
    assert summary.extents[2].max_mm == pytest.approx(-2.0)


def test_waiting_before_the_first_move_counts_as_well(tmp_path: Path) -> None:
    """Etwa bis die Spindel dreht. In der Dauer und in der Restzeit fehlte das."""
    recorder, summary = _interpret(tmp_path, "G4 P5\nG0 X20\nG4 P2\nM2\n")

    assert summary.seconds.dwell == pytest.approx(7.0)
    assert [path.dwell_seconds for path in recorder.paths] == [7.0]
    _, only_waiting = _interpret(tmp_path, "G4 P5\nM2\n")
    assert only_waiting.seconds.total() == pytest.approx(5.0)


def test_all_missing_tools_are_found_at_once(tmp_path: Path) -> None:
    """LinuxCNC bricht beim ersten ab. Der Rest des Programms ist trotzdem geprüft."""
    _, summary = _interpret(tmp_path, "T5 M6\nT12 M6\nG0 X450\nT13 M6\nG0 X1\nM2\n")

    assert [(tool.number, tool.line) for tool in summary.missing_tools] == [(12, 2), (13, 4)]
    assert summary.extents[0].max_mm == pytest.approx(450.0)
    assert summary.extents[0].max_line == 3


def test_many_missing_tools_cost_only_one_more_pass(tmp_path: Path) -> None:
    """Jeder Durchgang dauert so lange wie das Programm groß ist. Mit 42 Werkzeugen gab die Prüfung
    nach 25 s auf und nannte kein einziges."""
    text = "".join(f"T{number} M6\nG0 X{number}\n" for number in range(5, 45)) + "M2\n"

    _, summary = _interpret(tmp_path, text)

    assert _count_passes(tmp_path, text) == 2
    expected = [number for number in range(5, 45) if number not in {5, 7, 9}]
    assert sorted(tool.number for tool in summary.missing_tools) == expected


def test_only_a_tool_word_names_a_missing_tool(tmp_path: Path) -> None:
    """„LT 100“ erschien als fehlendes Werkzeug T100."""
    text = "T12 M6\no1 while [#1 LT 100]\n#2=ATAN[1]/[5] #3=SQRT[4]\nX5 T13\nM2\n"

    assert list(ProgramText(text.encode()).tools()) == [UsedTool(12, 1), UsedTool(13, 4)]


def test_what_is_known_counts_even_if_the_preview_gives_up(tmp_path: Path) -> None:
    """Der Start ist schon wegen des Werkzeugs gesperrt, nicht nur unbestätigt."""
    with pytest.raises(PreviewError) as error:
        _interpret(tmp_path, "T12 M6\nG1 X10 F600\nG1 X0\nAGAIN\n", limits=Limits(points=1000))

    assert error.value.reason == "preview_limit"
    assert error.value.missing_tools == (UsedTool(12, 1),)


# ---- Was der Interpreter über die Maschine erfährt ---------------------------------------------


def test_after_a_change_the_interpreter_knows_where_the_machine_stands(tmp_path: Path) -> None:
    """# SAFETY: Er kannte nur das Ende der letzten Geraden. Nach Bogen und Wechsel führte ein
    relativer Weg woandershin als auf der Maschine (B-82)."""
    gcode = _module(tmp_path, "F600\nG1 X10\nG2 X30 I10 J0\nT5 M6\nM2\n")

    assert gcode.positions[-1] == pytest.approx((30.0, 6.0, 0.0))


def _clear_for_a_change(recorder: Recorder, *place: float) -> None:
    """So meldet LinuxCNC die Fahrt nach oben, mitten im Satz mit ``M6`` und ohne eigene Zeile."""
    recorder.next_line(state_of(-1))
    recorder.straight_traverse(*inches(*place), *(0.0,) * 6)


_SLANTING = ProgramText(b"G41 D5\nG40 G0 X1 Y1\nG0 Z5\nG0 Z[FIX[2]] X9\nT5 M6 X7\nG0 Z9")


def _slanting_move(
    line: int, end: tuple[float, ...], *, up_to: float | None = None, **options: Any
) -> SlantingMove | None:
    return _slanting_moves(line, end, up_to=up_to, **options)[0]


def _slanting_moves(
    line: int, end: tuple[float, ...], *, up_to: float | None = None, **options: Any
) -> tuple[SlantingMove | None, SlantingMove | None]:
    """Ein Schnitt von (0, 0, 2) nach (10, 20, -30), dann in einer Zeile weiter nach ``end``.

    Mit ``up_to`` fährt das Werkzeug davor so weit heraus. Zurück kommt, was davon gefährlich ist
    und was harmlos scheint.
    """
    view = View()
    recorder = make_recorder(view=view, text=_SLANTING, **options)
    recorder.straight_traverse(*inches(0.0, 0.0, 2.0), *(0.0,) * 6)
    recorder.straight_feed(*inches(10.0, 20.0, -30.0), *(0.0,) * 6)
    if up_to is not None:
        recorder.straight_traverse(*inches(10.0, 20.0, up_to), *(0.0,) * 6)
    begin_line(recorder, line)
    x, y, z = end
    view.position_error = (x - 10.0, y - 20.0, 0.0)  # Dort steht LinuxCNC, wie es glaubt.
    recorder.straight_traverse(*inches(x, y, z), *(0.0,) * 6)
    summary = recorder.finish()
    return summary.slanting_move, summary.slanting_move_in_air


@pytest.mark.parametrize(
    ("line", "end", "found"),
    [
        (3, (13.0, 24.0, 5.0), 5.0),
        (3, (10.0, 17.0, 5.0), 3.0),
        (3, (10.0005, 20.0, 5.0), None),
        # Hier will der Satz dorthin.
        (2, (13.0, 24.0, -30.0), None),
        (4, (13.0, 24.0, 5.0), None),
    ],
)
def test_a_line_that_only_names_z_must_not_move_x_and_y(
    line: int, end: tuple[float, ...], found: float | None
) -> None:
    """# SAFETY: Nach ``G40`` führe es sonst im Eilgang durch die fertige Kontur (B-105)."""
    move = _slanting_move(line, end)

    assert (None if move is None else (move.line, pytest.approx(move.sideways_mm))) == (
        None if found is None else (line, found)
    )


@pytest.mark.parametrize(
    ("up_to", "asks"), [(-29.0, True), (1.9, True), (2.0, False), (5.0, False)]
)
def test_above_the_workpiece_a_slanting_move_does_no_harm(up_to: float, asks: bool) -> None:
    """Erst herausfahren, dann ``G40``: So macht es auch das Beispiel von LinuxCNC. Wo das Material
    beginnt, weiß niemand genau. Sicher darüber ist, wo das Werkzeug eingetaucht ist."""
    assert (_slanting_move(3, (13.0, 24.0, 9.0), up_to=up_to) is not None) is asks


def test_the_place_linuxcnc_believes_in_counts_in_the_unit_of_the_program() -> None:
    view = View()
    recorder = make_recorder(view=view, text=_SLANTING)
    recorder.straight_feed(*inches(10.0, 20.0, -30.0), *(0.0,) * 6)
    view.in_inches = True
    begin_line(recorder, 3)
    view.position_error = inches(3.0, 4.0, 0.0)
    recorder.straight_traverse(*inches(13.0, 24.0, 5.0), *(0.0,) * 6)

    assert recorder.finish().slanting_move == SlantingMove(3, pytest.approx(5.0))


def test_what_compensation_holds_back_is_no_slanting_move() -> None:
    """LinuxCNC gibt den letzten Weg erst mit dem Satz danach heraus, auch wenn der nur Z nennt."""
    view = View()
    view.is_compensating = True
    recorder = make_recorder(view=view, text=_SLANTING)
    recorder.straight_feed(*inches(10.0, 20.0, -30.0), *(0.0,) * 6)

    _move_to(recorder, 3, 13.0, 24.0, -30.0)

    assert recorder.finish().slanting_move is None


def _move_to(recorder: Recorder, line: int, *place: float) -> None:
    """Fahre in einer Zeile dorthin, wo LinuxCNC sich schon glaubt."""
    begin_line(recorder, line)
    here = recorder._view.position  # type: ignore[attr-defined]
    x, y, _ = place
    recorder._view.position_error = (x - here[0], y - here[1], 0.0)  # type: ignore[attr-defined]
    recorder.straight_traverse(*inches(*place), *(0.0,) * 6)
    recorder._view.position_error = (0.0, 0.0, 0.0)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("circle", "z"),
    [
        # Ein voller Kreis endet, wo er beginnt.
        ({"end": (10.0, 20.0, -30.0), "center": (5.0, 20.0), "turns": 1}, -30.0),
        # Eine Schraube nach unten schneidet fast schon in der Höhe, in der sie beginnt.
        ({"end": (10.0, 20.0, -40.0), "center": (5.0, 20.0), "turns": 1}, -30.5),
    ],
)
def test_a_circle_is_a_cut_wherever_it_ends(circle: dict[str, Any], z: float) -> None:
    recorder = make_recorder(view=View(), text=_SLANTING)
    recorder.straight_traverse(*inches(10.0, 20.0, 5.0), *(0.0,) * 6)
    recorder.straight_traverse(*inches(10.0, 20.0, -30.0), *(0.0,) * 6)
    arc_to(recorder, *circle.values())
    recorder.straight_traverse(*inches(10.0, 20.0, z), *(0.0,) * 6)

    _move_to(recorder, 3, 13.0, 24.0, 5.0)

    assert recorder.finish().slanting_move == SlantingMove(3, pytest.approx(5.0))


@pytest.mark.parametrize(
    ("way", "asks"),
    [
        # Außen herum fährt fast jeder im Eilgang neben dem Teil auf Tiefe. Oben ist, woher er kam.
        ([("rapid", 0.0, -30.0), ("feed", 9.0, -30.0), ("rapid", 9.0, -25.0)], True),
        ([("rapid", 0.0, -30.0), ("feed", 9.0, -30.0), ("rapid", 9.0, 5.0)], False),
        # Nach einer Anfahrt aus großer Höhe zählt, wo das Eintauchen beginnt.
        ([("rapid", 0.0, 2.0), ("feed", 0.0, -30.0), ("feed", 9.0, -30.0)], True),
        ([("rapid", 0.0, 2.0), ("feed", 0.0, -30.0), ("rapid", 0.0, 2.0)], False),
        ([("rapid", 0.0, 2.0), ("feed", 9.0, -30.0), ("rapid", 9.0, 2.0)], False),
        # Hier stand es schon, als das Programm begann. Bekannt ist nur der Schnitt selbst.
        ([("feed", 9.0, 5.0)], True),
    ],
)
def test_above_is_where_the_tool_came_from(way: list[tuple[str, float, float]], asks: bool) -> None:
    recorder = make_recorder(view=View(), text=_SLANTING)
    recorder.straight_traverse(*inches(0.0, 0.0, 5.0), *(0.0,) * 6)
    for motion, x, z in way:
        move = recorder.straight_traverse if motion == "rapid" else recorder.straight_feed
        move(*inches(x, 0.0, z), *(0.0,) * 6)
    _, _, z = way[-1]
    _move_to(recorder, 3, 13.0, 4.0, z + 40.0)

    summary = recorder.finish()
    assert (summary.slanting_move is not None) is asks
    assert (summary.slanting_move_in_air is not None) is not asks


def test_on_the_way_down_nobody_knows_where_the_workpiece_begins() -> None:
    """# SAFETY: Vor dem ersten Schnitt führe es schräg im Eilgang ins volle Material."""
    recorder = make_recorder(view=View(), text=_SLANTING)
    recorder.straight_traverse(*inches(0.0, 0.0, 5.0), *(0.0,) * 6)

    _move_to(recorder, 3, 3.0, 4.0, -30.0)

    assert recorder.finish().slanting_move == SlantingMove(3, pytest.approx(5.0))


def test_an_arc_may_slant_as_well() -> None:
    view = View()
    recorder = make_recorder(view=view, text=_SLANTING)
    recorder.straight_feed(*inches(10.0, 20.0, -30.0), *(0.0,) * 6)
    begin_line(recorder, 3)
    view.position_error = (3.0, 4.0, 0.0)
    arc_to(recorder, (13.0, 24.0, -30.0), (11.5, 22.0), 1)

    assert recorder.finish().slanting_move == SlantingMove(3, pytest.approx(5.0))


def test_at_the_beginning_the_tool_may_still_stand_in_the_workpiece() -> None:
    recorder = make_recorder(view=View(), text=_SLANTING)

    _move_to(recorder, 3, 3.0, 4.0, 50.0)

    assert recorder.finish().slanting_move == SlantingMove(3, pytest.approx(5.0))


def test_it_is_said_how_many_lines_move_x_and_y_along() -> None:
    """Sonst bestätigt jemand die eine und weiß nichts von den anderen."""
    recorder = make_recorder(view=View(), text=_SLANTING)
    recorder.straight_traverse(*inches(0.0, 0.0, 5.0), *(0.0,) * 6)
    recorder.straight_feed(*inches(1.0, 0.0, -30.0), *(0.0,) * 6)
    for line, x in ((3, 4.0), (3, 8.0), (6, 9.0)):
        _move_to(recorder, line, x, 0.0, -30.0)

    assert recorder.finish().slanting_move == SlantingMove(3, pytest.approx(3.0), 1)


@pytest.mark.parametrize(
    ("code", "names"),
    [
        (b"G0 X1", True),
        (b"G0 Z5 y[#<z>]", True),
        (b"G0 @5 ^30", True),
        (b"G0 ^30", True),
        (b"G53 G0 Z0 (X bleibt)", False),
        (b"G0 Z[FIX[2] + EXP[1]]", False),
        (b"G0 Z#<x>", False),
        (b"G0 Z[#<_y> + 1] X#<z>", True),
        (b"G0 Z[1 XOR 0]", False),
        (b"G0 Z[1 XOR 0] X1", True),
    ],
)
def test_a_line_names_x_or_y_or_neither(code: bytes, names: bool) -> None:
    assert ProgramText(b"M5\n" + code).names_x_or_y(2) is names


def test_the_height_counts_where_the_tool_really_ends() -> None:
    """# SAFETY: ``G49`` ändert nur die Rechnung. Mit ihr stand das Werkzeug scheinbar um seine
    ganze Länge höher, also über dem Teil, und die Fahrt durch die Kontur fiel nicht auf."""
    tools = {1: ToolData(5, 50.0, 6.0)}
    recorder = make_recorder(view=View(), text=_SLANTING, tools=tools)
    recorder.change_tool(1)
    recorder.tool_offset(*inches(0.0, 0.0, 50.0), *(0.0,) * 6)
    x, y, z = recorder._tip
    recorder.straight_traverse(*inches(x, y, z - 5.0), *(0.0,) * 6)
    recorder.straight_feed(*inches(x + 10.0, y, z - 30.0), *(0.0,) * 6)
    recorder.tool_offset(*inches(0.0, 0.0, 0.0), *(0.0,) * 6)

    _move_to(recorder, 3, x + 13.0, y + 4.0, z + 40.0)

    summary = recorder.finish()
    assert summary.slanting_move == SlantingMove(3, pytest.approx(5.0))
    assert summary.slanting_move_in_air is None


@pytest.mark.parametrize(
    ("up_to", "down_to", "asks"),
    [(5.0, -30.0, True), (5.0, 1.9, True), (5.0, 2.0, False), (5.0, 9.0, False)],
)
def test_the_whole_way_must_stay_above_the_workpiece(
    up_to: float, down_to: float, asks: bool
) -> None:
    """# SAFETY: Schräg nach unten steht der Fräser danach um seinen Halbmesser im Teil."""
    (dangerous, harmless) = _slanting_moves(3, (13.0, 24.0, down_to), up_to=up_to)
    assert (dangerous is not None, harmless is not None) == (asks, not asks)


def test_a_program_without_compensation_and_offsets_is_not_searched() -> None:
    """Bei Hunderttausenden Sätzen kostete es Zeit."""
    assert ProgramText(b"T5 M6\nG1 X1 Z-1 F600").may_mislead is False
    assert ProgramText(b"G10 L2 P0 X1 R30").may_mislead is True
    assert ProgramText(b"G41 D5").may_mislead is True


def test_going_home_moves_x_and_y_on_purpose() -> None:
    """``G28`` ohne Achse. LinuxCNC glaubt dabei nicht, schon dort zu sein."""
    view = View()
    recorder = make_recorder(view=view, text=_SLANTING)
    recorder.straight_feed(*inches(10.0, 20.0, -30.0), *(0.0,) * 6)
    begin_line(recorder, 3)
    recorder.straight_traverse(*inches(100.0, 100.0, 0.0), *(0.0,) * 6)

    assert recorder.finish().slanting_move is None


@pytest.mark.parametrize(("y", "asks"), [(20.0, False), (17.0, True)])
def test_the_way_up_before_a_change_names_no_axis_at_all(y: float, asks: bool) -> None:
    """Auch wenn im selben Satz wie ``M6`` ein X steht. Das gilt erst danach."""
    recorder = make_recorder(text=_SLANTING)
    recorder.straight_feed(*inches(10.0, 20.0, -30.0), *(0.0,) * 6)
    begin_line(recorder, 5)
    _clear_for_a_change(recorder, 10.0, y, 0.0)

    found = recorder.finish().slanting_move
    assert (found == SlantingMove(5, pytest.approx(3.0))) if asks else (found is None)


def test_a_lost_move_is_noticed_although_the_same_line_begins_anew() -> None:
    """# SAFETY: Eine Schleife aus einem einzigen Satz mit ``M6``. Im zweiten Durchgang fährt er im
    Eilgang, und der verdeckte, dass LinuxCNC den Vorschub im ersten ausgelassen hat."""
    recorder = make_recorder(text=ProgramText(b"T5 M6 G[#1] X[#2]"))
    begin_line(recorder, 1)
    recorder.change_tool(0)
    recorder.straight_feed(*inches(9.0, 0.0, 0.0), *(0.0,) * 6)
    _clear_for_a_change(recorder, 9.0, 0.0, 25.4)
    recorder.next_line(state_of(1))
    recorder.change_tool(0)
    recorder.straight_traverse(*inches(5.0, 0.0, 0.0), *(0.0,) * 6)

    assert recorder.finish().unsupported == Unsupported("lost_move", 1)


def test_behind_the_way_up_the_same_line_goes_on() -> None:
    """In einer Schleife aus einem einzigen Satz weiß der Interpreter dort noch nichts vom letzten
    Wechsel. Verglichen fiel die ganze Vorschau aus, und das Programm lief ungeprüft."""
    view = View()
    recorder = make_recorder(view=view, text=ProgramText(b"G20 T5 M6 G0 Z-1"))
    begin_line(recorder, 1)
    recorder.change_tool(0)
    view.position_error = (0.0, 0.0, 20.0)
    _clear_for_a_change(recorder, 0.0, 0.0, 25.4)
    recorder.next_line(state_of(1))
    # Umgeschaltet wird erst nach dem Wechsel, und dann muss schon die neue Zahl dastehen.
    assert view.told_position == pytest.approx((0.0, 0.0, 1.0))

    with pytest.raises(PreviewError, match="nicht sicher, wo LinuxCNC"):
        recorder.next_line(state_of(2))


def test_the_module_learns_of_everything_it_does_not_notice() -> None:
    """# SAFETY: Auch ein Spline nimmt von dort die Höhe. Nach einer Schraube fuhr er in der
    Vorschau 15 mm höher als auf der Maschine."""
    view = View()
    recorder = make_recorder(view=view)
    recorder.straight_traverse(*inches(10.0, 20.0, -30.0), *(0.0,) * 6)
    recorder.tool_offset(*inches(0.0, 0.0, 50.0), *(0.0,) * 6)
    assert view.told_position == pytest.approx((10.0, 20.0, -80.0))
    recorder.set_g5x_offset(2, *inches(1.0, 2.0, 5.0), *(0.0,) * 6)
    recorder.set_xy_rotation(90.0)
    recorder.set_g92_offset(*inches(0.0, 0.0, 1.0), *(0.0,) * 6)
    # Die Achsen stehen noch immer. Nur die Zahlen dafür sind neue.
    assert view.told_position == pytest.approx((18.0, -9.0, -86.0))
    arc_to(recorder, (18.0, -9.0, -90.0), (8.0, -9.0), 1)
    assert view.told_position == pytest.approx((18.0, -9.0, -90.0))


@pytest.mark.parametrize(
    ("program", "in_inches", "scale"),
    [
        (b"T5 M6", False, 1.0),
        (b"T5 M6", True, 1 / MM),
        (b"G20 T5 M6", False, 1 / MM),  # umgeschaltet wird erst nach dem Wechsel
        (b"T5 M6 G21", True, 1.0),
        (b"T5 M6 #<g20>=1", False, 1.0),
    ],
)
def test_the_position_is_told_in_the_unit_of_the_program(
    program: bytes, in_inches: bool, scale: float
) -> None:
    """Ein Zollprogramm stand nach dem Wechsel scheinbar 1,8 m weiter oben."""
    view = View()
    recorder = make_recorder(view=view, text=ProgramText(b"G0 X1\n" + program))
    recorder.straight_traverse(*inches(10.0, 20.0, -30.0), *(0.0,) * 6)
    view.in_inches = in_inches

    begin_line(recorder, 2)

    assert view.told_position == pytest.approx((10.0 * scale, 20.0 * scale, -30.0 * scale))


def test_the_length_waits_in_the_other_unit() -> None:
    """LinuxCNC fragt danach nur, wenn das Programm die Einheit wechselt. Zweimal nacheinander
    galt beim zweiten Mal die falsche."""
    view = View()
    recorder = make_recorder(view=view, text=ProgramText(b"G43\nG20\nG21\nG1 X1"))
    recorder.tool_offset(*inches(0.0, 0.0, 50.8), *(0.0,) * 6)
    assert view.told_offset[2] == pytest.approx(2.0)

    begin_line(recorder, 2)
    assert view.told_offset[2] == pytest.approx(2.0)
    view.in_inches = True
    begin_line(recorder, 3)
    assert view.told_offset[2] == pytest.approx(50.8)
    view.in_inches = False
    begin_line(recorder, 4)
    assert view.told_offset[2] == pytest.approx(2.0)


def test_waiting_for_an_input_continues_where_the_machine_stands() -> None:
    """# SAFETY: Nach G40 ohne Weg steht die Spitze neben der Bahn. LinuxCNC merkt es beim Warten,
    die Vorschau nicht, und danach fehlte ihr der Halbmesser des Fräsers."""
    view = View()
    recorder = make_recorder(view=view, text=ProgramText(b"G40\nM66 P0 L0\nG91 G1 X10"))
    recorder.straight_feed(*inches(103.0, 50.0, 0.0), *(0.0,) * 6)
    assert view.moved_to is None

    begin_line(recorder, 2)

    assert view.moved_to == pytest.approx((103.0, 50.0, 0.0))
    assert recorder.unsupported is None


def test_a_preview_that_linuxcnc_contradicts_gives_up() -> None:
    """# SAFETY: Das Netz für alles, was dieses Modul über LinuxCNC nicht weiß."""
    for wrong in ("tool_offset_error", "position_error"):
        view = View()
        recorder = make_recorder(view=view, text=ProgramText(b"T5 M6\nG1\nG1"), tools={1: TOOLS[0]})
        setattr(view, wrong, (0.0, 0.0, 0.0005))
        recorder.change_tool(1)
        begin_line(recorder, 2)  # So viel rundet LinuxCNC.

        setattr(view, wrong, (0.0, 0.0, 0.01))
        recorder.change_tool(1)
        with pytest.raises(PreviewError) as error:
            begin_line(recorder, 3)

        assert (error.value.line, error.value.reason) == (3, "internal_error")


@pytest.mark.parametrize("line", ["o1 endsub", "N5 o<x> return", "M99", "n 7 M 98 P1"])
def test_leaving_a_subprogram_is_checked_one_line_later(line: str) -> None:
    """Dort stellt M73 Versätze zurück, bevor der Interpreter die Zeile meldet."""
    view = View()
    text = ProgramText(f"T5 M6\n{line}\nG1".encode())
    recorder = make_recorder(view=view, text=text, tools={1: TOOLS[0]})
    recorder.change_tool(1)
    view.position_error = view.tool_offset_error = (9.0, 0.0, 0.0)
    begin_line(recorder, 2)

    with pytest.raises(PreviewError) as error:
        begin_line(recorder, 3)

    assert error.value.line == 3


@pytest.mark.parametrize(
    ("code", "refused"),
    [
        *((f"G{number} Q100 X9 Z-9 D1", True) for number in (70, 71, 71.1, 71.2, 72, 72.1, 72.2)),
        ("G73 X9 Z-9 R2 Q1", False),  # Damit bohrt auch eine Fräse.
        ("G7 X9", False),
    ],
)
def test_a_mill_does_not_turn(code: str, refused: bool) -> None:
    recorder = make_recorder(text=ProgramText(b"G0 X1\n" + code.encode()))
    begin_line(recorder, 2)

    assert recorder.unsupported == (Unsupported("turning_cycle", 2) if refused else None)


@pytest.mark.parametrize("cycle", [81, 82, 83, 85, 86, 89, 73, 74, 84, 87, 88])
def test_only_finished_cycles_are_allowed(cycle: int) -> None:
    """# SAFETY: G88 hält in der Tiefe, und danach geht es im Eilgang seitwärts weiter."""
    line = f"G{cycle} X9 Z-9 R2 Q1 P0.1\n"
    recorder = make_recorder(text=ProgramText(f"G0 X1\n{line}{line}".encode()))
    begin_line(recorder, 2)
    begin_line(recorder, 3)

    summary = recorder.finish()
    assert summary.unsupported == (
        Unsupported("unfinished_cycle", 2) if cycle in {87, 88} else None
    )
    # Die Spindel kehrt um, und die Achse weiß nichts davon.
    assert summary.tapping_cycle_line == (2 if cycle in {74, 84} else None)


@pytest.mark.parametrize(("mode", "cycle"), [(870, 87), (880, 88), (740, 74), (840, 84), (810, 81)])
def test_a_computed_cycle_shows_in_the_modes(mode: int, cycle: int) -> None:
    """# SAFETY: „G[80+7]“ kam an der Sperre vorbei und „G[80+4]“ an der Frage."""
    line = f"G[80+{cycle - 80}] X9 Z-9 R2\n"
    recorder = make_recorder(text=ProgramText(f"{line}{line}G80\nG0 X1".encode()))
    begin_line(recorder, 2, motion_mode=mode)
    begin_line(recorder, 3, motion_mode=mode)
    begin_line(recorder, 4, motion_mode=800)

    summary = recorder.finish()
    assert summary.unsupported == (
        Unsupported("unfinished_cycle", 1) if cycle in {87, 88} else None
    )
    assert summary.tapping_cycle_line == (1 if cycle in {74, 84} else None)


@pytest.mark.parametrize("spline", ["G5 X9 I1 J1 P1 Q1", "G5.1 X9 I1 J1", "G5.2 X9 Y9 P1", "G5.3"])
def test_no_spline_is_believed(spline: str) -> None:
    """# SAFETY: LinuxCNC lässt gerade Splines aus und fährt den nächsten Eilgang von ihrem Anfang
    aus, 9,5 mm neben der gezeigten Bahn (B-89)."""
    recorder = make_recorder(text=ProgramText(f"G1 X1\n{spline}".encode()))

    begin_line(recorder, 2)

    assert recorder.unsupported == Unsupported("spline", 2)


@pytest.mark.parametrize(
    ("passes", "ends", "refused"),
    [
        (1, [0.001], True),
        (1, [-0.001], False),
        (1, [0.0], False),
        (2, [-0.001, 0.001], True),
        (2, [-0.001, -0.001], False),
    ],
)
def test_a_circle_that_compensation_swallows_is_noticed(
    passes: int, ends: list[float], refused: bool
) -> None:
    """# SAFETY: Mit G41 und G42 nimmt LinuxCNC den Anfang eines Bogens aus dem Weg davor und das
    Ende aus dem Bogen selbst. Liegt es in Fahrtrichtung eine Spur hinter dem Anfang, bleibt vom
    vollen Kreis nichts übrig, und aus einer Helix wird ein Stich senkrecht nach unten (B-93)."""
    view = View()
    text = "G42 D5\nG1 X20\nG3 X20 Y0 I-10 Z-3\nG1 X20 Y5\nG40\nM2"
    recorder = make_recorder(view=view, text=ProgramText(text.encode()))
    recorder.straight_feed(*inches(13.0, 0.0, 0.0), *(0.0,) * 6)
    for _pass, end in zip(range(passes), ends, strict=True):
        view.programmed = (20.0, 0.0, 0.0)
        begin_line(recorder, 3)
        # Das Ende steht schon fest, den Bogen meldet LinuxCNC erst mit dem nächsten Satz.
        view.programmed = (20.0, 0.0, -3.0)
        begin_line(recorder, 4, motion_mode=30)
        recorder.next_line(state_of(3))
        angle = math.radians(end)
        arc_to(recorder, (6 + 7 * math.cos(angle), 7 * math.sin(angle), -3.0), (6.0, 0.0), 1)
        recorder.straight_feed(*inches(13.0, 0.0, 0.0), *(0.0,) * 6)

    assert recorder.finish().unsupported == (
        Unsupported("compensated_circle", 3) if refused else None
    )


def test_an_end_with_compensation_still_on_is_noticed() -> None:
    """# SAFETY: Bis „%“ hält LinuxCNC die letzten Bewegungen noch zurück, und dann verwirft es
    sie. Vom Kreis fehlte alles, und das Programm war „fertig“."""
    view = View()
    recorder = make_recorder(view=view)
    view.is_compensating = True

    assert recorder.finish().unsupported == Unsupported("open_compensation", 1)


@pytest.mark.parametrize("compensation", [b"G41 D1", b"G 042.1 D8", b"G[40+1]", b"G#1"])
def test_every_arc_of_a_compensated_program_is_watched(compensation: bytes) -> None:
    """Davor und danach fragt der Aufzeichner, wo das Programm steht. Springt es, zählt jeder Satz.
    Hinter „%“ darf nichts stehen, sonst erkennt LinuxCNC es nicht."""

    def watched(program: bytes) -> list[bytes]:
        lines = ProgramText(program).with_marks().split(b"\n")
        return [line.partition(b"(")[0] for line in lines if MARK.encode() in line]

    plain = b"%\nG1 X1\nG2 X5 I2\nX9\nX4\n\nX3\nM2\nG3 I1\n%\n"
    assert watched(plain) == [b"M2"]
    compensated = plain.replace(b"X4", compensation)
    assert watched(compensated) == [b"G2 X5 I2", b"X9", compensation, b"M2", b"G3 I1"]
    everything = [b"G1 X1", b"G2 X5 I2", b"X9", compensation, b"X3", b"M2", b"G3 I1"]
    for jump in (b"o1 call", b"/N5 O<a> repeat [2]"):
        assert watched(compensated.replace(b"G3", jump + b"\nG3")) == everything
    assert watched(compensated.replace(b"X3", b"M98 P5")) == [
        *(b"G1 X1", b"G2 X5 I2", b"X9", compensation, b"M98 P5", b"M2", b"G3 I1")
    ]


def test_a_tiny_move_still_moves_the_tip() -> None:
    """# SAFETY: „G0 X0 Y0“ gleich nach dem Setzen des Nullpunkts. Der Kreis danach fehlte im Bild,
    und die Überwachung hielt das richtige Programm an."""
    recorder = make_recorder(text=ProgramText(b"G61\nG2"))
    recorder.straight_feed(*inches(0.0, 5e-7, 0.0), *(0.0,) * 6)
    begin_line(recorder, 2)

    arc_to(recorder, (0.0, 5e-7, 0.0), (6.0, 5e-7), -1)

    x, y, _ = recorder.finish().extents
    assert (x.max_mm, y.min_mm, y.max_mm) == pytest.approx((12.0, -6.0, 6.0), abs=0.01)
    assert recorder.unsupported is None


@pytest.mark.parametrize(
    ("mode", "turns", "end", "plane", "refused"),
    [
        ("G64 P0.05", 3, 5.0, 1, True),
        ("G64 P0.05", -2, -5.0, 1, True),
        ("G64 Q0.02", 2, 5.0, 1, True),
        ("G64 P0.05 Q0.01", 2, 5.0, 1, False),  # so weit, 0,019 mm, weicht der Bogen ab
        ("G64 P0.1", 2, 180.0, 1, False),
        ("G20 G64 P0.001", 2, 5.0, 1, True),
        ("G64 P#1", 2, 5.0, 1, True),
        ("G64 P0.05", 3, 0.0, 1, False),  # genau volle fährt es
        ("G64 P0.05", 1, 5.0, 1, False),
        ("G64 P0.05", 3, 5.0, 2, False),  # nur in XY ersetzt es Bögen
        ("G64 P0.05 Q0", 3, 5.0, 1, False),
        ("G64", 3, 5.0, 1, False),
        ("G61", 3, 5.0, 1, False),
        ("G1 X0", 3, 5.0, 1, False),  # So beginnt jedes Programm.
    ],
)
def test_turns_that_linuxcnc_leaves_out_are_noticed(
    mode: str, turns: int, end: float, plane: int, refused: bool
) -> None:
    """# SAFETY: Drei Umdrehungen hinab, und LinuxCNC stach geradeaus 6 mm tief ein (B-88)."""
    recorder = make_recorder(text=ProgramText(f"G1 X0\n{mode}\nG3".encode()))
    recorder.set_plane(plane)
    begin_line(recorder, 2)
    begin_line(recorder, 3)
    angle = math.radians(end)

    arc_to(recorder, (20 - 20 * math.cos(angle), -20 * math.sin(angle), -6.0), (20.0, 0.0), turns)

    assert recorder.unsupported == (Unsupported("several_turns", 3) if refused else None)


@pytest.mark.parametrize(
    ("program", "refused"),
    [
        ("G64 P0.05\nM70\nG61\nM72\nG3", True),
        ("O7\nM73\nG61\nM99\nG20\nG64 P0.001\nM98 P7\nG3", True),
        ("G64 P0.05\nG61\nM98 P7\nG3", False),
        ("M70\nG61\nM72\nG3", False),
    ],
)
def test_a_restored_tolerance_counts_as_well(program: str, refused: bool) -> None:
    """# SAFETY: ``M72`` und das Ende eines Unterprogramms mit ``M73`` holen ``G64 P`` zurück, und
    das Vorschaumodul meldet nichts davon. Aus drei Umdrehungen wurde wieder ein Stich."""
    recorder = make_recorder(text=ProgramText(program.encode()))
    last = program.count("\n") + 1
    for line in range(2, last + 1):
        begin_line(recorder, line)
    angle = math.radians(5.0)

    arc_to(recorder, (20 - 20 * math.cos(angle), -20 * math.sin(angle), -6.0), (20.0, 0.0), 3)

    assert recorder.unsupported == (Unsupported("several_turns", last) if refused else None)


# ---- Werte von früher und Befehle, die es nicht gibt --------------------------------------------


@pytest.mark.parametrize(
    ("text", "found", "farthest"),
    [
        # Gesetzt wird er nur, wenn er 0 ist.
        ("?#100=30\nG0 X#100\nM2\n", ParameterUse(None, 1), 30.0),
        ("#100=30\nG0 X#100\nM2\n", None, 30.0),
        ("G0 X9\nG0 X#100\nM2\n", ParameterUse("#100", 2), 9.0),
        ("G0 X#100 Y#101\nM2\n", ParameterUse(None, 1), 5.0),
        ("G38.2 X9 F50\nG0 X#5063\nM2\n", ParameterUse("#5063", 2), 9.0),
        # Hier setzt ihn das Programm, aber M66 überschreibt ihn erst auf der Maschine.
        ("#5399=0\nM66 P0 L0\nG0 X#5399\nM2\n", ParameterUse("#5399", 3), 5.0),
        ("G0 X#5221\nM2\n", None, 12.5),  # der Nullpunkt, und den kennt die Vorschau
    ],
)
def test_a_value_left_behind_by_an_earlier_program_is_noticed(
    tmp_path: Path, text: str, found: ParameterUse | None, farthest: float
) -> None:
    """# SAFETY: Gesetzt wird #100 irgendwo, gelten kann trotzdem der alte Wert (B-83). Gezeigt wird
    die Bahn für den Wert 0."""
    _, summary = _interpret(tmp_path, text, parameters=b"5220\t1.0\n5221\t12.5\n")

    assert summary.unset_parameter == found
    assert summary.extents[0].max_mm == pytest.approx(farthest)


@pytest.mark.parametrize(("text", "forgotten"), [("G0 X9\nM2\n", 1), ("G0 X#100\nM2\n", 1)])
def test_results_of_earlier_programs_are_forgotten_as_well(
    tmp_path: Path, text: str, forgotten: int
) -> None:
    """# SAFETY: „#<_value>“ nannte in der Vorschau 0 und auf der Maschine das Ergebnis von vorhin.
    Im zweiten Durchgang wird gerechnet, da darf nichts mehr fehlen."""
    assert _module(tmp_path, text).forgotten == forgotten


@pytest.mark.parametrize(
    ("text", "used"),
    [
        ("o1 sub\nG0 X9\nG0 X#100\no1 endsub\no1 call\nM2\n", ParameterUse("#100", 3)),
        ("%\no1 sub\nG0 X#100\no1 endsub\no1 call\nM2\n%\n", ParameterUse("#100", 3)),
        ("o1 sub\nG0 X9\no1 endsub\no1 call\nG0 X#100\nM2\n", ParameterUse("#100", 5)),
    ],
)
def test_a_value_read_in_a_subprogram_is_named_there(
    tmp_path: Path, text: str, used: ParameterUse
) -> None:
    """LinuxCNC nennt die Zeile des Aufrufs, und die Warnung galt dann einem anderen Parameter."""
    _, summary = _interpret(tmp_path, text)

    assert summary.unset_parameter == used


def test_a_fault_in_a_subprogram_is_named_there(tmp_path: Path) -> None:
    with pytest.raises(PreviewError) as error:
        _interpret(tmp_path, "o1 sub\nG0 X9\nG999\no1 endsub\no1 call\nM2\n")

    assert error.value.line == 3


def test_a_tool_missing_in_a_subprogram_is_named_there(tmp_path: Path) -> None:
    _, summary = _interpret(tmp_path, "o1 sub\nG0 X9\nT3 M6\no1 endsub\no1 call\nM2\n")

    assert summary.missing_tools == (UsedTool(3, 3),)


def test_what_is_refused_stays_refused_without_a_preview(tmp_path: Path) -> None:
    """# SAFETY: „Nicht geprüft“ lässt sich bestätigen. Diese Befehle verstellen auch noch, was das
    nächste Programm fährt."""
    for text, found in (
        ("G0 X9\nM61 Q5\nG999\n", Unsupported("tool_number", 2)),
        ("G999\nG0 X9\nM98 P1 L3\n", Unsupported("counted_call", 3)),
        ("G999\nM61 Q5\n", None),  # Bis dorthin kommt es nicht.
    ):
        with pytest.raises(PreviewError) as error:
            _interpret(tmp_path, text)

        assert error.value.unsupported == found


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("G0 X9\nM61 Q5\nM2\n", Unsupported("tool_number", 2)),
        ("G0 X9\nM 6 1 . Q5\nM2\n", Unsupported("tool_number", 2)),
        ("G0 X9\nM2\nM61 Q5\n", None),
        ("G0 X9\nM[60+1] Q5\nM2\n", Unsupported("computed_code", 2)),
        ("G0 X9\nG[5+5] L1 P5 Z3\nM2\n", Unsupported("computed_code", 2)),
        ("G0 X9\nG[60+4] P0.05\nM2\n", Unsupported("computed_code", 2)),
        ("G0 X9\nG[40+1] D8\nM2\n", Unsupported("computed_code", 2)),
        ("G0 X9\nG10 L[1-1]\nM2\n", Unsupported("computed_code", 2)),
        ("G1 X9 F600\nM99\n", Unsupported("repeat", 2)),
        ("%\nG1 X9 F600\nM99\n%\n", None),  # nach dem % ist dort Schluss
        ("G0 X9\nM101 P1\nM2\n", Unsupported("user_code", 2)),
        ("G0 X9\nT0 M6\nM2\n", None),
        ("G0 X9\nM6\nT5\nM2\n", Unsupported("tool_change", 2)),
        ("T5\nG0 X9\nM6\nM6\nM2\n", Unsupported("tool_change", 4)),
        ("T5 M6\nT5 M6\nM2\n", None),
        ("F600\nT5 M6 G1 Z-5\nM2\n", Unsupported("lost_move", 2)),
        ("F600\nT5 M6 G2 X30 I10 J0\nM2\n", Unsupported("lost_move", 2)),
        ("F600\nT5 M6 G0 Z-5\nG1 X9\nM2\n", None),
        ("F600\nG0 X9\nM66 P0 L0 G1 X12\nM2\n", Unsupported("lost_move", 3)),
        ("G0 X9\nM66 P0 L0 G0 X12\nM2\n", None),  # Einen Eilgang hält LinuxCNC nicht zurück.
        ("G0 X9\nM66 P0 L0\nM2\n", None),
        ("G0 X9\nG90 M66 P0 L0\nM2\n", None),
        ("G0 X9\nM98 P1 L3\nM2\n", Unsupported("counted_call", 2)),
        ("G0 X9\nN5 M98 P1 L#1\nM2\n", Unsupported("counted_call", 2)),
        ("G0 X9\nM98 P1\nM2\n", None),
        ("G0 X9\n/M98 P1 L3\nM2\n", None),
        ("%\nG0 X9\nM2\n%\nM98 P1 L3\n", None),
        ("G0 X9\nG0 X12\n", Unsupported("no_end", 2)),
        ("G0 X9\nG10 L0\nM2\n", Unsupported("tool_table_reload", 2)),
        ("G0 X9 (M61 M99 M101)\nM2\n", None),
        ("M101\nM61 Q5\nM2\n", Unsupported("user_code", 1)),
    ],
)
def test_what_cannot_be_checked_is_named(
    tmp_path: Path, text: str, found: Unsupported | None
) -> None:
    """# SAFETY: „T5 M6 G1 Z-5“ zeigte ein Abheben, das LinuxCNC auslässt. Der Eilgang danach ging
    durch das Werkstück (B-86)."""
    _, summary = _interpret(tmp_path, text)

    assert summary.unsupported == found


def test_without_a_feed_rate_the_program_would_not_run() -> None:
    """Nach einem Wechsel der Einheit nennt das Modul dem Interpreter irgendeinen. Die Prüfung war
    zufrieden, und die Maschine brach ab."""
    recorder = make_recorder(text=ProgramText(b"G1 X1\nG33 Z-5 K1\nX2"))
    recorder.set_feed_rate(0.0)
    begin_line(recorder, 2)
    recorder.straight_feed(*inches(0.0, 0.0, -5.0), *(0.0,) * 6)  # den gibt die Spindel vor
    begin_line(recorder, 3, motion_mode=330)
    recorder.straight_feed(*inches(0.0, 0.0, -6.0), *(0.0,) * 6)

    begin_line(recorder, 1)
    with pytest.raises(PreviewError, match="Vorschub") as error:
        recorder.straight_feed(*inches(1.0, 0.0, 0.0), *(0.0,) * 6)

    assert (error.value.line, error.value.reason) == (1, "program_invalid")


def test_own_parameters_cost_no_second_pass(tmp_path: Path) -> None:
    """Programme mit Parametern brauchten die doppelte Zeit und stießen halb so groß an die
    Grenze."""
    own = _count_passes(tmp_path, "#100=30\nG0 X#100\nM2\n")

    assert (own, _count_passes(tmp_path, "G0 X#100\nM2\n")) == (1, 2)


# ---- Fehler und Grenzen --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "line"),
    [
        (f"({'x' * 251})\nM2\n", 1),
        (f"\n \r\n({'x' * 251})\nM2\n", 3),
        (f"({'x' * 250})\nM2\n", None),
        ("\n" * 2000 + "M2\n", None),
        # Ab der zweiten bemerkt es der Interpreter, und hinter M2 stört es niemanden.
        (f"G0 X1\nM2\n({'x' * 300})\n", None),
    ],
)
def test_what_linuxcnc_does_not_even_open_is_no_valid_program(
    tmp_path: Path, text: str, line: int | None
) -> None:
    """„Prüfen“ im Editor war zufrieden, und das Laden scheiterte dann."""
    if line is None:
        _interpret(tmp_path, text)
        return
    with pytest.raises(PreviewError) as error:
        _interpret(tmp_path, text)

    assert (error.value.reason, error.value.line) == ("program_invalid", line)
    assert "zu lang" in str(error.value)


def test_an_error_names_its_line_and_never_a_path_of_this_computer(tmp_path: Path) -> None:
    """LinuxCNC selbst nennt bei Lesefehlern die Zeile danach."""
    with pytest.raises(PreviewError) as error:
        _interpret(tmp_path, "G0 X1\nG999\nM2\n")

    assert (error.value.line, error.value.reason) == (2, "program_invalid")
    assert str(tmp_path) not in str(error.value)


@pytest.mark.parametrize(
    ("message", "shown"),
    [
        ("EOF in file:/tmp/x/program.ngc seeking o-word: o<part> from line: 1", "„part“"),
        ("Named parameter #<_hal[a.b]> not defined", "HAL-Pins"),
        ("", "LinuxCNC kann das Programm nicht lesen."),
        (
            "Cannot do g1 with zero feed rate",
            "Zu G1 fehlt der Vorschub F. (LinuxCNC: Cannot do g1 with zero feed rate)",
        ),
        ("Something nobody has translated yet", "Something nobody has translated yet"),
    ],
)
def test_what_only_the_preview_cannot_do_is_explained(
    tmp_path: Path, message: str, shown: str
) -> None:
    gcode = SimpleNamespace(parse=lambda *_: (5, 9), strerror=lambda _: message, MIN_ERROR=3)
    (tmp_path / PROGRAM_FILE).write_text("M2\n")
    (tmp_path / PARAMETER_FILE).write_text("")

    with pytest.raises(PreviewError) as error:
        interpret(
            PreviewJob("part.ngc", b"M2\n"),
            tmp_path,
            **{
                **doubles(),
                "load_module": lambda _name: gcode,
                "interpreter_view": lambda _gcode: View(),
            },
        )

    assert shown in str(error.value)


@pytest.mark.parametrize(
    ("text", "limits", "message"),
    [
        ("G1 X10 F600\nG1 X0\nAGAIN\n", Limits(seconds=60.0, points=1000), "mehr als 1.000 Punkte"),
        ("G1 X10 F600\nG1 X0\nAGAIN\n", Limits(seconds=0.1), "nach 0 s abgebrochen"),
        # Ohne jede Bewegung fragt nur LinuxCNC selbst, ob es aufhören soll.
        ("F600\nAGAIN\n", Limits(seconds=0.1), "nach 0 s abgebrochen"),
    ],
)
def test_an_endless_program_ends_at_a_limit(
    tmp_path: Path, text: str, limits: Limits, message: str
) -> None:
    """Früher füllte es den Speicher des Service (B-38)."""
    with pytest.raises(PreviewError) as error:
        _interpret(tmp_path, text, limits=limits)

    assert error.value.reason == "preview_limit"
    assert message in str(error.value)


def test_only_its_own_computing_time_counts(tmp_path: Path) -> None:
    """An einem überlasteten Rechner hieß ein gewöhnliches Programm „endlos oder sehr groß“."""
    _interpret(tmp_path, "NAP\nG0 X9\nM2\n", limits=Limits(seconds=0.2))


def test_without_linuxcnc_the_message_says_so(tmp_path: Path) -> None:
    def missing(_name: str) -> Any:
        raise ImportError

    (tmp_path / PROGRAM_FILE).write_text("M2\n")
    (tmp_path / PARAMETER_FILE).write_text("")
    with pytest.raises(PreviewError) as error:
        interpret(
            PreviewJob("part.ngc", b"M2\n"), tmp_path, **{**doubles(), "load_module": missing}
        )

    assert error.value.reason == "internal_error"


# ---- Aufzeichner ---------------------------------------------------------------------------------


def _corner_seconds(mode: str) -> float:
    recorder = make_recorder(text=ProgramText(f"{mode}\nG1".encode()))
    begin_line(recorder, 2, path_mode=610 if mode == "G61" else 640)
    for step in range(1, 9):
        x, y = 2.0 * ((step + 1) // 2), 2.0 * (step // 2)
        recorder.straight_feed(*inches(x, y, 0.0), *(0.0,) * 6)
    return recorder.finish().seconds.feed


def test_every_program_begins_with_sharp_corners() -> None:
    """# SAFETY: Ohne P rundet LinuxCNC jede Ecke, so weit es will, 1,5 mm bei 3000 mm/min. Ohne Q0
    ersetzte es dafür ganze Bögen durch Geraden."""
    block = ProgramText(PROGRAM_START_CODES.encode()).block(1)

    assert block is not None and block.has("g", 64.0)
    assert (block.number("p"), block.number("q")) == (0.05, 0.0)


def test_a_corner_takes_as_long_as_its_tolerance_demands() -> None:
    """Ohne Toleranz rundet LinuxCNC jede Ecke, so weit es will, und bremst dafür kaum."""
    limited = _corner_seconds("G64 P0.01")

    assert _corner_seconds("G1 X0") == _corner_seconds("G61") == limited  # G1: So beginnt jedes.
    assert _corner_seconds("G64") == _corner_seconds("G64 P0") < limited


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("G1 X1 F100", None),
        ("G64\nG1 X1 F100", 1),
        ("G1 X1 F100\nG64 P0\nG1 X2\nG64\nG1 X3", 2),
        ("G64\nG64 P0.05\nG1 X1 F100", None),
        ("G64 P0.05\nG1 X1 F100\nG64", None),
        ("G64\nG61\nG1 X1 F100", None),
        ("G64\nG61\nG1 X1 F100\nG64\nG0 X5", 4),
    ],
)
def test_a_program_without_tolerance_is_noticed_where_it_moves(
    tmp_path: Path, text: str, line: int | None
) -> None:
    """Es rundet dann Ecken, die in der Vorschau scharf sind."""
    _, summary = _interpret(tmp_path, f"{text}\nM2\n")

    assert summary.rounding_line == line
    assert Summary.from_document(json.loads(summary.as_json())) == summary


def test_an_arc_reaches_farther_than_its_ends(tmp_path: Path) -> None:
    """# SAFETY: LinuxCNC prüft nur das Ende eines Bogens. Dieser hier ragt bis X 402 (B-74)."""
    _, summary = _interpret(tmp_path, "G0 X392 Y100\nG3 X392 Y120 I0 J10 F3000\nM2\n")

    assert summary.extents[0].max_mm == pytest.approx(402.0, abs=1e-6)
    assert summary.extents[0].max_line == 2


@pytest.mark.parametrize("deviation", [0.05, 5.0])
def test_the_reach_of_an_arc_does_not_depend_on_how_finely_it_is_drawn(deviation: float) -> None:
    recorder = make_recorder(max_deviation_mm=deviation)
    arc_to(recorder, (0.0, 0.0, 0.0), (10.0, 0.0), 1)

    x, y, _ = recorder.finish().extents
    assert (x.min_mm, x.max_mm) == pytest.approx((0.0, 20.0), abs=1e-6)
    assert (y.min_mm, y.max_mm) == pytest.approx((-10.0, 10.0), abs=1e-6)


@pytest.mark.parametrize(
    ("end", "turns", "reach"),
    [
        # Von (0, 0) um (10, 0): gegen den Uhrzeigersinn zuerst nach unten.
        ((10.0, -10.0), 1, (0.0, 10.0, -10.0, 0.0)),
        ((10.0, 10.0), 1, (0.0, 20.0, -10.0, 10.0)),
        ((10.0, 10.0), -1, (0.0, 10.0, 0.0, 10.0)),
        ((10.0, -10.0), -1, (0.0, 20.0, -10.0, 10.0)),
        ((10.0, 10.0), 2, (0.0, 20.0, -10.0, 10.0)),
        ((0.0, 0.0), -1, (0.0, 20.0, -10.0, 10.0)),
        # Ein genauer Halbkreis: Durch Rundung fehlt am Winkel eine Spur, und der ist kein ganzer.
        ((20.0, 0.0), -1, (0.0, 20.0, 0.0, 10.0)),
        ((20.0, 0.0), 1, (0.0, 20.0, -10.0, 0.0)),
        ((20.0 - 1e-12, 1e-12), -1, (0.0, 20.0, 0.0, 10.0)),
        ((20.0 - 1e-12, -1e-12), -1, (0.0, 20.0, 0.0, 10.0)),
        # LinuxCNC lässt den Halbmesser am Ende ein wenig abweichen. Auch das ist ein voller Kreis.
        ((-0.02, 0.0), -1, (-0.02, 20.0, -10.0, 10.0)),
        ((0.02, 0.0), 1, (0.0, 20.0, -10.0, 10.0)),
    ],
)
def test_arcs_turn_the_right_way(
    end: tuple[float, float], turns: int, reach: tuple[float, float, float, float]
) -> None:
    recorder = make_recorder()
    arc_to(recorder, (*end, 0.0), (10.0, 0.0), turns)

    x, y, _ = recorder.finish().extents
    assert (x.min_mm, x.max_mm, y.min_mm, y.max_mm) == pytest.approx(reach, abs=0.02)
    assert tuple(recorder.points[-3:]) == pytest.approx((*end, 0.0))


@pytest.mark.parametrize("plane", [1, 2, 3])
@pytest.mark.parametrize("turns", [1, -1, 3, -4])
@pytest.mark.parametrize("rotation", [0.0, 30.0, 117.0])
def test_the_reach_of_a_screw_is_exact(plane: int, turns: int, rotation: float) -> None:
    """# SAFETY: Zu eng gerechnet führe sie über die Grenze, zu weit sperrte sie ohne Grund.

    Gedreht steigt dieselbe Achse, die auch im Kreis fährt.
    """
    recorder = make_recorder(max_deviation_mm=0.0001)
    recorder.set_xy_rotation(rotation)
    recorder.set_plane(plane)
    # Am Ende 5 µm weiter außen, so ungenau wie ein Programm mit drei Nachkommastellen.
    radius = math.hypot(3.0, 8.0) + 0.005
    end = (3.0 + radius * math.cos(1.0), 8.0 + radius * math.sin(1.0), 25.0)
    arc_to(recorder, end, (3.0, 8.0), turns)

    for axis, extent in enumerate(recorder.finish().extents):
        drawn = recorder.points[axis::3]
        assert extent.min_mm == pytest.approx(min(drawn), abs=0.0002)
        assert extent.max_mm == pytest.approx(max(drawn), abs=0.0002)


def test_arcs_in_the_other_planes_and_helices() -> None:
    recorder = make_recorder()
    recorder.set_plane(3)  # G18: Z und X, Y steigt dabei an
    arc_to(recorder, (0.0, 0.0, 6.0), (-10.0, 0.0), 2)

    x, y, z = recorder.finish().extents
    assert (z.min_mm, z.max_mm) == pytest.approx((-20.0, 0.0), abs=1e-6)
    assert (x.min_mm, x.max_mm) == pytest.approx((-10.0, 10.0), abs=1e-6)
    assert (y.min_mm, y.max_mm) == pytest.approx((0.0, 6.0), abs=1e-6)
    length = math.hypot(2 * 2 * math.pi * 10.0, 6.0)
    assert recorder.paths[0].length_mm == pytest.approx(length)


def test_zero_point_shift_and_rotation_are_applied_like_on_the_machine() -> None:
    """Erst G92, dann drehen, dann das Nullpunktsystem. So rechnet auch LinuxCNC."""
    recorder = make_recorder()
    recorder.set_g5x_offset(2, *inches(100.0, 50.0, -10.0), *(0.0,) * 6)
    recorder.set_g92_offset(*inches(5.0, 0.0, 0.0), *(0.0,) * 6)
    recorder.set_xy_rotation(90.0)
    recorder.straight_feed(*inches(10.0, 0.0, 0.0), *(0.0,) * 6)

    assert tuple(recorder.points[-3:]) == pytest.approx((100.0, 65.0, -10.0))
    # Der Bogen beginnt dort, wo die Gerade endet, und bleibt in derselben gedrehten Ebene.
    arc_to(recorder, (10.0, 20.0, 0.0), (10.0, 10.0), 1)
    assert tuple(recorder.points[-3:]) == pytest.approx((80.0, 65.0, -10.0))
    assert recorder.finish().extents[1].max_mm == pytest.approx(75.0, abs=1e-6)


def test_the_drawn_arc_stays_within_the_tolerance() -> None:
    recorder = make_recorder(max_deviation_mm=0.01)
    arc_to(recorder, (0.0, 0.0, 0.0), (30.0, 0.0), 1)

    points = list(zip(*(recorder.points[axis::3] for axis in range(3)), strict=True))
    for first, second in pairwise(points):
        middle = ((first[0] + second[0]) / 2 - 30.0, (first[1] + second[1]) / 2)
        assert 30.0 - math.hypot(*middle) <= 0.01 + 1e-9


def test_moves_of_one_line_become_one_path() -> None:
    """Ein Bohrzyklus fährt in einer Zeile mehrmals. Eilgang und Vorschub bleiben getrennt."""
    recorder = make_recorder()
    for x in (1.0, 2.0, 3.0):
        recorder.straight_feed(*inches(x, 0.0, 0.0), *(0.0,) * 6)
    recorder.straight_feed(*inches(3.0, 0.0, 0.0), *(0.0,) * 6)  # bewegt nichts
    recorder.straight_traverse(*inches(3.0, 0.0, 5.0), *(0.0,) * 6)
    begin_line(recorder, 2)
    recorder.straight_traverse(*inches(0.0, 0.0, 5.0), *(0.0,) * 6)

    assert [(path.motion, path.line, path.length_mm) for path in recorder.paths] == [
        ("feed", 1, pytest.approx(3.0)),
        ("rapid", 1, pytest.approx(5.0)),
        ("rapid", 2, pytest.approx(3.0)),
    ]


def test_a_tapping_cycle_goes_in_and_out() -> None:
    recorder = make_recorder()
    recorder.rigid_tap(*inches(0.0, 0.0, -10.0))

    assert recorder.paths[0].length_mm == pytest.approx(20.0)
    assert tuple(recorder.points[-3:]) == pytest.approx((0.0, 0.0, 0.0))
    summary = recorder.finish()
    assert summary.extents[2].min_mm == pytest.approx(-10.0)
    # Die Spindel läuft beim Umkehren nach. Wie weit, weiß die Vorschau nicht.
    assert summary.tapping_line == 1


@pytest.mark.parametrize(
    ("line", "codes", "seconds"),
    [
        # Bei 6000 U/min 0,1 mm je Umdrehung: 10 mm/s, so wie im nächsten Test.
        (b"G95 F0.1 S6000 G1 X100", {"feed_mode": 950, "speed": 6000.0}, 10.05),
        (b"G1 X100 F0.1", {}, 60000.0),
    ],
)
def test_a_mode_counts_for_the_line_that_sets_it(
    line: bytes, codes: dict[str, float], seconds: float
) -> None:
    """LinuxCNC nennt die Betriebsarten nach der vorigen Zeile. Aus 8 s wurden so 80 min."""
    recorder = make_recorder(text=ProgramText(b"G64 P0.01\n" + line))
    begin_line(recorder, 2)
    recorder.set_feed_rate(0.1 / MM)
    recorder.straight_feed(*inches(100.0, 0.0, 0.0), *(0.0,) * 6)
    begin_line(recorder, 3, **codes)

    assert recorder.finish().seconds.feed == pytest.approx(seconds, rel=0.001)


def test_the_duration_of_tapping_follows_the_pitch() -> None:
    recorder = make_recorder(text=ProgramText(b"G33.1 Z-10 K1.5"))
    recorder.set_feed_rate(0.0)
    recorder.rigid_tap(*inches(0.0, 0.0, -15.0))
    begin_line(recorder, 2, speed=600.0)

    # Zweimal zehn Umdrehungen mit zehn je Sekunde, dazu Anfahren und Bremsen.
    assert recorder.finish().seconds.feed == pytest.approx(2.0 + 2 * 15.0 / 100.0, abs=0.01)


def test_the_duration_knows_feed_axes_and_curves() -> None:
    def seconds(feed: float, *moves: Any, **codes: Any) -> float:
        recorder = make_recorder()
        begin_line(recorder, 1, **codes)
        recorder.set_feed_rate(feed / MM)
        for move in moves:
            move(recorder)
        total = recorder.finish().seconds.total()
        assert total is not None
        return total

    def feed_x(recorder: Recorder) -> None:
        recorder.straight_feed(*inches(100.0, 0.0, 0.0), *(0.0,) * 6)

    def feed_z(recorder: Recorder) -> None:
        recorder.straight_feed(*inches(0.0, 0.0, -100.0), *(0.0,) * 6)

    def small_circle(recorder: Recorder) -> None:
        arc_to(recorder, (0.0, 0.0, 0.0), (0.5, 0.0), 1)

    # 600 mm/min sind 10 mm/s, dazu Anfahren und Bremsen.
    assert seconds(600.0, feed_x) == pytest.approx(10.0 + 10.0 / 200.0)
    # Z schafft nur 25 mm/s.
    assert seconds(6000.0, feed_z) == pytest.approx(4.0 + 25.0 / 100.0)
    # G95: 0,1 mm je Umdrehung bei 6000 U/min.
    assert seconds(0.1, feed_x, feed_mode=950, speed=6000.0) == pytest.approx(10.05)
    # Im engen Kreis bremst die Fliehkraft auf 10 mm/s.
    assert seconds(6000.0, small_circle) == pytest.approx(math.pi / 10.0 + 10.0 / 200.0)
    assert seconds(600.0, lambda recorder: recorder.dwell(2.0)) == 2.0
    assert seconds(600.0, feed_x, lambda recorder: recorder.dwell(2.0)) == pytest.approx(12.05)


def test_the_machine_skips_what_the_preview_skips() -> None:
    """# SAFETY: Ein gezeichnetes, aber übersprungenes Abheben wäre eine Fahrt durchs Werkstück."""
    # Genau das stellt der Maschinenprozess vor jedem Start ein.
    assert make_recorder().get_block_delete() is SKIPS_OPTIONAL_BLOCKS is True


# ---- Dokument und Dateien ------------------------------------------------------------------------


def test_the_document_follows_the_contract(tmp_path: Path) -> None:
    text = "T5 M6\nG0 X10 Y20\nG1 Z-5 F200\nG1 X70\nG2 X70 Y20 I-5 J0\nM2\n"
    recorder, summary = _interpret(tmp_path, text)

    document = _document(recorder, summary)

    ApiSchemaValidator().validate_preview(document)
    assert document["generated_at"] == "2026-07-10T12:00:00.000Z"
    assert document["tools"] == [{"tool": 5, "first_line": 1}]
    assert document["bounds"]["min"] == [5.0, 6.0, -5.0]
    assert document["bounds"]["max"][0] == 70.0
    assert [(path["motion"], path["line"]) for path in document["paths"]] == [
        ("rapid", 1),
        ("rapid", 2),
        ("feed", 3),
        ("feed", 4),
        ("feed", 5),
    ]
    assert document["paths"][2]["points"] == [10.0, 20.0, 0.0, 10.0, 20.0, -5.0]
    assert document["stats"]["path_count"] == 5
    assert document["stats"]["length_feed_mm"] == pytest.approx(5.0 + 60.0 + 10.0 * math.pi)


def test_a_program_without_moves_has_a_valid_document(tmp_path: Path) -> None:
    recorder, summary = _interpret(tmp_path, "G0 X5 Y6 Z-2\nM2\n")

    document = _document(recorder, summary)

    ApiSchemaValidator().validate_preview(document)
    assert document["paths"] == []


def test_document_and_route_count_the_same_paths(tmp_path: Path) -> None:
    """``program.path_index`` im Status zählt die Pfade des Dokuments."""
    recorder, summary = _interpret(tmp_path, "G0 X10\nG1 X20 F600\nG1 X30\nG0 X0\nM2\n")
    write_route(tmp_path / "route.bin", recorder)

    route = Route.load(tmp_path / "route.bin")

    paths = _document(recorder, summary)["paths"]
    assert [path["line"] for path in paths] == list(route.lines) == [1, 2, 3, 4]
    assert route.starts[-1] == pytest.approx(sum(path.length_mm for path in recorder.paths))
    total = summary.seconds
    assert (route.total.feed, route.total.rapid) == pytest.approx((total.feed, total.rapid))


def _document(recorder: Recorder, summary: Summary) -> dict[str, Any]:
    file = io.StringIO()
    job = PreviewJob("part.ngc", b"")
    write_document(file, job, recorder, summary, datetime(2026, 7, 10, 12, 0, tzinfo=UTC))
    document = json.loads(file.getvalue())
    assert isinstance(document, dict)
    return document


# ---- Auftrag -------------------------------------------------------------------------------------


def test_everything_that_changes_the_result_changes_the_key() -> None:
    """# SAFETY: Eine gemerkte Vorschau für einen anderen Nullpunkt wäre schlimmer als keine."""
    job = PreviewJob("part.ngc", b"M2\n", START, TOOLS, parameters=b"5221 1\n", ini=b"[EMC]\n")
    others = [
        replace(job, name="other.ngc"),
        replace(job, program=b"M30\n"),
        replace(job, parameters=b"5221 2\n"),
        replace(job, ini=b""),
        replace(job, tools=(*TOOLS[:2], ToolData(9, 1.0, 3.0))),
        replace(job, dynamics=Dynamics(accelerations_mm_s2=(1.0, 1.0, 1.0))),
        replace(job, max_deviation_mm=0.1),
        replace(job, start=replace(START, position_mm=(5.0, 6.0, -2.001))),
        replace(job, start=replace(START, offsets=Offsets(2))),
        replace(job, start=replace(START, offsets=Offsets(origin=(0.0, 1.0, 0.0)))),
        replace(job, start=replace(START, offsets=Offsets(rotation_deg=1.0))),
        replace(job, start=replace(START, offsets=Offsets(g92=(0.0, 1.0, 0.0)))),
        replace(job, start=replace(START, tool=5)),
        replace(job, start=replace(START, offsets=Offsets(tool=(0.0, 0.0, 1.0)))),
        replace(job, known=WorkPlaces()),
    ]

    assert len({job.key, *(other.key for other in others)}) == len(others) + 1
    assert replace(job).key == job.key


def test_a_job_survives_the_way_to_the_other_process() -> None:
    offsets = Offsets(3, (1.0, 2.0, 3.0), 4.0, (5.0, 6.0, 7.0), (8.0, 9.0, 10.0))
    start = StartState((1.0, 2.0, 3.0), offsets, 5, TOOLS[0], (11.5, 12.5), is_z_held=True)
    leg = Leg(4, (0.0, 0.0, 9.0), (1.0, 2.0, 8.0))
    place = WorkPlace(1, (1.0, 2.0, 3.0, 0.0), (Area((1.0, 5.0), (2.0, 6.0)),), 8.0)
    known = WorkPlaces((place,), (DrivenWay(Program("other.ngc", "2e"), leg),))
    job = PreviewJob("part.ngc", b"", start, TOOLS, max_deviation_mm=0.2, known=known)

    assert job_from_options(job.options()) == job


def test_a_summary_survives_the_way_back(tmp_path: Path) -> None:
    text = "T5 M6\nT12 M6\nG0 X450\nG38.2 Z-3 F100\nG10 L1 P5 Z#5063\nM2\n"
    _, summary = _interpret(tmp_path, text)

    assert Summary.from_document(json.loads(summary.as_json())) == summary
    assert (summary.probing_line, summary.tool_table_line) == (4, 5)
    assert summary.unset_parameter == ParameterUse("#5063", 5)


def test_a_failing_move_is_not_lost(monkeypatch: pytest.MonkeyPatch) -> None:
    """LinuxCNC ersetzt jede Ausnahme durch „parse_file interp_error“."""
    recorder = make_recorder()

    def full(*_: object) -> None:
        raise MemoryError

    monkeypatch.setattr(recorder, "_straight", full)
    with pytest.raises(MemoryError):
        recorder.straight_feed(*(1.0,) * 9)

    assert isinstance(recorder.failure, MemoryError)


def test_the_points_of_a_recorder_are_compact() -> None:
    """Zwei Millionen Punkte müssen in den Speicher des Prozesses passen."""
    assert isinstance(make_recorder().points, array)
