"""Unit-Tests für die service-eigene LinuxCNC-Kommandoabbildung."""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from config.profile import load_profile
from core.errors import SimulatorRuntimeError
from core.machine.control import NO_RELEASE, Control, ControlUnavailableError
from core.simulator import SimulatorRuntime
from core.tool_table import ToolTableStore


class RecordingCommand:
    """Erfasst die auf dem LinuxCNC-NML-Kanal angeforderten Methoden."""

    def __init__(self, wait_result: object = 0) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.wait_result = wait_result

    def state(self, value: object) -> None:
        self.calls.append(("state", value))

    def abort(self) -> None:
        self.calls.append(("abort",))

    def teleop_enable(self, value: object) -> None:
        self.calls.append(("teleop_enable", value))

    def home(self, value: object) -> None:
        self.calls.append(("home", value))

    def jog(self, *args: object) -> None:
        self.calls.append(("jog", *args))

    def mode(self, value: object) -> None:
        self.calls.append(("mode", value))

    def wait_complete(self, timeout: object) -> object:
        self.calls.append(("wait_complete", timeout))
        return self.wait_result

    def mdi(self, line: object) -> None:
        self.calls.append(("mdi", line))

    def program_open(self, path: object) -> None:
        self.calls.append(("program_open", path))

    def auto(self, *args: object) -> None:
        self.calls.append(("auto", *args))

    def feedrate(self, value: object) -> None:
        self.calls.append(("feedrate", value))

    def rapidrate(self, value: object) -> None:
        self.calls.append(("rapidrate", value))

    def spindleoverride(self, value: object, spindle: object) -> None:
        self.calls.append(("spindleoverride", value, spindle))


class _ConnectedControl:
    """Eine bereite Steuerung, die nur mitzählt."""

    def __init__(self) -> None:
        self.state = "connected"
        self.failure = None
        self.release = dict(NO_RELEASE)
        self.requests: list[str] = []

    def enable(self) -> None:
        self.requests.append("enable")

    def disable(self) -> None:
        self.requests.append("disable")

    def stop(self) -> None:
        self.requests.append("stop")


def test_only_the_machine_process_switches_on_and_off(repository_root: Path) -> None:
    """# SAFETY: Auf getrennten Wegen könnte ein laufendes Einschalten das Ausschalten überholen."""
    command = RecordingCommand()
    runtime = _runtime(repository_root, command)

    runtime.enable()
    runtime.disable()

    assert command.calls == []
    assert runtime._control.requests == ["enable", "disable"]  # type: ignore[union-attr]


