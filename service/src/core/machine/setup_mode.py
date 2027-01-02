"""Einrichtbetrieb: eine Achse, ein Schritt, auch ohne Referenz (ADR-0041)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Final

from core.machine.driver import Driver, OperationError, Steps
from core.state_machine import AXES, AxisName, RejectionReason

# SAFETY: Without a reference the axis knows no end of her travel. Somebody has forgotten it.
UNUSED_AFTER_SECONDS: Final = 300.0
# SAFETY: Nobody knows yet whether she goes the right way. So slowly somebody can watch and press.
FASTEST_MM_PER_SECOND: Final = 2.0
_TOLERANCE_MM: Final = 0.001


class SetupMode:
    """Weiß, ob er eingeschaltet ist, wem er gehört und wie weit die Achsen darin gefahren sind."""

    def __init__(self, driver: Driver, fastest_mm_s: Sequence[float]) -> None:
        """``fastest_mm_s`` nennt die höchste Geschwindigkeit jeder Achse."""
        self._driver = driver
        self._fastest_mm_s = tuple(fastest_mm_s)
        self._owner: str | None = None
        self._enters: str | None = None
        """Für dieses Gerät geht er gerade an."""
        self._used_at = 0.0
        self._moving: AxisName | None = None
        self._began_at: tuple[float, ...] = ()

    @property
    def is_on(self) -> bool:
        """Melde, ob er eingeschaltet ist."""
        return self._owner is not None

    @property
    def is_forgotten(self) -> bool:
        """Melde, ob ihn schon lange niemand mehr benutzt."""
        return self.is_on and self._driver.clock() - self._used_at > UNUSED_AFTER_SECONDS

    def slowly(self, joint: int) -> float:
        """Nenne, wie schnell dieses Gelenk ohne Referenz fährt, in mm/s.

        SAFETY: In joint mode LinuxCNC takes any speed. Faster than the step generator can, the
        axis falls behind, and the machine goes off with a following error.
        """
        return min(FASTEST_MM_PER_SECOND, self._fastest_mm_s[joint])

    def begin(self, owner: str) -> Steps:
        """Wechsle in den Gelenkbetrieb. Erst dann fährt eine Achse auch ohne Referenz."""
        self._enters = owner
        yield from into_joint_mode(self._driver)
        if self._enters is None:
            # SAFETY: The device is gone already. He would be on with nobody in front of it.
            raise OperationError("Der Einrichtbetrieb wurde beendet, bevor er an war.")
        self._owner, self._enters, self._moving = owner, None, None
        self._used_at = self._driver.clock()
        self._began_at = self._places()

    def end(self) -> None:
        """Ab jetzt fährt niemand mehr darin. Zurück in den Achsbetrieb geht es von selbst."""
        self._owner = self._enters = self._moving = None

    def obstacle_to(self, owner: str | None) -> tuple[RejectionReason, str] | None:
        """Nenne, warum dieser Absender jetzt keine Achse fahren darf."""
        if not self.is_on or owner == self._owner:
            return None
        # SAFETY: Only whoever has it in front of him sees what the axis does.
        return "busy", "Ein anderes Gerät ist gerade im Einrichtbetrieb."

    def leaves(self, owner: str | None) -> bool:
        """Melde, ob ihn dieser Absender beendet, auch wenn er noch gar nicht an ist. Ohne Angabe
        ist jeder gemeint."""
        mine = self._owner or self._enters
        return mine is not None and owner in (None, mine)

    def step(
        self, axis: AxisName, direction: str, distance_mm: float, begun: Callable[[], None]
    ) -> Steps:
        """Fahre genau einen Schritt. ``begun`` kommt, sobald LinuxCNC ihn angenommen hat."""
        driver, joint = self._driver, AXES.index(axis)
        sign = 1.0 if direction == "plus" else -1.0
        # Die verlangte Lage, nicht die gemessene: Ein Schritt des Motors kann größer sein.
        target = driver.stat.joint_position[joint] + sign * distance_mm
        self._used_at, self._moving = driver.clock(), axis
        driver.jog(
            driver.linuxcnc.JOG_INCREMENT, True, joint, sign * self.slowly(joint), distance_mm
        )
        begun()
        yield from driver.until_settled()
        self._moving = None
        if abs(driver.stat.joint_position[joint] - target) > _TOLERANCE_MM:
            raise OperationError(f"Der Schritt der Achse {axis.upper()} wurde nicht ausgeführt.")

    def document(self) -> dict[str, object] | None:
        """Liefere den Teil des Status, der dazu gehört."""
        if not self.is_on:
            return None
        moved = (
            round(now - before, 3)
            for now, before in zip(self._places(), self._began_at, strict=True)
        )
        return {"moving": self._moving, "moved_mm": dict(zip(AXES, moved, strict=True))}

    def _places(self) -> tuple[float, ...]:
        """Nenne die verlangte Lage jeder Achse.

        Die gemessene schwingt an einer Karte noch ein paar Mikrometer nach. Das sähe aus, als führe
        die Achse wieder zurück. Bleibt sie wirklich hinterher, schaltet LinuxCNC die Maschine ab.
        """
        return tuple(self._driver.stat.joint_position[: len(AXES)])


def into_joint_mode(driver: Driver) -> Steps:
    """Lass LinuxCNC Gelenke statt Achsen führen. Ohne Referenz geht nur das."""
    yield from driver.switch_mode("manual")
    if driver.now.teleop:
        driver.send("teleop_enable", 0)
        yield from driver.wait_for(
            lambda: not driver.now.teleop, 1.0, "LinuxCNC wechselt nicht in den Gelenkbetrieb."
        )
