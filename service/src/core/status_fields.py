"""Baut den Status Feld für Feld. Scheitert eines, fehlt nur dieses (ADR-0034)."""

from __future__ import annotations

from collections.abc import Callable

from core.operation_log import FaultLog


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
