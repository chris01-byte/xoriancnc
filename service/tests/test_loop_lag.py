"""Kommandos, die während eines Hängers des Service ankamen."""

from __future__ import annotations

import pytest

from api.loop_lag import LoopLag


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


def test_normally_a_command_has_just_arrived(clock: _Clock) -> None:
    lag = LoopLag(clock)
    for _ in range(5):
        clock.now += 0.1
        lag.running()
    clock.now += 0.05

    assert lag.arrived_at() == clock.now


def test_the_time_before_the_start_is_no_stall(clock: _Clock) -> None:
    lag = LoopLag(clock)
    clock.now += 5.0
    lag.restart()
    clock.now += 0.01

    assert lag.arrived_at() == clock.now


@pytest.mark.parametrize("who_comes_first", ["command", "loop"])
def test_after_a_stall_a_command_may_be_as_old_as_the_stall(
    clock: _Clock, who_comes_first: str
) -> None:
    """Gleich, ob die Schleife zuerst das Kommando liest oder ihre eigene Arbeit nachholt."""
    lag = LoopLag(clock)
    clock.now += 2.0
    if who_comes_first == "loop":
        lag.running()
        clock.now += 0.01

    assert lag.arrived_at() == 100.0

    clock.now += 0.05
    assert lag.arrived_at() == 100.0
    clock.now += 0.1
    assert lag.arrived_at() == clock.now
