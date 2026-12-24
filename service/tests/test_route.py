"""Fortschritt und Restzeit aus der Bahn der Vorschau (B-62)."""

from __future__ import annotations

import json
import math
from array import array
from pathlib import Path

import pytest

from core.preview.timing import Corner, Move, Stopwatch
from core.route import Route, RouteTracker

RUNS = json.loads(
    (Path(__file__).parent / "fixtures" / "program_runs.json").read_text(encoding="utf-8")
)
"""Echte Läufe an LinuxCNC 2.9.4 im Simulator: je Programm die Bahn der Vorschau und, zehnmal je
Sekunde, Zeit, Zeile und gefahrener Weg."""


def _route(*rows: tuple[int, float, float]) -> Route:
    """Baue eine Bahn aus Zeile, Länge und Vorschubzeit je Pfad."""
    lines = [row[0] for row in rows]
    nothing = [0.0] * len(rows)
    return Route(lines, [[row[1] for row in rows], [row[2] for row in rows], nothing, nothing])


SQUARE = [(line, 10.0, 1.0) for line in (5, 6, 7, 8)]
LOOP = _route((3, 20.0, 2.0), *(SQUARE * 12), (11, 20.0, 2.0))


# ---- Echte Läufe ---------------------------------------------------------------------------------


@pytest.mark.parametrize("step", [1, 3])
@pytest.mark.parametrize("run", RUNS, ids=[run["name"] for run in RUNS])
def test_real_runs_are_followed(run: dict, step: int) -> None:
    """Der Fortschritt steigt stetig, und die Restzeit liegt höchstens 20 % daneben."""
    tracker = RouteTracker(_recorded_route(run))
    samples = run["samples"]
    end = max(
        now[0] for now, before in zip(samples[1:], samples, strict=False) if now[2] > before[2]
    )
    progress = 0.0

    for seconds, line, travelled in samples[::step]:
        if seconds > end:
            break
        tracker.follow(line or None, travelled)
        now = tracker.progress
        assert now is not None
        assert now >= progress
        progress = now
        remaining = tracker.remaining_seconds(1.0, 1.0)
        assert remaining is not None
        if seconds > 0.3:
            assert abs(end - seconds - remaining) < 0.2 * end
    assert progress > 0.97
    assert tracker.index == tracker.count - 1


def _recorded_route(run: dict) -> Route:
    """Rechne die Dauer der aufgezeichneten Bahn mit dem Zeitmodell der Vorschau."""
    stopwatch, rows = Stopwatch(), []
    for line, length, speed, acceleration, first, last, corner in run["moves"]:
        row = [line, length, 0.0]
        rows.append(row)

        def charge(seconds: float, row: list[float] = row) -> None:
            row[2] += seconds

        move = Move(length, speed, acceleration, tuple(first), tuple(last), corner, charge)
        stopwatch.add(move)
    stopwatch.stand()
    return _route(*rows)  # type: ignore[arg-type]


# ---- Schleifen und Abweichungen ------------------------------------------------------------------


def test_every_pass_of_a_loop_counts() -> None:
    """Die Zeilen sind in jedem Durchlauf dieselben. Unterscheiden kann sie nur der Weg."""
    tracker = RouteTracker(LOOP)
    tracker.follow(3, 0.0)
    assert (tracker.index, tracker.progress) == (0, 0.0)

    for lap in (0, 5, 11):
        tracker.follow(6, 20.0 + 40.0 * lap + 15.0)
        assert tracker.index == 1 + 4 * lap + 1
        assert tracker.progress == pytest.approx((2.0 + 4 * lap + 1.5) / 52.0)
        assert tracker.remaining_seconds(1.0, 1.0) == pytest.approx(52.0 - 3.5 - 4 * lap)


def test_rounded_corners_do_not_add_up() -> None:
    """LinuxCNC kürzt Ecken ab. Ohne Abgleich an jeder Zeile fehlten am Ende ganze Durchläufe."""
    tracker = RouteTracker(LOOP)
    travelled = 0.0
    for index, line in enumerate(LOOP.lines):
        tracker.follow(line, travelled + 1.0)
        assert tracker.index == index
        travelled += (LOOP.starts[index + 1] - LOOP.starts[index]) * 0.75


def test_a_loop_of_a_single_line_moves_on() -> None:
    """Die Zeile ändert sich hier nie. An ihr allein stünde der Fortschritt still."""
    tracker = RouteTracker(_route((4, 100.0, 10.0), (6, 10.0, 1.0)))
    seen = []
    for travelled in range(0, 100, 10):
        tracker.follow(4, float(travelled))
        seen.append(tracker.progress)

    assert seen == sorted(seen)
    assert seen[-1] == pytest.approx(9.0 / 11.0)


def test_skipped_lines_do_not_matter() -> None:
    """Kurze Wege fasst LinuxCNC zusammen, und der Service sieht nur zehnmal je Sekunde hin."""
    route = _route(*((line, 0.1, 0.01) for line in range(1, 1001)))
    tracker = RouteTracker(route)
    for line, travelled in ((1, 0.0), (240, 23.9), (241, 24.0), (999, 99.8)):
        tracker.follow(line, travelled)
        assert tracker.index == line - 1


def test_progress_never_goes_back() -> None:
    tracker = RouteTracker(LOOP)
    tracker.follow(6, 275.0)
    index, progress = tracker.index, tracker.progress

    for line, travelled in ((5, 275.0), (6, 270.0), (3, 276.0), (None, 0.0)):
        tracker.follow(line, travelled)
        assert (tracker.index or 0) >= (index or 0)
        assert (tracker.progress or 0.0) >= (progress or 0.0)


