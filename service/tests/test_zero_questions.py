"""Was der Dialog über Nullpunkte sagt, die der Bediener so nicht kennt (B-75, B-124).

Ob es für ein Programm darauf ankommt, vergleicht die Vorschau, siehe ``test_comparison.py``.
"""

from __future__ import annotations

from collections.abc import Iterable

import pytest

from core.zero_points import (
    SHIFTS,
    SYSTEM,
    FirstSystem,
    Known,
    ZeroPoints,
    fixed_place_number,
    numbers_of,
    origin_number,
    rotation_number,
    shift_number,
    suspended_number,
)
from core.zero_questions import Leftover, another_than_by_hand, leftovers

X, Y, Z = range(3)


def _with(**changes: float) -> ZeroPoints:
    names = {
        "system": SYSTEM,
        "shift_x": shift_number(X),
        "shift_z": shift_number(Z),
        "suspended_x": suspended_number(X),
        "origin_x": origin_number(1, X),
        "origin_y": origin_number(1, Y),
        "rotation": rotation_number(1),
        "g55_x": origin_number(2, X),
        "g55_z": origin_number(2, Z),
        "g28_z": fixed_place_number(28, Z),
        "g30_x": fixed_place_number(30, X),
    }
    return ZeroPoints({names[name]: value for name, value in changes.items()})


def _found(now: ZeroPoints, known: ZeroPoints | Known | None = None) -> tuple[Leftover, ...]:
    return leftovers(now, known if isinstance(known, Known) else Known(known or ZeroPoints()))


def _codes(found: Iterable[Leftover]) -> list[str]:
    return [one.code for one in found]


def test_what_is_as_the_operator_knows_it_is_no_question() -> None:
    now = _with(system=2.0, origin_x=10.0, rotation=30.0, g28_z=-4.0)
    assert _found(now, now) == ()
    # LinuxCNC schreibt sechs Stellen, und so genau misst niemand.
    assert _found(_with(origin_x=10.0009), _with(origin_x=10.0)) == ()


# ---- Nullpunktsystem -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("known", "now", "words"),
    [
        (2, 1, "Zuletzt galt G55, jetzt gilt G54. LinuxCNC stellt am Ende jedes Programms"),
        (1, 2, "Zuletzt galt G54, jetzt gilt G55. Nach einem „Stopp“"),
        (9, 3, "Zuletzt galt G59.3, jetzt gilt G56. Nach einem „Stopp“"),
    ],
)
def test_another_system_than_the_last_one(known: int, now: int, words: str) -> None:
    """# SAFETY: Nach M2 gilt G54. Derselbe Start führte dann an einen anderen Ort (B-75)."""
    (one,) = _found(_with(system=now), _with(system=known))
    assert (one.code, one.numbers, one.put_right.system) == ("wcs_changed", (SYSTEM,), known)
    assert one.text.startswith(words)


@pytest.mark.parametrize(
    ("last", "zeroed", "chosen", "asks"),
    [
        (2, {2}, 1, True),
        (2, set(), 1, True),
        (2, {2}, 2, False),
        (0, set(), 1, False),
        # Zwei Schraubstöcke, und in beiden ist gerade frisch genullt.
        (2, {1, 2}, 1, False),
        # In G54 genullt, dann G55 gewählt: Er denkt an G55.
        (2, {1}, 1, True),
    ],
)
def test_a_program_that_chooses_another_system_than_the_operator(
    last: int, zeroed: set[int], chosen: int, asks: bool
) -> None:
    """Sonst käme die Frage bei jedem Wechsel zwischen zwei Schraubstöcken."""
    known = Known(ZeroPoints(), last, frozenset(zeroed))
    text = another_than_by_hand(FirstSystem(chosen, 4, is_chosen=True), known)
    assert (text is not None) is asks
    if text is not None:
        assert "arbeitet in G54, von Hand gewählt oder gesetzt ist zuletzt G55" in text
    assert another_than_by_hand(None, known) is None


def test_a_zero_point_set_in_another_system_than_the_one_that_holds() -> None:
    """# SAFETY: Er hat G55 gewählt und in MDI „G10 L20 P1“ eingegeben. Ein Programm, das selbst
    keines wählt, führe dann zum alten Nullpunkt in G55."""
    known = Known(_with(system=2.0, origin_x=5.0), 1, frozenset({1}))
    text = another_than_by_hand(FirstSystem(2, 4, is_chosen=False), known)
    assert text is not None
    assert "arbeitet in G55, von Hand gewählt oder gesetzt ist zuletzt G54" in text
    # Gilt inzwischen ein anderes als er denkt, fragt der Dialog schon danach.
    assert another_than_by_hand(FirstSystem(3, 4, is_chosen=False), known) is None


# ---- Verschiebung --------------------------------------------------------------------------------


