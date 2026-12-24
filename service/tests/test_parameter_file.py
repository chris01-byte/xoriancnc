"""Arbeitskopie der Nullpunkte im Speicher und ihre Sicherung auf der Platte."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.parameter_file import ParameterFile, ParametersLostError

NAME = "xoriancnc.var"


@pytest.fixture
def memory(tmp_path: Path) -> Path:
    """Steht für ``/dev/shm``."""
    directory = tmp_path / "shm"
    directory.mkdir()
    return directory


@pytest.fixture
def stored(tmp_path: Path) -> Path:
    """Die Datei auf der Platte, mit den Nullpunkten vom letzten Mal."""
    directory = tmp_path / "runtime"
    directory.mkdir()
    (directory / NAME).write_text(_parameters(p5221=1.0), encoding="utf-8")
    return directory / NAME


@pytest.fixture
def link(tmp_path: Path) -> Path:
    return tmp_path / "parameters"


def _linuxcnc_saves(link: Path, text: str) -> None:
    """LinuxCNC schreibt daneben und benennt dann um, alles über den Pfad aus der INI."""
    new = link / f"{NAME}.new"
    new.write_text(text, encoding="utf-8")
    new.replace(link / NAME)


def _soon(condition: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + 3.0
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.01)
    return condition()


def test_linuxcnc_works_in_memory_and_every_change_reaches_the_disk(
    memory: Path, stored: Path, link: Path
) -> None:
    file = ParameterFile(stored, memory)
    file.open(link)

    assert (link / NAME).read_text("utf-8") == _parameters(p5221=1.0)
    assert file.path.resolve().is_relative_to(memory)
    _linuxcnc_saves(link, _parameters(p5221=2.0))
    assert _soon(lambda: stored.read_text("utf-8") == _parameters(p5221=2.0))

    _linuxcnc_saves(link, _parameters(p5221=3.0))
    file.close()
    file.close()
    assert stored.read_text("utf-8") == _parameters(p5221=3.0)
    assert list(memory.iterdir()) == []


def test_the_last_coordinate_system_outlives_a_restart(
    memory: Path, stored: Path, link: Path
) -> None:
    """# SAFETY: Abends in G55 gefräst, am Morgen gilt G54. Ohne Warnung führe es woandershin."""
    file = ParameterFile(stored, memory)
    file.open(link)
    assert file.last_wcs is None
    file.remember_wcs("g55")
    assert file.last_wcs == "g55"
    assert _soon(stored.with_suffix(".wcs").exists)
    file.remember_wcs("g57")
    file.close()

    again = ParameterFile(stored, memory)
    again.open(link)
    assert again.last_wcs == "g57"
    again.close()

    stored.with_suffix(".wcs").write_text("g99\n", encoding="utf-8")
    broken = ParameterFile(stored, memory)
    broken.open(link)
    assert broken.last_wcs is None
    broken.close()


def test_after_a_crash_of_the_service_the_newer_zero_points_count(
    memory: Path, stored: Path, link: Path
) -> None:
    """Ein Nullpunkt, der mit dem Service verschwindet, fährt das nächste Teil daneben (B-29)."""
    file = ParameterFile(stored, memory)
    file.path.parent.mkdir()
    file.path.write_text(_parameters(p5221=7.0), encoding="utf-8")

    file.open(link)

    assert (link / NAME).read_text("utf-8") == _parameters(p5221=7.0)
    assert stored.read_text("utf-8") == _parameters(p5221=7.0)
    file.close()


