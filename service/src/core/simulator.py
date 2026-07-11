"""LinuxCNC-Simulator: Konfigurationsgenerator, Prozess und Statusadapter.

Dieses Modul ist der einzige Ort im Service, der das ``linuxcnc``-Python-
Modul lädt oder den LinuxCNC-Prozess startet.
"""
# ruff: noqa: E501

from __future__ import annotations

import importlib
import importlib.util
import math
import os
import re
import shutil
import signal
import subprocess
import time
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import cast

from config.profile import (
    AxisProfile,
    InputSignal,
    MachineProfile,
    ProbeProfile,
    ServoDrive,
    StepDirDrive,
)
from core.modbus import (
    ModbusRegisterSource,
    PymodbusRtuSource,
    SpindleTelemetryPoller,
    simulated_source,
)
from core.preview import PreviewContext
from core.probe import Direction, ProbeKind
from core.state_machine import AXES, AxisName, MachineMode, MachinePowerState, MachineState
from core.tool_table import ToolTableSnapshot, ToolTableStore


class SimulatorRuntimeError(RuntimeError):
    """Basisfehler des LinuxCNC-Simulator-Laufzeitadapters."""


class SimulatorUnavailableError(SimulatorRuntimeError):
    """LinuxCNC ist in der aktiven Umgebung nicht verfügbar."""


class SimulatorStartupError(SimulatorRuntimeError):
    """Der gestartete LinuxCNC-Simulator wurde nicht betriebsbereit."""


@dataclass(frozen=True)
class GeneratedSimulatorConfiguration:
    """Pfade und sichtbare Hinweise einer deterministisch generierten Konfiguration."""

    runtime_directory: Path
    ini_path: Path
    hal_path: Path
    tool_table_path: Path
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class _LoadedProgram:
    """Service-eigene Metadaten zum in LinuxCNC geöffneten Programm."""

    name: str
    path: Path
    total_lines: int


def linuxcnc_available() -> bool:
    """Prüfe, ob Prozess und Python-Schnittstelle verfügbar sind."""
    return shutil.which("linuxcnc") is not None and importlib.util.find_spec("linuxcnc") is not None


def default_runtime_directory(profile: MachineProfile) -> Path:
    """Gib das vorgeschriebene Laufzeitverzeichnis eines Profils zurück."""
    return Path.home() / ".xoriancnc" / "runtime" / profile.runtime_name


def generate_simulator_configuration(
    profile: MachineProfile,
    runtime_directory: Path,
    tool_table: ToolTableSnapshot | None = None,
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
    hal_path.write_bytes(_render_hal(profile).encode("utf-8"))
    rendered_tool_table = (
        tool_table.as_linuxcnc_file() if tool_table is not None else _render_tool_table()
    )
    tool_table_path.write_bytes(rendered_tool_table.encode("utf-8"))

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
) -> GeneratedSimulatorConfiguration:
    """Erzeuge die Konfiguration für den im Profil geschlossenen Controller."""
    if profile.controller_type == "sim":
        return generate_simulator_configuration(profile, runtime_directory, tool_table)
    if profile.controller_type == "mesa":
        return generate_mesa_configuration(profile, runtime_directory, tool_table)
    message = f"Unsupported controller.type: {profile.controller_type!r}."
    raise SimulatorRuntimeError(message)


