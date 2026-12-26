"""Mit welchen Nullpunkten rechnet ein Programm, die es nicht selbst gesetzt hat? (B-124)"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from core.preview.program_text import ProgramText
from core.preview.zero_use import ZeroUse
from core.zero_points import (
    SYSTEM,
    FirstSystem,
    ZeroPoints,
    fixed_place_number,
    origin_number,
    rotation_number,
    shift_number,
    suspended_number,
)

_NAMES = {
    **{f"shift {axis}": shift_number(place) for place, axis in enumerate("xyz")},
    **{f"suspended {axis}": suspended_number(place) for place, axis in enumerate("xyz")},
    **{f"g28 {axis}": fixed_place_number(28, place) for place, axis in enumerate("xyz")},
    **{f"g30 {axis}": fixed_place_number(30, place) for place, axis in enumerate("xyz")},
    **{f"g54 {axis}": origin_number(1, place) for place, axis in enumerate("xyz")},
    **{f"g55 {axis}": origin_number(2, place) for place, axis in enumerate("xyz")},
    "g54 turned": rotation_number(1),
    "g55 turned": rotation_number(2),
    "system": SYSTEM,
}
_ALL = {"shift x", "shift y", "shift z", "g54 x", "g54 y", "g54 z", "g54 turned"}


@dataclass
class To:
    """Eine Fahrt an eine Stelle dieser Achsen. Dabei gilt ``changed`` anders als beim Start."""

    axes: str
    changed: dict[str, float] = field(default_factory=dict)


Step = str | To


def _used(steps: list[Step], **start: float) -> tuple[ZeroUse, dict[str, int]]:
    """Gehe ein Programm durch, Zeile für Zeile. Vorher gilt G54, solange kein To etwas ändert."""
    given = {name.replace("_", " "): value for name, value in start.items()}
    before = ZeroPoints({_NAMES[name]: value for name, value in given.items()})
    use = ZeroUse(before)
    now = before
    text = ProgramText(
        "\n".join(step if isinstance(step, str) else "G1" for step in steps).encode()
    )
    for line, step in enumerate(steps, start=1):
        if isinstance(step, To):
            changed = {_NAMES[name]: value for name, value in step.changed.items()}
            now = ZeroPoints({**now.values, **changed})
            if not use.is_settled(now.system):
                use.move(tuple(axis in step.axes for axis in "xyz"), now, line)
        else:
            block = text.block(line)
            assert block is not None, f"Diese Zeile fällt nicht auf: {step}"
            use.take_note(block, now.system, line)
    names = {number: name for name, number in _NAMES.items()}
    return use, {names[number]: line for number, line in use.lines.items()}


@pytest.mark.parametrize(
    ("steps", "used"),
    [
        ([To("z"), To("xy")],
         {"shift z": 1, "g54 z": 1, "shift x": 2, "shift y": 2, "g54 x": 2, "g54 y": 2,
          "g54 turned": 2}),
        ([To("")], {}),
        # Was es selbst nennt, gehört ihm, auch mit demselben Wert.
        (["G52 X0 Z0", To("xz")], {"g54 x": 2, "g54 z": 2, "g54 turned": 2}),
        # G92 misst von hier aus und nimmt dabei mit, wo der Nullpunkt lag. In G55 gilt das weiter.
        (["G92 X0", To("xy")],
         {"g54 x": 1, "shift y": 2, "g54 y": 2, "g54 turned": 1}),
        (["G92 Z0"], {"g54 z": 1}),
        (["G10 L2 P1 X0 Y0 Z0 R0", "G92 X0 Y0 Z0"], {}),
        (["G92.1", To("z")], {"g54 z": 2}),
        (["G92.2", To("z")], {"g54 z": 2}),
        (["G92.1", To("z"), To("x")], {"g54 z": 2, "g54 x": 3, "g54 turned": 3}),
        (["G10 L2 P1 X0 Z0", To("xz")], {"shift x": 2, "shift z": 2, "g54 turned": 2}),
        (["G10 L2 P0 Z0", To("z")], {"shift z": 2}),
        (["G10 L2 Z0", To("z")], {"shift z": 2}),
        (["G10 L2 P1 R0", To("x")], {"shift x": 2, "g54 x": 2}),
        (["G10 L2 P2 Z0", To("z")], {"shift z": 2, "g54 z": 2}),
        # Erst fahren, dann zurücknehmen: Dann ist es schon geschehen.
        ([To("z"), "G92.1", To("z")], {"shift z": 1, "g54 z": 1}),
        # Welches System gemeint ist, zeigt erst die Rechnung. Dann gilt es als nicht gesetzt.
        (["G10 L2 P#1 Z0", To("z")], {"shift z": 2, "g54 z": 2}),
        # „G10 L20“ rechnet mit der Verschiebung und in X und Y mit der Drehung.
        (["G10 L20 P1 X0 Y0 Z0", "G92.1", To("xyz")],
         {"shift x": 1, "shift y": 1, "shift z": 1, "g54 turned": 1}),
        (["G92.1", "G10 L20 P1 X0 Z0", To("xz")], {"g54 turned": 2}),
        (["G10 L20 P1 Z0", To("z")], {"shift z": 1}),
        (["G10 L2 P1 R0", "G92.1", "G10 L20 P1 X0 Y0", To("xy")], {}),
        # Ein anderes Werkzeug ist kein Nullpunkt.
        (["G10 L1 P1 Z5", To("z")], {"shift z": 2, "g54 z": 2}),
    ],
)  # fmt: skip
def test_what_a_program_uses_without_having_set_it(steps: list[Step], used: dict[str, int]) -> None:
    assert _used(steps)[1] == used


def test_an_own_value_that_differs_is_no_use() -> None:
    """Auch, wenn das Programm ihn berechnet und die Vorschau ihn nur meldet."""
    _, used = _used([To("z", {"shift z": -8.0}), To("z", {"shift z": 0.0})])
    assert used == {"g54 z": 1, "shift z": 2}


def test_a_turned_system_needs_both_axes() -> None:
    """# SAFETY: Gedreht verschiebt ein falsches Y auch X."""
    _, used = _used([To("x")], g54_turned=30.0)
    assert used == dict.fromkeys(("shift x", "shift y", "g54 x", "g54 y", "g54 turned"), 1)
    _, used = _used([To("z")], g54_turned=30.0)
    assert used == {"shift z": 1, "g54 z": 1}
    # „G10 L20 X0“ ändert dann auch Y und rechnet mit beiden.
    everything = dict.fromkeys(("shift x", "shift y", "g54 x", "g54 y", "g54 turned"), 1)
    assert _used(["G10 L20 P1 X0"], g54_turned=30.0)[1] == everything
    both = {"shift x": 1, "shift y": 1, "g54 turned": 1}
    assert _used(["G10 L20 P1 X0 Y0"], g54_turned=30.0)[1] == both
    assert _used(["G10 L20 P1 X0"])[1] == {"shift x": 1, "g54 turned": 1}
    origins = dict.fromkeys(("g54 x", "g54 y", "g54 turned"), 1)
    assert _used(["G92 X0"], g54_turned=30.0)[1] == origins
    assert _used(["G92 Z0"], g54_turned=30.0)[1] == {"g54 z": 1}
    turned_itself = _used(["G10 L2 P1 R30", "G10 L20 P1 X0"])[1]
    assert turned_itself == dict.fromkeys(("shift x", "shift y", "g54 x", "g54 y"), 2)


