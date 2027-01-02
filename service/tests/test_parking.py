"""„Parken und ausschalten“ und die Spindelprobe im Maschinenprozess (ADR-0043, ADR-0042).

LinuxCNC ist hier nachgebildet. Dieselben Wege am echten LinuxCNC prüft ``test_setup_mode_live.py``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from tests.linuxcnc_double import LinuxCncDouble, ToolEntry, Travel
from tests.machine_bench import Bench
from tests.test_probing import ProbeBench

PLACE: Mapping[str, object] = {
    "x_mm": 380.0,
    "y_mm": 20.0,
    "z_mm": -95.0,
    "max_tool_mm": 30.0,
    "down_mm_min": 600.0,
    "spindle_coasts_s": 4.0,
}
OFF = ("state", LinuxCncDouble.STATE_OFF)


def _ready_to_park(tool: int | None = 0, length_mm: float = 0.0) -> Bench:
    """Die Spindel steht mitten über dem Tisch. ``None``: Niemand hat gesagt, was steckt."""
    bench = Bench().ready().homed()
    machine = bench.machine
    machine.tool_table = (ToolEntry(0), *([ToolEntry(tool, length_mm)] if tool else ()))
    if tool is not None:
        answer = bench.request("tool.set_in_spindle", tool=tool, length_mm=length_mm)
        assert answer["status"] == "accepted", answer
        machine.tool_table = (ToolEntry(tool, length_mm), *machine.tool_table[1:])
        bench.run_until("idle")
    for axis, place in zip(machine.axes, (100.0, 150.0, -40.0), strict=True):
        axis.position = place
    machine.calls.clear()
    machine.lines.clear()
    return bench


def _park(bench: Bench, **changes: object) -> dict[str, object]:
    return bench.request("machine.park_and_disable", **{**PLACE, **changes})


def _places(bench: Bench) -> tuple[float, ...]:
    return tuple(round(axis.position, 3) for axis in bench.machine.axes)


def _follow(bench: Bench) -> list[tuple[float, ...]]:
    """Nenne jede Stelle, an der es auf dem Weg steht oder umkehrt."""
    corners, before = [_places(bench)], _places(bench)
    begun = bench.clock.now
    while bench.activity != "off":
        assert bench.clock.now - begun < 120.0, "Es kommt nie an."
        assert bench.activity != "idle", bench.events("sequence_failed")
        assert bench.process.exit_code is None, "der Maschinenprozess hat sich beendet"
        bench.run_for(0.02)
        now = _places(bench)
        if now == before and corners[-1] != now:
            corners.append(now)
        before = now
    bench.run_for(0.2)
    return corners


def _lines(bench: Bench) -> list[str]:
    """Nenne die Zeilen, die LinuxCNC bekam, mit Zahlen wie auf dem Papier."""
    return [line.replace(".000000", "") for line in bench.machine.lines]


# ---- Parken --------------------------------------------------------------------------------------


def test_z_goes_up_first_then_to_the_place_then_down_and_only_then_it_is_off() -> None:
    """# SAFETY: Zur Seite fährt nur, was ganz oben ist. Und wer vorher ausschaltet, lässt Z genau
    dort los, wo sie etwas trifft (E7)."""
    bench = _ready_to_park()

    assert _park(bench)["status"] == "accepted"
    assert bench.activity == "moving"
    corners = _follow(bench)

    assert corners == [
        (100.0, 150.0, -40.0),
        (100.0, 150.0, 0.0),
        (380.0, 20.0, 0.0),
        (380.0, 20.0, -95.0),
    ]
    assert bench.machine.calls.count(OFF) == 1
    assert bench.events("parked") == ["Geparkt, die Maschine ist aus."]
    assert bench.events("sequence_failed") == []


def test_it_goes_down_slowly() -> None:
    """Dort steht vielleicht eine Stütze."""
    bench = _ready_to_park()

    _park(bench)
    _follow(bench)

    lines = _lines(bench)
    assert [line for line in lines if "Z-95" in line] == ["G53 G1 Z-95 F600"]
    assert "M9" in lines[: lines.index("G53 G1 Z-95 F600")], "Auch die Kühlung ist dann aus."


def test_zero_is_a_place_like_any_other() -> None:
    """# SAFETY: Sonst führe Z dort hinab, wo sie gerade steht, und nicht über der Stütze."""
    bench = _ready_to_park()

    _park(bench, x_mm=0.0, y_mm=0.0)
    _follow(bench)

    assert _places(bench) == (0.0, 0.0, -95.0)


