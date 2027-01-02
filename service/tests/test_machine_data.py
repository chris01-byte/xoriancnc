"""Wo liegt, was jemand an einer Maschine eingerichtet hat (ADR-0030)."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from config.profile import (
    InputSignal,
    MachineIdentity,
    MachineProfile,
    ManualHoming,
    PulseTimes,
    SwitchHoming,
    load_profile,
)
from core import machine_data
from core.commissioning.proof import Proof
from core.machine_data import (
    MachineFacts,
    TakenOver,
    facts_about,
    folder_of,
    give_another_name,
    is_another_machine,
    measured_with,
    older_data_for,
    take_over,
    will_measure_otherwise,
)
from core.machine_notes import Notes
from core.parameter_file import folder_in_memory
from core.zero_points import Known, ZeroPoints
from tests import mesa_profiles

ZERO_POINTS, KNOWN, TOOLS = "xoriancnc.var", "xoriancnc.known", "xoriancnc.tools.json"
NOTES = "xoriancnc.notes"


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


def test_a_machine_keeps_her_data_under_a_new_name(tmp_path: Path) -> None:
    """Sonst wären nach einer Berichtigung des Namens alle Nachweise noch einmal zu erbringen."""
    old, new, newest = (MachineIdentity(name, False) for name in ("Alt", "Neu", "Ganz neu"))
    folder = folder_of(old, tmp_path)
    folder.mkdir(parents=True)
    notes = Notes(
        proofs={"estop": Proof("2027-01-01T08:00:00.000Z", "AB", "gesehen", {"input": 0})}
    )
    (folder / NOTES).write_bytes(notes.as_text())
    assert facts_about(new, folder_of(new, tmp_path)).is_new

    give_another_name(old, new, tmp_path)
    give_another_name(new, newest, tmp_path)

    # SAFETY: Ein Ordner und keine Kopie. Auch wer zum alten Profil zurückkehrt, findet, was gilt.
    assert {folder_of(one, tmp_path) for one in (old, new, newest)} == {folder}
    facts = facts_about(newest, folder_of(newest, tmp_path))
    assert (facts.name, facts.proofs, facts.is_new) == ("Ganz neu", 1, False)
    # Den Simulator desselben Namens betrifft es nicht.
    assert folder_of(MachineIdentity("Neu", True), tmp_path) != folder


def test_a_former_name_is_told(tmp_path: Path) -> None:
    """# SAFETY: „Fräse“ hieß auf einmal „Fräse alt“, und die neue bekam den Namen „Fräse“. Ohne ein
    Wort waren alle ihre Schalter schon nachgewiesen (B-432)."""
    old, new = MachineIdentity("Fräse", False), MachineIdentity("Fräse alt", False)
    folder = folder_of(old, tmp_path)
    folder.mkdir(parents=True)
    notes = Notes(proofs={"estop": Proof("2027-01-01T08:00:00.000Z", "AB", "gesehen")})
    (folder / NOTES).write_bytes(notes.as_text())
    give_another_name(old, new, tmp_path)
    before, now = (facts_about(one, folder_of(one, tmp_path)) for one in (old, new))

    warning = is_another_machine(before, now)
    assert warning is not None and warning.code == "former_name"
    assert "früherer Name der Maschine „Fräse alt“" in warning.message
    assert not warning.asks_for_identity
    assert is_another_machine(now, now) is None
    # Zwei Maschinen mit eigenen Daten betrifft es nicht.
    other = replace(before, folder=tmp_path / "other")
    assert is_another_machine(other, now) is None


def test_what_lay_under_the_new_name_is_set_aside(tmp_path: Path) -> None:
    """Etwa von einem Versuch, der nie startete. Ein leerer Ordner stünde sonst im Weg."""
    old, new = MachineIdentity("Alt", False), MachineIdentity("Neu", False)
    in_the_way = folder_of(new, tmp_path)
    in_the_way.mkdir(parents=True)
    (in_the_way / "left").touch()

    give_another_name(old, new, tmp_path)

    assert folder_of(new, tmp_path) == folder_of(old, tmp_path)
    assert (in_the_way.parent / f"{in_the_way.name}.before-1" / "left").exists()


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
        lambda axis: {"travel_min_mm": axis.travel_min_mm - 1.0},
        lambda axis: {"drive": replace(axis.drive, steps_per_mm=801.0)},
        lambda axis: {"drive": replace(axis.drive, reverse=not axis.drive.reverse)},
        lambda axis: {"homing": replace(axis.homing, backoff_mm=axis.homing.backoff_mm + 1.0)},
        lambda axis: {"homing": replace(axis.homing, direction="plus")},
        lambda axis: {"homing": ManualHoming(axis.travel_min_mm)},
        lambda axis: {"switches": {"home": InputSignal(31, "normally_open")}},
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


@pytest.mark.parametrize(
    "change",
    [
        lambda axis: {"max_velocity_mm_min": 1.0, "max_accel_mm_s2": 1.0},
        lambda axis: {"travel_max_mm": axis.travel_max_mm + 1.0},
        lambda axis: {"homing": replace(axis.homing, sequence=5, velocity_mm_min=9.0)},
        lambda axis: {"drive": replace(axis.drive, channel=3, times=PulseTimes(9, 9, 9, 9))},
    ],
)
def test_what_moves_no_place_asks_for_nothing(
    mill: MachineProfile, change: Callable[..., dict[str, object]]
) -> None:
    """Beim Einrichten stellt man es oft nach. X zählt von seinem Referenzschalter auf der
    Minusseite, also verschiebt auch das andere Ende nichts."""
    assert measured_with(_changed(mill, "x", **change(mill.axes["x"]))) == measured_with(mill)
    copy = replace(mill, runtime_name="copy", spindle=None)  # type: ignore[arg-type]
    assert measured_with(copy) == measured_with(mill)


def test_an_axis_referenced_by_hand_counts_from_her_mark(mill: MachineProfile) -> None:
    by_hand = _changed(mill, "x", homing=ManualHoming(12.0))
    for change in ({"travel_max_mm": 999.0}, {"travel_min_mm": -999.0}):
        assert measured_with(_changed(by_hand, "x", **change)) == measured_with(by_hand)
    other = _changed(mill, "x", homing=ManualHoming(12.5))
    assert measured_with(other) != measured_with(by_hand)


def test_who_changes_the_axes_hears_of_it_before(mill: MachineProfile, tmp_path: Path) -> None:
    """# SAFETY: Nach dem Aktivieren sind die Bezugshöhe und das Zurücknehmen schon weg."""
    changed = _changed(mill, "z", drive=replace(mill.axes["z"].drive, steps_per_mm=801.0))  # type: ignore[type-var]

    def facts(notes: Notes | None, zero_points: str = "5221\t12.000000\n") -> MachineFacts:
        (tmp_path / ZERO_POINTS).write_text(zero_points, encoding="utf-8")
        (tmp_path / NOTES).unlink(missing_ok=True)
        if notes is not None:
            (tmp_path / NOTES).write_bytes(notes.as_text())
        return facts_about(mill.identity, tmp_path)

    before = facts(Notes(measured_with=measured_with(mill)))
    assert will_measure_otherwise(mill, before) is None
    warning = will_measure_otherwise(changed, before)
    assert warning is not None and (warning.code, warning.path) == ("axes_changed", "axes")
    assert "die Bezugshöhe ist neu zu merken" in warning.message
    # Wer noch einmal etwas ändert, bestätigt noch einmal.
    again = _changed(mill, "z", drive=replace(mill.axes["z"].drive, steps_per_mm=802.0))  # type: ignore[type-var]
    other = will_measure_otherwise(again, before)
    assert other is not None and other.id != warning.id
    # Wo noch nichts liegt oder niemand weiß, womit gemessen ist, sagt es niemandem etwas.
    assert will_measure_otherwise(changed, facts(None)) is None
    assert will_measure_otherwise(changed, facts(Notes(measured_with="x"), "5221\t0.0\n")) is None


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


