"""Was der Dialog über Nullpunkte sagt, die der Bediener so nicht kennt (B-75, B-124).

Ob es für ein Programm darauf ankommt, vergleicht die Vorschau, siehe ``test_comparison.py``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

import pytest

from core.zero_points import (
    ELSEWHERE_MM,
    SHIFTS,
    SYSTEM,
    Known,
    SystemUse,
    ZeroPoints,
    fixed_place_number,
    numbers_of,
    origin_number,
    rotation_number,
    shift_number,
    suspended_number,
)
from core.zero_questions import Leftover, another_than_by_hand, explain, leftovers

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


def _uses(*systems: int, own_shift: tuple[int, ...] = ()) -> tuple[SystemUse, ...]:
    """In diesen Systemen arbeitet ein Programm, und dort hat es G52 selbst geändert."""
    return tuple(SystemUse(system, 1, is_chosen=True, own_shift=own_shift) for system in systems)


IN_G54, IN_G55 = _uses(1), _uses(2)
TAKES_IT_BACK = _uses(1, own_shift=(X, Y, Z))
HALFWAY = (SystemUse(1, 1, is_chosen=True, changing_shift=(X,)),)


def _found(now: ZeroPoints, known: ZeroPoints | Known | None = None) -> tuple[Leftover, ...]:
    return leftovers(now, known if isinstance(known, Known) else Known(known or ZeroPoints()))


def _codes(found: Iterable[Leftover]) -> list[str]:
    return [one.code for one in found]


def _text(
    one: Leftover,
    now: ZeroPoints,
    known: ZeroPoints | Known | None = None,
    uses: Sequence[SystemUse] = IN_G54,
    *,
    is_guess: bool = False,
) -> str:
    known = known if isinstance(known, Known) else Known(known or _with())
    return explain(one, now, known, uses, is_guess=is_guess)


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
    text = another_than_by_hand(_uses(chosen), known)
    assert (text is not None) is asks
    if text is not None:
        assert "arbeitet in G54, von Hand gewählt oder gesetzt ist zuletzt G55" in text
    assert another_than_by_hand((), known) is None


def test_a_program_for_both_vices_is_no_question() -> None:
    """Es beginnt in G54, und genullt hat er nur G55. Dort arbeitet es auch."""
    known = Known(ZeroPoints(), 2, frozenset({2}))
    assert another_than_by_hand(_uses(1, 2), known) is None
    assert another_than_by_hand(_uses(1, 3), known) is not None


def test_a_zero_point_set_in_another_system_than_the_one_that_holds() -> None:
    """# SAFETY: Er hat G55 gewählt und in MDI „G10 L20 P1“ eingegeben. Ein Programm, das selbst
    keines wählt, führe dann zum alten Nullpunkt in G55."""
    known = Known(_with(system=2.0, origin_x=5.0), 1, frozenset({1}))
    text = another_than_by_hand([SystemUse(2, 4, is_chosen=False)], known)
    assert text is not None
    assert "arbeitet in G55, von Hand gewählt oder gesetzt ist zuletzt G54" in text
    # Gilt inzwischen ein anderes als er denkt, fragt der Dialog schon danach.
    assert another_than_by_hand([SystemUse(3, 4, is_chosen=False)], known) is None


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
    assert _text(one, now, known, TAKES_IT_BACK) == text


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
    assert _text(one, now, known, _uses(1, 2)) == text


def test_a_shift_that_comes_back() -> None:
    now = _with(suspended_x=60.0)
    (one,) = _found(now)
    assert (one.code, one.put_right) == ("shift_changed", ZeroPoints())
    text = _text(one, now)
    assert "G92.3" in text and "X 60 mm" in text


OWN = Known(_with(origin_x=5.0, shift_x=60.0), amounts={origin_number(1, X): 60.0})
"""Er hat in G54 „G52 X60“ eingegeben."""


AGAIN = "Soll sie wieder gelten, in MDI G21 G52 X60 eingeben. Sonst dort G92.1 eingeben. Danach"
ANEW = "Stimmt das nicht, in MDI G92.1 eingeben, den Nullpunkt neu setzen und neu prüfen."


@pytest.mark.parametrize(
    ("now", "uses", "is_guess", "how", "advice"),
    [
        ({"shift_x": 60.0}, TAKES_IT_BACK, False, "Dieses Programm nimmt sie zurück.", ANEW),
        ({"shift_x": 60.0}, HALFWAY, False, "Dieses Programm nimmt sie zurück.", ANEW),
        ({}, IN_G54, False, "Ein Programm oder jemand in MDI hat sie zurückgenommen.", AGAIN),
        # Noch einmal eingeben hülfe nicht: Das Programm nimmt sie auch selbst zurück.
        ({}, TAKES_IT_BACK, False, "Ein Programm oder jemand in MDI hat sie zurückgenommen.", ANEW),
        # Vorher hat ein anderes sie verändert.
        ({"shift_x": 1.0}, TAKES_IT_BACK, False, "Dieses Programm nimmt sie zurück.", ANEW),
        ({"shift_x": 60.0}, IN_G54, True, "ist ohne Vorschau nicht zu sehen.", ANEW),
        ({}, IN_G54, True, "Ein Programm oder jemand in MDI hat sie zurückgenommen.", AGAIN),
    ],
)
def test_a_shift_he_counts_on_and_the_program_does_not_have(
    now: dict[str, float], uses: tuple[SystemUse, ...], is_guess: bool, how: str, advice: str
) -> None:
    """# SAFETY: Nimmt das Programm mit „G92.1“ die Verschiebung zurück, mit der jemand arbeitet,
    fährt es 60 mm neben das Teil."""
    points = _with(origin_x=5.0, **now)
    (one,) = _found(points, OWN)
    assert (one.code, one.numbers, one.put_right) == ("shift_changed", SHIFTS, _with(origin_x=65.0))
    text = _text(one, points, OWN, uses, is_guess=is_guess)
    assert text.startswith("Für G54 galt zuletzt eine Verschiebung um X 60 mm (G52 oder G92). ")
    assert how in text and "woanders: X um -60 mm. " in text
    assert advice in text
    assert ("Dann läge der" in text) is ("Vorschau" in how)


def test_whoever_has_taken_the_shift_back_is_named() -> None:
    """In X gilt inzwischen die Verschiebung aus einem anderen System, und dieses Programm nimmt sie
    zurück. Es fährt in G54 aber nur Z, und dort war sie schon davor weg."""
    both = {origin_number(1, X): 25.0, origin_number(1, Z): 9.0}
    now, known = _with(shift_x=25.0), Known(_with(), amounts=both)
    (one,) = _found(now, known)
    for axes, how in (((Z,), "Ein Programm oder jemand in MDI hat"), ((X, Z), "Dieses Programm")):
        own = tuple(axis for axis in (X, Y) if axis not in axes)
        uses = [SystemUse(1, 1, is_chosen=True, own_shift=(*own, X), axes=axes)]
        assert f"(G52 oder G92). {how}" in _text(one, now, known, uses)


def test_his_own_shift_may_only_matter_together_with_something_else() -> None:
    """Er meint G55, wo er mit keiner rechnet, und es gilt G54. Dass dieses Programm sie
    zurücknimmt, stimmte dann nicht."""
    now = _with(origin_x=5.0, shift_x=60.0)
    known = Known(_with(origin_x=5.0, shift_x=60.0, system=2.0), amounts=OWN.amounts)
    _, one = _found(now, known)
    text = _text(one, now, known)
    assert text.startswith("Alles ist um X 60 mm verschoben (G52 oder G92), auch in Koordinaten")


def test_another_shift_than_the_one_he_counts_on() -> None:
    """Er hat „G52 X60“ in G54 eingegeben und danach „G52 X30“ in G55 (B-148)."""
    now, known = _with(origin_x=5.0, shift_x=30.0, shift_z=-0.5), OWN
    (one,) = _found(now, known)
    text = _text(one, now, known)
    assert "um X 60 mm (G52 oder G92). Jetzt gilt X 30 mm, Z -0,5 mm." in text
    # Die Zeile stellt auch zurück, was er nicht kennt.
    assert "woanders: X um -30 mm, Z um -0,5 mm. Soll" in text and "G21 G52 X60 Z0 ein" in text


@pytest.mark.parametrize(
    ("amounts", "helps"),
    [
        ({origin_number(1, X): 60.0, origin_number(2, X): 60.0}, True),
        ({origin_number(1, X): 60.0, origin_number(2, X): 5.0}, False),
        ({origin_number(1, X): 60.0}, False),
    ],
    ids=["the same in both", "another one", "none in the other"],
)
def test_one_shift_for_two_systems_helps_only_if_he_counts_on_it_in_both(
    amounts: dict[int, float], helps: bool
) -> None:
    """LinuxCNC kennt nur eine für alle Systeme. Der Rat für G54 verschöbe sonst das Teil in G55."""
    now, known = _with(), Known(_with(), amounts=amounts)
    (one,) = _found(now, known)
    assert ("G21 G52 X60 ein" in _text(one, now, known, _uses(1, 2))) is helps
    # In G55 arbeitet das Programm nicht. Dort fragt es erst das nächste Mal.
    assert "G21 G52 X60 ein" in _text(one, now, known)


@pytest.mark.parametrize(
    ("now", "holds"),
    [({"shift_x": 60.0}, "Jetzt gilt X 60 mm, auch in G56."), ({}, "Jetzt gilt keine.")],
)
def test_a_line_about_the_shift_that_was_cut_off(now: dict[str, float], holds: str) -> None:
    """# SAFETY: Das zählt immer, auch wenn genau das gilt, was er davor kannte."""
    points, unclear = _with(**now), frozenset({origin_number(1, X), origin_number(2, X)})
    for amounts in ({}, {origin_number(1, X): 60.0}):
        known = Known(points, amounts=amounts, unclear_shift=unclear)
        (one,) = _found(points, known)
        assert (one.code, one.numbers) == ("shift_changed", SHIFTS)
        for system in (1, 2):
            assert abs(one.put_right.zero_of(system)[X]) > 1000.0
        text = _text(one, points, known, _uses(1, 2, 3))
        assert text.startswith("Ob für G54 und G55 eine Verschiebung gelten soll (G52 oder G92),")
        assert holds in text
        # In G56 arbeitet er ohne sie, und das weiß er. Gälte sonst gar nichts, bliebe nur das.
        text = _text(one, points, known, _uses(3))
        assert ("unklar" in text) is (not now and not amounts)
        assert "  " not in text


