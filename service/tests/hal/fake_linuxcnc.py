"""Nachgebildetes LinuxCNC für die Aufsicht des Service, ohne Echtzeitteil und ohne HAL.

``install`` legt ein Programm ``linuxcnc`` an, das sich gegenüber dem Service verhält wie das
echte: Es startet das DISPLAY-Programm mit ``-ini`` und räumt auf, sobald es endet. An die Stelle
des Maschinenprozesses tritt :func:`main`, der ein Drehbuch abspielt. So lassen sich Ausfälle
auslösen, die es am echten LinuxCNC nur mit Glück gibt.

Drehbuch: eine Zeile je Schritt. ``ready``, ``wait SEKUNDEN``, ``say TEXT``, ``hang``,
``fail URSACHE``, ``exit CODE``, ``serve``. Nach ``hang`` schweigt er, bis :func:`wake` ihn weckt.
Nach ``serve`` antwortet er auf Kommandos, bis der Service die Verbindung schließt.
"""

from __future__ import annotations

import json
import os
import socket
import stat
import sys
import time
from pathlib import Path

SCENARIO_FILE = "scenario.txt"
CALLS_FILE = "calls.txt"
LANGUAGE_FILE = "language.txt"
PID_FILE = "pid.txt"
WAKE_FILE = "wake.txt"
OUTPUT_FILE = "output.txt"
"""Das gibt es aus, bevor es am Drehbuch ``broken`` scheitert."""
SERVE = "ready\nserve"

_START_SCRIPT = """#!/bin/sh
# Aufruf: linuxcnc -r INI
ini="$2"
cd "$(dirname "$ini")" || exit 1
echo "Starting LinuxCNC..."
if grep -q "^broken" "{directory}/{scenario}"; then
    cat "{directory}/{output}"
    exit 1
fi
# Nur Drehbuch und Buchführung kommen von hier. Den Socket nennt das Startprogramm des Service.
socket=$(sed -n "s/.*--socket \\([^ ]*\\) .*/\\1/p" ./machine-process)
"{python}" "{module}" "{directory}" "$socket" "$ini"
code=$?
echo "Shutting down and cleaning up LinuxCNC..."
exit $code
"""


