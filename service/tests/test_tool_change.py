"""Wartet der Werkzeugwechsel wirklich, und ist er sicher? Am echten LinuxCNC, am HAL gemessen.

Nachweis P05 des Lösungskonzepts (B-15, B-16, ADR-0027).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from core.simulator import linuxcnc_available
from tests.hal.observer import POSITIONS, SPINDLE_COMMAND, TOOL_CHANGE, Observer, Sample
from tests.hal.rig import ESTOP_CHAIN, Rig
from tests.hal.workplace import Workplace, codes

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

TOOLS = [
    {
        "tool": number,
        "pocket": number,
        "type": "end_mill",
        "length_mm": 10.0 * number,
        "diameter_mm": 6.0,
        "comment": f"Nummer {number}",
    }
    for number in (1, 2, 3)
]
X, Y, Z = POSITIONS
_ON_TOP_MM = 0.01
_NO_LENGTH = "tool_length_unused"
"""In der Tabelle stehen Längen. Wer ohne ``G43`` auf eine Höhe fährt, wird gefragt."""


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Workplace]:
    directory = tmp_path_factory.mktemp("rig")
    with (
        Rig(repository_root, directory, ESTOP_CHAIN, TOOLS) as rig,
        Workplace(rig) as workplace,
    ):
        yield workplace


@pytest.fixture
def workplace(shared: Workplace) -> Workplace:
    shared.tidy_up()
    return shared


@pytest.fixture
def observer(workplace: Workplace, tmp_path: Path) -> Iterator[Observer]:
    with Observer(tmp_path / "samples.jsonl") as observer:
        yield observer


def _example(repository_root: Path, name: str) -> str:
    return (repository_root / "profiles" / "beispiele" / name).read_text(encoding="utf-8")


# ---- Warten --------------------------------------------------------------------------------------

_THREE_CHANGES = """G21 G90
T1 M6
G43 H1
G1 X30 Z-30 F3000
T2
G1 X60
G1 X30
M6
G43 H2
G1 X20
T0 M6
M2
"""


def test_nothing_moves_until_the_right_tool_is_confirmed(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: P05. Gewartet wird bei jedem ``M6``, nie bei einer Vorwahl wie ``T2``, und nur die
    verlangte Nummer setzt das Programm fort."""
    begin = _start(workplace, _THREE_CHANGES)
    for tool in (1, 2, 0):
        change = _wait_for_the_change(workplace)
        assert change["tool"]["tool"] == tool
        before = _while_waiting(observer)

        event_id = change["event_id"]
        wrong = workplace.request("tool_change.confirm", event_id=event_id, tool=3)
        late = workplace.request("tool_change.confirm", event_id="from-before", tool=tool)
        assert (wrong["reason"], late["reason"]) == ("wrong_tool", "not_found")
        step = {"axis": "x", "direction": "plus", "distance_mm": 1.0, "velocity_mm_min": 600.0}
        assert workplace.request("jog.increment", **step)["reason"] == "busy"
        assert workplace.request("program.resume")["reason"] == "wrong_program_state"
        time.sleep(0.8)

        assert _pending(workplace) == [change | {"spindle_at_rest": True}]
        assert not observer.samples()[-1].moved_since(before)
        workplace.accept("tool_change.confirm", event_id=event_id, tool=tool)
    assert workplace.finish() == "finished"
    assert len(_requests(observer, begin)) == 3


def test_the_check_knows_how_often_the_program_waits(
    workplace: Workplace, observer: Observer
) -> None:
    """Was schon steckt, verlangt LinuxCNC nicht, eine leere Spindel dagegen jedes Mal."""
    workplace.load("G21 G90\nT1 M6\nT1 M6\nT0 M6\nT0 M6\nM2\n")
    check = workplace.check()
    begin = time.monotonic()
    assert workplace.start(check)["status"] == "accepted", check["findings"]
    assert [_confirm(workplace) for _ in range(3)] == [1, 0, 0]
    assert workplace.finish() == "finished"
    assert check["tool_changes"] == len(_requests(observer, begin)) == 3


