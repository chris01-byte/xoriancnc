"""Was Programme, ein Stopp und Zeilen in MDI an Nullpunkten hinterlassen, am echten LinuxCNC.

Jeder dieser Abläufe endete einmal damit, dass das nächste Programm ohne eine Frage an der falschen
Stelle fuhr (B-124, ADR-0037).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from core.machine.offsets import Offsets
from core.simulator import linuxcnc_available
from core.zero_points import Known, ZeroPoints
from tests.fakes import let_him_know
from tests.hal.observer import POSITIONS, Observer
from tests.hal.rig import Rig
from tests.hal.workplace import Workplace, codes

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

DRILL = "G21 G90\nG53 G0 Z0\nG0 X10 Y30\nG0 Z5\nG1 Z-2 F1200\nG0 Z20\nM2\n"
"""Es bohrt bei X10 Y30 und beginnt, wie es das Wiki rät. Dann fragt der Start nach der Höhe nur,
wenn gleich daneben jemand etwas angetastet hat."""
DRILL_AS_USUAL = "G21 G90\nG0 Z5\nG0 X10 Y30\nG1 Z-2 F1200\nG0 Z20\nM2\n"
"""So schreiben es viele von Hand."""
_PART = "G0 Z5\nG0 X10 Y10\nG1 Z-1 F1200\nG1 X40\nG0 Z5\n"
TWO_PARTS = f"G21 G90\nG52 X0 Y0\n{_PART}G52 X60\n{_PART}G52 X0\nG0 Z20\nM2\n"
ZEROES_ITSELF = DRILL.replace("G53", "G92 X0 Y0 Z0\nG53")
"""Dieses nimmt als Nullpunkt, wo das Werkzeug beim Start steht."""


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Workplace]:
    with Rig(repository_root, tmp_path_factory.mktemp("rig")) as rig, Workplace(rig) as workplace:
        yield workplace


@pytest.fixture
def workplace(shared: Workplace) -> Workplace:
    """Die Nullpunkte G54 und G55 liegen frei im Raum, und der Bediener kennt sie."""
    shared.tidy_up()
    # Knapp unter ganz oben, damit Z wenig zu fahren hat.
    for line in ("G10 L2 P1 X100 Y100 Z-25 R0", "G10 L2 P2 X200 Y100 Z-25 R0", "G53 G0 X100 Y100"):
        shared.type(line)
    shared.forget()
    return shared


@pytest.fixture
def observer(workplace: Workplace, tmp_path: Path) -> Iterator[Observer]:
    with Observer(tmp_path / "samples.jsonl") as observer:
        yield observer


def _stop_in(workplace: Workplace, text: str, line: int, *confirmed: str) -> None:
    """Starte ein Programm und halte in dieser Zeile an. Danach steht Z wieder ganz oben."""
    workplace.load(text)
    check = workplace.check()
    assert codes(check) == list(confirmed)
    assert workplace.start(check, *confirmed)["status"] == "accepted"
    workplace.watch(lambda program: program["line"] == line, 30.0)
    workplace.accept("program.stop")
    workplace.rig.until("idle")
    workplace.type("G53 G0 Z0")


def _drills_at(workplace: Workplace, observer: Observer, *confirmed: str) -> tuple[float, float]:
    """Lass das geladene Programm laufen und miss, wo es am tiefsten war."""
    since = time.monotonic()
    assert workplace.start(workplace.check(), *confirmed)["status"] == "accepted"
    assert workplace.finish() == "finished"
    time.sleep(0.1)
    places = [
        tuple(sample.pins[pin] for pin in POSITIONS)
        for sample in observer.samples()
        if sample.time >= since
    ]
    x, y, _ = min(places, key=lambda place: place[2])
    return round(x, 2), round(y, 2)


def _sets_zero_at(workplace: Workplace, x: float, y: float, z: float, line: str = "") -> None:
    """Fahre an die Ecke des Teils und nulle dort, mit den Knöpfen oder mit dieser Zeile. Danach
    steht Z wieder ganz oben."""
    workplace.type(f"G53 G0 X{x} Y{y}")
    workplace.type(f"G53 G0 Z{z}")
    if line:
        workplace.type(line)
    for axis in () if line else "xyz":
        workplace.accept("wcs.zero_axis", axis=axis)
    workplace.type("G53 G0 Z0")


def _finding(workplace: Workplace, code: str, *before: str) -> dict[str, Any]:
    """Nenne diesen Befund. Davor steht im Dialog nichts anderes als ``before``."""
    check = workplace.check()
    assert codes(check) == [*before, code], [finding["message"] for finding in check["findings"]]
    finding = check["findings"][-1]
    assert isinstance(finding, dict)
    return finding


# ---- Programme starten nur ohne Verschiebung ----------------------------------------------------


@pytest.mark.parametrize("system", ["", " G54", " G55"])
def test_no_program_starts_with_a_shift_left_over(
    workplace: Workplace, observer: Observer, system: str
) -> None:
    """# SAFETY: In der zweiten Hälfte gestoppt, gilt „G52 X60“ weiter, und in jedem System. Das
    nächste Programm fuhr 60 mm daneben ins Teil."""
    _stop_in(workplace, TWO_PARTS, 13)
    workplace.load(DRILL.replace("G90", f"G90{system}"))
    finding = _finding(workplace, "shift_active")
    assert (finding["severity"], finding["line"]) == ("block", 3)
    assert "Es gilt eine Verschiebung um X 60 mm (G52 oder G92)" in finding["message"]
    assert workplace.start(workplace.check())["reason"] == "start_blocked"
    # Er tut, was der Dialog rät, und dann fragt niemand mehr.
    workplace.type("G92.1")
    assert _drills_at(workplace, observer) == (210.0 if "55" in system else 110.0, 130.0)


def test_a_shift_from_the_end_of_a_program_blocks_the_next(workplace: Workplace) -> None:
    """# SAFETY: Auch ``M2`` nimmt G92 nicht zurück. Ganz ohne Stopp blieb Z 5 mm zu tief."""
    text = "G21 G90\nG92 X0 Y0 Z0\nG0 X10\nG0 X0\nM2\n"
    for _ in range(2):  # Dasselbe noch einmal setzt seine eigene und darf es.
        workplace.type("G53 G0 Z-30")
        assert workplace.run_to_the_end(text, "zero_from_position") == "finished"
    workplace.type("G53 G0 Z0")
    workplace.load(DRILL)
    assert "um Z -5 mm (G52 oder G92)" in _finding(workplace, "shift_active")["message"]