def generate_mesa_configuration(
    profile: MachineProfile,
    runtime_directory: Path,
    tool_table: ToolTableSnapshot | None = None,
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
    warnings = _mesa_warnings(profile)

    ini_path.write_bytes(_render_mesa_ini(profile).encode("utf-8"))
    hal_path.write_bytes(_render_mesa_hal(profile, warnings).encode("utf-8"))
    rendered_tool_table = (
        tool_table.as_linuxcnc_file() if tool_table is not None else _render_tool_table()
    )
    tool_table_path.write_bytes(rendered_tool_table.encode("utf-8"))
    return GeneratedSimulatorConfiguration(
        runtime_directory=output_directory,
        ini_path=ini_path,
        hal_path=hal_path,
        tool_table_path=tool_table_path,
        warnings=warnings,
    )


class SimulatorRuntime:
    """Startet den Simulator und bildet seinen Status auf den API-Vertrag ab."""

    def __init__(
        self,
        profile: MachineProfile,
        runtime_directory: Path | None = None,
        executable: str = "linuxcnc",
        startup_timeout_seconds: float = 15.0,
        tool_table_store: ToolTableStore | None = None,
        halcmd_executable: str = "halcmd",
        telemetry_source: ModbusRegisterSource | None = None,
    ) -> None:
        if startup_timeout_seconds <= 0:
            message = "startup_timeout_seconds must be greater than zero."
            raise ValueError(message)
        self._profile = profile
        self._runtime_directory = runtime_directory or default_runtime_directory(profile)
        self._executable = executable
        self._halcmd_executable = halcmd_executable
        self._tool_table_snapshot = (
            tool_table_store.snapshot()
            if tool_table_store is not None
            else ToolTableSnapshot(0, ())
        )
        self._startup_timeout_seconds = startup_timeout_seconds
        self._generated: GeneratedSimulatorConfiguration | None = None
        self._process: subprocess.Popen[bytes] | None = None
        self._interface: ModuleType | None = None
        self._stat: object | None = None
        self._command: object | None = None
        self._error_channel: object | None = None
        self._loaded_program: _LoadedProgram | None = None
        self._single_block = False
        self._preview_revision = 0
        self._last_preview_context: tuple[str, int, float] | None = None
        self._tool_change_ack_pulsed = False
        self._last_diagnostics_at = 0.0
        self._last_diagnostics: tuple[dict[str, object], dict[str, str]] | None = None
        self._probe_signal_active = False
        modbus_profile = profile.spindle.modbus
        if modbus_profile is None:
            self._telemetry_poller: SpindleTelemetryPoller | None = None
        else:
            source = telemetry_source
            if source is None:
                source = (
                    simulated_source(modbus_profile)
                    if modbus_profile.transport == "sim"
                    else PymodbusRtuSource(modbus_profile)
                )
            self._telemetry_poller = SpindleTelemetryPoller(modbus_profile, source)

    @property
    def generated_configuration(self) -> GeneratedSimulatorConfiguration | None:
        """Gib die zuletzt generierte Konfiguration zurück."""
        return self._generated

    def generate(self) -> GeneratedSimulatorConfiguration:
        """Generiere die Laufzeitdateien ohne den Simulator zu starten."""
        self._generated = generate_machine_configuration(
            self._profile,
            self._runtime_directory,
            self._tool_table_snapshot,
        )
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
            command_factory = getattr(interface, "command", None)
            if not callable(command_factory):
                message = "LinuxCNC python module does not expose command()."
                raise SimulatorUnavailableError(message)
            self._command = command_factory()
            error_factory = getattr(interface, "error_channel", None)
            self._error_channel = error_factory() if callable(error_factory) else None
            self._wait_until_ready()
            if self._telemetry_poller is not None:
                self._telemetry_poller.start()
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
        if self._telemetry_poller is not None:
            self._telemetry_poller.stop()
        if self._tool_change_ack_pulsed:
            with suppress(SimulatorRuntimeError):
                self._set_tool_changed_pin(False)
            self._tool_change_ack_pulsed = False
        process = self._process
        self._process = None
        self._stat = None
        self._interface = None
        self._command = None
        self._error_channel = None
        self._loaded_program = None
        self._single_block = False
        self._preview_revision = 0
        self._last_preview_context = None
        self._last_diagnostics = None
        if process is None or process.poll() is not None:
            return

        _terminate_process_group(process)

    def snapshot(self) -> dict[str, object]:
        """Pollen und in einen vollständigen API-Status-Schnappschuss übersetzen."""
        if self._stat is None or self._interface is None:
            message = "The simulator is not running."
            raise SimulatorRuntimeError(message)

        _poll_status(self._stat)
        snapshot = _status_snapshot(
            self._interface,
            self._stat,
            loaded_program=self._loaded_program,
            single_block=self._single_block,
            preview_revision=self._preview_revision,
        )
        self._observe_preview_context(snapshot)
        snapshot["preview_revision"] = self._preview_revision
        diagnostics, links = self._diagnostic_snapshot(snapshot)
        snapshot["io"] = diagnostics
        self._apply_spindle_telemetry(snapshot, links)
        snapshot["link"] = links
        return snapshot

    def _apply_spindle_telemetry(self, snapshot: dict[str, object], links: dict[str, str]) -> None:
        """Ergänze reine Messwerte; Modbus kann keinen Maschinenzustand verändern."""
        spindle = snapshot.get("spindle")
        if not isinstance(spindle, dict):
            raise SimulatorRuntimeError("Status snapshot has no spindle object.")
        poller = self._telemetry_poller
        if poller is None:
            spindle.update(
                {
                    "current_a": None,
                    "temp_c": None,
                    "drive_fault": {"code": None, "text": None},
                    "stale": True,
                }
            )
            links["modbus"] = "not_configured"
            return
        telemetry = poller.snapshot()
        spindle.update(telemetry.as_status_fields())
        links["modbus"] = telemetry.link

    def drain_telemetry_events(self) -> list[dict[str, object]]:
        """Liefere vom Telemetrie-Poller einmalig erzeugte Diagnoseereignisse."""
        if self._telemetry_poller is None:
            return []
        return self._telemetry_poller.drain_events()

    def _diagnostic_snapshot(
        self, snapshot: Mapping[str, object]
    ) -> tuple[dict[str, object], dict[str, str]]:
        """Liefere ausschließlich beobachtbare I/O- und Link-Informationen."""
        if self._profile.controller_type == "sim":
            spindle = snapshot.get("spindle")
            direction = spindle.get("direction") if isinstance(spindle, Mapping) else "stopped"
            return (
                _empty_io(
                    probe=self._probe_signal_active,
                    **_probe_configuration(self._profile.probe),
                    estop_feedback=snapshot.get("machine_state") != "estop",
                    spindle_enable=direction != "stopped",
                ),
                {"service": "connected", "linuxcnc": "connected", "hostmot2": "sim"},
            )

        now = time.monotonic()
        if self._last_diagnostics is not None and now - self._last_diagnostics_at < 0.1:
            return self._last_diagnostics
        diagnostics, links = self._mesa_diagnostic_snapshot()
        self._last_diagnostics_at = now
        self._last_diagnostics = (diagnostics, links)
        return diagnostics, links

    def _mesa_diagnostic_snapshot(self) -> tuple[dict[str, object], dict[str, str]]:
        prefix = _mesa_prefix(self._profile)
        values = _empty_io(
            warnings=list(_mesa_warnings(self._profile)),
            **_probe_configuration(self._profile.probe),
        )
        try:
            for axis_name, axis in self._profile.axes.items():
                for name, signal_value in (axis.limits or {}).items():
                    limits = cast(dict[str, dict[str, bool]], values["limits"])
                    limits[axis_name][name] = self._read_hal_bit(_input_pin(prefix, signal_value))
            estop = self._profile.estop_feedback
            if estop is not None:
                values["estop_feedback"] = self._read_hal_bit(_input_pin(prefix, estop))
            probe = self._profile.probe
            if probe is not None:
                values["probe"] = self._read_hal_bit(_input_pin(prefix, probe.input))
            analog = self._profile.spindle.analog
            if analog is not None:
                values["spindle_enable"] = self._read_hal_bit(
                    _gpio_pin(prefix, analog.enable_gpio, "out")
                )
        except SimulatorRuntimeError as error:
            warnings = cast(list[str], values["warnings"])
            warnings.append(f"HostMot2 I/O read failed: {error}")
            return values, {"service": "connected", "linuxcnc": "connected", "hostmot2": "error"}
        return values, {"service": "connected", "linuxcnc": "connected", "hostmot2": "connected"}

    def _read_hal_bit(self, pin: str) -> bool:
        """Lese ein HAL-Bit ohne einen Wert zu schreiben oder eine Aktion auszulösen."""
        try:
            result = subprocess.run(
                [self._halcmd_executable, "getp", pin],
                check=True,
                capture_output=True,
                text=True,
                timeout=0.25,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise SimulatorRuntimeError(str(error)) from error
        value = result.stdout.strip().lower()
        if value in {"1", "true"}:
            return True
        if value in {"0", "false"}:
            return False
        raise SimulatorRuntimeError(f"Unexpected HAL boolean for {pin}: {value!r}.")

    def preview_context(self) -> PreviewContext:
        """Liefere den aktuellen, additive-offsetfreien Vorschaukontext.

        Der LinuxCNC-Vorschauinterpreter übernimmt WCS und Werkzeugkorrektur
        aus seiner Parameter- und Werkzeugtabelle selbst. Zusätzliche Offsets
        blieben deshalb hier bewusst bei null, damit sie nicht doppelt in die
        Vorschau eingehen.
        """
        if self._stat is None:
            message = "The simulator is not running."
            raise SimulatorRuntimeError(message)
        _poll_status(self._stat)
        generated = self._generated
        runtime_directory = (
            generated.runtime_directory if generated is not None else self._runtime_directory
        )
        return PreviewContext(
            active_wcs=_wcs(_integer(_attribute(self._stat, "g5x_index", 1))),
            parameter_file=runtime_directory / "xoriancnc.var",
            wcs_offset_mm=(0.0, 0.0, 0.0),
            tool_length_offset_mm=(0.0, 0.0, 0.0),
            tool_table=self._tool_table_snapshot.as_preview_tool_table(),
        )

    def read_state(self) -> MachineState:
        """Lies den vollständigen Zustand für die verbindliche Zustandsmaschine."""
        if self._stat is None or self._interface is None:
            message = "The simulator is not running."
            raise SimulatorRuntimeError(message)
        _poll_status(self._stat)
        actual_position = _coordinates(
            _attribute(self._stat, "actual_position", _attribute(self._stat, "position", ()))
        )
        machine_state = cast(
            MachinePowerState,
            _machine_state(self._interface, _integer(_attribute(self._stat, "task_state", 0))),
        )
        mode = cast(
            MachineMode,
            _mode(self._interface, _integer(_attribute(self._stat, "task_mode", 0))),
        )
        return MachineState(
            machine_state=machine_state,
            mode=mode,
            homed=_axis_flags(_attribute(self._stat, "homed", ())),
            busy=_machine_busy(self._interface, self._stat),
            position=_position(actual_position),
            program_state=_program_state(
                self._interface,
                self._stat,
                _loaded_program_name(self._stat, self._loaded_program),
            ),
        )

    def enable(self) -> None:
        """Bringe den Simulator vom Software-Not-Aus in den eingeschalteten Zustand."""
        interface, command = self._command_interface()
        # SAFETY: This requests LinuxCNC's software E-stop reset for the simulator only.
        # A hardware E-stop input remains authoritative and cannot be overridden by this call.
        _call_command(command, "state", _linuxcnc_constant(interface, "STATE_ESTOP_RESET"))
        _call_command(command, "state", _linuxcnc_constant(interface, "STATE_ON"))

    def disable(self) -> None:
        """Brich Bewegungen ab und schalte die Simulator-Maschine aus."""
        interface, command = self._command_interface()
        # SAFETY: Abort all motion before removing machine enable.
        self.program_stop()
        _call_command(command, "state", _linuxcnc_constant(interface, "STATE_OFF"))

    def home_axis(self, axis: AxisName) -> None:
        """Starte die Referenzfahrt einer einzelnen Achse."""
        interface, command = self._command_interface()
        # SAFETY: Homing is reached only through the service state machine in manual mode.
        _switch_mode_and_wait(interface, command, "MODE_MANUAL")
        _call_command(command, "teleop_enable", 0)
        _call_command(command, "home", _axis_index(axis))

    def home_all(self, homing_order: tuple[AxisName, ...]) -> None:
        """Starte die profildefinierte Referenzfahrt aller Achsen."""
        if set(homing_order) != set(AXES):
            message = "The homing order must contain every configured axis exactly once."
            raise SimulatorRuntimeError(message)
        interface, command = self._command_interface()
        # SAFETY: LinuxCNC executes the generated, profile-owned HOME_SEQUENCE.
        _switch_mode_and_wait(interface, command, "MODE_MANUAL")
        _call_command(command, "teleop_enable", 0)
        # LinuxCNC applies HOME_SEQUENCE from the generated profile INI (including Z first).
        _call_command(command, "home", -1)

    def jog_start(self, axis: AxisName, direction: str, velocity_mm_min: float) -> None:
        """Starte einen kontinuierlichen kartesischen Jog."""
        interface, command = self._command_interface()
        # SAFETY: Command service owns the matching disconnect and timeout stop paths.
        _switch_mode_and_wait(interface, command, "MODE_MANUAL")
        _call_command(command, "teleop_enable", 1)
        _call_command(
            command,
            "jog",
            _linuxcnc_constant(interface, "JOG_CONTINUOUS"),
            False,
            _axis_index(axis),
            _signed_velocity(direction, velocity_mm_min),
        )

    def jog_stop(self, axis: AxisName) -> None:
        """Stoppe einen kontinuierlichen kartesischen Jog."""
        interface, command = self._command_interface()
        # SAFETY: This is the low-level stop used by disconnect and timeout paths.
        _call_command(
            command,
            "jog",
            _linuxcnc_constant(interface, "JOG_STOP"),
            False,
            _axis_index(axis),
        )

    def jog_increment(
        self,
        axis: AxisName,
        direction: str,
        distance_mm: float,
        velocity_mm_min: float,
    ) -> None:
        """Führe einen begrenzten kartesischen Jog-Schritt aus."""
        interface, command = self._command_interface()
        # SAFETY: Profile limits are checked before this low-level incremental move.
        _switch_mode_and_wait(interface, command, "MODE_MANUAL")
        _call_command(command, "teleop_enable", 1)
        _call_command(
            command,
            "jog",
            _linuxcnc_constant(interface, "JOG_INCREMENT"),
            False,
            _axis_index(axis),
            _signed_velocity(direction, velocity_mm_min),
            _signed_distance(direction, distance_mm),
        )

    def set_active_wcs(self, wcs: str) -> None:
        """Aktiviere ein WCS durch eine einzelne MDI-Zeile."""
        self.mdi_execute(wcs.upper())
        self._mark_preview_changed()

    def zero_wcs_axis(self, axis: AxisName) -> None:
        """Setze die aktuelle Position einer Achse im aktiven WCS auf Null."""
        if self._stat is None:
            message = "The simulator is not running."
            raise SimulatorRuntimeError(message)
        _poll_status(self._stat)
        wcs_index = _integer(_attribute(self._stat, "g5x_index", 1))
        _wcs(wcs_index)
        self.mdi_execute(f"G10 L20 P{wcs_index} {axis.upper()}0")
        self._mark_preview_changed()

    def mdi_execute(self, line: str) -> None:
        """Wechsle bei Leerlauf nach MDI und übermittle eine einzelne G-Code-Zeile."""
        # Ein vorheriger Probelauf darf eine bewusste MDI-Operation nicht
        # dauerhaft blockieren; während AUTO sperrt die Zustandsmaschine MDI.
        self._set_dry_run_spindle_gate(enabled=True)
        interface, command = self._command_interface()
        _switch_mode_and_wait(interface, command, "MODE_MDI")
        _call_command(command, "mdi", line)

    def probe_signal_active(self) -> bool:
        """Lies das profilierte Tastersignal als reine Beobachtung."""
        if self._profile.controller_type == "sim":
            return self._probe_signal_active
        probe = self._profile.probe
        if probe is None:
            return False
        return self._read_hal_bit(_input_pin(_mesa_prefix(self._profile), probe.input))

    def probe_contact(
        self,
        kind: ProbeKind,
        axis: AxisName,
        direction: Direction,
        distance_mm: float,
        feed_mm_min: float,
    ) -> float | None:
        """Starte einen G38.2-Schritt; der Simulator nutzt den profilierten Kontaktpunkt."""
        profile = self._profile.probe
        if profile is None:
            return None
        if self._profile.controller_type != "sim":
            self._probe_contact_with_linuxcnc(axis, direction, distance_mm, feed_mm_min)
            return self._probe_contact_from_hardware(axis)
        target = profile.simulation_trigger_position_mm
        if target is None:
            return None
        current = self.read_state().position[axis]
        target_value = target[_axis_index(axis)]
        if abs(target_value - current) > distance_mm:
            return None
        if kind == "bore":
            self._probe_signal_active = True
            return target_value + (10.0 if direction == "plus" else -10.0)
        delta = target_value - current
        if (direction == "plus" and delta < 0) or (direction == "minus" and delta > 0):
            return None
        self._probe_signal_active = True
        if kind == "tool_length":
            return target_value
        radius = profile.tip_diameter_mm / 2.0
        return target_value - (radius if direction == "plus" else -radius)

    def probe_contact_may_block(self) -> bool:
        """Nur reale LinuxCNC-G38-Schritte werden nebenläufig abgewartet."""
        return self._profile.controller_type != "sim"

    def probe_retract(self, axis: AxisName, direction: Direction, distance_mm: float) -> None:
        """Hebe nach einem Antastkontakt gegen die Suchrichtung ab."""
        signed_distance = -distance_mm if direction == "plus" else distance_mm
        # SAFETY: Retract is the only post-contact motion and is bounded by the profile.
        self.mdi_execute(f"G91 G0 {axis.upper()}{_number_text(signed_distance)} G90")
        self._probe_signal_active = False

    def probe_abort(self) -> None:
        """Brich den Interpreter-Schritt ab; der Cycle-Runner veranlasst anschließend Abheben."""
        # SAFETY: Abort is the immediate escape path for every active G38 cycle.
        self.program_stop()
        self._probe_signal_active = False

    def probe_position(self) -> Mapping[str, float]:
        """Liefere die letzte LinuxCNC-Maschinenposition für das Ergebnisereignis."""
        return self.read_state().position

    def probe_limit_active(self) -> bool:
        """Prüfe während des Zyklus nur beobachtend auf aktive Endschalter."""
        snapshot = self.snapshot()
        io = snapshot.get("io")
        limits = io.get("limits") if isinstance(io, Mapping) else None
        if not isinstance(limits, Mapping):
            return False
        return any(
            isinstance(value, Mapping) and (value.get("min") is True or value.get("max") is True)
            for value in limits.values()
        )

    def apply_probe_wcs(self, wcs: str, values: Mapping[AxisName, float]) -> None:
        """Setze den gemessenen WCS-Ursprung unabhängig von der aktuellen Position."""
        index = int(wcs.removeprefix("g")) - 53
        coordinates = " ".join(
            f"{axis.upper()}{_number_text(value)}" for axis, value in values.items()
        )
        if not coordinates:
            return
        # SAFETY: L2 stores the measured machine-coordinate origin, so a delayed apply
        # cannot be distorted by the retract or by later manual positioning.
        self.mdi_execute(f"G10 L2 P{index} {coordinates}")
        self._mark_preview_changed()

    def _probe_contact_from_hardware(self, axis: AxisName) -> float | None:
        """Lies nach einem G38-Schritt nur einen bestätigten Hardwarekontakt aus."""
        if not self.probe_signal_active():
            return None
        return float(self.read_state().position[axis])

    def _probe_contact_with_linuxcnc(
        self,
        axis: AxisName,
        direction: Direction,
        distance_mm: float,
        feed_mm_min: float,
    ) -> None:
        """Führe einen begrenzten G38-Schritt aus und warte auf dessen Interpreterabschluss."""
        interface, command = self._command_interface()
        signed_distance = distance_mm if direction == "plus" else -distance_mm
        # SAFETY: Direction, distance and feed come only from the validated probe profile.
        _switch_mode_and_wait(interface, command, "MODE_MDI")
        _call_command(
            command,
            "mdi",
            f"G38.2 {axis.upper()}{_number_text(signed_distance)} F{_number_text(feed_mm_min)}",
        )
        timeout_seconds = min(max((distance_mm / feed_mm_min) * 60.0 + 2.0, 2.0), 60.0)
        completion = _call_command(command, "wait_complete", timeout_seconds)
        error_status = _attribute(interface, "RCS_ERROR", None)
        if completion == -1 or (error_status is not None and completion == error_status):
            raise SimulatorRuntimeError("LinuxCNC did not complete the G38 probe step.")

    def set_override(self, target: str, value: float) -> None:
        """Setze Feed-, Eilgang- oder Spindel-Override in Prozent."""
        _interface, command = self._command_interface()
        # SAFETY: The service state machine permits only the contract's bounded override values.
        factor = value / 100.0
        if target == "feed":
            _call_command(command, "feedrate", factor)
        elif target == "rapid":
            _call_command(command, "rapidrate", factor)
        elif target == "spindle":
            _call_command(command, "spindleoverride", factor, 0)
        else:
            message = f"Unsupported override target: {target}."
            raise SimulatorRuntimeError(message)

    def program_load(self, name: str, path: Path, total_lines: int) -> None:
        """Öffne ein bereits vom Programmspeicher autorisiertes NGC-Programm.

        Der Adapter interpretiert den Dateinamen nie selbst. Der Command-Service
        übergibt nur einen vom Speicher aufgelösten Pfad und die dort gezählte
        Zeilenzahl; LinuxCNC bleibt allein für das Öffnen und Ausführen zuständig.
        """
        if not _safe_program_name(name):
            message = "Program name does not match the API contract."
            raise SimulatorRuntimeError(message)
        if not isinstance(path, Path):
            message = "Program path must be a pathlib.Path."
            raise SimulatorRuntimeError(message)
        if not _positive_integer(total_lines):
            message = "Program total_lines must be a positive integer."
            raise SimulatorRuntimeError(message)
        _interface, command = self._command_interface()
        # The state machine already guarantees an idle interpreter. program_open
        # deliberately preserves the current manual/MDI mode so program.start can
        # make the documented transition to AUTO itself.
        _call_command(command, "program_open", str(path))
        self._loaded_program = _LoadedProgram(name=name, path=path, total_lines=total_lines)
        self._mark_preview_changed()

    def program_start(self, single_block: bool, dry_run: bool, z_lift_mm: float) -> None:
        """Wechsle nach AUTO und starte den geladenen Lauf bzw. einen Einzelsatz."""
        if self._loaded_program is None:
            message = "No program is loaded."
            raise SimulatorRuntimeError(message)
        interface, command = self._command_interface()
        enabled = _boolean(single_block, "single_block")
        # SAFETY: For Mesa, every M3/M4 in the program remains behind this
        # physical HAL gate. M5 alone would not protect later G-Code lines.
        self._set_dry_run_spindle_gate(enabled=not dry_run)
        if dry_run:
            # SAFETY: Lift comes only from the validated profile and is issued before AUTO.
            self.mdi_execute(f"G91 G0 Z{_number_text(z_lift_mm)} G90 M5")
            self._set_dry_run_spindle_gate(enabled=False)
        _switch_mode_and_wait(interface, command, "MODE_AUTO")
        if enabled:
            _call_command(command, "auto", _linuxcnc_constant(interface, "AUTO_STEP"))
        else:
            _call_command(command, "auto", _linuxcnc_constant(interface, "AUTO_RUN"), 0)
        self._single_block = enabled

    def program_pause(self) -> None:
        """Halte einen Programmlauf mit LinuxCNCs AUTO_PAUSE an."""
        interface, command = self._command_interface()
        _call_command(command, "auto", _linuxcnc_constant(interface, "AUTO_PAUSE"))

    def program_resume(self, single_block: bool) -> None:
        """Setze den Programmlauf normal oder als nächsten Einzelsatz fort."""
        interface, command = self._command_interface()
        enabled = _boolean(single_block, "single_block")
        if enabled:
            _call_command(command, "auto", _linuxcnc_constant(interface, "AUTO_STEP"))
        else:
            _call_command(command, "auto", _linuxcnc_constant(interface, "AUTO_RESUME"))
        self._single_block = enabled

    def program_stop(self) -> None:
        """Brich jede Interpreter- bzw. Programmausführung unverzüglich ab."""
        _interface, command = self._command_interface()
        if self._tool_change_ack_pulsed:
            with suppress(SimulatorRuntimeError):
                self._set_tool_changed_pin(False)
            self._tool_change_ack_pulsed = False
        # SAFETY: Abort covers a running program and an M6 wait irrespective of mode/state.
        _call_command(command, "abort")

    def program_set_single_block(self, enabled: bool) -> None:
        """Merke die Einzelsatzwahl; LinuxCNC erhält sie als AUTO_STEP beim Start."""
        self._single_block = _boolean(enabled, "enabled")

    def apply_tool_table(self, snapshot: ToolTableSnapshot) -> None:
        """Schreibe einen Tabellenschnappschuss und lade ihn in LinuxCNC neu."""
        if not isinstance(snapshot, ToolTableSnapshot):
            message = "Tool table snapshot must be a ToolTableSnapshot."
            raise SimulatorRuntimeError(message)
        generated = self._generated or self.generate()
        generated.tool_table_path.write_bytes(snapshot.as_linuxcnc_file().encode("utf-8"))
        if self._command is not None:
            # SAFETY: The state machine permits this reload only while the interpreter is idle.
            _call_command(self._command, "load_tool_table")
        self._tool_table_snapshot = snapshot
        self._mark_preview_changed()

    def pending_tool_change_number(self) -> int | None:
        """Lies eine wartende, manuell zu quittierende M6-Anforderung aus LinuxCNC."""
        if self._stat is None or self._interface is None:
            message = "The simulator is not running."
            raise SimulatorRuntimeError(message)
        _poll_status(self._stat)
        waiting = _integer(_attribute(self._stat, "interp_state", -1)) == _integer(
            _attribute(self._interface, "INTERP_WAITING", -2)
        )
        requested_tool = _integer(_attribute(self._stat, "tool_prepped", 0))
        if not waiting or requested_tool <= 0:
            if self._tool_change_ack_pulsed:
                self._set_tool_changed_pin(False)
                self._tool_change_ack_pulsed = False
            return None
        return requested_tool

    def acknowledge_tool_change(self) -> None:
        """Pulsiere die LinuxCNC-HAL-Quittierung für den wartenden M6-Ablauf."""
        if self.pending_tool_change_number() is None:
            message = "No LinuxCNC tool change is waiting."
            raise SimulatorRuntimeError(message)
        if self._tool_change_ack_pulsed:
            # A fast two-tool program can reach the next M6 before a poll saw
            # the idle interval. Restore a rising edge for that new handshake.
            self._set_tool_changed_pin(False)
            self._tool_change_ack_pulsed = False
        # SAFETY: This pin is pulsed only after CommandService accepted the matching event_id.
        self._set_tool_changed_pin(True)
        self._tool_change_ack_pulsed = True

    def drain_error_messages(self) -> list[str]:
        """Lies alle wartenden LinuxCNC-Fehlermeldungen aus dem NML-Kanal."""
        error_channel = self._error_channel
        if error_channel is None:
            return []
        poll = getattr(error_channel, "poll", None)
        if not callable(poll):
            message = "LinuxCNC error_channel object does not expose poll()."
            raise SimulatorRuntimeError(message)
        messages: list[str] = []
        while (event := poll()) is not None:
            if (
                isinstance(event, Sequence)
                and not isinstance(event, (bytes, str))
                and len(event) >= 2
            ):
                text = event[1]
            else:
                text = event
            messages.append(str(text))
        return messages

    def _command_interface(self) -> tuple[ModuleType, object]:
        if self._interface is None or self._command is None:
            message = "The simulator is not running."
            raise SimulatorRuntimeError(message)
        return self._interface, self._command

    def _set_tool_changed_pin(self, active: bool) -> None:
        """Setze den unverdrahteten Simulator-Handshake-Pin über ``halcmd``."""
        executable = shutil.which(self._halcmd_executable)
        if executable is None:
            message = "halcmd executable not found for the LinuxCNC tool-change handshake."
            raise SimulatorUnavailableError(message)
        value = "TRUE" if active else "FALSE"
        try:
            subprocess.run(
                [executable, "setp", "iocontrol.0.tool-changed", value],
                check=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2.0,
            )
        except (OSError, subprocess.SubprocessError) as error:
            message = "LinuxCNC tool-change acknowledgement could not be set."
            raise SimulatorRuntimeError(message) from error

    def _set_dry_run_spindle_gate(self, *, enabled: bool) -> None:
        """Schalte die Mesa-HAL-Sperre für die physische Spindelfreigabe.

        Simulatorprofile haben keine physische Spindelfreigabe. Für Mesa führt
        die generierte HAL-Datei ``spindle.0.on`` nur über ``and2.0.in1`` zur
        Hardware. Schlägt das Setzen fehl, scheitert der Start, statt einen
        Probelauf ohne nachweisbare Sperre auszuführen.
        """
        if self._profile.controller_type != "mesa":
            return
        executable = shutil.which(self._halcmd_executable)
        if executable is None:
            message = "halcmd executable not found for the dry-run spindle gate."
            raise SimulatorUnavailableError(message)
        value = "TRUE" if enabled else "FALSE"
        try:
            subprocess.run(
                [executable, "setp", "and2.0.in1", value],
                check=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2.0,
            )
        except (OSError, subprocess.SubprocessError) as error:
            message = "Die Probelauf-Spindelsperre konnte nicht gesetzt werden."
            raise SimulatorRuntimeError(message) from error

    def _mark_preview_changed(self) -> None:
        """Erhöhe die Vorschau-Revision nach einer service-initiierten Kontextänderung."""
        self._preview_revision += 1
        # The next status establishes the new context without a second increment.
        self._last_preview_context = None

    def _observe_preview_context(self, snapshot: Mapping[str, object]) -> None:
        """Erkenne Werkzeug- und WCS-Wechsel, die außerhalb einer API-Aktion passieren."""
        context = _preview_context(snapshot)
        if context is None:
            return
        if self._last_preview_context is not None and context != self._last_preview_context:
            self._preview_revision += 1
        self._last_preview_context = context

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
        "",
        "[DISPLAY]",
        "# halui is a headless LinuxCNC user interface for this service-owned service.",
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
        *(["HALFILE = LIB:basic_sim.tcl -no_use_hal_manualtoolchange"] if simulator else []),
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


def _render_mesa_ini(profile: MachineProfile) -> str:
    """Mesa benötigt keinen Simulator-HAL-Vorlauf, sonst dieselbe Kinematik."""
    return _render_ini(profile, simulator=False)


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


def _render_mesa_hal(profile: MachineProfile, warnings: tuple[str, ...]) -> str:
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
        "# Gates every physical spindle enable; the runtime closes it for dry runs.",
        "loadrt and2 count=1",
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
            "addf and2.0 servo-thread",
        ]
    )
    if servos:
        lines.extend(
            f"addf {axis}_pid.do-pid-calcs servo-thread" for axis in _servo_axis_names(profile)
        )
    lines.append(f"addf {prefix}.write servo-thread")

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
                    f"setp {prefix}.stepgen.{channel}.position-scale {_number_text(drive.position_scale)}",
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
            enable_pin = _gpio_pin(prefix, drive.enable_gpio, "out")
            pid = drive.pid
            lines.extend(
                [
                    "",
                    f"# {axis_name.upper()}: servo mapping encoder {drive.encoder_channel}, PWM {drive.pwm_channel}",
                    f"setp {prefix}.encoder.{encoder}.position-scale {_number_text(drive.position_scale)}",
                    f"setp {_gpio_parameter(prefix, drive.enable_gpio, 'is_output')} true",
                    f"setp {_gpio_parameter(prefix, drive.enable_gpio, 'invert_output')} {_hal_boolean(drive.invert_enable)}",
                    f"setp {axis_name}_pid.Pgain {_number_text(pid.p)}",
                    f"setp {axis_name}_pid.Igain {_number_text(pid.i)}",
                    f"setp {axis_name}_pid.Dgain {_number_text(pid.d)}",
                    f"setp {axis_name}_pid.FF0 {_number_text(pid.ff0)}",
                    f"setp {axis_name}_pid.deadband {_number_text(pid.deadband)}",
                    f"setp {axis_name}_pid.maxoutput {_number_text(pid.max_output)}",
                    f"net {axis_name}-position-command joint.{index}.motor-pos-cmd => {axis_name}_pid.command",
                    f"net {axis_name}-position-feedback {prefix}.encoder.{encoder}.position => {axis_name}_pid.feedback joint.{index}.motor-pos-fb",
                    f"net {axis_name}-servo-output {axis_name}_pid.output => {prefix}.pwmgen.{pwm}.value",
                    f"net {axis_name}-enable joint.{index}.amp-enable-out => {prefix}.pwmgen.{pwm}.enable {enable_pin}",
                ]
            )
        else:
            raise SimulatorRuntimeError(f"Mesa axis {axis_name} has no drive after validation.")
        _append_limit_wiring(lines, prefix, axis_name, index, axis.limits or {})

    estop_source = _input_pin(prefix, estop)
    lines.extend(
        [
            "",
            "# Hardware E-stop feedback is input-only; no output can bypass this chain.",
            f"net estop-feedback {estop_source} => iocontrol.0.emc-enable-in",
            "",
            "# Analog spindle setpoint and explicit, dry-run-gated enable output.",
            f"setp {prefix}.pwmgen.{_channel(spindle.pwm_channel)}.scale {_number_text(profile.spindle.rpm_max)}",
            f"setp {_gpio_parameter(prefix, spindle.enable_gpio, 'is_output')} true",
            f"setp {_gpio_parameter(prefix, spindle.enable_gpio, 'invert_output')} {_hal_boolean(spindle.invert_enable)}",
            f"net spindle-speed spindle.0.speed-out => {prefix}.pwmgen.{_channel(spindle.pwm_channel)}.value",
            "setp and2.0.in1 true",
            "net spindle-enable-command spindle.0.on => and2.0.in0",
            f"net spindle-enable and2.0.out => {prefix}.pwmgen.{_channel(spindle.pwm_channel)}.enable {_gpio_pin(prefix, spindle.enable_gpio, 'out')}",
        ]
    )
    probe = profile.probe
    if probe is not None:
        lines.extend(
            [
                "",
                "# Probe input is observation-only until a service-owned G38 cycle is active.",
                f"net probe-input {_input_pin(prefix, probe.input)} => motion.probe-input",
            ]
        )
    if profile.custom_hal_lines:
        lines.extend(
            ["", "# custom_hal.lines from the profile follow unchanged.", *profile.custom_hal_lines]
        )
    return "\n".join(lines) + "\n"


