"""Verlauf der Nullpunkte: was sich wodurch geändert hat, und was davon zurückgeht (ADR-0030)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from core.zero_history import MOST_CHANGES, Cause, Change, Record, ZeroHistory
from core.zero_points import FIXED_PLACES, SHIFTS, SYSTEM, ZeroPoints, numbers_of

X, Y, Z, TURN = numbers_of(1)
G55_X = numbers_of(2)[0]
BUTTON = Cause("button")
PART = Cause("program", "part.ngc")


def _history(now: ZeroPoints | None = None) -> ZeroHistory:
    history = ZeroHistory()
    history.follow(now or ZeroPoints())
    return history


def _changes(history: ZeroHistory) -> list[tuple[str, Cause, dict[int, tuple[float, float]]]]:
    record = history.record
    assert record is not None
    return [(change.place, change.cause, dict(change.numbers)) for change in record.changes]


def test_every_change_says_what_it_was_and_where_it_comes_from() -> None:
    history = _history()
    history.begins(BUTTON)
    history.follow(ZeroPoints({X: 12.0}))
    history.begins(Cause("mdi", "G10 L2 P2 X5"))
    history.follow(ZeroPoints({X: 12.0, G55_X: 5.0}))
    assert _changes(history) == [
        ("g54", BUTTON, {X: (0.0, 12.0)}),
        ("g55", Cause("mdi", "G10 L2 P2 X5"), {G55_X: (0.0, 5.0)}),
    ]
    (first, second) = history.as_document()
    assert (first["place"], second["place"]) == ("g55", "g54"), "die neueste zuerst"
    assert second["before"] == {"x": 0.0, "y": 0.0, "z": 0.0, "rotation_deg": 0.0}
    assert second["after"] == {"x": 12.0, "y": 0.0, "z": 0.0, "rotation_deg": 0.0}
    assert second["cause"] == {"kind": "button", "detail": None}
    last = history.last_at("g54")
    assert last is not None and abs((datetime.now(UTC) - last.at).total_seconds()) < 5.0
    assert history.last_at("g59") is None


def test_the_cause_belongs_to_what_holds_now() -> None:
    """Der Startdialog nennt sie neben dem Nullpunkt. Hat ihn seither jemand anders gesetzt, wäre
    die von davor falsch."""
    history = _history()
    history.begins(PART)
    zeroed = ZeroPoints({X: 12.0, Z: -4.0})
    history.follow(zeroed)
    assert history.causes(zeroed) == {X: PART, Z: PART}
    assert history.causes(ZeroPoints({X: 12.5, Z: -4.0})) == {Z: PART}
    # Danach nullt jemand X. Z hat immer noch das Programm verstellt (B-308).
    history.begins(Cause("button"))
    again = ZeroPoints({X: 7.0, Z: -4.0})
    history.follow(again)
    assert history.causes(again) == {X: Cause("button"), Z: PART}
    # Stand es vorher schon einmal so, war es trotzdem der letzte.
    assert history.causes(zeroed) == {Z: PART}


def test_only_zero_points_and_fixed_places_count() -> None:
    """Welches System gilt und eine Verschiebung stehen schon über den Istwerten."""
    history = _history()
    history.begins(Cause("mdi", "G55"))
    history.follow(ZeroPoints({SYSTEM: 2.0, SHIFTS[0]: 7.0}))
    assert _changes(history) == []
    history.begins(Cause("mdi", "G28.1"))
    history.follow(ZeroPoints({SYSTEM: 2.0, SHIFTS[0]: 7.0, FIXED_PLACES[28][2]: -4.0}))
    assert [place for place, _, _ in _changes(history)] == ["g28"]
    (document,) = history.as_document()
    assert document["after"] == {"x": 0.0, "y": 0.0, "z": -4.0}


def test_a_program_that_zeroes_in_every_layer_is_one_change() -> None:
    """Es verdrängte sonst alles andere aus den letzten 50."""
    history = _history(ZeroPoints({Z: -1.0}))
    history.begins(PART)
    for layer in range(1, 70):
        history.follow(ZeroPoints({Z: -1.0 - layer}))
    history.follow(ZeroPoints({Z: -70.0, G55_X: 1.0}))
    assert _changes(history) == [
        ("g54", PART, {Z: (-1.0, -70.0)}),
        ("g55", PART, {G55_X: (0.0, 1.0)}),
    ]
    # Beim nächsten Lauf ist es eine neue, auch wenn es dasselbe Programm ist.
    history.begins(PART)
    history.follow(ZeroPoints({Z: -71.0, G55_X: 1.0}))
    assert len(_changes(history)) == 3


def test_a_program_that_tidies_up_leaves_no_change() -> None:
    history = _history()
    history.begins(PART)
    history.follow(ZeroPoints({Z: -2.0}))
    history.follow(ZeroPoints())
    assert _changes(history) == []
    # Rundet LinuxCNC beim Schreiben, ist auch das keine.
    history.follow(ZeroPoints({Z: 0.000002}))
    assert _changes(history) == []


def test_after_a_refusal_the_one_before_still_counts() -> None:
    """Ein zweites Gerät will nullen, während ein Programm läuft, und wird abgelehnt."""
    history = _history()
    history.begins(PART)
    history.follow(ZeroPoints({Z: -2.0}))
    history.begins(BUTTON)
    history.refused()
    history.follow(ZeroPoints({Z: -4.0}))
    assert _changes(history) == [("g54", PART, {Z: (0.0, -4.0)})]


def test_only_the_last_fifty_stay() -> None:
    history = _history()
    for step in range(1, MOST_CHANGES + 6):
        history.begins(BUTTON)
        history.follow(ZeroPoints({X: float(step)}))
    changes = _changes(history)
    assert len(changes) == MOST_CHANGES == 50
    assert changes[0][2] == {X: (5.0, 6.0)}


# ---- Zurücknehmen -------------------------------------------------------------------------------


def _last(history: ZeroHistory, back: int = 1) -> Change:
    record = history.record
    assert record is not None
    return record.changes[-back]


def test_a_change_goes_back_only_while_it_still_holds() -> None:
    """# SAFETY: Hat er seither neu genullt, wäre das sonst weg."""
    history = _history(ZeroPoints({X: 1.0}))
    history.begins(BUTTON)
    history.follow(ZeroPoints({X: 2.0}))
    now = ZeroPoints({X: 3.0, Y: 9.0})
    history.begins(BUTTON)
    history.follow(now)
    first, second = _last(history, 2), _last(history)
    assert [document["can_be_taken_back"] for document in history.as_document()] == [True, False]
    assert not history.can_be_taken_back(first, now)
    assert second.taken_back(now) == (2.0, 0.0, 0.0, 0.0)
    # Ist die letzte zurückgenommen, geht auch die davor.
    history.begins(Cause("taken_back"))
    now = ZeroPoints({X: 2.0})
    history.follow(now)
    assert history.can_be_taken_back(first, now)
    assert first.taken_back(now) == (1.0, 0.0, 0.0, 0.0)
    # Und auch das Zurücknehmen selbst.
    assert history.can_be_taken_back(_last(history), now)


