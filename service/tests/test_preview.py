"""Der Vorschauprozess von innen: Interpreterlauf, Aufzeichnung und Dokument."""

from __future__ import annotations

import io
import json
import math
from array import array
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from api.schemas import ApiSchemaValidator
from core.preview.interpreter import interpret
from core.preview.job import (
    PROGRAM_FILE,
    Dynamics,
    ParameterUse,
    PreviewError,
    PreviewJob,
    StartState,
    Summary,
    ToolData,
    UsedTool,
    WrongLength,
    job_from_options,
)
from core.preview.program_text import ProgramText
from core.preview.recorder import Limits, Recorder
from core.preview.worker import write_document, write_route
from core.route import Route
from core.state_machine import COORDINATE_SYSTEMS, PROGRAM_START_CODES, SKIPS_OPTIONAL_BLOCKS
from tests.preview_double import MM, FakeGcode, doubles

TOOLS = (ToolData(5, 50.0, 6.0), ToolData(7, 70.0, 8.0), ToolData(9, 0.0, 3.0))
START = StartState(position_mm=(5.0, 6.0, -2.0))


def _interpret(
    directory: Path, text: str, *, limits: Limits | None = None, **options: Any
) -> tuple[Recorder, Summary]:
    job = PreviewJob("part.ngc", text.encode(), **{"tools": TOOLS, "start": START, **options})
    (directory / PROGRAM_FILE).write_bytes(job.program)
    return interpret(job, directory, limits=limits, **doubles())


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


@pytest.mark.parametrize("wcs", COORDINATE_SYSTEMS)
def test_the_interpreter_begins_like_the_machine(tmp_path: Path, wcs: str) -> None:
    """# SAFETY: Mit einem liegen gebliebenen G91 oder G20 führe es woandershin (B-67)."""
    gcode = FakeGcode({})
    start = StartState((1.0, 2.0, -3.0), wcs, 0, (0.0, 0.0, 12.5))
    (tmp_path / PROGRAM_FILE).write_text("M2\n")

    interpret(
        PreviewJob("part.ngc", b"M2\n", start=start),
        tmp_path,
        **{**doubles(), "load_module": lambda _name: gcode},
    )

    assert gcode.start_codes == [
        PROGRAM_START_CODES,
        wcs.upper(),
        "G43.1 X0.000000 Y0.000000 Z12.500000",
        "G53 G0 X1.000000 Y2.000000 Z-3.000000",
        "G80 F0",
    ]


def test_an_unknown_coordinate_system_never_reaches_the_interpreter(tmp_path: Path) -> None:
    with pytest.raises(PreviewError) as error:
        _interpret(tmp_path, "M2\n", start=StartState(wcs="g54 (LOGOPEN,x)"))

    assert error.value.reason == "invalid_params"


# ---- Werkzeuge -----------------------------------------------------------------------------------


def test_tools_have_their_own_number_and_length(tmp_path: Path) -> None:
    """LinuxCNC zählt Werkzeuge nach ihrem Platz in der Tabelle, nicht nach der Tasche (B-72)."""
    text = "T7 M6\nG43\nG0 Z-80\nT5 M6\nG43\nG0 Z-70\nM2\n"

    recorder, summary = _interpret(tmp_path, text)

    assert summary.tools == (UsedTool(7, 1), UsedTool(5, 4))
    assert [path.tool for path in recorder.paths] == [7, 5]
    # Die Achse steht um die Werkzeuglänge höher als die Spitze.
    assert summary.extents[2].min_mm == pytest.approx(-20.0)
    assert _points(recorder, 1) == [(5.0, 6.0, -60.0), (5.0, 6.0, -70.0)]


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


def test_approaching_before_the_length_applies_is_no_mistake(tmp_path: Path) -> None:
    """So beginnt fast jedes Programm aus einem CAM: erst über das Werkstück, dann G43."""
    part = "G0 X10 Y10\nG43 Z-20\nG1 Z-30 F600\nG0 Z-20\n"

    _, summary = _interpret(tmp_path, f"T5 M6\n{part}T7 M6\n{part}M2\n")

    assert (summary.without_length, summary.wrong_lengths) == ((), ())


def test_a_single_tool_needs_no_compensation(tmp_path: Path) -> None:
    """Der Nullpunkt ist dann mit ihm selbst gesetzt."""
    _, summary = _interpret(tmp_path, "T5 M6\nG1 Z-10 F600\nT5 M6\nG1 Z-20\nM2\n")

    assert (summary.without_length, summary.wrong_lengths) == ((), ())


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
def test_a_program_that_changes_tools_is_noticed(
    tmp_path: Path, line: str, found: int | None
) -> None:
    """# SAFETY: Nach dem nächsten Wechsel führe die Maschine anders als die Vorschau."""
    program = f"M2\n\n{line}\n"  # Die Zeile zählt, auch wenn der Lauf nie dorthin kommt.

    assert _interpret(tmp_path, program)[1].tool_table_line == found


