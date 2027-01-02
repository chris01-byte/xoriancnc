"""Rechnet eine erzeugte HAL-Datei Takt für Takt durch, ohne LinuxCNC.

So zeigt ein Test, was die Verdrahtung tut, und nicht nur, was in ihr steht. Es gibt die Bausteine,
die unsere Generatoren benutzen, gerechnet wie in LinuxCNC 2.9.4 (``src/hal/components``). Karte und
Bewegungssteuerung fehlen: Ihre Pins setzt der Test. Dass LinuxCNC genauso rechnet, zeigen die Tests
in ``test_mesa_machine.py``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from functools import partial
from pathlib import Path

CYCLE_SECONDS = 0.001
_PLAIN = {
    *("limit2", "near", "mux2", "flipflop", "timedelay"),
    *("wcomp", "comp", "sum2", "mult2", "conv_s32_float", "mux4"),
}


class Netlist:
    """Pins, Signale und Bausteine einer HAL-Datei. ``netlist[pin]`` liest oder setzt einen Pin."""

    def __init__(self, path: Path) -> None:
        self._signals: dict[str, str] = {}
        self._values: defaultdict[str, float] = defaultdict(float)
        self._functions: dict[str, Callable[[], None]] = {}
        self._before: defaultdict[str, float] = defaultdict(float)
        """Was ein Baustein sich von einem Takt zum nächsten merkt."""
        self._order: list[str] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            command, *words = [word for word in line.split() if word != "=>"] or ["#"]
            if command == "loadrt":
                options = dict(word.split("=", 1) for word in words[1:] if "=" in word)
                self._load(words[0], options)
            elif command == "addf":
                self._order.append(words[0])
            elif command == "net":
                for pin in words[1:]:
                    assert self._signals.setdefault(pin, words[0]) == words[0], line
                    self._values[words[0]] += self._values.pop(pin, 0.0)
            elif command == "setp":
                assert words[0] not in self._signals, line
                self[words[0]] = float({"true": "1", "false": "0"}.get(words[1], words[1]))

    def __getitem__(self, pin: str) -> float:
        return self._values[self._signals.get(pin, pin)]

    def __setitem__(self, pin: str, value: float) -> None:
        self._values[self._signals.get(pin, pin)] = value

    def run(self, seconds: float = CYCLE_SECONDS) -> None:
        """Rechne so lange. Was hier niemand kennt, etwa die Karte, bleibt, wie es ist."""
        for _ in range(round(seconds / CYCLE_SECONDS)):
            for name in self._order:
                if name in self._functions:
                    self._functions[name]()

    def _load(self, kind: str, options: dict[str, str]) -> None:
        names = options["names"].split(",") if "names" in options else [kind]
        personalities = options.get("personality", "0").split(",")
        for index, name in enumerate(names):
            if kind == "logic":
                self._functions[name] = partial(self._logic, name, int(personalities[index], 16))
            elif kind == "bitslice":
                self._functions[name] = partial(self._bitslice, name, int(personalities[index]))
            elif kind == "watchdog":
                self._functions["watchdog.process"] = self._watchdog
            elif kind == "oneshot":
                self[f"{name}.rising"] = self[f"{name}.retriggerable"] = 1
                self._functions[name] = partial(self._oneshot, name)
            elif kind in _PLAIN:
                self._functions[name] = partial(getattr(self, f"_{kind}"), name)
                if kind == "sum2":
                    self[f"{name}.gain0"] = self[f"{name}.gain1"] = 1
                elif kind == "timedelay":
                    self[f"{name}.on-delay"] = self[f"{name}.off-delay"] = 0.5

    def _logic(self, name: str, personality: int) -> None:
        inputs = [self[f"{name}.in-{number:02d}"] != 0 for number in range(personality & 0xFF)]
        outputs = {
            0x100: ("and", all(inputs)),
            0x200: ("or", any(inputs)),
            0x400: ("xor", sum(inputs) % 2 == 1),
            0x800: ("nand", not all(inputs)),
            0x1000: ("nor", not any(inputs)),
        }
        for bit, (output, value) in outputs.items():
            if personality & bit:
                self[f"{name}.{output}"] = value

    def _bitslice(self, name: str, width: int) -> None:
        for bit in range(width):
            self[f"{name}.out-{bit:02d}"] = int(self[f"{name}.in"]) >> bit & 1

    def _limit2(self, name: str) -> None:
        wanted, now = self[f"{name}.in"], self._before[name]
        if not self[f"{name}.load"]:
            step = self[f"{name}.maxv"] * CYCLE_SECONDS
            wanted = min(max(wanted, now - step), now + step)
        self._before[name] = self[f"{name}.out"] = wanted

    def _near(self, name: str) -> None:
        distance = abs(self[f"{name}.in1"] - self[f"{name}.in2"])
        self[f"{name}.out"] = distance <= self[f"{name}.difference"]

    def _mux2(self, name: str) -> None:
        self[f"{name}.out"] = self[f"{name}.in1" if self[f"{name}.sel"] else f"{name}.in0"]

    def _mux4(self, name: str) -> None:
        chosen = (self[f"{name}.sel0"] != 0) + 2 * (self[f"{name}.sel1"] != 0)
        self[f"{name}.out"] = self[f"{name}.in{chosen}"]

    def _flipflop(self, name: str) -> None:
        clock = self[f"{name}.clk"]
        if self[f"{name}.reset"]:
            self[f"{name}.out"] = 0
        elif clock and not self._before[name]:
            self[f"{name}.out"] = self[f"{name}.data"]
        self._before[name] = clock

    def _timedelay(self, name: str) -> None:
        wanted, now = self[f"{name}.in"], self[f"{name}.out"]
        if bool(wanted) == bool(now):
            self._before[name] = 0.0
            return
        self._before[name] += CYCLE_SECONDS
        if self._before[name] >= self[f"{name}.{'on' if wanted else 'off'}-delay"]:
            self[f"{name}.out"], self._before[name] = wanted, 0.0

    def _wcomp(self, name: str) -> None:
        self[f"{name}.out"] = self[f"{name}.min"] < self[f"{name}.in"] < self[f"{name}.max"]

    def _comp(self, name: str) -> None:
        self[f"{name}.out"] = self[f"{name}.in1"] > self[f"{name}.in0"]

    def _sum2(self, name: str) -> None:
        first, second = (self[f"{name}.in{n}"] * self[f"{name}.gain{n}"] for n in (0, 1))
        self[f"{name}.out"] = first + second + self[f"{name}.offset"]

    def _mult2(self, name: str) -> None:
        self[f"{name}.out"] = self[f"{name}.in0"] * self[f"{name}.in1"]

    def _conv_s32_float(self, name: str) -> None:
        self[f"{name}.out"] = self[f"{name}.in"]

    def _oneshot(self, name: str) -> None:
        new, old, left = self[f"{name}.in"], self._before[name], f"{name}.time-left"
        edge = (new and not old and self[f"{name}.rising"]) or (
            old and not new and self[f"{name}.falling"]
        )
        self._before[name] = new
        self[left] = self[f"{name}.width"] if edge else max(0.0, self[left] - CYCLE_SECONDS)
        self[f"{name}.out"], self[f"{name}.out-not"] = self[left] > 0, self[left] <= 0

    def _watchdog(self) -> None:
        enable, beat = self["watchdog.enable-in"], self["watchdog.input-0"]
        if enable and not self._before["enable"]:
            self["watchdog.ok-out"], self._before["left"] = 1, self["watchdog.timeout-0"]
        self._before["enable"] = enable
        if not enable or not self["watchdog.ok-out"]:
            return
        if beat != self._before["beat"]:
            self._before["left"] = self["watchdog.timeout-0"]
        else:
            self._before["left"] -= CYCLE_SECONDS
            self["watchdog.ok-out"] = self._before["left"] >= 0
        self._before["beat"] = beat
