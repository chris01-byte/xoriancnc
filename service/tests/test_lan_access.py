"""M12-Tests für service-seitig erzwungene LAN-Rollen."""

from __future__ import annotations

import asyncio
import json
import stat
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from aiohttp import ClientSession
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed

from api.access import (
    LanAccessConfig,
    LanAccessError,
    LanAccessPolicy,
    load_lan_access_config,
    make_pin_hash,
)
from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from core.program_store import ProgramStore
from tests.fakes import FakeService, process_event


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


def test_a_device_cannot_guess_faster_with_more_connections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """# SAFETY: Die Wartezeit nach einer falschen PIN gilt dem Gerät. Mit 32 Verbindungen riete es
    sonst 32-mal so schnell."""
    monkeypatch.setattr("api.access._verify_pin", lambda _pin, _hash: False)
    waiting = most = 0

    async def sleep(_seconds: float) -> None:
        nonlocal waiting, most
        waiting += 1
        most = max(most, waiting)
        await asyncio.sleep(0.01)
        waiting -= 1

    policy = LanAccessPolicy(LanAccessConfig(make_pin_hash("1234")), sleeper=sleep)

    async def attempts() -> None:
        guesses = [policy.authenticate("192.0.2.7", "operator", str(pin)) for pin in range(4)]
        assert not any(result.accepted for result in await asyncio.gather(*guesses))

    asyncio.run(attempts())
    assert most == 1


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


def test_checking_pins_holds_up_nobody_else(monkeypatch: pytest.MonkeyPatch) -> None:
    """# SAFETY: Eine Prüfung dauert 50 ms. In der Ereignisschleife verzögerten 32 Verbindungen
    eines Fremden jeden Stopp um Sekunden."""
    checked: list[str] = []

    def slow(pin: str, _hash: str) -> bool:
        time.sleep(0.05)
        checked.append(pin)
        return pin == "right"

    monkeypatch.setattr("api.access._verify_pin", slow)
    policy = LanAccessPolicy(LanAccessConfig(make_pin_hash("1234")), sleeper=_no_delay)

    async def attempts() -> float:
        stranger = [
            asyncio.create_task(policy.authenticate("192.0.2.7", "operator", "wrong"))
            for _ in range(10)
        ]
        await asyncio.sleep(0)
        operator = asyncio.create_task(policy.authenticate("192.0.2.8", "operator", "right"))
        longest, last = 0.0, time.monotonic()
        while not all(task.done() for task in (*stranger, operator)):
            await asyncio.sleep(0.001)
            longest, last = max(longest, time.monotonic() - last), time.monotonic()
        assert operator.result().accepted
        return longest

    assert asyncio.run(attempts()) < 0.04
    # Ein Gerät hat nur einen Versuch zugleich. Es drängt sich nicht vor alle anderen.
    assert checked.index("right") <= 2


_LOGIN = {"v": 1, "type": "access.authenticate", "id": "login", "role": "operator", "pin": "1234"}


@pytest.mark.parametrize(
    "message",
    [
        json.dumps({"v": 1, "type": "command", "id": "a", "action": "program.stop", "params": {}}),
        json.dumps({"v": 1, "type": "clock.request", "id": "a"}),
        json.dumps({"id": "a"}),
        json.dumps({"tief": [[[[[]]]]]}),
        json.dumps({**_LOGIN, **{f"x{number}": 0 for number in range(100)}}),
        json.dumps(_LOGIN) + " " * 5000,
    ],
    ids=["command", "clock", "nonsense", "nested", "useless login", "endless login"],
)
def test_a_stranger_may_only_log_in(message: str) -> None:
    """# SAFETY: Alles andere zu prüfen kostet Zeit, die jedem Stopp fehlt. Mit 32 Verbindungen
    waren es bis zu 14 s."""

    async def scenario() -> None:
        async with _lan_service() as (server, service):
            async with connect(_url(server)) as websocket:
                await websocket.send(message)
                with pytest.raises(ConnectionClosed) as closed:
                    async with asyncio.timeout(3.0):
                        await _receive(websocket, "command.response")
                assert closed.value.rcvd is not None and closed.value.rcvd.code == 1008
            assert "program.stop" not in service.control.names
            # Die längste erlaubte PIN geht trotzdem durch, auch mit lauter Sonderzeichen.
            async with connect(_url(server)) as websocket:
                await websocket.send(json.dumps({**_LOGIN, "pin": "🔩" * 128}))
                refused = await _receive(websocket, "access.response")
                assert refused["reason"] == "invalid_pin"

    asyncio.run(scenario())


