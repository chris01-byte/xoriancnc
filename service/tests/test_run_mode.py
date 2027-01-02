"""Startprüfung und Start für jede Laufart: normal, Probelauf, „Sicher anfahren“ (ADR-0032).

Was die Maschine daraus macht, prüfen ``test_dry_run.py`` und ``test_dry_run_live.py``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from core.preview.cuts import Cuts
from core.preview.job import (
    Extent,
    PreviewError,
    PreviewJob,
    SidewaysOffset,
    SlantingMove,
    SpindleSpeed,
    Summary,
    Unsupported,
    UsedTool,
    WrongLength,
)
from core.program_check import BRAKE_STAYS_ON, Origin
from core.state_machine import RunMode
from core.tool_data import AbortedChange, ToolData, ToolsInUse
from core.work_place import Area, Leg, Meeting, Point, Program, Whereabouts, WorkPlace
from core.zero_points import SystemUse
from core.zeroed_with import ZeroedWith
from tests.fakes import process_event, start_params, start_program, validate_snapshot
from tests.overwriting import replace_program
from tests.test_program_runner import Shop

INSIDE = (Extent(0.0, 200.0), Extent(0.0, 200.0), Extent(-60.0, 0.0))
FIRST: Point = (130.0, 85.5, -62.0)
IN_G54 = SystemUse(1, 1, is_chosen=False)
DRY: RunMode = "z_locked"
ABOVE: RunMode = "safe_approach"


def _always(at: Point | None = FIRST) -> Callable[[PreviewJob], Whereabouts]:
    """Ein Programm, das seinen ersten Schnitt selbst nennt, gleich wo das Werkzeug steht."""
    return lambda _job: Whereabouts(first_cut=at)


def _from_here(job: PreviewJob) -> Whereabouts:
    """Eines mit ``G91`` am Anfang: 10 mm rechts von hier, 5 mm tiefer."""
    x, y, z = job.start.position_mm
    return Whereabouts(first_cut=(x + 10.0, y, z - 5.0))


@pytest.fixture
def shop(tmp_path: Path) -> Shop:
    shop = Shop(tmp_path)
    shop.previews.summary = Summary(INSIDE)
    shop.previews.whereabouts = _always()
    shop.load()
    return shop


def _check(shop: Shop, mode: RunMode) -> dict[str, object]:
    response = shop.run("program.check", {"mode": mode})
    assert response["status"] == "accepted", response
    check = response["data"]
    assert isinstance(check, dict)
    assert check["mode"] == mode
    return check


def _codes(check: dict[str, object]) -> list[str]:
    return [finding["code"] for finding in check["findings"]]  # type: ignore[index, attr-defined]


def _message(check: dict[str, object]) -> str:
    (finding,) = check["findings"]  # type: ignore[misc]
    return str(finding["message"])  # type: ignore[index]


def _start(shop: Shop, mode: RunMode, *confirmed: str) -> dict[str, object]:
    return asyncio.run(start_program(shop.service, confirmed, mode))


def _ends(shop: Shop, how: str = "finished") -> None:
    shop.service.drain_events()
    shop.control.activity, shop.control.program["state"] = "idle", how
    shop.control.revision += 1
    shop.service.drain_events()


# ---- Wo es beginnt -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "begins_at"),
    [
        ("normal", (100.0, 100.0, -50.0)),
        (DRY, (100.0, 100.0, 0.0)),
        (ABOVE, (130.0, 85.5, 0.0)),
    ],
)
def test_the_check_counts_from_where_the_program_will_begin(
    shop: Shop, mode: RunMode, begins_at: Point
) -> None:
    """# SAFETY: Von woanders gerechnet, stimmten weder der Fahrweg noch die Fragen nach anderen
    Teilen."""
    shop.control.run_interrupted = True
    check = _check(shop, mode)

    job = shop.previews.jobs[-1]
    assert job.start.position_mm == begins_at
    assert check["first_cut"] == {"x_mm": 120.0, "y_mm": 65.5}
    # Die Maschine selbst steht noch, wo sie war.
    assert shop.control.positions == {"x": 100.0, "y": 100.0, "z": -50.0}


@pytest.mark.parametrize(
    ("mode", "begin_at"), [("normal", None), (DRY, None), (ABOVE, {"x": 130.0, "y": 85.5})]
)
def test_the_machine_process_learns_how_and_where(
    shop: Shop, mode: RunMode, begin_at: dict[str, float] | None
) -> None:
    assert _start(shop, mode)["status"] == "accepted"

    name, order = shop.control.requests[-1]
    assert (name, order["mode"], order["begin_at"]) == ("program.start", mode, begin_at)
    assert shop.program["mode"] == mode


def test_the_first_cut_is_told_as_it_stands_in_the_program() -> None:
    """Der Bediener vergleicht die Zahl mit seiner Zeichnung, auch in einem gedrehten System."""
    place = {"x": 10.0, "y": 20.0, "z": -60.0}
    assert Origin("g54", place, 0.0, None).in_the_program(130.0, 85.5) == (120.0, 65.5)
    turned = Origin("g54", place, 90.0, None)
    assert turned.in_the_program(130.0, 85.5) == pytest.approx((65.5, -120.0))


def test_a_start_in_another_way_than_checked_is_refused(shop: Shop) -> None:
    """# SAFETY: Die Prüfung eines Probelaufs fragt nicht nach der Werkzeuglänge. Ein echter Start
    damit führe ohne diese Frage auf volle Tiefe."""
    for checked, wanted in ((DRY, "normal"), ("normal", DRY), (ABOVE, "normal")):
        response = shop.run("program.check", {"mode": checked})
        params = {**start_params(response), "mode": wanted}
        refused = shop.run("program.start", params)
        assert refused["reason"] == "check_outdated", (checked, wanted)
    assert "program.start" not in shop.control.names


# ---- Wann es nicht geht --------------------------------------------------------------------------


def test_a_program_that_counts_from_the_tool_begins_only_where_it_stands(shop: Shop) -> None:
    """# SAFETY: Über dem ersten Schnitt fräste es 10 mm daneben, ganz oben 50 mm zu hoch."""
    shop.previews.whereabouts = _from_here
    assert _codes(_check(shop, "normal")) == []
    for mode, begins in ((DRY, "Ein Probelauf geht hier nicht"), (ABOVE, "„Sicher anfahren“ geht")):
        check = _check(shop, mode)
        assert _codes(check) == ["depends_on_start"]
        assert _message(check).startswith(begins)
        assert _start(shop, mode)["reason"] == "start_blocked"


