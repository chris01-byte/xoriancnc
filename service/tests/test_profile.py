"""Tests für Laden und Prüfen der Maschinenprofile (ADR-0029)."""

from __future__ import annotations

import copy
import re
import tomllib
from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from config.cards import CARDS
from config.profile import (
    ManualHoming,
    ParkingProfile,
    ProfileValidationError,
    SwitchHoming,
    fastest_within,
    load_profile,
    overshoot_mm,
)
from core.configuration import generate_machine_configuration
from tests.mesa_profiles import (
    BOARDS,
    as_toml,
    changed,
    closed,
    document,
    load,
    opened,
    probe,
    toolsetter,
)


def _sim(repository_root: Path) -> dict[str, Any]:
    return tomllib.loads((repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8"))


def _refused(directory: Path, wanted: Mapping[str, Any]) -> ProfileValidationError:
    path = directory / "refused.toml"
    path.write_text(as_toml(wanted), encoding="utf-8")
    with pytest.raises(ProfileValidationError) as raised:
        load_profile(path)
    return raised.value


# ---- Laden ---------------------------------------------------------------------------------------


def test_loads_the_simulator_profile(repository_root: Path) -> None:
    """Das mitgelieferte Simulatorprofil erfüllt den API-Vertrag."""
    profile = load_profile(repository_root / "profiles" / "sim.toml")

    assert (profile.machine_name, profile.controller_type) == ("Simulator", "sim")
    assert profile.axes["z"].homing == SwitchHoming(0, "plus", 400.0, 1.0)
    assert profile.spindle.rpm_max == 24000.0
    assert profile.probe is not None and profile.toolsetter is not None
    assert (profile.probe.tool, profile.has_card, profile.warnings) == (99, False, ())


@pytest.mark.parametrize("board", BOARDS)
def test_loads_a_complete_profile_for_every_card(tmp_path: Path, board: str) -> None:
    profile = load(tmp_path, board)

    assert profile.has_card and profile.card is CARDS[board]
    assert profile.estop_feedback is not None and profile.estop_feedback.is_normally_closed
    drive = profile.axes["y"].drive
    assert drive is not None and (drive.channel, drive.steps_per_mm) == (1, 800.0)
    assert drive.times.highest_frequency_hz == 200_000.0
    # Warnungen gibt es nur, wo sich an der kleinen Karte Schalter einen Eingang teilen.
    assert {warning.code for warning in profile.warnings} <= {"shared_input"}
    assert bool(profile.warnings) is (board == "7i96s")


def test_a_simulator_profile_of_the_first_version_still_loads(
    repository_root: Path, tmp_path: Path
) -> None:
    """Es liegt auf jeder Installation. Nach dem Update startet die Steuerung sonst nicht mehr."""
    old = repository_root / "service" / "tests" / "fixtures" / "sim-erste-fassung.toml"
    today = load_profile(repository_root / "profiles" / "sim.toml")

    loaded = load_profile(old)

    assert loaded.parking is None, "Eine Parkstelle kannte sie noch nicht."
    same = {name: getattr(today, name) for name in ("source_path", "runtime_name", "parking")}
    assert replace(loaded, **same) == today
    # Ältere enthalten noch leere Abschnitte und den für das Netz, der seit ADR-0028 nichts bewirkt.
    text = old.read_text(encoding="utf-8")
    for section in ("[custom_hal]", "[custom_hal]\nlines = []", '[network]\nbind_address = "::"'):
        path = tmp_path / "older.toml"
        path.write_text(f"{text}\n{section}\n", encoding="utf-8")
        assert load_profile(path).axes == today.axes
    path.write_text(text.replace("[axes.x]", "[axes.x]\nspeed = 3"), encoding="utf-8")
    with pytest.raises(ProfileValidationError, match=r"axes\.x\.speed"):
        load_profile(path)


def test_what_the_first_version_allowed_the_simulator_still_loads(
    repository_root: Path, tmp_path: Path
) -> None:
    """Sonst stünde jemand nach dem Update ohne Steuerung da."""
    old = repository_root / "service" / "tests" / "fixtures" / "sim-erste-fassung.toml"
    text = old.read_text(encoding="utf-8")
    slow = text.replace("max_accel_mm_s2 = 300.0", "max_accel_mm_s2 = 5.0")
    slow = slow.replace("max_velocity_mm_min = 3000.0", "max_velocity_mm_min = 1e9", 1)
    slow = re.sub(r"gpio = \d+", "gpio = 70", slow)
    assert slow.count("= 5.0") > 1 and "gpio = 70" in slow
    path = tmp_path / "old.toml"
    path.write_text(slow, encoding="utf-8")
    profile = load_profile(path)
    assert (profile.axes["x"].max_accel_mm_s2, profile.axes["y"].max_accel_mm_s2) == (20.0, 20.0)
    assert profile.axes["x"].max_velocity_mm_min == 200_000.0
    assert profile.axes["y"].max_velocity_mm_min == 3000.0
    # Aus 600 mm/min käme eine so träge Achse nicht mehr rechtzeitig zum Stehen.
    assert profile.probe is not None and profile.probe.fast_feed_mm_min == 597.0


def test_a_card_profile_of_the_first_version_is_refused(tmp_path: Path) -> None:
    """Es nannte Pins, die es an den Klemmen nicht gibt. Raten wäre hier gefährlich."""
    wanted = document()
    del wanted["profile_version"]
    (issue,) = _refused(tmp_path, wanted).issues
    assert issue.path == "profile_version"
    assert "vorlage-mesa.toml" in issue.message


def test_the_template_names_every_open_value(repository_root: Path) -> None:
    """# SAFETY: Eine Vorlage läuft nie aus Versehen, auch nicht mit plausiblen Werten."""
    template = repository_root / "profiles" / "vorlage-mesa.toml"
    with pytest.raises(ProfileValidationError) as raised:
        load_profile(template)

    (issue,) = raised.value.issues
    assert issue.found == "TODO"
    lines = template.read_text(encoding="utf-8").splitlines()
    marked = [str(number) for number, line in enumerate(lines, start=1) if "TODO" in line]
    assert issue.path == f"Zeile {', '.join(marked)}"
    assert len(marked) > 20
    # Sonst stimmt sie: Fallen die Marken weg, bleibt kein Fehler übrig.
    path = template.parent.parent / "service" / "tests" / "fixtures" / "ausgefuellt.toml"
    text = template.read_text(encoding="utf-8").replace("TODO", "")
    assert not path.exists()
    try:
        path.write_text(text, encoding="utf-8")
        assert load_profile(path).has_card
    finally:
        path.unlink()


def test_the_examples_in_the_template_are_valid(repository_root: Path, tmp_path: Path) -> None:
    """Wer die Rauten davor löscht, bekommt weder Fehler noch Warnung."""
    template = (repository_root / "profiles" / "vorlage-mesa.toml").read_text(encoding="utf-8")
    template = template.replace("TODO", "")
    before, begin, rest = template.partition("# [probe]\n")
    example, end, after = rest.partition("\n[coolant]")
    # Sätze dazwischen bleiben Kommentare.
    example = re.sub(r"(?m)^# (?=\[|\w+ = )", "", begin + example)
    profiles = []
    for name, text in (("without", template), ("with", f"{before}{example}{end}{after}")):
        path = tmp_path / f"{name}.toml"
        path.write_text(text, encoding="utf-8")
        profiles.append(load_profile(path))
    without, complete = profiles
    assert complete.probe is not None and complete.toolsetter is not None
    assert complete.parking is not None
    assert complete.warnings == without.warnings


def test_a_file_that_is_no_profile_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "broken.toml"
    with pytest.raises(ProfileValidationError, match="Es gibt sie nicht"):
        load_profile(path)
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(ProfileValidationError, match="lässt sich nicht lesen"):
        load_profile(path)
    path.write_text("[machine\n", encoding="utf-8")
    with pytest.raises(ProfileValidationError, match="kein gültiges TOML"):
        load_profile(path)


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("# oben\n[machine\nname = 1\n", 2),
        ("[machine]\nname = 'a'\nname = 'b'\n", 3),
        ("[machine]\nname = \n", 2),
        ("[machine]\nname = 'a' # TODO\n\n# TODO\n", 2),
        # „At end of document“ steht dann da. Ein Anführungszeichen oder eine Klammer fehlt.
        ("[machine]\nname = 'a", 2),
        ("[machine]\nname = [\n  1,\n\n\n", 3),
    ],
)
def test_the_editor_learns_the_line_of_a_mistake(tmp_path: Path, text: str, line: int) -> None:
    """Der Expertenmodus zeigt sie an. Bisher zählte man sie im Text ab."""
    path = tmp_path / "broken.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ProfileValidationError) as error:
        load_profile(path)
    (issue,) = error.value.issues
    assert issue.line == line and issue.path.startswith(f"Zeile {line}")


