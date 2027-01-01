"""Startprüfung: Welche Befunde sperren den Start, welche verlangen eine Bestätigung? (ADR-0026)"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, get_args

import pytest

from config.profile import MachineProfile, SpindleProfile, load_profile
from core.preview.job import (
    Extent,
    OtherZero,
    ParameterUse,
    PreviewError,
    Seconds,
    SidewaysOffset,
    SlantingMove,
    SpindleSpeed,
    Summary,
    Unsupported,
    UnsupportedKind,
    UsedTool,
    WrongLength,
)
from core.preview.program_text import SpindleUse
from core.program_check import (
    Finding,
    FindingCode,
    Origin,
    ProgramCheck,
    Situation,
    find_problems,
    has_asked_about_the_table,
    seconds_of,
    tools_of,
)
from core.tool_data import AbortedChange, ToolData
from core.work_place import Area, Leg, Meeting, Program, WorkPlace
from core.zeroed_with import OtherLength, ZeroedWith

INSIDE = (Extent(0.0, 400.0), Extent(10.0, 20.0), Extent(-120.0, 0.0))
"""Verfahrweg im Simulatorprofil: X 0 bis 400, Y 0 bis 300, Z -120 bis 0."""
UNSET = ParameterUse("#100", 3)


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
    **situation: Any,
) -> tuple[Finding, ...]:
    # Sonst rechnet LinuxCNC genau mit der Tabelle, die der Bediener sieht.
    situation = {"stored_tools": tools or {}, **situation}
    return find_problems(preview, unsafe, profile.axes, tools or {}, Situation(**situation))


# ---- Der Taster in der Spindel -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("turning", "situation", "line"),
    [
        # Viele Programme für ein einziges Werkzeug wechseln gar nicht.
        ({99: 3}, {"in_spindle": 99}, 3),
        ({5: 3, 99: 8}, {"in_spindle": 5}, 8),
        ({5: 3}, {"in_spindle": 99}, None),
        ({0: 3}, {"in_spindle": 0}, None),
        ({0: 3}, {"in_spindle": 0, "last_tools": (99,)}, 3),
        # Eine Aufforderung war noch offen, als die Steuerung endete (B-361).
        ({0: 3}, {"in_spindle": 0, "last_tools": (1, 99)}, 3),
        ({0: 3}, {"in_spindle": 0, "last_tools": (5,)}, None),
        ({5: 3}, {"in_spindle": 5, "aborted": AbortedChange((99,), 5)}, 3),
        ({7: 3}, {"in_spindle": 5, "aborted": AbortedChange((99,), 5)}, None),
        ({}, {"in_spindle": 99}, None),
    ],
)
def test_no_program_turns_the_probe(
    profile: MachineProfile, turning: dict[int, int], situation: dict[str, Any], line: int | None
) -> None:
    """# SAFETY: Sie risse Taster und Kabel ab. Der Echtzeitteil hält sie zwar zurück, aber erst
    mitten im Programm."""
    preview = Summary(INSIDE, turning_tools=tuple(UsedTool(n, at) for n, at in turning.items()))

    found = _find(profile, preview, TOOLS, probe_tool=99, **situation)

    blocked = [finding for finding in found if finding.code == "probe_in_spindle"]
    assert [finding.line for finding in blocked] == ([] if line is None else [line])
    assert all(finding.blocks and "T99, de" in finding.message for finding in blocked)
    # Ohne Taster im Profil ist T99 ein Werkzeug wie jedes andere.
    codes = {finding.code for finding in _find(profile, preview, TOOLS, **situation)}
    assert "probe_in_spindle" not in codes


@pytest.mark.parametrize(
    ("feeding", "turning", "situation", "line", "says"),
    [
        ({99: 4}, {}, {"in_spindle": 99}, 4, "Es tastet mit ihm nichts an."),
        ({5: 4, 99: 9}, {}, {"in_spindle": 5}, 9, "mit T99, dem Taster"),
        ({5: 4}, {}, {"in_spindle": 99}, None, ""),
        ({0: 4}, {}, {"in_spindle": 0, "last_tools": (1, 99)}, 4, "vielleicht steckt noch T99"),
        ({0: 4}, {}, {"in_spindle": 0}, None, ""),
        # Dreht sich die Spindel, genügt dieser eine Grund.
        ({99: 4}, {99: 3}, {"in_spindle": 99}, 3, "Das risse ihn und sein Kabel ab."),
    ],
)
def test_no_program_mills_with_the_probe(
    profile: MachineProfile,
    feeding: dict[int, int],
    turning: dict[int, int],
    situation: dict[str, Any],
    line: int | None,
    says: str,
) -> None:
    """# SAFETY: Hat die Spindel einen eigenen Schalter, steht im Programm kein M3. Gefragt war nur,
    ob jemand sie einschaltet, und der Taster fuhr wie ein Fräser in das Teil (B-363)."""
    fed, turned = (
        tuple(UsedTool(number, at) for number, at in tools.items()) for tools in (feeding, turning)
    )
    preview = Summary(INSIDE, feeding_tools=fed, turning_tools=turned)
    found = _find(profile, preview, TOOLS, probe_tool=99, **situation)
    blocked = [finding for finding in found if finding.code == "probe_in_spindle"]
    assert [finding.line for finding in blocked] == ([] if line is None else [line])
    assert all(finding.blocks and says in finding.message for finding in blocked)


@pytest.mark.parametrize(
    ("situation", "begins"),
    [
        ({"in_spindle": 99}, "In der Spindel steckt T99, der Taster. Verfahrweg"),
        (
            {"in_spindle": 5, "aborted": AbortedChange((99,), 5)},
            "In der Spindel steckt vielleicht T99, der Taster. Verfahrweg",
        ),
        ({"in_spindle": 5}, "Verfahrweg"),
    ],
)
def test_without_a_preview_the_question_names_the_probe(
    profile: MachineProfile, situation: dict[str, Any], begins: str
) -> None:
    """# SAFETY: Dann weiß niemand, ob es mit ihm antastet oder fräst."""
    found = _find(profile, PreviewError("Zu lang."), TOOLS, probe_tool=99, **situation)
    (finding,) = [one for one in found if one.code == "preview_failed"]
    assert finding.severity == "confirm"
    assert finding.message.startswith(begins)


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


def test_the_starting_place_alone_is_no_reason_to_refuse(profile: MachineProfile) -> None:
    """Nach der Referenzfahrt kann eine Achse ein paar Mikrometer jenseits ihrer Grenze stehen. Das
    Programm fährt von dort weg, nicht dorthin."""
    extents = (Extent(-0.004, 10.0, None, 2), INSIDE[1], INSIDE[2])

    assert _find(profile, Summary(extents)) == ()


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
        # Es steckt schon, und ein zweites gibt es nicht: Der Nullpunkt ist mit ihm gesetzt.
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
    preview = Summary(INSIDE, tools=tools)
    findings = _find(profile, preview, TOOLS, in_spindle=tools[0].number)

    assert [finding.line for finding in findings] == expected
    for finding in findings:
        assert finding.code == "tool_length_zero"
        assert not finding.blocks


