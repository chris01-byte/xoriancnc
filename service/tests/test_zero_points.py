"""Welche Nullpunkte der Bediener kennt, und was ein Programm verstellt hat."""

from __future__ import annotations

import pytest

from core.machine.offsets import Offsets
from core.typed_line import act_of
from core.zero_points import (
    FIXED_PLACES,
    NUMBERS,
    SHIFTS,
    SYSTEM,
    Act,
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
NONE: frozenset[int] = frozenset()
ORIGIN_X = origin_number(1, X)
G55_X = origin_number(2, X)
INHERITED = FirstSystem(1, 1, is_chosen=False)


_NAMES = {
    "system": SYSTEM,
    "shift_x": shift_number(X),
    "shift_y": shift_number(Y),
    "shift_z": shift_number(Z),
    "suspended_x": suspended_number(X),
    "origin_x": ORIGIN_X,
    "origin_y": origin_number(1, Y),
    "origin_z": origin_number(1, Z),
    "g55_x": G55_X,
    "g55_z": origin_number(2, Z),
    "rotation": rotation_number(1),
    "g55_rotation": rotation_number(2),
    "g28_z": fixed_place_number(28, Z),
}


def _with(**changes: float) -> ZeroPoints:
    """Nullpunkte, in denen nur das gilt, was der Test nennt."""
    return ZeroPoints({_NAMES[name]: value for name, value in changes.items()})


class Operator:
    """Der Bediener und sein Service."""

    def __init__(self) -> None:
        self.memory = ZeroPointMemory()
        self.now = _with()
        self.memory.look(self.now)

    def leaves(self, **changes: float) -> None:
        """Ein Programm lässt das hier stehen. Alles andere bleibt."""
        self.now = _changed(self.now, changes)
        self.memory.follow(self.now)

    def types(self, line: str, wrong_axes: frozenset[int] = NONE, **changes: float) -> Known:
        """Gib eine Zeile ein. ``changes`` hat LinuxCNC danach geändert."""
        return self.sets(act_of(line, self.now), wrong_axes, **changes)

    def zeroes(self, axis: int, **changes: float) -> Known:
        """Drücke „auf 0 setzen“."""
        system = self.now.system
        return self.sets(Act(system, places=frozenset({origin_number(system, axis)})), **changes)

    def sets(self, act: Act, wrong_axes: frozenset[int] = NONE, **changes: float) -> Known:
        self.memory.begins(act, self.now, wrong_axes)
        self.now = _changed(self.now, changes)
        self.memory.done(act)
        return self.knows()

    def knows(self) -> Known:
        return self.memory.look(self.now)

    def zero_of(self, system: int) -> tuple[float, ...]:
        """Dort liegt die Null, soweit er weiß."""
        return self.knows().believed.zero_of(system)

    def starts(
        self, *asked: int, first: FirstSystem | None = INHERITED, keeps_shift: bool = True
    ) -> Known:
        """Prüfe, bestätige alles, was gefragt ist, und starte."""
        known, systems = self.knows(), [first.system] if first is not None else []
        self.memory.program_begins()
        self.memory.confirm(
            known.confirming(self.now, asked, systems, first, keeps_shift=keeps_shift)
        )
        return self.knows()


def _changed(now: ZeroPoints, changes: dict[str, float]) -> ZeroPoints:
    return now.taking(map(_NAMES.__getitem__, changes), _with(**changes))


@pytest.fixture
def operator() -> Operator:
    """Er hat G54 in X auf 10 gesetzt, und dann lief ein Programm los."""
    operator = Operator()
    operator.zeroes(X, origin_x=10.0)
    operator.starts()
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


@pytest.mark.parametrize("content", [b"", b"5221\t\xfc\n", b"5220\t2.0\n20010\t1.0\n"])
def test_half_a_note_is_no_note(content: bytes) -> None:
    assert Known.from_text(content) is None


def test_the_note_survives_as_a_whole() -> None:
    points = _with(system=2.0, shift_z=-8.25, suspended_x=3.0, rotation=60.0, g28_z=-4.0)
    last = origin_number(9, Z)
    known = Known(points, 3, frozenset({1, 3, 9}), {last: -0.2}, {G55_X: 60.0}, frozenset({5243}))
    assert Known.from_text(known.as_text()) == known
    everything = Known(points, 3, frozenset({1}), {last: 1.0}, {last: 2.0}, frozenset({last}))
    assert Known.from_text(everything.as_text()) == everything
    # Fehlt nur die letzte Zeile, ist es keiner mehr.
    assert Known.from_text(known.as_text().rsplit(b"\n", 2)[0]) is None


def test_zero_is_the_sum_of_origin_and_shift() -> None:
    """So rechnet LinuxCNC: Die Drehung dreht auch die Verschiebung."""
    points = _with(origin_x=10.0, origin_z=1.0, shift_x=60.0, shift_z=-8.0, rotation=90.0)
    assert points.zero_of(1) == pytest.approx((10.0, 60.0, -7.0))
    assert points.zero_of(2) == (60.0, 0.0, -8.0)
    known = Known.all_of(points)
    assert known.points == points
    assert known.believed.zero_of(1) == pytest.approx((10.0, 60.0, -7.0))
    assert known.believed.zero_of(2) == (60.0, 0.0, -8.0)


@pytest.mark.parametrize("points", [{"shift_x": 60.0}, {"suspended_x": 60.0}, {}])
def test_the_parameter_file_says_the_same(points: dict[str, float]) -> None:
    """Der Vorschau genügt das, um das Programm von einem anderen Stand aus zu lesen."""
    now = _with(system=2.0, origin_x=-7.5, g55_rotation=30.0, g28_z=-1.0, **points)
    before = b"5161\t9.000000\n5210\t1.000000\n5211\t3.000000\n5221\t1.0\n5422\t8.000000\n"
    content = now.written_into(before)
    assert ZeroPoints.read(content) == now
    assert content.endswith(b"5422\t8.000000\n")
    numbers = [int(line.split()[0]) for line in content.splitlines()]
    assert numbers == sorted(numbers) and max(numbers) < 10_000


# ---- Der Bediener --------------------------------------------------------------------------------


def test_what_the_operator_sets_he_knows(operator: Operator) -> None:
    """Sonst fragte der Startdialog nach jedem neu gesetzten Nullpunkt."""
    operator.types("G55", system=2.0)
    operator.types("G10 L2 P1 X20 Y0 R5", origin_x=20.0, rotation=5.0)
    operator.types("G10 L20 P2 X0", g55_x=7.0)
    operator.types("G28.1", g28_z=-1.0)
    known = operator.types("G52 Z-3", shift_z=-3.0)
    assert known.points == operator.now
    # „G52 Z-3“ hat er in G55 eingegeben. An G54 denkt er dabei nicht.
    assert known.believed == _with(
        system=2.0, origin_x=20.0, rotation=5.0, g55_x=7.0, g55_z=-3.0, g28_z=-1.0
    )
    assert (known.last_system, known.zeroed) == (2, {1, 2})


def test_it_is_known_at_once(operator: Operator) -> None:
    """Schaltet er gleich danach den Rechner aus, muss es schon auf der Platte sein."""
    memory, act = operator.memory, act_of("G10 L2 P1 X20", operator.now)
    memory.begins(act, operator.now, NONE)
    memory.follow(_with(origin_x=20.0))
    before = memory.known
    assert before is not None and before.points[ORIGIN_X] == 10.0
    memory.done(act)
    assert memory.is_behind
    # Die Datei von LinuxCNC kommt manchmal erst nach der Antwort.
    for now in (_with(origin_x=10.0), _with(origin_x=20.0)):
        memory.follow(now)
        assert not memory.is_behind
    known = memory.known
    assert known is not None and known.points[ORIGIN_X] == 20.0


def test_a_number_that_comes_late_spoils_nothing(operator: Operator) -> None:
    """# SAFETY: Ein Programm hat sein „G52 X60“ zurückgenommen. Er tippt „G52 X30“ in G55, und in
    der Datei steht noch 0. Das hieße, seine Verschiebung wäre überall weg, auch die für G54."""
    operator.types("G52 X60", shift_x=60.0)
    operator.starts(first=IN_G55)
    operator.leaves(shift_x=0.0, system=2.0)
    act = act_of("G52 X30", operator.now)
    operator.memory.begins(act, operator.now, NONE)
    operator.memory.done(act)
    operator.leaves()
    operator.leaves(shift_x=30.0)
    assert (operator.zero_of(1)[X], operator.zero_of(2)[X]) == (70.0, 30.0)


def test_what_linuxcnc_refuses_changes_nothing(operator: Operator) -> None:
    """# SAFETY: Vorher hat ein Programm G54 verstellt. Seine Zeile dazu scheitert."""
    operator.leaves(origin_x=70.0)
    operator.memory.begins(act_of("G10 L2 P1 X20", operator.now), operator.now, NONE)
    assert operator.knows().points[ORIGIN_X] == 10.0


def test_two_devices_do_not_vouch_for_each_other(operator: Operator) -> None:
    """# SAFETY: Beide setzen im selben Augenblick etwas. Wird das zweite abgelehnt, gilt es nicht,
    nur weil das erste gelang."""
    operator.leaves(origin_x=70.0)
    first, second = (act_of(line, operator.now) for line in ("G55", "G10 L2 P1 X20"))
    operator.memory.begins(first, operator.now, NONE)
    operator.memory.begins(second, operator.now, NONE)
    operator.memory.done(first)
    assert operator.knows().points[ORIGIN_X] == 10.0


def test_the_first_look_ever_trusts_the_zero_points_only() -> None:
    """# SAFETY: Ob eine Verschiebung Absicht ist, weiß dann niemand. Etwa nach einem Update."""
    memory = ZeroPointMemory()
    memory.recall(None)
    now = _with(system=2.0, shift_x=60.0, rotation=5.0, origin_x=10.0, g28_z=-1.0, suspended_x=1.0)
    memory.follow(now)
    assert memory.known is None
    assert memory.look(now) == Known(_with(origin_x=10.0, g28_z=-1.0))
    assert memory.look(now) == Known(_with(origin_x=10.0, g28_z=-1.0))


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
    known = _with(origin_x=10.0)
    operator.leaves(**left)
    assert operator.knows().points == known
    # Auch nicht, wenn er danach etwas anderes setzt oder LinuxCNC neu startet.
    assert operator.types("G30.1").points == known
    operator.memory.recall(None)
    operator.memory.follow(operator.now)
    assert operator.knows().points == known


def test_only_what_was_asked_is_confirmed(operator: Operator) -> None:
    """# SAFETY: Den Rest hat ihm niemand gezeigt. Zweimal gestoppt, lief ein drittes Programm ohne
    ein Wort mit der Verschiebung aus dem ersten."""
    operator.leaves(shift_x=60.0, shift_z=-8.0, g28_z=-4.0)
    assert operator.starts().believed == _with(origin_x=10.0)
    # Es arbeitet nur in G54. Dort rechnet er ab jetzt mit der Verschiebung.
    operator.starts(*SHIFTS)
    assert operator.zero_of(1) == (70.0, 0.0, -8.0)
    assert operator.zero_of(2) == (0.0, 0.0, 0.0)
    assert operator.starts(*FIXED_PLACES[28]).points[fixed_place_number(28, Z)] == -4.0


@pytest.mark.parametrize("unnamed", [{"origin_y": -53.0}, {"rotation": 30.0}])
def test_what_the_dialog_did_not_name_stays_unknown(
    operator: Operator, unnamed: dict[str, float]
) -> None:
    """# SAFETY: Er bestätigt die Verschiebung. Das Programm fährt nur in Z, deshalb sagt ihm
    niemand, dass auch Y verstellt ist. Das nächste fährt in Y."""
    operator.leaves(shift_x=60.0, **unnamed)
    known = operator.starts(*SHIFTS)
    assert known.points == _with(origin_x=10.0, shift_x=60.0)
    assert known.believed == _with(origin_x=70.0)


def test_a_program_that_takes_the_shift_back_teaches_nothing_about_it(operator: Operator) -> None:
    """# SAFETY: „G52 X60“ gilt, und ein Programm, das mit „G52 X0“ beginnt, bohrt trotzdem beim
    ersten Teil. Bestätigt er das, kennt er danach die Null ohne die Verschiebung."""
    operator.types("G52 X60", shift_x=60.0)
    assert operator.zero_of(1)[X] == 70.0
    operator.starts(*SHIFTS, keeps_shift=False)
    assert operator.zero_of(1)[X] == 10.0
    operator.leaves(shift_x=0.0)
    # Er selbst weiß davon weiter: Der Knopf nimmt sie nicht als fremde zurück.
    assert operator.knows().points[shift_number(X)] == 60.0


def test_a_confirmed_place_no_longer_depends_on_its_shift(operator: Operator) -> None:
    """Mit „G92 X0“ genullt, und das Programm nimmt es zurück: Einmal bestätigt, ist es gut."""
    operator.types("G92 X0", shift_x=60.0)
    operator.starts(*SHIFTS, keeps_shift=False)
    assert operator.zero_of(1)[X] == 10.0
    operator.leaves(shift_x=0.0)
    assert operator.types("G52 X5", shift_x=5.0).believed.zero_of(1)[X] == 15.0


def test_nobody_mistakes_a_program_that_has_just_begun_for_the_operator(
    operator: Operator,
) -> None:
    """# SAFETY: Er setzt G54 und startet. Geht die Antwort auf den Start verloren, läuft das
    Programm vielleicht schon und verstellt es wieder. Auch wenn der Start scheitert: LinuxCNC liest
    voraus und hat dann schon verstellt, was weit hinten steht (B-149)."""
    operator.types("G10 L2 P1 X20", origin_x=20.0)
    operator.memory.program_begins()
    operator.leaves(origin_x=99.0)
    assert operator.knows().points[ORIGIN_X] == 20.0


def test_a_refused_start_does_not_forget_what_is_zeroed(operator: Operator) -> None:
    """X und Y genullt, zu früh gestartet, dann Z: Er meint trotzdem dieses System."""
    operator.leaves(system=2.0)
    operator.zeroes(X, g55_x=1.0)
    operator.zeroes(Y)
    operator.memory.program_begins()
    assert operator.zeroes(Z, g55_z=1.0).points.system == 2


def test_after_a_start_what_he_did_before_is_over(operator: Operator) -> None:
    """# SAFETY: „G10 L2 P1 X20“, Start, und das Programm verstellt G54."""
    operator.types("G10 L2 P1 X20", origin_x=20.0)
    operator.starts()
    operator.leaves(origin_x=99.0)
    assert operator.knows().points[ORIGIN_X] == 20.0


# ---- Das gewählte Nullpunktsystem ----------------------------------------------------------------


def test_only_a_confirmed_system_becomes_the_one_to_expect(operator: Operator) -> None:
    """# SAFETY: Ein Programm wählt selbst G55 und wird gestoppt. Das nächste wählt keines und liefe
    dort, wo es niemand erwartet."""
    # Beim zweiten Mal gilt G55 schon beim Start. Auch das hat niemand bestätigt.
    for _ in range(2):
        assert operator.starts(first=FirstSystem(2, 1, is_chosen=True)).points.system == 1
        operator.leaves(system=2.0)
        assert operator.knows().points.system == 1
    assert operator.starts(SYSTEM, first=FirstSystem(2, 1, is_chosen=False)).points.system == 2


def test_only_axes_zeroed_since_the_last_start_choose_a_system(operator: Operator) -> None:
    """# SAFETY: Er arbeitet in G55, und am Ende stellt „M2“ auf G54. X und Y hat er dort vor dem
    Lauf genullt. Kommt jetzt nur Z dazu, hält er es vielleicht noch für G55."""
    operator.zeroes(X, origin_x=20.0)
    operator.zeroes(Y, origin_y=5.0)
    operator.types("G55", system=2.0)
    operator.starts(first=FirstSystem(2, 1, is_chosen=False))
    operator.leaves(system=1.0)
    assert operator.zeroes(Z, origin_z=1.0).points.system == 2
    operator.zeroes(X, origin_x=21.0)
    assert operator.zeroes(Y, origin_y=6.0).points.system == 1


IN_G54, IN_G55 = (FirstSystem(system, 1, is_chosen=True) for system in (1, 2))


def test_the_system_used_by_hand_counts_until_another_is_confirmed(operator: Operator) -> None:
    """Wer in G55 nullt und dann ein Programm für G54 startet, wird einmal gefragt."""
    known = operator.types("G10 L20 P2 X0", g55_x=5.0)
    assert (known.last_system, known.expects(2), known.expects(1)) == (2, True, False)
    for first in (IN_G55, None):
        assert operator.starts(first=first).last_system == 2
    operator.starts(first=IN_G54)
    # Danach wechseln sich beide ab, und niemand fragt mehr.
    for first in (IN_G55, IN_G54):
        assert operator.knows().expects(first.system)
        operator.starts(first=first)
    # Zuletzt gewählt schlägt zuletzt gesetzt.
    operator.types("G10 L2 P1 X11", origin_x=11.0)
    known = operator.types("G56", system=3.0)
    assert (known.last_system, known.zeroed, known.expects(1)) == (3, {1}, False)


@pytest.mark.parametrize("order", [(IN_G54, IN_G55), (IN_G55, IN_G54)])
def test_two_vices_count_as_prepared_only_until_the_next_start(
    operator: Operator, order: tuple[FirstSystem, FirstSystem]
) -> None:
    """# SAFETY: Er nullt beide und lässt beide Programme laufen. Am nächsten Tag nullt er nur in
    G55 und startet aus Versehen das für G54."""
    operator.types("G10 L20 P1 X0", origin_x=20.0)
    operator.types("G10 L20 P2 X0", g55_x=5.0)
    for first in order:
        assert operator.knows().expects(first.system)
        operator.starts(first=first)
    known = operator.types("G10 L20 P2 X0", g55_x=6.0)
    assert (known.zeroed, known.expects(2), known.expects(1)) == ({2}, True, False)


def test_a_shift_he_types_is_work_in_that_system(operator: Operator) -> None:
    assert operator.types("G55 G52 X60", system=2.0, shift_x=60.0).zeroed == {2}
    # Eine zurückzunehmen ist keine Arbeit an einem Nullpunkt.
    operator.types("G10 L20 P2 X0", g55_x=5.0)
    operator.leaves(system=1.0)
    assert operator.types("G92.1", shift_x=0.0).last_system == 2


# ---- Eine eigene Verschiebung --------------------------------------------------------------------


def test_with_g52_he_counts_from_the_zero_point_he_knows(operator: Operator) -> None:
    """# SAFETY: Ein Programm hat G54 um 45 mm verstellt, und „G52 X60“ zählt von dort aus. Er weiß
    es nicht und rechnet mit seinem alten Nullpunkt."""
    operator.leaves(origin_x=55.0)
    for amount in (60.0, -5.0, 0.0):
        operator.types(f"G52 X{amount}", shift_x=amount)
        assert operator.zero_of(1)[X] == 10.0 + amount


def test_the_same_amount_counts_in_every_system_he_types_it_in(operator: Operator) -> None:
    """# SAFETY: „G52 X60“ in G55 und danach in G54. Die Zahl ändert sich dabei nicht. Nahm ein
    Programm in G54 sie zurück, bohrte es 60 mm daneben, und niemand fragte (B-148)."""
    operator.types("G55 G52 X60", system=2.0, shift_x=60.0)
    assert (operator.zero_of(1)[X], operator.zero_of(2)[X]) == (10.0, 60.0)
    operator.types("G54 G52 X60", system=1.0)
    assert (operator.zero_of(1)[X], operator.zero_of(2)[X]) == (70.0, 60.0)


def test_zeroing_in_one_vice_does_not_take_back_the_shift_in_the_other(operator: Operator) -> None:
    """# SAFETY: Für das zweite Teil an G54 gilt „G52 X60“. Ein Programm in G55 nimmt das zurück,
    und dort nullt er neu. Zurück an G54 bohrte dasselbe Programm wie vorher das erste Teil an
    (B-148)."""
    operator.types("G52 X60", shift_x=60.0)
    operator.starts(first=IN_G55)
    operator.leaves(shift_x=0.0, system=2.0)
    operator.zeroes(X, g55_x=5.0)
    assert (operator.zero_of(1)[X], operator.zero_of(2)[X]) == (70.0, 5.0)
    operator.types("G10 L20 P2 X0", g55_x=6.0)
    assert (operator.zero_of(1)[X], operator.zero_of(2)[X]) == (70.0, 6.0)


def test_only_the_axis_he_names_is_shifted_in_a_system(operator: Operator) -> None:
    """# SAFETY: „G52 X60“ aus G54 gilt noch. In G55 tippt er nur „G52 Y20“ (B-148)."""
    operator.types("G10 L2 P2 R90", g55_rotation=90.0)
    operator.types("G52 X60", shift_x=60.0)
    operator.types("G55 G52 Y20", system=2.0, shift_y=20.0)
    # Gedreht zeigt Y nach -X.
    assert operator.zero_of(2) == pytest.approx((-20.0, 0.0, 0.0))
    assert operator.now.zero_of(2) == pytest.approx((-20.0, 60.0, 0.0))


def test_a_shift_he_has_taken_back_is_gone_in_every_system(operator: Operator) -> None:
    """Er hat bestätigt, dass die Verschiebung auch in G55 gilt. Mit „G92.1“ liegt dort alles
    wieder, wie es war."""
    operator.types("G52 X60", shift_x=60.0)
    operator.types("G55", system=2.0)
    operator.starts(*SHIFTS, first=IN_G55)
    assert [operator.zero_of(system)[X] for system in (1, 2, 3)] == [70.0, 60.0, 0.0]
    # Eine andere Verschiebung in G55 ändert auch die in G54. Daran denkt er nicht.
    operator.types("G52 X30", shift_x=30.0)
    assert [operator.zero_of(system)[X] for system in (1, 2, 3)] == [70.0, 30.0, 0.0]
    operator.types("G92.1", shift_x=0.0)
    assert [operator.zero_of(system)[X] for system in (1, 2, 3)] == [10.0, 0.0, 0.0]


@pytest.mark.parametrize("line", ["G52 X0", "G92.1", "G92.2"])
def test_a_zero_point_set_with_a_shift_is_only_right_with_it(operator: Operator, line: str) -> None:
    """Wer in MDI selbst verschiebt und danach nullt, weiß, was er tut. Nimmt er sie zurück, liegt
    die Null woanders, als er sie gesetzt hat. Das sagt ihm erst der Startdialog."""
    operator.types("G52 X60", shift_x=60.0)
    operator.zeroes(X, origin_x=-20.0)
    assert operator.zero_of(1)[X] == 40.0
    operator.types(line, shift_x=0.0)
    assert operator.zero_of(1)[X] == 40.0
    # Mit der alten stimmt es wieder. Und neu gesetzt stimmt es auch ohne.
    operator.types("G52 X60", shift_x=60.0)
    assert operator.now.zero_of(1)[X] == operator.zero_of(1)[X] == 40.0
    operator.types("G92.1", shift_x=0.0)
    operator.zeroes(X, origin_x=33.0)
    assert operator.zero_of(1)[X] == 33.0
    assert operator.types("G52 X5", shift_x=5.0).believed.zero_of(1)[X] == 38.0


def test_nobody_knows_what_a_program_will_bring_back(operator: Operator) -> None:
    """# SAFETY: „G92.2“ in MDI setzt auch aus, was ein Programm verschoben hatte. Holt das nächste
    es mit „G92.3“ zurück, hat er davon nie gehört."""
    operator.leaves(shift_x=60.0)
    known = operator.types("G92.2", shift_x=0.0, suspended_x=60.0)
    assert (operator.zero_of(1)[X], known.believed[suspended_number(X)]) == (10.0, 0.0)


def test_a_number_he_names_himself_is_known_without_the_shift(operator: Operator) -> None:
    """„G92 X0“, dann „G52 X30“, dann „G10 L2 P1 X150“: Beides hat er selbst genannt."""
    operator.types("G92 X0", shift_x=20.0)
    operator.types("G52 X30", shift_x=30.0)
    assert operator.zero_of(1)[X] == 30.0
    operator.types("G10 L2 P1 X150", origin_x=150.0)
    assert operator.zero_of(1)[X] == 180.0


def test_a_zero_point_set_with_g92_belongs_to_the_system_that_holds(operator: Operator) -> None:
    """# SAFETY: Er denkt an das Teil in G55. In G54 liegt damit alles 60 mm daneben."""
    operator.types("G55 G52 X5", system=2.0, shift_x=5.0)
    known = operator.types("G92 X0", shift_x=60.0)
    assert (operator.zero_of(2)[X], operator.zero_of(1)[X]) == (60.0, 10.0)
    assert (known.last_system, known.zeroed) == (2, {2})
    # Einen Betrag nennt er nicht. Setzt er den Nullpunkt selbst, zählt nur der.
    operator.types("G10 L2 P2 X100", g55_x=100.0)
    assert operator.zero_of(2)[X] == 100.0


def test_a_rotated_system_turns_the_shift_as_well(operator: Operator) -> None:
    operator.types("G10 L2 P1 R90", rotation=90.0)
    operator.types("G52 X60", shift_x=60.0)
    assert operator.zero_of(1) == pytest.approx((10.0, 60.0, 0.0))
    operator.types("G52 X0", shift_x=0.0)
    assert operator.zero_of(1) == pytest.approx((10.0, 0.0, 0.0))


@pytest.mark.parametrize("line", ["G52 X60", "G92 X0"])
def test_turning_a_system_moves_a_shifted_zero(operator: Operator, line: str) -> None:
    """# SAFETY: LinuxCNC dreht um den Nullpunkt selbst. Eine Null, die um 60 mm verschoben ist,
    wandert bei 15° um 15 mm, und niemand sagte es ihm (B-149)."""
    both = {ORIGIN_X, origin_number(1, Y)}
    operator.types(line, shift_x=60.0)
    assert operator.types("G10 L2 P1 R0").unclear == NONE  # Es war schon nicht gedreht.
    assert operator.types("G10 L2 P2 R15", g55_rotation=15.0).unclear == NONE
    assert operator.types("G10 L2 P1 R15", rotation=15.0).unclear == both
    # Dass ein Programm sie zurücknimmt, ändert daran nichts. Nennt er dabei auch die Zahlen, weiß
    # er, wo gedreht wird.
    assert operator.types("G10 L2 P1 X0 Y0 R30", rotation=30.0).unclear == NONE


# ---- Setzen, solange noch etwas verstellt ist ----------------------------------------------------


@pytest.mark.parametrize("left", [{"shift_x": 60.0}, {"rotation": 60.0}], ids=["shift", "rotation"])
def test_a_zero_point_set_with_something_left_behind_is_unclear(
    operator: Operator, left: dict[str, float]
) -> None:
    """# SAFETY: ``G10 L20`` rechnet damit. Ist es weg, liegt der neue Nullpunkt daneben."""
    operator.leaves(**left)
    known = operator.types("G10 L20 P1 X0", origin_x=-20.0)
    assert (known.points[ORIGIN_X], known.unclear) == (10.0, {ORIGIN_X})
    # Z ist nicht verschoben und nie gedreht. Auch Zahlen, die er selbst nennt, sind klar.
    assert operator.types("G10 L20 P1 Z0", origin_z=5.0).points[origin_number(1, Z)] == 5.0
    assert operator.types("G10 L2 P1 X20 Y0", origin_x=20.0).unclear == NONE


def test_the_same_number_as_before_does_not_make_it_right(operator: Operator) -> None:
    """# SAFETY: Ein Programm hat „G52 X60“ stehen lassen, und das Werkzeug steht schon auf der
    angezeigten Null. „G10 L20 P1 X0“ ändert dann keine Zahl. Das nächste Programm beginnt mit
    „G52 X0“ und bohrte 60 mm daneben, ohne eine Frage."""
    operator.leaves(shift_x=60.0)
    known = operator.types("G10 L20 P1 X0")
    assert known.unclear == {ORIGIN_X}
    # Für den Vergleich liegt so ein Nullpunkt sicher woanders.
    assert abs(operator.zero_of(1)[X] - 10.0) > 1000.0
    # Erst wenn er ihn bestätigt, ist es gut, nicht nach irgendeinem Start.
    assert operator.starts(first=IN_G55).unclear == {ORIGIN_X}
    assert operator.starts(*numbers_of(1)).unclear == NONE


def test_a_height_set_with_a_shift_left_behind_is_unclear(operator: Operator) -> None:
    """# SAFETY: Nach einem Stopp liegt alles 8 mm tiefer, und er nullt Z in MDI. Nimmt das nächste
    Programm die Verschiebung zurück, stimmt die Höhe nicht mehr."""
    operator.leaves(shift_z=-8.0)
    known = operator.types("G10 L20 P1 X0 Z0", origin_x=20.0, origin_z=5.0)
    assert (known.points, known.unclear) == (_with(origin_x=20.0), {origin_number(1, Z)})


def test_in_a_rotated_system_only_the_axis_he_names_is_set(operator: Operator) -> None:
    """# SAFETY: Er hat G54 selbst gedreht, dann verstellt ein Programm es in beiden Achsen.
    „G10 L20 P1 X0“ ändert in LinuxCNC beide Zahlen, richtig ist danach nur die gedrehte X-Achse."""
    operator.types("G10 L2 P1 R90", rotation=90.0)
    operator.starts()
    operator.leaves(origin_x=17.0, origin_y=4.0)
    # Gedreht zeigt X nach Y: Die Null liegt danach bei Y 50, in X der Maschine wie zuvor.
    operator.types("G10 L20 P1 X0", origin_x=17.0, origin_y=50.0)
    assert operator.zero_of(1) == pytest.approx((10.0, 50.0, 0.0))
    # Ein Rest in Y verschiebt nur die andere gedrehte Achse.
    operator.leaves(shift_y=60.0)
    operator.types("G10 L20 P1 X0", origin_y=51.0)
    assert (operator.knows().unclear, operator.zero_of(1)[Y]) == (NONE, pytest.approx(51.0))


def test_in_a_rotated_system_one_number_moves_both_axes(operator: Operator) -> None:
    """# SAFETY: Er hat X und Y mit dem Werkzeug gesetzt. „G10 L2 P1 X161“ verschiebt dann auch die
    gedrehte Y-Achse, und niemand sagte es ihm (B-149)."""
    both = {ORIGIN_X, origin_number(1, Y)}
    assert operator.types("G10 L2 P1 X161", origin_x=161.0).unclear == NONE
    operator.types("G10 L2 P1 R30", rotation=30.0)
    assert operator.types("G10 L2 P2 X5", g55_x=5.0).unclear == NONE
    assert operator.types("G10 L2 P1 Z5", origin_z=5.0).unclear == NONE
    assert operator.types("G10 L2 P1 Y161", origin_y=161.0).unclear == both
    assert operator.types("G10 L2 P1 X1 Y2", origin_x=1.0, origin_y=2.0).unclear == NONE


def test_what_is_unclear_in_one_axis_is_so_in_both_once_turned(operator: Operator) -> None:
    """Danach X neu zu setzen genügt nicht: An der unklaren Zahl hing auch die andere Achse."""
    operator.leaves(shift_x=60.0)
    operator.types("G10 L20 P1 X0")
    operator.types("G92.1", shift_x=0.0)
    both = {ORIGIN_X, origin_number(1, Y)}
    assert operator.types("G10 L2 P1 R30", rotation=30.0).unclear == both


def test_the_rotation_of_another_system_does_not_matter(operator: Operator) -> None:
    operator.leaves(g55_rotation=60.0)
    operator.types("G10 L20 P1 X0", origin_x=20.0)
    assert operator.memory.known == Known(_with(origin_x=20.0), 1, frozenset({1}))


def test_a_height_set_with_the_length_of_another_tool_is_unclear(operator: Operator) -> None:
    """# SAFETY: Es gilt noch die Länge von T3, und T1 steckt. In MDI genullt, ist Z um den
    Unterschied falsch, sobald das Programm „G43 H1“ sagt."""
    height = origin_number(1, Z)
    line = "G10 L20 P1 X0 Z0"
    known = operator.types(line, frozenset({Z}), origin_x=20.0, origin_z=-9.0)
    assert (known.points, known.unclear) == (_with(origin_x=20.0), {height})
    # Nennt er die Höhe selbst, hängt sie an keinem Werkzeug.
    assert operator.types("G10 L2 P1 Z-9", frozenset({Z})).points[height] == -9.0
    # In einem gedrehten System hängt X auch an einem Versatz in Y.
    operator.types("G10 L2 P1 R30", rotation=30.0)
    assert operator.types("G10 L20 P1 X0", frozenset({Y})).unclear == {ORIGIN_X}


@pytest.mark.parametrize(
    ("line", "changes", "unclear"),
    [
        ("G10 L2 P1 X[#5221+60]", {"origin_x": 115.0}, {ORIGIN_X}),
        ("G10 L20 P2 X[#5221]", {"g55_x": 3.0}, {G55_X}),
        ("G52 X[#5221+60]", {"shift_x": 115.0}, {ORIGIN_X}),
        ("G10 L2 P1 R[#5221]", {"rotation": 55.0}, {ORIGIN_X, origin_number(1, Y)}),
    ],
)
def test_what_a_line_calculates_from_something_unknown_is_unclear(
    operator: Operator, line: str, changes: dict[str, float], unclear: set[int]
) -> None:
    """# SAFETY: Er rechnet mit dem, was er kennt, und LinuxCNC mit dem, was gilt."""
    operator.leaves(origin_x=55.0)
    known = operator.types(line, **changes)
    assert (known.points, known.unclear) == (_with(origin_x=10.0), unclear)


def test_in_a_rotated_system_a_number_moves_both_axes(operator: Operator) -> None:
    """Ist die Zahl für X unklar, ist es auch die gedrehte Y-Achse. X neu zu setzen genügt dann
    nicht."""
    operator.types("G10 L2 P1 R30", rotation=30.0)
    operator.starts()
    operator.leaves(origin_x=55.0)
    both = {ORIGIN_X, origin_number(1, Y)}
    assert operator.types("G10 L2 P1 X[#5221+60]", origin_x=115.0).unclear == both
    assert operator.types("G10 L20 P1 X0", origin_x=90.0).unclear == {origin_number(1, Y)}


def test_who_knows_everything_may_calculate(operator: Operator) -> None:
    """0,2 mm tiefer mit „G10 L2 P1 Z[#5223-0.2]“ ist keine Frage. Dass nach dem letzten Programm
    wieder G54 gilt, ändert an der Rechnung nichts."""
    operator.types("G55", system=2.0)
    operator.leaves(system=1.0)
    known = operator.types("G10 L2 P1 Z[#5223-0.2]", origin_z=-0.2)
    assert (known.points[origin_number(1, Z)], known.unclear) == (-0.2, NONE)


def test_who_calculates_with_something_unclear_does_not_know_the_result(operator: Operator) -> None:
    """# SAFETY: Auch wenn sich dessen Zahl beim Setzen nicht geändert hat."""
    operator.leaves(shift_x=60.0)
    operator.types("G10 L20 P1 X0")
    operator.types("G92.1", shift_x=0.0)
    assert operator.types("G10 L2 P2 X[#5221]", g55_x=10.0).unclear == {ORIGIN_X, G55_X}


def test_a_button_counts_even_if_nothing_changes(operator: Operator) -> None:
    """Hat das Programm denselben Wert hinterlassen, war es trotzdem der Bediener."""
    operator.leaves(system=2.0, g55_x=70.0)
    operator.types("G55")
    assert operator.zeroes(X) == Known(operator.now, 2, frozenset({2}))


def test_where_no_shift_holds_the_zero_point_is_right_here(operator: Operator) -> None:
    """Er weiß noch von „G52 X60“, ein Programm hat es zurückgenommen. Setzt er X jetzt neu, ist es
    damit erledigt."""
    operator.types("G52 X60", shift_x=60.0)
    operator.starts()
    operator.leaves(shift_x=0.0)
    known = operator.types("G10 L20 P1 X0", origin_x=40.0)
    assert known == Known(_with(origin_x=40.0), 1, frozenset({1}))


# ---- Über einen Neustart -------------------------------------------------------------------------


def test_what_is_different_after_a_restart_is_nobodys_choice() -> None:
    """Gestern lag alles in G55. Heute gilt G54, und das hat der Bediener nicht gewählt."""
    memory, yesterday = ZeroPointMemory(), Known(_with(system=2.0, g55_x=5.0), 2)
    memory.recall(yesterday)
    # Zuerst gilt noch, was in der Datei steht, und dann, was der Status sagt.
    memory.follow(_with(system=2.0, g55_x=5.0))
    memory.follow(_with(g55_x=5.0))
    assert memory.look(_with(g55_x=5.0)) == yesterday


def test_a_restart_of_the_control_keeps_what_the_service_knows(operator: Operator) -> None:
    """Auf der Platte steht vielleicht noch der Stand von vor einer Sekunde. Und der Neustart ist
    selbst keine Handlung des Bedieners."""
    before = operator.types("G10 L2 P1 X20", origin_x=20.0)
    operator.memory.recall(Known(_with(origin_x=1.0)))
    operator.leaves(origin_x=99.0)
    assert operator.memory.known == operator.knows() == before


def test_after_a_restart_all_three_axes_count_anew(operator: Operator) -> None:
    """X und Y hat er gestern genullt. Heute nur Z: Vielleicht glaubt er noch an ein anderes."""
    operator.leaves(system=2.0)
    operator.zeroes(X, g55_x=1.0)
    operator.zeroes(Y)
    operator.memory.recall(None)
    assert operator.zeroes(Z, g55_z=1.0).points.system == 1
