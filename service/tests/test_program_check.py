"""Startprüfung: Welche Befunde sperren den Start, welche verlangen eine Bestätigung? (ADR-0026)"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from config.profile import MachineProfile, load_profile
from core.preview.job import (
    Extent,
    ParameterUse,
    PreviewError,
    Seconds,
    Summary,
    ToolData,
    UsedTool,
    WrongLength,
)
from core.program_check import Finding, Origin, ProgramCheck, find_problems, seconds_of, tools_of

INSIDE = (Extent(0.0, 400.0), Extent(10.0, 20.0), Extent(-120.0, 0.0))
"""Verfahrweg im Simulatorprofil: X 0 bis 400, Y 0 bis 300, Z -120 bis 0."""


@pytest.fixture
def profile(repository_root: Path) -> MachineProfile:
    return load_profile(repository_root / "profiles" / "sim.toml")


TOOLS = {5: ToolData(5, 50.0, 6.0), 7: ToolData(7, 0.0, 6.0)}
"""T5 ist 50 mm lang, T7 hat noch keine Länge."""


def _find(
    profile: MachineProfile,
    preview: Summary | PreviewError,
    tools: Mapping[int, ToolData] | None = None,
    *,
    unsafe: tuple[int, str] | None = None,
    wcs: str = "g54",
    last_wcs: str | None = None,
) -> tuple[Finding, ...]:
    return find_problems(preview, unsafe, profile.axes, tools or {}, wcs, last_wcs)


# ---- Verfahrweg ----------------------------------------------------------------------------------


def test_a_program_that_fits_has_no_findings(profile: MachineProfile) -> None:
    assert _find(profile, Summary(INSIDE)) == ()


@pytest.mark.parametrize(
    ("extent", "message", "line"),
    [
        (
            Extent(0.0, 412.3, None, 17),
            "Achse X fährt bis 412,3 mm. Erlaubt sind 0 bis 400 mm.",
            17,
        ),
        (Extent(-0.5, 5.0, 3, 9), "Achse X fährt bis -0,5 mm. Erlaubt sind 0 bis 400 mm.", 3),
        (
            Extent(0.0, 400.0002, None, 4),
            "Achse X fährt bis 400,0002 mm. Erlaubt sind 0 bis 400 mm.",
            4,
        ),
    ],
)
def test_leaving_the_travel_blocks_the_start(
    profile: MachineProfile, extent: Extent, message: str, line: int
) -> None:
    """# SAFETY: LinuxCNC merkte es erst mitten im Programm, bei Bögen erst hinter der Grenze."""
    (finding,) = _find(profile, Summary((extent, *INSIDE[1:])))

    assert (finding.code, finding.message, finding.line) == ("travel_exceeded", message, line)
    assert finding.blocks


def test_every_axis_is_checked_on_both_sides(profile: MachineProfile) -> None:
    far = Extent(-1000.0, 1000.0, 1, 2)

    findings = _find(profile, Summary((far, far, far)))

    assert [finding.message.split()[1] for finding in findings] == ["X", "X", "Y", "Y", "Z", "Z"]


def test_rounding_at_the_limit_is_no_finding(profile: MachineProfile) -> None:
    """G53 G0 Z0 endet je nach Nullpunkt bei 0,00000000000001. LinuxCNC hat dieselbe Luft (B-76)."""
    extents = (Extent(-1e-9, 400.0 + 1e-9), INSIDE[1], Extent(-120.0001, 0.0001))

    assert _find(profile, Summary(extents)) == ()


# ---- Werkzeuge -----------------------------------------------------------------------------------


def test_every_missing_tool_is_named(
    profile: MachineProfile,
) -> None:
    """Sonst käme der nächste fehlende erst beim nächsten Versuch zum Vorschein."""
    missing = (UsedTool(9, 4), UsedTool(12, 30))
    preview = Summary(INSIDE, tools=(UsedTool(5, 1), UsedTool(9, 4)), missing_tools=missing)

    findings = _find(profile, preview, TOOLS)

    assert [(finding.code, finding.line) for finding in findings] == [
        ("tool_missing", 4),
        ("tool_missing", 30),
    ]
    assert "T9" in findings[0].message
    assert all(finding.blocks for finding in findings)
    assert tools_of(preview, TOOLS) == ((5, 50.0), (9, None))