@pytest.mark.parametrize(
    ("in_spindle", "nameless", "expected"),
    [
        (0, True, ["tool_length_zero"]),
        (6, False, ["tool_length_zero"]),
        (0, False, ["tool_length_zero"]),  # Womit Z gesetzt ist, weiß die Steuerung nicht mehr.
        (7, False, []),
    ],
    ids=["began without a number", "another one from before", "after a restart", "the same"],
)
def test_a_tool_before_the_first_change_counts_as_well(
    profile: MachineProfile, in_spindle: int, nameless: bool, expected: list[str]
) -> None:
    """# SAFETY: Ohne eine einzige Länge in der Tabelle fragte nach einem Neustart niemand. War das
    zweite Werkzeug 30 mm länger, fuhr es im Eilgang 25 mm ins Teil."""
    preview = Summary(
        INSIDE,
        tools=(UsedTool(7, 7),),
        uncompensated=(UsedTool(0, 2),) if nameless else (),
    )
    findings = _find(profile, preview, {7: TOOLS[7]}, in_spindle=in_spindle)
    assert [finding.code for finding in findings] == expected


def test_nobody_is_asked_twice_about_one_tool(profile: MachineProfile) -> None:
    """Mit der Länge eines anderen und ohne eine eigene: Dass etwas fehlt, sagt schon die eine."""
    wrong = WrongLength(7, 3, 50.0, 0.0)
    preview = Summary(INSIDE, tools=(UsedTool(7, 2),), wrong_lengths=(wrong,))
    findings = _find(profile, preview, TOOLS)
    assert [finding.code for finding in findings] == ["tool_length_mismatch"]


def test_parking_with_an_empty_spindle_is_no_second_tool(profile: MachineProfile) -> None:
    """Am Ende nimmt „T0 M6“ das Werkzeug heraus, und Z fährt danach noch auf eine Höhe."""
    preview = Summary(INSIDE, tools=(UsedTool(7, 2),), uncompensated=(UsedTool(0, 90),))
    findings = _find(profile, preview, {7: TOOLS[7]}, in_spindle=7)
    assert [finding.code for finding in findings if finding.line != 90] == []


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
    changing = replace(preview, tool_table_line=3, uncompensated=(UsedTool(5, 8),))
    assert [found.code for found in _find(profile, changing, tools)] == ["tool_table_changed"]


def test_a_length_that_nobody_uses_must_be_confirmed(profile: MachineProfile) -> None:
    """# SAFETY: Ist Z mit eingeschalteter Korrektur gesetzt und steht im Programm ein G49, fährt es
    um die ganze Länge zu tief. Die Prüfung sagte dazu nichts, und der Dialog nannte die 50 mm."""
    preview = Summary(INSIDE, tools=(UsedTool(5, 1),), uncompensated=(UsedTool(5, 4),))

    (finding,) = _find(profile, preview, TOOLS)

    assert (finding.code, finding.line, finding.severity) == ("tool_length_unused", 4, "confirm")
    assert "T5" in finding.message and "50 mm" in finding.message and "G43" in finding.message
    # Passt schon die Länge nicht zum Werkzeug, sagt das der andere Befund.
    wrong = replace(preview, wrong_lengths=(WrongLength(5, 9, 0.0, 50.0),))
    assert [found.code for found in _find(profile, wrong, TOOLS)] == ["tool_length_mismatch"]


@pytest.mark.parametrize(
    ("other", "words"),
    [
        (OtherZero(5, 9, 30.0), "T5 30 mm tiefer"),
        (OtherZero(5, 9, -12.5), "T5 12,5 mm höher"),
        (OtherZero(5, 9, None), "Ob T5 gleich weit vorsteht"),
        (OtherZero(0, 9, None), "Ob das Werkzeug gleich weit vorsteht"),
    ],
)
def test_a_tool_that_does_not_fit_the_new_zero_point_must_be_confirmed(
    profile: MachineProfile, other: OtherZero, words: str
) -> None:
    """# SAFETY: Der Bediener bestätigt zu Recht, dass die Spitze am Teil steht. Dass danach ein
    längeres Werkzeug kommt, sagte ihm niemand."""
    (finding,) = _find(profile, Summary(INSIDE, zeroed_otherwise=(other,)), TOOLS)
    assert (finding.code, finding.line) == ("tool_length_mismatch", 9)
    assert finding.severity == "confirm" and words in finding.message


def test_every_tool_in_danger_is_named(profile: MachineProfile) -> None:
    """# SAFETY: Der Dialog nannte nur T6, 12 mm lang. T5 fuhr vorher 50 mm zu tief."""
    preview = Summary(
        INSIDE,
        tools=(UsedTool(5, 1), UsedTool(6, 8)),
        uncompensated=(UsedTool(5, 3), UsedTool(6, 9)),
        wrong_lengths=(WrongLength(6, 9, 0.0, 12.0),),
    )
    findings = _find(profile, preview, {**TOOLS, 6: ToolData(6, 12.0, 3.0)})
    assert {(found.code, found.line) for found in findings} == {
        ("tool_length_unused", 3),
        ("tool_length_mismatch", 9),
    }


def test_two_tools_of_the_same_length_are_both_named(profile: MachineProfile) -> None:
    """Zueinander passen sie. Ob der Nullpunkt mit ihnen gesetzt ist, sagt das nicht."""
    preview = Summary(
        INSIDE,
        tools=(UsedTool(5, 1), UsedTool(6, 8)),
        uncompensated=(UsedTool(5, 3), UsedTool(6, 9)),
    )
    findings = _find(profile, preview, {**TOOLS, 6: ToolData(6, 50.0, 3.0)})
    assert [(found.code, found.line) for found in findings] == [
        ("tool_length_unused", 3),
        ("tool_length_unused", 9),
    ]


@pytest.mark.parametrize(
    ("now", "words"),
    [
        (ToolData(5, 14.0, 6.0), "Länge 14 mm statt 50 mm"),
        (ToolData(5, 50.0, 2.0), "Durchmesser 2 mm statt 6 mm"),
        (ToolData(5, 50.0, 6.0, x_mm=4.0), "Versatz in X 4 mm statt 0 mm"),
        (ToolData(5, 50.0, 6.0, y_mm=-0.25), "Versatz in Y -0,25 mm statt 0 mm"),
        (ToolData(5, 14.0, 2.0), "Länge 14 mm statt 50 mm, Durchmesser 2 mm statt 6 mm"),
    ],
)
def test_a_tool_that_a_program_has_changed_must_be_confirmed(
    profile: MachineProfile, now: ToolData, words: str
) -> None:
    """# SAFETY: „G10 L1“ gilt nach dem Programm weiter. Das nächste fuhr 36 mm zu tief, und für
    die Prüfung passte jede Länge zur anderen."""
    preview = Summary(INSIDE, tools=(UsedTool(5, 3),))
    (finding,) = _find(profile, preview, {5: now}, stored_tools=TOOLS)
    assert (finding.code, finding.line, finding.severity) == ("tool_data_differs", 3, "confirm")
    assert f"anders als die Werkzeugtabelle: {words}." in finding.message


