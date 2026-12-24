"""Nach jedem Abbruch fährt das nächste Programm wie geprüft, gemessen am HAL (ADR-0025, B-81).

LinuxCNC liest weit voraus. Nach einem Abbruch rechnete es mit einem anderen Nullpunktsystem oder
einer anderen Werkzeuglänge weiter, als der Status nannte.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from core.simulator import linuxcnc_available
from tests.hal.observer import POSITIONS, Observer
from tests.hal.rig import ESTOP_CHAIN, MACHINE_PROCESS, Rig
from tests.hal.workplace import Workplace

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

PROBE = "G61\nF3000\nG0 X20 Y20 Z-30\nG1 X30 Y25\nM2\n"
# Genug Zeilen, dass LinuxCNC nicht schon am Ende angekommen ist.
_REST = "".join(f"G1 X{place % 7}\n" for place in range(2000)) + "M2\n"


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Workplace]:
    directory = tmp_path_factory.mktemp("rig")
    with Rig(repository_root, directory, ESTOP_CHAIN) as rig, Workplace(rig) as workplace:
        yield workplace


@pytest.fixture
def workplace(shared: Workplace) -> Workplace:
    shared.tidy_up()
    shared.rig.move("G10 L2 P2 X100 Y50 Z-10 R0")
    return shared


@pytest.fixture
def observer(workplace: Workplace, tmp_path: Path) -> Iterator[Observer]:
    with Observer(tmp_path / "samples.jsonl") as observer:
        yield observer


def _stop(workplace: Workplace) -> None:
    workplace.accept("program.stop")


def _estop(workplace: Workplace) -> None:
    _set_estop_chain(closed=False)
    workplace.rig.until("estop")
    _set_estop_chain(closed=True)
    workplace.rig.make_ready()


def _release_chain(workplace: Workplace) -> None:
    """Halte den Maschinenprozess an, bis die Freigabekette auslöst."""
    pid = workplace.rig.pid(MACHINE_PROCESS)
    os.kill(pid, signal.SIGSTOP)
    time.sleep(0.42)
    os.kill(pid, signal.SIGCONT)
    workplace.rig.wait(lambda: workplace.rig.activity in {"off", "estop"}, "aus")
    workplace.rig.make_ready()


@pytest.mark.parametrize(
    ("read_ahead", "abort"),
    [
        ("G55", _stop),
        ("G55", _estop),
        ("G55", _release_chain),
        ("G43.1 Z-20", _estop),
        ("G10 L2 P1 X40", _estop),
        ("G92 X0", _release_chain),
    ],
)
def test_what_was_only_read_ahead_never_counts_unseen(
    workplace: Workplace, observer: Observer, read_ahead: str, abort: Callable[[Workplace], None]
) -> None:
    """# SAFETY: Die Prüfung nannte G54, die Achsen fuhren mit G55."""
    _run_into(workplace, f"G1 X100 F1500\n{read_ahead}\nG1 X0\n{_REST}")

    abort(workplace)

    assert workplace.rig.machine["active_wcs"] == "g54"
    _runs_as_checked(workplace, observer)


@pytest.mark.parametrize(
    ("beginning", "activity"),
    [("M0", "program_paused"), ("T1 M6", "tool_change"), ("M3 S1000\nG4 P5", "program")],
)
def test_a_stop_before_the_first_move_keeps_the_selected_system(
    workplace: Workplace, observer: Observer, beginning: str, activity: str
) -> None:
    """# SAFETY: LinuxCNC fiel auf den Stand des vorigen Laufs zurück, hier auf G54."""
    workplace.accept("tool.table.update", tools=[_tool()])
    workplace.run_to_the_end("G0 X10\nM2\n")
    workplace.accept("wcs.set_active", wcs="g55")
    _run_into(workplace, f"{beginning}\nG0 X20\nM2\n", activity)

    _stop(workplace)

    assert workplace.rig.machine["active_wcs"] == "g55"
    _runs_as_checked(workplace, observer)


def test_a_typed_line_after_a_stop_goes_where_the_display_says(workplace: Workplace) -> None:
    """Die Achse fuhr um die ganze Werkzeuglänge tiefer, als die Anzeige versprach."""
    workplace.rig.move("G43.1 Z40")
    _run_into(workplace, f"G1 X100 F1500\nG49\nG1 X0\n{_REST}")
    _stop(workplace)

    workplace.rig.move("G0 Z-60")

    position = workplace.rig.machine["position"]
    assert position["work"]["z"] == pytest.approx(-60.0, abs=0.01)  # type: ignore[index]
    assert position["machine"]["z"] == pytest.approx(-20.0, abs=0.01)  # type: ignore[index]


def test_after_a_stop_nothing_moves(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: Auch nicht, was die Fräserradiuskorrektur noch zurückhielt."""
    workplace.accept("tool.table.update", tools=[_tool()])
    workplace.rig.move("M61 Q1")
    _run_into(
        workplace, "G41 D1\nG1 X100 F1500\n" + "G1 Y60\nG1 X20\nG1 Y20\nG1 X90\n" * 9 + "G40\nM2\n"
    )
    _stop(workplace)
    stopped_at = time.monotonic()

    time.sleep(1.0)
    workplace.rig.move("G4 P0")

    for pin in POSITIONS:
        places = [sample.pins[pin] for sample in observer.samples() if sample.time >= stopped_at]
        assert max(places) - min(places) < 1e-6


def _run_into(workplace: Workplace, text: str, activity: str = "program") -> None:
    workplace.load(text, "first.ngc")
    check = workplace.check()
    response = workplace.start(check, *(finding["code"] for finding in check["findings"]))
    assert response["status"] == "accepted", response
    workplace.rig.until(activity)
    time.sleep(1.0)


def _runs_as_checked(workplace: Workplace, observer: Observer) -> None:
    """Prüfe und fahre ein kurzes Programm. Es bleibt genau in den Grenzen der Prüfung."""
    workplace.load(PROBE)
    check = workplace.check()
    begin = time.monotonic()
    response = workplace.start(check, *(finding["code"] for finding in check["findings"]))
    assert response["status"] == "accepted", response
    assert workplace.finish() == "finished"
    time.sleep(0.05)
    for name, pin in zip("xyz", POSITIONS, strict=True):
        places = [sample.pins[pin] for sample in observer.samples() if sample.time >= begin]
        extent = check["axes"][name]
        assert min(places) == pytest.approx(extent["min_mm"], abs=0.05), name
        assert max(places) == pytest.approx(extent["max_mm"], abs=0.05), name


def _set_estop_chain(*, closed: bool) -> None:
    subprocess.run(["halcmd", "sets", "estop-chain", str(int(closed))], check=True)
    time.sleep(0.2)


def _tool() -> dict[str, object]:
    return {
        "tool": 1,
        "pocket": 1,
        "type": "end_mill",
        "length_mm": 0.0,
        "diameter_mm": 4.0,
        "comment": "",
    }
