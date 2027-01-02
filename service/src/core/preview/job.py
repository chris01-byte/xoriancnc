"""Was der Service dem Vorschauprozess aufträgt und was er zurückbekommt.

Beide Seiten stammen immer aus derselben Version. Der Auftrag und die Zusammenfassung sind deshalb
gewöhnliches JSON ohne eigenen Vertrag.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Final, Literal

from core.machine.offsets import Offsets
from core.preview.cuts import Cuts
from core.tool_data import ToolData, tool_documents, tools_from
from core.work_place import Whereabouts, WorkPlaces
from core.zero_points import LastingShift, SystemUse

Vector = tuple[float, float, float]
PreviewErrorReason = Literal[
    "invalid_params", "not_found", "program_invalid", "preview_limit", "internal_error"
]
UnsupportedKind = Literal[
    "tool_number",
    "repeat",
    "user_code",
    "tool_change",
    "lost_move",
    "tool_table_reload",
    "computed_code",
    "counted_call",
    "several_turns",
    "lost_circle",
    "compensated_circle",
    "open_compensation",
    "spline",
    "turning_cycle",
    "unfinished_cycle",
    "no_end",
]

DEFAULT_MAX_DEVIATION_MM: Final = 0.05
# Feiner zeigt kein Bildschirm, und jede Halbierung kostet das 1,4-fache an Punkten.
MINIMUM_DEVIATION_MM: Final = 0.005

PROGRAM_FILE: Final = "program.ngc"
PARAMETER_FILE: Final = "parameters.var"
INI_FILE: Final = "machine.ini"
JOB_FILE: Final = "job.json"
SUMMARY_FILE: Final = "summary.json"
DOCUMENT_FILE: Final = "preview.json"
HEAD_FILE: Final = "head.json"
"""Dasselbe ohne die Pfade. Sie sind oft viele Megabyte groß, und der Editor braucht sie nicht."""
ROUTE_FILE: Final = "route.bin"
SERVICE_VARIABLE: Final = "XORIAN_SERVICE"
"""Diese Umgebungsvariable nennt den Prozess, für den gerechnet wird."""


class PreviewError(RuntimeError):
    """Warum es keine Vorschau gibt, in einem deutschen Satz für den Bediener."""

    def __init__(
        self,
        message: str,
        *,
        line: int | None = None,
        reason: PreviewErrorReason = "program_invalid",
        missing_tools: tuple[UsedTool, ...] = (),
        unsupported: Unsupported | None = None,
    ) -> None:
        super().__init__(message)
        self.line = line
        self.reason: PreviewErrorReason = reason
        # Was bis dahin schon feststand:
        self.missing_tools = missing_tools
        self.unsupported = unsupported

    def as_document(self) -> dict[str, object]:
        """Schreibe ihn für den Service."""
        return {
            "message": str(self),
            "line": self.line,
            "reason": self.reason,
            "missing_tools": [asdict(tool) for tool in self.missing_tools],
            "unsupported": asdict(self.unsupported) if self.unsupported is not None else None,
        }

    @classmethod
    def from_document(cls, document: dict[str, object]) -> PreviewError:
        """Lies, was :meth:`as_document` geschrieben hat."""
        return cls(
            str(document["message"]),
            line=document["line"],  # type: ignore[arg-type]
            reason=document["reason"],  # type: ignore[arg-type]
            missing_tools=_used_tools(document["missing_tools"]),
            unsupported=_unsupported(document["unsupported"]),
        )


@dataclass(frozen=True)
class StartState:
    """Der Stand der Maschine, bei dem das Programm begänne."""

    position_mm: Vector = (0.0, 0.0, 0.0)
    """Lage der Achsen in Maschinenkoordinaten."""
    offsets: Offsets = field(default_factory=Offsets)
    tool: int = 0
    """Nummer des Werkzeugs in der Spindel. Es muss nicht in der Tabelle stehen."""
    spindle: ToolData | None = None
    """Werte des Werkzeugs in der Spindel, ``None`` ohne Eintrag in der Tabelle."""
    came_from_mm: tuple[float, float] | None = None
    """Von hier fährt die Steuerung vorher hierher, in X und Y, mit Z ganz oben (ADR-0032)."""
    is_z_held: bool = False
    """Im Probelauf bleibt Z die ganze Zeit dort, und niemand wechselt das Werkzeug."""


@dataclass(frozen=True)
class OtherStart:
    """Ein anderer Stand der Nullpunkte, von dem aus dasselbe Programm beginnen könnte."""

    offsets: Offsets
    parameters: bytes
    """So stünde es dann in der Parameterdatei."""


@dataclass(frozen=True)
class Dynamics:
    """Grenzen der Achsen. Sie bestimmen nur die geschätzte Dauer."""

    velocities_mm_s: Vector = (50.0, 50.0, 50.0)
    accelerations_mm_s2: Vector = (200.0, 200.0, 200.0)


@dataclass(frozen=True)
class PreviewJob:
    """Alles, wovon eine Vorschau abhängt."""

    name: str
    program: bytes
    start: StartState = field(default_factory=StartState)
    tools: tuple[ToolData, ...] = ()
    dynamics: Dynamics = field(default_factory=Dynamics)
    parameters: bytes = b""
    """Inhalt der Parameterdatei von LinuxCNC mit allen Nullpunkten."""
    ini: bytes = b""
    max_deviation_mm: float = DEFAULT_MAX_DEVIATION_MM
    other_starts: tuple[OtherStart, ...] = ()
    """Führe das Programm von diesen Ständen aus denselben Weg? Ein solcher Auftrag liefert nur
    diese Antwort."""
    decisive_starts: int = 1
    """So viele davon entscheiden. Fährt es von ihnen allen aus denselben, zählen die übrigen nicht
    mehr."""
    known: WorkPlaces = field(default_factory=lambda: WorkPlaces(is_complete=True))
    """Was auf dem Tisch steht. Woran das Programm zu tief vorbeifährt, sagt die Zusammenfassung."""

    def options(self) -> bytes:
        """Liefere alles außer den drei Dateien als JSON."""
        options = {
            "name": self.name,
            "start": {**asdict(self.start), "offsets": self.start.offsets.as_document()},
            "tools": tool_documents(self.tools),
            "dynamics": asdict(self.dynamics),
            "max_deviation_mm": self.max_deviation_mm,
            "other_starts": [
                {"offsets": other.offsets.as_document(), "parameters": other.parameters.decode()}
                for other in self.other_starts
            ],
            "decisive_starts": self.decisive_starts,
            "known": asdict(self.known),
        }
        return json.dumps(options, sort_keys=True).encode("utf-8")

    @property
    def key(self) -> str:
        """Kennzeichne den Auftrag. Gleiche Aufträge haben dasselbe Ergebnis."""
        digest = hashlib.sha256()
        for part in (self.program, self.parameters, self.ini, self.options()):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)
        return digest.hexdigest()


def job_from_options(raw: bytes) -> PreviewJob:
    """Lies, was :meth:`PreviewJob.options` geschrieben hat."""
    options = json.loads(raw)
    start, dynamics = options["start"], options["dynamics"]
    return PreviewJob(
        name=options["name"],
        program=b"",
        start=StartState(
            position_mm=_vector(start["position_mm"]),
            offsets=Offsets.from_document(start["offsets"]),
            tool=start["tool"],
            spindle=ToolData(**start["spindle"]) if start["spindle"] is not None else None,
            came_from_mm=None if start["came_from_mm"] is None else tuple(start["came_from_mm"]),
            is_z_held=start["is_z_held"],
        ),
        tools=tools_from(options["tools"]),
        dynamics=Dynamics(
            velocities_mm_s=_vector(dynamics["velocities_mm_s"]),
            accelerations_mm_s2=_vector(dynamics["accelerations_mm_s2"]),
        ),
        max_deviation_mm=options["max_deviation_mm"],
        other_starts=tuple(
            OtherStart(Offsets.from_document(other["offsets"]), other["parameters"].encode())
            for other in options["other_starts"]
        ),
        decisive_starts=options["decisive_starts"],
        known=WorkPlaces.from_document(options["known"]),
    )


def _vector(values: list[float]) -> Vector:
    x, y, z = values
    return x, y, z


@dataclass(frozen=True)
class Extent:
    """Wie weit eine Achse fährt, Werkzeuglänge eingerechnet, und in welcher Zeile."""

    min_mm: float
    max_mm: float
    min_line: int | None = None
    """``None``: Weiter als bis zum Start fährt sie in dieser Richtung nicht."""
    max_line: int | None = None


@dataclass(frozen=True)
class UsedTool:
    """Ein Werkzeug und seine erste Zeile. Nummer 0 heißt: Die Spindel ist leer."""

    number: int
    line: int


@dataclass(frozen=True)
class WrongLength:
    """Hier arbeitet ein Werkzeug mit einer Längenkorrektur, die nicht zu ihm gehört."""

    number: int
    line: int
    offset_mm: float
    """Mit dieser Länge rechnet LinuxCNC."""
    length_mm: float
    """So lang ist es laut Tabelle."""

    @property
    def excess_mm(self) -> float:
        """Um so viel steht die Spitze tiefer, als LinuxCNC rechnet."""
        return self.length_mm - self.offset_mm


@dataclass(frozen=True)
class OtherZero:
    """Hier passt ein Werkzeug nicht zu dem Nullpunkt, den das Programm selbst gesetzt hat."""

    number: int
    line: int
    deeper_mm: float | None
    """Um so viel steht die Spitze tiefer, als LinuxCNC rechnet. ``None``: Beim Nullen steckte laut
    Steuerung kein Werkzeug, und niemand weiß, wie lang es war."""


@dataclass(frozen=True)
class Seconds:
    """Geschätzte Dauer bei Overrides von 100 Prozent."""

    feed: float = 0.0
    rapid: float = 0.0
    dwell: float = 0.0

    def total(self, feed: float = 1.0, rapid: float = 1.0) -> float | None:
        """Rechne mit Overrides als Faktoren. Bei 0 kommt das Programm nie an."""
        if (self.feed > 0 and feed <= 0) or (self.rapid > 0 and rapid <= 0):
            return None
        return (
            (self.feed / feed if self.feed else 0.0)
            + (self.rapid / rapid if self.rapid else 0.0)
            + self.dwell
        )


@dataclass(frozen=True)
class ParameterUse:
    """Eine Stelle, an der das Programm von einem Wert abhängt, den es nicht selbst setzt."""

    name: str | None
    """``None``: Welcher Parameter es ist, steht nicht fest, nur dass die Bahn sich ändert."""
    line: int


@dataclass(frozen=True)
class Unsupported:
    """Ein Befehl, den es an dieser Maschine nicht gibt oder der die Bahn unprüfbar macht."""

    kind: UnsupportedKind
    line: int


@dataclass(frozen=True)
class SpindleSpeed:
    """Mit dieser Drehzahl läuft die Spindel, zuerst ab dieser Zeile."""

    rpm: float
    line: int


@dataclass(frozen=True)
class SlantingMove:
    """Hier fahren X und Y mit, obwohl der Satz keine von beiden nennt."""

    line: int
    sideways_mm: float
    further_lines: int = 0
    """So viele weitere Zeilen tun dasselbe."""


@dataclass(frozen=True)
class SidewaysOffset:
    """Hier verschiebt die Längenkorrektur X oder Y, und das Werkzeug hat keinen solchen Versatz."""

    line: int
    x_mm: float
    y_mm: float


def _slanting_move(document: object) -> SlantingMove | None:
    return SlantingMove(**document) if isinstance(document, dict) else None


@dataclass(frozen=True)
class Summary:
    """Was der Service über eine gelungene Vorschau wissen muss."""

    extents: tuple[Extent, Extent, Extent]
    tools: tuple[UsedTool, ...] = ()
    """Damit fährt das Programm, oder es verlangt sie wenigstens."""
    first_tool: int | None = None
    """Damit fährt es los, ohne vorher eines zu verlangen. 0 ist eine leere Spindel, ``None`` heißt:
    Vorher fragt LinuxCNC, oder es fährt nie."""
    tool_changes: int = 0
    """So oft wartet LinuxCNC auf ein anderes Werkzeug."""
    missing_tools: tuple[UsedTool, ...] = ()
    """Diese Werkzeuge kennt der Interpreter nicht. Gerechnet ist mit Länge 0."""
    without_length: tuple[UsedTool, ...] = ()
    """Damit fährt das Programm bei eingeschalteter Längenkorrektur (G43), und die ist 0."""
    wrong_lengths: tuple[WrongLength, ...] = ()
    sideways_offset: SidewaysOffset | None = None
    uncompensated: tuple[UsedTool, ...] = ()
    """Damit fährt es ohne Längenkorrektur auf eine Höhe über dem Werkstück, obwohl die Tabelle eine
    Länge nennt oder niemand weiß, was in der Spindel steckt (0)."""
    low_start_line: int | None = None
    """Hier fährt es zur Seite, bevor es selbst eine Höhe wählt, und danach nach oben."""
    low_start_line_after_a_stop: int | None = None
    """Hier verlässt es die Stelle vom Start, ohne Z vorher ganz nach oben zu fahren. Ist der letzte
    Lauf abgebrochen, genügt das für die Frage."""
    whereabouts: Whereabouts = field(default_factory=Whereabouts)
    """Wo es fräst, und woran es dabei zu tief vorbeifährt."""
    cuts: Cuts | None = None
    """Wohin es ab dem ersten Schnitt im Vorschub fährt. ``None``: Es schneidet nirgends."""
    zero_from_start_line: int | None = None
    """Hier legt es seinen Nullpunkt dorthin, wo die Maschine beim Start steht."""
    height_from_start_line: int | None = None
    """Und hier den in Z."""
    zeroed_otherwise: tuple[OtherZero, ...] = ()
    lasting_shift: LastingShift | None = None
    """Es nullt selbst, oder es lässt am Ende eine Verschiebung stehen, mit der es nicht fuhr."""
    systems: tuple[SystemUse, ...] = ()
    """In diesen Nullpunktsystemen fährt es an Stellen, für die ein Nullpunkt zählt, der Reihe
    nach."""
    differences: tuple[int | None, ...] = ()
    """Je anderem Stand aus ``PreviewJob.other_starts`` die Zeile, ab der es woandershin führe.
    ``None``: Es führe überall denselben Weg."""
    probing_line: int | None = None
    tapping_line: int | None = None
    """Gewinde mit ``G33.1``, bei dem die Achse der Spindel folgt."""
    tapping_cycle_line: int | None = None
    """Gewinde mit ``G74`` oder ``G84``. Spindel und Achse wissen nichts voneinander."""
    spindle_off_from_start_line: int | None = None
    """Hier fährt es im Vorschub, bevor es die Spindel zum ersten Mal selbst schaltet. Geradewegs
    nach oben und ganz oben zählt nicht."""
    spindle_off_lines: tuple[int, ...] = ()
    """Ebenso, und ausgeschaltet hat es sie selbst, etwa mit ``M5`` oder ``M6``. Je Mal eine Zeile,
    aber nur die ersten."""
    spindle_off_since: int | None = None
    """Dort hat es sie vor der ersten davon ausgeschaltet. ``None``: ``M73`` hat es getan."""
    restores_spindle: bool = False
    """Es benutzt ``M72`` oder ``M73``. Die holen auch zurück, was von Hand eingeschaltet war."""
    spindle_speed_line: int | None = None
    """Hier schaltet es sie ein, und sie dreht mit einer Drehzahl, die es nicht genannt hat."""
    spindle_speed_feed_line: int | None = None
    """Ebenso, und so fährt es im Vorschub. Er wartet ohne Ende, wenn beim Start keine gilt."""
    standing_spindle_line: int | None = None
    """Hier fährt es im Vorschub, und sie soll mit ``S0`` laufen."""
    standing_from_start_line: int | None = None
    """Ebenso, aber eingeschaltet hat es sie bis dahin nicht selbst."""
    carried_speeds: tuple[SpindleSpeed, ...] = ()
    """Hier läuft sie so schnell wie mit dem Werkzeug davor. Für dieses hat es die Drehzahl nicht
    genannt. Je Wechsel eine Zeile, aber nur die ersten."""
    carried_from_start: SpindleSpeed | None = None
    """Ebenso, aber nur, wenn die Spindel beim Start schon läuft."""
    carried_direction_lines: tuple[int, ...] = ()
    """Hier dreht sie herum wie mit dem Werkzeug davor. Für dieses hat es weder ``M3`` noch ``M4``
    genannt oder das andere davon. Je Wechsel eine Zeile, aber nur die ersten."""
    slowest_speed: SpindleSpeed | None = None
    """Die kleinste Drehzahl, die es selbst nennt, auch wenn sich nichts damit dreht,"""
    fastest_speed: SpindleSpeed | None = None
    """und die größte."""
    turning_tools: tuple[UsedTool, ...] = ()
    """Mit diesen Werkzeugen dreht sie sich, und in welcher Zeile zuerst. 0 ist das vom Start, wenn
    LinuxCNC keines kennt."""
    feeding_tools: tuple[UsedTool, ...] = ()
    """Ebenso die, mit denen es im Vorschub fährt und nirgends antastet."""
    lost_speed_line: int | None = None
    """Hier dreht sie mit einer berechneten, und welche es war, erfährt niemand: Gleich danach holt
    ``M72`` oder ``M73`` die alte zurück."""
    orient_line: int | None = None
    """Hier soll sie an einer festen Stelle stehen bleiben (``M19``)."""
    reverse_line: int | None = None
    """Hier soll sie links herum laufen (``M4``)."""
    synchronized_line: int | None = None
    """Hier fährt eine Achse im Takt der Spindel, mit ``G33``, ``G33.1``, ``G76`` oder ``G95``."""
    surface_speed_line: int | None = None
    """Ab hier rechnet LinuxCNC die Drehzahl aus dem Abstand zu X0 (``G96``)."""
    slanting_move: SlantingMove | None = None
    """Der erste, bei dem das Werkzeug noch am Teil stehen kann."""
    slanting_move_in_air: SlantingMove | None = None
    """Der erste, der nach den Schnitten davor über dem Werkstück liegt."""
    rounding_line: int | None = None
    """Ab diesem ``G64`` ohne ``P`` rundet LinuxCNC Ecken, so weit es will."""
    unsupported: Unsupported | None = None
    tool_table_line: int | None = None
    """Hier ändert das Programm Werkzeuglängen. Die Vorschau erfährt nicht, auf welchen Wert."""
    unset_parameter: ParameterUse | None = None
    """Den liest das Programm, ohne ihn je zu setzen. Gerechnet ist mit 0."""
    seconds: Seconds = field(default_factory=Seconds)

    def as_json(self) -> str:
        """Schreibe die Zusammenfassung für den Service."""
        return json.dumps(asdict(self))

    @classmethod
    def from_document(cls, document: dict[str, object]) -> Summary:
        """Lies, was :meth:`as_json` geschrieben hat."""
        extents = [Extent(**extent) for extent in document["extents"]]  # type: ignore[attr-defined]
        return cls(
            extents=(extents[0], extents[1], extents[2]),
            tools=_used_tools(document["tools"]),
            first_tool=document["first_tool"],  # type: ignore[arg-type]
            tool_changes=document["tool_changes"],  # type: ignore[arg-type]
            missing_tools=_used_tools(document["missing_tools"]),
            without_length=_used_tools(document["without_length"]),
            wrong_lengths=tuple(
                WrongLength(**wrong)
                for wrong in document["wrong_lengths"]  # type: ignore[attr-defined]
            ),
            sideways_offset=(
                SidewaysOffset(**document["sideways_offset"])  # type: ignore[arg-type]
                if document["sideways_offset"]
                else None
            ),
            uncompensated=_used_tools(document["uncompensated"]),
            low_start_line=document["low_start_line"],  # type: ignore[arg-type]
            low_start_line_after_a_stop=document["low_start_line_after_a_stop"],  # type: ignore[arg-type]
            whereabouts=Whereabouts.from_document(document["whereabouts"]),  # type: ignore[arg-type]
            cuts=Cuts.from_document(document["cuts"]) if document["cuts"] else None,  # type: ignore[arg-type]
            zero_from_start_line=document["zero_from_start_line"],  # type: ignore[arg-type]
            height_from_start_line=document["height_from_start_line"],  # type: ignore[arg-type]
            zeroed_otherwise=tuple(
                OtherZero(**other)
                for other in document["zeroed_otherwise"]  # type: ignore[attr-defined]
            ),
            lasting_shift=(
                LastingShift(**_with_tuples(document["lasting_shift"]))  # type: ignore[arg-type]
                if document["lasting_shift"]
                else None
            ),
            systems=tuple(
                SystemUse(**_with_tuples(use))
                for use in document["systems"]  # type: ignore[attr-defined]
            ),
            differences=tuple(document["differences"]),  # type: ignore[arg-type]
            probing_line=document["probing_line"],  # type: ignore[arg-type]
            tapping_line=document["tapping_line"],  # type: ignore[arg-type]
            tapping_cycle_line=document["tapping_cycle_line"],  # type: ignore[arg-type]
            spindle_off_from_start_line=document["spindle_off_from_start_line"],  # type: ignore[arg-type]
            spindle_off_lines=tuple(document["spindle_off_lines"]),  # type: ignore[arg-type]
            spindle_off_since=document["spindle_off_since"],  # type: ignore[arg-type]
            restores_spindle=document["restores_spindle"],  # type: ignore[arg-type]
            spindle_speed_line=document["spindle_speed_line"],  # type: ignore[arg-type]
            spindle_speed_feed_line=document["spindle_speed_feed_line"],  # type: ignore[arg-type]
            standing_spindle_line=document["standing_spindle_line"],  # type: ignore[arg-type]
            standing_from_start_line=document["standing_from_start_line"],  # type: ignore[arg-type]
            carried_speeds=tuple(
                SpindleSpeed(**speed)
                for speed in document["carried_speeds"]  # type: ignore[attr-defined]
            ),
            carried_from_start=_spindle_speed(document["carried_from_start"]),
            carried_direction_lines=tuple(document["carried_direction_lines"]),  # type: ignore[arg-type]
            slowest_speed=_spindle_speed(document["slowest_speed"]),
            fastest_speed=_spindle_speed(document["fastest_speed"]),
            turning_tools=_used_tools(document["turning_tools"]),
            feeding_tools=_used_tools(document["feeding_tools"]),
            lost_speed_line=document["lost_speed_line"],  # type: ignore[arg-type]
            orient_line=document["orient_line"],  # type: ignore[arg-type]
            reverse_line=document["reverse_line"],  # type: ignore[arg-type]
            synchronized_line=document["synchronized_line"],  # type: ignore[arg-type]
            surface_speed_line=document["surface_speed_line"],  # type: ignore[arg-type]
            slanting_move=_slanting_move(document["slanting_move"]),
            slanting_move_in_air=_slanting_move(document["slanting_move_in_air"]),
            rounding_line=document["rounding_line"],  # type: ignore[arg-type]
            unsupported=_unsupported(document["unsupported"]),
            tool_table_line=document["tool_table_line"],  # type: ignore[arg-type]
            unset_parameter=(
                ParameterUse(**document["unset_parameter"])  # type: ignore[arg-type]
                if document["unset_parameter"]
                else None
            ),
            seconds=Seconds(**document["seconds"]),  # type: ignore[arg-type]
        )


def _spindle_speed(document: object) -> SpindleSpeed | None:
    return SpindleSpeed(**document) if document else None  # type: ignore[arg-type]


def _unsupported(document: object) -> Unsupported | None:
    return Unsupported(**document) if document else None  # type: ignore[arg-type]


def _with_tuples(document: Mapping[str, Any]) -> dict[str, Any]:
    """JSON kennt nur Listen."""
    return {name: tuple(v) if isinstance(v, list) else v for name, v in document.items()}


def _used_tools(documents: object) -> tuple[UsedTool, ...]:
    return tuple(UsedTool(**document) for document in documents)  # type: ignore[attr-defined]
