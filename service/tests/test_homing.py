"""Referenzfahrt am echten LinuxCNC mit klemmenden, losen und späten Referenzschaltern (B-107).

LinuxCNC fährt von einem ausgelösten Schalter weg, bis zum doppelten Verfahrweg und ohne auf Grenzen
zu achten. Alle Abschnitte der Fahrt prüft ``test_homing_watch.py``.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from core.simulator import linuxcnc_available
from tests.hal.observer import POSITIONS, Observer
from tests.hal.rig import ESTOP_CHAIN, Rig, halcmd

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
    with Rig(repository_root, tmp_path, custom_hal=(*SWITCH_OF_X, *ESTOP_CHAIN)) as rig:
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
    halcmd("sets", "test-home-x", "1")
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
    halcmd("sets", "test-home-x", "1")
    rig.wait(lambda: _tripped(rig) == {"x"}, "der Schalter von X im Status")

    rig.accept("axis.home", axis="x", on_switch=["x"])
    rig.until("idle", 20.0)

    lowest, highest = _ways(observer)[X]
    assert lowest == 0.0 and 25.0 < highest < 27.0
    [message] = _failures(rig)
    assert "Achse X ist 25 mm von ihrem Referenzschalter weggefahren" in message


def test_a_switch_that_jams_while_its_own_axis_searches_ends_the_homing(
    rig: Rig, observer: Observer
) -> None:
    """# SAFETY: Sie hatte ihn gefunden, er klemmte, und X fuhr 800 mm zurück."""
    rig.accept("axis.home", axis="x")
    rig.wait(lambda: _ways(observer)[X][0] < -1.0, "X sucht")
    halcmd("sets", "test-home-x", "1")
    rig.until("idle", 20.0)

    samples = observer.samples()
    deepest = min(sample.pins[X] for sample in samples)
    assert 25.0 < samples[-1].pins[X] - deepest < 27.0
    [message] = _failures(rig)
    assert "Achse X ist 25 mm von ihrem Referenzschalter weggefahren" in message


def test_a_cam_that_is_too_short_is_named_as_the_reason(rig: Rig, observer: Observer) -> None:
    """Danach nimmt LinuxCNC keinen Abbruch mehr an. Da stand nur, dass die Maschine ausging."""
    rig.accept("axis.home", axis="x")
    rig.wait(lambda: _ways(observer)[X][0] < -1.0, "X sucht")
    _brush_the_switch_of_x()
    rig.until("off", 20.0)

    # Zuletzt steht der Grund da, denn die Meldungszeile zeigt die jüngste Störung.
    *_, reason = rig.events()
    assert str(reason["message"]).startswith(
        "Referenzfahrt der Achse X abgebrochen: Der Referenzschalter war schon wieder frei. Die "
        "Achse steht wahrscheinlich dahinter."
    )


def _touch_a_cam_that_is_too_short(rig: Rig) -> None:
    _brush_the_switch_of_x()
    rig.until("off", 20.0)


def _press_the_estop(rig: Rig) -> None:
    rig.press_estop()


@pytest.mark.parametrize("what_happens", [_touch_a_cam_that_is_too_short, _press_the_estop])
def test_after_a_homing_cut_short_the_machine_can_be_switched_on_again(
    rig: Rig, observer: Observer, what_happens: Callable[[Rig], None]
) -> None:
    """LinuxCNC hielt X weiter für unterwegs und gab deshalb auch die Referenz von Z nicht her. Das
    Einschalten scheiterte jedes Mal daran, bis jemand den Service neu startete."""
    rig.accept("axis.home", axis="all")
    rig.wait(lambda: _ways(observer)[X][0] < -1.0, "X sucht")
    assert rig.runtime.read_state().homed["z"]
    what_happens(rig)

    rig.accept("machine.enable")
    assert rig.runtime.read_state().homed == {"x": False, "y": False, "z": False}
    rig.accept("axis.home", axis="z")
    rig.until("idle", 20.0)
    assert rig.runtime.read_state().homed["z"]


def test_a_loose_switch_never_gives_an_axis_a_wrong_reference(rig: Rig, observer: Observer) -> None:
    """# SAFETY: Sie galt als referenziert und stand 163 mm neben dem angezeigten Platz. Um so viel
    lagen auch ihre Grenzen daneben."""
    rig.accept("axis.home", axis="x")
    rig.wait(lambda: _ways(observer)[X][0] < -1.0, "X sucht")
    halcmd("sets", "test-home-x", "1")
    time.sleep(0.5)
    halcmd("sets", "test-home-x", "0")
    rig.wait(lambda: halcmd("getp", "joint.0.home-state") == "12", "X misst noch einmal")
    halcmd("sets", "test-home-x", "1")
    rig.until("off", 20.0)

    [message] = _failures(rig)
    assert message.startswith("Der Referenzschalter der Achse X löste an zwei Stellen aus, ")
    rig.accept("machine.enable")
    assert rig.runtime.read_state().homed == {"x": False, "y": False, "z": False}


def test_a_confirmed_axis_never_sets_off_when_her_switch_opens_before(
    rig: Rig, observer: Observer
) -> None:
    """# SAFETY: Sie steht am Ende ihres Wegs. Ist ihr Schalter frei, sucht LinuxCNC im Anschlag."""
    halcmd("sets", "test-home-x", "1")
    rig.wait(lambda: _tripped(rig) == {"x"}, "der Schalter von X im Status")

    rig.accept("axis.home", axis="all", on_switch=["x"])
    halcmd("sets", "test-home-x", "0")
    rig.until("idle", 20.0)

    assert _ways(observer)[X] == (0.0, 0.0)
    [message] = _failures(rig)
    assert message.startswith("Achse X soll auf ihrem Referenzschalter stehen, aber er ist frei.")


def test_an_axis_on_her_switch_homes_after_somebody_has_looked(
    rig: Rig, observer: Observer
) -> None:
    # Damit steht Z auf ihrem Schalter. Frei wird er 0,1 mm tiefer.
    halcmd("setp", "J2_switch.home-pos", "0")
    rig.wait(lambda: _tripped(rig) == {"z"}, "der Schalter von Z im Status")

    rig.accept("axis.home", axis="z", on_switch=["z"])
    rig.until("idle", 20.0)

    assert rig.runtime.read_state().homed == {"x": False, "y": False, "z": True}
    assert _ways(observer)[Z][0] < -0.1
    assert _failures(rig) == []


def _brush_the_switch_of_x() -> None:
    """Löse ihn für 20 Takte aus wie ein zu kurzer Nocken. Die Takte zählt HAL selbst.

    Zwei ``halcmd`` nacheinander lagen nur 3 ms auseinander. Stockte der Echtzeitteil auf einem
    Rechner der CI so lange, sah LinuxCNC den Schalter nie, und X suchte weiter.
    """
    halcmd("loadrt", "edge", "names=short-cam")
    halcmd("addf", "short-cam", "servo-thread")
    halcmd("setp", "short-cam.in-edge", "FALSE")
    halcmd("setp", "short-cam.out-width-ns", "20000000")
    halcmd("net", "test-home-x", "short-cam.out")
    halcmd("setp", "short-cam.in", "1")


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
    return [str(event["message"]) for event in rig.events() if event["name"] == "sequence_failed"]
