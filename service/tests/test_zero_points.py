"""Welche Nullpunkte der Bediener kennt, und was ein Programm verstellt hat."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest

from core.machine.offsets import Offsets
from core.typed_line import act_of
from core.zero_points import (
    FIXED_PLACES,
    NUMBERS,
    SHIFTS,
    SUSPENDED_SHIFTS,
    SYSTEM,
    Act,
    Confirmed,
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
ALL = (X, Y, Z)
TAKES_IT_BACK = SystemUse(1, 1, is_chosen=False, begins_without=ALL, ends_without=ALL)
TAKES_IT_BACK_LATER = SystemUse(1, 1, is_chosen=False, ends_without=ALL)
BRINGS_IT_BACK = SystemUse(1, 1, is_chosen=False, begins_without=ALL)
PASSES_BY = SystemUse(1, 1, is_chosen=False, cuts=False, cuts_with=())
"""Es fährt in G54 nur hoch oder parkt dort."""
UP_WITH_IT = SystemUse(1, 1, is_chosen=False, ends_without=ALL, cuts_with=())
"""Es fährt mit der Verschiebung hoch, nimmt sie zurück und fräst dann erst."""
ALTERNATES = (
    SystemUse(1, 1, is_chosen=False, alternates=ALL),
    SystemUse(1, 1, is_chosen=False, begins_without=ALL, ends_without=ALL, alternates=ALL),
)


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
        self.runs = 0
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
        return replace(self.knows(), typed_since=NONE).belief.zero_of(system)

    def is_open(self, system: int, axis: int = X) -> bool:
        """Hat seit dem letzten Mal, dass er die Null sah, jemand eine Verschiebung eingegeben?"""
        known = self.knows()
        is_open = origin_number(system, axis) in known.typed_since
        # Beim Vergleich der Wege liegt sie so lange sicher woanders. Also fragt jemand.
        assert not is_open or any(abs(place) > 1000.0 for place in known.belief.zero_of(system))
        return is_open

    def may_mean(self, system: int, axis: int = X) -> set[float]:
        """Dort hat er sie zuletzt gesehen, und dorthin hat er sie seither vielleicht verschoben.
        Das nennt der Dialog."""
        known = self.knows()
        shifts = (known.shift_in(system), *known.typed_in(system))
        origin = replace(known.trusted.offsets(system), g92=(0.0, 0.0, 0.0))
        zeros = {round(replace(origin, g92=shift).zero_point[axis], 3) for shift in shifts}
        assert self.is_open(system, axis) or len(zeros) == 1
        return zeros

    def starts(
        self,
        *asked: int,
        use: SystemUse | tuple[SystemUse, ...] | None = INHERITED,
        stops: bool = False,
    ) -> Known:
        """Prüfe, bestätige alles, was gefragt ist, und starte. ``stops``: Danach drückt er „Stopp“.
        Sonst läuft das Programm bis zu seinem Ende."""
        known, uses = self.knows(), use if isinstance(use, tuple) else (use,) if use else ()
        learned = known.confirming(self.now, asked, uses)
        until_then = known.having_read(self.now, asked, uses)
        return self._runs(Confirmed(learned, until_then), stops=stops)

    def starts_blindly(self) -> Known:
        """Starte ein Programm, das keine Vorschau hat."""
        learned = self.knows().having_read(self.now)
        return self._runs(Confirmed(learned, learned), stops=False)

    def sends_a_start(self) -> None:
        """Starte ein Programm, zu dem nichts zu fragen war. Mehr weiß noch niemand."""
        known = self.knows()
        self.memory.program_begins(Confirmed(known, known))

    def _runs(self, started: Confirmed, *, stops: bool) -> Known:
        self.memory.program_begins(started)
        self.runs += 1
        self.memory.accepted(f"run {self.runs}")
        assert self.memory.known == started.until_then
        if not stops:
            self.finished = f"run {self.runs}"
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


@pytest.mark.parametrize(
    "places",
    [
        *((3, 4, 5, 6), (2.5, 3, 4, 5, 6, 7), (2.5, 2.6, 3, 4, 5, 6, 7), (10, 11, 12, 13)),
        # Hier fehlt nur, was seit dem letzten Mal jemand eingegeben hat.
        (20, 21, 22, 23, 24, 25),
    ],
)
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
    shifts = {last: -0.2, G55_X: 60.0}
    typed = {
        2: ((0.0, 0.0, 0.0), (0.0, 1.0, 2.0)),
        9: ((3.0, 0.0, 7.5), (4.0, 0.0, 0.0), (5.0, 0.0, 0.0)),
    }
    end = frozenset({last})
    known = Known(
        points,
        last_system=3,
        zeroed=frozenset({1, 3, 9}),
        shifts=shifts,
        typed_since=frozenset({G55_X}),
        typed=typed,
        g92_in=9,
        unclear=height,
        unclear_shift=end,
    )
    assert Known.from_text(known.as_text()) == known
    assert known.typed == typed  # Auch 0 hat er eingegeben.
    everything = Known(points, typed_since=end, unclear=end, unclear_shift=height)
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
    assert known.belief.zero_of(1) == pytest.approx((10.0, 60.0, -7.0))
    assert known.belief.zero_of(2) == (60.0, 0.0, -8.0)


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
    assert known.belief == _with(system=2.0, origin_x=20.0, rotation=5.0, g55_x=7.0, g28_z=-1.0)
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
    operator.sends_a_start()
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
    """# SAFETY: Ob eine Verschiebung Absicht ist, weiß dann niemand."""
    memory = ZeroPointMemory()
    memory.recall(None, is_first_time=True)
    assert memory.known is None
    now = _with(system=2.0, shift_x=60.0, rotation=5.0, origin_x=10.0, g28_z=-1.0, suspended_x=1.0)
    memory.follow(now)
    # Auch wenn noch niemand etwas gesetzt oder geprüft hat, steht es ab jetzt in der Notiz.
    assert memory.known == Known(_with(origin_x=10.0, g28_z=-1.0))
    assert memory.look(_with(origin_x=99.0)) == memory.known


