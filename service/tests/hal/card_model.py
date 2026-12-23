#!/usr/bin/env python3
"""Nachgebildete Mesa-Karte als HAL-Komponente, zum Beispiel ``hm2_7i95.0``.

Das Modell bietet die Pins an, die der Treiber hostmot2 von LinuxCNC 2.9.4 laut
Quelltext und Handbuch (hostmot2(9), sserial(9), hm2_eth(9)) für die Klemmen der
Karte anlegt. In einem erzeugten HAL ersetzt es nur die Treiberzeilen::

    loadusr -Wn hm2_7i95.0 python3 <Pfad>/card_model.py 7i95 <Verdrahtung>.json

Ein falscher Pinname fällt damit beim Laden auf, eine falsche Verdrahtung im
Verhalten. An einer echten Karte wurde das Modell nicht geprüft.

Die zweite Komponente ``card-model`` ist die Außenwelt der Karte:

* ``input-NN``: Strom am Eingang, falls dort kein Schalter verdrahtet ist
* ``broken-NN``: Drahtbruch, der Eingang ist dauerhaft stromlos
* ``bite-watchdog`` und ``lose-packets``: Störungen der Karte und des Netzwerks
* ``axis-N``: wirkliche Lage der Achse in mm
"""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

CYCLE_SECONDS = 0.001
AXES = 3


@dataclass(frozen=True)
class Card:
    """Klemmen einer Karte, wie sie der Treiber in HAL benennt."""

    component: str
    inputs: int
    outputs: int
    step_channels: int
    input_pin: str
    output_pin: str
    analog_spindle: bool


CARDS: Mapping[str, Card] = {
    "7i95": Card(
        component="hm2_7i95.0",
        inputs=24,
        outputs=6,
        step_channels=6,
        input_pin="inmux.00.input-{:02d}",
        output_pin="ssr.00.out-{:02d}",
        analog_spindle=False,
    ),
    "7i76e": Card(
        component="hm2_7i76e.0",
        inputs=32,
        outputs=16,
        step_channels=5,
        input_pin="7i76.0.0.input-{:02d}",
        output_pin="7i76.0.0.output-{:02d}",
        analog_spindle=True,
    ),
}


@dataclass(frozen=True)
class Switch:
    """Schalter an einer Achse, betätigt ab ``position`` in Richtung ``direction``."""

    axis: int
    position: float
    direction: int
    normally_closed: bool

    def conducts(self, axis_position: float) -> bool:
        """Melde, ob Strom fließt: Ein Öffner trennt, sobald er betätigt ist."""
        actuated = (axis_position - self.position) * self.direction >= 0.0
        return actuated != self.normally_closed


def pin_table(card: Card) -> dict[str, tuple[str, str]]:
    """Liefere alle nachgebildeten Pins als ``Name: (Typ, Richtung)`` aus Sicht der Karte."""
    pins: dict[str, tuple[str, str]] = {
        "watchdog.has_bit": ("bit", "io"),
        "watchdog.timeout_ns": ("u32", "parameter"),
        "packet-error": ("bit", "out"),
        "packet-error-level": ("s32", "out"),
        "packet-error-exceeded": ("bit", "out"),
        "dpll.01.timer-us": ("float", "in"),
        "stepgen.timer-number": ("s32", "parameter"),
    }
    for number in range(card.inputs):
        name = card.input_pin.format(number)
        pins[name] = pins[f"{name}-not"] = ("bit", "out")
    for number in range(card.outputs):
        pins[card.output_pin.format(number)] = ("bit", "in")
    for channel in range(card.step_channels):
        prefix = f"stepgen.{channel:02d}"
        pins |= {f"{prefix}.{name}": ("float", "in") for name in ("position-cmd", "velocity-cmd")}
        pins |= {f"{prefix}.{name}": ("float", "out") for name in ("position-fb", "velocity-fb")}
        pins |= {f"{prefix}.{name}": ("bit", "in") for name in ("enable", "control-type")}
        pins |= {
            f"{prefix}.{name}": ("float", "parameter")
            for name in ("position-scale", "maxvel", "maxaccel")
        }
        pins |= {
            f"{prefix}.{name}": ("u32", "parameter")
            for name in ("steplen", "stepspace", "dirsetup", "dirhold", "step_type")
        }
    if card.analog_spindle:
        pins["7i76.0.0.spinout"] = ("float", "in")
        pins["7i76.0.0.spinena"] = pins["7i76.0.0.spindir"] = ("bit", "in")
        pins |= {
            f"7i76.0.0.spinout-{name}": ("float", "parameter")
            for name in ("maxlim", "minlim", "scalemax")
        }
    return pins


