"""Zahlen so, wie der Bediener sie liest."""

from __future__ import annotations


def decimal_text(value: float) -> str:
    """Schreibe eine Zahl mit Dezimalkomma und ohne überflüssige Nullen."""
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return (text if text not in {"-0", ""} else "0").replace(".", ",")
