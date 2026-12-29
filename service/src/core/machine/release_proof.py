"""Beweis, dass die Freigabekette freigibt und wieder abschaltet (ADR-0024, ADR-0029)."""

from __future__ import annotations

from collections.abc import Callable, Generator, Iterator
from typing import Protocol

from core.machine.release_chain import BRAKE_AFTER_SECONDS, Timing


class UnprovenChainError(Exception):
    """Die Kette tut nicht, was sie muss. Mit ihr darf sich nichts bewegen."""


class _Chain(Protocol):
    def beat(self) -> None: ...

    def arm(self, active: bool) -> None: ...

    @property
    def heartbeat_seen(self) -> bool: ...

    @property
    def braking(self) -> bool: ...

    @property
    def released(self) -> bool: ...


class ReleaseProof:
    """Prüft die Kette Takt für Takt. Dabei ist die Maschine aus, und es bewegt sich nichts.

    Geprüft wird an den Pins von LinuxCNC selbst, damit auch eigene HAL-Zeilen die Kette nicht
    unbemerkt überbrücken. Danach ist sie immer entschärft, auch wenn sie durchfällt.

    SAFETY: It gives the heartbeats itself and withholds them. While it is running, nobody else may
    give one, or the second half would prove nothing.
    """

    def __init__(
        self,
        chain: _Chain,
        timing: Timing,
        clock: Callable[[], float],
        obstacle: Callable[[], str | None],
    ) -> None:
        self._chain = chain
        self._timing = timing
        self._clock = clock
        self._obstacle = obstacle
        """Nennt, was gerade an den Antrieben die Freigabe verhindert."""

    def complete(self) -> Generator[None, None, bool]:
        """Beweise, dass sie freigibt, ohne Lebenszeichen bremst, abschaltet und aus bleibt.

        ``False`` heißt: Eine Störung kam dazwischen, bewiesen ist nichts.

        SAFETY: A drive that reports a fault takes the release away as well. Then nobody can tell
        whether the missing heartbeat would have done it, so the whole proof counts for nothing.
        """
        steps = self._steps()
        while True:
            if self._obstacle() is not None:
                steps.close()
                return False
            try:
                next(steps)
            except StopIteration:
                return True
            except UnprovenChainError:
                if self._obstacle() is not None:
                    return False
                raise
            yield

    def _steps(self) -> Generator[None, None, None]:
        chain = self._chain
        try:
            yield from self._begin()
            yield from self._expect(
                lambda: chain.released and not chain.braking, 0.5, "gibt nicht frei", beating=True
            )
            # SAFETY: From here on without a heartbeat. Both stages have to act on their own.
            yield from self._expect(
                lambda: chain.braking, BRAKE_AFTER_SECONDS + 0.15, "bremst nicht ohne Lebenszeichen"
            )
            yield from self._expect(
                lambda: not chain.released,
                self._timing.release_ends_after + 0.15,
                "schaltet nicht ab ohne Lebenszeichen",
            )
            for _ in range(3):
                chain.beat()
                yield
            if chain.released:
                raise UnprovenChainError("Die Freigabekette schaltet sich selbst wieder ein.")
        finally:
            chain.arm(False)

    def holds_back(self) -> Iterator[None]:
        """Beweise nur, dass sie bei einer Störung von Karte oder Antrieben nicht freigibt.

        Das ist der Normalfall nach dem Einschalten des Rechners: Der Not-Aus ist noch gedrückt, und
        die Antriebe haben keinen Strom. Der Rest folgt vor dem ersten Einschalten der Maschine.
        """
        chain = self._chain
        try:
            yield from self._begin()
            ends_at = self._clock() + 0.1
            while self._clock() < ends_at:
                chain.beat()
                yield
                if chain.released:
                    raise UnprovenChainError("Die Freigabekette gibt trotz einer Störung frei.")
        finally:
            chain.arm(False)

    def _begin(self) -> Iterator[None]:
        """Schärfe sie, sobald das Lebenszeichen ankommt. Vorher darf sie nicht freigeben."""
        chain = self._chain
        chain.arm(False)
        yield from self._expect(
            lambda: chain.heartbeat_seen, 0.5, "empfängt kein Lebenszeichen", beating=True
        )
        yield from self._expect(
            lambda: not chain.released, 0.1, "gibt frei, ohne scharf zu sein", beating=True
        )
        chain.arm(True)

    def _expect(
        self, condition: Callable[[], bool], seconds: float, fault: str, *, beating: bool = False
    ) -> Iterator[None]:
        deadline = self._clock() + seconds
        while not condition():
            if self._clock() > deadline:
                raise UnprovenChainError(f"Die Freigabekette {fault}.")
            if beating:
                self._chain.beat()
            yield
