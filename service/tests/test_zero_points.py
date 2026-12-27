"""Welche Nullpunkte der Bediener kennt, und was ein Programm verstellt hat."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest

from core.machine.offsets import Offsets
from core.typed_line import act_of
from core.zero_points import (
    ELSEWHERE_MM,
    FIXED_PLACES,
    NUMBERS,
    SHIFTS,
    SYSTEM,
    Act,
    Known,
    SystemUse,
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
ORIGIN_Y = origin_number(1, Y)
INHERITED = SystemUse(1, 1, is_chosen=False)
IN_G55 = SystemUse(2, 1, is_chosen=True)
TAKES_IT_BACK = SystemUse(1, 1, is_chosen=False, own_shift=(X, Y, Z))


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
        self.finished: str | None = None
        self.memory = ZeroPointMemory()
        self.now = _with()
        self.memory.look(self.now)

    def leaves(self, **changes: float) -> None:
        """Ein Programm lässt das hier stehen. Alles andere bleibt."""
        self.now = _changed(self.now, changes)
        self.memory.follow(self.now, self.finished)

    def types(self, line: str, wrong_axes: frozenset[int] = NONE, **changes: float) -> Known:
        """Gib eine Zeile ein, und sie läuft zu Ende. ``changes`` hat LinuxCNC danach geändert."""
        self.begins_to_type(line, wrong_axes)
        self.leaves(**changes)
        self.finished = line
        return self.knows()

    def begins_to_type(self, line: str, wrong_axes: frozenset[int] = NONE) -> None:
        """Gib eine Zeile ein. LinuxCNC hat sie angenommen, mehr weiß noch niemand."""
        self.memory.begins(act_of(line, self.now), self.now, wrong_axes, self.finished)
        self.memory.accepted(line)

    def zeroes(self, axis: int, **changes: float) -> Known:
        """Drücke „auf 0 setzen“."""
        system = self.now.system
        act = Act(system, places=frozenset({origin_number(system, axis)}))
        self.memory.begins(act, self.now, NONE, self.finished)
        self.leaves(**changes)
        self.memory.done()
        return self.knows()

    def knows(self) -> Known:
        return self.memory.look(self.now, self.finished)

    def zero_of(self, system: int) -> tuple[float, ...]:
        """Dort liegt die Null, soweit er weiß, auch wenn er sie vielleicht nicht mehr meint."""
        return replace(self.knows(), revoked=NONE).believed.zero_of(system)

    def starts(self, *asked: int, use: SystemUse | None = INHERITED) -> Known:
        """Prüfe, bestätige alles, was gefragt ist, und starte."""
        known = self.knows()
        self.memory.program_begins()
        self.memory.confirm(known.confirming(self.now, asked, (use,) if use else ()))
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
    here, height = {G55_X: 0.0}, frozenset({5243})
    known = Known(
        points, 3, frozenset({1, 3, 9}), {last: -0.2}, {G55_X: 60.0}, here, height, revoked=height
    )
    assert known.revoked == NONE  # Ohne Verschiebung gibt es nichts zurückzunehmen.
    assert Known.from_text(known.as_text()) == known
    assert known.covered == here  # Auch bei 0 lag davor eine Null.
    end = frozenset({last})
    everything = Known(
        points, 3, frozenset({1}), {last: 1.0}, {last: 2.0}, {last: -7.5}, end, end, end
    )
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
    memory = operator.memory
    memory.follow(operator.now)
    assert not memory.is_behind
    operator.begins_to_type("G10 L2 P1 X20")
    assert memory.is_behind
    # Die Datei von LinuxCNC kommt manchmal erst nach der Antwort.
    for now in (_with(origin_x=10.0), _with(origin_x=20.0)):
        memory.follow(now, "G10 L2 P1 X20")
        assert not memory.is_behind
    known = memory.known
    assert known is not None and (known.points[ORIGIN_X], known.unclear) == (20.0, NONE)


def test_a_number_that_comes_late_spoils_nothing(operator: Operator) -> None:
    """# SAFETY: Ein Programm hat sein „G52 X60“ zurückgenommen. Er tippt „G52 X30“ in G55, und in
    der Datei steht noch 0. Das hieße, seine Verschiebung wäre überall weg, auch die für G54."""
    operator.types("G52 X60", shift_x=60.0)
    operator.starts(use=IN_G55)
    operator.leaves(shift_x=0.0, system=2.0)
    operator.types("G52 X30")
    operator.leaves(shift_x=30.0)
    assert (operator.zero_of(1)[X], operator.zero_of(2)[X]) == (70.0, 30.0)


# ---- Was LinuxCNC nicht oder nicht ganz ausführt -------------------------------------------------


@pytest.mark.parametrize("line", ["G54", "G52 X0", "G10 L2 P1 X20"])
def test_a_command_refused_on_a_second_device_takes_nothing_away(
    operator: Operator, line: str
) -> None:
    """# SAFETY: Ein Gerät tippt „G52 X60“. Gleich danach drückt jemand am zweiten etwas, und
    LinuxCNC ist noch beschäftigt. Danach wusste der Service nichts mehr von der Verschiebung, und
    ein Programm, das sie zurücknimmt, bohrte 60 mm daneben (B-151)."""
    operator.begins_to_type("G52 X60")
    operator.memory.begins(act_of(line, operator.now), operator.now, NONE)
    operator.memory.refused()
    operator.leaves(shift_x=60.0)
    operator.finished = "G52 X60"
    assert operator.zero_of(1)[X] == 70.0
    assert operator.knows() == Known(
        _with(origin_x=10.0, shift_x=60.0), 1, frozenset({1}), {ORIGIN_X: 60.0}
    )


def test_a_refused_command_never_happened(operator: Operator) -> None:
    """Es ändert auch dann nichts, wenn davor lange nichts war."""
    before = operator.starts()
    operator.memory.begins(act_of("G55 G52 X60", operator.now), operator.now, NONE)
    # Solange die Antwort aussteht, ist es schon unklar, auch für die Notiz auf der Platte.
    assert operator.memory.known != before
    assert operator.knows().unclear_shift == {G55_X}
    operator.memory.refused()
    assert operator.memory.known == operator.knows() == before
    operator.leaves(shift_x=60.0)
    assert operator.zero_of(1)[X] == 10.0


def test_a_line_that_somebody_stops_may_not_have_come_that_far(operator: Operator) -> None:
    """# SAFETY: Ein Programm hat „G52 X60“ stehen lassen. Er tippt „G4 P1 G92.1“ und drückt in der
    Pause „Stopp“. Die Verschiebung gilt weiter und zählte trotzdem als bekannt (B-152)."""
    operator.leaves(shift_x=60.0)
    operator.begins_to_type("G4 P1 G92.1")
    known = operator.knows()
    assert known.unclear_shift == {ORIGIN_X, ORIGIN_Y, origin_number(1, Z)}
    assert (known.points, known.unclear) == (_with(origin_x=10.0), NONE)
    assert abs(operator.zero_of(1)[X] - 10.0) > 1000.0
    # Eine ältere Zeile, die zu Ende lief, sagt nichts über diese.
    operator.finished = "G92.1"
    assert ORIGIN_X in operator.knows().unclear_shift
    operator.leaves(shift_x=0.0)
    operator.finished = "G4 P1 G92.1"
    assert operator.knows() == Known(_with(origin_x=10.0), 1, NONE)


def test_a_stopped_line_leaves_doubt_wherever_he_counts_on_the_shift(operator: Operator) -> None:
    """# SAFETY: Mit „G92.1“ denkt er auch an G55, wo sie ebenso galt. An G56 nicht."""
    operator.types("G52 X60", shift_x=60.0)
    operator.types("G55 G52 X60", system=2.0)
    operator.begins_to_type("G4 P1 G92.1")
    unclear = operator.knows().unclear_shift
    assert {ORIGIN_X, G55_X} <= unclear
    assert origin_number(3, X) not in unclear
    # Gewählt hat er, auch wenn die Zeile nicht zu Ende lief: „G54 G0 X0“.
    operator.finished = "G4 P1 G92.1"
    operator.begins_to_type("G54 G0 X0")
    assert (operator.knows().points.system, operator.knows().unclear_shift) == (1, NONE)


