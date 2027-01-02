"""Aufsicht des Service über die Steuerung, mit nachgebildetem LinuxCNC.

Am echten LinuxCNC prüfen ``test_control_start.py`` und ``test_release_chain.py``.
"""

from __future__ import annotations

import json
import os
import resource
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from pathlib import Path

import pytest

from api.schemas import ApiSchemaValidator
from config.profile import load_profile
from core import commands
from core.errors import SimulatorStartupError
from core.machine import process
from core.machine import starter as starter_module
from core.machine.control import Answer, Control, ControlUnavailableError
from core.machine.order import StartOrder
from core.machine.run_directory import create_run_directory
from core.machine.supervision import hal_is_open, processes_of, running_instances
from core.operation_log import LOGGER_NAME
from tests.hal import fake_linuxcnc
from tests.starter_double import StarterInAThread

_FAILED_STARTS = Path(__file__).parent / "fixtures" / "mesa_failed_starts.json"
"""Aufgezeichnet mit dem echten Treiber und einer nachgebildeten Karte."""
_ORDER = StartOrder(load_profile(Path(__file__).parents[2] / "profiles/sim.toml").document, "")


class Stage:
    """Ein nachgebildetes LinuxCNC und alles, was die Aufsicht darüber protokolliert."""

    def __init__(self, directory: Path, caplog: pytest.LogCaptureFixture) -> None:
        self.directory = directory / "fake"
        self.runtime = directory / "runtime"
        self.memory = directory / "memory"
        self._caplog = caplog
        self.controls: list[Control] = []
        self.starter: StarterInAThread | None = None
        """Der zur letzten Steuerung gehört."""

    def control(self, scenario: str = fake_linuxcnc.SERVE, *, timeout: float = 10.0) -> Control:
        self.starter = StarterInAThread(
            self.runtime, self.memory, executable=fake_linuxcnc.install(self.directory, scenario)
        )
        control = Control(_ORDER, self.starter, startup_timeout_seconds=timeout)
        self.controls.append(control)
        return control

    @property
    def script(self) -> subprocess.Popen[bytes]:
        """Das Startskript des laufenden LinuxCNC."""
        assert self.starter is not None and self.starter.starter is not None
        script = self.starter.starter._script
        assert script is not None
        return script

    def connected(self, scenario: str = fake_linuxcnc.SERVE) -> Control:
        control = self.control(scenario)
        control.start()
        control.wait_until_connected()
        return control

    @property
    def reports(self) -> list[tuple[str, str]]:
        return [(entry.levelname.lower(), entry.getMessage()) for entry in self._caplog.records]

    @property
    def calls(self) -> list[str]:
        return fake_linuxcnc.calls(self.directory)

    @property
    def machine_process(self) -> int:
        return int((self.directory / fake_linuxcnc.PID_FILE).read_text(encoding="utf-8"))


@pytest.fixture
def stage(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, no_other_linuxcnc: None
) -> Iterator[Stage]:
    caplog.set_level("INFO", logger=LOGGER_NAME)
    stage = Stage(tmp_path, caplog)
    yield stage
    for control in stage.controls:
        control.stop()


def test_the_stand_in_speaks_the_contract() -> None:
    """Sonst prüften die Tests hier etwas, das es nicht gibt."""
    for activity in ("estop", "off", "idle"):
        ApiSchemaValidator().validate_machine_process({"v": 1, **fake_linuxcnc.status(activity)})


