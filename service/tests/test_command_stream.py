"""End-to-End-Tests des Vollduplex-WebSocket-Kommandokanals."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest
from aiohttp import web
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import load_profile
from core.commands import MachineCommandService, ProgramDefinition
from core.machine.control import NO_RELEASE
from core.tool_table import ToolTableStore
from tests.fakes import FakeMachineControl, machine_state


def test_clients_learn_at_once_that_the_service_ends(repository_root: Path) -> None:
    """Das Aufräumen dauert Sekunden. So lange stünde sonst „Verbunden, Maschine ein" da."""
    asyncio.run(_service_ends(repository_root))


async def _service_ends(repository_root: Path) -> None:
    control = FakeMachineControl(machine_state(machine_power_state="on"))
    commands = MachineCommandService(control, load_profile(repository_root / "profiles/sim.toml"))
    order: list[str] = []

    class SlowHandler:
        """Beendet die Steuerung so gemächlich wie LinuxCNC."""

        async def close(self) -> None:
            order.append("machine stops")
            await asyncio.sleep(0.5)
            await commands.close()
            order.append("cleaned up")

        def __getattr__(self, name: str) -> object:
            return getattr(commands, name)

    server = StatusWebSocketServer(
        commands,
        ApiSchemaValidator(),
        command_handler=SlowHandler(),  # type: ignore[arg-type]
        host="127.0.0.1",
        port=0,
    )
    await server.start()
    url = f"ws://127.0.0.1:{server.bound_port}/ws"
    async with connect(url) as websocket:
        await websocket.recv()
        closing = asyncio.create_task(server.close())
        await asyncio.wait_for(websocket.wait_closed(), 0.3)
        # SAFETY: Das Anhalten wartet auf keinen Client.
        assert order == ["machine stops"]
        # Wer sich jetzt neu verbindet, bekäme gleich wieder Werte, die niemand mehr pflegt.
        with pytest.raises(InvalidStatus):
            await connect(url)
        await closing
    assert order == ["machine stops", "cleaned up"]