def test_a_shift_left_over_from_a_program() -> None:
    """# SAFETY: Ein „Stopp“ in der dritten Lage lässt „G52 Z-8“ stehen. Der nächste Start fuhr
    damit im Eilgang quer durchs Teil, und niemand fragte."""
    now = _with(origin_x=5.0, shift_x=60.0, shift_z=-8.5)
    (one,) = _found(now, _with(origin_x=5.0))
    assert (one.code, one.numbers, one.put_right) == ("shift_changed", SHIFTS, _with(origin_x=5.0))
    assert "um X 60 mm, Z -8,5 mm verschoben" in one.text
    assert "Das hat ein Programm stehen lassen" in one.text
    # Wer genullt hat, solange sie galt, liegt danach um genau so viel daneben (B-129).
    assert "G92.1" in one.text and "danach auch ihn noch einmal setzen" in one.text


def test_a_shift_of_the_operator_moves_every_other_system_as_well() -> None:
    """# SAFETY: Er hat das Teil in G54 mit „G92 X0“ genullt. In G55 liegt dadurch alles daneben,
    aber es war kein Programm."""
    now = _with(origin_x=5.0, shift_x=60.0)
    shift, origin = _found(now, Known(_with(origin_x=65.0, shift_x=60.0)))
    assert (shift.code, origin.code) == ("shift_changed", "shift_changed")
    assert "Koordinatensystemen, deren Nullpunkt ohne sie gesetzt ist" in shift.text
    assert "Programm" not in shift.text


def test_a_shift_that_comes_back() -> None:
    (one,) = _found(_with(suspended_x=60.0))
    assert (one.code, one.put_right, one.always_counts) == ("shift_changed", ZeroPoints(), False)
    assert "G92.3" in one.text and "X 60 mm" in one.text


@pytest.mark.parametrize(
    ("now", "how"),
    [
        ({"origin_x": 5.0, "shift_x": 60.0}, "Dieses Programm nimmt sie zurück"),
        ({"origin_x": 5.0}, "jemand in MDI hat sie zurückgenommen"),
    ],
)
def test_a_zero_point_that_is_only_right_with_its_shift(now: dict[str, float], how: str) -> None:
    """# SAFETY: Nimmt das Programm mit „G92.1“ die Verschiebung zurück, mit der jemand genullt hat,
    fährt es 60 mm neben das Teil."""
    *_, one = _found(_with(**now), Known(_with(origin_x=65.0, shift_x=60.0)))
    assert (one.code, one.numbers) == ("shift_changed", numbers_of(1))
    assert "G54 ist zusammen mit der Verschiebung um X 60 mm gesetzt" in one.text
    assert how in one.text and "liegt er daneben: X um -60 mm." in one.text


# ---- Nullpunkte und feste Stellen ----------------------------------------------------------------


def test_a_zero_point_moved_by_a_program() -> None:
    """# SAFETY: „G10 L2“ überlebt den Stopp und das Programmende."""
    now, known = _with(origin_x=70.0, origin_y=-0.5, g55_z=3.0), _with(origin_x=10.0)
    first, second = _found(now, known)
    assert (first.code, first.numbers) == ("origin_changed", numbers_of(1))
    assert (second.code, second.numbers) == ("origin_changed", numbers_of(2))
    # Richtiggestellt ist jeweils nur der eine.
    assert first.put_right == _with(origin_x=10.0, g55_z=3.0)
    assert second.put_right == _with(origin_x=70.0, origin_y=-0.5)
    assert "G54 ist verstellt: X um 60 mm, Y um -0,5 mm." in first.text
    assert "G55 ist verstellt: Z um 3 mm." in second.text
    assert "Drehung nimmt" not in first.text


def test_a_rotation_must_be_taken_back_before_setting_the_zero_point_again() -> None:
    (one,) = _found(_with(origin_x=5.0, rotation=60.0))
    assert "X um 5 mm, gedreht um 60°." in one.text
    assert "G10 L2 P1 R0 zurück. Danach X und Y neu setzen" in one.text
    (alone,) = _found(_with(origin_x=5.0, rotation=60.0), _with(origin_x=5.0))
    assert "ist verstellt: gedreht um 60°." in alone.text


def test_a_fixed_place_moved_by_a_program() -> None:
    first, second = _found(_with(g28_z=-60.0, g30_x=1.0))
    assert (first.code, first.put_right, second.put_right) == (
        "origin_changed",
        _with(g30_x=1.0),
        _with(g28_z=-60.0),
    )
    assert "an die G28 fährt, ist verstellt: Z um -60 mm" in first.text and "G28.1" in first.text
    assert "an die G30 fährt, ist verstellt: X um 1 mm" in second.text and "G30.1" in second.text


def test_what_a_program_uses_that_nobody_can_read() -> None:
    """Ohne Vorschau weiß niemand mehr. Wahrscheinlich fährt es dort, wo die Maschine steht."""
    now = _with(system=2.0, shift_z=-8.0, g55_z=3.0, origin_x=9.0, g28_z=1.0, suspended_x=0.0)
    found = _found(now)
    assert _codes(found) == [
        *("wcs_changed", "shift_changed", "origin_changed", "origin_changed", "origin_changed"),
    ]
    likely = [one for one in found if one.always_counts]
    assert _codes(likely) == ["wcs_changed", "shift_changed", "origin_changed"]
    assert "G55" in likely[2].text