def _append_limit_wiring(
    lines: list[str], prefix: str, axis_name: str, index: int, limits: Mapping[str, InputSignal]
) -> None:
    targets = {"min": "neg-lim-sw-in", "max": "pos-lim-sw-in", "home": "home-sw-in"}
    for limit_name in ("min", "max", "home"):
        signal_value = limits.get(limit_name)
        if signal_value is None:
            continue
        lines.append(
            f"net {axis_name}-{limit_name}-switch {_input_pin(prefix, signal_value)} => joint.{index}.{targets[limit_name]}"
        )


def _mesa_warnings(profile: MachineProfile) -> tuple[str, ...]:
    axes_without_limits = [
        axis_name.upper() for axis_name, axis in profile.axes.items() if not axis.limits
    ]
    if not axes_without_limits:
        return ()
    axes_text = ", ".join(axes_without_limits)
    return (
        f"No limit switches are configured for axis {axes_text}; its movement limits are not wired.",
    )


def _servo_axis_names(profile: MachineProfile) -> tuple[str, ...]:
    return tuple(
        axis_name for axis_name, axis in profile.axes.items() if isinstance(axis.drive, ServoDrive)
    )


def _channel(value: int) -> str:
    return f"{value:02d}"


def _gpio_pin(prefix: str, gpio: int, direction: str) -> str:
    return f"{prefix}.gpio.{gpio:03d}.{direction}"


