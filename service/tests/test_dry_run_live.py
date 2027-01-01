"""Steht Z im Probelauf wirklich still? Am echten LinuxCNC, gemessen am HAL (ADR-0032, P08).

An einer nachgebildeten Karte prüfen es ``test_mesa_machine.py`` und ``test_mesa_driver.py``.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from core.simulator import linuxcnc_available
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
TOOLS = [
    {
        "tool": number,
        "pocket": number,
        "type": "end_mill",
        "length_mm": 10.0 * number,
        "diameter_mm": 6.0,
        "comment": "",
    }
    for number in (1, 2, 3)
]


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
    assert "T1 bleibt in der Spindel" in str(passed[0])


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
