"""Übersetzung der Statuswerte von LinuxCNC in Zustandsmodell und Vertrag."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.machine import readings
from core.machine.offsets import Offsets
from core.state_machine import COORDINATE_SYSTEMS
from tests.linuxcnc_double import LinuxCncDouble


def test_the_work_position_follows_offsets_and_rotation() -> None:
    """Dieselbe Rechnung wie in LinuxCNC selbst."""
    machine = _document(
        actual_position=(10.0, 20.0, 5.0),
        tool_offset=(1.0, 2.0, 0.0),
        g5x_offset=(3.0, 4.0, 0.0),
        g92_offset=(1.0, 1.0, 0.0),
        rotation_xy=90.0,
    )

    position = machine["position"]
    assert position["machine"] == {"x": 10.0, "y": 20.0, "z": 5.0}
    assert position["work"] == pytest.approx({"x": 13.0, "y": -7.0, "z": 5.0})
    assert position["dtg"] == {"x": 0.0, "y": 0.0, "z": 0.0}


def test_a_shift_is_named_whatever_its_axis_and_sign() -> None:
    """Die Oberfläche übernimmt keine Werkzeuglänge, solange eine gilt (B-136)."""
    for shift in ((0.0, 0.0, 0.0), (5.0, 0.0, 0.0), (0.0, 0.0, -20.0)):
        position = _document(g92_offset=shift)["position"]
        assert position["shifted"] is any(shift)


def test_the_zero_point_is_where_the_work_position_is_zero() -> None:
    """Damit rechnet die Startprüfung, also muss er zu den angezeigten Positionen passen."""
    shifts = {
        "g5x_offset": (3.0, 4.0, -7.0),
        "g92_offset": (1.0, 2.0, 0.5),
        "rotation_xy": 90.0,
    }
    place = Offsets.of(_stat(**shifts)).zero_point

    there = _document(actual_position=place, **shifts)

    assert there["position"]["work"] == pytest.approx({"x": 0.0, "y": 0.0, "z": 0.0})


def test_the_whole_tool_offset_reaches_the_service() -> None:
    """Mit G43.1 kann auch eine Korrektur in X und Y gelten."""
    machine = _document(tool_offset=(1.0, 2.0, 20.0, 0.0))

    assert machine["tool_offset"] == {"x": 1.0, "y": 2.0, "z": 20.0}


def test_active_codes_are_named_as_in_the_program() -> None:
    machine = _document(gcodes=(999, 0, 10, 382, 540, 591, -1), mcodes=(999, 3, 5, -1))

    assert machine["active_gcodes"] == ["G0", "G1", "G38.2", "G54", "G59.1"]
    assert machine["active_mcodes"] == ["M3", "M5"]


@pytest.mark.parametrize(
    ("gcodes", "feed"),
    [
        ((7, 10, 210), 600.0),
        ((7, 10, 200), 15240.0),
        ((200, 10, 210), 600.0),  # Ganz vorn steht die Zeile, nicht G20.
    ],
)
def test_the_programmed_feed_is_always_in_millimetres(gcodes: tuple[int, ...], feed: float) -> None:
    """Unter G20 stand „600 mm/min“ da, und die Achse fuhr 15 m/min."""
    machine = _document(gcodes=gcodes, settings=(0.0, 600.0, 0.0))

    assert machine["feed_rate_set"] == pytest.approx(feed)


@pytest.mark.parametrize(("index", "name"), list(enumerate(COORDINATE_SYSTEMS, start=1)))
def test_every_coordinate_system_has_its_own_name(index: int, name: str) -> None:
    """G59.1 bis G59.3 dürfen nicht als ein anderes erscheinen."""
    assert _document(g5x_index=index)["active_wcs"] == name


@pytest.mark.parametrize(
    ("task_state", "expected"), [(1, "estop"), (2, "off"), (3, "off"), (4, "on"), (0, "off")]
)
def test_an_active_estop_never_looks_like_switched_off(task_state: int, expected: str) -> None:
    """# SAFETY: Not-Aus, ein und aus bleiben für den Bediener unterscheidbar."""
    assert _document(task_state=task_state)["machine_state"] == expected
    assert _observe(task_state=task_state).power == expected


@pytest.mark.parametrize(
    "spindle, direction",
    [
        ({"enabled": 1, "speed": 500.0, "direction": 1, "override": 1.0}, "cw"),
        ({"enabled": 1, "speed": -500.0, "direction": -1, "override": 1.0}, "ccw"),
        ({"enabled": 0, "speed": 0.0, "direction": 0, "override": 1.0}, "stopped"),
        ({"enabled": 0, "speed": 0.0, "direction": 1, "override": 1.0}, "stopped"),  # M3 S0
        # So steht es da, wenn ein Programm vor seinem M5 abgebrochen wurde.
        ({"enabled": 1, "speed": 500.0, "direction": 0, "override": 1.0}, "stopped"),
    ],
)
def test_the_spindle_direction(spindle: dict[str, float], direction: str) -> None:
    """# SAFETY: „Läuft“ neben einer Spindel, die steht, ist so falsch wie umgekehrt (B-207)."""
    machine = _document(spindle=(spindle,), settings=(0.0, 600.0, 12000.0))

    assert machine["spindle"] == {
        "direction": direction,
        "rpm_set": 0.0 if direction == "stopped" else abs(spindle["speed"]),
        "rpm_word": 12000.0,
        "switched_at": 12.5,
    }


