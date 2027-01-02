"""Verbindet den Service mit einem Lauf der Steuerung.

Status und Kommandos gehen durch den Maschinenprozess (ADR-0025). Der Service selbst ruft
LinuxCNC nie auf.
"""

from __future__ import annotations

import importlib.util
import logging
import shutil
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import Future
from pathlib import Path
from typing import cast

from config.inputs import uses_by_input
from config.profile import MachineProfile, SwitchHoming
from core.configuration import (
    PARAMETER_FILE_NAME,
    GeneratedConfiguration,
    default_runtime_directory,
    generate_machine_configuration,
    release_timing,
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
    InstalledStarter,
    OwnStarter,
    StarterAccess,
)
from core.machine.offsets import Offsets
from core.machine.order import StartOrder
from core.machine.run_directory import RUNS_DIRECTORY, create_run_directory
from core.machine_data import measured_with
from core.machine_notes import MachineNotes
from core.modbus import (
    NOT_MEASURED,
    ModbusRegisterSource,
    PymodbusRtuSource,
    SimulatedDrive,
    SpindleTelemetry,
    SpindleTelemetryPoller,
)
from core.operation_log import FaultLog, record
from core.parameter_file import ParameterFile, folder_in_memory
from core.preview.job import StartState, Vector
from core.program_runner import MachineBasis
from core.run_copy import RunCopies
from core.state_machine import AXES, Activity, AxisName, ControlState, MachineState, ProgramState
from core.status_fields import add_field, spindle_field, tool_field
from core.tool_data import AbortedChange, ToolsInUse
from core.tool_table import ToolTableError, ToolTableSnapshot, ToolTableStore
from core.zero_history import ZeroHistory
from core.zero_points import ZeroPointMemory, ZeroPoints

_LOGGER = logging.getLogger("xoriand.runtime")

_NOWHERE = {axis: 0.0 for axis in AXES}

