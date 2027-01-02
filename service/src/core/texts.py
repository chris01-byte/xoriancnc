"""Zahlen und Zeiten so, wie der Bediener, LinuxCNC und der Vertrag sie lesen."""

from __future__ import annotations

from datetime import UTC, datetime


def decimal_text(value: float) -> str:
    """Schreibe eine Zahl mit Dezimalkomma und ohne überflüssige Nullen."""
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return (text if text not in {"-0", ""} else "0").replace(".", ",")


def code_number(value: float) -> str:
    """Schreibe eine Zahl für G-Code und Werkzeugdatei, immer mit sechs Nachkommastellen.

    SAFETY: LinuxCNC reads „X1e-07“ as X1 and a word E behind it and refuses the whole line. The
    zero point stayed where it was, and nobody heard of it (B-57).
    """
    return f"{value:.6f}"


def seconds_text(seconds: float, digits: int = 2) -> str:
    """Schreibe eine Dauer mit Dezimalkomma."""
    return f"{seconds:.{digits}f} s".replace(".", ",")


def timestamp(moment: datetime) -> str:
    """Schreibe einen Zeitpunkt so, wie ihn der Vertrag verlangt."""
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
