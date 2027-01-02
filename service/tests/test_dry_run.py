"""Probelauf und „Sicher anfahren“ im Maschinenprozess, ohne LinuxCNC (ADR-0032).

Dass der Echtzeitteil Z wirklich hält, prüfen ``test_z_lock.py`` und ``test_dry_run_live.py``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from types import SimpleNamespace
from typing import cast

import pytest

from core.machine.dry_run import DryRun
from core.machine.offsets import Offsets
from core.tool_data import ToolData, tool_documents
from tests.linuxcnc_double import Block, Dwell, End, Fault, Length, Move, Spindle, Stop, ToolChange
from tests.linuxcnc_double import ToolEntry as Tool
from tests.machine_bench import Bench

UP = "G53 G0 Z0"
DEEP: Sequence[Block] = (
    Spindle(1),
    Move(2, 20.0, z=-20.0),
    Move(3, 60.0, z=-45.0),
    Move(4, 90.0),
    End(5),
)


def _ready(blocks: Sequence[Block] = DEEP, *, z_mm: float = -15.0) -> Bench:
    """Eine referenzierte Maschine mit diesem Programm, Z steht irgendwo auf halber Höhe."""
    bench = Bench().ready().homed().loaded(blocks)
    bench.machine.axes[2].position = z_mm
    bench.machine.lines.clear()
    bench.run_for(0.1)
    return bench


def _started(blocks: Sequence[Block] = DEEP) -> Bench:
    bench = _ready(blocks)
    assert bench.request("program.start", mode="z_locked")["status"] == "accepted"
    bench.wait(lambda: _lock(bench) is not None)
    return bench


def _lock(bench: Bench) -> Mapping[str, float] | None:
    return cast(Mapping[str, float] | None, _machine(bench)["z_lock"])


def _machine(bench: Bench) -> Mapping[str, object]:
    return cast(Mapping[str, object], bench.status["machine"])


def _program_in(status: Mapping[str, object]) -> Mapping[str, object]:
    machine = cast(Mapping[str, object], status["machine"])
    return cast(Mapping[str, object], machine["program"])


def _spindle(bench: Bench) -> Mapping[str, object]:
    """Was der Status über sie sagt, außer der zuletzt genannten Drehzahl."""
    spindle = cast(Mapping[str, object], _machine(bench)["spindle"])
    return {name: value for name, value in spindle.items() if name != "rpm_word"}


def _tool(bench: Bench) -> Mapping[str, float]:
    return cast(Mapping[str, float], _machine(bench)["tool"])


def _is_over(bench: Bench) -> bool:
    return bench.activity == "idle" and _lock(bench) is None


# ---- Der gute Fall -------------------------------------------------------------------------------


def test_z_goes_up_is_held_and_comes_free_at_the_end() -> None:
    """Abnahme zu B-01: Das Programm läuft ganz durch, und Z steht dabei oben."""
    bench = _ready()
    assert bench.request("program.start", mode="z_locked")["status"] == "accepted"
    assert _lock(bench) is None, "Zuerst muss Z hinauf."
    assert bench.activity == "program"

    bench.wait(lambda: _lock(bench) is not None)
    assert bench.machine.lines[-1] == UP
    assert ("auto", bench.machine.AUTO_RUN, 0) not in bench.machine.calls, "Erst sperren."
    bench.wait(lambda: bench.machine.axes[2].position < -40.0)
    assert _lock(bench) == {"machine_mm": pytest.approx(0.0), "program_tool": 0}
    assert bench.z_axis.z_place_mm == pytest.approx(bench.z_axis.COUNTS_FROM_MM)

    bench.run_until("idle")
    assert _lock(bench) is None
    assert bench.machine.axes[2].position == 0.0
    assert bench.machine.axes[0].position == 90.0
    assert (bench.program["state"], bench.program["mode"]) == ("finished", "z_locked")
    assert bench.events("program_ended") == [
        "Der Probelauf von „part.ngc“ ist zu Ende. Gefräst ist noch nichts."
    ]
    assert bench.events("sequence_failed") == []


def test_the_status_says_what_really_happens() -> None:
    """Abnahme zu B-18: Die Sperre steht im Status, solange sie hält, auch nach dem Programmende.
    LinuxCNC glaubt dagegen, dass sich die Spindel dreht."""
    bench = _ready()
    before = _spindle(bench)
    bench.request("program.start", mode="z_locked")
    bench.wait(lambda: bench.machine.spindle_speed > 0)
    bench.run_for(0.1)
    # Auch nicht „eben eingeschaltet“: Sonst glaubte der Service keinem Messwert mehr.
    assert _spindle(bench) == before == {**before, "direction": "stopped", "rpm_set": 0.0}

    bench.run_until("idle")
    assert _spindle(bench)["switched_at"] == before["switched_at"]
    held = [_lock_of(status) is not None for status in bench.sent("status")]
    first, last = held.index(True), len(held) - 1 - held[::-1].index(True)
    assert all(held[first : last + 1]), "Dazwischen verschwindet sie nie."
    tasks = [status["activity"] for status in bench.sent("status")[first : last + 1]]
    assert "idle" not in tasks, "Solange sie hält, nimmt die Maschine nichts Neues an."
    # Das Programm ist da schon zu Ende: Jetzt holt die Steuerung die gedachte Achse herauf.
    assert tasks[-1] == "moving"
    assert _machine_of(bench.sent("status")[last])["program"] == {
        **bench.program,
        "state": "finished",
    }


def _lock_of(status: Mapping[str, object]) -> object:
    return _machine_of(status)["z_lock"]


def _machine_of(status: Mapping[str, object]) -> Mapping[str, object]:
    return cast(Mapping[str, object], status["machine"])


def test_the_way_up_is_no_part_of_the_program() -> None:
    """Der Service erkennt am gefahrenen Weg, wo auf seiner Bahn ein Programm ist."""
    bench = _started([Move(1, 50.0), End(2)])
    bench.run_until("idle")

    assert bench.program["travelled_mm"] == pytest.approx(50.0)
    assert bench.program["line"] == 1


def test_pause_and_single_block_work_as_always() -> None:
    bench = _started([Move(1, 30.0, z=-10.0), Stop(2), Move(3, 60.0, z=-30.0), End(4)])
    bench.run_until("program_paused")
    assert _lock(bench) is not None

    assert bench.request("program.resume")["status"] == "accepted"
    bench.run_until("idle")
    assert bench.machine.axes[0].position == 60.0
    assert _lock(bench) is None


def test_a_normal_start_moves_nothing_before_the_program() -> None:
    bench = _ready()
    assert bench.request("program.start")["status"] == "accepted"
    bench.run_until("idle")

    assert UP not in bench.machine.lines
    assert all(_lock_of(status) is None for status in bench.sent("status"))
    assert bench.machine.axes[2].position == -45.0


# ---- Anhalten ------------------------------------------------------------------------------------


@pytest.mark.parametrize("when", ["going up", "below", "coming back"])
def test_a_stop_ends_it_and_leaves_z_on_top(when: str) -> None:
    """# SAFETY: Die Sperre löst sich auch dann erst, wenn die gedachte Achse wieder oben ist."""
    bench = _ready(z_mm=-100.0)
    bench.request("program.start", mode="z_locked")
    bench.wait(_MOMENTS[when](bench))
    real_before = bench.z_axis.z_place_mm

    assert bench.request("program.stop")["status"] == "accepted"
    bench.wait(lambda: _is_over(bench))

    assert bench.program["state"] == ("finished" if when == "coming back" else "aborted")
    if when != "going up":
        assert bench.z_axis.z_place_mm == pytest.approx(real_before)
        assert bench.machine.axes[2].position == 0.0
    assert bench.machine.feed_override_enabled, "Auch wenn der Stopp kam, als er nicht zählte."
    assert bench.machine.spindle_speed == 0.0
    assert bench.events("sequence_failed") == []


