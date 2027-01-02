"""Kommandos, Stopp-Leiter, Totmann und Programmlauf im Maschinenprozess (ADR-0025).

LinuxCNC ist hier nachgebildet. Dieselben Wege am echten LinuxCNC prüft ``test_motion.py``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Generator, Mapping
from dataclasses import replace
from itertools import product
from typing import cast

import pytest

from core.machine.offsets import Offsets, modes_of
from core.machine.process import EXIT_CONTROL_FAILED, EXIT_NOT_READY, TICK_SECONDS
from core.machine.release_chain import CARD_FAILED, CARD_SILENT
from core.machine.release_proof import ReleaseProof, UnprovenChainError
from core.state_machine import PROGRAM_START_CODES
from core.tool_data import ToolData, ToolsInUse, tool_documents
from tests.linuxcnc_double import (
    Block,
    CommandDouble,
    Dwell,
    End,
    Fault,
    Interpreter,
    LinuxCncDouble,
    Move,
    Spindle,
    Stop,
    ToolChange,
    ToolEntry,
    Travel,
)
from tests.machine_bench import PROGRAM, Bench

ON, RESET, OFF = LinuxCncDouble.STATE_ON, LinuxCncDouble.STATE_ESTOP_RESET, LinuxCncDouble.STATE_OFF
PART: list[Block] = [Move(1, 30.0), Dwell(2, 0.5), Move(3, 5.0)]
JOG = {"owner": "a", "axis": "x", "direction": "plus", "velocity_mm_min": 1500.0}
STEP = {"axis": "x", "direction": "plus", "distance_mm": 5.0, "velocity_mm_min": 600.0}


# ---- Einschalten ---------------------------------------------------------------------------------


def test_switching_on_arms_the_chain_first_and_answers_when_it_is_done() -> None:
    """# SAFETY: Erst Not-Aus zurücksetzen, dann Kette neu schärfen, zuletzt einschalten."""
    bench = Bench().ready()

    response = bench.request("machine.enable")

    assert response["status"] == "accepted"
    assert bench.activity == "idle"
    assert [call for call in bench.machine.calls if call[0] == "state"] == [
        ("state", RESET),
        ("state", ON),
    ]
    assert bench.chain.released
    assert bench.chain.arm_edges == [True]


def _started_without_power() -> Bench:
    """LinuxCNC startet, während der Not-Aus noch gedrückt ist: Kein Antrieb hat Strom."""
    bench = Bench()
    bench.chain.conditions = {"card": True, "drives": False}
    bench.chain.inputs = {"x-fault": False, "y-fault": True, "spindle-fault": True}
    return bench.ready()


def test_the_chain_is_proven_before_the_first_motion_if_not_at_the_start() -> None:
    """# SAFETY: Mit stromlosen Antrieben gibt sie nie frei. Dass sie wieder abschaltet, lässt sich
    beim Start dann nicht zeigen."""
    bench = _started_without_power()
    refused = bench.request("machine.enable")
    assert (refused["status"], refused["message"]) == (
        "rejected",
        "Der Antrieb Y oder der Antrieb der Spindel meldet eine Störung. Hat er Strom?",
    )

    bench.chain.conditions["drives"] = True
    begun = bench.clock.now
    assert bench.request("machine.enable")["status"] == "accepted"

    assert bench.activity == "idle"
    # Sie hat ohne Lebenszeichen gebremst und abgeschaltet, bevor LinuxCNC einschaltete.
    assert 0.4 < bench.clock.now - begun < 1.5
    assert bench.events("release_lost") == []
    bench.request("machine.disable")
    begun = bench.clock.now
    assert bench.request("machine.enable")["status"] == "accepted"
    assert bench.clock.now - begun < 0.4


@pytest.mark.parametrize(
    ("fault", "cause"),
    [
        ("no_brake", "bremst nicht ohne Lebenszeichen"),
        ("stays_on", "schaltet nicht ab ohne Lebenszeichen"),
        ("rearms", "schaltet sich selbst wieder ein"),
    ],
)
def test_a_chain_that_fails_its_late_proof_never_lets_anything_move(fault: str, cause: str) -> None:
    """# SAFETY: Genauso streng wie beim Start."""
    bench = _started_without_power()
    bench.chain.conditions["drives"] = True
    bench.chain.fault = fault

    for _ in range(2):
        answer = bench.request("machine.enable")
        assert (answer["status"], answer["message"]) == ("rejected", f"Die Freigabekette {cause}.")
    assert ("state", ON) not in bench.machine.calls


def test_a_fault_during_the_proof_proves_nothing() -> None:
    """# SAFETY: Der gestörte Antrieb nahm die Freigabe weg, nicht das fehlende Lebenszeichen. Mit
    überbrücktem Watchdog galt die Kette danach als bewiesen."""
    bench = _started_without_power()
    bench.chain.conditions["drives"] = True
    bench.chain.fault = "stays_on"
    bench.clock.after(0.45, lambda: bench.chain.conditions.update(drives=False))

    disturbed = bench.request("machine.enable")
    assert "meldet eine Störung. Hat er Strom?" in str(disturbed["message"])

    bench.chain.conditions["drives"] = True
    answer = bench.request("machine.enable")
    assert answer["message"] == "Die Freigabekette schaltet nicht ab ohne Lebenszeichen."
    assert ("state", ON) not in bench.machine.calls


def test_a_disturbed_proof_never_lets_the_machine_go_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """# SAFETY: Der Antrieb fiel nur kurz aus. Bewiesen ist trotzdem nichts."""
    bench = _started_without_power()
    bench.chain.conditions["drives"] = True

    def disturbed(_proof: ReleaseProof) -> Generator[None, None, bool]:
        yield
        return False

    with monkeypatch.context() as patched:
        patched.setattr(ReleaseProof, "complete", disturbed)
        answer = bench.request("machine.enable")

    assert "Beim Prüfen der Freigabekette fiel ein Antrieb kurz aus" in str(answer["message"])
    assert ("state", ON) not in bench.machine.calls
    bench.enabled()


@pytest.mark.parametrize("at", [0.05, 0.15, 0.3])
def test_a_fault_during_the_first_proof_only_puts_it_off(at: float) -> None:
    """Wer beim Start den Not-Aus drückt, soll danach nicht den Service neu starten müssen."""
    bench = Bench()
    bench.chain.conditions = {"card": True, "drives": True}
    bench.chain.inputs = {"x-fault": True}
    bench.clock.after(at, lambda: bench.chain.conditions.update(drives=False))
    bench.ready()

    bench.chain.conditions["drives"] = True
    begun = bench.clock.now
    assert bench.request("machine.enable")["status"] == "accepted"
    assert bench.clock.now - begun > 0.4


def test_a_fault_between_two_looks_is_no_failure_of_the_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Erst liest der Prozess die Antriebe, dann die Kette. Dazwischen kann einer ausfallen."""
    bench = Bench()
    bench.chain.conditions = {"card": True, "drives": True}

    def fails(_proof: ReleaseProof) -> Generator[None, None, None]:
        bench.chain.beat()
        yield
        bench.chain.conditions["drives"] = False
        raise UnprovenChainError("Die Freigabekette gibt nicht frei.")

    with monkeypatch.context() as patched:
        patched.setattr(ReleaseProof, "_steps", fails)
        bench.ready()

    bench.chain.conditions["drives"] = True
    bench.enabled()


def test_a_chain_that_ignores_a_fault_keeps_the_control_from_starting() -> None:
    """# SAFETY: Gibt sie trotz stromloser Antriebe frei, hielte sie auch später nichts an."""
    bench = Bench()
    bench.chain.conditions = {"card": True, "drives": False}
    bench.chain.fault = "ignores"

    assert bench.process.run(1) == EXIT_NOT_READY
    assert bench.failure() == "Die Freigabekette gibt trotz einer Störung frei."


@pytest.mark.parametrize("estop_chain_closed", [True, False])
@pytest.mark.parametrize("is_silent", [True, False])
def test_a_card_that_gave_up_is_a_failure_of_the_control(
    estop_chain_closed: bool, is_silent: bool
) -> None:
    """# SAFETY: Ihre Pins bleiben stehen, wie sie waren. Da stand „Not-Aus-Kette: geschlossen“ und
    „Antriebe: in Ordnung“, obwohl beides längst nicht mehr stimmte. Warum sie ausfiel, steht dabei:
    Ein verspäteter Takt galt sonst als abgezogenes Kabel (B-421)."""
    bench = Bench()
    bench.chain.conditions = {"card": True, "drives": True}
    bench.ready().homed()
    bench.chain.conditions["card"] = False
    bench.chain.card_is_silent = is_silent
    bench.chain.estop_chain_closed = estop_chain_closed
    shown = len(bench.sent("status"))
    beats = bench.chain.beats

    assert bench.run_until_exit() == EXIT_CONTROL_FAILED

    assert bench.failure() == (CARD_SILENT if is_silent else CARD_FAILED)
    assert ("Netzwerkkabel" in CARD_SILENT, "Netzwerkkabel" in CARD_FAILED) == (True, False)
    assert (len(bench.sent("status")), bench.chain.beats) == (shown, beats)


def test_the_start_waits_for_the_card() -> None:
    """Die 7i76E meldet ihre Klemmen erst nach einigen Takten."""
    bench = Bench()
    bench.chain.conditions = {"card": False, "drives": True}
    bench.clock.after(2.0, lambda: bench.chain.conditions.update(card=True))

    bench.run_for(5.0)

    assert (len(bench.sent("ready")), bench.events("control_failed")) == (1, [])


def test_without_an_answer_of_the_card_the_control_never_becomes_ready() -> None:
    bench = Bench()
    bench.chain.conditions = {"card": False, "drives": True}

    assert bench.process.run(1) == EXIT_NOT_READY
    assert CARD_FAILED in str(bench.failure())


def test_switching_on_twice_touches_nothing_not_even_a_running_program() -> None:
    bench = Bench().ready().homed().loaded(PART)
    bench.request("program.start")
    bench.machine.calls.clear()

    assert bench.request("machine.enable")["status"] == "accepted"
    assert bench.commands == []
    assert bench.request("program.pause")["status"] == "accepted"


def test_an_active_estop_is_the_reason_not_to_switch_on() -> None:
    """# SAFETY: Ein anstehender Not-Aus schärft weder die Kette, noch schaltet er ein."""
    bench = Bench().ready()
    bench.chain.estop_chain_closed = False

    response = bench.request("machine.enable")

    assert response["reason"] == "estop_active"
    assert response["message"] == "Der Not-Aus steht noch an."
    assert ("state", ON) not in bench.machine.calls
    assert not bench.chain.armed


def test_an_estop_that_returns_while_switching_on_is_named_as_the_cause() -> None:
    """LinuxCNC verlässt den Not-Aus kurz und fällt zurück, solange die Hardwarekette offen ist."""
    bench = Bench().ready()
    bench.machine.ignored = {f"state {ON}"}
    command = bench.send("machine.enable")
    bench.run_for(0.2)
    bench.chain.estop_chain_closed = False

    assert bench.answer(command)["reason"] == "estop_active"


def test_without_the_release_nothing_is_switched_on() -> None:
    """# SAFETY: Gibt die Kette nicht frei, bekommt LinuxCNC keinen Einschaltbefehl."""
    bench = Bench().ready()
    bench.chain.fault = "dead"

    response = bench.request("machine.enable")

    assert response["message"] == "Die Freigabekette gibt die Maschine nicht frei."
    assert ("state", ON) not in bench.machine.calls


def test_a_machine_that_does_not_switch_on_does_not_do_so_later() -> None:
    """# SAFETY: Als gescheitert gemeldet heißt: Sie geht auch danach nicht mehr von selbst an."""
    bench = Bench().ready()
    bench.machine.ignored = {f"state {ON}"}

    response = bench.request("machine.enable")

    assert response["message"] == "LinuxCNC hat die Maschine nicht eingeschaltet."
    assert [call for call in bench.machine.calls if call[0] == "state"][-1] == ("state", OFF)


def test_every_switching_on_voids_the_reference() -> None:
    """# SAFETY: Schaltet der Echtzeitteil selbst ab, behält LinuxCNC die Referenz (E8, B-20)."""
    bench = Bench().ready().homed()
    bench.clock.now += 0.4  # Der Maschinenprozess hing, die Freigabekette hat ausgelöst.
    bench.run_for(0.2)
    assert bench.activity == "off"
    assert bench.machine.homed[:3] == (1, 1, 1)
    assert bench.status["machine"]["homed"] == {"x": False, "y": False, "z": False}  # type: ignore[index]

    assert bench.request("machine.enable")["status"] == "accepted"

    assert bench.machine.homed[:3] == (0, 0, 0)
    assert bench.commands.index("unhome") < bench.machine.calls.index(("state", ON))
    assert bench.request("mdi.execute", line="G0 X10")["reason"] == "not_homed"


def test_a_reference_that_cannot_be_voided_keeps_the_machine_off() -> None:
    """# SAFETY: Sonst führe sie mit einer Lage, die nicht mehr stimmt."""
    bench = Bench().ready().homed()
    bench.clock.now += 0.4
    bench.run_for(0.2)
    bench.machine.ignored = {"unhome"}

    response = bench.request("machine.enable")

    assert response["message"] == "LinuxCNC verwirft die alte Referenz nicht."
    assert bench.activity == "off"


def test_a_joint_stuck_in_its_homing_does_not_keep_the_machine_off() -> None:
    """LinuxCNC verwarf dann keine einzige Referenz, und das Einschalten scheiterte jedes Mal."""
    bench = Bench().ready().homed()
    bench.clock.now += 0.4
    bench.run_for(0.2)
    bench.machine.axes[0].homed, bench.machine.stuck_in_homing = False, {0}

    assert bench.request("machine.enable")["status"] == "accepted"
    assert bench.machine.homed[:3] == (0, 0, 0)


def test_switches_on_again_right_after_a_late_tick() -> None:
    """# SAFETY: Das Scharfschalten muss im Echtzeitteil ankommen, auch wenn ein Takt hing."""
    bench = Bench().ready().enabled()
    bench.machine.takes["set_optional_stop"] = 0.5
    bench.run_for(0.6)
    bench.machine.takes.clear()
    bench.run_for(0.5)
    assert not bench.chain.released

    command = bench.send("machine.enable")
    # Die nächsten Takte folgen ohne Pause aufeinander, wie nach einem blockierenden Befehl.
    for _ in range(5):
        bench.process.tick()

    assert bench.answer(command)["status"] == "accepted"
    assert bench.chain.released


def test_a_released_chain_is_never_disarmed() -> None:
    """# SAFETY: Entschärft überwacht der Watchdog nichts. Dieser Zustand darf nie nötig sein."""
    bench = Bench().ready().enabled()
    bench.machine.lose_power(RESET)
    disarmed: list[bool] = []
    original = bench.chain.arm

    def note(active: bool) -> None:
        if not active and bench.chain.released:
            disarmed.append(True)
        original(active)

    bench.chain.arm = note  # type: ignore[method-assign]
    assert bench.request("machine.enable")["status"] == "accepted"
    assert disarmed == []


# ---- Ausschalten ---------------------------------------------------------------------------------


def test_switching_off_replaces_a_running_switching_on() -> None:
    """# SAFETY: Sonst schaltete dessen letzter Schritt nach dem „Aus" doch noch ein."""
    bench = Bench().ready()
    enabling = bench.send("machine.enable")
    bench.run_for(2 * TICK_SECONDS)
    assert ("state", ON) not in bench.machine.calls

    assert bench.request("machine.disable")["status"] == "accepted"
    bench.run_for(2.0)

    assert ("state", ON) not in bench.machine.calls
    replaced = bench.answer(enabling)
    assert replaced["reason"] == "not_executed"
    assert "Stopp oder Ausschalten" in str(replaced["message"])


@pytest.mark.parametrize("name", ["machine.disable", "program.stop"])
def test_stopping_never_comes_too_late(name: str) -> None:
    """# SAFETY: Jedes andere Kommando verfällt nach einem Hänger, Anhalten nie."""
    bench = _in_program()

    assert bench.request(name, age=5.0)["status"] == "accepted"
    assert _moves(bench) is False


def test_switching_off_brakes_first() -> None:
    """# SAFETY: Ohne Rampe verlöre eine schnelle Achse Schritte, und niemand bemerkte es."""
    bench = _in_program()
    speeds = _note_speed_at_off(bench)
    started = bench.clock.now

    assert bench.request("machine.disable")["status"] == "accepted"

    assert bench.activity == "off"
    assert speeds == [0.0]
    assert bench.clock.now - started < 0.4


def test_switching_off_waits_for_no_axis_that_keeps_moving() -> None:
    """# SAFETY: Wirkt der Abbruch nicht, folgt das Ausschalten nach einer halben Sekunde."""
    bench = _in_program()
    bench.machine.ignored = {"abort"}
    started = bench.clock.now

    assert bench.request("machine.disable")["status"] == "accepted"

    assert bench.activity == "off"
    assert bench.clock.now - started < 0.7


def test_the_release_goes_when_linuxcnc_ignores_switching_off() -> None:
    """# SAFETY: „Angenommen" heißt aus. Tut es LinuxCNC nicht, nimmt die Freigabekette den
    Achsen die Freigabe."""
    bench = Bench().ready().enabled()
    bench.machine.ignored = {f"state {OFF}"}

    response = bench.request("machine.disable")

    assert response["status"] == "rejected"
    assert response["message"] == "LinuxCNC hat die Maschine nicht ausgeschaltet."
    assert bench.failure() == response["message"]
    assert bench.run_until_exit() == EXIT_CONTROL_FAILED
    assert not bench.chain.released


def test_switching_off_costs_no_release() -> None:
    """LinuxCNC quittiert manches Kommando erst spät. Zwei davon in einem Takt lösten die
    Freigabekette aus, und der Bediener bekäme eine falsche Meldung."""
    bench = Bench().ready().enabled()
    bench.machine.takes = {"abort": 0.1, "state": 0.24}

    bench.request("machine.disable")
    bench.run_for(1.0)

    assert bench.activity == "off"
    assert bench.chain.released
    assert bench.events("release_lost") == []


# ---- Stopp-Leiter --------------------------------------------------------------------------------


def test_stop_ends_the_program_and_leaves_the_machine_ready() -> None:
    """Angenommen heißt: Alles steht, und das nächste Kommando ist sofort möglich (B-25)."""
    bench = _in_program()
    started = bench.clock.now

    assert bench.request("program.stop")["status"] == "accepted"

    assert bench.activity == "idle"
    assert bench.program["state"] == "aborted"
    assert bench.clock.now - started < 0.5
    assert bench.request("jog.start", **JOG)["status"] == "accepted"


def test_a_standing_axis_alone_does_not_mean_stopped() -> None:
    """# SAFETY: In einer Verweilzeit steht die Achse auch. Danach führe das Programm weiter."""
    bench = _in_program([Move(1, 5.0), Dwell(2, 3.0), Move(3, 200.0)])
    bench.run_for(0.8)
    assert not _moves(bench)
    bench.machine.ignored = {"abort"}

    bench.request("program.stop")
    bench.run_for(4.0)

    assert bench.activity == "off"
    assert bench.x == 5.0


def test_pressing_stop_again_and_again_does_not_hold_up_the_ladder() -> None:
    """# SAFETY: Begänne sie jedes Mal von vorn, käme das Ausschalten nie."""
    bench = _in_program()
    bench.machine.ignored = {"abort"}

    pressed = []
    for _ in range(8):
        pressed.append(bench.send("program.stop"))
        bench.run_for(0.1)

    assert bench.activity == "off"
    assert [bench.answer(command)["status"] for command in pressed] == ["accepted"] * 8


def test_switching_off_goes_further_than_a_running_stop() -> None:
    bench = _in_program()
    stop = bench.send("program.stop")
    bench.run_for(TICK_SECONDS)

    off, stop_again = bench.send("machine.disable"), bench.send("program.stop")

    # Auch der Erste hat bekommen, was er wollte. „Nicht ausgeführt" schickte ihn zum Not-Aus.
    for command in (off, stop, stop_again):
        assert bench.answer(command)["status"] == "accepted"
    assert bench.activity == "off"


