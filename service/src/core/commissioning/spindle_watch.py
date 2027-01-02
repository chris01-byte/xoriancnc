"""Die Spindel läuft zur Probe, und jemand sagt, wie herum (ADR-0042)."""

from __future__ import annotations

from typing import Final

from config.profile import MachineProfile
from core.commissioning.items import Item
from core.commissioning.watch import NotAskedError, Step, View, Watch
from core.texts import seconds_text

_LOOKS_EVERY_SECONDS: Final = 0.1
"""Genauer weiß der Service nicht, wann etwas geschah."""
_LATE_AFTER_SECONDS: Final = 2.0
_LEFT: Final = "spindle.ccw"


class SpindleWatch(Watch):
    """Sie lief, „Drehzahl erreicht“ kam und ging, und jemand sagt, wie herum."""

    def __init__(self, item: Item, profile: MachineProfile, *, is_right_proven: bool) -> None:
        """``is_right_proven``: rechts herum läuft sie nachweislich richtig."""
        super().__init__(item)
        self.step: Step = "run"
        self._wanted = item.id.removeprefix("spindle.")
        self._is_right_proven = is_right_proven
        self._reports = profile.spindle.at_speed is not None
        self._coasts_s = profile.spindle.spinup_s or 0.0
        self._began_at: float | None = None
        self._ended_at = 0.0
        self._reached_after: float | None = None
        self._has_run = self._is_reached = False

    @property
    def tripped(self) -> bool | None:
        return self._is_reached if self._reports else None

    def see(self, view: View) -> None:
        was_reached, self._is_reached = self._is_reached, view.tripped.get("at-speed", False)
        if view.turns == self._wanted:
            if self._began_at is None:
                self._began_at, self._reached_after = view.now, None
                self._has_run = True
                self.hint = (
                    "„Drehzahl erreicht“ stand schon an, bevor die Spindel lief."
                    if was_reached
                    else None
                )
            if self._is_reached and self._reached_after is None and self.hint is None:
                # Ein schneller Umrichter meldet es noch vor dem nächsten Blick.
                self._reached_after = max(view.now - self._began_at, _LOOKS_EVERY_SECONDS)
            self._ended_at = view.now
            return
        self._began_at = None
        if not self._has_run:
            return
        if self._is_reached:
            if view.now - self._ended_at > self._coasts_s + _LATE_AFTER_SECONDS:
                self.hint = "„Drehzahl erreicht“ steht noch an, obwohl die Spindel aus ist."
            return  # Sonst läuft sie noch aus.
        if self._reports and self._reached_after is None:
            self._has_run = False
            self.hint = self.hint or (
                "„Drehzahl erreicht“ kam nicht. Meldet der Umrichter es an diesem Eingang, und "
                "erreicht die Spindel ihre Drehzahl?"
            )
            return
        self.step = "answer"

    def answer(self, answer: str, terminal: int | None = None) -> None:
        if answer not in {"right_way", "wrong_way", "did_not_turn"}:
            super().answer(answer, terminal)
        if self.step != "answer":
            raise NotAskedError("Die Spindel ist noch nicht gelaufen.")
        if answer == "right_way":
            after = self._reached_after
            reached = (
                "" if after is None else f" Drehzahl erreicht nach {seconds_text(after, digits=1)}."
            )
            self.has_shown(f"Richtig herum.{reached}")
            return
        self.step, self._has_run = "run", False
        if answer == "did_not_turn":
            self.hint = (
                "Die Steuerung hat sie eingeschaltet. Stimmen Freigabe und Sollwert am Umrichter?"
            )
        elif self.item.id == _LEFT and self._is_right_proven:
            # SAFETY: Whoever swaps the motor phases now makes her turn the wrong way with M3, and
            # the page would go on saying that this has been shown (B-420).
            self.hint = (
                "Rechts herum stimmt schon, also an den Motorkabeln nichts ändern. Hier stimmt nur "
                "der Befehl für links nicht: Hängt er an der Klemme aus dem Profil, und ist der "
                "Eingang am Umrichter auf „links herum“ eingestellt?"
            )
        else:
            self.hint = _TURN_IT_ROUND
            self.wrong[_LEFT] = ()  # Dreht jemand sie um, stimmt auch der Linkslauf nicht mehr.


_TURN_IT_ROUND: Final = (
    "Am einfachsten im Umrichter die Drehrichtung umkehren, das steht in seinem Handbuch. Wer "
    "stattdessen zwei Motorphasen tauscht: Zuerst den Umrichter vom Netz trennen und die "
    "Entladezeit aus seinem Handbuch abwarten. Vorher sind seine Klemmen lebensgefährlich."
)
"""SAFETY: The capacitors of an inverter stay charged for minutes after it has been switched off."""