def test_a_shift_taken_back_in_one_axis_still_holds_in_the_other(workplace: Workplace) -> None:
    """# SAFETY: „G52 X0 Y30“ für das zweite Teil, und mit „G52 X0“ nimmt er es zurück. Y blieb
    verschoben, und es bohrte noch einmal im zweiten, ohne eine Frage (B-170)."""
    for line in ("G52 X0 Y30", "G52 X0"):
        workplace.type(line)
        workplace.load(DRILL)
        assert "um Y 30 mm (G52 oder G92)" in _finding(workplace, "shift_active")["message"]
    # Ebenso, wenn erst das Programm X zurücknimmt.
    workplace.load(DRILL.replace("G53", "G52 X0\nG53"))
    _finding(workplace, "shift_active")


@pytest.mark.parametrize("line", ["G92.1", "G92.2", "G52 X0 Y0 Z0"])
def test_a_program_that_takes_the_shift_back_itself_may_start(
    workplace: Workplace, observer: Observer, line: str
) -> None:
    """Dann bohrt es, wo es soll. Der Dialog sagt es nur dazu."""
    assert workplace.run_to_the_end("G21 G90 G54\nG52 X60 Z4\nG1 X0 F1200\nM2\n") == "finished"
    workplace.load(DRILL.replace("G53", f"{line}\nG53"))
    finding = _finding(workplace, "shift_ignored")
    assert (finding["severity"], finding["line"]) == ("note", None)
    assert finding["message"] == (
        "Es gilt eine Verschiebung um X 60 mm, Z 4 mm (G52 oder G92). Dieses Programm fährt ohne "
        "sie, und kein anderes startet mit ihr."
    )
    assert _drills_at(workplace, observer) == (110.0, 130.0)
    workplace.load(DRILL)
    assert _drills_at(workplace, observer) == (110.0, 130.0)


@pytest.mark.parametrize("by", ["program", "typed lines"])
def test_a_suspended_shift_may_not_come_back(workplace: Workplace, by: str) -> None:
    """# SAFETY: Auf dem Bildschirm steht davon nichts, und „G92.3“ holt sie zurück."""
    if by == "program":
        assert workplace.run_to_the_end("G21 G90\nG52 X7\nG92.2\nG0 X10\nM2\n") == "finished"
    for line in () if by == "program" else ("G52 X7", "G92.2"):
        workplace.type(line)
    workplace.load(DRILL)
    assert codes(workplace.check()) == ([] if by == "program" else ["shift_changed"])
    workplace.load(DRILL.replace("G53", "G92.3\nG53"))
    message = _finding(workplace, "shift_active")["message"]
    assert "um X 7 mm ist mit G92.2 nur ausgesetzt, und G92.3 im Programm holt sie" in message


def test_who_zeroes_with_g92_is_led_to_the_buttons(
    workplace: Workplace, observer: Observer
) -> None:
    """So nullen manche an anderen Steuerungen. Wer tut, was der Dialog rät, wird nicht noch einmal
    gefragt."""
    _sets_zero_at(workplace, 150, 100, -20, "G92 X0 Y0 Z0")
    workplace.load(DRILL)
    message = _finding(workplace, "shift_active")["message"]
    assert "In MDI G92.1 eingeben und neu prüfen. Wer mit G92 genullt hat, in MDI oder" in message
    workplace.type("G92.1")
    message = _finding(workplace, "shift_changed")["message"]
    assert "Liegt das Teil dort nicht, ihn neu setzen und neu prüfen." in message
    _sets_zero_at(workplace, 150, 100, -20)
    assert _drills_at(workplace, observer) == (160.0, 130.0)