@pytest.mark.parametrize("mode", [DRY, ABOVE])
@pytest.mark.parametrize(("aside_mm", "is_same"), [(0.5, False), (1e-7, True)])
def test_half_a_millimetre_is_another_place(
    shop: Shop, mode: RunMode, aside_mm: float, is_same: bool
) -> None:
    """Gerechnet ist beides gleich genau. Was nicht nur Rundung ist, kommt vom Anfang."""

    def cuts(job: PreviewJob) -> Whereabouts:
        x, y, z = FIRST
        is_here = job.start.position_mm[2] != 0.0
        return Whereabouts(first_cut=(x + aside_mm if is_here else x, y, z))

    shop.previews.whereabouts = cuts
    assert ("depends_on_start" not in _codes(_check(shop, mode))) is is_same


@pytest.mark.parametrize("mode", [DRY, ABOVE])
def test_every_cut_has_to_be_the_same_one_not_only_the_first(shop: Shop, mode: RunMode) -> None:
    """# SAFETY: „#1=#5420“ merkt sich, wo das Werkzeug beim Start stand, und ein späterer Schnitt
    liegt dort (B-391)."""
    render, here = shop.previews.render, Cuts.of((1.0, 2.0), [1.0, 2.0, -3.0, 9.0, 2.0, -3.0])
    there = Cuts.of((1.0, 2.0), [1.0, 2.0, -3.0, 5.0, 2.0, -3.0])
    for other, is_same in ((here, True), (there, False), (None, False)):

        async def sees(job: PreviewJob, purpose: object, other: Cuts | None = other) -> object:
            is_here = job.start.position_mm[2] != 0.0
            shop.previews.summary = Summary(INSIDE, cuts=here if is_here else other)
            return await render(job, purpose)  # type: ignore[arg-type]

        shop.previews.render = sees  # type: ignore[assignment, method-assign]
        assert ("depends_on_start" not in _codes(_check(shop, mode))) is is_same


@pytest.mark.parametrize(
    ("line", "height_line", "dry", "above"), [(4, 4, False, False), (4, None, True, False)]
)
def test_zeroing_at_the_start_is_a_matter_of_the_axis(
    shop: Shop, line: int, height_line: int | None, dry: bool, above: bool
) -> None:
    """# SAFETY: „G10 L20 Z0“ legte im Probelauf die Null ganz nach oben, und dort bliebe sie. In X
    und Y steht das Werkzeug dabei, wo es auch beim echten Start steht."""
    shop.previews.summary = Summary(
        INSIDE, zero_from_start_line=line, height_from_start_line=height_line
    )
    found = {mode: "depends_on_start" not in _codes(_check(shop, mode)) for mode in (DRY, ABOVE)}

    assert found == {DRY: dry, ABOVE: above}


def test_a_program_that_cuts_nowhere_has_no_place_to_go_to(shop: Shop) -> None:
    shop.previews.whereabouts = _always(None)
    check = _check(shop, ABOVE)
    assert _codes(check) == ["depends_on_start"]
    assert "schneidet nirgends" in _message(check)
    assert check["first_cut"] is None
    # Warmlaufen lässt sich aber auch als Probelauf.
    assert _codes(_check(shop, DRY)) == []