def test_a_command_that_linuxcnc_never_took_is_not_accepted(
    repository_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Hängt milltask, kehrt der Aufruf nach 5 s ohne Fehler zurück. „Angenommen" wäre
    dann eine Lüge, gerade bei Stopp."""
    monkeypatch.setattr("core.simulator._COMMAND_LOST_AFTER_SECONDS", 0.05)
    command = RecordingCommand()
    command.abort = lambda: time.sleep(0.1)  # type: ignore[method-assign]
    runtime = _runtime(repository_root, command)

    with pytest.raises(ControlUnavailableError, match="nicht angenommen"):
        runtime.program_stop()


def test_a_slow_halcmd_is_asked_to_end_and_never_killed(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: SIGKILL träfe es vielleicht mit der Sperre des ganzen HAL in der Hand."""
    halcmd = tmp_path / "halcmd"
    halcmd.write_text(
        f"#!/bin/sh\ntrap 'echo released > {tmp_path}/done; exit 0' TERM\nsleep 2 & wait $!\n",
        encoding="utf-8",
    )
    halcmd.chmod(0o755)
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime = SimulatorRuntime(profile, halcmd_executable=str(halcmd))

    with pytest.raises(SimulatorRuntimeError, match="antwortet nicht"):
        runtime._read_hal_bit("motion.enable")

    for _ in range(100):
        if (tmp_path / "done").exists():
            break
        time.sleep(0.01)
    assert (tmp_path / "done").read_text(encoding="utf-8") == "released\n"


def test_after_the_end_the_status_of_linuxcnc_no_longer_counts(repository_root: Path) -> None:
    """# SAFETY: Der gemeinsame Speicher bleibt lesbar und zeigt den letzten Stand (B-09)."""
    command = RecordingCommand()
    runtime = _runtime(repository_root, command)
    runtime._stat.task_state = 2  # type: ignore[union-attr]

    runtime.stop()

    assert runtime.snapshot()["machine_state"] == "off"
    for action in (runtime.program_stop, runtime.read_state):
        with pytest.raises(ControlUnavailableError):
            action()
    assert command.calls == []


def test_ending_during_the_start_neither_hangs_nor_starts(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kommt SIGTERM in den ersten Millisekunden, blieb der Service bis zum SIGKILL hängen."""
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path, executable="/bin/false")
    monkeypatch.setattr("core.simulator._load_linuxcnc_interface", SimpleNamespace)

    def stopped_meanwhile(*arguments: object, **options: object) -> Control:
        runtime._stopped = True
        return Control(*arguments, **options)  # type: ignore[arg-type]

    monkeypatch.setattr("core.simulator.Control", stopped_meanwhile)
    failures: list[Exception] = []

    def start() -> None:
        try:
            runtime.start()
        except SimulatorRuntimeError as error:
            failures.append(error)

    thread = threading.Thread(target=start, daemon=True)
    thread.start()
    thread.join(3.0)

    assert not thread.is_alive()
    assert "abgebrochen" in str(failures[0])


@pytest.mark.parametrize("state", ["starting", "failed"])
def test_a_failed_control_never_gets_a_command_nor_counts_as_status(
    repository_root: Path, state: str
) -> None:
    """# SAFETY: Ein Kommando an ein totes LinuxCNC hinge 5 s, sein Status wäre alt (B-09)."""
    command = RecordingCommand()
    runtime = _runtime(repository_root, command)
    runtime._control.state = state  # type: ignore[union-attr]

    for action in (runtime.program_stop, runtime.disable, runtime.enable, runtime.read_state):
        with pytest.raises(ControlUnavailableError):
            action()
    with pytest.raises(ControlUnavailableError):
        runtime.jog_stop("x")
    with pytest.raises(ControlUnavailableError):
        runtime.preview_context()

    assert command.calls == []
    assert runtime.pending_tool_change_number() is None
    snapshot = runtime.snapshot()
    assert snapshot["machine_state"] == "off"
    assert snapshot["link"]["linuxcnc"] == state  # type: ignore[index]
    assert snapshot["release"]["granted"] is False  # type: ignore[index]


def test_the_machine_stops_before_the_telemetry_ends(repository_root: Path) -> None:
    """# SAFETY: Ein träger Umrichter am Modbus darf das Abschalten nicht verzögern."""
    runtime = _runtime(repository_root, RecordingCommand())
    order: list[str] = []
    runtime._control.stop = lambda: order.append("machine")  # type: ignore[union-attr,method-assign]
    runtime._telemetry_poller = SimpleNamespace(  # type: ignore[assignment]
        stop=lambda: order.append("telemetry")
    )

    runtime.stop()

    assert order == ["machine", "telemetry"]


def test_a_failure_in_the_middle_of_a_status_query_shows_placeholders(
    repository_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Die Steuerung endet in einem anderen Thread, der Status-Strom läuft trotzdem weiter."""
    runtime = _runtime(repository_root, RecordingCommand())

    def gone(_runtime: SimulatorRuntime) -> None:
        raise ControlUnavailableError("Die Steuerung ist nicht bereit.")

    monkeypatch.setattr(SimulatorRuntime, "_live_status", gone)

    assert runtime.snapshot()["machine_state"] == "off"


def test_maps_homing_and_jog_to_linuxcnc(repository_root: Path) -> None:
    """Die Adaptergrenze setzt HOME_SEQUENCE und kartesisches Jog korrekt um."""
    command = RecordingCommand()
    runtime = _runtime(repository_root, command)

    runtime.home_axis("x")
    runtime.home_all(("z", "x", "y"))
    runtime.jog_start("x", "minus", 600.0)
    runtime.jog_increment("y", "plus", 10.0, 300.0)
    runtime.jog_increment("y", "minus", 10.0, 300.0)
    runtime.jog_stop("z")

    assert command.calls == [
        ("mode", 5),
        ("wait_complete", 0.5),
        ("teleop_enable", 0),
        ("home", 0),
        ("mode", 5),
        ("wait_complete", 0.5),
        ("teleop_enable", 0),
        ("home", -1),
        ("mode", 5),
        ("wait_complete", 0.5),
        ("teleop_enable", 1),
        ("jog", 10, False, 0, -10.0),
        ("mode", 5),
        ("wait_complete", 0.5),
        ("teleop_enable", 1),
        ("jog", 11, False, 1, 5.0, 10.0),
        ("mode", 5),
        ("wait_complete", 0.5),
        ("teleop_enable", 1),
        # Die Richtung steckt allein im Vorzeichen der Geschwindigkeit (B-66).
        ("jog", 11, False, 1, -5.0, 10.0),
        ("jog", 12, False, 2),
    ]


def test_maps_mdi_wcs_and_overrides_to_linuxcnc(repository_root: Path) -> None:
    """MDI wartet auf den Moduswechsel; WCS und Overrides bleiben Service-eigene Aufrufe."""
    command = RecordingCommand()
    runtime = _runtime(repository_root, command, g5x_index=2)

    runtime.mdi_execute("G0 X10")
    runtime.set_active_wcs("g54")
    runtime.zero_wcs_axis("x")
    runtime.apply_probe_wcs("g54", {"x": 46.0})
    runtime.set_override("feed", 90.0)
    runtime.set_override("rapid", 80.0)
    runtime.set_override("spindle", 110.0)

    assert command.calls == [
        ("mode", 4),
        ("wait_complete", 0.5),
        ("mdi", "G0 X10"),
        ("mode", 4),
        ("wait_complete", 0.5),
        ("mdi", "G54"),
        ("mode", 4),
        ("wait_complete", 0.5),
        ("mdi", "G10 L20 P2 X0"),
        ("mode", 4),
        ("wait_complete", 0.5),
        ("mdi", "G10 L2 P1 X46"),
        ("feedrate", 0.9),
        ("rapidrate", 0.8),
        ("spindleoverride", 1.1, 0),
    ]


def test_maps_program_lifecycle_to_linuxcnc(repository_root: Path, tmp_path: Path) -> None:
    """Programmlauf nutzt LinuxCNCs program_open, AUTO_* und den sicheren Abort-Pfad."""
    command = RecordingCommand()
    runtime = _runtime(repository_root, command)

    runtime.program_load("nut.ngc", tmp_path / "nut.ngc", total_lines=8)
    runtime.program_set_single_block(True)
    runtime.program_start(single_block=True, dry_run=False, z_lift_mm=10.0)
    runtime.program_pause()
    runtime.program_resume(single_block=False)
    runtime.program_stop()

    assert command.calls == [
        ("program_open", str(tmp_path / "nut.ngc")),
        ("mode", 6),
        ("wait_complete", 0.5),
        ("auto", 21),
        ("auto", 22),
        ("auto", 23),
        ("abort",),
    ]


def test_dry_run_lifts_z_and_sends_m5_before_auto(repository_root: Path, tmp_path: Path) -> None:
    """Spindel aus und Z angehoben, bevor AUTO beginnt.

    Der Wortlaut der Zeilen ist absichtlich nicht festgeschrieben: Die heutige
    Zeile lehnt LinuxCNC ab (B-01). Der Probelauf ist deshalb gesperrt.
    """
    command = RecordingCommand()
    runtime = _runtime(repository_root, command)

    runtime.program_load("nut.ngc", tmp_path / "nut.ngc", total_lines=8)
    runtime.program_start(single_block=False, dry_run=True, z_lift_mm=10.0)

    names = [call[0] for call in command.calls]
    lines = " ".join(str(call[1]) for call in command.calls if call[0] == "mdi")
    assert "M5" in lines
    assert "Z10" in lines
    assert names.index("auto") > max(index for index, name in enumerate(names) if name == "mdi")


@pytest.mark.parametrize(("direction", "expected_mm"), [("plus", -2.0), ("minus", 2.0)])
def test_retract_moves_away_from_the_contact(
    repository_root: Path, direction: str, expected_mm: float
) -> None:
    """# SAFETY: Abheben führt nie weiter in das Werkstück hinein."""
    command = RecordingCommand()
    runtime = _runtime(repository_root, command)

    runtime.probe_retract("x", direction, 2.0)  # type: ignore[arg-type]

    lines = [str(call[1]) for call in command.calls if call[0] == "mdi"]
    distances = [float(value) for value in re.findall(r"X(-?[\d.]+)", " ".join(lines))]
    assert distances == [expected_mm]


def test_exposes_current_preview_context_without_duplicate_offsets(
    repository_root: Path, tmp_path: Path
) -> None:
    """Die Vorschau bekommt WCS/Dateien aus LinuxCNC, aber keine doppelt addierten Offsets."""
    tool_store = ToolTableStore(tmp_path / "tools")
    table = tool_store.replace(
        [
            {
                "tool": 1,
                "pocket": 1,
                "type": "end_mill",
                "length_mm": 0.0,
                "diameter_mm": 6.0,
                "comment": "Testwerkzeug",
            }
        ]
    )
    runtime = _runtime(
        repository_root, RecordingCommand(), g5x_index=2, tool_table_store=tool_store
    )
    runtime._stat = SimpleNamespace(  # type: ignore[assignment]
        g5x_index=2,
        poll=lambda: None,
    )
    runtime._runtime_directory = tmp_path / "runtime"

    context = runtime.preview_context()

    assert context.active_wcs == "g55"
    assert context.parameter_file == tmp_path / "runtime" / "xoriancnc.var"
    assert context.wcs_offset_mm == (0.0, 0.0, 0.0)
    assert context.tool_length_offset_mm == (0.0, 0.0, 0.0)
    assert context.tool_table == table.as_preview_tool_table()


def _runtime(
    repository_root: Path,
    command: RecordingCommand,
    g5x_index: int = 1,
    tool_table_store: ToolTableStore | None = None,
) -> SimulatorRuntime:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime = SimulatorRuntime(profile, tool_table_store=tool_table_store)
    runtime._interface = SimpleNamespace(  # type: ignore[assignment]
        STATE_ESTOP_RESET=1,
        STATE_ON=2,
        STATE_OFF=3,
        MODE_MDI=4,
        MODE_MANUAL=5,
        MODE_AUTO=6,
        JOG_CONTINUOUS=10,
        JOG_INCREMENT=11,
        JOG_STOP=12,
        AUTO_STEP=21,
        AUTO_PAUSE=22,
        AUTO_RESUME=23,
        AUTO_RUN=24,
        RCS_ERROR=99,
    )
    runtime._command = command
    runtime._control = _ConnectedControl()  # type: ignore[assignment]
    runtime._stat = SimpleNamespace(g5x_index=g5x_index, poll=lambda: None)
    return runtime