def test_what_is_missing_stands_in_no_line(tmp_path: Path) -> None:
    path = tmp_path / "short.toml"
    path.write_text("[machine]\nname = 'a'\n", encoding="utf-8")
    with pytest.raises(ProfileValidationError) as error:
        load_profile(path)
    assert {issue.line for issue in error.value.issues} == {None}


# ---- Nichts im Profil wird zu einem Befehl -------------------------------------------------------


def _all_texts(node: object, path: tuple[str, ...] = ()) -> Iterator[tuple[str, ...]]:
    """Nenne den Ort jedes Textes in einem Profil."""
    if isinstance(node, str):
        yield path
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _all_texts(value, (*path, key))


@pytest.mark.parametrize("board", ["sim", *BOARDS])
def test_no_text_in_a_profile_becomes_a_line_of_its_own(
    repository_root: Path, tmp_path: Path, board: str
) -> None:
    """# SAFETY: LinuxCNC führt Zeilen aus INI und HAL aus, manche mit Systemrechten (B-37).

    Jeder Text des Profils bekommt einen Zeilenumbruch und einen Befehl dahinter. Entweder lehnt der
    Service das Profil ab, oder der Befehl steht in keiner erzeugten Datei am Anfang einer Zeile.
    """
    source = _sim(repository_root) if board == "sim" else document(board)
    places = list(_all_texts(source))
    assert ("machine", "name") in places and len(places) >= 8
    accepted = set()
    for number, place in enumerate(places):
        for line_break in ("\n", "\r", "\r\n", "\x0b", "\x0c", "\x85", "\u2028", "\\\n"):
            wanted = copy.deepcopy(source)
            *parents, last = place
            node: Any = wanted
            for parent in parents:
                node = node[parent]
            node[last] += f"{line_break}loadusr -w touch owned{line_break}"
            path = tmp_path / f"evil-{number}.toml"
            path.write_text(as_toml(wanted), encoding="utf-8")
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


# ---- Fehler --------------------------------------------------------------------------------------

