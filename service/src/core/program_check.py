"""Startprüfung: Passt das Programm zu Maschine, Werkzeugen und Nullpunkt? (ADR-0026)

Reine Rechnung. Woher Vorschau und Zustand kommen, weiß ``core.program_runner``.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final, Literal

from config.profile import AxisProfile
from core.configuration import LIMIT_MARGIN_MM
from core.preview.job import (
    Extent,
    OtherZero,
    ParameterUse,
    PreviewError,
    Seconds,
    SlantingMove,
    Summary,
    UsedTool,
    Vector,
)
from core.state_machine import AXES, AxisName
from core.tool_data import AbortedChange, ToolData, naming_lines

FindingCode = Literal[
    "travel_exceeded",
    "tool_missing",
    "unsafe_code",
    "unsupported_code",
    "tool_length_zero",
    "tool_length_mismatch",
    "tool_length_unused",
    "tool_table_changed",
    "tool_change_aborted",
    "low_start",
    "zero_from_position",
    "slanting_move",
    "slanting_move_in_air",
    "wcs_changed",
    "shift_changed",
    "probing",
    "tapping",
    "tapping_cycle",
    "unset_parameter",
    "preview_failed",
    "corners_rounded",
]
FindingSeverity = Literal["block", "confirm", "note"]

# Diese Befunde kann der Bediener bestätigen, die nächsten sind Hinweise. Alle anderen sperren.
_TO_CONFIRM: Final[frozenset[FindingCode]] = frozenset(
    {
        "tool_length_zero",
        "tool_length_mismatch",
        "tool_length_unused",
        "tool_table_changed",
        "tool_change_aborted",
        "low_start",
        "zero_from_position",
        "slanting_move",
        "wcs_changed",
        "shift_changed",
        "probing",
        "tapping",
        "tapping_cycle",
        "unset_parameter",
        "preview_failed",
    }
)
_ONLY_TO_READ: Final[frozenset[FindingCode]] = frozenset(
    {"slanting_move_in_air", "corners_rounded"}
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
# Ergebnisse von G38 und M66. In der Vorschau steht dort das Ende des Suchwegs oder ein alter Wert.
_MEASURED: Final = re.compile(r"#(?:50(?:6\d|70)|5399)")
_NO_LENGTH: Final = (
    "Werkzeug T{tool} hat in der Werkzeugtabelle die Länge 0. Ist Z mit einem anderen Werkzeug auf "
    "0 gesetzt, fährt es um den Unterschied zu tief oder zu hoch."
)
# LinuxCNC rechnet beim Umrechnen in Zoll und zurück auf weniger genau.
_ROUNDING_MM: Final = 1e-6
_SAME_SHIFT_MM: Final = 0.001
_NO_SHIFT: Final[Vector] = (0.0, 0.0, 0.0)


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
    g92_active: bool
    changed_at: datetime | None

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``program.schema.json``."""
        return {
            "wcs": self.wcs,
            "position": dict(self.position),
            "rotation_deg": self.rotation_deg,
            "g92_active": self.g92_active,
            "changed_at": None if self.changed_at is None else timestamp(self.changed_at),
        }