_MOMENTS: Mapping[str, Callable[[Bench], Callable[[], bool]]] = {
    "going up": lambda bench: lambda: -90.0 < bench.machine.axes[2].position < -10.0,
    "below": lambda bench: (
        lambda: _lock(bench) is not None and bench.machine.axes[2].position < -30.0
    ),
    "coming back": lambda bench: (
        lambda: (
            _lock(bench) is not None
            and bench.machine.axes[0].position == 90.0
            and -40.0 < bench.machine.axes[2].position < -1.0
        )
    ),
}


def test_an_estop_in_the_middle_lets_go_by_itself() -> None:
    """# SAFETY: LinuxCNC nimmt dann keine Zeile mehr an, die die Achse zurückholen könnte."""
    bench = _started()
    bench.wait(lambda: bench.machine.axes[2].position < -30.0)
    bench.chain.estop_chain_closed = False
    bench.run_until("estop")
    bench.run_for(0.1)

    assert _lock(bench) is None
    assert bench.machine.axes[2].position == 0.0
    assert bench.program["state"] == "failed"
    bench.chain.estop_chain_closed = True
    assert bench.request("machine.enable")["status"] == "accepted"
    assert bench.activity == "idle"


def test_a_fault_in_the_program_ends_it_as_well() -> None:
    bench = _started([Move(1, 20.0, z=-30.0), Fault(2), End(3)])
    bench.wait(lambda: _is_over(bench))

    assert bench.program["state"] == "failed"
    assert bench.machine.axes[2].position == 0.0
    (text,) = bench.events("program_ended")
    assert str(text).startswith("Der Probelauf von „part.ngc“ wurde")


def test_it_changes_nothing_about_a_cutter_that_may_be_stuck() -> None:
    """Gefräst hat niemand. Wer vorher abgebrochen hat, wird weiter gefragt, bis Z oben war."""
    bench = _ready([Move(1, 20.0), End(2)])
    bench.request("program.start", mode="z_locked")
    bench.wait(lambda: bench.machine.axes[2].position > -10.0)
    bench.request("program.stop")
    bench.wait(lambda: _is_over(bench))

    assert _machine(bench)["run_interrupted"] is False


# ---- Werkzeuge -----------------------------------------------------------------------------------

_TWO_TOOLS: Sequence[Block] = (
    ToolChange(1, 5),
    Length(2, 50.0),
    Move(3, 20.0, z=-60.0),
    ToolChange(4, 6),
    Length(5, 30.0),
    Move(6, 40.0, z=-70.0),
    End(7),
)


def _with_a_tool(blocks: Sequence[Block] = _TWO_TOOLS) -> Bench:
    """T3 steckt, 20 mm lang, und der Bediener hat es so genannt."""
    bench = _ready(blocks)
    bench.machine.tool_table = (Tool(3, 20.0), Tool(3, 20.0), Tool(5, 50.0), Tool(6, 30.0))
    answer = bench.request("tool.set_in_spindle", tool=3, length_mm=20.0)
    assert answer["status"] == "accepted", answer
    bench.machine.lines.clear()
    return bench


def test_nobody_has_to_change_a_tool() -> None:
    """Es läuft durch. Danach steckt für die Steuerung wieder, was wirklich steckt."""
    bench = _with_a_tool()
    bench.request("program.start", mode="z_locked")
    bench.run_until("idle")

    assert bench.machine.tools_taken == [5, 6]
    assert "tool_change" not in bench.activities
    assert all(_change_of(status) is None for status in bench.sent("status"))
    while_held = [status for status in bench.sent("status") if _lock_of(status) is not None]
    assert {_tool_of(status) for status in while_held} == {3}
    assert bench.events("tool_change_passed") == [
        "Nicht wechseln: Im Probelauf bleibt T3 in der Spindel. Hier verlangt das Programm T5.",
        "Nicht wechseln: Im Probelauf bleibt T3 in der Spindel. Hier verlangt das Programm T6.",
    ]
    assert bench.machine.tool_in_spindle == 3
    assert Offsets.of(bench.machine).tool == (0.0, 0.0, 20.0)
    assert _tool(bench) == {"number": 3, "length_offset_active": True, "length_offset_mm": 20.0}
    assert _machine(bench)["aborted_change"] is None
    assert _machine(bench)["tool_told"] is True


