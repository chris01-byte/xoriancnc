"""Zufällige Folgen von Spindelbefehlen gegen die erzeugte Verdrahtung (ADR-0029).

Der Verdrahtung stehen zwei Modelle gegenüber, die sie nicht kennen: LinuxCNC, das Befehle gibt und
vor dem Vorschub wartet, und die Spindel selbst. Jede Folge geht aus dem Betrieb heraus weiter,
denn an frisch gestarteten Maschinen fielen die gefährlichen Fehler nicht auf (B-196, B-207).
"""

from __future__ import annotations

import math
import random
from collections import deque
from pathlib import Path

import pytest

from tests.hal.netlist import CYCLE_SECONDS
from tests.mesa_profiles import SPINDLES, driven_by
from tests.test_mesa_logic import Mill

_SPINUP_SECONDS = 0.5
_REPORTS_AFTER_SECONDS = 0.1
_STEPS = 60
_AT_SPEED = {
    "7i76e": "hm2_7i76e.0.7i76.0.0.input-13",
    "7i95": "hm2_7i95.0.inmux.00.input-13",
    "7i96s": "hm2_7i96s.0.inm.00.input-08",
}


class _LinuxCnc:
    """Was LinuxCNC 2.9.4 aus Spindelbefehlen macht.

    Nach ``emccanon.cc``, ``taskintf.cc`` sowie ``command.c`` und ``control.c`` in ``emc/motion``.
    """

    def __init__(self, lowest: float, highest: float) -> None:
        self._lowest, self._highest = lowest, highest
        self.word = 0.0
        self.is_on = False
        self.speed = 0.0
        self.override = 1.0
        self.next_feed_waits = False
        self._direction = 0
        """Die Richtung, die der Interpreter zuletzt gelesen hat."""
        self._last_state = False
        """Ob das letzte Kommando ein- oder ausschaltete. Ein ``S`` wiederholt es."""

    def turn(self, direction: int) -> None:
        """``M3`` ist 1, ``M4`` ist -1."""
        self._direction, self._last_state = direction, True
        self._send()

    def turn_off(self) -> None:
        """``M5``"""
        self._direction = 0
        self._switch_off()

    def name_speed(self, word: float) -> None:
        """``S``"""
        self.word = word
        self._send()

    def abort(self) -> None:
        """Beende ein Programm. Danach nennt es noch einmal die Drehzahl, mit alter Richtung."""
        self._switch_off()
        self._send()

    def _switch_off(self) -> None:
        self._last_state = self.is_on = False
        self.speed = 0.0

    def _send(self) -> None:
        self.is_on, self.speed = self._last_state, self._direction * self.word
        self.next_feed_waits = True

    @property
    def output(self) -> float:
        """Die Drehzahl, die am Ausgang ankommt, mit Regler und Grenzen."""
        speed = self.speed * self.override
        within = min(max(abs(speed), self._lowest), self._highest)
        return math.copysign(within, speed) if speed else 0.0


class _Spindle:
    """Eine Spindel mit Umrichter. Ohne Strom läuft sie aus, oder sie bremst sofort."""

    def __init__(self, slope: float) -> None:
        self._step = slope * CYCLE_SECONDS
        self.coasting = self.braking = 0.0
        self._reports = deque([False] * round(_REPORTS_AFTER_SECONDS / CYCLE_SECONDS))

    def run(self, wanted: float | None) -> bool:
        """Lauf einen Takt. ``None`` heißt ohne Strom. Melde, was der Umrichter verspätet meldet."""
        self.coasting = self._towards(wanted or 0.0, self.coasting)
        self.braking = 0.0 if wanted is None else self._towards(wanted, self.braking)
        self._reports.append(wanted is not None and self.lacks(wanted) == 0.0)
        return self._reports.popleft()

    def lacks(self, wanted: float) -> float:
        """Sage, wie viele U/min ihr im schlechteren Fall noch fehlen."""
        missing = max(abs(wanted - self.coasting), abs(wanted - self.braking))
        return missing if missing > 2.0 * self._step else 0.0

    def _towards(self, wanted: float, now: float) -> float:
        return min(max(wanted, now - self._step), now + self._step)


