"""Der Lauf der Steuerung aus Sicht des Service: Status, Kommandos, Anfang und Ende."""

from __future__ import annotations

import copy
import threading
import time
from collections.abc import Mapping
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace

import pytest

from config.profile import load_profile
from core.errors import SimulatorRuntimeError
from core.machine.control import Answer, Control, ControlUnavailableError
from core.simulator import SimulatorRuntime
from core.tool_data import AbortedChange, ToolData, ToolsInUse
from core.tool_table import ToolTableStore
from tests.machine_bench import Bench


class ReadyControl:
    """Eine bereite Steuerung mit einem echten Status aus dem Maschinenprozess."""

    def __init__(self) -> None:
        bench = Bench().ready().homed()
        assert bench.request("wcs.set_active", wcs="g55")["status"] == "accepted"
        bench.machine.axes[0].position = 42.0
        bench.run_for(0.1)
        self.state = "connected"
        self.failure = None
        self.last = copy.deepcopy(bench.status)
        self.tools: ToolsInUse | None = None
        self.requests: list[tuple[str, Mapping[str, object]]] = []
        self.order: list[str] = []
        self.arrived_at = time.monotonic()

    @property
    def measured_at(self) -> float | None:
        return self.arrived_at if self.state == "connected" else None

    @property
    def status(self) -> Mapping[str, object] | None:
        return self.last if self.state == "connected" else None

    @property
    def last_status(self) -> Mapping[str, object]:
        return self.last

    def request(
        self, name: str, params: Mapping[str, object], sent_at: float | None = None
    ) -> Future[Answer]:
        del sent_at
        if self.state != "connected":
            raise ControlUnavailableError("Die Steuerung ist nicht bereit.")
        self.requests.append((name, params))
        return Future()

    def stop(self) -> None:
        self.state = "failed"
        self.order.append("machine")


@pytest.fixture
def control() -> ReadyControl:
    return ReadyControl()


