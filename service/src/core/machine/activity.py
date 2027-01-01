"""Was tut die Maschine? Ein belegter Wert aus dem, was LinuxCNC über sich sagt (ADR-0025).

Reine Rechnung ohne Zugriff auf LinuxCNC, damit sie sich an aufgezeichneten Statusfolgen prüfen
lässt.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from core.state_machine import (
    PROBING_ACTIONS,
    Activity,
    MachineMode,
    MachinePowerState,
    ProgramOutcome,
    RunMode,
)

# So viele Takte muss alles stehen, bevor es als fertig oder als Pause gilt. Zwischen zwei
# Bewegungen und gleich nach einem Kommando steht sonst kurz alles still.
QUIET_TICKS = 3
# So weit fährt Z vor einem Werkzeugwechsel noch, nachdem die Schlange schon leer aussieht.
_COASTS_MM = 0.5


@dataclass(frozen=True)
class Observation:
    """Was LinuxCNC in einem Takt über sich sagt."""

    power: MachinePowerState
    mode: MachineMode
    interpreter: Literal["idle", "reading", "paused", "waiting"]
    executed: bool
    """Kein Befehl des Interpreters ist mehr in Ausführung."""
    task_paused: bool
    """LinuxCNC hält das Programm an, auch zwischen zwei Sätzen im Einzelsatz."""
    step_open: bool
    """Der letzte Einzelschritt ist noch nicht zu Ende. Es steht vielleicht trotzdem alles still,
    etwa in der Verweilzeit eines Bohrzyklus."""
    in_position: bool
    queued: int
    """Bewegungen, die LinuxCNC noch vor sich hat."""
    moving: bool
    """Mindestens eine Achse hat eine Geschwindigkeit. Beim Joggen der einzige Beleg."""
    homing: bool
    homed: tuple[bool, ...]
    teleop: bool
    """Handbetrieb in Achsen statt Gelenken. Nur dort gibt es den Jog mit Verfahrgrenzen."""
    tool_change: bool
    line: int
    """Zeile der laufenden Bewegung, 0 ohne."""
    clearing: bool = False
    """Z fährt vor einem Werkzeugwechsel nach oben."""

    @property
    def quiet(self) -> bool:
        """Melde, ob sich nichts bewegt und LinuxCNC auch nichts mehr vorhat."""
        return (
            self.interpreter == "idle"
            and self.executed
            and self.in_position
            and self.queued == 0
            and not (self.moving or self.homing or self.tool_change)
        )

    @property
    def held(self) -> bool:
        """Melde, ob ein Programm auf „Weiter“ wartet und sich vorher nichts bewegt."""
        if self.moving or self.step_open:
            return False
        if self.interpreter == "paused":
            return True
        # Im Einzelsatz steht die Achse auch, während sie auf die Spindeldrehzahl wartet. Sie
        # fährt dann gleich von selbst los, und LinuxCNC hat die Bewegung schon in der Schlange.
        return (
            self.task_paused
            and self.interpreter != "idle"
            and self.in_position
            and self.queued == 0
        )

    @property
    def all_homed(self) -> bool:
        """Melde, ob alle Gelenke referenziert sind."""
        return all(self.homed)

    @property
    def ready_for_the_operator(self) -> bool:
        """Melde, ob LinuxCNC im Handbetrieb ist, so wie jedes Kommando es vorfinden soll."""
        return self.mode == "manual" and (self.teleop or not self.all_homed)


def activity_of(
    observation: Observation,
    *,
    quiet_ticks: int,
    held_ticks: int,
    sequence: str | None,
    jogging: bool,
    setup: bool,
    program_active: bool,
    on_hold: bool = False,
) -> Activity:
    """Nenne die Tätigkeit. Die erste zutreffende Zeile aus ``zustandsmaschine.md`` gilt.

    ``quiet_ticks`` und ``held_ticks`` sagen, seit wie vielen Takten ``quiet`` und ``held`` gelten.
    ``setup``: Der Einrichtbetrieb ist eingeschaltet. ``on_hold``: Der Bediener hat die Fahrt zum
    Anfang des Programms angehalten.
    """
    if observation.power != "on":
        return "estop" if observation.power == "estop" else "off"
    if observation.tool_change:
        return "tool_change"
    # Zwischen zwei Achsgruppen steht kurz alles still. Fertig ist erst der ganze Ablauf.
    if observation.homing or sequence == "axis.home":
        return "homing"
    if sequence in PROBING_ACTIONS:
        return "probing"
    if jogging:
        return "jogging"
    if setup:
        return "setup"
    if program_active:
        # SAFETY: Right after a step nothing moves yet, but it is about to. That is no pause.
        paused = held_ticks >= QUIET_TICKS and sequence is None
        # Auf dem Weg dorthin steht vielleicht alles, ohne dass LinuxCNC etwas anzuhalten hatte.
        paused = paused or (on_hold and max(held_ticks, quiet_ticks) >= QUIET_TICKS)
        return "program_paused" if paused else "program"
    settled = quiet_ticks >= QUIET_TICKS and observation.ready_for_the_operator
    return "idle" if settled and sequence is None else "moving"


class ProgramRun:
    """Ein gestartetes Programm: letzte Zeile, gefahrener Weg und Grund für sein Ende."""

    def __init__(self, height_confirmed: bool = False, mode: RunMode = "normal") -> None:
        self.height_confirmed = height_confirmed
        """Vor dem Start hat der Bediener nachgesehen, ob der Fräser in seiner Höhe frei ist."""
        self.mode = mode
        self._is_underway = False
        """Vorher fährt die Steuerung erst dorthin, wo es beginnt."""
        self.line: int | None = None
        self.travelled_mm = 0.0
        self._position: tuple[float, ...] | None = None
        self._moved_line: int | None = None
        """Zeile der letzten Bewegung. Die eines Werkzeugwechsels ist keine."""
        self._changed_at_mm = float("-inf")
        """So weit war es beim letzten Werkzeugwechsel gefahren."""
        self._interrupted: Literal["aborted", "failed"] | None = None
        self._complete = False

    def observe(self, observation: Observation, position: Sequence[float]) -> None:
        """Merke dir Zeile und Weg, solange es sie gibt, und bemerke eine Maschine ohne Strom."""
        if observation.power != "on":
            self.interrupt("failed")
        if not self._is_underway:
            return
        if self._position is not None:
            self.travelled_mm += math.dist(position, self._position)
        self._position = tuple(position)
        if observation.line > 0:  # LinuxCNC vergisst sie beim Abbruch.
            self._follow_line(observation)

    def begins(self) -> None:
        """Jetzt liest LinuxCNC das Programm. Weg und Zeilen davor gehören nicht dazu."""
        self._is_underway = True

    def _follow_line(self, observation: Observation) -> None:
        """Bis nach einem Wechsel wieder etwas fährt, nennt LinuxCNC noch die Bewegung davor."""
        if observation.tool_change or observation.clearing:
            self._changed_at_mm, self.line = self.travelled_mm, observation.line
            return
        since = self.travelled_mm - self._changed_at_mm
        is_same = observation.line == self._moved_line
        if since == 0.0 or (is_same and since <= _COASTS_MM):
            return
        self.line = self._moved_line = observation.line

    def interrupt(self, why: Literal["aborted", "failed"]) -> None:
        """Halte fest, warum das Programm nicht regulär endet. Der erste Grund zählt."""
        if not self._complete:
            self._interrupted = self._interrupted or why

    def complete(self) -> None:
        """Es steht alles, und nichts steht mehr aus. Ab jetzt ändert sich das Ergebnis nicht."""
        self._complete = True

    @property
    def outcome(self) -> ProgramOutcome:
        """Nenne das Ergebnis, wenn es jetzt zu Ende ist."""
        return self._interrupted or "finished"
