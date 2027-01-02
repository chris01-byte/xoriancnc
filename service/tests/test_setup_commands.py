"""Einrichtbetrieb, Parken, Spindelprobe und Inbetriebnahme aus Sicht des Service (ADR-0041 bis
ADR-0043). Was der Maschinenprozess daraus macht, prüfen ``test_setup_mode.py`` und
``test_parking.py``."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import pytest

from api.schemas import ApiSchemaValidator, SchemaValidationError
from config.inputs import uses_by_input
from config.profile import MachineProfile
from core.commands import MachineCommandService
from core.commissioning.items import PAGES, items_of
from core.commissioning.proof import Correction, Fix, Proof
from core.machine.control import Answer
from core.machine.release_chain import CARD_FAILED, CARD_SILENT
from core.state_machine import Activity
from core.tool_data import AbortedChange
from tests.fakes import (
    FakeMachineControl,
    command_service,
    execute,
    start_program,
    stored_programs,
    validate_snapshot,
)
from tests.mesa_profiles import closed, load, probe, toolsetter

PARKING = {"x_mm": 380, "y_mm": 20, "z_mm": -95, "max_tool_mm": 30}
FEELERS = {"probe": probe(closed(15)), "toolsetter": toolsetter(closed(16))}
"""Die nachgebildete Steuerung meldet immer beide. Im Profil müssen sie dann auch stehen."""


class _Ticks:
    """Eine Uhr, die mit jedem Blick des Service um 0,1 s weitergeht."""

    def __init__(self) -> None:
        self._now = 1000.0

    def monotonic(self) -> float:
        self._now += 0.1
        return self._now


@pytest.fixture(autouse=True)
def _ticks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("core.setup_commands.time", _Ticks())


def _at_a_card(
    directory: Path, *, before: str = "", activity: Activity = "idle", **changes: object
) -> tuple[FakeMachineControl, MachineCommandService, MachineProfile]:
    """Eine Fräse mit Karte. Alles vor dieser Seite ist nachgewiesen, ohne Angabe alles."""
    profile = load(directory, **changes)
    control = FakeMachineControl(activity)
    pages = PAGES[: PAGES.index(before)] if before else PAGES  # type: ignore[arg-type]
    control.notes.change(
        proofs={
            item.id: Proof("2027-01-01T08:00:00.000Z", "AB", "gesehen", item.basis)
            for item in items_of(profile)
            if item.page in pages
        }
    )
    uses = uses_by_input(profile)
    control.terminals = [
        {
            "current": number in uses and uses[number][0].signal.is_normally_closed,
            "uses": [use.name for use in uses.get(number, [])],
            "normally_closed": uses[number][0].signal.is_normally_closed
            if number in uses
            else None,
        }
        for number in range(profile.card.inputs)
    ]
    return control, command_service(control, profile, proven=False), profile


def _run(
    service: MachineCommandService, action: str, client: str = "ui", **params: object
) -> dict[str, Any]:
    return asyncio.run(execute(service, action, params, client))


def _commissioning(service: MachineCommandService) -> Mapping[str, Any]:
    return cast(Mapping[str, Any], service.snapshot()["commissioning"])


# ---- Einrichtbetrieb -----------------------------------------------------------------------------


def test_the_setup_mode_belongs_to_its_connection() -> None:
    """Im Simulator geht er ohne jeden Nachweis, denn dort wird geübt."""
    control = FakeMachineControl(homed=False)
    service = command_service(control)

    assert _run(service, "setup.enter", "kiosk")["status"] == "accepted"
    validate_snapshot(service.snapshot())
    step = {"axis": "x", "direction": "plus", "distance_mm": 0.1}
    assert _run(service, "setup.step", "kiosk", **step)["status"] == "accepted"
    asyncio.run(service.client_disconnected("kiosk"))

    asyncio.run(service.client_disconnected("kiosk"))

    assert control.requests == [
        ("setup.enter", {"owner": "kiosk"}),
        ("setup.step", {**step, "owner": "kiosk"}),
        ("jog.stop", {"owner": "kiosk"}),
        ("setup.leave", {"owner": "kiosk"}),
        # Beim nächsten Mal hatte er ihn nicht mehr eingeschaltet.
        ("jog.stop", {"owner": "kiosk"}),
    ]


def test_a_refused_jog_stop_keeps_no_setup_mode_alive() -> None:
    """# SAFETY: Sonst wartete er fünf Minuten lang auf den nächsten Druck."""
    control = FakeMachineControl(homed=False)
    service = command_service(control)
    _run(service, "setup.enter", "kiosk")
    control.answers["jog.stop"] = Answer("not_executed", "Probe")

    asyncio.run(service.client_disconnected("kiosk"))

    assert control.names == ["setup.enter", "jog.stop", "setup.leave"]


