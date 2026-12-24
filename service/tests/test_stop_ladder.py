"""Hält die Maschine immer an? Totmann und Stopp-Leiter am echten LinuxCNC.

Aus den Prototypen P03 (Totmann) und P02 (Stopp-Leiter). Gemessen wird die wahre Achslage am HAL.
Alle Tests benutzen dasselbe LinuxCNC. Es überhört Kommandos, wenn ein Test das verlangt. Was die
Steuerung ganz beendet, steht in ``test_release_chain.py``.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from core.simulator import linuxcnc_available
from tests.hal.observer import AXES_ON, Observer
from tests.hal.rig import LONG_PROGRAM, Rig, use_shim

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

_JOG_STOP = "jog 0"
_STEP = {"axis": "x", "direction": "plus", "distance_mm": 200.0, "velocity_mm_min": 1500.0}


class HardOfHearing(Rig):
    """Ein Lauf, in dem LinuxCNC Kommandos auf Wunsch überhört."""

    ignored: Path

    def ignore(self, *commands: str) -> None:
        self.ignored.write_text("\n".join(commands), encoding="utf-8")


@pytest.fixture(scope="module")
def shared(
    repository_root: Path, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[HardOfHearing]:
    directory = tmp_path_factory.mktemp("rig")
    with pytest.MonkeyPatch.context() as patch:
        ignored = use_shim(patch, directory)
        with HardOfHearing(repository_root, directory) as rig:
            rig.ignored = ignored
            yield rig


@pytest.fixture
def rig(shared: HardOfHearing) -> HardOfHearing:
    shared.ignore()
    shared.reset()
    return shared


@pytest.fixture
def observer(rig: HardOfHearing, tmp_path: Path) -> Iterator[Observer]:
    with Observer(tmp_path / "samples.jsonl") as observer:
        yield observer


# ---- Totmann (P03) -------------------------------------------------------------------------------


@pytest.mark.parametrize("direction", ["plus", "minus"])
def test_letting_go_stops_the_axis_at_once(
    rig: HardOfHearing, observer: Observer, direction: str
) -> None:
    """# SAFETY"""
    if direction == "minus":
        rig.move("G53 G0 X100")
    rig.hold_jog(0.6, direction=direction)

    event = time.monotonic()
    rig.accept("jog.stop", axis="x")
    stop = observer.stop_after(event)

    assert stop.seconds < 0.25, stop
    assert stop.distance_mm < 3.0, stop
    rig.until("idle", 1.0)
    assert rig.runtime.drain_events() == []


def test_without_renewal_the_axis_stops_and_stays(rig: HardOfHearing, observer: Observer) -> None:
    """# SAFETY: Gleich ob Browser, Netz oder Service schweigt (B-11)."""
    rig.hold_jog(0.6)

    stop = observer.stop_after(time.monotonic())

    assert 0.3 < stop.seconds < 0.75, stop
    assert stop.distance_mm < 16.0, stop
    assert [entry["name"] for entry in rig.runtime.drain_events()] == ["deadman_stop"]
    # Eine Erneuerung, die erst jetzt kommt, bewegt nichts mehr.
    for _ in range(4):
        assert rig.request("jog.renew", owner="test", axis="x").reason == "jog_ended"
        time.sleep(0.15)
    assert observer.samples()[-1].x == pytest.approx(stop.last.x, abs=0.001)
    rig.accept("jog.increment", **{**_STEP, "distance_mm": 1.0})


# ---- Stopp-Leiter (P02) --------------------------------------------------------------------------


_MOTIONS: dict[str, Callable[[Rig], None]] = {
    "program": lambda rig: rig.start_program(LONG_PROGRAM),
    "typed line": lambda rig: rig.accept("mdi.execute", line="G1 X350 F1500"),
    "step": lambda rig: rig.accept("jog.increment", **_STEP),
    "jog": lambda rig: rig.hold_jog(0.2),
    "homing": lambda rig: rig.accept("axis.home", axis="x"),
}


@pytest.mark.parametrize("deaf", [False, True], ids=["abort works", "abort ignored"])
@pytest.mark.parametrize("motion", _MOTIONS)
def test_stop_ends_every_motion_even_if_linuxcnc_ignores_it(
    rig: HardOfHearing, observer: Observer, motion: str, deaf: bool
) -> None:
    """# SAFETY: Wirkt der Abbruch nicht, folgt das Ausschalten von selbst (B-12)."""
    if motion == "homing":
        rig.move("G53 G0 X100")
    _MOTIONS[motion](rig)
    time.sleep(0.3)
    if deaf:
        rig.ignore("abort")

    event = time.monotonic()
    rig.accept("program.stop")
    stop = observer.stop_after(event)

    assert stop.seconds < (0.9 if deaf else 0.4), stop
    assert rig.activity == ("off" if deaf else "idle")
    assert observer.samples()[-1].pins[AXES_ON] == (0.0 if deaf else 1.0)


@pytest.mark.parametrize(
    ("ignored", "ends_as", "seconds"),
    [((_JOG_STOP,), "idle", 0.6), ((_JOG_STOP, "abort"), "off", 1.1)],
    ids=["stop ignored", "stop and abort ignored"],
)
def test_letting_go_works_even_if_linuxcnc_ignores_it(
    rig: HardOfHearing, observer: Observer, ignored: tuple[str, ...], ends_as: str, seconds: float
) -> None:
    """# SAFETY: Dasselbe ab der ersten Stufe (B-12)."""
    rig.hold_jog(0.4)
    rig.ignore(*ignored)

    event = time.monotonic()
    rig.accept("jog.stop", axis="x")
    stop = observer.stop_after(event)

    assert stop.seconds < seconds, stop
    rig.until(ends_as, 2.0)
    failures = [entry for entry in rig.runtime.drain_events() if entry["name"] == "sequence_failed"]
    assert len(failures) == len(ignored)
