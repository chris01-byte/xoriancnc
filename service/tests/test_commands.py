"""LinuxCNC-freie Tests für alle M2-Kommando-Routen und Totmann-Regeln."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from api.schemas import ApiSchemaValidator, SchemaValidationError
from config.profile import MachineProfile, load_profile
from core.commands import MachineCommandService, ProgramDefinition, _ProgramRun
from tests import fakes
from tests.fakes import FakeMachineControl, machine_state


@pytest.fixture
def profile(repository_root: Path) -> MachineProfile:
    """Lade das vorgeschriebene Simulatorprofil für Profilgrenzen und Homing-Reihenfolge."""
    return load_profile(repository_root / "profiles" / "sim.toml")


@pytest.mark.parametrize(
    ("action", "params", "state_factory", "expected_operation"),
    [
        ("machine.enable", {}, lambda: machine_state(machine_power_state="estop"), "enable"),
        ("machine.disable", {}, machine_state, "disable"),
        ("axis.home", {"axis": "x"}, lambda: machine_state(homed=False), "home_axis"),
        ("axis.home", {"axis": "all"}, lambda: machine_state(homed=False), "home_all"),
        (
            "jog.start",
            {"axis": "x", "direction": "plus", "velocity_mm_min": 500.0},
            machine_state,
            "jog_start",
        ),
        ("jog.stop", {"axis": "x"}, machine_state, "jog_stop"),
        (
            "jog.increment",
            {"axis": "x", "direction": "plus", "distance_mm": 10.0, "velocity_mm_min": 500.0},
            machine_state,
            "jog_increment",
        ),
        ("wcs.set_active", {"wcs": "g55"}, machine_state, "set_active_wcs"),
        ("wcs.zero_axis", {"axis": "x"}, machine_state, "zero_wcs_axis"),
        ("mdi.execute", {"line": "G0 X20"}, machine_state, "mdi_execute"),
        ("override.set", {"target": "feed", "value": 90.0}, machine_state, "set_override"),
    ],
)
def test_each_command_is_executed_after_acceptance(
    profile: MachineProfile,
    action: str,
    params: dict[str, object],
    state_factory: Callable[[], object],
    expected_operation: str,
) -> None:
    """Jede M2-Aktion ruft nach positiver Zustandsprüfung genau ihren Adapterpfad auf."""
    control = FakeMachineControl(state_factory())  # type: ignore[arg-type]
    response = asyncio.run(_execute_once(profile, control, action, params))

    assert response["status"] == "accepted"
    assert any(call[0] == expected_operation for call in control.calls)
    if action == "axis.home" and params["axis"] == "all":
        assert ("home_all", ("z", "x", "y")) in control.calls


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("axis.home", {"axis": "x"}),
        ("jog.start", {"axis": "x", "direction": "plus", "velocity_mm_min": 500.0}),
        (
            "jog.increment",
            {"axis": "x", "direction": "plus", "distance_mm": 10.0, "velocity_mm_min": 500.0},
        ),
        ("wcs.set_active", {"wcs": "g54"}),
        ("wcs.zero_axis", {"axis": "x"}),
        ("mdi.execute", {"line": "G0 X20"}),
        ("override.set", {"target": "feed", "value": 90.0}),
    ],
)
def test_state_machine_rejects_machine_actions_before_the_adapter(
    profile: MachineProfile,
    action: str,
    params: dict[str, object],
) -> None:
    """Nicht eingeschaltete Maschine erreicht keinen Bewegungs- oder MDI-Adapter."""
    control = FakeMachineControl(machine_state(machine_power_state="off", homed=False))
    response = asyncio.run(_execute_once(profile, control, action, params))

    assert response["status"] == "rejected"
    assert response["reason"] == "not_enabled"
    assert control.calls[0] == ("read_state",)
    action_operations = {
        "axis.home": {"home_axis", "home_all"},
        "jog.start": {"jog_start"},
        "jog.increment": {"jog_increment"},
        "wcs.set_active": {"set_active_wcs"},
        "wcs.zero_axis": {"zero_wcs_axis"},
        "mdi.execute": {"mdi_execute"},
        "override.set": {"set_override"},
    }
    # Service cleanup may issue the independently safe program abort, but the
    # rejected action itself must never reach its low-level adapter operation.
    assert not any(call[0] in action_operations[action] for call in control.calls)


@pytest.mark.parametrize(
    ("action", "params", "failing_operation"),
    [
        ("machine.enable", {}, "enable"),
        ("machine.disable", {}, "disable"),
        ("jog.stop", {"axis": "x"}, "jog_stop"),
    ],
)
def test_safety_actions_report_adapter_failures(
    profile: MachineProfile,
    action: str,
    params: dict[str, object],
    failing_operation: str,
) -> None:
    """Auch die in jedem Zustand erlaubten Sicherheitsaktionen antworten bei Adapterfehlern."""
    control = FakeMachineControl()
    control.failing_operations.add(failing_operation)
    response = asyncio.run(_execute_once(profile, control, action, params))

    assert response["status"] == "rejected"
    assert response["reason"] == "internal_error"


@pytest.mark.parametrize(
    ("action", "invalid_params"),
    [
        ("machine.enable", {"unexpected": True}),
        ("machine.disable", {"unexpected": True}),
        ("axis.home", {"axis": "bad"}),
        ("jog.start", {"axis": "x", "direction": "plus", "velocity_mm_min": 0}),
        ("jog.stop", {"axis": "bad"}),
        (
            "jog.increment",
            {"axis": "x", "direction": "plus", "distance_mm": -1, "velocity_mm_min": 1},
        ),
        ("wcs.set_active", {"wcs": "g60"}),
        ("wcs.zero_axis", {"axis": "bad"}),
        ("mdi.execute", {"line": ""}),
        ("override.set", {"target": "rapid", "value": 101}),
    ],
)
def test_each_command_has_a_schema_rejection(
    action: str, invalid_params: dict[str, object]
) -> None:
    """Jede Kommando-Route weist ungültige Parameter als invalid_params am Eingang ab."""
    command = _command(action, invalid_params)
    with pytest.raises(SchemaValidationError):
        ApiSchemaValidator().validate_command_request(command)


def test_jog_motion_limits_are_checked_before_the_adapter(profile: MachineProfile) -> None:
    """Geschwindigkeit und Zielpunkt außerhalb des Profils werden nicht an LinuxCNC gesendet."""
    control = FakeMachineControl(machine_state(position_x=395.0))
    velocity_response = asyncio.run(
        _execute_once(
            profile,
            control,
            "jog.start",
            {"axis": "x", "direction": "plus", "velocity_mm_min": 3001.0},
        )
    )
    increment_response = asyncio.run(
        _execute_once(
            profile,
            control,
            "jog.increment",
            {"axis": "x", "direction": "plus", "distance_mm": 10.0, "velocity_mm_min": 500.0},
        )
    )

    assert velocity_response["reason"] == "limit_violation"
    assert increment_response["reason"] == "limit_violation"
    assert not any(call[0] in {"jog_start", "jog_increment"} for call in control.calls)


@pytest.mark.parametrize(("direction", "position_x"), [("plus", 400.0), ("minus", 0.0)])
def test_continuous_jog_never_starts_beyond_the_end_of_travel(
    profile: MachineProfile, direction: str, position_x: float
) -> None:
    """# SAFETY: Am Ende des Verfahrwegs geht es nur noch zurück."""
    control = FakeMachineControl(machine_state(position_x=position_x))
    outward = {"axis": "x", "direction": direction, "velocity_mm_min": 500.0}
    inward = {**outward, "direction": "minus" if direction == "plus" else "plus"}

    rejected = asyncio.run(_execute_once(profile, control, "jog.start", outward))
    accepted = asyncio.run(_execute_once(profile, control, "jog.start", inward))

    assert rejected["reason"] == "limit_violation"
    assert accepted["status"] == "accepted"
    assert [call for call in control.calls if call[0] == "jog_start"] == [
        ("jog_start", "x", inward["direction"], 500.0)
    ]