def _change_of(status: Mapping[str, object]) -> object:
    return cast(Mapping[str, object], status["machine"])["tool_change"]


def _tool_of(status: Mapping[str, object]) -> int:
    return cast(Mapping[str, Mapping[str, int]], status["machine"])["tool"]["number"]


def test_meanwhile_the_status_names_the_tool_the_program_works_with() -> None:
    bench = _with_a_tool()
    bench.request("program.start", mode="z_locked")
    bench.wait(lambda: bench.machine.axes[0].position > 30.0)

    assert _lock(bench) == {"machine_mm": pytest.approx(0.0), "program_tool": 6}
    assert _tool(bench)["number"] == 3


def test_without_power_the_real_tool_waits_until_after_homing() -> None:
    """# SAFETY: LinuxCNC rechnet noch mit T6, und das nächste Programm verlangte es nicht mehr. Es
    führe mit der Länge von T6 und dem Fräser T3."""
    bench = _with_a_tool()
    bench.request("program.start", mode="z_locked")
    bench.wait(lambda: bench.machine.axes[0].position > 30.0)
    assert bench.request("machine.disable")["status"] == "accepted"
    bench.run_for(0.2)
    assert bench.machine.tool_in_spindle == 6
    assert _tool(bench) == {"number": 3, "length_offset_active": True, "length_offset_mm": 20.0}

    bench.request("machine.enable")
    assert _tool(bench)["number"] == 3
    bench.machine.lines.clear()
    bench.request("axis.home", axis="all")
    bench.run_until("idle")
    assert bench.machine.tool_in_spindle == 3
    assert _tool(bench)["length_offset_mm"] == 20.0
    assert bench.machine.lines.index("M61 Q3") < bench.machine.lines.index(
        "G43.1 X0.000000000 Y0.000000000 Z20.000000000"
    )


def _new_table(bench: Bench, *tools: Tool) -> None:
    """Schreibe die Werkzeugtabelle wie der Service und lass sie laden."""
    bench.machine.tool_file = tools
    entries = tuple(ToolData(tool.id, tool.zoffset, tool.diameter) for tool in tools)
    answer = bench.request("tool.table.update", tools=tool_documents(entries), length_counts=True)
    assert answer["status"] == "accepted", answer


@pytest.mark.parametrize("ends", ["machine.disable", "program.stop", "by itself"])
def test_a_length_measured_after_the_run_counts(ends: str) -> None:
    """# SAFETY: „So rechnet die Steuerung ab sofort“, hieß es, und nach der Referenzfahrt galt
    wieder die alte. Die Spitze stand 15 mm zu tief (B-389)."""
    bench = _with_a_tool()
    bench.request("program.start", mode="z_locked")
    bench.wait(lambda: bench.machine.axes[0].position > 30.0)
    if ends != "by itself":
        bench.request(ends)
    bench.run_until("off" if ends == "machine.disable" else "idle")
    # T6 hat auch eine neue. Die zählt nicht, denn es steckt nicht.
    _new_table(bench, Tool(3, 35.0), Tool(5, 50.0), Tool(6, 31.0))
    if ends == "machine.disable":
        bench.request("machine.enable")
        bench.request("axis.home", axis="all")
        bench.run_until("idle")
    bench.run_for(0.5)

    assert _tool(bench) == {"number": 3, "length_offset_active": True, "length_offset_mm": 35.0}
    assert Offsets.of(bench.machine).tool == (0.0, 0.0, 35.0)
    assert bench.machine.tool_in_spindle == 3


def test_an_offset_to_the_side_comes_back_as_well() -> None:
    """Ein Halter kann auch seitlich versetzt sein. Ohne das bohrte das nächste Programm daneben."""
    bench = _with_a_tool()
    offset = (1.5, -2.0, 20.0, *(0.0,) * 6)
    bench.machine.tool_offset = bench.machine.interpreter.tool_offset = offset
    bench.request("program.start", mode="z_locked")
    bench.run_until("idle")

    assert Offsets.of(bench.machine).tool == (1.5, -2.0, 20.0)


def test_if_linuxcnc_keeps_the_other_tool_nobody_goes_on() -> None:
    """# SAFETY: Glaubte man ihm das Kommando einfach, führe das nächste Programm mit der Länge von
    T6 und dem Fräser T3, und niemand fragte danach."""
    bench = _with_a_tool()
    bench.request("program.start", mode="z_locked")
    bench.wait(lambda: bench.machine.axes[0].position > 30.0)
    bench.machine.keeps_its_tool = True
    bench.run_for(3.0)

    assert _tool(bench)["number"] == 3, "So lange nennt der Status das wirkliche."
    assert any("nicht wie angezeigt" in str(text) for text in bench.events("sequence_failed"))
    refused = bench.request("program.start")
    assert refused["status"] == "rejected"
    assert ("auto", bench.machine.AUTO_RUN, 0) not in bench.machine.calls[-3:]