@pytest.mark.parametrize(
    ("line", "again", "changes"),
    [
        ("G4 P1 G92.1", "G92.1", {"shift_x": 0.0}),
        ("G52 X30 G4 P1", "G52 X30 Y0 Z0", {"shift_x": 30.0}),
        ("G92 X0", "G92 X0", {"shift_x": 20.0}),
        ("G92 X0", "G92.1", {"shift_x": 0.0}),
        ("G10 L2 P1 X20", "G10 L2 P1 X20", {"origin_x": 20.0}),
        ("G10 L20 P1 X0", "G10 L20 P1 X0", {"origin_x": -20.0}),
    ],
)
def test_to_type_it_again_is_enough(
    operator: Operator, line: str, again: str, changes: dict[str, float]
) -> None:
    """Das tut jeder zuerst, wenn er eine Zeile aus Versehen gestoppt hat."""
    if "shift_x" not in changes or changes["shift_x"]:
        before = operator.starts()
    else:
        before = operator.types("G52 X60", shift_x=60.0)
    assert not before.unclear | before.unclear_shift
    operator.begins_to_type(line)
    assert operator.knows().unclear | operator.knows().unclear_shift
    known = operator.types(again, **changes)
    assert not known.unclear | known.unclear_shift
    assert operator.zero_of(1) == operator.now.zero_of(1)


def test_one_line_does_not_settle_the_doubt_about_another(operator: Operator) -> None:
    """# SAFETY: „G52 X60“ lief nicht zu Ende. Dass er danach Y verschiebt, in G55 arbeitet oder die
    Zahl des Nullpunkts nennt, sagt nichts über X in G54. Genullt mit dem Werkzeug ist es gut."""
    operator.begins_to_type("G52 X60")
    lines: dict[str, dict[str, float]] = {
        "G52 Y5": {"shift_y": 5.0},
        "G10 L2 P1 X20": {"origin_x": 20.0},
        "G55 G52 X60": {"system": 2.0, "shift_x": 60.0},
        "G54": {"system": 1.0},
    }
    for line, changes in lines.items():
        assert operator.types(line, **changes).unclear_shift == {ORIGIN_X}
    operator.leaves(shift_x=0.0)
    assert operator.zeroes(X, origin_x=20.0).unclear_shift == NONE


