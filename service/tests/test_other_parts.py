"""„Keines davon ist mehr da“: Der Dialog nennt frühere Teile, ein Knopf vergisst sie.

Der Service kann nicht nachsehen. Deshalb vergisst er nur, was jemand beim Namen gelesen hat, und
nie das Teil am Nullpunkt, von dem aus das Programm gleich fräst (ADR-0030).
"""

from __future__ import annotations

import random
from collections.abc import Collection
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from core.machine.offsets import Offsets
from core.program_check import OtherPart, other_parts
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
    PARKS,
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
        for part in (other.place for other in look.other_parts)
    ]


def _maybe_own(look: Look) -> list[bool]:
    """Nenne zu jedem, ob der Dialog es von sich aus als vorhanden ankreuzt."""
    return [other.may_be_own for other in look.other_parts]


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


def test_a_second_zero_point_at_the_same_part_is_marked_beforehand(bench: Bench) -> None:
    """# SAFETY: Erst läuft „op10“ in G54, dann „op20“ in G55 am selben Teil, 30 mm tiefer. Das Teil
    steht noch da, in der Liste heißt es aber „op10“. Wer es danach für weg hielt und den Knopf
    drückte, dem fuhr „op20“ ohne Frage hinein.
    """
    bench.blocks = {
        "part": Block((60.0, 180.0), (60.0, 110.0), -90.0),
        "behind": BLOCKS["behind"],
    }
    bench.run(DOWN_FIRST, BEHIND, "behind", name="behind.ngc")
    bench.run(DOWN_FIRST, HIGH, "part", name="op10.ngc")
    step = Offsets(2, origin=(130.0, 60.0, -120.0))
    bench.go(z=0.0)
    look = bench.look(DOWN_FIRST, step, "part")
    assert look.asks
    assert _named(look) == [("op10.ngc", "g54"), ("behind.ngc", "g56")]
    assert _maybe_own(look) == [True, False]


def test_what_stood_at_the_same_place_before_can_be_forgotten(bench: Bench) -> None:
    """Auf einem großen Tisch liegt jedes Stück woanders, und das neue meist ein Stück weit dort, wo
    das alte lag. Danach fragt der Dialog am öftesten, und aus der Liste war es verschwunden."""
    bench.run(DOWN_FIRST + PARKS, HIGH, "high", name="high.ngc")
    bench.blocks = {"new": Block((40.0, 200.0), (40.0, 190.0), -130.0)}
    new = _set_up(bench, Offsets(1, origin=(40.0, 40.0, -130.0)), bench.blocks["new"])
    look = bench.look(DOWN_FIRST, new, "new")
    assert look.asks and not look.hits
    assert (_named(look), _maybe_own(look)) == ([("high.ngc", "g54")], [True])
    bench.forget(look)
    assert not bench.look(DOWN_FIRST, new, "new").asks


FAR = "G43\nG0 Z5\nG0 X125 Y5\nG1 Z-1 F600\nG1 X150\nG0 Z5\n"
"""Auf einer großen Platte, weit weg von ihrem Nullpunkt."""


@pytest.mark.parametrize(
    ("before", "shift"), [(None, ""), (None, "G52 Z0.4\n"), (DOWN_FIRST, "G52 X0.3\n")]
)
def test_what_is_at_its_own_zero_is_its_own_however_far(
    bench: Bench, before: str | None, shift: str
) -> None:
    """# SAFETY: Eine Platte, 160 mm lang. Genullt ist sie vorn links, gefräst wird rechts. Und
    verschiebt ein Programm seinen Nullpunkt selbst, zählt der verschobene."""
    bench.blocks["flat"] = Block((200.0, 360.0), (60.0, 110.0), -130.0)
    del bench.blocks["behind"]
    bench.run(DOWN_FIRST + PARKS, HIGH, "high", name="high.ngc")
    flat = _set_up(bench, FLAT, bench.blocks["flat"])
    if before is not None:
        # Hier hat niemand genullt. Den Nullpunkt kennt nur das Programm.
        bench.places = replace(bench.places, known=bench.places.known[:1])
        bench.go_over(flat)
        bench.run(f"{shift}{before}{PARKS}", flat, "flat", name="left.ngc")
    bench.axes = (0.0, 80.0, 0.0)
    look = bench.look(f"{shift}{FAR}", flat, "flat")
    assert len(bench.places.known) == 2
    assert _named(look) == [("high.ngc", "g54")]


