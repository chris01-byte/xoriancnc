"""Welche Nullpunkte der Bediener kennt, und was seither daran anders ist."""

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
    SYSTEM,
    Act,
    Confirmed,
    Doubt,
    Known,
    LastingShift,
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
ORIGIN_X, ORIGIN_Y, ORIGIN_Z = numbers_of(1)[:3]
G55_X = origin_number(2, X)
G28_Z = fixed_place_number(28, Z)
EVERYWHERE = frozenset(origin_number(system, axis) for system in range(1, 10) for axis in (X, Y, Z))
INHERITED = SystemUse(1, 1, is_chosen=False)
IN_G55 = SystemUse(2, 1, is_chosen=True)
PASSES_BY = SystemUse(1, 1, is_chosen=False, cuts=False)
"""Es fährt in G54 nur hoch oder parkt dort."""

_NAMES = {
    "system": SYSTEM,
    "shift_x": shift_number(X),
    "shift_y": shift_number(Y),
    "shift_z": shift_number(Z),
    "suspended_x": suspended_number(X),
    "origin_x": ORIGIN_X,
    "origin_y": ORIGIN_Y,
    "origin_z": ORIGIN_Z,
    "g55_x": G55_X,
    "g55_z": origin_number(2, Z),
    "rotation": rotation_number(1),
    "g55_rotation": rotation_number(2),
    "g28_z": G28_Z,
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
        self.now = self.now.taking(map(_NAMES.__getitem__, changes), _with(**changes))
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

    def zeroes(self, *axes: int, **changes: float) -> Known:
        """Drücke „auf 0 setzen“, für jede Achse einmal."""
        system = self.now.system
        for axis in axes:
            act = Act(system, places=frozenset({origin_number(system, axis)}))
            self.memory.begins(act, self.now, NONE, self.finished)
            self.leaves(**changes)
            self.memory.done()
        return self.knows()

    def chooses(self, system: int) -> Known:
        """Wähle ein Koordinatensystem mit seinem Knopf."""
        self.memory.begins(Act(system, chooses_system=True), self.now, NONE, self.finished)
        self.leaves(system=float(system))
        self.memory.done()
        return self.knows()

    def knows(self) -> Known:
        return self.memory.look(self.now, self.finished)

    def may_start(self, *uses: SystemUse) -> bool:
        """Darf ein Programm, das überall in diesen Systemen fährt, ohne eine Frage starten?"""
        here = self.now.without_shift
        return all(
            abs(here[real] - belief[mine]) < 0.001
            for belief in self.knows().beliefs
            for use in uses or (INHERITED,)
            for real, mine in zip(
                numbers_of(use.system if use.is_chosen else here.system),
                numbers_of(use.system if use.is_chosen else belief.system),
                strict=True,
            )
        )

    def starts(
        self,
        *asked: int,
        use: SystemUse | tuple[SystemUse, ...] = INHERITED,
        lasting: LastingShift | None = None,
    ) -> Known:
        """Prüfe, bestätige alles, was gefragt ist, und starte. Das Programm läuft zu Ende."""
        self.sends_a_start(*asked, use=use, lasting=lasting)
        self.finished = f"run {self.runs}"
        return self.knows()

    def sends_a_start(
        self,
        *asked: int,
        use: SystemUse | tuple[SystemUse, ...] = INHERITED,
        lasting: LastingShift | None = None,
    ) -> Known:
        """Starte. Das Programm läuft los, und mehr weiß noch niemand. So bleibt es, wenn er es
        danach stoppt."""
        known, uses = self.knows(), use if isinstance(use, tuple) else (use,)
        started = Confirmed(
            known.confirming(self.now, asked, uses).after_shift(lasting),
            known.having_read(self.now, asked).after_shift(lasting),
        )
        self.memory.program_begins(started)
        self.runs += 1
        self.memory.accepted(f"run {self.runs}")
        assert self.memory.known == started.until_then
        return self.knows()

    def starts_blindly(self) -> Known:
        """Starte ein Programm, das keine Vorschau hat."""
        read = self.knows().having_read(self.now)
        self.memory.program_begins(Confirmed(read, read))
        self.memory.accepted("blind")
        self.finished = "blind"
        return self.knows()


@pytest.fixture
def operator() -> Operator:
    """Er hat G54 in X auf 10 gesetzt, und dann lief ein Programm los."""
    operator = Operator()
    operator.zeroes(X, origin_x=10.0)
    operator.starts()
    return operator


# ---- Was LinuxCNC aufschreibt --------------------------------------------------------------------


def test_the_numbers_are_those_of_linuxcnc() -> None:
    """Laut Handbuch: G28 ab 5161, G30 ab 5181, G54 ab 5221, G59.3 ab 5381, Drehung neun weiter."""
    assert numbers_of(1) == (5221, 5222, 5223, 5230)
    assert numbers_of(9) == (5381, 5382, 5383, 5390)
    assert [shift_number(axis) for axis in (X, Y, Z)] == [5211, 5212, 5213]
    assert (fixed_place_number(28, Z), fixed_place_number(30, X)) == (5163, 5181)
    assert len(set(NUMBERS)) == len(NUMBERS) == 6 + 3 + 1 + 9 * 4 + 3


def test_a_suspended_shift_is_told_from_one_in_force() -> None:
    """Nach ``G92.2`` hebt LinuxCNC die Werte für ``G92.3`` auf, aber es fährt nicht mit ihnen."""
    stored = b"5163\t-4.0\n5210\t%s\n5211\t60.0\n5220\t2.0\n5221\t7.0\n5422\t1.0\n"
    suspended, counting = (ZeroPoints.read(stored % counts) for counts in (b"0.0", b"1.0"))
    assert (suspended.shift, suspended.suspended_shift) == ((0.0,) * 3, (60.0, 0.0, 0.0))
    assert (counting.shift, counting.suspended_shift) == ((60.0, 0.0, 0.0), (0.0,) * 3)
    assert (counting.system, counting[ORIGIN_X], counting[5163]) == (2, 7.0, -4.0)
    # Nach „G92.1“ ist beides weg und alles andere wie zuvor.
    for points in (suspended, counting):
        assert points.is_shifted and not points.without_shift.is_shifted
        assert points.without_shift == _with(g28_z=-4.0, system=2.0, origin_x=7.0)
    assert not _with(origin_x=5.0, shift_x=0.0005).is_shifted


def test_the_status_knows_better_than_the_file() -> None:
    offsets = Offsets(2, (1.0, 2.0, 3.0), 30.0, (4.0, 5.0, 6.0))
    points = _with(origin_x=9.0).with_offsets(offsets)
    assert [points[number] for number in numbers_of(2)] == [1.0, 2.0, 3.0, 30.0]
    assert points.shift == (4.0, 5.0, 6.0)
    assert (points.system, points[ORIGIN_X]) == (2, 9.0)


def test_zero_is_the_sum_of_origin_and_shift() -> None:
    """So rechnet LinuxCNC: Die Drehung dreht auch die Verschiebung."""
    points = _with(origin_x=10.0, origin_y=20.0, shift_x=5.0, shift_z=-3.0, rotation=90.0)
    assert points.zero_of(1) == pytest.approx((10.0, 25.0, -3.0))
    assert points.zero_of(2) == pytest.approx((5.0, 0.0, -3.0))


def test_the_parameter_file_says_the_same() -> None:
    """Der Vorschau genügt das, um das Programm von einem anderen Stand aus zu lesen."""
    written = _with(origin_x=1.5, shift_y=2.0, system=2.0).written_into(b"5221\t9.0\n5399\t7.0\n")
    assert b"5399\t7.0\n" in written and b"5210\t1.000000\n" in written
    assert ZeroPoints.read(written) == _with(origin_x=1.5, shift_y=2.0, system=2.0)
    suspended = _with(suspended_x=3.0)
    assert ZeroPoints.read(suspended.written_into(b"")) == suspended


# ---- Die Notiz -----------------------------------------------------------------------------------


@pytest.mark.parametrize("content", [b"", b"5221\t1.0\n", b"20010\t1.0\n"])
def test_half_a_note_is_no_note(content: bytes) -> None:
    assert Known.from_text(content) is None


@pytest.mark.parametrize(
    "places",
    [
        *((3, 4, 5, 6), (2.5, 3, 4, 5, 6, 7), (2.5, 2.6, 3, 4, 5, 6, 7), (10, 11, 12, 13)),
        # So schrieb es die Fassung davor, mit Verschiebungen, die als gesehen galten.
        (20, 23, 24, 25, 26),
    ],
)
def test_a_note_of_an_older_version_does_not_count(places: tuple[float, ...]) -> None:
    """# SAFETY: Dieselben Nummern hießen dort etwas anderes. Was ein Programm verstellt hat, zählte
    als gesehen."""
    numbers = [*NUMBERS, 5210, 20_010, *range(20_021, 20_030)]
    numbers += [round(place * 10_000) + n for place in places for n in sorted(EVERYWHERE)]
    note = b"".join(b"%d\t1.000000\n" % number for number in sorted(numbers))
    assert Known.from_text(note) is None


def test_the_note_survives_as_a_whole() -> None:
    last = origin_number(9, Z)
    known = Known(
        _with(system=2.0, rotation=60.0, g28_z=-4.0, origin_x=1.25),
        last_system=3,
        zeroed=frozenset({1, 3, 9}),
        maybe_in=frozenset({4, 9}),
        unclear=frozenset({ORIGIN_X}),
        doubted=frozenset({5243, G28_Z}),
        maybe_shifted=frozenset({G55_X, last}),
        shifts={2: ((3.0, 0.0, 7.5),), 9: ((3.0, 0.0, 7.5), (4.0, 0.0, 0.0), (5.0, 0.0, 0.0))},
    )
    assert Known.from_text(known.as_text()) == known
    ends = Known(_with(), unclear=frozenset({last}), doubted=frozenset({ORIGIN_X}))
    assert Known.from_text(ends.as_text()) == ends
    # Fehlt nur die letzte Zeile, ist es keiner mehr.
    assert Known.from_text(known.as_text().rsplit(b"\n", 2)[0]) is None


def test_two_unclear_zero_points_are_not_right_together() -> None:
    """# SAFETY: Ein Programm nullt mit G92 in G54 und fährt dann in G55. Wo das ist, hängt nur am
    Abstand der beiden, und den kennt auch niemand."""
    known = Known(_with(origin_x=5.0, g55_x=9.0), unclear=frozenset({ORIGIN_X, G55_X}))
    # Auch wenn an einem davon zwei Vermerke hängen.
    for each in (known, replace(known, maybe_shifted=frozenset({ORIGIN_X}))):
        (belief,) = each.beliefs
        assert abs(belief[G55_X] - belief[ORIGIN_X] - 4.0) > 1000.0


def test_a_shift_is_never_part_of_it() -> None:
    """# SAFETY: Programme starten nur ohne. Stünde sie in der Notiz, zählte sie als bekannt."""
    points = _with(origin_x=5.0, shift_x=60.0, suspended_x=3.0)
    assert Known(points).points == _with(origin_x=5.0)
    assert Known(points).beliefs == (_with(origin_x=5.0),)
    # Und worum es bei einer eingegebenen ging, steht dort nur, solange er danach gefragt wird.
    shifts = {1: ((60.0, 0.0, 0.0),), 2: ((60.0, 0.0, 0.0),)}
    assert Known(points, maybe_shifted=frozenset({G55_X}), shifts=shifts).shifts == {2: shifts[2]}


def test_the_first_look_ever_trusts_the_zero_points_only() -> None:
    """# SAFETY: Ob eine Drehung Absicht ist, weiß dann niemand."""
    memory = ZeroPointMemory()
    memory.recall(None, is_first_time=True)
    assert memory.known is None
    now = _with(system=2.0, shift_x=60.0, rotation=5.0, origin_x=10.0, g28_z=-1.0, suspended_x=1.0)
    memory.follow(now)
    # Auch wenn noch niemand etwas gesetzt oder geprüft hat, steht es ab jetzt in der Notiz.
    assert memory.known == Known(_with(origin_x=10.0, g28_z=-1.0))


def test_without_a_note_nobody_knows_what_a_program_has_moved() -> None:
    """# SAFETY: Ein Programm hat G54 verstellt, und niemand hat danach gefragt. Dann kommt ein
    Update, das sich etwas Neues merkt, und die alte Notiz zählt nicht mehr. Der Service hielt alles
    für bekannt, und das nächste Programm bohrte 45 mm daneben (B-164)."""
    memory = ZeroPointMemory()
    memory.recall(None)
    now = _with(origin_x=55.0, shift_x=60.0, g28_z=-1.0)
    known = memory.look(now)
    assert known.unclear == known.maybe_shifted == EVERYWHERE and known.shifts == {}
    assert known.points == _with(origin_x=55.0, g28_z=-1.0)
    # Bestätigt er ein Programm, kennt er wieder, was es fräst.
    learned = known.confirming(now, (*SHIFTS, *numbers_of(1)), (INHERITED,))
    assert learned.unclear == learned.maybe_shifted == EVERYWHERE - {*numbers_of(1)}


# ---- Die Knöpfe ----------------------------------------------------------------------------------


def test_what_he_zeroes_with_a_button_he_knows(operator: Operator) -> None:
    """Sonst fragte der Startdialog nach jedem neu gesetzten Nullpunkt."""
    assert operator.zeroes(X, origin_x=33.0).points[ORIGIN_X] == 33.0
    assert operator.zeroes(Z, origin_z=-5.0).points[ORIGIN_Z] == -5.0
    assert operator.may_start()


def test_a_number_that_comes_only_after_the_answer_is_still_his(operator: Operator) -> None:
    """Der Status, in dem der Service nachsieht, ist manchmal noch von davor. Sonst gälte die Zahl,
    die danach kommt, als Werk eines Programms."""
    operator.memory.begins(Act(1, places=frozenset({ORIGIN_X})), operator.now, NONE)
    operator.memory.done()
    assert operator.knows().points[ORIGIN_X] == 10.0
    operator.leaves(origin_x=20.0)
    assert operator.knows().points[ORIGIN_X] == 20.0 and operator.may_start()


def test_it_is_known_at_once(operator: Operator) -> None:
    """Schaltet er gleich danach den Rechner aus, muss es schon auf der Platte sein."""
    operator.memory.begins(Act(1, places=frozenset({ORIGIN_X})), operator.now, NONE)
    operator.now = _with(origin_x=20.0)
    assert operator.memory.is_behind
    operator.memory.done()
    assert operator.memory.is_behind
    operator.memory.follow(operator.now)
    assert not operator.memory.is_behind
    known = operator.memory.known
    assert known is not None and (known.points[ORIGIN_X], known.unclear) == (20.0, NONE)


def test_a_button_counts_even_if_nothing_changes(operator: Operator) -> None:
    """Hat das Programm denselben Wert hinterlassen, war es trotzdem der Bediener."""
    operator.leaves(origin_x=45.0)
    assert not operator.may_start()
    operator.zeroes(X)
    assert operator.may_start()


def test_a_button_does_not_end_what_somebody_has_typed(operator: Operator) -> None:
    """# SAFETY: „G52 X60“ für das zweite Teil, und dann nullt er das erste mit den Knöpfen. Er
    denkt, die 60 mm kämen noch dazu, und bohrte im ersten (B-171)."""
    operator.types("G52 X60", shift_x=60.0)
    known = operator.zeroes(X, shift_x=0.0, origin_x=70.0)
    assert known.points[ORIGIN_X] == 70.0
    assert known.maybe_shifted == EVERYWHERE and known.shifts[1] == ((60.0, 0.0, 0.0),)


def test_who_zeroes_after_the_dialog_has_told_him_knows(operator: Operator) -> None:
    """Der Dialog sagt, dass Programme ohne die Verschiebung fahren, und rät, neu zu nullen. Wer das
    tut, bekäme sonst dieselbe Frage noch einmal."""
    operator.types("G92 X0 Z0", shift_x=60.0)
    operator.memory.tells_about_shifts(operator.now)
    operator.types("G92.1", shift_x=0.0)
    known = operator.zeroes(X, Z, origin_x=70.0)
    # Y hat er vergessen, und in G55 hat er nichts gesetzt.
    assert known.maybe_shifted == EVERYWHERE - {ORIGIN_X, ORIGIN_Z}
    # Gibt er danach noch eine ein, ist wieder alles offen, und einmal gestartet ist es vorbei.
    for does in (lambda: operator.types("G52 X5"), lambda: operator.starts()):
        operator.memory.tells_about_shifts(operator.now)
        does()
        assert ORIGIN_X in operator.zeroes(X).maybe_shifted


@pytest.mark.parametrize("answer", ["failed", "none"])
def test_a_button_that_fails_halfway_leaves_doubt(operator: Operator, answer: str) -> None:
    """# SAFETY: Er nimmt zuerst eine Verschiebung zurück und setzt dann erst die Null. Dazwischen
    ging die Maschine aus."""
    operator.leaves(shift_x=60.0)
    operator.memory.begins(Act(1, places=frozenset({ORIGIN_X})), operator.now, NONE)
    if answer == "failed":
        operator.memory.failed()
        assert operator.knows().unclear == NONE  # Bis hier hat sich nichts geändert.
    operator.leaves(shift_x=0.0)
    assert operator.knows().unclear == {ORIGIN_X} and not operator.may_start()
    # Noch einmal gedrückt ist es gut.
    assert operator.zeroes(X, origin_x=7.0).unclear == NONE and operator.may_start()


@pytest.mark.parametrize(("axis", "is_unclear"), [(X, True), (Y, True), (Z, False)])
def test_a_zero_point_set_in_an_unknown_rotation_is_unclear(
    operator: Operator, axis: int, is_unclear: bool
) -> None:
    """# SAFETY: ``G10 L20`` rechnet damit. Ist sie weg, liegt der neue Nullpunkt daneben."""
    operator.leaves(rotation=15.0)
    known = operator.zeroes(axis, origin_x=11.0, origin_y=12.0, origin_z=13.0)
    assert (origin_number(1, axis) in known.unclear) is is_unclear
    # Dass ein anderes System gedreht ist, macht nichts.
    operator.leaves(rotation=0.0, g55_rotation=15.0)
    assert operator.zeroes(X, Y, Z).unclear == NONE


def test_in_a_rotated_system_only_the_axis_he_zeroes_is_set(operator: Operator) -> None:
    """# SAFETY: Ein bestätigtes Programm hat G54 gedreht, dann verstellt ein anderes beide Achsen.
    „X auf 0“ ändert in LinuxCNC beide Zahlen, richtig ist danach nur die gedrehte X-Achse."""
    operator.leaves(origin_x=0.0, rotation=90.0)
    operator.starts(*numbers_of(1))
    assert operator.may_start()
    operator.leaves(origin_x=5.0, origin_y=7.0)
    known = operator.zeroes(X, origin_x=5.0, origin_y=20.0)
    # Gedreht um 90° zeigt X in der Maschine nach Y.
    assert known.points[ORIGIN_X] == pytest.approx(0.0)
    assert known.points[ORIGIN_Y] == pytest.approx(20.0)
    assert not operator.may_start()


# ---- Eine getippte Zeile -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "changes"),
    [
        ("G52 X60", {"shift_x": 60.0}),
        ("G92 X0", {"shift_x": 25.0}),
        # Auch wenn sie nichts ändert oder ihr nichts anzusehen ist (B-166).
        ("G52 X60", {}),
        ("M98 P100", {}),
        ("G92.3", {}),
    ],
)
def test_every_typed_shift_is_a_question_in_every_system(
    operator: Operator, line: str, changes: dict[str, float]
) -> None:
    """# SAFETY: Sie gilt überall, und er denkt an eines, vielleicht nicht einmal an das, das gerade
    gilt. Als sie nur für das zählte, bohrte ein Programm in G54 60 mm daneben (B-159)."""
    assert operator.may_start()
    known = operator.types(line, **changes)
    assert known.maybe_shifted == EVERYWHERE
    # Nimmt er sie gleich wieder zurück, bleibt es so: Er räumt mit „G92.1“ vielleicht „ein altes
    # G92“ auf und weiß nicht, dass auch sein G52 weg ist (B-165).
    operator.types("G92.1", shift_x=0.0)
    for use in (INHERITED, IN_G55):
        assert not operator.may_start(use)
        operator.starts(*SHIFTS, use=use)
        assert operator.may_start(use)


