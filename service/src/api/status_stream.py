"""Gemeinsamer HTTP- und WebSocket-Server für den XorianCNC-Service.

Der WebSocket bleibt der alleinige Kanal für Zustände und Maschinenkommandos.
Die HTTP-Ressourcen dienen ausschließlich der Programmablage und der vom
Service erzeugten Vorschau. Beide Transportwege teilen bewusst einen Port,
damit der Browser keine zweite Service-Adresse konfigurieren muss.

Es gibt zwei Zugänge mit denselben Wegen: am Rechner und, wenn er freigegeben ist, im Netz
(ADR-0028). Was jemand darf, entscheidet nur der Zugang, an dem er sich angemeldet hat.
"""

from __future__ import annotations

import asyncio
import errno
import json
import logging
import math
import re
import time
import uuid
from collections.abc import Callable, Collection, Coroutine, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol, cast

from aiohttp import WSMsgType, web
from aiohttp.typedefs import Handler

from api.access import AccessRole, Admission, Entrance, KeyGate
from api.command_log import CommandLog
from api.loop_lag import LoopLag
from api.message_store import MessageStore
from api.network_access import (
    NETWORK_PORT,
    LimitedListener,
    NetworkAccess,
    NetworkAccessError,
    PasswordGate,
)
from api.outbox import Outbox
from api.schemas import ApiSchemaValidator, SchemaValidationError
from api.status_reader import StatusReader, StatusSource
from api.stop_memory import Stop, StopMemory
from api.storage_http import BackupStore, StorageRoutes
from config.profile_text import ProfileTextError, edited
from core.operation_log import FaultLog, OperationLog, Severity, current_month, record
from core.preview.job import DEFAULT_MAX_DEVIATION_MM, PreviewError
from core.profile_manager import TOO_LONG, ProfileStoreError
from core.program_store import ProgramStoreError
from core.state_machine import OUTDATED_AFTER_SECONDS, STOPPING_ACTIONS
from core.sticks import Sticks
from core.stored_text import StoredText, UnseenTextError, version_of
from core.texts import seconds_text

_LOGGER = logging.getLogger("xoriand.api")

MAX_PROGRAM_BYTES = 1_048_576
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
_NEVER_CACHED = {"Cache-Control": "no-store"}
_ONE_VERSION = re.compile(r'"([0-9a-f]{64})"')
_NETWORK_RETRY_SECONDS = 30.0
_WRONG_ADDRESS = (
    "XorianCNC antwortet unter dieser Adresse nicht. Es gelten nur die Namen, die beim Einrichten "
    "des Zugangs angegeben wurden. Am Rechner der Maschine ist es http://127.0.0.1:8400."
)
_NETWORK_CLOSED: Mapping[str, str | None] = {"state": "closed", "address": None, "cause": None}
# Ein Client mit verstopfter Leitung nimmt nichts mehr an, auch keinen Abschied.
_FAREWELL_SECONDS = 1.0
_DEFAULT_LOG_ENTRIES = 200
_MAXIMUM_LOG_ENTRIES = 1000
# So oft sieht eine Vorschau nach, ob noch jemand auf sie wartet.
_LISTENS_EVERY_SECONDS = 0.5
# Mehr Kommandos hat kein Bediener gleichzeitig offen.
_MAXIMUM_OPEN_COMMANDS = 32
# So oft fragt der Service, ob ein Gerät noch da ist. Es hat halb so lange Zeit für die Antwort.
_PING_SECONDS = 5.0
_SCREEN_AGENT = "XorianScreen"
"""So nennt sich das Fenster am Bildschirm der Maschine. Rechte hat es davon keine."""
_SILENT_AFTER_SECONDS = 10.0
"""Kam so lange nichts von einem Fenster, kann dort auch niemand mehr anhalten."""
# Unter diesen Namen erreicht ein Browser den Zugang am Rechner. Von außen kommt niemand herein.
_LOCAL_ADDRESS = "127.0.0.1"
_LOCAL_PORT = 8400
LOCAL_URL = f"http://{_LOCAL_ADDRESS}:{_LOCAL_PORT}"
_LOCAL_NAMES = (_LOCAL_ADDRESS, "localhost")
# Sonst verbraucht eine einzige Seite alle Dateinummern, und niemand kommt mehr herein.
_LOCAL_CONNECTIONS = 32
# Mehr braucht weder eine Anmeldung noch jemand, der nur zusieht.
_LONGEST_FROM_STRANGER = 2048
_LONGEST_MESSAGE = 4 * 1024 * 1024
# Wer im Netz so lange für die Verschlüsselung braucht, will nichts sehen.
_HANDSHAKE_SECONDS = 5.0
_ACCESS_HEADER = "X-Xorian-Access"
_ENTRANCE = web.AppKey("entrance", Entrance)
# Keine fremde Seite darf eine Antwort einbetten oder die Oberfläche in einem Rahmen zeigen.
_PROTECTION = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self' "
    "'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}
# ``sent_at`` ist auf Millisekunden gerundet und darf dadurch etwas in der Zukunft liegen.
_CLOCK_TOLERANCE_SECONDS = 0.1
# SAFETY: Behind a slow line the renewals of a held jog go on arriving after the release, exactly as
# late as the stop itself. So they count from what the operator saw and not from their arrival. The
# axis begins to brake at the latest 0.7 s after the release, whatever the line does.
_HELD_JOG = frozenset({"jog.start", "jog.renew"})
# SAFETY: Whoever confirms a tool change and sees nothing happen puts the hand back in. A late
# confirmation would meet it there. Whoever presses „Fortsetzen“ again goes on past the next M0.
_ONLY_FRESH_SECONDS = 0.5
_ONLY_FRESH = {
    **dict.fromkeys(
        _HELD_JOG,
        "Die Verbindung ist zu langsam für gehaltenes Joggen ({late}). In Schritten geht es.",
    ),
    "tool_change.confirm": "Die Verbindung war zu langsam ({late}). Der Wechsel ist nicht "
    "bestätigt, bitte noch einmal halten.",
    "program.resume": "Die Verbindung war zu langsam ({late}). Das Programm geht nicht weiter, "
    "bitte noch einmal halten.",
}
# So alt sind Werte auch bei guter Leitung: Der Status kommt alle 0,1 s.
_USUAL_AGE_SECONDS = 0.2


class ProgramService(Protocol):
    """Kennt das geladene Programm und rechnet Vorschauen."""

    def loaded_program(self) -> bytes | None:
        """Liefere den Text der Laufkopie, ``None`` ohne geladenes Programm."""

    def program_source_changed(self, name: str) -> None:
        """Ein gespeichertes Programm ist neu, geändert oder gelöscht."""

    async def loaded_program_preview(self) -> Path:
        """Rechne die Vorschau der Laufkopie. Zurück kommt das fertige Dokument."""

    async def draft_preview(
        self, name: str, text: str, max_deviation_mm: float, *, has_paths: bool = True
    ) -> Path:
        """Rechne die Vorschau eines noch nicht gespeicherten Textes."""

    async def stored_program_preview(self, name: str, max_deviation_mm: float) -> Path:
        """Rechne die Vorschau eines gespeicherten Programms."""


