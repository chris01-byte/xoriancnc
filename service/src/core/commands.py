"""Kommandoausführung zwischen API und LinuxCNC-Laufzeitadapter."""

from __future__ import annotations

import asyncio
import math
import re
import uuid
from collections import deque
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol, cast

from config.profile import MachineProfile
from core.state_machine import (
    AXES,
    AxisName,
    MachineState,
    ProgramState,
    RejectionReason,
    check_command,
)
from core.tool_table import ToolDefinition, ToolTableError, ToolTableSnapshot, ToolTableStore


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
    """Kleine, LinuxCNC-unabhängige Schnittstelle für Maschinenaktionen."""

    def snapshot(self) -> dict[str, object]:
        """Liefere den vollständigen Status-Schnappschuss für den API-Stream."""

    def read_state(self) -> MachineState:
        """Lies den aktuellen Zustand für die verbindliche Vorbedingungsprüfung."""

    def enable(self) -> None:
        """Schalte die Simulator-Maschine ein."""

    def disable(self) -> None:
        """Stoppe Bewegung und schalte die Simulator-Maschine aus."""

    def home_axis(self, axis: AxisName) -> None:
        """Starte die Referenzfahrt einer Achse."""

    def home_all(self, homing_order: tuple[AxisName, ...]) -> None:
        """Starte Referenzfahrten in der Reihenfolge des Profils."""

    def jog_start(self, axis: AxisName, direction: str, velocity_mm_min: float) -> None:
        """Starte kontinuierliches Joggen."""

    def jog_stop(self, axis: AxisName) -> None:
        """Stoppe kontinuierliches Joggen einer Achse."""

    def jog_increment(
        self,
        axis: AxisName,
        direction: str,
        distance_mm: float,
        velocity_mm_min: float,
    ) -> None:
        """Führe einen inkrementellen Jog-Schritt aus."""

    def set_active_wcs(self, wcs: str) -> None:
        """Aktiviere ein Werkstück-Koordinatensystem."""

    def zero_wcs_axis(self, axis: AxisName) -> None:
        """Setze die aktuelle Position einer WCS-Achse auf Null."""

    def mdi_execute(self, line: str) -> None:
        """Sende eine schema-valide MDI-Zeile an LinuxCNC."""

    def set_override(self, target: str, value: float) -> None:
        """Setze einen Override in Prozent."""

    def program_load(self, name: str, path: Path, total_lines: int) -> None:
        """Öffne ein bereits sicher aufgelöstes Programm ohne es zu starten."""

    def program_start(self, single_block: bool) -> None:
        """Starte das geladene Programm im normalen oder Einzelsatzbetrieb."""

    def program_pause(self) -> None:
        """Halte einen laufenden Programmlauf an."""

    def program_resume(self, single_block: bool) -> None:
        """Setze einen angehaltenen Programmlauf fort."""

    def program_stop(self) -> None:
        """Brich einen möglichen Programmlauf sicher ab."""

    def program_set_single_block(self, enabled: bool) -> None:
        """Setze den service-eigenen Einzelsatzmodus für den nächsten Schritt."""

    def apply_tool_table(self, snapshot: ToolTableSnapshot) -> None:
        """Übernimm eine bereits validierte Tabelle in LinuxCNC und die Vorschau."""

    def pending_tool_change_number(self) -> int | None:
        """Liefere die von LinuxCNC für M6 angeforderte Werkzeugnummer."""

    def acknowledge_tool_change(self) -> None:
        """Quittiere den genau einen wartenden LinuxCNC-Werkzeugwechsel."""

    def drain_error_messages(self) -> list[str]:
        """Lies konsumierende LinuxCNC-Fehlermeldungen genau einmal aus."""

    def drain_telemetry_events(self) -> list[dict[str, object]]:
        """Liefere einmalige, nicht bewegungsrelevante Telemetrieereignisse."""


