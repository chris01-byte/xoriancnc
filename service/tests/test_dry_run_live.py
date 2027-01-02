"""Steht Z im Probelauf wirklich still? Am echten LinuxCNC, gemessen am HAL (ADR-0032, P08).

An einer nachgebildeten Karte prüfen es ``test_mesa_machine.py`` und ``test_mesa_driver.py``.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pytest

from core.simulator import linuxcnc_available
from core.state_machine import RunMode
from tests.hal.observer import (
    AXES_ON,
    POSITIONS,
    REAL_Z,
    SPINDLE_COMMAND,
    SPINDLE_OUTPUT,
    Z_LOCK,
    Observer,
    Sample,
)
from tests.hal.rig import ESTOP_CHAIN, Rig, halcmd
from tests.hal.workplace import Workplace, codes

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

STANDS_WITHIN_MM = 0.001


def _tool(number: int, length_mm: float) -> dict[str, object]:
    return {
        "tool": number,
        "pocket": number,
        "type": "end_mill",
        "length_mm": length_mm,
        "diameter_mm": 6.0,
        "comment": "",
    }


TOOLS = [*(_tool(number, 10.0 * number) for number in (1, 2, 3)), _tool(4, 60.0), _tool(99, 40.0)]
"""T4 ist so lang, dass es selbst ganz oben noch in ein hohes Teil reicht. T99 ist der Taster."""


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Rig]:
    directory = tmp_path_factory.mktemp("rig")
    with Rig(repository_root, directory, custom_hal=ESTOP_CHAIN, tools=TOOLS) as rig:
        yield rig


@pytest.fixture
def rig(shared: Rig) -> Rig:
    shared.tidy_up()
    shared.move("M61 Q1 G43 H1")
    shared.move("G53 G0 X5 Y5 Z-30")
    shared.runtime.drain_events()
    return shared


@pytest.fixture
def observer(rig: Rig, tmp_path: Path) -> Iterator[Observer]:
    with Observer(tmp_path / "samples.jsonl") as observer:
        yield observer


@dataclass(frozen=True)
class Seen:
    """Was Achsen und Ausgänge taten, solange Z gesperrt war."""

    samples: list[Sample]

    @property
    def z_moved_mm(self) -> float:
        places = [sample.pins[REAL_Z] for sample in self.samples]
        return max(places) - min(places)

    @property
    def believed_depth_mm(self) -> float:
        return min(sample.pins[POSITIONS[2]] for sample in self.samples)

    @property
    def x_travelled_mm(self) -> float:
        places = [sample.x for sample in self.samples]
        return max(places) - min(places)

    def any(self, pin: str) -> bool:
        return any(sample.pins[pin] for sample in self.samples)


def _dry(rig: Rig, text: str) -> None:
    rig.load_program(text)
    rig.accept("program.start", mode="z_locked")


def _held(observer: Observer, since: float) -> Seen:
    """Alles vom Sperren bis zum Lösen, und den Augenblick danach dazu: Springt sie, dann da."""
    samples = [sample for sample in observer.samples() if sample.time >= since]
    held = [index for index, sample in enumerate(samples) if sample.pins[Z_LOCK]]
    assert held, "Die Sperre griff nie."
    assert held == list(range(held[0], held[-1] + 1)), "Dazwischen ließ sie los."
    return Seen(samples[held[0] : held[-1] + 15])


# ---- Sieben Arten von Programmen -----------------------------------------------------------------

PROGRAMS = {
    "plain": "M3 S3000\nG0 X20 Y20 Z-20\nG1 Z-40 F900\nG1 X60 F1500\nG0 Z-10\nM5\nM2\n",
    "another system": (
        "M3 S3000\nG10 L2 P2 X5 Y5 Z-10\nG55\nG0 X20 Y20 Z-20\nG1 X60 F1500\nG54\nM2\n"
    ),
    "machine coordinates": (
        "G53 G0 Z0\nM3 S3000\nG0 X20 Y20\nG1 Z-60 F1500\nG1 X60\nG53 G0 Z0\nM2\n"
    ),
    "a fixed place": "M3 S3000\nG0 X50 Y50 Z-30\nG28 X50 Y50 Z-10\nG1 X30 F1500\nM2\n",
    "a shift": ("G0 X40 Y40 Z-10\nG92 X0 Y0 Z0\nM3 S3000\nG1 Z-25 F900\nG1 X20 F1500\nG92.1\nM2\n"),
    "two tools": (
        "T2 M6\nG43 H2\nM3 S3000\nG0 X20 Y20 Z-40\nG1 X50 F1500\n"
        "T3 M6\nG43 H3\nM3 S2000\nG0 X30 Z-60\nG1 X60 F1500\nG49\nM2\n"
    ),
    "no end and the spindle on": "M3 S3000\nG0 X20 Y20 Z-50\nG1 X50 F1500\n%\n",
}


@pytest.mark.parametrize("kind", PROGRAMS)
def test_z_stands_still_whatever_the_program_says(rig: Rig, observer: Observer, kind: str) -> None:
    """# SAFETY: P08, Abnahme zu B-01. Das Programm läuft dabei ganz durch, und danach ist die
    Maschine bereit, ohne dass etwas springt."""
    text = PROGRAMS[kind]
    begin = time.monotonic()
    _dry(rig, f"%\n{text}" if text.endswith("%\n") else text)
    rig.until("idle", 40.0)
    time.sleep(0.1)
    seen = _held(observer, begin)

    assert seen.z_moved_mm < STANDS_WITHIN_MM
    assert seen.believed_depth_mm < -15.0, "LinuxCNC glaubt, dass es hinunterfährt."
    assert seen.x_travelled_mm > 25.0
    assert seen.any(SPINDLE_COMMAND)
    assert not seen.any(SPINDLE_OUTPUT)
    assert rig.runtime.machine is not None
    assert rig.runtime.machine["program"]["state"] == "finished"  # type: ignore[index]
    assert rig.runtime.machine["z_lock"] is None
    assert [event["name"] for event in rig.events() if event["severity"] == "error"] == []


def test_afterwards_the_same_program_really_goes_down(rig: Rig, observer: Observer) -> None:
    """Der Probelauf darf nichts hinterlassen, was den echten Lauf ändert (B-22)."""
    _dry(rig, PROGRAMS["plain"])
    rig.until("idle", 40.0)
    begin = time.monotonic()
    rig.accept("program.start")
    rig.until("idle", 40.0)

    samples = [sample for sample in observer.samples() if sample.time >= begin]
    assert min(sample.pins[REAL_Z] for sample in samples) == pytest.approx(-30.0, abs=0.1)
    assert any(sample.pins[SPINDLE_OUTPUT] for sample in samples)
    assert not any(sample.pins[Z_LOCK] for sample in samples)


# ---- Anhalten mitten im Lauf ---------------------------------------------------------------------

LONG = "M3 S3000\nG0 Z-50\nG1 X200 F1500\nG1 X20\nM2\n"


def _deep_in(rig: Rig, observer: Observer) -> float:
    begin = time.monotonic()
    _dry(rig, LONG)
    observer.wait_for(lambda sample: sample.pins[Z_LOCK] and sample.x > 30.0, "X unterwegs")
    return begin


def test_a_stop_lets_go_without_a_jump(rig: Rig, observer: Observer) -> None:
    begin = _deep_in(rig, observer)
    rig.accept("program.stop")
    rig.until("idle")
    time.sleep(0.1)
    seen = _held(observer, begin)

    assert seen.z_moved_mm < STANDS_WITHIN_MM
    assert not seen.any(SPINDLE_OUTPUT)
    rig.move("G53 G0 Z-5")
    assert float(halcmd("getp", "joint.2.pos-fb")) == pytest.approx(-5.0, abs=0.001)
    assert observer.samples()[-1].pins[REAL_Z] == pytest.approx(
        seen.samples[0].pins[REAL_Z] - 5.0, abs=0.001
    )


@pytest.mark.parametrize("rapid", [0, 10])
def test_a_stop_is_confirmed_as_soon_as_everything_stands(
    rig: Rig, observer: Observer, rapid: int
) -> None:
    """# SAFETY: Die gedachte Achse kam im Eilgang zurück. Hatte der Bediener ihn heruntergestellt,
    hieß es nach 5 s „Not-Aus benutzen!“, und bei null kam sie nie an (B-381)."""
    begin = _deep_in(rig, observer)
    rig.accept("override.set", target="rapid", value=rapid)
    try:
        pressed = time.monotonic()
        rig.accept("program.stop")
        confirmed = time.monotonic()
        assert confirmed - pressed < 1.5
        assert rig.activity == "moving"
        rig.accept("program.stop")
        assert time.monotonic() - confirmed < 0.5, "Auch der zweite Druck gilt als erfüllt."
        rig.until("idle", 6.0)
        seen = _held(observer, begin)
        assert seen.z_moved_mm < STANDS_WITHIN_MM
        after = [sample for sample in observer.samples() if sample.time > confirmed]
        assert max(s.x for s in after) - min(s.x for s in after) < STANDS_WITHIN_MM
        assert rig.runtime.machine is not None
        program = cast(Mapping[str, object], rig.runtime.machine["program"])
        assert (program["state"], program["line"]) == ("aborted", 3)

        # Für den Bediener zählt der Regler danach wieder.
        rig.accept("override.set", target="rapid", value=10)
        began = time.monotonic()
        rig.accept("mdi.execute", line="G53 G0 Z-10")
        rig.until("idle", 20.0)
        assert time.monotonic() - began > 1.5
    finally:
        rig.accept("override.set", target="rapid", value=100)


@pytest.mark.parametrize("how", ["estop", "switched off", "the chain"])
def test_without_power_it_lets_go_by_itself(rig: Rig, observer: Observer, how: str) -> None:
    """# SAFETY: LinuxCNC nimmt dann keine Zeile mehr an. Es muss die wirkliche Lage von selbst
    übernehmen, sonst spränge die Achse beim nächsten Einschalten um 50 mm."""
    begin = _deep_in(rig, observer)
    if how == "estop":
        rig.press_estop()
    elif how == "switched off":
        rig.accept("machine.disable")
    else:
        rig.trip_the_chain()
    off = observer.wait_for(lambda sample: not sample.pins[AXES_ON], "ohne Strom")
    free = observer.wait_for(lambda sample: not sample.pins[Z_LOCK], "frei")
    assert free.time - off.time < 0.3
    seen = _held(observer, begin)
    assert seen.z_moved_mm < STANDS_WITHIN_MM
    assert not seen.any(SPINDLE_OUTPUT)
    assert free.pins[POSITIONS[2]] == pytest.approx(free.pins[REAL_Z], abs=STANDS_WITHIN_MM)

    # Erst die Referenzfahrt bewegt Z wieder.
    again = time.monotonic()
    rig.accept("machine.enable")
    time.sleep(0.3)
    samples = [sample for sample in observer.samples() if sample.time >= again]
    assert max(s.pins[REAL_Z] for s in samples) - min(s.pins[REAL_Z] for s in samples) < (
        STANDS_WITHIN_MM
    )
    assert not any(sample.pins[SPINDLE_OUTPUT] for sample in samples)
    rig.make_ready()


# ---- Werkzeuge -----------------------------------------------------------------------------------


def test_nobody_changes_a_tool_and_the_right_one_is_named_afterwards(rig: Rig) -> None:
    """# SAFETY: Sonst führe das nächste Programm mit der Länge von T3 und dem Fräser T1."""
    _dry(rig, PROGRAMS["two tools"])
    seen = set()
    while rig.activity != "idle":
        machine = rig.runtime.machine
        assert machine is not None
        seen.add((rig.activity, machine["tool"]["number"], machine["tool_change"] is None))  # type: ignore[index]
        time.sleep(0.005)

    assert seen <= {("program", 1, True), ("moving", 1, True)}
    assert halcmd("getp", "iocontrol.0.tool-number") == "1"
    machine = rig.runtime.machine
    assert machine is not None
    assert machine["offsets"]["tool"]["z"] == pytest.approx(10.0)  # type: ignore[index]
    passed = [event["message"] for event in rig.events() if event["name"] == "tool_change_passed"]
    assert len(passed) == 2
    assert str(passed[0]).startswith("Nicht wechseln: Im Probelauf bleibt T1 in der Spindel.")


