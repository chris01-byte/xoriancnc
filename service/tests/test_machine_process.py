"""Maschinenprozess ohne LinuxCNC: Takt, Selbsttest, Ausfälle und geordnetes Ende.

Die nachgebildete Freigabekette folgt derselben Uhr wie der Prozess. Ihr Verhalten am echten
Echtzeitteil prüft ``test_release_chain.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from itertools import pairwise
from types import SimpleNamespace

import pytest

from api.schemas import ApiSchemaValidator
from core.machine.process import (
    EXIT_CONTROL_FAILED,
    EXIT_NOT_READY,
    EXIT_REQUESTED,
    TICK_SECONDS,
    MachineProcess,
)

INI = "/run/20261223-140211/xoriancnc.ini"


def test_reports_ready_only_with_its_own_running_linuxcnc() -> None:
    """Bereit heißt: alle Prozesse da, Status von dieser INI, Interpreter bereit (B-24, B-09)."""
    bench = Bench()
    bench.watch.absent = ("milltask",)
    bench.stat.ini_filename = "/run/alt/xoriancnc.ini"
    bench.stat.g5x_index = 0
    seen: list[tuple[float, int]] = []

    def appear(now: float) -> None:
        seen.append((now, len(bench.sent("ready"))))
        if now > 1.0:
            bench.watch.absent = ()
        if now > 2.0:
            bench.stat.ini_filename = INI
        if now > 3.0:
            bench.stat.g5x_index = 1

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
    bench.stat.errors = 1
    beats = bench.chain.beats
    bench.run_for(3 * TICK_SECONDS)
    assert bench.chain.beats > beats
    assert bench.process.exit_code is None

    bench.stat.errors = 10_000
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


def test_a_late_tick_is_not_followed_by_another_one_at_once() -> None:
    """# SAFETY: Zwei Wechsel in einer Millisekunde heben sich für den Echtzeitteil auf."""
    bench = Bench()
    beats: list[float] = []
    original = bench.chain.beat

    def record() -> None:
        beats.append(bench.clock.now)
        original()

    bench.chain.beat = record  # type: ignore[method-assign]
    bench.command.call_takes = 0.09  # jeder Ruf an milltask macht den Takt viel zu lang
    bench.clock.after(3.0, bench.process.request_stop)
    bench.process.run(1)

    pauses = [after - before for before, after in pairwise(beats)]
    assert len(pauses) > 50
    assert min(pauses) > 0.004


def test_switches_on_again_right_after_a_late_tick() -> None:
    """# SAFETY: Das Scharfschalten muss im Echtzeitteil ankommen, auch wenn ein Takt hing."""
    bench = Bench().ready().enabled()
    bench.command.call_takes = 0.5
    bench.run_for(0.6)
    bench.command.call_takes = 0.0
    bench.run_for(0.5)
    assert not bench.chain.released

    bench.request("enable")
    # Die nächsten Takte folgen ohne Pause aufeinander, wie nach einem blockierenden Befehl.
    for _ in range(5):
        bench.process.tick()
    bench.run_for(1.0)

    assert bench.chain.released
    assert bench.stat.task_state == "ON"
    assert bench.events("sequence_failed") == []


def test_never_disarms_a_released_chain() -> None:
    """# SAFETY: Entschärft überwacht der Watchdog nichts. Dieser Zustand darf nie nötig sein."""
    bench = Bench().ready().enabled()
    bench.stat.task_state = "OFF"
    disarmed: list[bool] = []
    original = bench.chain.arm

    def record(active: bool) -> None:
        if not active and bench.chain.released:
            disarmed.append(True)
        original(active)

    bench.chain.arm = record  # type: ignore[method-assign]
    bench.request("enable")
    bench.run_for(1.0)

    assert bench.stat.task_state == "ON"
    assert disarmed == []


def test_a_hanging_milltask_is_a_failure() -> None:
    """Bleibt die Quittung aus, meldet das Python-Modul keinen Fehler, es dauert nur 5 s."""
    bench = Bench().ready().enabled()
    bench.command.call_takes = 5.0

    assert bench.run_until_exit() == EXIT_CONTROL_FAILED
    assert bench.failure() == "milltask antwortet nicht."


