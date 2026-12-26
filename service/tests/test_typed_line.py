"""Was eine getippte Zeile an Nullpunkten setzt, auch wenn sich dabei keine Zahl ändert."""

from __future__ import annotations

import pytest

from core.typed_line import zero_points_set_by
from core.zero_points import (
    FIXED_PLACES,
    SHIFTS,
    SYSTEM,
    origin_number,
    rotation_number,
    shift_number,
)

X, Y, Z = range(3)


@pytest.mark.parametrize(
    ("line", "numbers"),
    [
        ("G10 L20 P2 X0 Y0", {origin_number(2, X), origin_number(2, Y)}),
        ("g10l2p1z-5r0 (Notiz)", {origin_number(1, Z), rotation_number(1)}),
        # P0 meint das System, das gilt, hier G56. Wählt der Satz selbst eines, gilt das schon.
        ("G10 L20 P0 X[#1+2]", {origin_number(3, X)}),
        ("G55 G10 L20 P0 X0", {origin_number(2, X), SYSTEM}),
        ("G59.3", {SYSTEM}),
        ("G92 X0 Z5", {shift_number(X), shift_number(Z)}),
        ("G52 Y7", {shift_number(Y)}),
        ("G92.1", {*SHIFTS}),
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
    assert zero_points_set_by(line, 3) == numbers
