"""Laden und Validieren der TOML-Maschinenprofile."""
# ruff: noqa: E501

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from api.schemas import ApiSchemaValidator, SchemaValidationError


class ProfileValidationError(ValueError):
    """Das Maschinenprofil verletzt Schema- oder Konsistenzregeln."""


@dataclass(frozen=True)
class HomingProfile:
    """Referenzfahrt-Parameter einer Achse."""

    sequence: int
    direction: str
    velocity_mm_min: float


@dataclass(frozen=True)
class InputSignal:
    """Explizit zugeordneter Mesa-Eingang mit dokumentierter Polarität."""

    gpio: int
    invert: bool


@dataclass(frozen=True)
class StepDirDrive:
    """HostMot2-Stepgen und die zugehörigen externen Step/Dir-Pins."""

    channel: int
    position_scale: float
    step_gpio: int
    dir_gpio: int
    invert_step: bool
    invert_dir: bool


@dataclass(frozen=True)
class PidSettings:
    """Explizite PID-Werte für einen Servoachsenantrieb."""

    p: float
    i: float
    d: float
    ff0: float
    deadband: float
    max_output: float


@dataclass(frozen=True)
class ServoDrive:
    """Encoder-/PWM-Servoachse samt erforderlicher PID-Parameter."""

    encoder_channel: int
    pwm_channel: int
    position_scale: float
    enable_gpio: int
    invert_enable: bool
    pid: PidSettings


@dataclass(frozen=True)
class AxisProfile:
    """Verfahrweg, Dynamik, Referenzfahrt und optionale Mesa-Verdrahtung."""

    travel_min_mm: float
    travel_max_mm: float
    max_velocity_mm_min: float
    max_accel_mm_s2: float
    homing: HomingProfile
    drive: StepDirDrive | ServoDrive | None = None
    limits: dict[str, InputSignal] | None = None


@dataclass(frozen=True)
class AnalogSpindle:
    """PWM- und Freigabezuordnung für den analogen Spindelsollwert."""

    pwm_channel: int
    enable_gpio: int
    invert_enable: bool


@dataclass(frozen=True)
class ModbusRegister:
    """Profildefinierte Dekodierung eines Modbus-Holding-Registers."""

    address: int
    data_type: str
    scale: float
    unit: str
    byte_order: str
    word_order: str


@dataclass(frozen=True)
class ModbusProfile:
    """Reine Leseverbindung und Registerkarte der Spindeltelemetrie."""

    transport: str
    device: str | None
    baudrate: int | None
    parity: str | None
    slave_id: int | None
    timeout_ms: int
    poll_interval_ms: int
    failure_threshold: int
    registers: dict[str, ModbusRegister]
    fault_texts: dict[int, str]


@dataclass(frozen=True)
class SpindleProfile:
    """Konfiguration der Spindel."""

    control: str
    rpm_min: float
    rpm_max: float
    analog: AnalogSpindle | None = None
    modbus: ModbusProfile | None = None


@dataclass(frozen=True)
class ProgramProfile:
    """Expliziter Sicherheitsabstand für einen Probelauf."""

    dry_run_z_lift_mm: float


@dataclass(frozen=True)
class ProbeToolsetterProfile:
    """Fester Messtaster mit bekannten Maschinenkoordinaten und Referenzhöhe."""

    position_machine_mm: tuple[float, float, float]
    reference_height_mm: float


@dataclass(frozen=True)
class ProbeProfile:
    """Vollständig profilierte Bewegungs- und Signalparameter eines Tasters."""

    tip_diameter_mm: float
    input: InputSignal
    fast_feed_mm_min: float
    fine_feed_mm_min: float
    max_search_distance_mm: float
    retract_distance_mm: float
    toolsetter: ProbeToolsetterProfile | None = None
    simulation_trigger_position_mm: tuple[float, float, float] | None = None


