"""Die Z-Sperre des Probelaufs, Takt für Takt gerechnet, für Simulator und Karte (ADR-0032).

Ohne LinuxCNC und in Sekunden. Dass es dort ebenso ist, prüfen ``test_dry_run_live.py`` und
``test_mesa_machine.py``.
"""

from __future__ import annotations

from pathlib import Path
from random import Random

import pytest

from config.profile import load_profile
from core.configuration import generate_machine_configuration
from core.mesa_cards import CARD_PINS
from tests.hal.netlist import Netlist
from tests.mesa_profiles import BOARDS, load

CONTROLLERS = ("sim", *BOARDS)
SAME_PLACE_MM = 0.002
CYCLES_UNTIL_SEEN = 3
"""So viele Takte braucht ein Wechsel höchstens durch alle Bausteine."""


class Mill:
    """Eine erzeugte Verdrahtung, und dazu, was LinuxCNC und der Antrieb in jedem Takt tun."""

    def __init__(self, root: Path, directory: Path, controller: str) -> None:
        is_sim = controller == "sim"
        profile = (
            load_profile(root / "profiles" / "sim.toml") if is_sim else load(directory, controller)
        )
        generated = generate_machine_configuration(profile, directory / "run")
        prefix = "" if is_sim else CARD_PINS[controller].prefix
        self.hal = Netlist(generated.hal_path)
        self._drive = "J2_pid.command" if is_sim else f"{prefix}.stepgen.02.position-cmd"
        self._card = prefix
        self._enabled = "xorian-spindle.in-01"
        self.coolant = "" if is_sim else CARD_PINS[controller].output(profile.coolant.flood)
        self.place_mm = 0.0
        """Dort steht die Achse wirklich."""
        self.wanted_mm = 0.0
        """Dort will LinuxCNC sie haben."""
        self.is_on = True
        self.hal[f"{prefix}.sserial.port-0.port_state"] = 3
        self.hal["spindle.0.speed-out"] = self.hal["spindle.0.forward"] = 0
        self.hal["xorian-gate.in-00"] = 1
        self.run(5)
        assert not self.is_locked

    def run(self, cycles: int = 1) -> None:
        """Lass Zeit vergehen, mit einem Lebenszeichen in jedem Takt."""
        for _ in range(cycles):
            if not self.is_on:
                # Ausgeschaltet übernimmt LinuxCNC in jedem Takt, was ihm gemeldet wird.
                self.wanted_mm = self.told_mm
            self.hal["joint.2.motor-pos-cmd"] = self.wanted_mm
            self.hal["xorian-z-to-drive.in0"] = self.wanted_mm
            self.hal["xorian-z-to-linuxcnc.in0"] = self.place_mm
            self.hal[self._enabled] = self.is_on
            self.hal["xorian-echo.in-00"] = not self.hal["xorian-echo.in-00"]
            self.hal.run()
            if self.is_on:
                self.place_mm = self.hal[self._drive]

    def hold(self, active: bool = True) -> None:
        """Verlange die Sperre oder nimm das zurück, wie der Maschinenprozess."""
        self.hal["xorian-z-lock.in-00"] = active
        self.run(CYCLES_UNTIL_SEEN)

    def command_spindle(self, active: bool = True) -> None:
        """``M3`` oder ``M5``, so wie LinuxCNC es verlangt, ohne auf etwas zu warten."""
        self.hal["spindle.0.on"] = self.hal["spindle.0.forward"] = active
        self.hal["spindle.0.speed-out"] = 1000.0 if active else 0.0

    def go_to(self, place_mm: float) -> None:
        """Lass LinuxCNC die Achse dorthin führen, mit höchstens 25 mm/s."""
        while self.wanted_mm != place_mm:
            way_mm = place_mm - self.wanted_mm
            self.wanted_mm += max(-0.025, min(0.025, way_mm))
            self.run()
        self.run(CYCLES_UNTIL_SEEN)

    @property
    def told_mm(self) -> float:
        """Was LinuxCNC als Istwert bekommt."""
        return self.hal["xorian-z-to-linuxcnc.out"]

    @property
    def is_locked(self) -> bool:
        return bool(self.hal["xorian-z-lock.or"])

    @property
    def spindle_may_turn(self) -> bool:
        return bool(self.hal["xorian-spindle.and"])

    @property
    def feed_may_begin(self) -> bool:
        return bool(self.hal["spindle.0.at-speed"])


