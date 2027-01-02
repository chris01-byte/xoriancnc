"""Kommandos vom API-Vertrag bis an den Maschinenprozess, und Ereignisse zurück."""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from api.schemas import ApiSchemaValidator, SchemaValidationError
from config.profile import MachineProfile, load_profile
from core.commands import MachineCommandService
from core.machine.control import Answer, ControlUnavailableError
from core.machine_notes import LengthReference
from core.run_copy import RunCopy
from core.state_machine import COMMAND_RULES, PROBE_ACTIONS, STOPPING_ACTIONS, Activity
from core.zero_history import Cause
from core.zero_points import Known, ZeroPoints, numbers_of
from core.zero_questions import leftovers
from tests import mesa_profiles
from tests.fakes import (
    FakeMachineControl,
    command_service,
    execute,
    let_him_know,
    process_event,
    start_params,
    start_program,
    stored_programs,
    validate_event,
    validate_snapshot,
)

JOG = {"axis": "x", "direction": "plus", "velocity_mm_min": 500.0}
STEP = {**JOG, "distance_mm": 10.0}


@pytest.fixture
def profile(repository_root: Path) -> MachineProfile:
    """Das Simulatorprofil liefert die Grenzen für Jogs."""
    return load_profile(repository_root / "profiles" / "sim.toml")


# ---- Referenzfahrt -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("params", "pressed", "refused_for"),
    [
        ({"axis": "all"}, (), None),
        ({"axis": "x"}, ("z",), None),
        ({"axis": "all"}, ("z",), "Z"),
        ({"axis": "z"}, ("z",), "Z"),
        ({"axis": "all", "on_switch": ["x"]}, ("x", "y"), "Y"),
        ({"axis": "all", "on_switch": ["x", "y"]}, ("x", "y"), None),
        # Wer nicht fährt, zählt nicht.
        ({"axis": "x", "on_switch": ["z"]}, (), None),
    ],
)
def test_an_axis_leaves_a_tripped_home_switch_only_when_confirmed(
    profile: MachineProfile, params: dict[str, object], pressed: tuple[str, ...], refused_for: str
) -> None:
    """# SAFETY: Angekündigt war „Z nach oben“. Der Schalter klemmte, und Z fuhr nach unten."""
    control = FakeMachineControl("idle")
    for axis in pressed:
        control.limits[axis]["home"] = True

    response = asyncio.run(execute(command_service(control, profile), "axis.home", params))

    if refused_for is None:
        assert response["status"] == "accepted"
        # Der Maschinenprozess hält jede andere Achse an, deren Schalter erst später auslöst.
        assert control.requests == [("axis.home", {**params, "owner": "ui"})]
    else:
        assert (response["status"], response["reason"]) == ("rejected", "confirmation_required")
        assert f"Achse {refused_for} ist schon ausgelöst" in str(response["message"])
        assert control.requests == []


def test_an_axis_whose_switch_denies_what_somebody_sees_stays_where_she_is(
    profile: MachineProfile,
) -> None:
    """# SAFETY: X steht auf dem Schalter, sein Kabel ist ab. Sie führe weiter in den Anschlag."""
    control = FakeMachineControl("idle")
    control.limits["x"]["home"] = True
    params = {"axis": "all", "on_switch": ["x", "y"]}

    response = asyncio.run(execute(command_service(control, profile), "axis.home", params))

    assert (response["status"], response["reason"]) == ("rejected", "confirmation_required")
    assert "Achse Y soll auf ihrem Referenzschalter stehen, er ist aber nicht" in str(
        response["message"]
    )
    assert control.requests == []


@pytest.mark.parametrize(
    ("params", "accepted"),
    [
        ({"axis": "all"}, False),
        ({"axis": "y"}, False),
        ({"axis": "all", "at_mark": ["x"]}, False),
        ({"axis": "x"}, True),
        ({"axis": "y", "at_mark": ["y"]}, True),
        ({"axis": "all", "at_mark": ["y"]}, True),
    ],
)
def test_an_axis_without_a_home_switch_counts_only_where_somebody_put_her(
    tmp_path: Path, params: dict[str, object], accepted: bool
) -> None:
    """# SAFETY: LinuxCNC hält sie für referenziert, wo immer sie steht. Verfahrweg und Nullpunkte
    lägen um die Strecke bis zu ihrer Marke daneben."""
    profile = _y_is_referenced_by_hand(tmp_path)
    control = FakeMachineControl("idle")

    response = asyncio.run(execute(command_service(control, profile), "axis.home", params))

    if accepted:
        assert response["status"] == "accepted"
        # Der Maschinenprozess kennt keine Marke. Er setzt sie sofort.
        assert control.requests == [("axis.home", {"axis": params["axis"], "owner": "ui"})]
    else:
        assert (response["status"], response["reason"]) == ("rejected", "confirmation_required")
        assert "Achse Y referenziert von Hand. Steht sie an ihrer Marke?" in str(
            response["message"]
        )
        assert control.requests == []


_Z_GOES: dict[str, dict[str, object]] = {
    "up first": {},
    "down": {"axes__z__homing__direction": "minus"},
    "with x": {"axes__z__homing__sequence": 1},
    "by hand": {
        "axes__z__homing": {"method": "manual", "at_mm": 0},
        "axes__z__switches__home": None,
    },
}


@pytest.mark.parametrize(
    ("z_goes", "params", "asks"),
    [
        ("up first", {"axis": "x"}, True),
        ("up first", {"axis": "all"}, False),
        ("up first", {"axis": "z"}, False),
        ("down", {"axis": "all"}, True),
        ("down", {"axis": "z"}, True),
        ("with x", {"axis": "all"}, True),
        ("by hand", {"axis": "all", "at_mark": ["z"]}, True),
        # Dabei bewegt sich nichts.
        ("by hand", {"axis": "z", "at_mark": ["z"]}, False),
    ],
)
@pytest.mark.parametrize("name", ["probe", "toolsetter"])
def test_no_axis_homes_into_what_presses_already(
    tmp_path: Path, name: str, z_goes: str, params: dict[str, object], asks: bool
) -> None:
    """# SAFETY: LinuxCNC hält nur an, wo eine Berührung beginnt. Beim ersten Versuch stand X neben
    dem Teil, der zweite schob den Taster 45 mm daran entlang (B-378)."""
    profile = mesa_profiles.load(tmp_path, **_Z_GOES[z_goes])
    control = FakeMachineControl("idle")
    control.tripped = {name}
    control.probing["touching"] = "probe" if name == "probe" else None

    response = asyncio.run(execute(command_service(control, profile), "axis.home", params))

    if not asks:
        assert response["status"] == "accepted"
        return
    assert (response["status"], response["reason"]) == ("rejected", "confirmation_required")
    called = "Der Taster" if name == "probe" else "Der Messtaster"
    way_out = (
        "zuerst Z allein referenzieren, das fährt nach oben"
        if z_goes in {"up first", "with x"}
        else "Z zuerst von Hand nach oben drehen, bis er frei ist"
    )
    assert str(response["message"]).startswith(f"{called} ist ausgelöst.")
    assert way_out in str(response["message"])
    assert control.requests == []
    seen = {**params, "untouched": [name]}
    response = asyncio.run(execute(command_service(control, profile), "axis.home", seen))
    assert response["status"] == "accepted"
    # Der Maschinenprozess weiß davon nichts. Er fährt einfach.
    assert control.requests == [("axis.home", {"axis": params["axis"], "owner": "ui"})]


