"""Freigabekette am echten LinuxCNC: Steht die Maschine, wenn ein Teil der Steuerung ausfällt?

Aus Prototyp P02. Gemessen wird die wahre Achslage im HAL, nicht der Status. Vorlage waren bei
1500 mm/min: höchstens 0,36 s und 6,2 mm. Die Grenzen hier lassen einem langsamen Rechner Luft,
liegen aber weit unter dem, was ohne Kette geschah: Die Achse fuhr ihr ganzes Restprogramm.
"""

from __future__ import annotations

import multiprocessing
import os
import signal
import subprocess
import sys
import textwrap
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from core.errors import SimulatorStartupError
from core.simulator import linuxcnc_available
from tests.hal.observer import (
    AXES_ON,
    BRAKE,
    RELEASE,
    SPINDLE_COMMAND,
    SPINDLE_OUTPUT,
    Observer,
    Sample,
)
from tests.hal.rig import MACHINE_PROCESS, Rig, leftovers

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

MAXIMUM_SECONDS = 0.6
MAXIMUM_DISTANCE_MM = 10.0


@pytest.fixture
def rig(repository_root: Path, tmp_path: Path) -> Iterator[Rig]:
    with Rig(repository_root, tmp_path) as rig:
        rig.make_ready()
        yield rig


@pytest.fixture
def moving(rig: Rig, tmp_path: Path) -> Iterator[tuple[Rig, Observer]]:
    """Ein Programm fährt mit 1500 mm/min, die Spindel dreht."""
    with Observer(tmp_path / "samples.jsonl") as observer:
        rig.start_program()
        sample = observer.wait_for(lambda sample: sample.x > 30.0, "Achse fährt")
        assert sample.pins[SPINDLE_OUTPUT] == 1.0
        assert sample.pins[RELEASE] == 1.0
        yield rig, observer


@pytest.mark.parametrize(
    ("process", "number"),
    [
        ("milltask", signal.SIGKILL),
        ("milltask", signal.SIGSTOP),
        (MACHINE_PROCESS, signal.SIGSTOP),
        (MACHINE_PROCESS, signal.SIGKILL),
    ],
)
def test_the_machine_stops_when_a_part_of_the_control_fails(
    moving: tuple[Rig, Observer], process: str, number: signal.Signals
) -> None:
    """# SAFETY: Tot oder eingefroren, Achse und Spindelausgang gehen ohne jedes Programm aus."""
    rig, observer = moving
    pid = rig.pid(process)

    event = time.monotonic()
    os.kill(pid, number)
    try:
        stop = observer.stop_after(event)
    finally:
        if number == signal.SIGSTOP:
            os.kill(pid, signal.SIGCONT)

    assert stop.seconds < MAXIMUM_SECONDS, stop
    assert stop.distance_mm < MAXIMUM_DISTANCE_MM, stop
    if not stop.unloaded:
        # Endet der Maschinenprozess, entlädt LinuxCNC den Echtzeitteil, bevor die Kette dran ist.
        assert stop.last.pins[SPINDLE_OUTPUT] == 0.0
        assert stop.last.pins[AXES_ON] == 0.0


def test_the_axis_brakes_before_the_release_falls(moving: tuple[Rig, Observer]) -> None:
    """# SAFETY: Die Vorstufe bremst geregelt. Sonst verlöre eine schnelle Achse Schritte."""
    rig, observer = moving

    event = time.monotonic()
    os.kill(rig.pid("milltask"), signal.SIGKILL)
    observer.stop_after(event)

    braking, switched_off, speed = _switch_off(observer, event)
    assert 0.05 < switched_off.time - braking.time < 0.25
    assert speed < 5.0, f"{speed:.1f} mm/s beim Abschalten, gefahren wurde mit 25 mm/s"
    # milltask ist tot und nimmt den Spindelbefehl nie zurück. Nur die Kette schaltet sie aus.
    assert switched_off.pins[SPINDLE_COMMAND] == 1.0