def _gpio_parameter(prefix: str, gpio: int, name: str) -> str:
    return f"{prefix}.gpio.{gpio:03d}.{name}"


def _input_pin(prefix: str, signal_value: InputSignal) -> str:
    suffix = "in-not" if signal_value.invert else "in"
    return _gpio_pin(prefix, signal_value.gpio, suffix)


def _hal_boolean(value: bool) -> str:
    return "true" if value else "false"


def _empty_io(
    *,
    probe: bool = False,
    probe_configured: bool = False,
    toolsetter_configured: bool = False,
    probe_parameters: dict[str, float] | None = None,
    estop_feedback: bool = False,
    spindle_enable: bool = False,
    warnings: list[str] | None = None,
) -> dict[str, object]:
    """Erzeuge den vollständigen, kuratierten I/O-Teilbaum ohne Ableitungen."""
    return {
        "limits": {
            "x": {"min": False, "max": False, "home": False},
            "y": {"min": False, "max": False, "home": False},
            "z": {"min": False, "max": False, "home": False},
        },
        "probe": probe,
        "probe_configured": probe_configured,
        "toolsetter_configured": toolsetter_configured,
        "probe_parameters": probe_parameters,
        "estop_feedback": estop_feedback,
        "spindle_enable": spindle_enable,
        "warnings": warnings or [],
    }


