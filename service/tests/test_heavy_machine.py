"""Hält auch eine Maschine geordnet an, die lange bremst? Am echten LinuxCNC (B-94).

LinuxCNC bremst nicht immer mit der ganzen Beschleunigung, eine einzelne Zeile nur mit der halben
und einen einzelnen Bogen mit einem Viertel. Bei 50 mm/s² dauert das aus 3000 mm/min bis zu 4 s.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from core.simulator import linuxcnc_available
from tests.hal.observer import AXES_ON, Observer
from tests.hal.rig import Rig, use_shim

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

_ARC = "G17 G2 X150 Y100 I-50 J0 F3000"
_TURNS = "G21 G90\nG17\n" + "G2 I-50 J0 F3000\n" * 4 + "M2\n"


@pytest.fixture(scope="module")
def shared(
    repository_root: Path, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[tuple[Rig, Path]]:
    directory = tmp_path_factory.mktemp("heavy")
    with pytest.MonkeyPatch.context() as patch:
        ignored = use_shim(patch, directory)
        with Rig(repository_root, directory, acceleration_mm_s2=50.0) as rig:
            yield rig, ignored


@pytest.fixture
def rig(shared: tuple[Rig, Path]) -> Rig:
    rig, ignored = shared
    ignored.write_text("", encoding="utf-8")
    rig.reset()
    return rig


@pytest.fixture
def observer(rig: Rig, tmp_path: Path) -> Iterator[Observer]:
    with Observer(tmp_path / "samples.jsonl") as observer:
        yield observer


def _drive(rig: Rig, motion: str, seconds: float = 2.0) -> None:
    """Fahre los und lass die Maschine beschleunigen."""
    rig.move("G90 G53 G0 X150 Y100")
    if motion == "program":
        rig.start_program(_TURNS)
    else:
        rig.accept("mdi.execute", line=_ARC if motion == "arc" else "G90 G53 G0 X390")
    time.sleep(seconds)


@pytest.mark.parametrize("motion", ["line", "arc", "program"])
def test_a_stop_brakes_to_the_end_and_keeps_the_reference(
    rig: Rig, observer: Observer, motion: str
) -> None:
    """Früher schaltete sich die Maschine dabei nach gut einer Sekunde aus."""
    _drive(rig, motion)

    event = time.monotonic()
    rig.accept("program.stop")
    stop = observer.stop_after(event)

    assert stop.seconds > 1.4, stop
    assert rig.activity == "idle"
    assert rig.runtime.read_state().all_homed
    assert all(sample.pins[AXES_ON] == 1.0 for sample in observer.samples())
    names = [entry["name"] for entry in rig.runtime.drain_events()]
    assert "sequence_failed" not in names


def test_switching_off_waits_until_the_axes_stand(rig: Rig, observer: Observer) -> None:
    """# SAFETY: Ohne Strom bliebe eine schnelle Achse nicht stehen, sie verlöre Schritte."""
    _drive(rig, "arc")

    rig.accept("machine.disable")

    assert rig.activity == "off"
    samples = observer.samples()
    off = next(i for i, sample in enumerate(samples) if sample.pins[AXES_ON] == 0.0)
    assert not samples[off].moved_since(samples[off - 5]), samples[off - 5 : off + 1]
    assert not samples[-1].moved_since(samples[off])


def test_nobody_waits_longer_only_because_the_machine_is_heavy(
    shared: tuple[Rig, Path], rig: Rig, observer: Observer
) -> None:
    """# SAFETY: Wirkt der Abbruch nicht, wird die Maschine nicht langsamer. Das genügt."""
    _drive(rig, "line")
    shared[1].write_text("abort", encoding="utf-8")

    event = time.monotonic()
    rig.accept("program.stop")
    stop = observer.stop_after(event)

    assert stop.seconds < 0.7, stop
    assert rig.activity == "off"


def test_the_end_of_the_service_brakes_to_the_end_too(rig: Rig, observer: Observer) -> None:
    """# SAFETY: Nach drei Sekunden endete LinuxCNC, auch mitten im Bremsen und ohne Rampe.

    Steht am Ende der Datei, denn danach gibt es diese Steuerung nicht mehr.
    """
    _drive(rig, "arc", 4.0)

    event = time.monotonic()
    rig.runtime.stop()
    stop = observer.stop_after(event)

    assert stop.seconds > 3.2, stop
    assert not stop.unloaded
    just_before = [s for s in observer.samples() if s.time > event + stop.seconds - 0.1]
    assert abs(just_before[0].x - stop.last.x) < 0.3