@pytest.mark.parametrize(
    ("without_effect", "ends_as", "seconds"),
    [
        (set(), "idle", 0.2),
        ({f"jog {LinuxCncDouble.JOG_STOP}"}, "idle", 0.6),
        ({f"jog {LinuxCncDouble.JOG_STOP}", "abort"}, "off", 1.1),
        ({f"jog {LinuxCncDouble.JOG_STOP}", "abort", f"state {OFF}"}, None, 1.9),
    ],
)
def test_each_step_of_the_stop_ladder_is_checked(
    without_effect: set[str], ends_as: str | None, seconds: float
) -> None:
    """# SAFETY: Wirkt eine Stufe nicht, kommt die nächste von allein (B-12)."""
    bench = _in_jog()
    bench.machine.ignored = without_effect
    started = bench.clock.now

    assert bench.request("jog.stop", axis="x")["status"] == "accepted"
    while _moves(bench):
        bench.run_for(TICK_SECONDS)
        assert bench.clock.now - started < seconds

    bench.run_for(1.0)
    if ends_as is None:
        assert bench.failure() == "LinuxCNC hat die Maschine nicht ausgeschaltet."
        assert not bench.chain.released
    else:
        assert bench.activity == ends_as
    assert len(bench.events("sequence_failed")) == min(len(without_effect), 2)


def _step(bench: Bench) -> None:
    bench.request("jog.increment", **{**STEP, "distance_mm": 200.0})


def test_a_fast_axis_gets_the_time_it_needs_to_brake() -> None:
    """Sonst schaltete jeder Stopp aus voller Fahrt die Maschine aus."""
    bench = Bench().ready().homed()
    bench.request("jog.start", **{**JOG, "velocity_mm_min": 3000.0})
    bench.hold_jog(0.3)
    bench.request("jog.stop", axis="x")
    bench.run_until("idle", 0.5)
    assert "abort" not in bench.commands

    bench.loaded([Move(1, 300.0, speed=150.0)])
    bench.request("program.start")
    bench.run_for(0.3)
    assert bench.request("program.stop")["status"] == "accepted"
    assert bench.activity == "idle"
    assert bench.events("sequence_failed") == []


@pytest.mark.parametrize("motion", ["program", "mdi"])
@pytest.mark.parametrize("command", ["program.stop", "machine.disable"])
def test_a_stop_waits_as_long_as_the_machine_becomes_slower(motion: str, command: str) -> None:
    """# SAFETY: Auf Bögen bremst LinuxCNC nur mit einem Viertel der Beschleunigung.

    Als eine feste Zeit galt, schaltete die Maschine mitten im Bremsen aus. Schritte und Referenz
    waren weg (B-94).
    """
    bench = Bench().ready().homed()
    bench.machine.braking_share = 0.225
    MOTIONS[motion](bench)
    bench.run_for(0.3)
    bench.machine.axes[0].travel = replace(_travel(bench), speed=150.0)
    speeds = _note_speed_at_off(bench)

    assert bench.request(command)["status"] == "accepted"

    assert bench.activity == ("idle" if command == "program.stop" else "off")
    assert bench.events("sequence_failed") == []
    assert speeds == ([] if command == "program.stop" else [0.0])


def test_a_stop_while_speeding_up_is_not_taken_for_ignored() -> None:
    """# SAFETY: Bis der Abbruch ankommt, vergehen 0,06 s, und LinuxCNC beschleunigt noch. Bremst es
    danach schwach, liegt die Geschwindigkeit lange über der von vorher. Die Maschine schaltete dann
    mitten im Bremsen aus."""
    bench = _in_program()
    bench.machine.braking_share = 0.1
    bench.machine.takes = {"abort": 0.06}
    bench.machine.axes[0].travel = replace(_travel(bench), speeding_up=300.0)
    speeds = _note_speed_at_off(bench)

    assert bench.request("program.stop")["status"] == "accepted"

    assert (bench.activity, speeds) == ("idle", [])


def _travel(bench: Bench) -> Travel:
    travel = bench.machine.axes[0].travel
    assert travel is not None
    return travel


def test_becoming_slower_once_is_not_braking() -> None:
    """# SAFETY: Ein Programm bremst auch vor Ecken und fährt danach weiter."""
    bench = _in_program()
    bench.machine.ignored = {"abort"}
    stop = bench.send("program.stop")
    bench.run_for(0.2)
    bench.machine.axes[0].travel = replace(_travel(bench), speed=5.0)
    started = bench.clock.now

    assert bench.answer(stop)["status"] == "accepted"
    assert bench.activity == "off"
    assert bench.clock.now - started < 0.5


@pytest.mark.parametrize("share", [0.0, 0.04])
def test_what_does_not_really_brake_is_switched_off(share: float) -> None:
    """# SAFETY: So schwach bremst LinuxCNC nie. Dann wirkt der Abbruch nicht."""
    bench = _in_program()
    bench.machine.braking_share = share
    started = bench.clock.now

    assert bench.request("program.stop")["status"] == "accepted"

    assert bench.activity == "off"
    assert bench.clock.now - started < 0.7
    assert bench.events("sequence_failed") == [
        "Der Abbruch wirkt nicht, die Maschine wird ausgeschaltet."
    ]


MOTIONS: dict[str, Callable[[Bench], object]] = {
    "program": lambda bench: (bench.loaded([Move(1, 300.0)]), bench.request("program.start")),
    "jog": lambda bench: bench.request("jog.start", **JOG),
    "step": _step,
    "mdi": lambda bench: bench.request("mdi.execute", line="G1 X300 F1500"),
    "homing": lambda bench: bench.request("axis.home", axis="x"),
}


@pytest.mark.parametrize("motion", ["step", "mdi", "homing"])
def test_a_motion_cut_off_by_an_estop_is_never_reported_as_done(motion: str) -> None:
    """# SAFETY: Danach steht alles still. Das sähe sonst aus wie ein regulärer Abschluss."""
    bench = Bench().ready().homed()
    bench.machine.homing_seconds = 60.0
    MOTIONS[motion](bench)
    bench.run_for(0.2)

    bench.chain.estop_chain_closed = False
    bench.run_for(0.3)

    assert bench.activity == "estop"
    assert bench.events("sequence_failed") == ["Abgebrochen, die Maschine ging dabei aus."]


def test_the_first_fault_stays_the_reason_when_stopping_switches_the_machine_off() -> None:
    """Der Nocken war zu kurz. Da stand nur: „Abgebrochen, die Maschine ging dabei aus.“"""
    bench = Bench().ready().homed()
    bench.machine.homing_seconds = 60.0
    bench.request("axis.home", axis="x")
    # Nach diesem Fehler gilt die Achse für LinuxCNC weiter als in der Referenzfahrt.
    bench.machine.ignored = {"abort"}
    bench.machine.report("Home switch inactive before start of backoff move j=0")
    bench.clock.after(0.2, lambda: bench.machine.report("Cannot unhome while homing, joint 0"))
    bench.run_for(2.0)

    assert bench.activity == "off"
    not_stopped, reason = bench.events("sequence_failed")
    assert not_stopped == "Der Abbruch wirkt nicht, die Maschine wird ausgeschaltet."
    assert str(reason).startswith("Referenzfahrt der Achse X abgebrochen: Der Referenzschalter war")
    # Zuletzt steht der Grund da, denn die Meldungszeile zeigt die jüngste Störung.
    assert [event["name"] for event in bench.sent("event")] == [
        "sequence_failed",
        "linuxcnc_message",
        "sequence_failed",
    ]


def test_an_axis_homed_at_the_wrong_place_loses_her_reference() -> None:
    """# SAFETY: Ein loser Schalter löste zweimal aus. X galt als referenziert, 163 mm daneben."""
    bench = Bench().ready().enabled()
    bench.machine.mismeasured_mm = 3.8
    bench.request("axis.home", axis="x")
    bench.run_for(2.0)

    assert bench.activity == "off"
    [reason] = bench.events("sequence_failed")
    assert str(reason).startswith("Der Referenzschalter der Achse X löste an zwei Stellen aus")

    assert bench.request("machine.enable")["status"] == "accepted"
    bench.run_for(1.0)
    assert not bench.machine.axes[0].homed


# So meldet LinuxCNC eine einzige Fahrt über eine Grenze. Den Grund nennt nur die erste Zeile.
BEYOND_THE_LIMIT = (
    "Linear move on line {line} would exceed X's positive limit",
    "Linear move on line {line} would exceed joint 0's positive limit",
    "invalid params in linear command",
)


@pytest.mark.parametrize("ticks_between", [0, 1, 5, 60])
def test_the_reason_is_not_buried_under_its_echo(ticks_between: int) -> None:
    """Auf einem langsamen Rechner kommt das Ende davon später. Dann stand oben nur noch
    „invalid params in linear command“, und der Grund verschwand darunter."""
    bench = Bench().ready().homed()
    pending = bench.send("mdi.execute", line="G0 X9000")
    while ("mdi", "G0 X9000") not in bench.machine.calls:
        bench.run_for(TICK_SECONDS)
    for text in BEYOND_THE_LIMIT[1:]:
        bench.run_for(ticks_between * TICK_SECONDS)
        bench.machine.report(text.format(line=0))
    bench.run_for(3.0)

    assert "über die Grenze der Achse X hinaus" in str(bench.answer(pending)["message"])
    assert bench.events("linuxcnc_message") == []


@pytest.mark.parametrize("ticks_between", [0, 1, 5])
def test_a_program_that_leaves_the_range_says_so_once(ticks_between: int) -> None:
    bench = _in_program()
    for text in BEYOND_THE_LIMIT:
        bench.machine.report(text.format(line=3))
        bench.run_for(ticks_between * TICK_SECONDS)
    bench.machine.abort_everything()
    bench.run_for(3.0)

    assert bench.events("linuxcnc_message") == [BEYOND_THE_LIMIT[0].format(line=3)]
    assert len(bench.events("program_ended")) == 1


def test_an_echo_without_a_reason_is_said() -> None:
    """Geht der Grund verloren, bleibt es das Einzige, was der Bediener erfährt."""
    bench = Bench().ready().homed()
    bench.machine.report(BEYOND_THE_LIMIT[2])
    bench.run_for(1.0)

    assert bench.events("linuxcnc_message") == [BEYOND_THE_LIMIT[2]]


def test_who_tries_again_reads_the_reason_again() -> None:
    bench = Bench().ready().homed()
    for _ in range(2):
        bench.request("jog.start", **JOG)
        bench.machine.report("Can't jog joint 0 further past max soft limit.")
        bench.run_for(1.0)

    assert len(bench.events("linuxcnc_message")) == 2


def test_what_fails_after_the_first_fault_is_said_as_well() -> None:
    """Der erste Fehler ist der Grund. Dass LinuxCNC danach klemmt, steht trotzdem da."""
    bench = Bench().ready().homed()
    bench.request("mdi.execute", line="G1 X300 F1500")
    bench.run_for(0.2)
    bench.machine.ignored = {f"mode {LinuxCncDouble.MODE_MANUAL}"}
    bench.machine.report("Linear move on line 3 would exceed X's positive limit")
    bench.run_for(3.0)

    first, then = bench.events("sequence_failed")
    assert str(first).startswith("Zeile 3: Die Gerade führte über die Grenze der Achse X hinaus")
    assert then == "LinuxCNC wechselt die Betriebsart nicht."


OPERATIONS = ("jog", "abort", "state", "mode", "teleop_enable", "home", "mdi", "auto")


@pytest.mark.parametrize("how", ["ignored", "refused"])
@pytest.mark.parametrize(
    ("motion", "operation"), list(product(MOTIONS, OPERATIONS)), ids=lambda value: str(value)
)
def test_no_single_failure_keeps_the_machine_moving(motion: str, operation: str, how: str) -> None:
    """# SAFETY: Jedes Kommando darf einzeln scheitern oder verpuffen. Stopp hält trotzdem an."""
    bench = Bench().ready().homed()
    bench.machine.homing_seconds = 60.0
    MOTIONS[motion](bench)
    bench.run_for(0.2)
    assert _moves(bench)
    getattr(bench.machine, how).add(operation)

    bench.send("program.stop")
    bench.run_for(2.5)

    assert not _moves(bench)


@pytest.mark.parametrize("operation", OPERATIONS)
@pytest.mark.parametrize("motion", list(MOTIONS))
def test_a_motion_that_fails_at_its_beginning_ends_by_itself(motion: str, operation: str) -> None:
    """# SAFETY: Verpufft beim Beginn ein Kommando, bleibt nichts unbeobachtet in Fahrt."""
    bench = Bench().ready().homed()
    bench.machine.homing_seconds = 60.0
    bench.machine.programs[PROGRAM] = [Move(1, 300.0)]
    if motion == "program":
        bench.request("program.load", name="part.ngc", path=PROGRAM)
    bench.machine.ignored.add(operation)

    start = {
        "program": lambda: bench.send("program.start"),
        "jog": lambda: bench.send("jog.start", **JOG),
        "step": lambda: bench.send("jog.increment", **STEP),
        "mdi": lambda: bench.send("mdi.execute", line="G1 X300 F1500"),
        "homing": lambda: bench.send("axis.home", axis="x"),
    }[motion]
    command = start()
    bench.run_for(3.0)

    response = bench.answer(command)
    if response["status"] == "rejected":
        assert not _moves(bench)
    if motion == "jog":
        assert not _moves(bench), "der Totmann hat nicht angehalten"
    # Was noch fährt, hat LinuxCNC angenommen, und die Tätigkeit sagt es.
    assert _moves(bench) == (bench.activity in {"program", "moving", "homing"})


# ---- Totmann -------------------------------------------------------------------------------------


def test_a_jog_runs_only_while_it_is_renewed() -> None:
    """# SAFETY: Schweigt der Service, hält der Maschinenprozess nach 0,5 s an (B-11)."""
    bench = _in_jog()
    bench.hold_jog(2.0)
    assert bench.activity == "jogging"

    silent_since = bench.clock.now
    bench.run_until("idle", 2.0)

    assert bench.clock.now - silent_since < 0.8
    assert bench.events("deadman_stop") == [
        "Achse X angehalten: Der Jog wurde nicht mehr erneuert."
    ]


def test_a_late_renewal_never_starts_a_motion() -> None:
    """# SAFETY: Kommt die Verbindung wieder, während der Knopf noch gedrückt ist, bleibt die Achse
    stehen, bis jemand neu drückt."""
    bench = _in_jog()
    bench.run_until("idle", 2.0)
    stood_at = bench.x

    for _ in range(5):
        renewal = bench.request("jog.renew", owner="a", axis="x")
        assert renewal["reason"] == "jog_ended"
        bench.run_for(0.15)

    assert bench.x == stood_at


def test_a_renewal_that_waited_too_long_does_not_count() -> None:
    """# SAFETY: Die Frist läuft ab dem Absenden, nicht ab der Ankunft."""
    bench = _in_jog()
    bench.run_for(0.35)

    bench.send("jog.renew", owner="a", axis="x", age=0.4)
    bench.run_for(0.3)

    assert bench.events("deadman_stop")


def test_a_time_in_the_future_prolongs_no_deadline() -> None:
    """# SAFETY: Eine falsche Uhr im Service darf den Totmann nicht aushebeln."""
    bench = _in_jog()

    bench.send("jog.renew", owner="a", axis="x", age=-60.0)
    bench.run_for(0.7)

    assert bench.events("deadman_stop")


@pytest.mark.parametrize("why", ["end of travel", "brake of the chain"])
def test_a_jog_whose_axis_stands_is_over(why: str) -> None:
    """# SAFETY: Sonst liefe die Achse von selbst wieder an, sobald der Grund wegfällt."""
    bench = Bench().ready().homed()
    if why == "end of travel":
        bench.machine.limits[0] = (0.0, 5.0)
    bench.request("jog.start", **JOG)
    bench.run_for(0.1)
    assert _moves(bench)
    if why == "brake of the chain":
        bench.clock.pass_time(0.2)
    bench.hold_jog(1.0)

    assert bench.activity == "idle"
    assert bench.request("jog.renew", owner="a", axis="x")["reason"] == "jog_ended"
    assert bench.events("deadman_stop") == bench.events("sequence_failed") == []


def test_release_stops_the_axis_at_once() -> None:
    bench = _in_jog()
    started = bench.clock.now

    assert bench.request("jog.stop", axis="x")["status"] == "accepted"
    while _moves(bench):
        bench.run_for(TICK_SECONDS)

    assert bench.clock.now - started < 0.15
    assert bench.events("deadman_stop") == []


def test_only_the_same_operator_may_add_a_second_axis() -> None:
    bench = _in_jog()

    second = {**JOG, "axis": "y"}
    assert bench.request("jog.start", **{**second, "owner": "b"})["reason"] == "busy"
    assert bench.request("jog.start", **second)["status"] == "accepted"
    assert bench.request("jog.start", **second)["reason"] == "busy"
    assert bench.request("jog.renew", owner="b", axis="y")["reason"] == "jog_ended"


def test_a_lost_connection_ends_its_own_jogs_only() -> None:
    """# SAFETY: Der Service meldet das Ende einer Verbindung, bevor die Frist abläuft."""
    bench = _in_jog()

    bench.request("jog.stop", owner="b")
    bench.hold_jog(0.4)
    assert bench.activity == "jogging"

    bench.request("jog.stop", owner="a")
    bench.run_until("idle", 0.4)


def test_a_jog_command_that_fails_is_stopped_at_once() -> None:
    """# SAFETY: Vielleicht hat LinuxCNC es doch bekommen (B-12)."""
    bench = Bench().ready().homed()
    bench.machine.refused = {f"jog {LinuxCncDouble.JOG_CONTINUOUS}"}

    assert bench.request("jog.start", **JOG)["reason"] == "not_executed"

    assert bench.machine.calls[-1] == ("jog", LinuxCncDouble.JOG_STOP, False, 0)
    assert bench.request("jog.renew", owner="a", axis="x")["reason"] == "jog_ended"


@pytest.mark.parametrize("motion", ["held", "by_a_step", "off_a_limit"])
def test_the_release_chain_can_brake_every_jog(motion: str) -> None:
    """# SAFETY: Nach „M51 P0“ beachtet LinuxCNC ``jog-stop`` nicht. Ohne Lebenszeichen verlöre die
    Achse ihre Freigabe dann in voller Fahrt (B-198)."""
    bench = _on_a_limit(-4.5) if motion == "off_a_limit" else Bench().ready().homed()
    before = len(bench.machine.calls)
    bench.machine.spindle_override_enabled = False

    if motion == "held":
        bench.request("jog.start", **JOG)
    elif motion == "by_a_step":
        bench.request("jog.increment", **STEP)
    else:
        bench.request("axis.leave_limit", axis="x", direction="plus")

    names = [name for name, *_ in bench.machine.calls[before:]]
    assert names[names.index("jog") - 1] == "set_spindle_override"
    assert bench.machine.spindle_override_enabled


def test_a_jog_needs_no_second_command_while_the_override_is_on() -> None:
    bench = _in_jog()
    assert not any(name == "set_spindle_override" for name, *_ in bench.machine.calls)


def test_a_refused_jog_stop_is_followed_by_an_abort() -> None:
    """# SAFETY: Das Loslassen gilt trotzdem. Weiter geht es mit der nächsten Stufe (B-12)."""
    bench = _in_jog()
    bench.machine.refused = {f"jog {LinuxCncDouble.JOG_STOP}"}

    assert bench.request("jog.stop", axis="x")["status"] == "accepted"
    bench.run_until("idle", 1.0)

    assert bench.events("sequence_failed") == [
        "Der Jog der Achse X endet nicht, alles wird abgebrochen."
    ]


def test_after_an_estop_no_jog_goes_on() -> None:
    """# SAFETY: Auch wer weiter erneuert, fährt nach dem Einschalten nicht von selbst los."""
    bench = _in_jog()
    bench.chain.estop_chain_closed = False
    bench.run_for(0.5)
    assert bench.request("jog.renew", owner="a", axis="x")["reason"] == "estop_active"
    # Mit dem Strom ist auch der Jog weg. LinuxCNC bekommt dafür kein Kommando mehr.
    assert bench.commands == ["jog"]

    bench.chain.estop_chain_closed = True
    bench.request("machine.enable")
    stood_at = bench.x
    assert bench.request("jog.renew", owner="a", axis="x")["reason"] == "jog_ended"
    bench.run_for(1.0)
    assert bench.x == stood_at


# ---- Endschalter ---------------------------------------------------------------------------------


def _on_a_limit(position: float, *, shared: bool = False) -> Bench:
    """X steht dort. Die Schalter lösen bei -4 und 404 mm aus."""
    bench = Bench()
    x = bench.machine.axes[0]
    x.position, x.lower_limit, x.upper_limit, x.shares_limits = position, -4.0, 404.0, shared
    bench.ready()
    bench.machine.calls.clear()
    return bench