def test_a_probe_in_the_cupboard_stops_no_homing(profile: MachineProfile) -> None:
    """Ausgesteckt meldet ein Öffner dauernd „ausgelöst“. Und ohne Auskunft fährt nichts."""
    control = FakeMachineControl("idle")
    control.tripped = {"probe"}
    service = command_service(control, profile)
    assert asyncio.run(execute(service, "axis.home", {"axis": "x"}))["status"] == "accepted"
    control.unreadable_fields = {"probing"}
    response = asyncio.run(execute(service, "axis.home", {"axis": "x"}))
    assert (response["status"], response["reason"]) == ("rejected", "internal_error")
    assert len(control.requests) == 1


@pytest.mark.parametrize(
    ("activity", "reason"),
    [("off", None), ("estop", None), ("idle", "wrong_mode"), ("program", "wrong_mode")],
)
def test_an_axis_leaves_her_limit_switch_only_while_the_machine_is_off(
    profile: MachineProfile, activity: Activity, reason: str | None
) -> None:
    """Wo sie steht und wohin sie darf, prüft der Maschinenprozess (``test_operations.py``)."""
    params = {"axis": "x", "direction": "plus"}
    control = FakeMachineControl(activity)

    response = asyncio.run(execute(command_service(control, profile), "axis.leave_limit", params))

    if reason is None:
        assert response["status"] == "accepted"
        assert control.requests == [("axis.leave_limit", {**params, "is_proven": True})]
    else:
        assert (response["status"], response["reason"]) == ("rejected", reason)
        assert control.requests == []


def test_homing_counts_from_the_press_and_not_from_the_check(profile: MachineProfile) -> None:
    """# SAFETY: Hing das Kommando im Service, begann die Referenzfahrt Sekunden nach dem Druck."""
    control = FakeMachineControl("idle")
    service = command_service(control, profile)
    pressed_at = time.monotonic() - 0.3

    asyncio.run(execute(service, "axis.home", {"axis": "z"}, arrived_at=pressed_at))

    assert control.sent_at == [pressed_at]


def test_nothing_homes_while_the_switches_cannot_be_read(profile: MachineProfile) -> None:
    """# SAFETY: „Nicht lesbar“ heißt nicht „frei“."""
    control = FakeMachineControl("idle")
    control.unreadable_fields = {"io"}

    response = asyncio.run(execute(command_service(control, profile), "axis.home", {"axis": "z"}))

    assert (response["status"], response["reason"]) == ("rejected", "internal_error")
    assert "nicht lesen" in str(response["message"])
    assert control.requests == []


# ---- Weitergabe ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("activity", "action", "params", "name", "passed_on"),
    [
        ("estop", "machine.enable", {}, "machine.enable", {}),
        ("idle", "machine.disable", {}, "machine.disable", {}),
        ("idle", "axis.home", {"axis": "all"}, "axis.home", {"axis": "all", "owner": "ui"}),
        ("idle", "jog.start", JOG, "jog.start", {**JOG, "owner": "ui"}),
        ("jogging", "jog.renew", {"axis": "x"}, "jog.renew", {"axis": "x", "owner": "ui"}),
        ("jogging", "jog.stop", {"axis": "x"}, "jog.stop", {"axis": "x"}),
        ("idle", "jog.increment", STEP, "jog.increment", STEP),
        ("idle", "wcs.set_active", {"wcs": "g55"}, "wcs.set_active", {"wcs": "g55"}),
        (
            "idle",
            "wcs.zero_axis",
            {"axis": "z", "wcs": "g54"},
            "wcs.zero_axis",
            {"axis": "z", "wcs": "g54", "position_mm": 0.0},
        ),
        (
            "idle",
            "wcs.zero_axis",
            {"axis": "x", "wcs": "g55", "position_mm": -3},
            "wcs.zero_axis",
            {"axis": "x", "wcs": "g55", "position_mm": -3},
        ),
        ("idle", "mdi.execute", {"line": "G0 X20"}, "mdi.execute", {"line": "G0 X20"}),
        (
            "program",
            "override.set",
            {"target": "feed", "value": 90.0},
            "override.set",
            {"target": "feed", "value": 90.0},
        ),
        ("program", "program.pause", {}, "program.pause", {}),
        ("program_paused", "program.resume", {}, "program.resume", {}),
        ("program", "program.stop", {}, "program.stop", {}),
        (
            "idle",
            "program.set_single_block",
            {"enabled": True},
            "program.set_single_block",
            {"enabled": True},
        ),
    ],
)
def test_a_permitted_command_reaches_the_machine_process(
    profile: MachineProfile,
    activity: str,
    action: str,
    params: dict[str, object],
    name: str,
    passed_on: dict[str, object],
) -> None:
    control = FakeMachineControl(activity, program_state="loaded")  # type: ignore[arg-type]

    response = asyncio.run(execute(command_service(control, profile), action, params))

    assert response["status"] == "accepted"
    assert control.requests == [(name, passed_on)]


EXAMPLES: dict[str, dict[str, object]] = {
    "axis.home": {"axis": "x"},
    "axis.leave_limit": {"axis": "x", "direction": "plus"},
    "jog.start": JOG,
    "jog.renew": {"axis": "x"},
    "jog.stop": {"axis": "x"},
    "jog.increment": STEP,
    "wcs.set_active": {"wcs": "g54"},
    "wcs.zero_axis": {"axis": "x", "wcs": "g54"},
    "wcs.take_back": {"change": 1},
    "mdi.execute": {"line": "G0 X20"},
    "override.set": {"target": "feed", "value": 90.0},
    "program.load": {"name": "part.ngc"},
    "program.set_single_block": {"enabled": True},
    "program.forget_parts": {"check_id": "x", "parts": [{"program": None, "wcs": "g54"}]},
    "program.start": {"check_id": "x", "mode": "normal", "confirmed": []},
    "tool_change.confirm": {"event_id": "x", "tool": 1},
    "tool.table.update": {"tools": []},
    "tool.set_in_spindle": {"tool": 0},
    "tool.length_reference.set": {"tool": 0},
    "setup.step": {"axis": "x", "direction": "plus", "distance_mm": 0.1},
    "spindle.try": {"direction": "cw", "rpm": 6000.0},
    "probe.edge": {"axis": "x", "direction": "plus"},
    "probe.corner_outside": {"x_direction": "plus", "y_direction": "plus", "distance_mm": 20.0},
    "probe.corner_inside": {"x_direction": "plus", "y_direction": "plus"},
    "probe.tool_length": {"tool": 1},
    "probe.calibrate_tip": {"diameter_mm": 30.0},
    "probe.calibrate_toolsetter": {"tool": 1},
    "probe.apply": {"result_id": "x", "wcs": "g54"},
}
NEEDS_THE_MACHINE = sorted(
    set(COMMAND_RULES)
    - STOPPING_ACTIONS
    - {
        *("machine.enable", "axis.leave_limit", "program.load", "tool.table.update"),
        "setup.leave",
    }
)


@pytest.mark.parametrize("action", NEEDS_THE_MACHINE)
def test_a_forbidden_command_is_refused_before_it_is_sent(
    profile: MachineProfile, action: str
) -> None:
    control = FakeMachineControl("off", homed=False)

    response = asyncio.run(execute(command_service(control, profile), action, EXAMPLES.get(action)))

    assert response["reason"] == "not_enabled"
    assert control.requests == []


# Diese vier prüft test_tool_table.py. Die letzten beiden erreichen den Maschinenprozess nie, ebenso
# wenig wie program.check.
OF_TOOLS = {
    "tool_change.confirm",
    "tool.table.update",
    "tool.length_reference.set",
    "tool.length_from_position",
}
OF_THE_SERVICE = {"position.measure_from_here", "program.check", "program.forget_parts"}
# Und diese test_probe_commands.py. Sie brauchen ein Werkzeug in der Spindel.
OF_PROBING = {*PROBE_ACTIONS}


