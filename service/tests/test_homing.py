"""Referenzfahrt am echten LinuxCNC, wenn ein Referenzschalter schon ausgelöst ist (B-107).

LinuxCNC fährt dann zuerst von ihm weg, bis zum doppelten Verfahrweg und ohne auf Grenzen zu achten.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from core.simulator import linuxcnc_available
from tests.hal.observer import POSITIONS, Observer
from tests.hal.rig import Rig

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

# Den Schalter von X löst der Test selbst aus. Der von Z liegt weiter 1 mm über ihrem Verfahrweg.
SWITCH_OF_X = (
    "unlinkp joint.0.home-sw-in",
    "net test-home-x joint.0.home-sw-in",
    "sets test-home-x 0",
)
X, _, Z = POSITIONS


@pytest.fixture
def rig(repository_root: Path, tmp_path: Path) -> Iterator[Rig]:
    with Rig(repository_root, tmp_path, custom_hal=SWITCH_OF_X) as rig:
        rig.accept("machine.enable")
        yield rig


@pytest.fixture
def observer(rig: Rig, tmp_path: Path) -> Iterator[Observer]:
    with Observer(tmp_path / "samples.jsonl") as observer:
        yield observer


def test_a_switch_that_trips_on_the_way_ends_the_homing_before_its_axis_moves(
    rig: Rig, observer: Observer
) -> None:
    """# SAFETY: Z fuhr, der Schalter von X löste aus, und X lief 800 mm andersherum."""
    rig.accept("axis.home", axis="all")
    _halcmd("sets", "test-home-x", "1")
    rig.until("idle", 20.0)

    ways = _ways(observer)
    assert ways[X] == (0.0, 0.0)
    assert ways[Z][1] > 0.5  # Z war schon unterwegs.
    assert _failures(rig) == [
        "Der Referenzschalter der Achse X hat ausgelöst, bevor sie an der Reihe war. Die "
        "Referenzfahrt ist abgebrochen. Bitte nachsehen, ob sie wirklich darauf steht."
    ]


def test_an_axis_leaves_a_switch_that_never_opens_for_a_short_way_only(
    rig: Rig, observer: Observer
) -> None:
    """# SAFETY: Ein klemmender Schalter. Sonst hielte X erst ihr Anschlag auf."""
    _halcmd("sets", "test-home-x", "1")
    rig.wait(lambda: _tripped(rig) == {"x"}, "der Schalter von X im Status")

    rig.accept("axis.home", axis="x", on_switch=["x"])
    rig.until("idle", 20.0)

    lowest, highest = _ways(observer)[X]
    assert lowest == 0.0 and 25.0 < highest < 27.0
    [message] = _failures(rig)
    assert "Achse X ist 25 mm von ihrem Referenzschalter weggefahren" in message


def test_an_axis_on_her_switch_homes_after_somebody_has_looked(
    rig: Rig, observer: Observer
) -> None:
    # Damit steht Z auf ihrem Schalter. Frei wird er 0,1 mm tiefer.
    _halcmd("setp", "J2_switch.home-pos", "0")
    rig.wait(lambda: _tripped(rig) == {"z"}, "der Schalter von Z im Status")

    rig.accept("axis.home", axis="z", on_switch=["z"])
    rig.until("idle", 20.0)

    assert rig.runtime.read_state().homed == {"x": False, "y": False, "z": True}
    assert _ways(observer)[Z][0] < -0.1
    assert _failures(rig) == []


def _tripped(rig: Rig) -> set[str]:
    limits = rig.machine["io"]["limits"]  # type: ignore[index]
    return {axis for axis, switches in limits.items() if switches["home"]}


def _ways(observer: Observer) -> dict[str, tuple[float, float]]:
    """Wie weit jedes Gelenk seit dem Beginn nach unten und nach oben kam, in mm."""
    samples = observer.samples()
    return {
        pin: (
            min(sample.pins[pin] - samples[0].pins[pin] for sample in samples),
            max(sample.pins[pin] - samples[0].pins[pin] for sample in samples),
        )
        for pin in POSITIONS
    }


def _failures(rig: Rig) -> list[str]:
    events = rig.runtime.drain_events()
    return [str(event["message"]) for event in events if event["name"] == "sequence_failed"]


def _halcmd(*arguments: str) -> None:
    subprocess.run(["halcmd", *arguments], check=True, capture_output=True, timeout=5.0)