def _taken(folder: Path, name: str = ZERO_POINTS) -> bytes:
    return (folder / name).read_bytes()


def _takes(folder: Path, old: Path, *others: Path, **options: Path) -> Path | None:
    """Nenne den Ordner, aus dem etwas kam."""
    taken = take_over(folder, old, *others, **options)
    return None if taken is None else taken.source


def _works_on(old: Path, text: str = "5221\t222.000000\n", *, minutes: int = 1) -> None:
    """Die alte Fassung setzt einen Nullpunkt, laut Uhr so viel später."""
    (old / ZERO_POINTS).write_text(text, encoding="utf-8")
    later = time.time_ns() + minutes * 60 * 10**9
    os.utime(old / ZERO_POINTS, ns=(later, later))


def test_what_an_older_version_has_kept_comes_along(old: Path, tmp_path: Path) -> None:
    """Und bleibt auch, wo es war: Geht das Update schief, läuft die alte Fassung damit weiter."""
    folder = tmp_path / "machines" / "mill"
    assert older_data_for(folder, old, tmp_path / "runtime") == old
    before = {path.name: path.read_bytes() for path in old.iterdir() if path.is_file()}
    assert before.keys() == {ZERO_POINTS, KNOWN, TOOLS}
    assert _takes(folder, old, tmp_path / "runtime") == old
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before
    assert {name: (old / name).read_bytes() for name in before} == before
    assert [path.name for path in folder.parent.iterdir()] == ["mill"]
    assert folder.stat().st_mode & 0o077 == 0