def test_without_power_the_tool_comes_right_after_homing(rig: Rig, observer: Observer) -> None:
    """# SAFETY: Bis dahin nennt der Status trotzdem das wirkliche."""
    _dry(rig, "T2 M6\nG43 H2\nM3 S3000\nG0 Z-40\nG1 X200 F1500\nM2\n")
    observer.wait_for(lambda sample: sample.pins[Z_LOCK] and sample.x > 30.0, "X unterwegs")
    assert halcmd("getp", "iocontrol.0.tool-number") == "2"
    rig.accept("machine.disable")
    assert rig.runtime.machine is not None
    assert rig.runtime.machine["tool"]["number"] == 1  # type: ignore[index]

    rig.make_ready()
    assert halcmd("getp", "iocontrol.0.tool-number") == "1"
    assert rig.runtime.machine["offsets"]["tool"]["z"] == pytest.approx(10.0)  # type: ignore[index]


@pytest.mark.parametrize("how", ["estop", "switched off"])
def test_a_length_measured_while_it_is_off_counts_after_homing(rig: Rig, how: str) -> None:
    """# SAFETY: „So rechnet die Steuerung ab sofort“, hieß es, und nach der Referenzfahrt galt
    wieder die alte Länge. Die Spitze stand 15 mm zu tief (B-389)."""
    with Workplace(rig) as workplace:
        _dry(rig, "T2 M6\nG43 H2\nM3 S3000\nG0 Z-40\nG1 X200 F1500\nM2\n")
        rig.wait(lambda: float(halcmd("getp", "joint.0.pos-fb")) > 30.0, "X unterwegs")
        rig.press_estop() if how == "estop" else rig.accept("machine.disable")
        rig.wait(lambda: rig.activity in {"off", "estop"}, "aus")
        workplace.accept("tool.table.update", tools=[_tool(1, 25.0), *TOOLS[1:]])
        try:
            rig.make_ready()
            rig.move("G90 G54 G0 Z-60")
            assert float(halcmd("getp", "joint.2.pos-fb")) == pytest.approx(-35.0, abs=0.01)
        finally:
            workplace.accept("tool.table.update", tools=TOOLS)