_GENERAL = [
    ({"axes.x.travel_min_mm": 400}, "axes.x.travel_min_mm", "unter 400"),
    ({"axes.x.travel_max_mm": -1}, "axes.x.travel_min_mm", "unter -1"),
    ({"axes.x.travel_max_mm": 400_000}, "axes.x.travel_max_mm", "höchstens 20000"),
    ({"axes.z.travel_min_mm": -120_000}, "axes.z.travel_min_mm", "mindestens -20000"),
    ({"axes.y.homing.velocity_mm_min": 9000}, "axes.y.homing.velocity_mm_min", "höchstens 3000"),
    ({"axes.z.homing.backoff_mm": 15, "axes.z.travel_min_mm": -10}, "axes.z.homing.backoff_mm", ""),
    ({"spindle.rpm_min": 30000}, "spindle.rpm_min", "also 24000"),
    ({"axes.x.max_accel_mm_s2": 19.9}, "axes.x.max_accel_mm_s2", "mindestens 20"),
    ({"axes.x.max_accel_mm_s2": 50_001}, "axes.x.max_accel_mm_s2", "höchstens 50000"),
    ({"axes.x.max_velocity_mm_min": 200_001}, "axes.x.max_velocity_mm_min", "höchstens 200000"),
    ({"axes.x.travel_max_mm": float("inf")}, "axes.x.travel_max_mm", "höchstens 20000"),
    ({"spindle.rpm_max": float("inf")}, "spindle.rpm_max", "endliche"),
    ({"axes.x.max_velocity_mm_min": float("nan")}, "axes.x.max_velocity_mm_min", "endliche"),
    ({"machine.name": "Eins\u00a0Zwei"}, "machine.name", "druckbare"),
    ({"machine.name": ""}, "machine.name", "mindestens 1"),
    ({"axes.x.homing.sequence": None}, "axes.x.homing.sequence", "eine Angabe"),
    ({"axes.x.homing.at_mm": 3}, "axes.x.homing.at_mm", "hier nichts"),
    ({"axes.x.homing.method": "guess"}, "axes.x.homing.method", "„switch“, „manual“"),
    ({"axes.x.homing.farbe": "rot"}, "axes.x.homing.farbe", "sequence"),
    ({"axes.x.homing": {"method": "manual", "at_mm": 401}}, "axes.x.homing.at_mm", "0 und 400"),
    ({"axes.x.homing": {"method": "manual"}}, "axes.x.homing.at_mm", "eine Angabe"),
    ({"controller.type": "plc"}, "controller.type", "„sim“, „mesa“"),
    ({"profile_version": 3}, "profile_version", "2"),
]


@pytest.mark.parametrize("kind", ["sim", "mesa"])
@pytest.mark.parametrize(("change", "path", "expected"), _GENERAL)
def test_names_place_and_expectation_of_a_mistake(
    repository_root: Path,
    tmp_path: Path,
    kind: str,
    change: dict[str, object],
    path: str,
    expected: str,
) -> None:
    # Ohne Messtaster und Parkstelle, denn sie lägen bei manchem Fehler zusätzlich außerhalb.
    without = {"probe": None, "toolsetter": None, "parking": None}
    source = changed(_sim(repository_root), without) if kind == "sim" else document()
    if "axes.x.homing" in change and kind == "mesa":
        change = {**change, "axes.x.switches.home": None}
    text = as_toml(changed(source, change)).replace("Infinity", "inf").replace("NaN", "nan")
    file = tmp_path / "wrong.toml"
    file.write_text(text, encoding="utf-8")
    with pytest.raises(ProfileValidationError) as raised:
        load_profile(file)

    (issue,) = raised.value.issues
    assert issue.path == path
    assert expected in issue.expected
    # Jede Meldung erklärt auch, worum es geht.
    assert len(issue.message) > 15


def test_reports_every_mistake_at_once(tmp_path: Path) -> None:
    """Wer zehn Angaben ausfüllt, möchte nicht zehnmal prüfen lassen."""
    wrong = {"axes.x.travel_max_mm": -5, "spindle.enable": {"output": 40}, "coolant": {}}
    wrong |= {"axes.y.drive.channel": 0}
    paths = {issue.path for issue in _refused(tmp_path, changed(document(), wrong)).issues}
    assert paths == {"spindle.enable.output"}  # Das Schema zuerst, danach passt erst der Rest.
    wrong["spindle.enable"] = {"output": 20}
    paths = {issue.path for issue in _refused(tmp_path, changed(document(), wrong)).issues}
    assert paths == {"axes.x.travel_min_mm", "spindle.enable.output", "axes.y.drive.channel"}


@pytest.mark.parametrize(("bottom", "top"), [(0, 120), (-125, -5)])
def test_machine_zero_has_to_be_the_top_of_z(tmp_path: Path, bottom: int, top: int) -> None:
    """# SAFETY: Vor jedem Werkzeugwechsel fährt Z auf null. Mit 0 bis 120 führe es in den Tisch,
    auch wenn oben der Referenzschalter liegt, mit -125 bis -5 oben aus seinem Weg heraus."""
    wanted = changed(document(), {"axes.z.travel_min_mm": bottom, "axes.z.travel_max_mm": top})
    (issue,) = _refused(tmp_path, wanted).issues
    assert (issue.path, issue.expected, issue.found) == ("axes.z.travel_max_mm", "0", str(top))
    assert f"Das untere Ende liegt dann bei -120 statt {bottom}" in issue.message


