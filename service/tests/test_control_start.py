"""Start und Ende der Steuerung am echten LinuxCNC, auch nach einem harten Absturz.

Aus den Prototypen P01 und P06.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core.configuration import BUFFER_FILE_NAME
from core.errors import SimulatorStartupError
from core.machine.offsets import Offsets
from core.simulator import linuxcnc_available
from tests.hal.rig import MACHINE_PROCESS, Rig, halcmd, kill_everything, leftovers
from tests.hal.workplace import Workplace, codes

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

_IPC_CREAT, _IPC_RMID = 0o1000, 0


def test_ten_starts_in_a_row_leave_nothing_behind(repository_root: Path, tmp_path: Path) -> None:
    """Früher gelang kein einziger (B-23, B-24)."""
    durations = []
    for _ in range(10):
        started = time.monotonic()
        with Rig(repository_root, tmp_path) as rig:
            durations.append(time.monotonic() - started)
            state = rig.runtime.read_state()
            assert state.activity == "estop"
            assert not any(state.homed.values())
        assert leftovers() == []

    # Der erste Start liest noch von der Platte, die übrigen zeigen den Normalfall.
    assert max(durations[1:]) < 5.0, durations


@pytest.mark.parametrize("attempt", range(3))
def test_starts_after_everything_was_killed(
    repository_root: Path, tmp_path: Path, attempt: int
) -> None:
    """# SAFETY: Nach einem Absturz gilt nie der alte Stand: Not-Aus, nicht referenziert (B-09)."""
    crashed = Rig(repository_root, tmp_path)
    crashed.runtime.start()
    crashed.make_ready()
    crashed.accept("mdi.execute", line=f"G53 G0 X{50 + 10 * attempt}")
    crashed.until("idle")
    assert crashed.runtime.position()["x"] > 49.0

    kill_everything(crashed)
    crashed.wait(lambda: crashed.runtime.control_state == "failed", "als Ausfall erkannt", 1.0)
    assert crashed.activity == "failed"

    with Rig(repository_root, tmp_path) as rig:
        state = rig.runtime.read_state()
        assert state.activity == "estop"
        assert not any(state.homed.values())
        assert rig.runtime.position()["x"] == 0.0
        rig.make_ready()
    crashed.runtime.stop()


@pytest.mark.parametrize("what_is_gone", ["the control", "the computer"])
def test_a_zero_point_and_its_history_survive(
    repository_root: Path, tmp_path: Path, what_is_gone: str
) -> None:
    """P09. # SAFETY: Fällt der Strom aus, kann die letzte Änderung fehlen. Dann fragt der nächste
    Start danach und auch, was auf dem Tisch steht, und sonst nicht (B-29)."""
    with Rig(repository_root, tmp_path) as rig, Workplace(rig) as workplace:
        rig.make_ready()
        workplace.type("G53 G0 X30 Y20 Z-20")
        for axis in "xyz":
            workplace.accept("wcs.zero_axis", axis=axis)
        zeroed = rig.runtime.basis().zero
        time.sleep(0.5)
        kill_everything(rig)
        rig.wait(lambda: rig.runtime.control_state == "failed", "als Ausfall erkannt", 1.0)
        parameters = rig.runtime._parameters
        if what_is_gone == "the computer":
            # Mit dem Strom ist auch der Arbeitsspeicher weg, und niemand räumt mehr auf.
            parameters._stopping.set()
            parameters._threads.clear()
            shutil.rmtree(parameters._directory)

    with Rig(repository_root, tmp_path) as rig, Workplace(rig) as workplace:
        rig.make_ready()
        now = rig.runtime.basis().zero
        assert all(abs(now[number] - zeroed[number]) < 2e-6 for number in now.values)
        changes = workplace.accept("wcs.history.get")["data"]["changes"]
        assert [change["cause"]["kind"] for change in changes] == ["button"] * 3
        workplace.type("G53 G0 Z0")
        workplace.load("G21 G90\nG0 Z5\nG0 X10\nG1 Z-2 F1200\nG0 Z20\nM2\n")
        check = workplace.check()
        if what_is_gone == "the control":
            assert codes(check) == []
        else:
            assert codes(check) == ["low_start", "origin_changed"]
            table, zero_point = (finding["message"] for finding in check["findings"])
            assert table.startswith("Der Service weiß nicht, was auf dem Tisch steht")
            assert zero_point.startswith("Der Rechner ist ausgegangen, ohne dass")


