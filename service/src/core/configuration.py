"""Generator für INI, HAL und Werkzeugtabelle aus einem Maschinenprofil.

Er schreibt nur Dateien. LinuxCNC startet er nicht, und Hardware spricht er nicht an.
"""
# ruff: noqa: E501

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from config.profile import AxisProfile, InputSignal, MachineProfile, ServoDrive, StepDirDrive
from core.errors import SimulatorRuntimeError
from core.machine import release_chain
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


@dataclass(frozen=True)
class GeneratedSimulatorConfiguration:
    """Pfade und sichtbare Hinweise einer deterministisch generierten Konfiguration."""

    runtime_directory: Path
    ini_path: Path
    hal_path: Path
    tool_table_path: Path
    warnings: tuple[str, ...] = ()


def default_runtime_directory(profile: MachineProfile) -> Path:
    """Gib das vorgeschriebene Laufzeitverzeichnis eines Profils zurück."""
    return Path.home() / ".xoriancnc" / "runtime" / profile.runtime_name


def generate_simulator_configuration(
    profile: MachineProfile,
    runtime_directory: Path,
    tool_table: ToolTableSnapshot | None = None,
    custom_hal: Sequence[str] = (),
) -> GeneratedSimulatorConfiguration:
    """Erzeuge eine byte-deterministische INI-, HAL- und Werkzeugtabellen-Datei."""
    if profile.controller_type != "sim":
        message = "The simulator generator requires controller.type = 'sim'."
        raise SimulatorRuntimeError(message)
    if profile.spindle.control != "sim":
        message = "The simulator generator requires spindle.control = 'sim'."
        raise SimulatorRuntimeError(message)

    output_directory = runtime_directory.expanduser().resolve()
    output_directory.mkdir(parents=True, exist_ok=True)
    ini_path = output_directory / "xoriancnc.ini"
    hal_path = output_directory / "xoriancnc.hal"
    tool_table_path = output_directory / "xoriancnc.tbl"

    ini_path.write_bytes(_render_ini(profile).encode("utf-8"))
    hal_path.write_bytes(_render_hal(profile, custom_hal).encode("utf-8"))
    rendered_tool_table = (
        tool_table.as_linuxcnc_file() if tool_table is not None else _render_tool_table()
    )
    tool_table_path.write_bytes(rendered_tool_table.encode("utf-8"))
    (output_directory / BUFFER_FILE_NAME).write_text(_render_buffers(), encoding="ascii")

    return GeneratedSimulatorConfiguration(
        runtime_directory=output_directory,
        ini_path=ini_path,
        hal_path=hal_path,
        tool_table_path=tool_table_path,
    )


def generate_machine_configuration(
    profile: MachineProfile,
    runtime_directory: Path,
    tool_table: ToolTableSnapshot | None = None,
    custom_hal: Sequence[str] = (),
) -> GeneratedSimulatorConfiguration:
    """Erzeuge die Konfiguration für den im Profil geschlossenen Controller."""
    if profile.controller_type == "sim":
        return generate_simulator_configuration(profile, runtime_directory, tool_table, custom_hal)
    if profile.controller_type == "mesa":
        return generate_mesa_configuration(profile, runtime_directory, tool_table, custom_hal)
    message = f"Unsupported controller.type: {profile.controller_type!r}."
    raise SimulatorRuntimeError(message)


def generate_mesa_configuration(
    profile: MachineProfile,
    runtime_directory: Path,
    tool_table: ToolTableSnapshot | None = None,
    custom_hal: Sequence[str] = (),
) -> GeneratedSimulatorConfiguration:
    """Erzeuge HostMot2-Dateien, ohne Hardware zu starten oder zu prüfen."""
    if profile.controller_type != "mesa":
        message = "The Mesa generator requires controller.type = 'mesa'."
        raise SimulatorRuntimeError(message)
    if profile.controller_board is None or profile.controller_ip is None:
        message = "Mesa profile is missing controller board or IP after validation."
        raise SimulatorRuntimeError(message)
    if profile.estop_feedback is None or profile.spindle.analog is None:
        message = "Mesa profile is missing required E-stop feedback or analog spindle mapping."
        raise SimulatorRuntimeError(message)

    output_directory = runtime_directory.expanduser().resolve()
    output_directory.mkdir(parents=True, exist_ok=True)
    ini_path = output_directory / "xoriancnc.ini"
    hal_path = output_directory / "xoriancnc.hal"
    tool_table_path = output_directory / "xoriancnc.tbl"
    warnings = mesa_warnings(profile)

    ini_path.write_bytes(_render_mesa_ini(profile).encode("utf-8"))
    hal_path.write_bytes(_render_mesa_hal(profile, warnings, custom_hal).encode("utf-8"))
    rendered_tool_table = (
        tool_table.as_linuxcnc_file() if tool_table is not None else _render_tool_table()
    )
    tool_table_path.write_bytes(rendered_tool_table.encode("utf-8"))
    (output_directory / BUFFER_FILE_NAME).write_text(_render_buffers(), encoding="ascii")
    return GeneratedSimulatorConfiguration(
        runtime_directory=output_directory,
        ini_path=ini_path,
        hal_path=hal_path,
        tool_table_path=tool_table_path,
        warnings=warnings,
    )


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