@pytest.mark.parametrize(
    ("position", "direction", "expected"), [(-4.5, "plus", 0.5), (404.5, "minus", 399.5)]
)
def test_an_axis_leaves_her_limit_switch_slowly(
    position: float, direction: str, expected: float
) -> None:
    """# SAFETY: 5 mm mit 2 mm/s, im Gelenkbetrieb und nur vom Schalter weg."""
    bench = _on_a_limit(position)

    assert bench.request("axis.leave_limit", axis="x", direction=direction)["status"] == "accepted"
    bench.run_until("idle")

    assert bench.x == pytest.approx(expected)
    speed = 2.0 if direction == "plus" else -2.0
    # Über den Schalter sieht LinuxCNC erst hinweg, wenn sonst nichts mehr gegen das Einschalten
    # spricht. Sonst bliebe das nach einem gescheiterten Versuch so stehen.
    assert [call for call in bench.machine.calls if call[0] != "set_optional_stop"] == [
        ("state", RESET),
        ("mode", LinuxCncDouble.MODE_MANUAL),
        ("override_limits",),
        ("state", ON),
        ("jog", LinuxCncDouble.JOG_INCREMENT, True, 0, speed, 5.0),
    ]
    assert not any(any(pair) for pair in bench.machine.overridden)
    assert bench.events("sequence_failed") == []


@pytest.mark.parametrize(
    ("position", "direction", "reason"),
    [
        (-4.5, "minus", "limit_violation"),
        (404.5, "plus", "limit_violation"),
        (100.0, "plus", "not_available"),
    ],
)
def test_nobody_drives_further_onto_a_limit_switch(
    position: float, direction: str, reason: str
) -> None:
    """# SAFETY: Dahinter kommt der Anschlag."""
    bench = _on_a_limit(position)

    answer = bench.request("axis.leave_limit", axis="x", direction=direction)

    assert (answer["status"], answer["reason"]) == ("rejected", reason)
    assert bench.commands == ["abort"]


def test_with_both_ends_on_one_input_she_only_feels_for_the_way() -> None:
    """# SAFETY: Welches Ende es ist, weiß nur der Bediener. Irrt er sich, ist es 1 mm, und die
    Maschine geht wieder aus."""
    bench = _on_a_limit(-4.5, shared=True)

    assert bench.request("axis.leave_limit", axis="x", direction="minus")["status"] == "accepted"
    bench.run_until("off")
    bench.run_for(0.2)

    assert bench.x == pytest.approx(-5.5)
    assert bench.events("sequence_failed") == [
        "Achse X ist 1 mm gefahren, und es ist noch ein Endschalter ausgelöst. Bitte an der "
        "Maschine nachsehen, welche Achse darauf steht."
    ]
    assert bench.request("axis.leave_limit", axis="x", direction="plus")["status"] == "accepted"
    bench.run_until("off")
    bench.run_for(0.2)
    assert bench.request("axis.leave_limit", axis="x", direction="plus")["status"] == "accepted"
    bench.run_until("idle")
    assert bench.x == pytest.approx(-3.5)


def test_the_axes_leave_their_limit_switches_one_by_one() -> None:
    """Steht noch eine auf ihrem Schalter, geht die Maschine nach der ersten wieder aus."""
    bench = _on_a_limit(-4.5)
    y = bench.machine.axes[1]
    y.position, y.lower_limit = -7.0, -6.0

    assert bench.request("axis.leave_limit", axis="x", direction="plus")["status"] == "accepted"
    bench.run_until("off")
    bench.run_for(0.2)
    assert bench.events("sequence_failed") == [
        "Achse X ist frei. Noch ausgelöst ist ein Endschalter von Achse Y. Bitte auch von dort "
        "wegfahren."
    ]

    assert bench.request("axis.leave_limit", axis="y", direction="plus")["status"] == "accepted"
    bench.run_until("idle")
    # Solange beide auslösten, hätte es derselbe Eingang sein können.
    assert (bench.x, y.position) == pytest.approx((-3.5, -2.0))


@pytest.mark.parametrize("before", ["jog", "mdi", "program"])
def test_an_axis_leaves_her_limit_switch_after_any_kind_of_motion(before: str) -> None:
    """# SAFETY: Nach der ersten vollen Referenzfahrt ging es nie. LinuxCNC blieb im Achsbetrieb,
    verwarf den Jog, und die Maschine war an, ohne auf den Schalter zu achten (B-190)."""
    bench = Bench().ready().homed()
    machine = bench.machine
    machine.axes[0].position, machine.axes[0].lower_limit = -4.5, -4.0
    bench.run_until("off")
    bench.run_for(0.2)
    # Fällt der Strom aus, bleibt LinuxCNC in der Betriebsart, in der es war.
    if before != "jog":
        machine.task_mode = machine.MODE_MDI if before == "mdi" else machine.MODE_AUTO
        machine.motion_mode = machine.TRAJ_MODE_COORD
    told = len(bench.events("sequence_failed"))

    assert bench.request("axis.leave_limit", axis="x", direction="plus")["status"] == "accepted"
    bench.run_until("idle")

    assert bench.x == pytest.approx(0.5)
    assert bench.events("sequence_failed")[told:] == []
    assert not any(any(pair) for pair in machine.overridden)


@pytest.mark.parametrize("dropped", ["jog", "mode", "override_limits"])
def test_a_way_off_that_never_begins_leaves_the_machine_off(dropped: str) -> None:
    """# SAFETY: Sonst wäre sie an, und LinuxCNC achtete auf den ausgelösten Schalter nicht."""
    bench = _on_a_limit(-4.5)
    if dropped == "mode":
        bench.machine.motion_mode = bench.machine.TRAJ_MODE_TELEOP
    bench.machine.ignored = {dropped}

    bench.request("axis.leave_limit", axis="x", direction="plus")
    bench.run_until("off")
    bench.run_for(0.5)

    assert (bench.activity, bench.x) == ("off", -4.5)
    # Ohne die Ausnahme ginge sie an und gleich wieder aus. Dann bleibt sie besser ganz aus.
    assert (("state", ON) in bench.machine.calls) == (dropped == "jog")
    bench.machine.ignored = set()
    bench.machine.axes[0].position = 10.0
    bench.enabled()
    assert not any(any(pair) for pair in bench.machine.overridden)


def test_a_switch_that_stays_tripped_is_named() -> None:
    """Klemmt er oder ist sein Draht ab, hilft Fahren nicht."""
    bench = _on_a_limit(-4.5)
    bench.machine.axes[0].lower_limit = 10.0

    assert bench.request("axis.leave_limit", axis="x", direction="plus")["status"] == "accepted"
    bench.run_until("off")
    bench.run_for(0.2)

    assert bench.events("sequence_failed") == [
        "Der Endschalter der Achse X ist nach 5 mm noch ausgelöst. Bitte nachsehen und noch einmal "
        "von ihm wegfahren."
    ]


def test_nothing_sets_off_long_after_the_button_was_released() -> None:
    """# SAFETY: Die Antriebe liefen noch hoch, und X fuhr 3,4 s nach dem Loslassen los."""
    bench = _on_a_limit(-4.5)
    bench.chain.conditions = {"card": True, "drives": False}
    bench.chain.inputs = {"x-fault": True}
    bench.clock.after(1.5, lambda: bench.chain.conditions.update(drives=True))

    late = bench.request("axis.leave_limit", axis="x", direction="plus")

    assert (late["status"], late["message"]) == (
        "rejected",
        "Das Einschalten hat zu lange gedauert, die Achse ist nicht gefahren. Bitte den Knopf noch "
        "einmal halten.",
    )
    bench.run_for(0.5)
    assert (bench.activity, bench.x) == ("off", -4.5)
    assert bench.request("axis.leave_limit", axis="x", direction="plus")["status"] == "accepted"
    bench.run_until("idle")
    assert bench.x == pytest.approx(0.5)


def test_switches_of_several_axes_may_hang_on_one_input() -> None:
    """# SAFETY: Alle oberen in Reihe, und nur X steht darauf. Z fuhr 5 mm nach unten."""
    bench = _on_a_limit(404.5)
    z = bench.machine.axes[2]
    z.position, z.upper_limit = -5.0, -6.0  # Ihr Schalter meldet, was der von X meldet.

    assert bench.request("axis.leave_limit", axis="z", direction="minus")["status"] == "accepted"
    bench.run_until("off")
    bench.run_for(0.2)

    assert z.position == pytest.approx(-6.0)


@pytest.mark.parametrize(
    ("happens", "why"),
    [
        (lambda b: setattr(b.chain, "estop_chain_closed", False), "Der Not-Aus steht noch an."),
        (
            lambda b: (
                b.chain.conditions.update(drives=False),
                b.chain.inputs.update({"y-fault": True}),
            ),
            "Der Antrieb Y meldet eine Störung. Hat er Strom?",
        ),
    ],
)
def test_a_way_off_cut_short_says_how_far_and_why(
    happens: Callable[[Bench], object], why: str
) -> None:
    """Da stand immer, der Schalter sei nach 5 mm noch ausgelöst."""
    bench = _on_a_limit(-4.5)
    bench.chain.conditions = {"card": True, "drives": True}
    assert bench.request("axis.leave_limit", axis="x", direction="plus")["status"] == "accepted"
    bench.run_for(0.5)
    happens(bench)
    bench.run_for(1.0)

    (message,) = bench.events("sequence_failed")
    assert re.fullmatch(rf"Achse X fuhr nur [01],\d\d mm weit\. {re.escape(why)}", str(message))


def test_nothing_is_switched_on_while_an_axis_stands_on_her_limit_switch() -> None:
    """LinuxCNC schaltete sonst ein und gleich wieder aus, ohne zu sagen, was zu tun ist."""
    bench = _on_a_limit(-4.5)
    bench.machine.axes[2].upper_limit = 0.0

    answer = bench.request("machine.enable")

    assert (answer["status"], answer["reason"]) == ("rejected", "not_executed")
    assert answer["message"] == (
        "Endschalter ausgelöst: Achse X und Z. Bitte zuerst von dort wegfahren."
    )
    assert ("state", ON) not in bench.machine.calls
    assert bench.activity == "off"


@pytest.mark.parametrize("interrupted_by", ["program.stop", "machine.disable"])
def test_a_way_off_cut_short_leaves_no_limit_switch_unwatched(interrupted_by: str) -> None:
    """# SAFETY: LinuxCNC sähe sonst beim nächsten Einschalten noch über den Schalter hinweg."""
    bench = _on_a_limit(-4.5)
    bench.send("axis.leave_limit", axis="x", direction="plus")
    bench.run_for(0.03)
    bench.request(interrupted_by)
    bench.request("machine.disable")
    bench.machine.overridden = ((True, False), (False, False), (False, False))
    bench.machine.axes[0].position = 10.0  # Jemand hat sie von Hand weggedreht.

    bench.enabled()

    assert not any(any(pair) for pair in bench.machine.overridden)
    bench.machine.axes[0].position = -4.5
    bench.run_until("off")


def test_a_stop_on_the_way_off_never_leaves_a_limit_switch_unwatched() -> None:
    """# SAFETY: Zwischen Einschalten und Losfahren ist die Maschine an, und LinuxCNC sieht noch
    über den Schalter hinweg. Kam „Stopp“ genau dann, blieb es dabei (B-211)."""
    for ticks in range(40):
        bench = _on_a_limit(-4.5)
        bench.send("axis.leave_limit", axis="x", direction="plus")
        bench.run_for(ticks * TICK_SECONDS)
        assert bench.request("program.stop")["status"] == "accepted"
        bench.run_for(1.0)

        is_on = bench.machine.task_state == ON
        assert not (is_on and any(any(pair) for pair in bench.machine.overridden)), ticks
        assert (bench.activity == "idle") is is_on


def _homes(bench: Bench) -> list[object]:
    return [call[1] for call in bench.machine.calls if call[0] == "home"]


def test_axes_without_a_switch_are_referenced_after_all_the_others() -> None:
    bench = Bench(by_hand="xy").ready().enabled()

    assert bench.request("axis.home", axis="all")["status"] == "accepted"
    assert _homes(bench) == [-1]
    bench.run_until("idle")

    assert _homes(bench) == [-1, 0, 1]
    assert bench.machine.homed[:3] == (1, 1, 1)
    assert bench.machine.motion_mode == bench.machine.TRAJ_MODE_TELEOP


def test_a_machine_without_any_home_switch_never_searches_one() -> None:
    bench = Bench(by_hand="xyz").ready().enabled()

    assert bench.request("axis.home", axis="all")["status"] == "accepted"
    assert (_homes(bench), bench.machine.homed[:3]) == ([0, 1, 2], (1, 1, 1))
    assert bench.x == 0.0
    # Einzeln geht es auch, und die anderen behalten ihre Referenz.
    bench.request("axis.home", axis="y")
    assert (_homes(bench)[3:], bench.machine.homed[:3]) == ([1], (1, 1, 1))
    assert bench.machine.references == [0, 1, 2, 1]


@pytest.mark.parametrize("by_hand", ["", "x", "xy", "xyz"])
def test_a_second_reference_replaces_the_first_one_of_every_axis(by_hand: str) -> None:
    """# SAFETY: Sind alle wieder referenziert, wechselt LinuxCNC von selbst in den Achsbetrieb und
    lehnt den Rest ab. Nur X bekam ihre neue Stelle, die anderen behielten still die alte (B-210).
    """
    bench = Bench(by_hand=by_hand).ready().homed()
    bench.machine.references.clear()

    assert bench.request("axis.home", axis="all")["status"] == "accepted"
    bench.run_until("idle")

    assert sorted(bench.machine.references) == [0, 1, 2]
    assert bench.machine.homed[:3] == (1, 1, 1)
    assert bench.events("linuxcnc_message") == bench.events("sequence_failed") == []


def test_a_stop_during_the_second_reference_leaves_no_old_one() -> None:
    """# SAFETY: Wer neu referenziert, traut der alten Stelle nicht mehr."""
    bench = Bench(by_hand="xy").ready().homed()
    bench.request("axis.home", axis="all")
    bench.run_for(0.1)
    assert bench.request("program.stop")["status"] == "accepted"
    bench.run_for(1.0)

    assert bench.machine.homed[:3] == (0, 0, 0)


@pytest.mark.parametrize("ended_by", ["program.stop", "machine.disable", "fault"])
def test_after_a_stop_no_axis_counts_as_referenced_by_hand(ended_by: str) -> None:
    """# SAFETY: Wer anhält, weil X nicht an ihrer Marke steht, bekam genau diese Referenz (B-191).
    LinuxCNC beginnt nach einem Abbruch die nächste Nummer der Referenzfahrt."""
    bench = Bench(by_hand="xy").ready().enabled()
    bench.request("axis.home", axis="all")
    bench.run_for(0.1)
    if ended_by == "fault":
        bench.machine.report("j2 hit limit in home state 7")
    else:
        assert bench.request(ended_by)["status"] == "accepted"
    bench.run_for(2.0)

    assert (_homes(bench), bench.machine.homed[:3]) == ([-1], (0, 0, 0))


def test_a_limit_switch_nobody_can_watch_again_keeps_the_machine_off() -> None:
    """# SAFETY: Lieber gar nicht einschalten als mit einem Endschalter, der nicht zählt."""
    bench = _on_a_limit(100.0)
    bench.machine.overridden = ((True, False), (False, False), (False, False))
    bench.machine.ignored = {"override_limits"}

    answer = bench.request("machine.enable")

    assert (answer["status"], answer["reason"]) == ("rejected", "not_executed")
    assert answer["message"] == "LinuxCNC achtet nicht auf alle Endschalter."
    assert ("state", ON) not in bench.machine.calls


# ---- Schritt, Referenzfahrt, MDI -----------------------------------------------------------------


@pytest.mark.parametrize(("direction", "expected"), [("plus", 105.0), ("minus", 95.0)])
def test_a_step_moves_in_the_requested_direction(direction: str, expected: float) -> None:
    """# SAFETY: LinuxCNC nimmt die Richtung nur aus der Geschwindigkeit (B-66)."""
    bench = Bench().ready().homed()
    bench.machine.axes[0].position = 100.0

    bench.request("jog.increment", **{**STEP, "direction": direction})
    bench.run_until("idle")

    assert bench.x == expected
    assert bench.events("sequence_failed") == []
    # 600 mm/min sind 10 mm/s.
    speed = 10.0 if direction == "plus" else -10.0
    assert ("jog", LinuxCncDouble.JOG_INCREMENT, False, 0, speed, 5.0) in bench.machine.calls


def test_a_step_that_linuxcnc_drops_is_reported() -> None:
    """An der Grenze des Verfahrwegs verwirft LinuxCNC einen Schritt ohne jede Meldung (B-27)."""
    bench = Bench().ready().homed()

    bench.request("jog.increment", **{**STEP, "direction": "minus"})
    bench.run_until("idle")

    assert bench.events("sequence_failed") == ["Der Schritt der Achse X wurde nicht ausgeführt."]


@pytest.mark.parametrize(
    ("name", "params"),
    [
        ("axis.home", {"axis": "x"}),
        ("jog.increment", STEP),
        ("jog.start", JOG),
        ("mdi.execute", {"line": "G0 X10"}),
        ("wcs.zero_axis", {"axis": "x", "wcs": "g54", "position_mm": 0.0}),
        ("program.start", {}),
        ("program.load", {"name": "part.ngc", "path": PROGRAM}),
        ("tool.table.update", {"tools": [], "length_counts": True}),
    ],
)
@pytest.mark.parametrize("motion", list(MOTIONS))
def test_nothing_new_begins_while_something_moves(
    motion: str, name: str, params: dict[str, object]
) -> None:
    """# SAFETY: Ein zweites Referenzkommando ließ früher eine Achse weglaufen (B-07, B-27)."""
    bench = Bench().ready().homed()
    bench.machine.homing_seconds = 60.0
    MOTIONS[motion](bench)
    bench.run_for(0.1)
    bench.machine.calls.clear()

    assert bench.request(name, **params)["reason"] == "busy"
    assert bench.commands == []


def test_homing_is_not_over_between_two_axes() -> None:
    """Zwischen zwei Achsgruppen steht kurz alles still. „Bereit" wäre dann falsch."""
    bench = Bench().ready().enabled()

    assert bench.request("axis.home", axis="all")["status"] == "accepted"
    assert not all(bench.machine.homed[:3])
    bench.run_until("idle")

    assert bench.machine.homed[:3] == (1, 1, 1)
    assert bench.activities[-2:] == ["homing", "idle"]
    assert bench.request("jog.start", **JOG)["status"] == "accepted"


def test_homing_that_never_begins_is_refused() -> None:
    bench = Bench().ready().enabled()
    bench.machine.ignored = {"home"}

    response = bench.request("axis.home", axis="all")

    assert response["message"] == "Die Referenzfahrt beginnt nicht."
    assert bench.activity == "idle"


def test_homing_that_ends_halfway_stops_everything() -> None:
    """# SAFETY: Eine Achse ohne Referenz darf nicht unbemerkt bleiben."""
    bench = Bench().ready().enabled()
    bench.request("axis.home", axis="all")

    bench.machine.axes[2].homing, bench.machine.axes[2].travel = False, None
    bench.machine._homing_until.clear()
    for axis in bench.machine.axes:
        axis.homing, axis.travel = False, None
    bench.run_for(1.5)

    assert bench.events("sequence_failed") == ["Die Referenzfahrt wurde nicht vollständig beendet."]
    assert "abort" in bench.commands


def test_a_fault_during_homing_stops_at_once() -> None:
    bench = Bench().ready().enabled()
    bench.machine.homing_seconds = 60.0
    bench.request("axis.home", axis="x")

    bench.machine.report("joint 0 on limit switch error")
    bench.run_for(0.3)

    assert not _moves(bench)
    assert bench.events("sequence_failed") == [
        "Endschalter an Achse X ausgelöst. (LinuxCNC: joint 0 on limit switch error)"
    ]


def test_an_axis_whose_switch_trips_while_another_one_homes_never_sets_off() -> None:
    """# SAFETY: Z fuhr, der Schalter von X löste aus, und X lief danach 800 mm andersherum."""
    bench = Bench().ready().enabled()
    assert bench.request("axis.home", axis="all")["status"] == "accepted"

    bench.machine.axes[1].home_switch = True
    bench.run_for(1.5)

    assert bench.machine.axes[1].position == 0.0
    assert bench.commands[-1] == "abort" and bench.activity == "idle"
    assert bench.events("sequence_failed") == [
        "Der Referenzschalter der Achse Y hat ausgelöst, bevor sie an der Reihe war. Die "
        "Referenzfahrt ist abgebrochen. Bitte nachsehen, ob sie wirklich darauf steht."
    ]


def test_an_axis_leaves_her_switch_when_somebody_has_looked() -> None:
    bench = Bench().ready().enabled()
    y = bench.machine.axes[1]
    y.home_switch = True

    assert bench.request("axis.home", axis="all", on_switch=["y"])["status"] == "accepted"
    bench.run_for(1.5)
    assert 0.0 < y.position < 25.0 and bench.activity == "homing"
    y.home_switch = False
    bench.run_until("idle")

    assert bench.machine.homed[:3] == (1, 1, 1)
    assert bench.events("sequence_failed") == []