@pytest.mark.parametrize(
    "action", sorted(set(COMMAND_RULES) - OF_TOOLS - OF_THE_SERVICE - OF_PROBING)
)
def test_a_refusal_of_the_machine_process_reaches_the_operator(
    profile: MachineProfile, tmp_path: Path, action: str
) -> None:
    """Er kennt den Zustand genauer als die Vorprüfung. Sein Wort gilt, samt Begründung (B-27)."""
    activity = {
        "jog.renew": "jogging",
        "program.pause": "program",
        "program.resume": "program_paused",
        "axis.leave_limit": "off",
        "setup.step": "setup",
    }.get(action, "idle")
    control = FakeMachineControl()
    service = command_service(control, profile, stored_programs(tmp_path, "part.ngc"))
    asyncio.run(execute(service, "program.load", {"name": "part.ngc"}))
    params = EXAMPLES.get(action)
    if action == "program.start":
        params = start_params(asyncio.run(execute(service, "program.check")))
    # Eine Änderung, die sich zurücknehmen lässt, gibt es auch.
    control.basis()
    control.zero_history.begins(Cause("button"))
    control.origin["x"] = 11.0
    control.basis()
    control.activity = activity  # type: ignore[assignment]
    refusal = Answer("not_executed", "LinuxCNC meldet: Probe")
    control.answers[action] = refusal

    response = asyncio.run(execute(service, action, params))

    assert (response["reason"], response["message"]) == ("not_executed", "LinuxCNC meldet: Probe")


def test_a_reason_without_text_gets_the_usual_one(profile: MachineProfile) -> None:
    control = FakeMachineControl()
    control.answers["mdi.execute"] = Answer("busy")

    response = asyncio.run(
        execute(command_service(control, profile), "mdi.execute", {"line": "G0 X1"})
    )

    assert (response["reason"], response["message"]) == ("busy", "Die Maschine ist beschäftigt.")


@pytest.mark.parametrize("action", sorted(STOPPING_ACTIONS))
def test_stopping_asks_for_no_state(profile: MachineProfile, action: str) -> None:
    """# SAFETY: Gerade wenn die Anzeige nicht mehr stimmt, will jemand anhalten (B-13)."""
    control = FakeMachineControl("program")
    control.unreadable = True

    response = asyncio.run(execute(command_service(control, profile), action, EXAMPLES.get(action)))

    assert response["status"] == "accepted"
    assert len(control.requests) == 1


@pytest.mark.parametrize("action", ["program.stop", "machine.disable", "mdi.execute"])
def test_a_command_to_a_failed_control_is_never_accepted(
    profile: MachineProfile, action: str
) -> None:
    """# SAFETY: Der Bediener muss erfahren, dass nichts ankam, und warum (B-09)."""
    control = FakeMachineControl()
    control.fail("milltask hat sich beendet.")

    response = asyncio.run(execute(command_service(control, profile), action, EXAMPLES.get(action)))

    assert response["reason"] == "control_failed"
    assert str(response["message"]).startswith("milltask hat sich beendet. ")
    assert "Not-Aus" in str(response["message"])


def test_a_failure_while_waiting_for_the_answer_is_no_success(profile: MachineProfile) -> None:
    """# SAFETY: Ob das Kommando noch wirkte, weiß dann niemand."""
    control = FakeMachineControl()
    control.answers["mdi.execute"] = ControlUnavailableError("Die Steuerung ist ausgefallen.")

    response = asyncio.run(
        execute(command_service(control, profile), "mdi.execute", {"line": "G0 X1"})
    )

    assert response["reason"] == "control_failed"


def test_an_answer_that_never_comes_is_no_success(
    profile: MachineProfile, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("core.commands._ANSWER_TIMEOUT_SECONDS", 0.05)
    control = FakeMachineControl()
    control.silent = {"program.stop"}

    response = asyncio.run(execute(command_service(control, profile), "program.stop"))

    assert response["reason"] == "control_failed"


@pytest.mark.parametrize(
    ("action", "invalid_params"),
    [
        ("machine.enable", {"unexpected": True}),
        ("machine.disable", {"unexpected": True}),
        ("axis.home", {"axis": "bad"}),
        ("jog.start", {**JOG, "velocity_mm_min": 0}),
        ("jog.renew", {}),
        ("jog.stop", {"axis": "bad"}),
        ("jog.increment", {**STEP, "distance_mm": -1}),
        ("wcs.set_active", {"wcs": "g60"}),
        ("wcs.zero_axis", {"axis": "bad", "wcs": "g54", "position_mm": 0.0}),
        ("mdi.execute", {"line": ""}),
        ("override.set", {"target": "rapid", "value": 101}),
        ("program.load", {}),
        ("program.check", {"unexpected": True}),
        ("program.start", {"dry_run": False}),
        ("program.start", {"check_id": "x", "mode": "normal"}),
        ("program.start", {"check_id": "x", "mode": "fast", "confirmed": []}),
        ("program.start", {"check_id": "x", "mode": "normal", "confirmed": ["anything"]}),
        ("program.pause", {"unexpected": True}),
        ("program.resume", {"unexpected": True}),
        ("program.stop", {"unexpected": True}),
        ("program.set_single_block", {"enabled": "yes"}),
    ],
)
def test_invalid_parameters_are_refused_at_the_entrance(
    action: str, invalid_params: dict[str, object]
) -> None:
    command = {"v": 1, "type": "command", "id": "t", "action": action, "params": invalid_params}
    with pytest.raises(SchemaValidationError):
        ApiSchemaValidator().validate_command_request(command)


# ---- Jog -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("jog.start", {**JOG, "velocity_mm_min": 3001.0}),
        ("jog.increment", {**STEP, "velocity_mm_min": 3001.0}),
        ("jog.increment", STEP),
    ],
)
def test_a_jog_beyond_the_limits_of_the_profile_is_refused(
    profile: MachineProfile, action: str, params: dict[str, object]
) -> None:
    """# SAFETY: 395 + 10 mm liegt hinter dem Ende, 3001 mm/min ist zu schnell."""
    control = FakeMachineControl(x=395.0)

    response = asyncio.run(execute(command_service(control, profile), action, params))

    assert response["reason"] == "limit_violation"
    assert control.requests == []


@pytest.mark.parametrize(("direction", "x"), [("plus", 400.0), ("minus", 0.0)])
def test_at_the_end_of_travel_only_the_way_back_is_open(
    profile: MachineProfile, direction: str, x: float
) -> None:
    """# SAFETY"""
    outward = {**JOG, "direction": direction}
    inward = {**JOG, "direction": "minus" if direction == "plus" else "plus"}
    control = FakeMachineControl(x=x)
    service = command_service(control, profile)

    assert asyncio.run(execute(service, "jog.start", outward))["reason"] == "limit_violation"
    assert asyncio.run(execute(service, "jog.start", inward))["status"] == "accepted"


def test_a_step_right_to_the_end_of_travel_does_not_fail_by_rounding(
    profile: MachineProfile,
) -> None:
    """399,7 und 0,1 dreimal ergeben als Gleitkommazahl etwas mehr als 400."""
    control = FakeMachineControl(x=399.7 + 0.1 + 0.1)
    assert control.positions["x"] + 0.1 > 400.0

    response = asyncio.run(
        execute(command_service(control, profile), "jog.increment", {**STEP, "distance_mm": 0.1})
    )

    assert response["status"] == "accepted"