def test_only_what_the_program_uses_and_the_table_does_not_say_is_a_question(
    profile: MachineProfile,
) -> None:
    changed = {5: ToolData(5, 14.0, 6.0), 7: TOOLS[7], 9: ToolData(9, 20.0, 3.0)}

    def asks(preview: Summary | PreviewError) -> list[tuple[str, int | None]]:
        findings = _find(profile, preview, changed, stored_tools=TOOLS)
        return [(f.message[:30], f.line) for f in findings if f.code == "tool_data_differs"]

    assert asks(Summary(INSIDE, tools=(UsedTool(7, 1),))) == []
    # T9 hat ein Programm angelegt. In der Tabelle sucht es der Bediener vergeblich.
    assert asks(Summary(INSIDE, tools=(UsedTool(9, 4),))) == [("T9 steht nicht in der Werkzeug", 4)]
    # Ohne Vorschau weiß niemand, welche es benutzt.
    without = asks(PreviewError("Zu lang."))
    assert without == [
        ("LinuxCNC rechnet bei T5 anders", None),
        ("T9 steht nicht in der Werkzeug", None),
    ]
    # So genau misst niemand.
    rounded = {5: ToolData(5, 50.0004, 6.0)}
    assert (
        _find(profile, Summary(INSIDE, tools=(UsedTool(5, 1),)), rounded, stored_tools=TOOLS) == ()
    )


def test_a_tool_that_became_shorter_since_z_was_zeroed_must_be_confirmed(
    profile: MachineProfile,
) -> None:
    """# SAFETY: Entweder die Länge oder der Nullpunkt stimmt nicht mehr, und beides fährt zu tief.
    Nur wer einen anderen Fräser eingesetzt hat, darf bestätigen (B-311)."""
    found = (OtherLength(ZeroedWith(7, -86.25, 2, 36.25), 30.0),)
    for preview in (Summary(INSIDE, tools=(UsedTool(5, 1),)), PreviewError("Zu lang.")):
        *_, finding = _find(profile, preview, TOOLS, shortened=found)
        assert (finding.code, finding.line, finding.severity) == (
            "tool_length_changed",
            None,
            "confirm",
        )
        assert finding.message == (
            "Z in G59.1 ist mit T2 genullt. Da war es für die Steuerung 36,25 mm lang, jetzt sind "
            "es 30 mm. Steckt unter dieser Nummer seither ein anderer, kürzerer Fräser, stimmt "
            "das. Ist es noch derselbe, kommt das Programm bis zu 6,25 mm zu tief. Dann abbrechen, "
            "Z mit T2 neu setzen und neu prüfen."
        )


def test_a_negative_length_puts_the_tool_too_high(profile: MachineProfile) -> None:
    preview = Summary(INSIDE, tools=(UsedTool(5, 1),), uncompensated=(UsedTool(5, 4),))
    (finding,) = _find(profile, preview, {5: ToolData(5, -50.0, 6.0)})
    assert "-50 mm lang" in finding.message and "50 mm zu hoch" in finding.message


def test_working_with_an_unknown_tool_must_be_confirmed(profile: MachineProfile) -> None:
    """# SAFETY: Nach jedem Neustart glaubt LinuxCNC an eine leere Spindel und rechnet ohne Länge.
    Der Nullpunkt gilt aber weiter. Das Programm vom Vortag fuhr 51 mm tief statt 1 mm."""
    preview = Summary(INSIDE, uncompensated=(UsedTool(0, 1),))

    (finding,) = _find(profile, preview, TOOLS)

    assert (finding.code, finding.line, finding.severity) == ("tool_length_unused", 1, "confirm")
    assert finding.message.startswith("Laut Steuerung ist kein Werkzeug in der Spindel.")
    assert "unter „Werkzeuge“ angeben, was wirklich in der Spindel steckt" in finding.message
    # Nach einem Neustart sagt der Dialog, was der Service noch weiß.
    for last_tools, says in (
        ((3,), "Zuletzt steckte T3."),
        ((0,), "Zuletzt war sie leer."),
        ((1, 3), "Zuletzt steckte T1 oder T3."),
        ((0, 3), "Zuletzt war sie leer, oder es steckte T3."),
    ):
        (finding,) = _find(profile, preview, TOOLS, last_tools=last_tools)
        begins = f"Nach einem Neustart hält die Steuerung die Spindel für leer. {says}"
        assert finding.message.startswith(begins)
    # Wer nirgends eine Länge einträgt, setzt Z immer mit dem Werkzeug, das steckt.
    assert _find(profile, preview, {7: TOOLS[7]}) == ()
    assert _find(profile, preview, {}) == ()


def test_setting_off_sideways_from_below_must_be_confirmed(profile: MachineProfile) -> None:
    """# SAFETY: Nach „Stopp" in der Tasche zog der nächste Start den Fräser quer durchs Teil."""
    (finding,) = _find(profile, Summary(INSIDE, low_start_line=7))

    assert (finding.code, finding.line, finding.severity) == ("low_start", 7, "confirm")
    assert "Z nach oben" in finding.message


def test_after_an_interrupted_run_every_start_from_there_must_be_confirmed(
    profile: MachineProfile,
) -> None:
    """# SAFETY: Dann steht der Fräser wahrscheinlich noch im Teil, auch wenn nichts es verrät."""
    preview = Summary(INSIDE, low_start_line_after_a_stop=7)
    assert _find(profile, preview) == ()

    (finding,) = _find(profile, preview, run_interrupted=True)

    assert (finding.code, finding.line, finding.severity) == ("low_start", 7, "confirm")
    assert "letzte Lauf ist abgebrochen" in finding.message
    assert "Z ganz nach oben" in finding.message  # Weniger genügt der Prüfung nicht.
    both = replace(preview, low_start_line=7)
    assert len(_find(profile, both, run_interrupted=True)) == 1


_LEG = Leg(7, (70.0, 70.0, 0.0), (70.0, 70.0, -75.0))
_PLACE = WorkPlace(1, (60.0, 60.0, -40.0, 0.0), (Area((60.0, 90.0), (60.0, 90.0)),), -35.0)
_MILLED = replace(_PLACE, program=Program("high.ngc"))


