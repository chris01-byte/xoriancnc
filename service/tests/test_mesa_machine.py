"""P13: Eine Fräse mit nachgebildeter Mesa-Karte am echten LinuxCNC (ADR-0029).

Geprüft wird, was die erzeugte Verdrahtung wirklich tut. Mit einer echten Karte lief nichts davon.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from core.machine.release_chain import CARD_FAILED, CARD_SILENT
from core.simulator import linuxcnc_available
from tests import mesa_profiles
from tests.hal.mesa_rig import AT_SPEED, ESTOP, MesaRig
from tests.hal.observer import SPINDLE_OUTPUT, Observer
from tests.hal.rig import halcmd
from tests.mesa_profiles import BOARDS, closed

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

LONG_WAY = "G21 G90\nG1 X60 Y40 Z-15 F900\nM2\n"


@pytest.fixture
def mill(tmp_path: Path) -> Iterator[MesaRig]:
    """Die 7i76E mit allem, was sie überwachen kann, eingeschaltet und referenziert."""
    with MesaRig(tmp_path) as mill:
        mill.make_ready()
        yield mill


@pytest.mark.parametrize("board", BOARDS)
def test_every_card_starts_homes_and_drives(tmp_path: Path, board: str) -> None:
    """Das Generat lädt unverändert, und die Achsen stehen danach, wo die Anzeige sie zeigt."""
    with MesaRig(tmp_path, board) as mill:
        mill.wait(lambda: mill.release["drives"] is True, "Antriebe ohne Störung", 2.0)
        assert mill.release["card"] is True
        mill.make_ready()
        assert [mill.place(joint) for joint in range(3)] == pytest.approx([0, 0, 0], abs=0.05)
        mill.move("G53 G1 X20 Y10 Z-3 F1500")
        assert [mill.place(joint) for joint in range(3)] == pytest.approx([20, 10, -3], abs=0.02)
        assert (mill.release["granted"], mill.io["estop_feedback"]) == (True, True)


@pytest.mark.parametrize("board", BOARDS)
def test_a_dry_run_holds_z_behind_every_card(tmp_path: Path, board: str) -> None:
    """# SAFETY: P13, auch mit einem Not-Aus mitten im Lauf. Danach glaubt LinuxCNC wieder, was der
    Antrieb meldet, und nichts springt (ADR-0032)."""
    with MesaRig(tmp_path, board) as mill:
        mill.make_ready()
        mill.move("G53 G0 X10 Y10 Z-12")
        mill.load_program("M3 S6000\nM8\nG0 X20 Y20 Z-20\nG1 X60 F900\nM2\n")
        mill.accept("program.start", mode="z_locked")
        mill.wait(lambda: mill.machine["z_lock"] is not None, "gesperrt", 10.0)
        top = mill.place(2)
        assert top == pytest.approx(0.0, abs=0.01)
        mill.wait(lambda: mill.place(0) > 25.0, "X fährt, ohne auf die Spindel zu warten", 15.0)
        assert mill.place(2) == pytest.approx(top, abs=1e-6)
        assert float(halcmd("getp", "joint.2.pos-cmd")) == pytest.approx(-20.0, abs=0.01)
        assert halcmd("getp", "xorian-flood.and") == "FALSE"
        assert halcmd("getp", SPINDLE_OUTPUT) == "FALSE"

        mill.tear_wire(ESTOP)
        mill.until("estop", 5.0)
        mill.wait(lambda: halcmd("getp", "xorian-z-lock.or") == "FALSE", "frei", 1.0)
        assert mill.place(2) == pytest.approx(top, abs=1e-4)
        mill.tear_wire(ESTOP, torn=False)
        mill.accept("machine.enable")
        time.sleep(0.2)
        assert mill.place(2) == pytest.approx(top, abs=1e-4)
        mill.make_ready()


# ---- Was alle Achsen anhält ----------------------------------------------------------------------


def _stop_in_the_cut(mill: MesaRig, disturb: Callable[[], object]) -> None:
    """# SAFETY: Alle drei Achsen stehen gleich nach der Störung, an welcher es auch liegt."""
    mill.move("G53 G0 X10 Y10 Z-1")
    mill.start_program(LONG_WAY)
    mill.wait(lambda: mill.place(0) > 14.0, "Achse fährt")
    mill.runtime.drain_events()
    disturb()
    time.sleep(0.15)
    places = [mill.place(joint) for joint in range(3)]
    time.sleep(0.4)
    assert [mill.place(joint) for joint in range(3)] == pytest.approx(places, abs=0.001)
    assert places[0] < 25.0, "Das Programm lief erst zu Ende."


def _stands_after(mill: MesaRig, disturb: Callable[[], object]) -> list[str]:
    """Störe die Maschine mitten im Schnitt. Zurück kommen die Meldungen."""
    _stop_in_the_cut(mill, disturb)
    mill.wait(lambda: mill.activity in {"off", "estop"}, "ausgeschaltet", 5.0)
    return [str(event["message"]) for event in mill.events() if "message" in event]


