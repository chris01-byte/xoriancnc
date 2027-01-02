"""„Keines davon ist mehr da“: Der Dialog nennt frühere Teile, ein Knopf vergisst sie.

Der Service kann nicht nachsehen. Deshalb vergisst er nur, was jemand beim Namen gelesen hat, und
nie das Teil, an dem das Programm gleich fräst (ADR-0030).
"""

from __future__ import annotations

import random
from collections.abc import Collection
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from core.machine.offsets import Offsets
from core.program_check import other_parts
from core.state_machine import COORDINATE_SYSTEMS, RunMode
from core.work_place import Area, WorkPlace, WorkPlaces, zero_in
from tests.bench import TOOLS, Bench, Block, Look
from tests.test_program_runner import FLAT as FLAT_ZERO
from tests.test_program_runner import HIGH as HIGH_ZERO
from tests.test_program_runner import Shop, _asks_for, _runs, _systems
from tests.test_work_place import (
    BEGINNINGS,
    BEHIND,
    BLOCKS,
    DOWN_FIRST,
    ENDS,
    FLAT,
    HIGH,
    MIDDLES,
    OVER_FIRST,
    TOPS,
    _raised,
    _set_up,
)


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path, dict(BLOCKS))


@pytest.fixture
def shop(tmp_path: Path) -> Shop:
    return Shop(tmp_path)


def _named(look: Look) -> list[tuple[str | None, str]]:
    return [
        (None if part.program is None else part.program.name, COORDINATE_SYSTEMS[part.system - 1])
        for part in look.other_parts
    ]


