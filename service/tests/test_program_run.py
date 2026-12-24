"""Fährt ein Programm genau das, was es soll? Am echten LinuxCNC, gemessen am HAL.

Jeder Test steht für einen Fehler, den eine unabhängige Gegenprüfung von LP-3 dort gefunden hat.
"""

from __future__ import annotations

import os
import signal
import time
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

from core.preview import LinuxCncPreviewInterpreter, PreviewService
from core.simulator import linuxcnc_available
from tests.hal.observer import COOLANT, POSITIONS, SPINDLE_COMMAND, Observer
from tests.hal.rig import MACHINE_PROCESS, Rig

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
        "comment": "",
    }
    for number in (1, 2)
]


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Rig]:
    with Rig(repository_root, tmp_path_factory.mktemp("rig"), tools=TOOLS) as rig:
        yield rig


@pytest.fixture
def rig(shared: Rig) -> Rig:
    if shared.activity not in {"idle", "off", "estop"}:
        shared.accept("program.stop")
    if shared.activity == "idle":
        # Wieder wie frisch gestartet, mit leerer Spindel.
        shared.move("G40 G49 G54 G80 G90 G91.1 G92.1 G94 G97 G98")
        shared.move("G17 G21")
        shared.move("M61 Q0")
    shared.reset()
    return shared


@pytest.fixture
def observer(rig: Rig, tmp_path: Path) -> Iterator[Observer]:
    with Observer(tmp_path / "samples.jsonl") as observer:
        yield observer


# ---- Vorschau und Fahrt --------------------------------------------------------------------------

_PART = """F3000
G1 X20 Y10
G2 X30 Y20 I10 J0
G1 Z-30
G1 X10
/G1 X60
G1 Z-25
M2
"""


@pytest.mark.parametrize(
    "left_behind",
    [
        "",
        "G20",
        "G91",
        "G18",
        "G43 H1",
        "G92 X-10",
        "G55",
        "G93",
        "G90.1",
        "G61",
        "G99",
        "G41.1 D4",
        "G96 D2500 S50",
        "G20 G91 G18",
    ],
)
def test_the_machine_moves_where_the_preview_shows(
    rig: Rig, observer: Observer, left_behind: str
) -> None:
    """# SAFETY: Was eine MDI-Zeile oder ein gestopptes Programm zurücklässt, ändert die Bahn nicht
    unbemerkt (B-67). Sätze mit Schrägstrich überspringen beide."""
    if left_behind:
        rig.move(left_behind)
    rig.load_program(_PART)
    shown = _shown(rig)

    begin = time.monotonic()
    rig.accept("program.start")
    rig.until("idle", 20.0)

    assert _outcomes(rig) == ["finished"]
    samples = [sample for sample in observer.samples() if sample.time >= begin]
    x, y, z = ([sample.pins[pin] for sample in samples] for pin in POSITIONS)
    # Die Vorschau zeigt die Spitze des Werkzeugs, das HAL die Lage der Achse.
    tip = min(z) - rig.machine["tool"]["length_offset_mm"]  # type: ignore[index]
    assert (max(x), max(y), tip) == pytest.approx(shown, abs=0.1)


def test_a_program_stopped_in_relative_mode_starts_anew_in_absolute_mode(
    rig: Rig, observer: Observer
) -> None:
    """# SAFETY: Im selben Programm fuhr Z nach Stopp und neuem Start doppelt so tief."""
    rig.load_program("G1 X20 F3000\nG1 Z-10\nG91\nG1 X100 F600\nG90\nM2\n")
    rig.accept("program.start")
    observer.wait_for(lambda sample: sample.x > 25.0, "der relative Weg")
    rig.accept("program.stop")
    rig.move("G90")
    rig.move("G53 G0 X5 Y5 Z-5")
    rig.move("G91")

    begin = time.monotonic()
    rig.accept("program.start")
    observer.wait_for(lambda sample: sample.time > begin and sample.x > 25.0, "der zweite Lauf")
    rig.accept("program.stop")

    z = [sample.pins[POSITIONS[2]] for sample in observer.samples() if sample.time >= begin]
    assert min(z) == pytest.approx(-10.0, abs=0.1)


# ---- Programmende --------------------------------------------------------------------------------


@pytest.mark.parametrize("steps", [1, 2, 3])
def test_leaving_single_block_ends_at_the_end_of_the_program(
    rig: Rig, observer: Observer, steps: int
) -> None:
    """# SAFETY: LinuxCNC las danach hinter M2 weiter und fuhr, was dort noch stand."""
    rig.accept("program.set_single_block", enabled=True)
    # LinuxCNC fasst die ersten drei Wege zu einem zusammen. Nach zwei Schritten ist es also schon
    # am Ende, und genau dann setzte es falsch fort.
    part = "G21 G90\nG1 X20 F3000\nG1 X30\nG1 X40\nM2\n"
    rig.load_program(part + "G1 X200 F3000\nG1 Y100\nM2\n")
    rig.accept("program.start")
    for _ in range(steps):
        rig.until("program_paused")
        rig.accept("program.resume")
    rig.until("program_paused")

    rig.accept("program.set_single_block", enabled=False)
    rig.accept("program.resume")
    rig.until("idle")

    assert _outcomes(rig) == ["finished"]
    last = observer.wait_for(lambda _sample: True, "die letzte Lage")
    assert [last.pins[pin] for pin in POSITIONS[:2]] == pytest.approx([40.0, 5.0], abs=0.01)
    assert max(sample.x for sample in observer.samples()) < 40.1


