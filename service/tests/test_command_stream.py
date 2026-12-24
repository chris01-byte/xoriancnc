"""Kommandos und Ereignisse über eine echte WebSocket-Verbindung."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from aiohttp import web
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from core.machine.control import Answer
from core.tool_table import ToolTableStore
from tests.fakes import FakeMachineControl, FakeService, process_event

_JOG = {"axis": "x", "direction": "plus", "velocity_mm_min": 500.0}
_TOOL = {
    "tool": 1,
    "pocket": 1,
    "type": "end_mill",
    "length_mm": 12.5,
    "diameter_mm": 6.0,
    "comment": "Schaftfräser 6 mm",
}


# ---- Ende des Service ----------------------------------------------------------------------------


def test_clients_learn_at_once_that_the_service_ends() -> None:
    """Das Aufräumen dauert Sekunden. So lange stünde sonst „Verbunden, Maschine ein" da."""

    async def scenario() -> None:
        order: list[str] = []

        class SlowService(FakeService):
            """Beendet die Steuerung so gemächlich wie LinuxCNC."""

            async def close(self) -> None:
                order.append("machine stops")
                await asyncio.sleep(0.5)
                order.append("cleaned up")

        server = await _started(SlowService())
        async with connect(_url(server)) as websocket:
            await websocket.recv()
            closing = asyncio.create_task(server.close())
            await asyncio.wait_for(websocket.wait_closed(), 0.3)
            # SAFETY: Das Anhalten wartet auf keinen Client.
            assert order == ["machine stops"]
            # Wer sich jetzt neu verbindet, bekäme gleich wieder Werte, die niemand mehr pflegt.
            with pytest.raises(InvalidStatus):
                await connect(_url(server))
            await closing
        assert order == ["machine stops", "cleaned up"]

    asyncio.run(scenario())


def test_a_clogged_client_delays_neither_the_stop_nor_the_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """# SAFETY: Ein Tablet ohne Empfang darf die Maschine nicht weiterlaufen lassen."""

    async def clogged(*_: object, **__: object) -> bool:
        await asyncio.sleep(30.0)
        return True

    monkeypatch.setattr(web.WebSocketResponse, "close", clogged)

    async def scenario() -> None:
        service = FakeService()
        server = await _started(service)
        async with connect(_url(server)) as websocket:
            await websocket.recv()

            started = time.monotonic()
            closing = asyncio.create_task(server.close())
            await asyncio.sleep(0.05)
            assert service.closed
            await asyncio.wait_for(closing, 10.0)
            # systemd wartet 20 s. Ohne Grenze wären es allein im Webserver 60 s.
            assert time.monotonic() - started < 6.0

    asyncio.run(scenario())


# ---- Kommandos -----------------------------------------------------------------------------------


def test_the_status_comes_first_then_the_answer_to_a_command() -> None:
    service = FakeService()

    async def scenario() -> None:
        async with _connected(service) as websocket:
            initial = await _receive(websocket)
            ApiSchemaValidator().validate_status(initial)
            assert initial["full"] is True

            await _send(websocket, "override-1", "override.set", target="feed", value=90.0)
            assert await _receive_type(websocket, "command.response") == {
                "v": 1,
                "type": "command.response",
                "id": "override-1",
                "status": "accepted",
            }

    asyncio.run(scenario())
    assert service.control.requests[0] == ("override.set", {"target": "feed", "value": 90.0})


def test_an_invalid_command_is_refused_with_its_id() -> None:
    service = FakeService()

    async def scenario() -> None:
        async with _connected(service) as websocket:
            await _send(websocket, "invalid-1", "jog.start", **{**_JOG, "velocity_mm_min": 0})
            response = await _receive_type(websocket, "command.response")
            ApiSchemaValidator().validate_command_response(response)
            assert (response["id"], response["reason"]) == ("invalid-1", "invalid_params")

    asyncio.run(scenario())
    assert "jog.start" not in service.control.names


@pytest.mark.parametrize("action", [["program.stop"], {"a": 1}, 5, None])
def test_an_action_of_any_shape_gets_an_answer(action: object) -> None:
    """Eine Liste trennte die Verbindung, und mit ihr endeten alle Jogs dieses Geräts."""

    async def scenario() -> None:
        async with _connected(FakeService()) as websocket:
            command = {"v": 1, "type": "command", "id": "odd", "action": action, "params": {}}
            await websocket.send(json.dumps(command))
            response = await _receive_type(websocket, "command.response")
            assert (response["id"], response["reason"]) == ("odd", "invalid_params")

    asyncio.run(scenario())


