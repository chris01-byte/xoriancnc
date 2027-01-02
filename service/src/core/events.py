"""Ereignisse nach ``event.schema.json``: Etwas ist geschehen.

Was gerade gilt, steht dagegen nur im Status (ADR-0034). Die Nummer vergibt erst der API-Server,
wenn er ein Ereignis verteilt.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Literal

Sender = Literal["service", "linuxcnc"]


def new_event(
    name: str,
    severity: str,
    message: str,
    data: Mapping[str, object] | None = None,
    *,
    sender: Sender = "service",
    original: str | None = None,
) -> dict[str, object]:
    """Erzeuge ein Ereignis mit eigener Kennung und der Zeit von jetzt.

    ``original`` ist der Wortlaut von LinuxCNC, wenn ``message`` ihn übersetzt.
    """
    event: dict[str, object] = {
        "v": 1,
        "type": "event",
        "event_id": uuid.uuid4().hex,
        "name": name,
        "severity": severity,
        "sender": sender,
        "message": message,
        "timestamp": timestamp(),
    }
    if data is not None:
        event["data"] = dict(data)
    if original is not None:
        event["original"] = original
    return event


def timestamp() -> str:
    """Nenne die Zeit von jetzt nach ISO 8601 in UTC."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")