@pytest.mark.parametrize(
    ("line", "changes"),
    [
        # Er denkt, die neue Zeile ersetze die alte ganz. Sie nennt aber nur X (B-170).
        ("G52 X0", {}),
        ("G92.1", {"shift_y": 0.0}),
        ("G92.2", {"shift_y": 0.0}),
        ("G52 X0 Y0 Z0", {"shift_y": 0.0}),
    ],
)
def test_who_takes_one_back_may_expect_something_else_as_well(
    operator: Operator, line: str, changes: dict[str, float]
) -> None:
    """# SAFETY: Auch, wenn ein Programm sie gesetzt hat. Es nullt mit „G92 X0 Y0 Z0“, danach räumt
    er „ein altes G52“ auf, und gebohrt wird am alten Nullpunkt, 50 mm daneben (B-172)."""
    operator.leaves(shift_y=30.0)
    known = operator.types(line, **changes)
    assert known.maybe_shifted == EVERYWHERE and known.shifts[1] == ((0.0, 30.0, 0.0),)
    assert not operator.may_start()


@pytest.mark.parametrize("line", ["G92.1", "G52 X0 Y0 Z0"])
def test_who_takes_back_the_one_the_dialog_has_just_named_is_not_asked(
    operator: Operator, line: str
) -> None:
    """Der Dialog nennt sie und rät zu „G92.1“. Eine Frage danach wäre eine zu viel."""
    operator.leaves(shift_y=30.0)
    operator.memory.tells_about_shifts(operator.now)
    operator.types("G0 X5")
    assert operator.types(line, shift_y=0.0).maybe_shifted == NONE and operator.may_start()