@pytest.mark.parametrize(
    ("meeting", "says", "says_not"),
    [
        (
            Meeting(_LEG, _MILLED, 40.04),
            (
                "Hier hat zuletzt „high.ngc“ gefräst (G54)",
                "Es kommt 40 mm tiefer, als dort Luft war.",
                "Steht dort noch dieses Teil",
                "Z ganz nach oben und dort X und Y über das Teil dieses Programms",
            ),
            ("Endmaß", "G53", "weiteren"),
        ),
        # Danach hilft es nicht mehr, woanders zu beginnen.
        (
            Meeting(_LEG, _MILLED, None, is_early=False),
            ("Ab welcher Höhe dort Luft ist, ist nicht bekannt.", "mit G53 G0 Z0 ganz nach oben"),
            ("tiefer, als", "X und Y"),
        ),
        (
            Meeting(_LEG, replace(_PLACE, system=2), 0.6),
            ("jemand mit dem Werkzeug genullt (G55)", "0,6 mm tiefer", "oder ein Endmaß"),
            ("gefräst",),
        ),
        (
            Meeting(_LEG, _PLACE, 12.0, is_own=True),
            ("Hier fährt es über sein eigenes Teil, bevor es daran fräst.", "12 mm tiefer"),
            ("zuletzt",),
        ),
        (
            Meeting(_LEG, replace(_PLACE, program=None, free_above_mm=None), 12.0, is_own=True),
            ("Hier fährt es über sein eigenes Teil, bevor es daran fräst.", "12 mm tiefer"),
            ("zuletzt", "Kante"),
        ),
        (
            Meeting(_LEG, replace(_PLACE, free_above_mm=None, edge_mm=-35.0), 7.04),
            (
                "An einer Kante dieses Teils stand die Spitze beim Nullen (G54) höher",
                "um 7 mm",
                "Z an diesem Teil neu nullen",
            ),
            ("zuletzt", "Luft", "X und Y"),
        ),
        (
            Meeting(_LEG, replace(_PLACE, system=3), 35.0, True, is_early=False, is_done=True),
            (
                "Hier fährt es über ein Teil, an dem es davor selbst gefräst hat (G56).",
                "Es kommt 35 mm tiefer, als dort Luft war.",
                "im Programm vor dieser Fahrt mit G53 G0 Z0 ganz nach oben",
                "im CAM eine größere Sicherheitshöhe",
            ),
            ("zuletzt", "bevor es", "X und Y"),
        ),
        (
            Meeting(_LEG),
            (
                "weiß nicht, was auf dem Tisch steht",
                "X und Y über das Teil dieses Programms",
                "Er fragt das nur einmal.",
            ),
            ("zuletzt", "mm tiefer"),
        ),
    ],
)
def test_who_passes_a_part_too_low_must_confirm_it(
    profile: MachineProfile, meeting: Meeting, says: tuple[str, ...], says_not: tuple[str, ...]
) -> None:
    """# SAFETY: Das vorige endete über dem hohen Teil. Dieses fährt dort auf 5 mm über dem flachen
    herunter, also hinein. Wann genau, steht in ``test_work_place``."""
    (finding,) = _find(profile, Summary(INSIDE), meetings=(meeting,))
    assert (finding.code, finding.line, finding.severity) == ("low_start", 7, "confirm")
    for words in says:
        assert words in finding.message
    for words in says_not:
        assert words not in finding.message


def test_one_question_is_enough_for_all_of_them(profile: MachineProfile) -> None:
    """Sie nennt zuerst, wozu der Service etwas weiß, und wie viele es noch sind."""
    preview, unknown = Summary(INSIDE), Meeting(replace(_LEG, line=5))
    first, again = Meeting(_LEG, _MILLED, 40.0), Meeting(replace(_LEG, line=8), _MILLED, 40.0)
    other = Meeting(
        _LEG, replace(_PLACE, zero=(1.0, 2.0, 3.0, 0.0), program=Program("other.ngc")), 9.0
    )
    third = Meeting(_LEG, replace(_PLACE, zero=(4.0, 2.0, 3.0, 0.0)), 9.0)
    for meetings, further in (
        ((unknown, first, again), None),
        ((first, other), "Ebenso an einer weiteren Stelle."),
        ((first, other, again, third), "Ebenso an 2 weiteren Stellen."),
    ):
        (finding,) = _find(profile, preview, meetings=meetings)
        assert (finding.line, "high.ngc" in finding.message) == (7, True)
        assert ("Ebenso" in finding.message) is (further is not None)
        assert further is None or further in finding.message
    # Nullt es selbst, wo es steht, fragt es schon danach, ob es dort richtig steht. Ein anderes
    # Teil steht dann trotzdem im Weg.
    for line, meeting, codes in (
        (3, unknown, ["zero_from_position"]),
        (6, unknown, ["low_start", "zero_from_position"]),
        (3, first, ["low_start", "zero_from_position"]),
    ):
        zeroes = replace(preview, zero_from_start_line=line)
        found = _find(profile, zeroes, meetings=(meeting,))
        assert [finding.code for finding in found] == codes
    # Ist der letzte Lauf abgebrochen, sagt sie das, und rät trotzdem zu beidem.
    both = replace(preview, low_start_line=8, low_start_line_after_a_stop=9)
    for meetings, over_the_part in (((first,), True), ((), False)):
        (finding,) = _find(profile, both, run_interrupted=True, meetings=meetings)
        assert (finding.line, "ist abgebrochen" in finding.message) == (9, True)
        assert ("X und Y über das Teil dieses Programms" in finding.message) is over_the_part


def test_after_a_stop_nothing_further_on_is_left_out(profile: MachineProfile) -> None:
    """# SAFETY: Er hat das Programm nach dem „Stopp“ geändert. Es geht jetzt erst später durch das
    hohe Teil, und Z oben und X und Y über seinem Teil helfen dagegen nicht. Der Dialog sprach nur
    vom Fräser im Werkstück (B-344)."""
    stopped = Summary(INSIDE, low_start_line_after_a_stop=2)
    later = Meeting(replace(_LEG, line=9), _MILLED, 40.0, is_early=False)
    for meetings, over_the_part in (((later,), False), ((Meeting(_LEG, _MILLED), later), True)):
        first, second = _find(profile, stopped, run_interrupted=True, meetings=meetings)
        assert (first.code, first.line, "ist abgebrochen" in first.message) == (
            "low_start",
            2,
            True,
        )
        assert ("X und Y über das Teil dieses Programms" in first.message) is over_the_part
        assert (second.code, second.line, second.severity) == ("low_start", 9, "confirm")
        assert "„high.ngc“" in second.message and "40 mm tiefer" in second.message


def test_only_who_has_read_it_has_looked_at_the_table(profile: MachineProfile) -> None:
    """# SAFETY: Nach einem Stromausfall fragt er einmal nach dem ganzen Tisch. Stand diese Frage
    nicht im Dialog, hat sie auch niemand bestätigt."""
    unknown, first = Meeting(replace(_LEG, line=5)), Meeting(_LEG, _MILLED, 40.0)
    zeroes = Summary(INSIDE, zero_from_start_line=3)
    stopped = Summary(INSIDE, low_start_line_after_a_stop=5)
    for preview, meetings, is_interrupted, has_read in (
        (Summary(INSIDE), (unknown,), False, True),
        (Summary(INSIDE), (unknown, first), False, False),
        (Summary(INSIDE), (first,), False, False),
        (zeroes, (unknown,), False, False),
        (stopped, (unknown,), True, False),
    ):
        found = _find(profile, preview, meetings=meetings, run_interrupted=is_interrupted)
        assert found and has_asked_about_the_table(found) is has_read


def test_without_a_preview_nobody_knows_where_it_goes_first(profile: MachineProfile) -> None:
    """# SAFETY: Auch dann steht der Fräser nach einem „Stopp“ vielleicht noch im Teil. Das fragte
    niemand."""
    failed = PreviewError("Zu lang.")
    (finding,) = _find(profile, failed)
    assert "ob das Werkzeug beim Losfahren in ein höheres Teil fährt" in finding.message
    findings = _find(profile, failed, run_interrupted=True)
    assert [finding.code for finding in findings] == ["preview_failed", "low_start"]
    assert "ist abgebrochen" in findings[1].message


