"""Serverseitige Bahn-Vorschau mit dem LinuxCNC-Interpreter.

Dieses Modul kennt die Python-Erweiterung ``gcode`` ausschliesslich ueber
einen dynamischen Import. Die UI erhaelt lediglich das renderfertige
JSON-Dokument aus ``preview.schema.json`` und interpretiert keinen G-Code.
"""

from __future__ import annotations

import importlib
import math
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from types import ModuleType
from typing import Final, Literal, Protocol, cast

from core.state_machine import COORDINATE_SYSTEMS, PROGRAM_START_CODES, SKIPS_OPTIONAL_BLOCKS

PreviewMotion = Literal["rapid", "feed"]
PreviewErrorReason = Literal["invalid_params", "not_found", "program_invalid", "internal_error"]

DEFAULT_MAX_DEVIATION_MM: Final[float] = 0.05
_MAX_ARC_DIVISIONS_PER_HALF_TURN: Final[int] = 16_384
_MM_PER_CANONICAL_UNIT: Final[float] = 25.4
_PROGRAM_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_EMPTY_TOOL: Final[tuple[object, ...]] = (-1, *((0.0,) * 12), 0)


class PreviewError(RuntimeError):
    """Ein Fehler, der als verständliche Vorschau-HTTP-Antwort erscheinen darf."""

    def __init__(
        self,
        message: str,
        *,
        line: int | None = None,
        reason: PreviewErrorReason = "program_invalid",
    ) -> None:
        super().__init__(message)
        self.line = line
        self.reason = reason


class PreviewUnavailableError(PreviewError):
    """Der installierte Service kann den LinuxCNC-Vorschauinterpreter nicht laden."""

    def __init__(self) -> None:
        super().__init__(
            "Der LinuxCNC-Vorschauinterpreter ist in dieser Service-Umgebung nicht verfügbar.",
            reason="internal_error",
        )


@dataclass(frozen=True)
class PreviewTool:
    """Ein im Interpreter verwendetes Werkzeug mit seiner ersten Quellzeile."""

    tool: int
    first_line: int


@dataclass(frozen=True)
class CapturedMove:
    """Eine vom Interpreter gemeldete Bewegung in Millimetern.

    ``points_mm`` enthält mindestens Start- und Endpunkt. Bogenbewegungen
    enthalten bereits alle serverseitig tessellierten Zwischenpunkte.
    """

    motion: PreviewMotion
    line: int
    tool: int
    points_mm: tuple[tuple[float, float, float], ...]
    feed_rate_mm_min: float | None = None


@dataclass(frozen=True)
class PreviewCapture:
    """LinuxCNC-unabhängiges Ergebnis einer Interpreter-Vorschau."""

    moves: tuple[CapturedMove, ...]
    tools: tuple[PreviewTool, ...] = ()


@dataclass(frozen=True)
class PreviewContext:
    """Schnappschuss der maschinenseitigen Vorschau-Voraussetzungen.

    ``active_wcs`` und ``parameter_file`` erlauben dem LinuxCNC-Interpreter,
    dieselbe WCS-Konfiguration wie die laufende Maschine zu laden.
    ``wcs_offset_mm`` und ``tool_length_offset_mm`` sind additive Fallbacks
    für Umgebungen ohne Parameter- bzw. Werkzeugtabelle. Sie dürfen nicht
    zugleich mit denselben von LinuxCNC per Callback gelieferten Offsets
    gesetzt werden, da das die Korrektur doppeln würde.
    """

    active_wcs: str | None = None
    parameter_file: Path | None = None
    initialization_code: str = ""
    wcs_offset_mm: tuple[float, float, float] = (0.0, 0.0, 0.0)
    tool_length_offset_mm: tuple[float, float, float] = (0.0, 0.0, 0.0)
    # Der Service verschiebt nur die bereits interpreterseitig erzeugte Bahn.
    # Die UI erhält weiterhin keine G-Code-Semantik.
    dry_run_z_lift_mm: float = 0.0
    tool_table: Mapping[int, tuple[object, ...]] = field(default_factory=dict)


class PreviewInterpreter(Protocol):
    """Injizierbare Grenze zwischen der Vorschau-Aufbereitung und LinuxCNC."""

    def render(self, program_path: Path, max_deviation_mm: float) -> PreviewCapture:
        """Interpretiere ein Programm und liefere Bewegungen in Millimetern."""


class PreviewSchemaValidator(Protocol):
    """Die schmale, benötigte Oberfläche der API-Schema-Validierung."""

    def validate_preview(self, document: object) -> None:
        """Validiere ein Vorschau-Dokument gegen ``preview.schema.json``."""


@dataclass
class _PathAccumulator:
    """Sammelt zusammenhängende Interpreter-Bewegungen zu einem API-Pfad."""

    motion: PreviewMotion
    line: int
    tool: int
    points: list[tuple[float, float, float]] = field(default_factory=list)


