"""Fährt ein Programm von zwei Ständen aus denselben Weg? (ADR-0026)

Hier mit dem nachgebildeten Interpreter. Mit dem echten prüft es ``test_checked_path.py``.
"""

from __future__ import annotations

import time
from array import array
from dataclasses import dataclass, replace
from itertools import accumulate
from pathlib import Path

import pytest

from core.machine.offsets import Offsets
from core.preview.comparison import Way
from core.preview.interpreter import interpret
from core.preview.job import (
    PARAMETER_FILE,
    PROGRAM_FILE,
    OtherStart,
    PreviewError,
    PreviewJob,
    StartState,
    job_from_options,
)
from core.preview.recorder import Limits
from tests.preview_double import doubles


@dataclass(frozen=True)
class _Path:
    line: int
    first_point: int


def _way(*paths: tuple[int, tuple[float, ...]]) -> Way:
    """Ein Weg aus Pfaden, jeder mit seiner Zeile und seinen Punkten, in X gezählt."""
    begins = accumulate((len(places) for _, places in paths), initial=0)
    points = [value for _, places in paths for place in places for value in (place, 0.0, -1.0)]
    return Way(
        array("d", points),
        [_Path(line, begin) for (line, _), begin in zip(paths, begins, strict=False)],
    )


def test_the_line_where_two_ways_part() -> None:
    way = _way((3, (0.0, 1.0)), (5, (1.0, 2.0, 3.0)), (9, (3.0,)))
    assert way.first_difference(_way((3, (0.0, 1.0)), (5, (1.0, 2.0, 3.0)), (9, (3.0,)))) is None
    for place, line in ((0, 3), (1, 3), (2, 5), (4, 5), (5, 9)):
        places = [0.0, 1.0, 1.0, 2.0, 3.0, 3.0]
        places[place] += 0.002
        other = _way((3, tuple(places[:2])), (5, tuple(places[2:5])), (9, tuple(places[5:])))
        assert way.first_difference(other) == other.first_difference(way) == line
    # Gerechnet wird mit Kommazahlen. Ein Tausendstel mehr oder weniger ist derselbe Weg.
    assert _way((3, (0.0, 1.0))).first_difference(_way((3, (0.0009, 0.9991)))) is None


def test_a_way_that_ends_earlier_parts_there() -> None:
    long, short = _way((3, (0.0, 1.0)), (5, (1.0, 2.0))), _way((3, (0.0, 1.0)))
    assert long.first_difference(short) == short.first_difference(long) == 5
    assert _way().first_difference(_way()) is None
    assert _way().first_difference(short) == 3


def test_a_difference_far_behind_is_found() -> None:
    """Verglichen wird in Stücken."""
    places = [float(place) for place in range(5000)]
    paths = [(line, (place,)) for line, place in enumerate(places, start=1)]
    changed = [*paths[:4321], (4322, (0.0,)), *paths[4322:]]
    assert _way(*paths).first_difference(_way(*changed)) == 4322
    assert _way(*paths).first_difference(_way(*paths)) is None


# ---- Vom Interpreter gelesen ---------------------------------------------------------------------


_HERE = Offsets(1, (10.0, 20.0, -5.0))


def _differences(
    directory: Path, text: str, *others: Offsets, decisive: int = 1, limits: Limits | None = None
) -> tuple[int | None, ...]:
    job = PreviewJob(
        "part.ngc",
        f"{text}\nM2\n".encode(),
        start=StartState((1.0, 2.0, -3.0), _HERE),
        other_starts=tuple(OtherStart(offsets, b"5220\t1.0\n") for offsets in others),
        decisive=decisive,
    )
    (directory / PROGRAM_FILE).write_bytes(job.program)
    (directory / PARAMETER_FILE).write_bytes(job.parameters)
    return interpret(job, directory, limits=limits, **doubles())[1].differences


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("G4 P1\nG0 X5", 2),
        ("G0 Z5\nG0 X5", 2),
        ("G53 G0 X5\nG0 X9", 2),
        ("G53 G0 X5", None),
        ("G91 G0 X5", None),
        ("G92 X0\nG0 X5", None),
        ("G0 Y5 Z5", None),
        ("G0 X5\nG91 G0 X-5", 1),
    ],
)
def test_only_a_program_that_goes_elsewhere_makes_a_difference(
    tmp_path: Path, text: str, line: int | None
) -> None:
    moved = replace(_HERE, origin=(70.0, 20.0, -5.0))
    assert _differences(tmp_path, text, moved) == (line,)


