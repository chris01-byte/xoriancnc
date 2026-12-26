"""Wo auf seiner Bahn ist das Programm, und wie lange dauert es noch? (B-62, ADR-0026)

Die Vorschau kennt alle Pfade in Fahrreihenfolge mit Länge und Dauer. Die Maschine meldet ihre
Zeile und den gefahrenen Weg. Die Zeile grenzt ein, der Weg unterscheidet die Durchläufe einer
Schleife. So stimmt der Ort auch dann, wenn eine Schleife nur aus einer einzigen Zeile besteht.
"""

from __future__ import annotations

from array import array
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from itertools import accumulate
from pathlib import Path
from typing import Final

from core.preview.job import Seconds

_COLUMNS: Final = 5
# So weit darf die Zeile vom gefahrenen Weg abweichen: LinuxCNC rundet Ecken ab und fasst kurze
# Wege zusammen. Eine größere Abweichung heißt, das Programm fährt etwas anderes als die Vorschau.
_SLACK_MM: Final = 5.0
_SLACK_SHARE: Final = 0.5
# Beim Übergang zwischen zwei Wegen passt die Zeile kurz nicht.
_LOST_AFTER_MM: Final = 20.0


class Route:
    """Alle Pfade einer Vorschau, aufsummiert."""

    def __init__(self, lines: Sequence[int], columns: Sequence[Sequence[float]]) -> None:
        """``columns`` sind Länge, Vorschub-, Eilgang- und Verweilzeit je Pfad."""
        self.lines = array("l", lines)
        self.starts, self.feed, self.rapid, self.dwell = (
            array("d", accumulate(column, initial=0.0)) for column in columns
        )
        """Jeweils die Summe aller Pfade davor, am Ende die Gesamtsumme."""
        self.by_line: dict[int, array[int]] = {}
        for index, line in enumerate(self.lines):
            self.by_line.setdefault(line, array("l")).append(index)

    @classmethod
    def load(cls, path: Path) -> Route:
        """Lies, was ``core.preview.worker.write_route`` geschrieben hat."""
        table = array("f")
        table.frombytes(path.read_bytes())
        columns = [table[column::_COLUMNS] for column in range(_COLUMNS)]
        return cls([int(line) for line in columns[0]], columns[1:])

    def __len__(self) -> int:
        return len(self.lines)

    def passed(self, index: int, position_mm: float) -> Seconds:
        """Nenne die Dauer bis zu einer Stelle auf dem Pfad ``index``."""
        begin, end = self.starts[index], self.starts[index + 1]
        share = min(max((position_mm - begin) / (end - begin), 0.0), 1.0) if end > begin else 1.0
        feed, rapid = (
            sums[index] + share * (sums[index + 1] - sums[index])
            for sums in (self.feed, self.rapid)
        )
        # Verweilt wird am Ende des Pfads.
        return Seconds(feed, rapid, self.dwell[index])

    @property
    def total(self) -> Seconds:
        """Nenne die Dauer der ganzen Bahn."""
        return Seconds(self.feed[-1], self.rapid[-1], self.dwell[-1])


class RouteTracker:
    """Verfolgt einen Lauf auf seiner Bahn. Vorwärts, nie zurück."""

    def __init__(self, route: Route) -> None:
        self._route = route
        self._index = 0
        self._position_mm = 0.0
        """Stelle auf der Bahn, von ihrem Anfang an gemessen."""
        self._counter_mm = 0.0
        """Stand des Wegzählers der Maschine an dieser Stelle."""
        self._lost = not len(route)

    @property
    def count(self) -> int:
        """Nenne die Zahl aller Pfade."""
        return len(self._route)

    @property
    def index(self) -> int | None:
        """Nenne den Pfad, auf dem die Maschine ist, oder ``None``, wenn das nicht feststeht."""
        return None if self._lost else self._index

    def follow(self, line: int | None, travelled_mm: float) -> None:
        """Nimm Zeile und Wegzähler der Maschine auf."""
        route = self._route
        if not len(route) or line is None:
            return
        since = max(0.0, travelled_mm - self._counter_mm)
        expected = self._position_mm + since
        index = self._nearest(line, expected)
        if index is None or route.starts[index] - expected > _SLACK_MM + _SLACK_SHARE * since:
            self._lost = self._lost or since > _LOST_AFTER_MM
            return
        end = route.starts[index + 1]
        self._lost = expected - end > _LOST_AFTER_MM
        if self._lost:
            return
        self._index = index
        self._position_mm = max(self._position_mm, min(max(expected, route.starts[index]), end))
        # Fährt sie über das Ende dieses Pfads hinaus, darf das nicht in Vergessenheit geraten.
        self._counter_mm = travelled_mm - max(0.0, expected - self._position_mm)

    def _nearest(self, line: int, expected_mm: float) -> int | None:
        """Suche unter den Pfaden dieser Zeile, die noch kommen, den nächstgelegenen."""
        starts = self._route.starts
        candidates = self._route.by_line.get(line, ())
        first = bisect_left(candidates, self._index)
        if first == len(candidates):
            return None
        after = bisect_right(candidates, expected_mm, lo=first, key=starts.__getitem__)
        if after == first:
            return candidates[first]
        before = candidates[after - 1]
        overshoot = expected_mm - starts[before + 1]
        if after < len(candidates) and starts[candidates[after]] - expected_mm < overshoot:
            return candidates[after]
        return before

    @property
    def progress(self) -> float | None:
        """Nenne den Anteil der geschätzten Dauer, der schon vorbei ist."""
        total = self._route.total.total()
        if self._lost or not total:
            return None
        passed = self._route.passed(self._index, self._position_mm).total()
        return min((passed or 0.0) / total, 1.0)

    def remaining_seconds(self, feed: float, rapid: float) -> float | None:
        """Schätze die restliche Dauer. Die Overrides sind Faktoren."""
        if self._lost:
            return None
        total, passed = self._route.total, self._route.passed(self._index, self._position_mm)
        rest = Seconds(
            max(0.0, total.feed - passed.feed),
            max(0.0, total.rapid - passed.rapid),
            max(0.0, total.dwell - passed.dwell),
        )
        return rest.total(feed, rapid)
