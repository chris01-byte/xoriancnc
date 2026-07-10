"""LinuxCNC-freie Testdoubles für Kommando- und WebSocket-Tests."""

from __future__ import annotations

from dataclasses import replace

from core.state_machine import AxisName, MachineState


class FakeMachineControl:
    """Zeichnet Maschinenaktionen auf und hält einen kontrollierbaren Zustand."""

    def __init__(self, state: MachineState | None = None) -> None:
        self.state = state or machine_state()
        self.calls: list[tuple[object, ...]] = []
        self.errors: list[str] = []
        self.failing_operations: set[str] = set()

    def read_state(self) -> MachineState:
        self._record("read_state")
        return self.state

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

    def zero_wcs_axis(self, axis: AxisName) -> None:
        self._record("zero_wcs_axis", axis)

    def mdi_execute(self, line: str) -> None:
        self._record("mdi_execute", line)

    def set_override(self, target: str, value: float) -> None:
        self._record("set_override", target, value)

    def drain_error_messages(self) -> list[str]:
        messages = list(self.errors)
        self.errors.clear()
        return messages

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
) -> MachineState:
    """Erzeuge einen vollständigen M2-Zustand für Tests."""
    return MachineState(
        machine_state=machine_power_state,  # type: ignore[arg-type]
        mode=mode,  # type: ignore[arg-type]
        homed={"x": homed, "y": homed, "z": homed},
        busy=busy,
        position={"x": position_x, "y": 100.0, "z": -50.0},
    )
