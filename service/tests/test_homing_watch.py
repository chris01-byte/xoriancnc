"""Aufsicht über die Referenzfahrt, Abschnitt für Abschnitt.

Die Zahlen sind die Abschnitte aus ``homing.c``, wie LinuxCNC sie in ``joint.N.home-state`` nennt.
"""

from __future__ import annotations

from collections.abc import Iterable

import pytest

from core.machine.driver import OperationError
from core.machine.homing_watch import (
    HomingRoom,
    HomingSample,
    HomingWatch,
    WrongReferenceError,
)

ROOM = HomingRoom(
    at_the_switch_mm=26.0,
    to_the_switch_mm=425.0,
    same_point_mm=1.0,
    switch_at_mm=-1.0,
    searches=-1,
)
TICK = 0.02


def _home(
    steps: Iterable[tuple[int, float]], *confirmed: str, released: bool = False
) -> str | None:
    """Fahre X durch diese Abschnitte. Zurück kommt, warum es nicht weiterging.

    Mit ``released`` ist ihr Schalter schon vor dem ersten frei.
    """
    watch = HomingWatch(confirmed, {"x": ROOM})  # type: ignore[arg-type]
    for tick, (state, place) in enumerate(steps):
        is_tripped = state in {4, 5, 8, 9, 10, 13, 14} or (state in {1, 6} and not released)
        try:
            watch.check("x", HomingSample(state, is_tripped, 0.0, place), tick * TICK)
        except OperationError as error:
            return f"{state}: {error}"
    return None


def _measure(*samples: tuple[int, bool, float]) -> OperationError | None:
    """Sieh zu, wie LinuxCNC den Schalter misst: Abschnitt, ausgelöst, Verschiebung, je Takt."""
    watch = HomingWatch((), {"x": ROOM})
    for tick, sample in enumerate(samples):
        try:
            watch.check("x", HomingSample(*sample, place_mm=0.0), tick * TICK)
        except OperationError as error:
            return error
    return None


# So fährt X vom anderen Ende aus. Bei 8 setzt LinuxCNC die Koordinate neu, hier von -201 auf -1.
SEARCH = [(6, 200.0), (7, 200.0), (7, 0.0), (7, -200.0)]
AT_THE_SWITCH = [(8, -201.0), (9, -1.2), (10, -1.2), (10, 0.5), (11, 0.9), (12, 0.9), (12, -1.0)]
TO_HER_PLACE = [(20, -1.0), (21, 0.0), (0, 0.0)]


@pytest.mark.parametrize("confirmed", [(), ("x",)])
def test_an_ordinary_homing_is_never_interrupted(confirmed: tuple[str, ...]) -> None:
    leaving = [(6, 200.0), (4, 200.0), (5, 200.0), (5, 203.0)] if confirmed else []
    search = [(6, 203.5), (7, 199.0)] if confirmed else SEARCH
    assert _home([*leaving, *search, *AT_THE_SWITCH, *TO_HER_PLACE], *confirmed) is None


def test_the_jump_of_the_coordinate_is_no_movement() -> None:
    """Beim Schalter gilt eine neue Lage, hier 900 mm weiter. Die Achse steht dabei fast."""
    steps = [(7, 900.0), (8, 900.0), (9, 900.0), (9, 0.0), (10, 0.0), (12, 1.0), (15, 0.0)]
    assert _home(steps) is None