def test_a_short_hang_releases_nothing_by_itself() -> None:
    """# SAFETY: Läuft milltask nach 0,5 s weiter, bleibt die Freigabe trotzdem weg."""
    bench = Bench().ready().enabled()
    bench.command.call_takes = 0.5
    bench.run_for(0.6)
    bench.command.call_takes = 0.0
    bench.run_for(1.0)

    assert bench.process.exit_code is None
    assert not bench.chain.released
    (event,) = [event for event in bench.sent("event") if event["name"] == "release_lost"]
    assert "neu einschalten und referenzieren" in event["message"]


def test_enabling_arms_the_chain_before_the_machine() -> None:
    """# SAFETY: Erst Not-Aus zurücksetzen, dann Kette neu schärfen, zuletzt einschalten."""
    bench = Bench().ready()

    response = bench.request("enable")

    assert response["status"] == "accepted"
    bench.run_for(1.0)
    assert bench.command.calls == [("state", "RESET"), ("state", "ON")]
    assert bench.stat.task_state == "ON"
    assert bench.chain.released
    assert bench.chain.arm_edges == [True]

    # Schon eingeschaltet: Ein zweites Kommando fasst die Maschine nicht noch einmal an.
    assert bench.request("enable")["status"] == "accepted"
    bench.run_for(0.5)
    assert len(bench.command.calls) == 2


def test_enabling_fails_visibly_while_the_estop_is_active() -> None:
    """Ein anstehender Not-Aus schärft weder die Kette, noch schaltet er ein."""
    bench = Bench().ready()
    bench.command.ignored = {"RESET"}

    bench.request("enable")
    bench.run_for(2.0)

    assert ("state", "ON") not in bench.command.calls
    assert bench.chain.armed is False
    assert bench.events("sequence_failed") == ["Der Not-Aus steht noch an."]


def test_an_estop_that_returns_at_once_is_named_as_the_cause() -> None:
    """LinuxCNC verlässt den Not-Aus kurz und fällt zurück, solange die Hardwarekette offen ist."""
    bench = Bench().ready()
    bench.command.ignored = {"ON"}

    bench.request("enable")
    bench.run_for(0.2)
    bench.stat.task_state = "ESTOP"
    bench.run_for(2.0)

    assert bench.events("sequence_failed") == ["Der Not-Aus steht noch an."]


def test_enabling_without_release_never_switches_on() -> None:
    """# SAFETY: Gibt die Kette nicht frei, bekommt LinuxCNC keinen Einschaltbefehl."""
    bench = Bench().ready()
    bench.chain.fault = "dead"

    bench.request("enable")
    bench.run_for(2.0)

    assert ("state", "ON") not in bench.command.calls
    assert bench.events("sequence_failed") == ["Die Freigabekette gibt die Maschine nicht frei."]


def test_switching_off_replaces_a_running_enable_sequence() -> None:
    """# SAFETY: Sonst schaltete dessen letzter Schritt nach dem „Aus" doch noch ein."""
    bench = Bench().ready()
    bench.request("enable")
    bench.run_for(2 * TICK_SECONDS)
    assert ("state", "ON") not in bench.command.calls

    assert bench.switch_off()["status"] == "accepted"
    bench.run_for(2.0)

    assert ("state", "ON") not in bench.command.calls
    assert bench.command.calls[-2:] == [("abort",), ("state", "OFF")]
    assert bench.events("sequence_failed") == []


def test_switching_off_never_comes_too_late() -> None:
    """# SAFETY: Einschalten verfällt nach einem Hänger, Ausschalten nie."""
    bench = Bench().ready().enabled()

    assert bench.switch_off(age=5.0)["status"] == "accepted"

    assert bench.stat.task_state == "OFF"


def test_switching_off_brakes_first() -> None:
    """# SAFETY: Ohne Rampe verlöre eine schnelle Achse Schritte, und niemand bemerkte es."""
    bench = Bench().ready().enabled()
    bench.stat.velocity = 50.0
    bench.command.on_abort = lambda: bench.clock.after(0.25, bench.stop_moving)
    started = bench.clock.now

    assert bench.switch_off()["status"] == "accepted"

    assert bench.command.velocity_at_off == 0.0
    assert bench.clock.now - started < 0.4