def fastest_travel_mm_s(steplen_ns: int, stepspace_ns: int, steps_per_mm: float) -> float:
    """Berechne, wie schnell die Achse mit diesen Pulszeiten höchstens fahren kann."""
    if steps_per_mm == 0.0:
        return 0.0
    return 1e9 / max(steplen_ns + stepspace_ns, 1) / abs(steps_per_mm)


def read_wiring(path: Path) -> tuple[list[float], dict[int, Switch]]:
    """Lies Anfangslage der Achsen (``start_mm``) und Schalter (``switches``)."""
    document = json.loads(path.read_text(encoding="utf-8"))
    switches = {int(number): Switch(**values) for number, values in document["switches"].items()}
    return [float(value) for value in document["start_mm"]], switches


def main() -> None:
    """Verbinde das Modell mit HAL und rechne, bis ``unload`` es beendet."""
    import hal  # gehört zu LinuxCNC, Tabellen und Schalter oben bleiben ohne es prüfbar

    card = CARDS[sys.argv[1]]
    axis_position, switches = read_wiring(Path(sys.argv[2]))
    types = {
        "bit": hal.HAL_BIT,
        "float": hal.HAL_FLOAT,
        "u32": hal.HAL_U32,
        "s32": hal.HAL_S32,
    }
    directions = {"in": hal.HAL_IN, "out": hal.HAL_OUT, "io": hal.HAL_IO}

    world = hal.component("card-model")
    for number in range(card.inputs):
        world.newpin(f"input-{number:02d}", hal.HAL_BIT, hal.HAL_IN)
        world.newpin(f"broken-{number:02d}", hal.HAL_BIT, hal.HAL_IN)
    for name in ("bite-watchdog", "lose-packets"):
        world.newpin(name, hal.HAL_BIT, hal.HAL_IN)
    for axis in range(AXES):
        world.newpin(f"axis-{axis}", hal.HAL_FLOAT, hal.HAL_OUT)
    world.ready()

    board = hal.component(card.component)
    for name, (kind, direction) in pin_table(card).items():
        if direction == "parameter":
            board.newparam(name, types[kind], hal.HAL_RW)
        else:
            board.newpin(name, types[kind], directions[direction])
    board.ready()

    previous = time.monotonic()
    while True:
        now = time.monotonic()
        elapsed, previous = now - previous, now
        if world["bite-watchdog"]:
            board["watchdog.has_bit"] = True
        board["packet-error-exceeded"] = world["lose-packets"]
        for channel in range(card.step_channels):
            moved = _step(board, f"stepgen.{channel:02d}", elapsed)
            if channel < AXES:
                axis_position[channel] += moved
                world[f"axis-{channel}"] = axis_position[channel]
        for number in range(card.inputs):
            switch = switches.get(number)
            level = (
                switch.conducts(axis_position[switch.axis])
                if switch is not None
                else world[f"input-{number:02d}"]
            )
            level = level and not world[f"broken-{number:02d}"]
            name = card.input_pin.format(number)
            board[name], board[f"{name}-not"] = level, not level
        time.sleep(CYCLE_SECONDS)


def _step(board: object, prefix: str, elapsed: float) -> float:
    """Führe einen Schrittgenerator nach und liefere den gefahrenen Weg in mm."""
    pins: dict[str, float] = board  # type: ignore[assignment]
    # Ein ausgelöster Watchdog trennt alle Ausgänge der Karte, auch die Schritte.
    if not pins[f"{prefix}.enable"] or pins["watchdog.has_bit"]:
        pins[f"{prefix}.velocity-fb"] = 0.0
        return 0.0
    limit = elapsed * fastest_travel_mm_s(
        int(pins[f"{prefix}.steplen"]),
        int(pins[f"{prefix}.stepspace"]),
        pins[f"{prefix}.position-scale"],
    )
    if pins[f"{prefix}.control-type"]:
        wanted = pins[f"{prefix}.velocity-cmd"] * elapsed
    else:
        wanted = pins[f"{prefix}.position-cmd"] - pins[f"{prefix}.position-fb"]
    moved = max(-limit, min(limit, wanted))
    pins[f"{prefix}.position-fb"] += moved
    pins[f"{prefix}.velocity-fb"] = moved / elapsed if elapsed > 0.0 else 0.0
    return moved


if __name__ == "__main__":
    main()
