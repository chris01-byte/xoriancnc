"""„Hier steht keines mehr“: Der Dialog nennt Bereiche auf dem Tisch, ein Knopf vergisst sie.

Der Service kann nicht nachsehen. Deshalb vergisst er nur, wo ein Mensch nachgesehen hat, und nie
das Teil am Nullpunkt, von dem aus das Programm gleich fräst (ADR-0030).
"""

from __future__ import annotations

import random
from collections.abc import Iterable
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


def _still_has_one(part: OtherPart, blocks: Iterable[Block]) -> bool:
    """Er sieht im ganzen Bereich nach, den der Dialog nennt: Steht dort noch eines von diesen?"""
    (left, right), (front, back) = part.place.region.x, part.place.region.y
    return any(
        block.x[0] <= right and left <= block.x[1] and block.y[0] <= back and front <= block.y[1]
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
    # Daran hat er seit dem Aufspannen schon gefräst. Für das nächste Programm ist es ein früheres.
    worked = set[str]()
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
            worked.discard(part)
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
            own = [bench.blocks[part]] if part in worked else []
            mine = [one for one in look.other_parts if _still_has_one(one, own)]
            assert all(one.may_be_own for one in mine), (
                f"Sein eigenes Teil ist nicht angekreuzt: {seed}, {part}"
            )
            earlier = [*own, *(block for name, block in bench.blocks.items() if name != part)]
            there = [
                one
                for one in look.other_parts
                if (trusts_the_marks and one.may_be_own) or _still_has_one(one, earlier)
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
                worked.add(part)
                break
            warned += bool(seen)
            bench.go_over(zeros[part])
    return held, warned


@pytest.mark.parametrize("seeds", [range(n, n + 25) for n in range(0, 150, 25)], ids=str)
def test_who_tells_the_truth_is_warned_as_before(tmp_path: Path, seeds: range) -> None:
    """# SAFETY: Er sieht in jedem Bereich nach, den der Dialog nennt, kreuzt an, wo noch eines
    steht, und hält den Knopf für den Rest. Vor jedem Teil, das noch da ist, warnt der Dialog dann
    wie immer, und sein eigenes war von Anfang an angekreuzt."""
    results = [_a_week_at_the_bench(tmp_path, seed) for seed in seeds]
    held, warned = map(sum, zip(*results, strict=True))
    assert held > 5 and warned > 5, "Sonst prüfte das hier nichts."


def _around(x: float, width: float, depth: float = 50.0) -> str:
    """Fahre einmal außen um ein Teil herum, das so weit rechts vom Nullpunkt beginnt."""
    return (
        f"G0 X{x - 4} Y-4\nG0 Z5\nG1 Z-3 F600\nG1 X{x + width + 4}\nG1 Y{depth + 4}\n"
        f"G1 X{x - 4}\nG1 Y-4\nG0 Z5\n"
    )


def _in_it(x: float, width: float, depth: float = 50.0) -> str:
    """Fräse eine Tasche hinein."""
    return (
        f"G0 X{x + 6} Y6\nG0 Z5\nG1 Z-1 F600\nG1 X{x + width - 6}\nG1 Y{depth - 6}\n"
        f"G1 X{x + 6}\nG0 Z5\n"
    )


def _drilled(x: float, width: float, depth: float = 50.0) -> str:
    """Bohre zwei Löcher, an zwei Ecken."""
    return (
        f"G0 X{x + 6} Y6\nG0 Z5\nG1 Z-3 F300\nG0 Z5\n"
        f"G0 X{x + width - 6} Y{depth - 6}\nG1 Z-3\nG0 Z5\n"
    )


def _a_week_with_rows(directory: Path, seed: int) -> int:
    """Spanne jeden Tag ein bis drei gleiche Teile auf und fräse sie von einem Nullpunkt aus. Sage,
    wie oft er den Knopf hielt.

    In jeder zweiten Woche nimmt er immer G54 und nennt jedes Programm „1001“.
    """
    dice, has_one_name = random.Random(seed), seed % 2 == 1
    bench, milled, held = Bench(directory, {}), set[str](), 0
    for day in range(6):
        for name in [name for name in bench.blocks if dice.random() < 0.45]:
            del bench.blocks[name]
        width, gap = dice.choice((30.0, 40.0, 60.0, 80.0)), dice.choice((10.0, 20.0, 30.0, 50.0))
        step, top_mm = width + gap, dice.choice((-90.0, -130.0, -130.0))
        x, y = dice.choice(range(40, 300, 10)), dice.choice((60.0, 60.0, 180.0))
        new = {
            f"{day}{n}": Block((x + n * step, x + n * step + width), (y, y + 50.0), top_mm)
            for n in range(dice.choice((1, 1, 2, 3)))
        }
        if any(_overlap(one, other) for one in new.values() for other in bench.blocks.values()):
            continue
        bench.blocks.update(new)
        (corner, *_) = new.values()
        zero = Offsets(1 if has_one_name else dice.randint(1, 5), origin=(x, y, top_mm))
        zero = _set_up(bench, zero, corner)
        shape = dice.choice((_around, _in_it, _drilled))
        cuts = "".join(shape(n * step, width) for n in range(len(new)))
        bench.axes = (dice.choice((0.0, 600.0)), dice.choice((85.0, 205.0)), 0.0)
        look = bench.look(f"G43\nG0 Z5\n{cuts}{PARKS}", zero, *new)
        earlier = [block for name, block in bench.blocks.items() if name not in new]
        there = [one for one in look.other_parts if _still_has_one(one, earlier)]
        if len(there) < len(look.other_parts):
            held += 1
            bench.forget(look, *there)
            look = bench.look(look.text, zero, *new)
            seen = milled.intersection(look.hits)
            assert look.asks or not seen, (seed, day, look.hits)
        bench.drive(look, "1001" if has_one_name else f"{day}")
        milled.update(new)
    return held


def _overlap(one: Block, other: Block) -> bool:
    """Melde, ob sie sich im Weg stünden, samt dem Fräser dazwischen."""
    return all(
        here[0] - 8.0 < there[1] and there[0] < here[1] + 8.0
        for here, there in ((one.x, other.x), (one.y, other.y))
    )


@pytest.mark.parametrize("seeds", [range(n, n + 50) for n in range(0, 200, 50)], ids=str)
def test_who_looks_at_the_whole_region_forgets_nothing_that_is_there(
    tmp_path: Path, seeds: range
) -> None:
    """# SAFETY: Ein Programm fräst eine ganze Reihe, und nur das mittlere Teil kommt weg. Der
    Dialog nannte die Mitte der Reihe, und dort stand nichts. Vergessen war danach die ganze."""
    assert sum(_a_week_with_rows(tmp_path, seed) for seed in seeds) > 10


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
    here, there = (part["region"] for part in _parts(check))
    assert here["x"] == there["x"]
    assert there["y"]["max_mm"] == here["y"]["max_mm"] + 150.0
    # Weiter als bis ans Ende der Achse muss niemand nachsehen.
    assert here["y"]["min_mm"] == 0.0 < there["y"]["min_mm"]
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
    regions = [(part["region"]["x"], part["may_be_own"]) for part in _parts(shop.check())]
    assert regions == [
        ({"min_mm": 150.0, "max_mm": 290.0}, True),
        ({"min_mm": 0.0, "max_mm": 130.0}, False),
    ]


def test_he_looks_from_the_cuts_to_the_zero_point_and_a_bit_beyond() -> None:
    """Auch dort, wo nur ein Messerkopf über den Rand lief, und bis zur Ecke, an der genullt ist."""
    cut, edge = Area((100.0, 140.0), (50.0, 60.0)), Area((90.0, 180.0), (40.0, 75.0), is_edge=True)
    part = WorkPlace(1, (80.0, 30.0, 0.0, 0.0), (cut, edge))
    assert part.region == Area((30.0, 230.0), (-20.0, 125.0))
    assert replace(part, reaches_zero=False).region == Area((40.0, 230.0), (-10.0, 125.0))
    assert replace(part, areas=()).region == Area((30.0, 130.0), (-20.0, 80.0))


def test_a_row_is_looked_at_from_one_end_to_the_other(bench: Bench) -> None:
    """# SAFETY: Drei Teile von einem Nullpunkt aus. Das mittlere ist fertig, und dort liegt jetzt
    ein flaches. Der Dialog nannte nur die Mitte der Reihe. Dort war das frühere wirklich weg, und
    wer den Haken wegnahm, den fragte nach dem linken niemand mehr: 35 mm tief hinein."""
    bench.blocks = {
        f"{n}": Block((60.0 + n * 100.0, 120.0 + n * 100.0), (60.0, 110.0), -90.0) for n in range(3)
    }
    row = "".join(_around(n * 100.0, 60.0) for n in range(3))
    bench.run(f"G43\nG53 G0 Z0\n{row}{PARKS}", HIGH, *bench.blocks, name="row.ngc")
    bench.blocks["1"] = Block((160.0, 220.0), (60.0, 110.0), -130.0)
    new = _set_up(bench, Offsets(2, origin=(160.0, 60.0, -130.0)), bench.blocks["1"])
    bench.axes = (0.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, new, "1")
    assert look.asks and look.hits == {"0": pytest.approx(35.0)}
    (named,) = look.other_parts
    assert named.may_be_own
    for left_over in ("0", "2"):
        assert _still_has_one(named, [bench.blocks[left_over]])


@pytest.mark.parametrize(("width_mm", "gap_mm"), [(30.0, 10.0), (35.0, 10.0), (25.0, 20.0)])
def test_what_stands_right_beside_is_looked_at_as_well(
    bench: Bench, width_mm: float, gap_mm: float
) -> None:
    """# SAFETY: Zwei Teile in einem Zug geplant. Das rechte bekommt noch ein Programm, und was so
    nah daneben liegt, gilt seitdem als weg. Dann kommt das rechte weg. Der Dialog nannte nur dessen
    Platz, und nach dem Knopf fuhr das nächste Programm ohne Frage in das linke."""
    right_mm = 60.0 + width_mm + gap_mm
    bench.blocks = {
        "left": Block((60.0, 60.0 + width_mm), (60.0, 110.0), -90.0),
        "right": Block((right_mm, right_mm + 120.0), (60.0, 110.0), -90.0),
    }
    end_mm = width_mm + gap_mm + 125.0
    face = f"G0 X-5 Y10\nG0 Z5\nG1 Z-0.5 F600\nG1 X{end_mm}\nG1 Y40\nG1 X-5\nG0 Z5\n"
    bench.run(f"G43\nG53 G0 Z0\n{face}{PARKS}", HIGH, "left", "right", name="face.ngc")
    zero = _set_up(bench, Offsets(2, origin=(right_mm, 60.0, -90.0)), bench.blocks["right"])
    bench.run(f"G43\nG53 G0 Z0\n{_around(0.0, 120.0)}{PARKS}", zero, "right", name="right.ngc")
    del bench.blocks["right"]
    bench.blocks["new"] = Block((420.0, 480.0), (60.0, 110.0), -130.0)
    new = _set_up(bench, Offsets(3, origin=(420.0, 60.0, -130.0)), bench.blocks["new"])
    bench.axes = (0.0, 80.0, 0.0)
    look = bench.look(DOWN_FIRST, new, "new")
    assert look.asks and look.hits == {"left": pytest.approx(35.0)}
    # Ohne den Bereich wüsste er davon nichts: Genannt ist nur das rechte Teil.
    assert _named(look) == [("right.ngc", "g55")]
    assert _still_has_one(look.other_parts[0], [bench.blocks["left"]])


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