def test_a_stop_never_waits_behind_another_command() -> None:
    """# SAFETY: Das Einschalten kann Sekunden dauern. Stopp und Aus müssen sofort durch."""
    service = FakeService()
    service.control.silent = {"machine.enable"}
    service.control.activity = "off"

    async def scenario() -> None:
        async with _connected(service) as websocket:
            await _send(websocket, "on", "machine.enable")
            await _send(websocket, "off", "machine.disable")

            first = await _receive_type(websocket, "command.response")
            assert (first["id"], first["status"]) == ("off", "accepted")

            service.control.open[0].set_result(Answer("not_executed", "Probe"))
            second = await _receive_type(websocket, "command.response")
            assert (second["id"], second["reason"]) == ("on", "not_executed")

    asyncio.run(scenario())
    assert service.control.names[:2] == ["machine.enable", "machine.disable"]


def test_commands_reach_the_machine_in_the_order_they_were_sent() -> None:
    """# SAFETY: Überholte das Loslassen den eigenen Jog, führe die Achse danach los."""
    service = FakeService()
    service.control.silent = {"jog.start", "jog.renew", "jog.stop"}
    service.control.activity = "jogging"

    async def scenario() -> None:
        async with _connected(service) as websocket:
            for index in range(8):
                await _send(websocket, f"start-{index}", "jog.start", **_JOG)
                await _send(websocket, f"renew-{index}", "jog.renew", axis="x")
                await _send(websocket, f"stop-{index}", "jog.stop", axis="x")
            while len(service.control.requests) < 24:
                await asyncio.sleep(0.01)
            service.control.silent.clear()
            for answer in service.control.open:
                answer.set_result(Answer())

    asyncio.run(scenario())
    assert service.control.names[:24] == ["jog.start", "jog.renew", "jog.stop"] * 8


def test_a_command_that_waited_for_the_service_is_as_old_as_the_wait() -> None:
    """# SAFETY: Hängt der Service, darf ein Schritt nicht Sekunden später losfahren."""

    async def scenario() -> None:
        service = FakeService()
        async with _connected(service) as websocket:
            await _receive_type(websocket, "status")
            pressed_at = time.monotonic()
            pending = asyncio.create_task(_send(websocket, "step", "mdi.execute", line="G0 X1"))
            await asyncio.sleep(0)
            time.sleep(0.5)  # Hier hängt der Service: Niemand liest die Verbindung.
            await pending
            await _receive_type(websocket, "command.response")

            (sent_at,) = service.control.sent_at
            assert sent_at is not None
            assert sent_at - pressed_at < 0.1

    asyncio.run(scenario())


def test_no_client_piles_up_commands_and_none_of_them_holds_up_a_stop() -> None:
    """# SAFETY: Ab 32 offenen Kommandos wartete auch der Stopp derselben Verbindung."""
    service = FakeService()
    service.control.silent = {"override.set"}

    async def scenario() -> None:
        async with _connected(service) as websocket:
            for index in range(500):
                await _send(websocket, f"o{index}", "override.set", target="feed", value=50.0)
            await _send(websocket, "stop", "program.stop")

            refused = 0
            while (answer := await _receive_type(websocket, "command.response"))["id"] != "stop":
                assert answer["reason"] == "busy"
                refused += 1

            assert answer["status"] == "accepted"
            assert service.control.names == ["override.set"] * 32 + ["program.stop"]
            assert refused >= 32
            service.control.silent.clear()
            for waiting in service.control.open:
                waiting.set_result(Answer())

    asyncio.run(scenario())


def test_a_lost_connection_ends_its_jogs_at_once() -> None:
    """# SAFETY: Der Totmann im Maschinenprozess braucht 0,5 s, das hier nicht."""
    service = FakeService()

    async def scenario() -> None:
        server = await _started(service)
        try:
            async with connect(_url(server)) as websocket:
                await _send(websocket, "jog", "jog.start", **_JOG)
                assert (await _receive_type(websocket, "command.response"))["status"] == "accepted"
            await asyncio.sleep(0.05)
            # Vor dem Beenden des Servers prüfen, das verdeckte sonst den Fehler.
            (_, start), (name, stop) = service.control.requests
            assert (name, stop) == ("jog.stop", {"owner": start["owner"]})
        finally:
            await server.close()

    asyncio.run(scenario())


