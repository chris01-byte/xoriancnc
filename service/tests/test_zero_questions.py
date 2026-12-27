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
from core.zero_questions import Leftover, Use, another_than_by_hand, explain, leftovers

X, Y, Z = range(3)


def _with(**changes: float) -> ZeroPoints:
    names = {
        "system": SYSTEM,
        "shift_x": shift_number(X),
        "shift_y": shift_number(Y),
        "shift_z": shift_number(Z),
        "suspended_x": suspended_number(X),
        "origin_x": origin_number(1, X),
        "origin_y": origin_number(1, Y),
        "rotation": rotation_number(1),
        "g55_rotation": rotation_number(2),
        "g55_x": origin_number(2, X),
        "g55_z": origin_number(2, Z),
        "g28_z": fixed_place_number(28, Z),
        "g30_x": fixed_place_number(30, X),
    }
    return ZeroPoints({names[name]: value for name, value in changes.items()})


IN_G54, IN_G55 = Use((1,), keeps_shift=True), Use((2,), keeps_shift=True)


def _found(now: ZeroPoints, known: ZeroPoints | Known | None = None) -> tuple[Leftover, ...]:
    return leftovers(now, known if isinstance(known, Known) else Known(known or ZeroPoints()))


def _codes(found: Iterable[Leftover]) -> list[str]:
    return [one.code for one in found]


def _text(
    one: Leftover, now: ZeroPoints, known: ZeroPoints | Known | None = None, use: Use = IN_G54
) -> str:
    return explain(one, now, known if isinstance(known, Known) else Known(known or _with()), use)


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
    assert _text(one, _with(system=now), _with(system=known)).startswith(words)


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
    text = another_than_by_hand(FirstSystem(chosen, 4, is_chosen=True), (chosen,), known)
    assert (text is not None) is asks
    if text is not None:
        assert "arbeitet in G54, von Hand gewählt oder gesetzt ist zuletzt G55" in text
    assert another_than_by_hand(None, (), known) is None


def test_a_program_for_both_vices_is_no_question() -> None:
    """Es beginnt in G54, und genullt hat er nur G55. Dort arbeitet es auch."""
    first, known = FirstSystem(1, 4, is_chosen=True), Known(ZeroPoints(), 2, frozenset({2}))
    assert another_than_by_hand(first, (1, 2), known) is None
    assert another_than_by_hand(first, (1, 3), known) is not None


def test_a_zero_point_set_in_another_system_than_the_one_that_holds() -> None:
    """# SAFETY: Er hat G55 gewählt und in MDI „G10 L20 P1“ eingegeben. Ein Programm, das selbst
    keines wählt, führe dann zum alten Nullpunkt in G55."""
    known = Known(_with(system=2.0, origin_x=5.0), 1, frozenset({1}))
    text = another_than_by_hand(FirstSystem(2, 4, is_chosen=False), (2,), known)
    assert text is not None
    assert "arbeitet in G55, von Hand gewählt oder gesetzt ist zuletzt G54" in text
    # Gilt inzwischen ein anderes als er denkt, fragt der Dialog schon danach.
    assert another_than_by_hand(FirstSystem(3, 4, is_chosen=False), (3,), known) is None


# ---- Verschiebung --------------------------------------------------------------------------------


def test_a_shift_left_over_from_a_program() -> None:
    """# SAFETY: Ein „Stopp“ in der dritten Lage lässt „G52 Z-8“ stehen. Der nächste Start fuhr
    damit im Eilgang quer durchs Teil, und niemand fragte."""
    now, known = _with(origin_x=5.0, shift_x=60.0, shift_z=-8.5), _with(origin_x=5.0)
    (one,) = _found(now, known)
    assert (one.code, one.numbers, one.put_right) == ("shift_changed", SHIFTS, known)
    text = _text(one, now, known)
    assert "um X 60 mm, Z -8,5 mm verschoben" in text
    assert "Das hat ein Programm stehen lassen" in text
    # Wer genullt hat, solange sie galt, liegt danach um genau so viel daneben (B-129).
    assert "G92.1" in text and "danach auch ihn noch einmal setzen" in text
    # Fragt der Dialog danach, obwohl dieses Programm sie zurücknimmt, stimmt der Satz weiter.
    assert _text(one, now, known, Use((1,), keeps_shift=False)) == text