def test_a_faulty_drive_stops_all_axes(mill: MesaRig) -> None:
    """# SAFETY: Meldet Y eine Störung, fährt X nicht allein weiter (B-21)."""
    messages = _stands_after(mill, lambda: mill.current(8, False))
    assert any(text == "joint 1 amplifier fault" for text in messages), messages
    assert mill.release["drives"] is False
    assert mill.io["drive_faults"] == {"x": False, "y": True, "z": False}

    answer = mill.request("machine.enable")
    assert answer.reason == "not_executed"
    assert answer.message == "Der Antrieb Y meldet eine Störung. Hat er Strom?"

    mill.current(8, True)
    mill.make_ready()


def test_a_faulty_spindle_stops_all_axes(mill: MesaRig) -> None:
    messages = _stands_after(mill, lambda: mill.current(14, False))
    assert any("Der Antrieb der Spindel meldet eine Störung" in text for text in messages), messages
    assert mill.io["spindle_fault"] is True


@pytest.mark.parametrize(
    ("disturbance", "cause"),
    [("bite-watchdog", CARD_FAILED), ("lose-packets", CARD_SILENT), ("cut-terminals", CARD_FAILED)],
)
def test_a_card_that_gives_up_stops_all_axes(mill: MesaRig, disturbance: str, cause: str) -> None:
    """# SAFETY: Danach geht es erst nach einem Neustart der Steuerung weiter, denn der Treiber
    spricht nicht mehr mit ihr. Was ihre Eingänge zeigen, ist von da an alt."""
    _stop_in_the_cut(mill, lambda: mill.disturb(disturbance))

    mill.wait(lambda: mill.runtime.control_state == "failed", "Ausfall gemeldet", 5.0)
    failure = mill.runtime.control_failure
    assert failure is not None and failure.cause == cause
    # Ohne Steuerung zeigt nichts mehr alte Werte.
    assert mill.io["limits"]["x"] == {"min": None, "max": None, "home": None}  # type: ignore[index]


def test_a_torn_wire_at_a_limit_switch_stops_all_axes(mill: MesaRig) -> None:
    """# SAFETY: Er sieht aus wie ein ausgelöster Schalter (B-46)."""
    messages = _stands_after(mill, lambda: mill.tear_wire(6))
    assert any(text == "joint 1 on limit switch error" for text in messages), messages
    limits = mill.io["limits"]
    assert isinstance(limits, dict) and limits["y"]["max"] is True


def test_a_torn_wire_at_the_estop_feedback_is_an_estop(mill: MesaRig) -> None:
    """# SAFETY: Die Steuerung hält ihn für gedrückt, bis der Draht wieder hält (B-46)."""
    _stands_after(mill, lambda: mill.tear_wire(ESTOP))
    mill.until("estop")
    assert mill.request("machine.enable").reason == "estop_active"
    mill.tear_wire(ESTOP, torn=False)
    mill.make_ready()


def test_starts_although_the_drives_have_no_power_yet(tmp_path: Path) -> None:
    """# SAFETY: Beim Einschalten des Rechners ist der Not-Aus noch gedrückt. Dass die Freigabekette
    abschaltet, beweist die Steuerung dann vor dem ersten Einschalten der Maschine."""
    with MesaRig(tmp_path) as mill:
        mill.current(8, False)
        mill.wait(lambda: mill.release["drives"] is False, "Störung", 2.0)
        assert "Antrieb Y" in str(mill.request("machine.enable").message)
        released: list[bool] = []
        mill.current(8, True)
        begun = time.monotonic()
        mill.accept("machine.enable")
        # Der Beweis braucht die Zeit, in der die Kette ohne Lebenszeichen abschaltet.
        assert time.monotonic() - begun > 0.6
        released.append(bool(mill.release["granted"]))
        assert released == [True]
        assert not [e for e in mill.events() if e.get("name") == "release_lost"]
        mill.accept("machine.disable")
        begun = time.monotonic()
        mill.accept("machine.enable")
        assert time.monotonic() - begun < 0.6


# ---- Referenzfahrt -------------------------------------------------------------------------------


def test_a_dead_reference_switch_ends_at_the_limit_switch(tmp_path: Path) -> None:
    """# SAFETY: Löst er nie aus, führe die Achse bis an ihren Anschlag. Der Endschalter liegt 4 mm
    hinter dem Verfahrweg und gilt auch während der Referenzfahrt (B-08)."""
    mill = MesaRig(tmp_path)
    mill.missing_switches = {"x-home"}
    with mill:
        mill.accept("machine.enable")
        mill.accept("axis.home", axis="x")
        mill.wait(lambda: mill.activity == "off", "ausgeschaltet", 10.0)
        assert mill.place(0) == pytest.approx(-4.0, abs=0.1)
        texts = [str(event.get("message")) for event in mill.events()]
        assert any("Sie hat einen Endschalter erreicht" in text for text in texts), texts
        assert mill.runtime.read_state().all_homed is False