@pytest.fixture(params=CONTROLLERS)
def mill(repository_root: Path, tmp_path: Path, request: pytest.FixtureRequest) -> Mill:
    return Mill(repository_root, tmp_path, request.param)


# ---- Ohne Probelauf ------------------------------------------------------------------------------


def test_without_a_dry_run_the_axis_goes_where_linuxcnc_says(mill: Mill) -> None:
    """Der Baustein darf einen echten Lauf nicht verändern, auch nicht um einen Takt zu viel."""
    for place_mm in (-0.02, -0.04, -0.07, -12.5, 0.0):
        mill.wanted_mm = place_mm
        mill.run(2)
        assert mill.place_mm == place_mm
        assert mill.hal["joint.2.motor-pos-fb"] == mill.told_mm
    mill.command_spindle()
    mill.run(CYCLES_UNTIL_SEEN)

    assert mill.spindle_may_turn
    assert not mill.is_locked


def test_linuxcnc_sees_what_the_drive_reports(mill: Mill) -> None:
    """# SAFETY: Eine Achse, die hängen bleibt, muss als Schleppfehler auffallen."""
    mill.run()
    mill.place_mm = -3.0
    mill.hal["xorian-z-to-linuxcnc.in0"] = -3.0
    mill.hal.run()

    assert mill.told_mm == -3.0


# ---- Gesperrt ------------------------------------------------------------------------------------


def test_held_she_does_not_move_whatever_the_program_says(mill: Mill) -> None:
    """# SAFETY: Abnahme zu B-01. LinuxCNC merkt davon nichts, sonst bräche es ab."""
    mill.hold()
    mill.command_spindle()
    for place_mm in (-60.0, -12.0, 0.0, -119.0):
        mill.go_to(place_mm)
        assert mill.place_mm == 0.0
        assert mill.told_mm == place_mm
        assert not mill.spindle_may_turn
    assert mill.is_locked


def test_held_the_feed_does_not_wait_for_the_spindle(mill: Mill) -> None:
    """Sie dreht nie, und das Programm käme über das erste ``G1`` nicht hinaus."""
    mill.hold()
    mill.command_spindle()
    mill.run(CYCLES_UNTIL_SEEN)
    assert mill.feed_may_begin

    mill.command_spindle(False)
    mill.hold(False)
    mill.command_spindle()
    mill.run(CYCLES_UNTIL_SEEN)
    assert not mill.is_locked
    assert not mill.feed_may_begin, "Danach wartet er wieder."


@pytest.mark.parametrize("board", BOARDS)
def test_held_the_coolant_does_not_flow(repository_root: Path, tmp_path: Path, board: str) -> None:
    """Wer bei einem Probelauf zusieht, steht dicht davor."""
    mill = Mill(repository_root, tmp_path, board)
    mill.hal["iocontrol.0.coolant-flood"] = 1
    mill.run(CYCLES_UNTIL_SEEN)
    assert mill.hal[mill.coolant]

    mill.hold()
    assert not mill.hal[mill.coolant]
    mill.hold(False)
    mill.run(CYCLES_UNTIL_SEEN)
    assert mill.hal[mill.coolant]


# ---- Lösen ---------------------------------------------------------------------------------------


def test_she_is_let_go_only_when_nothing_can_happen_any_more(mill: Mill) -> None:
    """# SAFETY: Abnahme zu B-22. Sonst spränge die Achse auf volle Tiefe, und die Spindel liefe
    an."""
    mill.hold()
    mill.command_spindle()
    mill.go_to(-50.0)

    mill.hold(False)
    assert mill.is_locked, "LinuxCNC hält die Achse noch für unten."
    mill.command_spindle(False)
    mill.run(CYCLES_UNTIL_SEEN)
    assert mill.is_locked, "Auch ohne Spindel nicht."
    mill.command_spindle()
    mill.go_to(0.0)
    mill.run(100)
    assert mill.is_locked, "Der Spindelbefehl steht noch."
    assert not mill.spindle_may_turn
    assert mill.place_mm == 0.0

    mill.command_spindle(False)
    mill.run(CYCLES_UNTIL_SEEN)
    assert not mill.is_locked
    assert mill.place_mm == 0.0
    mill.go_to(-5.0)
    assert mill.place_mm == -5.0