@pytest.mark.parametrize(
    ("end", "outcome"), [("G1 X10 Q\nM2\n", "failed"), ("", "failed"), ("%\n", "finished")]
)
def test_after_a_program_nothing_turns_any_more(
    rig: Rig, observer: Observer, end: str, outcome: str
) -> None:
    """# SAFETY: „Bereit" mit laufender Spindel lüde zum Hineingreifen ein."""
    start = "%\n" if outcome == "finished" else ""
    rig.start_program(f"{start}M3 S3000\nM8\nG1 X30 F1500\n{end}")
    observer.wait_for(
        lambda sample: sample.pins[SPINDLE_COMMAND] and sample.pins[COOLANT], "Spindel und Kühlung"
    )

    rig.until("idle")

    last = observer.wait_for(lambda _sample: True, "die letzte Lage")
    assert (last.pins[SPINDLE_COMMAND], last.pins[COOLANT]) == (0.0, 0.0)
    assert _outcomes(rig) == [outcome]


def test_hundreds_of_messages_do_not_end_the_control(rig: Rig) -> None:
    """milltask wartet auf den Leser seiner Meldungen, der Leser durfte nicht auf ihn warten."""
    rig.start_program("(DEBUG,Zeile)\n" * 300 + "G1 X20 F3000\nM2\n")
    rig.until("idle")

    events = rig.runtime.drain_events()
    assert [event["message"] for event in events].count("Zeile") == 300
    assert _ended(events) == ["finished"]


# ---- Werkzeugwechsel -----------------------------------------------------------------------------


@pytest.mark.parametrize("stalls_after", [0.0, 0.03, 0.06, 0.09])
def test_one_confirmation_counts_for_one_tool(
    rig: Rig, observer: Observer, stalls_after: float
) -> None:
    """# SAFETY: LinuxCNC zieht die Anforderung zwischen zwei Wechseln nur 50 ms lang zurück.

    Stockt der Maschinenprozess gerade da, sieht er es nicht. Früher galt die Bestätigung dann
    auch für das zweite Werkzeug, und die Achsen fuhren los.
    """
    rig.start_program("T1 M6\nT2 M6\nG1 X40 F3000\nM2\n")
    rig.until("tool_change")
    first = rig.runtime.tool_change
    assert first is not None and first["tool"] == 1
    before = observer.wait_for(lambda _sample: True, "die Lage vorher")

    answer = rig.runtime.request("event.ack", first)
    process = rig.pid(MACHINE_PROCESS)
    time.sleep(stalls_after)
    os.kill(process, signal.SIGSTOP)
    time.sleep(0.12)
    os.kill(process, signal.SIGCONT)
    assert answer.result(5.0).reason is None
    time.sleep(1.0)

    assert rig.activity == "tool_change"
    assert rig.runtime.tool_change == {"request": first["request"] + 1, "tool": 2}
    assert not observer.samples()[-1].moved_since(before)


def test_the_spindle_can_be_emptied(rig: Rig) -> None:
    """``T0 M6`` steht am Ende vieler Programme."""
    for tool in (1, 0):
        rig.accept("mdi.execute", line=f"T{tool} M6")
        rig.until("tool_change")
        requested = rig.runtime.tool_change
        assert requested is not None and requested["tool"] == tool
        rig.accept("event.ack", **requested)
        rig.until("idle")
        assert rig.machine["tool"]["number"] == tool  # type: ignore[index]


# ---- Hilfen --------------------------------------------------------------------------------------


def _shown(rig: Rig) -> tuple[float, float, float]:
    """Größtes X und Y und kleinstes Z der Vorschau, berechnet wie im Service."""
    document = PreviewService(LinuxCncPreviewInterpreter()).generate(
        "program.ngc", rig.directory / "program.ngc", context=rig.runtime.preview_context()
    )
    bounds = document["bounds"]
    assert isinstance(bounds, Mapping)
    return bounds["max"][0], bounds["max"][1], bounds["min"][2]


def _outcomes(rig: Rig) -> list[object]:
    return _ended(rig.runtime.drain_events())


def _ended(events: list[dict[str, object]]) -> list[object]:
    return [event["data"]["outcome"] for event in events if event["name"] == "program_ended"]  # type: ignore[index]
