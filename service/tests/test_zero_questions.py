"""Wonach der Startdialog fragt, was er dazu sagt, und welcher Rat hilft."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace

import pytest

from core.machine.offsets import Vector
from core.zero_history import Cause
from core.zero_points import (
    FIXED_PLACES,
    SHIFTS,
    SYSTEM,
    Act,
    Doubt,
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
from core.zero_questions import (
    Leftover,
    Scene,
    another_than_by_hand,
    explain,
    goes_without_shift,
    leftovers,
    no_start_with_shift,
    that_matter,
)

X, Y, Z = range(3)
ZERO_X = Act(1, places=frozenset({origin_number(1, X)}))


def _with(**changes: float) -> ZeroPoints:
    names = {
        "system": SYSTEM,
        "shift_x": shift_number(X),
        "shift_y": shift_number(Y),
        "shift_z": shift_number(Z),
        "suspended_x": suspended_number(X),
        "origin_x": origin_number(1, X),
        "origin_y": origin_number(1, Y),
        "origin_z": origin_number(1, Z),
        "rotation": rotation_number(1),
        "g55_rotation": rotation_number(2),
        "g55_x": origin_number(2, X),
        "g55_z": origin_number(2, Z),
        "g28_z": fixed_place_number(28, Z),
        "g30_x": fixed_place_number(30, X),
    }
    return ZeroPoints({names[name]: value for name, value in changes.items()})


def _uses(*systems: int) -> tuple[SystemUse, ...]:
    """In diesen Systemen fräst ein Programm, das sie selbst wählt."""
    return tuple(SystemUse(system, 1, is_chosen=True) for system in systems)


def _passes(system: int) -> SystemUse:
    """In diesem System fährt es nur hoch oder parkt."""
    return SystemUse(system, 1, is_chosen=True, cuts=False)


IN_G54, IN_G55 = _uses(1), _uses(2)
INHERITED = SystemUse(1, 1, is_chosen=False)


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
    is_only_question: bool = True,
) -> str:
    known = known if isinstance(known, Known) else Known(known or _with())
    return explain(one, Scene(now, known, uses, is_guess, is_only_question))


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
    assert (one.code, one.numbers, one.put_right) == (
        "wcs_changed",
        (SYSTEM,),
        _with(system=known),
    )
    assert _text(one, _with(system=now), _with(system=known)).startswith(words)


def test_after_a_choice_that_was_interrupted_either_may_be_meant() -> None:
    """# SAFETY: „G55 G0 X500“ scheitert an der Grenze, und G55 gilt trotzdem."""
    known = Known(_with(), maybe_in=frozenset({2}))
    for now, other in ((1, 2), (2, 1)):
        (one,) = _found(_with(system=now), known)
        assert (one.code, one.put_right) == ("wcs_changed", _with(system=other))
        assert _text(one, _with(system=now), known) == (
            f"Jetzt gilt G5{3 + now}, nicht G5{3 + other}. Beim Wechseln gab es eine "
            "Fehlermeldung, oder jemand hat es gestoppt."
        )
        # Dann fragt niemand noch einmal, was er zuletzt gewählt hat.
        assert _by_hand([SystemUse(now, 4, is_chosen=False)], replace(known, last_system=3)) is None
    # Vielleicht meint er dieses, und dieses gilt.
    assert _found(_with(), Known(_with(), maybe_in=frozenset({1}))) == ()


def test_only_what_makes_a_program_go_elsewhere_is_a_question() -> None:
    """Er rechnet mit G55, und die Null dort hat ein Programm verschoben. Es gilt G54."""
    known = Known(_with(system=2.0, g55_x=9.0), doubted=frozenset({origin_number(3, X)}))
    system, second, third = found = _found(_with(), known)
    assert that_matter(found, [None], [4, 5, 6]) == []
    assert that_matter(found, [3], [None, 5, 6]) == [(second, 5), (third, 6)]
    # Liegt G54 jetzt genau dort, wo G55 lag, macht nichts davon allein den Unterschied. Nach den
    # anderen zu fragen hilft nicht, in denen arbeitet es gar nicht.
    assert that_matter(found, [7, None, 5], [None] * 3) == [(system, 5)]
    # SAFETY: Whatever the reason may be, there has to be a question.
    assert that_matter(found[1:], [7], [None] * 2) == [(second, 7), (third, 7)]