@pytest.mark.parametrize(
    ("direction", "speed", "override", "turns"),
    [
        (1, 12000.0, 1.0, True),
        (-1, -12000.0, 0.5, True),
        (0, 12000.0, 1.0, False),  # nach einem Abbruch
        (1, 0.0, 1.0, False),  # M3 S0. Erst das nächste S setzt sie in Gang,
        (1, 12000.0, 0.0, False),  # und hier der Regler.
    ],
)
def test_when_the_spindle_shall_turn(
    direction: int, speed: float, override: float, turns: bool
) -> None:
    spindle = {"direction": direction, "speed": speed, "override": override}
    assert readings.spindle_shall_turn(SimpleNamespace(spindle=(spindle,))) is turns


def test_the_effective_tool_length_is_visible() -> None:
    machine = _document(tool_in_spindle=1, tool_offset=(0.0, 0.0, 20.0, 0.0))

    assert machine["tool"] == {
        "number": 1,
        "length_offset_active": True,
        "length_offset_mm": 20.0,
    }


def test_in_a_sharp_corner_the_path_goes_on_although_the_joints_stand() -> None:
    """Der eine Weg endet, der andere beginnt in die Gegenrichtung. Steht das Gelenk dabei kurz,
    sind beide noch schnell, und ein Stopp braucht seine Zeit."""
    assert readings.path_speed(_stat(current_vel=30.0)) == 30.0


@pytest.mark.parametrize(
    ("read", "moving", "current", "queue", "tool_change", "line"),
    [
        (4, 2, 3, 1, False, 2),  # Gewöhnliche Fahrt, voraus gelesen bis zum Wechsel in Zeile 4
        (4, 3, -1, 1, False, 4),  # Z fährt nach oben
        (4, 3, -1, 0, True, 4),  # LinuxCNC wartet
        (4, 3, 3, 0, True, 4),  # Z war schon oben
        (10, 3, -1, 0, False, 0),  # Spindelanlauf nach dem Wechsel, gelesen ist schon alles
        (10, 7, 9, 2, False, 7),
        (0, 0, 0, 0, False, 0),
    ],
)
def test_a_tool_change_has_a_line_although_linuxcnc_names_none(
    read: int, moving: int, current: int, queue: int, tool_change: bool, line: int
) -> None:
    """Aufgezeichnet am echten LinuxCNC. Ohne Zeile war der Fortschritt unbekannt."""
    stat = _stat(read_line=read, motion_line=moving, current_line=current, queue=queue)
    seen = readings.observe(LinuxCncDouble, stat, tool_change=tool_change, step_from=None)  # type: ignore[arg-type]
    assert seen.line == line
    assert seen.clearing is (current < 0 and queue > 0)


def test_only_the_joints_of_the_machine_count() -> None:
    """LinuxCNC liefert immer sechzehn. Was in den übrigen steht, bedeutet nichts."""
    unused = [{"velocity": 5.0, "homing": 1}] * 13
    joints = ({"velocity": 0.0, "homing": 0},) * 3

    observation = _observe(joint=(*joints, *unused), homed=(1, 1, 1, *(0,) * 13))

    assert not observation.moving
    assert not observation.homing
    assert observation.all_homed
    assert readings.speeds(_stat(joint=(*joints, *unused))) == (0.0, 0.0, 0.0)


@pytest.mark.parametrize(
    ("state", "expected"),
    [(1, "idle"), (2, "reading"), (3, "paused"), (4, "waiting"), (9, "reading")],
)
def test_an_unknown_interpreter_state_counts_as_unfinished(state: int, expected: str) -> None:
    """# SAFETY: „Fertig" sagt nur, was LinuxCNC ausdrücklich so nennt."""
    assert _observe(interp_state=state).interpreter == expected


def _document(**overrides: object) -> dict[str, dict[str, object]]:
    stat = _stat(**overrides)
    return readings.machine_document(  # type: ignore[return-value]
        LinuxCncDouble,  # type: ignore[arg-type]
        stat,
        Offsets.of(stat),
        tool=readings.tool_in_spindle(stat),
        spindle_is_held_back=False,
        spindle_switched_at=12.5,
    )


def _observe(**overrides: object) -> readings.Observation:
    stat = _stat(**overrides)
    return readings.observe(LinuxCncDouble, stat, tool_change=False, step_from=None)  # type: ignore[arg-type]


def _stat(**overrides: object) -> SimpleNamespace:
    """Kopiere den Status der Nachbildung und ändere einzelne Werte."""
    double = LinuxCncDouble(lambda: 0.0)
    names = (
        "actual_position", "current_line", "current_vel", "dtg", "exec_state", "feedrate",
        "g5x_index",
        "g5x_offset", "g92_offset", "gcodes", "homed", "inpos", "interp_state", "joint",
        "joints", "mcodes", "motion_line", "motion_mode", "position", "queue", "rapidrate",
        "read_line", "rotation_xy",
        "settings", "spindle", "task_mode", "task_paused", "task_state", "tool_in_spindle",
        "tool_offset",
    )  # fmt: skip
    values = {name: getattr(double, name) for name in names}
    assert set(overrides) <= set(values)
    return SimpleNamespace(**{**values, **overrides})


def test_in_the_dry_run_linuxcnc_is_wrong_about_spindle_and_tool() -> None:
    """Es glaubt, dass sie sich mit T2 dreht. Gezeigt wird, was wirklich ist (ADR-0032)."""
    stat = _stat(tool_in_spindle=2, spindle=({"direction": 1, "speed": 8000.0, "override": 1.0},))
    document = readings.machine_document(
        LinuxCncDouble,  # type: ignore[arg-type]
        stat,
        Offsets.of(stat),
        tool=7,
        spindle_is_held_back=True,
        spindle_switched_at=None,
    )

    assert document["tool"]["number"] == 7  # type: ignore[index]
    assert document["spindle"]["direction"] == "stopped"  # type: ignore[index]
    assert document["spindle"]["rpm_set"] == 0.0  # type: ignore[index]
