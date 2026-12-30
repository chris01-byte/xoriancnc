"""Fährt ein Programm in das Teil, an dem das Werkzeug zuletzt war? (B-130, B-292, B-297)

Alle Höhen sind die der Spitze. Mit T5, 50 mm lang, steht sie ganz oben auf -50. Das hohe Teil
reicht bis -90, das flache bis -130.
"""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from core.machine.offsets import Offsets
from core.preview.interpreter import interpret
from core.preview.job import PARAMETER_FILE, PROGRAM_FILE, PreviewJob, StartState
from core.tool_data import ToolData
from core.work_place import (
    MOST_ZEROS,
    Area,
    EarlyMove,
    Places,
    Whereabouts,
    WorkPlace,
    after,
    during,
    touching,
    what_may_hit,
    zero_in,
)
from tests.preview_double import doubles

HIGH = Offsets(1, origin=(60.0, 60.0, -90.0))
FLAT = Offsets(2, origin=(200.0, 60.0, -130.0))
OVER_THE_HIGH, OVER_THE_FLAT = (80.0, 60.0), (210.0, 60.0)
DOWN_FIRST = "G43\nG0 Z5\nG0 X0 Y0\nG1 Z-1 F600\nG1 X40\nG0 Z5\n"
"""So schreiben es viele von Hand und auch manche CAM-Programme."""
OVER_FIRST = "G43\nG0 X0 Y0\nG0 Z5\nG1 Z-1 F600\nG1 X40\nG0 Z5\n"
ONE_HOLE = "G43\nG0 Z5\nG0 X10 Y30\nG1 Z-2 F600\nG0 Z20\n"


@pytest.fixture
def follow(tmp_path: Path) -> Follow:
    return Follow(tmp_path)


