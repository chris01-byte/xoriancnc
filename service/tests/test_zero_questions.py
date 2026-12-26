"""Wonach die Startprüfung bei Nullpunkten fragt, und wonach nicht (B-75, B-124)."""

from __future__ import annotations

import pytest

from core.preview.job import Extent, PreviewError, Summary
from core.zero_points import (
    SYSTEM,
    FirstSystem,
    Known,
    ZeroPoints,
    fixed_place_number,
    origin_number,
    rotation_number,
    shift_number,
    suspended_number,
)
from core.zero_questions import ZeroQuestion, first_system, used_numbers, zero_questions

X, Y, Z = range(3)
_EXTENT = Extent(0.0, 1.0)
_HERE = FirstSystem(1, 1, is_chosen=False)


def _with(**changes: float) -> ZeroPoints:
    names = {
        "system": SYSTEM,
        "shift_x": shift_number(X),
        "shift_z": shift_number(Z),
        "suspended_x": suspended_number(X),
        "origin_x": origin_number(1, X),
        "origin_y": origin_number(1, Y),
        "rotation": rotation_number(1),
        "g55_z": origin_number(2, Z),
        "g28_z": fixed_place_number(28, Z),
        "g30_x": fixed_place_number(30, X),
    }
    return ZeroPoints({names[name]: value for name, value in changes.items()})


def _ask(
    now: ZeroPoints,
    known: ZeroPoints | None = None,
    *uses: tuple[int, int],
    first: FirstSystem | None = _HERE,
    by_hand: int = 0,
) -> list[tuple[ZeroQuestion, str, int | None]]:
    preview = Summary((_EXTENT, _EXTENT, _EXTENT), first_system=first, zero_use=uses)
    return list(zero_questions(preview, now, Known(known or ZeroPoints(), by_hand)))


# ---- Nullpunktsystem -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("known", "now", "words"),
    [
        (2, 1, "Zuletzt galt G55, jetzt gilt G54. LinuxCNC stellt am Ende jedes Programms"),
        (1, 2, "Zuletzt galt G54, jetzt gilt G55. Nach einem „Stopp“"),
        (9, 3, "Zuletzt galt G59.3, jetzt gilt G56. Nach einem „Stopp“"),
    ],
)
def test_a_program_that_chooses_no_system_runs_where_nobody_expects_it(
    known: int, now: int, words: str
) -> None:
    """# SAFETY: Nach M2 gilt G54. Derselbe Start führte dann an einen anderen Ort (B-75)."""
    first = FirstSystem(now, 4, is_chosen=False)
    ((code, text, line),) = _ask(_with(system=now), _with(system=known), first=first, by_hand=known)
    assert (code, line) == ("wcs_changed", None)
    assert text.startswith(words)
    assert _ask(_with(system=now), _with(system=now), first=first) == []
    assert _ask(_with(system=now), _with(system=known), first=None) == []


def test_a_program_that_chooses_itself_is_asked_about_only_against_the_operator() -> None:
    """Sonst käme die Frage bei jedem Wechsel zwischen zwei Schraubstöcken."""
    chosen = FirstSystem(1, 4, is_chosen=True)
    # Zuletzt lief ein Programm in G55, oder es gilt noch nach einem Stopp.
    assert _ask(_with(system=2.0), _with(system=2.0), first=chosen) == []
    assert _ask(_with(), _with(system=2.0), first=chosen, by_hand=1) == []
    ((code, text, line),) = _ask(_with(), _with(), first=chosen, by_hand=2)
    assert (code, line) == ("wcs_changed", 4)
    assert "arbeitet in G54, von Hand gewählt oder gesetzt ist zuletzt G55" in text


# ---- Verschiebung --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("now", "known", "uses", "found", "words"),
    [
        ({"shift_z": -8.0}, {}, "xyz", 3, "um Z -8 mm verschoben"),
        ({"shift_x": 60.0, "shift_z": 0.5}, {}, "zxy", 1, "um X 60 mm, Z 0,5 mm verschoben"),
        ({}, {"shift_z": -8.0}, "z", 1, "um Z -8 mm (G52 oder G92) gilt nicht mehr"),
        # Bekannt, nicht benutzt, oder nur gerundet.
        ({"shift_z": -8.0}, {"shift_z": -8.0}, "xyz", None, ""),
        ({"shift_z": -8.0}, {}, "xy", None, ""),
        ({"shift_z": 0.0009}, {}, "z", None, ""),
        ({}, {}, "xyz", None, ""),
    ],
)
def test_a_shift_left_over_from_a_program_must_be_confirmed(
    now: dict[str, float], known: dict[str, float], uses: str, found: int | None, words: str
) -> None:
    """# SAFETY: Ein „Stopp“ in der dritten Lage lässt „G52 Z-8“ stehen. Der nächste Start fuhr
    damit im Eilgang quer durchs Teil, und niemand fragte."""
    lines = [(shift_number("xyz".index(axis)), line) for line, axis in enumerate(uses, start=1)]
    questions = _ask(_with(**now), _with(**known), *lines)
    assert [line for _, _, line in questions] == ([] if found is None else [found])
    for code, text, _ in questions:
        assert code == "shift_changed"
        assert words in text