def test_without_a_preview_only_the_dry_run_is_possible(shop: Shop) -> None:
    """Der Interpreter liest es erst im Lauf. Z steht dabei, und X und Y hält LinuxCNC im
    Verfahrweg."""
    shop.previews.error = PreviewError("Zu groß.", reason="preview_limit")
    check = _check(shop, DRY)
    assert _codes(check) == ["preview_failed"]
    assert _message(check) == "Verfahrweg und Werkzeuge sind nicht geprüft. Zu groß."
    assert _start(shop, DRY, "preview_failed")["status"] == "accepted"
    _ends(shop)

    assert _codes(_check(shop, ABOVE)) == ["depends_on_start", "preview_failed"]


def test_a_program_that_only_reads_well_from_one_of_the_places_depends_on_it(shop: Shop) -> None:
    """Etwa ein Bogen, dessen Radius nur von hier aus stimmt."""
    render, calls = shop.previews.render, []

    async def fails_from_here(job: PreviewJob, purpose: object) -> object:
        calls.append(job.start.position_mm)
        if job.start.position_mm[2] != 0.0:
            raise PreviewError("Der Radius passt nicht.", line=3)
        return await render(job, purpose)  # type: ignore[arg-type]

    shop.previews.render = fails_from_here  # type: ignore[assignment, method-assign]
    for mode in (DRY, ABOVE):
        assert "depends_on_start" in _codes(_check(shop, mode))
    assert len(calls) == 4


def test_over_the_first_cut_no_cutter_is_stuck_any_more(shop: Shop) -> None:
    """Der letzte Lauf ist abgebrochen. Wer „Sicher anfahren“ wählt, hat ihn vorher ganz nach oben
    gefahren, und die Frage danach hätte keinen Sinn."""
    shop.control.run_interrupted = True
    shop.previews.summary = Summary(INSIDE, low_start_line_after_a_stop=3)
    assert _codes(_check(shop, "normal")) == ["low_start"]
    assert _codes(_check(shop, ABOVE)) == []
    # Fährt es von dort aus zu tief über etwas, zählt das weiter.
    shop.previews.summary = Summary(INSIDE, low_start_line=3, low_start_line_after_a_stop=3)
    assert _codes(_check(shop, ABOVE)) == ["low_start"]


def test_the_question_names_the_way_out_that_helps(shop: Shop) -> None:
    """Auf dem Weg zum ersten Schnitt hilft „Sicher anfahren“. Später, und wenn es schon gewählt
    ist, hilft nur das Programm. Ohne ersten Schnitt fährt man von Hand."""
    part = WorkPlace(1, (10.0, 20.0, -60.0, 0.0), (Area((0.0, 9.0), (0.0, 9.0)),), -50.0)
    leg = Leg(3, (0.0, 0.0, -9.0), (9.0, 9.0, -9.0))
    by_button, by_hand, in_the_text = "„Sicher anfahren“ wählen", "Dann abbrechen, Z", "mit G53 G0"
    for mode, is_early, at, advice in (
        ("normal", True, FIRST, by_button),
        ("normal", True, None, by_hand),
        ("normal", False, FIRST, in_the_text),
        (ABOVE, True, FIRST, in_the_text),
    ):
        meeting = Meeting(leg, part, 5.0, is_early=is_early)
        shop.previews.whereabouts = lambda _job, at=at, meeting=meeting: Whereabouts(  # type: ignore[misc]
            (part,), (meeting,), at
        )
        text = _message(_check(shop, mode))  # type: ignore[arg-type]
        found = [one for one in (by_button, by_hand, in_the_text) if one in text]
        assert found == [advice], (mode, is_early, at)

    # Auch nach einem Abbruch und wenn der Fräser noch tief steht.
    for interrupted, summary in (
        (True, Summary(INSIDE, low_start_line_after_a_stop=3)),
        (False, Summary(INSIDE, low_start_line=3)),
    ):
        shop.control.run_interrupted, shop.previews.summary = interrupted, summary
        for at, advice in ((FIRST, by_button), (None, by_hand)):
            shop.previews.whereabouts = _always(at)
            assert advice in _message(_check(shop, "normal"))


