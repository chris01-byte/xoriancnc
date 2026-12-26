"""Woher eine Null in Z kommt, als Rechnung geprüft. Mit G-Code prüft es ``test_preview``."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from core.preview.zero_height import ZeroHeight

_G54, _G55 = 1, 2


def _g92(excess_mm: float = 0.0, system: int = _G54) -> Callable[[ZeroHeight], None]:
    return lambda height: height.shift_to_here(system, excess_mm, 5)


def _l20(system: int = _G54, excess_mm: float = 0.0) -> Callable[[ZeroHeight], None]:
    return lambda height: height.origin_to_here(system, excess_mm, 5)


def _goes(system: int = _G54, excess_mm: float = 0.0) -> Callable[[ZeroHeight], None]:
    return lambda height: height.placed_from_zero(system, excess_mm)


_G52 = ZeroHeight.set_shift
_TOP = ZeroHeight.placed_in_the_machine


@pytest.mark.parametrize(
    ("steps", "in_g54", "in_g55"),
    [
        ([], (0, 1), (0, 1)),
        ([_g92()], (1, 0), (1, 0)),
        ([_l20()], (1, 0), (0, 1)),
        ([_l20(_G55)], (0, 1), (1, 0)),
        ([_g92(), _l20()], (1, 0), (1, 0)),
        ([_l20(), _g92()], (1, 0), (0, 1)),
        # Die Verschiebung ist weg, und es bleibt, was ``G10 L20`` wirklich geändert hat.
        ([_g92(), _G52], (0, 1), (0, 1)),
        ([_g92(), _l20(), _G52], (0, 1), (0, 1)),
        ([_l20(), _g92(), _G52], (1, 0), (0, 1)),
        ([_g92(), _G52, _l20()], (1, 0), (0, 1)),
        ([_g92(), ZeroHeight.suspend_shift], (0, 1), (0, 1)),
        ([_g92(), ZeroHeight.suspend_shift, ZeroHeight.restore_shift], (1, 0), (1, 0)),
        ([_g92(), _G52, ZeroHeight.restore_shift], (0, 1), (0, 1)),
        # Erst gefahren, dann genullt: Es zählt, wovon aus die Fahrt zählte.
        ([_goes(), _g92()], (0, 1), (0, 1)),
        ([_g92(), _goes(), _g92()], (1, 0), (1, 0)),
        ([_TOP, _g92()], (0, 0), (0, 0)),
        ([_g92(), _TOP, _l20()], (0, 0), (1, 0)),
        ([lambda height: height.set_origin(_G54)], (0, 0), (0, 1)),
        ([_g92(), lambda height: height.set_origin(_G54)], (1, -1), (1, 0)),
        ([lambda height: height.set_origin(None)], (1, 1), (1, 1)),
        ([_l20(_G55), _g92()], (1, 0), (2, -1)),
    ],
)
def test_where_a_zero_point_comes_from(
    steps: list[Callable[[ZeroHeight], None]], in_g54: tuple[int, int], in_g55: tuple[int, int]
) -> None:
    """Zuerst die Anteile der Stelle vom Start, dann die der Null, die jemand vorher gesetzt hat."""
    height = ZeroHeight()
    for step in steps:
        step(height)
    found = [height.zero(system) for system in (_G54, _G55)]
    assert [(zero.start, zero.earlier) for zero in found] == [in_g54, in_g55]


def test_the_zero_point_remembers_how_far_the_tool_stuck_out() -> None:
    """# SAFETY: Danach muss jedes Werkzeug genauso weit vorstehen, sonst kommt es zu tief."""
    height = ZeroHeight()
    height.shift_to_here(_G54, 50.0, 5)
    zero = height.zero(_G54)
    assert (zero.excess_mm, zero.tool) == (50.0, 5)
    # 9 mm höher und noch einmal genullt, ändert sich daran nichts.
    height.placed_from_zero(_G54, 50.0)
    height.origin_to_here(_G54, 50.0, 5)
    assert height.zero(_G54).excess_mm == 50.0
    # Mit G43 dazwischen rechnet LinuxCNC anders, und die Spitze steht noch da.
    height.placed_from_zero(_G54, 50.0)
    height.shift_to_here(_G54, 0.0, 5)
    assert height.zero(_G54).excess_mm == 0.0


def test_a_longer_tool_at_the_same_height_stands_lower() -> None:
    """T7 ist 20 mm länger. Nullt das Programm mit ihm, ohne Z zu bewegen, zählt seine Spitze."""
    changed, returned = ZeroHeight(), ZeroHeight()
    changed.tool_changed(20.0)
    returned.placed_in_the_machine()
    returned.back_at_start(20.0)
    for height in (changed, returned):
        assert height.stands_as_at_start
        height.shift_to_here(_G54, 70.0, 7)
        zero = height.zero(_G54)
        assert (zero.start, zero.excess_mm, zero.tool) == (1, 50.0, 7)
