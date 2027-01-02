"""Kommandos und Ereignisse über eine echte WebSocket-Verbindung."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import socket
import threading
import time
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from aiohttp import web
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from core.commands import accepted_response
from core.events import new_event
from core.machine.control import Answer
from core.operation_log import LOGGER_NAME
from core.tool_table import ToolTableStore
from tests.fakes import FakeMachineControl, FakeService, process_event
from tests.visitors import ACCESS_KEY, login, operator
from tests.visitors import websocket_url as _url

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
        looked = asyncio.Event()

        class SlowService(FakeService):
            """Beendet die Steuerung so gemächlich wie LinuxCNC."""

            async def close(self) -> None:
                order.append("machine stops")
                await looked.wait()
                order.append("cleaned up")

        server = await _started(SlowService())
        async with operator(_url(server)) as websocket:
            await websocket.recv()
            closing = asyncio.create_task(server.close())
            await asyncio.wait_for(websocket.wait_closed(), 3.0)
            # SAFETY: Das Anhalten wartet auf keinen Client.
            assert order == ["machine stops"]
            # Wer sich jetzt neu verbindet, bekäme gleich wieder Werte, die niemand mehr pflegt.
            with pytest.raises(InvalidStatus):
                await connect(_url(server))
            looked.set()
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
        async with operator(_url(server)) as websocket:
            await websocket.recv()

            started = time.monotonic()
            closing = asyncio.create_task(server.close())
            # So lange, wie der Abschied dauert (1 s), darf keine Achse weiterfahren.
            await _until(lambda: service.closed, 0.8)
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
            assert sent_at - pressed_at < 0.4

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("mdi.execute", {"line": "G0 X1"}),
        ("jog.start", _JOG),
        ("jog.renew", {"axis": "x"}),
        ("tool_change.confirm", {"event_id": "eins", "tool": 1}),
        ("control.restart", {}),
    ],
)
def test_nothing_starts_that_was_pressed_in_front_of_old_values(
    action: str, params: dict[str, object]
) -> None:
    """# SAFETY: Die Sperre der Oberfläche genügt nicht. Vielleicht war das Kommando selbst
    sekundenlang im Netz unterwegs, oder ihre Uhr steht."""
    service = FakeService()

    async def scenario() -> None:
        async with _connected(service) as websocket:
            await _send(websocket, "old", action, seen_seconds_ago=2.1, **params)
            old = await _receive_type(websocket, "command.response")
            assert (old["status"], old["reason"]) == ("rejected", "not_executed")
            assert _names_a_delay("2,1 s alt", old["message"])

    asyncio.run(scenario())
    assert service.control.names in ([], ["jog.stop"])


def test_a_time_from_before_the_reboot_is_no_fresh_one() -> None:
    """# SAFETY: Die Uhr des Rechners beginnt mit jedem Einschalten neu. Alt sähe dann neu aus."""
    service = FakeService()

    async def scenario() -> None:
        async with _connected(service) as websocket:
            await _send(websocket, "old", "jog.start", seen_seconds_ago=-3600.0, **_JOG)
            old = await _receive_type(websocket, "command.response")
            assert (old["status"], old["reason"]) == ("rejected", "not_executed")
            assert "von vor dem Neustart" in str(old["message"])
            await _send(websocket, "stop", "program.stop", seen_seconds_ago=-3600.0)
            assert (await _receive_type(websocket, "command.response"))["status"] == "accepted"
            assert service.control.names == ["program.stop"]

    asyncio.run(scenario())


def test_a_held_jog_needs_a_fast_line() -> None:
    """# SAFETY: Hinter einer trägen Leitung kommen Erneuerungen auch nach dem Loslassen noch an, so
    spät wie der Stopp selbst. Im Versuch fuhr eine Achse 1,9 s und 90 mm weiter."""
    service = FakeService()

    async def scenario() -> None:
        async with _connected(service) as websocket:
            for action, params in (("jog.start", _JOG), ("jog.renew", {"axis": "x"})):
                await _send(websocket, action, action, seen_seconds_ago=0.6, **params)
                late = await _receive_type(websocket, "command.response")
                assert (late["status"], late["reason"]) == ("rejected", "not_executed")
                assert _names_a_delay("zu langsam für gehaltenes Joggen (0,6 s)", late["message"])
            # Ein Schritt endet von selbst. Für ihn genügt eine solche Leitung.
            step = {**_JOG, "distance_mm": 1.0}
            await _send(websocket, "step", "jog.increment", seen_seconds_ago=0.6, **step)
            assert (await _receive_type(websocket, "command.response"))["status"] == "accepted"

    asyncio.run(scenario())
    assert service.control.names[0] == "jog.increment"


