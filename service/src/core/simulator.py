"""Verbindet den Service mit einem Lauf der Steuerung.

Status und Kommandos gehen durch den Maschinenprozess (ADR-0025). Der Service selbst ruft
LinuxCNC nie auf.
"""

from __future__ import annotations

import importlib.util
import logging
import shutil
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import Future
from datetime import datetime
from pathlib import Path
from typing import cast

from config.profile import MachineProfile, ProbeProfile
from core.configuration import (
    PARAMETER_DIRECTORY,
    PARAMETER_FILE_NAME,
    GeneratedSimulatorConfiguration,
    default_runtime_directory,
    generate_machine_configuration,
    gpio_pin,
    input_pin,
    mesa_prefix,
    mesa_warnings,
)
from core.custom_hal import read_custom_hal
from core.errors import (
    SimulatorRuntimeError,
    SimulatorStartupError,
    SimulatorUnavailableError,
    plain_reason,
)
from core.machine.control import (
    NO_RELEASE,
    STARTUP_TIMEOUT_SECONDS,
    Answer,
    Control,
    ControlFailure,
    ControlUnavailableError,
)
from core.machine.offsets import Offsets
from core.machine.run_directory import create_run_directory
from core.modbus import (
    NOT_MEASURED,
    ModbusRegisterSource,
    PymodbusRtuSource,
    SimulatedDrive,
    SpindleTelemetry,
    SpindleTelemetryPoller,
)
from core.operation_log import FaultLog, record
from core.parameter_file import ParameterFile
from core.preview.job import StartState, Vector
from core.program_check import Origin
from core.program_runner import MachineBasis
from core.run_copy import RunCopies
from core.state_machine import AXES, Activity, AxisName, ControlState, MachineState, ProgramState
from core.status_fields import add_field, spindle_field, tool_field
from core.tool_data import AbortedChange, ToolsInUse
from core.tool_table import ToolTableError, ToolTableSnapshot, ToolTableStore
from core.zero_points import ZeroPointMemory, ZeroPoints

_LOGGER = logging.getLogger("xoriand.runtime")

_NOWHERE = {axis: 0.0 for axis in AXES}

# Ohne Steuerung ist kein Wert gemessen. Die Oberfläche zeigt davon nur die Tätigkeit an.
_PLACEHOLDER: Mapping[str, object] = {
    "machine_state": "off",
    "mode": "manual",
    "homed": {axis: False for axis in AXES},
    "position": {"machine": _NOWHERE, "work": _NOWHERE, "dtg": _NOWHERE, "shifted": False},
    "active_wcs": "g54",
    "tool": {"number": 0, "length_offset_active": False, "length_offset_mm": 0.0},
    "overrides": {"feed": 100.0, "rapid": 100.0, "spindle": 100.0},
    "spindle": {"direction": "stopped", "rpm_set": 0.0, "switched_at": None},
    "program": {"state": "none", "name": None, "path": None, "line": None, "single_block": False},
    "active_gcodes": [],
    "active_mcodes": [],
    "feed_rate_set": 0.0,
}
# Dasselbe für die Felder, die der Service nicht weitergibt.
_INTERNAL_PLACEHOLDER: Mapping[str, object] = {
    **_PLACEHOLDER,
    "home_switches": {axis: False for axis in AXES},
    "commanded_position": _NOWHERE,
    "origin": {"position": _NOWHERE, "rotation_deg": 0.0, "g92_active": False},
    "tool_offset": _NOWHERE,
    "offsets": Offsets().as_document(),
    "revision": 0,
    "finished_command": None,
    "aborted_change": None,
    "run_interrupted": False,
}


def linuxcnc_available() -> bool:
    """Prüfe, ob LinuxCNC und seine Python-Schnittstelle vorhanden sind."""
    return shutil.which("linuxcnc") is not None and importlib.util.find_spec("linuxcnc") is not None