@dataclass(frozen=True)
class MachineProfile:
    """Typisiertes, gegen den API-Vertrag validiertes Maschinenprofil."""

    source_path: Path
    runtime_name: str
    machine_name: str
    controller_type: str
    controller_board: str | None
    controller_ip: str | None
    axes: dict[str, AxisProfile]
    spindle: SpindleProfile
    program: ProgramProfile
    probe: ProbeProfile | None
    estop_feedback: InputSignal | None
    simulated_io: bool
    obstacle: str | None = None
    """Warum die Steuerung mit diesem Profil nicht startet. Dann stehen hier nur Platzhalter."""

    @property
    def connection_driver(self) -> str:
        """Kompatibler Name für ältere Service-Aufrufer (ADR-0015: controller)."""
        return self.controller_type


def load_profile(path: Path, schema_validator: ApiSchemaValidator | None = None) -> MachineProfile:
    """Lade ein TOML-Profil und validiere es gegen den API-Vertrag."""
    resolved_path = path.expanduser().resolve()
    try:
        raw_document = resolved_path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        message = f"Profile file not found: {resolved_path}"
        raise ProfileValidationError(message) from error
    except (OSError, UnicodeDecodeError) as error:
        raise ProfileValidationError(f"Profile {resolved_path} is unreadable: {error}") from error

    if "TODO" in raw_document:
        message = (
            f"Profile {resolved_path} is not ready: unresolved TODO placeholder found. "
            "Replace every TODO with a reviewed machine value before loading this profile."
        )
        raise ProfileValidationError(message)

    try:
        document: dict[str, Any] = tomllib.loads(raw_document)
    except tomllib.TOMLDecodeError as error:
        message = f"Profile {resolved_path} contains invalid TOML: {error}"
        raise ProfileValidationError(message) from error

    # Leer stand der Abschnitt in der alten Vorlage. Dann fehlt nichts.
    if document.pop("custom_hal", {}) not in ({}, {"lines": []}):
        # SAFETY: Its lines ran as commands, some of them with the rights of the system (B-37).
        # Leaving them out without a word would be dangerous, too.
        message = (
            f'Profile {resolved_path} is invalid:\n- $["custom_hal"]: Expected no such section, '
            "because own HAL lines belong into /etc/xoriancnc/custom.hal, which only root can "
            "change (ADR-0028); found one."
        )
        raise ProfileValidationError(message)

    validator = schema_validator or ApiSchemaValidator()
    try:
        validator.validate_profile(document)
    except SchemaValidationError as error:
        message = f"Profile {resolved_path} is invalid:\n{error}"
        raise ProfileValidationError(message) from error

    profile = _to_machine_profile(document, resolved_path)
    _validate_semantics(profile)
    return profile


def _to_machine_profile(document: dict[str, Any], source_path: Path) -> MachineProfile:
    machine = _as_mapping(document["machine"])
    controller = _as_mapping(document["controller"])
    raw_axes = _as_mapping(document["axes"])
    axes = {
        axis_name: _to_axis_profile(_as_mapping(raw_axes[axis_name]))
        for axis_name in ("x", "y", "z")
    }
    spindle_data = _as_mapping(document["spindle"])
    program_data = _as_mapping(document["program"])
    safety = _as_mapping(document["safety"]) if "safety" in document else None
    diagnostics = _as_mapping(document["diagnostics"]) if "diagnostics" in document else None
    probe = _to_probe_profile(_as_mapping(document["probe"])) if "probe" in document else None

    analog = (
        _to_analog_spindle(_as_mapping(spindle_data["analog"]))
        if "analog" in spindle_data
        else None
    )
    modbus = (
        _to_modbus_profile(_as_mapping(spindle_data["modbus"]))
        if "modbus" in spindle_data
        else None
    )
    return MachineProfile(
        source_path=source_path,
        runtime_name=source_path.stem,
        machine_name=_as_string(machine["name"]),
        controller_type=_as_string(controller["type"]),
        controller_board=_as_string(controller["board"]) if "board" in controller else None,
        controller_ip=_as_string(controller["ip"]) if "ip" in controller else None,
        axes=axes,
        spindle=SpindleProfile(
            control=_as_string(spindle_data["control"]),
            rpm_min=_as_number(spindle_data["rpm_min"]),
            rpm_max=_as_number(spindle_data["rpm_max"]),
            analog=analog,
            modbus=modbus,
        ),
        program=ProgramProfile(dry_run_z_lift_mm=_as_number(program_data["dry_run_z_lift_mm"])),
        probe=probe,
        estop_feedback=_to_input_signal(_as_mapping(safety["estop_feedback"])) if safety else None,
        simulated_io=_as_boolean(diagnostics["simulated_io"]) if diagnostics else False,
    )