def test_another_client_cannot_take_over_a_running_jog(profile: MachineProfile) -> None:
    """# SAFETY: Sonst hinge der Totmann am falschen Bediener."""
    control = FakeMachineControl()
    asyncio.run(_foreign_jog_start_is_rejected(profile, control))

    assert [call for call in control.calls if call[0] == "jog_start"] == [
        ("jog_start", "x", "plus", 500.0)
    ]


def test_disconnect_stops_the_continuous_jog_of_its_owner(profile: MachineProfile) -> None:
    """Totmann: Ein WebSocket-Abbruch stoppt unverzüglich die vom Client gestartete Achse."""
    control = FakeMachineControl()
    asyncio.run(_disconnect_stops_jog(profile, control))

    assert ("jog_start", "x", "plus", 500.0) in control.calls
    assert ("jog_stop", "x") in control.calls


def test_timeout_stops_a_continuous_jog(profile: MachineProfile) -> None:
    """Totmann: Ohne jog.stop endet kontinuierliches Joggen nach dem konfigurierten Timeout."""
    control = FakeMachineControl()
    asyncio.run(_timeout_stops_jog(profile, control))

    assert ("jog_stop", "x") in control.calls


# Alles, was die Nachbildung einer Maschine kann, und damit alles, was scheitern kann.
_OPERATIONS = sorted(set(re.findall(r'_record\("(\w+)"', Path(fakes.__file__).read_text("utf-8"))))