def test_connects_commands_and_ends_in_order(stage: Stage) -> None:
    """Gutfall: bereit, Kommando beantwortet, geordnetes Ende ohne Rest."""
    control = stage.connected()
    assert control.state == "connected"
    assert control.failure is None
    # Bereit heißt: Es gibt schon einen Status, den jemand anzeigen darf.
    assert control.status is not None
    assert control.status["activity"] == "estop"

    assert control.request("machine.enable", {}).result(2.0) == Answer()
    # Wer die Antwort hat, sieht ihre Wirkung.
    assert control.status["activity"] == "idle"
    refused = control.request("program.start", {}).result(2.0)
    control.stop()

    assert refused == Answer("not_homed", "Probe", begun=False)
    # Unter dieser Kennung nennt der Status später eine MDI-Zeile, die zu Ende ist.
    assert refused.id
    assert stage.calls[1:] == [
        "command machine.enable",
        "command program.start",
        "service gone",
        "end",
    ]
    assert control.failure is None
    assert control.status is None
    assert control.last_status is not None  # Daraus liest der Service, welche Nullpunkte galten.
    with pytest.raises(ControlUnavailableError):
        control.request("machine.enable", {})


def test_linuxcnc_always_speaks_english(stage: Stage, monkeypatch: pytest.MonkeyPatch) -> None:
    """Auf einem deutschen Ubuntu übersetzte es selbst, zum Teil falsch, und nichts passte mehr."""
    for name in ("LANG", "LC_MESSAGES", "LC_ALL"):
        monkeypatch.setenv(name, "de_DE.UTF-8")
    monkeypatch.setenv("LANGUAGE", "de:en")

    stage.connected()

    language = json.loads((stage.directory / fake_linuxcnc.LANGUAGE_FILE).read_text())
    # LANGUAGE geht bei gettext jeder anderen Angabe vor.
    assert language["LC_ALL"] == "C.UTF-8"
    assert "LANGUAGE" not in language


def test_nothing_is_sent_before_the_control_is_ready(stage: Stage) -> None:
    """# SAFETY: Verbunden heißt noch nicht bereit. Das Kommando käme mitten in den Selbsttest."""
    control = stage.control("wait 0.4\nready\nserve")
    control.start()
    assert _until(lambda: control._channel is not None)

    with pytest.raises(ControlUnavailableError):
        control.request("machine.enable", {})

    control.wait_until_connected()
    assert control.request("machine.disable", {}).result(2.0) == Answer()
    assert "command machine.enable" not in stage.calls


def test_nobody_waits_for_an_answer_that_never_comes(stage: Stage) -> None:
    """# SAFETY: Fällt die Steuerung aus, erfährt es jeder, der noch auf eine Antwort wartet."""
    control = stage.connected()
    answers = [control.request("ignored", {}) for _ in range(3)]
    assert _until(lambda: stage.calls.count("command ignored") == 3)
    assert not any(answer.done() for answer in answers)

    os.kill(stage.machine_process, signal.SIGKILL)

    for answer in answers:
        with pytest.raises(ControlUnavailableError):
            answer.result(2.0)


def test_a_given_up_command_disturbs_no_other(stage: Stage) -> None:
    """Der Service wartet nicht ewig. Eine späte Antwort darf die Aufsicht nicht beenden."""
    control = stage.connected()
    given_up = control.request("machine.enable", {})
    given_up.cancel()

    assert control.request("machine.disable", {}).result(2.0) == Answer()
    assert control.state == "connected"


def test_a_failed_start_names_cause_and_output(stage: Stage) -> None:
    """Der Grund steht in der Ausgabe von LinuxCNC. Früher ging sie verloren (B-50)."""
    control = stage.control("broken")
    control.start()

    with pytest.raises(SimulatorStartupError, match="nonsense"):
        control.wait_until_connected()

    assert control.state == "failed"
    assert control.failure is not None
    assert control.failure.cause == "LinuxCNC hat sich beim Start beendet (Exit-Code 1)."
    assert control.failure.during == "start"
    assert "Pin 'nonsense' does not exist" in "\n".join(control.failure.output)
    # Protokoll und Ereignis nennen gleich die Stelle in der Konfiguration.
    assert control.failure.summary.endswith("xoriancnc.hal:12: Pin 'nonsense' does not exist")
    assert ("error", control.failure.summary) in stage.reports
    assert [event["message"] for event in control.drain_events()] == [control.failure.summary]


