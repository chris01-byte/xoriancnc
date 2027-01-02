"""Nach jedem Abbruch fährt das nächste Programm wie geprüft, gemessen am HAL (ADR-0025, B-81).

LinuxCNC liest weit voraus. Nach einem Abbruch rechnete es mit einem anderen Nullpunktsystem oder
einer anderen Werkzeuglänge weiter, als der Status nannte.
"""

from __future__ import annotations

import importlib
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from core.machine.offsets import Offsets
from core.simulator import linuxcnc_available
from tests.hal.observer import POSITIONS, Observer
from tests.hal.rig import ESTOP_CHAIN, Rig, halcmd
from tests.hal.workplace import Workplace, codes

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

PROBE = "G61\nF3000\nG0 X20 Y20 Z-30\nG1 X30 Y25\nM2\n"
# Genug Zeilen, dass LinuxCNC nicht schon am Ende angekommen ist.
_REST = "".join(f"G1 X{place % 7}\n" for place in range(2000)) + "M2\n"


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Workplace]:
    directory = tmp_path_factory.mktemp("rig")
    with Rig(repository_root, directory, ESTOP_CHAIN) as rig, Workplace(rig) as workplace:
        yield workplace


@pytest.fixture
def workplace(shared: Workplace) -> Workplace:
    shared.tidy_up()
    shared.rig.move("G10 L2 P2 X100 Y50 Z-10 R0")
    shared.forget()
    return shared


@pytest.fixture
def observer(workplace: Workplace, tmp_path: Path) -> Iterator[Observer]:
    with Observer(tmp_path / "samples.jsonl") as observer:
        yield observer


def _stop(workplace: Workplace) -> None:
    workplace.accept("program.stop")


def _estop(workplace: Workplace) -> None:
    workplace.rig.press_estop()
    workplace.rig.make_ready()


def _release_chain(workplace: Workplace) -> None:
    workplace.rig.trip_the_chain()
    workplace.rig.make_ready()


@pytest.mark.parametrize(
    ("read_ahead", "abort"),
    [
        ("G55", _stop),
        ("G55", _estop),
        ("G55", _release_chain),
        ("G43.1 Z-20", _estop),
        ("G10 L2 P1 X40", _estop),
        ("G92 X0", _release_chain),
    ],
)
def test_what_was_only_read_ahead_never_counts_unseen(
    workplace: Workplace, observer: Observer, read_ahead: str, abort: Callable[[Workplace], None]
) -> None:
    """# SAFETY: Die Prüfung nannte G54, die Achsen fuhren mit G55."""
    _run_into(workplace, f"G1 X100 F1500\n{read_ahead}\nG1 X0\n{_REST}")

    abort(workplace)

    assert workplace.rig.machine["active_wcs"] == "g54"
    _runs_as_checked(workplace, observer)


@pytest.mark.parametrize(
    ("beginning", "activity"),
    [("M0", "program_paused"), ("T1 M6", "tool_change"), ("M3 S1000\nG4 P5", "program")],
)
def test_a_stop_before_the_first_move_keeps_the_selected_system(
    workplace: Workplace, observer: Observer, beginning: str, activity: str
) -> None:
    """# SAFETY: LinuxCNC fiel auf den Stand des vorigen Laufs zurück, hier auf G54."""
    workplace.accept("tool.table.update", tools=[_tool()])
    workplace.run_to_the_end("G0 X10\nM2\n")
    workplace.accept("wcs.set_active", wcs="g55")
    _run_into(workplace, f"{beginning}\nG0 X20\nM2\n", activity)

    _stop(workplace)

    assert workplace.rig.machine["active_wcs"] == "g55"
    _runs_as_checked(workplace, observer)