@pytest.mark.parametrize("when", ["before homing", "at once"])
def test_a_tool_that_left_the_table_ends_as_an_empty_spindle(when: str) -> None:
    """# SAFETY: LinuxCNC nennt kein Werkzeug, das nicht in seiner Tabelle steht. Danach scheiterte
    alles, MDI, Nullen und sogar „Was steckt?“ (B-394). Mit leerer Spindel verlangt es jedes."""
    bench = _with_a_tool()
    bench.request("program.start", mode="z_locked")
    bench.wait(lambda: bench.machine.axes[0].position > 30.0)
    if when == "before homing":
        bench.request("machine.disable")
        bench.run_until("off")
        _new_table(bench, Tool(5, 50.0), Tool(6, 30.0))
        bench.request("machine.enable")
        bench.request("axis.home", axis="all")
    else:  # Es fehlte schon vorher, und trotzdem lief der Probelauf.
        bench.machine.tool_table = bench.machine.tool_table[2:]
    bench.run_until("idle")

    assert bench.events("sequence_failed") == []
    assert bench.machine.tool_in_spindle == 0
    assert _machine(bench)["tool_told"] is False, "Was steckt, muss wieder jemand sagen."
    assert bench.request("tool.set_in_spindle", tool=5, length_mm=50.0)["status"] == "accepted"
    assert _tool(bench) == {"number": 5, "length_offset_active": True, "length_offset_mm": 50.0}


def test_an_empty_spindle_stays_empty() -> None:
    bench = _started([ToolChange(1, 5), Move(2, 20.0), End(3)])
    bench.run_until("idle")

    assert bench.machine.tool_in_spindle == 0
    assert bench.events("tool_change_passed") == [
        "Nicht wechseln: Im Probelauf bleibt die Spindel leer. Hier verlangt das Programm T5."
    ]


def test_a_doubt_from_before_stays_a_doubt() -> None:
    """Hat jemand vorher einen Wechsel abgebrochen, weiß auch nach einem Probelauf niemand, was
    steckt. LinuxCNC selbst ist inzwischen darüber hinweg."""
    bench = _with_a_tool()
    bench.request("program.start")
    bench.run_until("tool_change")
    bench.request("program.stop")
    bench.run_until("idle")
    doubt = _machine(bench)["aborted_change"]
    assert doubt == {"wanted": [5], "in_spindle": 3}

    bench.request("program.start", mode="z_locked")
    bench.run_until("program")
    bench.run_until("idle")
    assert _machine(bench)["aborted_change"] == doubt


def test_a_stop_in_the_middle_of_a_change_leaves_nothing_behind() -> None:
    """Im Echtzeitteil zählt nur die Flanke. Bliebe die Bestätigung stehen, wartete der nächste
    echte Wechsel ohne Ende."""
    bench = _with_a_tool()
    bench.tools.is_deaf = True
    bench.request("program.start", mode="z_locked")
    bench.wait(lambda: bench.events("tool_change_passed") != [])
    bench.request("program.stop")
    bench.wait(lambda: _is_over(bench))

    bench.tools.is_deaf = False
    assert bench.request("program.start")["status"] == "accepted"
    bench.run_until("tool_change")
    change = cast(Mapping[str, int], _machine(bench)["tool_change"])
    assert bench.request("tool_change.confirm", **change)["status"] == "accepted"
    bench.wait(lambda: bench.machine.tools_taken == [5])


def test_without_the_lock_it_confirms_no_tool_change() -> None:
    """# SAFETY: Hier wechselt niemand. Was danach kommt, darf nur LinuxCNC so glauben."""
    confirmed: list[bool] = []
    holder = SimpleNamespace(z_is_held=False, hold_z=lambda _active: None)
    changer = SimpleNamespace(requested_tool=5, confirm_tool=confirmed.append)
    driver = SimpleNamespace(clock=lambda: 0.0)
    dry_run = DryRun(driver, holder, changer, lambda _line: iter(()))  # type: ignore[arg-type]

    assert dry_run.pass_tool_change() is None
    assert confirmed == []
    holder.z_is_held = True
    assert dry_run.pass_tool_change() == 5
    assert confirmed == [True]
    # Geht jetzt der Strom weg, steht die Anforderung in diesem Takt noch da.
    dry_run.let_go()
    assert confirmed == [True, False]


def test_an_unanswered_change_ends_the_run() -> None:
    """Sonst stünde der Probelauf ohne ein Wort für immer."""
    bench = _with_a_tool()
    bench.tools.is_deaf = True
    bench.request("program.start", mode="z_locked")
    bench.wait(lambda: _is_over(bench))

    assert bench.events("sequence_failed") == [
        "LinuxCNC nimmt die Bestätigung des Werkzeugs nicht an."
    ]
    assert len(bench.events("tool_change_passed")) == 1
    assert bench.program["state"] == "failed"


# ---- Wenn die Sperre nicht tut, was sie soll -----------------------------------------------------


def test_without_the_lock_the_program_never_begins() -> None:
    """# SAFETY: Sonst führe es auf volle Tiefe, und die Anzeige sagte Probelauf."""
    bench = _ready()
    bench.z_axis.fault = "never"
    bench.request("program.start", mode="z_locked")
    bench.run_until("idle")

    assert ("auto", bench.machine.AUTO_RUN, 0) not in bench.machine.calls
    assert bench.events("sequence_failed") == ["Die Z-Sperre hält nicht."]
    assert bench.program["state"] == "failed"
    assert bench.machine.axes[0].position == 0.0


@pytest.mark.parametrize("fault", ["gone", "slips"])
def test_if_she_moves_after_all_the_machine_goes_off(fault: str) -> None:
    """# SAFETY: Etwa durch eigene HAL-Zeilen. Das Programm ist da schon auf dem Weg hinab."""
    bench = _started()
    bench.wait(lambda: bench.machine.axes[2].position < -5.0)
    if fault == "gone":
        bench.z_axis.fault = "gone"
    else:
        bench.z_axis.slips_mm = -0.04
        bench.run_for(0.1)
        assert bench.activity == "program", "So wenig ist Rundung."
        assert _lock(bench) == {"machine_mm": pytest.approx(-0.04), "program_tool": 0}
        bench.z_axis.slips_mm = -0.06
    bench.run_until("off", 2.0)

    (text,) = bench.events("sequence_failed")
    assert str(text).endswith("Die Maschine wird ausgeschaltet.")
    assert bench.program["state"] == "failed"