def test_a_tool_that_is_already_in_the_spindle_may_be_missing_as_well(
    profile: MachineProfile,
) -> None:
    """# SAFETY: Der Interpreter vermisst nur, was das Programm verlangt. T3 war gelöscht, die
    Prüfung meldete nichts, und die Achse stand um seine ganze Länge zu tief."""
    preview = Summary(INSIDE, tools=(UsedTool(3, 2),), without_length=(UsedTool(3, 2),))

    (finding,) = _find(profile, preview, TOOLS)

    assert (finding.code, finding.line, finding.blocks) == ("tool_missing", 2, True)
    assert "T3" in finding.message


@pytest.mark.parametrize(
    ("tools", "expected"),
    [
        # Ein Werkzeug ohne G43: Der Nullpunkt ist mit ihm gesetzt, die Länge zählt nicht.
        ((UsedTool(7, 2),), []),
        ((UsedTool(5, 1), UsedTool(7, 2)), [2]),
        ((UsedTool(5, 1),), []),
    ],
)
def test_a_tool_without_length_must_be_confirmed(
    profile: MachineProfile,
    tools: tuple[UsedTool, ...],
    expected: list[int],
) -> None:
    """# SAFETY: Mit Länge 0 führe es um seine ganze Länge zu tief."""
    findings = _find(profile, Summary(INSIDE, tools=tools), TOOLS)

    assert [finding.line for finding in findings] == expected
    for finding in findings:
        assert finding.code == "tool_length_zero"
        assert not finding.blocks


@pytest.mark.parametrize(
    ("number", "words"),
    [
        (7, "Werkzeug T7 hat in der Werkzeugtabelle die Länge 0."),
        (5, "mit der Länge 0"),  # G43 H7: die Länge eines anderen
        (0, "kein Werkzeug in der Spindel"),  # so ist es nach jedem Neustart
    ],
)
def test_compensating_with_nothing_must_be_confirmed(
    profile: MachineProfile, number: int, words: str
) -> None:
    """# SAFETY: Das Programm verlässt sich auf eine Länge, und LinuxCNC rechnet mit 0."""
    tools = (UsedTool(number, 1),) if number else ()
    preview = Summary(INSIDE, tools=tools, without_length=(UsedTool(number, 4),))

    (finding,) = _find(profile, preview, TOOLS)

    assert (finding.code, finding.line, finding.blocks) == ("tool_length_zero", 4, False)
    assert words in finding.message
    assert tools_of(preview, TOOLS) == tuple(
        (used.number, TOOLS[used.number].length_mm) for used in tools
    )


def test_the_length_of_another_tool_must_be_confirmed(profile: MachineProfile) -> None:
    """# SAFETY: Nach dem Wechsel fehlt ein G43. Die Spitze steht 38 mm zu tief."""
    preview = Summary(
        INSIDE,
        tools=(UsedTool(6, 1), UsedTool(5, 8)),
        wrong_lengths=(WrongLength(5, 9, 12.0, 50.0),),
    )
    tools = {**TOOLS, 6: ToolData(6, 12.0, 3.0)}

    (finding,) = _find(profile, preview, tools)

    assert (finding.code, finding.line, finding.blocks) == ("tool_length_mismatch", 9, False)
    assert "T5" in finding.message
    assert "12 mm" in finding.message and "50 mm" in finding.message
    without = replace(preview, wrong_lengths=(WrongLength(0, 9, 12.0, 0.0),))
    (finding,) = _find(profile, without, tools)
    assert "ohne Werkzeug" in finding.message
    # Setzt das Programm selbst Längen, kennt die Vorschau sie nicht. Das ist schon ein Befund.
    changing = replace(preview, tool_table_line=3)
    assert [found.code for found in _find(profile, changing, tools)] == ["tool_table_changed"]


# ---- Übrige Befunde ------------------------------------------------------------------------------


def test_dangerous_code_blocks_the_start(profile: MachineProfile) -> None:
    """# SAFETY: Auch dann, wenn die Vorschau daran nicht scheitert."""
    for preview in (Summary(INSIDE), PreviewError("Probe", line=3)):
        (finding,) = _find(profile, preview, unsafe=(3, "Sie schreibt eine Datei."))

        assert (finding.code, finding.line, finding.blocks) == ("unsafe_code", 3, True)