def test_a_switch_that_never_opens_ends_the_homing_after_a_short_way() -> None:
    """# SAFETY: LinuxCNC führe bis zum doppelten Verfahrweg weiter und achtet auf keine Grenze."""
    bench = Bench().ready().enabled()
    x = bench.machine.axes[0]
    x.position, x.home_switch = 100.0, True

    bench.request("axis.home", axis="x", on_switch=["x"])
    bench.run_for(10.0)

    assert 125.0 < x.position < 127.0
    [message] = bench.events("sequence_failed")
    assert "Achse X ist 25 mm von ihrem Referenzschalter weggefahren" in str(message)
    assert bench.activity == "idle"


def test_the_status_names_every_tripped_home_switch() -> None:
    bench = Bench().ready()
    bench.machine.axes[2].home_switch = True
    bench.run_for(0.1)
    assert bench.status["machine"]["home_switches"] == {"x": False, "y": False, "z": True}  # type: ignore[index]


@pytest.mark.parametrize(
    ("line", "reason"),
    [("Q", "LinuxCNC meldet: "), ("G0 X9000", "MDI-Zeile: Die Gerade führte über die Grenze")],
)
def test_a_line_that_linuxcnc_refuses_is_rejected_with_its_reason(line: str, reason: str) -> None:
    bench = Bench().ready().homed()

    response = bench.request("mdi.execute", line=line)

    assert response["reason"] == "not_executed"
    assert str(response["message"]).startswith(reason)
    assert "LinuxCNC" in str(response["message"])
    assert bench.activity == "idle"
    assert bench.events("linuxcnc_message") == []


@pytest.mark.parametrize(
    "line", ["G0 X10 (" + "ü" * 200 + ")", "M99", "g0 x1 m 099", "M99.0", "(Text) M99 (Text)"]
)
def test_a_line_that_would_paralyse_linuxcnc_never_gets_there(line: str) -> None:
    """LinuxCNC zählt Byte statt Zeichen, und bei M99 dreht es sich endlos im Kreis."""
    bench = Bench().ready().homed()

    assert bench.request("mdi.execute", line=line)["reason"] == "invalid_params"

    assert bench.machine.calls == []
    assert bench.activity == "idle"


@pytest.mark.parametrize("line", ["G0 X1 (M99)", "G0 X1 ; M99", "M199", "M991", "G0 X99"])
def test_a_line_that_only_looks_like_it_is_passed_on(line: str) -> None:
    bench = Bench().ready().homed()

    bench.request("mdi.execute", line=line)

    assert ("mdi", line) in bench.machine.calls


@pytest.mark.parametrize(
    "path", ["/etc/passwd", "/programs/../etc/passwd", "/programs", "/programs2/x.ngc", "x.ngc"]
)
def test_linuxcnc_opens_nothing_but_run_copies(path: str) -> None:
    """# SAFETY: Den Pfad nennt der Service, und der ist von außen zu erreichen (ADR-0033)."""
    bench = Bench().ready().homed()

    response = bench.request("program.load", name="x.ngc", path=path)

    assert response["reason"] == "invalid_params"
    assert not [call for call in bench.machine.calls if call[0] == "program_open"]


def test_a_program_with_a_blocked_command_never_starts() -> None:
    """# SAFETY: Der Startdialog sagt es längst. Das hier gilt für den, der den Service übernommen
    hat und den Maschinenprozess direkt fragt."""
    bench = Bench().ready().homed()
    path = "/programs/blocked/a1/part.ngc"
    bench.machine.programs[path] = PART
    assert bench.request("program.load", name="part.ngc", path=path)["status"] == "accepted"

    response = bench.request("program.start")

    assert response["reason"] == "start_blocked"
    assert bench.activity == "idle"


def test_a_value_that_linuxcnc_cannot_take_is_only_a_refusal() -> None:
    """# SAFETY: Ein Python-Fehler im Kommando hat früher die ganze Steuerung beendet."""
    bench = Bench().ready().homed()

    response = bench.request("program.load", name="part.ngc", path="/programs/" + "ü" * 200)

    assert response["reason"] == "not_executed"
    assert bench.events("control_failed") == []
    assert bench.activity == "idle"


def test_after_a_line_the_machine_is_back_in_manual_mode() -> None:
    bench = Bench().ready().homed()

    assert bench.request("mdi.execute", line="G1 X50 F1500")["status"] == "accepted"
    assert bench.activity == "moving"
    bench.run_until("idle")

    assert bench.x == 50.0
    assert bench.machine.task_mode == LinuxCncDouble.MODE_MANUAL
    assert bench.request("jog.start", **JOG)["status"] == "accepted"


def test_a_zeroed_axis_is_proven() -> None:
    """Angenommen heißt: Der Nullpunkt gilt. Der Bediener startet gleich damit (B-27)."""
    bench = Bench().ready().homed()
    bench.machine.axes[0].position = 42.0

    assert bench.zeroes("x")["status"] == "accepted"
    assert bench.machine.g5x_offset[0] == 42.0

    bench.machine.axes[0].position = 60.0
    bench.machine.ignored = {"mdi"}
    response = bench.zeroes("x")
    assert response["message"] == "Der Nullpunkt der Achse X wurde nicht gesetzt."


def test_an_axis_is_zeroed_in_the_system_that_somebody_has_named() -> None:
    """# SAFETY: Nach jedem Programm gilt G54. Wer das Teil in G55 meint, verstellte sonst den
    Nullpunkt des anderen (B-176)."""
    bench = Bench().ready().homed()
    machine = bench.machine
    machine.axes[0].position = 42.0

    assert bench.zeroes("x", "g55")["status"] == "accepted"
    assert machine.interpreter.origins[1][0] == 0.0
    assert (machine.g5x_index, machine.g5x_offset[0]) == (2, 42.0)
    # Weiter geht es dort, wo er gerade ist.
    assert bench.zeroes("y", "g55")["status"] == "accepted"
    assert machine.g5x_index == 2


@pytest.mark.parametrize("modes", ["G20", "G21", "G7", "G7 G20"])
def test_the_axis_has_the_value_he_has_typed(modes: str) -> None:
    """An der linken Kante steht die Spindel um den halben Fräser daneben.

    # SAFETY: Mit einem getippten G20 davor wären es 76 mm, mit einem G7 1,5 mm. Seine eigene
    nächste Zeile zählt weiter so, wie er es eingestellt hat."""
    bench = Bench().ready().homed()
    machine = bench.machine
    machine.axes[0].position = 42.0
    assert bench.request("mdi.execute", line=modes)["status"] == "accepted"
    bench.run_for(1.0)
    before = _modes(bench)
    assert set(modes.split()) <= set(before.split())

    assert bench.zeroes("x", position_mm=-3.0)["status"] == "accepted"
    assert machine.g5x_offset[0] == 45.0
    assert _modes(bench) == before
    # Kommt etwas anderes heraus, war es nichts.
    machine.ignored = {"mdi"}
    refused = bench.zeroes("x", position_mm=0.0)
    assert refused["message"] == "Der Nullpunkt der Achse X wurde nicht gesetzt."


def test_a_refused_axis_leaves_the_chosen_system_alone() -> None:
    """Es gilt die Länge eines anderen Werkzeugs. Danach stünde er sonst unbemerkt in G55."""
    bench = Bench().ready().homed()
    bench.machine.tool_table = (ToolEntry(1, 30.0),)
    bench.machine.tool_in_spindle = 1
    bench.machine.tool_offset = (0.0, 0.0, 20.0, *(0.0,) * 6)
    assert bench.zeroes("z", "g55")["status"] == "rejected"
    assert bench.machine.g5x_index == 1


@pytest.mark.parametrize("units", ["G20", "G21"])
def test_a_zero_point_goes_back_to_exactly_what_it_was(units: str) -> None:
    bench = Bench().ready().homed()
    assert bench.request("mdi.execute", line=units)["status"] == "accepted"
    bench.run_for(1.0)
    values = {"x": 12.345678, "y": -0.0000001, "z": -31.5, "rotation_deg": 0.0}
    for system, wcs in ((1, "g54"), (2, "g55")):
        answer = bench.request("wcs.take_back", place=wcs, values=values)
        assert answer["status"] == "accepted"
        # LinuxCNC läse „1e-07“ als zwei Wörter und lehnte die ganze Zeile ab.
        assert bench.machine.interpreter.origins[system][:3] == [12.345678, 0.0, -31.5]
    assert bench.machine.g5x_index == 1
    assert bench.machine.interpreter.modes[5] == {"G20": 200, "G21": 210}[units]


def test_a_fixed_place_goes_back_without_driving_there() -> None:
    """„G28.1“ nähme die Stelle, an der die Maschine gerade steht."""
    bench = Bench().ready().homed()
    values = {"x": 1.0, "y": 2.0, "z": -3.5}
    for place in ("g28", "g30"):
        answer = bench.request("wcs.take_back", place=place, values=values)
        assert answer["status"] == "accepted"
    assert bench.machine.parameters == {
        **{5161: 1.0, 5162: 2.0, 5163: -3.5},
        **{5181: 1.0, 5182: 2.0, 5183: -3.5},
    }


def test_zeroing_takes_back_what_shifts_this_axis() -> None:
    """# SAFETY: „G10 L20“ rechnet G52 und G92 ein. Programme starten nur ohne, und dann läge der
    Nullpunkt um genau so viel daneben (B-129), gleich ob ein Programm oder er selbst sie setzte."""
    bench = Bench().ready().homed()
    machine = bench.machine
    machine.axes[0].position = 42.0
    machine.interpreter.g92 = machine.g92_offset = (60.0, 7.0, 0.0, *(0.0,) * 6)

    assert bench.zeroes("x")["status"] == "accepted"
    assert (machine.g5x_offset[0], tuple(machine.g92_offset[:3])) == (42.0, (0.0, 7.0, 0.0))

    # Ohne Verschiebung dieser Achse bleibt es bei einer Zeile.
    assert bench.zeroes("z")["status"] == "accepted"
    assert machine.g92_offset[1] == 7.0


@pytest.mark.parametrize(
    ("offset", "tool", "words"),
    [
        (30.0, (3, 30.0), None),
        (0.0, (3, 30.0), None),
        (0.0, None, None),
        (50.0, (3, 30.0), "Es gilt eine Länge von 50 mm, aber T3 in der Spindel ist 30 mm lang."),
        (
            30.01,
            (3, 30.0),
            "Es gilt eine Länge von 30,01 mm, aber T3 in der Spindel ist 30 mm lang.",
        ),
        (50.0, None, "Es gilt eine Länge von 50 mm, aber laut Steuerung steckt kein Werkzeug."),
        # Gemessen gegen ein längeres Bezugswerkzeug. Vergisst er hier G43, fährt es zu tief.
        (-20.0, (3, -20.0), None),
        (0.0, (3, -20.0), "Es gilt keine Längenkorrektur, aber T3 in der Spindel ist -20 mm lang."),
    ],
)
def test_zero_in_z_needs_the_length_of_the_tool_in_the_spindle(
    offset: float, tool: tuple[int, float] | None, words: str | None
) -> None:
    """# SAFETY: Nach „T3 M6“ gilt noch die Länge von T1. Damit genullt, fährt T3 mit „G43 H3“ um
    den Unterschied zu tief, hier 20 mm (B-135)."""
    bench = Bench().ready().homed()
    machine = bench.machine
    machine.interpreter.tool_offset = machine.tool_offset = (0.0, 0.0, offset, *(0.0,) * 6)
    if tool is not None:
        machine.tool_table = (ToolEntry(*tool),)
        machine.tool_in_spindle = tool[0]
    machine.axes[2].position = -40.0

    response = bench.zeroes("z")

    if words is None:
        assert response["status"] == "accepted"
        assert machine.g5x_offset[2] == -40.0 - offset
        return
    assert (response["status"], response["reason"]) == ("rejected", "not_executed")
    assert str(response["message"]).startswith(words)
    advice = "Bitte unter „Werkzeuge“ angeben, was wirklich in der Spindel steckt. Dann Z nullen."
    assert str(response["message"]).endswith(advice)
    assert machine.g5x_offset[2] == 0.0
    # Für X und Y zählt sie nicht.
    assert bench.zeroes("x")["status"] == "accepted"


def test_nobody_zeroes_with_an_offset_to_the_side() -> None:
    """# SAFETY: „G43.1 X5“ aus einem Programm gilt noch. Damit X genullt, bohrt das nächste mit
    „G43 H1“ 5 mm daneben. Ist das System gedreht, hängt auch Y daran."""
    bench = Bench().ready().homed()
    machine = bench.machine
    machine.interpreter.tool_offset = machine.tool_offset = (5.0, 0.0, 0.0, *(0.0,) * 6)

    refused = bench.zeroes("x")

    assert (refused["status"], machine.g5x_offset[0]) == ("rejected", 0.0)
    assert "Versatz zur Seite: X 5 mm, Y 0 mm (G43.1 oder G43.2)" in str(refused["message"])
    assert "angeben, was wirklich in der Spindel steckt. Dann X nullen." in str(refused["message"])
    assert bench.zeroes("y")["status"] == "accepted"
    machine.interpreter.rotation = machine.rotation_xy = 30.0
    bench.run_for(0.1)
    assert "Versatz zur Seite" in str(bench.zeroes("y")["message"])


def test_a_selected_coordinate_system_is_proven() -> None:
    bench = Bench().ready().homed()
    assert bench.request("wcs.set_active", wcs="g56")["status"] == "accepted"
    assert bench.machine.g5x_index == 3

    bench.machine.ignored = {"mdi"}
    response = bench.request("wcs.set_active", wcs="g54")
    assert response["message"] == "LinuxCNC hat G54 nicht übernommen."


# ---- Der Interpreter von LinuxCNC nach einem Abbruch -------------------------------------------


def _reads_g55_ahead(interpreter: Interpreter) -> None:
    """So weit war der Interpreter schon. Der Status nennt weiter G54 ohne Länge."""
    interpreter.origins[1][0] = 25.0
    interpreter.system = 2
    interpreter.tool_offset = (0.0, 0.0, 30.0, *(0.0,) * 6)
    interpreter.g92 = (7.0, *(0.0,) * 8)
    for code in ("G7", "G18", "G20", "G91", "G90.1", "G93", "G99", "G61"):
        interpreter.set_mode(code)


def _calculates_like_the_status(bench: Bench) -> bool:
    machine, interpreter = bench.machine, bench.machine.interpreter
    return (
        interpreter.system == machine.g5x_index
        and interpreter.tool_offset[:3] == tuple(machine.tool_offset[:3])
        and tuple(interpreter.origins[interpreter.system]) == tuple(machine.g5x_offset)
        and interpreter.rotation == machine.rotation_xy
        and interpreter.g92 == tuple(machine.g92_offset)
    )


_START = "G17 G21 G90 G94 G98 G91.1 G8 G64 P0.050000 Q0.000000"


def _modes(bench: Bench) -> str:
    return modes_of(bench.machine)


def _offsets(bench: Bench) -> dict[str, object]:
    bench.run_for(3 * TICK_SECONDS)
    return bench.status["machine"]["offsets"]  # type: ignore[index]


def _stop(bench: Bench) -> None:
    assert bench.request("program.stop")["status"] == "accepted"


def _lose_the_program(bench: Bench) -> None:
    bench.machine.report("Linear move on line 3 would exceed X's positive limit")
    bench.machine.abort_everything()


@pytest.mark.parametrize("how", [_stop, _lose_the_program])
def test_after_an_abort_linuxcnc_calculates_like_the_status(how: Callable[[Bench], None]) -> None:
    """# SAFETY: Sonst führe das nächste Programm mit einem anderen Nullpunkt (B-81)."""
    bench = _in_program()
    bench.machine.read_ahead = _reads_g55_ahead
    checked = bench.revision

    how(bench)
    bench.run_until("idle")

    assert _calculates_like_the_status(bench)
    assert (bench.machine.g5x_index, bench.machine.g5x_offset[0]) == (1, 0.0)
    assert _modes(bench) == _START
    assert bench.revision > checked


def test_a_stop_restores_what_the_operator_has_set() -> None:
    """# SAFETY: Ein ``G92 X0``, das nur vorausgelesen war, verschob den Nullpunkt des Bedieners um
    20 mm, und die Drehung ging denselben Weg."""
    bench = Bench().ready().homed()
    machine, interpreter = bench.machine, bench.machine.interpreter
    interpreter.origins[1][:3] = [50.0, 40.0, -30.0]
    machine.g5x_offset = (50.0, 40.0, -30.0, *(0.0,) * 6)
    machine.g92_offset = interpreter.g92 = (1.0, -2.0, 0.5, *(0.0,) * 6)
    machine.rotation_xy = interpreter.rotation = 12.5
    bench.loaded([Move(1, 300.0)])
    assert bench.request("program.start")["status"] == "accepted"
    bench.run_for(0.2)

    def read_ahead(interpreter: Interpreter) -> None:
        _reads_g55_ahead(interpreter)
        interpreter.rotation = 0.0

    machine.read_ahead = read_ahead
    _stop(bench)
    bench.run_until("idle")

    assert _calculates_like_the_status(bench)
    assert machine.g5x_offset[:3] == (50.0, 40.0, -30.0)
    assert (machine.g92_offset[:3], machine.rotation_xy) == ((1.0, -2.0, 0.5), 12.5)


@pytest.mark.parametrize("line_number", [200, 0])
def test_a_line_number_is_no_unit(line_number: int) -> None:
    """# SAFETY: Ganz vorn nennt LinuxCNC die Zeile. Nach einem Programm mit 200 Zeilen galt sie als
    G20, und getippte 12 mm wurden 304,8."""
    bench = _in_program()
    bench.machine.interpreter_line = line_number
    _stop(bench)
    bench.run_until("idle")

    assert "G21" in _modes(bench)


def test_a_regular_end_leaves_millimetres_as_well() -> None:
    """# SAFETY: Ein Zollprogramm endet in Zoll. Getippte 3 mm wären danach 76,2."""
    bench = _in_program([Move(1, 10.0)])
    _reads_g55_ahead(bench.machine.interpreter)
    bench.machine.interpreter.system = 1

    bench.run_until("idle")

    assert bench.program["state"] == "finished"
    assert (_calculates_like_the_status(bench), _modes(bench)) == (True, _START)


def test_stopping_a_typed_line_keeps_the_modes_of_the_operator() -> None:
    """# SAFETY: Wer G91 tippt, rechnet mit relativen Wegen. LinuxCNC fällt beim Abbruch auf die
    Marke irgendeiner früheren Bewegung zurück, auch der eines Programms."""
    bench = Bench().ready().homed()
    bench.request("mdi.execute", line="G64 P0.01 Q0.02")
    bench.run_until("idle")
    bench.request("mdi.execute", line="G20 G91")
    bench.run_until("idle")
    typed = _modes(bench)
    assert typed.split()[1:3] == ["G20", "G91"]
    assert typed.split()[-3:] == ["G64", "P0.010000", "Q0.020000"]
    bench.request("mdi.execute", line="G0 X300")
    bench.run_for(0.2)

    def fall_back(interpreter: Interpreter) -> None:
        interpreter.modes.update({5: 210, 6: 900, 3: 180})
        interpreter.tolerance = (0.5, 0.5)

    bench.machine.read_ahead = fall_back
    _stop(bench)
    bench.machine.read_ahead = lambda _interpreter: None
    bench.run_until("idle")
    assert _modes(bench) == typed
    # SAFETY: In mm, nicht in Zoll. Sonst rundete er Ecken 25-mal so weit wie vorher.
    lines = bench.machine.lines
    *_, again = [at for at, line in enumerate(lines) if line == "G64 P0.010000 Q0.020000"]
    units = [re.findall(r"\bG2[01]\b", line) for line in lines]
    assert [unit for unit in units[:again] if unit][-1] == ["G21"] and units[again + 1] == ["G20"]

    # Ein Programm beginnt trotzdem wie seine Vorschau.
    bench.loaded([Move(1, 5.0)])
    assert bench.request("program.start")["status"] == "accepted"
    assert _modes(bench) == _START


def test_a_stop_keeps_the_selected_system_and_length() -> None:
    """LinuxCNC fiele sonst auf den Stand des vorigen Laufs zurück, samt Anzeige."""
    bench = Bench().ready().homed()
    assert bench.request("wcs.set_active", wcs="g55")["status"] == "accepted"
    bench.machine.tool_offset = (0.0, 0.0, 12.345678, *(0.0,) * 6)
    bench.loaded([Move(1, 300.0)])
    assert bench.request("program.start")["status"] == "accepted"
    bench.run_for(0.2)

    def fall_back(interpreter: Interpreter) -> None:
        interpreter.system = bench.machine.g5x_index = 1
        interpreter.tool_offset = bench.machine.tool_offset = (0.0,) * 9

    bench.machine.read_ahead = fall_back
    _stop(bench)
    bench.machine.read_ahead = lambda _interpreter: None

    assert bench.machine.g5x_index == bench.machine.interpreter.system == 2
    assert bench.machine.tool_offset[2] == bench.machine.interpreter.tool_offset[2] == 12.345678


