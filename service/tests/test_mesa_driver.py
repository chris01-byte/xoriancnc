"""Die erzeugte Verdrahtung am echten Treiber der Mesa-Karten (P13, ADR-0029).

LinuxCNC und sein Treiber ``hm2_eth`` sind unverändert, ebenso die erzeugte HAL-Datei. Nachgebildet
ist nur die Karte am anderen Ende des Netzwerkkabels, und an einer echten ist nichts davon geprüft.
Starten lässt sich das nur mit ``tests/hal/run_with_card.sh``.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from core.errors import SimulatorStartupError
from core.machine.release_chain import CARD_FAILED, CARD_SILENT
from core.simulator import linuxcnc_available
from tests.hal.mesa_rig import AT_SPEED, ESTOP, WORLD_VARIABLE, DriverRig
from tests.mesa_profiles import BOARDS

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
    pytest.mark.skipif(WORLD_VARIABLE not in os.environ, reason="Needs run_with_card.sh"),
]


_SPINDLE_AND_COOLANT = 1 << 16 | 1 << 17 | 0b1111
"""``SPINENA``, ``SPINDIR`` und die ersten vier Ausgänge. Die Freigaben der Achsen liegen weiter
hinten."""


@pytest.mark.parametrize("board", BOARDS)
def test_the_driver_takes_what_the_generator_writes(tmp_path: Path, board: str) -> None:
    """Jeder Name, jede Einheit und jedes Vorzeichen: Was ankommt, sagt hier die Karte selbst."""
    with DriverRig(tmp_path, board, axes__y__drive__reverse=True) as mill:
        world = mill.world
        # Puls und Pause, dann wie lange die Richtung vor und nach einem Schritt feststeht.
        assert list(world.times_ns) == [2500, 2500, 5000, 5000]
        mill.wait(lambda: mill.release["card"] is True, "Karte in Ordnung", 5.0)
        assert world.outputs == 0
        mill.make_ready()
        assert [mill.place(joint) for joint in range(3)] == pytest.approx([0, 0, 0], abs=0.1)
        mill.move("G53 G1 X20 Y10 Z-3 F1500")
        assert [mill.place(joint) for joint in range(3)] == pytest.approx([20, 10, -3], abs=0.05)

        mill.current(8 if board == "7i96s" else AT_SPEED, True)
        mill.move("M4 S12000")
        mill.move("M8")
        enable, reverse = ("spinena", "spindir") if board == "7i76e" else (0, 1)
        mill.wait(lambda: mill.output(enable) and mill.output(reverse), "Spindel", 2.0)
        mill.wait(lambda: mill.output(2) and not mill.output(3), "Kühlung", 2.0)
        if board == "7i95":
            # 200 Umdrehungen je Sekunde mit je 200 Schritten, links herum.
            mill.wait(lambda: abs(world.steps_per_second[3] + 40000) < 100, "Drehzahl", 5.0)
        else:
            assert world.analog == pytest.approx(0.5, abs=0.01)

        mill.accept("machine.disable")
        mill.wait(lambda: world.outputs == 0, "alles aus", 2.0)
        assert world.analog == 0


@pytest.mark.parametrize("board", BOARDS)
def test_in_a_dry_run_not_one_step_reaches_z(tmp_path: Path, board: str) -> None:
    """# SAFETY: P13. Gezählt wird, was an den Klemmen der Karte ankommt: kein Schritt für Z, und
    weder Spindel noch Kühlmittel schalten je ein. Ohne „Drehzahl erreicht“ wartet sonst jeder
    Vorschub, hier nicht (ADR-0032)."""
    with DriverRig(tmp_path, board) as mill:
        mill.make_ready()
        mill.move("G53 G0 X10 Y10 Z-12")
        mill.load_program("M3 S6000\nM8\nG0 X20 Y20 Z-20\nG1 Z-25 F900\nG1 X40 F1500\nM2\n")
        mill.accept("program.start", mode="z_locked")
        mill.wait(lambda: mill.machine["z_lock"] is not None, "gesperrt", 10.0)
        seen, began_at = [], time.monotonic()
        while mill.activity != "idle":
            seen.append((mill.place(0), mill.place(2), mill.world.outputs & _SPINDLE_AND_COOLANT))
            time.sleep(0.002)
            assert time.monotonic() < began_at + 30.0, "Das Programm kommt nicht voran."

        across, up, outputs = zip(*seen, strict=True)
        assert set(up) == {up[0]}
        assert up[0] == pytest.approx(0.0, abs=0.01)
        assert max(across) == pytest.approx(40.0, abs=0.05)
        assert set(outputs) == {0}
        assert mill.machine["program"]["state"] == "finished"  # type: ignore[index]

        mill.move("G53 G0 Z-5")
        assert mill.place(2) == pytest.approx(-5.0, abs=0.01)


def test_inputs_reach_the_control_the_right_way_round(tmp_path: Path) -> None:
    """# SAFETY: Ein Öffner ohne Strom ist ausgelöst, auch wenn nur sein Draht gerissen ist."""
    with DriverRig(tmp_path) as mill:
        mill.make_ready()
        mill.tear_wire(ESTOP)
        mill.until("estop", 5.0)
        mill.tear_wire(ESTOP, torn=False)
        mill.make_ready()
        mill.tear_wire(6)
        mill.until("off", 5.0)
        limits = mill.io["limits"]
        assert isinstance(limits, dict)
        assert limits["y"] == {"min": False, "max": True, "home": False}


