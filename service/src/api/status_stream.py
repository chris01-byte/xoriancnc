"""WebSocket-Auslieferung für Status, Kommandos und Fehlerereignisse."""

from __future__ import annotations

import asyncio
import copy
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from api.schemas import ApiSchemaValidator, SchemaValidationError


class StatusSource(Protocol):
    """Liefert einen vollständigen, JSON-kompatiblen Status-Schnappschuss."""

    def snapshot(self) -> dict[str, object]:
        """Lies den aktuellen Maschinenstatus."""


class CommandHandler(Protocol):
    """Führt ein schema-valides Kommando für eine WebSocket-Sitzung aus."""

    async def execute(self, command: Mapping[str, object], client_id: str) -> dict[str, object]:
        """Liefere genau eine schema-konforme Kommandoantwort."""

    async def client_disconnected(self, client_id: str) -> None:
        """Behandle den Verlust einer WebSocket-Sitzung."""

    async def close(self) -> None:
        """Stoppe sicherheitsrelevante, noch laufende Operationen."""

    def drain_error_messages(self) -> list[str]:
        """Liefere konsumierende LinuxCNC-Fehlermeldungen genau einmal."""


@dataclass(eq=False)
class _ClientSession:
    """Pro Verbindung verwaltete Ausgabe-Synchronisation und anonyme Owner-id."""

    websocket: ServerConnection
    identifier: str
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    ready: bool = False