def test_a_limit_switch_can_be_the_reference_switch(tmp_path: Path) -> None:
    """# SAFETY: Die Achse trifft ihn, ohne dass die Maschine ausgeht. Danach zählt er wieder."""
    with MesaRig(tmp_path, axes__x__switches__home=closed(1)) as mill:
        mill.make_ready()
        assert mill.place(0) == pytest.approx(0.0, abs=0.05)
        assert halcmd("getp", "joint.0.neg-lim-sw-in") == "FALSE"
        mill.tear_wire(1)
        mill.wait(lambda: mill.activity == "off", "ausgeschaltet", 5.0)


def test_a_shared_switch_shows_again_after_an_estop(tmp_path: Path) -> None:
    """X steht beim Referenzieren auf ihrem End- und Referenzschalter, und jemand drückt den
    Not-Aus. Der Dialog bot das Wegfahren an, und der Service lehnte es jedes Mal ab (B-212)."""
    with MesaRig(tmp_path, axes__x__switches__home=closed(1)) as mill:
        mill.wait(lambda: mill.release["drives"] is True, "Antriebe ohne Störung", 2.0)
        mill.accept("machine.enable")
        mill.accept("axis.home", axis="x")
        mill.wait(lambda: halcmd("getp", "joint.0.home-sw-in") == "TRUE", "auf dem Schalter", 10.0)
        mill.tear_wire(ESTOP)
        mill.until("estop", 5.0)
        mill.tear_wire(ESTOP, torn=False)
        time.sleep(0.3)
        limits = mill.io["limits"]
        assert isinstance(limits, dict)
        assert limits["x"]["min"] is True

        mill.leave_limit("x", "plus")
        mill.until("idle", 10.0)

        assert halcmd("getp", "joint.0.neg-lim-sw-in") == "FALSE"


def test_the_other_limits_count_while_an_axis_shares_hers(tmp_path: Path) -> None:
    """# SAFETY: Ausgeblendet ist nur der eine Schalter, und nur bei dieser Achse."""
    with MesaRig(tmp_path, axes__x__switches__home=closed(1)) as mill:
        mill.accept("machine.enable")
        mill.accept("axis.home", axis="x")
        mill.wait(lambda: mill.activity == "homing", "Referenzfahrt", 5.0)
        mill.tear_wire(2)
        mill.wait(lambda: mill.activity == "off", "ausgeschaltet", 5.0)
        assert mill.runtime.read_state().all_homed is False


def test_a_reference_by_hand_moves_nothing(tmp_path: Path) -> None:
    """Die Achse gilt als referenziert, wo sie steht, und die anderen suchen ihre Schalter."""
    changes: dict[str, object] = {
        "axes__y__homing": {"method": "manual", "at_mm": 12.5},
        "axes__y__switches__home": None,
    }
    with MesaRig(tmp_path, **changes) as mill:
        before = mill.place(1)
        mill.make_ready()
        assert mill.place(1) == pytest.approx(before, abs=0.001)
        position = mill.machine["position"]
        assert isinstance(position, dict)
        assert position["machine"]["y"] == pytest.approx(12.5, abs=0.01)
        mill.move("G53 G1 Y14.5 F600")
        assert mill.place(1) == pytest.approx(before + 2.0, abs=0.01)


@pytest.mark.parametrize("by_hand", ["xy", "xyz"])
def test_a_second_reference_by_hand_counts_for_every_axis(tmp_path: Path, by_hand: str) -> None:
    """# SAFETY: LinuxCNC lehnte alle nach der ersten ab, und sie behielten still ihre alte Stelle.
    Die Anzeige sagte 0 / 2 / -2 statt 0 / 0 / 0 (B-210)."""
    changes: dict[str, object] = {"probe": None}
    for name in by_hand:
        changes[f"axes__{name}__homing"] = {"method": "manual", "at_mm": 0}
        changes[f"axes__{name}__switches__home"] = None
    with MesaRig(tmp_path, **changes) as mill:
        mill.make_ready()
        mill.move("G53 G1 X1 Y2 Z-2 F600")
        mill.events()

        mill.accept("axis.home", axis="all")
        mill.wait(
            lambda: mill.activity == "homing", "Referenzfahrt", 2.0
        ) if by_hand == "xy" else None
        mill.until("idle", 20.0)

        position = mill.machine["position"]
        assert isinstance(position, dict)
        places = [position["machine"][name] for name in by_hand]
        assert places == pytest.approx([0.0] * len(by_hand), abs=0.01)
        assert mill.runtime.read_state().all_homed
        assert mill.events() == []


# ---- Spindel -------------------------------------------------------------------------------------

_CUT = "G21 G90\nM3 S12000\nG1 X30 F1200\nM5\nM2\n"