def test_without_an_answer_nobody_knows(operator: Operator) -> None:
    """# SAFETY: „G10 L20 P1 X0“ ist abgeschickt, und die Verbindung bricht ab."""
    act = Act(1, places=frozenset({ORIGIN_X}))
    operator.memory.begins(act, operator.now, NONE)
    assert operator.knows().unclear == {ORIGIN_X}
    operator.leaves(origin_x=20.0)
    assert operator.knows().unclear == {ORIGIN_X}
    # Setzt er es noch einmal, ist es gut.
    assert operator.zeroes(X, origin_x=30.0) == Known(_with(origin_x=30.0), 1, frozenset({1}))


def test_a_line_that_fails_is_no_reason_to_doubt_unless_it_did_something(
    operator: Operator,
) -> None:
    """Wer sich vertippt, bekommt eine Meldung. Danach ist alles wie vorher, und jede Frage wäre
    eine zu viel. Außer LinuxCNC hat davor schon etwas geändert."""
    before = operator.knows()
    act = act_of("G10 L2 P1 X20 Z-3 F", operator.now)
    operator.memory.begins(act, operator.now, NONE)
    operator.memory.failed()
    assert operator.knows() == before
    operator.leaves(origin_x=20.0)
    assert (operator.knows().unclear, operator.knows().points) == ({ORIGIN_X}, before.points)


def test_a_button_that_fails_halfway_leaves_doubt(operator: Operator) -> None:
    """# SAFETY: Er nimmt zuerst eine fremde Verschiebung zurück und setzt dann erst die Null.
    Dazwischen ging die Maschine aus."""
    operator.types("G10 L2 P1 R90", rotation=90.0)
    operator.leaves(shift_x=60.0)
    for changes in ({"shift_x": 0.0}, {"origin_y": 5.0}):
        act = Act(1, places=frozenset({ORIGIN_X}))
        operator.memory.begins(act, operator.now, NONE)
        operator.leaves(**changes)
        operator.memory.failed()
        assert operator.knows().unclear == {ORIGIN_X}
        operator.zeroes(X)


def test_a_refused_start_takes_nothing_away(operator: Operator) -> None:
    """# SAFETY: Auch ein Start vom zweiten Gerät kommt manchmal, während die Zeile noch läuft."""
    operator.begins_to_type("G52 X60")
    operator.memory.program_begins()
    operator.memory.refused()
    operator.leaves(shift_x=60.0)
    operator.finished = "G52 X60"
    assert operator.zero_of(1)[X] == 70.0


def test_an_answer_from_before_a_restart_changes_nothing(operator: Operator) -> None:
    """# SAFETY: LinuxCNC ist ausgefallen und beginnt neu, während jemand noch auf die Antwort
    wartet. Ob es noch dazu kam, weiß dann niemand."""
    act = act_of("G10 L2 P1 X20", operator.now)
    for answer in (operator.memory.done, operator.memory.failed, operator.memory.refused):
        operator.memory.begins(act, operator.now, NONE)
        operator.memory.recall(None)
        answer()
        operator.leaves(origin_x=20.0)
        assert operator.knows().unclear == {ORIGIN_X}
        operator.types("G10 L2 P1 X20")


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
    operator.starts(*SHIFTS, use=TAKES_IT_BACK)
    assert operator.zero_of(1)[X] == 10.0
    operator.leaves(shift_x=0.0)
    # Er selbst weiß davon weiter: Der Knopf nimmt sie nicht als fremde zurück.
    assert operator.knows().points[shift_number(X)] == 60.0


def test_a_confirmed_place_no_longer_depends_on_its_shift(operator: Operator) -> None:
    """Mit „G92 X0“ genullt, und das Programm nimmt es zurück: Einmal bestätigt, ist es gut."""
    operator.types("G92 X0", shift_x=60.0)
    operator.starts(*SHIFTS, use=TAKES_IT_BACK)
    assert operator.zero_of(1)[X] == 10.0
    operator.leaves(shift_x=0.0)
    assert operator.types("G52 X5", shift_x=5.0).believed.zero_of(1)[X] == 15.0


def test_a_program_for_two_vices_may_shift_only_the_first(operator: Operator) -> None:
    """Es arbeitet mit der bestätigten Verschiebung in G54, nimmt sie dann zurück und arbeitet in
    G55. Danach hieß es, auch für G55 habe sie gegolten."""
    operator.leaves(shift_x=60.0, shift_z=-8.0)
    known, second = operator.knows(), SystemUse(2, 9, is_chosen=True, own_shift=(X,))
    operator.begins_to_type("G52 X60 Z-8")
    known = operator.knows()
    assert known.unclear_shift == {ORIGIN_X, origin_number(1, Z)}
    learned = known.confirming(operator.now, SHIFTS, (INHERITED, second))
    assert learned.unclear_shift == NONE
    assert known.confirming(operator.now, SHIFTS, (second,)).unclear_shift == known.unclear_shift
    assert learned.believed.zero_of(1) == (70.0, 0.0, -8.0)
    # In Z hat es dort niemand geändert.
    assert learned.believed.zero_of(2) == (0.0, 0.0, -8.0)
    assert second.shift_from((1.0, 2.0, 3.0)) == (0.0, 2.0, 3.0)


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
        assert operator.starts(use=SystemUse(2, 1, is_chosen=True)).points.system == 1
        operator.leaves(system=2.0)
        assert operator.knows().points.system == 1
    assert operator.starts(SYSTEM, use=SystemUse(2, 1, is_chosen=False)).points.system == 2