def test_after_an_estop_linuxcnc_calculates_like_the_status() -> None:
    """Nach einem Not-Aus geht das erst, wenn alle Achsen wieder referenziert sind."""
    bench = _in_program()
    bench.machine.read_ahead = _reads_g55_ahead
    bench.chain.estop_chain_closed = False
    bench.run_until("estop")
    bench.chain.estop_chain_closed = True
    bench.machine.read_ahead = lambda _interpreter: None

    bench.homed()

    assert _calculates_like_the_status(bench)
    assert bench.events("sequence_failed") == []


@pytest.mark.parametrize("again", ["stop", "estop"])
def test_an_alignment_cut_short_never_takes_over_what_was_read_ahead(again: str) -> None:
    """# SAFETY: Nach der Zeile mit G10 nennt LinuxCNC 50 ms lang das G92, das es vorausgelesen
    hatte. Kam da ein Stopp, galt es ab jetzt, und der Nullpunkt lag 270 mm daneben."""
    bench = _in_program()
    bench.machine.read_ahead = _reads_g55_ahead
    bench.chain.estop_chain_closed = False
    bench.run_until("estop")
    bench.chain.estop_chain_closed = True
    bench.machine.read_ahead = lambda _interpreter: None
    bench.request("machine.enable")
    assert bench.request("axis.home", axis="all")["status"] == "accepted"
    while bench.machine.g92_offset[0] == 0.0:
        bench.run_for(TICK_SECONDS)

    if again == "stop":
        _stop(bench)
        bench.run_until("idle")
    else:
        bench.chain.estop_chain_closed = False
        bench.run_until("estop")
        bench.run_for(0.2)
        bench.chain.estop_chain_closed = True
        bench.homed()

    assert _calculates_like_the_status(bench)
    assert (bench.machine.g5x_index, bench.machine.g92_offset[0]) == (1, 0.0)


def test_the_status_names_the_offsets_that_count_and_not_those_read_ahead() -> None:
    """# SAFETY: So kommen die Nullpunkte auf die Platte. Ein nie erreichtes G92 wäre sonst nach
    Not-Aus und Ausschalten des Rechners für immer der Nullpunkt."""
    bench = Bench().ready().homed()
    bench.machine.interpreter.origins[1][:3] = [50.0, 40.0, -30.0]
    bench.machine.g5x_offset = (50.0, 40.0, -30.0, *(0.0,) * 6)
    before = _offsets(bench)
    assert before["origin"] == {"x": 50.0, "y": 40.0, "z": -30.0}
    bench.loaded([Move(1, 300.0)])
    assert bench.request("program.start")["status"] == "accepted"
    bench.run_for(0.2)

    def read_ahead(interpreter: Interpreter) -> None:
        _reads_g55_ahead(interpreter)
        bench.machine.g5x_index, bench.machine.g92_offset = 2, interpreter.g92

    bench.machine.read_ahead = read_ahead
    mark = len(bench.sent("status"))
    _stop(bench)
    bench.machine.read_ahead = lambda _interpreter: None
    bench.run_until("idle")

    assert all(status["machine"]["offsets"] == before for status in bench.sent("status")[mark:])  # type: ignore[index]


@pytest.mark.parametrize("how", ["program.stop", "machine.disable"])
def test_after_an_abort_the_display_shows_what_the_next_move_uses(how: str) -> None:
    """# SAFETY: Vor der ersten Bewegung eines Programms fällt LinuxCNC beim Abbruch auf den Stand
    des vorigen Laufs zurück. Nach „Aus“ stand G54 da, bis neu referenziert war, gewählt war G55."""
    bench = Bench().ready().homed()
    machine, interpreter = bench.machine, bench.machine.interpreter
    machine.axes[0].position = 60.0
    interpreter.origins[2][:3] = [100.0, 50.0, -10.0]
    assert bench.request("wcs.set_active", wcs="g55")["status"] == "accepted"
    machine.tool_offset = interpreter.tool_offset = (0.0, 0.0, 5.0, *(0.0,) * 6)
    machine.g92_offset = interpreter.g92 = (-3.0, *(0.0,) * 8)
    machine.rotation_xy = interpreter.rotation = 90.0
    bench.run_for(3 * TICK_SECONDS)
    fields = ("active_wcs", "position", "tool_offset", "tool", "offsets")
    before = {name: bench.status["machine"][name] for name in fields}  # type: ignore[index]
    offsets = Offsets.from_document(before["offsets"])
    assert offsets.zero_point == pytest.approx((100.0, 47.0, -10.0))
    assert offsets.rotation_deg == 90.0 and any(offsets.g92)
    assert before["position"]["work"] == pytest.approx({"x": -47.0, "y": 40.0, "z": 5.0})
    bench.loaded([Stop(1), Move(2, 80.0)])
    assert bench.request("program.start")["status"] == "accepted"
    bench.run_until("program_paused")

    def fall_back(interpreter: Interpreter) -> None:
        interpreter.system = machine.g5x_index = 1
        machine.g5x_offset = machine.g92_offset = machine.tool_offset = (0.0,) * 9
        machine.rotation_xy = 0.0

    machine.read_ahead = fall_back
    mark = len(bench.sent("status"))
    assert bench.request(how)["status"] == "accepted"
    bench.run_for(0.3)

    for status in bench.sent("status")[mark:]:
        shown = status["machine"]
        assert {name: shown[name] for name in fields} == before  # type: ignore[index]


def test_an_estop_during_the_alignment_needs_no_explanation() -> None:
    """Das Programm ist fertig. LinuxCNC sagt nur noch auf Englisch, dass es ausgeschaltet ist."""
    bench = _in_program([Move(1, 10.0)])
    bench.machine.calls.clear()
    while ("mdi", "G40") not in bench.machine.calls:
        bench.run_for(TICK_SECONDS)

    # LinuxCNC ist aus, bevor die nächste Zeile kommt.
    bench.machine.lose_power(LinuxCncDouble.STATE_ESTOP)
    bench.machine.report(
        "command (EMC_TASK_PLAN_EXECUTE) cannot be executed until the machine is out of E-stop"
    )
    bench.run_for(0.5)

    assert bench.program["state"] == "finished"
    assert bench.events("sequence_failed") == []


def test_after_every_reference_linuxcnc_calculates_like_the_status() -> None:
    """Auch nach dem allerersten Einschalten, und ohne dass etwas abgebrochen wurde."""
    bench = Bench().ready()
    bench.machine.interpreter.tool_offset = (0.0, 0.0, 30.0, *(0.0,) * 6)

    bench.homed()

    assert _calculates_like_the_status(bench)


@pytest.mark.parametrize(
    ("place", "method"),
    [(Interpreter, "set_mode"), (CommandDouble, "_select_system")],
    ids=["modes", "system"],
)
def test_an_interpreter_that_goes_its_own_way_is_not_trusted(
    monkeypatch: pytest.MonkeyPatch, place: type, method: str
) -> None:
    """# SAFETY: Bleibt er in G91 oder G55, darf keine Zeile und kein Programm beginnen. Der Status
    nennt dabei G54, also muss er selbst gefragt werden."""
    bench = _in_program()

    def read_ahead(interpreter: Interpreter) -> None:
        _reads_g55_ahead(interpreter)
        monkeypatch.setattr(place, method, lambda _self, _what: None)

    bench.machine.read_ahead = read_ahead
    _stop(bench)
    bench.run_until("idle")

    [failure] = bench.events("sequence_failed")
    assert "modale G-Codes" in failure
    assert bench.request("mdi.execute", line="G0 X20")["status"] == "rejected"


def test_a_line_after_an_abort_calculates_like_the_status() -> None:
    """Gelingt der Abgleich nach dem Stopp nicht, muss er vor der nächsten Zeile gelingen."""
    bench = _in_program()
    bench.machine.read_ahead = _reads_g55_ahead
    bench.machine.ignored = {"mdi"}
    _stop(bench)
    bench.run_until("idle")
    [failure] = bench.events("sequence_failed")
    assert "nicht wie angezeigt" in failure
    bench.machine.calls.clear()

    refused = bench.request("mdi.execute", line="G0 X20")
    assert refused["status"] == "rejected"
    assert ("mdi", "G0 X20") not in bench.machine.calls

    bench.machine.ignored = set()
    assert bench.request("mdi.execute", line="G0 X20")["status"] == "accepted"
    bench.run_until("idle")
    assert _calculates_like_the_status(bench)


def test_a_program_runs_with_the_zero_point_that_was_checked() -> None:
    """# SAFETY: Geprüft ist, was der Status nennt. Vor jedem Start gilt genau das wieder."""
    bench = Bench().ready().homed().loaded(PART)
    checked = bench.revision
    # Niemand hat es bemerkt: Eine vorausgelesene Zeile hat G54 im Interpreter verschoben.
    bench.machine.interpreter.origins[1][0] = 25.0

    assert bench.request("program.start", revision=checked)["status"] == "accepted"

    assert (_calculates_like_the_status(bench), bench.machine.g5x_offset[0]) == (True, 0.0)


def test_a_zero_point_that_returns_only_at_the_start_needs_a_new_check() -> None:
    """# SAFETY: Der Abbruch hat auch die Anzeige verstellt, und der Abgleich gelingt erst jetzt.
    Geprüft wäre dann das falsche System."""
    bench = Bench().ready().homed()
    bench.request("wcs.set_active", wcs="g55")
    bench.loaded([Move(1, 300.0)])
    bench.machine.g5x_offset = (8.0, *(0.0,) * 8)
    bench.machine.interpreter.origins[2] = list(bench.machine.g5x_offset)
    assert bench.request("program.start")["status"] == "accepted"
    bench.run_for(0.2)

    def fall_back(interpreter: Interpreter) -> None:
        interpreter.system = bench.machine.g5x_index = 1
        bench.machine.g5x_offset = (0.0,) * 9

    bench.machine.read_ahead, bench.machine.ignored = fall_back, {"mdi"}
    _stop(bench)
    bench.run_until("idle")
    bench.machine.read_ahead, bench.machine.ignored = lambda _interpreter: None, set()

    response = bench.request("program.start", revision=bench.revision)

    assert response["reason"] == "check_outdated"
    assert "neu prüfen" in str(response["message"])
    assert (bench.machine.g5x_index, bench.machine.g5x_offset[0]) == (2, 8.0)
    assert bench.program["state"] == "aborted"
    assert bench.request("program.start")["status"] == "accepted"


def test_a_running_program_is_not_disturbed_by_the_alignment() -> None:
    """Solange der Interpreter vorausliest, nennt er zu Recht ein anderes System."""
    bench = _in_program()
    bench.machine.interpreter.system = 2
    bench.machine.calls.clear()

    bench.run_for(2.0)

    assert bench.machine.calls == []
    assert bench.program["state"] == "active"


# ---- Programm ------------------------------------------------------------------------------------


def test_a_program_runs_until_its_end_is_certain() -> None:
    """Auch in der Verweilzeit heißt es „läuft", und danach ist die Maschine bereit (B-14, B-25)."""
    bench = _in_program(PART)
    bench.run_until("idle")

    assert bench.activities[-3:] == ["idle", "program", "idle"]
    assert bench.program == {
        "state": "finished",
        "mode": "normal",
        "name": "part.ngc",
        "path": PROGRAM,
        "line": 3,
        "single_block": False,
        "travelled_mm": pytest.approx(55.0),
    }
    assert bench.events("program_ended") == ["Programm „part.ngc“ ist fertig."]

    assert bench.request("program.start")["status"] == "accepted"
    bench.run_until("idle")
    assert len(bench.events("program_ended")) == 2


@pytest.mark.parametrize("blocks", [[], [Dwell(1, 0.01)]])
def test_a_program_too_short_to_be_seen_still_ends(blocks: list[Block]) -> None:
    """LinuxCNC ist damit schneller fertig, als der nächste Takt hinsieht."""
    bench = Bench().ready().homed().loaded(blocks)

    assert bench.request("program.start")["status"] == "accepted"
    bench.run_until("idle")

    assert bench.program["state"] == "finished"


def test_pause_is_shown_only_when_everything_stands() -> None:
    bench = _in_program([Move(1, 60.0), Move(2, 0.0)])

    assert bench.request("program.pause")["status"] == "accepted"
    assert bench.activity == "program"
    bench.run_until("program_paused")
    assert not _moves(bench)
    stood_at = bench.x
    bench.run_for(2.0)
    assert bench.x == stood_at
    assert bench.program["state"] == "active"

    assert bench.request("program.resume")["status"] == "accepted"
    assert bench.activity == "program"
    bench.run_until("idle")
    assert bench.program["state"] == "finished"


def test_a_stop_in_the_program_waits_for_the_operator() -> None:
    """``M0``"""
    bench = _in_program([Move(1, 10.0), Stop(2), Move(3, 0.0)])
    bench.run_until("program_paused")

    assert bench.request("program.resume")["status"] == "accepted"
    bench.run_until("idle")

    assert bench.program["line"] == 3


def test_single_block_stops_after_every_block_and_really_ends() -> None:
    """Nach dem Ende meldet LinuxCNC weiter „angehalten". Ein weiterer Schritt begänne von vorn."""
    bench = Bench().ready().homed().loaded([Move(1, 10.0), Move(2, 0.0)])
    bench.request("program.set_single_block", enabled=True)
    assert bench.request("program.start")["status"] == "accepted"
    bench.run_until("program_paused")
    assert bench.x == 0.0

    # Der erste Schritt liest nur den ersten Satz ein.
    for expected in (0.0, 10.0, 0.0):
        bench.request("program.resume")
        bench.run_for(1.0)
        assert bench.x == expected

    assert bench.activity == "idle"
    assert bench.program["state"] == "finished"
    assert bench.request("program.resume")["reason"] == "wrong_program_state"


def test_after_a_step_it_is_no_pause_until_the_block_is_done() -> None:
    """# SAFETY: Noch steht alles, aber die Achse fährt gleich los (B-14)."""
    bench = _in_single_block([Move(1, 10.0), Move(2, 0.0)])

    assert bench.request("program.resume")["status"] == "accepted"

    assert bench.activity == "program"
    seen = len(bench.activities)
    bench.run_until("program_paused")
    assert bench.x == 10.0
    assert bench.activities[seen:] == ["program_paused"]


def test_a_dwell_in_the_middle_of_a_block_is_no_pause() -> None:
    """# SAFETY: Im Bohrzyklus steht alles still, danach fährt die Achse ohne Bediener zurück."""
    cycle = [Move(1, 10.0), Dwell(1, 1.0), Move(1, 0.0)]
    bench = _in_single_block([*cycle, Move(2, 5.0)])

    bench.request("program.resume")
    bench.run_for(0.9)
    assert (bench.x, _moves(bench)) == (10.0, False)
    assert bench.activity == "program"

    bench.run_until("program_paused")
    assert bench.x == 0.0


def test_a_step_out_of_a_pause_is_done_when_its_motion_is() -> None:
    """# SAFETY: Hier hält der Interpreter an, und die Achse wartet noch auf die Spindel."""
    bench = _in_program([Move(1, 10.0, waits_for_spindle=1.0), Move(2, 0.0)])
    bench.request("program.pause")
    bench.run_until("program_paused")
    bench.request("program.set_single_block", enabled=True)

    assert bench.request("program.resume")["status"] == "accepted"
    bench.run_for(0.3)
    assert (_moves(bench), bench.activity) == (False, "program")

    bench.run_until("program_paused")
    assert bench.x == 10.0


def test_leaving_single_block_never_goes_beyond_the_end_of_the_program() -> None:
    """# SAFETY: LinuxCNC läse sonst hinter M2 weiter und führe, was dort noch steht."""
    bench = _in_single_block([Move(1, 10.0), Move(2, 20.0), End(3), Move(4, 200.0)])
    bench.request("program.resume")
    bench.run_until("program_paused")

    bench.request("program.set_single_block", enabled=False)
    assert bench.request("program.resume")["status"] == "accepted"
    bench.run_until("idle")

    assert bench.x == 20.0
    assert bench.program["state"] == "finished"


def test_single_block_can_be_left_during_a_pause() -> None:
    bench = Bench().ready().homed().loaded([Move(1, 10.0), Move(2, 0.0), Move(3, 5.0)])
    bench.request("program.set_single_block", enabled=True)
    bench.request("program.start")
    bench.run_until("program_paused")

    assert bench.request("program.set_single_block", enabled=False)["status"] == "accepted"
    bench.request("program.resume")
    bench.run_until("idle")

    assert bench.x == 5.0


def test_an_axis_waiting_for_the_spindle_is_not_a_pause() -> None:
    """# SAFETY: Sie steht, fährt aber gleich von selbst los. „Pause" lüde zum Hineingreifen ein."""
    bench = _in_single_block([Move(1, 10.0, waits_for_spindle=1.0), Move(2, 0.0)])

    bench.request("program.resume")
    bench.run_for(0.5)

    assert not _moves(bench)
    assert bench.activity == "program"


def test_a_fault_in_the_program_is_no_regular_end() -> None:
    """LinuxCNC fährt noch bis vor die fehlerhafte Zeile (B-28)."""
    bench = _in_program([Move(1, 30.0), Fault(2, "Bad character 'Q' used"), Move(3, 0.0)])
    bench.run_until("idle")

    assert bench.program["state"] == "failed"
    assert bench.events("linuxcnc_message") == ["Bad character 'Q' used"]
    assert bench.events("program_ended") == [
        "Programm „part.ngc“ wurde in Zeile 1 durch eine Störung beendet. "
        "Das Teil ist nicht fertig."
    ]


@pytest.mark.parametrize(
    ("last", "state"), [(Fault(3, "Bad character 'Q' used"), "failed"), (Move(3, 5.0), "finished")]
)
def test_after_a_program_neither_spindle_nor_coolant_goes_on(last: Block, state: str) -> None:
    """# SAFETY: LinuxCNC schaltet sie nur mit M2 aus. „Bereit" lüde sonst zum Hineingreifen ein."""
    bench = _in_program([Spindle(1), Move(2, 10.0), last])
    bench.machine.flood = 1
    assert bench.machine.spindle_speed > 0

    bench.run_until("idle")

    assert bench.program["state"] == state
    assert (bench.machine.spindle_speed, bench.machine.flood) == (0.0, 0)


@pytest.mark.parametrize("stopped_in", ["program", "program_paused"])
def test_a_stop_leaves_no_spindle_command_behind(stopped_in: str) -> None:
    """# SAFETY: LinuxCNC liest weit voraus und nennt nach einem Abbruch noch einmal die Drehzahl.
    Die Anzeige sagte dann „läuft“, und das nächste ``S`` in MDI galt für ``M3`` (B-207). Ebenso
    genügte danach ``M3`` für eine Drehzahl, die niemand kannte (B-225)."""
    bench = _in_program([Spindle(1), Move(2, 300.0), Move(3, 10.0)])
    bench.run_for(0.3)
    if stopped_in == "program_paused":
        assert bench.request("program.pause")["status"] == "accepted"
        bench.run_until("program_paused")
    bench.machine.speed_read_ahead = 12000.0
    bench.machine.speed_word = 24000.0

    assert bench.request("program.stop")["status"] == "accepted"

    spindle = bench.status["machine"]["spindle"]  # type: ignore[index]
    assert (spindle["direction"], spindle["rpm_set"]) == ("stopped", 0.0)
    bench.run_until("idle")
    assert bench.machine.spindle_speed == bench.machine.speed_read_ahead == 0.0
    spindle = bench.status["machine"]["spindle"]  # type: ignore[index]
    assert spindle["rpm_word"] == 0.0


def test_what_a_program_kept_does_not_outlive_it() -> None:
    """# SAFETY: ``M70`` merkt sich auch die laufende Spindel. Danach startete ``M72`` in MDI sie
    mit der Drehzahl eines früheren Programms, auch nach „Stopp“ und Not-Aus (B-236)."""
    bench = _in_program([Spindle(1), Move(2, 300.0)])
    bench.run_for(0.3)
    bench.machine.kept_speed = 18000.0
    assert bench.request("program.stop")["status"] == "accepted"
    bench.run_until("idle")
    assert bench.machine.kept_speed is None