def test_the_next_start_goes_on_with_the_same_tools(repository_root: Path, tmp_path: Path) -> None:
    """# SAFETY: Ein Programm hat T2 vermessen, in der Werkzeugtabelle steht noch die alte Länge.
    Nach dem Neustart rechnete LinuxCNC ohne ein Wort wieder mit ihr. Und die Spindel hält es immer
    für leer, auch wenn T2 noch steckt."""
    tool = {"tool": 2, "pocket": 2, "type": "drill", "diameter_mm": 6.0, "comment": ""}
    with (
        Rig(repository_root, tmp_path, tools=[{**tool, "length_mm": 35.0}]) as rig,
        Workplace(rig) as workplace,
    ):
        rig.make_ready()
        workplace.accept("tool.set_in_spindle", tool=2)
        text = "G21 G90\nG10 L1 P2 X0.5 Z41.25\nG0 X1\nM2\n"
        assert workplace.run_to_the_end(text, "tool_table_changed") == "finished"
        workplace.service.drain_events()

    with Rig(repository_root, tmp_path) as rig, Workplace(rig) as workplace:
        (in_force,) = rig.runtime.tools.tools
        assert (in_force.length_mm, in_force.x_mm) == pytest.approx((41.25, 0.5))
        status = workplace.service.snapshot()["tool"]
        assert isinstance(status, dict)
        assert (status["number"], status["confirmed"], status["last_number"]) == (0, False, 2)
        deviations = workplace.accept("tool.table.get")["data"]["deviations"]
        assert [one["length_mm"] for one in deviations] == [41.25]
        rig.make_ready()
        workplace.load("G21 G90\nG0 Z-5\nG1 X10 F600\nM2\n")
        (finding,) = workplace.check()["findings"]
        assert finding["code"] == "tool_length_unused"
        assert "Zuletzt steckte T2." in finding["message"]


def test_a_zero_point_needs_no_disk_and_survives_a_crash(
    repository_root: Path, tmp_path: Path
) -> None:
    """LinuxCNC wartet bei jedem Schreiben auf die Platte. Stockte sie, schaltete die Kette ab."""
    with Rig(repository_root, tmp_path) as rig:
        rig.make_ready()
        rig.move("G53 G0 X30")
        rig.accept("wcs.zero_axis", axis="x", wcs="g54", position_mm=0.0)

        folder = str(rig.ini.parent / "parameters")
        kind = subprocess.run(["stat", "-f", "-c", "%T", folder], capture_output=True, text=True)
        assert kind.stdout.strip() == "tmpfs"
        # Die Startprüfung liest dieselbe Datei und kennt den Nullpunkt deshalb sofort (B-29).
        with Workplace(rig) as workplace:
            workplace.load("G1 X10 F600\nM2\n")
            check = workplace.check()
        assert check["axes"]["x"]["max_mm"] == pytest.approx(40.0)
        assert check["origin"]["position"]["x"] == pytest.approx(30.0)
        assert check["origin"]["changed_at"] is not None

        time.sleep(0.5)
        kill_everything(rig)
        rig.wait(lambda: rig.runtime.control_state == "failed", "als Ausfall erkannt", 1.0)

    with Rig(repository_root, tmp_path) as rig:
        position = rig.machine["position"]
        assert position["machine"]["x"] - position["work"]["x"] == pytest.approx(30.0)  # type: ignore[index]


def test_linuxcnc_ends_even_without_its_start_script(repository_root: Path, tmp_path: Path) -> None:
    """Das Startskript räumt sonst auf. Ohne es liefe LinuxCNC unbemerkt weiter."""
    with Rig(repository_root, tmp_path) as rig:
        control = rig.runtime._control
        assert control is not None and control._process is not None

        control._process.kill()

        rig.wait(lambda: rig.runtime.control_state == "failed", "als Ausfall erkannt", 1.0)
        rig.runtime.stop()
        assert [name for name in leftovers() if name != "lock file"] == []


def test_offsets_survive_the_run_directory(repository_root: Path, tmp_path: Path) -> None:
    """Jeder Lauf hat seinen Ordner, aber alle dieselben Nullpunkte."""
    with Rig(repository_root, tmp_path) as rig:
        rig.make_ready()
        rig.accept("mdi.execute", line="G10 L2 P1 X12.5")
        rig.wait(lambda: _g54_x(rig) == 12.5, "Nullpunkt gesetzt")
        first = rig.ini

    with Rig(repository_root, tmp_path) as rig:
        assert rig.ini != first
        assert _g54_x(rig) == 12.5


