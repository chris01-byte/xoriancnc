"""Fragt vor dem Start nach Nullpunkten, die der Bediener so nicht kennt (ADR-0026).

SAFETY: Nothing that a program has changed goes away by itself, except the choice of the system at
its end. So a question comes up whenever the next program would go somewhere else than it does from
the state the operator knows. Whether it would, the preview finds out by reading it from both.
Everything else is no question: Nobody reads the tenth one.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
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
    put_right: ZeroPoints
    """So stünde es, wenn nur das hier so wäre, wie er es kennt."""


def leftovers(now: ZeroPoints, known: Known) -> tuple[Leftover, ...]:
    """Nenne alles, was anders gilt. Ob es auf ein Programm ankommt, weiß erst die Vorschau."""
    return tuple(_all_leftovers(now, known))


def _all_leftovers(now: ZeroPoints, known: Known) -> Iterator[Leftover]:
    mine = known.points
    if now.system != mine.system:
        yield Leftover("wcs_changed", (SYSTEM,), now.taking([SYSTEM], mine))
    if _is_shift(_shift_of(now)) or known.amounts or known.tied or known.unclear_shift:
        # Auch die eigene: Vielleicht nimmt dieses Programm sie zurück.
        yield Leftover("shift_changed", SHIFTS, known.shifted(now))
    if not _is_close(_values(now, SUSPENDED_SHIFTS), _NO_SHIFT):
        put_right = now.taking(SUSPENDED_SHIFTS, _NOTHING)
        yield Leftover("shift_changed", SUSPENDED_SHIFTS, put_right)
    changed = now.changed_from(mine) | known.unclear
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
    return _moved_origin(system, now, known)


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
    """Erkläre, warum ein Programm nicht so verschoben fährt, wie der Bediener es kennt.

    SAFETY: Whatever he confirms here, he knows from then on in every system that the program works
    in, and nobody asks again. So it has to name each of them where zero is not where he expects it.
    """
    in_force = _shift_of(now)
    his = {system: known.shift_in(system) for system in _SYSTEMS if any(known.shift_in(system))}
    used = {use.system: use.shift_from(in_force) for use in uses}
    unclear = [system for system in _SYSTEMS if known.unclear_shift & {*numbers_of(system)}]
    if his or _is_shift(in_force):  # Sonst ginge es nur noch darum, gleich in welchem.
        unclear = [system for system in used if system in unclear]
    missing = [
        system
        for system, shift in used.items()
        if system in his and system not in unclear and not _is_close(his[system], shift)
    ]
    moved = "".join(
        f" Für {_name(system)} galt zuletzt eine Verschiebung um {_places(his[system])}. Der "
        f"Nullpunkt liegt dadurch woanders: {_way(his[system], used[system], system, now)}."
        for system in missing
    )
    without = [s for s, shift in used.items() if _is_shift(shift) and s not in {*his, *unclear}]
    if unclear:
        holds = _places(in_force) if _is_shift(in_force) else "keine"
        also = f", auch in {' und '.join(map(_name, without))}" if without else ""
        return (
            f"Ob für {' und '.join(map(_name, unclear))} eine Verschiebung gelten soll (G52 oder "
            "G92), ist unklar: Die letzte Zeile dazu in MDI lief nicht bis zum Ende, ihre Antwort "
            f"ging verloren, oder sie hat mit # gerechnet. Jetzt gilt {holds}{also}.{moved} Stimmt "
            "das nicht, in MDI G92.1 oder das richtige G52 eingeben und neu prüfen."
        )
    if not his or without:
        return _shifted_altogether(in_force, known, moved)
    concerned = [use for use in uses if use.system in his]
    changes = [
        use.system
        for use in concerned
        if any(his[use.system][axis] for axis in (*use.own_shift, *use.changing_shift))
    ]
    where = "Der Nullpunkt liegt dadurch woanders"
    # Ohne ``missing`` gilt beim Start noch, was er kennt.
    instead = used if missing else dict.fromkeys(his, _NO_SHIFT)
    first, *others = missing or changes or [use.system for use in concerned] or his
    if not missing and not changes and _is_shift(in_force):
        if not is_guess:
            return _shifted_altogether(in_force, known)
        how = "Ob dieses Programm sie zurücknimmt, ist ohne Vorschau nicht zu sehen."
        where = "Dann läge der Nullpunkt woanders"
    elif _is_shift(in_force) and not _is_shift(instead[first]):
        how = "Dieses Programm nimmt sie zurück."
    elif _is_shift(instead[first]):
        how = f"Jetzt gilt {_places(instead[first])}."
    else:
        how = "Ein Programm oder jemand in MDI hat sie zurückgenommen."
    off = {system: _way(his[system], instead[system], system, now) for system in (first, *others)}
    also = "".join(f" Dasselbe gilt für {_name(system)}: {off[system]}." for system in others)
    advice = "Stimmt das nicht, in MDI G92.1 eingeben, den Nullpunkt neu setzen und neu prüfen."
    if missing and _helps_to_shift_again(his, uses):
        advice = (
            f"Soll sie wieder gelten, in MDI {_line_for(his[first], in_force)} eingeben. Sonst "
            "dort G92.1 eingeben und den Nullpunkt neu setzen. Danach neu prüfen."
        )
    return (
        f"Für {_name(first)} galt zuletzt eine Verschiebung um {_places(his[first])} (G52 oder "
        f"G92). {how} {where}: {off[first]}.{also} {advice}"
    )


def _helps_to_shift_again(his: Mapping[int, Vector], uses: Sequence[SystemUse]) -> bool:
    """Melde, ob danach alles stimmt, wenn er seine Verschiebung noch einmal eingibt.

    LinuxCNC kennt nur eine für alle Systeme, und das Programm darf sie nicht selbst ändern.
    """
    wanted = [his.get(use.system, _NO_SHIFT) for use in uses]
    is_undone = any(
        shift[axis]
        for use, shift in zip(uses, wanted, strict=True)
        for axis in (*use.own_shift, *use.changing_shift)
    )
    return not is_undone and all(_is_close(shift, wanted[0]) for shift in wanted)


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


def _shifted_altogether(in_force: Vector, known: Known, moved: str = "") -> str:
    """Es gilt eine Verschiebung, mit der er hier nicht rechnet. ``moved``: Was sich in Systemen
    verschiebt, in denen er mit einer anderen rechnet."""
    where = f"Alles ist um {_places(in_force)} verschoben (G52 oder G92)"
    if _is_close(in_force, _shift_of(known.points)):
        return (
            f"{where}, auch in Koordinatensystemen, deren Nullpunkt ohne sie gesetzt ist.{moved} "
            "Soll die Verschiebung nicht gelten, in MDI G92.1 eingeben. Danach jeden Nullpunkt neu "
            "setzen, der mit ihr gesetzt ist, und neu prüfen."
        )
    return (
        f"{where}. Das hat ein Programm stehen lassen, nach einem „Stopp“ oder an seinem Ende."
        f"{moved} Soll es nicht gelten, in MDI G92.1 eingeben. Ist der Nullpunkt seither neu "
        "gesetzt, danach auch ihn noch einmal setzen. Dann neu prüfen."
    )


def _brought_back(now: ZeroPoints) -> str:
    return (
        "Das Programm holt mit G92.3 eine Verschiebung zurück, die ein früheres ausgesetzt hat: "
        f"{_places(_values(now, SUSPENDED_SHIFTS))}."
    )


def _moved_origin(system: int, now: ZeroPoints, known: Known) -> str:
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
            "Werkzeugs, die Zeile in MDI hat mit # gerechnet, oder sie lief nicht bis zum Ende."
        )
    if by:
        advice = (
            f"Stimmt er nicht: Die Drehung nimmt in MDI G10 L2 P{system} R0 zurück. Danach X und Y "
            "neu setzen und neu prüfen."
        )
    elif any(_is_foreign_shift(axis, now, known) for axis in unclear):
        # Sonst nullt er in MDI noch einmal unter ihr, und danach ist es genauso unklar.
        advice = (
            "Stimmt er nicht: Zuerst in MDI G92.1 eingeben, denn es gilt eine Verschiebung um "
            f"{_places(_shift_of(now))} (G52 oder G92). Danach neu setzen und neu prüfen."
        )
    else:
        advice = "Stimmt er nicht, neu setzen und neu prüfen."
    return " ".join((*texts, advice))


def _is_foreign_shift(axis: int, now: ZeroPoints, known: Known) -> bool:
    """Melde, ob in dieser Achse eine Verschiebung gilt, von der er nichts weiß."""
    shift = now[SHIFTS[axis]]
    return abs(shift) > _SAME and abs(shift - known.points[SHIFTS[axis]]) > _SAME


def _named(axes: Sequence[int]) -> str:
    return " und ".join(AXES[axis].upper() for axis in axes)


def _shift_of(points: ZeroPoints) -> Vector:
    x, y, z = _values(points, SHIFTS)
    return x, y, z


def _way(expected: Vector, shift: Vector, system: int, now: ZeroPoints) -> str:
    """Nenne, wie weit die Null von dort weg liegt, wo sie mit der erwarteten Verschiebung läge."""
    return _differences(_zero_with(shift, system, now), _zero_with(expected, system, now))


def _zero_with(shift: Vector, system: int, now: ZeroPoints) -> Vector:
    """Nenne, wo die Null läge, wenn diese Verschiebung gälte."""
    return replace(now.offsets(system), g92=shift).zero_point


def _values(points: ZeroPoints, numbers: Sequence[int]) -> tuple[float, ...]:
    return tuple(points[number] for number in numbers)


def _is_shift(shift: Vector) -> bool:
    return not _is_close(shift, _NO_SHIFT)


def _is_close(one: Sequence[float], other: Sequence[float]) -> bool:
    return all(abs(mine - theirs) <= _SAME for mine, theirs in zip(one, other, strict=True))


def _differences(now: Sequence[float], known: Sequence[float]) -> str:
    return ", ".join(
        f"{axis.upper()} um {decimal_text(round(here - there, 3))} mm"
        for axis, here, there in zip(AXES, now, known, strict=True)
        if abs(here - there) > _SAME
    )


def _places(values: Sequence[float]) -> str:
    return ", ".join(
        f"{axis.upper()} {decimal_text(round(value, 3))} mm"
        for axis, value in zip(AXES, values, strict=True)
        if abs(value) > _SAME
    )


def _name(system: int) -> str:
    return COORDINATE_SYSTEMS[system - 1].upper()