class Follow:
    """Rechnet die Vorschau eines Programms aus."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def __call__(
        self, text: str, offsets: Offsets = FLAT, *, at: tuple[float, float] = (5.0, 6.0), z=0.0
    ) -> Whereabouts:
        """Es beginnt mit T5 an dieser Stelle, sonst ganz oben."""
        tools = (ToolData(5, 50.0, 6.0), ToolData(7, 70.0, 8.0))
        start = StartState((*at, z), offsets, tool=5, spindle=tools[0])
        job = PreviewJob("part.ngc", f"{text}M2\n".encode(), tools=tools, start=start)
        (self._directory / PROGRAM_FILE).write_bytes(job.program)
        (self._directory / PARAMETER_FILE).write_bytes(job.parameters)
        summary = interpret(job, self._directory, **doubles())[1]
        return type(summary).from_document(json.loads(summary.as_json())).whereabouts


@pytest.mark.parametrize(
    ("text", "z_mm", "line", "lowest_mm"),
    [
        (DOWN_FIRST, 0.0, 2, -125.0),
        (OVER_FIRST, 0.0, None, None),
        ("G43\nG53 G0 Z0\nG0 X0 Y0\nG0 Z5\n", -20.0, None, None),
        # Schräg hinab ist nicht über das Teil und dann hinab.
        ("G43\nG0 X0 Y0 Z5\nG1 Z-1 F600\n", 0.0, 2, -125.0),
        # Nur X genügt nicht. In Y steht es noch, wo das vorige aufhörte.
        ("G43\nG0 X0\nG0 Z5\nG0 Y0\nG0 Z1\n", 0.0, 3, -125.0),
        ("G43\nG0 X0\nG0 Y0\nG0 Z5\n", 0.0, None, None),
        # Der Platz zum Wechseln ist nicht das Teil, und von der Stelle vom Start zu zählen auch
        # nicht.
        ("G43\nG53 G0 X0 Y0\nG0 Z5\nG0 X0 Y0\n", 0.0, 3, -125.0),
        ("G43\nG0 X0 Y0\nG53 G0 X0 Y0\nG0 Z5\nG0 X0 Y0\n", 0.0, 4, -125.0),
        ("G43\nG91\nG0 X9 Y9\nG0 Z-60\n", 0.0, 4, -110.0),
        # Vor M6 fährt Z ganz nach oben.
        ("T7 M6\nG43\nG0 X0 Y0\nG0 Z5\n", 0.0, None, None),
        ("G43\nG0 Z5\nT7 M6\nG43\nG0 X0 Y0\nG0 Z1\n", 0.0, 2, -125.0),
        # Zur Seite, ohne ganz oben zu sein. Nur hinauf ist kein Losfahren.
        ("G43\nG0 X0 Y0\nG0 Z5\n", -20.0, 2, -70.0),
        ("G43\nG0 Z40\nG0 X0 Y0\nG0 Z5\n", -60.0, 3, -90.0),
        # Es schneidet, wo es steht.
        ("G43\nG0 Z5\nG1 Z-3 F600\nG1 X40\n", 0.0, 2, -133.0),
        # Danach zählt nichts mehr.
        ("G43\nG0 X0 Y0\nG0 Z5\nG53 G0 X0 Y0\nG0 Z1\n", 0.0, None, None),
    ],
)
def test_only_who_goes_over_the_own_part_first_comes_down_there(
    follow: Follow, text: str, z_mm: float, line: int | None, lowest_mm: float | None
) -> None:
    found = follow(text, z=z_mm).early
    if line is None:
        assert found == ()
    else:
        (early,) = found
        assert (early.line, early.lowest_mm) == (line, pytest.approx(lowest_mm))
        assert early.zero == (200.0, 60.0, -130.0, 0.0)


def test_who_stands_there_already_has_arrived(follow: Follow) -> None:
    """LinuxCNC fährt dann nirgendwohin. Er steht trotzdem an der Stelle, die das Programm nennt."""
    assert follow("G43\nG0 X0 Y0\nG0 Z5\nG1 Z-9 F600\n", at=(200.0, 60.0)).early == ()
    (early,) = follow("G43\nG0 Z5\nG0 X0 Y0\nG52 Z-20\nG1 Z0 F600\n", at=(200.0, 60.0)).early
    assert (early.line, early.lowest_mm) == (2, -125.0)


def test_each_zero_point_has_its_own_early_move(follow: Follow) -> None:
    """Zwei Schraubstöcke in einem Programm. Das Werkzeug steht am ersten und fräst dort 9 mm tief,
    zum zweiten fährt es darüber hinweg."""
    text = "G43\nG0 Z5\nG1 Z-9 F600\nG0 Z5\nG52 X50\nG0 X0 Y0\nG1 Z-9 F600\n"
    here, beside = follow(text).early
    assert (here.zero, here.line, here.lowest_mm) == ((200.0, 60.0, -130.0, 0.0), 2, -139.0)
    assert (beside.zero, beside.line, beside.lowest_mm) == ((250.0, 60.0, -130.0, 0.0), 6, -125.0)
    work, first = follow(text), zero_in(FLAT)
    assert not _asks(work, (WorkPlace(first, first[2] + 1.0, None),), (5.0, 6.0))


def test_machine_coordinates_belong_to_no_part(follow: Follow) -> None:
    """# SAFETY: Nur Z hochfahren oder das Werkzeug parken lässt es bei dem Teil, an dem es war. Und
    gilt dabei das Nullpunktsystem vom vorigen Teil, ist es trotzdem nicht seins."""
    high = _ran(follow(DOWN_FIRST, HIGH))
    for text in ("G53 G0 Z0\n", "G53 G0 X0 Y0\n", "G53 G0 X0 Y0 Z0\n", "M5\n"):
        work = follow(text, z=-20.0)
        assert (work.zeros, work.ends_at) == ((), ())
        assert after(high, work) == high
        assert after(None, work) is None
    (early,) = follow("G43\nG53 G0 Z-80\nG0 X0 Y0\n", HIGH).early[:1]
    assert (early.zero, early.line, early.lowest_mm) == (None, 2, -130.0)
    assert _asks(follow("G43\nG53 G0 Z-80\nG0 X0 Y0\n", HIGH), high, OVER_THE_HIGH)


def test_counting_from_where_it_stands_tells_no_place(follow: Follow) -> None:
    """Mit G91 zählt es von dort, wo der Bediener das Werkzeug hingestellt hat."""
    work = follow("G43\nG91\nG0 X9 Y9\nG0 Z-60\n")
    assert (work.zeros, work.ends_at) == ((zero_in(FLAT),), ())
    before = _ran(follow(DOWN_FIRST, HIGH))
    assert before is not None
    assert after(before, work) == (*before, work.place(zero_in(FLAT)))


def test_the_last_places_in_x_and_y_say_where_it_ends(follow: Follow) -> None:
    text = "G43\nG0 X0 Y0\nG0 Z5\nG52 X50\nG0 X0\n"
    here, beside = (200.0, 60.0, -130.0, 0.0), (250.0, 60.0, -130.0, 0.0)
    assert follow(text).ends_at == (beside, here)
    assert follow(f"{text}G0 Y0\nG52 X0\nG53 G0 Z0\nG53 G0 X0 Y0\n").ends_at == (beside,)
    assert follow("G43\nG0 X0\n").ends_at == ()


@pytest.mark.parametrize(
    ("text", "free_above_mm", "area"),
    [
        (DOWN_FIRST, -125.0, Area((200.0, 240.0), (60.0, 60.0))),
        (OVER_FIRST, -125.0, Area((200.0, 240.0), (60.0, 60.0))),
        # Erst auf Z15, dann auf Z2: So hoch wollte es über das Teil.
        ("G43\nG0 X0 Y0\nG0 Z15\nG0 Z2\nG0 X5\nG0 Z40\n", -115.0, None),
        # Über eine Spannpratze hinweg. Dort ist erst ab 40 mm sicher Luft.
        ("G43\nG0 X0 Y0\nG0 Z5\nG0 Z40\nG0 X5\n", -90.0, None),
        ("G43\nG0 X0 Y0\nG0 Z5\nG0 Z40\nG0 X5 Z5\n", -90.0, None),
        # Nur ganz oben zur Seite, und neben dem Teil hinab. Es reicht wenigstens bis Z0.
        (
            "G43\nG0 X-9 Y0\nG0 Z-5\nG1 X40 F600\nG53 G0 Z0\n",
            -129.0,
            Area((240.0, 240.0), (60, 60)),
        ),
        ("G43\nG0 X0 Y0\nG53 G0 X0 Y0\n", -129.0, None),
        ("G43\nG0 X0 Y0\nG0 Z5\nG2 X20 Y0 I10 J0 F600\n", -125.0, None),
        # Wo es steht, statt an einer eigenen Stelle.
        ("G43\nG0 Z5\nG1 Z-3 F600\nG1 X40\n", -125.0, None),
        ("G4 P1\n", None, None),
    ],
)
def test_what_a_program_tells_about_its_part(
    follow: Follow, text: str, free_above_mm: float | None, area: Area | None
) -> None:
    work = follow(text)
    assert work.free_above_mm == pytest.approx(free_above_mm)
    if "G2" in text:
        assert work.area is not None
        assert (*work.area.x, *work.area.y) == pytest.approx((200.0, 220.0, 60.0, 70.0), abs=0.3)
    else:
        assert work.area == area


def test_every_zero_point_of_a_program_counts(follow: Follow) -> None:
    text = "G43\nG0 X0 Y0\nG0 Z5\nG52 X50\nG0 X0\nG52 X0\nG0 X0\nG52 Z-3\nG0 X1\n"
    here, shifted, lower = (200.0, 60.0, -130.0, 0.0), (250.0, 60.0, -130.0, 0.0), -133.0
    assert follow(text).zeros == (here, shifted, (200.0, 60.0, lower, 0.0))
    assert follow("G4 P1\n") == Whereabouts()
    many = "".join(f"G52 Z-{step}\nG0 X{step}\n" for step in range(1, 80))
    assert len(follow(f"G43\n{many}").zeros) == MOST_ZEROS


def _ran(work: Whereabouts) -> Places:
    return after(None, work)


def _asks(work: Whereabouts, places: Places, stands_at: tuple[float, float]) -> bool:
    return what_may_hit(work, places, stands_at) is not None


def test_a_flat_part_beside_a_high_one(follow: Follow) -> None:
    """# SAFETY: Das erste endet über dem hohen Teil, vielleicht sogar ganz oben. Das zweite beginnt
    mit „G0 Z5“ und führe dort 35 mm tief hinein, auch wenn Z ganz oben steht."""
    for ending in ("", "G53 G0 Z0\n", "M5\n"):
        places = _ran(follow(DOWN_FIRST + ending, HIGH))
        assert _asks(follow(DOWN_FIRST, FLAT), places, OVER_THE_HIGH)
        assert _asks(follow(f"T5 M6\n{DOWN_FIRST}", FLAT), places, OVER_THE_HIGH)
        assert not _asks(follow(OVER_FIRST, FLAT), places, OVER_THE_HIGH)
        # Er folgt dem Rat, und die Frage kommt nicht noch einmal.
        assert not _asks(follow(DOWN_FIRST, FLAT), places, OVER_THE_FLAT)
        # Vom flachen zum hohen kommt es gar nicht so tief, und am eigenen Teil ist es zu Hause.
        flat = _ran(follow(DOWN_FIRST + ending, FLAT))
        assert not _asks(follow(DOWN_FIRST, HIGH), flat, OVER_THE_FLAT)
        assert not _asks(follow(DOWN_FIRST.replace("Z5", "Z2"), HIGH), places, OVER_THE_HIGH)


def test_two_vices_are_never_quite_the_same_height(follow: Follow) -> None:
    """Bei jedem Start zu fragen, hieße, dass bald niemand mehr liest."""
    places = _ran(follow(DOWN_FIRST, HIGH))
    for lower_mm, asks in ((0.0, False), (0.05, False), (0.4, False), (0.6, True), (3.0, True)):
        beside = replace(FLAT, origin=(200.0, 60.0, -90.0 - lower_mm))
        assert _asks(follow(DOWN_FIRST, beside), places, OVER_THE_HIGH) is asks, lower_mm


def test_both_zero_points_on_the_table(follow: Follow) -> None:
    """# SAFETY: Ein Teil ist 60 mm hoch, das andere 15 mm. Die Nullpunkte liegen gleich hoch."""
    table = -150.0
    high, flat = (replace(one, origin=(*one.origin[:2], table)) for one in (HIGH, FLAT))
    above = "G43\nG0 Z{0}\nG0 X0 Y0\nG1 Z{1} F600\nG1 X40\nG0 Z{0}\n"
    places = _ran(follow(above.format(65, 58), high))
    assert _asks(follow(above.format(20, 13), flat), places, OVER_THE_HIGH)
    assert not _asks(
        follow(above.format(65, 58), high), _ran(follow(above.format(20, 13), flat)), OVER_THE_FLAT
    )


