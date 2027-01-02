#!/usr/bin/env python3
"""Nachgebildete Mesa-Karte als HAL-Komponente, zum Beispiel ``hm2_7i95.0``.

Das Modell bietet die Pins an, die der Treiber hostmot2 von LinuxCNC 2.9.4 laut
Quelltext und Handbuch (hostmot2(9), sserial(9), hm2_eth(9)) für die Klemmen der
Karte anlegt. In einem erzeugten HAL ersetzt es nur die Treiberzeilen::

    loadusr -Wn hm2_7i95.0 python3 <Pfad>/card_model.py 7i95 <Verdrahtung>.json

Ein falscher Pinname fällt damit beim Laden auf, eine falsche Verdrahtung oder
eine vergessene Einstellung im Verhalten. An einer echten Karte wurde das Modell
nicht geprüft. Vereinfacht ist unter anderem: Die Firmware zählt nach einem
Watchdog weiter, obwohl die Achse steht. Das Modell hält dann beides an.

Die zweite Komponente ``card-model`` ist die Außenwelt der Karte:

* ``input-NN``: Strom am Eingang, falls dort kein Schalter verdrahtet ist
* ``broken-NN``: Drahtbruch, der Eingang ist dauerhaft stromlos
* ``bite-watchdog`` und ``lose-packets``: Störungen der Karte und des Netzwerks
* ``cut-terminals``: An den Klemmen der 7i76E fehlen die 24 V. Ihre Eingänge bleiben stehen, wie sie
  waren, und nach 23 Takten gibt der Treiber die Leitung zu ihnen auf (sserial.c)
* ``axis-N``: wirkliche Lage der Achse in mm
* ``push-N``: So weit hat jemand die Achse von Hand geschoben, in mm. Die Steuerung merkt es nicht
"""

from __future__ import annotations

import json
import math
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

CYCLE_SECONDS = 0.001
AXES = 3

# Damit startet der Treiber, solange niemand etwas anderes setzt (stepgen.c, hostmot2(9)).
# 163830 ns sind 0x3FFF Takte bei 100 MHz.
DRIVER_DEFAULTS: Mapping[str, float] = {
    "position-scale": 1.0,
    "maxvel": 0.0,
    "maxaccel": 1.0,
    "steplen": 163830,
    "stepspace": 163830,
    "dirsetup": 163830,
    "dirhold": 163830,
    "timeout_ns": 5_000_000,
}


@dataclass(frozen=True)
class Card:
    """Klemmen einer Karte, wie sie der Treiber in HAL benennt."""

    component: str
    inputs: int
    step_channels: int
    input_pin: str
    outputs: Mapping[str, str]
    """Je Ausgang sein Pin und der, der ihn umkehrt."""
    analog: Mapping[str, tuple[str, str]]
    """Pins und Parameter des Analogausgangs: ``Name: (Typ, Richtung)``."""
    link_state: str | None = None
    """Zustand der seriellen Leitung zu den Klemmen."""


