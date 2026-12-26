"""Welche Nullpunkte der Bediener kennt, und was ein Programm verstellt hat."""

from __future__ import annotations

import pytest

from core.machine.offsets import Offsets
from core.zero_points import (
    NUMBERS,
    SYSTEM,
    FirstSystem,
    Known,
    ZeroPointMemory,
    ZeroPoints,
    fixed_place_number,
    numbers_of,
    origin_number,
    rotation_number,
    shift_number,
    suspended_number,
)

X, Y, Z = range(3)
ORIGIN_X = origin_number(1, X)
INHERITED = FirstSystem(1, 1, is_chosen=False)


def _with(**changes: float) -> ZeroPoints:
    """Nullpunkte, in denen nur das gilt, was der Test nennt."""
    names = {
        "system": SYSTEM,
        "shift_x": shift_number(X),
        "shift_z": shift_number(Z),
        "suspended_x": suspended_number(X),
        "origin_x": ORIGIN_X,
        "origin_z": origin_number(1, Z),
        "g55_x": origin_number(2, X),
        "rotation": rotation_number(1),
        "g55_rotation": rotation_number(2),
        "g28_z": fixed_place_number(28, Z),
    }
    return ZeroPoints({names[name]: value for name, value in changes.items()})


class Operator:
    """Der Bediener und sein Service. Jeder Blick hat einen neuen Stand."""

    def __init__(self) -> None:
        self.memory = ZeroPointMemory()
        self.revision = 1

    def looks(self, now: ZeroPoints) -> Known:
        self.revision += 1
        return self.memory.look(now, self.revision)

    def starts(self, now: ZeroPoints, *uses: int, first: FirstSystem | None = INHERITED) -> None:
        """Prüfe, bestätige alles, was gefragt ist, und starte."""
        known = self.looks(now)
        self.memory.program_begins(self.revision)
        self.memory.confirm(known, now, uses, first)
        self.revision += 1


@pytest.fixture
def operator() -> Operator:
    """Er hat G54 in X auf 10 gesetzt, und dann lief ein Programm los."""
    operator = Operator()
    operator.looks(_with())
    operator.memory.follow(_with(origin_x=10.0))
    operator.starts(_with(origin_x=10.0), ORIGIN_X)
    return operator


def test_the_numbers_are_those_of_linuxcnc() -> None:
    """Laut Handbuch: G28 ab 5161, G30 ab 5181, G54 ab 5221, G59.3 ab 5381, Drehung neun weiter."""
    assert numbers_of(1) == (5221, 5222, 5223, 5230)
    assert numbers_of(9) == (5381, 5382, 5383, 5390)
    assert [shift_number(axis) for axis in (X, Y, Z)] == [5211, 5212, 5213]
    assert (fixed_place_number(28, Z), fixed_place_number(30, X)) == (5163, 5181)
    assert len(set(NUMBERS)) == len(NUMBERS) == 6 + 3 + 1 + 9 * 4 + 3


def test_a_suspended_shift_does_not_count() -> None:
    """Nach ``G92.2`` hebt LinuxCNC die Werte für ``G92.3`` auf, aber es fährt nicht mit ihnen."""
    stored = b"5163\t-4.0\n5210\t%s\n5211\t60.0\n5220\t2.0\n5221\t7.0\n5422\t1.0\n"
    suspended = ZeroPoints.read(stored % b"0.0")
    assert (suspended[shift_number(X)], suspended[suspended_number(X)]) == (0, 60.0)
    counting = ZeroPoints.read(stored % b"1.0")
    assert (counting[shift_number(X)], counting[suspended_number(X)]) == (60.0, 0)
    assert (counting.system, counting[ORIGIN_X], counting[5163]) == (2, 7.0, -4.0)