@pytest.mark.parametrize("broken", [name for name in _OPERATIONS if name != "disable"])
def test_switching_off_comes_first_and_unconditionally(
    profile: MachineProfile, tmp_path: Path, broken: str
) -> None:
    """# SAFETY: Abnahme zu B-13. Was auch scheitert, ausgeschaltet wird sofort, danach folgt
    keine Bewegung mehr. Abbrechen und Ausschalten übernimmt der Maschinenprozess (ADR-0023)."""
    control = FakeMachineControl()
    response, seconds = asyncio.run(_switch_off_with_a_fault(profile, control, tmp_path, broken))

    assert response["status"] == "accepted"
    assert seconds < 0.1
    after = control.calls[control.calls.index(("disable",)) + 1 :]
    assert {call[0] for call in after} <= {"read_state", "program_stop", "jog_stop"}


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("machine.disable", {}),
        ("program.stop", {}),
        ("jog.stop", {"axis": "x"}),
        ("probe.abort", {}),
    ],
)
def test_stopping_works_even_if_the_state_is_unreadable(
    profile: MachineProfile, action: str, params: dict[str, object]
) -> None:
    """# SAFETY: Gerade wenn die Anzeige nicht mehr stimmt, will jemand anhalten."""
    control = FakeMachineControl()
    control.failing_operations = {"read_state"}

    response = asyncio.run(_execute_once(profile, control, action, params))

    assert response["status"] == "accepted"


@pytest.mark.parametrize("cause", ["failure", "disable"])
def test_nothing_of_a_run_survives_its_end(
    profile: MachineProfile, tmp_path: Path, cause: str
) -> None:
    """# SAFETY: Weder gilt das Programm als fertig, noch greift später ein alter Jog ein."""
    control = FakeMachineControl()
    events = asyncio.run(_run_ends_early(profile, control, tmp_path, cause))

    assert [event["name"] for event in events] == (["control_failed"] if cause == "failure" else [])
    assert ("jog_stop", "x") not in control.calls


def test_continuous_jog_blocks_other_motion_commands(profile: MachineProfile) -> None:
    """Ein aktiver kontinuierlicher Jog kann nicht durch MDI-Bewegung überlagert werden."""
    control = FakeMachineControl()
    asyncio.run(_continuous_jog_blocks_mdi(profile, control))

    assert not any(call[0] == "mdi_execute" for call in control.calls)