def _to_axis_profile(raw_axis: dict[str, object]) -> AxisProfile:
    homing = _as_mapping(raw_axis["homing"])
    raw_limits = _as_mapping(raw_axis["limits"]) if "limits" in raw_axis else None
    limits = (
        {name: _to_input_signal(_as_mapping(value)) for name, value in raw_limits.items()}
        if raw_limits is not None
        else None
    )
    return AxisProfile(
        travel_min_mm=_as_number(raw_axis["travel_min_mm"]),
        travel_max_mm=_as_number(raw_axis["travel_max_mm"]),
        max_velocity_mm_min=_as_number(raw_axis["max_velocity_mm_min"]),
        max_accel_mm_s2=_as_number(raw_axis["max_accel_mm_s2"]),
        homing=HomingProfile(
            sequence=_as_integer(homing["sequence"]),
            direction=_as_string(homing["direction"]),
            velocity_mm_min=_as_number(homing["velocity_mm_min"]),
        ),
        drive=_to_drive(_as_mapping(raw_axis["drive"])) if "drive" in raw_axis else None,
        limits=limits,
    )


def _to_drive(raw_drive: dict[str, object]) -> StepDirDrive | ServoDrive:
    drive_type = _as_string(raw_drive["type"])
    if drive_type == "step_dir":
        return StepDirDrive(
            channel=_as_integer(raw_drive["channel"]),
            position_scale=_as_number(raw_drive["position_scale"]),
            step_gpio=_as_integer(raw_drive["step_gpio"]),
            dir_gpio=_as_integer(raw_drive["dir_gpio"]),
            invert_step=_as_boolean(raw_drive["invert_step"]),
            invert_dir=_as_boolean(raw_drive["invert_dir"]),
        )
    pid = _as_mapping(raw_drive["pid"])
    return ServoDrive(
        encoder_channel=_as_integer(raw_drive["encoder_channel"]),
        pwm_channel=_as_integer(raw_drive["pwm_channel"]),
        position_scale=_as_number(raw_drive["position_scale"]),
        enable_gpio=_as_integer(raw_drive["enable_gpio"]),
        invert_enable=_as_boolean(raw_drive["invert_enable"]),
        pid=PidSettings(
            p=_as_number(pid["p"]),
            i=_as_number(pid["i"]),
            d=_as_number(pid["d"]),
            ff0=_as_number(pid["ff0"]),
            deadband=_as_number(pid["deadband"]),
            max_output=_as_number(pid["max_output"]),
        ),
    )


def _to_input_signal(raw_signal: dict[str, object]) -> InputSignal:
    return InputSignal(
        gpio=_as_integer(raw_signal["gpio"]), invert=_as_boolean(raw_signal["invert"])
    )


def _to_probe_profile(raw_probe: dict[str, object]) -> ProbeProfile:
    """Überführe den bereits schema-validen Antastblock in feste Werte."""
    toolsetter = (
        _to_probe_toolsetter(_as_mapping(raw_probe["toolsetter"]))
        if "toolsetter" in raw_probe
        else None
    )
    simulation = _as_mapping(raw_probe["simulation"]) if "simulation" in raw_probe else None
    trigger = (
        _to_machine_position(_as_mapping(simulation["trigger_position_machine_mm"]))
        if simulation is not None
        else None
    )
    return ProbeProfile(
        tip_diameter_mm=_as_number(raw_probe["tip_diameter_mm"]),
        input=_to_input_signal(_as_mapping(raw_probe["input"])),
        fast_feed_mm_min=_as_number(raw_probe["fast_feed_mm_min"]),
        fine_feed_mm_min=_as_number(raw_probe["fine_feed_mm_min"]),
        max_search_distance_mm=_as_number(raw_probe["max_search_distance_mm"]),
        retract_distance_mm=_as_number(raw_probe["retract_distance_mm"]),
        toolsetter=toolsetter,
        simulation_trigger_position_mm=trigger,
    )


