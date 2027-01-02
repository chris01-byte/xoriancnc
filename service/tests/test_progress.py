"""Fortschritt und Restzeit am echten LinuxCNC (B-62)."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from core.simulator import linuxcnc_available
from tests.hal.rig import Rig
from tests.hal.workplace import Workplace

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

LOOP_OF_TWELVE = "F750\no100 repeat [12]\nG1 X15\nG1 X5\no100 endrepeat\nM2\n"
ONE_LINE = "G91\nF300\no100 repeat [12]\nG1 X5\no100 endrepeat\nG90\nG0 X5\nM2\n"
MIXED = """G0 X20 Y20
o200 repeat [3]
G1 X60 F2000
G2 X60 Y60 I0 J20
G1 X20
G4 P0.7
G0 Y20
o200 endrepeat
G98 G81 X30 Y30 Z-20 R-6 F400
X50 Y30
G80
M2
"""


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Workplace]:
    with Rig(repository_root, tmp_path_factory.mktemp("rig")) as rig, Workplace(rig) as workplace:
        yield workplace


@pytest.fixture
def workplace(shared: Workplace) -> Workplace:
    shared.tidy_up()
    return shared


@pytest.mark.parametrize(
    "text", [LOOP_OF_TWELVE, ONE_LINE, MIXED], ids=["loop of twelve", "one line", "mixed"]
)
def test_progress_rises_steadily_and_the_duration_fits(workplace: Workplace, text: str) -> None:
    """Früher sprang er in jedem Durchlauf zurück, und die Restzeit stimmte nie."""
    workplace.load(text)
    check = workplace.check()
    assert workplace.start(check)["status"] == "accepted"

    seen = workplace.watch(lambda program: program["state"] != "active", 60.0)

    end = seen[-1][0]
    assert seen[-1][1]["progress"] == 1.0
    assert check["estimated_seconds"] == pytest.approx(end, rel=0.2)
    running = [(moment, program) for moment, program in seen if program["state"] == "active"]
    values = [program["progress"] for _, program in running]
    assert all(before <= after for before, after in pairwise(values))
    # Stetig heißt: nie ein Sprung, und immer nahe an dem Teil der Zeit, der vergangen ist.
    assert max(after - before for before, after in pairwise(values)) < 0.1
    for moment, program in running:
        assert abs(program["progress"] - moment / end) < 0.15, (moment, end, program)


def test_the_remaining_time_follows_the_override(workplace: Workplace) -> None:
    """Höchstens 20 % daneben, dazu die Rundung auf fünf Sekunden."""
    workplace.load(LOOP_OF_TWELVE.replace("X15", "X20"))
    check = workplace.check()
    assert workplace.start(check)["status"] == "accepted"
    before = workplace.watch(lambda program: program["progress"] >= 0.5, 60.0)

    workplace.accept("override.set", target="feed", value=200.0)
    after = workplace.watch(lambda program: program["state"] != "active", 60.0)

    end = after[-1][0]
    for moment, program in after:
        # Der neue Wert braucht einen Augenblick bis in den Status.
        if moment > 0.2 and program["state"] == "active":
            _is_close(program, end - moment, end)
    # Davor rechnete die Anzeige mit halber Geschwindigkeit, also mit der doppelten Zeit.
    shown = before[-1][1]["remaining_seconds"]
    assert shown == pytest.approx(2.0 * end, abs=0.4 * end + 2.5)


def _is_close(program: dict[str, Any], really: float, whole: float) -> None:
    shown = program["remaining_seconds"]
    assert shown is not None
    # Unter fünf Sekunden zeigt der Status immer fünf.
    assert abs(shown - max(really, 5.0)) <= 0.2 * whole + 2.5, (shown, really)