def test_a_disk_that_is_full_loses_nothing(
    memory: Path, stored: Path, link: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = ParameterFile(stored, memory)
    file.open(link)
    with monkeypatch.context() as patch:

        def full(_descriptor: int) -> None:
            raise OSError(28, "No space left on device")

        patch.setattr("core.parameter_file.os.fsync", full)
        _linuxcnc_saves(link, _parameters(p5221=4.0))
        file.close()
        assert stored.read_text("utf-8") == _parameters(p5221=1.0)

    again = ParameterFile(stored, memory)
    again.open(link)
    assert stored.read_text("utf-8") == _parameters(p5221=4.0)
    again.close()


@pytest.mark.parametrize("why", ["no memory", "somebody else was faster"])
def test_without_a_place_in_memory_the_disk_has_to_do(
    memory: Path, stored: Path, link: Path, caplog: pytest.LogCaptureFixture, why: str
) -> None:
    """In ``/dev/shm`` darf jeder Benutzer schreiben. Ein untergeschobener Ordner zählt nicht."""
    if why == "no memory":
        memory.rmdir()
    file = ParameterFile(stored, memory)
    if why == "somebody else was faster":
        file.path.parent.symlink_to(memory)

    file.open(link)

    assert file.path == stored
    assert (link / NAME).samefile(stored)
    assert "bleiben auf der Platte" in caplog.text
    file.close()
    assert stored.read_text("utf-8") == _parameters(p5221=1.0)


def test_the_first_start_ever_has_no_file_yet(memory: Path, tmp_path: Path, link: Path) -> None:
    stored = tmp_path / "new" / NAME
    file = ParameterFile(stored, memory)
    file.open(link)
    assert not (link / NAME).exists()

    _linuxcnc_saves(link, _parameters(p5221=5.0))
    file.close()

    assert stored.read_text("utf-8") == _parameters(p5221=5.0)


def test_two_machines_do_not_share_their_zero_points(memory: Path, tmp_path: Path) -> None:
    first, second = (ParameterFile(tmp_path / name / NAME, memory) for name in ("a", "b"))

    assert first.path != second.path


# ---- Wann hat sich welcher Nullpunkt geändert? ---------------------------------------------------


def _parameters(**changes: float) -> str:
    """Eine Parameterdatei, wie LinuxCNC sie schreibt, mit einzelnen anderen Werten."""
    values = {str(number): 0.0 for number in (*range(5161, 5170), *range(5210, 5400))}
    values |= {name.removeprefix("p"): value for name, value in changes.items()}
    return "".join(f"{number}\t{value:.6f}\n" for number, value in values.items())


def test_the_time_of_a_new_zero_point_is_known(memory: Path, stored: Path, link: Path) -> None:
    """Der Startdialog zeigt sie. G54 beginnt bei 5221, G55 bei 5241."""
    stored.write_text(_parameters(), encoding="utf-8")
    file = ParameterFile(stored, memory)
    file.open(link)
    assert file.origin_changed_at("g54") is None
    before, version = datetime.now(UTC), file.version

    _linuxcnc_saves(link, _parameters(p5243=-12.5))
    file.read()  # So wartet eine Startprüfung nicht auf den nächsten Blick in die Datei.

    changed = file.origin_changed_at("g55")
    assert changed is not None and before <= changed <= datetime.now(UTC)
    assert file.origin_changed_at("g54") is None
    assert file.version == version + 1
    file.close()


def test_g92_moves_every_zero_point(memory: Path, stored: Path, link: Path) -> None:
    stored.write_text(_parameters(), encoding="utf-8")
    file = ParameterFile(stored, memory)
    file.open(link)

    _linuxcnc_saves(link, _parameters(p5210=1.0, p5211=5.0))
    file.read()

    assert file.origin_changed_at("g54") is not None
    assert file.origin_changed_at("g59.3") is not None
    file.close()


def test_a_file_that_is_only_written_again_changes_nothing(
    memory: Path, stored: Path, link: Path
) -> None:
    """LinuxCNC schreibt sie bei jedem Wechsel der Betriebsart, auch ohne Änderung."""
    stored.write_text(_parameters(p5221=1.0), encoding="utf-8")
    file = ParameterFile(stored, memory)
    file.open(link)
    version = file.version

    # 5220 ist das aktive System. Das steht schon im Status.
    _linuxcnc_saves(link, _parameters(p5221=1.0, p5220=2.0))
    file.read()

    assert file.version == version
    # 5161 ist die Lage von G28. Eine Bahn kann das verschieben, einen Nullpunkt nicht.
    _linuxcnc_saves(link, _parameters(p5221=1.0, p5220=2.0, p5161=9.0))
    file.read()

    assert file.version == version + 1
    assert file.origin_changed_at("g54") is None
    file.close()


def test_changes_are_noticed_even_when_nobody_asks(memory: Path, stored: Path, link: Path) -> None:
    """Danach lädt die Oberfläche die Vorschau neu."""
    stored.write_text(_parameters(), encoding="utf-8")
    file = ParameterFile(stored, memory)
    file.open(link)
    version = file.version

    _linuxcnc_saves(link, _parameters(p5383=3.0))

    assert _soon(lambda: file.version == version + 1)
    assert file.origin_changed_at("g59.3") is not None
    file.close()


@pytest.mark.parametrize("what_fitted", ["", "5161\t0.000000\n5221\t9.0"])
def test_a_file_that_did_not_fit_into_memory_is_never_believed(
    memory: Path, stored: Path, link: Path, what_fitted: str
) -> None:
    """# SAFETY: LinuxCNC bemerkt das nicht. Geprüft wurde mit Nullpunkt 0, gefahren mit dem
    wirklichen (B-85)."""
    file = ParameterFile(stored, memory)
    file.open(link)
    version = file.version

    _linuxcnc_saves(link, what_fitted)

    with pytest.raises(ParametersLostError, match="Arbeitsspeicher"):
        file.read()
    file.close()
    assert stored.read_text("utf-8") == _parameters(p5221=1.0)
    assert file.version == version

    # Auch nach einem Absturz zählt dann, was auf der Platte steht.
    again = ParameterFile(stored, memory)
    again.open(link)
    assert again.read() == _parameters(p5221=1.0).encode()
    again.close()


def test_the_content_is_readable_before_and_after_linuxcnc_runs(
    memory: Path, tmp_path: Path, link: Path
) -> None:
    """Auch ohne laufende Steuerung soll der Editor die Syntax prüfen können."""
    stored = tmp_path / "new" / NAME
    file = ParameterFile(stored, memory)
    assert file.read() == b""

    file.open(link)
    _linuxcnc_saves(link, _parameters(p5221=1.0))
    assert b"5221\t1.000000" in file.read()
    file.close()

    assert b"5221\t1.000000" in file.read()
