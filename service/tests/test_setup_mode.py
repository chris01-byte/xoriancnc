"""Einrichtbetrieb im Maschinenprozess (ADR-0041).

LinuxCNC ist hier nachgebildet. Dieselben Wege am echten LinuxCNC prüft ``test_setup_mode_live.py``.
"""

from __future__ import annotations

from typing import cast

import pytest

from core.machine.setup_mode import UNUSED_AFTER_SECONDS
from core.state_machine import AXES
from tests.linuxcnc_double import LinuxCncDouble, Move
from tests.machine_bench import Bench

OWNER = "a"
STEP = {"owner": OWNER, "axis": "x", "direction": "plus", "distance_mm": 1}


def _in_setup(bench: Bench | None = None) -> Bench:
    bench = bench or Bench().ready().enabled()
    assert bench.request("setup.enter", owner=OWNER)["status"] == "accepted"
    assert bench.activity == "setup"
    bench.machine.calls.clear()
    return bench


def _setup(bench: Bench) -> dict[str, object] | None:
    machine = cast(dict[str, object], bench.status["machine"])
    return cast("dict[str, object] | None", machine["setup"])


def _moved(bench: Bench) -> list[float]:
    setup = _setup(bench)
    assert setup is not None
    return list(cast(dict[str, float], setup["moved_mm"]).values())


def _steps(bench: Bench) -> list[tuple[object, ...]]:
    return [call for call in bench.machine.calls if call[0] == "jog"]


# ---- Ein Schritt ---------------------------------------------------------------------------------


@pytest.mark.parametrize("axis", AXES)
@pytest.mark.parametrize("direction", ["plus", "minus"])
@pytest.mark.parametrize("distance_mm", [0.01, 0.1, 1])
def test_one_press_is_one_step_even_without_a_reference(
    axis: str, direction: str, distance_mm: float
) -> None:
    """# SAFETY: Genau diese Achse, genau so weit, mit 2 mm/s. Alle anderen stehen."""
    bench = _in_setup()
    joint = AXES.index(axis)
    before = [each.position for each in bench.machine.axes]

    answer = bench.request(
        "setup.step", owner=OWNER, axis=axis, direction=direction, distance_mm=distance_mm
    )
    assert answer["status"] == "accepted"
    bench.run_for(1.0)

    way = distance_mm if direction == "plus" else -distance_mm
    moved = [now.position - was for now, was in zip(bench.machine.axes, before, strict=True)]
    assert moved == pytest.approx([way if index == joint else 0.0 for index in range(3)])
    assert _moved(bench) == pytest.approx(moved)
    speed = 2.0 if direction == "plus" else -2.0
    assert _steps(bench) == [("jog", LinuxCncDouble.JOG_INCREMENT, True, joint, speed, distance_mm)]
    assert bench.activity == "setup"
    assert bench.machine.homed[:3] == (0, 0, 0)
    assert bench.events("sequence_failed") == []


def test_the_screen_says_setup_all_the_time() -> None:
    """Auch während ein Schritt fährt, und es nennt die Achse."""
    bench = _in_setup()
    seen = len(bench.sent("status"))

    bench.request("setup.step", **STEP)
    assert _setup(bench) == {"moving": "x", "moved_mm": pytest.approx({"x": 0, "y": 0, "z": 0}, 1)}
    bench.run_for(1.0)

    assert {status["activity"] for status in bench.sent("status")[seen:]} == {"setup"}
    assert _setup(bench) == {"moving": None, "moved_mm": {"x": 1.0, "y": 0.0, "z": 0.0}}


def test_the_way_counts_from_switching_it_on() -> None:
    """Die Messuhr steht dann auf null, und die Achse irgendwo."""
    bench = Bench().ready().homed()
    bench.machine.axes[0].position = 120.0
    _in_setup(bench)
    assert _moved(bench) == [0.0, 0.0, 0.0]

    bench.request("setup.step", **STEP)
    bench.run_for(1.0)

    assert _moved(bench) == [1.0, 0.0, 0.0]


def test_the_ripple_of_the_card_is_no_movement() -> None:
    """Nach jedem Schritt schwingt die gemessene Lage noch um ein paar Mikrometer. Beim Maßstab sah
    das aus, als sei die Achse zurückgefahren, und der Nachweis ging nie weiter."""
    bench = _in_setup()
    bench.request("setup.step", **STEP)
    bench.run_for(1.0)

    for ripple in (0.003, -0.003, 0.001):
        bench.machine.ripple_mm = (ripple,) * 16
        bench.machine.axes[0].position = 1.0 + ripple
        bench.run_for(0.1)
        assert _moved(bench)[0] == 1.0


