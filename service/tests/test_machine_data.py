"""Wo liegt, was jemand an einer Maschine eingerichtet hat (ADR-0030)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from config.profile import MachineIdentity, MachineProfile, SwitchHoming, load_profile
from core import machine_data
from core.machine_data import folder_of, measured_with, take_over
from core.zero_points import Known, ZeroPoints
from tests import mesa_profiles

ZERO_POINTS, KNOWN, TOOLS = "xoriancnc.var", "xoriancnc.known", "xoriancnc.tools.json"


@pytest.fixture
def mill(tmp_path: Path) -> MachineProfile:
    return mesa_profiles.load(tmp_path)


def _named(profile: MachineProfile, name: str) -> Path:
    return folder_of(replace(profile, machine_name=name).identity, Path("/data"))


@pytest.mark.parametrize("spelling", ["Meine Fräse", "meine  fräse ", "MEINE FRA\u0308SE"])
def test_the_same_name_is_the_same_machine(mill: MachineProfile, spelling: str) -> None:
    """Wer beim Abtippen ein Leerzeichen mehr macht, steht nicht mit leerer Werkzeugtabelle da."""
    assert _named(mill, spelling) == _named(mill, "Meine Fräse")
    # Auch von Hand ist er zu erkennen, und jedes Dateisystem kommt damit zurecht.
    assert _named(mill, spelling).name.startswith("meine-fraese-")


def test_another_name_is_another_machine(mill: MachineProfile) -> None:
    """# SAFETY: T1 der einen ist nicht T1 der anderen. Auch zwei Namen, die sich in einem Ordner
    gleich schreiben, sind zwei."""
    names = ("Fräse", "Fräse 2", "Fraese", "Frä/se", "../Fräse", "🛠", "…", "F" * 64, "F" * 63 + "G")
    folders = {_named(mill, name) for name in names}
    assert len(folders) == len(names)
    for folder in folders:
        assert folder.parent == Path("/data/machines")
        assert folder.name.isascii()
        assert len(folder.name) < 64


def test_the_simulator_never_shares_with_a_real_machine(
    mill: MachineProfile, repository_root: Path
) -> None:
    """# SAFETY: Wer den Simulator kopiert und daraus seine Fräse macht, lässt leicht den Namen
    stehen. Nullpunkte vom Ausprobieren lägen dann an der echten Maschine irgendwo."""
    simulator = load_profile(repository_root / "profiles" / "sim.toml")
    assert _named(mill, simulator.machine_name) != folder_of(simulator.identity, Path("/data"))


def test_a_placeholder_keeps_to_the_machine_it_stands_for(mill: MachineProfile) -> None:
    """Ist offen, welches Profil gilt, springt eines ohne Steuerung ein. „Werkzeuge“ zeigte sonst
    die vom Simulator."""
    real = MachineIdentity("Meine Fräse", is_simulated=False)
    placeholder = replace(mill, machine_name="Simulator", controller_type="sim", stands_for=real)
    assert placeholder.identity == real


# ---- Womit gemessen ist -------------------------------------------------------------------------


def _changed(profile: MachineProfile, axis: str, **changes: object) -> MachineProfile:
    axes = {**profile.axes, axis: replace(profile.axes[axis], **changes)}  # type: ignore[arg-type]
    return replace(profile, axes=axes)


@pytest.mark.parametrize(
    "change",
    [
        lambda axis: {"travel_max_mm": axis.travel_max_mm + 1.0},
        lambda axis: {"travel_min_mm": axis.travel_min_mm - 1.0},
        lambda axis: {"drive": replace(axis.drive, steps_per_mm=801.0)},
        lambda axis: {"drive": replace(axis.drive, reverse=not axis.drive.reverse)},
        lambda axis: {"homing": replace(axis.homing, backoff_mm=axis.homing.backoff_mm + 1.0)},
        lambda axis: {"homing": replace(axis.homing, direction="plus")},
    ],
)
def test_other_axes_measure_differently(
    mill: MachineProfile, change: Callable[..., dict[str, object]]
) -> None:
    """# SAFETY: Mit anderen Schritten je Millimeter oder einer anderen Referenz liegt dieselbe
    Stelle bei anderen Maschinenkoordinaten, und jeder Nullpunkt liegt daneben."""
    assert isinstance(mill.axes["x"].homing, SwitchHoming)
    changed = _changed(mill, "x", **change(mill.axes["x"]))
    assert measured_with(changed) != measured_with(mill)


def test_speed_and_acceleration_measure_the_same(mill: MachineProfile) -> None:
    """Beim Einrichten stellt man sie oft nach. Das verschiebt nichts."""
    faster = _changed(mill, "x", max_velocity_mm_min=1.0, max_accel_mm_s2=1.0)
    assert measured_with(faster) == measured_with(mill)
    assert measured_with(replace(mill, runtime_name="copy", spindle=None)) == measured_with(mill)  # type: ignore[arg-type]


# ---- Übernahme aus einer älteren Fassung --------------------------------------------------------


@pytest.fixture
def old(tmp_path: Path) -> Path:
    """So lagen sie bisher, ein Ordner je Profil."""
    folder = tmp_path / "runtime" / "mill"
    (folder / "run").mkdir(parents=True)
    (folder / ZERO_POINTS).write_text("5221\t12.000000\n", encoding="utf-8")
    (folder / KNOWN).write_bytes(Known(ZeroPoints()).as_text())
    (folder / TOOLS).write_text('{"revision": 3, "tools": []}\n', encoding="utf-8")
    return folder


def test_what_an_older_version_has_kept_comes_along(old: Path, tmp_path: Path) -> None:
    """Und bleibt auch, wo es war: Geht das Update schief, läuft die alte Fassung damit weiter."""
    folder = tmp_path / "machines" / "mill"
    assert take_over(folder, [old, tmp_path / "runtime"]) == old
    names = {ZERO_POINTS, KNOWN, TOOLS}
    assert {path.name for path in folder.iterdir()} == names
    for name in names:
        assert (folder / name).read_bytes() == (old / name).read_bytes()
    assert [path.name for path in folder.parent.iterdir()] == ["mill"]
    assert folder.stat().st_mode & 0o077 == 0


def test_what_the_machine_has_is_never_replaced(old: Path, tmp_path: Path) -> None:
    """# SAFETY: Beim zweiten Start wären sonst die Nullpunkte von damals wieder da."""
    folder = tmp_path / "machines" / "mill"
    folder.mkdir(parents=True)
    (folder / TOOLS).write_text("new", encoding="utf-8")
    assert take_over(folder, [old]) is None
    assert [path.name for path in folder.iterdir()] == [TOOLS]


