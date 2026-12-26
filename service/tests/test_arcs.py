"""Bögen: Was der Bahnplaner von LinuxCNC auslässt, muss die Vorschau melden."""

from __future__ import annotations

import math
import random
from typing import Any

import pytest

from core.preview.arcs import TURN, Arc, PlannedEnd
from tests.arc_bench import LOST, ArcBench, Chain
from tests.preview_double import MM


def _wander(choose: random.Random) -> tuple[int, int, bool]:
    """Fahre eine zufällige Kette aus Bögen, bis die Maschine oder die Vorschau etwas findet.

    Liefere, wie viele Kreise dabei waren, wie viele die Maschine ausließ, und ob eine Meldung
    fehlt.
    """
    zoom = choose.choice([1.0, 1.0, MM])
    digits = choose.choice([3, 4, 5])
    turned = choose.choice([0.0, round(choose.uniform(-180.0, 180.0), 1)])
    bench = ArcBench(turned, choose.choice([17, 17, 18, 19]), zoom)
    towards = choose.choice([choose.uniform(0.0, 7.0), choose.randrange(4) * math.pi / 2])
    radius, direction, circles = 10 ** choose.uniform(-0.3, 2.0), choose.choice([1, -1]), 0
    for _ in range(choose.randint(2, 6)):
        x, y = bench.at
        i, j = (round(radius / zoom * part(towards), digits) for part in (math.cos, math.sin))
        if math.hypot(i, j) * zoom < 0.05:
            break
        full = choose.random() < 0.4
        end = bench.at if full else (round(x + 2 * i, digits), round(y + 2 * j, digits))
        as_programmed = bench.arc(end, (x + i, y + j), direction)
        circles += full
        if bench.reported or not as_programmed:
            return circles, not as_programmed, not bench.reported
        towards = math.atan2(y + j - end[1], x + i - end[0])
        towards = choose.choice([towards, towards, towards, choose.uniform(0.0, 7.0)])
        direction = choose.choice([direction, direction, direction, -direction])
        radius = choose.choice([radius, radius * 1.3, 10 ** choose.uniform(-0.3, 2.0)])
    return circles, 0, False


@pytest.mark.parametrize("seed", range(4))
def test_no_circle_gets_lost_without_a_warning(seed: int) -> None:
    """# SAFETY: Der Planer rechnet das Ende eines Halbkreises ein paar Nanometer daneben. Beginnt
    dort ein voller Kreis, fährt er manchmal nur diese Nanometer (B-92)."""
    choose = random.Random(seed)
    chains = [_wander(choose) for _ in range(1500)]

    assert sum(missed for _, _, missed in chains) == 0
    assert sum(lost for _, lost, _ in chains) > 30, "sonst beweist es nichts"


@pytest.mark.parametrize(("chain", "where"), LOST.values(), ids=LOST)
def test_a_circle_that_gets_lost_is_reported(chain: Chain, where: dict[str, Any]) -> None:
    """# SAFETY: Danach fände das nächste Werkzeug volles Material vor."""
    bench = ArcBench(**where)
    for end, center, direction in chain[:-1]:
        assert bench.arc(end, center, direction)
        assert not bench.reported

    assert not bench.arc(*chain[-1]), "das Beispiel taugt nicht"
    assert bench.reported


@pytest.mark.parametrize("turned", [0.0, 90.0, 31.7])
@pytest.mark.parametrize("towards", [0.0, 0.7, 2.0, 5.1])
def test_a_usual_bore_is_not_blocked(turned: float, towards: float) -> None:
    """Im Halbkreis an die Wand, ein voller Kreis, im Halbkreis zurück: So fräst man Bohrungen."""
    bench = ArcBench(turned)
    x, y = round(10 * math.cos(towards), 3), round(10 * math.sin(towards), 3)

    assert bench.arc((x, y), (x / 2, y / 2), 1)
    assert bench.arc((x, y), (0.0, 0.0), 1)
    assert not bench.reported
    assert bench.arc((0.0, 0.0), (x / 2, y / 2), 1)
    assert not bench.reported


@pytest.mark.parametrize("direction", [1, -1])
def test_halves_along_an_axis_end_exactly(direction: int) -> None:
    """So schreibt man Helix und Schlichtkreis von Hand. Dort kommt genau -1 heraus."""
    bench = ArcBench()
    for _turn in range(3):
        assert bench.arc((-20.0, 0.0), (-10.0, 0.0), 1)
        assert bench.arc((0.0, 0.0), (-10.0, 0.0), 1)

    assert bench.arc((0.0, 0.0), (-10.0, 0.0), direction)
    assert bench.arc((0.0, 0.0), (-10.0, 0.0), direction)
    assert not bench.reported


def test_after_very_many_circles_even_the_last_digit_counts() -> None:
    """Bei 200 mm Halbmesser lässt der Planer den 247 886. Kreis in Folge aus."""
    end = PlannedEnd()
    axes = (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 0.0)
    circle = Arc(*axes, begin=0.7, sweep=TURN, radius=200.0, growth=0.0)

    assert all(end.follow_arc(circle, 0.0) for _ in range(20_000))
    assert not all(end.follow_arc(circle, 0.0) for _ in range(200_000))


def test_a_straight_move_between_them_helps() -> None:
    bench = ArcBench()
    assert bench.arc((-5.406, -4.896), (-2.703, -2.448), 1)
    bench.line_to(-5.0, -4.0)

    assert bench.arc((-5.0, -4.0), (-3.907, -3.538), -1)
    assert not bench.reported


def test_a_move_that_linuxcnc_leaves_out_does_not_help() -> None:
    """Unter 0,0000001 mm schickt es den Weg gar nicht erst an den Planer."""
    bench = ArcBench()
    assert bench.arc((-5.406, -4.896), (-2.703, -2.448), 1)
    bench.line_to(-5.40600005, -4.896)

    assert not bench.arc((-5.40600005, -4.896), (-3.907, -3.538), -1)
    assert bench.reported


@pytest.mark.parametrize(
    ("aside", "driven"), [(0.0, True), (3e-10, True), (2e-7, False), (0.001, True)]
)
def test_a_circle_that_begins_a_trifle_off_is_not_certain(aside: float, driven: bool) -> None:
    """# SAFETY: So beginnt ein Programm nach einer MDI-Zeile, die in einem Halbkreis endete. Ohne
    Anfahrt fuhr LinuxCNC von seinem ersten vollen Kreis gar nichts."""
    axes = (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 0.0)
    nearly_nothing = Arc(*axes, begin=0.7, sweep=aside / 5 or TURN, radius=5.0, growth=0.0)

    assert PlannedEnd().follow_arc(nearly_nothing, aside) == driven


def test_a_thread_between_them_does_not_help() -> None:
    bench = ArcBench()
    assert bench.arc((-5.406, -4.896), (-2.703, -2.448), 1)
    bench.tap()

    assert not bench.arc((-5.406, -4.896), (-3.907, -3.538), -1)
    assert bench.reported


def test_two_halves_instead_of_the_circle_help() -> None:
    """Das rät der Startdialog."""
    bench = ArcBench()
    assert bench.arc((-5.406, -4.896), (-2.703, -2.448), 1)
    assert bench.arc((-2.406, -2.18), (-3.906, -3.538), -1)
    assert bench.arc((-5.406, -4.896), (-3.906, -3.538), -1)
    assert not bench.reported
