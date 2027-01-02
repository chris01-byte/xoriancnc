"""Eine nachgebildete Werkbank: Klötze auf dem Tisch, Programme und jemand, der sie bedient.

Was ein Programm wirklich trifft, sagen hier allein die Klötze. Damit lässt sich prüfen, ob die
Startprüfung vor jeder Fahrt in ein anderes Teil fragt (B-306), ohne ihrer eigenen Regel zu glauben.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

from core.machine.offsets import Offsets
from core.preview import recorder
from core.preview.cuts import Cuts
from core.preview.interpreter import interpret
from core.preview.job import PARAMETER_FILE, PROGRAM_FILE, PreviewJob, StartState, Summary
from core.preview.whereabouts import Trace
from core.preview.worker import write_document
from core.program_check import OtherPart, other_parts
from core.run_beginning import at_the_beginning
from core.state_machine import RunMode
from core.tool_data import ToolData
from core.work_place import (
    Point,
    Program,
    Whereabouts,
    WorkPlaces,
    is_beside_an_edge,
    zero_in,
)
from tests.preview_double import doubles

SHORT, LONG = ToolData(5, 50.0, 6.0), ToolData(7, 70.0, 8.0)
TOOLS = (SHORT, LONG, ToolData(8, 0.0, 6.0), ToolData(9, 0.0, 6.0), ToolData(10, 60.0, 80.0))
"""T5 und T7 sind vermessen, T8 und T9 nicht. T10 ist ein Messerkopf."""


@dataclass(frozen=True)
class Drive:
    """Eine Fahrt der Spitze."""

    is_feed: bool
    begin: Point
    points: tuple[Point, ...]
    tool: ToolData
    is_probe: bool = False


@dataclass(frozen=True)
class Block:
    """Ein Klotz auf dem Tisch, bis zu dieser Höhe in Maschinenkoordinaten."""

    x: tuple[float, float]
    y: tuple[float, float]
    top_mm: float

    def depth(self, begin: Point, end: Point, radius_mm: float) -> float:
        """Nenne, wie tief ein Werkzeug auf diesem Weg hineinfährt."""
        entry, exit_ = 0.0, 1.0
        for (low, high), here, there in zip((self.x, self.y), begin, end, strict=False):
            low, high = low - radius_mm, high + radius_mm
            if abs(there - here) < 1e-9:
                if not low < here < high:
                    return 0.0
                continue
            ways = sorted(((low - here) / (there - here), (high - here) / (there - here)))
            entry, exit_ = max(entry, ways[0]), min(exit_, ways[1])
        if entry >= exit_:
            return 0.0
        heights = (begin[2] + (end[2] - begin[2]) * at for at in (entry, exit_))
        return max(0.0, self.top_mm - min(heights))


@dataclass(frozen=True)
class Look:
    """Was die Startprüfung zu einem Programm sagt und was es wirklich täte."""

    text: str
    work: Whereabouts
    starts_low: bool
    """Es fährt zur Seite und will erst danach höher sein. Auch dann fragt der Startdialog."""
    way: tuple[Drive, ...]
    cuts: Cuts | None
    """Wohin es ab dem ersten Schnitt im Vorschub fährt."""
    hits: Mapping[str, float]
    """So tief fährt es in andere Klötze, und in seine eigenen, bevor es an ihnen fräst oder tiefer,
    als es dort je gefräst hat."""
    other_parts: tuple[OtherPart, ...] = ()
    """Diese nennt der Dialog, und ein Knopf vergisst sie."""

    @property
    def asks(self) -> bool:
        """Melde, ob der Startdialog fragt, ob das Werkzeug überall frei ist."""
        return self.starts_low or bool(self.work.meetings)

    @property
    def lines(self) -> list[int]:
        """Nenne die Zeilen, um die es geht."""
        return [meeting.leg.line for meeting in self.work.meetings]


@dataclass
class Bench:
    """Die Maschine, was darauf steht, und was der Service davon weiß."""

    directory: Path
    blocks: dict[str, Block]
    places: WorkPlaces = field(default_factory=lambda: WorkPlaces(is_complete=True))
    axes: Point = (0.0, 0.0, 0.0)
    tool: ToolData = SHORT
    is_interrupted: bool = False
    """Der letzte Lauf ist abgebrochen, und Z war seither nicht ganz oben. Dann fragt jeder Start,
    außer das Programm fährt zuerst dorthin."""

    @property
    def tip(self) -> Point:
        """Nenne, wo die Spitze steht."""
        x, y, z = self.axes
        return x, y, z - self.tool.length_mm

    def look(self, text: str, offsets: Offsets, *own: str) -> Look:
        """Prüfe ein Programm von hier aus. ``own`` sind die Klötze, an denen es fräst."""
        way: list[Drive] = []
        summary = self.summary(text, offsets, way)
        leaves = summary.low_start_line_after_a_stop
        starts_low = summary.low_start_line is not None or (
            self.is_interrupted and leaves is not None
        )
        hits = self._hits(way, own)
        others = other_parts(
            self.places, summary, [(offsets.system, zero_in(offsets))], mode="normal"
        )
        return Look(text, summary.whereabouts, starts_low, tuple(way), summary.cuts, hits, others)

    def summary(
        self,
        text: str,
        offsets: Offsets,
        way: list[Drive] | None = None,
        mode: RunMode = "normal",
    ) -> Summary:
        """Rechne nur die Vorschau. In ``way`` steht danach, wo es langgeht. In einer anderen
        Laufart beginnt es woanders, so wie es der Service rechnet."""
        summary = self._interpret(text, offsets, way, mode)[2]
        return Summary.from_document(json.loads(summary.as_json()))

    def document(self, text: str, offsets: Offsets) -> dict[str, Any]:
        """Nenne, was die Oberfläche als Vorschau bekommt."""
        file = StringIO()
        write_document(file, *self._interpret(text, offsets), datetime(2027, 1, 2, tzinfo=UTC))
        document = json.loads(file.getvalue())
        assert isinstance(document, dict)
        return document

    def _interpret(
        self,
        text: str,
        offsets: Offsets,
        way: list[Drive] | None = None,
        mode: RunMode = "normal",
    ) -> tuple[PreviewJob, recorder.Recorder, Summary]:
        start = StartState(self.axes, offsets, tool=self.tool.number, spindle=self.tool)
        if mode != "normal":
            start = at_the_beginning(start, mode, self.summary(text, offsets))
        job = PreviewJob(
            "part.ngc", f"{text}M2\n".encode(), tools=TOOLS, start=start, known=self.places
        )
        (self.directory / PROGRAM_FILE).write_bytes(job.program)
        (self.directory / PARAMETER_FILE).write_bytes(job.parameters)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(recorder, "Trace", _that_writes_down([] if way is None else way))
            return job, *interpret(job, self.directory, **doubles())

    def _hits(self, way: Sequence[Drive], own: Sequence[str]) -> dict[str, float]:
        found: dict[str, float] = {}
        milled: dict[str, float] = {}  # So tief hat es in diesem Klotz schon gefräst.
        for drive in way:
            radius_mm = drive.tool.diameter_mm / 2 - 0.1
            for here, there in zip((drive.begin, *drive.points), drive.points, strict=False):
                if math.dist(here[:2], there[:2]) < 1e-6 and there[2] > here[2] - 1e-6:
                    continue  # Gerade heraus.
                for name, block in self.blocks.items():
                    depth = block.depth(here, there, radius_mm)
                    if name in own and drive.is_feed:
                        milled[name] = max(depth, milled.get(name, 0.0))
                    elif depth > milled.get(name, 0.0) + 0.01:
                        found[name] = max(depth, found.get(name, 0.0))
        return found

    def run(self, text: str, offsets: Offsets, *own: str, name: str = "part.ngc") -> Look:
        """Prüfe es, bestätige, was zu bestätigen ist, und lass es bis zu seinem Ende laufen."""
        look = self.look(text, offsets, *own)
        self.drive(look, name)
        return look

    def drive(self, look: Look, name: str, *, stops_after: int | None = None) -> None:
        """Lass es laufen, bis zu seinem Ende oder bis nach so vielen Fahrten jemand stoppt."""
        program = Program.of(name, look.text.encode())
        # Wovon er etwas weiß, danach fragt der Dialog zuerst.
        met = [meeting.place for meeting in look.work.meetings]
        has_looked = bool(met) and not any(met)
        self._now_knows(self.places.with_begun(look.work, program, has_looked=has_looked))
        way = look.way if stops_after is None else look.way[:stops_after]
        if way:
            self.tool = way[-1].tool
            x, y, z = way[-1].points[-1]
            self.axes = x, y, z + self.tool.length_mm
        self.is_interrupted = stops_after is not None and self.axes[2] < 0.0
        if stops_after is None:
            self._now_knows(self.places.with_finished(look.work, program))

    def forget(self, look: Look, *still_there: OtherPart) -> None:
        """Halte „Hier steht keines mehr“, oder kreuze vorher an, wo noch eines steht."""
        gone = [part.place for part in look.other_parts if part not in still_there]
        self._now_knows(self.places.without(gone))

    def go(self, x: float | None = None, y: float | None = None, z: float | None = None) -> None:
        """Fahre von Hand. ``z`` ist die Höhe der Achse, 0 ist ganz oben."""
        here = self.axes
        self.axes = (
            here[0] if x is None else x,
            here[1] if y is None else y,
            here[2] if z is None else z,
        )
        self.is_interrupted = self.is_interrupted and self.axes[2] < 0.0

    def go_over(self, offsets: Offsets) -> None:
        """Folge dem Rat des Startdialogs: Z ganz nach oben, dann über das eigene Teil."""
        self.go(z=0.0)
        self.go(*offsets.origin[:2])

    def approach(self, look: Look) -> bool:
        """Lass die Steuerung „Sicher anfahren“: ganz nach oben, dann über den ersten Schnitt.
        ``False``: Wo der ist, steht nicht fest."""
        first_cut = look.work.first_cut
        if first_cut is None:
            return False
        self.go(z=0.0)
        self.go(*first_cut[:2])
        return True

    def touch(self, x: float, y: float, z: float) -> None:
        """Fahre die Spitze dorthin."""
        self.axes = x, y, z + self.tool.length_mm

    def zero(self, offsets: Offsets, axis: str = "z", number: float = 0.0) -> Offsets:
        """Drücke den Knopf: Die Achse ist hier ``number``. Mit 0 steht die Spitze über der Kante,
        sonst berührt sie sie mit ihrer Seite."""
        origin = list(offsets.origin)
        at = "xyz".index(axis)
        origin[at] = self.tip[at] - number
        new = replace(offsets, origin=(origin[0], origin[1], origin[2]))
        self._now_knows(
            self.places.with_touch(
                new.system,
                zero_in(new),
                self.tip,
                is_top=axis == "z",
                is_edge=axis != "z" and is_beside_an_edge(number),
                radius_mm=self.tool.diameter_mm / 2,
                tool=None if self.tool.length_mm else self.tool.number,
            )
        )
        return new

    def take_back(self, offsets: Offsets) -> None:
        """Nimm das letzte Nullen in diesem Nullpunktsystem zurück."""
        self._now_knows(self.places.with_zero_taken_back(offsets.system))

    def _now_knows(self, places: WorkPlaces) -> None:
        """Schreibe es auf die Platte und lies es wieder. Nichts davon darf verloren gehen, was
        nach einem Neustart noch gilt."""
        assert WorkPlaces.from_document(json.loads(json.dumps(asdict(places)))) == places
        self.places = places


def _that_writes_down(way: list[Drive]) -> Callable[..., Trace]:
    """Eine Spur, die auch aufschreibt, wo es langgeht."""

    class Watching(Trace):
        def follow(  # type: ignore[override]
            self, line: int, begin: Point, points: Sequence[Point], **others: Any
        ) -> None:
            kind = others["kind"]
            way.append(Drive(kind == "feed", begin, tuple(points), others["tool"], kind == "probe"))
            super().follow(line, begin, points, **others)

    return Watching
