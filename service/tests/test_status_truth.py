"""Sagt der Status die Wahrheit? Verglichen mit der wirklichen Bewegung am echten LinuxCNC.

Aus den Prototypen P04 (Zustandsmodell) und P10 (Referenz). Was sich wirklich bewegt, liest ein
eigener Prozess alle 4 ms am HAL ab. Alle Tests benutzen dasselbe LinuxCNC: Nach jeder Lage muss
die Maschine ja weiter benutzbar sein.
"""

from __future__ import annotations

import os
import signal
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

import pytest

from core.simulator import linuxcnc_available
from tests.hal.observer import Observer
from tests.hal.rig import ESTOP_CHAIN, MACHINE_PROCESS, Rig

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

# So lange darf der Status höchstens Ruhe melden, während sich noch etwas bewegt. Er kommt alle
# 40 ms und beschreibt den Takt davor.
MAXIMUM_CONTRADICTION_SECONDS = 0.1
AT_REST = {"idle", "off", "estop", "program_paused", "tool_change"}
TOOL = {
    "tool": 1,
    "pocket": 1,
    "type": "end_mill",
    "length_mm": 10.0,
    "diameter_mm": 6.0,
    "comment": "",
}


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Rig]:
    directory = tmp_path_factory.mktemp("rig")
    with Rig(repository_root, directory, custom_hal=ESTOP_CHAIN, tools=[TOOL]) as rig:
        yield rig


@pytest.fixture
def rig(shared: Rig) -> Rig:
    shared.reset()
    return shared


@pytest.fixture
def observer(rig: Rig, tmp_path: Path) -> Iterator[Observer]:
    with Observer(tmp_path / "samples.jsonl") as observer:
        yield observer


# ---- Zustandsmodell (P04) ------------------------------------------------------------------------


@dataclass
class Watch(threading.Thread):
    """Schreibt mit, was der Service als Tätigkeit sieht."""

    rig: Rig
    seen: list[tuple[float, str]] = field(default_factory=list)
    running: bool = True

    def __hash__(self) -> int:
        return id(self)

    def __post_init__(self) -> None:
        super().__init__(daemon=True)

    def run(self) -> None:
        while self.running:
            self.seen.append((time.monotonic(), self.rig.activity))
            time.sleep(0.004)


@dataclass(frozen=True)
class Verdict:
    """Vergleich der gemeldeten mit der wahren Bewegung."""

    activities: list[str]
    moved_seconds: float
    contradiction_seconds: float
    """Längste Zeit, in der sich etwas bewegte, während der Status Ruhe meldete."""
    late_seconds: float
    """Zeit vom letzten Bewegen bis zur Ruhe im Status."""


def _judge(observer: Observer, watch: Watch, begin: float) -> Verdict:
    time.sleep(0.3)
    watch.running = False
    watch.join()
    samples = [sample for sample in observer.samples() if sample.time >= begin]
    reports = iter(watch.seen)
    _, activity = report = next(reports)
    following = next(reports, None)
    moved = longest = 0.0
    contradiction_since: float | None = None
    last_move = begin
    for earlier, sample in pairwise(samples):
        while following is not None and following[0] <= sample.time:
            report, following = following, next(reports, None)
        activity = report[1]
        if not sample.moved_since(earlier):
            contradiction_since = None
            continue
        moved += sample.time - earlier.time
        last_move = sample.time
        if activity in AT_REST:
            contradiction_since = contradiction_since or earlier.time
            longest = max(longest, sample.time - contradiction_since)
        else:
            contradiction_since = None
    activities = [
        name
        for index, (_, name) in enumerate(watch.seen)
        if index == 0 or watch.seen[index - 1][1] != name
    ]
    at_rest = next((t for t, name in watch.seen if t > last_move and name in AT_REST), last_move)
    return Verdict(activities, moved, longest, at_rest - last_move)


def _run(rig: Rig, text: str, during: Callable[[Rig], None] = lambda _rig: None) -> None:
    rig.start_program(text)
    during(rig)
    rig.until("idle", 25.0)


def _pause(rig: Rig) -> None:
    time.sleep(0.6)
    rig.accept("program.pause")
    rig.until("program_paused", 2.0)
    time.sleep(0.6)
    rig.accept("program.resume")


def _wait_for_m0(rig: Rig) -> None:
    rig.until("program_paused", 10.0)
    time.sleep(0.3)
    rig.accept("program.resume")


