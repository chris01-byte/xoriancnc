"""Was ein Programm an Nullpunkten verstellt, am echten LinuxCNC gemessen (B-124).

Jeder dieser Abläufe endete einmal damit, dass das nächste Programm ohne eine Frage an der falschen
Stelle fuhr.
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
from core.zero_points import Known, ZeroPoints, numbers_of, origin_number
from tests.hal.observer import POSITIONS, Observer
from tests.hal.rig import Rig
from tests.hal.workplace import Workplace, codes

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

DRILL = "G21 G90\nG0 Z5\nG0 X10 Y30\nG1 Z-2 F1200\nG0 Z20\nM2\n"
"""Ein gewöhnliches Programm. Es bohrt bei X10 Y30."""
_PART = "G0 Z5\nG0 X10 Y10\nG1 Z-1 F1200\nG1 X40\nG0 Z5\n"
TWO_PARTS = f"G21 G90\nG52 X0 Y0\n{_PART}G52 X60\n{_PART}G52 X0\nG0 Z20\nM2\n"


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


def _finding(workplace: Workplace, code: str) -> dict[str, Any]:
    check = workplace.check()
    assert codes(check) == [code], [finding["message"] for finding in check["findings"]]
    finding = check["findings"][0]
    assert isinstance(finding, dict)
    return finding


# ---- Verschiebungen ------------------------------------------------------------------------------


@pytest.mark.parametrize("system", ["", " G54", " G55"])
def test_a_shift_left_over_counts_in_every_system(
    workplace: Workplace, observer: Observer, system: str
) -> None:
    """# SAFETY: Beim Wechsel nach G55 meldet LinuxCNC die Verschiebung noch einmal. Das galt als
    eine neue, und das Programm fuhr 60 mm daneben ins Teil."""
    _stop_in(workplace, TWO_PARTS, 13)
    workplace.load(DRILL.replace("G90", f"G90{system}"))
    finding = _finding(workplace, "shift_changed")
    assert finding["line"] == 3 and "X 60 mm" in finding["message"]
    assert workplace.start(workplace.check())["reason"] == "confirmation_required"

    workplace.type("G92.1")
    assert _drills_at(workplace, observer) == (210.0 if "55" in system else 110.0, 130.0)


def test_nobody_confirms_a_shift_by_starting_a_program_that_removes_it(
    workplace: Workplace,
) -> None:
    """# SAFETY: Zweimal in der zweiten Hälfte gestoppt, lief das nächste Programm still damit."""
    for _ in range(2):
        _stop_in(workplace, TWO_PARTS, 13)
    workplace.load(DRILL)
    assert codes(workplace.check()) == ["shift_changed"]


def test_a_shift_from_the_end_of_a_program_is_asked_for_as_well(workplace: Workplace) -> None:
    """# SAFETY: Auch ``M2`` nimmt G92 nicht zurück. Ganz ohne Stopp blieb Z 5 mm zu tief."""
    text = "G21 G90\nG92 X0 Y0 Z0\nG0 X10\nG0 X0\nM2\n"
    for _ in range(2):
        workplace.type("G53 G0 Z-30")
        assert workplace.run_to_the_end(text, "zero_from_position") == "finished"
    workplace.type("G53 G0 Z0")
    workplace.load(DRILL)
    assert "Z -5 mm" in _finding(workplace, "shift_changed")["message"]


@pytest.mark.parametrize("before", ["button", "typed line"])
def test_a_zero_point_set_after_a_stop_is_right(
    workplace: Workplace, observer: Observer, before: str
) -> None:
    """# SAFETY: „G10 L20“ rechnet die Verschiebung ein. Das nächste Programm nahm sie zurück und
    fräste um genau so viel daneben, 60 mm vom Rohteil."""
    _stop_in(workplace, TWO_PARTS, 13)
    workplace.type("G53 G0 X150 Y120")
    if before == "button":
        for axis in "xy":
            workplace.accept("wcs.zero_axis", axis=axis)
        assert workplace.rig.machine["position"]["work"]["x"] == pytest.approx(0.0, abs=1e-3)
        origin = workplace.rig.runtime.basis().origin
        assert origin.position["x"] == pytest.approx(150.0, abs=1e-3)
    else:
        workplace.type("G10 L20 P1 X0 Y0")
        # Nur mit der Verschiebung liegt die Null hier. Ohne sie fragt der Dialog.
        workplace.type("G92.1")
        workplace.load(DRILL)
        message = _finding(workplace, "shift_changed")["message"]
        assert "Für G54 galt zuletzt eine Verschiebung um X 60 mm" in message
        workplace.type("G10 L20 P1 X0 Y0")
    workplace.load(DRILL)
    assert codes(workplace.check()) == []
    assert _drills_at(workplace, observer) == (160.0, 150.0)


