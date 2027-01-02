"""Startprüfung: Passt das Programm zu Maschine, Werkzeugen und Nullpunkt? (ADR-0026)

Reine Rechnung. Woher Vorschau und Zustand kommen, weiß ``core.program_runner``.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal

from config.profile import AxisProfile, SpindleProfile
from core.configuration import LIMIT_MARGIN_MM
from core.preview.job import (
    Extent,
    OtherZero,
    ParameterUse,
    PreviewError,
    Seconds,
    SidewaysOffset,
    SlantingMove,
    Summary,
    UsedTool,
)
from core.preview.program_text import SpindleUse
from core.preview.spindle_watch import MOST_PLACES
from core.state_machine import AXES, COORDINATE_SYSTEMS, AxisName, RunMode
from core.texts import decimal_text, timestamp
from core.tool_data import (
    SAY_WHAT_IS_IN_IT,
    AbortedChange,
    ToolData,
    may_be_in,
    what_was_in,
)
from core.work_place import Area, Meeting, WorkPlace, WorkPlaces, Zero, in_the_program
from core.zero_history import Change
from core.zeroed_with import OtherLength

FindingCode = Literal[
    "travel_exceeded",
    "tool_missing",
    "unsafe_code",
    "unsupported_code",
    "spindle_unable",
    "probe_in_spindle",
    "tool_length_zero",
    "tool_length_mismatch",
    "tool_length_unused",
    "tool_data_differs",
    "tool_length_changed",
    "tool_table_changed",
    "tool_change_aborted",
    "low_start",
    "zero_from_position",
    "slanting_move",
    "slanting_move_in_air",
    "wcs_changed",
    "shift_active",
    "shift_ignored",
    "shift_changed",
    "origin_changed",
    "commissioning_open",
    "probing",
    "tapping",
    "tapping_cycle",
    "spindle_off",
    "spindle_speed_unset",
    "spindle_speed_limited",
    "unset_parameter",
    "preview_failed",
    "corners_rounded",
    "depends_on_start",
]
FindingSeverity = Literal["block", "confirm", "note"]

# Diese Befunde kann der Bediener bestätigen, die nächsten sind Hinweise. Alle anderen sperren.
_TO_CONFIRM: Final[frozenset[FindingCode]] = frozenset(
    {
        "tool_length_zero",
        "tool_length_mismatch",
        "tool_length_unused",
        "tool_data_differs",
        "tool_length_changed",
        "tool_table_changed",
        "tool_change_aborted",
        "low_start",
        "zero_from_position",
        "slanting_move",
        "wcs_changed",
        "shift_changed",
        "origin_changed",
        "commissioning_open",
        "probing",
        "tapping",
        "tapping_cycle",
        "spindle_off",
        "spindle_speed_unset",
        "spindle_speed_limited",
        "unset_parameter",
        "preview_failed",
    }
)
_ONLY_TO_READ: Final[frozenset[FindingCode]] = frozenset(
    {"slanting_move_in_air", "corners_rounded", "shift_ignored"}
)
# Das zählt nur, wenn Z wirklich hinabfährt und etwas schneidet. Im Probelauf tut es das nicht.
_ONLY_WHILE_CUTTING: Final[frozenset[FindingCode]] = frozenset(
    {
        "tool_length_zero",
        "tool_length_mismatch",
        "tool_length_unused",
        "tool_data_differs",
        "tool_length_changed",
        "tool_change_aborted",
        "low_start",
        "slanting_move",
        "slanting_move_in_air",
        "tapping",
        "tapping_cycle",
        "spindle_off",
        "spindle_speed_unset",
        "spindle_speed_limited",
        "corners_rounded",
    }
)
_ORDER: Final[tuple[FindingSeverity, ...]] = ("block", "confirm", "note")
# Damit steht nicht fest, wohin die Achsen wirklich fahren.
_RANGE_UNKNOWN: Final[frozenset[FindingCode]] = frozenset(
    {"tool_table_changed", "probing", "tapping", "unset_parameter", "preview_failed"}
)
_UNSUPPORTED: Final[Mapping[str, str]] = {
    "tool_number": (
        "M61 nennt ein anderes Werkzeug, ohne es zu wechseln. Im Programm ist das gesperrt, weil "
        "seine Länge dann ungeprüft bleibt. Als MDI-Zeile ist es möglich."
    ),
    "repeat": (
        "M99 lässt das Programm von vorn beginnen, ohne Ende. Geprüft ist nur der erste Durchlauf."
    ),
    "user_code": "Eigene Befehle M100 bis M199 gibt es an dieser Maschine nicht.",
    "tool_change": (
        "Zu diesem M6 fehlt ein T. LinuxCNC verlangt vor jedem Wechsel ein neues, sonst ist offen, "
        "welches Werkzeug kommt."
    ),
    "lost_move": (
        "Eine Bewegung im selben Satz wie M6 oder M66 führt LinuxCNC nicht aus. Sie gehört in "
        "einen eigenen Satz."
    ),
    "tool_table_reload": (
        "G10 L0 lädt die Werkzeugtabelle neu, und LinuxCNC lässt dabei Bewegungen aus, die noch "
        "ausstehen. Im Programm ist das gesperrt."
    ),
    "computed_code": (
        "Welcher Befehl hier steht, wird erst berechnet. Was er bewirkt, lässt sich nicht prüfen."
    ),
    "counted_call": (
        "M98 mit L zählt LinuxCNC nach einem Stopp falsch weiter und wiederholt zu oft oder zu "
        "selten. Bitte eine Schleife (o… repeat) benutzen oder den Aufruf mehrmals schreiben."
    ),
    "several_turns": (
        "Bei G64 mit P lässt LinuxCNC volle Umdrehungen eines Bogens aus und fährt geradeaus zum "
        "Ende. Bitte jede Umdrehung einzeln schreiben oder davor auf G61 umschalten."
    ),
    "lost_circle": (
        "Diesen vollen Kreis lässt LinuxCNC je nach Rundung aus, weil seit der letzten Geraden "
        "schon ein Halbkreis kam. Bitte als zwei Halbkreise schreiben. Im CAM hilft: Bögen bis "
        "höchstens 180°."
    ),
    "compensated_circle": (
        "Mit Radiuskorrektur (G41, G42) lässt LinuxCNC diesen vollen Kreis aus, weil der Weg davor "
        "nicht genau an seinem Anfang ankommt. Eine Helix wird dabei zum Stich. Bitte als zwei "
        "Halbkreise schreiben."
    ),
    "open_compensation": (
        "Das Programm endet mit % und eingeschalteter Radiuskorrektur (G41, G42). LinuxCNC lässt "
        "dann die letzten Bewegungen aus. Bitte G40 und M30 davor schreiben."
    ),
    "spline": (
        "Splines (G5, G5.1, G5.2) fährt LinuxCNC anders als programmiert oder lässt sie aus. Bitte "
        "als Bögen oder kurze Geraden ausgeben lassen."
    ),
    "turning_cycle": "G70 bis G72 sind Zyklen zum Drehen. An einer Fräse gibt es sie nicht.",
    "unfinished_cycle": (
        "Die Bohrzyklen G87 und G88 sind in LinuxCNC nicht fertig. G88 hält in der Tiefe an, und "
        "von dort führe das Programm seitwärts weiter. Statt G88 gehen G85 und G89. Senken von "
        "unten (G87) bitte als einzelne Wege schreiben."
    ),
    "no_end": (
        "Hier endet die Datei ohne M2, M30 oder %. LinuxCNC führe alles und bräche dann mit einem "
        "Fehler ab."
    ),
}
BRAKE_STAYS_ON: Final = (
    "M53 P0 ist gesperrt. Fällt die Steuerung aus, bremst der Echtzeitteil die Achsen über den "
    "Eingang, den diese Zeile abschaltet."
)
SPINDLE_WOULD_STAND: Final = (
    "Hier fährt das Programm im Vorschub, und die Spindel soll mit S0 laufen. Sie bliebe stehen."
)
SPINDLE_FOLLOWS_X: Final = (
    "G96 rechnet die Drehzahl aus dem Abstand zu X0, wie es Drehmaschinen brauchen. Beim Fräsen "
    "wäre sie einmal viel zu klein und einmal viel zu groß. Bitte G97 nehmen und S in U/min nennen."
)
SPINDLE_NEVER_ORIENTS: Final = (
    "M19 dreht die Spindel an eine feste Stelle. Dafür bräuchte sie einen Drehgeber, und den kennt "
    "das Profil nicht. Sie bliebe nur stehen, und das Programm führe weiter."
)
SPINDLE_NEVER_REVERSES: Final = (
    "Hier soll die Spindel links herum laufen (M4). Das Profil nennt dafür keinen Ausgang "
    "(spindle.reverse), sie bliebe stehen."
)
SPINDLE_STANDS_IN_A_DRY_RUN: Final = (
    "Hier fährt die Achse im Takt der Spindel (G33, G33.1, G76 oder G95). Im Probelauf steht die "
    "Spindel, und die Achse wartete ohne Ende auf sie."
)
SPINDLE_COUNTS_NO_TURNS: Final = (
    "Hier fährt die Achse im Takt der Spindel (G33, G33.1, G76 oder G95). Dafür müsste LinuxCNC "
    "ihre Umdrehungen zählen, und einen Drehgeber kennt das Profil nicht. Die Achse bliebe stehen."
)
_PROBES: Final = (
    "Das Programm tastet an. Wohin es danach fährt, hängt vom Messwert ab und ist nicht geprüft."
)
# Ergebnisse von G38 und M66. In der Vorschau steht dort das Ende des Suchwegs oder ein alter Wert.
_MEASURED: Final = re.compile(r"#(?:50(?:6\d|70)|5399)")
_NO_LENGTH: Final = (
    "Werkzeug T{tool} hat in der Werkzeugtabelle die Länge 0. Ist Z mit einem anderen Werkzeug auf "
    "0 gesetzt, fährt es um den Unterschied zu tief oder zu hoch."
)
# LinuxCNC rechnet beim Umrechnen in Zoll und zurück auf weniger genau.
_ROUNDING_MM: Final = 1e-6
_SAME_MM: Final = 0.001
_INTERRUPTED: Final = "Der letzte Lauf ist abgebrochen, und Z war seither nicht ganz oben."
_MAYBE_STUCK: Final = (
    "Steckt der Fräser noch im Werkstück, oder ragt es höher auf, als dieses Programm annimmt, "
    "fährt er hinein."
)
_GO_UP: Final = "Dann abbrechen, Z nach oben fahren und neu prüfen."
_GO_TO_THE_TOP: Final = "Dann abbrechen, Z ganz nach oben fahren und neu prüfen."
_GO_OVER_THIS_PART: Final = (
    "Dann abbrechen, Z ganz nach oben und dort X und Y über das Teil dieses Programms fahren und "
    "neu prüfen."
)
_APPROACH_SAFELY: Final = (
    "Dann „Sicher anfahren“ wählen: Z fährt ganz nach oben, danach fahren X und Y über das Teil "
    "dieses Programms."
)
_GO_AROUND: Final = (
    "Dann abbrechen, Z ganz nach oben fahren, das Werkzeug von Hand außen um das höhere Teil herum "
    "über das Teil dieses Programms fahren und neu prüfen. Darüber hinweg geht es nicht: Selbst "
    "ganz oben reicht es noch hinein."
)
_TAKE_A_SHORTER_ONE: Final = (
    "Dann abbrechen, zuerst ein kürzeres Werkzeug einsetzen und neu prüfen: Dieses reicht selbst "
    "ganz oben noch in das Teil hinein, an dem dieses Programm fräst."
)
_BEGIN_THERE_BY_HAND: Final = (
    "Dann abbrechen, das Werkzeug nach oben und danach von Hand dorthin fahren, wo es beginnen "
    "soll, und neu prüfen. Dieses Programm zählt von dort aus, wo das Werkzeug beim Start steht."
)
_LIFT_IN_THE_PROGRAM: Final = (
    "Dann abbrechen und im Programm vor dieser Fahrt mit G53 G0 Z0 ganz nach oben fahren oder im "
    "CAM eine größere Sicherheitshöhe einstellen."
)
_NOBODY_KNOWS_THE_TABLE: Final = (
    "Der Service weiß nicht, was auf dem Tisch steht, etwa nach einem Update, einem Stromausfall "
    "oder sehr vielen Teilen. Dieses Programm fährt nicht zuerst ganz oben über sein eigenes Teil. "
    "Steht auf dem Weg dorthin etwas Höheres, fährt es hinein."
)
_AFTER_THIS_HE_KNOWS: Final = (
    "Er fragt das nur einmal. Danach kennt er nur, woran seither gefräst oder genullt wird."
)


@dataclass(frozen=True)
class Finding:
    """Ein Befund. Der Text geht an den Bediener."""

    code: FindingCode
    message: str
    line: int | None = None

    @property
    def severity(self) -> FindingSeverity:
        """Nenne, was er für den Start bedeutet."""
        if self.code in _TO_CONFIRM:
            return "confirm"
        return "note" if self.code in _ONLY_TO_READ else "block"

    @property
    def blocks(self) -> bool:
        """Melde, ob er den Start sperrt."""
        return self.severity == "block"

    @property
    def text(self) -> str:
        """Nenne ihn mit seiner Zeile, für eine Meldung ohne den Startdialog."""
        return self.message if self.line is None else f"Zeile {self.line}: {self.message}"

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``program.schema.json``."""
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "line": self.line,
        }