def _feed_zero(rig: Rig) -> None:
    time.sleep(0.6)
    rig.accept("override.set", target="feed", value=0.0)
    time.sleep(0.8)
    # Alles steht, aber ein höherer Vorschub genügt, und es fährt weiter.
    assert rig.activity == "program", rig.runtime.drain_events()
    rig.accept("override.set", target="feed", value=100.0)


def _stop(rig: Rig) -> None:
    time.sleep(0.8)
    rig.accept("program.stop")
    assert rig.activity == "idle"


def _confirm_the_tool(rig: Rig) -> None:
    rig.until("tool_change")
    time.sleep(0.5)
    rig.accept("tool_change.confirm", request=rig.runtime.tool_change["request"], tool=1)  # type: ignore[index]


def _estop(rig: Rig) -> None:
    time.sleep(0.8)
    rig.press_estop()
    rig.make_ready()


def _single_block(rig: Rig, text: str = "G21 G90\nG1 X20 F1500\nG1 X40\nG1 X5\nM2\n") -> None:
    rig.accept("program.set_single_block", enabled=True)
    rig.load_program(text)
    rig.accept("program.start")
    while rig.activity != "idle":
        rig.until("program_paused", 5.0)
        rig.accept("program.resume")
        rig.wait(lambda: rig.activity in {"program_paused", "idle"}, "nächster Halt")
    rig.accept("program.set_single_block", enabled=False)


def _held_jog(rig: Rig) -> None:
    rig.hold_jog(1.0, axis="y")
    rig.accept("jog.stop", axis="y")


def _step(rig: Rig) -> None:
    rig.accept("jog.increment", axis="x", direction="plus", distance_mm=20.0, velocity_mm_min=900.0)
    assert rig.request("axis.home", axis="x").reason == "busy"


_DASHES = "".join(f"G1 X{30 + (i % 2) * 0.1:.1f} Y{i * 0.01:.2f} F3000\n" for i in range(200))
SITUATIONS: dict[str, tuple[Callable[[Rig], None], set[str], str | None]] = {
    "short program": (
        lambda rig: _run(rig, "G21 G90\nG1 X40 F1500\nM2\n"),
        {"program"},
        "finished",
    ),
    "end with percent": (
        lambda rig: _run(rig, "%\nG21 G90\nG1 X30 F1500\n%\n"),
        {"program"},
        "finished",
    ),
    "many short blocks": (
        lambda rig: _run(rig, f"G21 G90 G64 P0.05\n{_DASHES}M2\n"),
        {"program"},
        "finished",
    ),
    "feed override zero": (
        lambda rig: _run(rig, "G21 G90\nG1 X60 F1500\nM2\n", _feed_zero),
        {"program"},
        "finished",
    ),
    "dwell": (
        lambda rig: _run(rig, "G21 G90\nG1 X20 F1500\nG4 P1.5\nG1 X10\nM2\n"),
        {"program"},
        "finished",
    ),
    "spindle and message": (
        lambda rig: _run(rig, "G21 G90\nM3 S6000\n(MSG,Spannung pruefen)\nG1 X40 F1500\nM5\nM2\n"),
        {"program"},
        "finished",
    ),
    "pause": (
        lambda rig: _run(rig, "G21 G90\nG1 X60 F1500\nM2\n", _pause),
        {"program", "program_paused"},
        "finished",
    ),
    "pause in a long program": (
        lambda rig: _run(
            rig,
            "G21 G90\n" + "".join(f"G1 X{60 if i % 2 else 10} F2500\n" for i in range(4)) + "M2\n",
            _pause,
        ),
        {"program", "program_paused"},
        "finished",
    ),
    "M0": (
        lambda rig: _run(rig, "G21 G90\nG1 X30 F1500\nM0\nG1 X50\nG1 X10\nM2\n", _wait_for_m0),
        {"program", "program_paused"},
        "finished",
    ),
    "single block": (_single_block, {"program", "program_paused"}, "finished"),
    # In der Verweilzeit steht alles, danach fährt Z von selbst hoch.
    "drill cycle in single block": (
        lambda rig: _single_block(rig, "G21 G90\nG82 X30 Y9 Z-9 R-5 P0.8 F900\nG80\nM2\n"),
        {"program", "program_paused"},
        "finished",
    ),
    "tool change": (
        lambda rig: _run(rig, "G21 G90\nG1 X20 F1500\nT1 M6\nG1 X40\nM2\n", _confirm_the_tool),
        {"program", "tool_change"},
        "finished",
    ),
    "stop": (
        lambda rig: _run(rig, "G21 G90\nG1 X200 F1500\nG1 X10\nM2\n", _stop),
        {"program"},
        "aborted",
    ),
    "fault in line 4": (
        lambda rig: _run(rig, "G21 G90\nG1 X30 F1500\nG1 X20\nG1 X10 Q\nG1 X0\nM2\n"),
        {"program"},
        "failed",
    ),
    "estop": (
        lambda rig: _run(rig, "G21 G90\nG1 X300 F1500\nM2\n", _estop),
        {"program", "estop", "homing"},
        "failed",
    ),
    "step": (_step, set(), None),
    "typed line": (lambda rig: rig.accept("mdi.execute", line="G1 X35 F900"), set(), None),
    "held jog": (_held_jog, {"jogging"}, None),
    "homing": (lambda rig: rig.accept("axis.home", axis="all"), {"homing"}, None),
}