def test_the_feed_waits_until_the_drive_reports_the_speed(mill: MesaRig) -> None:
    """# SAFETY: Sonst beginnt der Schnitt mit einer Spindel, die noch hochläuft oder steht."""
    mill.move("G53 G0 X10")
    mill.start_program(_CUT)
    mill.wait(lambda: mill.output("7i76.0.0.spinena"), "Spindel ein", 5.0)
    time.sleep(1.0)
    assert mill.place(0) == pytest.approx(10.0, abs=0.01)
    assert mill.io["spindle_at_speed"] is False
    assert float(halcmd("getp", "hm2_7i76e.0.7i76.0.0.spinout")) == 12000.0
    mill.current(AT_SPEED, True)
    mill.wait(lambda: mill.place(0) > 11.0, "Vorschub", 5.0)
    mill.until("idle", 10.0)
    assert not mill.output("7i76.0.0.spinena")

    # SAFETY: Meldet er noch die Drehzahl von eben, zählt die gerechnete Zeit (B-200).
    mill.move("G53 G0 X10")
    mill.start_program(_CUT)
    mill.wait(lambda: mill.output("7i76.0.0.spinena"), "Spindel ein", 5.0)
    assert 0.8 < _waits(mill, 10.0) < 1.6
    mill.until("idle", 10.0)


def _waits(mill: MesaRig, x_mm: float) -> float:
    """Miss, wie lange X von jetzt an noch an dieser Stelle steht."""
    begun = time.monotonic()
    mill.wait(lambda: mill.place(0) > x_mm + 0.02, "Vorschub", 8.0)
    return time.monotonic() - begun


def test_without_a_signal_the_feed_waits_for_the_calculated_time(tmp_path: Path) -> None:
    """Von 0 auf 24000 in 2 s, auf 12000 also in 1 s.

    # SAFETY: Beim Umkehren sind es 2 s, sonst schneidet sie, bevor sie wieder dreht (B-196).
    """
    with MesaRig(tmp_path, spindle__at_speed=None) as mill:
        mill.make_ready()
        mill.move("G53 G0 X10")
        mill.start_program("G21 G90\nM3 S12000\nG1 X12 F600\nM4\nG1 X14 F600\nM5\nM2\n")
        mill.wait(lambda: mill.output("7i76.0.0.spinena"), "Spindel ein", 5.0)
        assert 0.8 < _waits(mill, 10.0) < 1.6
        mill.wait(lambda: mill.output("7i76.0.0.spindir"), "links herum", 5.0)
        assert 1.8 < _waits(mill, 12.0) < 2.6
        mill.until("idle", 10.0)


def test_a_spindle_without_a_speed_holds_the_feed_back(tmp_path: Path) -> None:
    """# SAFETY: „M3 S0“ lehnt schon der Service ab. Kommt es doch durch, weil LinuxCNC die Zahl
    erst ausrechnet, steht in dieser Zeile wenigstens der Vorschub (B-197). Danach ist die Spindel
    wieder aus und nicht nur ohne Drehzahl: Sonst liefe sie an, sobald jemand ein S eingibt
    (B-268)."""
    with MesaRig(tmp_path, spindle__at_speed=None) as mill:
        mill.make_ready()
        x = mill.place(0)
        mill.accept("mdi.execute", line=f"M3 S[0] G53 G1 X{x + 5:.3f} F600")
        time.sleep(1.5)
        assert mill.place(0) == pytest.approx(x, abs=0.01)
        assert not mill.output("7i76.0.0.spinena")
        mill.accept("program.stop")
        mill.until("idle")
        mill.events()

        mill.accept("mdi.execute", line="M3 S[0]")
        mill.until("idle")
        (event,) = mill.events()
        assert "Die Spindel ist wieder aus" in str(event["message"])
        mill.accept("mdi.execute", line="S8000")
        time.sleep(0.5)
        assert not mill.output("7i76.0.0.spinena")


def test_a_relay_always_takes_the_whole_time(tmp_path: Path) -> None:
    """# SAFETY: Mit S100 begann der Vorschub nach 35 ms statt nach 1 s (B-197)."""
    relay: dict[str, object] = {"spindle__output": "on_off", "spindle__step_dir": None}
    with MesaRig(tmp_path, "7i95", spindle__at_speed=None, spindle__spinup_s=1, **relay) as mill:
        mill.make_ready()
        mill.move("G53 G0 X10")
        mill.start_program(_CUT.replace("S12000", "S100"))
        mill.wait(lambda: mill.output("ssr.00.out-00"), "Spindel ein", 5.0)
        assert 0.8 < _waits(mill, 10.0) < 1.6
        mill.until("idle", 10.0)
        mill.wait(lambda: not mill.output("ssr.00.out-00"), "Spindel aus", 5.0)

        # Das S ändert hier nichts. Also genügt auch nach einem Lauf ein M3 (B-238).
        mill.wait(lambda: mill.runtime.basis().rpm_word == 24000.0, "die einzige Drehzahl", 5.0)
        mill.accept("mdi.execute", line="M3")
        mill.wait(lambda: mill.output("ssr.00.out-00"), "Spindel ein", 5.0)


