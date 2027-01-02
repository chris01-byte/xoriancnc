"""Nachrichtenkanäle vom Service zum Maschinenprozess (ADR-0023) und zum Starter (ADR-0033).

Ein Unix-Socket vom Typ ``SOCK_SEQPACKET`` überträgt jedes Paket ganz oder gar nicht.
Ein Paket ist genau eine JSON-Nachricht nach ``docs/api/machine-process.schema.json`` oder
``docs/api/machine-start.schema.json``.
"""

from __future__ import annotations

import contextlib
import json
import os
import socket
from collections import deque
from collections.abc import Mapping

SOCKET_TYPE = socket.SOCK_SEQPACKET
_MAXIMUM_MESSAGE_BYTES = 65_536
_MAXIMUM_ATTACHED_BYTES = 4 * 1024 * 1024
"""Programme sind höchstens 1 MiB groß, alles andere ist kleiner."""


class MessageChannel:
    """Sendet und empfängt Nachrichten, ohne je zu warten."""

    def __init__(self, connection: socket.socket) -> None:
        connection.setblocking(False)
        self._connection = connection
        self._waiting: deque[tuple[bytes, int | None]] = deque()
        """Nachrichten und die Datei, die an ihnen hängt."""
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
        self._waiting.append((_packed(message), None))
        self.flush()
        if droppable:
            self._waiting.clear()

    def flush(self) -> None:
        """Sende, was noch wartet, in der ursprünglichen Reihenfolge."""
        while self._waiting and not self._closed:
            try:
                self._transmit(*self._waiting[0])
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
                message = self._take()
            except BlockingIOError:
                break
            except OSError:
                message = None
            if message is None:
                self._closed = True
                break
            messages.append(message)
        return messages

    def _transmit(self, data: bytes, _file: int | None) -> None:
        self._connection.send(data)

    def _take(self) -> dict[str, object] | None:
        """Lies eine Nachricht, ``None`` nach dem Ende der Verbindung."""
        data = self._connection.recv(_MAXIMUM_MESSAGE_BYTES)
        return json.loads(data) if data else None

    def close(self) -> None:
        """Beende die Verbindung. Für den Maschinenprozess ist das der Auftrag abzuschalten."""
        self._closed = True
        self._connection.close()


class FileChannel(MessageChannel):
    """Ein Kanal, bei dem an einer Nachricht auch eine geöffnete Datei hängen kann.

    So kommt alles hinüber, was für ein Paket zu groß ist, und auch eine ganze Verbindung, ohne dass
    eine Seite in den Ordner der anderen sehen muss.
    """

    ATTACHED = "attached"
    """Unter diesem Schlüssel steht nach ``receive`` die Nummer der Datei. Wer sie bekommt, schließt
    sie auch."""

    def send_with(self, file: int, message: Mapping[str, object]) -> None:
        """Sende ``message`` mit der Datei ``file``. Sie gehört danach dem Kanal."""
        if self._closed:
            os.close(file)
            return
        self._waiting.append((_packed(message), file))
        self.flush()

    def close(self) -> None:
        """Beende die Verbindung."""
        super().close()
        while self._waiting:
            _, file = self._waiting.popleft()
            if file is not None:
                os.close(file)

    def _transmit(self, data: bytes, file: int | None) -> None:
        if file is None:
            super()._transmit(data, file)
            return
        socket.send_fds(self._connection, [data], [file])
        os.close(file)

    def _take(self) -> dict[str, object] | None:
        data, files, _flags, _address = socket.recv_fds(
            self._connection, _MAXIMUM_MESSAGE_BYTES, 1, socket.MSG_CMSG_CLOEXEC
        )
        if not data:
            return None
        message = json.loads(data)
        # Nie das, was unter diesem Namen in der Nachricht selbst stand.
        message.pop(self.ATTACHED, None)
        if files:
            message[self.ATTACHED] = files[0]
        return message


def _packed(message: Mapping[str, object]) -> bytes:
    return json.dumps({"v": 1, **message}, ensure_ascii=False).encode("utf-8")


def as_file(content: bytes) -> int:
    """Lege ``content`` in eine Datei ohne Namen, die nur im Speicher steht."""
    file = os.memfd_create("xoriancnc")
    try:
        with os.fdopen(os.dup(file), "wb") as writer:
            writer.write(content)
    except OSError:
        os.close(file)
        raise
    return file


def content_of(file: object) -> bytes:
    """Lies eine angehängte Datei und schließe sie.

    SAFETY: Read once and never again. Whoever sent it still has it open and could change it after
    the check.
    """
    if not isinstance(file, int):
        raise ValueError("An der Nachricht hängt keine Datei.")
    try:
        content = bytearray()
        while len(content) <= _MAXIMUM_ATTACHED_BYTES:
            part = os.pread(file, 1024 * 1024, len(content))
            if not part:
                return bytes(content)
            content += part
        raise ValueError("Die angehängte Datei ist zu groß.")
    finally:
        with contextlib.suppress(OSError):
            os.close(file)
