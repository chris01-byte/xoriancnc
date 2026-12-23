"""Gemeinsamer HTTP- und WebSocket-Server für den XorianCNC-Service.

Der WebSocket bleibt der alleinige Kanal für Zustände und Maschinenkommandos.
Die HTTP-Ressourcen dienen ausschließlich der Programmablage und der vom
Service erzeugten Vorschau. Beide Transportwege teilen bewusst einen Port,
damit der Browser keine zweite Service-Adresse konfigurieren muss.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
import logging
import math
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol, cast

from aiohttp import WSMsgType, web

from api.access import AccessRole, LanAccessPolicy
from api.schemas import ApiSchemaValidator, SchemaValidationError
from core.operation_log import OperationLog, Severity, current_month, record
from core.profile_manager import ProfileStoreError

_LOGGER = logging.getLogger("xoriand.api")

MAX_PROGRAM_BYTES = 1_048_576
DEFAULT_MAX_DEVIATION_MM = 0.05
_HEALTH_LINK_DEFAULTS = {
    "service": "disconnected",
    "linuxcnc": "failed",
    "hostmot2": "error",
    "modbus": "error",
}
_HEALTH_LINK_VALUES = {
    "service": {"connected", "disconnected"},
    "linuxcnc": {"starting", "connected", "failed"},
    "hostmot2": {"sim", "connected", "disconnected", "error", "not_configured"},
    "modbus": {"sim", "connected", "disconnected", "error", "not_configured"},
}
_DEFAULT_LOG_ENTRIES = 200
_MAXIMUM_LOG_ENTRIES = 1000
_PROGRAM_STATES = {"none", "loaded", "running", "paused", "tool_change", "finished", "error"}


class PreviewProvider(Protocol):
    """Erzeugt eine Vorschau aus bereits sicher aufgelöstem Programm und Kontext."""

    def __call__(
        self,
        name: str,
        path: Path,
        *,
        dry_run: bool,
        max_deviation_mm: float,
    ) -> object | Awaitable[object]:
        """Liefere ein Vorschau-Dokument synchron oder asynchron."""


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


class ProgramStore(Protocol):
    """Kleiner Adaptervertrag für die HTTP-Programmablage."""

    def list(self) -> list[object]:
        """Liefere beschreibende Programmdokumente in stabiler Reihenfolge."""

    def put(self, name: str, text: str | bytes) -> object:
        """Speichere ein Programm und liefere dessen Beschreibung."""

    def read(self, name: str) -> str:
        """Lies den unveränderten UTF-8-Programmtext."""

    def path_for(self, name: str) -> Path:
        """Gib den gesichert aufgelösten Speicherpfad zurück."""

    def delete(self, name: str) -> None:
        """Entferne ein gespeichertes Programm."""


class ProfileManager(Protocol):
    """Kapselt TOML-Entwürfe und die kontrollierte Profilaktivierung."""

    def list(self) -> list[object]:
        """Liefere Profilbeschreibungen."""

    def read(self, name: str) -> str:
        """Lies unverändertes TOML."""

    def put(self, name: str, text: str) -> object:
        """Speichere einen Entwurf und liefere seine Beschreibung."""

    def validate(self, name: str) -> object:
        """Validiere ein Profil vollständig."""

    def activate(self, name: str) -> object:
        """Beginne den kontrollierten Wechsel auf ein Profil."""

    def detect(self, name: str) -> object:
        """Führe die lesende Aktion ``controller.detect`` aus."""


@dataclass(eq=False)
class _ClientSession:
    """Pro Verbindung verwaltete Ausgabe-Synchronisation und anonyme Owner-id."""

    websocket: web.WebSocketResponse
    identifier: str
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    ready: bool = False
    role: AccessRole | None = None
    access_token: str | None = None
    peer: str | None = None
    status_task: asyncio.Task[None] | None = None
    held_jog: tuple[object, object] | None = None
    """Achse und Richtung des gehaltenen Jogs. Seine Erneuerungen gehören nicht ins Protokoll."""

    @property
    def origin(self) -> dict[str, object]:
        """Beschreibe den Absender für das Protokoll."""
        return {"client": self.identifier[:8], "peer": self.peer, "role": self.role}


class StatusWebSocketServer:
    """Liefert Status/Kommandos unter ``/ws`` und Programme unter ``/api/v1``."""

    def __init__(
        self,
        source: StatusSource,
        schema_validator: ApiSchemaValidator,
        command_handler: CommandHandler | None = None,
        *,
        program_store: ProgramStore | None = None,
        preview_provider: PreviewProvider | None = None,
        profile_manager: ProfileManager | None = None,
        operation_log: OperationLog | None = None,
        access_policy: LanAccessPolicy | None = None,
        peer_resolver: Callable[[web.Request], str | None] | None = None,
        host: str = "127.0.0.1",
        port: int = 8400,
        rate_hz: float = 10.0,
        event_poll_interval_seconds: float = 0.1,
        static_directory: Path | None = None,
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
        self._program_store = program_store
        self._preview_provider = preview_provider
        self._profile_manager = profile_manager
        self._operation_log = operation_log
        self._last_faults: dict[str, str] = {}
        self._access_policy = access_policy or LanAccessPolicy(None)
        self._peer_resolver = peer_resolver or (lambda request: request.remote)
        self._host = host
        self._port = port
        self._static_directory = _validated_static_directory(static_directory)
        self._interval_seconds = 1.0 / rate_hz
        self._event_poll_interval_seconds = event_poll_interval_seconds
        self._application = web.Application(client_max_size=MAX_PROGRAM_BYTES)
        self._application.add_routes(
            [
                web.get("/ws", self._handle_connection),
                web.get("/api/v1/health", self._get_health),
                web.get("/api/v1/log", self._get_log),
                web.get("/api/v1/log/{month}", self._get_log_file),
                web.get("/api/v1/profiles", self._list_profiles),
                web.post("/api/v1/profiles/{name:.*}/validate", self._validate_profile),
                web.post("/api/v1/profiles/{name:.*}/activate", self._activate_profile),
                web.post("/api/v1/profiles/{name:.*}/detect", self._detect_controller),
                web.put("/api/v1/profiles/{name:.*}", self._put_profile),
                web.get("/api/v1/profiles/{name:.*}", self._get_profile),
                web.get("/api/v1/programs", self._list_programs),
                # Der Platzhalter erfasst auch dekodierte Trennzeichen. Nur die
                # Ablage validiert den Namen, sodass Escape-Versuche immer eine
                # Vertragsfehlerantwort statt einer Router-404 erhalten.
                web.get("/api/v1/programs/{name:.*}/preview", self._get_preview),
                web.put("/api/v1/programs/{name:.*}", self._put_program),
                web.get("/api/v1/programs/{name:.*}", self._get_program),
                web.delete("/api/v1/programs/{name:.*}", self._delete_program),
            ]
        )
        if self._static_directory is not None:
            self._application.add_routes(
                [
                    web.get("/", self._get_ui_index),
                    web.get("/{asset_path:.*}", self._get_static_asset),
                ]
            )
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self._sessions: set[_ClientSession] = set()
        self._stopping = asyncio.Event()
        self._event_task: asyncio.Task[None] | None = None

    @property
    def bound_port(self) -> int:
        """Gib den tatsächlich gebundenen Port zurück, auch bei Port 0 in Tests."""
        server = self._site._server if self._site is not None else None
        if server is None or not server.sockets:
            message = "The status server is not running."
            raise RuntimeError(message)
        socket_name = server.sockets[0].getsockname()
        if not isinstance(socket_name, tuple) or len(socket_name) < 2:
            message = "Could not determine the status server port."
            raise RuntimeError(message)
        return int(socket_name[1])

    async def start(self) -> None:
        """Binde HTTP und Vollduplex-WebSocket an denselben Port."""
        if self._runner is not None:
            return
        self._stopping.clear()
        runner = web.AppRunner(self._application, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, self._host, self._port)
        try:
            await site.start()
        except Exception:
            await runner.cleanup()
            raise
        self._runner = runner
        self._site = site
        if self._command_handler is not None:
            self._event_task = asyncio.create_task(self._publish_events())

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
                    session.websocket.close(
                        code=1001,
                        message=b"Service is stopping",
                    )
                    for session in sessions
                ),
                return_exceptions=True,
            )
        self._sessions.clear()
        runner = self._runner
        self._site = None
        self._runner = None
        if runner is not None:
            await runner.cleanup()

    async def _handle_connection(self, request: web.Request) -> web.StreamResponse:
        websocket = web.WebSocketResponse(autoping=True)
        await websocket.prepare(request)
        peer = self._peer_resolver(request)
        access_token = request.headers.get("X-Xorian-Access")
        session = _ClientSession(
            websocket=websocket,
            identifier=uuid.uuid4().hex,
            peer=peer,
            role=self._access_policy.initial_role(peer, access_token),
            access_token=access_token,
        )
        self._sessions.add(session)
        try:
            if session.role is not None:
                await self._activate_session(session)
            await self._receive_commands(session)
        except SchemaValidationError:
            await websocket.close(code=1011, message=b"Service produced an invalid message")
        finally:
            await _cancel_task(session.status_task)
            self._access_policy.revoke(session.access_token)
            if self._command_handler is not None:
                await self._command_handler.client_disconnected(session.identifier)
            self._sessions.discard(session)
        return websocket

    async def _send_initial_status(self, session: _ClientSession) -> dict[str, object]:
        current_data = self._status_for_session(session)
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

    async def _activate_session(self, session: _ClientSession) -> None:
        """Beginne erst nach einer bestimmten Rolle mit dem Status-Stream."""
        previous_data = await self._send_initial_status(session)
        await self._send_pending_events(session)
        session.ready = True
        session.status_task = asyncio.create_task(
            self._stream_status(session, previous_data, sequence=1)
        )

    def _status_for_session(self, session: _ClientSession) -> dict[str, object]:
        role = session.role
        if role is None:
            raise RuntimeError("Unauthenticated session has no status role.")
        data = dict(self._source.snapshot())
        data["access"] = {"role": role, "lan_enabled": self._access_policy.lan_enabled}
        return data

    async def _send_pending_events(self, session: _ClientSession) -> None:
        """Liefere offene quittierbare Ereignisse auch nach einem UI-Reload erneut."""
        handler = self._command_handler
        pending_events = getattr(handler, "pending_events", None)
        if not callable(pending_events):
            return
        try:
            events = pending_events()
        except Exception as error:
            self._log_fault("Offene Ereignisse ließen sich nicht lesen", error)
            return
        for event in events:
            if not isinstance(event, dict):
                continue
            self._schema_validator.validate_event(event)
            await self._send_json(session, event)

    async def _stream_status(
        self,
        session: _ClientSession,
        previous_data: dict[str, object],
        sequence: int,
    ) -> None:
        try:
            while not self._stopping.is_set() and not session.websocket.closed:
                try:
                    await asyncio.wait_for(self._stopping.wait(), timeout=self._interval_seconds)
                    continue
                except TimeoutError:
                    pass
                current_data = self._status_for_session(session)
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
        except (ConnectionError, asyncio.CancelledError):
            return
        except SchemaValidationError:
            await session.websocket.close(code=1011, message=b"Service produced an invalid status")

    async def _receive_commands(self, session: _ClientSession) -> None:
        async for inbound in session.websocket:
            if inbound.type is WSMsgType.TEXT:
                try:
                    message = _parse_json(inbound.data)
                except ValueError:
                    await session.websocket.close(code=1003, message=b"Expected a JSON object")
                    return
                if not isinstance(message, Mapping):
                    await session.websocket.close(code=1008, message=b"Expected a command object")
                    return
                if message.get("type") == "access.authenticate":
                    await self._authenticate_session(session, message)
                    continue
                command_id = _valid_message_id(message)
                if command_id is None:
                    await session.websocket.close(code=1008, message=b"Command id is required")
                    return
                started = time.monotonic()
                try:
                    self._schema_validator.validate_command_request(message)
                except SchemaValidationError:
                    response = _invalid_params_response(command_id)
                    _log_command(session, message, response, started)
                    await self._send_json(session, response)
                    continue
                if session.role != "operator":
                    # SAFETY: Observer and unauthenticated LAN connections can
                    # never enter the command handler, even with handcrafted frames.
                    response = _rejected_response(
                        command_id, "forbidden", "Diese Verbindung darf nicht bedienen."
                    )
                else:
                    response = await self._execute_command(message, session.identifier, command_id)
                self._schema_validator.validate_command_response(response)
                _log_command(session, message, response, started)
                await self._send_json(session, response)
                continue
            if inbound.type is WSMsgType.BINARY:
                await session.websocket.close(code=1003, message=b"Expected a JSON text frame")
            return

    async def _authenticate_session(
        self, session: _ClientSession, message: Mapping[str, object]
    ) -> None:
        """Verarbeite die einzige nicht-maschinelle WebSocket-Nachricht vor Status."""
        message_id = _valid_message_id(message)
        if message_id is None:
            await session.websocket.close(code=1008, message=b"Authentication id is required")
            return
        try:
            self._schema_validator.validate_access_request(message)
        except SchemaValidationError:
            response = _access_response(message_id, accepted=False, reason="internal_error")
            self._schema_validator.validate_access_response(response)
            await self._send_json(session, response)
            return
        role = message["role"]
        pin = message["pin"]
        if role not in {"observer", "operator"} or not isinstance(pin, str):
            response = _access_response(message_id, accepted=False, reason="internal_error")
        else:
            result = await self._access_policy.authenticate(session.peer, role, pin)
            response = _access_response(
                message_id,
                accepted=result.accepted,
                role=result.role,
                token=result.token,
                reason=result.reason,
            )
            if result.accepted:
                session.role = result.role
                session.access_token = result.token
            record(
                "message",
                "info" if result.accepted else "warning",
                f"Anmeldung als {role} {'angenommen' if result.accepted else 'abgelehnt'}.",
                **{**session.origin, "role": role, "reason": result.reason},
            )
        self._schema_validator.validate_access_response(response)
        await self._send_json(session, response)
        if session.role is not None and not session.ready:
            await self._activate_session(session)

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
            _LOGGER.exception("%s ist gescheitert.", command.get("action"))
            return _rejected_response(
                command_id,
                "internal_error",
                "Das Kommando konnte nicht ausgeführt werden.",
            )

    async def _publish_events(self) -> None:
        if self._command_handler is None:
            return
        while not self._stopping.is_set():
            for event in self._drain_events():
                self._schema_validator.validate_event(event)
                if event["name"] != "control_failed":  # steht schon mit Ausgabe im Protokoll
                    record(
                        "message",
                        cast(Severity, event["severity"]),
                        str(event["message"]),
                        name=event["name"],
                    )
                await self._broadcast(event)
            try:
                await asyncio.wait_for(
                    self._stopping.wait(), timeout=self._event_poll_interval_seconds
                )
            except TimeoutError:
                continue

    def _drain_events(self) -> list[dict[str, object]]:
        """Kombiniere neue Lebenszyklus-Ereignisse mit LinuxCNC-Fehlern.

        ``drain_events`` kam erst mit M4 hinzu. Der Fallback hält die M3-
        Schnittstelle für schlanke Testdoubles und externe Adapter kompatibel.
        """
        if self._command_handler is None:
            return []
        events: list[dict[str, object]] = []
        # Fehler zuerst konsumieren: Der Command-Service kann damit einen
        # abgebrochenen Lauf von `program_finished` unterscheiden.
        try:
            errors = self._command_handler.drain_error_messages()
        except Exception as error:
            self._log_fault("Die Meldungen von LinuxCNC ließen sich nicht lesen", error)
            errors = []
        events.extend(_error_event(message) for message in errors)
        drain_events = getattr(self._command_handler, "drain_events", None)
        if callable(drain_events):
            try:
                drained = drain_events()
            except Exception as error:
                self._log_fault("Die Ereignisse des Service ließen sich nicht lesen", error)
                drained = []
            if isinstance(drained, list):
                events.extend(event for event in drained if isinstance(event, dict))
        return events

    def _log_fault(self, place: str, error: Exception) -> None:
        """Protokolliere einen Fehler, der sich in jedem Takt wiederholt, nur einmal."""
        if self._last_faults.get(place) != str(error):
            self._last_faults[place] = str(error)
            _LOGGER.error(place, exc_info=error)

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
            if not session.websocket.closed:
                await session.websocket.send_str(payload)

    async def _list_programs(self, request: web.Request) -> web.Response:
        denied = self._require_program_access(request, operator=False)
        if denied is not None:
            return denied
        store = self._require_program_store()
        if isinstance(store, web.Response):
            return store
        try:
            programs = [_descriptor_document(descriptor) for descriptor in store.list()]
        except Exception as error:
            return self._store_error_response(error)
        document = {"v": 1, "programs": programs}
        self._schema_validator.validate_program_list(document)
        return web.json_response(document)

    async def _get_health(self, request: web.Request) -> web.Response:
        """Liefere die für Kiosk und Updates relevante Bereitschaft knapp als HTTP."""
        del request
        document = self._health_document()
        self._schema_validator.validate_health(document)
        return web.json_response(document, status=200 if document["service"] == "ready" else 503)

    async def _get_log(self, request: web.Request) -> web.Response:
        """Liefere die neuesten Einträge des Protokolls."""
        log = self._require_log(request)
        if isinstance(log, web.Response):
            return log
        month = request.query.get("month", current_month())
        raw_limit = request.query.get("limit", str(_DEFAULT_LOG_ENTRIES))
        limit = int(raw_limit) if raw_limit.isascii() and raw_limit.isdigit() else 0
        if not 1 <= limit <= _MAXIMUM_LOG_ENTRIES:
            return self._http_error(
                "invalid_params", f"limit muss zwischen 1 und {_MAXIMUM_LOG_ENTRIES} liegen."
            )
        months = log.months()
        if month not in months and month != current_month():
            return self._http_error(
                "not_found", "Zu diesem Monat gibt es kein Protokoll.", status=404
            )
        document = {
            "v": 1,
            "months": months,
            "month": month,
            "entries": await asyncio.to_thread(log.entries, month, limit),
        }
        self._schema_validator.validate_log(document)
        return web.json_response(document)

    async def _get_log_file(self, request: web.Request) -> web.StreamResponse:
        """Liefere die Datei eines Monats zum Speichern."""
        log = self._require_log(request)
        if isinstance(log, web.Response):
            return log
        month = request.match_info["month"]
        path = log.path_for(month)
        if path is None:
            return self._http_error(
                "not_found", "Zu diesem Monat gibt es kein Protokoll.", status=404
            )
        return web.FileResponse(
            path,
            headers={
                "Content-Type": "application/x-ndjson; charset=utf-8",
                "Content-Disposition": f'attachment; filename="xoriancnc-{month}.jsonl"',
            },
        )

    def _require_log(self, request: web.Request) -> OperationLog | web.Response:
        if self._request_role(request) != "operator":
            return self._http_error(
                "forbidden", "Diese Verbindung darf das Protokoll nicht lesen.", status=403
            )
        if self._operation_log is None:
            return self._http_error(
                "internal_error", "Das Protokoll ist nicht verfügbar.", status=503
            )
        return self._operation_log

    async def _list_profiles(self, request: web.Request) -> web.Response:
        denied = self._require_profile_access(request)
        if denied is not None:
            return denied
        manager = self._require_profile_manager()
        if isinstance(manager, web.Response):
            return manager
        try:
            profiles = [_profile_descriptor_document(profile) for profile in manager.list()]
        except ProfileStoreError as error:
            return self._profile_store_error(error)
        document = {"v": 1, "profiles": profiles}
        self._schema_validator.validate_profile_list(document)
        return web.json_response(document)

    async def _get_profile(self, request: web.Request) -> web.Response:
        denied = self._require_profile_access(request)
        if denied is not None:
            return denied
        manager = self._require_profile_manager()
        if isinstance(manager, web.Response):
            return manager
        try:
            text = manager.read(request.match_info["name"])
        except ProfileStoreError as error:
            return self._profile_store_error(error)
        return web.Response(text=text, content_type="text/plain", charset="utf-8")

    async def _put_profile(self, request: web.Request) -> web.Response:
        denied = self._require_profile_access(request)
        if denied is not None:
            return denied
        manager = self._require_profile_manager()
        if isinstance(manager, web.Response):
            return manager
        if request.content_type != "text/plain":
            return self._profile_error(
                "invalid_params",
                "Der Profilentwurf muss text/plain; charset=utf-8 sein.",
                status=400,
            )
        try:
            body = await request.read()
        except web.HTTPRequestEntityTooLarge:
            return self._profile_error(
                "invalid_params", "Der Profilentwurf darf höchstens 1 MiB groß sein.", status=400
            )
        if len(body) > MAX_PROGRAM_BYTES:
            return self._profile_error(
                "invalid_params", "Der Profilentwurf darf höchstens 1 MiB groß sein.", status=400
            )
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            return self._profile_error(
                "invalid_params", "Der Profilentwurf muss gültiges UTF-8 sein.", status=400
            )
        try:
            descriptor = manager.put(request.match_info["name"], text)
        except ProfileStoreError as error:
            return self._profile_store_error(error)
        self._log_change("profile", request, f"Profil {request.match_info['name']} gespeichert.")
        document = {"v": 1, "profile": _profile_descriptor_document(descriptor)}
        self._schema_validator.validate_profile_put(document)
        return web.json_response(document)

    async def _validate_profile(self, request: web.Request) -> web.Response:
        denied = self._require_profile_access(request)
        if denied is not None:
            return denied
        manager = self._require_profile_manager()
        if isinstance(manager, web.Response):
            return manager
        try:
            result = manager.validate(request.match_info["name"])
        except ProfileStoreError as error:
            return self._profile_store_error(error)
        document = _as_profile_document(result)
        self._schema_validator.validate_profile_validation(document)
        return web.json_response(document)

    async def _activate_profile(self, request: web.Request) -> web.Response:
        denied = self._require_profile_access(request)
        if denied is not None:
            return denied
        manager = self._require_profile_manager()
        if isinstance(manager, web.Response):
            return manager
        try:
            result = manager.activate(request.match_info["name"])
        except ProfileStoreError as error:
            return self._profile_store_error(error)
        document = _as_profile_document(result)
        self._schema_validator.validate_profile_activation(document)
        if document["status"] == "rejected":
            self._log_change(
                "profile",
                request,
                f"Aktivierung von {document['name']} abgelehnt: {document['message']}",
                severity="warning",
            )
        status = 202 if document["status"] == "accepted" else 409
        return web.json_response(document, status=status)

    async def _detect_controller(self, request: web.Request) -> web.Response:
        denied = self._require_profile_access(request)
        if denied is not None:
            return denied
        manager = self._require_profile_manager()
        if isinstance(manager, web.Response):
            return manager
        name = request.match_info["name"]
        try:
            result = manager.detect(name)
        except ProfileStoreError as error:
            return self._profile_store_error(error)
        document = _as_profile_document(result, name)
        self._schema_validator.validate_controller_detection(document)
        return web.json_response(document)

    async def _get_ui_index(self, request: web.Request) -> web.FileResponse:
        """Liefere das gebaute Frontend nur vom gemeinsamen Service-Port aus."""
        del request
        static_directory = self._static_directory
        if static_directory is None:
            raise web.HTTPNotFound()
        response = web.FileResponse(static_directory / "index.html")
        response.headers["Cache-Control"] = "no-cache"
        return response

    async def _get_static_asset(self, request: web.Request) -> web.FileResponse:
        """Liefere ausschließlich reguläre Dateien innerhalb des UI-Build-Verzeichnisses."""
        static_directory = self._static_directory
        asset_path = request.match_info["asset_path"]
        if static_directory is None or not asset_path:
            raise web.HTTPNotFound()
        candidate = (static_directory / asset_path).resolve()
        try:
            candidate.relative_to(static_directory)
        except ValueError as error:
            raise web.HTTPNotFound() from error
        if not candidate.is_file():
            raise web.HTTPNotFound()
        response = web.FileResponse(candidate)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response

    def _health_document(self) -> dict[str, object]:
        """Erzeuge auch bei einem fehlerhaften Statuspoll eine vertragsgültige 503-Antwort."""
        try:
            snapshot = self._source.snapshot()
        except Exception as error:
            self._log_fault("Der Status ließ sich nicht lesen", error)
            return _degraded_health_document()
        raw_link = snapshot.get("link")
        raw_failure = raw_link.get("linuxcnc_failure") if isinstance(raw_link, Mapping) else None
        cause = raw_failure.get("cause") if isinstance(raw_failure, Mapping) else None
        raw_program = snapshot.get("program")
        link = _health_link(raw_link)
        program_state = _health_program_state(raw_program)
        is_ready = link["service"] == "connected" and link["linuxcnc"] == "connected"
        return {
            "v": 1,
            "service": "ready" if is_ready else "degraded",
            "linuxcnc": link["linuxcnc"],
            # Nur die Ursache, nicht die Ausgabe von LinuxCNC: Health liest jeder ohne Anmeldung.
            "cause": cause if isinstance(cause, str) else None,
            "link": link,
            "program_state": program_state,
        }

    async def _put_program(self, request: web.Request) -> web.Response:
        denied = self._require_program_access(request, operator=True)
        if denied is not None:
            return denied
        store = self._require_program_store()
        if isinstance(store, web.Response):
            return store
        if request.content_type != "text/plain":
            return self._http_error(
                "invalid_params", "Der Upload muss text/plain; charset=utf-8 sein."
            )
        try:
            body = await request.read()
        except web.HTTPRequestEntityTooLarge:
            return self._http_error(
                "invalid_params", "Das Programm darf höchstens 1 MiB groß sein."
            )
        if len(body) > MAX_PROGRAM_BYTES:
            return self._http_error(
                "invalid_params", "Das Programm darf höchstens 1 MiB groß sein."
            )
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            return self._http_error("invalid_params", "Das Programm muss gültiges UTF-8 sein.")
        handler = self._command_handler
        guard = getattr(handler, "ensure_program_write_allowed", None)
        if callable(guard):
            try:
                guard(request.match_info["name"])
            except Exception as error:
                return self._store_error_response(error)
        try:
            descriptor = store.put(request.match_info["name"], text)
        except Exception as error:
            return self._store_error_response(error)
        reloaded = False
        reload_program = getattr(handler, "program_file_saved", None)
        if callable(reload_program):
            try:
                reloaded = bool(reload_program(request.match_info["name"]))
            except Exception as error:
                return self._store_error_response(error)
        self._log_change(
            "program",
            request,
            f"Programm {request.match_info['name']} gespeichert, {len(body)} Byte.",
        )
        document = {"v": 1, "program": _descriptor_document(descriptor), "reloaded": reloaded}
        self._schema_validator.validate_program_upload(document)
        return web.json_response(document, status=201)

    async def _get_program(self, request: web.Request) -> web.Response:
        denied = self._require_program_access(request, operator=False)
        if denied is not None:
            return denied
        store = self._require_program_store()
        if isinstance(store, web.Response):
            return store
        try:
            text = store.read(request.match_info["name"])
        except Exception as error:
            return self._store_error_response(error)
        return web.Response(text=text, content_type="text/plain", charset="utf-8")

    async def _delete_program(self, request: web.Request) -> web.Response:
        denied = self._require_program_access(request, operator=True)
        if denied is not None:
            return denied
        store = self._require_program_store()
        if isinstance(store, web.Response):
            return store
        try:
            store.delete(request.match_info["name"])
        except Exception as error:
            return self._store_error_response(error)
        self._log_change("program", request, f"Programm {request.match_info['name']} gelöscht.")
        return web.Response(status=204)

    async def _get_preview(self, request: web.Request) -> web.Response:
        denied = self._require_program_access(request, operator=False)
        if denied is not None:
            return denied
        store = self._require_program_store()
        if isinstance(store, web.Response):
            return store
        if self._preview_provider is None:
            return self._http_error(
                "internal_error", "Die Vorschau ist nicht verfügbar.", status=503
            )
        preview_request = _preview_request(request)
        if preview_request is None:
            return self._http_error(
                "invalid_params",
                "max_deviation_mm oder dry_run ist ungültig.",
            )
        deviation, dry_run = preview_request
        name = request.match_info["name"]
        try:
            path = store.path_for(name)
            document = self._preview_provider(
                name, path, dry_run=dry_run, max_deviation_mm=deviation
            )
            if inspect.isawaitable(document):
                document = await document
            self._schema_validator.validate_preview(document)
        except Exception as error:
            return self._preview_error_response(error)
        if not isinstance(document, Mapping):
            return self._http_error(
                "internal_error", "Die Vorschauantwort ist ungültig.", status=500
            )
        return web.json_response(dict(document))

    def _log_change(
        self,
        kind: Literal["program", "profile"],
        request: web.Request,
        text: str,
        *,
        severity: Severity = "info",
    ) -> None:
        """Halte eine Änderung über HTTP fest."""
        record(kind, severity, text, peer=self._peer_resolver(request))

    def _require_program_store(self) -> ProgramStore | web.Response:
        if self._program_store is None:
            return self._http_error(
                "internal_error", "Die Programmablage ist nicht verfügbar.", status=503
            )
        return self._program_store

    def _request_role(self, request: web.Request) -> AccessRole | None:
        return self._access_policy.initial_role(
            self._peer_resolver(request), request.headers.get("X-Xorian-Access")
        )

    def _require_program_access(
        self, request: web.Request, *, operator: bool
    ) -> web.Response | None:
        role = self._request_role(request)
        if role is None or (operator and role != "operator"):
            return self._http_error(
                "forbidden",
                "Diese Verbindung darf diese Programmoperation nicht ausführen.",
                status=403,
            )
        return None

    def _require_profile_access(self, request: web.Request) -> web.Response | None:
        if self._request_role(request) != "operator":
            return self._profile_error(
                "forbidden", "Diese Verbindung darf keine Profile bedienen.", status=403
            )
        return None

    def _require_profile_manager(self) -> ProfileManager | web.Response:
        if self._profile_manager is None:
            return self._profile_error(
                "internal_error", "Die Profilverwaltung ist nicht verfügbar.", status=503
            )
        return self._profile_manager

    def _profile_store_error(self, error: ProfileStoreError) -> web.Response:
        reason = error.reason
        status = 404 if reason == "not_found" else 400 if reason == "invalid_params" else 500
        return self._profile_error(reason, str(error), status=status)

    def _profile_error(self, reason: str, message: str, *, status: int) -> web.Response:
        document = {"v": 1, "reason": reason, "message": message}
        self._schema_validator.validate_profile_error(document)
        return web.json_response(document, status=status)

    def _store_error_response(self, error: Exception) -> web.Response:
        reason = _contract_reason(error, fallback="internal_error")
        if reason == "not_found":
            status = 404
            fallback = "Das angeforderte Programm wurde nicht gefunden."
        elif reason == "invalid_params":
            status = 400
            fallback = "Der Programmname oder -inhalt ist ungültig."
        elif reason == "busy":
            status = 409
            fallback = "Das laufende Programm darf nicht gespeichert werden."
        else:
            status = 500
            reason = "internal_error"
            fallback = "Die Programmablage konnte nicht verwendet werden."
            _LOGGER.error(fallback, exc_info=error)
        return self._http_error(reason, _error_message(error, fallback), status=status)

    def _preview_error_response(self, error: Exception) -> web.Response:
        reason = _contract_reason(error, fallback="program_invalid")
        if reason == "not_found":
            return self._http_error(
                "not_found", _error_message(error, "Das Programm wurde nicht gefunden."), status=404
            )
        if reason == "internal_error":
            self._log_fault("Die Vorschau ist gescheitert", error)
            return self._http_error(
                "internal_error",
                _error_message(error, "Die Vorschau ist derzeit nicht verfügbar."),
                status=500,
            )
        if reason not in {"invalid_params", "program_invalid"}:
            reason = "program_invalid"
        line = getattr(error, "line", None)
        valid_line = line if isinstance(line, int) and line >= 1 else None
        return self._http_error(
            reason,
            _error_message(error, "Das Programm konnte nicht für die Vorschau gelesen werden."),
            status=422 if reason == "program_invalid" else 400,
            line=valid_line,
        )

    def _http_error(
        self,
        reason: str,
        message: str,
        *,
        status: int = 400,
        line: int | None = None,
    ) -> web.Response:
        document: dict[str, object] = {"error": reason, "reason": reason, "message": message}
        if line is not None:
            document["line"] = line
        self._schema_validator.validate_http_error(document)
        return web.json_response(document, status=status)


def _validated_static_directory(static_directory: Path | None) -> Path | None:
    """Erlaube statisches Hosting nur für einen vollständigen, lokalen UI-Build."""
    if static_directory is None:
        return None
    resolved_directory = static_directory.expanduser().resolve()
    if not resolved_directory.is_dir() or not (resolved_directory / "index.html").is_file():
        message = f"UI build directory must contain index.html: {resolved_directory}"
        raise ValueError(message)
    return resolved_directory


def _health_link(raw_link: object) -> dict[str, str]:
    """Normalisiere einen möglicherweise fehlerhaften Adapterstatus für Health."""
    link = dict(_HEALTH_LINK_DEFAULTS)
    if not isinstance(raw_link, Mapping):
        return link
    for name, allowed_values in _HEALTH_LINK_VALUES.items():
        value = raw_link.get(name)
        if isinstance(value, str) and value in allowed_values:
            link[name] = value
    return link


def _health_program_state(raw_program: object) -> str:
    if not isinstance(raw_program, Mapping):
        return "none"
    value = raw_program.get("state")
    return value if isinstance(value, str) and value in _PROGRAM_STATES else "none"


def _degraded_health_document() -> dict[str, object]:
    link = dict(_HEALTH_LINK_DEFAULTS)
    return {
        "v": 1,
        "service": "degraded",
        "linuxcnc": link["linuxcnc"],
        "cause": "Der Status ließ sich nicht lesen.",
        "link": link,
        "program_state": "none",
    }


def _descriptor_document(descriptor: object) -> dict[str, object]:
    as_document = getattr(descriptor, "as_document", None)
    if callable(as_document):
        document = as_document()
        if isinstance(document, Mapping):
            return dict(document)
    if isinstance(descriptor, Mapping):
        return dict(descriptor)
    fields = ("name", "size_bytes", "modified_at")
    document = {field: getattr(descriptor, field) for field in fields}
    modified_at = document["modified_at"]
    if isinstance(modified_at, datetime):
        document["modified_at"] = modified_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return document


def _profile_descriptor_document(descriptor: object) -> dict[str, object]:
    document = _as_profile_document(descriptor)
    return {"name": document["name"], "draft": document["draft"], "active": document["active"]}


def _as_profile_document(value: object, *arguments: object) -> dict[str, object]:
    as_document = getattr(value, "as_document", None)
    if callable(as_document):
        document = as_document(*arguments)
        if isinstance(document, Mapping):
            return dict(document)
    if isinstance(value, Mapping):
        return dict(value)
    message = "Profile manager returned an invalid document."
    raise RuntimeError(message)


def _preview_request(request: web.Request) -> tuple[float, bool] | None:
    if set(request.query) - {"max_deviation_mm", "dry_run"}:
        return None
    raw_value = request.query.get("max_deviation_mm")
    if raw_value is None:
        value = DEFAULT_MAX_DEVIATION_MM
    else:
        try:
            value = float(raw_value)
        except ValueError:
            return None
    if not math.isfinite(value) or value <= 0:
        return None
    raw_dry_run = request.query.get("dry_run", "false")
    if raw_dry_run not in {"true", "false"}:
        return None
    return value, raw_dry_run == "true"


def _contract_reason(error: Exception, *, fallback: str) -> str:
    reason = getattr(error, "reason", None)
    return reason if isinstance(reason, str) else fallback


def _error_message(error: Exception, fallback: str) -> str:
    message = str(error).strip()
    return message or fallback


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


def _log_command(
    session: _ClientSession,
    command: Mapping[str, object],
    response: Mapping[str, object],
    started: float,
) -> None:
    """Halte ein Kommando mit Absender, Ergebnis und Dauer fest."""
    action = command.get("action")
    params = command.get("params")
    accepted = response["status"] == "accepted"
    if action == "jog.start" and accepted and isinstance(params, Mapping):
        # Die UI erneuert einen gehaltenen Jog viermal je Sekunde. Es zählt nur der Beginn.
        jog = (params.get("axis"), params.get("direction"))
        if session.held_jog == jog:
            return
        session.held_jog = jog
    elif action != "jog.start":
        session.held_jog = None
    if action == "tool.table.get" and accepted:
        return
    severity: Severity = "info" if accepted else "warning"
    if response.get("reason") in {"internal_error", "control_failed"}:
        severity = "error"
    result = "angenommen" if accepted else f"abgelehnt: {response.get('message')}"
    record(
        "command",
        severity,
        f"{action} {result}",
        action=action,
        params=params,
        status=response["status"],
        reason=response.get("reason"),
        duration_ms=round((time.monotonic() - started) * 1000.0, 1),
        **session.origin,
    )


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


def _access_response(
    message_id: str,
    *,
    accepted: bool,
    role: AccessRole | None = None,
    token: str | None = None,
    reason: str | None = None,
) -> dict[str, object]:
    """Erzeuge eine PIN-freie Antwort des LAN-Anmeldehandshakes."""
    response: dict[str, object] = {
        "v": 1,
        "type": "access.response",
        "id": message_id,
        "status": "accepted" if accepted else "rejected",
    }
    if accepted:
        if role is None or token is None:
            raise ValueError("Accepted access response requires role and token.")
        response["role"] = role
        response["access_token"] = token
    else:
        response["reason"] = reason or "internal_error"
    return response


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