class PreviewService:
    """Erzeuge und validiere Vorschau-JSON ausschliesslich auf dem Service."""

    def __init__(
        self,
        interpreter: PreviewInterpreter | None = None,
        *,
        schema_validator: PreviewSchemaValidator | object | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._interpreter = interpreter or LinuxCncPreviewInterpreter()
        self._schema_validator = schema_validator
        self._clock = clock or (lambda: datetime.now(UTC))

    def generate(
        self,
        program_name: str,
        program_path: Path,
        *,
        max_deviation_mm: float = DEFAULT_MAX_DEVIATION_MM,
        context: PreviewContext | None = None,
    ) -> dict[str, object]:
        """Erzeuge ein schema-valides ``preview.schema.json``-Dokument.

        Die Methode ist absichtlich synchron: Der HTTP-Adapter kann sie bei
        Bedarf in einen Worker-Thread auslagern; der LinuxCNC-Interpreter
        selbst ist global und nicht reentrant.
        """
        _validate_program_name(program_name)
        deviation = _validate_max_deviation(max_deviation_mm)
        preview_context = _validated_context(context or PreviewContext())
        if not program_path.is_file():
            message = f"Das Programm '{program_name}' wurde nicht gefunden."
            raise PreviewError(message, reason="not_found")
        try:
            contextual_render = getattr(self._interpreter, "render_with_context", None)
            if callable(contextual_render):
                capture = contextual_render(program_path, deviation, preview_context)
            else:
                capture = self._interpreter.render(program_path, deviation)
        except PreviewError:
            raise
        except Exception as error:
            message = "Die Bahn konnte vom LinuxCNC-Interpreter nicht erzeugt werden."
            raise PreviewError(message, line=_line_from_exception(error)) from error

        document = _preview_document(
            program_name,
            capture,
            deviation,
            self._clock(),
            dry_run_z_lift_mm=preview_context.dry_run_z_lift_mm,
        )
        _validate_preview_document(self._schema_validator, document)
        return document


class LinuxCncPreviewInterpreter:
    """Führe den installierten LinuxCNC-``gcode``-Interpreter im Vorschau-Modus aus.

    Der Python-Wrapper von LinuxCNC verwendet globalen Interpreter-Zustand.
    Deshalb serialisiert diese Klasse Aufrufe und importiert ``gcode`` erst,
    wenn auf einem LinuxCNC-System tatsächlich eine Vorschau angefordert wird.
    """

    def __init__(
        self,
        *,
        initialization_code: str = "",
        parameter_file: Path | None = None,
        tool_table: Mapping[int, tuple[object, ...]] | None = None,
        module_loader: Callable[[str], ModuleType] = importlib.import_module,
    ) -> None:
        self._initialization_code = initialization_code
        self._parameter_file = parameter_file
        self._tool_table = dict(tool_table or {})
        self._module_loader = module_loader
        self._lock = threading.RLock()

    def render(self, program_path: Path, max_deviation_mm: float) -> PreviewCapture:
        """Interpretiere ``program_path`` mit ``gcode.parse`` und erfasse seine Bahn."""
        return self.render_with_context(program_path, max_deviation_mm, PreviewContext())

    def render_with_context(
        self,
        program_path: Path,
        max_deviation_mm: float,
        context: PreviewContext,
    ) -> PreviewCapture:
        """Interpretiere mit einem expliziten WCS-/Werkzeug-Schnappschuss."""
        deviation = _validate_max_deviation(max_deviation_mm)
        preview_context = _validated_context(context)
        gcode = self._gcode_module()
        parse = getattr(gcode, "parse", None)
        arc_to_segments = getattr(gcode, "arc_to_segments", None)
        if not callable(parse) or not callable(arc_to_segments):
            raise PreviewUnavailableError()
        self._map_tool_data()
        canon = _LinuxCncPreviewCanon(
            arc_to_segments=arc_to_segments,
            max_deviation_mm=deviation,
            parameter_file=preview_context.parameter_file or self._parameter_file,
            tool_table={**self._tool_table, **preview_context.tool_table},
            context=preview_context,
        )

        try:
            with self._lock:
                result = parse(
                    str(program_path),
                    canon,
                    PROGRAM_START_CODES,
                    _initialization_code(self._initialization_code, preview_context),
                )
        except PreviewError:
            raise
        except Exception as error:
            line = _line_from_exception(error) or canon.current_line
            message = "Der LinuxCNC-Interpreter konnte das Programm nicht lesen."
            raise PreviewError(message, line=line) from error

        result_code, result_line = _parse_result(result)
        minimum_error = _minimum_error_code(gcode)
        if result_code > minimum_error:
            message = _interpreter_error_message(gcode, result_code)
            raise PreviewError(message, line=result_line or canon.current_line)
        return canon.capture()

    def _gcode_module(self) -> ModuleType:
        try:
            return self._module_loader("gcode")
        except (ImportError, ModuleNotFoundError) as error:
            raise PreviewUnavailableError() from error

    def _map_tool_data(self) -> None:
        """Binde die Werkzeugdaten von LinuxCNC in diesen Prozess ein.

        LinuxCNC tut das nur beim ersten ``poll()``. Ohne sie greift der Interpreter beim ersten
        Werkzeug ins Leere, und der ganze Service stürzt ab. Gibt es sie nicht, scheitert erst der
        zweite Aufruf. Der Status selbst wird hier nicht gelesen.
        """
        try:
            stat = self._module_loader("linuxcnc").stat()
            stat.poll()
            stat.poll()
        except Exception as error:
            raise PreviewUnavailableError() from error


class _LinuxCncPreviewCanon:
    """Minimale LinuxCNC-Canon-Schnittstelle, die nur Vorschau-Geometrie sammelt."""

    def __init__(
        self,
        *,
        arc_to_segments: Callable[..., object],
        max_deviation_mm: float,
        parameter_file: Path | None,
        tool_table: Mapping[int, tuple[object, ...]],
        context: PreviewContext,
    ) -> None:
        self._arc_to_segments = arc_to_segments
        self._max_deviation_mm = max_deviation_mm
        self._tool_table = dict(tool_table)
        self.parameter_file = str(parameter_file) if parameter_file is not None else ""
        self._context_offset_mm = tuple(
            wcs + tool
            for wcs, tool in zip(
                context.wcs_offset_mm,
                context.tool_length_offset_mm,
                strict=True,
            )
        )
        self.current_line = 1
        self._active_tool = 0
        self._used_tools: dict[int, int] = {}
        self._moves: list[CapturedMove] = []
        self._feed_rate_mm_min: float | None = None
        self._tool_offset = (0.0,) * 9
        self.lo = (0.0,) * 9
        self.plane = 1
        self.rotation_cos = 1.0
        self.rotation_sin = 0.0
        self._set_g92_offset((0.0,) * 9)
        self._set_g5x_offset((0.0,) * 9)

    def capture(self) -> PreviewCapture:
        """Liefere die aufgezeichneten, bereits in mm konvertierten Bewegungen."""
        tools = tuple(
            PreviewTool(tool=tool, first_line=line)
            for tool, line in sorted(self._used_tools.items(), key=lambda item: item[1])
        )
        return PreviewCapture(moves=tuple(self._moves), tools=tools)

    def next_line(self, state: object) -> None:
        """Übernehme die 1-basierte Quellzeile aus dem Interpreterzustand."""
        sequence_number = getattr(state, "sequence_number", state)
        try:
            line = int(cast(object, sequence_number))
        except (TypeError, ValueError):
            return
        self.current_line = max(1, line)

    def set_g5x_offset(
        self,
        _index: int,
        x: float,
        y: float,
        z: float,
        a: float,
        b: float,
        c: float,
        u: float,
        v: float,
        w: float,
    ) -> None:
        """Übernehme die vom Interpreter angewendete WCS-Verschiebung."""
        self._set_g5x_offset((x, y, z, a, b, c, u, v, w))

    def set_g92_offset(
        self,
        x: float,
        y: float,
        z: float,
        a: float,
        b: float,
        c: float,
        u: float,
        v: float,
        w: float,
    ) -> None:
        """Übernehme die vom Interpreter angewendete G92-Verschiebung."""
        self._set_g92_offset((x, y, z, a, b, c, u, v, w))

    def set_xy_rotation(self, theta_degrees: float) -> None:
        """Übernehme die Rotation des aktiven Werkstückkoordinatensystems."""
        theta = math.radians(float(theta_degrees))
        self.rotation_cos = math.cos(theta)
        self.rotation_sin = math.sin(theta)

    def set_plane(self, plane: int) -> None:
        """Setze die vom LinuxCNC-Interpreter verwendete Bogenebene."""
        self.plane = int(plane)

    def set_traverse_rate(self, _rate: float) -> None:
        """Eilgänge tragen nicht zur groben Vorschau-Laufzeit bei."""

    def set_feed_mode(self, _mode: int) -> None:
        """Der Interpreter liefert den aktuellen Vorschub separat."""

    def set_feed_rate(self, rate: float) -> None:
        """Merke den in kanonischen Zoll/min gelieferten Vorschub als mm/min."""
        numeric_rate = float(rate)
        self._feed_rate_mm_min = numeric_rate * _MM_PER_CANONICAL_UNIT

    def change_tool(self, tool: int) -> None:
        """Merke das für nachfolgende Bewegungen aktive Werkzeug."""
        self._active_tool = int(tool)
        self._remember_tool()

    def tool_offset(
        self,
        x: float,
        y: float,
        z: float,
        a: float,
        b: float,
        c: float,
        u: float,
        v: float,
        w: float,
    ) -> None:
        """Halte die Bahn beim Wechsel der Werkzeuglängenkorrektur kontinuierlich."""
        next_offset = _numeric_tuple((x, y, z, a, b, c, u, v, w))
        self.lo = tuple(
            current - new_offset + previous_offset
            for current, new_offset, previous_offset in zip(
                self.lo, next_offset, self._tool_offset, strict=True
            )
        )
        self._tool_offset = next_offset

    def straight_traverse(
        self,
        x: float,
        y: float,
        z: float,
        a: float,
        b: float,
        c: float,
        u: float,
        v: float,
        w: float,
    ) -> None:
        """Erfasse einen Eilgang als geraden Vorschaupfad."""
        self._record_straight("rapid", (x, y, z, a, b, c, u, v, w))

    def straight_feed(
        self,
        x: float,
        y: float,
        z: float,
        a: float,
        b: float,
        c: float,
        u: float,
        v: float,
        w: float,
    ) -> None:
        """Erfasse eine lineare Vorschubbewegung als geraden Vorschaupfad."""
        self._record_straight("feed", (x, y, z, a, b, c, u, v, w))

    def straight_probe(
        self,
        x: float,
        y: float,
        z: float,
        a: float,
        b: float,
        c: float,
        u: float,
        v: float,
        w: float,
    ) -> None:
        """Eine Antastfahrt ist in der Vorschau eine Vorschubbewegung."""
        self._record_straight("feed", (x, y, z, a, b, c, u, v, w))

    def rigid_tap(self, x: float, y: float, z: float) -> None:
        """Zeichne den Hin- und Rueckweg eines starren Gewindebohrzyklus."""
        end = self._translated_position((x, y, z, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0))
        start = self.lo
        self._record("feed", (start, end))
        self._record("feed", (end, start))
        self.lo = start

    def arc_feed(
        self,
        x1: float,
        y1: float,
        cx: float,
        cy: float,
        rotation: int,
        z1: float,
        a: float,
        b: float,
        c: float,
        u: float,
        v: float,
        w: float,
    ) -> None:
        """Tesselliere einen Bogen serverseitig mit der angeforderten Sehnentoleranz."""
        divisions = self._arc_divisions(x1, y1, cx, cy, rotation)
        try:
            segments = self._arc_to_segments(
                self,
                x1,
                y1,
                cx,
                cy,
                rotation,
                z1,
                a,
                b,
                c,
                u,
                v,
                w,
                divisions,
            )
        except PreviewError:
            raise
        except Exception as error:
            message = "Der Bogen konnte nicht in Vorschausegmente zerlegt werden."
            raise PreviewError(message, line=self.current_line) from error
        if not isinstance(segments, Sequence):
            message = "Der LinuxCNC-Interpreter lieferte keine Bogenpunkte."
            raise PreviewError(message, line=self.current_line, reason="internal_error")
        points = [self.lo]
        for point in segments:
            if not isinstance(point, Sequence):
                message = "Der LinuxCNC-Interpreter lieferte einen ungültigen Bogenpunkt."
                raise PreviewError(message, line=self.current_line, reason="internal_error")
            points.append(_numeric_tuple(point, expected_length=9))
        if len(points) < 2:
            message = "Der LinuxCNC-Interpreter lieferte zu wenige Bogenpunkte."
            raise PreviewError(message, line=self.current_line, reason="internal_error")
        self._record("feed", tuple(points))
        self.lo = points[-1]

    def comment(self, _comment: str) -> None:
        """Kommentare beeinflussen die Geometrie nicht."""

    def message(self, _message: str) -> None:
        """Meldungskommentare beeinflussen die Geometrie nicht."""

    def dwell(self, _seconds: float) -> None:
        """Haltezeiten werden nicht als räumliche Bahn abgebildet."""

    def user_defined_function(self, _number: int, _p: float, _q: float) -> None:
        """Benutzer-M-Codes werden im reinen Vorschau-Canon nicht ausgeführt."""

    def get_block_delete(self) -> bool:
        """Überspringe Sätze mit einem Schrägstrich am Anfang genau so wie die Maschine."""
        return SKIPS_OPTIONAL_BLOCKS

    def get_tool(self, pocket: int) -> tuple[object, ...]:
        """Liefere Werkzeugdaten für die LinuxCNC-Interpreter-Schnittstelle."""
        tool = self._tool_table.get(int(pocket), _EMPTY_TOOL)
        if len(tool) != len(_EMPTY_TOOL):
            message = "Die Werkzeugtabelle enthält kein gültiges LinuxCNC-Werkzeugformat."
            raise PreviewError(message, line=self.current_line, reason="internal_error")
        return tool

    def get_axis_mask(self) -> int:
        """Beschreibe die in M4 unterstützten kartesischen XYZ-Achsen."""
        return 0b111

    def get_external_angular_units(self) -> float:
        """LinuxCNC erwartet einen Float für Winkel-Einheiten."""
        return 1.0

    def get_external_length_units(self) -> float:
        """LinuxCNC erwartet einen Float für kanonische Längen-Einheiten."""
        return 1.0

    def check_abort(self) -> bool:
        """Die Vorschau wird nicht von einem UI-Thread abgebrochen."""
        return False

    def _record_straight(self, motion: PreviewMotion, target: Sequence[float]) -> None:
        end = self._translated_position(target)
        self._record(motion, (self.lo, end))
        self.lo = end

    def _record(self, motion: PreviewMotion, points: Sequence[Sequence[float]]) -> None:
        points_mm = tuple(self._point_to_mm(point) for point in points)
        if len(points_mm) < 2:
            return
        self._remember_tool()
        self._moves.append(
            CapturedMove(
                motion=motion,
                line=self.current_line,
                tool=self._active_tool,
                points_mm=points_mm,
                feed_rate_mm_min=self._feed_rate_mm_min if motion == "feed" else None,
            )
        )

    def _point_to_mm(self, position: Sequence[float]) -> tuple[float, float, float]:
        canonical = _numeric_tuple(position, expected_length=9)
        return cast(
            tuple[float, float, float],
            tuple(
                coordinate * _MM_PER_CANONICAL_UNIT + offset
                for coordinate, offset in zip(canonical[:3], self._context_offset_mm, strict=True)
            ),
        )

    def _remember_tool(self) -> None:
        if self._active_tool > 0:
            self._used_tools.setdefault(self._active_tool, self.current_line)

    def _translated_position(self, raw_position: Sequence[float]) -> tuple[float, ...]:
        position = _numeric_tuple(raw_position, expected_length=9)
        with_g92 = tuple(
            coordinate + offset
            for coordinate, offset in zip(position, self._g92_offset, strict=True)
        )
        x = with_g92[0] * self.rotation_cos - with_g92[1] * self.rotation_sin
        y = with_g92[0] * self.rotation_sin + with_g92[1] * self.rotation_cos
        rotated = (x, y, *with_g92[2:])
        return tuple(
            coordinate + offset
            for coordinate, offset in zip(rotated, self._g5x_offset, strict=True)
        )

    def _arc_divisions(
        self,
        x1: float,
        y1: float,
        cx: float,
        cy: float,
        rotation: int,
    ) -> int:
        start = self._untranslated_position(self.lo)
        x_axis, y_axis = _arc_axes(self.plane)
        start_x = start[x_axis]
        start_y = start[y_axis]
        end_x = float(x1)
        end_y = float(y1)
        center_x = float(cx)
        center_y = float(cy)
        radius_mm = math.hypot(start_x - center_x, start_y - center_y)
        radius_mm *= _MM_PER_CANONICAL_UNIT
        if radius_mm <= 0 or not math.isfinite(radius_mm):
            return 3
        if self._max_deviation_mm >= radius_mm:
            return 3
        cosine_argument = 1.0 - self._max_deviation_mm / radius_mm
        cosine_argument = min(1.0, max(-1.0, cosine_argument))
        maximum_angle = 2.0 * math.acos(cosine_argument)
        if maximum_angle <= 0 or not math.isfinite(maximum_angle):
            message = "Die Bogen-Tessellierung würde zu viele Vorschausegmente erzeugen."
            raise PreviewError(message, line=self.current_line)
        sweep = _arc_sweep(start_x, start_y, end_x, end_y, center_x, center_y, rotation)
        required_segments = max(3, math.ceil(sweep / maximum_angle))
        if required_segments > _MAX_ARC_DIVISIONS_PER_HALF_TURN:
            message = "Die Bogen-Tessellierung würde zu viele Vorschausegmente erzeugen."
            raise PreviewError(message, line=self.current_line)
        if required_segments == 3:
            return 3
        # gcode.arc_to_segments uses floor(max_segments * sweep / pi). Add one
        # division after rounding so the C extension cannot undershoot the
        # requested chord tolerance because of that floor operation.
        divisions = math.ceil(required_segments * math.pi / sweep) + 1
        return divisions

    def _untranslated_position(self, position: Sequence[float]) -> tuple[float, ...]:
        without_g5x = tuple(
            coordinate - offset
            for coordinate, offset in zip(position, self._g5x_offset, strict=True)
        )
        x = without_g5x[0] * self.rotation_cos + without_g5x[1] * self.rotation_sin
        y = -without_g5x[0] * self.rotation_sin + without_g5x[1] * self.rotation_cos
        unrotated = (x, y, *without_g5x[2:])
        return tuple(
            coordinate - offset
            for coordinate, offset in zip(unrotated, self._g92_offset, strict=True)
        )

    def _set_g5x_offset(self, offsets: Sequence[float]) -> None:
        self._g5x_offset = _numeric_tuple(offsets, expected_length=9)
        self.g5x_offset_x = self._g5x_offset[0]
        self.g5x_offset_y = self._g5x_offset[1]
        self.g5x_offset_z = self._g5x_offset[2]
        self.g5x_offset_a = self._g5x_offset[3]
        self.g5x_offset_b = self._g5x_offset[4]
        self.g5x_offset_c = self._g5x_offset[5]
        self.g5x_offset_u = self._g5x_offset[6]
        self.g5x_offset_v = self._g5x_offset[7]
        self.g5x_offset_w = self._g5x_offset[8]

    def _set_g92_offset(self, offsets: Sequence[float]) -> None:
        self._g92_offset = _numeric_tuple(offsets, expected_length=9)
        self.g92_offset_x = self._g92_offset[0]
        self.g92_offset_y = self._g92_offset[1]
        self.g92_offset_z = self._g92_offset[2]
        self.g92_offset_a = self._g92_offset[3]
        self.g92_offset_b = self._g92_offset[4]
        self.g92_offset_c = self._g92_offset[5]
        self.g92_offset_u = self._g92_offset[6]
        self.g92_offset_v = self._g92_offset[7]
        self.g92_offset_w = self._g92_offset[8]


def _preview_document(
    program_name: str,
    capture: PreviewCapture,
    max_deviation_mm: float,
    generated_at: datetime,
    *,
    dry_run_z_lift_mm: float = 0.0,
) -> dict[str, object]:
    if not isinstance(capture, PreviewCapture):
        message = "Der Vorschauinterpreter lieferte kein gültiges Bahn-Ergebnis."
        raise PreviewError(message, reason="internal_error")

    normalized_moves = tuple(
        _lifted_move(_normalized_move(move), dry_run_z_lift_mm) for move in capture.moves
    )
    paths = _group_paths(normalized_moves)
    all_points = [point for move in normalized_moves for point in move.points_mm]
    tools = _tools_document(capture.tools, normalized_moves)
    length_feed_mm, length_rapid_mm, estimated_seconds = _statistics(normalized_moves)
    timestamp = _as_utc_timestamp(generated_at)
    return {
        "v": 1,
        "program": program_name,
        "units": "mm",
        "generated_at": timestamp,
        "max_deviation_mm": max_deviation_mm,
        "bounds": _bounds_document(all_points),
        "stats": {
            "length_feed_mm": length_feed_mm,
            "length_rapid_mm": length_rapid_mm,
            "estimated_seconds": estimated_seconds,
            "path_count": len(paths),
        },
        "tools": tools,
        "paths": paths,
    }


def _lifted_move(move: CapturedMove, z_lift_mm: float) -> CapturedMove:
    """Verschiebe eine interpreterseitig berechnete Bahn für einen Probelauf."""
    lift = _nonnegative_finite_number(z_lift_mm, "Probelauf-Z-Abstand")
    if lift == 0:
        return move
    return CapturedMove(
        motion=move.motion,
        line=move.line,
        tool=move.tool,
        points_mm=tuple((x, y, z + lift) for x, y, z in move.points_mm),
        feed_rate_mm_min=move.feed_rate_mm_min,
    )


def _normalized_move(move: CapturedMove) -> CapturedMove:
    if not isinstance(move, CapturedMove):
        message = "Der Vorschauinterpreter lieferte eine ungültige Bewegung."
        raise PreviewError(message, reason="internal_error")
    if move.motion not in {"rapid", "feed"}:
        message = "Der Vorschauinterpreter lieferte eine unbekannte Bewegungsart."
        raise PreviewError(message, line=_positive_line(move.line), reason="internal_error")
    line = _positive_line(move.line)
    tool = _nonnegative_integer(move.tool, "Werkzeugnummer")
    points = tuple(_point(point) for point in move.points_mm)
    if len(points) < 2:
        message = "Ein Vorschaupfad braucht mindestens zwei Punkte."
        raise PreviewError(message, line=line, reason="internal_error")
    feed_rate = move.feed_rate_mm_min
    if feed_rate is not None:
        feed_rate = _positive_finite_number(feed_rate, "Vorschub")
    return CapturedMove(
        motion=move.motion,
        line=line,
        tool=tool,
        points_mm=points,
        feed_rate_mm_min=feed_rate,
    )


def _group_paths(moves: Sequence[CapturedMove]) -> list[dict[str, object]]:
    paths: list[_PathAccumulator] = []
    for move in moves:
        if (
            paths
            and paths[-1].motion == move.motion
            and paths[-1].line == move.line
            and paths[-1].tool == move.tool
            and paths[-1].points[-1] == move.points_mm[0]
        ):
            paths[-1].points.extend(move.points_mm[1:])
            continue
        paths.append(
            _PathAccumulator(
                motion=move.motion,
                line=move.line,
                tool=move.tool,
                points=list(move.points_mm),
            )
        )
    return [
        {
            "motion": path.motion,
            "line": path.line,
            "tool": path.tool,
            "points": [coordinate for point in path.points for coordinate in point],
        }
        for path in paths
    ]


def _tools_document(
    captured_tools: Sequence[PreviewTool],
    moves: Sequence[CapturedMove],
) -> list[dict[str, int]]:
    first_lines: dict[int, int] = {}
    order: list[int] = []
    for preview_tool in captured_tools:
        if not isinstance(preview_tool, PreviewTool):
            message = "Der Vorschauinterpreter lieferte ein ungültiges Werkzeug."
            raise PreviewError(message, reason="internal_error")
        tool = _nonnegative_integer(preview_tool.tool, "Werkzeugnummer")
        line = _positive_line(preview_tool.first_line)
        if tool > 0 and tool not in first_lines:
            first_lines[tool] = line
            order.append(tool)
    for move in moves:
        if move.tool > 0 and move.tool not in first_lines:
            first_lines[move.tool] = move.line
            order.append(move.tool)
    return [{"tool": tool, "first_line": first_lines[tool]} for tool in order]


def _statistics(moves: Sequence[CapturedMove]) -> tuple[float, float, float | None]:
    feed_length = 0.0
    rapid_length = 0.0
    estimated_seconds = 0.0
    estimate_available = True
    for move in moves:
        length = _polyline_length(move.points_mm)
        if move.motion == "rapid":
            rapid_length += length
            continue
        feed_length += length
        if move.feed_rate_mm_min is None or move.feed_rate_mm_min <= 0:
            estimate_available = False
        else:
            estimated_seconds += length / move.feed_rate_mm_min * 60.0
    return (
        _rounded_length(feed_length),
        _rounded_length(rapid_length),
        _rounded_length(estimated_seconds) if estimate_available else None,
    )


def _bounds_document(points: Sequence[tuple[float, float, float]]) -> dict[str, list[float]]:
    if not points:
        return {"min": [0.0, 0.0, 0.0], "max": [0.0, 0.0, 0.0]}
    return {
        "min": [min(point[index] for point in points) for index in range(3)],
        "max": [max(point[index] for point in points) for index in range(3)],
    }


def _polyline_length(points: Sequence[tuple[float, float, float]]) -> float:
    return sum(math.dist(start, end) for start, end in pairwise(points))


def _rounded_length(value: float) -> float:
    return round(value, 6)


def _point(value: object) -> tuple[float, float, float]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        message = "Ein Vorschaupunkt muss drei numerische Koordinaten enthalten."
        raise PreviewError(message, reason="internal_error")
    coordinates = _numeric_tuple(value, expected_length=3)
    return cast(tuple[float, float, float], coordinates)


def _numeric_tuple(values: Sequence[object], *, expected_length: int = 9) -> tuple[float, ...]:
    if len(values) < expected_length:
        message = "Der LinuxCNC-Interpreter lieferte unvollständige Achskoordinaten."
        raise PreviewError(message, reason="internal_error")
    numbers: list[float] = []
    for value in values[:expected_length]:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            message = "Der LinuxCNC-Interpreter lieferte nichtnumerische Achskoordinaten."
            raise PreviewError(message, reason="internal_error")
        number = float(value)
        if not math.isfinite(number):
            message = "Der LinuxCNC-Interpreter lieferte keine endlichen Achskoordinaten."
            raise PreviewError(message, reason="internal_error")
        numbers.append(number)
    return tuple(numbers)


def _positive_line(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        message = "Die Vorschau enthält keine gültige Quellzeile."
        raise PreviewError(message, reason="internal_error")
    return value


def _nonnegative_integer(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        message = f"Die Vorschau enthält keine gültige {label}."
        raise PreviewError(message, reason="internal_error")
    return value


def _positive_finite_number(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        message = f"{label} muss eine endliche Zahl größer als Null sein."
        raise PreviewError(message, reason="internal_error")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        message = f"{label} muss eine endliche Zahl größer als Null sein."
        raise PreviewError(message, reason="internal_error")
    return number


def _nonnegative_finite_number(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        message = f"{label} muss eine endliche Zahl größer oder gleich Null sein."
        raise PreviewError(message, reason="internal_error")
    number = float(value)
    if not math.isfinite(number) or number < 0:
        message = f"{label} muss eine endliche Zahl größer oder gleich Null sein."
        raise PreviewError(message, reason="internal_error")
    return number


def _validate_program_name(name: str) -> None:
    if not isinstance(name, str) or not _PROGRAM_NAME_PATTERN.fullmatch(name):
        message = "Der Programmname ist ungültig."
        raise PreviewError(message, reason="invalid_params")


def _validate_max_deviation(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        message = "max_deviation_mm muss eine endliche Zahl größer als Null sein."
        raise PreviewError(message, reason="invalid_params")
    deviation = float(value)
    if not math.isfinite(deviation) or deviation <= 0:
        message = "max_deviation_mm muss eine endliche Zahl größer als Null sein."
        raise PreviewError(message, reason="invalid_params")
    return deviation


def _validated_context(context: PreviewContext) -> PreviewContext:
    if not isinstance(context, PreviewContext):
        message = "Der Vorschaukontext ist ungültig."
        raise PreviewError(message, reason="invalid_params")
    active_wcs = context.active_wcs
    if active_wcs is not None:
        normalized_wcs = active_wcs.lower()
        if normalized_wcs not in COORDINATE_SYSTEMS:
            message = "Das aktive Werkstückkoordinatensystem ist ungültig."
            raise PreviewError(message, reason="invalid_params")
        active_wcs = normalized_wcs
    if not isinstance(context.initialization_code, str):
        message = "Der Vorschau-Initialisierungscode ist ungültig."
        raise PreviewError(message, reason="invalid_params")
    if context.parameter_file is not None and not isinstance(context.parameter_file, Path):
        message = "Die Vorschau-Parameterdatei ist ungültig."
        raise PreviewError(message, reason="invalid_params")
    tool_table = _validated_tool_table(context.tool_table)
    wcs_offset = _context_offset(context.wcs_offset_mm, "WCS-Offset")
    tool_offset = _context_offset(context.tool_length_offset_mm, "Werkzeuglängenkorrektur")
    dry_run_lift = _nonnegative_finite_number(context.dry_run_z_lift_mm, "Probelauf-Z-Abstand")
    return PreviewContext(
        active_wcs=active_wcs,
        parameter_file=context.parameter_file,
        initialization_code=context.initialization_code,
        wcs_offset_mm=wcs_offset,
        tool_length_offset_mm=tool_offset,
        dry_run_z_lift_mm=dry_run_lift,
        tool_table=tool_table,
    )


def _context_offset(value: object, label: str) -> tuple[float, float, float]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        message = f"{label} muss drei endliche Koordinaten enthalten."
        raise PreviewError(message, reason="invalid_params")
    if len(value) != 3:
        message = f"{label} muss drei endliche Koordinaten enthalten."
        raise PreviewError(message, reason="invalid_params")
    coordinates = _numeric_tuple(value, expected_length=3)
    return cast(tuple[float, float, float], coordinates)


def _validated_tool_table(value: object) -> dict[int, tuple[object, ...]]:
    if not isinstance(value, Mapping):
        message = "Die Vorschau-Werkzeugtabelle ist ungültig."
        raise PreviewError(message, reason="invalid_params")
    normalized: dict[int, tuple[object, ...]] = {}
    for pocket, tool in value.items():
        pocket_number = _nonnegative_integer(pocket, "Werkzeugtaschennummer")
        if not isinstance(tool, tuple) or len(tool) != len(_EMPTY_TOOL):
            message = "Die Vorschau-Werkzeugtabelle enthält ein ungültiges Werkzeugformat."
            raise PreviewError(message, reason="invalid_params")
        normalized[pocket_number] = tool
    return normalized


def _initialization_code(base_code: str, context: PreviewContext) -> str:
    parts = [base_code.strip()]
    if context.active_wcs is not None:
        parts.append(context.active_wcs.upper())
    if context.initialization_code.strip():
        parts.append(context.initialization_code.strip())
    return " ".join(part for part in parts if part)


def _as_utc_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _validate_preview_document(
    configured_validator: PreviewSchemaValidator | object | None,
    document: dict[str, object],
) -> None:
    validator = configured_validator or _default_schema_validator()
    public_validator = getattr(validator, "validate_preview", None)
    if callable(public_validator):
        public_validator(document)
        return
    # M4 ergänzt validate_preview an ApiSchemaValidator. Der Fallback hält das
    # Kernmodul während des schema-first Zwischenstands funktional.
    internal_validator = getattr(validator, "_validate", None)
    if callable(internal_validator):
        internal_validator(document, "preview.schema.json")
        return
    message = "Der konfigurierte API-Validator kann Vorschauen nicht validieren."
    raise PreviewError(message, reason="internal_error")


def _default_schema_validator() -> object:
    from api.schemas import ApiSchemaValidator

    return ApiSchemaValidator()


def _parse_result(result: object) -> tuple[int, int | None]:
    if not isinstance(result, Sequence) or isinstance(result, (str, bytes)) or len(result) < 2:
        message = "Der LinuxCNC-Interpreter lieferte kein gültiges Parsergebnis."
        raise PreviewError(message, reason="internal_error")
    result_code = result[0]
    result_line = result[1]
    if isinstance(result_code, bool) or not isinstance(result_code, int):
        message = "Der LinuxCNC-Interpreter lieferte keinen gültigen Ergebniscode."
        raise PreviewError(message, reason="internal_error")
    line: int | None
    if isinstance(result_line, bool) or not isinstance(result_line, int) or result_line < 1:
        line = None
    else:
        line = result_line
    return result_code, line


def _minimum_error_code(gcode: ModuleType) -> int:
    value = getattr(gcode, "MIN_ERROR", 1)
    if isinstance(value, bool) or not isinstance(value, int):
        return 1
    return value


def _interpreter_error_message(gcode: ModuleType, result_code: int) -> str:
    strerror = getattr(gcode, "strerror", None)
    if callable(strerror):
        try:
            message = strerror(result_code)
        except Exception:
            message = None
        if isinstance(message, str) and message.strip():
            return message.strip()
    return "Der LinuxCNC-Interpreter hat einen G-Code-Fehler gemeldet."


def _line_from_exception(error: BaseException) -> int | None:
    match = re.search(r"(?:line|zeile)\s*(?:number|nummer)?\s*[:#]?\s*(\d+)", str(error), re.I)
    if match is None:
        return None
    line = int(match.group(1))
    return line if line > 0 else None


def _arc_axes(plane: int) -> tuple[int, int]:
    if plane == 1:
        return 0, 1
    if plane == 3:
        return 2, 0
    return 1, 2


def _arc_sweep(
    start_x: float,
    start_y: float,
    end_x: float,
    end_y: float,
    center_x: float,
    center_y: float,
    rotation: int,
) -> float:
    """Berechne denselben gerichteten Bogenwinkel wie ``gcode.arc_to_segments``."""
    theta_start = math.atan2(start_y - center_y, start_x - center_x)
    theta_end = math.atan2(end_y - center_y, end_x - center_x)
    identical_endpoints = math.isclose(start_x, end_x, abs_tol=1e-12) and math.isclose(
        start_y, end_y, abs_tol=1e-12
    )
    if rotation < 0:
        if theta_start < theta_end:
            theta_end -= 2.0 * math.pi
        if identical_endpoints:
            theta_end -= 2.0 * math.pi
        if rotation < -1:
            theta_end += 2.0 * math.pi * (rotation + 1)
    else:
        if theta_start > theta_end:
            theta_end += 2.0 * math.pi
        if identical_endpoints:
            theta_end += 2.0 * math.pi
        if rotation > 1:
            theta_end += 2.0 * math.pi * (rotation - 1)
    return abs(theta_end - theta_start)
