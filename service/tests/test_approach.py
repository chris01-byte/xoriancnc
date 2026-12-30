"""Fährt ein Programm los, bevor es das Werkzeug aus dem Werkstück gehoben hat? (B-121)"""

from __future__ import annotations

from functools import partial
from pathlib import Path

import pytest

from core.machine.offsets import Offsets
from core.preview.approach import Approach
from core.preview.interpreter import interpret
from core.preview.job import PARAMETER_FILE, PROGRAM_FILE, PreviewJob, StartState, Summary
from core.tool_data import ToolData
from tests.preview_double import doubles

# Jede Fahrt: Zeile, Höhe davor und danach, zur Seite?, im Eilgang?, nicht vom Start aus gezählt?
_RAPID, _FEED = True, False
_TOP_MM = 100
_CHANGE = None
"""Hier fährt Z nach oben, damit jemand das Werkzeug wechseln kann."""
_Move = tuple[int, float, float, bool, bool] | None


@pytest.mark.parametrize(
    ("moves", "found"),
    [
        # Zur Seite in der Tiefe, dann hoch: Der Fräser zieht durchs Teil.
        ([(1, -5, -5, True, _RAPID), (2, -5, 5, False, _RAPID)], 1),
        ([(1, -5, 5, True, _RAPID)], 1),  # schräg nach oben, im selben Satz
        ([(1, -5, -5, True, _FEED), (2, -5, -5, True, _FEED), (3, -5, -1, False, _FEED)], 1),
        ([(1, 1, 1, True, _RAPID), (2, 1, 5, False, _RAPID)], 1),  # dicht über dem Teil
        ([(1, 4.5, 4.5, True, _RAPID), (2, 4.5, 5, False, _RAPID)], 1),
        # Es sticht ein, wo es steht. Erst später zeigt sich, wie hoch es sein will.
        ([(1, -0.5, -0.5, True, _RAPID), (2, -0.5, -1, False, _FEED), (3, -1, -1, True, _FEED),
          (4, -1, 5, False, _RAPID), (5, 5, 5, True, _RAPID)], 1),
        # Zuerst eine Kontur neben dem Teil, danach die Tasche, in der es stand. Dass es neben dem
        # Teil im Eilgang hinabkommt, sagt nichts über den Weg dorthin.
        ([(1, -2, -2, True, _RAPID), (2, -2, -4, False, _RAPID), (3, -4, -4, True, _FEED),
          (4, -4, 5, False, _RAPID), (5, 5, 5, True, _RAPID), (6, 5, -2, False, _FEED)], 1),
        # Eine Nut in Zustellungen: In ihr geht es im Eilgang zurück. So hoch will es nicht sein.
        ([(1, -0.5, -0.5, True, _RAPID), (2, -0.5, -0.5, False, _FEED),
          (3, -0.5, -0.5, True, _FEED), (4, -0.5, -0.5, True, _RAPID), (5, -0.5, -1, False, _FEED),
          (6, -1, -1, True, _FEED), (7, -1, 5, False, _RAPID), (8, 5, 5, True, _RAPID)], 1),
        # Alles im Vorschub, auch die Wege durch die Luft.
        ([(1, -0.5, -0.5, True, _FEED), (2, -0.5, -1, False, _FEED), (3, -1, -1, True, _FEED),
          (4, -1, 5, False, _FEED), (5, 5, 5, True, _FEED)], 1),
        # Schräg aus dem Schnitt heraus.
        ([(1, -1, -1, True, _FEED), (2, -1, -2, False, _FEED), (3, -2, 5, True, _FEED)], 1),
        # Zwischendurch hebt es nur, um die Späne zu brechen.
        ([(1, -1, -1, True, _RAPID), (2, -1, -4, False, _FEED), (3, -4, -3, False, _RAPID),
          (4, -3, -3.9, False, _RAPID), (5, -3.9, -8, False, _FEED), (6, -8, 5, False, _RAPID),
          (7, 5, 5, True, _RAPID)], 1),
        # Erst hoch, dann zur Seite: So ist es richtig.
        ([(1, -5, 5, False, _RAPID), (2, 5, 5, True, _RAPID)], None),
        # Im Eilgang hinab: Dort unten ist noch Luft, wie hoch es später auch fährt.
        ([(1, 20, 20, True, _RAPID), (2, 20, 5, False, _RAPID), (3, 5, 5, True, _RAPID),
          (4, 5, 60, False, _RAPID), (5, 60, 60, True, _RAPID)], None),
        ([(1, 20, 5, True, _RAPID), (2, 5, 60, False, _RAPID), (3, 60, 60, True, _RAPID)], None),
        ([(1, 20, 20, True, _RAPID), (2, 20, 5, False, _RAPID), (3, 5, -1, False, _FEED),
          (4, -1, 60, False, _RAPID), (5, 60, 60, True, _RAPID)], None),
        # Es steht schon genau so hoch, wie es zuerst sein will.
        ([(1, 5, 5, True, _RAPID), (2, 5, 5, False, _RAPID), (3, 5, -1, False, _FEED),
          (4, -1, -1, True, _FEED), (5, -1, 90, False, _RAPID), (6, 90, 90, True, _RAPID)], None),
        # Es sticht ein, wo es steht, und fährt später genauso hoch zur Seite.
        ([(1, 5, 5, True, _RAPID), (2, 5, -1, False, _FEED), (3, -1, -1, True, _FEED),
          (4, -1, 5, False, _RAPID), (5, 5, 5, True, _RAPID), (6, 5, 90, False, _RAPID),
          (7, 90, 90, True, _RAPID)], None),
        # Nie eine eigene Höhe: Das Programm verlässt sich ganz auf den Bediener.
        ([(1, 3, 3, True, _FEED), (2, 3, 3, True, _FEED)], None),
        # Am Ende nur noch hoch heißt nicht, dass es so hoch losfahren will.
        ([(1, 5, 5, True, _RAPID), (2, 5, -1, False, _FEED), (3, -1, -1, True, _FEED),
          (4, -1, 80, False, _RAPID)], None),
        # Die Höhe zum Wechseln ist nicht die des Programms.
        ([_CHANGE, (1, 90, 90, True, _RAPID), (2, 90, 5, False, _RAPID)], None),
        ([(1, 5, 5, True, _RAPID), _CHANGE, (2, 90, 90, True, _RAPID)], None),
        ([(1, 5, 5, True, _RAPID), (2, 5, -1, False, _FEED), _CHANGE,
          (3, 90, 90, True, _RAPID), (4, 90, 5, False, _RAPID), (5, 5, 5, True, _RAPID)], None),
        ([(1, 1, 1, True, _RAPID), (2, 1, -1, False, _FEED), _CHANGE,
          (3, 90, 90, True, _RAPID), (4, 90, 5, False, _RAPID), (5, 5, 5, True, _RAPID)], 1),
        # Zuerst an den Platz zum Wechseln, und dabei quer durchs Teil.
        ([(1, -5, -5, True, _RAPID), _CHANGE, (2, 90, 90, True, _RAPID),
          (3, 90, 5, False, _RAPID)], 1),
        # Rundung ist keine Wahl der Höhe.
        ([(1, -5, -5, True, _RAPID), (2, -5, -4.9995, False, _RAPID)], None),
        ([(1, -5, -5, True, _RAPID), (2, -5, -4.9995, False, _RAPID),
          (3, -4.9995, 5, False, _RAPID)], 1),
        ([], None),
    ],
)  # fmt: skip
def test_who_sets_off_sideways_from_below_is_noticed(moves: list[_Move], found: int | None) -> None:
    assert _followed(moves).low_start_line == found