def test_a_late_press_on_resume_never_skips_the_next_pause() -> None:
    """# SAFETY: Hinter einer trägen Leitung tat sich nichts, also hielt der Bediener noch einmal.
    Das zweite Kommando kam erst beim nächsten ``M0`` an, und das Programm lief darüber hinweg."""
    service = FakeService(FakeMachineControl("program_paused", program_state="active"))

    async def scenario() -> None:
        async with _connected(service) as websocket:
            await _send(websocket, "late", "program.resume", seen_seconds_ago=0.6)
            late = await _receive_type(websocket, "command.response")
            assert (late["status"], late["reason"]) == ("rejected", "not_executed")
            sentence = "zu langsam (0,6 s). Das Programm geht nicht weiter"
            assert _names_a_delay(sentence, late["message"])
            assert service.control.names == []
            assert await _is_accepted_in_time(websocket, "program.resume", 0.4)
            assert service.control.names == ["program.resume"]

    asyncio.run(scenario())


def test_a_late_confirmation_does_not_meet_a_hand_that_went_back_in(tmp_path: Path) -> None:
    """# SAFETY: Wer bestätigt und nichts geschehen sieht, greift noch einmal hin. Kommt die
    Bestätigung erst dann an, laufen Spindel und Achsen über seiner Hand an."""
    service = FakeService(
        FakeMachineControl("tool_change", program_state="active"), tools=ToolTableStore(tmp_path)
    )
    service.control.tool_change = {"request": 1, "tool": 0}
    service.drain_events()
    change = {"event_id": service.snapshot()["pending"][0]["event_id"], "tool": 0}  # type: ignore[index]

    async def scenario() -> None:
        async with _connected(service) as websocket:
            await _send(websocket, "late", "tool_change.confirm", seen_seconds_ago=0.6, **change)
            late = await _receive_type(websocket, "command.response")
            assert (late["status"], late["reason"]) == ("rejected", "not_executed")
            sentence = "zu langsam (0,6 s). Der Wechsel ist nicht bestätigt"
            assert _names_a_delay(sentence, late["message"])
            assert service.control.names == []
            assert await _is_accepted_in_time(websocket, "tool_change.confirm", 0.4, **change)
            assert service.control.names == ["tool_change.confirm"]

            # Der Maschinenprozess gibt ihr noch einmal 0,5 s. Auch die zählen ab der Anzeige.
            sent_at = service.control.sent_at[-1]
            assert sent_at is not None and time.monotonic() - sent_at >= 0.2

    asyncio.run(scenario())


@pytest.mark.parametrize(("seen_seconds_ago", "counts_from"), [(0.1, 0.0), (0.4, 0.2)])
def test_a_held_jog_counts_from_what_the_operator_saw(
    seen_seconds_ago: float, counts_from: float
) -> None:
    """# SAFETY: Eine Erneuerung, die lange unterwegs war, verlängerte ihn sonst um die ganze Frist.
    An einer guten Leitung zählt weiter die Ankunft."""
    service = FakeService()

    async def scenario() -> None:
        async with _connected(service) as websocket:
            attempts = []
            for number in range(5):
                await asyncio.sleep(0.4)  # Ruhe davor ist kein Hänger des Service.
                pressed_at = time.monotonic()
                started = {"seen_seconds_ago": seen_seconds_ago, **_JOG}
                await _send(websocket, f"jog-{number}", "jog.start", **started)
                await _receive_type(websocket, "command.response")
                counted = [at for at in service.control.sent_at if at is not None]
                attempts.append((pressed_at, counted, time.monotonic()))
                # Auf der Leitung stehen ganze Millisekunden.
                earliest, latest = pressed_at - 0.001, time.monotonic() + 0.001
                if counted and earliest <= counted[-1] + counts_from <= latest:
                    return
            # Nur auf einem Rechner, der gerade stockt, zählt der Service vorsichtshalber früher.
            pytest.fail(f"Fünfmal nacheinander falsch gezählt: {attempts}")

    asyncio.run(scenario())


