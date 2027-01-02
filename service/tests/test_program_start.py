"""Startprüfung und Laufkopie am echten LinuxCNC, gemessen am HAL (ADR-0026).

Jeder Test steht für etwas, das LinuxCNC selbst nicht prüft oder erst merkt, wenn es fährt.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from core.simulator import linuxcnc_available
from tests.hal.observer import POSITIONS, Observer
from tests.hal.rig import Rig
from tests.hal.workplace import Workplace, codes
from tests.overwriting import delete_program, replace_program

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]


def _tool(number: int, pocket: int, length_mm: float) -> dict[str, object]:
    return {
        "tool": number,
        "pocket": pocket,
        "type": "end_mill",
        "length_mm": length_mm,
        "diameter_mm": 6.0,
        "comment": "",
    }


# Mit Lücken und nicht nach Taschen geordnet, wie an jeder benutzten Maschine.
TOOLS = [_tool(5, 12, 50.0), _tool(7, 3, 20.0), _tool(9, 1, 0.0)]


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Workplace]:
    directory = tmp_path_factory.mktemp("rig")
    with Rig(repository_root, directory, tools=TOOLS) as rig, Workplace(rig) as workplace:
        yield workplace


@pytest.fixture
def workplace(shared: Workplace) -> Workplace:
    shared.tidy_up()
    shared.accept("tool.table.update", tools=TOOLS)
    return shared


@pytest.fixture
def observer(workplace: Workplace, tmp_path: Path) -> Iterator[Observer]:
    with Observer(tmp_path / "samples.jsonl") as observer:
        yield observer


# ---- Was die Prüfung sagt, das fährt die Maschine ------------------------------------------------


def test_tools_count_by_their_number(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: LinuxCNC zählt sie nach ihrer Zeile in der Tabelle. Die Vorschau verstand das als
    Tasche und rechnete mit fremden Längen (B-72)."""
    workplace.load("T5 M6\nG43\nG0 Z-70\nT7 M6\nG43\nG0 Z-70\nG1 X30 F3000\nM2\n")
    check = workplace.check()

    assert check["tools"] == [{"tool": 5, "length_mm": 50.0}, {"tool": 7, "length_mm": 20.0}]
    assert check["axes"]["z"]["min_mm"] == pytest.approx(-50.0)
    assert codes(check) == []

    assert workplace.start(check)["status"] == "accepted"
    _change_tools(workplace, 5, 7)
    assert workplace.finish() == "finished"
    assert _reached(observer, 2, min) == pytest.approx(-50.0, abs=0.01)