@pytest.mark.parametrize(
    ("name", "changes", "questions"),
    [("nut.ngc", [], [_NO_LENGTH]), ("drei-werkzeuge.ngc", [1, 2, 3, 0], [])],
)
def test_the_examples_for_the_acceptance_run_to_the_end(
    workplace: Workplace, repository_root: Path, name: str, changes: list[int], questions: list[str]
) -> None:
    """Mit ihnen nimmt der Betreiber die Steuerung am Simulator ab (F1)."""
    workplace.load(_example(repository_root, name), name)
    workplace.accept("override.set", target="feed", value=200.0)
    check = workplace.check()
    assert (codes(check), check["tool_changes"]) == (questions, len(changes))

    assert workplace.start(check, *questions)["status"] == "accepted"
    assert [_confirm(workplace) for _ in changes] == changes
    assert workplace.finish(50.0) == "finished"


def test_one_example_leaves_nothing_behind_that_stops_the_other(
    workplace: Workplace, repository_root: Path
) -> None:
    """Die Längenkorrektur gilt nach einem Stopp weiter. Z führe mit ihr über sein oberes Ende, und
    in der Abnahme war das einfache Programm gesperrt."""
    _start(workplace, _example(repository_root, "drei-werkzeuge.ngc"))
    _confirm(workplace)
    _wait_for_the_change(workplace)
    workplace.accept("program.stop")

    # Gefragt wird auch nach T1: Es hat eine Länge, und dieses Programm nutzt sie nicht. Es fährt
    # damit tiefer an dem Teil von eben vorbei.
    workplace.load(_example(repository_root, "nut.ngc"))
    questions = ["tool_length_unused", "low_start", "tool_change_aborted"]
    assert codes(workplace.check()) == questions


def test_the_acceptance_is_asked_only_what_its_sheet_says(
    workplace: Workplace, repository_root: Path
) -> None:
    """Genau so steht es in ``abnahme-f1.md``. Z ist dabei noch nie genullt, und der Nullpunkt liegt
    an der Spindelnase. Nach dem „Stopp“ fragte der Dialog deshalb auch, ob das eigene Teil bis dort
    hinaufreicht (B-396)."""
    workplace.type("G53 G0 X30 Y30")
    workplace.accept("wcs.zero_axis", axis="x")
    workplace.accept("override.set", target="feed", value=200.0)
    workplace.load(_example(repository_root, "drei-werkzeuge.ngc"), "drei-werkzeuge.ngc")
    for questions, changes in (([], [1]), (["tool_change_aborted"], [2, 3, 0]), ([], [1])):
        check = workplace.check()
        assert codes(check) == questions
        assert workplace.start(check, *questions)["status"] == "accepted"
        assert [_confirm(workplace) for _ in changes] == changes
        if 0 in changes:
            assert workplace.finish(50.0) == "finished"
            continue
        _wait_for_the_change(workplace)
        workplace.accept("program.stop")
        workplace.rig.until("idle")


@pytest.mark.parametrize("left_behind", ["", "G92 Z5", "G55 G43 H3", "G20 G91"])
def test_z_is_on_top_before_anyone_reaches_in(
    workplace: Workplace, observer: Observer, left_behind: str
) -> None:
    """# SAFETY: Z blieb in der Tasche stehen, und der Bediener griff zwischen Werkzeug und
    Werkstück. Gerechnet wird ab Maschinennull, welcher Nullpunkt auch gilt."""
    workplace.rig.move("G53 G0 X40 Y30 Z-60")
    if left_behind:
        workplace.rig.move(left_behind)
    begin = time.monotonic()
    workplace.accept("mdi.execute", line="T2 M6")
    change = _wait_for_the_change(workplace)

    request = _the_request(observer, begin)
    assert request.pins[Z] == pytest.approx(0.0, abs=_ON_TOP_MM)
    way = [sample for sample in observer.samples() if begin <= sample.time <= request.time]
    for pin, place in ((X, 40.0), (Y, 30.0)):
        assert max(abs(sample.pins[pin] - place) for sample in way) < _ON_TOP_MM
    workplace.accept("tool_change.confirm", event_id=change["event_id"], tool=2)
    workplace.rig.until("idle")
    assert observer.samples()[-1].pins[Z] == pytest.approx(0.0, abs=_ON_TOP_MM)


_OUT_OF_THE_CONTOUR = """G21 G90
G0 X100 Y100 Z-60
G41 D3
G1 X120 Y110 F3000
G1 X160
G40
{}T1 M6
G0 X200
M2
"""


