"""Verlauf der Nullpunkte und Nullen im genannten System, am echten LinuxCNC (ADR-0030)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from core.simulator import linuxcnc_available
from core.zero_points import ZeroPoints, numbers_of, origin_number
from tests.hal.rig import Rig
from tests.hal.workplace import Workplace, codes

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

DRILL = "G21 G90\nG53 G0 Z0\nG0 X10 Y30\nG0 Z5\nG1 Z-2 F1200\nG0 Z20\nM2\n"
IN_LAYERS = (
    "G21 G90\nG0 Z20\no1 repeat [3]\nG91\nG10 L2 P1 Z[#5223 - 1]\nG90\nG0 X5\nG0 X0\no1 endrepeat\n"
    "M2\n"
)
"""Setzt den Nullpunkt in Z dreimal um 1 mm tiefer."""


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Workplace]:
    with Rig(repository_root, tmp_path_factory.mktemp("rig")) as rig, Workplace(rig) as workplace:
        yield workplace


@pytest.fixture
def workplace(shared: Workplace) -> Workplace:
    """Die Nullpunkte G54 und G55 liegen frei im Raum, und der Bediener kennt sie."""
    shared.tidy_up()
    for line in ("G10 L2 P1 X100 Y100 Z-25 R0", "G10 L2 P2 X200 Y100 Z-25 R0", "G53 G0 X100 Y100"):
        shared.type(line)
    shared.forget()
    return shared


def _zero(workplace: Workplace) -> ZeroPoints:
    return workplace.rig.runtime.basis().zero


def _changes(workplace: Workplace) -> list[dict[str, Any]]:
    history = workplace.accept("wcs.history.get")["data"]
    assert history["problem"] is None
    changes = history["changes"]
    assert isinstance(changes, list)
    return changes


def _take_back_the_last(workplace: Workplace) -> dict[str, Any]:
    change = _changes(workplace)[0]
    workplace.accept("wcs.take_back", change=change["id"])
    return change


def _same(one: ZeroPoints, other: ZeroPoints) -> bool:
    """Bis auf die Rundung in der Datei von LinuxCNC."""
    return all(abs(one[number] - other[number]) < 2e-6 for number in one.values)


@pytest.mark.parametrize(
    ("line", "place"),
    [
        ("G10 L2 P1 X1.234567 Y-0.0000004 Z-3.5 R12.5", "g54"),
        ("G10 L2 P2 X1 R-30", "g55"),
        ("G55 G10 L20 P0 X7 Y8", "g55"),
        ("G28.1", "g28"),
        ("G30.1", "g30"),
        ("G20 G10 L2 P9 X1", "g59.3"),
    ],
)
def test_what_a_typed_line_has_set_goes_back_exactly(
    workplace: Workplace, line: str, place: str
) -> None:
    before = _zero(workplace)
    workplace.type(line)
    system = _zero(workplace).system
    change = _take_back_the_last(workplace)
    assert (change["place"], change["cause"]) == (place, {"kind": "mdi", "detail": line})
    # Welches System gilt, war nicht Teil der Änderung.
    assert _same(_zero(workplace).with_system(1), before) and _zero(workplace).system == system
    assert _changes(workplace)[0]["cause"]["kind"] == "taken_back"
    # In Zoll rechnet er danach weiter, wenn er es davor tat.
    units = "G20" if line.startswith("G20") else "G21"
    assert units in workplace.rig.machine["active_gcodes"]  # type: ignore[operator]


def test_a_program_that_has_moved_a_zero_point_costs_nothing(workplace: Workplace) -> None:
    """Nach dem Zurücknehmen liegt alles, wo er es kennt. Niemand fragt, und es bohrt dort."""
    before = _zero(workplace)
    assert workplace.run_to_the_end(IN_LAYERS) == "finished"
    assert _zero(workplace)[origin_number(1, 2)] == pytest.approx(-28.0)
    workplace.load(DRILL)
    assert codes(workplace.check()) == ["origin_changed"]
    change = _take_back_the_last(workplace)
    assert change["cause"] == {"kind": "program", "detail": "part.ngc"}
    assert (change["before"]["z"], change["after"]["z"]) == (-25.0, -28.0)
    assert _same(_zero(workplace), before)
    check = workplace.check()
    assert codes(check) == []
    assert check["origin"]["changed_by"] == {"kind": "taken_back", "detail": None}
    assert workplace.start(check)["status"] == "accepted"
    assert workplace.finish() == "finished"


def test_an_accident_is_taken_back_and_confirmed_once(workplace: Workplace) -> None:
    """# SAFETY: Er hatte X schon genullt und drückt aus Versehen noch einmal. Danach fährt das
    Programm wieder an die alte Stelle, aber nicht, ohne dass er sie gesehen hat."""
    before = _zero(workplace)
    workplace.type("G53 G0 X150")
    workplace.accept("wcs.zero_axis", axis="x")
    assert _zero(workplace)[origin_number(1, 0)] == pytest.approx(150.0)
    _take_back_the_last(workplace)
    assert _same(_zero(workplace), before)
    workplace.load(DRILL)
    (finding,) = workplace.check()["findings"]
    assert finding["code"] == "origin_changed" and "X um -50 mm" in finding["message"]
    assert workplace.start(workplace.check(), "origin_changed")["status"] == "accepted"
    assert workplace.finish() == "finished"
    assert codes(workplace.check()) == []


@pytest.mark.parametrize("units", ["G20", "G21"])
def test_he_zeroes_in_the_system_he_names(workplace: Workplace, units: str) -> None:
    """# SAFETY: Nach jedem Programm gilt G54, und er meint das Teil in G55 (B-176)."""
    before = _zero(workplace)
    workplace.type(units)
    workplace.type("G53 G0 X150" if units == "G21" else "G21 G53 G0 X150")
    workplace.type(units)
    workplace.accept("wcs.zero_axis", axis="x", wcs="g55", position_mm=-3.0)
    now = _zero(workplace)
    assert now.system == 2
    assert now[origin_number(2, 0)] == pytest.approx(153.0)
    assert [now[number] for number in numbers_of(1)] == [before[n] for n in numbers_of(1)]
    position = workplace.rig.machine["position"]
    assert position["work"]["x"] == pytest.approx(-3.0)  # type: ignore[index]
    assert units in workplace.rig.machine["active_gcodes"]  # type: ignore[operator]


def test_the_status_names_what_is_in_use(workplace: Workplace) -> None:
    systems = workplace.service.snapshot()["origins"]["systems"]  # type: ignore[index]
    assert [system["wcs"] for system in systems][:2] == ["g54", "g55"]
    workplace.run_to_the_end(DRILL.replace("G90", "G90 G55"))
    systems = workplace.service.snapshot()["origins"]["systems"]  # type: ignore[index]
    assert systems[1]["program"] == "part.ngc"