@pytest.mark.parametrize(
    ("program", "name", "line"),
    [
        ("G0 X1\nG0 X#100", "#100", 2),
        ("#100=[#100+1]\nG0 X#100", "#100", 1),
        ("#101=#100", "#100", 1),
        ("G0 X#[100+1]", "#[…]", 1),
        ("#1=5\nG0 X#2", "#2", 2),
        ("M66 P0 L3 Q5\no1 if [#5399 EQ 1]\nG0 X1\no1 endif", "#5399", 2),
        ("G0 Z#5063", "#5063", 1),
    ],
)
def test_a_parameter_from_an_earlier_program_is_noticed(program: str, name: str, line: int) -> None:
    """# SAFETY: Auf der Maschine hat er noch den alten Wert, in der Vorschau ist er 0."""
    assert ProgramText(program.encode()).first_unset_parameter() == ParameterUse(name, line)


@pytest.mark.parametrize(
    "program",
    [
        "#100 = 5\nG0 X#100",
        "#100=1 #101=2\n#102=[#100*#101]\nG0 X[#102+1]",
        "o1 while [#3 LT 5]\nG0 X#3\n#3=7\no1 endwhile",
        "o<part> sub\nG0 X#1 Y#2\no<part> endsub\no<part> call [1] [2]",
        "#1=0\n#[100+#1]=3\nG0 X#[100+#1]",
        "G0 X#5221 Y#5161 Z#5403",  # Nullpunkt, G28 und Werkzeuglänge kennt die Vorschau.
        "G0 X1 (Tiefe #100) ; #101",
        "#<depth>=3\nG1 Z-#<depth> F100",
    ],
)
def test_own_parameters_are_no_reason_to_ask(program: str) -> None:
    assert ProgramText(program.encode()).first_unset_parameter() is None


@pytest.mark.parametrize(
    ("program", "limited"),
    [("G64 P0.01", True), ("g 64 p.1", True), ("G64", False), ("G64 (P0.1)\nG4 P1", False)],
)
def test_only_a_tolerance_limits_the_rounding_of_corners(program: str, limited: bool) -> None:
    assert ProgramText(program.encode()).limits_corner_rounding is limited


def test_offsets_in_x_and_y_count_as_well(tmp_path: Path) -> None:
    tool = ToolData(5, 50.0, 6.0, 1.5, -2.5)
    (tmp_path / PROGRAM_FILE).write_text("M2\n")
    recorder, _ = _interpret(tmp_path, "M2\n", tools=(tool,))

    assert recorder.get_tool(1)[:5] == (5, 1.5, -2.5, 50.0, 0.0)


