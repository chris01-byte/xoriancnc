"""Fährt ein Programm genau das, was es soll? Am echten LinuxCNC, gemessen am HAL.

Jeder Test steht für einen Fehler, den eine unabhängige Gegenprüfung von LP-3 dort gefunden hat.
"""

from __future__ import annotations

import os
import signal
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from core.simulator import linuxcnc_available
from tests.hal.observer import COOLANT, POSITIONS, SPINDLE_COMMAND, Observer
from tests.hal.rig import MACHINE_PROCESS, Rig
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
    shared.tidy_up()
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
        "G10 L2 P1 X7",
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
    with Workplace(rig) as workplace:
        workplace.load(_PART)
        check = workplace.check()
        shown = [end for axis in ("x", "y", "z") for end in list(check["axes"][axis].values())[:2]]

        begin = time.monotonic()
        # Auf manches davon weist die Prüfung hin. Fahren muss die Maschine trotzdem wie gezeigt.
        assert workplace.start(check, *codes(check))["status"] == "accepted"
        rig.until("idle", 20.0)

    assert _outcomes(rig) == ["finished"]
    samples = [sample for sample in observer.samples() if sample.time >= begin]
    lanes = [[sample.pins[pin] for sample in samples] for pin in POSITIONS]
    assert [end for lane in lanes for end in (min(lane), max(lane))] == pytest.approx(
        shown, abs=0.1
    )


# Mit G61, sonst rundet LinuxCNC die Ecken ab, hier um 2 mm.
_EVERY_PLANE = """G61
G10 L2 P1 X100 Y100 Z-40 R30
G53 G0 X90 Y120 Z-45
G92 X5 Y-5 Z2
G0 X0 Y0 Z0
F3000
G2 X20 Y0 I10 J0
G18 G3 X0 Z10 I-10 K5
G19 G2 Y16 Z-2 J8 K-6
G17 G3 X12 Y16 Z-10 I6 J0 P2
G98 G81 X0 Y0 Z-15 R0
G80
M2
"""


def test_the_preview_knows_every_plane_and_every_shift(rig: Rig, observer: Observer) -> None:
    """# SAFETY: Bögen in allen drei Ebenen, dazu Drehung, G92, Schraube und Bohrzyklus."""
    with Workplace(rig) as workplace:
        workplace.forget()  # Der Test davor lief vielleicht in G55.
        workplace.load(_EVERY_PLANE)
        check = workplace.check()
        # Es steckt kein Werkzeug, und in der Tabelle stehen Längen.
        assert codes(check) == ["tool_length_unused"]
        begin = time.monotonic()
        assert workplace.start(check, "tool_length_unused")["status"] == "accepted"
        rig.until("idle", 30.0)

    assert _outcomes(rig) == ["finished"]
    samples = [sample for sample in observer.samples() if sample.time >= begin]
    for axis, pin in zip(("x", "y", "z"), POSITIONS, strict=True):
        lane = [sample.pins[pin] for sample in samples]
        shown = check["axes"][axis]
        assert (min(lane), max(lane)) == pytest.approx(
            (shown["min_mm"], shown["max_mm"]), abs=0.1
        ), axis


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


def test_a_program_that_gives_up_without_a_word_has_failed(rig: Rig) -> None:
    """# SAFETY: LinuxCNC meldet einen Fehler ohne Text. Das Programm hieß trotzdem „fertig“."""
    # M66 wartet, bis die Achse steht. Sonst käme der Abbruch noch vor der ersten Bewegung.
    rig.start_program("G1 X20 F3000\nM66 P0 L0\n(ABORT,)\nG1 X60\nM2\n")
    rig.until("idle")

    assert rig.machine["program"]["state"] == "failed"  # type: ignore[index]


def test_a_move_beyond_the_limit_is_explained_once(rig: Rig) -> None:
    """LinuxCNC meldet sie dreimal, zuletzt ohne Grund. Nur der Grund ist etwas wert."""
    refused = rig.request("mdi.execute", line="G0 X9000")
    assert refused.reason == "not_executed"
    assert "über die Grenze der Achse X hinaus" in str(refused.message)
    rig.until("idle")
    time.sleep(0.5)
    assert rig.runtime.drain_events() == []

    # Die Startprüfung hielte das Programm auf. Hier fährt es ohne sie los.
    rig.start_program("G1 X20 F3000\nM66 P0 L0\nG1 X9000\nM2\n")
    rig.until("idle")
    time.sleep(0.5)
    events = [(event["name"], event["message"]) for event in rig.runtime.drain_events()]
    [(name, message)] = [event for event in events if event[0] != "program_ended"]
    assert name == "linuxcnc_message"
    assert message == "Linear move on line 3 would exceed X's positive limit"