def test_a_press_during_a_step_is_refused_and_not_remembered() -> None:
    """# SAFETY: Sonst führe die Achse noch, wenn der Finger längst weg ist."""
    bench = _in_setup()

    bench.request("setup.step", **STEP)
    answers = [bench.request("setup.step", **STEP) for _ in range(5)]
    bench.run_for(3.0)

    assert [answer["reason"] for answer in answers] == ["busy"] * 5
    assert bench.x == pytest.approx(1.0)


def test_a_slow_axis_is_not_asked_for_more_than_she_can() -> None:
    """Im Gelenkbetrieb begrenzt LinuxCNC die Geschwindigkeit nicht. Der Schrittkanal käme nicht
    nach, und die Maschine ginge mit einem Schleppfehler aus."""
    bench = _in_setup(Bench(fastest_mm_s=(0.5, 25.0, 25.0)).ready().enabled())

    bench.request("setup.step", **STEP)
    bench.run_for(3.0)

    assert [step[4] for step in _steps(bench)] == [0.5]
    assert bench.x == pytest.approx(1.0)


def test_a_step_that_linuxcnc_drops_is_told_and_ends_it() -> None:
    """Am Ende des Verfahrwegs lässt LinuxCNC einen Schritt weg und sagt nichts."""
    bench = _in_setup(Bench().ready().homed())

    bench.request("setup.step", **{**STEP, "direction": "minus"})
    bench.run_until("idle")

    assert bench.events("sequence_failed") == ["Der Schritt der Achse X wurde nicht ausgeführt."]
    assert bench.x == 0.0
    assert _setup(bench) is None


# ---- Was sonst noch geht -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "params"),
    [
        ("jog.start", {"owner": OWNER, "axis": "x", "direction": "plus", "velocity_mm_min": 60.0}),
        ("jog.increment", {"axis": "x", "direction": "plus", "distance_mm": 1.0}),
        ("mdi.execute", {"line": "G0 X1"}),
        ("setup.enter", {"owner": OWNER}),
        ("spindle.try", {"direction": "cw", "rpm": 1000.0, "seconds": 1.0, "coasts_s": 0.0}),
        ("wcs.zero_axis", {"axis": "x", "wcs": "g54", "position_mm": 0.0}),
        ("program.load", {"name": "part.ngc", "path": "/programs/part.ngc"}),
    ],
)
def test_nothing_else_happens_in_it(name: str, params: dict[str, object]) -> None:
    """# SAFETY: Sonst führe jemand weiter oder ließe die Spindel laufen, ohne es zu merken."""
    bench = _in_setup(Bench().ready().homed())
    if name == "jog.increment":
        params = {**params, "velocity_mm_min": 60.0}

    answer = bench.request(name, **params)

    assert (answer["status"], answer["reason"]) == ("rejected", "busy")
    assert bench.activity == "setup" and _steps(bench) == []


def test_it_does_not_begin_while_the_spindle_is_switched_on() -> None:
    """# SAFETY: Wer einrichtet, hat die Hände in der Maschine. Abgelehnt ändert sich nichts."""
    bench = Bench().ready().homed()
    bench.machine.spindle_speed = 3000.0
    bench.run_for(0.2)

    answer = bench.request("setup.enter", owner=OWNER)

    assert (answer["status"], answer["reason"]) == ("rejected", "busy")
    assert "Spindel" in str(answer["message"])
    assert bench.machine.spindle_speed == 3000.0
    assert bench.activity == "idle"


def test_a_step_makes_an_earlier_start_check_worthless() -> None:
    """# SAFETY: Danach steht das Werkzeug woanders, als die Prüfung annahm."""
    bench = Bench().ready().homed().loaded([Move(1, 30.0)])
    checked = bench.revision

    _in_setup(bench)
    bench.request("setup.step", **STEP)
    bench.run_for(1.0)
    bench.request("setup.leave")
    bench.run_until("idle")

    assert bench.request("program.start", revision=checked)["reason"] == "check_outdated"


# ---- Wem er gehört -------------------------------------------------------------------------------


def test_only_the_device_that_switched_it_on_moves_in_it() -> None:
    """# SAFETY: Wer vor der Maschine steht, sieht, was er tut."""
    bench = _in_setup()

    answer = bench.request("setup.step", **{**STEP, "owner": "b"})

    assert (answer["status"], answer["reason"]) == ("rejected", "busy")
    assert answer["message"] == "Ein anderes Gerät ist gerade im Einrichtbetrieb."
    assert bench.x == 0.0


def test_only_that_device_sends_her_on_a_long_way() -> None:
    """# SAFETY: Ein zweites Gerät schickte alle Achsen auf die Referenzfahrt, während vor der
    Maschine jemand einzelne Schritte fuhr (B-410)."""
    bench = _in_setup()

    answer = bench.request("axis.home", axis="all", owner="b")

    assert (answer["status"], answer["reason"]) == ("rejected", "busy")
    assert answer["message"] == "Ein anderes Gerät ist gerade im Einrichtbetrieb."
    assert bench.activity == "setup" and "home" not in {call[0] for call in bench.machine.calls}
    assert bench.request("axis.home", axis="all", owner=OWNER)["status"] == "accepted"