@pytest.mark.parametrize(("x", "homed", "goes"), [(0.5, True, False), (0.5, False, True)])
def test_a_referenced_axis_knows_her_end_also_there(x: float, homed: bool, goes: bool) -> None:
    """Ohne Referenz kennt sie keines. LinuxCNC ließe den Schritt sonst wortlos weg."""
    control = FakeMachineControl("setup", homed=homed, x=x)
    service = command_service(control)

    answer = _run(service, "setup.step", axis="x", direction="minus", distance_mm=1)

    assert answer["status"] == ("accepted" if goes else "rejected")
    if not goes:
        assert answer["reason"] == "limit_violation" and "Verfahrweg" in answer["message"]
        assert control.names == []


# ---- Was an einer Karte erst mit Nachweisen geht -------------------------------------------------


@pytest.mark.parametrize(
    ("action", "params", "activity", "needs"),
    [
        ("machine.enable", {}, "off", "drives"),
        ("axis.leave_limit", {"axis": "x", "direction": "plus"}, "off", "drives"),
        ("setup.enter", {}, "idle", "direction"),
        # Mit einer Referenz fährt sie weit und schnell, also erst nach Seite 7.
        ("axis.home", {"axis": "all"}, "idle", "spindle"),
    ],
)
def test_what_moves_a_mill_needs_its_proofs(
    tmp_path: Path, action: str, params: dict[str, object], activity: Activity, needs: str
) -> None:
    """# SAFETY: Abgelehnt erfährt der Maschinenprozess nichts davon."""
    one_before = PAGES[PAGES.index(needs) - 1]  # type: ignore[arg-type]
    control, service, _ = _at_a_card(tmp_path, before=one_before, activity=activity)
    answer = _run(service, action, **params)
    assert (answer["status"], answer["reason"]) == ("rejected", "not_available")
    assert "„Inbetriebnahme“" in answer["message"]
    assert control.names == []

    control, service, _ = _at_a_card(tmp_path, before=needs, activity=activity)
    assert _run(service, action, **params)["status"] == "accepted"
    assert control.names == [action]


def test_switching_off_never_asks_for_a_proof(tmp_path: Path) -> None:
    """# SAFETY"""
    control, service, _ = _at_a_card(tmp_path, before="card")
    for action in ("machine.disable", "program.stop"):
        assert _run(service, action)["status"] == "accepted"
    assert control.names == ["machine.disable", "program.stop"]


@pytest.mark.parametrize(
    ("before", "is_proven"), [("direction", False), ("homing", False), ("spindle", True)]
)
def test_an_axis_of_unknown_direction_feels_her_way(
    tmp_path: Path, before: str, is_proven: bool
) -> None:
    """# SAFETY: „Weg vom Schalter“ kann dann auch weiter darauf heißen, auch wenn nur die beiden
    Endschalter verwechselt sind (B-405)."""
    control, service, _ = _at_a_card(tmp_path, before=before, activity="off")

    _run(service, "axis.leave_limit", axis="x", direction="plus")

    (request,) = control.requests
    assert request == (
        "axis.leave_limit",
        {"axis": "x", "direction": "plus", "is_proven": is_proven},
    )
    unproven = _commissioning(service)["unproven_axes"]
    assert unproven == ([] if is_proven else ["x", "y", "z"])


