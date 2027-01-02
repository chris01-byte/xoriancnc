"""HTTP-Tests für Kiosk-Bereitschaft und das vom Service ausgelieferte UI."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest
from aiohttp import ClientSession
from websockets.asyncio.client import connect

from api import status_stream
from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from core.machine.control import ControlFailure
from tests.fakes import FakeMachineControl, FakeService
from tests.visitors import ACCESS_KEY, log_in, operator, websocket_url


def test_health_is_ready_only_with_a_running_control() -> None:
    """Startet die Steuerung noch oder ist sie ausgefallen, antwortet Health mit 503 (B-09)."""
    documents = asyncio.run(_health_documents(FakeMachineControl()))
    validator = ApiSchemaValidator()
    for _status, document in documents.values():
        validator.validate_health(document)

    assert documents["connected"][0] == 200
    assert documents["connected"][1]["service"] == "ready"
    assert documents["connected"][1]["cause"] is None
    for state in ("starting", "failed"):
        assert documents[state][0] == 503
        assert documents[state][1]["service"] == "degraded"
        assert documents[state][1]["linuxcnc"] == state
    assert documents["failed"][1]["cause"] == "milltask hat sich beendet."
    # Die Ausgabe von LinuxCNC nennt Pfade und Namen. Health liest jeder ohne Anmeldung.
    assert "geheim" not in str(documents["failed"][1])


def test_health_without_a_readable_activity_is_not_ready() -> None:
    """# SAFETY: Das Update startet nur bei stehender Maschine neu. Ob sie steht, ist unbekannt."""
    source = FakeMachineControl()
    source.unreadable_fields = {"activity"}

    status, document = asyncio.run(_health_documents(source))["connected"]

    ApiSchemaValidator().validate_health(document)
    assert (status, document["activity"]) == (503, "failed")
    assert document["cause"] == "Der Status ließ sich nicht lesen."


def test_health_does_not_answer_with_old_values() -> None:
    """# SAFETY: Hängt die Überwachung, sagt „in Ruhe" nichts mehr. Ein Update hielte sich daran."""

    async def scenario() -> tuple[int, int]:
        service = FakeService()
        server = StatusWebSocketServer(service, ApiSchemaValidator(), access_key=ACCESS_KEY, port=0)
        await server.start()
        try:
            url = f"http://127.0.0.1:{server.bound_port}/api/v1/health"
            async with ClientSession() as client:
                service.frozen_since = time.monotonic() - 1.0
                recent = (await client.get(url)).status
                service.frozen_since = time.monotonic() - 2.1
                return recent, (await client.get(url)).status
        finally:
            await server.close()

    assert asyncio.run(scenario()) == (200, 503)


@pytest.mark.parametrize(
    ("direction", "rpm", "turns"),
    [
        ("stopped", 0.0, False),
        ("stopped", None, False),  # Ohne Messwert zählt, dass sie ausgeschaltet ist.
        ("stopped", 900.0, True),
        ("forward", None, True),
        ("reverse", 0.0, True),
    ],
    ids=["stands", "nobody measures", "runs down", "switched on", "about to start"],
)
def test_health_says_whether_the_spindle_turns(
    direction: str, rpm: float | None, turns: bool
) -> None:
    """# SAFETY: Beim Fräsen von Hand ruht die Maschine zwischen zwei Schritten, sie aber nicht."""
    source = FakeMachineControl()
    source.spindle_direction = direction
    source.measured = {"rpm_actual": rpm, "stale": False}
    status, document = asyncio.run(_health_documents(source))["connected"]
    assert (status, document["activity"], document["spindle_turns"]) == (200, "idle", turns)


def test_a_spindle_nobody_can_read_counts_as_turning() -> None:
    source = FakeMachineControl()
    source.unreadable_fields = {"spindle"}
    document = asyncio.run(_health_documents(source))["connected"][1]
    assert (document["activity"], document["spindle_turns"]) == ("idle", True)


def test_health_counts_the_windows_that_could_stop_the_machine() -> None:
    """# SAFETY: Daran merkt der Kiosk, dass sein Fenster abgestürzt ist, und öffnet es neu."""

    async def scenario() -> list[int]:
        server = StatusWebSocketServer(
            FakeService(), ApiSchemaValidator(), access_key=ACCESS_KEY, port=0
        )
        await server.start()
        address = f"http://127.0.0.1:{server.bound_port}/api/v1/health"
        try:
            async with ClientSession() as http:

                async def windows() -> int:
                    return int((await (await http.get(address)).json())["operators"])

                seen = [await windows()]
                # Wer sich nicht angemeldet hat, zählt nicht. Er könnte nichts anhalten.
                async with connect(websocket_url(server)):
                    async with operator(websocket_url(server)):
                        seen.append(await windows())
                    while await windows() > 0:
                        await asyncio.sleep(0)
                return seen
        finally:
            await server.close()

    assert asyncio.run(asyncio.wait_for(scenario(), 10)) == [0, 1]


