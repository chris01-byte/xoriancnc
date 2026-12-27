"""Fragt vor dem Start nach Nullpunkten, die der Bediener so nicht kennt (ADR-0026).

SAFETY: Nothing that a program has changed goes away by itself, except the choice of the system at
its end. So a question comes up whenever the next program would go somewhere else than it does from
the state the operator knows. Whether it would, the preview finds out by reading it from both.
Everything else is no question: Nobody reads the tenth one.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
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
    rotation_number,
)

ZeroQuestion = Literal["wcs_changed", "shift_changed", "origin_changed"]

_SYSTEMS: Final = range(1, len(COORDINATE_SYSTEMS) + 1)
_NOTHING: Final = ZeroPoints()
_NO_SHIFT: Final[Vector] = (0.0, 0.0, 0.0)
_SAME: Final = 0.001


@dataclass(frozen=True)
class Leftover:
    """Etwas gilt anders, als der Bediener es kennt."""

    code: ZeroQuestion
    numbers: tuple[int, ...]
    """Diese Parameter von LinuxCNC gehören dazu."""
    put_right: tuple[ZeroPoints, ...]
    """So stünde es, wenn nur das hier so wäre, wie er es kennt. Zwei sind es, wenn niemand weiß, an
    welche von zwei Verschiebungen er denkt."""


def leftovers(now: ZeroPoints, known: Known) -> tuple[Leftover, ...]:
    """Nenne alles, was anders gilt. Ob es auf ein Programm ankommt, weiß erst die Vorschau."""
    return tuple(_all_leftovers(now, known))


def _all_leftovers(now: ZeroPoints, known: Known) -> Iterator[Leftover]:
    mine = known.points
    if now.system != mine.system:
        yield Leftover("wcs_changed", (SYSTEM,), (now.taking([SYSTEM], mine),))
    if _is_shift(_shift_of(now)) or known.shifted_systems:
        # Auch eine, die er kennt: Vielleicht nimmt dieses Programm sie zurück.
        yield Leftover("shift_changed", SHIFTS, known.shifted(now))
    if not _is_close(_values(now, SUSPENDED_SHIFTS), _NO_SHIFT):
        put_right = now.taking(SUSPENDED_SHIFTS, _NOTHING)
        yield Leftover("shift_changed", SUSPENDED_SHIFTS, (put_right,))
    changed = now.changed_from(mine) | known.unclear
    for numbers in (*map(numbers_of, _SYSTEMS), *FIXED_PLACES.values()):
        if changed & {*numbers}:
            yield Leftover("origin_changed", numbers, (now.taking(numbers, known.trusted),))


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
        return _another_shift(now, known, uses, is_guess=is_guess)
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


def another_than_by_hand(uses: Sequence[SystemUse], known: Known) -> str | None:
    """Frage, wenn ein Programm in einem anderen System arbeitet als zuletzt der Bediener.

    ``uses`` sind alle, in denen es arbeitet. Ist seines dabei, meint er wohl dieses Programm.
    """
    if not uses or known.last_system in {use.system for use in uses}:
        return None
    first = uses[0]
    if known.expects(first.system):
        return None
    if not first.is_chosen and first.system != known.points.system:
        return None  # Dann gilt ein anderes, als er kennt. Danach fragt schon ``leftovers``.
    return (
        f"Das Programm arbeitet in {_name(first.system)}, von Hand gewählt oder gesetzt ist "
        f"zuletzt {_name(known.last_system)}. Liegt der Nullpunkt für dieses Teil dort, fährt es "
        "an die falsche Stelle."
    )


def _another_system(now: int, expected: int) -> str:
    why = (
        "LinuxCNC stellt am Ende jedes Programms auf G54 zurück."
        if now == 1
        else "Nach einem „Stopp“ bleibt das zuletzt benutzte stehen."
    )
    return f"Zuletzt galt {_name(expected)}, jetzt gilt {_name(now)}. {why}"


def _another_shift(
    now: ZeroPoints, known: Known, uses: Sequence[SystemUse], *, is_guess: bool
) -> str:
    """Erkläre, warum ein Programm vielleicht nicht so verschoben fährt, wie der Bediener denkt."""
    question = _ShiftQuestion(now, known, uses, is_guess=is_guess)
    if is_guess or not question.says_something:
        # Dann ist nicht zu sehen, auf welches System es ankommt, und er erfährt es von allen.
        others = known.shifted_systems - {use.system for use in uses}
        more = (SystemUse(system, 1, is_chosen=True) for system in sorted(others))
        question = _ShiftQuestion(now, known, (*uses, *more), is_guess=is_guess)
    return str(question)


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

    @property
    def is_off(self) -> bool:
        """Melde, ob sie überhaupt einmal woanders liegt."""
        return _is_shift(self.first) or _is_shift(self.last)

    def __str__(self) -> str:
        if not _is_shift(self.last):
            return f"zuerst woanders: {_places_off(self.first)}"
        pairs = zip(self.first, self.last, strict=True)
        if all(abs(first) <= _SAME or abs(first - last) <= _SAME for first, last in pairs):
            return f"woanders: {_places_off(self.last)}"
        return f"woanders: zuerst {_places_off(self.first)}, dann {_places_off(self.last)}"


class _ShiftQuestion:
    """Die Frage nach einer Verschiebung, für alle Systeme, in denen ein Programm arbeitet.

    SAFETY: Whatever he confirms here, he knows from then on in each of these systems, and nobody
    asks again. So it names every one in which zero is not where he knows it, for the beginning of
    the program and for its end, and every shift that he has typed and that is gone.
    """

    def __init__(
        self, now: ZeroPoints, known: Known, uses: Sequence[SystemUse], *, is_guess: bool
    ) -> None:
        self._now, self._known, self._uses, self._is_guess = now, known, uses, is_guess
        self._in_force = _shift_of(now)
        self._zeros = [self._zero_for(use) for use in uses]
        self._off = [zero for zero in self._zeros if zero.is_off]
        taken = {axis for use in uses for axis in use.without_shift}
        for_good = {axis for use in uses for axis in use.without_shift - {*use.returning_shift}}
        self._taken_back = _only(self._in_force, taken)
        """So viel davon nimmt das Programm selbst zurück."""
        self._for_good = _only(self._in_force, for_good)
        """Und so viel, ohne es wieder zurückzuholen."""
        self._unclear = [
            use.system for use in uses if known.unclear_shift & {*numbers_of(use.system)}
        ]
        self._lost = self._typed_and_gone()

    @property
    def says_something(self) -> bool:
        """Melde, ob es für diese Systeme etwas zu sagen gibt."""
        return any((_is_shift(self._in_force), self._off, self._unclear, _is_shift(self._lost)))

    def __str__(self) -> str:
        return " ".join(filter(None, (*self._what_holds(), self._advice())))

    def _what_holds(self) -> Iterator[str]:
        """Sage, welche Verschiebung gilt, woher sie kommt und wo die Null dadurch liegt."""
        holds = _places(self._in_force) or "keine"
        if self._unclear:
            yield (
                f"Ob für {' und '.join(map(_name, self._unclear))} eine Verschiebung gelten soll "
                "(G52 oder G92), ist unklar: Die letzte Zeile dazu in MDI lief nicht bis zum Ende, "
                "ihre Antwort ging verloren, oder sie hat mit # gerechnet. Jetzt gilt "
                f"{holds}."
            )
            yield self._what_the_program_does("sie")
        elif how := self._what_became_of_it(holds):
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
            by_a_program = self._what_a_program_left()
            where = "" if by_a_program else ", in jedem Koordinatensystem"
            yield f"Alles ist um {holds} verschoben (G52 oder G92){where}."
            yield by_a_program
            yield self._what_the_program_does("das")
        if _is_shift(self._lost):
            yield "Zuletzt eingegeben oder bestätigt war eine Verschiebung um"
            yield f"{_places(self._lost)} (G52 oder G92). Ein Programm hat sie seither geändert"
            yield "oder zurückgenommen."
        if self._is_said_for_all():
            return
        for zero in self._off:
            if _is_shift(zero.known):
                yield f"Für {_name(zero.system)} galt davor eine um {_places(zero.known)}. Der"
                yield f"Nullpunkt liegt dadurch {zero}."
            else:
                yield f"Der Nullpunkt {_name(zero.system)} liegt dadurch {zero}."

    def _what_became_of_it(self, holds: str) -> str:
        """Sage, was aus der Verschiebung geworden ist, die er überall kennt. Leer: Es kommt noch
        eine andere dazu, oder er kennt eines der Systeme ohne."""
        if not (self._off and all(_is_shift(zero.known) for zero in self._off)):
            return ""
        if _is_shift(self._lost):
            return ""
        if not _is_shift(self._in_force):
            return "Ein Programm oder jemand in MDI hat sie zurückgenommen."
        if _is_shift(self._taken_back):
            is_the_same = all(_is_close(zero.known, self._in_force) for zero in self._off)
            return self._what_the_program_does("sie") if is_the_same else ""
        if self._is_guess:
            return ""
        return f"Jetzt gilt {holds}. {self._what_a_program_left()}".rstrip()

    def _is_said_for_all(self) -> bool:
        """Melde, ob der erste Satz schon für jedes System sagt, wo die Null liegt."""
        everywhere = [
            _gap(_NO_SHIFT, self._in_force, zero.system, self._now) for zero in self._zeros
        ]
        named = self._unclear or [zero.system for zero in self._zeros]
        return all(
            zero.system in named and _is_close(zero.first, gap) and _is_close(zero.last, gap)
            for zero, gap in zip(self._zeros, everywhere, strict=True)
        )

    def _zero_for(self, use: SystemUse) -> _Zero:
        his, now, known = self._known.shift_in(use.system), self._now, self._known
        first, last = (
            _gap(_where_clear(use.system, his, shift, now, known), shift, use.system, now)
            for shift in (use.shift_from(self._in_force), use.shift_left_from(self._in_force))
        )
        return _Zero(use.system, _where_clear(use.system, his, _NO_SHIFT, now, known), first, last)

    def _typed_and_gone(self) -> Vector:
        """Nenne eine Verschiebung, mit der er vielleicht rechnet und die nicht mehr gilt."""
        gone, known = [0.0, 0.0, 0.0], self._known
        for use in self._uses:
            typed = known.typed_in(use.system)
            for axis, number in enumerate(numbers_of(use.system)[:3]):
                is_clear = number in known.typed and number not in known.unclear_shift
                if is_clear and abs(typed[axis] - self._in_force[axis]) > _SAME:
                    gone[axis] = typed[axis]
        return gone[0], gone[1], gone[2]

    def _what_a_program_left(self) -> str:
        """Sage, was davon ein Programm stehen ließ, leer, wenn der Bediener alles kennt."""
        mine = _shift_of(self._known.points)
        foreign = _only(
            self._in_force, {a for a in range(3) if abs(self._in_force[a] - mine[a]) > _SAME}
        )
        if not _is_shift(foreign):
            return ""
        what = "Das" if _is_close(foreign, self._in_force) else f"{_places(foreign)} davon"
        return f"{what} hat ein Programm stehen lassen, nach einem „Stopp“ oder an seinem Ende."

    def _what_the_program_does(self, it: str) -> str:
        """Sage, ob dieses Programm sie zurücknimmt."""
        if self._is_guess and _is_shift(self._in_force):
            return f"Ob dieses Programm {it} zurücknimmt, ist ohne Vorschau nicht zu sehen."
        if not _is_shift(self._taken_back):
            return ""
        does = []
        for_a_while = _minus(self._taken_back, self._for_good)
        for shift, how in ((self._for_good, ""), (for_a_while, "zeitweise ")):
            if _is_shift(shift):
                what = it if _is_close(shift, self._in_force) else f"{_places(shift)} davon"
                does.append(f"{what} {how}zurück")
        return f"Dieses Programm nimmt {' und '.join(does)}."

    def _advice(self) -> str:
        """Rate zu etwas, nach dem alles so liegt, wie er es meint.

        SAFETY: Each one ends with another check. Whoever follows it, is right in the end, or he is
        asked again.
        """
        if self._unclear:
            return "Stimmt das nicht, in MDI G92.1 oder das richtige G52 eingeben und neu prüfen."
        anew = "in MDI G92.1 eingeben, " if _is_shift(self._in_force) else ""
        is_lost, known = _is_shift(self._lost), self._known
        his = [
            known.typed_in(use.system) if is_lost else known.shift_in(use.system)
            for use in self._uses
        ]
        is_undone = any(
            shift[axis]
            for use, shift in zip(self._uses, his, strict=True)
            for axis in use.without_shift
        )
        # LinuxCNC kennt nur eine für alle Systeme, und das Programm darf sie nicht selbst ändern.
        is_one = not is_undone and all(_is_close(shift, his[0]) for shift in his)
        if is_one and _is_shift(his[0]) and is_lost != bool(self._off):
            line = _line_for(his[0], self._in_force)
            if is_lost:
                return f"Soll sie gelten, in MDI {line} eingeben und neu prüfen."
            return (
                f"Soll sie wieder gelten, in MDI {line} eingeben und neu prüfen. Stimmt der "
                f"Nullpunkt ohne sie nicht, {anew}{self._set_anew('ihn')} und neu prüfen."
            )
        if anew and not any(map(_is_shift, (*his, self._taken_back))):
            return "Soll das nicht gelten, in MDI G92.1 eingeben und neu prüfen."
        return f"Stimmt das nicht, {anew}{self._set_anew('den Nullpunkt')} und neu prüfen."

    def _set_anew(self, what: str) -> str:
        systems = [one.system for one in self._off or self._uses]
        return _set_anew(what, systems, self._uses, self._now)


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
        if wanted or abs(now) > _SAME
    )
    return " ".join(("G21 G52", *words))


def _plain(value: float) -> float:
    return 0.0 if abs(value) <= _SAME else value


def _brought_back(now: ZeroPoints) -> str:
    amounts = _places([now[number] for number in SUSPENDED_SHIFTS])
    return (
        f"Das Programm holt mit G92.3 eine Verschiebung zurück, die mit G92.2 ausgesetzt ist: "
        f"{amounts}. Soll sie nicht gelten, in MDI G92.1 eingeben und neu prüfen."
    )


def _moved_origin(system: int, now: ZeroPoints, known: Known, uses: Sequence[SystemUse]) -> str:
    """Sage, um wie viel ein Nullpunkt woanders liegt, als der Bediener ihn kennt."""
    name, numbers = _name(system), numbers_of(system)[:3]
    unclear = [axis for axis in range(3) if numbers[axis] in known.unclear]
    expected = [now[n] if n in known.unclear else known.points[n] for n in numbers]
    differences = _differences(_values(now, numbers), expected)
    turned = now[rotation_number(system)] - known.points[rotation_number(system)]
    by = "" if abs(turned) <= _SAME else f"gedreht um {decimal_text(round(turned, 3))}°"
    texts = []
    if differences or by:
        moved = ", ".join(filter(None, (differences, by)))
        texts.append(f"Der Nullpunkt {name} ist verstellt: {moved}. Das war ein Programm.")
    if unclear:
        texts.append(
            f"Ob der Nullpunkt {name} in {_named(unclear)} stimmt, ist unklar: Beim Setzen "
            "oder Drehen galt noch eine Verschiebung, eine Drehung oder die Länge eines anderen "
            "Werkzeugs, ein Programm hatte ihn schon verstellt, die Zeile in MDI hat mit # "
            "gerechnet, oder sie lief nicht bis zum Ende."
        )
    if by:
        advice = (
            f"Stimmt er nicht: Die Drehung nimmt in MDI G10 L2 P{system} R0 zurück. Danach "
            f"{_set_anew('X und Y', [system], uses, now)} und neu prüfen."
        )
    else:
        advice = f"Stimmt er nicht, {_set_anew('ihn', [system], uses, now)} und neu prüfen."
    return " ".join((*texts, advice))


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


def _is_close(one: Sequence[float], other: Sequence[float]) -> bool:
    return all(abs(mine - theirs) <= _SAME for mine, theirs in zip(one, other, strict=True))


def _differences(now: Sequence[float], known: Sequence[float]) -> str:
    return _places_off([here - there for here, there in zip(now, known, strict=True)])


def _places_off(way: Sequence[float]) -> str:
    return ", ".join(
        f"{axis.upper()} um {decimal_text(round(distance, 3))} mm"
        for axis, distance in zip(AXES, way, strict=True)
        if abs(distance) > _SAME
    )


def _places(values: Sequence[float]) -> str:
    return ", ".join(
        f"{axis.upper()} {decimal_text(round(value, 3))} mm"
        for axis, value in zip(AXES, values, strict=True)
        if abs(value) > _SAME
    )


def _name(system: int) -> str:
    return COORDINATE_SYSTEMS[system - 1].upper()
