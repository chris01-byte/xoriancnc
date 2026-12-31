"""Werkzeuge am echten LinuxCNC: Tabelle, Länge und was in der Spindel steckt (ADR-0030)."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from core.simulator import linuxcnc_available
from tests.hal.rig import Rig
from tests.hal.workplace import Workplace, codes

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]


def _tool(number: int, length_mm: float) -> dict[str, object]:
    return {
        "tool": number,
        "pocket": number,
        "type": "end_mill",
        "length_mm": length_mm,
        "diameter_mm": 6.0,
        "comment": "",
    }


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Workplace]:
    with Rig(repository_root, tmp_path_factory.mktemp("rig")) as rig, Workplace(rig) as workplace:
        yield workplace


@pytest.fixture
def workplace(shared: Workplace) -> Workplace:
    shared.tidy_up()
    shared.accept("tool.table.update", tools=[_tool(1, 20.0), _tool(2, 35.0)])
    shared.accept("tool.set_in_spindle", tool=0)
    return shared


def _in_spindle(workplace: Workplace) -> Mapping[str, Any]:
    tool = workplace.service.snapshot()["tool"]
    assert isinstance(tool, dict)
    return tool


def test_a_hundred_new_tables_arrive_right_after_a_mistake(workplace: Workplace) -> None:
    """Direkt nach einer abgelehnten MDI-Zeile galt in einem von acht Fällen noch die alte Länge,
    und die Antwort hieß „angenommen“ (B-63)."""
    for number in range(100):
        length = 40.0 + number / 8
        assert workplace.request("mdi.execute", line="G1 X9999 F100")["status"] == "rejected"
        answer = workplace.request("tool.table.update", tools=[_tool(1, length), _tool(2, 35.0)])
        in_force = {tool.number: tool.length_mm for tool in workplace.rig.runtime.tools.tools}
        assert answer["status"] == "accepted" and in_force[1] == pytest.approx(length)
        assert answer["data"]["deviations"] == []


@pytest.mark.parametrize("length", [1e-15, 1e-07, 0.0001, 123.456789, 999.999999])
def test_every_length_arrives(workplace: Workplace, length: float) -> None:
    """„1e-07“ läse LinuxCNC im G-Code als zwei Wörter (B-57)."""
    answer = workplace.request("tool.table.update", tools=[_tool(1, length), _tool(2, 35.0)])
    assert answer["status"] == "accepted"
    workplace.accept("tool.set_in_spindle", tool=1)
    assert _in_spindle(workplace)["length_offset_mm"] == pytest.approx(length, abs=1e-6)


def test_a_tool_is_named_with_its_length(workplace: Workplace) -> None:
    """# SAFETY: „M61 Q2“ allein ließ die Länge des vorigen Werkzeugs gelten."""
    for number, length in ((1, 20.0), (2, 35.0), (0, 0.0)):
        workplace.accept("tool.set_in_spindle", tool=number)
        tool = _in_spindle(workplace)
        assert (tool["number"], tool["confirmed"]) == (number, True)
        assert tool["length_offset_mm"] == pytest.approx(length)
    workplace.type("G53 G0 Z-30")
    work = workplace.rig.machine["position"]["work"]["z"]  # type: ignore[index]
    workplace.accept("tool.set_in_spindle", tool=2)
    after = workplace.rig.machine["position"]["work"]["z"]  # type: ignore[index]
    assert after == pytest.approx(work - 35.0), "die Spitze ist um seine Länge tiefer"