def test_after_a_short_freeze_the_machine_stays_off_until_enabled(
    moving: tuple[Rig, Observer],
) -> None:
    """# SAFETY: Läuft alles weiter, bleibt die Freigabe weg, bis jemand neu einschaltet.

    Die Kette löst nach 0,3 s aus, als Ausfall gilt Schweigen erst nach 0,5 s.
    """
    rig, observer = moving
    pid = rig.pid(MACHINE_PROCESS)

    os.kill(pid, signal.SIGSTOP)
    time.sleep(0.4)
    os.kill(pid, signal.SIGCONT)
    rig.wait(lambda: rig.runtime.read_state().machine_state != "on", "ausgeschaltet")
    time.sleep(1.0)

    assert rig.runtime.control_state == "connected"
    assert rig.runtime.control_failure is None
    assert observer.samples()[-1].pins[RELEASE] == 0.0
    assert [event["name"] for event in rig.runtime.drain_control_events()] == ["release_lost"]

    rig.runtime.enable()
    rig.wait(lambda: rig.runtime.read_state().machine_state == "on", "wieder eingeschaltet")
    assert observer.wait_for(lambda s: s.pins[RELEASE] == 1.0, "Freigabe zurück", 1.0)


def test_a_milltask_that_wakes_up_does_not_go_on(moving: tuple[Rig, Observer]) -> None:
    """# SAFETY: Was es vorher vorhatte, zählt nicht mehr, ob die Steuerung nun weiterlebt oder
    schon als ausgefallen gilt. Beides kann sein, denn der Ruf an milltask kommt alle 0,2 s."""
    rig, observer = moving
    pid = rig.pid("milltask")

    event = time.monotonic()
    os.kill(pid, signal.SIGSTOP)
    observer.wait_for(lambda sample: sample.pins[RELEASE] == 0.0, "Freigabe weg", 2.0)
    os.kill(pid, signal.SIGCONT)
    stop = observer.stop_after(event)
    time.sleep(1.0)

    after = [sample for sample in observer.samples() if sample.time > stop.last.time]
    assert all(abs(sample.x - stop.last.x) < 0.001 for sample in after)
    assert all(sample.pins[SPINDLE_OUTPUT] == 0.0 for sample in after)
    if rig.runtime.control_state == "connected":
        assert rig.runtime.read_state().machine_state != "on"


