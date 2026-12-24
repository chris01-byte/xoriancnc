"""Kommandos zwischen API und Maschinenprozess.

Dieser Dienst löst auf, was der Maschinenprozess nicht wissen kann: Programme, Profilgrenzen,
Werkzeugtabelle, Ereignisse. Ob ein Kommando zulässig ist, entscheidet der Maschinenprozess
(ADR-0025). Vorab gilt hier dieselbe Regel mit dem letzten Status.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import uuid
from collections import deque
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import Protocol, cast

from config.profile import MachineProfile
from core.machine.control import Answer, ControlFailure, ControlUnavailableError
from core.operation_log import FaultLog
from core.state_machine import (
    AXES,
    STOPPING_ACTIONS,
    UNAVAILABLE_FUNCTIONS,
    AxisName,
    ControlState,
    MachineState,
    RejectionReason,
    check_availability,
    check_command,
    check_control,
)
from core.tool_table import ToolDefinition, ToolTableError, ToolTableSnapshot, ToolTableStore

_LOGGER = logging.getLogger("xoriand.commands")

# Der Maschinenprozess hat für alles eine eigene, kürzere Frist. Diese hier ist nur ein Netz.
_ANSWER_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class ProgramDefinition:
    """Aufgelöste, gespeicherte Programmdatei für den Laufzeitadapter.

    Die Auflösung des sicheren Dateinamens bleibt außerhalb des Command-Kerns.
    Dadurch kennt dieser keine Speicherdetails und erhält nur den bereits
    autorisierten absoluten Programmpfad.
    """

    name: str
    path: Path
    total_lines: int


ProgramResolver = Callable[[str], ProgramDefinition]


class MachineControl(Protocol):
    """Die Steuerung, so wie dieser Dienst sie braucht. Kennt kein LinuxCNC."""

    @property
    def control_state(self) -> ControlState:
        """Melde, ob die Steuerung startet, bereit oder ausgefallen ist."""

    @property
    def control_failure(self) -> ControlFailure | None:
        """Nenne die Ursache, wenn die Steuerung ausgefallen ist."""

    @property
    def tool_change(self) -> Mapping[str, int] | None:
        """Nenne die offene Anforderung eines Werkzeugs."""

    def request(
        self, name: str, params: Mapping[str, object], sent_at: float | None = None
    ) -> Future[Answer]:
        """Schicke dem Maschinenprozess ein Kommando, ohne auf die Antwort zu warten.

        Ab ``sent_at`` zählt, ob es zu spät kommt. Ohne Angabe ist das jetzt.
        """

    def read_state(self) -> MachineState:
        """Liefere, was für die Zulässigkeit eines Kommandos zählt."""

    def position(self) -> Mapping[AxisName, float]:
        """Liefere die letzte Maschinenposition."""

    def snapshot(self) -> dict[str, object]:
        """Liefere den Status der Maschine ohne die Felder, die dieser Dienst ergänzt."""

    def write_tool_table(self, snapshot: ToolTableSnapshot) -> None:
        """Schreibe die Tabelle dorthin, wo LinuxCNC sie beim Laden findet."""

    def drain_events(self) -> list[dict[str, object]]:
        """Liefere Ausfälle und Meldungen des Maschinenprozesses genau einmal."""

    def drain_telemetry_events(self) -> list[dict[str, object]]:
        """Liefere einmalige, nicht bewegungsrelevante Telemetrieereignisse."""


@dataclass(frozen=True)
class _PendingToolChange:
    """Offenes Ereignis zu genau einer Anforderung von LinuxCNC."""

    event_id: str
    request: int
    number: int
    tool: ToolDefinition | None
    """``None`` bei T0: Die Spindel soll leer werden."""


class _InvalidCommandParametersError(ValueError):
    """Signalisiert eine defensive Parameterablehnung nach Schema-Validierung."""


class _RejectedError(Exception):
    """Das Kommando ist abgelehnt. Trägt Grund und, falls bekannt, eine genauere Meldung."""

    def __init__(self, reason: RejectionReason, message: str | None = None) -> None:
        super().__init__(reason)
        self.reason: RejectionReason = reason
        self.message = message


class ProgramWriteBlockedError(RuntimeError):
    """Ein laufendes Programm darf nicht über HTTP ersetzt werden."""

    reason = "busy"


class MachineCommandService:
    """Nimmt API-Kommandos an und ergänzt Status und Ereignisse der Steuerung."""

    def __init__(
        self,
        control: MachineControl,
        profile: MachineProfile,
        program_resolver: ProgramResolver | None = None,
        tool_table_store: ToolTableStore | None = None,
    ) -> None:
        self._control = control
        self._profile = profile
        self._program_resolver = program_resolver
        self._tool_table_store = tool_table_store
        self._replacing_tool_table = asyncio.Lock()
        self._loaded_program: ProgramDefinition | None = None
        self._running_program: str | None = None
        self._preview_revision = 0
        self._preview_context: object = None
        # Nur vom Service erzeugte Vorschaugeometrie: keine G-Code-Analyse im
        # Command-Kern und niemals Daten aus dem Browser.
        self._preview_path_lengths: dict[str, dict[int, tuple[float, float]]] = {}
        self._pending_tool_change: _PendingToolChange | None = None
        self._refused_tool_request: int | None = None
        self._events: deque[dict[str, object]] = deque()
        self._faults = FaultLog(_LOGGER)

    # ---- Kommandos ---------------------------------------------------------------------------

    async def execute(
        self, command: Mapping[str, object], client_id: str, arrived_at: float | None = None
    ) -> dict[str, object]:
        """Prüfe ein bereits schema-valides Kommando und liefere seine Antwort.

        ``arrived_at`` ist der früheste Zeitpunkt, zu dem es angekommen sein kann, siehe
        ``api.loop_lag``.
        """
        try:
            command_id = _command_id(command)
            action = _action(command)
            params = _params(command)
        except _InvalidCommandParametersError:
            return _rejected(_fallback_command_id(command), "invalid_params")
        try:
            data = await self._execute(action, params, client_id, arrived_at)
        except _RejectedError as error:
            if error.reason in {"control_failed", "control_starting"}:
                return control_rejection(command_id, error.reason, self._control.control_failure)
            if error.message is not None:
                return rejected_response(command_id, error.reason, error.message)
            return _rejected(command_id, error.reason)
        except FileNotFoundError:
            return _rejected(command_id, "not_found")
        except _InvalidCommandParametersError:
            return _rejected(command_id, "invalid_params")
        except ControlUnavailableError:
            # Die Steuerung ist zwischen Prüfung und Ausführung ausgefallen.
            return control_rejection(command_id, "control_failed", self._control.control_failure)
        except Exception:
            _LOGGER.exception("%s ist gescheitert.", action)
            return _rejected(command_id, "internal_error")
        return accepted_response(command_id, data)

    async def _execute(
        self,
        action: str,
        params: Mapping[str, object],
        client_id: str,
        arrived_at: float | None,
    ) -> Mapping[str, object] | None:
        # SAFETY: Locked functions are rejected before anything touches the machine.
        _raise_if(check_availability(action, params))
        if action == "tool.table.get":
            return self._tool_table_snapshot().as_document()
        if action in STOPPING_ACTIONS:
            # SAFETY: Stopping asks for no state. It only fails if nobody can receive it.
            _raise_if(check_control(self._control.control_state))
            if action == "jog.stop":
                await self._send(action, {"axis": _axis(params)})
            else:
                await self._send(
                    "machine.disable" if action == "machine.disable" else "program.stop"
                )
            return None
        _raise_if(check_command(action, self._control.read_state()))
        return await self._dispatch(action, params, client_id, arrived_at)

    async def _dispatch(
        self,
        action: str,
        params: Mapping[str, object],
        client_id: str,
        arrived_at: float | None,
    ) -> Mapping[str, object] | None:
        if action == "jog.start":
            axis, direction, velocity = _jog_start_parameters(params)
            _raise_if(self._limit_reason(axis, direction, velocity))
            await self._send(action, {**params, "owner": client_id}, arrived_at)
        elif action == "jog.renew":
            axis = _axis(params)
            await self._send(action, {"axis": axis, "owner": client_id}, arrived_at)
        elif action == "jog.increment":
            axis, direction, distance, velocity = _jog_increment_parameters(params)
            _raise_if(self._limit_reason(axis, direction, velocity, distance))
            await self._send(action, params, arrived_at)
        elif action in {"wcs.set_active", "wcs.zero_axis"}:
            await self._send(action, params, arrived_at)
            self._preview_revision += 1
        elif action == "program.load":
            await self._load(self._resolve_program(_program_name(params)), arrived_at)
        elif action == "program.start":
            # Die Laufart ist geprüft. Bis LP-12 gibt es nur den normalen Lauf.
            await self._send(action, sent_at=arrived_at)
        elif action == "tool.table.update":
            return await self._replace_tool_table(params.get("tools"), arrived_at)
        elif action == "event.ack":
            await self._confirm_tool(_event_id(params), arrived_at)
        else:
            await self._send(action, params, arrived_at)
        return None

    async def _send(
        self,
        name: str,
        params: Mapping[str, object] | None = None,
        sent_at: float | None = None,
    ) -> None:
        """Gib ein Kommando weiter und kehre zurück, sobald der Maschinenprozess geantwortet hat."""
        answer = asyncio.wrap_future(self._control.request(name, params or {}, sent_at))
        try:
            result = await asyncio.wait_for(answer, _ANSWER_TIMEOUT_SECONDS)
        except TimeoutError as error:
            raise ControlUnavailableError("Der Maschinenprozess hat nicht geantwortet.") from error
        if result.reason is not None:
            raise _RejectedError(result.reason, result.message)

    async def _load(self, definition: ProgramDefinition, sent_at: float | None = None) -> None:
        params = {"name": definition.name, "path": str(definition.path)}
        await self._send("program.load", params, sent_at)
        self._loaded_program = definition
        self._preview_revision += 1

    async def _replace_tool_table(
        self, tools: object, sent_at: float | None
    ) -> Mapping[str, object]:
        """Ersetze die Tabelle in LinuxCNC und auf der Platte, oder nirgends."""
        if self._replacing_tool_table.locked():
            # SAFETY: Both would write the one file LinuxCNC reads. The refused table could win.
            raise _RejectedError("busy")
        async with self._replacing_tool_table:
            store = self._required_tool_table_store()
            before = self._tool_table_snapshot()
            candidate = _checked_tool_table(store, tools)
            # SAFETY: On the disk first, but not in force yet. If there is no room for the table,
            # LinuxCNC never gets it.
            with _staged(store, candidate) as put_in_force:
                await self._load_tool_table(candidate, before, sent_at)
                try:
                    put_in_force()
                except OSError:
                    await self._load_tool_table(before, before, None)
                    raise
        self._preview_revision += 1
        self._events.append(_tool_table_changed_event(candidate.revision))
        return candidate.as_document()

    async def _load_tool_table(
        self, candidate: ToolTableSnapshot, before: ToolTableSnapshot, sent_at: float | None
    ) -> None:
        self._control.write_tool_table(candidate)
        try:
            await self._send("tool.table.update", sent_at=sent_at)
        except Exception:
            self._control.write_tool_table(before)
            raise

    async def _confirm_tool(self, event_id: str, sent_at: float | None) -> None:
        pending = self._pending_tool_change
        if pending is None or pending.event_id != event_id:
            raise _RejectedError("not_found")
        # SAFETY: The machine process checks once more that LinuxCNC waits for this very request.
        params = {"request": pending.request, "tool": pending.number}
        await self._send("event.ack", params, sent_at)
        self._pending_tool_change = None

    async def client_disconnected(self, client_id: str) -> None:
        """Beende die Jogs eines getrennten Clients sofort, ohne auf den Totmann zu warten."""
        try:
            await self._send("jog.stop", {"owner": client_id})
        except ControlUnavailableError:
            return  # Ohne Steuerung läuft auch kein Jog.
        except _RejectedError as error:
            # SAFETY: Then the deadman in the machine process stops them.
            _LOGGER.error("Die Jogs eines getrennten Clients ließen sich nicht beenden: %s", error)

    # ---- Programmdateien ---------------------------------------------------------------------

    def ensure_program_write_allowed(self, name: str) -> None:
        """Verhindere das Ersetzen einer Datei, die der Interpreter gerade benutzt."""
        # SAFETY: Replacing bytes used by an active interpreter is forbidden.
        if self._is_loaded(name) and self._control.read_state().program_state == "active":
            raise ProgramWriteBlockedError("Das laufende Programm darf nicht gespeichert werden.")

    async def program_file_saved(self, name: str) -> bool:
        """Lade ein geladenes Programm neu, nachdem seine Datei ersetzt wurde.

        Geht das gerade nicht, etwa beim Joggen, schadet es nicht: Vor jedem Start öffnet der
        Maschinenprozess die Datei ohnehin neu.
        """
        if not self._is_loaded(name):
            return False
        self._loaded_program = self._resolve_program(name)
        self._preview_path_lengths.pop(name, None)
        self._preview_revision += 1
        try:
            await self._load(self._loaded_program)
        except (_RejectedError, ControlUnavailableError):
            return False
        return True

    def _is_loaded(self, name: str) -> bool:
        loaded = self._loaded_program
        return (
            loaded is not None
            and loaded.name == name
            and self._control.control_state == "connected"
        )

    def _resolve_program(self, requested_name: str) -> ProgramDefinition:
        """Löse einen vertraglich validierten Namen über die optionale Speichergrenze auf."""
        resolver = self._program_resolver
        if resolver is None:
            raise FileNotFoundError(requested_name)
        definition = resolver(requested_name)
        if not isinstance(definition, ProgramDefinition):
            raise _InvalidCommandParametersError("program resolver returned an invalid definition")
        if definition.name != requested_name or not _is_program_name(definition.name):
            raise _InvalidCommandParametersError("program resolver returned a mismatching name")
        if not isinstance(definition.path, Path):
            raise _InvalidCommandParametersError("program resolver returned an invalid path")
        if not _is_positive_integer(definition.total_lines):
            raise _InvalidCommandParametersError("program resolver returned an invalid line count")
        return definition

    def record_program_preview(self, name: str, document: Mapping[str, object]) -> None:
        """Übernehme Längen aus einer bereits serverseitig validierten Vorschau.

        Die Laufzeitschätzung rechnet ausschließlich mit renderfertigen
        Geometriepunkten des Vorschau-Service. Sie liest weder Programmtext noch
        G-Code-Wörter und kann daher keine zweite Interpreterquelle werden.
        """
        if document.get("program") != name:
            return
        paths = document.get("paths")
        if not isinstance(paths, list):
            return
        lengths: dict[int, tuple[float, float]] = {}
        for path in paths:
            if not isinstance(path, Mapping):
                return
            line = _program_line(path.get("line"))
            motion = path.get("motion")
            points = _preview_points(path.get("points"))
            if line is None or motion not in {"feed", "rapid"} or points is None:
                return
            feed, rapid = lengths.get(line, (0.0, 0.0))
            length = _polyline_length(points)
            lengths[line] = (feed + length, rapid) if motion == "feed" else (feed, rapid + length)
        self._preview_path_lengths[name] = lengths

    # ---- Ereignisse --------------------------------------------------------------------------

    def drain_events(self) -> list[dict[str, object]]:
        """Liefere neue Ereignisse genau einmal.

        Der Aufrufer fragt zentral ab, damit mehrere Clients kein Ereignis mehrfach auslösen.
        """
        for event in self._control.drain_events():
            self._events.extend(self._translate(event))
        try:
            self._observe_program()
            self._observe_tool_change()
        except Exception as error:
            # Ein unlesbarer Status darf keine Meldung aufhalten, die schon vorliegt.
            self._faults.report("Der Programmlauf ließ sich nicht beobachten", error)
        events = [*self._events, *self._control.drain_telemetry_events()]
        self._events.clear()
        return events

    def announce_tool_table(self) -> None:
        """Lass alle Clients die Werkzeugtabelle neu laden, etwa nach einem Profilwechsel."""
        self._events.append(_tool_table_changed_event(self._tool_table_snapshot().revision))

    def pending_events(self) -> list[dict[str, object]]:
        """Gib aktuell quittierbare Ereignisse für neu verbundene Clients zurück."""
        pending = self._pending_tool_change
        return [_tool_change_event(pending)] if pending is not None else []

    def _translate(self, event: Mapping[str, object]) -> list[dict[str, object]]:
        """Übersetze eine Meldung des Maschinenprozesses in die Ereignisse des API-Vertrags."""
        name, message = str(event["name"]), str(event["message"])
        severity = str(event["severity"])
        if name == "program_ended":
            self._running_program = None
            ended = dict(cast(Mapping[str, object], event["data"]))
            ended["total_lines"] = self._total_lines(str(ended["program"]))
            return [_event("program_ended", severity, message, ended)]
        if name == "control_failed":
            events = [_event("control_failed", severity, message)]
            if self._running_program is not None:
                # Der Maschinenprozess kam selbst nicht mehr dazu.
                events.insert(0, self._interrupted_program(self._running_program))
                self._running_program = None
            return events
        if name == "deadman_stop":
            return [_event(name, severity, message)]
        return [_event(severity, severity, message)]

    def _interrupted_program(self, name: str) -> dict[str, object]:
        message = f"Programm „{name}“ wurde durch einen Ausfall beendet. Das Teil ist nicht fertig."
        data = {
            "program": name,
            "outcome": "failed",
            "line": None,
            "total_lines": self._total_lines(name),
        }
        return _event("program_ended", "error", message, data)

    def _total_lines(self, name: str) -> int:
        loaded = self._loaded_program
        return loaded.total_lines if loaded is not None and loaded.name == name else 1

    def _observe_program(self) -> None:
        """Merke dir ein laufendes Programm für den Fall, dass die Steuerung mittendrin ausfällt."""
        loaded = self._loaded_program
        if loaded is not None and self._control.read_state().program_state == "active":
            self._running_program = loaded.name

    def _observe_tool_change(self) -> None:
        """Mache aus jeder Anforderung von LinuxCNC genau ein quittierbares Ereignis."""
        requested = self._control.tool_change
        if requested is None:
            self._pending_tool_change = None
            return
        request, number = requested["request"], requested["tool"]
        pending = self._pending_tool_change
        if (pending is not None and pending.request == request) or (
            self._refused_tool_request == request
        ):
            return
        try:
            tool = self._tool_table_snapshot().by_tool(number) if number else None
            problem = f"Werkzeug T{number} ist nicht in der Werkzeugtabelle."
        except (_InvalidCommandParametersError, FileNotFoundError):
            tool, problem = None, "Die Werkzeugtabelle konnte nicht gelesen werden."
        if tool is None and number:
            # SAFETY: A program must not remain stuck at a tool that nobody can confirm.
            self._refused_tool_request = request
            self._control.request("program.stop", {"outcome": "failed"})
            self._events.append(_event("error", "error", f"{problem} Das Programm endet hier."))
            return
        self._pending_tool_change = _PendingToolChange(uuid.uuid4().hex, request, number, tool)
        self._events.append(_tool_change_event(self._pending_tool_change))

    # ---- Status ------------------------------------------------------------------------------

    def snapshot(self) -> dict[str, object]:
        """Ergänze den Status der Steuerung um alles, was nur der Service weiß."""
        snapshot = dict(self._control.snapshot())
        # Nullpunktsystem und Werkzeug verschieben die Bahn. Im laufenden Programm gilt weiter die
        # Vorschau vom Start: Sie beginnt am Programmanfang, nicht mitten darin.
        if cast(Mapping[str, object], snapshot["program"])["state"] != "active":
            context = (snapshot["active_wcs"], snapshot["tool"])
            if self._preview_context is not None and context != self._preview_context:
                self._preview_revision += 1
            self._preview_context = context
        snapshot["program"] = self._program_snapshot(snapshot)
        snapshot["preview_revision"] = self._preview_revision
        snapshot["unavailable_functions"] = list(UNAVAILABLE_FUNCTIONS)
        # Von einer Aktivierung weiß nur die Aufsicht über die Steuerung. Sie trägt sie ein.
        snapshot["profile_activation"] = None
        return snapshot

    def _program_snapshot(self, snapshot: Mapping[str, object]) -> dict[str, object]:
        program = dict(cast(Mapping[str, object], snapshot["program"]))
        name, line = program["name"], cast(int | None, program["line"])
        loaded = self._loaded_program
        total_lines = loaded.total_lines if loaded is not None and loaded.name == name else None
        running = program["state"] == "active"
        return {
            **program,
            "total_lines": total_lines,
            "progress": (
                1.0 if program["state"] == "finished" else _program_progress(line, total_lines)
            ),
            "remaining_seconds": (
                _remaining_seconds(
                    line,
                    snapshot["overrides"],
                    snapshot["feed_rate_set"],
                    self._preview_path_lengths.get(str(name)),
                    min(axis.max_velocity_mm_min for axis in self._profile.axes.values()),
                )
                if running
                else None
            ),
            "remaining_paused": running
            and (snapshot["activity"] == "program_paused" or bool(program["single_block"])),
        }

    # ---- Handgriffe --------------------------------------------------------------------------

    def _limit_reason(
        self, axis: AxisName, direction: str, velocity_mm_min: float, distance_mm: float = 0.0
    ) -> RejectionReason | None:
        """Prüfe einen Jog gegen Geschwindigkeit und Verfahrweg des Profils."""
        limits = self._profile.axes[axis]
        if velocity_mm_min > limits.max_velocity_mm_min:
            return "limit_violation"
        position = self._control.position()[axis]
        target = position + (distance_mm if direction == "plus" else -distance_mm)
        room = (
            position < limits.travel_max_mm
            if direction == "plus"
            else position > limits.travel_min_mm
        )
        inside = limits.travel_min_mm <= target <= limits.travel_max_mm
        return None if room and inside else "limit_violation"

    def _required_tool_table_store(self) -> ToolTableStore:
        """Liefere die konfigurierte Tabelle oder eine kontrollierte Ablehnung."""
        if self._tool_table_store is None:
            raise FileNotFoundError("tool table store is not configured")
        return self._tool_table_store

    def _tool_table_snapshot(self) -> ToolTableSnapshot:
        """Lies die Werkzeugtabelle mit einer einheitlichen Fehlerübersetzung."""
        try:
            return self._required_tool_table_store().snapshot()
        except ToolTableError as error:
            raise _InvalidCommandParametersError(str(error)) from error


def _raise_if(reason: RejectionReason | None) -> None:
    if reason is not None:
        raise _RejectedError(reason)


def _checked_tool_table(store: ToolTableStore, tools: object) -> ToolTableSnapshot:
    try:
        return store.check(tools)
    except ToolTableError as error:
        raise _InvalidCommandParametersError(str(error)) from error


@contextmanager
def _staged(store: ToolTableStore, snapshot: ToolTableSnapshot) -> Iterator[Callable[[], None]]:
    """Wie ``store.staged``, nennt dem Bediener aber den Grund, wenn das Speichern scheitert."""
    try:
        with store.staged(snapshot) as put_in_force:
            yield put_in_force
    except ToolTableError as error:
        raise _RejectedError("internal_error", str(error)) from error


def accepted_response(
    command_id: str, data: Mapping[str, object] | None = None
) -> dict[str, object]:
    """Erzeuge eine positive, optional datentragende Kommandoantwort."""
    response: dict[str, object] = {
        "v": 1,
        "type": "command.response",
        "id": command_id,
        "status": "accepted",
    }
    if data is not None:
        response["data"] = dict(data)
    return response


def _rejected(command_id: str, reason: RejectionReason) -> dict[str, object]:
    return {
        "v": 1,
        "type": "command.response",
        "id": command_id,
        "status": "rejected",
        "reason": reason,
        "message": _REJECTION_MESSAGES[reason],
    }


def control_rejection(
    command_id: str, reason: RejectionReason, failure: ControlFailure | None
) -> dict[str, object]:
    """Lehne ein Kommando an eine nicht bereite Steuerung ab und nenne die Ursache."""
    message = _REJECTION_MESSAGES[reason]
    if reason == "control_failed" and failure is not None:
        message = f"{failure.cause} {message}"
    return rejected_response(command_id, reason, message)


def rejected_response(command_id: str, reason: RejectionReason, message: str) -> dict[str, object]:
    """Liefere eine vertragskonforme Ablehnung mit einer genaueren Meldung als der üblichen."""
    response = _rejected(command_id, reason)
    response["message"] = message
    return response


_REJECTION_MESSAGES: dict[RejectionReason, str] = {
    "estop_active": "Not-Aus ist aktiv.",
    "not_enabled": "Die Maschine ist nicht eingeschaltet.",
    "not_homed": "Nicht alle Achsen sind referenziert.",
    "wrong_mode": "Das Kommando ist im aktuellen Modus nicht zulässig.",
    "busy": "Die Maschine ist beschäftigt.",
    "limit_violation": "Die angeforderte Bewegung überschreitet den Verfahrweg oder die Dynamik.",
    "program_not_loaded": "Es ist kein Programm geladen.",
    "wrong_program_state": "Das Programm ist nicht im erforderlichen Zustand.",
    "jog_ended": "Der Jog ist schon beendet. Zum Weiterfahren neu drücken.",
    "not_executed": "LinuxCNC hat das Kommando nicht ausgeführt.",
    "invalid_params": "Die Kommando-Parameter sind ungültig.",
    "not_found": "Das Kommando ist nicht verfügbar.",
    "not_available": "Diese Funktion ist in dieser Version gesperrt.",
    "control_starting": "Die Steuerung startet noch.",
    "control_failed": (
        "Das Kommando hat die Maschine nicht erreicht. Bewegt sich noch etwas, Not-Aus drücken."
    ),
    "internal_error": "Das Kommando konnte nicht ausgeführt werden.",
}


_PROGRAM_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")


def _program_name(params: Mapping[str, object]) -> str:
    value = params.get("name")
    if _is_program_name(value):
        return value
    raise _InvalidCommandParametersError("name is missing or invalid")


def _event_id(params: Mapping[str, object]) -> str:
    """Lese die schema-definierte Ereignis-ID einer Quittierung."""
    value = params.get("event_id")
    if isinstance(value, str) and 1 <= len(value) <= 64:
        return value
    raise _InvalidCommandParametersError("event_id is missing or invalid")


def _is_program_name(value: object) -> bool:
    return isinstance(value, str) and _PROGRAM_NAME_PATTERN.fullmatch(value) is not None


def _is_positive_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _program_line(value: object) -> int | None:
    return cast(int, value) if _is_positive_integer(value) else None


def _program_progress(line: int | None, total_lines: int | None) -> float | None:
    if line is None or total_lines is None:
        return None
    return min(max(line / total_lines, 0.0), 1.0)


def _remaining_seconds(
    line: int | None,
    overrides: object,
    feed_rate_set: object,
    path_lengths: Mapping[int, tuple[float, float]] | None,
    rapid_rate_mm_min: float,
) -> float | None:
    """Schätze Restzeit aus verbleibender Vorschau-Geometrie und Overrides."""
    if line is None or not path_lengths:
        return None
    feed_override = _override_factor(overrides, "feed")
    rapid_override = _override_factor(overrides, "rapid")
    feed_rate = _positive_finite_value(feed_rate_set) or rapid_rate_mm_min
    if not math.isfinite(rapid_rate_mm_min) or rapid_rate_mm_min <= 0:
        return None
    feed_length = sum(
        feed for source_line, (feed, _rapid) in path_lengths.items() if source_line >= line
    )
    rapid_length = sum(
        rapid for source_line, (_feed, rapid) in path_lengths.items() if source_line >= line
    )
    seconds = (
        feed_length / (feed_rate * feed_override)
        + rapid_length / (rapid_rate_mm_min * rapid_override)
    ) * 60.0
    # Der Wert ist bewusst nur auf fünf Sekunden gerundet; die UI zeigt ihn
    # zusätzlich als grobe Minutenangabe statt als vermeintlich exakte ETA.
    return max(5.0, float(round(seconds / 5.0) * 5)) if seconds > 0 else 0.0


def _override_factor(overrides: object, name: str) -> float:
    raw = overrides.get(name) if isinstance(overrides, Mapping) else 100.0
    value = _positive_finite_value(raw)
    return (value / 100.0) if value is not None else 1.0


def _positive_finite_value(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) and number > 0 else None


def _preview_points(value: object) -> tuple[tuple[float, float, float], ...] | None:
    if not isinstance(value, list) or len(value) < 6 or len(value) % 3 != 0:
        return None
    numbers = [_positive_or_zero_number(item) for item in value]
    if any(number is None for number in numbers):
        return None
    return tuple(
        (
            cast(float, numbers[index]),
            cast(float, numbers[index + 1]),
            cast(float, numbers[index + 2]),
        )
        for index in range(0, len(numbers), 3)
    )


def _positive_or_zero_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _polyline_length(points: tuple[tuple[float, float, float], ...]) -> float:
    return sum(math.dist(start, end) for start, end in pairwise(points))


def _event(
    name: str,
    severity: str,
    message: str,
    data: Mapping[str, object] | None = None,
    *,
    event_id: str | None = None,
    requires_ack: bool = False,
) -> dict[str, object]:
    """Erzeuge ein Ereignis nach ``event.schema.json``."""
    event: dict[str, object] = {
        "v": 1,
        "type": "event",
        "event_id": event_id or uuid.uuid4().hex,
        "name": name,
        "severity": severity,
        "message": message,
        "requires_ack": requires_ack,
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }
    if data is not None:
        event["data"] = dict(data)
    return event


def _tool_change_event(pending: _PendingToolChange) -> dict[str, object]:
    """Erzeuge das schema-definierte, quittierbare M6-Ereignis."""
    what = f"Werkzeug T{pending.number} einsetzen" if pending.tool else "Spindel leeren"
    return _event(
        "tool_change_request",
        "info",
        f"{what} und Werkzeugwechsel quittieren.",
        pending.tool.as_document() if pending.tool else {"tool": pending.number},
        event_id=pending.event_id,
        requires_ack=True,
    )


def _tool_table_changed_event(revision: int) -> dict[str, object]:
    """Melde einen neuen Tabellenschnappschuss an alle verbundenen Clients."""
    return _event(
        "tool_table_changed",
        "info",
        "Die Werkzeugtabelle wurde aktualisiert.",
        {"revision": revision},
    )


def _command_id(command: Mapping[str, object]) -> str:
    value = command.get("id")
    if isinstance(value, str) and value:
        return value
    raise _InvalidCommandParametersError("id is missing or invalid")


def _fallback_command_id(command: Mapping[str, object]) -> str:
    value = command.get("id")
    return value if isinstance(value, str) and value else "invalid"


def _action(command: Mapping[str, object]) -> str:
    value = command.get("action")
    if isinstance(value, str):
        return value
    raise _InvalidCommandParametersError("action is missing or invalid")


def _params(command: Mapping[str, object]) -> Mapping[str, object]:
    value = command.get("params")
    if isinstance(value, Mapping):
        return value
    raise _InvalidCommandParametersError("params is missing or invalid")


def _axis(params: Mapping[str, object]) -> AxisName:
    value = params.get("axis")
    if value in AXES:
        return cast(AxisName, value)
    raise _InvalidCommandParametersError("axis is missing or invalid")


def _jog_start_parameters(params: Mapping[str, object]) -> tuple[AxisName, str, float]:
    return _axis(params), _direction(params), _positive_number(params, "velocity_mm_min")


def _jog_increment_parameters(params: Mapping[str, object]) -> tuple[AxisName, str, float, float]:
    return (
        _axis(params),
        _direction(params),
        _positive_number(params, "distance_mm"),
        _positive_number(params, "velocity_mm_min"),
    )


def _direction(params: Mapping[str, object]) -> str:
    value = params.get("direction")
    if value in {"plus", "minus"}:
        return cast(str, value)
    raise _InvalidCommandParametersError("direction is missing or invalid")


def _positive_number(params: Mapping[str, object], key: str) -> float:
    value = _number(params, key)
    if value <= 0:
        raise _InvalidCommandParametersError(f"{key} must be greater than zero")
    return value


def _number(params: Mapping[str, object], key: str) -> float:
    value = params.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _InvalidCommandParametersError(f"{key} is missing or invalid")
    number = float(value)
    if not math.isfinite(number):
        raise _InvalidCommandParametersError(f"{key} must be finite")
    return number
