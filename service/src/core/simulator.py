"""Laufzeitadapter zu LinuxCNC: Prozess, Kommandos und Status.

Neben ``core`` lädt kein Modul des Service das Python-Modul ``linuxcnc``.
"""

from __future__ import annotations

import importlib
import importlib.util
import math
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import cast

from config.profile import MachineProfile, ProbeProfile
from core.configuration import (
    PARAMETER_FILE_NAME,
    GeneratedSimulatorConfiguration,
    default_runtime_directory,
    generate_machine_configuration,
    gpio_pin,
    input_pin,
    mesa_prefix,
    mesa_warnings,
    number_text,
)
from core.errors import SimulatorRuntimeError, SimulatorStartupError, SimulatorUnavailableError
from core.machine.control import (
    NO_RELEASE,
    STARTUP_TIMEOUT_SECONDS,
    Control,
    ControlFailure,
    ControlUnavailableError,
)
from core.machine.release_chain import SPINDLE_ALLOWED_PIN
from core.machine.run_directory import create_run_directory
from core.modbus import (
    ModbusRegisterSource,
    PymodbusRtuSource,
    SpindleTelemetryPoller,
    simulated_source,
)
from core.operation_log import record
from core.preview import PreviewContext
from core.probe import Direction, ProbeKind
from core.state_machine import (
    AXES,
    AxisName,
    ControlState,
    MachineMode,
    MachinePowerState,
    MachineState,
)
from core.tool_table import ToolTableSnapshot, ToolTableStore

# Das Python-Modul von LinuxCNC wartet 5 s auf eine Quittung und meldet danach keinen Fehler.
_COMMAND_LOST_AFTER_SECONDS = 4.0


@dataclass(frozen=True)
class _LoadedProgram:
    """Service-eigene Metadaten zum in LinuxCNC geöffneten Programm."""

    name: str
    path: Path
    total_lines: int


def linuxcnc_available() -> bool:
    """Prüfe, ob Prozess und Python-Schnittstelle verfügbar sind."""
    return shutil.which("linuxcnc") is not None and importlib.util.find_spec("linuxcnc") is not None