def test_the_service_tells_its_time_on_the_clock_of_the_status() -> None:
    """# SAFETY: Daran misst die Oberfläche, wie alt ihre Werte höchstens sind."""

    async def scenario() -> None:
        async with _connected(FakeService()) as websocket:
            asked = time.monotonic()
            question = {"v": 1, "type": "clock.request", "id": "wie spät"}
            ApiSchemaValidator().validate_clock_request(question)
            await websocket.send(json.dumps(question))
            answer = await _receive_type(websocket, "clock.response")
            ApiSchemaValidator().validate_clock_response(answer)
            assert answer["id"] == "wie spät"
            now = answer["now"]
            assert isinstance(now, int)
            assert asked * 1000 - 1 <= now <= time.monotonic() * 1000 + 1

    asyncio.run(scenario())


def test_a_late_answer_makes_the_values_older_never_newer() -> None:
    """# SAFETY: Genannt wird, wann die Frage ankam, nicht wann die Antwort hinausgeht."""
    service = FakeService()

    async def scenario() -> None:
        async with _connected(service) as websocket:
            await websocket.send(json.dumps({"v": 1, "type": "clock.request", "id": "a"}))
            await asyncio.sleep(0.05)
            arrived = time.monotonic()
            await asyncio.sleep(0.4)  # So lange liest das Gerät nichts.
            answer = await _receive_type(websocket, "clock.response")
            assert answer["now"] <= arrived * 1000

    asyncio.run(scenario())


def test_a_stop_is_confirmed_before_the_axes_stand() -> None:
    """Die Oberfläche meldete „nicht zugestellt", während die Maschine längst bremste."""
    service = FakeService()
    service.control.silent = {"program.stop"}

    async def scenario() -> None:
        async with _connected(service) as websocket:
            await _send(websocket, "stop", "program.stop")
            receipt = await _receive_type(websocket, "command.received")
            ApiSchemaValidator().validate_command_receipt(receipt)
            assert receipt["id"] == "stop"
            service.control.open[0].set_result(Answer())
            assert (await _receive_type(websocket, "command.response"))["status"] == "accepted"
            # Alles andere hat genau eine Antwort.
            await _send(websocket, "table", "tool.table.get")
            assert (await _next_but_status(websocket))["type"] == "command.response"

    asyncio.run(scenario())


def test_not_even_stops_pile_up_without_end() -> None:
    """Ein klemmender Knopf schickte sonst Tausende, und jeder belegte Speicher, bis alles steht."""
    service = FakeService()
    service.control.silent = {"program.stop"}

    async def scenario() -> None:
        async with _connected(service) as websocket:
            for number in range(300):
                await _send(websocket, f"stop-{number}", "program.stop")
            await _until(lambda: len(service.control.open) > 32)
            await asyncio.sleep(0.3)
            assert len(service.control.open) < 100
            # SAFETY: Verloren geht keiner, die übrigen warten nur.
            service.control.silent.clear()
            for answer in service.control.open:
                answer.set_result(Answer())
            await _until(lambda: service.control.names.count("program.stop") == 300)

    asyncio.run(scenario())