def test_nothing_is_taken_over_twice(old: Path, tmp_path: Path) -> None:
    """# SAFETY: Beim zweiten Start wären sonst die Nullpunkte von damals wieder da, und wer seiner
    Maschine einen anderen Namen gibt, bekäme die vom Tag des Updates (B-298)."""
    folder = tmp_path / "machines" / "mill"
    assert _takes(folder, old) == old
    (folder / ZERO_POINTS).write_text("5221\t33.000000\n", encoding="utf-8")
    assert older_data_for(folder, old) is _takes(folder, old) is None
    assert _taken(folder) == b"5221\t33.000000\n"
    for renamed in (tmp_path / "machines" / "other", tmp_path / "machines" / "third"):
        assert _takes(renamed, old) is None
        assert not renamed.exists()


def test_what_the_older_version_does_after_the_update_counts_again(
    old: Path, tmp_path: Path
) -> None:
    """# SAFETY: Geht ein Update schief, arbeitet sie weiter. Nach dem nächsten galten still die
    Nullpunkte vom ersten (B-298)."""
    folder = tmp_path / "machines" / "mill"
    assert _takes(folder, old) == old
    (folder / "xoriancnc.notes").write_text("{}", encoding="utf-8")
    _works_on(old)
    assert older_data_for(folder, old) == old
    assert _takes(folder, old) == old
    assert _taken(folder) == b"5221\t222.000000\n"
    # Zu dem, was sie nicht kannte, passt das nicht mehr. Weg ist nichts, und wo jeder Nullpunkt
    # liegt, muss jemand bestätigen (B-309).
    assert Notes.from_text((folder / "xoriancnc.notes").read_bytes()) == Notes(is_from_older=True)
    before = folder.with_name("mill.before-1")
    assert _taken(before) == b"5221\t12.000000\n" and (before / "xoriancnc.notes").exists()
    assert _takes(folder, old) is None
    _works_on(old, "5221\t444.000000\n")
    assert _takes(folder, old) == old
    assert _taken(folder.with_name("mill.before-2")) == b"5221\t222.000000\n"


def test_the_clock_does_not_decide_who_worked_last(old: Path, tmp_path: Path) -> None:
    """# SAFETY: Ohne Netz geht die Uhr vieler Rechner nach dem Einschalten falsch. Was die alte
    Fassung danach getan hatte, sah älter aus und verfiel ohne ein Wort (B-309)."""
    folder = tmp_path / "machines" / "mill"
    assert _takes(folder, old) == old
    _works_on(old, minutes=-60)
    taken = take_over(folder, old)
    assert taken == TakenOver(old, folder.with_name("mill.before-1"))
    assert _taken(folder) == b"5221\t222.000000\n"
    # Ohne eine Notiz im alten Ordner bleibt nur die Uhr.
    (old / "xoriancnc.taken-over.json").unlink()
    _works_on(old, "5221\t333.000000\n", minutes=-60)
    assert take_over(folder, old) is None