@pytest.mark.parametrize("zeroes_itself", [False, True])
def test_who_counts_from_here_is_not_sent_in_a_circle(shop: Shop, zeroes_itself: bool) -> None:
    """Der normale Start riet zu „Sicher anfahren“, und dort hieß es „normal starten“ (B-385)."""
    part = WorkPlace(1, (10.0, 20.0, -60.0, 0.0), (Area((0.0, 9.0), (0.0, 9.0)),), -50.0)
    meeting = Meeting(Leg(3, (0.0, 0.0, -9.0), (9.0, 9.0, -9.0)), part, 5.0, is_early=True)
    look = _always() if zeroes_itself else _from_here
    shop.previews.whereabouts = lambda job: replace(look(job), places=(part,), meetings=(meeting,))
    for interrupted, low_line in ((False, None), (True, None), (False, 3)):
        shop.control.run_interrupted = interrupted
        shop.previews.summary = Summary(
            INSIDE,
            low_start_line=low_line,
            low_start_line_after_a_stop=3,
            zero_from_start_line=3 if zeroes_itself else None,
        )
        assert "depends_on_start" in _codes(_check(shop, ABOVE))
        check = _check(shop, "normal")
        (text,) = [
            finding["message"]
            for finding in check["findings"]  # type: ignore[attr-defined]
            if finding["code"] == "low_start"
        ]
        assert "Sicher anfahren" not in text
        assert "von Hand dorthin fahren, wo es beginnen soll" in text


def _at_the_top(line: int, name: str | None = "high.ngc", system: int = 1, **more: bool) -> Meeting:
    """Ein hohes Teil, in das die Spitze selbst ganz oben 20 mm tief hineinreicht."""
    program = None if name is None else Program(name, "1f")
    zero = (10.0 * system, 20.0, -40.0, 0.0)
    part = WorkPlace(system, zero, (Area((0.0, 9.0), (0.0, 9.0)),), -35.0, program=program)
    part = replace(part, is_outlined=more.pop("is_outlined", True))
    leg = Leg(line, (0.0, 0.0, -55.0), (9.0, 9.0, -55.0))
    return Meeting(leg, part, 20.0, is_early=False, is_at_the_top=True, **more)


@pytest.mark.parametrize("mode", ["normal", DRY, ABOVE])
@pytest.mark.parametrize("line", [0, 7])
def test_what_reaches_up_to_the_very_top_is_asked_in_every_mode(
    shop: Shop, mode: RunMode, line: int
) -> None:
    """# SAFETY: Wer „Z ganz nach oben“ liest, glaubt, dort könne nichts im Weg sein. Der Service
    kannte das Teil und seine Höhe und riet trotzdem dazu (B-392)."""
    # Dasselbe Teil ist genullt und gefräst. Ein weiteres ist es damit nicht.
    meetings = (_at_the_top(line), _at_the_top(8, None), _at_the_top(9, None, 2))
    shop.previews.whereabouts = lambda _job: Whereabouts((), meetings, FIRST)
    check = _check(shop, mode)
    (finding,) = [one for one in check["findings"] if one["code"] == "low_start"]  # type: ignore[attr-defined]
    assert (finding["severity"], finding["line"]) == ("confirm", line or None)
    text = finding["message"]
    begins = "Hier fährt" if line else "Auf dem Weg zum ersten Schnitt fährt"
    assert text.startswith(f"{begins} das Werkzeug ganz oben")
    assert "„high.ngc“ gefräst hat (G54)" in text and "20 mm tiefer" in text
    assert "Ebenso an einer weiteren Stelle." in text
    assert "kürzeres Werkzeug" in text and "nach oben" not in text
    assert _start(shop, mode)["reason"] == "confirmation_required"
    assert _start(shop, mode, "low_start")["status"] == "accepted"


@pytest.mark.parametrize(
    ("meeting", "where", "helps"),
    [
        (
            _at_the_top(4, "", is_own=True),
            "ganz oben über das Teil, an dem dieses Programm fräst (G54).",
            # Wegnehmen oder außen herumfahren geht hier nicht.
            "Dann abbrechen und ein kürzeres Werkzeug einsetzen oder das Teil tiefer spannen.",
        ),
        (
            _at_the_top(4, None, 2),
            "ganz oben über eine Stelle, an der zuletzt jemand genullt hat (G55).",
            "Dann abbrechen und das Teil wegnehmen, ein kürzeres Werkzeug einsetzen oder von Hand",
        ),
        (
            # Auch 120 mm daneben hieß es „über eine Stelle“ (B-402).
            _at_the_top(4, None, 2, is_outlined=False),
            "ganz oben vielleicht über das Teil, an dem zuletzt jemand genullt hat (G55).",
            "Dann abbrechen und das Teil wegnehmen, ein kürzeres Werkzeug einsetzen oder von Hand",
        ),
    ],
    ids=["eigenes", "genullt und gefräst", "nur genullt"],
)
def test_it_says_which_part_reaches_up_there(
    shop: Shop, meeting: Meeting, where: str, helps: str
) -> None:
    shop.previews.whereabouts = lambda _job: Whereabouts((), (meeting,), FIRST)
    text = _message(_check(shop, "normal"))
    assert where in text
    assert helps in text
    assert "Ebenso" not in text