def test_a_spindle_driven_by_steps_ramps_up(tmp_path: Path) -> None:
    with MesaRig(tmp_path, "7i95", spindle__at_speed=None) as mill:
        mill.make_ready()
        mill.move("G53 G0 X10")
        mill.start_program(_CUT)
        channel = "hm2_7i95.0.stepgen.03"
        mill.wait(lambda: mill.output("ssr.00.out-00"), "Spindel ein", 5.0)
        assert mill.output("stepgen.03.enable")
        mill.wait(lambda: mill.place(0) > 10.02, "Vorschub", 5.0)
        # 12000 U/min sind 200 Umdrehungen je Sekunde.
        assert float(halcmd("getp", f"{channel}.velocity-fb")) == pytest.approx(200.0, abs=6.0)
        mill.until("idle", 10.0)
        assert not mill.output("stepgen.03.enable")

        # SAFETY: Nach einem kurzen Halt beginnt der Schrittkanal wieder bei null (B-196).
        mill.move("G53 G0 X10")
        mill.start_program(_CUT.replace("G1", "G1 X12 F600\nM5\nG4 P0.3\nM3\nG1", 1))
        mill.wait(lambda: mill.place(0) > 11.9, "Vorschub", 5.0)
        mill.wait(lambda: not mill.output("stepgen.03.enable"), "Spindel aus", 5.0)
        mill.wait(lambda: mill.output("stepgen.03.enable"), "Spindel ein", 5.0)
        assert 0.8 < _waits(mill, 12.0) < 1.6
        mill.until("idle", 10.0)


def test_the_spindle_goes_off_with_the_release(mill: MesaRig) -> None:
    """# SAFETY: Fällt ein Antrieb aus, steht auch die Spindel nicht unter Strom."""
    mill.current(AT_SPEED, True)
    mill.move("G53 G0 X10")
    mill.start_program(_CUT.replace("X30", "X60"))
    mill.wait(lambda: mill.place(0) > 12.0, "Vorschub", 5.0)
    mill.current(4, False)
    mill.wait(lambda: not mill.output("7i76.0.0.spinena"), "Spindel aus", 0.5)


# So weit liest LinuxCNC nicht voraus. Drückt jemand „Stopp“, kennt es das M5 am Ende noch nicht.
_LONG = "".join(f"G1 X{10 + number % 2} F600\n" for number in range(4000)) + "M5\nM2\n"


@pytest.mark.parametrize(
    ("beginning", "stopped_in"),
    [
        ("M3 S12000\nG1 X12 F600\n", "program"),
        # Sie steht, weil jemand von Hand etwas richtet. Er drückt „Stopp“, und sie läuft an.
        ("M3 S12000\nG1 X12 F600\nM5\nM0\nM3\n", "program_paused"),
        ("S12000\nG1 X60 F600\nM3\n", "program"),
    ],
    ids=["in the cut", "in a pause", "on the way"],
)
def test_after_a_stop_the_spindle_stands(tmp_path: Path, beginning: str, stopped_in: str) -> None:
    """# SAFETY: LinuxCNC nennt nach jedem Abbruch noch einmal die Drehzahl, mit der Richtung aus
    einem M3, das es schon gelesen hat. Kurze Programme zeigen es nicht (B-207)."""
    with MesaRig(tmp_path, spindle__at_speed=None) as mill:
        mill.make_ready()
        with Observer(tmp_path / "samples.jsonl") as observer:
            mill.start_program(f"G21 G90\n{beginning}{_LONG}")
            mill.wait(lambda: mill.place(0) > 5.0, "Achse fährt", 10.0)
            mill.until(stopped_in, 5.0)
            time.sleep(0.5)

            mill.accept("program.stop")
            mill.until("idle", 5.0)
            stopped_at = time.monotonic()
            time.sleep(1.0)
            shown = mill.machine["spindle"]
            assert (shown["direction"], shown["rpm_set"]) == ("stopped", 0.0)
            # Auch eine Drehzahl allein setzt sie nicht in Gang.
            mill.accept("mdi.execute", line="S8000")
            time.sleep(0.5)
            later = [s for s in observer.samples() if s.time >= stopped_at]
        assert len(later) > 100
        assert not any(sample.pins[SPINDLE_OUTPUT] for sample in later)


