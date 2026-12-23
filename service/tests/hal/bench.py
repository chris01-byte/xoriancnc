"""Prüfstand: echtes LinuxCNC ohne den Service, gesteuert von einem kurzen Skript.

LinuxCNC startet als Letztes das Programm aus ``[DISPLAY]DISPLAY`` und räumt auf,
sobald es endet. Der Prüfstand trägt dort das Skript des Tests ein. So muss
nichts von außen beendet werden, und es bleibt nichts zurück.
"""

from __future__ import annotations

import json
import subprocess
import textwrap
from pathlib import Path

TIMEOUT_SECONDS = 60

_INI = """[EMC]
VERSION = 1.1
MACHINE = Bench
[DISPLAY]
DISPLAY = {display}
[TASK]
TASK = milltask
CYCLE_TIME = 0.010
[RS274NGC]
PARAMETER_FILE = bench.var
[EMCMOT]
EMCMOT = motmod
COMM_TIMEOUT = 1.0
SERVO_PERIOD = 1000000
[EMCIO]
EMCIO = io
CYCLE_TIME = 0.100
TOOL_TABLE = bench.tbl
[HAL]
HALFILE = LIB:basic_sim.tcl
HALFILE = bench.hal
[TRAJ]
COORDINATES = X Y Z
LINEAR_UNITS = mm
ANGULAR_UNITS = degree
MAX_LINEAR_VELOCITY = 100
[KINS]
KINEMATICS = trivkins coordinates=xyz
JOINTS = 3
"""

# HOME_SEARCH_VEL = 0: Die Achsen gelten ohne Fahrt als referenziert.
_AXIS = """[AXIS_{name}]
MIN_LIMIT = -200
MAX_LIMIT = 500
MAX_VELOCITY = 100
MAX_ACCELERATION = 1000
[JOINT_{index}]
TYPE = LINEAR
MIN_LIMIT = -200
MAX_LIMIT = 500
MAX_VELOCITY = 100
MAX_ACCELERATION = 1000
FERROR = 5
MIN_FERROR = 1
HOME_SEARCH_VEL = 0
HOME_LATCH_VEL = 0
HOME_SEQUENCE = 0
"""

_DISPLAY = """#!/usr/bin/env python3
import json
import time

import linuxcnc

stat = linuxcnc.stat()
command = linuxcnc.command()
result = {{}}


def wait_for(condition, what):
    end = time.monotonic() + 15
    while time.monotonic() < end:
        try:
            stat.poll()
            if condition():
                return
        except linuxcnc.error:
            pass
        time.sleep(0.01)
    raise SystemExit("Zeit abgelaufen: " + what)


def mdi(line):
    command.mdi(line)
    command.wait_complete(30)
    stat.poll()


wait_for(lambda: stat.task_state == linuxcnc.STATE_ESTOP, "LinuxCNC antwortet")
command.state(linuxcnc.STATE_ESTOP_RESET)
wait_for(lambda: stat.task_state == linuxcnc.STATE_ESTOP_RESET, "Not-Aus zurücksetzen")
command.state(linuxcnc.STATE_ON)
wait_for(lambda: stat.task_state == linuxcnc.STATE_ON, "einschalten")
command.home(-1)
wait_for(lambda: all(stat.homed[:3]), "referenzieren")
command.mode(linuxcnc.MODE_MDI)
command.wait_complete(5)
{script}
with open("result.json", "w") as file:
    json.dump(result, file)
"""


def run_linuxcnc(directory: Path, script: str, hal: str = "") -> dict[str, object]:
    """Führe ``script`` auf einer eingeschalteten, referenzierten Simulation aus.

    Das Skript findet ``stat`` und ``command`` vor. ``mdi(line)`` wartet bis zum Ende
    der Bewegung. Was es in ``result`` ablegt, liefert diese Funktion zurück. ``hal``
    wird nach der Simulatorbibliothek geladen.
    """
    display = directory / "display.py"
    display.write_text(_DISPLAY.format(script=textwrap.dedent(script)), encoding="utf-8")
    display.chmod(0o755)
    axes = "".join(_AXIS.format(name=name, index=index) for index, name in enumerate("XYZ"))
    (directory / "bench.ini").write_text(_INI.format(display=display) + axes, encoding="utf-8")
    (directory / "bench.hal").write_text(textwrap.dedent(hal), encoding="utf-8")
    (directory / "bench.tbl").write_text("", encoding="utf-8")
    process = subprocess.run(
        ["linuxcnc", "-r", str(directory / "bench.ini")],
        cwd=directory,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    result = directory / "result.json"
    output = process.stdout + process.stderr
    assert result.is_file(), (
        f"LinuxCNC-Lauf ohne Ergebnis, Exit-Code {process.returncode}:\n{output}"
    )
    return json.loads(result.read_text(encoding="utf-8"))


def run_hal(directory: Path, commands: str) -> list[str]:
    """Führe HAL-Kommandos in einer frischen Echtzeitumgebung ohne LinuxCNC aus.

    Zurück kommt der Wert jedes ``getp``, in der Reihenfolge der Aufrufe.
    """
    script = directory / "bench.hal"
    script.write_text(textwrap.dedent(commands), encoding="utf-8")
    process = subprocess.run(
        ["halrun", str(script)],
        cwd=directory,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    assert process.returncode == 0, process.stdout + process.stderr
    return process.stdout.split()