def test_only_axes_zeroed_since_the_last_start_choose_a_system(operator: Operator) -> None:
    """# SAFETY: Er arbeitet in G55, und am Ende stellt „M2“ auf G54. X und Y hat er dort vor dem
    Lauf genullt. Kommt jetzt nur Z dazu, hält er es vielleicht noch für G55."""
    operator.zeroes(X, origin_x=20.0)
    operator.zeroes(Y, origin_y=5.0)
    operator.types("G55", system=2.0)
    operator.starts(use=SystemUse(2, 1, is_chosen=False))
    operator.leaves(system=1.0)
    assert operator.zeroes(Z, origin_z=1.0).points.system == 2
    operator.zeroes(X, origin_x=21.0)
    assert operator.zeroes(Y, origin_y=6.0).points.system == 1


IN_G54, IN_G55 = (SystemUse(system, 1, is_chosen=True) for system in (1, 2))


def test_the_system_used_by_hand_counts_until_another_is_confirmed(operator: Operator) -> None:
    """Wer in G55 nullt und dann ein Programm für G54 startet, wird einmal gefragt."""
    known = operator.types("G10 L20 P2 X0", g55_x=5.0)
    assert (known.last_system, known.expects(2), known.expects(1)) == (2, True, False)
    for use in (IN_G55, None):
        assert operator.starts(use=use).last_system == 2
    operator.starts(use=IN_G54)
    # Danach wechseln sich beide ab, und niemand fragt mehr.
    for use in (IN_G55, IN_G54):
        assert operator.knows().expects(use.system)
        operator.starts(use=use)
    # Zuletzt gewählt schlägt zuletzt gesetzt.
    operator.types("G10 L2 P1 X11", origin_x=11.0)
    known = operator.types("G56", system=3.0)
    assert (known.last_system, known.zeroed, known.expects(1)) == (3, {1}, False)


@pytest.mark.parametrize("order", [(IN_G54, IN_G55), (IN_G55, IN_G54)])
def test_two_vices_count_as_prepared_only_until_the_next_start(
    operator: Operator, order: tuple[SystemUse, SystemUse]
) -> None:
    """# SAFETY: Er nullt beide und lässt beide Programme laufen. Am nächsten Tag nullt er nur in
    G55 und startet aus Versehen das für G54."""
    operator.types("G10 L20 P1 X0", origin_x=20.0)
    operator.types("G10 L20 P2 X0", g55_x=5.0)
    for use in order:
        assert operator.knows().expects(use.system)
        operator.starts(use=use)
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
    operator.starts(use=IN_G55)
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
    operator.starts(*SHIFTS, use=IN_G55)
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


@pytest.mark.parametrize("line", ["G52 X0", "G92.1", "G92.2"])
def test_measuring_with_g92_changes_nothing(operator: Operator, line: str) -> None:
    """Zum Messen tippt er „G92 X0“, fährt weg, liest ab und nimmt es zurück. Danach ist alles wie
    vorher. Der Dialog fragte trotzdem und riet ihm, den richtigen Nullpunkt neu zu setzen."""
    before = operator.knows()
    operator.types("G92 X0", shift_x=20.0)
    assert operator.zero_of(1)[X] == 30.0
    operator.types("G0 X80")
    operator.begins_to_type("G0 X0")  # Hier stoppt er. Mit Nullpunkten hat das nichts zu tun.
    assert operator.types(line, shift_x=0.0) == before


def test_measuring_every_axis_does_not_mean_that_he_works_here(operator: Operator) -> None:
    """# SAFETY: Er hat G55 gewählt, und seit dem Programmende gilt G54. Wer alle drei Achsen nullt,
    meint dieses. Wer nur misst, denkt weiter an G55, und das nächste Programm fährt in G54."""
    operator.types("G55", system=2.0)
    operator.leaves(system=1.0)
    operator.types("G92 X0 Y0 Z0", shift_x=20.0, shift_y=1.0, shift_z=1.0)
    assert operator.knows().points.system == 1
    operator.types("G92.1", shift_x=0.0, shift_y=0.0, shift_z=0.0)
    assert operator.zeroes(Z).points.system == 2


def test_what_he_worked_with_is_gone_after_measuring_as_well(operator: Operator) -> None:
    """# SAFETY: „G92.1“ nimmt auch sein „G52 X60 Z4“ zurück. Er denkt, alles sei wie vor dem
    Messen, und bohrte 60 mm daneben und 4 mm zu tief, ohne eine Frage (B-158)."""
    operator.types("G52 X60 Z4", shift_x=60.0, shift_z=4.0)
    before = operator.knows()
    operator.types("G92 Y0", shift_y=17.0)
    known = operator.types("G92.1", shift_x=0.0, shift_y=0.0, shift_z=0.0)
    in_doubt = frozenset({ORIGIN_X, origin_number(1, Z)})
    assert known == replace(before, points=operator.now, revoked=in_doubt)
    assert (known.shift_in(1), known.has_tried(1)) == ((60.0, 0.0, 4.0), True)
    # Noch einmal getippt, meint er es so.
    assert operator.types("G92.1").shift_in(1) == (0.0, 0.0, 0.0)


