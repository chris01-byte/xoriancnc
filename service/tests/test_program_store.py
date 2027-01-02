"""Tests der sicheren, service-eigenen Programmablage."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from core.program_store import (
    InvalidProgramContentError,
    InvalidProgramNameError,
    ProgramNotFoundError,
    ProgramStore,
    UnsafeProgramError,
)
from tests.overwriting import delete_program


def test_put_list_read_path_and_delete_program_atomically(tmp_path: Path) -> None:
    """Ein Programm ist nach einem Upload vollständig sichtbar und wieder löschbar."""
    store = ProgramStore(tmp_path / "programs")

    descriptor = store.put("nut.ngc", "G21\nG0 X0\nM2\n")

    assert descriptor.name == "nut.ngc"
    assert descriptor.size_bytes == len(b"G21\nG0 X0\nM2\n")
    assert datetime.fromisoformat(descriptor.modified_at.replace("Z", "+00:00"))
    assert descriptor.as_document()["name"] == "nut.ngc"
    assert store.list() == [descriptor]
    assert store.read("nut.ngc") == "G21\nG0 X0\nM2\n"
    assert store.path_for("nut.ngc") == tmp_path / "programs" / "nut.ngc"
    assert not list((tmp_path / "programs").glob(".*.tmp"))

    delete_program(store, "nut.ngc")

    assert store.list() == []
    with pytest.raises(ProgramNotFoundError):
        store.read("nut.ngc")


def test_list_ignores_private_temporary_files_and_nonregular_entries(tmp_path: Path) -> None:
    """Nur reguläre, vertraglich benannte Dateien erscheinen in der Programmliste."""
    root = tmp_path / "programs"
    store = ProgramStore(root)
    store.put("zeta.ngc", "M2\n")
    store.put("alpha.ngc", "M2\n")
    (root / ".pending.tmp").write_text("M2\n", encoding="utf-8")
    (root / "directory.ngc").mkdir()

    assert [descriptor.name for descriptor in store.list()] == ["alpha.ngc", "zeta.ngc"]


@pytest.mark.parametrize(
    "name",
    ["../escape.ngc", "nested/part.ngc", "/absolute.ngc", ".hidden.ngc", "", "ä.nc", "a" * 129],
)
def test_rejects_names_that_could_escape_or_break_the_contract(tmp_path: Path, name: str) -> None:
    """Dateinamen müssen exakt die Programmschema-Regel erfüllen."""
    store = ProgramStore(tmp_path / "programs")

    with pytest.raises(InvalidProgramNameError) as error:
        store.put(name, "M2\n")

    assert error.value.reason == "invalid_params"
    assert not (tmp_path / "escape.ngc").exists()


def test_rejects_symlink_targets_instead_of_following_them(tmp_path: Path) -> None:
    """Ein vorhandener Link darf weder gelesen noch durch einen Upload ersetzt werden."""
    root = tmp_path / "programs"
    root.mkdir()
    outside = tmp_path / "outside.ngc"
    outside.write_text("outside", encoding="utf-8")
    link = root / "linked.ngc"
    link.symlink_to(outside)
    store = ProgramStore(root)

    with pytest.raises(InvalidProgramNameError):
        store.path_for("linked.ngc")
    with pytest.raises(InvalidProgramNameError):
        store.read("linked.ngc")
    with pytest.raises(InvalidProgramNameError):
        store.put("linked.ngc", "M2\n")

    assert outside.read_text(encoding="utf-8") == "outside"


def test_rejects_invalid_utf8_null_bytes_and_oversized_uploads(tmp_path: Path) -> None:
    """Die Ablage akzeptiert nur begrenzten, strikt UTF-8-kodierten G-Code."""
    store = ProgramStore(tmp_path / "programs", max_size_bytes=4)

    with pytest.raises(InvalidProgramContentError):
        store.put("invalid.ngc", b"\xff")
    with pytest.raises(InvalidProgramContentError):
        store.put("null.ngc", "M2\x00")
    with pytest.raises(InvalidProgramContentError):
        store.put("large.ngc", "12345")


def test_rejects_missing_delete_as_not_found(tmp_path: Path) -> None:
    """DELETE kann die HTTP-Schicht eindeutig auf 404 abbilden."""
    store = ProgramStore(tmp_path / "programs")

    with pytest.raises(ProgramNotFoundError) as error:
        store.delete("unknown.ngc")

    assert error.value.reason == "not_found"


@pytest.mark.parametrize(
    "line",
    ["(LOGOPEN,/tmp/x)", "( log append , x)", ";py,import os", "o<$(reboot)> call"],
)
def test_dangerous_code_is_never_stored(tmp_path: Path, line: str) -> None:
    """# SAFETY: Was nie im Ordner liegt, findet auch keinen Weg um die späteren Prüfungen (B-37).

    Ein vorhandenes Programm gleichen Namens bleibt, wie es war."""
    store = ProgramStore(tmp_path / "programs")
    store.put("part.ngc", "M2\n")

    with pytest.raises(UnsafeProgramError, match="Gespeichert ist nichts") as refused:
        store.put("part.ngc", f"G21\nG0 X1\n{line}\nM2\n")

    assert (refused.value.reason, refused.value.line) == ("program_invalid", 3)
    assert store.read("part.ngc") == "M2\n"
    assert [path.name for path in store.root.iterdir()] == ["part.ngc"]
