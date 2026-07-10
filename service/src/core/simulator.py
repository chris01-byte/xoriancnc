"""LinuxCNC-Simulator: Konfigurationsgenerator, Prozess und Statusadapter.

Dieses Modul ist der einzige Ort im Service, der das ``linuxcnc``-Python-
Modul lädt oder den LinuxCNC-Prozess startet.
"""

from __future__ import annotations

import importlib
import importlib.util
import math
import os
import shutil
import signal
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from config.profile import AxisProfile, MachineProfile


class SimulatorRuntimeError(RuntimeError):
    """Basisfehler des LinuxCNC-Simulator-Laufzeitadapters."""


class SimulatorUnavailableError(SimulatorRuntimeError):
    """LinuxCNC ist in der aktiven Umgebung nicht verfügbar."""


class SimulatorStartupError(SimulatorRuntimeError):
    """Der gestartete LinuxCNC-Simulator wurde nicht betriebsbereit."""


@dataclass(frozen=True)
class GeneratedSimulatorConfiguration:
    """Pfade der deterministisch generierten Simulator-Dateien."""

    runtime_directory: Path
    ini_path: Path
    hal_path: Path
    tool_table_path: Path


def linuxcnc_available() -> bool:
    """Prüfe, ob Prozess und Python-Schnittstelle verfügbar sind."""
    return shutil.which("linuxcnc") is not None and importlib.util.find_spec("linuxcnc") is not None


def default_runtime_directory(profile: MachineProfile) -> Path:
    """Gib das vorgeschriebene Laufzeitverzeichnis eines Profils zurück."""
    return Path.home() / ".xoriancnc" / "runtime" / profile.runtime_name


def generate_simulator_configuration(
    profile: MachineProfile,
    runtime_directory: Path,
) -> GeneratedSimulatorConfiguration:
    """Erzeuge eine byte-deterministische INI-, HAL- und Werkzeugtabellen-Datei."""
    if profile.connection_driver != "sim":
        message = "The simulator generator requires connection.driver = 'sim'."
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
    hal_path.write_bytes(_render_hal(profile).encode("utf-8"))
    tool_table_path.write_bytes(_render_tool_table().encode("utf-8"))

    return GeneratedSimulatorConfiguration(
        runtime_directory=output_directory,
        ini_path=ini_path,
        hal_path=hal_path,
        tool_table_path=tool_table_path,
    )