def test_the_status_knows_better_than_the_file() -> None:
    offsets = Offsets(2, (1.0, 2.0, 3.0), 30.0, (4.0, 5.0, 6.0))
    points = _with(origin_x=9.0).with_offsets(offsets)
    assert [points[number] for number in numbers_of(2)] == [1.0, 2.0, 3.0, 30.0]
    assert [points[shift_number(axis)] for axis in (X, Y, Z)] == [4.0, 5.0, 6.0]
    assert (points.system, points[ORIGIN_X]) == (2, 9.0)


@pytest.mark.parametrize("content", [b"", b"5221\t\xfc\n", b"5220\t2.0\n5221\t1.0\n"])
def test_half_a_note_is_no_note(content: bytes) -> None:
    assert Known.from_text(content) is None


def test_the_note_survives_as_a_whole() -> None:
    known = Known(_with(system=2.0, shift_z=-8.25, suspended_x=3.0, rotation=60.0, g28_z=-4.0), 3)
    assert Known.from_text(known.as_text()) == known


# ---- Der Bediener --------------------------------------------------------------------------------


def test_whatever_changes_without_a_program_is_known(operator: Operator) -> None:
    """Sonst fragte der Startdialog nach jedem neu gesetzten Nullpunkt."""
    now = _with(system=2.0, origin_x=20.0, shift_z=-3.0, rotation=5.0, g28_z=-1.0, suspended_x=2.0)
    operator.looks(_with(origin_x=10.0))
    operator.memory.follow(now)
    # Sofort: Schaltet er gleich danach den Rechner aus, muss es schon auf der Platte sein.
    assert operator.memory.known == Known(now, 2)
    assert operator.looks(now) == Known(now, 2)


def test_the_first_look_ever_trusts_the_zero_points_only(operator: Operator) -> None:
    """# SAFETY: Ob eine Verschiebung Absicht ist, weiß dann niemand. Etwa nach einem Update."""
    memory = ZeroPointMemory()
    memory.recall(None)
    now = _with(system=2.0, shift_x=60.0, rotation=5.0, origin_x=10.0, g28_z=-1.0, suspended_x=1.0)
    memory.follow(now)
    assert memory.known is None
    assert memory.look(now, 1) == Known(_with(origin_x=10.0, g28_z=-1.0))
    assert memory.look(now, 2) == Known(_with(origin_x=10.0, g28_z=-1.0))


# ---- Das Programm --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "left",
    [
        {"system": 2.0},
        {"shift_x": 60.0},
        {"suspended_x": 60.0},
        {"origin_x": 70.0},
        {"rotation": 60.0},
        {"g55_x": 5.0},
        {"g28_z": -40.0},
    ],
    ids=lambda left: next(iter(left)),
)
def test_what_a_program_leaves_behind_stays_unknown(
    operator: Operator, left: dict[str, float]
) -> None:
    """# SAFETY: Ein „Stopp“ lässt alles so stehen, und G52, G92 und G10 überleben auch ``M2``."""
    now, known = _with(**{"origin_x": 10.0, **left}), _with(origin_x=10.0)
    # So oft liest der Service nebenher. Dass sich etwas ändert, macht es noch nicht bekannt.
    operator.memory.follow(now)
    operator.memory.follow(now)
    assert operator.looks(now).points == known
    # Auch beim zweiten Blick nicht, und nicht nach einem Neustart von LinuxCNC.
    operator.memory.follow(now)
    assert operator.looks(now).points == known
    operator.memory.recall(None)
    operator.memory.follow(now)
    assert operator.looks(now).points == known


def test_only_what_the_operator_sets_becomes_known(operator: Operator) -> None:
    left = {"shift_z": -8.0, "g28_z": 60.0}
    operator.looks(_with(origin_x=10.0, **left))
    operator.memory.follow(_with(origin_x=33.0, **left))
    assert operator.looks(_with(origin_x=33.0, **left)).points == _with(origin_x=33.0)