def test_only_what_the_change_has_set_goes_back() -> None:
    """X war ein Versehen. Y und Z hat er danach richtig gesetzt."""
    history = _history()
    history.begins(BUTTON)
    history.follow(ZeroPoints({X: 50.0}))
    history.begins(BUTTON)
    now = ZeroPoints({X: 50.0, Y: 30.0, Z: -8.0})
    history.follow(now)
    accident = _last(history, 2)
    assert history.can_be_taken_back(accident, now)
    assert accident.taken_back(now) == (0.0, 30.0, -8.0, 0.0)


def test_a_rotation_goes_back_as_well() -> None:
    history = _history(ZeroPoints({X: 1.0}))
    history.begins(PART)
    now = ZeroPoints({X: 1.0, TURN: 30.0})
    history.follow(now)
    assert _last(history).taken_back(now) == (1.0, 0.0, 0.0, 0.0)


# ---- Über einen Neustart ------------------------------------------------------------------------


def _recalled(record: Record | None, *, has_other_axes: bool = False) -> ZeroHistory:
    history = ZeroHistory()
    history.recall(record, has_other_axes=has_other_axes)
    return history


def test_it_outlives_a_restart() -> None:
    history = _history()
    history.begins(Cause("mdi", "G10 L2 P1 X5 (Größe „M“)"))
    history.follow(ZeroPoints({X: 5.0, FIXED_PLACES[30][0]: 1.5}))
    record = history.record
    assert record is not None
    again = Record.from_text(record.as_text())
    assert again == record
    later = _recalled(again)
    later.follow(ZeroPoints({X: 5.0, FIXED_PLACES[30][0]: 1.5}))
    assert _changes(later) == _changes(history)
    assert all(document["can_be_taken_back"] for document in later.as_document())
    later.begins(BUTTON)
    later.follow(ZeroPoints({X: 6.0, FIXED_PLACES[30][0]: 1.5}))
    ids = [document["id"] for document in later.as_document()]
    assert len(set(ids)) == 3 and ids == sorted(ids, key=lambda number: -int(str(number)))


