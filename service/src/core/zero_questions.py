"""Fragt vor dem Start nach Nullpunkten, die der Bediener so nicht kennt (ADR-0026).

SAFETY: Nothing that a program has changed goes away by itself, except the choice of the system at
its end. So a question comes up whenever the next program would go somewhere else than it does from
the state the operator knows. Whether it would, the preview finds out by reading it from both.
Everything else is no question: Nobody reads the tenth one.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import chain
from typing import Final, Literal

from core.machine.offsets import Vector
from core.state_machine import AXES, COORDINATE_SYSTEMS
from core.texts import decimal_text
from core.zero_points import (
    FIXED_PLACES,
    SHIFTS,
    SUSPENDED_SHIFTS,
    SYSTEM,
    Known,
    SystemUse,
    ZeroPoints,
    numbers_of,
    origin_number,
    rotation_number,
)

ZeroQuestion = Literal["wcs_changed", "shift_changed", "origin_changed"]

_SYSTEMS: Final = range(1, len(COORDINATE_SYSTEMS) + 1)
_NOTHING: Final = ZeroPoints()
_NO_SHIFT: Final[Vector] = (0.0, 0.0, 0.0)
_SAME: Final = 0.001
_FEW: Final = 3
_SOMEBODY: Final = "Ein Programm oder jemand in MDI"
_NO_NOTE: Final = "die Notiz dazu fehlt, etwa nach einem Update"
_ONLY_ONE_COUNTS: Final = "G52 und G92 ersetzen einander, und G92.1 nimmt beides zurück."
_SOMETHING_TYPED: Final = (
    "in MDI eine Verschiebung eingegeben (G52 oder G92) oder ein Unterprogramm aufgerufen worden "
    f"(M98), oder {_NO_NOTE}. Jetzt gilt keine."
)
_ADVICE_IF_UNCLEAR: Final = (
    "Stimmt das nicht, in MDI G92.1 oder das richtige G52 eingeben und neu prüfen."
)


@dataclass(frozen=True)
class Leftover:
    """Etwas gilt anders, als der Bediener es kennt."""

    code: ZeroQuestion
    numbers: tuple[int, ...]
    """Diese Parameter von LinuxCNC gehören dazu."""
    put_right: ZeroPoints
    """So stünde es, wenn nur das hier so wäre, wie er es kennt."""


def leftovers(now: ZeroPoints, known: Known) -> tuple[Leftover, ...]:
    """Nenne alles, was anders gilt. Ob es auf ein Programm ankommt, weiß erst die Vorschau."""
    return tuple(_all_leftovers(now, known))


def _all_leftovers(now: ZeroPoints, known: Known) -> Iterator[Leftover]:
    mine = known.points
    if now.system != mine.system:
        yield Leftover("wcs_changed", (SYSTEM,), now.taking([SYSTEM], mine))
    if _is_shift(_shift_of(now)) or known.shifted_systems:
        # Auch eine, die er kennt: Vielleicht nimmt dieses Programm sie zurück.
        yield Leftover("shift_changed", SHIFTS, known.shifted(now))
    if not _is_close(_values(now, SUSPENDED_SHIFTS), _NO_SHIFT):
        yield Leftover("shift_changed", SUSPENDED_SHIFTS, now.taking(SUSPENDED_SHIFTS, _NOTHING))
    changed = now.changed_from(mine) | known.unclear | known.only_read
    for numbers in (*map(numbers_of, _SYSTEMS), *FIXED_PLACES.values()):
        if changed & {*numbers}:
            yield Leftover("origin_changed", numbers, now.taking(numbers, known.trusted))


def explain(
    one: Leftover, now: ZeroPoints, known: Known, uses: Sequence[SystemUse], *, is_guess: bool
) -> str:
    """Sage dem Bediener, was anders ist und was er tun kann.

    ``uses`` nennt die Systeme, in denen das Programm arbeitet. ``is_guess``: Es gibt keine
    Vorschau, und niemand weiß es wirklich.
    """
    if one.numbers == (SYSTEM,):
        return _another_system(now.system, known.points.system)
    if one.numbers == SHIFTS:
        question = _ShiftQuestion(now, known, uses)
        if is_guess or not question.says_something:
            return _shift_somewhere(now, known)
        return str(question)
    if one.numbers == SUSPENDED_SHIFTS:
        return _brought_back(now)
    for fixed, places in FIXED_PLACES.items():
        if one.numbers == places:
            differences = _differences(_values(now, places), _values(known.points, places))
            return (
                f"Die Stelle, an die G{fixed} fährt, ist verstellt: {differences}. Das war ein "
                f"Programm mit G{fixed}.1. Stimmt sie nicht, an die richtige fahren, in MDI "
                f"G{fixed}.1 eingeben und neu prüfen."
            )
    system = next(system for system in _SYSTEMS if one.numbers == numbers_of(system))
    return _moved_origin(system, now, known, uses)


def another_than_by_hand(uses: Sequence[SystemUse], known: Known, *, is_guess: bool) -> str | None:
    """Frage, wenn ein Programm in einem anderen System arbeitet als zuletzt der Bediener.

    ``uses`` sind alle, in denen es fährt. Fräst es auch in seinem, meint er wohl dieses Programm.
    ``is_guess``: Es gibt keine Vorschau, und niemand weiß, ob es selbst eines wählt.

    SAFETY: After every program G54 is in force. At the part for G55 he zeroes X, Y and Z there. The
    program goes up in G54 before it chooses G55, and that hid the question (B-167).
    """
    uses = [use for use in uses if use.cuts] or uses
    if not uses or known.last_system in {use.system for use in uses}:
        return None
    first = uses[0]
    if known.expects(first.system):
        return None
    if not first.is_chosen and first.system != known.points.system:
        return None  # Dann gilt ein anderes, als er kennt. Danach fragt schon ``leftovers``.
    there, last = _name(first.system), _name(known.last_system)
    says = f"Das Programm arbeitet in {there}, von Hand gewählt oder gesetzt ist zuletzt {last}."
    if is_guess:
        says = (
            f"Wählt das Programm nicht selbst ein Koordinatensystem, arbeitet es in {there}. Von "
            f"Hand gewählt oder gesetzt ist zuletzt {last}."
        )
    says += " Liegt der Nullpunkt für dieses Teil dort, fährt es an die falsche Stelle."
    if known.last_system in known.zeroed:
        # Setzt er danach nur den richtigen neu, liegt der andere immer noch hier.
        says += f" Ist {last} nur aus Versehen neu gesetzt, stimmt auch {last} nicht mehr."
    return says


def only_passing_by(uses: Sequence[SystemUse]) -> str:
    """Nenne die Systeme, in denen ein Programm nicht fräst. Was er bestätigt, zählt dort nur für
    diesen Start: Von einem Teil hat er nichts gesehen."""
    systems = [use.system for use in uses if not use.cuts]
    if not systems:
        return ""
    names = " und ".join(map(_name, systems))
    return (
        f"In {names} fräst dieses Programm nicht, es fährt dort nur. Bis dort jemand nullt oder "
        "fräst, kommt die Frage wieder."
    )


def _another_system(now: int, expected: int) -> str:
    why = (
        "LinuxCNC stellt am Ende jedes Programms auf G54 zurück."
        if now == 1
        else "Nach einem „Stopp“ bleibt das zuletzt benutzte stehen."
    )
    return f"Zuletzt galt {_name(expected)}, jetzt gilt {_name(now)}. {why}"


@dataclass(frozen=True)
class _Zero:
    """Wo die Null eines Systems für dieses Programm liegt, gegenüber dort, wo er sie kennt."""

    system: int
    known: Vector
    """Mit dieser Verschiebung kennt er sie. Was unklar ist, fehlt darin."""
    first: Vector
    """So weit liegt sie zuerst woanders."""
    last: Vector
    """Und so weit am Ende, wenn das Programm selbst etwas daran ändert."""
    alternates: bool
    """Statt zuerst und zuletzt sind es zwei Stellen, zwischen denen es hin und her wechselt."""

    @property
    def is_off(self) -> bool:
        """Melde, ob sie überhaupt einmal woanders liegt."""
        return _is_shift(self.first) or _is_shift(self.last)

    def is_always_off_by(self, way: Vector) -> bool:
        return _is_close(self.first, way) and _is_close(self.last, way)

    def __str__(self) -> str:
        first, last = _places_off(self.first), _places_off(self.last)
        if first == last:
            return f"woanders: {last}"
        if first and last:
            before, after = ("teils", "teils") if self.alternates else ("zuerst", "dann")
            return f"woanders: {before} {first}, {after} {last}"
        when = "zuerst" if first else "zuletzt"
        return f"{'zeitweise' if self.alternates else when} woanders: {first or last}"


class _ShiftQuestion:
    """Die Frage nach einer Verschiebung, für alle Systeme, in denen ein Programm arbeitet.

    SAFETY: Whatever he confirms here, he knows from then on in each of these systems, and nobody
    asks again. So it names every one in which zero is not where he knows it, for the beginning of
    the program and for its end, and every shift that he has typed and that is gone.
    """

    def __init__(self, now: ZeroPoints, known: Known, uses: Sequence[SystemUse]) -> None:
        self._now, self._known, self._uses = now, known, uses
        self._in_force = _shift_of(now)
        self._zeros = [_zero_for(use, now, known) for use in uses]
        self._off = [zero for zero in self._zeros if zero.is_off]
        self._taken_back = _only(self._in_force, {a for use in uses for a in use.ever_without})
        """So viel davon fehlt irgendwann, wenn das Programm fährt."""
        self._gone = _only(self._in_force, {a for use in uses for a in use.leaves_without})
        """Und so viel gilt danach nicht mehr."""
        self._unclear = [
            use.system for use in uses if known.unclear_shift & {*numbers_of(use.system)}
        ]
        self._lost = {use.system: _typed_and_gone(use.system, now, known) for use in uses}
        """Diese hat er seither eingegeben, und sie gelten nicht mehr."""
        stays = [
            zero
            for use, zero in zip(uses, self._zeros, strict=True)
            if known.typed_since & {origin_number(use.system, axis) for axis in use.axes}
            and not (zero.is_off or use.system in self._unclear)
        ]
        """Hier liegt die Null, wo er sie kennt, und trotzdem hat seither jemand eine eingegeben."""
        is_any = _is_shift(self._in_force)
        self._held_before = [
            zero.system for zero in stays if is_any and _is_close(zero.known, self._in_force)
        ]
        """Genau diese galt hier schon, als er die Null zuletzt sah."""
        self._holds_none = [
            zero.system for zero in stays if not (is_any or self._lost[zero.system])
        ]
        """Hier gilt keine, und welche eingegeben war, steht in keinem anderen Satz."""

    @property
    def says_something(self) -> bool:
        """Melde, ob es für diese Systeme etwas zu sagen gibt."""
        is_moved = bool(self._off or self._unclear) or _is_shift(self._in_force)
        return is_moved or self._has_lost_one or bool(self._holds_none)

    @property
    def _has_lost_one(self) -> bool:
        return any(self._lost.values())

    def __str__(self) -> str:
        other_facts = (
            self._what_has_not_moved(),
            self._where_g92_has_shown_zero(),
            only_passing_by([use for use in self._uses if self._is_in_question(use)]),
        )
        return " ".join(filter(None, (*self._what_holds(), *other_facts, self._advice())))

    def _is_in_question(self, use: SystemUse) -> bool:
        numbers = {origin_number(use.system, axis) for axis in use.axes}
        is_off = any(zero.system == use.system for zero in self._off)
        return is_off or bool(numbers & (self._known.typed_since | self._known.unclear_shift))

    def _what_has_not_moved(self) -> str:
        """Sage, wo die Null geblieben ist, obwohl jemand eine Verschiebung eingegeben hat.

        SAFETY: „G52 X60“ for the second part, just as always. But the same shift was in force when
        he zeroed the first one. „Everything is shifted by 60“ is what he expects to read (B-166).
        """
        if self._held_before:
            names = " und ".join(map(_name, self._held_before))
            return (
                f"Für {names} galt die um {_places(self._in_force)} schon, als dort zuletzt "
                "genullt oder gefräst wurde. Der Nullpunkt liegt dort also, wo er war, und nicht "
                "noch einmal so viel weiter."
            )
        if self._holds_none:
            names = " und ".join(map(_name, self._holds_none))
            return f"Seit in {names} zuletzt genullt oder gefräst wurde, ist {_SOMETHING_TYPED}"
        return ""

    def _where_g92_has_shown_zero(self) -> str:
        """Sage, wenn er in einem anderen System mit G92 genullt hat, als das Programm benutzt.

        SAFETY: He works in G55, and after every program G54 is in force. That everything is shifted
        now is just what he expects. But in G55 zero lies 100 mm beside the place where he stood
        (B-168).
        """
        here = self._known.g92_in
        if not here or not _is_close(self._in_force, _shift_of(self._known.points)):
            return ""
        texts = []
        for use in self._uses:
            way = _minus(self._now.zero_of(use.system), self._now.zero_of(here))
            matters = {*use.axes} - use.never_cuts_with
            if use.cuts and _is_shift(_only(way, matters)) and self._is_in_question(use):
                texts.append(f"In {_name(use.system)} liegt die Null woanders: {_places_off(way)}.")
        return " ".join((f"Mit G92 genullt ist {_name(here)}.", *texts)) if texts else ""

    def _what_holds(self) -> Iterator[str]:
        """Sage, welche Verschiebung gilt, woher sie kommt und wo die Null dadurch liegt."""
        if self._unclear:
            yield _unclear_shift(self._now, self._unclear)
            yield self._what_the_program_does("sie")
        elif how := self._what_became_of_it():
            # Er kennt sie überall verschoben. Dann genügt, was daraus geworden ist.
            first, *others = self._off
            yield f"Für {_name(first.system)} galt zuletzt eine Verschiebung um"
            yield f"{_places(first.known)} (G52 oder G92). {how} Der Nullpunkt liegt dadurch"
            yield f"{first}."
            for zero in others:
                yield f"Für {_name(zero.system)} galt zuletzt eine um {_places(zero.known)}. Der"
                yield f"Nullpunkt liegt dadurch {zero}."
            return
        elif _is_shift(self._in_force):
            yield _all_is_shifted(self._now, self._known)
            yield self._what_the_program_does("das")
        yield self._what_he_has_typed()
        if self._is_said_for_all():
            return
        for zero in self._off:
            if _is_shift(zero.known):
                yield f"Für {_name(zero.system)} galt davor eine um {_places(zero.known)}. Der"
                yield f"Nullpunkt liegt dadurch {zero}."
            else:
                yield f"Der Nullpunkt {_name(zero.system)} liegt dadurch {zero}."

    def _what_became_of_it(self) -> str:
        """Sage, was aus der Verschiebung geworden ist, die er überall kennt. Leer: Es kommt noch
        eine andere dazu, oder er kennt eines der Systeme ohne."""
        if self._has_lost_one or not self._off:
            return ""
        if not all(_is_shift(zero.known) for zero in self._off):
            return ""
        if not _is_shift(self._in_force):
            return f"{_SOMEBODY} hat sie zurückgenommen."
        if _is_shift(self._taken_back):
            is_the_same = all(_is_close(zero.known, self._in_force) for zero in self._off)
            return self._what_the_program_does("sie") if is_the_same else ""
        by_a_program = _left_by_a_program(self._now, self._known)
        how = filter(None, (by_a_program, self._what_the_program_does("sie")))
        return " ".join((f"Jetzt gilt {_places(self._in_force)}.", *how))

    def _what_he_has_typed(self) -> str:
        """Nenne, was er eingegeben hat und was nicht mehr gilt, je System, wenn es verschieden
        ist."""
        if not self._has_lost_one:
            return ""
        is_another = _is_shift(self._in_force) or bool(self._unclear)
        systems_of: dict[str, tuple[int, ...]] = {}
        for system, shifts in self._lost.items():
            for amounts in map(_places, shifts):
                systems_of[amounts] = (*systems_of.get(amounts, ()), system)
        if len({*self._lost.values()}) == 1:
            systems_of = dict.fromkeys(systems_of, ())
        return _what_was_typed(systems_of, self._now, is_another=is_another)

    def _is_said_for_all(self) -> bool:
        """Melde, ob der erste Satz schon für jedes System sagt, wo die Null liegt."""
        named = self._unclear or [zero.system for zero in self._zeros]
        return all(
            zero.system in named
            and zero.is_always_off_by(_gap(_NO_SHIFT, self._in_force, zero.system, self._now))
            for zero in self._zeros
        )

    def _what_the_program_does(self, it: str) -> str:
        """Sage, ob dieses Programm sie zurücknimmt, und wo, wenn es nicht überall ist.

        SAFETY: If it does not, that has to be said too. With other controls G52 ends with M30, and
        he would start the next program without a thought.
        """

        def amounts(shift: Vector) -> str:
            return it if _is_close(shift, self._in_force) else f"{_places(shift)} davon"

        if not _is_shift(self._taken_back):
            if not _is_shift(self._gone):
                holds = _is_shift(self._in_force)
                return f"Dieses Programm nimmt {it} nicht zurück." if holds else ""
            # Es fährt immer mit ihr. Wer gleich danach das nächste Teil fräst, muss es wissen.
            return f"Dieses Programm nimmt {amounts(self._gone)} am Ende zurück."
        there = [
            use.system for use in self._uses if _is_shift(_only(self._in_force, use.ever_without))
        ]
        is_everywhere = len(there) == len(self._uses)
        where = "" if is_everywhere else f"in {' und '.join(map(_name, there))} "
        for_a_while = _only(self._taken_back, {a for a in range(3) if _is_nothing(self._gone[a])})
        does = [
            f"{amounts(shift)} {where}{how}zurück"
            for shift, how in ((self._gone, ""), (for_a_while, "zeitweise "))
            if _is_shift(shift)
        ]
        return f"Dieses Programm nimmt {' und '.join(does)}."

    def _advice(self) -> str:
        """Rate zu etwas, nach dem das Programm dort fährt, wo er es will."""
        takes_it_back_itself = any({*use.axes} & use.never_cuts_with for use in self._uses)
        if self._unclear and not takes_it_back_itself:
            return _ADVICE_IF_UNCLEAR
        lost = {_places(shift) for shifts in self._lost.values() for shift in shifts}
        seen = {_places(zero.known) for zero in self._off if _is_shift(zero.known)}
        only_one = len(lost | seen) == 1 and not self._held_before
        it = ("sie wieder" if seen else "sie") if only_one else ""
        shifts = [] if self._unclear else self._shifts_that_help()
        texts = _shifts_to_type(shifts, self._in_force, it)
        # Hat er in einem anderen System mit G92 genullt, führt keine zu der Stelle, die er meint.
        is_all = self._is_all_one_may_want([self._in_force, *shifts])
        if shifts and not seen and is_all and not self._where_g92_has_shown_zero():
            return " ".join(texts)
        # Entweder hilft keine überall, oder er kennt die Null nur verschoben. Will er das nicht
        # mehr, muss er sie neu setzen.
        what = "den Nullpunkt"
        if not shifts:
            wrong = "das nicht"
        elif len(shifts) > 1:
            wrong = "keine davon"
        elif seen and _is_shift(shifts[0]):
            wrong, what = "der Nullpunkt ohne sie nicht", "ihn"
        else:
            wrong = "beides nicht"
        anew = "" if not _is_shift(self._in_force) or self._is_needed else "in MDI G92.1 eingeben, "
        again = f"{anew}{_set_anew(what, self._systems_in_question, self._uses, self._now)}"
        return " ".join((*texts, f"Stimmt {wrong}, {again} und neu prüfen."))

    @property
    def _systems_in_question(self) -> list[int]:
        """Nenne die Systeme, in denen die Null vielleicht nicht liegt, wo er sie will."""
        found = {*self._unclear, *(zero.system for zero in self._off)}
        found |= {
            use.system
            for use in self._uses
            if not all(_fits(use, self._in_force, wanted) for wanted in self._wanted(use))
        }
        return [use.system for use in self._uses if use.system in found or not found]

    @property
    def _is_needed(self) -> bool:
        """Melde, ob ein System gerade mit der stimmt, die gilt. Dann genügt es, die anderen mit ihr
        neu zu nullen, außer das Programm nimmt sie dort selbst zurück."""
        others = self._systems_in_question
        is_right = any(_is_shift(zero.known) for zero in self._zeros if not zero.is_off)
        return is_right and not any(
            use.never_cuts_with for use in self._uses if use.system in others
        )

    def _wanted(self, use: SystemUse) -> tuple[Vector, ...]:
        """Nenne jede Verschiebung, mit der er dieses System vielleicht haben will."""
        return (*self._known.typed_in(use.system), self._known.shift_in(use.system))

    def _worth_a_line(self, use: SystemUse) -> tuple[Vector, ...]:
        """Nenne davon die, zu denen der Rat eine Zeile nennt. Eine, die er selbst ersetzt hat,
        steht in keinem Satz davor."""
        typed = self._known.typed_in(use.system)
        # Dass er keine will, sagt auch keiner. Der Rat nennt es trotzdem.
        others = [it for it in typed if _is_close(it, self._in_force) or not _is_shift(it)]
        return (*others, *self._lost[use.system], self._known.shift_in(use.system))

    def _shifts_that_help(self) -> list[Vector]:
        """Nenne jede, mit der das Programm überall dort führe, wo er es vielleicht will. LinuxCNC
        kennt nur eine für alle Systeme."""
        found: list[Vector] = []
        for shift in chain.from_iterable(map(self._worth_a_line, self._uses)):
            makes_a_difference = not any(
                self._go_alike(shift, it) for it in (self._in_force, *found)
            )
            if makes_a_difference and all(
                any(_fits(use, shift, wanted) for wanted in self._wanted(use)) for use in self._uses
            ):
                found.append(shift)
        return found

    def _is_all_one_may_want(self, shifts: Collection[Vector]) -> bool:
        """Melde, ob mit einer davon überall jede stimmt, die er haben will."""
        return all(
            any(_fits(use, shift, wanted) for shift in shifts)
            for use in self._uses
            for wanted in self._wanted(use)
        )

    def _go_alike(self, one: Vector, other: Vector) -> bool:
        """Melde, ob es für dieses Programm gleich ist, welche von beiden gilt."""
        matters = {axis for use in self._uses for axis in {*use.axes} - use.never_cuts_with}
        return all(_is_nothing(one[axis] - other[axis]) for axis in matters)


def _fits(use: SystemUse, shift: Vector, wanted: Vector) -> bool:
    """Melde, ob das Programm mit der einen in diesem System dort fräst, wo er es mit der anderen
    will. Wo es noch hinfährt, bevor oder nachdem es sie zurückgenommen hat, zählt nicht."""
    return all(
        _is_nothing((0.0 if axis in use.never_cuts_with else shift[axis]) - wanted[axis])
        for axis in use.axes
    )


def _shift_somewhere(now: ZeroPoints, known: Known) -> str:
    """Erkläre eine Verschiebung, wenn offen ist, in welchem System es auf sie ankommt.

    SAFETY: Without a preview nobody knows where the program works. Told to set the zero points of
    all the systems anew that the question named, he would have lost eight of them.
    """
    in_force, texts = _shift_of(now), []
    if known.unclear_shift:
        texts.append(_unclear_shift(now, ()))
    elif _is_shift(in_force):
        texts.append(_all_is_shifted(now, known))
    if _is_shift(in_force):  # Mit einer Vorschau wüsste jemand etwas darüber.
        it = "sie" if known.unclear_shift else "das"
        texts.append(f"Ob dieses Programm {it} zurücknimmt, ist ohne Vorschau nicht zu sehen.")
    others: dict[str, Vector] = {}
    systems_of: dict[str, tuple[int, ...]] = {}
    for system in _SYSTEMS:
        for shift in dict.fromkeys((known.shift_in(system), *_typed_and_gone(system, now, known))):
            if _is_shift(shift) and not _is_close(shift, in_force):
                others[_places(shift)] = shift
                systems_of[_places(shift)] = (*systems_of.get(_places(shift), ()), system)
    if len(others) == 1 and len(*systems_of.values()) == len(_SYSTEMS):
        systems_of = dict.fromkeys(others, ())
    if others:
        texts.append(_what_was_typed(systems_of, now, is_another=bool(texts)))
    if not texts:
        texts.append(f"Seit dem letzten Mal ist {_SOMETHING_TYPED}")
    if known.g92_in and _is_close(in_force, _shift_of(known.points)):
        here = _name(known.g92_in)
        elsewhere = "In den anderen Koordinatensystemen liegt die Null woanders."
        texts.append(f"Mit G92 genullt ist {here}. {elsewhere}")
    if known.unclear_shift:
        return " ".join((*texts, _ADVICE_IF_UNCLEAR))
    if len(others) <= _FEW:
        texts += _shifts_to_type(list(others.values()), in_force, it="sie")
    else:
        texts.append("Soll eine davon gelten, sie in MDI mit G52 eingeben und neu prüfen.")
    if _is_shift(in_force):
        texts.append(_type_none(is_another=bool(others)))
    return " ".join(texts)


def _what_was_typed(
    systems_of: Mapping[str, Sequence[int]], now: ZeroPoints, *, is_another: bool
) -> str:
    """Nenne Verschiebungen, die nicht mehr gelten, nach ihren Beträgen, und für welche Systeme sie
    galten, wenn das nicht für alle gleich ist."""
    also = " auch" if is_another else ""
    how = "geändert oder zurückgenommen" if _is_shift(_shift_of(now)) else "zurückgenommen"
    each = ", ".join(f"für {_few(systems)} um {amounts}" for amounts, systems in systems_of.items())
    which = f"eine Verschiebung (G52 oder G92), {each}"
    if not any(systems_of.values()):
        which = f"eine Verschiebung um {' oder um '.join(systems_of)} (G52 oder G92)"
    says = f"Eingegeben oder bestätigt war{also} {which}. {_SOMEBODY} hat sie {how}."
    return f"{says} {_ONLY_ONE_COUNTS}"


def _few(systems: Sequence[int]) -> str:
    if len(systems) > _FEW:
        return "mehrere Koordinatensysteme"
    return " und ".join(map(_name, systems))


def _shifts_to_type(shifts: Sequence[Vector], in_force: Vector, it: str) -> list[str]:
    """Nenne zu jeder die Zeile, nach der sie gilt. So heißt sie, wenn der Satz davor nur diese eine
    nennt, sonst mit ihren Beträgen."""
    texts, some = [], [shift for shift in shifts if _is_shift(shift)]
    for shift in some:
        which = it if it and len(some) == 1 else f"die um {_places(shift)}"
        line = _line_for(shift, in_force)
        texts.append(f"Soll {which} gelten, in MDI {line} eingeben und neu prüfen.")
    if len(some) < len(shifts):
        texts.append(_type_none(is_another=bool(some)))
    return texts


def _type_none(*, is_another: bool) -> str:
    what = "keine" if is_another else "das nicht"
    return f"Soll {what} gelten, in MDI G92.1 eingeben und neu prüfen."


def _zero_for(use: SystemUse, now: ZeroPoints, known: Known) -> _Zero:
    his, in_force = known.shift_in(use.system), _shift_of(now)

    def off_without(axes: Collection[int]) -> Vector:
        shift = _only(in_force, {0, 1, 2} - {*axes})
        return _gap(_where_clear(use.system, his, shift, now, known), shift, use.system, now)

    clear = _where_clear(use.system, his, _NO_SHIFT, now, known)
    stages = (
        (use.never_with, use.ever_without)
        if use.alternates
        else (use.begins_without, use.ends_without)
    )
    first, last = map(off_without, stages)
    return _Zero(use.system, clear, first, last, alternates=bool(use.alternates))


def _typed_and_gone(system: int, now: ZeroPoints, known: Known) -> tuple[Vector, ...]:
    """Nenne die Verschiebungen, mit denen er hier vielleicht rechnet und die nicht mehr gelten.

    Hat er sie selbst durch eine andere ersetzt und liegt die Null dadurch woanders, sagt das schon
    der Rest des Satzes. So stört auch nicht jeder Schritt, wenn er mit G92 Kante für Kante nullt.
    """
    in_force, mine = _shift_of(now), _shift_of(known.points)
    is_as_seen = _is_close(known.shift_in(system), in_force)
    counts = [
        number not in known.unclear_shift
        and (is_as_seen or _is_nothing(there) or not _is_nothing(there - mine[axis]))
        for axis, (number, there) in enumerate(zip(numbers_of(system), in_force, strict=False))
    ]
    return tuple(
        shift
        for shift in known.typed_in(system)
        if _is_shift(shift)
        and any(counts[axis] and not _is_nothing(shift[axis] - in_force[axis]) for axis in range(3))
    )


def _all_is_shifted(now: ZeroPoints, known: Known) -> str:
    by_a_program = _left_by_a_program(now, known)
    where = f". {by_a_program}" if by_a_program else ", in jedem Koordinatensystem."
    return f"Alles ist um {_places(_shift_of(now))} verschoben (G52 oder G92){where}"


def _left_by_a_program(now: ZeroPoints, known: Known) -> str:
    """Sage, was davon ein Programm stehen ließ, leer, wenn der Bediener alles kennt."""
    in_force, mine = _shift_of(now), _shift_of(known.points)
    foreign = _only(in_force, {a for a in range(3) if not _is_nothing(in_force[a] - mine[a])})
    if not _is_shift(foreign):
        return ""
    what = "Das" if _is_close(foreign, in_force) else f"{_places(foreign)} davon"
    return f"{what} hat ein Programm stehen lassen, nach einem „Stopp“ oder an seinem Ende."


def _unclear_shift(now: ZeroPoints, systems: Iterable[int]) -> str:
    names = " und ".join(map(_name, systems))
    return (
        f"Ob {f'für {names} ' if names else ''}eine Verschiebung gelten soll (G52 oder G92), ist "
        "unklar: Eine Zeile dazu in MDI lief nicht bis zum Ende, ihre Antwort ging verloren, sie "
        f"hat mit # gerechnet, oder {_NO_NOTE}. Jetzt gilt {_places(_shift_of(now)) or 'keine'}."
    )


def _set_anew(what: str, systems: Iterable[int], uses: Sequence[SystemUse], now: ZeroPoints) -> str:
    """Rate, einen Nullpunkt in diesen Systemen neu zu setzen.

    SAFETY: The buttons set the one of the system in force, and that is G54 after every program.
    Told to set the one for G55, he overwrote the one for G54. And where the program chooses none
    itself, the one it starts with has to be in force again afterwards.
    """
    here = now.system
    stays = any(use.system == here and not use.is_chosen for use in uses)
    one_by_one = sorted(systems, key=lambda system: stays and system == here)
    if one_by_one == [here]:
        return f"{what} neu setzen"
    names = " und ".join(map(_name, one_by_one))
    choose = f"{'nacheinander ' if len(one_by_one) > 1 else ''}{names} wählen"
    back = f", wieder {_name(here)} wählen" if stays and here not in one_by_one else ""
    return f"{choose}, {what} neu setzen{back}"


def _where_clear(
    system: int, his: Vector, otherwise: Vector, now: ZeroPoints, known: Known
) -> Vector:
    """Nenne seine Verschiebung, nur in unklaren Achsen die andere."""
    is_clear = [number not in known.unclear_shift for number in numbers_of(system)[:3]]
    if now[rotation_number(system)]:  # Gedreht hängen X und Y aneinander.
        is_clear[:2] = [all(is_clear[:2])] * 2
    x, y, z = (
        mine if clear else other
        for mine, other, clear in zip(his, otherwise, is_clear, strict=True)
    )
    return x, y, z


def _line_for(shift: Vector, in_force: Vector) -> str:
    """Nenne die MDI-Zeile, nach der diese Verschiebung gilt. Vielleicht rechnet er in Zoll."""
    words = (
        f"{axis.upper()}{f'{wanted:.3f}'.rstrip('0').rstrip('.')}"
        for axis, wanted, now in zip(AXES, map(_plain, shift), in_force, strict=True)
        if wanted or not _is_nothing(now)
    )
    return " ".join(("G21 G52", *words))


def _plain(value: float) -> float:
    return 0.0 if _is_nothing(value) else value


def _brought_back(now: ZeroPoints) -> str:
    amounts = _places([now[number] for number in SUSPENDED_SHIFTS])
    return (
        f"Das Programm holt mit G92.3 eine Verschiebung zurück, die mit G92.2 ausgesetzt ist: "
        f"{amounts}. Soll sie nicht gelten, in MDI G92.1 eingeben und neu prüfen."
    )


def _moved_origin(system: int, now: ZeroPoints, known: Known, uses: Sequence[SystemUse]) -> str:
    """Sage, um wie viel ein Nullpunkt woanders liegt, als der Bediener ihn kennt."""
    name, numbers = _name(system), numbers_of(system)[:3]
    rotation = rotation_number(system)
    unclear = {axis for axis in range(3) if numbers[axis] in known.unclear}
    if unclear & {0, 1} and (now[rotation] or known.points[rotation]):
        unclear |= {0, 1}  # Gedreht hängen X und Y aneinander.
    expected = [now[n] if axis in unclear else known.points[n] for axis, n in enumerate(numbers)]
    differences = _differences(_values(now, numbers), expected)
    turned = now[rotation] - known.points[rotation]
    by = "" if _is_nothing(turned) else f"gedreht um {decimal_text(round(turned, 3))}°"
    texts = []
    if differences or by:
        moved = ", ".join(filter(None, (differences, by)))
        texts.append(f"Der Nullpunkt {name} ist verstellt: {moved}. Das war ein Programm.")
    has_moved = {axis for axis in range(3) if not _is_nothing(now[numbers[axis]] - expected[axis])}
    if now[rotation] and has_moved & {0, 1}:
        has_moved |= {0, 1}
    is_back = [
        axis
        for axis, number in enumerate(numbers)
        if number in known.only_read and axis not in has_moved | unclear
    ]
    if is_back and not by:
        texts.append(
            f"Der Nullpunkt {name} liegt in {_named(is_back)} wieder, wo er zuletzt genullt oder "
            "gefräst wurde. Im letzten Startdialog lag er noch woanders."
        )
    if unclear:
        texts.append(
            f"Ob der Nullpunkt {name} in {_named(sorted(unclear))} stimmt, ist unklar: Beim "
            "Setzen oder Drehen galt noch eine Verschiebung, eine Drehung oder die Länge eines "
            "anderen Werkzeugs, ein Programm hatte ihn schon verstellt, die Zeile in MDI hat mit # "
            f"gerechnet oder lief nicht bis zum Ende, oder {_NO_NOTE}."
        )
    if by:
        advice = (
            f"Stimmt er nicht: Die Drehung nimmt in MDI G10 L2 P{system} R0 zurück. Danach "
            f"{_set_anew('X und Y', [system], uses, now)} und neu prüfen."
        )
    else:
        advice = f"Stimmt er nicht, {_set_anew('ihn', [system], uses, now)} und neu prüfen."
    passes = only_passing_by([use for use in uses if use.system == system])
    return " ".join(filter(None, (*texts, passes, advice)))


def _named(axes: Sequence[int]) -> str:
    *some, last = (AXES[axis].upper() for axis in axes)
    return f"{', '.join(some)} und {last}" if some else last


def _shift_of(points: ZeroPoints) -> Vector:
    x, y, z = _values(points, SHIFTS)
    return x, y, z


def _gap(expected: Vector, shift: Vector, system: int, now: ZeroPoints) -> Vector:
    """Nenne, wie weit die Null von dort weg liegt, wo sie mit der erwarteten Verschiebung läge."""
    return _minus(_zero_with(shift, system, now), _zero_with(expected, system, now))


def _zero_with(shift: Vector, system: int, now: ZeroPoints) -> Vector:
    """Nenne, wo die Null läge, wenn diese Verschiebung gälte."""
    return replace(now.offsets(system), g92=shift).zero_point


def _minus(one: Vector, other: Vector) -> Vector:
    return one[0] - other[0], one[1] - other[1], one[2] - other[2]


def _only(shift: Vector, axes: Collection[int]) -> Vector:
    x, y, z = (value if axis in axes else 0.0 for axis, value in enumerate(shift))
    return x, y, z


def _values(points: ZeroPoints, numbers: Sequence[int]) -> tuple[float, ...]:
    return tuple(points[number] for number in numbers)


def _is_shift(shift: Vector) -> bool:
    return not _is_close(shift, _NO_SHIFT)


def _is_nothing(value: float) -> bool:
    return abs(value) <= _SAME


def _is_close(one: Sequence[float], other: Sequence[float]) -> bool:
    return all(_is_nothing(mine - theirs) for mine, theirs in zip(one, other, strict=True))


def _differences(now: Sequence[float], known: Sequence[float]) -> str:
    return _places_off([here - there for here, there in zip(now, known, strict=True)])


def _places_off(way: Sequence[float]) -> str:
    return ", ".join(
        f"{axis.upper()} um {decimal_text(round(distance, 3))} mm"
        for axis, distance in zip(AXES, way, strict=True)
        if not _is_nothing(distance)
    )


def _places(values: Sequence[float]) -> str:
    return ", ".join(
        f"{axis.upper()} {decimal_text(round(value, 3))} mm"
        for axis, value in zip(AXES, values, strict=True)
        if not _is_nothing(value)
    )


def _name(system: int) -> str:
    return COORDINATE_SYSTEMS[system - 1].upper()