def _render_ini(profile: MachineProfile, *, simulator: bool = True) -> str:
    axes = [profile.axes[axis_name] for axis_name in ("x", "y", "z")]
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
        *(["HALFILE = LIB:basic_sim.tcl -no_use_hal_manualtoolchange"] if simulator else []),
        "HALFILE = xoriancnc.hal",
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
        "",
        "[KINS]",
        "KINEMATICS = trivkins coordinates=XYZ",
        "JOINTS = 3",
        "",
        "[SPINDLE_0]",
        f"MIN_FORWARD_VELOCITY = {number_text(profile.spindle.rpm_min)}",
        f"MAX_FORWARD_VELOCITY = {number_text(profile.spindle.rpm_max)}",
    ]

    for index, axis_name in enumerate(("x", "y", "z")):
        axis = profile.axes[axis_name]
        home_offset, home_position = _home_values(axis)
        search_velocity = _signed_homing_velocity(axis)
        latch_velocity = search_velocity / 4.0
        limits = (
            f"MIN_LIMIT = {number_text(axis.travel_min_mm - LIMIT_MARGIN_MM)}",
            f"MAX_LIMIT = {number_text(axis.travel_max_mm + LIMIT_MARGIN_MM)}",
        )
        lines.extend(
            [
                "",
                f"[AXIS_{axis_name.upper()}]",
                f"MAX_VELOCITY = {number_text(axis.max_velocity_mm_min / 60.0)}",
                f"MAX_ACCELERATION = {number_text(axis.max_accel_mm_s2)}",
                *limits,
                "",
                f"[JOINT_{index}]",
                "TYPE = LINEAR",
                f"HOME = {number_text(home_position)}",
                f"MAX_VELOCITY = {number_text(axis.max_velocity_mm_min / 60.0)}",
                f"MAX_ACCELERATION = {number_text(axis.max_accel_mm_s2)}",
                "BACKLASH = 0",
                "INPUT_SCALE = 1",
                "OUTPUT_SCALE = 1",
                *limits,
                "FERROR = 1",
                "MIN_FERROR = 0.25",
                f"HOME_OFFSET = {number_text(home_offset)}",
                f"HOME_SEARCH_VEL = {number_text(search_velocity)}",
                f"HOME_LATCH_VEL = {number_text(latch_velocity)}",
                "HOME_USE_INDEX = NO",
                "HOME_IGNORE_LIMITS = YES",
                f"HOME_SEQUENCE = {axis.homing.sequence}",
                "# Without power an axis can be moved or sink. Step and direction have no feedback,",
                "# so the reference is void after every switching off (E8, ADR-0025).",
                "VOLATILE_HOME = 1",
            ]
        )

    return "\n".join(lines) + "\n"


def _render_mesa_ini(profile: MachineProfile) -> str:
    """Mesa benötigt keinen Simulator-HAL-Vorlauf, sonst dieselbe Kinematik."""
    return _render_ini(profile, simulator=False)