def test_a_second_login_counts_and_repeats_nothing() -> None:
    """Erst beobachten, dann bedienen: Der Status nannte weiter die alte Rolle."""

    async def scenario() -> None:
        async with _lan_service() as (server, service):
            service.control.events = [process_event("linuxcnc_message", "nur einmal", "info")]
            await asyncio.sleep(0.05)
            async with connect(_url(server)) as websocket:
                await websocket.send(json.dumps({**_LOGIN, "role": "observer"}))
                first = await _receive(websocket, "access.response")
                assert (await _receive(websocket, "event"))["message"] == "nur einmal"

                await websocket.send(json.dumps(_LOGIN))
                second = await _receive(websocket, "access.response")
                roles = []
                with suppress(TimeoutError):
                    async with asyncio.timeout(0.5):
                        while True:
                            document = json.loads(await websocket.recv())
                            assert (document["type"], document["full"]) == ("status", False)
                            roles.append(document["data"].get("access", {}).get("role"))
                assert [role for role in roles if role] == ["operator"]
                assert await _may_list_programs(server, second["access_token"])
                assert not await _may_list_programs(server, first["access_token"])
            await asyncio.sleep(0.1)
            assert not await _may_list_programs(server, second["access_token"])

    asyncio.run(scenario())


def test_an_observers_stop_is_never_confirmed() -> None:
    """Der Service führt ihn nicht aus, also darf er ihn auch nicht bestätigen."""

    async def scenario() -> None:
        async with _lan_service() as (server, service), connect(_url(server)) as websocket:
            await websocket.send(json.dumps({**_LOGIN, "role": "observer"}))
            await _receive(websocket, "access.response")
            stop = {"v": 1, "type": "command", "id": "a", "action": "program.stop", "params": {}}
            await websocket.send(json.dumps(stop))
            answer = {"type": "status"}
            async with asyncio.timeout(5.0):
                while answer["type"] == "status":
                    answer = json.loads(await websocket.recv())
            assert (answer["type"], answer["status"]) == ("command.response", "rejected")
            assert "program.stop" not in service.control.names

    asyncio.run(scenario())


def test_observer_command_is_forbidden_but_localhost_is_operator(tmp_path: Path) -> None:
    """# SAFETY: Eine Handcrafted-Command-Frame umgeht die Beobachterrolle nicht."""
    asyncio.run(_observer_and_localhost_round_trip(tmp_path))


async def _observer_and_localhost_round_trip(tmp_path: Path) -> None:
    policy = LanAccessPolicy(LanAccessConfig(make_pin_hash("1234")))
    service = FakeService()
    remote_server = StatusWebSocketServer(
        service,
        ApiSchemaValidator(),
        command_handler=service,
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
            access = await _receive(websocket, "access.required")
            assert access == {"v": 1, "type": "access.required"}
            ApiSchemaValidator().validate_access(access)
            access = await _receive(websocket, "access.response")
            ApiSchemaValidator().validate_access_response(access)
            assert access["status"] == "accepted"
            assert access["role"] == "observer"
            token = access["access_token"]
            assert isinstance(token, str)
            status = await _receive(websocket, "status")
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
            rejected = await _receive(websocket, "command.response")
            assert rejected["status"] == "rejected"
            assert rejected["reason"] == "forbidden"
            assert service.control.names == []
    finally:
        await remote_server.close()

    localhost_server = StatusWebSocketServer(
        FakeService(),
        ApiSchemaValidator(),
        access_policy=policy,
        host="127.0.0.1",
        port=0,
    )
    await localhost_server.start()
    try:
        async with connect(_url(localhost_server)) as websocket:
            status = await _receive(websocket, "status")
            assert status["data"]["access"] == {"role": "operator", "lan_enabled": True}
    finally:
        await localhost_server.close()


async def _no_delay(_seconds: float) -> None:
    """Statt der Bremse nach einer falschen PIN."""


@asynccontextmanager
async def _lan_service() -> AsyncIterator[tuple[StatusWebSocketServer, FakeService]]:
    """Ein Service, der jeden für ein Gerät im Netz hält."""
    service = FakeService()
    with TemporaryDirectory() as directory:
        server = StatusWebSocketServer(
            service,
            ApiSchemaValidator(),
            command_handler=service,
            access_policy=LanAccessPolicy(
                LanAccessConfig(make_pin_hash("1234")), sleeper=_no_delay
            ),
            peer_resolver=lambda _request: "192.0.2.7",
            program_store=ProgramStore(Path(directory)),
            host="127.0.0.1",
            port=0,
            event_poll_interval_seconds=0.01,
        )
        await server.start()
        try:
            yield server, service
        finally:
            await server.close()


async def _may_list_programs(server: StatusWebSocketServer, token: object) -> bool:
    url = f"http://127.0.0.1:{server.bound_port}/api/v1/programs"
    async with ClientSession() as http:
        return (await http.get(url, headers={"X-Xorian-Access": str(token)})).status == 200


async def _receive(websocket: ClientConnection, kind: str) -> dict[str, object]:
    """Liefere die nächste Nachricht dieser Art. Ein Status kann überall dazwischenkommen."""
    async with asyncio.timeout(5.0):
        while (document := json.loads(await websocket.recv()))["type"] != kind:
            pass
    return dict(document)


def _url(server: StatusWebSocketServer) -> str:
    return f"ws://127.0.0.1:{server.bound_port}/ws"