@pytest.mark.parametrize("numbers", [(2, 2, 0), (1, 3, 0), (3, 3, 2), (2, 2, 2)])
def test_a_gap_in_the_homing_order_is_refused(
    tmp_path: Path, numbers: tuple[int, int, int]
) -> None:
    """LinuxCNC hört an der Lücke auf. Angekündigt war Y, gefahren ist sie nie."""
    change = {f"axes.{a}.homing.sequence": n for a, n in zip("xyz", numbers, strict=True)}
    (issue,) = _refused(tmp_path, changed(document(), change)).issues
    assert "ohne Lücke" in issue.expected


@pytest.mark.parametrize("numbers", [(1, 1, 0), (1, 2, 0), (2, 1, 0), (2, 3, 1), (0, 0, 0)])
def test_every_homing_order_without_a_gap_is_fine(
    tmp_path: Path, numbers: tuple[int, int, int]
) -> None:
    change = {f"axes.{a}.homing.sequence": n for a, n in zip("xyz", numbers, strict=True)}
    path = tmp_path / "order.toml"
    path.write_text(as_toml(changed(document(), change)), encoding="utf-8")
    axes = load_profile(path).axes.values()
    assert tuple(a.homing.sequence for a in axes if isinstance(a.homing, SwitchHoming)) == numbers


@pytest.mark.parametrize(
    ("change", "path"),
    [
        ({"probe.fine_feed_mm_min": 601}, "probe.fine_feed_mm_min"),
        # So suchte er stundenlang.
        ({"probe.fine_feed_mm_min": 0.01}, "probe.fine_feed_mm_min"),
        ({"toolsetter.fast_feed_mm_min": 4, "toolsetter.fine_feed_mm_min": 4}, None),
        ({"probe.retract_distance_mm": 50}, "probe.retract_distance_mm"),
        ({"probe.fast_feed_mm_min": None}, "probe.fast_feed_mm_min"),
        ({"probe.tool": 0}, "probe.tool"),
        ({"toolsetter.x_mm": 401}, "toolsetter.x_mm"),
        ({"toolsetter.y_mm": -1}, "toolsetter.y_mm"),
        ({"toolsetter.fine_feed_mm_min": 601}, "toolsetter.fine_feed_mm_min"),
        ({"toolsetter.plate_diameter_mm": None}, "toolsetter.plate_diameter_mm"),
    ],
)
def test_refuses_probe_values_that_cannot_work(
    repository_root: Path, tmp_path: Path, change: dict[str, object], path: str | None
) -> None:
    """# SAFETY: Fein- und Abhebeweg überfahren keine Suchgrenze, der Messtaster ist erreichbar."""
    issues = _refused(tmp_path, changed(_sim(repository_root), change)).issues
    assert [issue.path for issue in issues] == ([*change] if path is None else [path])


def test_a_parking_place_is_loaded(tmp_path: Path) -> None:
    """Die Stelle auf dem Tisch ist freiwillig, dann bleiben X und Y stehen (ADR-0043)."""
    assert load(tmp_path).parking is None
    full = {"x_mm": 380, "y_mm": 20, "z_mm": -95, "max_tool_mm": 30}
    assert load(tmp_path, parking=full).parking == ParkingProfile(-95.0, 30.0, 380.0, 20.0)
    high = load(tmp_path, parking={"z_mm": 0, "max_tool_mm": 0})
    assert high.parking == ParkingProfile(0.0, 0.0)


@pytest.mark.parametrize(
    ("change", "path"),
    [
        ({"parking.x_mm": 401}, "parking.x_mm"),
        ({"parking.y_mm": -1}, "parking.y_mm"),
        ({"parking.z_mm": -121}, "parking.z_mm"),
        ({"parking.z_mm": 1}, "parking.z_mm"),
        ({"parking.x_mm": None}, "parking.x_mm"),
        ({"parking.max_tool_mm": None}, "parking.max_tool_mm"),
        ({"axes.x.holds_without_power": False}, "axes.x.holds_without_power"),
    ],
)
def test_refuses_a_parking_place_nobody_can_reach(
    tmp_path: Path, change: dict[str, object], path: str
) -> None:
    """# SAFETY: Sonst lehnte LinuxCNC die Fahrt erst ab, wenn die Spindel schon drüben steht."""
    full = {"x_mm": 380, "y_mm": 20, "z_mm": -95, "max_tool_mm": 30}
    source = changed(document(), {"parking": full})
    issues = _refused(tmp_path, changed(source, change)).issues
    assert [issue.path for issue in issues] == [path]


@pytest.mark.parametrize(
    ("feed_mm_min", "accel_mm_s2", "measured_mm"),
    [
        (120, 300, 0.018),
        (600, 300, 0.354),
        (1500, 300, 2.134),
        (3000, 300, 8.434),
        (600, 200, 0.52),
        (1500, 200, 3.175),
    ],
)
def test_the_way_after_a_contact_is_never_promised_too_short(
    feed_mm_min: float, accel_mm_s2: float, measured_mm: float
) -> None:
    """# SAFETY: Gemessen an LinuxCNC 2.9.4. Es bremst dabei nur mit halber Beschleunigung."""
    promised = overshoot_mm(feed_mm_min, accel_mm_s2)
    assert measured_mm <= promised < measured_mm + 0.26
    assert fastest_within(promised, accel_mm_s2) == pytest.approx(feed_mm_min)