# Ohne Steuerung ist kein Wert gemessen. Die Oberfläche zeigt davon nur die Tätigkeit an.
_PLACEHOLDER: Mapping[str, object] = {
    "machine_state": "off",
    "mode": "manual",
    "homed": {axis: False for axis in AXES},
    "position": {"machine": _NOWHERE, "work": _NOWHERE, "dtg": _NOWHERE, "shifted": False},
    "z_lock": None,
    "setup": None,
    "active_wcs": "g54",
    "tool": {"number": 0, "length_offset_active": False, "length_offset_mm": 0.0},
    "overrides": {"feed": 100.0, "rapid": 100.0, "spindle": 100.0},
    "spindle": {"direction": "stopped", "rpm_set": 0.0, "rpm_word": 0.0, "switched_at": None},
    "program": {
        "state": "none",
        "mode": None,
        "name": None,
        "path": None,
        "line": None,
        "single_block": False,
    },
    "active_gcodes": [],
    "active_mcodes": [],
    "feed_rate_set": 0.0,
}
# Dasselbe für die Felder, die der Service nicht weitergibt.
_INTERNAL_PLACEHOLDER: Mapping[str, object] = {
    **_PLACEHOLDER,
    "home_switches": {axis: False for axis in AXES},
    "commanded_position": _NOWHERE,
    "tool_offset": _NOWHERE,
    "offsets": Offsets().as_document(),
    "revision": 0,
    "finished_command": None,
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
        data_directory: Path | None = None,
        executable: str = "linuxcnc",
        startup_timeout_seconds: float = STARTUP_TIMEOUT_SECONDS,
        tool_table_store: ToolTableStore | None = None,
        telemetry_source: ModbusRegisterSource | None = None,
        custom_hal: Sequence[str] = (),
        starter_socket: Path | None = None,
    ) -> None:
        """``runtime_directory`` ist für die Laufordner, ``data_directory`` für alles, was an der
        Maschine eingerichtet ist (ADR-0030). Ohne Angabe ist es derselbe. Mit ``starter_socket``
        gehört LinuxCNC einem anderen Konto, und die Laufordner liegen dort (ADR-0033)."""
        if startup_timeout_seconds <= 0:
            message = "startup_timeout_seconds must be greater than zero."
            raise ValueError(message)
        self._profile = profile
        self._runtime_directory = runtime_directory or default_runtime_directory(profile)
        self._parameters = ParameterFile(
            (data_directory or self._runtime_directory) / PARAMETER_FILE_NAME,
            in_force=self._in_force,
            measured_with=measured_with(profile),
        )
        self._custom_hal = custom_hal
        self._starter: StarterAccess = (
            OwnStarter(
                self._runtime_directory,
                folder_in_memory(self._runtime_directory / RUNS_DIRECTORY),
                executable=executable,
                extra_hal=custom_hal,
            )
            if starter_socket is None
            else InstalledStarter(starter_socket)
        )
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
        self._control: Control | None = None
        self._start_failure: ControlFailure | None = None
        self._stopped = False
        self._faults = FaultLog(_LOGGER)
        self.run_copies = RunCopies(_CopyPlace(self))
        """Legt Laufkopien dort an, wo LinuxCNC sie öffnen darf."""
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
    def ini(self) -> str | None:
        """Nenne die INI, mit der LinuxCNC läuft oder zuletzt lief."""
        return self._control.ini if self._control is not None else None

    def generate(self, directory: Path | None = None) -> GeneratedConfiguration:
        """Schreibe die Dateien, ohne LinuxCNC zu starten, nach ``directory`` oder in einen eigenen
        Laufordner.

        Das ist zum Nachsehen und für die Prüfung vor einem Profilwechsel oder Update. Im Betrieb
        schreibt sie der Starter.
        """
        order = self._order()
        return generate_machine_configuration(
            self._profile,
            directory or create_run_directory(self._runtime_directory),
            order.tool_table,
            # Die eigenen Zeilen des Rechners nennen Pins der Karte. Im Simulator gibt es sie nicht.
            [*(read_custom_hal() if self._profile.has_card else ()), *self._custom_hal],
            order.last_tools,
        )

    def _order(self, parameters: bytes = b"") -> StartOrder:
        """Fasse zusammen, womit LinuxCNC beginnen soll."""
        if self._obstacle is not None:
            raise SimulatorRuntimeError(self._obstacle)
        notes = self._parameters.stored_notes()
        probe = None if self._profile.probe is None else self._profile.probe.tool
        return StartOrder(
            self._profile.document,
            self._tool_table_snapshot.as_linuxcnc_file(notes.tool_deviations),
            notes.maybe_in(probe, is_real=self._profile.has_card),
            parameters.decode("utf-8"),
        )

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
            self._order()  # Lieber gleich ablehnen, bevor sich etwas ändert.
            _require_linuxcnc_module()
            self._control = Control(
                self._order(self._parameters.prepare()),
                self._starter,
                startup_timeout_seconds=self._startup_timeout_seconds,
                silent_after_seconds=release_timing(self._profile).silent_after,
            )
            # ``stop`` kann aus einem anderen Thread kommen. Es setzt erst den Merker und sieht
            # dann nach der Steuerung, hier ist es umgekehrt. Eine Seite bemerkt die andere immer.
            if self._stopped:
                self._control.stop()  # sonst wartete die nächste Zeile auf einen Start ohne Ende
            else:
                self._control.start()
            self._parameters.open(self._control.wait_until_launched())
            self._control.wait_until_connected()
            self._parameters.control_is_ready()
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

    @property
    def running_control(self) -> Control:
        """Nenne die Steuerung, falls es eine gibt."""
        if self._control is None:
            raise ControlUnavailableError("Die Steuerung ist nicht bereit.")
        return self._control

    # ---- Kommandos ---------------------------------------------------------------------------

    def request(
        self, name: str, params: Mapping[str, object], sent_at: float | None = None
    ) -> Future[Answer]:
        """Schicke dem Maschinenprozess ein Kommando, siehe ``Control.request``."""
        return self.running_control.request(name, params, sent_at)

    @property
    def tools(self) -> ToolsInUse:
        """Nenne die Werkzeuge, mit denen LinuxCNC rechnet.

        SAFETY: ``G10 L1`` changes lengths there. The table of the service knows nothing of that.
        """
        reported = self._control.tools if self._control is not None else None
        return reported or ToolsInUse(self._tool_table_snapshot.as_tool_data())

    @property
    def tools_in_linuxcnc(self) -> ToolsInUse | None:
        """Nenne die Werkzeuge, die LinuxCNC gemeldet hat, ``None``, solange es keines tat."""
        return self._control.tools if self._control is not None else None

    def write_tool_file(self, content: bytes) -> bytes:
        """Ersetze die Datei, aus der LinuxCNC die Tabelle lädt, siehe
        ``Control.replace_tool_file``."""
        return self.running_control.replace_tool_file(content)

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
            release = dict(_release(status))
        snapshot = {name: machine[name] for name in _PLACEHOLDER if name in machine}
        snapshot |= {"activity": activity, "release": release}
        add_field(
            snapshot,
            "io",
            lambda: self._read_io(status),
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
        add_field(snapshot, "probing", lambda: self._read_probing(machine, status), self._faults)
        add_field(
            snapshot,
            "link",
            lambda: self._links(activity, status),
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

    def _links(self, activity: Activity, status: Mapping[str, object] | None) -> dict[str, object]:
        """Beschreibe, wer gerade mit wem verbunden ist."""
        connected = status is not None
        if self._profile.obstacle is not None:
            hostmot2 = "not_configured"
        elif self._profile.controller_type == "sim":
            hostmot2 = "sim"
        else:
            # Fällt die Karte aus, endet die Steuerung.
            hostmot2 = "connected" if connected else "disconnected"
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

    def _read_io(self, status: Mapping[str, object] | None) -> dict[str, object]:
        """Liefere die beobachteten Ein- und Ausgänge, ohne Steuerung nur, was angeschlossen ist."""
        inputs: Mapping[str, bool] = {}
        homes, estop_closed, spindle_on = dict[str, bool](), False, False
        if status is not None:
            machine = _machine(status)
            release = _release(status)
            spindle = cast(Mapping[str, object], machine["spindle"])
            inputs = cast(Mapping[str, bool], status["inputs"])
            # SAFETY: The home switches as LinuxCNC sees them, not as somebody else reads the card.
            # By them it decides which way an axis sets off.
            homes = cast(dict[str, bool], machine["home_switches"])
            estop_closed = release["estop_chain"] is True
            spindle_on = release["granted"] is True and spindle["direction"] != "stopped"
        limits = {
            name: {
                "min": inputs.get(f"{name}-min"),
                "max": inputs.get(f"{name}-max"),
                "home": homes.get(name) if isinstance(axis.homing, SwitchHoming) else None,
            }
            for name, axis in self._profile.axes.items()
        }
        return {
            "limits": limits,
            "drive_faults": {name: inputs.get(f"{name}-fault") for name in limits},
            "spindle_fault": inputs.get("spindle-fault"),
            "spindle_at_speed": inputs.get("at-speed"),
            "estop_feedback": estop_closed,
            "spindle_enable": spindle_on,
            "warnings": [warning.message for warning in self._profile.warnings],
            "terminals": self._terminals(inputs, estop_closed=estop_closed),
        }

    def _terminals(
        self, inputs: Mapping[str, bool], *, estop_closed: bool
    ) -> list[dict[str, object]] | None:
        """Nenne jede Eingangsklemme der Karte: ob Strom fließt und was daran hängen soll."""
        if not self._profile.has_card or self._profile.obstacle is not None:
            return None
        uses, found = uses_by_input(self._profile), []
        for number in range(self._profile.card.inputs):
            here = uses.get(number, [])
            is_closed = here[0].signal.is_normally_closed if here else None
            if not here:
                current = inputs.get(f"input-{number:02d}", False)
            elif here[0].kind == "estop":
                current = estop_closed
            else:
                # Ausgelöst heißt beim Öffner: kein Strom. Ohne Steuerung ist nichts bekannt.
                is_tripped = inputs.get(here[0].name)
                current = is_tripped is not None and is_tripped != is_closed
            found.append(
                {
                    "current": current,
                    "uses": [use.name for use in here],
                    "normally_closed": is_closed,
                }
            )
        return found

    def _read_probing(
        self, machine: Mapping[str, object], status: Mapping[str, object] | None
    ) -> dict[str, object]:
        """Sage, was die Taster gerade melden. Ergebnis und Bezugshöhe kennt der Kommandodienst."""
        probing = cast(Mapping[str, object], machine["probing"])
        inputs = cast(Mapping[str, bool], status["inputs"]) if status is not None else {}
        proven = cast(Sequence[str], probing["proven"])

        def seen(name: str) -> dict[str, object]:
            return {"tripped": inputs.get(name), "proven": name in proven}

        probe, toolsetter = self._profile.probe, self._profile.toolsetter
        return {
            "running": probing["running"],
            "jog_limit_mm_min": probing["jog_limit_mm_min"],
            "touching": probing["touching"],
            "probe": None if probe is None else {"tool": probe.tool, **seen("probe")},
            "toolsetter": None if toolsetter is None else seen("toolsetter"),
        }

    # ---- Vorschau und Startprüfung -------------------------------------------------------------

    @property
    def parameters_version(self) -> int:
        """Zähle die Änderungen an Nullpunkten."""
        return self._parameters.version

    @property
    def zero_points(self) -> ZeroPointMemory:
        """Nenne das Gedächtnis für die Nullpunkte, die der Bediener kennt."""
        return self._parameters.zero_points

    @property
    def zero_history(self) -> ZeroHistory:
        """Nenne den Verlauf der Nullpunkte."""
        return self._parameters.history

    @property
    def zero_problem(self) -> str | None:
        """Sage, warum sich Nullpunkte gerade nicht festhalten lassen."""
        return self._parameters.problem

    @property
    def notes(self) -> MachineNotes:
        """Nenne, was sich der Service sonst zur Maschine merkt."""
        return self._parameters.notes

    def save_notes(self) -> str | None:
        """Sichere sie sofort und nenne, was dagegen spricht. Kann auf die Platte warten."""
        return self._parameters.save_now()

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
        aborted = cast(Mapping[str, object] | None, machine["aborted_change"])
        parameters = self._parameters.read()
        spindle = cast(Mapping[str, object], machine["spindle"])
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
            overrides=cast(Mapping[str, float], machine["overrides"]),
            rpm_word=cast(float, spindle["rpm_word"]),
            spindle_is_on=spindle["direction"] != "stopped",
            tools={tool.number: tool for tool in tools.tools},
            aborted_change=AbortedChange.from_document(aborted) if aborted is not None else None,
            run_interrupted=cast(bool, machine["run_interrupted"]),
            finished_command=machine["finished_command"],
            tool_told=cast(bool, machine["tool_told"]),
            ini=b"" if self.ini is None else Path(self.ini).read_bytes(),
        )


class _CopyPlace:
    """Reicht Laufkopien an den Starter weiter."""

    def __init__(self, runtime: SimulatorRuntime) -> None:
        self._runtime = runtime

    def put(self, name: str, content: bytes) -> Path:
        """Lass eine anlegen."""
        return self._runtime.running_control.put_program(name, content)

    def forget(self, path: Path) -> None:
        """Lass sie entfernen."""
        self._runtime.running_control.forget_program(path)


def _vector(position: object) -> Vector:
    axes = cast(Mapping[str, float], position)
    return axes["x"], axes["y"], axes["z"]


def _machine(status: Mapping[str, object]) -> Mapping[str, object]:
    return cast(Mapping[str, object], status["machine"])


def _release(status: Mapping[str, object]) -> Mapping[str, bool | None]:
    return cast(Mapping[str, bool | None], status["release"])


def _require_linuxcnc_module() -> None:
    """Nenne vor dem Start, was dem Maschinenprozess sonst erst nach 20 s fehlte."""
    if importlib.util.find_spec("linuxcnc") is None:
        message = (
            "Das Python-Modul von LinuxCNC fehlt. Entweder ist LinuxCNC nicht installiert, oder "
            "die virtuelle Umgebung wurde ohne --system-site-packages angelegt."
        )
        raise SimulatorUnavailableError(message)