@pytest.mark.parametrize(
    ("meetings", "helps"),
    [
        ([_at_the_top(0)], "außen um das höhere Teil herum"),
        # Über das eigene muss es ja. Dann hilft nur ein kürzeres (B-400).
        ([_at_the_top(0, "", is_own=True)], "zuerst ein kürzeres Werkzeug einsetzen"),
        ([_at_the_top(0), _at_the_top(0, "", 2, is_own=True)], "zuerst ein kürzeres Werkzeug"),
    ],
    ids=["anderes", "eigenes", "beide"],
)
def test_nobody_is_sent_over_a_part_that_reaches_up_there(
    shop: Shop, meetings: list[Meeting], helps: str
) -> None:
    """Auch von hier aus gefragt: „Sicher anfahren“ führte mitten hindurch."""
    render = shop.previews.render

    async def sees(job: PreviewJob, purpose: object) -> object:
        met = () if job.start.came_from_mm is None else tuple(meetings)
        shop.previews.whereabouts = lambda _job: Whereabouts((), met, FIRST)
        return await render(job, purpose)  # type: ignore[arg-type]

    shop.previews.render = sees  # type: ignore[assignment, method-assign]
    shop.previews.summary = Summary(INSIDE, low_start_line=3)
    text = _message(_check(shop, "normal"))
    assert helps in text
    assert "Sicher anfahren" not in text


def test_a_way_out_is_calculated_only_for_who_needs_one(shop: Shop) -> None:
    """Es kostet eine zweite Vorschau, und bei einem großen Programm dauert die."""
    for summary, interrupted, previews in (
        (Summary(INSIDE, low_start_line_after_a_stop=3), False, 1),
        (Summary(INSIDE, low_start_line_after_a_stop=3), True, 2),
        (Summary(INSIDE, low_start_line=3), False, 2),
    ):
        shop.previews.summary, shop.control.run_interrupted = summary, interrupted
        shop.previews.jobs.clear()
        _check(shop, "normal")
        assert [job.start.position_mm for job in shop.previews.jobs] == [
            (100.0, 100.0, -50.0),
            (130.0, 85.5, 0.0),
        ][:previews]


@pytest.mark.parametrize("how", ["fails", "ends"])
def test_a_control_that_is_gone_takes_the_right_run_with_it(shop: Shop, how: str) -> None:
    """Nach einem Probelauf hieß es „Das Teil ist nicht fertig“. Gefräst war gar nichts (B-388)."""
    texts = {
        "fails": "wurde durch einen Ausfall beendet.",
        "ends": "endete mit der Steuerung.",
    }
    for mode, subject, part in (
        (DRY, "Der Probelauf von", ""),
        ("normal", "Programm", " Das Teil ist nicht fertig."),
    ):
        assert _start(shop, mode)["status"] == "accepted"  # type: ignore[arg-type]
        shop.service.drain_events()
        shop.control.control_state = "failed"
        if how == "fails":
            shop.control.events.append(process_event("control_failed", "Weg."))
            events = shop.service.drain_events()
        else:
            events = shop.service.last_events()
        ended = [event for event in events if event["name"] == "program_ended"]
        assert [event["message"] for event in ended] == [
            f"{subject} „{shop.program['name']}“ {texts[how]}{part}"
        ]
        shop.control.control_state = "connected"
        _ends(shop, "failed")


# ---- Wonach ein Probelauf fragt ------------------------------------------------------------------


def test_what_only_counts_while_cutting_is_asked_at_the_real_start(shop: Shop) -> None:
    """Sonst bestätigte jemand im Probelauf ein Dutzend Fragen, auf die es dort nicht ankommt, und
    liest sie beim echten Start nicht mehr."""
    fast = SpindleSpeed(99000.0, 7)
    shop.control.tools = ToolsInUse((ToolData(5, 0.0, 6.0), ToolData(6, 40.0, 6.0)))
    shop.control.tool_number, shop.control.run_interrupted = 5, True
    shop.control.aborted_change = AbortedChange((6,), 5)
    shop.control.notes.change(zeroed_with=(ZeroedWith(1, -60.0, 6, 50.0),))
    shop.previews.summary = Summary(
        INSIDE,
        tools=(UsedTool(5, 1), UsedTool(6, 2)),
        systems=(IN_G54,),
        first_tool=5,
        without_length=(UsedTool(5, 1),),
        wrong_lengths=(WrongLength(6, 2, 10.0, 40.0),),
        low_start_line=3,
        low_start_line_after_a_stop=3,
        tapping_cycle_line=4,
        spindle_off_from_start_line=5,
        slanting_move=SlantingMove(6, 2.0),
        slanting_move_in_air=SlantingMove(7, 2.0),
        slowest_speed=fast,
        fastest_speed=fast,
        rounding_line=8,
    )

    assert _codes(_check(shop, DRY)) == []
    real = set(_codes(_check(shop, "normal")))
    assert real >= {
        *("tool_length_zero", "tool_length_mismatch", "tool_length_changed", "low_start"),
        *("tool_change_aborted", "slanting_move", "slanting_move_in_air", "spindle_off"),
        *("spindle_speed_limited", "tapping_cycle", "corners_rounded"),
    }