def _followed(moves: list[_Move], *, from_start: tuple[int, ...] = ()) -> Approach:
    """Verfolge die Fahrten. ``from_start`` nennt Zeilen, die ihre Höhe vom Start aus zählen."""
    approach = Approach()
    for move in moves:
        if move is None:
            approach.lift_for_change()
            continue
        line, begins, ends, is_sideways, is_rapid = move
        approach.follow(
            line,
            begins,
            ends,
            is_sideways=is_sideways,
            is_rapid=is_rapid,
            ends_on_top=ends >= _TOP_MM,
            zero_mm=0.0,
            # Wer nur zur Seite fährt, nennt keine Höhe.
            is_own_height=partial(
                bool, line not in from_start and (begins != ends or not is_sideways)
            ),
        )
    return approach


@pytest.mark.parametrize(
    ("moves", "from_start", "found"),
    [
        # G91 G0 Z5 in der Tasche, dann zur Seite: 5 mm höher ist noch immer im Teil.
        ([(1, -10, -5, False, _RAPID), (2, -5, -5, True, _RAPID), (3, -5, 5, False, _RAPID)],
         (1,), 2),
        ([(1, -10, -5, False, _RAPID), (2, -5, 5, False, _RAPID), (3, 5, 5, True, _RAPID)],
         (1,), None),
        # Alles vom Start aus gezählt: Nur der Bediener weiß, ob er hoch genug steht.
        ([(1, 5, 5, True, _RAPID), (2, 5, -1, False, _FEED), (3, -1, -1, True, _FEED),
          (4, -1, 9, False, _RAPID), (5, 9, 9, True, _RAPID)], (2, 4), None),
    ],
    ids=["a small step up", "a step up and an own height", "nothing but steps"],
)  # fmt: skip
def test_a_height_counted_from_the_start_tells_nothing(
    moves: list[_Move], from_start: tuple[int, ...], found: int | None
) -> None:
    """# SAFETY: „G91 G0 Z5“ am Anfang galt als eigene Höhe. Der Fräser zog 45 mm durchs Teil."""
    assert _followed(moves, from_start=from_start).low_start_line == found