def test_every_connection_owns_its_jogs(profile: MachineProfile) -> None:
    """# SAFETY: Sonst hinge der Totmann am falschen Bediener."""
    control = FakeMachineControl()
    service = command_service(control, profile)

    async def two_clients() -> None:
        await execute(service, "jog.start", JOG, client="a")
        await execute(service, "jog.renew", {"axis": "x"}, client="b")
        await service.client_disconnected("a")

    asyncio.run(two_clients())

    assert control.requests == [
        ("jog.start", {**JOG, "owner": "a"}),
        ("jog.renew", {"axis": "x", "owner": "b"}),
        ("jog.stop", {"owner": "a"}),
    ]


@pytest.mark.parametrize("trouble", ["failed control", "refusal"])
def test_a_lost_connection_never_raises(profile: MachineProfile, trouble: str) -> None:
    """Das Ende einer Verbindung darf den Service nicht stören. Der Totmann hält trotzdem an."""
    control = FakeMachineControl("jogging")
    if trouble == "refusal":
        control.answers["jog.stop"] = Answer("not_executed", "Probe")
    else:
        control.fail()

    asyncio.run(command_service(control, profile).client_disconnected("a"))


# ---- Programm ------------------------------------------------------------------------------------


def test_a_program_from_loading_to_its_end(profile: MachineProfile, tmp_path: Path) -> None:
    control = FakeMachineControl()
    service = command_service(control, profile, stored_programs(tmp_path, "nut.ngc"))

    async def life() -> None:
        assert (await execute(service, "program.load", {"name": "nut.ngc"}))["status"] == "accepted"
        assert _program(service)["total_lines"] == 8
        assert (await start_program(service))["status"] == "accepted"

    asyncio.run(life())
    assert service.drain_events() == []

    control.activity = "idle"
    control.program.update(state="finished", line=7)
    control.events = [
        process_event(
            "program_ended",
            "Programm „nut.ngc“ ist fertig.",
            "info",
            {"program": "nut.ngc", "outcome": "finished", "line": 7},
        )
    ]
    (event,) = service.drain_events()

    validate_event(event)
    assert (event["name"], event["severity"]) == ("program_ended", "info")
    assert event["data"] == {
        "program": "nut.ngc",
        "outcome": "finished",
        "line": 7,
        "total_lines": 8,
    }
    assert _program(service)["progress"] == 1.0
    assert control.names == ["program.load", "program.start"]


def test_a_program_that_does_not_exist_is_never_sent(
    profile: MachineProfile, tmp_path: Path
) -> None:
    """Der Dienst öffnet nie freie Pfade."""
    control = FakeMachineControl()
    service = command_service(control, profile, stored_programs(tmp_path, "andere.ngc"))

    response = asyncio.run(execute(service, "program.load", {"name": "nut.ngc"}))

    assert response["reason"] == "not_found"
    assert control.requests == []


def test_a_refused_program_is_not_shown_as_loaded(profile: MachineProfile, tmp_path: Path) -> None:
    control = FakeMachineControl()
    control.answers["program.load"] = Answer("not_executed", "Probe")
    service = command_service(control, profile, stored_programs(tmp_path, "nut.ngc"))

    response = asyncio.run(execute(service, "program.load", {"name": "nut.ngc"}))

    assert response["reason"] == "not_executed"
    assert _program(service)["state"] == "none"
    assert service.programs.copy is None


def test_a_failure_during_a_program_ends_it_as_well(
    profile: MachineProfile, tmp_path: Path
) -> None:
    """Kam der Maschinenprozess selbst nicht mehr dazu, sagt es der Service (B-28)."""
    control = FakeMachineControl()
    service = command_service(control, profile, stored_programs(tmp_path, "nut.ngc"))
    asyncio.run(execute(service, "program.load", {"name": "nut.ngc"}))
    asyncio.run(start_program(service))
    service.drain_events()

    control.fail()
    events = service.drain_events()

    assert [event["name"] for event in events] == ["program_ended", "control_failed"]
    assert events[0]["data"]["outcome"] == "failed"  # type: ignore[index]
    for event in events:
        validate_event(event)
    assert service.drain_events() == []


def test_a_program_that_ends_with_the_control_is_reported_once(
    profile: MachineProfile, tmp_path: Path
) -> None:
    """Endete der Service im Programmlauf, stand nirgends, dass das Teil nicht fertig ist."""
    control = FakeMachineControl()
    service = command_service(control, profile, stored_programs(tmp_path, "nut.ngc"))
    asyncio.run(execute(service, "program.load", {"name": "nut.ngc"}))
    asyncio.run(start_program(service))
    service.drain_events()

    control.control_state = "failed"  # So sieht der Service auch eine beendete Steuerung.
    (event,) = service.last_events()

    validate_event(event)
    assert (event["name"], event["data"]["outcome"]) == ("program_ended", "failed")  # type: ignore[index]
    assert "Das Teil ist nicht fertig." in str(event["message"])
    assert service.last_events() == []


def test_a_failure_with_an_announced_end_is_not_reported_twice(
    profile: MachineProfile, tmp_path: Path
) -> None:
    control = FakeMachineControl()
    service = command_service(control, profile, stored_programs(tmp_path, "nut.ngc"))
    asyncio.run(execute(service, "program.load", {"name": "nut.ngc"}))
    asyncio.run(start_program(service))
    service.drain_events()

    ended = {"program": "nut.ngc", "outcome": "failed", "line": 3}
    control.events = [process_event("program_ended", "Probe", "error", ended)]
    control.fail()

    names = [event["name"] for event in service.drain_events()]
    assert names == ["program_ended", "control_failed"]


# ---- Ereignisse ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "severity", "expected"),
    [
        ("linuxcnc_message", "info", ("message", "info", "linuxcnc")),
        ("linuxcnc_message", "error", ("message", "error", "linuxcnc")),
        ("notes_omitted", "info", ("message", "info", "service")),
        ("sequence_failed", "error", ("message", "error", "service")),
        ("release_lost", "error", ("message", "error", "service")),
        ("deadman_stop", "warning", ("deadman_stop", "warning", "service")),
        ("control_failed", "error", ("control_failed", "error", "service")),
    ],
)
def test_every_message_of_the_machine_process_reaches_the_clients(
    profile: MachineProfile, name: str, severity: str, expected: tuple[str, str, str]
) -> None:
    control = FakeMachineControl()
    control.events = [process_event(name, "Probe", severity)]

    (event,) = command_service(control, profile).drain_events()

    validate_event(event)
    assert (event["name"], event["severity"], event["sender"]) == expected
    assert event["message"] == "Probe"


def test_a_common_message_of_linuxcnc_is_said_in_german(profile: MachineProfile) -> None:
    """Der Wortlaut bleibt dabei. Eine Meldung des Service gibt es nur auf Deutsch."""
    control = FakeMachineControl()
    text = "joint 0 following error"
    control.events = [process_event("linuxcnc_message", text), process_event("release_lost", text)]

    translated, untouched = command_service(control, profile).drain_events()

    validate_event(translated)
    assert translated["sender"] == "linuxcnc"
    assert "Achse X" in str(translated["message"])
    assert translated["original"] == text
    assert untouched["message"] == text
    assert "original" not in untouched


def test_an_unreadable_status_holds_up_no_message(profile: MachineProfile, tmp_path: Path) -> None:
    control = FakeMachineControl()
    service = command_service(control, profile, stored_programs(tmp_path, "nut.ngc"))
    asyncio.run(execute(service, "program.load", {"name": "nut.ngc"}))
    control.events = [process_event("release_lost", "Probe")]
    control.unreadable = True

    assert [event["message"] for event in service.drain_events()] == ["Probe"]


# ---- Status --------------------------------------------------------------------------------------