def _render_hal(profile: MachineProfile, custom_hal: Sequence[str]) -> str:
    lines = [
        "# Generated by XorianCNC. Loaded after LIB:basic_sim.tcl.",
        "# Position the simulated home switches from the profile's travel and direction.",
    ]
    for index, axis_name in enumerate(("x", "y", "z")):
        axis = profile.axes[axis_name]
        home_offset, _ = _home_values(axis)
        hysteresis = _home_hysteresis(axis)
        lines.extend(
            [
                f"setp J{index}_switch.home-pos {number_text(home_offset)}",
                f"setp J{index}_switch.hysteresis {number_text(hysteresis)}",
            ]
        )

    lines.extend(
        [
            "",
            *release_chain.load_lines(),
            *_tool_change_load_lines(),
            *release_chain.function_lines(),
            # basic_sim.tcl already connects motion.motion-enabled to this signal.
            *release_chain.wiring_lines("sample:enable"),
            "",
            "# basic_sim.tcl confirms every tool change by itself. The operator has to do that.",
            "unlinkp iocontrol.0.tool-change",
            "unlinkp iocontrol.0.tool-changed",
            *_tool_change_wiring_lines(),
        ]
    )

    return "\n".join([*lines, *_custom_lines(custom_hal)]) + "\n"


def _custom_lines(custom_hal: Sequence[str]) -> list[str]:
    """Stelle die eigenen Zeilen der Maschine hinter alles, was hier entsteht (ADR-0028)."""
    return ["", "# The machine's own lines follow unchanged.", *custom_hal] if custom_hal else []