def test_the_tool_in_the_spindle_counts_from_the_first_move(tmp_path: Path) -> None:
    start = replace(START, tool=5, tool_offset_mm=(0.0, 0.0, 50.0))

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
        ("Unknown g code used", "Unknown g code used"),
    ],
)
def test_what_only_the_preview_cannot_do_is_explained(
    tmp_path: Path, message: str, shown: str
) -> None:
    gcode = SimpleNamespace(parse=lambda *_: (5, 9), strerror=lambda _: message, MIN_ERROR=3)
    (tmp_path / PROGRAM_FILE).write_text("M2\n")

    with pytest.raises(PreviewError) as error:
        interpret(
            PreviewJob("part.ngc", b"M2\n"),
            tmp_path,
            **{**doubles(), "load_module": lambda _name: gcode},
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


def test_without_linuxcnc_the_message_says_so(tmp_path: Path) -> None:
    def missing(_name: str) -> Any:
        raise ImportError

    (tmp_path / PROGRAM_FILE).write_text("M2\n")
    with pytest.raises(PreviewError) as error:
        interpret(
            PreviewJob("part.ngc", b"M2\n"), tmp_path, **{**doubles(), "load_module": missing}
        )

    assert error.value.reason == "internal_error"


# ---- Aufzeichner ---------------------------------------------------------------------------------


def _recorder(**options: Any) -> Recorder:
    """Ein Aufzeichner, der bei (0, 0, 0) steht und schon beim Programm ist."""
    arguments: dict[str, Any] = {
        "start": StartState(),
        "tools": {},
        "dynamics": Dynamics((50.0, 50.0, 25.0), (200.0, 200.0, 100.0)),
        "max_deviation_mm": 0.05,
        "parameter_file": "",
        "rounds_corners": False,
        **options,
    }
    recorder = Recorder(**arguments)
    _line(recorder, 0)
    recorder.straight_traverse(*(0.0,) * 9)
    _line(recorder, 1)
    recorder.set_feed_rate(3000.0 / MM)
    return recorder


def _line(recorder: Recorder, number: int, **codes: Any) -> None:
    state = {"motion_mode": 10, "path_mode": 640, "feed_mode": 940, "speed": 0.0}
    state |= codes
    recorder.next_line(SimpleNamespace(sequence_number=number, **state))


def _inches(*values: float) -> tuple[float, ...]:
    return tuple(value / MM for value in values)


def _arc(recorder: Recorder, end: Sequence[float], center: Sequence[float], turns: int) -> None:
    """Bogen in der aktiven Ebene: Ende und Mitte in ihren beiden Achsen, dann die dritte."""
    recorder.arc_feed(*_inches(end[0], end[1], *center), turns, end[2] / MM, *(0.0,) * 6)


def test_an_arc_reaches_farther_than_its_ends(tmp_path: Path) -> None:
    """# SAFETY: LinuxCNC prüft nur das Ende eines Bogens. Dieser hier ragt bis X 402 (B-74)."""
    _, summary = _interpret(tmp_path, "G0 X392 Y100\nG3 X392 Y120 I0 J10 F3000\nM2\n")

    assert summary.extents[0].max_mm == pytest.approx(402.0, abs=1e-6)
    assert summary.extents[0].max_line == 2


@pytest.mark.parametrize("deviation", [0.05, 5.0])
def test_the_reach_of_an_arc_does_not_depend_on_how_finely_it_is_drawn(deviation: float) -> None:
    recorder = _recorder(max_deviation_mm=deviation)
    _arc(recorder, (0.0, 0.0, 0.0), (10.0, 0.0), 1)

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
    ],
)
def test_arcs_turn_the_right_way(
    end: tuple[float, float], turns: int, reach: tuple[float, float, float, float]
) -> None:
    recorder = _recorder()
    _arc(recorder, (*end, 0.0), (10.0, 0.0), turns)

    x, y, _ = recorder.finish().extents
    assert (x.min_mm, x.max_mm, y.min_mm, y.max_mm) == pytest.approx(reach, abs=1e-6)
    assert tuple(recorder.points[-3:]) == pytest.approx((*end, 0.0))


def test_arcs_in_the_other_planes_and_helices() -> None:
    recorder = _recorder()
    recorder.set_plane(3)  # G18: Z und X, Y steigt dabei an
    _arc(recorder, (0.0, 0.0, 6.0), (-10.0, 0.0), 2)

    x, y, z = recorder.finish().extents
    assert (z.min_mm, z.max_mm) == pytest.approx((-20.0, 0.0), abs=1e-6)
    assert (x.min_mm, x.max_mm) == pytest.approx((-10.0, 10.0), abs=1e-6)
    assert (y.min_mm, y.max_mm) == pytest.approx((0.0, 6.0), abs=1e-6)
    length = math.hypot(2 * 2 * math.pi * 10.0, 6.0)
    assert recorder.paths[0].length_mm == pytest.approx(length)


def test_zero_point_shift_and_rotation_are_applied_like_on_the_machine() -> None:
    """Erst G92, dann drehen, dann das Nullpunktsystem. So rechnet auch LinuxCNC."""
    recorder = _recorder()
    recorder.set_g5x_offset(2, *_inches(100.0, 50.0, -10.0), *(0.0,) * 6)
    recorder.set_g92_offset(*_inches(5.0, 0.0, 0.0), *(0.0,) * 6)
    recorder.set_xy_rotation(90.0)
    recorder.straight_feed(*_inches(10.0, 0.0, 0.0), *(0.0,) * 6)

    assert tuple(recorder.points[-3:]) == pytest.approx((100.0, 65.0, -10.0))
    # Der Bogen beginnt dort, wo die Gerade endet, und bleibt in derselben gedrehten Ebene.
    _arc(recorder, (10.0, 20.0, 0.0), (10.0, 10.0), 1)
    assert tuple(recorder.points[-3:]) == pytest.approx((80.0, 65.0, -10.0))
    assert recorder.finish().extents[1].max_mm == pytest.approx(75.0, abs=1e-6)


def test_the_drawn_arc_stays_within_the_tolerance() -> None:
    recorder = _recorder(max_deviation_mm=0.01)
    _arc(recorder, (0.0, 0.0, 0.0), (30.0, 0.0), 1)

    points = list(zip(*(recorder.points[axis::3] for axis in range(3)), strict=True))
    for first, second in pairwise(points):
        middle = ((first[0] + second[0]) / 2 - 30.0, (first[1] + second[1]) / 2)
        assert 30.0 - math.hypot(*middle) <= 0.01 + 1e-9


