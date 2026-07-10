"""Tests für die verlustfreie Übersetzung von LinuxCNC-Statuswerten."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.simulator import SimulatorRuntimeError, _status_snapshot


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


def _interface() -> SimpleNamespace:
    return SimpleNamespace(
        STATE_ESTOP=1,
        STATE_ON=2,
        MODE_AUTO=3,
        MODE_MDI=4,
        INTERP_PAUSED=5,
        INTERP_READING=6,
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