@pytest.mark.parametrize("client", ["ui", "kiosk"])
@pytest.mark.parametrize(
    ("action", "params"),
    [("machine.enable", {}), ("axis.leave_limit", {"axis": "x", "direction": "plus"})],
)
def test_nobody_switches_on_while_somebody_reaches_in(
    tmp_path: Path, action: str, params: dict[str, object], client: str
) -> None:
    """# SAFETY: A sollte einen Endschalter betätigen, B schaltete ein und fuhr los. Bei A
    verschwand nur der Auftrag (B-410)."""
    control, service, _ = _at_a_card(tmp_path, before="probes", activity="off", **FEELERS)
    _run(service, "commissioning.begin", page="switches", proof="switch.x.min", by="AB")

    answer = _run(service, action, client, **params)
    assert (answer["reason"], control.names) == ("busy", [])
    assert "Gerade prüft AB die Seite „Schalter“" in answer["message"]
    assert _commissioning(service)["running"] is not None

    _run(service, "commissioning.end")
    # Den angezweifelten Punkt zeigt er neu, und danach geht es wieder.
    assert _run(service, action, client, **params)["reason"] == "not_available"
    _run(service, "commissioning.begin", page="switches", by="AB")
    for current in (False, True):
        cast(Any, control.terminals)[1]["current"] = current
        _look(service)
    # SAFETY: Losgelassen ist der Schalter, aber die Hand ist noch darin (B-435).
    assert _commissioning(service)["running"]["step"] == "done"
    validate_snapshot(service.snapshot())
    assert _run(service, action, client, **params)["reason"] == "busy"
    _run(service, "commissioning.end")
    assert _run(service, action, client, **params)["status"] == "accepted"


def test_a_sleeping_tablet_does_not_unlock_the_machine(tmp_path: Path) -> None:
    """# SAFETY: Danach kann jedes Gerät sagen, dass niemand mehr hineinfasst (B-435)."""
    control, service, _ = _at_a_card(tmp_path, before="probes", activity="off", **FEELERS)
    _run(service, "commissioning.begin", "tablet", page="switches", proof="switch.x.min", by="AB")
    _run(service, "commissioning.end", "tablet")
    _run(service, "commissioning.begin", "tablet", page="switches", by="AB")

    asyncio.run(service.client_disconnected("tablet"))
    _look(service)

    assert _commissioning(service)["running"]["step"] == "abandoned"
    validate_snapshot(service.snapshot())
    answer = _run(service, "machine.enable", "kiosk")
    assert (answer["reason"], control.names) == ("busy", ["jog.stop"])
    assert "ist nicht mehr verbunden" in answer["message"]
    assert _run(service, "commissioning.end", "kiosk")["status"] == "accepted"
    assert _commissioning(service)["running"] is None


def test_the_next_session_knows_who_reaches_in(tmp_path: Path) -> None:
    """# SAFETY: Jeder Neustart der Steuerung beginnt eine neue (B-435)."""
    control, service, profile = _at_a_card(tmp_path, before="probes", activity="off")
    _run(service, "commissioning.begin", page="switches", proof="switch.x.min", by="AB")

    following = command_service(control, profile, proven=False)
    following.setup.go_on_from(service.setup)

    assert _commissioning(following)["running"]["step"] == "done"
    assert _run(following, "machine.enable", "kiosk")["reason"] == "busy"