@dataclass(frozen=True)
class _ActiveJog:
    """Eigentümer und Totmann-Task eines kontinuierlichen Jogs."""

    owner: str
    timeout_task: asyncio.Task[None]


@dataclass(frozen=True)
class _ProgramRun:
    """Vom Service beobachteter Lauf, aus dem ein Abschlussereignis entsteht."""

    definition: ProgramDefinition
    has_been_active: bool = False


@dataclass(frozen=True)
class _PendingToolChange:
    """Service-eigenes, an genau eine M6-Anforderung gebundenes Ereignis."""

    event_id: str
    tool: ToolDefinition


class _InvalidCommandParametersError(ValueError):
    """Signalisiert eine defensive Parameterablehnung nach Schema-Validierung."""


class MachineCommandService:
    """Prüft und führt API-Kommandos samt Totmann- und Programmlaufregeln aus."""

    def __init__(
        self,
        control: MachineControl,
        profile: MachineProfile,
        continuous_jog_timeout_seconds: float = 1.0,
        program_resolver: ProgramResolver | None = None,
        tool_table_store: ToolTableStore | None = None,
    ) -> None:
        if continuous_jog_timeout_seconds <= 0 or not math.isfinite(continuous_jog_timeout_seconds):
            message = "continuous_jog_timeout_seconds must be a finite value greater than zero."
            raise ValueError(message)
        self._control = control
        self._profile = profile
        self._continuous_jog_timeout_seconds = continuous_jog_timeout_seconds
        self._program_resolver = program_resolver
        self._tool_table_store = tool_table_store
        self._active_jogs: dict[AxisName, _ActiveJog] = {}
        self._loaded_program: ProgramDefinition | None = None
        self._single_block = False
        self._fallback_preview_revision = 0
        self._program_run: _ProgramRun | None = None
        self._pending_tool_change: _PendingToolChange | None = None
        self._acknowledged_tool_change_number: int | None = None
        self._events: deque[dict[str, object]] = deque()

    @property
    def active_jog_axes(self) -> frozenset[AxisName]:
        """Gib die aktuell durch die Totmann-Regel überwachten Achsen zurück."""
        return frozenset(self._active_jogs)

    async def execute(self, command: Mapping[str, object], client_id: str) -> dict[str, object]:
        """Prüfe ein bereits schema-valides Kommando und liefere seine Antwort."""
        try:
            command_id = _command_id(command)
            action = _action(command)
            params = _params(command)
        except _InvalidCommandParametersError:
            return _rejected(_fallback_command_id(command), "invalid_params")

        try:
            state = self._state_with_loaded_program(self._control.read_state())
        except Exception:
            return _rejected(command_id, "internal_error")
        reason = check_command(action, state)
        if reason is not None:
            return _rejected(command_id, reason)
        if self._active_jogs and action in _ACTIONS_BLOCKED_BY_CONTINUOUS_JOG:
            return _rejected(command_id, "busy")

        try:
            response = await self._dispatch(action, params, state, client_id, command_id)
        except FileNotFoundError:
            return _rejected(command_id, "not_found")
        except _InvalidCommandParametersError:
            return _rejected(command_id, "invalid_params")
        except Exception:
            return _rejected(command_id, "internal_error")
        return response

    async def client_disconnected(self, client_id: str) -> None:
        """Stoppe jedes kontinuierliche Jog des getrennten Clients sofort."""
        owned_axes = tuple(
            axis for axis, active_jog in self._active_jogs.items() if active_jog.owner == client_id
        )
        # SAFETY: A lost WebSocket owner must never leave a continuous jog active.
        await self._stop_axes(owned_axes, suppress_errors=True)

    async def close(self) -> None:
        """Stoppe bei einem Service-Shutdown Jogs und einen möglichen Programmlauf."""
        # SAFETY: Shutdown is equivalent to losing every jog owner and program operator.
        await self._stop_axes(tuple(self._active_jogs), suppress_errors=True)
        with suppress(Exception):
            # SAFETY: The low-level abort prevents a detached service from leaving motion active.
            self._control.program_stop()
        self._program_run = None
        self._pending_tool_change = None

    def drain_error_messages(self) -> list[str]:
        """Reiche LinuxCNC-Fehler weiter und unterdrücke einen falschen Laufabschluss.

        Der Ereignispoller ruft diese Methode vor :meth:`drain_events` auf. Ein
        Fehler aus LinuxCNC beendet die laufende Beobachtung, denn ein
        ``program_finished``-Ereignis wäre dann semantisch falsch.
        """
        messages = self._control.drain_error_messages()
        if messages:
            self._program_run = None
        return messages

    def drain_events(self) -> list[dict[str, object]]:
        """Liefere einmalig Programmlauf-Ereignisse für den asynchronen API-Kanal.

        Der Aufrufer pollt diese Methode zentral, damit mehrere WebSocket-Clients
        keinen Programmlauf mehrfach als beendet melden können. LinuxCNC-Fehler
        bleiben weiterhin über :meth:`drain_error_messages` separat konsumierbar.
        """
        self._observe_tool_change()
        self._observe_program_completion()
        events = list(self._events)
        self._events.clear()
        telemetry_events = self._control.drain_telemetry_events()
        events.extend(telemetry_events)
        return events

    def pending_events(self) -> list[dict[str, object]]:
        """Gib aktuell quittierbare Ereignisse für neu verbundene Clients zurück."""
        pending = self._pending_tool_change
        return [_tool_change_event(pending)] if pending is not None else []

    def snapshot(self) -> dict[str, object]:
        """Liefere Status samt Programmlauf und Vorschau-Revision.

        Ein generischer Laufzeitadapter darf den Programmlauf erst mit dem
        nächsten Statuspoll spiegeln. Der Command-Service hält deshalb die beim
        Laden bekannten Metadaten stabil, ohne selbst einen Maschinenzustand zu
        erfinden.
        """
        snapshot = dict(self._control.snapshot())
        snapshot["busy"] = bool(snapshot.get("busy", False)) or bool(self._active_jogs)
        snapshot["program"] = self._program_snapshot(snapshot.get("program"))
        snapshot["preview_revision"] = self._preview_revision(snapshot)
        return snapshot

    def _state_with_loaded_program(self, state: MachineState) -> MachineState:
        """Ergänze die unmittelbar nach ``program.load`` bekannte Metadatenlage.

        LinuxCNC bestätigt ``program_open`` asynchron. Bis der nächste Poll
        dessen Dateinamen enthält, bleibt das gerade geladene Programm dennoch
        für die Start-Prüfung sichtbar. Ein tatsächlich gemeldeter Lauf- oder
        Pause-Zustand wird niemals überschrieben.
        """
        if self._loaded_program is None or state.program_state != "none":
            return state
        return replace(state, program_state="loaded")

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

    def _program_snapshot(self, raw_program: object) -> dict[str, object]:
        """Normalisiere Programmdaten, die den v1-Statusvertrag erfüllen müssen."""
        raw = dict(raw_program) if isinstance(raw_program, Mapping) else {}
        loaded = self._loaded_program
        raw_state = raw.get("state")
        state: ProgramState
        if raw_state in {"none", "loaded", "running", "paused", "tool_change"}:
            state = cast(ProgramState, raw_state)
        else:
            state = "none"

        raw_name = raw.get("name")
        name = raw_name if _is_program_name(raw_name) else None
        line = _program_line(raw.get("line"))
        total_lines = _program_total_lines(raw.get("total_lines"))

        if loaded is not None:
            name = loaded.name
            total_lines = loaded.total_lines
            if state == "none":
                state = "loaded"

        if name is None and state != "tool_change":
            state = "none"
            line = None
            total_lines = None

        single_block = (
            self._single_block if loaded is not None else bool(raw.get("single_block", False))
        )
        return {
            "state": state,
            "name": name,
            "line": line,
            "total_lines": total_lines,
            "progress": _program_progress(line, total_lines),
            "single_block": single_block,
        }

    def _preview_revision(self, snapshot: Mapping[str, object]) -> int:
        """Bevorzuge Adapter-Revisionsnummern, sichere aber Fallbacks für Testdoubles."""
        source_revision = snapshot.get("preview_revision")
        if _is_non_negative_integer(source_revision):
            self._fallback_preview_revision = max(
                self._fallback_preview_revision, cast(int, source_revision)
            )
        return self._fallback_preview_revision

    def _observe_program_completion(self) -> None:
        """Erzeuge genau ein Ereignis nach einem tatsächlich beobachteten Programmlauf."""
        run = self._program_run
        if run is None:
            return
        try:
            snapshot = self.snapshot()
        except Exception:
            return
        program = snapshot.get("program")
        if not isinstance(program, Mapping):
            return
        state = program.get("state")
        if state in {"running", "paused", "tool_change"}:
            if not run.has_been_active:
                self._program_run = replace(run, has_been_active=True)
            return
        line = _program_line(program.get("line"))
        total_lines = _program_total_lines(program.get("total_lines"))
        has_reached_end = line is not None and total_lines is not None and line >= total_lines
        if not run.has_been_active and not has_reached_end:
            return
        self._events.append(_program_finished_event(run.definition, line, total_lines))
        self._program_run = None

    def _observe_tool_change(self) -> None:
        """Spiegle einen zentral beobachteten LinuxCNC-M6-Wartezustand als Event."""
        try:
            requested_number = self._control.pending_tool_change_number()
        except Exception:
            return
        if requested_number is None:
            self._acknowledged_tool_change_number = None
            return
        if requested_number == self._acknowledged_tool_change_number:
            return
        pending = self._pending_tool_change
        if pending is not None and pending.tool.tool == requested_number:
            return
        table_store = self._tool_table_store
        if table_store is None:
            return
        try:
            tool = table_store.snapshot().by_tool(requested_number)
        except ToolTableError:
            # SAFETY: A damaged table must not leave an M6 handshake blocking the interpreter.
            with suppress(Exception):
                self._control.program_stop()
            self._program_run = None
            self._events.append(_error_event("Die Werkzeugtabelle konnte nicht gelesen werden."))
            return
        if tool is None:
            # SAFETY: A program must not remain stuck at an unconfigured tool request.
            with suppress(Exception):
                self._control.program_stop()
            self._program_run = None
            self._events.append(
                _error_event(f"Werkzeug T{requested_number} ist nicht in der Werkzeugtabelle.")
            )
            return
        pending = _PendingToolChange(event_id=uuid.uuid4().hex, tool=tool)
        self._pending_tool_change = pending
        self._events.append(_tool_change_event(pending))

    async def _dispatch(
        self,
        action: str,
        params: Mapping[str, object],
        state: MachineState,
        client_id: str,
        command_id: str,
    ) -> dict[str, object]:
        if action == "machine.enable":
            self._control.enable()
        elif action == "machine.disable":
            # SAFETY: Stop registered continuous jogs before disabling the machine.
            await self._stop_axes(tuple(self._active_jogs), suppress_errors=True)
            # SAFETY: Abort a program explicitly before removing machine enable.
            self._control.program_stop()
            self._program_run = None
            self._pending_tool_change = None
            self._control.disable()
        elif action == "axis.home":
            target = _home_target(params)
            if target == "all":
                self._control.home_all(_homing_order(self._profile))
            else:
                self._control.home_axis(target)
        elif action == "jog.start":
            axis, direction, velocity = _jog_start_parameters(params)
            motion_reason = _continuous_motion_reason(
                self._profile, state, axis, direction, velocity
            )
            if motion_reason is not None:
                return _rejected(command_id, motion_reason)
            active_jog = self._active_jogs.get(axis)
            if active_jog is not None and active_jog.owner != client_id:
                return _rejected(command_id, "busy")
            if active_jog is not None:
                await _cancel_task(active_jog.timeout_task)
            self._control.jog_start(axis, direction, velocity)
            self._active_jogs[axis] = _ActiveJog(
                owner=client_id,
                timeout_task=asyncio.create_task(self._stop_after_timeout(axis, client_id)),
            )
        elif action == "jog.stop":
            await self._stop_axes((_axis(params),))
        elif action == "jog.increment":
            axis, direction, distance, velocity = _jog_increment_parameters(params)
            motion_reason = _increment_motion_reason(
                self._profile,
                state,
                axis,
                direction,
                distance,
                velocity,
            )
            if motion_reason is not None:
                return _rejected(command_id, motion_reason)
            self._control.jog_increment(axis, direction, distance, velocity)
        elif action == "wcs.set_active":
            self._control.set_active_wcs(_wcs(params))
            self._fallback_preview_revision += 1
        elif action == "wcs.zero_axis":
            self._control.zero_wcs_axis(_axis(params))
            self._fallback_preview_revision += 1
        elif action == "mdi.execute":
            self._control.mdi_execute(_mdi_line(params))
        elif action == "override.set":
            target, value = _override_parameters(params)
            self._control.set_override(target, value)
        elif action == "program.load":
            definition = self._resolve_program(_program_name(params))
            self._control.program_load(definition.name, definition.path, definition.total_lines)
            self._loaded_program = definition
            self._program_run = None
            self._fallback_preview_revision += 1
        elif action == "program.start":
            if self._loaded_program is None:
                return _rejected(command_id, "program_not_loaded")
            self._control.program_start(self._single_block)
            self._program_run = _ProgramRun(definition=self._loaded_program)
        elif action == "program.pause":
            self._control.program_pause()
        elif action == "program.resume":
            self._control.program_resume(self._single_block)
        elif action == "program.stop":
            # SAFETY: program.stop must also cancel an open M6 acknowledgement path.
            self._control.program_stop()
            self._program_run = None
            self._pending_tool_change = None
            self._acknowledged_tool_change_number = None
        elif action == "program.set_single_block":
            enabled = _single_block_enabled(params)
            self._control.program_set_single_block(enabled)
            self._single_block = enabled
        elif action == "tool.table.get":
            table = self._tool_table_snapshot()
            return _accepted(command_id, table.as_document())
        elif action == "tool.table.update":
            table_store = self._required_tool_table_store()
            snapshot = table_store.replace(params.get("tools"))
            self._control.apply_tool_table(snapshot)
            self._events.append(_tool_table_changed_event(snapshot.revision))
            return _accepted(command_id, snapshot.as_document())
        elif action == "event.ack":
            event_id = _event_id(params)
            pending = self._pending_tool_change
            if pending is None or pending.event_id != event_id:
                return _rejected(command_id, "not_found")
            # SAFETY: This is the only service path that releases a waiting M6.
            self._control.acknowledge_tool_change()
            self._pending_tool_change = None
            self._acknowledged_tool_change_number = pending.tool.tool
        else:
            return _rejected(command_id, "not_found")
        return _accepted(command_id)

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

    async def _stop_after_timeout(self, axis: AxisName, owner: str) -> None:
        try:
            await asyncio.sleep(self._continuous_jog_timeout_seconds)
        except asyncio.CancelledError:
            return
        active_jog = self._active_jogs.get(axis)
        if active_jog is None or active_jog.owner != owner:
            return
        # SAFETY: A continuous jog expires without an explicit jog.stop from its owner.
        await self._stop_axes((axis,), cancel_timeout=False, suppress_errors=True)

    async def _stop_axes(
        self,
        axes: tuple[AxisName, ...],
        *,
        cancel_timeout: bool = True,
        suppress_errors: bool = False,
    ) -> None:
        first_error: Exception | None = None
        for axis in axes:
            active_jog = self._active_jogs.pop(axis, None)
            if active_jog is not None and cancel_timeout:
                await _cancel_task(active_jog.timeout_task)
            try:
                # SAFETY: The service owns the definitive stop for every continuous jog.
                self._control.jog_stop(axis)
            except Exception as error:
                first_error = first_error or error
                continue
        if first_error is not None and not suppress_errors:
            raise first_error


