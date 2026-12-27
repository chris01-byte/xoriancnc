"""Was der Dialog über Nullpunkte sagt, die der Bediener so nicht kennt (B-75, B-124).

Ob es für ein Programm darauf ankommt, vergleicht die Vorschau, siehe ``test_comparison.py``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest

from core.zero_points import (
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


def _use(
    system: int,
    never: tuple[int, ...] = (),
    later: tuple[int, ...] = (),
    again: tuple[int, ...] = (),
    alternates: tuple[int, ...] = (),
) -> SystemUse:
    """So arbeitet ein Programm in diesem System: in den Achsen ``never`` nie mit der Verschiebung
    vom Start, in ``later`` nur zuerst mit ihr, in ``again`` nur zuerst ohne sie."""
    begins, ends = tuple(sorted((*never, *again))), tuple(sorted((*never, *later)))
    return SystemUse(system, 1, True, begins, ends, alternates, leaves_without=ends)


def _uses(*systems: int) -> tuple[SystemUse, ...]:
    """In diesen Systemen arbeitet ein Programm immer mit der Verschiebung vom Start."""
    return tuple(map(_use, systems))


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
    assert (one.code, one.numbers, one.put_right) == (
        "wcs_changed",
        (SYSTEM,),
        _with(system=known),
    )
    assert _text(one, _with(system=now), _with(system=known)).startswith(words)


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
    known = Known(_with(), 2, frozenset({2}))
    text = _by_hand([SystemUse(1, 1, is_chosen=False)], known, is_guess=True)
    assert text == (
        "Wählt das Programm nicht selbst ein Koordinatensystem, arbeitet es in G54. Von Hand "
        "gewählt oder gesetzt ist zuletzt G55. Liegt der Nullpunkt für dieses Teil dort, fährt es "
        "an die falsche Stelle."
    )


# ---- Verschiebung --------------------------------------------------------------------------------


Spots = Mapping[tuple[int, int], float]


@dataclass(frozen=True)
class Case:
    """Was gilt, was der Bediener kennt und was das Programm tut."""

    now: ZeroPoints
    says: str
    seen: Spots = field(default_factory=dict)
    """Mit diesen Verschiebungen hat er ein System und eine Achse zuletzt gesehen."""
    typed: Spots = field(default_factory=dict)
    """Und das hat er seither eingegeben. Was hier fehlt, blieb dabei, wie er es gesehen hat."""
    in_force: ZeroPoints | None = None
    """Von dieser Verschiebung weiß er, dass sie gilt, ``None``: von der, die wirklich gilt."""
    unclear: tuple[tuple[int, int], ...] = ()
    uses: tuple[SystemUse, ...] = IN_G54
    is_guess: bool = False

    @property
    def known(self) -> Known:
        def by_number(spots: Spots) -> dict[int, float]:
            return {origin_number(system, axis): shift for (system, axis), shift in spots.items()}

        return Known(
            self.now if self.in_force is None else self.in_force,
            shifts=by_number(self.seen),
            typed={system: (self._typed_in(system),) for system in range(1, 10)},
            unclear_shift=frozenset(origin_number(*spot) for spot in self.unclear),
        )

    def _typed_in(self, system: int) -> tuple[float, float, float]:
        both = {**self.seen, **self.typed}
        x, y, z = (both.get((system, axis), 0.0) for axis in ALL)
        return x, y, z


ALL = (X, Y, Z)
ANEW = "in MDI G92.1 eingeben, den Nullpunkt neu setzen und neu prüfen."
ANEW_IN_G55 = "in MDI G92.1 eingeben, G55 wählen, den Nullpunkt neu setzen und neu prüfen."
BY_A_PROGRAM = "hat ein Programm stehen lassen, nach einem „Stopp“ oder an seinem Ende."
CASES = {
    "left behind": Case(
        _with(shift_x=60.0, shift_z=-8.5),
        "Alles ist um X 60 mm, Z -8,5 mm verschoben (G52 oder G92). Das "
        f"{BY_A_PROGRAM} Soll das nicht gelten, in MDI G92.1 eingeben und neu prüfen.",
        in_force=_with(),
    ),
    "left behind, taken back halfway": Case(
        _with(shift_x=60.0),
        "Alles ist um X 60 mm verschoben (G52 oder G92). Das hat ein Programm stehen lassen, nach"
        " einem „Stopp“ oder an seinem Ende. Dieses Programm nimmt das zurück. Der Nullpunkt G54 "
        "liegt dadurch zuerst woanders: X um 60 mm. Soll das nicht gelten, in MDI G92.1 eingeben "
        "und neu prüfen.",
        in_force=_with(),
        uses=(_use(1, later=ALL),),
    ),
    "typed": Case(
        _with(shift_x=60.0),
        "Alles ist um X 60 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Soll das nicht"
        " gelten, in MDI G92.1 eingeben und neu prüfen.",
        typed={(1, X): 60.0, (2, X): 60.0},
        uses=_uses(1, 2),
    ),
    # Es fährt ins erste Teil, und er wollte ins zweite (B-160).
    "typed, taken back by the program": Case(
        _with(shift_x=60.0, shift_z=4.0),
        "Alles ist um X 60 mm, Z 4 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Dieses"
        f" Programm nimmt das zurück. Stimmt das nicht, {ANEW}",
        typed={(1, X): 60.0, (1, Z): 4.0},
        uses=(_use(1, never=ALL),),
    ),
    "typed, partly from a program": Case(
        _with(shift_x=60.0, shift_z=4.0),
        "Alles ist um X 60 mm, Z 4 mm verschoben (G52 oder G92). Z 4 mm davon hat ein Programm "
        "stehen lassen, nach einem „Stopp“ oder an seinem Ende. Eingegeben oder bestätigt war "
        "auch eine Verschiebung um X 60 mm (G52 oder G92). Ein Programm oder jemand in MDI hat "
        "sie geändert oder zurückgenommen. Soll sie gelten, in MDI G21 G52 X60 Z0 eingeben und "
        "neu prüfen. Soll keine gelten, in MDI G92.1 eingeben und neu prüfen.",
        typed={(1, X): 60.0},
        in_force=_with(shift_x=60.0),
    ),
    "seen, gone": Case(
        _with(),
        "Für G54 galt zuletzt eine Verschiebung um X 60 mm, Z 4 mm (G52 oder G92). Ein Programm "
        "oder jemand in MDI hat sie zurückgenommen. Der Nullpunkt liegt dadurch woanders: X um "
        "-60 mm, Z um -4 mm. Soll sie wieder gelten, in MDI G21 G52 X60 Z4 eingeben und neu prüfen."
        " Stimmt der Nullpunkt ohne sie nicht, ihn neu setzen und neu prüfen.",
        seen={(1, X): 60.0, (1, Z): 4.0},
        typed={(1, X): 0.0, (1, Z): 0.0},
    ),
    "seen in two systems, gone": Case(
        _with(g55_rotation=90.0),
        "Für G54 galt zuletzt eine Verschiebung um X 60 mm (G52 oder G92). Ein Programm oder jemand"
        " in MDI hat sie zurückgenommen. Der Nullpunkt liegt dadurch woanders: X um -60 mm. Für G55"
        # Gedreht zeigt X nach Y: Der Satz nennt, wohin sich die Null an der Maschine verschiebt.
        " galt zuletzt eine um X 5 mm. Der Nullpunkt liegt dadurch woanders: Y um -5 mm. Stimmt das"
        " nicht, nacheinander G54 und G55 wählen, den Nullpunkt neu setzen und neu prüfen.",
        seen={(1, X): 60.0, (2, X): 5.0},
        uses=_uses(1, 2, 3),
    ),
    "seen, taken back by the program": Case(
        _with(shift_x=60.0),
        "Für G54 galt zuletzt eine Verschiebung um X 60 mm (G52 oder G92). Dieses Programm nimmt "
        "sie zurück. Der Nullpunkt liegt dadurch woanders: X um -60 mm. Stimmt das nicht, "
        f"{ANEW}",
        seen={(1, X): 60.0},
        uses=(_use(1, never=ALL),),
    ),
    # Zuerst fährt es richtig, und erst das zweite Teil liegt woanders.
    "seen, taken back halfway": Case(
        _with(shift_x=60.0),
        "Für G54 galt zuletzt eine Verschiebung um X 60 mm (G52 oder G92). Dieses Programm nimmt "
        "sie zurück. Der Nullpunkt liegt dadurch zuletzt woanders: X um -60 mm. Stimmt das nicht,"
        " in MDI G92.1 eingeben, den Nullpunkt neu setzen und neu prüfen.",
        seen={(1, X): 60.0},
        uses=(_use(1, later=ALL),),
    ),
    # Z nimmt es erst zurück, wenn es schon einmal damit gefahren ist (B-160).
    "seen, taken back one after the other": Case(
        _with(shift_x=60.0, shift_z=4.0),
        "Für G54 galt zuletzt eine Verschiebung um X 60 mm, Z 4 mm (G52 oder G92). Dieses "
        "Programm nimmt sie zurück. Der Nullpunkt liegt dadurch woanders: zuerst X um -60 mm, "
        "dann X um -60 mm, Z um -4 mm. Stimmt das nicht, in MDI G92.1 eingeben, den Nullpunkt neu"
        " setzen und neu prüfen.",
        seen={(1, X): 60.0, (1, Z): 4.0},
        uses=(_use(1, never=(X, Y), later=(Z,)),),
    ),
    "seen, partly taken back": Case(
        _with(shift_x=60.0, shift_z=4.0),
        "Für G54 galt zuletzt eine Verschiebung um X 60 mm, Z 4 mm (G52 oder G92). Dieses Programm "
        "nimmt X 60 mm davon zurück. Der Nullpunkt liegt dadurch woanders: X um -60 mm. Stimmt das "
        f"nicht, {ANEW}",
        seen={(1, X): 60.0, (1, Z): 4.0},
        uses=(_use(1, never=(X,)),),
    ),
    # „G92.2“, bis die Vorrichtung geschafft ist, und dann „G92.3“ (B-160).
    "seen, taken back only for a while": Case(
        _with(shift_x=60.0),
        "Für G54 galt zuletzt eine Verschiebung um X 60 mm (G52 oder G92). Dieses Programm nimmt "
        "sie zeitweise zurück. Der Nullpunkt liegt dadurch zuerst woanders: X um -60 mm. Stimmt das"
        f" nicht, {ANEW}",
        seen={(1, X): 60.0},
        uses=(_use(1, again=ALL),),
    ),
    "typed, brought back after a while": Case(
        _with(shift_x=60.0),
        "Alles ist um X 60 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Dieses "
        "Programm nimmt das zeitweise zurück. Der Nullpunkt G54 liegt dadurch zuletzt woanders: X"
        " um 60 mm. Soll das nicht gelten, in MDI G92.1 eingeben und neu prüfen.",
        typed={(1, X): 60.0},
        uses=(_use(1, again=ALL),),
    ),
    # Zuerst und zuletzt gilt sie. Dass es dazwischen ohne sie fährt, muss trotzdem da stehen.
    "typed, taken back only for a while": Case(
        _with(shift_x=60.0, shift_z=4.0),
        "Alles ist um X 60 mm, Z 4 mm verschoben (G52 oder G92), in jedem Koordinatensystem. "
        "Dieses Programm nimmt das zeitweise zurück. Der Nullpunkt G54 liegt dadurch zeitweise "
        "woanders: X um 60 mm, Z um 4 mm. Soll das nicht gelten, in MDI G92.1 eingeben und neu "
        "prüfen.",
        typed={(1, X): 60.0, (1, Z): 4.0},
        uses=(_use(1, alternates=ALL),),
    ),
    "typed, one axis taken back for good and one for a while": Case(
        _with(shift_x=60.0, shift_z=4.0),
        "Alles ist um X 60 mm, Z 4 mm verschoben (G52 oder G92), in jedem Koordinatensystem. "
        "Dieses Programm nimmt X 60 mm davon zurück und Z 4 mm davon zeitweise zurück. Der "
        "Nullpunkt G54 liegt dadurch zeitweise woanders: Z um 4 mm. Soll das nicht gelten, in MDI"
        " G92.1 eingeben und neu prüfen. Stimmt beides nicht, in MDI G92.1 eingeben, den "
        "Nullpunkt neu setzen und neu prüfen.",
        typed={(1, X): 60.0, (1, Z): 4.0},
        uses=(_use(1, never=(X,), alternates=(Z,)),),
    ),
    "seen, taken back for the second system": Case(
        _with(shift_x=60.0),
        "Für G55 galt zuletzt eine Verschiebung um X 60 mm (G52 oder G92). Dieses Programm nimmt "
        "sie in G55 zurück. Der Nullpunkt liegt dadurch woanders: X um -60 mm. Stimmt das nicht, "
        "in MDI G92.1 eingeben, G55 wählen, den Nullpunkt neu setzen und neu prüfen.",
        seen={(1, X): 60.0, (2, X): 60.0},
        uses=(_use(1), _use(2, never=(X,))),
    ),
    "seen, another one typed": Case(
        _with(shift_x=30.0),
        "Für G54 galt zuletzt eine Verschiebung um X 60 mm (G52 oder G92). Jetzt gilt X 30 mm. Der "
        "Nullpunkt liegt dadurch woanders: X um -30 mm. Soll sie wieder gelten, in MDI G21 G52 X60 "
        "eingeben und neu prüfen. Stimmt der Nullpunkt ohne sie nicht, in MDI G92.1 eingeben, ihn "
        "neu setzen und neu prüfen.",
        seen={(1, X): 60.0},
        typed={(1, X): 30.0},
    ),
    # Die Zeile stellt auch zurück, was er nicht kennt.
    "seen, another one from a program": Case(
        _with(shift_x=60.0, shift_z=-0.5),
        "Für G54 galt zuletzt eine Verschiebung um X 60 mm (G52 oder G92). Jetzt gilt X 60 mm, Z "
        f"-0,5 mm. Z -0,5 mm davon {BY_A_PROGRAM} Der Nullpunkt liegt dadurch woanders: Z um -0,5 "
        "mm. Soll sie wieder gelten, in MDI G21 G52 X60 Z0 eingeben und neu prüfen. Stimmt der "
        "Nullpunkt ohne sie nicht, in MDI G92.1 eingeben, ihn neu setzen und neu prüfen.",
        seen={(1, X): 60.0},
        in_force=_with(shift_x=60.0),
    ),
    "seen, another one typed, taken back by the program": Case(
        _with(shift_x=60.0),
        "Alles ist um X 60 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Dieses "
        "Programm nimmt das zurück. Für G54 galt davor eine um X 30 mm. Der Nullpunkt liegt dadurch"
        f" woanders: X um -30 mm. Stimmt das nicht, {ANEW}",
        seen={(1, X): 30.0},
        typed={(1, X): 60.0},
        uses=(_use(1, never=ALL),),
    ),
    "seen, first another one and then none": Case(
        _with(shift_x=50.0),
        "Alles ist um X 50 mm verschoben (G52 oder G92). Das hat ein Programm stehen lassen, nach"
        " einem „Stopp“ oder an seinem Ende. Dieses Programm nimmt das zurück. Für G54 galt davor"
        " eine um X 30 mm. Der Nullpunkt liegt dadurch woanders: zuerst X um 20 mm, dann X um -30"
        " mm. Soll sie wieder gelten, in MDI G21 G52 X30 eingeben und neu prüfen. Stimmt der "
        "Nullpunkt ohne sie nicht, in MDI G92.1 eingeben, ihn neu setzen und neu prüfen.",
        seen={(1, X): 30.0},
        in_force=_with(shift_x=30.0),
        uses=(_use(1, later=ALL),),
    ),
    # Nur für eines der beiden ist das neu, und das nennt der Satz beim Namen (B-154).
    "seen in one system, not in the other": Case(
        _with(shift_x=60.0),
        "Alles ist um X 60 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Der "
        "Nullpunkt G55 liegt dadurch woanders: X um 60 mm. Stimmt das nicht, G55 wählen, den "
        "Nullpunkt neu setzen und neu prüfen.",
        seen={(1, X): 60.0},
        uses=_uses(1, 2),
    ),
    "typed, gone": Case(
        _with(),
        "Eingegeben oder bestätigt war eine Verschiebung um X 60 mm (G52 oder G92). Ein Programm "
        "oder jemand in MDI hat sie zurückgenommen. Soll sie gelten, in MDI G21 G52 X60 eingeben "
        "und neu prüfen.",
        typed={(1, X): 60.0},
        in_force=_with(shift_x=60.0),
    ),
    # Die Zeile lässt stehen, was er in Z schon kennt, und nimmt zurück, was fremd ist.
    "typed, gone, and more in the other axes": Case(
        _with(shift_y=-0.5, shift_z=4.0),
        "Alles ist um Y -0,5 mm, Z 4 mm verschoben (G52 oder G92). Y -0,5 mm davon hat ein "
        "Programm stehen lassen, nach einem „Stopp“ oder an seinem Ende. Eingegeben oder "
        "bestätigt war auch eine Verschiebung um X 60 mm, Z 4 mm (G52 oder G92). Ein Programm "
        "oder jemand in MDI hat sie geändert oder zurückgenommen. Für G54 galt davor eine um Z 4 "
        "mm. Der Nullpunkt liegt dadurch woanders: Y um -0,5 mm. Soll die um X 60 mm, Z 4 mm "
        "gelten, in MDI G21 G52 X60 Y0 Z4 eingeben und neu prüfen. Soll die um Z 4 mm gelten, in "
        "MDI G21 G52 Y0 Z4 eingeben und neu prüfen. Stimmt keine davon, in MDI G92.1 eingeben, "
        "den Nullpunkt neu setzen und neu prüfen.",
        seen={(1, Z): 4.0},
        typed={(1, X): 60.0},
        in_force=_with(shift_x=60.0, shift_z=4.0),
    ),
    "typed, gone, and one that he has seen still holds": Case(
        _with(shift_z=4.0),
        "Alles ist um Z 4 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Eingegeben "
        "oder bestätigt war auch eine Verschiebung um X 60 mm, Z 4 mm (G52 oder G92). Ein "
        "Programm oder jemand in MDI hat sie geändert oder zurückgenommen. Soll sie gelten, in "
        "MDI G21 G52 X60 Z4 eingeben und neu prüfen.",
        seen={(1, Z): 4.0},
        typed={(1, X): 60.0},
        in_force=_with(shift_x=60.0, shift_z=4.0),
    ),
    # Das Programm nähme sie wieder zurück.
    "typed, gone, and this program takes it back as well": Case(
        _with(),
        "Eingegeben oder bestätigt war eine Verschiebung um X 60 mm (G52 oder G92). Ein Programm "
        "oder jemand in MDI hat sie zurückgenommen. Stimmt das nicht, den Nullpunkt neu setzen "
        "und neu prüfen.",
        typed={(1, X): 60.0},
        in_force=_with(shift_x=60.0),
        uses=(_use(1, never=ALL),),
    ),
    # Zuletzt eingegeben ist nicht, was er zuletzt gesehen hat (B-160).
    "seen, another one typed, gone": Case(
        _with(),
        "Eingegeben oder bestätigt war eine Verschiebung um X 60 mm (G52 oder G92). Ein Programm "
        "oder jemand in MDI hat sie zurückgenommen. Für G54 galt davor eine um X 30 mm. Der "
        "Nullpunkt liegt dadurch woanders: X um -30 mm. Soll die um X 60 mm gelten, in MDI G21 "
        "G52 X60 eingeben und neu prüfen. Soll die um X 30 mm gelten, in MDI G21 G52 X30 eingeben"
        " und neu prüfen. Stimmt keine davon, den Nullpunkt neu setzen und neu prüfen.",
        seen={(1, X): 30.0},
        typed={(1, X): 60.0},
        in_force=_with(shift_x=60.0),
    ),
    "taken back by hand, and the same left behind again": Case(
        _with(shift_x=60.0),
        "Alles ist um X 60 mm verschoben (G52 oder G92). Das hat ein Programm stehen lassen, nach"
        " einem „Stopp“ oder an seinem Ende. Soll das nicht gelten, in MDI G92.1 eingeben und neu"
        " prüfen.",
        seen={(1, X): 60.0},
        typed={(1, X): 0.0},
        in_force=_with(),
    ),
    # Dazwischen fährt es doch mit ihr, mit „G92.2“, „G92.3“ und „G92.1“.
    "typed, only for a while with it": Case(
        _with(shift_x=60.0),
        "Alles ist um X 60 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Dieses "
        "Programm nimmt das zurück. Der Nullpunkt G54 liegt dadurch zeitweise woanders: X um 60 "
        "mm. Soll das nicht gelten, in MDI G92.1 eingeben und neu prüfen.",
        typed={(1, X): 60.0},
        uses=(_use(1, never=ALL, alternates=ALL),),
    ),
    "seen, sometimes another one and sometimes none": Case(
        _with(shift_x=60.0),
        "Alles ist um X 60 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Dieses "
        "Programm nimmt das zeitweise zurück. Für G54 galt davor eine um X 20 mm. Der Nullpunkt "
        "liegt dadurch woanders: teils X um 40 mm, teils X um -20 mm. Soll sie wieder gelten, in "
        "MDI G21 G52 X20 eingeben und neu prüfen. Stimmt der Nullpunkt ohne sie nicht, in MDI "
        "G92.1 eingeben, ihn neu setzen und neu prüfen.",
        seen={(1, X): 20.0},
        typed={(1, X): 60.0},
        uses=(_use(1, alternates=ALL),),
    ),
    # Es räumt am Ende auf und fährt noch zur Seite. Beim zweiten Teil gilt sie nicht mehr (B-162).
    "seen, gone, and taken back at the end": Case(
        _with(),
        "Für G54 galt zuletzt eine Verschiebung um X 60 mm, Y 30 mm, Z 4 mm (G52 oder G92). Ein "
        "Programm oder jemand in MDI hat sie zurückgenommen. Der Nullpunkt liegt dadurch "
        "woanders: X um -60 mm, Y um -30 mm, Z um -4 mm. Soll sie wieder gelten, in MDI G21 G52 "
        "X60 Y30 Z4 eingeben und neu prüfen. Stimmt der Nullpunkt ohne sie nicht, ihn neu setzen "
        "und neu prüfen.",
        seen={(1, X): 60.0, (1, Y): 30.0, (1, Z): 4.0},
        uses=(SystemUse(1, 1, True, ends_without=ALL, axes=(X, Z)),),
    ),
    # Ein Programm für beide Schraubstöcke, das sie dazwischen selbst zurücknimmt.
    "seen in one system, gone, and the other needs none": Case(
        _with(),
        "Für G54 galt zuletzt eine Verschiebung um X 60 mm (G52 oder G92). Ein Programm oder "
        "jemand in MDI hat sie zurückgenommen. Der Nullpunkt liegt dadurch woanders: X um -60 mm."
        " Soll sie wieder gelten, in MDI G21 G52 X60 eingeben und neu prüfen. Stimmt der "
        "Nullpunkt ohne sie nicht, ihn neu setzen und neu prüfen.",
        seen={(1, X): 60.0},
        uses=(_use(1), _use(2, never=ALL)),
    ),
    # Er hat für jedes System eine andere eingegeben, und dann „G92.1“ (B-161).
    # Z gilt woanders schon als bestätigt. Mit einem G52 ist G54 hier nicht geholfen.
    "typed, with it in one system and without it in the other": Case(
        _with(shift_x=60.0, shift_z=-7.0),
        "Alles ist um X 60 mm, Z -7 mm verschoben (G52 oder G92), in jedem Koordinatensystem. "
        "Dieses Programm nimmt das in G54 zurück. Der Nullpunkt G56 liegt dadurch woanders: X um "
        "60 mm, Z um -7 mm. Soll das nicht gelten, in MDI G92.1 eingeben und neu prüfen. Stimmt "
        "beides nicht, in MDI G92.1 eingeben, nacheinander G56 und G54 wählen, den Nullpunkt neu "
        "setzen und neu prüfen.",
        typed={(1, X): 60.0, (3, X): 60.0},
        uses=(_use(3), _use(1, never=ALL)),
    ),
    "typed, taken back at the end": Case(
        _with(shift_x=60.0, shift_z=4.0),
        "Alles ist um X 60 mm, Z 4 mm verschoben (G52 oder G92), in jedem Koordinatensystem. "
        "Dieses Programm nimmt das am Ende zurück. Soll das nicht gelten, in MDI G92.1 eingeben "
        "und neu prüfen.",
        typed={(1, X): 60.0, (1, Z): 4.0},
        uses=(SystemUse(1, 1, True, leaves_without=ALL),),
    ),
    # Danach fährt es nur noch in X. Aber auch in Z gilt sie nicht mehr.
    "typed, taken back before the last move": Case(
        _with(shift_x=60.0, shift_z=4.0),
        "Alles ist um X 60 mm, Z 4 mm verschoben (G52 oder G92), in jedem Koordinatensystem. "
        "Dieses Programm nimmt das zurück. Der Nullpunkt G54 liegt dadurch woanders: zuerst X um "
        "60 mm, Z um 4 mm, dann Z um 4 mm. Soll das nicht gelten, in MDI G92.1 eingeben und neu "
        "prüfen.",
        typed={(1, X): 60.0, (1, Z): 4.0},
        uses=(SystemUse(1, 1, True, ends_without=(X,), leaves_without=ALL),),
    ),
    "typed in two systems, both gone": Case(
        _with(),
        "Eingegeben oder bestätigt war eine Verschiebung (G52 oder G92), für G54 um X 60 mm, Z 4 "
        "mm, für G55 um X -20 mm. Ein Programm oder jemand in MDI hat sie zurückgenommen. Stimmt "
        "das nicht, nacheinander G54 und G55 wählen, den Nullpunkt neu setzen und neu prüfen.",
        typed={(1, X): 60.0, (1, Z): 4.0, (2, X): -20.0},
        uses=_uses(1, 2, 3),
    ),
    "typed for one system, gone, and seen in the other": Case(
        _with(shift_x=60.0),
        "Alles ist um X 60 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Der "
        "Nullpunkt G55 liegt dadurch woanders: X um 60 mm. Stimmt das nicht, G55 wählen, den "
        "Nullpunkt neu setzen und neu prüfen.",
        seen={(1, X): 60.0},
        typed={(2, X): -20.0},
        uses=_uses(1, 2),
    ),
    "typed none, but the one he has seen holds": Case(
        _with(shift_x=60.0),
        "Alles ist um X 60 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Soll das "
        "nicht gelten, in MDI G92.1 eingeben und neu prüfen.",
        seen={(1, X): 60.0},
        typed={(1, X): 0.0},
    ),
    "seen, another one typed, and then again the first": Case(
        _with(shift_x=60.0),
        "Alles ist um X 60 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Eingegeben "
        "oder bestätigt war auch eine Verschiebung um X 30 mm (G52 oder G92). Ein Programm oder "
        "jemand in MDI hat sie geändert oder zurückgenommen. Soll sie gelten, in MDI G21 G52 X30 "
        "eingeben und neu prüfen.",
        seen={(1, X): 60.0},
        typed={(1, X): 30.0},
    ),
    "cut off": Case(
        _with(shift_x=60.0),
        "Ob für G54 und G55 eine Verschiebung gelten soll (G52 oder G92), ist unklar: Eine Zeile "
        "dazu in MDI lief nicht bis zum Ende, ihre Antwort ging verloren, sie hat mit # "
        "gerechnet, es waren zu viele verschiedene nacheinander, oder die Notiz dazu fehlt, etwa "
        "nach einem Update. Jetzt gilt X 60 mm. Dieses Programm nimmt sie zurück. Stimmt das "
        "nicht, in MDI G92.1 eingeben, nacheinander G54 und G55 wählen, den Nullpunkt neu setzen "
        "und neu prüfen.",
        unclear=((1, X), (2, X)),
        uses=(_use(1, never=(X,)), _use(2, never=(X,))),
    ),
    # Ist nur eine Achse unklar, sagt der Satz trotzdem, was in den anderen woanders liegt.
    "cut off, and another axis has moved": Case(
        _with(),
        "Ob für G54 eine Verschiebung gelten soll (G52 oder G92), ist unklar: Eine Zeile dazu in "
        "MDI lief nicht bis zum Ende, ihre Antwort ging verloren, sie hat mit # gerechnet, es "
        "waren zu viele verschiedene nacheinander, oder die Notiz dazu fehlt, etwa nach einem "
        "Update. Jetzt gilt keine. Für G54 galt davor eine um Z 4 mm. Der Nullpunkt liegt dadurch"
        " woanders: Z um -4 mm. Stimmt das nicht, in MDI G92.1 oder das richtige G52 eingeben und"
        " neu prüfen.",
        seen={(1, X): 9.0, (1, Z): 4.0},
        unclear=((1, X),),
    ),
    # Seine letzte Zeile dazu ist abgebrochen, vielleicht erst nachdem sie gewirkt hat. Dann war es
    # kein Programm.
    "typed, and the next line cut off": Case(
        _with(),
        "Ob für G54 eine Verschiebung gelten soll (G52 oder G92), ist unklar: Eine Zeile dazu in "
        "MDI lief nicht bis zum Ende, ihre Antwort ging verloren, sie hat mit # gerechnet, es "
        "waren zu viele verschiedene nacheinander, oder die Notiz dazu fehlt, etwa nach einem "
        "Update. Jetzt gilt keine. Stimmt das nicht, in MDI G92.1 oder das richtige G52 eingeben "
        "und neu prüfen.",
        typed={(1, X): 60.0},
        in_force=_with(shift_x=60.0),
        unclear=((1, X),),
    ),
    # Unklar ist es nur für G54, in Y. In X gilt die Verschiebung für beide.
    "cut off for one system, and the other has moved as well": Case(
        _with(shift_x=60.0),
        "Ob für G54 eine Verschiebung gelten soll (G52 oder G92), ist unklar: Eine Zeile dazu in "
        "MDI lief nicht bis zum Ende, ihre Antwort ging verloren, sie hat mit # gerechnet, es "
        "waren zu viele verschiedene nacheinander, oder die Notiz dazu fehlt, etwa nach einem "
        "Update. Jetzt gilt X 60 mm. Der Nullpunkt G54 liegt dadurch woanders: X um 60 mm. Der "
        "Nullpunkt G56 liegt dadurch woanders: X um 60 mm. Stimmt das nicht, in MDI G92.1 oder "
        "das richtige G52 eingeben und neu prüfen.",
        typed={(1, X): 60.0, (3, X): 60.0},
        unclear=((1, Y),),
        uses=_uses(1, 3),
    ),
    # Gedreht hängen X und Y aneinander. Ist eine davon unklar, ist es auch die andere.
    # In G55 nimmt das Programm jede zurück. Welche in G54 gelten soll, weiß niemand.
    "cut off, and this program takes it back for the other system": Case(
        _with(shift_x=60.0),
        "Ob für G54 eine Verschiebung gelten soll (G52 oder G92), ist unklar: Eine Zeile dazu in "
        "MDI lief nicht bis zum Ende, ihre Antwort ging verloren, sie hat mit # gerechnet, es "
        "waren zu viele verschiedene nacheinander, oder die Notiz dazu fehlt, etwa nach einem "
        "Update. Jetzt gilt X 60 mm. Dieses Programm nimmt sie in G55 zurück. Für G54 galt davor "
        "eine um Z 4 mm. Der Nullpunkt liegt dadurch woanders: Z um -4 mm. Stimmt das nicht, in "
        "MDI G92.1 eingeben, den Nullpunkt neu setzen und neu prüfen.",
        seen={(1, Z): 4.0},
        unclear=((1, X),),
        uses=(_use(1), _use(2, never=ALL)),
    ),
    "cut off, nothing holds, and the other system needs none": Case(
        _with(),
        "Ob für G54 eine Verschiebung gelten soll (G52 oder G92), ist unklar: Eine Zeile dazu in "
        "MDI lief nicht bis zum Ende, ihre Antwort ging verloren, sie hat mit # gerechnet, es "
        "waren zu viele verschiedene nacheinander, oder die Notiz dazu fehlt, etwa nach einem "
        "Update. Jetzt gilt keine. Stimmt das nicht, den Nullpunkt neu setzen und neu prüfen.",
        unclear=((1, X),),
        uses=(_use(1), _use(2, never=ALL)),
    ),
    "cut off in a rotated system": Case(
        _with(rotation=90.0),
        "Ob für G54 eine Verschiebung gelten soll (G52 oder G92), ist unklar: Eine Zeile dazu in "
        "MDI lief nicht bis zum Ende, ihre Antwort ging verloren, sie hat mit # gerechnet, es "
        "waren zu viele verschiedene nacheinander, oder die Notiz dazu fehlt, etwa nach einem "
        "Update. Jetzt gilt keine. Für G54 galt davor eine um Z 4 mm. Der Nullpunkt liegt dadurch"
        " woanders: Z um -4 mm. Stimmt das nicht, in MDI G92.1 oder das richtige G52 eingeben und"
        " neu prüfen.",
        seen={(1, X): 9.0, (1, Z): 4.0},
        unclear=((1, Y),),
    ),
    # Ohne Vorschau ist offen, wo das Programm arbeitet. Dann nennt er alle, um die es geht.
    "no preview": Case(
        _with(shift_x=60.0),
        "Alles ist um X 60 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Ob dieses "
        "Programm das zurücknimmt, ist ohne Vorschau nicht zu sehen. Soll das nicht gelten, in "
        "MDI G92.1 eingeben und neu prüfen.",
        seen={(2, X): 60.0},
        is_guess=True,
    ),
    "no preview, seen in another system, gone": Case(
        _with(),
        "Eingegeben oder bestätigt war eine Verschiebung (G52 oder G92), für G55 um X 60 mm. Ein "
        "Programm oder jemand in MDI hat sie zurückgenommen. Soll sie gelten, in MDI G21 G52 X60 "
        "eingeben und neu prüfen.",
        seen={(2, X): 60.0},
        is_guess=True,
    ),
    "no preview, another one than seen": Case(
        _with(shift_x=30.0),
        "Alles ist um X 30 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Ob dieses "
        "Programm das zurücknimmt, ist ohne Vorschau nicht zu sehen. Eingegeben oder bestätigt "
        "war auch eine Verschiebung (G52 oder G92), für G54 um X 60 mm. Ein Programm oder jemand "
        "in MDI hat sie geändert oder zurückgenommen. Soll sie gelten, in MDI G21 G52 X60 "
        "eingeben und neu prüfen. Soll keine gelten, in MDI G92.1 eingeben und neu prüfen.",
        seen={(1, X): 60.0},
        typed={(1, X): 30.0},
        is_guess=True,
    ),
    # Nannte der Satz hier alle neun Systeme, riet er auch, in allen neu zu nullen (B-163).
    "no preview, typed for every system": Case(
        _with(),
        "Eingegeben oder bestätigt war eine Verschiebung um X 60 mm (G52 oder G92). Ein Programm "
        "oder jemand in MDI hat sie zurückgenommen. Soll sie gelten, in MDI G21 G52 X60 eingeben "
        "und neu prüfen.",
        seen={(1, X): 60.0},
        typed={(system, X): 60.0 for system in range(2, 10)},
        is_guess=True,
    ),
    "no preview, one for each system": Case(
        _with(),
        "Eingegeben oder bestätigt war eine Verschiebung (G52 oder G92), für G54 um X 60 mm, für "
        "G55 um X -20 mm. Ein Programm oder jemand in MDI hat sie zurückgenommen. Soll die um X "
        "60 mm gelten, in MDI G21 G52 X60 eingeben und neu prüfen. Soll die um X -20 mm gelten, "
        "in MDI G21 G52 X-20 eingeben und neu prüfen.",
        seen={(1, X): 60.0, (2, X): -20.0},
        is_guess=True,
    ),
    "no preview, too many to name a line for each": Case(
        _with(shift_y=1.0),
        "Alles ist um Y 1 mm verschoben (G52 oder G92), in jedem Koordinatensystem. Ob dieses "
        "Programm das zurücknimmt, ist ohne Vorschau nicht zu sehen. Eingegeben oder bestätigt "
        "war auch eine Verschiebung (G52 oder G92), für G54 um X 10 mm, für G55 um X 20 mm, für "
        "G56 um X 30 mm, für G57 um X 40 mm. Ein Programm oder jemand in MDI hat sie geändert "
        "oder zurückgenommen. Soll eine davon gelten, sie in MDI mit G52 eingeben und neu prüfen."
        " Soll keine gelten, in MDI G92.1 eingeben und neu prüfen.",
        seen={(system, X): 10.0 * system for system in range(1, 5)},
        is_guess=True,
    ),
    "no preview, cut off": Case(
        _with(shift_x=60.0),
        "Ob eine Verschiebung gelten soll (G52 oder G92), ist unklar: Eine Zeile dazu in MDI lief"
        " nicht bis zum Ende, ihre Antwort ging verloren, sie hat mit # gerechnet, es waren zu "
        "viele verschiedene nacheinander, oder die Notiz dazu fehlt, etwa nach einem Update. "
        "Jetzt gilt X 60 mm. Ob dieses Programm sie zurücknimmt, ist ohne Vorschau nicht zu "
        "sehen. Eingegeben oder bestätigt war auch eine Verschiebung (G52 oder G92), für G54 um X"
        " 20 mm. Ein Programm oder jemand in MDI hat sie geändert oder zurückgenommen. Stimmt das"
        " nicht, in MDI G92.1 oder das richtige G52 eingeben und neu prüfen.",
        seen={(1, X): 20.0},
        unclear=((2, X),),
        is_guess=True,
    ),
    # Hier macht erst etwas anderes zusammen mit ihr den Unterschied.
    "only in a system the program does not use": Case(
        _with(),
        "Eingegeben oder bestätigt war eine Verschiebung (G52 oder G92), für G55 um X 60 mm. Ein "
        "Programm oder jemand in MDI hat sie zurückgenommen. Soll sie gelten, in MDI G21 G52 X60 "
        "eingeben und neu prüfen.",
        seen={(2, X): 60.0},
    ),
}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES)
def test_what_the_dialog_says_about_a_shift(case: Case) -> None:
    """# SAFETY: Wer das bestätigt, kennt danach in jedem dieser Systeme, wo die Null liegt, und
    niemand fragt noch einmal. Was hier fehlt, erfährt er nie."""
    one = next(one for one in _found(case.now, case.known) if one.numbers == SHIFTS)
    assert one.code == "shift_changed"
    text = _text(one, case.now, case.known, case.uses, is_guess=case.is_guess)
    assert text == case.says


def test_a_shift_is_compared_with_the_one_he_has_seen_unless_he_has_typed_another() -> None:
    """# SAFETY: An welche von beiden er denkt, weiß niemand (B-159). Beim Vergleich der Wege liegt
    die Null dann sicher woanders, und so fragt jemand."""
    known = Case(_with(), "", seen={(1, X): 60.0, (3, X): 5.0}, typed={(3, X): 0.0}).known
    now = _with(origin_x=1.0, shift_x=30.0)
    (put_right,) = (one.put_right for one in _found(now, known) if one.numbers == SHIFTS)
    assert put_right.zero_of(1) == (61.0, 0.0, 0.0)
    assert put_right.zero_of(2) == (0.0, 0.0, 0.0)
    assert abs(put_right.zero_of(3)[X]) > 1000.0
    # Ebenso, wo unklar ist, ob eine gelten soll.
    known = Case(_with(), "", seen={(1, X): 60.0}, unclear=((2, X),)).known
    (put_right,) = (one.put_right for one in _found(_with(), known))
    assert put_right.zero_of(1) == (60.0, 0.0, 0.0)
    assert abs(put_right.zero_of(2)[X]) > 1000.0


@pytest.mark.parametrize(
    "known", [{"seen": {(1, X): 9.0}}, {"typed": {(1, X): 9.0}}, {"unclear": ((1, X),)}]
)
def test_nothing_in_force_may_be_a_question_as_well(known: dict[str, Any]) -> None:
    (one,) = _found(_with(), Case(_with(), "", **known).known)
    assert one.numbers == SHIFTS


def test_a_shift_that_comes_back() -> None:
    now = _with(suspended_x=60.0)
    (one,) = _found(now)
    assert (one.code, one.put_right) == ("shift_changed", ZeroPoints())
    assert _text(one, now) == (
        "Das Programm holt mit G92.3 eine Verschiebung zurück, die mit G92.2 ausgesetzt ist: X 60 "
        "mm. Soll sie nicht gelten, in MDI G92.1 eingeben und neu prüfen."
    )


@pytest.mark.parametrize(
    ("seen", "in_g54", "in_g55", "helps"),
    [
        ({(1, X): 60.0, (2, X): 60.0}, {}, {}, True),
        ({(1, X): 60.0, (2, X): 5.0}, {}, {}, False),
        ({(1, X): 60.0}, {}, {}, False),
        # In G55 nimmt das Programm sie selbst zurück, und dort soll auch keine gelten (B-162).
        ({(1, X): 60.0}, {}, {"never": ALL}, True),
        ({(1, X): 60.0, (2, X): 60.0}, {}, {"never": (X,)}, False),
        ({(1, X): 60.0, (2, X): 60.0}, {}, {"never": (Y,)}, True),
        # Nimmt es sie erst zurück, wenn das Teil fertig ist, hilft sie doch.
        ({(1, X): 60.0, (2, X): 60.0}, {"later": ALL}, {"again": (X,)}, True),
    ],
    ids=[
        *("the same in both", "another one", "none in the other", "taken back for the other"),
        *("taken back", "another axis", "taken back in the end"),
    ],
)
def test_to_type_it_again_helps_only_if_it_is_right_everywhere(
    seen: Spots,
    in_g54: dict[str, tuple[int, ...]],
    in_g55: dict[str, tuple[int, ...]],
    helps: bool,
) -> None:
    """LinuxCNC kennt nur eine für alle Systeme. Der Rat für G54 verschöbe sonst das Teil in
    G55."""
    known = Case(_with(), "", seen=seen).known
    (one,) = _found(_with(), known)
    both = (_use(1, **in_g54), _use(2, **in_g55))
    assert ("G21 G52 X60 ein" in _text(one, _with(), known, both)) is helps


def test_an_axis_the_program_does_not_use_decides_nothing() -> None:
    """Es fährt nur X, und nur in Z sind beide Verschiebungen verschieden."""
    seen = {(1, X): 60.0, (1, Z): 4.0, (2, X): 60.0}
    known = Case(_with(), "", seen=seen).known
    (one,) = _found(_with(), known)
    uses = tuple(SystemUse(system, 1, is_chosen=True, axes=(X,)) for system in (1, 2))
    text = _text(one, _with(), known, uses)
    assert re.findall(r"G21 G52 (.*?) ein", text) == ["X60 Z4"]
    assert "Soll die um X 60 mm, Z 4 mm gelten" in text


@pytest.mark.parametrize(
    ("active", "uses", "seen", "advice"),
    [
        (1, IN_G54, {(1, X): 60.0}, "nicht, den Nullpunkt neu setzen und"),
        (2, IN_G54, {(1, X): 60.0}, "nicht, G54 wählen, den Nullpunkt neu setzen und"),
        (1, IN_G55, {(2, X): 60.0}, "nicht, G55 wählen, den Nullpunkt neu setzen und"),
        # Es beginnt in dem, das gilt. Danach muss wieder dieses gelten.
        (
            1,
            (INHERITED, *IN_G55),
            {(2, X): 60.0},
            "nicht, G55 wählen, den Nullpunkt neu setzen, wieder G54 wählen und",
        ),
        (
            1,
            (INHERITED, *IN_G55),
            {(1, X): 60.0, (2, X): 5.0},
            "nicht, nacheinander G55 und G54 wählen, den Nullpunkt neu setzen und",
        ),
        (
            2,
            _uses(1, 2),
            {(1, X): 60.0, (2, X): 5.0},
            "nicht, nacheinander G54 und G55 wählen, den Nullpunkt neu setzen und",
        ),
    ],
)
def test_the_advice_names_the_system_to_choose_first(
    active: int, uses: tuple[SystemUse, ...], seen: Spots, advice: str
) -> None:
    """# SAFETY: Nach jedem Programm gilt G54, und die Knöpfe setzen nur den Nullpunkt, der gerade
    gilt. Wer dem Rat zu G55 folgte, überschrieb den für G54, und der für G55 blieb falsch."""
    now = _with(system=active)
    known = Case(now, "", seen=seen, uses=uses).known
    (one,) = _found(now, known)
    # Mit der alten Verschiebung stimmte es auch wieder, wenn sie in allen gleich ist.
    assert advice in _text(one, now, known, uses).replace("ihn neu", "den Nullpunkt neu")


def test_the_same_goes_for_a_zero_point_that_a_program_has_moved() -> None:
    now = _with(g55_x=5.0, g55_rotation=30.0)
    (one,) = _found(now)
    assert "R0 zurück. Danach G55 wählen, X und Y neu setzen und neu prüfen." in _text(
        one, now, None, IN_G55
    )
    now = _with(g55_x=5.0)
    (one,) = _found(now)
    text = _text(one, now, None, (INHERITED, *IN_G55))
    assert text.endswith(
        "Stimmt er nicht, G55 wählen, ihn neu setzen, wieder G54 wählen und neu prüfen."
    )


def test_the_line_he_is_told_to_type() -> None:
    """LinuxCNC rechnet mit mehr Stellen, als ein Satz nennt. Minus null gibt es auch nicht."""
    known = Case(_with(), "", seen={(1, X): 17.33333, (1, Y): -120.0, (1, Z): -0.0004}).known
    now = _with(shift_z=-2.0)
    (one,) = _found(now, known)
    assert "G21 G52 X17.333 Y-120 Z0 ein" in _text(one, now, known)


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
    own = Known(_with(origin_x=5.0, shift_x=60.0), shifts={origin_number(1, X): 60.0})
    _, origin = _found(now, own)
    assert origin.put_right == _with(origin_x=5.0, shift_x=60.0)
    assert "ist verstellt: Y um 7 mm. Das war" in _text(origin, now, own)


def test_a_zero_point_set_while_something_was_wrong_is_unclear() -> None:
    """# SAFETY: Auch wenn dieselbe Zahl herauskommt. Der Vergleich findet dann immer einen
    Unterschied, sobald das Programm dort in dieser Achse fährt."""
    now, known = _with(origin_x=5.0), Known(_with(origin_x=5.0), unclear=frozenset({5221, 5223}))
    (one,) = _found(now, known)
    assert (one.code, one.numbers) == ("origin_changed", numbers_of(1))
    assert abs(one.put_right[origin_number(1, X)] - 5.0) > 1000.0
    assert one.put_right[origin_number(1, Y)] == 0.0
    assert _text(one, now, known) == (
        "Ob der Nullpunkt G54 in X und Z stimmt, ist unklar: Beim Setzen oder Drehen galt noch "
        "eine Verschiebung, eine Drehung oder die Länge eines anderen Werkzeugs, ein Programm "
        "hatte ihn schon verstellt, die Zeile in MDI hat mit # gerechnet oder lief nicht bis zum "
        "Ende, oder die Notiz dazu fehlt, etwa nach einem Update. Stimmt er nicht, ihn neu setzen "
        "und neu prüfen."
    )
    everything = Known(_with(), unclear=frozenset(numbers_of(1)[:3]))
    (all_three,) = _found(now, everything)
    assert "Ob der Nullpunkt G54 in X, Y und Z stimmt" in _text(all_three, now, everything)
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