@pytest.mark.parametrize("ended_by", ["stop", "estop", "end"])
def test_after_a_program_no_speed_applies(tmp_path: Path, ended_by: str) -> None:
    """# SAFETY: „M3“ allein ließ den großen Fräser so schnell laufen wie den kleinen: aus dem
    Programm davor oder aus einer Zeile, die LinuxCNC schon gelesen hatte (B-225)."""
    with MesaRig(tmp_path, spindle__at_speed=None, spindle__spinup_s=4) as mill:
        mill.make_ready()
        mill.start_program("G21 G90\nM3 S18000\nM70\nG0 X12\nM5\nM2\n")
        mill.until("idle", 10.0)
        if ended_by == "stop":
            mill.start_program("G21 G90\nG0 X14\nG0 X10\nM3 S6000\nG1 X30 F900\nM5\nM2\n")
            mill.wait(lambda: mill.output("7i76.0.0.spinena"), "Spindel ein", 5.0)
            mill.accept("program.stop")
        elif ended_by == "estop":
            mill.start_program("G21 G90\nM3 S6000\nG1 X60 F600\nM5\nM0\nM3 S24000\nG1 X0\nM2\n")
            mill.wait(lambda: mill.place(0) > 13.0, "Vorschub", 10.0)
            mill.current(ESTOP, False)
            mill.until("estop", 5.0)
            mill.current(ESTOP, True)
            mill.make_ready()
        mill.until("idle", 10.0)
        mill.wait(lambda: mill.runtime.basis().rpm_word == 0.0, "keine Drehzahl", 5.0)

        # Was M70 sich im ersten Programm gemerkt hat, überlebt es nicht (B-236).
        assert "Cannot restore" in str(mill.request("mdi.execute", line="M72").message)
        mill.until("idle", 5.0)
        # Der Vorschub wartet nicht auf eine Spindel, die aus ist (B-240).
        x = mill.place(0)
        mill.accept("mdi.execute", line=f"G53 G1 X{x + 5:.3f} F1200")
        assert _waits(mill, x) < 1.0
        mill.until("idle", 5.0)

        # Der Service lehnt es jetzt ab. Käme es doch durch, stünde die Spindel.
        mill.accept("mdi.execute", line="M3")
        time.sleep(0.5)
        assert not mill.output("7i76.0.0.spinena")
        mill.accept("mdi.execute", line="M3 S6000")
        mill.wait(lambda: mill.output("7i76.0.0.spinena"), "Spindel ein", 5.0)
        assert float(halcmd("getp", "hm2_7i76e.0.7i76.0.0.spinout")) == 6000.0

        # Ebenso, wenn sie jemand von Hand eingeschaltet hat und anhält.
        mill.accept("program.stop")
        mill.wait(lambda: not mill.output("7i76.0.0.spinena"), "Spindel aus", 5.0)
        mill.wait(lambda: mill.runtime.basis().rpm_word == 0.0, "keine Drehzahl", 5.0)
        mill.accept("mdi.execute", line="S8000")
        time.sleep(0.5)
        assert not mill.output("7i76.0.0.spinena")


def test_a_line_without_the_spindle_waits_for_no_report(mill: MesaRig) -> None:
    """Der Umrichter meldet im Stand nichts, und LinuxCNC merkt sich das Warten über M5 und
    „Stopp“ hinweg. X stand ohne Ende da (B-209)."""
    mill.make_ready()
    mill.current(AT_SPEED, True)
    mill.start_program(_CUT)
    mill.wait(lambda: mill.place(0) > 2.0, "Achse fährt", 10.0)
    mill.accept("program.stop")
    mill.current(AT_SPEED, False)
    mill.until("idle", 5.0)

    mill.move("G53 G1 X40 F1200")

    assert mill.place(0) == pytest.approx(40.0, abs=0.1)


def test_an_estop_while_the_feed_waits_leaves_nothing_behind(mill: MesaRig) -> None:
    """LinuxCNC merkt sich das Warten auch über das Ausschalten hinweg und meldet es bei der
    nächsten Fahrt wie einen Fehler. Die brach dann nach 0,3 mm ab (B-219)."""
    mill.move("G53 G0 X10")
    mill.start_program(_CUT)
    mill.wait(lambda: mill.output("7i76.0.0.spinena"), "Spindel ein", 5.0)
    time.sleep(0.5)
    mill.current(ESTOP, False)
    mill.until("estop", 5.0)
    mill.current(ESTOP, True)
    mill.make_ready()

    mill.move("G53 G1 X40 F1200")

    assert mill.place(0) == pytest.approx(40.0, abs=0.1)


# ---- Weg vom Endschalter -------------------------------------------------------------------------


def _stands_on_her_limit(directory: Path, **changes: object) -> MesaRig:
    """X ist über ihren toten Referenzschalter hinaus auf den Endschalter gefahren."""
    mill = MesaRig(directory, **changes)
    mill.start_mm = [-4.5, 5.0, -5.0]
    return mill


def test_an_axis_leaves_her_limit_switch(tmp_path: Path) -> None:
    """# SAFETY: Nur weg vom Schalter, langsam und 5 mm. Bisher kam sie nur von Hand weg."""
    with _stands_on_her_limit(tmp_path) as mill:
        mill.wait(lambda: mill.release["drives"] is True, "Antriebe ohne Störung", 2.0)
        wrong = mill.request("axis.leave_limit", axis="x", direction="minus")
        assert (wrong.reason, mill.place(0)) == ("limit_violation", pytest.approx(-4.5))
        assert mill.request("axis.leave_limit", axis="y", direction="plus").reason == (
            "not_available"
        )

        refused = mill.request("machine.enable")
        assert refused.message == (
            "Endschalter ausgelöst: Achse X. Bitte zuerst von dort wegfahren."
        )
        mill.leave_limit("x", "plus")
        mill.until("idle", 10.0)

        assert mill.place(0) == pytest.approx(0.5, abs=0.05)
        assert mill.runtime.read_state().all_homed is False
        # Danach zählt der Schalter wieder.
        mill.tear_wire(2)
        mill.wait(lambda: mill.activity == "off", "ausgeschaltet", 5.0)