@pytest.mark.parametrize("before_the_change", ["", "G0 Z-30\n"])
def test_z_leaves_the_contour_at_a_slant_only_with_a_question(
    workplace: Workplace, observer: Observer, before_the_change: str
) -> None:
    """# SAFETY: Nach einem ``G40`` ohne Weg hält LinuxCNC den Punkt des Programms für die Lage der
    Maschine. Dorthin fährt es mit Z nach oben, im Eilgang in die fertige Kontur (B-105)."""
    workplace.load(_OUT_OF_THE_CONTOUR.format(before_the_change))
    check = workplace.check()
    (length, found) = check["findings"]
    assert (length["code"], length["line"]) == (_NO_LENGTH, 2)
    assert (found["code"], found["severity"], found["line"]) == ("slanting_move", "confirm", 7)
    assert "hier um 3 mm" in found["message"]
    assert workplace.start(check, _NO_LENGTH)["reason"] == "confirmation_required"

    begin = time.monotonic()
    assert workplace.start(check, _NO_LENGTH, "slanting_move")["status"] == "accepted"
    _confirm(workplace)
    assert workplace.finish() == "finished"
    # Die Frage stellt sich zu Recht: So weit fuhr Y wirklich mit.
    rising = _rising(observer, begin)
    assert rising[-1].pins[Y] - rising[0].pins[Y] == pytest.approx(-3.0, abs=0.1)


def test_cancelling_the_length_does_not_hide_the_slant(
    workplace: Workplace, observer: Observer
) -> None:
    """# SAFETY: ``G40 G49`` in einem Satz ist üblich. ``G49`` ändert nur die Rechnung, aber die
    Prüfung hielt das Werkzeug danach für herausgefahren und sagte nichts."""
    workplace.rig.move("M61 Q3")
    workplace.load(
        "G21 G90\nG43 H3\nG0 Z-40\nG0 X100 Y100 Z-90\nG41 D3\nG1 X120 Y110 F3000\nG1 X160\n"
        "G40 G49\nG53 G0 Z0\nM2\n"
    )
    check = workplace.check()
    (found,) = check["findings"]
    assert (found["code"], found["line"]) == ("slanting_move", 9)

    begin = time.monotonic()
    assert workplace.start(check, "slanting_move")["status"] == "accepted"
    assert workplace.finish() == "finished"
    at_the_end = [sample for sample in _since(observer, begin) if sample.pins[X] > 159.9]
    ways = [sample.pins[Y] for sample in at_the_end]
    assert (max(ways), min(ways)) == (pytest.approx(113.0, abs=0.1), pytest.approx(110.0, abs=0.1))


@pytest.mark.parametrize("instead_of_g40", ["G40 G1 Y120", "G40\nG1 Y115", "G0 Z-5\nG40"])
def test_nobody_is_asked_about_a_program_that_leaves_the_contour_properly(
    workplace: Workplace, observer: Observer, instead_of_g40: str
) -> None:
    """Auch, wer erst herausfährt und dann abschaltet. So macht es das Beispiel von LinuxCNC."""
    text = _OUT_OF_THE_CONTOUR.replace("G40", instead_of_g40).format("")
    begin = _start(workplace, text, _NO_LENGTH)
    _confirm(workplace)
    assert workplace.finish() == "finished"
    rising = [sample for sample in _rising(observer, begin) if sample.pins[Z] < -5.1]
    ways = [sample.pins[Y] for sample in rising]
    assert max(ways) - min(ways) < _ON_TOP_MM


_FROM_THE_POCKET = """G21 G90
G0 X10 Y10 Z-20
M3 S24000
G4 P1.5
G1 Z-40 F3000
T1 M6
G0 X50
M2
"""


def test_the_operator_sees_whether_the_spindle_stands(
    workplace: Workplace, observer: Observer
) -> None:
    """LinuxCNC schaltet sie aus, wartet aber nicht auf ihren Stillstand."""
    begin = _start(workplace, _FROM_THE_POCKET, _NO_LENGTH)
    change = _wait_for_the_change(workplace)

    # Aus ist sie, bevor Z losfährt.
    off = next(
        sample
        for earlier, sample in pairwise(_since(observer, begin))
        if earlier.pins[SPINDLE_COMMAND] and not sample.pins[SPINDLE_COMMAND]
    )
    assert off.pins[Z] == pytest.approx(-40.0, abs=0.5)
    assert change["spindle_at_rest"] is False
    _until(workplace, lambda now: now[0]["spindle_at_rest"] is True, 6.0)
    workplace.accept("program.stop")