def _probe_configuration(probe: ProbeProfile | None) -> dict[str, object]:
    """Liefere nur lesbare Profilwerte für geführte Dialoge, niemals eine Freigabe."""
    if probe is None:
        return {
            "probe_configured": False,
            "toolsetter_configured": False,
            "probe_parameters": None,
        }
    return {
        "probe_configured": True,
        "toolsetter_configured": probe.toolsetter is not None,
        "probe_parameters": {
            "tip_diameter_mm": probe.tip_diameter_mm,
            "fast_feed_mm_min": probe.fast_feed_mm_min,
            "fine_feed_mm_min": probe.fine_feed_mm_min,
            "max_search_distance_mm": probe.max_search_distance_mm,
            "retract_distance_mm": probe.retract_distance_mm,
        },
    }


def _mesa_prefix(profile: MachineProfile) -> str:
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


def _call_command(command: object, method_name: str, *args: object) -> object:
    method = getattr(command, method_name, None)
    if not callable(method):
        message = f"LinuxCNC command object does not expose {method_name}()."
        raise SimulatorUnavailableError(message)
    return method(*args)


def _linuxcnc_constant(interface: ModuleType, name: str) -> int:
    value = getattr(interface, name, None)
    if isinstance(value, bool) or not isinstance(value, int):
        message = f"LinuxCNC python module does not expose integer constant {name}."
        raise SimulatorUnavailableError(message)
    return value