def test_only_that_very_one_counts_as_named(operator: Operator) -> None:
    """# SAFETY: Danach kam noch etwas anderes dazu, oder es blieb etwas übrig."""
    operator.leaves(shift_y=30.0)
    operator.memory.tells_about_shifts(operator.now)
    # Nicht alles ist weg.
    assert operator.types("G52 X0").maybe_shifted == EVERYWHERE
    # Ein Programm hat inzwischen eine andere stehen lassen.
    operator.starts(*SHIFTS)
    operator.memory.tells_about_shifts(operator.now)
    operator.leaves(shift_y=0.0, shift_z=-4.0)
    assert operator.types("G92.1", shift_z=0.0).shifts[2][0] == (0.0, 0.0, -4.0)
    assert ORIGIN_X in operator.knows().maybe_shifted
    # Oder er hat seither gestartet, und Stunden später gilt zufällig wieder dieselbe.
    operator.leaves(shift_y=30.0)
    operator.memory.tells_about_shifts(operator.now)
    operator.starts(*SHIFTS)
    operator.starts(*SHIFTS)
    assert operator.types("G92.1", shift_y=0.0).maybe_shifted == EVERYWHERE


def test_who_has_typed_one_is_asked_even_after_the_dialog_named_it(operator: Operator) -> None:
    """# SAFETY: Er hat mit „G92 X0“ genullt. Der Dialog sagt, er solle sie zurücknehmen und mit den
    Knöpfen nullen. Das Zweite vergisst er, und das Programm führe zum alten Nullpunkt."""
    operator.types("G92 X0", shift_x=45.0)
    operator.memory.tells_about_shifts(operator.now)
    known = operator.types("G92.1", shift_x=0.0)
    assert known.maybe_shifted == EVERYWHERE and known.shifts[1] == ((45.0, 0.0, 0.0),)


