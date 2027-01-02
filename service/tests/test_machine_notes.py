"""Was sich der Service außer den Nullpunkten zu einer Maschine merkt (ADR-0030)."""

from __future__ import annotations

import pytest

from core.commissioning.proof import Correction, Fix, Proof
from core.machine_notes import MachineNotes, Notes


def test_they_outlive_a_restart() -> None:
    notes = MachineNotes()
    notes.change(measured_with="these axes")
    notes.remember_program("deckel.ngc", ["g54", "g55"])
    notes.remember_program("böden.ngc", ["g55"])
    assert notes.now.last_programs == {"g54": "deckel.ngc", "g55": "böden.ngc"}
    assert Notes.from_text(notes.now.as_text()) == notes.now


@pytest.mark.parametrize(
    ("notes", "probe", "is_real", "expected"),
    [
        (Notes(tool_in_spindle=1, probe_tool=99), 99, True, (1,)),
        (Notes(tools_in_doubt=(1, 99), probe_tool=99), 99, True, (1, 99)),
        # Damals stand er unter einer anderen Nummer im Profil, oder es gab noch keinen.
        (Notes(tool_in_spindle=99, probe_tool=99), 98, False, (99, 98)),
        (Notes(tool_in_spindle=1), 99, False, (1, 99)),
        # Gar nichts aufgeschrieben: Vielleicht heißt nur die Maschine jetzt anders.
        (Notes(), 99, True, (99,)),
        (Notes(), 99, False, ()),
        (Notes(tool_in_spindle=1, probe_tool=99), None, True, (1,)),
        (Notes(), None, True, ()),
    ],
)
def test_the_probe_may_still_be_in_as_long_as_nobody_knows_better(
    notes: Notes, probe: int | None, is_real: bool, expected: tuple[int, ...]
) -> None:
    """# SAFETY: T99 steckt, und im neuen Profil ist T98 der Taster. Das erste „M3“ risse ihn ab
    (B-379)."""
    assert notes.maybe_in(probe, is_real=is_real) == expected


def test_the_commissioning_outlives_a_restart() -> None:
    """Ein Neustart warf jede Berichtigung weg, und niemand erfuhr davon (B-417)."""
    at, basis = "2027-01-01T08:00:00.000Z", {"board": "7i76e", "switch": [1, "normally_closed"]}
    fix = Fix("axes.x.switches.min.input", 2, 1, "Endschalter X minus: Eingang 2 statt 1.")
    new = Fix("axes.z.holds_without_power", False, None, "Z sinkt ohne Strom ab.")
    notes = Notes(
        proofs={
            "estop": Proof(at, "AB", "gesehen", {"input": 0}),
            "fault.x": Proof(at, "AB", "geht nicht", {}, is_skipped=True),
            "card": Proof(at, None, "läuft"),
        },
        corrections={"switch.x.min": Correction((fix,), basis), "rest.z": Correction((new,))},
    )

    assert Notes.from_text(notes.as_text()) == notes


@pytest.mark.parametrize("damaged", [b"", b"{", b"[]", b'{"last_programs": 5}', b"\xff"])
def test_damaged_ones_say_so(damaged: bytes) -> None:
    """Dann weiß auch niemand mehr, mit welchen Achsen gemessen ist."""
    assert Notes.from_text(damaged) is None


def test_what_an_older_version_did_not_know_is_unknown() -> None:
    assert Notes.from_text(b"{}") == Notes()