class SimulatorRuntime:
    """Startet den Simulator und bildet seinen Status auf den API-Vertrag ab."""

    def __init__(
        self,
        profile: MachineProfile,
        runtime_directory: Path | None = None,
        executable: str = "linuxcnc",
        startup_timeout_seconds: float = 15.0,
    ) -> None:
        if startup_timeout_seconds <= 0:
            message = "startup_timeout_seconds must be greater than zero."
            raise ValueError(message)
        self._profile = profile
        self._runtime_directory = runtime_directory or default_runtime_directory(profile)
        self._executable = executable
        self._startup_timeout_seconds = startup_timeout_seconds
        self._generated: GeneratedSimulatorConfiguration | None = None
        self._process: subprocess.Popen[bytes] | None = None
        self._interface: ModuleType | None = None
        self._stat: object | None = None

    @property
    def generated_configuration(self) -> GeneratedSimulatorConfiguration | None:
        """Gib die zuletzt generierte Konfiguration zurück."""
        return self._generated

    def generate(self) -> GeneratedSimulatorConfiguration:
        """Generiere die Laufzeitdateien ohne den Simulator zu starten."""
        self._generated = generate_simulator_configuration(self._profile, self._runtime_directory)
        return self._generated

    def start(self) -> None:
        """Starte LinuxCNC und warte bis der Statuskanal erreichbar ist."""
        if self._process is not None:
            message = "The simulator is already running."
            raise SimulatorRuntimeError(message)

        generated = self.generate()
        executable_path = shutil.which(self._executable)
        if executable_path is None:
            message = (
                "LinuxCNC executable not found. Install LinuxCNC and run xoriand "
                "with an interpreter that can import its python module."
            )
            raise SimulatorUnavailableError(message)

        interface = _load_linuxcnc_interface()
        try:
            self._process = subprocess.Popen(
                [executable_path, "-r", str(generated.ini_path)],
                cwd=generated.runtime_directory,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self._interface = interface
            stat_factory = getattr(interface, "stat", None)
            if not callable(stat_factory):
                message = "LinuxCNC python module does not expose stat()."
                raise SimulatorUnavailableError(message)
            self._stat = stat_factory()
            self._wait_until_ready()
        except SimulatorRuntimeError:
            self.stop()
            raise
        except OSError as error:
            self.stop()
            message = f"Could not start LinuxCNC: {error}"
            raise SimulatorStartupError(message) from error
        except Exception as error:
            self.stop()
            message = f"LinuxCNC did not become ready: {error}"
            raise SimulatorStartupError(message) from error

    def stop(self) -> None:
        """Beende den LinuxCNC-Prozess einschließlich seiner Prozessgruppe."""
        process = self._process
        self._process = None
        self._stat = None
        self._interface = None
        if process is None or process.poll() is not None:
            return

        _terminate_process_group(process)

    def snapshot(self) -> dict[str, object]:
        """Pollen und in einen vollständigen API-Status-Schnappschuss übersetzen."""
        if self._stat is None or self._interface is None:
            message = "The simulator is not running."
            raise SimulatorRuntimeError(message)

        _poll_status(self._stat)
        return _status_snapshot(self._interface, self._stat)

    def _wait_until_ready(self) -> None:
        if self._process is None or self._stat is None:
            message = "Simulator startup state is incomplete."
            raise SimulatorStartupError(message)

        deadline = time.monotonic() + self._startup_timeout_seconds
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            exit_code = self._process.poll()
            if exit_code is not None:
                message = f"LinuxCNC exited during startup with exit code {exit_code}."
                raise SimulatorStartupError(message)
            try:
                _poll_status(self._stat)
            except Exception as error:
                last_error = error
                time.sleep(0.1)
            else:
                return

        details = f" Last status error: {last_error}" if last_error is not None else ""
        message = (
            f"Timed out after {self._startup_timeout_seconds:.1f} seconds waiting for LinuxCNC."
            f"{details}"
        )
        raise SimulatorStartupError(message)


def _render_ini(profile: MachineProfile) -> str:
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
        "",
        "[DISPLAY]",
        "# halui is a headless LinuxCNC user interface for this service-owned simulator.",
        "DISPLAY = halui",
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
        "PARAMETER_FILE = xoriancnc.var",
        "",
        "[EMCMOT]",
        "EMCMOT = motmod",
        "COMM_TIMEOUT = 1.0",
        "BASE_PERIOD = 0",
        "SERVO_PERIOD = 1000000",
        "",
        "[EMCIO]",
        "TOOL_TABLE = xoriancnc.tbl",
        "",
        "[HAL]",
        "HALFILE = LIB:basic_sim.tcl -no_use_hal_manualtoolchange",
        "HALFILE = xoriancnc.hal",
        "",
        "[TRAJ]",
        "COORDINATES = XYZ",
        "SPINDLES = 1",
        "LINEAR_UNITS = mm",
        "ANGULAR_UNITS = degree",
        f"DEFAULT_LINEAR_VELOCITY = {_number_text(default_velocity)}",
        f"MAX_LINEAR_VELOCITY = {_number_text(maximum_velocity)}",
        f"DEFAULT_LINEAR_ACCELERATION = {_number_text(maximum_acceleration)}",
        f"MAX_LINEAR_ACCELERATION = {_number_text(maximum_acceleration)}",
        "",
        "[KINS]",
        "KINEMATICS = trivkins coordinates=XYZ",
        "JOINTS = 3",
        "",
        "[SPINDLE_0]",
        f"MIN_FORWARD_VELOCITY = {_number_text(profile.spindle.rpm_min)}",
        f"MAX_FORWARD_VELOCITY = {_number_text(profile.spindle.rpm_max)}",
    ]

    for index, axis_name in enumerate(("x", "y", "z")):
        axis = profile.axes[axis_name]
        home_offset, home_position = _home_values(axis)
        search_velocity = _signed_homing_velocity(axis)
        latch_velocity = search_velocity / 4.0
        lines.extend(
            [
                "",
                f"[AXIS_{axis_name.upper()}]",
                f"MAX_VELOCITY = {_number_text(axis.max_velocity_mm_min / 60.0)}",
                f"MAX_ACCELERATION = {_number_text(axis.max_accel_mm_s2)}",
                f"MIN_LIMIT = {_number_text(axis.travel_min_mm)}",
                f"MAX_LIMIT = {_number_text(axis.travel_max_mm)}",
                "",
                f"[JOINT_{index}]",
                "TYPE = LINEAR",
                f"HOME = {_number_text(home_position)}",
                f"MAX_VELOCITY = {_number_text(axis.max_velocity_mm_min / 60.0)}",
                f"MAX_ACCELERATION = {_number_text(axis.max_accel_mm_s2)}",
                "BACKLASH = 0",
                "INPUT_SCALE = 1",
                "OUTPUT_SCALE = 1",
                f"MIN_LIMIT = {_number_text(axis.travel_min_mm)}",
                f"MAX_LIMIT = {_number_text(axis.travel_max_mm)}",
                "FERROR = 1",
                "MIN_FERROR = 0.25",
                f"HOME_OFFSET = {_number_text(home_offset)}",
                f"HOME_SEARCH_VEL = {_number_text(search_velocity)}",
                f"HOME_LATCH_VEL = {_number_text(latch_velocity)}",
                "HOME_USE_INDEX = NO",
                "HOME_IGNORE_LIMITS = YES",
                f"HOME_SEQUENCE = {axis.homing.sequence}",
            ]
        )

    return "\n".join(lines) + "\n"