def test_after_switching_off_the_display_still_shows_what_was_selected(
    workplace: Workplace,
) -> None:
    """# SAFETY: Vor der ersten Bewegung fiel LinuxCNC auf den vorigen Lauf zurück. Bis zur nächsten
    Referenzfahrt stand G54 ohne Länge da, gewählt waren G55 und 5 mm."""
    workplace.accept("tool.table.update", tools=[_tool()])
    workplace.run_to_the_end("G0 X10 Y10 Z-20\nG1 X20 F3000\nM2\n")
    workplace.accept("wcs.set_active", wcs="g55")
    workplace.rig.move("G43.1 Z5")
    names = ("active_wcs", "offsets", "tool_offset")
    shown = {name: workplace.rig.runtime.machine[name] for name in names}
    work = workplace.rig.runtime.machine["position"]["work"]
    _run_into(workplace, "T1 M6\nG0 X20\nM2\n", "tool_change")

    workplace.rig.accept("machine.disable")
    workplace.rig.until("off")
    time.sleep(0.5)

    machine = workplace.rig.runtime.machine
    assert {name: machine[name] for name in names} == shown
    # Vor dem Wechsel ist Z von -20 nach ganz oben gefahren.
    raised = work | {"z": work["z"] + 20.0}
    assert machine["position"]["work"] == pytest.approx(raised, abs=0.001)
    workplace.rig.make_ready()


def test_after_a_run_the_next_typed_feed_sets_off_at_once(workplace: Workplace) -> None:
    """Jeder Lauf endet mit „M5 S0“, und danach wartete LinuxCNC auf eine Spindel, die aus ist. Die
    Achse fuhr erst los, wenn niemand mehr damit rechnete (B-240)."""
    workplace.run_to_the_end("S9000 M3\nG1 X30 F3000\nM2\n")
    runtime = workplace.rig.runtime
    begin, latest = runtime.position()["x"], time.monotonic() + 1.0
    workplace.accept("mdi.execute", line="G53 G1 X50 F3000")
    while abs(runtime.position()["x"] - begin) < 0.01:
        assert time.monotonic() < latest, "Der Vorschub wartet."
        time.sleep(0.01)
    workplace.rig.until("idle")


def test_a_typed_line_after_a_stop_goes_where_the_display_says(workplace: Workplace) -> None:
    """Die Achse fuhr um die ganze Werkzeuglänge tiefer, als die Anzeige versprach."""
    workplace.rig.move("G43.1 Z40")
    _run_into(workplace, f"G1 X100 F1500\nG49\nG1 X0\n{_REST}")
    _stop(workplace)

    workplace.rig.move("G0 Z-60")

    position = workplace.rig.machine["position"]
    assert position["work"]["z"] == pytest.approx(-60.0, abs=0.01)  # type: ignore[index]
    assert position["machine"]["z"] == pytest.approx(-20.0, abs=0.01)  # type: ignore[index]


@pytest.mark.parametrize(
    ("read_ahead", "steps", "abort"),
    [
        ("G91", "G1 X0.01\nG1 X-0.01\n", _stop),
        ("G91", "G1 X0.01\nG1 X-0.01\n", _release_chain),
        ("G20", "G1 X2\nG1 X2.01\n", _stop),
        ("G20", "G1 X2\nG1 X2.01\n", _estop),
    ],
)
def test_a_typed_line_after_an_abort_is_absolute_and_in_millimetres(
    workplace: Workplace, read_ahead: str, steps: str, abort: Callable[[Workplace], None]
) -> None:
    """# SAFETY: Das Programm hatte die Zeile nie erreicht. Aus getippten 3 mm wurden 76,2."""
    # LinuxCNC liest rund 3000 Sätze voraus. Am Ende stellte M2 alles wieder zurück.
    _run_into(workplace, f"G1 X100 F1500\n{read_ahead}\n{steps * 2500}M2\n")

    abort(workplace)
    # Nach einer Referenzfahrt steht X auf 0. Der erste Weg allein zeigte dort kein G91.
    workplace.rig.move("G0 X5")
    workplace.rig.move("G0 X3")

    assert _machine_position(workplace)["x"] == pytest.approx(3.0, abs=0.01)