class _Shop:
    """Alles zusammen, Takt für Takt."""

    def __init__(self, mill: Mill) -> None:
        self._mill = mill
        self._profile = mill.profile.spindle
        highest = self._profile.rpm_max
        self.linuxcnc = _LinuxCnc(highest if self._is_relay else self._profile.rpm_min, highest)
        self._spindle = _Spindle(highest / _SPINUP_SECONDS)
        self._has_release = True
        self.done: list[str] = []

    @property
    def _is_relay(self) -> bool:
        return self._profile.output == "on_off"

    def cycle(self, seconds: float = CYCLE_SECONDS) -> None:
        """Lass Zeit vergehen und sieh in jedem Takt nach, ob die Spindel Strom haben darf."""
        hal, linuxcnc = self._mill.hal, self.linuxcnc
        for _ in range(round(seconds / CYCLE_SECONDS)):
            output = linuxcnc.output
            hal["motion.motion-enabled"] = self._has_release
            hal["spindle.0.on"] = linuxcnc.is_on
            hal["spindle.0.forward"], hal["spindle.0.reverse"] = output > 0, output < 0
            hal["spindle.0.speed-out"] = output
            hal["spindle.0.speed-out-abs"] = abs(output)
            self._mill.run()
            is_on = self._mill.is_on
            assert is_on == (self._has_release and linuxcnc.is_on and output != 0), self.done
            if self._profile.reverse is not None:
                assert self._mill.runs_backwards == (is_on and output < 0), self.done
            reached = self._spindle.run(output if is_on else None)
            if self._profile.at_speed is not None:
                hal[_AT_SPEED[self._mill.board]] = reached

    def feed(self) -> None:
        """Fahre im Vorschub. LinuxCNC fragt nur einmal, ob die Drehzahl erreicht ist."""
        self.cycle()
        if not self.linuxcnc.next_feed_waits:
            return
        self.linuxcnc.next_feed_waits = False
        if not self.linuxcnc.is_on:
            # Es fragt nach jedem ``S``, auch nach dem, mit dem jeder Lauf endet. Der nächste
            # getippte Vorschub fuhr dann erst los, wenn niemand mehr damit rechnete (B-240).
            assert self._mill.hal["spindle.0.at-speed"], self.done
            return
        for _ in range(round((3 * _SPINUP_SECONDS + 1.0) / CYCLE_SECONDS)):
            if self._mill.hal["spindle.0.at-speed"]:
                break
            self.cycle()
        else:
            pytest.fail(f"Der Vorschub wartet ohne Ende: {self.done}")
        wanted = self.linuxcnc.output
        assert self._spindle.lacks(wanted) == 0.0, (self.done, wanted, vars(self._spindle))

    def take_the_release(self) -> None:
        """Not-Aus: LinuxCNC beendet dabei auch das Programm. Danach wieder ein."""
        self._has_release = False
        self.linuxcnc.abort()
        self.cycle(0.2)
        self._has_release = True


@pytest.mark.parametrize("is_reported", [True, False])
@pytest.mark.parametrize("turns_back", [True, False])
@pytest.mark.parametrize(("board", "output"), SPINDLES)
def test_the_feed_never_begins_too_early_nor_waits_forever(
    tmp_path: Path, board: str, output: str, turns_back: bool, is_reported: bool
) -> None:
    """# SAFETY: Strom nur mit M3 oder M4, einer Drehzahl und der Freigabe. Vorschub nur mit der
    Drehzahl, die verlangt ist."""
    chance = random.Random(f"{board} {output} {turns_back} {is_reported}")
    changes = {**driven_by(output), "spindle__rpm_min": chance.choice([0, 6000])}
    changes |= {} if turns_back else {"spindle__reverse": None}
    changes |= {} if is_reported else {"spindle__at_speed": None}
    mill = Mill(tmp_path, board, spindle__spinup_s=_SPINUP_SECONDS, **changes)
    shop = _Shop(mill)
    linuxcnc = shop.linuxcnc
    can_reverse = mill.profile.spindle.can_reverse

    def tap(direction: int) -> None:
        """Bohre ein Gewinde: hinein, umkehren, heraus, wieder wie vorher."""
        shop.feed()
        for turned in (-direction, direction):
            linuxcnc.turn_off()
            linuxcnc.turn(turned)
            shop.cycle(chance.choice([0.001, 0.02]))
            shop.feed()

    linuxcnc.name_speed(9000)
    for _ in range(_STEPS):
        step = chance.choice(["M3", "M4", "M5", "S", "Regler", "Stopp", "Not-Aus", "G1", "G84"])
        if step in {"M4", "G84"} and not can_reverse:
            continue
        shop.done.append(step)
        if step in {"M3", "M4"}:
            linuxcnc.turn(1 if step == "M3" else -1)
        elif step == "M5":
            linuxcnc.turn_off()
        elif step == "S":
            linuxcnc.name_speed(chance.choice([3000, 9000, 18000, 24000, 30000]))
        elif step == "Regler":
            linuxcnc.override = chance.choice([0.5, 1.0, 1.5, 2.0])
        elif step == "Stopp":
            linuxcnc.abort()
        elif step == "Not-Aus":
            shop.take_the_release()
        elif step == "G1":
            shop.feed()
        elif linuxcnc.is_on:
            tap(1 if linuxcnc.speed > 0 else -1)
        shop.cycle(chance.choice([0.001, 0.005, 0.05, 0.2, 0.6]))
