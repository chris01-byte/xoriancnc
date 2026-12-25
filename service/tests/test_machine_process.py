"""Maschinenprozess ohne LinuxCNC: Takt, Selbsttest, Ausfälle und geordnetes Ende.

Die nachgebildete Freigabekette folgt derselben Uhr wie der Prozess. Ihr Verhalten am echten
Echtzeitteil prüft ``test_release_chain.py``, die Kommandos ``test_operations.py``.
"""

from __future__ import annotations

from itertools import pairwise

import pytest

from core.machine.process import (
    EXIT_CONTROL_FAILED,
    EXIT_NOT_READY,
    EXIT_REQUESTED,
    TICK_SECONDS,
)
from tests.linuxcnc_double import INI, Move
from tests.machine_bench import Bench


def test_says_when_the_values_were_measured() -> None:
    """# SAFETY: Vor dem Lesen, nicht danach. Sonst gälten sie als neuer, als sie sind."""
    bench = Bench().ready()
    poll, read_at = bench.machine.stat().poll, []
    stat = bench.process._stat

    def slow() -> None:
        read_at.append(bench.clock.now)
        poll()
        bench.clock.pass_time(0.005)

    stat.poll = slow  # type: ignore[method-assign]
    bench.run_for(0.1)

    assert bench.status["measured_at"] in read_at
    assert float(str(bench.status["measured_at"])) >= bench.clock.now - 0.06


def test_reports_ready_only_with_its_own_running_linuxcnc() -> None:
    """Bereit heißt: alle Prozesse da, Status von dieser INI, Interpreter bereit (B-24, B-09)."""
    bench = Bench()
    bench.watch.absent = ("milltask",)
    bench.machine.ini_filename = "/run/alt/xoriancnc.ini"
    bench.machine.g5x_index = 0
    seen: list[tuple[float, int]] = []

    def appear(now: float) -> None:
        seen.append((now, len(bench.sent("ready"))))
        if now > 1.0:
            bench.watch.absent = ()
        if now > 2.0:
            bench.machine.ini_filename = INI
        if now > 3.0:
            bench.machine.g5x_index = 1

    bench.clock.on_sleep = appear
    bench.run_for(5.0)

    assert max(now for now, ready in seen if not ready) > 3.0
    (ready,) = bench.sent("ready")
    assert ready["ini"] == INI
    # Nach dem Selbsttest ist die Kette wieder entschärft. Einschalten muss der Bediener.
    assert bench.chain.armed is False


@pytest.mark.parametrize(
    ("fault", "cause"),
    [
        ("bypassed", "gibt frei, ohne scharf zu sein"),
        ("dead", "gibt nicht frei"),
        ("no_brake", "bremst nicht ohne Lebenszeichen"),
        ("stays_on", "schaltet nicht ab ohne Lebenszeichen"),
        ("rearms", "schaltet sich selbst wieder ein"),
        ("deaf", "empfängt kein Lebenszeichen"),
    ],
)
def test_a_broken_release_chain_never_becomes_ready(fault: str, cause: str) -> None:
    """# SAFETY: Der Selbsttest beweist bei jedem Start, dass die Kette abschaltet."""
    bench = Bench()
    bench.chain.fault = fault

    exit_code = bench.process.run(1)

    assert exit_code == EXIT_NOT_READY
    assert bench.sent("ready") == []
    assert bench.failure() == f"Die Freigabekette {cause}."


def test_names_what_is_missing_when_linuxcnc_does_not_come_up() -> None:
    """Der Bediener erfährt die Ursache, nicht nur, dass die Zeit abgelaufen ist."""
    bench = Bench()
    bench.watch.absent = ("milltask",)

    assert bench.process.run(1) == EXIT_NOT_READY
    assert bench.failure() == "LinuxCNC wurde nicht bereit: milltask läuft nicht."
    assert 14.0 < bench.clock.now < 20.0


def test_gives_a_heartbeat_in_every_healthy_tick() -> None:
    """Alle 20 ms wechselt das Lebenszeichen, der Status folgt alle 40 ms."""
    bench = Bench().ready()
    beats = bench.chain.beats

    bench.run_for(1.0)

    assert bench.chain.beats - beats == pytest.approx(50, abs=2)
    assert len(bench.sent("status")) == pytest.approx(25, abs=2)
    release = bench.sent("status")[-1]["release"]
    assert release == {
        "granted": False,
        "heartbeat": True,
        "card": None,
        "drives": None,
        "estop_chain": True,
    }