def test_a_zero_point_taken_from_the_start_must_be_confirmed(profile: MachineProfile) -> None:
    (finding,) = _find(profile, Summary(INSIDE, zero_from_start_line=2))
    assert (finding.code, finding.line, finding.severity) == ("zero_from_position", 2, "confirm")


# ---- Übrige Befunde ------------------------------------------------------------------------------


def test_the_contract_knows_every_finding(repository_root: Path) -> None:
    """Sonst lehnt der Service seine eigene Antwort ab, und niemand kann das Programm starten."""
    schema = json.loads((repository_root / "docs/api/program.schema.json").read_text("utf-8"))
    assert set(schema["$defs"]["finding_code"]["enum"]) == set(get_args(FindingCode))


def test_dangerous_code_blocks_the_start(profile: MachineProfile) -> None:
    """# SAFETY: Auch dann, wenn die Vorschau daran nicht scheitert."""
    for preview in (Summary(INSIDE), PreviewError("Probe", line=3)):
        (finding,) = _find(profile, preview, unsafe=(3, "Sie schreibt eine Datei."))

        assert (finding.code, finding.line, finding.blocks) == ("unsafe_code", 3, True)


@pytest.mark.parametrize(
    ("kind", "word"),
    [
        ("tool_number", "M61"),
        ("repeat", "M99"),
        ("user_code", "M100"),
        ("tool_change", "fehlt ein T"),
        ("lost_move", "eigenen Satz"),
        ("tool_table_reload", "G10 L0"),
        ("computed_code", "erst berechnet"),
    ],
)
def test_a_command_that_makes_the_path_uncheckable_blocks_the_start(
    profile: MachineProfile, kind: Any, word: str
) -> None:
    """# SAFETY: Mit M61 fuhr T1 40 mm tiefer als geprüft, mit M99 lief das Programm endlos."""
    (finding,) = _find(profile, Summary(INSIDE, unsupported=Unsupported(kind, 7)))

    assert (finding.code, finding.line, finding.blocks) == ("unsupported_code", 7, True)
    assert word in finding.message


def test_such_a_command_also_blocks_a_program_without_a_preview(profile: MachineProfile) -> None:
    """# SAFETY: „Nicht geprüft" allein ließe sich bestätigen."""
    error = PreviewError("Zeile 9: Fehler.", line=9, unsupported=Unsupported("counted_call", 3))

    first, second = _find(profile, error)

    assert (first.code, first.line, first.blocks) == ("unsupported_code", 3, True)
    assert (second.code, second.blocks) == ("preview_failed", False)


def test_every_uncheckable_command_has_its_own_explanation(profile: MachineProfile) -> None:
    kinds = get_args(UnsupportedKind)

    findings = [_find(profile, Summary(INSIDE, unsupported=Unsupported(k, 7))) for k in kinds]

    assert len({finding.message for (finding,) in findings}) == len(kinds)


def test_tapping_must_be_confirmed(profile: MachineProfile) -> None:
    (finding,) = _find(profile, Summary(INSIDE, tapping_line=5))
    assert (finding.code, finding.line, finding.blocks) == ("tapping", 5, False)

    (finding,) = _find(profile, Summary(INSIDE, tapping_cycle_line=6))
    assert (finding.code, finding.line, finding.blocks) == ("tapping_cycle", 6, False)
    assert "Ausgleichsfutter" in finding.message and "Regler" in finding.message
    assert "Ausgleichsfutter" in finding.message


SPINDLE = SpindleProfile(6000.0, 24000.0, output="analog", enable=0, reverse=1, spinup_s=2.0)
"""Eine an einer Karte. Ihre Umdrehungen zählt niemand."""
ONE_WAY = replace(SPINDLE, reverse=None)


@pytest.mark.parametrize(
    ("preview", "spindle", "words"),
    [
        (Summary(INSIDE, reverse_line=3), ONE_WAY, "links herum laufen (M4)"),
        (Summary(INSIDE, tapping_cycle_line=3), ONE_WAY, "kehrt die Spindel um"),
        (Summary(INSIDE, synchronized_line=3), SPINDLE, "im Takt der Spindel"),
    ],
)
def test_what_the_spindle_cannot_do_never_starts(
    profile: MachineProfile, preview: Summary, spindle: SpindleProfile, words: str
) -> None:
    """# SAFETY: LinuxCNC wartet dann ohne Ende auf sie, vielleicht mitten im Werkstück."""
    first = _find(profile, preview, spindle=spindle)[0]

    assert (first.code, first.line, first.severity) == ("spindle_unable", 3, "block")
    assert words in first.message
    assert "spindle_unable" not in {finding.code for finding in _find(profile, preview)}
    # Ohne Vorschau sagt es der Text.
    lines = {name: 3 for name in vars(SpindleUse()) if getattr(preview, name) == 3}
    unseen = PreviewError("Das Programm ist endlos.", reason="preview_limit")
    found = _find(profile, unseen, asks_of_the_spindle=SpindleUse(**lines), spindle=spindle)
    assert [(f.code, f.line) for f in found if f.blocks] == [("spindle_unable", 3)]


def test_a_speed_from_elsewhere_must_be_confirmed(profile: MachineProfile) -> None:
    """# SAFETY: Der große Fräser liefe so schnell wie der kleine aus dem Programm davor."""
    for preview, words in (
        (Summary(INSIDE, spindle_speed_line=3), "Zurzeit sind das 12000 U/min."),
        # Oder wie der kleine vor dem Werkzeugwechsel (B-237).
        (
            Summary(INSIDE, carried_speeds=(SpindleSpeed(18000.0, 3),)),
            "dreht die Spindel mit 18000 U/min. Diese Drehzahl (S) hat das Programm vor dem",
        ),
    ):
        (finding,) = _find(profile, preview, rpm_word=12000.0)
        assert (finding.code, finding.line) == ("spindle_speed_unset", 3)
        assert finding.severity == "confirm"
        assert words in finding.message
        # An einem Relais ändert das S nichts. Was am Drehknopf steht, gilt immer (B-238).
        relay = replace(SPINDLE, output="on_off")
        assert not _find(profile, preview, rpm_word=24000.0, spindle=relay)
    # Ganz ohne bliebe auch sie stehen.
    preview = Summary(INSIDE, spindle_speed_line=3, spindle_speed_feed_line=4)
    (finding,) = _find(profile, preview, spindle=relay)
    assert (finding.code, finding.line, finding.severity) == ("spindle_unable", 4, "block")


