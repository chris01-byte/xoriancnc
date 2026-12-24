"""Tests der serverseitigen LinuxCNC-Bahnvorschau."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import cast

import pytest

from api.schemas import ApiSchemaValidator
from core.preview import (
    CapturedMove,
    LinuxCncPreviewInterpreter,
    PreviewCapture,
    PreviewContext,
    PreviewError,
    PreviewService,
    PreviewTool,
    PreviewUnavailableError,
)
from core.state_machine import (
    COORDINATE_SYSTEMS,
    PROGRAM_START_CODES,
    SKIPS_OPTIONAL_BLOCKS,
)


class _CaptureInterpreter:
    """Ein LinuxCNC-freier Interpreter-Fake für die JSON-Aufbereitung."""

    def __init__(self, capture: PreviewCapture) -> None:
        self.capture = capture
        self.calls: list[tuple[Path, float]] = []

    def render(self, program_path: Path, max_deviation_mm: float) -> PreviewCapture:
        self.calls.append((program_path, max_deviation_mm))
        return self.capture


def test_preview_document_is_schema_valid_and_groups_path_points(tmp_path: Path) -> None:
    """Interpreterdaten werden als vollständiges, direkt renderbares Vertrags-JSON ausgegeben."""
    program = _program(tmp_path)
    interpreter = _CaptureInterpreter(
        PreviewCapture(
            moves=(
                CapturedMove(
                    motion="rapid",
                    line=6,
                    tool=3,
                    points_mm=((0.0, 0.0, 15.0), (10.0, 20.0, 15.0)),
                ),
                CapturedMove(
                    motion="feed",
                    line=7,
                    tool=3,
                    points_mm=((10.0, 20.0, 15.0), (10.0, 20.0, -5.0)),
                    feed_rate_mm_min=200.0,
                ),
                CapturedMove(
                    motion="feed",
                    line=7,
                    tool=3,
                    points_mm=((10.0, 20.0, -5.0), (70.0, 20.0, -5.0)),
                    feed_rate_mm_min=200.0,
                ),
            ),
            tools=(PreviewTool(tool=3, first_line=4),),
        )
    )
    service = PreviewService(
        interpreter,
        clock=lambda: datetime(2026, 7, 10, 12, 0, tzinfo=UTC),
    )

    preview = service.generate("nut.ngc", program)

    ApiSchemaValidator().validate_preview(preview)
    assert interpreter.calls == [(program, 0.05)]
    assert preview["generated_at"] == "2026-07-10T12:00:00.000Z"
    assert preview["bounds"] == {
        "min": [0.0, 0.0, -5.0],
        "max": [70.0, 20.0, 15.0],
    }
    assert preview["tools"] == [{"tool": 3, "first_line": 4}]
    assert preview["stats"] == {
        "length_feed_mm": 80.0,
        "length_rapid_mm": pytest.approx(22.36068),
        "estimated_seconds": 24.0,
        "path_count": 2,
    }
    paths = cast(list[dict[str, object]], preview["paths"])
    assert paths[1] == {
        "motion": "feed",
        "line": 7,
        "tool": 3,
        "points": [10.0, 20.0, 15.0, 10.0, 20.0, -5.0, 70.0, 20.0, -5.0],
    }


def test_dry_run_preview_lifts_only_server_generated_geometry(tmp_path: Path) -> None:
    """Die Probelaufansicht erhält einen Profilabstand, ohne UI-G-Code-Logik."""
    service = PreviewService(
        _CaptureInterpreter(
            PreviewCapture(
                moves=(
                    CapturedMove(
                        motion="feed",
                        line=2,
                        tool=0,
                        points_mm=((0.0, 0.0, -5.0), (10.0, 0.0, -5.0)),
                        feed_rate_mm_min=100.0,
                    ),
                )
            )
        )
    )

    preview = service.generate(
        "nut.ngc", _program(tmp_path), context=PreviewContext(dry_run_z_lift_mm=10.0)
    )

    paths = cast(list[dict[str, object]], preview["paths"])
    assert paths[0]["points"] == [0.0, 0.0, 5.0, 10.0, 0.0, 5.0]


@pytest.mark.parametrize("deviation", [0.0, -0.1, float("inf"), float("nan")])
def test_rejects_invalid_preview_tolerance_before_running_interpreter(
    tmp_path: Path,
    deviation: float,
) -> None:
    """Ungültige Tessellierungsparameter erreichen den Interpreter nicht."""
    interpreter = _CaptureInterpreter(PreviewCapture(moves=()))
    service = PreviewService(interpreter)

    with pytest.raises(PreviewError) as error:
        service.generate("nut.ngc", _program(tmp_path), max_deviation_mm=deviation)

    assert error.value.reason == "invalid_params"
    assert interpreter.calls == []


def test_linuxcnc_interpreter_tessellates_arcs_on_the_server_and_applies_context(
    tmp_path: Path,
) -> None:
    """Die gcode-Grenze liefert einen Polygonzug; die UI erhält nie einen Bogenparameter."""
    gcode = _FakeGcode()
    interpreter = LinuxCncPreviewInterpreter(module_loader=_modules(gcode))
    service = PreviewService(interpreter)

    preview = service.generate(
        "nut.ngc",
        _program(tmp_path),
        context=PreviewContext(
            active_wcs="g55",
            initialization_code="G43 H3",
            wcs_offset_mm=(1.0, 2.0, 3.0),
            tool_length_offset_mm=(4.0, 5.0, 6.0),
        ),
    )

    assert gcode.parse_arguments is not None
    # SAFETY: So beginnt auch das Programm (B-67).
    assert gcode.parse_arguments[2] == PROGRAM_START_CODES
    assert gcode.parse_arguments[3] == "G55 G43 H3"
    assert gcode.arc_divisions is not None
    assert gcode.arc_divisions > 3
    paths = cast(list[dict[str, object]], preview["paths"])
    assert paths[0]["motion"] == "rapid"
    assert paths[1]["motion"] == "feed"
    assert len(cast(list[float], paths[1]["points"])) == 9
    assert cast(list[float], paths[0]["points"])[0:3] == [5.0, 7.0, 9.0]
    ApiSchemaValidator().validate_preview(preview)


def test_the_preview_skips_what_the_machine_skips(tmp_path: Path) -> None:
    """# SAFETY: Ein gezeichnetes, aber übersprungenes Abheben wäre eine Fahrt durchs Werkstück."""
    gcode = _FakeGcode()
    PreviewService(LinuxCncPreviewInterpreter(module_loader=_modules(gcode))).generate(
        "nut.ngc", _program(tmp_path)
    )

    assert gcode.parse_arguments is not None
    canon = cast(SimpleNamespace, gcode.parse_arguments[1])
    # Genau das stellt der Maschinenprozess vor jedem Start ein.
    assert canon.get_block_delete() is SKIPS_OPTIONAL_BLOCKS is True


