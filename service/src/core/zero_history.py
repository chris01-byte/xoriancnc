"""Verlauf der Nullpunkte: was sich wann wodurch geändert hat, und wie es zurückgeht (ADR-0030).

Er folgt denselben Zahlen wie das Gedächtnis (:mod:`core.zero_points`), entscheidet aber nichts. Ob
ein Start fragt, hängt nicht an ihm.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import cached_property
from typing import Any, Final, Literal, cast, get_args

from core.state_machine import COORDINATE_SYSTEMS
from core.texts import timestamp
from core.zero_points import FIXED_PLACES, ZeroPoints, numbers_of

MOST_CHANGES: Final = 50
_SAME: Final = 1e-5
"""LinuxCNC schreibt sechs Stellen. Was näher beieinander liegt, ist nur gerundet."""

PLACES: Final[Mapping[str, tuple[int, ...]]] = {
    **{wcs: numbers_of(system) for system, wcs in enumerate(COORDINATE_SYSTEMS, start=1)},
    **{f"g{code}": numbers for code, numbers in FIXED_PLACES.items()},
}
"""Alles, was hier vorkommt, mit seinen Parametern in LinuxCNC. Bei einem Nullpunktsystem steht
zuletzt die Drehung."""

CauseKind = Literal["button", "probe", "mdi", "program", "taken_back", "unknown"]


@dataclass(frozen=True)
class Cause:
    """Wodurch sich ein Nullpunkt geändert hat."""

    kind: CauseKind
    """``probe``: angetastet. ``unknown``: Beim Start stand schon etwas anderes da, als der Service
    zuletzt gesehen hat."""
    detail: str | None = None
    """Die Zeile in MDI oder der Name des Programms."""

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``zero.schema.json``."""
        return {"kind": self.kind, "detail": self.detail}


Values = tuple[float, ...]


@dataclass(frozen=True)
class Change:
    """Eine Änderung an einem Nullpunktsystem oder einer festen Stelle."""

    id: int
    at: datetime
    cause: Cause
    place: str
    before: Values
    after: Values

    @property
    def numbers(self) -> Mapping[int, tuple[float, float]]:
        """Nenne zu jedem Parameter, den sie geändert hat, den Wert davor und den danach."""
        return {
            number: (old, new)
            for number, old, new in zip(PLACES[self.place], self.before, self.after, strict=True)
            if abs(old - new) > _SAME
        }

    def still_holds(self, now: ZeroPoints) -> bool:
        """Melde, ob noch gilt, was sie gesetzt hat."""
        return all(abs(now[number] - new) <= _SAME for number, (_, new) in self.numbers.items())

    def taken_back(self, now: ZeroPoints) -> Values:
        """Nenne die Werte an dieser Stelle, wenn genau diese Änderung zurückgenommen ist."""
        numbers = self.numbers
        return tuple(numbers.get(n, (now[n],))[0] for n in PLACES[self.place])


@dataclass(frozen=True)
class Record:
    """Der Verlauf, so wie er auf der Platte steht."""

    changes: tuple[Change, ...] = ()
    """Die älteste zuerst."""
    next_id: int = 1
    closed_before: int = 1
    """Was eine kleinere Nummer hat, ist mit anderen Achsen gemessen. Zurück geht es dorthin nicht
    mehr."""
    now: ZeroPoints | None = None
    """Diese Nullpunkte galten zuletzt."""

    def as_text(self) -> bytes:
        """Schreibe ihn auf."""
        assert self.now is not None
        document = {
            "next_id": self.next_id,
            "closed_before": self.closed_before,
            "now": {place: list(_at(place, self.now)) for place in PLACES},
            "changes": [
                {
                    "id": change.id,
                    "at": change.at.isoformat(),
                    "kind": change.cause.kind,
                    "detail": change.cause.detail,
                    "place": change.place,
                    "before": list(change.before),
                    "after": list(change.after),
                }
                for change in self.changes
            ],
        }
        return (json.dumps(document, ensure_ascii=False, indent=1) + "\n").encode()

    @cached_property
    def checksum(self) -> str:
        """Kennzeichne den Inhalt. Eine Nummer genügte nicht: Jede Maschine zählt für sich."""
        return hashlib.sha256(self.as_text()).hexdigest()

    @classmethod
    def from_text(cls, content: bytes) -> Record | None:
        """Lies ihn wieder, ``None``, wenn er beschädigt ist."""
        try:
            document = json.loads(content)
            now = {
                number: float(value)
                for place, values in document["now"].items()
                for number, value in zip(PLACES[place], values, strict=True)
            }
            return cls(
                tuple(_change_from(change) for change in document["changes"]),
                int(document["next_id"]),
                int(document["closed_before"]),
                ZeroPoints(now),
            )
        except (ValueError, TypeError, KeyError, AttributeError):
            return None


def _change_from(document: Mapping[str, Any]) -> Change:
    place, kind = str(document["place"]), document["kind"]
    before, after = (tuple(map(float, document[name])) for name in ("before", "after"))
    if not len(before) == len(after) == len(PLACES[place]) or kind not in get_args(CauseKind):
        raise ValueError(f"no such change: {document}")
    detail = document["detail"]
    return Change(
        int(document["id"]),
        datetime.fromisoformat(document["at"]),
        Cause(cast(CauseKind, kind), None if detail is None else str(detail)),
        place,
        before,
        after,
    )