def _to_probe_toolsetter(raw_toolsetter: dict[str, object]) -> ProbeToolsetterProfile:
    return ProbeToolsetterProfile(
        position_machine_mm=_to_machine_position(
            _as_mapping(raw_toolsetter["position_machine_mm"])
        ),
        reference_height_mm=_as_number(raw_toolsetter["reference_height_mm"]),
    )


def _to_machine_position(raw_position: dict[str, object]) -> tuple[float, float, float]:
    return (
        _as_number(raw_position["x"]),
        _as_number(raw_position["y"]),
        _as_number(raw_position["z"]),
    )


def _to_analog_spindle(raw_analog: dict[str, object]) -> AnalogSpindle:
    return AnalogSpindle(
        pwm_channel=_as_integer(raw_analog["pwm_channel"]),
        enable_gpio=_as_integer(raw_analog["enable_gpio"]),
        invert_enable=_as_boolean(raw_analog["invert_enable"]),
    )


def _to_modbus_profile(raw_modbus: dict[str, object]) -> ModbusProfile:
    raw_registers = _as_mapping(raw_modbus["registers"])
    raw_fault_texts = _as_mapping(raw_modbus["fault_texts"])
    return ModbusProfile(
        transport=_as_string(raw_modbus["transport"]),
        device=_as_string(raw_modbus["device"]) if "device" in raw_modbus else None,
        baudrate=_as_integer(raw_modbus["baudrate"]) if "baudrate" in raw_modbus else None,
        parity=_as_string(raw_modbus["parity"]) if "parity" in raw_modbus else None,
        slave_id=_as_integer(raw_modbus["slave_id"]) if "slave_id" in raw_modbus else None,
        timeout_ms=_as_integer(raw_modbus["timeout_ms"]),
        poll_interval_ms=_as_integer(raw_modbus["poll_interval_ms"]),
        failure_threshold=_as_integer(raw_modbus["failure_threshold"]),
        registers={
            name: _to_modbus_register(_as_mapping(value)) for name, value in raw_registers.items()
        },
        fault_texts={int(key): _as_string(value) for key, value in raw_fault_texts.items()},
    )


def _to_modbus_register(raw_register: dict[str, object]) -> ModbusRegister:
    return ModbusRegister(
        address=_as_integer(raw_register["address"]),
        data_type=_as_string(raw_register["data_type"]),
        scale=_as_number(raw_register["scale"]),
        unit=_as_string(raw_register["unit"]),
        byte_order=_as_string(raw_register["byte_order"]),
        word_order=_as_string(raw_register["word_order"]),
    )


