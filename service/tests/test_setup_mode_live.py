"""Einrichtbetrieb, Parken und Spindelprobe am echten LinuxCNC (ADR-0041, ADR-0043, P10)."""

from __future__ import annotations

import time
from collections.abc import Iterator, Mapping
from itertools import pairwise
from pathlib import Path
from typing import cast

import pytest

from core.simulator import linuxcnc_available
from core.state_machine import AXES
from tests.hal.observer import AXES_ON, POSITIONS, SPINDLE_COMMAND, Observer
from tests.hal.rig import ESTOP_CHAIN, Rig, halcmd

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

LIMIT_SWITCHES = tuple(
    line
    for joint in range(3)
    for end in ("neg", "pos")
    for line in (
        f"net switch-{joint}-{end} joint.{joint}.{end}-lim-sw-in",
        f"sets switch-{joint}-{end} 0",
    )
)
"""So löst ein Test einen Endschalter aus."""


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Rig]:
    directory = tmp_path_factory.mktemp("rig")
    with Rig(repository_root, directory, custom_hal=(*ESTOP_CHAIN, *LIMIT_SWITCHES)) as rig:
        yield rig


@pytest.fixture
def mill(shared: Rig) -> Iterator[Rig]:
    """Eingeschaltet, aber ohne Referenz."""
    if shared.activity != "off":
        shared.accept("machine.disable")
    shared.until("off")
    shared.accept("machine.enable")
    shared.until("idle")
    assert not any(shared.runtime.read_state().homed.values())
    shared.runtime.drain_events()
    yield shared
    halcmd("sets", "estop-chain", "1")
    for joint in range(3):
        for end in ("neg", "pos"):
            halcmd("sets", f"switch-{joint}-{end}", "0")
    shared.accept("program.stop")


def _joints() -> list[float]:
    return [float(halcmd("getp", f"joint.{joint}.pos-cmd")) for joint in range(3)]


def _enter(mill: Rig) -> None:
    mill.accept("setup.enter", owner="test")
    assert mill.activity == "setup"


def _step(mill: Rig, axis: str, direction: str, distance_mm: float) -> None:
    mill.accept("setup.step", owner="test", axis=axis, direction=direction, distance_mm=distance_mm)
    mill.wait(lambda: _setup(mill) is None or _setup(mill)["moving"] is None, "Schritt", 5.0)


def _setup(mill: Rig) -> Mapping[str, object]:
    return cast(Mapping[str, object], mill.machine["setup"])


def test_steps_go_exactly_so_far_without_a_reference(mill: Rig, tmp_path: Path) -> None:
    """# SAFETY: P10. Jede Achse einzeln, alle anderen stehen, und niemand wird je schneller."""
    _enter(mill)
    began = _joints()
    with Observer(tmp_path / "pins.jsonl") as seen:
        for axis, direction, distance in (
            ("x", "plus", 1),
            ("y", "minus", 0.1),
            ("z", "minus", 0.01),
            ("x", "minus", 0.1),
        ):
            _step(mill, axis, direction, distance)
        samples = seen.samples()

    moved = [now - before for now, before in zip(_joints(), began, strict=True)]
    assert moved == pytest.approx([0.9, -0.1, -0.01], abs=1e-6)
    assert _setup(mill)["moved_mm"] == pytest.approx({"x": 0.9, "y": -0.1, "z": -0.01}, abs=0.001)
    pairs = [
        (earlier, later)
        for earlier, later in pairwise(samples)
        # Zwischen zwei Schritten stehen alle mindestens einen Takt lang. Stockt der Beobachter
        # länger, sieht er das Ende des einen und den Anfang des nächsten auf einmal.
        if later.time - earlier.time < 0.01
    ]
    assert len(pairs) > len(samples) / 2
    assert all(len(later.moved_since(earlier)) <= 1 for earlier, later in pairs), (
        "Nie fahren zwei Achsen zugleich."
    )
    speeds = [
        abs(way) / (later.time - earlier.time)
        for earlier, later in zip(samples, samples[25:], strict=False)
        for way in later.moved_since(earlier).values()
    ]
    assert 1.8 < max(speeds) < 2.1
    assert mill.events() == []


def test_the_feed_override_has_no_say_in_it(mill: Rig) -> None:
    """Auf 0 % fährt ein Jog nicht. Ein Schritt, der erst später käme, wäre gefährlicher."""
    mill.accept("override.set", target="feed", value=0.0)
    try:
        _enter(mill)
        began = _joints()
        _step(mill, "y", "plus", 1)
        assert _joints()[1] - began[1] == pytest.approx(1.0, abs=1e-6)
    finally:
        mill.accept("override.set", target="feed", value=100.0)


@pytest.mark.parametrize("cause", ["limit", "estop"])
def test_limit_switch_and_estop_count_in_the_middle_of_a_step(mill: Rig, cause: str) -> None:
    """# SAFETY: Auch ohne Referenz. Danach ist die Maschine aus und der Einrichtbetrieb vorbei."""
    _enter(mill)
    began = _joints()
    mill.accept("setup.step", owner="test", axis="x", direction="plus", distance_mm=1)
    time.sleep(0.15)
    halcmd("sets", *(("switch-0-pos", "1") if cause == "limit" else ("estop-chain", "0")))
    mill.until("off" if cause == "limit" else "estop")
    time.sleep(0.3)

    stood_at = _joints()
    assert 0.0 < stood_at[0] - began[0] < 0.9
    assert _setup(mill) is None
    halcmd("sets", "switch-0-pos", "0")
    halcmd("sets", "estop-chain", "1")
    mill.accept("machine.enable")
    time.sleep(0.5)
    assert _joints() == stood_at
    assert (
        mill.request("setup.step", owner="test", axis="x", direction="plus", distance_mm=1).reason
        == "wrong_mode"
    )