class StatusWebSocketServer:
    """Liefert Status und nimmt M2-Kommandos unter ``/ws`` entgegen."""

    def __init__(
        self,
        source: StatusSource,
        schema_validator: ApiSchemaValidator,
        command_handler: CommandHandler | None = None,
        host: str = "0.0.0.0",
        port: int = 8400,
        rate_hz: float = 10.0,
        event_poll_interval_seconds: float = 0.1,
    ) -> None:
        if not 10.0 <= rate_hz <= 20.0:
            message = "rate_hz must be between 10 and 20."
            raise ValueError(message)
        if event_poll_interval_seconds <= 0:
            message = "event_poll_interval_seconds must be greater than zero."
            raise ValueError(message)
        self._source = source
        self._schema_validator = schema_validator
        self._command_handler = command_handler
        self._host = host
        self._port = port
        self._interval_seconds = 1.0 / rate_hz
        self._event_poll_interval_seconds = event_poll_interval_seconds
        self._server: Server | None = None
        self._sessions: set[_ClientSession] = set()
        self._stopping = asyncio.Event()
        self._event_task: asyncio.Task[None] | None = None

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
        """Binde den Vollduplex-Endpunkt an ``/ws``."""
        if self._server is not None:
            return
        self._stopping.clear()
        self._server = await serve(self._handle_connection, self._host, self._port)
        if self._command_handler is not None:
            self._event_task = asyncio.create_task(self._publish_error_events())

    async def close(self) -> None:
        """Stoppe Jogs, schließe WebSockets und beende den Server sauber."""
        self._stopping.set()
        if self._command_handler is not None:
            await self._command_handler.close()
        await _cancel_task(self._event_task)
        self._event_task = None
        sessions = tuple(self._sessions)
        if sessions:
            await asyncio.gather(
                *(
                    session.websocket.close(code=1001, reason="Service is stopping")
                    for session in sessions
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

        session = _ClientSession(websocket=websocket, identifier=uuid.uuid4().hex)
        self._sessions.add(session)
        status_task: asyncio.Task[None] | None = None
        try:
            previous_data = await self._send_initial_status(session)
            session.ready = True
            status_task = asyncio.create_task(
                self._stream_status(session, previous_data, sequence=1)
            )
            await self._receive_commands(session)
        except ConnectionClosed:
            return
        except SchemaValidationError:
            await websocket.close(code=1011, reason="Service produced an invalid message")
        finally:
            await _cancel_task(status_task)
            if self._command_handler is not None:
                await self._command_handler.client_disconnected(session.identifier)
            self._sessions.discard(session)

    async def _send_initial_status(self, session: _ClientSession) -> dict[str, object]:
        current_data = self._source.snapshot()
        message = {
            "v": 1,
            "type": "status",
            "seq": 0,
            "full": True,
            "data": dict(current_data),
        }
        self._schema_validator.validate_status(message)
        await self._send_json(session, message)
        return copy.deepcopy(current_data)

    async def _stream_status(
        self,
        session: _ClientSession,
        previous_data: dict[str, object],
        sequence: int,
    ) -> None:
        try:
            while not self._stopping.is_set():
                try:
                    await asyncio.wait_for(self._stopping.wait(), timeout=self._interval_seconds)
                    continue
                except TimeoutError:
                    pass
                current_data = self._source.snapshot()
                full_message = {
                    "v": 1,
                    "type": "status",
                    "seq": sequence,
                    "full": True,
                    "data": dict(current_data),
                }
                self._schema_validator.validate_status(full_message)
                message = {
                    "v": 1,
                    "type": "status",
                    "seq": sequence,
                    "full": False,
                    "data": _changed_subtrees(previous_data, current_data),
                }
                self._schema_validator.validate_status(message)
                await self._send_json(session, message)
                previous_data = copy.deepcopy(current_data)
                sequence += 1
        except ConnectionClosed:
            return
        except SchemaValidationError:
            await session.websocket.close(code=1011, reason="Service produced an invalid status")

    async def _receive_commands(self, session: _ClientSession) -> None:
        async for payload in session.websocket:
            if not isinstance(payload, str):
                await session.websocket.close(code=1003, reason="Expected a JSON text frame")
                return
            try:
                message = _parse_json(payload)
            except ValueError:
                await session.websocket.close(code=1003, reason="Expected a JSON object")
                return
            if not isinstance(message, Mapping):
                await session.websocket.close(code=1008, reason="Expected a command object")
                return
            command_id = _valid_message_id(message)
            if command_id is None:
                await session.websocket.close(code=1008, reason="Command id is required")
                return
            try:
                self._schema_validator.validate_command_request(message)
            except SchemaValidationError:
                await self._send_json(session, _invalid_params_response(command_id))
                continue
            response = await self._execute_command(message, session.identifier, command_id)
            self._schema_validator.validate_command_response(response)
            await self._send_json(session, response)

    async def _execute_command(
        self,
        command: Mapping[str, object],
        client_id: str,
        command_id: str,
    ) -> dict[str, object]:
        if self._command_handler is None:
            return _rejected_response(
                command_id, "not_found", "Kommando-Kanal ist nicht verfügbar."
            )
        try:
            response = await self._command_handler.execute(command, client_id)
            self._schema_validator.validate_command_response(response)
            return response
        except Exception:
            return _rejected_response(
                command_id,
                "internal_error",
                "Das Kommando konnte nicht ausgeführt werden.",
            )

    async def _publish_error_events(self) -> None:
        if self._command_handler is None:
            return
        while not self._stopping.is_set():
            try:
                messages = self._command_handler.drain_error_messages()
            except Exception:
                messages = []
            for message in messages:
                event = _error_event(message)
                self._schema_validator.validate_event(event)
                await self._broadcast(event)
            try:
                await asyncio.wait_for(
                    self._stopping.wait(), timeout=self._event_poll_interval_seconds
                )
            except TimeoutError:
                continue

    async def _broadcast(self, message: dict[str, object]) -> None:
        sessions = tuple(session for session in self._sessions if session.ready)
        if not sessions:
            return
        await asyncio.gather(
            *(self._send_json(session, message) for session in sessions),
            return_exceptions=True,
        )

    async def _send_json(self, session: _ClientSession, message: Mapping[str, object]) -> None:
        payload = json.dumps(message, allow_nan=False, separators=(",", ":"))
        async with session.send_lock:
            await session.websocket.send(payload)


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


def _parse_json(payload: str) -> object:
    def reject_constant(value: str) -> object:
        raise ValueError(f"JSON constant {value} is not permitted")

    try:
        return json.loads(payload, parse_constant=reject_constant)
    except json.JSONDecodeError as error:
        raise ValueError("invalid JSON") from error


def _valid_message_id(message: Mapping[str, object]) -> str | None:
    command_id = message.get("id")
    if isinstance(command_id, str) and 1 <= len(command_id) <= 64:
        return command_id
    return None


def _invalid_params_response(command_id: str) -> dict[str, object]:
    return _rejected_response(command_id, "invalid_params", "Die Kommando-Parameter sind ungültig.")


def _rejected_response(command_id: str, reason: str, message: str) -> dict[str, object]:
    return {
        "v": 1,
        "type": "command.response",
        "id": command_id,
        "status": "rejected",
        "reason": reason,
        "message": message,
    }


def _error_event(message: str) -> dict[str, object]:
    return {
        "v": 1,
        "type": "event",
        "event_id": uuid.uuid4().hex,
        "name": "error",
        "severity": "error",
        "message": message or "LinuxCNC hat einen Fehler gemeldet.",
        "requires_ack": False,
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }


async def _cancel_task(task: asyncio.Task[None] | None) -> None:
    if task is None or task.done() or task is asyncio.current_task():
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        return