def test_who_cleans_up_where_there_is_nothing_is_not_asked(operator: Operator) -> None:
    """Er tippt es nur zur Sicherheit. Danach ist alles, wie er es kennt."""
    for line in ("G92.1", "G52 X0 Y0 Z0", "G92.2", "G0 X5", "G55", "G54"):
        assert operator.types(line, system=2.0 if line == "G55" else 1.0).maybe_shifted == NONE
    assert operator.may_start()
    # Ausgesetzt gibt es eine.
    operator.leaves(suspended_x=5.0)
    assert operator.types("G92.1", suspended_x=0.0).shifts[1] == ((5.0, 0.0, 0.0),)


def test_the_dialog_can_name_the_last_ones(operator: Operator) -> None:
    """Dass „G52 Z-1“ das „G92 Z0“ davor ersetzt hat, muss es auch sagen (B-174)."""
    operator.types("G92 Z0", shift_z=5.0)
    operator.types("G52 Z-1", shift_z=-1.0)
    assert operator.knows().shifts[2] == ((0.0, 0.0, -1.0), (0.0, 0.0, 5.0))
    # Mehr als drei merkt sich niemand. Gefragt wird trotzdem.
    for x in (1.0, 2.0, 1.0, 3.0):
        operator.types(f"G52 X{x}", shift_x=x, shift_z=0.0)
    assert [shift[X] for shift in operator.knows().shifts[1]] == [3.0, 1.0, 2.0]
    # In G54 ist es nach einem Programm erledigt, in G55 nicht.
    operator.starts(*SHIFTS)
    assert set(operator.knows().shifts) == {*range(2, 10)}


@pytest.mark.parametrize(
    ("line", "changes", "doubted"),
    [
        # „0,2 zurück“ heißt das an anderen Steuerungen. LinuxCNC setzt X auf -0,2 (B-173).
        ("G91 G10 L2 P1 X-0.2", {"origin_x": -0.2}, {ORIGIN_X}),
        # Dort ist „P0“ der Versatz für alle Systeme.
        ("G10 L2 P0 X60", {"origin_x": 60.0}, {5201 + 20 * system for system in range(1, 10)}),
        # Und „L20 P1“ das erste von 48 weiteren.
        ("G10 L20 P1 X0", {"origin_x": 7.0}, {ORIGIN_X}),
        # Manche schreiben immer dieselbe Nummer und meinen das System, das gilt, hier G54 (B-180).
        (
            "G10 L20 P2 X1 Z2",
            {"g55_x": 1.0, "g55_z": 2.0},
            {ORIGIN_X, ORIGIN_Z, G55_X, origin_number(2, Z)},
        ),
        ("G10 L2 P2 R15", {}, {ORIGIN_X, ORIGIN_Y, G55_X, origin_number(2, Y)}),
        # Auch wenn sich keine Zahl ändert.
        ("G91 G10 L2 P1 X10", {}, {ORIGIN_X}),
        ("G10 L2 P1 R0", {}, {ORIGIN_X, ORIGIN_Y}),
        ("G10 L2 P1 R15", {"rotation": 15.0}, {ORIGIN_X, ORIGIN_Y}),
    ],
)
def test_every_typed_zero_point_is_a_question(
    operator: Operator, line: str, changes: dict[str, float], doubted: set[int]
) -> None:
    """# SAFETY: Gesehen hat er davon nichts. Getippt zählte es trotzdem als bekannt (B-173)."""
    known = operator.types(line, **changes)
    assert (known.doubted, known.maybe_shifted, known.points[ORIGIN_X]) == (doubted, NONE, 10.0)
    use = IN_G55 if ORIGIN_X not in doubted else INHERITED
    assert not operator.may_start(use)
    operator.starts(*numbers_of(use.system), use=use)
    assert operator.may_start(use)


