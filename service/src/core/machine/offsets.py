"""Was zwischen Programm und Achsen liegt: Nullpunkt, Drehung, G92, Werkzeuglänge, modale G-Codes.

LinuxCNC führt das doppelt. Der Status nennt, was gilt. Der Interpreter rechnet jede neue Zeile mit
seinem eigenen Stand, und der eilt der Bewegung weit voraus. Nach einem Abbruch können beide
auseinanderliegen (ADR-0025).

Auch die Vorschau beginnt mit diesen Zeilen, und der Service sichert danach die Nullpunkte.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from core.machine.readings import g_code_name
from core.state_machine import COORDINATE_SYSTEMS, PROGRAM_START_CODES
from core.texts import code_number

# So viel darf durch Rundung verloren gehen.
_SAME_MM = 1e-4
# Hier nennt LinuxCNC seine aktiven G-Codes. Ganz vorn steht keiner, sondern die Zeilennummer.
_SYSTEM_AT = 8
# Ebene, Einheit, Maßangabe, Vorschubart, Rückzug, Bahnsteuerung, Kreismitte, Durchmesser.
_MODES_AT = (3, 5, 6, 7, 10, 11, 14, 15)

_TOLERANCE = " G64 P"

Vector = tuple[float, float, float]
_NONE: Vector = (0.0, 0.0, 0.0)


@dataclass(frozen=True)
class Offsets:
    """Die Versätze, mit denen die Achsen gerade fahren, so wie der Status sie nennt."""

    system: int = 1
    """So zählt LinuxCNC: 1 ist G54, 9 ist G59.3."""
    origin: Vector = _NONE
    rotation_deg: float = 0.0
    g92: Vector = _NONE
    tool: Vector = _NONE

    @property
    def wcs(self) -> str:
        """Nenne das Nullpunktsystem so wie im Vertrag."""
        return COORDINATE_SYSTEMS[self.system - 1]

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

    @property
    def zero_point(self) -> Vector:
        """Nenne den Nullpunkt des Werkstücks in der Maschine, ohne Werkzeuglänge."""
        x, y, z = _turned(self.g92, self.rotation_deg)
        return x + self.origin[0], y + self.origin[1], z + self.origin[2]

    def axes_together(self, axis: int) -> frozenset[int]:
        """Nenne die Achsen, von denen eine Stelle in dieser abhängt. Gedreht hängt X auch an Y."""
        return frozenset({0, 1} if self.rotation_deg and axis < 2 else {axis})

    def work_position(self, machine: Sequence[float]) -> Vector:
        """Rechne eine Maschinenposition in Werkstückkoordinaten um, so wie LinuxCNC selbst."""
        x, y, z = (
            place - tool - origin
            for place, tool, origin in zip(machine, self.tool, self.origin, strict=True)
        )
        x, y, z = _turned((x, y, z), -self.rotation_deg)
        return x - self.g92[0], y - self.g92[1], z - self.g92[2]

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``machine-process.schema.json``."""
        return {
            "wcs": self.wcs,
            "origin": _by_axis(self.origin),
            "rotation_deg": self.rotation_deg,
            "g92": _by_axis(self.g92),
            "tool": _by_axis(self.tool),
        }

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> Offsets:
        """Lies, was :meth:`as_document` geliefert hat."""
        origin, g92, tool = (
            _vector([document[name][axis] for axis in "xyz"]) for name in ("origin", "g92", "tool")
        )
        system = COORDINATE_SYSTEMS.index(document["wcs"]) + 1
        return cls(system, origin, float(document["rotation_deg"]), g92, tool)

    def lines_to_restore(self, modes: str) -> list[str]:
        """Nenne die Zeilen, nach denen auch der Interpreter so rechnet.

        Jeder Wert steht ausdrücklich da. Was er sich selbst gemerkt hat, kann aus einer Zeile
        stammen, die das Programm nie erreicht hat.
        """
        lines = [
            # Mit Fräserradiuskorrektur nimmt er keine andere Ebene an.
            "G40",
            # Ohne M48 blieben die Overrides nach einem abgebrochenen Programm mit M49 wirkungslos.
            f"{PROGRAM_START_CODES} M48",
            f"{self.wcs.upper()} G10 L2 P{self.system} {_words(self.origin)} "
            f"R{self.rotation_deg:.9f}",
            f"G43.1 {_words(self.tool)}" if any(self.tool) else "G49",
            f"G52 {_words(self.g92)}" if any(self.g92) else "G92.2",
        ]
        if modes != PROGRAM_START_CODES:
            # SAFETY: „G64“ without P would let LinuxCNC cut every corner as far as it likes. The
            # tolerance comes first, while G21 counts.
            codes, is_named, tolerance = modes.partition(_TOLERANCE)
            lines += [f"G64 P{tolerance}", codes] if is_named else [modes]
        return lines

    def restored(self, stat: Any, modes: str) -> bool:
        """Melde, ob alles wieder gilt, für den Status wie für den Interpreter."""
        return (
            self.same_as(Offsets.of(stat))
            and not interpreter_uses_another_system(stat)
            and _g_codes(modes_of(stat)) <= _g_codes(modes)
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


def modes_of(stat: Any) -> str:
    """Nenne die modalen G-Codes, mit denen der Interpreter die nächste Zeile liest.

    Gilt eine Bahntoleranz, steht sie ganz hinten, in mm.
    """
    codes = [
        g_code_name(code) for code in (stat.gcodes[index] for index in _MODES_AT) if code != -1
    ]
    tolerance, straightens = stat.settings[3:5]
    if "G64" not in codes or tolerance <= 0:
        return " ".join(codes)
    # LinuxCNC nennt sie in der Einheit, die gerade gilt.
    millimetres = 25.4 if "G20" in codes else 1.0
    p, q = (code_number(value * millimetres) for value in (tolerance, straightens))
    others = " ".join(code for code in codes if code != "G64")
    return f"{others}{_TOLERANCE}{p} Q{q}"


def _g_codes(modes: str) -> set[str]:
    return {word for word in modes.split() if word.startswith("G")}


def interpreter_uses_another_system(stat: Any) -> bool:
    """Melde, ob der Interpreter ein anderes Nullpunktsystem nennt als der Status.

    Nur im Stillstand. Solange ein Programm läuft, liest er zu Recht voraus.
    """
    wanted = COORDINATE_SYSTEMS[max(1, stat.g5x_index) - 1].upper()
    return g_code_name(stat.gcodes[_SYSTEM_AT]) != wanted


def _turned(values: Vector, degrees: float) -> Vector:
    angle, (x, y, z) = math.radians(degrees), values
    cosine, sine = math.cos(angle), math.sin(angle)
    return x * cosine - y * sine, x * sine + y * cosine, z


def _words(values: Vector) -> str:
    return " ".join(f"{axis}{value:.9f}" for axis, value in zip("XYZ", values, strict=True))


def _by_axis(values: Vector) -> dict[str, float]:
    return dict(zip("xyz", values, strict=True))


def _is_close(some: Sequence[float], others: Sequence[float]) -> bool:
    return all(abs(a - b) <= _SAME_MM for a, b in zip(some, others, strict=True))


def _vector(values: Sequence[float]) -> Vector:
    return float(values[0]), float(values[1]), float(values[2])