def test_a_shift_of_the_operator_moves_every_other_system_as_well() -> None:
    """# SAFETY: Er hat das Teil in G54 mit „G92 X0“ genullt. In G55 liegt dadurch alles daneben,
    aber es war kein Programm."""
    now = _with(origin_x=5.0, shift_x=60.0)
    known = Known(now, tied={origin_number(1, X): 60.0})
    (one,) = _found(now, known)
    assert one.put_right == _with(origin_x=65.0)
    text = _text(one, now, known, IN_G55)
    assert "Koordinatensystemen, deren Nullpunkt ohne sie gesetzt ist" in text
    assert "Programm" not in text
    # Ein Programm für beide führt in G55 daneben.
    assert _text(one, now, known, Use((1, 2), keeps_shift=True)) == text


def test_a_shift_that_comes_back() -> None:
    now = _with(suspended_x=60.0)
    (one,) = _found(now)
    assert (one.code, one.put_right) == ("shift_changed", ZeroPoints())
    text = _text(one, now)
    assert "G92.3" in text and "X 60 mm" in text


OWN = Known(_with(origin_x=5.0, shift_x=60.0), amounts={origin_number(1, X): 60.0})
"""Er hat in G54 „G52 X60“ eingegeben."""


@pytest.mark.parametrize(
    ("now", "keeps_shift", "how"),
    [
        ({"shift_x": 60.0}, False, "Dieses Programm nimmt sie zurück. Der Nullpunkt liegt dadurch"),
        # Erst mitten im Programm.
        ({"shift_x": 60.0}, True, "Dieses Programm nimmt sie zurück. Der Nullpunkt liegt dadurch"),
        ({}, False, "Ein Programm oder jemand in MDI hat sie zurückgenommen. Der Nullpunkt liegt"),
        # Vorher hat ein anderes sie verändert.
        ({"shift_x": 1.0}, False, "Dieses Programm nimmt sie zurück. Der Nullpunkt liegt dadurch"),
        ({"shift_x": 60.0}, None, "ist ohne Vorschau nicht zu sehen. Dann läge der Nullpunkt"),
        ({}, None, "Ein Programm oder jemand in MDI hat sie zurückgenommen. Der Nullpunkt liegt"),
    ],
)
def test_a_shift_he_counts_on_and_the_program_does_not_have(
    now: dict[str, float], keeps_shift: bool | None, how: str
) -> None:
    """# SAFETY: Nimmt das Programm mit „G92.1“ die Verschiebung zurück, mit der jemand arbeitet,
    fährt es 60 mm neben das Teil."""
    points = _with(origin_x=5.0, **now)
    (one,) = _found(points, OWN)
    assert (one.code, one.numbers, one.put_right) == ("shift_changed", SHIFTS, _with(origin_x=65.0))
    text = _text(one, points, OWN, Use((1,), keeps_shift))
    assert text.startswith("Für G54 galt zuletzt eine Verschiebung um X 60 mm (G52 oder G92). ")
    assert how in text and "woanders: X um -60 mm. Stimmt das nicht, in MDI G92.1" in text


def test_another_shift_than_the_one_he_counts_on() -> None:
    """Er hat „G52 X60“ in G54 eingegeben und danach „G52 X30“ in G55 (B-148)."""
    now, known = _with(origin_x=5.0, shift_x=30.0), OWN
    (one,) = _found(now, known)
    text = _text(one, now, known)
    assert "um X 60 mm (G52 oder G92). Jetzt gilt X 30 mm." in text
    assert "woanders: X um -30 mm. Stimmt" in text


