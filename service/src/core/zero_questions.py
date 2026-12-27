"""Fragt vor dem Start nach Nullpunkten, die der Bediener so nicht kennt (ADR-0026).

SAFETY: Nothing that a program has changed goes away by itself, except the choice of the system at
its end. So a question comes up whenever the next program would go somewhere else than it does from
the state the operator knows. Whether it would, the preview finds out by reading it from both.
Everything else is no question: Nobody reads the tenth one.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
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
    FirstSystem,
    Known,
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


@dataclass(frozen=True)
class Use:
    """Was ein Programm mit den Nullpunkten macht."""

    systems: tuple[int, ...]
    """In diesen Nullpunktsystemen arbeitet es."""
    keeps_shift: bool | None
    """Es fährt mit der Verschiebung, die beim Start gilt. ``None``: Ohne Vorschau weiß das
    niemand."""


def leftovers(now: ZeroPoints, known: Known) -> tuple[Leftover, ...]:
    """Nenne alles, was anders gilt. Ob es auf ein Programm ankommt, weiß erst die Vorschau."""
    return tuple(_all_leftovers(now, known))


def _all_leftovers(now: ZeroPoints, known: Known) -> Iterator[Leftover]:
    mine = known.points
    if now.system != mine.system:
        yield Leftover("wcs_changed", (SYSTEM,), now.taking([SYSTEM], mine))
    if not _is_close(_shift_of(now), _NO_SHIFT) or known.amounts or known.tied:
        # Auch die eigene: Vielleicht nimmt dieses Programm sie zurück.
        yield Leftover("shift_changed", SHIFTS, known.shifted(now))
    if not _is_close(_values(now, SUSPENDED_SHIFTS), _NO_SHIFT):
        put_right = now.taking(SUSPENDED_SHIFTS, _NOTHING)
        yield Leftover("shift_changed", SUSPENDED_SHIFTS, put_right)
    changed = now.changed_from(mine) | known.unclear
    for numbers in (*map(numbers_of, _SYSTEMS), *FIXED_PLACES.values()):
        if changed & {*numbers}:
            yield Leftover("origin_changed", numbers, now.taking(numbers, known.trusted))


def explain(one: Leftover, now: ZeroPoints, known: Known, use: Use) -> str:
    """Sage dem Bediener, was anders ist und was er tun kann."""
    if one.numbers == (SYSTEM,):
        return _another_system(now.system, known.points.system)
    if one.numbers == SHIFTS:
        return _another_shift(now, known, use)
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


def another_than_by_hand(
    first: FirstSystem | None, systems: Sequence[int], known: Known
) -> str | None:
    """Frage, wenn ein Programm in einem anderen System arbeitet als zuletzt der Bediener.

    ``systems`` sind alle, in denen es arbeitet. Ist seines dabei, meint er wohl dieses Programm.
    """
    if first is None or known.expects(first.system) or known.last_system in systems:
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


def _another_shift(now: ZeroPoints, known: Known, use: Use) -> str:
    """Erkläre, warum ein Programm nicht so verschoben fährt, wie der Bediener es kennt."""
    in_force = _shift_of(now)
    is_shifted = not _is_close(in_force, _NO_SHIFT)
    his = {system: known.shift_in(system) for system in _SYSTEMS}
    used = [system for system in use.systems if any(his[system])]
    concerned = used or [system for system in _SYSTEMS if any(his[system])]
    is_kept = use.keeps_shift is not False
    if is_shifted and (not concerned or (is_kept and len(used) < len(use.systems))):
        where = f"Alles ist um {_places(in_force)} verschoben (G52 oder G92)"
        if _is_close(in_force, _shift_of(known.points)):
            return (
                f"{where}, auch in Koordinatensystemen, deren Nullpunkt ohne sie gesetzt ist. Soll "
                "die Verschiebung nicht gelten, in MDI G92.1 eingeben. Danach jeden Nullpunkt neu "
                "setzen, der mit ihr gesetzt ist, und neu prüfen."
            )
        return (
            f"{where}. Das hat ein Programm stehen lassen, nach einem „Stopp“ oder an seinem Ende. "
            "Soll es nicht gelten, in MDI G92.1 eingeben. Ist der Nullpunkt seither neu gesetzt, "
            "danach auch ihn noch einmal setzen. Dann neu prüfen."
        )
    kept = in_force if is_kept else _NO_SHIFT
    missing = [system for system in concerned if not _is_close(his[system], kept)]
    how = "Ein Programm oder jemand in MDI hat sie zurückgenommen."
    if missing and is_shifted and is_kept:
        how = f"Jetzt gilt {_places(kept)}."
    elif is_shifted:
        how = "Dieses Programm nimmt sie zurück."
    where = "Der Nullpunkt liegt dadurch woanders"
    if not missing:
        # Beim Start gilt noch, was er kennt. Also ändert erst das Programm etwas daran.
        missing, kept = concerned, _NO_SHIFT
        if use.keeps_shift is None:
            how = "Ob dieses Programm sie zurücknimmt, ist ohne Vorschau nicht zu sehen."
            where = "Dann läge der Nullpunkt woanders"
    off = {
        system: _differences(_zero_with(kept, system, now), _zero_with(his[system], system, now))
        for system in missing
    }
    first, *others = missing
    also = "".join(f" Dasselbe gilt für {_name(system)}: {off[system]}." for system in others)
    return (
        f"Für {_name(first)} galt zuletzt eine Verschiebung um {_places(his[first])} (G52 oder "
        f"G92). {how} {where}: {off[first]}.{also} Stimmt das nicht, in MDI G92.1 eingeben, den "
        "Nullpunkt neu setzen und neu prüfen."
    )


def _brought_back(now: ZeroPoints) -> str:
    return (
        "Das Programm holt mit G92.3 eine Verschiebung zurück, die ein früheres ausgesetzt hat: "
        f"{_places(_values(now, SUSPENDED_SHIFTS))}."
    )


def _moved_origin(system: int, now: ZeroPoints, known: Known) -> str:
    """Sage, um wie viel ein Nullpunkt woanders liegt, als der Bediener ihn kennt."""
    name, numbers = _name(system), numbers_of(system)[:3]
    unclear = [AXES[axis].upper() for axis in range(3) if numbers[axis] in known.unclear]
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
            f"Ob der Nullpunkt {name} in {' und '.join(unclear)} stimmt, ist unklar: Beim Setzen "
            "oder Drehen galt noch eine Verschiebung, eine Drehung oder die Länge eines anderen "
            "Werkzeugs, oder die Zeile in MDI hat mit # gerechnet."
        )
    texts.append(
        f"Stimmt er nicht: Die Drehung nimmt in MDI G10 L2 P{system} R0 zurück. Danach X und Y neu "
        "setzen und neu prüfen."
        if by
        else "Stimmt er nicht, neu setzen und neu prüfen."
    )
    return " ".join(texts)


def _shift_of(points: ZeroPoints) -> Vector:
    x, y, z = _values(points, SHIFTS)
    return x, y, z


def _zero_with(shift: Vector, system: int, now: ZeroPoints) -> Vector:
    """Nenne, wo die Null läge, wenn diese Verschiebung gälte."""
    return replace(now.offsets(system), g92=shift).zero_point


def _values(points: ZeroPoints, numbers: Sequence[int]) -> tuple[float, ...]:
    return tuple(points[number] for number in numbers)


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