def test_layers_with_a_shift_are_one_part(follow: Follow) -> None:
    layers = "".join(f"G52 Z-{depth}\nG0 X0 Y0\nG1 Z0 F600\nG1 X40\nG0 Z5\n" for depth in range(4))
    text = f"G43\nG0 Z5\n{layers}G52 Z0\nG53 G0 Z0\n"
    assert not _asks(follow(text), _ran(follow(text)), OVER_THE_FLAT)


def test_a_program_that_was_stopped_may_not_have_got_anywhere(follow: Follow) -> None:
    """# SAFETY: Bestätigt, gestartet und im selben Augenblick gestoppt. Es stand noch über dem
    hohen Teil, und beim nächsten Start fragte niemand mehr."""
    high, flat = follow(DOWN_FIRST, HIGH), follow(DOWN_FIRST, FLAT)
    stopped = during(_ran(high), flat)
    assert _asks(flat, stopped, OVER_THE_HIGH)
    assert not _asks(high, stopped, OVER_THE_HIGH)
    # Zu Ende gelaufen, steht es an seinem.
    assert not _asks(flat, after(stopped, flat), OVER_THE_HIGH)
    # Zuletzt fuhr es X vom einen und Y vom anderen Nullpunkt aus an: Dann zählen beide.
    both = replace(flat, ends_at=(zero_in(HIGH), zero_in(FLAT)))
    assert after((), both) == (both.place(zero_in(HIGH)), both.place(zero_in(FLAT)))
    # Läuft nur die Spindel warm, bleibt es, wo es war.
    nothing = follow("G4 P1\n")
    assert after(stopped, nothing) == during(stopped, nothing) == stopped


