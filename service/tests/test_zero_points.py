"""Welche Nullpunkte der Bediener kennt, und was ein Programm verstellt hat."""

from __future__ import annotations

import pytest

from core.machine.offsets import Offsets
from core.zero_points import (
    FIXED_PLACES,
    NUMBERS,
    SHIFTS,
    SYSTEM,
    FirstSystem,
    Known,
    ZeroPointMemory,
    ZeroPoints,
    fixed_place_number,
    here_number,
    numbers_of,
    origin_number,
    rotation_number,
    shift_number,
    suspended_number,
)

X, Y, Z = range(3)
NONE: frozenset[int] = frozenset()
ORIGIN_X = origin_number(1, X)
INHERITED = FirstSystem(1, 1, is_chosen=False)


def _with(**changes: float) -> ZeroPoints:
    """Nullpunkte, in denen nur das gilt, was der Test nennt."""
    names = {
        "system": SYSTEM,
        "shift_x": shift_number(X),
        "shift_y": shift_number(Y),
        "shift_z": shift_number(Z),
        "suspended_x": suspended_number(X),
        "origin_x": ORIGIN_X,
        "origin_y": origin_number(1, Y),
        "origin_z": origin_number(1, Z),
        "g55_x": origin_number(2, X),
        "g55_z": origin_number(2, Z),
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
        return self.memory.look(now, self.revision, wrong_axes=NONE, is_computed=False)

    def starts(self, now: ZeroPoints, *asked: int, first: FirstSystem | None = INHERITED) -> None:
        """Prüfe, bestätige alles, was gefragt ist, und starte."""
        known = self.looks(now)
        self.memory.program_begins(self.revision)
        systems = [first.system] if first is not None else []
        self.memory.confirm(known.confirming(now, asked, systems, first))
        self.revision += 1


@pytest.fixture
def operator() -> Operator:
    """Er hat G54 in X auf 10 gesetzt, und dann lief ein Programm los."""
    operator = Operator()
    operator.looks(_with())
    operator.memory.follow(_with(origin_x=10.0))
    operator.starts(_with(origin_x=10.0))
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
    known = Known(points, 3, frozenset({1, 3, 9}), {origin_number(9, Z): -0.2})
    assert Known.from_text(known.as_text()) == known
    # Fehlt nur die letzte Zeile, ist es keiner mehr.
    assert Known.from_text(known.as_text().rsplit(b"\n", 2)[0]) is None


def test_zero_is_the_sum_of_origin_and_shift() -> None:
    """So rechnet LinuxCNC: Die Drehung dreht auch die Verschiebung."""
    points = _with(origin_x=10.0, origin_z=1.0, shift_x=60.0, shift_z=-8.0, rotation=90.0)
    assert points.zero_of(1) == pytest.approx((10.0, 60.0, -7.0))
    assert points.zero_of(2) == (60.0, 0.0, -8.0)
    known = Known.all_of(points)
    assert known.points[ORIGIN_X] == pytest.approx(10.0)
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


def test_whatever_changes_without_a_program_is_known(operator: Operator) -> None:
    """Sonst fragte der Startdialog nach jedem neu gesetzten Nullpunkt."""
    now = _with(system=2.0, origin_x=20.0, shift_z=-3.0, rotation=5.0, g28_z=-1.0, suspended_x=2.0)
    operator.looks(_with(origin_x=10.0))
    operator.memory.follow(now)
    # Sofort: Schaltet er gleich danach den Rechner aus, muss es schon auf der Platte sein.
    # „G52 Z-3“ hat er in G55 eingegeben. An G54 denkt er dabei nicht.
    known = _with(
        **{"system": 2.0, "origin_x": 20.0, "shift_z": -3.0, "rotation": 5.0, "g28_z": -1.0},
        **{"suspended_x": 2.0, "g55_z": -3.0},
    )
    by_shift = {origin_number(2, Z): -3.0}
    assert operator.memory.known == Known(known, 2, frozenset({1, 2}), by_shift)
    assert operator.looks(now) == operator.memory.known


def test_the_first_look_ever_trusts_the_zero_points_only(operator: Operator) -> None:
    """# SAFETY: Ob eine Verschiebung Absicht ist, weiß dann niemand. Etwa nach einem Update."""
    memory = ZeroPointMemory()
    memory.recall(None)
    now = _with(system=2.0, shift_x=60.0, rotation=5.0, origin_x=10.0, g28_z=-1.0, suspended_x=1.0)
    memory.follow(now)
    assert memory.known is None
    assert memory.look(now, 1, wrong_axes=NONE) == Known(_with(origin_x=10.0, g28_z=-1.0))
    assert memory.look(now, 2, wrong_axes=NONE) == Known(_with(origin_x=10.0, g28_z=-1.0))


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


def test_only_what_was_asked_is_confirmed(operator: Operator) -> None:
    """# SAFETY: Den Rest hat ihm niemand gezeigt. Zweimal gestoppt, lief ein drittes Programm ohne
    ein Wort mit der Verschiebung aus dem ersten."""
    now = _with(origin_x=10.0, shift_x=60.0, shift_z=-8.0, g28_z=-4.0)
    operator.starts(now)
    assert operator.looks(now).points == _with(origin_x=10.0)
    # Es arbeitet nur in G54. Dort liegt die Null jetzt, wo beides zusammen sie hinlegt.
    operator.starts(now, *SHIFTS)
    known = _with(origin_x=70.0, origin_z=-8.0, shift_x=60.0, shift_z=-8.0)
    assert operator.looks(now).points == known
    operator.starts(now, *FIXED_PLACES[28])
    assert operator.looks(now).points[fixed_place_number(28, Z)] == -4.0


@pytest.mark.parametrize(
    ("unnamed", "believed"),
    [
        ({"origin_y": -53.0}, {"origin_x": 70.0, "origin_z": -8.0}),
        # Mit einer Drehung liegt auch die verschobene Null woanders.
        ({"rotation": 30.0}, {"origin_x": 10.0, "origin_z": -8.0}),
    ],
)
def test_what_the_dialog_did_not_name_stays_unknown(
    operator: Operator, unnamed: dict[str, float], believed: dict[str, float]
) -> None:
    """# SAFETY: Er bestätigt die Verschiebung. Das Programm fährt nur in Z, deshalb sagt ihm
    niemand, dass auch Y verstellt ist. Das nächste fährt in Y."""
    now = _with(origin_x=10.0, shift_x=60.0, shift_z=-8.0, **unnamed)
    operator.starts(now, *SHIFTS)
    assert operator.looks(now).believed == _with(**believed)


def test_a_confirmed_zero_point_is_the_one_the_program_goes_to(operator: Operator) -> None:
    """# SAFETY: In MDI genullt, solange „G52 X60“ aus einem gestoppten Programm noch galt. Das
    Bohrprogramm fragt, wird bestätigt und bohrt richtig. Beginnt das nächste mit „G52 X0“, liegt
    der Nullpunkt allein 60 mm daneben."""
    now = _with(origin_x=-20.0, shift_x=60.0)
    operator.starts(now, *SHIFTS, *numbers_of(1))
    assert operator.looks(now).believed == _with(origin_x=40.0)
    # Nimmt das bestätigte die Verschiebung selbst zurück, zählt der Nullpunkt ohne sie.
    operator.starts(now, *numbers_of(1))
    assert operator.looks(now).believed == _with(origin_x=-20.0)


def test_nobody_mistakes_a_program_that_has_just_begun_for_the_operator(
    operator: Operator,
) -> None:
    """# SAFETY: Ein zweites Gerät prüft noch mit dem Status von vor dem Start."""
    now, memory = _with(origin_x=10.0), operator.memory
    known = operator.looks(now)
    memory.program_begins(operator.revision)
    assert memory.look(now, operator.revision, wrong_axes=NONE) == known
    memory.confirm(known)
    assert memory.look(now, operator.revision, wrong_axes=NONE) == known
    memory.follow(_with(origin_x=10.0, shift_z=-9.0))
    assert operator.looks(_with(origin_x=10.0, shift_z=-9.0)) == known


def test_after_a_refused_start_the_operator_goes_on(operator: Operator) -> None:
    now, memory = _with(origin_x=10.0), operator.memory
    operator.looks(now)
    memory.program_begins(operator.revision)
    memory.program_refused()
    memory.look(now, operator.revision, wrong_axes=NONE)
    memory.follow(_with(origin_x=20.0))
    assert operator.looks(_with(origin_x=20.0)).points == _with(origin_x=20.0)


# ---- Das gewählte Nullpunktsystem ----------------------------------------------------------------


def test_only_a_confirmed_system_becomes_the_one_to_expect(operator: Operator) -> None:
    """# SAFETY: Ein Programm wählt selbst G55 und wird gestoppt. Das nächste wählt keines und liefe
    dort, wo es niemand erwartet."""
    in_g55 = _with(system=2.0, origin_x=10.0)
    # Beim zweiten Mal gilt G55 schon beim Start. Auch das hat niemand bestätigt.
    for now in (_with(origin_x=10.0), in_g55):
        operator.starts(now, first=FirstSystem(2, 1, is_chosen=True))
        assert operator.looks(in_g55).points.system == 1
    operator.starts(in_g55, SYSTEM, first=FirstSystem(2, 1, is_chosen=False))
    assert operator.looks(in_g55).points.system == 2


def test_only_axes_zeroed_since_the_last_start_choose_a_system(operator: Operator) -> None:
    """# SAFETY: Er arbeitet in G55, und am Ende stellt „M2“ auf G54. X und Y hat er dort vor dem
    Lauf genullt. Kommt jetzt nur Z dazu, hält er es vielleicht noch für G55."""
    zeroed = {"origin_x": 20.0, "origin_y": 5.0}
    operator.looks(_with(origin_x=10.0))
    for system in (1.0, 2.0):
        operator.memory.follow(_with(system=system, **zeroed))
    operator.starts(_with(system=2.0, **zeroed), first=FirstSystem(2, 1, is_chosen=False))
    operator.looks(_with(**zeroed))
    now = _with(**zeroed, origin_z=1.0)
    operator.memory.follow(now)
    assert operator.looks(now).points.system == 2


IN_G54, IN_G55 = (FirstSystem(system, 1, is_chosen=True) for system in (1, 2))


def test_the_system_used_by_hand_counts_until_another_is_confirmed(operator: Operator) -> None:
    """Wer in G55 nullt und dann ein Programm für G54 startet, wird einmal gefragt."""
    now = _with(origin_x=10.0, g55_x=5.0)
    operator.looks(_with(origin_x=10.0))
    operator.memory.follow(now)
    known = operator.looks(now)
    assert (known.last_system, known.expects(2), known.expects(1)) == (2, True, False)
    for first in (IN_G55, None):
        operator.starts(now, first=first)
        assert operator.looks(now).last_system == 2
    operator.starts(now, first=IN_G54)
    # Danach wechseln sich beide ab, und niemand fragt mehr.
    for first in (IN_G55, IN_G54):
        assert operator.looks(now).expects(first.system)
        operator.starts(now, first=first)
    # Zuletzt gewählt schlägt zuletzt gesetzt.
    operator.looks(now)
    chosen = _with(system=3.0, origin_x=11.0, g55_x=5.0)
    operator.memory.follow(chosen)
    known = operator.looks(chosen)
    assert (known.last_system, known.zeroed, known.expects(1)) == (3, {1}, False)


@pytest.mark.parametrize("order", [(IN_G54, IN_G55), (IN_G55, IN_G54)])
def test_two_vices_count_as_prepared_only_until_the_next_start(
    operator: Operator, order: tuple[FirstSystem, FirstSystem]
) -> None:
    """# SAFETY: Er nullt beide und lässt beide Programme laufen. Am nächsten Tag nullt er nur in
    G55 und startet aus Versehen das für G54."""
    both = _with(origin_x=20.0, g55_x=5.0)
    operator.looks(_with(origin_x=10.0))
    operator.memory.follow(both)
    for first in order:
        assert operator.looks(both).expects(first.system)
        operator.starts(both, first=first)
    operator.looks(both)
    next_day = _with(origin_x=20.0, g55_x=6.0)
    operator.memory.follow(next_day)
    known = operator.looks(next_day)
    assert (known.zeroed, known.expects(2), known.expects(1)) == ({2}, True, False)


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


def test_in_a_rotated_system_x_depends_on_a_shift_in_y(operator: Operator) -> None:
    """# SAFETY: Er hat G54 selbst gedreht. Lässt ein Programm danach etwas in Y verschoben stehen,
    dreht LinuxCNC auch das, und beim Nullen rechnet es in X damit."""
    turned = _with(origin_x=10.0, rotation=30.0)
    operator.looks(_with(origin_x=10.0))
    operator.memory.follow(turned)
    operator.starts(turned)
    operator.looks(_with(origin_x=10.0, rotation=30.0, shift_y=60.0))
    typed = _with(origin_x=40.0, rotation=30.0, shift_y=60.0)
    operator.memory.follow(typed)
    assert operator.looks(typed).points == turned


def test_the_rotation_of_another_system_does_not_matter(operator: Operator) -> None:
    operator.looks(_with(origin_x=10.0, g55_rotation=60.0))
    operator.memory.follow(_with(origin_x=20.0, g55_rotation=60.0))
    assert operator.memory.known == Known(_with(origin_x=20.0), 1, frozenset({1}))


def test_an_own_shift_is_no_reason_to_doubt(operator: Operator) -> None:
    """Wer in MDI selbst mit G52 verschiebt und danach nullt, weiß, was er tut."""
    operator.looks(_with(origin_x=10.0))
    operator.memory.follow(_with(origin_x=10.0, shift_x=60.0))
    now = _with(origin_x=-20.0, shift_x=60.0)
    operator.memory.follow(now)
    assert operator.looks(now).points == _with(origin_x=40.0, shift_x=60.0)
    # Er nimmt sie zurück. Dass der Nullpunkt mit ihr gesetzt war, sagt ihm erst der Startdialog.
    alone = _with(origin_x=-20.0)
    operator.memory.follow(alone)
    assert operator.looks(alone).points == _with(origin_x=40.0)


@pytest.mark.parametrize("comes", ["early", "late"])
def test_a_zero_point_set_with_g92_belongs_to_the_system_that_holds(
    operator: Operator, comes: str
) -> None:
    """# SAFETY: Er denkt an das Teil in G55. In G54 liegt damit alles 60 mm daneben. Ob der Service
    zuerst die Zeile kennt oder die neue Zahl, ist Zufall."""
    before = _with(system=2.0, origin_x=10.0, g55_x=5.0)
    operator.looks(before)
    now = _with(system=2.0, origin_x=10.0, g55_x=5.0, shift_x=60.0)
    for step in ("early", "change", "late"):
        if step == "change":
            operator.memory.follow(now)
        elif step == comes:
            operator.memory.choose(shift_number(X), here_number(X))
            operator.memory.follow(before if step == "early" else now)
    known = operator.looks(now)
    assert (known.believed.zero_of(2)[X], known.believed.zero_of(1)[X]) == (65.0, 10.0)
    assert (known.last_system, known.zeroed) == (2, {2})


def test_with_g52_he_counts_from_the_zero_point_he_knows(operator: Operator) -> None:
    """# SAFETY: Ein Programm hat G54 um 45 mm verstellt, und „G52 X60“ zählt von dort aus. Er weiß
    es nicht und rechnet mit seinem alten Nullpunkt."""
    moved = {"origin_x": 55.0}
    operator.looks(_with(**moved))
    for amount in (60.0, -5.0, 0.0):
        operator.memory.follow(_with(**moved, shift_x=amount))
        known = operator.looks(_with(**moved, shift_x=amount))
        assert known.believed.zero_of(1)[X] == 10.0 + amount


def test_a_shift_he_has_taken_back_is_gone_in_every_system(operator: Operator) -> None:
    """Er hat bestätigt, dass die Verschiebung auch in G55 gilt. Mit „G92.1“ liegt dort alles
    wieder, wie es war."""
    left = {"origin_x": 10.0, "shift_x": 60.0}
    for system in (1.0, 2.0):
        now = _with(system=system, **left)
        operator.starts(now, SYSTEM, *SHIFTS, first=FirstSystem(int(system), 1, is_chosen=False))
    known = operator.looks(_with(system=2.0, **left))
    assert [known.believed.zero_of(system)[X] for system in (1, 2, 3)] == [70.0, 60.0, 0.0]
    # Eine andere Verschiebung in G55 ändert auch die in G54. Daran denkt er nicht.
    operator.memory.follow(_with(system=2.0, origin_x=10.0, shift_x=70.0))
    known = operator.looks(_with(system=2.0, origin_x=10.0, shift_x=70.0))
    assert [known.believed.zero_of(system)[X] for system in (1, 2, 3)] == [70.0, 70.0, 0.0]
    operator.memory.follow(_with(system=2.0, origin_x=10.0))
    assert operator.looks(_with(system=2.0, origin_x=10.0)).points == _with(
        system=2.0, origin_x=10.0
    )


def test_taking_back_a_shift_is_not_zeroing(operator: Operator) -> None:
    """# SAFETY: Zuletzt genullt hat er G55. „G92.1“ in G54 ändert daran nichts, und ein Programm
    für G54 bleibt eine Frage."""
    now = {"origin_x": 10.0}
    operator.looks(_with(**now))
    for change in ({"shift_x": 60.0}, {"shift_x": 60.0, "g55_x": 5.0}, {"g55_x": 5.0}):
        operator.memory.follow(_with(**now, **change))
    assert operator.looks(_with(**now, g55_x=5.0)).last_system == 2


def test_a_rotated_system_turns_the_shift_as_well(operator: Operator) -> None:
    turned = {"origin_x": 10.0, "rotation": 90.0}
    operator.looks(_with(origin_x=10.0))
    operator.memory.follow(_with(**turned))
    operator.memory.follow(_with(**turned, shift_x=60.0))
    known = operator.looks(_with(**turned, shift_x=60.0))
    assert known.believed.zero_of(1) == pytest.approx((10.0, 60.0, 0.0))
    operator.memory.follow(_with(**turned))
    assert operator.looks(_with(**turned)).believed.zero_of(1) == pytest.approx((10.0, 0.0, 0.0))


def test_what_a_line_calculates_is_not_known(operator: Operator) -> None:
    """# SAFETY: „G10 L2 P1 X[#5221+60]“ rechnet mit dem, was wirklich gilt. Danach zählt wieder,
    was er selbst nennt."""
    now, typed = _with(origin_x=55.0), _with(origin_x=115.0)
    operator.revision += 1
    operator.memory.look(now, operator.revision, wrong_axes=NONE, is_computed=True)
    operator.memory.follow(typed)
    assert operator.looks(typed).points == _with(origin_x=10.0)
    operator.memory.follow(_with(origin_x=20.0))
    assert operator.looks(_with(origin_x=20.0)).points == _with(origin_x=20.0)


def test_a_height_set_with_a_shift_left_behind_is_doubtful(operator: Operator) -> None:
    """# SAFETY: Nach einem Stopp liegt alles 8 mm tiefer, und er nullt Z in MDI. Nimmt das nächste
    Programm die Verschiebung zurück, stimmt die Höhe nicht mehr."""
    operator.looks(_with(origin_x=10.0, shift_z=-8.0))
    typed = _with(origin_x=20.0, origin_z=5.0, shift_z=-8.0)
    operator.memory.follow(typed)
    assert operator.looks(typed).points == _with(origin_x=20.0)


def test_a_height_set_with_the_length_of_another_tool_is_doubtful(operator: Operator) -> None:
    """# SAFETY: Es gilt noch die Länge von T3, und T1 steckt. In MDI genullt, ist Z um den
    Unterschied falsch, sobald das Programm „G43 H1“ sagt."""
    now, typed = _with(origin_x=10.0), _with(origin_x=20.0, origin_z=-9.0)
    operator.revision += 1
    operator.memory.look(now, operator.revision, wrong_axes=frozenset({Z}))
    operator.memory.follow(typed)
    assert operator.looks(typed).points == _with(origin_x=20.0)
    # Mit der richtigen Länge noch einmal gesetzt, weiß er es.
    operator.memory.choose(origin_number(1, Z))
    assert operator.looks(typed).points == typed


def test_a_button_counts_even_if_nothing_changes(operator: Operator) -> None:
    """Hat das Programm denselben Wert hinterlassen, war es trotzdem der Bediener."""
    now = _with(system=2.0, origin_x=70.0)
    operator.looks(now)
    operator.memory.choose(SYSTEM, ORIGIN_X)
    assert operator.looks(now) == Known(now, 2, frozenset({1}))


# ---- Über einen Neustart -------------------------------------------------------------------------


def test_what_is_different_after_a_restart_is_nobodys_choice() -> None:
    """Gestern lag alles in G55. Heute gilt G54, und das hat der Bediener nicht gewählt."""
    memory, yesterday = ZeroPointMemory(), Known(_with(system=2.0, g55_x=5.0), 2)
    memory.recall(yesterday)
    # Zuerst gilt noch, was in der Datei steht, und dann, was der Status sagt.
    memory.follow(_with(system=2.0, g55_x=5.0))
    memory.follow(_with(g55_x=5.0))
    assert memory.look(_with(g55_x=5.0), 1, wrong_axes=NONE) == yesterday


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
    assert operator.memory.look(now, 7, wrong_axes=NONE) == before
    operator.memory.follow(_with(origin_x=98.0))
    assert operator.memory.known == Known(_with(origin_x=98.0), 1, frozenset({1}))
