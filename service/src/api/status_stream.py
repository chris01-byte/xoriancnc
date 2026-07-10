"""WebSocket-Auslieferung des schreibgeschützten Status-Streams."""

from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import Mapping
from typing import Protocol

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from api.schemas import ApiSchemaValidator, SchemaValidationError


class StatusSource(Protocol):
    """Liefert einen vollständigen, JSON-kompatiblen Status-Schnappschuss."""

    def snapshot(self) -> dict[str, object]:
        """Lies den aktuellen Maschinenstatus."""


class StatusWebSocketServer:
    """Liefert pro WebSocket-Verbindung Vollzustand und fortlaufende Deltas."""

    def __init__(
        self,
        source: StatusSource,
        schema_validator: ApiSchemaValidator,
        host: str = "0.0.0.0",
        port: int = 8400,
        rate_hz: float = 10.0,
    ) -> None:
        if not 10.0 <= rate_hz <= 20.0:
            message = "rate_hz must be between 10 and 20."
            raise ValueError(message)
        self._source = source
        self._schema_validator = schema_validator
        self._host = host
        self._port = port
        self._interval_seconds = 1.0 / rate_hz
        self._server: Server | None = None
        self._connections: set[ServerConnection] = set()
        self._stopping = asyncio.Event()

    @property
    def bound_port(self) -> int:
        """Gib den tatsächlich gebundenen Port zurück, auch bei Port 0 in Tests."""
        if self._server is None or not self._server.sockets:
            message = "The status server is not running."
            raise RuntimeError(message)
        socket_name = self._server.sockets[0].getsockname()
        if not isinstance(socket_name, tuple) or len(socket_name) < 2:
            message = "Could not determine the status server port."
            raise RuntimeError(message)
        return int(socket_name[1])

    async def start(self) -> None:
        """Binde den Status-Endpunkt an ``/ws``."""
        if self._server is not None:
            return
        self._stopping.clear()
        self._server = await serve(self._handle_connection, self._host, self._port)

    async def close(self) -> None:
        """Schließe WebSockets und Server sauber."""
        self._stopping.set()
        connections = tuple(self._connections)
        if connections:
            await asyncio.gather(
                *(
                    connection.close(code=1001, reason="Service is stopping")
                    for connection in connections
                ),
                return_exceptions=True,
            )
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle_connection(self, websocket: ServerConnection) -> None:
        if websocket.request.path != "/ws":
            await websocket.close(code=1008, reason="Only /ws is available")
            return

        self._connections.add(websocket)
        previous_data: dict[str, object] | None = None
        sequence = 0
        try:
            while not self._stopping.is_set():
                current_data = self._source.snapshot()
                full = previous_data is None
                full_message = {
                    "v": 1,
                    "type": "status",
                    "seq": sequence,
                    "full": True,
                    "data": dict(current_data),
                }
                self._schema_validator.validate_status(full_message)
                if full:
                    message = full_message
                else:
                    message = {
                        "v": 1,
                        "type": "status",
                        "seq": sequence,
                        "full": False,
                        "data": _changed_subtrees(previous_data, current_data),
                    }
                    self._schema_validator.validate_status(message)
                await websocket.send(json.dumps(message, allow_nan=False, separators=(",", ":")))
                previous_data = copy.deepcopy(current_data)
                sequence += 1
                try:
                    await asyncio.wait_for(self._stopping.wait(), timeout=self._interval_seconds)
                except TimeoutError:
                    continue
        except ConnectionClosed:
            return
        except SchemaValidationError:
            await websocket.close(code=1011, reason="Service produced an invalid status")
        finally:
            self._connections.discard(websocket)


def _changed_subtrees(
    previous: Mapping[str, object],
    current: Mapping[str, object],
) -> dict[str, object]:
    """Gib nur geänderte Status-Teilbäume zurück.

    Komplexe Teilbäume werden stets vollständig übernommen. Das erfüllt die
    ``required``-Regeln des Schemas für beispielsweise ``position`` und
    ``spindle`` auch in einer Delta-Nachricht.
    """
    return {key: value for key, value in current.items() if previous.get(key) != value}