def test_without_the_setup_mode_any_device_may_home() -> None:
    bench = Bench().ready().enabled()

    assert bench.request("axis.home", axis="all", owner="b")["status"] == "accepted"


@pytest.mark.parametrize("is_gone", [True, False])
def test_a_device_that_is_gone_before_it_is_on_leaves_it_off(is_gone: bool) -> None:
    """# SAFETY: Die Verbindung riss, während LinuxCNC noch den Betrieb wechselte. Er blieb an, und
    niemand stand mehr davor (B-432)."""
    bench = Bench().ready().homed()
    machine, at_once = bench.machine, bench.clock.on_sleep

    def not_yet(_now: float) -> None:
        machine.motion_mode = machine.TRAJ_MODE_TELEOP

    bench.clock.on_sleep = not_yet
    command = bench.send("setup.enter", owner=OWNER)
    bench.run_for(0.2)
    assert bench.activity != "setup"

    assert bench.request("setup.leave", owner="b")["status"] == "accepted"
    if is_gone:
        bench.request("setup.leave", owner=OWNER)
    bench.clock.on_sleep = at_once
    machine.motion_mode = machine.TRAJ_MODE_FREE
    bench.run_for(3.0)

    if not is_gone:
        assert bench.answer(command)["status"] == "accepted" and bench.activity == "setup"
        return
    assert bench.answer(command)["status"] == "rejected"
    assert bench.activity == "idle" and _setup(bench) is None
    assert bench.machine.motion_mode == bench.machine.TRAJ_MODE_TELEOP


def test_a_lost_connection_ends_only_its_own() -> None:
    """# SAFETY: Sonst wartete er fünf Minuten auf den nächsten Druck, von wem auch immer."""
    bench = _in_setup()

    bench.request("setup.leave", owner="b")
    assert bench.activity == "setup"
    bench.request("setup.leave", owner=OWNER)
    bench.run_until("idle")

    assert bench.request("setup.step", **STEP)["status"] == "rejected"
    assert bench.x == 0.0


# ---- Wie er endet --------------------------------------------------------------------------------


def test_it_ends_after_five_minutes_without_a_step(monkeypatch: pytest.MonkeyPatch) -> None:
    """# SAFETY: Ein vergessener Einrichtbetrieb fährt ohne Referenz."""
    assert UNUSED_AFTER_SECONDS == 300.0
    monkeypatch.setattr("core.machine.setup_mode.UNUSED_AFTER_SECONDS", 3.0)
    bench = _in_setup(Bench().ready().homed())

    bench.run_for(2.5)
    bench.request("setup.step", **STEP)
    bench.run_for(2.5)
    assert bench.activity == "setup" and bench.events("setup_ended") == []
    bench.run_for(1.0)

    assert bench.activity == "idle" and _setup(bench) is None
    assert bench.machine.motion_mode == bench.machine.TRAJ_MODE_TELEOP
    assert bench.events("setup_ended") == [
        "Der Einrichtbetrieb ist zu Ende: Fünf Minuten lang hat ihn niemand benutzt."
    ]


@pytest.mark.parametrize("ending", ["program.stop", "machine.disable"])
@pytest.mark.parametrize("while_moving", [False, True])
def test_every_stop_ends_it(ending: str, while_moving: bool) -> None:
    """# SAFETY: Danach steht alles, und nichts fährt mehr ohne Referenz."""
    bench = _in_setup()
    if while_moving:
        bench.request("setup.step", **STEP)

    assert bench.request(ending)["status"] == "accepted"
    stood_at = bench.x
    bench.run_until("idle" if ending == "program.stop" else "off")
    bench.run_for(1.0)

    assert (bench.x, _setup(bench)) == (stood_at, None)
    assert bench.x < 1.0
    assert bench.request("setup.step", **STEP)["status"] == "rejected"


def test_homing_ends_it() -> None:
    """Danach fahren die Achsen wieder wie immer."""
    bench = _in_setup()

    assert bench.request("axis.home", axis="all")["status"] == "accepted"
    assert (bench.activity, _setup(bench)) == ("homing", None)
    bench.run_until("idle")

    assert bench.machine.homed[:3] == (1, 1, 1)
    assert bench.machine.motion_mode == bench.machine.TRAJ_MODE_TELEOP


