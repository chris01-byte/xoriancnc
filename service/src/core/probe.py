"""Service-seitige Antastzyklen und überprüfbare Ergebnis-Mathematik."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from config.profile import ProbeProfile
from core.state_machine import AxisName

ProbeKind = Literal["edge", "corner", "bore", "tool_length"]
ProbeOutcome = Literal["measured", "aborted", "no_contact", "limit"]
Direction = Literal["plus", "minus"]


class ProbeControl(Protocol):
    """Kleine, LinuxCNC-unabhängige Schnittstelle für einen G38-Antastschritt."""

    def probe_signal_active(self) -> bool:
        """Lies das kuratierte Tastersignal ohne es zu verändern."""

    def probe_contact(
        self,
        kind: ProbeKind,
        axis: AxisName,
        direction: Direction,
        distance_mm: float,
        feed_mm_min: float,
    ) -> float | None:
        """Führe einen G38-Suchschritt aus und liefere die Kontaktkoordinate."""

    def probe_contact_may_block(self) -> bool:
        """Melde, ob der Adapter für einen realen G38-Abschluss blockieren kann."""

    def probe_retract(self, axis: AxisName, direction: Direction, distance_mm: float) -> None:
        """Hebe nach Kontakt oder Abbruch in Gegenrichtung ab."""

    def probe_abort(self) -> None:
        """Brich einen möglichen LinuxCNC-G38-Schritt unverzüglich ab."""

    def probe_position(self) -> Mapping[str, float]:
        """Liefere die letzte Maschinenposition für Ergebnis- und Fehlerereignisse."""

    def probe_limit_active(self) -> bool:
        """Melde, ob während des Zyklus ein Endschalter aktiv ist."""


@dataclass(frozen=True)
class ProbeRequest:
    """Ein vollständig schema-validierter Zykluswunsch aus dem WebSocket-Vertrag."""

    kind: ProbeKind
    wcs: str | None
    axis: AxisName | None = None
    direction: Direction | None = None
    x_direction: Direction | None = None
    y_direction: Direction | None = None
    tool: int | None = None


@dataclass(frozen=True)
class ProbeCycleResult:
    """Mess- oder Abbruchergebnis inklusive übernahmefähiger Werte."""

    request: ProbeRequest
    outcome: ProbeOutcome
    position: dict[str, float]
    result: dict[str, float]
    wcs_values: dict[AxisName, float]


async def run_probe_cycle(
    control: ProbeControl,
    profile: ProbeProfile,
    request: ProbeRequest,
    cancelled: Callable[[], bool],
) -> ProbeCycleResult:
    """Führe schnell → Abheben → fein aus und beende jeden Fehlerpfad sicher."""
    if control.probe_signal_active():
        return _result(control, request, "limit")
    if cancelled():
        return await _abort(control, profile, request)

    last_motion: tuple[AxisName, Direction] | None = None

    async def contact(axis: AxisName, direction: Direction) -> float | None:
        """Merke den aktiven Suchvektor für ein sicheres Abheben bei Abbruch."""
        nonlocal last_motion
        last_motion = (axis, direction)
        return await _two_stage_contact(control, profile, request.kind, axis, direction, cancelled)

    try:
        if request.kind == "edge":
            axis, direction = _edge_parameters(request)
            contact_position = await contact(axis, direction)
            if contact_position is None:
                return _result(control, request, "no_contact")
            radius = profile.tip_diameter_mm / 2.0
            surface = contact_position + _direction_sign(direction) * radius
            return _result(
                control,
                request,
                "measured",
                result={axis: surface},
                wcs_values={axis: surface},
            )
        if request.kind == "corner":
            x_direction, y_direction = _corner_parameters(request)
            x_contact = await contact("x", x_direction)
            if x_contact is None:
                return _result(control, request, "no_contact")
            y_contact = await contact("y", y_direction)
            if y_contact is None:
                return _result(control, request, "no_contact")
            radius = profile.tip_diameter_mm / 2.0
            return _result(
                control,
                request,
                "measured",
                result={
                    "x": x_contact + _direction_sign(x_direction) * radius,
                    "y": y_contact + _direction_sign(y_direction) * radius,
                },
                wcs_values={
                    "x": x_contact + _direction_sign(x_direction) * radius,
                    "y": y_contact + _direction_sign(y_direction) * radius,
                },
            )
        if request.kind == "bore":
            contacts: dict[str, float] = {}
            for axis, direction in (("x", "minus"), ("x", "plus"), ("y", "minus"), ("y", "plus")):
                contact_position = await contact(axis, direction)
                if contact_position is None:
                    return _result(control, request, "no_contact")
                contacts[f"{axis}_{direction}"] = contact_position
            center = bore_center(
                contacts["x_minus"], contacts["x_plus"], contacts["y_minus"], contacts["y_plus"]
            )
            return _result(
                control,
                request,
                "measured",
                result=center,
                wcs_values=center,
            )
        if request.kind == "tool_length":
            toolsetter = profile.toolsetter
            if toolsetter is None:
                return _result(control, request, "limit")
            contact_position = await contact("z", "minus")
            if contact_position is None:
                return _result(control, request, "no_contact")
            return _result(
                control,
                request,
                "measured",
                result={"length_mm": tool_length(toolsetter.reference_height_mm, contact_position)},
                wcs_values={},
            )
    except ProbeLimitError:
        # SAFETY: An active limit is a terminal condition; no further search is issued.
        control.probe_abort()
        return _result(control, request, "limit")
    except ProbeAbortError:
        return await _abort(control, profile, request, last_motion)
    return _result(control, request, "limit")


async def _two_stage_contact(
    control: ProbeControl,
    profile: ProbeProfile,
    kind: ProbeKind,
    axis: AxisName,
    direction: Direction,
    cancelled: Callable[[], bool],
) -> float | None:
    """Tastet mit Profilwerten schnell, hebt ab und tastet fein erneut."""
    if cancelled():
        raise ProbeAbortError
    if control.probe_limit_active():
        raise ProbeLimitError
    fast = await _contact(
        control,
        kind,
        axis,
        direction,
        profile.max_search_distance_mm,
        profile.fast_feed_mm_min,
    )
    await asyncio.sleep(0)
    if cancelled():
        raise ProbeAbortError
    if control.probe_limit_active():
        raise ProbeLimitError
    if fast is None:
        return None
    control.probe_retract(axis, direction, profile.retract_distance_mm)
    await asyncio.sleep(0)
    if cancelled():
        raise ProbeAbortError
    if control.probe_limit_active():
        raise ProbeLimitError
    fine = await _contact(
        control,
        kind,
        axis,
        direction,
        profile.retract_distance_mm * 2.0,
        profile.fine_feed_mm_min,
    )
    await asyncio.sleep(0)
    if cancelled():
        raise ProbeAbortError
    if control.probe_limit_active():
        raise ProbeLimitError
    if fine is None:
        return None
    control.probe_retract(axis, direction, profile.retract_distance_mm)
    return fine


async def _abort(
    control: ProbeControl,
    profile: ProbeProfile,
    request: ProbeRequest,
    last_motion: tuple[AxisName, Direction] | None = None,
) -> ProbeCycleResult:
    """Brich ab und versuche die sichere Gegenbewegung, solange LinuxCNC bewegbar ist."""
    # SAFETY: Abort must first stop the active G38 command before any retract is requested.
    control.probe_abort()
    retract = last_motion
    if retract is None and request.axis is not None and request.direction is not None:
        retract = (request.axis, request.direction)
    if retract is not None:
        control.probe_retract(*retract, profile.retract_distance_mm)
    return _result(control, request, "aborted")


def edge_wcs_value(direction: Direction, tip_diameter_mm: float) -> float:
    """Berechne die WCS-Koordinate des Tastmittelpunkts an einer Kante bei WCS null."""
    return -_direction_sign(direction) * tip_diameter_mm / 2.0


def bore_center(
    x_minus_contact: float,
    x_plus_contact: float,
    y_minus_contact: float,
    y_plus_contact: float,
) -> dict[str, float]:
    """Bestimme die Bohrungsmitte; die Tastspitzenkorrektur hebt sich paarweise auf."""
    return {
        "x": (x_minus_contact + x_plus_contact) / 2.0,
        "y": (y_minus_contact + y_plus_contact) / 2.0,
    }


def tool_length(reference_height_mm: float, contact_z_mm: float) -> float:
    """Berechne die Werkzeuglänge gegen die profilierte Messtaster-Referenzhöhe."""
    return reference_height_mm - contact_z_mm


class ProbeAbortError(RuntimeError):
    """Interne Unterbrechung eines laufenden Antastzyklus."""


class ProbeLimitError(RuntimeError):
    """Ein Endschalter beendete einen Antastzyklus ohne Folgebewegung."""


async def _contact(
    control: ProbeControl,
    kind: ProbeKind,
    axis: AxisName,
    direction: Direction,
    distance_mm: float,
    feed_mm_min: float,
) -> float | None:
    """Starte reale, blockierende G38-Schritte nebenläufig; Simulationsadapter bleiben synchron."""
    if control.probe_contact_may_block():
        return await asyncio.to_thread(
            control.probe_contact, kind, axis, direction, distance_mm, feed_mm_min
        )
    return control.probe_contact(kind, axis, direction, distance_mm, feed_mm_min)


def _result(
    control: ProbeControl,
    request: ProbeRequest,
    outcome: ProbeOutcome,
    *,
    result: dict[str, float] | None = None,
    wcs_values: dict[AxisName, float] | None = None,
) -> ProbeCycleResult:
    position = {axis: float(control.probe_position().get(axis, 0.0)) for axis in ("x", "y", "z")}
    return ProbeCycleResult(
        request=request,
        outcome=outcome,
        position=position,
        result=result or {},
        wcs_values=wcs_values or {},
    )


def _edge_parameters(request: ProbeRequest) -> tuple[AxisName, Direction]:
    if request.axis is None or request.direction is None:
        raise ValueError("edge probe request has no axis or direction")
    return request.axis, request.direction


def _corner_parameters(request: ProbeRequest) -> tuple[Direction, Direction]:
    if request.x_direction is None or request.y_direction is None:
        raise ValueError("corner probe request has no directions")
    return request.x_direction, request.y_direction


def _direction_sign(direction: Direction) -> float:
    return 1.0 if direction == "plus" else -1.0