def test_g52_takes_back_what_he_has_measured_and_leaves_the_rest(operator: Operator) -> None:
    operator.types("G52 X60", shift_x=60.0)
    before = operator.knows()
    operator.types("G92 Y0", shift_y=17.0)
    assert operator.types("G52 Y0", shift_y=0.0) == before


def test_only_the_last_g92_counts_as_measuring(operator: Operator) -> None:
    """# SAFETY: Mit dem ersten hat er vielleicht genullt und erst mit dem zweiten gemessen. Nach
    „G92.1“ ist beides weg, und niemand fragte."""
    operator.types("G92 X0 Z0", shift_x=20.0, shift_z=-3.0)
    before = operator.knows()
    operator.types("G92 Y0", shift_y=5.0)
    known = operator.types("G92.1", shift_x=0.0, shift_y=0.0, shift_z=0.0)
    in_doubt = frozenset({ORIGIN_X, origin_number(1, Z)})
    assert known == replace(before, points=operator.now, revoked=in_doubt)
    assert (known.shift_in(1), known.has_tried(1)) == ((20.0, 0.0, -3.0), False)
    # Auch gleich noch einmal getippt, gilt das nicht als Messen.
    assert operator.types("G92.1").shift_in(1) == (20.0, 0.0, -3.0)


def test_measuring_ends_axis_by_axis(operator: Operator) -> None:
    """Zwei Achsen auf einmal genullt und nacheinander zurückgenommen."""
    before = operator.knows()
    operator.types("G92 X0 Y0", shift_x=20.0, shift_y=5.0)
    assert operator.types("G52 X0", shift_x=0.0).shift_in(1) == (20.0, 5.0, 0.0)
    assert operator.types("G52 Y0", shift_y=0.0) == before


def _types_g92_in_a_turned_system(operator: Operator) -> Known:
    operator.leaves(rotation=30.0)
    return operator.types("G92 X0", shift_x=25.0)


def _checks(operator: Operator) -> None:
    operator.memory.wants_to_start(operator.now, operator.finished)


def _switches_off(operator: Operator) -> None:
    yesterday = operator.memory.known
    assert yesterday is not None
    operator.memory = ZeroPointMemory()
    operator.memory.recall(Known.from_text(yesterday.as_text()))


def _restarts_the_control(operator: Operator) -> None:
    operator.memory.recall(None)


def _is_stopped(operator: Operator) -> None:
    operator.begins_to_type("G4 P1 G52 Y0")


@pytest.mark.parametrize(
    "does",
    [
        _checks,
        _switches_off,
        _restarts_the_control,
        _is_stopped,
        lambda operator: operator.starts(),
        lambda operator: operator.zeroes(Z, origin_z=5.0),
        lambda operator: operator.types("G55", system=2.0),
        lambda operator: operator.types("G52 Z3", shift_z=3.0),
        lambda operator: operator.types("G10 L2 P2 X5", g55_x=5.0),
    ],
    ids=[
        *("checks a program", "switches off", "restarts the control", "a line is stopped"),
        *("starts a program", "zeroes another axis", "chooses G55", "shifts another axis"),
        "sets another zero point",
    ],
)
def test_whoever_does_anything_else_works_with_the_zero_from_g92(
    operator: Operator, does: Callable[[Operator], object]
) -> None:
    """# SAFETY: Er nullt am neuen Teil mit G92, fräst richtig und räumt am nächsten Tag mit
    „G92.1“ auf. Das nächste Programm fuhr 50 mm daneben und 5 mm zu tief, ohne eine Frage. Auch der
    Startdialog rät manchmal zu „G92.1“ und dazu, danach neu zu nullen. Vergisst er das Zweite, muss
    ihn jemand fragen (B-158)."""
    operator.types("G92 X0", shift_x=20.0)
    does(operator)
    operator.types("G92.1", shift_x=0.0, shift_z=0.0)
    assert operator.zero_of(1)[X] == 30.0


def test_whoever_chooses_a_system_with_g92_or_with_g92_1_does_not_just_measure(
    operator: Operator,
) -> None:
    operator.types("G55 G92 X0", system=2.0, shift_x=20.0)
    assert operator.types("G92.1", shift_x=0.0).shift_in(2)[X] == 20.0
    operator.zeroes(X)
    operator.types("G92 X0", shift_x=20.0)
    known = operator.types("G54 G92.1", system=1.0, shift_x=0.0)
    assert (known.shift_in(2)[X], known.points.system) == (20.0, 1)


def test_nothing_that_hangs_on_a_shift_is_forgotten(operator: Operator) -> None:
    """# SAFETY: Er arbeitet mit „G52 X60 Z4“ und nullt Y mit G92. Nach „G92.1“ sagte der Dialog nur
    etwas von Y. Bestätigt, waren auch 60 mm in X vergessen (B-158)."""
    operator.types("G52 X60 Z4", shift_x=60.0, shift_z=4.0)
    operator.types("G92 Y0", shift_y=17.0)
    operator.starts()
    known = operator.types("G92.1", shift_x=0.0, shift_y=0.0, shift_z=0.0)
    assert (known.shift_in(1), known.has_tried(1)) == ((60.0, 17.0, 4.0), True)
    # Noch einmal getippt, meint er X und Z. Nur die Null in Y muss er noch setzen.
    assert operator.types("G92.1").shift_in(1) == (0.0, 17.0, 0.0)
    assert operator.zeroes(Y, origin_y=8.0).shift_in(1) == (0.0, 0.0, 0.0)