@pytest.mark.parametrize(
    ("steps", "confirmed", "reason"),
    [
        # Der Schalter löste aus, während noch eine andere Achse fuhr. X lief 800 mm andersherum.
        ([(1, 5.0), (4, 5.0)], (), "4: Der Referenzschalter der Achse X hat ausgelöst, bevor sie"),
        # Bestätigt, aber er klemmt.
        ([(4, 5.0), (5, 5.0), (5, 30.9), (5, 31.1)], ("x",), "5: Achse X ist 26 mm von ihrem"),
        # Er flattert. Jeder Abschnitt für sich wäre kurz genug.
        (
            [(4, 0.0), (5, 20.0), (6, 20.0), (4, 20.0), (5, 25.0), (5, 27.0)],
            ("x",),
            "5: Achse X ist 26 mm von ihrem Referenzschalter weggefahren, und er ist noch immer",
        ),
        # Bestätigt, aber sein Kabel ging im letzten Augenblick ab.
        ([(6, -2.0), (7, -2.0)], ("x",), "7: Achse X soll auf ihrem Referenzschalter stehen, aber"),
        # Beim Wegfahren ging es ab.
        (
            [(4, 0.0), (5, 3.0), (6, 3.5), (7, -20.0), (7, -27.0)],
            ("x",),
            "7: Achse X fand ihren Referenzschalter nicht wieder, der eben noch ausgelöst war.",
        ),
        # Er löste beim Suchen aus und klemmt seitdem. X fuhr 800 mm zurück.
        (
            [*SEARCH, (8, -201.0), (9, -1.0), (10, -1.0), (10, 24.9), (10, 25.1)],
            (),
            "10: Achse X ist 26 mm von ihrem Referenzschalter weggefahren, und er ist noch immer",
        ),
        # Ein Span löste ihn unterwegs aus und fiel ab.
        (
            [(7, 200.0), (8, 150.0), (9, -1.0), (10, -1.0), (11, 0.0), (12, 0.0), (12, -27.1)],
            (),
            "12: Achse X fand ihren Referenzschalter nicht wieder",
        ),
        # Auch wenn der Schaltpunkt beim Wegfahren gemessen wird.
        ([(13, -1.0), (14, -1.0), (14, 25.1)], (), "14: Achse X ist 26 mm von ihrem"),
        # Er löst nie aus.
        (
            [(6, 400.0), (7, 0.0), (7, -24.9), (7, -25.1)],
            (),
            "7: Achse X hat auf ihrem ganzen Verfahrweg keinen Referenzschalter gefunden.",
        ),
    ],
)
def test_no_section_goes_on_without_its_switch(
    steps: list[tuple[int, float]], confirmed: tuple[str, ...], reason: str
) -> None:
    """# SAFETY: LinuxCNC führe jedes Mal bis zum doppelten Verfahrweg weiter."""
    result = _home(steps, *confirmed)
    assert result is not None and result.startswith(reason)
    assert "Die Referenzfahrt ist abgebrochen." in result


def test_a_confirmed_axis_on_an_open_switch_ends_it_before_she_moves() -> None:
    """# SAFETY: Das Kabel ging ab, bevor X an der Reihe war, und sie fuhr in den Anschlag."""
    result = _home([(1, -2.0), (6, -2.0)], "x", released=True)
    assert result is not None
    assert result.startswith("6: Achse X soll auf ihrem Referenzschalter stehen, aber er ist frei.")


ON_IT, BESIDE_IT, RETURNS = (9, True, -150.0), (11, False, -150.0), (12, False, -150.0)


@pytest.mark.parametrize("last", [(20, True, -146.2), (0, False, -146.2)])
def test_a_switch_that_trips_at_two_places_gives_no_reference(
    last: tuple[int, bool, float],
) -> None:
    """# SAFETY: X stand 163 mm neben ihrem angezeigten Platz und galt als referenziert.

    Auch wenn die Referenzfahrt zwischen zwei Takten endet.
    """
    error = _measure((7, False, 0.0), ON_IT, BESIDE_IT, RETURNS, last)
    assert isinstance(error, WrongReferenceError)
    assert str(error).startswith(
        "Der Referenzschalter der Achse X löste an zwei Stellen aus, 3,8 mm auseinander. Sie wäre "
        "falsch referenziert, die Maschine wird ausgeschaltet."
    )


