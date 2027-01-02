"""Erkennt ein Kommando wieder, das anhält und noch einmal kommt (ADR-0034)."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from typing import Final, NamedTuple

Answer = Mapping[str, object]

MAXIMUM_REMEMBERED: Final = 100
# Die Oberfläche wiederholt höchstens 60 s nach dem Drücken.
REMEMBERED_SECONDS: Final = 90.0


class Stop(NamedTuple):
    """Woran ein wiederholtes Kommando zu erkennen ist.

    SAFETY: A stop that is wrongly taken for done stops nothing, and the operator reads that it did.
    An id alone is not enough for that. Over plain HTTP browsers have no ``randomUUID``, and a page
    that counts its commands begins again with the same ids after every reload, on every device.
    """

    device: str
    action: str
    command_id: str


class StopMemory:
    """Merkt sich über alle Verbindungen, was aus den letzten Kommandos wurde, die anhalten."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._stops: OrderedDict[Stop, tuple[float, asyncio.Future[Answer]]] = OrderedDict()

    def remember(self, stop: Stop) -> asyncio.Future[Answer]:
        """Merke dir ein Kommando. In das Ergebnis gehört die Antwort, sobald es sie gibt."""
        answer: asyncio.Future[Answer] = asyncio.get_running_loop().create_future()
        self._stops[stop] = self._clock(), answer
        self._stops.move_to_end(stop)
        if len(self._stops) > MAXIMUM_REMEMBERED:
            self._stops.popitem(last=False)
        return answer

    async def answer_to(self, stop: Stop) -> Answer | None:
        """Warte auf die Antwort, die dieses Kommando beim ersten Mal bekam, falls es eine gibt."""
        came_at, answer = self._stops.get(stop, (float("-inf"), None))
        if answer is None or self._clock() - came_at > REMEMBERED_SECONDS:
            return None
        return await asyncio.shield(answer)
