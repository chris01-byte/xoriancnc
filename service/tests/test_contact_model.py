"""Eine Hand, die am Teil drückt, ohne nachzudenken, und ein Richter, der nur die Achsen sieht.

Die Sperre beim Joggen mit Taster (``core/machine/contact_watch.py``) war zweimal falsch, obwohl
jeder einzelne Test bestand (B-364, B-376): nach einer getippten Zeile, nach einem Umkehren im
Bremsen, nach einem prellenden Kontakt. Der Richter fragt deshalb nicht, was gesperrt ist. Er misst,
wohin die Achsen beim Berühren wirklich fuhren und wie weit sie danach noch dorthin kamen.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any, Final, cast

import pytest

from core.state_machine import AXES
from tests.test_probing import DEEP, ProbeBench, _jog, _machine, _part

_BESIDE: Final = ((90.0, 130.0), (230.0, 130.0), (160.0, 70.0), (135.0, 130.0), (190.0, 130.0))
"""Links, rechts und vor der Platte, in ihrer Tasche und in ihrer Bohrung."""
_BRAKES_WITHIN_MM: Final = 2.5
"""Z bremst mit 200 mm/s² und kommt aus 1860 mm/min 2,4 mm weit, und schneller joggt der Taster
nicht."""
_RELEASED_AFTER_SECONDS: Final = 0.05


class _Judge:
    """Sieht die Achsen in jeder Tausendstelsekunde."""

    def __init__(self, bench: ProbeBench, chance: random.Random) -> None:
        self._bench, self._chance = bench, chance
        self._free_for, self._before = 1.0, bench.here
        self._ways: dict[int, tuple[int, float]] = {}
        self.contacts = 0
        self.deepest_mm = 0.0
        bench.machine.touches = self.touches

    def forgets(self) -> None:
        """Jemand stellt den Taster woandershin."""
        self._free_for, self._ways, self._before = 1.0, {}, ()

    def touches(self, place: tuple[float, float, float]) -> bool:
        """Nenne dem Prüfstand, ob der Taster auslöst. An der Kante prellt er."""
        pressed = _part(place) and not (self._is_at_the_edge(place) and self._chance.random() < 0.3)
        if not pressed:
            moves = any(axis.travel for axis in self._bench.machine.axes)
            self._free_for += 0.001 if moves else 0.02
            if self._free_for >= _RELEASED_AFTER_SECONDS:
                self._ways = {}
        elif self._free_for >= _RELEASED_AFTER_SECONDS:
            self.contacts += 1
            self._ways = {
                index: (1 if now > before else -1, now)
                for index, (before, now) in enumerate(zip(self._before, place, strict=False))
                if abs(now - before) > 1e-9 and not (index == 2 and now > before)
            }
        if pressed:
            self._free_for = 0.0
        for index, (sign, at) in self._ways.items():
            self.deepest_mm = max(self.deepest_mm, (place[index] - at) * sign)
        self._before = place
        return pressed

    @staticmethod
    def _is_at_the_edge(place: tuple[float, float, float]) -> bool:
        return any(
            not _part(cast(Any, tuple(v + by * (i == axis) for i, v in enumerate(place))))
            for axis in range(3)
            for by in (-0.05, 0.05)
        )


def _steps(bench: ProbeBench, chance: random.Random, axis: str, direction: str) -> None:
    distance_mm, speed = chance.choice((0.1, 1.0, 1.0, 5.0)), chance.choice((120.0, 3000.0))
    step = {"axis": axis, "distance_mm": distance_mm, "velocity_mm_min": speed}
    bench.request("jog.increment", direction=direction, **step)


def _holds(bench: ProbeBench, chance: random.Random, axis: str, direction: str) -> None:
    bench.request("jog.start", **_jog(axis, direction))
    bench.run_for(chance.uniform(0.02, 0.45))
    bench.request("jog.stop", axis=axis)


def _turns_around(bench: ProbeBench, chance: random.Random, axis: str, direction: str) -> None:
    """Und zwar, während die Achse noch bremst."""
    _holds(bench, chance, axis, direction)
    bench.run_for(chance.choice((0.0, 0.02, 0.06)))
    _holds(bench, chance, axis, "minus" if direction == "plus" else "plus")


def _holds_two(bench: ProbeBench, chance: random.Random, axis: str, direction: str) -> None:
    second = "y" if axis == "x" else "x"
    bench.request("jog.start", **_jog(second, chance.choice(("plus", "minus"))))
    _holds(bench, chance, axis, direction)
    bench.request("jog.stop", axis=second)


def _types(bench: ProbeBench, chance: random.Random, axis: str, direction: str) -> None:
    way = chance.uniform(0.5, 12.0) * (1 if direction == "plus" else -1)
    target = bench.here[AXES.index(cast(Any, axis))] + way
    bench.request("mdi.execute", line=f"G53 G1 {axis.upper()}{target:.3f} F1200")
    bench.run_for(chance.uniform(0.0, 0.6))
    if chance.random() < 0.3:
        bench.request("program.stop")


_HABITS: Final[tuple[Callable[[ProbeBench, random.Random, str, str], None], ...]] = (
    *(_steps, _steps, _steps),
    *(_holds, _holds),
    _turns_around,
    _holds_two,
    _types,
)


@pytest.mark.parametrize("seed", range(12))
def test_whatever_somebody_presses_the_probe_goes_no_further_in(seed: int) -> None:
    """# SAFETY: Nach der Berührung kommt keine Achse weiter, als sie zum Bremsen braucht. Und es
    bleibt immer ein Weg hinaus, der nach oben."""
    chance = random.Random(seed)
    bench = ProbeBench().stand_at(*chance.choice(_BESIDE), DEEP)
    judge = _Judge(bench, chance)
    axis, direction = "x", "plus"
    for _ in range(60):
        probing = _machine(bench)["probing"]
        stands = bench.activity == "idle"
        if stands and probing["touching"] is None and chance.random() < 0.15:
            judge.forgets()
            bench.stand_at(*chance.choice(_BESIDE), DEEP + chance.uniform(-3.0, 8.0))
        elif stands and probing["touching"] is not None and chance.random() < 0.15:
            up = {"axis": "z", "distance_mm": 0.1, "velocity_mm_min": 600.0}
            assert bench.request("jog.increment", direction="plus", **up)["status"] == "accepted"
        else:
            # Oft drückt er dieselbe Taste noch einmal.
            if chance.random() < 0.5:
                axis, direction = chance.choice("xxyyz"), chance.choice(("plus", "minus"))
            chance.choice(_HABITS)(bench, chance, axis, direction)
        if chance.random() < 0.6:
            bench.run_for(3.0)
    assert judge.deepest_mm < _BRAKES_WITHIN_MM