def _by_hand(uses: Sequence[SystemUse], known: Known, *, is_guess: bool = False) -> str | None:
    return another_than_by_hand(uses, known, is_guess=is_guess)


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
    text = _by_hand(_uses(chosen), known)
    assert (text is not None) is asks
    if text is not None:
        assert "arbeitet in G54, von Hand gewählt oder gesetzt ist zuletzt G55" in text
    assert _by_hand((), known) is None


def test_a_program_for_both_vices_is_no_question() -> None:
    """Es beginnt in G54, und genullt hat er nur G55. Dort arbeitet es auch."""
    known = Known(ZeroPoints(), 2, frozenset({2}))
    assert _by_hand(_uses(1, 2), known) is None
    assert _by_hand(_uses(1, 3), known) is not None


def test_a_zero_point_set_in_another_system_than_the_one_that_holds() -> None:
    """# SAFETY: Er hat G55 gewählt und in MDI „G10 L20 P1“ eingegeben. Ein Programm, das selbst
    keines wählt, führe dann zum alten Nullpunkt in G55."""
    known = Known(_with(system=2.0, origin_x=5.0), 1, frozenset({1}))
    text = _by_hand([SystemUse(2, 4, is_chosen=False)], known)
    assert text is not None
    assert "arbeitet in G55, von Hand gewählt oder gesetzt ist zuletzt G54" in text
    # Gilt inzwischen ein anderes als er denkt, fragt der Dialog schon danach.
    assert _by_hand([SystemUse(3, 4, is_chosen=False)], known) is None


def test_without_a_preview_nobody_knows_which_system_a_program_chooses() -> None:
    known = Known(_with(), 2)
    text = _by_hand([SystemUse(1, 1, is_chosen=False)], known, is_guess=True)
    assert text == (
        "Wählt das Programm nicht selbst ein Koordinatensystem, arbeitet es in G54. Von Hand "
        "gewählt oder gesetzt ist zuletzt G55. Liegt der Nullpunkt für dieses Teil dort, fährt es "
        "an die falsche Stelle."
    )


@pytest.mark.parametrize("uses", [(_passes(1), *IN_G55), (*IN_G55, _passes(1))])
def test_where_a_program_only_passes_by_it_does_not_work(uses: tuple[SystemUse, ...]) -> None:
    """# SAFETY: Er arbeitet in G55, und M2 hat auf G54 zurückgestellt. Am neuen Teil drückt er X, Y
    und Z auf 0. Weil das Programm in G54 noch hochfährt oder dort parkt, fragte niemand, und es
    bohrte beim alten Nullpunkt (B-167). Setzt er danach nur G55 neu, liegt G54 noch hier."""
    text = _by_hand(uses, Known(ZeroPoints(), 1, frozenset({1})))
    assert text == (
        "Das Programm arbeitet in G55, von Hand gewählt oder gesetzt ist zuletzt G54. Liegt der "
        "Nullpunkt für dieses Teil dort, fährt es an die falsche Stelle. Ist G54 nur aus Versehen "
        "neu gesetzt, stimmt auch G54 nicht mehr."
    )
    # Hat er G54 nur gewählt, ist dort nichts verstellt.
    text = _by_hand(uses, Known(ZeroPoints(), 1))
    assert text is not None and "aus Versehen" not in text
    # Fräst es nirgends, zählt, wo es überhaupt fährt.
    assert _by_hand((_passes(1),), Known(ZeroPoints(), 1)) is None
    assert _by_hand((_passes(1),), Known(ZeroPoints(), 2)) is not None


# ---- Verschiebung --------------------------------------------------------------------------------