@pytest.mark.parametrize("dies", [False, True], ids=["ends", "crashes"])
def test_a_zero_point_only_read_ahead_never_survives_a_restart(
    repository_root: Path, tmp_path: Path, dies: bool
) -> None:
    """# SAFETY: Ein nie erreichtes G92 stand nach Not-Aus oder Absturz im Lauf in der Datei von
    LinuxCNC. Am nächsten Morgen lag der Nullpunkt 60 mm daneben (B-90)."""
    # Genug Zeilen, dass LinuxCNC nicht schon am Ende angekommen ist.
    rest = "G1 X20\nG1 X21\n" * 2500
    with Rig(repository_root, tmp_path) as rig, Workplace(rig) as workplace:
        rig.make_ready()
        rig.move("G10 L2 P1 X10 Y10 Z-5 R0")
        workplace.forget()
        workplace.load(f"G61\nG1 X60 F1500\nG92 X0 Y0 Z0\nG10 L2 P1 X200 R30\n{rest}M2\n")
        check = workplace.check()
        assert codes(check) == ["zero_from_position"]
        assert workplace.start(check, "zero_from_position")["status"] == "accepted"
        time.sleep(1.0)
        if dies:
            os.kill(rig.pid(MACHINE_PROCESS), signal.SIGKILL)
            rig.wait(lambda: rig.runtime.control_state == "failed", "als Ausfall erkannt", 1.0)
        else:
            rig.accept("machine.disable")
            rig.until("off")

    with Rig(repository_root, tmp_path) as rig:
        offsets = rig.runtime.basis().start.offsets
        assert offsets == Offsets(1, (10.0, 10.0, -5.0))


_SERVICE_WITH_A_PROGRAM = """
import sys, time
from pathlib import Path
from tests.hal.rig import Rig

with Rig(Path(sys.argv[1]), Path(sys.argv[2])) as rig:
    rig.make_ready()
    rig.move("G10 L2 P1 X10 Y10 Z-5 R0")
    rig.start_program(sys.argv[3])
    time.sleep(1.0)
    print("running", flush=True)
    time.sleep(60.0)
"""