def test_a_missing_g43_after_a_change_is_noticed(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: In LinuxCNC gilt nach dem Wechsel die Länge des vorigen Werkzeugs weiter. T5 ist
    30 mm länger und taucht um so viel zu tief ein."""
    part = "G0 Z-30\nG1 X30\nG0 X5\n"
    workplace.load(f"F3000\nT7 M6\nG43\n{part}T5 M6\n{part}M2\n")
    check = workplace.check()

    (finding,) = check["findings"]
    assert (finding["code"], finding["line"]) == ("tool_length_mismatch", 8)  # schon im Eilgang
    assert "T5" in finding["message"]
    assert workplace.start(check)["reason"] == "confirmation_required"
    assert workplace.start(check, "tool_length_mismatch")["status"] == "accepted"
    _change_tools(workplace, 7, 5)
    assert workplace.finish() == "finished"
    # Beide fahren auf dieselbe Höhe der Achse, obwohl sie verschieden lang sind.
    assert _reached(observer, 2, min) == pytest.approx(-10.0, abs=0.01)


def test_a_length_that_nobody_uses_is_asked_for(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: Z ist mit T5 und eingeschalteter Korrektur gesetzt. Schaltet das Programm sie aus,
    fährt es um die ganze Länge zu tief, und die Prüfung sagte dazu nichts (B-119)."""
    workplace.rig.move("M61 Q5")
    workplace.rig.move("G43 H5")
    workplace.load("G49\nG1 X20 Z-20 F3000\nM2\n")
    check = workplace.check()

    (finding,) = check["findings"]
    assert (finding["code"], finding["line"]) == ("tool_length_unused", 2)
    assert workplace.start(check)["reason"] == "confirmation_required"
    assert workplace.start(check, "tool_length_unused")["status"] == "accepted"
    assert workplace.finish() == "finished"
    # Mit der Korrektur stünde die Achse 50 mm höher.
    assert _reached(observer, 2, min) == pytest.approx(-20.0, abs=0.01)


@pytest.mark.parametrize(
    ("before", "text", "found"),
    [
        # So ist es nach jedem Neustart: LinuxCNC weiß nicht, was steckt, aber der Nullpunkt von
        # gestern gilt noch.
        ("M61 Q0;G49", "G0 Z-5\nG1 X20 Z-10 F600", ("tool_length_unused", 1)),
        ("M61 Q5;G43", "G90 G40 G49 G80\nG0 Z-5\nT5 M6\nG43\nG0 Z-60", ("tool_length_mismatch", 2)),
        ("M61 Q5;G43", "G49\nG0 Z-5\nG0 X0 Y0", ("tool_length_unused", 2)),
        ("M61 Q5;G43", "G0 Z-60\nG49\nG0 Z-5", ("tool_length_mismatch", 3)),
        ("M61 Q5;G49", "G0 Z-5\nG43\nG0 Z-60", ("tool_length_mismatch", 1)),
        # Bohren nennt die Tiefe nur in der ersten Zeile.
        ("M61 Q5;G49", "G81 X20 Y20 Z-9 R-5 F600\nX30\nG80", ("tool_length_unused", 1)),
        # Eine Stelle der Maschine und Schritte hängen nicht von der Länge ab.
        ("M61 Q5;G49", "G53 G0 Z-5\nG91 G0 Z-3\nG0 X4\nG28 Z0\nG90 G0 X0", None),
    ],
    ids=[
        *("after a restart", "G49 before the change", "never G43", "G49 at the end", "only M61"),
        *("a cycle", "nothing depends on it"),
    ],
)
def test_every_height_needs_the_length_of_the_tool(
    workplace: Workplace, before: str, text: str, found: tuple[str, int] | None
) -> None:
    """# SAFETY: Eilgänge zählten nicht, und nach einem Neustart fragte niemand. Gemessen stand die
    Spitze dann bis 60 mm tief im Werkstück."""
    for line in before.split(";"):
        workplace.rig.move(line)
    workplace.load(f"{text}\nM2\n")
    findings = [(finding["code"], finding["line"]) for finding in workplace.check()["findings"]]
    assert findings == ([] if found is None else [found])


def test_a_stopped_run_is_remembered_even_after_loading(workplace: Workplace) -> None:
    """# SAFETY: Eine einzige Kontur verrät nicht, wie hoch das Teil ist. Der Fräser stand noch in
    ihr, und der nächste Start zog ihn im Eilgang quer hindurch."""
    contour = "G0 X20 Y20\nG1 Z-10 F3000\nG1 X90 F600\nG0 Z5\nM2\n"
    workplace.rig.move("M61 Q9")
    workplace.rig.move("G0 X10 Y20 Z-10")
    workplace.accept("wcs.zero_axis", axis="z")
    workplace.rig.move("G0 Z5")
    workplace.load(contour)
    assert codes(workplace.check()) == []
    assert workplace.start(workplace.check())["status"] == "accepted"
    workplace.watch(lambda program: program["line"] == 3, 20.0)
    workplace.accept("program.stop")
    workplace.rig.until("idle")

    # Nur die Spindel lief danach warm. Der Fräser steht noch genauso tief.
    assert workplace.run_to_the_end("M3 S3000\nG4 P0.2\nM5\nM2\n") == "finished"
    # Wie hoch das Programm selbst fährt, hilft nicht: Hier nennt es nur die Tiefe und hebt mit G91.
    in_steps = contour.replace("G0 Z5\n", "G91 G0 Z15\nG90\n")
    for text in (contour.replace("F600", "F900"), in_steps):
        workplace.load(text)
        (finding,) = workplace.check()["findings"]
        assert (finding["code"], finding["line"]) == ("low_start", 1)
        assert "letzte Lauf ist abgebrochen" in finding["message"]

    workplace.rig.move("G0 Z5")
    assert codes(workplace.check()) == ["low_start"]
    workplace.rig.move("G53 G0 Z0")
    assert codes(workplace.check()) == []
    # Von hier aus stellt ihn jemand wieder über das Teil, so wie vor jedem ersten Programm.
    workplace.rig.move("G0 X10 Y20 Z5")
    assert codes(workplace.check()) == []


def test_nobody_drives_into_the_higher_part_beside(workplace: Workplace) -> None:
    """# SAFETY: G54 liegt auf einem hohen Teil, G55 auf einem 40 mm flacheren daneben. Das zweite
    Programm beginnt mit „G0 Z5“ und fährt erst danach zur Seite. Steht das Werkzeug über dem hohen
    oder führt der Weg daran vorbei, führe es hinein, auch wenn Z vorher ganz oben war (B-306)."""
    workplace.accept("tool.table.update", tools=[])  # Er nullt Z mit dem Fräser, der steckt.
    at_the_high, at_the_flat = "G53 G0 X20 Y20", "G53 G0 X150 Y20"
    for wcs, place, height in (("g55", at_the_flat, -80.0), ("g54", at_the_high, -40.0)):
        workplace.rig.move("G53 G0 Z0")
        workplace.rig.move(place)
        workplace.rig.move(f"G53 G0 Z{height}")
        for axis in "xyz":
            workplace.accept("wcs.zero_axis", axis=axis, wcs=wcs)
    workplace.rig.move("G53 G0 Z0")
    high = "G21 G90 G54\nG0 Z5\nG0 X1 Y1\nM3 S9000\nG1 Z-1 F1200\nG1 X20 Y20\nG0 Z5\nM5\nM2\n"
    flat = high.replace("G54", "G55")

    def asks(text: str) -> bool:
        workplace.load(text)
        findings = [f for f in workplace.check()["findings"] if f["code"] == "low_start"]
        assert not findings or "fährt daran vorbei. Es kommt " in findings[0]["message"]
        return bool(findings)

    # Noch lief nichts. Genullt hat er zuletzt am hohen, darüber steht das Werkzeug.
    assert (asks(high), asks(flat)) == (False, True)
    assert workplace.run_to_the_end(high) == "finished"
    # Noch eines für dasselbe Teil beginnt, wo das vorige aufhörte.
    assert (asks(high.replace("X1 ", "X9 ")), asks(flat)) == (False, True)
    # Nur Z hochzufahren, genügt nicht: Es kommt genau dort wieder herunter.
    workplace.rig.move("G53 G0 Z0")
    assert asks(flat)
    # Auch bestätigt und gleich gestoppt, steht es noch dort.
    workplace.load(flat)
    workplace.start(workplace.check(), "low_start")
    workplace.accept("program.stop")
    workplace.rig.move("G53 G0 Z0")
    workplace.rig.move(at_the_high)
    assert asks(flat)
    # Wer zuerst ganz oben über sein eigenes Teil fährt, wird nicht gefragt.
    assert not asks(flat.replace("G0 Z5\nG0 X1 Y1\n", "G53 G0 Z0\nG0 X1 Y1\nG0 Z5\n", 1))
    # Er folgt dem Rat und fährt selbst dorthin.
    workplace.rig.move(at_the_flat)
    workplace.rig.move("G53 G0 X155 Y25")
    assert workplace.run_to_the_end(flat) == "finished"
    # Umgekehrt kommt es gar nicht so tief herunter.
    assert not asks(high)
    # Vom Parkplatz hinter dem hohen aus führt der Weg daran vorbei. Er hat nachgesehen: Es ist weg.
    workplace.rig.move("G53 G0 Z0")
    workplace.rig.move("G53 G0 X0 Y80")
    assert asks(flat)
    assert workplace.run_to_the_end(flat, "low_start") == "finished"
    workplace.rig.move("G53 G0 Z0")
    workplace.rig.move("G53 G0 X0 Y80")
    assert not asks(flat)
    # Bis dort wieder eines steht.
    assert workplace.run_to_the_end(high) == "finished"
    workplace.rig.move("G53 G0 Z0")
    workplace.rig.move("G53 G0 X0 Y80")
    assert asks(flat)


# Links, vorn und oben, in Maschinenkoordinaten. Jedes Teil ist 60 mm breit und 50 mm tief, der
# Tisch liegt bei -120.
HIGH, FLAT, NEAR = (100.0, 100.0, -60.0), (200.0, 100.0, -100.0), (185.0, 100.0, -100.0)
PARKS = "G53 G0 Z0\nG53 G0 X0 Y120\n"


def _mills(wcs: str, travels_mm: float = 5.0, cuts_mm: float = -1.0, tool: int = 5) -> str:
    """So beginnt fast jedes Programm von Hand: erst hinunter, dann zur Seite."""
    return (
        f"G21 G90 {wcs}\nG43 H{tool}\nG0 Z{travels_mm}\nG0 X10 Y15\nG1 Z{cuts_mm} F3000\nG1 X50\n"
        f"G1 Y35\nG0 Z{travels_mm}\n{PARKS}M2\n"
    )


def _put_tip(workplace: Workplace, x: float, y: float, z: float, length_mm: float = 50.0) -> None:
    """Fahre die Spitze von ganz oben dorthin, wie ein Bediener."""
    for place in ("Z0", f"X{x} Y{y}", f"Z{z + length_mm}"):
        workplace.rig.move(f"G53 G0 {place}")


def _zero_on(
    workplace: Workplace, wcs: str, part: tuple[float, float, float], length_mm: float = 50.0
) -> None:
    """Nulle alle drei Achsen an der vorderen linken Ecke eines Teils, obenauf."""
    _put_tip(workplace, *part, length_mm)
    for axis in "xyz":
        workplace.accept("wcs.zero_axis", axis=axis, wcs=wcs)
    workplace.rig.move("G53 G0 Z0")


def _asks_what_stands_there(workplace: Workplace, text: str) -> list[str]:
    """Lade es und nenne die Fragen danach, was auf dem Weg steht."""
    workplace.load(text)
    findings = workplace.check()["findings"]
    return [finding["message"] for finding in findings if finding["code"] == "low_start"]


def _runs(workplace: Workplace, text: str) -> None:
    """Lass es laufen und bestätige alles."""
    workplace.load(text)
    check = workplace.check()
    assert workplace.start(check, *codes(check))["status"] == "accepted"
    assert workplace.finish() == "finished"


def _deepest_over(
    observer: Observer,
    part: tuple[float, float, float],
    length_mm: float = 50.0,
    *,
    since: float = 0.0,
) -> float:
    """Nenne, wie tief die Spitze über diesem Teil wirklich war."""
    time.sleep(0.05)
    x, y, _ = part
    return min(
        sample.pins[POSITIONS[2]] - length_mm
        for sample in observer.samples()
        if sample.time >= since
        and x <= sample.pins[POSITIONS[0]] <= x + 60.0
        and y <= sample.pins[POSITIONS[1]] <= y + 50.0
    )


def test_on_the_way_to_the_second_part_the_first_one_still_stands(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Ein Programm für zwei Teile, erst das hohe in G54, dann „G55“ und „G0 Z5“. Schon
    der erste Lauf fuhr ohne Frage 35 mm tief durch das hohe, das er eben gefräst hatte (B-325)."""
    workplace.accept("tool.set_in_spindle", tool=5)
    _zero_on(workplace, "g54", HIGH)
    _zero_on(workplace, "g55", FLAT)
    high, flat = _mills("G54").removesuffix(f"{PARKS}M2\n"), _mills("G55")
    (question,) = _asks_what_stands_there(workplace, high + flat)
    assert "an dem es davor selbst gefräst hat" in question
    over_first = flat.replace("G0 Z5.0\nG0 X10 Y15\n", "G53 G0 Z0\nG0 X10 Y15\nG0 Z5.0\n", 1)
    assert _asks_what_stands_there(workplace, high + over_first) == []

    _runs(workplace, high + flat)

    assert _deepest_over(observer, HIGH) == pytest.approx(-95.0, abs=0.05)


def test_with_only_g54_the_finished_part_still_stands(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Er benutzt nur G54. Das hohe ist fertig und bleibt stehen, und für das flache
    daneben nullt er neu. Dessen zweites Stück fuhr vom Parkplatz durch das hohe (B-327)."""
    workplace.accept("tool.set_in_spindle", tool=5)
    _zero_on(workplace, "g54", HIGH)
    _runs(workplace, _mills("G54"))
    _zero_on(workplace, "g54", NEAR)
    assert _asks_what_stands_there(workplace, _mills("G54")) == []
    _runs(workplace, _mills("G54"))
    assert _deepest_over(observer, HIGH) == pytest.approx(-61.0, abs=0.05)

    assert len(_asks_what_stands_there(workplace, _mills("G54"))) == 1

    _runs(workplace, _mills("G54"))
    assert _deepest_over(observer, HIGH) == pytest.approx(-95.0, abs=0.05)


def test_who_zeroes_on_the_table_does_not_say_how_high_the_part_is(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Beide Teile zählen in Z vom Tisch, und das flache ist zuerst dran. Der Service
    hielt den Tisch für die Oberseite des hohen, obwohl die Spitze an dessen Kante höher stand
    (B-328)."""
    workplace.accept("tool.set_in_spindle", tool=5)
    for wcs, (x, y, top_mm) in (("g55", FLAT), ("g54", HIGH)):
        for axis, place in (
            ("x", (x - 3.0, y + 20.0, top_mm - 4.0)),
            ("y", (x + 20.0, y - 3.0, top_mm - 4.0)),
            ("z", (x - 10.0, y + 20.0, -120.0)),
        ):
            _put_tip(workplace, *place)
            position_mm = 0.0 if axis == "z" else -3.0
            workplace.accept("wcs.zero_axis", axis=axis, wcs=wcs, position_mm=position_mm)
    workplace.rig.move("G53 G0 Z0")
    flat = _mills("G55", travels_mm=25.0, cuts_mm=19.0)
    assert len(_asks_what_stands_there(workplace, flat)) == 1

    _runs(workplace, flat)

    assert _deepest_over(observer, HIGH) == pytest.approx(-95.0, abs=0.05)


def test_a_free_way_ends_where_a_new_part_stands(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: Er hat bestätigt, dass dort nichts steht, und so war es. Jetzt steht da ein neues,
    hohes Teil: auf dem Tisch genullt und gleich in voller Tiefe umfräst. Wie hoch es ist, zeigt
    kein Schnitt (B-330)."""
    workplace.accept("tool.set_in_spindle", tool=5)
    for number, (x, y, _) in enumerate((HIGH, FLAT), 1):
        workplace.type(f"G10 L2 P{number} X{x} Y{y} Z-120 R0")
    workplace.rig.move("G53 G0 Z0")
    workplace.forget()
    flat = _mills("G55", travels_mm=25.0, cuts_mm=19.0)
    _runs(workplace, _mills("G54", travels_mm=65.0, cuts_mm=59.0))
    assert len(_asks_what_stands_there(workplace, flat)) == 1
    _runs(workplace, flat)
    assert _asks_what_stands_there(workplace, flat) == []
    around = "G0 X-7 Y-3\nG1 Z2 F3000\nG1 X-3\nG1 Y53\nG1 X63\nG1 Y-3\nG1 X-7\nG0 Z65\n"
    _runs(workplace, f"G21 G90 G54\nG43 H5\nG0 Z65\n{around}{PARKS}M2\n")

    assert len(_asks_what_stands_there(workplace, flat)) == 1

    _runs(workplace, flat)
    assert _deepest_over(observer, HIGH) == pytest.approx(-95.0, abs=0.05)


def test_without_a_length_the_next_cutter_may_be_longer(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: T9 steht ohne Länge in der Tabelle. Das hohe Teil ist mit einem 30 mm langen Fräser
    genullt und gefräst. Für das 10 mm flachere daneben steckt unter derselben Nummer ein 50 mm
    langer. Der fuhr 5 mm tief ins hohe (B-331)."""
    workplace.accept("tool.set_in_spindle", tool=9)
    lower = (FLAT[0], FLAT[1], -70.0)
    _zero_on(workplace, "g54", HIGH, length_mm=30.0)
    _runs(workplace, _mills("G54", tool=9))
    _zero_on(workplace, "g55", lower, length_mm=50.0)
    workplace.rig.move("G53 G0 X0 Y120")
    flat = _mills("G55", tool=9)
    assert len(_asks_what_stands_there(workplace, flat)) == 1

    begin = time.monotonic()
    _runs(workplace, flat)

    assert _deepest_over(observer, HIGH, since=begin) == pytest.approx(-65.0, abs=0.05)


def test_nothing_starts_with_a_shift_left_over_from_a_stop(workplace: Workplace) -> None:
    """# SAFETY: LinuxCNC nimmt G52 und G92 nie von selbst zurück. Gestoppt in der dritten Lage,
    fuhr das Programm beim nächsten Mal im Eilgang quer durchs Teil (B-124)."""
    workplace.rig.move("M61 Q9")
    workplace.rig.move("G53 G0 Z0")
    workplace.load("G0 X20 Y20\nG0 Z-5\nG52 Z-8\nG0 Z-5\nG1 X90 F600\nG52 Z0\nM2\n")
    assert codes(workplace.check()) == []
    assert workplace.start(workplace.check())["status"] == "accepted"
    workplace.watch(lambda program: program["line"] == 5, 20.0)
    workplace.accept("program.stop")
    workplace.rig.until("idle")
    workplace.rig.move("G53 G0 Z0")

    check = workplace.check()
    (finding,) = check["findings"]
    assert (finding["code"], finding["severity"], finding["line"]) == ("shift_active", "block", 2)
    assert "um Z -8 mm (G52" in finding["message"] and "G92.1" in finding["message"]
    assert workplace.start(check)["reason"] == "start_blocked"

    workplace.rig.move("G92.1")
    assert codes(workplace.check()) == []


def test_after_zeroing_in_the_program_the_lengths_still_count(workplace: Workplace) -> None:
    """# SAFETY: Ein „G92 Z0“ am Anfang schaltete die Prüfung der Längen für den Rest ab. T5 ist
    30 mm länger als T7 und fuhr im Eilgang unter die Oberseite."""
    for line in ("M61 Q7", "G43", "G0 X5 Y5 Z-60"):
        workplace.rig.move(line)
    text = "G92 Z0\nG0 Z5\nT5 M6\nG0 X20\nG0 Z5\nM2\n"
    for lines, expected in (
        (text, [("tool_length_mismatch", 5), ("zero_from_position", 1)]),
        (text.replace("T5 M6\n", "T5 M6\nG43\n"), [("zero_from_position", 1)]),
    ):
        workplace.load(lines)
        findings = workplace.check()["findings"]
        assert [(found["code"], found["line"]) for found in findings] == expected


def test_a_second_tool_counts_even_if_the_first_has_no_name(workplace: Workplace) -> None:
    """# SAFETY: Steht in der Tabelle keine einzige Länge, fragte nach einem Neustart niemand, wenn
    mitten im Programm ein anderes Werkzeug kam."""
    workplace.accept("tool.table.update", tools=[_tool(9, 1, 0.0)])
    text = "G0 Z-5\nG0 X20\nT9 M6\nG0 X30\nG0 Z-5\nM2\n"
    workplace.load(text)
    assert codes(workplace.check()) == ["tool_length_zero"]
    workplace.load(text.replace("T9 M6\n", ""))
    assert codes(workplace.check()) == []


def test_setting_off_sideways_in_the_depth_is_asked_for(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: So beginnt ein Programm von vorn, nachdem jemand es in der Tasche gestoppt hat. Es
    zog den Fräser im Eilgang durch das Teil, ohne dass die Prüfung etwas sagte (B-121)."""
    path = "G0 X60 Y60\nG0 Z-5\nG1 Z-20 F3000\nM2\n"
    workplace.rig.move("M61 Q9")
    workplace.rig.move("G0 X20 Y20 Z-20")
    workplace.load(path)
    check = workplace.check()
    assert [(found["code"], found["line"]) for found in check["findings"]] == [("low_start", 1)]
    assert workplace.start(check)["reason"] == "confirmation_required"

    # Mit M6 fährt Z zuerst nach oben, auch wenn das Werkzeug schon steckt.
    workplace.load(f"T9 M6\n{path}")
    check = workplace.check()
    assert codes(check) == []
    begin = time.monotonic()
    assert workplace.start(check)["status"] == "accepted"
    assert workplace.finish() == "finished"
    samples = [sample for sample in observer.samples() if sample.time >= begin]
    sideways = next(sample for sample in samples if sample.x > 20.5)
    assert sideways.pins[POSITIONS[2]] == pytest.approx(0.0, abs=0.01)


def test_the_sample_program_of_the_wiki_does_what_it_says(
    repository_root: Path, workplace: Workplace, observer: Observer
) -> None:
    """Wer es abschreibt, soll keine Rückfrage bekommen, die er nicht versteht."""
    wiki = (repository_root / "docs" / "wiki" / "programme.md").read_text(encoding="utf-8")
    text = wiki.partition("```gcode\n")[2].partition("```")[0]
    assert text.count("\n") > 5
    workplace.accept("tool.table.update", tools=[_tool(1, 1, 50.0)])
    workplace.rig.move("G10 L2 P1 X100 Y100 Z-110 R0")
    workplace.forget()
    workplace.load(text)
    check = workplace.check()

    assert codes(check) == []
    assert workplace.start(check)["status"] == "accepted"
    _change_tools(workplace, 1)
    assert workplace.finish() == "finished"
    # 50 mm Werkzeug, Nullpunkt bei -110, 1 mm tief.
    assert _reached(observer, 2, min) == pytest.approx(-61.0, abs=0.01)


@pytest.mark.parametrize(
    ("spindle", "code", "words"),
    [
        # Es steckt noch, steht aber nicht mehr in der Tabelle.
        ("M61 Q5", "tool_missing", "T5 steht nicht"),
        # So ist es nach jedem Neustart, was auch immer wirklich steckt.
        ("M61 Q0", "tool_length_zero", "kein Werkzeug in der Spindel"),
    ],
)
def test_a_tool_nobody_knows_the_length_of(
    workplace: Workplace, spindle: str, code: str, words: str
) -> None:
    """# SAFETY: LinuxCNC rechnet dann mit 0. Die Prüfung meldete nichts, und die Achse fuhr um die
    ganze Werkzeuglänge zu tief."""
    workplace.rig.move(spindle)
    workplace.accept("tool.table.update", tools=TOOLS[1:])
    workplace.load("G43\nG0 X20 Z-50\nG1 X30 F900\nM2\n")
    check = workplace.check()

    assert codes(check) == [code]
    assert words in check["findings"][0]["message"]
    assert workplace.start(check)["reason"] in {"start_blocked", "confirmation_required"}


@pytest.mark.parametrize(
    ("in_spindle", "line", "findings"),
    [
        (9, "G43", ["tool_length_zero"]),
        (9, "G40 G49 G80", []),
        # So ist es nach jedem Neustart. Z ist vielleicht mit einem anderen gesetzt.
        (0, "G40 G49 G80", ["tool_length_zero"]),
        (0, "G43 H7", ["tool_length_mismatch"]),
    ],
)
def test_a_tool_without_a_length_is_no_surprise(
    workplace: Workplace, in_spindle: int, line: str, findings: list[str]
) -> None:
    """# SAFETY: Mit G43 führe es um die fehlende Länge zu tief. LinuxCNC nennt das selbst „G49“."""
    workplace.rig.move(f"M61 Q{in_spindle}")
    workplace.load(f"T9 M6\n{line}\nG1 Z-30 F900\nM2\n")
    check = workplace.check()

    assert codes(check) == findings
    if findings:
        assert workplace.start(check)["reason"] == "confirmation_required"


@pytest.mark.parametrize(
    ("changed_by", "asks"),
    [
        (lambda workplace: workplace.rig.move("G10 L1 P5 X3 Z28"), ["tool_data_differs"]),
        (
            lambda workplace: workplace.accept(
                "tool.table.update", tools=[_tool(5, 12, 28.0), *TOOLS[1:]]
            ),
            [],
        ),
    ],
    ids=["typed line", "tool table"],
)
def test_a_new_length_counts_at_once(
    workplace: Workplace,
    observer: Observer,
    changed_by: Callable[[Workplace], None],
    asks: list[str],
) -> None:
    """# SAFETY: Auch für das Werkzeug, das schon in der Spindel steckt. ``G10 L1`` ändert die
    Länge nur in LinuxCNC, und die Achse stand danach tiefer, als die Prüfung sagte."""
    workplace.accept("tool.table.update", tools=TOOLS)
    workplace.rig.move("M61 Q5")
    changed_by(workplace)
    workplace.load("G43\nG0 X20 Z-60\nM2\n")
    check = workplace.check()

    assert check["tools"] == [{"tool": 5, "length_mm": 28.0}]
    assert codes(check) == asks
    assert workplace.start(check, *asks)["status"] == "accepted"
    assert workplace.finish() == "finished"
    assert _reached(observer, 2, min) == pytest.approx(check["axes"]["z"]["min_mm"], abs=0.01)
    assert _reached(observer, 0, max) == pytest.approx(check["axes"]["x"]["max_mm"], abs=0.01)
    assert check["axes"]["z"]["min_mm"] == pytest.approx(-32.0)


@pytest.mark.parametrize("seconds", [None, 0.0, 0.05], ids=["before", "at once", "later"])
def test_a_stop_while_the_tools_load_leaves_one_truth(
    workplace: Workplace, observer: Observer, seconds: float | None
) -> None:
    """# SAFETY: Der Service hielt die neue Tabelle für abgelehnt, LinuxCNC rechnete schon damit.
    Geprüft war Z -10, gefahren -30.

    ``seconds`` zählt ab dem Augenblick, in dem LinuxCNC lädt. Vorher darf der Stopp das Laden auch
    verhindern. Dann gilt überall die alte Tabelle.
    """

    async def both() -> tuple[dict[str, Any], dict[str, Any]]:
        shorter = [_tool(5, 12, 30.0), *TOOLS[1:]]
        updating = asyncio.create_task(workplace.execute("tool.table.update", tools=shorter))
        await asyncio.sleep(0)
        if seconds is not None:
            async with asyncio.timeout(5.0):
                while workplace.rig.activity == "idle":
                    await asyncio.sleep(0.005)
            await asyncio.sleep(seconds)
        return await workplace.execute("program.stop"), await updating

    stopped, updated = workplace.run(both())

    assert stopped["status"] == "accepted"
    assert updated["status"] == "accepted" or seconds is None, updated
    length_mm = 30.0 if updated["status"] == "accepted" else 50.0
    workplace.load("G53 G0 Z0\nT5 M6\nG43\nG0 Z-60\nM2\n")
    check = workplace.check()
    assert check["tools"] == [{"tool": 5, "length_mm": length_mm}]
    assert workplace.start(check)["status"] == "accepted"
    _change_tools(workplace, 5)
    assert workplace.finish() == "finished"
    assert _reached(observer, 2, min) == pytest.approx(check["axes"]["z"]["min_mm"], abs=0.01)
    assert check["axes"]["z"]["min_mm"] == pytest.approx(length_mm - 60.0)


def test_a_program_that_changes_a_length_has_to_be_confirmed(workplace: Workplace) -> None:
    """# SAFETY: Davon erfährt die Vorschau nichts. Im Versuch lag die Achse 6 mm daneben."""
    workplace.load("G10 L1 P5 Z14\nT5 M6\nG43\nG0 Z-60\nM2\n")
    check = workplace.check()

    assert codes(check) == ["tool_table_changed"]
    assert workplace.start(check)["reason"] == "confirmation_required"


@pytest.mark.parametrize(
    "change", ["G10 L1 P5 Z14", "G10 L10 P5 Z20", "G10 L11 P5 Z20", "G10 L1 P5 R1", "G10 L1 P5 X4"]
)
def test_what_a_program_has_done_to_a_tool_is_asked_for(workplace: Workplace, change: str) -> None:
    """# SAFETY: LinuxCNC nimmt es nie zurück, und die Tabelle zeigt weiter 50 mm. Mit den 14 mm
    fuhr das nächste Programm 36 mm zu tief, ohne eine Frage."""
    text = f"G21 G90\n{change}\nM2\n"
    assert workplace.run_to_the_end(text, "tool_table_changed") == "finished"

    workplace.load("G53 G0 Z0\nT5 M6\nG43\nG0 Z-60\nM2\n")
    check = workplace.check()
    assert codes(check) == ["tool_data_differs"]
    assert workplace.start(check)["reason"] == "confirmation_required"

    workplace.accept("tool.table.update", tools=TOOLS)
    assert codes(workplace.check()) == []


def test_an_offset_to_the_side_outlives_its_program(workplace: Workplace) -> None:
    """# SAFETY: Das nächste Programm fuhr 5 mm neben seiner Bahn. Die Länge passte, und niemand
    fragte."""
    workplace.type("M61 Q5")
    workplace.type("G43 H5")
    assert workplace.run_to_the_end("G43.1 X5 Z50\nM2\n") == "finished"

    workplace.load("G0 X20 Z-60\nM2\n")
    check = workplace.check()
    assert check["axes"]["x"]["max_mm"] == 25.0
    assert codes(check) == ["tool_length_mismatch"]
    assert "X 5 mm" in check["findings"][0]["message"]

    workplace.type("G43 H5")
    check = workplace.check()
    assert (codes(check), check["axes"]["x"]["max_mm"]) == ([], 20.0)


def test_a_program_without_a_speed_takes_the_last_one(workplace: Workplace) -> None:
    """# SAFETY: LinuxCNC behält sie über das Ende hinaus. Der große Fräser liefe so schnell wie der
    kleine davor. Deshalb gilt danach keine mehr, nur noch eine getippte (B-225)."""
    assert workplace.run_to_the_end("M3 S12000\nG4 P0.2\nM2\n") == "finished"
    workplace.load("M3\nG1 X9 F3000\nM2\n")
    assert codes(workplace.check()) == ["spindle_unable"]
    workplace.load("M3\nG4 P0.5\nM2\n")
    workplace.type("S12000")
    check = workplace.check()
    assert codes(check) == ["spindle_speed_unset"]
    assert workplace.start(check)["reason"] == "confirmation_required"

    assert workplace.start(check, "spindle_speed_unset")["status"] == "accepted"
    speeds: set[object] = set()
    while workplace.rig.activity != "idle":
        speeds.add(workplace.rig.machine["spindle"]["rpm_set"])  # type: ignore[index]
        time.sleep(0.02)
    assert speeds == {0.0, 12000.0}


_TWO_TOOLS = "T5 M6\nG43 S900 M3\nG0 Z-70\nG1 X9 F3000\nT7 M6\nG43\nG0 Z-70\nG1 X5\nM3\nG1 X9\n"
_COMPENSATED = (
    "T5 M6\nG43 S900 M3\nG0 Z-70\nG1 X20 Y20 F3000\nG41 X30 Y9\nX60\nY40\nM5\nG0 Z-60\nG40\n"
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (_TWO_TOOLS, [("spindle_off", 8), ("spindle_speed_unset", 9)]),
        # Nur ein Stück gehoben, ist der Fräser vielleicht noch in seiner Nut.
        (
            "G1 X9 F3000\nS900 M3\nG1 Z-9\nG1 X5\nG1 Z-1\nM5\nG1 X9 Y9\n",
            [("spindle_off", 1), ("spindle_off", 7)],
        ),
        ("M3\nS900\nG1 X9 F3000\nS0\n", []),
        ("S900 M3\nG1 X9 F3000\nS0\nG1 X5\n", [("spindle_unable", 4)]),
        # Bis zum S fährt es nur im Eilgang. Darauf wartet LinuxCNC nicht (B-226).
        ("M3\nG0 X9\nS900\nG1 X5 F3000\n", []),
        ("S900 M3\nG[90+6] S200\nG1 X9 F3000\nG97\n", [("spindle_unable", 2)]),
        ("S900 M3\nM19 R0\nG1 X9 F3000\n", [("spindle_unable", 2), ("spindle_off", 3)]),
        # Neben dem Teil im Eilgang so tief hinab, wie es gleich schneidet (B-224).
        ("S900 M3\nT5 M6\nG43\nG0 X5 Y5\nG0 Z-70\nG0 Y30\nG1 X60 F3000\n", [("spindle_off", 7)]),
        (
            "S900 M3\nT5 M6\nG43\nG0 X5 Y5\nG0 Z-70\nG42 G1 X20 Y9 F3000\nX60\nG40 X70\n",
            [("spindle_off", 6)],
        ),
        # Schräg heraus, ein Bogen mit seiner Tiefe in der Mitte, angebohrt (B-235).
        ("G53 G0 Z-70\nG1 Z-76 F900\nG0 X30 Z-60\nM3 S900\nM5\n", [("spindle_off", 2)]),
        (
            "S900 M3\nG53 G0 X10 Z-60\nM5\nG18 G2 X30 I10 F900\nG17\n",
            [("spindle_off", 4)],
        ),
        ("G53 G0 Z-60\nG1 Z-64 F900\nM3 S900\nG1 Z-69\n", [("spindle_off", 2)]),
        # Ganz oben ist nichts.
        ("G53 G0 Z0\nG1 X9 F3000\nM3 S900\nG1 X5\nM5\nG53 G0 Z0\nG1 X9\n", []),
        # T7 liefe so schnell wie T5 (B-237).
        ("T5 M6\nG43 S900 M3\nG1 X9 F3000\nT7 M6\nG43\nM3\nG1 X5\n", [("spindle_speed_unset", 6)]),
        # Mit Radiuskorrektur kommt die letzte Fahrt erst, wenn LinuxCNC das M5 schon gelesen hat.
        (_COMPENSATED, []),
        # In Zeile 960 steht kein G96.
        ("S900 M3 F3000\n" + "G1 X9\nG1 X5\n" * 500, []),
    ],
    ids=[
        "second tool",
        "beginning",
        "S after M3",
        "S0",
        "S after a rapid",
        "G96",
        "M19",
        "beside the part",
        "G42 at depth",
        "slanting out",
        "arc in XZ",
        "drilled first",
        "at the top",
        "speed of the tool before",
        "held back",
        "long",
    ],
)
def test_a_cut_needs_a_spindle_that_turns(
    workplace: Workplace, text: str, expected: list[tuple[str, int]]
) -> None:
    """# SAFETY: Von selbst sagt LinuxCNC nichts dazu. Es schiebt einen stehenden Fräser durch das
    Teil (B-213)."""
    workplace.load(f"{text}M2\n")
    findings = workplace.check()["findings"]
    about_the_spindle = [one for one in findings if one["code"].startswith("spindle")]
    assert [(finding["code"], finding["line"]) for finding in about_the_spindle] == expected


def test_a_value_from_an_earlier_line_has_to_be_confirmed(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Die Vorschau rechnet mit 0, die Maschine mit dem alten Wert."""
    workplace.rig.move("#100=30")
    workplace.load("G0 X#100\nM2\n")
    check = workplace.check()

    assert codes(check) == ["unset_parameter"]
    assert "#100" in check["findings"][0]["message"]
    assert workplace.start(check, "unset_parameter")["status"] == "accepted"
    assert workplace.finish() == "finished"
    # Genau deshalb wird gefragt:
    assert check["axes"]["x"]["max_mm"] == pytest.approx(5.0)
    assert _reached(observer, 0, max) == pytest.approx(30.0, abs=0.01)


def test_the_very_first_move_counts_even_from_zero(workplace: Workplace) -> None:
    """# SAFETY: Die Vorschau stellt vorher selbst die Lage her. Das darf nie die Bewegung des
    Programms verschlucken, auch nicht, wenn schon alles auf null steht."""
    workplace.rig.move("G53 G0 X0 Y0 Z0")
    workplace.load("G0 X450\nG0 X5\nM2\n")
    check = workplace.check()

    (finding,) = check["findings"]
    assert (finding["code"], finding["line"]) == ("travel_exceeded", 1)


def test_a_program_begins_where_the_machine_stands(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Mit einem relativen Weg am Anfang entscheidet allein das (B-72)."""
    workplace.rig.move("G53 G0 X50 Y20 Z-30")
    workplace.load("G91\nG1 X10 F3000\nG1 Z-10\nM2\n")
    check = workplace.check()

    ranges = {axis: (r["min_mm"], r["max_mm"]) for axis, r in check["axes"].items()}
    assert ranges == {"x": (50.0, 60.0), "y": (20.0, 20.0), "z": (-40.0, -30.0)}

    begin = time.monotonic()
    assert workplace.start(check)["status"] == "accepted"
    assert workplace.finish() == "finished"
    assert _reached(observer, 0, max, begin) == pytest.approx(60.0, abs=0.01)
    assert _reached(observer, 2, min, begin) == pytest.approx(-40.0, abs=0.01)


def test_an_arc_beyond_the_travel_never_starts(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: LinuxCNC prüft nur das Ende. Es fuhr los und brach hinter der Grenze ab (B-74)."""
    workplace.load("G53 G0 Z0\nG0 X392 Y100\nG3 X392 Y120 I0 J10 F3000\nM2\n")
    check = workplace.check()

    (finding,) = check["findings"]
    assert (finding["code"], finding["severity"], finding["line"]) == (
        "travel_exceeded",
        "block",
        3,
    )
    assert "bis 402 mm" in finding["message"]
    assert workplace.start(check, "travel_exceeded")["reason"] == "start_blocked"
    time.sleep(0.3)
    assert _reached(observer, 0, max) < 6.0


@pytest.mark.parametrize(
    ("zero_point", "tool_length"),
    # Bei diesen Zahlen fällt die Rundung im letzten Bit nach oben.
    [(-107.39, 33.281), (-79.006, 27.74), (-101.794, 27.037)],
)
def test_the_upper_end_is_reachable_with_every_zero_point(
    workplace: Workplace, observer: Observer, zero_point: float, tool_length: float
) -> None:
    """# SAFETY: So fährt jedes Programm vor dem Werkzeugwechsel frei. Jedes zehnte Zahlenpaar
    ließ LinuxCNC mitten im Programm stehen (B-76)."""
    assert (0.0 - zero_point - tool_length) + zero_point + tool_length > 0
    workplace.rig.move(f"G10 L2 P1 Z{zero_point}")

    outcome = workplace.run_to_the_end(f"G43.1 Z{tool_length}\nG53 G0 Z0\nG0 X20\nG53 G0 Z0\nM2\n")

    assert outcome == "finished"
    assert _reached(observer, 2, max) == pytest.approx(0.0, abs=0.001)
    assert _reached(observer, 0, max) == pytest.approx(20.0, abs=0.01)


# Nach diesen Programmen fragt der Bediener sich, warum das Teil daneben liegt.
@pytest.mark.parametrize("end", ["M2", "M30", "%"])
def test_a_second_start_in_g55_asks_first(
    workplace: Workplace, observer: Observer, end: str
) -> None:
    """# SAFETY: Das Programmende stellt auf G54 zurück. Das zweite Teil entstand daneben (B-75)."""
    workplace.rig.move("G10 L2 P2 X50 Y0 Z0 R0")
    workplace.rig.move("G53 G0 Z0")  # Sonst fragt der Start auch nach der Höhe.
    workplace.forget()
    workplace.accept("wcs.set_active", wcs="g55")
    first = "%\n" if end == "%" else ""
    assert workplace.run_to_the_end(f"{first}G1 X20 F3000\n{end}\n") == "finished"
    assert _reached(observer, 0, max) == pytest.approx(70.0, abs=0.01)
    in_force = workplace.rig.machine["active_wcs"]

    check = workplace.check()

    assert check["origin"]["wcs"] == in_force
    if in_force == "g55":  # Nach „%“ stellt LinuxCNC nichts zurück.
        assert codes(check) == []
        return
    assert codes(check) == ["wcs_changed"]
    assert workplace.start(check)["reason"] == "confirmation_required"
    workplace.accept("wcs.set_active", wcs="g55")
    assert codes(workplace.check()) == []


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("G1 X20\nM2\n", 1),  # ohne Vorschub
        ("G0 X6\nG1 X1 Y\nM2\n", 2),
        ("G0 X6\nX5 X6\nM2\n", 2),
        ("G0 X6\nG0 X#<unknown>\nM2\n", 2),
    ],
)
def test_the_check_finds_the_errors_the_machine_finds(
    workplace: Workplace, text: str, line: int
) -> None:
    workplace.load(text)
    check = workplace.check()

    (finding,) = check["findings"]
    assert (finding["code"], finding["line"]) == ("preview_failed", line)
    assert check["axes"] is None

    workplace.rig.runtime.drain_events()
    response = workplace.start(check, "preview_failed")
    if response["status"] == "accepted":
        assert workplace.finish() == "failed"
    else:
        assert response["reason"] == "not_executed"


@pytest.mark.parametrize("how", ["button", "typed line"])
def test_zero_in_z_with_the_length_of_another_tool(workplace: Workplace, how: str) -> None:
    """# SAFETY: Nach „T7 M6“ ohne G43 gilt noch die Länge von T5. So genullt, fuhr T7 mit „G43 H7“
    um den Unterschied zu tief, hier 30 mm (B-135)."""
    program = "G21 G90\nG43 H7\nG0 Z5\nM2\n"
    for line in ("M61 Q5", "G43 H5", "M61 Q7", "G53 G0 Z-60"):
        workplace.type(line)
    if how == "button":
        refused = workplace.request("wcs.zero_axis", axis="z")
        assert refused["reason"] == "not_executed" and "T7 in der Spindel" in refused["message"]
    else:
        workplace.type("G10 L20 P1 Z0")
        workplace.load(program)
        assert codes(workplace.check()) == ["origin_changed"]
    workplace.type("G43 H7")
    workplace.accept("wcs.zero_axis", axis="z")
    assert workplace.run_to_the_end(program) == "finished"
    # Die Spitze steht 5 mm über der Stelle, an der sie beim Nullen stand.
    position = workplace.rig.machine["position"]
    assert isinstance(position, dict)
    assert position["machine"]["z"] == pytest.approx(-55.0, abs=1e-3)


# ---- Eine veraltete Prüfung startet nichts -------------------------------------------------------


def _second_zero_point(workplace: Workplace) -> None:
    workplace.accept("wcs.zero_axis", axis="z")


def _shorter_tool(workplace: Workplace) -> None:
    tools = [_tool(5, 12, 5.0), *TOOLS[1:]]
    workplace.accept("tool.table.update", tools=tools)


def _off_and_on(workplace: Workplace) -> None:
    workplace.accept("machine.disable")
    workplace.rig.make_ready()


@pytest.mark.parametrize(
    "change",
    [
        lambda workplace: workplace.rig.move("G0 X6"),
        _second_zero_point,
        _shorter_tool,
        _off_and_on,
        lambda workplace: workplace.accept("program.load", name="part.ngc"),
    ],
    ids=["moved", "zeroed", "other tools", "off and on", "loaded again"],
)
def test_an_outdated_check_moves_nothing(
    workplace: Workplace, observer: Observer, change: Callable[[Workplace], None]
) -> None:
    """# SAFETY: Zwischen Prüfung und Start hat jemand etwas getan, vielleicht am Tablet."""
    workplace.load("G1 X100 F3000\nM2\n")
    check = workplace.check()
    change(workplace)
    workplace.rig.until("idle")
    before = observer.wait_for(lambda _sample: True, "die Lage vorher")

    assert workplace.start(check)["reason"] == "check_outdated"

    time.sleep(0.3)
    assert not observer.samples()[-1].moved_since(before)
    # Mit einer neuen Prüfung geht es sofort weiter.
    assert workplace.start(workplace.check())["status"] == "accepted"
    assert workplace.finish() == "finished"


# ---- Laufkopie -----------------------------------------------------------------------------------


def test_what_is_loaded_runs_no_matter_what_becomes_of_the_file(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: LinuxCNC öffnete früher beim Start die geänderte Datei, geprüft und angezeigt war
    die alte (B-36)."""
    workplace.load("G1 X20 F3000\nM2\n")
    replace_program(workplace.store, "part.ngc", "G1 X100 F3000\nM2\n")
    workplace.service.programs.source_changed("part.ngc")
    # Nach dem Original sieht der Service nebenher.
    workplace.rig.wait(lambda: workplace.program["source"] == "changed", "geändert")

    check = workplace.check()
    assert check["axes"]["x"]["max_mm"] == pytest.approx(20.0)
    assert workplace.start(check)["status"] == "accepted"
    delete_program(workplace.store, "part.ngc")
    assert workplace.finish() == "finished"

    # Auch nach dem Löschen läuft es noch einmal.
    assert workplace.start(workplace.check())["status"] == "accepted"
    assert workplace.finish() == "finished"
    workplace.rig.wait(lambda: workplace.program["source"] == "deleted", "gelöscht")
    assert _reached(observer, 0, max) == pytest.approx(20.0, abs=0.01)


@pytest.mark.parametrize("gap", [0.0, 0.03, 0.08])
def test_two_loads_at_once_leave_a_program_that_starts(workplace: Workplace, gap: float) -> None:
    """# SAFETY: Zwei Bediengeräte oder ein prellender Touchscreen. LinuxCNC hatte danach eine Datei
    offen, die es nicht mehr gab: „geladen“, und der Start scheiterte."""
    for name in ("a.ngc", "b.ngc"):
        workplace.store.put(name, "G0 X20\nM2\n")

    async def both() -> list[dict[str, Any]]:
        first = asyncio.create_task(workplace.execute("program.load", name="a.ngc"))
        await asyncio.sleep(gap)
        return await asyncio.gather(first, workplace.execute("program.load", name="b.ngc"))

    assert workplace.run(both())[0]["status"] == "accepted"
    check = workplace.check()
    assert codes(check) == []
    assert workplace.start(check)["status"] == "accepted"
    assert workplace.finish() == "finished"


def test_a_failed_load_leaves_the_checked_program(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: LinuxCNC lässt die neue Datei dabei offen, nennt im Status aber die alte."""
    workplace.load("G1 X20 F3000\nM2\n")
    workplace.store.put("long.ngc", f"({'x' * 300})\nG1 X60 F3000\nM2\n")
    assert workplace.request("program.load", name="long.ngc")["reason"] == "not_executed"

    assert workplace.program["name"] == "part.ngc"
    assert workplace.start(workplace.check())["status"] == "accepted"
    assert workplace.finish() == "finished"
    assert _reached(observer, 0, max) == pytest.approx(20.0, abs=0.01)


# ---- Befehle im Programm -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "line", ["o<$(touch {proof})> call", "o<`touch {proof}`> call", "(LOGOPEN,{proof})"]
)
def test_a_program_never_reaches_beyond_the_machine(
    workplace: Workplace, tmp_path: Path, line: str
) -> None:
    """# SAFETY: LinuxCNC gibt den Namen eines Unterprogramms an eine Shell, schon in der Vorschau
    (B-73). Hochladen lässt sich so etwas nicht mehr, in den Ordner kopieren schon."""
    proof = tmp_path / "proof"
    line = line.format(proof=proof)
    workplace.load("M2\n")
    program = f"G0 X6\n{line}\n(LOG,x)\n(LOGCLOSE)\nM2\n"
    workplace.store.path_for("part.ngc").write_text(program, encoding="utf-8")
    workplace.accept("program.load", name="part.ngc")
    check = workplace.check()

    assert codes(check) == ["unsafe_code"]
    assert check["findings"][0]["line"] == 2
    assert workplace.start(check, "unsafe_code")["reason"] == "start_blocked"
    assert workplace.request("mdi.execute", line=line)["reason"] == "invalid_params"
    time.sleep(0.2)
    assert not proof.exists()


def _reached(
    observer: Observer, axis: int, extreme: Callable[[list[float]], float], since: float = 0.0
) -> float:
    """Nenne den äußersten Ort einer Achse, wie ihn das HAL gesehen hat."""
    time.sleep(0.05)
    samples: list[Any] = [sample for sample in observer.samples() if sample.time >= since]
    return extreme([sample.pins[POSITIONS[axis]] for sample in samples])


def _change_tools(workplace: Workplace, *tools: int) -> None:
    """Bestätige die Werkzeugwechsel eines laufenden Programms in dieser Reihenfolge."""
    for tool in tools:
        workplace.rig.until("tool_change")
        requested = workplace.rig.runtime.tool_change
        assert requested is not None and requested["tool"] == tool
        workplace.rig.accept("tool_change.confirm", **requested)
        workplace.rig.wait(lambda now=requested: workplace.rig.runtime.tool_change != now, "weiter")