def _accepted(command_id: str, data: Mapping[str, object] | None = None) -> dict[str, object]:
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


_REJECTION_MESSAGES: dict[RejectionReason, str] = {
    "estop_active": "Not-Aus ist aktiv.",
    "not_enabled": "Die Maschine ist nicht eingeschaltet.",
    "not_homed": "Nicht alle Achsen sind referenziert.",
    "wrong_mode": "Das Kommando ist im aktuellen Modus nicht zulässig.",
    "busy": "Die Maschine ist beschäftigt.",
    "limit_violation": "Die angeforderte Bewegung überschreitet den Verfahrweg oder die Dynamik.",
    "program_not_loaded": "Es ist kein Programm geladen.",
    "wrong_program_state": "Das Programm ist nicht im erforderlichen Zustand.",
    "invalid_params": "Die Kommando-Parameter sind ungültig.",
    "not_found": "Das Kommando ist nicht verfügbar.",
    "internal_error": "Das Kommando konnte nicht ausgeführt werden.",
}


_ACTIONS_BLOCKED_BY_CONTINUOUS_JOG = frozenset(
    {
        "axis.home",
        "jog.increment",
        "wcs.set_active",
        "wcs.zero_axis",
        "mdi.execute",
        "program.load",
        "program.start",
        "program.pause",
        "program.resume",
        "program.set_single_block",
        "tool.table.update",
    }
)