@pytest.mark.parametrize(
    ("fault", "cause"), [("unplugged", CARD_SILENT), ("terminals_off", CARD_FAILED)]
)
def test_a_card_that_falls_silent_stops_everything(tmp_path: Path, fault: str, cause: str) -> None:
    """# SAFETY: Kabel ab, oder den Klemmen fehlen die 24 V. Nach dem Neustart bewegt sich nichts
    von selbst, und die Steuerung ist wieder da (B-186, B-187). Nur das abgezogene Kabel zählt bei
    der Inbetriebnahme als Nachweis, also muss die Steuerung beides auseinanderhalten (B-421)."""
    with DriverRig(tmp_path) as mill:
        mill.make_ready()
        mill.current(AT_SPEED, True)
        mill.start_program("G21 G90\nM3 S24000\nG1 X60 F900\nM2\n")
        mill.wait(lambda: mill.place(0) > 5.0, "Achse fährt", 10.0)

        setattr(mill.world, fault, 1)
        time.sleep(0.4)
        place = mill.place(0)
        assert place < 15.0
        assert mill.world.outputs == 0
        mill.wait(lambda: mill.runtime.control_state == "failed", "Ausfall gemeldet", 5.0)
        failure = mill.runtime.control_failure
        assert failure is not None and failure.cause == cause

        setattr(mill.world, fault, 0)
        time.sleep(0.3)
        mill.restart()
        time.sleep(0.3)
        # Der Treiber schließt die Ausgänge wieder an und nimmt erst dann die alte Schrittrate weg.
        # Dazwischen kommen einzelne Schritte heraus, gemessen 0,5 bis 1,5 µm weit (ADR-0029).
        assert mill.place(0) == pytest.approx(place, abs=0.1)
        assert mill.activity in {"off", "estop"}
        mill.make_ready()
        mill.move("G53 G0 X20")
        assert mill.place(0) == pytest.approx(20.0, abs=0.1)


@pytest.mark.parametrize(
    ("answers_as", "fault", "cause"),
    [
        ("7i76e", "terminals_off", "Haben sie ihre eigenen 24 V?"),
        ("7i76e", "unplugged", "Unter 10.9.9.9 antwortet keine Karte."),
        ("7i95", None, "Es antwortet eine 7I95. Das Profil nennt eine andere Karte."),
        ("7i96s", None, "Es antwortet eine 7I96S. Das Profil nennt eine andere Karte."),
    ],
)
def test_a_failed_start_says_what_is_wrong(
    tmp_path: Path, answers_as: str, fault: str | None, cause: str
) -> None:
    """Sonst stand da die Liste aller Pins der Karte (B-202)."""
    mill = DriverRig(tmp_path, answers_as=answers_as)
    mill.switch_card_on()
    if fault is not None:
        setattr(mill.world, fault, 1)
    try:
        with pytest.raises(SimulatorStartupError) as error:
            mill.runtime.start()
        assert cause in str(error.value).splitlines()[0]
    finally:
        mill.runtime.stop()
