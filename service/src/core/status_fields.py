"""Baut den Status Feld für Feld. Scheitert eines, fehlt nur dieses (ADR-0034)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import cast

from core.modbus import SpindleTelemetry
from core.operation_log import FaultLog

SPINDLE_AT_REST_RPM = 5.0
"""Darunter gilt die Spindel als stehend. Ganz ruhig ist kein Messwert."""


def add_field(
    status: dict[str, object], name: str, read: Callable[[], object], faults: FaultLog
) -> None:
    """Lies ein Feld und trage es ein. Lässt es sich nicht lesen, fehlt es danach im Status."""
    try:
        status[name] = read()
    except Exception as error:
        # SAFETY: No value is better than an old or half-built one that looks current.
        status.pop(name, None)
        faults.report(f"Das Statusfeld {name} ließ sich nicht lesen", error)


def spindle_field(machine: Mapping[str, object], measured: SpindleTelemetry) -> dict[str, object]:
    """Füge zusammen, was LinuxCNC von der Spindel verlangt und was der Umrichter misst."""
    wanted = {name: machine[name] for name in ("direction", "rpm_set")}
    at_rest = _is_at_rest(
        measured,
        cast(float | None, machine["switched_at"]),
        shall_turn=machine["direction"] != "stopped",
    )
    return {**wanted, **measured.as_status_fields(), "at_rest": at_rest}


def _is_at_rest(
    measured: SpindleTelemetry, switched_at: float | None, *, shall_turn: bool
) -> bool | None:
    """Sage, ob die Spindel gemessen steht, ``None``, wenn es niemand weiß.

    SAFETY: That LinuxCNC has switched her off does not mean that she stands. From 24000 rpm she
    runs down for seconds, and a hand may be on its way to the tool.
    """
    rpm, measured_at = measured.rpm_actual, measured.measured_at
    if measured.stale or rpm is None or measured_at is None:
        return None
    if abs(rpm) >= SPINDLE_AT_REST_RPM:
        return False
    # SAFETY: She stood then, but has been switched on since. Drives stop answering just when they
    # start, and „Spindel steht“ stood there for 2.4 s at 13000 rpm.
    is_outdated = switched_at is not None and measured_at < switched_at
    # Ist sie eingeschaltet, kann sie seit seiner letzten Antwort angelaufen sein.
    may_have_started = shall_turn and measured.link == "error"
    return None if is_outdated or may_have_started else True


def tool_field(machine: Mapping[str, object]) -> dict[str, object]:
    """Nenne das Werkzeug, mit dem LinuxCNC rechnet, und welche vielleicht schon stecken."""
    aborted = cast(Mapping[str, Sequence[int]] | None, machine["aborted_change"])
    # Nach jedem gelungenen Wechsel steht dort einen Augenblick lang dasselbe wie nach einem
    # abgebrochenen. Ein laufendes Programm ist über den Zweifel hinaus (ADR-0027).
    is_running = cast(Mapping[str, object], machine["program"])["state"] == "active"
    doubtful = () if aborted is None or is_running else aborted["wanted"]
    return {
        **cast(Mapping[str, object], machine["tool"]),
        "doubtful_numbers": list(doubtful),
        "confirmed": machine["tool_told"],
        "last_number": None,  # Das weiß erst der Kommandodienst.
    }