def test_only_what_the_program_uses_is_confirmed(operator: Operator) -> None:
    """# SAFETY: Nach dem Rest hat auch niemand gefragt. Zweimal gestoppt, lief ein drittes Programm
    ohne ein Wort mit der Verschiebung aus dem ersten."""
    now = _with(origin_x=10.0, shift_x=60.0, shift_z=-8.0)
    operator.starts(now, shift_number(X))
    assert operator.looks(now).points == _with(origin_x=10.0, shift_x=60.0)


def test_nobody_mistakes_a_program_that_has_just_begun_for_the_operator(
    operator: Operator,
) -> None:
    """# SAFETY: Ein zweites Gerät prüft noch mit dem Status von vor dem Start."""
    now, memory = _with(origin_x=10.0), operator.memory
    known = operator.looks(now)
    memory.program_begins(operator.revision)
    assert memory.look(now, operator.revision) == known
    memory.confirm(known, now, [ORIGIN_X], INHERITED)
    assert memory.look(now, operator.revision) == known
    memory.follow(_with(origin_x=10.0, shift_z=-9.0))
    assert operator.looks(_with(origin_x=10.0, shift_z=-9.0)) == known


def test_after_a_refused_start_the_operator_goes_on(operator: Operator) -> None:
    now, memory = _with(origin_x=10.0), operator.memory
    operator.looks(now)
    memory.program_begins(operator.revision)
    memory.program_refused()
    memory.look(now, operator.revision)
    memory.follow(_with(origin_x=20.0))
    assert operator.looks(_with(origin_x=20.0)).points == _with(origin_x=20.0)


# ---- Das gewählte Nullpunktsystem ----------------------------------------------------------------


def test_only_an_inherited_system_becomes_the_one_to_expect(operator: Operator) -> None:
    """# SAFETY: Ein Programm wählt selbst G55 und wird gestoppt. Das nächste wählt keines und liefe
    dort, wo es niemand erwartet."""
    in_g55 = _with(system=2.0, origin_x=10.0)
    # Beim zweiten Mal gilt G55 schon beim Start. Auch das hat niemand bestätigt.
    for now in (_with(origin_x=10.0), in_g55):
        operator.starts(now, first=FirstSystem(2, 1, is_chosen=True))
        assert operator.looks(in_g55).points.system == 1
    operator.starts(in_g55, first=None)
    assert operator.looks(in_g55).points.system == 1
    operator.starts(in_g55, first=FirstSystem(2, 1, is_chosen=False))
    assert operator.looks(in_g55).points.system == 2


def test_the_system_chosen_by_hand_counts_until_another_is_confirmed(operator: Operator) -> None:
    """Wer in G55 nullt und dann ein Programm für G54 startet, wird einmal gefragt."""
    now = _with(origin_x=10.0, g55_x=5.0)
    operator.looks(_with(origin_x=10.0))
    operator.memory.follow(now)
    assert operator.looks(now).system_by_hand == 2
    operator.starts(now, first=FirstSystem(2, 1, is_chosen=True))
    operator.starts(now, first=None)
    assert operator.looks(now).system_by_hand == 2
    operator.starts(now, first=FirstSystem(1, 1, is_chosen=True))
    assert operator.looks(now).system_by_hand == 0
    # Danach wechseln sich beide ab, und niemand fragt mehr.
    operator.starts(now, first=FirstSystem(2, 1, is_chosen=True))
    assert operator.looks(now).system_by_hand == 0
    # Zuletzt gewählt schlägt zuletzt gesetzt.
    operator.memory.follow(_with(system=3.0, origin_x=11.0, g55_x=5.0))
    assert operator.looks(_with(system=3.0, origin_x=11.0, g55_x=5.0)).system_by_hand == 3


# ---- Setzen, solange noch etwas verstellt ist ----------------------------------------------------