def test_beside_a_shift_for_all_it_names_what_moves_in_one_system() -> None:
    """# SAFETY: In G54 ist X mit „G92 X0“ genullt, danach „G52 X0 Z30“ getippt. Für ein Programm in
    G54 und G56 hieß es nur, alles sei um Z 30 mm verschoben. Bestätigt, fragte danach niemand mehr
    nach X (B-154)."""
    tied, x_in_g55 = {origin_number(1, X): -10.0}, {origin_number(2, X): 5.0}
    moved = (
        "Für G54 galt zuletzt eine Verschiebung um X -10 mm, Z 30 mm. Der Nullpunkt liegt dadurch "
        "woanders: X um 10 mm. "
    )
    now, amounts = _with(shift_z=30.0), {origin_number(1, Z): 30.0}
    for known, before in (
        (Known(now, amounts=amounts, tied=tied), "deren Nullpunkt ohne sie gesetzt ist. "),
        (Known(_with(), amounts=amounts, tied=tied), "oder an seinem Ende. "),
        (
            Known(now, amounts=amounts, tied=tied, unclear_shift=frozenset(x_in_g55)),
            "Jetzt gilt Z 30 mm, auch in G56. ",
        ),
    ):
        (one,) = _found(now, known)
        assert f"{before}{moved}S" in _text(one, now, known, _uses(1, 2, 3))
    # Was unklar ist, nennt er nur einmal.
    known = Known(now, amounts=x_in_g55, unclear_shift=frozenset(x_in_g55))
    (one,) = _found(now, known)
    assert "galt zuletzt" not in _text(one, now, known, _uses(1, 2))