def test_what_leads_deeper_onto_a_switch_is_refused(tmp_path: Path) -> None:
    """# SAFETY: Dass die Enden von X vertauscht sind, stand schon unter „zu berichtigen“
    (B-447)."""
    control, service, _ = _at_a_card(tmp_path, before="homing", activity="off")
    item = service.setup.proofs._items["stop.x.max"]
    fixes = (
        Fix("axes.x.switches.min.input", 2, 1, "Endschalter X minus: Eingang 2 statt 1."),
        Fix("axes.x.switches.max.input", 1, 2, "Endschalter X plus: Eingang 1 statt 2."),
    )
    control.notes.change(corrections={"stop.x.max": Correction(fixes, item.basis)})

    answer = _run(service, "axis.leave_limit", axis="x", direction="plus")

    assert (answer["reason"], control.names) == ("not_available", [])
    assert "Achse X führe so noch tiefer hinein" in answer["message"]
    assert _run(service, "axis.leave_limit", axis="y", direction="plus")["status"] == "accepted"


def test_nobody_reaches_in_while_it_switches_on(tmp_path: Path) -> None:
    """# SAFETY: Das Einschalten dauert ein paar Sekunden, und so lange steht im Status noch
    „aus“."""
    control, service, _ = _at_a_card(tmp_path, before="probes", activity="off")
    begin = {"page": "switches", "proof": "switch.x.min", "by": "AB"}

    async def scenario() -> tuple[dict[str, Any], dict[str, Any]]:
        control.silent = {"machine.enable"}
        enabling = asyncio.ensure_future(execute(service, "machine.enable"))
        await asyncio.sleep(0)
        meanwhile = await execute(service, "commissioning.begin", begin, "kiosk")
        control.open[0].set_result(Answer())
        await enabling
        return meanwhile, await execute(service, "commissioning.begin", begin, "kiosk")

    meanwhile, later = asyncio.run(scenario())

    assert meanwhile["reason"] == "busy" and "führt gerade noch etwas aus" in meanwhile["message"]
    assert later["status"] == "accepted"


def test_a_page_waits_until_the_last_step_has_ended(tmp_path: Path) -> None:
    """# SAFETY: Die Messuhr stünde nicht still, während sie jemand auf null stellt. Gefragt war
    dafür nach etwas, das der Maschinenprozess gar nicht meldet, und aus einem richtigen Maßstab
    wurde einer, der 6 % falsch ist (B-446)."""
    control, service, _ = _at_a_card(tmp_path, before="direction", activity="setup")
    nowhere = {"x": 0.0, "y": 0.0, "z": 0.0}
    control.setup = {"moving": "x", "moved_mm": nowhere}

    answer = _run(service, "commissioning.begin", page="direction", by="AB")

    assert answer["reason"] == "busy" and _commissioning(service)["running"] is None
    control.setup = {"moving": None, "moved_mm": nowhere}
    answer = _run(service, "commissioning.begin", page="direction", by="AB")
    assert answer["status"] == "accepted"


def test_another_device_neither_answers_nor_ends(tmp_path: Path) -> None:
    """# SAFETY: Seine Antworten zählten als Nachweis unter dem Namen von dem, der begonnen hat
    (B-410)."""
    _, service, _ = _at_a_card(tmp_path, before="switches", activity="off")
    _run(service, "commissioning.begin", page="switches", by="AB")
    others: tuple[tuple[str, dict[str, object]], ...] = (
        ("commissioning.begin", {"page": "switches", "by": "XY"}),
        ("commissioning.answer", {"proof": "switch.x.min", "answer": "inverted"}),
        ("commissioning.skip", {"proof": "fault.x", "by": "XY", "reason": "eilig"}),
        ("commissioning.discard", {"proof": "estop"}),
        ("commissioning.end", {}),
    )

    for action, params in others:
        answer = _run(service, action, "kiosk", **params)
        assert answer["reason"] == "busy" and "Gerade prüft AB" in answer["message"]

    assert _commissioning(service)["running"]["by"] == "AB"
    assert _commissioning(service)["pages"]["estop"] == "done"
    _run(service, "commissioning.end")
    answer = _run(service, "commissioning.begin", "kiosk", page="switches", by="XY")
    assert answer["status"] == "accepted", answer