class SimulatorRuntime:
    """Verbindet den Service mit einem Lauf der Steuerung und übersetzt Status und Kommandos."""

    def __init__(
        self,
        profile: MachineProfile,
        runtime_directory: Path | None = None,
        executable: str = "linuxcnc",
        startup_timeout_seconds: float = STARTUP_TIMEOUT_SECONDS,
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
        self._control: Control | None = None
        self._start_failure: ControlFailure | None = None
        self._stopped = False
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
        self._last_diagnostics: tuple[dict[str, object], dict[str, object]] | None = None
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
        """Lege einen neuen Laufordner an, ohne LinuxCNC zu starten."""
        self._generated = generate_machine_configuration(
            self._profile,
            create_run_directory(self._runtime_directory),
            self._tool_table_snapshot,
        )
        return self._generated

    @property
    def control_state(self) -> ControlState:
        """Melde, ob die Steuerung startet, bereit oder ausgefallen ist."""
        if self._start_failure is not None:
            return "failed"
        if self._control is None:
            return "starting"
        state = self._control.state
        # Bereit ist sie für den Service erst, wenn er selbst mit LinuxCNC verbunden ist.
        return "starting" if state == "connected" and self._stat is None else state

    @property
    def control_failure(self) -> ControlFailure | None:
        """Nenne die Ursache, wenn die Steuerung ausgefallen ist."""
        if self._start_failure is not None or self._control is None:
            return self._start_failure
        return self._control.failure

    def start(self) -> None:
        """Starte die Steuerung und warte, bis sie bereit ist."""
        if self._control is not None or self._stopped:
            message = "Every runtime starts its control only once."
            raise SimulatorRuntimeError(message)
        try:
            interface = _load_linuxcnc_interface()
            self._control = Control(
                (self._generated or self.generate()).ini_path,
                executable=self._executable,
                startup_timeout_seconds=self._startup_timeout_seconds,
            )
            # ``stop`` kann aus einem anderen Thread kommen. Es setzt erst den Merker und sieht
            # dann nach der Steuerung, hier ist es umgekehrt. Eine Seite bemerkt die andere immer.
            if self._stopped:
                self._control.stop()  # sonst wartete die nächste Zeile auf einen Start ohne Ende
            else:
                self._control.start()
            self._control.wait_until_connected()
            self._attach(interface)
        except Exception as error:
            # Alles, auch der eigene Fehlertyp des Moduls linuxcnc: Sonst bliebe der Zustand für
            # immer „startet".
            # Kennt die Aufsicht die Ursache, steht sie schon dort, samt Ausgabe von LinuxCNC.
            if self._control is None or self._control.failure is None:
                self._start_failure = ControlFailure(str(error))
                record("control", "error", str(error))
            if self._control is not None:
                # Erst wenn vom gescheiterten Lauf nichts mehr übrig ist, darf ein neuer beginnen.
                self._control.stop()
            if isinstance(error, SimulatorRuntimeError):
                raise
            raise SimulatorStartupError(f"LinuxCNC ist nicht erreichbar: {error}") from error
        if self._telemetry_poller is not None:
            self._telemetry_poller.start()

    def _attach(self, interface: ModuleType) -> None:
        """Verbinde den Service mit dem laufenden LinuxCNC. Vorher gäbe es nur alten Speicher."""
        self._interface = interface
        self._command = _interface_object(interface, "command")
        self._error_channel = _interface_object(interface, "error_channel")
        stat = _interface_object(interface, "stat")
        _poll_status(stat)
        self._stat = stat

    def stop(self) -> None:
        """Halte die Maschine an und beende LinuxCNC. Kehrt erst danach zurück."""
        self._stopped = True
        # SAFETY: From here on no command and no status may touch the old instance any more.
        self._stat = None
        self._command = None
        self._error_channel = None
        self._interface = None
        self._loaded_program = None
        if self._control is not None:
            # SAFETY: Stops all motion and switches off before LinuxCNC ends. Nothing that can
            # wait, like the telemetry below, may come first.
            self._control.stop()
        if self._telemetry_poller is not None:
            self._telemetry_poller.stop()

    @property
    def _connected(self) -> bool:
        return self.control_state == "connected"

    def _live_status(self) -> tuple[ModuleType, object]:
        """Liefere den frisch gelesenen Status, aber nie den einer ausgefallenen Steuerung.

        Nach einem Ausfall bleibt der gemeinsame Speicher lesbar und zeigt den letzten Stand der
        toten Instanz (B-09).
        """
        # Erst festhalten, dann prüfen: ``stop`` verwirft beides in einem anderen Thread.
        interface, stat = self._interface, self._stat
        if not self._connected or interface is None or stat is None:
            message = "Die Steuerung ist nicht bereit."
            raise ControlUnavailableError(message)
        _poll_status(stat)
        return interface, stat

    def snapshot(self) -> dict[str, object]:
        """Liefere den vollständigen Status. Ohne Steuerung enthält er nur Platzhalter."""
        try:
            interface, stat = self._live_status()
        except ControlUnavailableError:
            return self._placeholder_snapshot()
        snapshot = _status_snapshot(
            interface,
            stat,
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
        snapshot["release"] = self._control.release if self._control else dict(NO_RELEASE)
        return snapshot

    def _placeholder_snapshot(self) -> dict[str, object]:
        """Baue einen vertragsgültigen Status ohne LinuxCNC. Kein Wert darin ist gemessen."""
        failure = self.control_failure
        # Ohne ein einziges Statusfeld liefert die Übersetzung lauter Ruhewerte: aus, manuell,
        # nicht referenziert, kein Programm.
        snapshot = _status_snapshot({}, {}, preview_revision=self._preview_revision)
        links: dict[str, object] = {
            "service": "connected",
            "linuxcnc": self.control_state,
            "linuxcnc_failure": None,
            "hostmot2": "sim" if self._profile.controller_type == "sim" else "disconnected",
        }
        if self.control_state == "failed":
            if failure is None:
                failure = ControlFailure("Die Steuerung wurde beendet.", during="operation")
            links["linuxcnc_failure"] = failure.as_document()
        snapshot["io"] = _empty_io(**_probe_configuration(self._profile.probe))
        self._apply_spindle_telemetry(snapshot, links)
        snapshot["link"] = links
        snapshot["release"] = dict(NO_RELEASE)
        return snapshot

    def _apply_spindle_telemetry(
        self, snapshot: dict[str, object], links: dict[str, object]
    ) -> None:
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
    ) -> tuple[dict[str, object], dict[str, object]]:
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
                _connected_links("sim"),
            )

        now = time.monotonic()
        if self._last_diagnostics is not None and now - self._last_diagnostics_at < 0.1:
            return self._last_diagnostics
        diagnostics, links = self._mesa_diagnostic_snapshot()
        self._last_diagnostics_at = now
        self._last_diagnostics = (diagnostics, links)
        return diagnostics, links

    def _mesa_diagnostic_snapshot(self) -> tuple[dict[str, object], dict[str, object]]:
        prefix = mesa_prefix(self._profile)
        values = _empty_io(
            warnings=list(mesa_warnings(self._profile)),
            **_probe_configuration(self._profile.probe),
        )
        try:
            for axis_name, axis in self._profile.axes.items():
                for name, signal_value in (axis.limits or {}).items():
                    limits = cast(dict[str, dict[str, bool]], values["limits"])
                    limits[axis_name][name] = self._read_hal_bit(input_pin(prefix, signal_value))
            estop = self._profile.estop_feedback
            if estop is not None:
                values["estop_feedback"] = self._read_hal_bit(input_pin(prefix, estop))
            probe = self._profile.probe
            if probe is not None:
                values["probe"] = self._read_hal_bit(input_pin(prefix, probe.input))
            analog = self._profile.spindle.analog
            if analog is not None:
                values["spindle_enable"] = self._read_hal_bit(
                    gpio_pin(prefix, analog.enable_gpio, "out")
                )
        except SimulatorRuntimeError as error:
            warnings = cast(list[str], values["warnings"])
            warnings.append(f"HostMot2 I/O read failed: {error}")
            return values, _connected_links("error")
        return values, _connected_links("connected")

    def _read_hal_bit(self, pin: str) -> bool:
        """Lese ein HAL-Bit ohne einen Wert zu schreiben oder eine Aktion auszulösen."""
        value = self._halcmd("getp", pin, timeout_seconds=0.25).strip().lower()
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
        # Ohne laufendes LinuxCNC stürzt der Vorschauinterpreter beim ersten Werkzeug ab, und mit
        # ihm der ganze Service. Bis LP-4 ihn in einen eigenen Prozess verlegt, gilt deshalb:
        # keine Steuerung, keine Vorschau.
        _interface, stat = self._live_status()
        return PreviewContext(
            active_wcs=_wcs(_integer(_attribute(stat, "g5x_index", 1))),
            parameter_file=self._runtime_directory / PARAMETER_FILE_NAME,
            wcs_offset_mm=(0.0, 0.0, 0.0),
            tool_length_offset_mm=(0.0, 0.0, 0.0),
            tool_table=self._tool_table_snapshot.as_preview_tool_table(),
        )

    def read_state(self) -> MachineState:
        """Lies den vollständigen Zustand für die verbindliche Zustandsmaschine."""
        interface, stat = self._live_status()
        actual_position = _coordinates(
            _attribute(stat, "actual_position", _attribute(stat, "position", ()))
        )
        machine_state = cast(
            MachinePowerState,
            _machine_state(interface, _integer(_attribute(stat, "task_state", 0))),
        )
        mode = cast(
            MachineMode,
            _mode(interface, _integer(_attribute(stat, "task_mode", 0))),
        )
        return MachineState(
            machine_state=machine_state,
            mode=mode,
            homed=_axis_flags(_attribute(stat, "homed", ())),
            busy=_machine_busy(interface, stat),
            position=_position(actual_position),
            program_state=_program_state(
                interface,
                stat,
                _loaded_program_name(stat, self._loaded_program),
            ),
        )

    def enable(self) -> None:
        """Lass den Maschinenprozess einschalten. Er meldet sich, falls es scheitert."""
        # SAFETY: Never switch on from here. Only the machine process re-arms the release chain,
        # and a hardware E-stop input remains authoritative for LinuxCNC.
        if self._control is None or not self._connected:
            raise ControlUnavailableError("Die Steuerung ist nicht bereit.")
        self._control.enable()

    def disable(self) -> None:
        """Brich Bewegungen ab und schalte die Maschine aus. Kehrt erst danach zurück."""
        if self._control is None or not self._connected:
            raise ControlUnavailableError("Die Steuerung ist nicht bereit.")
        # SAFETY: First of all, nothing may delay it. The machine process aborts every motion.
        self._control.disable()
        self._withdraw_tool_change()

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
        return self._read_hal_bit(input_pin(mesa_prefix(self._profile), probe.input))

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
        self.mdi_execute(f"G91 G0 {axis.upper()}{number_text(signed_distance)} G90")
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
            f"{axis.upper()}{number_text(value)}" for axis, value in values.items()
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
            f"G38.2 {axis.upper()}{number_text(signed_distance)} F{number_text(feed_mm_min)}",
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
            self.mdi_execute(f"G91 G0 Z{number_text(z_lift_mm)} G90 M5")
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
        # SAFETY: Abort covers a running program and an M6 wait irrespective of mode/state.
        _call_command(command, "abort")
        self._withdraw_tool_change()

    def _withdraw_tool_change(self) -> None:
        """Nimm eine Quittung zurück, die nach einem Abbruch für den nächsten Wechsel gälte."""
        if self._tool_change_ack_pulsed:
            with suppress(SimulatorRuntimeError):
                self._set_tool_changed_pin(False)
            self._tool_change_ack_pulsed = False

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
        if self._connected:
            _interface, command = self._command_interface()
            # SAFETY: The state machine permits this reload only while the interpreter is idle.
            _call_command(command, "load_tool_table")
        self._tool_table_snapshot = snapshot
        self._mark_preview_changed()

    def pending_tool_change_number(self) -> int | None:
        """Lies eine wartende, manuell zu quittierende M6-Anforderung aus LinuxCNC."""
        if not self._connected:
            return None
        interface, stat = self._live_status()
        waiting = _integer(_attribute(stat, "interp_state", -1)) == _integer(
            _attribute(interface, "INTERP_WAITING", -2)
        )
        requested_tool = _integer(_attribute(stat, "tool_prepped", 0))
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
        if error_channel is None or not self._connected:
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

    def drain_control_events(self) -> list[dict[str, str]]:
        """Liefere Ausfälle und gescheiterte Abläufe der Steuerung genau einmal."""
        return self._control.drain_events() if self._control is not None else []

    def _command_interface(self) -> tuple[ModuleType, object]:
        # SAFETY: A command to a dead milltask blocks this process for five seconds and does
        # nothing. Until LP-3 moves all commands, at least never send one to a failed control.
        interface, command = self._interface, self._command
        if not self._connected or interface is None or command is None:
            message = "Die Steuerung ist nicht bereit."
            raise ControlUnavailableError(message)
        return interface, command

    def _halcmd(self, *arguments: str, timeout_seconds: float = 2.0) -> str:
        """Führe ``halcmd`` aus und liefere seine Ausgabe."""
        try:
            process = subprocess.Popen(
                [self._halcmd_executable, *arguments],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        except OSError as error:
            raise SimulatorUnavailableError(f"halcmd lässt sich nicht starten: {error}") from error
        try:
            output, errors = process.communicate(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            # SAFETY: Never SIGKILL. It could hit halcmd while it holds the lock of the whole HAL,
            # and then every program that uses HAL hangs. SIGTERM waits for the lock.
            process.terminate()
            threading.Thread(target=process.communicate, daemon=True).start()
            raise SimulatorRuntimeError(f"halcmd {arguments[0]} antwortet nicht.") from None
        if process.returncode != 0:
            raise SimulatorRuntimeError(errors.strip() or f"halcmd {arguments[0]} ist gescheitert.")
        return output

    def _set_tool_changed_pin(self, active: bool) -> None:
        """Setze den unverdrahteten Simulator-Handshake-Pin über ``halcmd``."""
        self._halcmd("setp", "iocontrol.0.tool-changed", "TRUE" if active else "FALSE")

    def _set_dry_run_spindle_gate(self, *, enabled: bool) -> None:
        """Schalte die Mesa-HAL-Sperre für die physische Spindelfreigabe.

        Simulatorprofile haben keine physische Spindelfreigabe. Für Mesa führt
        die generierte HAL-Datei ``spindle.0.on`` nur über die Freigabekette zur
        Hardware. Schlägt das Setzen fehl, scheitert der Start, statt einen
        Probelauf ohne nachweisbare Sperre auszuführen.
        """
        if self._profile.controller_type != "mesa":
            return
        self._halcmd("setp", SPINDLE_ALLOWED_PIN, "TRUE" if enabled else "FALSE")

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


def _load_linuxcnc_interface() -> ModuleType:
    try:
        return importlib.import_module("linuxcnc")
    except ModuleNotFoundError as error:
        message = (
            "Das Python-Modul von LinuxCNC fehlt. Entweder ist LinuxCNC nicht installiert, oder "
            "die virtuelle Umgebung wurde ohne --system-site-packages angelegt."
        )
        raise SimulatorUnavailableError(message) from error


def _interface_object(interface: ModuleType, name: str) -> object:
    factory = cast("Callable[[], object] | None", getattr(interface, name, None))
    if not callable(factory):
        message = f"LinuxCNC python module does not expose {name}()."
        raise SimulatorUnavailableError(message)
    return factory()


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
    started = time.monotonic()
    result = method(*args)
    if time.monotonic() - started > _COMMAND_LOST_AFTER_SECONDS:
        # SAFETY: The module gives up after five seconds and reports nothing. The operator must
        # not read "accepted" for a stop that never arrived.
        message = f"LinuxCNC hat {method_name} nicht angenommen."
        raise ControlUnavailableError(message)
    return result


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


def _machine_busy(interface: ModuleType | Mapping[str, object], stat: object) -> bool:
    interpreter_state = _integer(_attribute(stat, "interp_state", -1))
    busy_names = ("INTERP_READING", "INTERP_PAUSED", "INTERP_WAITING")
    busy_states = {
        _integer(_attribute(interface, name, -2))
        for name in busy_names
        if _attribute(interface, name, None) is not None
    }
    return interpreter_state in busy_states


def _connected_links(hostmot2: str) -> dict[str, object]:
    """Beschreibe die Verbindungen einer bereiten Steuerung."""
    return {
        "service": "connected",
        "linuxcnc": "connected",
        "linuxcnc_failure": None,
        "hostmot2": hostmot2,
    }


def _status_snapshot(
    interface: ModuleType | Mapping[str, object],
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


def _machine_state(interface: ModuleType | Mapping[str, object], value: int) -> str:
    if value == _integer(_attribute(interface, "STATE_ESTOP", -1)):
        return "estop"
    if value == _integer(_attribute(interface, "STATE_ON", -1)):
        return "on"
    return "off"


def _mode(interface: ModuleType | Mapping[str, object], value: int) -> str:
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
    interface: ModuleType | Mapping[str, object],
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


def _program_state(
    interface: ModuleType | Mapping[str, object], stat: object, program_name: str | None
) -> str:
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
