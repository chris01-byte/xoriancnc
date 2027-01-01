"""Das Zustandsmodell an Statusfolgen, die am echten LinuxCNC aufgezeichnet sind (P04).

Jede Folge enthält Takt für Takt, was LinuxCNC meldete, und ob sich wirklich eine Achse bewegte.
Neu aufgezeichnet wird sie mit ``tests/hal/record_status.py``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.machine import readings
from core.machine.activity import QUIET_TICKS, Observation, ProgramRun, activity_of
from tests.linuxcnc_double import LinuxCncDouble

RECORDING = json.loads(
    (Path(__file__).parent / "fixtures" / "status_sequences.json").read_text(encoding="utf-8")
)
SITUATIONS: dict[str, list[tuple[int, list[object]]]] = RECORDING["situations"]
PROGRAMS = sorted(set(SITUATIONS) - {"step", "typed line", "held jog", "homing"})

IDLE = Observation(
    power="on",
    mode="manual",
    interpreter="idle",
    executed=True,
    task_paused=False,
    step_open=False,
    in_position=True,
    queued=0,
    moving=False,
    homing=False,
    homed=(True, True, True),
    teleop=True,
    tool_change=False,
    line=0,
)


def test_the_stand_in_uses_the_numbers_of_linuxcnc() -> None:
    """Sonst prüften alle Tests ohne LinuxCNC an einer erfundenen Zählung."""
    assert {name: getattr(LinuxCncDouble, name) for name in RECORDING["constants"]} == RECORDING[
        "constants"
    ]


@pytest.mark.parametrize("situation", SITUATIONS)
def test_nothing_counts_as_rest_while_an_axis_really_moves(situation: str) -> None:
    """# SAFETY: Wer „bereit" oder „Pause" liest, greift in die Maschine (B-14)."""
    moved = 0
    previously_moving = False
    for observation, quiet_ticks, held_ticks, really_moves in _ticks(situation):
        if really_moves and previously_moving:
            # Der Takt davor kann noch vor dem Anfahren gelesen sein.
            assert quiet_ticks < QUIET_TICKS, observation
            assert held_ticks < QUIET_TICKS, observation
        moved += really_moves
        previously_moving = really_moves
    assert moved > 10


@pytest.mark.parametrize("situation", SITUATIONS)
def test_every_sequence_ends_ready(situation: str) -> None:
    """Danach nimmt die Maschine das nächste Kommando an (B-25)."""
    *_, (last, quiet_ticks, _held_ticks, _moves) = _ticks(situation)

    assert quiet_ticks >= QUIET_TICKS
    assert last.ready_for_the_operator
    assert _activity(last, quiet_ticks=quiet_ticks) == "idle"


@pytest.mark.parametrize("situation", PROGRAMS)
def test_a_program_pauses_only_where_somebody_paused_it(situation: str) -> None:
    """Verweilzeit, Vorschub 0 %, Spindelhochlauf und Werkzeugwechsel sind keine Pause."""
    seen = {
        _activity(observation, held_ticks=held_ticks, program_active=True)
        for observation, _quiet_ticks, held_ticks, _moves in _ticks(situation)
        if observation.mode == "auto" and observation.power == "on"
    }

    expected = {"program"}
    if "pause" in situation or "single block" in situation or situation == "M0":
        expected.add("program_paused")
    if situation == "tool change":
        expected.add("tool_change")
    assert seen == expected


def test_a_dwell_within_a_single_step_is_no_pause() -> None:
    """# SAFETY: Im Bohrzyklus steht alles, danach fährt Z ohne Bediener hoch."""
    looks_held = [
        observation
        for observation, _quiet, _held, _moves in _ticks("drill cycle in single block")
        if observation.step_open and replace(observation, step_open=False).held
    ]
    assert len(looks_held) > 30
    assert not any(observation.held for observation in looks_held)


def test_only_the_velocity_proves_a_jog() -> None:
    """Interpreter, Warteschlange und „in Position" sagen beim Joggen die ganze Zeit „fertig"."""
    moving = [
        observation
        for observation, _quiet, _held, really_moves in _ticks("held jog")
        if really_moves and observation.moving
    ]
    assert len(moving) > 20
    assert all(replace(observation, moving=False).quiet for observation in moving)


# ---- Die Reihenfolge der Tabelle -----------------------------------------------------------------


_HELD: dict[str, object] = {"program_active": True, "sequence": "program.start", "on_hold": True}