def test_as_long_as_it_is_wanted_nothing_ends_it(mill: Mill) -> None:
    """Viele Programme fahren mitten im Lauf ganz nach oben und schalten die Spindel aus."""
    mill.hold()
    mill.go_to(-20.0)
    mill.go_to(0.0)
    mill.run(50)
    assert mill.is_locked

    mill.go_to(-20.0)
    assert mill.place_mm == 0.0


def test_close_by_is_not_the_same_place(mill: Mill) -> None:
    """Gelöst wird auf 0,002 mm genau. Weiter springt sie nie."""
    for apart_mm in (0.0021, -0.0021):
        mill.hold()
        mill.wanted_mm = apart_mm
        mill.hold(False)
        assert mill.is_locked
        mill.wanted_mm = apart_mm * 0.9
        mill.run(CYCLES_UNTIL_SEEN)
        assert not mill.is_locked
        mill.go_to(0.0)


def test_switched_off_linuxcnc_finds_back_by_itself(mill: Mill) -> None:
    """# SAFETY: Nach einem Not-Aus mitten im Lauf hilft keine G-Code-Zeile, denn LinuxCNC nimmt
    keine an. Blieb es bei der gedachten Lage, spränge die Achse beim nächsten Einschalten."""
    mill.hold()
    mill.command_spindle()
    mill.go_to(-50.0)

    mill.is_on = False
    mill.command_spindle(False)
    mill.run(CYCLES_UNTIL_SEEN)
    assert mill.is_locked, "Der Maschinenprozess verlangt sie noch."
    assert mill.wanted_mm == 0.0

    mill.hold(False)
    assert not mill.is_locked
    mill.is_on = True
    mill.run(10)
    assert mill.place_mm == mill.told_mm == 0.0


def test_a_milltask_that_died_with_the_spindle_on_keeps_her_held(mill: Mill) -> None:
    """# SAFETY: Ausgeschaltet stimmt die Lage sofort wieder. Mit stehendem Spindelbefehl liefe die
    Spindel beim nächsten Einschalten an."""
    mill.hold()
    mill.command_spindle()
    mill.go_to(-50.0)
    mill.is_on = False
    mill.hold(False)
    mill.run(100)

    assert mill.is_locked


def test_whatever_happens_she_never_jumps(mill: Mill) -> None:
    """# SAFETY: Zufällige Läufe: sperren, fahren, Spindel schalten, aus- und einschalten, in jeder
    Reihenfolge. Die Achse bewegt sich nie weiter, als LinuxCNC sie in diesem Takt führt, und die
    Spindel dreht nie, solange Z gesperrt ist."""
    dice = Random(32)
    was_locked, released = False, 0
    for _ in range(12000):
        before_mm, asked_mm = mill.place_mm, mill.wanted_mm
        event = dice.random()
        if event < 0.004:
            mill.hal["xorian-z-lock.in-00"] = not mill.hal["xorian-z-lock.in-00"]
        elif event < 0.008:
            mill.command_spindle(dice.random() < 0.5)
        elif event < 0.010:
            mill.is_on = not mill.is_on
        elif mill.is_on and not (event < 0.3 and mill.wanted_mm == 0.0):
            # Oft ganz nach oben, denn nur dort löst sie sich.
            towards = 1.0 if event < 0.55 else -1.0
            mill.wanted_mm = max(-1.0, min(0.0, mill.wanted_mm + towards * 0.025))
        mill.run()

        led_mm = abs(mill.wanted_mm - asked_mm) if mill.is_on else 0.0
        # Wer einen Takt vorher losfuhr, kommt jetzt erst an.
        assert abs(mill.place_mm - before_mm) <= max(led_mm, 0.025) + SAME_PLACE_MM
        if was_locked:
            assert mill.place_mm == before_mm
            assert not mill.spindle_may_turn or not mill.is_locked
        released += was_locked and not mill.is_locked
        was_locked = mill.is_locked
    assert released > 10, "So oft löste sie sich dabei, sonst prüft das nichts."
