"""Merkt, wenn die Ereignisschleife des Service gestanden hat.

Steht sie, etwa weil der Rechner überlastet ist, liest niemand die Verbindungen. Was in der Zeit
ankommt, sieht danach aus wie gerade eben geschickt. Ein Jog-Schritt führe dann Sekunden, nachdem
der Bediener gedrückt hat.
"""

from __future__ import annotations

import time
from collections.abc import Callable

# Der Service meldet sich mindestens alle 0,1 s. Ab hier hat seine Schleife gestanden.
_STALL_SECONDS = 0.2
# So lange danach arbeitet sie ab, was sich angestaut hat.
_CATCHING_UP_SECONDS = 0.1


class LoopLag:
    """Schätzt für jedes Kommando, wann es frühestens angekommen ist."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self.restart()

    def restart(self) -> None:
        """Beginne neu. Vor dem Start des Servers konnte noch nichts ankommen."""
        self._running_at = self._clock()
        self._stalled_from = self._stalled_until = float("-inf")

    def running(self) -> None:
        """Vermerke, dass die Schleife läuft."""
        now = self._clock()
        if now - self._running_at > _STALL_SECONDS:
            self._stalled_from, self._stalled_until = self._running_at, now
        self._running_at = now

    def arrived_at(self) -> float:
        """Nenne die früheste Zeit, zu der ein jetzt gelesenes Kommando angekommen sein kann."""
        self.running()
        catching_up = self._running_at - self._stalled_until < _CATCHING_UP_SECONDS
        return self._stalled_from if catching_up else self._running_at