def test_switching_off_waits_for_no_axis_that_keeps_moving() -> None:
    """# SAFETY: Wirkt der Abbruch nicht, folgt das Ausschalten nach einer halben Sekunde."""
    bench = Bench().ready().enabled()
    bench.stat.velocity = 50.0
    started = bench.clock.now

    assert bench.switch_off()["status"] == "accepted"

    assert bench.stat.task_state == "OFF"
    assert bench.clock.now - started < 0.7


def test_the_release_goes_when_linuxcnc_ignores_switching_off() -> None:
    """# SAFETY: „Angenommen" heißt aus. Tut es LinuxCNC nicht, nimmt die Freigabekette den
    Achsen die Freigabe."""
    bench = Bench().ready().enabled()
    bench.command.ignored = {"OFF"}

    response = bench.switch_off()

    assert response["status"] == "rejected"
    assert response["message"] == "LinuxCNC hat die Maschine nicht ausgeschaltet."
    assert bench.failure() == response["message"]
    assert bench.run_until_exit() == EXIT_CONTROL_FAILED
    assert not bench.chain.released


def test_no_error_keeps_the_machine_from_being_switched_off() -> None:
    """# SAFETY: Scheitert der Abbruch, folgt das Ausschalten trotzdem."""
    bench = Bench().ready().enabled()

    def refuse() -> None:
        raise LinuxCncError("abort refused")

    bench.command.on_abort = refuse

    assert bench.switch_off()["status"] == "accepted"
    assert bench.stat.task_state == "OFF"


def test_an_enable_sequence_that_linuxcnc_breaks_off_is_reported() -> None:
    """Der Bediener wartete sonst auf eine Maschine, die niemand mehr einschaltet."""
    bench = Bench().ready()
    bench.command.refused = {"ON"}

    bench.request("enable")
    bench.run_for(0.5)

    (message,) = bench.events("sequence_failed")
    assert "nicht angenommen" in str(message)


def test_switching_off_costs_no_release() -> None:
    """LinuxCNC quittiert das Ausschalten erst nach 0,18 s, unter Last später. In einem Takt mit
    dem Abbruch löste die Freigabekette aus, und der Bediener bekäme eine falsche Meldung."""
    bench = Bench().ready().enabled()
    bench.command.abort_takes, bench.command.state_takes = 0.1, 0.24

    bench.switch_off()
    bench.run_for(1.0)

    assert bench.stat.task_state == "OFF"
    assert bench.chain.released
    assert bench.events("release_lost") == []


def test_linuxcnc_must_notice_an_open_estop_chain() -> None:
    """# SAFETY: Hängt io, läuft das Programm weiter und die Maschine nach dem Entriegeln los."""
    bench = Bench().ready().enabled()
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
    bench.chain.estop_chain_closed = False
    bench.run_for(2 * TICK_SECONDS)
    bench.chain.estop_chain_closed = True

    bench.run_for(0.6)

    assert bench.failure() == "LinuxCNC hat den Not-Aus nicht bemerkt."


def test_an_estop_that_linuxcnc_notices_is_no_failure() -> None:
    """Der gewöhnliche Fall: LinuxCNC geht in den Not-Aus und bleibt dort."""
    bench = Bench().ready().enabled()
    bench.chain.estop_chain_closed = False
    bench.run_for(0.2)
    bench.stat.task_state = "ESTOP"

    bench.run_for(2.0)

    assert bench.events("control_failed") == []

    # Der Not-Aus von vorhin darf das nächste Einschalten nicht beenden.
    bench.chain.estop_chain_closed = True
    bench.request("enable")
    bench.run_for(2.0)
    assert bench.stat.task_state == "ON"
    assert bench.events("control_failed") == []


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


@pytest.mark.parametrize("reason", ["service_gone", "sigterm"])
def test_the_end_of_the_service_stops_before_it_switches_off(reason: str) -> None:
    """# SAFETY: Erst abbrechen und Stillstand abwarten, dann ausschalten, dann enden."""
    bench = Bench().ready().enabled()
    bench.command.calls.clear()
    bench.stat.velocity = 25.0
    bench.command.on_abort = lambda: bench.clock.after(0.12, bench.stop_moving)

    if reason == "service_gone":
        bench.channel.closed = True
    else:
        bench.process.request_stop()
    started = bench.clock.now
    exit_code = bench.run_until_exit()

    assert exit_code == EXIT_REQUESTED
    assert bench.command.calls == [("abort",), ("state", "OFF")]
    assert bench.command.velocity_at_off == 0.0
    assert bench.clock.now - started < 0.5


