"""Wo schneidet ein Programm zum ersten Mal, und was hat der davon, der dort beginnt? (ADR-0032)

Alle Fälle laufen auf der nachgebildeten Werkbank aus ``test_work_place.py``.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import replace
from itertools import product
from pathlib import Path

import pytest

from core.machine.offsets import Offsets
from core.run_beginning import _is_same
from core.tool_data import ToolData
from tests.bench import Bench, Block
from tests.test_work_place import (
    BEGINNINGS,
    BLOCKS,
    CLOSE_SPOTS,
    DOWN_FIRST,
    ENDS,
    FLAT,
    HIGH,
    MIDDLES,
    SPOTS,
    TOPS,
)

X, Y, TOP = FLAT.origin


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path, dict(BLOCKS), axes=(10.0, 20.0, -30.0))


# ---- Wo er liegt ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "place"),
    [
        (DOWN_FIRST, (5.0, 5.0, -1.0)),
        # Erst schnell über ein anderes Stück vom Teil, dort schneidet es nicht.
        ("G0 X50 Y40 Z5\nG0 X7 Y8\nG1 Z-2 F600\nG1 X40\nG0 Z5\n", (7.0, 8.0, -2.0)),
        # Manches CAM schreibt jede Fahrt im Vorschub.
        ("G1 X7 Y8 Z5 F2000\nG1 Z-2\nG1 X40\nG1 Z5\nG1 X0 Y0\n", (7.0, 8.0, -2.0)),
        # Eine Rampe beginnt dort, wo sie hinabführt, nicht wo sie ankommt.
        ("G0 X7 Y8 Z1\nG1 X30 Z-3 F600\nG1 X50\nG0 Z5\n", (7.0, 8.0, -3.0)),
        # Neben dem Teil hinab, und dann von der Seite hinein.
        ("G0 X-6 Y20\nG0 Z-2\nG1 X66 F600\nG0 Z5\n", (-6.0, 20.0, -2.0)),
        # Später und tiefer an derselben Stelle ist nicht der erste.
        ("G0 X7 Y8 Z5\nG1 Z-1 F600\nG0 Z5\nG0 X30 Y30\nG1 Z-9\nG0 Z5\n", (7.0, 8.0, -1.0)),
        ("G53 G0 Z0\nG53 G0 X0 Y80\nG0 X7 Y8\nG0 Z5\nG1 Z-1 F600\nG0 Z5\n", (7.0, 8.0, -1.0)),
        ("T7 M6\nG43\nG0 X7 Y8 Z5\nG1 Z-1 F600\nG0 Z5\n", (7.0, 8.0, -1.0)),
    ],
)
def test_it_is_where_the_tool_goes_down_first(
    bench: Bench, text: str, place: tuple[float, float, float]
) -> None:
    first_cut = bench.look(f"G43\n{text}", FLAT, "flat").work.first_cut

    x, y, z = place
    assert first_cut == pytest.approx((X + x, Y + y, TOP + z))


@pytest.mark.parametrize("text", ["", "G0 Z5\nG0 X5 Y5\n", "G53 G0 Z0\n"])
def test_without_a_cut_there_is_none(bench: Bench, text: str) -> None:
    assert bench.look(text, FLAT).work.first_cut is None


def test_what_grows_together_keeps_its_first_place(bench: Bench) -> None:
    """Dieselbe Tasche in zehn Lagen, jede von einer anderen Ecke aus. Gemerkt wird sie nur einmal,
    und so tief wie ihre tiefste."""
    layers = "".join(
        f"G0 X{x} Y{y}\nG0 Z1\nG1 Z-{depth} F600\nG1 X{45 - x}\nG1 Y{35 - y}\nG0 Z5\n"
        for depth, (x, y) in enumerate(((5, 5), (40, 30), (5, 30), (40, 5)), start=1)
    )
    first_cut = bench.look(f"G43\nG0 Z5\n{layers}", FLAT, "flat").work.first_cut

    assert first_cut == pytest.approx((X + 5.0, Y + 5.0, TOP - 4.0))


def test_it_is_the_place_of_the_spindle_not_of_the_tip(bench: Bench) -> None:
    """Dorthin fahren Achsen. Verschiebt die Längenkorrektur das Werkzeug zur Seite, steht die
    Spindel woanders, als im Programm steht."""
    bench.tool = ToolData(5, 50.0, 6.0)
    aside = replace(FLAT, tool=(12.0, 0.0, 50.0))
    first_cut = bench.look("G0 Z5\nG0 X7 Y8\nG1 Z-1 F600\nG0 Z5\n", aside, "flat").work.first_cut

    assert first_cut is not None
    assert first_cut[:2] == pytest.approx((X + 19.0, Y + 8.0))


# ---- Zählt es von dort aus, wo das Werkzeug steht? -----------------------------------------------

_COUNTS_FROM_THE_TOOL = (
    "G91\nG0 X5 Y5\nG1 Z-8 F600\nG1 X20\nG90\n",
    "G91 G1 Z-8 F600\nG90\nG0 Z5\n",
    "G92 X0 Y0 Z0\nG0 X5\nG1 Z-1 F600\nG0 Z5\n",
    "G10 L20 P2 Z3\nG0 X5 Y5\nG0 Z5\nG1 Z-1 F600\nG0 Z5\n",
)


def test_from_wherever_it_begins_the_first_cut_stays_the_same(bench: Bench) -> None:
    """Sonst hielte die Steuerung gewöhnliche Programme für solche, die vom Werkzeug aus zählen, und
    böte „Sicher anfahren“ nie an. Alle Anfänge, Mitten und Enden der Werkbank."""
    dice = random.Random(5)
    for begin, middle in product(BEGINNINGS, MIDDLES):
        text = f"G43\n{begin}{middle}{dice.choice(ENDS)}".replace("{0}", "5")
        bench.axes = (dice.uniform(0, 400), dice.uniform(0, 300), dice.uniform(-60, 0))
        from_here = bench.look(text, FLAT, "flat")
        assert bench.approach(from_here), text
        from_there = bench.look(text, FLAT, "flat")
        assert _is_same(from_here.work.first_cut, from_there.work.first_cut), text


@pytest.mark.parametrize("text", _COUNTS_FROM_THE_TOOL)
def test_who_counts_from_the_tool_cuts_somewhere_else_then(bench: Bench, text: str) -> None:
    """# SAFETY: „Sicher anfahren“ verschöbe das ganze Teil."""
    bench.axes = (300.0, 200.0, -60.0)
    from_here = bench.look(f"G43\n{text}", FLAT, "flat")
    assert bench.approach(from_here)
    from_there = bench.look(f"G43\n{text}", FLAT, "flat")

    assert not _is_same(from_here.work.first_cut, from_there.work.first_cut)


