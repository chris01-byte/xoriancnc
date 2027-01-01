"""Statusstrom über eine echte WebSocket-Verbindung: Vollstatus, Deltas, unlesbare Felder."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from websockets.asyncio.client import ClientConnection

from api import network_access, outbox, status_stream
from api.schemas import ApiSchemaValidator
from api.status_reader import StatusReader
from api.status_stream import StatusWebSocketServer
from core.operation_log import FaultLog
from core.state_machine import OUTDATED_AFTER_SECONDS
from tests.fakes import FakeMachineControl, FakeService
from tests.visitors import ACCESS_KEY, operator

_VALIDATOR = ApiSchemaValidator()


def test_the_limits_are_those_of_the_contract(repository_root: Path) -> None:
    """Die Tests der Grenzen setzen kleinere Zahlen ein. Diese hier gelten im Betrieb."""
    contract = " ".join((repository_root / "docs/api/README.md").read_text("utf-8").split())

    assert f"Liegen {outbox.MAXIMUM_WAITING} davon, trennt er die Verbindung." in contract
    ping = status_stream._PING_SECONDS
    answer = f"{ping / 2:g}".replace(".", ",")
    assert f"Alle {ping:g} s schickt er einen Ping; bleibt die Antwort {answer} s aus" in contract
    device, together = network_access.CONNECTIONS_PER_DEVICE, network_access.CONNECTIONS_ALTOGETHER
    assert f"im Netz {device} je Gerät und {together} zusammen" in contract
    assert f"Am Maschinenrechner bleiben höchstens {status_stream._LOCAL_CONNECTIONS}" in contract
    assert f"Ist `seen_at` älter als {OUTDATED_AFTER_SECONDS:g} s" in contract
    fresh = f"{status_stream._ONLY_FRESH_SECONDS:g}".replace(".", ",")
    fresh_only = ("jog.start", "jog.renew", "program.resume", "tool_change.confirm")
    *others, last = (f"`{action}`" for action in fresh_only)
    assert f"{', '.join(others)} und {last} schon ab {fresh} s" in contract
    assert set(status_stream._ONLY_FRESH) == set(fresh_only)


class Display:
    """Setzt den Status aus Vollstatus und Deltas zusammen, so wie es jede Oberfläche tut."""

    def __init__(self, websocket: ClientConnection) -> None:
        self._websocket = websocket
        self.status: dict[str, Any] = {}
        self.latest: dict[str, Any] = {}
        self.sequence = -1

    async def receive(self) -> dict[str, Any]:
        """Lies die nächste Nachricht. Jede muss den Vertrag erfüllen."""
        async with asyncio.timeout(2.0):
            message = json.loads(await self._websocket.recv())
        _VALIDATOR.validate_status(message)
        assert message["seq"] == self.sequence + 1
        assert message["full"] is (message["seq"] == 0)
        self.sequence, self.latest = message["seq"], message
        self.status |= message["data"]
        for name in message["data"].get("invalid", ()):
            self.status.pop(name, None)
        return message

    async def until(self, condition: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
        """Lies, bis die Anzeige so aussieht. Das muss innerhalb von drei Sekunden geschehen."""
        async with asyncio.timeout(3.0):
            while not (self.status and condition(self.status)):
                await self.receive()
        return self.status

    async def stop(self) -> object:
        """Schicke Stopp und nenne, was daraus geworden ist."""
        stop = {"v": 1, "type": "command", "id": "stop", "action": "program.stop", "params": {}}
        kind = "command.response"
        await self._websocket.send(json.dumps(stop))
        async with asyncio.timeout(5.0):
            while (answer := json.loads(await self._websocket.recv()))["type"] != kind:
                self.sequence = answer.get("seq", self.sequence)
        return answer["status"]


def test_the_first_message_is_complete_and_the_next_only_what_changed() -> None:
    async def scenario() -> None:
        async with _display(control := FakeMachineControl()) as display:
            first = await display.receive()
            control.positions["x"] = 101.0
            await display.until(lambda status: status["position"]["machine"]["x"] == 101.0)
            change = display.latest
            quiet = await display.receive()

            assert set(first["data"]) == {*_VALIDATOR.status_fields, "invalid", "access"}
            assert first["data"]["invalid"] == []
            position = {"x": 101.0, "y": 100.0, "z": -50.0}
            still = {"x": 0.0, "y": 0.0, "z": 0.0}
            moved = {"machine": position, "work": position, "dtg": still}
            nothing = dict.fromkeys(("z_doubt", "measured", "measured_from"))
            assert change["data"] == {"position": {**moved, "shifted": False, **nothing}}
            # Auch ohne Neuigkeit kommt eine Nachricht. Nur daran sieht man, dass alles noch gilt.
            assert quiet["data"] == {}
            assert quiet["sent_at"] > change["sent_at"]

    asyncio.run(scenario())


# Was in einem Feld stehen kann, wenn etwas schiefgeht.
_BROKEN: dict[str, object] = {
    "keine Zahl": float("nan"),
    "unendlich": [float("inf")],
    "gegen den Vertrag": {"x": "links"},
    "kein JSON": {1, 2},
    "fehlt": KeyError,
}


@pytest.mark.parametrize("broken", _BROKEN.values(), ids=_BROKEN)
def test_one_unreadable_field_leaves_every_other_alone(broken: object) -> None:
    reader = StatusReader(source := _Unreliable(), _VALIDATOR, FaultLog(logging.getLogger("test")))
    complete = reader.read()
    assert complete.invalid == ()

    for name in _VALIDATOR.status_fields:
        source.broken = {name: broken}
        status = reader.read()
        assert status.invalid == (name,)
        assert status.fields == {n: text for n, text in complete.fields.items() if n != name}
    source.broken = {}
    assert reader.read().fields == complete.fields


@pytest.mark.parametrize("name", ["position", "spindle"])
def test_the_display_goes_on_with_and_after_an_unreadable_field(name: str) -> None:
    """# SAFETY: Der Strom endete für immer, die Verbindung blieb offen, und die Anzeige stand
    still. Wer die Seite neu lud, kam gar nicht mehr hinein (B-10)."""

    async def scenario() -> None:
        service = _Unreliable()
        async with _display_of(service) as display:
            await display.receive()
            before = display.status[name]
            service.broken = {name: float("nan")}
            await display.until(lambda status: status["invalid"] == [name])
            service.control.overrides["feed"] = 55.0
            await display.until(lambda status: status["overrides"]["feed"] == 55.0)
            assert set(display.status) == {*_VALIDATOR.status_fields, "invalid", "access"} - {name}

            async with operator(service.url) as websocket:
                newcomer = Display(websocket)
                await newcomer.receive()
                assert newcomer.status == display.status

            service.broken = {}
            await display.until(lambda status: status["invalid"] == [])
            # Der Wert ist derselbe wie vorher. Trotzdem muss er wieder in der Nachricht stehen.
            assert display.latest["data"][name] == before

    asyncio.run(scenario())


@pytest.mark.parametrize("failing", ["snapshot", "measured_at"])
def test_even_without_any_status_a_newcomer_can_stop_the_machine(failing: str) -> None:
    """# SAFETY: Ohne Verbindung gäbe es auch keinen Stopp."""

    async def scenario() -> None:
        service = _Unreliable()
        async with _display_of(service) as display:
            service.failing = failing
            await display.until(lambda status: status["invalid"] == list(_VALIDATOR.status_fields))
            assert await display.stop() == "accepted"

            service.failing = None
            await display.until(lambda status: status["invalid"] == [])

    asyncio.run(scenario())


