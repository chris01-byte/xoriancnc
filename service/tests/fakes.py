"""Testdoubles für alles oberhalb des Maschinenprozesses."""

from __future__ import annotations

import time
from collections.abc import Mapping
from concurrent.futures import Future
from pathlib import Path

from api.schemas import ApiSchemaValidator
from config.profile import load_profile
from core.commands import MachineCommandService, ProgramDefinition
from core.machine.control import Answer, ControlFailure, ControlUnavailableError
from core.state_machine import Activity, AxisName, ControlState, MachineState, ProgramState
from core.tool_table import ToolTableSnapshot, ToolTableStore

_VALIDATOR = ApiSchemaValidator()
_SIM_PROFILE = Path(__file__).resolve().parents[2] / "profiles" / "sim.toml"


class FakeMachineControl:
    """Der Maschinenprozess aus Sicht des Service.

    Er prüft jedes Kommando gegen den Vertrag, vermerkt es und ändert seinen Status so, wie es
    der echte nach getaner Arbeit täte.
    """

    def __init__(
        self,
        activity: Activity = "idle",
        *,
        homed: bool = True,
        program_state: ProgramState = "none",
        x: float = 100.0,
    ) -> None:
        self.activity: Activity = activity
        self.homed: dict[AxisName, bool] = {"x": homed, "y": homed, "z": homed}
        self.program: dict[str, object] = {
            "state": program_state,
            "name": "part.ngc" if program_state != "none" else None,
            "line": None,
            "single_block": False,
        }
        self.positions: dict[AxisName, float] = {"x": x, "y": 100.0, "z": -50.0}
        self.active_wcs = "g54"
        self.overrides = {"feed": 100.0, "rapid": 100.0, "spindle": 100.0}
        self.feed_rate_set = 600.0
        self.tool_change: Mapping[str, int] | None = None

        self.control_state: ControlState = "connected"
        self.control_failure: ControlFailure | None = None
        self.unreadable = False
        self.requests: list[tuple[str, Mapping[str, object]]] = []
        self.answers: dict[str, Answer | Exception] = {}
        """Womit er ein Kommando beantwortet, statt es auszuführen."""
        self.silent: set[str] = set()
        """Kommandos, auf die noch keine Antwort kommt."""
        self.open: list[Future[Answer]] = []
        self.sent_at: list[float | None] = []
        """Je Kommando die Zeit, ab der es zählt."""
        self.tool_tables: list[ToolTableSnapshot] = []
        self.events: list[dict[str, object]] = []
        self.telemetry_events: list[dict[str, object]] = []

    # ---- Was der Service aufruft --------------------------------------------------------------

    def request(
        self, name: str, params: Mapping[str, object], sent_at: float | None = None
    ) -> Future[Answer]:
        self.sent_at.append(sent_at)
        _VALIDATOR.validate_machine_process(
            {
                "v": 1,
                "type": "command",
                "id": "fake",
                "name": name,
                "params": dict(params),
                "sent_at": 0.0,
            }
        )
        if self.control_state != "connected":
            raise ControlUnavailableError("Die Steuerung ist nicht bereit.")
        self.requests.append((name, dict(params)))
        future: Future[Answer] = Future()
        prepared = self.answers.get(name)
        if name in self.silent:
            self.open.append(future)
        elif isinstance(prepared, Exception):
            future.set_exception(prepared)
        else:
            if prepared is None or prepared.reason is None:
                self._take_effect(name, params)
            future.set_result(prepared or Answer())
        return future

    def read_state(self) -> MachineState:
        if self.unreadable:
            raise RuntimeError("Der Status ist nicht lesbar.")
        if self.control_state != "connected":
            return MachineState(self._activity_without_control(), {})
        return MachineState(self.activity, self.homed, self.program["state"])  # type: ignore[arg-type]

    def position(self) -> Mapping[AxisName, float]:
        return self.positions

    def write_tool_table(self, snapshot: ToolTableSnapshot) -> None:
        self.tool_tables.append(snapshot)

    def drain_events(self) -> list[dict[str, object]]:
        events, self.events = self.events, []
        return events

    def drain_telemetry_events(self) -> list[dict[str, object]]:
        events, self.telemetry_events = self.telemetry_events, []
        return events

    def snapshot(self) -> dict[str, object]:
        """Liefere einen vollständigen Status ohne die Felder, die der Service ergänzt."""
        connected = self.control_state == "connected"
        activity = self.activity if connected else self._activity_without_control()
        power = {"estop": "estop", "off": "off"}.get(activity, "on")
        failure = self.control_failure
        return {
            "activity": activity,
            "machine_state": power if connected else "off",
            "mode": "manual",
            "homed": dict(self.homed),
            "position": {
                "machine": dict(self.positions),
                "work": dict(self.positions),
                "dtg": {"x": 0.0, "y": 0.0, "z": 0.0},
            },
            "active_wcs": self.active_wcs,
            "tool": {"number": 0, "length_offset_active": False, "length_offset_mm": 0.0},
            "overrides": dict(self.overrides),
            "spindle": {
                "direction": "stopped",
                "rpm_set": 0.0,
                "rpm_actual": 12000.0,
                "current_a": 2.4,
                "temp_c": 36.5,
                "drive_fault": {"code": 0, "text": "Kein Umrichterfehler"},
                "stale": False,
            },
            "program": dict(self.program),
            "active_gcodes": [],
            "active_mcodes": [],
            "feed_rate_set": self.feed_rate_set,
            "io": {
                "limits": {
                    axis: {"min": False, "max": False, "home": False} for axis in ("x", "y", "z")
                },
                "probe": False,
                "probe_configured": True,
                "toolsetter_configured": True,
                "probe_parameters": {
                    "tip_diameter_mm": 4.0,
                    "fast_feed_mm_min": 120.0,
                    "fine_feed_mm_min": 30.0,
                    "max_search_distance_mm": 50.0,
                    "retract_distance_mm": 2.0,
                },
                "estop_feedback": True,
                "spindle_enable": False,
                "warnings": [],
            },
            "link": {
                "service": "connected",
                "linuxcnc": self.control_state,
                "linuxcnc_failure": failure.as_document() if failure is not None else None,
                "hostmot2": "sim",
                "modbus": "sim",
            },
            "release": {
                "granted": connected and power == "on",
                "heartbeat": connected,
                "card": None,
                "drives": None,
                "estop_chain": power != "estop",
            },
        }

    # ---- Handgriffe für Tests -------------------------------------------------------------------

    @property
    def names(self) -> list[str]:
        """Nur die Namen der empfangenen Kommandos."""
        return [name for name, _ in self.requests]

    def fail(self, cause: str = "milltask hat sich beendet.") -> None:
        """Lass die Steuerung ausfallen, so wie die Aufsicht es meldet."""
        self.control_state = "failed"
        self.control_failure = ControlFailure(cause, during="operation")
        self.events.append(process_event("control_failed", cause))

    def _activity_without_control(self) -> Activity:
        return "starting" if self.control_state == "starting" else "failed"

    def _take_effect(self, name: str, params: Mapping[str, object]) -> None:
        if name == "machine.enable" and self.activity in {"off", "estop"}:
            self.activity = "idle"
        elif name == "machine.disable":
            self.activity = "off"
        elif name == "axis.home":
            self.homed = {"x": True, "y": True, "z": True}
        elif name == "jog.start":
            self.activity = "jogging"
        elif name == "jog.stop":
            self.activity = "idle"
        elif name == "override.set":
            self.overrides[str(params["target"])] = float(str(params["value"]))
        elif name == "wcs.set_active":
            self.active_wcs = str(params["wcs"])
        elif name == "program.load":
            self.program.update(state="loaded", name=params["name"], line=None)
        elif name == "program.set_single_block":
            self.program["single_block"] = params["enabled"]
        elif name in {"program.start", "program.resume"}:
            self.activity = "program"
            self.program["state"] = "active"
        elif name == "program.pause":
            self.activity = "program_paused"
        elif name == "program.stop" and self.program["state"] == "active":
            self.activity, self.program["state"] = "idle", "aborted"
        elif name == "event.ack":
            self.activity, self.tool_change = "program", None