@pytest.mark.parametrize("part", ["receive", "ended", "poll", "released", "send", "call"])
def test_no_heartbeat_when_any_part_of_the_tick_fails(part: str) -> None:
    """# SAFETY: Das Lebenszeichen kommt zuletzt, also nur nach einem ganz gelungenen Takt."""
    bench = Bench().ready()
    bench.process.tick()  # im nächsten Takt geht ein Status hinaus,
    bench.clock.now += 1.0  # und der Ruf an milltask ist fällig
    beats = bench.chain.beats
    bench.break_part(part)

    for _ in range(4):
        bench.process.tick()

    assert bench.chain.beats == beats


def test_a_single_unreadable_status_costs_one_heartbeat_not_the_machine() -> None:
    """Ein Aussetzer beim Lesen beendet nichts, ein dauernder nach einer Sekunde schon."""
    bench = Bench().ready()
    bench.machine.unreadable = 1
    beats = bench.chain.beats
    bench.run_for(3 * TICK_SECONDS)
    assert bench.chain.beats > beats
    assert bench.process.exit_code is None

    bench.machine.unreadable = 10_000
    bench.run_for(1.2)
    assert bench.failure().startswith("LinuxCNC ist nicht mehr lesbar")


def test_names_the_ended_process_and_leaves_after_the_chain_has_switched_off() -> None:
    """# SAFETY: Stirbt milltask, endet das Lebenszeichen sofort, der Prozess erst nach 0,6 s."""
    bench = Bench().ready().enabled()
    failed_at = bench.clock.now
    bench.watch.ended_names = ("milltask",)

    beats = bench.chain.beats
    exit_code = bench.run_until_exit()

    assert exit_code == EXIT_CONTROL_FAILED
    assert bench.failure() == "milltask hat sich beendet."
    assert bench.chain.beats == beats
    assert not bench.chain.released
    assert 0.55 < bench.clock.now - failed_at < 0.75


def test_a_late_heartbeat_says_what_it_waited_for(capsys: pytest.CaptureFixture[str]) -> None:
    """Sonst bliebe offen, ob LinuxCNC gestockt hat oder der Rechner."""
    bench = _moving()
    bench.machine.takes["set_optional_stop"] = 0.21
    bench.run_for(0.2)
    bench.machine.takes.clear()
    bench.run_for(0.2)
    bench.clock.pass_time(0.25)
    bench.run_for(0.1)

    printed = capsys.readouterr().err
    assert "Lebenszeichen 0,23 s ausgeblieben, davon 0,21 s in LinuxCNC." in printed
    assert "Lebenszeichen 0,27 s ausgeblieben, davon 0,00 s in LinuxCNC." in printed


def test_a_late_tick_is_not_followed_by_another_one_at_once() -> None:
    """# SAFETY: Zwei Wechsel in einer Millisekunde heben sich für den Echtzeitteil auf."""
    bench = Bench()
    beats: list[float] = []
    original = bench.chain.beat

    def record() -> None:
        beats.append(bench.clock.now)
        original()

    bench.chain.beat = record  # type: ignore[method-assign]
    # Jeder Ruf an milltask macht den Takt viel zu lang.
    bench.machine.takes["set_optional_stop"] = 0.09
    bench.clock.after(3.0, bench.process.request_stop)
    bench.process.run(1)

    pauses = [after - before for before, after in pairwise(beats)]
    assert len(pauses) > 50
    assert min(pauses) > 0.004


def test_a_hanging_milltask_is_a_failure() -> None:
    """Bleibt die Quittung aus, meldet das Python-Modul keinen Fehler, es dauert nur 5 s."""
    bench = Bench().ready().enabled()
    bench.machine.takes["set_optional_stop"] = 5.0

    assert bench.run_until_exit() == EXIT_CONTROL_FAILED
    assert bench.failure() == "milltask antwortet nicht."