@pytest.mark.parametrize("section", ["probe", "toolsetter"])
def test_a_probe_must_give_way_further_than_the_axis_goes_on(
    repository_root: Path, tmp_path: Path, section: str
) -> None:
    """# SAFETY: Bisher nahm das Profil jeden Vorschub an, auch 100000 mm/min. Der Taster bricht."""
    sim = _sim(repository_root)
    wanted = changed(sim, {f"{section}.fast_feed_mm_min": 100_000})
    (issue,) = _refused(tmp_path, wanted).issues
    assert (issue.path, issue.expected) == (f"{section}.fast_feed_mm_min", "höchstens 1860")
    # Der Taster berührt etwas in jeder Richtung, der Messtaster nur von oben und von der Seite. Es
    # zählt immer die Achse, die am langsamsten bremst.
    for axis in "xyz":
        lazy = {f"axes.{axis}.max_accel_mm_s2": 40, f"{section}.fast_feed_mm_min": 1500}
        (issue,) = _refused(tmp_path, changed(sim, lazy)).issues
        assert issue.path == f"{section}.fast_feed_mm_min"
    # Was sie dann nennt, ist auch erlaubt.
    path = tmp_path / "fine.toml"
    path.write_text(as_toml(changed(sim, {f"{section}.fast_feed_mm_min": 1860})), encoding="utf-8")
    assert load_profile(path).probe is not None


@pytest.mark.parametrize("missing", ["probe", "toolsetter"])
def test_a_machine_may_have_only_one_of_the_two(
    repository_root: Path, tmp_path: Path, missing: str
) -> None:
    path = tmp_path / "one.toml"
    path.write_text(as_toml(changed(_sim(repository_root), {missing: None})), encoding="utf-8")
    profile = load_profile(path)
    assert (profile.probe is None, profile.toolsetter is None) == (
        missing == "probe",
        missing == "toolsetter",
    )


def test_a_simulated_probe_from_before_is_taken_over(repository_root: Path, tmp_path: Path) -> None:
    """Auch eine Fassung mit profile_version 2 kannte noch den gedachten Kontaktpunkt."""
    old = {
        "tip_diameter_mm": 4.0,
        "input": opened(0),
        "fast_feed_mm_min": 120.0,
        "fine_feed_mm_min": 30.0,
        "max_search_distance_mm": 50.0,
        "retract_distance_mm": 2.0,
        "simulation": {"trigger_position_machine_mm": {"x": 50.0, "y": 50.0, "z": -80.0}},
        "toolsetter": {
            "position_machine_mm": {"x": 350.0, "y": 250.0, "z": -80.0},
            "reference_height_mm": 100.0,
        },
    }
    sim = _sim(repository_root)
    path = tmp_path / "sim.toml"
    path.write_text(as_toml(changed(sim, {"probe": old, "toolsetter": None})), encoding="utf-8")
    today = load_profile(repository_root / "profiles" / "sim.toml")
    assert replace(load_profile(path), source_path=today.source_path) == today
    # An einer Karte kann niemand raten, wie weit ein echter Taster nachgibt.
    paths = {issue.path for issue in _refused(tmp_path, {**document(), "probe": old}).issues}
    assert {"probe.tool", "probe.overtravel_mm"} <= paths


# ---- Fehler an der Karte -------------------------------------------------------------------------


@pytest.mark.parametrize("missing", ["controller.ip", "controller.board", "safety", "axes.x.drive"])
def test_a_card_needs_a_complete_profile(tmp_path: Path, missing: str) -> None:
    (issue,) = _refused(tmp_path, changed(document(), {missing: None})).issues
    assert (issue.path, issue.found) == (missing, "nichts")


@pytest.mark.parametrize(
    "missing",
    [f"axes.z.drive.{name}" for name in ("pulse_ns", "pause_ns", "dir_setup_ns", "dir_hold_ns")]
    + ["axes.z.drive.reverse", "axes.y.switches", "spindle.spinup_s", "spindle.enable"],
)
def test_what_only_the_data_sheet_knows_is_never_invented(tmp_path: Path, missing: str) -> None:
    """# SAFETY: Mit den Vorgaben des Treibers verlöre ein Antrieb Schritte (B-21)."""
    (issue,) = _refused(tmp_path, changed(document(), {missing: None})).issues
    assert (issue.path, issue.found) == (missing, "nichts")


@pytest.mark.parametrize("name", ["pulse_ns", "pause_ns", "dir_setup_ns", "dir_hold_ns"])
@pytest.mark.parametrize("path", ["axes.x.drive", "spindle.step_dir"])
def test_microseconds_are_not_taken_for_nanoseconds(tmp_path: Path, path: str, name: str) -> None:
    """# SAFETY: Wer 5 statt 5000 einträgt, bekäme Pulse, die kein Antrieb erkennt. Der Motor steht,
    und die Anzeige läuft (B-203)."""
    for value in (5, 99):
        (issue,) = _refused(tmp_path, changed(document("7i95"), {f"{path}.{name}": value})).issues
        assert (issue.path, issue.found) == (f"{path}.{name}", str(value))
        assert "100" in issue.expected


@pytest.mark.parametrize("path", ["axes.x.drive.steps_per_mm", "spindle.step_dir.steps_per_rev"])
@pytest.mark.parametrize("value", [1 / 320, 0.99])
def test_the_way_of_a_step_is_not_taken_for_a_number_of_steps(
    tmp_path: Path, path: str, value: float
) -> None:
    """# SAFETY: Wer mm je Schritt statt Schritte je mm einträgt, dessen Motor steht, und die
    Anzeige läuft (B-206)."""
    (issue,) = _refused(tmp_path, changed(document("7i95"), {path: value})).issues
    assert (issue.path, issue.expected) == (path, "mindestens 1")
    assert load(tmp_path, "7i95", **{path.replace(".", "__"): 1}).has_card