def test_a_lock_that_is_gone_is_noticed_before_she_moves() -> None:
    """# SAFETY: Dieses Programm fährt gerade nur zur Seite. Der nächste Satz kann in die Tiefe
    führen."""
    bench = _started([Move(1, 200.0), End(2)])
    bench.wait(lambda: bench.machine.axes[0].position > 20.0)
    bench.z_axis.fault = "gone"
    bench.run_until("off", 1.0)

    assert bench.machine.axes[0].position < 100.0
    assert bench.events("sequence_failed") == [
        "Die Z-Sperre des Probelaufs ist weg. Die Maschine wird ausgeschaltet."
    ]


def test_a_lock_that_does_not_let_go_ends_with_the_machine_off() -> None:
    """# SAFETY: LinuxCNC läge mit Z falsch. Ohne Strom übernimmt es, was der Antrieb meldet."""
    bench = _started()
    bench.z_axis.fault = "always"
    bench.run_until("off")

    (text,) = bench.events("sequence_failed")
    assert str(text).startswith("Z ließ sich nach dem Probelauf nicht freigeben.")
    refused = bench.request("machine.enable")
    assert refused["status"] == "rejected"
    assert "noch vom Probelauf gesperrt" in str(refused["message"])

    bench.z_axis.fault = None
    assert bench.request("machine.enable")["status"] == "accepted"


def test_if_linuxcnc_does_not_come_back_up_the_machine_goes_off() -> None:
    """# SAFETY: Etwa, weil Z wegen eines Fehlers nicht mehr hinauf fährt."""
    bench = _started([Move(1, 20.0, z=-30.0), End(2)])
    bench.wait(lambda: bench.machine.axes[2].position < -20.0)
    bench.machine.limits[2] = (-120.0, -10.0)
    bench.run_until("off")
    bench.run_for(0.1)

    assert _lock(bench) is None
    assert any("nicht freigeben" in str(text) for text in bench.events("sequence_failed"))


def test_nothing_else_may_begin_while_she_is_held() -> None:
    """# SAFETY: LinuxCNC weiß so lange nicht, wo Z steht."""
    bench = _started()
    bench.wait(lambda: bench.machine.axes[2].position < -30.0)
    for name, params in (
        ("mdi.execute", {"line": "G0 Z-5"}),
        ("wcs.zero_axis", {"axis": "z", "wcs": "g54", "position_mm": 0.0}),
        ("program.start", {}),
    ):
        assert bench.request(name, **params)["reason"] == "busy"


@pytest.mark.parametrize(("z_mm", "ends"), [(0.0, "idle"), (-15.0, "off")])
def test_the_machine_is_not_ready_as_long_as_a_lock_is_left(z_mm: float, ends: str) -> None:
    """# SAFETY: Auch wenn sie aus einem Grund hält, den niemand kennt. Der nächste Versuch räumt
    auf. Hält sie Z nicht ganz oben fest, geht das nur ohne Strom."""
    bench = _ready(z_mm=z_mm)
    bench.z_axis.hold_z(True)
    bench.run_for(0.1)
    assert bench.activity != "idle"

    bench.run_for(6.0)
    assert bench.activity == ends
    assert _lock(bench) is None
    assert bench.machine.axes[2].position == z_mm


def test_right_after_tidying_up_a_lock_counts_as_well() -> None:
    """# SAFETY: Aufgeräumt wird nur alle paar Sekunden. Dazwischen glaubte man der Maschine sonst,
    dass sie bereit ist."""
    bench = _ready(z_mm=0.0)
    bench.z_axis.hold_z(True)
    bench.run_until("moving")
    bench.run_until("idle")
    bench.z_axis.hold_z(True)
    bench.run_for(0.2)

    assert bench.activity == "moving"
    assert bench.request("mdi.execute", line="G0 Z-5")["reason"] == "busy"


@pytest.mark.parametrize("rapid", [0, 10])
def test_a_stop_is_confirmed_as_soon_as_everything_stands(rapid: int) -> None:
    """# SAFETY: Bis dahin stand „Stopp nicht bestätigt, Not-Aus benutzen!“ da: Die gedachte Achse
    kam im Eilgang zurück, und den hatte der Bediener fast auf null gestellt (B-381)."""
    bench = _ready([Move(2, 20.0, z=-20.0), Move(3, 60.0, z=-90.0), Move(4, 90.0), End(9)])
    bench.request("program.start", mode="z_locked")
    bench.wait(lambda: bench.machine.axes[2].position < -60.0)
    assert bench.request("override.set", target="rapid", value=rapid)["status"] == "accepted"
    began_at = bench.clock.now

    assert bench.request("program.stop")["status"] == "accepted"
    assert bench.clock.now - began_at < 1.0
    assert bench.machine.axes[0].velocity == 0.0
    assert _lock(bench) is not None, "Die gedachte Achse ist noch unterwegs."
    assert bench.activity == "moving", "Kein Programm mehr, und nichts darf beginnen."
    # Der Lauf ist da schon zu Ende, und er nennt die Zeile, in der er hielt.
    assert (bench.program["state"], bench.program["line"]) == ("aborted", 3)
    travelled = bench.program["travelled_mm"]
    # Auch wer noch einmal drückt, muss nicht warten.
    bench.run_for(0.2)
    began_at = bench.clock.now
    assert bench.request("program.stop")["status"] == "accepted"
    assert bench.clock.now - began_at < 1.0

    bench.wait(lambda: _is_over(bench))
    assert bench.clock.now - began_at < 6.0, "Der Regler für den Eilgang zählt dabei nicht."
    assert bench.machine.feed_override_enabled, "Danach zählt er wieder."
    assert (bench.program["line"], bench.program["travelled_mm"]) == (3, travelled)
    assert bench.events("program_ended") == [
        "Der Probelauf von „part.ngc“ wurde in Zeile 3 vom Bediener beendet."
    ]