@pytest.mark.parametrize("zeroes", [False, True], ids=["measured", "zeroed"])
def test_a_shift_he_has_dropped_himself_stays_in_doubt(operator: Operator, zeroes: bool) -> None:
    """# SAFETY: Er nimmt „G52 X60“ zurück und weiß es vielleicht. Dann lässt ein Programm für
    Kopien dieselben 60 mm stehen. Das nächste fuhr ins zweite Teil, ohne eine Frage (B-158)."""
    in_doubt = {ORIGIN_X, ORIGIN_Y} if zeroes else {ORIGIN_X}

    def drops_it() -> Known:
        operator.types("G52 X60", shift_x=60.0)
        operator.types("G92 Y0", shift_y=17.0)
        if zeroes:
            operator.starts()
        return operator.types("G92.1", shift_x=0.0, shift_y=0.0)

    assert drops_it().revoked == in_doubt
    operator.starts(use=IN_G55)
    operator.leaves(shift_x=60.0)
    assert abs(operator.knows().believed.zero_of(1)[X] - operator.now.zero_of(1)[X]) > 1000.0
    # Auch nach einem Neustart, und nach einem Programm, das nichts davon gefragt hat.
    _switches_off(operator)
    assert operator.starts(use=IN_G55).revoked == in_doubt
    assert operator.starts(use=INHERITED).revoked == in_doubt
    assert operator.starts(*SHIFTS, use=IN_G55).revoked == in_doubt
    # Bestätigt, neu genannt oder neu genullt, ist es wieder klar.
    assert operator.starts(*SHIFTS).revoked == NONE
    operator.types("G92.1", shift_x=0.0)
    operator.zeroes(Y)
    drops_it()
    assert operator.types("G52 X60", shift_x=60.0).revoked == in_doubt - {ORIGIN_X}
    operator.types("G92.1", shift_x=0.0)
    assert operator.zeroes(Y).revoked == NONE
    # Dieselbe noch einmal getippt, gilt sie auch wieder für das System, um das es ging.
    drops_it()
    operator.types("G55", system=2.0)
    assert ORIGIN_X in operator.types("G52 X30", shift_x=30.0).revoked
    assert ORIGIN_X in operator.types("G92 X0", shift_x=60.0).revoked
    assert ORIGIN_X not in operator.types("G52 X60").revoked
    # Auch wer unter einer anderen neu nullt, weiß wieder, wo die Null liegt.
    operator.types("G54", system=1.0)
    drops_it()
    operator.types("G55", system=2.0)
    operator.types("G52 X30", shift_x=30.0)
    assert ORIGIN_X in operator.types("G54", system=1.0).revoked
    assert ORIGIN_X not in operator.zeroes(X, origin_x=4.0).revoked


def test_only_the_system_whose_zero_hangs_on_it_is_concerned(operator: Operator) -> None:
    """Dass eine Verschiebung weg ist, weiß er sonst für alle Systeme."""
    operator.types("G52 X60 Y7", shift_x=60.0, shift_y=7.0)
    operator.zeroes(Y, origin_y=3.0)
    operator.types("G55", system=2.0)
    operator.types("G52 X60 Y7")
    # Y hängt daran, X nicht. Mit einer Achse sagt er, dass er nur sie meint.
    known = operator.types("G52 X0", shift_x=0.0)
    assert (known.shift_in(1), known.shift_in(2)) == ((0.0, 7.0, 0.0), (0.0, 7.0, 0.0))
    known = operator.types("G92.1", shift_y=0.0)
    assert (known.shift_in(1), known.shift_in(2)) == ((0.0, 7.0, 0.0), (0.0, 0.0, 0.0))


def test_where_zero_was_before_g92_is_remembered(operator: Operator) -> None:
    """# SAFETY: Vielleicht hat er nur gemessen und denkt noch an die Stelle von davor. Ein Programm
    hatte sie um 45 mm verstellt, und der Dialog sagte nur, wie weit es zu der von G92 ist."""
    operator.types("G52 Z4", shift_z=4.0)
    operator.leaves(origin_x=55.0)
    known = operator.types("G92 X0 Z0", shift_x=20.0, shift_z=-9.0)
    assert known.covered == {ORIGIN_X: 10.0, origin_number(1, Z): 4.0}
    # Es zählt die Stelle vor dem ersten.
    assert operator.types("G92 X0", shift_x=25.0).covered[ORIGIN_X] == 10.0
    _checks(operator)
    known = operator.types("G92.1", shift_x=0.0, shift_z=0.0)
    assert known.covered == {ORIGIN_X: 10.0, origin_number(1, Z): 4.0}