@pytest.mark.parametrize("situation", SITUATIONS)
def test_the_status_tells_the_truth(rig: Rig, observer: Observer, situation: str) -> None:
    """# SAFETY: Wer „bereit" oder „Pause" liest, greift in die Maschine (B-14, B-25)."""
    action, expected, outcome = SITUATIONS[situation]
    watch = Watch(rig)
    begin = time.monotonic()
    watch.start()

    action(rig)
    rig.until("idle", 25.0)
    verdict = _judge(observer, watch, begin)

    assert verdict.moved_seconds > 0.2, verdict
    assert verdict.contradiction_seconds < MAXIMUM_CONTRADICTION_SECONDS, verdict
    assert verdict.late_seconds < 1.0, verdict
    assert expected <= set(verdict.activities), verdict
    # Kurz zu sehen sein dürfen auch der Ablauf dazwischen und nach dem Not-Aus „aus".
    in_passing = {"idle", "moving"} | ({"off"} if "estop" in expected else set())
    assert set(verdict.activities) <= expected | in_passing, verdict
    assert verdict.activities[-1] == "idle", verdict
    events = rig.runtime.drain_events()
    ended = [entry["data"]["outcome"] for entry in events if entry["name"] == "program_ended"]  # type: ignore[index]
    assert ended == ([outcome] if outcome else []), events
    # Danach nimmt die Maschine das nächste Kommando an (B-25).
    rig.accept("jog.increment", axis="y", direction="plus", distance_mm=1.0, velocity_mm_min=600.0)


# ---- Referenz (P10) ------------------------------------------------------------------------------


def _switch_off(rig: Rig) -> None:
    rig.accept("machine.disable")


def _press_estop(rig: Rig) -> None:
    rig.press_estop()


def _trip_the_chain(rig: Rig) -> None:
    pid = rig.pid(MACHINE_PROCESS)
    os.kill(pid, signal.SIGSTOP)
    time.sleep(0.4)
    os.kill(pid, signal.SIGCONT)
    rig.until("off")


def test_the_programmed_feed_is_in_millimetres_whatever_the_unit(rig: Rig) -> None:
    """LinuxCNC nennt die Zahl hinter dem F, wie sie dasteht. Unter G20 war das 25-mal zu wenig."""
    seen = []
    # Ein F im Satz von G20 oder G21 zählt noch in der Einheit davor.
    for line in ("G20", "F10", "G21", "F300", "G20 F100"):
        rig.move(line)
        seen.append(rig.machine["feed_rate_set"])

    assert seen[1:] == pytest.approx([254.0, 254.0, 300.0, 100.0])


@pytest.mark.parametrize("cause", [_switch_off, _press_estop, _trip_the_chain])
def test_without_power_every_axis_loses_its_reference(
    rig: Rig, observer: Observer, cause: Callable[[Rig], None]
) -> None:
    """# SAFETY: Stromlos kann Z absinken, und die Karte bemerkt es nicht (B-20, E8)."""
    cause(rig)
    assert not any(rig.runtime.read_state().homed.values())

    rig.accept("machine.enable")
    time.sleep(0.2)
    assert rig.runtime.read_state().homed == {"x": False, "y": False, "z": False}
    before = observer.samples()[-1]
    jog = {"axis": "x", "direction": "plus", "velocity_mm_min": 1500.0}
    for name, params in (
        ("mdi.execute", {"line": "G0 X50"}),
        ("jog.increment", {**jog, "distance_mm": 5.0}),
        ("jog.start", {**jog, "owner": "test"}),
    ):
        assert rig.request(name, **params).reason == "not_homed"
    time.sleep(0.2)
    assert not observer.samples()[-1].moved_since(before)

    rig.accept("axis.home", axis="all")
    rig.until("idle", 40.0)
    assert all(rig.runtime.read_state().homed.values())
    rig.accept("mdi.execute", line="G0 X50")
