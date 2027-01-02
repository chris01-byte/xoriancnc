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

from api.schemas import ApiSchemaValidator
from core.machine.offsets import Offsets
from core.preview.job import Summary
from core.run_beginning import _is_same
from core.state_machine import RunMode
from core.tool_data import ToolData
from core.work_place import LOWER_MM
from tests.bench import LONG, SHORT, Bench, Block, Drive
from tests.test_work_place import (
    BEGINNINGS,
    BLOCKS,
    CLOSE_SPOTS,
    DOWN_FIRST,
    ENDS,
    FLAT,
    HIGH,
    MIDDLES,
    MILLS,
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
    document = bench.document(text, FLAT)
    ApiSchemaValidator().validate_preview(document)
    assert document["first_cut"] is None


@pytest.mark.parametrize("rotation_deg", [0.0, 90.0, 30.0])
@pytest.mark.parametrize(
    ("text", "line", "place"),
    [
        ("G0 X50 Y40 Z5\nG0 X7 Y8\nG1 Z-2 F600\nG1 X40\nG0 Z5\n", 4, (7.0, 8.0)),
        # Eine Zeile mit mehreren Fahrten, und der erste Schnitt liegt mitten in der Datei.
        ("G53 G0 Z0\nG0 X3 Y4\nG0 Z5\n(hier)\nG1 X30 Z-3 F600\nG0 Z5\n", 6, (3.0, 4.0)),
        # Auch wenn das Programm seinen Nullpunkt verschiebt: So steht die Stelle in seiner Zeile.
        ("G52 X100\nG0 X7 Y8 Z5\nG1 Z-2 F600\nG0 Z5\n", 4, (7.0, 8.0)),
    ],
)
def test_the_editor_shows_it_as_it_stands_in_the_program(
    bench: Bench, text: str, line: int, place: tuple[float, float], rotation_deg: float
) -> None:
    """Die Vorschau rechnet in Maschinenkoordinaten. Damit fände es im Text niemand."""
    offsets = replace(FLAT, rotation_deg=rotation_deg)
    document = bench.document(f"G43\n{text}", offsets)
    ApiSchemaValidator().validate_preview(document)
    found = document["first_cut"]
    assert (found["line"], found["wcs"]) == (line, "g55")
    assert (found["x_mm"], found["y_mm"]) == pytest.approx(place, abs=0.001)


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
        assert from_here.cuts is not None and from_there.cuts is not None
        assert from_here.cuts.are_same_as(from_there.cuts), text


@pytest.mark.parametrize("text", _COUNTS_FROM_THE_TOOL)
def test_who_counts_from_the_tool_cuts_somewhere_else_then(bench: Bench, text: str) -> None:
    """# SAFETY: „Sicher anfahren“ verschöbe das ganze Teil."""
    bench.axes = (300.0, 200.0, -60.0)
    from_here = bench.look(f"G43\n{text}", FLAT, "flat")
    assert bench.approach(from_here)
    from_there = bench.look(f"G43\n{text}", FLAT, "flat")

    assert not _is_same(from_here.work.first_cut, from_there.work.first_cut)


_CUT = "G0 Z5\nG1 Z-1 F600\nG1 X{0}\nG0 Z5\n"
_KEEPS_THE_PLACE = {
    "both": ("#1=#5420\n#2=#5421\n", "G0 X#1 Y#2\nG1 Z-1 F600\nG0 Z5\n"),
    "only Y, and flatter": ("#2=#5421\n", "G0 X9 Y#2\nG1 Z-0.5 F600\nG0 Z5\n"),
    "only the height": ("#3=#5422\n", "G0 X9 Y9\nG1 Z#3 F600\nG0 Z5\n"),
    "on the way": ("#1=#5420\n", "G0 X9 Y9\nG1 Z-1 F600\nG1 X#1\nG1 X9\nG0 Z5\n"),
    # Jede Fahrt endet richtig, nur hinein ging es woanders (B-399).
    "where it begins": ("#1=#5420\n", "G0 X#1 Y9\nG0 Z-1\nG1 X9 F600\nG0 Z5\n"),
    "how deep it begins": ("#3=#5422\n", "G0 X9 Y9\nG0 Z#3\nG1 X40 Z-1 F600\nG0 Z5\n"),
    # Und davor getastet: Die Platte liegt unter dem Werkzeug (B-398).
    "a search": ("G38.2 Z-5 F600\nG0 Z5\n", ""),
    "a search to the side": ("#1=#5420\nG0 X5 Y5\nG38.2 X#1 F600\nG0 Z5\n", ""),
    "where a search begins": ("G38.2 X0 Y0 Z-5 F600\nG0 Z5\n", ""),
}


@pytest.mark.parametrize("keeps", _KEEPS_THE_PLACE)
def test_a_later_cut_may_count_from_the_tool_as_well(bench: Bench, keeps: str) -> None:
    """# SAFETY: Der erste Schnitt lag an derselben Stelle, der zweite 90 mm daneben, und der
    Dialog riet auch noch dazu (B-391)."""
    begin, later = _KEEPS_THE_PLACE[keeps]
    bench.axes = (300.0, 200.0, -60.0)
    text = f"G43\n{begin}G0 X5 Y5\n{_CUT.format(40)}{later}"
    from_here = bench.look(text, FLAT, "flat")
    assert bench.approach(from_here)
    from_there = bench.look(text, FLAT, "flat")

    assert _is_same(from_here.work.first_cut, from_there.work.first_cut)
    assert from_here.cuts is not None and from_there.cuts is not None
    assert not from_here.cuts.are_same_as(from_there.cuts)
    assert not from_there.cuts.are_same_as(from_here.cuts)


@pytest.mark.parametrize("z_mm", [0.0, -30.0])
def test_who_goes_to_the_very_top_first_zeroes_nothing_at_the_start(
    bench: Bench, z_mm: float
) -> None:
    """Stand Z schon oben, war so ein Programm als Probelauf gesperrt, und von weiter unten nicht
    (B-395)."""
    bench.axes = (300.0, 200.0, z_mm)
    for begin, counts in (("G53 G0 Z0\n", False), ("T7 M6\n", False), ("", True)):
        text = f"{begin}G92 Z100\nG0 X5 Y5\nG0 Z5\nG1 Z-1 F600\nG0 Z5\n"
        summary = bench.summary(text, FLAT)
        assert (summary.height_from_start_line is not None) is counts, (begin, z_mm)


_PIECES = (
    "G0 X30 Y30\nG1 Z-2\nG1 X40\nG0 Z5\n",
    "G0 X9 Y9\nG0 Z-1\nG1 X50\nG0 Z5\n",
    "G0 X5 Y5\nG0 Z-1\nG2 X25 Y5 I10 J0\nG0 Z5\n",
    "G0 X20 Y20\nG38.2 Z-5\nG0 Z5\n",
    "G0 X20 Y20\nG38.2 X30\nG0 Z5\n",
    "G1 X30 Y10\n",
    "G0 X#1 Y#2\nG0 X9 Y9\n",
    "G0 Z#3\nG0 X30 Y30\nG1 Z-1\nG0 Z5\n",
)
_PIECES_FROM_THE_START = (
    "G0 X#1 Y9\nG0 Z-1\nG1 X9\nG0 Z5\n",
    "G0 X9 Y#2\nG1 Z-1\nG0 Z5\n",
    "G0 X9 Y9\nG0 Z#3\nG1 X40 Z-1\nG0 Z5\n",
    "G0 X#1 Y5\nG0 Z-1\nG1 X5\nG2 X25 Y5 I10 J0\nG0 Z5\n",
    "G0 X#1\nG38.2 Z-5\nG0 Z5\nG0 X9\n",
    "G0 X20 Y#2\nG38.2 X30 Y20\nG0 Z5\n",
)


_SEARCHES_BEFORE = ("", "", "G38.2 Z-5 F600\nG0 Z5\n", "G0 X8 Y8\nG38.2 Z-5 F600\nG0 Z5\n")


def _places_that_count(way: Sequence[Drive], first_cut: tuple[float, ...]) -> list[float]:
    """Schreibe jede Fahrt einzeln auf: wohin sie führt, und führt sie zur Seite, auch, wo sie
    beginnt. Gezählt wird ab dem ersten Schnitt und bei jeder Suche."""
    found: list[float] = []
    has_cut = False
    for drive in way:
        is_first = (
            not has_cut
            and drive.is_feed
            and drive.begin[:2] == pytest.approx(first_cut[:2])
            and drive.points[-1][2] == pytest.approx(first_cut[2])
        )
        has_cut = has_cut or is_first
        if not drive.is_probe and not (has_cut and drive.is_feed):
            continue
        if not is_first and drive.begin[:2] != pytest.approx(drive.points[0][:2]):
            found += drive.begin
        found += [value for point in drive.points for value in point]
    return found


def test_the_sums_say_the_same_as_every_single_move(bench: Bench) -> None:
    """# SAFETY: Zufällige Programme aus Stücken, die überall gleich sind, und solchen, die vom
    Start zählen. Fahrt für Fahrt verglichen rutscht keines durch, und keines ist umsonst gesperrt.
    """
    same = 0
    for seed in range(250):
        dice = random.Random(seed)
        pieces = [dice.choice(_PIECES) for _ in range(dice.randint(0, 3))]
        if seed % 2:
            pieces.insert(dice.randint(0, len(pieces)), dice.choice(_PIECES_FROM_THE_START))
        text = f"G43\n#1=#5420\n#2=#5421\n#3=#5422\n{dice.choice(_SEARCHES_BEFORE)}"
        text += f"G0 X5 Y5\n{_CUT.format(40)}{''.join(pieces)}"
        bench.axes = (dice.uniform(0, 400), dice.uniform(0, 300), dice.uniform(-60, -5))
        from_here = bench.look(text, FLAT, "flat")
        assert bench.approach(from_here), text
        from_there = bench.look(text, FLAT, "flat")
        first_cut = from_here.work.first_cut
        assert first_cut is not None and _is_same(first_cut, from_there.work.first_cut), text
        here, there = (_places_that_count(one.way, first_cut) for one in (from_here, from_there))
        is_same = len(here) == len(there) and here == pytest.approx(there, abs=1e-6)
        assert from_here.cuts is not None and from_there.cuts is not None
        assert from_here.cuts.are_same_as(from_there.cuts) is is_same, text
        same += is_same
    assert 50 < same < 200, "Sonst prüfte das hier nur die eine Hälfte."


_STAYS_THE_SAME = {
    # Dorthin zurück, wo es begann: Gefräst wird dort nichts.
    "a place to park": ("#1=#5420\n#2=#5421\n", "G0 X#1 Y#2\n"),
    # Gerade hinab kommt es von weiter oben auf dieselbe Stelle.
    "from how high it goes down": (
        "#3=#5422\n",
        "G0 Z#3\nG0 X30 Y30\nG1 Z-1 F600\nG0 Z5\n",
    ),
    "from how high it searches": ("G0 X5 Y5\nG38.2 Z-5 F600\nG0 Z5\n", ""),
}


@pytest.mark.parametrize("keeps", _STAYS_THE_SAME)
def test_what_mills_the_same_may_begin_anywhere(bench: Bench, keeps: str) -> None:
    begin, later = _STAYS_THE_SAME[keeps]
    bench.axes = (300.0, 200.0, -60.0)
    text = f"G43\n{begin}G0 X5 Y5\n{_CUT.format(40)}{later}"
    from_here = bench.look(text, FLAT, "flat")
    assert bench.approach(from_here)
    from_there = bench.look(text, FLAT, "flat")

    assert from_here.cuts is not None and from_there.cuts is not None
    assert from_here.cuts.are_same_as(from_there.cuts)


# ---- Ganz oben -----------------------------------------------------------------------------------

REACHES_DOWN = ToolData(11, 100.0, 6.0)
"""So lang, dass seine Spitze selbst ganz oben noch 10 mm unter der Oberkante von „high“ steht."""


def _over_the_high_part(bench: Bench, tool: ToolData = REACHES_DOWN) -> None:
    """„high“ ist gefräst und steht noch da. Das Werkzeug ist jetzt ein anderes und links davon."""
    bench.run(DOWN_FIRST, HIGH, "high", name="high.ngc")
    bench.go(z=0.0)
    bench.go(10.0, 85.0)
    bench.tool = tool


def _at_the_top(summary: Summary) -> list[tuple[int, float | None]]:
    """Wo fährt es ganz oben über ein zu hohes Teil? Zeile 0: bevor das Programm beginnt."""
    return [
        (meeting.leg.line, meeting.deeper_mm)
        for meeting in summary.whereabouts.meetings
        if meeting.is_at_the_top
    ]


def test_on_the_way_to_the_first_cut_a_long_tool_reaches_a_high_part(bench: Bench) -> None:
    """# SAFETY: Der Service kannte „high“, riet zu „Sicher anfahren“ und fuhr mitten hindurch
    (B-392). Wie hoch es dort frei ist, zeigte „high.ngc“ selbst: 5 mm über dem Teil."""
    _over_the_high_part(bench)
    (begin, end) = ((*bench.axes[:2], -100.0), (X + 5.0, Y + 5.0, -100.0))
    assert bench.blocks["high"].depth(begin, end, 3.0) == pytest.approx(10.0)

    assert _at_the_top(bench.summary(DOWN_FIRST, FLAT, mode="safe_approach")) == [(0, 15.0)]
    # Von hier aus fährt es im Programm daran vorbei, und danach fragt der Dialog schon immer.
    assert _at_the_top(bench.summary(DOWN_FIRST, FLAT)) == []
    # Kommt es von der anderen Seite, ist nichts im Weg.
    bench.go(300.0, 85.0)
    assert _at_the_top(bench.summary(DOWN_FIRST, FLAT, mode="safe_approach")) == []


def test_in_a_dry_run_the_tool_that_is_in_counts_all_the_time(bench: Bench) -> None:
    """# SAFETY: Das Programm nimmt ein kurzes, und es fährt am hohen Teil vorbei hoch genug. Im
    Probelauf wechselt niemand."""
    over = f"T5 M6\nG43\nG53 G0 Z0\nG0 X-130 Y20\n{DOWN_FIRST}"
    _over_the_high_part(bench)
    line = over.splitlines().index("G0 X-130 Y20") + 1

    assert _at_the_top(bench.summary(over, FLAT, mode="z_locked")) == [(line, 15.0)]
    assert _at_the_top(bench.summary(over, FLAT)) == []
    bench.tool = ToolData(5, 50.0, 6.0)
    assert _at_the_top(bench.summary(over, FLAT, mode="z_locked")) == []


def test_an_arc_at_the_very_top_counts_as_a_whole(bench: Bench) -> None:
    """Ein halber Kreis um das hohe Teil: Er beginnt daneben, und erst sein Ende führt darüber."""
    _over_the_high_part(bench)
    bench.go(10.0, 250.0)
    arc = "G0 X-190 Y190\nG2 X-94.894 Y59.098 I0 J-100 F600\n"
    assert _at_the_top(bench.summary(f"G43\n{arc}", FLAT, mode="z_locked")) == [(3, 15.0)]
    short = "G0 X-190 Y190\nG2 X-120 Y161.414 I0 J-100 F600\n"
    assert _at_the_top(bench.summary(f"G43\n{short}", FLAT, mode="z_locked")) == []


def test_a_program_that_goes_there_itself_is_asked_as_well(bench: Bench) -> None:
    _over_the_high_part(bench)
    text = f"G43\nG53 G0 Z0\nG0 X5 Y5\n{DOWN_FIRST}"
    assert _at_the_top(bench.summary(text, FLAT)) == [(3, 15.0)]


def test_it_is_asked_once_and_only_as_long_as_the_part_stands_there(bench: Bench) -> None:
    _over_the_high_part(bench)
    text = f"G43\nG53 G0 Z0\nG0 X5 Y5\n{DOWN_FIRST}"
    # Hat er es bestätigt, und es lief bis zum Ende, war dort nichts im Weg.
    bench.run(text, FLAT, "flat")
    bench.go(z=0.0)
    bench.go(10.0, 85.0)
    assert _at_the_top(bench.summary(text, FLAT)) == []


@pytest.mark.parametrize("length_mm", [0.0, 84.9])
def test_without_a_reason_nobody_is_asked(bench: Bench, length_mm: float) -> None:
    """Ohne Länge weiß niemand, wo die Spitze steht. Und 5 mm über dem Teil war schon Luft."""
    _over_the_high_part(bench, ToolData(11, length_mm, 6.0))
    for mode in ("normal", "z_locked", "safe_approach"):
        text = f"G53 G0 Z0\n{DOWN_FIRST}"
        assert _at_the_top(bench.summary(text, FLAT, mode=mode)) == []  # type: ignore[arg-type]


UNSET = Offsets(1, origin=(X, Y, 0.0))
"""Z ist noch nie genullt. Der Nullpunkt liegt dann ganz oben, an der Spindelnase."""
DEEP = "G43\nG0 X5 Y5\nG0 Z-85\nG1 X60 F600\nG53 G0 Z0\n"
"""Kommt von ganz oben und fräst tief unter seinem Nullpunkt."""


@pytest.mark.parametrize("is_touched", [False, True], ids=["nie", "nur X"])
def test_a_zero_that_no_tip_gets_up_to_shows_no_height(bench: Bench, is_touched: bool) -> None:
    """So hoch ragt kein Teil. Trotzdem fragte der Dialog nach „Stopp“ nach dem eigenen, und das
    gleich bei der Abnahme am Simulator (B-396)."""
    bench.go(X, Y + 10.0, 0.0)
    zero = bench.zero(UNSET, "x") if is_touched else UNSET
    bench.go(300.0, 200.0, 0.0)
    for stops_after in (2, None):
        bench.drive(bench.look(DEEP, zero, "flat"), "deep.ngc", stops_after=stops_after)
        bench.go(300.0, 200.0, 0.0)
        for tool in (SHORT, LONG):
            bench.tool = tool
            for mode in ("normal", "z_locked", "safe_approach"):
                assert _at_the_top(bench.summary(DEEP, zero, mode=mode)) == []  # type: ignore[arg-type]


@pytest.mark.parametrize("then", ["", "x", "xy"])
@pytest.mark.parametrize("stops_after", [2, None], ids=["gestoppt", "fertig"])
def test_a_zero_that_somebody_has_touched_shows_it(
    bench: Bench, stops_after: int | None, then: str
) -> None:
    """# SAFETY: Genullt ist es mit dem kurzen Fräser, und der lange kommt selbst ganz oben nicht
    bis zur Oberseite hinauf. Dann ist sie es trotzdem."""
    bench.tool = ToolData(4, 20.0, 6.0)
    bench.touch(X + 30.0, Y + 25.0, -40.0)
    zero = bench.zero(UNSET)
    for axis in then:  # Die Kanten berührt er danach, und dort steht die Spitze tiefer.
        bench.touch(X - 3.0, Y - 3.0, -45.0)
        zero = bench.zero(zero, axis, -3.0)
    bench.tool = LONG
    bench.go(300.0, 200.0, 0.0)
    # Ein Millimeter darüber ist sicher Luft.
    assert set(_at_the_top(bench.summary(DEEP, zero))) == {(2, LONG.length_mm - 39.0)}
    bench.drive(bench.look(DEEP, zero, "flat"), "deep.ngc", stops_after=stops_after)
    bench.go(300.0, 200.0, 0.0)
    # Weg ist es auch danach nicht, und dass es einmal gut ging, beweist nichts.
    known_mm = 39.0 if stops_after else 40.0
    assert (2, LONG.length_mm - known_mm) in _at_the_top(bench.summary(DEEP, zero))


TOWER = Offsets(1, origin=(60.0, 60.0, -56.0))
"""So hoch, dass T5 mit 50 mm gerade noch darüberkommt und T7 mit 70 mm selbst ganz oben nicht."""
AT_THE_TOWER = f"G43\nG0 X5 Y5\nG0 Z5\n{MILLS}"
AT_THE_FLAT = f"G43\nG52 X140 Z-74\nG0 X5 Y5\nG0 Z5\n{MILLS}G52 X0 Z0\n"


@pytest.fixture
def tower(bench: Bench) -> Bench:
    """Links ein sehr hohes Teil, rechts daneben das flache. Das Werkzeug steht links davon."""
    bench.blocks["high"] = replace(bench.blocks["high"], top_mm=-56.0)
    bench.go(10.0, 85.0, 0.0)
    return bench


@pytest.mark.parametrize(
    ("text", "line"),
    [
        (f"T5 M6\n{AT_THE_TOWER}T7 M6\n{AT_THE_FLAT}", 12),
        # Es steht auch da, bevor es daran fräst.
        (f"T7 M6\n{AT_THE_FLAT}T5 M6\n{AT_THE_TOWER}", 4),
        # Am selben Nullpunkt geht es nicht anders, gleich ob auf demselben Fleck oder daneben.
        (f"T5 M6\n{AT_THE_TOWER}T7 M6\nG43\nG0 X30 Y30\nG0 Z-20\nG1 Z-22 F600\n", 11),
        (f"T5 M6\n{AT_THE_TOWER}T7 M6\nG43\nG0 X54 Y46\nG0 Z-20\nG1 Z-22 F600\n", 11),
        (f"T5 M6\n{AT_THE_TOWER}T5 M6\n{AT_THE_FLAT}", None),
    ],
    ids=["danach", "davor", "derselbe Fleck", "daneben", "kurz genug"],
)
def test_a_long_tool_is_asked_about_the_part_of_its_own_program(
    tower: Bench, text: str, line: int | None
) -> None:
    """# SAFETY: Das hohe Teil fräst es mit dem kurzen Fräser. Der lange fuhr danach ganz oben 15 mm
    tief hindurch, und auch beim zweiten Mal fragte niemand (B-400)."""
    for _ in range(2):
        summary = tower.summary(text, TOWER)
        met = _at_the_top(summary)
        assert all(one.is_own for one in summary.whereabouts.meetings if one.is_at_the_top)
        # Beim zweiten Mal ist es auch vom letzten Lauf bekannt.
        assert {one for one, _ in met} == ({line} - {None})
        for _, deeper_mm in met:
            assert deeper_mm is not None
            assert 14.0 - LOWER_MM <= deeper_mm <= 19.0 + LOWER_MM
        tower.run(text, TOWER, "high", "flat")
        tower.go(10.0, 85.0, 0.0)


@pytest.mark.parametrize("tool", [SHORT, LONG], ids=["kurz", "lang"])
@pytest.mark.parametrize(
    ("mode", "line"), [("z_locked", 5), ("safe_approach", 0), ("normal", None)]
)
def test_what_is_in_the_spindle_may_be_too_long_for_the_part_as_well(
    tower: Bench, tool: ToolData, mode: RunMode, line: int | None
) -> None:
    """# SAFETY: Das Programm wechselt zuerst auf den kurzen. Im Probelauf bleibt der lange aber
    drin, und „Sicher anfahren“ fährt noch mit ihm über das Teil (B-400)."""
    tower.tool = tool
    met = _at_the_top(tower.summary(f"T5 M6\n{AT_THE_TOWER}", TOWER, mode=mode))
    assert [one for one, _ in met] == ([line] if tool is LONG and line is not None else [])


@pytest.mark.parametrize("mode", ["safe_approach", "z_locked"])
def test_whatever_it_hits_at_the_very_top_is_asked_before(tmp_path: Path, mode: RunMode) -> None:
    """# SAFETY: Kleine Maschinen, hohe Teile, lange Werkzeuge. Was die Klötze wirklich treffen,
    entscheidet, nicht die Regel. „Sicher anfahren“ fährt dort nur bis zum ersten Schnitt, der
    Probelauf das ganze Programm."""
    hit = asked = 0
    for seed in range(200):
        dice = random.Random(seed)
        spots = dice.sample(SPOTS, 3)
        blocks = {
            f"{n}": Block((x, x + 60.0), (y, y + 50.0), -dice.choice((35.0, 50.0, 70.0, 90.0)))
            for n, (x, y) in enumerate(spots, start=1)
        }
        name = dice.choice(list(blocks))  # An diesem wird gefräst, und es ist flach genug.
        blocks[name] = replace(blocks[name], top_mm=-130.0)
        zeros = {
            name: Offsets(int(name), origin=(one.x[0], one.y[0], one.top_mm))
            for name, one in blocks.items()
        }
        bench = Bench(tmp_path, blocks)
        for other, zero in zeros.items():
            bench.tool = ToolData(5, 25.0, 6.0)
            bench.go(z=0.0)
            bench.run(f"G43\n{DOWN_FIRST}", zero, other, name=f"{other}.ngc")
        bench.tool = ToolData(11, dice.choice((25.0, 40.0, 60.0, 80.0)), dice.choice((3.0, 12.0)))
        bench.go(dice.uniform(0.0, 400.0), dice.uniform(0.0, 250.0), 0.0)
        way: list[Drive] = []
        somewhere = f"G53 G0 X{dice.uniform(0.0, 400.0):.3f} Y{dice.uniform(0.0, 250.0):.3f}\n"
        text = f"G43\n{somewhere}{DOWN_FIRST}"
        summary = bench.summary(text, zeros[name], way, mode)
        ways = [(drive.begin, drive.points[-1]) for drive in way]
        if mode == "safe_approach":
            first_cut = bench.summary(text, zeros[name]).whereabouts.first_cut
            assert first_cut is not None
            ways = [(bench.axes, first_cut)]
        tip_mm, radius_mm = -bench.tool.length_mm, bench.tool.diameter_mm / 2
        hits = {
            other
            for other, one in blocks.items()
            for begin, end in ways
            if one.depth((*begin[:2], tip_mm), (*end[:2], tip_mm), radius_mm) > LOWER_MM
        }
        met = {
            str(one.place.system)
            for one in summary.whereabouts.meetings
            if one.place and one.is_at_the_top and (mode == "z_locked" or not one.leg.line)
        }
        assert hits <= met, seed
        hit, asked = hit + bool(hits), asked + bool(met)
    assert hit >= 20, "Sonst prüfte das hier nichts."
    # Um jedes Teil gelten 50 mm als vielleicht auch noch Teil (ADR-0030).
    assert asked < 3.5 * hit, "Und oft genug fragt es nicht."


@pytest.mark.parametrize("mode", ["normal", "z_locked", "safe_approach"])
def test_whatever_it_hits_of_its_own_at_the_very_top_is_asked_before(
    tmp_path: Path, mode: RunMode
) -> None:
    """# SAFETY: Drei Teile in einem Programm, jedes mit einem Fräser, der darüberkommt, und niemand
    weiß vorher etwas davon. Was die Klötze treffen, entscheidet (B-400)."""
    hit = asked = 0
    for seed in range(150):
        dice = random.Random(seed)
        blocks = {
            f"{n}": Block((x, x + 60.0), (y, y + 50.0), -dice.choice((56.0, 66.0, 80.0, 130.0)))
            for n, (x, y) in enumerate(dice.sample(SPOTS, 3), start=1)
        }
        first = blocks["1"]
        zero = Offsets(1, origin=(first.x[0], first.y[0], first.top_mm))
        text = ""
        for one in blocks.values():
            long_enough = [
                n for n, mm in ((5, 50.0), (10, 60.0), (7, 70.0)) if mm + 5 < -one.top_mm
            ]
            at = (one.x[0] - first.x[0], one.y[0] - first.y[0], one.top_mm - first.top_mm)
            shift = " ".join(f"{axis}{mm:g}" for axis, mm in zip("XYZ", at, strict=True))
            text += f"T{dice.choice(long_enough)} M6\nG43\nG52 {shift}\nG0 X5 Y5\nG0 Z5\n{MILLS}"
        bench = Bench(tmp_path, blocks, tool=ToolData(11, dice.choice((40.0, 60.0, 80.0)), 6.0))
        bench.go(dice.uniform(0.0, 400.0), dice.uniform(0.0, 250.0), 0.0)
        way: list[Drive] = []
        summary = bench.summary(text, zero, way, mode)
        in_spindle = bench.tool
        ways = [
            (drive.begin, drive.points[-1], drive.tool)
            for drive in way
            if drive.begin[2] > -drive.tool.length_mm - 0.01
        ]
        if mode == "z_locked":
            ways = [(drive.begin, drive.points[-1], in_spindle) for drive in way]
        elif mode == "safe_approach":
            first_cut = summary.whereabouts.first_cut
            assert first_cut is not None
            ways.append((bench.axes, first_cut, in_spindle))
        hits = {
            (one.x[0], one.y[0])
            for one in blocks.values()
            for begin, end, tool in ways
            if one.depth(
                (*begin[:2], -tool.length_mm), (*end[:2], -tool.length_mm), tool.diameter_mm / 2
            )
            > LOWER_MM
        }
        met = {
            one.place.zero[:2]
            for one in summary.whereabouts.meetings
            if one.place and one.is_at_the_top
        }
        assert hits <= met, seed
        hit, asked = hit + bool(hits), asked + bool(met)
    assert hit >= 20, "Sonst prüfte das hier nichts."
    assert asked < 2.5 * hit, "Und oft genug fragt es nicht."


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