@dataclass(frozen=True)
class Origin:
    """Der Nullpunkt, mit dem das Programm beginnt."""

    wcs: str
    position: Mapping[str, float]
    rotation_deg: float
    last_change: Change | None

    def in_the_program(self, x_mm: float, y_mm: float) -> tuple[float, float]:
        """Rechne eine Stelle der Maschine so um, wie sie im Programm stünde."""
        x, y, z = (self.position[axis] for axis in AXES)
        return in_the_program((x, y, z, self.rotation_deg), x_mm, y_mm)

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``program.schema.json``."""
        return {
            "wcs": self.wcs,
            "position": dict(self.position),
            "rotation_deg": self.rotation_deg,
            "changed_at": None if self.last_change is None else timestamp(self.last_change.at),
            "changed_by": None
            if self.last_change is None
            else self.last_change.cause.as_document(),
        }


WayOut = Literal["approach", "by_hand", "around", "shorter", "drive"]
"""„Sicher anfahren“, von Hand dorthin fahren, wo es beginnen soll, außen um ein Teil herum, das bis
zu ganz oben hinaufreicht, mit einem kürzeren Werkzeug, weil das eigene das tut, oder einfach nach
oben."""

_ADVICE: Final[Mapping[WayOut, str]] = {
    "approach": _APPROACH_SAFELY,
    "by_hand": _BEGIN_THERE_BY_HAND,
    "around": _GO_AROUND,
    "shorter": _TAKE_A_SHORTER_ONE,
}


@dataclass(frozen=True)
class Situation:
    """Womit das Programm begänne."""

    mode: RunMode = "normal"
    """So soll es laufen. Im Probelauf steht Z, und niemand fräst. Was nur dafür zählt, fragt erst
    der echte Start."""
    about_the_beginning: Finding | None = None
    """Warum es in dieser Laufart nicht geht, siehe :mod:`core.run_beginning`."""
    about_zero_points: tuple[Finding, ...] = ()
    """Was gilt anders, als der Bediener es kennt, und kommt es darauf an? Siehe
    :mod:`core.zero_questions`."""
    stored_tools: Mapping[int, ToolData] = field(default_factory=dict)
    """So stehen die Werkzeuge in der Tabelle, die der Bediener sieht."""
    in_spindle: int = 0
    """Dieses Werkzeug steckt laut Steuerung, 0 für keines."""
    last_tools: tuple[int, ...] = ()
    """Eines davon steckte vor dem Neustart. Seither hat noch niemand gesagt, was jetzt steckt."""
    maybe_in: tuple[int, ...] = ()
    """Auch das kann dann noch stecken, siehe ``Notes.maybe_in``."""
    aborted: AbortedChange | None = None
    run_interrupted: bool = False
    """Der letzte Lauf endete, bevor sein Programm zu Ende war, und Z war seither nicht oben."""
    shortened: tuple[OtherLength, ...] = ()
    """Damit ist Z in den Nullpunktsystemen genullt, die es benutzt, und jetzt ist es kürzer."""
    meetings: tuple[Meeting, ...] = ()
    """Hier fährt es tiefer an einem anderen Teil vorbei, als dort Luft war, oder niemand weiß, was
    dort steht."""
    spindle: SpindleProfile = field(default_factory=lambda: SpindleProfile(0.0, 24000.0))
    rpm_word: float = 0.0
    """Diese Drehzahl gilt, solange das Programm keine nennt."""
    spindle_is_on: bool = False
    """Jemand hat sie in MDI eingeschaltet. Bis das Programm sie selbst schaltet, läuft sie."""
    asks_of_the_spindle: SpindleUse = field(default_factory=SpindleUse)
    """Was ein Programm ohne Vorschau von ihr verlangt. Sonst sagt es die Vorschau."""
    probe_tool: int | None = None
    """Dieses Werkzeug ist der Taster (ADR-0031)."""
    brake_line: int | None = None
    """Hier schaltet das Programm mit ``M53 P0`` die geregelte Bremse der Freigabekette ab."""
    missing_proofs: tuple[str, ...] = ()
    """Auf diesen Seiten der Inbetriebnahme fehlt noch etwas (ADR-0042)."""
    way_out: WayOut = "drive"
    """Das hilft, wenn das Werkzeug für den Beginn zu tief steht."""

    @property
    def may_hold_the_probe(self) -> bool:
        """Melde, ob der Taster beim Start steckt oder stecken kann."""
        before = (*self.last_tools, *self.maybe_in)
        return may_be_in(self.probe_tool, self.in_spindle, self.aborted, before)


@dataclass(frozen=True)
class ProgramCheck:
    """Ergebnis einer Startprüfung. Es gilt nur für ``revision``."""

    program: str
    revision: int
    """Stand des Maschinenprozesses, bei dem die Prüfung begann."""
    findings: tuple[Finding, ...]
    origin: Origin
    axes: Mapping[AxisName, AxisProfile]
    extents: tuple[Extent, Extent, Extent] | None = None
    tools: tuple[tuple[int, float | None], ...] = ()
    tool_changes: int | None = None
    seconds: float | None = None
    mode: RunMode = "normal"
    first_cut: tuple[float, float] | None = None
    """Hier schneidet es zum ersten Mal, in X und Y des Nullpunkts aus ``origin``."""
    other_parts: tuple[OtherPart, ...] = ()
    """Was außer dem Teil an seinem Nullpunkt noch auf dem Tisch stehen soll, das neueste zuerst.
    Leer, wenn kein Befund von einem davon handelt."""
    check_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def blocking(self) -> Finding | None:
        """Nenne einen Befund, der den Start sperrt."""
        return next((finding for finding in self.findings if finding.blocks), None)

    def unconfirmed(self, confirmed: Sequence[str]) -> Finding | None:
        """Nenne einen Befund, der noch bestätigt werden muss."""
        return next(
            (
                finding
                for finding in self.findings
                if finding.severity == "confirm" and finding.code not in confirmed
            ),
            None,
        )

    @property
    def checked_range(self) -> dict[str, dict[str, float]] | None:
        """Nenne den Bereich, den die Achsen nicht verlassen, ``None``, wenn er nicht feststeht."""
        if self.extents is None or any(f.code in _RANGE_UNKNOWN for f in self.findings):
            return None
        return {
            "min": {axis: e.min_mm for axis, e in zip(AXES, self.extents, strict=True)},
            "max": {axis: e.max_mm for axis, e in zip(AXES, self.extents, strict=True)},
        }

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``program.schema.json``."""
        return {
            "check_id": self.check_id,
            "program": self.program,
            "mode": self.mode,
            "first_cut": None
            if self.first_cut is None
            else {"x_mm": round(self.first_cut[0], 4), "y_mm": round(self.first_cut[1], 4)},
            "findings": [finding.as_document() for finding in self.findings],
            "other_parts": self._other_parts(),
            "axes": self._ranges(),
            "tools": [{"tool": number, "length_mm": length} for number, length in self.tools],
            "origin": self.origin.as_document(),
            "tool_changes": self.tool_changes,
            "estimated_seconds": self.seconds,
        }

    def _other_parts(self) -> list[dict[str, object]]:
        """Nenne jedes mit dem Bereich, in dem ein Bediener nachsehen muss.

        SAFETY: Many call every part „1001.nc“ and always take G54. By the name alone nobody could
        tell which of them is gone.
        """
        return [
            {
                "number": number,
                "program": None if part.place.program is None else part.place.program.name,
                "wcs": COORDINATE_SYSTEMS[part.place.system - 1],
                "region": self._on_the_table(part.place.region),
                "may_be_own": part.may_be_own,
            }
            for number, part in enumerate(self.other_parts, start=1)
        ]

    def _on_the_table(self, region: Area) -> dict[str, dict[str, float]]:
        """Nenne den Bereich, soweit dort eine Achse hinkommt."""
        return {
            axis: {
                name: round(min(max(end, travel.travel_min_mm), travel.travel_max_mm), 1)
                for name, end in zip(("min_mm", "max_mm"), ends, strict=True)
            }
            for axis, travel, ends in (
                ("x", self.axes["x"], region.x),
                ("y", self.axes["y"], region.y),
            )
        }

    def _ranges(self) -> dict[str, object] | None:
        if self.extents is None:
            return None
        return {
            axis: {
                "min_mm": round(extent.min_mm, 4),
                "max_mm": round(extent.max_mm, 4),
                "travel_min_mm": self.axes[axis].travel_min_mm,
                "travel_max_mm": self.axes[axis].travel_max_mm,
            }
            for axis, extent in zip(AXES, self.extents, strict=True)
        }