def test_a_tool_that_is_not_in_the_table_gets_no_dry_run_and_leaves_no_dead_end(rig: Rig) -> None:
    """# SAFETY: LinuxCNC nennt nur eines aus seiner Tabelle. Danach scheiterte jede Zeile, das
    Nullen und sogar „Was steckt?“ (B-394)."""
    text = "T2 M6\nG43 H2\nM3 S3000\nG0 Z-40\nG1 X200 F1500\nM2\n"
    with Workplace(rig) as workplace:
        workplace.load(text)
        workplace.accept("tool.table.update", tools=TOOLS[1:])
        try:
            assert codes(workplace.check("z_locked"))[0] == "tool_missing"
            assert "tool_missing" not in codes(workplace.check())
            workplace.accept("tool.table.update", tools=TOOLS)

            # Verschwindet es erst danach, gilt die Spindel als leer.
            assert workplace.start(workplace.check("z_locked"))["status"] == "accepted"
            rig.wait(lambda: float(halcmd("getp", "joint.0.pos-fb")) > 30.0, "X unterwegs")
            rig.accept("machine.disable")
            workplace.accept("tool.table.update", tools=TOOLS[1:])
            rig.make_ready()
            assert halcmd("getp", "iocontrol.0.tool-number") == "0"
            rig.move("G53 G0 Z-5")
            workplace.accept("tool.set_in_spindle", tool=2)
            assert halcmd("getp", "iocontrol.0.tool-number") == "2"
        finally:
            workplace.accept("tool.table.update", tools=TOOLS)