def _axis_index(axis: AxisName) -> int:
    return AXES.index(axis)


def _signed_velocity(direction: str, velocity_mm_min: float) -> float:
    velocity_mm_s = velocity_mm_min / 60.0
    return velocity_mm_s if direction == "plus" else -velocity_mm_s


def _signed_distance(direction: str, distance_mm: float) -> float:
    return distance_mm if direction == "plus" else -distance_mm


def _switch_mode_and_wait(interface: ModuleType, command: object, mode_name: str) -> None:
    """Wechsle den LinuxCNC-Taskmodus und warte begrenzt auf die Bestätigung."""
    _call_command(command, "mode", _linuxcnc_constant(interface, mode_name))
    completion = _call_command(command, "wait_complete", 0.5)
    error_status = _attribute(interface, "RCS_ERROR", None)
    if completion == -1 or (error_status is not None and completion == error_status):
        message = f"LinuxCNC did not complete the {mode_name} mode switch."
        raise SimulatorRuntimeError(message)


def _machine_busy(interface: ModuleType, stat: object) -> bool:
    interpreter_state = _integer(_attribute(stat, "interp_state", -1))
    busy_names = ("INTERP_READING", "INTERP_PAUSED", "INTERP_WAITING")
    busy_states = {
        _integer(_attribute(interface, name, -2))
        for name in busy_names
        if _attribute(interface, name, None) is not None
    }
    return interpreter_state in busy_states


