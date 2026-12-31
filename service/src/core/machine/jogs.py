"""Gehaltene Jogs und ihr Totmann (ADR-0025).

Ein Jog läuft nur, solange ihn die Oberfläche erneuert. Hält sie, der Browser, das Netz oder der
Service inne, hält der Maschinenprozess die Achse an.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass

from core.machine.activity import QUIET_TICKS
from core.machine.driver import Driver
from core.state_machine import AXES, AxisName, RejectionReason

# SAFETY: A held jog ends after this time unless it is renewed. The UI renews it every 0.15 s.
JOG_LEASE_SECONDS = 0.5

# SAFETY: First step of the stop ladder. To this comes the time the axis needs for braking.
_STOP_MARGIN_SECONDS = 0.15

_ROUNDING = 1e-6

# So lange darf eine Achse nach dem Drücken noch stehen. Danach heißt Stillstand: Der Jog ist aus.
_STARTS_WITHIN_SECONDS = 0.3


@dataclass
class _Jog:
    owner: str
    velocity_mm_s: float
    """Negativ geht es nach minus."""
    expires_at: float
    moves_by: float
    """Ab dann muss sich die Achse bewegen, sonst ist der Jog zu Ende."""
    stands_by: float | None = None
    """Bis dann muss die Achse stehen. ``None``, solange der Jog läuft."""
    quiet_ticks: int = 0


class HeldJogs:
    """Alle Jogs, die laufen oder noch bremsen."""

    def __init__(self, driver: Driver, on_deadman: Callable[[AxisName], None]) -> None:
        self._driver = driver
        self._on_deadman = on_deadman
        self._jogs: dict[AxisName, _Jog] = {}

    def __bool__(self) -> bool:
        return bool(self._jogs)

    @property
    def directions(self) -> dict[AxisName, int]:
        """Nenne, wohin die Achsen gerade joggen."""
        return {axis: 1 if jog.velocity_mm_s > 0 else -1 for axis, jog in self._jogs.items()}

    def start(
        self, owner: str, axis: AxisName, velocity_mm_s: float, sent_at: float
    ) -> RejectionReason | None:
        """Beginne einen Jog. Eine weitere Achse darf nur derselbe Absender dazunehmen."""
        running = self._jogs.get(axis)
        if running is not None and running.stands_by is None:
            return "busy"
        if any(jog.owner != owner for jog in self._jogs.values()):
            return "busy"
        # SAFETY: The deadline comes first, so the deadman covers whatever happens next.
        moves_by = self._driver.clock() + _STARTS_WITHIN_SECONDS
        expires_at = sent_at + JOG_LEASE_SECONDS
        jog = self._jogs[axis] = _Jog(owner, velocity_mm_s, expires_at, moves_by)
        linuxcnc = self._driver.linuxcnc
        try:
            self._driver.jog(linuxcnc.JOG_CONTINUOUS, False, AXES.index(axis), velocity_mm_s)
        except linuxcnc.error:
            # SAFETY: LinuxCNC may have got the command nevertheless (B-12).
            self._end(axis, jog)
            raise
        return None

    def renew(self, owner: str, axis: AxisName, sent_at: float) -> RejectionReason | None:
        """Verlängere die Frist.

        SAFETY: A renewal never starts a motion. Once the deadman has stopped an axis, the operator
        has to press again.
        """
        jog = self._jogs.get(axis)
        if jog is None or jog.stands_by is not None or jog.owner != owner:
            return "jog_ended"
        jog.expires_at = max(jog.expires_at, sent_at + JOG_LEASE_SECONDS)
        return None

    def stop(self, *, axis: AxisName | None = None, owner: str | None = None) -> None:
        """Halte den Jog einer Achse an, gleich wem er gehört, oder alle eines Absenders."""
        for name, jog in tuple(self._jogs.items()):
            if jog.stands_by is None and (name == axis or jog.owner == owner):
                self._end(name, jog)

    def end_faster_than(self, limit_mm_min: float) -> None:
        """Halte alle an, die schneller sind."""
        for axis, jog in self._jogs.items():
            if jog.stands_by is None and abs(jog.velocity_mm_s) * 60.0 > limit_mm_min + _ROUNDING:
                self._end(axis, jog)

    def watch(self) -> AxisName | None:
        """Prüfe Fristen und Stillstand. Nenne eine Achse, die trotz Stopp weiterfährt."""
        now = self._driver.clock()
        for axis, jog in tuple(self._jogs.items()):
            if not self._driver.powered:
                # LinuxCNC hat ihn abgebrochen, und nach dem Einschalten beginnt nichts von selbst.
                del self._jogs[axis]
            elif jog.stands_by is None:
                if now >= jog.expires_at:
                    # SAFETY: The deadman. Whoever held this jog is silent.
                    self._on_deadman(axis)
                    self._end(axis, jog)
                elif now >= jog.moves_by and self._driver.stands(AXES.index(axis)):
                    # Am Ende des Verfahrwegs, bei 0 % Vorschub oder nachdem die Freigabekette
                    # gebremst hat. Danach darf die Achse nicht von selbst wieder anlaufen.
                    self._end(axis, jog)
            elif self._driver.stands(AXES.index(axis)):
                jog.quiet_ticks += 1
                if jog.quiet_ticks >= QUIET_TICKS:
                    del self._jogs[axis]
            elif now > jog.stands_by:
                return axis
            else:
                jog.quiet_ticks = 0
        return None

    def forget(self) -> None:
        """Vergiss alle Jogs. Der Aufrufer hält die Maschine selbst an."""
        self._jogs.clear()

    def _end(self, axis: AxisName, jog: _Jog) -> None:
        joint = AXES.index(axis)
        # SAFETY: First the deadline for standing still, then the command. If it fails or has no
        # effect, watch() notices and everything is aborted.
        braking = self._driver.braking_seconds(joint)
        jog.stands_by = self._driver.clock() + braking + _STOP_MARGIN_SECONDS
        with suppress(self._driver.linuxcnc.error):
            self._driver.send("jog", self._driver.linuxcnc.JOG_STOP, False, joint)