def test_a_stop_never_falls_back_to_the_program_before(workplace: Workplace) -> None:
    """# SAFETY: „G91 G28 Z0“ steht am Ende vieler Programme. Ein Stopp im nächsten, noch vor dessen
    erster Bewegung, brachte dieses G91 zurück."""
    workplace.accept("tool.table.update", tools=[_tool()])
    workplace.run_to_the_end("G0 X10 Y10 Z-20\nG91 G28 Z0\nM30\n")
    _run_into(workplace, "T1 M6\nG0 X20\nM2\n", "tool_change")
    _stop(workplace)

    workplace.rig.move("G0 X12 Z-12")

    position = _machine_position(workplace)
    assert (position["x"], position["z"]) == pytest.approx((12.0, -12.0), abs=0.01)


def test_the_line_number_is_no_unit(workplace: Workplace) -> None:
    """# SAFETY: Nach einem Programm mit genau 200 Zeilen galt Zoll, und aus 12 mm wurden 304,8."""
    text = "G0 X10\nG1 X100 F600\n" + "(leer)\n" * 197 + "M2\n"
    assert text.count("\n") == 200
    _run_into(workplace, text)
    _stop(workplace)

    workplace.rig.move("G0 X12")

    assert _machine_position(workplace)["x"] == pytest.approx(12.0, abs=0.01)


@pytest.mark.parametrize("read_ahead", ["G92 X0", "G92.1", "G52 X1", "G10 L20 P1 X0"])
def test_after_a_stop_zero_is_where_the_program_had_it(
    workplace: Workplace, read_ahead: str
) -> None:
    """# SAFETY: Sie lag bei X 50. Nach dem Stopp vor einem nie erreichten G92 galt X 70."""
    for line in ("G53 G0 X50 Y50 Z-20", "G10 L2 P1 X55 Y50 Z0"):
        workplace.rig.move(line)
    _run_into(workplace, f"G52 X-5\nG1 X20 F300\n{read_ahead}\nG1 X0\n{_REST}")

    _stop(workplace)

    after = _offsets(workplace)
    assert after.zero_point == pytest.approx((50.0, 50.0, 0.0), abs=0.001)
    assert any(after.g92)


@pytest.mark.parametrize(
    "program", ["G20 G90 G17\nM3 S1000\nG0 X\nM2\n", "G91\nG28 Z\nG90\nM2\n"], ids=["G20", "G91"]
)
def test_a_program_that_never_ran_leaves_nothing_behind(workplace: Workplace, program: str) -> None:
    """# SAFETY: Der Start war abgelehnt, das Programm hieß weiter „geladen“, und aus getippten 2 mm
    wurden 50,8. Ein G91 blieb nur in jedem zweiten Versuch liegen."""
    for _attempt in range(4):
        workplace.rig.move("G53 G0 Z0")  # Sonst fragt der Start, ob der Fräser noch im Teil steckt.
        workplace.rig.move("G53 G0 X20 Y20 Z-10")
        workplace.load(program)
        check = workplace.check()
        assert codes(check) == ["preview_failed"], check["findings"]
        workplace.start(check, "preview_failed")
        workplace.rig.until("idle")

        workplace.rig.move("G0 X2")

        assert _machine_position(workplace)["x"] == pytest.approx(2.0, abs=0.01)


def test_after_a_stop_while_aligning_zero_is_where_the_program_had_it(workplace: Workplace) -> None:
    """# SAFETY: Nach dem Not-Aus nennt LinuxCNC beim Abgleich 50 ms lang ein G92, das es nur
    vorausgelesen hatte. Kam genau da ein Stopp, galt es ab jetzt."""
    linuxcnc = importlib.import_module("linuxcnc")  # Unser Status käme dafür zu spät.
    rig, stat = workplace.rig, linuxcnc.stat()
    rig.move("G53 G0 X50 Y50 Z-20")
    rig.move("G10 L2 P1 X55 Y50 Z0")
    _run_into(workplace, f"G52 X-5\nG1 X20 F300\nG92 X0 Z0\nG55\nG1 X0\n{_REST}")
    _set_estop_chain(closed=False)
    rig.until("estop")
    _set_estop_chain(closed=True)
    rig.accept("machine.enable")
    rig.accept("axis.home", axis="all")
    rig.until("homing")

    stat.poll()
    g92 = stat.g92_offset
    while stat.g92_offset == g92:
        assert rig.activity != "idle", "den Augenblick verpasst"
        time.sleep(0.002)
        stat.poll()
    rig.accept("program.stop")
    rig.until("idle")

    assert _offsets(workplace).zero_point == pytest.approx((50.0, 50.0, 0.0), abs=0.001)