def test_in_a_rotated_system_one_number_moves_both_axes(operator: Operator) -> None:
    """# SAFETY: „G10 L2 P1 X161“ verschiebt dort auch die gedrehte Y-Achse (B-149)."""
    operator.leaves(rotation=15.0)
    operator.starts(*numbers_of(1))
    assert operator.types("G10 L2 P1 X161", origin_x=161.0).doubted == {ORIGIN_X, ORIGIN_Y}
    # Ebenso, wenn es für ihn gedreht ist und wirklich nicht mehr.
    operator.starts(*numbers_of(1))
    operator.leaves(rotation=0.0)
    assert operator.types("G10 L2 P1 X5", origin_x=5.0).doubted == {ORIGIN_X, ORIGIN_Y}


def test_who_zeroes_with_a_button_after_that_knows_it(operator: Operator) -> None:
    """So rät es der Dialog: „G10 L2 P1 R0“ nimmt die Drehung zurück, dann X und Y neu setzen."""
    operator.leaves(rotation=15.0)
    operator.types("G10 L2 P1 R0", rotation=0.0)
    assert not operator.may_start()
    assert operator.zeroes(X, Y, origin_x=1.0, origin_y=2.0).doubted == NONE
    assert operator.may_start()


@pytest.mark.parametrize(
    ("line", "wrong_axes", "unclear"),
    [
        ("G10 L20 P1 Z0", {Z}, {ORIGIN_Z}),
        ("G10 L20 P1 X0 Z0", {X}, {ORIGIN_X}),
        ("G10 L20 P1 Z0", {X, Y}, NONE),
        ("G10 L2 P1 Z0", {Z}, NONE),
    ],
)
def test_a_height_typed_with_the_length_of_another_tool_is_unclear(
    operator: Operator, line: str, wrong_axes: set[int], unclear: set[int]
) -> None:
    """# SAFETY: Es gilt noch die Länge von T3, und T1 steckt. In MDI genullt, ist Z um den
    Unterschied falsch, sobald das Programm „G43 H1“ sagt. Den Knopf lehnt die Steuerung dann ab."""
    known = operator.types(line, frozenset(wrong_axes), origin_z=-20.0)
    assert known.unclear == unclear and not operator.may_start()


@pytest.mark.parametrize(
    ("line", "shift", "unclear"),
    [
        ("G10 L20 P1 X0 Y0", {"shift_x": 60.0}, {ORIGIN_X}),
        ("G10 L20 P1 X0 Y0", {"shift_y": -0.5, "shift_z": 3.0}, {ORIGIN_Y}),
        ("G10 L20 P2 X0", {"shift_x": 60.0}, {G55_X}),
        # Ausgesetzt rechnet LinuxCNC sie nicht ein. Und wer die Zahl nennt, nennt sie ohne.
        ("G10 L20 P1 X0", {"suspended_x": 60.0}, NONE),
        ("G10 L2 P1 X150", {"shift_x": 60.0}, NONE),
    ],
)
def test_what_he_zeroes_in_mdi_under_a_shift_is_unclear(
    operator: Operator, line: str, shift: dict[str, float], unclear: set[int]
) -> None:
    """# SAFETY: „G52 X60“ gilt noch aus einem Programm. LinuxCNC rechnet es ein, und mit „G92.1“
    liegt die neue Null 60 mm daneben (B-181)."""
    operator.leaves(**shift)
    assert operator.types(line, origin_x=90.0).unclear == unclear
    operator.leaves(**dict.fromkeys(shift, 0.0))
    assert operator.knows().unclear == unclear and not operator.may_start()


def test_in_a_rotated_system_both_axes_need_the_right_offset(operator: Operator) -> None:
    """# SAFETY: „G43.1 Y5“ gilt noch aus einem Programm. In einem gedrehten System liegt damit auch
    X daneben, sobald der Versatz weg ist."""
    operator.leaves(rotation=30.0)
    operator.types("G10 L20 P1 X0", frozenset({Y}), origin_x=20.0)
    assert operator.knows().unclear == {ORIGIN_X}


def test_a_fixed_place_he_sets_he_knows(operator: Operator) -> None:
    """„G28.1“ gibt es nur hier, und es meint die Stelle, an der er steht."""
    assert operator.types("G28.1", g28_z=-4.0).points[G28_Z] == -4.0
    assert operator.knows().doubted == NONE
    # Vor ihrem Ende gestoppt, liegt sie vielleicht, wo sie war, und er denkt, sie sei hier.
    operator.begins_to_type("G4 P1 G28.1")
    assert operator.knows().doubted == {*FIXED_PLACES[28]}
    assert operator.knows().beliefs[0][G28_Z] > 1000.0


def test_even_a_stopped_line_is_a_question(operator: Operator) -> None:
    """# SAFETY: „G4 P1 G92.1“, und in der Pause drückt jemand „Stopp“. Ob sie noch dazu kam, weiß
    er nicht (B-152)."""
    operator.leaves(shift_x=60.0)
    operator.begins_to_type("G4 P1 G92.1")
    assert operator.knows().maybe_shifted == EVERYWHERE
    # Ebenso ein Nullpunkt, auch ohne Antwort.
    for finish in (lambda: None, operator.memory.failed):
        another = Operator()
        another.memory.begins(act_of("G10 L2 P1 X5", another.now), another.now, NONE)
        finish()
        assert another.knows().doubted == {ORIGIN_X}


def test_a_line_that_fails_is_a_question_only_if_it_did_something(operator: Operator) -> None:
    """Wer sich vertippt, bekommt eine Meldung. Danach ist alles wie vorher."""
    before = operator.knows()
    operator.begins_to_type("G52 X60 F")
    operator.memory.failed()
    assert operator.knows() == before
    operator.leaves(shift_x=60.0)
    assert operator.knows().maybe_shifted == EVERYWHERE


def test_a_choice_that_did_not_come_to_its_end_is_a_question(operator: Operator) -> None:
    """# SAFETY: Er stoppt „G55 G1 X60“ in der Fahrt oder „G4 P5 G55“ in der Pause. Einmal gilt G55
    schon, einmal noch nicht. Mit welchem er danach rechnet, weiß niemand (B-177)."""
    operator.begins_to_type("G55 G1 X60")
    assert not operator.may_start()
    operator.leaves(system=2.0)
    for finish in (lambda: None, operator.memory.failed):
        finish()
        known = operator.knows()
        assert (known.systems, known.last_system) == ((1, 2), 2)
        assert not operator.may_start()
    assert known.doubted == known.unclear == known.maybe_shifted == NONE
    # Auch der zweite Versuch entscheidet es nicht, und ein Neustart erst recht nicht.
    operator.begins_to_type("G55")
    assert not operator.may_start()
    restarted = Known.from_text(operator.knows().as_text())
    assert restarted is not None and restarted.systems == (1, 2)
    # Wählt ein Programm selbst eines, kommt es darauf nicht an.
    assert operator.may_start(IN_G55)
    assert operator.starts(use=IN_G55).systems == (1, 2)
    # Und noch ein abgebrochener. Dann kann es jedes davon sein.
    operator.begins_to_type("G56")
    assert operator.knows().systems == (1, 2, 3)


