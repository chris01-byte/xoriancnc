"""Optionale End-to-End-Prüfung gegen einen installierten LinuxCNC-Simulator."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest
from websockets.asyncio.client import ClientConnection, connect

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import load_profile
from core.commands import MachineCommandService
from core.simulator import SimulatorRuntime, linuxcnc_available


@pytest.mark.linuxcnc
@pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed")
def test_linuxcnc_milestone_2_command_sequence(repository_root: Path, tmp_path: Path) -> None:
    """Simulator: einschalten, referenzieren, joggen und MDI erreicht X10."""
    asyncio.run(_run_command_sequence(repository_root, tmp_path))


async def _run_command_sequence(repository_root: Path, tmp_path: Path) -> None:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path / "runtime")
    commands = MachineCommandService(runtime, profile, continuous_jog_timeout_seconds=2.0)
    server = StatusWebSocketServer(
        runtime,
        ApiSchemaValidator(),
        command_handler=commands,
        host="127.0.0.1",
        port=0,
        rate_hz=10.0,
    )
    runtime.start()
    try:
        await server.start()
        async with connect(f"ws://127.0.0.1:{server.bound_port}/ws") as websocket:
            state = await _receive_status(websocket, {})
            await _send_accepted(websocket, state, "enable", "machine.enable", {})
            state = await _wait_for_state(
                websocket, state, lambda status: status["machine_state"] == "on"
            )

            await _send_accepted(websocket, state, "home", "axis.home", {"axis": "all"})
            state = await _wait_for_state(
                websocket,
                state,
                lambda status: all(status["homed"].values()),  # type: ignore[union-attr]
                timeout_seconds=30.0,
            )

            before_x = _machine_x(state)
            await _send_accepted(
                websocket,
                state,
                "jog",
                "jog.increment",
                {"axis": "x", "direction": "plus", "distance_mm": 10.0, "velocity_mm_min": 500.0},
            )
            state = await _wait_for_state(
                websocket,
                state,
                lambda status: _machine_x(status) >= before_x + 9.0,
            )

            await _send_accepted(websocket, state, "mdi", "mdi.execute", {"line": "G0 X10"})
            await _wait_for_state(
                websocket,
                state,
                lambda status: abs(_machine_x(status) - 10.0) < 0.1,
            )
    finally:
        await server.close()
        runtime.stop()


async def _send_accepted(
    websocket: ClientConnection,
    state: dict[str, object],
    command_id: str,
    action: str,
    params: dict[str, object],
) -> None:
    await websocket.send(
        json.dumps(
            {"v": 1, "type": "command", "id": command_id, "action": action, "params": params}
        )
    )
    while True:
        message = await _receive_json(websocket)
        if message["type"] == "status":
            _apply_status(state, message)
            continue
        if message["type"] == "event":
            raise AssertionError(f"LinuxCNC error event: {message['message']}")
        if message["type"] == "command.response" and message["id"] == command_id:
            ApiSchemaValidator().validate_command_response(message)
            assert message["status"] == "accepted", message
            return


async def _wait_for_state(
    websocket: ClientConnection,
    state: dict[str, object],
    predicate: Callable[[dict[str, object]], bool],
    timeout_seconds: float = 10.0,
) -> dict[str, object]:
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while asyncio.get_running_loop().time() < deadline:
        message = await _receive_json(
            websocket, timeout_seconds=deadline - asyncio.get_running_loop().time()
        )
        if message["type"] == "status":
            _apply_status(state, message)
            if predicate(state):
                return state
        elif message["type"] == "event":
            raise AssertionError(f"LinuxCNC error event: {message['message']}")
    raise AssertionError("Timed out waiting for the requested LinuxCNC state.")


async def _receive_status(
    websocket: ClientConnection, state: dict[str, object]
) -> dict[str, object]:
    while True:
        message = await _receive_json(websocket)
        if message["type"] == "status":
            _apply_status(state, message)
            return state


async def _receive_json(
    websocket: ClientConnection,
    timeout_seconds: float = 10.0,
) -> dict[str, object]:
    payload = await asyncio.wait_for(websocket.recv(), timeout=timeout_seconds)
    if not isinstance(payload, str):
        raise AssertionError("The WebSocket did not return a JSON text frame.")
    document = json.loads(payload)
    if not isinstance(document, Mapping):
        raise AssertionError("The WebSocket did not return a JSON object.")
    message = {str(key): value for key, value in document.items()}
    if message.get("type") == "status":
        ApiSchemaValidator().validate_status(message)
    elif message.get("type") == "event":
        ApiSchemaValidator().validate_event(message)
    return message


def _apply_status(state: dict[str, object], message: Mapping[str, object]) -> None:
    data = message["data"]
    if not isinstance(data, Mapping):
        raise AssertionError("Status data is not an object.")
    if message["full"] is True:
        state.clear()
    state.update(data)


def _machine_x(state: Mapping[str, object]) -> float:
    position = state["position"]
    if not isinstance(position, Mapping):
        raise AssertionError("Status position is not an object.")
    machine = position["machine"]
    if not isinstance(machine, Mapping):
        raise AssertionError("Machine position is not an object.")
    return float(machine["x"])