@dataclass(frozen=True)
class Situation:
    """Womit das Programm begänne und womit zuletzt eines begann."""

    wcs: str
    last_wcs: str | None = None
    """``None``: Es lief noch keines."""
    shift: Vector = _NO_SHIFT
    """So weit verschieben G52 und G92 gerade alles."""
    last_shift: Vector | None = None
    in_spindle: int = 0
    """Dieses Werkzeug steckt laut Steuerung, 0 für keines."""
    aborted: AbortedChange | None = None
    run_interrupted: bool = False
    """Der letzte Lauf endete, bevor sein Programm zu Ende war."""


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
            "findings": [finding.as_document() for finding in self.findings],
            "axes": self._ranges(),
            "tools": [{"tool": number, "length_mm": length} for number, length in self.tools],
            "origin": self.origin.as_document(),
            "tool_changes": self.tool_changes,
            "estimated_seconds": self.seconds,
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
    if unsafe is not None:
        line, reason = unsafe
        findings.append(Finding("unsafe_code", f"Diese Zeile ist gesperrt. {reason}", line))
    elif isinstance(preview, PreviewError):
        findings.append(_without_preview(preview))
        findings.extend(_unsupported(preview))
        findings.extend(_missing(preview.missing_tools))
    else:
        findings.extend(_unsupported(preview))
        findings.extend(_travel(preview.extents, axes))
        findings.extend(_missing(_missing_tools(preview, tools)))
        findings.extend(_lengths(preview, tools, situation.in_spindle))
        if preview.tool_table_line is not None:
            findings.append(
                Finding(
                    "tool_table_changed",
                    "Das Programm ändert die Werkzeugtabelle. Mit welchen Längen es danach fährt, "
                    "ist nicht geprüft.",
                    preview.tool_table_line,
                )
            )
        findings.extend(_low_start(preview, run_interrupted=situation.run_interrupted))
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
        if preview.probing_line is not None:
            findings.append(
                Finding(
                    "probing",
                    "Das Programm tastet an. Wohin es danach fährt, hängt vom Messwert ab und ist "
                    "nicht geprüft.",
                    preview.probing_line,
                )
            )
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
    if situation.aborted is not None:
        findings.extend(_doubtful_tool(preview, situation.aborted))
    findings.extend(_other_zero_point(preview, situation))
    return tuple(sorted(findings, key=lambda finding: _ORDER.index(finding.severity)))


def _unsupported(preview: Summary | PreviewError) -> Iterator[Finding]:
    found = preview.unsupported
    if found is not None:
        yield Finding("unsupported_code", _UNSUPPORTED[found.kind], found.line)


def _low_start(preview: Summary, *, run_interrupted: bool) -> Iterator[Finding]:
    """Frage, ob der Fräser frei steht, bevor das Programm in dieser Höhe losfährt."""
    if run_interrupted and preview.low_start_line_after_a_stop is not None:
        # SAFETY: Now the cutter is most likely still in the workpiece. So the question does not
        # depend on whether the program gives away its height for going sideways.
        yield Finding(
            "low_start",
            "Der letzte Lauf ist abgebrochen. Das Programm fährt in der Höhe los, in der das "
            "Werkzeug jetzt steht. Steckt der Fräser noch im Werkstück, fährt er hindurch. Dann "
            "abbrechen, Z nach oben fahren und neu prüfen.",
            preview.low_start_line_after_a_stop,
        )
    elif preview.low_start_line is not None:
        yield Finding(
            "low_start",
            "Das Programm fährt zuerst zur Seite, in der Höhe, in der das Werkzeug jetzt steht, "
            "und erst danach nach oben. Steht der Fräser noch im Werkstück, zieht er quer "
            "hindurch. Dann abbrechen, Z nach oben fahren und neu prüfen.",
            preview.low_start_line,
        )


def _other_zero_point(preview: Summary | PreviewError, situation: Situation) -> Iterator[Finding]:
    """Frage, wenn das Programm woanders beginnt als das letzte.

    SAFETY: LinuxCNC goes back to G54 at the end of every program, but not after a stop. G52 and G92
    it never takes back. Stopped in its third layer, a program ran 8 mm too deep the next time.
    """
    wcs, last_wcs = situation.wcs, situation.last_wcs
    if last_wcs is not None and last_wcs != wcs:
        why = (
            "LinuxCNC stellt am Ende jedes Programms auf G54 zurück."
            if wcs == "g54"
            else "Nach einem „Stopp“ bleibt das zuletzt benutzte stehen."
        )
        yield Finding(
            "wcs_changed", f"Zuletzt galt {last_wcs.upper()}, jetzt gilt {wcs.upper()}. {why}"
        )
    now, last = situation.shift, situation.last_shift or _NO_SHIFT
    changed = [abs(a - b) > _SAME_SHIFT_MM for a, b in zip(now, last, strict=True)]
    first: int | None = None
    if isinstance(preview, Summary):
        # Was das Programm vorher selbst verschiebt, zählt nicht.
        used = zip(preview.shift_lines, changed, strict=True)
        lines = [line for line, differs in used if differs and line is not None]
        if not lines:
            return
        first = min(lines)
    elif not any(changed):
        return
    if any(abs(value) > _SAME_SHIFT_MM for value in now):
        before = f"waren es {_places(last)}" if any(last) else "war es das nicht"
        message = (
            f"Alles ist um {_places(now)} verschoben (G52 oder G92), beim letzten Start {before}. "
            "Ein „Stopp“ lässt so eine Verschiebung stehen. Soll keine gelten, in MDI G92.1 "
            "eingeben und neu prüfen."
        )
    else:
        message = (
            f"Beim letzten Start war alles um {_places(last)} verschoben (G52 oder G92), jetzt ist "
            "es das nicht mehr."
        )
    yield Finding("shift_changed", message, first)


