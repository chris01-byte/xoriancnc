"""Optionale End-to-End-Prüfung gegen einen installierten LinuxCNC-Simulator."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest
from aiohttp import ClientSession
from websockets.asyncio.client import ClientConnection, connect

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import load_profile
from core.commands import MachineCommandService, ProgramDefinition
from core.preview import PreviewService
from core.profile_manager import ProfileManager, ProfileStore
from core.program_store import ProgramNotFoundError, ProgramStore
from core.simulator import SimulatorRuntime, linuxcnc_available
from core.tool_table import ToolTableStore
from xoriand.app import RuntimeSupervisor


@pytest.mark.linuxcnc
@pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed")
def test_linuxcnc_milestone_2_command_sequence(repository_root: Path, tmp_path: Path) -> None:
    """Simulator: einschalten, referenzieren, 10 mm joggen und mit MDI nach X25 fahren."""
    asyncio.run(_run_command_sequence(repository_root, tmp_path))


@pytest.mark.linuxcnc
@pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed")
def test_linuxcnc_milestone_4_program_lifecycle(repository_root: Path, tmp_path: Path) -> None:
    """Simulator: Programm laden, starten, pausieren, fortsetzen und Abschlussereignis."""
    asyncio.run(_run_program_lifecycle(repository_root, tmp_path))


@pytest.mark.linuxcnc
@pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed")
def test_linuxcnc_milestone_5_two_tool_program(repository_root: Path, tmp_path: Path) -> None:
    """Simulator: zwei M6-Anforderungen werden quittiert und enden in program_finished."""
    asyncio.run(_run_two_tool_program(repository_root, tmp_path))


@pytest.mark.linuxcnc
@pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed")
def test_linuxcnc_milestone_9_profile_activation_restarts_the_stream(
    repository_root: Path, tmp_path: Path
) -> None:
    """Simulator: Profil aktivieren trennt den Stream und liefert danach wieder Status."""
    asyncio.run(_run_profile_activation_restart(repository_root, tmp_path))


async def _run_command_sequence(repository_root: Path, tmp_path: Path) -> None:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path / "runtime")
    commands = MachineCommandService(runtime, profile, continuous_jog_timeout_seconds=2.0)
    # Wie im Betrieb: Erst der Command-Service macht aus dem Rohstatus einen vertragsgemäßen.
    server = StatusWebSocketServer(
        commands,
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
            # Erst am Ziel und im Leerlauf ist das nächste Kommando überhaupt zulässig.
            state = await _wait_for_state(
                websocket,
                state,
                lambda status: (
                    abs(_machine_x(status) - before_x - 10.0) < 0.001 and status["busy"] is False
                ),
            )

            # Ein anderes Ziel als das des Jogs, sonst bliebe eine verschluckte Zeile unbemerkt.
            await _send_accepted(websocket, state, "mdi", "mdi.execute", {"line": "G0 X25"})
            await _wait_for_state(
                websocket,
                state,
                lambda status: abs(_machine_x(status) - 25.0) < 0.1,
            )
    finally:
        await server.close()
        runtime.stop()


async def _run_program_lifecycle(repository_root: Path, tmp_path: Path) -> None:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path / "runtime")
    program_store = ProgramStore(tmp_path / "programs")
    program_store.put("lifecycle.ngc", _PROGRAM_WITH_DWELL)
    commands = MachineCommandService(
        runtime,
        profile,
        continuous_jog_timeout_seconds=2.0,
        program_resolver=_program_resolver(program_store),
    )
    server = StatusWebSocketServer(
        commands,
        ApiSchemaValidator(),
        command_handler=commands,
        program_store=program_store,
        host="127.0.0.1",
        port=0,
        rate_hz=10.0,
        event_poll_interval_seconds=0.05,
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

            await _send_accepted(
                websocket,
                state,
                "load",
                "program.load",
                {"name": "lifecycle.ngc"},
            )
            state = await _wait_for_state(
                websocket,
                state,
                lambda status: _program_state(status) == "loaded",
            )
            await _send_accepted(websocket, state, "start", "program.start", {"dry_run": False})
            state = await _wait_for_state(
                websocket,
                state,
                lambda status: _program_state(status) == "running",
                timeout_seconds=10.0,
            )
            await _send_accepted(websocket, state, "pause", "program.pause", {})
            state = await _wait_for_state(
                websocket,
                state,
                lambda status: _program_state(status) == "paused",
                timeout_seconds=10.0,
            )
            await _send_accepted(websocket, state, "resume", "program.resume", {})
            await _wait_for_state(
                websocket,
                state,
                lambda status: _program_state(status) == "running",
                timeout_seconds=10.0,
            )

            finished = await _wait_for_event(websocket, "program_finished", timeout_seconds=20.0)
            assert finished["requires_ack"] is False
            data = finished["data"]
            assert isinstance(data, Mapping)
            assert data["program"] == "lifecycle.ngc"
            assert data["total_lines"] == len(_PROGRAM_WITH_DWELL.splitlines())
            assert isinstance(data["line"], int)
            assert 1 <= data["line"] <= data["total_lines"]
    finally:
        await server.close()
        runtime.stop()


async def _run_two_tool_program(repository_root: Path, tmp_path: Path) -> None:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime_directory = tmp_path / "runtime"
    tool_store = ToolTableStore(runtime_directory)
    tool_store.replace(
        [
            _tool(1, 1, "end_mill", 20.0, 6.0, "Schaftfräser 6 mm"),
            _tool(2, 2, "drill", 30.0, 4.0, "Bohrer 4 mm"),
        ]
    )
    runtime = SimulatorRuntime(
        profile,
        runtime_directory=runtime_directory,
        tool_table_store=tool_store,
    )
    program_store = ProgramStore(tmp_path / "programs")
    program_store.put("two-tools.ngc", _TWO_TOOL_PROGRAM)
    commands = MachineCommandService(
        runtime,
        profile,
        continuous_jog_timeout_seconds=2.0,
        program_resolver=_program_resolver(program_store),
        tool_table_store=tool_store,
    )
    server = StatusWebSocketServer(
        commands,
        ApiSchemaValidator(),
        command_handler=commands,
        program_store=program_store,
        host="127.0.0.1",
        port=0,
        rate_hz=10.0,
        event_poll_interval_seconds=0.05,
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
            await _send_accepted(
                websocket, state, "load", "program.load", {"name": "two-tools.ngc"}
            )
            await _send_accepted(websocket, state, "start", "program.start", {"dry_run": False})

            first_change = await _wait_for_event(
                websocket, "tool_change_request", timeout_seconds=10.0
            )
            assert first_change["data"]["tool"] == 1  # type: ignore[index]
            await _send_accepted(
                websocket,
                state,
                "ack-first",
                "event.ack",
                {"event_id": first_change["event_id"]},
            )
            second_change = await _wait_for_event(
                websocket, "tool_change_request", timeout_seconds=10.0
            )
            assert second_change["data"]["tool"] == 2  # type: ignore[index]
            await _send_accepted(
                websocket,
                state,
                "ack-second",
                "event.ack",
                {"event_id": second_change["event_id"]},
            )
            finished = await _wait_for_event(websocket, "program_finished", timeout_seconds=20.0)
            assert finished["data"]["program"] == "two-tools.ngc"  # type: ignore[index]
    finally:
        await server.close()
        runtime.stop()


async def _run_profile_activation_restart(repository_root: Path, tmp_path: Path) -> None:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    profile_store = ProfileStore(tmp_path / "profiles")
    profile_store.initialize(repository_root / "profiles" / "sim.toml")
    program_store = ProgramStore(tmp_path / "programs")
    supervisor = RuntimeSupervisor(
        profile,
        continuous_jog_timeout_seconds=2.0,
        runtime_directory=tmp_path / "runtime",
        program_store=program_store,
        preview_service=PreviewService(schema_validator=ApiSchemaValidator()),
    )
    manager = ProfileManager(profile_store, supervisor)
    server = StatusWebSocketServer(
        supervisor,
        ApiSchemaValidator(),
        command_handler=supervisor,
        profile_manager=manager,
        host="127.0.0.1",
        port=0,
        rate_hz=10.0,
    )
    supervisor.set_reconnect_callback(server.reconnect_clients)
    supervisor.start()
    try:
        await server.start()
        websocket_url = f"ws://127.0.0.1:{server.bound_port}/ws"
        async with connect(websocket_url) as websocket:
            await _receive_status(websocket, {})
            async with ClientSession() as session:
                response = await session.post(
                    f"http://127.0.0.1:{server.bound_port}/api/v1/profiles/sim/activate"
                )
                document = await response.json()
            assert response.status == 200
            ApiSchemaValidator().validate_profile_activation(document)
            assert document["restarted"] is True
        async with connect(websocket_url) as restarted_websocket:
            state = await _receive_status(restarted_websocket, {})
            assert state["link"]["linuxcnc"] == "connected"  # type: ignore[index]
    finally:
        await server.close()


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


async def _wait_for_event(
    websocket: ClientConnection,
    name: str,
    *,
    timeout_seconds: float,
) -> dict[str, object]:
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while asyncio.get_running_loop().time() < deadline:
        message = await _receive_json(
            websocket, timeout_seconds=deadline - asyncio.get_running_loop().time()
        )
        if message.get("type") == "event" and message.get("name") == name:
            return message
    raise AssertionError(f"Timed out waiting for event {name}.")


def _program_resolver(store: ProgramStore) -> Callable[[str], ProgramDefinition]:
    def resolve(name: str) -> ProgramDefinition:
        try:
            text = store.read(name)
            path = store.path_for(name)
        except ProgramNotFoundError as error:
            raise FileNotFoundError(name) from error
        return ProgramDefinition(name=name, path=path, total_lines=max(1, len(text.splitlines())))

    return resolve


def _program_state(status: Mapping[str, object]) -> str | None:
    program = status.get("program")
    return program.get("state") if isinstance(program, Mapping) else None


_PROGRAM_WITH_DWELL = """G21
G90
G0 X10 Y10 Z-5
G1 X20 Y10 F120
G4 P3
G1 X30 Y10 F120
M2
"""


def _tool(
    tool: int,
    pocket: int,
    type: str,
    length_mm: float,
    diameter_mm: float,
    comment: str,
) -> dict[str, object]:
    return {
        "tool": tool,
        "pocket": pocket,
        "type": type,
        "length_mm": length_mm,
        "diameter_mm": diameter_mm,
        "comment": comment,
    }


_TWO_TOOL_PROGRAM = """G21
G90
T1 M6
G43 H1
G0 X10 Y10 Z5
T2 M6
G43 H2
G0 X20 Y10 Z5
M2
"""
