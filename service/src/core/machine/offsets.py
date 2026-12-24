"""Was zwischen Programm und Achsen liegt: Nullpunkt, Drehung, G92 und Werkzeuglänge.

LinuxCNC führt das doppelt. Der Status nennt, was gilt. Der Interpreter rechnet jede neue Zeile mit
seinem eigenen Stand, und der eilt der Bewegung weit voraus. Nach einem Abbruch können beide
auseinanderliegen (ADR-0025).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from core.state_machine import COORDINATE_SYSTEMS

# So viel darf durch Rundung verloren gehen.
_SAME_MM = 1e-4
# So zählt LinuxCNC aktive G-Codes, in Zehnteln.
_INCHES = 200
_SYSTEM_CODES = (540, 550, 560, 570, 580, 590, 591, 592, 593)

Vector = tuple[float, float, float]


@dataclass(frozen=True)
class Offsets:
    """Die Versätze, mit denen die Achsen gerade fahren, so wie der Status sie nennt."""

    system: int
    origin: Vector
    rotation_deg: float
    g92: Vector
    tool: Vector

    @classmethod
    def of(cls, stat: Any) -> Offsets:
        """Lies sie aus dem Status."""
        return cls(
            # 0 gibt es nur, bevor der Interpreter bereit ist.
            max(1, stat.g5x_index),
            _vector(stat.g5x_offset),
            float(stat.rotation_xy),
            _vector(stat.g92_offset),
            _vector(stat.tool_offset),
        )

    def lines_to_restore(self, stat: Any) -> list[str]:
        """Nenne die Zeilen, nach denen auch der Interpreter mit diesen Versätzen rechnet."""
        length = "G43.1 " + " ".join(f"{a}{v:.9f}" for a, v in zip("XYZ", self.tool, strict=True))
        system = COORDINATE_SYSTEMS[self.system - 1].upper()
        lines = [
            # Ein System, mit dem er schon rechnet, übergeht der Interpreter. G10 L2 ohne Werte
            # lässt es ihn trotzdem neu setzen. G40 muss davor gelten.
            f"G40 {system} G10 L2 P{self.system}",
            f"G21 {length if any(self.tool) else 'G49'}",
            # Ohne M48 blieben die Overrides nach einem abgebrochenen Programm mit M49 wirkungslos.
            f"{'G92.3' if any(self.g92) else 'G92.2'} M48",
        ]
        if _INCHES in stat.gcodes:
            lines.append("G20")
        return lines

    def restored(self, stat: Any) -> bool:
        """Melde, ob System und Werkzeuglänge wieder gelten, für den Status wie den Interpreter.

        Der Nullpunkt selbst kann ein neuer sein: Eine vorausgelesene Zeile mit ``G10`` hat ihn
        schon gespeichert. Dann nennt ihn jetzt auch der Status.
        """
        now = Offsets.of(stat)
        return (
            now.system == self.system
            and _is_close(now.tool, self.tool)
            and not interpreter_uses_another_system(stat)
        )

    def same_as(self, other: Offsets) -> bool:
        """Melde, ob ein Programm mit beiden gleich führe."""
        return (
            self.system == other.system
            and _is_close((self.rotation_deg,), (other.rotation_deg,))
            and _is_close(self.origin, other.origin)
            and _is_close(self.g92, other.g92)
            and _is_close(self.tool, other.tool)
        )


def interpreter_uses_another_system(stat: Any) -> bool:
    """Melde, ob der Interpreter ein anderes Nullpunktsystem nennt als der Status.

    Nur im Stillstand. Solange ein Programm läuft, liest er zu Recht voraus.
    """
    systems = [code for code in stat.gcodes[1:] if code in _SYSTEM_CODES]
    return bool(systems) and systems[0] != _SYSTEM_CODES[max(1, stat.g5x_index) - 1]


def _is_close(some: Sequence[float], others: Sequence[float]) -> bool:
    return all(abs(a - b) <= _SAME_MM for a, b in zip(some, others, strict=True))


def _vector(values: Sequence[float]) -> Vector:
    return float(values[0]), float(values[1]), float(values[2])
