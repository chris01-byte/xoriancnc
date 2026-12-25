"""Werkzeugwechsel am HAL-Anschluss von LinuxCNC (ADR-0025, ADR-0027).

Das läuft neben jedem Vorgang: Auch eine MDI-Zeile kann auf ein Werkzeug warten.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

# iocontrol sieht alle 0,1 s nach.
_TAKEN_WITHIN_SECONDS = 1.0
# So lange nennt der Status nach einem Wechsel vielleicht noch das vorige Werkzeug.
_KNOWN_AFTER_SECONDS = 0.3


class ToolChanger(Protocol):
    """Anschluss an den Werkzeugwechsel von LinuxCNC, siehe ``core.machine.pins``."""

    @property
    def requested_tool(self) -> int | None: ...

    @property
    def tool_confirmed(self) -> bool: ...

    def confirm_tool(self, active: bool) -> None: ...


class ToolChange:
    """Zählt die Anforderungen von LinuxCNC und reicht die Bestätigung des Bedieners weiter."""

    def __init__(self, changer: ToolChanger, clock: Callable[[], float]) -> None:
        self._changer = changer
        self._clock = clock
        self._request = 0
        self._tool: int | None = None
        self._confirmation: tuple[object, float] | None = None
        """Das Kommando, das auf LinuxCNC wartet, und bis wann."""
        self._ended: tuple[int, float] | None = None
        """Dieses Werkzeug verlangt LinuxCNC nicht mehr. Ob es drin ist, zeigt sich danach."""

    @property
    def waiting(self) -> bool:
        """Melde, ob LinuxCNC auf ein Werkzeug wartet."""
        return self._tool is not None

    def document(self) -> dict[str, int] | None:
        """Liefere die offene Anforderung. Jede hat eine eigene Nummer."""
        return {"request": self._request, "tool": self._tool} if self._tool is not None else None

    def confirm(self, request: int, tool: int, command_id: object) -> bool:
        """Bestätige genau diese Anforderung und dieses Werkzeug. Eine verspätete gilt nicht."""
        if self._confirmation is not None or (request, tool) != (self._request, self._tool):
            return False
        self._confirmation = (command_id, self._clock() + _TAKEN_WITHIN_SECONDS)
        # SAFETY: This is the only way to let a waiting tool change go on.
        self._changer.confirm_tool(True)
        return True

    def observe(self) -> tuple[object, bool] | None:
        """Lies die Anforderung dieses Taktes.

        Ist eine Bestätigung erledigt, kommt ihr Kommando zurück und ob LinuxCNC sie nahm.
        """
        # In dieser Reihenfolge: Sonst sähe eine gerade genommene Bestätigung aus wie eine neue
        # Anforderung.
        confirmed = self._changer.tool_confirmed
        tool = self._changer.requested_tool
        pending = self._confirmation
        # SAFETY: The confirmation is gone as soon as LinuxCNC has taken it. A request without it
        # is the next one, even if the gap between the two was too short to be seen here.
        taken = pending is not None and (tool is None or not confirmed)
        if tool is not None and (self._tool is None or taken):
            self._request += 1
        if tool is not None:
            self._ended = None
        elif self._tool is not None:
            self._ended = (self._tool, self._clock() + _KNOWN_AFTER_SECONDS)
        self._tool = tool
        if pending is None:
            return None
        command_id, expires_at = pending
        if not taken and self._clock() < expires_at:
            return None
        self._confirmation = None
        self._changer.confirm_tool(False)
        return command_id, taken

    def aborted(self, in_spindle: int) -> int | None:
        """Nenne einmal das verlangte Werkzeug, wenn LinuxCNC weiter mit einem anderen rechnet."""
        if self._ended is None or self._clock() < self._ended[1]:
            return None
        wanted, self._ended = self._ended[0], None
        return wanted if wanted != in_spindle else None
