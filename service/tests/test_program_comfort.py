"""Restzeit und das Speichern eines geladenen Programms."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from config.profile import load_profile
from core.commands import MachineCommandService, ProgramWriteBlockedError
from core.machine.control import Answer
from tests.fakes import FakeMachineControl, execute, stored_program


@pytest.fixture
def control() -> FakeMachineControl:
    return FakeMachineControl()


@pytest.fixture
def service(
    repository_root: Path, tmp_path: Path, control: FakeMachineControl
) -> MachineCommandService:
    """Ein Service mit einem geladenen Programm von zehn Zeilen."""
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    service = MachineCommandService(
        control, profile, stored_program(tmp_path, "part.ngc", lines=10)
    )
    loaded = asyncio.run(execute(service, "program.load", {"name": "part.ngc"}))
    assert loaded["status"] == "accepted"
    return service


def test_the_remaining_time_follows_the_feed_override(
    service: MachineCommandService, control: FakeMachineControl
) -> None:
    service.record_program_preview("part.ngc", _preview("part.ngc"))
    assert _program(service)["remaining_seconds"] is None

    asyncio.run(execute(service, "program.start", {"dry_run": False}))
    control.program["line"] = 4
    normal = _program(service)["remaining_seconds"]
    asyncio.run(execute(service, "override.set", {"target": "feed", "value": 50.0}))
    slower = _program(service)["remaining_seconds"]

    assert isinstance(normal, float) and isinstance(slower, float)
    assert slower > normal
    assert _program(service)["remaining_paused"] is False
    control.activity = "program_paused"
    assert _program(service)["remaining_paused"] is True


def test_a_running_program_cannot_be_replaced(
    service: MachineCommandService, control: FakeMachineControl
) -> None:
    """# SAFETY: LinuxCNC liest die Datei, während sie läuft. Auch in der Pause."""
    service.ensure_program_write_allowed("part.ngc")
    asyncio.run(execute(service, "program.start", {"dry_run": False}))

    for activity in ("program", "program_paused", "tool_change"):
        control.activity = activity  # type: ignore[assignment]
        with pytest.raises(ProgramWriteBlockedError):
            service.ensure_program_write_allowed("part.ngc")
    service.ensure_program_write_allowed("other.ngc")


def test_a_saved_program_is_loaded_again(
    service: MachineCommandService, control: FakeMachineControl
) -> None:
    revision = service.snapshot()["preview_revision"]

    assert asyncio.run(service.program_file_saved("part.ngc")) is True
    assert asyncio.run(service.program_file_saved("other.ngc")) is False

    assert control.names == ["program.load", "program.load"]
    assert service.snapshot()["preview_revision"] != revision


def test_saving_while_the_machine_is_busy_is_no_error(
    service: MachineCommandService, control: FakeMachineControl
) -> None:
    """Vor dem Start öffnet LinuxCNC die Datei ohnehin neu."""
    revision = service.snapshot()["preview_revision"]
    control.answers["program.load"] = Answer("busy")

    assert asyncio.run(service.program_file_saved("part.ngc")) is False

    assert service.snapshot()["preview_revision"] != revision


def _program(service: MachineCommandService) -> dict[str, object]:
    program = service.snapshot()["program"]
    assert isinstance(program, dict)
    return program


def _preview(name: str) -> dict[str, object]:
    return {
        "program": name,
        "paths": [
            {"motion": "rapid", "line": 4, "points": [0.0, 0.0, 0.0, 100.0, 0.0, 0.0]},
            {"motion": "feed", "line": 5, "points": [100.0, 0.0, 0.0, 700.0, 0.0, 0.0]},
        ],
    }