@pytest.mark.parametrize(
    ("does", "left"),
    [
        (lambda operator: operator.zeroes(X, origin_x=4.0), {Z}),
        (lambda operator: operator.types("G10 L2 P1 Z9", origin_z=9.0), {X}),
        # Nimmt das Programm sie zurück und er bestätigt es, denkt er nicht mehr daran.
        (lambda operator: operator.starts(*SHIFTS, use=TAKES_IT_BACK), set()),
        # In einem System, dessen Drehung er nicht kennt, weiß er auch die neue Stelle nicht.
        # Ebenso mit der Länge eines anderen Werkzeugs.
        (_types_g92_in_a_turned_system, {Z}),
        (lambda operator: operator.types("G10 L20 P1 Z0", frozenset({Z}), origin_z=2.0), {X}),
    ],
    ids=["zeroes X", "names Z", "confirms", "turned", "zeroes Z with a wrong length"],
)
def test_what_he_has_seen_since_replaces_the_place_before_g92(
    operator: Operator, does: Callable[[Operator], Known], left: set[int]
) -> None:
    operator.types("G92 X0 Z0", shift_x=20.0, shift_z=-9.0)
    assert does(operator).covered.keys() == {origin_number(1, axis) for axis in left}


@pytest.mark.parametrize(
    ("asked", "use", "tried"),
    [
        ((), INHERITED, {X, Z}),
        ((), replace(INHERITED, axes=(X, Y)), {X}),
        ((), IN_G55, set()),
        # Fragt der Dialog nach der Verschiebung, nennt er alle Achsen.
        (SHIFTS, replace(INHERITED, axes=(X, Y)), {X, Z}),
        (SHIFTS, IN_G55, set()),
    ],
)
def test_a_program_does_not_take_the_place_before_g92_from_his_mind(
    operator: Operator, asked: tuple[int, ...], use: SystemUse, tried: set[int]
) -> None:
    """# SAFETY: Ein Programm verstellt die Null, er nullt mit G92 und fräst damit. Fällt G92 später
    weg, denkt er, sie liege wieder am alten Platz. Der Dialog nannte nur die 0,9 mm bis zu G92
    und nicht die 6 mm bis dorthin (B-158)."""
    operator.types("G92 X0 Z0", shift_x=20.0, shift_z=-9.0)
    known = operator.starts(*asked, use=use)
    assert known.covered == {ORIGIN_X: 10.0, origin_number(1, Z): 0.0}
    assert known.tried == {origin_number(1, axis) for axis in tried}
    # Zu „G52“ mit diesem Betrag rät der Dialog nur, wenn er in allen Achsen damit gefräst hat.
    assert known.has_tried(1) is (tried == {X, Z})
    # Das nächste G92 beginnt von vorn. Davor lag die Null dort, wo er damit gefräst hat.
    known = operator.types("G92 X0", shift_x=33.0)
    assert known.covered[ORIGIN_X] == (30.0 if X in tried else 10.0)
    assert ORIGIN_X not in known.tried


def test_nobody_says_where_zero_was_in_a_turned_or_unclear_system(operator: Operator) -> None:
    operator.types("G10 L2 P1 R90", rotation=90.0)
    height = origin_number(1, Z)
    assert operator.types("G92 X0 Z0", shift_x=20.0, shift_z=2.0).covered == {
        ORIGIN_X: ELSEWHERE_MM,
        height: 0.0,
    }
    operator.types("G10 L2 P1 R0", rotation=0.0)
    operator.leaves(shift_y=30.0)
    operator.types("G10 L20 P1 Y0", origin_y=5.0)
    assert operator.types("G92 Y0", shift_y=1.0).covered[ORIGIN_Y] >= ELSEWHERE_MM


def _shifts_himself(operator: Operator) -> None:
    operator.types("G52 X60", shift_x=60.0)


def _is_moved_by_a_program(operator: Operator) -> None:
    operator.leaves(origin_x=55.0)


def _zeroes_with_a_shift(operator: Operator) -> None:
    operator.types("G52 X60", shift_x=60.0)
    operator.zeroes(X, origin_x=-20.0)


def _zeroes_with_something_left_behind(operator: Operator) -> None:
    operator.leaves(shift_x=60.0)
    operator.types("G10 L20 P1 X0", origin_x=-20.0)
    operator.types("G92.1", shift_x=0.0)


def _is_stopped_while_shifting(operator: Operator) -> None:
    operator.begins_to_type("G52 X60")
    operator.starts(use=IN_G55)


def _turns_and_a_program_moves_the_other_axis(operator: Operator) -> None:
    operator.types("G10 L2 P1 R90", rotation=90.0)
    operator.leaves(origin_y=5.0)


@pytest.mark.parametrize(
    "before",
    [
        _shifts_himself,
        _is_moved_by_a_program,
        _zeroes_with_a_shift,
        _zeroes_with_something_left_behind,
        _is_stopped_while_shifting,
        _turns_and_a_program_moves_the_other_axis,
    ],
)
@pytest.mark.parametrize("checks", [False, True], ids=["at once", "after a check"])
def test_measuring_does_not_hide_what_was_wrong_before(
    operator: Operator, before: Callable[[Operator], None], checks: bool
) -> None:
    """# SAFETY: Mit „G92.1“ ist auch seine eigene Verschiebung von davor weg. Und wo ein Programm
    die Null hingelegt hat, sieht er erst, wenn G92 nicht mehr gilt."""
    before(operator)
    expected = operator.zero_of(1)
    operator.types("G92 X0", shift_x=20.0)
    here = operator.now.zero_of(1)
    assert operator.zero_of(1) == pytest.approx(here)
    if checks:
        _checks(operator)
        expected = here
    operator.types("G92.1", shift_x=0.0)
    assert operator.zero_of(1) == pytest.approx(expected) != operator.now.zero_of(1)