def test_to_type_it_again_does_not_help_if_the_program_takes_it_back_halfway() -> None:
    known, now = Known(_with(), amounts={origin_number(1, X): 60.0}), _with()
    (one,) = _found(now, known)
    for axis, helps in ((X, False), (Y, True)):
        uses = [SystemUse(1, 1, is_chosen=True, changing_shift=(axis,))]
        assert ("G21 G52 X60 ein" in _text(one, now, known, uses)) is helps


def test_a_shift_from_g92_can_be_typed_again() -> None:
    """LinuxCNC rechnet mit mehr Stellen, als ein Satz nennt. Minus null gibt es auch nicht."""
    tied = {origin_number(1, X): 17.33333, origin_number(1, Y): -120.0}
    known, now = Known(_with(), tied=tied), _with(shift_z=-2.0)
    (one,) = _found(now, known)
    text = _text(one, now, known)
    assert "G21 G52 X17.333 Y-120 Z0 ein" in text
    # Ohne sie liegt die Null nicht dort, wo er sie gesetzt hat.
    assert "Sonst dort G92.1 eingeben und den Nullpunkt neu setzen. Danach neu prüfen." in text
    amounts = {origin_number(system, X): 5.0 for system in (1, 2)}
    for system, uses in ((1, _uses(1, 2)), (2, _uses(1, 2)), (2, IN_G54)):
        both = Known(_with(), amounts=amounts, tied={origin_number(system, X): 5.0})
        text = _text(_found(_with(), both)[0], _with(), both, uses)
        assert ("neu setzen" in text) is (system in {use.system for use in uses})


