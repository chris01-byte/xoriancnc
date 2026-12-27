"""Was eine getippte Zeile an Nullpunkten setzt."""

from __future__ import annotations

import pytest

from core.typed_line import act_of
from core.zero_points import (
    FIXED_PLACES,
    SHIFTS,
    SUSPENDED_SHIFTS,
    SYSTEM,
    Act,
    ZeroPoints,
    origin_number,
    rotation_number,
    shift_number,
)

X, Y, Z = range(3)
NOW = ZeroPoints({SYSTEM: 3.0, shift_number(Y): 7.0})
"""Es gilt G56."""


def _numbers(*numbers: int) -> dict[str, object]:
    return {"numbers": frozenset(numbers)}


def _sets(*numbers: int) -> dict[str, object]:
    return {"sets_shifts": frozenset(numbers)}


def _places(*numbers: int) -> dict[str, object]:
    return {"places": frozenset(numbers)}


@pytest.mark.parametrize(
    ("line", "act"),
    [
        # „Hier ist null“ nennt eine Stelle, die Zahl des Nullpunkts rechnet LinuxCNC aus.
        ("G10 L20 P2 X0 Y0", _places(origin_number(2, X), origin_number(2, Y))),
        ("g10l2p1z-5r0 (Notiz)", _numbers(origin_number(1, Z), rotation_number(1))),
        # P0 meint das System, das gilt. Wählt der Satz selbst eines, gilt das schon.
        ("G10 L20 P0 Y[1+2]", _places(origin_number(3, Y))),
        ("G10 L2 P0 X5", _numbers(origin_number(3, X))),
        # G52 nennt einen Betrag, G92 eine Stelle. Beides löscht, was ausgesetzt war.
        ("G52 Y7", _numbers(shift_number(Y), *SUSPENDED_SHIFTS) | _sets(shift_number(Y))),
        (
            "G92 X0 Z5",
            _numbers(shift_number(X), shift_number(Z), *SUSPENDED_SHIFTS)
            | _places(origin_number(3, X), origin_number(3, Z))
            | _sets(shift_number(X), shift_number(Z)),
        ),
        # Wer 0 nennt, nimmt mit G52 zurück. Was die Zeile erst ausrechnet, weiß niemand vorher.
        (
            "G52 X0 Y-0.0 Z2",
            _numbers(*SHIFTS, *SUSPENDED_SHIFTS) | _sets(shift_number(Z)),
        ),
        ("G92.1", _numbers(*SHIFTS, *SUSPENDED_SHIFTS)),
        ("G92.2", _numbers(*SHIFTS, *SUSPENDED_SHIFTS)),
        ("G92.3", _numbers(*SHIFTS, *SUSPENDED_SHIFTS) | _sets(*SHIFTS)),
        ("G28.1", _numbers(*FIXED_PLACES[28])),
        ("G30.1", _numbers(*FIXED_PLACES[30])),
        # Die überliest LinuxCNC.
        ("/G92.1", {}),
        (" / G55", {}),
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
    assert act_of(line, NOW) == Act(3, **act)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("line", "act"),
    [
        ("G59.3", Act(9, chooses_system=True)),
        ("G55 G10 L20 P0 Y0", Act(2, chooses_system=True, places=frozenset({5242}))),
        (
            "G54 G92 X0",
            Act(
                1,
                chooses_system=True,
                numbers=frozenset({5211, *SUSPENDED_SHIFTS}),
                places=frozenset({5221}),
                sets_shifts=frozenset({5211}),
            ),
        ),
    ],
)
def test_linuxcnc_chooses_the_system_first(line: str, act: Act) -> None:
    assert act_of(line, NOW) == act


@pytest.mark.parametrize(
    ("line", "names"),
    [
        ("G10 L2 P1 X[#5221+60]", _numbers(origin_number(1, X))),
        ("G52 X[#5211]", _numbers(5211, *SUSPENDED_SHIFTS) | _sets(5211)),
        # Welches System, weiß erst LinuxCNC.
        ("G10 L20 P#1 X0", {}),
    ],
)
def test_who_calculates_does_not_see_the_result(line: str, names: dict[str, object]) -> None:
    assert act_of(line, NOW) == Act(3, is_computed=True, **names)  # type: ignore[arg-type]


@pytest.mark.parametrize("line", ["M98 P100", "N5 m98 P3 L2", "o<teil2> call", "G[50+2] X60"])
def test_what_a_line_hides_may_be_a_shift(line: str) -> None:
    """# SAFETY: „M98 P100“ ruft in MDI ein Unterprogramm des geladenen Programms auf, gemessen am
    echten LinuxCNC. Steht darin ein „G52 X60“, das schon galt, ändert sich keine Zahl, und niemand
    fragte (B-166)."""
    act = act_of(line, ZeroPoints())
    assert (act.sets_shifts, act.numbers, act.places) == ({*SHIFTS}, frozenset(), frozenset())
    for harmless in ("(M98 P100)", "M9", "G0 X98", "/M98 P100"):
        assert act_of(harmless, ZeroPoints()).sets_shifts == frozenset()


def test_bringing_back_a_shift_that_there_is_not_sets_nothing() -> None:
    """„G92.3“ zur Sicherheit, und keine ist ausgesetzt: Danach ist alles wie davor."""
    assert act_of("G92.3", ZeroPoints()).sets_shifts == frozenset()
    for one_of_them in (SHIFTS[1], SUSPENDED_SHIFTS[1]):
        assert act_of("G92.3", ZeroPoints({one_of_them: 3.0})).sets_shifts == {*SHIFTS}