@pytest.mark.parametrize(
    ("line", "changes"),
    [
        ("G52 X5", {"shift_x": 5.0}),
        ("G10 L20 P1 X0", {"origin_x": 4.0}),
        ("G10 L20 P1 X0", {}),
    ],
    ids=["another shift", "zeroed under it", "zeroed at the same place"],
)
def test_whoever_works_with_g92_does_not_return_to_the_zero_beneath(
    operator: Operator, line: str, changes: dict[str, float]
) -> None:
    """# SAFETY: „G52 X5“ zählt vom Nullpunkt darunter aus, nicht von der Stelle, die er mit G92
    gewählt hat. Und nullt er unter G92 neu, hat er die Null ohne die Verschiebung nie gesehen."""
    operator.types("G92 X0", shift_x=20.0)
    operator.types(line, **changes)
    where = operator.zero_of(1)[X]
    assert where == (30.0 if line == "G52 X5" else operator.now.zero_of(1)[X])
    if line != "G52 X5":
        known = operator.types("G92.1", shift_x=0.0)
        assert (operator.zero_of(1)[X], known.covered) == (where, {})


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
    assert operator.starts(use=IN_G55).unclear == {ORIGIN_X}
    assert operator.starts(*numbers_of(1)).unclear == NONE


def test_a_doubt_ends_only_where_the_program_goes(operator: Operator) -> None:
    """# SAFETY: Y und Z sind unklar, und er bestätigt ein Programm, das nur in Z fährt. Nach Y hat
    er dabei nicht gesehen, und das nächste fährt dort."""
    operator.leaves(shift_y=30.0, shift_z=-3.0)
    operator.types("G10 L20 P1 Y0 Z0", origin_y=5.0, origin_z=5.0)
    only_z = SystemUse(1, 1, is_chosen=False, axes=(Z,))
    assert operator.starts(*numbers_of(1), use=only_z).unclear == {ORIGIN_Y}


def test_what_he_confirms_with_a_shift_he_knows_only_with_it(operator: Operator) -> None:
    """# SAFETY: Er nullt Z, während noch „G52 Z-6“ aus einem Programm gilt, bestätigt das und nimmt
    die Verschiebung danach zurück. Damit liegt die Null 6 mm höher, als er sie gesetzt hat
    (B-154)."""
    height = origin_number(1, Z)
    operator.leaves(shift_z=-6.0)
    operator.types("G10 L20 P1 Z0", origin_z=20.0)
    known = operator.starts(*SHIFTS, *numbers_of(1))
    assert (known.unclear, known.tied) == (NONE, {height: -6.0})
    operator.types("G52 Z0", shift_z=0.0)
    assert operator.zero_of(1)[Z] == 14.0


def test_what_he_confirms_above_g92_he_does_not_know_beneath(operator: Operator) -> None:
    """# SAFETY: Er nullt X kurz mit G92, und eine Zeile für den Nullpunkt darunter wird gestoppt.
    Bestätigt er danach, hat ihm niemand gezeigt, ob sie noch gewirkt hat. Nimmt er G92 zurück,
    liegt die Null 10 mm neben der, die er von vorher kennt."""
    operator.types("G92 X0", shift_x=40.0)
    operator.begins_to_type("G10 L2 P1 X20")
    operator.leaves(origin_x=20.0)
    known = operator.starts(ORIGIN_X)
    assert (known.unclear, known.covered, known.tied) == (
        NONE,
        {ORIGIN_X: 10.0},
        {ORIGIN_X: 40.0},
    )
    operator.types("G92.1", shift_x=0.0)
    assert operator.zero_of(1)[X] == 60.0


def test_what_he_confirms_without_the_shift_he_knows_without_it(operator: Operator) -> None:
    """Dasselbe, nur nimmt schon das bestätigte Programm sie zurück."""
    operator.leaves(shift_z=-6.0)
    operator.types("G10 L20 P1 Z0", origin_z=20.0)
    known = operator.starts(*numbers_of(1), use=TAKES_IT_BACK)
    assert (known.tied, known.believed.zero_of(1)[Z]) == ({}, 20.0)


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


def test_turning_while_a_shift_is_unclear_leaves_both_axes_unclear(operator: Operator) -> None:
    """# SAFETY: Gilt sie doch, wandert die Null beim Drehen."""
    operator.begins_to_type("G52 X60")
    known = operator.types("G10 L2 P1 R30", rotation=30.0)
    assert known.unclear == {ORIGIN_X, ORIGIN_Y}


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


def test_a_shift_calculated_from_something_unknown_is_unclear(operator: Operator) -> None:
    """# SAFETY: Dasselbe mit „G52 X[#5221+60]“. Nennt er danach einen Betrag, ist es gut."""
    operator.leaves(origin_x=55.0)
    known = operator.types("G52 X[#5221+60]", shift_x=115.0)
    assert (known.points, known.unclear_shift) == (_with(origin_x=10.0), {ORIGIN_X})
    # Auch wer mit so einem Betrag weiterrechnet, kennt das Ergebnis nicht.
    assert operator.types("G10 L2 P2 X[#5211]", g55_x=115.0).unclear == {G55_X}
    assert operator.types("G52 X30", shift_x=30.0).unclear_shift == NONE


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
    operator.memory.program_begins()  # Der Start scheitert.
    operator.memory.recall(None)
    assert operator.zeroes(Z, g55_z=1.0).points.system == 1