@pytest.mark.parametrize(
    ("covered", "changes", "says"),
    [
        # Er hat nur gemessen, und alles ist wie vorher.
        ({X: 5.0, Z: 0.0}, {}, "In X und Z liegt G54 damit wieder dort, wo er vor G92 lag."),
        # Davor galt sein „G52 X60“. „G92.1“ hat es mit zurückgenommen.
        (
            {X: 65.0, Z: 0.0},
            {},
            "Auch dort, wo er vor G92 lag, liegt G54 nicht mehr: X um -60 mm.",
        ),
        # Ein Programm hat ihn verstellt, bevor er gemessen hat.
        ({X: 5.0, Z: 2.5}, {}, "Auch dort, wo er vor G92 lag, liegt G54 nicht mehr: Z um -2,5 mm."),
        # Was er in einer Achse nicht wissen kann, verdeckt nichts in den anderen.
        (
            {X: ELSEWHERE_MM, Z: 0.0},
            {},
            "In Z liegt G54 damit wieder dort, wo er vor G92 lag. Wo G54 in X vor G92 lag, lässt "
            "sich nicht sagen.",
        ),
        (
            {X: ELSEWHERE_MM, Z: 2.5},
            {},
            "Auch dort, wo er vor G92 lag, liegt G54 nicht mehr: Z um -2,5 mm. Wo G54 in X vor G92 "
            "lag, lässt sich nicht sagen.",
        ),
        ({X: ELSEWHERE_MM}, {}, "Wo G54 in X vor G92 lag, lässt sich nicht sagen."),
        # Gedreht wird um den Nullpunkt, und der bleibt dabei, wo er ist.
        ({X: 5.0}, {"rotation": 30.0}, "In X liegt G54 damit wieder dort, wo er vor G92 lag."),
        ({}, {}, None),
    ],
)
@pytest.mark.parametrize("has_tried", [False, True], ids=["measured", "milled"])
def test_the_question_says_where_zero_was_before_g92(
    covered: dict[int, float], changes: dict[str, float], says: str | None, has_tried: bool
) -> None:
    """# SAFETY: Hat er mit G92 nur gemessen, denkt er an die Stelle von davor. Wie weit es zu der
    von G92 ist, sagt ihm nichts. Er bestätigte, und 60 oder 45 mm blieben unerwähnt (B-158)."""
    then = {origin_number(1, axis): place for axis, place in covered.items()}
    now = _with(origin_x=5.0, **changes)
    tied = {origin_number(1, X): 20.0, origin_number(1, Z): -3.0}
    tried = frozenset(then if has_tried else ())
    known = Known(now, tied=tied, covered=then, tried=tried)
    (one,) = _found(now, known)
    text = _text(one, now, known)
    assert ("G92 lag" in text) is (says is not None)
    assert says is None or f"Z um 3 mm. {says} S" in text
    # Wer so weit verschiebt, wie er gemessen hat, liegt erst recht daneben.
    has_only_measured = bool(covered) and not has_tried
    assert ("G21 G52" in text) is not has_only_measured
    anew = "Stimmt das nicht, in MDI G92.1 eingeben, den Nullpunkt neu"
    assert (anew in text) is has_only_measured