class FakeService(MachineCommandService):
    """Der echte Kommandodienst über einer nachgebildeten Maschine, für Tests der Verbindung."""

    def __init__(
        self,
        control: FakeMachineControl | None = None,
        *,
        programs: Path | None = None,
        tools: ToolTableStore | None = None,
    ) -> None:
        self.control = control or FakeMachineControl()
        self.closed = False
        super().__init__(
            self.control,
            load_profile(_SIM_PROFILE),
            stored_program(programs, "nut.ngc", lines=3) if programs is not None else None,
            tools,
        )

    async def close(self) -> None:
        """Im Betrieb beendet hier die Aufsicht die Steuerung."""
        self.closed = True


def process_event(
    name: str, message: str, severity: str = "error", data: Mapping[str, object] | None = None
) -> dict[str, object]:
    """Erzeuge ein Ereignis des Maschinenprozesses und prüfe es gegen den Vertrag."""
    event: dict[str, object] = {
        "v": 1,
        "type": "event",
        "name": name,
        "severity": severity,
        "message": message,
    }
    if data is not None:
        event["data"] = dict(data)
    _VALIDATOR.validate_machine_process(event)
    return event


def stored_program(directory: Path, *names: str, lines: int = 8):
    """Löse nur diese Programmnamen auf, so wie die Programmablage es täte."""

    def resolve(name: str) -> ProgramDefinition:
        if name not in names:
            raise FileNotFoundError(name)
        return ProgramDefinition(name=name, path=directory / name, total_lines=lines)

    return resolve


async def execute(
    service: MachineCommandService,
    action: str,
    params: Mapping[str, object] | None = None,
    client: str = "ui",
) -> dict[str, object]:
    """Führe ein Kommando so aus, wie es über die Verbindung käme, mit Prüfung beider Seiten."""
    command = {
        "v": 1,
        "type": "command",
        "id": "test",
        "action": action,
        "params": dict(params or {}),
    }
    _VALIDATOR.validate_command_request(command)
    response = await service.execute(command, client, time.monotonic())
    _VALIDATOR.validate_command_response(response)
    return response