@pytest.mark.parametrize(
    ("before", "pages"), [("scale", "Maßstab, Referenzfahrt, Spindel"), ("probes", None)]
)
def test_a_program_asks_while_something_is_missing(
    tmp_path: Path, before: str, pages: str | None
) -> None:
    """Gesperrt ist es nicht: Vielleicht will jemand genau damit etwas nachweisen."""
    control, _, profile = _at_a_card(tmp_path, before=before)
    programs = stored_programs(tmp_path, "part.ngc")
    service = command_service(control, profile, programs, proven=False)

    async def scenario() -> tuple[dict[str, Any], dict[str, Any]]:
        await execute(service, "program.load", {"name": "part.ngc"})
        checked = await execute(service, "program.check", {"mode": "normal"})
        found = {one["code"]: one["message"] for one in checked["data"]["findings"]}  # type: ignore[index]
        answer = await start_program(service, [name for name in found if pages is None])
        return found, answer

    found, answer = asyncio.run(scenario())

    assert ("commissioning_open" in found) is (pages is not None)
    if pages is not None:
        assert f"Es fehlt: {pages}." in found["commissioning_open"]
        assert answer["reason"] == "confirmation_required"


# ---- Parken und Spindelprobe ---------------------------------------------------------------------


def test_parking_goes_where_the_profile_says(tmp_path: Path) -> None:
    control, service, _ = _at_a_card(tmp_path, parking=PARKING)

    assert service.snapshot()["parking"] == PARKING
    assert _run(service, "machine.park_and_disable")["status"] == "accepted"

    order = {**PARKING, "down_mm_min": 600.0, "spindle_coasts_s": 2.0}
    assert control.requests == [("machine.park_and_disable", order)]


def test_a_slow_z_is_not_asked_for_more(tmp_path: Path) -> None:
    control, service, _ = _at_a_card(
        tmp_path,
        parking={"z_mm": -50, "max_tool_mm": 0},
        axes__z__max_velocity_mm_min=400,
        axes__z__homing__velocity_mm_min=300,
    )
    _run(service, "machine.park_and_disable")

    ((_, order),) = control.requests
    assert (order["down_mm_min"], order["x_mm"], order["y_mm"]) == (400.0, None, None)


def test_without_a_place_there_is_no_parking(tmp_path: Path) -> None:
    control, service, _ = _at_a_card(tmp_path)

    assert service.snapshot()["parking"] is None
    answer = _run(service, "machine.park_and_disable")
    assert (answer["reason"], control.names) == ("not_available", [])


@pytest.mark.parametrize("why", ["tool", "nobody_said", "aborted"])
def test_the_spindle_is_tried_without_a_tool_only(tmp_path: Path, why: str) -> None:
    """# SAFETY: Jemand sieht ihr dabei aus der Nähe zu."""
    control, service, _ = _at_a_card(tmp_path)
    if why == "tool":
        control.tool_number = 3
    elif why == "nobody_said":
        control.tool_told = False
    else:
        control.aborted_change = AbortedChange((3,), 0)

    answer = _run(service, "spindle.try", direction="cw", rpm=6000)

    assert (answer["reason"], control.names) == ("wrong_tool", [])


def test_the_spindle_is_tried_within_her_limits(tmp_path: Path) -> None:
    control, service, _ = _at_a_card(tmp_path, spindle__rpm_min=3000, spindle__reverse=None)

    for rpm in (2999, 24001):
        answer = _run(service, "spindle.try", direction="cw", rpm=rpm)
        assert answer["reason"] == "limit_violation" and "3000 bis 24000" in answer["message"]
    assert _run(service, "spindle.try", direction="ccw", rpm=6000)["reason"] == "not_available"
    assert control.names == []

    _run(service, "spindle.try", direction="cw", rpm=6000)
    # Zwei Sekunden läuft sie hoch, danach fünf lang.
    order = {"direction": "cw", "rpm": 6000, "seconds": 7.0, "coasts_s": 2.0}
    assert control.requests == [("spindle.try", order)]


