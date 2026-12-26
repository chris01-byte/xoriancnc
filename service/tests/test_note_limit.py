"""Hinweise eines Programms: so viele, wie jemand lesen kann."""

from __future__ import annotations

from core.machine.note_limit import NoteLimit


def test_a_burst_passes_and_then_ten_per_second() -> None:
    now = [100.0]
    notes = NoteLimit(lambda: now[0])

    assert sum(notes.admit() for _ in range(1000)) == 30
    now[0] += 1.0
    assert sum(notes.admit() for _ in range(1000)) == 10
    now[0] += 60.0
    assert sum(notes.admit() for _ in range(1000)) == 30


def test_what_was_omitted_is_told_at_most_once_a_second() -> None:
    now = [100.0]
    notes = NoteLimit(lambda: now[0])
    assert notes.omitted() == 0
    for _ in range(35):
        notes.admit()

    assert notes.omitted() == 5
    notes.admit()
    assert notes.omitted() == 0, "noch keine Sekunde vorbei"
    now[0] += 1.0
    assert notes.omitted() == 1
    assert notes.omitted() == 0