def find_problems(
    preview: Summary | PreviewError,
    unsafe: tuple[int, str] | None,
    axes: Mapping[AxisName, AxisProfile],
    tools: Mapping[int, ToolData],
    situation: Situation,
) -> tuple[Finding, ...]:
    """Prüfe eine Vorschau vom jetzigen Stand aus. Sperrende Befunde zuerst, Hinweise zuletzt."""
    findings: list[Finding] = []
    if situation.brake_line is not None:
        findings.append(Finding("unsupported_code", BRAKE_STAYS_ON, situation.brake_line))
    if unsafe is not None:
        line, reason = unsafe
        findings.append(Finding("unsafe_code", f"Diese Zeile ist gesperrt. {reason}", line))
    elif isinstance(preview, PreviewError):
        findings.append(_without_preview(preview, situation))
        findings.extend(_unsupported(preview))
        findings.extend(_beyond_the_spindle(situation.asks_of_the_spindle, situation))
        findings.extend(_missing(preview.missing_tools))
        if situation.run_interrupted:
            # SAFETY: Without a preview nobody asked, and the cutter was still in the workpiece.
            says = f"{_INTERRUPTED} {_MAYBE_STUCK} {_GO_TO_THE_TOP}"
            findings.append(Finding("low_start", says))
    else:
        findings.extend(_unsupported(preview))
        findings.extend(_beyond_the_spindle(preview, situation))
        findings.extend(_with_the_probe(preview, situation))
        findings.extend(_travel(preview.extents, axes, situation.mode))
        findings.extend(_missing(_missing_tools(preview, tools)))
        findings.extend(_lengths(preview, tools, situation.in_spindle, situation.last_tools))
        if preview.tool_table_line is not None:
            findings.append(
                Finding(
                    "tool_table_changed",
                    "Das Programm ändert die Werkzeugtabelle. Mit welchen Längen es danach fährt, "
                    "ist nicht geprüft.",
                    preview.tool_table_line,
                )
            )
        findings.extend(_low_start(preview, situation))
        if preview.zero_from_start_line is not None:
            findings.append(
                Finding(
                    "zero_from_position",
                    "Das Programm legt hier seinen Nullpunkt dorthin, wo die Maschine beim Start "
                    "steht (G92 oder G10 L20). Steht sie nicht genau dort, etwa nach einem Stopp, "
                    "fährt es an der falschen Stelle und in der falschen Tiefe.",
                    preview.zero_from_start_line,
                )
            )
        if preview.slanting_move is not None:
            findings.append(_slanting(preview.slanting_move))
        if preview.slanting_move_in_air is not None:
            findings.append(_slanting_in_air(preview.slanting_move_in_air))
        if preview.probing_line is not None and situation.mode != "z_locked":
            findings.append(Finding("probing", _PROBES, preview.probing_line))
        if preview.tapping_line is not None:
            findings.append(
                Finding(
                    "tapping",
                    "Gewindebohren (G33.1): Beim Umkehren läuft die Spindel nach. Die Achse fährt "
                    "deshalb etwas tiefer als programmiert.",
                    preview.tapping_line,
                )
            )
        if preview.tapping_cycle_line is not None:
            findings.append(
                Finding(
                    "tapping_cycle",
                    "Gewindebohren mit G74 oder G84: LinuxCNC kehrt die Spindel um, ohne die Achse "
                    "daran zu koppeln. Das geht nur mit einem Ausgleichsfutter, sonst bricht der "
                    "Bohrer. Der Regler für den Vorschub wirkt dabei nicht.",
                    preview.tapping_cycle_line,
                )
            )
        findings.extend(_speeds(preview, situation))
        if preview.unset_parameter is not None:
            findings.append(_unset(preview.unset_parameter))
        if preview.rounding_line is not None:
            findings.append(
                Finding(
                    "corners_rounded",
                    "Ab hier gilt keine Bahntoleranz (G64 ohne P). LinuxCNC rundet Ecken dann "
                    "umso weiter, je schneller es fährt, auch um mehr als 1 mm. Die Vorschau zeigt "
                    "sie scharf. Genau fährt es mit G64 P0.05.",
                    preview.rounding_line,
                )
            )
    findings.extend(_changed_tools(preview, tools, situation.stored_tools))
    findings.extend(map(_zeroed_with_a_longer_one, situation.shortened))
    if situation.aborted is not None:
        findings.extend(_doubtful_tool(preview, situation.aborted))
    if situation.mode != "normal" and all(one.code != "probe_in_spindle" for one in findings):
        findings.extend(_with_the_probe_on_the_way(situation))
    if situation.mode == "z_locked":
        findings = [finding for finding in findings if finding.code not in _ONLY_WHILE_CUTTING]
        findings.extend(_nobody_can_name_it_again(situation.in_spindle, tools))
        if isinstance(preview, Summary) and preview.sideways_offset is not None:
            findings.append(_pushed_sideways(preview.sideways_offset))  # Das betrifft X und Y.
    findings.extend(_at_the_very_top(situation))
    if situation.about_the_beginning is not None:
        findings.append(situation.about_the_beginning)
    findings.extend(situation.about_zero_points)
    if situation.missing_proofs:
        # SAFETY: Whether an axis goes where the preview shows her, and as far, hangs on exactly
        # these. Nobody has seen it yet.
        missing = ", ".join(situation.missing_proofs)
        text = (
            f"Die Inbetriebnahme ist nicht fertig. Es fehlt: {missing}. Ob die Achsen wirklich so "
            "fahren wie in der Vorschau, hat damit noch niemand gesehen."
        )
        findings.append(Finding("commissioning_open", text))
    return tuple(sorted(findings, key=lambda finding: _ORDER.index(finding.severity)))