@pytest.mark.parametrize("while_moving", [True, False])
@pytest.mark.parametrize("cause", ["estop", "limit", "chain"])
def test_it_ends_without_power(cause: str, while_moving: bool) -> None:
    """# SAFETY: Not-Aus, Endschalter und Freigabekette wirken wie immer, auch mitten im Schritt."""
    bench = _in_setup()
    if while_moving:
        bench.request("setup.step", **STEP)
    if cause == "estop":
        bench.chain.estop_chain_closed = False
    elif cause == "limit":
        bench.machine.axes[0].upper_limit = 0.2 if while_moving else -0.1
    else:
        bench.chain.conditions["drives"] = False

    bench.run_until("estop" if cause == "estop" else "off")
    bench.run_for(0.2)
    stood_at = bench.x
    assert _setup(bench) is None and stood_at < 1.0

    bench.chain.estop_chain_closed, bench.machine.axes[0].upper_limit = True, 404.0
    bench.chain.conditions.clear()
    bench.request("machine.enable")
    bench.run_for(1.0)
    assert (bench.activity, bench.x) == ("idle", stood_at)
    assert bench.request("setup.step", **STEP)["status"] == "rejected"


def test_leaving_lets_a_step_come_to_its_end() -> None:
    """Wer die Seite während eines Schritts verlässt, ist danach trotzdem heraus."""
    bench = _in_setup()
    bench.request("setup.step", **STEP)

    assert bench.request("setup.leave")["status"] == "accepted"
    assert _setup(bench) is None
    bench.run_until("idle")

    assert bench.x == pytest.approx(1.0)
    assert bench.request("setup.step", **STEP)["status"] == "rejected"


def test_a_reference_outlives_it() -> None:
    """LinuxCNC zählt weiter mit. Danach fahren die Achsen wieder mit Verfahrgrenzen."""
    bench = _in_setup(Bench().ready().homed())
    for direction in ("plus", "plus", "minus"):
        bench.request("setup.step", **{**STEP, "direction": direction})
        bench.run_for(1.0)
    assert bench.commands.count("teleop_enable") == 0, "Zwischendurch räumt niemand auf."

    bench.request("setup.leave")
    bench.run_until("idle")

    assert bench.x == pytest.approx(1.0)
    assert bench.machine.homed[:3] == (1, 1, 1)
    assert bench.machine.motion_mode == bench.machine.TRAJ_MODE_TELEOP
    answer = bench.request(
        "jog.increment", axis="x", direction="plus", distance_mm=2.0, velocity_mm_min=600.0
    )
    assert answer["status"] == "accepted"
    bench.run_until("idle")
    assert bench.x == pytest.approx(3.0)


def test_it_begins_again_right_after_leaving() -> None:
    """Von einer Seite zur nächsten wechselt jemand in einer Sekunde."""
    bench = _in_setup(Bench().ready().homed())

    for _ in range(3):
        bench.request("setup.leave")
        bench.run_until("idle", 1.0)
        _in_setup(bench)


def test_linuxcnc_that_stays_in_axes_is_no_setup() -> None:
    """# SAFETY: Ohne Referenz führe dann gar nichts, und mit ihr etwas anderes als verlangt."""
    bench = Bench().ready().homed()
    bench.machine.ignored = {"teleop_enable"}

    answer = bench.request("setup.enter", owner=OWNER)

    assert answer["status"] == "rejected"
    assert answer["message"] == "LinuxCNC wechselt nicht in den Gelenkbetrieb."
    assert _setup(bench) is None


# ---- Ohne nachgewiesene Drehrichtung vom Endschalter weg (ADR-0042) ------------------------------


def _on_her_lower_switch() -> Bench:
    bench = Bench()
    x = bench.machine.axes[0]
    x.position, x.lower_limit = -6.5, -4.0
    return bench.ready()


def test_an_axis_of_unknown_direction_feels_for_the_way() -> None:
    """# SAFETY: „Weg vom Schalter“ kann dann auch weiter darauf heißen. Also nur 1 mm."""
    bench = _on_her_lower_switch()

    bench.request("axis.leave_limit", axis="x", direction="plus", is_proven=False)
    bench.run_until("off")
    bench.run_for(0.2)

    assert bench.x == pytest.approx(-5.5)
    (failure,) = bench.events("sequence_failed")
    assert "1 mm gefahren" in failure


def test_an_axis_the_wrong_way_round_has_to_be_turned_by_hand() -> None:
    """LinuxCNC fährt auf dem Schalter nur in die eine Richtung. Das sagt es besser vorher, als dass
    die Maschine dafür einschaltet."""
    bench = _on_her_lower_switch()

    answer = bench.request("axis.leave_limit", axis="x", direction="minus", is_proven=False)

    assert answer["reason"] == "limit_violation"
    assert "von Hand wegdrehen" in str(answer["message"])
    assert bench.x == -6.5
    assert ("state", LinuxCncDouble.STATE_ON) not in bench.machine.calls
