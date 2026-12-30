"""Was sich der Service außer den Nullpunkten zu einer Maschine merkt (ADR-0030)."""

from __future__ import annotations

import pytest

from core.machine_notes import MachineNotes, Notes


def test_they_outlive_a_restart() -> None:
    notes = MachineNotes()
    notes.change(measured_with="these axes")
    notes.remember_program("deckel.ngc", ["g54", "g55"])
    notes.remember_program("böden.ngc", ["g55"])
    assert notes.now.last_programs == {"g54": "deckel.ngc", "g55": "böden.ngc"}
    assert Notes.from_text(notes.now.as_text()) == notes.now


@pytest.mark.parametrize("damaged", [b"", b"{", b"[]", b'{"last_programs": 5}', b"\xff"])
def test_damaged_ones_say_so(damaged: bytes) -> None:
    """Dann weiß auch niemand mehr, mit welchen Achsen gemessen ist."""
    assert Notes.from_text(damaged) is None


def test_what_an_older_version_did_not_know_is_unknown() -> None:
    assert Notes.from_text(b"{}") == Notes()
