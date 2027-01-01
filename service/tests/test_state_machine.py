"""``docs/service/zustandsmaschine.md`` ist die Prüfvorschrift für die Regeln im Code."""

from __future__ import annotations

import json
import re
from itertools import product
from pathlib import Path
from typing import get_args

import pytest

from core.state_machine import (
    COMMAND_RULES,
    KEEPS_THE_CHECK_VALID,
    STOPPING_ACTIONS,
    Activity,
    MachineState,
    ProgramState,
    check_command,
    check_control,
    check_restart,
)
from xoriand.app import _ACTIVITY_NAMES

ACTIVITIES: tuple[str, ...] = get_args(Activity)
WITHOUT_MACHINE = {"starting", "failed", "estop", "off"}
# Diese gehen auch neben einem offenen Vorgang.
ALONGSIDE = STOPPING_ACTIONS | {
    "override.set",
    "jog.renew",
    "setup.leave",
    "tool_change.confirm",
}
# Und diese neben dem Start eines Programms, der vielleicht erst dorthin fährt, wo es beginnt.
ALONGSIDE_A_START = ALONGSIDE | {"program.pause", "program.resume", "program.set_single_block"}


@pytest.fixture(scope="module")
def document() -> str:
    root = Path(__file__).resolve().parents[2]
    return (root / "docs" / "service" / "zustandsmaschine.md").read_text(encoding="utf-8")


def test_every_activity_is_documented_with_its_name(document: str) -> None:
    rows = _table(document, "## Was tut die Maschine?")

    assert [row[0] for row in rows] == list(ACTIVITIES)
    assert {row[0]: row[1] for row in rows} == _ACTIVITY_NAMES


def test_the_matrix_equals_the_rules_cell_by_cell(document: str) -> None:
    rows = _table(document, "## Was wann erlaubt ist")

    assert {row[0] for row in rows} == set(COMMAND_RULES)
    for action, allowed, homed, program in rows:
        rule = COMMAND_RULES[action]
        assert rule.allowed == _allowed(allowed), action
        assert rule.requires_homed == {"ja": True, "nein": False}[homed], action
        assert rule.requires_program == {"ja": True, "nein": False}[program], action


def test_every_combination_gives_the_documented_answer(document: str) -> None:
    """Rechnet die Antwort aus den Tabellen nach, unabhängig vom Code."""
    matrix = {row[0]: row[1:] for row in _table(document, "## Was wann erlaubt ist")}
    reasons = dict(_table(document, "### Ablehnungsgründe"))
    checked = 0
    for action, activity, homed, program, (occupied, starts) in product(
        matrix,
        ACTIVITIES,
        (True, False),
        get_args(ProgramState),
        ((False, False), (True, False), (True, True)),
    ):
        allowed, needs_homed, needs_program = matrix[action]
        if activity not in _allowed(allowed):
            expected = reasons.get(activity) or _otherwise(action)
        elif occupied and action not in (ALONGSIDE_A_START if starts else ALONGSIDE):
            expected = "busy"
        elif needs_homed == "ja" and not homed:
            expected = "not_homed"
        elif needs_program == "ja" and program == "none":
            expected = "program_not_loaded"
        else:
            expected = None
        state = MachineState(activity, dict.fromkeys("xyz", homed), program, occupied, starts)
        assert check_command(action, state) == expected, (action, state)
        checked += 1
    assert checked > 4000


def test_what_goes_alongside_is_documented(document: str) -> None:
    """Der Satz darüber steht neben der Tabelle, deshalb rechnet ihn sonst niemand nach."""
    (sentence,) = re.findall(r"Vorgang offen ist, etwa.*?\.\n\n", document, re.DOTALL)
    always, at_a_start = sentence.split("Neben dem Start eines Programms")
    named = set(re.findall(r"`([a-z_]+\.[a-z_]+)`", always))
    assert named == ALONGSIDE - STOPPING_ACTIONS
    assert set(re.findall(r"`([a-z_.]+)`", at_a_start)) == ALONGSIDE_A_START - ALONGSIDE


def test_one_axis_without_reference_is_enough_to_refuse() -> None:
    """# SAFETY"""
    for axis in "xyz":
        homed = {"x": True, "y": True, "z": True, axis: False}
        assert check_command("program.start", MachineState("idle", homed, "loaded")) == "not_homed"


def test_stopping_is_allowed_whatever_the_machine_does() -> None:
    """# SAFETY: Vorher fragt niemand den Zustand ab. Eine Bedingung wäre wirkungslos."""
    for action, activity in product(STOPPING_ACTIONS, set(ACTIVITIES) - {"starting", "failed"}):
        state = MachineState(activity, {}, occupied=True)  # type: ignore[arg-type]
        assert check_command(action, state) is None, (action, activity)


def test_nothing_is_accepted_without_a_ready_control() -> None:
    """# SAFETY: Auch kein Stopp. Der Bediener muss erfahren, dass er nichts bewirkt (B-09)."""
    assert check_control("connected") is None
    assert check_control("starting") == "control_starting"
    assert check_control("failed") == "control_failed"
    for action, activity in product(COMMAND_RULES, ("starting", "failed")):
        assert check_command(action, MachineState(activity, {})) == f"control_{activity}"


def test_a_restart_is_only_possible_after_a_failure() -> None:
    """# SAFETY: Er verwürfe sonst die Referenz einer Maschine, die vielleicht gerade fährt."""
    assert check_restart("failed") is None
    assert check_restart("starting") == "busy"
    assert check_restart("connected") == "wrong_mode"


def test_the_document_names_what_ends_a_start_check(document: str) -> None:
    """# SAFETY: Ein neues Kommando muss jemand bewusst in eine der beiden Spalten setzen."""
    ((ends, keeps),) = _table(document, "## Startprüfung")
    ending, keeping = ({name.strip(" `") for name in cell.split(",")} for cell in (ends, keeps))

    schema = Path(__file__).resolve().parents[2] / "docs" / "api" / "machine-process.schema.json"
    commands = json.loads(schema.read_text(encoding="utf-8"))["$defs"]["command"]
    assert keeping == KEEPS_THE_CHECK_VALID
    assert ending | keeping == set(commands["properties"]["name"]["enum"])
    assert not ending & keeping


def test_an_unknown_action_is_never_allowed() -> None:
    assert check_command("machine.explode", MachineState("idle", {})) == "not_found"


def _allowed(cell: str) -> frozenset[str]:
    if cell == "immer":
        return frozenset(ACTIVITIES) - {"starting", "failed"}
    if cell == "eingeschaltet":
        return frozenset(ACTIVITIES) - WITHOUT_MACHINE
    return frozenset(name.strip(" `") for name in cell.split(","))


def _otherwise(action: str) -> str:
    if action in {"program.pause", "program.resume", "tool_change.confirm"}:
        return "wrong_program_state"
    if action in {"axis.leave_limit", "setup.step"}:
        return "wrong_mode"
    return "jog_ended" if action == "jog.renew" else "busy"


def _table(document: str, heading: str) -> list[list[str]]:
    """Lies die Tabelle unter einer Überschrift, ohne Kopf und Auszeichnung."""
    section = document.split(f"{heading}\n", 1)[1].split("\n#", 1)[0]
    lines = [line for line in section.splitlines() if line.startswith("|")]
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines[2:]]
    actions = {name for name in COMMAND_RULES} | set(ACTIVITIES)
    for row in rows:
        if row[0].strip("`") in actions:
            row[0] = row[0].strip("`")
        if len(row) == 2:
            row[1] = row[1].strip("`")
    return rows
