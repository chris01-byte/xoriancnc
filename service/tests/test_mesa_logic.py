"""Was die erzeugte Verdrahtung einer Karte tut, Takt für Takt gerechnet (ADR-0029).

Ohne LinuxCNC und in Sekunden. Dass es dort ebenso ist, prüft ``test_mesa_machine.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from configparser import ConfigParser
from pathlib import Path

import pytest

from core.configuration import generate_machine_configuration
from tests.hal.netlist import CYCLE_SECONDS, Netlist
from tests.mesa_profiles import BOARDS, SPINDLES, closed, driven_by, load

_ENABLES = {
    "7i76e": "hm2_7i76e.0.7i76.0.0.spinena",
    "7i95": "hm2_7i95.0.ssr.00.out-00",
    "7i96s": "hm2_7i96s.0.ssr.00.out-00",
}
_REVERSES = {
    "7i76e": "hm2_7i76e.0.7i76.0.0.spindir",
    "7i95": "hm2_7i95.0.ssr.00.out-01",
    "7i96s": "hm2_7i96s.0.ssr.00.out-01",
}
_AT_SPEED = "hm2_7i76e.0.7i76.0.0.input-13"
_BEAT_EVERY_SECONDS = 0.04


class Mill:
    """Eine freigegebene Fräse. Ihre Spindel bekommt Befehle, wie LinuxCNC sie gibt."""

    def __init__(self, directory: Path, board: str = "7i76e", **changes: object) -> None:
        self.profile = load(directory, board, **changes)
        generated = generate_machine_configuration(self.profile, directory / "run")
        ini = ConfigParser(strict=False, interpolation=None)
        ini.read(generated.ini_path, encoding="utf-8")
        self._limits = ini["SPINDLE_0"]
        self.release_ends_after = float(ini["XORIAN"]["RELEASE_ENDS_AFTER"])
        self.board = board
        self.hal = Netlist(generated.hal_path)
        self.is_alive = True
        """Ob der Maschinenprozess Lebenszeichen gibt."""
        self._cycles = 0
        # Der Leitung zu den Klemmen geht es gut, und an den Öffnern fließt Strom.
        self.hal["hm2_7i76e.0.sserial.port-0.port_state"] = 3
        self.hal["motion.motion-enabled"] = 1
        self.run(0.05)
        self.hal["xorian-gate.in-00"] = 1
        self.run(0.05)
        assert self.hal["motion.enable"]

    def run(self, seconds: float = CYCLE_SECONDS) -> None:
        """Lass Zeit vergehen."""
        for _ in range(round(seconds / CYCLE_SECONDS)):
            self._cycles += 1
            if self.is_alive and self._cycles % round(_BEAT_EVERY_SECONDS / CYCLE_SECONDS) == 0:
                self.hal["xorian-echo.in-00"] = not self.hal["xorian-echo.in-00"]
            self.hal.run()

    def spindle(self, code: str, speed: float = 0.0, *, is_on: bool | None = None) -> None:
        """Schalte die Spindel mit M3, M4 oder M5. Rechnet wie ``motion/control.c``."""
        speed = 0.0 if code == "M5" else abs(speed)
        if speed:
            lowest = float(self._limits["MIN_FORWARD_VELOCITY"])
            speed = min(max(speed, lowest), float(self._limits["MAX_FORWARD_VELOCITY"]))
        signed = -speed if code == "M4" else speed
        for pin, value in {
            "on": code != "M5" if is_on is None else is_on,
            "forward": signed > 0,
            "reverse": signed < 0,
            "speed-out": signed,
            "speed-out-abs": speed,
            "speed-out-rps": signed / 60.0,
        }.items():
            self.hal[f"spindle.0.{pin}"] = value
        self.run()

    def stop_a_program(self, last_read: str, speed: float) -> None:
        """Brich ein Programm ab. LinuxCNC schaltet die Spindel aus und nennt danach noch einmal die
        Drehzahl, mit der Richtung, die es im Programm zuletzt gelesen hat."""
        self.spindle("M5")
        self.spindle(last_read, speed, is_on=False)

    @property
    def is_on(self) -> bool:
        """Melde, ob die Spindel wirklich Strom bekommt."""
        return bool(self.hal[_ENABLES[self.board]])

    @property
    def runs_backwards(self) -> bool:
        """Melde, ob der Ausgang für die Drehrichtung eingeschaltet ist."""
        return bool(self.hal[_REVERSES[self.board]])

    def waits(self, at_most: float = 10.0) -> float | None:
        """Sage, wie lange ein Vorschub jetzt warten müsste. ``None``: länger als ``at_most``."""
        return self.until(lambda: bool(self.hal["spindle.0.at-speed"]), at_most)

    def until(self, condition: Callable[[], bool], at_most: float) -> float | None:
        """Sage, wann das eintritt."""
        for cycle in range(round(at_most / CYCLE_SECONDS)):
            if condition():
                return cycle * CYCLE_SECONDS
            self.run()
        return None


# ---- Der Vorschub wartet auf die Spindel ---------------------------------------------------------
# Von 0 auf 24000 U/min in 2 s, also 12000 in jeder Sekunde.


@pytest.mark.parametrize("board", BOARDS)
@pytest.mark.parametrize("speed", [12000, 24000])
def test_the_feed_waits_for_the_run_up(tmp_path: Path, board: str, speed: float) -> None:
    mill = Mill(tmp_path, board, spindle__at_speed=None)
    mill.spindle("M3", speed)
    assert mill.is_on
    assert mill.waits() == pytest.approx(speed / 12000, abs=0.01)
    assert mill.waits() == 0.0


def test_turning_back_takes_twice_as_long(tmp_path: Path) -> None:
    """# SAFETY: Erst muss sie halten, dann in der anderen Richtung hochlaufen. Sonst fährt beim
    Gewindebohren die Achse zurück, während die Spindel noch hineindreht (B-196)."""
    mill = Mill(tmp_path, spindle__at_speed=None)
    mill.spindle("M3", 12000)
    mill.run(1.5)
    mill.spindle("M4", 12000)
    assert mill.waits() == pytest.approx(2.0, abs=0.01)


def test_after_a_short_stop_she_begins_at_zero_again(tmp_path: Path) -> None:
    """# SAFETY: Umrichter und Schrittausgang tun das, auch wenn sie gerade noch schnell war."""
    mill = Mill(tmp_path, spindle__at_speed=None)
    mill.spindle("M3", 24000)
    mill.run(3.0)
    mill.spindle("M5")
    mill.run(0.2)
    mill.spindle("M3", 24000)
    assert mill.waits() == pytest.approx(2.0, abs=0.01)