def _will_say(stage: Stage, lines: list[str]) -> None:
    """Das gibt das nachgebildete LinuxCNC aus, bevor es am Start scheitert."""
    text = "\n".join(lines) + "\n"
    (stage.directory / fake_linuxcnc.OUTPUT_FILE).write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    ("recorded", "cause", "line"),
    [
        ("terminals without power", "Haben sie ihre eigenen 24 V?", "sserial.port-0.port_state"),
        ("no answer", "Unter 10.9.9.9 antwortet keine Karte.", "retrieve hardware address (MAC)"),
        ("another card", "Es antwortet eine 7I95.", "discovered 7I95"),
    ],
)
def test_a_card_that_does_not_start_says_why(
    stage: Stage, recorded: str, cause: str, line: str
) -> None:
    """Der Treiber zählt danach jeden Pin der Karte auf. Zu sehen war nur noch das (B-202)."""
    output = json.loads(_FAILED_STARTS.read_text(encoding="utf-8"))[recorded]
    control = stage.control("broken")
    _will_say(stage, output)
    control.start()

    with pytest.raises(SimulatorStartupError):
        control.wait_until_connected()

    assert control.failure is not None
    assert cause in control.failure.cause
    assert control.failure.cause.endswith("LinuxCNC hat sich beim Start beendet (Exit-Code 1).")
    shown = control.failure.output
    assert len(shown) <= 20
    assert any(line in text for text in shown)
    assert any(".hal:" in text for text in shown)
    assert not any("IO Pin" in text for text in shown)
    # Im Lauf selbst steht weiter alles.
    log = "\n".join(path.read_text("utf-8") for path in stage.runtime.rglob("linuxcnc.log"))
    assert ("IO Pin 000" in log) == (recorded != "no answer")


def test_the_line_that_broke_the_start_is_never_pushed_out(stage: Stage) -> None:
    control = stage.control("broken")
    broken = "xoriancnc.hal:12: Pin 'nonsense' does not exist"
    output = [broken, *(f"und noch etwas, Teil {number}" for number in range(40))]
    _will_say(stage, output)
    control.start()

    with pytest.raises(SimulatorStartupError):
        control.wait_until_connected()

    assert control.failure is not None
    assert (len(control.failure.output), control.failure.output[0]) == (20, broken)
    assert control.failure.output[-1] == "und noch etwas, Teil 39"
    assert control.failure.summary.endswith(broken)


def test_on_a_full_disk_the_cause_is_the_disk(
    stage: Stage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """LinuxCNC endete mit 255, und niemand kam darauf, dass nur Platz fehlte."""
    usage = shutil.disk_usage("/")
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: usage._replace(free=4096))
    control = stage.control("broken")
    control.start()
    with pytest.raises(SimulatorStartupError):
        control.wait_until_connected()
    assert control.failure is not None
    assert control.failure.cause.startswith("Die Festplatte ist voll. LinuxCNC hat sich beim Start")


def test_a_start_without_end_is_given_up(stage: Stage, monkeypatch: pytest.MonkeyPatch) -> None:
    """Wird es nicht bereit, endet das Warten nach der Frist, und LinuxCNC wird abgebrochen."""
    monkeypatch.setattr("core.machine.starter.ORDERLY_END_SECONDS", 0.2)
    control = stage.control("wait 30", timeout=0.5)
    control.start()

    with pytest.raises(SimulatorStartupError, match=r"nach 0.5 s nicht bereit"):
        control.wait_until_connected()

    started = time.monotonic()
    control.stop()
    assert time.monotonic() - started < 2.0
    assert any("wird abgebrochen" in text for _severity, text in stage.reports)


def test_a_heavy_machine_gets_the_time_it_needs_to_brake() -> None:
    """# SAFETY: Aus 3000 mm/min und mit 50 mm/s² bremst ein einzelner Bogen gut 4 s lang (B-94).
    Kürzere Fristen räumten LinuxCNC mitten im Bremsen weg, ohne Rampe, oder erklärten einen Stopp
    für gescheitert, der gerade wirkt."""
    braking = 50.0 / (0.225 * 50.0)
    switched_off = braking + process._SHUT_DOWN_LIMIT_SECONDS

    assert switched_off < starter_module.ORPHANED_END_SECONDS
    assert switched_off + 2.0 < starter_module.ORDERLY_END_SECONDS
    assert switched_off + 2.0 < starter_module.PREVIOUS_INSTANCE_SECONDS
    assert 2 * braking < commands._ANSWER_TIMEOUT_SECONDS