@pytest.mark.parametrize(
    ("changes", "arguments", "expected"),
    [
        ({"power": "estop", "tool_change": True}, {"jogging": True}, "estop"),
        ({"power": "off", "homing": True}, {"program_active": True}, "off"),
        ({"tool_change": True}, {"program_active": True}, "tool_change"),
        ({"tool_change": True}, {"sequence": "mdi.execute"}, "tool_change"),
        ({"homing": True}, {}, "homing"),
        ({}, {"sequence": "axis.home"}, "homing"),
        ({"moving": True}, {"jogging": True, "quiet_ticks": 0}, "jogging"),
        ({"power": "off"}, {"setup": True}, "off"),
        ({"homing": True}, {"setup": True}, "homing"),
        # Auch wenn gerade ein Schritt fährt, mit Referenz und ohne.
        ({"teleop": False}, {"setup": True}, "setup"),
        (
            {"teleop": False, "moving": True},
            {"setup": True, "sequence": "setup.step", "quiet_ticks": 0},
            "setup",
        ),
        ({}, {"program_active": True, "held_ticks": QUIET_TICKS}, "program_paused"),
        ({}, {"program_active": True, "held_ticks": QUIET_TICKS - 1}, "program"),
        (
            {},
            {"program_active": True, "held_ticks": 9, "sequence": "program.stop"},
            "program",
        ),
        ({}, {"program_active": True}, "program"),
        # Auf dem Weg zum Anfang angehalten: mitten in einer Fahrt oder zwischen zweien.
        ({}, _HELD | {"held_ticks": QUIET_TICKS, "quiet_ticks": 0}, "program_paused"),
        ({}, _HELD | {"quiet_ticks": QUIET_TICKS}, "program_paused"),
        ({}, _HELD | {"quiet_ticks": QUIET_TICKS - 1}, "program"),
        ({"moving": True}, _HELD | {"quiet_ticks": 0}, "program"),
        ({}, _HELD | {"on_hold": False}, "program"),
        ({}, {"sequence": "mdi.execute"}, "moving"),
        ({}, {"quiet_ticks": QUIET_TICKS - 1}, "moving"),
        ({"mode": "auto"}, {}, "moving"),
        ({"teleop": False}, {}, "moving"),
        ({"teleop": False, "homed": (True, True, False)}, {}, "idle"),
        ({}, {}, "idle"),
    ],
)
def test_the_first_matching_line_counts(
    changes: dict[str, object], arguments: dict[str, object], expected: str
) -> None:
    """Geprüft gegen ``docs/service/zustandsmaschine.md``."""
    assert _activity(replace(IDLE, **changes), **arguments) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "changes",
    [
        {"interpreter": "reading"},
        {"interpreter": "paused"},
        {"interpreter": "waiting"},
        {"executed": False},
        {"in_position": False},
        {"queued": 1},
        {"moving": True},
        {"homing": True},
        {"tool_change": True},
    ],
)
def test_every_single_sign_of_work_prevents_rest(changes: dict[str, object]) -> None:
    """# SAFETY: Ein Zeichen genügt, auch wenn alle anderen Ruhe melden."""
    assert IDLE.quiet
    assert not replace(IDLE, **changes).quiet  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"interpreter": "paused"}, True),
        ({"interpreter": "paused", "moving": True}, False),
        ({"interpreter": "waiting", "task_paused": True}, True),
        # Wartet auf die Spindeldrehzahl und fährt dann von selbst los.
        ({"interpreter": "waiting", "task_paused": True, "queued": 1}, False),
        ({"interpreter": "waiting", "task_paused": True, "in_position": False}, False),
        ({"interpreter": "waiting", "task_paused": True, "step_open": True}, False),
        ({"interpreter": "paused", "step_open": True}, False),
        # Nach dem Ende im Einzelsatz bleibt das stehen.
        ({"interpreter": "idle", "task_paused": True}, False),
        ({"interpreter": "waiting"}, False),
    ],
)
def test_a_pause_waits_for_the_operator_and_for_nothing_else(
    changes: dict[str, object], expected: bool
) -> None:
    """# SAFETY"""
    assert replace(IDLE, **changes).held is expected  # type: ignore[arg-type]


# ---- Programmausgang -----------------------------------------------------------------------------


def test_the_first_reason_for_the_end_counts() -> None:
    run = _underway()
    assert run.outcome == "finished"

    run.interrupt("aborted")
    run.interrupt("failed")
    assert run.outcome == "aborted"


def _underway() -> ProgramRun:
    """Ein Lauf, in dem LinuxCNC das Programm schon liest."""
    run = ProgramRun()
    run.begins()
    return run


def test_a_machine_without_power_never_finishes_a_program() -> None:
    """Ein halbfertiges Teil galt früher als fertig (B-28)."""
    run = _underway()
    run.observe(replace(IDLE, line=7), (0.0, 0.0, 0.0))
    run.observe(replace(IDLE, power="estop", line=0), (0.0, 0.0, 0.0))

    assert (run.outcome, run.line) == ("failed", 7)