def test_a_spindle_behind_a_relay_has_one_speed(tmp_path: Path) -> None:
    """# SAFETY: 1000 verlangt, und sie lief mit 24000 los (B-413)."""
    control, service, _ = _at_a_card(tmp_path, spindle__output="on_off", spindle__rpm_max=18000)
    speeds = {"lowest_rpm": 0.0, "highest_rpm": 18000.0, "is_fixed": True}
    assert _run(service, "commissioning.get")["data"]["spindle"] == speeds

    answer = _run(service, "spindle.try", direction="cw", rpm=1000)
    assert (answer["reason"], control.names) == ("limit_violation", [])
    assert "Sie läuft immer mit 18000 U/min." in answer["message"]
    _run(service, "spindle.try", direction="cw", rpm=speeds["highest_rpm"])

    assert control.requests[0][1]["rpm"] == 18000.0


# ---- Inbetriebnahme über den Vertrag -------------------------------------------------------------


def _look(service: MachineCommandService, times: int = 2) -> None:
    for _ in range(times):
        service.drain_events()


def test_a_page_from_the_first_command_to_the_record(tmp_path: Path) -> None:
    """Jede Antwort und jeder Status hält sich an den Vertrag."""
    control, service, _ = _at_a_card(tmp_path, before="estop", activity="off", **FEELERS)
    _look(service)
    assert _commissioning(service)["next"] == "estop"

    assert _run(service, "commissioning.begin", page="estop", by="AB")["status"] == "accepted"
    _look(service)
    terminals = control.terminals
    assert terminals is not None
    steps = []
    for _ in range(4):
        running = _commissioning(service)["running"]
        steps.append(running["step"])
        validate_snapshot(service.snapshot())
        terminals[0]["current"] = not terminals[0]["current"]
        control.estop_closed = bool(terminals[0]["current"])
        _look(service, 7)

    assert steps == ["trip", "clear", "pull_wire", "reconnect"]
    validate_snapshot(service.snapshot())
    _run(service, "commissioning.end")
    summary = _commissioning(service)
    assert (summary["pages"]["estop"], summary["next"], summary["running"]) == (
        "done",
        "switches",
        None,
    )
    document = _run(service, "commissioning.get")["data"]
    ApiSchemaValidator().validate_commissioning(document)
    (estop,) = [one for one in document["proofs"] if one["id"] == "estop"]
    assert (estop["state"], estop["by"]) == ("proven", "AB")
    assert control.names == [], "An der Maschine ändert all das nichts."
    # Aufgehoben ist es bei den Daten der Maschine, und die nächste Sitzung kennt es.
    assert "estop" in control.notes.now.proofs
    again = command_service(control, load(tmp_path, **FEELERS), proven=False)
    assert _commissioning(again)["pages"]["estop"] == "done"


@pytest.mark.parametrize(("cause", "is_proven"), [(CARD_SILENT, True), (CARD_FAILED, False)])
def test_the_failure_of_the_card_is_a_proof_too(
    tmp_path: Path, cause: str, is_proven: bool
) -> None:
    """# SAFETY: Aber nur, wenn sie nicht mehr antwortet. Löst ihr Watchdog aus, steckt das Kabel,
    und der Takt kam zu spät (B-421)."""
    control, service, _ = _at_a_card(tmp_path, before="card", activity="off")
    _look(service)
    _run(service, "commissioning.begin", page="card", by="AB")

    control.fail(cause)
    _look(service)

    assert ("cable" in control.notes.now.proofs) is is_proven
    assert _commissioning(service)["pages"]["card"] == ("done" if is_proven else "open")


def test_a_page_begins_only_with_a_ready_control(tmp_path: Path) -> None:
    control, service, _ = _at_a_card(tmp_path, before="estop", activity="off")
    control.fail()

    answer = _run(service, "commissioning.begin", page="estop", by="AB")
    assert answer["reason"] == "control_failed"
    assert _run(service, "commissioning.get")["status"] == "accepted"


