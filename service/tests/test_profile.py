"""Tests für TOML-Profilvalidierung."""

from __future__ import annotations

from pathlib import Path

import pytest

from config.profile import ProfileValidationError, load_profile


def test_loads_the_simulator_profile(repository_root: Path) -> None:
    """Das mitgelieferte Simulatorprofil erfüllt den API-Vertrag."""
    profile = load_profile(repository_root / "profiles" / "sim.toml")

    assert profile.machine_name == "Simulator"
    assert profile.connection_driver == "sim"
    assert profile.axes["z"].homing.sequence == 0
    assert profile.spindle.rpm_max == 24000.0


def test_reports_path_expected_and_found_for_invalid_enum(
    repository_root: Path,
    tmp_path: Path,
) -> None:
    """Schemafehler enthalten den Profilpfad sowie Erwartung und Fundstelle."""
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    invalid_profile = tmp_path / "invalid-type.toml"
    invalid_profile.write_text(source.replace('type = "mill"', 'type = "lathe"'), encoding="utf-8")

    with pytest.raises(ProfileValidationError) as raised:
        load_profile(invalid_profile)

    message = str(raised.value)
    assert '$["machine"]["type"]' in message
    assert "Expected" in message
    assert "found" in message


def test_reports_missing_required_profile_value(repository_root: Path, tmp_path: Path) -> None:
    """Auch fehlende erforderliche Werte brechen mit einer klaren Meldung ab."""
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    invalid_profile = tmp_path / "missing-rpm.toml"
    invalid_profile.write_text(source.replace("rpm_max = 24000.0\n", ""), encoding="utf-8")

    with pytest.raises(ProfileValidationError) as raised:
        load_profile(invalid_profile)

    message = str(raised.value)
    assert '$["spindle"]' in message
    assert "Expected" in message
    assert "rpm_max" in message


def test_rejects_non_finite_profile_numbers(repository_root: Path, tmp_path: Path) -> None:
    """TOML nan darf keine ungültige INI-Konfiguration erzeugen."""
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    invalid_profile = tmp_path / "non-finite.toml"
    invalid_profile.write_text(
        source.replace("max_velocity_mm_min = 3000.0", "max_velocity_mm_min = nan", 1),
        encoding="utf-8",
    )

    with pytest.raises(ProfileValidationError) as raised:
        load_profile(invalid_profile)

    message = str(raised.value)
    assert '$["axes"]["x"]["max_velocity_mm_min"]' in message
    assert "finite number" in message
