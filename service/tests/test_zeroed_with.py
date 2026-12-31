"""Womit Z genullt ist, und ob dieses Werkzeug für LinuxCNC noch so lang ist (ADR-0030)."""

from __future__ import annotations

import json
from dataclasses import asdict

import pytest

from core.tool_data import ToolData
from core.zero_points import ZeroPoints
from core.zeroed_with import MOST, ZeroedWith, accept, shortened, with_new

_G54 = ZeroedWith(1, -86.25, 2, 36.25)
_G55 = ZeroedWith(2, -50.0, 5, 40.0)
_ZERO = ZeroPoints({5223: -86.25, 5243: -50.0})


def _tools(**lengths: float) -> dict[int, ToolData]:
    return {int(name[1:]): ToolData(int(name[1:]), mm, 6.0) for name, mm in lengths.items()}


@pytest.mark.parametrize(
    ("length_mm", "expected"),
    [(36.25, []), (35.8, []), (35.7, [35.7]), (30.0, [30.0]), (-3.0, [-3.0]), (50.0, [])],
)
def test_only_a_tool_that_became_shorter_goes_too_deep(
    length_mm: float, expected: list[float]
) -> None:
    """# SAFETY: Mit 30 statt 36,25 mm fuhr das nächste Programm 6,25 mm zu tief (B-311). Wer einen
    abgenutzten Fräser nachstellt, will genau das, und länger heißt in der Luft."""
    found = shortened([_G54], _ZERO, _tools(t2=length_mm), [1])
    assert [one.length_mm for one in found] == expected
    assert [one.deeper_mm for one in found] == [pytest.approx(36.25 - mm) for mm in expected]


def test_it_is_about_the_zero_points_the_program_uses() -> None:
    known, tools = [_G54, _G55], _tools(t2=30.0, t5=10.0)
    for systems in ([1], [2], [2, 1], [3], []):
        found = shortened(known, _ZERO, tools, systems)
        assert [one.zeroed.system for one in found] == [n for n in systems if n != 3]
    # Steht es nicht mehr in der Tabelle, sperrt schon das den Start, oder niemand benutzt es.
    assert shortened(known, _ZERO, _tools(t5=40.0), [1, 2]) == ()


def test_it_counts_while_the_zero_point_does() -> None:
    """Wer danach mit etwas anderem nullt oder eine Zahl eingibt, meint nicht mehr dieses
    Werkzeug. Nimmt er das zurück, gilt wieder die Notiz von davor."""
    tools = _tools(t2=30.0, t5=40.0)
    known = with_new((_G54,), ZeroedWith(1, -91.0, 5, 40.0))
    assert shortened(known, ZeroPoints({5223: -91.0}), tools, [1]) == ()
    assert shortened(known, ZeroPoints({5223: -91.5}), tools, [1]) == ()
    (again,) = shortened(known, _ZERO, tools, [1])
    assert again.zeroed == _G54
    # Auf der Platte stehen sechs Stellen.
    assert shortened(known, ZeroPoints({5223: -86.2500004}), tools, [1]) == (again,)


def test_the_last_word_counts_at_the_same_height() -> None:
    other = ZeroedWith(1, -86.25, 5, 40.0)
    assert with_new((_G54, _G55), other) == (other, _G55)
    known: tuple[ZeroedWith, ...] = ()
    for number in range(MOST + 5):
        known = with_new(known, ZeroedWith(1, -float(number), 2, 36.25))
    assert len(known) == MOST
    assert known[0].origin_mm == -float(MOST + 4)


def test_what_somebody_has_confirmed_is_the_length_from_now_on() -> None:
    """Unter derselben Nummer steckt ein anderer Fräser. Wird es noch kürzer, fragt es wieder."""
    known, tools = (_G54, _G55), _tools(t2=30.0, t5=10.0)
    confirmed = accept(known, shortened(known, _ZERO, tools, [1]))
    assert confirmed == (ZeroedWith(1, -86.25, 2, 30.0), _G55)
    assert shortened(confirmed, _ZERO, tools, [1]) == ()
    assert shortened(confirmed, _ZERO, _tools(t2=20.0), [1]) != ()


def test_it_outlives_the_service() -> None:
    document = json.loads(json.dumps(asdict(_G54)))
    assert ZeroedWith.from_document(document) == _G54
