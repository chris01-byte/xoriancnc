"""Kommandoausführung zwischen API und LinuxCNC-Laufzeitadapter."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol, cast

from config.profile import MachineProfile
from core.state_machine import AXES, AxisName, MachineState, RejectionReason, check_command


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

    def drain_error_messages(self) -> list[str]:
        """Lies konsumierende LinuxCNC-Fehlermeldungen genau einmal aus."""


@dataclass(frozen=True)
class _ActiveJog:
    """Eigentümer und Totmann-Task eines kontinuierlichen Jogs."""

    owner: str
    timeout_task: asyncio.Task[None]


class _InvalidCommandParametersError(ValueError):
    """Signalisiert eine defensive Parameterablehnung nach Schema-Validierung."""


class MachineCommandService:
    """Prüft und führt M2-Kommandos aus, einschließlich der Totmann-Regel."""

    def __init__(
        self,
        control: MachineControl,
        profile: MachineProfile,
        continuous_jog_timeout_seconds: float = 1.0,
    ) -> None:
        if continuous_jog_timeout_seconds <= 0 or not math.isfinite(continuous_jog_timeout_seconds):
            message = "continuous_jog_timeout_seconds must be a finite value greater than zero."
            raise ValueError(message)
        self._control = control
        self._profile = profile
        self._continuous_jog_timeout_seconds = continuous_jog_timeout_seconds
        self._active_jogs: dict[AxisName, _ActiveJog] = {}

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
            state = self._control.read_state()
        except Exception:
            return _rejected(command_id, "internal_error")
        reason = check_command(action, state)
        if reason is not None:
            return _rejected(command_id, reason)
        if self._active_jogs and action in _ACTIONS_BLOCKED_BY_CONTINUOUS_JOG:
            return _rejected(command_id, "busy")

        try:
            response = await self._dispatch(action, params, state, client_id, command_id)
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
        """Stoppe bei einem Service-Shutdown alle kontinuierlichen Jogs."""
        # SAFETY: Shutdown is equivalent to losing every jog owner.
        await self._stop_axes(tuple(self._active_jogs), suppress_errors=True)

    def drain_error_messages(self) -> list[str]:
        """Reiche LinuxCNC-Fehlermeldungen an den Ereigniskanal weiter."""
        return self._control.drain_error_messages()

    def snapshot(self) -> dict[str, object]:
        """Liefere Status und spiegele vom Service überwachte kontinuierliche Jogs."""
        snapshot = dict(self._control.snapshot())
        snapshot["busy"] = bool(snapshot.get("busy", False)) or bool(self._active_jogs)
        return snapshot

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
        elif action == "wcs.zero_axis":
            self._control.zero_wcs_axis(_axis(params))
        elif action == "mdi.execute":
            self._control.mdi_execute(_mdi_line(params))
        elif action == "override.set":
            target, value = _override_parameters(params)
            self._control.set_override(target, value)
        else:
            return _rejected(command_id, "not_found")
        return _accepted(command_id)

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


def _accepted(command_id: str) -> dict[str, object]:
    return {"v": 1, "type": "command.response", "id": command_id, "status": "accepted"}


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
    "invalid_params": "Die Kommando-Parameter sind ungültig.",
    "not_found": "Das Kommando ist nicht verfügbar.",
    "internal_error": "Das Kommando konnte nicht ausgeführt werden.",
}


_ACTIONS_BLOCKED_BY_CONTINUOUS_JOG = frozenset(
    {"axis.home", "jog.increment", "wcs.set_active", "wcs.zero_axis", "mdi.execute"}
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