@pytest.mark.parametrize("motion", ["jog", "mdi", "program"])
def test_an_axis_leaves_her_limit_switch_in_the_middle_of_the_work(
    tmp_path: Path, motion: str
) -> None:
    """# SAFETY: Nach der Referenzfahrt aller Achsen ging es nie: Die Achse stand, die Maschine war
    an, und LinuxCNC achtete nicht auf den ausgelösten Schalter (B-190)."""
    mill = MesaRig(tmp_path)
    mill.moved_switches = {"x-max": 50.0}
    with mill:
        mill.make_ready()
        mill.move("G53 G1 X48 F2500")
        if motion == "jog":
            mill.start_jog("x", "plus", 600.0)
        elif motion == "mdi":
            mill.accept("mdi.execute", line="G53 G1 X60 F600")
        else:
            mill.start_program("G21 G90\nG53 G1 X60 F600\nM2\n")
        mill.wait(lambda: mill.activity == "off", "ausgeschaltet", 8.0)
        stands_at = mill.place(0)
        mill.events()

        mill.leave_limit("x", "minus")
        mill.until("idle", 10.0)

        assert mill.place(0) == pytest.approx(stands_at - 5.0, abs=0.05)
        assert [event["message"] for event in mill.events() if event["severity"] == "error"] == []
        mill.tear_wire(2)
        mill.wait(lambda: mill.activity == "off", "ausgeschaltet", 5.0)


def test_limit_switches_of_several_axes_on_one_input(tmp_path: Path) -> None:
    """# SAFETY: Die oberen von X, Y und Z hängen in Reihe, und nur X steht darauf. Der Service weiß
    nicht, wer es ist. Wer Z wählt, fährt sie deshalb nur 1 mm weit, nicht 5."""
    in_series = {f"axes__{axis}__switches__max": closed(2) for axis in "xyz"}
    mill = MesaRig(tmp_path, **in_series)
    mill.start_mm = [404.5, 5.0, -5.0]
    with mill:
        # Im Modell sitzt an diesem Eingang der Schalter von Z. Also trennt ihn hier der Draht.
        mill.tear_wire(2)
        mill.wait(lambda: mill.release["drives"] is True, "Antriebe ohne Störung", 2.0)
        mill.wait(lambda: halcmd("getp", "joint.2.pos-lim-sw-in") == "TRUE", "ausgelöst", 2.0)
        before = mill.place(2)

        mill.leave_limit("z", "minus")
        texts: list[str] = []

        def says_so() -> bool:
            texts.extend(str(event.get("message")) for event in mill.events())
            return any("welche Achse darauf steht" in text for text in texts)

        mill.wait(says_so, "die Meldung", 5.0)
        assert mill.place(2) == pytest.approx(before - 1.0, abs=0.05)
        mill.wait(lambda: mill.activity == "off", "ausgeschaltet", 2.0)


@pytest.mark.parametrize("delay", [0.15, 0.4, 0.9])
def test_after_a_stop_no_axis_counts_as_referenced_by_hand(tmp_path: Path, delay: float) -> None:
    """# SAFETY: LinuxCNC beginnt nach einem Abbruch die nächste Nummer der Referenzfahrt. Wer
    anhielt, weil X nicht an ihrer Marke stand, bekam genau diese Referenz (B-191)."""
    changes: dict[str, object] = {}
    for axis in "xy":
        changes[f"axes__{axis}__homing"] = {"method": "manual", "at_mm": 0.0}
        changes[f"axes__{axis}__switches__home"] = None
    with MesaRig(tmp_path, **changes) as mill:
        mill.accept("machine.enable")
        mill.accept("axis.home", axis="all")
        time.sleep(delay)
        mill.accept("program.stop")
        time.sleep(0.8)
        assert mill.runtime.read_state().homed == {"x": False, "y": False, "z": False}
        # Danach geht es ganz normal.
        mill.accept("axis.home", axis="all")
        mill.until("idle", 30.0)
        assert mill.runtime.read_state().all_homed


def test_a_way_off_cut_short_leaves_no_limit_switch_unwatched(tmp_path: Path) -> None:
    """# SAFETY: LinuxCNC achtet erst nach dem nächsten Jog wieder auf ihn. Beginnt der nie, sorgt
    die Steuerung beim nächsten Einschalten dafür."""
    import linuxcnc

    with MesaRig(tmp_path) as mill:
        mill.wait(lambda: mill.release["drives"] is True, "Antriebe ohne Störung", 2.0)
        mill.tear_wire(2)
        mill.wait(lambda: halcmd("getp", "joint.0.pos-lim-sw-in") == "TRUE", "ausgelöst", 2.0)
        linuxcnc.command().override_limits()
        time.sleep(0.2)
        mill.tear_wire(2, torn=False)
        stat = linuxcnc.stat()
        stat.poll()
        assert stat.joint[0]["override_limits"]

        mill.accept("machine.enable")

        stat.poll()
        assert not stat.joint[0]["override_limits"]
        mill.tear_wire(2)
        mill.wait(lambda: mill.activity == "off", "ausgeschaltet", 5.0)