def test_without_a_place_x_and_y_stay() -> None:
    bench = _ready_to_park()

    _park(bench, x_mm=None, y_mm=None)
    _follow(bench)

    assert _places(bench) == (100.0, 150.0, -95.0)


@pytest.mark.parametrize(("length_mm", "parks"), [(30.0, True), (30.2, False), (80.0, False)])
def test_a_long_tool_would_touch_down_first(length_mm: float, parks: bool) -> None:
    """# SAFETY: Die Höhe gilt für die leere Spindel. Abgelehnt fährt nichts los."""
    bench = _ready_to_park(tool=3, length_mm=length_mm)

    answer = _park(bench)

    if parks:
        assert answer["status"] == "accepted"
        return
    assert (answer["status"], answer["reason"]) == ("rejected", "wrong_tool")
    assert "T3" in str(answer["message"]) and "30 mm" in str(answer["message"])
    bench.run_for(1.0)
    assert (_places(bench), bench.activity) == ((100.0, 150.0, -40.0), "idle")


@pytest.mark.parametrize(
    ("length_mm", "max_tool_mm", "says"),
    [
        (80.0, 0.0, "keines stecken"),
        (0.0, 0.0, "keines stecken"),
        (0.0, 30.0, "weiß niemand"),
        (-12.0, 30.0, "weiß niemand"),
    ],
)
def test_a_tool_that_nobody_measured_is_not_short(
    length_mm: float, max_tool_mm: float, says: str
) -> None:
    """# SAFETY: 0 in der Werkzeugtabelle heißt „nicht gemessen“. Mit „nur ohne Werkzeug“ im Profil
    fuhr Z mit T3 und dieser Länge bis auf die Stütze hinab (B-406)."""
    bench = _ready_to_park(tool=3, length_mm=length_mm)

    answer = _park(bench, max_tool_mm=max_tool_mm)

    assert (answer["status"], answer["reason"]) == ("rejected", "wrong_tool")
    assert "T3" in str(answer["message"]) and says in str(answer["message"])
    bench.run_for(1.0)
    assert (_places(bench), bench.activity) == ((100.0, 150.0, -40.0), "idle")


@pytest.mark.parametrize(
    ("target", "named"), [("rapid", "Regler für den Eilgang"), ("feed", "Regler für den Vorschub")]
)
def test_with_an_override_at_zero_it_does_not_begin(target: str, named: str) -> None:
    """# SAFETY: 25 s lang geschah nichts. Dreht später jemand auf, fährt Z hinab (B-432)."""
    bench = _ready_to_park()
    bench.request("override.set", target=target, value=0)
    bench.run_for(0.1)

    answer = _park(bench)

    assert (answer["status"], answer["reason"]) == ("rejected", "not_available")
    assert named in str(answer["message"])
    bench.request("override.set", target=target, value=100)
    bench.run_for(2.0)
    assert (_places(bench), bench.activity) == ((100.0, 150.0, -40.0), "idle")


@pytest.mark.parametrize("why", ["nobody_said", "aborted"])
def test_nobody_parks_while_it_is_open_what_is_in_the_spindle(why: str) -> None:
    """# SAFETY: Ein langes Werkzeug träfe zuerst auf, auch wenn LinuxCNC keines kennt."""
    bench = _ready_to_park(None if why == "nobody_said" else 0)
    if why == "aborted":
        bench.send("mdi.execute", line="T5 M6")
        bench.run_until("tool_change")
        bench.request("program.stop")
        bench.run_until("idle")
    before = _places(bench)

    answer = _park(bench)

    assert (answer["status"], answer["reason"]) == ("rejected", "wrong_tool")
    assert "was wirklich in der Spindel steckt" in str(answer["message"])
    bench.run_for(1.0)
    assert (_places(bench), bench.activity) == (before, "idle")


def test_a_turning_spindle_comes_to_rest_before_z_goes_down() -> None:
    """# SAFETY: Der Fräser träfe sonst drehend auf die Stütze."""
    bench = _ready_to_park()
    bench.request("mdi.execute", line="M3 S12000")
    bench.run_until("idle")

    # Länger, als die Fahrt zur Seite dauert.
    _park(bench, spindle_coasts_s=20.0)
    stood_at = bench.clock.now
    while _places(bench)[2] > -1.0 or _places(bench)[0] != 380.0:
        assert bench.machine.spindle_speed == 0.0
        assert bench.clock.now - stood_at < 120.0, "Es fährt nie hinab."
        bench.run_for(0.02)

    assert bench.clock.now - stood_at >= 20.0
    _follow(bench)
    assert _places(bench)[2] == -95.0