@pytest.mark.parametrize("control_state", ["starting", "connected", "failed"])
def test_the_status_is_complete_in_every_state(
    profile: MachineProfile, tmp_path: Path, control_state: str
) -> None:
    control = FakeMachineControl()
    service = command_service(control, profile, stored_programs(tmp_path, "nut.ngc"))
    asyncio.run(execute(service, "program.load", {"name": "nut.ngc"}))
    if control_state == "failed":
        control.fail()
    control.control_state = control_state  # type: ignore[assignment]

    validate_snapshot(service.snapshot())


@pytest.mark.parametrize(
    ("missing", "lost"),
    [("position", ()), ("overrides", ("program",)), ("program", ("program",))],
)
def test_what_the_control_cannot_read_takes_nothing_else_along(
    profile: MachineProfile, missing: str, lost: tuple[str, ...]
) -> None:
    """Eine einzige unlesbare Angabe nahm die ganze Anzeige mit (B-10)."""
    control = FakeMachineControl()
    service = command_service(control, profile)
    complete = service.snapshot()
    control.unreadable_fields = {missing}

    assert set(complete) - set(service.snapshot()) == {missing, *lost}


@pytest.mark.parametrize(
    ("line", "refused_without"),
    [
        ("M4 S900", "reverse"),
        ("G84 X9 Y9 Z-9 R2 F99", "reverse"),
        ("G74 X9 Y9 Z-9 R2 F99", "reverse"),
        ("G33.1 Z-9 K1", "turns"),
        ("G33 Z-9 K1", "turns"),
        ("G95 F0.1", "turns"),
        ("M3 S900", None),
        ("G0 X9 (M4)", None),
        # Eine Zeile kann ein Unterprogramm des geladenen Programms rufen.
        ("M98 P100", "reverse"),
        ("O<gewinde> CALL", "reverse"),
        ("M98 P200", "reverse"),
    ],
)
def test_a_typed_line_the_spindle_cannot_carry_out_is_refused(
    profile: MachineProfile, tmp_path: Path, line: str, refused_without: str | None
) -> None:
    """# SAFETY: LinuxCNC nähme sie an, zeigte „Spindel läuft“ und wartete ohne Ende auf sie."""
    for machine, missing in (
        (profile, ()),
        (mesa_profiles.load(tmp_path), ("turns",)),
        (mesa_profiles.load(tmp_path, spindle__reverse=None), ("turns", "reverse")),
    ):
        control = FakeMachineControl()
        service = command_service(control, machine)
        loaded = b"O100\n(M3)\nm 04 S900\nM99\n"
        service.programs._copy = RunCopy("a.ngc", tmp_path, loaded, tmp_path)
        response = asyncio.run(execute(service, "mdi.execute", {"line": line}))
        if refused_without in missing:
            assert (response["status"], response["reason"]) == ("rejected", "not_available")
            assert "Das Profil nennt dafür keinen" in str(response["message"]) or (
                "einen Drehgeber kennt das Profil nicht" in str(response["message"])
            )
            assert control.requests == []
        else:
            assert response["status"] == "accepted"


@pytest.mark.parametrize(
    ("line", "rpm_word", "is_refused"),
    [
        ("M3", 0.0, True),
        ("M4", 0.0, True),
        ("G0 X9 M3 S0", 900.0, True),
        ("M3", 900.0, False),
        ("M3 S900", 0.0, False),
        # Läuft sie, wartet nach S0 der nächste Vorschub ohne Ende (B-226).
        ("S0", 900.0, True),
        ("G1 X9 F99 S0.0", 900.0, True),
        ("M5 S0", 900.0, False),
        ("S900", 0.0, False),
        ("M5", 0.0, False),
        ("(M3) G0 X9", 0.0, False),
        # Danach gilt die des vorigen Werkzeugs nicht mehr (B-250).
        ("T5 M6 M3 S900", 12000.0, False),
        ("T5 M6", 12000.0, False),
    ],
)
def test_nobody_switches_the_spindle_on_without_a_speed(
    profile: MachineProfile, line: str, rpm_word: float, is_refused: bool
) -> None:
    """# SAFETY: Sie stünde, LinuxCNC zeigte „läuft“, und nach einem Neustart gilt keine (B-197)."""
    control = FakeMachineControl()
    control.rpm_word = rpm_word
    response = asyncio.run(
        execute(command_service(control, profile), "mdi.execute", {"line": line})
    )
    if is_refused:
        assert (response["status"], response["reason"]) == ("rejected", "not_available")
        assert "Ohne Drehzahl bliebe die Spindel stehen" in str(response["message"])
        assert control.requests == []
    else:
        assert response["status"] == "accepted"


@pytest.mark.parametrize(
    ("line", "rpm_word", "words"),
    [
        ("M3 S500", 0.0, "läuft laut Profil mit 6000 bis 24000 U/min"),
        ("S24001", 9000.0, "läuft laut Profil mit 6000 bis 24000 U/min"),
        # Auch wenn sie dabei stehen bleibt: Ein „M3“ allein nähme sie später.
        ("G0 X9 M5 S180000", 9000.0, "läuft laut Profil mit 6000 bis 24000 U/min"),
        ("M3", 500.0, "läuft laut Profil mit 6000 bis 24000 U/min"),
        # Ein Punkt trennt für LinuxCNC keine Tausender.
        ("M3 S12.000", 0.0, "S12.000 sind für LinuxCNC 12 U/min, nicht 12000."),
        ("T2 M6 M4 S18.5", 0.0, "S18.500 sind für LinuxCNC 18.5 U/min, nicht 18500."),
        ("s 2 4", 9000.0, "S24.000 sind für LinuxCNC 24 U/min, nicht 24000."),
        ("M3 S30.000", 0.0, "S30.000 sind für LinuxCNC 30 U/min, nicht 30000."),
        # Was herauskommt, weiß nur LinuxCNC.
        ("M3 S[6000*2]", 0.0, "Bitte die Drehzahl als Zahl eingeben"),
        ("S#1", 9000.0, "Bitte die Drehzahl als Zahl eingeben"),
        ("M3 S6000", 0.0, None),
        ("T2 M6 M4 S24000.0", 0.0, None),
        ("M3", 6000.0, None),
        ("M5", 500.0, None),
        ("G0 X[SIN[30]] (S500)", 500.0, None),
    ],
)
def test_nobody_types_a_speed_the_spindle_does_not_have(
    profile: MachineProfile, line: str, rpm_word: float, words: str | None
) -> None:
    """# SAFETY: „S500“ drehte still mit 6000, der kleinsten, und „S180000“ mit 24000. Im Programm
    fragt der Startdialog danach, hier fragte niemand (B-282). „S12.000“ sind zwölf Umdrehungen in
    der Minute, und der Fräser bricht beim ersten Vorschub ab (B-283)."""
    control = FakeMachineControl()
    control.rpm_word = rpm_word
    spindle = replace(profile.spindle, rpm_min=6000.0)

    def answer(**changes: Any) -> dict[str, object]:
        machine = replace(profile, spindle=replace(spindle, **changes))
        service = command_service(control, machine)
        return asyncio.run(execute(service, "mdi.execute", {"line": line}))

    response = answer()
    if words is None:
        assert response["status"] == "accepted"
    else:
        assert (response["status"], response["reason"]) == ("rejected", "not_available")
        # Vorn: Auf dem Schirm sind zuerst nur gut 50 Zeichen zu sehen.
        assert str(response["message"]).find(words) in range(20)
        assert control.requests == []
    # An einem Relais ändert das S nichts. Dort gilt, was an der Spindel eingestellt ist.
    assert answer(output="on_off", reverse=1)["status"] == "accepted"