# ---- Und was es bringt ---------------------------------------------------------------------------


def test_beside_a_high_part_it_answers_the_question(bench: Bench) -> None:
    """Der Fall, für den es gedacht ist: Das vorige Programm endete über dem hohen Teil, und dieses
    beginnt mit „G0 Z5“."""
    bench.run(DOWN_FIRST, HIGH, "high", name="high.ngc")
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}

    assert bench.approach(look)
    assert bench.axes == (X + 5.0, Y + 5.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert not look.asks and not look.hits


@pytest.mark.parametrize(("spots", "left"), [(SPOTS, 0.6), (CLOSE_SPOTS, 0.75)])
def test_after_it_nothing_is_hit_without_a_question(
    tmp_path: Path, spots: Sequence[tuple[float, float]], left: float
) -> None:
    """# SAFETY: Drei Teile, viele Programme, und der Bediener drückt immer „Sicher anfahren“. Was
    danach noch in ein anderes Teil führt, muss wie immer eine Frage auslösen. Es sind aber weniger:
    rund die Hälfte, und stehen die Teile dicht beieinander, zwei Drittel."""
    asked = [_a_day(tmp_path, spots, seed) for seed in range(40)]
    before, after = (sum(column) for column in zip(*asked, strict=True))

    assert before > 60, "Sonst prüfte das hier nichts."
    assert after < left * before


def _a_day(directory: Path, spots: Sequence[tuple[float, float]], seed: int) -> tuple[int, int]:
    """Zähle, wie oft der Startdialog fragt, zuerst von hier aus und dann von über dem Schnitt."""
    dice, before, after = random.Random(seed), 0, 0
    blocks, zeros = {}, {}
    for system, (x, y) in enumerate(dice.sample(spots, 3), start=1):
        blocks[f"{system}"] = Block((x, x + 60.0), (y, y + 50.0), dice.choice(TOPS))
        zeros[f"{system}"] = Offsets(system, origin=(x, y, blocks[f"{system}"].top_mm))
    bench, known = Bench(directory, blocks), set[str]()
    for _ in range(8):
        part, high = dice.choice(list(zeros)), dice.choice((2, 5, 10))
        begin, middle, end = map(dice.choice, (BEGINNINGS, MIDDLES, ENDS))
        text = f"G43\n{begin}{middle}{end}".replace("{0}", str(high))
        look = bench.look(text, zeros[part], part)
        assert bench.approach(look)
        above = bench.look(text, zeros[part], part)
        before, after = before + look.asks, after + above.asks
        seen = known.union({part}).intersection(above.hits)
        assert above.asks or not seen, (seed, part, above.hits, text)
        if not above.hits:
            bench.drive(above, f"{part}{dice.choice('ab')}")
            known.add(part)
    return before, after
