"""Was bei den Daten der Maschine über ihre Inbetriebnahme liegt (ADR-0042)."""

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
    """Diese Werte standen dabei im Profil oder müssen seither darin stehen."""
    is_skipped: bool = False

    def fits(self, basis: Mapping[str, object]) -> bool:
        """Melde, ob er für diese Werte aus dem Profil gilt. Was dort fehlt, weiß noch niemand."""
        return all(name in self.basis and self.basis[name] == basis[name] for name in basis)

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


@dataclass(frozen=True)
class Fix:
    """Ein Wert, der im Profil anders heißen muss."""

    path: str
    value: float | bool | str
    before: float | bool | str | None
    text: str


@dataclass(frozen=True)
class Correction:
    """Was sich bei einem Punkt als falsch herausgestellt hat."""

    fixes: tuple[Fix, ...]
    basis: Mapping[str, object] = field(default_factory=dict)
    """Diese Werte standen dabei im Profil. Stehen dort andere, ist sie erledigt."""

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> Correction:
        """Lies sie aus den Notizen der Maschine."""
        fixes = (
            Fix(str(one["path"]), one["value"], one["before"], str(one["text"]))
            for one in document["fixes"]
        )
        return cls(tuple(fixes), dict(document["basis"]))