@pytest.mark.parametrize(
    "line",
    ["T5 M6 M3", "M3 M6 T5 G0 X9", "T5 M06 M03 (S900)", "M61 Q5 M3", "m 061 q5 G43 H5 m 03"],
)
def test_nobody_turns_the_new_tool_as_fast_as_the_old_one(
    profile: MachineProfile, line: str
) -> None:
    """# SAFETY: In derselben Zeile lief sie mit der Drehzahl des vorigen an. Dann nahm der Service
    das S zurück, M3 galt weiter, und ein S allein setzte sie wieder in Gang (B-250). Mit M61
    genannt ist es ebenso ein neues (B-289)."""
    control = FakeMachineControl()
    control.rpm_word = 18000.0
    request = {"line": line}
    response = asyncio.run(execute(command_service(control, profile), "mdi.execute", request))
    assert (response["status"], response["reason"]) == ("rejected", "not_available")
    assert str(response["message"]).startswith("Bitte eine Drehzahl nennen, etwa M3 S12000.")
    assert control.requests == []

    # Ein Relais kennt nur eine Drehzahl.
    relay = replace(profile, spindle=replace(profile.spindle, output="on_off"))
    response = asyncio.run(execute(command_service(control, relay), "mdi.execute", request))
    assert response["status"] == "accepted"


@pytest.mark.parametrize(
    ("line", "loaded", "is_refused"),
    [
        ("O<wechsel> CALL [2] [6000]", "O<wechsel> SUB\nT#1 M6\nS#2 M3\nO<wechsel> ENDSUB", True),
        ("M98 P100", "G0 X9\nM2\nO100\nT5 m 0(bis hier)6\nM99", True),
        # Welche Nummer herauskommt, weiß nur LinuxCNC.
        ("M98 P100", "O100\nM[2*3]\nM99", True),
        # Auch damit steckt danach ein anderes Werkzeug (B-289).
        ("M98 P100", "O100\nM61 Q5\nM3\nM99", True),
        ("M98 P100", "O100\nM60 (M61)\n(M6)\nG0 X6\nM5 ;M6\nM99", False),
        ("T5 M6 S900", "O100\nT5 M6\nM99", False),
    ],
)
def test_no_typed_line_calls_a_tool_change(
    profile: MachineProfile, tmp_path: Path, line: str, loaded: str, is_refused: bool
) -> None:
    """# SAFETY: Viermal sah der Service erst danach nach, welche Drehzahl galt. Einmal lief der
    große Fräser so schnell wie der kleine, einmal fuhr das nächste G1 mit stehender Spindel, und
    niemand sagte etwas (B-268)."""
    control = FakeMachineControl()
    control.rpm_word = 18000.0

    def answer(machine: MachineProfile) -> dict[str, object]:
        service = command_service(control, machine)
        service.programs._copy = RunCopy("a.ngc", tmp_path, loaded.encode(), tmp_path)
        return asyncio.run(execute(service, "mdi.execute", {"line": line}))

    response = answer(profile)
    if is_refused:
        assert (response["status"], response["reason"]) == ("rejected", "not_available")
        assert "einzeln eingeben. Oder das Unterprogramm" in str(response["message"])
        assert "in eine eigene Datei schreiben" in str(response["message"])
        assert control.requests == []
    else:
        assert response["status"] == "accepted"
    # Ein Umrichter ohne Drehrichtung hat trotzdem viele Drehzahlen.
    drive = replace(profile.spindle, output="analog", reverse=None)
    status = answer(replace(profile, spindle=drive))["status"]
    assert status == ("rejected" if is_refused else "accepted")
    # Ein Relais kennt nur eine Drehzahl. Dreht es auch links herum, holte M73 das zurück (B-272).
    for reverse in (None, 1):
        relay = replace(profile.spindle, output="on_off", reverse=reverse)
        status = answer(replace(profile, spindle=relay))["status"]
        assert status == ("rejected" if is_refused and reverse is not None else "accepted")


@pytest.mark.parametrize(
    ("loaded", "is_refused"),
    [
        ("O100\nM3 S500\nM99", True),
        ("G0 X9\nM2\nO100\nm 3 s 1(bis hier)2.0 0 0\nM99", True),
        ("O100\nS#1 M3\nM99", True),
        ("O100\nM3 S FIX[9000.5]\nM99", True),
        ("O100\nM3 S 9 000 (S500)\nG0 X[SIN[30]] ;S500\nM5\nM99", False),
        ("O100\nM5\nG38.2 Z-9 F99\n#<s500>=1\nM99", False),
    ],
)
def test_no_typed_line_calls_a_speed_that_nobody_has_checked(
    profile: MachineProfile, tmp_path: Path, loaded: str, is_refused: bool
) -> None:
    """# SAFETY: Auch im Unterprogramm nimmt LinuxCNC still die nächste (B-282). Dort steht sie
    vielleicht im Text, oder sie kommt mit dem Aufruf."""
    control = FakeMachineControl()
    spindle = replace(profile.spindle, rpm_min=6000.0)

    def answer(**changes: Any) -> dict[str, object]:
        service = command_service(control, replace(profile, spindle=replace(spindle, **changes)))
        service.programs._copy = RunCopy("a.ngc", tmp_path, loaded.encode(), tmp_path)
        return asyncio.run(execute(service, "mdi.execute", {"line": "M98 P100"}))

    response = answer()
    if is_refused:
        assert (response["status"], response["reason"]) == ("rejected", "not_available")
        assert "Eine Drehzahl (S) im geladenen Programm ist berechnet" in str(response["message"])
        # Ans Ende der geladenen gehängt, liefe zuerst deren Hauptprogramm (B-285).
        assert "in eine eigene Datei schreiben" in str(response["message"])
        assert control.requests == []
    else:
        assert response["status"] == "accepted"
    assert answer(output="on_off")["status"] == "accepted"


@pytest.mark.parametrize("line", ["M70", "G0 X9 M72", "m073"])
def test_nobody_brings_an_old_state_back_with_a_typed_line(
    profile: MachineProfile, line: str
) -> None:
    """# SAFETY: „M3 S18000“, „M70“, „T5 M6“, „M72“: Die Spindel lief mit dem neuen Werkzeug sofort
    wieder an, mit 18000 U/min und ohne ein M3 (B-261)."""
    control = FakeMachineControl()
    service = command_service(control, profile)
    response = asyncio.run(execute(service, "mdi.execute", {"line": line}))
    assert (response["status"], response["reason"]) == ("rejected", "not_available")
    assert "holen einen früheren Zustand zurück" in str(response["message"])
    assert control.requests == []
    # „M71“ vergisst nur, was gemerkt ist.
    response = asyncio.run(execute(service, "mdi.execute", {"line": "M71"}))
    assert response["status"] == "accepted"


@pytest.mark.parametrize(
    "line", ["M[53] P0", "M#1", "g[33] z-9 k1", "G0 X9 M[2+1]", "M--53 P0", "Mabs[53] P0"]
)
def test_a_typed_code_is_a_number(profile: MachineProfile, line: str) -> None:
    """# SAFETY: Was er bedeutet, rechnet erst LinuxCNC aus. „M[53] P0“ nahm den Achsen die Bremse,
    und keine der Regeln für getippte Zeilen griff (B-215)."""
    control = FakeMachineControl()
    service = command_service(control, profile)
    response = asyncio.run(execute(service, "mdi.execute", {"line": line}))
    assert (response["status"], response["reason"]) == ("rejected", "not_available")
    assert "Bitte jeden G- und M-Befehl als Zahl eingeben" in str(response["message"])
    assert control.requests == []
    # Eine Stelle darf jeder ausrechnen lassen.
    allowed = execute(service, "mdi.execute", {"line": "G0 X[3*9]"})
    assert asyncio.run(allowed)["status"] == "accepted"