# ---- Vom Startdialog aus -------------------------------------------------------------------------

_HIGH = "G54\nG43 H1\nM3 S3000\nG0 X0 Y0\nG0 Z5\nG1 Z-2 F900\nG1 X30\nG0 Z10\nM2\n"
_FLAT = "G55\nG43 H1\nM3 S3000\nG0 Z5\nG0 X5 Y5\nG1 Z-2 F900\nG1 X30\nG0 Z5\nM2\n"


def test_beside_a_high_part_the_safe_approach_leaves_no_question(
    rig: Rig, observer: Observer
) -> None:
    """Der Fall, für den es gedacht ist: Das erste Programm endet über dem hohen Teil, und das
    zweite beginnt mit „G0 Z5“ am flachen. Ohne „Sicher anfahren“ führe es 30 mm tief hinein."""
    rig.move("G10 L2 P1 X60 Y60 Z-60 R0")
    rig.move("G10 L2 P2 X200 Y60 Z-95 R0")
    with Workplace(rig) as workplace:
        workplace.forget()
        assert workplace.run_to_the_end(_HIGH) == "finished"
        workplace.load(_FLAT)
        assert codes(workplace.check()) == ["low_start"]
        check = workplace.check("safe_approach")
        assert codes(check) == []
        assert check["first_cut"] == {"x_mm": pytest.approx(5.0), "y_mm": pytest.approx(5.0)}

        begin = time.monotonic()
        assert workplace.start(check)["status"] == "accepted"
        assert workplace.finish() == "finished"
        assert workplace.program["mode"] == "safe_approach"
    samples = [sample for sample in observer.samples() if sample.time >= begin]
    beside = [sample for sample in samples if sample.x < 204.0]
    assert beside and min(sample.pins[REAL_Z] for sample in beside[20:]) > -50.0
    assert min(sample.pins[REAL_Z] for sample in samples) == pytest.approx(-87.0, abs=0.1)


