"""Unit-Tests für die service-eigene LinuxCNC-Kommandoabbildung."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from config.profile import load_profile
from core.simulator import SimulatorRuntime


class RecordingCommand:
    """Erfasst die auf dem LinuxCNC-NML-Kanal angeforderten Methoden."""

    def __init__(self, wait_result: object = 0) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.wait_result = wait_result

    def state(self, value: object) -> None:
        self.calls.append(("state", value))

    def abort(self) -> None:
        self.calls.append(("abort",))

    def teleop_enable(self, value: object) -> None:
        self.calls.append(("teleop_enable", value))

    def home(self, value: object) -> None:
        self.calls.append(("home", value))

    def jog(self, *args: object) -> None:
        self.calls.append(("jog", *args))

    def mode(self, value: object) -> None:
        self.calls.append(("mode", value))

    def wait_complete(self, timeout: object) -> object:
        self.calls.append(("wait_complete", timeout))
        return self.wait_result

    def mdi(self, line: object) -> None:
        self.calls.append(("mdi", line))

    def feedrate(self, value: object) -> None:
        self.calls.append(("feedrate", value))

    def rapidrate(self, value: object) -> None:
        self.calls.append(("rapidrate", value))

    def spindleoverride(self, value: object, spindle: object) -> None:
        self.calls.append(("spindleoverride", value, spindle))


def test_maps_enable_disable_homing_and_jog_to_linuxcnc(repository_root: Path) -> None:
    """Die Adaptergrenze setzt Reset/Off, HOME_SEQUENCE und kartesisches Jog korrekt um."""
    command = RecordingCommand()
    runtime = _runtime(repository_root, command)

    runtime.enable()
    runtime.disable()
    runtime.home_axis("x")
    runtime.home_all(("z", "x", "y"))
    runtime.jog_start("x", "minus", 600.0)
    runtime.jog_increment("y", "plus", 10.0, 300.0)
    runtime.jog_stop("z")

    assert command.calls == [
        ("state", 1),
        ("state", 2),
        ("abort",),
        ("state", 3),
        ("mode", 5),
        ("wait_complete", 0.5),
        ("teleop_enable", 0),
        ("home", 0),
        ("mode", 5),
        ("wait_complete", 0.5),
        ("teleop_enable", 0),
        ("home", -1),
        ("mode", 5),
        ("wait_complete", 0.5),
        ("teleop_enable", 1),
        ("jog", 10, False, 0, -10.0),
        ("mode", 5),
        ("wait_complete", 0.5),
        ("teleop_enable", 1),
        ("jog", 11, False, 1, 5.0, 10.0),
        ("jog", 12, False, 2),
    ]


def test_maps_mdi_wcs_and_overrides_to_linuxcnc(repository_root: Path) -> None:
    """MDI wartet auf den Moduswechsel; WCS und Overrides bleiben Service-eigene Aufrufe."""
    command = RecordingCommand()
    runtime = _runtime(repository_root, command, g5x_index=2)

    runtime.mdi_execute("G0 X10")
    runtime.set_active_wcs("g54")
    runtime.zero_wcs_axis("x")
    runtime.set_override("feed", 90.0)
    runtime.set_override("rapid", 80.0)
    runtime.set_override("spindle", 110.0)

    assert command.calls == [
        ("mode", 4),
        ("wait_complete", 0.5),
        ("mdi", "G0 X10"),
        ("mode", 4),
        ("wait_complete", 0.5),
        ("mdi", "G54"),
        ("mode", 4),
        ("wait_complete", 0.5),
        ("mdi", "G10 L20 P2 X0"),
        ("feedrate", 0.9),
        ("rapidrate", 0.8),
        ("spindleoverride", 1.1, 0),
    ]


def _runtime(
    repository_root: Path,
    command: RecordingCommand,
    g5x_index: int = 1,
) -> SimulatorRuntime:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime = SimulatorRuntime(profile)
    runtime._interface = SimpleNamespace(  # type: ignore[assignment]
        STATE_ESTOP_RESET=1,
        STATE_ON=2,
        STATE_OFF=3,
        MODE_MDI=4,
        MODE_MANUAL=5,
        JOG_CONTINUOUS=10,
        JOG_INCREMENT=11,
        JOG_STOP=12,
        RCS_ERROR=99,
    )
    runtime._command = command
    runtime._stat = SimpleNamespace(g5x_index=g5x_index, poll=lambda: None)
    return runtime