def test_a_speed_by_the_distance_is_not_typed(profile: MachineProfile) -> None:
    """# SAFETY: Danach gälte jedes S anders, auch im nächsten Programm (B-214)."""
    control = FakeMachineControl()
    service = command_service(control, profile)
    response = asyncio.run(execute(service, "mdi.execute", {"line": "G96 D9000 S200"}))
    assert (response["status"], response["reason"]) == ("rejected", "not_available")
    assert "Bitte G97 nehmen" in str(response["message"])


def test_the_spindle_is_never_oriented(profile: MachineProfile) -> None:
    """# SAFETY: „M19“ hält sie an, und dabei bleibt es. LinuxCNC zeigt weiter M3, und das nächste
    ``S`` setzt sie wieder in Gang (B-227)."""
    control = FakeMachineControl()
    service = command_service(control, profile)
    response = asyncio.run(execute(service, "mdi.execute", {"line": "M19 R0"}))
    assert (response["status"], response["reason"]) == ("rejected", "not_available")
    assert "M19 dreht die Spindel an eine feste Stelle" in str(response["message"])
    assert control.requests == []


@pytest.mark.parametrize("line", ["M53 P0", "G1 X9 m53p0 F99", "M98 P100", "M+53 P0"])
def test_no_typed_line_takes_the_brake_away(
    profile: MachineProfile, tmp_path: Path, line: str
) -> None:
    """# SAFETY: Es gälte auch noch im nächsten Programm (B-198)."""
    control = FakeMachineControl()
    service = command_service(control, profile)
    service.programs._copy = RunCopy("a.ngc", tmp_path, b"O100\nM53 P0\nM99\n", tmp_path)
    response = asyncio.run(execute(service, "mdi.execute", {"line": line}))
    assert (response["status"], response["reason"]) == ("rejected", "not_available")
    assert "M53 P0 ist gesperrt" in str(response["message"])
    assert control.requests == []


def _y_is_referenced_by_hand(directory: Path) -> MachineProfile:
    changes: dict[str, object] = {
        "axes__y__homing": {"method": "manual", "at_mm": 0},
        "axes__y__switches__home": None,
    }
    return mesa_profiles.load(directory, **changes)


def test_a_height_ends_where_z_is_referenced_by_hand_again(tmp_path: Path) -> None:
    """# SAFETY: Die Marke trifft niemand zweimal genau gleich. Ein halber Millimeter daneben stünde
    danach in jeder gemessenen Länge (B-300)."""
    changes: dict[str, object] = {
        "axes__z__homing": {"method": "manual", "at_mm": 0},
        "axes__z__switches__home": None,
    }
    by_hand, by_switch = mesa_profiles.load(tmp_path, **changes), mesa_profiles.load(tmp_path)
    reference = LengthReference(-60.0, 0, "2026-12-30T10:00:00.000Z")
    for profile, target, is_gone in (
        (by_hand, {"axis": "z", "at_mark": ["z"]}, True),
        (by_hand, {"axis": "all", "at_mark": ["z"]}, True),
        (by_hand, {"axis": "x"}, False),
        (by_switch, {"axis": "all"}, False),
    ):
        control = FakeMachineControl()
        service = command_service(control, profile)
        control.notes.change(length_reference=reference)
        control.answers["axis.home"] = Answer("busy")
        assert asyncio.run(execute(service, "axis.home", target))["status"] == "rejected"
        assert control.notes.now.length_reference == reference, "sie fuhr nicht"
        del control.answers["axis.home"]
        assert asyncio.run(execute(service, "axis.home", target))["status"] == "accepted"
        assert (control.notes.now.length_reference is None) is is_gone
        if is_gone:
            refused = asyncio.run(execute(service, "tool.length_from_position", {}))
            assert "Z wird von Hand referenziert, danach gilt keine mehr." in str(
                refused["message"]
            )


def test_the_status_says_which_axis_is_referenced_by_hand(tmp_path: Path) -> None:
    """Die Oberfläche fragt dann vorher nach der Marke. Gesetzt wird sie nach allen Fahrten."""
    service = command_service(FakeMachineControl(), _y_is_referenced_by_hand(tmp_path))
    axes = service.snapshot()["axes"]
    assert isinstance(axes, dict)
    assert axes["y"]["homing"] == {"method": "manual", "sequence": 2, "direction": None}


def test_the_status_tells_what_the_profile_fixes_for_each_axis(profile: MachineProfile) -> None:
    """Daraus folgen Jog-Geschwindigkeit und Rückfrage vor der Referenzfahrt in der Oberfläche."""
    changed = replace(
        profile,
        axes={
            **profile.axes,
            "y": replace(
                profile.axes["y"],
                travel_max_mm=250.0,
                max_velocity_mm_min=1200.0,
                homing=replace(profile.axes["y"].homing, sequence=2, direction="plus"),
            ),
        },
    )
    axes = command_service(FakeMachineControl(), changed).snapshot()["axes"]

    assert axes == {
        "x": {
            "travel_min_mm": 0.0,
            "travel_max_mm": 400.0,
            "max_velocity_mm_min": 3000.0,
            "homing": {"method": "switch", "sequence": 1, "direction": "minus"},
            "holds_without_power": None,
        },
        "y": {
            "travel_min_mm": 0.0,
            "travel_max_mm": 250.0,
            "max_velocity_mm_min": 1200.0,
            "homing": {"method": "switch", "sequence": 2, "direction": "plus"},
            "holds_without_power": None,
        },
        "z": {
            "travel_min_mm": -120.0,
            "travel_max_mm": 0.0,
            "max_velocity_mm_min": 1500.0,
            "homing": {"method": "switch", "sequence": 0, "direction": "plus"},
            "holds_without_power": None,
        },
    }


def _program(service: MachineCommandService) -> dict[str, object]:
    program = service.snapshot()["program"]
    assert isinstance(program, dict)
    return program


# ---- Verlauf der Nullpunkte (ADR-0030) ----------------------------------------------------------


class Bench:
    """Der Bediener an einer Maschine, deren Nullpunkte sich ändern."""

    def __init__(self, profile: MachineProfile) -> None:
        self.control = FakeMachineControl()
        self.service = command_service(self.control, profile)
        self.looks()

    def run(self, action: str, **params: object) -> dict[str, object]:
        response = asyncio.run(execute(self.service, action, params))
        self.looks()
        return response

    def looks(self) -> ZeroPoints:
        """Der Service sieht alle Zehntelsekunden in Status und Parameterdatei."""
        return self.control.basis().zero

    def zeroes_x(self, at: float) -> None:
        """Danach liegt die Null in X hier, in Maschinenkoordinaten."""
        assert self.run("wcs.zero_axis", axis="x", wcs="g54")["status"] == "accepted"
        self.control.origin["x"] = at
        self.looks()

    @property
    def changes(self) -> list[dict[str, Any]]:
        history = cast(dict[str, Any], self.run("wcs.history.get")["data"])
        ApiSchemaValidator().validate_zero_history(history)
        return cast(list[dict[str, Any]], history["changes"])


@pytest.fixture
def bench(profile: MachineProfile) -> Bench:
    return Bench(profile)


def test_a_distance_is_measured_without_touching_a_zero_point(bench: Bench) -> None:
    """Wer dafür „G92 X0“ in MDI schrieb, hatte danach eine Verschiebung, mit der nichts startet."""

    def measured() -> object:
        status = bench.service.snapshot()
        validate_snapshot(status)
        return cast(dict[str, Any], status["position"])["measured"]

    assert measured() is None
    bench.control.positions.update(x=12.0, y=-3.0, z=-50.0)
    assert bench.run("position.measure_from_here")["status"] == "accepted"
    assert measured() == {"x": 0.0, "y": 0.0, "z": 0.0}
    bench.control.positions.update(x=62.5, z=-51.0)
    # Weder ein anderer Nullpunkt noch eine Werkzeuglänge macht die Strecke länger.
    bench.control.origin["x"], bench.control.tool_length_mm = 40.0, 30.0
    assert measured() == {"x": 50.5, "y": 0.0, "z": -1.0}
    assert bench.control.requests == [], "LinuxCNC erfährt davon nichts"
    # Von hier aus neu.
    bench.run("position.measure_from_here")
    assert measured() == {"x": 0.0, "y": 0.0, "z": 0.0}


