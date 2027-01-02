"""Prüft, ob die Ereignisschleife weiterläuft, während etwas lange dauert.

Lücken in Sekunden zu messen genügt nicht: Stockt der Rechner selbst, sehen sie genauso aus.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

_SOME = 10
_PATIENCE_SECONDS = 5.0


class LoopTurns:
    """Die Umläufe der Ereignisschleife, seit jemand sie zählt."""

    def __init__(self) -> None:
        self.count = 0
        self.went_on: list[bool] = []

    def wait_for_some(self) -> None:
        """Daure so lange, bis die Schleife weitergelaufen ist, und merke, ob sie es überhaupt tut.

        Ruft die Schleife das selbst auf, steht sie so lange, und die Geduld geht zu Ende.
        """
        enough, deadline = self.count + _SOME, time.monotonic() + _PATIENCE_SECONDS
        while self.count < enough and time.monotonic() < deadline:
            time.sleep(0.001)
        self.went_on.append(self.count >= enough)


@asynccontextmanager
async def counted_turns() -> AsyncIterator[LoopTurns]:
    """Zähle die Umläufe, solange der Block dauert."""
    turns = LoopTurns()

    async def count() -> None:
        while True:
            await asyncio.sleep(0.001)
            turns.count += 1

    counting = asyncio.create_task(count())
    try:
        yield turns
    finally:
        counting.cancel()