class SimulatorRuntime:
    """Ein Lauf der Steuerung mit seinem Profil, von ``start`` bis ``stop``."""

    def __init__(
        self,
        profile: MachineProfile,
        runtime_directory: Path | None = None,
        executable: str = "linuxcnc",
        startup_timeout_seconds: float = STARTUP_TIMEOUT_SECONDS,
        tool_table_store: ToolTableStore | None = None,
        halcmd_executable: str = "halcmd",
        telemetry_source: ModbusRegisterSource | None = None,
        custom_hal: Sequence[str] = (),
    ) -> None:
        if startup_timeout_seconds <= 0:
            message = "startup_timeout_seconds must be greater than zero."
            raise ValueError(message)
        self._profile = profile
        self._runtime_directory = runtime_directory or default_runtime_directory(profile)
        self._parameters = ParameterFile(
            self._runtime_directory / PARAMETER_FILE_NAME,
            in_force=self._in_force,
        )
        self._executable = executable
        self._halcmd_executable = halcmd_executable
        self._custom_hal = custom_hal
        self._obstacle = profile.obstacle
        self._tool_table_snapshot = ToolTableSnapshot(0, ())
        if tool_table_store is not None:
            try:
                self._tool_table_snapshot = tool_table_store.snapshot()
            except ToolTableError as error:
                # SAFETY: Only the control stays off. Without the service nobody would see why, and
                # an empty table would look as if there had never been a length.
                self._obstacle = self._obstacle or str(error)
        self._startup_timeout_seconds = startup_timeout_seconds
        self._generated: GeneratedSimulatorConfiguration | None = None
        self._control: Control | None = None
        self._start_failure: ControlFailure | None = None
        self._stopped = False
        self._faults = FaultLog(_LOGGER)
        self._mesa_io: dict[str, object] | str = {}
        """Die zuletzt gelesenen Ein- und Ausgänge oder warum sie sich nicht lesen ließen."""
        self._mesa_io_until = 0.0
        modbus_profile = profile.spindle.modbus
        if modbus_profile is None:
            self._telemetry_poller: SpindleTelemetryPoller | None = None
        else:
            source = telemetry_source
            if source is None:
                source = (
                    SimulatedDrive(modbus_profile, profile.spindle.rpm_max, self._wanted_rpm)
                    if modbus_profile.transport == "sim"
                    else PymodbusRtuSource(modbus_profile)
                )
            self._telemetry_poller = SpindleTelemetryPoller(modbus_profile, source)

    # ---- Lebenslauf --------------------------------------------------------------------------

    @property
    def generated_configuration(self) -> GeneratedSimulatorConfiguration | None:
        """Gib die zuletzt generierte Konfiguration zurück."""
        return self._generated

    def generate(self) -> GeneratedSimulatorConfiguration:
        """Lege einen neuen Laufordner an, ohne LinuxCNC zu starten."""
        if self._obstacle is not None:
            raise SimulatorRuntimeError(self._obstacle)
        # Die eigenen Zeilen des Rechners nennen Pins der Karte. Im Simulator gibt es sie nicht.
        is_real = self._profile.controller_type == "mesa"
        self._generated = generate_machine_configuration(
            self._profile,
            create_run_directory(self._runtime_directory),
            self._tool_table_snapshot,
            [*(read_custom_hal() if is_real else ()), *self._custom_hal],
        )
        return self._generated

    @property
    def control_state(self) -> ControlState:
        """Melde, ob die Steuerung startet, bereit oder ausgefallen ist."""
        if self._start_failure is not None:
            return "failed"
        return self._control.state if self._control is not None else "starting"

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
            generated = self._generated or self.generate()
            _require_linuxcnc_module()
            self._parameters.open(generated.runtime_directory / PARAMETER_DIRECTORY)
            self._control = Control(
                generated.ini_path,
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
        except Exception as error:
            # Alles, sonst bliebe der Zustand für immer „startet".
            # Kennt die Aufsicht die Ursache, steht sie schon dort, samt Ausgabe von LinuxCNC.
            if self._control is None or self._control.failure is None:
                cause = str(error)
                if isinstance(error, OSError):
                    where = f" ({error.filename})" if error.filename else ""
                    cause = f"{plain_reason(error)}{where}"
                self._start_failure = ControlFailure(cause)
                record("control", "error", cause)
            if self._control is not None:
                # Erst wenn vom gescheiterten Lauf nichts mehr übrig ist, darf ein neuer beginnen.
                self._control.stop()
            self._parameters.close()
            if isinstance(error, SimulatorRuntimeError):
                raise
            raise SimulatorStartupError(f"LinuxCNC ist nicht erreichbar: {error}") from error
        if self._telemetry_poller is not None:
            self._telemetry_poller.start()

    def stop(self) -> None:
        """Halte die Maschine an und beende LinuxCNC. Kehrt erst danach zurück."""
        self._stopped = True
        if self._control is not None:
            # SAFETY: Stops all motion and switches off before LinuxCNC ends. Nothing that can
            # wait, like the telemetry below, may come first.
            self._control.stop()
        self._parameters.close()
        if self._telemetry_poller is not None:
            self._telemetry_poller.stop()

    # ---- Kommandos ---------------------------------------------------------------------------

    def request(
        self, name: str, params: Mapping[str, object], sent_at: float | None = None
    ) -> Future[Answer]:
        """Schicke dem Maschinenprozess ein Kommando, siehe ``Control.request``."""
        if self._control is None:
            raise ControlUnavailableError("Die Steuerung ist nicht bereit.")
        return self._control.request(name, params, sent_at)

    @property
    def tools(self) -> ToolsInUse:
        """Nenne die Werkzeuge, mit denen LinuxCNC rechnet.

        SAFETY: ``G10 L1`` changes lengths there. The table of the service knows nothing of that.
        """
        reported = self._control.tools if self._control is not None else None
        return reported or ToolsInUse(self._tool_table_snapshot.as_tool_data())

    def write_tool_file(self, content: bytes) -> bytes:
        """Ersetze die Datei, aus der LinuxCNC die Tabelle lädt. Zurück kommt ihr alter Inhalt.

        Laden muss sie danach der Maschinenprozess.
        """
        path = (self._generated or self.generate()).tool_table_path
        previous = path.read_bytes()
        new = path.with_suffix(".new")
        new.write_bytes(content)
        new.replace(path)
        return previous

    def drain_events(self) -> list[dict[str, object]]:
        """Liefere Ausfälle und Meldungen des Maschinenprozesses genau einmal."""
        return self._control.drain_events() if self._control is not None else []

    def drain_telemetry_events(self) -> list[dict[str, object]]:
        """Liefere vom Telemetrie-Poller einmalig erzeugte Diagnoseereignisse."""
        if self._telemetry_poller is None:
            return []
        return self._telemetry_poller.drain_events()

    # ---- Status ------------------------------------------------------------------------------

    def read_state(self) -> MachineState:
        """Liefere, was für die Zulässigkeit eines Kommandos zählt, nach dem letzten Status."""
        return self._state_of(self._status())

    def _state_of(self, status: Mapping[str, object] | None) -> MachineState:
        if status is None:
            return MachineState(self._activity_without_control(), {})
        machine = _machine(status)
        program = cast(Mapping[str, object], machine["program"])
        return MachineState(
            activity=cast(Activity, status["activity"]),
            homed=cast(Mapping[str, bool], machine["homed"]),
            program_state=cast(ProgramState, program["state"]),
        )

    def position(self) -> Mapping[AxisName, float]:
        """Liefere die letzte Maschinenposition."""
        status = self._status()
        if status is None:
            raise ControlUnavailableError("Die Steuerung ist nicht bereit.")
        position = cast(Mapping[str, Mapping[AxisName, float]], _machine(status)["position"])
        return position["machine"]

    @property
    def tool_change(self) -> Mapping[str, int] | None:
        """Nenne die offene Anforderung eines Werkzeugs, falls LinuxCNC auf eines wartet."""
        status = self._status()
        if status is None:
            return None
        return cast(Mapping[str, int] | None, _machine(status)["tool_change"])

    @property
    def measured_at(self) -> float:
        """Nenne die Zeit, von der die Werte in ``snapshot`` sind. Platzhalter sind von jetzt."""
        measured_at = self._control.measured_at if self._control is not None else None
        return time.monotonic() if measured_at is None else measured_at

    def snapshot(self) -> dict[str, object]:
        """Liefere den Status der Maschine. Ohne Steuerung enthält er nur Platzhalter.

        Was sich nicht lesen lässt, fehlt.
        """
        status = self._status()
        if status is None:
            machine: Mapping[str, object] = _INTERNAL_PLACEHOLDER
            activity, release = self._activity_without_control(), dict(NO_RELEASE)
        else:
            machine = _machine(status)
            activity = cast(Activity, status["activity"])
            release = dict(cast(Mapping[str, object], status["release"]))
        snapshot = {name: machine[name] for name in _PLACEHOLDER if name in machine}
        snapshot |= {"activity": activity, "release": release}
        add_field(
            snapshot,
            "io",
            lambda: self._read_io(None if status is None else machine),
            self._faults,
        )
        add_field(
            snapshot,
            "spindle",
            lambda: spindle_field(
                cast(Mapping[str, object], machine["spindle"]), self._telemetry()
            ),
            self._faults,
        )
        add_field(snapshot, "tool", lambda: tool_field(machine), self._faults)
        add_field(
            snapshot,
            "link",
            lambda: self._links(activity, connected=status is not None, io_read="io" in snapshot),
            self._faults,
        )
        return snapshot

    def _status(self) -> Mapping[str, object] | None:
        # SAFETY: Never the last status of a failed control. It would show a standing or running
        # machine, whatever the real one is doing (B-09).
        return self._control.status if self._control is not None else None

    def _in_force(self) -> tuple[Offsets | None, object]:
        """Nenne die Versätze, die gelten, auch nach dem Ende der Steuerung noch die letzten, und
        die letzte MDI-Zeile, die LinuxCNC bis zu ihrem Ende ausgeführt hat."""
        status = self._control.last_status if self._control is not None else None
        if status is None:
            return None, None
        machine = _machine(status)
        offsets = Offsets.from_document(cast(Mapping[str, object], machine["offsets"]))
        return offsets, machine["finished_command"]

    def _activity_without_control(self) -> Activity:
        return "failed" if self.control_state == "failed" else "starting"

    def _links(self, activity: Activity, *, connected: bool, io_read: bool) -> dict[str, object]:
        """Beschreibe, wer gerade mit wem verbunden ist."""
        if self._profile.obstacle is not None:
            hostmot2 = "not_configured"
        elif self._profile.controller_type == "sim":
            hostmot2 = "sim"
        elif not connected:
            hostmot2 = "disconnected"
        else:
            hostmot2 = "connected" if io_read else "error"
        failure = None
        if not connected and activity == "failed":
            failure = self.control_failure or ControlFailure(
                "Die Steuerung wurde beendet.", during="operation"
            )
        return {
            "service": "connected",
            "linuxcnc": "connected" if connected else activity,
            "linuxcnc_failure": failure.as_document() if failure is not None else None,
            "hostmot2": hostmot2,
            "modbus": self._telemetry().link,
        }

    def _telemetry(self) -> SpindleTelemetry:
        """Liefere reine Messwerte; Modbus kann keinen Maschinenzustand verändern."""
        poller = self._telemetry_poller
        return NOT_MEASURED if poller is None else poller.snapshot()

    def _wanted_rpm(self) -> float:
        """Nenne die Drehzahl, die LinuxCNC gerade verlangt. Ohne Steuerung steht die Spindel."""
        machine = self.machine
        if machine is None:
            return 0.0
        spindle = cast(Mapping[str, object], machine["spindle"])
        if spindle["direction"] == "stopped":
            return 0.0
        override = cast(Mapping[str, float], machine["overrides"])["spindle"]
        return cast(float, spindle["rpm_set"]) * override / 100.0

    # ---- Ein- und Ausgänge -------------------------------------------------------------------

    def _read_io(self, machine: Mapping[str, object] | None) -> dict[str, object]:
        """Liefere die beobachteten Ein- und Ausgänge, ohne Steuerung nur Platzhalter."""
        if machine is None:
            return _empty_io(**_probe_configuration(self._profile.probe))
        if self._profile.controller_type == "sim":
            spindle = cast(Mapping[str, object], machine["spindle"])
            io = _empty_io(
                **_probe_configuration(self._profile.probe),
                estop_feedback=machine["machine_state"] != "estop",
                spindle_enable=spindle["direction"] != "stopped",
            )
        else:
            io = self._card_io()
        # SAFETY: The home switches as LinuxCNC sees them, not as somebody else reads the card. By
        # them it decides which way an axis sets off.
        tripped = cast(Mapping[str, bool], machine["home_switches"])
        limits = cast(Mapping[str, Mapping[str, bool]], io["limits"])
        return io | {"limits": {axis: {**limits[axis], "home": tripped[axis]} for axis in AXES}}

    def _card_io(self) -> dict[str, object]:
        """Liefere, was zuletzt an der Karte zu lesen war, höchstens 0,1 s alt."""
        if time.monotonic() >= self._mesa_io_until:
            pause = 0.1
            try:
                self._mesa_io = self._read_mesa_io()
            except Exception as error:
                # Ein hängendes halcmd hält den Service auf, jedes Mal eine Viertelsekunde.
                self._mesa_io, pause = str(error), 1.0
            self._mesa_io_until = time.monotonic() + pause
        if isinstance(self._mesa_io, str):
            # SAFETY: „Not active“ would be a lie about an end switch nobody could read.
            raise SimulatorRuntimeError(self._mesa_io)
        return self._mesa_io

    def _read_mesa_io(self) -> dict[str, object]:
        prefix = mesa_prefix(self._profile)
        values = _empty_io(
            warnings=list(mesa_warnings(self._profile)),
            **_probe_configuration(self._profile.probe),
        )
        limits = cast(dict[str, dict[str, bool]], values["limits"])
        for axis_name, axis in self._profile.axes.items():
            for name, signal_value in (axis.limits or {}).items():
                if name != "home":  # Den liest der Maschinenprozess.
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
        return values

    def _read_hal_bit(self, pin: str) -> bool:
        """Lese ein HAL-Bit ohne einen Wert zu schreiben oder eine Aktion auszulösen."""
        value = self._halcmd("getp", pin, timeout_seconds=0.25).strip().lower()
        if value in {"1", "true"}:
            return True
        if value in {"0", "false"}:
            return False
        raise SimulatorRuntimeError(f"Unexpected HAL boolean for {pin}: {value!r}.")

    def _halcmd(self, *arguments: str, timeout_seconds: float) -> str:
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

    # ---- Vorschau und Startprüfung -------------------------------------------------------------

    @property
    def run_copies(self) -> RunCopies:
        """Der Platz für Laufkopien, im Speicher neben der Parameterdatei."""
        return RunCopies(lambda: self._parameters.path.parent)

    @property
    def parameters_version(self) -> int:
        """Zähle die Änderungen an Nullpunkten."""
        return self._parameters.version

    @property
    def zero_points(self) -> ZeroPointMemory:
        """Nenne das Gedächtnis für die Nullpunkte, die der Bediener kennt."""
        return self._parameters.zero_points

    def origin_changed_at(self, wcs: str) -> datetime | None:
        """Sage, wann sich dieser Nullpunkt zuletzt änderte, ``None``, wenn vor dem Start."""
        return self._parameters.origin_changed_at(wcs)

    @property
    def machine(self) -> Mapping[str, object] | None:
        """Liefere, was der Maschinenprozess zuletzt über LinuxCNC sagte, ``None`` ohne ihn."""
        status = self._status()
        return None if status is None else _machine(status)

    @property
    def revision(self) -> int | None:
        """Nenne den Stand, für den eine Startprüfung jetzt gälte, ``None`` ohne Steuerung."""
        machine = self.machine
        return None if machine is None else cast(int, machine["revision"])

    def basis(self) -> MachineBasis:
        """Lies den Stand der Maschine, siehe ``MachineBasis``."""
        # SAFETY: One status for everything, and tools and files only afterwards. Whatever changed
        # since then, its revision is outdated.
        status = self._status()
        tools = self.tools
        machine = _INTERNAL_PLACEHOLDER if status is None else _machine(status)
        offsets = Offsets.from_document(cast(Mapping[str, object], machine["offsets"]))
        origin = cast(Mapping[str, object], machine["origin"])
        aborted = cast(Mapping[str, object] | None, machine["aborted_change"])
        # Diese Zeile liest die Parameterdatei, ``changed_at`` nennt danach ihren letzten Wechsel.
        parameters = self._parameters.read()
        return MachineBasis(
            state=self._state_of(status),
            revision=cast(int, machine["revision"]),
            program_path=cast(str | None, cast(Mapping[str, object], machine["program"])["path"]),
            start=StartState(
                # Von der Solllage aus rechnet auch LinuxCNC. Die gemessene liegt an jeder
                # wirklichen Achse ein paar Mikrometer daneben.
                position_mm=_vector(machine["commanded_position"]),
                offsets=offsets,
                tool=cast(int, cast(Mapping[str, object], machine["tool"])["number"]),
                spindle=tools.spindle,
            ),
            parameters=parameters,
            zero=ZeroPoints.read(parameters).with_offsets(offsets),
            origin=Origin(
                wcs=offsets.wcs,
                position=cast(Mapping[str, float], origin["position"]),
                rotation_deg=cast(float, origin["rotation_deg"]),
                g92_active=cast(bool, origin["g92_active"]),
                changed_at=self._parameters.origin_changed_at(offsets.wcs),
            ),
            overrides=cast(Mapping[str, float], machine["overrides"]),
            tools={tool.number: tool for tool in tools.tools},
            aborted_change=AbortedChange.from_document(aborted) if aborted is not None else None,
            run_interrupted=cast(bool, machine["run_interrupted"]),
            finished_command=machine["finished_command"],
            ini=self._generated.ini_path.read_bytes() if self._generated is not None else b"",
        )


def _vector(position: object) -> Vector:
    axes = cast(Mapping[str, float], position)
    return axes["x"], axes["y"], axes["z"]


def _machine(status: Mapping[str, object]) -> Mapping[str, object]:
    return cast(Mapping[str, object], status["machine"])


def _empty_io(
    *,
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
        "probe": False,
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


def _require_linuxcnc_module() -> None:
    """Nenne vor dem Start, was dem Maschinenprozess sonst erst nach 20 s fehlte."""
    if importlib.util.find_spec("linuxcnc") is None:
        message = (
            "Das Python-Modul von LinuxCNC fehlt. Entweder ist LinuxCNC nicht installiert, oder "
            "die virtuelle Umgebung wurde ohne --system-site-packages angelegt."
        )
        raise SimulatorUnavailableError(message)