def test_answers_come_back_through_the_contract(tmp_path: Path) -> None:
    control, service, _ = _at_a_card(tmp_path, before="direction", activity="setup")
    control.setup = {"moving": None, "moved_mm": {"x": 0.0, "y": 0.0, "z": 0.0}}
    _run(service, "commissioning.begin", page="direction", proof="direction.x", by="AB")
    early = _run(service, "commissioning.answer", proof="direction.x", answer="reversed")
    assert early["reason"] == "not_available"

    control.setup = {"moving": None, "moved_mm": {"x": 1.0, "y": 0.0, "z": 0.0}}
    _look(service)
    assert _commissioning(service)["running"]["moved_mm"] == 1.0
    _run(service, "commissioning.answer", proof="direction.x", answer="reversed")

    document = _run(service, "commissioning.get")["data"]
    assert document["corrections"] == [
        {
            "proof": "direction.x",
            "path": "axes.x.drive.reverse",
            "value": True,
            "before": False,
            "text": "Achse X fährt künftig andersherum.",
        }
    ]


def test_the_right_terminal_comes_with_its_number(tmp_path: Path) -> None:
    """Der Vertrag verlangt sie, und gespeichert ist die Berichtigung bei der Maschine."""
    control, service, profile = _at_a_card(tmp_path, before="switches", activity="off", **FEELERS)
    _run(service, "commissioning.begin", page="switches", by="AB")
    for current in (False, True):
        cast(Any, control.terminals)[2]["current"] = current
        _look(service)
    validate_snapshot(service.snapshot())
    assert _commissioning(service)["running"]["other_terminal"] == 2
    answer = {"proof": "switch.x.min", "answer": "this_switch"}

    assert _run(service, "commissioning.answer", **answer, terminal=3)["reason"] == "not_available"
    assert _run(service, "commissioning.answer", **answer, terminal=2)["status"] == "accepted"

    again = command_service(control, profile, proven=False)
    document = _run(again, "commissioning.get")["data"]
    ApiSchemaValidator().validate_commissioning(document)
    assert [fix["value"] for fix in document["corrections"]] == [2]


@pytest.mark.parametrize(
    "params",
    [
        {"answer": "this_switch"},
        {"answer": "inverted", "terminal": 2},
        {"measured_mm": 1, "terminal": 2},
    ],
)
def test_a_terminal_belongs_to_one_answer_only(params: dict[str, object]) -> None:
    command = {
        "v": 1,
        "type": "command",
        "id": "1",
        "action": "commissioning.answer",
        "params": {"proof": "switch.x.min", **params},
    }
    with pytest.raises(SchemaValidationError):
        ApiSchemaValidator().validate_command_request(command)


def test_skipping_and_repeating(tmp_path: Path) -> None:
    control, service, _ = _at_a_card(tmp_path, before="drives", activity="off")
    reason = "Der Draht ist im Motor vergossen."
    skipped = _run(service, "commissioning.skip", proof="wire.4", by="AB", reason=reason)
    assert skipped["status"] == "accepted"
    proof = control.notes.now.proofs["wire.4"]
    assert (proof.is_skipped, proof.result, proof.by) == (True, reason, "AB")

    assert _run(service, "commissioning.discard", proof="switch.x.min")["status"] == "accepted"
    assert _commissioning(service)["pages"]["switches"] == "open"
    assert _run(service, "commissioning.end")["status"] == "accepted"
    refused = _run(service, "commissioning.skip", proof="estop", by="AB", reason="eilig")
    assert refused["reason"] == "not_available"


def test_changed_terminals_ask_again_after_activating(tmp_path: Path) -> None:
    """# SAFETY: Sonst gälte ein Schalter als geprüft, den an dieser Klemme niemand gesehen hat."""
    control, _, _ = _at_a_card(tmp_path, activity="off")
    moved = load(tmp_path, axes__x__switches__min=closed(20))
    other = command_service(control, moved, proven=False)

    assert _run(other, "machine.enable")["reason"] == "not_available"
    assert _commissioning(other)["pages"]["switches"] == "open"