def test_no_program_starts_with_a_shift() -> None:
    """Er muss lesen können, was gilt, wie es weggeht und was er stattdessen tut."""
    assert no_start_with_shift(_with(shift_x=60.0, shift_z=-4.25, origin_x=5.0)) == (
        "Es gilt eine Verschiebung um X 60 mm, Z -4,25 mm (G52 oder G92), aus MDI oder von einem "
        "früheren Programm. Programme starten hier nur ohne: In MDI G92.1 eingeben und neu prüfen. "
        "Wer mit G92 genullt hat, in MDI oder mit einem Programm, oder seither mit G10 L20, nullt "
        "danach noch einmal, am besten mit den Knöpfen. Ein zweites Teil bekommt ein eigenes "
        "Koordinatensystem, etwa G55."
    )
    assert no_start_with_shift(_with(suspended_x=7.0)).startswith(
        "Eine Verschiebung um X 7 mm ist mit G92.2 nur ausgesetzt, und G92.3 im Programm holt sie "
        "zurück. Programme starten hier nur ohne: In MDI G92.1 eingeben"
    )
    assert goes_without_shift(_with(shift_y=1.5)) == (
        "Es gilt eine Verschiebung um Y 1,5 mm (G52 oder G92). Dieses Programm fährt ohne sie, und "
        "kein anderes startet mit ihr."
    )


def test_a_shift_in_force_is_no_question_of_its_own() -> None:
    """Ein Programm, das mit ihr führe, startet gar nicht. Was sonst anders ist, vergleicht die
    Prüfung ohne sie."""
    now = _with(shift_x=60.0, suspended_x=3.0, origin_x=5.0)
    assert _found(now, _with(origin_x=5.0)) == ()
    (one,) = _found(now)
    assert (one.code, one.put_right) == ("origin_changed", _with())


def _typed(*spots: tuple[int, int], shifts: Sequence[Vector] = ()) -> Known:
    """In diesen Systemen und Achsen hat er die Null nicht mehr gesehen, seit jemand diese
    Verschiebungen eingegeben hat."""
    numbers = frozenset(origin_number(*spot) for spot in spots)
    typed = {system: tuple(shifts) for system, _ in spots}
    return Known(_with(), maybe_shifted=numbers, shifts=typed)


def test_what_somebody_has_typed_lies_elsewhere_for_sure() -> None:
    """# SAFETY: So findet der Vergleich der Wege immer einen Unterschied, sobald ein Programm dort
    in dieser Achse fährt."""
    known = _typed((1, X), (2, Z))
    (one,) = _found(_with(origin_x=5.0), replace(known, points=_with(origin_x=5.0)))
    assert (one.code, one.numbers) == ("shift_changed", SHIFTS)
    assert one.put_right[origin_number(1, X)] > 1000.0 < one.put_right[origin_number(2, Z)]
    assert one.put_right[origin_number(1, Y)] == one.put_right[origin_number(2, X)] == 0.0


ALL = tuple((system, axis) for system in (1, 2) for axis in (X, Y, Z))
SECOND_PART: Vector = (60.0, 0.0, 4.0)