def test_health_knows_the_screen_of_the_machine() -> None:
    """# SAFETY: Ein Update verließe sich sonst auf irgendein zweites Fenster, und der Bildschirm
    der Maschine bliebe leer."""

    async def scenario() -> None:
        server = StatusWebSocketServer(
            FakeService(), ApiSchemaValidator(), access_key=ACCESS_KEY, port=0
        )
        await server.start()
        address = f"http://127.0.0.1:{server.bound_port}/api/v1/health"
        try:
            async with ClientSession() as http:

                async def seen() -> tuple[int, bool]:
                    health = await (await http.get(address)).json()
                    return health["operators"], health["has_screen"]

                async with operator(websocket_url(server)):
                    assert await seen() == (1, False)
                    agent = "Mozilla/5.0 (X11; Linux x86_64) Chrome/134.0.0.0 XorianScreen"
                    async with connect(websocket_url(server), user_agent_header=agent) as screen:
                        assert await seen() == (1, False), "Noch nicht angemeldet."
                        await log_in(screen)
                        assert await seen() == (2, True)
        finally:
            await server.close()

    asyncio.run(asyncio.wait_for(scenario(), 10))


def test_health_does_not_count_a_window_that_hangs(monkeypatch: pytest.MonkeyPatch) -> None:
    """# SAFETY: Ein eingefrorenes Fenster blieb bis zu drei Minuten verbunden. So lange stand es am
    Bildschirm, nahm kein „Stopp“ an, und der Kiosk öffnete kein neues."""
    monkeypatch.setattr(status_stream, "_SILENT_AFTER_SECONDS", 0.3)

    async def scenario() -> None:
        server = StatusWebSocketServer(
            FakeService(), ApiSchemaValidator(), access_key=ACCESS_KEY, port=0
        )
        await server.start()
        address = f"http://127.0.0.1:{server.bound_port}/api/v1/health"
        try:
            async with ClientSession() as http, operator(websocket_url(server)) as window:

                async def windows() -> int:
                    return int((await (await http.get(address)).json())["operators"])

                assert await windows() == 1
                while await windows() > 0:
                    await asyncio.sleep(0.02)
                # Verbunden ist es noch. Meldet es sich wieder, zählt es auch wieder.
                for number in range(10):
                    await window.send(json.dumps({"v": 1, "type": "clock.request", "id": "a"}))
                    while json.loads(await window.recv())["type"] != "clock.response":
                        pass
                    assert await windows() == 1, number
                    await asyncio.sleep(0.05)
        finally:
            await server.close()

    asyncio.run(asyncio.wait_for(scenario(), 10))


def test_service_hosts_ui_index_and_asset_from_the_same_port(tmp_path: Path) -> None:
    """Der Produktions-Build braucht weder Vite noch einen zweiten Netzwerk-Port."""
    asyncio.run(_static_files_are_served(tmp_path))


async def _health_documents(
    source: FakeMachineControl,
) -> dict[str, tuple[int, dict[str, object]]]:
    documents: dict[str, tuple[int, dict[str, object]]] = {}
    server = StatusWebSocketServer(
        FakeService(source), ApiSchemaValidator(), access_key=ACCESS_KEY, port=0
    )
    await server.start()
    try:
        base_url = f"http://127.0.0.1:{server.bound_port}/api/v1/health"
        async with ClientSession() as session:
            for state in ("connected", "starting", "failed"):
                source.control_state = state
                if state == "failed":
                    source.control_failure = ControlFailure(
                        "milltask hat sich beendet.", ("/home/geheim/run",)
                    )
                response = await session.get(base_url)
                documents[state] = (response.status, await response.json())
    finally:
        await server.close()
    return documents


async def _static_files_are_served(tmp_path: Path) -> None:
    ui_directory = tmp_path / "dist"
    assets_directory = ui_directory / "assets"
    assets_directory.mkdir(parents=True)
    (ui_directory / "index.html").write_text("<main>XorianCNC</main>", encoding="utf-8")
    (assets_directory / "app.js").write_text("console.log('xorian');", encoding="utf-8")
    server = StatusWebSocketServer(
        FakeService(),
        ApiSchemaValidator(),
        access_key=ACCESS_KEY,
        port=0,
        static_directory=ui_directory,
    )
    await server.start()
    try:
        base_url = f"http://127.0.0.1:{server.bound_port}"
        async with ClientSession() as session:
            index = await session.get(f"{base_url}/")
            asset = await session.get(f"{base_url}/assets/app.js")
            health = await session.get(f"{base_url}/api/v1/health")
            assert index.status == 200
            assert await index.text() == "<main>XorianCNC</main>"
            assert index.headers["Cache-Control"] == "no-cache"
            assert asset.status == 200
            assert await asset.text() == "console.log('xorian');"
            assert asset.headers["Cache-Control"] == "public, max-age=31536000, immutable"
            assert health.status == 200
    finally:
        await server.close()