class CommandHandler(Protocol):
    """Führt ein schema-valides Kommando für eine WebSocket-Sitzung aus."""

    async def execute(
        self, command: Mapping[str, object], client_id: str, arrived_at: float
    ) -> dict[str, object]:
        """Liefere genau eine schema-konforme Kommandoantwort."""

    async def client_disconnected(self, client_id: str) -> None:
        """Behandle den Verlust einer WebSocket-Sitzung."""

    async def close(self) -> None:
        """Stoppe sicherheitsrelevante, noch laufende Operationen."""

    def drain_events(self) -> list[dict[str, object]]:
        """Liefere jedes neue Ereignis genau einmal."""


class ProgramStore(Protocol):
    """Kleiner Adaptervertrag für die HTTP-Programmablage."""

    def list(self) -> list[object]:
        """Liefere beschreibende Programmdokumente in stabiler Reihenfolge."""

    def put(self, name: str, text: str | bytes, seen: str | None = None) -> object:
        """Speichere ein Programm und liefere dessen Beschreibung. ``seen`` ist die Fassung, die es
        ersetzen soll."""

    def read(self, name: str) -> str:
        """Lies den unveränderten UTF-8-Programmtext."""

    def path_for(self, name: str) -> Path:
        """Gib den gesichert aufgelösten Speicherpfad zurück."""

    def delete(self, name: str, seen: str | None = None) -> None:
        """Entferne ein gespeichertes Programm, und zwar die Fassung ``seen``."""


class ProfileManager(Protocol):
    """Kapselt TOML-Entwürfe und die kontrollierte Profilaktivierung."""

    def list(self) -> list[object]:
        """Liefere Profilbeschreibungen."""

    def read_stored(self, name: str) -> StoredText:
        """Lies unverändertes TOML samt seiner Fassung."""

    def put(self, name: str, text: str, seen: str | None = None) -> object:
        """Speichere einen Entwurf und liefere seine Beschreibung. ``seen`` ist die Fassung, die er
        ersetzen soll."""

    def validate(self, name: str) -> object:
        """Validiere ein Profil vollständig."""

    def activate(
        self,
        name: str,
        content: str,
        confirmed: Collection[str],
        *,
        is_the_same_machine: bool = False,
    ) -> object:
        """Beginne den kontrollierten Wechsel auf ein Profil mit genau diesem Wortlaut, dessen
        Warnungen bestätigt sind."""

    def detect(self, name: str) -> object:
        """Führe die lesende Aktion ``controller.detect`` aus."""


@dataclass(eq=False)
class _ClientSession:
    """Eine Verbindung mit ihrer Rolle, ihrer Warteschlange und ihren offenen Kommandos."""

    websocket: web.WebSocketResponse
    transport: asyncio.Transport
    outbox: Outbox
    entrance: Entrance
    identifier: str = field(default_factory=lambda: uuid.uuid4().hex)
    ready: bool = False
    """Ob sie Status und Meldungen bekommt. Das beginnt erst mit einer Rolle."""
    role: AccessRole | None = None
    access_token: str | None = None
    peer: str | None = None
    is_screen: bool = False
    """Ob es das Fenster am Bildschirm der Maschine ist (``deploy/screen``)."""
    commands: set[asyncio.Task[None]] = field(default_factory=set)
    heard_at: float = field(default_factory=time.monotonic)
    """Wann zuletzt etwas von ihr kam. Eine Oberfläche fragt jede Sekunde nach der Uhrzeit."""
    log: CommandLog = field(init=False)

    def __post_init__(self) -> None:
        self.log = CommandLog(self.identifier, self.peer)


@dataclass(frozen=True)
class _NetworkServer:
    """Der laufende Zugang im Netz."""

    runner: web.AppRunner
    server: asyncio.Server