@pytest.mark.parametrize(
    ("known", "uses", "now", "says"),
    [
        # Er wollte ins zweite Teil, und es fährt ins erste.
        (
            _typed(*ALL, shifts=[SECOND_PART]),
            _uses(1),
            _with(),
            "In MDI oder von einem Programm ist eine Verschiebung um X 60 mm, Z 4 mm gesetzt oder "
            "zurückgenommen worden (G52 oder G92). Programme fahren hier immer ohne, dieses vom "
            "Nullpunkt G54 aus. Liegt das Teil dort nicht, ihn neu setzen und neu prüfen.",
        ),
        # „G92 Z0“ auf dem Teil, dann „G52 Z-1“: Dass beides nicht gilt, muss dastehen (B-174).
        (
            _typed(*ALL, shifts=[(0.0, 0.0, -1.0), (0.0, 0.0, 5.0)]),
            _uses(2),
            _with(),
            "In MDI oder von einem Programm ist eine Verschiebung um Z -1 mm und eine um Z 5 mm "
            "gesetzt oder zurückgenommen worden (G52 oder G92). Programme fahren hier immer ohne, "
            "dieses vom Nullpunkt G55 aus. Liegt das Teil dort nicht, G55 wählen, ihn neu setzen "
            "und neu prüfen.",
        ),
        (
            _typed(*ALL, shifts=[SECOND_PART]),
            (_passes(1), *_uses(2)),
            _with(),
            "In MDI oder von einem Programm ist eine Verschiebung um X 60 mm, Z 4 mm gesetzt oder "
            "zurückgenommen worden (G52 oder G92). Programme fahren hier immer ohne, dieses von "
            "den Nullpunkten G54 und G55 aus. In G54 fährt dieses Programm vielleicht nur, ohne zu "
            "fräsen. Deshalb kann die Frage wiederkommen. Liegt das Teil dort nicht, nacheinander "
            "G54 und G55 wählen, ihn neu setzen und neu prüfen.",
        ),
        # In G54 hat er seither gefräst.
        (
            _typed((2, X), shifts=[SECOND_PART]),
            _uses(1, 2),
            _with(system=2.0),
            "In MDI oder von einem Programm ist eine Verschiebung um X 60 mm, Z 4 mm gesetzt oder "
            "zurückgenommen worden (G52 oder G92). Programme fahren hier immer ohne, dieses vom "
            "Nullpunkt G55 aus. Liegt das Teil dort nicht, ihn neu setzen und neu prüfen.",
        ),
        # In G54 bohrt es nur in Z, und dort steht nichts mehr offen.
        (
            _typed((1, X), (2, X), shifts=[SECOND_PART]),
            (replace(IN_G54[0], axes=(Z,)), *_uses(2)),
            _with(system=2.0),
            "In MDI oder von einem Programm ist eine Verschiebung um X 60 mm, Z 4 mm gesetzt oder "
            "zurückgenommen worden (G52 oder G92). Programme fahren hier immer ohne, dieses vom "
            "Nullpunkt G55 aus. Liegt das Teil dort nicht, ihn neu setzen und neu prüfen.",
        ),
        # Was ein Unterprogramm tat, weiß niemand, und ohne Notiz erst recht nicht.
        (
            _typed(*ALL),
            _uses(1),
            _with(),
            "Vielleicht hat jemand in MDI oder ein Programm eine Verschiebung gesetzt (G52, G92 "
            "oder ein Unterprogramm mit M98), oder die Notiz dazu fehlt, etwa nach einem Update. "
            "Programme fahren hier immer ohne, dieses vom Nullpunkt G54 aus. Liegt das Teil dort "
            "nicht, ihn neu setzen und neu prüfen.",
        ),
    ],
    ids=["gone", "replaced", "passes by", "seen since", "another axis", "nobody knows"],
)
def test_what_the_dialog_says_about_a_typed_shift(
    known: Known, uses: tuple[SystemUse, ...], now: ZeroPoints, says: str
) -> None:
    """# SAFETY: Vielleicht denkt er noch an sie, für dieses Teil oder für ein anderes. Dann ist das
    hier der einzige Satz, der es ihm sagt (B-165)."""
    (one,) = _found(now, replace(known, points=now))
    assert _text(one, now, known, uses) == says


@pytest.mark.parametrize(
    ("known", "advice"),
    [
        (_typed((2, X)), "nicht, G55 wählen, ihn neu setzen, wieder G54 wählen und neu prüfen."),
        (_typed(*ALL), "nicht, nacheinander G55 und G54 wählen, ihn neu setzen und neu prüfen."),
    ],
)
def test_who_follows_the_advice_ends_where_the_program_begins(known: Known, advice: str) -> None:
    """# SAFETY: Das Programm wählt zuerst keines und fährt in dem, das beim Start gilt. Bliebe er
    danach in G55, liefe auch der Anfang dort."""
    (one,) = _found(_with(), known)
    assert _text(one, _with(), known, (INHERITED, *IN_G55)).endswith(advice)