def test_a_shift_that_comes_back_must_be_confirmed() -> None:
    use = (suspended_number(X), 5)
    ((code, text, line),) = _ask(_with(suspended_x=60.0), _with(), use)
    assert (code, line) == ("shift_changed", 5)
    assert "G92.3" in text and "X 60 mm" in text
    ((_, text, _),) = _ask(_with(), _with(suspended_x=60.0), use)
    assert "keine mehr" in text
    assert _ask(_with(suspended_x=60.0), _with(), (shift_number(X), 5)) == []


def test_after_taking_it_back_the_zero_point_needs_a_look() -> None:
    """# SAFETY: Wer genullt hat, solange sie galt, liegt danach um genau so viel daneben (C)."""
    ((_, text, _),) = _ask(_with(shift_x=60.0), _with(), (shift_number(X), 1))
    assert "G92.1" in text and "danach auch ihn noch einmal setzen" in text


# ---- Nullpunkte und feste Stellen ----------------------------------------------------------------


def test_a_zero_point_moved_by_a_program_must_be_confirmed() -> None:
    """# SAFETY: „G10 L2“ überlebt den Stopp und das Programmende."""
    now, known = _with(origin_x=70.0, origin_y=-0.5, g55_z=3.0), _with(origin_x=10.0)
    uses = [(origin_number(1, Y), 9), (origin_number(1, X), 8), (origin_number(2, Z), 7)]
    first, second = _ask(now, known, *uses)
    assert (first[0], first[2], second[0], second[2]) == ("origin_changed", 8, "origin_changed", 7)
    assert "G54 ist verstellt: X um 60 mm, Y um -0,5 mm." in first[1]
    assert "Drehung nimmt" not in first[1]
    assert "G55 ist verstellt: Z um 3 mm." in second[1]
    assert _ask(now, now, *uses) == []


def test_a_rotation_must_be_taken_back_before_setting_the_zero_point_again() -> None:
    now = _with(origin_x=5.0, rotation=60.0)
    ((_, text, line),) = _ask(now, _with(), (rotation_number(1), 2), (origin_number(1, X), 2))
    assert line == 2
    assert "X um 5 mm, gedreht um 60°." in text
    assert "G10 L2 P1 R0 zurück. Danach X und Y neu setzen" in text
    ((_, text, _),) = _ask(now, _with(origin_x=5.0), (rotation_number(1), 2))
    assert "ist verstellt: gedreht um 60°." in text


def test_a_fixed_place_moved_by_a_program_must_be_confirmed() -> None:
    now = _with(g28_z=-60.0, g30_x=1.0)
    first, second = _ask(now, _with(), (5163, 4), (5181, 6))
    assert (first[0], first[2], second[2]) == ("origin_changed", 4, 6)
    assert "an die G28 fährt, ist verstellt: Z um -60 mm" in first[1] and "G28.1" in first[1]
    assert "an die G30 fährt, ist verstellt: X um 1 mm" in second[1] and "G30.1" in second[1]


# ---- Ohne Vorschau -------------------------------------------------------------------------------


def test_without_a_preview_everything_in_force_may_be_used() -> None:
    error = PreviewError("Probe")
    now = _with(system=2.0, shift_z=-8.0, g55_z=3.0, origin_x=9.0, g28_z=1.0)
    assert first_system(error, now) == FirstSystem(2, 1, is_chosen=False)
    assert len(used_numbers(error, now)) == 7
    questions = list(zero_questions(error, now, Known(ZeroPoints())))
    assert [(code, line) for code, _, line in questions] == [
        ("wcs_changed", None),
        ("shift_changed", None),
        ("origin_changed", None),
    ]
    assert "G55" in questions[2][1]
    assert list(zero_questions(error, now, Known(now))) == []