def test_without_a_note_nobody_knows_what_a_program_has_moved() -> None:
    """# SAFETY: Ein Programm hat G54 verstellt, und niemand hat danach gefragt. Dann kommt ein
    Update, das sich etwas Neues merkt, und die alte Notiz zählt nicht mehr. Der Service hielt alles
    für bekannt, und das nächste Programm bohrte 45 mm daneben (B-164)."""
    memory = ZeroPointMemory()
    memory.recall(None)
    now = _with(origin_x=55.0, shift_x=60.0, g28_z=-1.0)
    known = memory.look(now)
    everywhere = {n for system in range(1, 10) for n in numbers_of(system)[:3]}
    assert known.unclear == known.unclear_shift == everywhere
    assert known.points == _with(origin_x=55.0, g28_z=-1.0)
    # Vielleicht hat er seinen Nullpunkt mit den 60 mm gesehen. Räumt er mit „G92.1“ auf, ist klar,
    # was gilt, aber nicht, ob das Teil jetzt dort liegt.
    act, afterwards = act_of("G92.1", now), _with(origin_x=55.0, g28_z=-1.0)
    tidied = known.after(act, afterwards, NONE, is_doubtful=False)
    assert (tidied.unclear_shift, tidied.typed_since) == (NONE, everywhere)
    # Danach kennt er es wieder, wie immer.
    learned = known.confirming(_with(origin_x=55.0), (*SHIFTS, *numbers_of(1)), (INHERITED,))
    assert learned.unclear == learned.unclear_shift == everywhere - {*numbers_of(1)}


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
    assert operator.starts().belief == _with(origin_x=10.0)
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
    assert known.belief == _with(origin_x=70.0)


@pytest.mark.parametrize("asked", [numbers_of(1), numbers_of(2)])
def test_what_the_program_does_not_use_nobody_has_confirmed(
    operator: Operator, asked: tuple[int, ...]
) -> None:
    """# SAFETY: Beide Systeme sind verstellt, und erst beides zusammen führt das Programm für G54
    woandershin. Dann nennt der Dialog auch G55. Dort nachgesehen hat er deshalb nicht."""
    operator.leaves(origin_x=70.0, g55_x=5.0)
    expected = {numbers_of(1): _with(origin_x=70.0), numbers_of(2): _with(origin_x=10.0)}
    assert operator.starts(*asked).points == expected[asked]


@pytest.mark.parametrize("use", [TAKES_IT_BACK, UP_WITH_IT])
def test_a_program_that_takes_the_shift_back_says_nothing_about_the_next(
    operator: Operator, use: SystemUse
) -> None:
    """# SAFETY: „G52 X60“ gilt, und ein Programm nimmt es selbst zurück, bevor es fräst. Bestätigt
    er das, denkt er vielleicht, danach gelte es wieder. Das nächste bohrte 60 mm daneben, ohne eine
    Frage (B-167)."""
    operator.types("G52 X60", shift_x=60.0)
    operator.starts(*SHIFTS, use=use)
    assert (operator.is_open(1), operator.may_mean(1)) == (True, {10.0, 70.0})
    # Beim nächsten Mal gilt keine mehr, und das sagt ihm der Dialog. Danach weiß er es.
    operator.leaves(shift_x=0.0)
    operator.starts(*SHIFTS, use=use)
    assert (operator.is_open(1), operator.may_mean(1)) == (False, {10.0})


def test_a_foreign_shift_he_has_read_of_may_count_for_him(operator: Operator) -> None:
    """# SAFETY: Ein Programm hat 60 mm stehen lassen. Er bestätigt eines, das sie selbst
    zurücknimmt. Dass sie danach auch für das nächste weg ist, hat ihm niemand gesagt."""
    operator.leaves(shift_x=60.0)
    operator.starts(*SHIFTS, use=TAKES_IT_BACK)
    operator.leaves(shift_x=0.0)
    assert (operator.is_open(1), operator.may_mean(1)) == (True, {10.0, 70.0})
    # Für die anderen Systeme hat er davon nichts gelesen.
    assert (operator.is_open(2), operator.may_mean(2)) == (False, {0.0})


def test_where_a_program_does_not_cut_he_has_seen_nothing(operator: Operator) -> None:
    """# SAFETY: „G52 X20 Z-4“ gilt dem Teil in G55. Das Programm dafür fährt in G54 nur hoch.
    Danach galt auch G54 als bestätigt, und das nächste lief dort 20 mm daneben und 4 mm zu tief.
    Ebenso, wenn ein Programm G54 verstellt hatte (B-167)."""
    operator.types("G52 X20 Z-4", shift_x=20.0, shift_z=-4.0)
    operator.starts(*SHIFTS, use=(PASSES_BY, IN_G55))
    assert (operator.is_open(1, Z), operator.is_open(2, Z)) == (True, False)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({10.0, 30.0}, {20.0})
    operator.leaves(origin_x=55.0)
    known = operator.starts(*numbers_of(1), use=PASSES_BY)
    assert (known.points[ORIGIN_X], known.only_read) == (10.0, {ORIGIN_X})  # Gelesen hat er es.
    known = operator.starts(*numbers_of(1))
    assert (known.points[ORIGIN_X], known.only_read) == (55.0, NONE)


def test_a_program_that_he_stops_has_shown_nothing(operator: Operator) -> None:
    """# SAFETY: Er bestätigt „G52 X60“, das Werkzeug fährt woandershin als gedacht, und er drückt
    „Stopp“. Beim nächsten Druck auf „Start“ fuhr es ohne ein Wort wieder dorthin (B-169)."""
    operator.types("G52 X60", shift_x=60.0)
    for _ in range(2):
        assert operator.starts(*SHIFTS, stops=True).shift_in(1) == (0.0, 0.0, 0.0)
        assert operator.is_open(1)
    assert operator.starts(*SHIFTS).shift_in(1) == (60.0, 0.0, 0.0)
    assert not operator.is_open(1)


def test_after_a_stop_the_dialog_still_knows_how_far_it_is_off(operator: Operator) -> None:
    """„Ob G54 stimmt, ist unklar“ hülfe ihm nicht. Um wie viel er verstellt ist, steht schon in der
    ersten Frage, und die kommt noch einmal."""
    operator.leaves(shift_x=60.0, origin_x=55.0)
    for _ in range(2):
        known = operator.starts(*SHIFTS, *numbers_of(1), stops=True)
        assert (known.points, known.unclear) == (_with(origin_x=10.0), NONE)
        assert known.only_read == {ORIGIN_X}
        assert known.trusted.zero_of(1)[X] > 1000.0
    # Nach einem Neustart weiß davon niemand mehr etwas Genaues.
    note = Known.from_text(known.as_text())
    assert note is not None and (note.unclear, note.only_read) == ({ORIGIN_X}, NONE)
    learned = operator.starts(*SHIFTS, *numbers_of(1))
    assert (learned.points[ORIGIN_X], learned.only_read) == (55.0, NONE)


def test_what_nobody_has_asked_him_he_has_not_read(operator: Operator) -> None:
    """Auf die Verschiebung kam es für dieses Programm nicht an. Im Dialog stand nichts davon."""
    operator.leaves(shift_x=60.0, origin_x=55.0)
    known = operator.starts(*numbers_of(1), stops=True)
    assert (known.only_read, known.typed_since, dict(known.typed)) == ({ORIGIN_X}, NONE, {})