def test_status_snapshot_marks_service_owned_continuous_jog_as_busy(
    profile: MachineProfile,
) -> None:
    """Die UI erhält auch einen von einem anderen Client überwachten Jog als busy."""
    control = FakeMachineControl()
    asyncio.run(_continuous_jog_is_visible_in_snapshot(profile, control))


def test_program_lifecycle_dispatches_all_program_actions(
    profile: MachineProfile, tmp_path: Path
) -> None:
    """Laden, Einzelsatz, Start, Pause, Fortsetzen und Stopp erreichen den Adapter."""
    control = FakeMachineControl()
    asyncio.run(_program_lifecycle(profile, control, tmp_path))

    assert ("program_load", "nut.ngc", tmp_path / "nut.ngc", 8) in control.calls
    assert ("program_set_single_block", True) in control.calls
    assert ("program_start", True, False, 10.0) in control.calls
    assert ("program_pause",) in control.calls
    assert ("program_resume", True) in control.calls
    assert ("program_stop",) in control.calls


def test_program_load_without_a_resolver_is_not_found(profile: MachineProfile) -> None:
    """Der Command-Kern kennt keinen Dateispeicher und öffnet nie freie Pfade."""
    control = FakeMachineControl()
    response = asyncio.run(_execute_once(profile, control, "program.load", {"name": "nut.ngc"}))

    assert response["status"] == "rejected"
    assert response["reason"] == "not_found"
    assert not any(call[0] == "program_load" for call in control.calls)


def test_program_stop_is_available_in_estop(profile: MachineProfile) -> None:
    """Der sichere Program-Abbruch bleibt auch bei aktivem Not-Aus erreichbar."""
    control = FakeMachineControl(machine_state(machine_power_state="estop", homed=False))
    response = asyncio.run(_execute_once(profile, control, "program.stop", {}))

    assert response["status"] == "accepted"
    assert ("program_stop",) in control.calls


def test_service_shutdown_aborts_a_running_program(profile: MachineProfile, tmp_path: Path) -> None:
    """# SAFETY: Endet der Service, läuft kein Programm unbeaufsichtigt weiter."""
    control = FakeMachineControl()
    asyncio.run(_close_during_a_program_run(profile, control, tmp_path))

    assert ("program_stop",) in control.calls


def test_program_completion_produces_one_lifecycle_event(
    profile: MachineProfile, tmp_path: Path
) -> None:
    """Ein beobachteter Lauf erzeugt beim Ende genau ein program_finished-Ereignis."""
    control = FakeMachineControl()
    events = asyncio.run(_program_completion_events(profile, control, tmp_path))

    assert len(events) == 1
    event = events[0]
    assert event["name"] == "program_finished"
    assert event["requires_ack"] is False
    assert event["data"] == {"program": "nut.ngc", "line": 8, "total_lines": 8}


def test_program_error_suppresses_a_finished_event(profile: MachineProfile, tmp_path: Path) -> None:
    """Ein Laufzeitfehler wird nicht zusätzlich als erfolgreicher Abschluss gemeldet."""
    control = FakeMachineControl()
    asyncio.run(_program_error_suppresses_completion(profile, control, tmp_path))


@pytest.mark.parametrize(
    ("action", "invalid_params"),
    [
        ("program.load", {}),
        ("program.start", {"unexpected": True}),
        ("program.pause", {"unexpected": True}),
        ("program.resume", {"unexpected": True}),
        ("program.stop", {"unexpected": True}),
        ("program.set_single_block", {"enabled": "yes"}),
    ],
)
def test_program_commands_have_a_schema_rejection(
    action: str, invalid_params: dict[str, object]
) -> None:
    """Alle neuen Programmkommandos bleiben an die Schema-Parameter gebunden."""
    with pytest.raises(SchemaValidationError):
        ApiSchemaValidator().validate_command_request(_command(action, invalid_params))


async def _execute_once(
    profile: MachineProfile,
    control: FakeMachineControl,
    action: str,
    params: dict[str, object],
) -> dict[str, object]:
    service = MachineCommandService(control, profile, continuous_jog_timeout_seconds=10.0)
    try:
        return await service.execute(_command(action, params), "client-a")
    finally:
        await service.close()