def test_what_nobody_knows_is_asked(follow: Follow) -> None:
    """Etwa nach einem Update, nach geänderten Achsen oder ohne Vorschau."""
    flat = follow(DOWN_FIRST, FLAT)
    assert during(None, flat) is None
    assert during((), None) is after((), None) is None
    assert _asks(flat, None, OVER_THE_HIGH)
    assert not _asks(flat, None, OVER_THE_FLAT)
    assert not _asks(follow(OVER_FIRST, FLAT), None, OVER_THE_HIGH)
    many = Whereabouts(zeros=tuple((0.0, 0.0, float(z), 0.0) for z in range(MOST_ZEROS)))
    assert during((), many) is None
    places = during((), Whereabouts(zeros=many.zeros[:-1]))
    assert places is not None
    others = tuple((1.0, 0.0, *zero[2:]) for zero in many.zeros[:-1])
    more = during(places, Whereabouts(zeros=others))
    assert more is not None
    assert during(more, Whereabouts(zeros=((2.0, 0.0, 0.0, 0.0), (3.0, 0.0, 0.0, 0.0)))) is None


def test_who_zeroes_stands_at_that_part(follow: Follow) -> None:
    """# SAFETY: Nach einem Fräserwechsel hat er Z an beiden neu genullt, zuletzt am hohen. Seit dem
    Einschalten lief vielleicht noch gar nichts."""
    high, flat = zero_in(HIGH), zero_in(FLAT)
    at_the_high = touching(high, (*OVER_THE_HIGH, high[2]), touches_top=True)
    assert _asks(follow(DOWN_FIRST, FLAT), at_the_high, OVER_THE_HIGH)
    assert not _asks(follow(DOWN_FIRST, HIGH), at_the_high, OVER_THE_HIGH)
    assert not _asks(follow(DOWN_FIRST, FLAT), at_the_high, OVER_THE_FLAT)
    at_the_flat = touching(flat, (*OVER_THE_FLAT, flat[2]), touches_top=True)
    assert not _asks(follow(DOWN_FIRST, HIGH), at_the_flat, OVER_THE_FLAT)
    # Auf einem Endmaß von 10 mm genullt, liegt Z5 am eigenen Teil tiefer als die Spitze eben.
    on_a_gauge = touching(high, (*OVER_THE_HIGH, high[2] + 10.0), touches_top=True)
    assert not _asks(follow(DOWN_FIRST, HIGH), on_a_gauge, OVER_THE_HIGH)
    # An einer Kante steht die Spitze tiefer als die Oberseite. Wie hoch die ist, weiß niemand.
    at_the_edge = touching(flat, (*OVER_THE_FLAT, flat[2] - 5.0), touches_top=False)
    assert _asks(follow(DOWN_FIRST, HIGH), at_the_edge, OVER_THE_FLAT)