def _validate_semantics(profile: MachineProfile) -> None:
    errors: list[str] = []
    for axis_name, axis in profile.axes.items():
        _append_non_finite_errors(
            errors,
            {
                f'$["axes"]["{axis_name}"]["travel_min_mm"]': axis.travel_min_mm,
                f'$["axes"]["{axis_name}"]["travel_max_mm"]': axis.travel_max_mm,
                f'$["axes"]["{axis_name}"]["max_velocity_mm_min"]': axis.max_velocity_mm_min,
                f'$["axes"]["{axis_name}"]["max_accel_mm_s2"]': axis.max_accel_mm_s2,
                f'$["axes"]["{axis_name}"]["homing"]["velocity_mm_min"]': axis.homing.velocity_mm_min,
            },
        )
        if axis.travel_min_mm >= axis.travel_max_mm:
            errors.append(
                f'$["axes"]["{axis_name}"]: Expected travel_min_mm < travel_max_mm; found {axis.travel_min_mm} >= {axis.travel_max_mm}.'
            )
        if axis.homing.velocity_mm_min > axis.max_velocity_mm_min:
            errors.append(
                f'$["axes"]["{axis_name}"]["homing"]["velocity_mm_min"]: Expected a value no greater than max_velocity_mm_min; found {axis.homing.velocity_mm_min} > {axis.max_velocity_mm_min}.'
            )

    numbers = sorted({axis.homing.sequence for axis in profile.axes.values()})
    if numbers[0] > 1 or numbers != list(range(numbers[0], numbers[0] + len(numbers))):
        # SAFETY: LinuxCNC stops homing at a gap and tells nobody. The axes behind it stay where they
        # are, although the operator was told that they would move.
        errors.append(
            f'$["axes"]["*"]["homing"]["sequence"]: Expected numbers from 0 or 1 without a gap, equal ones move together; found {", ".join(map(str, numbers))}.'
        )

    z = profile.axes["z"]
    if z.travel_max_mm != 0.0:
        # SAFETY: Before every tool change, and at G53 G0 Z0, Z moves to zero, not to its upper
        # limit. With 0..120 that would be into the table.
        errors.append(
            f'$["axes"]["z"]["travel_max_mm"]: Expected 0, because Z moves to machine zero before every tool change and that has to be the top; found {z.travel_max_mm}. Use travel_min_mm = {z.travel_min_mm - z.travel_max_mm:g} instead of {z.travel_min_mm:g}, and shift every other Z in machine coordinates as well.'
        )

    _append_non_finite_errors(
        errors,
        {
            '$["spindle"]["rpm_min"]': profile.spindle.rpm_min,
            '$["spindle"]["rpm_max"]': profile.spindle.rpm_max,
        },
    )
    if profile.spindle.rpm_min > profile.spindle.rpm_max:
        errors.append(
            f'$["spindle"]: Expected rpm_min <= rpm_max; found {profile.spindle.rpm_min} > {profile.spindle.rpm_max}.'
        )
    _validate_modbus_semantics(profile.spindle.modbus, errors)
    _append_non_finite_errors(
        errors, {'$["program"]["dry_run_z_lift_mm"]': profile.program.dry_run_z_lift_mm}
    )
    _validate_probe_semantics(profile, errors)
    if not profile.machine_name.isprintable():
        # SAFETY: A line break would begin a line of its own in the INI, and LinuxCNC runs some.
        errors.append('$["machine"]["name"]: Expected only printable characters; found others.')
    if not profile.runtime_name:
        errors.append("$: Expected a profile filename with a non-empty stem; found an empty stem.")
    if profile.controller_type == "mesa":
        _validate_mesa_semantics(profile, errors)

    if errors:
        formatted_errors = "\n".join(f"- {error}" for error in errors)
        raise ProfileValidationError(
            f"Profile {profile.source_path} is invalid:\n{formatted_errors}"
        )


