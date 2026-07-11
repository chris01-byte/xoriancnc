"""Die dokumentierte Zustandsmatrix ist die ausführbare Spezifikation."""

from __future__ import annotations

from pathlib import Path

from core.state_machine import COMMAND_RULES, MachineState, check_command


def test_documented_permission_matrix_matches_the_state_machine(repository_root: Path) -> None:
    """Jede dokumentierte Zustandskombination liefert genau den dokumentierten Grund."""
    rows = _documented_rows(repository_root / "docs" / "service" / "zustandsmaschine.md")
    documented_actions: set[str] = set()
    for row in rows:
        documented_actions.add(row["action"])
        state = _state_from_row(row)
        actual = check_command(row["action"], state)
        expected = None if row["expected"] == "accepted" else row["expected"]
        assert actual == expected, row["case"]
    assert documented_actions == set(COMMAND_RULES)


def test_every_action_has_an_accepted_documented_state(repository_root: Path) -> None:
    """Die Matrix beschreibt nicht nur Ablehnungen, sondern jede M2-Aktion auch positiv."""
    rows = _documented_rows(repository_root / "docs" / "service" / "zustandsmaschine.md")
    accepted_actions = {row["action"] for row in rows if row["expected"] == "accepted"}
    assert accepted_actions == set(COMMAND_RULES)


def _documented_rows(path: Path) -> list[dict[str, str]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    header = "| case | action | estop | enabled | homed | mode | busy | program | expected |"
    start = lines.index(header) + 2
    rows: list[dict[str, str]] = []
    field_names = (
        "case",
        "action",
        "estop",
        "enabled",
        "homed",
        "mode",
        "busy",
        "program",
        "expected",
    )
    for line in lines[start:]:
        if not line.startswith("|"):
            break
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != len(field_names):
            continue
        rows.append(dict(zip(field_names, cells, strict=True)))
    return rows


def _state_from_row(row: dict[str, str]) -> MachineState:
    machine_power_state = (
        "estop" if row["estop"] == "yes" else "on" if row["enabled"] == "yes" else "off"
    )
    homed = row["homed"] == "yes"
    return MachineState(
        machine_state=machine_power_state,  # type: ignore[arg-type]
        mode=row["mode"],  # type: ignore[arg-type]
        homed={"x": homed, "y": homed, "z": homed},
        busy=row["busy"] == "yes",
        position={"x": 100.0, "y": 100.0, "z": -50.0},
        program_state=row["program"],  # type: ignore[arg-type]
    )