def test_a_cut_without_the_spindle_must_be_confirmed(profile: MachineProfile) -> None:
    """# SAFETY: LinuxCNC schiebt einen stehenden Fräser durch das Teil und sagt nichts (B-213)."""
    preview = Summary(INSIDE, spindle_off_from_start_line=3, spindle_off_lines=(8,))
    findings = _find(profile, preview)
    assert [(f.code, f.line, f.severity) for f in findings] == [
        ("spindle_off", 3, "confirm"),
        ("spindle_off", 8, "confirm"),
    ]
    assert "bevor es die Spindel einschaltet" in findings[0].message
    assert "M73 sie ausgeschaltet" in findings[1].message
    # Genannt ist nur, wo es beginnt. Der Schnitt kam vielleicht erst eine Zeile später (B-248).
    assert "bis zum ersten M3 oder M4 durch die Luft" in findings[0].message
    assert "bis zum nächsten M3 oder M4 durch die Luft" in findings[1].message
    assert all(finding.message.startswith("Ab hier") for finding in findings)
    # Läuft sie beim Start schon, gilt das nur, bis das Programm sie selbst ausschaltet.
    (finding,) = _find(profile, preview, spindle_is_on=True)
    assert finding.line == 8


def test_whoever_reads_that_the_spindle_stands_knows_why(profile: MachineProfile) -> None:
    """# SAFETY: In einer Schleife steht das M5 weiter unten als der Schnitt, und M3 gleich darüber.
    Ohne die Zeile sah die Frage wie ein Fehlalarm aus, und jemand bestätigte sie (B-269)."""
    preview = Summary(INSIDE, spindle_off_lines=(10,), spindle_off_since=13, restores_spindle=True)
    (finding,) = _find(profile, preview)
    assert finding.line == 10
    assert "zuletzt in Zeile 13, mit M5, M6 oder M72." in finding.message
    # M72 und M73 holen auch zurück, was jemand vor dem Start von Hand eingeschaltet hat.
    by_hand = "Oder sie dreht so weiter, wie sie jetzt von Hand eingeschaltet ist"
    assert by_hand not in finding.message
    (finding,) = _find(profile, preview, spindle_is_on=True)
    assert by_hand in finding.message
    (finding,) = _find(profile, replace(preview, restores_spindle=False), spindle_is_on=True)
    assert by_hand not in finding.message


def test_a_cutter_that_turns_the_old_way_round_must_be_confirmed(profile: MachineProfile) -> None:
    """# SAFETY: Verkehrt herum bricht er ab, auch hinter einem Relais (B-269)."""
    preview = Summary(INSIDE, carried_direction_lines=(8, 20), reverse_line=3)
    for spindle in (SPINDLE, replace(SPINDLE, output="on_off")):
        (finding,) = _find(profile, preview, spindle=spindle)
        assert (finding.code, finding.line, finding.severity) == (
            "spindle_speed_unset",
            8,
            "confirm",
        )
        assert "Richtung (M3 oder M4)" in finding.message
        assert finding.message.endswith("Ebenso ab Zeile 20.")
    # Ohne ein M4 gibt es nur eine.
    assert not _find(profile, replace(preview, reverse_line=None))


@pytest.mark.parametrize(
    ("lines", "ending"),
    [
        ((8,), None),
        ((8, 20), " Ebenso ab Zeile 20."),
        ((8, 20, 9), " Ebenso ab Zeile 20 und 9."),
        ((8, 20, 30, 40, 50, 60), " Ebenso ab Zeile 20, 30, 40, 50 und 60."),
        ((8, 20, 30, 40, 50, 60, 70), " Ebenso ab Zeile 20, 30, 40, 50, 60 und weiteren."),
    ],
)
def test_whoever_confirms_one_place_knows_the_others(
    profile: MachineProfile, lines: tuple[int, ...], ending: str | None
) -> None:
    """# SAFETY: An der ersten ging es durch die Luft, und er bestätigte sie. An der zweiten stand
    der Fräser im Teil (B-248)."""
    speeds = tuple(SpindleSpeed(900.0, line) for line in lines)
    for preview in (
        Summary(INSIDE, spindle_off_lines=lines),
        Summary(INSIDE, carried_speeds=speeds),
        Summary(INSIDE, carried_direction_lines=lines, reverse_line=3),
    ):
        (finding,) = _find(profile, preview)
        assert finding.line == 8
        assert finding.message.endswith(ending) if ending else "Ebenso" not in finding.message


@pytest.mark.parametrize(
    ("field", "words"),
    [
        # „S200“ galt als 200 U/min. Bei X1 waren es 20000 (B-214).
        ("surface_speed_line", "G96"),
        # Sie steht, und das Programm schneidet weiter (B-227).
        ("orient_line", "M19"),
    ],
)
def test_what_no_spindle_can_do_never_starts(
    profile: MachineProfile, field: str, words: str
) -> None:
    """# SAFETY: LinuxCNC nimmt es an und sagt nichts dazu, auch im Simulator."""
    unseen = PreviewError("Das Programm ist endlos.", reason="preview_limit")
    use = SpindleUse(**{field: 3})
    for preview in (Summary(INSIDE, **{field: 3}), unseen):
        first = _find(profile, preview, asks_of_the_spindle=use)[0]
        assert (first.code, first.line, first.severity) == ("spindle_unable", 3, "block")
        assert words in first.message


def test_a_speed_that_turned_by_hand_already_is_asked_about(profile: MachineProfile) -> None:
    """# SAFETY: Nur wenn die Spindel beim Start läuft, hat sich T1 schon damit gedreht (B-262)."""
    by_hand = Summary(INSIDE, carried_from_start=SpindleSpeed(18000.0, 4))
    assert not _find(profile, by_hand)
    (finding,) = _find(profile, by_hand, spindle_is_on=True)
    assert (finding.code, finding.line, finding.severity) == ("spindle_speed_unset", 4, "confirm")
    assert "18000 U/min" in finding.message
    later = replace(by_hand, carried_speeds=(SpindleSpeed(900.0, 9),))
    (finding,) = _find(profile, later, spindle_is_on=True)
    assert finding.line == 4 and finding.message.endswith("Ebenso ab Zeile 9.")
    relay = replace(SPINDLE, output="on_off")
    assert not _find(profile, by_hand, spindle_is_on=True, spindle=relay)


def test_a_point_in_the_speed_is_noticed_without_a_smallest_one(profile: MachineProfile) -> None:
    """# SAFETY: So steht es in der Vorlage. Zwölf Umdrehungen in der Minute lagen damit im Profil,
    und niemand fragte (B-283). Mit „S30.000“ ist auch eine gemeint, die diese Spindel gar nicht
    hat (B-287)."""
    spindle = replace(SPINDLE, rpm_min=0.0)
    for slowest, is_asked in ((12.0, True), (30.0, True), (60.0, True), (61.0, False)):
        speeds = (SpindleSpeed(slowest, 4), SpindleSpeed(18000.0, 2))
        preview = Summary(INSIDE, slowest_speed=speeds[0], fastest_speed=speeds[1])
        findings = _find(profile, preview, spindle=spindle)
        assert [(one.line, one.severity) for one in findings] == [(4, "confirm")] * is_asked


def test_a_speed_that_nobody_can_check_is_asked_about(profile: MachineProfile) -> None:
    """# SAFETY: Sonst nähme LinuxCNC still die nächste, die es an der Spindel gibt (B-290)."""
    preview = Summary(INSIDE, lost_speed_line=7)
    (finding,) = _find(profile, preview)
    assert (finding.code, finding.line, finding.severity) == ("spindle_speed_limited", 7, "confirm")
    assert "in eine eigene Zeile davor" in finding.message
    # Vielleicht folgt nur eine O-Zeile, und niemand holt etwas zurück.
    assert "etwa weil M72 oder M73" in finding.message
    assert not _find(profile, preview, spindle=replace(SPINDLE, output="on_off"))