def test_a_stop_on_the_way_leaves_it_switched_on() -> None:
    """# SAFETY: Halb hinabgefahren auszuschalten ist genau das, was Parken verhindern soll."""
    bench = _ready_to_park()
    _park(bench)
    bench.wait(lambda: bench.machine.axes[2].position < -20.0 and bench.x == 380.0)

    assert bench.request("program.stop")["status"] == "accepted"
    bench.run_until("idle")
    bench.run_for(2.0)

    assert bench.activity == "idle" and -95.0 < _places(bench)[2] < -20.0
    assert OFF not in bench.machine.calls and bench.events("parked") == []


def test_switching_off_on_the_way_works_at_once() -> None:
    """# SAFETY: „Maschine ausschalten“ und Not-Aus warten nie."""
    bench = _ready_to_park()
    _park(bench)
    bench.wait(lambda: bench.x > 200.0)

    assert bench.request("machine.disable")["status"] == "accepted"

    assert bench.activity == "off" and bench.x < 380.0


def test_an_estop_on_the_way_is_told_as_such() -> None:
    """Dann ist sie aus, und Z steht irgendwo."""
    bench = _ready_to_park()
    _park(bench)
    bench.wait(lambda: bench.x > 200.0)

    bench.chain.estop_chain_closed = False
    bench.run_until("estop")
    bench.run_for(0.5)

    (why,) = bench.events("sequence_failed")
    assert str(why).endswith("Nicht geparkt, die Maschine ist aus.")
    assert bench.events("parked") == []


def test_z_short_of_the_bottom_leaves_it_switched_on() -> None:
    """# SAFETY: Ohne Strom sänke sie von dort aus weiter, auf was auch immer."""
    bench = _ready_to_park()
    machine = bench.machine
    _park(bench)
    bench.wait(lambda: machine.axes[2].position < -10.0 and bench.x == 380.0)
    travel = machine.axes[2].travel
    assert travel is not None and travel.target == -95.0
    machine.axes[2].travel = Travel(travel.target + 5.0, travel.speed)
    bench.run_until("idle")
    bench.run_for(1.0)

    assert _places(bench)[2] == -90.0 and OFF not in machine.calls
    (why,) = bench.events("sequence_failed")
    assert str(why).startswith("Z ist nicht angekommen.")


@pytest.mark.parametrize("stuck", [2, 0, 1])
def test_an_axis_that_does_not_arrive_leaves_it_switched_on(stuck: int) -> None:
    """# SAFETY: Steht Z nicht oben, fährt nichts zur Seite. Steht X oder Y falsch, geht Z nicht
    hinab."""
    bench = _ready_to_park()
    machine = bench.machine
    machine.limits[stuck] = (-500.0, 500.0)
    _park(bench)
    bench.wait(lambda: machine.axes[stuck].travel is not None)
    travel = machine.axes[stuck].travel
    assert travel is not None
    machine.axes[stuck].travel = Travel(travel.target - 5.0, travel.speed)
    bench.run_until("idle")
    bench.run_for(1.0)

    assert bench.activity == "idle" and OFF not in machine.calls
    assert _places(bench)[2] > -40.0
    (why,) = bench.events("sequence_failed")
    assert str(why).endswith("Nicht geparkt, die Maschine ist noch ein.")


def test_a_refusal_of_linuxcnc_leaves_it_switched_on() -> None:
    bench = _ready_to_park()
    bench.machine.limits[0] = (0.0, 300.0)

    _park(bench)
    bench.run_until("idle")

    assert OFF not in bench.machine.calls
    (why,) = bench.events("sequence_failed")
    assert str(why).endswith("Nicht geparkt, die Maschine ist noch ein.")


def test_inches_and_relative_moves_of_the_operator_change_nothing() -> None:
    """# SAFETY: In Zoll wären es 2,4 m nach unten, und mit G91 lehnt LinuxCNC G53 ab."""
    bench = _ready_to_park()
    for line in ("G20", "G91"):
        bench.request("mdi.execute", line=line)
        bench.run_until("idle")
    bench.machine.lines.clear()

    _park(bench)
    _follow(bench)

    lines = bench.machine.lines
    first_move = next(index for index, line in enumerate(lines) if "G53" in line)
    assert any("G21" in line and "G90" in line for line in lines[:first_move])