def test_whether_it_zeroes_here_shows_only_from_here(shop: Shop) -> None:
    """Ein „G92 X0“ mitten im Programm: Steht Y dann noch da, wo es über dem ersten Schnitt begann,
    sähe das aus wie ein Nullen an der Startstelle."""
    render = shop.previews.render

    async def sees(job: PreviewJob, purpose: object) -> object:
        is_above = job.start.position_mm == (*FIRST[:2], 0.0)
        shop.previews.summary = Summary(INSIDE, zero_from_start_line=9 if is_above else None)
        return await render(job, purpose)  # type: ignore[arg-type]

    shop.previews.render = sees  # type: ignore[assignment, method-assign]
    assert _codes(_check(shop, ABOVE)) == []


def test_what_concerns_the_way_of_x_and_y_is_asked_in_a_dry_run_too(shop: Shop) -> None:
    shop.previews.summary = Summary(
        INSIDE, zero_from_start_line=2, sideways_offset=SidewaysOffset(3, 12.0, 0.0)
    )
    assert _codes(_check(shop, DRY)) == ["zero_from_position", "tool_length_mismatch"]
    assert _start(shop, DRY)["reason"] == "confirmation_required"


@pytest.mark.parametrize(
    ("summary", "code"),
    [
        (Summary((Extent(0.0, 900.0, None, 3), *INSIDE[1:])), "travel_exceeded"),
        (Summary(INSIDE, missing_tools=(UsedTool(9, 2),)), "tool_missing"),
        (Summary(INSIDE, unsupported=Unsupported("repeat", 4)), "unsupported_code"),
        (Summary(INSIDE, synchronized_line=5), "spindle_unable"),
    ],
)
def test_what_linuxcnc_would_stop_at_stops_a_dry_run_as_well(
    shop: Shop, summary: Summary, code: str
) -> None:
    shop.previews.summary = summary
    check = _check(shop, DRY)
    assert _codes(check) == [code]
    assert _start(shop, DRY)["reason"] == "start_blocked"


def test_a_thread_in_step_with_the_spindle_would_wait_for_ever(shop: Shop) -> None:
    """Auch an einer Spindel mit Drehgeber: Im Probelauf steht sie."""
    shop.previews.summary = Summary(INSIDE, synchronized_line=5)
    assert "Im Probelauf steht die Spindel" in _message(_check(shop, DRY))
    assert _codes(_check(shop, "normal")) == []


def test_the_brake_stays_on_in_a_dry_run_too(shop: Shop) -> None:
    replace_program(shop.store, "part.ngc", "M53 P0\nG0 X1\nM2\n")
    shop.load()
    assert _message(_check(shop, DRY)) == BRAKE_STAYS_ON


@pytest.mark.parametrize("has_preview", [True, False])
@pytest.mark.parametrize(
    ("in_spindle", "told", "says"),
    [(99, True, "steckt T99, der Taster"), (5, False, "vielleicht noch T99, der Taster")],
)
def test_the_probe_never_rides_along(
    shop: Shop, has_preview: bool, in_spindle: int, told: bool, says: str
) -> None:
    """# SAFETY: Das Programm wechselt zuerst auf den Fräser, im Probelauf aber niemand. X und Y
    führen mit dem Taster so schnell wie sonst, an allem vorbei, was hoch genug ist."""
    shop.control.tools = ToolsInUse((ToolData(5, 50.0, 6.0), ToolData(99, 80.0, 4.0)))
    shop.control.tool_number, shop.control.tool_told = in_spindle, told
    shop.control.notes.change(tool_in_spindle=99, probe_tool=99)
    shop.previews.summary = Summary(INSIDE, tools=(UsedTool(5, 1),))
    if not has_preview:
        shop.previews.error = PreviewError("Zu groß.", reason="preview_limit")
    blocking = [
        finding
        for finding in _check(shop, DRY)["findings"]  # type: ignore[attr-defined]
        if finding["severity"] == "block"
    ]

    assert [finding["code"] for finding in blocking] == ["probe_in_spindle"]
    assert says in blocking[0]["message"]
    assert _start(shop, DRY, "preview_failed")["reason"] == "start_blocked"
    # Beim echten Start ist er da schon gewechselt.
    assert "probe_in_spindle" not in _codes(_check(shop, "normal"))