def test_among_several_questions_every_advice_names_its_system() -> None:
    """# SAFETY: G55 gilt, und beide Nullpunkte sind fraglich. „G54 wählen, ihn neu setzen“, und
    danach „ihn neu setzen“ für G55: Da galt G54, und die Null von Teil 1 lag am zweiten (B-179)."""
    now, known = _with(system=2.0), Known(_with(system=2.0), unclear=frozenset({5221, 5241}))
    first, second = _found(now, known)
    scene = Scene(now, known, _uses(1, 2), is_only_question=False)
    assert explain(first, scene).endswith(
        "Stimmt er nicht, G54 wählen, ihn neu setzen und neu prüfen."
    )
    assert explain(second, scene).endswith(
        "Stimmt er nicht, G55 wählen, ihn neu setzen und neu prüfen."
    )
    # Auch eine Zeile in MDI gibt er erst ein, wenn das System gilt, um das es geht.
    turned = _with(rotation=15.0, system=2.0)
    (one, *_) = _found(turned, _with())[1:]
    assert explain(one, replace(scene, now=turned, known=Known(_with()))).endswith(
        "nicht, G54 wählen, in MDI G10 L2 P1 R0 eingeben (das dreht ihn zurück), X und Y neu "
        "setzen und neu prüfen."
    )
    # Ist es die einzige Frage, gilt G55 noch, wenn er sie liest.
    scene = Scene(now, replace(known, unclear=frozenset({5241})), IN_G55)
    assert explain(second, scene).endswith("Stimmt er nicht, ihn neu setzen und neu prüfen.")


def test_without_a_preview_the_dialog_names_no_system() -> None:
    (one,) = _found(_with(), _typed(*ALL, shifts=[SECOND_PART]))
    text = _text(one, _with(), _typed(*ALL, shifts=[SECOND_PART]), is_guess=True)
    assert text == (
        "In MDI oder von einem Programm ist eine Verschiebung um X 60 mm, Z 4 mm gesetzt oder "
        "zurückgenommen worden (G52 oder G92). Programme fahren hier immer ohne. Liegt das Teil "
        "nicht am Nullpunkt, ihn neu setzen."
    )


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
    # Fährt ein Programm für G55 dort nur hoch, kommt die Frage wieder, und das steht auch da.
    uses, again = (_passes(1), *IN_G55), "In G54 fährt dieses Programm vielleicht nur, ohne zu frä"
    assert again in _text(first, now, known, uses)
    assert "vielleicht" not in _text(second, now, known, uses)


def test_a_zero_point_set_while_something_was_wrong_is_unclear() -> None:
    """# SAFETY: Auch wenn dieselbe Zahl herauskommt. Der Vergleich findet dann immer einen
    Unterschied, sobald das Programm dort in dieser Achse fährt."""
    now, known = _with(origin_x=5.0), Known(_with(origin_x=5.0), unclear=frozenset({5221, 5223}))
    (one,) = _found(now, known)
    assert (one.code, one.numbers) == ("origin_changed", numbers_of(1))
    assert abs(one.put_right[origin_number(1, X)] - 5.0) > 1000.0
    assert one.put_right[origin_number(1, Y)] == 0.0
    assert _text(one, now, known) == (
        "Ob der Nullpunkt G54 in X und Z stimmt, ist unklar: Beim Nullen galt eine Verschiebung "
        "(G52, G92), eine Drehung aus einem Programm oder die Länge eines anderen Werkzeugs, es "
        "lief nicht bis zum Ende, oder die Notiz dazu fehlt, etwa nach einem Update. Stimmt er "
        "nicht, ihn neu setzen und neu "
        "prüfen."
    )
    everything = Known(_with(), unclear=frozenset(numbers_of(1)[:3]))
    (all_three,) = _found(now, everything)
    assert "Ob der Nullpunkt G54 in X, Y und Z stimmt" in _text(all_three, now, everything)
    # Dazu nennt er, was ein Programm in Y verstellt hat.
    now = _with(origin_x=9.0, origin_y=2.0)
    assert "verstellt: Y um 2 mm. Das war ein Programm oder eine Zeile" in _text(one, now, known)