@pytest.mark.parametrize("wcs", COORDINATE_SYSTEMS)
def test_every_coordinate_system_has_a_preview(tmp_path: Path, wcs: str) -> None:
    gcode = _FakeGcode()
    PreviewService(LinuxCncPreviewInterpreter(module_loader=_modules(gcode))).generate(
        "nut.ngc", _program(tmp_path), context=PreviewContext(active_wcs=wcs)
    )

    assert gcode.parse_arguments is not None
    assert gcode.parse_arguments[3] == wcs.upper()


def test_linuxcnc_interpreter_reports_its_error_text_and_line(tmp_path: Path) -> None:
    """Ein G-Code-Fehler wird mit seiner vom Interpreter gemeldeten Zeile weitergereicht."""
    gcode = _FailingGcode()
    interpreter = LinuxCncPreviewInterpreter(module_loader=_modules(gcode))

    with pytest.raises(PreviewError) as error:
        interpreter.render(_program(tmp_path), 0.05)

    assert error.value.reason == "program_invalid"
    assert error.value.line == 12
    assert str(error.value) == "Ungültiger G-Code-Befehl."


def test_preview_service_keeps_interpreter_exception_line(tmp_path: Path) -> None:
    """Auch Exceptions eines injizierten Interpreters erscheinen mit brauchbarer Zeilennummer."""
    service = PreviewService(_BrokenInterpreter())

    with pytest.raises(PreviewError) as error:
        service.generate("nut.ngc", _program(tmp_path))

    assert error.value.line == 17
    assert error.value.reason == "program_invalid"