@pytest.mark.parametrize("has_preview", [True, False])
def test_who_looks_for_a_contact_gets_no_dry_run(shop: Shop, has_preview: bool) -> None:
    """# SAFETY: Mit „G38.3“ endet die Suche auch ohne Berührung, und „G10 L20 Z0“ machte daraus
    einen Nullpunkt. Er blieb danach stehen, und die Spitze fuhr 15 mm in das Teil (B-393)."""
    replace_program(shop.store, "part.ngc", "G21 G90\nG38.3 Z-20 F100\nG10 L20 P1 Z0\nG0 Z5\nM2\n")
    shop.load()
    shop.previews.summary = Summary(INSIDE, probing_line=2)
    if not has_preview:
        shop.previews.error = PreviewError("Zu groß.")
    dry = _check(shop, DRY)
    (finding,) = [one for one in dry["findings"] if one["code"] == "depends_on_start"]  # type: ignore[attr-defined]
    assert (finding["severity"], finding["line"]) == ("block", 2)
    assert "berührt der Taster nichts" in finding["message"]
    assert "probing" not in _codes(dry), "Einmal genügt."
    assert _start(shop, DRY, *_codes(dry))["reason"] == "start_blocked"
    for mode in ("normal", ABOVE):
        codes = _codes(_check(shop, mode))  # type: ignore[arg-type]
        assert ("probing" in codes) is has_preview


@pytest.mark.parametrize("has_preview", [True, False])
@pytest.mark.parametrize(
    ("in_spindle", "told", "says"),
    [(99, True, "steckt T99, der Taster"), (5, False, "vielleicht noch T99, der Taster")],
)
def test_the_probe_does_not_travel_over_the_first_cut_either(
    shop: Shop, has_preview: bool, in_spindle: int, told: bool, says: str
) -> None:
    """# SAFETY: Das Programm verlangt zuerst den Fräser. Mit „Sicher anfahren“ fuhr X davor 255 mm
    mit dem Taster, schneller, als er joggen darf (B-390). Der normale Start fährt da noch nicht."""
    shop.control.tools = ToolsInUse((ToolData(5, 50.0, 6.0), ToolData(99, 80.0, 4.0)))
    shop.control.tool_number, shop.control.tool_told = in_spindle, told
    shop.control.notes.change(tool_in_spindle=99, probe_tool=99)
    shop.previews.summary = Summary(INSIDE, tools=(UsedTool(5, 1),), low_start_line=3)
    if not has_preview:
        shop.previews.error = PreviewError("Zu groß.", reason="preview_limit")
    blocking = [one for one in _check(shop, ABOVE)["findings"] if one["severity"] == "block"]  # type: ignore[attr-defined]
    found = [one for one in blocking if one["code"] == "probe_in_spindle"]
    assert len(found) == 1
    assert says in found[0]["message"] and "„Sicher anfahren“" in found[0]["message"]
    assert _start(shop, ABOVE, "preview_failed", "low_start")["reason"] == "start_blocked"
    # Dann rät der Dialog auch nicht dazu.
    normal = _check(shop, "normal")
    assert "probe_in_spindle" not in _codes(normal)
    assert all("Sicher anfahren" not in one["message"] for one in normal["findings"])  # type: ignore[attr-defined]


@pytest.mark.parametrize("has_preview", [True, False])
def test_the_tool_that_is_in_has_to_be_in_the_table(shop: Shop, has_preview: bool) -> None:
    """Nach dem Lauf nennt die Steuerung es LinuxCNC wieder, und das nimmt nur, was in der Tabelle
    steht (B-394)."""
    shop.control.tools = ToolsInUse((ToolData(6, 40.0, 6.0),))
    shop.control.tool_number = 5
    if not has_preview:
        shop.previews.error = PreviewError("Zu groß.")
    blocking = [one for one in _check(shop, DRY)["findings"] if one["severity"] == "block"]  # type: ignore[attr-defined]
    assert [one["code"] for one in blocking] == ["tool_missing"]
    assert "steckt T5" in blocking[0]["message"]
    for mode in ("normal", ABOVE):
        assert "tool_missing" not in _codes(_check(shop, mode))  # type: ignore[arg-type]
    for number in (0, 6):
        shop.control.tool_number = number
        assert "tool_missing" not in _codes(_check(shop, DRY))


def test_above_the_end_the_text_says_why(shop: Shop) -> None:
    """Ein „G91 G0 Z5“ am Anfang geht von halber Höhe aus, von ganz oben nicht."""
    shop.previews.summary = Summary((*INSIDE[:2], Extent(-60.0, 5.0, 4, 2)))
    for mode, hint in (("normal", False), (DRY, True), (ABOVE, True)):
        text = _message(_check(shop, mode))  # type: ignore[arg-type]
        assert ("steht Z schon am Anfang ganz oben" in text) is hint
    shop.previews.summary = Summary((*INSIDE[:2], Extent(-900.0, 0.0, 4, 2)))
    assert "ganz oben" not in _message(_check(shop, DRY))