def test_an_axis_that_still_is_where_g92_has_put_it_is_not_named() -> None:
    """Er hat nur X zurückgenommen. In Z gilt G92 weiter, und dort liegt nichts woanders."""
    z = origin_number(1, Z)
    tied, then = {origin_number(1, X): 20.0, z: -3.0}, {origin_number(1, X): 0.0, z: 8.0}
    now = _with(shift_z=-3.0)
    known = Known(now, tied=tied, covered=then)
    (one,) = _found(now, known)
    assert "In X liegt G54 damit wieder dort, wo er vor G92 lag. S" in _text(one, now, known)


@pytest.mark.parametrize("rotation", [0.0, 90.0])
def test_beside_an_unclear_axis_it_says_what_has_moved_in_the_others(rotation: float) -> None:
    """# SAFETY: „G52 Y30“ ist gestoppt worden, Z hat er danach mit G92 genullt, und ein Programm
    hat es zurückgenommen. Es hieß nur, für G54 sei eine Verschiebung unklar. Bestätigt, fragte
    danach niemand mehr nach Z."""
    z = origin_number(1, Z)
    now = _with(shift_x=7.0, rotation=rotation)
    known = Known(
        now,
        amounts={origin_number(1, X): 12.0},
        tied={z: 0.87},
        covered={z: 6.0},
        unclear_shift=frozenset({origin_number(1, Y)}),
    )
    (one,) = _found(now, known)
    text = _text(one, now, known)
    # Gedreht hängen X und Y aneinander. Ist eine davon unklar, ist es auch die andere.
    amounts, way = ("Z 0,87 mm", "") if rotation else ("X 12 mm, Z 0,87 mm", "X um -5 mm, ")
    assert (
        f"Jetzt gilt X 7 mm. Für G54 galt zuletzt eine Verschiebung um {amounts}. Der Nullpunkt "
        f"liegt dadurch woanders: {way}Z um -0,87 mm. Auch dort, wo er vor G92 lag, liegt G54 "
        "nicht mehr: Z um -6 mm. Stimmt das nicht, in MDI G92.1 oder das richtige G52"
    ) in text


def test_beside_a_shift_for_all_it_says_where_zero_was_before_g92() -> None:
    """Dasselbe, wenn noch eine andere gilt, und wenn sein Nullpunkt in G55 liegt."""
    now, origin = _with(shift_z=30.0), origin_number(2, X)
    known = Known(now, tied={origin: 20.0}, covered={origin: 7.0})
    (one,) = _found(now, known)
    text = _text(one, now, known, _uses(1, 2))
    assert "X um -20 mm, Z um 30 mm. Auch dort, wo er vor G92 lag, liegt G55 nicht" in text
    assert "nicht mehr: X um -7 mm. Soll" in text
    now = _with()
    known = Known(now, amounts={origin_number(1, X): 5.0}, tied={origin: 20.0}, covered={origin: 0})
    text = _text(_found(now, known)[0], now, known, _uses(1, 2))
    assert "Dasselbe gilt für G55: X um -20 mm. In X liegt G55 damit wieder dort" in text