def test_a_run_counts_its_way_from_where_it_begins() -> None:
    """Daran erkennt der Service, im wievielten Durchlauf einer Schleife es ist (B-62)."""
    run = _underway()
    for position in ((50.0, 0.0, -5.0), (53.0, 4.0, -5.0), (53.0, 4.0, -5.0), (50.0, 0.0, -5.0)):
        run.observe(IDLE, position)

    assert run.travelled_mm == pytest.approx(10.0)


def test_the_line_of_a_tool_change_counts_until_something_moves_again() -> None:
    """Nach dem Wechsel nennt LinuxCNC noch die Bewegung davor. Die Zeile sprang zurück, während
    die Spindel hochlief, und in einem Unterprogramm sprang der Fortschritt vor."""
    before = replace(IDLE, line=5)
    waiting = replace(IDLE, line=7, tool_change=True)
    here, there, far = (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (9.0, 0.0, 0.0)
    run = _underway()
    seen = []
    for observation, position in (
        *((before, here), (waiting, here), (before, here), (before, here)),
        # Eine Schleife kommt wieder an derselben Zeile vorbei.
        *((before, there), (before, far), (before, far)),
    ):
        run.observe(observation, position)
        seen.append(run.line)

    assert seen == [5, 7, 7, 7, 5, 5, 5]


def test_the_line_stays_also_when_nobody_has_to_change_anything() -> None:
    """Dasselbe Werkzeug noch einmal: Z fährt nach oben, aber LinuxCNC verlangt nichts. Das Ende der
    Fahrt sieht kein Takt genau."""
    before, rising = replace(IDLE, line=5), replace(IDLE, line=7, clearing=True)
    following = replace(IDLE, line=9)
    run = _underway()
    seen = []
    for observation, z in (
        *((before, -30.0), (rising, -20.0), (rising, -0.1), (before, 0.0), (before, 0.0)),
        *((following, -0.1), (before, -9.0)),
    ):
        run.observe(observation, (0.0, 0.0, z))
        seen.append(run.line)

    assert seen == [5, 7, 7, 7, 7, 9, 5]


# ---- Handgriffe ----------------------------------------------------------------------------------


def _activity(
    observation: Observation,
    *,
    quiet_ticks: int = QUIET_TICKS,
    held_ticks: int = 0,
    sequence: str | None = None,
    jogging: bool = False,
    setup: bool = False,
    program_active: bool = False,
    on_hold: bool = False,
) -> str:
    return activity_of(
        observation,
        quiet_ticks=quiet_ticks,
        held_ticks=held_ticks,
        sequence=sequence,
        jogging=jogging,
        setup=setup,
        program_active=program_active,
        on_hold=on_hold,
    )


def _ticks(situation: str) -> Iterator[tuple[Observation, int, int, bool]]:
    """Spiele eine Aufzeichnung ab: Beobachtung, ruhige und gehaltene Takte, wahre Bewegung."""
    quiet_ticks = held_ticks = 0
    step_from: tuple[int, int] | None = None
    for count, values in SITUATIONS[situation]:
        row = dict(zip(RECORDING["fields"], values, strict=True))
        joints = zip(row["velocity"], row["homing"], strict=True)
        stat = SimpleNamespace(
            **{name: value for name, value in row.items() if name != "homing"},
            joint=[{"velocity": float(v), "homing": homing} for v, homing in joints],
            joints=len(row["homed"]),
        )
        observation = readings.observe(
            LinuxCncDouble,  # type: ignore[arg-type]
            stat,
            tool_change=bool(row["tool_change"]),
            step_from=step_from,
        )
        for _ in range(count):
            quiet_ticks = quiet_ticks + 1 if observation.quiet else 0
            held_ticks = held_ticks + 1 if observation.held else 0
            yield observation, quiet_ticks, held_ticks, bool(row["really_moves"])
        if row["auto"] is not None:
            # So merkt es sich auch der Maschinenprozess, siehe Driver.run_program.
            stepping = row["auto"] == LinuxCncDouble.AUTO_STEP
            step_from = readings.place(stat) if stepping else None


def test_the_way_to_the_beginning_does_not_count() -> None:
    """Vor einem Probelauf und bei „Sicher anfahren“ fährt erst die Steuerung selbst."""
    run = ProgramRun(mode="safe_approach")
    for place in (0.0, 30.0, 50.0):
        run.observe(replace(IDLE, line=4), (place, 0.0, 0.0))
    assert (run.travelled_mm, run.line) == (0.0, None)

    run.begins()
    for place in (50.0, 62.0):
        run.observe(replace(IDLE, line=4), (place, 0.0, 0.0))
    assert (run.travelled_mm, run.line) == (12.0, 4)


def test_without_power_it_fails_also_on_the_way_there() -> None:
    run = ProgramRun(mode="z_locked")
    run.observe(replace(IDLE, power="estop"), (0.0, 0.0, 0.0))

    assert run.outcome == "failed"