@dataclass(frozen=True)
class _Doing:
    """Was gerade Nullpunkte ändern kann, und welche Änderungen schon von ihm sind."""

    cause: Cause = Cause("unknown")
    changes: Mapping[str, int] = field(default_factory=dict)


class ZeroHistory:
    """Hält den Verlauf und ordnet jede Änderung dem zu, was gerade läuft."""

    def __init__(self) -> None:
        # Der Service liest die Parameterdatei nebenher und führt zugleich Kommandos aus.
        self._lock = threading.Lock()
        self._record = Record()
        self._doing = self._before = _Doing()

    @property
    def record(self) -> Record | None:
        """Nenne, was auf die Platte gehört, ``None`` vor dem ersten Blick."""
        with self._lock:
            return None if self._record.now is None else self._record

    def recall(self, record: Record | None, *, has_other_axes: bool = False) -> None:
        """LinuxCNC beginnt neu. ``record`` stammt vom letzten Mal, ``None``: Es gibt keinen.

        SAFETY: With other axes in the profile the old numbers name another spot. Taken back, a zero
        point would lie somewhere else than it did.
        """
        with self._lock:
            record = record or Record()
            if has_other_axes:
                record = replace(record, closed_before=record.next_id)
            self._record, self._doing = record, _Doing()

    # ---- Wodurch -----------------------------------------------------------------------------

    def begins(self, cause: Cause) -> None:
        """Ab jetzt kommt von hier, was sich ändert."""
        with self._lock:
            self._before, self._doing = self._doing, _Doing(cause)

    def refused(self) -> None:
        """LinuxCNC hat damit gar nicht erst begonnen. Es zählt weiter, was davor kam."""
        with self._lock:
            self._doing = self._before

    def follow(self, now: ZeroPoints) -> None:
        """Halte fest, was sich seit dem letzten Blick geändert hat."""
        with self._lock:
            before = self._record.now
            if before is not None:
                for place in PLACES:
                    old, new = _at(place, before), _at(place, now)
                    if not _is_same(old, new):
                        self._add(place, old, new)
            if before is None or before != now:
                self._record = replace(self._record, now=now)

    def _add(self, place: str, before: Values, after: Values) -> None:
        """Halte eine Änderung fest. Was dasselbe Programm noch einmal ändert, ist dieselbe.

        Ein Programm, das in jeder Lage neu nullt, verdrängte sonst alles andere.
        """
        record, mine = self._record, self._doing.changes.get(place)
        others = [change for change in record.changes if change.id != mine]
        own = next((change for change in record.changes if change.id == mine), None)
        if own is not None:
            before = own.before
        if _is_same(before, after):  # Es hat selbst wieder aufgeräumt.
            self._record = replace(record, changes=tuple(others))
            return
        change = Change(record.next_id, datetime.now(UTC), self._doing.cause, place, before, after)
        self._record = replace(
            record, changes=(*others, change)[-MOST_CHANGES:], next_id=record.next_id + 1
        )
        self._doing = replace(self._doing, changes={**self._doing.changes, place: change.id})

    # ---- Was sich damit anfangen lässt -------------------------------------------------------

    def last_at(self, place: str) -> Change | None:
        """Nenne die letzte Änderung an dieser Stelle."""
        return next((c for c in reversed(self._record.changes) if c.place == place), None)

    def causes(self, now: ZeroPoints) -> Mapping[int, Cause]:
        """Nenne zu jedem Parameter, wodurch er zuletzt auf den Wert kam, der gilt.

        Jede Achse für sich: Ein Programm verstellt Z, und danach nullt jemand X.
        """
        last = {
            number: (new, change.cause)
            for change in self._record.changes
            for number, (_, new) in change.numbers.items()
        }
        return {
            number: cause
            for number, (new, cause) in last.items()
            if abs(now[number] - new) <= _SAME
        }

    def find(self, change_id: int) -> Change | None:
        """Nenne die Änderung mit dieser Nummer."""
        return next((c for c in self._record.changes if c.id == change_id), None)

    def can_be_taken_back(self, change: Change, now: ZeroPoints) -> bool:
        """Melde, ob sich diese Änderung zurücknehmen lässt.

        SAFETY: Only while everything it has set still holds. Otherwise somebody has set it anew
        since, and that would be gone.
        """
        return change.id >= self._record.closed_before and change.still_holds(now)

    def as_document(self) -> list[dict[str, object]]:
        """Liefere die Form aus ``zero.schema.json``, die neueste zuerst."""
        record = self._record
        now = record.now or ZeroPoints()
        return [
            {
                "id": change.id,
                "at": timestamp(change.at),
                "cause": change.cause.as_document(),
                "place": change.place,
                "before": by_axis(change.before),
                "after": by_axis(change.after),
                "can_be_taken_back": self.can_be_taken_back(change, now),
            }
            for change in reversed(record.changes)
        ]


def by_axis(values: Values) -> dict[str, float]:
    """Nenne die Werte einer Stelle beim Namen. Eine feste Stelle hat keine Drehung."""
    return dict(zip(("x", "y", "z", "rotation_deg"), values, strict=False))


def _at(place: str, points: ZeroPoints) -> Values:
    return tuple(points[number] for number in PLACES[place])


def _is_same(some: Iterable[float], others: Iterable[float]) -> bool:
    return all(abs(one - other) <= _SAME for one, other in zip(some, others, strict=True))