def test_a_resent_stop_stops_only_once() -> None:
    """# SAFETY: Ging nur die Antwort verloren, brach der zweite 10 s später das Programm ab, das
    inzwischen jemand anders gestartet hatte."""
    service = FakeService()

    async def stop(websocket: ClientConnection, identifier: str, **more: object) -> object:
        command = {"v": 1, "type": "command", "id": identifier, "action": "program.stop"}
        await websocket.send(json.dumps({**command, "params": {}, **more}))
        return (await _receive_type(websocket, "command.response"))["status"]

    async def scenario() -> None:
        server = await _started(service)
        try:
            async with operator(_url(server)) as websocket:
                assert await stop(websocket, "a") == "accepted"
            async with operator(_url(server)) as websocket:
                assert await stop(websocket, "a", resent=True) == "accepted"
                assert service.control.names.count("program.stop") == 1

                # Einen, den der Service nie bekam, führt er aus.
                assert await stop(websocket, "b", resent=True) == "accepted"
                assert service.control.names.count("program.stop") == 2
                # Dieselbe Kennung allein sagt nichts: Mancher schickt immer dieselbe.
                assert await stop(websocket, "b") == "accepted"
                assert service.control.names.count("program.stop") == 3
                # Und einer, der nicht gewirkt hat, muss es noch einmal versuchen.
                service.control.answers["program.stop"] = Answer("not_executed", "Probe")
                assert await stop(websocket, "c") == "rejected"
                del service.control.answers["program.stop"]
                assert await stop(websocket, "c", resent=True) == "accepted"
                assert service.control.names.count("program.stop") == 5
        finally:
            await server.close()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("device", "action"),
    [("127.0.0.2", "program.stop"), ("127.0.0.1", "machine.disable")],
    ids=["another device", "another command"],
)
def test_the_same_id_alone_does_not_make_a_stop_done(device: str, action: str) -> None:
    """# SAFETY: Ohne HTTPS zählten die Seiten ihre Kommandos: 1, 2, 3, auf jedem Gerät und nach
    jedem Neuladen von vorn. Ein nachgeholter Stopp galt damit als ausgeführt, und nichts hielt an.
    """
    service = FakeService()

    async def send(server: StatusWebSocketServer, device: str, **command: object) -> None:
        async with operator(_url(server), local_addr=(device, 0)) as websocket:
            await websocket.send(
                json.dumps({"v": 1, "type": "command", "id": "1", "params": {}, **command})
            )
            assert (await _receive_type(websocket, "command.response"))["status"] == "accepted"

    async def scenario() -> None:
        server = await _started(service)
        try:
            await send(server, "127.0.0.1", action="program.stop")
            await send(server, device, action=action, resent=True)
            stops = [name for name in service.control.names if name != "jog.stop"]
            assert stops == ["program.stop", action]
        finally:
            await server.close()

    asyncio.run(scenario())


def test_a_resent_stop_waits_for_the_first_one() -> None:
    """Solange der erste noch bremst, gibt es nichts zu wiederholen."""
    service = FakeService()
    service.control.silent = {"program.stop"}
    again = {"v": 1, "type": "command", "id": "a", "action": "program.stop", "params": {}}

    async def scenario() -> None:
        async with _connected(service) as websocket:
            await _send(websocket, "a", "program.stop")
            await websocket.send(json.dumps({**again, "resent": True}))
            await _until(lambda: bool(service.control.names))
            await asyncio.sleep(0.1)
            assert service.control.names == ["program.stop"]
            service.control.open[0].set_result(Answer())
            for _ in range(2):
                answer = await _receive_type(websocket, "command.response")
                assert (answer["id"], answer["status"]) == ("a", "accepted")

    asyncio.run(scenario())


_JUNK: list[dict[str, object]] = [
    *({"seen_at": value} for value in (None, -5, 12.5, 10**400, "gestern")),
    {"v": 2},
    {"later": "ein Feld, das es heute noch nicht gibt"},
    {"params": {"axis": "x", "why": "Angst"}},
]


@pytest.mark.parametrize("action", ["program.stop", "machine.disable", "jog.stop"])
def test_a_stop_never_fails_because_of_a_field_it_does_not_need(action: str) -> None:
    """# SAFETY: Er wurde abgelehnt und nicht ausgeführt, weil ``seen_at`` keine Zahl war."""
    service = FakeService()
    stop = {"v": 1, "type": "command", "id": "stop", "action": action, "params": {"axis": "x"}}

    async def scenario() -> None:
        async with _connected(service) as websocket:
            for number, junk in enumerate(_JUNK, 1):
                await websocket.send(json.dumps({**stop, **junk}))
                answer = await _receive_type(websocket, "command.response")
                assert (junk, answer["status"]) == (junk, "accepted")
                assert len(service.control.names) == number

    asyncio.run(scenario())


def test_no_way_to_write_a_time_avoids_the_check() -> None:
    """# SAFETY: ``3000.0`` ist für das Schema eine ganze Zahl, für Python nicht. So geschrieben
    galten Sekunden alte Werte als aktuell."""
    service = FakeService()

    async def scenario() -> None:
        async with _connected(service) as websocket:
            command = {"v": 1, "type": "command", "id": "old", "action": "mdi.execute"}
            command["params"] = {"line": "G0 X1"}
            for seen_at, reason in ((0.0, "not_executed"), (10**400, "invalid_params")):
                await websocket.send(json.dumps({**command, "seen_at": seen_at}))
                answer = await _receive_type(websocket, "command.response")
                assert (answer["status"], answer["reason"]) == ("rejected", reason)

    asyncio.run(scenario())
    assert "mdi.execute" not in service.control.names