def test_hundreds_of_messages_do_not_end_the_control(rig: Rig) -> None:
    """milltask wartet auf den Leser seiner Meldungen, der Leser durfte nicht auf ihn warten."""
    rig.start_program("(DEBUG,Zeile)\n" * 300 + "G1 X20 F3000\nM2\n")
    rig.until("idle")

    events = _events_with_notes(rig, 300)
    shown = [event["message"] for event in events].count("Zeile")
    assert shown <= 60, "so viele liest niemand, und sie belasten den Service"
    assert _ended(events) == ["finished"]


def test_linuxcnc_never_waits_for_the_reader_of_its_messages(rig: Rig, observer: Observer) -> None:
    """# SAFETY: Ein Kommando in diesem Augenblick wartete auf LinuxCNC und LinuxCNC auf den Leser.

    Etwa bei jedem dreißigsten Start eines Programms mit vielen Meldungen fiel so die Steuerung aus.
    Hier steht der Leser mit Absicht still, während sie kommen.
    """
    process = rig.pid(MACHINE_PROCESS)
    rig.start_program(
        "M8\nG4 P0.08\nM66 P0 L0\n" + "(DEBUG,Zeile)\n" * 1000 + "M3 S500\nG4 P0.5\nM2\n"
    )
    observer.wait_for(lambda sample: sample.pins[COOLANT], "Kühlung an")
    os.kill(process, signal.SIGSTOP)
    try:
        # Nach 0,3 s ohne Lebenszeichen schaltete die Freigabekette ab.
        until = time.monotonic() + 0.2
        while time.monotonic() < until and not observer.samples()[-1].pins[SPINDLE_COMMAND]:
            time.sleep(0.005)
        went_on = observer.samples()[-1].pins[SPINDLE_COMMAND]
    finally:
        os.kill(process, signal.SIGCONT)

    assert went_on
    rig.until("idle")
    assert _ended(_events_with_notes(rig, 1000)) == ["finished"]


def test_a_message_cut_inside_an_umlaut_does_not_end_the_control(rig: Rig) -> None:
    """# SAFETY: LinuxCNC schneidet nach 254 Byte ab, notfalls mitten im Zeichen. Daran stürzte der
    Maschinenprozess ab, und die Maschine verlor ihre Freigabe."""
    # Eine der beiden Zeilen trifft die zweite Hälfte eines Umlauts, gleich welche Zahl dort steht.
    for begin in ("(DEBUG,", "(DEBUG, "):
        rig.request("mdi.execute", line=f"{begin}{'#5220' * 20}{'ä' * 60})")
        rig.until("idle")

    assert rig.runtime.control_state == "connected"
    messages = [str(event["message"]) for event in rig.events()]
    assert sum("äää" in message for message in messages) >= 1
    rig.move("G0 X20")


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

    answer = rig.runtime.request("tool_change.confirm", first)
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
        rig.accept("tool_change.confirm", **requested)
        rig.until("idle")
        assert rig.machine["tool"]["number"] == tool  # type: ignore[index]


# ---- Hilfen --------------------------------------------------------------------------------------


def _outcomes(rig: Rig) -> list[object]:
    return _ended(rig.events())


def _events_with_notes(rig: Rig, expected: int) -> list[dict[str, object]]:
    """Keine Meldung geht verloren: Was nicht einzeln kommt, nennt eine Zusammenfassung."""
    events: list[dict[str, object]] = []
    until = time.monotonic() + 3.0
    while True:
        events += rig.runtime.drain_events()
        messages = [str(event["message"]) for event in events]
        omitted = sum(int(text.split()[0]) for text in messages if "ausgelassen" in text)
        if messages.count("Zeile") + omitted == expected:
            return events
        assert time.monotonic() < until, (messages.count("Zeile"), omitted)
        time.sleep(0.02)


def _ended(events: list[dict[str, object]]) -> list[object]:
    return [event["data"]["outcome"] for event in events if event["name"] == "program_ended"]  # type: ignore[index]