@pytest.mark.parametrize(
    "settles",
    [
        lambda operator: operator.chooses(3),
        lambda operator: operator.types("G56", system=3.0),
        lambda operator: operator.zeroes(X, Y, Z),
        lambda operator: operator.starts(SYSTEM, use=IN_G55),
    ],
)
def test_choosing_again_settles_it(operator: Operator, settles: Callable[..., Known]) -> None:
    operator.begins_to_type("G55")
    operator.leaves(system=3.0)
    assert operator.knows().systems == (1, 2)
    assert settles(operator).systems == (3,)
    assert operator.may_start()


def test_a_choice_that_fails_and_changes_nothing_never_happened(operator: Operator) -> None:
    before = operator.knows()
    operator.begins_to_type("G55 G0 X500")
    operator.memory.failed()
    assert operator.knows() == before


# ---- Abgelehnt, verloren, neu gestartet ----------------------------------------------------------


def test_a_command_refused_at_a_second_window_takes_nothing_away(operator: Operator) -> None:
    """# SAFETY: In einem Fenster tippt jemand „G52 X60“. Gleich danach drückt einer im zweiten
    etwas, und LinuxCNC ist noch beschäftigt. Danach war die Verschiebung vergessen (B-151)."""
    operator.begins_to_type("G52 X60")
    operator.memory.begins(Act(1, places=frozenset({ORIGIN_Z})), operator.now, NONE)
    operator.memory.refused()
    operator.leaves(shift_x=60.0)
    operator.finished = "G52 X60"
    known = operator.knows()
    assert (known.maybe_shifted, known.unclear) == (EVERYWHERE, NONE)
    assert known.shifts[1] == ((60.0, 0.0, 0.0),)


def test_a_refused_command_never_happened(operator: Operator) -> None:
    before = operator.knows()
    operator.memory.begins(act_of("G52 X60", operator.now), operator.now, NONE)
    assert operator.memory.known != before
    operator.memory.refused()
    assert operator.memory.known == operator.knows() == before


def test_a_refused_start_takes_nothing_away(operator: Operator) -> None:
    """# SAFETY: Auch ein Start kommt manchmal, während die Zeile noch läuft."""
    operator.begins_to_type("G10 L2 P1 X20")
    known = operator.memory.known
    assert known is not None
    operator.memory.program_begins(Confirmed(known, known))
    operator.memory.refused()
    operator.leaves(origin_x=20.0)
    assert operator.knows().doubted == {ORIGIN_X}


def test_a_refused_start_does_not_forget_what_is_zeroed(operator: Operator) -> None:
    """X und Y genullt, zu früh gestartet, dann Z: Er meint trotzdem dieses System."""
    operator.chooses(2)
    operator.starts(use=IN_G55)
    operator.leaves(system=1.0)
    operator.zeroes(X, Y)
    known = operator.knows()
    operator.memory.program_begins(Confirmed(known, known))
    operator.memory.refused()
    assert operator.zeroes(Z).points.system == 1


def test_an_answer_from_before_a_restart_changes_nothing(operator: Operator) -> None:
    """# SAFETY: LinuxCNC ist ausgefallen und beginnt neu, während jemand noch auf die Antwort
    wartet. Ob es noch dazu kam, weiß dann niemand."""
    act = Act(1, places=frozenset({ORIGIN_X}))
    for answer in (operator.memory.done, operator.memory.failed, operator.memory.refused):
        operator.memory.begins(act, operator.now, NONE)
        operator.memory.recall(None)
        answer()
        operator.leaves(origin_x=20.0)
        assert operator.knows().unclear == {ORIGIN_X}
        operator.zeroes(X)


def test_a_restart_of_the_control_keeps_what_the_service_knows(operator: Operator) -> None:
    """Auf der Platte steht vielleicht noch der Stand von vor einer Sekunde. Und der Neustart ist
    selbst keine Handlung des Bedieners."""
    operator.types("G52 X60", shift_x=60.0)
    before = operator.knows()
    operator.memory.recall(Known(_with()))
    assert operator.knows() == before
    operator.leaves(origin_x=99.0, system=2.0)
    assert operator.knows().points == before.points and not operator.may_start()


def test_after_a_restart_all_three_axes_count_anew(operator: Operator) -> None:
    """X und Y hat er gestern genullt. Heute nur Z: Vielleicht glaubt er noch an ein anderes."""
    operator.chooses(2)
    operator.leaves(system=1.0)
    operator.zeroes(X, Y)
    operator.memory.recall(None)
    assert operator.zeroes(Z).points.system == 2
    assert operator.zeroes(X, Y).points.system == 1


def test_after_a_stop_all_three_axes_count_anew(operator: Operator) -> None:
    """Ebenso, wenn er davor X und Y genullt, ein Programm gestartet und es gestoppt hat."""
    operator.chooses(2)
    operator.leaves(system=1.0)
    operator.zeroes(X, Y)
    operator.sends_a_start(use=IN_G55)
    assert operator.zeroes(Z).points.system == 2


def test_after_a_restart_nobody_remembers_what_the_dialog_said(operator: Operator) -> None:
    """# SAFETY: Am Abend stand dort, dass Programme ohne die Verschiebung fahren. Am Morgen nullt
    vielleicht jemand anders."""
    operator.types("G52 X60", shift_x=60.0)
    operator.memory.tells_about_shifts(operator.now)
    operator.memory.recall(None)
    assert ORIGIN_X in operator.zeroes(X, shift_x=0.0).maybe_shifted


# ---- Das Programm --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "left",
    [{"origin_x": 55.0}, {"origin_y": -1.0}, {"rotation": 5.0}, {"system": 2.0}, {"g28_z": -4.0}],
)
def test_what_a_program_leaves_behind_stays_unknown(
    operator: Operator, left: dict[str, float]
) -> None:
    """# SAFETY: Ein „Stopp“ lässt alles so stehen, und G10 überlebt auch ``M2``."""
    known = operator.knows().points
    operator.leaves(**left)
    assert operator.knows().points == known
    # Auch nicht, wenn er danach etwas anderes setzt oder LinuxCNC neu startet.
    assert operator.types("G30.1").points == known
    operator.memory.recall(None)
    operator.memory.follow(operator.now)
    assert operator.knows().points == known


def test_only_what_was_asked_is_confirmed(operator: Operator) -> None:
    """# SAFETY: Den Rest hat ihm niemand gezeigt. Zweimal gestoppt, lief ein drittes Programm ohne
    ein Wort mit dem Nullpunkt aus dem ersten."""
    operator.leaves(origin_x=55.0, g55_x=3.0, g28_z=-4.0)
    operator.types("G52 X1")
    assert operator.starts().points == _with(origin_x=10.0)
    operator.starts(*numbers_of(1))
    assert not operator.may_start()  # Nach der eingegebenen Verschiebung war es nicht gefragt.
    known = operator.starts(*SHIFTS)
    assert known.maybe_shifted == EVERYWHERE - {ORIGIN_X, ORIGIN_Y, ORIGIN_Z}
    assert operator.may_start() and known.points[G28_Z] == 0.0
    known = operator.starts(*FIXED_PLACES[28])
    assert known.points[G28_Z] == -4.0 and G28_Z not in known.doubted