def test_what_has_changed_meanwhile_is_a_change_as_well() -> None:
    """Etwa eine zurückgespielte Sicherung oder ein Nullpunkt, den ein Stromausfall gekostet hat."""
    history = _recalled(Record(now=ZeroPoints({X: 5.0})))
    history.follow(ZeroPoints({X: 1.0}))
    assert _changes(history) == [("g54", Cause("unknown"), {X: (5.0, 1.0)})]


def test_with_other_axes_nothing_older_goes_back() -> None:
    """# SAFETY: Dieselben Zahlen meinen dann eine andere Stelle."""
    history = _history()
    history.begins(BUTTON)
    history.follow(ZeroPoints({X: 5.0}))
    later = _recalled(history.record, has_other_axes=True)
    now = ZeroPoints({X: 5.0})
    later.follow(now)
    assert [document["can_be_taken_back"] for document in later.as_document()] == [False]
    later.begins(BUTTON)
    later.follow(ZeroPoints({X: 6.0}))
    assert [document["can_be_taken_back"] for document in later.as_document()] == [True, False]
    # Auch nach dem nächsten Neustart mit denselben Achsen.
    again = _recalled(later.record)
    assert [document["can_be_taken_back"] for document in again.as_document()] == [True, False]


@pytest.mark.parametrize(
    "damaged",
    [
        b"",
        b"{",
        b"[]",
        b"{}",
        b'{"next_id": 1, "closed_before": 1, "now": {"g54": [1]}, "changes": []}',
        b'{"next_id": 1, "closed_before": 1, "now": {"g99": [1]}, "changes": []}',
        b'{"next_id": 1, "closed_before": 1, "now": {}, "changes": [{"id": 1}]}',
        b'{"next_id": 1, "closed_before": 1, "now": {}, "changes": [{"id": 1, "at": '
        b'"2026-12-30T10:00:00+00:00", "kind": "magic", "detail": null, "place": "g28", '
        b'"before": [0, 0, 0], "after": [1, 0, 0]}]}',
    ],
)
def test_a_damaged_one_begins_anew(damaged: bytes) -> None:
    """Er entscheidet nichts. Ohne ihn fehlt nur, was war."""
    assert Record.from_text(damaged) is None
    history = _recalled(None)
    assert history.record is None
    history.follow(ZeroPoints({X: 5.0}))
    assert _changes(history) == []
