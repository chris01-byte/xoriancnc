"""Baut den Status Feld für Feld. Scheitert eines, fehlt nur dieses (ADR-0034)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import cast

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


def spindle_field(
    wanted: Mapping[str, object], measured: Mapping[str, object]
) -> dict[str, object]:
    """Füge zusammen, was LinuxCNC von der Spindel verlangt und was der Umrichter misst.

    SAFETY: That LinuxCNC has switched her off does not mean that she stands. From 24000 rpm she
    runs down for seconds, and a hand may be on its way to the tool.
    """
    rpm = None if measured["stale"] else measured["rpm_actual"]
    at_rest = None if rpm is None else abs(cast(float, rpm)) < SPINDLE_AT_REST_RPM
    return {**wanted, **measured, "at_rest": at_rest}


def tool_field(machine: Mapping[str, object]) -> dict[str, object]:
    """Nenne das Werkzeug, mit dem LinuxCNC rechnet, und welches vielleicht schon steckt."""
    aborted = cast(Mapping[str, int] | None, machine["aborted_change"])
    # Nach jedem gelungenen Wechsel steht dort einen Augenblick lang dasselbe wie nach einem
    # abgebrochenen. Ein laufendes Programm ist über den Zweifel hinaus (ADR-0027).
    is_running = cast(Mapping[str, object], machine["program"])["state"] == "active"
    doubtful = None if aborted is None or is_running else aborted["wanted"]
    return {**cast(Mapping[str, object], machine["tool"]), "doubtful_number": doubtful}