# ---- Pause auf dem Weg zum Programm --------------------------------------------------------------

_THERE = {"x": 130.0, "y": 85.5}
_ON_THE_WAY: Mapping[str, tuple[str, int]] = {
    "dry run, going up": ("z_locked", 2),
    "approach, going up": ("safe_approach", 2),
    "approach, going over": ("safe_approach", 0),
}


def _going(when: str) -> tuple[Bench, int]:
    """Ein Start, der seine Achse gerade zum Anfang des Programms fährt."""
    mode, axis = _ON_THE_WAY[when]
    bench = _ready([Move(1, 150.0), End(2)], z_mm=-60.0)
    place = _THERE if mode == "safe_approach" else None
    assert bench.request("program.start", mode=mode, begin_at=place)["status"] == "accepted"
    bench.wait(lambda: abs(bench.machine.axes[axis].velocity) > 0.0)
    bench.run_for(0.2)
    return bench, axis


@pytest.mark.parametrize("when", _ON_THE_WAY)
def test_pause_holds_the_way_to_the_program(when: str) -> None:
    """# SAFETY: Dort war „Pause“ abgelehnt. 3 s später drehte die Spindel und fräste (B-382)."""
    bench, axis = _going(when)
    assert bench.request("program.pause")["status"] == "accepted"
    bench.run_until("program_paused")
    place = [one.position for one in bench.machine.axes]
    bench.run_for(5.0)

    assert [one.position for one in bench.machine.axes] == place
    assert bench.activity == "program_paused"
    assert ("auto", bench.machine.AUTO_RUN, 0) not in bench.machine.calls
    assert bench.program["state"] == "active"

    assert bench.request("program.resume")["status"] == "accepted"
    bench.run_for(0.1)
    assert bench.machine.axes[axis].velocity != 0.0
    bench.run_until("idle")
    assert bench.program["state"] == "finished"
    assert bench.machine.axes[0].position == 150.0
    assert bench.events("sequence_failed") == []


@pytest.mark.parametrize("mode", ["normal", "z_locked", "safe_approach"])
def test_pause_right_after_start_holds_as_well(mode: str) -> None:
    """Da gleicht die Steuerung noch ab. Nichts fährt los, bis jemand „Fortsetzen“ sagt."""
    for ticks in range(0, 40, 3):
        bench = _ready([Move(1, 150.0), End(2)], z_mm=-60.0)
        place = _THERE if mode == "safe_approach" else None
        start = bench.send("program.start", mode=mode, begin_at=place)
        bench.run_for(0.02 * (ticks + 1))
        pressed_at = [one.position for one in bench.machine.axes]
        pause = bench.request("program.pause")
        assert pause["status"] == "accepted", (mode, ticks, pause)
        # Auch der Start ist angenommen. Sonst hieße es nach 10 s, die Steuerung sei ausgefallen.
        answer = bench.answer(start)
        assert answer["status"] == "accepted", (mode, ticks)
        # Und der Status davor nennt den Lauf schon. Sonst hielte der Service ihn für beendet, und
        # danach fehlten Fortschritt und Restzeit (B-401).
        messages = bench.channel.messages
        before = messages[: messages.index(answer)]
        last = next(one for one in reversed(before) if one["type"] == "status")
        assert _program_in(last)["state"] == "active", (mode, ticks)
        bench.run_until("program_paused")
        place_then = [one.position for one in bench.machine.axes]
        # Mehr als bremsen darf danach keine Achse, auch nicht mit der nächsten Zeile.
        assert place_then == pytest.approx(pressed_at, abs=3.0), (mode, ticks)
        bench.run_for(3.0)
        assert [one.position for one in bench.machine.axes] == place_then, (mode, ticks)
        assert bench.activity == "program_paused"
        assert bench.request("program.resume")["status"] == "accepted"
        bench.run_until("idle")
        assert bench.program["state"] == "finished", (mode, ticks)
        assert bench.events("sequence_failed") == []


@pytest.mark.parametrize("single_block", [False, True], ids=["in einem Zug", "Einzelsatz"])
@pytest.mark.parametrize("mode", ["normal", "z_locked", "safe_approach"])
def test_only_the_control_begins_the_program(mode: str, single_block: bool) -> None:
    """# SAFETY: Kam „Pause“ beim letzten Bremsen, war die Fahrt dabei zu Ende, und „Fortsetzen“
    hieß für LinuxCNC: das Programm lesen. Im Einzelsatz drehte die Spindel, und es fräste los,
    statt vor der ersten Zeile zu halten (B-397). Gedrückt wird hier in jedem Takt davor."""
    place = {"x": 130.0, "y": 0.0} if mode == "safe_approach" else None
    for ticks in range(1, 200):
        bench = _ready([Move(1, 150.0), End(2)], z_mm=-5.0)
        machine = bench.machine
        machine.axes[0].position = 120.0
        bench.request("program.set_single_block", enabled=single_block)
        begins = ("auto", machine.AUTO_STEP) if single_block else ("auto", machine.AUTO_RUN, 0)
        bench.send("program.start", mode=mode, begin_at=place)
        bench.run_for(0.02 * ticks)
        if begins in machine.calls:
            break
        assert bench.request("program.pause")["status"] == "accepted", ticks
        bench.run_until("program_paused")
        bench.run_for(0.5)
        assert begins not in machine.calls, ticks
        assert bench.request("program.resume")["status"] == "accepted", ticks
        if single_block:
            bench.wait(lambda: begins in machine.calls)  # noqa: B023
            bench.run_for(2.0)
            stood_at = {"safe_approach": 130.0}.get(mode, 120.0)
            assert (bench.activity, machine.axes[0].position) == ("program_paused", stood_at), ticks
            for _ in range(3):  # Bis vor den Satz, der Satz und das Ende.
                assert bench.request("program.resume")["status"] == "accepted"
                bench.run_for(2.0)
        bench.run_until("idle")
        assert (bench.program["state"], machine.axes[0].position) == ("finished", 150.0), ticks
        assert machine.calls.count(("auto", machine.AUTO_RUN, 0)) == (not single_block), ticks
        assert bench.events("sequence_failed") == [], ticks
    assert ticks > {"normal": 3, "z_locked": 15, "safe_approach": 30}[mode]