def _unsupported(preview: Summary | PreviewError) -> Iterator[Finding]:
    found = preview.unsupported
    if found is not None:
        yield Finding("unsupported_code", _UNSUPPORTED[found.kind], found.line)


def _with_the_probe(preview: Summary, situation: Situation) -> Iterator[Finding]:
    """Sperre ein Programm, das die Spindel mit dem Taster darin dreht oder mit ihm fräst.

    SAFETY: She would tear off probe and cable. Many programs for a single tool have no M6 at all,
    and they turn whatever is in. The realtime part holds her back, but only in the middle of it.
    And with a spindle that has a switch of its own there is no M3 either. Such a program drove the
    probe into the part like a cutter, and the only question was the usual one (B-363).
    """
    probe, told = situation.probe_tool, set[int]()
    for tool, turns in (
        *((tool, True) for tool in preview.turning_tools),
        *((tool, False) for tool in preview.feeding_tools),
    ):
        does = "dreht sich die Spindel" if turns else "fährt das Programm im Vorschub"
        if tool.number in told:
            continue
        told.add(tool.number)
        if tool.number == probe:
            harm = "Das risse ihn und sein Kabel ab." if turns else "Es tastet mit ihm nichts an."
            yield Finding(
                "probe_in_spindle",
                f"Hier {does}, mit T{probe}, dem Taster. {harm} Vorher muss ein Fräser hinein.",
                tool.line,
            )
        elif tool.number == situation.in_spindle and situation.may_hold_the_probe:
            yield Finding(
                "probe_in_spindle",
                f"Hier {does}, und vielleicht steckt noch T{probe}, der Taster. Bitte "
                f"{SAY_WHAT_IS_IN_IT}.",
                tool.line,
            )


def _with_the_probe_on_the_way(situation: Situation) -> Iterator[Finding]:
    """Sperre Probelauf und „Sicher anfahren“, solange der Taster steckt oder stecken kann.

    SAFETY: Even if the program begins with the cutter. In a dry run nobody changes tools, and the
    way to the first cut comes before the first change. X and Y went past every clamp as fast as
    always, and the probe with them. It may not even be jogged like that (B-390).
    """
    if not situation.may_hold_the_probe:
        return
    probe = situation.probe_tool
    danger = (
        "Im Probelauf wechselt niemand, und X und Y führen mit ihm so schnell wie sonst."
        if situation.mode == "z_locked"
        else "Bei „Sicher anfahren“ führen X und Y im Eilgang mit ihm über den Tisch, bevor das "
        "Programm ein Werkzeug verlangt."
    )
    if situation.in_spindle == probe:
        text = f"In der Spindel steckt T{probe}, der Taster. {danger} Vorher muss er heraus."
    else:
        text = f"In der Spindel steckt vielleicht noch T{probe}, der Taster. {danger} Bitte "
        text += f"{SAY_WHAT_IS_IN_IT}."
    yield Finding("probe_in_spindle", text)


def _beyond_the_spindle(preview: Summary | SpindleUse, situation: Situation) -> Iterator[Finding]:
    """Finde, was die Spindel laut Profil nicht kann.

    SAFETY: LinuxCNC takes both and says nothing. The spindle stands still, and the feed waits for
    it without an end, perhaps in the middle of the workpiece.
    """
    if not situation.spindle.can_reverse:
        if preview.reverse_line is not None:
            yield Finding("spindle_unable", SPINDLE_NEVER_REVERSES, preview.reverse_line)
        if preview.tapping_cycle_line is not None:
            yield Finding(
                "spindle_unable",
                "Gewindebohren (G74, G84) kehrt die Spindel um. Das Profil nennt dafür keinen "
                "Ausgang (spindle.reverse).",
                preview.tapping_cycle_line,
            )
    if preview.synchronized_line is not None:
        if situation.mode == "z_locked":
            yield Finding("spindle_unable", SPINDLE_STANDS_IN_A_DRY_RUN, preview.synchronized_line)
        elif not situation.spindle.counts_turns:
            yield Finding("spindle_unable", SPINDLE_COUNTS_NO_TURNS, preview.synchronized_line)
    if preview.surface_speed_line is not None:
        yield Finding("spindle_unable", SPINDLE_FOLLOWS_X, preview.surface_speed_line)
    if preview.orient_line is not None:
        yield Finding("spindle_unable", SPINDLE_NEVER_ORIENTS, preview.orient_line)