@pytest.mark.parametrize(
    ("cause", "says"),
    [
        (Cause("program", "part.ngc"), "Zuletzt geändert vom Programm „part.ngc“."),
        (Cause("mdi", "G10 L2 P1 Y2"), "Zuletzt geändert mit der Zeile „G10 L2 P1 Y2“ in MDI."),
        (Cause("taken_back"), "Zuletzt geändert mit „Zurücknehmen“."),
        (Cause("button"), "Zuletzt geändert von Hand, unter „Einrichten“."),
        (Cause("unknown"), "Das war ein Programm oder eine Zeile in MDI (G10)."),
        (None, "Das war ein Programm oder eine Zeile in MDI (G10)."),
    ],
)
def test_the_dialog_says_what_has_moved_it(cause: Cause | None, says: str) -> None:
    """Wer eben selbst etwas zurückgenommen hatte, las „ein Programm oder eine Zeile in MDI“."""
    now, known = _with(origin_y=2.0), Known(_with())
    x, y, _ = numbers_of(1)[:3]
    causes = {x: Cause("mdi", "nicht hier"), **({} if cause is None else {y: cause})}
    (one,) = _found(now, known)
    text = explain(one, Scene(now, known, IN_G54, changed_by=causes))
    assert text.startswith(f"Der Nullpunkt G54 ist verstellt: Y um 2 mm. {says} Stimmt er nicht")


def test_the_dialog_names_whoever_has_moved_each_axis() -> None:
    """Ein Programm verstellte Z, und danach hat er selbst X genullt. „Zuletzt geändert von Hand“
    stand da, und er suchte den Fehler bei sich (B-308)."""
    now, known = _with(origin_y=2.0, origin_z=-4.0), Known(_with())
    x, y, z = numbers_of(1)[:3]
    program, button = Cause("program", "part.ngc"), Cause("button")
    (one,) = _found(now, known)
    for causes, says in (
        ({x: button, y: program, z: program}, "Zuletzt geändert vom Programm „part.ngc“."),
        (
            {y: button, z: program},
            "Zuletzt geändert von Hand, unter „Einrichten“, und vom Programm „part.ngc“.",
        ),
        (
            {y: button},
            "Zuletzt geändert von Hand, unter „Einrichten“, und von einem Programm oder einer "
            "Zeile in MDI (G10).",
        ),
    ):
        text = explain(one, Scene(now, known, IN_G54, changed_by=causes))
        assert f"Y um 2 mm, Z um -4 mm. {says} Stimmt er nicht" in text
    # Ist es gedreht, zählt auch, wer das war.
    now = _with(rotation=5.0)
    (one,) = _found(now, known)
    turned = {rotation_number(1): Cause("mdi", "G10 L2 P1 R5"), x: button}
    text = explain(one, Scene(now, known, IN_G54, changed_by=turned))
    assert "mit der Zeile „G10 L2 P1 R5“ in MDI" in text and "von Hand" not in text


def test_the_dialog_says_what_has_moved_a_fixed_place() -> None:
    now, known = ZeroPoints({FIXED_PLACES[28][0]: 5.0}), Known(ZeroPoints())
    (one,) = _found(now, known)
    typed = {FIXED_PLACES[28][0]: Cause("mdi", "G28.1")}
    assert "Zuletzt geändert mit der Zeile „G28.1“ in MDI." in explain(
        one, Scene(now, known, IN_G54, changed_by=typed)
    )
    generic = "Das war ein Programm oder eine Zeile in MDI (G28.1)."
    assert generic in explain(one, Scene(now, known, IN_G54))


