"""Kommandoausführung zwischen API und LinuxCNC-Laufzeitadapter."""

from __future__ import annotations

import asyncio
import logging
import math
import re
import uuid
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import Literal, Protocol, cast

from config.profile import MachineProfile, ProbeProfile
from core.machine.control import ControlFailure, ControlUnavailableError
from core.operation_log import FaultLog
from core.probe import (
    Direction,
    ProbeControl,
    ProbeCycleResult,
    ProbeKind,
    ProbeRequest,
    run_probe_cycle,
)
from core.state_machine import (
    ACTIONS_WITHOUT_CONTROL,
    AXES,
    STOPPING_ACTIONS,
    UNAVAILABLE_FUNCTIONS,
    AxisName,
    ControlState,
    MachineState,
    ProgramState,
    RejectionReason,
    check_availability,
    check_command,
    check_control,
)
from core.tool_table import ToolDefinition, ToolTableError, ToolTableSnapshot, ToolTableStore

_LOGGER = logging.getLogger("xoriand.commands")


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

    @property
    def control_state(self) -> ControlState:
        """Melde, ob die Steuerung startet, bereit oder ausgefallen ist."""

    @property
    def control_failure(self) -> ControlFailure | None:
        """Nenne die Ursache, wenn die Steuerung ausgefallen ist."""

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

    def program_start(self, single_block: bool, dry_run: bool, z_lift_mm: float) -> None:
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

    def drain_control_events(self) -> list[dict[str, str]]:
        """Liefere Ausfälle und gescheiterte Abläufe der Steuerung genau einmal."""

    def drain_telemetry_events(self) -> list[dict[str, object]]:
        """Liefere einmalige, nicht bewegungsrelevante Telemetrieereignisse."""

    def probe_signal_active(self) -> bool:
        """Lies das kuratierte Tastersignal für den Antastzyklus."""

    def probe_contact(
        self,
        kind: ProbeKind,
        axis: AxisName,
        direction: Direction,
        distance_mm: float,
        feed_mm_min: float,
    ) -> float | None:
        """Führe einen G38-Schritt aus und liefere die Kontaktkoordinate."""

    def probe_contact_may_block(self) -> bool:
        """Melde, ob der konkrete Adapter den G38-Abschluss synchron abwartet."""

    def probe_retract(self, axis: AxisName, direction: Direction, distance_mm: float) -> None:
        """Hebe nach Antastkontakt oder Abbruch ab."""

    def probe_abort(self) -> None:
        """Brich einen aktiven Antastschritt sicher ab."""

    def probe_position(self) -> Mapping[str, float]:
        """Liefere die letzte Maschinenposition des Antastadapters."""

    def probe_limit_active(self) -> bool:
        """Melde Endschalteraktivität während eines Antastzyklus."""

    def apply_probe_wcs(self, wcs: str, values: Mapping[AxisName, float]) -> None:
        """Übernimm ein bestätigtes Antastergebnis in ein WCS."""


@dataclass(frozen=True)
class _ActiveJog:
    """Eigentümer und Totmann-Task eines kontinuierlichen Jogs."""

    owner: str
    timeout_task: asyncio.Task[None]


@dataclass(frozen=True)
class _ProgramRun:
    """Vom Service beobachteter Lauf, aus dem ein Abschlussereignis entsteht."""

    definition: ProgramDefinition
    dry_run: bool
    has_been_active: bool = False


@dataclass(frozen=True)
class _PendingToolChange:
    """Service-eigenes, an genau eine M6-Anforderung gebundenes Ereignis."""

    event_id: str
    tool: ToolDefinition


@dataclass
class _ActiveProbe:
    """Laufender Antastzyklus und sein sofort auslösbarer Abbruchmarker."""

    request: ProbeRequest
    cancelled: bool = False
    task: asyncio.Task[None] | None = None


class _InvalidCommandParametersError(ValueError):
    """Signalisiert eine defensive Parameterablehnung nach Schema-Validierung."""


