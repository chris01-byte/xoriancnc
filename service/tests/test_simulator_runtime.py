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
from core.preview.job import ToolData
from core.simulator import SimulatorRuntime
from core.tool_table import ToolTableStore
from tests.machine_bench import Bench


class ReadyControl:
    """Eine bereite Steuerung mit einem echten Status aus dem Maschinenprozess."""

    def __init__(self) -> None:
        bench = Bench().ready().homed()
        bench.machine.g5x_index = 2
        bench.machine.axes[0].position = 42.0
        bench.run_for(0.1)
        self.state = "connected"
        self.failure = None
        self.last = copy.deepcopy(bench.status)
        self.requests: list[tuple[str, Mapping[str, object]]] = []
        self.order: list[str] = []

    @property
    def status(self) -> Mapping[str, object] | None:
        return self.last if self.state == "connected" else None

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
    store = ToolTableStore(tmp_path / "other")
    table = store.replace(
        [
            {
                "tool": 7,
                "pocket": 3,
                "type": "drill",
                "length_mm": 81.5,
                "diameter_mm": 4.0,
                "comment": "",
            }
        ]
    )

    runtime.write_tool_table(table)

    generated = runtime.generated_configuration
    assert generated is not None
    line = generated.tool_table_path.read_text(encoding="utf-8")
    assert "T7" in line and "P3" in line and "81.5" in line


def test_the_basis_of_a_start_check_comes_from_one_status(
    runtime: SimulatorRuntime, control: ReadyControl
) -> None:
    """# SAFETY: Lage, Nullpunkt und Zähler aus zwei Lagen gemischt ließen einen Start durch."""
    machine = control.last["machine"]
    machine["revision"] = 7  # type: ignore[index]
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
    assert (basis.start.wcs, basis.origin.wcs) == ("g55", "g55")
    assert basis.start.position_mm[0] == 42.0
    assert basis.overrides["feed"] == 100.0
    assert list(basis.tools) == [1]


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


def test_the_basis_holds_the_table_linuxcnc_has(runtime: SimulatorRuntime, tmp_path: Path) -> None:
    """Auf der Platte gilt eine neue Tabelle erst, nachdem LinuxCNC sie geladen hat."""
    tool = {"tool": 7, "pocket": 3, "type": "drill", "length_mm": 81.5, "diameter_mm": 4.0}
    runtime.write_tool_table(ToolTableStore(tmp_path / "other").replace([{**tool, "comment": ""}]))

    assert list(runtime.basis().tools) == [7]
    generated = runtime.generated_configuration
    assert generated is not None
    # So schreibt LinuxCNC sie nach „G10 L1 P7 Z33.25" zurück.
    generated.tool_table_path.write_bytes(
        b"T7   P3   X+1.500000 D+4.000000 Z+33.250000 ; Fr\xc3\xa4ser, T9 Z1\n"
        b"T12  P1   Z-2.000000 ; \xc3\n"
    )
    assert runtime.basis().tools == {
        7: ToolData(7, 33.25, 4.0, 1.5),
        12: ToolData(12, -2.0, 0.0),
    }


def test_run_copies_lie_where_linuxcnc_keeps_its_parameters(
    runtime: SimulatorRuntime, tmp_path: Path
) -> None:
    """Im Arbeitsspeicher: Eine stockende Platte hielte sonst die Maschine an."""
    copy = runtime.run_copies.create("part.ngc", b"M2\n", tmp_path / "part.ngc")

    assert copy.path.is_relative_to(runtime._parameters.path.parent)
    runtime.run_copies.keep_only(None)
    assert not copy.path.exists()
