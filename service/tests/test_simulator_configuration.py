"""Tests für die deterministische Simulator-Konfigurationsgenerierung."""

from __future__ import annotations

from pathlib import Path

from config.profile import load_profile
from core.simulator import generate_simulator_configuration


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