async def _foreign_jog_start_is_rejected(
    profile: MachineProfile, control: FakeMachineControl
) -> None:
    service = MachineCommandService(control, profile, continuous_jog_timeout_seconds=10.0)
    params = {"axis": "x", "direction": "plus", "velocity_mm_min": 500.0}
    try:
        own = await service.execute(_command("jog.start", params), "client-a")
        foreign = await service.execute(_command("jog.start", params), "client-b")
        assert own["status"] == "accepted"
        assert foreign["reason"] == "busy"
    finally:
        await service.close()


async def _close_during_a_program_run(
    profile: MachineProfile, control: FakeMachineControl, tmp_path: Path
) -> None:
    service = MachineCommandService(control, profile, program_resolver=_program_resolver(tmp_path))
    await _assert_accepted(service, "program.load", {"name": "nut.ngc"})
    await _assert_accepted(service, "program.start", {"dry_run": False})
    assert ("program_stop",) not in control.calls
    await service.close()


async def _disconnect_stops_jog(profile: MachineProfile, control: FakeMachineControl) -> None:
    service = MachineCommandService(control, profile, continuous_jog_timeout_seconds=10.0)
    try:
        response = await service.execute(
            _command("jog.start", {"axis": "x", "direction": "plus", "velocity_mm_min": 500.0}),
            "client-a",
        )
        assert response["status"] == "accepted"
        await service.client_disconnected("client-a")
        assert service.active_jog_axes == frozenset()
    finally:
        await service.close()


async def _timeout_stops_jog(profile: MachineProfile, control: FakeMachineControl) -> None:
    service = MachineCommandService(control, profile, continuous_jog_timeout_seconds=0.01)
    try:
        response = await service.execute(
            _command("jog.start", {"axis": "x", "direction": "plus", "velocity_mm_min": 500.0}),
            "client-a",
        )
        assert response["status"] == "accepted"
        await asyncio.sleep(0.05)
        assert service.active_jog_axes == frozenset()
    finally:
        await service.close()


async def _switch_off_with_a_fault(
    profile: MachineProfile, control: FakeMachineControl, tmp_path: Path, broken: str
) -> tuple[dict[str, object], float]:
    service = MachineCommandService(control, profile, program_resolver=_program_resolver(tmp_path))
    try:
        await _assert_accepted(service, "program.load", {"name": "nut.ngc"})
        await _assert_accepted(service, "program.start", {"dry_run": False})
        control.failing_operations = {broken}
        started = time.monotonic()
        response = await service.execute(_command("machine.disable", {}), "client-a")
        return response, time.monotonic() - started
    finally:
        control.failing_operations = set()
        await service.close()


async def _run_ends_early(
    profile: MachineProfile, control: FakeMachineControl, tmp_path: Path, cause: str
) -> list[dict[str, object]]:
    service = MachineCommandService(
        control,
        profile,
        continuous_jog_timeout_seconds=0.05,
        program_resolver=_program_resolver(tmp_path),
    )
    jog = {"axis": "x", "direction": "plus", "velocity_mm_min": 500.0}
    try:
        await _assert_accepted(service, "jog.start", jog)
        control.state = machine_state()
        definition = _program_resolver(tmp_path)("nut.ngc")
        service._program_run = _ProgramRun(definition, dry_run=False, has_been_active=True)
        if cause == "failure":
            control.control_events = [{"name": "control_failed", "message": "milltask fehlt."}]
        else:
            await _assert_accepted(service, "machine.disable", {})
        events = service.drain_events()
        await asyncio.sleep(0.1)
        await service.client_disconnected("client-a")
        return [*events, *service.drain_events()]
    finally:
        await service.close()


async def _continuous_jog_blocks_mdi(profile: MachineProfile, control: FakeMachineControl) -> None:
    service = MachineCommandService(control, profile, continuous_jog_timeout_seconds=10.0)
    try:
        await service.execute(
            _command("jog.start", {"axis": "x", "direction": "plus", "velocity_mm_min": 500.0}),
            "client-a",
        )
        response = await service.execute(_command("mdi.execute", {"line": "G0 X20"}), "client-a")
        assert response["status"] == "rejected"
        assert response["reason"] == "busy"
    finally:
        await service.close()