def test_every_system_counts_for_itself() -> None:
    """# SAFETY: LinuxCNC meldet beim Wechsel die Verschiebung noch einmal. Neu ist sie nicht."""
    use, used = _used(["G55", To("xyz", {"system": 2.0}), "G54", To("xyz", {"system": 1.0})])
    assert used == {
        **dict.fromkeys(("shift x", "shift y", "shift z"), 2),
        **dict.fromkeys(("g55 x", "g55 y", "g55 z", "g55 turned"), 2),
        **dict.fromkeys(("g54 x", "g54 y", "g54 z", "g54 turned"), 4),
    }
    assert use.first == FirstSystem(2, 2, is_chosen=True)


@pytest.mark.parametrize(
    ("steps", "first"),
    [
        ([To("z")], FirstSystem(1, 1, is_chosen=False)),
        ([To(""), "G54", To("x")], FirstSystem(1, 3, is_chosen=True)),
        ([To("z"), "G55", To("x", {"system": 2.0})], FirstSystem(1, 1, is_chosen=False)),
        # Gewählt mit einem berechneten Wort.
        ([To("z", {"system": 2.0})], FirstSystem(2, 1, is_chosen=True)),
        (["G92.1", "G10 L2 P2 X0"], None),
    ],
)
def test_the_first_system_is_that_of_the_first_place(
    steps: list[Step], first: FirstSystem | None
) -> None:
    assert _used(steps)[0].first == first