@pytest.mark.parametrize(
    ("moves", "found"),
    [
        ([(1, -4, -4, True, _RAPID), (2, -4, 5, False, _RAPID)], 1),
        # Hinab statt zur Seite: In der Bohrung fuhr es im Eilgang ins Volle.
        ([(1, -4, -11, False, _RAPID), (2, -11, 5, False, _RAPID)], 1),
        ([(1, -4, -5, False, _FEED)], 1),
        # Wie hoch es selbst fährt, sagt nichts über das Teil, in dem der Fräser noch steckt.
        ([(1, -4, 5, False, _RAPID), (2, 5, 5, True, _RAPID)], 2),
        ([(1, -4, 5, False, _RAPID), (2, 5, 4, False, _RAPID)], 2),
        ([(1, -4, 100, True, _RAPID), (2, 100, 100, True, _RAPID)], 1),  # schräg nach oben
        # Nur ganz oben ist es sicher heraus.
        ([(1, -4, 100, False, _RAPID), (2, 100, 100, True, _RAPID), (3, 100, 5, False, _RAPID)],
         None),
        ([(1, -4, 5, False, _RAPID), (2, 5, 100, False, _RAPID), (3, 100, 100, True, _RAPID)],
         None),
        ([_CHANGE, (1, 90, 90, True, _RAPID), (2, 90, 5, False, _RAPID)], None),
        ([(1, -4, -4, True, _RAPID), _CHANGE, (2, 90, 90, True, _RAPID)], 1),
        # Wo es schon steht, fährt es nirgends hin.
        ([(1, 5, 5, False, _RAPID)], None),
        ([(1, 5, 4.9995, False, _RAPID)], None),
    ],
    ids=[
        *("sideways", "down in a rapid", "plunges", "own height first", "up and down again"),
        *("slanting to the top", "to the top first", "to the top in two steps"),
        *("tool change first", "tool change too late", "stays", "rounding"),
    ],
)  # fmt: skip
def test_after_a_stop_only_the_way_to_the_top_is_safe(
    moves: list[_Move], found: int | None
) -> None:
    """# SAFETY: Nach einem „Stopp“ steht der Fräser meist im Werkstück, vielleicht in dem eines
    anderen Programms. 15 mm über einem flacheren Teil sind mitten in diesem."""
    assert _followed(moves).low_start_line_after_a_stop == found