class StatusWebSocketServer:
    """Liefert Status/Kommandos unter ``/ws`` und Programme unter ``/api/v1``."""

    def __init__(
        self,
        source: StatusSource,
        schema_validator: ApiSchemaValidator,
        command_handler: CommandHandler | None = None,
        *,
        access_key: str,
        open_network: Callable[[], NetworkAccess | None] = lambda: None,
        program_store: ProgramStore | None = None,
        program_service: ProgramService | None = None,
        profile_manager: ProfileManager | None = None,
        operation_log: OperationLog | None = None,
        port: int = _LOCAL_PORT,
        network_port: int = NETWORK_PORT,
        rate_hz: float = 10.0,
        event_poll_interval_seconds: float = 0.1,
        static_directory: Path | None = None,
        release: str = "dev",
        backups: BackupStore | None = None,
        sticks: Sticks | None = None,
    ) -> None:
        """``release`` ist der Name der laufenden Version, siehe ``xoriand.release``."""
        if not 10.0 <= rate_hz <= 20.0:
            message = "rate_hz must be between 10 and 20."
            raise ValueError(message)
        if event_poll_interval_seconds <= 0:
            message = "event_poll_interval_seconds must be greater than zero."
            raise ValueError(message)
        self._schema_validator = schema_validator
        self._command_handler = command_handler
        self._program_store = program_store
        self._program_service = program_service
        self._profile_manager = profile_manager
        self._operation_log = operation_log
        self._release = release
        self._storage = (
            None
            if backups is None or sticks is None
            else StorageRoutes(backups, sticks, schema_validator, self._request_role)
        )
        self._faults = FaultLog(_LOGGER)
        self._source = source
        self._status = StatusReader(source, schema_validator, self._faults)
        self._messages = MessageStore(schema_validator, self._faults)
        self._local = Entrance(KeyGate(access_key), "http", _LOCAL_NAMES)
        self._open_network = open_network
        self._port = port
        self._network_port = network_port
        self._static_directory = _validated_static_directory(static_directory)
        self._interval_seconds = 1.0 / rate_hz
        self._event_poll_interval_seconds = event_poll_interval_seconds
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self._network: _NetworkServer | None = None
        self._network_state = _NETWORK_CLOSED
        self._sessions: set[_ClientSession] = set()
        self._stops = StopMemory()
        self._stopping = asyncio.Event()
        self._tasks: tuple[asyncio.Task[None], ...] = ()
        self._lag = LoopLag()

    def _application(self, entrance: Entrance) -> web.Application:
        """Baue die Wege eines Zugangs. Es sind an beiden dieselben."""
        # SAFETY: The middleware sees every request before any route does, those that nobody has
        # thought of yet included.
        application = web.Application(
            client_max_size=MAX_PROGRAM_BYTES, middlewares=[self._turn_away_strangers]
        )
        application[_ENTRANCE] = entrance
        application.on_response_prepare.append(_protect)
        application.add_routes(
            [
                web.get("/ws", self._handle_connection),
                web.get("/api/v1/health", self._get_health),
                web.get("/api/v1/log", self._get_log),
                web.get("/api/v1/log/{month}", self._get_log_file),
                web.get("/api/v1/profiles", self._list_profiles),
                web.post("/api/v1/profile-edit", self._edit_profile),
                web.post("/api/v1/profiles/{name:.*}/validate", self._validate_profile),
                web.post("/api/v1/profiles/{name:.*}/activate", self._activate_profile),
                web.post("/api/v1/profiles/{name:.*}/detect", self._detect_controller),
                web.put("/api/v1/profiles/{name:.*}", self._put_profile),
                web.delete("/api/v1/profiles/{name:.*}", self._delete_profile),
                web.get("/api/v1/profiles/{name:.*}/activated", self._get_activated_profile),
                web.get("/api/v1/profiles/{name:.*}", self._get_profile),
                web.get("/api/v1/programs", self._list_programs),
                # Der Platzhalter erfasst auch dekodierte Trennzeichen. Nur die
                # Ablage validiert den Namen, sodass Escape-Versuche immer eine
                # Vertragsfehlerantwort statt einer Router-404 erhalten.
                web.get("/api/v1/programs/{name:.*}/preview", self._get_preview),
                web.post("/api/v1/programs/{name:.*}/preview", self._post_preview),
                web.put("/api/v1/programs/{name:.*}", self._put_program),
                web.get("/api/v1/programs/{name:.*}", self._get_program),
                web.delete("/api/v1/programs/{name:.*}", self._delete_program),
                web.get("/api/v1/loaded-program", self._get_loaded_program),
                web.get("/api/v1/loaded-program/preview", self._get_loaded_preview),
            ]
        )
        if self._storage is not None:
            application.add_routes(self._storage.routes())
        if self._static_directory is not None:
            application.add_routes(
                [
                    web.get("/", self._get_ui_index),
                    web.get("/{asset_path:.*}", self._get_static_asset),
                ]
            )
        return application

    @property
    def address(self) -> str:
        """Nenne die Adresse der Oberfläche am Rechner."""
        return self._local.address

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
        runner = self._runner_for(self._local)
        await runner.setup()
        site = web.TCPSite(runner, _LOCAL_ADDRESS, self._port)
        try:
            await site.start()
        except Exception:
            await runner.cleanup()
            raise
        self._runner = runner
        self._site = site
        self._local.listen_on(self.bound_port)
        await self._start_network()
        self._lag.restart()
        self._tasks = tuple(
            asyncio.create_task(self._repeat(interval_seconds, work))
            for interval_seconds, work in (
                (self._interval_seconds, self._publish_status),
                (self._event_poll_interval_seconds, self._publish_events),
                (self._interval_seconds, self._limit_connections),
                (_NETWORK_RETRY_SECONDS, self._retry_network),
            )
        )

    def _runner_for(self, entrance: Entrance) -> web.AppRunner:
        return web.AppRunner(
            self._application(entrance), access_log=None, shutdown_timeout=_FAREWELL_SECONDS
        )

    async def _start_network(self) -> None:
        """Öffne den Zugang im Netz, falls er freigegeben ist.

        SAFETY: Whatever is wrong with it, the machine's own screen is served without it.
        """
        if self._network is not None:
            return
        state, address = _NETWORK_CLOSED, None
        # SAFETY: Nothing that is wrong with the release may reach the caller, whatever it is.
        try:
            access = await asyncio.to_thread(self._open_network)
            if access is not None:
                address = access.address
                self._network, entrance = await self._listen_in_network(access)
                state = {"state": "open", "address": entrance.address, "cause": None}
        except Exception as error:
            cause = _network_problem(error, address, self._network_port)
            state = {"state": "failed", "address": None, "cause": cause}
        if state == self._network_state:
            return
        self._network_state = state
        if state["state"] == "failed":
            record("access", "error", f"Der Zugang im Netz ist zu: {state['cause']}")
        elif state["state"] == "open":
            record("access", "info", f"Andere Geräte können unter {state['address']} zusehen.")
        for session in self._sessions:
            if session.role is not None:
                session.outbox.grant({"role": session.role, "network": state})

    async def _listen_in_network(self, access: NetworkAccess) -> tuple[_NetworkServer, Entrance]:
        entrance = Entrance(PasswordGate(access.password_hash), "https", access.names)
        listener = LimitedListener(access.address, self._network_port)
        entrance.listen_on(int(listener.getsockname()[1]))
        runner = self._runner_for(entrance)
        try:
            await runner.setup()
            assert runner.server is not None
            server = await asyncio.get_running_loop().create_server(
                runner.server,
                sock=listener,
                ssl=access.encryption,
                ssl_handshake_timeout=_HANDSHAKE_SECONDS,
            )
        except Exception:
            listener.close()
            await runner.cleanup()
            raise
        return _NetworkServer(runner, server), entrance

    async def _retry_network(self) -> None:
        """Versuche es noch einmal. Beim Hochfahren fehlt dem Rechner oft noch seine Adresse."""
        if self._network_state["state"] == "failed":
            await self._start_network()

    async def close(self) -> None:
        """Halte die Maschine an, verabschiede die Clients und beende den Server sauber."""
        self._stopping.set()
        # Das Aufräumen dauert Sekunden. Kein Client soll so lange veraltete Werte zeigen.
        farewell = asyncio.gather(
            *(
                session.websocket.close(code=1001, message=b"Service is stopping")
                for session in tuple(self._sessions)
            ),
            return_exceptions=True,
        )
        if self._command_handler is not None:
            # SAFETY: Stopping the machine waits for no client, a farewell may take seconds.
            await self._command_handler.close()
            # Dass dabei ein Programm endete, gehört ins Protokoll.
            await self._attempt(self._publish_events)
        with suppress(TimeoutError):
            await asyncio.wait_for(farewell, _FAREWELL_SECONDS)
        for task in self._tasks:
            await _cancel_task(task)
        self._tasks = ()
        self._sessions.clear()
        network, self._network = self._network, None
        if network is not None:
            network.server.close()
            await network.runner.cleanup()
        runner = self._runner
        self._site = None
        self._runner = None
        if runner is not None:
            await runner.cleanup()

    @web.middleware
    async def _turn_away_strangers(
        self, request: web.Request, handler: Handler
    ) -> web.StreamResponse:
        """Lass nur die eigene Oberfläche und Programme ohne Browser herein.

        SAFETY: Before this, any web page opened on the machine's computer could move the axes
        (B-19).
        """
        objection = request.app[_ENTRANCE].objection(request.headers)
        if objection is None:
            return await handler(request)
        self._faults.note("access", f"Fremde Anfrage abgewiesen: {objection}")
        if "text/html" in request.headers.get("Accept", ""):
            # Hier steht ein Mensch vor dem Browser, vielleicht nur mit dem falschen Namen.
            # `Sec-Fetch-Dest` verrät es nicht. Zu einer Adresse, der er nicht traut, schickt der
            # Browser es gar nicht erst mit.
            response = web.Response(text=_WRONG_ADDRESS, status=403)
        else:
            response = self._http_error(
                "forbidden",
                "Unter dieser Adresse oder von dieser Seite aus ist die Oberfläche nicht "
                "erreichbar.",
                status=403,
            )
        response.force_close()
        return response

    async def _handle_connection(self, request: web.Request) -> web.StreamResponse:
        if self._stopping.is_set():
            raise web.HTTPServiceUnavailable
        # SAFETY: No compression. It runs in threads that may all be waiting for a hanging disk, and
        # then neither status nor answers leave the service any more.
        entrance = request.app[_ENTRANCE]
        # Aus dem Netz kommt nie etwas Großes, auch nicht vor der Anmeldung.
        longest = _LONGEST_MESSAGE if entrance.is_local else _LONGEST_FROM_STRANGER
        websocket = web.WebSocketResponse(
            autoping=True, heartbeat=_PING_SECONDS, compress=False, max_msg_size=longest
        )
        await websocket.prepare(request)
        transport = request.transport
        if transport is None:  # Das Gerät ist schon wieder weg.
            return websocket
        session = _ClientSession(
            websocket=websocket,
            transport=transport,
            outbox=Outbox(websocket.send_str, transport.abort),
            entrance=entrance,
            peer=request.remote,
            is_screen=_SCREEN_AGENT in request.headers.get("User-Agent", "").split(),
        )
        self._sessions.add(session)
        sending = asyncio.create_task(self._send_to(session))
        try:
            demand = {"v": 1, "type": "access.required", "method": entrance.gate.method}
            session.outbox.post(_json_text(demand))
            await self._receive_commands(session)
        finally:
            await _cancel_task(sending)
            # Wer nichts mehr liest, dessen voller Puffer hielte die Verbindung sonst ewig offen.
            transport.abort()
            entrance.revoke_token(session.access_token)
            if self._command_handler is not None:
                await self._command_handler.client_disconnected(session.identifier)
            if session.commands:
                # Was begonnen hat, läuft zu Ende, auch wenn niemand mehr auf die Antwort wartet.
                await asyncio.wait(session.commands)
            self._sessions.discard(session)
            session.log.close()
        return websocket

    def _activate_session(self, session: _ClientSession) -> None:
        """Beginne mit Status und Meldungen, sobald die Rolle feststeht."""
        session.outbox.grant({"role": session.role, "network": self._network_state})
        session.outbox.show(self._status.read())
        # Ohne Pause bis „ready": So fehlt keine Meldung, und keine kommt doppelt.
        for message in self._messages.recent:
            session.outbox.post(message)
        session.ready = True

    async def _send_to(self, session: _ClientSession) -> None:
        """Schicke, was für eine Verbindung ansteht. Endet das, endet auch sie."""
        try:
            await session.outbox.run()
        except ConnectionError:
            pass  # Das Gerät ist weg.
        except Exception as error:
            self._faults.report("Eine Verbindung ließ sich nicht bedienen", error)
        finally:
            # SAFETY: A connection that stays open without news shows old values as current (B-10).
            if not session.websocket.closed:  # sonst verabschiedet sich gerade jemand
                session.transport.abort()

    async def _repeat(
        self, interval_seconds: float, work: Callable[[], Coroutine[Any, Any, None]]
    ) -> None:
        """Wiederhole eine Arbeit, solange der Service läuft. Kein Fehler darf sie beenden."""
        while not self._stopping.is_set():
            self._lag.running()
            await self._attempt(work)
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), interval_seconds)

    async def _attempt(self, work: Callable[[], Coroutine[Any, Any, None]]) -> None:
        try:
            await work()
        except Exception as error:
            self._faults.report(f"{work.__name__} ist gescheitert", error)

    async def _publish_status(self) -> None:
        """Lies den Status einmal für alle und stelle ihn jeder Verbindung an."""
        sessions = [session for session in self._sessions if session.ready]
        if sessions:
            status = self._status.read()
            for session in sessions:
                session.outbox.show(status)

    async def _limit_connections(self) -> None:
        """Schließe am Rechner, was Browser und andere Programme dort zu viel geöffnet haben.

        SAFETY: Who operates the machine keeps the connection. Of the others the newest stay. One of
        them may be about to become the next operator, an old one is only idle. The network has its
        own limit, see ``LimitedListener``.
        """
        server = self._runner.server if self._runner is not None else None
        transports = [
            connection.transport
            for connection in (server.connections if server is not None else ())
            if connection.transport is not None and not connection.transport.is_closing()
        ]
        serving = {session.transport for session in self._sessions if session.ready}
        ranked = [transport for transport in transports if transport in serving]
        ranked += [transport for transport in reversed(transports) if transport not in serving]
        for transport in ranked[_LOCAL_CONNECTIONS:]:
            transport.abort()
            self._faults.report("Zu viele Verbindungen", ConnectionError("am Rechner"))

    async def _receive_commands(self, session: _ClientSession) -> None:
        async for inbound in session.websocket:
            session.heard_at = time.monotonic()
            if inbound.type is WSMsgType.TEXT:
                # SAFETY: Whatever a stranger sends takes time from everybody's stop. Before the
                # login only the login counts, and who sends anything else is gone.
                is_stranger = session.role is None
                if is_stranger and len(inbound.data) > _LONGEST_FROM_STRANGER:
                    await self._turn_away(session)
                    return
                try:
                    message = _parse_json(inbound.data)
                except ValueError:
                    await session.websocket.close(code=1003, message=b"Expected a JSON object")
                    return
                if not isinstance(message, Mapping):
                    await session.websocket.close(code=1008, message=b"Expected a command object")
                    return
                if is_stranger != (message.get("type") == "access.authenticate"):
                    await self._turn_away(session)
                    return
                if is_stranger:
                    await self._authenticate_session(session, message)
                    continue
                command_id = _valid_message_id(message)
                if command_id is None:
                    await session.websocket.close(code=1008, message=b"Command id is required")
                    return
                if message.get("type") == "clock.request":
                    session.outbox.post(_json_text(_clock_response(command_id)))
                    continue
                # SAFETY: No command waits for the answer to an earlier one, so nothing ever holds
                # up a stop. They still reach the machine process in the order of their arrival:
                # Tasks start in the order of their creation and hand over before they first wait.
                # A stop that overtook its jog would let the axis move on.
                action = message.get("action")
                is_stop = isinstance(action, str) and action in STOPPING_ACTIONS
                is_open = len(session.commands)
                if is_open >= 2 * _MAXIMUM_OPEN_COMMANDS and not is_stop:
                    continue  # Wer so viel schickt und nichts liest, bekommt auch keine Antwort.
                overloaded = is_open >= _MAXIMUM_OPEN_COMMANDS and not is_stop
                if is_stop and session.role == "operator":
                    # Die Antwort kommt erst, wenn die Achsen stehen. So lange weiß sonst niemand,
                    # ob er überhaupt angekommen ist.
                    receipt = {"v": 1, "type": "command.received", "id": command_id}
                    session.outbox.post(_json_text(receipt))
                task = asyncio.create_task(
                    self._answer_command(session, message, command_id, overloaded=overloaded)
                )
                session.commands.add(task)
                task.add_done_callback(session.commands.discard)
                # SAFETY: Only stops get this far, and then others are already on their way.
                while len(session.commands) >= 3 * _MAXIMUM_OPEN_COMMANDS:
                    await asyncio.wait(session.commands, return_when=asyncio.FIRST_COMPLETED)
                continue
            if inbound.type is WSMsgType.BINARY:
                await session.websocket.close(code=1003, message=b"Expected a JSON text frame")
            return

    async def _turn_away(self, session: _ClientSession) -> None:
        """Trenne, wer vor der Anmeldung etwas anderes schickt oder sich zweimal anmeldet."""
        self._faults.note(
            "access", f"Verbindung von {session.peer} ohne gültige Anmeldung getrennt"
        )
        await session.websocket.close(code=1008, message=b"Login required")

    async def _answer_command(
        self,
        session: _ClientSession,
        message: Mapping[str, object],
        command_id: str,
        *,
        overloaded: bool,
    ) -> None:
        """Prüfe ein Kommando, führe es aus, halte es fest und beantworte es."""
        started = time.monotonic()
        arrived_at = self._lag.arrived_at()
        is_resent = message.get("resent") is True
        message = _without_needless_fields(message)
        try:
            self._schema_validator.validate_command_request(message)
        except SchemaValidationError:
            response = _invalid_params_response(command_id)
        else:
            action, seen_at = message["action"], message.get("seen_at")
            seconds = float(seen_at) / 1000 if isinstance(seen_at, (int, float)) else None
            if seconds is not None and action in _ONLY_FRESH:
                arrived_at = min(arrived_at, seconds + _USUAL_AGE_SECONDS)
            if session.role != "operator":
                # SAFETY: An observer can never enter the command handler, even with handcrafted
                # frames.
                response = _rejected_response(
                    command_id, "forbidden", "Diese Verbindung darf nicht bedienen."
                )
            elif (outdated := _why_outdated(action, seconds)) is not None:
                response = _rejected_response(command_id, "not_executed", outdated)
            elif overloaded:
                response = _rejected_response(
                    command_id, "busy", "Es sind schon zu viele Kommandos offen."
                )
            elif action in STOPPING_ACTIONS:
                response = await self._stop(
                    session, message, command_id, arrived_at, is_resent=is_resent
                )
            else:
                response = await self._execute_command(
                    message, session.identifier, command_id, arrived_at
                )
        session.log.add(session.role, message, response, time.monotonic() - started)
        session.outbox.post(_json_text(response))

    async def _stop(
        self,
        session: _ClientSession,
        command: Mapping[str, object],
        command_id: str,
        arrived_at: float,
        *,
        is_resent: bool,
    ) -> Mapping[str, object]:
        """Halte an, außer ein wiederholtes Kommando hat schon beim ersten Mal gewirkt.

        SAFETY: Somebody else may have started new work since then. Only a stop that calls itself
        resent is compared at all. Whoever uses the same id for every stop is still obeyed.
        """
        stop = Stop(session.peer, str(command["action"]), command_id)
        if is_resent:
            first = await self._stops.answer_to(stop)
            if first is not None and first["status"] == "accepted":
                return first
        answer = self._stops.remember(stop)
        response = _failed_response(command_id)
        try:
            response = await self._execute_command(
                command, session.identifier, command_id, arrived_at
            )
        finally:
            answer.set_result(response)  # Sonst wartete eine Wiederholung für immer darauf.
        return response

    async def _authenticate_session(
        self, session: _ClientSession, message: Mapping[str, object]
    ) -> None:
        """Prüfe das Geheimnis und beginne bei Erfolg mit dem Status."""
        message_id = _valid_message_id(message)
        if message_id is None:
            await session.websocket.close(code=1008, message=b"Authentication id is required")
            return
        try:
            self._schema_validator.validate_access_request(message)
        except SchemaValidationError:
            # SAFETY: Not even an answer. Sent over and over again such messages delayed everybody's
            # stop by up to 7 s.
            await self._turn_away(session)
            return
        admission = await session.entrance.gate.admit(str(message["secret"]))
        if admission.role is None:
            # SAFETY: Anybody may try as often as they like, 700 times a second in the trial. With a
            # line for each the log was full within minutes, and nothing else went into it any more.
            cause = (
                "der Zugang ist gesperrt"
                if admission.reason == "locked"
                else "das Geheimnis stimmt nicht"
            )
            self._faults.note("access", f"Anmeldung von {session.peer} abgelehnt, {cause}.")
        else:
            session.role = admission.role
            session.access_token = session.entrance.issue_token(admission.role)
            record(
                "access",
                "info",
                "Anmeldung angenommen.",
                role=admission.role,
                **session.log.origin,
            )
        # SAFETY: The answer goes out before the first status. Whoever reads the status first would
        # not know yet whether „Stopp“ is allowed.
        session.outbox.post(
            _json_text(_access_response(message_id, admission, session.access_token, self._release))
        )
        if session.role is not None:
            self._activate_session(session)

    async def _execute_command(
        self,
        command: Mapping[str, object],
        client_id: str,
        command_id: str,
        arrived_at: float,
    ) -> dict[str, object]:
        if self._command_handler is None:
            return _rejected_response(
                command_id, "not_found", "Kommando-Kanal ist nicht verfügbar."
            )
        try:
            response = await self._command_handler.execute(command, client_id, arrived_at)
            self._schema_validator.validate_command_response(response)
            _json_text(response)  # „Keine Zahl" fällt dem Schema nicht auf, dem Browser schon.
            return response
        except Exception:
            _LOGGER.exception("%s ist gescheitert.", command.get("action"))
            return _failed_response(command_id)

    async def _publish_events(self) -> None:
        """Verteile neue Ereignisse, auch wenn gerade niemand verbunden ist."""
        if self._command_handler is None:
            return
        for event in self._command_handler.drain_events():
            message = self._messages.add(event)
            if message is None:
                continue
            for session in self._sessions:
                if session.ready:
                    session.outbox.post(message)
            # Viele auf einmal füllten sonst die Warteschlangen, ehe jemand etwas schicken kann.
            await asyncio.sleep(0)

    async def _list_programs(self, request: web.Request) -> web.Response:
        denied = self._require_program_access(request)
        if denied is not None:
            return denied
        store = self._require_program_store()
        if isinstance(store, web.Response):
            return store
        try:
            programs = [
                _descriptor_document(descriptor)
                for descriptor in await asyncio.to_thread(store.list)
            ]
        except Exception as error:
            return self._store_error_response(error)
        document = {"v": 1, "programs": programs}
        self._schema_validator.validate_program_list(document)
        return web.json_response(document)

    async def _get_health(self, request: web.Request) -> web.Response:
        """Liefere die für Kiosk und Updates relevante Bereitschaft knapp als HTTP."""
        if not request.app[_ENTRANCE].is_local and self._request_role(request) is None:
            return self._http_error(
                "forbidden", "Diese Verbindung ist nicht angemeldet.", status=403
            )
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
        # Den laufenden Monat gibt es auch, wenn darin noch nichts geschehen ist.
        months = sorted({current_month(), *log.months()}, reverse=True)
        if month not in months:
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
            profiles = [
                _as_profile_document(profile) for profile in await asyncio.to_thread(manager.list)
            ]
        except ProfileStoreError as error:
            return self._profile_store_error(error)
        document = {"v": 1, "profiles": profiles}
        self._schema_validator.validate_profile_list(document)
        return web.json_response(document)

    async def _get_profile(self, request: web.Request) -> web.Response:
        return await self._profile_text(request, lambda manager: manager.read_stored)

    async def _get_activated_profile(self, request: web.Request) -> web.Response:
        return await self._profile_text(request, lambda manager: manager.read_activated)

    async def _profile_text(
        self,
        request: web.Request,
        reader_of: Callable[[ProfileManager], Callable[[str], StoredText | str]],
    ) -> web.Response:
        denied = self._require_profile_access(request)
        if denied is not None:
            return denied
        manager = self._require_profile_manager()
        if isinstance(manager, web.Response):
            return manager
        try:
            found = await asyncio.to_thread(reader_of(manager), request.match_info["name"])
        except ProfileStoreError as error:
            return self._profile_store_error(error)
        # Womit das Profil aktiviert ist, ersetzt niemand.
        return _text_response(found) if isinstance(found, str) else _stored_text_response(found)

    async def _edit_profile(self, request: web.Request) -> web.Response:
        """Rechne aus, wie ein Profiltext mit einer Änderung lautet. Gespeichert wird nichts."""
        denied = self._require_profile_access(request)
        if denied is not None:
            return denied
        try:
            order = cast(dict[str, Any], _parse_json(await request.text()))
            self._schema_validator.validate_profile_edit_request(order)
        except (ValueError, web.HTTPRequestEntityTooLarge):
            return self._profile_error(
                "invalid_params",
                "Die Anfrage nennt nicht, was sich ändern soll. Vielleicht ist die Seite älter als "
                "der Service. Bitte die Seite neu laden.",
                status=400,
            )
        changes = [(str(one["path"]), one["value"]) for one in order["changes"]]
        try:
            answer = await asyncio.to_thread(edited, order["content"], changes)
        except ProfileTextError as error:
            return self._profile_error("invalid_params", str(error), status=400)
        document = answer.as_document()
        self._schema_validator.validate_profile_edit(document)
        return web.json_response(document)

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
            return self._profile_error("invalid_params", TOO_LONG, status=400)
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            return self._profile_error(
                "invalid_params", "Der Profilentwurf muss gültiges UTF-8 sein.", status=400
            )
        try:
            seen = _seen_version(request)
        except ValueError as error:
            return self._profile_error("invalid_params", str(error), status=400)
        name = request.match_info["name"]
        try:
            descriptor = await asyncio.to_thread(manager.put, name, text, seen)
        except UnseenTextError as error:
            return _with_version(self._profile_error(error.reason, str(error), status=409), error)
        except ProfileStoreError as error:
            return self._profile_store_error(error)
        self._log_change("profile", request, f"Profil {name} gespeichert.")
        document = {"v": 1, "profile": _as_profile_document(descriptor)}
        self._schema_validator.validate_profile_put(document)
        return web.json_response(document, headers=_version_header(version_of(text)))

    async def _delete_profile(self, request: web.Request) -> web.Response:
        denied = self._require_profile_access(request)
        if denied is not None:
            return denied
        manager = self._require_profile_manager()
        if isinstance(manager, web.Response):
            return manager
        try:
            seen = _seen_version(request)
        except ValueError as error:
            return self._profile_error("invalid_params", str(error), status=400)
        name = request.match_info["name"]
        try:
            await asyncio.to_thread(manager.delete, name, seen)
        except UnseenTextError as error:
            return _with_version(self._profile_error(error.reason, str(error), status=409), error)
        except ProfileStoreError as error:
            return self._profile_store_error(error)
        self._log_change("profile", request, f"Entwurf {name} gelöscht.")
        document = {"v": 1, "deleted": name}
        self._schema_validator.validate_profile_delete(document)
        return web.json_response(document)

    async def _validate_profile(self, request: web.Request) -> web.Response:
        denied = self._require_profile_access(request)
        if denied is not None:
            return denied
        manager = self._require_profile_manager()
        if isinstance(manager, web.Response):
            return manager
        try:
            result = await asyncio.to_thread(manager.validate, request.match_info["name"])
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
            order = await self._checked_by_the_operator(request)
            result = manager.activate(
                request.match_info["name"],
                order["content"],
                order["confirmed"],
                is_the_same_machine=order.get("same_machine", False),
            )
        except ProfileStoreError as error:
            return self._profile_store_error(error)
        document = _as_profile_document(result)
        self._schema_validator.validate_profile_activation(document)
        if document["status"] == "accepted":
            self._log_change("profile", request, f"Aktivierung von {document['name']} verlangt.")
        else:
            self._log_change(
                "profile",
                request,
                f"Aktivierung von {document['name']} abgelehnt: {document['message']}",
                severity="warning",
            )
        status = 202 if document["status"] == "accepted" else 409
        return web.json_response(document, status=status)

    async def _checked_by_the_operator(self, request: web.Request) -> Mapping[str, Any]:
        """Lies, welchen Wortlaut der Bediener geprüft und welche Warnungen er bestätigt hat."""
        try:
            document = await request.json()
            self._schema_validator.validate_profile_activation_request(document)
        except ValueError as error:
            raise ProfileStoreError(
                "Der Auftrag nennt nicht, was geprüft ist und welche Warnungen bestätigt sind. "
                "Vielleicht ist die Seite älter als der Service. Bitte die Seite neu laden.",
                reason="invalid_params",
            ) from error
        return cast(Mapping[str, Any], document)

    async def _detect_controller(self, request: web.Request) -> web.Response:
        denied = self._require_profile_access(request)
        if denied is not None:
            return denied
        manager = self._require_profile_manager()
        if isinstance(manager, web.Response):
            return manager
        name = request.match_info["name"]
        try:
            # Eine Karte, die nicht antwortet, hielte sonst den ganzen Service auf.
            result = await asyncio.to_thread(manager.detect, name)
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
            # SAFETY: An update asks here whether the machine rests. An old answer is none.
            is_old = time.monotonic() - self._source.measured_at > OUTDATED_AFTER_SECONDS
            snapshot = {} if is_old else self._source.snapshot()
        except Exception as error:
            self._faults.report("Der Status ließ sich nicht lesen", error)
            snapshot = {}
        # SAFETY: A page that hangs keeps its connection for minutes, but nobody can stop there.
        silent = time.monotonic() - _SILENT_AFTER_SECONDS
        operators = [
            session
            for session in self._sessions
            if session.role == "operator" and session.heard_at > silent
        ]
        about_us = {
            "operators": len(operators),
            "has_screen": any(session.is_screen for session in operators),
            "release": self._release,
        }
        if "activity" not in snapshot:
            return {**_degraded_health_document(), **about_us}
        raw_link = snapshot.get("link")
        raw_failure = raw_link.get("linuxcnc_failure") if isinstance(raw_link, Mapping) else None
        cause = raw_failure.get("cause") if isinstance(raw_failure, Mapping) else None
        link = _health_link(raw_link)
        is_ready = link["service"] == "connected" and link["linuxcnc"] == "connected"
        return {
            "v": 1,
            "service": "ready" if is_ready else "degraded",
            "linuxcnc": link["linuxcnc"],
            # Nur die Ursache, nicht die Ausgabe von LinuxCNC: Health liest jeder ohne Anmeldung.
            "cause": cause if isinstance(cause, str) else None,
            "link": link,
            "activity": snapshot["activity"],
            "spindle_turns": _spindle_turns(snapshot.get("spindle")),
            **about_us,
        }

    async def _put_program(self, request: web.Request) -> web.Response:
        denied = self._require_program_access(request)
        if denied is not None:
            return denied
        store = self._require_program_store()
        if isinstance(store, web.Response):
            return store
        text = await self._read_program_text(request)
        if isinstance(text, web.Response):
            return text
        try:
            seen = _seen_version(request)
        except ValueError as error:
            return self._http_error("invalid_params", str(error))
        try:
            # SAFETY: On a busy disk this takes seconds. In the event loop every stop would wait
            # (B-85).
            descriptor = await asyncio.to_thread(store.put, request.match_info["name"], text, seen)
        except UnseenTextError as error:
            return _with_version(self._http_error(error.reason, str(error)), error)
        except Exception as error:
            return self._store_error_response(error)
        self._source_changed(request)
        size = len(text.encode("utf-8"))
        self._log_change(
            "program", request, f"Programm {request.match_info['name']} gespeichert, {size} Byte."
        )
        document = {"v": 1, "program": _descriptor_document(descriptor)}
        self._schema_validator.validate_program_upload(document)
        return web.json_response(document, status=201, headers=_version_header(version_of(text)))

    async def _read_program_text(self, request: web.Request) -> str | web.Response:
        """Lies den Programmtext aus einer Anfrage oder liefere, was daran falsch ist."""
        if request.content_type != "text/plain":
            return self._http_error(
                "invalid_params", "Der Programmtext muss text/plain; charset=utf-8 sein."
            )
        too_big = "Das Programm darf höchstens 1 MiB groß sein."
        try:
            body = await request.read()
        except web.HTTPRequestEntityTooLarge:
            return self._http_error("invalid_params", too_big)
        if len(body) > MAX_PROGRAM_BYTES:
            return self._http_error("invalid_params", too_big)
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            return self._http_error("invalid_params", "Das Programm muss gültiges UTF-8 sein.")
        if "\x00" in text:
            return self._http_error("invalid_params", "Das Programm darf kein Null-Byte enthalten.")
        return text

    async def _get_program(self, request: web.Request) -> web.Response:
        denied = self._require_program_access(request)
        if denied is not None:
            return denied
        store = self._require_program_store()
        if isinstance(store, web.Response):
            return store
        try:
            text = await asyncio.to_thread(store.read, request.match_info["name"])
        except Exception as error:
            return self._store_error_response(error)
        return _stored_text_response(StoredText(text, version_of(text)))

    async def _delete_program(self, request: web.Request) -> web.Response:
        denied = self._require_program_access(request)
        if denied is not None:
            return denied
        store = self._require_program_store()
        if isinstance(store, web.Response):
            return store
        try:
            seen = _seen_version(request)
        except ValueError as error:
            return self._http_error("invalid_params", str(error))
        try:
            await asyncio.to_thread(store.delete, request.match_info["name"], seen)
        except UnseenTextError as error:
            return _with_version(self._http_error(error.reason, str(error)), error)
        except Exception as error:
            return self._store_error_response(error)
        self._source_changed(request)
        self._log_change("program", request, f"Programm {request.match_info['name']} gelöscht.")
        return web.Response(status=204)

    def _source_changed(self, request: web.Request) -> None:
        """Das geladene Programm bleibt, wie es ist. Der Status sagt, dass die Datei abweicht."""
        if self._program_service is not None:
            self._program_service.program_source_changed(request.match_info["name"])

    async def _get_preview(self, request: web.Request) -> web.StreamResponse:
        denied = self._require_program_access(request)
        if denied is not None:
            return denied
        deviation = _max_deviation(request)
        if deviation is None:
            return self._http_error("invalid_params", "max_deviation_mm ist ungültig.")
        service = self._program_service
        if service is None:
            return self._no_program_service()
        return await self._send_preview(
            request, service.stored_program_preview(request.match_info["name"], deviation)
        )

    async def _post_preview(self, request: web.Request) -> web.StreamResponse:
        """Liefere die Vorschau eines Entwurfs, ohne ihn zu speichern."""
        denied = self._require_program_access(request)
        if denied is not None:
            return denied
        deviation = _max_deviation(request, others={"paths"})
        has_paths = {"true": True, "false": False}.get(request.query.get("paths", "true"))
        if deviation is None or has_paths is None:
            return self._http_error("invalid_params", "max_deviation_mm oder paths ist ungültig.")
        text = await self._read_program_text(request)
        if isinstance(text, web.Response):
            return text
        service = self._program_service
        if service is None:
            return self._no_program_service()
        name = request.match_info["name"]
        return await self._send_preview(
            request, service.draft_preview(name, text, deviation, has_paths=has_paths)
        )

    async def _get_loaded_preview(self, request: web.Request) -> web.StreamResponse:
        """Liefere die Vorschau der Laufkopie."""
        denied = self._require_program_access(request, observer=True)
        if denied is not None:
            return denied
        if self._program_service is None:
            return self._no_program_service()
        return await self._send_preview(request, self._program_service.loaded_program_preview())

    async def _get_loaded_program(self, request: web.Request) -> web.Response:
        """Liefere den Text, den LinuxCNC geöffnet hat."""
        denied = self._require_program_access(request, observer=True)
        if denied is not None:
            return denied
        service = self._program_service
        text = service.loaded_program() if service is not None else None
        if text is None:
            return self._http_error("not_found", "Es ist kein Programm geladen.", status=404)
        return web.Response(
            body=text, content_type="text/plain", charset="utf-8", headers=_NEVER_CACHED
        )

    async def _send_preview(
        self, request: web.Request, rendering: Coroutine[Any, Any, Path]
    ) -> web.StreamResponse:
        """Schicke die Datei ungelesen weiter.

        SAFETY: A preview can have many megabytes. Reading it here would hold up the event loop,
        and with it every stop.
        """
        task = asyncio.create_task(rendering)
        try:
            while not (await asyncio.wait({task}, timeout=_LISTENS_EVERY_SECONDS))[0]:
                if request.transport is None:
                    # Der Editor hat inzwischen einen neueren Entwurf geschickt. Das ist kein
                    # Fehler, und diese Antwort liest niemand mehr.
                    return web.Response(status=499)
            document = task.result()
        except Exception as error:
            return self._preview_error_response(error)
        finally:
            task.cancel()
        return web.FileResponse(document, headers=_NEVER_CACHED)

    def _no_program_service(self) -> web.Response:
        return self._http_error("internal_error", "Die Vorschau ist nicht verfügbar.", status=503)

    def _log_change(
        self,
        kind: Literal["program", "profile"],
        request: web.Request,
        text: str,
        *,
        severity: Severity = "info",
    ) -> None:
        """Halte eine Änderung über HTTP fest."""
        record(kind, severity, text, peer=request.remote)

    def _require_program_store(self) -> ProgramStore | web.Response:
        if self._program_store is None:
            return self._http_error(
                "internal_error", "Die Programmablage ist nicht verfügbar.", status=503
            )
        return self._program_store

    def _request_role(self, request: web.Request) -> AccessRole | None:
        return request.app[_ENTRANCE].role_of(request.headers.get(_ACCESS_HEADER))

    def _require_program_access(
        self, request: web.Request, *, observer: bool = False
    ) -> web.Response | None:
        """Lass Bediener herein, und Beobachter nur dort, wo ihre Ansicht es braucht."""
        role = self._request_role(request)
        if role != "operator" and not (observer and role == "observer"):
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
        status = {"not_found": 404, "invalid_params": 400, "busy": 409}.get(error.reason, 500)
        return self._profile_error(error.reason, str(error), status=status)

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
        elif reason == "program_invalid":
            status = 422
            fallback = "Das Programm enthält gesperrte Befehle."
        else:
            status = 500
            reason = "internal_error"
            fallback = "Die Programmablage konnte nicht verwendet werden."
            _LOGGER.error(fallback, exc_info=error)
        line, version = getattr(error, "line", None), getattr(error, "version", None)
        message = _error_message(error, fallback)
        response = self._http_error(reason, message, status=status, line=line)
        if isinstance(version, str):
            response.headers.extend(_version_header(version))
        return response

    def _preview_error_response(self, error: Exception) -> web.Response:
        # Was keinen Grund nennt, liegt nie am Programm.
        reason = _contract_reason(error, fallback="internal_error")
        if reason == "not_found":
            return self._http_error(
                "not_found", _error_message(error, "Das Programm wurde nicht gefunden."), status=404
            )
        if reason not in {"invalid_params", "program_invalid", "preview_limit"}:
            self._faults.report("Die Vorschau ist gescheitert", error)
            message = "Die Vorschau ist derzeit nicht verfügbar."
            if isinstance(error, (PreviewError, ProgramStoreError)):
                message = str(error)  # Alles andere ist kein Satz für den Bediener.
            return self._http_error("internal_error", message, status=500)
        line = getattr(error, "line", None)
        valid_line = line if isinstance(line, int) and line >= 1 else None
        return self._http_error(
            reason,
            _error_message(error, "Das Programm konnte nicht für die Vorschau gelesen werden."),
            status=400 if reason == "invalid_params" else 422,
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


def _text_response(text: str) -> web.Response:
    """Liefere einen Text, nie aus dem Zwischenspeicher: Der Bediener hätte sonst einen alten."""
    return web.Response(
        text=text, content_type="text/plain", charset="utf-8", headers=_NEVER_CACHED
    )


def _stored_text_response(stored: StoredText) -> web.Response:
    """Liefere ihn samt der Fassung, die ein Ersetzen nennen muss (ADR-0044)."""
    response = _text_response(stored.text)
    response.headers.extend(_version_header(stored.version))
    return response


def _version_header(version: str) -> dict[str, str]:
    return {"ETag": f'"{version}"'}


def _seen_version(request: web.Request) -> str | None:
    """Nenne die Fassung, die der Absender gesehen hat. ``None``: Er nennt keine.

    SAFETY: „*“ would mean whatever is there, so also what he has never seen.
    """
    named = request.headers.get("If-Match")
    if named is None:
        return None
    version = _ONE_VERSION.fullmatch(named.strip())
    if version is None:
        raise ValueError("If-Match nennt genau eine Fassung, so wie sie im Kopf ETag stand.")
    return version[1]


def _with_version(response: web.Response, error: UnseenTextError) -> web.Response:
    """Nenne dazu die Fassung, die jetzt dort steht, und ob eine andere genannt war."""
    response.set_status(412 if error.is_named else 428)
    if error.version is not None:
        response.headers.extend(_version_header(error.version))
    return response


async def _protect(_request: web.Request, response: web.StreamResponse) -> None:
    """Gib jeder Antwort mit, dass fremde Seiten nichts mit ihr anfangen dürfen."""
    response.headers.extend(_PROTECTION)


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


def _spindle_turns(spindle: object) -> bool:
    """Ob die Spindel läuft oder ausläuft.

    SAFETY: An update restarts everything. Whatever cannot be read counts as turning.
    """
    if not isinstance(spindle, Mapping) or spindle.get("direction") != "stopped":
        return True
    return spindle.get("at_rest") is False


def _degraded_health_document() -> dict[str, object]:
    link = dict(_HEALTH_LINK_DEFAULTS)
    return {
        "v": 1,
        "service": "degraded",
        "linuxcnc": link["linuxcnc"],
        "cause": "Der Status ließ sich nicht lesen.",
        "link": link,
        "activity": "failed",
        "spindle_turns": True,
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


def _max_deviation(request: web.Request, others: Collection[str] = ()) -> float | None:
    if set(request.query) - {"max_deviation_mm", *others}:
        return None
    raw_value = request.query.get("max_deviation_mm")
    if raw_value is None:
        value = DEFAULT_MAX_DEVIATION_MM
    else:
        try:
            value = float(raw_value)
        except ValueError:
            return None
    return value if math.isfinite(value) and value > 0 else None


def _contract_reason(error: Exception, *, fallback: str) -> str:
    reason = getattr(error, "reason", None)
    return reason if isinstance(reason, str) else fallback


def _error_message(error: Exception, fallback: str) -> str:
    message = str(error).strip()
    return message or fallback


def _without_needless_fields(command: Mapping[str, object]) -> Mapping[str, object]:
    """Lass von einem anhaltenden Kommando nur übrig, was es braucht.

    SAFETY: A stop never fails because of a field that means nothing to it, and without ``seen_at``
    it never comes too late.
    """
    action, params = command.get("action"), command.get("params")
    if not isinstance(action, str) or action not in STOPPING_ACTIONS:
        return command
    needed = {"axis": params.get("axis")} if isinstance(params, Mapping) else {}
    return {
        "v": 1,
        "type": "command",
        "id": command.get("id"),
        "action": action,
        "params": needed if action == "jog.stop" else {},
    }


def _why_outdated(action: object, seen_at: float | None) -> str | None:
    """Sage, warum ein Kommando verfällt: Der Bediener hatte alte Werte vor sich.

    SAFETY: The lock of the user interface is only a comfort. A command that spent seconds in a bad
    network, or a jog held in front of a frozen display, ends here.
    """
    if seen_at is None:
        return None
    age = time.monotonic() - seen_at
    if age < -_CLOCK_TOLERANCE_SECONDS:
        # Die Uhr beginnt mit jedem Einschalten des Rechners neu.
        return "Die Anzeige war von vor dem Neustart. Es wurde nichts ausgeführt."
    late = seconds_text(age, digits=1)
    if age > OUTDATED_AFTER_SECONDS:
        return f"Die Anzeige war {late} alt. Es wurde nichts ausgeführt."
    if age > _ONLY_FRESH_SECONDS and (text := _ONLY_FRESH.get(str(action))) is not None:
        return text.format(late=late)
    return None


def _json_text(message: Mapping[str, object]) -> str:
    return json.dumps(message, allow_nan=False, separators=(",", ":"))


def _parse_json(payload: str) -> object:
    def reject_constant(value: str) -> object:
        raise ValueError(f"JSON constant {value} is not permitted")

    try:
        return json.loads(payload, parse_constant=reject_constant)
    except json.JSONDecodeError as error:
        raise ValueError("invalid JSON") from error


def _clock_response(message_id: str) -> dict[str, object]:
    """Nenne die Zeit auf der Uhr, auf der auch ``sent_at`` zählt.

    SAFETY: This is the time of arrival. However long the answer takes, the page then believes its
    values to be older than they are, never newer.
    """
    now = round(time.monotonic() * 1000)
    return {"v": 1, "type": "clock.response", "id": message_id, "now": now}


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


def _failed_response(command_id: str) -> dict[str, object]:
    return _rejected_response(
        command_id, "internal_error", "Das Kommando konnte nicht ausgeführt werden."
    )


def _network_problem(error: Exception, address: str | None, port: int) -> str:
    """Sage auf Deutsch, warum der Zugang im Netz zu ist."""
    if isinstance(error, NetworkAccessError):
        return str(error)
    if getattr(error, "errno", None) == errno.EADDRNOTAVAIL:
        return f"Die Adresse {address} gibt es an diesem Rechner nicht."
    if getattr(error, "errno", None) == errno.EADDRINUSE:
        return f"Port {port} ist belegt, vielleicht von einem anderen Programm."
    _LOGGER.error("Der Zugang im Netz ließ sich nicht öffnen.", exc_info=error)
    return "Unerwarteter Fehler, siehe Protokoll."


def _access_response(
    message_id: str, admission: Admission, token: str | None, release: str
) -> dict[str, object]:
    """Beantworte eine Anmeldung. Das Geheimnis selbst kommt in keiner Antwort vor."""
    answer = {
        "release": None if admission.role is None else release,
        "role": admission.role,
        "access_token": token,
        "reason": admission.reason,
        "locked_seconds": admission.locked_seconds,
    }
    return {
        "v": 1,
        "type": "access.response",
        "id": message_id,
        "status": "rejected" if admission.role is None else "accepted",
        **{name: value for name, value in answer.items() if value is not None},
    }


async def _cancel_task(task: asyncio.Task[None] | None) -> None:
    if task is None or task.done() or task is asyncio.current_task():
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        return
