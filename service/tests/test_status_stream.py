"""WebSocket-Test für volle und Delta-Statusnachrichten."""

from __future__ import annotations

import asyncio
import json

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedError

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from core.machine.control import NO_RELEASE


class ChangingStatusSource:
    """Kleine Statusquelle, die nur die Position pro Poll verändert."""

    def __init__(self) -> None:
        self._position_x = 0.0

    def snapshot(self) -> dict[str, object]:
        """Liefere einen vollständigen, gültigen Status."""
        position_x = self._position_x
        self._position_x += 1.0
        return {
            "machine_state": "off",
            "mode": "manual",
            "busy": False,
            "homed": {"x": False, "y": False, "z": False},
            "position": {
                "machine": {"x": position_x, "y": 0.0, "z": 0.0},
                "work": {"x": position_x, "y": 0.0, "z": 0.0},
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


class IncompleteSecondStatusSource:
    """Liefert nach einem vollständigen Status einen unvollständigen Schnappschuss."""

    def __init__(self) -> None:
        self._source = ChangingStatusSource()
        self._calls = 0

    def snapshot(self) -> dict[str, object]:
        """Simuliere einen fehlerhaften Rohstatus nach der ersten Nachricht."""
        self._calls += 1
        status = self._source.snapshot()
        if self._calls == 2:
            status.pop("position")
        return status


def test_status_websocket_sends_schema_valid_full_and_delta_messages() -> None:
    """Eine Verbindung erhält zuerst full und danach eine vollständige Delta-Teilstruktur."""
    first, second = asyncio.run(_receive_two_messages())
    validator = ApiSchemaValidator()

    validator.validate_status(first)
    validator.validate_status(second)
    assert first["full"] is True
    assert first["seq"] == 0
    assert second["full"] is False
    assert second["seq"] == 1
    assert second["data"] == {
        "position": {
            "machine": {"x": 1.0, "y": 0.0, "z": 0.0},
            "work": {"x": 1.0, "y": 0.0, "z": 0.0},
            "dtg": {"x": 0.0, "y": 0.0, "z": 0.0},
        }
    }


def test_status_websocket_rejects_an_incomplete_later_snapshot() -> None:
    """Ein fehlerhafter Vollstatus darf nicht als leeres Delta verborgen werden."""
    first = asyncio.run(_receive_first_then_invalid_status())

    assert first["full"] is True
    assert first["seq"] == 0


async def _receive_two_messages() -> tuple[dict[str, object], dict[str, object]]:
    source = ChangingStatusSource()
    server = StatusWebSocketServer(
        source,
        ApiSchemaValidator(),
        host="127.0.0.1",
        port=0,
        rate_hz=20.0,
    )
    await server.start()
    try:
        async with connect(f"ws://127.0.0.1:{server.bound_port}/ws") as websocket:
            first = json.loads(await asyncio.wait_for(websocket.recv(), timeout=2.0))
            second = json.loads(await asyncio.wait_for(websocket.recv(), timeout=2.0))
    finally:
        await server.close()

    if not isinstance(first, dict) or not isinstance(second, dict):
        message = "The WebSocket did not return JSON objects."
        raise AssertionError(message)
    return first, second


async def _receive_first_then_invalid_status() -> dict[str, object]:
    server = StatusWebSocketServer(
        IncompleteSecondStatusSource(),
        ApiSchemaValidator(),
        host="127.0.0.1",
        port=0,
        rate_hz=20.0,
    )
    await server.start()
    try:
        async with connect(f"ws://127.0.0.1:{server.bound_port}/ws") as websocket:
            first = json.loads(await asyncio.wait_for(websocket.recv(), timeout=2.0))
            with pytest.raises(ConnectionClosedError):
                await asyncio.wait_for(websocket.recv(), timeout=2.0)
    finally:
        await server.close()

    if not isinstance(first, dict):
        message = "The WebSocket did not return a JSON object."
        raise AssertionError(message)
    return first