def test_line_and_progress_stay_known(workplace: Workplace, observer: Observer) -> None:
    """LinuxCNC nennt für die Fahrt nach oben keine Zeile. Der Fortschritt war dann unbekannt."""
    text = "G21 G90\nG1 X20 Z-60 F3000\nT1 M6\nG4 P0.3\nG0 X60\nM2\n"
    _start(workplace, text, _NO_LENGTH)
    watched = workplace.watch(lambda _now: workplace.rig.activity == "tool_change")
    up_at = watched[-1][0]
    # Der Weg nach oben dauert länger als eine halbe Sekunde.
    assert {program["line"] for at, program in watched if at > up_at - 0.5} == {3}
    seen = [program for _, program in (*watched, *workplace.watch(lambda _now: True))]
    assert seen[-1]["line"] == 3

    _confirm(workplace)
    seen += [
        program for _, program in workplace.watch(lambda _now: workplace.rig.activity == "idle")
    ]
    _assert_only_forward(seen)


def test_the_line_does_not_jump_back_after_the_change(
    workplace: Workplace, observer: Observer
) -> None:
    """Steht Z schon oben, fährt vor dem Wechsel nichts. LinuxCNC nannte danach wieder die Zeile
    davor, solange die Spindel hochlief. Im Einzelsatz bis zum nächsten Druck auf „Weiter“."""
    text = "G21 G90\nG1 X20 Z-10 F3000\nG53 G0 Z0\nT1 M6\nM3 S2000\nG4 P0.5\nG0 X60\nM2\n"
    asked = (_NO_LENGTH, "spindle_off")
    _start(workplace, text, *asked)
    _wait_for_the_change(workplace)
    waiting = workplace.program
    _confirm(workplace)
    seen = [
        program for _, program in workplace.watch(lambda _now: workplace.rig.activity == "idle")
    ]
    _assert_only_forward([waiting, *seen])

    workplace.accept("mdi.execute", line="M61 Q0")
    workplace.rig.until("idle")
    workplace.accept("program.set_single_block", enabled=True)
    try:
        _start(workplace, text, *asked)
        seen = []
        while workplace.rig.activity != "idle":
            seen.append(workplace.program)
            if workplace.rig.activity == "tool_change":
                _confirm(workplace)
            elif workplace.rig.activity == "program_paused":
                workplace.accept("program.resume")
        _assert_only_forward(seen)
    finally:
        workplace.accept("program.set_single_block", enabled=False)


# ---- Abbrechen -----------------------------------------------------------------------------------


def _press_stop(workplace: Workplace) -> None:
    workplace.accept("program.stop")


def _switch_off(workplace: Workplace) -> None:
    workplace.accept("machine.disable")


def _press_the_estop(workplace: Workplace) -> None:
    workplace.rig.press_estop()


@pytest.mark.parametrize("ends_it", [_press_stop, _switch_off, _press_the_estop])
def test_a_waiting_change_ends_for_good(
    workplace: Workplace, observer: Observer, ends_it: Callable[[Workplace], None]
) -> None:
    """# SAFETY: Danach fährt nichts von selbst weiter, auch nicht nach dem Wiedereinschalten oder
    mit einer Bestätigung, die zu spät kommt."""
    _start(workplace, "G21 G90\nT1 M6\nG0 X60\nM2\n")
    change = _wait_for_the_change(workplace)
    before = _while_waiting(observer)
    ends_it(workplace)
    workplace.rig.wait(lambda: not _pending(workplace), "kein offener Wechsel")
    assert not observer.samples()[-1].pins[TOOL_CHANGE]
    if workplace.rig.activity != "idle":
        workplace.accept("machine.enable")

    late = workplace.request("tool_change.confirm", event_id=change["event_id"], tool=1)
    assert late["reason"] == "wrong_program_state"
    time.sleep(1.0)
    assert not observer.samples()[-1].moved_since(before)
    assert workplace.program["state"] in {"aborted", "failed"}