@pytest.mark.parametrize(
    ("action", "params"),
    [("program.stop", {}), ("machine.disable", {}), ("jog.stop", {"axis": "x"})],
)
def test_a_stop_never_comes_too_late(action: str, params: dict[str, object]) -> None:
    """# SAFETY: Gerade wenn die Anzeige hängt, muss er gehen."""

    async def scenario() -> None:
        async with _connected(service := FakeService()) as websocket:
            await _send(websocket, "stop", action, seen_seconds_ago=3600.0, **params)
            assert (await _receive_type(websocket, "command.response"))["status"] == "accepted"
            assert service.control.names == [action]

    asyncio.run(scenario())


def test_values_up_to_two_seconds_old_are_good_enough() -> None:
    async def scenario() -> None:
        async with _connected(FakeService()) as websocket:
            assert await _is_accepted_in_time(websocket, "mdi.execute", 1.8, line="G0 X1")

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
            async with operator(_url(server)) as websocket:
                await _send(websocket, "jog", "jog.start", **_JOG)
                assert (await _receive_type(websocket, "command.response"))["status"] == "accepted"
            # Vor dem Beenden des Servers prüfen, das verdeckte sonst den Fehler.
            await _until(lambda: len(service.control.requests) > 1)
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
            seen = store.snapshot().checksum
            await _send(websocket, "table", "tool.table.update", tools=[_TOOL], based_on=seen)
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
            async with operator(_url(server)) as first, operator(_url(server)) as second:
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
                    assert names == ["message", "program_ended"]
        finally:
            await server.close()

    asyncio.run(scenario())


def test_an_event_against_the_contract_keeps_its_text_and_silences_no_other() -> None:
    """Ein Fehlercode von -1 beendete die Verteilung für immer (B-34)."""
    service = FakeService()
    code = {"code": -1, "text": "Probe"}
    service.control.telemetry_events = [
        new_event("spindle_drive_fault", "error", "Umrichterfehler -1", code),
        new_event("message", "info", "Zahl", {"wert": float("nan")}),
        {"name": "kaputt"},
        new_event("message", "info", "danach"),
    ]

    async def scenario() -> None:
        async with _connected(service) as websocket:
            events = [await _receive_type(websocket, "event") for _ in range(4)]
            for event in events:
                ApiSchemaValidator().validate_event(event)
            assert [(event["name"], event["severity"]) for event in events] == [
                ("message", "error"),
                ("message", "info"),
                ("message", "warning"),
                ("message", "info"),
            ]
            assert [event["message"] for event in events] == [
                "Umrichterfehler -1",
                "Zahl",
                "Eine Meldung war unlesbar, siehe Protokoll.",
                "danach",
            ]

    asyncio.run(scenario())


def test_who_connects_gets_the_last_fifty_messages() -> None:
    """Ohne verbundenes Gerät verschwanden sie, auch die über einen Ausfall (B-33)."""
    service = FakeService()

    async def scenario() -> None:
        server = await _started(service)
        try:
            service.control.events = _notes(60)
            await _until(lambda: not service.control.events)
            for _ in range(100):
                await asyncio.sleep(0)  # Je Umlauf der Schleife hält der Service eine fest.
            async with operator(_url(server)) as websocket:
                assert (await _receive(websocket))["type"] == "status"
                first = [await _receive_type(websocket, "event") for _ in range(50)]
                service.control.events = [process_event("linuxcnc_message", "neu", "info")]
                first.append(await _receive_type(websocket, "event"))
            assert [event["message"] for event in first] == [
                *(f"Zeile {number}" for number in range(11, 61)),
                "neu",
            ]
            assert [event["number"] for event in first] == list(range(11, 62))

            # Wer sich neu verbindet, erkennt daran, was er schon kennt.
            async with operator(_url(server)) as websocket:
                again = [await _receive_type(websocket, "event") for _ in range(50)]
            assert again == first[1:]
        finally:
            await server.close()

    asyncio.run(scenario())