class ProgramWriteBlockedError(RuntimeError):
    """Ein laufendes Programm darf nicht über HTTP ersetzt werden."""

    reason = "busy"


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
        # Nur vom Service erzeugte Vorschaugeometrie: keine G-Code-Analyse im
        # Command-Kern und niemals Daten aus dem Browser.
        self._preview_path_lengths: dict[str, dict[int, tuple[float, float]]] = {}
        self._program_run: _ProgramRun | None = None
        self._pending_tool_change: _PendingToolChange | None = None
        self._acknowledged_tool_change_number: int | None = None
        self._events: deque[dict[str, object]] = deque()
        self._faults = FaultLog(_LOGGER)
        self._active_probe: _ActiveProbe | None = None
        self._probe_results: dict[str, ProbeCycleResult] = {}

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

        # SAFETY: Locked functions are rejected before anything touches the machine.
        reason = check_availability(action, params)
        if reason is not None:
            return _rejected(command_id, reason)
        reason = check_control(action, self._control.control_state)
        if reason is not None:
            return control_rejection(command_id, reason, self._control.control_failure)
        if action in ACTIONS_WITHOUT_CONTROL:
            return self._answer_without_control(action, command_id)
        if action in STOPPING_ACTIONS:
            return await self._answer(command_id, action, self._stop(action, params, command_id))
        try:
            state = self._state_with_loaded_program(self._control.read_state())
        except Exception:
            _LOGGER.exception("Der Zustand der Maschine ließ sich nicht lesen.")
            return _rejected(command_id, "internal_error")
        reason = check_command(action, state)
        if reason is not None:
            return _rejected(command_id, reason)
        if self._active_jogs and action in _ACTIONS_BLOCKED_BY_CONTINUOUS_JOG:
            return _rejected(command_id, "busy")
        if self._active_probe is not None:
            return _rejected(command_id, "busy")
        return await self._answer(
            command_id, action, self._dispatch(action, params, state, client_id, command_id)
        )

    async def _answer(
        self, command_id: str, action: str, execution: Awaitable[dict[str, object]]
    ) -> dict[str, object]:
        """Führe ein geprüftes Kommando aus und übersetze jeden Fehler in eine Ablehnung."""
        try:
            return await execution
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

    async def _stop(
        self, action: str, params: Mapping[str, object], command_id: str
    ) -> dict[str, object]:
        """Halte an oder schalte aus. Das gilt in jedem Zustand und fragt deshalb keinen ab."""
        if action == "machine.disable":
            # SAFETY: First and unconditionally (B-13). It aborts every motion and returns only
            # when the machine is off. Everything after it is mere bookkeeping.
            self._control.disable()
            self._forget_run()
        elif action == "program.stop":
            # SAFETY: program.stop must also cancel an open M6 acknowledgement path.
            self._control.program_stop()
            self._program_run = None
            self._pending_tool_change = None
            self._acknowledged_tool_change_number = None
            await self._abort_probe(suppress_errors=True)
        elif action == "probe.abort":
            await self._abort_probe(suppress_errors=False)
        elif self._active_probe is not None:
            return _rejected(command_id, "busy")
        else:
            await self._stop_axes((_axis(params),))
        return accepted_response(command_id)

    def _answer_without_control(self, action: str, command_id: str) -> dict[str, object]:
        """Beantworte, was der Service allein weiß, in jedem Zustand der Maschine."""
        if action == "tool.table.get":
            try:
                return accepted_response(command_id, self._tool_table_snapshot().as_document())
            except FileNotFoundError:
                return _rejected(command_id, "not_found")
            except _InvalidCommandParametersError:
                return _rejected(command_id, "invalid_params")
        return _rejected(command_id, "not_found")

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
        await self._abort_probe(suppress_errors=True)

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

    def ensure_program_write_allowed(self, name: str) -> None:
        """Verhindere das Ersetzen einer Datei, die der Interpreter gerade benutzt."""
        loaded = self._loaded_program
        if loaded is None or loaded.name != name or self._control.control_state != "connected":
            return
        state = self._state_with_loaded_program(self._control.read_state())
        if state.program_state in {"running", "paused", "tool_change"} or state.busy:
            # SAFETY: Replacing bytes used by an active interpreter is forbidden.
            raise ProgramWriteBlockedError("Das laufende Programm darf nicht gespeichert werden.")

    def program_file_saved(self, name: str) -> bool:
        """Lade ein nur geladenes Programm nach atomischem Speichern kontrolliert neu."""
        loaded = self._loaded_program
        if loaded is None or loaded.name != name or self._control.control_state != "connected":
            return False
        definition = self._resolve_program(name)
        self._control.program_load(definition.name, definition.path, definition.total_lines)
        self._loaded_program = definition
        self._preview_path_lengths.pop(name, None)
        self._fallback_preview_revision += 1
        return True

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

    def drain_events(self) -> list[dict[str, object]]:
        """Liefere einmalig Programmlauf-Ereignisse für den asynchronen API-Kanal.

        Der Aufrufer pollt diese Methode zentral, damit mehrere WebSocket-Clients
        keinen Programmlauf mehrfach als beendet melden können. LinuxCNC-Fehler
        bleiben weiterhin über :meth:`drain_error_messages` separat konsumierbar.
        """
        for event in self._control.drain_control_events():
            # SAFETY: After a failure nothing of the old run may continue or count as finished.
            if event["name"] == "control_failed":
                self._forget_run()
            self._events.append(_control_event(event["name"], event["message"]))
        try:
            self._observe_tool_change()
            self._observe_program_completion()
        except Exception as error:
            # Ein unlesbarer Status darf keine Meldung aufhalten, die schon vorliegt.
            self._faults.report("Der Programmlauf ließ sich nicht beobachten", error)
        events = list(self._events)
        self._events.clear()
        telemetry_events = self._control.drain_telemetry_events()
        events.extend(telemetry_events)
        return events

    def announce_tool_table(self) -> None:
        """Lass alle Clients die Werkzeugtabelle neu laden, etwa nach einem Profilwechsel."""
        self._events.append(_tool_table_changed_event(self._tool_table_snapshot().revision))

    def _forget_run(self) -> None:
        """Vergiss, was mit der Steuerung oder dem Ausschalten geendet hat."""
        self._program_run = None
        self._pending_tool_change = None
        self._acknowledged_tool_change_number = None
        for active_jog in self._active_jogs.values():
            active_jog.timeout_task.cancel()
        self._active_jogs.clear()
        probe, self._active_probe = self._active_probe, None
        if probe is not None and probe.task is not None:
            # SAFETY: Without lifting off. Nothing may move after switching off (B-13).
            probe.task.cancel()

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
        snapshot["busy"] = (
            bool(snapshot.get("busy", False))
            or bool(self._active_jogs)
            or self._active_probe is not None
        )
        snapshot["program"] = self._program_snapshot(snapshot.get("program"), snapshot)
        snapshot["preview_revision"] = self._preview_revision(snapshot)
        snapshot["unavailable_functions"] = list(UNAVAILABLE_FUNCTIONS)
        # Von einer Aktivierung weiß nur die Aufsicht über die Steuerung. Sie trägt sie ein.
        snapshot["profile_activation"] = None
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

    def _program_snapshot(
        self, raw_program: object, snapshot: Mapping[str, object] | None = None
    ) -> dict[str, object]:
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
        dry_run = (
            self._program_run.dry_run
            if self._program_run is not None and state in {"running", "paused", "tool_change"}
            else False
        )
        remaining_seconds = _remaining_seconds(
            line,
            snapshot.get("overrides") if snapshot is not None else None,
            snapshot.get("feed_rate_set") if snapshot is not None else None,
            self._preview_path_lengths.get(name) if name is not None else None,
            min(axis.max_velocity_mm_min for axis in self._profile.axes.values()),
        )
        return {
            "state": state,
            "name": name,
            "line": line,
            "total_lines": total_lines,
            "progress": _program_progress(line, total_lines),
            "single_block": single_block,
            "dry_run": dry_run,
            "remaining_seconds": remaining_seconds,
            "remaining_paused": state == "paused"
            or (single_block and state in {"running", "tool_change"}),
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
            dry_run = _dry_run(params)
            # SAFETY: The lift is a required profile value, never a client parameter.
            self._control.program_start(
                self._single_block, dry_run, self._profile.program.dry_run_z_lift_mm
            )
            self._program_run = _ProgramRun(definition=self._loaded_program, dry_run=dry_run)
        elif action == "program.pause":
            self._control.program_pause()
        elif action == "program.resume":
            self._control.program_resume(self._single_block)
        elif action == "program.set_single_block":
            enabled = _single_block_enabled(params)
            self._control.program_set_single_block(enabled)
            self._single_block = enabled
        elif action == "tool.table.update":
            table_store = self._required_tool_table_store()
            snapshot = table_store.replace(params.get("tools"))
            self._control.apply_tool_table(snapshot)
            self._events.append(_tool_table_changed_event(snapshot.revision))
            return accepted_response(command_id, snapshot.as_document())
        elif action == "event.ack":
            event_id = _event_id(params)
            pending = self._pending_tool_change
            if pending is None or pending.event_id != event_id:
                return _rejected(command_id, "not_found")
            # SAFETY: This is the only service path that releases a waiting M6.
            self._control.acknowledge_tool_change()
            self._pending_tool_change = None
            self._acknowledged_tool_change_number = pending.tool.tool
        elif action in {"probe.edge", "probe.corner", "probe.bore", "probe.tool_length"}:
            request = _probe_request(action, params)
            profile = self._profile.probe
            if profile is None:
                return rejected_response(
                    command_id,
                    "not_found",
                    "Im aktiven Profil ist kein Tastereingang konfiguriert.",
                )
            control = cast(ProbeControl, self._control)
            if control.probe_signal_active():
                return rejected_response(
                    command_id,
                    "limit_violation",
                    "Das Tastersignal ist bereits aktiv; Antasten wurde nicht gestartet.",
                )
            if request.kind == "tool_length" and profile.toolsetter is None:
                return rejected_response(
                    command_id,
                    "not_found",
                    (
                        "Im aktiven Profil ist kein Messtaster für die "
                        "Werkzeuglängenvermessung konfiguriert."
                    ),
                )
            active = _ActiveProbe(request=request)
            self._active_probe = active
            active.task = asyncio.create_task(self._run_probe(active, profile, control))
        elif action == "probe.apply":
            self._apply_probe_result(_probe_result_id(params))
        else:
            return _rejected(command_id, "not_found")
        return accepted_response(command_id)

    async def _run_probe(
        self, active: _ActiveProbe, profile: ProbeProfile, control: ProbeControl
    ) -> None:
        """Führe den asynchronen Zyklus aus und veröffentliche genau ein Ergebnisereignis."""
        try:
            result = await run_probe_cycle(
                control, profile, active.request, lambda: active.cancelled
            )
        except Exception:
            _LOGGER.exception("Der Antastzyklus ist gescheitert.")
            # SAFETY: A failed cycle implementation must still stop a possibly active G38 move.
            with suppress(Exception):
                control.probe_abort()
            result = ProbeCycleResult(
                request=active.request,
                outcome="limit",
                position={axis: 0.0 for axis in AXES},
                result={},
                wcs_values={},
            )
        if self._active_probe is active:
            self._active_probe = None
        result_id = uuid.uuid4().hex
        if result.outcome == "measured":
            self._probe_results[result_id] = result
        self._events.append(_probe_result_event(result_id, profile, result))

    async def _abort_probe(self, *, suppress_errors: bool) -> None:
        """Markiere einen Zyklus, stoppe G38 und warte vor Folgebefehlen aufs Abheben."""
        active = self._active_probe
        if active is None:
            return
        active.cancelled = True
        try:
            # SAFETY: Stop the interpreter-owned G38 motion before the cycle retracts.
            cast(ProbeControl, self._control).probe_abort()
        except Exception:
            if not suppress_errors:
                raise
        task = active.task
        if task is not None and task is not asyncio.current_task():
            with suppress(Exception):
                await task

    def _apply_probe_result(self, result_id: str) -> None:
        """Übernimm ausschließlich ein explizit bestätigtes, erfolgreiches Ergebnis."""
        result = self._probe_results.get(result_id)
        if result is None or result.outcome != "measured":
            raise FileNotFoundError(result_id)
        if result.request.kind == "tool_length":
            self._apply_tool_length(result)
            self._probe_results.pop(result_id, None)
            return
        wcs = result.request.wcs
        if wcs is None:
            raise _InvalidCommandParametersError("probe result has no WCS")
        cast(ProbeControl, self._control).apply_probe_wcs(wcs, result.wcs_values)
        self._fallback_preview_revision += 1
        self._probe_results.pop(result_id, None)

    def _apply_tool_length(self, result: ProbeCycleResult) -> None:
        """Schreibe eine bestätigte Werkzeuglänge atomar in die Service-Tabelle."""
        tool_number = result.request.tool
        value = result.result.get("length_mm")
        if tool_number is None or value is None:
            raise _InvalidCommandParametersError("tool-length result is incomplete")
        table_store = self._required_tool_table_store()
        current = table_store.snapshot()
        if current.by_tool(tool_number) is None:
            raise FileNotFoundError(str(tool_number))
        tools = [tool.as_document() for tool in current.tools]
        for tool in tools:
            if tool["tool"] == tool_number:
                tool["length_mm"] = value
        snapshot = table_store.replace(tools)
        self._control.apply_tool_table(snapshot)
        self._events.append(_tool_table_changed_event(snapshot.revision))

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
                if self._control.control_state == "connected":
                    _LOGGER.exception("Der Jog-Stopp der Achse %s ist gescheitert.", axis.upper())
                first_error = first_error or error
                continue
        if first_error is not None and not suppress_errors:
            raise first_error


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
    "invalid_params": "Die Kommando-Parameter sind ungültig.",
    "not_found": "Das Kommando ist nicht verfügbar.",
    "not_available": "Diese Funktion ist in dieser Version gesperrt.",
    "control_starting": "Die Steuerung startet noch.",
    "control_failed": (
        "Das Kommando hat die Maschine nicht erreicht. Bewegt sich noch etwas, Not-Aus drücken."
    ),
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
        "probe.edge",
        "probe.corner",
        "probe.bore",
        "probe.tool_length",
        "probe.apply",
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


def _dry_run(params: Mapping[str, object]) -> bool:
    value = params.get("dry_run")
    if isinstance(value, bool):
        return value
    raise _InvalidCommandParametersError("dry_run is missing or invalid")


def _event_id(params: Mapping[str, object]) -> str:
    """Lese die schema-definierte Ereignis-ID einer Quittierung."""
    value = params.get("event_id")
    if isinstance(value, str) and 1 <= len(value) <= 64:
        return value
    raise _InvalidCommandParametersError("event_id is missing or invalid")


def _probe_result_id(params: Mapping[str, object]) -> str:
    value = params.get("result_id")
    if isinstance(value, str) and 1 <= len(value) <= 64:
        return value
    raise _InvalidCommandParametersError("result_id is missing or invalid")


def _probe_request(action: str, params: Mapping[str, object]) -> ProbeRequest:
    """Überführe enge WebSocket-Parameter in eine zyklusinterne Beschreibung."""
    if action == "probe.edge":
        return ProbeRequest(
            kind="edge",
            axis=_axis(params),
            direction=_probe_direction(params, "direction"),
            wcs=_wcs(params),
        )
    if action == "probe.corner":
        return ProbeRequest(
            kind="corner",
            x_direction=_probe_direction(params, "x_direction"),
            y_direction=_probe_direction(params, "y_direction"),
            wcs=_wcs(params),
        )
    if action == "probe.bore":
        return ProbeRequest(kind="bore", wcs=_wcs(params))
    if action == "probe.tool_length":
        tool = params.get("tool")
        if not _is_positive_integer(tool):
            raise _InvalidCommandParametersError("tool is missing or invalid")
        return ProbeRequest(kind="tool_length", tool=cast(int, tool), wcs=None)
    raise _InvalidCommandParametersError("probe action is invalid")


def _probe_direction(params: Mapping[str, object], key: str) -> Direction:
    value = params.get(key)
    if value in {"plus", "minus"}:
        return cast(Direction, value)
    raise _InvalidCommandParametersError(f"{key} is missing or invalid")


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


def _probe_result_event(
    result_id: str, profile: ProbeProfile, result: ProbeCycleResult
) -> dict[str, object]:
    """Erzeuge das schema-definierte, nie automatisch übernommene Antastergebnis."""
    parameters = {
        "tip_diameter_mm": profile.tip_diameter_mm,
        "fast_feed_mm_min": profile.fast_feed_mm_min,
        "fine_feed_mm_min": profile.fine_feed_mm_min,
        "max_search_distance_mm": profile.max_search_distance_mm,
        "retract_distance_mm": profile.retract_distance_mm,
    }
    messages = {
        "measured": "Antastzyklus abgeschlossen; Ergebnis vor der Übernahme prüfen.",
        "aborted": "Antastzyklus wurde abgebrochen und sicher angehalten.",
        "no_contact": "Kein Tastkontakt innerhalb des profilierten Suchwegs.",
        "limit": "Antastzyklus wurde wegen aktivem Signal oder Endschalter beendet.",
    }
    severity = "info" if result.outcome == "measured" else "warning"
    return {
        "v": 1,
        "type": "event",
        "event_id": uuid.uuid4().hex,
        "name": "probe_result",
        "severity": severity,
        "message": messages[result.outcome],
        "requires_ack": False,
        "data": {
            "result_id": result_id,
            "kind": result.request.kind,
            "outcome": result.outcome,
            "position": result.position,
            "result": result.result,
            "parameters": parameters,
            "wcs": result.request.wcs,
            "tool": result.request.tool,
        },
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


def _control_event(name: str, message: str) -> dict[str, object]:
    """Übersetze eine Meldung des Maschinenprozesses in ein Ereignis für die UI."""
    return {
        **_error_event(message),
        "name": "control_failed" if name == "control_failed" else "error",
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