def test_a_spindle_that_would_stand_never_starts(profile: MachineProfile) -> None:
    """# SAFETY: Der Vorschub begänne ohne sie, oder er wartete ohne Ende (B-197)."""
    for preview, words in (
        (Summary(INSIDE, spindle_speed_line=2, spindle_speed_feed_line=3), "zurzeit gilt keine"),
        (Summary(INSIDE, standing_spindle_line=3), "mit S0 laufen"),
    ):
        (finding,) = _find(profile, preview)
        assert (finding.code, finding.line, finding.severity) == ("spindle_unable", 3, "block")
        assert words in finding.message
    # Nennt es die Drehzahl noch vor dem ersten Vorschub, wartet nichts (B-226).
    assert not _find(profile, Summary(INSIDE, spindle_speed_line=2))
    # Von Hand eingeschaltet, hält ein S0 im Programm sie an. Steht sie schon, ändert es nichts.
    by_hand = Summary(INSIDE, standing_from_start_line=3)
    (finding,) = _find(profile, by_hand, spindle_is_on=True)
    assert (finding.code, finding.line, finding.severity) == ("spindle_unable", 3, "block")
    assert not _find(profile, by_hand)


@pytest.mark.parametrize(
    ("output", "slowest", "fastest", "found"),
    [
        ("analog", 6000.0, 24000.0, []),
        ("analog", 500.0, 24000.0, [(1, "500 U/min. Langsamer als 6000 U/min")]),
        ("analog", 6000.0, 30000.0, [(2, "30000 U/min. Schneller als 24000 U/min")]),
        ("analog", 500.0, 30000.0, [(1, "Langsamer als"), (2, "Schneller als")]),
        # Ein Punkt trennt für LinuxCNC keine Tausender (B-283).
        (
            "analog",
            12.0,
            30000.0,
            [(1, "S12.000 sind für LinuxCNC 12 U/min"), (2, "Schneller als")],
        ),
        ("step_dir", 18.5, 24.0, [(1, "LinuxCNC 18.5 U/min, nicht 18500.")]),
        # Ein Relais kennt nur eine Drehzahl. Jede andere stellt jemand an der Spindel ein.
        ("on_off", 24000.0, 24000.0, []),
        ("on_off", 12000.0, 12000.0, [(1, "verlangt 12000 U/min. Diese Spindel lässt sich nur")]),
        ("on_off", 8000.0, 24000.0, [(1, "verlangt 8000 bis 24000 U/min.")]),
    ],
)
def test_a_speed_the_spindle_does_not_have_must_be_confirmed(
    profile: MachineProfile,
    output: Any,
    slowest: float,
    fastest: float,
    found: list[tuple[int, str]],
) -> None:
    """# SAFETY: LinuxCNC nimmt still die nächste. Ein Gewindebohrer dreht dann viel zu schnell."""
    preview = Summary(
        INSIDE, slowest_speed=SpindleSpeed(slowest, 1), fastest_speed=SpindleSpeed(fastest, 2)
    )
    findings = _find(profile, preview, spindle=replace(SPINDLE, output=output))
    assert [(f.code, f.severity) for f in findings] == [("spindle_speed_limited", "confirm")] * len(
        found
    )
    for finding, (line, words) in zip(findings, found, strict=True):
        assert finding.line == line
        assert words in finding.message


@pytest.mark.parametrize("has_preview", [True, False])
def test_no_program_takes_the_brake_away(profile: MachineProfile, has_preview: bool) -> None:
    """# SAFETY: Fällt die Steuerung danach aus, verlören die Achsen ihre Freigabe in voller Fahrt
    (B-198)."""
    unseen = PreviewError("Das Programm ist endlos.", reason="preview_limit")
    first = _find(profile, Summary(INSIDE) if has_preview else unseen, brake_line=7)[0]
    assert (first.code, first.line, first.severity) == ("unsupported_code", 7, "block")
    assert "M53 P0 ist gesperrt" in first.message


def test_an_offset_that_pushes_the_tool_sideways_must_be_confirmed(profile: MachineProfile) -> None:
    """# SAFETY: Das nächste Programm fuhr 5 mm neben seiner Bahn, und die Länge passte."""
    preview = Summary(INSIDE, sideways_offset=SidewaysOffset(4, 5.0, 0.0))
    (finding,) = _find(profile, preview)
    assert (finding.code, finding.line, finding.severity) == ("tool_length_mismatch", 4, "confirm")
    assert "zur Seite: X 5 mm." in finding.message
    both = _find(profile, Summary(INSIDE, sideways_offset=SidewaysOffset(4, 5.0, -3.25)))
    assert "zur Seite: X 5 mm, Y -3,25 mm." in both[0].message


@pytest.mark.parametrize(
    ("use", "words"),
    [
        (ParameterUse("#100", 3), "Parameter #100"),
        (ParameterUse(None, 3), "Ab hier hängt das Programm von Werten ab"),
        (ParameterUse("#5061", 3), "Messwert #5061"),
        (ParameterUse("#5399", 3), "Messwert #5399"),
    ],
)
def test_a_value_from_elsewhere_must_be_confirmed(
    profile: MachineProfile, use: ParameterUse, words: str
) -> None:
    (finding,) = _find(profile, Summary(INSIDE, unset_parameter=use))

    assert (finding.code, finding.line, finding.blocks) == ("unset_parameter", 3, False)
    assert words in finding.message
    assert ("Wert 0" in finding.message) == ("Messwert" not in words)


def test_rounded_corners_are_only_a_note(profile: MachineProfile) -> None:
    """Viele Programme schreiben G64 ohne P. Eine Bestätigung, die immer kommt, liest niemand."""
    preview = Summary(
        (Extent(-900.0, 10.0, 4), INSIDE[1], INSIDE[2]), rounding_line=2, unset_parameter=UNSET
    )
    findings = _find(profile, preview)
    origin = Origin("g54", dict.fromkeys("xyz", 0.0), 0.0, None)

    assert [(finding.code, finding.as_document()["severity"]) for finding in findings] == [
        ("travel_exceeded", "block"),
        ("unset_parameter", "confirm"),
        ("corners_rounded", "note"),
    ]
    assert (findings[-1].line, findings[-1].blocks) == (2, False)
    check = ProgramCheck("part.ngc", 1, findings[-1:], origin, profile.axes, INSIDE)
    assert (check.blocking, check.unconfirmed(())) == (None, None)


def test_missing_tools_block_the_start_even_without_a_preview(profile: MachineProfile) -> None:
    """Sonst ließe sich ein Programm bestätigen und starten, dem sicher ein Werkzeug fehlt."""
    error = PreviewError("Zu groß.", reason="preview_limit", missing_tools=(UsedTool(12, 4),))

    findings = _find(profile, error)

    assert [(finding.code, finding.line) for finding in findings] == [
        ("tool_missing", 4),
        ("preview_failed", None),
    ]