def test_what_he_has_read_and_then_set_himself_he_knows(operator: Operator) -> None:
    """Er folgt dem Rat: die Drehung zurücknehmen, dann X und Y neu setzen."""
    operator.leaves(origin_x=55.0, rotation=15.0)
    both = {ORIGIN_X, ORIGIN_Y}
    assert operator.starts(*numbers_of(1), stops=True).only_read == both
    assert operator.types("G10 L2 P1 R0", rotation=0.0).only_read == both
    assert operator.zeroes(X, origin_x=7.0).only_read == {ORIGIN_Y}
    assert operator.types("G10 L2 P1 Y5", origin_y=5.0).only_read == NONE


def test_who_reckons_with_what_he_has_only_read_does_not_see_what_comes_out(
    operator: Operator,
) -> None:
    """# SAFETY: Im Dialog lag G54 45 mm weiter, und danach hat es ein Programm aufgeräumt. Rechnet
    er jetzt „#5221+60“, liegt das neue Teil 45 mm neben der Stelle, an die er denkt."""
    operator.leaves(origin_x=55.0)
    operator.starts(*numbers_of(1), stops=True)
    operator.leaves(origin_x=10.0)
    known = operator.types("G10 L2 P1 X[#5221+60]", origin_x=70.0)
    assert (known.unclear, known.only_read) == ({ORIGIN_X}, NONE)


def test_who_turns_a_system_he_has_only_read_about_does_not_know_where_zero_goes(
    operator: Operator,
) -> None:
    """# SAFETY: Welche der beiden Stellen er dreht, weiß niemand (B-154)."""
    operator.leaves(origin_x=55.0)
    operator.starts(*numbers_of(1), stops=True)
    turned = operator.types("G10 L2 P1 R15", rotation=15.0)
    assert (turned.unclear, turned.only_read) == ({ORIGIN_X, ORIGIN_Y}, NONE)


@pytest.mark.parametrize("next_program", [None, INHERITED])
def test_what_he_has_only_read_he_may_count_on(
    operator: Operator, next_program: SystemUse | None
) -> None:
    """# SAFETY: Ein Programm hat alles um 60 mm verschoben und G55 um 5 mm verstellt. Er bestätigt
    beides und stoppt, bevor es in G55 fräst. Räumt jemand es danach auf, liegt die Null wieder, wo
    er sie einmal sah. Aber vielleicht rechnet er mit dem, was er gelesen hat (B-169)."""
    operator.leaves(shift_x=60.0, g55_x=5.0, g55_z=-3.0, origin_y=7.0)
    known = operator.starts(*SHIFTS, *numbers_of(2), use=(INHERITED, IN_G55), stops=True)
    # Nach G54 hat ihn niemand gefragt, und in G56 fährt es nicht.
    assert known.only_read == {G55_X, origin_number(2, Z)}
    assert (operator.is_open(2), operator.is_open(3)) == (True, False)
    if next_program is not None:  # Auch wenn dazwischen eines nur in G54 fräst.
        operator.starts(*SHIFTS, use=next_program)
    operator.types("G92.1", shift_x=0.0)
    operator.leaves(g55_x=0.0, g55_z=0.0)
    assert operator.is_open(2)
    assert operator.knows().only_read == {G55_X, origin_number(2, Z)}


@pytest.mark.parametrize("stops", [False, True])
def test_who_has_read_that_a_program_takes_it_back_may_count_on_none(
    operator: Operator, stops: bool
) -> None:
    """# SAFETY: Er hat mit „G52 X60“ gefräst. Das nächste Programm setzt sie mit „G92.2“ aus, und
    der Dialog sagt ihm, dass es sie zurücknimmt. Holt ein drittes sie mit „G92.3“ zurück, liegt
    die Null, wo er sie einmal sah, aber nicht, wo er sie jetzt vermutet."""
    operator.types("G52 X60", shift_x=60.0)
    assert operator.starts(*SHIFTS).typed_since & {ORIGIN_X} == NONE
    assert operator.starts(*SHIFTS).typed_since & {ORIGIN_X} == NONE
    takes_it_back = replace(TAKES_IT_BACK, leaves_without=ALL)
    operator.starts(*SHIFTS, use=takes_it_back, stops=stops)
    assert operator.is_open(1)
    # Und wer von einer erst aus dem Dialog weiß, rechnet vielleicht auch weiter mit ihr.
    operator.zeroes(X, shift_x=0.0, origin_x=10.0)
    operator.starts()
    operator.leaves(shift_x=60.0)
    assert (operator.is_open(1), operator.knows().shift_in(1)[X]) == (False, 0.0)
    operator.starts(*SHIFTS, use=takes_it_back, stops=stops)
    assert operator.is_open(1)


def test_stopped_before_it_brings_a_shift_back_he_may_count_on_it(operator: Operator) -> None:
    """„Das Programm holt mit G92.3 eine Verschiebung zurück“, stand im Dialog."""
    operator.leaves(suspended_x=60.0)
    operator.starts(*numbers_of(1), stops=True)
    assert not operator.is_open(1)  # Danach hat ihn niemand gefragt.
    operator.starts(*SUSPENDED_SHIFTS, stops=True)
    assert operator.is_open(1)


def test_once_a_program_has_moved_the_shift_g92_shows_zero_no_more(operator: Operator) -> None:
    """Er hat in G54 mit G92 genullt, und ein Programm hat etwas anderes verschoben. Bestätigt er
    das, stimmt „Mit G92 genullt ist G54“ nicht mehr (B-168)."""
    operator.types("G92 X0", shift_x=60.0)
    assert operator.starts(*SHIFTS).g92_in == 1
    operator.leaves(shift_z=-4.0)
    assert operator.starts(*SHIFTS).g92_in == 0


@pytest.mark.parametrize("answer", ["lost", "failed", "refused"])
def test_what_he_confirms_counts_from_the_moment_he_starts(operator: Operator, answer: str) -> None:
    """# SAFETY: Bleibt die Antwort aus, läuft das Programm vielleicht. Gelesen hat er es schon."""
    operator.leaves(shift_x=60.0)
    known = operator.knows()
    until_then = known.having_read(operator.now, SHIFTS, (INHERITED,))
    learned = known.confirming(operator.now, SHIFTS, (INHERITED,))
    operator.memory.program_begins(Confirmed(learned, until_then))
    assert operator.memory.known == until_then
    if answer == "refused":
        operator.memory.refused()
    assert operator.knows() == (known if answer == "refused" else until_then)
    # Und ohne Antwort weiß niemand, welches Programm zu Ende lief.
    operator.finished = "run"
    assert operator.knows() == (known if answer == "refused" else until_then)