@pytest.mark.parametrize(
    "address",
    [
        *("8.8.8.8", "0.0.0.0", "127.0.0.1", "255.255.255.255", "224.0.0.1"),
        *("9.255.255.255", "11.0.0.1", "172.15.0.1", "172.32.0.1", "192.167.1.1", "192.169.1.1"),
    ],
)
def test_a_card_hangs_on_the_own_cable(tmp_path: Path, address: str) -> None:
    """# SAFETY: Dorthin gehen tausend Pakete je Sekunde, sobald die Steuerung startet (B-206)."""
    (issue,) = _refused(tmp_path, changed(document(), {"controller.ip": address})).issues
    assert (issue.path, issue.found) == ("controller.ip", f"„{address}“")
    assert "192.168." in issue.expected


@pytest.mark.parametrize(
    "address", ["192.168.1.121", "10.10.10.10", "172.16.0.1", "172.31.255.1", "169.254.7.7"]
)
def test_every_address_of_an_own_network_will_do(tmp_path: Path, address: str) -> None:
    assert load(tmp_path, controller__ip=address).controller_ip == address


def test_the_estop_feedback_has_to_be_normally_closed(tmp_path: Path) -> None:
    """# SAFETY: Mit einem Schließer sähe ein abgerissener Draht aus wie ein freier Not-Aus."""
    wanted = changed(document(), {"safety.estop_feedback": opened(0)})
    (issue,) = _refused(tmp_path, wanted).issues
    assert issue.path == "safety.estop_feedback.contact"


@pytest.mark.parametrize(
    ("change", "wanted", "possible"),
    [
        # 3000 mm/min mit 800 Schritten je mm sind 40 kHz.
        ({"axes.x.drive.pulse_ns": 10000, "axes.x.drive.pause_ns": 10001}, "40,0", "40,0"),
        ({"axes.x.drive.pulse_ns": 160000, "axes.x.drive.pause_ns": 160000}, "40,0", "2,5"),
        ({"axes.x.drive.steps_per_mm": 3300}, "165,0", "160,0"),
    ],
)
def test_a_drive_that_cannot_keep_up_is_refused_with_the_sum(
    tmp_path: Path, change: dict[str, object], wanted: str, possible: str
) -> None:
    """# SAFETY: Er verlöre Schritte, und niemand merkte es."""
    (issue,) = _refused(tmp_path, changed(document(), change)).issues
    assert issue.path == "axes.x.drive"
    assert (issue.found, issue.expected) == (f"{wanted} kHz", f"höchstens {possible} kHz")
    assert "3000 mm/min" in issue.message


def test_a_drive_just_fast_enough_is_fine(tmp_path: Path) -> None:
    """200 kHz mit einem Viertel Reserve sind 160 kHz, das sind 3000 mm/min mit 3200 Schritten."""
    drive = load(tmp_path, axes__x__drive__steps_per_mm=3200).axes["x"].drive
    assert drive is not None and drive.steps_per_mm == 3200.0


def test_a_spindle_that_cannot_keep_up_is_refused(tmp_path: Path) -> None:
    wanted = changed(document("7i95"), {"spindle.step_dir.steps_per_rev": 500})
    (issue,) = _refused(tmp_path, wanted).issues
    assert issue.path == "spindle.step_dir"
    assert "24000 U/min" in issue.message


@pytest.mark.parametrize("board", BOARDS)
def test_a_terminal_has_to_exist_on_this_card(tmp_path: Path, board: str) -> None:
    card = CARDS[board]
    for change, path in (
        ({"probe": probe(opened(card.inputs))}, "probe.input.input"),
        ({"coolant.mist": {"output": card.outputs}}, "coolant.mist.output"),
        ({"axes.z.drive.channel": card.step_channels}, "axes.z.drive.channel"),
    ):
        if card.inputs == 32 and "probe" in change:
            continue  # So hohe Nummern lehnt schon das Schema ab.
        if card.step_channels == 6 and "axes.z.drive.channel" in change:
            continue
        (issue,) = _refused(tmp_path, changed(document(board), change)).issues
        assert issue.path == path
        assert card.label in issue.message
    if board != "7i76e":
        wanted = changed(document(board), {"spindle.enable": {"output": "spinena"}})
        assert [i.path for i in _refused(tmp_path, wanted).issues] == ["spindle.enable.output"]


def test_both_probes_may_hang_on_one_terminal(tmp_path: Path) -> None:
    """Viele Maschinen haben nur einen Eingang dafür. Nichts anderes darf mit daran hängen."""
    number = CARDS["7i76e"].inputs - 1
    both = {"probe": probe(opened(number)), "toolsetter": toolsetter(opened(number))}
    profile = load(tmp_path, **both)
    # SAFETY: Ein Schließer meldet einen abgerissenen Draht nicht.
    paths = [warning.path for warning in profile.warnings if warning.code == "normally_open"]
    assert paths == ["probe.input.contact", "toolsetter.input.contact"]
    mixed = {**both, "toolsetter": toolsetter(closed(number))}
    (issue,) = _refused(tmp_path, changed(document(), mixed)).issues
    assert issue.path == "toolsetter.input.contact"
    shared = {"probe": probe(opened(number)), "spindle.at_speed": opened(number)}
    (issue,) = _refused(tmp_path, changed(document(), shared)).issues
    assert "keinen Eingang teilen" in issue.message
    quiet = {"probe": probe(closed(number))}
    assert not [w for w in load(tmp_path, **quiet).warnings if w.code == "normally_open"]