def test_a_service_that_starts_at_once_keeps_the_zero_point(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Das LinuxCNC des toten Service endet erst noch und schreibt dabei auf, was es
    vorausgelesen hatte. Das landete in den Nullpunkten des neuen."""
    program = "G1 X60 F300\nG92 X0 Y0 Z0\n" + "G1 X10.1\nG1 X10\n" * 2500 + "M2\n"
    with subprocess.Popen(
        [sys.executable, "-c", _SERVICE_WITH_A_PROGRAM, repository_root, tmp_path, program],
        cwd=repository_root / "service",
        env={**os.environ, "PYTHONPATH": f"src{os.pathsep}."},
        stdout=subprocess.PIPE,
        text=True,
    ) as service:
        assert service.stdout is not None
        assert "running" in service.stdout.readline()
        restarted = Rig(repository_root, tmp_path)
        service.kill()

        with restarted:
            offsets = restarted.runtime.basis().start.offsets
            assert offsets == Offsets(1, (10.0, 10.0, -5.0))


def test_a_restart_does_not_hide_another_coordinate_system(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: „M2“ stellt am Abend auf G54 zurück, und so bleibt es bis zum Morgen. Der Neustart
    selbst ändert an der Wahl nichts, und danach fragt dann auch niemand."""
    with Rig(repository_root, tmp_path) as rig, Workplace(rig) as workplace:
        rig.make_ready()
        rig.move("G10 L2 P2 X30")
        workplace.forget()
        workplace.accept("wcs.set_active", wcs="g55")

    with Rig(repository_root, tmp_path) as rig, Workplace(rig) as workplace:
        rig.make_ready()
        workplace.load("G0 X20\nM2\n")
        check = workplace.check()
        assert (check["origin"]["wcs"], codes(check)) == ("g55", [])
        assert workplace.run_to_the_end("G0 X20\nM2\n") == "finished"

    with Rig(repository_root, tmp_path) as rig, Workplace(rig) as workplace:
        rig.make_ready()
        workplace.load("G0 X20\nM2\n")
        check = workplace.check()

        assert check["origin"]["wcs"] == "g54"
        assert codes(check) == ["wcs_changed"]


def test_a_restart_does_not_hide_what_a_program_has_moved(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Abends in der dritten Lage gestoppt und ausgeschaltet. Am Morgen steht alles noch
    8 mm tiefer, und der Nullpunkt dort, wohin das Programm ihn gelegt hatte (B-124)."""
    with Rig(repository_root, tmp_path) as rig, Workplace(rig) as workplace:
        rig.make_ready()
        workplace.load("G0 X5\nG10 L2 P1 X10\nG52 Z-8\nG1 X20 F600\nM2\n")
        assert workplace.start(workplace.check())["status"] == "accepted"
        workplace.watch(lambda program: program["line"] == 4)
        workplace.accept("program.stop")
        rig.until("idle")

    with Rig(repository_root, tmp_path) as rig, Workplace(rig) as workplace:
        rig.make_ready()
        workplace.type("G53 G0 Z0")
        workplace.load("G0 X20 Y0\nG0 Z-20\nM2\n")
        (finding,) = workplace.check()["findings"]
        assert finding["code"] == "shift_active" and "um Z -8 mm (G52" in finding["message"]
        workplace.type("G92.1")
        (finding,) = workplace.check()["findings"]
        assert finding["code"] == "origin_changed" and "X um 10 mm" in finding["message"]


def test_nobody_on_the_network_gives_commands_to_linuxcnc(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Seine eigene Datei öffnet Port 5005 auf allen Adressen, ohne PIN. Im Versuch fuhr
    ein Fremder damit die Achsen und schaltete die Spindel ein (B-111)."""
    before = _open_ports()
    with Rig(repository_root, tmp_path) as rig:
        rig.make_ready()
        assert _open_ports() - before == set()


def _open_ports() -> set[tuple[str, int]]:
    """Nenne jeden Port, an dem hier jemand auf Verbindungen oder Pakete wartet."""
    ports = set()
    for protocol, waiting in (("tcp", "0A"), ("tcp6", "0A"), ("udp", "07"), ("udp6", "07")):
        table = Path("/proc/net", protocol)
        if not table.exists():
            continue  # Ohne IPv6 gibt es zwei davon nicht.
        for line in table.read_text(encoding="ascii").splitlines()[1:]:
            _, address, _, state, *_ = line.split()
            if state == waiting:
                ports.add((protocol, int(address.rpartition(":")[2], 16)))
    return ports


def test_only_the_network_and_the_room_for_messages_differ_from_linuxcnc(
    repository_root: Path, tmp_path: Path
) -> None:
    """Ändert eine neue Version ihre Puffer, muss unsere Fassung mitziehen."""
    template = Path("/usr/share/linuxcnc/linuxcnc.nml").read_text(encoding="utf-8")
    with Rig(repository_root, tmp_path) as rig:
        ours = rig.ini.with_name(BUFFER_FILE_NAME).read_text(encoding="utf-8")

    def lines(text: str) -> list[list[str]]:
        """Ohne Größe und Schlüssel des Puffers für Meldungen und ohne das Netz."""
        plain = text.replace("TCP=5005", "").replace("xdr", "")
        words = [line.split() for line in plain.splitlines() if line[:2] in {"B ", "P "}]
        for line in words:
            if line[:2] == ["B", "emcError"]:
                line[4] = line[9] = "…"
        return sorted(words)

    assert lines(ours) == lines(template)


def test_a_buffer_left_by_another_linuxcnc_does_not_prevent_the_start(
    repository_root: Path, tmp_path: Path
) -> None:
    """Nach einem Absturz bleibt er bis zum Neustart des Rechners liegen, und er ist kleiner."""
    libc = ctypes.CDLL("libc.so.6", use_errno=True)
    left_behind = libc.shmget(1003, 8192, _IPC_CREAT | 0o600)
    assert left_behind >= 0
    try:
        with Rig(repository_root, tmp_path) as rig:
            rig.make_ready()
    finally:
        libc.shmctl(left_behind, _IPC_RMID, None)


def test_a_broken_configuration_shows_the_reason(repository_root: Path, tmp_path: Path) -> None:
    """Die Fehlermeldung von LinuxCNC erreicht den Bediener (B-50)."""
    rig = Rig(repository_root, tmp_path, custom_hal=["net nonsense no-such-pin.out"])

    with pytest.raises(SimulatorStartupError, match=r"Zeile 1 in /etc/xoriancnc/custom\.hal"):
        rig.runtime.start()

    failure = rig.runtime.control_failure
    assert failure is not None
    assert "beim Start beendet" in failure.cause
    assert any("no-such-pin" in line for line in failure.output)
    assert leftovers() == []


def test_the_call_to_milltask_never_disturbs_the_machine(
    repository_root: Path, tmp_path: Path
) -> None:
    """In jedem Zustand quittiert, nie so spät, dass die Kette bremst, und ohne eine Meldung außer
    denen zum Abbruch (P06)."""
    with Rig(repository_root, tmp_path, tools=[_TOOL]) as rig:
        time.sleep(0.5)  # Not-Aus
        rig.make_ready()  # Einschalten, Referenzfahrt
        rig.start_jog("x", "plus", 600.0)
        time.sleep(0.4)
        rig.accept("jog.stop", axis="x")
        rig.until("idle")
        rig.start_program("G21 G90\nG1 X60 F3000\nG4 P0.6\nT1 M6\nG1 X0\nM2\n")
        rig.until("tool_change", 15.0)
        time.sleep(1.0)  # M6 wartet
        rig.accept("program.stop")
        time.sleep(0.5)

        status = rig.runtime._control.status  # type: ignore[union-attr]
        assert status is not None
        gap = float(str(status["longest_gap_ms"]))
        assert 20.0 <= gap < 150.0, f"längste Lücke {gap:.0f} ms"
        names = sorted(str(event["name"]) for event in rig.runtime.drain_events())
        assert names == ["program_ended", "tool_change_aborted"]


@pytest.mark.parametrize("ends", ["stopped", "in the middle"])
def test_a_probe_that_nobody_confirmed_may_be_in_after_a_restart(
    repository_root: Path, tmp_path: Path, ends: str
) -> None:
    """# SAFETY: „T99 M6“, der Taster steckt schon, und statt zu bestätigen drückt jemand „Stopp“,
    oder die Steuerung endet. Danach hieß es, das wisse niemand, und „M3“ drehte ihn (B-361)."""
    probe = {**_TOOL, "tool": 99, "pocket": 99, "type": "probe", "length_mm": 80.0}
    tools = [_TOOL, probe]
    with Rig(repository_root, tmp_path, tools=tools) as rig, Workplace(rig) as workplace:
        rig.make_ready()
        workplace.accept("tool.set_in_spindle", tool=1)
        workplace.accept("mdi.execute", line="T99 M6")
        rig.until("tool_change")
        if ends == "stopped":
            workplace.accept("program.stop")
            rig.until("idle", 5.0)
        workplace.service.drain_events()

    with Rig(repository_root, tmp_path, tools=tools) as rig, Workplace(rig) as workplace:
        rig.make_ready()
        assert halcmd("gets", "xorian-probe-is-in") == "TRUE"
        tool = workplace.service.snapshot()["tool"]
        assert (tool["last_number"], tool["doubtful_numbers"]) == (None, [1, 99])  # type: ignore[index]
        assert workplace.request("mdi.execute", line="M3 S1000")["reason"] == "not_available"
        assert rig.machine["probing"]["jog_limit_mm_min"] == 1867  # type: ignore[index]


def test_a_probe_still_counts_as_in_after_a_restart(repository_root: Path, tmp_path: Path) -> None:
    """# SAFETY: LinuxCNC beginnt mit einer leeren Spindel, was auch steckt. Mit dem Taster darin
    dreht sie sich auch dann nicht, und beim Joggen steht jede Achse rechtzeitig (ADR-0031)."""
    probe = {**_TOOL, "tool": 99, "pocket": 99, "type": "probe", "length_mm": 80.0}
    with Rig(repository_root, tmp_path, tools=[probe]) as rig, Workplace(rig) as workplace:
        rig.make_ready()
        workplace.accept("tool.set_in_spindle", tool=99)
        rig.until("idle")
        workplace.service.drain_events()  # So oft wie den Status merkt er es sich auch.

    with Rig(repository_root, tmp_path, tools=[probe]) as rig, Workplace(rig) as workplace:
        rig.make_ready()
        assert halcmd("gets", "xorian-probe-is-in") == "TRUE"
        assert rig.machine["probing"]["jog_limit_mm_min"] == 1867  # type: ignore[index]
        assert workplace.request("mdi.execute", line="M3 S1000")["reason"] == "not_available"
        workplace.accept("tool.set_in_spindle", tool=0)
        rig.wait(lambda: halcmd("gets", "xorian-probe-is-in") == "FALSE", "gesagt, was steckt")
        assert rig.machine["probing"]["jog_limit_mm_min"] is None  # type: ignore[index]


_TOOL = {
    "tool": 1,
    "pocket": 1,
    "type": "end_mill",
    "length_mm": 10.0,
    "diameter_mm": 6.0,
    "comment": "",
}


def _g54_x(rig: Rig) -> float:
    position = rig.machine["position"]
    return position["machine"]["x"] - position["work"]["x"]  # type: ignore[index,no-any-return]