def test_the_last_part_in_the_middle_of_this_one(follow: Follow) -> None:
    """# SAFETY: Dieses Programm fräst links und rechts vom hohen Teil. Darüber steht das Werkzeug
    dann zwar in seiner Fläche, aber nicht frei."""
    around = "G43\nG0 Z5\nG0 X0 Y0\nG1 Z-1 F600\nG0 Z5\nG0 X200\nG1 Z-1\n"
    both_sides = follow(around, Offsets(2, origin=(0.0, 60.0, -130.0)))
    assert both_sides.area == Area((0.0, 200.0), (60.0, 60.0))
    assert _asks(both_sides, _ran(follow(DOWN_FIRST, HIGH)), OVER_THE_HIGH)
    # Fräste das vorige nirgends, weiß niemand, wo sein Teil steht.
    somewhere = (WorkPlace(zero_in(HIGH), -85.0, None),)
    assert _asks(both_sides, somewhere, (0.0, 60.0))


def test_over_his_zero_point_he_has_followed_the_advice(follow: Follow) -> None:
    """Sein Programm bohrt nur ein Loch, und er fährt nach X0 Y0. Fragte es dann noch einmal, wäre
    der Rat falsch."""
    hole, places = follow(ONE_HOLE, FLAT), _ran(follow(DOWN_FIRST, HIGH))
    assert hole.area == Area((210.0, 210.0), (90.0, 90.0))
    for x, y, asks in (
        (200.0, 60.0, False),
        (210.0, 90.0, False),
        (204.0, 80.0, False),
        (196.0, 94.0, False),  # So genau fährt niemand von Hand.
        (194.0, 60.0, True),
        (204.0, 96.0, True),
    ):
        assert _asks(hole, places, (x, y)) is asks, (x, y)
        assert _asks(hole, None, (x, y)) is asks, (x, y)