def test_an_analog_spindle_needs_an_analog_output(tmp_path: Path) -> None:
    wanted = changed(document("7i95"), {"spindle.output": "analog", "spindle.step_dir": None})
    (issue,) = _refused(tmp_path, wanted).issues
    assert (issue.path, issue.found) == ("spindle.output", "„analog“")


def test_clock_values_belong_to_a_spindle_with_clock_only(tmp_path: Path) -> None:
    clock = document("7i95")["spindle"]["step_dir"]
    for wanted in (
        changed(document(), {"spindle.step_dir": clock}),
        changed(document("7i95"), {"spindle.step_dir": None}),
    ):
        (issue,) = _refused(tmp_path, wanted).issues
        assert issue.path == "spindle.step_dir"


def test_an_axis_that_searches_a_switch_needs_one(tmp_path: Path) -> None:
    """# SAFETY: Sonst sucht sie weiter bis an ihren Anschlag."""
    (issue,) = _refused(tmp_path, changed(document(), {"axes.y.switches.home": None})).issues
    assert issue.path == "axes.y.switches.home"
    manual = {"axes.y.homing": {"method": "manual", "at_mm": 0}}
    (issue,) = _refused(tmp_path, changed(document(), manual)).issues
    assert (issue.path, issue.expected) == ("axes.y.switches.home", "nichts")


# ---- Wer teilt sich einen Ein- oder Ausgang? -----------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"axes.x.switches.max": closed(1)},
        # Alle Endschalter der Maschine in einer Reihe.
        {f"axes.{a}.switches.{side}": closed(1) for a in "xyz" for side in ("min", "max")},
        # Der Endschalter ist auch der Referenzschalter: X sucht nach minus.
        {"axes.x.switches.home": closed(1)},
        {"axes.x.switches.home": closed(1), "axes.x.switches.max": closed(1)},
        {f"axes.{a}.drive.fault": closed(4) for a in "xyz"},
        {"axes.x.drive.fault": closed(14)},
    ],
)
def test_switches_that_mean_the_same_may_share_an_input(
    tmp_path: Path, change: dict[str, object]
) -> None:
    path = tmp_path / "shared.toml"
    path.write_text(as_toml(changed(document(), change)), encoding="utf-8")
    codes = [warning.code for warning in load_profile(path).warnings]
    assert codes == ["shared_input"]


@pytest.mark.parametrize(
    "change",
    [
        # SAFETY: X sucht nach minus, am Eingang hängt aber der Endschalter bei plus.
        {"axes.x.switches.home": closed(2)},
        # Beim Referenzieren von X schützte dieser Schalter auch Y nicht.
        {"axes.x.switches.home": closed(1), "axes.y.switches.min": closed(1)},
        {"axes.x.switches.home": closed(5)},
        {"axes.x.switches.home": closed(7)},
        {"axes.x.switches.min": closed(0)},
        {"axes.x.drive.fault": closed(1)},
        {"axes.x.switches.min": opened(13)},
        {"axes.x.drive.fault": closed(0)},
    ],
)
def test_anything_else_twice_on_an_input_is_a_mistake(
    tmp_path: Path, change: dict[str, object]
) -> None:
    (issue,) = _refused(tmp_path, changed(document(), change)).issues
    assert issue.expected == "ein freier Eingang"


def test_one_input_has_one_kind_of_contact(tmp_path: Path) -> None:
    wanted = changed(document(), {"axes.x.switches.max": opened(1)})
    (issue,) = _refused(tmp_path, wanted).issues
    assert (issue.path, issue.found) == ("axes.x.switches.max.contact", "beide")


def test_only_drives_may_share_an_output(tmp_path: Path) -> None:
    together = {f"axes.{a}.drive.enable": {"output": 5, "inverted": True} for a in "xy"}
    path = tmp_path / "enable.toml"
    path.write_text(as_toml(changed(document(), together)), encoding="utf-8")
    assert load_profile(path).warnings == ()
    for change in (
        {"coolant.mist": {"output": 2}},
        {"axes.x.drive.enable": {"output": 2, "inverted": False}},
        {**together, "axes.y.drive.enable": {"output": 5, "inverted": False}},
        {"spindle.reverse": {"output": "spinena"}},
        # Sie schaltet mit der Spindel ein, auch wenn deren Freigabe woanders hängt.
        {"spindle.enable": {"output": 0}, "coolant.mist": {"output": "spinena"}},
    ):
        (issue,) = _refused(tmp_path, changed(document(), change)).issues
        assert issue.expected == "ein freier Ausgang", change