def _speeds(preview: Summary, situation: Situation) -> Iterator[Finding]:
    """Finde Drehzahlen, die fehlen oder die es an dieser Spindel nicht gibt.

    SAFETY: LinuxCNC says nothing about any of it. A small drill at the highest speed or a cutter in
    a spindle that stands breaks.
    """
    spindle = situation.spindle
    if preview.standing_spindle_line is not None:
        yield Finding("spindle_unable", SPINDLE_WOULD_STAND, preview.standing_spindle_line)
    elif preview.standing_from_start_line is not None and situation.spindle_is_on:
        # Jemand hat sie von Hand eingeschaltet, und ein S0 im Programm hält sie an.
        yield Finding("spindle_unable", SPINDLE_WOULD_STAND, preview.standing_from_start_line)
    if preview.spindle_off_from_start_line is not None and not situation.spindle_is_on:
        yield Finding(
            "spindle_off",
            "Ab hier fährt das Programm im Vorschub, bevor es die Spindel einschaltet, und "
            "zurzeit steht sie. Im Teil bräche ein Fräser ab. Bestätigen nur, wenn es bis zum "
            "ersten M3 oder M4 durch die Luft geht, jemand die Spindel von Hand einschaltet oder "
            "das Werkzeug keine braucht.",
            preview.spindle_off_from_start_line,
        )
    if preview.spindle_off_lines:
        first, *others = preview.spindle_off_lines
        since = preview.spindle_off_since
        # In einer Schleife steht das M5 oft erst weiter unten. Ohne seine Zeile sähe das wie ein
        # Fehlalarm aus.
        stopped = (
            "Am Ende eines Unterprogramms hat M73 sie ausgeschaltet."
            if since is None
            else f"Ausgeschaltet hat es sie zuletzt in Zeile {since}, mit M5, M6 oder M72."
        )
        if situation.spindle_is_on and preview.restores_spindle:
            stopped += (
                " Oder sie dreht so weiter, wie sie jetzt von Hand eingeschaltet ist: Auch das "
                "holen M72 und M73 zurück."
            )
        yield Finding(
            "spindle_off",
            f"Ab hier fährt das Programm im Vorschub, und die Spindel steht. {stopped} Im Teil "
            "bräche ein Fräser ab. Bestätigen nur, wenn es bis zum nächsten M3 oder M4 durch die "
            f"Luft geht oder das Werkzeug keine Spindel braucht.{_also_from(others)}",
            first,
        )
    yield from _unnamed_speeds(preview, situation)
    if preview.lost_speed_line is not None and spindle.has_speeds:
        yield Finding(
            "spindle_speed_limited",
            "Welche Drehzahl hier gilt, rechnet erst LinuxCNC aus, und gleich danach war sie nicht "
            "mehr zu erkennen, etwa weil M72 oder M73 die alte zurückholt. Ob diese Spindel sie "
            "hat, ist deshalb nicht geprüft. LinuxCNC nähme sonst still die nächste. Besser das S "
            "in eine eigene Zeile davor schreiben und neu laden.",
            preview.lost_speed_line,
        )
    slowest, fastest = preview.slowest_speed, preview.fastest_speed
    if slowest is None or fastest is None:
        return
    if spindle.output == "on_off":
        if slowest.rpm == fastest.rpm == spindle.rpm_max:
            return
        wanted = _rpm(fastest.rpm)
        if slowest.rpm != fastest.rpm:
            wanted = f"{slowest.rpm:.0f} bis {wanted}"
        yield Finding(
            "spindle_speed_limited",
            f"Das Programm verlangt {wanted}. Diese Spindel lässt sich nur ein- und ausschalten. "
            "Bitte nachsehen, welche Drehzahl an ihr eingestellt ist.",
            min(slowest.line, fastest.line),
        )
        return
    is_a_slip = looks_like_thousands(slowest.rpm, spindle)
    if is_a_slip:
        yield Finding("spindle_speed_limited", in_thousands(slowest.rpm), slowest.line)
    limited = (
        (slowest, "Langsamer", spindle.rpm_min, slowest.rpm < spindle.rpm_min and not is_a_slip),
        (fastest, "Schneller", spindle.rpm_max, fastest.rpm > spindle.rpm_max),
    )
    for speed, beyond, limit, is_limited in limited:
        if is_limited:
            yield Finding(
                "spindle_speed_limited",
                f"Das Programm verlangt {_rpm(speed.rpm)}. {beyond} als {_rpm(limit)} läuft diese "
                "Spindel laut Profil nicht. LinuxCNC nimmt dann diese Drehzahl und sagt nichts.",
                speed.line,
            )


def looks_like_thousands(rpm: float, spindle: SpindleProfile) -> bool:
    """Melde, ob in einer Drehzahl wohl ein Punkt die Tausender trennen sollte.

    SAFETY: „S12.000“ is 12 rpm for LinuxCNC. With no smallest speed in the profile nobody asked,
    and the cutter breaks at the first feed (B-283). „S30.000“ even means one that this spindle does
    not have (B-287). None turns four hundred times slower than it can and still cuts.
    """
    return 0.0 < abs(rpm) <= spindle.rpm_max / 400.0


def in_thousands(rpm: float) -> str:
    """Sage dazu, was LinuxCNC liest und was wohl gemeint ist. Auf dem Schirm sind zuerst nur gut
    50 Zeichen davon zu sehen."""
    rpm = abs(rpm)
    return (
        f"S{rpm:.3f} sind für LinuxCNC {rpm:g} U/min, nicht {rpm * 1000:.0f}. Ein Punkt trennt "
        "keine Tausender, und so langsam fräst diese Spindel nicht."
    )


def _unnamed_speeds(preview: Summary, situation: Situation) -> Iterator[Finding]:
    """Finde ``M3`` und ``M4`` ohne eigene Drehzahl, und was für ein anderes Werkzeug galt.

    SAFETY: The big cutter would turn as fast as the small one before it, or backwards.
    """
    begins = "Das Programm schaltet die Spindel ein, ohne eine Drehzahl (S) zu nennen"
    if situation.rpm_word == 0.0 and preview.spindle_speed_feed_line is not None:
        # Kommt das S noch vor dem ersten Vorschub, dreht sie bis dahin nur noch nicht.
        yield Finding(
            "spindle_unable",
            f"{begins}, und zurzeit gilt keine. Sie bliebe stehen. Bitte im Programm ergänzen.",
            preview.spindle_speed_feed_line,
        )
    if preview.carried_direction_lines and preview.reverse_line is not None:
        # Ohne ein M4 dreht sie ohnehin immer rechts herum.
        line, *lines = preview.carried_direction_lines
        yield Finding(
            "spindle_speed_unset",
            "Ab hier dreht die Spindel in der Richtung (M3 oder M4), die das Programm vor dem "
            "letzten Werkzeugwechsel verlangt hat: M72 oder M73 holt sie zurück. Falsch herum "
            f"bräche ein Fräser ab.{_also_from(lines)}",
            line,
        )
    if situation.spindle.output == "on_off":
        return  # Dort ändert das S nichts. Es gilt, was an der Spindel eingestellt ist.
    carried = [*preview.carried_speeds]
    if preview.carried_from_start is not None and situation.spindle_is_on:
        carried.insert(0, preview.carried_from_start)
    if carried:
        first, *others = carried
        yield Finding(
            "spindle_speed_unset",
            f"Ab hier dreht die Spindel mit {_rpm(first.rpm)}. Diese Drehzahl (S) hat das Programm "
            "vor dem letzten Werkzeugwechsel genannt: Für das neue Werkzeug fehlt eine, oder M72 "
            f"oder M73 holt die alte zurück.{_also_from([other.line for other in others])}",
            first.line,
        )
    if situation.rpm_word != 0.0 and preview.spindle_speed_line is not None:
        yield Finding(
            "spindle_speed_unset",
            f"{begins}. LinuxCNC nimmt dann die letzte, die jemand in MDI eingegeben hat. "
            f"Zurzeit sind das {_rpm(situation.rpm_word)}.",
            preview.spindle_speed_line,
        )


def _also_from(lines: Sequence[int]) -> str:
    """Nenne auch die übrigen Stellen.

    SAFETY: Somebody confirms the first one, for there it goes through the air, and never hears of
    the others (B-248).
    """
    if not lines:
        return ""
    shown = [str(line) for line in lines[: MOST_PLACES - 2]]
    last = "weiteren" if len(lines) > len(shown) else shown.pop()
    return f" Ebenso ab Zeile {' und '.join(filter(None, (', '.join(shown), last)))}."


def _rpm(speed: float) -> str:
    return f"{abs(speed):.0f} U/min"


def _pushed_sideways(offset: SidewaysOffset) -> Finding:
    shifted = ", ".join(
        f"{axis} {decimal_text(value)} mm"
        for axis, value in (("X", offset.x_mm), ("Y", offset.y_mm))
        if value
    )
    return Finding(
        "tool_length_mismatch",
        f"Die Längenkorrektur verschiebt das Werkzeug auch zur Seite: {shifted}. Das kommt von "
        "G43.1 oder G43.2, in diesem Programm oder einem früheren. Ist es nicht gewollt, in MDI "
        "G49 oder G43 mit dem richtigen H eingeben und neu prüfen.",
        offset.line,
    )