def test_a_frozen_machine_process_ends_the_control_and_leaves_nothing(
    moving: tuple[Rig, Observer], repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Er kehrt nie zurück. LinuxCNC räumt selbst auf, der nächste Start gelingt."""
    rig, _observer = moving

    os.kill(rig.pid(MACHINE_PROCESS), signal.SIGSTOP)
    rig.wait(lambda: rig.runtime.control_state == "failed", "als Ausfall erkannt", 1.0)
    assert rig.runtime.control_failure is not None
    assert rig.runtime.control_failure.cause == "Die Steuerung antwortet nicht."
    rig.runtime.stop()

    assert leftovers() == []
    with Rig(repository_root, tmp_path) as next_rig:
        assert next_rig.runtime.control_state == "connected"


def test_switching_off_right_after_switching_on_wins(repository_root: Path, tmp_path: Path) -> None:
    """# SAFETY: „Aus" ist das letzte Wort, auch mitten im Einschalten.

    Aus dem Not-Aus dauert das Einschalten am längsten. Ging das Ausschalten auf einem anderen Weg
    an LinuxCNC, war die Maschine danach trotzdem ein.
    """
    with Rig(repository_root, tmp_path) as rig:
        interface, command = rig.runtime._command_interface()
        for pause in (0.0, 0.02, 0.05, 0.1, 0.15, 0.2):
            command.state(interface.STATE_ESTOP)  # type: ignore[attr-defined]
            rig.wait(lambda: rig.runtime.read_state().machine_state == "estop", "im Not-Aus")
            rig.runtime.enable()
            time.sleep(pause)

            rig.runtime.disable()

            # Zurück kommt der Aufruf erst, wenn wirklich ausgeschaltet ist.
            assert rig.runtime.read_state().machine_state != "on", f"{pause:g} s später sofort"
            time.sleep(0.6)
            assert rig.runtime.read_state().machine_state != "on", f"{pause:g} s später"


@pytest.fixture
def moving_with_estop(repository_root: Path, tmp_path: Path) -> Iterator[tuple[Rig, Observer]]:
    """Wie ``moving``, aber mit einer Not-Aus-Kette, die der Test öffnen und schließen kann."""
    chain = [
        "unlinkp iocontrol.0.emc-enable-in",
        "net estop-chain iocontrol.0.emc-enable-in",
        "sets estop-chain 1",
    ]
    with (
        Rig(repository_root, tmp_path, chain) as rig,
        Observer(tmp_path / "samples.jsonl") as observer,
    ):
        rig.make_ready()
        rig.start_program()
        observer.wait_for(lambda sample: sample.x > 30.0, "Achse fährt")
        yield rig, observer


def test_after_an_estop_nothing_moves_until_somebody_switches_on(
    moving_with_estop: tuple[Rig, Observer],
) -> None:
    """# SAFETY: Der gewöhnliche Not-Aus: anhalten, auch nach dem Entriegeln, und kein Ausfall."""
    rig, observer = moving_with_estop

    event = time.monotonic()
    _halcmd("sets", "estop-chain", "0")
    stop = observer.stop_after(event)
    assert stop.seconds < MAXIMUM_SECONDS, stop
    assert rig.runtime.read_state().machine_state == "estop"

    _halcmd("sets", "estop-chain", "1")
    time.sleep(1.0)
    assert observer.samples()[-1].x == pytest.approx(stop.last.x, abs=0.001)
    assert observer.samples()[-1].pins[SPINDLE_OUTPUT] == 0.0
    assert rig.runtime.control_state == "connected"
    assert rig.runtime.drain_control_events() == []

    rig.runtime.enable()
    rig.wait(lambda: rig.runtime.read_state().machine_state == "on", "wieder eingeschaltet")
    time.sleep(0.8)
    # Auch nach dem Einschalten läuft das alte Programm nicht von selbst weiter.
    assert observer.samples()[-1].x == pytest.approx(stop.last.x, abs=0.001)
    assert rig.runtime.read_state().machine_state == "on"
    assert rig.runtime.control_state == "connected"


def test_an_estop_that_linuxcnc_overlooks_ends_the_control(
    moving_with_estop: tuple[Rig, Observer],
) -> None:
    """# SAFETY: Hängt io, liefe das Programm weiter und die Maschine nach dem Entriegeln los."""
    rig, observer = moving_with_estop
    frozen = rig.pid("io")
    os.kill(frozen, signal.SIGSTOP)
    try:
        event = time.monotonic()
        _halcmd("sets", "estop-chain", "0")
        stop = observer.stop_after(event)
    finally:
        os.kill(frozen, signal.SIGCONT)

    assert stop.seconds < 1.2, stop
    rig.wait(lambda: rig.runtime.control_state == "failed", "als Ausfall erkannt", 2.0)
    assert rig.runtime.control_failure is not None
    assert rig.runtime.control_failure.cause == "LinuxCNC hat den Not-Aus nicht bemerkt."


def test_a_standing_realtime_part_ends_the_control(moving: tuple[Rig, Observer]) -> None:
    """# SAFETY: Seine Ausgänge bleiben stehen. Liefe er weiter, führe auch die Achse weiter."""
    rig, _observer = moving

    _halcmd("stop")

    rig.wait(lambda: rig.runtime.control_state == "failed", "als Ausfall erkannt", 1.5)
    assert rig.runtime.control_failure is not None
    assert rig.runtime.control_failure.cause == "Der Echtzeitteil von LinuxCNC steht."
    rig.wait(lambda: leftovers() == [], "aufgeräumt")


def test_without_heartbeat_linuxcnc_refuses_to_switch_on(rig: Rig, tmp_path: Path) -> None:
    """# SAFETY: Auch wer am Maschinenprozess vorbei einschaltet, bekommt keine Freigabe."""
    import linuxcnc

    rig.runtime.disable()
    pid = rig.pid(MACHINE_PROCESS)
    with Observer(tmp_path / "samples.jsonl") as observer:
        os.kill(pid, signal.SIGSTOP)
        try:
            observer.wait_for(lambda sample: not sample.pins[RELEASE], "Freigabe weg")
            command = linuxcnc.command()
            command.state(linuxcnc.STATE_ESTOP_RESET)
            command.state(linuxcnc.STATE_ON)
            time.sleep(0.3)
            assert observer.samples()[-1].pins[AXES_ON] == 0.0
        finally:
            os.kill(pid, signal.SIGCONT)


def test_an_open_hardware_estop_is_the_reason_not_to_switch_on(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Bei offener Not-Aus-Kette bleibt die Maschine aus, und der Bediener liest warum."""
    # Im Simulator schließt basic_sim die Kette selbst. Ohne diese Verbindung ist sie offen.
    with Rig(repository_root, tmp_path, ["unlinkp iocontrol.0.emc-enable-in"]) as rig:
        rig.runtime.enable()
        events: list[dict[str, str]] = []
        rig.wait(lambda: bool(events.extend(rig.runtime.drain_control_events()) or events), "Grund")

        assert [event["message"] for event in events] == ["Der Not-Aus steht noch an."]
        assert rig.runtime.read_state().machine_state == "estop"
        assert rig.runtime.snapshot()["release"]["estop_chain"] is False  # type: ignore[index]


def test_sigterm_ends_the_machine_process_in_order(moving: tuple[Rig, Observer]) -> None:
    """# SAFETY: Wer den Prozess beendet, bekommt dieselbe geregelte Abschaltung."""
    rig, observer = moving

    event = time.monotonic()
    os.kill(rig.pid(MACHINE_PROCESS), signal.SIGTERM)
    stop = observer.stop_after(event)

    assert stop.seconds < MAXIMUM_SECONDS, stop
    assert stop.distance_mm < MAXIMUM_DISTANCE_MM, stop
    rig.wait(lambda: rig.runtime.control_state == "failed", "als Ende erkannt", 3.0)
    assert rig.runtime.control_failure is not None
    assert rig.runtime.control_failure.cause == "Der Maschinenprozess hat sich beendet."
    rig.wait(lambda: leftovers() == [], "aufgeräumt")


def test_the_death_of_the_service_stops_the_machine(repository_root: Path, tmp_path: Path) -> None:
    """# SAFETY: Mit kill -9 beendet, wie es der Speicherwächter tut (B-09).

    Unter systemd gilt dasselbe nur mit ``KillMode=process``, das prüft ``test_deploy_scripts.py``.
    """
    script = textwrap.dedent(
        """
        import sys, time
        from pathlib import Path
        from tests.hal.rig import Rig
        rig = Rig(Path(sys.argv[1]), Path(sys.argv[2]))
        rig.__enter__()
        rig.make_ready()
        rig.start_program()
        print(rig.ini, flush=True)
        time.sleep(60)
        """
    )
    service = repository_root / "service"
    environment = {**os.environ, "PYTHONPATH": f"{service / 'src'}:{service}"}
    process = subprocess.Popen(
        [sys.executable, "-c", script, str(repository_root), str(tmp_path)],
        stdout=subprocess.PIPE,
        env=environment,
    )
    assert process.stdout is not None
    assert process.stdout.readline(), "Der Service im Kindprozess kam nicht bis zum Programmlauf"
    with Observer(tmp_path / "samples.jsonl") as observer:
        observer.wait_for(lambda sample: sample.x > 30.0, "Achse fährt")

        event = time.monotonic()
        process.kill()
        stop = observer.stop_after(event)
    process.wait()
    process.stdout.close()

    assert stop.seconds < MAXIMUM_SECONDS, stop
    assert stop.distance_mm < MAXIMUM_DISTANCE_MM, stop
    # LinuxCNC räumt sich danach selbst weg, es bleibt keine Instanz ohne Aufsicht zurück.
    Rig.wait(lambda: leftovers() == [], "aufgeräumt", 15.0)


def test_switching_off_in_motion_brakes_before_the_axes_lose_power(
    moving: tuple[Rig, Observer],
) -> None:
    """# SAFETY: Die Achse gilt danach weiter als referenziert und darf keine Schritte verlieren."""
    rig, observer = moving

    event = time.monotonic()
    rig.runtime.disable()
    stop = observer.stop_after(event)

    samples = [sample for sample in observer.samples() if sample.time >= event]
    powerless = next(sample for sample in samples if not sample.pins[AXES_ON])
    before = [s for s in samples if powerless.time - 0.03 <= s.time <= powerless.time]
    speed = abs(before[-1].x - before[0].x) / (before[-1].time - before[0].time)
    assert speed < 1.0, f"{speed:.1f} mm/s beim Abschalten, gefahren wurde mit 25 mm/s"
    assert stop.seconds < MAXIMUM_SECONDS, stop
    assert rig.runtime.drain_control_events() == []


def test_an_orderly_stop_brakes_and_leaves_nothing_behind(
    moving: tuple[Rig, Observer],
) -> None:
    """Beenden im Lauf: abbrechen, Stillstand, ausschalten, aufräumen."""
    rig, observer = moving

    event = time.monotonic()
    rig.runtime.stop()

    stop = observer.stop_after(event)
    assert stop.seconds < MAXIMUM_SECONDS, stop
    assert stop.distance_mm < MAXIMUM_DISTANCE_MM, stop
    assert leftovers() == []


def test_the_chain_does_not_trip_under_full_load(moving: tuple[Rig, Observer]) -> None:
    """Ein ausgelasteter Rechner darf ein laufendes Programm nicht abbrechen."""
    _rig, observer = moving
    begin = time.monotonic()
    load = [
        multiprocessing.get_context("spawn").Process(target=_burn, args=(8.0,), daemon=True)
        for _ in range(2 * (os.cpu_count() or 1))
    ]
    for process in load:
        process.start()
    for process in load:
        process.join()

    samples = [sample for sample in observer.samples() if sample.time >= begin]
    assert len(samples) > 200
    assert all(sample.pins[RELEASE] == 1.0 for sample in samples)
    # Auch gebremst werden darf nicht, sonst stottert das Programm.
    assert all(sample.pins[BRAKE] == 0.0 for sample in samples)


@pytest.mark.parametrize(
    ("lines", "cause"),
    [
        (["unlinkp motion.enable", "setp motion.enable 1"], "gibt frei, ohne scharf zu sein"),
        (["unlinkp motion.enable"], "gibt nicht frei"),
        (["unlinkp motion.feed-inhibit"], "bremst nicht ohne Lebenszeichen"),
        (["unlinkp motion.jog-stop"], "bremst nicht ohne Lebenszeichen"),
        (["setp watchdog.timeout-0 5"], "schaltet nicht ab ohne Lebenszeichen"),
    ],
)
def test_a_profile_cannot_bypass_the_chain_unnoticed(
    repository_root: Path, tmp_path: Path, lines: list[str], cause: str
) -> None:
    """# SAFETY: Überbrücken eigene HAL-Zeilen die Kette, wird die Steuerung nicht bereit."""
    rig = Rig(repository_root, tmp_path, custom_hal=lines)

    with pytest.raises(SimulatorStartupError, match=cause):
        rig.runtime.start()

    failure = rig.runtime.control_failure
    assert failure is not None
    assert failure.cause == f"Die Freigabekette {cause}."
    assert leftovers() == []


def test_a_jog_stops_when_milltask_dies(rig: Rig, tmp_path: Path) -> None:
    """# SAFETY: Auch ohne Programm bremst die Kette erst und schaltet dann ab."""
    with Observer(tmp_path / "samples.jsonl") as observer:
        rig.runtime.jog_start("x", "plus", 1500.0)
        observer.wait_for(lambda sample: sample.x > 30.0, "Achse fährt")

        event = time.monotonic()
        os.kill(rig.pid("milltask"), signal.SIGKILL)
        stop = observer.stop_after(event)
        _braking, _switched_off, speed = _switch_off(observer, event)

    assert stop.seconds < MAXIMUM_SECONDS, stop
    assert stop.distance_mm < MAXIMUM_DISTANCE_MM, stop
    # feed-inhibit allein wirkt nicht auf Jogs. Dann endete die Achse aus voller Fahrt.
    assert speed < 5.0, f"{speed:.1f} mm/s beim Abschalten, gefahren wurde mit 25 mm/s"


def _switch_off(observer: Observer, event: float) -> tuple[Sample, Sample, float]:
    """Nenne den Beginn des Bremsens, das Abschalten und die Geschwindigkeit dabei in mm/s."""
    samples = [sample for sample in observer.samples() if sample.time >= event]
    braking = next(sample for sample in samples if sample.pins[BRAKE])
    switched_off = next(sample for sample in samples if not sample.pins[RELEASE])
    before = [s for s in samples if switched_off.time - 0.03 <= s.time <= switched_off.time]
    speed = abs(before[-1].x - before[0].x) / (before[-1].time - before[0].time)
    return braking, switched_off, speed


def _halcmd(*arguments: str) -> None:
    subprocess.run(["halcmd", *arguments], check=True, capture_output=True, timeout=5.0)


def _burn(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        pass
