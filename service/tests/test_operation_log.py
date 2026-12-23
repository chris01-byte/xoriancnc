"""Protokoll in Monatsdatei und Journal (B-50)."""

from __future__ import annotations

import json
import logging
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest
from jsonschema.exceptions import ValidationError

from api.schemas import ApiSchemaValidator, SchemaValidationError
from core.operation_log import OperationLog, current_month, journal_only, record


@pytest.fixture
def log(tmp_path: Path) -> Iterator[OperationLog]:
    log = OperationLog(tmp_path / "log")
    log.start()
    yield log
    log.close()


def test_every_entry_reaches_the_file_of_its_month(
    capfd: pytest.CaptureFixture[str], log: OperationLog, tmp_path: Path
) -> None:
    """Zeit, Art, Schwere, Satz und Einzelheiten, dieselbe Zeile auch im Journal."""
    record("command", "warning", "program.stop abgelehnt", client="ab12", duration_ms=3.2)
    record("control", "error", "milltask hat sich beendet.", output=["letzte Zeile"])
    journal_only("LinuxCNC: Starting LinuxCNC...")
    log.close()

    assert log.months() == [current_month()]
    newest, older = log.entries(current_month(), 10)
    assert newest["text"] == "milltask hat sich beendet."
    assert newest["severity"] == "error"
    assert older["kind"] == "command"
    assert older["data"] == {"client": "ab12", "duration_ms": 3.2}
    ApiSchemaValidator().validate_log(_document(log, [newest, older]))
    # Die Ausgabe von LinuxCNC steht im Journal und im Laufordner, nicht im Protokoll.
    journal = capfd.readouterr().err
    assert "Starting LinuxCNC" in journal
    assert "program.stop abgelehnt" in journal
    file = tmp_path / "log" / f"{current_month()}.jsonl"
    assert "Starting LinuxCNC" not in file.read_text(encoding="utf-8")
    # Es nennt Adressen und G-Code. Lesen darf es nur der Dienstbenutzer.
    assert stat.S_IMODE(file.stat().st_mode) == 0o600


def test_an_unexpected_error_keeps_its_trace(log: OperationLog) -> None:
    """Aus ``internal_error`` ohne Ursache wird ein Eintrag mit Fehlerspur."""
    try:
        raise ValueError("Zahl fehlt")
    except ValueError:
        logging.getLogger("xoriand.commands").exception("mdi.execute ist gescheitert.")
    logging.getLogger("aiohttp.server").error("Error handling request")
    log.close()

    from_library, own = log.entries(current_month(), 10)
    assert own["kind"] == "fault"
    assert own["text"] == "mdi.execute ist gescheitert."
    assert "ValueError: Zahl fehlt" in str(own["data"])
    assert from_library["data"] == {"source": "aiohttp.server"}
    ApiSchemaValidator().validate_log(_document(log, [from_library, own]))


def test_reads_only_the_newest_entries_of_a_large_file(tmp_path: Path) -> None:
    """Auch eine große Datei antwortet schnell. Eine abgeschnittene Zeile stört nicht."""
    directory = tmp_path / "log"
    directory.mkdir()
    lines = [json.dumps({"number": number, "text": "x" * 200}) for number in range(5_000)]
    (directory / "2026-11.jsonl").write_text("\n".join(lines) + '\n{"number": 50', encoding="utf-8")
    log = OperationLog(directory)

    assert [entry["number"] for entry in log.entries("2026-11", 3)] == [4_999, 4_998]
    assert len(log.entries("2026-11", 1_000)) == 999
    assert log.entries("2026-10", 3) == []


def test_only_months_name_a_file(tmp_path: Path) -> None:
    """Der Name kommt aus einer URL. Nichts außer einem Monat führt zu einer Datei."""
    directory = tmp_path / "log"
    directory.mkdir()
    (directory / "2026-12.jsonl").write_text("", encoding="utf-8")
    (directory / "2026-13.jsonl").write_text("", encoding="utf-8")
    (tmp_path / "secret.jsonl").write_text("", encoding="utf-8")
    log = OperationLog(directory)

    assert log.months() == ["2026-12"]
    assert log.path_for("2026-12") is not None
    for name in ("../secret", "2026-13", "2026-1", "", "2026-12.jsonl"):
        assert log.path_for(name) is None


def test_a_full_disk_never_reaches_the_caller(tmp_path: Path) -> None:
    """Lässt sich nichts schreiben, läuft der Service weiter."""
    directory = tmp_path / "log"
    log = OperationLog(directory)
    log.start()
    directory.rmdir()
    directory.write_text("jetzt eine Datei", encoding="utf-8")

    record("state", "info", "Maschine: aus → ein")
    log.close()

    assert log.months() == []


def test_the_contract_rejects_an_entry_without_a_kind() -> None:
    """Der Vertrag prüft wirklich etwas."""
    with pytest.raises((SchemaValidationError, ValidationError)):
        ApiSchemaValidator().validate_log(
            {"v": 1, "months": [], "month": "2026-12", "entries": [{"text": "x"}]}
        )


def _document(log: OperationLog, entries: list[dict[str, object]]) -> dict[str, object]:
    return {"v": 1, "months": log.months(), "month": current_month(), "entries": entries}