@pytest.mark.parametrize("ends", ["program.stop", "machine.disable", "estop"])
@pytest.mark.parametrize("when", _ON_THE_WAY)
def test_a_held_way_can_be_given_up(when: str, ends: str) -> None:
    bench, _ = _going(when)
    bench.request("program.pause")
    bench.run_until("program_paused")
    if ends == "estop":
        bench.machine.estop_chain_closed = lambda: False
        bench.run_until("estop")
    else:
        assert bench.request(ends)["status"] == "accepted"
        bench.run_until("idle" if ends == "program.stop" else "off")
    bench.run_for(1.0)

    assert ("auto", bench.machine.AUTO_RUN, 0) not in bench.machine.calls
    assert bench.program["state"] == ("failed" if ends == "estop" else "aborted")
    assert all(one.velocity == 0.0 for one in bench.machine.axes)
    assert _lock(bench) is None


def test_an_error_while_held_ends_it_without_waiting() -> None:
    """# SAFETY: Niemand muss zuerst „Fortsetzen“ drücken, damit die Maschine wieder bereit wird."""
    bench, _ = _going("approach, going up")
    bench.request("program.pause")
    bench.run_until("program_paused")
    bench.machine.report("joint 0 following error")
    bench.run_until("idle")

    assert bench.program["state"] == "failed"
    assert ("auto", bench.machine.AUTO_RUN, 0) not in bench.machine.calls


def test_single_block_can_be_chosen_while_the_way_is_held() -> None:
    """Die Taste ist in jeder Pause bedienbar. Dann hält das Programm vor seiner ersten Zeile."""
    bench, _ = _going("approach, going up")
    bench.request("program.pause")
    bench.run_until("program_paused")
    assert bench.request("program.set_single_block", enabled=True)["status"] == "accepted"
    assert bench.request("program.resume")["status"] == "accepted"
    bench.wait(lambda: ("auto", bench.machine.AUTO_STEP) in bench.machine.calls)
    bench.run_until("program_paused")
    assert bench.machine.axes[0].position == 130.0


def test_a_run_that_is_active_names_its_kind_from_the_first_moment() -> None:
    """Davor gleicht die Steuerung noch ab, und das gehört zu keinem Lauf. Die Oberfläche hält sich
    daran: Erst mit ``active`` nennt sie ihn (B-388)."""
    bench = _ready([Move(1, 30.0), End(2)], z_mm=-60.0)
    for mode in ("normal", "z_locked"):
        bench.channel.messages.clear()
        bench.request("program.start", mode=mode)
        bench.run_until("idle")
        seen = [
            (program["state"], program["mode"])
            for status in bench.sent("status")
            if status["activity"] == "program"
            for program in [cast(Mapping[str, object], _machine_of(status)["program"])]
        ]
        assert ("active", mode) in seen
        assert {kind for state, kind in seen if state == "active"} == {mode}


def test_a_start_that_is_refused_leaves_the_last_run_as_it_was() -> None:
    bench = _ready([Move(1, 30.0), End(2)])
    bench.request("program.start")
    bench.run_until("idle")
    outdated = cast(int, bench.revision) - 1
    bench.request("program.start", mode="z_locked", revision=outdated)
    bench.run_for(0.5)

    assert (bench.program["state"], bench.program["mode"]) == ("finished", "normal")


# ---- Sicher anfahren -----------------------------------------------------------------------------


def test_first_up_then_over_the_first_cut_then_the_program() -> None:
    """Abnahme zu E14. Nichts davon geschieht zugleich."""
    bench = _ready([Move(1, 130.0, z=-20.0), End(2)])
    place = {"x": 130.0, "y": 85.5}
    assert bench.request("program.start", mode="safe_approach", begin_at=place)["status"] == (
        "accepted"
    )
    bench.wait(lambda: bench.machine.axes[0].position > 0.0)
    assert bench.machine.axes[2].position == 0.0
    assert ("auto", bench.machine.AUTO_RUN, 0) not in bench.machine.calls
    bench.wait(lambda: ("auto", bench.machine.AUTO_RUN, 0) in bench.machine.calls)
    assert [axis.position for axis in bench.machine.axes] == [130.0, 85.5, 0.0]

    bench.run_until("idle")
    first = bench.machine.lines.index(UP)
    assert bench.machine.lines[first + 1] == "G53 G0 X130.000000 Y85.500000"
    assert bench.machine.axes[2].position == -20.0, "Jetzt fährt Z wirklich."
    assert (bench.program["state"], bench.program["mode"]) == ("finished", "safe_approach")
    assert bench.program["travelled_mm"] == pytest.approx(20.0)
    assert all(_lock_of(status) is None for status in bench.sent("status"))
    assert bench.events("program_ended") == ["Programm „part.ngc“ ist fertig."]