@pytest.mark.parametrize(
    ("steps", "used"),
    [
        (["G28"], {"g28 x": 1, "g28 y": 1, "g28 z": 1}),
        (["G91 G28 Z0"], {"g28 z": 1}),
        (["G30 X0 Y0"], {"g30 x": 1, "g30 y": 1}),
        (["G28.1", "G28"], {}),
        (["G28.1", "G30 Z0"], {"g30 z": 2}),
        (["G30.1", "G30"], {}),
    ],
)
def test_fixed_places_can_be_moved_as_well(steps: list[Step], used: dict[str, int]) -> None:
    """# SAFETY: Mit „G91 G28 Z0“ heben viele Programme ab. Nach einem ``G28.1`` in einem anderen
    führe Z damit im Eilgang ins Teil."""
    assert _used(steps)[1] == used


@pytest.mark.parametrize(
    ("steps", "used"),
    [
        (["G92.3"], {f"{kind} {axis}": 1 for kind in ("suspended", "shift") for axis in "xyz"}),
        (["G52 X5 Y5 Z5", "G92.2", "G92.3"], {}),
        (["G92.1", "G92.3"], {}),
        # Hier kommt zurück, was beim Start galt.
        (["G92.2", "G92.3"], {f"{k} {axis}": 2 for k in ("suspended", "shift") for axis in "xyz"}),
        (["G52 X5 Y5", "G92.2", "G92.3"], {"suspended z": 3, "shift z": 3}),
    ],
)
def test_a_suspended_shift_can_come_back(steps: list[Step], used: dict[str, int]) -> None:
    assert _used(steps)[1] == used


def test_nothing_more_to_learn_ends_the_search() -> None:
    """Sonst kostet jede von einer Million Bewegungen Zeit."""
    use, used = _used([To("xy"), To("z")])
    assert use.is_settled(1) and not use.is_settled(2)
    assert set(used) == _ALL
    assert not _used([To("xy")])[0].is_settled(1)
    assert _used(["G52 X0 Y0 Z0", "G10 L2 P1 X0 Y0 Z0 R0", To("x")])[0].is_settled(1)


# ---- Werte, die ein Programm selbst liest --------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("G1 X1\nG52 X[#5211+60]", {5211: 2}),
        ("#5211=5\n#1=#5221", {5221: 2}),
        ("#1=#05221\n#2=#5221", {5221: 1}),
        ("(#5221)\n#1=#52210", {}),
        ("#1=#[5200+21]", {5211: 1, 5221: 1}),
        ("#1=##2", {5211: 1, 5221: 1}),
    ],
)
def test_a_parameter_in_the_text_is_a_use(text: str, found: dict[int, int]) -> None:
    """# SAFETY: „G10 L2 P1 X[#5221+60]“ rechnet vom alten Nullpunkt aus weiter, auch von einem, den
    ein gestopptes Programm schon verschoben hat."""
    assert ProgramText(text.encode()).reads_of((5211, 5221)) == found


def test_reads_and_moves_count_together() -> None:
    use, _ = _used([To("z")])
    assert use.with_reads({}) == ((shift_number(2), 1), (origin_number(1, 2), 1))
    numbers = dict(use.with_reads({origin_number(1, 0): 7, shift_number(2): 9}))
    assert numbers == {shift_number(2): 1, origin_number(1, 0): 7, origin_number(1, 2): 1}
    assert dict(use.with_reads({shift_number(2): 0}))[shift_number(2)] == 0