@pytest.mark.parametrize(
    ("use", "shift", "shows"),
    [
        (INHERITED, 60.0, True),
        (INHERITED, 0.0, True),
        (PASSES_BY, 60.0, False),
        (PASSES_BY, 0.0, False),
        # Ohne eine Verschiebung nimmt es auch keine zurück.
        (TAKES_IT_BACK, 60.0, False),
        (TAKES_IT_BACK, 0.0, True),
        (UP_WITH_IT, 60.0, False),
        (UP_WITH_IT, 0.0, True),
        (TAKES_IT_BACK_LATER, 60.0, True),
        (BRINGS_IT_BACK, 60.0, True),
        (replace(INHERITED, axes=(Y, Z)), 60.0, False),
        (replace(INHERITED, axes=(Y, Z)), 0.0, False),
    ],
)
def test_what_a_program_shows_him(use: SystemUse, shift: float, shows: bool) -> None:
    assert use.shows(X, shift) is shows


@pytest.mark.parametrize("use", [TAKES_IT_BACK_LATER, BRINGS_IT_BACK, *ALTERNATES])
def test_he_has_seen_the_shift_that_the_program_works_with(
    operator: Operator, use: SystemUse
) -> None:
    """# SAFETY: Es fräst das zweite Teil, räumt mit „G92.1“ auf und fährt noch zur Seite. Danach
    galt der Nullpunkt ohne die Verschiebung als gesehen, und das nächste Programm bohrte am selben
    Teil 60 mm daneben, ohne eine Frage (B-162)."""
    operator.types("G52 X60", shift_x=60.0)
    operator.starts(*SHIFTS, use=use)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({70.0}, {0.0, 60.0})
    assert (operator.is_open(1), operator.is_open(2)) == (False, True)


def test_where_the_program_does_not_go_he_has_seen_no_shift(operator: Operator) -> None:
    """# SAFETY: „G52 X60 Y30“, und das erste Programm fährt nur X und Z. Nach Y sieht er dabei
    nicht, und das nächste fährt dort. Er kennt die Verschiebung aber als ganze: Der Rat nach dem
    nächsten hieß nur „G52 X60“, und wer ihn befolgte, fräste in Y daneben (B-162)."""
    operator.types("G52 X60 Y30", shift_x=60.0, shift_y=30.0)
    operator.starts(*SHIFTS, use=replace(INHERITED, axes=(X, Z)))
    known = operator.knows()
    assert (known.shift_in(1), known.typed_in(1)) == ((60.0, 0.0, 0.0), ((60.0, 30.0, 0.0),))
    assert [operator.is_open(1, axis) for axis in ALL] == [False, True, False]
    # Auch eine fremde hat er dann nur gelesen.
    operator.leaves(shift_z=-8.0)
    operator.starts(*SHIFTS, use=replace(INHERITED, axes=(X,)))
    assert operator.knows().typed_in(1)[0] == (60.0, 30.0, -8.0)
    assert operator.is_open(1, Z)
    operator.starts(*SHIFTS)
    assert (operator.may_mean(1, Y), operator.may_mean(1, Z)) == ({30.0}, {-8.0})


def test_where_the_program_does_not_go_he_has_seen_no_zero_point(operator: Operator) -> None:
    """# SAFETY: G54 ist in X und Z verstellt, und er bestätigt ein Programm, das nur in Z bohrt.
    Das nächste fuhr in X 45 mm daneben, ohne eine Frage (B-162)."""
    operator.leaves(origin_x=55.0, origin_z=-6.0)
    only_z = replace(INHERITED, axes=(Z,))
    assert operator.starts(*numbers_of(1), use=only_z).points == _with(origin_x=10.0, origin_z=-6.0)
    # Gedreht hängen X und Y an beiden Zahlen und an der Drehung.
    operator.leaves(rotation=30.0, origin_y=4.0)
    assert operator.starts(*numbers_of(1), use=only_z).points[rotation_number(1)] == 0.0
    only_x = replace(INHERITED, axes=(X,))
    known = operator.starts(*numbers_of(1), use=only_x)
    assert (known.points, known.unclear) == (operator.now, {ORIGIN_Y})
    # Ist es noch dieselbe Drehung, hat er Y schon gesehen.
    operator.starts(*numbers_of(1))
    assert operator.starts(*numbers_of(1), use=only_x).unclear == NONE


def test_what_the_program_brings_back_he_may_count_on(operator: Operator) -> None:
    """# SAFETY: Ein Programm hat eine Verschiebung mit „G92.2“ ausgesetzt, und das nächste holt sie
    mit „G92.3“ zurück. Er bestätigt es. Räumt es am Ende auf, fährt es beim zweiten Mal ohne
    sie."""
    operator.leaves(suspended_x=60.0)
    operator.starts(*SUSPENDED_SHIFTS)
    operator.leaves(suspended_x=0.0)
    assert (operator.is_open(1), operator.is_open(1, Y)) == (True, False)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({10.0, 70.0}, {0.0})


def test_without_a_preview_he_may_have_seen_everything_and_nothing(operator: Operator) -> None:
    """# SAFETY: Programme haben G54 verstellt, G55 gedreht und 4 mm in Z stehen lassen. Er startet
    eines ohne Vorschau, und niemand weiß, worin es arbeitet. Danach galt alles als bestätigt
    (B-163). Stellt später ein anderes alles zurück, liegt die Null für ihn vielleicht falsch."""
    operator.leaves(origin_x=55.0, g55_rotation=30.0, shift_z=4.0)
    known = operator.starts_blindly()
    assert (known.points, known.shifts) == (_with(origin_x=10.0), {})
    assert known.only_read == {ORIGIN_X, G55_X, origin_number(2, Y)}
    assert all(known.typed_in(system) == ((0.0, 0.0, 4.0),) for system in range(1, 10))
    assert known.typed_since == {origin_number(system, Z) for system in range(1, 10)}
    operator.leaves(origin_x=10.0, g55_rotation=0.0, shift_z=0.0)
    assert operator.starts_blindly() == known


def test_a_program_for_two_vices_may_shift_only_the_first(operator: Operator) -> None:
    """Es arbeitet mit der bestätigten Verschiebung in G54, nimmt sie dann zurück und arbeitet in
    G55. Danach hieß es, auch für G55 habe sie gegolten."""
    operator.leaves(shift_x=60.0, shift_z=-8.0)
    second = SystemUse(2, 9, is_chosen=True, begins_without=(X,), ends_without=(X,))
    operator.begins_to_type("G52 X60 Z-8")
    known = operator.knows()
    learned = known.confirming(operator.now, SHIFTS, (INHERITED, second))
    # Gesehen hat er sie in G54 und in G55 nur in Z. In den anderen weiß er weiter nichts.
    seen = {ORIGIN_X, origin_number(1, Z), origin_number(2, Z)}
    assert learned.unclear_shift == known.unclear_shift - seen != NONE
    assert learned.typed_since == known.typed_since - seen != NONE
    assert learned.belief.zero_of(1) == (70.0, 0.0, -8.0)
    assert learned.belief.zero_of(2)[Z] == -8.0


