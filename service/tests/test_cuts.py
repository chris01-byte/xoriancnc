"""Liegen alle Schnitte an derselben Stelle? (:mod:`core.preview.cuts`, ADR-0032)

Was der Interpreter daraus macht, prüfen ``test_first_cut.py`` und ``test_dry_run_live.py``.
"""

from __future__ import annotations

import json
import random
import time
from array import array
from collections.abc import Sequence
from dataclasses import asdict

import pytest

from core.preview.cuts import Cuts, cuts_since

P = (10.0, 20.0)
"""Hier geht es zum ersten Schnitt hinab."""
DOWN, ACROSS = (10.0, 20.0, -3.0), (50.0, 20.0, -3.0)
SHAPE = [DOWN, ACROSS, (50.0, 60.0, -3.0), (10.0, 60.0, -3.0), DOWN]

Points = Sequence[tuple[float, float, float]]


def _cuts(points: Points) -> Cuts:
    return Cuts.of(P, array("d", [value for point in points for value in point]))


def _are_same(one: Points, other: Points) -> bool:
    here, there = _cuts(one), _cuts(other)
    assert here.are_same_as(there) == there.are_same_as(here), "In beiden Richtungen."
    return here.are_same_as(there)


def test_the_same_way_is_the_same() -> None:
    assert _are_same(SHAPE, SHAPE)
    assert _are_same([], [])
    assert not _are_same(SHAPE, [])
    assert not _are_same(SHAPE, SHAPE[:-1])
    assert not _are_same(SHAPE, [*SHAPE, SHAPE[0]])


@pytest.mark.parametrize("axis", range(3))
@pytest.mark.parametrize("nth", range(len(SHAPE)))
@pytest.mark.parametrize(("by_mm", "is_same"), [(0.02, False), (-0.02, False), (1e-7, True)])
def test_one_place_beside_is_enough(axis: int, nth: int, by_mm: float, is_same: bool) -> None:
    """# SAFETY: Auch wenn alle anderen stimmen. Nur Rundung zählt nicht."""
    if (nth, axis) == (0, 2):
        return  # Wie tief es an der ersten Stelle geht, vergleicht schon der erste Schnitt.
    other = [list(point) for point in SHAPE]
    other[nth][axis] += by_mm
    assert _are_same(SHAPE, [(x, y, z) for x, y, z in other]) is is_same


def test_what_goes_up_and_down_does_not_cancel_out() -> None:
    """# SAFETY: Die Summe allein bliebe gleich: eine Stelle 5 mm weiter, eine andere zurück."""
    x = [[*point] for point in SHAPE]
    x[1][0] += 5.0
    x[2][0] -= 5.0
    assert not _are_same(SHAPE, [(a, b, c) for a, b, c in x])
    # Und dieselben Stellen in einer anderen Reihenfolge.
    assert not _are_same(SHAPE, [SHAPE[0], SHAPE[3], SHAPE[2], SHAPE[1], SHAPE[4]])


def test_who_already_stands_there_goes_down_in_more_steps() -> None:
    """Steht das Werkzeug schon über der Stelle, geht es vielleicht zuerst im Vorschub auf die
    Sicherheitshöhe. Von woanders kam es dort schon mit der Fahrt zur Seite an."""
    first = [(10.0, 20.0, 5.0), (10.0, 20.0, 1.0)]
    for more in (first[:1], first):
        assert _are_same([*more, *SHAPE], SHAPE)
        assert _are_same([*first, *SHAPE], [*more, *SHAPE])
        # Nicht, wenn danach etwas woanders liegt, und nicht, wenn es auch zur Seite fährt.
        assert not _are_same([*more, *SHAPE], [*SHAPE[:-1], (10.0, 21.0, -3.0)])
    assert not _are_same([(11.0, 20.0, 5.0), *SHAPE], SHAPE)
    assert not _are_same([(10.0, 21.0, 5.0), *SHAPE], SHAPE)


def test_a_single_hole_is_the_same_hole() -> None:
    """Wie tief es ist, sagt schon der erste Schnitt."""
    assert _are_same([DOWN], [(10.0, 20.0, 5.0), DOWN])


def test_a_long_program_is_as_clear_as_a_short_one() -> None:
    """Eine halbe Million Stellen. Ein Hundertstel an einer davon fällt auf, und es dauert nicht."""
    dice = random.Random(1)
    points = array("d", [dice.uniform(-400.0, 400.0) for _ in range(3 * 500_000)])
    began_at = time.perf_counter()
    cuts = Cuts.of(P, points)
    assert time.perf_counter() - began_at < 3.0
    assert cuts.are_same_as(Cuts.of(P, array("d", points)))
    for nth in (0, 750_000, len(points) - 1):
        other = array("d", points)
        other[nth] += 0.02
        assert not cuts.are_same_as(Cuts.of(P, other)), nth


def test_only_moves_with_a_feed_count() -> None:
    points = array("d", [float(value) for value in range(24)])
    cuts = cuts_since(points, [(1, 3), (6, 7)], P)
    assert cuts == _cuts([(3.0, 4.0, 5.0), (6.0, 7.0, 8.0), (18.0, 19.0, 20.0)])


@pytest.mark.parametrize("n", range(6))
def test_where_it_searches_counts_as_well(n: int) -> None:
    """Auch davor, und wo eine Suche zur Seite beginnt (B-398)."""
    points = array("d", [float(value) for value in range(24)])
    searches = [1.0, 2.0, 3.0, 7.0, 2.0, 3.0]
    cuts = cuts_since(points, [(1, 3)], P, searches)
    assert cuts.are_same_as(cuts_since(points, [(1, 3)], P, searches))
    assert not cuts.are_same_as(cuts_since(points, [(1, 3)], P))
    searches[n] += 0.05
    assert not cuts.are_same_as(cuts_since(points, [(1, 3)], P, searches))


def test_nothing_is_lost_on_the_way_to_the_service() -> None:
    cuts = _cuts(SHAPE * 3)
    assert len(cuts.first) < cuts.count, "Die vielen anderen stecken nur in den Summen."
    assert Cuts.from_document(json.loads(json.dumps(asdict(cuts)))) == cuts