def test_a_short_hang_releases_nothing_by_itself() -> None:
    """# SAFETY: Läuft milltask nach 0,5 s weiter, bleibt die Freigabe trotzdem weg."""
    bench = Bench().ready().enabled()
    bench.machine.takes["set_optional_stop"] = 0.5
    bench.run_for(0.6)
    bench.machine.takes["set_optional_stop"] = 0.0
    bench.run_for(1.0)

    assert bench.process.exit_code is None
    assert not bench.chain.released
    (event,) = [event for event in bench.sent("event") if event["name"] == "release_lost"]
    assert "neu einschalten und referenzieren" in event["message"]


def test_a_single_missing_echo_after_a_long_time_is_no_failure() -> None:
    """Gezählt werden nur ausbleibende Echos hintereinander."""
    bench = Bench().ready().enabled()
    bench.run_for(5.0)

    bench.chain.frozen = True
    bench.run_for(3 * TICK_SECONDS)
    bench.chain.frozen = False
    bench.run_for(1.0)

    assert bench.events("control_failed") == []


def test_a_realtime_part_that_stands_still_is_a_failure() -> None:
    """# SAFETY: Seine Ausgänge bleiben stehen, wie sie sind. Die Kette kann nichts abschalten."""
    bench = Bench().ready().enabled()
    bench.chain.frozen = True

    bench.run_for(0.5)

    assert bench.failure() == "Der Echtzeitteil von LinuxCNC steht."


def test_a_late_tick_is_not_mistaken_for_a_standing_realtime_part() -> None:
    """Stockt der Maschinenprozess selbst, hat der Echtzeitteil trotzdem gerechnet."""
    bench = Bench().ready().enabled()

    for _ in range(20):
        bench.clock.now += 0.1
        bench.process.tick()

    assert bench.events("control_failed") == []


def test_linuxcnc_must_notice_an_open_estop_chain() -> None:
    """# SAFETY: Hängt io, läuft das Programm weiter und die Maschine nach dem Entriegeln los."""
    bench = Bench().ready().enabled()
    bench.machine.overlooks_estop = True
    bench.chain.estop_chain_closed = False
    bench.run_for(0.4)
    assert bench.events("control_failed") == []

    bench.run_for(0.2)

    assert bench.failure() == "LinuxCNC hat den Not-Aus nicht bemerkt."
    assert bench.run_until_exit() == EXIT_CONTROL_FAILED
    assert not bench.chain.released


def test_a_short_opening_of_the_estop_chain_counts_as_well() -> None:
    """# SAFETY: Das Schütz ist dann abgefallen, auch wenn der Kontakt schon wieder schließt."""
    bench = Bench().ready().enabled()
    bench.machine.overlooks_estop = True
    bench.chain.estop_chain_closed = False
    bench.run_for(2 * TICK_SECONDS)
    bench.chain.estop_chain_closed = True

    bench.run_for(0.6)

    assert bench.failure() == "LinuxCNC hat den Not-Aus nicht bemerkt."


def test_an_estop_that_linuxcnc_notices_is_no_failure() -> None:
    """Der gewöhnliche Fall: LinuxCNC geht in den Not-Aus und bleibt dort."""
    bench = Bench().ready().enabled()
    bench.chain.estop_chain_closed = False
    bench.run_for(2.0)
    assert bench.activity == "estop"

    # Der Not-Aus von vorhin darf das nächste Einschalten nicht beenden.
    bench.chain.estop_chain_closed = True
    assert bench.request("machine.enable")["status"] == "accepted"
    bench.run_for(2.0)
    assert bench.activity == "idle"
    assert bench.events("control_failed") == []


@pytest.mark.parametrize("reason", ["service_gone", "sigterm"])
def test_the_end_of_the_service_stops_before_it_switches_off(reason: str) -> None:
    """# SAFETY: Erst abbrechen und Stillstand abwarten, dann ausschalten, dann enden."""
    bench = _moving()
    speeds: list[float] = []
    original = bench.machine.lose_power

    def note(state: int, *, by_linuxcnc: bool = True) -> None:
        speeds.append(bench.machine.axes[0].velocity)
        original(state, by_linuxcnc=by_linuxcnc)

    bench.machine.lose_power = note  # type: ignore[method-assign]
    if reason == "service_gone":
        bench.channel.closed = True
    else:
        bench.process.request_stop()
    started = bench.clock.now
    exit_code = bench.run_until_exit()

    assert exit_code == EXIT_REQUESTED
    assert bench.commands == ["abort", "state"]
    assert speeds == [0.0]
    assert bench.clock.now - started < 0.5