def test_a_shift_counts_unless_the_program_takes_it_back(tmp_path: Path) -> None:
    shifted = replace(_HERE, g92=(60.0, 0.0, 0.0))
    assert _differences(tmp_path, "G0 X5", shifted) == (1,)
    assert _differences(tmp_path, "G52 X0\nG0 X5", shifted) == (None,)
    # Wo beides zusammen dieselbe Null ergibt, fährt es denselben Weg, sonst nicht.
    same = Offsets(1, (-50.0, 20.0, -5.0), g92=(60.0, 0.0, 0.0))
    assert _differences(tmp_path, "G0 X5", same) == (None,)
    assert _differences(tmp_path, "G0 Z5\nG92.1\nG0 X5", same) == (3,)


def test_if_the_first_makes_no_difference_nobody_asks_for_the_rest(tmp_path: Path) -> None:
    """Das spart Zeit: Jeder Vergleich liest das ganze Programm noch einmal."""
    moved = replace(_HERE, origin=(70.0, 20.0, -5.0))
    assert _differences(tmp_path, "G0 X5", _HERE, moved) == (None, None)
    assert _differences(tmp_path, "G0 X5", moved, _HERE, moved) == (1, None, 1)
    assert _differences(tmp_path, "G0 X5") == ()


def test_nothing_is_skipped_unless_every_decisive_start_leads_the_same_way(tmp_path: Path) -> None:
    """# SAFETY: Mit der Verschiebung, die er zuletzt gesehen hat, führe es denselben Weg, mit der
    getippten nicht. Schon nach der ersten hörte der Vergleich auf, und niemand fragte (B-159)."""
    moved = replace(_HERE, origin=(70.0, 20.0, -5.0))
    for others, differences in (
        ((_HERE, moved, moved), (None, 1, 1)),
        ((moved, _HERE, moved), (1, None, 1)),
        ((_HERE, _HERE, moved), (None, None, None)),
    ):
        assert _differences(tmp_path, "G0 X5", *others, decisive=2) == differences


def test_a_program_that_fails_from_there_goes_elsewhere(tmp_path: Path) -> None:
    """Es liest einen Nullpunkt, und danach richtet sich, ob es weiterläuft."""
    start = StartState((1.0, 2.0, -3.0), _HERE)
    other = OtherStart(_HERE, b"5221\t999.0\n")
    text = b"G0 X5\nG#5221 X6\nM2\n"
    job = PreviewJob(
        "part.ngc", text, start=start, parameters=b"5221\t0.0\n", other_starts=(other,)
    )
    (tmp_path / PROGRAM_FILE).write_bytes(job.program)
    (tmp_path / PARAMETER_FILE).write_bytes(job.parameters)
    assert interpret(job, tmp_path, **doubles())[1].differences == (2,)


def test_all_comparisons_together_have_one_limit(tmp_path: Path) -> None:
    """# SAFETY: Reicht die Zeit nicht, ist nichts verglichen. Der Dialog fragt dann nach allem."""
    moves = "\n".join(f"G0 X{place}" for place in range(4000))
    begin = time.process_time()
    assert _differences(tmp_path, moves, _HERE) == (None,)
    enough = time.process_time() - begin
    moved = replace(_HERE, origin=(70.0, 20.0, -5.0))
    with pytest.raises(PreviewError) as error:
        _differences(tmp_path, moves, *[moved] * 9, limits=Limits(seconds=1.5 * enough))
    assert error.value.reason == "preview_limit"


def test_the_order_survives_the_way_to_the_process() -> None:
    others = (OtherStart(_HERE, b"5221\t1.0\n"), OtherStart(Offsets(3), b""))
    job = PreviewJob("part.ngc", b"M2\n", other_starts=others, decisive=2)
    there = job_from_options(job.options())
    assert (there.other_starts, there.decisive) == (others, 2)
    assert len({job.key, replace(job, other_starts=()).key, replace(job, decisive=1).key}) == 3