@pytest.mark.parametrize("nudge", [(0.05, 0.0, 0.0), (0.0, 0.0, -0.1), (0.0, 0.3, 0.2)])
def test_a_zero_set_once_more_leaves_the_part_its_own(
    bench: Bench, nudge: tuple[float, float, float]
) -> None:
    """# SAFETY: In MDI um ein Zehntel nachgestellt, und sein eigenes Teil steht in der Liste. Es
    ist angekreuzt: Wer den Knopf hält, vergisst nur das andere."""
    bench.run(DOWN_FIRST + PARKS, HIGH, "high", name="high.ngc")
    flat = _set_up(bench, FLAT, bench.blocks["flat"])
    bench.go_over(flat)
    bench.run(DOWN_FIRST + PARKS, flat, "flat", name="flat.ngc")
    x, y, z = (one + by for one, by in zip(flat.origin, nudge, strict=True))
    look = bench.look(DOWN_FIRST, replace(flat, origin=(x, y, z)), "flat")
    assert look.asks
    assert _named(look) == [("flat.ngc", "g55"), ("high.ngc", "g54")]
    assert _maybe_own(look) == [True, False]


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


def _is_gone(part: OtherPart, blocks: Collection[Block]) -> bool:
    """Er sieht an jedem Platz nach, den der Dialog nennt: Steht dort noch etwas?"""
    return not any(
        block.x[0] - 5.0 <= x <= block.x[1] + 5.0 and block.y[0] - 5.0 <= y <= block.y[1] + 5.0
        for x, y in part.place.spots
        for block in blocks
    )


def _a_week_at_the_bench(directory: Path, seed: int) -> tuple[int, int]:
    """Sage, wie oft er den Knopf hielt, und wie oft danach noch eines im Weg stand.

    In jeder zweiten Woche nimmt er immer G54 und nennt jedes Programm „1001“. Und in zweien von
    vieren rührt er nie an, was der Dialog von sich aus angekreuzt hat.
    """
    dice, has_one_name, trusts_the_marks = random.Random(seed), seed % 2 == 1, seed % 4 < 2
    spots = {1: (60.0, 60.0), 2: (200.0, 60.0), 3: (340.0, 60.0), 4: (130.0, 200.0)}
    bench, known, turned = Bench(directory, {}), set[str](), set[str]()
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
            turned.discard(part)
        elif dice.random() < 0.3:
            del bench.blocks[part]
            known.discard(part)
            continue
        elif dice.random() < 0.2:
            # Das zweite Programm am selben Teil, mit einem eigenen Nullpunkt.
            x, y, z = x + 15.0, y + 10.0, bench.blocks[part].top_mm
            bench.touch(x + 3.0, y + 3.0, z)
            zeros[part] = bench.zero(Offsets(2 if has_one_name else 5, origin=(x, y, z)))
            turned.add(part)
        if dice.random() < 0.5:
            bench.axes = (0.0, 0.0, 0.0)
        high = dice.choice((2, 5, 5, 10, 15))
        begin, middle, end = map(dice.choice, (BEGINNINGS, MIDDLES, ENDS))
        text = f"G43\n{begin}{middle}{end}".replace("{0}", str(high))
        for _ in range(2):
            look = bench.look(text, zeros[part], part)
            own = [one for one in look.other_parts if not _is_gone(one, [bench.blocks[part]])]
            assert all(one.may_be_own for one in own), (
                f"Sein eigenes Teil ist nicht angekreuzt: {seed}, {part}"
            )
            there = [
                one
                for one in look.other_parts
                if (trusts_the_marks and one.may_be_own) or not _is_gone(one, bench.blocks.values())
            ]
            if len(there) < len(look.other_parts):
                held += 1
                bench.forget(look, *there)
                look = bench.look(text, zeros[part], part)
                assert {one.place for one in look.other_parts} <= {one.place for one in there}
            # Manche Kontur passt zu diesem Nullpunkt nicht. So läuft sie nicht, und darum geht es
            # hier auch nicht.
            seen = (known - ({part} & turned)).intersection(look.hits)
            assert look.asks or not seen, (seed, part, look.hits, text)
            if not look.hits:
                bench.drive(look, "1001" if has_one_name else f"{part}{dice.choice('ab')}")
                break
            warned += bool(seen)
            bench.go_over(zeros[part])
    return held, warned