@pytest.mark.parametrize(
    ("begins", "ends", "alternates", "never_with", "ever_without"),
    [
        ((), (), (), NONE, NONE),
        ((X,), (X,), (), {X}, {X}),  # Nimmt sie gleich zurück.
        ((), (X,), (), NONE, {X}),  # Erst mittendrin.
        ((X,), (), (), NONE, {X}),  # Holt sie mittendrin zurück.
        ((), (), (X,), NONE, {X}),  # Fährt nur dazwischen ohne sie.
        ((X,), (X,), (X,), NONE, {X}),  # Oder nur dazwischen mit ihr.
        ((X, Y), (Y, Z), (), {Y}, {X, Y, Z}),
    ],
)
def test_what_a_program_does_with_the_shift_from_the_start(
    begins: tuple[int, ...],
    ends: tuple[int, ...],
    alternates: tuple[int, ...],
    never_with: set[int],
    ever_without: set[int],
) -> None:
    use = SystemUse(2, 9, True, begins, ends, alternates)
    assert (use.never_with, use.ever_without) == (never_with, ever_without)


def test_nobody_mistakes_a_program_that_has_just_begun_for_the_operator(
    operator: Operator,
) -> None:
    """# SAFETY: Er setzt G54 und startet. Geht die Antwort auf den Start verloren, läuft das
    Programm vielleicht schon und verstellt es wieder. Auch wenn der Start scheitert: LinuxCNC liest
    voraus und hat dann schon verstellt, was weit hinten steht (B-149)."""
    operator.types("G10 L2 P1 X20", origin_x=20.0)
    operator.sends_a_start()
    operator.leaves(origin_x=99.0)
    assert operator.knows().points[ORIGIN_X] == 20.0


def test_a_refused_start_does_not_forget_what_is_zeroed(operator: Operator) -> None:
    """X und Y genullt, zu früh gestartet, dann Z: Er meint trotzdem dieses System."""
    operator.leaves(system=2.0)
    operator.zeroes(X, g55_x=1.0)
    operator.zeroes(Y)
    operator.sends_a_start()
    operator.memory.refused()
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
def test_a_program_that_passes_by_is_not_the_one_he_has_in_mind(
    operator: Operator, order: tuple[SystemUse, SystemUse]
) -> None:
    """Er hat in G54 genullt und bestätigt ein Programm für G55, das dort nur hochfährt oder parkt.
    Danach zählt G54 nicht mehr als seines, sonst käme die Frage bei jedem Start (B-167)."""
    operator.types("G10 L20 P1 X0", origin_x=20.0)
    uses = tuple(PASSES_BY if use == IN_G54 else use for use in order)
    known = operator.knows()
    assert known.confirming(operator.now, (), uses).last_system == 0
    assert known.confirming(operator.now, (), order).last_system == 1
    # Fräst es nirgends, zählen alle.
    assert known.confirming(operator.now, (), (PASSES_BY,)).last_system == 1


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
    # Auch danach ist G54 noch nicht ganz genullt: G92 zählt dabei nicht mit.
    assert operator.zeroes(X, origin_x=20.0).points.system == 2


# ---- Eine eigene Verschiebung --------------------------------------------------------------------


@pytest.mark.parametrize("line", ["G52 X60", "G92 X0"])
def test_nobody_knows_for_which_system_he_types_a_shift(operator: Operator, line: str) -> None:
    """# SAFETY: Sie gilt überall, und er denkt an eines, vielleicht nicht einmal an das, das gerade
    gilt. In jedem rechnet er mit ihr oder ohne sie. Als sie für das zählte, das gerade gilt, bohrte
    ein Programm in G54 60 mm daneben (B-159)."""
    known = operator.types(line, shift_x=60.0)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({10.0, 70.0}, {0.0, 60.0})
    assert (known.shift_in(1), known.typed_in(1)) == ((0.0, 0.0, 0.0), ((60.0, 0.0, 0.0),))
    # Beim Vergleich der Wege liegt die Null so lange sicher woanders. Also fragt jemand.
    assert abs(known.belief.zero_of(1)[X]) > 1000.0
    # Der Dialog zeigt es ihm für G55. An G54 hat er dabei nicht gedacht.
    operator.starts(*SHIFTS, use=IN_G55)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({10.0, 70.0}, {60.0})


@pytest.mark.parametrize(
    "lines",
    [
        [("G52 X60", 60.0), ("G92.1", 0.0)],
        [("G52 X60", 60.0), ("G52 X0", 0.0)],
        [("G52 X600", 600.0), ("G0 X5", 600.0), ("G52 X60", 60.0), ("G92.2", 0.0)],
        [("G92 X0", 17.0), ("G0 X80", 17.0), ("G92.1", 0.0)],
        # Er steht schon auf der angezeigten Null. Keine Zahl ändert sich.
        [("G92 X0", 0.0)],
        [("G52 X60", 60.0), ("G92.1", 0.0), ("G92.3", 0.0)],
    ],
    ids=["old g92", "old g52", "typing error", "measured", "shows zero", "cleaned up twice"],
)
def test_even_a_shift_he_takes_back_at_once_is_one_question(
    operator: Operator, lines: list[tuple[str, float]]
) -> None:
    """# SAFETY: Mit „G92.1“ räumt er vielleicht ein altes G92 auf und weiß nicht, dass auch sein
    „G52“ weg ist. Oder das hat jemand am zweiten Gerät getan. Früher galt, was in einem Zug getippt
    war, als eins, und das nächste Programm bohrte 60 mm daneben, ohne eine Frage (B-165)."""
    for line, shift in lines:
        operator.types(line, shift_x=shift)
    assert (operator.is_open(1), operator.is_open(2), operator.is_open(1, Y)) == (True, True, False)
    # Gelesen und bestätigt, ist es dort erledigt.
    known = operator.starts(*SHIFTS)
    assert (operator.is_open(1), operator.may_mean(1)) == (False, {10.0})
    assert (operator.is_open(2), known.typed_in(1)) == (True, ())


@pytest.mark.parametrize("line", ["G52 X0", "G92.1", "G92.2", "G92.3"])
def test_who_cleans_up_what_he_never_knew_is_not_asked(operator: Operator, line: str) -> None:
    """Ein Programm hat 60 mm stehen lassen, und der Dialog rät zu „G92.1“. Oder er tippt es nur zur
    Sicherheit. Danach ist alles, wie er es kennt, und eine Frage wäre eine zu viel."""
    before = operator.starts()
    assert operator.types(line) == before
    if line != "G92.3":
        operator.starts()
        operator.leaves(shift_x=60.0)
        assert operator.types(f"{line} (noch einmal)", shift_x=0.0) == before


