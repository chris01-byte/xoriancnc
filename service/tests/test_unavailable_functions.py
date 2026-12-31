"""Gesperrte Funktionen erreichen die Maschine in keinem Zustand (LP-0, B-01)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import get_args

import pytest

from config.profile import MachineProfile, load_profile
from core.state_machine import UNAVAILABLE_FUNCTIONS, Activity
from tests.fakes import (
    FakeMachineControl,
    command_service,
    execute,
    start_program,
    stored_programs,
    validate_snapshot,
)

DRY_RUN: dict[str, object] = {"check_id": "x", "mode": "z_locked", "confirmed": []}


@pytest.fixture
def profile(repository_root: Path) -> MachineProfile:
    return load_profile(repository_root / "profiles" / "sim.toml")


@pytest.mark.parametrize("activity", get_args(Activity))
def test_a_locked_command_never_reaches_the_machine(
    profile: MachineProfile, activity: Activity
) -> None:
    """# SAFETY: Der Bediener erfährt immer die Sperre und sucht nicht nach einem anderen Grund."""
    control = FakeMachineControl(activity, program_state="loaded")
    if activity in {"starting", "failed"}:
        control.control_state = activity  # type: ignore[assignment]

    response = asyncio.run(execute(command_service(control, profile), "program.start", DRY_RUN))

    assert response["reason"] == "not_available"
    assert control.requests == []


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

    assert snapshot["unavailable_functions"] == ["dry_run"] == list(UNAVAILABLE_FUNCTIONS)
    validate_snapshot(snapshot)