def test_after_the_next_homing_a_distance_would_be_wrong(bench: Bench) -> None:
    """# SAFETY: Der Referenzschalter trifft nicht jedes Mal auf dasselbe Hundertstel, und
    ausgeschaltet lässt sich jede Achse von Hand verschieben."""
    bench.run("position.measure_from_here")
    bench.control.homed["y"] = False
    assert cast(dict[str, Any], bench.service.snapshot()["position"])["measured"] is None
    bench.service.drain_events()
    bench.control.homed["y"] = True
    assert cast(dict[str, Any], bench.service.snapshot()["position"])["measured"] is None


def test_the_history_says_who_has_moved_a_zero_point(bench: Bench) -> None:
    bench.zeroes_x(30.0)
    bench.run("mdi.execute", line="G10 L2 P1 X31")
    bench.control.origin["x"] = 31.0
    # Welches System gilt, ist keine Änderung.
    bench.run("wcs.set_active", wcs="g54")
    typed, button = bench.changes
    assert (typed["cause"], button["cause"]) == (
        {"kind": "mdi", "detail": "G10 L2 P1 X31"},
        {"kind": "button", "detail": None},
    )
    assert (button["place"], button["before"]["x"], button["after"]["x"]) == ("g54", 10.0, 30.0)
    assert (typed["can_be_taken_back"], button["can_be_taken_back"]) == (True, False)


def test_an_accident_is_taken_back(bench: Bench) -> None:
    """Aus Versehen X statt Y genullt. Der alte Nullpunkt stand sonst nirgends mehr."""
    bench.zeroes_x(30.0)
    (accident,) = bench.changes
    assert bench.run("wcs.take_back", change=accident["id"])["status"] == "accepted"
    assert bench.control.requests[-1] == (
        "wcs.take_back",
        {"place": "g54", "values": {"x": 10.0, "y": 20.0, "z": -60.0, "rotation_deg": 0.0}},
    )
    assert bench.control.origin["x"] == 10.0
    again, first = bench.changes
    assert again["cause"] == {"kind": "taken_back", "detail": None}
    assert (again["before"]["x"], again["after"]["x"]) == (30.0, 10.0)
    # Auch das lässt sich zurücknehmen, das Versehen dagegen nicht noch einmal.
    assert (again["can_be_taken_back"], first["can_be_taken_back"]) == (True, False)


def test_only_the_last_change_of_a_zero_point_goes_back(bench: Bench) -> None:
    """# SAFETY: Er hat seither neu genullt. Das wäre sonst weg."""
    bench.zeroes_x(30.0)
    bench.zeroes_x(40.0)
    second, first = bench.changes
    before = len(bench.control.requests)
    refused = bench.run("wcs.take_back", change=first["id"])
    assert (refused["status"], refused["reason"]) == ("rejected", "not_available")
    assert str(refused["message"]).startswith("Zurücknehmen geht nur, solange noch gilt")
    refused = bench.run("wcs.take_back", change=999)
    assert (refused["status"], refused["reason"]) == ("rejected", "not_found")
    assert len(bench.control.requests) == before
    # Der Reihe nach geht es.
    for change in (second, first):
        assert bench.run("wcs.take_back", change=change["id"])["status"] == "accepted"
    assert bench.control.origin["x"] == 10.0


def test_with_other_axes_nothing_goes_back(bench: Bench) -> None:
    """# SAFETY: Dieselben Zahlen meinen dann eine andere Stelle an der Maschine."""
    bench.zeroes_x(30.0)
    (change,) = bench.changes
    bench.control.zero_history.recall(bench.control.zero_history.record, has_other_axes=True)
    refused = bench.run("wcs.take_back", change=change["id"])
    assert (refused["status"], refused["reason"]) == ("rejected", "not_available")
    assert str(refused["message"]).startswith("Seit dieser Änderung sind im Profil Achsen geändert")


@pytest.mark.parametrize("begun", [True, False])
def test_a_change_that_could_not_go_back_is_none(bench: Bench, begun: bool) -> None:
    """Was sich danach ändert, war nicht das Zurücknehmen, wenn es gar nicht begann."""
    bench.zeroes_x(30.0)
    (change,) = bench.changes
    bench.control.answers["wcs.take_back"] = Answer("busy", begun=begun)
    assert bench.run("wcs.take_back", change=change["id"])["status"] == "rejected"
    bench.control.origin["x"] = 50.0
    bench.looks()
    kinds = [change["cause"]["kind"] for change in bench.changes]
    assert kinds == (["taken_back", "button"] if begun else ["button"])


def test_what_goes_back_is_no_news_to_him(bench: Bench) -> None:
    """Ein Programm verstellt G54 und wird gestoppt. Nimmt er das zurück, liegt wieder alles, wo er
    es kennt, und der nächste Start fragt nicht."""
    known = Known(bench.looks())
    let_him_know(bench.control.zero_points, known)
    bench.control.zero_history.begins(Cause("program", "part.ngc"))
    bench.control.origin["z"] = -64.0
    bench.looks()
    (change,) = bench.changes
    assert bench.run("wcs.take_back", change=change["id"])["status"] == "accepted"
    now = bench.looks()
    assert bench.control.zero_points.look(now) == known
    assert leftovers(now, known) == ()


def test_the_status_names_the_systems_in_use(bench: Bench) -> None:
    """# SAFETY: Sind es mehrere, fragt die Oberfläche vor jedem Nullen, welches gemeint ist. Wer
    G55 zu wählen vergaß, verstellte sonst G54 (B-176)."""

    def origins() -> dict[str, Any]:
        snapshot = bench.service.snapshot()
        validate_snapshot(snapshot)
        return cast(dict[str, Any], snapshot["origins"])

    zeros = numbers_of(2)
    bench.control.parameters = b"%d\t5.000000\n" % zeros[0]
    bench.control.notes.remember_program("deckel.ngc", ["g54"])
    bench.looks()
    first = origins()
    g54 = {"x": 10.0, "y": 20.0, "z": -60.0, "rotation_deg": 0.0}
    assert first["systems"] == [
        {"wcs": "g54", "zero": g54, "program": "deckel.ngc"},
        {"wcs": "g55", "zero": {**dict.fromkeys(g54, 0.0), "x": 5.0}, "program": None},
    ]
    assert first["history_checksum"] == origins()["history_checksum"]
    bench.zeroes_x(30.0)
    assert origins()["history_checksum"] != first["history_checksum"]
    # Auch ein leeres steht dabei, solange es gilt.
    bench.control.active_wcs, bench.control.origin = "g59.3", dict.fromkeys("xyz", 0.0)
    bench.looks()
    assert [system["wcs"] for system in origins()["systems"]] == ["g54", "g55", "g59.3"]
    bench.control.fail()
    assert origins() == {"history_checksum": None, "systems": []}


def test_the_history_says_when_nothing_can_be_kept(bench: Bench) -> None:
    """Ist der Arbeitsspeicher voll, fehlt vielleicht etwas."""
    bench.control.zero_problem = "Der Arbeitsspeicher ist voll."
    history = bench.run("wcs.history.get")["data"]
    assert isinstance(history, dict) and history["problem"] == "Der Arbeitsspeicher ist voll."