def test_a_dry_run_asks_for_no_length_and_remembers_nothing(rig: Rig) -> None:
    """Danach kommen die Fragen zum echten Start noch alle."""
    with Workplace(rig) as workplace:
        workplace.forget()
        text = "G49\nM3 S3000\nG0 X20 Y20 Z-20\nG1 Z-40 F900\nG1 X60\nM2\n"
        workplace.load(text)
        asked = codes(workplace.check())
        assert "tool_length_unused" in asked
        assert codes(workplace.check("z_locked")) == []
        places = rig.runtime.notes.now.places

        assert workplace.run_to_the_end(text, mode="z_locked") == "finished"
        assert rig.runtime.notes.now.places == places
        assert codes(workplace.check()) == asked


def test_who_starts_a_dry_run_from_half_way_up_is_told_why_it_cannot(rig: Rig) -> None:
    """# SAFETY: „G10 L20 Z0“ legte den Nullpunkt sonst ganz nach oben, und dort bliebe er."""
    with Workplace(rig) as workplace:
        workplace.load("G10 L20 P1 Z0\nG0 X20 Y20\nG1 Z-5 F900\nG1 X60\nM2\n")
        for mode in ("z_locked", "safe_approach"):
            check = workplace.check(mode)  # type: ignore[arg-type]
            assert codes(check)[0] == "depends_on_start"
            assert check["findings"][0]["line"] == 1
            assert workplace.start(check, *codes(check))["reason"] == "start_blocked"
        assert "depends_on_start" not in codes(workplace.check())


_SECOND_CUT = (
    "G54\nG43 H1\nM3 S3000\nG0 Z5\nG0 X50 Y50\nG1 Z-2 F900\nG1 X60\nG0 Z5\n{0}"
    "G1 Z-2\nG91 G1 X8\nG90\nG0 Z5\nM2\n"
)
_KEEPS_THE_START = {
    "#5420": ("#1=#5420\n#2=#5421\n", "G0 X#1 Y#2\n"),
    "G28.1": ("G28.1\n", "G28 X60 Y50\nG0 Z5\n"),
    "G30.1": ("G30.1\n", "G30 X60 Y50\nG0 Z5\n"),
    "G10 L2": ("#1=#5420\nG10 L2 P3 X#1 Y0 Z-60\n", "G56\nG0 X5 Y5\nG0 Z5\n"),
    # Es endet richtig, nur hinein geht es dort, wo das Werkzeug beim Start stand (B-399).
    "where it begins": (
        "#1=#5420\n#2=#5421\n",
        "G0 X#1 Y#2\nG0 Z-2\nG1 X80 Y50\nG0 Z5\n",
    ),
    # Die Antastplatte liegt unter dem Werkzeug. Getastet hat es dann daneben (B-398).
    "G38.2": ("G38.2 Z-5 F900\nG0 Z20\n", "G0 X80 Y50\n"),
}


@pytest.mark.parametrize("keeps", _KEEPS_THE_START)
def test_a_later_cut_at_the_place_of_the_start_refuses_the_approach(rig: Rig, keeps: str) -> None:
    """# SAFETY: Verglichen war nur der erste Schnitt, und der zweite lag 90 mm daneben (B-391)."""
    begin, later = _KEEPS_THE_START[keeps]
    rig.move("G10 L2 P1 X10 Y10 Z-60 R0")
    rig.move("G53 G0 X150 Y120")
    with Workplace(rig) as workplace:
        workplace.forget()
        workplace.load(begin + _SECOND_CUT.format(later))
        check = workplace.check("safe_approach")
        assert codes(check)[0] == "depends_on_start"
        assert workplace.start(check, *codes(check))["reason"] == "start_blocked"
        # Und ohne den Anfang, der sich die Stelle merkt, geht es.
        workplace.load(_SECOND_CUT.format("G0 X80 Y50\n"))
        assert "depends_on_start" not in codes(workplace.check("safe_approach"))


