"""Prüfstand am echten LinuxCNC: der Service ab seiner Grenze zum Maschinenprozess."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from pathlib import Path

import pytest

from config.profile import MachineProfile, load_profile
from core.configuration import release_timing
from core.machine.control import Answer
from core.simulator import SimulatorRuntime
from core.tool_table import ToolTableStore
from tests.hal.halt import halt

# 40 lange Wege mit 1500 mm/min: Die X-Achse fährt noch, wenn der Ausfall kommt.
LONG_PROGRAM = (
    "G21 G90\nM3 S3000\n"
    + "".join(f"G1 X{350 if i % 2 == 0 else 20} F1500\n" for i in range(40))
    + "M2\n"
)
MACHINE_PROCESS = "xorian-machine"
# Im Simulator schließt basic_sim die Not-Aus-Kette selbst. So kann ein Test sie öffnen.
ESTOP_CHAIN = (
    "unlinkp iocontrol.0.emc-enable-in",
    "net estop-chain iocontrol.0.emc-enable-in",
    "sets estop-chain 1",
)
SHIM = Path(__file__).resolve().parent / "shim"


class Rig:
    """Ein Lauf der Steuerung mit kurzen Wegen zu den Zuständen, die ein Test braucht."""

    def __init__(
        self,
        repository_root: Path,
        directory: Path,
        custom_hal: Sequence[str] = (),
        tools: Sequence[Mapping[str, object]] = (),
        acceleration_mm_s2: float | None = None,
    ) -> None:
        self.directory = directory
        self.profile = _profile(repository_root, directory, acceleration_mm_s2)
        self.tool_table = ToolTableStore(directory / "runtime")
        if tools:
            self.tool_table.replace([dict(tool) for tool in tools])
        self.runtime = SimulatorRuntime(
            self.profile,
            runtime_directory=directory / "runtime",
            tool_table_store=self.tool_table,
            custom_hal=custom_hal,
        )

    def __enter__(self) -> Rig:
        self.runtime.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.runtime.stop()

    @property
    def ini(self) -> Path:
        ini = self.runtime.ini
        assert ini is not None
        return Path(ini)

    @property
    def activity(self) -> str:
        """Was die Maschine laut Status gerade tut."""
        return self.runtime.read_state().activity

    @property
    def machine(self) -> Mapping[str, object]:
        """Der letzte Status, so wie ihn der Service sieht."""
        return self.runtime.snapshot()

    def request(self, name: str, /, **params: object) -> Answer:
        """Schicke ein Kommando und warte auf die Antwort."""
        if name == "program.start":
            # Wie nach einer Startprüfung von eben.
            machine = self.runtime.machine
            assert machine is not None
            params.setdefault("revision", machine["revision"])
            params.setdefault("checked_range", None)
            params.setdefault("tool_confirmed", False)
            params.setdefault("height_confirmed", False)
            params.setdefault("mode", "normal")
            params.setdefault("begin_at", None)
        if name == "axis.leave_limit":
            params.setdefault("is_proven", True)
        if name == "axis.home":
            params.setdefault("owner", "test")
        return self.runtime.request(name, params).result(10.0)

    def accept(self, name: str, /, **params: object) -> None:
        """Schicke ein Kommando, das angenommen werden muss."""
        answer = self.request(name, **params)
        assert answer.reason is None, f"{name}: {answer}"

    def until(self, activity: str, seconds: float = 10.0) -> None:
        """Warte auf eine Tätigkeit."""
        self.wait(lambda: self.activity == activity, activity, seconds)

    def events(self) -> list[dict[str, object]]:
        """Nenne, was sich seit dem letzten Mal ereignet hat.

        Der Maschinenprozess schickt je Takt zuerst den Status. Dass schon alles da ist, was dazu
        gehört, steht erst mit dem nächsten fest.
        """
        self._await_the_next_status()
        return self.runtime.drain_events()

    def _await_the_next_status(self) -> None:
        seen = self.runtime.measured_at
        self.wait(lambda: self.runtime.measured_at != seen, "der nächste Status", 2.0)

    def make_ready(self) -> None:
        """Einschalten und referenzieren."""
        self.accept("machine.enable")
        self.accept("axis.home", axis="all")
        self.until("idle", 40.0)
        assert self.runtime.read_state().all_homed

    def press_estop(self) -> None:
        """Drücke den Not-Aus und entriegle ihn wieder. Braucht ``ESTOP_CHAIN``.

        Der Taster rastet ein. Geht er im Test wieder heraus, bevor der Echtzeitteil einmal
        nachgesehen hat, war er für LinuxCNC nie gedrückt. Auf einem Rechner der CI, der gerade
        stockte, fuhr die Referenzfahrt deshalb weiter. Was er abbricht, ist auch erst einen Takt
        nach dem ersten „estop“ zu Ende. Bis dahin lehnt der Maschinenprozess das Einschalten ab.
        """
        halcmd("sets", "estop-chain", "0")
        self.until("estop")
        self._await_the_next_status()
        self.wait(
            lambda: halcmd("getp", "motion.motion-enabled") == "FALSE", "Achsen ohne Strom", 10.0
        )
        halcmd("sets", "estop-chain", "1")

    def reset(self) -> None:
        """Stelle die Ausgangslage her, ohne LinuxCNC neu zu starten."""
        if self.activity not in {"idle", "off", "estop"}:
            self.accept("program.stop")
        if self.activity != "idle" or not self.runtime.read_state().all_homed:
            self.make_ready()
        self.accept("program.set_single_block", enabled=False)
        self.accept("override.set", target="feed", value=100.0)
        # Ein Test kann Zoll hinterlassen oder G91, und damit erlaubt LinuxCNC kein G53. Nach einem
        # abgebrochenen Lauf gilt der Fräser erst ganz oben als herausgefahren.
        self.move("G21 G90 G53 G0 Z0")
        # Nicht genau an die Grenze: Durch Rundung läge der Start dann knapp dahinter.
        self.move("G53 G0 X5 Y5 Z-5")
        self.runtime.drain_events()

    def tidy_up(self) -> None:
        """Wie :meth:`reset`, dazu wie frisch gestartet: ohne Nullpunkte und mit leerer Spindel."""
        self.reset()
        self.move("G40 G49 G54 G80 G90 G91.1 G92.1 G94 G97 G98")
        self.move("G17 G21")
        self.move("G10 L2 P1 X0 Y0 Z0 R0")
        self.move("M61 Q0")
        self.move("G53 G0 X5 Y5 Z-5")
        self.runtime.drain_events()

    def move(self, line: str) -> None:
        """Führe eine G-Code-Zeile bis zum Ende aus."""
        self.accept("mdi.execute", line=line)
        self.until("idle", 20.0)

    def hold_jog(self, seconds: float, axis: str = "x", direction: str = "plus") -> None:
        """Jogge wie die Oberfläche, die alle 0,15 s erneuert. Losgelassen wird hier nicht."""
        self.start_jog(axis, direction, 1500.0)
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            time.sleep(0.1)
            self.accept("jog.renew", owner="test", axis=axis)

    def start_jog(self, axis: str, direction: str, velocity_mm_min: float) -> None:
        """Beginne einen Jog. Ohne ``jog.renew`` endet er nach 0,5 s."""
        self.accept(
            "jog.start",
            owner="test",
            axis=axis,
            direction=direction,
            velocity_mm_min=velocity_mm_min,
        )

    def load_program(self, text: str) -> None:
        """Lade ein Programm."""
        source = self.directory / "program.ngc"
        copy = self.runtime.run_copies.create(source.name, text.encode("utf-8"), source)
        self.accept("program.load", name=copy.name, path=str(copy.path))
        self.runtime.run_copies.keep_only(copy)

    def start_program(self, text: str = LONG_PROGRAM) -> None:
        """Lade und starte ein Programm."""
        self.load_program(text)
        self.accept("program.start")

    def trip_the_chain(self) -> None:
        """Lass den Maschinenprozess stocken, bis die Freigabekette abschaltet, und dann weiter.

        Erst löst sie aus, 0,2 s später gälte sein Schweigen als Ausfall.
        """
        pid = self.pid(MACHINE_PROCESS)
        halt(pid, signal.SIGSTOP)
        time.sleep(release_timing(self.profile).release_ends_after + 0.08)
        os.kill(pid, signal.SIGCONT)
        self.until("off")

    def pid(self, name: str) -> int:
        """Finde einen Prozess dieses Laufs an seinem Namen und seiner INI."""
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                arguments = (entry / "cmdline").read_text(encoding="utf-8").split("\0")
                found = (entry / "comm").read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if found == name and str(self.ini) in arguments:
                return int(entry.name)
        raise AssertionError(f"{name} läuft nicht")

    @staticmethod
    def wait(condition: Callable[[], bool], what: str, seconds: float = 10.0) -> None:
        deadline = time.monotonic() + seconds
        while not condition():
            assert time.monotonic() < deadline, f"nach {seconds:g} s nicht {what}"
            time.sleep(0.01)


def halcmd(*arguments: str) -> str:
    """Rufe ``halcmd`` auf und liefere, was es ausgibt."""
    command = ["halcmd", *arguments]
    result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=5.0)
    return result.stdout.strip()


def use_shim(monkeypatch: pytest.MonkeyPatch, directory: Path) -> Path:
    """Schiebe ``shim/linuxcnc.py`` vor das echte Modul, aber nur im Maschinenprozess.

    Zurück kommt die Datei für die Kommandos, die LinuxCNC nicht erreichen sollen.
    """
    ignored = directory / "ignored.txt"
    ignored.write_text("", encoding="utf-8")
    monkeypatch.setenv("XORIAN_SHIM_DEAF", str(ignored))
    monkeypatch.setenv("PYTHONPATH", str(SHIM))
    return ignored


def leftovers() -> list[str]:
    """Nenne alles, was ein beendetes LinuxCNC nicht zurücklassen darf."""
    listing = subprocess.run(
        ["ps", "-eo", "stat=,comm="], capture_output=True, text=True, check=True
    ).stdout
    names = {"milltask", "linuxcncsvr", "rtapi_app", "io", MACHINE_PROCESS}
    running = [
        line.split()[1]
        for line in listing.splitlines()
        if not line.startswith("Z") and line.split()[1] in names
    ]
    return [*running, *(["lock file"] if Path("/tmp/linuxcnc.lock").exists() else [])]


def kill_everything(rig: Rig) -> None:
    """Beende alles hart, wie bei einem abgestürzten Rechnerteil. Nichts darf aufräumen."""
    patterns = (["-f", str(rig.ini)], ["-x", "rtapi_app"])
    for pattern in patterns:
        subprocess.run(["pkill", "-9", *pattern], check=False)
    # rtapi_app gehört root. Ohne die übrigen Prozesse bleibt er stehen, wie im Ernstfall.
    time.sleep(0.2)


def _profile(
    repository_root: Path,
    directory: Path,
    acceleration_mm_s2: float | None,
) -> MachineProfile:
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    if acceleration_mm_s2 is not None:
        source, count = re.subn(
            r"(?m)^max_accel_mm_s2 = .*$", f"max_accel_mm_s2 = {acceleration_mm_s2}", source
        )
        assert count == 3
    path = directory / "sim.toml"
    path.write_text(source, encoding="utf-8")
    return load_profile(path)


def start_script(ini: Path) -> int:
    """Nenne die Nummer des Startskripts von LinuxCNC. Gestartet hat es der Starter."""
    for entry in Path("/proc").iterdir():
        with suppress(OSError):
            arguments = (entry / "cmdline").read_bytes().split(b"\0")
            if arguments[-3:-1] == [b"-r", os.fsencode(ini)]:
                return int(entry.name)
    raise AssertionError(f"Zu {ini} läuft kein Startskript")