def test_after_a_short_stop_she_may_still_coast(tmp_path: Path) -> None:
    """# SAFETY: Dreht sie noch, dauert das Umkehren länger als ein Hochlauf von null."""
    mill = Mill(tmp_path, spindle__at_speed=None)
    mill.spindle("M3", 24000)
    mill.run(3.0)
    mill.spindle("M5")
    mill.run(0.2)
    mill.spindle("M4", 24000)
    assert mill.waits() == pytest.approx(3.8, abs=0.01)


def test_a_new_speed_takes_only_the_difference(tmp_path: Path) -> None:
    mill = Mill(tmp_path, spindle__at_speed=None)
    mill.spindle("M3", 6000)
    mill.run(1.0)
    mill.spindle("M3", 24000)
    assert mill.waits() == pytest.approx(1.5, abs=0.01)


def test_an_old_report_does_not_count_for_a_new_speed(tmp_path: Path) -> None:
    """# SAFETY: Der Umrichter nimmt „erreicht“ erst nach einem Augenblick zurück, und LinuxCNC
    fragt nur, bis es einmal gilt (B-200)."""
    mill = Mill(tmp_path)
    mill.spindle("M3", 6000)
    mill.run(1.0)
    mill.hal[_AT_SPEED] = 1
    mill.run(0.01)
    assert mill.waits() == 0.0
    mill.spindle("M3", 24000)
    assert mill.waits(0.1) is None
    mill.hal[_AT_SPEED] = 0
    assert mill.waits(3.0) is None
    mill.hal[_AT_SPEED] = 1
    assert mill.waits() == pytest.approx(0.0, abs=0.01)


@pytest.mark.parametrize("reverse", [None, {"output": 1}])
@pytest.mark.parametrize("speed", [100, 12000, 24000])
def test_a_relay_knows_only_one_speed(tmp_path: Path, speed: float, reverse: object) -> None:
    """# SAFETY: Mit S100 begann der Vorschub nach 35 ms, obwohl sie 4 s braucht (B-197)."""
    mill = _with_a_relay(tmp_path, reverse)
    mill.spindle("M3", speed)
    assert mill.is_on
    assert mill.waits() == pytest.approx(4.0, abs=0.01)


