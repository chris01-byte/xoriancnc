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
    assert profile.network.bind_address == "127.0.0.1"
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


def test_loads_closed_mesa_profile(repository_root: Path) -> None:
    """Mesa braucht Karte, IP, vollständige Antriebe und die E-Stop-Rückmeldung."""
    profile = load_profile(repository_root / "service/tests/fixtures/mesa-7i95.toml")

    assert profile.controller_type == "mesa"
    assert profile.controller_board == "7i95"
    assert profile.axes["x"].drive is not None
    assert profile.estop_feedback is not None


def test_rejects_unknown_mesa_board(repository_root: Path, tmp_path: Path) -> None:
    source = (repository_root / "service/tests/fixtures/mesa-7i95.toml").read_text(encoding="utf-8")
    invalid_profile = tmp_path / "unknown-board.toml"
    invalid_profile.write_text(source.replace('board = "7i95"', 'board = "7i77"'), encoding="utf-8")

    with pytest.raises(ProfileValidationError) as raised:
        load_profile(invalid_profile)

    assert '$["controller"]["board"]' in str(raised.value)
    assert "7i95" in str(raised.value)


def test_rejects_mesa_axis_without_required_travel_limit(
    repository_root: Path,
    tmp_path: Path,
) -> None:
    source = (repository_root / "service/tests/fixtures/mesa-7i95.toml").read_text(encoding="utf-8")
    invalid_profile = tmp_path / "missing-travel-limit.toml"
    invalid_profile.write_text(source.replace("travel_max_mm = 400.0\n", "", 1), encoding="utf-8")

    with pytest.raises(ProfileValidationError) as raised:
        load_profile(invalid_profile)

    message = str(raised.value)
    assert '$["axes"]["x"]' in message
    assert "travel_max_mm" in message


def test_rejects_duplicate_mesa_pin_with_both_paths(repository_root: Path, tmp_path: Path) -> None:
    source = (repository_root / "service/tests/fixtures/mesa-7i95.toml").read_text(encoding="utf-8")
    invalid_profile = tmp_path / "duplicate-pin.toml"
    invalid_profile.write_text(source.replace("dir_gpio = 3", "dir_gpio = 0"), encoding="utf-8")

    with pytest.raises(ProfileValidationError) as raised:
        load_profile(invalid_profile)

    message = str(raised.value)
    assert '$["axes"]["y"]["drive"]["dir_gpio"]' in message
    assert '$["axes"]["x"]["drive"]["step_gpio"]' in message


def test_rejects_unfinished_uhpc_template(repository_root: Path) -> None:
    with pytest.raises(ProfileValidationError, match="TODO placeholder"):
        load_profile(repository_root / "profiles/uhpc-mill.toml")
