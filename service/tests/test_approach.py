"""Fährt ein Programm los, bevor es das Werkzeug aus dem Werkstück gehoben hat? (B-121)"""

from __future__ import annotations

from pathlib import Path

import pytest

from core.preview.approach import Approach
from core.preview.interpreter import interpret
from core.preview.job import PARAMETER_FILE, PROGRAM_FILE, PreviewJob, StartState
from core.tool_data import ToolData
from tests.preview_double import doubles

# Jede Fahrt: Zeile, Höhe davor und danach, zur Seite?, im Eilgang?
_RAPID, _FEED = True, False
_CHANGE = None
"""Hier fährt Z nach oben, damit jemand das Werkzeug wechseln kann."""


@pytest.mark.parametrize(
    ("moves", "found"),
    [
        # Zur Seite in der Tiefe, dann hoch: Der Fräser zieht durchs Teil.
        ([(1, -5, -5, True, _RAPID), (2, -5, 5, False, _RAPID)], 1),
        ([(1, -5, 5, True, _RAPID)], 1),  # schräg nach oben, im selben Satz
        ([(1, -5, -5, True, _FEED), (2, -5, -5, True, _FEED), (3, -5, -1, False, _FEED)], 1),
        ([(1, 1, 1, True, _RAPID), (2, 1, 5, False, _RAPID)], 1),  # dicht über dem Teil
        # Es sticht ein, wo es steht. Erst später zeigt sich, wie hoch es sein will.
        ([(1, -0.5, -0.5, True, _RAPID), (2, -0.5, -1, False, _FEED), (3, -1, -1, True, _FEED),
          (4, -1, 5, False, _RAPID), (5, 5, 5, True, _RAPID)], 1),
        # Erst hoch, dann zur Seite: So ist es richtig.
        ([(1, -5, 5, False, _RAPID), (2, 5, 5, True, _RAPID)], None),
        # Im Eilgang hinab: Dort unten ist noch Luft, wie hoch es später auch fährt.
        ([(1, 20, 20, True, _RAPID), (2, 20, 5, False, _RAPID), (3, 5, 5, True, _RAPID),
          (4, 5, 60, False, _RAPID), (5, 60, 60, True, _RAPID)], None),
        ([(1, 20, 5, True, _RAPID), (2, 5, 60, False, _RAPID), (3, 60, 60, True, _RAPID)], None),
        # Es sticht ein, wo es steht, und fährt später genauso hoch zur Seite.
        ([(1, 5, 5, True, _RAPID), (2, 5, -1, False, _FEED), (3, -1, -1, True, _FEED),
          (4, -1, 5, False, _RAPID), (5, 5, 5, True, _RAPID), (6, 5, 90, False, _RAPID),
          (7, 90, 90, True, _RAPID)], None),
        # Nie eine eigene Höhe: Das Programm verlässt sich ganz auf den Bediener.
        ([(1, 3, 3, True, _FEED), (2, 3, 3, True, _FEED)], None),
        # Am Ende nur noch hoch heißt nicht, dass es so hoch losfahren will.
        ([(1, 5, 5, True, _RAPID), (2, 5, -1, False, _FEED), (3, -1, -1, True, _FEED),
          (4, -1, 80, False, _RAPID)], None),
        # Die Höhe zum Wechseln ist nicht die des Programms.
        ([_CHANGE, (1, 90, 90, True, _RAPID), (2, 90, 5, False, _RAPID)], None),
        ([(1, 5, 5, True, _RAPID), _CHANGE, (2, 90, 90, True, _RAPID)], None),
        ([(1, 5, 5, True, _RAPID), (2, 5, -1, False, _FEED), _CHANGE,
          (3, 90, 90, True, _RAPID), (4, 90, 5, False, _RAPID), (5, 5, 5, True, _RAPID)], None),
        # Zuerst an den Platz zum Wechseln, und dabei quer durchs Teil.
        ([(1, -5, -5, True, _RAPID), _CHANGE, (2, 90, 90, True, _RAPID),
          (3, 90, 5, False, _RAPID)], 1),
        # Rundung ist keine Wahl der Höhe.
        ([(1, -5, -5, True, _RAPID), (2, -5, -4.9995, False, _RAPID)], None),
        ([(1, -5, -5, True, _RAPID), (2, -5, -4.9995, False, _RAPID),
          (3, -4.9995, 5, False, _RAPID)], 1),
        ([], None),
    ],
)  # fmt: skip
def test_who_sets_off_sideways_from_below_is_noticed(
    moves: list[tuple[int, float, float, bool, bool] | None], found: int | None
) -> None:
    approach = Approach()
    for move in moves:
        if move is None:
            approach.lift_for_change()
        else:
            line, begins, ends, is_sideways, is_rapid = move
            approach.follow(line, begins, ends, is_sideways=is_sideways, is_rapid=is_rapid)

    assert approach.low_start_line == found


@pytest.mark.parametrize(
    ("in_spindle", "text", "found"),
    [
        # Die Spitze steht bei -110, ganz oben bei -50.
        (5, "G43\nG0 X50 Y40\nG0 Z-80\nG1 Z-115 F600\n", 2),
        (5, "G43\nG0 X50 Y40 Z-80\nG1 Z-115 F600\n", 2),
        (5, "G43\nG2 X6 Y5 I0.5 J-0.5 F600\nG0 Z-80\n", 2),
        (5, "G43\nG2 X5 Y6 I3 J0 F600\nG0 Z-80\n", 2),  # Ein voller Kreis endet, wo er beginnt.
        (5, "G43\nG0 Z-80\nG0 X50 Y40\nG1 Z-115 F600\n", None),
        # Vor M6 fährt Z ganz nach oben, auch wenn das Werkzeug schon steckt.
        (5, "T5 M6\nG43\nG0 X50 Y40\nG0 Z-80\nG1 Z-115 F600\n", None),
        (7, "T5 M6\nG43\nG0 X50 Y40\nG0 Z-80\nG1 Z-115 F600\n", None),
        (5, "G43\nG0 X50 Y40\nT7 M6\nG43\nG0 X9\nG0 Z-80\n", 2),
        (5, "G43\nG0 X50 Y40\nT7 M6\n", None),
        (5, "G43\nG0 X50 Y40\nG1 Z-115 F600\nT7 M6\nG43\nG0 X9\n", None),
        # Eine andere Längenkorrektur bewegt nichts. Danach geht es wirklich hinab.
        (5, "G43\nG0 X50 Y40\nG49\nG1 Z-70 F600\n", None),
    ],
)
def test_a_tool_that_is_still_in_the_part(
    tmp_path: Path, in_spindle: int, text: str, found: int | None
) -> None:
    """# SAFETY: So beginnt ein Programm von vorn, nachdem jemand es in der Tasche gestoppt hat."""
    tools = (ToolData(5, 50.0, 6.0), ToolData(7, 70.0, 8.0))
    start = StartState(
        position_mm=(5.0, 6.0, -60.0),
        tool=in_spindle,
        spindle=next(tool for tool in tools if tool.number == in_spindle),
    )
    job = PreviewJob("part.ngc", f"{text}M2\n".encode(), tools=tools, start=start)
    (tmp_path / PROGRAM_FILE).write_bytes(job.program)
    (tmp_path / PARAMETER_FILE).write_bytes(job.parameters)

    _, summary = interpret(job, tmp_path, **doubles())

    assert summary.low_start_line == found
