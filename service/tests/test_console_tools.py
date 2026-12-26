"""Die beiden Werkzeuge für die Konsole gegen einen Service ohne LinuxCNC."""

from __future__ import annotations

import asyncio
import importlib.util
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import ModuleType

import pytest

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from core.events import new_event
from tests.fakes import FakeService
from tests.visitors import ACCESS_KEY, websocket_url

_STOP = {"v": 1, "type": "command", "id": "1", "action": "program.stop", "params": {}}


def test_the_watcher_shows_no_old_position_when_it_is_unreadable(repository_root: Path) -> None:
    """Der Vertrag sagt: Der frühere Wert eines unlesbaren Feldes gilt nicht mehr."""
    watcher = _tool(repository_root, "watch_status")
    position = {"work": {"x": 1.0, "y": 2.0, "z": 3.0}}
    state = watcher._updated({}, {"position": position, "invalid": []}, full=True)
    assert "X      1.000 mm" in watcher._format_dro(state)

    state = watcher._updated(state, {"invalid": ["position"]}, full=False)
    assert watcher._format_dro(state) == "DRO not readable"

    state = watcher._updated(state, {"invalid": [], "position": position}, full=False)
    assert "X      1.000 mm" in watcher._format_dro(state)


def test_a_command_from_the_console_shows_only_what_happens_meanwhile(
    repository_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Die nachgelieferten Meldungen gehören zu früheren Kommandos."""
    sender = _tool(repository_root, "send_command")

    async def scenario() -> int:
        async with _service() as url:
            return await sender.send(url, ACCESS_KEY, _STOP)

    assert asyncio.run(scenario()) == 0
    output = capsys.readouterr()
    assert '"status": "accepted"' in output.out
    assert "von vorhin" not in output.err


def test_both_tools_say_that_their_key_is_the_wrong_one(
    repository_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Etwa aus einem anderen Benutzerkonto als dem des Service."""
    sender = _tool(repository_root, "send_command")
    watcher = _tool(repository_root, "watch_status")

    async def scenario() -> tuple[int, int]:
        async with _service() as url:
            return await sender.send(url, "x" * 43, _STOP), await watcher.watch(url, "x" * 43)

    assert asyncio.run(scenario()) == (2, 2)
    assert capsys.readouterr().err == "The service refused the access key.\n" * 2


def test_homing_from_the_console_can_name_the_axes_somebody_looked_at(
    repository_root: Path,
) -> None:
    sender = _tool(repository_root, "send_command")

    def params(*arguments: str) -> object:
        command = sender._command_from_arguments(sender._parser().parse_args(arguments))
        ApiSchemaValidator().validate_command_request(command)
        return command["params"]

    assert params("axis.home", "all") == {"axis": "all"}
    assert params("axis.home", "all", "--on-switch", "x", "z") == {
        "axis": "all",
        "on_switch": ["x", "z"],
    }


@asynccontextmanager
async def _service() -> AsyncIterator[str]:
    service = FakeService()
    service.control.events = [new_event("message", "info", "von vorhin")]
    server = StatusWebSocketServer(
        service,
        ApiSchemaValidator(),
        command_handler=service,
        access_key=ACCESS_KEY,
        port=0,
        event_poll_interval_seconds=0.01,
    )
    await server.start()
    try:
        await asyncio.sleep(0.05)
        yield websocket_url(server)
    finally:
        await server.close()


def _tool(repository_root: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, repository_root / "tools" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