def test_nobody_has_to_change_a_tool_in_a_dry_run(shop: Shop) -> None:
    shop.previews.summary = Summary(INSIDE, tool_changes=3)
    assert _check(shop, "normal")["tool_changes"] == 3
    assert _check(shop, DRY)["tool_changes"] == 0
    shop.previews.error = PreviewError("Zu groß.")
    assert _check(shop, DRY)["tool_changes"] is None


# ---- Was sich der Service merkt ------------------------------------------------------------------


def test_after_a_dry_run_everything_is_as_before(shop: Shop) -> None:
    """# SAFETY: Gefräst ist nichts. Merkte er sich das Teil und den Weg daran vorbei, fragte
    niemand mehr danach."""
    place = WorkPlace(1, (10.0, 20.0, -60.0, 0.0), (Area((0.0, 9.0), (0.0, 9.0)),), -50.0)
    passes = Meeting(Leg(3, (0.0, 0.0, -9.0), (9.0, 9.0, -9.0)), place, 5.0)
    shop.previews.whereabouts = lambda _job: Whereabouts((place,), (passes,), FIRST)
    shop.previews.summary = Summary(INSIDE, systems=(IN_G54,))
    shop.service.drain_events()
    before = shop.control.notes.now

    assert _start(shop, DRY)["status"] == "accepted"
    _ends(shop)
    assert shop.control.notes.now == before

    assert _start(shop, "normal", "low_start")["status"] == "accepted"
    assert shop.control.notes.now.last_programs == {"g54": "part.ngc"}
    _ends(shop)
    (known,) = shop.control.notes.now.places.known
    assert known.program == Program.of("part.ngc", shop.store.read("part.ngc").encode())


def test_a_dry_run_shows_nobody_how_deep_it_goes(shop: Shop) -> None:
    """# SAFETY: Er hat die Frage nach dem Nullpunkt bestätigt und nur X und Y gesehen. Der echte
    Start fragt noch einmal, bis ein Programm wirklich damit gelaufen ist."""
    shop.previews.summary = Summary(INSIDE, systems=(IN_G54,))
    assert _start(shop, "normal")["status"] == "accepted"
    _ends(shop)
    shop.control.origin["z"] -= 30.0
    for _ in range(2):
        assert _codes(_check(shop, DRY)) == ["origin_changed"]
        assert _start(shop, DRY, "origin_changed")["status"] == "accepted"
        _ends(shop)
    assert _codes(_check(shop, "normal")) == ["origin_changed"]

    assert _start(shop, "normal", "origin_changed")["status"] == "accepted"
    _ends(shop)
    assert _codes(_check(shop, "normal")) == []


def test_the_screen_learns_of_the_lock_and_of_the_mode(shop: Shop) -> None:
    """„PROBELAUF“ kommt vom Echtzeitteil und nicht daher, dass jemand einen verlangt hat."""
    snapshot = shop.service.snapshot()
    assert (snapshot["z_lock"], shop.program["mode"]) == (None, None)
    _start(shop, DRY)
    assert shop.service.snapshot()["z_lock"] is None
    shop.control.z_lock = {"machine_mm": -0.001, "program_tool": 4}
    snapshot = shop.service.snapshot()

    assert snapshot["z_lock"] == {"machine_mm": -0.001, "program_tool": 4}
    validate_snapshot(snapshot)
    _ends(shop)
    assert (shop.program["state"], shop.program["mode"]) == ("finished", DRY)
    shop.load()
    assert shop.program["mode"] is None


def test_every_mode_shows_its_own_way(shop: Shop) -> None:
    """Die Vorschau im Bild beginnt dort, wo der Lauf beginnt."""
    before = shop.revision
    asyncio.run(shop.service.programs.preview())
    assert _start(shop, ABOVE)["status"] == "accepted"
    assert shop.revision != before
    asyncio.run(shop.service.programs.preview())

    assert shop.previews.jobs[-1].start.position_mm == (130.0, 85.5, 0.0)


def test_replacing_nothing_else_in_the_start_state(shop: Shop) -> None:
    """Werkzeug, Nullpunkte und Korrektur gelten in jeder Laufart dieselben."""
    jobs = []
    for mode in ("normal", DRY, ABOVE):
        _check(shop, mode)  # type: ignore[arg-type]
        jobs.append(shop.previews.jobs[-1])
    first, *others = jobs

    for job in others:
        start = replace(
            job.start,
            position_mm=first.start.position_mm,
            came_from_mm=None,
            is_z_held=False,
        )
        assert replace(job, start=start) == first
    # Woher die Steuerung dorthin fährt und dass Z stehen bleibt, zählt für die Teile am Weg.
    assert [(job.start.came_from_mm, job.start.is_z_held) for job in jobs] == [
        (None, False),
        (None, True),
        ((100.0, 100.0), False),
    ]