def test_an_error_while_reading_the_events_does_not_end_the_distribution() -> None:
    """# SAFETY: Holt niemand die Meldungen von LinuxCNC ab, bleibt es irgendwann stehen."""
    service = FakeService()
    drain, failures = service.drain_events, iter([RuntimeError("Probe")] * 3)

    def failing_at_first() -> list[dict[str, object]]:
        for error in failures:
            raise error
        return drain()

    service.drain_events = failing_at_first  # type: ignore[method-assign]
    service.control.events = _notes(1)

    async def scenario() -> None:
        async with _connected(service) as websocket:
            assert (await _receive_type(websocket, "event"))["message"] == "Zeile 1"

    asyncio.run(scenario())


# ---- Mehrere Geräte ------------------------------------------------------------------------------


def test_a_device_that_reads_nothing_holds_up_nobody() -> None:
    """# SAFETY: Ein Tablet im Standby genügte, und kein Gerät bekam noch eine Meldung (B-33)."""
    service = FakeService()

    async def scenario() -> None:
        server = await _started(service)
        silent = _silent_device(server)
        try:
            async with operator(_url(server), max_queue=None) as websocket:
                await _receive_type(websocket, "status")
                sent = 0
                while len(server._sessions) == 2:
                    # Zusammen mehr, als jeder Puffer unterwegs fasst.
                    service.control.events = _notes(20, size=50_000)
                    sent += 20
                    assert sent <= 2000, "Das stumme Gerät wird nie getrennt."
                    started = time.monotonic()
                    for _ in range(20):
                        await _receive_type(websocket, "event")
                    assert time.monotonic() - started < 3.0
                assert sent > 200
        finally:
            silent.close()
            await server.close()

    asyncio.run(scenario())


def test_a_device_without_an_answer_is_cut_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """# SAFETY: Ohne Verbindung enden auch seine Jogs. Ein Ping findet es, ehe TCP aufgibt."""
    monkeypatch.setattr("api.status_stream._PING_SECONDS", 1.0)
    service = FakeService()

    async def scenario() -> None:
        server = await _started(service)
        silent = _silent_device(server)
        try:
            await _until(lambda: len(server._sessions) == 1)
            (deaf,) = server._sessions
            async with operator(_url(server), max_queue=None) as websocket:
                await _receive_type(websocket, "status")
                for session in server._sessions:
                    connection = session.transport.get_extra_info("socket")
                    connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, _SMALL_BUFFER)
                # Mehr, als jeder Puffer fasst, aber noch keine zweihundert.
                service.control.events = _notes(150, size=100_000)
                # Mit leerem Puffer schließt jede Verbindung von selbst. Das bewiese nichts.
                await _until(lambda: deaf.transport.get_write_buffer_size() > 0)
                assert deaf in server._sessions
                await _until(lambda: deaf not in server._sessions)
                # Wer antwortet, bleibt verbunden, auch wenn er sonst nichts zu sagen hat.
                assert len(server._sessions) == 1
                assert service.control.names == ["jog.stop"]
                await _receive_type(websocket, "status")
                # Ein voller Puffer darf die Verbindung nicht für immer offen halten.
                assert server._runner is not None and server._runner.server is not None
                connections = server._runner.server
                await _until(lambda: len(connections.connections) == 1, seconds=1.0)
        finally:
            silent.close()
            await server.close()

    asyncio.run(scenario())


def test_many_messages_at_once_cut_off_nobody_who_reads() -> None:
    """Die Grenze der Warteschlange gilt dem, der nicht liest, nicht der Menge."""
    service = FakeService()

    async def scenario() -> None:
        async with _connected(service) as websocket:
            await _receive_type(websocket, "status")
            service.control.events = _notes(500)
            numbers = [(await _receive_type(websocket, "event"))["number"] for _ in range(500)]
            assert numbers == list(range(1, 501))

    asyncio.run(scenario())


def test_a_connection_that_cannot_be_served_ends_instead_of_going_silent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """# SAFETY: Blieb sie offen, stand „Verbunden" über einer alten Position (B-10)."""

    async def scenario() -> None:
        async with _connected(FakeService()) as websocket:
            await _receive_type(websocket, "status")

            def broken(*_: object) -> str:
                raise RuntimeError("Probe")

            monkeypatch.setattr("api.outbox.Outbox._status_message", broken)
            await asyncio.wait_for(websocket.wait_closed(), 3.0)

    asyncio.run(scenario())