def test_an_axis_that_does_not_stop_is_switched_off_anyway() -> None:
    """# SAFETY: Wirkt der Abbruch nicht, folgt nach einer Sekunde das Ausschalten."""
    bench = Bench().ready().enabled()
    bench.stat.velocity = 25.0
    bench.channel.closed = True
    started = bench.clock.now

    assert bench.run_until_exit() == EXIT_REQUESTED
    assert bench.command.calls[-1] == ("state", "OFF")
    assert bench.clock.now - started < 2.0


def test_the_process_never_outlives_the_service() -> None:
    """# SAFETY: Scheitert beim Abschalten jeder Befehl, endet der Prozess trotzdem."""
    bench = Bench().ready().enabled()
    bench.channel.closed = True
    bench.command.raises = True
    started = bench.clock.now

    assert bench.run_until_exit() in {EXIT_REQUESTED, EXIT_CONTROL_FAILED}
    assert bench.clock.now - started < 4.0


def test_the_shutdown_does_not_wait_for_every_slow_step() -> None:
    """# SAFETY: Antwortet milltask nur schleppend, endet LinuxCNC trotzdem nach drei Sekunden."""
    bench = Bench().ready().enabled()
    bench.stat.velocity = 25.0
    bench.command.call_takes = 3.5
    bench.channel.closed = True
    started = bench.clock.now

    assert bench.run_until_exit() == EXIT_REQUESTED
    assert bench.clock.now - started < 5.0


def test_a_command_that_comes_too_late_is_not_carried_out() -> None:
    """# SAFETY: Nach einem Hänger schaltet kein altes Kommando die Maschine plötzlich ein."""
    bench = Bench().ready()

    response = bench.request("enable", age=0.6)
    bench.run_for(1.0)

    assert response["status"] == "rejected"
    assert "zu spät" in response["message"]
    assert bench.command.calls == []


@pytest.mark.parametrize("stopping", [False, True])
def test_answers_every_command_it_does_not_carry_out(stopping: bool) -> None:
    """Der Service wartet auf jede Antwort, auch beim Abschalten."""
    bench = Bench().ready()
    if stopping:
        bench.process.request_stop()

    response = bench.request("enable") if stopping else bench.refuse_unknown()

    assert response["status"] == "rejected"
    assert response["message"]


# ---- Nachbildungen -------------------------------------------------------------------------------


class LinuxCncError(Exception):
    """Entspricht ``linuxcnc.error``."""


class Clock:
    """Eine Uhr, die nur beim Schlafen vergeht."""

    def __init__(self) -> None:
        self.now = 0.0
        self.on_sleep: Callable[[float], None] = lambda _now: None
        self._due: list[tuple[float, Callable[[], None]]] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        assert self.now < 300.0, "Der Maschinenprozess kommt nicht zum Ende."
        for item in [item for item in self._due if item[0] <= self.now]:
            self._due.remove(item)
            item[1]()
        self.on_sleep(self.now)

    def after(self, seconds: float, action: Callable[[], None]) -> None:
        self._due.append((self.now + seconds, action))


