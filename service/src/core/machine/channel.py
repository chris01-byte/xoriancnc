"""Nachrichtenkanal zwischen Service und Maschinenprozess (ADR-0023).

Ein Unix-Socket vom Typ ``SOCK_SEQPACKET`` überträgt jedes Paket ganz oder gar nicht.
Ein Paket ist genau eine JSON-Nachricht nach ``docs/api/machine-process.schema.json``.
"""

from __future__ import annotations

import json
import socket
from collections import deque
from collections.abc import Mapping

SOCKET_TYPE = socket.SOCK_SEQPACKET
_MAXIMUM_MESSAGE_BYTES = 65_536


class MessageChannel:
    """Sendet und empfängt Nachrichten, ohne je zu warten."""

    def __init__(self, connection: socket.socket) -> None:
        connection.setblocking(False)
        self._connection = connection
        self._waiting: deque[bytes] = deque()
        self._closed = False

    @property
    def closed(self) -> bool:
        """Melde, ob die Gegenseite die Verbindung beendet hat."""
        return self._closed

    def fileno(self) -> int:
        """Liefere den Dateideskriptor, damit ein Leser auf Nachrichten warten kann."""
        return self._connection.fileno()

    def send(self, message: Mapping[str, object], *, droppable: bool = False) -> None:
        """Sende ``message``, notfalls später.

        Nimmt die Gegenseite gerade nichts an, wartet die Nachricht auf den nächsten Aufruf
        von ``flush``. Mit ``droppable`` verfällt sie dann: Beim Status zählt nur der neueste.
        """
        if self._closed or (droppable and self._waiting):
            return
        self._waiting.append(json.dumps({"v": 1, **message}, ensure_ascii=False).encode("utf-8"))
        self.flush()
        if droppable:
            self._waiting.clear()

    def flush(self) -> None:
        """Sende, was noch wartet, in der ursprünglichen Reihenfolge."""
        while self._waiting and not self._closed:
            try:
                self._connection.send(self._waiting[0])
            except BlockingIOError:
                return
            except OSError:
                self._closed = True
                return
            self._waiting.popleft()

    def receive(self) -> list[dict[str, object]]:
        """Lies alle eingegangenen Nachrichten."""
        messages: list[dict[str, object]] = []
        while not self._closed:
            try:
                data = self._connection.recv(_MAXIMUM_MESSAGE_BYTES)
            except BlockingIOError:
                break
            except OSError:
                data = b""
            if not data:
                self._closed = True
                break
            messages.append(json.loads(data))
        return messages

    def close(self) -> None:
        """Beende die Verbindung. Für den Maschinenprozess ist das der Auftrag abzuschalten."""
        self._closed = True
        self._connection.close()