def test_the_time_is_the_one_of_the_measurement() -> None:
    """# SAFETY: Kommt von der Maschine nichts Neues, sind frisch verschickte Werte trotzdem alt."""

    async def scenario() -> None:
        service = _Unreliable()
        begin = time.monotonic()
        async with _display_of(service) as display:
            first = await display.receive()
            assert begin - 0.001 <= first["sent_at"] / 1000 <= time.monotonic() + 0.001

            service.frozen_since = time.monotonic()
            for _ in range(4):
                last = await display.receive()
            assert last["sent_at"] == round(service.frozen_since * 1000)

    asyncio.run(scenario())


class _Unreliable(FakeService):
    """Eine Maschine, deren Status sich nicht immer lesen lässt."""

    def __init__(self) -> None:
        super().__init__()
        self.broken: dict[str, object] = {}
        self.failing: str | None = None
        self.url = ""

    def snapshot(self) -> dict[str, object]:
        if self.failing == "snapshot":
            raise RuntimeError("Probe")
        status = super().snapshot() | self.broken
        return {name: value for name, value in status.items() if value is not KeyError}

    @property
    def measured_at(self) -> float:
        if self.failing == "measured_at":
            raise RuntimeError("Probe")
        return super().measured_at


@asynccontextmanager
async def _display(control: FakeMachineControl) -> AsyncIterator[Display]:
    async with _display_of(FakeService(control)) as display:
        yield display


@asynccontextmanager
async def _display_of(service: FakeService) -> AsyncIterator[Display]:
    server = StatusWebSocketServer(
        service,
        _VALIDATOR,
        command_handler=service,
        access_key=ACCESS_KEY,
        port=0,
        rate_hz=20.0,
    )
    await server.start()
    url = f"ws://127.0.0.1:{server.bound_port}/ws"
    if isinstance(service, _Unreliable):
        service.url = url
    try:
        async with operator(url) as websocket:
            yield Display(websocket)
    finally:
        await server.close()


def test_the_time_is_read_before_the_values() -> None:
    """# SAFETY: Andersherum gälten alte Werte als so neu wie die Zeit danach."""

    class Source(FakeService):
        def snapshot(self) -> dict[str, object]:
            self.frozen_since = 200.0  # Inzwischen kam etwas Neues.
            return super().snapshot()

    source = Source()
    source.frozen_since = 100.0

    status = StatusReader(source, _VALIDATOR, FaultLog(logging.getLogger("test"))).read()

    assert status.measured_at_ms == 100_000
