"""Prüfstand für Ausfälle: der echte Service-Adapter an einem echten LinuxCNC, in Bewegung."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from config.profile import MachineProfile, load_profile
from core.simulator import SimulatorRuntime

# 40 lange Wege mit 1500 mm/min: Die X-Achse fährt noch, wenn der Ausfall kommt.
LONG_PROGRAM = (
    "G21 G90\nM3 S3000\n"
    + "".join(f"G1 X{350 if i % 2 == 0 else 20} F1500\n" for i in range(40))
    + "M2\n"
)
MACHINE_PROCESS = "xorian-machine"


class Rig:
    """Ein Lauf der Steuerung mit kurzen Wegen zu den Zuständen, die ein Test braucht."""

    def __init__(
        self, repository_root: Path, directory: Path, custom_hal: Sequence[str] = ()
    ) -> None:
        self.directory = directory
        self.runtime = SimulatorRuntime(
            _profile(repository_root, directory, custom_hal),
            runtime_directory=directory / "runtime",
        )

    def __enter__(self) -> Rig:
        self.runtime.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.runtime.stop()

    @property
    def ini(self) -> Path:
        configuration = self.runtime.generated_configuration
        assert configuration is not None
        return configuration.ini_path

    def make_ready(self) -> None:
        """Einschalten und referenzieren."""
        self.runtime.enable()
        self.wait(lambda: self.runtime.read_state().machine_state == "on", "eingeschaltet", 5.0)
        self.runtime.home_all(("z", "x", "y"))
        self.wait(lambda: self.runtime.read_state().all_homed, "referenziert", 40.0)

    def start_program(self, text: str = LONG_PROGRAM) -> None:
        """Lade und starte ein Programm."""
        path = self.directory / "program.ngc"
        path.write_text(text, encoding="utf-8")
        self.runtime.program_load("program.ngc", path, len(text.splitlines()))
        time.sleep(0.1)
        self.runtime.program_start(single_block=False, dry_run=False, z_lift_mm=10.0)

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


def _profile(repository_root: Path, directory: Path, custom_hal: Sequence[str]) -> MachineProfile:
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    if custom_hal:
        lines = ", ".join(f'"{line}"' for line in custom_hal)
        assert "[custom_hal]" not in source
        source += f"\n[custom_hal]\nlines = [{lines}]\n"
    path = directory / "sim.toml"
    path.write_text(source, encoding="utf-8")
    return load_profile(path)
