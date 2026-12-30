"""Womit ein Programm losfährt: mit einer Höhe, die es selbst wählt, oder mit der vom Start."""

from __future__ import annotations

from collections.abc import Callable
from typing import Final, Literal

_SAME_HEIGHT_MM: Final = 0.001


class Approach:
    """Beobachtet die ersten Fahrten, bis feststeht, ob das Werkzeug dafür hoch genug steht.

    SAFETY: LinuxCNC starts from wherever the tool is. After a stop in the workpiece a program that
    begins with „G0 X0 Y0“ drags the cutter through the part (B-121). How high the workpiece is
    nobody knows, but the program tells how high it wants to be:

    - Its first own height is above the start. Then the tool stands too low.
    - It goes down in a rapid, and from there it plunges or goes on sideways in a rapid. So there
      was only air, and the start is fine. If it cuts at that very height it came down beside the
      part, and that says nothing about the way there.
    - It cuts from where it stands. Then the height decides in which it goes on sideways, but only
      after it has lifted: In a groove it goes back in a rapid as well.

    A height that is counted from the start itself, with G91 or after „G92 Z0“, tells nothing.
    Whoever stands ``on_top``, where Z cannot go any higher, is not asked: There is no better start.

    After a stop none of that counts. The cutter is probably still in the workpiece, and how high
    that one is only its own program knew. The next one may be for a lower part in another vice.
    So only a program that takes Z to the very top first is no question then. The same holds after
    a program that ended as it should, but worked from another zero in Z: It knew how high its own
    part is, and not the one in the other vice (B-130).
    """

    def __init__(self, *, on_top: bool = False) -> None:
        self.low_start_line: int | None = None
        """Hier fährt es zur Seite, tiefer, als es selbst danach sein will."""
        self.low_start_line_after_a_stop: int | None = None
        """Hier verlässt es die Stelle vom Start, ohne Z vorher ganz nach oben zu fahren."""
        self.leaves_at_zero_mm: float | None = None
        """So hoch liegt dabei sein Nullpunkt in Z, in Maschinenkoordinaten."""
        self.last_zero_mm: float | None = None
        """So hoch lag er bei seiner letzten Fahrt."""
        self._was_on_top = on_top
        self._line: int | None = None
        """Hier fährt es zuerst zur Seite, in der Höhe vom Start."""
        self._found_at_mm = 0.0
        self._chooses_first = on_top
        """Bevor es zur Seite fährt, wählt es selbst eine Höhe, oder höher geht es nicht."""
        self._phase: Literal["start", "air", "cut", "lifted", "changed", "settled"] = "start"

    def lift_for_change(self) -> None:
        """Vor ``M6`` fährt Z ganz nach oben. Das ist nicht die Höhe, die das Programm will."""
        self._was_on_top = True
        if self._line is None:
            self._chooses_first = True  # Höher kann nichts mehr stehen.
        if self._phase in {"cut", "lifted"}:
            self._phase = "changed"

    def follow(
        self,
        line: int,
        begins_mm: float,
        ends_mm: float,
        *,
        is_sideways: bool,
        is_rapid: bool,
        ends_on_top: bool,
        zero_mm: float,
        is_own_height: Callable[[], bool],
    ) -> None:
        """Verfolge eine Fahrt. Die Höhen sind die der wirklichen Spitze.

        ``is_own_height`` sagt, ob das Programm bestimmt, wie hoch sie endet, und nicht der Start.
        Das zu fragen kostet Zeit. Bei einer Million Bewegungen geschieht es nur, wo es zählt.
        """
        self.last_zero_mm = zero_mm
        if not self._was_on_top and self.low_start_line_after_a_stop is None:
            if is_sideways or ends_mm < begins_mm - _SAME_HEIGHT_MM:
                self.low_start_line_after_a_stop, self.leaves_at_zero_mm = line, zero_mm
            self._was_on_top = ends_on_top
        if self._chooses_first:
            return
        if self._line is None:
            if not is_sideways:
                self._chooses_first = is_own_height()
                return
            self._line, self._found_at_mm = line, begins_mm
        if self._phase == "settled":
            return
        if self._phase in {"start", "changed"} and not is_own_height():
            return
        self._judge(ends_mm - begins_mm, ends_mm, is_sideways=is_sideways, is_rapid=is_rapid)

    def _judge(self, rises_mm: float, ends_mm: float, *, is_sideways: bool, is_rapid: bool) -> None:
        falls, rises = rises_mm < -_SAME_HEIGHT_MM, rises_mm > _SAME_HEIGHT_MM
        if self._phase == "start":
            if self._is_above_start(ends_mm):
                self._settle(ends_mm)
            else:
                self._phase = "air" if is_rapid else "cut"
        elif self._phase == "air":
            if rises and ends_mm - rises_mm > self._found_at_mm - _SAME_HEIGHT_MM:
                self._settle(ends_mm)  # Hinab ging es gar nicht.
            elif rises or (falls and not is_rapid) or (is_sideways and is_rapid and not falls):
                self._phase = "settled"
            elif is_sideways and not falls:
                self._phase = "cut"
        else:
            if self._phase == "changed" or rises:
                self._phase = "lifted"
            elif falls:
                self._phase = "cut"
            goes_on = is_sideways and (is_rapid or self._is_above_start(ends_mm))
            if self._phase == "lifted" and goes_on:
                self._settle(ends_mm)

    def _is_above_start(self, height_mm: float) -> bool:
        return height_mm > self._found_at_mm + _SAME_HEIGHT_MM

    def _settle(self, wanted_mm: float) -> None:
        self._phase = "settled"
        if self._is_above_start(wanted_mm):
            self.low_start_line = self._line