_PROGRAM_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")


def _program_name(params: Mapping[str, object]) -> str:
    value = params.get("name")
    if _is_program_name(value):
        return value
    raise _InvalidCommandParametersError("name is missing or invalid")


def _single_block_enabled(params: Mapping[str, object]) -> bool:
    value = params.get("enabled")
    if isinstance(value, bool):
        return value
    raise _InvalidCommandParametersError("enabled is missing or invalid")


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


def _is_non_negative_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _program_line(value: object) -> int | None:
    return cast(int, value) if _is_positive_integer(value) else None


def _program_total_lines(value: object) -> int | None:
    return cast(int, value) if _is_positive_integer(value) else None


def _program_progress(line: int | None, total_lines: int | None) -> float | None:
    if line is None or total_lines is None:
        return None
    return min(max(line / total_lines, 0.0), 1.0)


def _program_finished_event(
    definition: ProgramDefinition,
    line: int | None,
    total_lines: int | None,
) -> dict[str, object]:
    """Erzeuge das genau definierte, nicht quittierbare Abschlussereignis."""
    final_total = total_lines if total_lines is not None else definition.total_lines
    final_line = line if line is not None else final_total
    return {
        "v": 1,
        "type": "event",
        "event_id": uuid.uuid4().hex,
        "name": "program_finished",
        "severity": "info",
        "message": f"Programm „{definition.name}“ wurde beendet.",
        "requires_ack": False,
        "data": {
            "program": definition.name,
            "line": final_line,
            "total_lines": final_total,
        },
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }


def _tool_change_event(pending: _PendingToolChange) -> dict[str, object]:
    """Erzeuge das schema-definierte, quittierbare M6-Ereignis."""
    return {
        "v": 1,
        "type": "event",
        "event_id": pending.event_id,
        "name": "tool_change_request",
        "severity": "info",
        "message": f"Werkzeug T{pending.tool.tool} einsetzen und Werkzeugwechsel quittieren.",
        "requires_ack": True,
        "data": pending.tool.as_document(),
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }


def _tool_table_changed_event(revision: int) -> dict[str, object]:
    """Melde einen neuen Tabellenschnappschuss an alle verbundenen Clients."""
    return {
        "v": 1,
        "type": "event",
        "event_id": uuid.uuid4().hex,
        "name": "tool_table_changed",
        "severity": "info",
        "message": "Die Werkzeugtabelle wurde aktualisiert.",
        "requires_ack": False,
        "data": {"revision": revision},
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }


def _error_event(message: str) -> dict[str, object]:
    """Erzeuge einen nicht quittierbaren Service-Fehler für den Ereigniskanal."""
    return {
        "v": 1,
        "type": "event",
        "event_id": uuid.uuid4().hex,
        "name": "error",
        "severity": "error",
        "message": message,
        "requires_ack": False,
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }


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