def test_the_same_line_again_after_zeroing_is_a_question(operator: Operator) -> None:
    """# SAFETY: „G52 X60“ gilt noch, während er das nächste erste Teil nullt und fräst. Für das
    zweite tippt er dieselbe Zeile, wie immer. Sie ändert nichts, und es bohrte noch einmal im
    ersten Teil (B-166)."""
    operator.types("G52 X60", shift_x=60.0)
    operator.zeroes(X, origin_x=33.0)
    operator.starts()
    assert (operator.is_open(1), operator.may_mean(1)) == (False, {93.0})
    operator.types("G52 X60")
    assert (operator.is_open(1), operator.may_mean(1)) == (True, {93.0})


def test_who_takes_back_a_shift_he_has_seen_may_miss_it(operator: Operator) -> None:
    """# SAFETY: Mit „G52 X60“ hat er gefräst und nimmt es zurück. Lässt ein Programm danach
    zufällig dieselben 60 mm stehen, ist es wieder wie gesehen, aber er rechnet mit keiner."""
    operator.types("G52 X60", shift_x=60.0)
    operator.starts(*SHIFTS)
    operator.types("G92.1", shift_x=0.0)
    operator.starts(use=IN_G55)
    operator.leaves(shift_x=60.0)
    assert (operator.is_open(1), operator.may_mean(1)) == (True, {10.0, 70.0})


@pytest.mark.parametrize(
    ("lines", "system"),
    [
        (["G92 X0"], 1),
        (["G55 G92 X0"], 2),
        (["G92 X0", "G55", "G10 L2 P1 X5"], 1),
        (["G92 X0", "G92 Y0"], 1),
        # Danach gilt keine oder eine, die er mit einem Betrag genannt hat.
        (["G92 X0", "G92.1"], 0),
        (["G92 X0", "G52 Y5"], 0),
    ],
)
def test_where_he_has_zeroed_with_g92_is_remembered(
    operator: Operator, lines: list[str], system: int
) -> None:
    """# SAFETY: Nach einem Programm gilt G54, und er nullt dort mit G92, für das Teil in G55. In
    G55 liegt die Null dann 100 mm daneben, und der Dialog sagte nur, alles sei verschoben
    (B-168)."""
    for line in lines:
        changes = {"system": 2.0} if line.startswith("G55") else {}
        operator.types(line, **changes)
    assert operator.knows().g92_in == system
    note = Known.from_text(operator.knows().as_text())
    assert note is not None and note.g92_in == system
    # Lief die Zeile nicht bis zum Ende, weiß es niemand.
    operator.begins_to_type("G92 Z0")
    assert operator.knows().g92_in == 0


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


@pytest.mark.parametrize(
    ("measures", "takes_back"),
    [
        ("G92 Y0", "G92.1"),
        ("G92 X0", "G92.1"),  # Auf derselben Achse wie sein G52.
        ("G92 X0 Y0 Z0", "G92.2"),
        ("G92 X0 Y0", "G52 X0 Y0 Z0"),
    ],
)
def test_measuring_never_drops_a_shift_he_has_typed(
    operator: Operator, measures: str, takes_back: str
) -> None:
    """# SAFETY: „G52 X60 Z4“ für das zweite Teil, dann misst er etwas, und erst danach startet er
    zum ersten Mal. „G92.1“ hatte das „G52“ mitgenommen, und es bohrte am ersten Teil und 4 mm zu
    tief, ohne eine Frage. In keinem Dialog hatte er es bis dahin bestätigt (B-161)."""
    operator.types("G52 X60 Z4", shift_x=60.0, shift_z=4.0)
    for _ in range(2):  # Beim zweiten Mal gilt schon beim Messen keine mehr.
        operator.types(measures, shift_x=12.0, shift_y=17.0)
        operator.types("G0 X80")
        known = operator.types(takes_back, shift_x=0.0, shift_y=0.0, shift_z=0.0)
        assert (60.0, 0.0, 4.0) in known.typed_in(1)
        assert operator.is_open(1) and operator.is_open(1, Z)


def test_measuring_never_drops_a_zero_point_set_with_g92(operator: Operator) -> None:
    """# SAFETY: Mit „G92 X0 Y0 Z0“ genullt, dann mit „G92 Y0“ gemessen. „G92.1“ nahm beides zurück
    (B-161)."""
    operator.types("G92 X0 Y0 Z0", shift_x=50.0, shift_y=10.0, shift_z=5.0)
    operator.types("G92 Y0", shift_y=17.0)
    operator.types("G92.1", shift_x=0.0, shift_y=0.0, shift_z=0.0)
    assert (operator.may_mean(1), operator.may_mean(1, Y)) == ({10.0, 60.0}, {0.0, 10.0, 17.0})


def test_what_he_takes_back_in_another_system_he_may_still_count_on(operator: Operator) -> None:
    """# SAFETY: „G52 X60“ für das zweite Teil in G54. Dann wählt er G55, sieht, dass auch dort
    alles verschoben ist, und nimmt sie zurück. Für ihn gilt das vielleicht nur in G55 (B-161)."""
    operator.types("G52 X60", shift_x=60.0)
    operator.types("G55", system=2.0)
    operator.types("G52 X0", shift_x=0.0)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({10.0, 70.0}, {0.0, 60.0})
    # Erst wenn er dort nullt oder ein Programm bestätigt, ist es erledigt.
    operator.zeroes(X, g55_x=5.0)
    operator.starts(*SHIFTS)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({10.0}, {5.0})


def test_what_he_has_typed_is_never_mixed_with_something_else(operator: Operator) -> None:
    """# SAFETY: „G52 Y30“ und später „G52 X60 Y0 Z4“ galten nie zusammen. Der Dialog riet zu
    „G52 X60 Y30 Z4“, und dort hatte er nie etwas liegen."""
    operator.types("G52 Y30", shift_y=30.0)
    operator.types("G52 X60 Y0 Z4", shift_x=60.0, shift_y=0.0, shift_z=4.0)
    assert operator.knows().typed_in(1) == ((60.0, 0.0, 4.0), (0.0, 30.0, 0.0))
    # Was er dabei nicht nennt, gilt weiter, auch mit der nächsten Zeile und nach einem Neustart.
    operator.types("G52 Y-5", shift_y=-5.0)
    typed = ((60.0, -5.0, 4.0), (60.0, 0.0, 4.0), (0.0, 30.0, 0.0))
    assert operator.knows().typed_in(1) == typed
    note = Known.from_text(operator.knows().as_text())
    assert note is not None and note.typed_in(1) == typed