@pytest.mark.parametrize("turns", [True, False])
def test_a_stop_at_rest_forgets_the_speed_as_well(turns: bool) -> None:
    """# SAFETY: Danach genügte ``M3``, und die Spindel lief wieder an (B-239)."""
    bench = Bench().ready().homed()
    bench.machine.speed_word = 9000.0
    bench.machine.spindle_speed = 9000.0 if turns else 0.0
    bench.run_for(0.1)
    assert bench.request("program.stop")["status"] == "accepted"
    bench.run_until("idle")
    assert (bench.machine.spindle_speed, bench.machine.speed_word) == (0.0, 0.0)
    # Gilt schon keine mehr, ist auch nichts zu tun.
    bench.machine.calls.clear()
    assert bench.request("program.stop")["status"] == "accepted"
    bench.run_for(1.0)
    assert "mdi" not in bench.commands


def test_behind_a_relay_the_only_speed_always_counts() -> None:
    """Dort ändert das ``S`` nichts. Ohne eines war jedes ``M3`` gesperrt, nach jedem Lauf neu
    (B-238)."""
    bench = Bench(resting_speed=24000.0).ready().homed()
    assert bench.machine.speed_word == 24000.0
    bench.loaded([Spindle(1), Move(2, 10.0), End(3)])
    bench.machine.speed_word = 9000.0
    assert bench.request("program.start", checked_range=None)["status"] == "accepted"
    bench.run_until("idle")
    assert (bench.machine.spindle_speed, bench.machine.speed_word) == (0.0, 24000.0)


@pytest.mark.parametrize("line", ["T5 M6 M3", "O<CHANGE> CALL [5] [9000]", "T5 M6"])
def test_behind_a_relay_a_typed_tool_change_switches_nothing_off(line: str) -> None:
    """# SAFETY: „T5 M6 M3“ lief kurz an, dann schaltete der Service sie wieder aus. Das nächste G1
    fuhr mit stehender Spindel (B-261)."""
    bench = Bench(resting_speed=24000.0).ready().homed()
    bench.request("mdi.execute", line="G0 X2")
    bench.run_until("idle")
    bench.machine.speed_word = 9000.0
    bench.request("mdi.execute", line=line)
    bench.run_until("tool_change")
    bench.request("tool_change.confirm", request=1, tool=5)
    bench.run_until("idle")
    assert bench.machine.spindle_speed == (0.0 if line == "T5 M6" else 9000.0)


def test_a_program_leaves_a_spindle_alone_that_was_switched_on_by_hand() -> None:
    bench = Bench().ready().homed().loaded([Move(1, 20.0), End(2)])
    bench.machine.spindle_speed = bench.machine.speed_word = 12000.0
    bench.run_for(0.1)

    assert bench.request("program.start", checked_range=None)["status"] == "accepted"
    bench.run_for(0.2)

    assert bench.machine.spindle_speed == bench.machine.speed_word == 12000.0
    # Nach dem Ende gilt sie nicht mehr. Das nächste ``M3`` braucht wieder ein eigenes ``S``.
    bench.run_until("idle")
    assert bench.machine.speed_word == 0.0


def test_a_regular_end_is_not_aborted() -> None:
    bench = _in_program([Spindle(1), Move(2, 10.0), End(3)])
    bench.machine.calls.clear()

    bench.run_until("idle")

    assert bench.program["state"] == "finished"
    assert "abort" not in bench.commands


def test_every_program_begins_like_its_preview() -> None:
    """# SAFETY: Ein liegen gebliebenes G91 oder G20 führe sonst woandershin als gezeigt (B-67)."""
    bench = _in_program()

    linuxcnc = LinuxCncDouble
    assert bench.machine.calls == [
        ("set_block_delete", True),
        ("mode", linuxcnc.MODE_MDI),
        ("mdi", "G40"),
        ("mdi", f"{PROGRAM_START_CODES} M48"),
        ("mdi", "G54 G10 L2 P1 X0.000000000 Y0.000000000 Z0.000000000 R0.000000000"),
        ("mdi", "G49"),
        ("mdi", "G92.2"),
        ("mode", linuxcnc.MODE_AUTO),
        ("auto", linuxcnc.AUTO_RUN, 0),
    ]


_RANGE = {
    "min": {"x": 0.0, "y": -1.0, "z": -5.0},
    "max": {"x": 40.0, "y": 1.0, "z": 0.0},
}


def test_a_program_that_leaves_the_checked_range_is_stopped() -> None:
    """# SAFETY: Das letzte Netz. Was auch immer die Prüfung nicht wusste, die Achse hält kurz
    hinter dem Bereich an, den der Bediener gesehen hat."""
    bench = Bench().ready().homed().loaded([Move(1, 40.0), Move(2, 200.0)])

    assert bench.request("program.start", checked_range=_RANGE)["status"] == "accepted"
    bench.run_until("idle")

    assert bench.program["state"] == "failed"
    assert 40.1 < bench.x < 45.0
    (reason,) = bench.events("sequence_failed")
    assert reason.startswith("Achse X verlässt den geprüften Bereich von 0,00 bis 40,00 mm.")


def test_the_net_still_holds_after_an_error() -> None:
    """# SAFETY: Nach einem Fehler beim Vorauslesen fährt LinuxCNC weiter bis zu dieser Zeile. Bis
    dahin sah niemand mehr nach, und X fuhr bis 300 statt 50."""
    bench = Bench().ready().homed()
    bench.loaded([Move(1, 40.0), Move(2, 200.0), Fault(3, "No characters found")])

    assert bench.request("program.start", checked_range=_RANGE)["status"] == "accepted"
    bench.run_until("idle")

    assert bench.program["state"] == "failed"
    assert 40.1 < bench.x < 45.0


@pytest.mark.parametrize("checked_range", [_RANGE, None])
def test_a_program_inside_its_range_is_left_alone(checked_range: object) -> None:
    """``None`` heißt: Die Prüfung kennt den Bereich nicht, und der Bediener hat das bestätigt."""
    target = 40.05 if checked_range else 200.0
    bench = Bench().ready().homed().loaded([Move(1, target)])

    assert bench.request("program.start", checked_range=checked_range)["status"] == "accepted"
    bench.run_until("idle")

    assert (bench.program["state"], bench.x) == ("finished", target)


def test_a_program_that_never_ran_is_refused_and_stays_loaded() -> None:
    bench = Bench().ready().homed().loaded([Fault(1, "Unknown word")])

    response = bench.request("program.start")

    assert response["message"] == "LinuxCNC meldet: Unknown word"
    assert bench.program["state"] == "loaded"
    assert bench.activity == "idle"
    assert bench.events("program_ended") == []


def test_a_program_that_never_ran_leaves_nothing_behind() -> None:
    """# SAFETY: Ein Programm in Zoll wurde abgelehnt und hieß weiter „geladen“. Seine Einheit galt
    als getippt, und aus 2 mm wurden 50,8."""
    codes = ("G20", "G91", "G93")
    bench = Bench().ready().homed().loaded([Fault(1, "Unknown word", after=codes)])
    assert bench.request("program.start")["status"] == "rejected"
    bench.run_until("idle")

    assert _modes(bench) == _START


def test_a_program_that_never_ran_leaves_the_selected_system() -> None:
    bench = Bench().ready().homed().loaded([Fault(1, "Unknown word")])

    def begins_with_g55(_interpreter: Interpreter) -> None:
        # Nichts wartete davor, also war es schon ausgeführt.
        bench.machine.interpreter.system = bench.machine.g5x_index = 2

    bench.machine.read_ahead = begins_with_g55
    bench.request("program.start")
    bench.machine.read_ahead = lambda _interpreter: None
    bench.run_until("idle")

    assert (bench.machine.g5x_index, bench.machine.interpreter.system) == (1, 1)


def test_an_estop_while_tidying_up_does_not_spoil_a_finished_part() -> None:
    """Steht alles und steht nichts mehr aus, ist das Teil fertig, was auch immer danach kommt."""
    bench = _in_program([Move(1, 10.0), End(2)])
    bench.machine.calls.clear()
    while "mdi" not in bench.commands:
        bench.run_for(TICK_SECONDS)

    bench.chain.estop_chain_closed = False
    bench.run_until("estop")
    bench.run_for(0.2)

    assert bench.program["state"] == "finished"


def test_an_error_without_a_word_is_still_an_error() -> None:
    """# SAFETY: Mit ``(ABORT,)`` bricht sich ein Programm selbst ab. Es hieß trotzdem „fertig“."""
    bench = _in_program([Move(1, 30.0), Fault(2, " "), Move(3, 0.0)])

    bench.run_until("idle")

    assert bench.program["state"] == "failed"
    assert bench.events("linuxcnc_message") == ["Abbruch ohne Angabe eines Grundes."]


@pytest.mark.parametrize("what", ["atspeed", "index"])
def test_what_linuxcnc_still_remembers_of_an_abort_is_no_fault(what: str) -> None:
    """Es meldet bei der nächsten Fahrt, worauf eine frühere gewartet hat (B-219)."""
    bench = _in_program(PART)
    bench.machine.report(f"Was waiting for {what} on motion id 3, but reached id 6")
    bench.run_until("idle")

    assert bench.program["state"] == "finished"
    assert bench.events("linuxcnc_message") == []


def test_a_note_from_the_program_is_no_fault() -> None:
    """``(MSG,…)`` machte früher aus jedem Lauf einen gestörten (B-18)."""
    bench = _in_program(PART)
    bench.machine.report("Bitte Spannung prüfen", LinuxCncDouble.OPERATOR_DISPLAY)
    bench.run_until("idle")

    (event,) = [event for event in bench.sent("event") if event["name"] == "linuxcnc_message"]
    assert (event["severity"], event["message"]) == ("info", "Bitte Spannung prüfen")
    assert bench.program["state"] == "finished"


@pytest.mark.parametrize(
    ("how", "outcome"),
    [
        ("estop", "failed"),
        ("following error", "failed"),
        ("machine.disable", "aborted"),
        ("program.stop", "aborted"),
    ],
)
def test_the_outcome_names_who_ended_the_program(how: str, outcome: str) -> None:
    """Ein halbfertiges Teil galt früher als fertig (B-28)."""
    bench = _in_program()
    if how == "estop":
        bench.chain.estop_chain_closed = False
    elif how == "following error":
        bench.machine.report("joint 0 following error")
        bench.machine.lose_power(RESET, by_linuxcnc=False)
    else:
        bench.request(how)
    bench.run_for(1.0)

    assert bench.program["state"] == outcome
    assert bench.program["line"] == 1
    assert len(bench.events("program_ended")) == 1


@pytest.mark.parametrize("fault", [False, True], ids=["stopped", "error in the program"])
def test_an_interrupted_run_is_remembered_until_somebody_has_looked(fault: bool) -> None:
    """# SAFETY: Meist steht der Fräser noch im Teil, auch wenn jemand danach eine berichtigte
    Fassung lädt, nur die Spindel warmlaufen lässt oder mit einem kleinen Programm Z um einen
    Millimeter hebt (B-137). Beim Start zog er quer hindurch, und niemand fragte."""
    bench = _in_program([Move(1, 30.0), Fault(2, "Zu tief"), Move(3, 0.0)] if fault else PART)
    assert _was_interrupted(bench) is False
    bench.machine.axes[2].position = -20.0
    if not fault:
        bench.request("program.stop")
    bench.run_until("idle")
    assert _was_interrupted(bench) is True

    bench.machine.programs["/programs/next.ngc"] = PART
    bench.request("program.load", name="next.ngc", path="/programs/next.ngc")
    assert (bench.program["state"], _was_interrupted(bench)) == ("loaded", True)

    for depth, confirmed in ((-20.0, False), (-19.0, False), (-5.0, True)):
        assert bench.request("program.start", height_confirmed=confirmed)["status"] == "accepted"
        expected = not confirmed
        bench.machine.axes[2].position = depth
        bench.run_until("idle")
        assert (bench.program["state"], _was_interrupted(bench)) == ("finished", expected)


def test_on_top_the_cutter_has_left_the_workpiece() -> None:
    """Der Dialog rät, Z nach oben zu fahren. Wer das getan hat, wird nicht noch einmal gefragt,
    auch wenn er das Werkzeug danach wieder über das Teil stellt."""
    bench = _in_program()
    bench.machine.axes[2].position = -20.0
    bench.request("program.stop")
    bench.run_until("idle")

    for height, expected in ((-0.5, True), (0.0, False), (-20.0, False)):
        bench.machine.axes[2].position = height
        bench.run_for(0.1)
        assert _was_interrupted(bench) is expected


def test_without_a_reference_nobody_knows_where_the_top_is() -> None:
    """# SAFETY: Nach dem Ausschalten nennt die Steuerung irgendeine Höhe, vielleicht auch 0."""
    bench = _in_program()
    bench.machine.axes[2].position = -20.0
    bench.request("machine.disable")
    bench.run_until("off")
    bench.machine.axes[2].position = 0.0
    bench.run_for(0.1)
    assert _was_interrupted(bench) is True


def _was_interrupted(bench: Bench) -> object:
    machine = bench.status["machine"]
    assert isinstance(machine, Mapping)
    return machine["run_interrupted"]


def test_a_program_can_be_loaded_while_the_machine_is_off() -> None:
    bench = Bench().ready()
    bench.machine.programs[PROGRAM] = PART
    assert bench.activity == "estop"

    load = {"name": "part.ngc", "path": PROGRAM}
    assert bench.request("program.load", **load)["status"] == "accepted"
    assert bench.program["state"] == "loaded"
    assert bench.request("program.start")["reason"] == "estop_active"


def test_a_file_that_linuxcnc_cannot_open_is_refused() -> None:
    bench = Bench().ready().homed()

    response = bench.request("program.load", name="gone.ngc", path="/programs/gone.ngc")

    assert response["reason"] == "not_executed"
    assert bench.program["state"] == "none"
    assert bench.request("program.start")["reason"] == "program_not_loaded"


# ---- Werkzeug, Overrides, Übriges ----------------------------------------------------------------


def test_a_tool_change_waits_for_the_matching_confirmation() -> None:
    """# SAFETY: Zwei Wechsel nacheinander sind zwei Anforderungen, auch beim selben Werkzeug."""
    bench = _in_program([ToolChange(1, 5), Move(2, 5.0), ToolChange(3, 5), Move(4, 0.0)])
    bench.run_until("tool_change")
    assert _tool_change(bench) == {"request": 1, "tool": 5}
    bench.run_for(3.0)
    assert bench.x == 0.0

    assert bench.request("tool_change.confirm", request=1, tool=5)["status"] == "accepted"
    assert bench.machine.tool_confirmed is False
    bench.run_until("tool_change")
    assert _tool_change(bench) == {"request": 2, "tool": 5}

    late = bench.request("tool_change.confirm", request=1, tool=5)
    other = bench.request("tool_change.confirm", request=2, tool=6)
    assert (late["reason"], other["reason"]) == ("wrong_program_state",) * 2
    bench.run_for(1.0)
    assert (bench.activity, bench.machine.tools_taken) == ("tool_change", [5])

    bench.request("tool_change.confirm", request=2, tool=5)
    bench.run_until("idle")
    assert bench.program["state"] == "finished"


def test_one_confirmation_never_counts_for_two_tools() -> None:
    """# SAFETY: Zwischen zwei Wechseln zieht LinuxCNC die Anforderung nur kurz zurück.

    Hier so kurz, dass kein Takt es sieht.
    """
    bench = _in_program([ToolChange(1, 5), ToolChange(2, 6), Move(3, 50.0)])
    bench.run_until("tool_change")

    assert bench.request("tool_change.confirm", request=1, tool=5)["status"] == "accepted"
    bench.run_for(3.0)

    assert _tool_change(bench) == {"request": 2, "tool": 6}
    assert (bench.machine.tools_taken, bench.x) == ([5], 0.0)
    assert bench.request("tool_change.confirm", request=2, tool=6)["status"] == "accepted"
    bench.run_until("idle")
    assert bench.x == 50.0


def test_stop_ends_the_wait_for_a_tool() -> None:
    bench = _in_program([ToolChange(1, 5), Move(2, 50.0)])
    bench.run_until("tool_change")

    assert bench.request("program.stop")["status"] == "accepted"

    assert bench.activity == "idle"
    assert _tool_change(bench) is None
    assert (
        bench.request("tool_change.confirm", request=1, tool=5)["reason"] == "wrong_program_state"
    )


def test_two_devices_that_confirm_at_once_both_get_their_answer() -> None:
    bench = _in_program([ToolChange(1, 5), Move(2, 50.0)])
    bench.run_until("tool_change")

    first = bench.send("tool_change.confirm", request=1, tool=5)
    second = bench.send("tool_change.confirm", request=1, tool=5)

    assert bench.answer(first)["status"] == "accepted"
    assert bench.answer(second)["reason"] == "wrong_program_state"


# ---- Abgebrochener Werkzeugwechsel ---------------------------------------------------------------


def _doubts(bench: Bench) -> list[object]:
    """Was jeder Status nach der letzten Anforderung über die Spindel sagt, ohne Wiederholung."""
    seen: list[object] = []
    for status in bench.sent("status"):
        machine = cast(Mapping[str, object], status["machine"])
        if machine["tool_change"] is not None:
            seen.clear()
        elif not seen or seen[-1] != machine["aborted_change"]:
            seen.append(machine["aborted_change"])
    return seen


def _doubtful(in_spindle: int = 5) -> Bench:
    """LinuxCNC wartete auf T6, dann kam ein Stopp. Vielleicht steckt es schon."""
    bench = _in_program([ToolChange(1, 6), Move(2, 50.0)])
    bench.machine.tool_in_spindle = in_spindle
    bench.machine.tool_table = (ToolEntry(in_spindle), ToolEntry(5), ToolEntry(6))
    bench.run_until("tool_change")
    bench.request("program.stop")
    assert _doubts(bench) == [{"wanted": [6], "in_spindle": in_spindle}]
    return bench


@pytest.mark.parametrize(("in_spindle", "goes_on"), [(5, "mit T5"), (0, "mit einer leeren")])
def test_after_an_aborted_change_nobody_knows_which_tool_is_in(
    in_spindle: int, goes_on: str
) -> None:
    """# SAFETY: LinuxCNC rechnet mit dem alten weiter und fragt auch später nicht danach. Es gibt
    keinen Augenblick, in dem die Maschine bereit ist und das noch nicht im Status steht."""
    bench = _doubtful(in_spindle)
    bench.run_for(1.0)

    assert _doubts(bench) == [{"wanted": [6], "in_spindle": in_spindle}]
    (message,) = bench.events("tool_change_aborted")
    assert "T6 wurde abgebrochen" in str(message) and goes_on in str(message)
    # SAFETY: Dort gelten Nummer und Länge zusammen. „M61“ allein lässt die alte Länge gelten.
    assert "unter „Werkzeuge“ angeben, was wirklich in der Spindel steckt." in str(message)


@pytest.mark.parametrize("in_spindle", [0, 5])
def test_an_estop_right_after_the_confirmation_aborts_as_well(in_spindle: int) -> None:
    """Bestätigt war es schon, genommen hat LinuxCNC es nicht mehr."""
    bench = _in_program([ToolChange(1, 6), Move(2, 50.0)])
    bench.machine.tool_in_spindle = in_spindle
    bench.run_until("tool_change")
    bench.machine._run_blocks = lambda _now: None  # type: ignore[method-assign]
    bench.send("tool_change.confirm", request=1, tool=6)
    bench.chain.estop_chain_closed = False
    bench.run_for(1.0)

    assert _doubts(bench) == [{"wanted": [6], "in_spindle": in_spindle}]
    assert len(bench.events("tool_change_aborted")) == 1


def test_nobody_zeroes_z_with_the_length_of_a_tool_that_may_be_out() -> None:
    """# SAFETY: T6 steckt schon, da fällt ihm ein, dass Z für dieses Teil noch nicht genullt ist.
    Er drückt „Stopp“ und nullt damit. LinuxCNC rechnet noch mit den 50 mm von T5, und mit „G43 H6“
    im Programm führe T6 um den Unterschied zu tief."""
    bench = _doubtful()
    machine = bench.machine
    machine.tool_table = (ToolEntry(5, 50.0), ToolEntry(5, 50.0), ToolEntry(6, 30.0))
    machine.axes[2].position = -40.0
    # Ohne Länge nullt er so, wie auch sein Programm rechnet.
    assert bench.zeroes("z")["status"] == "accepted"
    before = machine.g5x_offset[2]
    machine.interpreter.tool_offset = machine.tool_offset = (0.0, 0.0, 50.0, *(0.0,) * 6)

    refused = bench.zeroes("z")

    assert (refused["status"], machine.g5x_offset[2]) == ("rejected", before)
    told = str(refused["message"])
    assert "abgebrochen" in told and "Länge von 50 mm" in told
    assert "Bitte unter „Werkzeuge“ angeben, was wirklich in der Spindel steckt." in told
    assert bench.zeroes("x")["status"] == "accepted"
    # Nennt er, was steckt, geht es.
    bench.request("mdi.execute", line="M61 Q5")
    bench.run_for(1.0)
    assert bench.zeroes("z")["status"] == "accepted"