def install(directory: Path, scenario: str = SERVE) -> str:
    """Lege das Programm an und liefere seinen Pfad für ``executable``."""
    directory.mkdir(parents=True, exist_ok=True)
    script = directory / "linuxcnc"
    script.write_text(
        _START_SCRIPT.format(
            directory=directory,
            scenario=SCENARIO_FILE,
            output=OUTPUT_FILE,
            python=sys.executable,
            module=Path(__file__).resolve(),
        ),
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    (directory / OUTPUT_FILE).write_text(
        "xoriancnc.hal:12: Pin 'nonsense' does not exist\n", encoding="utf-8"
    )
    play(directory, scenario)
    return str(script)


def play(directory: Path, scenario: str) -> None:
    """Lege fest, was der nächste gestartete Lauf tut."""
    (directory / SCENARIO_FILE).write_text(scenario, encoding="utf-8")


def wake(directory: Path) -> None:
    """Lass den Lauf weitermachen, der gerade hängt."""
    (directory / WAKE_FILE).touch()


def calls(directory: Path) -> list[str]:
    """Nenne, was die Läufe bisher erlebt haben, in zeitlicher Reihenfolge."""
    file = directory / CALLS_FILE
    return file.read_text(encoding="utf-8").splitlines() if file.exists() else []


def main(directory: Path, socket_path: str, ini: str) -> int:
    """Spiele das Drehbuch ab. Läuft im Kindprozess."""
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    connection.connect(socket_path)
    # Zuerst lesen: Sieht ein Test den Start, legt er vielleicht schon das nächste Drehbuch hin.
    scenario = (directory / SCENARIO_FILE).read_text(encoding="utf-8").splitlines()
    _note(directory, f"start {ini}")
    (directory / PID_FILE).write_text(str(os.getpid()), encoding="utf-8")
    language = {
        name: value for name, value in os.environ.items() if name.startswith(("LC_", "LAN"))
    }
    (directory / LANGUAGE_FILE).write_text(json.dumps(language), encoding="utf-8")
    for line in scenario:
        step, _, argument = line.partition(" ")
        if step == "ready":
            _send(connection, type="ready", ini=ini, pid=os.getpid(), linuxcnc_version="2.9.4")
            _send_status(connection)
        elif step == "wait":
            time.sleep(float(argument))
        elif step == "say":
            print(argument, flush=True)
        elif step == "hang":
            forgotten = time.monotonic() + 30.0  # Dann ist der Test längst vorbei.
            while not (directory / WAKE_FILE).exists() and time.monotonic() < forgotten:
                time.sleep(0.005)
            _send_status(connection)
        elif step == "fail":
            event = {"type": "event", "name": "control_failed", "severity": "error"}
            _send(connection, **event, message=argument)
        elif step == "exit":
            return int(argument)
        elif step == "serve":
            _serve(directory, connection)
    _note(directory, "end")
    return 0


def _serve(directory: Path, connection: socket.socket) -> None:
    connection.settimeout(0.04)
    activity = "estop"
    while True:
        try:
            data = connection.recv(65_536)
        except TimeoutError:
            _send(connection, **status(activity))
            continue
        except ConnectionError:
            data = b""  # So endet die Verbindung, wenn der Service nicht mehr alles gelesen hat.
        if not data:
            _note(directory, "service gone")
            return
        command = json.loads(data)
        _note(directory, f"command {command['name']}")
        if command["name"] == "ignored":
            continue
        activity = {"machine.enable": "idle", "machine.disable": "off"}.get(
            command["name"], activity
        )
        _send(connection, **status(activity))
        answer = {"status": "accepted", "reason": None, "message": None, "begun": True}
        if command["name"] == "program.start":
            answer = {
                "status": "rejected",
                "reason": "not_homed",
                "message": "Probe",
                "begun": False,
            }
        _send(connection, type="response", id=command["id"], **answer)


def _send_status(connection: socket.socket) -> None:
    _send(connection, **status("estop"))


def status(activity: str) -> dict[str, object]:
    """Eine Statusmeldung, wie sie der Maschinenprozess alle 40 ms schickt."""
    nowhere = {"x": 0.0, "y": 0.0, "z": 0.0}
    release = {"granted": True, "heartbeat": True, "card": None, "drives": None}
    return {
        "type": "status",
        "measured_at": time.monotonic(),
        "activity": activity,
        "machine": {
            "machine_state": {"estop": "estop", "off": "off"}.get(activity, "on"),
            "mode": "manual",
            "homed": {"x": False, "y": False, "z": False},
            "position": {"machine": nowhere, "work": nowhere, "dtg": nowhere, "shifted": False},
            "active_wcs": "g54",
            "z_lock": None,
            "setup": None,
            "commanded_position": nowhere,
            "tool_offset": nowhere,
            "offsets": {
                "wcs": "g54",
                "origin": nowhere,
                "rotation_deg": 0.0,
                "g92": nowhere,
                "tool": nowhere,
            },
            "revision": 0,
            "finished_command": None,
            "tool": {"number": 0, "length_offset_active": False, "length_offset_mm": 0.0},
            "overrides": {"feed": 100.0, "rapid": 100.0, "spindle": 100.0},
            "spindle": {
                "direction": "stopped",
                "rpm_set": 0.0,
                "rpm_word": 0.0,
                "switched_at": None,
            },
            "home_switches": {"x": False, "y": False, "z": False},
            "program": {
                "state": "none",
                "mode": None,
                "name": None,
                "path": None,
                "line": None,
                "single_block": False,
                "travelled_mm": 0.0,
            },
            "tool_change": None,
            "aborted_change": None,
            "tool_told": False,
            "run_interrupted": False,
            "probing": {
                "number": 0,
                "running": None,
                "contacts": [],
                "failure": None,
                "proven": [],
                "jog_limit_mm_min": None,
                "touching": None,
            },
            "active_gcodes": [],
            "active_mcodes": [],
            "feed_rate_set": 0.0,
        },
        "release": {**release, "estop_chain": True},
        "inputs": {},
        "longest_gap_ms": 21.0,
    }


def _send(connection: socket.socket, **message: object) -> None:
    try:
        connection.send(json.dumps({"v": 1, **message}).encode("utf-8"))
    except OSError:
        return


def _note(directory: Path, text: str) -> None:
    with (directory / CALLS_FILE).open("a", encoding="utf-8") as file:
        file.write(f"{text}\n")


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), sys.argv[2], sys.argv[3]))