@pytest.mark.parametrize("seeds", [range(n, n + 25) for n in range(0, 150, 25)], ids=str)
def test_who_tells_the_truth_is_warned_as_before(tmp_path: Path, seeds: range) -> None:
    """# SAFETY: Er sieht an jedem Platz nach, den der Dialog nennt, kreuzt an, was noch dasteht,
    und hält den Knopf für den Rest. Vor jedem Teil, das noch da ist, warnt der Dialog dann wie
    immer, und sein eigenes war von Anfang an angekreuzt."""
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
    aside = _moved(high, 0.0, 150.0)
    notes.change(places=replace(notes.now.places, known=(aside, high)))
    _asks_for(shop, FLAT_ZERO)
    check = shop.check()
    assert _told(check) == [(1, "part.ngc", "g54"), (2, "part.ngc", "g54")]
    assert [part["may_be_own"] for part in _parts(check)] == [False, False]
    (here,), (there,) = (part["spots"] for part in _parts(check))
    assert (here["x_mm"], here["y_mm"]) == pytest.approx(high.spots[0], abs=0.1)
    assert there == {**here, "y_mm": pytest.approx(here["y_mm"] + 150.0)}
    assert _forget(shop, check, 2)["status"] == "accepted"
    assert notes.now.places.known == (high,)


def _moved(part: WorkPlace, x_mm: float, y_mm: float) -> WorkPlace:
    """Stelle dasselbe Teil noch einmal woandershin."""
    x, y, *rest = part.zero
    areas = tuple(
        replace(
            area,
            x=(area.x[0] + x_mm, area.x[1] + x_mm),
            y=(area.y[0] + y_mm, area.y[1] + y_mm),
        )
        for area in part.areas
    )
    return replace(part, zero=(x + x_mm, y + y_mm, rest[0], rest[1]), areas=areas)


def test_it_says_which_one_may_be_its_own(shop: Shop) -> None:
    """# SAFETY: Daran erkennt die Oberfläche, was sie von sich aus ankreuzt."""
    shop.load()
    _runs(shop, HIGH_ZERO)
    notes = shop.control.notes
    (high,) = notes.now.places.known
    beside = _moved(high, FLAT_ZERO[0] - HIGH_ZERO[0] + 20.0, 0.0)
    notes.change(places=replace(notes.now.places, known=(high, beside)))
    _asks_for(shop, FLAT_ZERO)
    told = [(part["spots"][0]["x_mm"] > 150.0, part["may_be_own"]) for part in _parts(shop.check())]
    assert told == [(True, True), (False, False)]


def test_a_part_is_where_it_was_milled_and_not_where_its_zero_is() -> None:
    """Der Nullpunkt liegt oft auf einer Ecke oder gleich daneben."""
    inside, aside = Area((100.0, 140.0), (50.0, 60.0)), Area((120.0, 180.0), (40.0, 55.0))
    only_an_edge = Area((-300.0, 500.0), (0.0, 400.0), is_edge=True)
    part = WorkPlace(1, (90.0, 30.0, 0.0, 0.0), (inside, aside, only_an_edge))
    assert part.spots == [(140.0, 50.0)]
    assert replace(part, areas=(only_an_edge,)).spots == [(100.0, 200.0)]
    assert replace(part, areas=()).spots == [(90.0, 30.0)]


def test_two_parts_from_one_zero_have_two_places(bench: Bench) -> None:
    """# SAFETY: Ein Programm fräst von G54 aus an zwei Teilen. In der Mitte dazwischen ist nichts,
    und wer nur dort nachsah, hielt beide für weg."""
    bench.blocks["high_too"] = Block((60.0, 120.0), (260.0, 310.0), -90.0)
    both = f"{DOWN_FIRST}G0 X5 Y205\nG1 Z-1 F600\nG1 X40\nG1 Y235\nG0 Z5\n{PARKS}"
    bench.run(both, HIGH, "high", "high_too", name="both.ngc")
    flat = _set_up(bench, FLAT, bench.blocks["flat"])
    bench.axes = (0.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, flat, "flat")
    assert _named(look) == [("both.ngc", "g54")]
    assert [round(y) for _, y in look.other_parts[0].place.spots] == [78, 280]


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