def _render_hal(profile: MachineProfile) -> str:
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
                f"setp J{index}_switch.home-pos {_number_text(home_offset)}",
                f"setp J{index}_switch.hysteresis {_number_text(hysteresis)}",
            ]
        )

    if profile.custom_hal_lines:
        lines.append("")
        lines.append("# custom_hal.lines from the profile follow unchanged.")
        lines.extend(profile.custom_hal_lines)

    return "\n".join(lines) + "\n"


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


def _number_text(value: float) -> str:
    return format(value, ".15g")


def _load_linuxcnc_interface() -> ModuleType:
    try:
        return importlib.import_module("linuxcnc")
    except ModuleNotFoundError as error:
        message = (
            "LinuxCNC python module not found. Use the LinuxCNC system Python or a virtual "
            "environment created with --system-site-packages."
        )
        raise SimulatorUnavailableError(message) from error


def _terminate_process_group(process: subprocess.Popen[bytes]) -> None:
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGTERM)
        else:
            process.terminate()
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
        process.wait(timeout=5)
    except ProcessLookupError:
        return


def _poll_status(stat: object) -> None:
    poll = getattr(stat, "poll", None)
    if not callable(poll):
        message = "LinuxCNC stat object does not expose poll()."
        raise SimulatorRuntimeError(message)
    poll()


def _status_snapshot(interface: ModuleType, stat: object) -> dict[str, object]:
    actual_position = _attribute(stat, "actual_position", _attribute(stat, "position", ()))
    machine_position = _coordinates(actual_position)
    g5x_offset = _coordinates(_attribute(stat, "g5x_offset", ()))
    g92_offset = _coordinates(_attribute(stat, "g92_offset", ()))
    tool_offset = _coordinates(_attribute(stat, "tool_offset", ()))
    work_position = _work_position(
        machine_position,
        tool_offset,
        g5x_offset,
        g92_offset,
        _number(_attribute(stat, "rotation_xy", 0.0)),
    )
    dtg = _coordinates(_attribute(stat, "dtg", ()))
    spindle = _first_item(_attribute(stat, "spindle", ()))
    spindle_speed = _number(_attribute(spindle, "speed", 0.0))
    spindle_direction = _number(_attribute(spindle, "direction", spindle_speed))
    spindle_enabled = bool(_attribute(spindle, "enabled", spindle_speed != 0.0))
    actual_spindle_speed = _first_present_attribute(spindle, ("speed_actual", "actual_speed"))
    program_name = _program_name(_attribute(stat, "file", None))

    return {
        "machine_state": _machine_state(interface, _integer(_attribute(stat, "task_state", 0))),
        "mode": _mode(interface, _integer(_attribute(stat, "task_mode", 0))),
        "homed": _axis_flags(_attribute(stat, "homed", ())),
        "position": {
            "machine": _position(machine_position),
            "work": _position(work_position),
            "dtg": _position(dtg),
        },
        "active_wcs": _wcs(_integer(_attribute(stat, "g5x_index", 1))),
        "tool": {
            "number": max(0, _integer(_attribute(stat, "tool_in_spindle", 0))),
            "length_offset_active": not math.isclose(tool_offset[2], 0.0, abs_tol=1e-9),
        },
        "overrides": {
            "feed": _percentage(_number(_attribute(stat, "feedrate", 1.0)), 200.0),
            "rapid": _percentage(_number(_attribute(stat, "rapidrate", 1.0)), 100.0),
            "spindle": _percentage(_number(_attribute(spindle, "override", 1.0)), 200.0),
        },
        "spindle": {
            "direction": _spindle_direction(spindle_enabled, spindle_speed, spindle_direction),
            "rpm_set": abs(spindle_speed),
            "rpm_actual": _rpm_actual(actual_spindle_speed),
        },
        "program": _program(interface, stat, program_name),
        "active_gcodes": _gcodes(_attribute(stat, "gcodes", ())),
        "active_mcodes": _mcodes(_attribute(stat, "mcodes", ())),
        "feed_rate_set": max(0.0, _number(_item_at(_attribute(stat, "settings", ()), 1))),
    }


def _machine_state(interface: ModuleType, value: int) -> str:
    if value == _integer(_attribute(interface, "STATE_ESTOP", -1)):
        return "estop"
    if value == _integer(_attribute(interface, "STATE_ON", -1)):
        return "on"
    return "off"