def test_nobody_uses_up_all_connections_at_the_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tausend leere Verbindungen verbrauchten alle Dateinummern. Niemand kam mehr herein."""
    monkeypatch.setattr("api.status_stream._LOCAL_CONNECTIONS", 5)

    async def scenario() -> None:
        server = await _started(FakeService())
        async with operator(_url(server)) as websocket:
            # Von welcher Adresse des Rechners sie kommen, ist gleich.
            crowd = [_open(server, f"127.0.0.{1 + number % 3}") for number in range(20)]
            await _until(lambda: not any(_is_open(sock) for sock in crowd[:16]))
            # Mit der ältesten wird gerade bedient, sie bleibt.
            await _receive_type(websocket, "status")
            assert [_is_open(sock) for sock in crowd] == [False] * 16 + [True] * 4
            # SAFETY: Auch wer erst jetzt kommt, kann bedienen.
            async with operator(_url(server)) as second:
                await asyncio.sleep(0.2)
                await _send(second, "stop", "program.stop")
                assert (await _receive_type(second, "command.response"))["status"] == "accepted"
            for sock in crowd:
                sock.close()
        await server.close()

    asyncio.run(scenario())


def test_a_hanging_disk_holds_up_neither_answers_nor_status(tmp_path: Path) -> None:
    """# SAFETY: Der Webserver komprimierte große Antworten in denselben Threads, die auf die Platte
    warten. Danach kam nichts mehr, auch keine Bestätigung eines Stopps."""
    tools = ToolTableStore(tmp_path)
    tools.replace([{**_TOOL, "tool": n, "pocket": n, "comment": "x" * 80} for n in range(1, 201)])

    async def scenario() -> None:
        async with _connected(FakeService(tools=tools)) as websocket:
            disk = threading.Event()
            waiting = [asyncio.create_task(asyncio.to_thread(disk.wait)) for _ in range(64)]
            try:
                await _send(websocket, "table", "tool.table.get")
                answer = await _receive_type(websocket, "command.response")
                assert len(json.dumps(answer)) > 16_384
                await _send(websocket, "stop", "program.stop")
                assert (await _receive_type(websocket, "command.response"))["id"] == "stop"
                await _receive_type(websocket, "status")
            finally:
                disk.set()
                await asyncio.gather(*waiting)

    asyncio.run(scenario())


def test_an_answer_that_no_browser_can_read_becomes_an_error() -> None:
    """„Keine Zahl" ist kein JSON. Die Oberfläche gäbe die Verbindung auf."""
    service = FakeService()

    async def broken(command: Mapping[str, object], *_: object) -> dict[str, object]:
        return accepted_response(str(command["id"]), {"x": float("nan")})

    service.execute = broken  # type: ignore[method-assign]

    async def scenario() -> None:
        async with _connected(service) as websocket:
            await _send(websocket, "table", "tool.table.get")
            answer = await _receive_type(websocket, "command.response")
            assert (answer["status"], answer["reason"]) == ("rejected", "internal_error")

    asyncio.run(scenario())


