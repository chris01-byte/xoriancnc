"""Tests für TOML-Profilvalidierung."""

from __future__ import annotations

import copy
import json
import re
import tomllib
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from config.profile import ProfileValidationError, load_profile
from core.configuration import generate_machine_configuration


def test_loads_the_simulator_profile(repository_root: Path) -> None:
    """Das mitgelieferte Simulatorprofil erfüllt den API-Vertrag."""
    profile = load_profile(repository_root / "profiles" / "sim.toml")

    assert profile.machine_name == "Simulator"
    assert profile.connection_driver == "sim"
    assert profile.axes["z"].homing.sequence == 0
    assert profile.spindle.rpm_max == 24000.0
    assert profile.probe is not None
    assert profile.probe.tip_diameter_mm == 4.0
    assert profile.probe.toolsetter is not None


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


def _all_texts(node: object, path: tuple[object, ...] = ()) -> Iterator[tuple[object, ...]]:
    """Nenne den Ort jedes Textes in einem Profil."""
    if isinstance(node, str):
        yield path
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _all_texts(value, (*path, key))


def _as_toml(node: Mapping[str, object], prefix: str = "") -> str:
    values = "".join(
        f"{json.dumps(key)} = {json.dumps(value)}\n"
        for key, value in node.items()
        if not isinstance(value, dict)
    )
    tables = (
        f"[{prefix}{json.dumps(key)}]\n" + _as_toml(value, f"{prefix}{json.dumps(key)}.")
        for key, value in node.items()
        if isinstance(value, dict)
    )
    return values + "".join(tables)


@pytest.mark.parametrize("source", ["profiles/sim.toml", "service/tests/fixtures/mesa-7i95.toml"])
def test_no_text_in_a_profile_becomes_a_line_of_its_own(
    repository_root: Path, tmp_path: Path, source: str
) -> None:
    """# SAFETY: LinuxCNC führt Zeilen aus INI und HAL aus, manche mit Systemrechten (B-37).

    Jeder Text des Profils bekommt einen Zeilenumbruch und einen Befehl dahinter. Entweder lehnt der
    Service das Profil ab, oder der Befehl steht in keiner erzeugten Datei am Anfang einer Zeile.
    """
    document = tomllib.loads((repository_root / source).read_text(encoding="utf-8"))
    places = list(_all_texts(document))
    assert ("machine", "name") in places and len(places) >= 8
    accepted = set()
    for number, place in enumerate(places):
        for line_break in ("\n", "\r", "\r\n", "\x0b", "\x0c", "\x85", "\u2028", "\\\n"):
            changed = copy.deepcopy(document)
            *parents, last = place
            node: Any = changed
            for parent in parents:
                node = node[parent]
            node[last] += f"{line_break}loadusr -w touch owned{line_break}"
            path = tmp_path / f"evil-{number}.toml"
            path.write_text(_as_toml(changed), encoding="utf-8")
            try:
                profile = load_profile(path)
            except ProfileValidationError:
                continue
            accepted.add(place)
            generated = generate_machine_configuration(profile, tmp_path / "run")
            for file in (generated.ini_path, generated.hal_path, generated.tool_table_path):
                for line in re.split(r"[\n\r\x0b\x0c\x85\u2028]", file.read_text("utf-8")):
                    assert not line.lstrip().startswith("loadusr -w touch"), place
    # Nur Fehlertexte des Umrichters dürfen alles enthalten. Sie stehen in keiner dieser Dateien.
    assert accepted == {place for place in places if "fault_texts" in place}


def test_a_profile_brings_no_commands(repository_root: Path, tmp_path: Path) -> None:
    """# SAFETY: Seine Zeilen liefen beim Start als Befehle, auch über HTTP gespeichert (B-37)."""
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    path = tmp_path / "evil.toml"
    for section in (
        'lines = ["loadusr -w cp /etc/hostname /tmp/x"]',
        'lines = [""]',
        "lines = []\nmore = 1",
    ):
        path.write_text(f"{source}\n[custom_hal]\n{section}\n", encoding="utf-8")
        with pytest.raises(ProfileValidationError, match=r"/etc/xoriancnc/custom\.hal"):
            load_profile(path)


def test_an_older_profile_without_own_lines_stays_valid(
    repository_root: Path, tmp_path: Path
) -> None:
    """Die Vorlage enthielt den Abschnitt leer. Daran darf nach einem Update nichts scheitern."""
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    path = tmp_path / "older.toml"
    for section in ("[custom_hal]", "[custom_hal]\nlines = []"):
        path.write_text(f"{source}\n{section}\n", encoding="utf-8")
        assert load_profile(path).runtime_name == "older"


def test_an_older_profile_cannot_open_the_network(repository_root: Path, tmp_path: Path) -> None:
    """Der Abschnitt aus älteren Profilen stört nicht, bewirkt aber nichts mehr (ADR-0028)."""
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    path = tmp_path / "older.toml"
    path.write_text(source + '\n[network]\nbind_address = "0.0.0.0"\n', encoding="utf-8")

    assert "0.0.0.0" not in str(load_profile(path))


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