def test_an_axis_that_does_not_stop_is_switched_off_anyway() -> None:
    """# SAFETY: Wirkt der Abbruch nicht, folgt das Ausschalten trotzdem."""
    bench = _moving()
    bench.machine.ignored = {"abort"}
    bench.channel.closed = True
    started = bench.clock.now

    assert bench.run_until_exit() == EXIT_REQUESTED
    assert bench.commands == ["abort", "state"]
    assert bench.clock.now - started < 1.0


def test_the_end_of_the_service_never_cuts_off_braking() -> None:
    """# SAFETY: Nach drei Sekunden endete der Prozess, und die Achse stand ohne Rampe still."""
    bench = _moving()
    travel = bench.machine.axes[0].travel
    assert travel is not None
    travel.speed = 150.0
    bench.machine.braking_share = 0.1
    bench.run_for(TICK_SECONDS)
    speeds: list[float] = []
    switch_off = bench.machine.lose_power

    def note(state: int, *, by_linuxcnc: bool = True) -> None:
        speeds.append(bench.machine.axes[0].velocity)
        switch_off(state, by_linuxcnc=by_linuxcnc)

    bench.machine.lose_power = note  # type: ignore[method-assign]
    bench.channel.closed = True
    started = bench.clock.now

    assert bench.run_until_exit() == EXIT_REQUESTED
    assert speeds == pytest.approx([0.0], abs=1e-6)
    assert bench.clock.now - started > 5.0


def test_the_process_never_outlives_the_service() -> None:
    """# SAFETY: Scheitert beim Abschalten jeder Befehl, endet der Prozess trotzdem."""
    bench = _moving()
    bench.channel.closed = True
    bench.machine.refused = {"abort", "state", "set_optional_stop"}
    started = bench.clock.now

    assert bench.run_until_exit() in {EXIT_REQUESTED, EXIT_CONTROL_FAILED}
    assert bench.clock.now - started < 4.0


def test_the_shutdown_does_not_wait_for_every_slow_step() -> None:
    """# SAFETY: Antwortet milltask nur schleppend, endet LinuxCNC trotzdem nach drei Sekunden."""
    bench = _moving()
    bench.machine.takes["set_optional_stop"] = 3.5
    bench.machine.ignored = {"abort"}
    bench.channel.closed = True
    started = bench.clock.now

    assert bench.run_until_exit() == EXIT_REQUESTED
    assert bench.clock.now - started < 5.0


def test_a_shutdown_that_gets_stuck_ends_anyway() -> None:
    """# SAFETY: Die Frist liegt außerhalb des Ablaufs. Kein Fehler darin hält den Prozess am
    Leben, wenn der Service weg ist."""
    bench = _moving()
    bench.process._operations.advance = lambda: None  # type: ignore[method-assign]
    bench.channel.closed = True
    started = bench.clock.now

    assert bench.run_until_exit() == EXIT_REQUESTED
    assert bench.clock.now - started < 3.5


def test_a_failure_during_a_program_names_the_last_line() -> None:
    """Fällt die Steuerung aus, erfährt der Bediener trotzdem, wo das Teil unfertig blieb."""
    bench = _moving()

    bench.watch.ended_names = ("milltask",)
    bench.run_for(TICK_SECONDS)

    names = [event["name"] for event in bench.sent("event")]
    assert names == ["program_ended", "control_failed"]
    (ended,) = [event for event in bench.sent("event") if event["name"] == "program_ended"]
    assert ended["data"] == {"program": "part.ngc", "outcome": "failed", "line": 1}


def _moving() -> Bench:
    """Ein Programm fährt."""
    bench = Bench().ready().homed().loaded([Move(1, 300.0)])
    bench.request("program.start")
    bench.run_for(0.3)
    assert bench.machine.axes[0].velocity > 0
    bench.machine.calls.clear()
    return bench
