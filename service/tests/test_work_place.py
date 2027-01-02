"""Fährt ein Programm in ein anderes Teil? (B-130, B-292, B-297, B-306)

Alle Fälle laufen auf der nachgebildeten Werkbank. In G54 steht dort ein hohes Teil bis -90, in G55
ein flaches bis -130 und in G56 dahinter noch ein flaches. Alle Höhen sind die der Spitze. Mit T5,
50 mm lang, steht sie ganz oben auf -50.
"""

from __future__ import annotations

import json
import math
import random
import re
from collections.abc import Iterable, Sequence
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import pytest

from core.machine.offsets import Offsets
from core.preview.whereabouts import _MOST_LEGS, _MOST_SITES, _Patch, _Site
from core.tool_data import ToolData
from core.work_place import (
    MOST_AREAS,
    MOST_PLACES,
    MOST_WAYS,
    Area,
    DrivenWay,
    Leg,
    Program,
    WorkPlace,
    WorkPlaces,
    gathered,
    is_same_zero,
    zero_in,
)
from tests.bench import TOOLS, Bench, Block

HIGH = Offsets(1, origin=(60.0, 60.0, -90.0))
FLAT = Offsets(2, origin=(200.0, 60.0, -130.0))
BEHIND = Offsets(3, origin=(340.0, 60.0, -130.0))
BLOCKS = {
    "high": Block((60.0, 120.0), (60.0, 110.0), -90.0),
    "flat": Block((200.0, 260.0), (60.0, 110.0), -130.0),
    "behind": Block((340.0, 400.0), (60.0, 110.0), -130.0),
}
MILLS = "G1 Z-1 F600\nG1 X40\nG1 Y30\nG0 Z5\n"
DOWN_FIRST = f"G43\nG0 Z5\nG0 X5 Y5\n{MILLS}"
"""So schreiben es viele von Hand und auch manche CAM-Programme."""
OVER_FIRST = f"G43\nG53 G0 Z0\nG0 X5 Y5\nG0 Z5\n{MILLS}"
"""Und so rät es das Wiki."""
PARKS = "G53 G0 Z0\nG53 G0 X0 Y80\n"
ONE_HOLE = "G43\nG0 Z5\nG0 X30 Y25\nG1 Z-2 F600\nG0 Z5\n"


def _raised(text: str, by_mm: float) -> str:
    """Dasselbe Programm mit einem Nullpunkt, der so viel tiefer liegt."""
    return "\n".join(
        line if "G53" in line else re.sub(r"Z(-?[\d.]+)", lambda z: f"Z{float(z[1]) + by_mm}", line)
        for line in text.split("\n")
    )


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path, dict(BLOCKS))


def _names(places: Iterable[WorkPlace | None]) -> set[str | None]:
    """Nenne die Programme, die dort gefräst haben."""
    return {None if one is None or one.program is None else one.program.name for one in places}


def _ran(bench: Bench, text: str = DOWN_FIRST, end: str = "") -> None:
    """An diesem Teil in G54 hat eben ein Programm gefräst."""
    assert not bench.run(text + end, HIGH, "high", name="high.ngc").asks


# ---- Ein flaches neben einem hohen Teil ----------------------------------------------------------


@pytest.mark.parametrize("end", ["", "G53 G0 Z0\n", "G0 Z50\nG0 X0 Y0\n"])
def test_a_flat_part_beside_a_high_one(bench: Bench, end: str) -> None:
    """# SAFETY: Das erste endet über dem hohen Teil, vielleicht sogar ganz oben. Das zweite beginnt
    mit „G0 Z5“ und führe dort 35 mm tief hinein, auch wenn Z ganz oben steht."""
    _ran(bench, end=end)
    for text in (DOWN_FIRST, f"T7 M6\n{DOWN_FIRST}"):
        look = bench.look(text, FLAT, "flat")
        assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    (first, *_) = bench.look(DOWN_FIRST, FLAT, "flat").work.meetings
    assert (first.leg.line, first.is_early, first.is_own) == (2, True, False)
    assert first.deeper_mm == pytest.approx(40.0)
    assert first.place is not None and first.place.program is not None
    assert first.place.program.name == "high.ngc"
    # Wer zuerst ganz oben über sein Teil fährt, wird nie gefragt.
    look = bench.look(OVER_FIRST, FLAT, "flat")
    assert not look.asks and not look.hits
    # Er folgt dem Rat, und die Frage kommt nicht noch einmal, auch nicht beim nächsten Stück.
    bench.go_over(FLAT)
    for _ in range(3):
        look = bench.run(DOWN_FIRST, FLAT, "flat", name="flat.ngc")
        assert not look.asks and not look.hits
    # Vom flachen zum hohen kommt es gar nicht so tief.
    assert not bench.run(DOWN_FIRST, HIGH, "high", name="high.ngc").asks
    # Und wieder zurück: Das hohe steht noch da.
    assert bench.look(DOWN_FIRST, FLAT, "flat").asks