def test_nobody_knows_whose_zero_points_lie_one_level_up(old: Path, tmp_path: Path) -> None:
    """Mit „--runtime-directory“ lag einmal alles in einem Ordner, gleich welches Profil galt.

    # SAFETY: Ohne die Notiz dazu fragt der erste Start nach jedem Nullpunkt."""
    runtime = old.parent
    for name in (ZERO_POINTS, KNOWN, TOOLS):
        (old / name).rename(runtime / name)
    folder = tmp_path / "machines" / "mill"
    assert take_over(folder, [old], shared=runtime) == runtime
    assert {path.name for path in folder.iterdir()} == {ZERO_POINTS, TOOLS}


def test_a_machine_without_anything_begins_empty(tmp_path: Path) -> None:
    folder = tmp_path / "machines" / "mill"
    assert take_over(folder, [tmp_path / "nowhere"], shared=tmp_path) is None
    assert not folder.exists()


def test_a_half_taken_over_folder_is_none(
    old: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Mit den Werkzeugen und ohne die Nullpunkte führe das erste Programm von 0 aus."""
    folder, copied = tmp_path / "machines" / "mill", list[str]()
    copy = machine_data.shutil.copyfile

    def runs_out_of_space(source: Path, target: Path) -> None:
        if len(copied) == 1:
            raise OSError(28, "No space left on device")
        copied.append(source.name)
        copy(source, target)

    monkeypatch.setattr(machine_data.shutil, "copyfile", runs_out_of_space)
    with pytest.raises(OSError, match="No space"):
        take_over(folder, [old])
    assert not folder.exists()
    monkeypatch.undo()
    assert take_over(folder, [old]) == old
    assert (folder / ZERO_POINTS).read_bytes() == (old / ZERO_POINTS).read_bytes()