def test_a_shift_that_he_has_typed_himself_was_no_program() -> None:
    """Sein „G52 Z-2“ gilt. Was sonst noch im Gedächtnis steht, hat jemand zurückgenommen."""
    now, known = _with(shift_z=-2.0), Known(_with(shift_x=5.0, shift_z=-2.0))
    (one,) = _found(now, known)
    assert "auch in Koordinatensystemen" in _text(one, now, known, IN_G55)
    known = Known(_with(shift_z=-3.0))
    assert "Das hat ein Programm" in _text(_found(now, known)[0], now, known, IN_G55)


def test_a_shift_in_a_rotated_system_and_in_two_systems() -> None:
    """Der Satz nennt, wohin sich die Null in der Maschine verschiebt, und jedes System."""
    amounts = {origin_number(1, X): 60.0, origin_number(2, X): 5.0}
    known = Known(_with(g55_rotation=90.0), amounts=amounts)
    now = _with(g55_rotation=90.0)
    (one,) = _found(now, known)
    text = _text(one, now, known, _uses(1, 2, 3))
    assert "Für G54 galt" in text and "X um -60 mm. Dasselbe gilt für G55: Y um -5 mm." in text
    # Ohne Vorschau ist offen, wo das Programm arbeitet. Dann nennt er die, um die es geht.
    assert "Für G54 galt" in _text(one, now, known, _uses(3), is_guess=True)


def test_a_program_may_take_the_shift_back_between_two_vices() -> None:
    """# SAFETY: In G54 arbeitet es mit der fremden Verschiebung, in G55 schon ohne sie."""
    now, second = _with(shift_x=60.0), SystemUse(2, 9, is_chosen=True, own_shift=(X,))
    (one,) = _found(now)
    assert "Alles ist um X 60 mm verschoben" in _text(one, now, None, (*IN_G54, second))
    # Rechnet er in G54 mit ihr, ist beides, wie er es kennt. In G55 mit einer eigenen, fehlt sie.
    known = Known(_with(), amounts={origin_number(2, X): 60.0, origin_number(1, X): 60.0})
    text = _text(one, now, known, (*IN_G54, second))
    assert text.startswith("Für G55 galt") and "Dieses Programm nimmt sie zurück." in text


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
    everything = Known(_with(), unclear=frozenset(numbers_of(1)[:3]))
    (all_three,) = _found(now, everything)
    assert "Ob der Nullpunkt G54 in X, Y und Z stimmt" in _text(all_three, now, everything)
    assert "Länge eines anderen Werkzeugs" in text and "verstellt" not in text
    assert "Stimmt er nicht, neu setzen und neu prüfen." in text
    # Dazu nennt er, was ein Programm in Y verstellt hat.
    now = _with(origin_x=9.0, origin_y=2.0)
    assert "G54 ist verstellt: Y um 2 mm. Das war ein Programm. Ob" in _text(one, now, known)


def test_a_shift_must_be_taken_back_before_setting_an_unclear_zero_point_again() -> None:
    """In MDI genullt, solange sie gilt, wäre er danach genauso unklar, und dieselbe Frage käme."""
    now, known = _with(shift_x=60.0), Known(_with(), unclear=frozenset({5221}))
    _, origin = _found(now, known)
    text = _text(origin, now, known)
    assert "Zuerst in MDI G92.1 eingeben, denn es gilt eine Verschiebung um X 60 mm" in text
    # Seine eigene darf bleiben, und eine in Y stört beim Nullen von X nicht.
    now = _with(shift_y=60.0)
    assert "G92.1" not in _text(_found(now, known)[1], now, known)
    now = _with(shift_x=60.0)
    known = Known(now, unclear=frozenset({5221}))
    assert "G92.1" not in _text(_found(now, known)[1], now, known)
    # Auch keine, die ein Programm schon zurückgenommen hat.
    assert "G92.1" not in _text(_found(_with(), known)[0], _with(), known)
    # Ist nichts unklar, hat ihn ein Programm verstellt. Damit hat sie nichts zu tun.
    now = _with(shift_x=60.0, origin_x=1.0)
    assert "G92.1" not in _text(_found(now)[1], now)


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