def _with_a_relay(directory: Path, reverse: object = None) -> Mill:
    relay = {**driven_by("on_off"), "spindle__reverse": reverse, "spindle__spinup_s": 4}
    return Mill(directory, "7i95", spindle__at_speed=None, **relay)


@pytest.mark.parametrize("board", BOARDS)
def test_without_a_speed_nothing_moves(tmp_path: Path, board: str) -> None:
    """# SAFETY: „M3 S0“ schaltet sie nicht ein. Also darf auch der Vorschub nicht beginnen."""
    mill = Mill(tmp_path, board, spindle__at_speed=None)
    mill.spindle("M3", 0)
    mill.run(0.1)
    assert not mill.is_on
    assert mill.waits() is None


def test_a_relay_stays_off_without_a_speed(tmp_path: Path) -> None:
    """# SAFETY: Mit Rückwärts-Ausgang zog es an, und der Status sagte „steht“."""
    mill = _with_a_relay(tmp_path, {"output": 1})
    mill.spindle("M3", 0)
    assert not mill.is_on
    assert mill.waits() is None


def test_a_spindle_that_cannot_reverse_stands_and_so_does_the_feed(tmp_path: Path) -> None:
    """# SAFETY: Sonst liefe sie rechts herum oder der Vorschub ohne sie. Dass der Umrichter
    „erreicht“ meldet, wenn er nichts zu tun hat, zählt nicht."""
    mill = Mill(tmp_path, spindle__reverse=None)
    mill.hal[_AT_SPEED] = 1
    mill.spindle("M4", 12000)
    assert not mill.is_on
    assert mill.waits() is None


@pytest.mark.parametrize("last_read", ["M3", "M4"])
@pytest.mark.parametrize(("board", "output"), SPINDLES)
def test_a_stopped_program_leaves_the_spindle_off(
    tmp_path: Path, board: str, output: str, last_read: str
) -> None:
    """# SAFETY: Nach „Stopp“ lief sie weiter. Stand sie gerade für einen Werkzeugwechsel von Hand,
    lief sie erst dadurch an (B-207)."""
    mill = Mill(tmp_path, board, spindle__at_speed=None, **driven_by(output))
    mill.spindle("M3", 12000)
    mill.run(3.0)
    mill.stop_a_program(last_read, 12000)
    assert not mill.is_on
    assert not mill.runs_backwards
    # Die nächste Zeile ohne Spindel wartet höchstens, bis diese ausgelaufen ist.
    assert mill.waits(3.0) is not None
    assert not mill.is_on


@pytest.mark.parametrize("board", BOARDS)
def test_a_clock_alone_can_turn_her_back(tmp_path: Path, board: str) -> None:
    """# SAFETY: Mit Takt und Richtung braucht sie keinen eigenen Ausgang dafür. Sie blieb stehen,
    die Anzeige sagte „links“, und bei G84 steckte der Bohrer im Loch (B-208)."""
    clock_only = {**driven_by("step_dir"), "spindle__reverse": None, "spindle__at_speed": None}
    mill = Mill(tmp_path, board, **clock_only)
    mill.spindle("M4", 12000)
    assert mill.is_on
    assert mill.waits() == pytest.approx(1.0, abs=0.01)


def test_a_drive_at_rest_has_nothing_to_report(tmp_path: Path) -> None:
    """# SAFETY: Sonst wartete die nächste Zeile mit G1 nach einem „Stopp“ ohne Ende (B-209), oder
    sie führe erst los, wenn niemand mehr damit rechnet (B-240)."""
    mill = Mill(tmp_path)
    mill.spindle("M3", 12000)
    mill.run(1.5)
    mill.hal[_AT_SPEED] = 1
    mill.run(0.01)
    assert mill.waits() == 0.0
    mill.spindle("M5")
    mill.hal[_AT_SPEED] = 0
    mill.run(CYCLE_SECONDS)
    assert mill.waits() == 0.0


@pytest.mark.parametrize("board", BOARDS)
def test_the_direction_ends_with_the_release(tmp_path: Path, board: str) -> None:
    """# SAFETY: Hat der Umrichter eine Klemme „rückwärts“, hielte sie die Spindel sonst am Laufen,
    wenn die Freigabekette abschaltet."""
    mill = Mill(tmp_path, board, spindle__at_speed=None)
    mill.spindle("M4", 12000)
    assert mill.is_on and mill.runs_backwards
    mill.is_alive = False
    mill.run(2.0)
    assert not mill.is_on
    assert not mill.runs_backwards