@pytest.mark.parametrize(
    ("preview", "known"),
    [
        (Summary(INSIDE), True),
        (Summary(INSIDE, rounding_line=1), True),
        (Summary(INSIDE, tapping_line=1), False),
        (Summary(INSIDE, probing_line=1), False),
        (Summary(INSIDE, tool_table_line=1), False),
        (Summary(INSIDE, unset_parameter=ParameterUse(None, 1)), False),
    ],
)
def test_only_a_certain_range_is_guarded(
    profile: MachineProfile, preview: Summary, known: bool
) -> None:
    """Sonst bräche der Maschinenprozess ein Programm ab, das der Bediener bestätigt hat."""
    origin = Origin("g54", dict.fromkeys("xyz", 0.0), 0.0, None)
    check = ProgramCheck(
        "part.ngc", 1, _find(profile, preview), origin, profile.axes, preview.extents
    )

    assert (check.checked_range is not None) == known


def test_without_a_preview_nothing_is_checked_and_that_must_be_confirmed(
    profile: MachineProfile,
) -> None:
    (finding,) = _find(profile, PreviewError("Probe.", line=12))

    assert (finding.code, finding.line, finding.blocks) == ("preview_failed", 12, False)
    assert finding.message.startswith("Verfahrweg, Werkzeuge und Spindel sind nicht geprüft")
    assert finding.message.endswith("Probe.")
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


def test_x_and_y_that_move_along_must_be_confirmed(profile: MachineProfile) -> None:
    """# SAFETY: Gesperrt ist es nicht: In der Luft schadet es nicht, und das weiß nur der
    Bediener."""
    check = _find(profile, Summary(INSIDE, slanting_move=SlantingMove(8, 3.04)))

    (finding,) = check
    assert (finding.code, finding.line, finding.severity) == ("slanting_move", 8, "confirm")
    assert "Hier fahren X und Y mit" in finding.message
    assert "hier um 3 mm" in finding.message


def test_what_happens_above_the_workpiece_is_only_a_note(profile: MachineProfile) -> None:
    (finding,) = _find(profile, Summary(INSIDE, slanting_move_in_air=SlantingMove(8, 3.0, 2)))

    assert (finding.code, finding.line) == ("slanting_move_in_air", 8)
    assert finding.severity == "note"
    # Es ist nur ein Schluss aus den Schnitten davor. Fuhr er neben dem Teil hinab, stimmt er nicht.
    assert "müsste der Fräser dabei über dem Werkstück sein" in finding.message
    assert "im Eilgang neben das Teil oder in eine fertige Tasche" in finding.message


@pytest.mark.parametrize(
    ("further", "said"),
    [(1, "Hier, und in einer weiteren Zeile fahren"), (7, "Hier, und in 7 weiteren Zeilen fahren")],
)
def test_nobody_confirms_a_slanting_move_without_knowing_of_the_others(
    profile: MachineProfile, further: int, said: str
) -> None:
    (finding,) = _find(profile, Summary(INSIDE, slanting_move=SlantingMove(8, 3.0, further)))

    assert said in finding.message


@pytest.mark.parametrize(
    ("aborted", "first", "found"),
    [
        (None, 5, False),
        (AbortedChange((7,), 5), 5, True),
        (AbortedChange((0,), 5), 5, True),
        (AbortedChange((7,), 0), 0, True),  # Nach jedem Start der Steuerung gilt sie als leer.
        (AbortedChange((7,), 5), 7, False),  # Danach fragt LinuxCNC,
        (AbortedChange((7,), 0), 7, False),
        (AbortedChange((7,), 5), None, False),  # und hier fährt gar nichts.
        (AbortedChange((7,), 0), None, False),
    ],
)
def test_after_an_aborted_change_the_tool_in_the_spindle_must_be_confirmed(
    profile: MachineProfile, aborted: AbortedChange | None, first: int | None, found: bool
) -> None:
    """# SAFETY: Steckt schon T7, führe es mit der Länge von T5, 50 mm zu tief."""
    tools = (UsedTool(5, 9), UsedTool(7, 12)) if first is not None else ()
    summary = Summary(INSIDE, tools=tools, first_tool=first)
    findings = _find(profile, summary, {5: TOOLS[5], 7: TOOLS[5]}, aborted=aborted)

    assert [finding.code for finding in findings] == (["tool_change_aborted"] if found else [])
    if aborted is not None and found:
        (finding,) = findings
        believed = "noch T5?" if aborted.in_spindle else "Spindel wirklich noch leer?"
        # SAFETY: Dort gelten Nummer und Länge zusammen. „M61“ allein lässt die alte Länge gelten.
        advice = "unter „Werkzeuge“ angeben, was wirklich in der Spindel steckt, und neu prüfen."
        assert believed in finding.message and finding.message.endswith(advice)
        assert ("Steckt schon T7," in finding.message) is (aborted.wanted == (7,))
        assert ("Steckt nichts mehr," in finding.message) is (aborted.wanted == (0,))
        assert finding.severity == "confirm"


def test_after_several_aborted_changes_the_question_names_every_tool(
    profile: MachineProfile,
) -> None:
    summary = Summary(INSIDE, tools=(UsedTool(5, 9),), first_tool=5)
    (finding,) = _find(profile, summary, {5: TOOLS[5]}, aborted=AbortedChange((3, 0, 7), 5))

    assert "Steckt schon T3 oder nichts mehr oder schon T7, unter" in finding.message


def test_without_a_preview_nobody_knows_with_which_tool_a_program_begins(
    profile: MachineProfile,
) -> None:
    error = PreviewError("Probe", reason="preview_limit")
    findings = _find(profile, error, aborted=AbortedChange((7,), 5))

    assert [finding.code for finding in findings] == ["preview_failed", "tool_change_aborted"]


def test_zero_points_that_nobody_knows_must_be_confirmed(profile: MachineProfile) -> None:
    """Welche das sind, prüft ``test_zero_questions.py``."""
    about = (Finding("wcs_changed", "a", 1), Finding("origin_changed", "b", 4))

    findings = _find(profile, Summary(INSIDE), about_zero_points=about)

    assert findings == about
    assert {finding.severity for finding in findings} == {"confirm"}
    unsafe = (3, "Sie schreibt eine Datei.")
    dangerous = _find(profile, Summary(INSIDE), about_zero_points=about, unsafe=unsafe)
    assert [finding.code for finding in dangerous][:2] == ["unsafe_code", "wcs_changed"]


def test_blocking_findings_come_first(
    profile: MachineProfile,
) -> None:
    preview = Summary(
        (Extent(0.0, 900.0, None, 9), *INSIDE[1:]),
        without_length=(UsedTool(7, 2),),
        missing_tools=(UsedTool(9, 4),),
        probing_line=8,
    )

    findings = _find(profile, preview, TOOLS, about_zero_points=(Finding("wcs_changed", "a"),))

    assert [finding.blocks for finding in findings] == [True, True, False, False, False]


# ---- Ergebnis ------------------------------------------------------------------------------------


def _check(profile: MachineProfile, *findings: Finding) -> ProgramCheck:
    origin = Origin("g54", {"x": 1.0, "y": 2.0, "z": -3.0}, 0.0, None)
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
