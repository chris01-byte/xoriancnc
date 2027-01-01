"""Ein Nachweis, so wie er bei den Daten der Maschine liegt (ADR-0042)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Proof:
    """Was jemand nachgewiesen oder übergangen hat."""

    at: str
    by: str | None
    """``None``: Das hat die Steuerung selbst festgestellt."""
    result: str
    basis: Mapping[str, object] = field(default_factory=dict)
    """Diese Werte standen dabei im Profil."""
    is_skipped: bool = False

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> Proof:
        """Lies ihn aus den Notizen der Maschine."""
        by = document["by"]
        return cls(
            str(document["at"]),
            None if by is None else str(by),
            str(document["result"]),
            dict(document["basis"]),
            document.get("is_skipped") is True,
        )