@pytest.mark.parametrize(
    ("in_spindle", "text", "found"),
    [
        # Die Spitze steht bei -110, ganz oben bei -50.
        (5, "G43\nG0 X50 Y40\nG0 Z-80\nG1 Z-115 F600\n", 2),
        (5, "G43\nG0 X50 Y40 Z-80\nG1 Z-115 F600\n", 2),
        (5, "G43\nG0 Y40\nG0 Z-80\n", 2),
        (5, "G43\nG0 X50\nG1 Z-115 F600\nG1 X60\nG0 Z-80\nG0 X5\n", 2),
        (5, "G43\nG2 X6 Y5 I0.5 J-0.5 F600\nG0 Z-80\n", 2),
        (5, "G43\nG2 X5 Y6 I3 J0 F600\nG0 Z-80\n", 2),  # Ein voller Kreis endet, wo er beginnt.
        (5, "G43\nG0 Z-80\nG0 X50 Y40\nG1 Z-115 F600\n", None),
        # Vor M6 fährt Z ganz nach oben, auch wenn das Werkzeug schon steckt.
        (5, "T5 M6\nG43\nG0 X50 Y40\nG0 Z-80\nG1 Z-115 F600\n", None),
        (7, "T5 M6\nG43\nG0 X50 Y40\nG0 Z-80\nG1 Z-115 F600\n", None),
        (5, "G43\nG0 X50 Y40\nT7 M6\nG43\nG0 X9\nG0 Z-80\n", 2),
        # Mit dem längeren Werkzeug steht die Achse höher, die Spitze aber tiefer.
        (5, "G43\nG0 X50 Y40\nT7 M6\nG43\nG0 X9\nG0 Z-112\nG1 Z-115 F600\n", None),
        (5, "G43\nG0 X50 Y40\nT7 M6\n", None),
        (5, "G43\nG0 X50 Y40\nG1 Z-115 F600\nT7 M6\nG43\nG0 X9\n", None),
        # Erst das zweite Werkzeug verrät, wie hoch das Programm zur Seite fahren will.
        (5, "G43\nG0 X50 Y40\nG1 Z-115 F600\nT7 M6\nG43\nG0 X9\nG0 Z-80\nG0 X5\n", 2),
        # Eine andere Längenkorrektur bewegt nichts. Danach geht es wirklich hinab.
        (5, "G43\nG0 X50 Y40\nG49\nG1 Z-70 F600\n", None),
        # Ein paar Millimeter höher als jetzt ist keine Höhe, die das Programm kennt.
        (5, "G43\nG91 G0 Z5\nG90 G0 X50 Y40\nG0 Z-80\n", 3),
        (5, "G43\nG91\nG0 Z5\nG0 X50 Y40\nG90\nG0 Z-80\n", 4),
        # Der Nullpunkt ist die Höhe vom Start. Dann ist jede andere von ihr aus gezählt.
        (5, "G43\nG92 Z0\nG0 Z5\nG0 X50 Y40\nG0 Z20\n", None),
        (5, "G43\nG92 Z0\nG0 Z5\nG0 X50 Y40\nG92.1\nG0 Z-80\n", 4),
        # Aus der jetzigen Lage berechnet ist auch keine eigene Höhe.
        (5, "G43\nG0 Z[#5422-100]\nG0 X50 Y40\nG0 Z-80\n", 3),
        # Auch 5 mm höher genullt, zählt noch jede Höhe vom Start aus.
        (5, "G43\nG10 L20 P1 Z0\nG0 Z5\nG10 L20 P1 Z0\nG0 X50 Y40\nG0 Z20\n", None),
        # Oben an einer festen Stelle genullt, nicht mehr.
        (5, "G43\nG92 Z0\nG53 G0 Z-90\nG92 Z0\nG0 X50 Y40\nG0 Z9\n", None),
        # Eine feste Stelle der Maschine hängt nicht vom Start ab.
        (5, "G43\nG53 G0 Z-5\nG0 X50 Y40\nG0 Z-80\n", None),
        # In einem anderen System zählt, was dort jemand gesetzt hat.
        (5, "G43\nG10 L20 P2 Z0\nG0 Z-80\nG0 X50 Y40\n", None),
    ],
)
def test_a_tool_that_is_still_in_the_part(
    tmp_path: Path, in_spindle: int, text: str, found: int | None
) -> None:
    """# SAFETY: So beginnt ein Programm von vorn, nachdem jemand es in der Tasche gestoppt hat."""
    assert _summary(tmp_path, in_spindle, text).low_start_line == found