def test_a_stop_before_she_sets_off_switches_the_machine_off(mill: MesaRig) -> None:
    """# SAFETY: LinuxCNC achtet auf den Schalter erst am Ende der Fahrt wieder. Kam „Stopp“ davor,
    blieb die Maschine in 29 von 100 Versuchen an und übersah ihn (B-211)."""
    mill.accept("machine.disable")
    mill.tear_wire(1)
    mill.notice_limit("x")
    for delay in range(90, 190, 4):
        order = {"axis": "x", "direction": "plus", "is_proven": True}
        going = mill.runtime.request("axis.leave_limit", order)
        time.sleep(delay / 1000.0)
        mill.accept("program.stop")
        going.result(10.0)
        time.sleep(0.2)
        assert halcmd("getp", "motion.motion-enabled") == "FALSE", f"nach {delay} ms"


def test_with_both_ends_on_one_input_she_goes_one_millimetre(tmp_path: Path) -> None:
    """# SAFETY: Nur der Bediener weiß, an welchem Ende sie steht. Irrt er sich, ist es ein kleiner
    Schritt, und die Maschine geht wieder aus."""
    with _stands_on_her_limit(tmp_path, axes__x__switches__max=closed(1)) as mill:
        mill.wait(lambda: mill.release["drives"] is True, "Antriebe ohne Störung", 2.0)
        # Im Modell sitzt an diesem Eingang der Schalter bei plus. Also steht X hier dahinter.
        mill.tear_wire(1)
        mill.wait(lambda: halcmd("getp", "joint.0.neg-lim-sw-in") == "TRUE", "ausgelöst", 2.0)
        begun = mill.place(0)
        mill.leave_limit("x", "minus")
        texts: list[str] = []

        def says_so() -> bool:
            texts.extend(str(event.get("message")) for event in mill.events())
            return any("welche Achse darauf steht" in text for text in texts)

        mill.wait(says_so, "die Meldung", 10.0)
        assert mill.place(0) == pytest.approx(begun - 1.0, abs=0.05)
        mill.until("off", 5.0)


# ---- Taster --------------------------------------------------------------------------------------


def test_a_probe_shows_its_signal_before_it_searches(tmp_path: Path) -> None:
    """# SAFETY: Ohne Stecker sähe er immer frei aus, und Z drückte ihn in den Tisch (ADR-0031). Und
    mit ihm in der Spindel geht deren Ausgang an der Karte nie an."""
    entry = {"tool": 99, "pocket": 99, "type": "probe", "length_mm": 80.0, "diameter_mm": 4.0}
    tools = [{**entry, "comment": ""}]
    mill = MesaRig(tmp_path, tools=tools, probe=mesa_profiles.probe(closed(20)))
    mill.table_at_mm = -9.0
    motion = {"fast_mm_min": 600.0, "fine_mm_min": 60.0, "search_mm": 20.0, "retract_mm": 2.0}

    def state() -> dict[str, object]:
        return mill.runtime.snapshot()["probing"]["probe"]  # type: ignore[index,return-value]

    def is_free() -> bool:
        return mill.runtime.snapshot()["probing"]["touching"] is None  # type: ignore[index]

    with mill:
        mill.make_ready()
        mill.accept("tool.set_in_spindle", tool=99, length_mm=80.0)
        mill.until("idle")
        assert (state()["tripped"], state()["proven"]) == (False, False)
        refused = mill.request("probe.surface", motion=motion)
        assert refused.reason == "not_available"
        assert "Bitte einmal mit dem Finger antippen" in str(refused.message)
        # Beim Antippen unterbricht er den Strom, genau wie ein gezogener Stecker.
        mill.tear_wire(20)
        mill.wait(lambda: state()["tripped"] is True, "angetippt")
        mill.tear_wire(20, torn=False)
        mill.wait(lambda: state()["proven"] is True, "geprüft")
        # Kontakte prellen. Erst 50 ms nach dem Loslassen gilt er als frei, und vorher fährt nichts.
        mill.wait(is_free, "wieder frei")

        mill.move("G53 G0 Z-3")
        mill.accept("probe.surface", motion=motion)
        mill.until("idle", 20.0)
        machine = mill.runtime.machine
        assert machine is not None
        probing = machine["probing"]
        assert probing["failure"] is None  # type: ignore[index]
        (contact,) = probing["contacts"]  # type: ignore[index]
        assert contact["at"]["z"] == pytest.approx(-9.0, abs=0.1)
        assert mill.place(2) == pytest.approx(-7.0, abs=0.2)

        mill.request("mdi.execute", line="M3 S12000")
        seen = [mill.output("7i76.0.0.spinena") for _ in range(20)]
        mill.until("idle")
        assert not any(seen)
        mill.accept("tool.set_in_spindle", tool=0, length_mm=0.0)
        mill.until("idle")
        assert state()["proven"] is False, "Wer ihn herausnimmt, zieht auch sein Kabel."
        mill.move("M3 S12000")
        mill.wait(lambda: mill.output("7i76.0.0.spinena"), "Spindel ein", 5.0)