def _home_target(params: Mapping[str, object]) -> AxisName | Literal["all"]:
    value = params.get("axis")
    if value == "all":
        return "all"
    return _axis(params)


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


def _wcs(params: Mapping[str, object]) -> str:
    value = params.get("wcs")
    if value in {"g54", "g55", "g56", "g57", "g58", "g59"}:
        return cast(str, value)
    raise _InvalidCommandParametersError("wcs is missing or invalid")


def _mdi_line(params: Mapping[str, object]) -> str:
    value = params.get("line")
    if isinstance(value, str) and 1 <= len(value) <= 254:
        return value
    raise _InvalidCommandParametersError("line is missing or invalid")


def _override_parameters(params: Mapping[str, object]) -> tuple[str, float]:
    target = params.get("target")
    if target not in {"feed", "rapid", "spindle"}:
        raise _InvalidCommandParametersError("target is missing or invalid")
    value = _number(params, "value")
    maximum = 100.0 if target == "rapid" else 200.0
    if value < 0 or value > maximum:
        raise _InvalidCommandParametersError("value is outside the allowed range")
    return cast(str, target), value


def _homing_order(profile: MachineProfile) -> tuple[AxisName, ...]:
    return tuple(sorted(AXES, key=lambda axis: (profile.axes[axis].homing.sequence, axis)))