def test_the_button_takes_a_shift_back_and_sets_zero_right_here(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: „G10 L20“ rechnet die Verschiebung ein. Das nächste Programm nahm sie zurück und
    fräste um genau so viel daneben, 60 mm vom Rohteil."""
    _stop_in(workplace, TWO_PARTS, 13)
    workplace.type("G53 G0 X150 Y120")
    for axis in "xy":
        workplace.accept("wcs.zero_axis", axis=axis)
    basis = workplace.rig.runtime.basis()
    assert workplace.rig.machine["position"]["work"]["x"] == pytest.approx(0.0, abs=1e-3)  # type: ignore[index]
    assert basis.zero[5221] == pytest.approx(150.0, abs=1e-3)
    assert not basis.zero.is_shifted
    workplace.load(DRILL)
    assert _drills_at(workplace, observer) == (160.0, 150.0)


# ---- Programme, die selbst nullen ----------------------------------------------------------------


@pytest.mark.parametrize("who_tidies_up", ["the program", "the next one", "the operator"])
def test_a_program_that_zeroes_itself_does_so_only_for_itself(
    workplace: Workplace, observer: Observer, who_tidies_up: str
) -> None:
    """# SAFETY: Das Schruppen nullt selbst am Teil von heute. Das Schlichten tut es nicht und fuhr
    ohne eine Frage vom Nullpunkt von gestern aus, 50 mm daneben und 5 mm zu tief (B-178)."""
    text = ZEROES_ITSELF
    if who_tidies_up == "the program":
        text = text.replace("M2", "G92.1\nM2")
    for _ in range(2):  # Sich selbst fragt es nach nichts.
        workplace.type("G53 G0 X150 Y110")
        workplace.type("G53 G0 Z-20")
        workplace.load(text)
        assert _drills_at(workplace, observer, "zero_from_position") == (160.0, 140.0)
    workplace.type("G53 G0 Z0")
    workplace.load(DRILL)
    if who_tidies_up == "the next one":
        workplace.load(DRILL.replace("G90", "G90 G92.1"))
    elif who_tidies_up == "the operator":
        _finding(workplace, "shift_active")
        workplace.type("G92.1")
    check = workplace.check()
    is_by_the_next = who_tidies_up == "the next one"
    assert codes(check) == ["shift_changed", *(["shift_ignored"] if is_by_the_next else [])]
    assert "eine Verschiebung um X 50 mm, Y 10 mm, Z 5 mm" in check["findings"][0]["message"]
    assert check["origin"]["position"] == {"x": 100.0, "y": 100.0, "z": -25.0}
    assert _drills_at(workplace, observer, "shift_changed") == (110.0, 130.0)
    assert set(codes(workplace.check())) <= {"shift_ignored"}


def test_a_program_that_measures_its_own_zero_point_counts_too(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Es tastet in Schritten an, nullt dort mit G92 und räumt auf. Das nächste bohrte
    ohne Frage beim Nullpunkt von gestern, 5 mm zu tief (B-183). Einen Taster gibt es hier nicht:
    Mit G38.3 geht es dann dort weiter, wo die Suche endet."""
    measures = "G53 G0 Z0\nG0 X0 Y0\nG0 Z5\nG91 G38.3 Z-4 F900\nG90 G92 Z0\nG0 Z5"
    text = DRILL.replace("G53 G0 Z0", measures).replace("M2", "G92.1\nM2")
    assert workplace.run_to_the_end(text, "probing") == "finished"
    workplace.load(DRILL)
    finding = _finding(workplace, "shift_changed")
    assert "eine Verschiebung" in finding["message"] and " um Z" not in finding["message"]
    assert _drills_at(workplace, observer, "shift_changed") == (110.0, 130.0)


def test_a_file_that_only_shifts_counts_like_a_typed_line(workplace: Workplace) -> None:
    """# SAFETY: Seine Datei für das zweite Teil enthält nur „G52 X60“. Danach nullt er mit den
    Knöpfen am ersten, oder das nächste Programm hat „G92.1“ im Kopf, und er rechnet weiter mit der
    Verschiebung (B-178)."""
    assert workplace.run_to_the_end("G21 G90\nG52 X60\nM2\n") == "finished"
    _sets_zero_at(workplace, 105, 102, -24)
    workplace.load(DRILL)
    assert "um X 60 mm" in _finding(workplace, "shift_changed")["message"]
    # Ebenso am Ende eines Programms für das erste Teil, auch wenn es danach noch hochfährt (B-184).
    text = DRILL.replace("G0 Z20", "G52 X60\nG0 Z20")
    assert workplace.run_to_the_end(text, "shift_changed") == "finished"
    workplace.load(DRILL.replace("G90", "G90 G92.1"))
    assert codes(workplace.check()) == ["shift_changed", "shift_ignored"]


# ---- Was jemand in MDI eingibt -------------------------------------------------------------------


def test_every_typed_shift_is_one_question_in_each_system(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: „G52 X60 Z4“ für das zweite Teil, und mit „G92.1“ räumt er oder ein Kollege ein
    altes G92 auf. Damit ist auch das G52 weg, und es bohrte noch einmal im ersten (B-165)."""
    for line in ("G52 X60 Z4", "G92.1"):
        workplace.type(line)
    for system, x in (("G54", 110.0), ("G55", 210.0)):
        workplace.load(DRILL.replace("G90", f"G90 {system}"))
        message = _finding(workplace, "shift_changed")["message"]
        assert "Programm ist eine Verschiebung um X 60 mm, Z 4 mm gesetzt oder zurück" in message
        assert f"Programme fahren hier immer ohne, dieses vom Nullpunkt {system} aus." in message
        assert _drills_at(workplace, observer, "shift_changed") == (x, 130.0)
        assert _drills_at(workplace, observer) == (x, 130.0)


def test_a_button_does_not_hide_a_typed_shift(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: „G52 X60 Z4“ für das zweite Teil, und dann nullt er am ersten. Der Knopf nimmt die
    Verschiebung zurück, und er rechnet weiter mit ihr (B-171)."""
    workplace.type("G52 X60 Z4")
    _sets_zero_at(workplace, 105, 102, -24)
    workplace.load(DRILL)
    message = _finding(workplace, "shift_changed")["message"]
    assert "eine Verschiebung um X 60 mm, Z 4 mm gesetzt oder zurückgenommen" in message
    assert _drills_at(workplace, observer, "shift_changed") == (115.0, 132.0)
    assert codes(workplace.check()) == []


@pytest.mark.parametrize("line", ["G52 X0 Y0 Z0", "G92.1"])
def test_tidying_up_after_a_program_is_a_question(workplace: Workplace, line: str) -> None:
    """# SAFETY: Das Programm nullt selbst mit G92 am Teil, und nach M2 gilt das weiter. Jemand
    räumt in MDI auf, und das nächste bohrte still beim alten Nullpunkt (B-172)."""
    workplace.type("G53 G0 X150 Y110")
    text = "G21 G90\nG92 X0 Y0\nG0 X5\nG0 X0\nM2\n"
    assert workplace.run_to_the_end(text, "zero_from_position") == "finished"
    workplace.type(line)
    workplace.load(DRILL)
    message = _finding(workplace, "shift_changed")["message"]
    assert "eine Verschiebung um X 50 mm, Y 10 mm gesetzt oder zurückgenommen" in message


@pytest.mark.parametrize(
    ("line", "words"),
    [
        # An anderen Steuerungen zählt das nach „G91“ dazu. LinuxCNC setzt die Zahl.
        (
            "G91 G10 L2 P1 Y-0.2",
            "G54 ist verstellt: Y um -100,2 mm. Zuletzt geändert mit der Zeile „G91 G10 L2 P1",
        ),
        ("G10 L2 P1 X100", "G54 liegt in X, wo er zuletzt genullt oder gefräst wurde."),
        ("G10 L20 P1 Z25", "G54 liegt in Z, wo er zuletzt genullt oder gefräst wurde."),
        ("G10 L2 P0 X145", "X um 45 mm. Zuletzt geändert mit der Zeile „G10 L2 P0 X145“ in MDI."),
    ],
)
def test_every_typed_number_is_one_question(
    workplace: Workplace, observer: Observer, line: str, words: str
) -> None:
    """# SAFETY: Er meint „2 mm weiter“, und G54 liegt danach 100 mm daneben. Es galt als bekannt,
    weil er es selbst eingegeben hat (B-173)."""
    workplace.type("G53 G0 Z0")
    workplace.type(line)
    workplace.load(DRILL)
    assert words in _finding(workplace, "origin_changed")["message"]
    _drills_at(workplace, observer, "origin_changed")
    assert codes(workplace.check()) == []
    # „P0“ mit L2 ist an anderen Steuerungen der Versatz für alle Systeme.
    workplace.load(DRILL.replace("G90", "G90 G55"))
    assert ("origin_changed" in codes(workplace.check())) is ("P0" in line)


def test_who_always_types_p1_is_asked_in_the_system_he_works_in(workplace: Workplace) -> None:
    """# SAFETY: G55 ist gewählt. Er tippt an den Kanten wie immer „P1“, also G54, und nullt Z mit
    dem Knopf. Das Programm für G55 bohrte ohne eine Frage am alten X und Y von G55 (B-180)."""
    workplace.accept("wcs.set_active", wcs="g55")
    workplace.type("G53 G0 X230 Y140")
    workplace.type("G53 G0 Z-20")
    workplace.type("G10 L20 P1 X-3 Y-3")
    workplace.accept("wcs.zero_axis", axis="z")
    for system in ("G55", "G54"):
        workplace.load(DRILL.replace("G90", f"G90 {system}"))
        assert "origin_changed" in codes(workplace.check())


def test_what_is_zeroed_in_mdi_under_a_shift_is_unclear(workplace: Workplace) -> None:
    """# SAFETY: „G52 X60“ gilt noch aus einem Programm, das er gestoppt hat. Er nullt das neue Teil
    in MDI, und „G92.1“ schiebt die Null um 60 mm. Im Dialog stand nur „X um -10 mm“ (B-181)."""
    _stop_in(workplace, TWO_PARTS, 13)
    workplace.type("G53 G0 X150 Y110")
    workplace.type("G10 L20 P1 X0 Y0")
    workplace.load(DRILL)
    message = _finding(workplace, "shift_active")["message"]
    assert "in MDI oder mit einem Programm, oder seither mit G10 L20, nullt danach noch" in message
    workplace.type("G92.1")
    message = _finding(workplace, "origin_changed")["message"]
    assert "Ob der Nullpunkt G54 in X stimmt, ist unklar: Beim Nullen galt eine Vers" in message
    assert "G54 ist verstellt: Y um 10 mm." in message


def test_a_subroutine_called_in_mdi_counts_like_a_shift(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: „M98 P100“ ruft das Unterprogramm auf, das hinter dem M2 des geladenen Programms
    steht. Was es verschiebt oder zurücknimmt, sieht man der Zeile nicht an (B-166)."""
    workplace.load(DRILL + "O100\nG52 X60 Z4\nG52 X0 Z0\nM99\n")
    workplace.type("M98 P100")
    message = _finding(workplace, "shift_changed")["message"]
    assert "Vielleicht hat jemand in MDI oder ein Programm eine Verschiebung gesetzt" in message
    assert _drills_at(workplace, observer, "shift_changed") == (110.0, 130.0)
    assert codes(workplace.check()) == []


def test_a_line_stopped_before_it_took_effect_is_a_question(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Ein Programm hat „G52 X60“ stehen lassen. Er nimmt es zurück und drückt in der
    Pause der Zeile „Stopp“. Die Verschiebung gilt weiter und zählte als bekannt (B-152)."""
    assert workplace.run_to_the_end("G21 G90 G54\nG52 X60\nM2\n") == "finished"
    _types_and_stops(workplace, "G4 P1 G92.1")
    workplace.load(DRILL)
    assert "um X 60 mm (G52 oder G92)" in _finding(workplace, "shift_active")["message"]
    workplace.type("G4 P1 G92.1")
    assert "um X 60 mm gesetzt" in _finding(workplace, "shift_changed")["message"]
    assert _drills_at(workplace, observer, "shift_changed") == (110.0, 130.0)


@pytest.mark.parametrize(
    ("how", "line", "holds"),
    [("fails", "G55 G0 X9999", 2), ("stops", "G55 G1 X60 F600", 2), ("stops", "G4 P1 G55", 1)],
    ids=["fails at the limit", "stopped on its way", "stopped before"],
)
def test_a_choice_that_was_interrupted_may_mean_either_system(
    workplace: Workplace, observer: Observer, how: str, line: str, holds: int
) -> None:
    """# SAFETY: „G55 G1 X60“, und er stoppt die Fahrt. G55 gilt da schon. Ein Programm, das selbst
    keines wählt, bohrte dort ohne ein Wort, auch wenn er meint, „Stopp“ nehme die ganze Zeile
    zurück (B-177). Gestoppt, bevor sie dazu kommt, gilt es dagegen nicht."""
    if how == "stops":
        _types_and_stops(workplace, line)
    else:
        workplace.request("mdi.execute", line=line)
        workplace.rig.until("idle")
    assert workplace.rig.runtime.basis().zero.system == holds
    workplace.type("G53 G0 Z0")
    workplace.load(DRILL)
    now, other = ("G55", "G54") if holds == 2 else ("G54", "G55")
    message = _finding(workplace, "wcs_changed")["message"]
    assert f"Jetzt gilt {now}, nicht {other}. Beim Wechseln gab es eine Fehlerm" in message
    workplace.accept("wcs.set_active", wcs="g54")
    assert _drills_at(workplace, observer) == (110.0, 130.0)


def _types_and_stops(workplace: Workplace, line: str) -> None:
    """Gib eine Zeile ein, die eine Weile braucht, und drücke derweil „Stopp“."""
    workplace.accept("mdi.execute", line=line)
    time.sleep(0.3)
    workplace.accept("program.stop")
    workplace.rig.until("idle")


def test_a_refused_command_from_a_second_window_forgets_nothing(workplace: Workplace) -> None:
    """# SAFETY: In einem Fenster tippt er „G52 X60“, und im zweiten drückt gleich danach jemand
    „G54“. Das lehnte LinuxCNC ab, und die Verschiebung war vergessen (B-151)."""

    async def at_once(pause: float) -> list[dict[str, Any]]:
        async def second() -> dict[str, Any]:
            await asyncio.sleep(pause)
            return await workplace.execute("wcs.set_active", wcs="g54")

        first = workplace.execute("mdi.execute", line="G52 X60")
        return list(await asyncio.gather(first, second()))

    refused = 0
    for pause in (0.0, 0.02, 0.04, 0.06, 0.12):
        workplace.type("G92.1")
        workplace.forget()
        first, second = workplace.run(at_once(pause))
        workplace.rig.until("idle")
        assert first["status"] == "accepted"
        refused += second.get("reason") == "busy"
        workplace.load(DRILL)
        _finding(workplace, "shift_active")
        workplace.load(DRILL.replace("G53", "G52 X0\nG53"))
        assert codes(workplace.check()) == ["shift_changed", "shift_ignored"]
    assert refused


def test_measuring_in_a_spare_system_is_no_question(
    workplace: Workplace, observer: Observer
) -> None:
    """So ging es, bevor es „Strecke messen“ gab: ein System wählen, das sonst niemand benutzt, dort
    nullen, wegfahren, ablesen, das eigene wieder wählen.

    # SAFETY: Neben seinem eigenen Teil hat er dabei vielleicht ein neues angetastet, und wie hoch
    das ist, weiß niemand.
    """
    workplace.load(DRILL)
    for x, asked in ((250.0, []), (150.0, ["low_start"])):
        workplace.accept("wcs.set_active", wcs="g59.3")
        workplace.type(f"G53 G0 X{x}")
        workplace.accept("wcs.zero_axis", axis="x")
        workplace.type(f"G53 G0 X{x + 25}")
        here = workplace.rig.machine["position"]["work"]
        assert here["x"] == pytest.approx(25.0)  # type: ignore[index]
        workplace.accept("wcs.set_active", wcs="g54")
        assert codes(workplace.check()) == asked
        assert _drills_at(workplace, observer, *asked) == (110.0, 130.0)


# ---- Was jemand gesehen hat ----------------------------------------------------------------------


MOVES_G54 = "G21 G90 G54\nG10 L2 P1 X120 Z-29\nM2\n"
"""Es lässt G54 20 mm weiter und 4 mm tiefer stehen."""


def test_a_program_that_he_has_stopped_is_asked_about_again(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Er bestätigt den verstellten Nullpunkt, das Werkzeug fährt woandershin als gedacht,
    und er drückt „Stopp“. Beim nächsten Start fuhr es ohne ein Wort wieder dorthin (B-169)."""
    assert workplace.run_to_the_end(MOVES_G54) == "finished"
    workplace.load(DRILL)
    first = _finding(workplace, "origin_changed")
    _stop_in(workplace, DRILL, 5, "origin_changed")
    assert _finding(workplace, "origin_changed")["message"] == first["message"]
    assert _drills_at(workplace, observer, "origin_changed") == (130.0, 130.0)
    assert codes(workplace.check()) == []


def test_stopped_before_the_second_vice_he_has_not_seen_it(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Ein Programm hat G55 verstellt. Er bestätigt es für eines, das erst in G54 fräst
    und dann in G55, und stoppt schon in G54. Das nächste für G55 bohrte dort still 45 mm daneben
    (B-169)."""
    assert workplace.run_to_the_end("G21 G90\nG10 L2 P2 X245\nG53 G0 Z0\nM2\n") == "finished"
    both = DRILL.replace("M2\n", DRILL.replace("G90", "G90 G55"))
    _stop_in(workplace, both, 5, "origin_changed")
    workplace.load(DRILL.replace("G90", "G90 G55"))
    message = _finding(workplace, "origin_changed")["message"]
    assert "Der Nullpunkt G55 ist verstellt: X um 45 mm. Zuletzt geändert vom Programm" in message
    assert _drills_at(workplace, observer, "origin_changed") == (255.0, 130.0)
    assert codes(workplace.check()) == []


UP_FIRST = DRILL.replace("G53 G0 Z0", "G0 Z20\nG55")
"""Es fährt noch in G54 nach oben und arbeitet dann in G55."""
UP_WITH_G1 = UP_FIRST.replace("G0 Z20", "G1 Z20 F2000", 1)
COMES_DOWN = UP_FIRST.replace("G0 Z20", "G0 X5 Y5\nG0 Z18\nG1 Z12 F2000", 1)
"""Es nähert sich in G54 in zwei Schritten, bleibt aber über dem Teil (B-175)."""
PARKS = DRILL.replace("G90", "G90 G55").replace("M2", "G54\nG0 X0 Y0\nM2")
PARKS_WITH_G1 = PARKS.replace("G0 X0 Y0", "G1 X0 Y0 F5000")
PASSES = pytest.mark.parametrize("text", [UP_FIRST, UP_WITH_G1, COMES_DOWN, PARKS, PARKS_WITH_G1])


@PASSES
@pytest.mark.parametrize("what", ["shift", "origin"])
def test_where_a_program_does_not_cut_he_has_seen_nothing(
    workplace: Workplace, observer: Observer, text: str, what: str
) -> None:
    """# SAFETY: Ein Programm hat G54 verstellt, oder jemand hat eine Verschiebung eingegeben und
    zurückgenommen. Er bestätigt eines für G55, das in G54 nur hochfährt oder dort parkt. Danach
    lief das für G54 still 20 mm daneben und 4 mm zu tief (B-167)."""
    if what == "origin":
        assert workplace.run_to_the_end(MOVES_G54) == "finished"
    for line in ("G52 X20 Z-4", "G92.1") if what == "shift" else ():
        workplace.type(line)
    code, x = f"{what}_changed", 110.0 if what == "shift" else 130.0
    workplace.load(text)
    message = _finding(workplace, code)["message"]
    assert "In G54 fährt dieses Programm vielleicht nur, ohne zu fräsen. Deshalb kann" in message
    assert _drills_at(workplace, observer, code) == (210.0, 130.0)
    workplace.load(DRILL.replace("G90", "G90 G54"))
    assert "vielleicht nur, ohne zu fräsen" not in _finding(workplace, code)["message"]
    assert _drills_at(workplace, observer, code) == (x, 130.0)
    assert codes(workplace.check()) == []


@PASSES
def test_who_zeroes_the_wrong_vice_is_asked_even_if_the_program_passes_there(
    workplace: Workplace, observer: Observer, text: str
) -> None:
    """# SAFETY: Er arbeitet in G55, und M2 hat auf G54 zurückgestellt. Am neuen Teil drückt er X, Y
    und Z auf 0. Weil das Programm in G54 auch einmal fährt, fragte niemand, und es bohrte beim
    alten Nullpunkt (B-167)."""
    workplace.accept("wcs.set_active", wcs="g55")
    workplace.load(text)
    asked = ("wcs_changed",) if text in {UP_FIRST, UP_WITH_G1, COMES_DOWN} else ()
    assert _drills_at(workplace, observer, *asked) == (210.0, 130.0)
    _sets_zero_at(workplace, 215, 112, -20)
    # Wo er eben Z genullt hat, steht ein Teil, und von G55 aus kommt es dort zu tief herunter.
    message = _finding(workplace, "wcs_changed", "low_start")["message"]
    assert "Das Programm arbeitet in G55, von Hand gewählt oder gesetzt ist zuletzt G54." in message
    assert "Ist G54 nur aus Versehen neu gesetzt, stimmt auch G54 nicht mehr." in message


def test_where_a_confirmed_program_does_not_go_he_has_seen_nothing(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Ein Programm hat G54 in X und Z verstellt. Das erste, das er danach bestätigt,
    fährt nur Y und Z. Danach galt auch X als gesehen (B-162)."""
    assert workplace.run_to_the_end(MOVES_G54) == "finished"
    workplace.load(DRILL.replace("X10 Y30", "Y30"))
    assert _drills_at(workplace, observer, "origin_changed")[1] == 130.0
    workplace.load(DRILL)
    message = _finding(workplace, "origin_changed")["message"]
    assert "G54 ist verstellt: X um 20 mm. Zuletzt geändert vom Programm „part.ngc“" in message


def _blind(text: str, system: str) -> str:
    """Dasselbe in diesem System, nur mit einer Zeile, die für die Vorschau zu lang ist."""
    return text.replace("G0 Z5\n", f"{system} G0 Z[5{'+0' * 119}]\n", 1)


def test_without_a_preview_nothing_counts_as_seen(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: Ein Programm hat G54 verstellt. Er bestätigt eines ohne Vorschau, und das arbeitet
    in G55. Danach bohrte das nächste in G54 still daneben (B-163)."""
    assert workplace.run_to_the_end(MOVES_G54) == "finished"
    asked = ("preview_failed", "origin_changed")
    for _ in range(2):
        workplace.load(_blind(DRILL_AS_USUAL, "G55"))
        assert codes(workplace.check()) == [*asked]
        assert _drills_at(workplace, observer, *asked) == (210.0, 130.0)
    workplace.load(DRILL)
    # Gelesen hat er davon zweimal, gesehen hat er es nicht. Also steht es wieder da.
    message = _finding(workplace, "origin_changed")["message"]
    assert "Der Nullpunkt G54 ist verstellt: X um 20 mm, Z um -4 mm." in message
    # Und ob es eine Verschiebung selbst zurücknimmt, weiß ohne Vorschau niemand.
    workplace.type("G52 X60")
    workplace.load(_blind(DRILL_AS_USUAL, "G92.1 G55"))
    assert codes(workplace.check()) == ["shift_active", "preview_failed"]


def test_without_a_note_every_system_is_one_question(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Nach einem Update zählt die alte Notiz vielleicht nicht mehr. Danach galt auch als
    bekannt, was ein Programm verstellt hatte (B-164)."""
    moves = "G21 G90\nG10 L2 P1 X145\nG53 G0 Z0\nM2\n"
    assert workplace.run_to_the_end(moves) == "finished"
    runtime = workplace.rig.runtime
    let_him_know(runtime.zero_points, Known.forgotten(runtime.basis().zero))
    both = ("shift_changed", "origin_changed")
    for system, x in (("G54", 155.0), ("G55", 210.0)):
        workplace.load(DRILL.replace("G90", f"G90 {system}"))
        found = {one["code"]: one["message"] for one in workplace.check()["findings"]}
        assert [*found] == [*both]
        assert f"Ob der Nullpunkt {system} in X, Y und Z stimmt" in found["origin_changed"]
        assert all("etwa nach einem Update" in message for message in found.values())
        assert _drills_at(workplace, observer, *both) == (x, 130.0)
        assert codes(workplace.check()) == []


# ---- Nullpunkte, Drehung und feste Stellen -------------------------------------------------------


@pytest.mark.parametrize(
    ("moves", "words"),
    [
        ("G10 L2 P1 X160", "X um 60 mm"),
        ("G10 L2 P1 R60", "gedreht um 60°"),
        ("G10 L20 P1 X0", "X um"),
        ("G10 L2 P2 Z-35", "G55 ist verstellt: Z um -10 mm"),
    ],
)
@pytest.mark.parametrize("ends", ["stopped", "finished"])
def test_a_zero_point_moved_by_a_program_is_asked_for(
    workplace: Workplace, moves: str, words: str, ends: str
) -> None:
    """# SAFETY: Das bleibt nach dem Stopp und nach dem Ende. Das nächste Programm lief daneben."""
    text = f"G21 G90\nG0 X10\n{moves}\nG1 X20 F600\nG0 X30\nM2\n"
    if ends == "stopped":
        _stop_in(workplace, text, 4)
    else:
        assert workplace.run_to_the_end(text) == "finished"
    workplace.load(DRILL.replace("G90", "G90 G55") if "P2" in moves else DRILL)
    finding = _finding(workplace, "origin_changed")
    assert words in finding["message"]
    assert finding["line"] == (4 if "Z" in moves else 3)


def test_the_way_back_from_a_rotation_works_as_the_dialog_says(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Wer gedreht nullt, liegt danach daneben, sobald die Drehung weg ist."""
    _stop_in(workplace, "G21 G90\nG10 L2 P1 R30\nG1 X20 F600\nM2\n", 3)
    workplace.type("G53 G0 X150 Y120")
    workplace.accept("wcs.zero_axis", axis="x")
    workplace.load(DRILL)
    message = _finding(workplace, "origin_changed")["message"]
    assert "gedreht um 30°" in message and "in MDI G10 L2 P1 R0 eingeben (das dreht ihn" in message
    workplace.type("G10 L2 P1 R0")
    assert codes(workplace.check()) == ["origin_changed"]
    for axis in "xy":
        workplace.accept("wcs.zero_axis", axis=axis)
    assert _drills_at(workplace, observer) == (160.0, 150.0)


def test_a_rotation_turns_relative_moves_as_well(workplace: Workplace) -> None:
    """# SAFETY: „G91“ braucht keinen Nullpunkt, aber gedreht fährt auch das schräg (B-138)."""
    _stop_in(workplace, "G21 G90\nG10 L2 P1 R30\nG1 X20 F600\nM2\n", 3)
    workplace.load("G21 G91\nG1 X40 F1200\nG90\nM2\n")
    assert "gedreht um 30°" in _finding(workplace, "origin_changed")["message"]


def test_a_fixed_place_moved_by_a_program_is_asked_for(workplace: Workplace) -> None:
    """# SAFETY: Mit „G91 G28 Z0“ hebt fast jedes Programm ab. Danach führe es damit hinab."""
    lifts = "G21 G90\nG91 G28 Z0\nG90\nM2\n"
    workplace.type("G53 G0 Z0")
    workplace.type("G28.1")
    workplace.load(lifts)
    assert codes(workplace.check()) == []
    assert workplace.run_to_the_end("G21 G90\nG53 G0 Z-20\nG28.1\nG53 G0 Z0\nM2\n") == "finished"
    workplace.load(lifts)
    finding = _finding(workplace, "origin_changed")
    assert finding["line"] == 2 and "Z um -20 mm" in finding["message"]
    workplace.type("G28.1")
    assert codes(workplace.check()) == []


def test_in_a_rotated_system_a_button_sets_only_its_axis(workplace: Workplace) -> None:
    """# SAFETY: Beide Zahlen ändern sich, wenn er X nullt. Richtig ist danach nur die gedrehte
    X-Achse, und was ein Programm in Y verstellt hat, bleibt eine Frage (B-149)."""
    workplace.type("G10 L2 P1 R30")
    workplace.forget()
    assert workplace.run_to_the_end("G21 G90\nG10 L2 P1 Y110\nM2\n") == "finished"
    workplace.type("G53 G0 X130 Y140")
    workplace.accept("wcs.zero_axis", axis="x")
    runtime = workplace.rig.runtime
    real, known = runtime.basis().zero, runtime.zero_points.known
    assert known is not None
    off = [
        there - here for there, here in zip(real.zero_of(1), known.points.zero_of(1), strict=True)
    ]
    # 10 mm in Y der Maschine sind 5 mm in X und 8,66 mm in Y des Teils.
    turned = Offsets(rotation_deg=-30.0, g92=(off[0], off[1], off[2])).zero_point
    assert turned == pytest.approx((0.0, 8.660, 0.0), abs=0.002)
    workplace.load("G21 G90\nG0 Z5\nG0 Y30\nM2\n")
    _finding(workplace, "origin_changed")


def test_nobody_zeroes_with_an_offset_to_the_side(workplace: Workplace) -> None:
    """# SAFETY: „G43.1 X5“ bleibt nach dem Programm. Damit X genullt, bohrte das nächste mit
    „G43 H1“ 5 mm daneben (B-147)."""
    workplace.load("G21 G90\nG43.1 X5\nG0 X0\nM2\n")
    check = workplace.check()
    assert workplace.start(check, *codes(check))["status"] == "accepted"
    assert workplace.finish() == "finished"
    refused = workplace.request("wcs.zero_axis", axis="x")
    assert refused["status"] == "rejected" and "Versatz zur Seite: X 5 mm" in refused["message"]
    workplace.type("G49")
    workplace.accept("wcs.zero_axis", axis="x")


def test_even_a_start_that_fails_has_moved_zero_points(workplace: Workplace) -> None:
    """# SAFETY: LinuxCNC las bis zum Fehler und behielt, was dort stand. Der Start galt als
    abgelehnt, gefahren ist nichts, und G55 lag 37 mm daneben."""
    workplace.load("G21 G90\nG1 X60 F6000\nG10 L2 P2 X237\nG1 X70 F0\nG1 X80\nM2\n")
    check = workplace.check()
    assert codes(check) == ["preview_failed"]
    if workplace.start(check, "preview_failed")["status"] == "accepted":
        # Auf einem langsamen Rechner meldet LinuxCNC den Fehler erst, wenn es schon fährt.
        assert workplace.finish() == "failed"
    workplace.type("G53 G0 Z0")
    workplace.load(DRILL.replace("G90", "G90 G55"))
    assert "X um 37 mm" in _finding(workplace, "origin_changed")["message"]


# ---- Das Nullpunktsystem -------------------------------------------------------------------------


def test_a_system_chosen_by_a_program_is_not_the_one_to_expect(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Es wählt G55 und wird gestoppt. Das nächste wählt keines und liefe dort weiter."""
    in_g55 = "G21 G90 G55\nG0 Z5\nG1 X60 F1200\nM2\n"
    for _ in range(2):
        _stop_in(workplace, in_g55, 3)
    workplace.load(DRILL)
    assert "jetzt gilt G55" in _finding(workplace, "wcs_changed")["message"]
    workplace.accept("wcs.set_active", wcs="g54")
    assert _drills_at(workplace, observer) == (110.0, 130.0)


def test_who_zeroes_in_g55_is_asked_by_a_program_for_g54(workplace: Workplace) -> None:
    """Zwei Schraubstöcke: gefragt wird einmal, danach nie mehr."""
    g54 = DRILL.replace("G90", "G90 G54")
    workplace.accept("wcs.set_active", wcs="g55")
    workplace.type("G53 G0 X210 Y100")
    workplace.accept("wcs.zero_axis", axis="x")
    workplace.type("G53 G0 Z0")
    workplace.load(g54)
    assert (
        "von Hand gewählt oder gesetzt ist zuletzt G55"
        in (_finding(workplace, "wcs_changed")["message"])
    )
    assert workplace.run_to_the_end(g54, "wcs_changed") == "finished"
    for system in ("G55", "G54", "G54", "G55"):
        text = DRILL_AS_USUAL.replace("G90", f"G90 {system}")
        assert workplace.run_to_the_end(text) == "finished"


@pytest.mark.parametrize("zero", ["G92 X0 Y0 Z0", "G10 L20 P0 X0 Y0 Z0"])
def test_zeroing_before_the_choice_of_a_system_depends_on_the_last_one(
    workplace: Workplace, zero: str
) -> None:
    """# SAFETY: Nach einem Stopp in G55 misst G92 von dort aus. Dann wählt das Programm G54 und
    fährt um den Abstand der beiden daneben (B-138)."""
    workplace.type("G10 L2 P2 X200 Y100 Z-35")
    workplace.forget()
    text = f"{zero}\nG90 G21 G54\nG0 Z5\nG92.1\nM2\n"
    workplace.load(text)
    assert codes(workplace.check()) == ["zero_from_position"]
    _stop_in(workplace, "G21 G90 G55\nG0 Z5\nG1 X60 F1200\nM2\n", 3)
    workplace.type("G53 G0 Z-20")
    workplace.load(text)
    assert codes(workplace.check()) == ["zero_from_position", "wcs_changed"]


def test_a_zero_point_typed_for_another_system_than_the_chosen_one(workplace: Workplace) -> None:
    """# SAFETY: G55 gewählt und „G10 L20 P1“ getippt: Das Programm bohrte beim alten Nullpunkt."""
    workplace.accept("wcs.set_active", wcs="g55")
    workplace.type("G53 G0 X230 Y140")
    workplace.type("G10 L20 P1 X0 Y0")
    workplace.load(DRILL)
    check = workplace.check()
    assert codes(check) == ["origin_changed", "wcs_changed"]
    message = check["findings"][1]["message"]
    assert "arbeitet in G55, von Hand gewählt oder gesetzt ist zuletzt G54" in message


def test_two_vices_zeroed_before_every_run_are_no_question(workplace: Workplace) -> None:
    both = "G21 G90 G54\nG0 Z5\nG0 X10 Y10\nG55\nG0 X10 Y10\nG53 G0 Z0\nM2\n"
    for place in (105, 106):
        for system, x in (("g54", place), ("g55", place + 100)):
            workplace.accept("wcs.set_active", wcs=system)
            workplace.type(f"G53 G0 X{x} Y110")
            workplace.type("G53 G0 Z-25")
            for axis in "xyz":
                workplace.accept("wcs.zero_axis", axis=axis)
            workplace.type("G53 G0 Z0")
        assert workplace.run_to_the_end(both) == "finished"


# ---- Losfahren -----------------------------------------------------------------------------------


def test_after_a_stop_only_the_top_is_high_enough(workplace: Workplace) -> None:
    """# SAFETY: 15 mm über dem flachen Teil in G55 sind 25 mm tief in dem hohen, in dem der Fräser
    noch steckt."""
    workplace.type("G10 L2 P2 X200 Y100 Z-65")
    workplace.forget()
    workplace.load("G21 G90 G54\nG0 Z5\nG1 X60 F600\nM2\n")
    assert workplace.start(workplace.check())["status"] == "accepted"
    workplace.watch(lambda program: program["line"] == 3)
    workplace.accept("program.stop")
    workplace.rig.until("idle")
    # Dieses fragt nichts, denn es fährt nicht zur Seite. Danach steckt der Fräser noch (B-137).
    assert workplace.run_to_the_end("G21 G91\nG0 Z1\nG90\nM2\n") == "finished"
    for text in ("G21 G90 G55\nG0 Z15\nG0 X10\nM2\n", "G21 G90 G54\nG0 Z8\nG0 X10\nM2\n"):
        workplace.load(text)
        finding = _finding(workplace, "low_start")
        assert finding["line"] == (2 if "G55" in text else 3)
        assert "Z ganz nach oben" in finding["message"]
    workplace.load("G21 G90 G55\nG53 G0 Z0\nG0 X10 Y0\nG0 Z5\nG1 Z-1 F600\nG0 Z5\nM2\n")
    assert codes(workplace.check()) == []


# ---- Jeden Tag -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        DRILL_AS_USUAL,
        DRILL_AS_USUAL.replace("G90", "G90 G54 G17 G40 G49 G80"),
        f"G21 G90\nG91 G28 Z0\nG90\nG54\n{DRILL_AS_USUAL}",
        DRILL_AS_USUAL.replace("M2", "G53 G0 Z0\nG53 G0 X5 Y5\nM30"),
        TWO_PARTS,
        "%\nG21 G90 G92.1\nG0 Z5\nG0 X10 Y30\nG81 Z-2 R1 F1200\nX20\nG80\nG0 Z20\n%\n",
    ],
    ids=["plain", "header", "g28 first", "park", "two parts", "percent"],
)
def test_ordinary_work_is_no_question(workplace: Workplace, text: str) -> None:
    """Eine Frage, die jeden Tag kommt, liest bald niemand mehr."""
    _sets_zero_at(workplace, 105, 110, -20)
    for _ in range(3):
        assert workplace.run_to_the_end(text) == "finished"


def test_what_the_service_knows_is_what_linuxcnc_uses(workplace: Workplace) -> None:
    """Der Vergleich ist nichts wert, wenn Parameterdatei und Status Verschiedenes sagen."""
    workplace.type("G10 L2 P3 X7 Y8 Z-9 R15")
    workplace.type("G52 X3 Z-4")
    basis = workplace.rig.runtime.basis()
    assert basis.zero.changed_from(ZeroPoints.read(basis.parameters)) == frozenset()
    assert [basis.zero[number] for number in (5261, 5262, 5263, 5270)] == [7.0, 8.0, -9.0, 15.0]
    assert basis.zero.shift == (3.0, 0.0, -4.0)
    known = workplace.rig.runtime.zero_points.known
    assert known is not None and known.shifts[1] == ((3.0, 0.0, -4.0),)
    # Getippt ist beides, also weiß niemand, womit er rechnet, auch nicht in G54, das gerade gilt.
    assert known.doubted == {5221, 5222, 5223, 5261, 5262, 5263}
    assert {5221, 5261} <= known.maybe_shifted