def test_a_shift_in_a_rotated_system_and_in_two_systems() -> None:
    """Der Satz nennt, wohin sich die Null in der Maschine verschiebt, und jedes System."""
    amounts = {origin_number(1, X): 60.0, origin_number(2, X): 5.0}
    known = Known(_with(g55_rotation=90.0), amounts=amounts)
    now = _with(g55_rotation=90.0)
    (one,) = _found(now, known)
    text = _text(one, now, known, Use((1, 2, 3), keeps_shift=False))
    assert "Für G54 galt" in text and "X um -60 mm. Dasselbe gilt für G55: Y um -5 mm." in text
    # Ohne Vorschau ist offen, wo das Programm arbeitet. Dann nennt er die, um die es geht.
    assert "Für G54 galt" in _text(one, now, known, Use((3,), keeps_shift=None))


def test_a_trace_of_a_shift_is_none() -> None:
    """LinuxCNC rechnet mit Kommazahlen. Ein Tausendstel sieht niemand, und kein Satz nennt es."""
    assert _found(_with(shift_x=0.0004, suspended_x=1e-9)) == ()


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
    assert "G54 ist verstellt: X um 60 mm, Y um -0,5 mm. Das war" in _text(first, now, known)
    assert "G55 ist verstellt: Z um 3 mm. Das war" in _text(second, now, known)
    assert "Drehung" not in _text(first, now, known)


def test_the_shift_of_the_operator_is_no_part_of_that() -> None:
    """Sein eigenes „G52 X60“ gilt, und ein Programm hat nur Y verstellt (B-148)."""
    now = _with(origin_x=5.0, origin_y=7.0, shift_x=60.0)
    _, origin = _found(now, OWN)
    assert origin.put_right == _with(origin_x=5.0, shift_x=60.0)
    assert "ist verstellt: Y um 7 mm. Das war" in _text(origin, now, OWN)


def test_a_zero_point_set_while_something_was_wrong_is_unclear() -> None:
    """# SAFETY: Auch wenn dieselbe Zahl herauskommt. Der Vergleich findet dann immer einen
    Unterschied, sobald das Programm dort in dieser Achse fährt."""
    now, known = _with(origin_x=5.0), Known(_with(origin_x=5.0), unclear=frozenset({5221, 5223}))
    (one,) = _found(now, known)
    assert (one.code, one.numbers) == ("origin_changed", numbers_of(1))
    assert abs(one.put_right[origin_number(1, X)] - 5.0) > 1000.0
    assert one.put_right[origin_number(1, Y)] == 0.0
    text = _text(one, now, known)
    assert text.startswith("Ob der Nullpunkt G54 in X und Z stimmt, ist unklar")
    assert "Länge eines anderen Werkzeugs" in text and "verstellt" not in text
    # Dazu nennt er, was ein Programm in Y verstellt hat.
    now = _with(origin_x=9.0, origin_y=2.0)
    assert "G54 ist verstellt: Y um 2 mm. Das war ein Programm. Ob" in _text(one, now, known)


def test_a_rotation_must_be_taken_back_before_setting_the_zero_point_again() -> None:
    now = _with(origin_x=5.0, rotation=60.0)
    (one,) = _found(now)
    assert "X um 5 mm, gedreht um 60°." in _text(one, now)
    assert "G10 L2 P1 R0 zurück. Danach X und Y neu setzen" in _text(one, now)
    (alone,) = _found(now, _with(origin_x=5.0))
    assert "ist verstellt: gedreht um 60°." in _text(alone, now, _with(origin_x=5.0))


def test_a_fixed_place_moved_by_a_program() -> None:
    now = _with(g28_z=-60.0, g30_x=1.0)
    first, second = _found(now)
    assert (first.code, first.put_right, second.put_right) == (
        "origin_changed",
        _with(g30_x=1.0),
        _with(g28_z=-60.0),
    )
    texts = [_text(one, now) for one in (first, second)]
    assert "an die G28 fährt, ist verstellt: Z um -60 mm" in texts[0] and "G28.1" in texts[0]
    assert "an die G30 fährt, ist verstellt: X um 1 mm" in texts[1] and "G30.1" in texts[1]