def test_where_the_very_top_is_not_high_enough_the_dialog_asks(rig: Rig) -> None:
    """# SAFETY: Der Service kannte das Teil und seine Höhe, riet zu „Sicher anfahren“, und die
    Spitze fuhr 20 mm unter der Oberkante hindurch (B-392)."""
    rig.move("G10 L2 P1 X60 Y60 Z-40 R0")
    rig.move("G10 L2 P2 X250 Y60 Z-95 R0")
    with Workplace(rig) as workplace:
        workplace.forget()
        rig.move("G53 G0 Z0")
        assert workplace.run_to_the_end(_HIGH) == "finished"
        rig.move("G53 G0 Z0")
        rig.move("G53 G0 X10 Y60")
        rig.move("M61 Q4 G43 H4")
        workplace.load(_FLAT.replace("H1", "H4"))
        for mode, line in (("safe_approach", None), ("z_locked", 5)):
            check = workplace.check(mode)  # type: ignore[arg-type]
            (finding,) = [one for one in check["findings"] if one["code"] == "low_start"]
            assert finding["line"] == line
            assert "ganz oben" in finding["message"] and "gefräst hat (G54)" in finding["message"]
            assert workplace.start(check)["reason"] == "confirmation_required"
        normal = workplace.check()
        assert all("„Sicher anfahren“" not in one["message"] for one in normal["findings"])
        # Mit dem kurzen ist nichts zu fragen.
        rig.move("M61 Q1 G43 H1")
        workplace.load(_FLAT)
        assert codes(workplace.check("safe_approach")) == []


def test_a_program_goes_over_its_own_high_part_with_a_question(rig: Rig) -> None:
    """# SAFETY: Es fräst das hohe Teil mit dem kurzen Fräser und fährt dann mit dem langen ganz
    oben hindurch zum flachen. Im Probelauf ist vielleicht von Anfang an der lange drin (B-400)."""
    rig.move("G10 L2 P1 X60 Y60 Z-40 R0")
    rig.move("G10 L2 P2 X250 Y60 Z-95 R0")
    first_across = _FLAT.replace("G0 Z5\nG0 X5 Y5\n", "G0 X5 Y5\nG0 Z5\n")
    both = _HIGH.replace("M2\n", "") + "T4 M6\n" + first_across.replace("H1", "H4")
    with Workplace(rig) as workplace:
        workplace.forget()
        rig.move("G53 G0 Z0")
        rig.move("G53 G0 X10 Y60")
        workplace.load(both)
        for mode in ("normal", "safe_approach"):
            (text,) = _about_the_height(workplace, mode)
            assert "an dem dieses Programm fräst (G54)" in text
        assert _about_the_height(workplace, "z_locked") == [], "Da bleibt der kurze drin."
        rig.move("M61 Q4 G43 H4")
        workplace.load(f"T1 M6\n{_HIGH}")
        for mode, begins in (("z_locked", "Hier"), ("safe_approach", "Auf dem Weg")):
            (text,) = _about_the_height(workplace, mode)
            assert text.startswith(begins) and "an dem dieses Programm fräst (G54)" in text
        assert _about_the_height(workplace, "normal") == []


def _about_the_height(workplace: Workplace, mode: str) -> list[str]:
    check = workplace.check(mode)  # type: ignore[arg-type]
    return [one["message"] for one in check["findings"] if one["code"] == "low_start"]


def test_neither_a_search_nor_the_probe_itself_gets_there(rig: Rig) -> None:
    """# SAFETY: „G38.3“ endet auch ohne Berührung, und „G10 L20 Z0“ machte daraus einen Nullpunkt
    (B-393). Und mit dem Taster fährt auch „Sicher anfahren“ nicht über den Tisch (B-390)."""
    rig.move("G10 L2 P1 X10 Y10 Z-60 R0")
    with Workplace(rig) as workplace:
        workplace.load("G38.3 Z-20 F200\nG10 L20 P1 Z0\nG0 Z5\nM2\n")
        check = workplace.check("z_locked")
        assert codes(check)[0] == "depends_on_start"
        assert check["findings"][0]["line"] == 1
        assert workplace.start(check, *codes(check))["reason"] == "start_blocked"

        rig.move("M61 Q99 G43 H99")
        workplace.load("T1 M6\nG43 H1\nM3 S3000\nG0 Z5\nG0 X250 Y200\nG1 Z-2 F600\nG1 X260\nM2\n")
        assert "probe_in_spindle" not in codes(workplace.check())
        for mode in ("z_locked", "safe_approach"):
            check = workplace.check(mode)  # type: ignore[arg-type]
            assert codes(check)[0] == "probe_in_spindle"
            assert workplace.start(check, *codes(check))["reason"] == "start_blocked"


# ---- Sicher anfahren -----------------------------------------------------------------------------