def _render_mesa_hal(
    profile: MachineProfile, warnings: tuple[str, ...], custom_hal: Sequence[str]
) -> str:
    """Rendere die geschlossene HostMot2-Verdrahtung eines Mesa-Profils."""
    board = profile.controller_board
    ip = profile.controller_ip
    estop = profile.estop_feedback
    spindle = profile.spindle.analog
    if board is None or ip is None or estop is None or spindle is None:
        raise SimulatorRuntimeError("Mesa profile is incomplete after validation.")

    stepgens = [
        axis.drive for axis in profile.axes.values() if isinstance(axis.drive, StepDirDrive)
    ]
    servos = [axis.drive for axis in profile.axes.values() if isinstance(axis.drive, ServoDrive)]
    config_parts = [
        f"num_stepgens={len(stepgens)}",
        f"num_encoders={len(servos)}",
        f"num_pwmgens={len(servos) + 1}",
    ]
    prefix = f"hm2_{board}.0"
    lines = [
        "# Generated by XorianCNC from the complete Mesa profile.",
        "# This file describes configuration only; it does not prove hardware safety.",
        f'loadrt hm2_eth board_ip={ip} config="{" ".join(config_parts)}"',
        *release_chain.load_lines(),
        *_tool_change_load_lines(),
    ]
    if servos:
        lines.append(
            "loadrt pid names=" + ",".join(f"{axis}_pid" for axis in _servo_axis_names(profile))
        )
    lines.extend(
        [
            f"addf {prefix}.read servo-thread",
            "addf motion-command-handler servo-thread",
            "addf motion-controller servo-thread",
            *release_chain.function_lines(),
        ]
    )
    if servos:
        lines.extend(
            f"addf {axis}_pid.do-pid-calcs servo-thread" for axis in _servo_axis_names(profile)
        )
    lines.append(f"addf {prefix}.write servo-thread")

    lines.extend(
        ["", *release_chain.wiring_lines("xorian-axes-enabled motion.motion-enabled")],
    )

    lines.extend(
        [
            "",
            "# There is nothing to prepare for a manual tool change.",
            "net xorian-tool-prepare iocontrol.0.tool-prepare => iocontrol.0.tool-prepared",
            *_tool_change_wiring_lines(),
        ]
    )

    for warning in warnings:
        lines.append(f"# WARNING: {warning}")

    for index, axis_name in enumerate(("x", "y", "z")):
        axis = profile.axes[axis_name]
        drive = axis.drive
        if isinstance(drive, StepDirDrive):
            channel = _channel(drive.channel)
            lines.extend(
                [
                    "",
                    f"# {axis_name.upper()}: step/dir mapping GPIO {drive.step_gpio}/{drive.dir_gpio}",
                    f"setp {prefix}.stepgen.{channel}.position-scale {number_text(drive.position_scale)}",
                    f"setp {_gpio_parameter(prefix, drive.step_gpio, 'is_output')} true",
                    f"setp {_gpio_parameter(prefix, drive.dir_gpio, 'is_output')} true",
                    f"setp {_gpio_parameter(prefix, drive.step_gpio, 'invert_output')} {_hal_boolean(drive.invert_step)}",
                    f"setp {_gpio_parameter(prefix, drive.dir_gpio, 'invert_output')} {_hal_boolean(drive.invert_dir)}",
                    f"net {axis_name}-position-command joint.{index}.motor-pos-cmd => {prefix}.stepgen.{channel}.position-cmd",
                    f"net {axis_name}-position-feedback {prefix}.stepgen.{channel}.position-fb => joint.{index}.motor-pos-fb",
                    f"net {axis_name}-enable joint.{index}.amp-enable-out => {prefix}.stepgen.{channel}.enable",
                ]
            )
        elif isinstance(drive, ServoDrive):
            encoder = _channel(drive.encoder_channel)
            pwm = _channel(drive.pwm_channel)
            enable_pin = gpio_pin(prefix, drive.enable_gpio, "out")
            pid = drive.pid
            lines.extend(
                [
                    "",
                    f"# {axis_name.upper()}: servo mapping encoder {drive.encoder_channel}, PWM {drive.pwm_channel}",
                    f"setp {prefix}.encoder.{encoder}.position-scale {number_text(drive.position_scale)}",
                    f"setp {_gpio_parameter(prefix, drive.enable_gpio, 'is_output')} true",
                    f"setp {_gpio_parameter(prefix, drive.enable_gpio, 'invert_output')} {_hal_boolean(drive.invert_enable)}",
                    f"setp {axis_name}_pid.Pgain {number_text(pid.p)}",
                    f"setp {axis_name}_pid.Igain {number_text(pid.i)}",
                    f"setp {axis_name}_pid.Dgain {number_text(pid.d)}",
                    f"setp {axis_name}_pid.FF0 {number_text(pid.ff0)}",
                    f"setp {axis_name}_pid.deadband {number_text(pid.deadband)}",
                    f"setp {axis_name}_pid.maxoutput {number_text(pid.max_output)}",
                    f"net {axis_name}-position-command joint.{index}.motor-pos-cmd => {axis_name}_pid.command",
                    f"net {axis_name}-position-feedback {prefix}.encoder.{encoder}.position => {axis_name}_pid.feedback joint.{index}.motor-pos-fb",
                    f"net {axis_name}-servo-output {axis_name}_pid.output => {prefix}.pwmgen.{pwm}.value",
                    f"net {axis_name}-enable joint.{index}.amp-enable-out => {prefix}.pwmgen.{pwm}.enable {enable_pin}",
                ]
            )
        else:
            raise SimulatorRuntimeError(f"Mesa axis {axis_name} has no drive after validation.")
        _append_limit_wiring(lines, prefix, axis_name, index, axis.limits or {})

    estop_source = input_pin(prefix, estop)
    lines.extend(
        [
            "",
            "# Hardware E-stop feedback is input-only; no output can bypass this chain.",
            f"net estop-feedback {estop_source} => iocontrol.0.emc-enable-in",
            "",
            "# Analog spindle setpoint. Its enable outputs follow the release chain.",
            f"setp {prefix}.pwmgen.{_channel(spindle.pwm_channel)}.scale {number_text(profile.spindle.rpm_max)}",
            f"setp {_gpio_parameter(prefix, spindle.enable_gpio, 'is_output')} true",
            f"setp {_gpio_parameter(prefix, spindle.enable_gpio, 'invert_output')} {_hal_boolean(spindle.invert_enable)}",
            f"net spindle-speed spindle.0.speed-out => {prefix}.pwmgen.{_channel(spindle.pwm_channel)}.value",
            f"net xorian-spindle-enable => {prefix}.pwmgen.{_channel(spindle.pwm_channel)}.enable {gpio_pin(prefix, spindle.enable_gpio, 'out')}",
        ]
    )
    probe = profile.probe
    if probe is not None:
        lines.extend(
            [
                "",
                "# Probe input is observation-only until a service-owned G38 cycle is active.",
                f"net probe-input {input_pin(prefix, probe.input)} => motion.probe-input",
            ]
        )
    return "\n".join([*lines, *_custom_lines(custom_hal)]) + "\n"