def _validate_mesa_semantics(profile: MachineProfile, errors: list[str]) -> None:
    gpio_assignments: dict[int, str] = {}
    channel_assignments: dict[tuple[str, int], str] = {}
    for axis_name, axis in profile.axes.items():
        path = f'$["axes"]["{axis_name}"]'
        if axis.drive is None:
            errors.append(f'{path}["drive"]: Mesa axes require a drive.')
            continue
        if isinstance(axis.drive, StepDirDrive):
            _register_channel(
                channel_assignments,
                "stepgen",
                axis.drive.channel,
                f'{path}["drive"]["channel"]',
                errors,
            )
            _register_gpio(
                gpio_assignments, axis.drive.step_gpio, f'{path}["drive"]["step_gpio"]', errors
            )
            _register_gpio(
                gpio_assignments, axis.drive.dir_gpio, f'{path}["drive"]["dir_gpio"]', errors
            )
            _append_non_finite_errors(
                errors, {f'{path}["drive"]["position_scale"]': axis.drive.position_scale}
            )
        else:
            _register_channel(
                channel_assignments,
                "encoder",
                axis.drive.encoder_channel,
                f'{path}["drive"]["encoder_channel"]',
                errors,
            )
            _register_channel(
                channel_assignments,
                "pwmgen",
                axis.drive.pwm_channel,
                f'{path}["drive"]["pwm_channel"]',
                errors,
            )
            _register_gpio(
                gpio_assignments, axis.drive.enable_gpio, f'{path}["drive"]["enable_gpio"]', errors
            )
            _append_non_finite_errors(
                errors,
                {
                    f'{path}["drive"]["position_scale"]': axis.drive.position_scale,
                    f'{path}["drive"]["pid"]["p"]': axis.drive.pid.p,
                    f'{path}["drive"]["pid"]["i"]': axis.drive.pid.i,
                    f'{path}["drive"]["pid"]["d"]': axis.drive.pid.d,
                    f'{path}["drive"]["pid"]["ff0"]': axis.drive.pid.ff0,
                    f'{path}["drive"]["pid"]["deadband"]': axis.drive.pid.deadband,
                    f'{path}["drive"]["pid"]["max_output"]': axis.drive.pid.max_output,
                },
            )
        for limit_name, signal in (axis.limits or {}).items():
            _register_gpio(
                gpio_assignments, signal.gpio, f'{path}["limits"]["{limit_name}"]["gpio"]', errors
            )

    if profile.estop_feedback is not None:
        _register_gpio(
            gpio_assignments,
            profile.estop_feedback.gpio,
            '$["safety"]["estop_feedback"]["gpio"]',
            errors,
        )
    if profile.spindle.analog is not None:
        analog = profile.spindle.analog
        _register_channel(
            channel_assignments,
            "pwmgen",
            analog.pwm_channel,
            '$["spindle"]["analog"]["pwm_channel"]',
            errors,
        )
        _register_gpio(
            gpio_assignments, analog.enable_gpio, '$["spindle"]["analog"]["enable_gpio"]', errors
        )
    if profile.probe is not None:
        _register_gpio(
            gpio_assignments, profile.probe.input.gpio, '$["probe"]["input"]["gpio"]', errors
        )


def _validate_probe_semantics(profile: MachineProfile, errors: list[str]) -> None:
    """Prüfe explizite Antastwerte, ohne sichere Bewegungswerte zu erfinden."""
    probe = profile.probe
    if probe is None:
        return
    _append_non_finite_errors(
        errors,
        {
            '$["probe"]["tip_diameter_mm"]': probe.tip_diameter_mm,
            '$["probe"]["fast_feed_mm_min"]': probe.fast_feed_mm_min,
            '$["probe"]["fine_feed_mm_min"]': probe.fine_feed_mm_min,
            '$["probe"]["max_search_distance_mm"]': probe.max_search_distance_mm,
            '$["probe"]["retract_distance_mm"]': probe.retract_distance_mm,
        },
    )
    if probe.fine_feed_mm_min > probe.fast_feed_mm_min:
        errors.append(
            '$["probe"]["fine_feed_mm_min"]: Expected a value no greater than fast_feed_mm_min; '
            f"found {probe.fine_feed_mm_min} > {probe.fast_feed_mm_min}."
        )
    if probe.retract_distance_mm >= probe.max_search_distance_mm:
        errors.append(
            '$["probe"]["retract_distance_mm"]: Expected a value smaller than max_search_distance_mm; '
            f"found {probe.retract_distance_mm} >= {probe.max_search_distance_mm}."
        )
    if probe.toolsetter is not None:
        _append_non_finite_errors(
            errors,
            {
                '$["probe"]["toolsetter"]["reference_height_mm"]': probe.toolsetter.reference_height_mm,
                '$["probe"]["toolsetter"]["position_machine_mm"]["x"]': probe.toolsetter.position_machine_mm[
                    0
                ],
                '$["probe"]["toolsetter"]["position_machine_mm"]["y"]': probe.toolsetter.position_machine_mm[
                    1
                ],
                '$["probe"]["toolsetter"]["position_machine_mm"]["z"]': probe.toolsetter.position_machine_mm[
                    2
                ],
            },
        )
        _append_position_limit_errors(
            profile,
            probe.toolsetter.position_machine_mm,
            '$["probe"]["toolsetter"]["position_machine_mm"]',
            errors,
        )
    if probe.simulation_trigger_position_mm is not None:
        _append_non_finite_errors(
            errors,
            {
                '$["probe"]["simulation"]["trigger_position_machine_mm"]["x"]': probe.simulation_trigger_position_mm[
                    0
                ],
                '$["probe"]["simulation"]["trigger_position_machine_mm"]["y"]': probe.simulation_trigger_position_mm[
                    1
                ],
                '$["probe"]["simulation"]["trigger_position_machine_mm"]["z"]': probe.simulation_trigger_position_mm[
                    2
                ],
            },
        )
        _append_position_limit_errors(
            profile,
            probe.simulation_trigger_position_mm,
            '$["probe"]["simulation"]["trigger_position_machine_mm"]',
            errors,
        )


