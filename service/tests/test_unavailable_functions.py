"""Gesperrte Funktionen erreichen die Maschine in keinem Zustand (LP-0, B-01 bis B-06)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import get_args

import pytest

from api.schemas import ApiSchemaValidator
from config.profile import MachineProfile, load_profile
from core.state_machine import UNAVAILABLE_FUNCTIONS, Activity
from tests.fakes import (
    FakeMachineControl,
    command_service,
    execute,
    start_program,
    stored_programs,
)

LOCKED_COMMANDS: list[tuple[str, dict[str, object]]] = [
    ("program.start", {"check_id": "x", "mode": "z_locked", "confirmed": []}),
    ("probe.edge", {"axis": "x", "direction": "plus", "wcs": "g54"}),
    ("probe.corner", {"x_direction": "plus", "y_direction": "minus", "wcs": "g54"}),
    ("probe.bore", {"wcs": "g54"}),
    ("probe.tool_length", {"tool": 1}),
    ("probe.apply", {"result_id": "result-1"}),
]


@pytest.fixture
def profile(repository_root: Path) -> MachineProfile:
    """Das Simulatorprofil hat Taster und Messtaster, die Sperre liegt also nicht am Profil."""
    return load_profile(repository_root / "profiles" / "sim.toml")


@pytest.mark.parametrize("activity", get_args(Activity))
@pytest.mark.parametrize(("action", "params"), LOCKED_COMMANDS)
def test_a_locked_command_never_reaches_the_machine(
    profile: MachineProfile, action: str, params: dict[str, object], activity: Activity
) -> None:
    """# SAFETY: Der Bediener erfährt immer die Sperre und sucht nicht nach einem anderen Grund."""
    control = FakeMachineControl(activity, program_state="loaded")
    if activity in {"starting", "failed"}:
        control.control_state = activity  # type: ignore[assignment]

    response = asyncio.run(execute(command_service(control, profile), action, params))

    assert response["reason"] == "not_available"
    assert control.requests == []


def test_the_contract_knows_no_other_way_to_probe() -> None:
    """Ein neues Antast-Kommando kann die Sperre nicht versehentlich umgehen."""
    contract = Path(__file__).resolve().parents[2] / "docs" / "api" / "command.schema.json"
    text = contract.read_text(encoding="utf-8")
    known = {part.split('"')[0] for part in text.split('"probe.')[1:]}

    assert known == {action.removeprefix("probe.") for action, _ in LOCKED_COMMANDS[1:]} | {"abort"}


def test_the_normal_program_start_is_not_affected(profile: MachineProfile, tmp_path: Path) -> None:
    """Gesperrt ist nur der Probelauf, nicht der Programmlauf."""
    control = FakeMachineControl()
    service = command_service(control, profile, stored_programs(tmp_path, "part.ngc"))
    asyncio.run(execute(service, "program.load", {"name": "part.ngc"}))

    response = asyncio.run(start_program(service))

    assert response["status"] == "accepted"
    assert control.names == ["program.load", "program.start"]


def test_the_status_names_the_locked_functions(profile: MachineProfile) -> None:
    """Die Oberfläche erfährt die Sperre aus dem Status und muss sie nicht selbst kennen."""
    snapshot = command_service(FakeMachineControl(), profile).snapshot()

    assert snapshot["unavailable_functions"] == ["dry_run", "probe"] == list(UNAVAILABLE_FUNCTIONS)
    access = {"role": "operator", "lan_enabled": False}
    ApiSchemaValidator().validate_status(
        {"v": 1, "type": "status", "seq": 0, "full": True, "data": {**snapshot, "access": access}}
    )