def test_a_different_way_is_unknown_and_not_a_wrong_number() -> None:
    """Etwa hinter einer Verzweigung, die von einem Eingang abhängt."""
    tracker = RouteTracker(LOOP)
    tracker.follow(5, 21.0)

    tracker.follow(40, 25.0)
    assert tracker.progress is not None  # Beim Übergang zwischen zwei Zeilen passt es kurz nicht.
    tracker.follow(40, 60.0)
    assert (tracker.index, tracker.progress) == (None, None)
    assert tracker.remaining_seconds(1.0, 1.0) is None

    tracker.follow(7, 85.0)
    assert tracker.index == 7
    assert tracker.progress is not None


def test_a_way_longer_than_the_path_is_no_progress() -> None:
    """Die Zeile stimmt, die Fahrt nicht. Der Status nannte weiter Pfad und Anteil."""
    tracker = RouteTracker(_route((3, 20.0, 2.0), (4, 10.0, 1.0)))
    for travelled in range(0, 40, 2):
        tracker.follow(3, float(travelled))
    assert tracker.index == 0, "eine Spur mehr ist noch kein Zeichen"

    for travelled in range(40, 60, 2):
        tracker.follow(3, float(travelled))
    assert (tracker.index, tracker.progress) == (None, None)


def test_a_line_far_ahead_is_not_believed() -> None:
    """Sonst spränge der Fortschritt wegen eines einzigen Ausreißers ans Ende."""
    tracker = RouteTracker(LOOP)
    tracker.follow(5, 21.0)

    tracker.follow(11, 25.0)

    assert tracker.index == 1


def test_overrides_and_dwelling_count() -> None:
    route = Route([1, 2], [[10.0, 10.0], [4.0, 0.0], [0.0, 2.0], [3.0, 0.0]])
    tracker = RouteTracker(route)
    tracker.follow(1, 0.0)

    assert tracker.remaining_seconds(1.0, 1.0) == pytest.approx(9.0)
    assert tracker.remaining_seconds(0.5, 1.0) == pytest.approx(13.0)
    assert tracker.remaining_seconds(1.0, 0.25) == pytest.approx(15.0)
    assert tracker.remaining_seconds(0.0, 1.0) is None  # Bei 0 % kommt es nie an.
    tracker.follow(2, 11.0)
    assert tracker.remaining_seconds(0.0, 1.0) == pytest.approx(1.8)


def test_a_program_without_moves_has_no_progress() -> None:
    tracker = RouteTracker(_route())
    tracker.follow(1, 0.0)

    assert (tracker.index, tracker.progress, tracker.count) == (None, None, 0)
    assert tracker.remaining_seconds(1.0, 1.0) is None


def test_the_file_of_the_preview_process_is_understood(tmp_path: Path) -> None:
    path = tmp_path / "route.bin"
    path.write_bytes(array("f", [3, 20.0, 2.0, 0.0, 0.5, 70000, 10.0, 0.0, 1.0, 0.0]).tobytes())

    route = Route.load(path)

    assert list(route.lines) == [3, 70000]
    assert list(route.starts) == [0.0, 20.0, 30.0]
    assert (route.total.feed, route.total.rapid, route.total.dwell) == (2.0, 1.0, 0.5)


# ---- Zeitmodell ----------------------------------------------------------------------------------


def _seconds(*moves: tuple[float, float, Corner]) -> float:
    """Rechne die Dauer einer Folge aus Länge, Richtung in Grad und Art der Ecke davor."""
    total: list[float] = []
    stopwatch = Stopwatch()
    for length, angle, corner in moves:
        direction = (math.cos(math.radians(angle)), math.sin(math.radians(angle)), 0.0)
        stopwatch.add(Move(length, 50.0, 200.0, direction, direction, corner, total.append))
    stopwatch.stand()
    return sum(total)


def test_a_move_speeds_up_and_brakes() -> None:
    # 50 mm/s bei 200 mm/s²: Anfahren und Bremsen kosten zusammen 0,25 s mehr.
    assert _seconds((100.0, 0, "exact")) == pytest.approx(100.0 / 50.0 + 0.25)
    # Auf 1 mm kommt die Achse gar nicht auf ihre Geschwindigkeit.
    assert _seconds((1.0, 0, "exact")) == pytest.approx(2 * math.sqrt(1.0 / 200.0))


def test_flat_corners_cost_nothing_and_sharp_ones_a_stop() -> None:
    straight = _seconds((200.0, 0, "exact"))

    assert _seconds((100.0, 0, "tolerance"), (100.0, 0, "tolerance")) == pytest.approx(straight)
    assert _seconds((100.0, 0, "tolerance"), (100.0, 30, "tolerance")) == pytest.approx(straight)
    assert _seconds((100.0, 0, "tolerance"), (100.0, 90, "tolerance")) == pytest.approx(
        straight + 0.25
    )
    assert _seconds((100.0, 0, "exact"), (100.0, 30, "exact")) == pytest.approx(straight + 0.25)
    # G64 ohne P: Bremsen und Anfahren überlappen, dafür mit halber Beschleunigung.
    assert _seconds((100.0, 0, "free"), (100.0, 90, "free")) == pytest.approx(
        2 * (75.0 / 50.0) + 3 * 0.5
    )


def test_many_short_moves_are_as_fast_as_one_long_one() -> None:
    assert _seconds(*([(0.1, 0, "tolerance")] * 1000)) == pytest.approx(
        _seconds((100.0, 0, "tolerance"))
    )