def _mode(interface: ModuleType, value: int) -> str:
    if value == _integer(_attribute(interface, "MODE_AUTO", -1)):
        return "auto"
    if value == _integer(_attribute(interface, "MODE_MDI", -1)):
        return "mdi"
    return "manual"


def _axis_flags(value: object) -> dict[str, bool]:
    return {
        axis_name: bool(_item_at(value, index)) for index, axis_name in enumerate(("x", "y", "z"))
    }


def _position(values: Sequence[float]) -> dict[str, float]:
    return {axis_name: values[index] for index, axis_name in enumerate(("x", "y", "z"))}


def _work_position(
    machine_position: tuple[float, float, float],
    tool_offset: tuple[float, float, float],
    g5x_offset: tuple[float, float, float],
    g92_offset: tuple[float, float, float],
    rotation_xy_degrees: float,
) -> tuple[float, float, float]:
    """Berechne die Arbeitskoordinaten in derselben Reihenfolge wie LinuxCNCs DRO."""
    before_rotation = tuple(
        machine_position[index] - tool_offset[index] - g5x_offset[index] for index in range(3)
    )
    rotation = math.radians(-rotation_xy_degrees)
    cosine = math.cos(rotation)
    sine = math.sin(rotation)
    rotated_x = before_rotation[0] * cosine - before_rotation[1] * sine
    rotated_y = before_rotation[0] * sine + before_rotation[1] * cosine
    return (
        rotated_x - g92_offset[0],
        rotated_y - g92_offset[1],
        before_rotation[2] - g92_offset[2],
    )


def _coordinates(value: object) -> tuple[float, float, float]:
    return (
        _number(_item_at(value, 0)),
        _number(_item_at(value, 1)),
        _number(_item_at(value, 2)),
    )


def _wcs(index: int) -> str:
    wcs_values = ("g54", "g55", "g56", "g57", "g58", "g59")
    if 1 <= index <= len(wcs_values):
        return wcs_values[index - 1]
    message = (
        f"LinuxCNC WCS index {index} cannot be represented by the v1 API contract. "
        "Extend common.schema.json before using G59.1 through G59.3."
    )
    raise SimulatorRuntimeError(message)


def _spindle_direction(enabled: bool, speed: float, direction: float) -> str:
    if not enabled or math.isclose(speed, 0.0, abs_tol=1e-9):
        return "stopped"
    return "ccw" if direction < 0.0 else "cw"


def _rpm_actual(value: object | None) -> float | None:
    if value is None:
        return None
    return abs(_number(value))


def _program(interface: ModuleType, stat: object, program_name: str | None) -> dict[str, object]:
    if program_name is None:
        state = "none"
        line: int | None = None
    else:
        interpreter_state = _integer(_attribute(stat, "interp_state", -1))
        if interpreter_state == _integer(_attribute(interface, "INTERP_PAUSED", -2)):
            state = "paused"
        elif interpreter_state == _integer(_attribute(interface, "INTERP_READING", -3)):
            state = "running"
        else:
            state = "loaded"
        motion_line = _attribute(stat, "motion_line", _attribute(stat, "current_line", 0))
        line = max(0, _integer(motion_line))

    return {
        "state": state,
        "name": program_name,
        "line": line,
        "total_lines": None,
        "single_block": bool(_attribute(stat, "single_block", False)),
    }


def _gcodes(value: object) -> list[str]:
    codes: list[str] = []
    for raw_code in _items(value)[1:]:
        code = _integer(raw_code, default=-1)
        if code == -1:
            continue
        whole, fraction = divmod(code, 10)
        text = f"G{whole}" if fraction == 0 else f"G{whole}.{fraction}"
        codes.append(text)
    return codes


def _mcodes(value: object) -> list[str]:
    return [
        f"M{code}"
        for raw_code in _items(value)[1:]
        if (code := _integer(raw_code, default=-1)) != -1
    ]


def _program_name(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    return Path(value).name


def _percentage(value: float, maximum: float) -> float:
    percentage = value * 100.0 if abs(value) <= 2.0 else value
    return min(max(percentage, 0.0), maximum)


def _attribute(value: object, name: str, default: object = None) -> object:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _first_present_attribute(value: object, names: tuple[str, ...]) -> object | None:
    for name in names:
        candidate = _attribute(value, name, None)
        if candidate is not None:
            return candidate
    return None


def _first_item(value: object) -> object:
    return _item_at(value, 0)


def _item_at(value: object, index: int) -> object:
    items = _items(value)
    return items[index] if index < len(items) else 0.0


def _items(value: object) -> Sequence[object]:
    if isinstance(value, Sequence) and not isinstance(value, (bytes, str)):
        return value
    return ()


def _number(value: object, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        message = f"LinuxCNC status contains a non-finite number: {value!r}"
        raise SimulatorRuntimeError(message)
    return number


def _integer(value: object, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