def _tool_change_load_lines() -> list[str]:
    """Lade den Speicher für die Werkzeugbestätigung und alle logischen Glieder."""
    # 0x801: ein Eingang, umgekehrt.
    gates = {**release_chain.GATES, "xorian-no-tool-change": 0x801}
    personalities = ",".join(f"{personality:#x}" for personality in gates.values())
    return [
        f"loadrt logic names={','.join(gates)} personality={personalities}",
        "loadrt flipflop names=xorian-tool",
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


def _append_limit_wiring(
    lines: list[str], prefix: str, axis_name: str, index: int, limits: Mapping[str, InputSignal]
) -> None:
    targets = {"min": "neg-lim-sw-in", "max": "pos-lim-sw-in", "home": "home-sw-in"}
    for limit_name in ("min", "max", "home"):
        signal_value = limits.get(limit_name)
        if signal_value is None:
            continue
        lines.append(
            f"net {axis_name}-{limit_name}-switch {input_pin(prefix, signal_value)} => joint.{index}.{targets[limit_name]}"
        )


def mesa_warnings(profile: MachineProfile) -> tuple[str, ...]:
    """Nenne, was einem Mesa-Profil für den Betrieb noch fehlt."""
    warnings = {
        "home": "Kein Referenzschalter im Profil: {axes}. Ohne ihn gibt es keine Referenzfahrt.",
        "min": "Kein Endschalter im Profil, Richtung minus: {axes}.",
        "max": "Kein Endschalter im Profil, Richtung plus: {axes}.",
    }
    missing = {
        name: [
            axis_name.upper()
            for axis_name in profile.axes
            if lacks_switch(profile, axis_name, name)
        ]
        for name in warnings
    }
    return tuple(
        text.format(axes=", ".join(missing[name]))
        for name, text in warnings.items()
        if missing[name]
    )


def lacks_switch(profile: MachineProfile, axis_name: str, switch: str) -> bool:
    """Melde, ob der Achse einer Karte dieser Schalter (``min``, ``max``, ``home``) fehlt."""
    is_wired = switch in (profile.axes[axis_name].limits or {})
    return profile.controller_type == "mesa" and not is_wired


def _servo_axis_names(profile: MachineProfile) -> tuple[str, ...]:
    return tuple(
        axis_name for axis_name, axis in profile.axes.items() if isinstance(axis.drive, ServoDrive)
    )


def _channel(value: int) -> str:
    return f"{value:02d}"


def gpio_pin(prefix: str, gpio: int, direction: str) -> str:
    """Baue den HAL-Namen eines Ein- oder Ausgangs der Karte."""
    return f"{prefix}.gpio.{gpio:03d}.{direction}"


def _gpio_parameter(prefix: str, gpio: int, name: str) -> str:
    return f"{prefix}.gpio.{gpio:03d}.{name}"


def input_pin(prefix: str, signal_value: InputSignal) -> str:
    """Baue den HAL-Namen eines Eingangs. Einen invertierten liefert die Karte als ``in-not``."""
    suffix = "in-not" if signal_value.invert else "in"
    return gpio_pin(prefix, signal_value.gpio, suffix)


def _hal_boolean(value: bool) -> str:
    return "true" if value else "false"


def mesa_prefix(profile: MachineProfile) -> str:
    """Nenne den Anfang aller HAL-Namen der Karte, etwa ``hm2_7i95.0``."""
    if profile.controller_board is None:
        raise SimulatorRuntimeError("Mesa profile has no board after validation.")
    return f"hm2_{profile.controller_board}.0"


def _render_tool_table() -> str:
    return "# Generated tool table for the XorianCNC simulator.\nT1 P1 Z0 D0 ; Simulator tool\n"


def _home_values(axis: AxisProfile) -> tuple[float, float]:
    margin = min(1.0, (axis.travel_max_mm - axis.travel_min_mm) / 20.0)
    if axis.homing.direction == "minus":
        return axis.travel_min_mm - margin, axis.travel_min_mm
    return axis.travel_max_mm + margin, axis.travel_max_mm


def _home_hysteresis(axis: AxisProfile) -> float:
    margin = min(1.0, (axis.travel_max_mm - axis.travel_min_mm) / 20.0)
    return min(0.1, margin / 2.0)


def _signed_homing_velocity(axis: AxisProfile) -> float:
    velocity = axis.homing.velocity_mm_min / 60.0
    return -velocity if axis.homing.direction == "minus" else velocity


def number_text(value: float) -> str:
    """Schreibe eine Zahl so, dass INI, HAL und G-Code sie ohne Verlust lesen."""
    return format(value, ".15g")