@pytest.fixture
def runtime(repository_root: Path, tmp_path: Path, control: ReadyControl) -> SimulatorRuntime:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    store = ToolTableStore(tmp_path / "tools")
    store.replace(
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
    runtime = SimulatorRuntime(
        profile, runtime_directory=tmp_path / "runtime", tool_table_store=store
    )
    runtime._control = control  # type: ignore[assignment]
    return runtime


def test_the_service_never_talks_to_linuxcnc_itself() -> None:
    """# SAFETY: Zwei Sender überholen sich, und nur einer trägt Totmann und Lebenszeichen.

    Auch die Vorschau berührt das laufende LinuxCNC nicht (ADR-0026).
    """
    source = Path(__file__).resolve().parents[1] / "src"
    users = {
        str(path.relative_to(source))
        for path in source.rglob("*.py")
        if any(
            line.startswith(("import linuxcnc", "from linuxcnc")) or '("linuxcnc")' in line
            for line in map(str.strip, path.read_text(encoding="utf-8").splitlines())
        )
    }
    assert users == {"core/machine/__main__.py", "core/simulator.py"}
    simulator = (source / "core" / "simulator.py").read_text(encoding="utf-8")
    # Der Laufzeitadapter fragt nur, ob es das Modul und das Programm überhaupt gibt.
    assert simulator.count('("linuxcnc")') == simulator.count('find_spec("linuxcnc")') + 1
    waiting = [
        path
        for path in source.rglob("*.py")
        if ".wait_complete(" in path.read_text(encoding="utf-8")
    ]
    assert waiting == []


def test_the_status_comes_from_the_machine_process(
    runtime: SimulatorRuntime, control: ReadyControl
) -> None:
    snapshot = runtime.snapshot()

    assert snapshot["activity"] == "idle"
    assert snapshot["active_wcs"] == "g55"
    assert snapshot["position"]["machine"]["x"] == 42.0  # type: ignore[index]
    assert snapshot["link"]["linuxcnc"] == "connected"  # type: ignore[index]
    assert snapshot["release"]["granted"] is True  # type: ignore[index]
    assert runtime.position()["x"] == 42.0
    assert runtime.read_state().activity == "idle"
    assert runtime.read_state().all_homed
    assert runtime.tool_change is None


@pytest.mark.parametrize(
    ("aborted", "program", "doubtful"),
    [
        (None, "aborted", []),
        ({"wanted": [5], "in_spindle": 1}, "aborted", [5]),
        ({"wanted": [3, 0], "in_spindle": 1}, "failed", [3, 0]),
        # So sieht es auch nach jedem gelungenen Wechsel einen Augenblick lang aus.
        ({"wanted": [5], "in_spindle": 1}, "active", []),
    ],
)
def test_an_aborted_change_leaves_a_doubt_about_the_tool(
    runtime: SimulatorRuntime,
    control: ReadyControl,
    aborted: Mapping[str, object] | None,
    program: str,
    doubtful: list[int],
) -> None:
    """# SAFETY: Auf dem Bildschirm stand „kein Werkzeug“, und T5 steckte schon in der Spindel."""
    machine = control.last["machine"]
    machine["aborted_change"] = aborted
    machine["program"]["state"] = program

    assert runtime.snapshot()["tool"]["doubtful_numbers"] == doubtful  # type: ignore[index]


def test_an_unreadable_doubt_takes_the_tool_along(
    runtime: SimulatorRuntime, control: ReadyControl
) -> None:
    """# SAFETY: „T1“ ohne den Zweifel daneben wäre eine Behauptung, die niemand geprüft hat."""
    del control.last["machine"]["aborted_change"]

    assert "tool" not in runtime.snapshot()


@pytest.mark.parametrize("state", ["starting", "failed"])
def test_without_a_control_nothing_old_is_shown(
    runtime: SimulatorRuntime, control: ReadyControl, state: str
) -> None:
    """# SAFETY: Der letzte Status eines Ausfalls sähe aus wie eine stehende Maschine (B-09)."""
    control.state = state

    snapshot = runtime.snapshot()

    assert snapshot["activity"] == state
    assert snapshot["machine_state"] == "off"
    assert snapshot["homed"] == {"x": False, "y": False, "z": False}
    assert snapshot["tool"]["number"] == 0  # type: ignore[index]
    assert snapshot["link"]["linuxcnc"] == state  # type: ignore[index]
    assert (snapshot["link"]["linuxcnc_failure"] is not None) == (state == "failed")  # type: ignore[index]
    assert snapshot["release"]["granted"] is False  # type: ignore[index]
    assert runtime.read_state().activity == state
    assert runtime.tool_change is None
    assert runtime.machine is None
    assert runtime.basis().state.activity == state
    for call in (runtime.position, lambda: runtime.request("x", {})):
        with pytest.raises(ControlUnavailableError):
            call()


def test_a_runtime_that_was_never_started_counts_as_starting(repository_root: Path) -> None:
    runtime = SimulatorRuntime(load_profile(repository_root / "profiles" / "sim.toml"))

    assert runtime.snapshot()["activity"] == "starting"
    with pytest.raises(ControlUnavailableError):
        runtime.request("program.stop", {})


def test_the_machine_stops_before_the_telemetry_ends(
    runtime: SimulatorRuntime, control: ReadyControl
) -> None:
    """# SAFETY: Ein träger Umrichter am Modbus darf das Abschalten nicht verzögern."""
    runtime._telemetry_poller = SimpleNamespace(  # type: ignore[assignment]
        stop=lambda: control.order.append("telemetry")
    )

    runtime.stop()

    assert control.order == ["machine", "telemetry"]


def test_a_slow_halcmd_is_asked_to_end_and_never_killed(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: SIGKILL träfe es vielleicht mit der Sperre des ganzen HAL in der Hand."""
    halcmd, released = tmp_path / "halcmd", tmp_path / "released"
    halcmd.write_text(
        f"#!/bin/sh\ntrap 'touch {released}; exit 0' TERM\nsleep 2 & wait $!\n", encoding="utf-8"
    )
    halcmd.chmod(0o755)
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime = SimulatorRuntime(profile, halcmd_executable=str(halcmd))

    with pytest.raises(SimulatorRuntimeError, match="antwortet nicht"):
        runtime._read_hal_bit("motion.enable")

    deadline = time.monotonic() + 5.0
    while not released.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert released.exists()


def test_ending_during_the_start_neither_hangs_nor_starts(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kommt SIGTERM in den ersten Millisekunden, blieb der Service bis zum SIGKILL hängen."""
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path, executable="/bin/false")
    monkeypatch.setattr("core.simulator._require_linuxcnc_module", lambda: None)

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


def test_the_tool_table_is_written_where_linuxcnc_reads_it(
    runtime: SimulatorRuntime, tmp_path: Path
) -> None:
    previous = runtime.write_tool_file(b"T7 P3 Z81.5 D4\n")

    generated = runtime.generated_configuration
    assert generated is not None
    assert generated.tool_table_path.read_bytes() == b"T7 P3 Z81.5 D4\n"
    assert b"T1 " in previous
    assert runtime.write_tool_file(previous) == b"T7 P3 Z81.5 D4\n"


def test_the_basis_of_a_start_check_comes_from_one_status(
    runtime: SimulatorRuntime, control: ReadyControl
) -> None:
    """# SAFETY: Lage, Nullpunkt und Zähler aus zwei Lagen gemischt ließen einen Start durch."""
    machine = control.last["machine"]
    machine["revision"] = 7  # type: ignore[index]
    machine["aborted_change"] = {"wanted": [3], "in_spindle": 1}  # type: ignore[index]
    machine["run_interrupted"] = True  # type: ignore[index]
    reads: list[None] = []

    class Counted(type(control)):  # type: ignore[misc]
        @property
        def status(self) -> Mapping[str, object] | None:
            reads.append(None)
            return super().status

    control.__class__ = Counted

    basis = runtime.basis()

    assert len(reads) == 1
    assert (basis.state.activity, basis.revision) == ("idle", 7)
    assert basis.aborted_change == AbortedChange(wanted=(3,), in_spindle=1)
    assert basis.run_interrupted
    assert (basis.start.offsets.wcs, basis.origin.wcs) == ("g55", "g55")
    assert basis.start.position_mm[0] == 42.0
    assert basis.overrides["feed"] == 100.0
    assert list(basis.tools) == [1]


def test_the_zero_points_that_count_are_known_after_the_end(
    runtime: SimulatorRuntime, control: ReadyControl
) -> None:
    """# SAFETY: LinuxCNC schreibt beim Beenden noch einmal seine eigenen. Auf die Platte kommen die
    aus der letzten Meldung."""
    control.last["machine"]["finished_command"] = "c7"  # type: ignore[index]
    offsets, finished = before = runtime._parameters._in_force()
    assert offsets is not None and (offsets.wcs, finished) == ("g55", "c7")

    control.state = "failed"

    assert runtime.machine is None
    assert runtime._parameters._in_force() == before


def test_a_program_begins_where_the_axes_were_sent(
    runtime: SimulatorRuntime, control: ReadyControl
) -> None:
    """# SAFETY: Die gemessene Lage liegt an jeder wirklichen Achse daneben. Mit ihr sperrte die
    Prüfung fast jeden Start nach der Referenzfahrt."""
    machine = control.last["machine"]
    machine["position"]["machine"] = {"x": -0.004, "y": 0.0, "z": 0.003}  # type: ignore[index]
    machine["commanded_position"] = {"x": 0.0, "y": 0.0, "z": 0.0}  # type: ignore[index]

    assert runtime.basis().start.position_mm == (0.0, 0.0, 0.0)


def test_the_basis_reads_files_only_after_the_status(
    runtime: SimulatorRuntime, control: ReadyControl, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Umgekehrt gehörte der alte Nullpunkt zum neuen Zähler. Der Start ginge durch."""
    order: list[str] = []
    parameters = runtime._parameters
    status = runtime._status

    def read_status() -> Mapping[str, object] | None:
        order.append("status")
        return status()

    def read_parameters() -> bytes:
        order.append("parameters")
        return b"5221 1.0\n"

    monkeypatch.setattr(runtime, "_status", read_status)
    monkeypatch.setattr(parameters, "read", read_parameters)

    assert runtime.basis().parameters == b"5221 1.0\n"
    assert order == ["status", "parameters"]


def test_the_basis_holds_the_tools_linuxcnc_reports(
    runtime: SimulatorRuntime, control: ReadyControl
) -> None:
    """# SAFETY: Eine Datei auf der Platte sagt nicht, womit LinuxCNC rechnet."""
    runtime.write_tool_file(b"T9 P9 Z99 D9\n")
    assert list(runtime.basis().tools) == [1], "ohne Meldung gilt die gespeicherte Tabelle"

    longer = ToolData(7, 33.25, 4.0, 1.5)
    control.tools = ToolsInUse((longer, ToolData(12, -2.0, 0.0)), longer)
    basis = runtime.basis()

    assert basis.tools == {7: longer, 12: ToolData(12, -2.0, 0.0)}
    assert basis.start.spindle == longer


def test_run_copies_lie_where_linuxcnc_keeps_its_parameters(
    runtime: SimulatorRuntime, tmp_path: Path
) -> None:
    """Im Arbeitsspeicher: Eine stockende Platte hielte sonst die Maschine an."""
    copy = runtime.run_copies.create("part.ngc", b"M2\n", tmp_path / "part.ngc")

    assert copy.path.is_relative_to(runtime._parameters.path.parent)
    runtime.run_copies.remove(copy)
    assert not copy.path.exists()


# ---- Was sich nicht lesen lässt ------------------------------------------------------------------


def test_the_values_are_as_old_as_the_last_status(
    runtime: SimulatorRuntime, control: ReadyControl
) -> None:
    """# SAFETY: Verschickt werden sie ständig neu. Alt sind sie trotzdem."""
    control.arrived_at -= 5.0
    assert runtime.measured_at == control.arrived_at

    # Ohne Steuerung sind es Platzhalter. Dass die gelten, weiß der Service gerade jetzt.
    control.state = "failed"
    begin = time.monotonic()
    assert begin <= runtime.measured_at <= time.monotonic()


def test_every_switch_of_the_card_is_shown_where_it_is(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Ein Öffner, der verkehrt herum gelesen wird, sieht frei aus, wenn er auslöst."""
    profile = load_profile(repository_root / "service/tests/fixtures/mesa-7i95.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path)
    control = ReadyControl()
    runtime._control = control  # type: ignore[assignment]
    now = 1000.0
    monkeypatch.setattr("core.simulator.time.monotonic", lambda: now)
    active: set[str] = set()
    asked: set[str] = set()

    def read(pin: str) -> bool:
        asked.add(pin)
        # Der Generator schreibt noch in-not, der Treiber nennt ihn in_not (B-26, LP-9).
        return pin.replace("in-not", "in_not") in active

    monkeypatch.setattr(runtime, "_read_hal_bit", read)

    def tripped() -> set[str]:
        limits = runtime.snapshot()["io"]["limits"]  # type: ignore[index]
        return {f"{axis}.{name}" for axis in limits for name in limits[axis] if limits[axis][name]}

    # So steht es im Profil. Y und der Not-Aus sind Öffner.
    pins = {
        "x.min": "010.in",
        "x.max": "011.in",
        "y.min": "013.in_not",
        "y.max": "014.in_not",
        "z.min": "016.in",
        "z.max": "017.in",
    }
    assert tripped() == set()
    for switch, pin in pins.items():
        active = {f"hm2_7i95.0.gpio.{pin}"}
        now += 0.05
        assert switch not in tripped()  # So lange gilt, was zuletzt zu lesen war.
        now += 0.06
        assert tripped() == {switch}
    # Den Referenzschalter sieht der Maschinenprozess, und zwar so, wie LinuxCNC ihn sieht.
    assert not {pin for pin in asked if pin.split(".")[3] in {"012", "015", "018"}}
    active = set()
    now += 0.2
    control.last["machine"]["home_switches"]["z"] = True  # type: ignore[index]
    assert tripped() == {"z.home"}

    def outputs() -> tuple[object, object]:
        io = runtime.snapshot()["io"]
        return io["estop_feedback"], io["spindle_enable"]  # type: ignore[index]

    assert outputs() == (False, False)
    active = {"hm2_7i95.0.gpio.020.in_not", "hm2_7i95.0.gpio.021.out"}
    now += 0.2
    assert outputs() == (True, True)


def test_an_input_that_cannot_be_read_is_not_shown_as_inactive(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Endschalter „nicht betätigt" wäre gelogen, wenn niemand ihn lesen konnte."""
    profile = load_profile(repository_root / "service/tests/fixtures/mesa-7i95.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path)
    runtime._control = ReadyControl()  # type: ignore[assignment]
    now = 1000.0
    monkeypatch.setattr("core.simulator.time.monotonic", lambda: now)
    calls = []

    def read(pin: str) -> bool:
        calls.append(pin)
        if broken:
            raise SimulatorRuntimeError("halcmd getp antwortet nicht.")
        return True

    monkeypatch.setattr(runtime, "_read_hal_bit", read)

    broken = True
    status = runtime.snapshot()
    assert "io" not in status
    assert status["link"]["hostmot2"] == "error"  # type: ignore[index]
    assert {"position", "activity", "spindle", "release"} <= set(status)

    # Ein hängendes halcmd hält den Service jedes Mal auf. Er versucht es deshalb seltener.
    now += 0.5
    assert "io" not in runtime.snapshot()
    assert len(calls) == 1

    broken = False
    now += 0.6
    status = runtime.snapshot()
    assert status["io"]["estop_feedback"] is True  # type: ignore[index]
    assert status["link"]["hostmot2"] == "connected"  # type: ignore[index]
