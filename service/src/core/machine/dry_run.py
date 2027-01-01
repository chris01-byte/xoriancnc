"""Der Probelauf im Maschinenprozess: Z sperren, zusehen und wieder freigeben (ADR-0032)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Final, Protocol

from core.machine import readings
from core.machine.driver import Driver, OperationError, Steps
from core.machine.offsets import Offsets, Vector
from core.machine.tool_change import ToolChanger

# SAFETY: Farther than this she never moves while she is held, not even by rounding. If she does,
# for one because of HAL lines of one's own, the lock does not hold.
_HOLDS_WITHIN_MM: Final = 0.05
_LOCK_TIMEOUT_SECONDS: Final = 0.5
# iocontrol sieht alle 10 ms nach. Gemessen waren es höchstens 0,1 s.
_TAKEN_WITHIN_SECONDS: Final = 1.0

UP: Final = "G53 G0 Z0"
"""Z ganz nach oben. Dort liegt Maschinennull (ADR-0027)."""


class ZHolder(Protocol):
    """Anschluss an die Z-Sperre im Echtzeitteil, siehe ``core.machine.pins``."""

    def hold_z(self, active: bool) -> None: ...

    @property
    def z_is_held(self) -> bool: ...

    @property
    def z_place_mm(self) -> float: ...


class DryRun:
    """Hält Z fest und weiß, was dabei wirklich stimmt: wo sie steht und was in ihr steckt.

    ``enter`` gibt LinuxCNC eine Zeile G-Code.
    """

    def __init__(
        self,
        driver: Driver,
        holder: ZHolder,
        changer: ToolChanger,
        enter: Callable[[str], Steps],
    ) -> None:
        self._driver = driver
        self._holder = holder
        self._changer = changer
        self._enter = enter
        self.is_on = False
        """Von der Bitte um die Sperre bis zu der, sie zu lösen."""
        self._has_locked = False
        """Die Sperre hielt schon."""
        self.tool: int | None = None
        """Dieses Werkzeug steckt wirklich, bis auch LinuxCNC wieder damit rechnet. ``None``: Was
        LinuxCNC nennt, stimmt."""
        self._offset_before: Vector | None = None
        """Und mit dieser Korrektur rechnete es vorher."""
        self._place_mm = self._machine_mm = 0.0
        """Dort steht Z, so wie es der Antrieb zählt, und in Maschinenkoordinaten."""
        self._passing: tuple[int, float] | None = None
        """Dieses Werkzeug ist bestätigt, und bis dahin muss LinuxCNC das nehmen."""

    @property
    def is_held(self) -> bool:
        """Melde, ob der Echtzeitteil Z gerade festhält."""
        return self._holder.z_is_held

    @property
    def is_open(self) -> bool:
        """Melde, ob noch jemand aufräumen muss."""
        return self.is_on or self.is_held

    def document(self) -> dict[str, object] | None:
        """Liefere ``z_lock`` aus ``common.schema.json``."""
        if not self.is_held:
            return None
        return {
            "machine_mm": self._machine_mm + self._holder.z_place_mm - self._place_mm,
            "program_tool": readings.tool_in_spindle(self._driver.stat),
        }

    def begin(self) -> Steps:
        """Sperre Z. Sie steht schon ganz oben."""
        stat = self._driver.stat
        self.tool, self._offset_before = readings.tool_in_spindle(stat), Offsets.of(stat).tool
        self._place_mm = self._holder.z_place_mm
        self._machine_mm = readings.commanded_position(stat)[2]
        self.is_on = True
        self._holder.hold_z(True)
        yield from self._driver.wait_for(
            lambda: self.is_held, _LOCK_TIMEOUT_SECONDS, "Die Z-Sperre hält nicht."
        )
        self._has_locked = True

    def take_offset(self) -> Vector | None:
        """Nenne die Korrektur von vorher, und zwar nur einmal.

        SAFETY: She counts again when the run is over. After that the operator may have measured a
        new length. Said once more after homing, the old one would put the tip into the part
        (B-389).
        """
        offset, self._offset_before = self._offset_before, None
        return offset

    def end(self) -> Steps:
        """Hole die gedachte Achse nach oben und gib Z frei.

        SAFETY: This only asks. Whether nothing can jump or start any more is decided by the
        realtime part (``core.machine.z_lock``), and nobody goes on before it has let go.

        Der Regler für den Eilgang zählt dabei nicht: Es fährt nichts, und auf null gestellt käme
        die gedachte Achse nie an.
        """
        yield from self._enter("M50 P0")
        yield from self._enter(UP)
        yield from self._driver.until_settled()
        yield from self._enter("M50 P1")
        self.let_go()
        yield from self._driver.wait_for(
            lambda: not self.is_held, _LOCK_TIMEOUT_SECONDS, "Die Z-Sperre löst sich nicht."
        )

    def let_go(self) -> None:
        """Verlange die Sperre nicht mehr.

        Ohne Strom genügt das: LinuxCNC übernimmt dann die wirkliche Lage, und sie löst sich.
        """
        if self._passing is not None:
            self._changer.confirm_tool(False)
            self._passing = None
        self.is_on = self._has_locked = False
        self._holder.hold_z(False)

    def find_fault(self) -> str | None:
        """Nenne, was nicht so ist, wie es im Probelauf sein muss, und zwar nur einmal: Sonst
        begänne das Anhalten in jedem Takt von vorn.

        SAFETY: The program goes to full depth. If the axis followed it, she would do so right now.
        """
        if not self._has_locked:
            return None
        fault = None
        if not self.is_held:
            fault = "Die Z-Sperre des Probelaufs ist weg."
        elif abs(self._holder.z_place_mm - self._place_mm) > _HOLDS_WITHIN_MM:
            fault = "Z bewegt sich, obwohl der Probelauf es festhält."
        self._has_locked = fault is None
        return fault

    def pass_tool_change(self) -> int | None:
        """Bestätige, was LinuxCNC verlangt. Zurück kommt das Werkzeug, je Anforderung einmal.

        SAFETY: Only while Z is held and the spindle with it. Nobody puts the tool in.
        """
        changer, passing = self._changer, self._passing
        tool, now = changer.requested_tool, self._driver.clock()
        if passing is None:
            if tool is None or not self.is_held:
                return None
            self._passing = tool, now + _TAKEN_WITHIN_SECONDS
            changer.confirm_tool(True)
            return tool
        wanted, until = passing
        # Genommen ist es, sobald LinuxCNC dieses nicht mehr verlangt. Zweimal nacheinander dasselbe
        # verlangt es nie. Und erst im nächsten Takt zählt eine neue Flanke.
        if tool == wanted and now <= until:
            return None
        self._passing = None
        changer.confirm_tool(False)
        if tool == wanted:
            raise OperationError("LinuxCNC nimmt die Bestätigung des Werkzeugs nicht an.")
        return None