@pytest.mark.parametrize("axis", [2, 0])
def test_a_stop_on_the_way_never_begins_the_program(axis: int) -> None:
    bench = _ready([Move(1, 130.0), End(2)], z_mm=-60.0)
    bench.request("program.start", mode="safe_approach", begin_at={"x": 130.0, "y": 85.5})
    bench.wait(lambda: abs(bench.machine.axes[axis].velocity) > 0.0)
    bench.run_for(0.1)
    bench.request("program.stop")
    bench.run_until("idle")
    bench.run_for(0.1)

    assert ("auto", bench.machine.AUTO_RUN, 0) not in bench.machine.calls
    assert bench.program["state"] == "aborted"
    # Ist Z noch nicht oben, steckt der Fräser vielleicht noch im Teil. Danach wird gefragt.
    assert _machine(bench)["run_interrupted"] is (axis == 2)


def test_if_an_axis_does_not_arrive_nothing_begins() -> None:
    """# SAFETY: Die Prüfung hat von dort gerechnet und von nirgends sonst."""
    bench = _ready([Move(1, 130.0), End(2)])
    bench.machine.limits[1] = (0.0, 50.0)
    bench.request("program.start", mode="safe_approach", begin_at={"x": 130.0, "y": 85.5})
    bench.run_until("idle")

    assert ("auto", bench.machine.AUTO_RUN, 0) not in bench.machine.calls
    assert bench.program["state"] == "failed"


@pytest.mark.parametrize(
    ("mode", "axis", "says"),
    [
        ("z_locked", 2, "Z ist nicht ganz oben angekommen."),
        ("safe_approach", 2, "Z ist nicht ganz oben angekommen."),
        ("safe_approach", 1, "X und Y sind nicht über dem ersten Schnitt angekommen."),
    ],
)
def test_if_an_axis_stands_somewhere_else_nothing_begins(mode: str, axis: int, says: str) -> None:
    """# SAFETY: Auch wenn LinuxCNC nichts davon sagt. Gesperrt stünde Z sonst mitten im Teil."""
    bench = _ready([Move(1, 130.0), End(2)], z_mm=-60.0)
    place = {"x": 130.0, "y": 85.5} if mode == "safe_approach" else None
    bench.request("program.start", mode=mode, begin_at=place)
    moving = bench.machine.axes[axis]
    bench.wait(lambda: abs(moving.velocity) > 0.0)
    assert moving.travel is not None
    moving.travel.target = moving.position + 3.0
    bench.run_until("idle")

    assert bench.events("sequence_failed") == [says]
    assert ("auto", bench.machine.AUTO_RUN, 0) not in bench.machine.calls
    assert all(_lock_of(status) is None for status in bench.sent("status"))
    assert bench.program["state"] == "failed"


@pytest.mark.parametrize("mode", ["z_locked", "safe_approach"])
def test_the_answer_comes_before_the_way_up(mode: str) -> None:
    """Der Weg dauert länger, als der Service auf eine Antwort wartet."""
    bench = _ready([Dwell(1, 0.1), End(2)], z_mm=-119.0)
    place = {"x": 200.0, "y": 100.0} if mode == "safe_approach" else None
    began_at = bench.clock.now
    answer = bench.request("program.start", mode=mode, begin_at=place)

    assert answer["status"] == "accepted"
    assert bench.clock.now - began_at < 0.5
    assert bench.program["state"] == "active"
    bench.run_until("idle")
    assert bench.program["state"] == "finished"


@pytest.mark.parametrize("mode", ["z_locked", "safe_approach"])
def test_an_outdated_check_moves_nothing(mode: str) -> None:
    """Abgelehnt wird vor der ersten Bewegung, nicht danach."""
    bench = _ready()
    answer = bench.request(
        "program.start",
        mode=mode,
        begin_at={"x": 1.0, "y": 1.0},
        revision=cast(int, bench.revision) - 1,
    )

    assert answer["reason"] == "check_outdated"
    bench.run_for(0.5)
    assert bench.machine.lines == []
    assert bench.program["mode"] is None


@pytest.mark.parametrize("mode", ["z_locked", "safe_approach"])
def test_the_range_of_the_program_before_does_not_count_on_the_way(mode: str) -> None:
    """# SAFETY: Der geprüfte Bereich gilt erst, wenn das Programm beginnt, und nur für dieses. Der
    vom letzten hielt die Maschine auf dem Weg nach oben an, am echten LinuxCNC gefunden."""
    bench = _ready([Move(1, 30.0), End(2)], z_mm=-40.0)
    narrow = {"min": {"x": 0.0, "y": 0.0, "z": -40.0}, "max": {"x": 30.0, "y": 0.0, "z": -40.0}}
    assert bench.request("program.start", checked_range=narrow)["status"] == "accepted"
    bench.run_until("idle")
    assert bench.program["state"] == "finished"

    wide = {"min": {"x": 30.0, "y": 0.0, "z": 0.0}, "max": {"x": 90.0, "y": 50.0, "z": 0.0}}
    place = {"x": 90.0, "y": 50.0} if mode == "safe_approach" else None
    bench.request("program.start", mode=mode, begin_at=place, checked_range=wide)
    bench.run_for(0.1)
    bench.run_until("idle")
    assert bench.events("sequence_failed") == []
    assert bench.program["state"] == "finished"


def test_in_a_dry_run_the_checked_range_counts_as_well() -> None:
    """Auch Z: LinuxCNC rechnet sie ganz, und was die Prüfung nicht kennt, soll auffallen."""
    bench = _ready([Move(1, 30.0, z=-30.0), End(2)])
    checked = {"min": {"x": 0.0, "y": 0.0, "z": -10.0}, "max": {"x": 30.0, "y": 0.0, "z": 0.0}}
    bench.request("program.start", mode="z_locked", checked_range=checked)
    bench.wait(lambda: _is_over(bench))

    assert bench.program["state"] == "failed"
    (text,) = bench.events("sequence_failed")
    assert str(text).startswith("Achse Z verlässt den geprüften Bereich")