@pytest.mark.parametrize(
    ("text", "found"),
    [
        # Eine einzige Kontur. Ohne den Abbruch davor verrät nichts, wie hoch das Teil ist.
        ("G43\nG0 X50 Y40\nG1 Z-115 F600\nG1 X60\nG0 Z-80\n", 2),
        ("G43\nG0 Z-80\nG0 X50 Y40\nG1 Z-115 F600\n", 3),
        ("G43\nG53 G0 Z0\nG0 X50 Y40\nG0 Z-80\n", None),
        # Ganz oben steht die Achse. Die Spitze ist noch 50 mm tiefer.
        ("G43\nG0 Z-50\nG0 X50 Y40\n", None),
        ("G43\nG0 Z-51\nG0 X50 Y40\n", 3),
        # Vor M6 fährt Z ganz nach oben. Dann muss das Programm keine Höhe mehr nennen.
        ("T5 M6\nG43\nG91\nG0 X50\n", None),
    ],
    ids=[
        *("a single contour", "own height first", "to the top first", "the axis counts"),
        *("nearly at the top", "tool change first"),
    ],
)
def test_after_a_stop_the_check_is_stricter(tmp_path: Path, text: str, found: int | None) -> None:
    summary = _summary(tmp_path, 5, text)
    assert (summary.low_start_line, summary.low_start_line_after_a_stop) == (None, found)


@pytest.mark.parametrize(
    ("text", "leaves", "last"),
    [
        ("G0 Z-90\nG0 X50\n", -40.0, -40.0),
        # Zuerst über dem einen Teil, dann am anderen. Gefragt wird nach dem ersten, gemerkt das
        # letzte.
        ("G0 X50\nG52 Z-25\nG0 X9\n", -40.0, -65.0),
        ("G52 Z-25\nG0 X50\n", -65.0, -65.0),
        ("G53 G0 Z0\nG0 X50\n", None, -40.0),
        ("G4 P1\n", None, None),  # Es bewegt nichts.
    ],
    ids=["down first", "two parts", "own shift", "to the top first", "nothing moves"],
)
def test_the_check_knows_from_which_height_a_program_counts(
    tmp_path: Path, text: str, leaves: float | None, last: float | None
) -> None:
    """# SAFETY: „G0 Z5“ ist am flachen Teil 40 mm tiefer als am hohen. Steht das Werkzeug noch über
    dem hohen, fährt es hinein (B-130)."""
    summary = _summary(tmp_path, 5, text, offsets=Offsets(2, origin=(0.0, 0.0, -40.0)))
    assert (summary.leaves_at_zero_mm, summary.last_zero_mm) == pytest.approx((leaves, last))


@pytest.mark.parametrize(
    ("in_spindle", "text", "a_little_lower"),
    [
        (5, "G43\nG91\nG0 X50\n", (None, 3)),  # Es nennt nie eine Höhe.
        # Mit dem kürzeren Werkzeug steht die Spitze höher, die Achse aber nicht.
        (7, "G43\nG0 X50 Y40\nT5 M6\nG43\nG0 X9\nG0 Z-60\n", (2, 2)),
    ],
)
def test_who_already_stands_on_top_is_not_asked(
    tmp_path: Path, in_spindle: int, text: str, a_little_lower: tuple[int | None, int | None]
) -> None:
    """Der Dialog rät, Z nach oben zu fahren. Danach stellte er dieselbe Frage noch einmal."""

    def asks(z_mm: float) -> tuple[int | None, int | None]:
        summary = _summary(tmp_path, in_spindle, text, z_mm)
        return summary.low_start_line, summary.low_start_line_after_a_stop

    assert asks(0.0) == asks(-0.004) == (None, None)
    assert asks(-0.5) == a_little_lower


def _summary(
    tmp_path: Path,
    in_spindle: int,
    text: str,
    z_mm: float = -60.0,
    offsets: Offsets | None = None,
) -> Summary:
    """Rechne die Vorschau aus, sonst von einer Stelle in der Tasche, 110 mm unter dem Nullpunkt."""
    tools = (ToolData(5, 50.0, 6.0), ToolData(7, 70.0, 8.0))
    start = StartState(
        position_mm=(5.0, 6.0, z_mm),
        tool=in_spindle,
        spindle=next(tool for tool in tools if tool.number == in_spindle),
        offsets=offsets or Offsets(),
    )
    job = PreviewJob("part.ngc", f"{text}M2\n".encode(), tools=tools, start=start)
    (tmp_path / PROGRAM_FILE).write_bytes(job.program)
    (tmp_path / PARAMETER_FILE).write_bytes(job.parameters)

    return interpret(job, tmp_path, **doubles())[1]