@pytest.mark.parametrize(
    ("believed", "text"),
    [
        ("noch T1?", "G21 G90\nT1 M6\nG0 X20\nG0 X30\nT2 M6\nM2\n"),
        ("noch leer?", "G21 G90\nG0 X20\nG0 X30\nT2 M6\nM2\n"),
    ],
)
def test_after_an_aborted_change_the_next_start_asks_for_the_tool(
    workplace: Workplace, believed: str, text: str
) -> None:
    """# SAFETY: Der Bediener hat T2 schon eingesetzt und stoppt erst dann. LinuxCNC rechnet weiter
    mit dem, was vorher galt, und fragt nicht danach. T2 führe mit der falschen Länge (B-104)."""
    _start(workplace, text)
    if "T1" in text:
        assert _confirm(workplace) == 1
    assert _wait_for_the_change(workplace)["tool"]["tool"] == 2
    workplace.accept("program.stop")

    # Gleich darauf, ohne auf die Meldung zu warten. So kam ein schnelles Gerät ohne Frage durch.
    check = workplace.check()
    assert codes(check) == ["tool_change_aborted"]
    assert believed in check["findings"][0]["message"]
    assert workplace.start(check)["reason"] == "confirmation_required"

    # Diese Zeile überliest LinuxCNC. Sie ist kein Nachsehen.
    workplace.accept("mdi.execute", line="/M61 Q2")
    workplace.rig.until("idle")
    check = workplace.check()
    assert codes(check) == ["tool_change_aborted"]

    assert workplace.start(check, "tool_change_aborted")["status"] == "accepted"
    assert _confirm(workplace) == 2  # Nach T1 fragt es nicht. Genau deshalb die Frage.
    assert workplace.finish() == "finished"
    assert codes(workplace.check()) == []


def test_nobody_zeroes_z_with_the_length_of_the_tool_before(workplace: Workplace) -> None:
    """# SAFETY: Das nächste Programm verlangt T1. Er setzt es ein und drückt erst dann „Stopp“,
    weil Z noch nicht genullt ist. LinuxCNC rechnet weiter mit den 30 mm von T3. Damit genullt, fuhr
    T1 um 20 mm zu tief, ohne eine Frage."""
    # Ganz oben läge die Oberseite des Teils an der Spindelnase, und T1 führe dort immer hinein.
    workplace.type("G10 L2 P1 Z-40")
    workplace.forget()
    workplace.type("M61 Q3")
    workplace.type("G43 H3")
    _start(workplace, "G21 G90\nT1 M6\nG43 H1\nG0 X0 Y0\nG1 Z-15 F3000\nM2\n")
    assert _wait_for_the_change(workplace)["tool"]["tool"] == 1
    workplace.accept("program.stop")
    workplace.rig.until("idle")
    workplace.type("G53 G0 Z-50")

    refused = workplace.request("wcs.zero_axis", axis="z")
    assert refused["status"] == "rejected"
    assert "Bitte unter „Werkzeuge“ angeben, was wirklich in der Spindel" in refused["message"]
    # In MDI geht alles. Dann fragt der Start.
    workplace.type("G10 L20 P1 Z0")
    assert codes(workplace.check()) == ["origin_changed"]
    for line in ("M61 Q1", "G43 H1"):
        workplace.type(line)
    workplace.accept("wcs.zero_axis", axis="z")
    workplace.type("G53 G0 Z0")
    assert codes(workplace.check()) == []


def test_a_tool_put_in_by_hand_needs_a_speed_of_its_own(workplace: Workplace) -> None:
    """# SAFETY: So setzt man eines ohne Wechsler ein, das Wiki zeigt es selbst: von Hand, danach
    mit M61 nennen. „M3“ drehte dann T2 mit den 20000 von T1, und niemand fragte (B-289)."""
    for line in ("M61 Q1", "G43 H1", "M3 S20000", "M5", "M61 Q2", "G43 H2"):
        workplace.type(line)
    refused = workplace.request("mdi.execute", line="M3")
    assert (refused["status"], refused["reason"]) == ("rejected", "not_available")
    assert "Bitte eine nennen, etwa M3 S12000" in refused["message"]
    # Auch nicht in derselben Zeile. LinuxCNC nimmt zuerst das Werkzeug und schaltet dann ein.
    workplace.type("S20000")
    refused = workplace.request("mdi.execute", line="M61 Q1 G43 H1 M3")
    assert (refused["status"], refused["reason"]) == ("rejected", "not_available")
    assert refused["message"].startswith("Bitte eine Drehzahl nennen, etwa M3 S12000.")
    workplace.type("M61 Q1 G43 H1 M3 S8000")
    workplace.type("M5")


