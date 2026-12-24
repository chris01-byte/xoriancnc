"""M12-Tests für service-seitig erzwungene LAN-Rollen."""

from __future__ import annotations

import asyncio
import json
import stat
from pathlib import Path

import pytest
from aiohttp import ClientSession
from websockets.asyncio.client import ClientConnection, connect

from api.access import (
    LanAccessConfig,
    LanAccessError,
    LanAccessPolicy,
    load_lan_access_config,
    make_pin_hash,
)
from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import load_profile
from core.program_store import ProgramStore
from tests.fakes import FakeMachineControl, command_service


def test_wrong_pin_is_delayed_more_after_each_attempt() -> None:
    """Eine falsche PIN erhält keine Rolle und verlangsamt weitere Versuche."""
    delays: list[float] = []

    async def sleep(seconds: float) -> None:
        delays.append(seconds)

    policy = LanAccessPolicy(LanAccessConfig(make_pin_hash("1234")), sleeper=sleep)

    async def attempts() -> None:
        first = await policy.authenticate("192.0.2.7", "operator", "wrong")
        second = await policy.authenticate("192.0.2.7", "operator", "wrong")
        accepted = await policy.authenticate("192.0.2.7", "observer", "1234")
        assert first.accepted is False
        assert second.accepted is False
        assert accepted.accepted is True
        assert accepted.role == "observer"
        assert accepted.token is not None

    asyncio.run(attempts())
    assert delays == [0.25, 0.5]


def test_lan_config_requires_a_private_deploy_file(tmp_path: Path) -> None:
    """Eine LAN-Bindung akzeptiert ausschließlich die private Hash-Datei."""
    path = tmp_path / "lan-access.toml"
    path.write_text(f'[lan_access]\npin_hash = "{make_pin_hash("1234")}"\n', encoding="utf-8")
    path.chmod(0o600)

    config = load_lan_access_config("192.0.2.7", path)

    assert config is not None
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    path.chmod(0o644)
    with pytest.raises(LanAccessError, match="Modus 0600"):
        load_lan_access_config("192.0.2.7", path)


def test_observer_command_is_forbidden_but_localhost_is_operator(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Eine Handcrafted-Command-Frame umgeht die Beobachterrolle nicht."""
    asyncio.run(_observer_and_localhost_round_trip(repository_root, tmp_path))


async def _observer_and_localhost_round_trip(repository_root: Path, tmp_path: Path) -> None:
    policy = LanAccessPolicy(LanAccessConfig(make_pin_hash("1234")))
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    remote_server = StatusWebSocketServer(
        command_service(FakeMachineControl(), profile),
        ApiSchemaValidator(),
        access_policy=policy,
        peer_resolver=lambda _request: "192.0.2.7",
        program_store=ProgramStore(tmp_path / "programs"),
        host="127.0.0.1",
        port=0,
    )
    await remote_server.start()
    try:
        async with connect(_url(remote_server)) as websocket:
            await websocket.send(
                json.dumps(
                    {
                        "v": 1,
                        "type": "access.authenticate",
                        "id": "observer-login",
                        "role": "observer",
                        "pin": "1234",
                    }
                )
            )
            access = await _receive(websocket)
            assert access == {"v": 1, "type": "access.required"}
            ApiSchemaValidator().validate_access(access)
            access = await _receive(websocket)
            ApiSchemaValidator().validate_access_response(access)
            assert access["status"] == "accepted"
            assert access["role"] == "observer"
            token = access["access_token"]
            assert isinstance(token, str)
            status = await _receive(websocket)
            assert status["type"] == "status"
            assert status["data"]["access"] == {"role": "observer", "lan_enabled": True}
            base_url = f"http://127.0.0.1:{remote_server.bound_port}/api/v1/programs"
            async with ClientSession() as http:
                listed = await http.get(base_url, headers={"X-Xorian-Access": token})
                assert listed.status == 200
                assert await listed.json() == {"v": 1, "programs": []}
                denied_http = await http.put(
                    f"{base_url}/observer.ngc",
                    data=b"G21\nM2\n",
                    headers={
                        "X-Xorian-Access": token,
                        "content-type": "text/plain; charset=utf-8",
                    },
                )
                assert denied_http.status == 403
                denied_document = await denied_http.json()
                ApiSchemaValidator().validate_http_error(denied_document)
                assert denied_document["reason"] == "forbidden"
                # Auch einen Entwurf rechnen lassen darf nur, wer bedient.
                draft = await http.post(
                    f"{base_url}/observer.ngc/preview",
                    data=b"G21\nM2\n",
                    headers={
                        "X-Xorian-Access": token,
                        "content-type": "text/plain; charset=utf-8",
                    },
                )
                assert draft.status == 403
            await websocket.send(
                json.dumps(
                    {
                        "v": 1,
                        "type": "command",
                        "id": "manual-enable",
                        "action": "machine.enable",
                        "params": {},
                    }
                )
            )
            rejected = await _receive(websocket)
            assert rejected["status"] == "rejected"
            assert rejected["reason"] == "forbidden"
    finally:
        await remote_server.close()

    localhost_server = StatusWebSocketServer(
        command_service(FakeMachineControl(), profile),
        ApiSchemaValidator(),
        access_policy=policy,
        host="127.0.0.1",
        port=0,
    )
    await localhost_server.start()
    try:
        async with connect(_url(localhost_server)) as websocket:
            status = await _receive(websocket)
            assert status["data"]["access"] == {"role": "operator", "lan_enabled": True}
    finally:
        await localhost_server.close()


async def _receive(websocket: ClientConnection) -> dict[str, object]:
    raw = await asyncio.wait_for(websocket.recv(), timeout=2.0)
    document = json.loads(raw)
    assert isinstance(document, dict)
    return document


def _url(server: StatusWebSocketServer) -> str:
    return f"ws://127.0.0.1:{server.bound_port}/ws"
