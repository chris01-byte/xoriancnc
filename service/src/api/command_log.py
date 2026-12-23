"""Welche Kommandos einer Verbindung ins Protokoll gehören, und wie oft (B-50)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Mapping
from functools import partial
from typing import cast

from api.access import AccessRole
from core.operation_log import Severity, record

# Ein gehaltener Jog erneuert sich viermal je Sekunde. Nach einer längeren Pause ist es ein neuer.
_RENEWAL_SECONDS = 1.0
# So lange muss ein Regler stehen, bis sein Wert als eingestellt gilt.
_SETTLE_SECONDS = 1.0


class CommandLog:
    """Hält die Kommandos einer Verbindung fest, ohne dass Wichtiges darin untergeht."""

    def __init__(self, client: str, peer: str | None) -> None:
        self.origin: dict[str, object] = {"client": client[:8], "peer": peer}
        self._jogs: dict[object, tuple[object, float]] = {}
        self._settling: dict[object, tuple[asyncio.TimerHandle, Callable[[], None]]] = {}
        self._stranger_noted = False

    def add(
        self,
        role: AccessRole | None,
        command: Mapping[str, object],
        response: Mapping[str, object],
        seconds: float,
    ) -> None:
        """Halte ein Kommando mit Absender, Ergebnis und Dauer fest."""
        action, params = command.get("action"), command.get("params")
        accepted = response["status"] == "accepted"
        if role != "operator":
            # Nur dass es jemand versucht hat, und nichts davon, was er geschickt hat. Sonst könnte
            # jedes Gerät im Netz das Protokoll füllen.
            if self._stranger_noted:
                return
            self._stranger_noted, params = True, None
        elif accepted and self._is_routine(action, params):
            return
        severity: Severity = "info" if accepted else "warning"
        if response.get("reason") in {"internal_error", "control_failed"}:
            severity = "error"
        result = "angenommen" if accepted else f"abgelehnt: {response.get('message')}"
        entry = partial(
            record,
            "command",
            severity,
            f"{action} {result}",
            action=action,
            params=params,
            status=response["status"],
            reason=response.get("reason"),
            duration_ms=round(seconds * 1000.0, 1),
            role=role,
            **self.origin,
        )
        if accepted and action == "override.set":
            self._record_when_settled(cast(Mapping[str, object], params)["target"], entry)
        else:
            entry()

    def close(self) -> None:
        """Halte beim Ende der Verbindung fest, was noch wartet."""
        settling, self._settling = self._settling, {}
        for handle, entry in settling.values():
            handle.cancel()
            entry()

    def _is_routine(self, action: object, params: object) -> bool:
        """Erkenne angenommene Kommandos, die nichts Neues sagen."""
        details = params if isinstance(params, Mapping) else {}
        axis = details.get("axis")
        if action == "jog.stop":
            self._jogs.pop(axis, None)
        if action != "jog.start":
            return action == "tool.table.get"
        now = time.monotonic()
        direction, seen_at = self._jogs.get(axis, (None, 0.0))
        self._jogs[axis] = (details.get("direction"), now)
        return direction == details.get("direction") and now - seen_at < _RENEWAL_SECONDS

    def _record_when_settled(self, target: object, entry: Callable[[], None]) -> None:
        """Ein Regler schickt beim Ziehen Dutzende Werte. Es zählt der, bei dem er stehen bleibt."""
        previous = self._settling.get(target)
        if previous is not None:
            previous[0].cancel()

        def settle() -> None:
            del self._settling[target]
            entry()

        handle = asyncio.get_running_loop().call_later(_SETTLE_SECONDS, settle)
        self._settling[target] = (handle, entry)
