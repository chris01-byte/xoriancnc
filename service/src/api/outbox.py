"""Was eine Verbindung noch bekommt. Jede hat ihre eigene Warteschlange (ADR-0034).

So hält ein Gerät, das nichts mehr liest, kein anderes auf.
"""

from __future__ import annotations

import asyncio
import json
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from typing import Final

from api.status_reader import CheckedStatus

MAXIMUM_WAITING: Final = 200


class Outbox:
    """Schickt Antworten und Meldungen der Reihe nach, vom Status immer nur den neuesten."""

    def __init__(self, send: Callable[[str], Awaitable[None]], give_up: Callable[[], None]) -> None:
        self._send = send
        self._give_up = give_up
        self._waiting: deque[str | None] = deque()
        """``None`` steht für den Status, der beim Schicken der neueste ist."""
        self._status: CheckedStatus | None = None
        self._access = "null"
        self._sent: Mapping[str, str] = {}
        """Was das Gerät von jedem Feld schon weiß."""
        self._sequence = 0
        self._filled = asyncio.Event()

    def post(self, message: str) -> None:
        """Stelle eine Nachricht an. Verloren geht sie nur zusammen mit der Verbindung."""
        if len(self._waiting) >= MAXIMUM_WAITING:
            # Hier und nicht beim Schicken: Wer nichts liest, lässt genau das warten. Neu verbunden
            # bekommt das Gerät alles Nötige noch einmal.
            self._give_up()
            return
        self._waiting.append(message)
        self._filled.set()

    def grant(self, access: Mapping[str, object]) -> None:
        """Vermerke, was diese Verbindung darf. Das steht in ihrem nächsten Status."""
        self._access = json.dumps(access)

    def show(self, status: CheckedStatus) -> None:
        """Stelle einen Status an. Wartet noch einer, tritt er an dessen Platz."""
        if self._status is None:
            self._waiting.append(None)
            self._filled.set()
        self._status = status

    async def run(self) -> None:
        """Schicke, was ansteht, bis die Verbindung scheitert oder jemand die Aufgabe beendet."""
        while True:
            await self._filled.wait()
            self._filled.clear()
            while self._waiting:
                message = self._waiting.popleft()
                if message is None:
                    message = self._status_message()
                await self._send(message)

    def _status_message(self) -> str:
        """Schreibe den ersten Status vollständig, danach nur, was sich geändert hat."""
        status, self._status = self._status, None
        assert status is not None
        fields = {
            "invalid": json.dumps(status.invalid),
            **status.fields,
            "access": self._access,
        }
        changed = ",".join(
            f'"{name}":{text}' for name, text in fields.items() if self._sent.get(name) != text
        )
        full = "false" if self._sequence else "true"
        message = (
            f'{{"v":1,"type":"status","seq":{self._sequence},"full":{full},'
            f'"sent_at":{status.measured_at_ms},"data":{{{changed}}}}}'
        )
        self._sent = fields
        self._sequence += 1
        return message