def _continuous_motion_reason(
    profile: MachineProfile,
    state: MachineState,
    axis: AxisName,
    direction: str,
    velocity_mm_min: float,
) -> RejectionReason | None:
    axis_profile = profile.axes[axis]
    if velocity_mm_min > axis_profile.max_velocity_mm_min:
        return "limit_violation"
    position = _position(state, axis)
    if direction == "plus" and position >= axis_profile.travel_max_mm:
        return "limit_violation"
    if direction == "minus" and position <= axis_profile.travel_min_mm:
        return "limit_violation"
    return None


def _increment_motion_reason(
    profile: MachineProfile,
    state: MachineState,
    axis: AxisName,
    direction: str,
    distance_mm: float,
    velocity_mm_min: float,
) -> RejectionReason | None:
    continuous_reason = _continuous_motion_reason(profile, state, axis, direction, velocity_mm_min)
    if continuous_reason is not None:
        return continuous_reason
    signed_distance = distance_mm if direction == "plus" else -distance_mm
    target = _position(state, axis) + signed_distance
    axis_profile = profile.axes[axis]
    if not axis_profile.travel_min_mm <= target <= axis_profile.travel_max_mm:
        return "limit_violation"
    return None


def _position(state: MachineState, axis: AxisName) -> float:
    value = state.position.get(axis)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _InvalidCommandParametersError("machine position is invalid")
    position = float(value)
    if not math.isfinite(position):
        raise _InvalidCommandParametersError("machine position is not finite")
    return position


async def _cancel_task(task: asyncio.Task[None]) -> None:
    if task is asyncio.current_task() or task.done():
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        return