def test_in_a_rotated_system_x_and_y_are_unclear_together() -> None:
    """Y ist unklar, und X hat er gerade selbst auf 0 gesetzt. Gedreht hängt auch die Zahl für X an
    Y. Der Dialog sagte deshalb, ein Programm habe X um 4 mm verstellt."""
    x, y, z = numbers_of(1)[:3]
    moved = _with(origin_x=-4.019, origin_y=15.0, origin_z=2.0)
    turned = moved.taking([rotation_number(1)], _with(rotation=15.0))
    # Auch wenn es nur eben gedreht war oder es jetzt erst ist.
    for before, now in ((15.0, turned), (0.0, turned), (15.0, moved)):
        known = Known(_with(rotation=before), unclear=frozenset({y}))
        (one,) = _found(now, known)
        text = _text(one, now, known)
        assert "Ob der Nullpunkt G54 in X und Y stimmt, ist unklar" in text
        assert "X um" not in text and "Y um" not in text and "ist verstellt: Z um 2 mm" in text
    # Dass X wieder liegt, wo es lag, kann dann auch niemand sagen.
    known = Known(_with(rotation=15.0), unclear=frozenset({y}), doubted=frozenset({x, z}))
    now = _with(rotation=15.0)
    (one,) = _found(now, known)
    assert "liegt in Z, wo er zuletzt" in _text(one, now, known)
    # Ohne Drehung zählt jede Achse für sich.
    now, known = _with(origin_x=9.0), Known(_with(), unclear=frozenset({y}))
    (one,) = _found(now, known)
    text = _text(one, now, known)
    assert "ist verstellt: X um 9 mm. Das war" in text and "Nullpunkt G54 in Y stimmt" in text


def test_a_rotation_must_be_taken_back_before_setting_the_zero_point_again() -> None:
    now = _with(origin_x=5.0, rotation=60.0)
    (one,) = _found(now)
    assert "X um 5 mm, gedreht um 60°." in _text(one, now)
    assert _text(one, now).endswith(
        "Stimmt er nicht, in MDI G10 L2 P1 R0 eingeben (das dreht ihn zurück), X und Y neu setzen "
        "und neu prüfen."
    )
    (alone,) = _found(now, _with(origin_x=5.0))
    assert "ist verstellt: gedreht um 60°." in _text(alone, now, _with(origin_x=5.0))
    # Kannte er ihn gedreht, gehört er dorthin. Mit R0 käme die Frage gleich noch einmal.
    known = _with(origin_x=5.0, rotation=12.5)
    assert "gedreht um 47,5°." in _text(alone, now, known)
    assert "in MDI G10 L2 P1 R12.5 eingeben (das dreht ihn zurück)" in _text(alone, now, known)


