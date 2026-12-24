"""Arbeitskopie der Nullpunkte im Speicher und ihre Sicherung auf der Platte."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import pytest

from core.parameter_file import ParameterFile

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
    (directory / NAME).write_text("5221\t1.0\n", encoding="utf-8")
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

    assert (link / NAME).read_text("utf-8") == "5221\t1.0\n"
    assert file.path.resolve().is_relative_to(memory)
    _linuxcnc_saves(link, "5221\t2.0\n")
    assert _soon(lambda: stored.read_text("utf-8") == "5221\t2.0\n")

    _linuxcnc_saves(link, "5221\t3.0\n")
    file.close()
    file.close()
    assert stored.read_text("utf-8") == "5221\t3.0\n"
    assert list(memory.iterdir()) == []


def test_after_a_crash_of_the_service_the_newer_zero_points_count(
    memory: Path, stored: Path, link: Path
) -> None:
    """Ein Nullpunkt, der mit dem Service verschwindet, fährt das nächste Teil daneben (B-29)."""
    file = ParameterFile(stored, memory)
    file.path.parent.mkdir()
    file.path.write_text("5221\t7.0\n", encoding="utf-8")

    file.open(link)

    assert (link / NAME).read_text("utf-8") == "5221\t7.0\n"
    assert stored.read_text("utf-8") == "5221\t7.0\n"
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
        _linuxcnc_saves(link, "5221\t4.0\n")
        file.close()
        assert stored.read_text("utf-8") == "5221\t1.0\n"

    again = ParameterFile(stored, memory)
    again.open(link)
    assert stored.read_text("utf-8") == "5221\t4.0\n"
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
    assert stored.read_text("utf-8") == "5221\t1.0\n"


def test_the_first_start_ever_has_no_file_yet(memory: Path, tmp_path: Path, link: Path) -> None:
    stored = tmp_path / "new" / NAME
    file = ParameterFile(stored, memory)
    file.open(link)
    assert not (link / NAME).exists()

    _linuxcnc_saves(link, "5221\t5.0\n")
    file.close()

    assert stored.read_text("utf-8") == "5221\t5.0\n"


def test_two_machines_do_not_share_their_zero_points(memory: Path, tmp_path: Path) -> None:
    first, second = (ParameterFile(tmp_path / name / NAME, memory) for name in ("a", "b"))

    assert first.path != second.path