@pytest.mark.parametrize("left", [{"shift_x": 60.0}, {"rotation": 60.0}], ids=["shift", "rotation"])
def test_a_zero_point_set_with_something_left_behind_is_doubtful(
    operator: Operator, left: dict[str, float]
) -> None:
    """# SAFETY: ``G10 L20`` rechnet damit. Ist es weg, liegt der neue Nullpunkt daneben."""
    operator.looks(_with(origin_x=10.0, **left))
    typed = _with(origin_x=-20.0, origin_z=5.0, g55_x=1.0, **left)
    operator.memory.follow(typed)
    known = _with(origin_x=10.0, origin_z=5.0, **({} if "shift_x" in left else {"g55_x": 1.0}))
    # Z ist nicht verschoben, dort ist alles gut. Auch „Null“ ändert daran nichts.
    operator.memory.choose(ORIGIN_X)
    assert operator.looks(typed).points == known
    # Zurückgenommen, etwa mit G92.1: Dass er danebenliegt, sieht man erst jetzt.
    alone = _with(origin_x=-20.0, origin_z=5.0, g55_x=1.0)
    operator.memory.follow(alone)
    assert operator.looks(alone).points == known
    again = _with(origin_x=40.0, origin_z=5.0, g55_x=1.0)
    operator.memory.follow(again)
    assert operator.looks(again).points[ORIGIN_X] == 40.0


def test_the_rotation_of_another_system_does_not_matter(operator: Operator) -> None:
    operator.looks(_with(origin_x=10.0, g55_rotation=60.0))
    operator.memory.follow(_with(origin_x=20.0, g55_rotation=60.0))
    assert operator.memory.known == Known(_with(origin_x=20.0), 1)


def test_an_own_shift_is_no_reason_to_doubt(operator: Operator) -> None:
    """Wer in MDI selbst mit G52 verschiebt und danach nullt, weiß, was er tut."""
    operator.looks(_with(origin_x=10.0))
    operator.memory.follow(_with(origin_x=10.0, shift_x=60.0))
    now = _with(origin_x=-20.0, shift_x=60.0)
    operator.memory.follow(now)
    assert operator.looks(now).points == now


def test_a_button_counts_even_if_nothing_changes(operator: Operator) -> None:
    """Hat das Programm denselben Wert hinterlassen, war es trotzdem der Bediener."""
    now = _with(system=2.0, origin_x=70.0)
    operator.looks(now)
    operator.memory.choose(SYSTEM, ORIGIN_X)
    assert operator.looks(now) == Known(now, 2)


# ---- Über einen Neustart -------------------------------------------------------------------------


def test_after_a_restart_g54_is_nobodys_choice() -> None:
    """LinuxCNC beginnt immer in G54, auch wenn gestern alles in G55 lag."""
    memory, yesterday = ZeroPointMemory(), Known(_with(system=2.0, g55_x=5.0), 2)
    memory.recall(yesterday)
    # Zuerst gilt noch, was in der Datei steht, und dann, was der Status sagt.
    memory.follow(_with(system=2.0, g55_x=5.0))
    memory.follow(_with(g55_x=5.0))
    assert memory.look(_with(g55_x=5.0), 1) == yesterday


def test_a_restart_of_the_control_keeps_what_the_service_knows(operator: Operator) -> None:
    """Auf der Platte steht vielleicht noch der Stand von vor einer Sekunde. Und der Neustart ist
    selbst keine Handlung des Bedieners."""
    before = operator.looks(_with(origin_x=10.0))
    memory = operator.memory
    memory.recall(Known(_with(origin_x=1.0)))
    memory.follow(_with(origin_x=99.0))
    assert memory.known == before


def test_after_a_restart_the_revision_counts_anew(operator: Operator) -> None:
    """Sonst gälte ein Blick mit derselben Nummer wie der letzte Start als veraltet."""
    now = _with(origin_x=10.0)
    before = operator.looks(now)
    operator.memory.program_begins(7)
    operator.memory.recall(None)
    assert operator.memory.look(now, 7) == before
    operator.memory.follow(_with(origin_x=98.0))
    assert operator.memory.known == Known(_with(origin_x=98.0), 1)