def test_what_he_has_read_or_typed_and_not_seen_is_asked_about() -> None:
    """# SAFETY: Er hat bestätigt, dass G54 um 45 mm verstellt ist, und gestoppt. Beim nächsten Mal
    kommt derselbe Satz. Räumt ein Programm es inzwischen auf, sagt ihm der Dialog auch das. Sonst
    rechnete er mit einer Stelle, die es nicht mehr gibt (B-169). Ebenso, wenn er „G91 G10 L2 P1
    X50“ getippt und LinuxCNC X damit auf dieselbe Zahl gesetzt hat (B-173)."""
    x, y, z = numbers_of(1)[:3]
    before, moved = _with(origin_x=5.0), _with(origin_x=50.0)
    known = Known(before, doubted=frozenset({x, z}))
    (one,) = _found(moved, known)
    assert (one.code, one.numbers, one.put_right) == (
        "origin_changed",
        numbers_of(1),
        before.with_elsewhere([x, z]),
    )
    assert _text(one, moved, known) == (
        "Der Nullpunkt G54 ist verstellt: X um 45 mm. Das war ein Programm oder eine Zeile in MDI "
        "(G10). Der Nullpunkt G54 liegt in Z, wo er zuletzt genullt oder gefräst wurde. Seither "
        "stand in einem Startdialog etwas anderes, oder in MDI ist eine Zeile mit G10 eingegeben "
        "worden. Stimmt er nicht, ihn neu setzen und neu prüfen."
    )
    (one,) = _found(before, known)
    assert _text(one, before, known) == (
        "Der Nullpunkt G54 liegt in X und Z, wo er zuletzt genullt oder gefräst wurde. Seither "
        "stand in einem Startdialog etwas anderes, oder in MDI ist eine Zeile mit G10 eingegeben "
        "worden. Stimmt er nicht, ihn neu setzen und neu prüfen."
    )
    # Gedreht hängen X und Y an beiden Zahlen. Ist eine anders, liegt keine Achse, wo sie lag.
    known = Known(_with(rotation=30.0), doubted=frozenset({x, y}))
    now = _with(rotation=30.0, origin_x=45.0)
    (one,) = _found(now, known)
    assert "liegt in" not in _text(one, now, known)
    # Und hat erst jetzt jemand gedreht, liegt nur Z noch, wo es lag.
    known = Known(_with(), doubted=frozenset({x, y, z}))
    (one,) = _found(_with(rotation=30.0), known)
    text = _text(one, _with(rotation=30.0), known)
    assert "ist verstellt: gedreht um 30°." in text and "liegt in Z, wo" in text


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
    # Vor dem Ende von „G28.1“ gestoppt, liegt sie noch, wo sie lag.
    known = Known(now, doubted=frozenset({fixed_place_number(28, Z)}))
    (one,) = _found(now, known)
    assert one.put_right[fixed_place_number(28, Z)] > 1000.0
    assert _text(one, now, known).startswith("Ob die Stelle stimmt, an die G28 fährt, ist unklar.")


# ---- Zwei Anlässe, nach denen er jede Stelle einmal bestätigt (ADR-0030) -------------------------


@pytest.mark.parametrize(
    ("why", "begins"),
    [
        (
            "power",
            "Der Rechner ist ausgegangen, ohne dass die Steuerung beendet war. Die letzte Änderung "
            "kann fehlen.",
        ),
        (
            "axes",
            "Im Profil ist an einer Achse geändert, wovon Maschinenkoordinaten abhängen: "
            "Verfahrweg, Referenzfahrt oder Antrieb.",
        ),
    ],
)
def test_the_question_names_what_has_happened(why: Doubt, begins: str) -> None:
    """Sonst suchte er den Fehler bei sich oder in seinem Programm."""
    now = _with(origin_x=5.0, g28_z=-1.0)
    known = Known(now).in_doubt(why)
    found = {one.numbers: one for one in _found(now, known)}
    text = _text(found[numbers_of(1)], now, known)
    assert text == (
        f"{begins} Stimmt der Nullpunkt G54 in X, Y und Z noch? Stimmt er nicht, ihn neu setzen "
        "und neu prüfen."
    )
    text = _text(found[FIXED_PLACES[28]], now, known)
    assert text.startswith(f"{begins} Stimmt die Stelle noch, an die G28 fährt? Stimmt sie nicht")


def test_only_what_he_has_not_set_since_is_in_doubt() -> None:
    """X hat er schon neu gesetzt."""
    now = _with(origin_x=5.0)
    known = Known(now).in_doubt("power").zeroing(ZERO_X, now, is_told=False)
    (one,) = (one for one in _found(now, known) if one.numbers == numbers_of(1))
    assert "Stimmt der Nullpunkt G54 in Y und Z noch?" in _text(one, now, known)


def test_what_a_program_has_moved_since_is_said_as_well() -> None:
    """Nach dem Stromausfall hat er gestartet und gestoppt, und das Programm hat Z verstellt."""
    now = _with(origin_z=-8.0)
    known = Known(ZeroPoints()).in_doubt("power")
    known = replace(known, unclear=frozenset({origin_number(1, X)}))
    (one,) = (one for one in _found(now, known) if one.numbers == numbers_of(1))
    text = _text(one, now, known)
    assert text.startswith("Der Nullpunkt G54 ist verstellt: Z um -8 mm.")
    assert "Der Rechner ist ausgegangen" in text
    assert "Stimmt der Nullpunkt G54 in X noch?" in text