def _places(shift: Vector) -> str:
    return ", ".join(
        f"{axis.upper()} {_number(round(value, 3))} mm"
        for axis, value in zip(AXES, shift, strict=True)
        if abs(value) > _SAME_SHIFT_MM
    )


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
    lines = " oder ".join(naming_lines(tool) for tool in aborted.wanted)
    yield Finding(
        "tool_change_aborted",
        f"Der letzte Werkzeugwechsel wurde abgebrochen. {believed} LinuxCNC fragt nicht danach. "
        f"Steckt {others}, in MDI {lines} eingeben und neu prüfen.",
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
        f"{_number(round(move.sideways_mm, 1))} mm."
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


def _without_preview(error: PreviewError) -> Finding:
    message = f"Verfahrweg und Werkzeuge sind nicht geprüft. {error}"
    return Finding("preview_failed", message, error.line)


def _travel(
    extents: tuple[Extent, Extent, Extent], axes: Mapping[AxisName, AxisProfile]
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
                yield Finding(
                    "travel_exceeded",
                    f"Achse {axis.upper()} fährt bis {_number(reached)} mm. Erlaubt sind "
                    f"{_number(low)} bis {_number(high)} mm.",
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


def _lengths(preview: Summary, tools: Mapping[int, ToolData], in_spindle: int) -> Iterator[Finding]:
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
    if preview.tool_table_line is not None:
        return  # Welche Längen dann gelten, weiß die Vorschau nicht. Das ist ein eigener Befund.
    for wrong in preview.wrong_lengths:
        offset = f"mit der Längenkorrektur {_number(wrong.offset_mm)} mm"
        if wrong.number == 0:
            message = f"Das Programm arbeitet {offset}, aber laut Steuerung ohne Werkzeug."
        else:
            message = (
                f"Werkzeug T{wrong.number} arbeitet {offset}, laut Werkzeugtabelle ist es "
                f"{_number(wrong.length_mm)} mm lang. Fehlt im Programm ein G43, oder steht dort "
                "ein falsches H?"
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
                f"Werkzeug T{used.number} ist laut Werkzeugtabelle {_number(tool.length_mm)} mm "
                f"lang, aber das Programm rechnet ohne diese Länge (kein G43). {only_right_if} "
                f"Sonst fährt es bis zu {_number(abs(tool.length_mm))} mm zu {too}.",
                used.line,
            )
        elif used.number == 0 and any(tool.length_mm for tool in tools.values()):
            # SAFETY: After every restart LinuxCNC believes in an empty spindle and G49, but the
            # zero point is still there. The same program went 50 mm deeper than the day before.
            yield Finding(
                "tool_length_unused",
                "Laut Steuerung ist kein Werkzeug in der Spindel, so ist es nach jedem Neustart. "
                f"Das Programm rechnet deshalb ohne Werkzeuglänge. {only_right_if} Sonst fährt es "
                "um die ganze Länge zu tief. Steckt schon eines, etwa T3, in MDI "
                f"{naming_lines(3)} eingeben und neu prüfen.",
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
        f"{begins} Hier steht {name} {_number(round(abs(other.deeper_mm), 3))} mm {where}, als "
        "LinuxCNC rechnet. Fehlt ein G43, oder ist ein G49 zu viel?"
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


def timestamp(moment: datetime) -> str:
    """Schreibe einen Zeitpunkt so, wie ihn der Vertrag verlangt."""
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _number(value: float) -> str:
    """Schreibe eine Länge mit Dezimalkomma und ohne überflüssige Nullen."""
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return (text if text not in {"-0", ""} else "0").replace(".", ",")
