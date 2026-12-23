"""Tests für die verlustfreie Übersetzung von LinuxCNC-Statuswerten."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from core.errors import SimulatorRuntimeError
from core.simulator import _LoadedProgram, _status_snapshot


def test_maps_rotated_work_position_and_modal_codes() -> None:
    """DRO-Transformation sowie G- und M-Code-Kodierung folgen LinuxCNC."""
    stat = _stat(
        actual_position=(10.0, 20.0, 5.0),
        tool_offset=(1.0, 2.0, 0.0),
        g5x_offset=(3.0, 4.0, 0.0),
        g92_offset=(1.0, 1.0, 0.0),
        rotation_xy=90.0,
        gcodes=(999, 0, 10, 382, 540, -1),
        mcodes=(999, 3, 5, -1),
    )

    status = _status_snapshot(_interface(), stat)

    position = status["position"]
    assert position["machine"] == {"x": 10.0, "y": 20.0, "z": 5.0}
    assert position["work"] == pytest.approx({"x": 13.0, "y": -7.0, "z": 5.0})
    assert position["dtg"] == {"x": 0.0, "y": 0.0, "z": 0.0}
    assert status["active_gcodes"] == ["G0", "G1", "G38.2", "G54"]
    assert status["active_mcodes"] == ["M3", "M5"]
    assert status["busy"] is False


def test_rejects_wcs_values_missing_from_the_api_contract() -> None:
    """G59.1 bis G59.3 dürfen nicht fälschlich als G54 gesendet werden."""
    with pytest.raises(SimulatorRuntimeError, match="cannot be represented"):
        _status_snapshot(_interface(), _stat(g5x_index=7))


def test_maps_program_progress_single_block_and_preview_revision() -> None:
    """Status enthält die service-eigenen Programmdaten ohne eine Zeile 0 zu erfinden."""
    status = _status_snapshot(
        _interface(),
        _stat(interp_state=6, motion_line=3),
        loaded_program=_LoadedProgram("nut.ngc", Path("/programs/nut.ngc"), total_lines=8),
        single_block=True,
        preview_revision=4,
    )

    assert status["program"] == {
        "state": "running",
        "name": "nut.ngc",
        "line": 3,
        "total_lines": 8,
        "progress": 0.375,
        "single_block": True,
    }
    assert status["preview_revision"] == 4


def test_maps_waiting_program_to_paused() -> None:
    """Ein LinuxCNC-Wartezustand bleibt für die UI ein angehaltener Programmlauf."""
    status = _status_snapshot(
        _interface(),
        _stat(file="/programs/nut.ngc", interp_state=7, motion_line=0),
    )

    assert status["program"] == {
        "state": "paused",
        "name": "nut.ngc",
        "line": None,
        "total_lines": None,
        "progress": None,
        "single_block": False,
    }


def test_maps_a_waiting_m6_to_tool_change_and_reports_effective_correction() -> None:
    """Ein vorbereiteter Werkzeugwechsel bleibt sichtbar und G43 liefert seine wirksame Länge."""
    status = _status_snapshot(
        _interface(),
        _stat(
            file="/programs/two-tools.ngc",
            interp_state=7,
            tool_prepped=2,
            tool_in_spindle=1,
            tool_offset=(0.0, 0.0, 20.0),
        ),
    )

    assert status["program"]["state"] == "tool_change"
    assert status["tool"] == {
        "number": 1,
        "length_offset_active": True,
        "length_offset_mm": 20.0,
    }


def test_maps_mdi_m6_to_tool_change_without_an_open_program() -> None:
    """Auch eine einzelne MDI-Zeile Tn M6 erhält den quittierbaren Wartezustand."""
    status = _status_snapshot(_interface(), _stat(interp_state=7, tool_prepped=3, file=None))

    assert status["program"]["state"] == "tool_change"
    assert status["program"]["name"] is None


@pytest.mark.parametrize(
    ("task_state", "expected"), [(1, "estop"), (2, "on"), (3, "off"), (0, "off")]
)
def test_never_shows_an_active_estop_as_switched_off(task_state: int, expected: str) -> None:
    """# SAFETY: Not-Aus, ein und aus bleiben für den Bediener unterscheidbar."""
    status = _status_snapshot(_interface(), _stat(task_state=task_state))

    assert status["machine_state"] == expected


@pytest.mark.parametrize(
    ("interp_state", "expected"), [(5, True), (6, True), (7, True), (1, False)]
)
def test_is_busy_while_the_interpreter_works(interp_state: int, expected: bool) -> None:
    """Pause, Einlesen und Warten sind kein Leerlauf."""
    status = _status_snapshot(_interface(), _stat(interp_state=interp_state))

    assert status["busy"] is expected


def _interface() -> SimpleNamespace:
    return SimpleNamespace(
        STATE_ESTOP=1,
        STATE_ON=2,
        MODE_AUTO=3,
        MODE_MDI=4,
        INTERP_PAUSED=5,
        INTERP_READING=6,
        INTERP_WAITING=7,
    )


def _stat(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "actual_position": (0.0, 0.0, 0.0),
        "position": (0.0, 0.0, 0.0),
        "g5x_offset": (0.0, 0.0, 0.0),
        "g92_offset": (0.0, 0.0, 0.0),
        "tool_offset": (0.0, 0.0, 0.0),
        "rotation_xy": 0.0,
        "dtg": (0.0, 0.0, 0.0),
        "spindle": (),
        "file": None,
        "task_state": 0,
        "task_mode": 0,
        "homed": (False, False, False),
        "g5x_index": 1,
        "tool_in_spindle": 0,
        "feedrate": 1.0,
        "rapidrate": 1.0,
        "single_block": False,
        "gcodes": (),
        "mcodes": (),
        "settings": (0.0, 0.0),
    }
    values.update(overrides)
    return SimpleNamespace(**values)