def _changed_tools(
    preview: Summary | PreviewError,
    tools: Mapping[int, ToolData],
    stored: Mapping[int, ToolData],
) -> Iterator[Finding]:
    """Frage nach Werkzeugen, die LinuxCNC anders kennt als der Bediener.

    SAFETY: „G10 L1“ changes a tool for good. After a stop and after the end it stays, and only
    LinuxCNC knows. In the trial the next program went 36 mm too deep, and all lengths matched.
    """
    if isinstance(preview, Summary):
        lines: Mapping[int, int | None] = {used.number: used.line for used in preview.tools}
    else:
        lines = dict.fromkeys(tools)  # Ohne Vorschau kann es jedes sein.
    for number, line in lines.items():
        if number not in tools:
            continue  # Das sperrt den Start ohnehin.
        measures, shown = tools[number].measures, stored.get(number)
        if shown is None:
            what = f"T{number} steht nicht in der Werkzeugtabelle, aber LinuxCNC kennt es."
        else:
            differences = ", ".join(
                f"{name} {decimal_text(measures[name])} mm statt {decimal_text(value)} mm"
                for name, value in shown.measures.items()
                if abs(measures[name] - value) > _SAME_MM
            )
            if not differences:
                continue
            what = f"LinuxCNC rechnet bei T{number} anders als die Werkzeugtabelle: {differences}."
        yield Finding(
            "tool_data_differs",
            f"{what} Das kommt von G10 L1, L10 oder L11, in einem Programm oder in MDI. Bitte "
            f"nachmessen und T{number} unter „Werkzeuge“ mit den richtigen Werten speichern. Ist "
            "ein Nullpunkt seither damit gesetzt, auch ihn neu setzen. Dann neu prüfen.",
            line,
        )


def _zeroed_with_a_longer_one(found: OtherLength) -> Finding:
    """Frage, ob seit dem Nullen ein anderer Fräser unter dieser Nummer steckt."""
    tool = f"T{found.zeroed.tool}"
    was, now, deeper = (
        decimal_text(round(mm, 3))
        for mm in (found.zeroed.length_mm, found.length_mm, found.deeper_mm)
    )
    return Finding(
        "tool_length_changed",
        f"Z in {COORDINATE_SYSTEMS[found.zeroed.system - 1].upper()} ist mit {tool} genullt. Da "
        f"war es für die Steuerung {was} mm lang, jetzt sind es {now} mm. Steckt unter dieser "
        "Nummer seither ein anderer, kürzerer Fräser, stimmt das. Ist es noch derselbe, kommt das "
        f"Programm bis zu {deeper} mm zu tief. Dann abbrechen, Z mit {tool} neu setzen und neu "
        "prüfen.",
    )


def asks_about_the_height(
    preview: Summary, meetings: Sequence[Meeting], *, run_interrupted: bool
) -> bool:
    """Melde, ob :func:`_low_start` etwas fragt. Erst dann lohnt es, einen Ausweg auszurechnen."""
    leaves = run_interrupted and preview.low_start_line_after_a_stop is not None
    return bool(meetings) or leaves or preview.low_start_line is not None


def _low_start(preview: Summary, situation: Situation) -> Iterator[Finding]:
    """Frage, ob das Werkzeug überall frei ist, wo das Programm entlangfährt."""
    # Mit dem Taster darin ginge auch „Sicher anfahren“ nicht.
    always = None if situation.may_hold_the_probe else _ADVICE.get(situation.way_out)
    over_this_part = always or _GO_OVER_THIS_PART
    if situation.mode == "safe_approach":
        over_this_part = _LIFT_IN_THE_PROGRAM  # Dort beginnt es schon.
    below_the_top = [meeting for meeting in situation.meetings if not meeting.is_at_the_top]
    meetings = _that_matter(below_the_top, preview.zero_from_start_line)
    leaves = preview.low_start_line_after_a_stop
    if situation.run_interrupted and leaves is not None:
        # SAFETY: The cutter is probably still in the workpiece, and nobody but its own program
        # knows how high that is: 15 mm above a part that is 40 mm lower are 25 mm deep in this one.
        later = [meeting for meeting in meetings if not meeting.is_early]
        is_about_the_top = always is None and len(later) == len(meetings)
        advice = _GO_TO_THE_TOP if is_about_the_top else over_this_part
        yield Finding("low_start", f"{_INTERRUPTED} {_MAYBE_STUCK} {advice}", leaves)
        if later:
            # SAFETY: What it passes further on, that advice does not help against (B-344).
            yield Finding("low_start", _what_it_meets(later, over_this_part), later[0].leg.line)
    elif meetings:
        says = _what_it_meets(meetings, over_this_part)
        yield Finding("low_start", says, meetings[0].leg.line)
    elif preview.low_start_line is not None:
        yield Finding(
            "low_start",
            "Das Programm fährt zuerst zur Seite, in der Höhe, in der das Werkzeug jetzt steht, "
            "und erst danach nach oben. Steht der Fräser noch im Werkstück, zieht er quer "
            f"hindurch. {always or _GO_UP}",
            preview.low_start_line,
        )


def _at_the_very_top(situation: Situation) -> Iterator[Finding]:
    """Frage, ob ein hohes Teil noch dasteht, in das ein Werkzeug selbst ganz oben hineinreicht.

    SAFETY: Who reads „Z ganz nach oben“ believes that nothing can be in the way. And in a dry run
    the whole program goes there, with whatever tool is in (B-392).
    """
    met = [meeting for meeting in situation.meetings if meeting.is_at_the_top]
    if not met:
        return
    first = met[0]
    assert first.place is not None and first.deeper_mm is not None
    place, line = first.place, first.leg.line or None
    way = "Hier fährt das Werkzeug" if line else "Auf dem Weg zum ersten Schnitt fährt das Werkzeug"
    if first.is_own:
        where, is_there = "über das Teil, an dem dieses Programm fräst", "schon da"
        what = "ein kürzeres Werkzeug einsetzen oder das Teil tiefer spannen"
    else:
        is_there = "noch da"
        what = "das Teil wegnehmen, ein kürzeres Werkzeug einsetzen oder von Hand außen herumfahren"
        if place.program is not None:
            where = f"über eine Stelle, an der zuletzt „{place.program.name}“ gefräst hat"
        elif place.is_outlined:
            where = "über eine Stelle, an der zuletzt jemand genullt hat"
        else:  # Wie weit es reicht, weiß niemand (B-402).
            where = "vielleicht über das Teil, an dem zuletzt jemand genullt hat"
    wcs = COORDINATE_SYSTEMS[place.system - 1].upper()
    # Dasselbe Teil ist vielleicht zweimal bekannt: genullt und gefräst.
    parts = {(one.place.system, one.place.zero) for one in met if one.place}
    also = f" Ebenso an {_count(len(parts) - 1)}." if len(parts) > 1 else ""
    yield Finding(
        "low_start",
        f"{way} ganz oben {where} ({wcs}). Höher geht es nicht, und trotzdem kommt die Spitze dort "
        f"{decimal_text(round(first.deeper_mm, 1))} mm tiefer, als Luft war. Steht das Teil "
        f"{is_there}, fährt es vielleicht hinein.{also} Dann abbrechen und {what}.",
        line,
    )


@dataclass(frozen=True)
class OtherPart:
    """Ein Teil, das der Service außer dem am Nullpunkt dieses Programms auf dem Tisch vermutet."""

    place: WorkPlace
    may_be_own: bool
    """Dort fräst auch dieses Programm. Vielleicht ist es doch dasselbe Teil."""


def other_parts(
    known: WorkPlaces, preview: Summary, zeros: Iterable[tuple[int, Zero]], mode: RunMode
) -> tuple[OtherPart, ...]:
    """Nenne, was der Service außer dem Teil am Nullpunkt dieses Programms auf dem Tisch vermutet,
    das neueste zuerst. Leer, wenn der Dialog in dieser Laufart nach keinem davon fragt.

    ``zeros`` sind die Nullpunkte, die es benutzt, mit ihrem System.

    SAFETY: Whatever stands at one of them belongs to this program, and so does what somebody has
    only touched there. It is never among those that one press forgets. What was milled close to
    where it mills may be the same part, with the name of the program before. On a large table it
    is mostly the last one, long gone, and nothing but his eyes can tell. So it is marked, and the
    dialog takes it for present until somebody says otherwise.
    """
    places = preview.whereabouts.places
    own = {*zeros, *((place.system, place.zero) for place in places)}
    asked = (
        meeting.place
        for meeting in preview.whereabouts.meetings
        # Im Probelauf zählt nur, was selbst ganz oben noch im Weg steht.
        if mode != "z_locked" or meeting.is_at_the_top
    )
    if all(place is None or place.is_at_one_of(own) for place in asked):
        return ()
    return tuple(
        OtherPart(part, any(part.may_be(place) for place in places))
        for part in reversed(known.known)
        if not part.is_at_one_of(own)
    )