def test_a_clogged_client_delays_neither_the_stop_nor_the_end(
    repository_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Ein Tablet ohne Empfang darf die Maschine nicht weiterlaufen lassen."""

    async def clogged(*_: object, **__: object) -> bool:
        await asyncio.sleep(30.0)
        return True

    monkeypatch.setattr(web.WebSocketResponse, "close", clogged)
    asyncio.run(_client_is_clogged(repository_root))


async def _client_is_clogged(repository_root: Path) -> None:
    control = FakeMachineControl(machine_state(machine_power_state="on"))
    commands = MachineCommandService(control, load_profile(repository_root / "profiles/sim.toml"))
    server = StatusWebSocketServer(
        commands, ApiSchemaValidator(), command_handler=commands, host="127.0.0.1", port=0
    )
    await server.start()
    async with connect(f"ws://127.0.0.1:{server.bound_port}/ws") as websocket:
        await websocket.recv()
        control.calls.clear()

        started = time.monotonic()
        closing = asyncio.create_task(server.close())
        await asyncio.sleep(0.05)
        assert ("program_stop",) in control.calls
        await asyncio.wait_for(closing, 10.0)
        # systemd wartet 20 s. Ohne Grenze wären es allein im Webserver 60 s.
        assert time.monotonic() - started < 6.0


class StaticStatusSource:
    """Liefert einen vollständigen, für den WebSocket gültigen Status."""

    def snapshot(self) -> dict[str, object]:
        return {
            "machine_state": "on",
            "mode": "manual",
            "busy": False,
            "homed": {"x": True, "y": True, "z": True},
            "position": {
                "machine": {"x": 100.0, "y": 100.0, "z": -50.0},
                "work": {"x": 100.0, "y": 100.0, "z": -50.0},
                "dtg": {"x": 0.0, "y": 0.0, "z": 0.0},
            },
            "active_wcs": "g54",
            "tool": {"number": 0, "length_offset_active": False, "length_offset_mm": 0.0},
            "overrides": {"feed": 100.0, "rapid": 100.0, "spindle": 100.0},
            "spindle": {
                "direction": "stopped",
                "rpm_set": 0.0,
                "rpm_actual": 12000.0,
                "current_a": 2.4,
                "temp_c": 36.5,
                "drive_fault": {"code": 0, "text": "Kein Umrichterfehler"},
                "stale": False,
            },
            "program": {
                "state": "none",
                "name": None,
                "line": None,
                "total_lines": None,
                "progress": None,
                "single_block": False,
                "dry_run": False,
                "remaining_seconds": None,
                "remaining_paused": False,
            },
            "preview_revision": 0,
            "active_gcodes": [],
            "active_mcodes": [],
            "feed_rate_set": 0.0,
            "io": {
                "limits": {
                    "x": {"min": False, "max": False, "home": False},
                    "y": {"min": False, "max": False, "home": False},
                    "z": {"min": False, "max": False, "home": False},
                },
                "probe": False,
                "probe_configured": False,
                "toolsetter_configured": False,
                "probe_parameters": None,
                "estop_feedback": True,
                "spindle_enable": False,
                "warnings": [],
            },
            "link": {
                "service": "connected",
                "linuxcnc": "connected",
                "linuxcnc_failure": None,
                "hostmot2": "sim",
                "modbus": "sim",
            },
            "unavailable_functions": [],
            "release": dict(NO_RELEASE),
            "profile_activation": None,
        }


def test_websocket_sends_initial_status_then_a_valid_command_response(
    repository_root: Path,
) -> None:
    """Ein M2-Kommando wird auf derselben Verbindung korreliert beantwortet."""
    control = FakeMachineControl()
    asyncio.run(_valid_command_round_trip(repository_root, control))

    assert ("set_override", "feed", 90.0) in control.calls


def test_schema_invalid_command_returns_invalid_params(repository_root: Path) -> None:
    """Lesbare Kommando-ids erhalten bei Schemakonflikten eine valide Ablehnung."""
    asyncio.run(_invalid_command_round_trip(repository_root))


def test_linuxcnc_errors_are_broadcast_as_non_acknowledged_events(repository_root: Path) -> None:
    """Der einzige M2-Ereignistyp ist ein schema-valider LinuxCNC-Fehler."""
    control = FakeMachineControl()
    asyncio.run(_error_event_round_trip(repository_root, control))


def test_websocket_disconnect_stops_owned_jog_immediately(repository_root: Path) -> None:
    """Totmann gilt auch am echten WebSocket-Lebenszyklus, nicht nur am Core-Testdouble."""
    asyncio.run(_disconnect_stops_jog(repository_root, FakeMachineControl()))


def test_websocket_broadcasts_program_finished_once(repository_root: Path, tmp_path: Path) -> None:
    """Der zentrale Ereignispoller verteilt den Abschluss eines Programmlaufs an Clients."""
    control = FakeMachineControl()
    asyncio.run(_program_finished_round_trip(repository_root, tmp_path, control))


def test_websocket_replays_an_open_tool_change_after_a_client_reload(
    repository_root: Path, tmp_path: Path
) -> None:
    """Ein offenes M6-Ereignis wird beim frischen Vollstatus erneut an die UI geliefert."""
    asyncio.run(_tool_change_replay_round_trip(repository_root, tmp_path))


async def _valid_command_round_trip(repository_root: Path, control: FakeMachineControl) -> None:
    server, _commands = await _server(repository_root, control)
    try:
        async with connect(_url(server)) as websocket:
            initial = await _receive_json(websocket)
            validator = ApiSchemaValidator()
            validator.validate_status(initial)
            assert initial["full"] is True
            await websocket.send(
                json.dumps(
                    {
                        "v": 1,
                        "type": "command",
                        "id": "override-1",
                        "action": "override.set",
                        "params": {"target": "feed", "value": 90.0},
                    }
                )
            )
            response = await _receive_type(websocket, "command.response")
            validator.validate_command_response(response)
            assert response == {
                "v": 1,
                "type": "command.response",
                "id": "override-1",
                "status": "accepted",
            }
    finally:
        await server.close()


async def _invalid_command_round_trip(repository_root: Path) -> None:
    server, _commands = await _server(repository_root, FakeMachineControl())
    try:
        async with connect(_url(server)) as websocket:
            await _receive_type(websocket, "status")
            await websocket.send(
                json.dumps(
                    {
                        "v": 1,
                        "type": "command",
                        "id": "invalid-1",
                        "action": "jog.start",
                        "params": {"axis": "x", "direction": "plus", "velocity_mm_min": 0},
                    }
                )
            )
            response = await _receive_type(websocket, "command.response")
            ApiSchemaValidator().validate_command_response(response)
            assert response["id"] == "invalid-1"
            assert response["status"] == "rejected"
            assert response["reason"] == "invalid_params"
    finally:
        await server.close()


async def _error_event_round_trip(repository_root: Path, control: FakeMachineControl) -> None:
    server, _commands = await _server(repository_root, control)
    try:
        async with connect(_url(server)) as websocket:
            await _receive_type(websocket, "status")
            control.errors.append("MDI-Zeile wurde von LinuxCNC abgelehnt.")
            event = await _receive_type(websocket, "event")
            ApiSchemaValidator().validate_event(event)
            assert event["name"] == "error"
            assert event["severity"] == "error"
            assert event["requires_ack"] is False
    finally:
        await server.close()


async def _disconnect_stops_jog(repository_root: Path, control: FakeMachineControl) -> None:
    server, _commands = await _server(repository_root, control, continuous_jog_timeout_seconds=10.0)
    try:
        async with connect(_url(server)) as websocket:
            await _receive_type(websocket, "status")
            await websocket.send(
                json.dumps(
                    {
                        "v": 1,
                        "type": "command",
                        "id": "jog-1",
                        "action": "jog.start",
                        "params": {"axis": "x", "direction": "plus", "velocity_mm_min": 500.0},
                    }
                )
            )
            response = await _receive_type(websocket, "command.response")
            assert response["status"] == "accepted"
        await asyncio.sleep(0.05)
        # Vor dem Beenden prüfen: Auch server.close() stoppt Jogs und verdeckte sonst den Fehler.
        assert ("jog_stop", "x") in control.calls
    finally:
        await server.close()


async def _program_finished_round_trip(
    repository_root: Path,
    tmp_path: Path,
    control: FakeMachineControl,
) -> None:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    path = tmp_path / "nut.ngc"
    path.write_text("G21\nG1 X10 F100\nM2\n", encoding="utf-8")
    definition = ProgramDefinition(name="nut.ngc", path=path, total_lines=3)
    commands = MachineCommandService(
        control,
        profile,
        continuous_jog_timeout_seconds=10.0,
        program_resolver=lambda name: definition if name == definition.name else _missing_program(),
    )
    server = StatusWebSocketServer(
        commands,
        ApiSchemaValidator(),
        command_handler=commands,
        host="127.0.0.1",
        port=0,
        rate_hz=20.0,
        event_poll_interval_seconds=0.01,
    )
    await server.start()
    try:
        async with connect(_url(server)) as websocket:
            await _receive_type(websocket, "status")
            await websocket.send(
                json.dumps(
                    {
                        "v": 1,
                        "type": "command",
                        "id": "load-1",
                        "action": "program.load",
                        "params": {"name": "nut.ngc"},
                    }
                )
            )
            assert (await _receive_type(websocket, "command.response"))["status"] == "accepted"
            await websocket.send(
                json.dumps(
                    {
                        "v": 1,
                        "type": "command",
                        "id": "start-1",
                        "action": "program.start",
                        "params": {"dry_run": False},
                    }
                )
            )
            assert (await _receive_type(websocket, "command.response"))["status"] == "accepted"
            await asyncio.sleep(0.03)
            control.state = replace(control.state, busy=False, program_state="loaded")
            control.program_line = 3
            event = await _receive_type(websocket, "event")
            ApiSchemaValidator().validate_event(event)
            assert event["name"] == "program_finished"
            assert event["data"] == {"program": "nut.ngc", "line": 3, "total_lines": 3}
    finally:
        await server.close()


async def _tool_change_replay_round_trip(repository_root: Path, tmp_path: Path) -> None:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    control = FakeMachineControl(machine_state(mode="auto", busy=True, program_state="tool_change"))
    control.pending_tool_number = 1
    tool_store = ToolTableStore(tmp_path / "runtime")
    tool_store.replace(
        [
            {
                "tool": 1,
                "pocket": 1,
                "type": "end_mill",
                "length_mm": 12.5,
                "diameter_mm": 6.0,
                "comment": "Schaftfräser 6 mm",
            }
        ]
    )
    commands = MachineCommandService(control, profile, tool_table_store=tool_store)
    commands.drain_events()
    server = StatusWebSocketServer(
        commands,
        ApiSchemaValidator(),
        command_handler=commands,
        host="127.0.0.1",
        port=0,
        rate_hz=20.0,
        event_poll_interval_seconds=0.01,
    )
    await server.start()
    try:
        async with connect(_url(server)) as websocket:
            await _receive_type(websocket, "status")
            event = await _receive_type(websocket, "event")
            ApiSchemaValidator().validate_event(event)
            assert event["name"] == "tool_change_request"
            assert event["requires_ack"] is True
            assert event["data"] == {
                "tool": 1,
                "pocket": 1,
                "type": "end_mill",
                "length_mm": 12.5,
                "diameter_mm": 6.0,
                "comment": "Schaftfräser 6 mm",
            }
    finally:
        await server.close()


def _missing_program() -> ProgramDefinition:
    raise FileNotFoundError


async def _server(
    repository_root: Path,
    control: FakeMachineControl,
    continuous_jog_timeout_seconds: float = 1.0,
) -> tuple[StatusWebSocketServer, MachineCommandService]:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    commands = MachineCommandService(control, profile, continuous_jog_timeout_seconds)
    server = StatusWebSocketServer(
        StaticStatusSource(),
        ApiSchemaValidator(),
        command_handler=commands,
        host="127.0.0.1",
        port=0,
        rate_hz=20.0,
        event_poll_interval_seconds=0.01,
    )
    await server.start()
    return server, commands


def _url(server: StatusWebSocketServer) -> str:
    return f"ws://127.0.0.1:{server.bound_port}/ws"


async def _receive_type(websocket: ClientConnection, message_type: str) -> dict[str, object]:
    while True:
        message = await _receive_json(websocket)
        if message.get("type") == message_type:
            return message


async def _receive_json(websocket: ClientConnection) -> dict[str, object]:
    payload = await asyncio.wait_for(websocket.recv(), timeout=2.0)
    if not isinstance(payload, str):
        message = "The WebSocket did not return a JSON text frame."
        raise AssertionError(message)
    document = json.loads(payload)
    if not isinstance(document, Mapping):
        message = "The WebSocket did not return a JSON object."
        raise AssertionError(message)
    return {str(key): value for key, value in document.items()}
