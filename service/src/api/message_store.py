"""Nummeriert Ereignisse und behält die letzten für jeden, der sich neu verbindet (ADR-0034)."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Mapping
from typing import Final, cast

from api.schemas import ApiSchemaValidator
from core.events import new_event
from core.operation_log import FaultLog, Severity, record

KEPT_MESSAGES: Final = 50
_SEVERITIES: Final = ("info", "warning", "error")


class MessageStore:
    """Die Meldungen seit dem Dienststart, nicht nur die des jetzigen Profils."""

    def __init__(self, validator: ApiSchemaValidator, faults: FaultLog) -> None:
        self._validator = validator
        self._faults = faults
        self._number = 0
        self._recent: deque[str] = deque(maxlen=KEPT_MESSAGES)

    @property
    def recent(self) -> tuple[str, ...]:
        """Liefere die letzten Nachrichten, die älteste zuerst."""
        return tuple(self._recent)

    def add(self, event: Mapping[str, object]) -> str | None:
        """Nimm ein Ereignis auf, halte es im Protokoll fest und liefere die Nachricht dazu.

        Passt es nicht zum Vertrag, geht wenigstens sein Text als gewöhnliche Meldung hinaus.
        """
        for candidate in (event, _plain_message(event)):
            message = {**candidate, "number": self._number + 1}
            try:
                self._validator.validate_event(message)
                text = json.dumps(message, allow_nan=False, separators=(",", ":"))
            except Exception as error:
                self._faults.report("Ein Ereignis passt nicht zum Vertrag", error)
                continue
            self._number += 1
            self._recent.append(text)
            if message["name"] != "control_failed":  # steht schon mit Ausgabe im Protokoll
                severity = cast(Severity, message["severity"])
                details = {key: message[key] for key in ("name", "original") if key in message}
                record("message", severity, str(message["message"]), **details)
            return text
        return None


def _plain_message(event: Mapping[str, object]) -> dict[str, object]:
    severity, text = event.get("severity"), event.get("message")
    return new_event(
        "message",
        severity if isinstance(severity, str) and severity in _SEVERITIES else "warning",
        text if isinstance(text, str) and text else "Eine Meldung war unlesbar, siehe Protokoll.",
    )
