"""USB-Sticks am Rechner der Maschine (ADR-0033)."""

from __future__ import annotations

import io
import os
from pathlib import Path

import pytest

from api.schemas import ApiSchemaValidator
from core import sticks as module
from core.sticks import StickError, Sticks


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """Steht für ``/run/xoriancnc-usb`` mit einem eingehängten Stick."""
    stick = tmp_path / "sda1"
    (stick / "teile" / "tief").mkdir(parents=True)
    (tmp_path / "sda1.label").write_text("WERKSTATT\n", encoding="utf-8")
    (stick / "platte.ngc").write_text("M2\n", encoding="utf-8")
    (stick / "teile" / "tief" / "Flansch Ø 20.NC").write_text("M30\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def sticks(folder: Path) -> Sticks:
    return Sticks(folder, is_mounted=lambda path: path.is_dir() and path.name != "sdz9")


def _paths(sticks: Sticks) -> list[str]:
    (stick,) = sticks.documents()
    files = stick["files"]
    assert isinstance(files, list)
    return [str(file["path"]) for file in files]


def test_the_list_shows_programs_and_backups_the_newest_first(sticks: Sticks, folder: Path) -> None:
    stick = folder / "sda1"
    backup = stick / "Fraese-2027-01-02.xoriancnc.tar.gz"
    backup.touch()
    for waste in ("foto.jpg", ".versteckt.ngc", "daten.tar.gz"):
        (stick / waste).touch()
    for own in ("System Volume Information", "$RECYCLE.BIN", ".Trash-1000"):
        (stick / own).mkdir()
        (stick / own / "alt.ngc").touch()
    for number, path in enumerate((stick / "platte.ngc", backup)):
        os.utime(path, (4e9 + number, 4e9 + number))

    ApiSchemaValidator().validate_stick_list({"v": 1, "sticks": sticks.documents()})
    (document,) = sticks.documents()
    assert (document["id"], document["label"], document["is_complete"]) == (
        *("sda1", "WERKSTATT"),
        True,
    )
    assert _paths(sticks) == [backup.name, "platte.ngc", "teile/tief/Flansch Ø 20.NC"]


def test_only_what_is_plugged_in_counts(sticks: Sticks, folder: Path, tmp_path: Path) -> None:
    """Der Ordner bleibt stehen, wenn das System beim Herausziehen nicht fertig wurde."""
    (folder / "sdz9").mkdir()
    (folder / "sdz9" / "x.ngc").touch()

    assert [stick["id"] for stick in sticks.documents()] == ["sda1"]
    assert Sticks(tmp_path / "missing").documents() == []
    with pytest.raises(StickError, match="steckt nicht mehr"):
        sticks.find("sdz9", "x.ngc")


def test_a_stick_without_a_name_gets_the_one_of_its_place(sticks: Sticks, folder: Path) -> None:
    (folder / "sda1.label").write_text("  \n", encoding="utf-8")
    assert sticks.documents()[0]["label"] == "sda1"
    (folder / "sda1.label").unlink()
    assert sticks.documents()[0]["label"] == "sda1"


def test_a_stick_with_too_much_is_cut_and_says_so(
    sticks: Sticks, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "_MOST_FILES", 1)
    (stick,) = sticks.documents()
    assert (len(stick["files"]), stick["is_complete"]) == (1, False)  # type: ignore[arg-type]
    monkeypatch.undo()
    monkeypatch.setattr(module, "_MOST_ENTRIES", 1)
    assert sticks.documents()[0]["is_complete"] is False


@pytest.mark.parametrize(
    "path",
    ["../geheim.ngc", "/etc/passwd", "teile/../../geheim.ngc", "foto.jpg", "link.ngc", "teile", ""],
)
def test_nothing_leads_away_from_the_stick(sticks: Sticks, folder: Path, path: str) -> None:
    """# SAFETY: Der Name kommt aus einem Browser, und ein Stick kann auch Verweise enthalten."""
    (folder / "geheim.ngc").touch()
    (folder / "sda1" / "foto.jpg").touch()
    (folder / "sda1" / "link.ngc").symlink_to(folder / "geheim.ngc")

    with pytest.raises(StickError) as raised:
        sticks.find("sda1", path)
    assert raised.value.reason == "not_found"


def test_a_file_from_the_list_is_found(sticks: Sticks, folder: Path) -> None:
    assert sticks.find("sda1", "teile/tief/Flansch Ø 20.NC").read_text("utf-8") == "M30\n"
    with pytest.raises(StickError):
        sticks.find("../sda1", "platte.ngc")


def test_a_written_file_is_read_again(sticks: Sticks, folder: Path) -> None:
    written = sticks.write("sda1", "log.jsonl", io.BytesIO(b"{}\n"))

    ApiSchemaValidator().validate_stick_written({"v": 1, "file": written.as_document()})
    assert (folder / "sda1" / "log.jsonl").read_bytes() == b"{}\n"
    # Derselbe Inhalt noch einmal ist kein Konflikt, ein anderer schon.
    sticks.write("sda1", "log.jsonl", io.BytesIO(b"{}\n"))
    with pytest.raises(StickError) as raised:
        sticks.write("sda1", "log.jsonl", io.BytesIO(b"other"))
    assert raised.value.reason == "text_outdated"
    assert (folder / "sda1" / "log.jsonl").read_bytes() == b"{}\n"
    assert not list((folder / "sda1").glob(".*teil"))


def test_a_stick_that_lies_is_found_out(
    sticks: Sticks, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gefälschte Sticks nehmen mehr an, als sie behalten. Auffallen würde es erst, wenn jemand die
    Sicherung braucht."""
    monkeypatch.setattr(module, "_digest_of", lambda _path: "something else")

    with pytest.raises(StickError, match="etwas anderes"):
        sticks.write("sda1", "backup.xoriancnc.tar.gz", io.BytesIO(b"content"))
    assert not list((folder / "sda1").glob("*backup*"))
    assert not list((folder / "sda1").glob(".*"))


@pytest.mark.parametrize("name", ["../x", "a/b", "", ".x", "ü.ngc", "x" * 200])
def test_a_name_to_write_is_a_plain_one(sticks: Sticks, name: str) -> None:
    with pytest.raises(StickError) as raised:
        sticks.write("sda1", name, io.BytesIO(b""))
    assert raised.value.reason == "invalid_params"


def test_a_full_stick_says_so(
    sticks: Sticks, monkeypatch: pytest.MonkeyPatch, folder: Path
) -> None:
    def full(_descriptor: int) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(module.os, "fsync", full)
    with pytest.raises(StickError, match="Der Stick ist voll"):
        sticks.write("sda1", "log.jsonl", io.BytesIO(b"{}\n"))
    assert not list((folder / "sda1").glob("*log*"))