def test_missing_linuxcnc_is_a_readable_cause(tmp_path: Path, no_other_linuxcnc: None) -> None:
    """Ohne LinuxCNC läuft der Service trotzdem und sagt, was fehlt."""
    starter = StarterInAThread(tmp_path, tmp_path / "memory", executable="no-such-linuxcnc")
    control = Control(_ORDER, starter)
    control.start()

    with pytest.raises(SimulatorStartupError, match="nicht installiert"):
        control.wait_until_connected()


def test_reports_the_cause_given_by_the_machine_process(stage: Stage) -> None:
    """# SAFETY: Fällt milltask aus, weiß es der Service sofort und genau einmal (B-09)."""
    control = stage.connected("ready\nwait 0.3\nfail milltask hat sich beendet.\nexit 4")

    assert _until(lambda: control.state == "failed")

    assert control.failure is not None
    assert control.failure.cause == "milltask hat sich beendet."
    # Erst jetzt kann die Freigabekette etwas abgeschaltet haben.
    assert control.failure.during == "operation"
    assert [event["name"] for event in control.drain_events()] == ["control_failed"]
    assert control.drain_events() == []
    with pytest.raises(ControlUnavailableError):
        control.request("program.stop", {})


def test_the_reason_beats_the_exit_code_when_both_arrive_together(
    stage: Stage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Der Exit-Code sagt dem Bediener nichts. Die Meldung davor liegt schon bereit."""
    # Die Aufsicht kommt erst wieder dran, wenn LinuxCNC schon beendet ist.
    monkeypatch.setattr(Control, "_read_messages", lambda _control: time.sleep(0.4))
    control = stage.control("fail Pin fehlt.\nexit 3")
    control.start()

    with pytest.raises(SimulatorStartupError, match=r"Pin fehlt\."):
        control.wait_until_connected()


def test_notices_a_machine_process_that_dies_without_a_word(stage: Stage) -> None:
    """Das Ende der Verbindung genügt als Beweis."""
    control = stage.connected("ready\nwait 0.3\nexit 137")

    assert _until(lambda: control.state == "failed")
    assert control.failure is not None
    assert control.failure.cause == "Der Maschinenprozess hat sich beendet."


def test_a_silent_control_is_ended_and_never_returns(stage: Stage) -> None:
    """# SAFETY: Nach 0,5 s ohne Nachricht ist sie ausgefallen, auch wenn sie sich wieder meldet.

    Niemand wüsste, was in der Zwischenzeit lief, etwa ein Jog ohne Totmann.
    """
    control = stage.connected("ready\nhang\nserve")

    assert _until(lambda: control.state == "failed")
    assert control.failure is not None
    assert control.failure.cause == "Die Steuerung antwortet nicht."
    with pytest.raises(ControlUnavailableError):
        control.request("program.stop", {})

    # Der Maschinenprozess kommt zurück und findet die Verbindung geschlossen.
    fake_linuxcnc.wake(stage.directory)
    assert _until(lambda: "service gone" in stage.calls)
    assert control.state == "failed"
    assert [event["name"] for event in control.drain_events()] == ["control_failed"]


def test_a_stalled_service_is_not_a_silent_control(
    stage: Stage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Hält etwa eine Vorschau den Service auf, liegen die Nachrichten schon bereit.

    Ein falscher Ausfall bräche ein laufendes Programm ab.
    """
    control = stage.connected()
    read_messages = Control._read_messages
    stalls = iter([0.7, 0.7])

    def stalling(self: Control) -> bool:
        answered = read_messages(self)
        time.sleep(next(stalls, 0.0))
        return answered

    monkeypatch.setattr(Control, "_read_messages", stalling)
    time.sleep(2.0)

    assert control.state == "connected"
    assert control.drain_events() == []


def test_values_get_old_when_only_the_supervision_hangs(
    stage: Stage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Die Steuerung gilt dann weiter als bereit, und der Service verschickt ihren letzten
    Status wie einen neuen. Nur an dieser Zeit ist zu sehen, dass die Position nicht mehr stimmt."""
    control = stage.connected()
    before = control.measured_at
    assert before is not None
    assert _until(lambda: control.measured_at != before)

    go_on = threading.Event()
    read_messages = Control._read_messages

    def hanging(self: Control) -> bool:
        go_on.wait(5.0)
        return read_messages(self)

    monkeypatch.setattr(Control, "_read_messages", hanging)
    time.sleep(0.2)
    stuck = control.measured_at
    time.sleep(0.3)
    try:
        assert control.state == "connected"
        assert stuck is not None
        assert control.measured_at == stuck < time.monotonic() - 0.3
    finally:
        go_on.set()
    assert _until(lambda: control.measured_at != stuck)

    control.stop()
    assert control.measured_at is None


@pytest.mark.parametrize(("age", "expected"), [(16.0, 16.0), (-100.0, 0.0)])
def test_what_piled_up_is_as_old_as_it_was_measured(
    stage: Stage, monkeypatch: pytest.MonkeyPatch, age: float, expected: float
) -> None:
    """# SAFETY: Nach 20 s Stillstand galten 16 s alte Werte als frisch, weil sie eben erst ankamen.
    Eine Zeit aus der Zukunft gilt als jetzt."""
    control = stage.connected()
    go_on = threading.Event()
    monkeypatch.setattr(Control, "_read_messages", lambda _self: go_on.wait(5.0))
    time.sleep(0.1)
    try:
        control._handle({**fake_linuxcnc.status("idle"), "measured_at": time.monotonic() - age})

        assert control.measured_at is not None
        assert time.monotonic() - control.measured_at == pytest.approx(expected, abs=0.2)
    finally:
        go_on.set()


def test_too_many_open_files_never_hide_a_failure(stage: Stage) -> None:
    """# SAFETY: Tausend leere Verbindungen genügten, und der Service meldete ein totes LinuxCNC
    weiter als bereit."""
    control = stage.connected("ready\nwait 0.4\nfail milltask hat sich beendet.\nexit 4")
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (len(os.listdir("/proc/self/fd")) - 1, hard))
    try:
        assert _until(lambda: control.state == "failed", 2.0)
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))

    assert control.failure is not None
    assert control.failure.cause == "milltask hat sich beendet."


def test_an_unreadable_output_ends_no_running_program(stage: Stage) -> None:
    """Fällt der Datenträger aus, fehlen im Fehlerfall ein paar Zeilen, mehr nicht."""
    control = stage.connected()

    class Broken:
        """Eine Datei auf einem Datenträger, der nicht mehr antwortet."""

        def read(self) -> bytes:
            raise OSError("Input/output error")

        def close(self) -> None:
            pass

    control._output_file = Broken()  # type: ignore[assignment]
    time.sleep(0.4)

    assert control.state == "connected"


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
@pytest.mark.parametrize("places", [["_read_output"], ["_read_output", "_fail"]])
def test_no_error_of_the_supervision_leaves_the_control_ready(
    stage: Stage, monkeypatch: pytest.MonkeyPatch, places: list[str]
) -> None:
    """# SAFETY: Endet die Aufsicht, ganz gleich warum, gilt die Steuerung nicht mehr als bereit."""
    control = stage.connected()

    def broken(*_: object) -> None:
        raise RuntimeError("damit rechnet niemand")

    for place in places:
        monkeypatch.setattr(Control, place, broken)

    assert _until(lambda: control.state == "failed", 2.0)


def test_linuxcnc_cleans_up_itself_after_a_frozen_machine_process(
    stage: Stage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Wer gleich alles tötet, lässt den Echtzeitteil und eine Sperrdatei zurück."""
    monkeypatch.setattr("core.machine.starter.FROZEN_END_SECONDS", 0.2)
    control = stage.connected("ready\nhang")

    assert _until(lambda: control.state == "failed", 2.0)
    control.stop()

    assert control.failure is not None
    assert control.failure.output[-1] == "Shutting down and cleaning up LinuxCNC..."
    assert any("wird abgebrochen" in text for _severity, text in stage.reports)


def test_without_its_start_script_linuxcnc_is_ended_all_the_same(stage: Stage) -> None:
    """Das Startskript räumt sonst auf. Fehlt es, liefe LinuxCNC ohne Aufsicht weiter."""
    control = stage.connected()
    process, ini = stage.script, control.ini
    assert ini is not None
    assert stage.machine_process in processes_of(ini, process.pid)

    process.kill()

    assert _until(lambda: control.state == "failed")
    assert control.failure is not None
    assert control.failure.cause == "Das Startskript von LinuxCNC hat sich beendet."
    control.stop()
    assert processes_of(ini, process.pid) == []


def test_ended_processes_that_nobody_collects_do_not_count(tmp_path: Path) -> None:
    """In einem Container bleiben Zombies stehen. Auf sie zu warten kostete jedes Mal Sekunden."""
    ini = str(tmp_path / "xoriancnc.ini")
    command = [sys.executable, "-c", "import time; time.sleep(30)", ini]
    process = subprocess.Popen(command, start_new_session=True)
    try:
        assert _until(lambda: processes_of(ini, process.pid) == [process.pid])
        process.send_signal(signal.SIGKILL)
        # Niemand ruft wait(): Der Prozess ist jetzt ein Zombie.
        assert _until(lambda: processes_of(ini, process.pid) == [])
        assert Path(f"/proc/{process.pid}").exists()
    finally:
        process.kill()
        process.wait()


def test_the_real_reason_survives_a_long_stall_of_the_service(
    stage: Stage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ein Kommando an ein totes LinuxCNC hält alles 5 s auf. Bis dahin ist auch das Skript weg."""
    control = stage.connected("ready\nwait 0.3\nfail milltask hat sich beendet.\nexit 4")
    check_stop = Control._check_stop
    stalls = iter([1.0])

    def stalling(self: Control) -> None:
        time.sleep(next(stalls, 0.0))
        check_stop(self)

    monkeypatch.setattr(Control, "_check_stop", stalling)

    assert _until(lambda: control.state == "failed", 3.0)
    assert control.failure is not None
    assert control.failure.cause == "milltask hat sich beendet."


def test_stop_during_the_start_leaves_nothing_behind(stage: Stage) -> None:
    """Der Service kann jederzeit enden, auch während LinuxCNC noch lädt."""
    control = stage.control("wait 0.3\nready\nserve")
    control.start()
    assert _until(lambda: stage.calls != [])

    started = time.monotonic()
    control.stop()

    assert time.monotonic() - started < 3.0
    assert control.failure is None
    with pytest.raises(SimulatorStartupError, match="abgebrochen"):
        control.wait_until_connected()


def test_never_starts_beside_a_foreign_linuxcnc(
    stage: Stage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Das Startskript beendet jedes laufende LinuxCNC. Ein fremdes fährt vielleicht."""
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    milltask = foreign / "milltask"
    milltask.write_text("#!/bin/sh\nwhile :; do sleep 0.05; done\n", encoding="utf-8")
    milltask.chmod(0o755)
    process = subprocess.Popen([str(milltask), "-ini", str(foreign / "machine.ini")])
    assert _until(lambda: process.pid in running_instances())
    # Nur der eigene Stellvertreter zählt, nicht ein LinuxCNC, das hier zufällig läuft.
    monkeypatch.setattr(
        "core.machine.starter.running_instances",
        lambda: {pid: ini for pid, ini in running_instances().items() if pid == process.pid},
    )
    try:
        control = stage.control()
        control.start()
        with pytest.raises(SimulatorStartupError, match="schon ein anderes LinuxCNC"):
            control.wait_until_connected()
        assert stage.calls == []
    finally:
        process.kill()
        process.wait()


def test_a_halrun_that_has_ended_is_not_open(tmp_path: Path) -> None:
    """In einem Container holt einen beendeten Prozess vielleicht nie jemand ab (B-227)."""
    halrun = tmp_path / "halrun"
    halrun.write_text("#!/bin/sh\n", encoding="utf-8")
    halrun.chmod(0o755)
    with subprocess.Popen([str(halrun)]) as process:
        # Warte auf sein Ende, ohne ihn abzuholen. Leer ist seine Zeile auch beim Start kurz.
        os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT)
        assert Path(f"/proc/{process.pid}/cmdline").read_bytes() == b""
        assert Path(f"/proc/{process.pid}/comm").read_text(encoding="utf-8") == "halrun\n"
        assert not hal_is_open()


def test_never_starts_beside_an_open_halrun(
    stage: Stage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Beide teilen sich Echtzeitteil und Karte. Beim Aufräumen nach dem gescheiterten
    Start verlöre das fremde seine Achsen mitten in der Fahrt."""
    halrun = tmp_path / "halrun"
    halrun.write_text("#!/bin/sh\nwhile :; do sleep 0.05; done\n", encoding="utf-8")
    halrun.chmod(0o755)
    monkeypatch.setattr("core.machine.starter.hal_is_open", hal_is_open)
    with subprocess.Popen([str(halrun), "-U"]) as tidying:  # So räumt der Service selbst auf.
        is_counted = _until(hal_is_open, 0.3)
        tidying.kill()
    assert not is_counted
    with subprocess.Popen([str(halrun)]) as process:
        try:
            assert _until(hal_is_open)
            control = stage.control()
            control.start()
            with pytest.raises(SimulatorStartupError, match="noch „halrun“ offen"):
                control.wait_until_connected()
            assert stage.calls == []
        finally:
            process.kill()
    assert not hal_is_open()


def test_only_the_service_user_can_reach_the_socket(
    stage: Stage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bis zur Verbindung liegt der Socket in einem privaten Ordner, danach nirgends mehr."""
    modes: set[int] = set()
    # Nur die Ordner dieses Tests zählen. Kurz muss der Pfad sein, sonst passt er in keinen Socket.
    with tempfile.TemporaryDirectory(prefix="t-") as private:
        monkeypatch.setattr(tempfile, "tempdir", private)
        control = stage.control("wait 0.2\nready\nserve")

        control.start()
        while control.state == "starting":
            for folder in Path(private).iterdir():
                with suppress(FileNotFoundError):
                    modes.add(stat.S_IMODE(folder.stat().st_mode))
            time.sleep(0.002)

        assert modes == {0o700}
        # Schon mit der Verbindung ist er weg. So bleibt auch nach kill -9 nichts davon liegen.
        assert list(Path(private).iterdir()) == []


def test_every_start_gets_its_own_directory(tmp_path: Path) -> None:
    """Der Name der INI wiederholt sich nie, auch nicht in derselben Sekunde."""
    created = [create_run_directory(tmp_path) for _ in range(3)]

    assert len(set(created)) == 3
    assert all(directory.parent == tmp_path / "run" for directory in created)


def test_only_old_runs_are_removed_and_the_newest_stay(tmp_path: Path) -> None:
    """Nach 30 Tagen verschwinden Laufordner, die letzten fünf und Fremdes bleiben."""
    runs = tmp_path / "run"
    for name in [f"202401{day:02d}-120000" for day in range(1, 9)] + ["notizen"]:
        (runs / name).mkdir(parents=True)

    newest = create_run_directory(tmp_path)

    remaining = sorted(entry.name for entry in runs.iterdir())
    assert remaining == [f"202401{day:02d}-120000" for day in range(4, 9)] + [
        newest.name,
        "notizen",
    ]


def _until(condition: Callable[[], bool], seconds: float = 3.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.005)
    return False