def test_without_a_preview_nothing_is_checked_and_that_must_be_confirmed(
    profile: MachineProfile,
) -> None:
    (finding,) = _find(profile, PreviewError("Probe.", line=12))

    assert (finding.code, finding.line, finding.blocks) == ("preview_failed", 12, False)
    assert finding.message == "Verfahrweg und Werkzeuge sind nicht geprüft. Probe."
    assert finding.text == f"Zeile 12: {finding.message}"


@pytest.mark.parametrize(
    ("unknown", "code"),
    [
        ({"probing_line": 8}, "probing"),
        ({"tool_table_line": 8}, "tool_table_changed"),
        ({"unset_parameter": ParameterUse("#100", 8)}, "unset_parameter"),
    ],
)
def test_what_no_preview_can_know_must_be_confirmed(
    profile: MachineProfile, unknown: dict[str, Any], code: str
) -> None:
    """# SAFETY: Die Bahn passt, aber die Maschine fährt vielleicht eine andere."""
    (finding,) = _find(profile, Summary(INSIDE, **unknown))

    assert (finding.code, finding.line, finding.blocks) == (code, 8, False)


@pytest.mark.parametrize(
    ("last_wcs", "wcs", "found"),
    [(None, "g55", False), ("g55", "g55", False), ("g55", "g54", True)],
)
def test_another_zero_point_than_last_time_must_be_confirmed(
    profile: MachineProfile, last_wcs: str | None, wcs: str, found: bool
) -> None:
    """# SAFETY: Nach M2 gilt G54. Derselbe Start führte dann an einen anderen Ort (B-75)."""
    findings = _find(profile, Summary(INSIDE), wcs=wcs, last_wcs=last_wcs)

    assert [finding.code for finding in findings] == (["wcs_changed"] if found else [])
    if found:
        assert "G55" in findings[0].message and "G54" in findings[0].message
        assert not findings[0].blocks


def test_blocking_findings_come_first(
    profile: MachineProfile,
) -> None:
    preview = Summary(
        (Extent(0.0, 900.0, None, 9), *INSIDE[1:]),
        without_length=(UsedTool(7, 2),),
        missing_tools=(UsedTool(9, 4),),
        probing_line=8,
    )

    findings = _find(profile, preview, TOOLS, wcs="g54", last_wcs="g55")

    assert [finding.blocks for finding in findings] == [True, True, False, False, False]


# ---- Ergebnis ------------------------------------------------------------------------------------


def _check(profile: MachineProfile, *findings: Finding) -> ProgramCheck:
    origin = Origin("g54", {"x": 1.0, "y": 2.0, "z": -3.0}, 0.0, False, None)
    return ProgramCheck("part.ngc", 7, findings, origin, profile.axes)


def test_every_finding_to_confirm_must_be_named(profile: MachineProfile) -> None:
    """# SAFETY: Verlangt wird genau, was in der Prüfung steht, egal was die Oberfläche schickt."""
    probing, length = Finding("probing", "a"), Finding("tool_length_zero", "b")
    check = _check(profile, probing, length)

    assert check.blocking is None
    assert check.unconfirmed([]) is probing
    assert check.unconfirmed(["probing"]) is length
    assert check.unconfirmed(["probing", "tool_length_zero"]) is None
    blocked = _check(profile, Finding("tool_missing", "c"))
    assert blocked.blocking is not None
    assert blocked.unconfirmed(["tool_missing"]) is None


def test_checks_differ_even_with_the_same_content(profile: MachineProfile) -> None:
    assert _check(profile).check_id != _check(profile).check_id


@pytest.mark.parametrize(
    ("feed", "rapid", "expected"), [(1.0, 1.0, 13.0), (0.5, 1.0, 23.0), (1.0, 0.0, None)]
)
def test_the_duration_follows_the_overrides(
    feed: float, rapid: float, expected: float | None
) -> None:
    preview = Summary(INSIDE, seconds=Seconds(feed=10.0, rapid=2.0, dwell=1.0))

    assert seconds_of(preview, feed, rapid) == expected
    assert seconds_of(PreviewError("Probe"), feed, rapid) is None