def test_first_up_then_across_and_only_then_the_program(rig: Rig, observer: Observer) -> None:
    """Abnahme zu E14. Solange X oder Y fahren, steht Z ganz oben."""
    rig.load_program("M3 S3000\nG0 X120 Y90 Z-20\nG1 Z-30 F900\nG1 X130\nM2\n")
    begin = time.monotonic()
    rig.accept("program.start", mode="safe_approach", begin_at={"x": 120.0, "y": 90.0})
    rig.until("idle", 30.0)
    samples = [sample for sample in observer.samples() if sample.time >= begin]

    top = max(sample.pins[REAL_Z] for sample in samples)
    across = [sample for sample in samples if 5.1 < sample.x < 119.9]
    assert len(across) > 20
    assert all(sample.pins[REAL_Z] > top - 0.01 for sample in across)
    assert not any(sample.pins[SPINDLE_COMMAND] for sample in across)
    assert min(sample.pins[REAL_Z] for sample in samples) < top - 15.0
    assert not any(sample.pins[Z_LOCK] for sample in samples)


@pytest.mark.parametrize("mode", ["z_locked", "safe_approach"])
@pytest.mark.parametrize("after_seconds", [0.0, 0.1, 0.4, 0.8, 1.6, 2.4])
def test_pause_holds_wherever_the_start_just_is(
    rig: Rig, observer: Observer, mode: str, after_seconds: float
) -> None:
    """# SAFETY: Auf dem Weg zum Programm war „Pause“ abgelehnt, und 3 s später fräste es (B-382).
    LinuxCNC hält auch eine MDI-Zeile an, führt aber jede weitere trotzdem aus."""
    rig.load_program("M3 S3000\nG0 X120 Y90 Z-20\nG1 Z-30 F900\nG1 X130\nM2\n")
    place = {"x": 120.0, "y": 90.0} if mode == "safe_approach" else None
    begin = time.monotonic()
    rig.accept("program.start", mode=mode, begin_at=place)
    time.sleep(after_seconds)
    pressed = time.monotonic()
    rig.accept("program.pause")
    rig.until("program_paused")
    paused = time.monotonic()
    time.sleep(1.0)
    resumed = time.monotonic()
    assert rig.activity == "program_paused"
    rig.accept("program.resume")
    rig.until("idle", 30.0)

    samples = [sample for sample in observer.samples() if sample.time >= begin]
    still = [sample for sample in samples if paused <= sample.time <= resumed]
    for pin in (REAL_Z, *POSITIONS):
        places = [sample.pins[pin] for sample in still]
        assert max(places) - min(places) < STANDS_WITHIN_MM, pin
        # Und seit dem Druck auf „Pause“ hat jede Achse höchstens noch gebremst.
        before = next(sample.pins[pin] for sample in samples if sample.time >= pressed)
        assert abs(places[0] - before) < 15.0, pin
    assert samples[-1].x == pytest.approx(130.0, abs=0.01)
    assert rig.runtime.machine is not None
    assert rig.runtime.machine["program"]["state"] == "finished"  # type: ignore[index]
    assert [event["message"] for event in rig.events() if event["severity"] == "error"] == []


@pytest.mark.parametrize("single_block", [False, True], ids=["in einem Zug", "Einzelsatz"])
@pytest.mark.parametrize("mode", ["z_locked", "safe_approach"])
def test_pause_just_before_it_arrives_starts_nothing_by_itself(
    rig: Rig, observer: Observer, mode: str, single_block: bool
) -> None:
    """# SAFETY: Beim letzten Bremsen kommt die Achse trotz „Pause“ noch an. „Fortsetzen“ hieß dann
    für LinuxCNC, das Programm zu lesen: Es fräste los, auch im Einzelsatz (B-397)."""
    rig.load_program("M3 S3000\nG0 X22 Y22 Z-20\nG1 Z-24 F3000\nG1 X40\nM5\nM2\n")
    begin_at = {"x": 22.0, "y": 22.0} if mode == "safe_approach" else None
    pin, goal = (POSITIONS[0], 20.5) if begin_at else (POSITIONS[2], -1.5)
    for nth in range(5):
        rig.move("G53 G0 Z0")
        rig.move("G53 G0 X10 Y10")
        rig.move("G53 G0 Z-12")
        rig.accept("program.set_single_block", enabled=single_block)
        rig.accept("program.start", mode=mode, begin_at=begin_at)
        while float(halcmd("getp", pin)) < goal:
            pass
        time.sleep(0.015 * nth)
        rig.accept("program.pause")
        rig.until("program_paused")
        time.sleep(0.2)
        resumed = time.monotonic()
        rig.accept("program.resume")
        if single_block:
            time.sleep(1.5)
            assert rig.activity == "program_paused", nth
            samples = [sample for sample in observer.samples() if sample.time >= resumed]
            assert not any(sample.pins[SPINDLE_COMMAND] for sample in samples), nth
            for name in (REAL_Z, *POSITIONS):
                places = [sample.pins[name] for sample in samples]
                assert max(places) - min(places) < STANDS_WITHIN_MM, (nth, name)
            rig.accept("program.stop")
        rig.until("idle", 20.0)
        assert rig.runtime.machine is not None
        ends = "aborted" if single_block else "finished"
        assert rig.runtime.machine["program"]["state"] == ends, nth  # type: ignore[index]
        assert [one["message"] for one in rig.events() if one["severity"] == "error"] == []
    rig.accept("program.set_single_block", enabled=False)