def test_a_typed_change_can_be_aborted_as_well() -> None:
    """Auch ohne ein geladenes Programm."""
    bench = Bench().ready().homed()
    bench.request("mdi.execute", line="T5 M6")
    bench.run_until("tool_change")
    bench.request("program.stop")
    bench.run_for(1.0)

    assert _doubts(bench) == [{"wanted": [5], "in_spindle": 0}]
    assert len(bench.events("tool_change_aborted")) == 1


def test_a_completed_change_worries_nobody() -> None:
    """LinuxCNC nennt das neue Werkzeug erst etwas später."""
    bench = _in_program([ToolChange(1, 5), Move(2, 50.0)])
    bench.run_until("tool_change")
    bench.request("tool_change.confirm", request=1, tool=5)
    bench.run_until("idle")

    assert _doubts(bench)[-1] is None
    assert bench.events("tool_change_aborted") == []


def test_emptying_an_empty_spindle_leaves_no_doubt() -> None:
    bench = _in_program([ToolChange(1, 0), Move(2, 50.0)])
    bench.run_until("tool_change")
    bench.request("program.stop")
    bench.run_for(1.0)

    assert _doubts(bench) == [None]
    assert bench.events("tool_change_aborted") == []


def test_naming_the_tool_ends_the_doubt() -> None:
    """``M61 Q6`` in MDI. Danach ist es das richtige, auch wenn T5 wieder an die Reihe kommt."""
    bench = _doubtful()
    bench.machine.tool_in_spindle = 6
    bench.run_for(0.2)
    bench.machine.tool_in_spindle = 5
    bench.run_for(0.2)

    assert _doubts(bench)[-1] is None


def _with_tools(*tools: tuple[int, float]) -> Bench:
    bench = Bench().ready().homed()
    bench.machine.tool_table = tuple(ToolEntry(*tool) for tool in ((0, 0.0), *tools))
    return bench


def _told(bench: Bench) -> object:
    machine = bench.status["machine"]
    assert isinstance(machine, dict)
    return machine["tool_told"]


def test_a_tool_is_named_with_its_length() -> None:
    """# SAFETY: Von Hand waren das zwei Zeilen. Wer nach „M61 Q5“ das „G43 H5“ vergaß, fuhr mit der
    Länge des vorigen Werkzeugs."""
    bench = _with_tools((3, 45.0), (5, 60.0))
    assert _told(bench) is False, "LinuxCNC beginnt mit einer leeren Spindel, und das sagt nichts"

    assert bench.request("tool.set_in_spindle", tool=5, length_mm=60.0)["status"] == "accepted"
    assert (bench.machine.tool_in_spindle, bench.machine.tool_offset[2]) == (5, 60.0)
    assert _told(bench) is True
    assert bench.request("tool.set_in_spindle", tool=0, length_mm=0.0)["status"] == "accepted"
    assert (bench.machine.tool_in_spindle, bench.machine.tool_offset[2]) == (0, 0.0)


def test_who_says_that_the_spindle_is_empty_has_looked_as_well() -> None:
    """Nach dem Start ändert sich dabei nichts. Trotzdem steht es danach fest."""
    bench = _with_tools()
    assert bench.request("tool.set_in_spindle", tool=0, length_mm=0.0)["status"] == "accepted"
    assert _told(bench) is True


@pytest.mark.parametrize("length_mm", [45.0, 59.99])
def test_a_tool_with_another_length_is_not_accepted(length_mm: float) -> None:
    """# SAFETY: Der Service nennt, womit er rechnet. LinuxCNC hat inzwischen andere Werkzeuge."""
    bench = _with_tools((5, 60.0))
    answer = bench.request("tool.set_in_spindle", tool=5, length_mm=length_mm)
    assert answer["status"] == "rejected"
    assert answer["message"] == "LinuxCNC hat T5 nicht übernommen."
    assert _told(bench) is False


def test_naming_a_tool_ends_the_doubt_after_an_aborted_change() -> None:
    bench = _with_tools((5, 60.0), (6, 70.0))
    bench.machine.requested_tool = 6
    bench.run_for(0.1)
    bench.request("program.stop")
    bench.machine.requested_tool = None
    bench.run_for(1.0)
    machine = bench.status["machine"]
    assert isinstance(machine, dict) and machine["aborted_change"] is not None
    assert bench.request("tool.set_in_spindle", tool=6, length_mm=70.0)["status"] == "accepted"
    machine = bench.status["machine"]
    assert isinstance(machine, dict) and machine["aborted_change"] is None


@pytest.mark.parametrize(("tool", "speed"), [(5, 12000.0), (6, 0.0)])
def test_a_new_tool_needs_a_speed_of_its_own(tool: int, speed: float) -> None:
    """# SAFETY: „M3“ drehte es sonst so schnell wie das vorige (B-289). Ist es dasselbe wie vorher,
    hat nur jemand nachgesehen."""
    bench = _with_tools((5, 60.0), (6, 70.0))
    bench.request("tool.set_in_spindle", tool=5, length_mm=60.0)
    bench.request("mdi.execute", line="S12000")
    bench.run_for(1.0)
    length = {5: 60.0, 6: 70.0}[tool]
    assert bench.request("tool.set_in_spindle", tool=tool, length_mm=length)["status"] == "accepted"
    bench.run_for(1.0)
    assert bench.machine.speed_word == speed


@pytest.mark.parametrize("line", ["G0 X1 (M61 Q5)", "/M61 Q5", " / M61 Q5", "#<m61>=5"])
def test_a_line_that_only_looks_like_naming_the_tool_leaves_the_doubt(line: str) -> None:
    """``/M61 Q5`` überliest LinuxCNC. Danach fragte trotzdem niemand mehr nach dem Werkzeug."""
    bench = _doubtful()

    assert bench.request("mdi.execute", line=line)["status"] == "accepted"
    bench.run_until("idle")

    assert _doubts(bench)[-1] == {"wanted": [6], "in_spindle": 5}


@pytest.mark.parametrize("line", ["M61 Q5", "m 061 q5 (T5 steckt)", "M61. Q5"])
def test_naming_the_old_tool_ends_the_doubt_as_well(line: str) -> None:
    """An der Nummer in LinuxCNC ändert sich nichts. Nachgesehen hat trotzdem jemand."""
    bench = _doubtful()

    assert bench.request("mdi.execute", line=line)["status"] == "accepted"
    bench.run_until("idle")

    assert _doubts(bench)[-1] is None


def test_after_two_aborted_changes_either_tool_may_be_in() -> None:
    """T6 steckte schon, dann brach auch der Wechsel auf T7 ab. Von T6 war keine Rede mehr."""
    bench = _doubtful()
    for number, tool in enumerate((7, 6), start=2):
        bench.request("mdi.execute", line=f"T{tool} M6")
        bench.run_until("tool_change")
        assert _tool_change(bench) == {"request": number, "tool": tool}
        bench.request("program.stop")
        bench.run_for(1.0)
        # Das zuletzt verlangte steht hinten.
        assert _doubts(bench)[-1] == {"wanted": [13 - tool, tool], "in_spindle": 5}
    assert "auf T6" in str(bench.events("tool_change_aborted")[-1])


@pytest.mark.parametrize(("ending", "doubt"), [("confirmed", False), ("stopped", True)])
def test_only_an_emptied_spindle_is_surely_empty(ending: str, doubt: bool) -> None:
    """LinuxCNC hielt sie die ganze Zeit für leer. An seiner Nummer ändert sich dabei nichts."""
    bench = _doubtful(in_spindle=0)
    bench.loaded([ToolChange(1, 0)])
    bench.request("program.start")
    bench.run_until("tool_change")
    if ending == "confirmed":
        assert bench.request("tool_change.confirm", request=2, tool=0)["status"] == "accepted"
    else:
        bench.request("program.stop")
    bench.run_for(1.0)

    assert (_doubts(bench)[-1] is not None) is doubt


def test_the_doubt_ends_when_the_operator_has_looked() -> None:
    """# SAFETY: Nur ein Start, vor dem jemand gefragt wurde, beantwortet die Frage."""
    bench = _doubtful()
    bench.loaded([Move(1, 20.0)])
    assert bench.request("program.start")["status"] == "accepted"
    bench.run_until("idle")
    assert _doubts(bench)[-1] == {"wanted": [6], "in_spindle": 5}

    bench.machine.ignored = {"mode 2"}
    assert bench.request("program.start", tool_confirmed=True)["status"] == "rejected"
    assert _doubts(bench)[-1] == {"wanted": [6], "in_spindle": 5}

    bench.machine.ignored = set()
    assert bench.request("program.start", tool_confirmed=True)["status"] == "accepted"
    assert _doubts(bench)[-1] is None


def test_a_confirmation_never_stays_behind() -> None:
    """# SAFETY: Sonst bestätigte sie den nächsten Wechsel von allein (B-16)."""
    bench = _in_program([ToolChange(1, 5), Move(2, 50.0)])
    bench.run_until("tool_change")
    bench.machine._run_blocks = lambda _now: None  # type: ignore[method-assign]

    response = bench.request("tool_change.confirm", request=1, tool=5)
    bench.run_until("idle")

    assert response["reason"] == "not_executed"
    assert bench.machine.tool_confirmed is False
    assert bench.program["state"] == "failed"


def test_a_tool_change_from_a_typed_line_can_be_confirmed() -> None:
    bench = Bench().ready().homed()
    assert bench.request("mdi.execute", line="T5 M6")["status"] == "accepted"
    bench.run_until("tool_change")

    assert bench.request("tool_change.confirm", request=1, tool=5)["status"] == "accepted"
    bench.run_until("idle")

    assert bench.events("sequence_failed") == []


@pytest.mark.parametrize(
    ("line", "speed"),
    [
        ("T5 M6", 0.0),
        # Wer dabei eine nennt, meint sie auch, selbst wenn es wieder dieselbe ist.
        ("T5 M6 S9000", 9000.0),
        ("T5 M6 S18000", 18000.0),
        # Für welches Werkzeug ein Unterprogramm eine nennt, weiß niemand (B-268).
        ("O<CHANGE> CALL [5] [9000]", 0.0),
        ("O<CHANGE> CALL [5] [18000]", 0.0),
        # Von Hand eingesetzt und mit M61 genannt, ist es ebenso ein neues (B-289).
        ("M61 Q5", 0.0),
        ("M61 Q5 S9000", 9000.0),
        ("G0 X1", 18000.0),
    ],
)
def test_after_a_typed_tool_change_a_new_speed_is_needed(line: str, speed: float) -> None:
    """# SAFETY: „M3 S18000“, „T5 M6“, „M3“: Der große Fräser lief so schnell wie der kleine davor,
    und anders als im Programm fragte niemand (B-244)."""
    bench = _with_tools((5, 0.0))
    # Die erste Zeile stellt den Grundzustand her.
    bench.request("mdi.execute", line="G0 X2")
    bench.run_until("idle")
    bench.machine.speed_word = 18000.0
    bench.request("mdi.execute", line=line)
    if "M6 " in f"{line} " or "CHANGE" in line:
        bench.run_until("tool_change")
        bench.request("tool_change.confirm", request=1, tool=5)
    bench.run_until("idle")
    # Mit „S0“ allein gälte M3 weiter: Der nächste Vorschub wartete ohne Ende.
    assert (bench.machine.speed_word, bench.machine.spindle_speed) == (speed, 0.0)
    # Wer sie eben noch laufen sah, muss es erfahren. Sonst führe er mit stehendem Fräser ins Teil.
    told = bench.events("sequence_failed")
    assert ["Die Spindel ist wieder aus" in text for text in told] == [True] * ("CHANGE" in line)
    if line == "M61 Q5":
        # Kennt LinuxCNC das Werkzeug nicht, hält es alles an, und die Drehzahl ist auch weg.
        assert bench.machine.tool_in_spindle == 5


@pytest.mark.parametrize("resting_speed", [0.0, 24000.0], ids=["Drehzahl", "Relais"])
@pytest.mark.parametrize("turning", [3, 4])
@pytest.mark.parametrize(
    ("line", "speed", "stays_on", "is_told"),
    [
        ("O<TURN> CALL", 0.0, False, True),
        ("O<TURN> CALL", 9000.0, True, False),
        ("G0 X1", 0.0, False, False),
    ],
)
def test_no_subprogram_leaves_the_spindle_on_without_a_speed(
    resting_speed: float, line: str, speed: float, stays_on: bool, is_told: bool, turning: int
) -> None:
    """# SAFETY: Der nächste Vorschub wartete ohne Ende, und ein „S12000“ allein schaltete sie ein
    (B-268)."""
    bench = Bench(resting_speed=resting_speed).ready().homed()
    bench.request("mdi.execute", line="G0 X2")
    bench.run_until("idle")
    bench.machine.speed_word, bench.machine.turning_code = speed, turning
    bench.request("mdi.execute", line=line)
    bench.run_until("idle")
    assert bench.machine.mcodes[2] == (turning if stays_on else 5)
    told = bench.events("sequence_failed")
    assert ["Die Spindel ist wieder aus" in text for text in told] == [True] * is_told


def _with_a_turning_spindle() -> Bench:
    """„M3 S18000“ hat jemand von Hand eingegeben."""
    bench = Bench().ready().homed()
    # Die erste Zeile stellt den Grundzustand her.
    bench.request("mdi.execute", line="G0 X2")
    bench.run_until("idle")
    bench.machine.speed_word = 18000.0
    bench.request("mdi.execute", line="O<TURN> CALL")
    bench.run_until("idle")
    assert bench.machine.spindle_speed == 18000.0
    return bench


def test_a_tool_named_while_it_turns_stays_the_same_one() -> None:
    """Dann war nur seine Nummer falsch. Ausgehen darf die Spindel davon nicht."""
    bench = _with_a_turning_spindle()
    bench.machine.tool_table = (ToolEntry(), ToolEntry(5))
    bench.request("mdi.execute", line="M61 Q5")
    bench.run_until("idle")
    assert (bench.machine.speed_word, bench.machine.spindle_speed) == (18000.0, 18000.0)
    assert bench.events("sequence_failed") == []


@pytest.mark.parametrize("begins", [False, True], ids=["gleich abgelehnt", "schon angenommen"])
def test_whoever_mistypes_learns_that_the_spindle_went_off(begins: bool) -> None:
    """# SAFETY: Nach einem Tippfehler hält LinuxCNC alles an, auch die Spindel. Die Antwort nannte
    nur den Fehler, und das nächste G1 fuhr mit stehendem Fräser (B-270)."""
    bench = _with_a_turning_spindle()

    def mistype() -> str:
        response = bench.request("mdi.execute", line="G0 X30" if begins else "G0 X9999")
        assert response["status"] == ("accepted" if begins else "rejected")
        if begins:
            bench.run_for(0.2)
            bench.machine.report("Linear move on line 0 would exceed X's positive limit")
        bench.run_until("idle")
        return bench.events("sequence_failed")[-1] if begins else str(response["message"])

    told = mistype()
    assert told.startswith("Die Spindel ist dabei ausgegangen. ")
    assert "would exceed X's positive limit" in told
    assert bench.machine.spindle_speed == 0.0
    # Stand sie schon, ist auch nichts zu sagen.
    assert "Spindel" not in mistype()


def test_whatever_fails_says_that_the_spindle_went_off() -> None:
    """# SAFETY: Angehalten wird nach jedem Vorgang, der scheitert, nicht nur nach einer Zeile in
    MDI. Hier ist es ein Schritt."""
    bench = _with_a_turning_spindle()
    bench.request("jog.increment", **{**STEP, "distance_mm": 30.0})
    bench.run_for(0.2)
    bench.machine.report("Linear move on line 0 would exceed X's positive limit")
    bench.run_until("idle")
    (told,) = bench.events("sequence_failed")
    assert told.startswith("Die Spindel ist dabei ausgegangen. ")
    assert bench.machine.spindle_speed == 0.0


def test_a_line_that_never_reaches_linuxcnc_leaves_the_spindle_alone() -> None:
    bench = _with_a_turning_spindle()
    response = bench.request("mdi.execute", line="M99")
    assert response["reason"] == "invalid_params"
    assert "Spindel" not in str(response["message"])
    assert bench.machine.spindle_speed == 18000.0


def test_who_switches_the_machine_off_needs_no_word_about_the_spindle() -> None:
    bench = _with_a_turning_spindle()
    bench.request("mdi.execute", line="G0 X30")
    bench.run_for(0.2)
    bench.machine.lose_power(OFF)
    bench.run_for(0.5)
    assert ["Spindel" in text for text in bench.events("sequence_failed")] == [False]


def test_the_status_names_the_moment_the_spindle_was_last_switched() -> None:
    """Was der Umrichter davor gemessen hat, sagt nichts mehr."""
    bench = Bench().ready()

    def switched_at() -> object:
        bench.run_for(0.1)
        return bench.status["machine"]["spindle"]["switched_at"]  # type: ignore[index]

    assert switched_at() is None
    before = bench.clock.now
    bench.machine.spindle_speed = 12000.0
    on = switched_at()
    assert isinstance(on, float) and before <= on <= bench.clock.now
    bench.machine.spindle_speed = 9000.0
    assert switched_at() == on
    bench.machine.spindle_speed = 0.0
    off = switched_at()
    assert isinstance(off, float) and off > on


def test_overrides_work_during_a_program_and_only_when_switched_on() -> None:
    bench = _in_program()

    for target, value in (("feed", 50.0), ("rapid", 25.0), ("spindle", 120.0)):
        response = bench.request("override.set", target=target, value=value)
        assert response["status"] == "accepted"
    assert bench.machine.feedrate_value == 0.5
    assert bench.machine.rapidrate_value == 0.25
    assert bench.machine.spindle_value == 1.2
    assert bench.activity == "program"

    bench.request("machine.disable")
    response = bench.request("override.set", target="feed", value=100.0)
    assert response["reason"] == "not_enabled"


def test_a_command_that_comes_too_late_is_not_carried_out() -> None:
    """# SAFETY: Nach einem Hänger schaltet kein altes Kommando die Maschine plötzlich ein."""
    bench = Bench().ready()

    response = bench.request("machine.enable", age=0.6)
    bench.run_for(1.0)

    assert response["reason"] == "not_executed"
    assert "zu spät" in str(response["message"])
    assert bench.commands == []


def test_a_refusal_says_whether_anything_has_begun() -> None:
    """# SAFETY: Daran merkt der Service, ob noch gilt, was der Bediener vorher gesetzt hat."""
    bench = Bench().ready()
    never = [
        bench.request("mdi.execute", line="G52 X60"),
        bench.request("machine.enable", age=0.6),
    ]
    bench.enabled().homed()
    never.append(bench.request("mdi.execute", line="M99"))
    moving, second = (
        bench.send("mdi.execute", line="G0 X300"),
        bench.send("mdi.execute", line="G54"),
    )
    never.append(bench.answer(second))
    reasons = [answer["reason"] for answer in never]
    assert reasons == ["estop_active", "not_executed", "invalid_params", "busy"]
    assert not any(answer["begun"] for answer in never)
    assert bench.answer(moving)["begun"]

    # Ein Stopp überholt, was noch wartet, und beendet, was schon läuft.
    bench.run_until("idle")
    zeroing = bench.send("wcs.zero_axis", axis="x", wcs="g54", position_mm=0.0)
    bench.run_for(TICK_SECONDS)
    stop = bench.send("program.stop")
    dropped = bench.answer(zeroing)
    assert (dropped["reason"], dropped["begun"]) == ("not_executed", True)
    assert bench.answer(stop)["begun"]


def test_only_a_line_that_ran_to_its_end_is_named() -> None:
    """# SAFETY: Angenommen ist „G4 P1 G92.1“ sofort. Drückt jemand in der Pause „Stopp“, gilt die
    Verschiebung weiter (B-152)."""
    bench = Bench().ready().homed()
    assert _finished(bench) is None
    first = bench.send("mdi.execute", line="G0 X20")
    assert bench.answer(first)["status"] == "accepted"
    assert (bench.activity, _finished(bench)) == ("moving", None)
    bench.run_until("idle")
    assert _finished(bench) == first

    # Ein Knopf ist mit seiner Antwort fertig und keine Zeile.
    assert bench.zeroes("x")["status"] == "accepted"
    stopped = bench.send("mdi.execute", line="G0 X300")
    assert bench.answer(stopped)["status"] == "accepted"
    _stop(bench)
    bench.run_until("idle")
    assert _finished(bench) == first
    # Auch nicht, wenn die Maschine dabei ausgeht, von selbst oder durch jemanden.
    for goes_off in (
        lambda: bench.request("machine.disable"),
        lambda: bench.machine.lose_power(LinuxCncDouble.STATE_OFF),
    ):
        cut_off = bench.send("mdi.execute", line="G0 X300")
        assert bench.answer(cut_off)["status"] == "accepted"
        goes_off()
        bench.run_until("off")
        bench.run_for(1.0)
        assert _finished(bench) == first
        bench.enabled().homed()