def _append_position_limit_errors(
    profile: MachineProfile,
    position: tuple[float, float, float],
    path: str,
    errors: list[str],
) -> None:
    """Prüfe einen profilierten Maschinenpunkt gegen die bekannten Achsgrenzen."""
    for axis_name, value in zip(("x", "y", "z"), position, strict=True):
        axis = profile.axes[axis_name]
        if not math.isfinite(value) or axis.travel_min_mm <= value <= axis.travel_max_mm:
            continue
        errors.append(
            f'{path}["{axis_name}"]: Expected a value within '
            f"{axis.travel_min_mm}..{axis.travel_max_mm}; found {value}."
        )


def _validate_modbus_semantics(modbus: ModbusProfile | None, errors: list[str]) -> None:
    if modbus is None:
        return
    values: dict[str, float] = {}
    for name, register in modbus.registers.items():
        values[f'$["spindle"]["modbus"]["registers"]["{name}"]["scale"]'] = register.scale
    _append_non_finite_errors(errors, values)
    if (
        modbus.transport == "rtu"
        and modbus.device is not None
        and not modbus.device.startswith("/dev/serial/by-id/")
    ):
        errors.append(
            '$["spindle"]["modbus"]["device"]: Expected a stable /dev/serial/by-id/ path.'
        )


def _register_gpio(assignments: dict[int, str], gpio: int, path: str, errors: list[str]) -> None:
    existing = assignments.setdefault(gpio, path)
    if existing != path:
        errors.append(
            f"{path}: GPIO {gpio} is already assigned at {existing}; duplicate pin mappings are unsafe."
        )


def _register_channel(
    assignments: dict[tuple[str, int], str], kind: str, channel: int, path: str, errors: list[str]
) -> None:
    key = (kind, channel)
    existing = assignments.setdefault(key, path)
    if existing != path:
        errors.append(f"{path}: {kind} channel {channel} is already assigned at {existing}.")


def _append_non_finite_errors(errors: list[str], values: dict[str, float]) -> None:
    for path, value in values.items():
        if not math.isfinite(value):
            errors.append(f"{path}: Expected a finite number; found {value!r}.")


def _as_mapping(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        return {str(key): item for key, item in value.items()}
    raise TypeError(f"Expected an object after schema validation, found {type(value).__name__}.")


def _as_string(value: object) -> str:
    if isinstance(value, str):
        return value
    raise TypeError(f"Expected a string after schema validation, found {type(value).__name__}.")


def _as_number(value: object) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    raise TypeError(f"Expected a number after schema validation, found {type(value).__name__}.")


def _as_integer(value: object) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise TypeError(f"Expected an integer after schema validation, found {type(value).__name__}.")


def _as_boolean(value: object) -> bool:
    if isinstance(value, bool):
        return value
    raise TypeError(f"Expected a boolean after schema validation, found {type(value).__name__}.")
