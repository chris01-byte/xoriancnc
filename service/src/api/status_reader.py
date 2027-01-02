"""Liest und prüft den Status einmal je Takt für alle Verbindungen (ADR-0034)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from api.schemas import ApiSchemaValidator
from core.operation_log import FaultLog


class StatusSource(Protocol):
    """Liefert den Status der Maschine."""

    @property
    def measured_at(self) -> float:
        """Nenne die Zeit (``time.monotonic``), von der die Werte in ``snapshot`` sind."""

    def snapshot(self) -> dict[str, object]:
        """Lies den aktuellen Status. Was sich nicht lesen lässt, fehlt."""


@dataclass(frozen=True)
class CheckedStatus:
    """Ein Status, der dem Vertrag entspricht. Jedes Feld ist schon fertiger JSON-Text."""

    fields: Mapping[str, str]
    invalid: tuple[str, ...]
    measured_at_ms: int


class StatusReader:
    """Prüft jedes Feld für sich. Ein unlesbares nimmt kein anderes mit."""

    def __init__(
        self, source: StatusSource, validator: ApiSchemaValidator, faults: FaultLog
    ) -> None:
        self._source = source
        self._validator = validator
        self._faults = faults
        self._names = validator.status_fields
        self._valid: dict[str, str] = {}
        """Zuletzt gültige Texte. Was sich nicht geändert hat, wird nicht noch einmal geprüft."""
        self._measured_at_ms = 0

    def read(self) -> CheckedStatus:
        """Lies den Status. Das scheitert nie, schlimmstenfalls sind alle Felder unlesbar."""
        try:
            # SAFETY: The time first. The values are then at least as new as it says. If it cannot
            # be read, the last one stays, and the values get old.
            self._measured_at_ms = round(self._source.measured_at * 1000)
            status = self._source.snapshot()
        except Exception as error:
            self._faults.report("Der Status ließ sich nicht lesen", error)
            status = {}
        fields = {
            name: text
            for name in self._names
            if name in status and (text := self._checked(name, status[name])) is not None
        }
        invalid = tuple(name for name in self._names if name not in fields)
        return CheckedStatus(fields, invalid, self._measured_at_ms)

    def _checked(self, name: str, value: object) -> str | None:
        try:
            # JSON kennt weder „keine Zahl" noch unendlich. Kein Browser könnte es lesen.
            text = json.dumps(value, allow_nan=False, separators=(",", ":"))
            if self._valid.get(name) != text:
                self._validator.validate_status_field(name, value)
                self._valid[name] = text
        except Exception as error:
            self._faults.report(f"Das Statusfeld {name} passt nicht zum Vertrag", error)
            return None
        return text
