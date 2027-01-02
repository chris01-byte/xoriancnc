#!/usr/bin/env python3
"""Nachgebildeter Taster als HAL-Komponente ``probe-model``.

Das Modell kennt die Lage der Spindelnase in Maschinenkoordinaten und meldet
Kontakt, sobald die Tastkugel oder die Werkzeugspitze einen Körper berührt. Damit
lassen sich Antastzyklen am echten LinuxCNC gegen eine bekannte Geometrie prüfen::

    loadusr -Wn probe-model python3 <Pfad>/probe_model.py
    net x-position => probe-model.x
    net probe-contact probe-model.contact => motion.probe-input

Alle Körper reichen unbegrenzt nach unten. Reibung, Nachgeben und Prellen eines
echten Tasters bildet das Modell nicht nach.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Protocol

CYCLE_SECONDS = 0.0005
TOLERANCE_MM = 1e-9


class Body(Protocol):
    """Senkrechter Körper mit ebener Oberseite."""

    top: float

    def gap(self, x: float, y: float) -> float:
        """Liefere den waagerechten Abstand zum Material, darüber und darin null."""


@dataclass(frozen=True)
class Block:
    """Achsparalleler Quader mit vier Außenkanten."""

    x_min: float
    x_max: float
    y_min: float
    y_max: float
    top: float

    def gap(self, x: float, y: float) -> float:
        """Liefere den waagerechten Abstand zur nächsten Kante oder Ecke."""
        return math.hypot(
            max(self.x_min - x, 0.0, x - self.x_max), max(self.y_min - y, 0.0, y - self.y_max)
        )


@dataclass(frozen=True)
class BoredPlate:
    """Quadratische Platte mit einer mittigen Bohrung."""

    center_x: float
    center_y: float
    half_width: float
    bore_radius: float
    top: float

    def gap(self, x: float, y: float) -> float:
        """Liefere in der Bohrung den Abstand zur Wand, außen den zur Platte."""
        dx, dy = x - self.center_x, y - self.center_y
        outside = math.hypot(
            max(abs(dx) - self.half_width, 0.0), max(abs(dy) - self.half_width, 0.0)
        )
        return max(self.bore_radius - math.hypot(dx, dy), outside)


@dataclass(frozen=True)
class Toolsetter:
    """Fester Messtaster mit runder Auflage."""

    center_x: float
    center_y: float
    radius: float
    top: float

    def gap(self, x: float, y: float) -> float:
        """Liefere den waagerechten Abstand zum Rand der Auflage."""
        return max(math.hypot(x - self.center_x, y - self.center_y) - self.radius, 0.0)


WORKPIECE = Block(x_min=100.0, x_max=160.0, y_min=80.0, y_max=120.0, top=-100.0)
PLATE = BoredPlate(center_x=250.0, center_y=200.0, half_width=40.0, bore_radius=20.0, top=-100.0)
TOOLSETTER = Toolsetter(center_x=350.0, center_y=250.0, radius=10.0, top=-110.0)
BODIES: tuple[Body, ...] = (WORKPIECE, PLATE, TOOLSETTER)


def touches(x: float, y: float, tip_z: float, tip_radius: float) -> bool:
    """Prüfe eine Kugel mit tiefstem Punkt ``tip_z``; Radius null ist eine Werkzeugspitze."""
    center_z = tip_z + tip_radius
    return any(
        math.hypot(body.gap(x, y), max(center_z - body.top, 0.0)) <= tip_radius + TOLERANCE_MM
        for body in BODIES
    )


def main() -> None:
    """Verbinde das Modell mit HAL und rechne, bis ``unload`` es beendet."""
    import hal  # gehört zu LinuxCNC, die Geometrie oben bleibt ohne es prüfbar

    component = hal.component("probe-model")
    for name in ("x", "y", "z", "tool-length", "tip-radius"):
        component.newpin(name, hal.HAL_FLOAT, hal.HAL_IN)
    component.newpin("contact", hal.HAL_BIT, hal.HAL_OUT)
    component.ready()
    while True:
        tip_z = component["z"] - component["tool-length"]
        component["contact"] = touches(
            component["x"], component["y"], tip_z, component["tip-radius"]
        )
        time.sleep(CYCLE_SECONDS)


if __name__ == "__main__":
    main()