def test_what_has_begun_ends_even_without_a_listener(tmp_path: Path) -> None:
    """# SAFETY: Sonst hätte LinuxCNC die neue Werkzeugtabelle und der Service noch die alte."""
    store = ToolTableStore(tmp_path)
    service = FakeService(tools=store)
    service.control.silent = {"tool.table.update"}

    async def scenario() -> None:
        async with _connected(service) as websocket:
            await _send(websocket, "table", "tool.table.update", tools=[_TOOL])
            while not service.control.open:
                await asyncio.sleep(0.01)
            await websocket.close()
            await asyncio.sleep(0.05)
            service.control.open[0].set_result(Answer())

    asyncio.run(scenario())
    assert [tool.tool for tool in store.snapshot().tools] == [1]


# ---- Ereignisse ----------------------------------------------------------------------------------


def test_every_client_gets_every_event_once() -> None:
    service = FakeService()

    async def scenario() -> None:
        server = await _started(service)
        try:
            async with connect(_url(server)) as first, connect(_url(server)) as second:
                for websocket in (first, second):
                    await _receive_type(websocket, "status")
                service.control.events = [
                    process_event("linuxcnc_message", "joint 0 following error"),
                    process_event(
                        "program_ended",
                        "Programm „nut.ngc“ ist fertig.",
                        "info",
                        {"program": "nut.ngc", "outcome": "finished", "line": 3},
                    ),
                ]
                for websocket in (first, second):
                    names = []
                    for _ in range(2):
                        event = await _receive_type(websocket, "event")
                        ApiSchemaValidator().validate_event(event)
                        names.append(event["name"])
                    assert names == ["error", "program_ended"]
        finally:
            await server.close()

    asyncio.run(scenario())


def test_an_event_against_the_contract_does_not_silence_the_others() -> None:
    service = FakeService()
    service.control.telemetry_events = [{"name": "kaputt"}]

    async def scenario() -> None:
        async with _connected(service) as websocket:
            await asyncio.sleep(0.05)
            service.control.events = [process_event("release_lost", "Probe")]
            assert (await _receive_type(websocket, "event"))["message"] == "Probe"

    asyncio.run(scenario())


def test_an_open_tool_change_is_shown_again_after_a_reload(tmp_path: Path) -> None:
    control = FakeMachineControl("tool_change", program_state="active")
    control.tool_change = {"request": 1, "tool": 1}
    store = ToolTableStore(tmp_path)
    store.replace([_TOOL])
    service = FakeService(control, tools=store)
    service.drain_events()

    async def scenario() -> None:
        async with _connected(service) as websocket:
            event = await _receive_type(websocket, "event")
            ApiSchemaValidator().validate_event(event)
            assert (event["name"], event["requires_ack"]) == ("tool_change_request", True)
            assert event["data"] == _TOOL

    asyncio.run(scenario())


# ---- Handgriffe ----------------------------------------------------------------------------------


async def _started(service: FakeService) -> StatusWebSocketServer:
    server = StatusWebSocketServer(
        service,
        ApiSchemaValidator(),
        command_handler=service,
        host="127.0.0.1",
        port=0,
        rate_hz=20.0,
        event_poll_interval_seconds=0.01,
    )
    await server.start()
    return server


@asynccontextmanager
async def _connected(service: FakeService) -> AsyncIterator[ClientConnection]:
    server = await _started(service)
    try:
        # Manche Tests lesen die Antworten nicht. Ein voller Puffer hielte das Ende 10 s auf.
        async with connect(_url(server), max_queue=None) as websocket:
            yield websocket
    finally:
        await server.close()


def _url(server: StatusWebSocketServer) -> str:
    return f"ws://127.0.0.1:{server.bound_port}/ws"


async def _send(
    websocket: ClientConnection, identifier: str, action: str, **params: object
) -> None:
    command = {"v": 1, "type": "command", "id": identifier, "action": action, "params": params}
    await websocket.send(json.dumps(command))


async def _receive_type(websocket: ClientConnection, message_type: str) -> dict[str, object]:
    while True:
        message = await _receive(websocket)
        if message.get("type") == message_type:
            return message


async def _receive(websocket: ClientConnection) -> dict[str, object]:
    document = json.loads(await asyncio.wait_for(websocket.recv(), timeout=2.0))
    assert isinstance(document, Mapping)
    return dict(document)
