"""Optionale End-to-End-Prüfung gegen einen installierten LinuxCNC-Simulator."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from websockets.asyncio.client import connect

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import load_profile
from core.simulator import SimulatorRuntime, linuxcnc_available


@pytest.mark.linuxcnc
@pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed")
def test_linuxcnc_status_stream(repository_root: Path, tmp_path: Path) -> None:
    """Der echte Simulator liefert nach dem WebSocket-Connect einen validen Vollstatus."""
    message = asyncio.run(_receive_linuxcnc_status(repository_root, tmp_path))

    ApiSchemaValidator().validate_status(message)
    assert message["full"] is True
    assert message["seq"] == 0


async def _receive_linuxcnc_status(repository_root: Path, tmp_path: Path) -> dict[str, object]:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path / "runtime")
    server = StatusWebSocketServer(
        runtime,
        ApiSchemaValidator(),
        host="127.0.0.1",
        port=0,
        rate_hz=10.0,
    )
    runtime.start()
    try:
        await server.start()
        async with connect(f"ws://127.0.0.1:{server.bound_port}/ws") as websocket:
            message = json.loads(await asyncio.wait_for(websocket.recv(), timeout=5.0))
    finally:
        await server.close()
        runtime.stop()

    if not isinstance(message, dict):
        error_message = "The WebSocket did not return a JSON object."
        raise AssertionError(error_message)
    return message