def test_what_the_program_does_not_use_nobody_has_confirmed(operator: Operator) -> None:
    """# SAFETY: Beide Systeme sind verstellt, und erst beides zusammen führt das Programm für G54
    woandershin. Dann nennt der Dialog auch G55. Dort nachgesehen hat er deshalb nicht."""
    operator.leaves(origin_x=55.0, g55_x=3.0)
    known = operator.starts(*numbers_of(1), *numbers_of(2))
    assert (known.points[ORIGIN_X], known.points[G55_X]) == (55.0, 0.0)
    # Gelesen hat er es. Räumt jemand es auf, rechnet er vielleicht mit dem, was dort stand.
    assert known.doubted == {G55_X}


def test_where_a_program_does_not_cut_he_has_seen_nothing(operator: Operator) -> None:
    """# SAFETY: Ein Programm für G55 fährt in G54 nur hoch. Danach galt auch G54 als bestätigt, und
    das nächste lief dort 45 mm daneben (B-167)."""
    operator.leaves(origin_x=55.0)
    operator.types("G52 X1")
    known = operator.starts(*SHIFTS, *numbers_of(1), use=(PASSES_BY, IN_G55))
    assert (known.points[ORIGIN_X], known.doubted) == (10.0, {ORIGIN_X})
    assert known.maybe_shifted == EVERYWHERE - {*numbers_of(2)}


def test_where_the_program_does_not_go_he_has_not_looked(operator: Operator) -> None:
    """# SAFETY: G54 ist in X und Z verstellt, und er bestätigt ein Programm, das nur in Z bohrt.
    Das nächste fuhr in X 45 mm daneben, ohne eine Frage (B-162)."""
    operator.leaves(origin_x=55.0, origin_z=-4.0)
    operator.types("G52 X1")
    known = operator.starts(*SHIFTS, *numbers_of(1), use=replace(INHERITED, axes=(Z,)))
    assert (known.points[ORIGIN_X], known.points[ORIGIN_Z]) == (10.0, -4.0)
    assert ORIGIN_X in known.maybe_shifted and ORIGIN_Z not in known.maybe_shifted


def test_in_a_rotated_system_the_other_axis_is_unclear_then(operator: Operator) -> None:
    """# SAFETY: Gedreht hängen X und Y an denselben zwei Zahlen. Er bestätigt eines, das nur X
    fährt, und nach Y sieht er nicht. Lernte er beide Zahlen, fragte danach niemand mehr."""
    operator.leaves(origin_x=55.0, rotation=15.0)
    known = operator.starts(*numbers_of(1), use=replace(INHERITED, axes=(X,)))
    assert (known.points[ORIGIN_X], known.points[rotation_number(1)]) == (55.0, 15.0)
    assert known.unclear == {ORIGIN_Y} and not operator.may_start()


def test_the_other_axis_stays_clear_if_nothing_has_moved(operator: Operator) -> None:
    """In einem gedrehten System kam „X auf 0 setzen“ nicht bis zum Ende, und verstellt hat sich
    dabei nichts. Nach Y zu fragen, hätte keinen Grund."""
    operator.leaves(rotation=15.0)
    operator.starts(*numbers_of(1))
    operator.memory.begins(Act(1, places=frozenset({ORIGIN_X})), operator.now, NONE)
    assert operator.knows().unclear == {ORIGIN_X}
    known = operator.starts(*numbers_of(1), use=replace(INHERITED, axes=(X,)))
    assert known.unclear == NONE and operator.may_start()


def test_a_program_that_he_stops_has_shown_nothing(operator: Operator) -> None:
    """# SAFETY: Er bestätigt, das Werkzeug fährt woandershin als gedacht, und er drückt „Stopp“.
    Beim nächsten Druck auf „Start“ fuhr es ohne ein Wort wieder dorthin (B-169)."""
    operator.leaves(origin_x=55.0)
    operator.types("G52 X1")
    known = operator.sends_a_start(*SHIFTS, *numbers_of(1))
    assert (known.points[ORIGIN_X], known.doubted) == (10.0, {ORIGIN_X})
    assert known.maybe_shifted == EVERYWHERE and not operator.may_start()
    # Räumt danach ein Programm es auf, rechnet er vielleicht mit dem, was im Dialog stand.
    operator.leaves(origin_x=10.0)
    assert not operator.may_start()
    # Beim zweiten Mal läuft es zu Ende.
    operator.starts(*SHIFTS, *numbers_of(1))
    assert operator.may_start()


@pytest.mark.parametrize("ends", ["finished", "stopped"])
def test_the_zero_point_of_a_program_is_nobody_elses(operator: Operator, ends: str) -> None:
    """# SAFETY: Ein Programm nullt selbst mit G92, am Teil von heute. Das nächste tut es nicht und
    fuhr ohne ein Wort vom Nullpunkt von gestern aus (B-178)."""
    start = operator.starts if ends == "finished" else operator.sends_a_start
    # Er bestätigt dabei auch noch, was davor in MDI geschah. Das ist damit nicht erledigt.
    operator.types("G52 X60")
    known = start(*SHIFTS, lasting=LastingShift((X, Z), (50.0, 0.0, 5.0)))
    assert {ORIGIN_X, ORIGIN_Z, G55_X} <= known.maybe_shifted and not operator.may_start()
    assert (ORIGIN_Y in known.maybe_shifted) is (ends == "stopped")
    assert known.shifts[1] == ((50.0, 0.0, 5.0), (60.0, 0.0, 0.0))[: len(known.shifts[1])]
    # Ein Knopf hilft erst, wenn der Dialog davor etwas dazu gesagt hat.
    assert ORIGIN_X in operator.zeroes(X).maybe_shifted
    # Ist es bestätigt und gefräst, fragt er in G54 nicht mehr, in G55 schon.
    operator.starts(*SHIFTS)
    assert operator.may_start() and not operator.may_start(IN_G55)


def test_nobody_knows_what_a_program_without_a_preview_shifts(operator: Operator) -> None:
    known = operator.knows()
    assert known.after_shift(None) is known
    after = known.after_shift(LastingShift())
    assert (after.maybe_shifted, after.shifts) == (EVERYWHERE, {})


def test_what_nobody_has_asked_him_he_has_not_read(operator: Operator) -> None:
    """Auf G55 und G28 kam es für dieses Programm nicht an. Im Dialog stand nichts davon."""
    operator.leaves(g55_x=5.0, g28_z=-4.0)
    assert operator.sends_a_start(*numbers_of(1)).doubted == NONE
    assert operator.sends_a_start(*FIXED_PLACES[28]).doubted == {G28_Z}