def test_it_needs_a_reference() -> None:
    bench = Bench().ready().enabled()

    assert _park(bench)["reason"] == "not_homed"


def test_a_probe_that_touches_something_stays_where_it_is() -> None:
    """# SAFETY: Solange hält keine Berührung eine Fahrt an (B-376)."""
    bench = ProbeBench()
    bench.machine.tool_table = (bench.machine.tool_file[1], *bench.machine.tool_file)
    bench.fingers = {"probe"}
    bench.run_for(0.1)

    answer = _park(bench, max_tool_mm=500.0)

    assert (answer["status"], answer["reason"]) == ("rejected", "not_available")


# ---- Spindelprobe --------------------------------------------------------------------------------


@pytest.mark.parametrize(("direction", "code"), [("cw", "M3"), ("ccw", "M4")])
def test_the_spindle_runs_for_a_moment_and_goes_off_by_itself(direction: str, code: str) -> None:
    """# SAFETY: Niemand muss daran denken, sie wieder auszuschalten."""
    bench = _ready_to_park()

    answer = _try(bench, direction=direction, rpm=6000.0, seconds=2.0)
    assert answer["status"] == "accepted"
    assert f"{code} S6000" in _lines(bench)
    bench.run_for(1.5)
    assert (bench.machine.spindle_speed, bench.activity) == (6000.0, "moving")
    bench.run_until("idle")

    assert bench.machine.spindle_speed == 0.0
    assert bench.machine.speed_word == 0.0, "Ein M3 ohne S liefe sonst mit 6000 an."
    assert _places(bench) == (100.0, 150.0, -40.0)


def test_a_stop_ends_the_spindle_run_at_once() -> None:
    bench = _ready_to_park()
    _try(bench, direction="cw", rpm=6000.0, seconds=10.0)
    bench.run_for(0.5)

    assert bench.request("program.stop")["status"] == "accepted"

    assert bench.machine.spindle_speed == 0.0
    bench.run_for(12.0)
    assert bench.machine.spindle_speed == 0.0 and bench.activity == "idle"


def test_nothing_moves_while_the_spindle_is_tried() -> None:
    bench = _ready_to_park()
    _try(bench, direction="cw", rpm=6000.0, seconds=2.0)

    answer = bench.request(
        "jog.increment", axis="x", direction="plus", distance_mm=1.0, velocity_mm_min=60.0
    )

    assert answer["reason"] == "busy"


def test_a_spindle_that_linuxcnc_refuses_is_told() -> None:
    bench = _ready_to_park()
    _try(bench, direction="cw", rpm=6000.0, seconds=5.0)
    bench.run_for(0.5)
    bench.machine.report("spindle 0 amplifier fault")
    bench.run_until("idle", 2.0)

    assert bench.machine.spindle_speed == 0.0
    assert len(bench.events("sequence_failed")) == 1


def test_behind_a_relay_its_one_speed_stays() -> None:
    """Dort gibt es nur eine. Sie gilt auch nach der Probe (B-225)."""
    bench = Bench(resting_speed=18000.0).ready().homed()
    _try(bench, direction="cw", rpm=18000.0, seconds=0.5)
    bench.run_until("idle")

    assert (bench.machine.spindle_speed, bench.machine.speed_word) == (0.0, 18000.0)


def test_a_spindle_begins_no_trial_before_she_stands() -> None:
    """# SAFETY: Sonst kehrte sie sich aus voller Fahrt um. Erst warten und dann anlaufen darf sie
    auch nicht: Dann stünde längst jemand mit der Hand daneben."""
    bench = _ready_to_park()
    bench.request("mdi.execute", line="M3 S3000")
    bench.run_until("idle")
    refused = _try(bench, direction="ccw", rpm=6000.0, seconds=1.0)
    assert refused["reason"] == "busy" and "eingeschaltet" in refused["message"]

    bench.request("program.stop")
    refused = _try(bench, direction="ccw", rpm=6000.0, seconds=1.0, coasts_s=3.0)
    assert refused["reason"] == "busy" and "läuft noch aus" in refused["message"]
    bench.run_for(3.5)
    assert bench.machine.spindle_speed == 0.0, "Von selbst beginnt nichts."
    answer = _try(bench, direction="ccw", rpm=6000.0, seconds=1.0, coasts_s=3.0)
    assert answer["status"] == "accepted"


def _try(bench: Bench, coasts_s: float = 0.0, **params: Any) -> dict[str, Any]:
    return bench.request("spindle.try", coasts_s=coasts_s, **params)
