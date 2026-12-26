"""Wer den Service im Test besucht: der Bildschirm der Maschine mit seinem Schlüssel (ADR-0028)."""

from __future__ import annotations

import importlib.util
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import ModuleType

from aiohttp import ClientSession
from websockets.asyncio.client import ClientConnection, connect

from api.status_stream import StatusWebSocketServer

ACCESS_KEY = "key-of-the-tests-0123456789-abcdefghijk"


def login(secret: str = ACCESS_KEY, identifier: str = "login") -> str:
    """Die Anmeldung, wie die Oberfläche sie schickt."""
    return json.dumps({"v": 1, "type": "access.authenticate", "id": identifier, "secret": secret})


def websocket_url(server: StatusWebSocketServer) -> str:
    """Die Adresse für Status und Kommandos."""
    return f"ws://127.0.0.1:{server.bound_port}/ws"


async def log_in(websocket: ClientConnection, secret: str = ACCESS_KEY) -> str:
    """Melde eine frische Verbindung an. Zurück kommt der Ausweis für HTTP."""
    await websocket.send(login(secret))
    demand = json.loads(await websocket.recv())
    assert demand["type"] == "access.required"
    response = json.loads(await websocket.recv())
    assert response["status"] == "accepted", response
    return str(response["access_token"])


def load_setup(repository_root: Path) -> ModuleType:
    """Lade das Werkzeug, mit dem root das Zusehen einrichtet."""
    path = repository_root / "deploy" / "configure-lan-access.py"
    specification = importlib.util.spec_from_file_location("configure_lan_access", path)
    assert specification is not None and specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


@asynccontextmanager
async def operator(url: str, **options: object) -> AsyncIterator[ClientConnection]:
    """Verbinde dich wie der Bildschirm der Maschine. Danach beginnt der Status."""
    async with connect(url, **options) as websocket:  # type: ignore[arg-type]
        await log_in(websocket)
        yield websocket


@asynccontextmanager
async def operator_http(url: str) -> AsyncIterator[ClientSession]:
    """Eine HTTP-Sitzung mit gültigem Ausweis, solange der WebSocket dazu besteht."""
    async with connect(url, max_queue=None) as websocket:
        token = await log_in(websocket)
        async with ClientSession(headers={"X-Xorian-Access": token}) as session:
            yield session
