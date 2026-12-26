"""Was eine getippte Zeile an Nullpunkten setzt, auch wenn sich dabei keine Zahl ändert."""

from __future__ import annotations

import pytest

from core.typed_line import calculates, zero_points_set_by
from core.zero_points import (
    FIXED_PLACES,
    SHIFTS,
    SYSTEM,
    ZeroPoints,
    here_number,
    origin_number,
    rotation_number,
    shift_number,
)

X, Y, Z = range(3)


@pytest.mark.parametrize(
    ("line", "numbers"),
    [
        # In X gilt keine Verschiebung. Dort liegt die Null ab jetzt genau da, wo er steht.
        ("G10 L20 P2 X0 Y0", {origin_number(2, X), origin_number(2, Y), shift_number(X)}),
        ("g10l2p1z-5r0 (Notiz)", {origin_number(1, Z), rotation_number(1)}),
        # P0 meint das System, das gilt, hier G56. Wählt der Satz selbst eines, gilt das schon.
        ("G10 L20 P0 Y[#1+2]", {origin_number(3, Y)}),
        ("G55 G10 L20 P0 Y0", {origin_number(2, Y), SYSTEM}),
        ("G59.3", {SYSTEM}),
        # „Hier ist X 0“ nennt eine Stelle, „um 7 verschoben“ einen Betrag.
        ("G92 X0 Z5", {*map(shift_number, (X, Z)), *map(here_number, (X, Z))}),
        ("G52 Y7", {shift_number(Y)}),
        ("G92.1", {*SHIFTS}),
        # Die überliest LinuxCNC.
        ("/G92.1", set()),
        (" / G55", set()),
        ("G28.1", {*FIXED_PLACES[28]}),
        ("G30.1", {*FIXED_PLACES[30]}),
        # Welches System, weiß erst LinuxCNC. Ändert sich etwas, fällt es trotzdem auf.
        ("G10 L20 P#1 X0", set()),
        ("G10 L1 P1 Z50", set()),
        ("G0 X5", set()),
        ("G28 X0", set()),
        ("", set()),
    ],
)
def test_what_a_line_names(line: str, numbers: set[int]) -> None:
    now = ZeroPoints({SYSTEM: 3.0, shift_number(Y): 7.0})
    assert zero_points_set_by(line, now) == numbers


@pytest.mark.parametrize(("line", "does"), [("G10 L2 P1 X[#5221+60]", True), ("G52 X60", False)])
def test_who_calculates_does_not_see_the_result(line: str, does: bool) -> None:
    assert calculates(line) is does