def test_what_a_program_measures_is_shown_and_survives(workplace: Workplace) -> None:
    """# SAFETY: Nach „G10 L1“ gilt die neue Länge. Die Tabelle zeigte weiter die alte, und nach dem
    nächsten Neustart war sie ohne ein Wort wieder da."""
    text = "G21 G90\nG10 L1 P2 Z41.25\nG0 X1\nM2\n"
    assert workplace.run_to_the_end(text, "tool_table_changed") == "finished"
    table = workplace.accept("tool.table.get")["data"]
    assert [(tool["tool"], tool["length_mm"]) for tool in table["deviations"]] == [(2, 41.25)]
    workplace.service.drain_events()
    # Genau so beginnt der nächste Lauf.
    notes = workplace.rig.runtime.notes.now
    assert [tool.length_mm for tool in notes.tool_deviations] == [41.25]
    content = workplace.rig.tool_table.snapshot().as_linuxcnc_file(notes.tool_deviations)
    assert "T2 P2 Z41.250000 D6.000000" in content
    # Gespeichert, sind beide wieder gleich.
    answer = workplace.accept("tool.table.update", tools=[_tool(1, 20.0), _tool(2, 41.25)])
    assert answer["data"]["deviations"] == []


def test_lengths_measured_against_the_height_fit_together(workplace: Workplace) -> None:
    """# SAFETY: Gleich welches Nullpunktsystem, welche Verschiebung und welche Länge gerade gelten.
    Beide Werkzeuge berühren denselben Punkt bei Z -60 (B-41, B-118)."""
    workplace.type("G53 G0 Z-60")
    workplace.accept("tool.length_reference.set", tool=0)
    for line in ("G59.3", "G10 L2 P9 Z-17", "G52 Z3", "G43.1 Z8"):
        workplace.type(line)
    lengths = []
    for height in (-39.5, -18.25):
        workplace.type(f"G53 G0 Z{height}")
        lengths.append(workplace.accept("tool.length_from_position")["data"]["length_mm"])
    assert lengths == pytest.approx([20.5, 41.75], abs=1e-3)
    workplace.type("G92.1")
    workplace.type("G49")
    refused = workplace.request("tool.length_reference.set", tool=2)
    assert refused["reason"] == "wrong_tool"


def test_the_table_wins_over_a_length_z_was_zeroed_with(workplace: Workplace) -> None:
    """# SAFETY: Ein Programm misst T2 mit 36,25 mm, und Z ist damit genullt. „Maße der Tabelle“
    sind 35 mm, und das nächste Programm führe 1,25 mm zu tief (B-311)."""
    workplace.accept("tool.set_in_spindle", tool=2)
    workplace.rig.move("G10 L1 P2 Z36.25")
    workplace.rig.move("G43")
    workplace.rig.move("G53 G0 Z-20")
    workplace.accept("wcs.zero_axis", axis="z", wcs="g54")
    zero_mm = -20.0 - 36.25
    workplace.load("G90 G43 H2\nG0 Z5\nG0 X10\nG1 Z1 F600\nG0 Z5\nM2")
    assert "tool_length_changed" not in codes(workplace.check())
    workplace.accept("tool.table.update", tools=[_tool(1, 20.0), _tool(2, 35.0)])
    check = workplace.check()
    asked = codes(check)
    assert "tool_length_changed" in asked
    assert workplace.start(check)["reason"] == "confirmation_required"
    # So tief käme es: Der Tisch liegt für LinuxCNC noch dort, wo ihn 36,25 mm erreichten.
    assert check["axes"]["z"]["min_mm"] == pytest.approx(zero_mm + 1.0 + 35.0)
    # Bis jemand das Werkzeug nennt, gilt noch die alte Länge. Damit nullt niemand.
    refused = workplace.request("wcs.zero_axis", axis="z", wcs="g54")
    assert refused["reason"] == "not_executed" and "36,25 mm" in refused["message"]
    workplace.accept("tool.set_in_spindle", tool=2)
    workplace.accept("wcs.zero_axis", axis="z", wcs="g54")
    assert "tool_length_changed" not in codes(workplace.check())


def test_the_start_check_still_asks_about_a_forgotten_length(workplace: Workplace) -> None:
    workplace.accept("tool.set_in_spindle", tool=1)
    workplace.load("G21 G90\nG49\nG0 Z5\nG1 X10 F600\nM2\n")
    assert "tool_length_unused" in codes(workplace.check())