def _program(tmp_path: Path) -> Path:
    path = tmp_path / "nut.ngc"
    path.write_text("G21\nM2\n", encoding="utf-8")
    return path


class _FakeGcode:
    MIN_ERROR = 1

    def __init__(self) -> None:
        self.arc_divisions: int | None = None
        self.parse_arguments: tuple[object, ...] | None = None

    def parse(self, *arguments: object) -> tuple[int, int]:
        self.parse_arguments = arguments
        canon = cast(object, arguments[1])
        _call(canon, "next_line", SimpleNamespace(sequence_number=4))
        _call(canon, "change_tool", 3)
        _call(canon, "straight_traverse", 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        _call(canon, "next_line", SimpleNamespace(sequence_number=5))
        _call(canon, "set_feed_rate", 100.0 / 25.4)
        _call(
            canon,
            "arc_feed",
            0.0,
            1.0,
            0.0,
            0.0,
            1,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
        )
        return (1, 5)

    def arc_to_segments(self, _canon: object, *arguments: object) -> list[tuple[float, ...]]:
        self.arc_divisions = cast(int, arguments[-1])
        return [
            (0.70710678, 0.70710678, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            (0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        ]


class _FailingGcode:
    MIN_ERROR = 1

    @staticmethod
    def parse(*_arguments: object) -> tuple[int, int]:
        return (2, 12)

    @staticmethod
    def arc_to_segments(*_arguments: object) -> list[tuple[float, ...]]:
        return []

    @staticmethod
    def strerror(_result: int) -> str:
        return "Ungültiger G-Code-Befehl."


class _BrokenInterpreter:
    @staticmethod
    def render(_program_path: Path, _max_deviation_mm: float) -> PreviewCapture:
        raise RuntimeError("line 17: syntax error")


def _call(receiver: object, method_name: str, *arguments: object) -> None:
    method = getattr(receiver, method_name)
    method(*arguments)


@pytest.mark.parametrize("available_polls", [0, 1, 2])
def test_the_interpreter_only_runs_with_the_tool_data_of_linuxcnc(
    tmp_path: Path, available_polls: int
) -> None:
    """Sonst griffe er beim ersten Werkzeug ins Leere, und der ganze Service stürzte ab.

    LinuxCNC bindet sie beim ersten ``poll()`` ein. Fehlen sie, scheitert erst das zweite.
    """
    steps: list[str] = []

    def poll() -> None:
        steps.append("poll")
        if len(steps) > available_polls:
            raise SystemError("returned NULL without setting an exception")

    def parse(*_: object) -> tuple[int, int]:
        steps.append("parse")
        return 0, 0

    gcode = SimpleNamespace(parse=parse, arc_to_segments=lambda *_: [], MIN_ERROR=5)
    interpreter = LinuxCncPreviewInterpreter(module_loader=_modules(gcode, poll))

    if available_polls == 2:
        interpreter.render(_program(tmp_path), 0.05)
        assert steps == ["poll", "poll", "parse"]
    else:
        with pytest.raises(PreviewUnavailableError):
            interpreter.render(_program(tmp_path), 0.05)
        assert "parse" not in steps


def _modules(gcode: object, poll: Callable[[], None] = lambda: None) -> Callable[[str], ModuleType]:
    """Ersetze die beiden Python-Module, die LinuxCNC mitbringt."""
    linuxcnc = SimpleNamespace(stat=lambda: SimpleNamespace(poll=poll))
    return lambda name: cast(ModuleType, {"gcode": gcode, "linuxcnc": linuxcnc}[name])