class Chain:
    """Freigabekette mit den Eigenheiten von ``watchdog`` und ``oneshot`` aus LinuxCNC 2.9.4.

    Sie tastet jede Millisekunde ab. Ein Signal, das schneller hin und zurück wechselt, sieht sie
    nicht. Solange sie nicht scharf ist, achtet sie auch nicht auf das Lebenszeichen.
    """

    _SAMPLED_EVERY = 0.001

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._last_beat = float("-inf")
        self._seen_beat = float("-inf")
        self._watchdog_ok = False
        self._disarmed_since = float("-inf")
        self.armed = False
        self.arm_edges: list[bool] = []
        self.beats = 0
        self.fault: str | None = None
        self.broken = False
        self.frozen = False
        self.estop_chain_closed = True
        self.heartbeat_echo = False

    def beat(self) -> None:
        self._update()
        self.beats += 1
        if not self.frozen:
            self.heartbeat_echo = not self.heartbeat_echo
        if self._clock.now - self._last_beat >= self._SAMPLED_EVERY:
            self._seen_beat = self._clock.now
        self._last_beat = self._clock.now

    def arm(self, active: bool) -> None:
        self._update()
        if self.armed and not active:
            self._disarmed_since = self._clock.now
        if active and not self.armed:
            if self._clock.now - self._disarmed_since >= self._SAMPLED_EVERY:
                self._watchdog_ok = True
            self.arm_edges.append(True)
        self.armed = active

    def _age(self) -> float:
        return self._clock.now - self._seen_beat

    def _update(self) -> None:
        if self.armed and self._age() > 0.3 and self.fault not in {"stays_on", "rearms"}:
            self._watchdog_ok = False

    @property
    def heartbeat_seen(self) -> bool:
        return self.fault != "deaf" and self._age() < 0.15

    @property
    def braking(self) -> bool:
        return self.fault != "no_brake" and self._age() >= 0.15

    @property
    def released(self) -> bool:
        if self.broken:
            raise RuntimeError("HAL pin is gone")
        if self.fault == "bypassed":
            return True
        self._update()
        if self.fault == "rearms":
            return self.armed and self._watchdog_ok and self._age() < 0.3
        return self.fault != "dead" and self.armed and self._watchdog_ok


class Stat:
    """Die Felder von ``linuxcnc.stat``, die der Prozess liest."""

    def __init__(self) -> None:
        self.ini_filename = INI
        self.g5x_index = 1
        self.optional_stop = True
        self.task_state = "ESTOP"
        self.joints = 3
        self.velocity = 0.0
        self.errors = 0

    @property
    def joint(self) -> tuple[dict[str, float], ...]:
        return ({"velocity": self.velocity}, *({"velocity": 0.0} for _ in range(15)))

    def poll(self) -> None:
        if self.errors > 0:
            self.errors -= 1
            raise LinuxCncError("emcStatusBuffer invalid")


class Command:
    """Zeichnet Kommandos auf und führt Zustandswechsel sofort aus."""

    def __init__(self, stat: Stat, clock: Clock) -> None:
        self._stat = stat
        self._clock = clock
        self.calls: list[tuple[object, ...]] = []
        self.call_takes = self.abort_takes = self.state_takes = 0.0
        self.ignored: set[str] = set()
        self.refused: set[str] = set()
        self.raises = False
        self.on_abort: Callable[[], None] = lambda: None
        self.velocity_at_off: float | None = None

    def set_optional_stop(self, _value: object) -> None:
        self._clock.now += self.call_takes
        if self.raises:
            raise LinuxCncError("no")

    def state(self, value: str) -> None:
        self._clock.now += self.state_takes
        self.calls.append(("state", value))
        if self.raises or value in self.refused:
            raise LinuxCncError("no")
        if value == "OFF":
            self.velocity_at_off = self._stat.velocity
        if value not in self.ignored:
            self._stat.task_state = value

    def abort(self) -> None:
        self._clock.now += self.abort_takes
        self.calls.append(("abort",))
        if self.raises:
            raise LinuxCncError("no")
        self.on_abort()


class Watch:
    """Prozessaufsicht mit einstellbarem Ergebnis."""

    def __init__(self) -> None:
        self.absent: tuple[str, ...] = ()
        self.ended_names: tuple[str, ...] = ()
        self.broken = False

    def find(self) -> tuple[str, ...]:
        return self.absent

    def ended(self) -> tuple[str, ...]:
        if self.broken:
            raise OSError("select failed")
        return self.ended_names


class Channel:
    """Kanal, der jede gesendete Nachricht gegen den Vertrag prüft."""

    def __init__(self) -> None:
        self._validator = ApiSchemaValidator()
        self.closed = False
        self.incoming: list[dict[str, object]] = []
        self.messages: list[dict[str, object]] = []
        self.broken: str | None = None

    def send(self, message: dict[str, object], *, droppable: bool = False) -> None:
        if self.broken == "send" and droppable:
            raise RuntimeError("cannot send")
        document = {"v": 1, **message}
        self.validate(document)
        self.messages.append(document)

    def validate(self, document: dict[str, object]) -> None:
        self._validator.validate_machine_process(document)

    def flush(self) -> None:
        return

    def receive(self) -> list[dict[str, object]]:
        if self.broken == "receive":
            raise ValueError("not JSON")
        messages, self.incoming = self.incoming, []
        return messages