def test_without_a_spindle_nobody_waits(tmp_path: Path) -> None:
    mill = Mill(tmp_path, spindle__at_speed=None)
    assert mill.waits() == 0.0
    mill.spindle("M3", 12000)
    mill.run(1.5)
    mill.spindle("M5")
    assert not mill.is_on
    assert mill.waits() == 0.0


def test_the_run_up_begins_with_the_release(tmp_path: Path) -> None:
    """# SAFETY: Ein Befehl allein dreht noch nichts."""
    mill = Mill(tmp_path, spindle__at_speed=None)
    mill.hal["motion.motion-enabled"] = 0
    mill.spindle("M3", 12000)
    assert not mill.is_on
    assert mill.waits(3.0) is None
    mill.hal["motion.motion-enabled"] = 1
    assert mill.waits() == pytest.approx(1.0, abs=0.01)


# ---- Freigabekette -------------------------------------------------------------------------------

BRAKES = ("motion.feed-inhibit", "motion.feed-hold", "motion.jog-stop")


@pytest.mark.parametrize("board", BOARDS)
def test_without_a_heartbeat_she_brakes_first_and_then_loses_the_release(
    tmp_path: Path, board: str
) -> None:
    """# SAFETY: Programme über zwei Eingänge, denn „M49“ schaltet den ersten ab (B-198)."""
    mill = Mill(tmp_path, board)
    mill.spindle("M3", 12000)
    assert not any(mill.hal[pin] for pin in BRAKES)

    mill.is_alive = False
    brakes = mill.until(lambda: all(mill.hal[pin] for pin in BRAKES), 1.0)
    assert brakes is not None and 0.1 < brakes <= 0.16
    assert mill.is_on
    ends = mill.until(lambda: not mill.hal["motion.enable"], 1.0)
    assert ends is not None
    assert mill.release_ends_after - 0.05 < brakes + ends <= mill.release_ends_after + 0.01
    mill.run(0.002)
    assert not mill.is_on
    # Ein neues Lebenszeichen allein gibt nichts wieder frei.
    mill.is_alive = True
    mill.run(1.0)
    assert not mill.hal["motion.enable"]


def test_the_terminals_need_both_bits_of_their_state(tmp_path: Path) -> None:
    """# SAFETY: Nur 3 heißt, dass sie antworten. Sonst zeigen die Eingänge, was früher war."""
    for state in (0, 1, 2):
        mill = Mill(tmp_path)
        mill.hal["hm2_7i76e.0.sserial.port-0.port_state"] = state
        mill.run(0.003)
        assert not mill.hal["motion.enable"], state


@pytest.mark.parametrize("sign", ["watchdog.has_bit", "packet-error-exceeded"])
@pytest.mark.parametrize("board", BOARDS)
def test_a_card_that_gives_up_takes_the_release(tmp_path: Path, board: str, sign: str) -> None:
    mill = Mill(tmp_path, board)
    mill.hal[f"hm2_{board}.0.{sign}"] = 1
    mill.run(0.002)
    assert not mill.hal["motion.enable"]


def test_a_shared_limit_switch_is_looked_past_only_while_she_homes(tmp_path: Path) -> None:
    """# SAFETY: X sucht ihren Endschalter als Referenzschalter. Für alles andere zählt er."""
    mill = Mill(tmp_path, axes__x__switches={"min": closed(1), "max": closed(2), "home": closed(1)})
    switch, limit = "hm2_7i76e.0.7i76.0.0.input-01-not", "joint.0.neg-lim-sw-in"
    mill.hal[switch] = 1
    mill.run()
    assert (mill.hal[limit], mill.hal["joint.0.home-sw-in"]) == (1, 1)
    mill.hal["joint.0.homing"] = 1
    mill.run(0.002)
    assert (mill.hal[limit], mill.hal["joint.0.home-sw-in"]) == (0, 1)
    # Geht sie dabei aus, hält LinuxCNC an „homing“ fest, und der Schalter wäre unsichtbar (B-212).
    mill.hal["motion.motion-enabled"] = 0
    mill.run(0.002)
    assert mill.hal[limit] == 1
    mill.hal["motion.motion-enabled"] = 1
    mill.hal["joint.0.homing"] = 0
    mill.hal["joint.1.homing"] = 1
    mill.run(0.002)
    assert mill.hal[limit] == 1