def _that_matter(meetings: Iterable[Meeting], zeroed_from_start: int | None) -> list[Meeting]:
    """Nenne zuerst, wozu der Service etwas weiß. Nullt das Programm selbst, hat jemand das Werkzeug
    an sein Teil gestellt, und danach fragt es schon."""
    known = [meeting for meeting in meetings if meeting.place is not None]
    unknown = [
        meeting
        for meeting in meetings
        if meeting.place is None
        and (zeroed_from_start is None or meeting.leg.line < zeroed_from_start)
    ]
    return known + unknown


def has_asked_about_the_table(findings: Iterable[Finding]) -> bool:
    """Melde, ob der Dialog danach fragt, was auf dem Tisch steht und niemand weiß.

    SAFETY: That question comes only once. If another one was more important, nobody has read it.
    """
    return any(finding.message.startswith(_NOBODY_KNOWS_THE_TABLE) for finding in findings)


def _what_it_meets(meetings: Sequence[Meeting], over_this_part: str) -> str:
    """Sage, woran das Programm zu tief vorbeifährt, und was man dagegen tut.

    ``over_this_part`` ist der Rat, wenn es auf dem Weg zu seinem ersten Schnitt geschieht.
    """
    first, place = meetings[0], meetings[0].place
    advice = over_this_part if first.is_early else _LIFT_IN_THE_PROGRAM
    if place is None:
        return f"{_NOBODY_KNOWS_THE_TABLE} {advice} {_AFTER_THIS_HE_KNOWS}"
    deeper = (
        "Ab welcher Höhe dort Luft ist, ist nicht bekannt."
        if first.deeper_mm is None
        else f"Es kommt {decimal_text(round(first.deeper_mm, 1))} mm tiefer, als dort Luft war."
    )
    wcs = COORDINATE_SYSTEMS[place.system - 1].upper()
    if first.is_done:
        return (
            f"Hier fährt es über ein Teil, an dem es davor selbst gefräst hat ({wcs}). {deeper} "
            f"Dort steht noch dieses Teil, und es fährt vielleicht hinein. {advice}"
        )
    if first.is_own:
        return (
            f"Hier fährt es über sein eigenes Teil, bevor es daran fräst. {deeper} Steht es schon "
            f"auf dem Tisch, fährt es vielleicht hinein. {advice}"
        )
    if place.program is None and place.free_above_mm is None and first.deeper_mm is not None:
        return (
            f"An einer Kante dieses Teils stand die Spitze beim Nullen ({wcs}) höher, als dieses "
            f"Programm darüber fährt, um {decimal_text(round(first.deeper_mm, 1))} mm. Vielleicht "
            f"gilt in Z noch der Nullpunkt vom vorigen Teil, und es fährt hinein. Dann abbrechen, "
            f"Z an diesem Teil neu nullen und neu prüfen."
        )
    if place.program is None:
        where = f"Hier hat zuletzt jemand mit dem Werkzeug genullt ({wcs})"
        what = "noch dieses Teil oder ein Endmaß"
    else:
        where = f"Hier hat zuletzt „{place.program.name}“ gefräst ({wcs})"
        what = "noch dieses Teil"
    others = {(meeting.place.zero, meeting.place.program) for meeting in meetings if meeting.place}
    further = "" if len(others) == 1 else f" Ebenso an {_count(len(others) - 1)}."
    return (
        f"{where}, und dieses Programm fährt daran vorbei. {deeper} Steht dort {what}, fährt es "
        f"vielleicht hinein.{further} {advice}"
    )


def _count(places: int) -> str:
    return "einer weiteren Stelle" if places == 1 else f"{places} weiteren Stellen"


def _doubtful_tool(preview: Summary | PreviewError, aborted: AbortedChange) -> Iterator[Finding]:
    """Frage nach dem Werkzeug, mit dem das Programm zu fahren beginnt.

    SAFETY: LinuxCNC never asks for the tool it believes to be in the spindle. Any other one it asks
    for, and then somebody looks. With an empty spindle in its mind it moves just the same.
    """
    if isinstance(preview, Summary) and preview.first_tool != aborted.in_spindle:
        return
    believed = (
        f"Steckt wirklich noch T{aborted.in_spindle}?"
        if aborted.in_spindle
        else "Ist die Spindel wirklich noch leer?"
    )
    others = " oder ".join(f"schon T{tool}" if tool else "nichts mehr" for tool in aborted.wanted)
    yield Finding(
        "tool_change_aborted",
        f"Der letzte Werkzeugwechsel wurde abgebrochen. {believed} LinuxCNC fragt nicht danach. "
        f"Steckt {others}, {SAY_WHAT_IS_IN_IT}, und neu prüfen.",
    )


def _slanting(move: SlantingMove) -> Finding:
    return Finding(
        "slanting_move",
        f"{_moves_along(move)} Steht der Fräser noch am Teil, fährt er hinein. Meist steht davor "
        "G40 allein: Es gehört in den Satz, der vom Teil wegführt.",
        move.line,
    )


def _slanting_in_air(move: SlantingMove) -> Finding:
    return Finding(
        "slanting_move_in_air",
        f"{_moves_along(move)} Nach den Schnitten davor müsste der Fräser dabei über dem Werkstück "
        "sein. Fuhr er im Eilgang neben das Teil oder in eine fertige Tasche, stimmt das nicht.",
        move.line,
    )


def _moves_along(move: SlantingMove) -> str:
    others = {0: "", 1: ", und in einer weiteren Zeile"}.get(
        move.further_lines, f", und in {move.further_lines} weiteren Zeilen"
    )
    return (
        f"Hier{others} fahren X und Y mit, obwohl der Satz sie nicht nennt, hier um "
        f"{decimal_text(round(move.sideways_mm, 1))} mm."
    )


def _unset(use: ParameterUse) -> Finding:
    if use.name is None:
        message = (
            "Ab hier hängt das Programm von Werten ab, die ein früheres Programm oder eine "
            "MDI-Zeile hinterlassen hat, oder von einer Messung im Lauf. Geprüft ist es für den "
            "Wert 0."
        )
    elif _MEASURED.fullmatch(use.name):
        message = f"Das Programm benutzt den Messwert {use.name}. Den gibt es erst im Lauf."
    else:
        message = (
            f"Das Programm benutzt den Parameter {use.name}, ohne ihn vorher zu setzen. Geprüft "
            "ist die Bahn für den Wert 0."
        )
    return Finding("unset_parameter", message, use.line)


def _missing(tools: Iterable[UsedTool]) -> Iterator[Finding]:
    for tool in tools:
        text = f"Werkzeug T{tool.number} steht nicht in der Werkzeugtabelle."
        yield Finding("tool_missing", text, tool.line)


def _nobody_can_name_it_again(in_spindle: int, tools: Mapping[int, ToolData]) -> Iterator[Finding]:
    """Sperre einen Probelauf mit einem Werkzeug, das nicht in der Tabelle steht.

    LinuxCNC glaubt danach, es stecke ein anderes, und nimmt nur eines aus der Tabelle zurück.
    """
    if in_spindle and in_spindle not in tools:
        yield Finding(
            "tool_missing",
            f"In der Spindel steckt T{in_spindle}, und das steht nicht in der Werkzeugtabelle. "
            "Nach einem Probelauf könnte die Steuerung nicht mehr sagen, was steckt. Bitte dort "
            f"eintragen, oder {SAY_WHAT_IS_IN_IT}.",
        )


def _without_preview(error: PreviewError, situation: Situation) -> Finding:
    message = (
        "Verfahrweg, Werkzeuge und Spindel sind nicht geprüft, und auch nicht, ob das Werkzeug "
        f"beim Losfahren in ein höheres Teil fährt. {error}"
        if situation.mode != "z_locked"
        else f"Verfahrweg und Werkzeuge sind nicht geprüft. {error}"
    )
    if situation.may_hold_the_probe:
        maybe = "" if situation.in_spindle == situation.probe_tool else "vielleicht "
        message = f"In der Spindel steckt {maybe}T{situation.probe_tool}, der Taster. {message}"
    return Finding("preview_failed", message, error.line)