def test_parked_it_still_has_to_pass_the_high_one(bench: Bench) -> None:
    """# SAFETY: Beide Programme parken am Ende. Nach dem ersten Stück fragte niemand mehr, und das
    zweite fuhr quer durch das hohe Teil (B-306)."""
    _ran(bench, end=PARKS)
    assert bench.look(DOWN_FIRST + PARKS, FLAT, "flat").asks
    bench.go_over(FLAT)
    assert not bench.run(DOWN_FIRST + PARKS, FLAT, "flat", name="flat.ngc").asks
    look = bench.look(DOWN_FIRST + PARKS, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_the_next_morning_it_passes_the_high_one(bench: Bench) -> None:
    """# SAFETY: Abends lief das flache zuletzt. Nach der Referenzfahrt steht das Werkzeug in der
    Ecke, und davor steht das hohe (B-306)."""
    bench.blocks["high"] = Block((20.0, 80.0), (10.0, 60.0), -90.0)
    corner = replace(HIGH, origin=(20.0, 10.0, -90.0))
    bench.run(DOWN_FIRST, corner, "high", name="high.ngc")
    bench.go_over(FLAT)
    bench.run(DOWN_FIRST, FLAT, "flat", name="flat.ngc")
    bench.axes = (0.0, 0.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_a_high_one_between_two_flat_ones(bench: Bench) -> None:
    """# SAFETY: Zuletzt war das Werkzeug an einem flachen, und das nächste ist auch flach. Das hohe
    steht dazwischen (B-306)."""
    bench.blocks["flat"], bench.blocks["high"] = (
        Block((60.0, 120.0), (60.0, 110.0), -130.0),
        Block((200.0, 260.0), (60.0, 110.0), -90.0),
    )
    left = replace(FLAT, origin=(60.0, 60.0, -130.0))
    bench.run(DOWN_FIRST, replace(HIGH, origin=(200.0, 60.0, -90.0)), "high", name="high.ngc")
    bench.go_over(left)
    assert not bench.run(DOWN_FIRST, left, "flat", name="flat.ngc").asks
    look = bench.look(DOWN_FIRST, BEHIND, "behind")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    # Auch ein einziges Programm für beide flachen kommt daran vorbei. Dann hilft es nicht, woanders
    # zu beginnen.
    both = f"{DOWN_FIRST}G0 X285 Y5\nG1 Z-1\nG1 X320\nG0 Z5\n"
    look = bench.look(both, left, "flat", "behind")
    assert look.hits == {"high": pytest.approx(35.0)}
    assert [(one.leg.line, one.is_early) for one in look.work.meetings] == [(8, False)]


@pytest.mark.parametrize(
    "way_there",
    [
        "G53 G0 X90 Y85\nG0 Z5\nG0 X5 Y5\n",
        "G0 X5 Y5\nG53 G0 X90 Y85\nG0 Z5\nG0 X5 Y5\n",
        "G53 G0 X0 Y80\nT7 M6\nG43\nG0 Z5\nG0 X5 Y5\n",
        "G53 G0 X0 Y80\nT7 M6\nG43\nG0 X5 Y5 Z5\n",
        "G28 X0 Y0\nG0 Z5\nG0 X5 Y25\n",
        "G0 X0\nG0 Z5\nG0 Y5\n",
        "G91 G0 Z-70\nG90\nG0 X5 Y5\nG0 Z5\n",
        "G1 Z5 F2000\nG1 X5 Y5\n",
    ],
)
def test_there_are_many_ways_into_the_high_one(bench: Bench, way_there: str) -> None:
    """# SAFETY: Der Platz zum Wechseln ist nicht das eigene Teil, nur X zu nennen genügt nicht, und
    mit G91 zählt es von dort, wo das Werkzeug steht. Es zählt, wo es wirklich entlangfährt."""
    x, y = {"G28 X": (20.0, 0.0), "G0 X0": (200.0, 160.0)}.get(way_there[:5], (60.0, 60.0))
    bench.blocks["high"] = Block((x, x + 60.0), (y, y + 50.0), -90.0)
    bench.run(DOWN_FIRST, replace(HIGH, origin=(x, y, -90.0)), "high", name="high.ngc")
    bench.go(z=0.0)
    look = bench.look(f"G43\n{way_there}{MILLS}", FLAT, "flat")
    assert look.hits and look.asks


@pytest.mark.parametrize(
    "way_back", ["G30\n", "G53 G0 X0 Y80 Z0\n", "G0 X-140 Y0 Z60\n", "G0 X-200\nG53 G0 Z0\n"]
)
def test_the_way_back_counts_as_well(bench: Bench, way_back: str) -> None:
    """# SAFETY: Schräg nach oben zählt nicht nur, wo es endet, sondern auch, wo es beginnt."""
    bench.blocks["high"] = Block((60.0, 120.0), (40.0, 110.0), -70.0)
    bench.run(DOWN_FIRST, replace(HIGH, origin=(60.0, 40.0, -70.0)), "high", name="high.ngc")
    look = bench.look(OVER_FIRST + way_back, FLAT, "flat")
    assert look.hits and look.asks
    assert all(not meeting.is_early for meeting in look.work.meetings)


def test_straight_up_there_is_nothing(bench: Bench) -> None:
    """Es steckt schon im hohen Teil. Heraus kommt es nur nach oben."""
    _ran(bench)
    bench.touch(80.0, 65.0, -120.0)
    assert not bench.look("G43\nG53 G0 Z0\nG0 X5 Y5\nG0 Z5\n", FLAT).asks


def test_both_zero_points_on_the_table(bench: Bench) -> None:
    """# SAFETY: Ein Teil ist 60 mm hoch, das andere 20 mm. Die Nullpunkte liegen gleich hoch, mit
    zwei Systemen oder sogar mit nur einem."""
    above = "G43\nG0 Z{0}\nG0 X{2} Y5\nG1 Z{1} F600\nG1 X{3}\nG0 Z{0}\n"
    table = {name: replace(HIGH, origin=(60.0, 60.0, -150.0)) for name in ("high", "flat")}
    for flat, x in ((replace(FLAT, origin=(200.0, 60.0, -150.0)), 5), (table["flat"], 145)):
        bench.places = WorkPlaces(is_complete=True)
        bench.run(above.format(65, 58, 5, 40), table["high"], "high", name="high.ngc")
        look = bench.look(above.format(25, 18, x, x + 35), flat, "flat")
        assert look.asks and look.hits == {"high": pytest.approx(35.0)}
        bench.go(z=0.0)
        bench.go(flat.origin[0] + x, 65.0)
        assert not bench.run(above.format(25, 18, x, x + 35), flat, "flat", name="flat").asks
        assert not bench.look(above.format(65, 58, 5, 40), table["high"], "high").asks


# ---- Wo niemand fragen soll ----------------------------------------------------------------------


def test_two_vices_are_never_quite_the_same_height(bench: Bench) -> None:
    """Bei jedem Start zu fragen, hieße, dass bald niemand mehr liest."""
    _ran(bench)
    for lower_mm, asks in ((0.0, False), (0.05, False), (0.4, False), (0.6, True), (3.0, True)):
        beside = replace(FLAT, origin=(200.0, 60.0, -90.0 - lower_mm))
        assert bench.look(DOWN_FIRST, beside).asks is asks, lower_mm


@pytest.mark.parametrize("end", ["", "G0 Z50\nG0 X0 Y0\n", PARKS, "G49\nG53 G0 Z0\n", "G30\n"])
@pytest.mark.parametrize("start", [DOWN_FIRST, OVER_FIRST, f"G43\nG0 X5 Y5\nG0 Z5\n{MILLS}"])
def test_two_equal_parts_in_turn(bench: Bench, start: str, end: str) -> None:
    """Zwei gleich hohe Schraubstöcke, immer abwechselnd. Dass eines zum Umspannen hochfährt, heißt
    nicht, dass sein Teil so hoch ist (B-307)."""
    del bench.blocks["high"]
    for _ in range(3):
        for offsets, name in ((FLAT, "flat"), (BEHIND, "behind")):
            look = bench.run(start + end, offsets, name, name=name)
            assert not look.asks and not look.hits


def test_both_parts_in_one_program(bench: Bench) -> None:
    text = f"{DOWN_FIRST}G52 X140\nG0 X5 Y5\n{MILLS}G52 X0\nG0 Z50\nG0 X0 Y0\n"
    for _ in range(3):
        assert not bench.run(text, FLAT, "flat", "behind").asks
    assert [place.zero[0] for place in bench.places.known] == [200.0, 340.0]


def test_two_sides_in_one_vice(bench: Bench) -> None:
    """Die zweite Seite liegt 5 mm tiefer, und das Werkzeug fährt auch nicht so hoch darüber."""
    higher = DOWN_FIRST.replace("Z5", "Z15")
    second = replace(FLAT, origin=(60.0, 60.0, -95.0))
    for _ in range(2):
        bench.blocks["high"] = BLOCKS["high"]
        assert not bench.run(higher, HIGH, "high", name="first").asks
        bench.blocks["high"] = replace(BLOCKS["high"], top_mm=-95.0)
        assert not bench.run(DOWN_FIRST, second, "high", name="second").asks


def test_a_new_part_at_the_same_spot_takes_its_place(bench: Bench) -> None:
    """Im Schraubstock lag das hohe, jetzt liegt dort eines, das 15 mm flacher ist, mit eigenem
    Nullpunkt. Auch von schräg daneben ist nach dem alten nicht zu fragen."""
    _ran(bench)
    bench.blocks["high"] = replace(bench.blocks["high"], top_mm=-105.0)
    lower = Offsets(2, origin=(62.0, 60.0, -105.0))
    bench.go(140.0, 80.0, 0.0)
    assert not bench.run(DOWN_FIRST, lower, "high", name="lower.ngc").asks
    assert _names(bench.places.known) == {"lower.ngc"}


def test_beside_the_new_cut_only_a_touched_corner_is_left(bench: Bench) -> None:
    """Am alten Teil ist genullt und gefräst. Am neuen, 3 mm flacheren, fräst jetzt ein anderes
    Programm an derselben Stelle, nur nicht über der berührten Ecke. Die steht nicht mehr da."""
    bench.touch(203.0, 63.0, -130.0)
    bench.zero(FLAT)
    bench.go(z=0.0)
    bench.run(DOWN_FIRST, FLAT, "flat", name="old.ngc")
    bench.go_over(FLAT)
    bench.blocks["flat"] = Block((200.0, 260.0), (60.0, 110.0), -133.0)
    look = bench.look(OVER_FIRST, replace(FLAT, system=3, origin=(200.0, 60.0, -133.0)), "flat")
    assert not look.asks and not look.hits


def test_what_was_only_started_has_replaced_nothing(bench: Bench) -> None:
    """# SAFETY: Er glaubt, er habe das flachere aufgespannt, und stoppt gleich wieder. Das hohe
    steht noch da."""
    _ran(bench)
    look = bench.look(DOWN_FIRST, Offsets(2, origin=(62.0, 60.0, -105.0)), "high")
    bench.drive(look, "lower.ngc", stops_after=1)
    assert _names(bench.places.known) == {"high.ngc", "lower.ngc"}


def test_half_a_part_is_not_the_whole(bench: Bench) -> None:
    """# SAFETY: An dem hohen ist links und weit rechts gefräst. Das neue liegt nur links."""
    ends = f"{DOWN_FIRST}G0 X140 Y5\nG1 Z-1\nG1 X180\nG1 Y30\nG0 Z5\n"
    bench.blocks["high"] = Block((60.0, 260.0), (60.0, 110.0), -90.0)
    bench.run(ends, HIGH, "high", name="high.ngc")
    bench.go_over(HIGH)
    bench.run(DOWN_FIRST, Offsets(2, origin=(62.0, 60.0, -90.0)), "high", name="left.ngc")
    assert _names(bench.places.known) == {"high.ngc", "left.ngc"}


BOTH = f"{DOWN_FIRST}G0 X145 Y5\nG1 Z-1\nG1 X180\nG1 Y30\nG0 Z5\n"
"""Fräst an zwei Schraubstöcken, beide vom Nullpunkt des linken aus."""


def test_one_of_two_vices_is_not_both(bench: Bench) -> None:
    """# SAFETY: Ein Programm hat an zwei gleich hohen Teilen gefräst. Rechts liegt jetzt ein
    flacheres mit eigenem Nullpunkt, links steht das hohe noch. Auch nach vielen Stücken rechts
    fährt das Werkzeug daran nicht still hinein, weder vor dem Fräsen noch danach."""
    bench.blocks["flat"] = replace(BLOCKS["flat"], top_mm=-90.0)
    bench.run(BOTH, HIGH, "high", "flat", name="both.ngc")
    bench.blocks["flat"] = BLOCKS["flat"]
    for _ in range(3):
        bench.go_over(FLAT)
        assert not bench.run(DOWN_FIRST, FLAT, "flat", name="flat.ngc").asks
        for x in (0.0, 90.0):
            bench.go(x, 80.0, 0.0)
            look = bench.look(DOWN_FIRST, FLAT, "flat")
            assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    bench.go_over(FLAT)
    look = bench.look(f"{DOWN_FIRST}G0 X-195 Y20\n", FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    assert [(one.leg.line, one.is_early) for one in look.work.meetings] == [(8, False)]
    # Wie hoch es rechts jetzt ist, zeigt nur noch das flache.
    bench.go(220.0, 80.0, 0.0)
    assert not bench.look(DOWN_FIRST, BEHIND, "behind").asks


def test_from_another_zero_point_only_the_other_of_two_is_left(bench: Bench) -> None:
    """Links steht jetzt ein flacheres, mit eigenem Nullpunkt an seiner rechten Ecke. Vom alten
    Programm steht nur noch das rechte, und das reicht nicht bis zum Nullpunkt links."""
    bench.blocks = {
        "left": Block((60.0, 120.0), (60.0, 110.0), -90.0),
        "right": Block((260.0, 320.0), (60.0, 110.0), -90.0),
    }
    both = f"{OVER_FIRST}G0 X205 Y5\n{MILLS.replace('X40', 'X240')}G53 G0 Z0\n"
    assert not bench.run(both, HIGH, "left", "right", name="both.ngc").asks
    bench.blocks["left"] = Block((60.0, 120.0), (60.0, 110.0), -130.0)
    left = replace(FLAT, origin=(120.0, 60.0, -130.0))
    mills = "G1 Z-1 F600\nG1 X-20\nG1 Y30\nG0 Z5\nG53 G0 Z0\n"
    bench.run(f"G43\nG53 G0 Z0\nG0 X-55 Y5\nG0 Z5\n{mills}", left, "left", name="flat.ngc")
    bench.go(70.0, 65.0, 0.0)
    look = bench.look(f"G43\nG0 Z5\nG0 X-55 Y5\n{mills.replace('-20', '-25')}", left, "left")
    assert not look.asks and not look.hits


def test_while_it_mills_at_one_of_two_the_other_still_stands(bench: Bench) -> None:
    """# SAFETY: Beide sind in einem Programm gefräst. Jetzt fräst es am flachen aus dem Teil heraus
    und fährt so tief, wie es eben schnitt, im Eilgang weiter, in das hohe hinein."""
    there = "G0 X145 Y5\nG0 Z-35\nG1 Z-41\nG1 X180\nG1 Y30\nG53 G0 Z0\n"
    bench.run(f"{DOWN_FIRST}{there}", HIGH, "high", "flat", name="both.ngc")
    out = OVER_FIRST.replace("Y30\n", "Y30\nG1 X-6\nG0 X-90\n")
    look = bench.look(out, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(41.0)}
    assert look.lines == [9]


def test_zeroing_at_one_of_two_vices_says_nothing_of_the_other(bench: Bench) -> None:
    """# SAFETY: Ein Programm hat an zwei gleich hohen Teilen gefräst. Links kommt ein flacheres
    hinein, und er nullt daran. Wie hoch das rechte ist, ändert das nicht. Auch dann nicht, wenn das
    Programm von diesem Nullpunkt aus nur am rechten gefräst hatte."""
    only_right = "G43\nG53 G0 Z0\nF600\n" + BOTH.removeprefix(DOWN_FIRST)
    for text, own in ((BOTH, ("high", "right")), (only_right, ("right",))):
        bench.blocks = {**BLOCKS, "right": replace(BLOCKS["flat"], top_mm=-90.0)}
        del bench.blocks["flat"]
        bench.places = WorkPlaces(is_complete=True)
        bench.go_over(HIGH)
        bench.run(text, HIGH, *own, name="both.ngc")
        bench.blocks["high"] = replace(BLOCKS["high"], top_mm=-130.0)
        bench.touch(63.0, 63.0, -130.0)
        here = bench.zero(HIGH)
        bench.go(230.0, 80.0, 0.0)
        look = bench.look(DOWN_FIRST, here, "high")
        assert look.asks and look.hits == {"right": pytest.approx(35.0)}
        bench.go_over(here)
        assert not bench.look(DOWN_FIRST, here, "high").asks


def test_milling_only_at_the_other_one_says_nothing_of_the_zeroed(bench: Bench) -> None:
    """# SAFETY: Am hohen ist Z genullt. Von diesem Nullpunkt aus fräst ein Programm dann nur am
    flachen. Wie hoch das hohe ist, weiß weiterhin nur, wer dort die Spitze aufgesetzt hat, und das
    gilt auch nach dem zweiten Stück."""
    down = "G53 G0 Z0\nG0 X145 Y5\nG0 Z-35\nG1 Z-41 F600\nG1 X180\nG0 Z-35\nG0 X175\n"
    bench.touch(63.0, 63.0, -90.0)
    here = bench.zero(HIGH)
    bench.go(z=0.0)
    for _ in range(2):
        assert not bench.run(f"G43\n{down}G53 G0 Z0\n", here, "flat", name="only.ngc").asks
        bench.go(90.0, 80.0, 0.0)
        look = bench.look(DOWN_FIRST, BEHIND, "behind")
        assert look.asks and look.hits["high"] == pytest.approx(35.0)
        bench.go_over(FLAT)
    # Bis über den ganzen Tisch reicht es aber nicht mehr.
    bench.go(330.0, 200.0, 0.0)
    assert not bench.look(DOWN_FIRST, BEHIND, "behind").asks


def test_the_rest_of_it_begins_right_beside(bench: Bench) -> None:
    """# SAFETY: Wie eben, nur stehen die beiden dicht hintereinander, und das Werkzeug kommt genau
    über der Kante des hohen herunter, 4 mm neben der eigenen Kontur."""
    bench.blocks["flat"] = Block((60.0, 120.0), (-10.0, 50.0), -130.0)
    front = replace(FLAT, origin=(60.0, -10.0, -130.0))
    hole = f"{ONE_HOLE}G53 G0 Z0\nG0 X5 Y-65\nG0 Z-35\nG1 Z-41\nG1 X40\nG1 Y-40\nG53 G0 Z0\n"
    bench.run(hole, HIGH, "high", "flat", name="both.ngc")
    contour = "G0 X-6 Y-6\nG0 Z-2\nG1 Y66 F600\nG1 X66\nG1 Y-6\nG1 X-6\nG0 Z5\n"
    bench.go(60.0, 60.0, 0.0)
    look = bench.look(f"G43\nG0 Z5\nG0 X5 Y5\n{contour}", front, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_one_zero_point_for_a_high_and_a_flat_part(bench: Bench) -> None:
    """# SAFETY: Beide zählen vom Nullpunkt des hohen. Das zweite Programm fräst nur am flachen und
    fährt dann knapp darüber zurück."""
    down = "G53 G0 Z0\nG0 X145 Y5\nG0 Z-35\nG1 Z-41 F600\nG1 X180\n"
    bench.run(f"{DOWN_FIRST}{down}G53 G0 Z0\n", HIGH, "high", "flat", name="both.ngc")
    only_flat = f"G43\n{down}G0 Z-35\n"
    assert not bench.look(only_flat, HIGH, "flat").asks
    look = bench.look(f"{only_flat}G0 X-60 Y20\n", HIGH, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    # Alles im Vorschub, und der Weg zurück hat einen Knick.
    feeds = only_flat.replace("G0", "G1").replace("G43\n", "G43\nF600\n")
    assert not bench.look(feeds, HIGH, "flat").asks
    look = bench.look(f"{feeds}G1 X150 Y20\nG1 X-60\n", HIGH, "flat")
    assert look.asks and look.lines == [10]
    # Oder es kommt schon über dem hohen herunter, in zwei Schritten, und fährt wieder hoch.
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(f"G43\nG0 Z1\nG0 Z-20\nG0 Z5\n{only_flat}", HIGH, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(20.0)}
    look = bench.look(only_flat.replace("G53 G0 Z0\n", "G0 Z-35\n"), HIGH, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_its_own_part_reaches_as_far_as_the_one_before(bench: Bench) -> None:
    """# SAFETY: Es fräst zuerst am flachen und dann eine Tasche ins hohe, beides vom Nullpunkt des
    flachen aus. Beim Start steht das Werkzeug über der Kante des hohen. Dass es bis dorthin reicht,
    zeigt nur die Kontur vom letzten Mal."""
    contour = "G43\nG0 Z5\nG0 X-3 Y-3\nG1 Z-9 F600\nG1 Y53\nG1 X63\nG1 Y-3\nG1 X-3\nG0 Z5\n"
    _ran(bench, contour)
    both = f"{DOWN_FIRST}G53 G0 Z0\nG0 X-110 Y20\nG0 Z45\nG1 Z39\nG1 X-100\nG53 G0 Z0\n"
    bench.go(118.0, 108.0, 0.0)
    look = bench.look(both, FLAT, "flat", "high")
    assert look.asks and look.hits["high"] == pytest.approx(35.0)
    bench.go_over(FLAT)
    assert not bench.look(both, FLAT, "flat", "high").asks


def test_from_one_zero_point_the_gap_is_still_only_a_gap(bench: Bench) -> None:
    """# SAFETY: Beide Teile stehen 10 mm auseinander und zählen vom selben Nullpunkt. Fräst es um
    das flache herum, streift seine Bahn die des hohen. Das hohe steht danach immer noch da."""
    contour = "G0 X-6 Y-6\nG0 Z{0}\nG1 Y56 F600\nG1 X66\nG1 Y-6\nG1 X-6\nG0 Z{1}\n"
    bench.blocks["flat"] = Block((130.0, 190.0), (60.0, 110.0), -130.0)
    around = "G53 G0 Z0\nG0 X64 Y-6\nG0 Z-43\nG1 Y56 F600\nG1 X136\nG1 Y-6\nG1 X64\nG0 Z-35\n"
    _ran(bench, f"G43\nG0 Z5\nG0 X5 Y5\n{contour.format(-3, 5)}")
    bench.go_over(replace(FLAT, origin=(130.0, 60.0, -130.0)))
    look = bench.look(f"G43\n{around}G0 X-60 Y20\n", HIGH, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_right_beside_its_own_cuts_stands_the_other_one(bench: Bench) -> None:
    """# SAFETY: Die Teile stehen 10 mm auseinander, und seine Bahn führt durch den Spalt. Das
    Werkzeug kommt über der Ecke des hohen herunter, 4 mm neben dieser Bahn."""
    bench.blocks["flat"] = Block((130.0, 190.0), (60.0, 110.0), -130.0)
    beside = replace(FLAT, origin=(130.0, 60.0, -130.0))
    _ran(bench, "G43\nG0 Z5\nG0 X30 Y5\nG1 Z-1 F600\nG1 X55\nG0 Z5\n")
    around = "G0 X-6 Y-6\nG0 Z-2\nG1 Y56 F600\nG1 X66\nG1 Y-6\nG1 X-6\nG0 Z5\n"
    bench.go(120.0, 60.0, 0.0)
    look = bench.look(f"G43\nG0 Z5\nG0 X5 Y5\n{around}", beside, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_the_part_beside_the_touched_one_keeps_its_height(bench: Bench) -> None:
    """# SAFETY: Beide stehen 10 mm auseinander und sind in einem Programm gefräst. Rechts kommt ein
    flacheres hinein, und er nullt daran. Oder er nullt am hohen, und das Programm fräst danach nur
    das flache. Beide Male bleibt das linke so hoch, wie es ist."""
    bench.blocks["flat"] = Block((130.0, 190.0), (60.0, 110.0), -90.0)
    right = Offsets(1, origin=(130.0, 60.0, -90.0))
    left = "G53 G0 Z0\nG0 X-65 Y5\nG0 Z5\nG1 Z-1\nG1 X-30\nG0 Z5\n"
    bench.run(f"{DOWN_FIRST}{left}", right, "high", "flat", name="both.ngc")
    bench.blocks["flat"] = replace(bench.blocks["flat"], top_mm=-130.0)
    bench.touch(133.0, 63.0, -130.0)
    here = bench.zero(right)
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, here, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}

    bench.places = WorkPlaces(is_complete=True)
    table = Offsets(1, origin=(60.0, 60.0, -150.0))
    bench.touch(117.0, 63.0, -90.0)
    bench.zero(table, number=60.0)
    only_flat = "G43\nG53 G0 Z0\nG0 X75 Y5\nG0 Z25\nG1 Z19 F600\nG1 X110\nG0 Z25\nG0 X100\n"
    for _ in range(2):
        bench.go(z=0.0)
        bench.run(only_flat, table, "flat", name="only.ngc")
        bench.go(90.0, 80.0, 0.0)
        look = bench.look(DOWN_FIRST, BEHIND, "behind")
        assert look.asks and look.hits["high"] == pytest.approx(35.0)


@pytest.mark.parametrize("top_mm", [-90.0, -80.0])
def test_the_next_part_at_the_same_corner_replaces_the_last_one(
    bench: Bench, top_mm: float
) -> None:
    """Im selben Schraubstock liegt jetzt ein anderes Teil, an derselben Ecke und gleich hoch oder
    höher, aber von G55 aus. Nach den Bohrungen des vorigen fragt danach niemand mehr."""
    bench.run(_holes((20, 20), (40, 30)), HIGH, "high", name="last.ngc")
    bench.blocks["high"] = replace(bench.blocks["high"], top_mm=top_mm)
    bench.run(CONTOUR, Offsets(2, origin=(60.0, 60.0, top_mm)), "high", name="next.ngc")
    assert _names(bench.places.known) == {"next.ngc"}


def test_what_is_left_does_not_reach_back_to_the_zero_point(bench: Bench) -> None:
    """Ein Programm hat zwei Teile gefräst, der Nullpunkt liegt am linken. Links steht jetzt ein
    flacheres. Das rechte ist 200 mm weit weg und reicht nicht bis zum Nullpunkt."""
    bench.blocks = {
        "left": Block((60.0, 120.0), (60.0, 160.0), -90.0),
        "right": Block((260.0, 320.0), (60.0, 110.0), -90.0),
    }
    bench.run(_holes((10, 80), (35, 90), (210, 10), (240, 25)), HIGH, *bench.blocks, name="a.ngc")
    bench.blocks["left"] = replace(bench.blocks["left"], top_mm=-130.0)
    left = Offsets(2, origin=(120.0, 60.0, -130.0))
    bench.run(_holes((-50, 80), (-25, 90)), left, "left", name="b.ngc")
    assert "a.ngc" in _names(bench.places.known)
    bench.go(70.0, 100.0, 0.0)
    look = bench.look("G43\nG0 Z5\nG0 X-50 Y80\nG1 Z-4 F200\nG0 Z5\n", left, "left")
    assert not look.asks and not look.hits


def test_what_lies_between_its_own_two_parts_is_not_its_own(bench: Bench) -> None:
    """# SAFETY: Es fräst an einem Teil rechts und an einem hinten links, vom selben Nullpunkt aus.
    Der Weg dazwischen führt über die Ecke des hohen, an dem bisher nur jemand genullt hat."""
    bench.blocks = {
        "high": Block((130.0, 190.0), (60.0, 110.0), -90.0),
        "right": Block((200.0, 260.0), (60.0, 110.0), -130.0),
        "left": Block((130.0, 190.0), (120.0, 170.0), -130.0),
    }
    bench.touch(133.0, 63.0, -90.0)
    bench.zero(Offsets(1, origin=(130.0, 60.0, -90.0)))
    only_left = "G0 X-65 Y65\nG1 Z-1 F600\nG1 X-30\nG0 Z5\n"
    for text, own in ((DOWN_FIRST, ("right", "left")), ("G43\nG0 Z5\n", ("left",))):
        bench.go_over(FLAT)
        look = bench.look(f"{text}{only_left}", FLAT, *own)
        assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_who_travels_below_the_zero_point_mills_another_part(bench: Bench) -> None:
    """# SAFETY: Genullt ist am hohen. Von dort aus fräst das Programm nur am flachen, 10 mm links
    daneben, und fährt danach in dieser Höhe zum Nullpunkt zurück, auf die Ecke des hohen."""
    bench.blocks["high"] = Block((130.0, 190.0), (60.0, 110.0), -90.0)
    bench.blocks["flat"] = Block((60.0, 120.0), (60.0, 110.0), -100.0)
    bench.touch(133.0, 63.0, -90.0)
    here = bench.zero(replace(HIGH, origin=(130.0, 60.0, -90.0)))
    beside = "G43\nG53 G0 Z0\nG0 X-65 Y5\nG0 Z-8\nG1 Z-11 F600\nG1 X-30\nG0 Z-8\n"
    for _ in range(2):
        bench.go(z=0.0)
        look = bench.look(f"{beside}G0 X0 Y0\n", here, "flat")
        assert look.asks and look.hits == {"high": pytest.approx(8.0)}
        bench.run(beside, here, "flat", name="only.ngc")


def test_the_zeroed_part_still_stands_after_the_first_cut(bench: Bench) -> None:
    """# SAFETY: Genullt ist am hohen, und so hoch fährt es auch. Fräsen will es aber nur am
    flachen, 10 mm links daneben, und danach fährt es in dessen Höhe zum Nullpunkt zurück."""
    bench.blocks["high"] = Block((130.0, 190.0), (60.0, 110.0), -90.0)
    bench.blocks["flat"] = Block((60.0, 120.0), (60.0, 110.0), -105.0)
    bench.touch(133.0, 63.0, -90.0)
    here = bench.zero(replace(HIGH, origin=(130.0, 60.0, -90.0)))
    beside = "G43\nG0 Z5\nG0 X-65 Y5\nG0 Z-10\nG1 Z-16 F600\nG1 X-30\nG0 X-65\nG0 Z-10\n"
    look = bench.look(f"{beside}G0 X0 Y0\n", here, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(10.0)}
    assert look.lines == [9]
    # Was es über seinen eigenen Schnitten tut, ist seine Sache.
    assert not bench.look(f"{beside}G0 Z5\nG0 X0 Y0\n", here, "flat").asks


def test_where_he_has_just_zeroed_the_new_part_stands(bench: Bench) -> None:
    """# SAFETY: Im selben Schraubstock steht jetzt ein höheres Teil. Er nullt es in G54, startet
    aber noch einmal das Programm für das alte in G55. Das fuhr 30 mm tief hinein, weil es dort ja
    selbst fräst. Erst 50 mm weiter steht sicher ein anderes."""
    over_first = OVER_FIRST.replace("X5 Y5", "X25 Y25")
    bench.run(over_first, FLAT, "flat", name="flat.ngc")
    bench.go(z=0.0)
    assert not bench.look(over_first, FLAT, "flat").asks
    known = bench.places
    bench.blocks["flat"] = Block((200.0, 260.0), (60.0, 110.0), -95.0)
    for tip, is_asked in ((203.0, True), (175.5, True), (174.5, False)):
        bench.places = known
        bench.touch(tip, 63.0, -95.0)
        bench.zero(replace(HIGH, origin=(tip, 63.0, -95.0)))
        bench.go(z=0.0)
        look = bench.look(over_first, FLAT, "flat")
        assert look.asks is is_asked and look.hits == {"flat": pytest.approx(30.0)}


def test_what_it_does_not_show_itself_the_last_run_has_shown(bench: Bench) -> None:
    """# SAFETY: Von ganz oben und wieder dorthin: Wie hoch das Teil ist, zeigt dieses Programm
    nicht selbst. Vorher lief hier aber schon eines, und so tief wie G91 führt, steht das Teil."""
    _ran(bench)
    bench.go_over(HIGH)
    slot = "G53 G0 Z0\nG0 X-6 Y20\nG0 Z-2\nG1 X66 F600\nG53 G0 Z0\n"
    look = bench.look(f"G43\nG0 X5 Y5\nG91 G0 Z-45\nG90\n{slot}", HIGH, "high")
    assert look.asks and look.hits == {"high": pytest.approx(5.0)}
    look = bench.look(f"G43\nG0 X5 Y5\nG91 G0 Z-39\nG90\n{slot}", HIGH, "high")
    assert not look.asks and not look.hits
    # Der Nullpunkt liegt auf dem Tisch, und so zeigt auch der nicht, wo die Oberseite ist.
    table = replace(HIGH, origin=(60.0, 60.0, -150.0))
    bench.places = WorkPlaces(is_complete=True)
    pocket = "G43\nG0 Z65\nG0 X5 Y5\nG1 Z59 F600\nG1 X40\nG1 Y30\nG0 Z65\n"
    assert not bench.run(pocket, table, "high", name="pocket.ngc").asks
    bench.go_over(table)
    slot = slot.replace("Z-2", "Z58")
    look = bench.look(f"G43\nG0 X5 Y5\nG91 G0 Z-45\nG90\n{slot}", table, "high")
    assert look.asks and look.hits == {"high": pytest.approx(5.0)}


def test_the_height_it_starts_at_does_not_show_the_top(bench: Bench) -> None:
    """# SAFETY: Das Werkzeug steht 5 mm tiefer als die Oberseite. Ein Programm mit nur einer
    Bohrung nennt keine Höhe, bevor es zur Seite fährt, und fährt so tief ins Teil hinein."""
    hole = "G43\nG0 X5 Y5\nG1 Z-6 F600\nG0 Z5\n"
    bench.touch(200.0, 80.0, -95.0)
    look = bench.look(hole, HIGH, "high")
    assert look.asks and look.hits == {"high": pytest.approx(5.0)}
    assert [(one.leg.line, one.is_own, one.deeper_mm) for one in look.work.meetings] == [
        (2, True, pytest.approx(5.0))
    ]
    bench.touch(200.0, 80.0, -89.0)
    assert not bench.look(hole, HIGH, "high").asks


def test_a_contour_from_the_very_top_is_no_question(bench: Bench) -> None:
    """In zwei Lagen, und nirgends zeigt es, wie hoch es fährt. Auch die obere Lage ist ein
    Schnitt."""
    layers = "G43\nG53 G0 Z0\nG0 X-6 Y-6\nG0 Z-4\nG1 X66 F600\nG0 Z-8\nG1 X-6\nG53 G0 Z0\n"
    look = bench.look(layers, HIGH, "high")
    assert not look.asks and not look.hits
    (place,) = look.work.places
    assert (place.free_above_mm, place.solid_until_mm) == (None, pytest.approx(-93.0))


def test_a_part_is_as_high_as_its_zero_point(bench: Bench) -> None:
    """# SAFETY: Das erste Programm fräst nur eine Kontur, 9 mm unter der Oberseite. Das zweite
    nennt keine Höhe und kommt vom flachen Teil herüber, 5 mm unter der Oberseite des hohen."""
    contour = "G43\nG0 Z5\nG0 X-3 Y-3\nG1 Z-9 F600\nG1 Y53\nG1 X63\nG1 Y-3\nG1 X-3\nG0 Z5\n"
    bench.run(contour, HIGH, "high", name="high.ngc")
    bench.go(220.0, 80.0, -45.0)
    look = bench.look(f"G43\nG0 X5 Y5\n{MILLS}", HIGH, "high")
    assert look.asks and look.hits == {"high": pytest.approx(5.0)}
    assert look.work.meetings[0].deeper_mm == pytest.approx(5.0)
    # Auch wenn das nächste nur am flachen fräst und danach so tief zurückkommt.
    text = "G43\nG53 G0 Z0\nG0 X145 Y5\nG0 Z-35\nG1 Z-41 F600\nG1 X180\nG0 Z-5\nG0 X5\n"
    bench.go(z=0.0)
    look = bench.look(text, HIGH, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(5.0)}


def test_its_own_part_is_larger_than_what_it_mills_of_it(bench: Bench) -> None:
    """# SAFETY: Es fräst an beiden, vom Nullpunkt des flachen aus. Auf dem Weg vom Parkplatz zum
    flachen streift es die Ecke des hohen, 15 mm neben dem Schlitz, den es dort später fräst."""
    slot = "G43\nG0 Z5\nG0 X5 Y20\nG1 Z-1 F600\nG1 X55\nG0 Z5\n"
    _ran(bench, slot)
    both = f"{DOWN_FIRST}G53 G0 Z0\nG0 X-135 Y20\nG0 Z45\nG1 Z39\nG1 X-85\nG0 Z45\n"
    bench.go(50.0, 110.0, 0.0)
    look = bench.look(both, FLAT, "flat", "high")
    assert look.asks and look.hits["high"] == pytest.approx(35.0)
    bench.go_over(FLAT)
    assert not bench.look(both, FLAT, "flat", "high").asks


def test_a_plate_is_its_own_beside_its_holes_too(bench: Bench) -> None:
    """# SAFETY: Beim allerersten Mal weiß niemand etwas von der Platte. Das Programm bohrt zwei
    Löcher hinein und fährt dazwischen 5 mm darüber. Davor geht es 25 mm neben dem zweiten 15 mm
    tief hinab und wieder hoch."""
    holes = "G0 X60 Y25\nG1 Z-9 F600\nG0 Z5\nG0 X70\nG1 Z-9\nG0 Z5\n"
    bench.blocks["high"] = Block((60.0, 180.0), (60.0, 110.0), -90.0)
    bench.go(155.0, 105.0, -35.0)
    look = bench.look(f"G43\nG91 G0 Z-20\nG90 G0 Z5\n{holes}", HIGH, "high")
    assert look.asks and look.hits == {"high": pytest.approx(15.0)}
    bench.go(155.0, 105.0, 0.0)
    assert not bench.look(f"G43\nG0 Z5\n{holes}", HIGH, "high").asks


def test_what_a_program_before_has_milled_is_its_own_too(bench: Bench) -> None:
    """Zwei Schraubstöcke nebeneinander im Wechsel, beide auf dem Tisch genullt. Die Kontur geht um
    das ganze Teil, das Bohrprogramm danach nur von Ecke zu Ecke, 52 mm weit und tiefer als das
    Programm nebenan. Dazwischen steht sein eigenes Teil. Er fragte bei jedem Stück."""
    bench.blocks = {
        "left": Block((60.0, 120.0), (60.0, 110.0), -100.0),
        "right": Block((145.0, 205.0), (60.0, 110.0), -100.0),
    }
    around = _raised(CONTOUR.replace("Z5", "Z15"), 50.0)
    drills = _raised(_holes((4, 4), (56, 4), (56, 46), (4, 46)).replace("Z5", "Z2"), 50.0)
    zeros = {
        name: Offsets(system, origin=(block.x[0], 60.0, -150.0))
        for system, (name, block) in enumerate(bench.blocks.items(), start=1)
    }
    asked = [
        bench.run(text, offsets, name, name=f"{name}{kind}").asks
        for _ in range(3)
        for name, offsets in zeros.items()
        for kind, text in enumerate((around, drills))
    ]
    assert not any(asked)


def test_back_to_the_zero_point_over_what_was_milled_before(bench: Bench) -> None:
    """Die Kontur ging um das ganze Teil. Das zweite Programm bohrt nur an seinem Ende und fährt
    dann zum Nullpunkt zurück, tief über sein eigenes Teil. Dicht daneben steht links ein hohes.
    """
    bench.blocks = {
        "left": BLOCKS["high"],
        "right": Block((145.0, 265.0), (60.0, 110.0), -130.0),
    }
    left = _set_up(bench, Offsets(1), bench.blocks["left"])
    assert not bench.run(CONTOUR, left, "left", name="left.ngc").asks
    right = _set_up(bench, Offsets(2), bench.blocks["right"])
    around = CONTOUR.replace("X64", "X124")
    assert not bench.run(around, right, "right", name="right.ngc").asks
    holes = _holes((110, 10), (110, 40)).removesuffix("G53 G0 Z0\n") + "G0 X0 Y0\n"
    look = bench.look(holes, right, "right")
    assert not look.asks and not look.hits


def test_two_programs_for_one_part(bench: Bench) -> None:
    """Eines schruppt und fährt dabei 15 mm darüber, das andere bohrt daneben und fährt nur 5 mm
    darüber. Es ist derselbe Nullpunkt, und so hoch ist an dem Teil kein Schnitt."""
    holes = "G43\nG0 Z5\nG0 X55 Y45\nG0 Z2\nG1 Z-9 F600\nG0 Z5\n"
    for _ in range(2):
        for text, name in ((DOWN_FIRST.replace("Z5", "Z15"), "rough"), (holes, "drill")):
            look = bench.run(text, FLAT, "flat", name=name)
            assert not look.asks and not look.hits
    # Fährt ein anderes tief daran vorbei, nennt er das, dessen Höhe zählt.
    for _ in range(2):
        (place,) = bench.places.known
        assert place.program is not None and place.program.name == "rough"
        assert place.free_above_mm == pytest.approx(-115.0)
        bench.run(holes, FLAT, "flat", name="drill")
    # Neu an den Kanten genullt, ist es immer noch dasselbe.
    bench.touch(197.0, 80.0, -135.0)
    moved = bench.zero(FLAT, "x", -3.0)
    bench.go(z=0.0)
    assert not bench.look(holes, moved, "flat").asks


def test_a_first_cut_does_not_show_the_top(bench: Bench) -> None:
    """# SAFETY: Von seinem Nullpunkt am flachen aus fräst es auch das hohe, gleich 5 mm tief. Das
    nächste Programm fährt 2 mm über diesem Schnitt dorthin, und das ist 3 mm im hohen Teil."""
    bench.blocks["high"] = Block((60.0, 120.0), (60.0, 110.0), -90.0)
    deep = "G43\nG0 Z55\nG0 X-135 Y5\nG1 Z35 F600\nG1 X-100\nG0 Z55\n"
    there = f"{OVER_FIRST}G0 Z37\nG0 X-135 Y5\n"
    bench.run(deep, FLAT, "high", name="deep.ngc")
    look = bench.look(there, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(3.0)}
    # Auch wenn er dafür genullt hat, nämlich am flachen.
    bench.touch(203.0, 63.0, -130.0)
    bench.zero(FLAT)
    bench.run(deep, FLAT, "high", name="deep.ngc")
    bench.go_over(FLAT)
    look = bench.look(there, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(3.0)}


def test_who_has_zeroed_on_it_knows_its_top(bench: Bench) -> None:
    """Der Nullpunkt liegt auf dem Tisch, 60 mm unter der Oberseite. Er hat dort „Z ist 60“ gesagt.
    Das zweite Programm fährt nur 2 mm darüber und nicht 15 wie das erste."""
    table = replace(HIGH, origin=(60.0, 60.0, 0.0))
    pocket = "G43\nG0 Z{0}\nG0 X{1} Y5\nG1 Z58 F600\nG1 X{2}\nG0 Z{0}\n"
    for knows_top in (False, True):
        bench.places = WorkPlaces(is_complete=True)
        bench.touch(63.0, 63.0, -90.0)
        if knows_top:
            table = bench.zero(table, "z", 60.0)
        else:
            table = replace(table, origin=(60.0, 60.0, -150.0))
        bench.go(z=0.0)
        assert not bench.run(pocket.format(75, 5, 20), table, "high", name="a.ngc").asks
        look = bench.look(pocket.format(62, 40, 55) + "G0 X5\n", table, "high")
        assert look.asks is not knows_top and not look.hits


def test_the_gauge_is_gone_when_it_has_milled_there(bench: Bench) -> None:
    """Genullt hat er auf einem 20-mm-Endmaß, „Z ist 80“, denn der Nullpunkt liegt auf dem Tisch.
    Danach fuhr ein Programm 5 mm über dem Teil. Das zweite fährt ebenso hoch."""
    bench.touch(63.0, 63.0, -70.0)
    table = bench.zero(replace(HIGH, origin=(60.0, 60.0, 0.0)), "z", 80.0)
    bench.go(z=0.0)
    pocket = "G43\nG0 Z65\nG0 X{} Y5\nG1 Z59 F600\nG1 X{}\nG0 Z65\n"
    assert bench.run(pocket.format(5, 20), table, "high", name="a.ngc").asks
    look = bench.look(pocket.format(40, 55) + "G0 X5\n", table, "high")
    assert not look.asks and not look.hits


def test_two_parts_side_by_side(bench: Bench) -> None:
    """Zwischen ihnen ist nur 8 mm Platz, und beide werden außen herum gefräst. Auf dem Weg um sein
    eigenes Teil ist es am anderen nicht vorbeigefahren."""
    bench.blocks["flat"] = Block((128.0, 188.0), (60.0, 110.0), -130.0)
    beside = replace(FLAT, origin=(128.0, 60.0, -130.0))
    around = (
        "G43\nG0 Z5\nG0 X-3.5 Y-3.5\nG1 Z-3 F600\nG1 X63.5\nG1 Y53.5\nG1 X-3.5\nG1 Y-3.5\nG0 Z5\n"
        "G0 X5 Y5\nG0 Z2\nG1 Z-9\nG0 Z5\nG0 X55 Y45\nG0 Z2\nG1 Z-9\nG0 Z5\nG0 X0 Y0\n"
    )
    _ran(bench, around)
    bench.go_over(beside)
    for _ in range(2):
        look = bench.run(around, beside, "flat", name="flat")
        assert not look.asks and not look.hits
    # Vom hohen herüber muss es trotzdem fragen.
    bench.go_over(HIGH)
    assert bench.look(around, beside, "flat").asks


def test_milling_beside_does_not_take_it_away(bench: Bench) -> None:
    """# SAFETY: Es fräst durch den Spalt neben dem hohen, durch den auch dessen Fräser fuhr. Danach
    fährt es tief darüber hinweg nach links."""
    bench.blocks["flat"] = Block((126.5, 186.5), (60.0, 110.0), -130.0)
    beside = replace(FLAT, origin=(126.5, 60.0, -130.0))
    around = "G43\nG0 Z5\nG0 X-3.5 Y-3.5\nG1 Z-3 F600\nG1 Y53.5\nG1 X63.5\nG0 Z5\n"
    _ran(bench, "G43\nG0 Z5\nG0 X63.5 Y-3.5\nG1 Z-3 F600\nG1 Y53.5\nG1 X-3.5\nG0 Z5\n")
    bench.go_over(beside)
    look = bench.look(f"{around}G0 X-60 Y20\nG0 Z40\n", beside, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    last = look.work.meetings[-1]
    assert (last.leg.line, last.is_early) == (8, False)


def test_near_the_corner_of_the_other_one(bench: Bench) -> None:
    """# SAFETY: Auf eigenem Grund, aber so nah am anderen, dass der Fräser es trifft: an seinem
    Nullpunkt, zwischen dem und seinen Bohrungen und an einer Bohrung an seinem Rand. Und gleich
    neben dem eigenen Grund steht vielleicht schon das andere."""
    bench.blocks["flat"] = Block((60.0, 120.0), (116.0, 166.0), -130.0)
    beside = replace(FLAT, origin=(60.0, 116.0, -130.0))
    around = "G43\nG0 Z5\nG0 X30 Y-3.5\nG1 Z-3 F600\nG1 X-3.5\nG1 Y53.5\nG1 X63.5\nG0 Z5\n"
    corner = Offsets(1, origin=(120.0, 110.0, -90.0))
    holes = "G43\nG0 Z5\nG0 X-20 Y-20\nG1 Z-9 F600\nG0 Z5\nG0 X-50 Y-0.5\nG1 Z-9\nG0 Z5\n"
    bench.run(holes, corner, "high", name="high.ngc")
    for x, y in ((121.0, 112.5), (95.0, 112.5), (68.0, 112.5), (68.0, 112.0)):
        bench.go(x, y, 0.0)
        look = bench.look(around, beside, "flat")
        assert look.hits["high"] >= 35.0 and 2 in look.lines, (x, y)
    # Weiter weg über eigenem Grund ist frei, auch neben dem hohen.
    bench.go(95.0, 118.0, 0.0)
    assert 2 not in bench.look(around, beside, "flat").lines


def test_it_may_go_into_its_own_part_as_deep_as_it_likes(bench: Bench) -> None:
    """Zwischen zwei Bahnen in einer Tasche fährt es im Eilgang, und tiefer geht es immer."""
    pocket = (
        "G43\nG0 Z5\nG0 X10 Y10\nG1 Z-1 F600\nG1 X50\nG0 Z-0.5\nG0 X10 Y20\nG1 Z-4\nG1 X50\nG0 Z5\n"
    )
    for _ in range(2):
        assert not bench.run(pocket, FLAT, "flat").asks
    bench.touch(230.0, 80.0, -130.0)
    bench.zero(FLAT)
    assert not bench.run(pocket, FLAT, "flat").asks


# ---- Zwei Höhen in einem Programm ----------------------------------------------------------------


def test_one_program_for_a_flat_and_a_high_part(bench: Bench) -> None:
    """# SAFETY: Es endet über dem hohen. Beim zweiten Start kommt es dort auf die Höhe des flachen
    herunter, mit zwei Nullpunkten und auch mit einem."""
    one_zero = (
        "G43\nG0 Z25\nG0 X5 Y5\nG1 Z19 F600\nG1 X40\nG0 Z65\nG0 X-135\nG1 Z59\nG1 X-100\nG0 Z65\n"
    )
    two_zeros = f"{DOWN_FIRST}G52 X-140 Z40\nG0 Z5\nG0 X5 Y5\n{MILLS}G52 X0 Z0\n"
    for text, offsets in (
        (one_zero, replace(FLAT, origin=(200.0, 60.0, -150.0))),
        (two_zeros, FLAT),
    ):
        bench.places = WorkPlaces(is_complete=True)
        bench.go_over(FLAT)
        assert not bench.run(text, offsets, "flat", "high").asks
        look = bench.look(text, offsets, "flat", "high")
        assert look.asks and look.hits == {"high": pytest.approx(35.0)}
        bench.go_over(FLAT)
        look = bench.run(text, offsets, "flat", "high")
        assert not look.asks and not look.hits


def test_from_the_same_zero_point_nobody_comes_below_its_top(bench: Bench) -> None:
    """# SAFETY: Das erste Programm hat gezeigt, dass der Nullpunkt oben auf dem Teil liegt. Das
    nächste fährt am selben Nullpunkt schon unter Null zu seinem ersten Schnitt, etwa weil ihm
    ``G43`` fehlt. Dass es später auch so tief fährt, macht das Teil nicht flacher."""
    _ran(bench)
    low = "G43\nG53 G0 Z0\nG0 Z-2\nG0 X5 Y5\nG1 Z-4 F600\nG1 X40\nG1 Y30\nG0 Z-2\nG53 G0 Z0\n"
    look = bench.look(low, HIGH, "high")
    assert look.asks and look.hits == {"high": pytest.approx(2.0)}


@pytest.mark.parametrize(
    ("start", "hits"),
    [((0.0, 0.0, 0.0), False), ((90.0, 85.0, -30.0), True), ((200.0, 150.0, 0.0), True)],
)
def test_a_slanted_way_down_beside_its_own_part(
    bench: Bench, start: tuple[float, float, float], hits: bool
) -> None:
    """Von Hand geschrieben fährt manches Programm X, Y und Z in einem Satz, gleich auf Tiefe neben
    das Teil. Von außen ist das gut so. # SAFETY: Steht das Werkzeug noch vom Nullen über dem Teil
    oder auf der anderen Seite, führt derselbe Satz hinein."""
    around = "G1 Y54 F600\nG1 X64\nG1 Y-4\nG1 X-4\nG53 G0 Z0\n"
    bench.axes = start
    look = bench.look(f"G43\nG0 X-4 Y-4 Z-3\n{around}", HIGH, "high")
    assert (look.asks, bool(look.hits)) == (hits, hits)
    assert all(meeting.is_own for meeting in look.work.meetings)
    # Auf eine einzelne Stelle zu führt derselbe Satz über nichts, was es fräst.
    assert not bench.look("G43\nG0 X30 Y25 Z-1\nG1 Z-9 F600\nG53 G0 Z0\n", HIGH, "high").asks


@pytest.mark.parametrize(
    ("height", "asks", "hits"),
    [
        ("G0 Z43\nG0 X5 Y5\n", [True, False, False], {}),
        ("", [True, True, True], {"high": pytest.approx(35.0)}),
    ],
    ids=["above it", "through it"],
)
def test_only_a_way_above_its_own_part_stays_free_in_a_series(
    bench: Bench, height: str, asks: list[bool], hits: dict[str, Any]
) -> None:
    """Es fräst erst das flache und endet über dem hohen. Von dort geht es beim nächsten Stück
    zurück, 3 mm über dem hohen. Das passt, und er bestätigt es einmal.

    # SAFETY: Führt der Weg durch das hohe, fragt es jedes Mal. Ging es einmal, stand dort nur
    keines (B-352)."""
    first, second = DOWN_FIRST.split("\n", 1)
    text = f"{first}\n{height}{second}G52 X-140 Z40\nG0 Z15\nG0 X5 Y5\n{MILLS}G52 X0 Z0\n"
    bench.go_over(FLAT)
    bench.run(text, FLAT, "flat", "high")
    looks = [bench.run(text, FLAT, "flat", "high") for _ in range(3)]
    assert [look.asks for look in looks] == asks
    assert all(look.hits == hits for look in looks)


def test_between_two_parts_of_its_own_stands_a_high_one(bench: Bench) -> None:
    """# SAFETY: Beide flachen in einem Programm, mit einem Nullpunkt. Auf dem Weg vom einen zum
    anderen steht das hohe."""
    bench.blocks |= {
        "flat": Block((0.0, 40.0), (60.0, 110.0), -130.0),
        "behind": Block((160.0, 220.0), (60.0, 110.0), -130.0),
    }
    _ran(bench)
    left = replace(FLAT, origin=(0.0, 60.0, -130.0))
    bench.go_over(left)
    both = f"{DOWN_FIRST}G0 X165 Y5\nG1 Z-1\nG1 X200\nG0 Z5\n"
    look = bench.look(both, left, "flat", "behind")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_a_small_one_between_two_narrow_ones(bench: Bench) -> None:
    """# SAFETY: Zwei schmale Teile, 32 mm auseinander, und dazwischen ein Anschlag. Bekannt ist von
    dem nur eine Bohrung an seinem hinteren Ende. Weiter vorn fuhr es still hinein."""
    bench.blocks |= {
        "flat": Block((198.0, 206.0), (60.0, 100.0), -130.0),
        "behind": Block((238.0, 246.0), (60.0, 100.0), -130.0),
        "high": Block((216.0, 228.0), (62.0, 96.0), -110.0),
    }
    hole = "G43\nG0 Z5\nG0 X6 Y-6\nG1 Z-2 F600\nG0 Z5\n"
    bench.run(hole, replace(HIGH, origin=(216.0, 96.0, -110.0)), "high", name="stop.ngc")
    slot = "G1 Z-1 F600\nG1 Y35\nG0 Z5\nG0 Y5\n"
    both = f"G43\nG53 G0 Z0\nG0 X4 Y5\nG0 Z5\n{slot}G0 X44\n{slot}"
    look = bench.look(both, replace(FLAT, origin=(198.0, 60.0, -130.0)), "flat", "behind")
    assert look.asks and look.hits == {"high": pytest.approx(15.0)}


def test_the_program_itself_shows_the_height_of_its_part(bench: Bench) -> None:
    """# SAFETY: Beim allerersten Start weiß der Service noch nichts davon. Das Werkzeug steht aber
    schon über dem hohen, und wie hoch das ist, sagt das Programm selbst."""
    text = "G43\nG0 Z25\nG0 X5 Y5\nG1 Z19 F600\nG1 X40\nG0 Z65\nG0 X-135\nG1 Z59\nG0 Z65\n"
    bench.go(66.0, 66.0)
    look = bench.look(text, replace(FLAT, origin=(200.0, 60.0, -150.0)), "flat", "high")
    assert look.hits == {"high": pytest.approx(35.0)}
    (first, second) = look.work.meetings
    assert first.is_own and second.is_own
    assert (first.leg.line, first.deeper_mm) == (2, pytest.approx(40.0))
    assert first.place is not None and first.place.system == 2


@pytest.mark.parametrize(
    "text",
    [
        # Neben dem Rohteil im Eilgang hinab, so beginnt fast jede Kontur.
        "G43\nG0 Z5\nG0 X-10 Y5\nG0 Z-2\nG1 X50 F600\nG0 Z5\n",
        "G43\nG53 G0 Z0\nG0 X-10 Y5\nG0 Z5\nG0 Z-2\nG1 X50 F600\nG53 G0 Z0\n",
        # In Lagen, und keine Höhe dazwischen.
        "G43\nG0 X-10 Y5\nG0 Z2\nG52 Z-4\nG0 Z2\nG1 X50 F600\nG52 Z0\n",
        # Aus der Höhe, in der es gerade steht. Seine eigene nennt es erst nach dem Schnitt.
        "G43\nG0 X-10 Y5\nG1 Z-2 F600\nG1 X50\nG0 Z5\n",
        # Zwei Konturen, die sich überdecken.
        "G43\nG0 X-10 Y5\nG1 Z-2 F600\nG1 X30\nG0 Z5\nG0 X20\nG1 Z-2\nG1 X70\nG0 Z5\n",
        # Die zweite beginnt gleich neben einer Bohrung.
        "G43\nG0 Z5\nG0 X-3 Y5\nG0 Z-2\nG1 X-3 Y40 F600\nG0 Z5\nG0 X1 Y5\nG1 Z-9\nG0 Z5\n",
    ],
)
def test_where_it_begins_to_mill_it_goes_down_as_it_likes(bench: Bench, text: str) -> None:
    """Wo es gleich fräst, hat es sich selbst ausgesucht. Sonst käme die Frage vor jedem Stück."""
    for stands_at in ((150.0, 30.0, 0.0), (200.0, 60.0, -75.0), (203.0, 63.0, -75.0)):
        bench.places = WorkPlaces(is_complete=True)
        bench.go(*stands_at)
        assert bench.look(text, FLAT, "flat").lines == []


def test_a_ramp_begins_where_there_is_air(bench: Bench) -> None:
    """Zuerst senkt es sich nur auf seine Höhe über dem hohen. Dass dort Luft ist, zeigt später die
    Rampe, die in dieser Höhe beginnt."""
    there = "G0 X145 Y5\nG0 Z-35\nG1 Z-41 F600\nG1 X180\nG53 G0 Z0\n"
    ramp = "G0 X5 Y5\nG0 Z10\nG1 X40 Z-1\nG1 X5\nG0 Z10\nG53 G0 Z0\n"
    text = f"G43\nG0 X5 Y5\nG0 Z10\nG53 G0 Z0\n{there}{ramp}"
    assert not bench.look(text, HIGH, "high", "flat").asks
    # SAFETY: Tiefer als die Rampe beginnt, ist es vielleicht schon im Teil.
    look = bench.look(text.replace("Z10", "Z-3", 1), HIGH, "high", "flat")
    assert look.asks and look.hits == {"high": pytest.approx(3.0)}


@pytest.mark.parametrize(
    "entry",
    [
        "G3 X5 Y5 Z0.5 I2 J0 F500\nG3 X5 Y5 Z-1 I2 J0\nG3 X5 Y5 Z-3 I2 J0\n",
        "G1 X8 Z1 F500\nG1 X11 Z0\nG1 X14 Z-1.5\nG1 X17 Z-3\nG1 X5\n",
        "G1 X17 Z-3 F500\nG1 X5\n",
    ],
)
def test_a_ramp_from_above_is_no_cut_above_the_part(bench: Bench, entry: str) -> None:
    """So taucht fast jedes CAM in eine Tasche ein: als Wendel oder Rampe, die kurz über dem Teil
    beginnt. Danach wusste niemand mehr, wie hoch das Teil ist, und jedes Bohrprogramm, das
    niedriger darüber fuhr, fragte ohne Grund (B-326)."""
    pocket = f"G43\nG53 G0 Z0\nG0 X5 Y5\nG0 Z15\nG1 Z2 F500\n{entry}G1 X40\nG1 Y30\nG0 Z15\n"
    drills = "G43\nG53 G0 Z0\n" + "".join(
        f"G0 X{x} Y{y}\nG0 Z5\nG1 Z-4 F200\nG0 Z5\n" for x, y in ((5, 5), (40, 5), (40, 30))
    )
    assert not bench.run(f"{pocket}G53 G0 Z0\n", FLAT, "flat", name="pocket.ngc").asks
    (place,) = bench.places.known
    assert place.top_mm is not None and FLAT.origin[2] <= place.top_mm <= FLAT.origin[2] + 3.0
    assert not bench.look(drills, FLAT, "flat").asks
    # SAFETY: Liegt der Nullpunkt 20 mm tiefer auf dem Tisch, zeigt auch eine Rampe nicht, wie hoch
    # das Teil ist.
    table = replace(FLAT, origin=(200.0, 60.0, -150.0))
    (place,) = bench.look(_raised(pocket, 20.0), table, "flat").work.places
    assert place.top_mm is None


def test_down_to_the_part_across_the_table_is_no_ramp(bench: Bench) -> None:
    """# SAFETY: Manches CAM schreibt jede Fahrt als Vorschub. Dieses kommt schräg vom hohen Teil
    herunter und geht gleich in seine Rampe. Den ganzen Weg über den Tisch hat es nicht gefräst."""
    _ran(bench)
    bench.go(0.0, 90.0, 0.0)
    comes = "G43\nG1 X5 Y5 Z5 F3000\nG1 X20 Z-1\nG1 X5\nG1 Z5\nG1 X40\nG1 Z-1\nG1 Z5\nG53 G0 Z0\n"
    look = bench.look(comes, FLAT, "flat")
    assert look.asks and look.hits.keys() == {"high"}
    (place,) = look.work.places
    assert Area.around_all(place.areas).x[0] >= FLAT.origin[0]
    bench.drive(look, "comes.ngc")
    assert "high.ngc" in _names(bench.places.known)


def test_the_next_layer_is_no_height_to_travel_at(bench: Bench) -> None:
    """# SAFETY: Es sticht im Eilgang 3 mm tief in sein eigenes Teil. Danach fräst es eine Kontur in
    zwei Lagen, die zweite 4 mm tief. So hoch fuhr es dort trotzdem nie zur Seite."""
    layers = "G0 X-6 Y-6\nG0 Z-2\nG1 X66 F600\nG0 Z-4\nG1 X-6\nG0 Z5\nG0 X0 Y0\n"
    look = bench.look(f"G43\nG0 X5 Y5\nG0 Z-3\nG0 Z5\n{layers}", HIGH, "high")
    assert look.asks and look.hits == {"high": pytest.approx(3.0)}


def test_a_feed_that_ends_in_the_air_is_no_cut(bench: Bench) -> None:
    """Es nähert sich in G54 in zwei Schritten, bleibt aber darüber und fährt weiter zum Teil in
    G55. Danach hieß es, es habe in G54 gefräst, und dort sei erst ab 18 mm Luft."""
    comes_down = "G43\nG0 X5 Y5\nG0 Z18\nG1 Z12 F2000\nG0 X-140\nG0 Z5\nG1 Z-2\nG0 Z20\n"
    (place,) = bench.look(comes_down, HIGH, "high").work.places
    assert place.areas == (Area((-80.0, -80.0), (65.0, 65.0)),)
    # Aus einem Loch heraus geht es nicht so.
    drills = comes_down.replace("G0 X-140\n", "G0 Z20\nG0 X-140\n")
    (place,) = bench.look(drills, HIGH, "high").work.places
    assert len(place.areas) == 2


def test_down_in_steps_beside_the_first_cut(bench: Bench) -> None:
    """# SAFETY: „G91 G0 Z-20“ zählt von dort, wo das Werkzeug steht: 5 mm über dem Teil."""
    bench.touch(200.0, 60.0, -125.0)
    text = "G43\nG91 G0 Z-20\nG90\nG0 Z5\nG0 X30 Y25\nG1 Z-9 F600\nG0 Z5\n"
    look = bench.look(text, FLAT, "flat")
    assert look.asks and look.hits == {"flat": pytest.approx(15.0)}
    bench.go(z=0.0)
    assert not bench.look(text, FLAT, "flat").asks
    # Auch dort, wo es gleich fräst: Danach will es selbst erst wieder höher sein.
    bench.touch(230.0, 85.0, -125.0)
    look = bench.look(text.replace("G43\n", "G43\nG0 X30 Y25\n", 1), FLAT, "flat")
    assert look.asks and look.hits == {"flat": pytest.approx(15.0)}


# ---- Was eben erst dazukam -----------------------------------------------------------------------


def test_a_program_that_was_stopped_may_not_have_got_anywhere(bench: Bench) -> None:
    """# SAFETY: Bestätigt, gestartet und im selben Augenblick gestoppt. Das hohe steht noch da."""
    _ran(bench)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    for stops_after in (0, 1):
        bench.drive(look, "flat", stops_after=stops_after)
        bench.go(80.0, 80.0, 0.0)
        assert bench.look(DOWN_FIRST, FLAT, "flat").asks
    # Und das flache zählt schon: Vielleicht war es gerade dort.
    assert _names(bench.places.known) == {"high.ngc", "flat"}
    # Läuft nur die Spindel warm, ändert sich nichts.
    before = bench.places
    bench.run("G4 P1\n", FLAT)
    assert bench.places == before


def test_what_nobody_knows_is_asked_once(bench: Bench) -> None:
    """Etwa nach einem Update, nach einem Stromausfall oder mit geänderten Achsen.

    # SAFETY: Auch schräg von ganz oben führt der Weg vielleicht durch etwas hindurch.
    """
    bench.places = WorkPlaces()
    slanted = f"G43\nG53 G0 Z0\nG0 X5 Y5 Z5\n{MILLS}"
    for text, asks in ((DOWN_FIRST, True), (slanted, True), (OVER_FIRST, False)):
        look = bench.look(text, FLAT, "flat")
        assert look.asks is asks, text
        assert all(meeting.place is None for meeting in look.work.meetings)
    bench.go_over(FLAT)
    assert not bench.look(DOWN_FIRST, FLAT, "flat").asks
    # Ohne Frage gestartet, weiß er danach immer noch nicht mehr.
    bench.run(OVER_FIRST, FLAT, "flat")
    assert not bench.places.is_complete
    bench.go(0.0, 0.0, 0.0)
    assert bench.run(DOWN_FIRST, FLAT, "flat").asks
    # Er hat nachgesehen. Ab jetzt zählt, was seither dazukommt.
    assert bench.places.is_complete
    bench.go(300.0, 200.0, 0.0)
    assert not bench.look(DOWN_FIRST, FLAT, "flat").asks
    # Wo ein Programm ohne Vorschau fräst, weiß niemand.
    assert bench.places.with_begun(None, Program("blind"), has_looked=False) == replace(
        bench.places, is_complete=False
    )


def test_by_hand_he_need_not_hit_it_exactly(bench: Bench) -> None:
    """Bis 5 mm neben seinem Teil ist er dort, und bis 2 mm neben einem freien Weg ist es noch
    derselbe.

    # SAFETY: Mehr nicht. Der Weg führte vielleicht 2 mm neben dem hohen Teil vorbei.
    """
    bench.places = WorkPlaces()
    for off_mm, asks in ((4.0, False), (6.0, True)):
        bench.go(200.0 - off_mm, 60.0 - off_mm, 0.0)
        assert bench.look(DOWN_FIRST, FLAT, "flat").asks is asks
    bench.places = WorkPlaces(is_complete=True)
    bench.go(z=0.0)
    bench.run(OVER_FIRST, HIGH, "high", name="high.ngc")
    bench.blocks.pop("high")
    bench.go(150.0, 90.0, 0.0)
    assert bench.run(DOWN_FIRST, FLAT, "flat").asks
    for off_mm, asks in ((1.9, False), (2.1, True)):
        bench.go(150.0, 90.0 - off_mm, 0.0)
        assert bench.look(DOWN_FIRST, FLAT, "flat").asks is asks


def test_an_unknown_way_may_lead_past_something(bench: Bench) -> None:
    """Weiß niemand, was auf dem Tisch steht, zählt jeder Weg bis zu seinem Teil, auch der von einem
    Platz der Maschine zurück."""
    bench.places = WorkPlaces()
    change = "G53 G0 X0 Y80\nT7 M6\nG43\n"
    for text, asks in (
        (f"{OVER_FIRST}G53 G0 Z0\n{change}G0 Z5\nG0 X9 Y9\n{MILLS}", True),
        (f"{OVER_FIRST}G53 G0 Z0\n{change}G0 X9 Y9\nG0 Z5\n{MILLS}", False),
        (f"{OVER_FIRST}G91\nG0 X9 Y9\nG90\n{MILLS}", False),
    ):
        look = bench.look(text, FLAT, "flat")
        assert look.asks is asks, text
        assert all(not meeting.is_early for meeting in look.work.meetings)


@pytest.mark.parametrize("between", ["", "G0 X0 Y0\n", "G0 Z20\n"])
def test_one_program_for_two_parts_passes_the_first_one_again(bench: Bench, between: str) -> None:
    """# SAFETY: Erst das hohe, dann das flache, und dazwischen fährt es nicht hoch. Mit dem anderen
    Nullpunkt liegt „Z5“ 40 mm tiefer, und das hohe steht noch da. So wird es leicht, wenn jemand
    zwei Programme hintereinander kopiert (B-325)."""
    there = f"{DOWN_FIRST}{between}G52 X140 Z-40\nG0 Z5\nG0 X5 Y5\n{MILLS}G52 X0 Z0\n"
    look = bench.look(there, HIGH, "high", "flat")
    assert look.hits == {"high": pytest.approx(35.0)}
    (first, *_) = look.work.meetings
    assert (first.is_own, first.is_done, first.is_early) == (True, True, False)
    assert first.leg.line == there[: there.index("G52")].count("\n") + 2
    assert first.deeper_mm == pytest.approx(40.0)
    assert first.place is not None and first.place.zero == (*HIGH.origin, 0.0)


@pytest.mark.parametrize("first", [DOWN_FIRST, "G43\nG0 Z5\nG0 X5 Y5\n"])
def test_a_height_from_one_zero_point_says_nothing_at_the_next(bench: Bench, first: str) -> None:
    """# SAFETY: Erst das flache oder gar nichts, dann das hohe. „G0 X5 Y5“ steht vor „G0 Z5“, und
    so fährt es 35 mm unter der Oberseite dorthin."""
    to_the_high = f"{first}G52 X-140 Z40\nG0 X5 Y5\nG0 Z5\n{MILLS}G53 G0 Z0\nG52 X0 Z0\n"
    bench.go_over(FLAT)
    look = bench.look(to_the_high, FLAT, "high", "flat")
    assert look.hits == {"high": pytest.approx(35.0)}
    (met, *_) = look.work.meetings
    assert (met.is_own, met.is_done) == (True, False)
    assert met.leg.line == first.count("\n") + 2
    assert met.deeper_mm == pytest.approx(40.0)


def test_the_first_of_two_parts_still_stands_after_the_second(bench: Bench) -> None:
    """# SAFETY: Erst das hohe, dann ganz oben zum flachen, und von dort schräg über das hohe zum
    Parkplatz."""
    text = (
        f"{DOWN_FIRST}G53 G0 Z0\nG52 X140 Z-40\nG0 X5 Y5\nG0 Z5\n{MILLS}"
        "G52 X0 Z0\nG53 G0 X0 Y80 Z-60\n"
    )
    look = bench.look(text, HIGH, "high", "flat")
    assert look.hits.keys() == {"high"}
    (met,) = look.work.meetings
    assert (met.is_done, met.leg.line) == (True, text.count("\n"))


def test_the_way_to_a_part_does_not_excuse_itself(bench: Bench) -> None:
    """# SAFETY: Beide Nullpunkte liegen auf dem Tisch. „Z25“ ist über dem flachen hoch genug, und
    so fährt es zum hohen, bevor es dort auf seine eigene Höhe steigt."""
    text = (
        "G43\nG0 Z25\nG0 X5 Y5\nG1 Z19 F600\nG1 X40\nG0 Z25\n"
        "G52 X-140\nG0 X5 Y5\nG0 Z65\nG1 Z59\nG1 X40\nG0 Z65\nG53 G0 Z0\nG52 X0\n"
    )
    table = replace(FLAT, origin=(200.0, 60.0, -150.0))
    bench.go_over(table)
    look = bench.look(text, table, "high", "flat")
    assert look.hits == {"high": pytest.approx(35.0)}
    (met, *_) = look.work.meetings
    assert (met.is_own, met.leg.line, met.deeper_mm) == (True, 8, pytest.approx(40.0))


def test_the_last_bit_of_the_way_shows_how_high_the_part_is(bench: Bench) -> None:
    """# SAFETY: „G91 G0 Z-20“ zählt von ganz oben, und das ist 10 mm tief im Teil. Erst danach
    steigt es auf Z65 und fährt so neben sein Teil. Höher kommt es später nur ganz oben."""
    table = Offsets(1, origin=(60.0, 60.0, -150.0))
    text = "G43\nG0 X5 Y5\nG91 G0 Z-50\nG90 G0 Z65\nG0 X-6 Y20\nG0 Z58\nG1 X66 F600\nG53 G0 Z0\n"
    bench.go_over(table)
    look = bench.look(text, table, "high")
    assert look.hits == {"high": pytest.approx(10.0)}
    (met,) = look.work.meetings
    assert (met.is_own, met.leg.line, met.deeper_mm) == (True, 3, pytest.approx(15.0))


def test_one_program_for_two_parts_may_ask_nothing(bench: Bench) -> None:
    """Fährt es dazwischen ganz hoch, oder ist das zweite höher, ist alles in Ordnung."""
    to_the_top = f"{DOWN_FIRST}G53 G0 Z0\nG52 X140 Z-40\nG0 X5 Y5\nG0 Z5\n{MILLS}G52 X0 Z0\n"
    to_the_high = f"{DOWN_FIRST}G52 X-140 Z40\nG0 Z5\nG0 X5 Y5\n{MILLS}G52 X0 Z0\n"
    for text, offsets in ((to_the_top, HIGH), (to_the_high, FLAT)):
        bench.places = WorkPlaces(is_complete=True)
        bench.go_over(offsets)
        look = bench.look(text, offsets, "high", "flat")
        assert not look.asks and not look.hits


def test_each_part_of_a_program_shows_its_own_height(bench: Bench) -> None:
    """Zum ersten kommt es von Z15 herunter und fährt darüber dann nur 5 mm hoch, so auch zum gleich
    hohen zweiten. Und dass es vom hohen zum flachen 45 mm darüber kommt, zeigt nicht, dass erst
    dort Luft ist."""
    twice = f"G43\nG0 Z15\nG0 X5 Y5\nG0 Z5\n{MILLS}G0 X5 Y35\nG1 Z-1\nG1 X40\nG0 Z5\n"
    bench.go_over(FLAT)
    look = bench.look(
        f"{twice}G52 X140\nG0 X5 Y5\n{MILLS}G53 G0 Z0\nG52 X0\n", FLAT, "flat", "behind"
    )
    assert not look.asks and not look.hits
    bench.go_over(HIGH)
    to_the_flat = f"{DOWN_FIRST}G52 X140 Z-40\nG0 X5 Y5\nG0 Z5\n{MILLS}G53 G0 Z0\nG52 X0 Z0\n"
    high, flat = bench.look(to_the_flat, HIGH, "high", "flat").work.places
    assert (high.free_above_mm, flat.free_above_mm) == (pytest.approx(-85.0), pytest.approx(-125.0))


def test_many_layers_and_copies_of_a_part_ask_nothing(bench: Bench) -> None:
    """Auch jede Lage mit G52 hat einen eigenen Nullpunkt, und ebenso jede Kopie in einem Nest."""
    layers = "".join(f"G52 Z-{z}\nG0 X5 Y5\nG0 Z5\nG1 Z-1 F600\nG1 X40\nG0 Z5\n" for z in range(5))
    copies = "".join(
        f"G52 X{x} Y{y}\nG0 X5 Y5\nG0 Z5\nG1 Z-1 F600\nG1 X12\nG0 Z5\n"
        for y in (0, 25)
        for x in (0, 15, 30, 45)
    )
    for text in (f"{layers}G53 G0 Z0\n", copies, copies + copies):
        bench.places = WorkPlaces(is_complete=True)
        bench.go_over(FLAT)
        for _ in range(2):
            look = bench.run(f"G43\n{text}G52 X0 Y0 Z0\n", FLAT, "flat")
            assert not look.asks and not look.hits


def test_who_zeroes_tells_of_a_part(bench: Bench) -> None:
    """# SAFETY: Beide sind neu genullt, zuletzt das hohe. Seit dem Einschalten lief noch nichts.
    Wie weit das Teil von der angetasteten Ecke aus reicht, weiß niemand."""
    bench.touch(63.0, 63.0, -90.0)
    bench.zero(HIGH)
    for x, y in ((63.0, 63.0), (90.0, 85.0), (0.0, 80.0)):
        bench.go(x, y, 0.0)
        assert bench.look(DOWN_FIRST, FLAT, "flat").asks, (x, y)
        assert not bench.look(DOWN_FIRST, HIGH, "high").asks
    bench.go_over(FLAT)
    assert not bench.look(DOWN_FIRST, FLAT, "flat").asks
    # Hat dort ein Programm gefräst, weiß er es, auch wenn es nicht zu Ende lief.
    bench.go_over(HIGH)
    bench.drive(bench.look(DOWN_FIRST, HIGH, "high"), "high.ngc", stops_after=2)
    bench.go(300.0, 200.0, 0.0)
    assert not bench.look(DOWN_FIRST, FLAT, "flat").asks


@pytest.mark.parametrize("lift_mm", [0.0, 20.0, math.inf])
@pytest.mark.parametrize(
    "text",
    [
        "G2 X0 Y0 Z-1 I6 J0 F600\nG0 Z5\n",
        "G1 Z-1 F600\nG1 X40\nG1 Y30\nG0 Z5\n",
        "G1 Z-1 F600\nG1 X40\nG0 Z5\n",
        "G0 Z5\nG1 Z-1 F600\nG1 X40\nG1 Y30\nG0 Z5\n",
        "G1 X20 Z-1 F600\nG1 X40\nG0 Z5\n",
    ],
)
def test_who_begins_where_he_has_zeroed_is_not_asked(
    bench: Bench, text: str, lift_mm: float
) -> None:
    """Hinfahren, X, Y und Z nullen, Start. Das Programm nennt X und Y vorher nicht, denn dort steht
    es schon."""
    for is_complete in (True, False):
        bench.places = WorkPlaces(is_complete=is_complete)
        bench.touch(*FLAT.origin[:2], -130.0)
        for axis in "xyz":
            assert bench.zero(FLAT, axis) == FLAT
        bench.go(z=min(0.0, bench.axes[2] + lift_mm))
        look = bench.look(f"G43\n{text}", FLAT, "flat")
        assert not look.asks and not look.hits
        assert not bench.run(f"G43\n{text}", FLAT, "flat").asks


def test_beginning_at_the_zero_point_does_not_excuse_everything(bench: Bench) -> None:
    """# SAFETY: Von dort im Eilgang hinab geht es ins Teil. Und wer von dort zum anderen
    Schraubstock fährt, ist da noch lange nicht."""
    for is_complete in (True, False):
        bench.places = WorkPlaces(is_complete=is_complete)
        bench.touch(*HIGH.origin[:2], -90.0)
        for axis in "xyz":
            bench.zero(HIGH, axis)
        for beside_mm, asks in ((0.0, True), (0.9, True), (-3.5, False)):
            bench.go(HIGH.origin[0] + beside_mm, HIGH.origin[1])
            for begins in ("", "G0 X0 Y0\n") if beside_mm == 0.0 else (f"G0 X{beside_mm} Y0\n",):
                text = f"G43\nG0 Z5\n{begins}G0 Z-15\nG1 X40 F600\nG0 Z5\n"
                look = bench.look(text, HIGH, "high")
                assert (look.asks, bool(look.hits)) == (asks, asks), (text, look.work.meetings)
    # Am Nullpunkt des hohen, und was sonst noch auf dem Tisch steht, weiß niemand.
    bench.places = WorkPlaces()
    bench.go(*HIGH.origin[:2], -90.0 + 50.0 + 5.0)
    to_the_flat = f"G43\nG0 Z6\nG52 X140 Z-40\nG0 Z45\nG0 X5 Y5\nG0 Z5\n{MILLS}G52 X0 Z0\n"
    assert bench.look(to_the_flat, HIGH, "flat").lines == [4, 5]
    # Einmal bestätigt, fragt es auch dann nicht, wenn er für das nächste Stück neu nullt.
    bench.places = WorkPlaces(is_complete=True)
    for asks in (True, False, False):
        bench.touch(*HIGH.origin[:2], -90.0)
        bench.zero(HIGH)
        text = "G43\nG0 Z5\nG0 X0 Y0\nG0 Z-15\nG1 X40 F600\nG0 Z5\n"
        assert bench.run(text, HIGH, "high").asks is asks


def test_zeroing_on_a_neighbour_leaves_it_on_the_table(bench: Bench) -> None:
    """# SAFETY: Er setzt Z für G55 mit der Spitze auf dem hohen Teil: „Z ist hier 40“. Das steht
    danach immer noch da."""
    _ran(bench)
    bench.touch(90.0, 75.0, -90.0)
    assert bench.zero(FLAT, "z", 40.0) == FLAT
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    assert _names(meeting.place for meeting in look.work.meetings) == {
        "high.ngc",
        None,
    }


def test_a_gauge_may_still_lie_on_the_part(bench: Bench) -> None:
    """# SAFETY: Er hat Z auf einem Endmaß von 50 mm genullt und es liegen lassen. „G0 Z5“ fährt
    genau dort hinein. Fräst das Programm erst einmal dort, liegt es nicht mehr da."""
    gauge = Block((205.0, 225.0), (70.0, 80.0), -80.0)
    bench.blocks["gauge"] = gauge
    bench.touch(215.0, 75.0, -80.0)
    offsets = bench.zero(replace(FLAT, origin=(200.0, 60.0, 0.0)), "z", 50.0)
    assert offsets == FLAT
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and "gauge" in look.hits
    del bench.blocks["gauge"]
    for _ in range(2):
        assert bench.run(DOWN_FIRST, FLAT, "flat").asks is bool(_ == 0)
    # Ohne Endmaß und auf Papier fragt niemand.
    for number in (0.0, 0.1):
        bench.places = WorkPlaces(is_complete=True)
        bench.touch(215.0, 75.0, -130.0 + number)
        bench.zero(FLAT, "z", number)
        assert not bench.look(DOWN_FIRST, FLAT, "flat").asks


def test_at_an_edge_nobody_learns_how_high_it_is(bench: Bench) -> None:
    """# SAFETY: Dort steht die Spitze tiefer als die Oberseite. Für das eigene Programm genügt das,
    für jedes andere nicht."""
    bench.touch(57.0, 80.0, -100.0)
    bench.zero(HIGH, "x", -3.0)
    (place,) = bench.places.known
    assert (place.free_above_mm, place.is_outlined, place.program) == (None, False, None)
    bench.go(z=0.0)
    assert not bench.look(DOWN_FIRST, HIGH, "high").asks
    (first, *_) = bench.look(DOWN_FIRST, FLAT, "flat").work.meetings
    assert first.deeper_mm is None
    # Mit Z weiß er es, und mit der nächsten Kante bleibt es dabei.
    bench.touch(63.0, 63.0, -90.0)
    bench.zero(HIGH)
    bench.touch(80.0, 57.0, -100.0)
    bench.zero(HIGH, "y", -3.0)
    assert {place.free_above_mm for place in bench.places.known} == {-89.0}
    assert sum(len(place.areas) for place in bench.places.known) == 3
    # Auf einer Stufe 20 mm unter dem Nullpunkt reicht das Teil wohl bis zu ihm.
    bench.touch(80.0, 80.0, -110.0)
    assert bench.zero(HIGH, "z", -20.0) == HIGH
    assert bench.places.known[-1].free_above_mm == -89.0


def test_zeroing_x_y_and_z_in_turn_is_one_part(bench: Bench) -> None:
    """So richtet jeder ein neues Teil ein. Nach X und nach Y liegt der Nullpunkt noch irgendwo, und
    davon blieb ein Teil übrig, das es nie gab und von dem niemand wusste, wie hoch es ist."""
    zero = replace(FLAT, origin=(0.0, 0.0, 0.0))
    for axis, at in (("x", (197.0, 80.0, -133.0)), ("y", (230.0, 57.0, -133.0))):
        bench.touch(*at)
        zero = bench.zero(zero, axis, -3.0)
        (place,) = bench.places.known
        assert (place.free_above_mm, place.is_outlined) == (None, False)
    bench.touch(230.0, 80.0, -130.0)
    zero = bench.zero(zero)
    (place,) = bench.places.known
    assert (place.zero, place.free_above_mm) == (zero_in(FLAT), -129.0)
    # Noch einmal X an der Kante: Wie hoch es ist, weiß er noch.
    bench.touch(197.0, 80.0, -133.0)
    bench.zero(zero, "x", -3.0)
    (place,) = bench.places.known
    assert place.free_above_mm == -129.0
    # Dann genauso das hohe, und beide Programme fragen, was sie fragen müssen.
    other = replace(HIGH, origin=(0.0, 0.0, 0.0))
    for axis, at in (("x", (57.0, 80.0, -93.0)), ("y", (90.0, 57.0, -93.0))):
        bench.touch(*at)
        other = bench.zero(other, axis, -3.0)
    bench.touch(90.0, 80.0, -90.0)
    bench.zero(other)
    assert [place.free_above_mm for place in bench.places.known] == [-129.0, -89.0]
    bench.go(z=0.0)
    assert not bench.look(DOWN_FIRST, HIGH, "high").asks
    found = bench.look(DOWN_FIRST, FLAT, "flat").work.meetings
    assert [meeting.deeper_mm for meeting in found] == [pytest.approx(36.0)] * 2


@pytest.mark.parametrize("stands_at", [(200.0, 60.0, -75.0), (150.0, 80.0, 0.0)])
def test_the_first_program_after_zeroing_is_no_question(
    bench: Bench, stands_at: tuple[float, float, float]
) -> None:
    """Er hat eben genullt, und das Programm nennt nirgends, wie hoch es fährt. Seine eigenen
    Schnitte liegen tiefer als die Stelle, an der die Spitze stand."""
    for text in (
        "G43\nG0 X5 Y5\nG1 Z-1 F600\nG1 X40\nG1 Y30\nG0 Z5\n",
        "G43\nG53 G0 Z0\nG0 X-10 Y5\nG0 Z-2\nG1 X50 F600\nG1 Y40\nG53 G0 Z0\n",
        "G43\nG0 X-10 Y5\nG1 Z-1 F600\nG1 X50\nG1 Z-2\nG1 X-10\nG1 Z-3\nG1 X50\nG0 Z5\n",
    ):
        bench.places = WorkPlaces(is_complete=True)
        bench.touch(203.0, 63.0, -130.0)
        bench.zero(FLAT)
        bench.go(*stands_at)
        look = bench.look(text, FLAT, "flat")
        assert (look.lines, look.hits) == ([], {})


def test_after_zeroing_even_many_slots_are_no_question(bench: Bench) -> None:
    """Zu jeder Nut kommt es neben dem Teil im Eilgang herunter, einmal links und einmal rechts,
    tiefer als die Spitze beim Nullen stand. Ab der dreißigsten galten die Wege dorthin als einer,
    der irgendwo liegt, auch dazwischen."""
    bench.blocks = {"flat": Block((200.0, 360.0), (60.0, 300.0), -130.0)}
    slots = "".join(
        f"G0 X{(-6, 166)[n % 2]} Y{15 + 6 * n}\nG0 Z-2\nG1 X{(10, 150)[n % 2]} F600\nG0 Z5\n"
        for n in range(_MOST_LEGS + 5)
    )
    bench.touch(230.0, 63.0, -130.0)
    bench.zero(FLAT)
    bench.go(z=0.0)
    look = bench.look(f"G43\nG0 Z5\n{slots}", FLAT, "flat")
    assert not look.asks and not look.hits


def test_a_part_that_is_zeroed_again_is_still_one(bench: Bench) -> None:
    _ran(bench)
    (before,) = bench.places.known
    bench.touch(63.0, 63.0, -91.0)
    lower = bench.zero(HIGH)
    (after,) = bench.places.known
    assert (after.free_above_mm, after.solid_until_mm, after.program) == (-90.0, None, None)
    assert after.is_outlined
    assert {(one.x, one.y) for one in before.areas} <= {(one.x, one.y) for one in after.areas}
    bench.run(DOWN_FIRST, lower, "high", name="high.ngc")
    (again,) = bench.places.known
    assert (_names([again]), again.free_above_mm) == ({"high.ngc"}, -86.0)
    # Weit daneben ist es ein anderes, und das erste steht vielleicht noch da.
    bench.touch(205.0, 65.0, -130.0)
    bench.zero(replace(HIGH, origin=(200.0, 60.0, -91.0)))
    assert len(bench.places.known) == 2


# ---- Was das Nullen verrät und was nicht ---------------------------------------------------------


def _set_up(bench: Bench, offsets: Offsets, block: Block, order: str = "xyz") -> Offsets:
    """Richte ein Teil ein wie ein Mensch: links, vorn und oben berühren, jedes Mal von ganz oben.
    Der Nullpunkt liegt dann vorn links und obenauf."""
    radius_mm = bench.tool.diameter_mm / 2
    spots = {
        "x": (block.x[0] - radius_mm, block.y[0] + 15.0, block.top_mm - 5.0),
        "y": (block.x[0] + 20.0, block.y[0] - radius_mm, block.top_mm - 5.0),
        "z": (block.x[0] + 20.0, block.y[0] + 15.0, block.top_mm),
    }
    for axis in order:
        bench.go(z=0.0)
        bench.touch(*spots[axis])
        offsets = bench.zero(offsets, axis, 0.0 if axis == "z" else -radius_mm)
    bench.go(z=0.0)
    return offsets


CONTOUR = (
    "G43\nG53 G0 Z0\nG0 X-4 Y-4\nG0 Z5\nG1 Z-3 F600\nG1 Y54\nG1 X64\nG1 Y-4\nG1 X-4\nG0 Z5\n"
    "G53 G0 Z0\n"
)


def _holes(*places: tuple[float, float]) -> str:
    """Bohre an diesen Stellen, wie es das Wiki rät: erst ganz oben über das Teil."""
    first, *_ = places
    drills = "".join(f"G0 X{x} Y{y}\nG1 Z-4 F200\nG0 Z5\n" for x, y in places)
    return f"G43\nG53 G0 Z0\nG0 X{first[0]} Y{first[1]}\nG0 Z5\n{drills}G53 G0 Z0\n"


@pytest.mark.parametrize("order", ["xyz", "yxz", "zxy"])
@pytest.mark.parametrize("gap_mm", [15.0, 25.0, 45.0])
@pytest.mark.parametrize("first", [CONTOUR, _holes((10, 10), (50, 10), (50, 40))])
def test_with_only_one_zero_point_the_high_one_beside_still_stands(
    bench: Bench, order: str, gap_mm: float, first: str
) -> None:
    """# SAFETY: Er benutzt nur G54. Das hohe Teil ist fertig und bleibt stehen, daneben spannt er
    ein flaches und nullt neu. Dessen zweites Stück fährt vom Parkplatz durch das hohe (B-327)."""
    bench.blocks = {"high": BLOCKS["high"]}
    left = 120.0 + gap_mm
    flat = bench.blocks["flat"] = Block((left, left + 60.0), (60.0, 110.0), -130.0)
    high = _set_up(bench, Offsets(1), bench.blocks["high"])
    assert not bench.run(first, high, "high", name="high.ngc").asks
    offsets = _set_up(bench, high, flat, order)
    assert offsets.origin == pytest.approx((left, 60.0, -130.0))
    assert not bench.run(OVER_FIRST + PARKS, offsets, "flat", name="flat.ngc").asks
    look = bench.look(DOWN_FIRST, offsets, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


@pytest.mark.parametrize("order", ["xyz", "zxy", "zyx", "xzy"])
def test_in_which_order_he_zeroes_makes_no_difference(bench: Bench, order: str) -> None:
    """Zuerst Z, dann X und Y: Danach liegt der Nullpunkt woanders als bei der ersten Berührung. Der
    Dialog hielt sie für ein fremdes Teil und fragte, sobald das Programm weniger als 1 mm über
    seinem eigenen fuhr."""
    offsets = _set_up(bench, Offsets(1), bench.blocks["flat"], order)
    assert offsets.origin == pytest.approx(FLAT.origin)
    low = _holes((12, 12), (45, 30), (12, 30)).replace("Z5", "Z0.4")
    look = bench.look(low, offsets, "flat")
    assert not look.asks and not look.hits
    # SAFETY: Für ein Programm in einem anderen System ist es ein fremdes Teil, auch wenn dort
    # derselbe Wert in Z steht. Wie hoch es ist, weiß er aus der Berührung in Z.
    bench.go(170.0, 80.0, 0.0)
    assert not bench.look(OVER_FIRST.replace("Z5", "Z0.4"), BEHIND, "behind").asks
    look = bench.look(DOWN_FIRST.replace("Z5", "Z0.4"), BEHIND, "behind")
    assert look.asks and {meeting.deeper_mm is not None for meeting in look.work.meetings} == {True}
    # Hat daran ein Programm gefräst, ist es ein Teil, und wie weit es etwa reicht, ist bekannt.
    bench.run(_holes((40, 40), (45, 45)), offsets, "flat", name="far.ngc")
    (place,) = bench.places.known
    assert place.is_outlined and _names([place]) == {"far.ngc"}


@pytest.mark.parametrize("order", ["xyz", "zxy", "zyx"])
def test_what_he_has_just_touched_counts_more_than_the_last_program(
    bench: Bench, order: str
) -> None:
    """Das vorige Programm begann seine Rampe 1 mm über dem Teil. Dazwischen hat er am selben System
    ein anderes eingerichtet. Jetzt berührt er dieses wieder und weiß es genau."""
    offsets = _set_up(bench, Offsets(1), bench.blocks["flat"])
    ramp = OVER_FIRST.replace("G1 Z-1 F600\n", "G1 X9 Z1 F600\nG1 X12 Z-1\n")
    assert not bench.run(ramp, offsets, "flat", name="ramp.ngc").asks
    assert bench.places.known[-1].top_mm == pytest.approx(-128.0)
    offsets = _set_up(bench, offsets, bench.blocks["behind"])
    _set_up(bench, offsets, bench.blocks["flat"], order)
    assert bench.places.known[-1].top_mm == pytest.approx(-130.0)


@pytest.mark.parametrize("order", ["xyz", "yxz", "zxy", "zyx"])
@pytest.mark.parametrize("gap_mm", [12.0, 30.0, 140.0])
@pytest.mark.parametrize(
    ("is_finished", "before"), [(False, "xyz"), (False, "xzy"), (True, "xyz"), (True, "zyx")]
)
def test_who_changes_his_mind_leaves_the_first_part_there(
    bench: Bench, order: str, gap_mm: float, is_finished: bool, before: str
) -> None:
    """# SAFETY: Er benutzt nur G54. Das hohe ist schon genullt, vielleicht nach dem letzten Lauf
    noch einmal, da nimmt er zuerst das flache daneben. Vorn stehen beide an derselben Leiste. Galt
    das hohe damit als dasselbe Teil, war es vergessen."""
    offsets = _set_up(bench, Offsets(1), bench.blocks["high"], before)
    if is_finished:
        bench.run(CONTOUR, offsets, "high", name="high.ngc")
        offsets = _set_up(bench, offsets, bench.blocks["high"], "z")
    bench.blocks["flat"] = Block((120.0 + gap_mm, 180.0 + gap_mm), (60.0, 110.0), -130.0)
    offsets = _set_up(bench, offsets, bench.blocks["flat"], order)
    bench.go(0.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, offsets, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    # Von seinem eigenen Platz aus fragt nichts.
    bench.go(*(offsets.origin[at] + 20.0 for at in (0, 1)), 0.0)
    assert not bench.run(DOWN_FIRST, offsets, "flat", name="flat.ngc").asks
    bench.go(0.0, 80.0, 0.0)
    assert bench.look(DOWN_FIRST, offsets, "flat").asks


def test_z_at_the_wrong_part_tells_of_that_one_too(bench: Bench) -> None:
    """# SAFETY: Das flache ist in G54 genullt. Er setzt Z noch einmal, aber versehentlich auf dem
    hohen, merkt es und setzt es auf dem flachen richtig. Wie hoch das hohe ist, hat er gezeigt."""
    offsets = _set_up(bench, Offsets(1), bench.blocks["flat"])
    offsets = _set_up(bench, offsets, bench.blocks["high"], "z")
    bench.touch(205.0, 65.0, -130.0)
    offsets = bench.zero(offsets)
    assert offsets.origin == pytest.approx(FLAT.origin)
    assert {place.free_above_mm for place in bench.places.known} == {-89.0, -129.0}
    bench.go(0.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, offsets, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


@pytest.mark.parametrize("order", ["xyz", "zxy"])
@pytest.mark.parametrize(("gap_mm", "wide_mm"), [(12.0, 60.0), (20.0, 60.0), (20.0, 22.0)])
def test_a_face_mill_goes_far_beyond_its_part(
    bench: Bench, order: str, gap_mm: float, wide_mm: float
) -> None:
    """# SAFETY: Das hohe ist mit einem Messerkopf von 40 mm plangefräst. Dessen Bahn reicht bis
    über den Platz daneben, und dort nullt er jetzt das flache. Das hohe steht trotzdem noch da."""
    bench.blocks = {"high": BLOCKS["high"]}
    left = 120.0 + gap_mm
    flat = bench.blocks["flat"] = Block((left, left + wide_mm), (60.0, 110.0), -130.0)
    high = _set_up(bench, Offsets(1), bench.blocks["high"])
    bench.tool = ToolData(10, 50.0, 40.0)
    rows = "G1 X80\nG1 Y40\nG1 X-25\n"
    face = f"G43\nG53 G0 Z0\nG0 X-25 Y10\nG0 Z5\nG1 Z-1 F600\n{rows}G0 Z5\nG53 G0 Z0\n"
    assert not bench.run(face, high, "high", name="face.ngc").asks
    bench.tool = ToolData(5, 50.0, 6.0)
    assert not bench.run(CONTOUR, high, "high", name="contour.ngc").asks
    offsets = _set_up(bench, high, flat, order)
    slot = f"G0 X3 Y5\nG1 Z-1 F600\nG1 X{wide_mm - 4}\nG1 Y40\nG0 Z5\n"
    # Bei 12 mm fuhr der Messerkopf auch dort, wo es jetzt fräst. Die Kontur zeigt aber, wo das hohe
    # wirklich endet (B-357).
    first = bench.run(f"G43\nG53 G0 Z0\nG0 X3 Y5\nG0 Z5\n{slot}{PARKS}", offsets, "flat")
    assert not first.asks and not first.hits
    look = bench.look(f"G43\nG0 Z5\n{slot}", offsets, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


@pytest.mark.parametrize("order", ["xyz", "zxy", "xzy"])
def test_who_zeroes_on_the_table_has_not_touched_the_top(bench: Bench, order: str) -> None:
    """# SAFETY: Am hohen nullt er X und Y an den Kanten und Z daneben auf dem Tisch. So hoch wie
    der Tisch ist das Teil nicht, denn an den Kanten stand die Spitze höher (B-328)."""
    beside = {"x": (57.0, 75.0, -95.0), "y": (80.0, 57.0, -95.0), "z": (40.0, 40.0, -150.0)}
    table = Offsets(1, origin=(60.0, 60.0, 0.0))
    for axis in order:
        bench.go(z=0.0)
        bench.touch(*beside[axis])
        table = bench.zero(table, axis, 0.0 if axis == "z" else -3.0)
    assert table.origin == (60.0, 60.0, -150.0)
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    assert look.work.meetings[0].deeper_mm is None
    # Für sein eigenes Programm ist das keine Frage.
    assert not bench.look(_raised(DOWN_FIRST, 60.0), table, "high").asks


@pytest.mark.parametrize("order", ["xyz", "zxy"])
@pytest.mark.parametrize("number", [0.0, -45.0])
def test_who_sights_x_and_y_from_above_has_touched_no_edge(
    bench: Bench, order: str, number: float
) -> None:
    """Mit einem Laserkreuz oder nach Augenmaß steht die Spitze 60 mm über der Ecke. So hoch ist das
    Teil deshalb nicht, und sein Programm fährt 5 mm darüber."""
    offsets, corner = Offsets(1), HIGH.origin
    for axis in order:
        bench.go(z=0.0)
        at = {
            "x": (corner[0] + number, corner[1], -30.0),
            "y": (corner[0], corner[1] + number, -30),
        }
        bench.touch(*at.get(axis, (80.0, 80.0, corner[2])))
        offsets = bench.zero(offsets, axis, 0.0 if axis == "z" else number)
    assert offsets.origin == pytest.approx(corner)
    assert not bench.look(DOWN_FIRST, offsets, "high").asks
    # SAFETY: Vielleicht hat er Z auf dem Tisch genullt. Bis dort ein Programm fräst, weiß niemand,
    # wie hoch das Teil ist.
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits.keys() == {"high"}


def test_whoever_takes_a_zero_point_back_has_touched_something_else(bench: Bench) -> None:
    """# SAFETY: An der Kante des hohen drückt er Z statt X und nimmt es gleich zurück. Seine
    Oberseite war das nicht (B-329)."""
    _ran(bench)
    bench.go(z=0.0)
    bench.touch(57.0, 75.0, -120.0)
    bench.zero(HIGH, "z")
    bench.take_back(HIGH)
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    assert not bench.look(DOWN_FIRST, HIGH, "high").asks
    # Was Programme gezeigt haben, gilt weiter, und in den anderen auch, was dort berührt ist.
    bench.places = WorkPlaces(is_complete=True)
    _ran(bench)
    bench.go(z=0.0)
    bench.touch(203.0, 63.0, -130.0)
    bench.zero(replace(HIGH, origin=(200.0, 60.0, -90.0)), "z")
    bench.take_back(HIGH)
    assert [place.free_above_mm for place in bench.places.known] == [-85.0, None]
    bench.touch(203.0, 63.0, -130.0)
    bench.zero(FLAT)
    before = bench.places
    bench.take_back(HIGH)
    assert bench.places == before


@pytest.mark.parametrize(
    "mills",
    [
        "G0 X-4 Y-4\nG0 Z3\nG1 Y54 F600\nG1 X64\nG1 Y-4\nG1 X-4\n",
        "G0 X-4 Y20\nG0 Z20\nG1 X64 F600\n",
    ],
)
def test_a_free_way_ends_at_a_part_whose_top_nobody_knows(bench: Bench, mills: str) -> None:
    """# SAFETY: Das hohe ist weg, und er bestätigt den Weg durch seinen Platz. Später steht dort
    ein neues, gefräst wird es in voller Tiefe neben dem Teil, und genullt ist auf dem Tisch. Wie
    hoch es ist, zeigt dann nichts (B-330)."""
    _ran(bench)
    high = bench.blocks.pop("high")
    bench.go(90.0, 80.0, 0.0)
    assert bench.run(DOWN_FIRST, FLAT, "flat", name="flat.ngc").asks
    bench.go(90.0, 80.0, 0.0)
    assert not bench.look(DOWN_FIRST, FLAT, "flat").asks
    bench.blocks["high"] = high
    table = Offsets(1, origin=(60.0, 60.0, -150.0))
    bench.go(z=0.0)
    bench.run(f"G43\nG53 G0 Z0\n{mills}G53 G0 Z0\n", table, "high", name="new.ngc")
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_without_a_length_the_next_cutter_may_be_longer(bench: Bench) -> None:
    """# SAFETY: T8 hat in der Tabelle keine Länge. Er spannt einen Fräser, der 20 mm länger ist,
    und nullt nur G55 neu. Was mit dem vorigen gemessen ist, sagt nichts mehr (B-331)."""
    without = DOWN_FIRST.replace("G43\n", "")
    bench.tool = ToolData(8, 0.0, 6.0)
    bench.touch(63.0, 63.0, -90.0)
    bench.zero(HIGH)
    bench.run(without, HIGH, "high")
    # An einer Kante steckt noch derselbe.
    bench.touch(197.0, 80.0, -135.0)
    bench.zero(FLAT, "x", -3.0)
    assert bench.places.known[0].free_above_mm == -85.0
    above = DrivenWay(Program("other"), Leg(1, (0.0, 0.0, -9.0), (9.0, 0.0, -9.0), 3.0, tool=8))
    bench.places = replace(bench.places, free_ways=(above,))
    bench.touch(203.0, 63.0, -130.0)
    bench.zero(FLAT)
    high, flat = bench.places.known
    assert (high.free_above_mm, high.solid_until_mm, high.top_mm) == (None, None, None)
    assert (flat.free_above_mm, bench.places.free_ways) == (-129.0, ())
    # Mit einer Länge in der Tabelle sind alle Höhen die der Spitze.
    bench.places = WorkPlaces(is_complete=True)
    bench.tool = ToolData(5, 50.0, 6.0)
    _ran(bench)
    bench.touch(203.0, 63.0, -130.0)
    bench.zero(FLAT)
    assert bench.places.known[0].free_above_mm == -85.0


def test_two_parts_zeroed_in_one_go_are_zeroed_with_one_cutter(bench: Bench) -> None:
    """Zwei Schraubstöcke, und kein Werkzeug hat eine Länge. Er nullt beide gleich nacheinander, vor
    jedem Paar. Dazwischen wechselt niemand den Fräser."""
    bench.tool = ToolData(8, 0.0, 6.0)
    bench.blocks["flat"] = replace(bench.blocks["flat"], top_mm=-90.0)
    without = DOWN_FIRST.replace("G43\n", "")
    first, second = Offsets(1), Offsets(2)
    for _ in range(3):
        first = _set_up(bench, first, bench.blocks["high"])
        second = _set_up(bench, second, bench.blocks["flat"])
        bench.go(90.0, 80.0, 0.0)
        assert not bench.run(without, second, "flat", name="second.ngc").asks
        bench.go(z=0.0)
        assert not bench.run(without, first, "high", name="first.ngc").asks
    # SAFETY: Nach einem Lauf vielleicht schon, und auch, wenn er am selben noch einmal nullt.
    for again in ("a program", "one without a preview", "zeroing", "a restart"):
        bench.places = WorkPlaces(is_complete=True)
        first = _set_up(bench, first, bench.blocks["high"])
        if again == "a program":
            bench.run(f"G53 G0 Z0\n{without}", replace(BEHIND, system=4), "behind")
        elif again == "one without a preview":
            bench.places = bench.places.with_begun(None, Program("blind"), has_looked=False)
        elif again == "zeroing":
            _set_up(bench, second, bench.blocks["flat"])
        else:
            bench.places = WorkPlaces.from_document(json.loads(json.dumps(asdict(bench.places))))
        second = _set_up(bench, second, bench.blocks["flat"])
        (place,) = [one for one in bench.places.known if one.system == 1]
        assert place.free_above_mm is None, again
    # Ein fertiges Teil ist davor gemessen, auch wenn er in seinem System eben neu genullt hat, und
    # auch, wenn er das mit einem anderen Werkzeug tat.
    for tool in (bench.tool, ToolData(5, 50.0, 6.0)):
        bench.places, eight = WorkPlaces(is_complete=True), bench.tool
        first = _set_up(bench, first, bench.blocks["high"])
        bench.run(without, first, "high", name="done.ngc")
        bench.tool = tool
        first = _set_up(bench, first, bench.blocks["behind"])
        bench.tool = eight
        _set_up(bench, second, bench.blocks["flat"])
        heights = {place.program and place.system: place for place in bench.places.known}
        assert heights[1].free_above_mm is None, tool
        assert len(bench.places.known) == 3
    bench.places = WorkPlaces(is_complete=True)
    first = _set_up(bench, first, bench.blocks["high"])
    first = _set_up(bench, first, bench.blocks["flat"])
    assert [place.free_above_mm for place in bench.places.known] == [None, pytest.approx(-89.0)]
    # Wer sich vertippt, es zurücknimmt und neu nullt, hat noch denselben.
    bench.places = WorkPlaces(is_complete=True)
    first = _set_up(bench, first, bench.blocks["high"])
    _set_up(bench, second, bench.blocks["flat"], "z")
    bench.take_back(second)
    _set_up(bench, second, bench.blocks["flat"], "z")
    (place,) = [one for one in bench.places.known if one.system == 1]
    assert place.free_above_mm == pytest.approx(-89.0)


@pytest.mark.parametrize("order", ["xyz", "z", "zxy"])
@pytest.mark.parametrize(
    "before",
    [CONTOUR, _holes((8, 40), (30, 25), (52, 8)), _holes((8, 40), (30, 25), (57, 47), (57, 4))],
)
def test_a_flatter_part_in_the_same_vice_is_no_question(
    bench: Bench, order: str, before: str
) -> None:
    """Einzelstücke: Jedes Teil ist ein anderes und bekommt mehrere kleine Programme. Ist das neue
    flacher, galten die alten Bohrungen weiter, und jedes davon fragte ohne Grund (B-332)."""
    bench.blocks = {"part": Block((60.0, 120.0), (60.0, 110.0), -100.0)}
    offsets = _set_up(bench, Offsets(1), bench.blocks["part"])
    assert not bench.run(before, offsets, "part", name="before.ngc").asks
    bench.blocks["part"] = Block((60.0, 130.0), (60.0, 105.0), -115.0)
    offsets = _set_up(bench, offsets, bench.blocks["part"], order)
    for name, places in {
        "near.ngc": ((12, 12), (25, 20)),
        "a.ngc": ((12, 12), (45, 30)),
        "b.ngc": ((60, 38), (20, 30)),
        "c.ngc": ((35, 10), (35, 35), (5, 20)),
    }.items():
        look = bench.run(_holes(*places), offsets, "part", name=name)
        assert not look.asks and not look.hits
    assert not bench.run(CONTOUR, offsets, "part", name="d.ngc").asks


def test_on_a_long_plate_he_zeroes_only_at_one_end(bench: Bench) -> None:
    """Eine Platte nach der anderen, die nächste ist 15 mm flacher. Genullt ist links, gebohrt wird
    auch 280 mm weiter rechts, dort wo schon die vorige ihre Bohrung hatte."""
    bench.blocks = {"plate": Block((60.0, 360.0), (60.0, 110.0), -100.0)}
    offsets = _set_up(bench, Offsets(1), bench.blocks["plate"])
    drills = _holes((8, 8), (280, 40))
    assert not bench.run(drills, offsets, "plate", name="plate.ngc").asks
    bench.blocks["plate"] = replace(bench.blocks["plate"], top_mm=-115.0)
    offsets = _set_up(bench, offsets, bench.blocks["plate"], "z")
    assert not bench.look(drills, offsets, "plate").asks


def test_an_edge_counts_only_with_the_same_tool(bench: Bench) -> None:
    """T8 und T9 haben keine Länge. Ihre Höhen sind die der Spindelnase, und wie weit sie darunter
    reichen, weiß niemand."""
    bench.tool = ToolData(8, 0.0, 6.0)
    bench.touch(197.0, 80.0, -80.0)
    offsets = bench.zero(FLAT, "x", -3.0)
    # Mit einem Werkzeug, dessen Länge bekannt ist, sind es die der Spitze.
    bench.tool = ToolData(5, 50.0, 6.0)
    bench.go(z=0.0)
    assert not bench.look(OVER_FIRST, offsets, "flat").asks
    bench.tool = ToolData(9, 0.0, 6.0)
    bench.touch(203.0, 63.0, -100.0)
    bench.zero(offsets)
    (place,) = bench.places.known
    assert (place.free_above_mm, place.tool, place.edge_mm) == (-99.0, 9, None)


def test_a_new_corner_is_another_part_at_the_same_height(bench: Bench) -> None:
    """# SAFETY: Am ersten Teil fuhr das Programm wegen seiner Spannpratzen 15 mm darüber. Er setzt
    G54 in X an das gleich hohe zweite, und Z bleibt, wie es war."""
    bench.run(DOWN_FIRST.replace("Z5", "Z15"), FLAT, "flat", name="first.ngc")
    bench.go(z=0.0)
    second = replace(FLAT, origin=(340.0, 60.0, -130.0))
    bench.go(170.0, 80.0, 0.0)
    (first, *_) = bench.look(DOWN_FIRST, second, "behind").work.meetings
    assert first.deeper_mm == pytest.approx(10.0)


def test_an_edge_in_g54_does_not_belong_to_a_part_in_g55(bench: Bench) -> None:
    """# SAFETY: In G54 ist erst X genullt, und wie hoch das Teil ist, weiß noch niemand. Dann
    richtet er daneben eines in G55 ein. Das erste steht weiter da."""
    bench.touch(57.0, 80.0, -95.0)
    bench.zero(Offsets(1), "x", -3.0)
    offsets = _set_up(bench, Offsets(2), bench.blocks["flat"])
    assert [place.system for place in bench.places.known] == [1, 2]
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, offsets, "flat")
    assert look.asks and look.hits.keys() == {"high"}


def test_the_last_part_ends_where_the_next_one_stands(bench: Bench) -> None:
    """Vom selben Nullpunkt aus war nur weit rechts gefräst. Jetzt steht am Nullpunkt ein flaches,
    und Z ist dafür getippt. Durch das hindurch reicht das rechte nicht (B-357)."""
    bench.blocks["flat"] = replace(bench.blocks["high"], top_mm=-130.0)
    bench.blocks["high"] = replace(bench.blocks["flat"], x=(260.0, 320.0), top_mm=-90.0)
    bench.run(_holes((210, 10), (240, 30)), HIGH, "high", name="right.ngc")
    left = replace(HIGH, origin=(60.0, 60.0, -130.0))
    assert not bench.run(OVER_FIRST, left, "flat", name="left.ngc").asks
    bench.go_over(left)
    look = bench.look(_holes((10, 10), (50, 30)), left, "flat")
    assert not look.asks and not look.hits


def test_who_forgets_x_and_y_mills_at_the_old_part(bench: Bench) -> None:
    """# SAFETY: Er nullt am neuen, flacheren Teil nur Z. X und Y zählen noch von der Ecke des
    hohen, und das steht 140 mm daneben auf dem Tisch. Das Programm läuft also dort."""
    for before in (OVER_FIRST, _holes((8, 8), (50, 8)), _holes((52, 45))):
        bench.places = WorkPlaces(is_complete=True)
        high = _set_up(bench, Offsets(1), bench.blocks["high"])
        assert not bench.run(before, high, "high", name="high.ngc").asks
        wrong = _set_up(bench, high, bench.blocks["flat"], "z")
        assert wrong.origin == pytest.approx((60.0, 60.0, -130.0))
        for text in (OVER_FIRST, _holes((12, 12), (30, 20))):
            look = bench.look(text, wrong, "flat")
            assert look.asks and look.hits["high"] >= 35.0


@pytest.mark.parametrize("order", ["x", "xy"])
def test_who_forgets_z_comes_too_low(bench: Bench, order: str) -> None:
    """# SAFETY: Das neue Teil im Schraubstock ist 15 mm höher als das vorige. Er nullt X und Y neu
    und vergisst Z. An der Kante stand die Spitze aber schon höher, als das Programm fahren will."""
    bench.blocks = {"part": Block((60.0, 120.0), (60.0, 110.0), -115.0)}
    offsets = _set_up(bench, Offsets(1), bench.blocks["part"])
    assert not bench.run(OVER_FIRST, offsets, "part", name="before.ngc").asks
    bench.blocks["part"] = Block((62.0, 125.0), (61.0, 110.0), -100.0)
    offsets = _set_up(bench, offsets, bench.blocks["part"], order)
    look = bench.look(OVER_FIRST, offsets, "part")
    assert look.hits == {"part": pytest.approx(10.0)}
    (met,) = look.work.meetings
    assert (met.leg.line, met.deeper_mm) == (5, pytest.approx(5.0))
    # Weiß er es besser, fragt der Dialog nur einmal. Und mit Z ist alles in Ordnung.
    places = bench.places
    bench.drive(look, "after.ngc")
    assert not bench.look(OVER_FIRST, offsets, "part").asks
    bench.places = places
    offsets = _set_up(bench, offsets, bench.blocks["part"], "z")
    assert not bench.look(OVER_FIRST, offsets, "part").asks


def test_a_new_part_in_one_vice_leaves_the_other_vice_alone(bench: Bench) -> None:
    """# SAFETY: Ein Nullpunkt für zwei Schraubstöcke. Links kommt ein flacheres hinein, und er
    nullt daran. Rechts steht noch das vorige."""
    both = f"{DOWN_FIRST}G0 X145 Y5\nG1 Z-1\nG1 X180\nG0 Z5\nG53 G0 Z0\n"
    bench.blocks["right"] = replace(BLOCKS["flat"], top_mm=-90.0)
    del bench.blocks["flat"]
    offsets = _set_up(bench, Offsets(1), bench.blocks["high"])
    assert not bench.run(both, offsets, "high", "right", name="both.ngc").asks
    bench.blocks["high"] = Block((60.0, 120.0), (60.0, 110.0), -130.0)
    offsets = _set_up(bench, offsets, bench.blocks["high"])
    assert not bench.run(OVER_FIRST, offsets, "high", name="new.ngc").asks
    bench.go(300.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, offsets, "high")
    assert look.asks and look.hits == {"right": pytest.approx(35.0)}


# ---- Große Teile von gestern, kleine von heute ---------------------------------------------------


@pytest.mark.parametrize(
    ("hole", "left"),
    [
        (
            ((4, 6), (3, 5)),
            [((0, 4), (0, 9)), ((6, 9), (0, 9)), ((4, 6), (0, 3)), ((4, 6), (5, 9))],
        ),
        (((-5, 6), (-5, 20)), [((6, 9), (0, 9))]),
        (((4, 20), (-5, 5)), [((0, 4), (0, 9)), ((4, 9), (5, 9))]),
        (((-1, 10), (-1, 10)), []),
        # Daneben, auf allen vier Seiten.
        (((10, 20), (3, 5)), [((0, 9), (0, 9))]),
        (((-9, -1), (3, 5)), [((0, 9), (0, 9))]),
        (((4, 6), (10, 20)), [((0, 9), (0, 9))]),
        (((4, 6), (-9, -1)), [((0, 9), (0, 9))]),
    ],
)
def test_what_is_left_of_a_rectangle(hole: Any, left: Any) -> None:
    whole = Area((0.0, 9.0), (0.0, 9.0))
    assert whole.minus(Area(*hole)) == [Area(*one) for one in left]
    # Von einer Stelle bleibt alles oder nichts.
    assert Area((5.0, 5.0), (4.0, 4.0)).minus(Area((4.0, 6.0), (3.0, 5.0))) == []


@pytest.mark.parametrize(
    ("area", "overrun", "inside"),
    [
        (((0, 100), (0, 100)), (40, 40), ((40, 60), (40, 60))),
        # Kürzer, als er breit ist: Die Bahnen liegen auf dem Teil.
        (((0, 100), (0, 80)), (40, 40), ((40, 60), (0, 80))),
        (((0, 0), (0, 100)), (40, 40), ((0, 0), (40, 60))),
        # Er läuft nur in X über, und dann nur in Y.
        (((0, 100), (0, 90)), (40, 0), ((40, 60), (0, 90))),
        (((0, 100), (0, 90)), (0, 40), ((0, 100), (40, 50))),
    ],
)
def test_a_face_mill_runs_over_at_both_ends(area: Any, overrun: Any, inside: Any) -> None:
    assert Area(*area).without_overrun(overrun) == Area(*inside)


@pytest.mark.parametrize(
    ("passes", "overrun"),
    [
        # Bahnen in X, und quer dazu Schritte von 20 mm. Und dasselbe in Y.
        ("G1 X100\nG1 Y20\nG1 X0\nG1 Y40\nG1 X100\nG1 Y60\nG1 X0\n", (20, 0)),
        ("G1 Y100\nG1 X20\nG1 Y0\nG1 X40\nG1 Y100\nG1 X60\nG1 Y0\n", (0, 20)),
        # Eine Bahn aus vielen kurzen Stücken, wie sie manches CAM schreibt.
        ("".join(f"G1 X{x}\n" for x in range(5, 105, 5)), (20, 0)),
        # Außen herum, schräg und im Bogen.
        ("G1 X100\nG1 Y100\nG1 X0\nG1 Y0\n", (20, 20)),
        ("G1 X100 Y60\nG1 X90 Y70\nG1 X0 Y20\n", (20, 20)),
        ("G3 X0 Y0 I50 J50\n", (20, 20)),
        # Jede Bahn ist kürzer, als der Fräser breit ist, auch wenn alles zusammen länger ist.
        ("G1 X30\nG1 Y30\nG1 X0\nG1 Y60\nG1 X30\n", (0, 0)),
        # Kaum schräg läuft er nur in einer Richtung über.
        ("G1 X100 Y5\n", (20, 0)),
        # Zwei Bahnen in X mit einem Bogen dazwischen.
        ("G1 X100\nG3 X100 Y20 I0 J10\nG1 X0\n", (20, 0)),
    ],
)
def test_a_wide_cutter_runs_over_only_along_its_passes(
    bench: Bench, passes: str, overrun: tuple[float, float]
) -> None:
    bench.tool = ToolData(5, 50.0, 40.0)
    text = f"G43\nG53 G0 Z0\nG0 X0 Y0\nG0 Z5\nG1 Z-1 F600\n{passes}G53 G0 Z0\n"
    (place,) = bench.look(text, FLAT, "flat").work.places
    assert place.overrun_mm == overrun


def test_a_note_from_before_does_not_know_in_which_direction() -> None:
    """Dann gilt der Überlauf in beiden. Einer von noch früher kennt nur das schmalste Werkzeug."""
    known = WorkPlace(1, (0.0, 0.0, 0.0, 0.0), (Area.around((0.0, 0.0)),), radius_mm=3.0)
    note = json.loads(json.dumps(asdict(replace(known, overrun_mm=(40.0, 0.0)))))
    assert WorkPlace.from_document(note).overrun_mm == (40.0, 0.0)
    del note["overrun_mm"]
    assert WorkPlace.from_document(note | {"widest_mm": 16.0}).overrun_mm == (16.0, 16.0)
    assert WorkPlace.from_document(note).overrun_mm == (3.0, 3.0)


def _two_small_ones(bench: Bench) -> Offsets:
    """Links steht jetzt ein hohes und rechts ein flaches, beide genullt und einmal gefräst. Nenne
    den Nullpunkt des flachen."""
    bench.blocks = {
        "high": Block((60.0, 120.0), (60.0, 110.0), -90.0),
        "flat": Block((200.0, 260.0), (60.0, 110.0), -130.0),
    }
    high = _set_up(bench, Offsets(1), bench.blocks["high"])
    assert not bench.run(OVER_FIRST, high, "high", name="high.ngc").hits
    flat = _set_up(bench, Offsets(2), bench.blocks["flat"])
    assert not bench.run(OVER_FIRST, flat, "flat", name="flat.ngc").hits
    return flat


def test_a_large_part_before_does_not_swallow_two_small_ones(bench: Bench) -> None:
    """# SAFETY: Gestern lag hier eine große Platte, außen herum gefräst. Das hohe Teil von heute
    galt danach als so groß wie sie, und das flache daneben nahm es deshalb mit vom Tisch (B-338).
    """
    bench.blocks = {"plate": Block((60.0, 300.0), (60.0, 140.0), -120.0)}
    offsets = _set_up(bench, Offsets(1), bench.blocks["plate"])
    around = CONTOUR.replace("Y54", "Y84").replace("X64", "X244")
    bench.run(around, offsets, "plate", name="plate.ngc")
    flat = _two_small_ones(bench)
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_the_spoilboard_does_not_swallow_what_stands_on_it(bench: Bench) -> None:
    """# SAFETY: Sie ist mit eigenem Nullpunkt über den ganzen Tisch geplant."""
    bench.tool, bench.blocks = TOOLS[-1], {}
    lines = "".join(f"G1 X{x}\nG1 Y{y}\n" for x, y in ((390, 70), (0, 140), (390, 210), (0, 280)))
    board = Offsets(9, origin=(0.0, 0.0, -150.0))
    bench.run(f"G43\nG53 G0 Z0\nG0 X0 Y0\nG0 Z5\nG1 Z-0.3 F600\n{lines}G53 G0 Z0\n", board)
    bench.go(z=0.0)
    bench.tool = TOOLS[0]
    flat = _two_small_ones(bench)
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


@pytest.mark.parametrize("is_drilled", [False, True])
def test_two_blanks_faced_in_one_go_are_still_two(bench: Bench, is_drilled: bool) -> None:
    """# SAFETY: Zwei gleich hohe Rohteile sind in einem Zug geplant. Dann kommt rechts ein flaches
    hinein, mit eigenem Nullpunkt. Das linke steht noch."""
    bench.blocks = dict(BLOCKS) | {"flat": replace(BLOCKS["flat"], top_mm=-90.0)}
    bench.tool = TOOLS[-1]
    bench.run(
        "G43\nG53 G0 Z0\nG0 X-50 Y10\nG0 Z5\nG1 Z-0.5 F600\nG1 X240\nG1 Y40\nG1 X-50\nG53 G0 Z0\n",
        HIGH,
        "high",
        "flat",
        name="face.ngc",
    )
    bench.tool = TOOLS[0]
    if is_drilled:
        assert not bench.run(_holes((10, 10), (50, 40)), HIGH, "high", name="drill.ngc").asks
    bench.blocks["flat"] = BLOCKS["flat"]
    flat = _set_up(bench, Offsets(2), bench.blocks["flat"])
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    assert not bench.run(OVER_FIRST, flat, "flat", name="flat.ngc").asks
    bench.go(90.0, 80.0, 0.0)
    assert bench.look(DOWN_FIRST, flat, "flat").asks


def test_the_next_part_at_the_same_stop_takes_the_place_of_the_whole_one(bench: Bench) -> None:
    """Beide liegen am selben Anschlag, und nur Z ist neu genullt. Das neue ist 20 mm flacher. Die
    Bohrungen am anderen Ende gehörten zum alten."""
    bench.blocks = {"long": Block((60.0, 260.0), (60.0, 110.0), -90.0)}
    offsets = _set_up(bench, Offsets(1), bench.blocks["long"])
    bench.run(_holes((10, 10), (190, 10), (190, 40), (10, 40)), offsets, "long", name="old.ngc")
    bench.blocks = {"long": Block((60.0, 260.0), (60.0, 110.0), -110.0)}
    bench.go(z=0.0)
    bench.touch(80.0, 75.0, -110.0)
    offsets = bench.zero(offsets, "z")
    bench.go(z=0.0)
    around = CONTOUR.replace("X64", "X204")
    assert not bench.run(around, offsets, "long", name="around.ngc").asks
    assert "old.ngc" not in _names(bench.places.known)


def test_a_second_zero_point_on_the_same_part_leaves_it_there(bench: Bench) -> None:
    """# SAFETY: G55 liegt auf dem Boden der Tasche, an derselben Ecke wie G54. Nach der Gravur dort
    hielt der Service das hohe Teil für ersetzt durch ein flaches."""
    offsets = _set_up(bench, Offsets(1), bench.blocks["high"])
    around = "G0 X-4 Y-4\nG1 Z-3 F600\nG1 X64\nG1 Y54\nG1 X-4\nG1 Y-4\nG0 Z5\n"
    pocket = "G0 X20 Y15\nG1 Z-20\nG1 X40\nG1 Y35\nG1 X20\nG1 Y15\nG0 Z5\n"
    bench.run(f"G43\nG53 G0 Z0\nG0 X-4 Y-4\nG0 Z5\n{around}{pocket}G53 G0 Z0\n", offsets, "high")
    floor = replace(offsets, system=2, origin=(*offsets.origin[:2], -110.0))
    bench.touch(90.0, 85.0, -110.0)
    floor = bench.zero(floor)
    bench.go(z=0.0)
    engraving = "G43\nG53 G0 Z0\nG0 X25 Y20\nG0 Z2\nG1 Z-0.3 F200\nG1 X35\nG0 Z2\nG53 G0 Z0\n"
    # Den Klotz gibt es hier nur ohne Tasche.
    assert not bench.run(engraving, floor, name="engraving.ngc").asks
    assert _names(bench.places.known) == {"part.ngc", "engraving.ngc"}
    # Das flache ist kaum höher als der Boden der Tasche.
    bench.blocks["flat"] = replace(bench.blocks["flat"], top_mm=-108.0)
    flat = _set_up(bench, Offsets(3), bench.blocks["flat"])
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(13.0)}


@pytest.mark.parametrize("count", [25, 30, 60])
def test_many_cuts_do_not_grow_together_over_the_table(bench: Bench, count: int) -> None:
    """# SAFETY: Ab dem 31. Loch wuchs das nächste mit dem nächstgelegenen zusammen, auch quer über
    den Tisch. Links bohrt es viele, rechts drei, und dazwischen steht das hohe."""
    bench.blocks = dict(BLOCKS) | {"left": Block((-100.0, -10.0), (60.0, 120.0), -130.0)}
    _ran(bench)
    left = [(5.0 + 7.0 * (n % 12), 5.0 + 10.0 * (n // 12)) for n in range(count)]
    right = [(310.0, 10.0), (310.0, 40.0), (350.0, 40.0)]
    offsets = Offsets(2, origin=(-100.0, 60.0, -130.0))
    look = bench.look(_holes(*left, *right), offsets, "left", "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    # Und auch danach reicht keines der beiden bis zum hohen.
    bench.run(look.text, offsets, "left", "flat", name="holes.ngc")
    for place in bench.places.known:
        if place.program is not None and place.program.name == "holes.ngc":
            assert not any(area.has((90.0, 80.0)) for area in place.areas)


_GROUPS = [
    Area.around((300.0 * group + 7.0 * n, 5.0 * (n % 3))) for group in range(4) for n in range(10)
]
"""40 Löcher in vier Gruppen, jede 300 mm von der nächsten."""


def _keeps_them_apart(found: Sequence[Area]) -> bool:
    """Melde, ob jedes Loch noch in einem Rechteck liegt und keines zur nächsten Gruppe reicht."""
    return (
        len(found) <= MOST_AREAS
        and all(any(area.holds(hole) for area in found) for hole in _GROUPS)
        and max(area.x[1] - area.x[0] for area in found) <= 63.0
    )


@pytest.mark.parametrize("step", [1, -1, 11])
def test_nothing_is_lost_when_places_become_one(step: int) -> None:
    """# SAFETY: Ob eine nach der anderen oder reihum."""
    holes = [_GROUPS[(step * n) % len(_GROUPS)] for n in range(len(_GROUPS))]
    assert _keeps_them_apart(gathered(holes))
    site = _Site(1, (0.0, 0.0, 0.0, 0.0))
    for nth, hole in enumerate(holes):
        (x, y), _ = hole.corners
        patch = _Patch(nth, True, None, 5.0)
        patch.add((x, y, 5.0), [(x, y, -1.0)], is_sideways=False)
        patch.decide(5.0)
        site.keep(patch, 5.0)
    assert _keeps_them_apart([patch.area for patch in site.patches])


def test_a_part_that_reaches_between_two_of_its_own(bench: Bench) -> None:
    """# SAFETY: Gefräst ist das hohe nur hinten, und dort liegt auch sein Nullpunkt. Vorn ragt es
    zwischen die beiden flachen, deren Löcher 120 mm auseinander sind."""
    bench.blocks = {
        "left": Block((-40.0, 40.0), (60.0, 110.0), -130.0),
        "high": Block((60.0, 120.0), (70.0, 300.0), -90.0),
        "right": Block((140.0, 200.0), (60.0, 110.0), -130.0),
    }
    behind = Offsets(1, origin=(120.0, 300.0, -90.0))
    bench.run(_holes((-50, -10), (-10, -170)), behind, "high", name="high.ngc")
    left = Offsets(2, origin=(-40.0, 60.0, -130.0))
    look = bench.look(_holes((70, 40), (190, 40)), left, "left", "right")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_a_way_above_a_part_it_has_finished_stays_free(bench: Bench) -> None:
    """Über dem hohen fuhr es 15 mm hoch und geht dann 3 mm darüber zum flachen. Danach fragt der
    Dialog einmal, und es passt."""
    both = (
        "G43\nG53 G0 Z0\nG0 X5 Y5\nG0 Z15\nG1 Z-1 F600\nG1 X50\nG0 Z15\nG52 X140 Z-40\nG0 Z43\n"
        "G0 X5 Y5\nG0 Z5\nG1 Z-1\nG1 X50\nG53 G0 Z0\nG52 X0 Z0\n"
    )
    first = bench.run(both, HIGH, "high", "flat", name="both.ngc")
    assert first.asks and all(meeting.is_done for meeting in first.work.meetings)
    assert not first.hits
    bench.go_over(HIGH)
    assert not bench.look(both, HIGH, "high", "flat").asks


def test_a_way_is_not_free_where_the_same_file_has_milled_anew(bench: Bench) -> None:
    """# SAFETY: Dieselbe Datei läuft in beiden Schraubstöcken, das Nullpunktsystem wählt er von
    Hand. Links war leer, und er hat den Weg bestätigt. Dann bohrt sie links das nächste hohe."""
    text = DOWN_FIRST + PARKS
    bench.run(text, HIGH, "high", name="both.ngc")
    high = bench.blocks.pop("high")
    assert bench.run(text, FLAT, "flat", name="both.ngc").asks
    assert not bench.run(text, FLAT, "flat", name="both.ngc").asks
    bench.blocks["high"] = high
    bench.run(text, HIGH, "high", name="both.ngc")
    look = bench.look(text, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_the_way_over_its_own_part_stays_free_overnight(bench: Bench) -> None:
    """Dieses CAM fährt zuerst 2 mm über sein Teil und danach 15. Bestätigt er das einmal, fragt es
    beim nächsten Stück nicht wieder, auch nicht am nächsten Morgen."""
    low_first = "G43\nG53 G0 Z0\nG0 X-20 Y20\nG0 Z2\nG0 X10\nG0 Z15\nG1 Z-1 F600\nG1 X50\nG0 Z15\n"
    bench.go_over(FLAT)
    (meeting, *_) = bench.run(low_first, FLAT, "flat").work.meetings
    assert meeting.is_own and not meeting.is_done
    for _ in range(2):
        (way,) = bench.places.free_ways
        assert way.is_own
        bench.places = WorkPlaces.from_document(json.loads(json.dumps(asdict(bench.places))))
        bench.go_over(FLAT)
        assert not bench.run(low_first, FLAT, "flat").asks
    # Ein Vermerk von vor diesem Stand kennt das nicht. Dann fragt er lieber noch einmal.
    old = json.loads(json.dumps(asdict(bench.places)))
    for one in old["free_ways"]:
        del one["is_own"]
    assert [one.is_own for one in WorkPlaces.from_document(old).free_ways] == [False]


def test_a_dry_run_without_parts_frees_no_way_through_them(bench: Bench) -> None:
    """# SAFETY: Ein Programm für beide Teile, erst zur Probe ohne sie. Da ist der Weg wirklich
    frei, und er bestätigt. Mit den Teilen führt er durch das hohe, das es eben gefräst hat."""
    both = f"{OVER_FIRST}G52 X140 Z-40\n{DOWN_FIRST}G53 G0 Z0\nG52 X0 Z0\n"
    blocks, bench.blocks = bench.blocks, {}
    assert bench.run(both, HIGH, name="both.ngc").asks
    bench.blocks = blocks
    look = bench.look(both, HIGH, "high", "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


@pytest.mark.parametrize("is_touched", [False, True])
def test_cut_through_in_one_go_the_table_is_not_its_top(bench: Bench, is_touched: bool) -> None:
    """# SAFETY: Z zählt vom Tisch. Die 20 mm dicke Platte ist in einem Zug bis auf den Tisch
    durchgeschnitten, und kein Schnitt zeigt, wie dick sie ist. Daneben liegt eine dünne."""
    bench.blocks = {
        "thick": Block((60.0, 160.0), (60.0, 140.0), -130.0),
        "thin": Block((240.0, 340.0), (60.0, 140.0), -147.0),
    }
    table = Offsets(1, origin=(60.0, 60.0, -150.0))
    if is_touched:
        bench.touch(40.0, 40.0, -150.0)
        table = bench.zero(table)
        bench.go(z=0.0)
    # Der zweite Zug nimmt nichts mehr weg.
    around = "G1 Z-0.2 F600\nG1 Y84\nG1 X104\nG1 Y-4\nG1 X-4\nG0 Z25\n" * 2
    thick = f"G43\nG53 G0 Z0\nG0 X-4 Y-4\nG0 Z25\n{around}G53 G0 Z0\n"
    bench.run(thick, table, "thick", name="thick.ngc")
    assert bench.places.known[-1].top_mm is None
    bench.go(110.0, 100.0, 0.0)
    look = bench.look("G43\nG0 Z5\nG0 X200 Y20\nG1 Z1 F600\nG1 X260\nG0 Z5\n", table, "thin")
    assert look.asks and look.hits == {"thick": pytest.approx(15.0)}


@pytest.mark.parametrize("heights", [(5.0, -0.2), (-0.2, 9.5)])
def test_two_layers_show_that_the_table_is_not_the_top(
    bench: Bench, heights: tuple[float, float]
) -> None:
    """# SAFETY: Z zählt vom Tisch. Diese Platte ist nur 10 mm dick, und der Fräser geht nie weit
    hinab. Eine Bahn liegt aber über dem Nullpunkt, und die andere deckt dieselbe Fläche ab."""
    bench.blocks = {
        "thick": Block((60.0, 160.0), (60.0, 140.0), -140.0),
        "thin": Block((240.0, 340.0), (60.0, 140.0), -147.0),
    }
    table = Offsets(1, origin=(60.0, 60.0, -150.0))
    layers = "".join(f"G1 Z{z} F600\nG1 Y84\nG1 X104\nG1 Y-4\nG1 X-4\nG0 Z15\n" for z in heights)
    bench.run(f"G43\nG53 G0 Z0\nG0 X-4 Y-4\nG0 Z15\n{layers}", table, "thick", name="thick.ngc")
    assert bench.places.known[-1].top_mm is None
    bench.go(110.0, 100.0, 0.0)
    look = bench.look("G43\nG0 Z5\nG0 X200 Y20\nG1 Z1 F600\nG1 X260\nG0 Z5\n", table, "thin")
    assert look.asks and look.hits == {"thick": pytest.approx(5.0)}


def test_from_the_place_for_changing_tools_it_helps_nobody_to_begin_elsewhere(bench: Bench) -> None:
    """Dorthin fährt es von selbst, wo auch immer es beginnt. Der Rat, X und Y vorher über das
    eigene Teil zu fahren, brachte dieselbe Frage noch einmal."""
    _ran(bench)
    change = "G53 G0 Z0\nG53 G0 X0 Y80\nT7 M6\n"
    bench.go_over(FLAT)
    (first, *_) = bench.look(change + DOWN_FIRST, FLAT, "flat").work.meetings
    assert not first.is_early
    # Der Wechsel allein fährt nur nach oben. Dann hilft der Rat.
    bench.go(90.0, 80.0, 0.0)
    (first, *_) = bench.look(f"T7 M6\n{DOWN_FIRST}", FLAT, "flat").work.meetings
    assert first.is_early


@pytest.mark.parametrize(
    ("gap_mm", "is_only_its_corner"), [(8.0, False), (10.0, False), (10.0, True)]
)
def test_a_narrow_high_part_between_two_of_its_own(
    bench: Bench, gap_mm: float, is_only_its_corner: bool
) -> None:
    """# SAFETY: Er benutzt nur G54. Das schmale hohe steht noch, und für die beiden flachen links
    und rechts davon hat er neu genullt. Ein Programm fräst beide. Der Fräser fährt bei der Kontur
    dicht an der Ecke des hohen vorbei. Ist das hohe länger und nur hinten gebohrt, liegt allein
    sein Nullpunkt zwischen den beiden."""
    bench.blocks = {
        "left": Block((90.0 - gap_mm, 150.0 - gap_mm), (60.0, 100.0), -130.0),
        "high": Block((150.0, 180.0), (60.0, 120.0), -90.0),
        "right": Block((180.0 + gap_mm, 240.0 + gap_mm), (60.0, 100.0), -130.0),
    }
    if is_only_its_corner:
        high, holes = Offsets(1, origin=(150.0, 60.0, -90.0)), _holes((8, 46), (22, 46))
    else:
        high, holes = _set_up(bench, Offsets(1), bench.blocks["high"]), _holes((8, 8), (22, 40))
    bench.run(holes, high, "high", name="high.ngc")
    left = _set_up(bench, high, bench.blocks["left"])
    cuts = "".join(
        f"G0 X{x - 4} Y20\nG1 Z-3 F600\nG1 Y44\nG1 X{x + 64}\nG1 Y-4\nG1 X{x - 4}\nG1 Y20\nG0 Z5\n"
        for x in (0.0, 90.0 + 2 * gap_mm)
    )
    text = f"G43\nG53 G0 Z0\nG0 X-4 Y20\nG0 Z5\n{cuts}G53 G0 Z0\n"
    look = bench.look(text, left, "left", "right")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    # Danach steht es immer noch da.
    bench.run(text, left, "left", "right", name="flat.ngc")
    assert "high.ngc" in _names(bench.places.known)


_FACE = "G43\nG53 G0 Z0\nG0 X102 Y10\nG0 Z5\nG1 Z-0.5 F600\nG1 X-42\nG1 Y40\nG1 X102\nG53 G0 Z0\n"
"""Plant ein 60 mm langes Teil mit dem 80 mm breiten Messerkopf, samt Überlauf."""


def test_a_face_mill_reaches_into_the_part_beside(bench: Bench) -> None:
    """# SAFETY: Beim Überlauf fährt der 80 mm breite Messerkopf in das hohe Teil daneben. Weil
    seine Bahn über dessen Bohrungen führte, galt es als ersetzt."""
    bench.blocks["flat"] = Block((140.0, 200.0), (60.0, 110.0), -130.0)
    bench.run(_holes((8, 12), (52, 12), (52, 38), (8, 38)), HIGH, "high", name="high.ngc")
    flat = _set_up(bench, Offsets(2), bench.blocks["flat"])
    bench.go(z=0.0)
    bench.tool = TOOLS[-1]
    look = bench.look(_FACE, flat, "flat")
    assert look.asks and look.hits.keys() == {"high"}


def test_from_where_he_has_zeroed_the_face_mill_goes_to_its_own_part(bench: Bench) -> None:
    """Am hohen ist nur genullt, dann nimmt er G54 doch erst für das flache weit daneben. Er
    startet vor dessen vorderer Kante, wo er zuletzt Y genullt hat. Die erste Bahn beginnt links
    vom Teil."""
    bench.blocks = {
        "high": bench.blocks["high"],
        "flat": Block((260.0, 320.0), (60.0, 110.0), -130.0),
    }
    flat = _set_up(bench, _set_up(bench, Offsets(1), bench.blocks["high"]), bench.blocks["flat"])
    bench.tool = TOOLS[-1]
    bench.go(280.0, 57.0, 0.0)
    text = "G43\nG0 Z5\nG0 X-42 Y10\nG1 Z-0.5 F600\nG1 X102\nG1 Y40\nG1 X-42\nG53 G0 Z0\n"
    look = bench.look(text, flat, "flat")
    assert not look.asks and not look.hits


def test_the_overrun_does_not_clear_what_is_left_of_two(bench: Bench) -> None:
    """# SAFETY: Von einem Nullpunkt aus sind zwei gleich hohe gebohrt. Rechts liegt jetzt ein
    flaches, und nur das linke steht noch."""
    bench.blocks["flat"] = Block((135.0, 195.0), (60.0, 110.0), -90.0)
    bench.run(_holes((52, 12), (52, 38), (85, 12), (125, 38)), HIGH, "high", "flat", name="two.ngc")
    bench.blocks["flat"] = Block((135.0, 195.0), (60.0, 110.0), -130.0)
    flat = _set_up(bench, Offsets(2), bench.blocks["flat"])
    bench.tool = TOOLS[-1]
    look = bench.look(_FACE, flat, "flat")
    assert look.asks and look.hits.keys() == {"high"}


def test_nothing_of_the_last_part_is_left_between_two_slots(bench: Bench) -> None:
    """Ein Loch des alten lag zwischen den beiden Nuten des neuen, ganz nah an deren Ende."""
    old = _set_up(bench, Offsets(1), bench.blocks["high"])
    bench.run(_holes((49, 20)), old, "high", name="old.ngc")
    bench.blocks["high"] = Block((60.2, 120.2), (60.1, 110.1), -105.0)
    new = _set_up(bench, old, bench.blocks["high"])
    slots = "".join(f"G0 X10 Y{y}\nG1 Z-3 F600\nG1 X50\nG0 Z5\n" for y in (5, 35))
    text = f"G43\nG53 G0 Z0\nG0 X10 Y5\nG0 Z5\n{slots}G53 G0 Z0\n"
    assert not bench.run(text, new, "high", name="slots.ngc").asks
    assert _names(bench.places.known) == {"slots.ngc"}


def test_nothing_of_the_last_part_is_left_under_the_next_contour(bench: Bench) -> None:
    """Im selben Schraubstock, aber in einem anderen Nullpunktsystem. An den Kanten des alten stand
    das Werkzeug beim Nullen dort, wo jetzt die Kontur entlanggeht. Genau gleich liegen zwei nie."""
    old = _set_up(bench, Offsets(1), bench.blocks["high"])
    bench.run(_holes((10, 10), (50, 40)), old, "high", name="old.ngc")
    bench.blocks["high"] = Block((60.2, 120.2), (60.1, 110.1), -105.0)
    new = _set_up(bench, Offsets(2), bench.blocks["high"])
    assert not bench.run(CONTOUR, new, "high", name="new.ngc").asks
    assert _names(bench.places.known) == {"new.ngc"}


@pytest.mark.parametrize("is_outlined", [False, True])
def test_after_facing_the_part_beside_still_stands(bench: Bench, is_outlined: bool) -> None:
    """# SAFETY: Der Messerkopf geht beim Überlauf noch über den schmalen Nachbarn hinweg. Der
    nächste Fräser taucht für die Kontur genau dort ein."""
    bench.blocks["high"] = Block((80.0, 120.0), (60.0, 110.0), -95.0)
    beside = replace(HIGH, origin=(80.0, 60.0, -95.0))
    if is_outlined:
        bench.run(CONTOUR.replace("X64", "X44"), beside, "high", name="beside.ngc")
    else:
        bench.run(_holes((32, 12), (32, 38)), beside, "high", name="beside.ngc")
    bench.blocks["flat"] = Block((135.0, 195.0), (60.0, 110.0), -90.0)
    flat = _set_up(bench, Offsets(2), bench.blocks["flat"])
    bench.go(z=0.0)
    dives = f"T10 M6\n{_FACE}T5 M6\nG43\nG0 X-20 Y25\nG0 Z-10\nG1 X-4 F600\nG53 G0 Z0\n"
    look = bench.look(dives, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(5.0)}
    # Auch nach dem Programm.
    assert not bench.run(f"T10 M6\n{_FACE}", flat, "flat", name="face.ngc").hits
    assert _names(bench.places.known) == {"beside.ngc", "face.ngc"}


def test_between_its_own_holes_stands_its_own_part(bench: Bench) -> None:
    """Er nullt zuerst alle Teile und bohrt dann das flache. Vom hohen ist nur bekannt, wo es
    berührt ist, und das ist 80 mm weit weg. Danach ist zwischen den Löchern nicht zu fragen."""
    _set_up(bench, Offsets(1), bench.blocks["high"])
    flat = _set_up(bench, Offsets(2), bench.blocks["flat"])
    holes = _holes((6, 6), (54, 6), (54, 44), (6, 44))
    look = bench.look(holes, flat, "flat")
    assert not look.asks and not look.hits
    # SAFETY: Steht das berührte zwischen zwei eigenen Teilen, dann schon.
    bench.blocks["left"] = Block((-100.0, -40.0), (60.0, 110.0), -130.0)
    both = _holes((-294, 6), (-246, 44), (6, 6), (54, 44))
    look = bench.look(both, flat, "left", "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


# ---- Wo der Rand des anderen Teils ist -----------------------------------------------------------


_FROM_BESIDE = CONTOUR.replace(
    "X-4 Y-4\nG0 Z5\nG1 Z-3 F600", "X-12 Y25\nG0 Z5\nG1 Z-3 F600\nG1 X-4"
)
"""Setzt links neben dem Teil an und fährt von dort an dessen Kante."""


@pytest.mark.parametrize(
    ("drilled_from", "top_mm"),
    [
        (Offsets(2, origin=(60.2, 60.1, -95.0)), -95.0),
        (Offsets(3, origin=(90.0, 85.0, -90.0)), -90.0),
        (Offsets(1, origin=(60.2, 60.0, -90.0)), -90.0),
    ],
    ids=["second side", "from its middle", "corrected"],
)
def test_after_drilling_the_edge_of_a_part_is_still_known(
    bench: Bench, drilled_from: Offsets, top_mm: float
) -> None:
    """# SAFETY: Außen herum gefräst ist das hohe Teil von einem Nullpunkt aus, gebohrt von einem
    anderen. Danach kannte der Service nur noch die Bohrungen, und das Programm für das flache
    daneben tauchte in den Rand des hohen (B-350)."""
    bench.run(CONTOUR, HIGH, "high", name="contour.ngc")
    bench.blocks |= {
        "high": replace(BLOCKS["high"], top_mm=top_mm),
        "flat": Block((130.0, 190.0), (60.0, 110.0), -130.0),
    }
    x, y = 90.0 - drilled_from.origin[0], 85.0 - drilled_from.origin[1]
    bench.run(_holes((x - 10, y - 8), (x + 10, y + 8)), drilled_from, "high", name="holes.ngc")
    flat = _set_up(bench, Offsets(4), bench.blocks["flat"])
    look = bench.look(_FROM_BESIDE, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(top_mm + 133.0)}


def test_the_second_side_of_a_part_is_no_question(bench: Bench) -> None:
    """Auf der ersten Seite ging es außen herum, auf der zweiten bohrt es nur hinten rechts, 5 mm
    tiefer und in G55. Zu jedem Stück kam die Frage nach der ersten Seite (B-356)."""
    holes = "G43\nG0 Z5\nG0 X90 Y10\nG1 Z-4 F200\nG0 Z5\nG0 Y40\nG1 Z-4\nG53 G0 Z0\nG0 X0 Y0\n"
    second = Offsets(2, origin=(60.2, 60.1, -95.0))
    for _ in range(3):
        bench.blocks = {"part": Block((60.0, 160.0), (60.0, 110.0), -90.0)}
        around = CONTOUR.replace("X64", "X104")
        assert not bench.run(around, HIGH, "part", name="first.ngc").asks
        bench.blocks = {"part": Block((60.2, 160.2), (60.1, 110.1), -95.0)}
        assert not bench.run(holes, second, "part", name="second.ngc").asks
        assert _names(bench.places.known) == {"second.ngc"}


@pytest.mark.parametrize("first", [CONTOUR, _holes((8, 12), (52, 12), (52, 38), (8, 38))])
def test_a_face_mill_ends_in_a_part_whose_edges_are_known(bench: Bench, first: str) -> None:
    """# SAFETY: Hier enden die Bahnen des Messerkopfs in dem, was am hohen Teil gefräst ist. Das
    hielt der Service für einen Schnitt am eigenen (B-351)."""
    bench.blocks["flat"] = Block((140.0, 200.0), (60.0, 110.0), -130.0)
    bench.run(first, HIGH, "high", name="high.ngc")
    flat = _set_up(bench, Offsets(2), bench.blocks["flat"])
    bench.tool = TOOLS[-1]
    look = bench.look(_FACE, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(40.5)}


def test_a_longer_part_beside_the_high_one(bench: Bench) -> None:
    """# SAFETY: Er benutzt nur G54. Rechts steht das hohe. Links plant er erst ein kurzes Teil und
    am selben Platz dann ein längeres, das bis kurz vor das hohe reicht. Weil dessen linke Kante
    unter der Bahn liegt, galt das ganze hohe als ersetzt (B-351)."""
    face = (
        "G43\nG53 G0 Z0\nG0 X{0} Y5\nG0 Z5\nG1 Z-0.5 F600\nG1 X{1}\nG1 Y25\nG1 X{0}\nG1 Y45\n"
        "G1 X{1}\nG53 G0 Z0\n"
    )
    bench.blocks = {
        "high": Block((248.0, 308.0), (60.0, 110.0), -90.0),
        "flat": Block((60.0, 160.0), (60.0, 110.0), -120.0),
    }
    offsets = _set_up(bench, Offsets(1), bench.blocks["high"])
    bench.run(_holes((10, 10), (50, 40)), offsets, "high", name="high.ngc")
    offsets = _set_up(bench, offsets, bench.blocks["flat"])
    bench.tool = TOOLS[-1]
    assert not bench.run(face.format(-42, 142), offsets, "flat", name="short.ngc").hits
    bench.tool = TOOLS[0]
    bench.blocks["flat"] = Block((60.2, 240.0), (60.1, 110.1), -130.0)
    offsets = _set_up(bench, offsets, bench.blocks["flat"])
    bench.tool = ToolData(5, 50.0, 20.0)
    look = bench.look(face.format(-12, 192), offsets, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(40.5)}


def test_a_dry_run_frees_no_way_through_what_it_mills_later(bench: Bench) -> None:
    """# SAFETY: Ein Programm für beide Teile, erst zur Probe ohne sie. Das hohe kommt als zweites
    dran, und auf dem Weg zum flachen führt es vom Parkplatz durch dessen Stelle (B-352)."""
    both = f"G52 X140 Z-40\n{DOWN_FIRST}G53 G0 Z0\nG52 X0 Z0\n{OVER_FIRST}{PARKS}"
    bench.go(0.0, 80.0, 0.0)
    blocks, bench.blocks = bench.blocks, {}
    assert bench.run(both, HIGH, name="both.ngc").asks
    bench.blocks = blocks
    look = bench.look(both, HIGH, "high", "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_a_large_part_before_does_not_swallow_two_in_g54(bench: Bench) -> None:
    """# SAFETY: Wie in B-338, aber er benutzt für alles nur G54 (B-353)."""
    bench.blocks = {"plate": Block((60.0, 300.0), (60.0, 140.0), -120.0)}
    offsets = _set_up(bench, Offsets(1), bench.blocks["plate"])
    around = CONTOUR.replace("Y54", "Y84").replace("X64", "X244")
    bench.run(around, offsets, "plate", name="plate.ngc")
    bench.blocks = {"high": BLOCKS["high"], "flat": BLOCKS["flat"]}
    offsets = _set_up(bench, offsets, bench.blocks["high"])
    assert not bench.run(OVER_FIRST, offsets, "high", name="high.ngc").hits
    offsets = _set_up(bench, offsets, bench.blocks["flat"])
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, offsets, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def _around(width_mm: float, depth_mm: float, *depths: float) -> str:
    """Fräse um ein so großes Teil herum, in jeder dieser Tiefen einmal. Hinab geht es mitten an der
    vorderen Kante über eine Rampe, und die fräst es am Ende noch einmal nach."""
    x, y = width_mm + 4.0, depth_mm + 4.0
    loops = "".join(
        f"G1 X16 Z{z} F600\nG1 X{x}\nG1 Y{y}\nG1 X-4\nG1 Y-4\nG1 X16\nG1 X0\n" for z in depths
    )
    return f"G43\nG53 G0 Z0\nG0 X0 Y-4\nG0 Z5\nG1 Z0 F600\n{loops}G0 Z5\nG53 G0 Z0\n"


def _pocket(width_mm: float, depth_mm: float) -> str:
    """Räume die Mitte eines so großen Teils aus, 10 mm vom Rand weg."""
    rows = "".join(
        f"G1 Y{10 + 4 * n}\nG1 X{(width_mm - 10, 10)[n % 2]}\n"
        for n in range(int((depth_mm - 20) / 4) + 1)
    )
    return f"G43\nG53 G0 Z0\nG0 X10 Y10\nG0 Z5\nG1 Z-2 F600\n{rows}G0 Z5\nG53 G0 Z0\n"


LARGE = {
    "once around": _around(200.0, 100.0, -3.0),
    "in six layers": _around(200.0, 100.0, -3.0, -6.0, -9.0, -12.0, -15.0, -18.0),
    "with a pocket": _pocket(200.0, 100.0) + _around(200.0, 100.0, -3.0),
    "the other way round": (
        "G43\nG53 G0 Z0\nG0 X-4 Y-4\nG0 Z5\nG1 Z-3 F600\nG1 Y104\nG1 X204\nG1 Y-4\nG1 X-4\n"
        "G53 G0 Z0\n"
    ),
    "with a long ramp": (
        "G43\nG53 G0 Z0\nG0 X20 Y-4\nG0 Z5\nG1 Z0 F600\nG1 X60 Z-3\nG1 X204\nG1 Y104\nG1 X-4\n"
        "G1 Y-4\nG1 X60\nG53 G0 Z0\n"
    ),
}


@pytest.mark.parametrize("system", [1, 2])
@pytest.mark.parametrize("last", LARGE)
@pytest.mark.parametrize("cuts", [_around(140.0, 90.0, -3.0), _pocket(140.0, 90.0)])
@pytest.mark.parametrize("corner", [(200.0, 130.0), (150.0, 100.0)], ids=["corner", "half"])
def test_where_the_next_part_stands_the_last_one_is_gone(
    bench: Bench, corner: tuple[float, float], cuts: str, last: str, system: int
) -> None:
    """Auf dem großen Tisch liegt jedes Teil woanders. Das nächste überdeckt nur die Ecke des
    letzten oder etwas mehr, und zwei passen nicht an dieselbe Stelle. Nach dem anderen Ende des
    letzten ist deshalb nicht mehr zu fragen (B-358)."""
    bench.blocks = {"last": Block((60.0, 260.0), (60.0, 160.0), -90.0)}
    bench.run(LARGE[last], HIGH, "last", name="last.ngc")
    x, y = corner
    bench.blocks = {"next": Block((x, x + 140.0), (y, y + 90.0), -130.0)}
    offsets = Offsets(system, origin=(x, y, -130.0))
    bench.run(cuts, offsets, "next", name="next.ngc")
    assert _names(bench.places.known) == {"next.ngc"}
    assert not any(area.is_edge for area in _place_of(bench, "next.ngc").areas)
    bench.go(90.0, 100.0, 0.0)
    assert not bench.look(DOWN_FIRST, offsets, "next").asks


@pytest.mark.parametrize(
    ("begins", "at_most"), [("G53 G0 Z0\n", 10), ("G0 Z15\n", 14)], ids=["from the top", "low"]
)
def test_on_a_large_table_most_starts_are_no_question(
    bench: Bench, begins: str, at_most: int
) -> None:
    """Auf einem großen Tisch liegt jedes Teil woanders, und immer nur eines. Jede Frage ist da
    umsonst, und wer bei jedem Start gefragt wird, liest nicht mehr."""
    chance, offsets, asked = random.Random(4), Offsets(1), 0
    for nth in range(40):
        width, depth = chance.choice((80, 120, 200, 300)), chance.choice((60, 100, 150, 200))
        x, y = chance.uniform(20.0, 880.0 - width), chance.uniform(20.0, 580.0 - depth)
        part = Block((x, x + width), (y, y + depth), -150.0 + chance.choice((3, 6, 12, 18, 27, 40)))
        bench.blocks = {"part": part}
        offsets = _set_up(bench, offsets, part)
        for text in (_pocket(width, depth), _around(width, depth, -2.0)):
            text = text.replace("G53 G0 Z0\n", begins, 1)
            asked += bench.run(text, offsets, "part", name=f"part{nth}.ngc").asks
    assert asked <= at_most


def test_without_a_diameter_a_faced_plate_may_be_two_parts(bench: Bench) -> None:
    """# SAFETY: Zwei Rohteile sind in einem Zug geplant, und in der Werkzeugtabelle fehlt der
    Durchmesser. Ob die Bahn die Fläche überstrich, weiß dann niemand (B-358)."""
    bench.blocks["flat"] = replace(BLOCKS["flat"], top_mm=-90.0)
    bench.tool = ToolData(4, 50.0, 0.0)
    rows = "G1 X240\nG1 Y30\nG1 X-50\n"
    text = f"G43\nG53 G0 Z0\nG0 X-50 Y20\nG0 Z5\nG1 Z-0.5 F600\n{rows}G53 G0 Z0\n"
    bench.run(text, HIGH, "high", "flat", name="face.ngc")
    bench.tool, bench.blocks["flat"] = TOOLS[0], BLOCKS["flat"]
    flat = _set_up(bench, HIGH, bench.blocks["flat"])
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_where_he_zeroes_the_next_part_the_last_one_is_gone(bench: Bench) -> None:
    """Er benutzt nur G54. Schon wenn er die Kanten des nächsten berührt, stand dort keines mehr."""
    bench.blocks = {"last": Block((60.0, 260.0), (60.0, 160.0), -90.0)}
    offsets = _set_up(bench, Offsets(1), bench.blocks["last"])
    bench.run(LARGE["once around"], offsets, "last", name="last.ngc")
    bench.blocks = {"next": Block((200.0, 340.0), (130.0, 220.0), -130.0)}
    _set_up(bench, offsets, bench.blocks["next"])
    assert _names(bench.places.known) == {None}


def test_only_what_holds_both_shows_a_single_part() -> None:
    """# SAFETY: Eine geplante Fläche mit einer Kontur darin ist nicht ein einziges Teil."""
    face, outline = Area((0.0, 200.0), (0.0, 50.0)), Area((10.0, 90.0), (5.0, 45.0), is_one=True)
    assert gathered((face, outline)) == gathered((outline, face)) == (face,)
    larger = Area((-5.0, 205.0), (-5.0, 55.0), is_one=True)
    assert gathered((face, larger)) == gathered((larger, face)) == (larger,)


@pytest.mark.parametrize("system", [1, 2])
def test_in_the_corner_of_an_l_there_is_room_for_another_part(bench: Bench, system: int) -> None:
    """# SAFETY: Die hohe Platte ist ein L, und in seiner freien Ecke liegt jetzt ein flaches Teil.
    Dessen Rechteck überdeckt das der Platte und ragt heraus. Sie steht trotzdem noch da."""
    bench.blocks = {
        "long arm": Block((60.0, 260.0), (60.0, 110.0), -90.0),
        "short arm": Block((60.0, 110.0), (110.0, 160.0), -90.0),
        "flat": Block((180.0, 320.0), (125.0, 215.0), -130.0),
    }
    around = "G1 X204\nG1 Y54\nG1 X54\nG1 Y104\nG1 X-4\nG1 Y-4\n"
    text = f"G43\nG53 G0 Z0\nG0 X-4 Y-4\nG0 Z5\nG1 Z-3 F600\n{around}G53 G0 Z0\n"
    bench.run(text, HIGH, "long arm", "short arm", name="plate.ngc")
    flat = Offsets(system, origin=(180.0, 125.0, -130.0))
    bench.run(_around(140.0, 90.0, -3.0), flat, "flat", name="flat.ngc")
    bench.go(90.0, 85.0, 0.0)
    look = bench.look(DOWN_FIRST, flat, "flat")
    assert look.asks and look.hits["long arm"] == pytest.approx(35.0)


@pytest.mark.parametrize("system", [1, 2])
def test_a_way_into_the_cut_does_not_take_the_neighbour_away(bench: Bench, system: int) -> None:
    """# SAFETY: Die Kontur beginnt 18 mm neben dem eigenen Teil, mit einer Fahrt hinein. Die liegt
    10 mm tief im hohen Teil daneben. Weg ist das deshalb nicht (B-358)."""
    bench.blocks["flat"] = Block((128.0, 188.0), (60.0, 110.0), -130.0)
    bench.run(CONTOUR, HIGH, "high", name="high.ngc")
    flat = _set_up(bench, replace(HIGH, system=system), bench.blocks["flat"])
    way_in = CONTOUR.replace("G0 X-4 Y-4", "G0 X-18 Y20").replace("G1 Y54", "G1 X-4\nG1 Y54", 1)
    look = bench.look(way_in, flat, "flat")
    assert look.asks and look.hits["high"] == pytest.approx(43.0)


@pytest.mark.parametrize("corner", ["G1 Y40\n", "G1 Y40\nG1 X-4\n"], ids=["L", "U"])
def test_a_way_that_does_not_close_may_lie_on_two_parts(bench: Bench, corner: str) -> None:
    """# SAFETY: Vom selben Nullpunkt aus ist an zwei gleich hohen Teilen in einem Zug die Kante
    gebrochen, vorn und an der Seite. Rechts steht jetzt ein anderes. Das linke steht noch da."""
    bench.blocks["flat"] = replace(BLOCKS["flat"], top_mm=-90.0)
    edges = f"G43\nG53 G0 Z0\nG0 X-4 Y-4\nG0 Z5\nG1 Z-1 F600\nG1 X6\nG1 X204\n{corner}G53 G0 Z0\n"
    bench.run(edges, HIGH, "high", "flat", name="edges.ngc")
    bench.blocks["flat"] = BLOCKS["flat"]
    flat = _set_up(bench, HIGH, bench.blocks["flat"])
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_a_contour_within_the_part_leaves_its_edges(bench: Bench) -> None:
    """# SAFETY: Auf der zweiten Seite ist nur ein Absatz mitten im Teil umfräst. Das ist kein
    kleineres Teil an seiner Stelle, und der Messerkopf daneben läuft in seinen Rand (B-358)."""
    bench.run(CONTOUR, HIGH, "high", name="outside.ngc")
    inner = _around(20.0, 20.0, -2.0)
    bench.run(inner, Offsets(2, origin=(80.0, 75.0, -90.0)), "high", name="inside.ngc")
    bench.blocks["flat"] = Block((128.0, 188.0), (60.0, 110.0), -130.0)
    flat = _set_up(bench, Offsets(3), bench.blocks["flat"])
    bench.go(z=0.0)
    bench.tool = TOOLS[-1]
    look = bench.look(_FACE, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(40.5)}


def test_the_own_contour_ends_what_came_from_the_last_part(bench: Bench) -> None:
    """Das nächste Teil liegt an der Ecke, an der eben noch ein großes lag, und ist erst nur
    gebohrt. Wie weit es reicht, sagt so lange das große. Nach der Kontur weiß man es (B-358)."""
    bench.blocks = {"last": Block((60.0, 260.0), (60.0, 160.0), -90.0)}
    bench.run(_around(200.0, 100.0, -3.0), HIGH, "last", name="last.ngc")
    bench.blocks = {"next": Block((190.0, 330.0), (90.0, 180.0), -90.0)}
    offsets = Offsets(2, origin=(190.0, 90.0, -90.0))
    bench.run(_holes((10, 10), (20, 20)), offsets, "next", name="drill.ngc")
    assert any(area.is_edge for area in _place_of(bench, "drill.ngc").areas)
    bench.run(_around(140.0, 90.0, -3.0), offsets, "next", name="contour.ngc")
    assert not any(area.is_edge for area in _place_of(bench, "contour.ngc").areas)


@pytest.mark.parametrize("system", [1, 2])
@pytest.mark.parametrize("second_row", ["G1 Y40\nG1 X-50\n", ""], ids=["two rows", "one row"])
def test_two_blanks_faced_in_one_go_are_two_for_everybody(
    bench: Bench, second_row: str, system: int
) -> None:
    """# SAFETY: Wie in B-338, aber er benutzt nur G54, oder der Messerkopf brauchte nur eine Bahn.
    Die ist eine Linie, und von der blieb nichts übrig (B-353)."""
    bench.blocks["flat"] = replace(BLOCKS["flat"], top_mm=-90.0)
    bench.tool = TOOLS[-1]
    bench.run(
        f"G43\nG53 G0 Z0\nG0 X-50 Y20\nG0 Z5\nG1 Z-0.5 F600\nG1 X240\n{second_row}G53 G0 Z0\n",
        HIGH,
        "high",
        "flat",
        name="face.ngc",
    )
    bench.tool, bench.blocks["flat"] = TOOLS[0], BLOCKS["flat"]
    flat = _set_up(bench, replace(HIGH, system=system), bench.blocks["flat"])
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


@pytest.mark.parametrize("front_mm", [55.0, 45.0])
def test_a_narrow_high_part_stands_a_bit_further_in_front(bench: Bench, front_mm: float) -> None:
    """# SAFETY: Wie in B-341, aber das schmale hohe ist tiefer als die beiden flachen und ragt vorn
    ein Stück heraus. Seine Ecke liegt dann nicht mehr zwischen ihnen (B-354)."""
    bench.blocks = {
        "left": Block((82.0, 142.0), (60.0, 110.0), -130.0),
        "high": Block((150.0, 180.0), (front_mm, 110.0), -90.0),
        "right": Block((188.0, 248.0), (60.0, 110.0), -130.0),
    }
    offsets = _set_up(bench, Offsets(1), bench.blocks["high"])
    bench.run(_holes((8, 8), (22, 40)), offsets, "high", name="high.ngc")
    offsets = _set_up(bench, offsets, bench.blocks["left"])
    cuts = "".join(
        f"G0 X{x - 4} Y20\nG1 Z-3 F600\nG1 Y54\nG1 X{x + 64}\nG1 Y-4\nG1 X{x - 4}\nG1 Y20\nG0 Z5\n"
        for x in (0.0, 106.0)
    )
    text = f"G43\nG53 G0 Z0\nG0 X-4 Y20\nG0 Z5\n{cuts}G53 G0 Z0\n"
    look = bench.look(text, offsets, "left", "right")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_beside_the_plate_it_goes_down_with_a_rapid(bench: Bench) -> None:
    """# SAFETY: Z zählt vom Tisch. Neben der 40 mm dicken Platte geht es im Eilgang ganz hinab und
    schneidet sie in einem Zug durch. Kein Schnitt zeigt, wie dick sie ist (B-355)."""
    bench.blocks = {
        "thick": Block((60.0, 160.0), (60.0, 140.0), -110.0),
        "thin": Block((240.0, 340.0), (60.0, 140.0), -147.0),
    }
    table = Offsets(1, origin=(60.0, 60.0, -150.0))
    around = "G1 X-4 F600\nG1 Y84\nG1 X104\nG1 Y-4\nG1 X-4\nG0 Z45\n"
    thick = f"G43\nG53 G0 Z0\nG0 X-10 Y-4\nG0 Z45\nG0 Z-0.2\n{around}G53 G0 Z0\n"
    bench.run(thick, table, "thick", name="thick.ngc")
    bench.go(110.0, 100.0, 0.0)
    look = bench.look("G43\nG0 Z5\nG0 X200 Y20\nG1 Z1 F600\nG1 X260\nG0 Z5\n", table, "thin")
    assert look.asks and look.hits == {"thick": pytest.approx(35.0)}


def _passes(width_mm: float, long_mm: float = 80.0, deep_mm: float = 50.0) -> str:
    """Plant ein Teil in Bahnen längs, mit 2 mm Überlauf über seinen Rand hinaus."""
    begin, end, y = -width_mm / 2 - 2, long_mm + width_mm / 2 + 2, 0.2 * width_mm
    rows = ""
    while y < deep_mm - 0.2 * width_mm:
        rows += f"G1 Y{y:g}\nG1 X{end:g} F1500\n"
        begin, end, y = end, begin, y + 0.6 * width_mm
    rows += f"G1 Y{deep_mm - 0.2 * width_mm:g}\nG1 X{end:g}\nG0 Z15\nG53 G0 Z0\n"
    over = f"G43\nG53 G0 Z0\nG0 X{-width_mm / 2 - 2:g} Y{0.2 * width_mm:g}\nG0 Z5\n"
    return f"{over}G1 Z-0.5 F300\n{rows}"


_AROUND_80 = CONTOUR.replace("X64", "X84")
"""Außen um ein 80 mm langes Teil herum."""


@pytest.mark.parametrize("is_one_file", [True, False])
@pytest.mark.parametrize("gap_mm", [30.0, 45.0, 60.0])
@pytest.mark.parametrize("right", [_AROUND_80, _holes((8, 8), (8, 42), (72, 8), (72, 42))])
def test_a_series_in_two_vices_is_no_question(
    bench: Bench, right: str, gap_mm: float, is_one_file: bool
) -> None:
    """Links ein hohes Teil, geplant und außen herum gefräst, rechts ein flaches, Stück für Stück im
    Wechsel. Rechts kam die Frage bei jedem Stück: Der Überlauf des Planfräsers galt als Teil, und
    das hohe hätte durch das flache hindurchreichen müssen (B-357)."""
    left_x, right_x = 60.0, 140.0 + gap_mm
    bench.blocks = {
        "left": Block((left_x, left_x + 80.0), (60.0, 110.0), -90.0),
        "right": Block((right_x, right_x + 80.0), (60.0, 110.0), -120.0),
    }
    left = _set_up(bench, Offsets(1), bench.blocks["left"])
    flat = _set_up(bench, Offsets(2), bench.blocks["right"])
    wide = ToolData(5, 50.0, 80.0)
    for _ in range(3):
        bench.tool = wide
        facing = _passes(wide.diameter_mm)
        if is_one_file:
            look = bench.run(f"{facing}T7 M6\n{_AROUND_80}", left, "left", name="left.ngc")
        else:
            assert not bench.run(facing, left, "left", name="facing.ngc").asks
            bench.tool = TOOLS[0]
            look = bench.run(_AROUND_80, left, "left", name="around.ngc")
        assert not look.asks and not look.hits
        bench.tool = TOOLS[0]
        look = bench.run(right, flat, "right", name="right.ngc")
        assert not look.asks and not look.hits


def test_facing_the_next_part_in_the_same_vice_is_no_question(bench: Bench) -> None:
    """Vom alten sind vier Bohrungen an den Ecken bekannt, und das neue plant ein 32er in G55. Er
    fährt an beiden Enden darüber hinaus, aber nicht nach vorn und hinten (B-356)."""
    old = _set_up(bench, Offsets(1), bench.blocks["high"])
    bench.run(_holes((8, 8), (52, 8), (52, 42), (8, 42)), old, "high", name="old.ngc")
    bench.blocks["high"] = Block((60.2, 120.2), (60.1, 110.1), -105.0)
    new = _set_up(bench, Offsets(2), bench.blocks["high"])
    bench.tool = ToolData(5, 50.0, 32.0)
    face = (
        "G43\nG53 G0 Z0\nG0 X-18 Y6\nG0 Z5\nG1 Z-0.5 F600\nG1 X78\nG1 Y25\nG1 X-18\nG1 Y44\n"
        "G1 X78\nG53 G0 Z0\n"
    )
    assert not bench.run(face, new, "high", name="face.ngc").asks


@pytest.mark.parametrize("is_milled_before", [False, True])
@pytest.mark.parametrize("order", ["xyz", "zxy", "at one spot"])
def test_a_second_program_on_a_long_plate_is_no_question(
    bench: Bench, order: str, is_milled_before: bool
) -> None:
    """Das erste ging links 28 mm im Vorschub hinab. Dass Z obenauf genullt ist, zeigt trotzdem, wie
    hoch die Platte ist (B-356)."""
    bench.blocks = {"plate": Block((60.0, 260.0), (60.0, 110.0), -90.0)}
    if order == "at one spot":
        offsets = Offsets(1)
        bench.touch(90.0, 85.0, -90.0)
        for axis, reading_mm in (("z", 0.0), ("x", 30.0), ("y", 25.0)):
            offsets = bench.zero(offsets, axis, reading_mm)
        bench.go(z=0.0)
    else:
        offsets = _set_up(bench, Offsets(1), bench.blocks["plate"], order)
    if is_milled_before:
        assert not bench.run(OVER_FIRST, offsets, "plate", name="before.ngc").asks
    left = "G43\nG53 G0 Z0\nG0 X10 Y10\nG0 Z25\nG1 Z-3 F300\nG1 X40\nG1 Y40\nG0 Z25\nG53 G0 Z0\n"
    bench.run(left, offsets, "plate", name="left.ngc")
    bench.go(80.0, 80.0, 0.0)
    right = "G43\nG0 Z5\nG0 X150 Y10\nG1 Z-4 F200\nG0 Z5\n"
    assert not bench.run(right, offsets, "plate", name="right.ngc").asks


def test_two_parts_with_zero_on_the_table_ask_only_once(bench: Bench) -> None:
    """Ein Programm für zwei gleiche Teile, Z zählt vom Tisch. Das zweite Werkzeug fährt tiefer über
    sie als das erste. Bestätigt er das einmal, passt es auch beim nächsten Stück (B-356)."""
    del bench.blocks["high"]

    def part(y: float, z: float) -> str:
        return f"G0 X5 Y{y}\nG1 Z19 F600\nG1 X40\nG0 Z{z}\n"

    text = (
        f"G43\nG53 G0 Z0\nG0 X5 Y5\nG0 Z30\n{part(5, 30)}G52 X140\n{part(5, 30)}G53 G0 Z0\nT7 M6\n"
        f"G43\nG52 X0\nG0 X5 Y30\nG0 Z25\n{part(30, 25)}G52 X140\n{part(30, 25)}G53 G0 Z0\nG52 X0\n"
    )
    offsets = replace(FLAT, origin=(200.0, 60.0, -150.0))
    looks = [bench.run(text, offsets, "flat", "behind") for _ in range(4)]
    assert [look.asks for look in looks] == [True, False, False, False]


def _place_of(bench: Bench, name: str) -> WorkPlace:
    """Nenne, was der Service über das Teil weiß, an dem dieses Programm zuletzt gefräst hat."""
    (place,) = [
        one for one in bench.places.known if one.program is not None and one.program.name == name
    ]
    return place


def test_the_overrun_of_the_first_side_does_not_go_on_to_the_second(bench: Bench) -> None:
    """Die erste Seite ist nur geplant, die zweite von einem anderen Nullpunkt aus gebohrt. Was der
    Messerkopf daneben überfuhr, gehört nicht zum Teil. Sonst kostet jede Kontur daneben eine Frage.
    """
    bench.tool = TOOLS[-1]
    bench.run(_FACE, HIGH, "high", name="face.ngc")
    bench.go(z=0.0)
    bench.tool = TOOLS[0]
    second = Offsets(2, origin=(60.2, 60.1, -95.0))
    bench.run(_holes((20, 17), (40, 33)), second, "high", name="second.ngc")
    bench.blocks["flat"] = Block((140.0, 200.0), (60.0, 110.0), -130.0)
    flat = _set_up(bench, Offsets(3), bench.blocks["flat"])
    assert not bench.look(CONTOUR, flat, "flat").asks


@pytest.mark.parametrize("order", ["zxy", "zyx"])
def test_z_first_leaves_a_small_high_part_there(bench: Bench, order: str) -> None:
    """# SAFETY: Er benutzt nur G54 und nullt am flachen Teil zuerst Z. X und Y zählen da noch von
    der Ecke des hohen. Das ist klein, und trotzdem steht es noch da."""
    bench.blocks["high"] = Block((60.0, 90.0), (60.0, 90.0), -90.0)
    offsets = _set_up(bench, Offsets(1), bench.blocks["high"])
    contour = CONTOUR.replace("X64", "X34").replace("Y54", "Y34")
    bench.run(contour, offsets, "high", name="high.ngc")
    offsets = _set_up(bench, offsets, bench.blocks["flat"], order)
    bench.go(75.0, 75.0, 0.0)
    look = bench.look(DOWN_FIRST, offsets, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_a_small_part_on_the_place_of_a_plate_is_not_as_large(bench: Bench) -> None:
    """Gestern lag hier eine große Platte, heute bohrt es ein kleines hohes Teil an ihrer Ecke. Vom
    Rand der Platte gehört dazu nur, was in der Nähe liegt. Nach dem flachen weit rechts davon ist
    nicht zu fragen, sobald es das zweite Mal dran ist."""
    bench.blocks = {"plate": Block((60.0, 300.0), (60.0, 140.0), -90.0)}
    around = CONTOUR.replace("Y54", "Y84").replace("X64", "X244")
    bench.run(around, HIGH, "plate", name="plate.ngc")
    bench.blocks = {"high": BLOCKS["high"], "flat": BLOCKS["flat"]}
    small = Offsets(2, origin=(60.2, 60.1, -90.0))
    bench.run(_holes((20, 17), (40, 33)), small, "high", name="small.ngc")
    assert max(area.x[1] for area in _place_of(bench, "small.ngc").areas) < 160.0


def test_the_edge_of_the_first_side_keeps_its_narrow_cutter(bench: Bench) -> None:
    """# SAFETY: Außen herum ging ein schmaler Fräser, auf der zweiten Seite taucht ein breiter in
    der Mitte ein. Ein Messerkopf am Teil daneben kommt dem Rand so nahe wie zuvor."""
    bench.run(CONTOUR, HIGH, "high", name="contour.ngc")
    bench.go(z=0.0)
    bench.tool = ToolData(5, 50.0, 40.0)
    second = Offsets(2, origin=(60.2, 60.1, -90.0))
    middle = "G43\nG53 G0 Z0\nG0 X30 Y25\nG0 Z5\nG1 Z-1 F600\nG1 X32\nG53 G0 Z0\n"
    bench.run(middle, second, "high", name="middle.ngc")
    # Der Messerkopf endet 26 mm neben der Kontur und reicht 40 mm weit.
    bench.blocks["flat"] = Block((192.0, 252.0), (60.0, 110.0), -130.0)
    flat = _set_up(bench, Offsets(3), bench.blocks["flat"])
    bench.tool = TOOLS[-1]
    look = bench.look(_FACE, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(40.5)}


@pytest.mark.parametrize("system", [1, 2])
@pytest.mark.parametrize("is_third", [False, True])
@pytest.mark.parametrize("flat_cuts", [CONTOUR.replace("X-4", "X2"), _holes((10, 15), (50, 35))])
def test_what_comes_with_the_edge_is_not_its_own(
    bench: Bench, flat_cuts: str, is_third: bool, system: int
) -> None:
    """# SAFETY: Gleich hohe stehen dicht nebeneinander und sind in einem Zug geplant, das linke
    danach auch gebohrt. In die Mitte kommt ein flaches. Zu dem gehört jetzt ein Stück der geplanten
    Fläche, und das reicht bis über die Bohrungen links. Die stehen trotzdem noch da, auch wenn
    danach jemand rechts daran arbeitet."""
    bench.blocks["flat"] = Block((128.0, 188.0), (60.0, 110.0), -90.0)
    bench.blocks["third"] = Block((220.0, 280.0), (60.0, 110.0), -90.0)
    bench.tool = TOOLS[-1]
    bench.run(_FACE.replace("X102", "X270"), HIGH, *bench.blocks, name="face.ngc")
    bench.go(z=0.0)
    bench.tool = TOOLS[0]
    left = replace(HIGH, system=system)
    bench.run(_holes((35, 10), (55, 40)), left, "high", name="left.ngc")
    bench.blocks["flat"] = Block((128.0, 188.0), (60.0, 110.0), -130.0)
    flat = Offsets(3, origin=(128.0, 60.0, -130.0))
    bench.run(flat_cuts, flat, "flat", name="flat.ngc")
    if is_third:
        third = Offsets(4, origin=(220.0, 60.0, -90.0))
        bench.run(_holes((5, 25)), third, "third", name="third.ngc")
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    if system != 1:
        assert "left.ngc" in _names(one.place for one in look.work.meetings)


@pytest.mark.parametrize("is_zeroed_again", [False, True])
@pytest.mark.parametrize("is_drilled", [False, True])
def test_the_edge_clears_nothing_from_the_same_zero_system(
    bench: Bench, is_drilled: bool, is_zeroed_again: bool
) -> None:
    """# SAFETY: Gleich hohe stehen dicht nebeneinander und sind in einem Zug geplant, das rechte
    danach von G55 aus gefräst. Links kommt ein flaches hinein, und dafür nullt er G55 neu. Zu dem
    gehört dann auch ein Stück der geplanten Fläche rechts. Das rechte steht trotzdem noch da, auch
    wenn er noch einmal nullt."""
    contour = CONTOUR.replace("X64", "X54")
    high_cuts = _holes((5, 15), (30, 35)) if is_drilled else contour.replace("X-4", "X2")
    flat_cuts = _holes((10, 15), (40, 35)) if is_drilled else contour
    bench.blocks = {
        "flat": Block((60.0, 110.0), (60.0, 110.0), -90.0),
        "high": Block((118.0, 168.0), (60.0, 110.0), -90.0),
    }
    bench.tool = TOOLS[-1]
    bench.run(_FACE.replace("X102", "X128"), HIGH, "high", "flat", name="face.ngc")
    bench.go(z=0.0)
    bench.tool = TOOLS[0]
    right = Offsets(2, origin=(118.0, 60.0, -90.0))
    bench.run(high_cuts, right, "high", name="right.ngc")
    bench.blocks["flat"] = Block((60.0, 110.0), (60.0, 110.0), -130.0)
    left = _set_up(bench, right, bench.blocks["flat"])
    bench.run(flat_cuts, left, "flat", name="left.ngc")
    if is_zeroed_again:
        bench.touch(80.0, 85.0, -130.0)
        left = bench.zero(left)
    assert any(area.has((123.0, 75.0)) for area in _place_of(bench, "right.ngc").areas)
    bench.go(150.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, left, "flat")
    assert "right.ngc" in _names(one.place for one in look.work.meetings)
    assert look.hits == {"high": pytest.approx(35.0)}


@pytest.mark.parametrize("cuts", [CONTOUR.replace("X-4", "X2"), _holes((10, 15), (50, 35))])
def test_what_is_touched_in_the_edge_of_the_next_part_stays_known(bench: Bench, cuts: str) -> None:
    """# SAFETY: Zwei gleich hohe sind in einem Zug geplant. Links kommt ein höheres hinein, an dem
    er schon nullt, und rechts ein flaches. Zu dem gehört nach dem Fräsen ein Stück der geplanten
    Fläche, und das reicht bis zu der Stelle, an der er links genullt hat."""
    bench.blocks["flat"] = Block((128.0, 188.0), (60.0, 110.0), -90.0)
    bench.tool = TOOLS[-1]
    bench.run(_FACE.replace("X102", "X170"), HIGH, "high", "flat", name="face.ngc")
    bench.go(z=0.0)
    bench.tool = TOOLS[0]
    bench.blocks = {
        "high": replace(BLOCKS["high"], top_mm=-80.0),
        "flat": Block((128.0, 188.0), (60.0, 110.0), -130.0),
    }
    bench.touch(100.0, 85.0, -80.0)
    bench.zero(Offsets(2, origin=(60.0, 60.0, -90.0)))
    flat = Offsets(3, origin=(128.0, 60.0, -130.0))
    bench.go(z=0.0)
    bench.run(cuts, flat, "flat", name="flat.ngc")
    assert 2 in {one.system for one in bench.places.known}


@pytest.mark.parametrize("is_table", [False, True])
def test_a_stopped_part_is_not_taken_over_by_the_one_beside(bench: Bench, is_table: bool) -> None:
    """# SAFETY: Am hohen hat er genullt, und der Messerkopf lief über den Platz daneben, bis er
    stoppte. Dann bohrt er dort ein flaches. Das hohe gehört danach nicht zu dem, auch dann nicht,
    wenn Z für beide vom Tisch zählt."""
    bench.blocks["flat"] = Block((135.0, 195.0), (60.0, 110.0), -130.0)
    offsets = _set_up(bench, Offsets(1), bench.blocks["high"], "zxy")
    holes, face = _holes((8, 10), (8, 40)), _FACE
    if is_table:
        bench.touch(30.0, 30.0, -150.0)
        offsets = bench.zero(offsets)
        bench.go(z=0.0)
        holes, face = _raised(holes, 20.0), _raised(face, 60.0)
    bench.tool = TOOLS[-1]
    look = bench.look(face, offsets, "high")
    bench.drive(look, "face.ngc", stops_after=len(look.way) - 1)
    bench.go(z=0.0)
    bench.tool = TOOLS[0]
    flat = replace(offsets, origin=(135.0, 60.0, -150.0 if is_table else -130.0))
    bench.run(holes, flat, "flat", name="flat.ngc")
    assert not any(area.has((90.0, 85.0)) for area in _place_of(bench, "flat.ngc").areas)
    bench.go(90.0, 80.0, 0.0)
    first = _raised(DOWN_FIRST, 20.0) if is_table else DOWN_FIRST
    look = bench.look(first, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


@pytest.mark.parametrize("is_drilled", [False, True])
def test_the_one_beside_only_ends_the_overrun(bench: Bench, is_drilled: bool) -> None:
    """# SAFETY: Vom hohen ist nur bekannt, dass ein Messerkopf es geplant hat. Dessen Bahn reicht
    weit über den Platz daneben, und dort geht jetzt eine Kontur um das flache. Das hohe steht noch,
    nur sein Überlauf ist vorbei. Wer dort bohrt, wird nicht mehr gefragt."""
    bench.blocks["flat"] = Block((130.0, 190.0), (60.0, 110.0), -130.0)
    bench.tool = TOOLS[-1]
    bench.run(_FACE, HIGH, "high", name="face.ngc")
    bench.go(z=0.0)
    bench.tool = TOOLS[0]
    if is_drilled:
        assert not bench.run(_holes((8, 20), (20, 20)), HIGH, "high", name="drill.ngc").asks
        assert _place_of(bench, "drill.ngc").overrun_mm == (40.0, 3.0)
    flat = Offsets(2, origin=(130.0, 60.0, -130.0))
    bench.run(CONTOUR, flat, "flat", name="flat.ngc")
    assert not bench.look(_holes((8, 8), (8, 42)), flat, "flat").asks
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_with_only_one_zero_point_the_overrun_clears_nothing(bench: Bench) -> None:
    """# SAFETY: Er benutzt nur G54 und hat es für das flache neu genullt, 8 mm neben dem hohen. Der
    Messerkopf geht weit in das hohe hinein. Das ist deshalb nicht weg (B-351)."""
    bench.blocks["flat"] = Block((128.0, 188.0), (60.0, 110.0), -130.0)
    offsets = _set_up(bench, Offsets(1), bench.blocks["high"])
    bench.run(CONTOUR, offsets, "high", name="high.ngc")
    offsets = _set_up(bench, offsets, bench.blocks["flat"])
    bench.tool = TOOLS[-1]
    look = bench.look(_FACE, offsets, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(40.5)}


@pytest.mark.parametrize("layers", [(59.0,), (20.0,)], ids=["flat cut", "deep plunge"])
def test_with_zero_on_the_table_a_dry_run_frees_nothing_either(
    bench: Bench, layers: tuple[float, ...]
) -> None:
    """# SAFETY: Z zählt vom Tisch, und das Programm fräst erst das flache und dann das hohe. Zur
    Probe läuft es ohne Teile. Auch wer das hohe gleich 40 mm tief anschneidet, hat nicht gezeigt,
    dass darüber Luft ist."""
    table = Offsets(1, origin=(60.0, 60.0, -150.0))
    flat = _raised(DOWN_FIRST, 20.0)
    cuts = "".join(f"G1 Z{z} F600\nG1 X40\nG1 X5\n" for z in layers)
    high = f"G53 G0 Z0\nG0 X5 Y5\nG0 Z65\n{cuts}"
    both = f"G52 X140\n{flat}G53 G0 Z0\nG52 X0\n{high}{PARKS}"
    bench.go(0.0, 80.0, 0.0)
    blocks, bench.blocks = bench.blocks, {}
    assert bench.run(both, table, name="both.ngc").asks
    bench.blocks = blocks
    look = bench.look(both, table, "high", "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_where_the_last_plunge_began_shows_the_top(bench: Bench) -> None:
    """Dieses CAM kommt von 25 mm im Vorschub bis dicht über das Teil und taucht erst von dort ein.
    Z ist getippt. Das zweite Programm fährt tiefer über dieselbe Platte, und das ist keine Frage
    (B-356)."""
    bench.blocks = {"plate": Block((60.0, 260.0), (60.0, 110.0), -90.0)}
    left = (
        "G43\nG53 G0 Z0\nG0 X10 Y10\nG0 Z25\nG1 Z1 F1000\nG1 Z-3 F300\nG1 X40\nG1 Y40\nG0 Z25\n"
        "G53 G0 Z0\n"
    )
    bench.run(left, HIGH, "plate", name="left.ngc")
    bench.go(80.0, 80.0, 0.0)
    right = "G43\nG0 Z5\nG0 X150 Y10\nG1 Z-4 F200\nG0 Z5\n"
    assert not bench.run(right, HIGH, "plate", name="right.ngc").asks


HIGH_ON = {
    "left": (Block((60.0, 125.0), (60.0, 140.0), -90.0), (62.0, 8.0), 0),
    "right": (Block((235.0, 300.0), (60.0, 140.0), -90.0), (3.0, 8.0), 1),
    "in front": (Block((140.0, 220.0), (-20.0, 45.0), -90.0), (8.0, 62.0), 0),
    "behind": (Block((140.0, 220.0), (155.0, 220.0), -90.0), (8.0, 3.0), 3),
}
"""Ein hohes Teil auf jeder Seite des flachen, 15 mm daneben, wo es am Rand zum flachen gebohrt ist,
und welche Bohrung des flachen genau gegenüberliegt."""


@pytest.mark.parametrize("side", HIGH_ON)
def test_the_other_part_ends_where_the_own_one_begins(bench: Bench, side: str) -> None:
    """Das eigene ist 80 mm lang und nur an den Ecken gebohrt, zuerst gegenüber dem hohen. Von Loch
    zu Loch fährt es tiefer, als das hohe daneben hoch ist. Durch das eigene hindurch reicht das
    aber nicht (B-357)."""
    block, hole, first = HIGH_ON[side]
    bench.blocks = {"flat": Block((140.0, 220.0), (60.0, 140.0), -130.0), "high": block}
    high = Offsets(1, origin=(block.x[0], block.y[0], -90.0))
    bench.run(_holes(hole), high, "high", name="high.ngc")
    flat = Offsets(2, origin=(140.0, 60.0, -130.0))
    corners = [(8, 8), (72, 8), (72, 72), (8, 72)]
    look = bench.look(_holes(*corners[first:], *corners[:first]), flat, "flat")
    assert not look.asks and not look.hits


@pytest.mark.parametrize("is_turned", [False, True])
def test_past_the_own_part_the_other_one_may_still_reach(bench: Bench, is_turned: bool) -> None:
    """# SAFETY: Das hohe steht schräg hinter dem eigenen Teil. Dort hält das eigene es nicht auf,
    und auf dem Weg zur zweiten Bohrung reicht es herein."""

    def block(x: tuple[float, float], y: tuple[float, float], top_mm: float) -> Block:
        return Block(y, x, top_mm) if is_turned else Block(x, y, top_mm)

    def spots(*places: tuple[float, float]) -> str:
        return _holes(*((y, x) if is_turned else (x, y) for x, y in places))

    bench.blocks = {
        "high": block((140.0, 250.0), (80.0, 145.0), -90.0),
        "near": block((200.0, 215.0), (60.0, 75.0), -130.0),
        "far": block((290.0, 310.0), (140.0, 160.0), -130.0),
    }
    bench.run(spots((190, 135)), Offsets(1, origin=(0.0, 0.0, -90.0)), "high", name="high.ngc")
    offsets = Offsets(2, origin=(0.0, 0.0, -130.0))
    look = bench.look(spots((205, 65), (300, 150)), offsets, "near", "far")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_the_own_overrun_is_no_part(bench: Bench) -> None:
    """# SAFETY: Vom hohen rechts kennt niemand den Rand, nur eine Bohrung. Der Messerkopf läuft bis
    dorthin über. Dass da nichts steht, heißt das nicht: Danach fährt der schmale Fräser genau dort
    entlang, von einer Bohrung davor zu einer dahinter."""
    bench.blocks = {
        "flat": Block((60.0, 120.0), (60.0, 110.0), -130.0),
        "high": Block((195.0, 255.0), (60.0, 110.0), -90.0),
    }
    high = Offsets(1, origin=(195.0, 60.0, -90.0))
    bench.run(_holes((45, 25)), high, "high", name="high.ngc")
    bench.go(z=0.0)
    bench.tool = TOOLS[-1]
    drills = "T5 M6\nG43\nG0 X137 Y-15\nG0 Z5\nG1 Z-4 F200\nG0 Z5\nG0 Y65\nG1 Z-4\nG0 Z5\n"
    look = bench.look(_FACE + drills, Offsets(2, origin=(60.0, 60.0, -130.0)), "flat")
    assert look.asks and look.hits.keys() == {"high"}


def test_a_faced_plate_does_not_end_at_the_contour_in_it(bench: Bench) -> None:
    """# SAFETY: Aus einer großen geplanten Platte ist ein kleineres Teil herausgefräst. Ihr Rand
    steht noch, und der Messerkopf am Teil daneben fährt hinein (B-357)."""
    bench.blocks = {
        "plate": Block((60.0, 260.0), (60.0, 110.0), -90.0),
        "flat": Block((275.0, 335.0), (60.0, 110.0), -130.0),
    }
    bench.tool = wide = ToolData(5, 50.0, 40.0)
    bench.run(_passes(40.0, 200.0), HIGH, "plate", name="face.ngc")
    bench.go(z=0.0)
    bench.tool = TOOLS[0]
    inner = CONTOUR.replace("X-4", "X26").replace("X64", "X174")
    bench.run(inner, HIGH, "plate", name="inner.ngc")
    flat = Offsets(2, origin=(275.0, 60.0, -130.0))
    bench.go(z=0.0)
    bench.tool = wide
    look = bench.look(_passes(40.0, 60.0), flat, "flat")
    assert look.asks and look.hits == {"plate": pytest.approx(40.5)}


# ---- Umspannen, Serien und Werkzeuge -------------------------------------------------------------


def test_a_way_that_was_free_stays_free_until_something_comes(bench: Bench) -> None:
    """# SAFETY: Das hohe Teil ist fertig und weg. In der Serie danach fragt der Dialog nur einmal.
    Sobald dort wieder jemand fräst oder nullt, steht dort wieder etwas."""
    text = DOWN_FIRST + PARKS
    _ran(bench, end=PARKS)
    del bench.blocks["high"]
    assert bench.run(text, FLAT, "flat", name="flat").asks
    for _ in range(3):
        assert not bench.run(text, FLAT, "flat", name="flat").asks
    # Von woanders aus und tiefer ist es ein anderer Weg.
    lower = replace(FLAT, origin=(200.0, 60.0, -140.0))
    assert bench.look(text, lower, "flat").asks
    bench.go(0.0, 90.0)
    assert bench.look(text, FLAT, "flat").asks
    bench.go(0.0, 80.0)
    assert not bench.look(text, FLAT, "flat").asks
    assert bench.look(f"T10 M6\n{text}", FLAT, "flat").asks  # Der Messerkopf braucht mehr Platz.
    # Ein neues hohes ist gespannt.
    bench.blocks["high"] = BLOCKS["high"]
    ways = bench.places
    bench.run(text, HIGH, "high", name="high.ngc")
    look = bench.look(text, FLAT, "flat")
    assert look.asks and look.hits
    # Ebenso, wenn erst jemand daran genullt hat.
    bench.places = ways
    bench.touch(63.0, 63.0, -90.0)
    bench.zero(HIGH)
    bench.go(0.0, 80.0, 0.0)
    assert bench.look(text, FLAT, "flat").asks


def test_two_parts_under_one_name_are_two_programs(bench: Bench) -> None:
    """# SAFETY: Manche speichern jedes Teil als „job.ngc“. Der Weg, den eines davon ohne Schaden
    fuhr, blieb frei, nachdem das andere dort das hohe Teil gefräst hatte."""
    _ran(bench)
    del bench.blocks["high"]
    bench.go(0.0, 80.0, 0.0)
    assert bench.run(DOWN_FIRST, FLAT, "flat", name="job.ngc").asks
    bench.go(0.0, 80.0, 0.0)
    assert not bench.run(DOWN_FIRST, FLAT, "flat", name="job.ngc").asks
    bench.blocks["high"] = BLOCKS["high"]
    bench.go_over(HIGH)
    bench.run(f"{DOWN_FIRST}G0 Z9\n", HIGH, "high", name="job.ngc")
    bench.go(0.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_the_way_over_its_own_part_is_free_only_for_the_same_program(bench: Bench) -> None:
    """# SAFETY: „job.ngc“ fährt zuerst 2 mm über sein flaches Teil, und das ist bestätigt. Dann
    liegt dort ein höheres, das ein anderes „job.ngc“ gefräst hat."""
    low_first = "G43\nG53 G0 Z0\nG0 X-20 Y20\nG0 Z2\nG0 X10\nG0 Z15\nG1 Z-1 F600\nG1 X50\nG0 Z15\n"
    bench.go_over(FLAT)
    assert bench.run(low_first, FLAT, "flat", name="job.ngc").asks
    bench.go_over(FLAT)
    assert not bench.look(low_first, FLAT, "flat").asks
    bench.blocks["flat"] = replace(BLOCKS["flat"], top_mm=-100.0)
    higher = Offsets(3, origin=(200.5, 60.0, -100.0))
    bench.go_over(higher)
    bench.run(OVER_FIRST, higher, "flat", name="job.ngc")
    bench.go_over(FLAT)
    look = bench.look(low_first, FLAT)
    assert look.asks and look.hits == {"flat": pytest.approx(31.0)}


def test_where_he_has_only_zeroed_the_milled_part_takes_its_place(bench: Bench) -> None:
    """Er hat an diesem Teil zuerst G54 genullt und nimmt dann doch G55. Genau gleich wird das von
    Hand nie. Nach der Kontur ist nach dem Nullen von davor nicht mehr zu fragen."""
    _set_up(bench, Offsets(1), Block((60.2, 120.0), (60.1, 110.0), -90.0))
    offsets = _set_up(bench, Offsets(2), bench.blocks["high"])
    assert not bench.run(CONTOUR, offsets, "high", name="around.ngc").asks
    assert _names(bench.places.known) == {"around.ngc"}


def test_what_he_has_touched_elsewhere_stays(bench: Bench) -> None:
    """# SAFETY: Mit G54 hat er X am hohen und Z am flachen genullt. Mit G55 fräst er nur das
    flache. Am hohen steht noch, was er dort berührt hat."""
    bench.touch(57.0, 75.0, -95.0)
    offsets = bench.zero(Offsets(1), "x", -3.0)
    bench.go(z=0.0)
    bench.touch(220.0, 75.0, -130.0)
    bench.zero(offsets, "z")
    flat = _set_up(bench, Offsets(2), bench.blocks["flat"])
    bench.run(CONTOUR, flat, "flat", name="around.ngc")
    assert _names(bench.places.known) == {None, "around.ngc"}
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, flat, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_a_way_is_free_only_for_what_went_there(bench: Bench) -> None:
    """# SAFETY: Das hohe ist weg, ein Klotz daneben nicht. Mit dem dünnen Fräser kam er daran
    vorbei, mit dem Messerkopf nicht."""
    _ran(bench)
    bench.blocks = {"flat": BLOCKS["flat"], "beside": Block((60.0, 120.0), (100.0, 110.0), -90.0)}
    bench.go(-60.0, 65.0, 0.0)
    assert bench.run(DOWN_FIRST, FLAT, "flat").asks
    bench.go(-60.0, 65.0, 0.0)
    assert not bench.look(DOWN_FIRST, FLAT, "flat").asks
    bench.tool = replace(bench.tool, diameter_mm=80.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits == {"beside": pytest.approx(35.0)}


def test_a_way_below_the_top_of_the_new_part_is_not_free(bench: Bench) -> None:
    """# SAFETY: Neu gespannt ist dort eines, das nur seitlich tief unten gefräst wird. Der Weg
    liegt über diesem Schnitt und trotzdem 5 mm unter seiner Oberseite."""
    _ran(bench)
    del bench.blocks["high"]
    bench.go(-40.0, 80.0, 0.0)
    assert bench.run(DOWN_FIRST, FLAT, "flat", name="flat.ngc").asks
    bench.blocks["high"] = Block((60.0, 120.0), (60.0, 110.0), -120.0)
    side = "G43\nG53 G0 Z0\nG0 X-10 Y-4\nG0 Z-15\nG1 X70 F600\nG53 G0 Z0\n"
    bench.go_over(HIGH)
    bench.run(side, replace(HIGH, origin=(60.0, 60.0, -120.0)), "high", name="side.ngc")
    bench.go(-40.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(5.0)}


def test_a_way_above_every_cut_stays_free(bench: Bench) -> None:
    """Zwei gleich hohe Teile, aber ein Programm fährt 15 mm darüber und das andere nur 5 mm. Einmal
    nachgesehen genügt: Das Teil selbst reicht nicht so weit."""
    higher = DOWN_FIRST.replace("Z5", "Z15")
    asked = []
    for _ in range(3):
        assert not bench.run(higher, FLAT, "flat", name="flat").asks
        asked.append(bench.run(DOWN_FIRST, BEHIND, "behind", name="behind").asks)
    assert asked == [True, False, False]


# ---- Was der Service nicht weiß ------------------------------------------------------------------


def test_one_long_slot_counts_from_its_beginning(bench: Bench) -> None:
    """# SAFETY: Neben dem Teil im Eilgang hinab, dann eine einzige Gerade. Vom Schnitt blieb nur
    ihr Ende übrig."""
    slot = "G43\nG0 Z5\nG0 X-150 Y5\nG0 Z-1\nG1 X20 F600\nG0 Z5\n"
    (place,) = bench.look(slot, HIGH, "high").work.places
    assert place.areas == (Area((-90.0, 80.0), (65.0, 65.0)),)
    assert place.solid_until_mm == pytest.approx(-90.0)


def test_a_plate_is_larger_than_what_is_milled_of_it(bench: Bench) -> None:
    """# SAFETY: In die hohe Platte war nur ein Loch zu bohren, oder nur eine Nut an ihrer vorderen
    Kante. Ein Stück daneben ist sie genauso hoch."""
    for text in (ONE_HOLE, "G43\nG0 Z5\nG0 X5 Y2\nG1 Z-1 F600\nG1 X40\nG0 Z5\n"):
        bench.places = WorkPlaces(is_complete=True)
        bench.run(text, HIGH, "high")
        for x, y in ((62.0, 62.0), (118.0, 108.0), (118.0, 62.0)):
            bench.go(x, y, 0.0)
            look = bench.look("G43\nG0 Z5\n", FLAT)
            assert look.hits and look.asks, (text, x, y)


def test_a_plate_goes_on_to_its_zero_point(bench: Bench) -> None:
    """# SAFETY: Das einzige Loch liegt 180 mm neben dem Nullpunkt. Das Werkzeug steht dort, wo es
    noch gar nichts gibt außer der Platte."""
    bench.blocks["high"] = Block((60.0, 260.0), (60.0, 110.0), -90.0)
    bench.blocks["flat"] = Block((-20.0, 40.0), (60.0, 110.0), -130.0)
    bench.run(ONE_HOLE.replace("X30", "X180"), HIGH, "high", name="high.ngc")
    bench.go(70.0, 70.0, 0.0)
    look = bench.look(DOWN_FIRST, replace(FLAT, origin=(-20.0, 60.0, -130.0)), "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_a_part_that_is_only_zeroed_may_reach_anywhere(bench: Bench) -> None:
    """# SAFETY: Berührt hat er nur eine Ecke. Die Platte ist 400 mm lang."""
    bench.blocks["high"] = Block((60.0, 460.0), (60.0, 110.0), -90.0)
    bench.blocks["flat"] = Block((500.0, 560.0), (60.0, 110.0), -130.0)
    bench.touch(63.0, 63.0, -90.0)
    bench.zero(HIGH)
    bench.go(400.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, replace(FLAT, origin=(500.0, 60.0, -130.0)), "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_a_wide_cutter_meets_what_lies_further_off(bench: Bench) -> None:
    """# SAFETY: Der Messerkopf ist 80 mm breit. Seine Mitte fährt 78 mm neben allem vorbei, was am
    hohen gefräst ist, und sein Rand 7 mm tief in dessen Kante."""
    bench.blocks["high"] = Block((60.0, 145.0), (60.0, 110.0), -90.0)
    _ran(bench)
    bench.tool = TOOLS[-1]
    bench.go(178.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_a_face_mill_beside_a_high_part(bench: Bench) -> None:
    """# SAFETY: Am flachen fräst ein 80-mm-Messerkopf plan. Seine Mitte bleibt 30 mm vom hohen weg,
    und sein Rand fährt hinein. In der Mitte des flachen passt er vorbei."""
    bench.blocks["flat"] = Block((135.0, 215.0), (60.0, 110.0), -130.0)
    beside = replace(FLAT, origin=(135.0, 60.0, -130.0))
    contour = "G43\nG0 Z5\nG0 X-3 Y-3\nG1 Z-9 F600\nG1 Y53\nG1 X63\nG1 Y-3\nG1 X-3\nG0 Z5\n"
    _ran(bench, contour)
    for x, hits in ((15, {"high": pytest.approx(41.0)}), (40, {})):
        faces = f"T10 M6\nG43\nG53 G0 Z0\nG0 X{x} Y-45\nG0 Z-1\nG1 Y95 F600\nG53 G0 Z0\n"
        bench.go(165.0, 20.0, 0.0)
        look = bench.look(faces, beside, "flat")
        assert look.hits == hits and look.asks is bool(hits), x


def test_without_its_length_the_tip_is_deeper_than_the_control_says(bench: Bench) -> None:
    """# SAFETY: Nach G49 rechnet LinuxCNC mit der Spindelnase. Die Spitze ist 50 mm tiefer."""
    _ran(bench)
    bench.go_over(HIGH)
    look = bench.look("G49\nG0 Z80\nG0 X5 Y5\n", FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(10.0)}


def test_where_the_operator_puts_the_tool_it_is_at_its_part(bench: Bench) -> None:
    """Es nennt keine Stelle und fräst, wo er es hinstellt. Am selben Nullpunkt ist das sein
    Teil."""
    bench.run(DOWN_FIRST, FLAT, "flat", name="flat.ngc")
    bench.touch(280.0, 90.0, -128.0)
    slot = "G43\nG91\nG1 X-30 Z-4 F600\nG1 X-20\nG90\nG0 Z5\n"
    assert bench.look(slot, FLAT, "flat").lines == []


def test_without_a_length_two_tools_cannot_be_compared(bench: Bench) -> None:
    """# SAFETY: T8 und T9 stehen ohne Länge in der Tabelle, und jedes Teil ist mit seinem eigenen
    genullt. In Wahrheit ist T9 50 mm länger."""
    without = DOWN_FIRST.replace("G43\n", "")
    bench.tool = ToolData(8, 0.0, 6.0)
    bench.run(without, HIGH, "high")
    assert not bench.look(without, HIGH, "high").asks
    bench.tool = ToolData(9, 0.0, 6.0)
    longer = replace(FLAT, origin=(200.0, 60.0, -80.0))
    (first, *_) = bench.look(without, longer).work.meetings
    assert (first.leg.tool, first.deeper_mm) == (9, None)
    # Auch zwei davon in einem Programm sagen nichts über die Höhe.
    bench.run(f"{without}T8 M6\nG0 X9 Y9\n{MILLS}", longer)
    assert bench.places.known[-1].free_above_mm is None


def test_an_empty_spindle_is_not_trusted(bench: Bench) -> None:
    """# SAFETY: Nach einem Neustart weiß LinuxCNC nicht, was steckt. Die Spitze ist dann um die
    ganze Länge tiefer."""
    _ran(bench)
    bench.tool = ToolData(0, 0.0, 0.0)
    bench.go(0.0, 80.0, -60.0)
    (first, *_) = bench.look("G0 X-10 Y0\n", FLAT).work.meetings
    assert (first.leg.tool, first.deeper_mm) == (0, None)


# ---- Was ein Programm von seinem Teil zeigt ------------------------------------------------------


def test_a_way_written_as_a_feed_is_no_cut(bench: Bench) -> None:
    """# SAFETY: Manches CAM schreibt jede Fahrt mit G1, auch die von hier zum Teil. Galt sie als
    Schnitt, hatte das Programm dort angeblich selbst gefräst, wo das hohe Teil steht."""
    _ran(bench)
    bench.go_over(HIGH)
    ramp = "G43\nG1 Z5 F2000\nG1 X5 Y5\nG1 X40 Z-1 F600\nG1 X5\nG0 Z5\n"
    look = bench.look(ramp, FLAT, "flat")
    assert look.hits == {"high": pytest.approx(35.0)}
    assert look.lines == [2, 3]
    # Steht dort nichts, ist nichts zu fragen.
    bench.places = WorkPlaces(is_complete=True)
    assert not bench.look(ramp, FLAT, "flat").asks


@pytest.mark.parametrize(
    ("text", "free_above_mm", "reaches_until_mm", "areas"),
    [
        (DOWN_FIRST, -125.0, -130.0, [((205.0, 240.0), (65.0, 90.0))]),
        # Zum Umspannen fährt es hoch. Darunter ist trotzdem Luft.
        (f"{DOWN_FIRST}G0 Z50\nG0 X0 Y0\n", -125.0, -130.0, [((205.0, 240.0), (65.0, 90.0))]),
        # Zwischen zwei Schnitten über eine Spannpratze hinweg. Dort ist erst ab 40 mm sicher Luft.
        (
            "G43\nG0 X5 Y5\nG0 Z5\nG1 Z-1 F600\nG0 Z40\nG0 X9 Y9\nG0 Z5\nG1 Z-1\nG0 Z5\n",
            -90.0,
            -125.0,
            [((205.0, 205.0), (65.0, 65.0)), ((209.0, 209.0), (69.0, 69.0))],
        ),
        # Nur ganz oben zur Seite: Wie hoch es dort ist, weiß niemand. Der Fräser ging in einem Zug
        # durch alles hindurch, was darüber ist.
        ("G43\nG53 G0 Z0\nG0 X5 Y5\nG1 Z-1 F600\nG1 X9\n", None, -50.0, [((205, 209), (65, 65))]),
        # Ebenso neben dem Teil hinab und von der Seite hinein.
        ("G43\nG0 X-9 Y0\nG0 Z-5\nG1 X40 F600\n", None, -134.0, [((191.0, 240.0), (60, 60))]),
        # Zwei Konturen, jede von ganz oben neben das Teil. So hoch wie die flachere ist keine Luft.
        (
            "G43\nG53 G0 Z0\nG0 X-9 Y0\nG0 Z-2\nG1 X10 F600\nG53 G0 Z0\nG0 X50\nG0 Z-5\nG1 X69\n"
            "G53 G0 Z0\n",
            None,
            -131.0,
            [((191.0, 210.0), (60.0, 60.0)), ((250.0, 269.0), (60.0, 60.0))],
        ),
        # In dieser Höhe steht es schon. Das Programm nennt sie trotzdem.
        ("G43\nG0 Z60\nG0 X5 Y5\nG1 Z-1 F600\nG1 X9\n", -70.0, -70.0, [((205, 209), (65, 65))]),
        # Hier nennt es keine, bevor es schneidet. Sie ist nur die vom Start.
        ("G43\nG0 X5 Y5\nG1 Z-1 F600\nG1 X9\nG0 Z5\n", None, -70.0, [((205, 209), (65, 65))]),
        # Alles liegt tiefer als Z0. Der ist aber meist die Oberseite.
        ("G43\nG0 Z-2\nG0 X5 Y5\nG1 Z-3 F600\nG1 X9\n", -129.0, -132.0, [((205, 209), (65, 65))]),
        # Alles im Vorschub, auch über dem Teil: So schreibt es manches CAM.
        (
            "G43\nG1 Z15 F900\nG1 X5 Y5\nG1 Z2\nG1 Z-1\nG1 X9\nG1 Z15\nG1 X50 Y40\nG1 Z-1\nG1 Z15\n"
            "G1 X0 Y0\nG0 Z40\nG0 X9\n",
            -115.0,
            -115.0,
            [((205.0, 209.0), (65.0, 65.0)), ((250.0, 250.0), (100.0, 100.0))],
        ),
        # In einer Tasche in Stufen hinab, und dazwischen nur ein wenig hoch.
        (
            "G43\nG0 Z5\nG0 X5 Y5\nG1 Z-1 F600\nG1 X9\nG1 Z-2\nG1 X5 Y9\nG0 Z-1\nG0 X9\nG1 Z-3\n",
            -125.0,
            -130.0,
            [((205.0, 209.0), (65.0, 69.0))],
        ),
        # Wo es steht, statt an einer eigenen Stelle.
        ("G43\nG0 Z5\nG1 Z-3 F600\nG1 X40\n", -125.0, -132.0, [((5.0, 240.0), (6.0, 6.0))]),
        # Ganz oben im Vorschub zur Seite, auch zwischen zwei Schnitten.
        (
            "G43\nG53 G0 Z0\nG1 X5 Y5 F5000\nG0 Z5\nG1 Z-1 F600\nG53 G0 Z0\nG1 X50 F5000\n"
            "G0 Z5\nG1 Z-1 F600\nG53 G0 Z0\n",
            -125.0,
            -125.0,
            [((205.0, 205.0), (65.0, 65.0)), ((250.0, 250.0), (65.0, 65.0))],
        ),
        # Zwei Lagen von ganz oben. Wie hoch es fährt, zeigt es erst danach.
        (
            "G43\nG53 G0 Z0\nG0 X-6 Y-6\nG0 Z-2\nG1 X66 F600\nG0 Z-4\nG1 X-6\nG0 Z15\nG0 X0 Y0\n",
            -115.0,
            -131.0,
            [((194.0, 266.0), (54.0, 54.0))],
        ),
        # Alles im Vorschub, auch die Fahrt hinab bis dicht über das Teil und quer darüber.
        (
            "G43\nG53 G0 Z0\nG0 X-40 Y5\nG1 Z3 F2000\nG1 X40\nG1 Z-1\nG1 X5\nG53 G0 Z0\n",
            None,
            -130.0,
            [((205.0, 240.0), (65.0, 65.0))],
        ),
        # Es fährt nur, oder es verweilt nur.
        ("G43\nG0 Z5\nG0 X5 Y5\n", None, None, []),
        ("G4 P1\n", None, None, []),
    ],
)
def test_what_a_program_tells_about_its_part(
    bench: Bench,
    text: str,
    free_above_mm: float | None,
    reaches_until_mm: float | None,
    areas: list[tuple[tuple[float, float], tuple[float, float]]],
) -> None:
    bench.go(5.0, 6.0, -20.0)
    places = bench.look(text, FLAT, "flat").work.places
    if not areas:
        assert places == ()
        return
    (place,) = places
    assert (place.system, place.zero, place.program) == (2, zero_in(FLAT), None)
    assert place.free_above_mm == pytest.approx(free_above_mm)
    heights = [one for one in (place.solid_until_mm, place.begun_mm) if one is not None]
    assert max(heights) == pytest.approx(reaches_until_mm)
    found = [(*area.x, *area.y) for area in place.areas]
    assert found == [pytest.approx((*x, *y)) for x, y in areas]


@pytest.mark.parametrize("step", ["G0 Z54\n", "G0 X70\nG0 Z54\n", "G0 X70\nG1 Z54\n"])
def test_a_layer_is_no_height_to_travel_at(bench: Bench, step: str) -> None:
    """# SAFETY: Eine Kontur in zwei Lagen, von ganz oben neben das Teil. Der Nullpunkt liegt auf
    dem Tisch, 60 mm unter der Oberseite. Zwischen den Lagen war neben dem Teil Luft, aber nicht
    darüber. Galt das als freie Höhe, fuhr das nächste Programm still 3 mm tief hinein."""
    table = replace(HIGH, origin=(60.0, 60.0, -150.0))
    layers = f"G43\nG53 G0 Z0\nG0 X-6 Y-6\nG0 Z57\nG1 X66 F600\n{step}G1 X-6\nG0 Z65\nG0 X0 Y0\n"
    (place,) = bench.look(layers, table, "high").work.places
    assert (place.free_above_mm, place.solid_until_mm) == pytest.approx((-85.0, -92.0))
    # Die letzte geht bis in den Tisch. Deshalb liegt der Nullpunkt noch lange nicht obenauf.
    through = layers.replace("Z54", "Z-0.2")
    for text in (through, through.replace("G53 G0 Z0", "G0 Z65")):
        (place,) = bench.look(text, table, "high").work.places
        assert (place.solid_until_mm, place.top_mm) == (pytest.approx(-92.0), None)


def test_who_travels_below_the_zero_point_has_it_on_another_part(bench: Bench) -> None:
    for travels_at, reaches_zero in (("Z-0.5", False), ("Z0", True)):
        text = f"G43\nG0 {travels_at}\nG0 X5 Y5\nG1 Z-3 F600\nG1 X9\nG0 {travels_at}\n"
        (place,) = bench.look(text, FLAT, "flat").work.places
        assert (place.reaches_zero, place.free_above_mm) == (reaches_zero, pytest.approx(-129.0))


def test_a_cut_down_to_the_table_does_not_show_how_high_it_is(bench: Bench) -> None:
    """# SAFETY: Der Nullpunkt liegt auf dem Tisch. Zuerst fräst es das 40 mm hohe Teil außen
    herum durch, dann innen eine Tasche bis Z20. Wie hoch es ist, zeigt nur, wie hoch es darüber
    fuhr."""
    table = replace(HIGH, origin=(60.0, 60.0, -130.0))
    around = "G1 Z-0.2 F600\nG1 X40\nG1 Y30\nG1 X5\nG1 Y5\nG0 Z45\n"
    first = f"G43\nG53 G0 Z0\nG0 X5 Y5\nG0 Z45\n{around}G0 X10 Y10\nG1 Z20\nG1 X30\nG0 Z45\n"
    assert not bench.run(f"{first}G53 G0 Z0\n", table, "high", name="first.ngc").asks
    (place,) = bench.places.known
    assert (place.free_above_mm, place.top_mm) == (pytest.approx(-85.0), None)
    bench.go(66.0, 66.0, 0.0)
    look = bench.look("G43\nG0 Z30\nG0 X55 Y45\nG1 Z20 F600\nG0 Z30\n", table, "high")
    assert look.asks and look.hits == {"high": pytest.approx(10.0)}


@pytest.mark.parametrize("tip_mm", [-91.0, -88.0])
def test_where_the_tool_happens_to_stand_shows_no_height(bench: Bench, tip_mm: float) -> None:
    """# SAFETY: Der Nullpunkt liegt neben dem Teil auf dem Tisch, und dort steht auch das Werkzeug.
    Das Programm fährt so, wie es steht, zum ersten Schnitt. Diese Höhe hat niemand gewählt."""
    table = replace(HIGH, origin=(40.0, 60.0, -130.0))
    mills = "G1 Z38 F600\nG1 X60\nG1 Y30\n"
    first = f"G43\nG53 G0 Z0\nG0 X25 Y5\nG0 Z45\n{mills}G0 Z45\nG53 G0 Z0\n"
    bench.run(first, table, "high", name="first.ngc")
    bench.touch(50.0, 65.0, tip_mm)
    look = bench.look(f"G43\nG0 X25 Y5\n{mills}G53 G0 Z0\n", table, "high")
    assert look.asks and look.lines[0] == 2
    assert look.hits == ({"high": pytest.approx(1.0)} if tip_mm < -90.0 else {})


def test_an_arc_may_bulge_into_the_other_part(bench: Bench) -> None:
    """# SAFETY: Anfang und Ende liegen weit neben dem hohen Teil. Dazwischen streift der breite
    Fräser es mit seiner Seite."""
    _ran(bench)
    bench.tool = ToolData(4, 50.0, 20.0)
    arc = "G43\nG53 G0 Z0\nG0 X-60 Y0\nG0 Z5\nG1 Z-1 F600\nG2 X-60 Y70 I0 J35\nG53 G0 Z0\n"
    look = bench.look(arc, FLAT)
    assert look.hits.keys() == {"high"} and set(look.lines) == {6}


def test_a_circle_is_milled_all_around(bench: Bench) -> None:
    (place,) = bench.look("G43\nG0 Z5\nG0 X5 Y5\nG1 Z-1 F600\nG2 X25 Y5 I10 J0\n", FLAT).work.places
    ((area,),) = (place.areas,)
    assert (*area.x, *area.y) == pytest.approx((205.0, 225.0, 65.0, 75.0), abs=0.3)
    # Ein voller Kreis endet, wo er beginnt.
    (place,) = bench.look("G43\nG0 Z5\nG0 X5 Y5\nG1 Z-1 F600\nG2 X5 Y5 I10 J0\n", FLAT).work.places
    assert place.areas[0].x == pytest.approx((205.0, 225.0), abs=0.3)


def test_layers_with_a_shift_are_one_part(bench: Bench) -> None:
    layers = "".join(f"G52 Z-{depth}\nG0 X5 Y5\nG1 Z0 F600\nG1 X40\nG0 Z5\n" for depth in range(4))
    for _ in range(3):
        look = bench.run(f"G43\nG0 Z5\n{layers}G52 Z0\nG53 G0 Z0\n", FLAT, "flat")
        assert not look.asks and not look.hits


def test_each_part_has_its_own_height_to_travel_at(bench: Bench) -> None:
    """# SAFETY: Beide Teile in einem Programm. Am hohen kommt es von ganz oben und fährt wieder
    ganz hoch. Wie hoch es am flachen fährt, sagt nichts darüber, ob es am hohen fräst."""
    slot = "G43\nG53 G0 Z0\nG0 X-6 Y20\nG0 Z-2\nG0 X-5\nG1 X66 F600\nG53 G0 Z0\n"
    flat = "G0 X145 Y5\nG0 Z-35\nG1 Z-41\nG1 X180\nG0 Z-35\nG0 Y20\nG1 Z-41\nG53 G0 Z0\n"
    bench.run(f"{slot}{flat}", HIGH, "high", "flat", name="both.ngc")
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits["high"] == pytest.approx(35.0)


def test_the_height_of_one_part_is_not_that_of_the_other(bench: Bench) -> None:
    """# SAFETY: Am hohen kommt es von ganz oben und fährt wieder ganz hoch. Wie hoch dort Luft ist,
    weiß also niemand. Am flachen fährt es 5 mm darüber. Das gilt nicht auch für das hohe."""
    slot = "G43\nG53 G0 Z0\nG0 X-6 Y20\nG0 Z-2\nG1 X66 F600\nG53 G0 Z0\n"
    flat = "G0 X145 Y5\nG0 Z-35\nG1 Z-41\nG1 X180\nG0 Z-35\nG0 Y20\nG1 Z-41\nG53 G0 Z0\n"
    table = replace(HIGH, origin=(60.0, 60.0, -150.0))
    raised = (
        f"{slot}{flat}".replace("G0 Z-2", "G0 Z58").replace("Z-35", "Z25").replace("Z-41", "Z19")
    )
    bench.run(raised, table, "high", "flat", name="both.ngc")
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits["high"] == pytest.approx(35.0)
    bench.go(90.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST.replace("Z5", "Z20"), FLAT, "flat")
    assert look.asks and look.hits["high"] == pytest.approx(20.0)


def test_a_way_low_over_the_flat_part_is_no_cut(bench: Bench) -> None:
    """# SAFETY: Alles im Vorschub, zuerst am flachen, dann an einem höheren. Zwischen zwei
    Schnitten am flachen fährt es 5 mm darüber hinweg bis ins hohe von gestern. Am höheren
    gemessen, wäre das ein Schnitt, und dort stünde angeblich sein eigenes."""
    _ran(bench)
    bench.blocks["behind"] = replace(BLOCKS["behind"], top_mm=-100.0)
    low = "G43\nG1 Z5 F2000\nG1 X5 Y5\nG1 Z-1 F600\nG1 X40\nG1 Z5\nG1 X-120 Y20\nG1 X5\n"
    higher = "G1 Z-1\nG1 Y30\nG1 Z35\nG1 X145 Y5\nG1 Z29\nG1 X180\nG1 Z35\n"
    bench.go_over(FLAT)
    look = bench.look(f"{low}{higher}", FLAT, "flat", "behind")
    assert look.asks and look.hits["high"] == pytest.approx(35.0)


def test_the_first_way_to_a_part_is_no_cut(bench: Bench) -> None:
    """# SAFETY: Alles steht im Vorschub da, auch die Anfahrt. Danach fräst es noch an einem höheren
    Teil. Daran gemessen, lag schon die Anfahrt tief genug für einen Schnitt. Dann stünde dort, wo
    sie entlangführt, angeblich sein eigenes."""
    _ran(bench)
    bench.blocks["behind"] = replace(BLOCKS["behind"], top_mm=-100.0)
    comes = "G43\nG1 Z5 F2000\nG1 X5 Y5\n"
    higher = "G0 Z35\nG0 X145 Y5\nG1 Z29 F600\nG1 X180\nG0 Z35\n"
    for text in (f"{comes}{MILLS}{higher}", f"{comes}{higher}G0 X5 Y5\nG0 Z5\n{MILLS}"):
        bench.go(0.0, 80.0, 0.0)
        look = bench.look(text, FLAT, "flat", "behind")
        assert look.asks and look.hits["high"] == pytest.approx(35.0), text
        bench.go_over(FLAT)
        assert not bench.look(text, FLAT, "flat", "behind").asks


def test_the_way_down_to_a_probing_is_no_question(bench: Bench) -> None:
    """Es tastet sein Teil an und nullt dort mit G92, 1 mm höher als gestern. Danach fährt es um so
    viel höher darüber als beim Antasten."""
    text = (
        "G43\nG53 G0 Z0\nG0 X0 Y0\nG0 Z5\nG38.2 Z1 F900\nG92 Z0\nG0 Z5\nG0 X10 Y30\nG0 Z5\n"
        "G1 Z-2 F1200\nG0 Z20\nG92.1\n"
    )
    look = bench.look(text, FLAT, "flat")
    assert look.lines == [] and len(look.work.places) == 1


def test_probing_is_no_passing_by(bench: Bench) -> None:
    """Der Taster fährt nur, bis er etwas berührt."""
    _ran(bench)
    assert not bench.look("G43\nG38.2 Z-30 F100\nG0 Z5\n", HIGH).asks


# ---- Grenzen -------------------------------------------------------------------------------------


def test_what_it_forgets_it_does_not_know(bench: Bench) -> None:
    """# SAFETY: Drei Nester zu je acht Teilen, und das hohe war vergessen (B-333)."""
    _ran(bench)
    flat = WorkPlace(2, (300.0, 0.0, -130.0, 0.0), (Area((0.0, 9.0), (0.0, 9.0)),), -125.0)
    many = tuple(
        replace(flat, areas=(Area((300.0 + n, 301.0 + n), (0.0, 1.0)),), program=Program(f"{n}"))
        for n in range(MOST_PLACES - 1)
    )
    bench.places = replace(bench.places, known=(*bench.places.known, *many))
    assert bench.places.is_complete and len(bench.places.known) == MOST_PLACES
    for zeroes in (True, False):
        if zeroes:
            bench.touch(203.0, 63.0, -130.0)
            places = bench.places
            bench.zero(FLAT)
        else:
            bench.places = places
            bench.run(OVER_FIRST, FLAT, "flat", name="new.ngc")
        assert len(bench.places.known) == MOST_PLACES
        assert "high.ngc" not in _names(bench.places.known)
        assert not bench.places.is_complete


def test_it_never_grows_without_end(bench: Bench) -> None:
    drills = "".join(f"G0 X{7 * n} Y{5 * (n % 9)}\nG1 Z-1\nG0 Z5\n" for n in range(1, 60))
    (place,) = bench.look(f"G43\nG0 Z5\nF600\n{drills}", FLAT).work.places
    assert len(place.areas) <= MOST_AREAS
    assert Area.around_all(place.areas) == Area((207.0, 613.0), (60.0, 100.0))
    copies = "".join(f"G52 X{9 * n}\nG0 X5 Y5\nG1 Z-1\nG0 Z5\n" for n in range(40))
    places = bench.look(f"G43\nG0 Z5\nF600\n{copies}", FLAT).work.places
    assert len(places) == _MOST_SITES
    assert max(area.x[1] for place in places for area in place.areas) == 205.0 + 9 * 39
    for n in range(MOST_PLACES + 3):
        offsets = Offsets(2, origin=(200.0 + 300.0 * n, 60.0, -130.0))
        bench.places = bench.places.with_begun(
            bench.look(OVER_FIRST, offsets).work, Program(f"p{n}"), has_looked=False
        )
    assert len(bench.places.known) == MOST_PLACES
    assert bench.places.known[-1].program == Program(f"p{MOST_PLACES + 2}")


def test_many_ways_past_a_part_count_as_one(bench: Bench) -> None:
    """Ab dem dreißigsten gelten sie als irgendwo dazwischen. Bestätigt werden sie trotzdem nur
    einmal, und keiner geht verloren."""
    _ran(bench)
    zigzag = "".join(f"G0 X{-130 + 40 * (n % 2)} Y{3 * n - 50}\n" for n in range(45))
    text = f"{OVER_FIRST}{zigzag}G53 G0 Z0\nG0 X5 Y5\n"
    look = bench.run(text, FLAT, "flat")
    assert _MOST_LEGS - 2 < len(look.work.meetings) <= _MOST_LEGS
    last = look.work.meetings[-1].leg
    assert last.is_anywhere and (last.begin[2], last.end[1]) == (-125.0, 60.0 + 3 * 44 - 50)
    bench.go_over(FLAT)
    assert not bench.look(text, FLAT, "flat").asks
    many = tuple(DrivenWay(Program(f"p{n}"), last) for n in range(MOST_WAYS))
    more = replace(bench.places, free_ways=many).with_finished(look.work, Program("last"))
    assert len(more.free_ways) == MOST_WAYS
    assert more.free_ways[-1].program == Program("last")


def test_areas_that_lie_in_each_other_are_one() -> None:
    inner, outer = Area((1.0, 2.0), (1.0, 2.0)), Area((0.0, 5.0), (0.0, 5.0))
    beside = Area((9.0, 9.0), (1.0, 1.0))
    assert gathered((inner, outer, beside)) == (outer, beside)
    assert gathered((outer, inner, beside, beside)) == (outer, beside)


@pytest.mark.parametrize(
    ("x", "is_same"),
    [
        ((0.0, 10.0), True),
        ((5.0, 15.0), True),
        ((6.0, 16.0), False),
        ((10.0, 20.0), False),
        ((3.0, 3.0), True),
        ((-90.0, 90.0), True),
    ],
)
def test_the_same_spot(x: tuple[float, float], is_same: bool) -> None:
    """# SAFETY: Zwei Teile stehen nebeneinander, und beide Fräser fahren durch denselben Spalt."""
    one, two = Area((0.0, 10.0), (0.0, 10.0)), Area(x, (0.0, 10.0))
    for this, other in ((one, two), (two, one)):
        assert this.is_same_spot(other) is is_same


def test_a_leg_over_a_rectangle() -> None:
    leg = Leg(1, (0.0, 0.0, 0.0), (10.0, 0.0, -10.0))
    part = leg.within(Area((2.0, 4.0), (-1.0, 1.0)))
    assert part is not None
    assert (part.begin, part.end, part.lowest_mm) == ((2.0, 0.0, -2.0), (4.0, 0.0, -4.0), -4.0)
    assert leg.within(Area((2.0, 4.0), (1.0, 2.0))) is None
    assert leg.within(Area((11.0, 14.0), (-1.0, 1.0))) is None
    assert leg.within(Area((-math.inf, math.inf), (-math.inf, math.inf))) == leg
    box = replace(leg, begin=(0.0, 0.0, -10.0), end=(10.0, 5.0, -10.0), is_anywhere=True)
    part = box.within(Area((2.0, 40.0), (-1.0, 1.0)))
    assert part is not None
    assert (part.begin, part.end) == ((2.0, 0.0, -10.0), (10.0, 1.0, -10.0))
    assert box.within(Area((2.0, 4.0), (6.0, 7.0))) is None


@pytest.mark.parametrize(
    ("free_above_mm", "top_mm", "others", "from_here"),
    [
        (5.0, 0.0, 5.0, 0.0),
        (5.0, None, 5.0, 5.0),  # Wo seine Oberseite ist, weiß niemand.
        (5.0, 20.0, 5.0, 5.0),  # Auf einem Endmaß genullt, das nicht mehr daliegt.
        (None, 0.0, None, 0.0),
        (None, None, None, None),
    ],
)
def test_from_the_same_zero_point_its_top_is_enough(
    free_above_mm: float | None,
    top_mm: float | None,
    others: float | None,
    from_here: float | None,
) -> None:
    """Zwei Programme am selben Teil fahren oft verschieden hoch darüber."""
    place = WorkPlace(1, (0.0, 0.0, 0.0, 0.0), (), free_above_mm, top_mm=top_mm)
    leg = Leg(1, (0.0, 0.0, 9.0), (9.0, 0.0, 9.0))
    assert (place.air_for(leg), place.air_for(leg, is_from_here=True)) == (others, from_here)
    # Mit einem anderen Werkzeug ohne Länge gilt nichts davon.
    assert place.air_for(replace(leg, tool=8), is_from_here=True) is None


def test_a_turned_or_shifted_zero_point_is_another_one() -> None:
    shifted = replace(FLAT, g92=(0.0, 0.0, -3.0))
    assert zero_in(shifted) == (200.0, 60.0, -133.0, 0.0)
    here = zero_in(FLAT)
    for other, is_same in (
        (shifted, False),
        (replace(FLAT, rotation_deg=5.0), False),
        (replace(FLAT, origin=(200.005, 60.0, -130.0)), True),
    ):
        assert is_same_zero(here, zero_in(other)) is is_same


def test_two_programs_at_one_zero_point_are_as_careful_as_the_more_careful() -> None:
    """Vielleicht fuhr eines wegen einer Spannpratze so hoch. Der Dialog nennt dann dieses."""
    area = (Area((0.0, 9.0), (0.0, 9.0)),)
    one = WorkPlace(1, (0.0, 0.0, 0.0, 0.0), area, 5.0, 1.0, 1.0, program=Program("one"))
    two = replace(one, free_above_mm=15.0, solid_until_mm=2.0, top_mm=2.0, program=Program("two"))
    for other, heights, name in (
        (two, (15.0, 2.0, 2.0), "two"),
        (replace(two, free_above_mm=4.0), (5.0, 2.0, 2.0), "one"),
        (replace(two, free_above_mm=None, top_mm=None), (None, 2.0, None), "two"),
        (replace(two, tool=8), (None, None, None), "one"),
        # Dasselbe, inzwischen geändert.
        (replace(two, program=one.program), (5.0, 1.0, 1.0), "one"),
        (replace(two, program=None), (5.0, 1.0, 1.0), "one"),
        (replace(two, zero=(0.0, 0.0, 9.0, 0.0)), (5.0, 1.0, 1.0), "one"),
    ):
        both = one.joined_with(other)
        assert (both.free_above_mm, both.solid_until_mm, both.top_mm) == heights
        assert (both.program, both.areas) == (Program(name), area)


@pytest.mark.parametrize(
    ("solid_until_mm", "changes", "top_mm"),
    [
        (-3.0, {}, -3.5),
        (-2.5, {}, -3.5),
        (-2.4, {}, None),  # Darüber hat es noch gefräst, also an einem höheren.
        (None, {}, None),
        (-3.0, {"top_mm": None}, None),  # Genullt hat er nur an einer Kante.
        (-3.0, {"zero": (0.0, 0.0, -9.0, 0.0)}, None),
        (-3.0, {"tool": 8}, None),
    ],
)
def test_the_top_he_has_touched_stays_known(
    solid_until_mm: float | None, changes: dict[str, Any], top_mm: float | None
) -> None:
    """# SAFETY: Das Programm fräst über dem Nullpunkt und zeigt damit nicht, wie hoch das Teil ist.
    Wo er eben genullt hat, weiß man es."""
    area = (Area((0.0, 9.0), (0.0, 9.0)),)
    touched = WorkPlace(1, (0.0, 0.0, -60.0, 0.0), area, -2.5, top_mm=-3.5, is_outlined=False)
    milled = WorkPlace(1, touched.zero, area, 5.0, solid_until_mm, program=Program("one"))
    assert milled.joined_with(replace(touched, **changes)).top_mm == top_mm


# ---- Durcheinander -------------------------------------------------------------------------------

BEGINNINGS = (
    "G0 Z{0}\nG0 X5 Y5\n",
    "G0 X5 Y5\nG0 Z{0}\n",
    "G53 G0 Z0\nG0 X5 Y5\nG0 Z{0}\n",
    "G0 X5 Y5 Z{0}\n",
    "G0 X5\nG0 Z{0}\nG0 Y5\n",
    "T7 M6\nG43\nG0 Z{0}\nG0 X5 Y5\n",
    "G0 Z{0}\nT7 M6\nG43\nG0 X5 Y5\nG0 Z{0}\n",
    "G0 X5 Y5\nG91\nG0 X3 Y3\nG90\nG0 Z{0}\n",
    "G91 G0 Z-20\nG90 G0 Z{0}\nG0 X5 Y5\n",
    "G1 Z{0} F2000\nG1 X5 Y5\n",
    "G52 X10\nG0 X-5 Y5\nG0 Z{0}\nG52 X0\n",
    "G53 G0 X90 Y85\nG0 Z{0}\nG0 X5 Y5\n",
    "G53 G0 Z0\nG53 G0 X0 Y80\nT7 M6\nG43\nG0 Z{0}\nG0 X5 Y5\n",
    "G0 X5 Y5\n",
)
MIDDLES = (
    "G1 Z-1 F600\nG1 X40\nG1 Y30\nG0 Z{0}\n",
    "G1 Z-1 F600\nG0 Z{0}\nG0 X40 Y30\nG1 Z-1\nG0 Z{0}\n",
    "G1 X5 Y5 Z-1 F600\nG2 X25 Y5 I10 J0\nG0 Z{0}\n",
    "G0 X-4 Y-4\nG1 Z-3 F600\nG1 X64\nG1 Y54\nG1 X-4\nG1 Y-4\nG0 Z{0}\n",
    "G1 Z-1 F600\nG1 X40\nG0 Z{0}\nT7 M6\nG43\nG0 X5 Y5\nG0 Z{0}\nG1 Z-1\nG1 X40\nG0 Z{0}\n",
    "G1 Z-1 F600\nG1 X40\nG1 Z{0}\nG1 X20 Y30\nG1 Z-2\nG1 X10\nG1 Z{0}\n",
    "G0 X30 Y25\nG1 Z-9 F600\nG0 Z{0}\n",
    "G0 X-6 Y20\nG0 Z-2\nG1 X66 F600\nG0 Z{0}\n",
    "G0 X-6 Y-6\nG0 Z-2\nG1 Y56 F600\nG1 X66\nG1 Y-6\nG0 Z-4\nG1 X-6\nG1 Y56\nG0 Z{0}\n",
    "G0 X-6 Y-6\nG0 Z-2\nG1 Y56 F600\nG1 X66\nG53 G0 Z0\n",
    "G1 X40 Z-1 F600\nG1 X5\nG0 Z{0}\n",
)
ENDS = (
    "",
    "G53 G0 Z0\n",
    "G0 Z50\nG0 X0 Y0\n",
    PARKS,
    "G0 Z20\nG53 G0 X10 Y10\n",
    "G53 G0 X0 Y80 Z0\n",
    "G0 X0 Y0 Z50\n",
    "G49\nG53 G0 Z0\n",
)
SPOTS = ((60.0, 60.0), (200.0, 60.0), (320.0, 60.0), (60.0, 160.0), (200.0, 160.0))
CLOSE_SPOTS = ((60.0, 60.0), (130.0, 60.0), (200.0, 60.0), (60.0, 120.0), (130.0, 120.0))
TOPS = (-90.0, -100.0, -125.0, -130.0, -130.0, -131.0)


@pytest.mark.parametrize("spots", [SPOTS, CLOSE_SPOTS])
def test_nothing_is_hit_without_a_question(
    tmp_path: Path, spots: Sequence[tuple[float, float]]
) -> None:
    """# SAFETY: Drei Teile und viele Programme durcheinander, dazwischen „Stopp“, Umspannen, Nullen
    und eine Referenzfahrt. Vor jeder Fahrt in ein Teil, an dem schon jemand gearbeitet hat, muss
    eine Frage stehen, auch nachdem jemand ihrem Rat gefolgt ist (B-306)."""
    dangerous = sum(_a_day_at_the_bench(tmp_path, spots, seed) for seed in range(60))
    assert dangerous > 25  # Sonst prüfte das hier nichts.


def _mills_at(there: Offsets, here: Offsets, high: int) -> str:
    """Fräse an einem anderen Teil, vom Nullpunkt dieses einen aus."""
    x, y, z = (one - other for one, other in zip(there.origin, here.origin, strict=True))
    down = f"G0 X{x + 5} Y{y + 5}\nG0 Z{z + high}\nG1 Z{z - 1} F600\n"
    return f"G53 G0 Z0\n{down}G1 X{x + 40}\nG1 Y{y + 30}\nG0 Z{z + high}\n"


def _a_day_at_the_bench(directory: Path, spots: Sequence[tuple[float, float]], seed: int) -> int:
    """Sage, wie oft ein Programm in ein anderes Teil gefahren wäre."""
    dice, dangerous = random.Random(seed), 0
    blocks, zeros = {}, {}
    for system, (x, y) in enumerate(dice.sample(spots, 3), start=1):
        blocks[f"{system}"] = Block((x, x + 60.0), (y, y + 50.0), dice.choice(TOPS))
        zeros[f"{system}"] = Offsets(system, origin=(x, y, blocks[f"{system}"].top_mm))
    bench, known = Bench(directory, blocks), set[str]()
    for _ in range(8):
        part = dice.choice(list(zeros))
        x, y, _ = zeros[part].origin
        match dice.randrange(12):
            case 0:
                bench.axes = (0.0, 0.0, 0.0)
            case 1:
                bench.go(z=0.0)
            case 2 | 3:  # Ein anderes Teil an derselben Stelle, und er nullt daran.
                top_mm = dice.choice(TOPS)
                blocks[part] = replace(blocks[part], top_mm=top_mm)
                bench.touch(x + 3.0, y + 3.0, top_mm)
                zeros[part] = bench.zero(zeros[part])
                known.add(part)
            case _:
                high = dice.choice((2, 5, 5, 10, 15))
                begin, middle, end = map(dice.choice, (BEGINNINGS, MIDDLES, ENDS))
                own = {part}
                if dice.random() < 0.3:  # Vom selben Nullpunkt aus an zwei Teilen, oder nur dort.
                    other = dice.choice([one for one in zeros if one != part])
                    there = _mills_at(zeros[other], zeros[part], high)
                    middle, own = dice.choice(((middle + there, {part, other}), (there, {other})))
                text = f"G43\n{begin}{middle}{end}".replace("{0}", str(high))
                for follows_the_advice in (False, True):
                    look = bench.look(text, zeros[part], *own)
                    seen = known.union(own).intersection(look.hits)
                    assert look.asks or not seen, (seed, part, look.hits, text)
                    if not look.hits:
                        name = f"{part}{dice.choice('ab')}"
                        stops_after = dice.randrange(1, 9) if dice.random() < 0.1 else None
                        bench.drive(look, name, stops_after=stops_after)
                        known |= own
                        break
                    dangerous += bool(seen)
                    if not follows_the_advice:
                        bench.go_over(zeros[part])
    return dangerous
