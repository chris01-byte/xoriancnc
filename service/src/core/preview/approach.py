"""Womit ein Programm losfährt: mit einer Höhe, die es selbst wählt, oder mit der vom Start."""

from __future__ import annotations

from typing import Final

_SAME_HEIGHT_MM: Final = 0.001


class Approach:
    """Beobachtet die ersten Fahrten, bis feststeht, ob das Werkzeug dafür hoch genug steht.

    SAFETY: LinuxCNC starts from wherever the tool is. After a stop in the workpiece a program that
    begins with „G0 X0 Y0“ drags the cutter through the part (B-121). How high the workpiece is
    nobody knows, but the program tells how high it wants to be:

    - Its first own height is above the start. Then the tool stands too low.
    - It goes down from the start in a rapid. Then there is only air below, the start is fine.
    - It plunges from the start with a feed. Then the height of its next rapid sideways decides.
    """

    def __init__(self) -> None:
        self.low_start_line: int | None = None
        """Hier fährt es zur Seite, tiefer, als es selbst danach sein will."""
        self._line: int | None = None
        """Hier fährt es zuerst zur Seite, in der Höhe vom Start."""
        self._found_at_mm = 0.0
        self._has_plunged = False
        self._is_own_height = False
        self._is_settled = False

    def lift_for_change(self) -> None:
        """Vor ``M6`` fährt Z ganz nach oben. Das ist nicht die Höhe, die das Programm will."""
        self._is_own_height = False
        if self._line is None:
            self._is_settled = True  # Höher kann nichts mehr stehen.

    def follow(
        self, line: int, begins_mm: float, ends_mm: float, *, is_sideways: bool, is_rapid: bool
    ) -> None:
        """Verfolge eine Fahrt. Die Höhen sind die der wirklichen Spitze."""
        if self._is_settled:
            return
        if is_sideways and self._line is None:
            self._line, self._found_at_mm = line, begins_mm
        if self._has_plunged and self._is_own_height and is_sideways and is_rapid:
            self._settle(max(begins_mm, ends_mm))
            return
        if abs(ends_mm - begins_mm) <= _SAME_HEIGHT_MM:
            return
        self._is_own_height = True
        if self._has_plunged:
            return
        if self._line is None or is_rapid or ends_mm > self._found_at_mm:
            self._settle(ends_mm)
        else:
            self._has_plunged = True

    def _settle(self, wanted_mm: float) -> None:
        self._is_settled = True
        if self._line is not None and wanted_mm > self._found_at_mm + _SAME_HEIGHT_MM:
            self.low_start_line = self._line
