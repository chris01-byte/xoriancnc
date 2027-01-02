"""Lässt nur so viele Hinweise eines Programms durch, wie jemand lesen kann.

Ein Programm kann in einer Schleife ohne Bewegung Tausende Meldungen je Sekunde ausgeben. Jede ging
an alle Bediengeräte und ins Protokoll. Der Service antwortete nach 9 s und wuchs auf 900 MiB.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

_PER_SECOND: Final = 10.0
_AT_ONCE: Final = 30.0
_SUMMARY_SECONDS: Final = 1.0


class NoteLimit:
    """Zählt mit und sagt höchstens einmal je Sekunde, wie viele Hinweise wegfielen."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._credit = _AT_ONCE
        self._credited_at = clock()
        self._omitted = 0
        self._summary_at = float("-inf")

    def admit(self) -> bool:
        """Melde, ob ein Hinweis noch durchgeht."""
        now = self._clock()
        self._credit = min(_AT_ONCE, self._credit + (now - self._credited_at) * _PER_SECOND)
        self._credited_at = now
        if self._credit < 1.0:
            self._omitted += 1
            return False
        self._credit -= 1.0
        return True

    def omitted(self) -> int:
        """Nenne, wie viele seit der letzten Antwort weggefallen sind, oder 0."""
        now = self._clock()
        if not self._omitted or now < self._summary_at + _SUMMARY_SECONDS:
            return 0
        omitted, self._omitted, self._summary_at = self._omitted, 0, now
        return omitted
