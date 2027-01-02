"""Die Warteschlange einer Verbindung, ohne Netz (ADR-0034)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping

import pytest

from api.outbox import MAXIMUM_WAITING, Outbox
from api.status_reader import CheckedStatus


class Device:
    """Ein Gerät, das erst liest, wenn der Test es lässt."""

    def __init__(self) -> None:
        self.received: list[dict[str, object]] = []
        self.reads = asyncio.Event()
        self.cut_off = 0
        self.outbox = Outbox(self._receive, self._cut_off)
        self.outbox.grant({"role": "operator", "lan_enabled": False})

    async def _receive(self, message: str) -> None:
        await self.reads.wait()
        self.received.append(json.loads(message))

    def _cut_off(self) -> None:
        self.cut_off += 1

    async def read_everything(self) -> list[dict[str, object]]:
        """Lies alles, was bis jetzt ansteht."""
        self.reads.set()
        await asyncio.sleep(0.01)
        received, self.received = self.received, []
        self.reads.clear()
        return received


def _status(measured_at_ms: int, invalid: tuple[str, ...] = (), **fields: object) -> CheckedStatus:
    texts: Mapping[str, str] = {name: json.dumps(value) for name, value in fields.items()}
    return CheckedStatus(texts, invalid, measured_at_ms)


def _message(name: str) -> str:
    return json.dumps({"type": name})


def _run(scenario) -> None:  # type: ignore[no-untyped-def]
    async def main() -> None:
        device = Device()
        sending = asyncio.create_task(device.outbox.run())
        await scenario(device)
        sending.cancel()

    asyncio.run(main())


def test_a_slow_device_gets_every_message_but_only_the_newest_status() -> None:
    """# SAFETY: Sonst arbeitete es sich danach durch lauter alte Positionen."""

    async def scenario(device: Device) -> None:
        device.outbox.show(_status(1, position=1, tool=5))
        await device.read_everything()

        device.outbox.post(_message("eins"))
        await asyncio.sleep(0)  # Schon unterwegs, aber niemand liest.
        for number in range(2, 9):
            device.outbox.show(_status(number, position=number, tool=5))
            if number == 5:
                device.outbox.post(_message("zwei"))

        first, status, second = await device.read_everything()
        assert (first["type"], second["type"]) == ("eins", "zwei")
        assert (status["seq"], status["sent_at"]) == (1, 8)
        assert status["data"] == {"position": 8}
        assert await device.read_everything() == []

    _run(scenario)


def test_messages_and_status_keep_their_order() -> None:
    """Die Antwort auf eine Anmeldung kommt vor dem ersten Status, alte Meldungen danach."""

    async def scenario(device: Device) -> None:
        device.outbox.post(_message("access.response"))
        device.outbox.show(_status(1, position=1))
        device.outbox.post(_message("event"))

        received = await device.read_everything()
        assert [message["type"] for message in received] == ["access.response", "status", "event"]
        assert received[1]["full"] is True

    _run(scenario)


def test_a_field_that_was_unreadable_comes_back_in_full() -> None:
    async def scenario(device: Device) -> None:
        received = []
        for status in (
            _status(1, position=1, tool=5),
            _status(2, ("position",), tool=5),
            _status(3, ("position",), tool=5),
            _status(4, position=1, tool=5),
        ):
            device.outbox.show(status)
            received += await device.read_everything()

        first, lost, still_lost, back = received
        assert first["data"] == {
            "invalid": [],
            "position": 1,
            "tool": 5,
            "access": {"role": "operator", "lan_enabled": False},
        }
        assert lost["data"] == {"invalid": ["position"]}
        assert still_lost["data"] == {}
        assert back["data"] == {"invalid": [], "position": 1}

    _run(scenario)


@pytest.mark.parametrize(("waiting", "cut_off"), [(MAXIMUM_WAITING, 0), (MAXIMUM_WAITING + 1, 1)])
def test_two_hundred_waiting_messages_are_the_limit(waiting: int, cut_off: int) -> None:
    async def scenario(device: Device) -> None:
        device.outbox.post(_message("unterwegs"))
        await asyncio.sleep(0)
        for number in range(waiting):
            device.outbox.post(_message(str(number)))
        assert device.cut_off == cut_off

    _run(scenario)