@pytest.mark.parametrize("travel_max_mm", ["0.0", "-10.0"])
def test_rejects_an_empty_or_reversed_travel(
    repository_root: Path, tmp_path: Path, travel_max_mm: str
) -> None:
    """# SAFETY: Ohne sinnvollen Verfahrweg gäbe es keine wirksamen Softwaregrenzen."""
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    assert "travel_max_mm = 400.0" in source
    invalid_profile = tmp_path / "travel.toml"
    invalid_profile.write_text(
        source.replace("travel_max_mm = 400.0", f"travel_max_mm = {travel_max_mm}"),
        encoding="utf-8",
    )

    with pytest.raises(ProfileValidationError, match="travel_min_mm < travel_max_mm"):
        load_profile(invalid_profile)


@pytest.mark.parametrize(
    ("low", "high", "instead"),
    [("0.0", "120.0", "-120"), ("-100.0", "20.0", "-120"), ("-120.0", "-20.0", "-100")],
)
def test_machine_zero_has_to_be_the_top_of_z(
    repository_root: Path, tmp_path: Path, low: str, high: str, instead: str
) -> None:
    """# SAFETY: Vor jedem Werkzeugwechsel fährt Z auf null. Mit 0 bis 120 führe es in den Tisch,
    und mit -120 bis -20 lehnte LinuxCNC den Wechsel mitten im Programm ab."""
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    travel = "travel_min_mm = -120.0\ntravel_max_mm = 0.0\n"
    assert source.count(travel) == 1
    upside_down = source.replace(travel, f"travel_min_mm = {low}\ntravel_max_mm = {high}\n")
    # Die Messstellen des Simulators lägen sonst außerhalb und verdeckten, worum es hier geht.
    profile = tmp_path / "sim.toml"
    profile.write_text(upside_down.replace("z = -80.0", f"z = {low}"), encoding="utf-8")

    with pytest.raises(ProfileValidationError) as invalid:
        load_profile(profile)

    (_, problem) = str(invalid.value).splitlines()
    assert problem.startswith('- $["axes"]["z"]["travel_max_mm"]: Expected 0')
    assert f"travel_min_mm = {instead} instead of" in problem


def _with_homing_order(repository_root: Path, directory: Path, numbers: tuple[int, ...]) -> Path:
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    before, *blocks = source.split("sequence = ")
    assert len(blocks) == len(numbers)
    changed = [f"{number}{block[1:]}" for number, block in zip(numbers, blocks, strict=True)]
    profile = directory / "sim.toml"
    profile.write_text("sequence = ".join([before, *changed]), encoding="utf-8")
    return profile


@pytest.mark.parametrize("numbers", [(0, 1, 3), (0, 0, 2), (2, 2, 2), (2, 3, 2)])
def test_a_gap_in_the_homing_order_is_refused(
    repository_root: Path, tmp_path: Path, numbers: tuple[int, ...]
) -> None:
    """LinuxCNC hört an der Lücke auf. Angekündigt war Y, gefahren ist sie nie."""
    with pytest.raises(ProfileValidationError, match="without a gap"):
        load_profile(_with_homing_order(repository_root, tmp_path, numbers))


@pytest.mark.parametrize("numbers", [(0, 0, 0), (1, 1, 1), (1, 2, 3), (2, 0, 1), (1, 1, 0)])
def test_every_homing_order_without_a_gap_is_fine(
    repository_root: Path, tmp_path: Path, numbers: tuple[int, ...]
) -> None:
    profile = load_profile(_with_homing_order(repository_root, tmp_path, numbers))

    assert tuple(axis.homing.sequence for axis in profile.axes.values()) == numbers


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


@pytest.mark.parametrize(
    ("replacement", "expected_path"),
    [
        ("fine_feed_mm_min = 240.0", '$["probe"]["fine_feed_mm_min"]'),
        ("retract_distance_mm = 50.0", '$["probe"]["retract_distance_mm"]'),
    ],
)
def test_rejects_unsafe_probe_motion_relationships(
    repository_root: Path,
    tmp_path: Path,
    replacement: str,
    expected_path: str,
) -> None:
    """# SAFETY: Profilierte Fein- und Abhebewegung darf keine Suchgrenze überfahren."""
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    invalid_profile = tmp_path / "unsafe-probe.toml"
    key = (
        "fine_feed_mm_min = 30.0" if replacement.startswith("fine") else "retract_distance_mm = 2.0"
    )
    invalid_profile.write_text(source.replace(key, replacement), encoding="utf-8")

    with pytest.raises(ProfileValidationError) as raised:
        load_profile(invalid_profile)

    assert expected_path in str(raised.value)


def test_probe_requires_all_movement_values_without_defaults(
    repository_root: Path, tmp_path: Path
) -> None:
    """Ein unvollständiger Probe-Block wird vor jedem G38-Zyklus verworfen."""
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    invalid_profile = tmp_path / "missing-probe-feed.toml"
    invalid_profile.write_text(source.replace("fine_feed_mm_min = 30.0\n", ""), encoding="utf-8")

    with pytest.raises(ProfileValidationError) as raised:
        load_profile(invalid_profile)

    assert '$["probe"]' in str(raised.value)
    assert "fine_feed_mm_min" in str(raised.value)


def test_rejects_toolsetter_position_outside_profile_travel(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Ein fester Messtaster darf nie außerhalb der profilierten Achsgrenzen liegen."""
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    invalid_profile = tmp_path / "outside-toolsetter.toml"
    invalid_profile.write_text(
        source.replace("x = 350.0, y = 250.0", "x = 450.0, y = 250.0"), encoding="utf-8"
    )

    with pytest.raises(ProfileValidationError) as raised:
        load_profile(invalid_profile)

    assert '$["probe"]["toolsetter"]["position_machine_mm"]["x"]' in str(raised.value)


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
