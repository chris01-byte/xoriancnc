"""Beobachter am HAL: Was tun Achsen und Ausgänge wirklich, gleich was die Steuerung meldet?

Er läuft als eigener Prozess. Beim Aufräumen beendet LinuxCNC jeden HAL-Teilnehmer, im selben
Prozess träfe das den Test. Die Zeitstempel stammen aus ``CLOCK_MONOTONIC`` und lassen sich
deshalb mit ``time.monotonic()`` im Test vergleichen.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

INTERVAL_SECONDS = 0.004
_ONE_MOMENT_SECONDS = 0.002
_MOVED_MM = 2e-4
_STANDS_FOR_SECONDS = 0.1

POSITIONS = ("joint.0.motor-pos-fb", "joint.1.motor-pos-fb", "joint.2.motor-pos-fb")
AXES_ON = "joint.0.amp-enable-out"
RELEASE = "motion.enable"
BRAKE = "motion.feed-inhibit"
SPINDLE_COMMAND = "spindle.0.on"
SPINDLE_OUTPUT = "xorian-spindle.and"
TOOL_CHANGE = "iocontrol.0.tool-change"
COOLANT = "iocontrol.0.coolant-flood"
REAL_Z = "xorian-z-to-linuxcnc.in0"
"""Wo Z wirklich steht. Im Probelauf meldet ``joint.2.motor-pos-fb`` LinuxCNC etwas anderes."""
Z_LOCK = "xorian-z-lock.or"
_PINS = (
    *POSITIONS,
    AXES_ON,
    RELEASE,
    BRAKE,
    SPINDLE_COMMAND,
    SPINDLE_OUTPUT,
    TOOL_CHANGE,
    COOLANT,
    REAL_Z,
    Z_LOCK,
)


@dataclass(frozen=True)
class Sample:
    """Ein Augenblick: Zeit und Wert jedes beobachteten Pins."""

    time: float
    pins: Mapping[str, float]

    @property
    def x(self) -> float:
        return self.pins[POSITIONS[0]]

    def moved_since(self, earlier: Sample) -> dict[str, float]:
        """Nenne jede Achse, die sich zwischen zwei Augenblicken bewegt hat, mit ihrem Weg."""
        ways = {pin: self.pins[pin] - earlier.pins[pin] for pin in POSITIONS}
        return {pin: way for pin, way in ways.items() if abs(way) > _MOVED_MM}


@dataclass(frozen=True)
class Stop:
    """Wie eine Bewegung nach einem Ereignis endete."""

    seconds: float
    distance_mm: float
    last: Sample
    unloaded: bool
    """LinuxCNC hat den Echtzeitteil entladen, bevor die Achse nachweislich stand."""


class Observer:
    """Zeichnet die Pins auf, von ``start`` bis zum Ende von LinuxCNC oder ``stop``."""

    def __init__(self, file: Path) -> None:
        self._file = file
        self._process: subprocess.Popen[bytes] | None = None

    def __enter__(self) -> Observer:
        with self._file.open("wb") as output:
            self._process = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve())], stdout=output
            )
        self.wait_for(lambda _sample: True, "Beobachter läuft")
        return self

    def __exit__(self, *_: object) -> None:
        if self._process is not None:
            # Nicht mit SIGKILL: Das träfe ihn vielleicht mit der Sperre des ganzen HAL in der Hand.
            self._process.terminate()
            try:
                self._process.wait(5.0)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()

    def samples(self) -> list[Sample]:
        """Lies alle bisher vollständig geschriebenen Augenblicke."""
        lines = self._file.read_bytes().split(b"\n")[:-1]
        return [
            Sample(values[0], dict(zip(_PINS, values[1:], strict=True)))
            for values in map(json.loads, lines)
        ]

    def wait_for(self, condition, what: str, seconds: float = 20.0) -> Sample:  # type: ignore[no-untyped-def]
        """Warte auf einen Augenblick, der ``condition`` erfüllt."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            samples = self.samples()
            if samples and condition(samples[-1]):
                return samples[-1]
            time.sleep(0.01)
        raise AssertionError(f"Nach {seconds:g} s nicht eingetreten: {what}")

    def stop_after(self, event: float, seconds: float = 6.0) -> Stop:
        """Messe Zeit und Weg vom Ereignis bis zum Stillstand der X-Achse."""
        time.sleep(0.05)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            stop = _find_stop(self.samples(), event, ended=self._ended)
            if stop is not None:
                return stop
            time.sleep(0.02)
        samples = self.samples()
        assert samples[-1].time >= event, "Seither kam kein Messwert. Ist die Sperre des HAL zu?"
        moved = abs(samples[-1].x - _at(samples, event).x)
        raise AssertionError(f"Die Achse fährt nach {seconds:g} s noch, bisher {moved:.0f} mm.")

    def end_of_release(self, event: float, seconds: float = 2.0) -> Sample | None:
        """Warte, bis die Freigabe fällt, ``None``, wenn LinuxCNC den Echtzeitteil vorher entlädt.

        Meist steht die Achse schon. Die Kette lässt der langsamsten Zeit. Es gilt der zweite
        Augenblick ohne Freigabe: Im ersten sind Pins, die ihr folgen, vielleicht schon gelesen.
        """
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            without = [s for s in self.samples() if s.time >= event and not s.pins[RELEASE]]
            if len(without) > 1:
                return without[1]
            if self._ended:
                return None
            time.sleep(0.02)
        raise AssertionError(f"Nach {seconds:g} s ist die Freigabe noch da.")

    @property
    def _ended(self) -> bool:
        return self._process is not None and self._process.poll() is not None


def _at(samples: Sequence[Sample], moment: float) -> Sample:
    return next((sample for sample in samples if sample.time >= moment), samples[-1])


def _find_stop(samples: Sequence[Sample], event: float, *, ended: bool) -> Stop | None:
    start = _at(samples, event)
    after = [sample for sample in samples if sample.time >= event]
    if not after:
        return None  # Auf einem ausgelasteten Rechner kommt der nächste Messwert erst später.
    last_move = start
    for previous, sample in pairwise(after):
        if abs(sample.x - previous.x) > _MOVED_MM:
            last_move = sample
    stands = after[-1].time - last_move.time >= _STANDS_FOR_SECONDS
    if not stands and not ended:
        return None
    return Stop(
        seconds=last_move.time - event,
        distance_mm=abs(last_move.x - start.x),
        last=after[-1],
        unloaded=ended and not stands,
    )


def main() -> int:
    """Schreibe alle 4 ms eine Zeile, bis es die Pins nicht mehr gibt."""
    import hal

    component = hal.component("observer")
    component.ready()
    while True:
        try:
            values = [time.monotonic(), *(float(hal.get_value(pin)) for pin in _PINS)]
        except (RuntimeError, KeyboardInterrupt):
            return 0
        if time.monotonic() - values[0] > _ONE_MOMENT_SECONDS:
            # Mittendrin war ein anderer Prozess an der Reihe. Die ersten Pins sind dann älter als
            # die letzten: Z schien noch zu fahren, als LinuxCNC das Werkzeug schon verlangte.
            continue
        print(json.dumps(values), flush=True)
        time.sleep(INTERVAL_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