def test_a_zero_point_set_with_a_shift_is_asked_for_without_it(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Mit der Verschiebung liegt die Null, wo er sie gesetzt hat. Das nächste Programm
    nahm sie zurück und fräste 60 mm daneben, ohne eine Frage (B-138)."""
    _stop_in(workplace, TWO_PARTS, 13)
    workplace.type("G53 G0 X150 Y120")
    workplace.type("G10 L20 P1 X0 Y0")
    workplace.type("G53 G0 Z0")
    workplace.load(DRILL)
    assert _drills_at(workplace, observer) == (160.0, 150.0)
    workplace.load(f"G21 G90\nG52 X0 Y0\n{_PART}M2\n")
    finding = _finding(workplace, "shift_changed")
    assert "Dieses Programm nimmt sie zurück" in finding["message"] and finding["line"] == 4


def test_zeroing_counts_even_if_the_number_stays_the_same(workplace: Workplace) -> None:
    """# SAFETY: Beide Schraubstöcke liegen in Y gleich. Mit „G92 Y0“ für den ersten und danach
    „G10 L20 P2 Y0“ an derselben Stelle speichert LinuxCNC für G55 dieselbe Zahl wie vorher. Ein
    Programm mit „G92.1“ fuhr 7 mm daneben, ohne eine Frage."""
    before = workplace.rig.runtime.basis().zero
    workplace.type("G53 G0 Y93")
    workplace.type("G92 Y0")
    workplace.type("G10 L20 P2 Y0")
    now = workplace.rig.runtime.basis().zero
    assert now[origin_number(2, 1)] == pytest.approx(before[origin_number(2, 1)], abs=1e-6)
    workplace.load("G21 G90 G55 G92.1\nG0 Y20\nM2\n")
    message = _finding(workplace, "shift_changed")["message"]
    assert "Für G55 galt zuletzt eine Verschiebung um Y -7 mm" in message
    assert "Dieses Programm nimmt sie zurück" in message


def test_a_typed_g52_counts_from_the_zero_point_he_knows(workplace: Workplace) -> None:
    """# SAFETY: Ein Programm legt Kopien mit „G10 L2“ an und wird in der zweiten gestoppt. Danach
    tippt er „G52 X60“ für sein zweites Teil. Das bohrte 45 mm daneben, ohne eine Frage (B-146)."""
    _stop_in(workplace, "G21 G90 G54\nG0 X5\nG10 L2 P1 X145\nG1 X40 F600\nM2\n", 4)
    workplace.type("G52 X60")
    workplace.load(DRILL)
    found = {one["code"]: one["message"] for one in workplace.check()["findings"]}
    assert "G54 ist verstellt: X um 45 mm." in found["origin_changed"]


def test_every_typed_shift_is_one_question(workplace: Workplace, observer: Observer) -> None:
    """Zweites Teil mit „G52 X60“, dann zurück zum ersten: je eine Frage, und dann keine mehr."""
    workplace.load(DRILL)
    for line, x in (("G52 X60", 170.0), ("G52 X0", 110.0), ("G52 X60", 170.0), ("G92.1", 110.0)):
        workplace.type(line)
        assert _drills_at(workplace, observer, "shift_changed") == pytest.approx(
            (x, 130.0), abs=0.01
        )
    assert _drills_at(workplace, observer) == (110.0, 130.0)


def test_a_typed_shift_is_asked_for_in_each_vice(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: Er arbeitet in G55, und M2 hat auf G54 zurückgestellt. „G52 X60 Z3“ meint er für
    G55, und dort fräst er damit. Es zählte für G54, und das nächste Programm dort bohrte bei X 170
    statt 110 und 3 mm zu hoch, ohne eine Frage (B-159)."""
    g54, g55 = (DRILL.replace("G90", f"G90 {system}") for system in ("G54", "G55"))
    workplace.accept("wcs.set_active", wcs="g55")
    assert workplace.run_to_the_end(g55) == "finished"
    workplace.type("G52 X60 Z3")
    workplace.load(g55)
    assert _drills_at(workplace, observer, "shift_changed") == (270.0, 130.0)
    assert codes(workplace.check()) == []
    workplace.load(g54)
    both = ("shift_changed", "wcs_changed")
    assert codes(workplace.check()) == [*both]
    message = workplace.check()["findings"][0]["message"]
    assert "Alles ist um X 60 mm, Z 3 mm verschoben (G52 oder G92), in jedem Koordin" in message
    # Bestätigt er sie hier auch, fragt ihn wieder jemand, sobald ein Programm sie zurücknimmt.
    assert _drills_at(workplace, observer, *both) == (170.0, 130.0)
    workplace.load(g54.replace("G54", "G54\nG52 X0 Y0 Z0"))
    assert "nimmt sie zurück" in _finding(workplace, "shift_changed")["message"]


def test_each_vice_gets_its_own_shift_back(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: Für jeden Schraubstock hat er eine eigene. Die Zeile, zu der der Dialog für den
    einen riet, löschte die für den anderen aus dem Gedächtnis, und dort lief das nächste Programm
    ohne eine Frage bei X 90 statt 170 (B-159). Für welchen er sie eingibt, weiß niemand. Also fragt
    der Dialog danach noch einmal."""
    vices = (("G54", "X60 Z0", 170.0), ("G55", "X-20 Z3", 190.0))
    for system, shift, x in vices:
        workplace.type(f"G52 {shift}")
        workplace.load(DRILL.replace("G90", f"G90 {system}"))
        assert _drills_at(workplace, observer, "shift_changed") == (x, 130.0)
    for system, shift, x in vices:
        workplace.load(DRILL.replace("G90", f"G90 {system}"))
        message = _finding(workplace, "shift_changed")["message"]
        assert f"Soll sie wieder gelten, in MDI G21 G52 {shift} eingeben und neu" in message
        workplace.type(f"G21 G52 {shift}")
        assert _drills_at(workplace, observer, "shift_changed") == (x, 130.0)
        assert codes(workplace.check()) == []


def test_a_refused_command_from_a_second_device_forgets_nothing(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Am einen Gerät tippt er „G52 X60“, und am anderen drückt gleich danach jemand
    „G54“. Das lehnte LinuxCNC ab, und die Verschiebung war vergessen. Das nächste Programm nahm sie
    zurück und bohrte 60 mm daneben, ohne eine Frage (B-151)."""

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
        workplace.load(DRILL.replace("G0 Z5", "G52 X0\nG0 Z5"))
        message = _finding(workplace, "shift_changed")["message"]
        assert "um X 60 mm verschoben (G52 oder G92), in jedem Koordinatensystem" in message
        assert "Dieses Programm nimmt das zurück" in message
    assert refused
    workplace.load(DRILL)
    assert _drills_at(workplace, observer, "shift_changed") == (170.0, 130.0)


def test_a_line_stopped_before_it_took_effect_is_a_question(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Ein Programm hat „G52 X60“ stehen lassen. Er nimmt es zurück und drückt in der
    Pause der Zeile „Stopp“. Die Verschiebung gilt weiter und zählte als bekannt. Das nächste
    Programm bohrte 60 mm daneben (B-152)."""
    assert workplace.run_to_the_end("G21 G90 G54\nG52 X60\nM2\n") == "finished"
    workplace.accept("mdi.execute", line="G4 P1 G92.1")
    time.sleep(0.3)
    workplace.accept("program.stop")
    workplace.rig.until("idle")
    workplace.load(DRILL)
    message = _finding(workplace, "shift_changed")["message"]
    assert "Eine Zeile dazu in MDI lief nicht bis zum Ende" in message
    assert "Jetzt gilt X 60 mm" in message
    workplace.type("G4 P1 G92.1")
    assert _drills_at(workplace, observer) == (110.0, 130.0)


def test_measuring_with_g92_and_taking_it_back_is_no_question(
    workplace: Workplace, observer: Observer
) -> None:
    """Die Frage kam trotzdem und riet, den richtigen Nullpunkt neu zu setzen (B-153)."""

    def measures() -> None:
        for line in ("G53 G0 X150", "G92 X0", "G0 X25", "G92.1"):
            workplace.type(line)

    measures()
    workplace.load(DRILL)
    assert _drills_at(workplace, observer) == (110.0, 130.0)
    # SAFETY: Hatte ein Programm den Nullpunkt darunter verstellt, ist nichts wie vorher.
    assert workplace.run_to_the_end("G21 G90 G54\nG10 L2 P1 X145\nM2\n") == "finished"
    measures()
    workplace.load(DRILL)
    message = _finding(workplace, "origin_changed")["message"]
    assert "G54 ist verstellt: X um 45 mm. Das war ein Programm." in message


def _measures(workplace: Workplace, axis: str, times: int = 1, wcs: str | None = None) -> None:
    """Stelle die Anzeige mit G92 auf 0, fahre weg und nimm es zurück, vielleicht in einem anderen
    Nullpunktsystem."""
    if wcs:
        workplace.accept("wcs.set_active", wcs=wcs)
    for line in ("G53 G0 X150 Y110", f"G92 {axis}0", f"G0 {axis}10", *["G92.1"] * times):
        workplace.type(line)
    if wcs:
        workplace.accept("wcs.set_active", wcs="g54")


def test_g92_1_after_measuring_also_drops_his_own_shift(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Er arbeitet mit „G52 X60 Z4“ am zweiten Teil, misst und nimmt das Messen zurück.
    Das nächste Programm bohrte bei X 110 statt 170 und 4 mm zu tief, ohne eine Frage (B-158).
    Maß er in G55 oder tippte er „G92.1“ zweimal, fragte auch später noch niemand (B-160)."""
    second = DRILL.replace("G90", "G90 G54")
    workplace.type("G52 X60 Z4")
    workplace.load(second)
    assert _drills_at(workplace, observer, "shift_changed") == (170.0, 130.0)
    for axis, times, wcs in (("Y", 1, None), ("X", 2, None), ("Y", 1, "g55")):
        _measures(workplace, axis, times, wcs)
        message = _finding(workplace, "shift_changed")["message"]
        assert "Für G54 galt zuletzt eine Verschiebung um X 60 mm, Z 4 mm" in message
        assert "Soll sie wieder gelten, in MDI G21 G52 X60 Z4 eingeben und neu prüfen." in message
        workplace.type("G21 G52 X60 Z4")
        # In G55 zurückgenommen, will er in G54 vielleicht auch keine mehr.
        asks = ["shift_changed"] if wcs else []
        assert codes(workplace.check()) == asks
        assert _drills_at(workplace, observer, *asks) == (170.0, 130.0)


@pytest.mark.parametrize("before", ["nothing else", "a canceled dialog", "another system", "G92"])
def test_measuring_before_the_first_start_does_not_drop_his_shift(
    workplace: Workplace, observer: Observer, before: str
) -> None:
    """# SAFETY: „G52 X60 Z4“ für das zweite Teil, dann misst er noch etwas, und erst danach startet
    er zum ersten Mal. „G92.1“ nahm auch das „G52“ mit, und es bohrte ohne eine Frage bei X 110
    statt 170 und 4 mm zu tief (B-161)."""
    if before == "G92":
        for line in ("G53 G0 X160 Y100 Z-21", "G92 X0 Y0 Z0", "G53 G0 Z0"):
            workplace.type(line)
    else:
        workplace.type("G52 X60 Z4")
    if before == "a canceled dialog":
        workplace.load(DRILL)
        assert codes(workplace.check()) == ["shift_changed"]
    _measures(workplace, "Y", wcs="g55" if before == "another system" else None)
    workplace.load(DRILL)
    message = _finding(workplace, "shift_changed")["message"]
    assert "Eingegeben oder bestätigt war eine Verschiebung um X 60 mm, Z 4 mm" in message
    assert "Soll sie gelten, in MDI G21 G52 X60 Z4 eingeben und neu prüfen." in message
    workplace.type("G21 G52 X60 Z4")
    assert _drills_at(workplace, observer, "shift_changed") == (170.0, 130.0)
    assert _drills_at(workplace, observer) == (170.0, 130.0)


CLEANS_UP = DRILL.replace("G0 Z20\n", "G92.1\nG0 Z20\nG0 X0 Y0\n")
"""Es räumt nach dem Bohren auf und fährt danach noch zur Seite."""


def test_a_program_that_cleans_up_and_parks_does_not_hide_his_shift(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Gebohrt hat es am zweiten Teil, und was danach galt, zählte als gesehen. Dasselbe
    Programm noch einmal bohrte bei X 110 statt 170 und 4 mm zu tief, ohne eine Frage (B-162)."""
    workplace.type("G52 X60 Z4")
    workplace.load(DRILL.replace("M2", "G92.1\nM2"))
    message = _finding(workplace, "shift_changed")["message"]
    assert "Dieses Programm nimmt das am Ende zurück." in message
    workplace.load(CLEANS_UP)
    assert _drills_at(workplace, observer, "shift_changed") == (170.0, 130.0)
    for text in (CLEANS_UP, DRILL):
        workplace.load(text)
        message = _finding(workplace, "shift_changed")["message"]
        assert "Für G54 galt zuletzt eine Verschiebung um X 60 mm, Z 4 mm" in message
        assert "Soll sie wieder gelten, in MDI G21 G52 X60 Z4 eingeben und neu prüfen." in message
    workplace.type("G21 G52 X60 Z4")
    assert _drills_at(workplace, observer) == (170.0, 130.0)
    # Zur Seite fährt das andere ohne sie, also wirklich anderswohin. Danach fragt es jedes Mal.
    workplace.load(CLEANS_UP)
    message = _finding(workplace, "shift_changed")["message"]
    assert "Dieses Programm nimmt sie zurück. Der Nullpunkt liegt dadurch zuletzt woan" in message
    assert _drills_at(workplace, observer, "shift_changed") == (170.0, 130.0)


def test_where_a_confirmed_program_does_not_go_he_has_seen_nothing(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: „G52 X60 Y30“, und ein Programm hat G54 in X um 45 mm verstellt. Das erste, das er
    bestätigt, fährt nur Y und Z. Danach galt auch X als gesehen (B-162)."""
    workplace.type("G52 X60 Y30")
    moves = "G21 G90\nG10 L2 P1 X145\nG53 G0 Z0\nM2\n"
    assert workplace.run_to_the_end(moves) == "finished"
    workplace.load(DRILL.replace("X10 Y30", "Y30"))
    assert _drills_at(workplace, observer, "shift_changed")[1] == 160.0
    workplace.load(DRILL)
    found = {one["code"]: one["message"] for one in workplace.check()["findings"]}
    assert "G54 ist verstellt: X um 45 mm. Das war ein Programm." in found["origin_changed"]
    assert "Jetzt gilt X 60 mm, Y 30 mm." in found["shift_changed"]
    # Gesehen hat er sie nur in Y, und trotzdem nennt der Rat sie als ganze.
    workplace.type("G92.1")
    found = {one["code"]: one["message"] for one in workplace.check()["findings"]}
    assert "in MDI G21 G52 X60 Y30 eingeben und neu prüfen." in found["shift_changed"]


def _blind(text: str, system: str) -> str:
    """Dasselbe in diesem System, nur mit einer Zeile, die für die Vorschau zu lang ist."""
    return text.replace("G0 Z5\n", f"{system} G0 Z[5{'+0' * 119}]\n", 1)


def test_without_a_preview_nothing_counts_as_seen(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: Ein Programm hat G54 um 45 mm verstellt. Er bestätigt eines ohne Vorschau, und das
    arbeitet in G55. Danach bohrte das nächste in G54 still daneben (B-163)."""
    workplace.type("G52 X60 Z4")
    workplace.load(DRILL)
    assert _drills_at(workplace, observer, "shift_changed") == (170.0, 130.0)
    moves = "G21 G90 G92.1\nG10 L2 P1 X145\nG53 G0 Z0\nM2\n"
    assert workplace.run_to_the_end(moves) == "finished"
    asked = ("preview_failed", "shift_changed", "origin_changed")
    for _ in range(2):
        workplace.load(_blind(DRILL, "G55"))
        assert codes(workplace.check()) == [*asked]
        assert _drills_at(workplace, observer, *asked) == (210.0, 130.0)
    workplace.load(DRILL)
    found = {one["code"]: one["message"] for one in workplace.check()["findings"]}
    assert found.keys() == {"shift_changed", "origin_changed"}
    assert "Ob der Nullpunkt G54 in X stimmt, ist unklar" in found["origin_changed"]
    assert "Für G54 galt zuletzt eine Verschiebung um X 60 mm, Z 4 mm" in found["shift_changed"]


def test_without_a_note_every_system_is_one_question(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Nach einem Update zählt die alte Notiz vielleicht nicht mehr. Danach galt auch als
    bekannt, was ein Programm verstellt hatte (B-164)."""
    moves = "G21 G90\nG10 L2 P1 X145\nG53 G0 Z0\nM2\n"
    assert workplace.run_to_the_end(moves) == "finished"
    runtime = workplace.rig.runtime
    runtime.zero_points.confirm(Known.forgotten(runtime.basis().zero))
    both = ("shift_changed", "origin_changed")
    for system, x in (("G54", 155.0), ("G55", 210.0)):
        workplace.load(DRILL.replace("G90", f"G90 {system}"))
        found = {one["code"]: one["message"] for one in workplace.check()["findings"]}
        assert [*found] == [*both]
        assert f"Ob der Nullpunkt {system} in X, Y und Z stimmt" in found["origin_changed"]
        assert all("etwa nach einem Update" in message for message in found.values())
        assert _drills_at(workplace, observer, *both) == (x, 130.0)
        assert codes(workplace.check()) == []


def test_the_advice_after_a_stopped_line_does_not_hide_what_is_gone_with_it(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Er fräst mit „G52 X60“ und stoppt danach eine Zeile. Der Dialog rät zu „G92.1“.
    Damit ist auch sein G52 weg, und niemand fragte (B-160)."""
    workplace.type("G52 X60")
    workplace.load(DRILL)
    assert _drills_at(workplace, observer, "shift_changed") == (170.0, 130.0)
    workplace.accept("mdi.execute", line="G4 P1 G92.1")
    time.sleep(0.3)
    workplace.accept("program.stop")
    workplace.rig.until("idle")
    message = _finding(workplace, "shift_changed")["message"]
    assert "ist unklar" in message and "in MDI G92.1 oder das richtige G52" in message
    workplace.type("G92.1")
    message = _finding(workplace, "shift_changed")["message"]
    assert "Für G54 galt zuletzt eine Verschiebung um X 60 mm" in message


def test_a_zero_set_with_g92_is_asked_for_once_it_is_gone(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Er nullt am neuen Teil mit G92, fräst richtig und räumt danach mit „G92.1“ auf. Das
    nächste Programm bohrte beim alten Teil und 5 mm zu tief, ohne eine Frage (B-158)."""
    for line in ("G53 G0 X150 Z-20", "G92 X0 Z0", "G53 G0 Z0"):
        workplace.type(line)
    workplace.load(DRILL)
    assert _drills_at(workplace, observer, "shift_changed") == (160.0, 130.0)
    workplace.type("G92.1")
    message = _finding(workplace, "shift_changed")["message"]
    assert "Für G54 galt zuletzt eine Verschiebung um X 50 mm, Z 5 mm" in message
    assert "Soll sie wieder gelten, in MDI G21 G52 X50 Z5 eingeben und neu prüfen." in message
    workplace.type("G21 G52 X50 Z5")
    assert _drills_at(workplace, observer) == (160.0, 130.0)


def test_the_dialog_names_the_shift_that_holds_and_not_an_older_one(workplace: Workplace) -> None:
    """# SAFETY: „G92 X0 Z0“, dann „G52 X60 Z4“, und das Programm beginnt mit „G92.1“. Der Dialog
    nannte die Beträge von G92 und verschwieg, dass 60 und 4 mm fehlen (B-160)."""
    for line in ("G53 G0 X150 Z-20", "G92 X0 Z0", "G53 G0 Z0", "G52 X60 Z4"):
        workplace.type(line)
    workplace.load(DRILL.replace("G90", "G90 G92.1"))
    message = _finding(workplace, "shift_changed")["message"]
    assert "Alles ist um X 60 mm, Z 4 mm verschoben (G52 oder G92)" in message
    assert "Dieses Programm nimmt das zurück." in message
    # Hat er G92 nur vergessen, holt er es nach, und alles ist wie vor dem Messen.
    workplace.type("G92.1")
    assert codes(workplace.check()) == []


def test_a_shift_that_a_program_suspends_and_brings_back_stays_known(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Es setzt „G52 X60“ mit G92.2 aus und holt es mit G92.3 zurück. Das zählte als
    eigene Verschiebung des Programms, und nach dem Bestätigen fragte niemand mehr nach ihr
    (B-160)."""
    workplace.type("G52 X60")
    workplace.load(DRILL.replace("G0 X10 Y30", "G92.2\nG0 X20\nG92.3\nG0 X10 Y30"))
    message = _finding(workplace, "shift_changed")["message"]
    assert "Dieses Programm nimmt das zeitweise zurück." in message
    assert _drills_at(workplace, observer, "shift_changed") == (170.0, 130.0)
    workplace.load(DRILL)
    assert codes(workplace.check()) == []
    workplace.type("G92.1")
    message = _finding(workplace, "shift_changed")["message"]
    assert "Für G54 galt zuletzt eine Verschiebung um X 60 mm" in message


def test_a_shift_confirmed_in_another_system_stays_known_there(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: „G52 X60 Z4“ für das zweite Teil, und das Programm arbeitet in G55. Er bestätigt,
    und es bohrt richtig. Nimmt danach ein anderes die Verschiebung zurück, bohrte das nächste 60 mm
    daneben und 4 mm zu tief, ohne eine Frage (B-157)."""
    second = DRILL.replace("G90", "G90 G55")
    workplace.type("G52 X60 Z4")
    workplace.load(second)
    assert _drills_at(workplace, observer, "shift_changed") == (270.0, 130.0)
    assert _drills_at(workplace, observer) == (270.0, 130.0)  # Einmal fragen genügt.
    others = "G21 G90 G92.1\nG54\nG0 Z5\nG0 X20 Y20\nM2\n"
    assert workplace.run_to_the_end(others, "shift_changed") == "finished"
    workplace.load(second)
    message = _finding(workplace, "shift_changed")["message"]
    assert "Für G55 galt zuletzt eine Verschiebung um X 60 mm, Z 4 mm" in message


def test_a_height_set_with_a_shift_is_known_only_with_it(workplace: Workplace) -> None:
    """# SAFETY: Er nullt Z in MDI, solange noch „G52 Z6“ aus einem Programm gilt. Nimmt er die
    Verschiebung danach zurück, liegt die Null 6 mm tiefer, als er sie gesetzt hat. Niemand fragte
    (B-154)."""
    assert workplace.run_to_the_end("G21 G90 G54\nG52 Z6\nM2\n") == "finished"
    workplace.type("G53 G0 Z-30")
    workplace.type("G10 L20 P1 Z0")
    workplace.type("G53 G0 Z0")
    assert workplace.run_to_the_end(DRILL) == "finished"
    workplace.type("G52 Z0")
    workplace.load(DRILL)
    message = _finding(workplace, "shift_changed")["message"]
    assert "Für G54 galt zuletzt eine Verschiebung um Z 6 mm" in message
    assert "Z um -6 mm" in message


@pytest.mark.parametrize("zeroes", ["button", "typed line"])
def test_zeroing_in_one_vice_does_not_take_back_the_shift_in_the_other(
    workplace: Workplace, zeroes: str
) -> None:
    """# SAFETY: In G54 bohrt er mit „G52 X60“ das zweite Teil. Ein Programm in G55 nimmt das
    zurück, und er nullt dort neu. Danach bohrte das für G54 wieder beim ersten Teil (B-148)."""
    workplace.type("G52 X60")
    assert workplace.run_to_the_end(DRILL.replace("G90", "G90 G54"), "shift_changed") == "finished"
    workplace.accept("wcs.set_active", wcs="g55")
    text = DRILL.replace("G90", "G90 G55\nG52 X0 Y0 Z0")
    assert workplace.run_to_the_end(text, "shift_changed") == "finished"
    workplace.accept("wcs.set_active", wcs="g55")
    workplace.type("G53 G0 X205")
    if zeroes == "button":
        workplace.accept("wcs.zero_axis", axis="x")
    else:
        workplace.type("G10 L20 P2 X0")
    workplace.accept("wcs.set_active", wcs="g54")
    workplace.load(DRILL.replace("G90", "G90 G54"))
    assert "woanders: X um -60 mm" in _finding(workplace, "shift_changed")["message"]


def test_zeroing_where_the_display_already_shows_zero_is_a_question(workplace: Workplace) -> None:
    """# SAFETY: Nach dem Stopp gilt „G52 X60“ weiter, und das Werkzeug steht auf der angezeigten
    Null. „G10 L20“ ändert dann keine Zahl, und das nächste Programm nimmt die Verschiebung zurück
    (B-149)."""
    _stop_in(workplace, TWO_PARTS, 13)
    before = workplace.rig.runtime.basis().zero
    workplace.type("G0 X0")
    workplace.type("G10 L20 P1 X0")
    now = workplace.rig.runtime.basis().zero
    assert now.changed_from(before) & {*numbers_of(1)} == frozenset()
    workplace.load(TWO_PARTS)
    message = _finding(workplace, "shift_changed")["message"]
    assert "Für G54 galt zuletzt eine Verschiebung um X 60 mm" in message
    # Fährt eines nur in Y und Z, kommt es darauf nicht an.
    workplace.load("G21 G90\nG52 X0 Y0\nG0 Z5\nG0 Y30\nM2\n")
    assert codes(workplace.check()) == []


def test_in_a_rotated_system_linuxcnc_sets_only_the_axis_he_names(workplace: Workplace) -> None:
    """# SAFETY: Beide Zahlen ändern sich, wenn er X nullt. Richtig ist danach nur die gedrehte
    X-Achse, und was ein Programm in Y verstellt hat, bleibt eine Frage (B-149)."""
    workplace.type("G10 L2 P1 R30")
    assert workplace.run_to_the_end("G21 G90\nG10 L2 P1 Y110\nM2\n") == "finished"
    workplace.type("G53 G0 X130 Y140")
    workplace.type("G10 L20 P1 X0")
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


def test_the_button_leaves_the_part_in_the_other_vice_alone(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Das erste Teil ist in MDI mit „G92 X0 Y0“ genullt. Der Knopf für das zweite in G55
    nahm das zurück, und das erste wurde 50 mm daneben gebohrt (B-139)."""
    workplace.type("G53 G0 X150 Y120")
    workplace.type("G92 X0 Y0")
    workplace.accept("wcs.set_active", wcs="g55")
    workplace.type("G53 G0 X230 Y140")
    for axis in "xy":
        workplace.accept("wcs.zero_axis", axis=axis)
    workplace.type("G53 G0 Z0")
    workplace.load(DRILL)
    assert _drills_at(workplace, observer) == (240.0, 170.0)
    workplace.accept("wcs.set_active", wcs="g54")
    assert _drills_at(workplace, observer, "shift_changed") == (160.0, 150.0)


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
    assert finding["line"] == (2 if "Z" in moves else 3)


def test_the_way_back_from_a_rotation_works_as_the_dialog_says(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: Wer gedreht nullt, liegt danach daneben, sobald die Drehung weg ist."""
    _stop_in(workplace, "G21 G90\nG10 L2 P1 R30\nG1 X20 F600\nM2\n", 3)
    workplace.type("G53 G0 X150 Y120")
    workplace.accept("wcs.zero_axis", axis="x")
    workplace.load(DRILL)
    message = _finding(workplace, "origin_changed")["message"]
    assert "gedreht um 30°" in message and "G10 L2 P1 R0 zurück. Danach X und Y neu" in message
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


def test_a_suspended_shift_that_comes_back_is_asked_for(workplace: Workplace) -> None:
    text = "G21 G90\nG92 X50\nG92.2\nG0 X10\nM2\n"
    assert workplace.run_to_the_end(text, "zero_from_position") == "finished"
    workplace.load(DRILL)
    assert codes(workplace.check()) == []
    workplace.load(DRILL.replace("G0 Z5", "G92.3\nG0 Z5", 1))
    assert "G92.3" in _finding(workplace, "shift_changed")["message"]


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
    g54, g55 = (DRILL.replace("G90", f"G90 {system}") for system in ("G54", "G55"))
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
    for text in (g55, g54, g54, g55):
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
    message = _finding(workplace, "wcs_changed")["message"]
    assert "arbeitet in G55, von Hand gewählt oder gesetzt ist zuletzt G54" in message


def test_two_vices_zeroed_before_every_run_are_no_question(workplace: Workplace) -> None:
    both = "G21 G90 G54\nG0 Z5\nG0 X10 Y10\nG55\nG0 X10 Y10\nG53 G0 Z0\nM2\n"
    for place in (105, 106):
        for system, x in (("g54", place), ("g55", place + 100)):
            workplace.accept("wcs.set_active", wcs=system)
            workplace.type(f"G53 G0 X{x} Y110")
            for axis in "xy":
                workplace.accept("wcs.zero_axis", axis=axis)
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
    workplace.load("G21 G90 G55\nG53 G0 Z0\nG0 X10\nG0 Z15\nM2\n")
    assert codes(workplace.check()) == []


# ---- Jeden Tag -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        DRILL,
        DRILL.replace("G90", "G90 G54 G17 G40 G49 G80"),
        f"G21 G90\nG91 G28 Z0\nG90\nG54\n{DRILL}",
        DRILL.replace("M2", "G53 G0 Z0\nG53 G0 X5 Y5\nM30"),
        TWO_PARTS,
        "%\nG21 G90 G92.1\nG0 Z5\nG0 X10 Y30\nG81 Z-2 R1 F1200\nX20\nG80\nG0 Z20\n%\n",
    ],
    ids=["plain", "header", "g28 first", "park", "two parts", "percent"],
)
def test_ordinary_work_is_no_question(workplace: Workplace, text: str) -> None:
    """Eine Frage, die jeden Tag kommt, liest bald niemand mehr."""
    workplace.type("G53 G0 X105 Y110 Z-5")
    for axis in "xy":
        workplace.accept("wcs.zero_axis", axis=axis)
    workplace.type("G92 Z20")  # So nullen manche von Hand.
    for _ in range(3):
        assert workplace.run_to_the_end(text) == "finished"


def test_what_the_service_knows_is_what_linuxcnc_uses(workplace: Workplace) -> None:
    """Der Vergleich ist nichts wert, wenn Parameterdatei und Status Verschiedenes sagen."""
    workplace.type("G10 L2 P3 X7 Y8 Z-9 R15")
    workplace.type("G52 X3 Z-4")
    basis = workplace.rig.runtime.basis()
    assert basis.zero.changed_from(ZeroPoints.read(basis.parameters)) == frozenset()
    assert [basis.zero[number] for number in (5261, 5262, 5263, 5270)] == [7.0, 8.0, -9.0, 15.0]
    assert [basis.zero[number] for number in (5211, 5212, 5213)] == [3.0, 0.0, -4.0]
    known = workplace.rig.runtime.zero_points.known
    assert known is not None
    # Zuletzt gesehen hat er G54 ohne Verschiebung, und seither hat er eine eingegeben.
    assert (known.shift_in(1), known.typed_in(1)) == ((0.0, 0.0, 0.0), ((3.0, 0.0, -4.0),))