def _status_snapshot(
    interface: ModuleType,
    stat: object,
    *,
    loaded_program: _LoadedProgram | None = None,
    single_block: bool | None = None,
    preview_revision: int = 0,
) -> dict[str, object]:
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
    program_name = _loaded_program_name(stat, loaded_program)
    effective_loaded_program = None
    if loaded_program is not None and loaded_program.name == program_name:
        effective_loaded_program = loaded_program

    return {
        "machine_state": _machine_state(interface, _integer(_attribute(stat, "task_state", 0))),
        "mode": _mode(interface, _integer(_attribute(stat, "task_mode", 0))),
        "busy": _machine_busy(interface, stat),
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
            "length_offset_mm": tool_offset[2],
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
            "current_a": None,
            "temp_c": None,
            "drive_fault": {"code": None, "text": None},
            "stale": True,
        },
        "program": _program(
            interface,
            stat,
            program_name,
            total_lines=(
                effective_loaded_program.total_lines
                if effective_loaded_program is not None
                else None
            ),
            single_block=single_block,
        ),
        "preview_revision": max(0, preview_revision),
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


def _program(
    interface: ModuleType,
    stat: object,
    program_name: str | None,
    *,
    total_lines: int | None = None,
    single_block: bool | None = None,
) -> dict[str, object]:
    """Übersetze Interpreterstatus und service-eigene Metadaten in den API-Vertrag."""
    state = _program_state(interface, stat, program_name)
    if state == "none":
        line: int | None = None
        total_lines = None
    else:
        motion_line = _attribute(stat, "motion_line", _attribute(stat, "current_line", 0))
        candidate_line = _integer(motion_line)
        # The contract represents an unavailable initial line as null, never as 0.
        line = candidate_line if candidate_line >= 1 else None

    normalized_total_lines = total_lines if _positive_integer(total_lines) else None
    if line is None or normalized_total_lines is None:
        progress: float | None = None
    else:
        progress = min(max(line / normalized_total_lines, 0.0), 1.0)
    effective_single_block = (
        _boolean(single_block, "single_block")
        if single_block is not None
        else bool(_attribute(stat, "single_block", False))
    )
    return {
        "state": state,
        "name": program_name if state != "none" else None,
        "line": line,
        "total_lines": normalized_total_lines,
        "progress": progress,
        "single_block": effective_single_block,
    }