def test_what_a_program_has_changed_is_not_what_he_has_typed(operator: Operator) -> None:
    """Ein Programm nimmt sein „G52 X60“ zurück und lässt 8 mm in Z stehen. Tippt er danach
    „G52 Y5“, weiß er von beidem nichts und denkt, X gelte noch."""
    operator.types("G52 X60", shift_x=60.0)
    operator.sends_a_start()
    operator.leaves(shift_x=0.0, shift_z=-8.0)
    operator.types("G52 Y5", shift_y=5.0)
    assert operator.knows().typed_in(1)[0] == (60.0, 5.0, 0.0)
    # Nimmt er sie selbst zurück, weiß er es.
    operator.types("G92.1", shift_y=0.0, shift_z=0.0)
    operator.types("G52 Y7", shift_y=7.0)
    typed = ((0.0, 7.0, 0.0), (60.0, 5.0, 0.0), (60.0, 0.0, 0.0))
    assert operator.knows().typed_in(1) == typed


def test_every_shift_he_has_typed_since_counts_and_not_only_the_last(operator: Operator) -> None:
    """# SAFETY: „G52 X60“ für das zweite Teil, und später „G52 X0 Y20“ für ein anderes. In X hat er
    in G54 vielleicht noch das erste im Sinn, und ein Programm, das nur X fährt, lief still los."""
    operator.types("G52 X60", shift_x=60.0)
    known = operator.types("G52 X0 Y20", shift_x=0.0, shift_y=20.0)
    assert known.typed_in(1) == ((0.0, 20.0, 0.0), (60.0, 0.0, 0.0))
    assert known.typed_since == {
        origin_number(system, axis) for system in range(1, 10) for axis in (X, Y)
    }


def test_what_holds_elsewhere_he_has_not_typed_here(operator: Operator) -> None:
    """Ein Programm ließ 60 mm in X stehen, und er bestätigt das in G54. Tippt er danach „G52 Y20“,
    hat ihm für G55 noch niemand etwas von X gesagt. Der Dialog behauptete dort, er habe beides
    eingegeben."""
    operator.leaves(shift_x=60.0)
    operator.starts(*SHIFTS)
    known = operator.types("G52 Y20", shift_y=20.0)
    assert (known.typed_in(1), known.typed_in(2)) == (((60.0, 20.0, 0.0),), ((0.0, 20.0, 0.0),))


def test_there_is_room_for_a_few_shifts_only(operator: Operator) -> None:
    """# SAFETY: Was herausfällt, geht nicht still verloren. Der Dialog kann es nicht mehr nennen,
    aber gefragt wird trotzdem."""
    operator.types("G52 X5 Z4", shift_x=5.0, shift_z=4.0)
    for shift in (10.0, 20.0, 30.0):
        operator.types(f"G52 X{shift} Z0", shift_x=shift, shift_z=0.0)
    known = operator.knows()
    assert known.typed_in(1) == ((30.0, 0.0, 0.0), (20.0, 0.0, 0.0), (10.0, 0.0, 0.0))
    assert (known.unclear_shift, operator.is_open(1, Z)) == (NONE, True)
    # Dieselbe noch einmal braucht keinen neuen Platz.
    operator.types("G52 X20", shift_x=20.0)
    typed = ((20.0, 0.0, 0.0), (30.0, 0.0, 0.0), (10.0, 0.0, 0.0))
    assert operator.knows().typed_in(1) == typed
    # Und die, mit der er den Nullpunkt gesehen hat, auch nicht.
    operator.types("G92.1", shift_x=0.0)
    assert operator.knows().typed_in(1) == typed


def test_the_shift_he_has_seen_stays_one_even_if_he_names_the_number(operator: Operator) -> None:
    """# SAFETY: Ob er sie zu seiner Zahl dazurechnet, weiß niemand. Hatte er inzwischen auch für
    ein anderes System eine eingegeben, riet der Dialog nur noch zu der."""
    operator.types("G52 X30 Y15", shift_x=30.0, shift_y=15.0)
    operator.starts(*SHIFTS)
    operator.types("G52 Y-5", shift_y=-5.0)
    operator.types("G10 L2 P1 X150", origin_x=150.0)
    known = operator.knows()
    assert known.shift_in(1) == (0.0, 15.0, 0.0)
    assert known.typed_in(1) == ((30.0, 15.0, 0.0), (30.0, -5.0, 0.0))
    assert (operator.is_open(1), operator.is_open(2)) == (True, True)


def test_a_number_for_a_zero_he_knows_without_a_shift_is_no_question(operator: Operator) -> None:
    operator.types("G10 L2 P1 X150", origin_x=150.0)
    assert (operator.is_open(1), operator.may_mean(1)) == (False, {150.0})


def _chooses(operator: Operator) -> None:
    operator.types("G54")


def _names_a_number(operator: Operator) -> None:
    operator.types("G10 L2 P3 X5")


def _names_a_place(operator: Operator) -> None:
    operator.types("G28.1")


def _zeroes(operator: Operator) -> None:
    operator.zeroes(Y)


def _starts(operator: Operator) -> None:
    operator.starts(use=IN_G55)


def _starts_blindly(operator: Operator) -> None:
    operator.starts_blindly()


def _starts_in_vain(operator: Operator) -> None:
    operator.sends_a_start()


def _switches_off(operator: Operator) -> None:
    operator.memory.recall(None)


@pytest.mark.parametrize(
    "does",
    [
        *(_chooses, _names_a_number, _names_a_place, _zeroes, _starts, _starts_blindly),
        *(_starts_in_vain, _switches_off),
    ],
)
@pytest.mark.parametrize("takes_it_back", [False, True])
def test_only_who_sees_the_zero_again_is_done(
    operator: Operator, does: Callable[[Operator], None], takes_it_back: bool
) -> None:
    """# SAFETY: Was er sonst auch tut, X von G54 hat er dabei nicht gesehen."""
    operator.types("G52 X60", shift_x=60.0)
    if takes_it_back:
        operator.types("G92.1", shift_x=0.0)
    does(operator)
    assert (operator.is_open(1), 70.0 in operator.may_mean(1)) == (True, True)


def test_after_a_line_cut_off_his_own_shift_still_counts(operator: Operator) -> None:
    """# SAFETY: „G52 X60“, dann misst er, und „G92.1“ läuft erst beim zweiten Mal zu Ende."""
    operator.types("G52 X60", shift_x=60.0)
    operator.types("G92 Y0", shift_y=17.0)
    operator.begins_to_type("G4 P1 G92.1")
    known = operator.types("G92.1", shift_x=0.0, shift_y=0.0)
    assert (operator.may_mean(1), known.unclear_shift) == ({10.0, 70.0}, NONE)


def test_a_line_cut_off_counts_as_well(operator: Operator) -> None:
    """# SAFETY: „G52 X60“ lief nicht zu Ende. Er wählt G55 und nimmt dort alles zurück. Was gilt,
    ist jetzt klar. Ob er in G54 noch mit den 60 mm rechnet, ist so offen wie vorher."""
    operator.begins_to_type("G52 X60")
    operator.types("G55", system=2.0)
    assert operator.types("G92.1").unclear_shift == NONE
    assert (operator.is_open(1), operator.is_open(1, Y)) == (True, False)