async def _continuous_jog_is_visible_in_snapshot(
    profile: MachineProfile,
    control: FakeMachineControl,
) -> None:
    service = MachineCommandService(control, profile, continuous_jog_timeout_seconds=10.0)
    try:
        assert service.snapshot()["busy"] is False
        await service.execute(
            _command("jog.start", {"axis": "x", "direction": "plus", "velocity_mm_min": 500.0}),
            "client-a",
        )
        assert service.snapshot()["busy"] is True
        await service.client_disconnected("client-a")
        assert service.snapshot()["busy"] is False
    finally:
        await service.close()


async def _program_lifecycle(
    profile: MachineProfile,
    control: FakeMachineControl,
    tmp_path: Path,
) -> None:
    service = MachineCommandService(
        control,
        profile,
        continuous_jog_timeout_seconds=10.0,
        program_resolver=_program_resolver(tmp_path),
    )
    try:
        await _assert_accepted(service, "program.load", {"name": "nut.ngc"})
        status = service.snapshot()
        assert status["program"] == {
            "state": "loaded",
            "name": "nut.ngc",
            "line": None,
            "total_lines": 8,
            "progress": None,
            "single_block": False,
            "dry_run": False,
            "remaining_seconds": None,
            "remaining_paused": False,
        }
        assert status["preview_revision"] == 1
        await _assert_accepted(service, "program.set_single_block", {"enabled": True})
        await _assert_accepted(service, "program.start", {"dry_run": False})
        await _assert_accepted(service, "program.pause", {})
        await _assert_accepted(service, "program.resume", {})
        await _assert_accepted(service, "program.stop", {})
    finally:
        await service.close()


async def _program_completion_events(
    profile: MachineProfile,
    control: FakeMachineControl,
    tmp_path: Path,
) -> list[dict[str, object]]:
    service = MachineCommandService(
        control,
        profile,
        continuous_jog_timeout_seconds=10.0,
        program_resolver=_program_resolver(tmp_path),
    )
    try:
        await _assert_accepted(service, "program.load", {"name": "nut.ngc"})
        await _assert_accepted(service, "program.start", {"dry_run": False})
        assert service.drain_events() == []
        control.program_line = 8
        control.state = machine_state(mode="auto", busy=False, program_state="loaded")
        events = service.drain_events()
        assert service.drain_events() == []
        return events
    finally:
        await service.close()


async def _program_error_suppresses_completion(
    profile: MachineProfile,
    control: FakeMachineControl,
    tmp_path: Path,
) -> None:
    service = MachineCommandService(
        control,
        profile,
        continuous_jog_timeout_seconds=10.0,
        program_resolver=_program_resolver(tmp_path),
    )
    try:
        await _assert_accepted(service, "program.load", {"name": "nut.ngc"})
        await _assert_accepted(service, "program.start", {"dry_run": False})
        assert service.drain_events() == []
        control.errors.append("Programmfehler")
        assert service.drain_error_messages() == ["Programmfehler"]
        control.program_line = 8
        control.state = machine_state(mode="auto", busy=False, program_state="loaded")
        assert service.drain_events() == []
    finally:
        await service.close()


def _program_resolver(tmp_path: Path) -> Callable[[str], ProgramDefinition]:
    def resolve(name: str) -> ProgramDefinition:
        if name != "nut.ngc":
            raise FileNotFoundError(name)
        return ProgramDefinition(name=name, path=tmp_path / name, total_lines=8)

    return resolve


async def _assert_accepted(
    service: MachineCommandService,
    action: str,
    params: dict[str, object],
) -> None:
    response = await service.execute(_command(action, params), "client-a")
    assert response["status"] == "accepted", response


def _command(action: str, params: dict[str, object]) -> dict[str, object]:
    return {"v": 1, "type": "command", "id": "command-1", "action": action, "params": params}
