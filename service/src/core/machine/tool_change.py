"""Werkzeugwechsel am HAL-Anschluss von LinuxCNC (ADR-0025, ADR-0027).

Das läuft neben jedem Vorgang: Auch eine MDI-Zeile kann auf ein Werkzeug warten.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from core.tool_data import AbortedChange

# iocontrol sieht alle 10 ms nach. Gemessen waren es höchstens 0,1 s.
_TAKEN_WITHIN_SECONDS = 1.0
# So lange nennt der Status nach einem Wechsel vielleicht noch das vorige Werkzeug. Gemessen waren
# es höchstens 40 ms.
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
        self.aborted: AbortedChange | None = None
        """Seitdem weiß niemand genau, was in der Spindel steckt."""
        self.is_told = False
        """Seit dem Start steht fest, was in ihr steckt. LinuxCNC beginnt mit einer leeren."""
        self._report_at: float | None = None
        """Gilt das dann noch, erfährt es der Bediener."""

    @property
    def count(self) -> int:
        """Nenne, wie viele Werkzeuge LinuxCNC bisher verlangt hat."""
        return self._request

    @property
    def waiting(self) -> bool:
        """Melde, ob LinuxCNC auf ein Werkzeug wartet."""
        return self._tool is not None

    @property
    def wanted(self) -> int | None:
        """Nenne das Werkzeug, auf das LinuxCNC wartet, 0 für keines."""
        return self._tool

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

    def observe(self, in_spindle: int) -> tuple[object, bool] | None:
        """Lies die Anforderung dieses Taktes. ``in_spindle`` ist, womit LinuxCNC rechnet.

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
        if self.aborted is not None and in_spindle != self.aborted.in_spindle:
            self.settle()  # LinuxCNC hat gewechselt, oder jemand hat das Werkzeug mit M61 genannt.
        if tool is None and self._tool is not None:
            self._end_request(self._tool, in_spindle, confirmed=pending is not None)
        self._tool = tool
        if pending is None:
            return None
        command_id, expires_at = pending
        if not taken and self._clock() < expires_at:
            return None
        self._confirmation = None
        self._changer.confirm_tool(False)
        return command_id, taken

    def _end_request(self, wanted: int, in_spindle: int, *, confirmed: bool) -> None:
        if wanted != in_spindle:
            # Bricht jemand mehrere Wechsel nacheinander ab, kann jedes dieser Werkzeuge stecken.
            before = () if self.aborted is None else self.aborted.wanted
            others = tuple(tool for tool in before if tool != wanted)
            # SAFETY: From this very tick on, even if LinuxCNC has probably taken the tool and only
            # does not say so yet. Otherwise somebody could start before anybody is asked.
            self.aborted = AbortedChange((*others, wanted), in_spindle)
            self._report_at = self._clock() + (_KNOWN_AFTER_SECONDS if confirmed else 0.0)
        elif confirmed:
            self.settle()  # Leer war die Spindel für LinuxCNC schon vorher. Jetzt ist sie es auch.

    def settle(self) -> None:
        """Was in der Spindel steckt, steht wieder fest."""
        self.aborted, self._report_at, self.is_told = None, None, True

    def new_abort(self) -> AbortedChange | None:
        """Nenne einen abgebrochenen Wechsel genau einmal, sobald kein Zweifel daran bleibt."""
        if self._report_at is None or self._clock() < self._report_at:
            return None
        self._report_at = None
        return self.aborted
