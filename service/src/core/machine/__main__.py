"""Einstieg des Maschinenprozesses. LinuxCNC startet ihn als ``[DISPLAY]DISPLAY``."""

from __future__ import annotations

import argparse
import contextlib
import os
import signal
import socket
import sys
from collections.abc import Callable, Sequence
from pathlib import Path, PurePath

from core.machine.channel import SOCKET_TYPE, MessageChannel


def main(arguments: Sequence[str] | None = None) -> int:
    """Verbinde Service und LinuxCNC und halte den Takt, bis eine Seite endet."""
    parser = argparse.ArgumentParser(description="XorianCNC machine process")
    parser.add_argument("-ini", required=True, help="INI file, passed by the LinuxCNC script")
    parser.add_argument("--socket", required=True, help="Unix socket of the starter")
    parser.add_argument("--programs", required=True, help="folder with the programs to be opened")
    options = parser.parse_args(arguments)

    # Damit er in ps und top nicht als eines von vielen „python" steht.
    with contextlib.suppress(OSError):
        Path("/proc/self/comm").write_text("xorian-machine", encoding="ascii")

    connection = socket.socket(socket.AF_UNIX, SOCKET_TYPE)
    connection.connect(options.socket)

    # Erst jetzt, damit der Service auch einen Fehler beim Laden dieser Module bemerkt.
    import hal
    import linuxcnc

    from core.configuration import BUFFER_FILE_NAME
    from core.machine.homing_watch import HomingRoom
    from core.machine.pins import Pins
    from core.machine.probing import ProbeSetup
    from core.machine.process import MachineProcess
    from core.machine.release_chain import Timing
    from core.machine.supervision import ProcessWatch
    from core.state_machine import AXES

    configuration = linuxcnc.ini(options.ini)

    def noted(key: str) -> dict[str, str]:
        """Lies die Zeilen „Name Signal“, die der Generator für diesen Prozess schreibt."""
        lines = [text.split() for text in configuration.findall("XORIAN", key)]
        return {name: signal for name, signal in lines}

    probe_tool = configuration.find("XORIAN", "PROBE_TOOL")
    pins = Pins(
        hal,
        noted("CONDITION"),
        noted("INPUT"),
        z_place=configuration.find("XORIAN", "Z_PLACE"),
        has_probe=probe_tool is not None,
        card_silent=configuration.find("XORIAN", "CARD_SILENT"),
    )
    setup = ProbeSetup(
        int(probe_tool) if probe_tool is not None else None,
        float(configuration.find("XORIAN", "PROBE_JOG") or "inf"),
        frozenset(configuration.findall("XORIAN", "PROVEN")),
        frozenset(map(int, configuration.findall("XORIAN", "LAST_TOOL"))),
    )

    def of_joint(joint: int) -> Callable[[str], float]:
        return lambda name: float(configuration.find(f"JOINT_{joint}", name))

    # Alle Prozesse müssen denselben Speicher gleich beschreiben.
    linuxcnc.nmlfile = str(Path(options.ini).with_name(BUFFER_FILE_NAME))
    process = MachineProcess(
        linuxcnc,
        pins,
        pins,
        pins,
        pins,
        ProcessWatch(options.ini),
        MessageChannel(connection),
        options.ini,
        # Daraus folgt, wie lange eine Achse bremst, bevor die nächste Stufe der Leiter kommt.
        [of_joint(joint)("MAX_ACCELERATION") for joint in range(len(AXES))],
        [of_joint(joint)("MAX_VELOCITY") for joint in range(len(AXES))],
        # Eine Achse mit Referenz von Hand fährt dabei nicht.
        {
            axis: HomingRoom.from_ini(of_joint(joint))
            for joint, axis in enumerate(AXES)
            if of_joint(joint)("HOME_SEARCH_VEL")
        },
        Timing.from_ini(lambda name: float(configuration.find("XORIAN", name))),
        float(configuration.find("XORIAN", "RESTING_SPEED")),
        setup,
        programs=PurePath(options.programs),
    )
    # Das Modul hal macht aus SIGTERM sonst ein KeyboardInterrupt mitten im Takt.
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: process.request_stop())
    return process.run(os.getpid())


if __name__ == "__main__":
    sys.exit(main())