def test_moves_of_one_line_become_one_path() -> None:
    """Ein Bohrzyklus fährt in einer Zeile mehrmals. Eilgang und Vorschub bleiben getrennt."""
    recorder = _recorder()
    for x in (1.0, 2.0, 3.0):
        recorder.straight_feed(*_inches(x, 0.0, 0.0), *(0.0,) * 6)
    recorder.straight_feed(*_inches(3.0, 0.0, 0.0), *(0.0,) * 6)  # bewegt nichts
    recorder.straight_traverse(*_inches(3.0, 0.0, 5.0), *(0.0,) * 6)
    _line(recorder, 2)
    recorder.straight_traverse(*_inches(0.0, 0.0, 5.0), *(0.0,) * 6)

    assert [(path.motion, path.line, path.length_mm) for path in recorder.paths] == [
        ("feed", 1, pytest.approx(3.0)),
        ("rapid", 1, pytest.approx(5.0)),
        ("rapid", 2, pytest.approx(3.0)),
    ]


def test_a_tapping_cycle_goes_in_and_out() -> None:
    recorder = _recorder()
    recorder.rigid_tap(*_inches(0.0, 0.0, -10.0))

    assert recorder.paths[0].length_mm == pytest.approx(20.0)
    assert tuple(recorder.points[-3:]) == pytest.approx((0.0, 0.0, 0.0))
    assert recorder.finish().extents[2].min_mm == pytest.approx(-10.0)


def test_the_duration_knows_feed_axes_and_curves() -> None:
    def seconds(feed: float, *moves: Any, **codes: Any) -> float:
        recorder = _recorder()
        _line(recorder, 1, **codes)
        recorder.set_feed_rate(feed / MM)
        for move in moves:
            move(recorder)
        total = recorder.finish().seconds.total()
        assert total is not None
        return total

    def feed_x(recorder: Recorder) -> None:
        recorder.straight_feed(*_inches(100.0, 0.0, 0.0), *(0.0,) * 6)

    def feed_z(recorder: Recorder) -> None:
        recorder.straight_feed(*_inches(0.0, 0.0, -100.0), *(0.0,) * 6)

    def small_circle(recorder: Recorder) -> None:
        _arc(recorder, (0.0, 0.0, 0.0), (0.5, 0.0), 1)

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
    assert _recorder().get_block_delete() is SKIPS_OPTIONAL_BLOCKS is True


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
        ("rapid", 2),
        ("feed", 3),
        ("feed", 4),
        ("feed", 5),
    ]
    assert document["paths"][1]["points"] == [10.0, 20.0, -2.0, 10.0, 20.0, -5.0]
    assert document["stats"]["path_count"] == 4
    assert document["stats"]["length_feed_mm"] == pytest.approx(3.0 + 60.0 + 10.0 * math.pi)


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
        replace(job, start=replace(START, wcs="g55")),
        replace(job, start=replace(START, tool=5)),
        replace(job, start=replace(START, tool_offset_mm=(0.0, 0.0, 1.0))),
    ]

    assert len({job.key, *(other.key for other in others)}) == len(others) + 1
    assert replace(job).key == job.key


def test_a_job_survives_the_way_to_the_other_process() -> None:
    job = PreviewJob("part.ngc", b"", START, TOOLS, max_deviation_mm=0.2)

    assert job_from_options(job.options()) == job


def test_a_summary_survives_the_way_back(tmp_path: Path) -> None:
    text = "T5 M6\nT12 M6\nG0 X450\nG38.2 Z-3 F100\nG10 L1 P5 Z#5063\nM2\n"
    _, summary = _interpret(tmp_path, text)

    assert Summary.from_document(json.loads(summary.as_json())) == summary
    assert (summary.probing_line, summary.tool_table_line) == (4, 5)
    assert summary.unset_parameter == ParameterUse("#5063", 5)


def test_a_failing_move_is_not_lost(monkeypatch: pytest.MonkeyPatch) -> None:
    """LinuxCNC ersetzt jede Ausnahme durch „parse_file interp_error“."""
    recorder = _recorder()

    def full(*_: object) -> None:
        raise MemoryError

    monkeypatch.setattr(recorder, "_straight", full)
    with pytest.raises(MemoryError):
        recorder.straight_feed(*(1.0,) * 9)

    assert isinstance(recorder.failure, MemoryError)


def test_the_points_of_a_recorder_are_compact() -> None:
    """Zwei Millionen Punkte müssen in den Speicher des Prozesses passen."""
    assert isinstance(_recorder().points, array)