def test_with_g52_he_counts_from_the_zero_point_he_knows(operator: Operator) -> None:
    """# SAFETY: Ein Programm hat G54 um 45 mm verstellt, und „G52 X60“ zählt von dort aus. Er weiß
    es nicht und rechnet mit seinem alten Nullpunkt (B-146)."""
    operator.leaves(origin_x=55.0)
    operator.types("G52 X60", shift_x=60.0)
    assert operator.may_mean(1) == {10.0, 70.0}
    operator.types("G52 X-5", shift_x=-5.0)
    assert operator.may_mean(1) == {10.0, 70.0, 5.0}


def test_each_vice_keeps_its_own_shift(operator: Operator) -> None:
    """Wechselt er zwischen beiden, kostet jede eingegebene eine Frage, auch die richtige. Für
    welchen er sie eingibt, weiß niemand."""
    for system, amount, use in ((1, 60.0, INHERITED), (2, -20.0, IN_G55)):
        operator.types(f"G52 X{amount}", shift_x=amount)
        operator.starts(*SHIFTS, use=use)
        assert operator.may_mean(system) == {operator.now.zero_of(system)[X]}
    operator.types("G52 X60", shift_x=60.0)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({70.0, -10.0}, {-20.0, 60.0})
    operator.starts(*SHIFTS)
    assert (operator.may_mean(1), operator.may_mean(2)) == ({70.0}, {-20.0, 60.0})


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


def test_zeroing_in_mdi_does_not_make_a_foreign_shift_his_own(operator: Operator) -> None:
    """# SAFETY: Ein Programm hat 60 mm stehen lassen, und er nullt mit „G10 L20“. Die Null liegt
    dann richtig, aber von den 60 mm weiß er nichts. Sonst nähme sie der Knopf später nicht mehr
    zurück, und der Dialog sagte nicht, dass sie von einem Programm sind."""
    operator.leaves(shift_x=60.0)
    known = operator.types("G10 L20 P1 X0", origin_x=-20.0)
    assert known.points[shift_number(X)] == 0.0
    assert (known.shift_in(1), known.unclear) == ((60.0, 0.0, 0.0), NONE)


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
    assert (operator.may_mean(1), known.belief[suspended_number(X)]) == ({10.0}, 0.0)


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
    # Dieselbe Zahl noch einmal ändert daran nichts, und auch nicht, dass er sie zurücknimmt.
    operator.types("G10 L2 P1 X150")
    assert operator.may_mean(1) == {150.0, 180.0}
    operator.types("G92.1", shift_x=0.0)
    assert operator.may_mean(1) == {150.0, 180.0}
    operator.zeroes(X, origin_x=33.0)
    assert operator.may_mean(1) == {33.0}


def test_a_number_he_names_after_taking_the_shift_back(operator: Operator) -> None:
    """# SAFETY: Mit „G52 X30“ hat er gearbeitet und es zurückgenommen. Ob er zur neuen Zahl noch 30
    dazurechnet, weiß niemand."""
    operator.types("G52 X30", shift_x=30.0)
    operator.starts(*SHIFTS)
    operator.types("G92.1", shift_x=0.0)
    operator.types("G10 L2 P1 X150", origin_x=150.0)
    assert operator.may_mean(1) == {150.0, 180.0}


def test_a_rotated_system_turns_the_shift_as_well(operator: Operator) -> None:
    operator.types("G10 L2 P1 R90", rotation=90.0)
    known = operator.types("G52 X60", shift_x=60.0)
    # Gedreht zeigt X nach Y.
    assert replace(known, typed_since=NONE, shifts=dict.fromkeys(numbers_of(1)[:1], 60.0)).belief[
        ORIGIN_Y
    ] == pytest.approx(60.0)
    assert (operator.is_open(1), operator.knows().unclear) == (True, NONE)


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


def test_turning_one_system_leaves_the_shifted_zero_of_another_alone(operator: Operator) -> None:
    """Verschoben kennt er nur die Null in G54. In G55 wandert beim Drehen nichts."""
    operator.types("G52 X60", shift_x=60.0)
    operator.starts(*SHIFTS)
    operator.types("G92.1", shift_x=0.0)
    operator.starts(*SHIFTS, use=IN_G55)
    assert operator.types("G10 L2 P2 R15", g55_rotation=15.0).unclear == NONE
    assert operator.types("G10 L2 P1 R15", rotation=15.0).unclear == {ORIGIN_X, ORIGIN_Y}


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


def test_a_shift_that_is_still_in_force_after_a_restart_is_one_question(operator: Operator) -> None:
    """# SAFETY: Er hat sie gesehen und bestätigt. Heute gilt sie noch, und an anderen Steuerungen
    endet G52 mit dem Ausschalten. In den Achsen, die sie nicht verschiebt, ist alles wie gestern,
    und auch, wenn er sie gestern zurückgenommen hat."""
    operator.types("G52 X60", shift_x=60.0)
    for use in (INHERITED, IN_G55):
        operator.starts(*SHIFTS, use=use)
    operator.memory.recall(None)
    assert [operator.is_open(system) for system in (1, 2, 3)] == [True, True, True]
    assert (operator.is_open(1, Y), operator.may_mean(1)) == (False, {70.0})
    operator.starts(*SHIFTS)
    operator.types("G92.1", shift_x=0.0)
    before = operator.starts(*SHIFTS)
    operator.memory.recall(None)
    assert operator.knows() == before


def test_after_a_restart_a_shift_is_a_question_in_every_system(operator: Operator) -> None:
    """# SAFETY: Er kennt sie aus dem Dialog zu G54, und dort hieß es: in jedem Koordinatensystem.
    Heute denkt er vielleicht, sie sei mit dem Ausschalten vorbei."""
    operator.leaves(shift_x=60.0)
    operator.starts(*SHIFTS)
    assert not operator.is_open(2)
    operator.memory.recall(None)
    assert operator.is_open(1) and operator.is_open(2)
    # Hat er unter einer genullt, von der ihm noch niemand etwas sagte, ist es dasselbe.
    another = Operator()
    another.leaves(shift_x=60.0)
    assert another.types("G10 L20 P1 X0", origin_x=7.0).shift_in(1)[X] == 60.0
    assert not another.is_open(1)
    another.memory.recall(None)
    assert (another.is_open(1), another.is_open(2)) == (True, False)


def test_after_a_restart_all_three_axes_count_anew(operator: Operator) -> None:
    """X und Y hat er gestern genullt. Heute nur Z: Vielleicht glaubt er noch an ein anderes."""
    operator.leaves(system=2.0)
    operator.zeroes(X, g55_x=1.0)
    operator.zeroes(Y)
    operator.sends_a_start()  # Und der scheitert.
    operator.memory.recall(None)
    assert operator.zeroes(Z, g55_z=1.0).points.system == 1