def test_the_last_events_reach_the_log_when_the_service_ends(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Dass das Teil nicht fertig ist, stand nirgends, wenn der Service im Programmlauf endete."""
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    service = FakeService()

    async def close() -> None:
        service.control.events = [process_event("linuxcnc_message", "das Letzte", "info")]

    service.close = close  # type: ignore[method-assign]

    async def scenario() -> None:
        server = await _started(service)
        await server.close()

    asyncio.run(scenario())
    assert "das Letzte" in caplog.text


# ---- Handgriffe ----------------------------------------------------------------------------------


async def _started(service: FakeService) -> StatusWebSocketServer:
    server = StatusWebSocketServer(
        service,
        ApiSchemaValidator(),
        command_handler=service,
        access_key=ACCESS_KEY,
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
        async with operator(_url(server), max_queue=None) as websocket:
            yield websocket
    finally:
        await server.close()


def _notes(count: int, size: int = 0) -> list[dict[str, object]]:
    """So viele Hinweise eines Programms, auf Wunsch mit viel Text dahinter."""
    return [
        process_event("linuxcnc_message", f"Zeile {number}" + "x" * size, "info")
        for number in range(1, count + 1)
    ]


def _open(server: StatusWebSocketServer, address: str) -> socket.socket:
    """Öffne von dieser Adresse eine Verbindung, über die nie etwas kommt."""
    return socket.create_connection(("127.0.0.1", server.bound_port), 1.0, (address, 0))


def _is_open(connection: socket.socket) -> bool:
    connection.setblocking(False)
    try:
        return connection.recv(1) != b""
    except BlockingIOError:
        return True
    except ConnectionError:
        return False


_SMALL_BUFFER = 65536


async def _until(condition: Callable[[], bool], seconds: float = 10.0) -> None:
    """Warte, bis etwas gilt. Eine feste Zeit ist auf einem langsamen Rechner zu kurz."""
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)


def _silent_device(server: StatusWebSocketServer) -> socket.socket:
    """Ein Gerät, das sich verbindet und dann nichts mehr liest, so wie ein Tablet im Standby."""
    connection = _open(server, "127.0.0.1")
    # Sonst wächst der Puffer des Betriebssystems, auf manchem Rechner bis er alles fasst.
    connection.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, _SMALL_BUFFER)
    key = base64.b64encode(bytes(16)).decode("ascii")
    host = f"Host: 127.0.0.1:{server.bound_port}"
    connection.sendall(
        "\r\n".join(
            [
                *("GET /ws HTTP/1.1", host, "Upgrade: websocket", "Connection: Upgrade"),
                *("Sec-WebSocket-Version: 13", f"Sec-WebSocket-Key: {key}", "", ""),
            ]
        ).encode("ascii")
    )
    # Ein einzelner Textrahmen. Mit der Maske 0 steht der Text unverändert darin.
    text = login().encode("ascii")
    connection.sendall(b"\x81" + bytes([0x80 | 126]) + len(text).to_bytes(2) + bytes(4) + text)
    return connection


async def _send(
    websocket: ClientConnection,
    identifier: str,
    action: str,
    *,
    seen_seconds_ago: float | None = None,
    **params: object,
) -> None:
    command = {"v": 1, "type": "command", "id": identifier, "action": action, "params": params}
    if seen_seconds_ago is not None:
        # Die Uhr beginnt mit dem Einschalten des Rechners. In der CI ist sie erst Sekunden alt.
        command["seen_at"] = max(0, round((time.monotonic() - seen_seconds_ago) * 1000))
    await websocket.send(json.dumps(command))


def _names_a_delay(sentence: str, message: object) -> bool:
    """Steht der Satz da, mit dieser Verspätung? Stockt der Rechner gerade, ist sie größer."""
    number = r"\d+,\d"
    expected = re.search(number, sentence)
    assert expected is not None
    before, after = map(re.escape, (sentence[: expected.start()], sentence[expected.end() :]))
    named = re.search(f"{before}({number}){after}", str(message))
    return named is not None and _seconds(named[1]) >= _seconds(expected[0])


def _seconds(text: str) -> float:
    return float(text.replace(",", "."))


async def _is_accepted_in_time(
    websocket: ClientConnection, action: str, seen_seconds_ago: float, **params: object
) -> bool:
    """Schicke ein Kommando knapp vor Ablauf der Frist. Stockt der Rechner dabei, noch einmal."""
    for attempt in range(5):
        identifier = f"in-time-{attempt}"
        await _send(websocket, identifier, action, seen_seconds_ago=seen_seconds_ago, **params)
        response = await _receive_type(websocket, "command.response")
        if response["status"] == "accepted":
            return True
    return False


async def _receive_type(websocket: ClientConnection, message_type: str) -> dict[str, object]:
    # Der Status kommt ständig. Ohne Grenze wartete ein Test für immer auf etwas anderes.
    async with asyncio.timeout(5.0):
        while True:
            message = await _receive(websocket)
            if message.get("type") == message_type:
                return message


async def _next_but_status(websocket: ClientConnection) -> dict[str, object]:
    async with asyncio.timeout(5.0):
        while (message := await _receive(websocket))["type"] == "status":
            pass
    return message


async def _receive(websocket: ClientConnection) -> dict[str, object]:
    # Nicht `wait_for`: Bis Python 3.11 verschluckt es den Abbruch von außen, wenn gerade etwas
    # ankommt. Die Schleifen oben fanden dann manchmal kein Ende.
    async with asyncio.timeout(2.0):
        document = json.loads(await websocket.recv())
    assert isinstance(document, Mapping)
    return dict(document)
