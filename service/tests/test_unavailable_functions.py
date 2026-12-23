"""Gesperrte Funktionen erreichen die Maschine in keinem Zustand (LP-0, B-01 bis B-06)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from api.schemas import ApiSchemaValidator
from config.profile import MachineProfile, load_profile
from core.commands import MachineCommandService, ProgramDefinition
from core.state_machine import COMMAND_RULES, MachineState
from tests.fakes import FakeMachineControl, machine_state

LOCKED_COMMANDS: list[tuple[str, dict[str, object]]] = [
    ("program.start", {"dry_run": True}),
    ("probe.edge", {"axis": "x", "direction": "plus", "wcs": "g54"}),
    ("probe.corner", {"x_direction": "plus", "y_direction": "minus", "wcs": "g54"}),
    ("probe.bore", {"wcs": "g54"}),
    ("probe.tool_length", {"tool": 1}),
    ("probe.apply", {"result_id": "result-1"}),
]
OTHER_STATES: list[MachineState] = [
    machine_state(machine_power_state="estop", homed=False),
    machine_state(machine_power_state="off", homed=False),
    machine_state(homed=False),
    machine_state(mode="auto", busy=True, program_state="running"),
]


@pytest.fixture
def profile(repository_root: Path) -> MachineProfile:
    """Das Simulatorprofil hat Taster und Messtaster, die Sperre liegt also nicht am Profil."""
    return load_profile(repository_root / "profiles" / "sim.toml")


@pytest.mark.parametrize(("action", "params"), LOCKED_COMMANDS)
def test_locked_command_never_reaches_a_ready_machine(
    profile: MachineProfile, tmp_path: Path, action: str, params: dict[str, object]
) -> None:
    """# SAFETY: Auch wenn alles bereit ist, kommt keine Aktion beim Laufzeitadapter an."""
    control = FakeMachineControl()
    response = asyncio.run(_execute_with_loaded_program(profile, control, tmp_path, action, params))

    ApiSchemaValidator().validate_command_response(response)
    assert response["status"] == "rejected"
    assert response["reason"] == "not_available"
    assert control.calls == []


@pytest.mark.parametrize("state", OTHER_STATES)
@pytest.mark.parametrize(("action", "params"), LOCKED_COMMANDS)
def test_the_reason_does_not_depend_on_the_machine_state(
    profile: MachineProfile, action: str, params: dict[str, object], state: MachineState
) -> None:
    """Der Bediener erfährt immer die Sperre und sucht nicht nach einem Zustandsfehler."""
    response = asyncio.run(_execute(profile, FakeMachineControl(state), action, params))

    assert response["reason"] == "not_available"


def test_every_probe_command_except_abort_is_locked() -> None:
    """Ein neues Antast-Kommando kann die Sperre nicht versehentlich umgehen."""
    probe_actions = {action for action in COMMAND_RULES if action.startswith("probe.")}

    assert {action for action, _ in LOCKED_COMMANDS} == (probe_actions - {"probe.abort"}) | {
        "program.start"
    }


@pytest.mark.parametrize("state", [machine_state(), *OTHER_STATES])
def test_probe_abort_stays_available(profile: MachineProfile, state: MachineState) -> None:
    """# SAFETY: Ein Abbruchweg wird nie gesperrt."""
    response = asyncio.run(_execute(profile, FakeMachineControl(state), "probe.abort", {}))

    assert response["status"] == "accepted"


def test_normal_program_start_is_not_affected(profile: MachineProfile, tmp_path: Path) -> None:
    """Gesperrt ist nur der Probelauf, nicht der Programmlauf."""
    control = FakeMachineControl()
    response = asyncio.run(
        _execute_with_loaded_program(
            profile, control, tmp_path, "program.start", {"dry_run": False}
        )
    )

    assert response["status"] == "accepted"
    assert [call[0] for call in control.calls if call[0] != "read_state"] == ["program_start"]


def test_status_names_the_locked_functions(profile: MachineProfile) -> None:
    """Die UI erfährt die Sperre aus dem Status und muss sie nicht selbst kennen."""
    service = MachineCommandService(FakeMachineControl(), profile)
    snapshot = service.snapshot()
    asyncio.run(service.close())

    assert snapshot["unavailable_functions"] == ["dry_run", "probe"]
    access = {"role": "operator", "lan_enabled": False}
    ApiSchemaValidator().validate_status(
        {"v": 1, "type": "status", "seq": 0, "full": True, "data": {**snapshot, "access": access}}
    )


async def _execute(
    profile: MachineProfile, control: FakeMachineControl, action: str, params: dict[str, object]
) -> dict[str, object]:
    service = MachineCommandService(control, profile)
    try:
        return await service.execute(_command(action, params), "ui")
    finally:
        await service.close()


async def _execute_with_loaded_program(
    profile: MachineProfile,
    control: FakeMachineControl,
    tmp_path: Path,
    action: str,
    params: dict[str, object],
) -> dict[str, object]:
    """Führe ein Kommando mit geladenem Programm aus und behalte nur dessen Maschinenaufrufe."""
    definition = ProgramDefinition(name="part.ngc", path=tmp_path / "part.ngc", total_lines=10)
    service = MachineCommandService(control, profile, program_resolver=lambda _name: definition)
    loaded = await service.execute(_command("program.load", {"name": "part.ngc"}), "ui")
    assert loaded["status"] == "accepted"
    control.calls.clear()
    response = await service.execute(_command(action, params), "ui")
    calls = list(control.calls)
    await service.close()
    control.calls = calls
    return response


def _command(action: str, params: dict[str, object]) -> dict[str, object]:
    return {"v": 1, "type": "command", "id": "lock-test", "action": action, "params": params}
