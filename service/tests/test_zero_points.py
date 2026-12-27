"""Welche Nullpunkte der Bediener kennt, und was ein Programm verstellt hat."""

from __future__ import annotations

from dataclasses import replace

import pytest

from core.machine.offsets import Offsets
from core.typed_line import act_of
from core.zero_points import (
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
TAKES_IT_BACK_LATER = SystemUse(1, 1, is_chosen=False, changing_shift=(X, Y, Z))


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
        """Dort hat er die Null zuletzt gesehen."""
        return self.knows().beliefs[0].zero_of(system)

    def may_mean(self, system: int, axis: int = X) -> set[float]:
        """An diesen Stellen liegt sie für ihn vielleicht, je nachdem, was er sich beim Tippen
        dachte."""
        return {round(points.zero_of(system)[axis], 3) for points in self.knows().beliefs}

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


@pytest.mark.parametrize("places", [(3, 4, 5, 6), (2.5, 3, 4, 5, 6, 7), (2.5, 2.6, 3, 4, 5, 6, 7)])
def test_a_note_of_an_older_version_does_not_count(places: tuple[float, ...]) -> None:
    """# SAFETY: Dieselben Nummern hießen dort etwas anderes. Eine Stelle an der Maschine zählte als
    getippte Verschiebung, und dass eine beim Nullen galt, ginge verloren."""
    numbers = [*NUMBERS, 5210, 20_010, *range(20_021, 20_030)]
    numbers += [
        round(place * 10_000) + n
        for place in places
        for s in range(1, 10)
        for n in numbers_of(s)[:3]
    ]
    note = b"".join(b"%d\t1.000000\n" % number for number in sorted(numbers))
    assert Known.from_text(note) is None


def test_the_note_survives_as_a_whole() -> None:
    points = _with(system=2.0, shift_z=-8.25, suspended_x=3.0, rotation=60.0, g28_z=-4.0)
    last, height = origin_number(9, Z), frozenset({5243})
    shifts, typed = {last: -0.2, G55_X: 60.0}, {G55_X: 0.0, last: 7.5}
    known = Known(points, 3, frozenset({1, 3, 9}), shifts, typed, height, frozenset({last}))
    assert Known.from_text(known.as_text()) == known
    assert known.typed == typed  # Auch 0 hat er eingegeben.
    end = frozenset({last})
    everything = Known(points, 0, NONE, {}, {last: 1.0}, end, height)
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
    (only,) = known.beliefs
    assert only.zero_of(1) == pytest.approx((10.0, 60.0, -7.0))
    assert only.zero_of(2) == (60.0, 0.0, -8.0)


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
    known = operator.types("G28.1", g28_z=-1.0)
    assert known.points == operator.now
    assert known.beliefs == (_with(system=2.0, origin_x=20.0, rotation=5.0, g55_x=7.0, g28_z=-1.0),)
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
    """# SAFETY: Er tippt „G52 X30“, und in der Datei steht zuerst noch 0. Das hieße, er hätte eine
    Verschiebung zurückgenommen."""
    operator.types("G52 X30")
    operator.leaves(shift_x=30.0)
    assert operator.may_mean(1) == {10.0, 40.0}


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
    assert operator.may_mean(1) == {10.0, 70.0}
    assert operator.knows().points == _with(origin_x=10.0, shift_x=60.0)


def test_a_refused_command_never_happened(operator: Operator) -> None:
    """Es ändert auch dann nichts, wenn davor lange nichts war."""
    before = operator.starts()
    operator.memory.begins(act_of("G55 G52 X60", operator.now), operator.now, NONE)
    # Solange die Antwort aussteht, ist es schon unklar, auch für die Notiz auf der Platte.
    assert operator.memory.known != before
    assert {ORIGIN_X, G55_X} <= operator.knows().unclear_shift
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
    # In jedem System: Eine Verschiebung gilt überall.
    assert known.unclear_shift == {n for s in range(1, 10) for n in numbers_of(s)[:3]}
    assert (known.points, known.unclear) == (_with(origin_x=10.0), NONE)
    assert abs(operator.zero_of(1)[X] - 10.0) > 1000.0
    # Eine ältere Zeile, die zu Ende lief, sagt nichts über diese.
    operator.finished = "G92.1"
    assert ORIGIN_X in operator.knows().unclear_shift
    operator.leaves(shift_x=0.0)
    operator.finished = "G4 P1 G92.1"
    assert operator.knows() == Known(_with(origin_x=10.0), 1, NONE)


def test_a_stopped_line_that_only_chooses_leaves_no_doubt(operator: Operator) -> None:
    """Gewählt hat er, auch wenn die Zeile nicht zu Ende lief: „G55 G0 X0“."""
    operator.begins_to_type("G55 G0 X0")
    known = operator.knows()
    assert (known.points.system, known.unclear | known.unclear_shift) == (2, NONE)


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
    before = operator.types("G52 X60", shift_x=60.0)
    assert not before.unclear | before.unclear_shift
    operator.begins_to_type(line)
    assert operator.knows().unclear | operator.knows().unclear_shift
    known = operator.types(again, **changes)
    assert not known.unclear | known.unclear_shift
    assert operator.now.zero_of(1)[X] in operator.may_mean(1) | {operator.now[ORIGIN_X] + 60.0}


def test_only_what_names_it_settles_a_doubt(operator: Operator) -> None:
    """# SAFETY: „G52 X60“ lief nicht zu Ende. Dass er danach Y verschiebt oder die Zahl eines
    Nullpunkts nennt, sagt nichts über X. Genullt mit dem Werkzeug ist es dort gut, wo er nullt."""
    operator.begins_to_type("G52 X60")
    everywhere = operator.knows().unclear_shift
    assert everywhere == {origin_number(system, X) for system in range(1, 10)}
    operator.types("G52 Y5", shift_y=5.0)
    assert operator.types("G10 L2 P1 X20", origin_x=20.0).unclear_shift == everywhere
    assert operator.zeroes(X, origin_x=20.0).unclear_shift == everywhere - {ORIGIN_X}
    assert operator.types("G52 X30", shift_x=30.0).unclear_shift == NONE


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


def test_a_line_that_fails_halfway_leaves_doubt_about_the_shift(operator: Operator) -> None:
    before = operator.knows()
    operator.memory.begins(act_of("G52 X60 Y5", operator.now), operator.now, NONE)
    operator.memory.failed()
    assert operator.knows() == before
    operator.leaves(shift_x=60.0)
    unclear = {origin_number(system, X) for system in range(1, 10)}
    assert (operator.knows().unclear_shift, operator.knows().unclear) == (unclear, NONE)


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
    assert operator.may_mean(1) == {10.0, 70.0}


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
    assert operator.starts().beliefs == (_with(origin_x=10.0),)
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
    assert known.beliefs == (_with(origin_x=70.0),)


@pytest.mark.parametrize("use", [TAKES_IT_BACK, TAKES_IT_BACK_LATER])
def test_a_program_that_takes_the_shift_back_teaches_nothing_about_it(
    operator: Operator, use: SystemUse
) -> None:
    """# SAFETY: „G52 X60“ gilt, und ein Programm nimmt es selbst zurück. Bestätigt er das, kennt er
    danach die Null ohne die Verschiebung. Bleibt sie doch stehen, muss ihn wieder jemand fragen."""
    operator.types("G52 X60", shift_x=60.0)
    operator.starts(*SHIFTS, use=use)
    assert operator.may_mean(1) == {10.0}
    operator.leaves(shift_x=0.0)
    # Er selbst weiß davon weiter: Der Knopf nimmt sie nicht als fremde zurück.
    assert operator.knows().points[shift_number(X)] == 60.0


def test_a_program_for_two_vices_may_shift_only_the_first(operator: Operator) -> None:
    """Es arbeitet mit der bestätigten Verschiebung in G54, nimmt sie dann zurück und arbeitet in
    G55. Danach hieß es, auch für G55 habe sie gegolten."""
    operator.leaves(shift_x=60.0, shift_z=-8.0)
    second = SystemUse(2, 9, is_chosen=True, own_shift=(X,))
    operator.begins_to_type("G52 X60 Z-8")
    known = operator.knows()
    learned = known.confirming(operator.now, SHIFTS, (INHERITED, second))
    # In den anderen Systemen weiß er weiter nicht, ob sie gilt.
    both = {n for system in (1, 2) for n in numbers_of(system)[:3]}
    assert learned.unclear_shift == known.unclear_shift - both != NONE
    (only,) = learned.beliefs
    assert only.zero_of(1) == (70.0, 0.0, -8.0)
    # In Z hat es dort niemand geändert.
    assert only.zero_of(2) == (0.0, 0.0, -8.0)


def test_what_a_program_does_with_the_shift_from_the_start() -> None:
    """X nimmt es gleich zurück, Y erst mittendrin, Z gar nicht."""
    use = SystemUse(2, 9, is_chosen=True, own_shift=(X,), changing_shift=(Y,))
    assert use.shift_from((1.0, 2.0, 3.0)) == (0.0, 2.0, 3.0)
    assert use.shift_left_from((1.0, 2.0, 3.0)) == (0.0, 0.0, 3.0)
    # Und holt es sie am Ende wieder, bleibt sie übrig.
    for axis, left in ((X, (1.0, 0.0, 3.0)), (Y, (0.0, 2.0, 3.0))):
        back = replace(use, returning_shift=(axis,))
        assert back.shift_left_from((1.0, 2.0, 3.0)) == left
        assert (back.shift_from((1.0, 2.0, 3.0)), back.without_shift) == ((0.0, 2.0, 3.0), {X, Y})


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


def test_a_shift_he_types_says_nothing_about_the_system(operator: Operator) -> None:
    """# SAFETY: Er arbeitet in G55, und M2 hat auf G54 zurückgestellt. „G52 X60“ meint er für G55,
    auch wenn LinuxCNC gerade G54 hat."""
    before = operator.types("G55", system=2.0)
    operator.leaves(system=1.0)
    known = operator.types("G52 X60", shift_x=60.0)
    assert (known.last_system, known.zeroed) == (2, before.zeroed)
    operator.types("G92 X0 Y0 Z0", shift_x=1.0, shift_y=1.0, shift_z=1.0)
    assert operator.knows().points.system == 2


# ---- Eine eigene Verschiebung --------------------------------------------------------------------


@pytest.mark.parametrize("line", ["G52 X60", "G92 X0"])
def test_nobody_knows_for_which_system_he_types_a_shift(operator: Operator, line: str) -> None:
    """# SAFETY: Sie gilt überall, und er denkt an eines, vielleicht nicht einmal an das, das gerade
    gilt. In jedem rechnet er mit ihr oder ohne sie, und ein Programm muss mit beidem denselben Weg
    fahren. Als sie für das zählte, das gerade gilt, bohrte es in G54 60 mm daneben (B-159)."""
    known = operator.types(line, shift_x=60.0)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({10.0, 70.0}, {0.0, 60.0})
    assert (known.shift_in(1), known.typed_in(1)) == ((0.0, 0.0, 0.0), (60.0, 0.0, 0.0))
    # Der Dialog zeigt es ihm für G55. An G54 hat er dabei nicht gedacht.
    operator.starts(*SHIFTS, use=IN_G55)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({10.0, 70.0}, {60.0})


@pytest.mark.parametrize("line", ["G52 X0", "G92.1", "G92.2"])
def test_measuring_with_g92_changes_nothing(operator: Operator, line: str) -> None:
    """Zum Messen tippt er „G92 X0“, fährt weg, liest ab und nimmt es zurück. Danach ist alles wie
    vorher, und niemand fragt (B-153)."""
    before = operator.knows()
    operator.types("G92 X0", shift_x=20.0)
    operator.types("G0 X80")
    assert operator.types(line, shift_x=0.0) == before


@pytest.mark.parametrize("times", [1, 2])
@pytest.mark.parametrize("chooses", ["", "G55"])
def test_what_he_worked_with_is_gone_after_measuring_as_well(
    operator: Operator, chooses: str, times: int
) -> None:
    """# SAFETY: „G92.1“ nimmt auch sein „G52 X60“ zurück, gleich in welchem System er misst und wie
    oft er es tippt. Er denkt, alles sei wie vor dem Messen, und bohrte 60 mm daneben, ohne eine
    Frage (B-158, B-160)."""
    operator.types("G52 X60", shift_x=60.0)
    operator.starts(*SHIFTS)
    if chooses:
        operator.types(chooses, system=2.0)
    operator.types("G92 Y0", shift_y=17.0)
    for _ in range(times):
        operator.types("G92.1", shift_x=0.0, shift_y=0.0)
    assert operator.may_mean(1) == {10.0, 70.0}
    # Lässt ein Programm danach dieselben 60 mm stehen, sind beide weiter möglich.
    operator.starts(use=IN_G55)
    operator.leaves(shift_x=60.0)
    assert operator.may_mean(1) == {10.0, 70.0}
    assert operator.starts(*SHIFTS).typed.get(ORIGIN_X) is None


def test_only_the_last_line_counts(operator: Operator) -> None:
    """Was er dazwischen getippt hat, hat er selbst ersetzt. Und tippt er wieder, was er zuletzt
    gesehen hat, ist alles wie davor."""
    operator.types("G52 X60 Z4", shift_x=60.0, shift_z=4.0)
    before = operator.starts(*SHIFTS)
    operator.types("G92 X0 Z0", shift_x=17.0, shift_z=2.0)
    operator.types("G52 X30", shift_x=30.0)
    assert (operator.may_mean(1), operator.may_mean(1, Z)) == ({40.0, 70.0}, {2.0, 4.0})
    assert operator.types("G52 X60 Z4", shift_x=60.0, shift_z=4.0) == before


def test_with_g52_he_counts_from_the_zero_point_he_knows(operator: Operator) -> None:
    """# SAFETY: Ein Programm hat G54 um 45 mm verstellt, und „G52 X60“ zählt von dort aus. Er weiß
    es nicht und rechnet mit seinem alten Nullpunkt (B-146)."""
    operator.leaves(origin_x=55.0)
    for amount in (60.0, -5.0):
        operator.types(f"G52 X{amount}", shift_x=amount)
        assert operator.may_mean(1) == {10.0, 10.0 + amount}


def test_each_vice_keeps_its_own_shift(operator: Operator) -> None:
    """Hat er es einmal gesehen, fragt niemand mehr, solange er für jedes die richtige eingibt."""
    for system, amount, use in ((1, 60.0, INHERITED), (2, -20.0, IN_G55)):
        operator.types(f"G52 X{amount}", shift_x=amount)
        operator.starts(*SHIFTS, use=use)
        assert operator.may_mean(system) == {operator.now.zero_of(system)[X]}
    operator.types("G52 X60", shift_x=60.0)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({70.0}, {-20.0, 60.0})
    operator.types("G52 X-20", shift_x=-20.0)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({70.0, -10.0}, {-20.0})


def test_zeroing_in_one_vice_says_nothing_about_the_other(operator: Operator) -> None:
    """# SAFETY: Für das zweite Teil an G54 gilt „G52 X60“. Ein Programm in G55 nimmt das zurück,
    und dort nullt er neu. Zurück an G54 bohrte dasselbe Programm wie vorher das erste Teil an
    (B-148)."""
    operator.types("G52 X60", shift_x=60.0)
    operator.starts(*SHIFTS)
    operator.leaves(shift_x=0.0, system=2.0)
    operator.zeroes(X, g55_x=5.0)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({70.0}, {5.0})
    operator.types("G10 L20 P2 X0", g55_x=6.0)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({70.0}, {6.0})


@pytest.mark.parametrize("line", ["G52 X0", "G92.1", "G92.2"])
@pytest.mark.parametrize("typed", [True, False], ids=["typed", "left by a program"])
def test_a_zero_point_set_with_a_shift_is_only_right_with_it(
    operator: Operator, line: str, typed: bool
) -> None:
    """# SAFETY: Die Null liegt, wo er steht, gleich woher die Verschiebung kam. Ist sie weg, liegt
    sie woanders, und das sagt ihm erst der Startdialog (B-149, B-154)."""
    if typed:
        operator.types("G52 X60", shift_x=60.0)
    else:
        operator.leaves(shift_x=60.0)
    known = operator.types("G10 L20 P1 X0", origin_x=-20.0)
    assert (operator.may_mean(1), known.unclear) == ({40.0}, NONE)
    operator.types(line, shift_x=0.0)
    assert operator.may_mean(1) == {40.0, -20.0}
    # Neu gesetzt stimmt es auch ohne.
    operator.zeroes(X, origin_x=33.0)
    assert operator.may_mean(1) == {33.0}


def test_the_same_number_as_before_does_not_make_it_right(operator: Operator) -> None:
    """# SAFETY: Ein Programm hat „G52 X60“ stehen lassen, und das Werkzeug steht schon auf der
    angezeigten Null. „G10 L20 P1 X0“ ändert dann keine Zahl. Das nächste Programm beginnt mit
    „G52 X0“ und bohrte 60 mm daneben, ohne eine Frage."""
    operator.leaves(shift_x=60.0)
    operator.types("G10 L20 P1 X0")
    assert operator.may_mean(1) == {70.0}


def test_g92_where_the_display_already_shows_zero_names_a_place(operator: Operator) -> None:
    """# SAFETY: Ein Programm hat G54 um 45 mm verstellt. Er fährt auf die angezeigte Null und tippt
    dort „G92 X0“. Keine Zahl ändert sich. Stellt das nächste Programm G54 zurück, läge die Null
    wieder dort, wo er sie vorher kannte, und niemand sagte ihm, dass sie nicht mehr hier ist."""
    operator.leaves(origin_x=55.0)
    assert operator.types("G92 X0").unclear == {ORIGIN_X}
    operator.starts(use=IN_G55)
    operator.leaves(origin_x=10.0)
    assert abs(operator.zero_of(1)[X] - 10.0) > 1000.0
    # Sonst sagt es schon die Verschiebung, und der Dialog nennt die 45 mm.
    operator.zeroes(X)
    operator.starts()
    operator.leaves(origin_x=55.0)
    assert operator.types("G92 X0", shift_x=3.0).unclear == NONE
    operator.zeroes(X)
    assert operator.types("G92 X0").unclear == NONE


def test_nobody_knows_what_a_program_will_bring_back(operator: Operator) -> None:
    """# SAFETY: „G92.2“ in MDI setzt auch aus, was ein Programm verschoben hatte. Holt das nächste
    es mit „G92.3“ zurück, hat er davon nie gehört."""
    operator.leaves(shift_x=60.0)
    known = operator.types("G92.2", shift_x=0.0, suspended_x=60.0)
    assert (operator.may_mean(1), known.beliefs[0][suspended_number(X)]) == ({10.0}, 0.0)


def test_a_number_he_names_himself_is_known_without_the_shift(operator: Operator) -> None:
    """# SAFETY: Mit „G10 L2 P1 X150“ nennt er eine Stelle an der Maschine. Gilt noch eine
    Verschiebung, auch eine eigene, liegt die Null nicht dort."""
    operator.leaves(shift_x=30.0)
    operator.types("G10 L2 P1 X150", origin_x=150.0)
    assert operator.may_mean(1) == {150.0}


@pytest.mark.parametrize("confirms", [False, True])
def test_whoever_names_a_number_may_add_the_shift_that_holds_for_him(
    operator: Operator, confirms: bool
) -> None:
    """# SAFETY: „G52 X30“, dann „G10 L2 P1 X150“, und das Programm beginnt mit „G52 X0“. Er rechnet
    vielleicht mit 180, und niemand sagte ihm, dass es bei 150 fährt."""
    operator.types("G52 X30", shift_x=30.0)
    if confirms:
        operator.starts(*SHIFTS)
    operator.types("G10 L2 P1 X150", origin_x=150.0)
    assert operator.may_mean(1) == {150.0, 180.0}
    # Dieselbe Zahl noch einmal ändert daran nichts. Nimmt er sie selbst zurück, ist es klar.
    operator.types("G10 L2 P1 X150")
    assert operator.may_mean(1) == {150.0, 180.0}
    operator.types("G92.1", shift_x=0.0)
    assert operator.may_mean(1) == {150.0}


def test_a_rotated_system_turns_the_shift_as_well(operator: Operator) -> None:
    operator.types("G10 L2 P1 R90", rotation=90.0)
    operator.types("G52 X60", shift_x=60.0)
    assert (operator.may_mean(1), operator.may_mean(1, Y)) == ({10.0}, {0.0, 60.0})


@pytest.mark.parametrize("line", ["G52 X60", "G92 X0"])
def test_turning_a_system_moves_a_shifted_zero(operator: Operator, line: str) -> None:
    """# SAFETY: LinuxCNC dreht um den Nullpunkt selbst. Eine Null, die um 60 mm verschoben ist,
    wandert bei 15° um 15 mm, und niemand sagte es ihm (B-149)."""
    both = {ORIGIN_X, origin_number(1, Y)}
    operator.types("G10 L2 P2 R15", g55_rotation=15.0)
    operator.types(line, shift_x=60.0)
    assert operator.types("G10 L2 P1 R0").unclear == NONE  # Es war schon nicht gedreht.
    # Ob er sie schon gesehen oder nur getippt hat, ist gleich.
    assert operator.knows().unclear == NONE
    if line == "G52 X60":
        operator.starts(*SHIFTS)
    assert operator.types("G10 L2 P1 R15", rotation=15.0).unclear == both
    # Dass ein Programm sie zurücknimmt, ändert daran nichts. Nennt er dabei auch die Zahlen, weiß
    # er, wo gedreht wird.
    assert operator.types("G10 L2 P1 X0 Y0 R30", rotation=30.0).unclear == NONE


# ---- Setzen, solange noch etwas verstellt ist ----------------------------------------------------


def test_a_zero_point_set_in_an_unknown_rotation_is_unclear(operator: Operator) -> None:
    """# SAFETY: ``G10 L20`` rechnet damit. Ist sie weg, liegt der neue Nullpunkt daneben."""
    operator.leaves(rotation=60.0)
    known = operator.types("G10 L20 P1 X0", origin_x=-20.0)
    assert (known.points[ORIGIN_X], known.unclear) == (10.0, {ORIGIN_X})
    # Z ist nie gedreht. Auch Zahlen, die er selbst nennt, sind klar.
    assert operator.types("G10 L20 P1 Z0", origin_z=5.0).points[origin_number(1, Z)] == 5.0
    assert operator.types("G10 L2 P1 X20 Y0", origin_x=20.0).unclear == NONE
    # Für den Vergleich liegt so ein Nullpunkt sicher woanders.
    operator.types("G10 L20 P1 X0")
    assert abs(operator.zero_of(1)[X] - 20.0) > 1000.0
    # Erst wenn er ihn bestätigt, ist es gut, nicht nach irgendeinem Start.
    assert operator.starts(use=IN_G55).unclear == {ORIGIN_X}
    assert operator.starts(*numbers_of(1)).unclear == NONE


def test_a_doubt_ends_only_where_the_program_goes(operator: Operator) -> None:
    """# SAFETY: Y und Z sind unklar, und er bestätigt ein Programm, das nur in Z fährt. Nach Y hat
    er dabei nicht gesehen, und das nächste fährt dort."""
    operator.begins_to_type("G10 L20 P1 Y0 Z0")
    only_z = SystemUse(1, 1, is_chosen=False, axes=(Z,))
    assert operator.starts(*numbers_of(1), use=only_z).unclear == {ORIGIN_Y}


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
    assert (operator.knows().unclear, operator.may_mean(1, Y)) == (NONE, {51.0})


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
    # Auch wenn ein Programm die Drehung inzwischen zurückgenommen hat. Er weiß es nicht.
    operator.starts()
    operator.leaves(rotation=0.0)
    assert operator.types("G10 L2 P1 Y161", origin_y=161.0).unclear == both
    # Oder wenn erst ein Programm es gedreht hat.
    in_g55 = {G55_X, origin_number(2, Y)}
    operator.leaves(g55_rotation=30.0)
    assert operator.types("G10 L2 P2 X5", g55_x=5.0).unclear == both | in_g55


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


def test_with_the_length_of_another_tool_g92_is_unclear_as_well(operator: Operator) -> None:
    """Dann fragt der Dialog nach beidem, nach der Verschiebung und nach der Höhe."""
    known = operator.types("G55 G92 X0 Z0", frozenset({Z}), system=2.0, shift_x=1.0, shift_z=-3.0)
    assert known.unclear == {origin_number(2, Z)}
    assert operator.may_mean(2) == {0.0, 1.0}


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
    assert known.points == _with(origin_x=10.0)
    assert known.unclear_shift == {origin_number(system, X) for system in range(1, 10)}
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
    operator.begins_to_type("G10 L20 P1 X0")
    assert operator.types("G10 L2 P2 X[#5221]", g55_x=10.0).unclear == {ORIGIN_X, G55_X}


def test_a_button_counts_even_if_nothing_changes(operator: Operator) -> None:
    """Hat das Programm denselben Wert hinterlassen, war es trotzdem der Bediener."""
    operator.leaves(system=2.0, g55_x=70.0)
    operator.types("G55")
    assert operator.zeroes(X) == Known(operator.now, 2, frozenset({2}))


def test_where_no_shift_holds_the_zero_point_is_right_here(operator: Operator) -> None:
    """Er weiß noch von „G52 X60“, ein Programm hat es zurückgenommen. Setzt er X jetzt neu, ist es
    dort damit erledigt, und auch der Knopf hält keine mehr für seine."""
    operator.types("G52 X60", shift_x=60.0)
    operator.starts(*SHIFTS)
    operator.leaves(shift_x=0.0)
    known = operator.types("G10 L20 P1 X0", origin_x=40.0)
    assert (known.points, known.shifts) == (_with(origin_x=40.0), {})
    assert (operator.may_mean(1), operator.may_mean(2)) == ({40.0}, {0.0, 60.0})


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