def _travel(
    extents: tuple[Extent, Extent, Extent], axes: Mapping[AxisName, AxisProfile], mode: RunMode
) -> Iterator[Finding]:
    """Finde Achsen, die ihren Verfahrweg verlassen."""
    # SAFETY: Whatever passes here LinuxCNC has to accept, too. Its limits have the same margin.
    margin = LIMIT_MARGIN_MM + _ROUNDING_MM
    for axis, extent in zip(AXES, extents, strict=True):
        low, high = axes[axis].travel_min_mm, axes[axis].travel_max_mm
        # Ohne Zeile ist es die Startlage. Sie kann eine Spur jenseits der Grenze liegen, und das
        # Programm ändert daran nichts.
        ends = (
            (extent.max_mm, extent.max_line, extent.max_mm > high + margin),
            (extent.min_mm, extent.min_line, extent.min_mm < low - margin),
        )
        for reached, line, outside in ends:
            if outside and line is not None:
                is_above = axis == "z" and reached > high and mode != "normal"
                hint = " In dieser Laufart steht Z schon am Anfang ganz oben." if is_above else ""
                yield Finding(
                    "travel_exceeded",
                    f"Achse {axis.upper()} fährt bis {decimal_text(reached)} mm. Erlaubt sind "
                    f"{decimal_text(low)} bis {decimal_text(high)} mm.{hint}",
                    line,
                )


def _missing_tools(preview: Summary, tools: Mapping[int, ToolData]) -> tuple[UsedTool, ...]:
    """Nenne jedes Werkzeug ohne Eintrag in der Tabelle mit seiner ersten Zeile.

    SAFETY: The interpreter only misses what the program asks for. The tool that is already in the
    spindle may be missing as well. LinuxCNC then calculates with length 0.
    """
    missing: dict[int, UsedTool] = {}
    for tool in (*preview.missing_tools, *preview.tools):
        first = missing.get(tool.number, tool)
        if tool.number not in tools:
            missing[tool.number] = tool if tool.line < first.line else first
    return tuple(missing.values())


def _lengths(
    preview: Summary, tools: Mapping[int, ToolData], in_spindle: int, last_tools: Collection[int]
) -> Iterator[Finding]:
    """Finde Werkzeuge, mit deren Länge LinuxCNC nicht richtig rechnet.

    Hat in der Tabelle nichts eine Länge und kommt kein G43 vor, stimmt es bei einem einzigen
    Werkzeug: Dann ist der Nullpunkt mit ihm gesetzt.
    """
    # Von jedem Werkzeug heißt es nur einmal, dass seine Länge nicht stimmt.
    warned = {wrong.number for wrong in preview.wrong_lengths}
    for used in preview.without_length:
        warned.add(used.number)
        tool = tools.get(used.number)
        if used.number == 0:
            message = (
                "Laut Steuerung ist kein Werkzeug in der Spindel. Die Längenkorrektur (G43) "
                "rechnet deshalb mit 0."
            )
        elif tool is None:
            continue  # Das sperrt den Start ohnehin.
        elif tool.length_mm == 0:
            message = _NO_LENGTH.format(tool=used.number)
        else:
            message = (
                f"Werkzeug T{used.number} fährt mit Längenkorrektur (G43), aber mit der Länge 0."
            )
        yield Finding("tool_length_zero", message, used.line)
    # SAFETY: What is in the spindle now counts as well, even if it has no number, as after every
    # restart. Z has probably been set with it.
    if len({in_spindle, *(used.number for used in preview.tools)}) > 1:
        for used in preview.tools:
            tool = tools.get(used.number)
            if used.number not in warned and tool is not None and tool.length_mm == 0:
                yield Finding("tool_length_zero", _NO_LENGTH.format(tool=used.number), used.line)
    if preview.sideways_offset is not None:
        yield _pushed_sideways(preview.sideways_offset)
    if preview.tool_table_line is not None:
        return  # Welche Längen dann gelten, weiß die Vorschau nicht. Das ist ein eigener Befund.
    for wrong in preview.wrong_lengths:
        offset = f"mit der Längenkorrektur {decimal_text(wrong.offset_mm)} mm"
        if wrong.number == 0:
            message = f"Das Programm arbeitet {offset}, aber laut Steuerung ohne Werkzeug."
        else:
            message = (
                f"Werkzeug T{wrong.number} arbeitet {offset}, laut Werkzeugtabelle ist es "
                f"{decimal_text(wrong.length_mm)} mm lang. Fehlt im Programm ein G43, oder steht "
                "dort ein falsches H?"
            )
        yield Finding("tool_length_mismatch", message, wrong.line)
    for other in preview.zeroed_otherwise:
        yield Finding("tool_length_mismatch", _other_length(other), other.line)
    named = {wrong.number for wrong in preview.wrong_lengths}
    for used in preview.uncompensated:
        tool = tools.get(used.number)
        # SAFETY: If Z was set with the compensation on, a G49 at the beginning of the program
        # lowers the tip by the whole length. Nobody but the operator knows how it was set.
        only_right_if = (
            "Das stimmt nur, wenn Z mit genau diesem Werkzeug und ohne Längenkorrektur auf 0 "
            "gesetzt ist."
        )
        if tool is not None and tool.number not in named:
            too = "tief" if tool.length_mm > 0 else "hoch"
            yield Finding(
                "tool_length_unused",
                f"Werkzeug T{used.number} ist laut Werkzeugtabelle {decimal_text(tool.length_mm)} "
                f"mm lang, aber das Programm rechnet ohne diese Länge (kein G43). {only_right_if} "
                f"Sonst fährt es bis zu {decimal_text(abs(tool.length_mm))} mm zu {too}.",
                used.line,
            )
        elif used.number == 0 and any(tool.length_mm for tool in tools.values()):
            # SAFETY: After every restart LinuxCNC believes in an empty spindle and G49, but the
            # zero point is still there. The same program went 50 mm deeper than the day before.
            says = "Laut Steuerung ist kein Werkzeug in der Spindel."
            if last_tools:
                says = (
                    "Nach einem Neustart hält die Steuerung die Spindel für leer. "
                    f"{what_was_in(last_tools)}"
                )
            yield Finding(
                "tool_length_unused",
                f"{says} Das Programm rechnet deshalb ohne Werkzeuglänge. {only_right_if} Sonst "
                f"fährt es um die ganze Länge zu tief. Steckt schon eines, {SAY_WHAT_IS_IN_IT}, "
                "und neu prüfen.",
                used.line,
            )


def _other_length(other: OtherZero) -> str:
    begins = "Den Nullpunkt hat das Programm vorher selbst gesetzt, mit einer anderen Länge."
    name = f"T{other.number}" if other.number else "das Werkzeug"
    if other.deeper_mm is None:
        return (
            "Den Nullpunkt hat das Programm vorher selbst gesetzt, mit einem anderen Werkzeug. "
            "Eines der beiden kennt die Steuerung nicht. Ob "
            f"{name} gleich weit vorsteht, ist ungeprüft."
        )
    where = "tiefer" if other.deeper_mm > 0 else "höher"
    return (
        f"{begins} Hier steht {name} {decimal_text(round(abs(other.deeper_mm), 3))} mm {where}, "
        "als LinuxCNC rechnet. Fehlt ein G43, oder ist ein G49 zu viel?"
    )


def tools_of(
    preview: Summary | PreviewError, tools: Mapping[int, ToolData]
) -> tuple[tuple[int, float | None], ...]:
    """Nenne die benutzten Werkzeuge mit ihrer Länge, ``None`` ohne Eintrag."""
    if isinstance(preview, PreviewError):
        return ()
    used = ((tool.number, tools.get(tool.number)) for tool in preview.tools)
    return tuple((number, tool.length_mm if tool is not None else None) for number, tool in used)


def seconds_of(preview: Summary | PreviewError, feed: float, rapid: float) -> float | None:
    """Schätze die Dauer mit den jetzigen Overrides."""
    if isinstance(preview, PreviewError):
        return None
    seconds: Seconds = preview.seconds
    total = seconds.total(feed, rapid)
    return None if total is None else round(total, 1)