def test_the_dialog_names_what_it_believes_to_be_there(bench: Bench) -> None:
    """Das hohe ist längst abgespannt. Bisher fragte er vor jedem Programm wieder danach."""
    bench.run(DOWN_FIRST, HIGH, "high", name="high.ngc")
    bench.go_over(BEHIND)
    bench.run(DOWN_FIRST, BEHIND, "behind", name="behind.ngc")
    del bench.blocks["high"], bench.blocks["behind"]
    bench.axes = (0.0, 0.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and not look.hits
    # Alle auf einmal, auch das, an dem dieses Programm gar nicht vorbeikommt.
    assert _named(look) == [("behind.ngc", "g56"), ("high.ngc", "g54")]
    bench.forget(look)
    for text in (DOWN_FIRST, OVER_FIRST):
        look = bench.run(text, FLAT, "flat", name="flat.ngc")
        assert not look.asks and not look.other_parts


def test_what_he_marks_as_still_there_stays(bench: Bench) -> None:
    """# SAFETY: Nur das hintere ist weg. Vor dem hohen warnt der Dialog weiter."""
    bench.run(DOWN_FIRST, HIGH, "high", name="high.ngc")
    bench.go_over(BEHIND)
    bench.run(DOWN_FIRST, BEHIND, "behind", name="behind.ngc")
    del bench.blocks["behind"]
    bench.go(90.0, 85.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    bench.forget(look, look.other_parts[1])
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}
    assert _named(look) == [("high.ngc", "g54")]


def test_as_long_as_it_asks_for_none_it_names_none(bench: Bench) -> None:
    """Sonst böte der Dialog den Knopf bei jedem Start an, und jemand drückte ihn aus Gewohnheit."""
    bench.run(DOWN_FIRST, HIGH, "high", name="high.ngc")
    look = bench.look(OVER_FIRST, FLAT, "flat")
    assert not look.asks and not look.other_parts
    # Hier fragt er, aber nach seinem eigenen.
    flat = _set_up(bench, FLAT, bench.blocks["flat"])
    bench.touch(230.0, 85.0, -120.0)
    low = "G43\nG0 X5 Y5 Z-3\nG1 Z-4 F600\nG1 X40\nG53 G0 Z0\n"
    look = bench.look(low, flat, "flat")
    assert look.work.meetings and not look.other_parts


def test_a_second_zero_point_at_the_same_part_is_named(bench: Bench) -> None:
    """# SAFETY: Erst läuft „op10“ in G54, dann „op20“ in G55 am selben Teil, 30 mm tiefer. Sonst
    steht nichts auf dem Tisch. „Tisch ist leer“ hätte hier jeder guten Gewissens gedrückt."""
    bench.blocks = {"part": Block((60.0, 180.0), (60.0, 110.0), -90.0)}
    bench.run(DOWN_FIRST, HIGH, "part", name="op10.ngc")
    step = Offsets(2, origin=(130.0, 60.0, -120.0))
    bench.go(z=0.0)
    look = bench.look(DOWN_FIRST, step, "part")
    assert look.asks
    assert _named(look) == [("op10.ngc", "g54")]


@pytest.mark.parametrize("is_milled", [True, False])
def test_its_own_part_stays(bench: Bench, is_milled: bool) -> None:
    """# SAFETY: Auch wenn jemand daran erst genullt hat, und auch, was er für X und Y an der Kante
    zeigte."""
    bench.run(DOWN_FIRST, HIGH, "high", name="high.ngc")
    flat = _set_up(bench, FLAT, bench.blocks["flat"])
    if is_milled:
        bench.go_over(flat)
        bench.run(DOWN_FIRST, flat, "flat", name="flat.ngc")
    before = [place for place in bench.places.known if place.system == 2]
    bench.axes = (0.0, 0.0, 0.0)
    look = bench.look(DOWN_FIRST, flat, "flat")
    assert _named(look) == [("high.ngc", "g54")]
    bench.forget(look)
    assert list(bench.places.known) == before


def test_what_he_has_touched_stays_his_even_if_the_program_zeroes_anew(bench: Bench) -> None:
    """# SAFETY: Das Programm setzt seinen Nullpunkt selbst, einen halben Millimeter höher. Das
    Teil, an dem er eben genullt hat, ist trotzdem seines."""
    bench.run(DOWN_FIRST, HIGH, "high", name="high.ngc")
    flat = _set_up(bench, FLAT, bench.blocks["flat"])
    bench.go(90.0, 85.0, 0.0)
    here = bench.tip[2] - flat.origin[2]
    look = bench.look(f"G43\nG92 Z{here - 0.5}\n{DOWN_FIRST}", flat, "flat")
    assert look.work.places[0].zero != zero_in(flat)
    assert _named(look) == [("high.ngc", "g54")]


def test_what_somebody_has_worked_at_since_then_stays(bench: Bench) -> None:
    """# SAFETY: Der Dialog steht noch offen, und jemand nullt am anderen Gerät am hohen Teil. Also
    ist es da."""
    bench.run(DOWN_FIRST, HIGH, "high", name="high.ngc")
    bench.axes = (0.0, 0.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    bench.touch(63.0, 63.0, -90.0)
    bench.zero(HIGH)
    bench.forget(look)
    bench.go(90.0, 85.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and look.hits == {"high": pytest.approx(35.0)}


def test_he_never_claims_that_there_is_air(bench: Bench) -> None:
    """# SAFETY: Nach einem Update weiß er nicht, was sonst noch dasteht. Dass die bekannten weg
    sind, sagt darüber nichts. Und was er von freien Wegen weiß, bleibt, wie es war."""
    bench.places = WorkPlaces()
    bench.run(DOWN_FIRST, HIGH, "high", name="high.ngc")
    bench.places = replace(bench.places, is_complete=False)
    bench.axes = (0.0, 0.0, 0.0)
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    free_ways = bench.places.free_ways
    bench.forget(look)
    assert (bench.places.known, bench.places.is_complete) == ((), False)
    assert bench.places.free_ways == free_ways
    look = bench.look(DOWN_FIRST, FLAT, "flat")
    assert look.asks and not look.other_parts


def test_a_dry_run_names_only_what_is_in_the_way_at_the_very_top(bench: Bench) -> None:
    """Z bleibt dort oben. Nach einem Teil, über das es hinwegfährt, fragt er gar nicht."""
    bench.run(DOWN_FIRST, HIGH, "high", name="high.ngc")
    bench.axes = (0.0, 0.0, 0.0)
    zeros = [(FLAT.system, zero_in(FLAT))]
    summary = bench.summary(DOWN_FIRST, FLAT)
    modes: tuple[RunMode, ...] = ("normal", "z_locked")
    found = [other_parts(bench.places, summary, zeros, mode) for mode in modes]
    assert [len(places) for places in found] == [1, 0]
    # Ein langes Werkzeug reicht selbst ganz oben noch in ein sehr hohes hinein.
    bench.blocks["high"] = replace(bench.blocks["high"], top_mm=-55.0)
    tall = replace(HIGH, origin=(60.0, 60.0, -55.0))
    bench.places = WorkPlaces(is_complete=True)
    bench.run(DOWN_FIRST, tall, "high", name="high.ngc")
    bench.tool, bench.axes = TOOLS[1], (0.0, 80.0, 0.0)
    summary = bench.summary(f"G43\n{_raised(OVER_FIRST, 0.0)}", FLAT)
    assert any(meeting.is_at_the_top for meeting in summary.whereabouts.meetings)
    assert other_parts(bench.places, summary, zeros, "z_locked")


# ---- Teile kommen und gehen ----------------------------------------------------------------------


def _is_gone(place: WorkPlace, blocks: Collection[Block]) -> bool:
    """Er sieht nach: Steht dort, wo dieser Arbeitsplatz liegt, noch irgendetwas?"""
    return not any(
        low - 5.0 < high_side and high + 5.0 > low_side
        for area in place.areas
        for block in blocks
        if area.y[0] - 5.0 < block.y[1] and area.y[1] + 5.0 > block.y[0]
        for (low, high), (low_side, high_side) in [(area.x, block.x)]
    )


def _a_week_at_the_bench(directory: Path, seed: int) -> tuple[int, int]:
    """Sage, wie oft er den Knopf hielt, und wie oft danach noch eines im Weg stand.

    In jeder zweiten Woche nimmt er immer G54 und nennt jedes Programm „1001“.
    """
    dice, has_one_name = random.Random(seed), seed % 2 == 1
    spots = {1: (60.0, 60.0), 2: (200.0, 60.0), 3: (340.0, 60.0), 4: (130.0, 200.0)}
    bench, known = Bench(directory, {}), set[str]()
    zeros: dict[str, Offsets] = {}
    held = warned = 0
    for _ in range(14):
        system = dice.choice(list(spots))
        (x, y), part = spots[system], f"{system}"
        if part not in bench.blocks or dice.random() < 0.15:
            top_mm = dice.choice(TOPS)
            bench.blocks[part] = Block((x, x + 60.0), (y, y + 50.0), top_mm)
            bench.touch(x + 3.0, y + 3.0, top_mm)
            zeros[part] = bench.zero(Offsets(1 if has_one_name else system, origin=(x, y, top_mm)))
            known.add(part)
        elif dice.random() < 0.35:
            del bench.blocks[part]
            known.discard(part)
            continue
        if dice.random() < 0.5:
            bench.axes = (0.0, 0.0, 0.0)
        high = dice.choice((2, 5, 5, 10, 15))
        begin, middle, end = map(dice.choice, (BEGINNINGS, MIDDLES, ENDS))
        text = f"G43\n{begin}{middle}{end}".replace("{0}", str(high))
        for _ in range(2):
            look = bench.look(text, zeros[part], part)
            blocks = bench.blocks.values()
            there = [one for one in look.other_parts if not _is_gone(one, blocks)]
            if len(there) < len(look.other_parts):
                held += 1
                bench.forget(look, *there)
                look = bench.look(text, zeros[part], part)
                assert set(look.other_parts) <= set(there)
            seen = known.intersection(look.hits)
            assert look.asks or not seen, (seed, part, look.hits, text)
            if not look.hits:
                bench.drive(look, "1001" if has_one_name else f"{part}{dice.choice('ab')}")
                break
            warned += bool(seen)
            bench.go_over(zeros[part])
    return held, warned


@pytest.mark.parametrize("seeds", [range(n, n + 25) for n in range(0, 150, 25)], ids=str)
def test_who_tells_the_truth_is_warned_as_before(tmp_path: Path, seeds: range) -> None:
    """# SAFETY: Er kreuzt an, was noch dasteht, und hält den Knopf für den Rest. Vor jedem Teil,
    das noch da ist, warnt der Dialog dann wie immer."""
    results = [_a_week_at_the_bench(tmp_path, seed) for seed in seeds]
    held, warned = map(sum, zip(*results, strict=True))
    assert held > 5 and warned > 5, "Sonst prüfte das hier nichts."


# ---- Über das Kommando ---------------------------------------------------------------------------


def _forget(shop: Shop, check: dict[str, object], *numbers: int) -> dict[str, object]:
    data = check["data"]
    assert isinstance(data, dict)
    params = {"check_id": data["check_id"], "parts": list(numbers or [1])}
    return shop.run("program.forget_parts", params)


def _parts(check: dict[str, object]) -> list[dict[str, Any]]:
    data = check["data"]
    assert isinstance(data, dict)
    return list(data["other_parts"])


def _told(check: dict[str, object]) -> list[tuple[int, str | None, str]]:
    return [(part["number"], part["program"], part["wcs"]) for part in _parts(check)]


def test_one_press_ends_the_questions(shop: Shop) -> None:
    shop.load()
    _runs(shop, HIGH_ZERO)
    assert _asks_for(shop, FLAT_ZERO)
    check = shop.check()
    assert _told(check) == [(1, "part.ngc", "g54")]
    before = shop.control.names.copy()
    assert _forget(shop, check)["status"] == "accepted"
    assert shop.control.names == before, "An der Maschine ändert das nichts."
    assert _systems(shop) == []
    assert not _asks_for(shop, FLAT_ZERO)
    # Was geprüft war, gilt noch, und starten lässt es sich auch.
    _runs(shop, FLAT_ZERO)
    assert _systems(shop) == [2]


def test_what_is_still_there_is_not_forgotten(shop: Shop) -> None:
    """# SAFETY: Er hat es angekreuzt. Genannt ist nur das andere, an dem zuletzt jemand nullte."""
    shop.load()
    _runs(shop, HIGH_ZERO)
    notes = shop.control.notes
    (high,) = notes.now.places.known
    touched = replace(high, system=3, program=None)
    notes.change(places=replace(notes.now.places, known=(high, touched)))
    _asks_for(shop, FLAT_ZERO)
    check = shop.check()
    assert _told(check) == [(1, None, "g56"), (2, "part.ngc", "g54")]
    assert _forget(shop, check, 1)["status"] == "accepted"
    assert notes.now.places.known == (high,)
    assert _asks_for(shop, FLAT_ZERO)


def test_parts_of_the_same_name_are_told_apart_by_their_place(shop: Shop) -> None:
    """# SAFETY: Mancher nennt jedes Teil „1001.nc“ und nimmt immer G54. Las er nur den Namen,
    dachte er an eines, und vergessen waren beide."""
    shop.load()
    _runs(shop, HIGH_ZERO)
    notes = shop.control.notes
    (high,) = notes.now.places.known
    aside = replace(
        high,
        zero=(high.zero[0] + 150.0, *high.zero[1:]),
        areas=tuple(replace(area, x=(area.x[0] + 150.0, area.x[1] + 150.0)) for area in high.areas),
    )
    notes.change(places=replace(notes.now.places, known=(aside, high)))
    _asks_for(shop, FLAT_ZERO)
    check = shop.check()
    assert _told(check) == [(1, "part.ngc", "g54"), (2, "part.ngc", "g54")]
    here, there = (part["x_mm"] for part in _parts(check))
    assert there - here == pytest.approx(150.0)
    assert here == pytest.approx(sum(high.middle[:1]), abs=0.1)
    assert _forget(shop, check, 2)["status"] == "accepted"
    assert notes.now.places.known == (high,)


def test_a_part_is_where_it_was_milled_and_not_where_its_zero_is() -> None:
    """Der Nullpunkt liegt oft auf einer Ecke oder gleich daneben."""
    inside, aside = Area((100.0, 140.0), (50.0, 60.0)), Area((120.0, 180.0), (40.0, 55.0))
    only_an_edge = Area((-300.0, 500.0), (0.0, 400.0), is_edge=True)
    part = WorkPlace(1, (90.0, 30.0, 0.0, 0.0), (inside, aside, only_an_edge))
    assert part.middle == (140.0, 50.0)
    assert replace(part, areas=(only_an_edge,)).middle == (100.0, 200.0)
    assert replace(part, areas=()).middle == (90.0, 30.0)


def test_only_what_the_last_look_at_the_machine_has_named(shop: Shop) -> None:
    """# SAFETY: Seit der Prüfung ist etwas geschehen. Was jetzt dasteht, hat niemand gelesen."""
    shop.load()
    _runs(shop, HIGH_ZERO)
    _asks_for(shop, FLAT_ZERO)
    check = shop.check()
    shop.control.revision += 1
    assert _forget(shop, check)["reason"] == "check_outdated"
    unknown = {"data": {"check_id": "unknown"}}
    assert _forget(shop, unknown)["reason"] == "check_outdated"  # type: ignore[arg-type]
    assert _systems(shop) == [1]


def test_nobody_forgets_what_the_check_has_not_named(shop: Shop) -> None:
    """# SAFETY: Genannt ist nur das erste. Das Teil dieses Programms hat hier keine Nummer."""
    shop.load()
    _runs(shop, HIGH_ZERO)
    _runs(shop, FLAT_ZERO, "low_start")
    shop.control.notes.change(places=replace(shop.control.notes.now.places, free_ways=()))
    _asks_for(shop, FLAT_ZERO)
    check = shop.check()
    for numbers in ([2], [1, 2], [1, 7]):
        assert _forget(shop, check, *numbers)["reason"] == "invalid_params"
        assert _systems(shop) == [1, 2]
    assert _forget(shop, check)["status"] == "accepted"
    assert _systems(shop) == [2]


@pytest.mark.parametrize("activity", ["program", "jogging", "off", "estop"])
def test_while_something_moves_nobody_forgets(shop: Shop, activity: str) -> None:
    """Ein laufendes Programm hält gerade fest, was dort steht."""
    shop.load()
    _runs(shop, HIGH_ZERO)
    _asks_for(shop, FLAT_ZERO)
    check = shop.check()
    shop.control.activity = activity  # type: ignore[assignment]
    assert _forget(shop, check)["status"] == "rejected"
    assert _systems(shop) == [1]