def test_after_a_stop_nothing_moves(workplace: Workplace, observer: Observer) -> None:
    """# SAFETY: Auch nicht, was die Fräserradiuskorrektur noch zurückhielt."""
    workplace.accept("tool.table.update", tools=[_tool()])
    workplace.rig.move("M61 Q1")
    _run_into(
        workplace, "G41 D1\nG1 X100 F1500\n" + "G1 Y60\nG1 X20\nG1 Y20\nG1 X90\n" * 9 + "G40\nM2\n"
    )
    _stop(workplace)
    stopped_at = time.monotonic()

    time.sleep(1.0)
    workplace.rig.move("G4 P0")

    for pin in POSITIONS:
        places = [sample.pins[pin] for sample in observer.samples() if sample.time >= stopped_at]
        assert max(places) - min(places) < 1e-6


def _machine_position(workplace: Workplace) -> dict[str, float]:
    return workplace.rig.machine["position"]["machine"]  # type: ignore[index]


def _offsets(workplace: Workplace) -> Offsets:
    return workplace.rig.runtime.basis().start.offsets


def _run_into(workplace: Workplace, text: str, activity: str = "program") -> None:
    workplace.load(text, "first.ngc")
    check = workplace.check()
    response = workplace.start(check, *(finding["code"] for finding in check["findings"]))
    assert response["status"] == "accepted", response
    workplace.rig.until(activity)
    time.sleep(1.0)


def _runs_as_checked(workplace: Workplace, observer: Observer) -> None:
    """Prüfe und fahre ein kurzes Programm. Es bleibt genau in den Grenzen der Prüfung."""
    workplace.load(PROBE)
    check = workplace.check()
    begin = time.monotonic()
    response = workplace.start(check, *(finding["code"] for finding in check["findings"]))
    assert response["status"] == "accepted", response
    assert workplace.finish() == "finished"
    time.sleep(0.05)
    for name, pin in zip("xyz", POSITIONS, strict=True):
        places = [sample.pins[pin] for sample in observer.samples() if sample.time >= begin]
        extent = check["axes"][name]
        assert min(places) == pytest.approx(extent["min_mm"], abs=0.05), name
        assert max(places) == pytest.approx(extent["max_mm"], abs=0.05), name


def _set_estop_chain(*, closed: bool) -> None:
    subprocess.run(["halcmd", "sets", "estop-chain", str(int(closed))], check=True)
    time.sleep(0.2)


def _tool() -> dict[str, object]:
    return {
        "tool": 1,
        "pocket": 1,
        "type": "end_mill",
        "length_mm": 0.0,
        "diameter_mm": 4.0,
        "comment": "",
    }


@pytest.mark.parametrize("line", ["G53 G1 X9999 F1500", "G0 XO", "G0 G1 X5 F1500"])
def test_a_typing_error_says_that_the_spindle_went_off(workplace: Workplace, line: str) -> None:
    """# SAFETY: LinuxCNC hält nach einer falschen Zeile alles an. „Abgelehnt“ klang, als wäre
    nichts geschehen, und das nächste G1 fuhr 35 mm mit stehendem Fräser (B-270)."""
    rig = workplace.rig
    rig.move("M3 S6000")
    assert halcmd("getp", "spindle.0.on") == "TRUE"

    answer = rig.request("mdi.execute", line=line)
    assert answer.reason == "not_executed"
    assert str(answer.message).startswith("Die Spindel ist dabei ausgegangen. ")
    assert "LinuxCNC" in str(answer.message), "Der Grund steht dahinter."
    rig.until("idle")
    assert halcmd("getp", "spindle.0.on") == "FALSE"

    # Die nächste Zeile läuft wieder, und von der Spindel ist nicht noch einmal die Rede.
    again = rig.request("mdi.execute", line=line)
    assert "Spindel" not in str(again.message)