def test_an_older_profile_of_the_same_machine_replaces_nothing(old: Path, tmp_path: Path) -> None:
    """# SAFETY: Das zweite Profil derselben Maschine hatte bis dahin seine eigenen Daten."""
    folder, copy = tmp_path / "machines" / "mill", old.with_name("mill-copy")
    copy.mkdir()
    (copy / ZERO_POINTS).write_text("5221\t7.000000\n", encoding="utf-8")
    assert _takes(folder, old) == old
    assert older_data_for(folder, copy) is _takes(folder, copy) is None
    # Dabei bleibt es, auch für eine andere Maschine.
    assert _takes(tmp_path / "machines" / "other", copy) is None
    # Arbeitet die alte Fassung danach damit, zählt es.
    _works_on(copy)
    assert _takes(folder, copy) == copy


def test_what_was_not_saved_any_more_comes_along(old: Path, tmp_path: Path) -> None:
    """# SAFETY: Wurde die alte Fassung hart beendet, steht ihr letzter Nullpunkt nur im Speicher.
    Und was von der jetzigen dort noch liegt, gälte sonst statt dem, was sie übernimmt."""
    folder, memory = tmp_path / "machines" / "mill", tmp_path / "shm"

    def left_in_memory(data: Path, text: str) -> Path:
        directory = folder_in_memory(data / ZERO_POINTS, memory)
        directory.mkdir(parents=True)
        (directory / f"{ZERO_POINTS}.valid").write_text(text, encoding="utf-8")
        return directory

    whole = "5221\t55.000000\n5390\t0.000000\n"
    copy = left_in_memory(old, whole)
    assert _takes(folder, old, memory=memory) == old
    assert _taken(folder).decode() == whole
    # Eine halbe zählt nicht.
    (copy / f"{ZERO_POINTS}.valid").write_text("5221\t9.000000\n", encoding="utf-8")
    ours = left_in_memory(folder, whole)
    _works_on(old)
    assert _takes(folder, old, memory=memory) == old
    assert _taken(folder) == b"5221\t222.000000\n"
    assert not ours.exists()


def test_nobody_knows_whose_zero_points_lie_one_level_up(old: Path, tmp_path: Path) -> None:
    """Mit „--runtime-directory“ lag einmal alles in einem Ordner, gleich welches Profil galt.

    # SAFETY: Ohne die Notiz dazu fragt der erste Start nach jedem Nullpunkt. Und mehr als einer
    Maschine gehören sie nicht."""
    runtime = old.parent
    for name in (ZERO_POINTS, KNOWN, TOOLS):
        (old / name).rename(runtime / name)
    folder = tmp_path / "machines" / "mill"
    assert _takes(folder, old, shared=runtime) == runtime
    assert {path.name for path in folder.iterdir()} == {ZERO_POINTS, TOOLS}
    assert _takes(tmp_path / "machines" / "router", old, shared=runtime) is None


def test_a_machine_without_anything_begins_empty(tmp_path: Path) -> None:
    folder = tmp_path / "machines" / "mill"
    assert _takes(folder, tmp_path / "nowhere", shared=tmp_path) is None
    assert list(tmp_path.iterdir()) == []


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
        take_over(folder, old)
    assert not folder.exists()
    monkeypatch.undo()
    assert _takes(folder, old) == old
    assert _taken(folder) == (old / ZERO_POINTS).read_bytes()


def test_what_cannot_be_read_is_not_skipped(old: Path, tmp_path: Path) -> None:
    """# SAFETY: Sonst begänne die Maschine still ohne Nullpunkte. Prüfen lässt sich ein Profil
    trotzdem."""
    folder = tmp_path / "machines" / "mill"
    (old / ZERO_POINTS).unlink()
    (old / ZERO_POINTS).mkdir()
    assert older_data_for(folder, old) == old
    with pytest.raises(OSError):
        take_over(folder, old)
    assert not folder.exists()
    assert older_data_for(folder, old) == old, "und beim nächsten Start noch einmal"