@pytest.mark.parametrize("mode", ["normal", "safe_approach"])
@pytest.mark.parametrize("after_seconds", [0.0, 0.05, 0.1])
def test_the_service_follows_a_run_that_was_paused_at_once(
    rig: Rig, mode: RunMode, after_seconds: float
) -> None:
    """Der Start war angenommen, bevor ein Programm lief. Der Service hielt den Lauf für beendet,
    und danach fehlten Fortschritt und Restzeit (B-401)."""
    with Workplace(rig) as workplace:
        rig.move("G10 L2 P1 X10 Y10 Z-60 R0")
        rig.move("G53 G0 Z0")
        workplace.forget()
        workplace.load("G54\nG43 H1\nM3 S3000\nG0 Z5\nG0 X20 Y20\nG1 Z-2 F900\nG1 X60\nM2\n")
        check = workplace.check(mode)
        order = {"check_id": check["check_id"], "mode": mode, "confirmed": []}

        async def pauses_at_once() -> tuple[dict[str, object], dict[str, object]]:
            start = asyncio.create_task(workplace.execute("program.start", **order))
            while rig.activity == "idle":
                await asyncio.sleep(0.005)
            await asyncio.sleep(after_seconds)
            paused = await workplace.execute("program.pause")
            await asyncio.sleep(0.5)
            assert rig.activity == "program_paused"
            assert (await workplace.execute("program.resume"))["status"] == "accepted"
            return await start, paused

        answers = workplace.run(pauses_at_once())
        assert [answer["status"] for answer in answers] == ["accepted", "accepted"]
        seen = [program for _, program in workplace.watch(lambda _one: rig.activity == "idle")]
        running = [program for program in seen if program["state"] == "active"]
        assert running[-1]["progress"] is not None and running[-1]["progress"] > 0.9
        assert running[-1]["remaining_seconds"] is not None
        assert (workplace.program["state"], workplace.program["progress"]) == ("finished", 1.0)


def test_a_held_way_ends_with_a_stop_and_the_next_start_is_as_always(
    rig: Rig, observer: Observer
) -> None:
    rig.load_program("M3 S3000\nG0 X120 Y90 Z-20\nG1 X130 F900\nM2\n")
    there = {"x": 120.0, "y": 90.0}
    rig.accept("program.start", mode="safe_approach", begin_at=there)
    observer.wait_for(lambda sample: sample.x > 30.0, "X unterwegs")
    rig.accept("program.pause")
    rig.until("program_paused")
    rig.accept("program.stop")
    rig.until("idle")
    assert rig.runtime.machine is not None
    assert rig.runtime.machine["program"]["state"] == "aborted"  # type: ignore[index]
    assert observer.samples()[-1].x < 119.0

    rig.accept("program.start", mode="safe_approach", begin_at=there)
    rig.until("idle", 30.0)
    assert rig.runtime.machine["program"]["state"] == "finished"  # type: ignore[index]
    assert observer.samples()[-1].x == pytest.approx(130.0, abs=0.01)


_CASES: dict[str, Callable[[Rig], None]] = {
    "jog": lambda rig: rig.accept(
        "jog.increment", axis="z", direction="minus", distance_mm=1.0, velocity_mm_min=600.0
    ),
    "typed line": lambda rig: rig.move("G53 G0 Z-5"),
    "zero": lambda rig: rig.accept("wcs.zero_axis", axis="z", wcs="g54", position_mm=0.0),
}


@pytest.mark.parametrize("what", _CASES)
def test_afterwards_nothing_starts_the_spindle(rig: Rig, observer: Observer, what: str) -> None:
    """# SAFETY: Abnahme zu B-22: „Achse nullen“ ließ sie nach dem alten Probelauf anlaufen."""
    _dry(rig, PROGRAMS["no end and the spindle on"])
    rig.until("idle", 40.0)
    begin = time.monotonic()
    _CASES[what](rig)
    rig.until("idle")
    time.sleep(0.2)

    samples = [sample for sample in observer.samples() if sample.time >= begin]
    assert not any(sample.pins[SPINDLE_COMMAND] for sample in samples)