# ---- Warnungen -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "code", "path", "text"),
    [
        ({"axes.x.switches.min": None}, "no_limit_switch", "axes.x.switches.min", "unteren"),
        ({"axes.z.switches.max": None}, "no_limit_switch", "axes.z.switches.max", "oberen"),
        ({"axes.y.switches.max": opened(6)}, "normally_open", "axes.y.switches.max.contact", ""),
        ({"axes.y.switches.home": opened(7)}, "normally_open", "axes.y.switches.home.contact", ""),
        ({"axes.y.drive.fault": opened(8)}, "normally_open", "axes.y.drive.fault.contact", ""),
        ({"spindle.fault": opened(14)}, "normally_open", "spindle.fault.contact", "Spindel"),
        ({"axes.y.drive.fault": None}, "no_drive_fault", "axes.y.drive.fault", "Antrieb Y"),
        (
            {"axes.x.homing": {"method": "manual", "at_mm": 0}, "axes.x.switches.home": None},
            "manual_reference",
            "axes.x.homing.method",
            "Achse X",
        ),
        ({"axes.z.homing.sequence": 1}, "z_not_first", "axes.z.homing.sequence", "nach oben"),
        ({"axes.z.homing.direction": "minus"}, "z_not_first", "axes.z.homing.sequence", ""),
        (
            {"axes.z.drive.enable": {"output": 4, "inverted": False}},
            "z_loses_power",
            "axes.z.drive.enable",
            "stromlos",
        ),
        (
            {"axes.z.holds_without_power": False},
            "z_sinks",
            "axes.z.holds_without_power",
            "Mit einer",
        ),
        (
            {"axes.z.holds_without_power": False, "parking": {"z_mm": -50, "max_tool_mm": 0}},
            "z_sinks",
            "axes.z.holds_without_power",
            "wenn jemand diese Taste drückt",
        ),
        (
            {"parking": {"z_mm": -50, "max_tool_mm": 30}},
            "parking_with_tool",
            "parking.max_tool_mm",
            "ab der Nase der leeren Spindel",
        ),
        (
            {"spindle.at_speed": None, "spindle.fault": None},
            "spindle_unwatched",
            "spindle.at_speed",
            "höchstens 2 s",
        ),
        ({"spindle.fault": None}, "no_spindle_fault", "spindle.fault", "fahren weiter"),
        (
            {"spindle.at_speed": closed(13)},
            "at_speed_normally_closed",
            "spindle.at_speed.contact",
            "",
        ),
        (
            {
                "axes.x.max_velocity_mm_min": 6000,
                "axes.x.max_accel_mm_s2": 50,
                "axes.x.homing.velocity_mm_min": 300,
            },
            "slow_braking",
            "axes.x.max_accel_mm_s2",
            "4.0 s und 200 mm",
        ),
        # 50 mm/s bei 200 mm/s² sind 6,25 mm, dazu 3 ms, bis LinuxCNC den Schalter bemerkt.
        (
            {"axes.x.homing.velocity_mm_min": 3000, "axes.x.max_accel_mm_s2": 200},
            "homing_overrun",
            "axes.x.homing.velocity_mm_min",
            "bis zu 6,4 mm hinter ihren Schalter",
        ),
    ],
)
def test_warns_of_what_is_allowed_but_has_consequences(
    tmp_path: Path, change: dict[str, object], code: str, path: str, text: str
) -> None:
    file = tmp_path / "warn.toml"
    file.write_text(as_toml(changed(document(), change)), encoding="utf-8")
    (warning,) = load_profile(file).warnings
    assert (warning.code, warning.path) == (code, path)
    assert text in warning.message


def test_somebody_who_has_measured_it_is_not_warned_of_a_sinking_z(tmp_path: Path) -> None:
    """Die Warnung zur Freigabe ist nur eine Vermutung. Gemessen bleibt Z stehen (ADR-0043)."""
    enable = {"output": 4, "inverted": False}
    assert [w.code for w in load(tmp_path, axes__z__drive__enable=enable).warnings] == [
        "z_loses_power"
    ]
    held = load(tmp_path, axes__z__drive__enable=enable, axes__z__holds_without_power=True)
    assert held.warnings == ()


def test_the_advice_for_a_slower_search_is_right(tmp_path: Path) -> None:
    """Wer sich daran hält, sieht die Warnung nicht mehr."""
    fast: dict[str, object] = {"axes__x__max_accel_mm_s2": 200, "axes__z__max_accel_mm_s2": 50}
    fast["axes__z__max_velocity_mm_min"] = 1200
    warnings = load(
        tmp_path,
        **fast,
        axes__x__homing__velocity_mm_min=3000,
        axes__z__homing__velocity_mm_min=1200,
    ).warnings
    advice = {}
    for warning in warnings:
        found = re.search(r"Mit (\d+) mm/min wäre es höchstens 1 mm", warning.message)
        assert found is not None, warning.message
        advice[warning.path.replace(".", "__")] = int(found[1])
    assert advice == {
        "axes__x__homing__velocity_mm_min": 1160,
        "axes__z__homing__velocity_mm_min": 590,
    }
    assert load(tmp_path, **fast, **advice).warnings == ()
    for path, speed in advice.items():
        assert len(load(tmp_path, **fast, **{**advice, path: speed + 20}).warnings) == 1


def test_a_changed_value_is_another_warning(tmp_path: Path) -> None:
    """# SAFETY: Wer einen Schließer an Eingang 6 bestätigt hat, hat nicht den an 20 gesehen."""
    ids = {
        load(tmp_path, axes__y__switches__max=opened(number)).warnings[0].id for number in (6, 20)
    }
    assert len(ids) == 2


def test_a_shared_home_switch_says_what_it_costs(tmp_path: Path) -> None:
    (warning,) = load(tmp_path, axes__x__switches__home=closed(1)).warnings
    assert "Während Achse X referenziert, schützt dort kein Endschalter" in warning.message


def test_a_manual_reference_needs_no_switch(tmp_path: Path) -> None:
    profile = load(
        tmp_path,
        axes__y__homing={"method": "manual", "at_mm": 12.5},
        axes__y__switches__home=None,
        axes__x__homing__sequence=1,
    )
    assert profile.axes["y"].homing == ManualHoming(12.5)
    # SAFETY: Sie gilt erst als referenziert, wenn alle Fahrten zu Ende sind.
    assert profile.manual_sequence == 2