def test_only_a_program_that_ran_to_its_end_is_named() -> None:
    """# SAFETY: Er bestätigt, was der Dialog zu G54 und G55 sagt, und stoppt, bevor es in G55
    fräst. Dort hat er nichts gesehen (B-169)."""
    bench = Bench().ready().homed().loaded([Move(1, 20.0), Move(2, 0.0)])
    whole = bench.send("program.start")
    assert bench.answer(whole)["status"] == "accepted"
    assert (bench.activity, _finished(bench)) == ("program", None)
    bench.run_until("idle")
    assert _finished(bench) == whole

    for goes_off in (
        lambda: _stop(bench),
        lambda: bench.request("machine.disable"),
        lambda: bench.machine.lose_power(LinuxCncDouble.STATE_OFF),
    ):
        bench.loaded([Move(1, 300.0)])
        assert bench.request("program.start")["status"] == "accepted"
        bench.run_for(0.2)
        goes_off()
        bench.run_for(3.0)
        assert bench.program["state"] in {"aborted", "failed"}
        assert _finished(bench) == whole
        bench.enabled().homed()
    # Einer, der gar nicht erst beginnt, ist auch keiner.
    refused = bench.send("program.start", revision=bench.revision - 1)
    assert bench.answer(refused)["reason"] == "check_outdated"
    assert _finished(bench) == whole


def _finished(bench: Bench) -> object:
    machine = bench.status["machine"]
    assert isinstance(machine, dict)
    return machine["finished_command"]


def test_answers_every_command_while_shutting_down() -> None:
    """Der Service wartet auf jede Antwort, auch beim Abschalten."""
    bench = _in_program()
    pending = bench.send("program.pause")
    bench.process.request_stop()

    assert bench.answer(pending)["reason"] == "control_failed"


def test_no_flood_of_commands_delays_the_heartbeat() -> None:
    """# SAFETY: Jedes Kommando hält LinuxCNC auf. Alle in einem Takt lösten die Kette aus."""
    bench = _in_program()
    bench.machine.takes = {"feedrate": 0.021, "abort": 0.05}

    for _ in range(100):
        for value in (50.0, 60.0, 70.0):
            bench.send("override.set", target="feed", value=value)
        bench.run_for(TICK_SECONDS)
    assert float(str(bench.status["longest_gap_ms"])) < 100.0

    # SAFETY: Ein Stopp steht trotzdem nie an.
    waiting = bench.send("override.set", target="feed", value=80.0)
    stop = bench.send("program.stop")
    bench.run_for(TICK_SECONDS)
    assert "abort" in bench.commands
    overtaken = bench.answer(waiting)
    assert "überholt" in str(overtaken["message"]) and not overtaken["begun"]
    assert bench.answer(stop)["status"] == "accepted"
    assert bench.chain.released


def test_thousands_of_messages_neither_end_the_control_nor_drown_the_service() -> None:
    """# SAFETY: milltask wartet auf den Leser der Meldungen. Der darf dann nicht auf ihn warten.
    Der Service bekam jede einzeln, antwortete nach 9 s und wuchs auf 900 MiB."""
    bench = _in_program()
    for number in range(300):
        bench.machine.report(f"Zeile {number}", LinuxCncDouble.OPERATOR_DISPLAY)

    bench.run_for(3.0)

    messages = [str(message) for message in bench.events("linuxcnc_message")]
    assert messages[:30] == [f"Zeile {number}" for number in range(30)]
    omitted = [int(str(text).split()[0]) for text in bench.events("notes_omitted")]
    assert 30 <= len(messages) == 300 - sum(omitted) <= 60
    assert bench.program["state"] == "active"
    assert bench.events("control_failed") == []
    assert float(str(bench.status["longest_gap_ms"])) < 100.0
    # Danach geht wieder jede durch.
    bench.machine.report("Bitte Spannung prüfen", LinuxCncDouble.OPERATOR_DISPLAY)
    bench.run_for(0.1)
    assert bench.events("linuxcnc_message")[-1] == "Bitte Spannung prüfen"


def test_a_message_cut_inside_an_umlaut_ends_nothing() -> None:
    """# SAFETY: Das Python-Modul von LinuxCNC gab ein kaputtes Tupel zurück, und beim Lesen stürzte
    der Maschinenprozess ab."""
    bench = _in_program()
    text = b"(DEBUG) Tiefe " + "ä".encode()[:1]

    def broken() -> object:
        channel.poll = whole  # type: ignore[method-assign]
        try:
            text.decode("utf-8")
        except UnicodeDecodeError as cause:
            raise SystemError("returned a result with an exception set") from cause

    channel = bench.process._driver._error_channel
    whole, channel.poll = channel.poll, broken
    bench.run_for(0.2)

    assert bench.events("control_failed") == []
    assert bench.events("linuxcnc_message") == ["(DEBUG) Tiefe"]


def test_two_commands_at_once_do_not_both_begin() -> None:
    """Der zweite sieht schon, was der erste begonnen hat, auch im selben Takt (B-27)."""
    bench = Bench().ready().homed()

    first = bench.send("jog.increment", **STEP)
    second = bench.send("jog.increment", **{**STEP, "axis": "y"})

    assert bench.answer(first)["status"] == "accepted"
    assert bench.answer(second)["reason"] == "busy"


def test_the_false_alarm_about_external_offsets_stays_away() -> None:
    """LinuxCNC meldet sie bei jedem Einschalten mit einer Achse am Ende ihres Verfahrwegs."""
    bench = Bench().ready()
    bench.machine.report(
        "Note: Motion enabled after reaching a coordinate soft limit with active external offsets"
    )

    assert bench.request("machine.enable")["status"] == "accepted"
    assert bench.events("linuxcnc_message") == []


# ---- Werkzeugtabelle ---------------------------------------------------------------------------


def _update_tools(bench: Bench, *entries: ToolEntry, length_counts: bool = True) -> str:
    """Schreibe die Datei wie der Service und lass sie laden."""
    bench.machine.tool_file = entries
    tools = ToolsInUse(
        tuple(ToolData(entry.id, entry.zoffset, entry.diameter) for entry in entries)
    )
    documents = tool_documents(tools.tools)
    return bench.send("tool.table.update", tools=documents, length_counts=length_counts)


def _reported_lengths(bench: Bench) -> dict[int, float]:
    tools = ToolsInUse.from_document(bench.sent("tools")[-1]).tools
    return {tool.number: tool.length_mm for tool in tools}


def test_a_new_tool_table_is_proven_even_while_switched_off() -> None:
    """# SAFETY: Angenommen heißt: LinuxCNC rechnet mit genau diesen Längen."""
    bench = Bench().ready()

    assert bench.answer(_update_tools(bench, ToolEntry(5, 50.0)))["status"] == "accepted"
    assert _reported_lengths(bench) == {5: 50.0}

    bench.machine.ignored = {"load_tool_table"}
    refused = bench.answer(_update_tools(bench, ToolEntry(5, 20.0)))
    assert refused["message"] == "LinuxCNC hat die Werkzeugtabelle nicht übernommen."
    assert _reported_lengths(bench) == {5: 50.0}


def _length_in_force(bench: Bench) -> float:
    """Womit die nächste Zeile rechnet, so wie es auf dem Bildschirm steht."""
    machine = bench.status["machine"]
    assert isinstance(machine, dict)
    return float(machine["offsets"]["tool"]["z"])


@pytest.mark.parametrize("was", [60.0, 0.0])
def test_a_new_length_of_the_tool_that_is_in_counts_at_once(was: float) -> None:
    """# SAFETY: Eben gemessen und in die Tabelle übernommen. Bisher galt trotzdem die alte weiter,
    und mit der Anzeige „Z 15“ stand die Spitze 18 mm im Teil (B-360)."""
    bench = _with_tools((5, was), (6, 70.0))
    bench.request("tool.set_in_spindle", tool=5, length_mm=was)
    bench.machine.speed_word = 9000.0
    bench.request("mdi.execute", line="O<TURN> CALL")
    bench.run_until("idle")

    updated = _update_tools(bench, ToolEntry(5, 43.0), ToolEntry(6, 70.0))

    assert bench.answer(updated)["status"] == "accepted"
    assert bench.machine.tool_offset[2] == bench.machine.interpreter.tool_offset[2] == 43.0
    assert _length_in_force(bench) == 43.0
    assert bench.machine.lines[-1] == "G43 H5"
    assert bench.machine.spindle_speed == 9000.0, "Was läuft, läuft weiter."


@pytest.mark.parametrize("switched_off", [True, False])
def test_a_new_length_counts_as_soon_as_linuxcnc_takes_lines(switched_off: bool) -> None:
    """Ausgeschaltet oder ohne Referenz nimmt LinuxCNC keine an. Danach gilt sie von selbst."""
    bench = _with_tools((5, 60.0))
    bench.request("tool.set_in_spindle", tool=5, length_mm=60.0)
    bench.request("machine.disable")
    bench.run_for(1.0)
    if not switched_off:
        bench.request("machine.enable")
        bench.run_for(1.0)

    assert bench.answer(_update_tools(bench, ToolEntry(5, 43.0)))["status"] == "accepted"
    assert _length_in_force(bench) == 43.0, "Auf dem Bildschirm steht sie gleich."
    assert bench.machine.tool_offset[2] == 60.0

    if switched_off:
        bench.request("machine.enable")
    bench.homed()
    bench.run_for(1.0)
    assert bench.machine.tool_offset[2] == bench.machine.interpreter.tool_offset[2] == 43.0
    assert _length_in_force(bench) == 43.0


@pytest.mark.parametrize("case", ["not wanted", "another tool", "no compensation", "same length"])
def test_otherwise_a_new_table_changes_no_length_in_force(case: str) -> None:
    """# SAFETY: Nur wenn bisher die Länge dieses Werkzeugs galt, ist die neue gemeint."""
    bench = _with_tools((5, 60.0), (6, 70.0))
    bench.request("tool.set_in_spindle", tool=5, length_mm=60.0)
    if case == "no compensation":
        bench.request("mdi.execute", line="G49")
        bench.run_until("idle")
    in_force, lines = bench.machine.tool_offset[2], len(bench.machine.lines)
    fifth = 60.0 if case in {"another tool", "same length"} else 43.0
    sixth = 71.0 if case == "another tool" else 70.0

    updated = _update_tools(
        bench, ToolEntry(5, fifth), ToolEntry(6, sixth), length_counts=case != "not wanted"
    )

    assert bench.answer(updated)["status"] == "accepted"
    bench.run_for(1.0)
    assert bench.machine.tool_offset[2] == in_force
    assert bench.machine.lines[lines:] == []


def test_a_length_that_linuxcnc_does_not_take_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    bench = _with_tools((5, 60.0))
    bench.request("tool.set_in_spindle", tool=5, length_mm=60.0)
    entered = bench.process._command._do_mdi  # type: ignore[attr-defined]
    monkeypatch.setattr(
        bench.process._command,
        "_do_mdi",
        lambda line: None if line == "G43 H5" else entered(line),
        raising=False,
    )
    answer = bench.answer(_update_tools(bench, ToolEntry(5, 43.0)))
    assert "rechnet noch mit der alten Länge von T5" in str(answer["message"])


@pytest.mark.parametrize("stop", ["program.stop", "machine.disable"])
def test_a_stop_never_calls_a_table_refused_that_linuxcnc_has(stop: str) -> None:
    """# SAFETY: Der Service stellte sonst die alte Tabelle zurück, und die Prüfung rechnete mit
    30 mm, während LinuxCNC mit 10 mm fuhr."""
    bench = Bench().ready().homed()
    updating = _update_tools(bench, ToolEntry(5, 10.0))
    bench.run_for(TICK_SECONDS)

    assert bench.request(stop)["status"] == "accepted"

    assert bench.answer(updating)["status"] == "accepted"
    assert _reported_lengths(bench) == {5: 10.0}


def test_a_failing_control_leaves_no_command_about_tools_open() -> None:
    bench = Bench().ready().homed()
    updating = _update_tools(bench, ToolEntry(5, 10.0))
    bench.run_for(TICK_SECONDS)
    bench.send("program.stop")
    bench.run_for(TICK_SECONDS)

    bench.watch.ended_names = ("milltask",)

    assert bench.answer(updating)["reason"] == "not_executed"


def test_a_length_changed_in_linuxcnc_is_reported_and_ends_the_check() -> None:
    """``G10 L1`` geht am Service vorbei. Er erfährt es, bevor er wieder prüfen darf."""
    bench = Bench().ready().homed().loaded(PART)
    checked = bench.revision

    assert bench.request("mdi.execute", line="G10 L1 P5 Z33.25")["status"] == "accepted"
    bench.run_until("idle")

    assert _reported_lengths(bench) == {5: 33.25}
    assert bench.request("program.start", revision=checked)["reason"] == "check_outdated"
    kinds = [
        message["type"]
        for message in bench.channel.messages
        if message["type"] == "tools" or message["type"] == "status"
    ]
    last = len(kinds) - 1 - kinds[::-1].index("tools")
    statuses = bench.sent("status")
    before = kinds[:last].count("status")
    revisions = [status["machine"]["revision"] for status in statuses]  # type: ignore[index]
    assert revisions[before] > revisions[before - 1], "die Werkzeuge kommen vor dem neuen Zähler"


def test_no_program_starts_with_lengths_the_service_does_not_know() -> None:
    """# SAFETY: Auch wenn niemand sagen kann, woher sie kommen."""
    bench = Bench().ready().homed().loaded(PART)
    checked = bench.revision
    bench.machine.tool_table = (ToolEntry(), ToolEntry(5, 80.0))

    response = bench.request("program.start", revision=checked)

    assert response["reason"] == "check_outdated"
    assert "Werkzeuglängen" in str(response["message"])
    assert _reported_lengths(bench) == {5: 80.0}
    assert bench.program["state"] == "loaded"
    assert bench.request("program.start")["status"] == "accepted"


# ---- Reihenfolge der Meldungen ------------------------------------------------------------------


def test_a_response_never_comes_before_the_status_that_shows_its_effect() -> None:
    bench = Bench().ready()

    bench.request("machine.enable")

    kinds = [message["type"] for message in bench.channel.messages]
    answered = len(kinds) - 1 - kinds[::-1].index("response")
    before = [m for m in bench.channel.messages[:answered] if m["type"] == "status"]
    assert before[-1]["activity"] == "idle"


# ---- Hilfen --------------------------------------------------------------------------------------


def _in_program(blocks: list[Block] | None = None) -> Bench:
    bench = Bench().ready().homed().loaded(blocks or [Move(1, 300.0)])
    assert bench.request("program.start")["status"] == "accepted"
    bench.run_for(0.2 if blocks is None else 0.0)
    return bench


def _in_single_block(blocks: list[Block]) -> Bench:
    """Der erste Satz ist eingelesen, der nächste Schritt führt ihn aus."""
    bench = Bench().ready().homed().loaded(blocks)
    bench.request("program.set_single_block", enabled=True)
    assert bench.request("program.start")["status"] == "accepted"
    bench.run_until("program_paused")
    assert bench.request("program.resume")["status"] == "accepted"
    bench.run_until("program_paused")
    assert bench.x == 0.0
    return bench


def _in_jog() -> Bench:
    bench = Bench().ready().homed()
    assert bench.request("jog.start", **JOG)["status"] == "accepted"
    bench.run_for(0.1)
    assert _moves(bench)
    return bench


def _moves(bench: Bench) -> bool:
    """Bewegt sich wirklich etwas? Ohne Freigabe bekommt keine Achse mehr Schritte."""
    return bench.chain.released and any(axis.velocity for axis in bench.machine.axes)


def _note_speed_at_off(bench: Bench) -> list[float]:
    speeds: list[float] = []
    original = bench.machine.lose_power

    def note(state: int, *, by_linuxcnc: bool = True) -> None:
        speeds.append(bench.machine.axes[0].velocity)
        original(state, by_linuxcnc=by_linuxcnc)

    bench.machine.lose_power = note  # type: ignore[method-assign]
    return speeds


def _tool_change(bench: Bench) -> object:
    return bench.status["machine"]["tool_change"]  # type: ignore[index]


# ---- Startprüfung --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "params"),
    [
        ("machine.enable", {}),
        ("axis.home", {"axis": "all"}),
        ("jog.start", {"owner": "a", "axis": "x", "direction": "plus", "velocity_mm_min": 600.0}),
        (
            "jog.increment",
            {"axis": "x", "direction": "plus", "distance_mm": 1.0, "velocity_mm_min": 600.0},
        ),
        ("mdi.execute", {"line": "G0 X1"}),
        ("wcs.set_active", {"wcs": "g55"}),
        ("wcs.zero_axis", {"axis": "z", "wcs": "g54", "position_mm": 0.0}),
        ("program.load", {"name": "part.ngc", "path": PROGRAM}),
        ("program.stop", {}),
        ("tool.table.update", {"tools": [], "length_counts": True}),
    ],
)
def test_a_start_check_ends_with_every_change(name: str, params: dict[str, object]) -> None:
    """# SAFETY: Verglichen wird hier und nicht im Service. Nichts kann dazwischenkommen."""
    bench = Bench().ready().homed().loaded(PART)
    checked = bench.revision
    assert bench.request(name, **params)["status"] == "accepted"
    if name == "jog.start":
        bench.send("jog.stop", axis="x")
    bench.run_until("idle")

    response = bench.request("program.start", revision=checked)

    assert response["reason"] == "check_outdated"
    assert bench.program["state"] != "active"
    assert bench.request("program.start")["status"] == "accepted"


def test_a_start_check_survives_what_moves_nothing() -> None:
    bench = Bench().ready().homed().loaded(PART)
    checked = bench.revision
    bench.request("override.set", target="feed", value=50.0)
    bench.request("program.set_single_block", enabled=True)
    bench.request("jog.stop", axis="x")
    # Abgelehnt heißt: Es ist nichts geschehen.
    assert bench.request("program.pause")["status"] == "rejected"
    assert bench.request("mdi.execute", line="M99")["status"] == "rejected"

    assert bench.request("program.start", revision=checked)["status"] == "accepted"


def test_a_stop_while_zeroing_admits_that_the_outcome_is_open() -> None:
    """Der neue Wert galt schon, und die Antwort hieß trotzdem nur „abgelehnt“."""
    bench = Bench().ready().homed()
    zeroing = bench.send("wcs.zero_axis", axis="z", wcs="g54", position_mm=0.0)
    bench.run_for(0.04)
    _stop(bench)

    answer = bench.answer(zeroing)

    assert answer["reason"] == "not_executed"
    assert "steht in der Anzeige" in str(answer["message"])


def test_a_change_right_before_the_start_counts() -> None:
    """# SAFETY: Zwei Bediengeräte, zwei Kommandos im selben Takt: Der Start verliert."""
    bench = Bench().ready().homed().loaded(PART)
    checked = bench.revision

    bench.send("wcs.zero_axis", axis="z", wcs="g54", position_mm=0.0)
    start = bench.send("program.start", revision=checked)

    assert bench.answer(start)["status"] == "rejected"
    bench.run_for(1.0)
    assert bench.program["state"] == "loaded"


def test_only_what_this_process_opened_is_started() -> None:
    """# SAFETY: Eine andere Oberfläche von LinuxCNC könnte selbst ein Programm öffnen."""
    bench = Bench().ready().homed().loaded(PART)
    bench.machine.file = "/tmp/somebody-else.ngc"

    response = bench.request("program.start")

    assert (response["status"], response["reason"]) == ("rejected", "not_executed")
    assert "andere Datei" in str(response["message"])
    assert not [call for call in bench.machine.calls if call[0] == "auto"]


def test_no_check_starts_a_second_run() -> None:
    bench = Bench().ready().homed().loaded(PART)
    checked = bench.revision
    assert bench.request("program.start", revision=checked)["status"] == "accepted"
    bench.run_until("idle")

    assert bench.request("program.start", revision=checked)["reason"] == "check_outdated"


@pytest.mark.parametrize("line", ["o<$(id)> call", "(LOGOPEN,/tmp/x)", "o</tmp/part> call"])
def test_a_typed_line_never_leaves_the_machine(line: str) -> None:
    """# SAFETY: LinuxCNC führte den Befehl aus (B-73)."""
    bench = Bench().ready().homed()

    response = bench.request("mdi.execute", line=line)

    assert response["reason"] == "invalid_params"
    assert "gesperrt" in str(response["message"])
    assert not [call for call in bench.machine.calls if call[0] == "mdi"]