def _program_state(interface: ModuleType, stat: object, program_name: str | None) -> str:
    """Mappe LinuxCNC-Interpreterzustände einschließlich wartendem M6 auf v1."""
    interpreter_state = _integer(_attribute(stat, "interp_state", -1))
    waiting_state = _integer(_attribute(interface, "INTERP_WAITING", -3))
    if interpreter_state == waiting_state and _integer(_attribute(stat, "tool_prepped", 0)) > 0:
        return "tool_change"
    if program_name is None:
        return "none"
    if interpreter_state == _integer(_attribute(interface, "INTERP_READING", -2)):
        return "running"
    paused_states = {
        _integer(_attribute(interface, name, -3))
        for name in ("INTERP_PAUSED", "INTERP_WAITING")
        if _attribute(interface, name, None) is not None
    }
    if interpreter_state in paused_states:
        return "paused"
    return "loaded"


def _loaded_program_name(stat: object, loaded_program: _LoadedProgram | None) -> str | None:
    """Bevorzuge die vom Service geladene Datei bis LinuxCNC sie im Status spiegelt."""
    stat_name = _program_name(_attribute(stat, "file", None))
    if loaded_program is None:
        return stat_name
    if stat_name is None or stat_name == loaded_program.name:
        return loaded_program.name
    # An external program change is authoritative, but its total line count is unknown.
    return stat_name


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
    name = Path(value).name
    return name if _safe_program_name(name) else None


_PROGRAM_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")


def _safe_program_name(value: object) -> bool:
    return isinstance(value, str) and _PROGRAM_NAME_PATTERN.fullmatch(value) is not None


def _positive_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _boolean(value: object, name: str) -> bool:
    if isinstance(value, bool):
        return value
    message = f"{name} must be a boolean."
    raise SimulatorRuntimeError(message)


def _preview_context(snapshot: Mapping[str, object]) -> tuple[str, int, float] | None:
    """Extrahiere die Vorschau-relevanten WCS- und Werkzeugdaten aus einem Status."""
    active_wcs = snapshot.get("active_wcs")
    tool = snapshot.get("tool")
    if not isinstance(active_wcs, str) or not isinstance(tool, Mapping):
        return None
    number = tool.get("number")
    length_offset_mm = tool.get("length_offset_mm")
    if not _positive_or_zero_integer(number):
        return None
    if isinstance(length_offset_mm, bool) or not isinstance(length_offset_mm, (int, float)):
        return None
    return active_wcs, cast(int, number), float(length_offset_mm)


def _preview_tool_table(value: object) -> dict[int, tuple[object, ...]]:
    """Forme LinuxCNCs nach Pocket indizierte ``tool_table`` für den Canon um."""
    if value is None:
        return {}
    entries: object
    if isinstance(value, Mapping):
        entries = value.items()
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        entries = enumerate(value)
    else:
        message = "LinuxCNC status contains an invalid tool_table."
        raise SimulatorRuntimeError(message)

    table: dict[int, tuple[object, ...]] = {}
    for pocket, raw_tool in cast(object, entries):
        if not _positive_or_zero_integer(pocket):
            message = "LinuxCNC tool_table contains an invalid pocket number."
            raise SimulatorRuntimeError(message)
        try:
            tool = tuple(cast(object, raw_tool))
        except TypeError as error:
            message = "LinuxCNC tool_table contains a non-sequence entry."
            raise SimulatorRuntimeError(message) from error
        # LinuxCNC tool_result: id, nine offsets, diameter, two angles, orientation.
        if len(tool) != 14:
            message = "LinuxCNC tool_table entry has an unsupported format."
            raise SimulatorRuntimeError(message)
        table[cast(int, pocket)] = tool
    return table


def _positive_or_zero_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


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