def test_a_plate_is_larger_than_the_hole_in_it(follow: Follow) -> None:
    """# SAFETY: In die hohe Platte war nur ein Loch zu bohren. Ein Stück daneben steht das Werkzeug
    immer noch über ihr, und dieses Programm fräst links und rechts davon."""
    around = "G43\nG0 Z5\nG0 X0 Y0\nG1 Z-1 F600\nG0 Z5\nG0 X200\nG1 Z-1\n"
    both_sides = follow(around, Offsets(2, origin=(0.0, 60.0, -130.0)))
    places = _ran(follow(ONE_HOLE, HIGH))
    for x, asks in ((40.0, False), (56.0, True), (65.0, True), (74.0, True), (90.0, False)):
        assert _asks(both_sides, places, (x, 62.0)) is asks, x


def test_a_turned_or_shifted_zero_point_is_another_one(follow: Follow) -> None:
    shifted = replace(FLAT, g92=(0.0, 0.0, -3.0))
    assert zero_in(shifted) == (200.0, 60.0, -133.0, 0.0)
    places = _ran(follow(DOWN_FIRST, HIGH))
    assert places is not None
    for other in ((60.0, 60.0, -90.0, 5.0), (60.0, 60.0, -90.0, 0.0)):
        early = EarlyMove(other, 2, -200.0)
        turned = other[3] != 0.0
        assert _asks(Whereabouts(early=(early,)), places, OVER_THE_HIGH) is turned


def test_it_survives_on_the_disk(follow: Follow) -> None:
    for place in (*(_ran(follow(DOWN_FIRST)) or ()), WorkPlace(zero_in(HIGH))):
        assert WorkPlace.from_document(json.loads(json.dumps(asdict(place)))) == place
    early = (EarlyMove(zero_in(HIGH), 3, -7.0), EarlyMove(None, 5, -9.0))
    area = Area((1.0, 2.0), (3.0, 4.0))
    work = Whereabouts((zero_in(HIGH),), (zero_in(FLAT),), -5.0, area, early)
    for one in (work, Whereabouts()):
        assert Whereabouts.from_document(json.loads(json.dumps(asdict(one)))) == one
