"""LinuxCNC-freie Testdoubles für Kommando- und WebSocket-Tests."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from core.machine.control import ControlFailure
from core.state_machine import AxisName, ControlState, MachineState


class FakeMachineControl:
    """Zeichnet Maschinenaktionen auf und hält einen kontrollierbaren Zustand."""

    def __init__(self, state: MachineState | None = None) -> None:
        self.state = state or machine_state()
        self.control_state: ControlState = "connected"
        self.control_failure: ControlFailure | None = None
        self.control_events: list[dict[str, str]] = []
        self.calls: list[tuple[object, ...]] = []
        self.errors: list[str] = []
        self.failing_operations: set[str] = set()
        self.program_name: str | None = None
        self.program_total_lines: int | None = None
        self.program_line: int | None = None
        self.single_block = False
        self.preview_revision = 0
        self.feed_rate_set = 600.0
        self.overrides = {"feed": 100.0, "rapid": 100.0, "spindle": 100.0}
        self.pending_tool_number: int | None = None
        self.telemetry_events: list[dict[str, object]] = []
        self.probe_active = False
        self.probe_limit = False
        self.probe_contacts: dict[tuple[str, str], float | None] = {
            ("x", "minus"): 48.0,
            ("x", "plus"): 52.0,
            ("y", "minus"): 48.0,
            ("y", "plus"): 52.0,
            ("z", "minus"): -80.0,
        }

    def read_state(self) -> MachineState:
        self._record("read_state")
        return self.state

    def snapshot(self) -> dict[str, object]:
        """Liefere einen vollständigen Rohstatus vor dem verbindungsspezifischen Zugriff."""
        state = self.state
        position = {
            "x": float(state.position["x"]),
            "y": float(state.position["y"]),
            "z": float(state.position["z"]),
        }
        return {
            "machine_state": state.machine_state,
            "mode": state.mode,
            "busy": state.busy,
            "homed": dict(state.homed),
            "position": {"machine": position, "work": position, "dtg": _zero_position()},
            "active_wcs": "g54",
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
            "program": {
                "state": state.program_state,
                "name": self.program_name,
                "line": self.program_line,
                "total_lines": self.program_total_lines,
                "progress": _program_progress(self.program_line, self.program_total_lines),
                "single_block": self.single_block,
                "dry_run": False,
                "remaining_seconds": None,
                "remaining_paused": False,
            },
            "preview_revision": self.preview_revision,
            "active_gcodes": [],
            "active_mcodes": [],
            "feed_rate_set": self.feed_rate_set,
            "io": {
                "limits": {
                    "x": {"min": False, "max": False, "home": False},
                    "y": {"min": False, "max": False, "home": False},
                    "z": {"min": False, "max": False, "home": False},
                },
                "probe": self.probe_active,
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
                "linuxcnc_failure": (
                    {
                        "cause": self.control_failure.cause,
                        "output": list(self.control_failure.output),
                    }
                    if self.control_failure is not None
                    else None
                ),
                "hostmot2": "sim",
                "modbus": "sim",
            },
            "release": {
                "granted": state.machine_state == "on",
                "heartbeat": self.control_state == "connected",
                "card": None,
                "drives": None,
                "estop_chain": state.machine_state != "estop",
            },
        }

    def drain_control_events(self) -> list[dict[str, str]]:
        events, self.control_events = self.control_events, []
        return events

    def enable(self) -> None:
        self._record("enable")
        self.state = replace(self.state, machine_state="on")

    def disable(self) -> None:
        self._record("disable")
        self.state = replace(self.state, machine_state="off")

    def home_axis(self, axis: AxisName) -> None:
        self._record("home_axis", axis)
        homed = dict(self.state.homed)
        homed[axis] = True
        self.state = replace(self.state, homed=homed)

    def home_all(self, homing_order: tuple[AxisName, ...]) -> None:
        self._record("home_all", homing_order)
        self.state = replace(self.state, homed={"x": True, "y": True, "z": True})

    def jog_start(self, axis: AxisName, direction: str, velocity_mm_min: float) -> None:
        self._record("jog_start", axis, direction, velocity_mm_min)

    def jog_stop(self, axis: AxisName) -> None:
        self._record("jog_stop", axis)

    def jog_increment(
        self,
        axis: AxisName,
        direction: str,
        distance_mm: float,
        velocity_mm_min: float,
    ) -> None:
        self._record("jog_increment", axis, direction, distance_mm, velocity_mm_min)

    def set_active_wcs(self, wcs: str) -> None:
        self._record("set_active_wcs", wcs)
        self.preview_revision += 1

    def zero_wcs_axis(self, axis: AxisName) -> None:
        self._record("zero_wcs_axis", axis)
        self.preview_revision += 1

    def mdi_execute(self, line: str) -> None:
        self._record("mdi_execute", line)

    def set_override(self, target: str, value: float) -> None:
        self._record("set_override", target, value)
        self.overrides[target] = value

    def program_load(self, name: str, path: Path, total_lines: int) -> None:
        self._record("program_load", name, path, total_lines)
        self.program_name = name
        self.program_total_lines = total_lines
        self.program_line = None
        self.state = replace(self.state, program_state="loaded")
        self.preview_revision += 1

    def program_start(self, single_block: bool, dry_run: bool, z_lift_mm: float) -> None:
        self._record("program_start", single_block, dry_run, z_lift_mm)
        self.single_block = single_block
        if dry_run:
            self._record("dry_run_lift", z_lift_mm)
        self.state = replace(self.state, mode="auto", busy=True, program_state="running")
        self.program_line = 1

    def program_pause(self) -> None:
        self._record("program_pause")
        self.state = replace(self.state, mode="auto", busy=True, program_state="paused")

    def program_resume(self, single_block: bool) -> None:
        self._record("program_resume", single_block)
        self.single_block = single_block
        self.state = replace(self.state, mode="auto", busy=True, program_state="running")

    def program_stop(self) -> None:
        self._record("program_stop")
        self.state = replace(
            self.state,
            busy=False,
            program_state="loaded" if self.program_name is not None else "none",
        )

    def program_set_single_block(self, enabled: bool) -> None:
        self._record("program_set_single_block", enabled)
        self.single_block = enabled

    def apply_tool_table(self, snapshot: object) -> None:
        self._record("apply_tool_table", snapshot)
        self.preview_revision += 1

    def pending_tool_change_number(self) -> int | None:
        self._record("pending_tool_change_number")
        return getattr(self, "pending_tool_number", None)

    def acknowledge_tool_change(self) -> None:
        self._record("acknowledge_tool_change")
        self.pending_tool_number = None
        self.state = replace(self.state, busy=True, program_state="running")

    def drain_error_messages(self) -> list[str]:
        if "drain_error_messages" in self.failing_operations:
            raise RuntimeError("forced failure in drain_error_messages")
        messages = list(self.errors)
        self.errors.clear()
        return messages

    def drain_telemetry_events(self) -> list[dict[str, object]]:
        events = list(self.telemetry_events)
        self.telemetry_events.clear()
        return events

    def probe_signal_active(self) -> bool:
        self._record("probe_signal_active")
        return self.probe_active

    def probe_contact(
        self,
        kind: str,
        axis: AxisName,
        direction: str,
        distance_mm: float,
        feed_mm_min: float,
    ) -> float | None:
        self._record("probe_contact", kind, axis, direction, distance_mm, feed_mm_min)
        return self.probe_contacts.get((axis, direction))

    def probe_contact_may_block(self) -> bool:
        return False

    def probe_retract(self, axis: AxisName, direction: str, distance_mm: float) -> None:
        self._record("probe_retract", axis, direction, distance_mm)
        self.probe_active = False

    def probe_abort(self) -> None:
        self._record("probe_abort")
        self.probe_active = False

    def probe_position(self) -> dict[str, float]:
        return {
            "x": float(self.state.position["x"]),
            "y": float(self.state.position["y"]),
            "z": float(self.state.position["z"]),
        }

    def probe_limit_active(self) -> bool:
        self._record("probe_limit_active")
        return self.probe_limit

    def apply_probe_wcs(self, wcs: str, values: dict[AxisName, float]) -> None:
        self._record("apply_probe_wcs", wcs, values)
        self.preview_revision += 1

    def _record(self, operation: str, *args: object) -> None:
        self.calls.append((operation, *args))
        if operation in self.failing_operations:
            raise RuntimeError(f"forced failure in {operation}")


def machine_state(
    *,
    machine_power_state: str = "on",
    mode: str = "manual",
    homed: bool = True,
    busy: bool = False,
    position_x: float = 100.0,
    program_state: str = "none",
) -> MachineState:
    """Erzeuge einen vollständigen M2-Zustand für Tests."""
    return MachineState(
        machine_state=machine_power_state,  # type: ignore[arg-type]
        mode=mode,  # type: ignore[arg-type]
        homed={"x": homed, "y": homed, "z": homed},
        busy=busy,
        position={"x": position_x, "y": 100.0, "z": -50.0},
        program_state=program_state,  # type: ignore[arg-type]
    )


def _zero_position() -> dict[str, float]:
    return {"x": 0.0, "y": 0.0, "z": 0.0}


def _program_progress(line: int | None, total_lines: int | None) -> float | None:
    if line is None or total_lines is None:
        return None
    return min(max(line / total_lines, 0.0), 1.0)