def test_a_measurement_that_ends_while_somebody_looks_is_compared_as_well() -> None:
    """# SAFETY: Der Abschnitt war noch der alte, die Verschiebung schon die neue."""
    error = _measure(ON_IT, BESIDE_IT, RETURNS, (12, False, -146.2), (20, True, -146.2))
    assert isinstance(error, WrongReferenceError)


def test_a_switch_that_opens_before_its_axis_is_back_ends_the_homing() -> None:
    """# SAFETY: So kamen zwei von 53 Wacklern durch, 224 und 233 mm daneben.

    Der Schaltpunkt liegt bei -1. X ist beim Bremsen darüber hinausgeschossen und fährt zurück.
    """
    steps = [(9, -5.0), (10, -4.0), (11, -3.4), (11, -3.0)]
    assert _home(steps) == (
        "11: Der Referenzschalter der Achse X ging schon 2,4 mm vor seinem Schaltpunkt wieder aus. "
        "Die Referenzfahrt ist abgebrochen. Ist sein Kabel lose?"
    )
    # Ungenau darf er sein, und weiter weg geht jeder Schalter irgendwann aus.
    for place in (-1.9, 8.0):
        assert _home([(9, -5.0), (10, -4.0), (11, place), (12, place)]) is None


def test_an_ordinary_switch_trips_at_the_same_place_again() -> None:
    # Vorher galt eine ganz andere Verschiebung. Der Sprung beim ersten Mal zählt nicht.
    ordinary = [(7, False, 312.0), ON_IT, (10, True, -150.0), BESIDE_IT, RETURNS]
    assert _measure(*ordinary, (20, True, -149.1), (0, False, -149.1)) is None


def test_a_switch_that_flickers_under_a_standing_axis_ends_the_homing() -> None:
    """# SAFETY: LinuxCNC sieht nur am Ende jeder Pause nach. Jeder vierte Wackler kam durch."""
    off = (9, False, -150.0)
    error = _measure((7, False, 0.0), ON_IT, ON_IT, off, ON_IT)
    assert error is not None and "ging aus und wieder an, obwohl sie darauf stand" in str(error)
    # In den ersten 50 ms prellt jeder Schalter.
    assert _measure((7, False, 0.0), ON_IT, off, ON_IT, ON_IT, ON_IT) is None
    # Ein zu kurzer Nocken ist kein loses Kabel. Den nennt LinuxCNC selbst.
    assert _measure((7, False, 0.0), ON_IT, ON_IT, ON_IT, off, off) is None


def test_a_switch_that_trips_beside_its_axis_ends_the_homing() -> None:
    """# SAFETY: Sonst zählte der nächste Wackler als sein Schaltpunkt."""
    on = (11, True, -150.0)
    error = _measure(ON_IT, BESIDE_IT, BESIDE_IT, BESIDE_IT, on)
    assert error is not None and "löste wieder aus, obwohl sie ihn gerade verlassen" in str(error)
    assert _measure(ON_IT, on, on, on, BESIDE_IT, BESIDE_IT) is None


def test_a_fast_and_heavy_axis_gets_the_way_she_needs_to_brake() -> None:
    values = {
        "HOME_SEARCH_VEL": -50.0,
        "MAX_ACCELERATION": 50.0,
        "MIN_LIMIT": -0.0001,
        "MAX_LIMIT": 400.0001,
        "HOME_OFFSET": -1.0,
    }
    room = HomingRoom.from_ini(values.__getitem__)
    # Aus 50 mm/s bremst sie 25 mm lang, einmal über den Schalter hinaus und einmal beim Verlassen.
    assert room.at_the_switch_mm == 75.0
    assert room.to_the_switch_mm == pytest.approx(425.0, abs=0.001)
    # Ein träger Eingang meldet den Schalter beim schnellen Suchen einen halben Millimeter später.
    assert room.same_point_mm == 0.75
    assert (room.switch_at_mm, room.searches) == (-1.0, -1)
    assert HomingRoom.from_ini({**values, "HOME_SEARCH_VEL": 50.0}.__getitem__).searches == 1