CARDS: Mapping[str, Card] = {
    "7i95": Card(
        component="hm2_7i95.0",
        inputs=24,
        step_channels=6,
        input_pin="inmux.00.input-{:02d}",
        outputs={f"ssr.00.out-{n:02d}": f"ssr.00.invert-{n:02d}" for n in range(6)},
        analog={},
    ),
    "7i76e": Card(
        component="hm2_7i76e.0",
        inputs=32,
        step_channels=5,
        input_pin="7i76.0.0.input-{:02d}",
        outputs={
            f"7i76.0.0.{name}": f"7i76.0.0.{name}-invert"
            for name in (*(f"output-{n:02d}" for n in range(16)), "spinena", "spindir")
        },
        analog={
            "7i76.0.0.spinout": ("float", "in"),
            "7i76.0.0.spinout-maxlim": ("float", "parameter"),
            "7i76.0.0.spinout-minlim": ("float", "parameter"),
            "7i76.0.0.spinout-scalemax": ("float", "parameter"),
        },
        link_state="sserial.port-0.port_state",
    ),
    # Belegung aus der Tabelle in pncconf: vier Halbleiterrelais, zwei schnelle Ausgänge.
    "7i96s": Card(
        component="hm2_7i96s.0",
        inputs=11,
        step_channels=5,
        input_pin="inm.00.input-{:02d}",
        outputs={
            f"{kind}.00.out-{n:02d}": f"{kind}.00.invert-{n:02d}"
            for n, kind in enumerate(("ssr", "ssr", "ssr", "ssr", "outm", "outm"))
        },
        analog={
            "pwmgen.00.value": ("float", "in"),
            "pwmgen.00.enable": ("bit", "in"),
            "pwmgen.00.offset-mode": ("bit", "in"),
            "pwmgen.00.scale": ("float", "parameter"),
            "pwmgen.00.output-type": ("s32", "parameter"),
        },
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


def input_level(
    switch: Switch | None, axis_position: Sequence[float], *, current: bool, broken: bool
) -> bool:
    """Bestimme den Pegel eines Eingangs: Schalter oder ``current``, bei Drahtbruch nie Strom."""
    if broken:
        return False
    return current if switch is None else switch.conducts(axis_position[switch.axis])


@dataclass(frozen=True)
class Limits:
    """Grenzen eines Schrittgenerators in mm; Beschleunigung null heißt unbegrenzt."""

    velocity: float
    acceleration: float


def step_limits(parameters: Mapping[str, float]) -> Limits:
    """Bilde die Grenzen wie der Treiber: Die Pulszeiten gelten immer, ``maxvel`` zusätzlich."""
    pulse = max(parameters["steplen"] + parameters["stepspace"], 1.0)
    physical = 1e9 / pulse / max(abs(parameters["position-scale"]), 1e-9)
    chosen = parameters["maxvel"]
    return Limits(
        velocity=min(physical, chosen) if chosen > 0.0 else physical,
        acceleration=parameters["maxaccel"],
    )


def approach_velocity(
    error: float, target_velocity: float, limits: Limits, elapsed: float
) -> float:
    """Wähle die Geschwindigkeit, die einem Sollwert folgt und vor ihm rechtzeitig bremst.

    ``error`` ist der Abstand zum Sollwert, ``target_velocity`` dessen eigene
    Geschwindigkeit. Ohne Beschleunigungsgrenze springt die Achse wie beim Treiber.
    """
    direct = error / elapsed
    if limits.acceleration <= 0.0:
        return direct
    braking = math.sqrt(2.0 * limits.acceleration * abs(error))
    return target_velocity + max(-braking, min(braking, direct))


def limit_velocity(wanted: float, velocity: float, limits: Limits, elapsed: float) -> float:
    """Begrenze einen Wunsch auf das, was der Kanal im nächsten Takt erreichen kann."""
    if limits.acceleration > 0.0:
        change = limits.acceleration * elapsed
        wanted = max(velocity - change, min(velocity + change, wanted))
    return max(-limits.velocity, min(limits.velocity, wanted))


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
    for output, inverted in card.outputs.items():
        pins[output] = pins[inverted] = ("bit", "in")
    if card.link_state is not None:
        pins[card.link_state] = ("u32", "out")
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
    return pins | dict(card.analog)


class StepGenerator:
    """Ein Schrittkanal: folgt je nach ``control-type`` einer Lage oder einer Geschwindigkeit."""

    INPUTS = (
        "enable",
        "control-type",
        "position-cmd",
        "position-fb",
        "velocity-cmd",
        "position-scale",
        "maxvel",
        "maxaccel",
        "steplen",
        "stepspace",
    )

    def __init__(self) -> None:
        self.velocity = 0.0
        self._last_target: float | None = None

    def advance(self, pins: Mapping[str, float], elapsed: float) -> float:
        """Rechne ``elapsed`` Sekunden weiter und liefere den gefahrenen Weg in mm."""
        target = pins["position-cmd"]
        last_target, self._last_target = self._last_target, target
        if not pins["enable"]:
            self.velocity = 0.0
            return 0.0
        limits = step_limits(pins)
        if pins["control-type"]:
            wanted = pins["velocity-cmd"]
        else:
            target_velocity = 0.0 if last_target is None else (target - last_target) / elapsed
            error = target - pins["position-fb"]
            wanted = approach_velocity(error, target_velocity, limits, elapsed)
        self.velocity = limit_velocity(wanted, self.velocity, limits, elapsed)
        return self.velocity * elapsed


class SerialLink:
    """Die Leitung zu den Klemmen der 7i76E, so weit wie der Zustandsautomat des Treibers."""

    IDLE, STARTING, RUNNING, GIVEN_UP = 0, 2, 3, 10

    def __init__(self) -> None:
        self.state = self.IDLE
        self._faults = 0

    def advance(self, *, is_cut: bool) -> bool:
        """Rechne einen Takt weiter und melde, ob die Eingänge in ihm frisch sind."""
        if self.state in {self.IDLE, self.STARTING}:
            self.state += 2 if self.state == self.IDLE else 1
        elif self.state == self.RUNNING:
            # Je gescheiterter Übertragung zehn dazu und in jedem Takt eins weg, bis 200.
            self._faults = max(0, self._faults + (10 if is_cut else 0) - 1)
            if self._faults > 200:
                self.state = self.GIVEN_UP
        return self.state == self.RUNNING and not is_cut


@dataclass(frozen=True)
class Wiring:
    """Was an der Karte hängt, gleich was das Profil davon weiß."""

    start_mm: Sequence[float]
    switches: Mapping[int, Switch]
    steps_per_mm: Sequence[float] | None = None
    """So viele Schritte braucht jede Achse wirklich, negativ, wenn ihr Motor andersherum läuft.
    Ohne Angabe so viele, wie im Profil stehen."""

    @classmethod
    def read(cls, path: Path) -> Wiring:
        """Lies die Datei dazu."""
        document = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            start_mm=[float(value) for value in document["start_mm"]],
            switches={int(n): Switch(**values) for n, values in document["switches"].items()},
            steps_per_mm=document.get("steps_per_mm"),
        )

    def really_moved(self, axis: int, moved_mm: float, position_scale: float) -> float:
        """Nenne den wirklichen Weg zu dem, den die Steuerung gefahren zu sein glaubt."""
        if self.steps_per_mm is None:
            return moved_mm
        return moved_mm * position_scale / self.steps_per_mm[axis]


def main() -> None:
    """Verbinde das Modell mit HAL und rechne, bis ``unload`` es beendet."""
    import hal  # gehört zu LinuxCNC, Tabellen und Schalter oben bleiben ohne es prüfbar

    card = CARDS[sys.argv[1]]
    wiring = Wiring.read(Path(sys.argv[2]))
    axis_position = list(wiring.start_mm)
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
    for name in ("bite-watchdog", "lose-packets", "cut-terminals"):
        world.newpin(name, hal.HAL_BIT, hal.HAL_IN)
    for axis in range(AXES):
        world.newpin(f"axis-{axis}", hal.HAL_FLOAT, hal.HAL_OUT)
        world.newpin(f"push-{axis}", hal.HAL_FLOAT, hal.HAL_IN)
    world.ready()

    board = hal.component(card.component)
    for name, (kind, direction) in pin_table(card).items():
        if direction == "parameter":
            board.newparam(name, types[kind], hal.HAL_RW)
            board[name] = DRIVER_DEFAULTS.get(name.rsplit(".", 1)[-1], 0)
        else:
            board.newpin(name, types[kind], directions[direction])
    board.ready()

    link = SerialLink() if card.link_state is not None else None
    generators = [StepGenerator() for _ in range(card.step_channels)]
    pushed = [0.0] * AXES
    previous = time.monotonic()
    while True:
        time.sleep(CYCLE_SECONDS)
        now = time.monotonic()
        elapsed, previous = now - previous, now
        for axis, before in enumerate(pushed):
            pushed[axis] = world[f"push-{axis}"]
            axis_position[axis] += pushed[axis] - before
            world[f"axis-{axis}"] = axis_position[axis]
        if world["bite-watchdog"]:
            board["watchdog.has_bit"] = True
        if world["lose-packets"]:
            board["packet-error-exceeded"] = True
        # Beides beendet den Datenverkehr, und der Watchdog der Karte trennt alle Ausgänge: Die
        # Achsen stehen, und alle Pins behalten ihren letzten Wert.
        if board["watchdog.has_bit"] or board["packet-error-exceeded"]:
            continue
        for channel, generator in enumerate(generators):
            prefix = f"stepgen.{channel:02d}."
            pins = {name: board[prefix + name] for name in generator.INPUTS}
            moved = generator.advance(pins, elapsed)
            board[prefix + "position-fb"] += moved
            board[prefix + "velocity-fb"] = generator.velocity
            if channel < AXES:
                axis_position[channel] += wiring.really_moved(
                    channel, moved, pins["position-scale"]
                )
        if link is not None:
            is_fresh = link.advance(is_cut=world["cut-terminals"])
            board[card.link_state] = link.state
            if not is_fresh:
                continue
        for number in range(card.inputs):
            level = input_level(
                wiring.switches.get(number),
                axis_position,
                current=world[f"input-{number:02d}"],
                broken=world[f"broken-{number:02d}"],
            )
            name = card.input_pin.format(number)
            board[name], board[f"{name}-not"] = level, not level


if __name__ == "__main__":
    main()