class Bench:
    """Ein Maschinenprozess mit lauter Nachbildungen."""

    def __init__(self) -> None:
        self.clock = Clock()
        self.chain = Chain(self.clock)
        self.stat = Stat()
        self.command = Command(self.stat, self.clock)
        self.watch = Watch()
        self.channel = Channel()
        linuxcnc = SimpleNamespace(
            stat=lambda: self.stat,
            command=lambda: self.command,
            error=LinuxCncError,
            version="2.9.4",
            STATE_ESTOP="ESTOP",
            STATE_ESTOP_RESET="RESET",
            STATE_ON="ON",
            STATE_OFF="OFF",
        )
        self.process = MachineProcess(
            linuxcnc,  # type: ignore[arg-type]
            self.chain,
            self.watch,
            self.channel,
            INI,
            clock=self.clock,
            sleep=self.clock.sleep,
        )

    def ready(self) -> Bench:
        """Bringe den Prozess bis zur Bereitschaft."""
        self.process._wait_until_ready()
        self.process._prove_release_chain()
        self.chain.arm_edges.clear()
        return self

    def enabled(self) -> Bench:
        self.request("enable")
        self.run_for(1.0)
        assert self.stat.task_state == "ON"
        return self

    def run_for(self, seconds: float) -> None:
        """Führe Takte aus. Ein noch nicht bereiter Prozess startet dabei ganz normal."""
        end = self.clock.now + seconds
        if not self.chain.beats:
            self.clock.after(seconds, self.process.request_stop)
            self.process.run(1)
            return
        while self.clock.now < end and self.process.exit_code is None:
            self.process.tick()
            self.clock.sleep(TICK_SECONDS)

    def run_until_exit(self) -> int | None:
        self.run_for(20.0)
        return self.process.exit_code

    def switch_off(self, *, age: float = 0.0) -> dict[str, object]:
        """Schalte aus und warte wie der Service auf die Bestätigung."""
        self.send("disable", age=age)
        for _ in range(100):
            self.run_for(TICK_SECONDS)
            for response in self.sent("response"):
                if response["id"] == "disable":
                    return response
        raise AssertionError("keine Antwort auf das Ausschalten")

    def send(self, name: str, *, age: float) -> None:
        command = {"v": 1, "type": "command", "id": name, "name": name}
        command["sent_at"] = self.clock.now - age
        self.channel.validate(command)
        self.channel.incoming.append(command)

    def request(self, name: str, *, age: float = 0.0) -> dict[str, object]:
        identifier = f"c{len(self.channel.messages)}"
        command = {"v": 1, "type": "command", "id": identifier, "name": name}
        command["sent_at"] = self.clock.now - age
        self.channel.validate(command)
        self.channel.incoming.append(command)
        self.process.tick()
        (response,) = [m for m in self.sent("response") if m["id"] == identifier]
        return response

    def refuse_unknown(self) -> dict[str, object]:
        """Frage nach einem Kommando, das der Vertrag nicht kennt."""
        return {"status": "rejected", "message": self.process._begin("dance")}

    def sent(self, kind: str) -> list[dict[str, object]]:
        return [message for message in self.channel.messages if message["type"] == kind]

    def events(self, name: str) -> list[object]:
        return [event["message"] for event in self.sent("event") if event["name"] == name]

    def failure(self) -> str:
        (cause,) = self.events("control_failed")
        return str(cause)

    def stop_moving(self) -> None:
        self.stat.velocity = 0.0

    def break_part(self, part: str) -> None:
        if part in {"receive", "send"}:
            self.channel.broken = part
        elif part == "ended":
            self.watch.broken = True
        elif part == "poll":
            self.stat.errors = 10_000
        elif part == "released":
            self.chain.broken = True
        else:
            self.command.raises = True
