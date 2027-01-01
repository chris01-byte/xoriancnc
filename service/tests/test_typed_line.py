"""Was eine getippte Zeile an Nullpunkten setzt."""

from __future__ import annotations

import pytest

from core.preview.program_text import ProgramText
from core.typed_line import act_of
from core.zero_points import (
    FIXED_PLACES,
    SYSTEM,
    Act,
    ZeroPoints,
    origin_number,
    rotation_number,
)

X, Y, Z = range(3)
NOW = ZeroPoints({SYSTEM: 3.0})
"""Es gilt G56."""


def _numbers(*numbers: int) -> dict[str, object]:
    return {"numbers": frozenset(numbers)}


def _places(*numbers: int) -> dict[str, object]:
    return {"places": frozenset(numbers)}


SETS: dict[str, object] = {"sets_shift": True}
TAKES_BACK: dict[str, object] = {"takes_shift_back": True}


@pytest.mark.parametrize(
    ("line", "act"),
    [
        # „Hier ist null“ nennt eine Stelle, die Zahl des Nullpunkts rechnet LinuxCNC aus.
        ("G10 L20 P2 X0 Y0", _places(origin_number(2, X), origin_number(2, Y))),
        ("g10l2p1z-5r0 (Notiz)", _numbers(origin_number(1, Z), rotation_number(1))),
        ("G10 L20 P1 X0 R5", _places(origin_number(1, X)) | _numbers(rotation_number(1))),
        # P0 meint das System, das gilt. Wählt der Satz selbst eines, gilt das schon.
        ("G10 L20 P0 Y[1+2]", _places(origin_number(3, Y))),
        # Mit L2 ist es an anderen Steuerungen der Versatz für alle Systeme (B-173).
        ("G91 G10 L2 P0 X5", _numbers(*(origin_number(system, X) for system in range(1, 10)))),
        ("G10 L2 P0 R5", _numbers(*(rotation_number(system) for system in range(1, 10)))),
        # Welches, weiß erst LinuxCNC. Dann kann es jedes sein.
        ("G10 L20 P#1 X0", _places(*(origin_number(system, X) for system in range(1, 10)))),
        ("G10 L[1+1] P2 X0", _numbers(origin_number(2, X))),
        ("G10 L2 P1 X[#5221+60]", _numbers(origin_number(1, X))),
        # G52 nennt einen Betrag, G92 eine Stelle. Wer 0 nennt, nimmt mit G52 zurück, aber nur in
        # dieser Achse (B-170).
        ("G52 Y7", SETS | TAKES_BACK),
        ("G52 X0 Y-0.0 Z2", SETS | TAKES_BACK),
        ("G52 X0 Y-0.0", TAKES_BACK),
        ("G52 X[#5211]", SETS | TAKES_BACK),
        ("G92 X0 Z5", SETS),
        ("G92.1", TAKES_BACK),
        ("G92.2", TAKES_BACK),
        ("G92.3", SETS),
        ("G28.1", {"fixed": frozenset(FIXED_PLACES[28])}),
        ("G30.1", {"fixed": frozenset(FIXED_PLACES[30])}),
        # Das lehnt LinuxCNC ab. Der Service darf daran nicht scheitern.
        ("G10 L20 P10 X0", {}),
        ("G10 L2 P-1 X0", {}),
        ("G10 L1 P1 Z50", {}),
        ("G0 X5", {}),
        ("G28 X0", {}),
        ("", {}),
    ],
)
def test_what_a_line_names(line: str, act: dict[str, object]) -> None:
    assert act_of(line, NOW) == Act(3, is_typed=True, **act)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("line", "system", "act"),
    [
        ("G59.3", 9, {}),
        ("G55 G10 L20 P0 Y0", 2, _places(origin_number(2, Y))),
        ("G54 G92 X0", 1, SETS),
    ],
)
def test_linuxcnc_chooses_the_system_first(line: str, system: int, act: dict[str, object]) -> None:
    expected = Act(system, chooses_system=True, is_typed=True, **act)  # type: ignore[arg-type]
    assert act_of(line, NOW) == expected


@pytest.mark.parametrize("line", ["M98 P100", "N5 m98 P3 L2", "o<teil2> call", "G[50+2] X60"])
def test_what_a_line_hides_may_be_a_shift(line: str) -> None:
    """# SAFETY: „M98 P100“ ruft in MDI ein Unterprogramm des geladenen Programms auf, gemessen am
    echten LinuxCNC. Steht darin ein „G52 X60“, das schon galt, ändert sich keine Zahl, und niemand
    fragte (B-166)."""
    assert act_of(line, NOW) == Act(3, is_typed=True, sets_shift=True)
    for harmless in ("(M98 P100)", "M9", "G0 X98"):
        assert act_of(harmless, NOW) == Act(3, is_typed=True)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("G0 X10", True),
        ("y-3", True),
        ("G1 Z[#1+2] F100", True),
        ("G0 @10 ^45", True),
        ("G2 I5", True),
        ("G28", True),
        ("G30 Z5", True),
        # Was darin steht, sieht man der Zeile nicht an.
        ("o<tasche> call [5]", True),
        ("M98 P100", True),
        # Ganz nach oben geht es immer, aber nur das.
        ("G53 G0 Z0", False),
        ("N5 G53 G1 Z0.00 F500", False),
        ("G53 G0 Z0 X10", True),
        ("G53 G0 Z-1", True),
        ("G53 G0 Z[0]", True),
        ("G0 Z0", True),
        # Hier sind es nur Zahlen.
        ("G10 L20 P1 X0 Y0 Z0", False),
        ("G92 Z0", False),
        ("G92.1", False),
        ("G52 X0", False),
        # Diese Zahlen verbraucht der Befehl nicht, oder nicht allein, und LinuxCNC fährt dorthin.
        ("G92.1 X5", True),
        ("G43.2 Z50", True),
        ("G0 G43.1 Z50", True),
        ("T1 M6 G43", False),
        ("M3 S1000", False),
        ("G4 P1 (X10)", False),
        ("#<x>=FIX[3.5]", False),
        ("", False),
    ],
)
def test_which_lines_may_run_into_something(line: str, expected: bool) -> None:
    """Solange der Taster gegen etwas drückt, hält eine Berührung keine Fahrt mehr an (B-376)."""
    assert ProgramText(line.encode("utf-8")).may_hit_something(1) is expected


def test_a_line_that_does_not_exist_hits_nothing() -> None:
    assert not ProgramText(b"G0 X10").may_hit_something(2)
