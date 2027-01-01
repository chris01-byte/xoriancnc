"""Woher die Null kommt, von der aus Z zählt: von der Stelle beim Start oder von jemandem davor?

Setzt das Programm sie mit ``G92 Z0`` selbst dorthin, wo die Spitze gerade steht, ist gleichgültig,
wie lang das Werkzeug ist. Danach muss nur jedes so weit vorstehen wie dieses. Hat sie jemand vor
dem Start gesetzt, weiß niemand, ob er eine Werkzeuglänge eingerechnet hat (ADR-0026).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Final


@dataclass(frozen=True, slots=True)
class Source:
    """Eine Höhe als Summe: so oft die vom Start, so oft eine Null, die jemand vorher gesetzt hat.

    Feste Abstände zählen nicht. Alle Nullpunkte von vorher gelten als auf dieselbe Art gesetzt.
    """

    start: int = 0
    earlier: int = 0
    excess_mm: float = 0.0
    """Um so viel stand die Spitze tiefer, als LinuxCNC rechnete."""
    tool: int = 0
    """Damit ist gemessen, wenn der Start darin vorkommt."""

    def __add__(self, other: Source) -> Source:
        return self._joined(other, 1)

    def __sub__(self, other: Source) -> Source:
        return self._joined(other, -1)

    def _joined(self, other: Source, sign: int) -> Source:
        return Source(
            self.start + sign * other.start,
            self.earlier + sign * other.earlier,
            self.excess_mm + sign * other.excess_mm,
            self.tool if self.start else other.tool,
        )


_FIXED: Final = Source()
_EARLIER: Final = Source(earlier=1)
_UNCLEAR: Final = Source(start=1, earlier=1)


class ZeroHeight:
    """Rechnet mit, was G92, G52 und G10 bewirken.

    SAFETY: „G10 L20 Z0“ after „G92 Z0“ changes nothing at all, because the shift already makes
    this place zero. When „G52 Z0“ takes the shift back, the zero point of somebody else holds
    again. A tool without G43 then went 50 mm too deep, and nobody asked.

    Jede Höhe ist eine Summe. Verschiebung und Nullpunkt zusammen sind die Null, die gilt.
    """

    def __init__(self) -> None:
        self._tip = Source(start=1)
        """Hier steht die Spitze wirklich."""
        self._shift = self._suspended = _FIXED
        self._origins: dict[int, Source] = {}

    def zero(self, system: int) -> Source:
        """Nenne, woher die Null in diesem Nullpunktsystem kommt."""
        return self._origins.get(system, _EARLIER) + self._shift

    @property
    def stands_as_at_start(self) -> bool:
        """Melde, ob es davon abhängt, wo die Maschine beim Start stand, wo die Spitze ist."""
        return self._tip.start != 0

    @property
    def is_placed_in_the_machine(self) -> bool:
        """Melde, ob das Programm Z selbst an eine feste Stelle der Maschine gefahren hat."""
        return not (self._tip.start or self._tip.earlier)

    # ---- Bewegungen --------------------------------------------------------------------------

    def placed_from_zero(self, system: int, excess_mm: float) -> None:
        """Das Programm hat Z auf eine Höhe gefahren, die von der Null aus zählt."""
        self._tip = self.zero(system) - Source(excess_mm=excess_mm)

    def placed_in_the_machine(self) -> None:
        """Z steht an einer festen Stelle der Maschine."""
        self._tip = _FIXED

    def tool_changed(self, longer_by_mm: float) -> None:
        """Ein anderes Werkzeug steckt, und Z hat sich nicht bewegt."""
        self._tip -= Source(excess_mm=longer_by_mm)

    def back_at_start(self, longer_by_mm: float) -> None:
        """Z steht wieder da, wo es beim Start stand. Dieses Werkzeug ist um so viel länger als das
        damals."""
        self._tip = Source(start=1, excess_mm=-longer_by_mm)

    # ---- Was das Programm setzt --------------------------------------------------------------

    def shift_to_here(self, system: int, excess_mm: float, tool: int) -> None:
        """``G92 Z…``: Hier hat die Spitze ab jetzt diese Höhe."""
        self._shift = self._here(excess_mm, tool) - self._origins.get(system, _EARLIER)
        self._suspended = self._shift

    def origin_to_here(self, system: int, excess_mm: float, tool: int) -> None:
        """``G10 L20 Z…``: dasselbe über den Nullpunkt, und was verschoben ist, bleibt es."""
        self._origins[system] = self._here(excess_mm, tool) - self._shift

    def set_origin(self, system: int | None) -> None:
        """``G10 L2 Z…``. ``None``: Welches System er setzt, ist berechnet."""
        if system is None:
            self._origins = dict.fromkeys(range(1, 10), _UNCLEAR)
        else:
            self._origins[system] = _FIXED

    def set_shift(self) -> None:
        """``G52 Z…`` oder ``G92.1``: Die Verschiebung ist nur noch eine Zahl."""
        self._shift = self._suspended = _FIXED

    def suspend_shift(self) -> None:
        """``G92.2``: Sie gilt nicht mehr, aber LinuxCNC hebt sie auf."""
        self._shift = _FIXED

    def restore_shift(self) -> None:
        """``G92.3``: Es gilt wieder, was LinuxCNC aufgehoben hat."""
        self._shift = self._suspended

    def _here(self, excess_mm: float, tool: int) -> Source:
        return replace(self._tip, excess_mm=self._tip.excess_mm + excess_mm, tool=tool)