def test_a_stop_on_the_way_up_asks_for_nothing(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: Auch die Fahrt nach oben hält sofort an."""
    workplace.rig.move("G53 G0 X10 Y10 Z-100")
    begin = _start(workplace, "G21 G90\nT1 M6\nG0 X60\nM2\n")
    observer.wait_for(lambda sample: sample.pins[Z] > -80.0, "Z fährt hoch")
    workplace.accept("program.stop")
    stopped = observer.samples()[-1]
    assert stopped.pins[Z] < -60.0
    time.sleep(0.5)
    assert not observer.samples()[-1].moved_since(stopped)
    assert _requests(observer, begin) == []


# ---- Hilfen --------------------------------------------------------------------------------------


def _assert_only_forward(seen: list[dict[str, Any]]) -> None:
    """Zeile und Fortschritt eines Programms ohne Schleifen gehen nie zurück."""
    progress = [program["progress"] for program in seen if program["state"] == "active"]
    known = progress[next(i for i, value in enumerate(progress) if value is not None) :]
    assert None not in known
    assert known == sorted(known)
    lines = [program["line"] for program in seen if program["line"] is not None]
    assert lines == sorted(lines)


def _start(workplace: Workplace, text: str, *questions: str) -> float:
    """Lade, prüfe und starte ein Programm, und beantworte genau diese Fragen.

    Zurück kommt der Zeitpunkt vor dem Start."""
    workplace.load(text)
    check = workplace.check()
    asked = [found["code"] for found in check["findings"] if found["severity"] == "confirm"]
    assert asked == list(questions), check["findings"]
    begin = time.monotonic()
    assert workplace.start(check, *questions)["status"] == "accepted"
    return begin


def _pending(workplace: Workplace) -> list[dict[str, Any]]:
    """Worauf die Maschine wartet, so wie es jede Oberfläche sieht."""
    workplace.service.drain_events()
    pending = workplace.service.snapshot()["pending"]
    assert isinstance(pending, list)
    return pending


def _until(
    workplace: Workplace, condition: Callable[[list[dict[str, Any]]], bool], seconds: float
) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []

    def holds() -> bool:
        nonlocal seen
        seen = _pending(workplace)
        return condition(seen)

    workplace.rig.wait(holds, "offener Wechsel", seconds)
    return seen


def _wait_for_the_change(workplace: Workplace) -> dict[str, Any]:
    (change,) = _until(workplace, bool, 15.0)
    return change


def _confirm(workplace: Workplace) -> int:
    """Bestätige den nächsten Wechsel und nenne das verlangte Werkzeug."""
    change = _wait_for_the_change(workplace)
    tool: int = change["tool"]["tool"]
    workplace.accept("tool_change.confirm", event_id=change["event_id"], tool=tool)
    # Verlangt LinuxCNC gleich das nächste, darf das alte nicht noch einmal gemeint sein.
    _until(workplace, lambda now: change["event_id"] not in {entry["event_id"] for entry in now}, 5)
    return tool


def _since(observer: Observer, begin: float) -> list[Sample]:
    return [sample for sample in observer.samples() if sample.time >= begin]


def _while_waiting(observer: Observer) -> Sample:
    """Nenne einen Augenblick, in dem LinuxCNC schon auf das Werkzeug wartet.

    Unter Last hängt der Beobachter hinterher. Dann stammt seine letzte Zeile noch aus der Fahrt.
    """
    first = observer.wait_for(lambda sample: bool(sample.pins[TOOL_CHANGE]), "die Anforderung")
    return observer.wait_for(lambda sample: sample.time > first.time, "die Zeile danach")


def _rising(observer: Observer, begin: float) -> list[Sample]:
    """Jeder Augenblick, in dem Z am Ende der Kontur nach oben fährt."""
    request = _the_request(observer, begin)
    way = [
        sample
        for sample in _since(observer, begin)
        if sample.time <= request.time and sample.pins[X] > 159.9 and -59.9 < sample.pins[Z] < -0.1
    ]
    assert len(way) > 10
    return way


def _the_request(observer: Observer, begin: float) -> Sample:
    """Nenne den einzigen. Der Service sieht ihn manchmal, bevor der Beobachter ihn aufschreibt."""
    Rig.wait(lambda: bool(_requests(observer, begin)), "vom Beobachter aufgezeichnet", 2.0)
    (request,) = _requests(observer, begin)
    return request


def _requests(observer: Observer, begin: float) -> list[Sample]:
    """Jeder Augenblick, kurz nachdem LinuxCNC ein Werkzeug zu verlangen begann.

    Es ist jeweils die zweite Zeile. Steht der ganze Rechner kurz still, holt der Echtzeitteil
    danach alles auf einmal nach. In der ersten ist die Lage dann älter als die Anforderung.
    """
    samples = _since(observer, begin)
    return [
        after
        for (earlier, sample), after in zip(pairwise(samples), samples[2:], strict=False)
        if sample.pins[TOOL_CHANGE] and not earlier.pins[TOOL_CHANGE]
    ]
