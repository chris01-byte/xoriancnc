"""Tests für die deterministische Simulator-Konfigurationsgenerierung."""

from __future__ import annotations

import re
from configparser import ConfigParser
from pathlib import Path

import pytest

from config.profile import load_profile
from core.configuration import generate_mesa_configuration, generate_simulator_configuration
from core.simulator import SimulatorRuntime
from tests.fakes import machine_state


def test_generates_byte_identical_configuration_for_the_same_profile(
    repository_root: Path,
    tmp_path: Path,
) -> None:
    """Gleiches Profil erzeugt unabhängig vom Zielpfad exakt gleiche Dateien."""
    profile = load_profile(repository_root / "profiles" / "sim.toml")

    first = generate_simulator_configuration(profile, tmp_path / "first")
    second = generate_simulator_configuration(profile, tmp_path / "second")

    assert first.ini_path.read_bytes() == second.ini_path.read_bytes()
    assert first.hal_path.read_bytes() == second.hal_path.read_bytes()
    assert first.tool_table_path.read_bytes() == second.tool_table_path.read_bytes()
    ini = first.ini_path.read_text(encoding="utf-8")
    assert "HALFILE = LIB:basic_sim.tcl -no_use_hal_manualtoolchange" in ini
    assert "MAX_FORWARD_VELOCITY = 24000" in ini
    assert "setp J0_switch.home-pos -1" in first.hal_path.read_text(encoding="utf-8")


def test_ini_carries_travel_and_homing_direction_of_every_axis(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Softwaregrenzen und Suchrichtung gelten in LinuxCNC genau wie im Profil."""
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    generated = generate_simulator_configuration(profile, tmp_path)
    ini = ConfigParser(strict=False, interpolation=None)
    ini.read(generated.ini_path, encoding="utf-8")

    for index, name in enumerate(("x", "y", "z")):
        axis = profile.axes[name]
        for section in (f"AXIS_{name.upper()}", f"JOINT_{index}"):
            assert ini.getfloat(section, "MIN_LIMIT") == axis.travel_min_mm
            assert ini.getfloat(section, "MAX_LIMIT") == axis.travel_max_mm
        search_velocity = ini.getfloat(f"JOINT_{index}", "HOME_SEARCH_VEL")
        expected = axis.homing.velocity_mm_min / 60.0
        assert search_velocity == pytest.approx(
            -expected if axis.homing.direction == "minus" else expected
        )


def test_generates_deterministic_mesa_hal_with_limits_and_estop(
    repository_root: Path,
    tmp_path: Path,
) -> None:
    profile = load_profile(repository_root / "service/tests/fixtures/mesa-7i95.toml")
    first = generate_mesa_configuration(profile, tmp_path / "first")
    second = generate_mesa_configuration(profile, tmp_path / "second")

    assert first.ini_path.read_bytes() == second.ini_path.read_bytes()
    assert first.hal_path.read_bytes() == second.hal_path.read_bytes()
    hal = first.hal_path.read_text(encoding="utf-8")
    assert (
        'loadrt hm2_eth board_ip=192.168.1.121 config="num_stepgens=3 num_encoders=0 num_pwmgens=1"'
        in hal
    )
    assert "net x-min-switch hm2_7i95.0.gpio.010.in => joint.0.neg-lim-sw-in" in hal
    # Der Treiber nennt den Pin in_not. Der Generator schreibt noch in-not (B-26, LP-9),
    # deshalb lässt der Test beide Schreibweisen zu, aber keinen nicht invertierten Eingang.
    assert re.search(
        r"net estop-feedback hm2_7i95\.0\.gpio\.020\.in[-_]not => iocontrol\.0\.emc-enable-in", hal
    )
    assert "setp hm2_7i95.0.gpio.000.is_output true" in hal
    assert "setp hm2_7i95.0.gpio.000.out.is_output" not in hal
    assert "loadrt and2 count=1" in hal
    assert "net spindle-enable-command spindle.0.on => and2.0.in0" in hal
    assert (
        "net spindle-enable and2.0.out => hm2_7i95.0.pwmgen.00.enable hm2_7i95.0.gpio.021.out"
        in hal
    )
    assert hal.rstrip().endswith("# verified custom machine addition")
    assert first.warnings == ()


def test_mesa_generator_warns_when_no_limits_are_configured(
    repository_root: Path,
    tmp_path: Path,
) -> None:
    source = (repository_root / "service/tests/fixtures/mesa-7i95.toml").read_text(encoding="utf-8")
    no_limits = tmp_path / "no-limits.toml"
    stripped: list[str] = []
    in_limit_table = False
    for line in source.splitlines():
        if line.startswith("[axes.") and ".limits." in line:
            in_limit_table = True
            continue
        if in_limit_table and line.startswith("["):
            in_limit_table = False
        if not in_limit_table:
            stripped.append(line)
    no_limits.write_text("\n".join(stripped) + "\n", encoding="utf-8")
    # Empty limit tables are valid and intentionally trigger a visible warning.
    profile = load_profile(no_limits)
    generated = generate_mesa_configuration(profile, tmp_path / "output")

    assert generated.warnings == (
        "No limit switches are configured for axis X, Y, Z; its movement limits are not wired.",
    )
    assert "# WARNING: No limit switches" in generated.hal_path.read_text(encoding="utf-8")


def test_mesa_generator_wires_a_profiled_probe_input(repository_root: Path, tmp_path: Path) -> None:
    """Ein Mesa-Taster bleibt ein Eingang und wird nur mit motion.probe-input verbunden."""
    source = (repository_root / "service/tests/fixtures/mesa-7i95.toml").read_text(encoding="utf-8")
    probe_profile = tmp_path / "mesa-probe.toml"
    probe_profile.write_text(
        source
        + """
[probe]
tip_diameter_mm = 4.0
fast_feed_mm_min = 120.0
fine_feed_mm_min = 30.0
max_search_distance_mm = 50.0
retract_distance_mm = 2.0

[probe.input]
gpio = 30
invert = false
""",
        encoding="utf-8",
    )

    generated = generate_mesa_configuration(load_profile(probe_profile), tmp_path / "output")

    assert (
        "net probe-input hm2_7i95.0.gpio.030.in => motion.probe-input"
        in generated.hal_path.read_text(encoding="utf-8")
    )


def test_simulator_diagnostics_marks_io_as_simulation(
    repository_root: Path, tmp_path: Path
) -> None:
    profile = load_profile(repository_root / "profiles/sim.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path)

    io, link = runtime._diagnostic_snapshot({"machine_state": "on", "spindle": {"direction": "cw"}})

    assert io["estop_feedback"] is True
    assert io["spindle_enable"] is True
    assert io["probe"] is False
    assert link == {"service": "connected", "linuxcnc": "connected", "hostmot2": "sim"}


def test_simulator_probe_uses_the_configured_virtual_trigger(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Der Simulator liefert einen Tastkontakt nur entlang des konfigurierten Suchwegs."""
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path)
    monkeypatch.setattr(runtime, "read_state", lambda: machine_state(position_x=100.0))

    contact = runtime.probe_contact("edge", "x", "minus", 50.0, 120.0)
    wrong_direction = runtime.probe_contact("edge", "x", "plus", 50.0, 120.0)

    assert contact == 52.0
    assert runtime.probe_signal_active() is True
    assert wrong_direction is None