def test_homing_follows_right_after_it(mill: Rig) -> None:
    """Danach fahren die Achsen wieder wie immer, mit Verfahrgrenzen."""
    _enter(mill)
    _step(mill, "x", "plus", 1)

    mill.accept("axis.home", axis="all")
    mill.until("idle", 40.0)

    assert mill.runtime.read_state().all_homed and _setup(mill) is None
    mill.move("G53 G0 X12")
    assert _joints()[0] == pytest.approx(12.0, abs=1e-6)


def test_a_reference_outlives_it(mill: Rig) -> None:
    """LinuxCNC zählt weiter mit. Die nächste Fahrt im Programm geht an dieselbe Stelle wie sonst,
    und am Ende des Verfahrwegs fährt auch kein Schritt darüber hinaus."""
    mill.accept("axis.home", axis="all")
    mill.until("idle", 40.0)
    mill.move("G53 G0 X0.5 Y20 Z-5")
    _enter(mill)
    for axis, direction in zip(AXES, ("plus", "minus", "plus"), strict=True):
        _step(mill, axis, direction, 1)
    assert _joints() == pytest.approx([1.5, 19.0, -4.0], abs=1e-6)

    mill.accept("setup.leave")
    mill.until("idle")
    assert mill.runtime.read_state().all_homed
    mill.move("G91 G1 X10 F1200")
    mill.move("G90")
    assert _joints() == pytest.approx([11.5, 19.0, -4.0], abs=1e-6)

    mill.move("G53 G0 X0.5")
    _enter(mill)
    mill.runtime.drain_events()
    mill.accept("setup.step", owner="test", axis="x", direction="minus", distance_mm=1)
    mill.until("idle")
    assert _joints()[0] == pytest.approx(0.5, abs=1e-6)
    assert [event["message"] for event in mill.events()] == [
        "Der Schritt der Achse X wurde nicht ausgeführt."
    ]


# ---- Parken und ausschalten ----------------------------------------------------------------------


def _park(mill: Rig, **changes: object) -> None:
    place = {"x_mm": 60.0, "y_mm": 10.0, "z_mm": -30.0, "max_tool_mm": 30.0}
    mill.accept(
        "machine.park_and_disable",
        **{**place, "down_mm_min": 600.0, "spindle_coasts_s": 2.0, **changes},
    )


def test_it_parks_and_only_then_switches_off(mill: Rig, tmp_path: Path) -> None:
    """# SAFETY: Zur Seite nur ganz oben, hinab erst dort und mit stehender Spindel, und der Strom
    geht erst weg, wenn Z unten steht (E7). Auch nach G20 und G91."""
    mill.accept("axis.home", axis="all")
    mill.until("idle", 40.0)
    mill.accept("tool.set_in_spindle", tool=0, length_mm=0.0)
    mill.until("idle")
    mill.move("G53 G0 X20 Y50 Z-20")
    mill.move("M3 S3000")
    mill.move("G20")
    mill.move("G91")

    offsets = [float(halcmd("getp", f"joint.{joint}.motor-offset")) for joint in range(3)]

    with Observer(tmp_path / "pins.jsonl") as seen:
        _park(mill)
        mill.until("off", 60.0)
        on = [sample for sample in seen.samples() if sample.pins[AXES_ON]]
    places = [
        tuple(sample.pins[pin] - offset for pin, offset in zip(POSITIONS, offsets, strict=True))
        for sample in on
    ]
    sideways = [(x, y, z) for x, y, z in places if 21.0 < x < 59.0 or 11.0 < y < 49.0]
    assert sideways and max(abs(z) for _, _, z in sideways) < 0.01
    down = [sample for sample, (x, _, z) in zip(on, places, strict=True) if x > 59.99 and z < -0.01]
    assert down and not any(sample.pins[SPINDLE_COMMAND] for sample in down)
    assert places[-1] == pytest.approx((60.0, 10.0, -30.0), abs=0.01)
    assert "Geparkt, die Maschine ist aus." in [event["message"] for event in mill.events()]


def test_a_stop_while_parking_keeps_it_on(mill: Rig) -> None:
    """# SAFETY: Halb hinabgefahren auszuschalten ist genau das, was Parken verhindern soll."""
    mill.accept("axis.home", axis="all")
    mill.until("idle", 40.0)
    mill.accept("tool.set_in_spindle", tool=0, length_mm=0.0)
    mill.until("idle")
    _park(mill)
    mill.wait(lambda: _joints()[2] < -10.0, "auf dem Weg nach unten", 60.0)

    mill.accept("program.stop")

    assert mill.activity == "idle" and -30.0 < _joints()[2] < -9.0
    time.sleep(1.0)
    assert mill.activity == "idle"


# ---- Spindelprobe --------------------------------------------------------------------------------


@pytest.mark.parametrize(("direction", "sign"), [("cw", 1.0), ("ccw", -1.0)])
def test_the_spindle_runs_for_a_moment(mill: Rig, direction: str, sign: float) -> None:
    """Richtig herum, mit der verlangten Drehzahl, und danach ist sie von selbst aus."""
    mill.accept("axis.home", axis="all")
    mill.until("idle", 40.0)

    mill.accept("spindle.try", direction=direction, rpm=4000.0, seconds=1.0, coasts_s=0.0)
    time.sleep(0.5)
    assert float(halcmd("getp", "spindle.0.speed-out")) == pytest.approx(sign * 4000.0)
    mill.until("idle", 10.0)

    assert halcmd("getp", "spindle.0.on") == "FALSE"
    assert float(halcmd("getp", "spindle.0.speed-out")) == 0.0
