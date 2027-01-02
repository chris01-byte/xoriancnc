"""Nach einem Not-Aus sagt erst einmal kein Eingang etwas über sich selbst (ADR-0042)."""

from __future__ import annotations

from typing import Final

from core.commissioning.watch import Step, View

_STARTS_WITHIN_SECONDS: Final = 3.0
"""So lange braucht ein Antrieb mindestens, bis er wieder meldet, was mit ihm ist."""
_QUIET_FOR_SECONDS: Final = 1.0
_WAITS_NO_LONGER_THAN_SECONDS: Final = 10.0
"""Meldet dann noch einer eine Störung, hat er wirklich eine, oder er ist verkehrt angeschlossen."""


class AfterEstop:
    """Sagt, worauf noch zu warten ist, bevor ein Schalter oder ein Draht zählt.

    SAFETY: The E-stop takes the power from the drives, and sometimes from the switches, too. Their
    inputs drop, and when they come back it looks like a hand. So it proved four wires that nobody
    had touched (B-438), and its own input was offered as the limit switch (B-442).
    """

    def __init__(self) -> None:
        self._is_over = True
        self._closed_at: float | None = None
        self._changed_at = 0.0
        self._currents: tuple[bool, ...] = ()

    def begin(self) -> None:
        """Ab jetzt ist wieder abzuwarten, etwa weil die Steuerung ausgefallen ist."""
        self._is_over, self._closed_at = False, None

    def take(self, view: View) -> Step | None:
        """Nimm den nächsten Augenblick. ``None``: Jetzt zählt, was sich meldet."""
        if not view.estop_closed:
            self.begin()
            return "release_estop"
        if self._is_over:
            return None
        if self._closed_at is None:
            self._closed_at = self._changed_at = view.now
        elif view.currents != self._currents:
            self._changed_at = view.now
        self._currents = view.currents
        waited = view.now - self._closed_at
        is_quiet = view.now - self._changed_at >= _QUIET_FOR_SECONDS
        has_fault = any(view.tripped[name] for name in view.tripped if name.endswith("-fault"))
        is_long_enough = waited >= (
            _WAITS_NO_LONGER_THAN_SECONDS if has_fault else _STARTS_WITHIN_SECONDS
        )
        self._is_over = is_quiet and is_long_enough
        return None if self._is_over else "wait"