def test_what_he_confirms_counts_from_the_moment_he_starts(operator: Operator) -> None:
    """# SAFETY: Bleibt die Antwort aus, läuft das Programm vielleicht. Gelesen hat er es schon."""
    operator.leaves(origin_x=55.0)
    known = operator.knows()
    started = Confirmed(
        known.confirming(operator.now, numbers_of(1), (INHERITED,)),
        known.having_read(operator.now, numbers_of(1)),
    )
    operator.memory.program_begins(started)
    assert operator.memory.known == started.until_then
    operator.memory.accepted(None)
    operator.finished = "run 7"
    assert operator.knows() == started.until_then


def test_without_a_preview_he_may_have_seen_everything_and_nothing(operator: Operator) -> None:
    """# SAFETY: Programme haben G54 und G28 verstellt und G55 gedreht. Er startet eines ohne
    Vorschau, und niemand weiß, worin es arbeitet. Danach galt alles als bestätigt (B-163)."""
    operator.leaves(origin_x=55.0, g55_rotation=5.0, g28_z=-4.0)
    known = operator.starts_blindly()
    assert known.points == _with(origin_x=10.0)
    assert known.doubted == {ORIGIN_X, G55_X, origin_number(2, Y), G28_Z}


def test_nobody_mistakes_a_program_that_has_just_begun_for_the_operator(
    operator: Operator,
) -> None:
    """# SAFETY: Er setzt G54 und startet. Geht die Antwort auf den Start verloren, läuft das
    Programm vielleicht schon und verstellt es wieder. Auch wenn der Start scheitert: LinuxCNC liest
    voraus und hat dann schon verstellt, was weit unten steht."""
    operator.zeroes(X, origin_x=20.0)
    for ends in (lambda: operator.memory.accepted(None), operator.memory.failed):
        known = operator.knows()
        operator.memory.program_begins(Confirmed(known, known))
        ends()
        operator.leaves(origin_x=99.0)
        assert operator.knows().points[ORIGIN_X] == 20.0
        operator.leaves(origin_x=20.0)


# ---- In welchem System er arbeitet ---------------------------------------------------------------


def test_only_a_confirmed_system_becomes_the_one_to_expect(operator: Operator) -> None:
    """# SAFETY: Ein Programm wählt selbst G55 und wird gestoppt. Das nächste wählt keines und liefe
    dort, wo es niemand erwartet."""
    operator.leaves(system=2.0)
    assert operator.starts(use=IN_G55).points.system == 1
    assert operator.starts(SYSTEM, use=IN_G55).points.system == 2


def test_only_axes_zeroed_since_the_last_start_choose_a_system(operator: Operator) -> None:
    """# SAFETY: Er arbeitet in G55, und am Ende stellt „M2“ auf G54. X und Y hat er dort vor dem
    Lauf genullt. Kommt jetzt nur Z dazu, hält er es vielleicht noch für G55."""
    operator.zeroes(X, Y)
    operator.chooses(2)
    operator.starts(use=IN_G55)
    operator.leaves(system=1.0)
    assert operator.zeroes(Z).points.system == 2
    # Alle drei seither, und er meint dieses.
    assert operator.zeroes(X, Y).points.system == 1


def test_the_system_used_by_hand_counts_until_another_is_confirmed(operator: Operator) -> None:
    """Wer in G55 nullt und dann ein Programm für G54 startet, wird einmal gefragt."""
    operator.chooses(2)
    known = operator.zeroes(X, g55_x=5.0)
    assert (known.last_system, known.expects(1), known.expects(2)) == (2, False, True)
    known = operator.starts()
    assert (known.last_system, known.expects(1), known.expects(2)) == (0, True, True)
    # Eine getippte Zeile zählt ebenso, wenn sicher ist, welches sie meint.
    assert operator.types("G10 L2 P2 X5").last_system == 2
    known = operator.types("G10 L2 P#1 X5")
    assert (known.last_system, known.zeroed) == (2, {2})
    operator.leaves(system=1.0)
    assert operator.types("G10 L20 P0 X0").last_system == 1


def test_a_program_that_passes_by_is_not_the_one_he_has_in_mind(operator: Operator) -> None:
    """Er hat in G54 genullt und bestätigt ein Programm für G55, das dort nur hochfährt oder parkt.
    Danach zählt G54 nicht mehr als seines, sonst käme die Frage bei jedem Start (B-167)."""
    operator.zeroes(X)
    assert operator.starts(use=(PASSES_BY, IN_G55)).last_system == 0
    # Fährt es überall nur, zählt jedes.
    operator.zeroes(X)
    assert operator.starts(use=PASSES_BY).last_system == 1


def test_two_vices_count_as_prepared_only_until_the_next_start(operator: Operator) -> None:
    """# SAFETY: Er nullt beide und lässt beide Programme laufen. Am nächsten Tag nullt er nur in
    G55 und startet aus Versehen das für G54."""
    operator.zeroes(X)
    operator.chooses(2)
    known = operator.zeroes(X)
    assert known.zeroed == {1, 2} and known.expects(1) and known.expects(2)
    operator.starts()
    assert operator.zeroes(X).expects(1) is False


@pytest.mark.parametrize(
    "does",
    [
        lambda operator: operator.types("G52 X60", shift_x=60.0),
        lambda operator: operator.types("G92 X0", shift_x=60.0),
    ],
)
def test_a_shift_he_types_says_nothing_about_the_system(
    operator: Operator, does: Callable[[Operator], Known]
) -> None:
    """# SAFETY: Er arbeitet in G55, und M2 hat auf G54 zurückgestellt. „G52 X60“ meint er für G55,
    auch wenn LinuxCNC gerade G54 hat."""
    operator.chooses(2)
    operator.leaves(system=1.0)
    known = does(operator)
    assert (known.last_system, known.points.system) == (2, 2)


@pytest.mark.parametrize("why", ["power", "axes"])
def test_why_everything_is_in_doubt_outlives_a_restart(why: Doubt) -> None:
    """Er macht erst morgen weiter, und der Dialog nennt dann noch denselben Anlass."""
    known = Known(ZeroPoints({ORIGIN_X: 5.0})).in_doubt(why)
    assert {number for number, reason in known.why.items() if reason == why} == {
        *known.unclear,
        *known.doubted,
    }
    assert Known.from_text(known.as_text()) == known


def test_the_reason_goes_with_the_doubt() -> None:
    """Er hat X seither neu genullt und dann in MDI unter einer Verschiebung noch einmal. Das hat
    mit dem Stromausfall nichts mehr zu tun."""
    now = ZeroPoints({ORIGIN_X: 5.0})
    known = Known(now).in_doubt("power")
    known = known.zeroing(Act(1, places=frozenset({ORIGIN_X})), now, is_told=False)
    assert ORIGIN_X not in known.unclear | known.why.keys()
    again = replace(known, unclear=known.unclear | {ORIGIN_X})
    assert ORIGIN_X not in again.why and ORIGIN_Z in again.why
