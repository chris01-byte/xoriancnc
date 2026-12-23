"""Meilenstein-11-Tests für Probelauf, Restzeit und sichere Programmänderungen."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from api.schemas import ApiSchemaValidator, SchemaValidationError
from config.profile import MachineProfile, load_profile
from core.commands import MachineCommandService, ProgramDefinition, ProgramWriteBlockedError
from tests.fakes import FakeMachineControl, machine_state


@pytest.mark.usefixtures("functions_unlocked")
def test_dry_run_is_explicit_lifts_z_and_is_visible_in_status(
    repository_root: Path, tmp_path: Path
) -> None:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    control = FakeMachineControl()
    service = _service(profile, control, tmp_path)
    try:
        asyncio.run(_accepted(service, "program.load", {"name": "part.ngc"}))
        asyncio.run(_accepted(service, "program.start", {"dry_run": True}))
        assert ("program_start", False, True, 10.0) in control.calls
        assert ("dry_run_lift", 10.0) in control.calls
        assert service.snapshot()["program"]["dry_run"] is True  # type: ignore[index]
        asyncio.run(_accepted(service, "program.stop", {}))
        assert service.snapshot()["program"]["dry_run"] is False  # type: ignore[index]
    finally:
        asyncio.run(service.close())


def test_remaining_estimate_reacts_to_feed_override(repository_root: Path, tmp_path: Path) -> None:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    control = FakeMachineControl()
    service = _service(profile, control, tmp_path)
    try:
        asyncio.run(_accepted(service, "program.load", {"name": "part.ngc"}))
        service.record_program_preview("part.ngc", _preview("part.ngc"))
        asyncio.run(_accepted(service, "program.start", {"dry_run": False}))
        control.program_line = 4
        normal = service.snapshot()["program"]["remaining_seconds"]  # type: ignore[index]
        asyncio.run(_accepted(service, "override.set", {"target": "feed", "value": 50.0}))
        slower = service.snapshot()["program"]["remaining_seconds"]  # type: ignore[index]
        assert normal is not None
        assert slower is not None
        assert slower > normal
        control.state = machine_state(mode="auto", busy=True, program_state="paused")
        assert service.snapshot()["program"]["remaining_paused"] is True  # type: ignore[index]
    finally:
        asyncio.run(service.close())


def test_running_program_cannot_be_replaced_but_loaded_program_reloads(
    repository_root: Path, tmp_path: Path
) -> None:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    control = FakeMachineControl()
    service = _service(profile, control, tmp_path)
    try:
        asyncio.run(_accepted(service, "program.load", {"name": "part.ngc"}))
        assert service.program_file_saved("part.ngc") is True
        assert len([call for call in control.calls if call[0] == "program_load"]) == 2
        asyncio.run(_accepted(service, "program.start", {"dry_run": False}))
        with pytest.raises(ProgramWriteBlockedError):
            service.ensure_program_write_allowed("part.ngc")
    finally:
        asyncio.run(service.close())


def test_program_start_requires_explicit_dry_run_choice() -> None:
    with pytest.raises(SchemaValidationError):
        ApiSchemaValidator().validate_command_request(_command("program.start", {}))


def _service(
    profile: MachineProfile, control: FakeMachineControl, tmp_path: Path
) -> MachineCommandService:
    definition = ProgramDefinition(name="part.ngc", path=tmp_path / "part.ngc", total_lines=10)
    return MachineCommandService(
        control,
        profile,
        program_resolver=lambda name: definition if name == "part.ngc" else _missing(),
    )


async def _accepted(service: MachineCommandService, action: str, params: dict[str, object]) -> None:
    response = await service.execute(_command(action, params), "ui")
    assert response["status"] == "accepted", response


def _command(action: str, params: dict[str, object]) -> dict[str, object]:
    return {"v": 1, "type": "command", "id": "m11", "action": action, "params": params}


def _missing() -> ProgramDefinition:
    raise FileNotFoundError


def _preview(name: str) -> dict[str, object]:
    return {
        "program": name,
        "paths": [
            {"motion": "rapid", "line": 4, "points": [0.0, 0.0, 0.0, 100.0, 0.0, 0.0]},
            {"motion": "feed", "line": 5, "points": [100.0, 0.0, 0.0, 700.0, 0.0, 0.0]},
        ],
    }
