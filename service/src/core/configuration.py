"""Generator für INI, HAL und Werkzeugtabelle aus einem Maschinenprofil.

Er schreibt nur Dateien. LinuxCNC startet er nicht, und Hardware spricht er nicht an.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from config.profile import (
    AxisProfile,
    MachineProfile,
    ManualHoming,
    SwitchHoming,
    fastest_within,
)
from config.profile_check import LONGEST_BRAKING_SECONDS
from core.custom_hal import CUSTOM_HAL_FILE
from core.machine import release_chain
from core.machine.probe_signal import ProbeSignal
from core.machine.release_chain import NAND, Timing
from core.machine.z_lock import WHILE_Z_IS_FREE, ZLock
from core.mesa_hal import FEED_GATES, MesaHal, feed_wiring_lines, number_text
from core.simulated_part import SimulatedPart
from core.tool_data import ToolData
from core.tool_table import ToolTableSnapshot

# LinuxCNC wechselt vor dem Start in den Ordner der INI. Der Name darf kein Leerzeichen enthalten,
# denn das Startskript trennt dort Programm und Argumente.
MACHINE_PROCESS_LAUNCHER = "machine-process"

# SAFETY: LinuxCNC refuses a move that ends behind the limit by the last digit of a double. Adding
# zero point and tool length rounds like that in one of ten cases, and G53 G0 Z0, the way up to a
# tool change, ended the program (B-76). No machine notices a tenth of a micrometre.
LIMIT_MARGIN_MM = 0.0001

PARAMETER_FILE_NAME = "xoriancnc.var"
# Ein Verweis im Laufordner. Wohin er zeigt, bestimmt ``core.parameter_file``.
PARAMETER_DIRECTORY = "parameters"
BUFFER_FILE_NAME = "xoriancnc.nml"
# SAFETY: Whoever sends a command waits until LinuxCNC has answered twice. If its messages do not
# fit into the buffer, LinuxCNC in turn waits for their reader, and that is the one who waits. The
# usual 8 KiB hold about 25 messages. LinuxCNC reads at most 1000 lines between two answers.
_MESSAGE_BUFFER_BYTES = 4 * 1024 * 1024
# Unter diesem Schlüssel finden ihn die Prozesse. Nach einem Absturz kann ein alter Puffer
# übrig sein. Ist er kleiner, startet LinuxCNC nicht. Wer die Größe ändert, ändert den Schlüssel.
_MESSAGE_BUFFER_KEY = 5003


# Eine Bestätigung hört auf zu gelten, sobald LinuxCNC keinen Wechsel mehr verlangt.
_TOOL_GATES: Final[Mapping[str, int]] = {"xorian-no-tool-change": NAND | 1}
_TOOL_MEMORY: Final = "loadrt flipflop names=xorian-tool"


@dataclass(frozen=True)
class GeneratedConfiguration:
    """Pfade einer erzeugten Konfiguration. Gleiche Eingaben ergeben gleiche Dateien."""

    runtime_directory: Path
    ini_path: Path
    hal_path: Path
    tool_table_path: Path


def default_runtime_directory(profile: MachineProfile) -> Path:
    """Gib das vorgeschriebene Laufzeitverzeichnis eines Profils zurück."""
    return Path.home() / ".xoriancnc" / "runtime" / profile.runtime_name


def release_timing(profile: MachineProfile) -> Timing:
    """Nenne, wie lange die Freigabekette den Achsen dieser Maschine zum Bremsen lässt."""
    stopping = (axis.stopping_seconds for axis in profile.axes.values())
    return Timing.for_braking(stopping, LONGEST_BRAKING_SECONDS)


def generate_machine_configuration(
    profile: MachineProfile,
    runtime_directory: Path,
    tool_table: ToolTableSnapshot | None = None,
    custom_hal: Sequence[str] = (),
    deviating_tools: Sequence[ToolData] = (),
    last_tools: Collection[int] = (),
) -> GeneratedConfiguration:
    """Erzeuge alle Dateien, mit denen LinuxCNC startet. ``deviating_tools`` sind Werkzeuge, mit
    denen es zuletzt anders rechnete, als sie in der Tabelle stehen. Eines der ``last_tools``
    steckte zuletzt. Leer: Das weiß niemand."""
    directory = runtime_directory.expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True)
    generated = GeneratedConfiguration(
        runtime_directory=directory,
        ini_path=directory / "xoriancnc.ini",
        hal_path=directory / "xoriancnc.hal",
        tool_table_path=directory / "xoriancnc.tbl",
    )
    timing, notes = release_timing(profile), list[str]()
    if profile.has_card:
        card = MesaHal(profile, timing)
        hal = card.lines([_TOOL_MEMORY], _TOOL_GATES, _tool_change_wiring_lines())
        lock = card.lock
        notes += [f"CONDITION = {name} {signal}" for name, signal in card.conditions.items()]
        notes += [f"INPUT = {name} {signal}" for name, signal in card.watched.items()]
        notes.append(f"CARD_SILENT = {card.silent}")
    else:
        part, lock = SimulatedPart(profile), _simulator_lock(profile)
        hal = _simulator_hal(profile, timing, part, lock)
        for name, signal in (("probe", part.probe), ("toolsetter", part.toolsetter)):
            if signal is not None:
                notes += [f"INPUT = {name} {signal}", f"PROVEN = {name}"]
    notes += [f"Z_PLACE = {lock.measured}", *_probe_notes(profile, last_tools)]
    # SAFETY: They come last and unchanged, so nothing here can undo them. In a file of their own
    # LinuxCNC names the right line if there is a mistake in them (ADR-0028).
    files = {generated.hal_path: hal}
    if custom_hal:
        files[directory / CUSTOM_HAL_FILE.name] = list(custom_hal)
    table = _render_tool_table()
    if tool_table is not None:
        table = tool_table.as_linuxcnc_file(deviating_tools)
    generated.ini_path.write_bytes(
        _render_ini(profile, [path.name for path in files], [*timing.ini_lines(), *notes]).encode()
    )
    for path, lines in files.items():
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    generated.tool_table_path.write_bytes(table.encode("utf-8"))
    (directory / BUFFER_FILE_NAME).write_text(_render_buffers(), encoding="ascii")
    return generated


def _render_buffers() -> str:
    """Beschreibe den gemeinsamen Speicher, über den die Prozesse von LinuxCNC sprechen.

    Alles wie in der mitgelieferten ``linuxcnc.nml``, nur ist der Platz für Meldungen größer.

    SAFETY: And without its ``TCP=5005``. With it LinuxCNC takes commands from everybody on the
    network, without a PIN and past every check of the service. In the trial a stranger moved the
    axes and started the spindle.
    """
    # Name, Größe, Nummer, Schlüssel, Art
    buffers = (
        ("emcCommand", 8192, 1, 1001, "queue confirm_write serial"),
        ("emcError", _MESSAGE_BUFFER_BYTES, 3, _MESSAGE_BUFFER_KEY, "queue"),
        ("emcStatus", 20480, 2, 1002, ""),
        ("toolCmd", 1024, 4, 1004, ""),
        ("toolSts", 1024, 5, 1005, ""),
    )
    # Prozess, Rechte je Puffer, Server, Frist in Sekunden, Verwalter, Nummer
    processes = (
        ("emc", {"emcCommand": "RW", "emcStatus": "W", "emcError": "W"}, "0 1.0 0 0"),
        ("emc", {"toolCmd": "W", "toolSts": "R"}, "0 1.0 0 0"),
        ("emcsvr", {"emcCommand": "W", "emcStatus": "R", "emcError": "R"}, "1 1.0 1 2"),
        ("emcsvr", {"toolCmd": "W", "toolSts": "R", "default": "RW"}, "1 1.0 1 2"),
        ("tool", {"emcError": "W", "toolCmd": "R", "toolSts": "W"}, "0 1.0 0 3"),
        ("xemc", {"emcCommand": "W", "emcStatus": "R", "emcError": "R"}, "0 10.0 0 10"),
    )
    lines = [
        "# Generated by XorianCNC. Changes are replaced on the next generation.",
        *(
            f"B {name} SHMEM localhost {size} 0 0 {number} 16 {key} {options}".rstrip()
            for name, size, number, key, options in buffers
        ),
        *(
            f"P {process} {buffer} LOCAL localhost {rights} {rest}"
            for process, buffers_of, rest in processes
            for buffer, rights in buffers_of.items()
        ),
    ]
    return "\n".join(lines) + "\n"


def _render_ini(profile: MachineProfile, hal_files: Sequence[str], notes: Sequence[str]) -> str:
    axes = list(profile.axes.values())
    maximum_velocity = max(axis.max_velocity_mm_min / 60.0 for axis in axes)
    maximum_acceleration = min(axis.max_accel_mm_s2 for axis in axes)
    default_velocity = min(maximum_velocity, 10.0)

    lines = [
        "# Generated by XorianCNC. Changes are replaced on the next generation.",
        "[EMC]",
        "VERSION = 1.1",
        f"MACHINE = {profile.machine_name}",
        "DEBUG = 0",
        f"NML_FILE = {BUFFER_FILE_NAME}",
        "",
        "[DISPLAY]",
        "# LinuxCNC starts this program last and shuts down as soon as it ends (ADR-0023).",
        f"DISPLAY = ./{MACHINE_PROCESS_LAUNCHER}",
        "CYCLE_TIME = 0.100",
        "POSITION_OFFSET = RELATIVE",
        "POSITION_FEEDBACK = ACTUAL",
        "MAX_FEED_OVERRIDE = 2.0",
        "MAX_SPINDLE_OVERRIDE = 2.0",
        "PROGRAM_PREFIX = .",
        "",
        "[TASK]",
        "TASK = milltask",
        "CYCLE_TIME = 0.010",
        "",
        "[RS274NGC]",
        f"PARAMETER_FILE = {PARAMETER_DIRECTORY}/{PARAMETER_FILE_NAME}",
        "",
        "[EMCMOT]",
        "EMCMOT = motmod",
        "COMM_TIMEOUT = 1.0",
        "BASE_PERIOD = 0",
        "SERVO_PERIOD = 1000000",
        "",
        "[EMCIO]",
        "EMCIO = io",
        "# io polls the E-stop chain. After an E-stop milltask waits for it several times.",
        "CYCLE_TIME = 0.010",
        "TOOL_TABLE = xoriancnc.tbl",
        "# SAFETY: Before every tool change Z moves to machine zero. The profile guarantees that",
        "# this is the top (ADR-0027).",
        "TOOL_CHANGE_QUILL_UP = 1",
        "",
        "[HAL]",
        *([] if profile.has_card else ["HALFILE = LIB:basic_sim.tcl -no_use_hal_manualtoolchange"]),
        *(f"HALFILE = {name}" for name in hal_files),
        "",
        "[TRAJ]",
        "COORDINATES = XYZ",
        "SPINDLES = 1",
        "LINEAR_UNITS = mm",
        "ANGULAR_UNITS = degree",
        f"DEFAULT_LINEAR_VELOCITY = {number_text(default_velocity)}",
        f"MAX_LINEAR_VELOCITY = {number_text(maximum_velocity)}",
        f"DEFAULT_LINEAR_ACCELERATION = {number_text(maximum_acceleration)}",
        f"MAX_LINEAR_ACCELERATION = {number_text(maximum_acceleration)}",
        *(
            [
                "# SAFETY: At a contact LinuxCNC would stop a jog without any ramp. The realtime",
                "# part does it with one (ADR-0031).",
                "NO_PROBE_JOG_ERROR = 1",
            ]
            if profile.probe is not None or profile.toolsetter is not None
            else []
        ),
        "",
        "[KINS]",
        "KINEMATICS = trivkins coordinates=XYZ",
        "JOINTS = 3",
        "",
        "[SPINDLE_0]",
        f"MIN_FORWARD_VELOCITY = {number_text(_slowest_speed(profile))}",
        f"MAX_FORWARD_VELOCITY = {number_text(profile.spindle.rpm_max)}",
    ]

    lines += [
        "",
        "[XORIAN]",
        "# For the machine process: how the release chain works, and which inputs there are.",
        *notes,
        "# This speed counts after every run. Nobody shall start the spindle with an old one.",
        f"RESTING_SPEED = {number_text(_resting_speed(profile))}",
    ]
    for index, (axis_name, axis) in enumerate(profile.axes.items()):
        velocity = axis.max_velocity_mm_min / 60.0
        limits = (
            f"MIN_LIMIT = {number_text(axis.travel_min_mm - LIMIT_MARGIN_MM)}",
            f"MAX_LIMIT = {number_text(axis.travel_max_mm + LIMIT_MARGIN_MM)}",
        )
        motion = (
            f"MAX_VELOCITY = {number_text(velocity)}",
            f"MAX_ACCELERATION = {number_text(axis.max_accel_mm_s2)}",
        )
        lines += [
            "",
            f"[AXIS_{axis_name.upper()}]",
            *motion,
            *limits,
            "",
            f"[JOINT_{index}]",
            "TYPE = LINEAR",
            *motion,
            "BACKLASH = 0",
            *limits,
            "# What the card reports is up to a few cycles old. A fast axis is that much ahead.",
            f"FERROR = {number_text(max(1.0, 0.004 * velocity))}",
            "MIN_FERROR = 0.25",
            *_homing_lines(axis),
        ]

    return "\n".join(lines) + "\n"


def _probe_notes(profile: MachineProfile, last_tools: Collection[int]) -> list[str]:
    """Sag dem Maschinenprozess, welches Werkzeug der Taster ist und wie schnell es mit ihm geht."""
    probe = profile.probe
    if probe is None:
        return []
    slowest = min(axis.max_accel_mm_s2 for axis in profile.axes.values())
    fastest = math.floor(fastest_within(probe.overtravel_mm, slowest))
    return [
        f"PROBE_TOOL = {probe.tool}",
        "# SAFETY: Jogged faster into a part, the axis would stop too late for this probe.",
        f"PROBE_JOG = {fastest}",
        *(f"LAST_TOOL = {number}" for number in last_tools),
    ]


def _simulator_lock(profile: MachineProfile) -> ZLock:
    """Nenne die Signale von ``basic_sim.tcl``, zwischen die sie gehört."""
    joint = list(profile.axes).index("z")
    return ZLock(joint, f"J{joint}:pos-cmd", f"J{joint}:pos-fb", "sample:enable")


def _simulator_hal(
    profile: MachineProfile, timing: Timing, part: SimulatedPart, lock: ZLock
) -> list[str]:
    way = ProbeSignal(part.probe, part.toolsetter)
    for_the_spindle = [WHILE_Z_IS_FREE, *way.spindle_conditions]
    gates = {
        **release_chain.gates(spindle_conditions=for_the_spindle),
        **_TOOL_GATES,
        **FEED_GATES,
        **part.gates,
        **way.gates(),
        **lock.gates,
    }
    lines = [
        "# Generated by XorianCNC. Loaded after LIB:basic_sim.tcl.",
        "# Position the simulated home switches from the profile's travel and direction.",
    ]
    for index, axis in enumerate(profile.axes.values()):
        if isinstance(axis.homing, SwitchHoming):
            home_offset, _ = _home_values(axis)
            lines += [
                f"setp J{index}_switch.home-pos {number_text(home_offset)}",
                f"setp J{index}_switch.hysteresis {number_text(axis.homing.backoff_mm / 10.0)}",
            ]
    return [
        *lines,
        "",
        *release_chain.load_lines(way.pulses()),
        release_chain.logic_line(gates),
        _TOOL_MEMORY,
        *release_chain.function_lines(),
        # basic_sim.tcl already connects motion.motion-enabled to this signal.
        *release_chain.wiring_lines(
            "sample:enable",
            timing,
            spindle_conditions=for_the_spindle,
            jog_stop=way.jog_stop,
        ),
        "",
        "# basic_sim.tcl lets the feed wait for a spindle that is switched off as well.",
        "unlinkp spindle.0.at-speed",
        *feed_wiring_lines("spindle-at-speed"),
        *(f"addf {name} servo-thread" for name in FEED_GATES),
        "",
        "# basic_sim.tcl confirms every tool change by itself. The operator has to do that.",
        "unlinkp iocontrol.0.tool-change",
        "unlinkp iocontrol.0.tool-changed",
        *_tool_change_wiring_lines(),
        "",
        *release_chain.part_lines(lock.parts, part.parts),
        *part.lines(),
        *way.loads(),
        *way.functions(),
        *way.wires(),
        "",
        "# basic_sim.tcl connects the axis directly. The lock has to come in between.",
        f"unlinkp J{lock.joint}_pid.command",
        f"unlinkp joint.{lock.joint}.motor-pos-fb",
        "# Third in the thread, behind motion-controller. Otherwise Z would lag behind X and Y.",
        f"addf {lock.to_drive} servo-thread 3",
        *(f"addf {name} servo-thread" for name in (*lock.decides, lock.to_linuxcnc)),
        *lock.wires(f"J{lock.joint}_pid.command"),
    ]


def _tool_change_wiring_lines() -> list[str]:
    """Verdrahte den Werkzeugwechsel mit dem Maschinenprozess, siehe ``core.machine.pins``.

    SAFETY: LinuxCNC takes a standing confirmation for the next tool change as well, and between
    two of them it withdraws its request for only 50 ms. So the realtime part forgets the
    confirmation the moment LinuxCNC has taken it, whatever the machine process is doing.
    """
    return [
        "# One confirmation counts for one tool change: LinuxCNC's own request clears it.",
        "addf xorian-no-tool-change servo-thread",
        "addf xorian-tool servo-thread",
        "net xorian-tool-change iocontrol.0.tool-change => xorian-no-tool-change.in-00",
        "net xorian-tool-idle xorian-no-tool-change.nand => xorian-tool.reset",
        "setp xorian-tool.data true",
        "newsig xorian-tool-confirm bit",
        "net xorian-tool-confirm => xorian-tool.clk",
        "net xorian-tool-changed xorian-tool.out => iocontrol.0.tool-changed",
        "net xorian-tool-number iocontrol.0.tool-prep-number",
    ]


def _render_tool_table() -> str:
    return "# Generated tool table for the XorianCNC simulator.\nT1 P1 Z0 D0 ; Simulator tool\n"


def _home_values(axis: AxisProfile) -> tuple[float, float]:
    """Nenne die Lage des Schaltpunkts und die, an der die Achse danach steht."""
    homing = axis.homing
    if isinstance(homing, ManualHoming):
        return homing.at_mm, homing.at_mm
    if homing.direction == "minus":
        return axis.travel_min_mm - homing.backoff_mm, axis.travel_min_mm
    return axis.travel_max_mm + homing.backoff_mm, axis.travel_max_mm


def _slowest_speed(profile: MachineProfile) -> float:
    """Nenne die kleinste Drehzahl, die LinuxCNC der Spindel gibt.

    SAFETY: Behind a relay there is only one, whatever S says. With a small S the feed would begin
    long before the spindle has run up (B-197).
    """
    spindle = profile.spindle
    return spindle.rpm_max if spindle.output == "on_off" else spindle.rpm_min


def _resting_speed(profile: MachineProfile) -> float:
    """Nenne die Drehzahl, die nach jedem Lauf gilt.

    SAFETY: None. Otherwise a single „M3“ would start the spindle as fast as for the cutter before
    (B-225). Behind a relay S changes nothing, and asking for it would only lock good programs.
    """
    spindle = profile.spindle
    return spindle.rpm_max if spindle.output == "on_off" else 0.0


def _homing_lines(axis: AxisProfile) -> list[str]:
    """Beschreibe die Referenzfahrt eines Gelenks.

    SAFETY: ``HOME_IGNORE_LIMITS`` stays off. If a reference switch never trips, the limit switch
    behind it stops the axis (B-08). Where both are one, the realtime part looks past it only while
    this axis is homing, see ``core.mesa_hal``.

    SAFETY: An axis without a switch has no ``HOME_SEQUENCE``. After a stop LinuxCNC goes on to the
    next number, and she would count as referenced although nobody wanted that any more. The machine
    process references her itself, after all the others.
    """
    homing = axis.homing
    home_offset, home_position = _home_values(axis)
    velocity, sequence = 0.0, []
    if isinstance(homing, SwitchHoming):
        velocity, sequence = homing.velocity_mm_min / 60.0, [f"HOME_SEQUENCE = {homing.sequence}"]
        velocity = -velocity if homing.direction == "minus" else velocity
    return [
        f"HOME = {number_text(home_position)}",
        f"HOME_OFFSET = {number_text(home_offset)}",
        "# Without a velocity LinuxCNC takes the axis for referenced where she stands."
        if not velocity
        else "# The second pass measures the switch again, four times slower.",
        f"HOME_SEARCH_VEL = {number_text(velocity)}",
        f"HOME_LATCH_VEL = {number_text(velocity / 4.0)}",
        "HOME_USE_INDEX = NO",
        "HOME_IGNORE_LIMITS = NO",
        *sequence,
        "# Without power an axis can be moved or sink. Step and direction have no feedback,",
        "# so the reference is void after every switching off (E8, ADR-0025).",
        "VOLATILE_HOME = 1",
    ]
