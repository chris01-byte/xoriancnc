"""Fragt vor dem Start nach Nullpunkten, die der Bediener so nicht kennt (ADR-0026).

SAFETY: Nothing that a program has changed goes away by itself, except the choice of the system at
its end. So a question comes up whenever the next program would go somewhere else than it does from
the state the operator knows. Whether it would, the preview finds out by reading it from both.
Everything else is no question: Nobody reads the tenth one.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Final, Literal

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
    origin_number,
    rotation_number,
)

ZeroQuestion = Literal["wcs_changed", "shift_changed", "origin_changed"]

_SYSTEMS: Final = range(1, len(COORDINATE_SYSTEMS) + 1)
_NOTHING: Final = ZeroPoints()
_SAME: Final = 0.001


@dataclass(frozen=True)
class Leftover:
    """Etwas gilt anders, als der Bediener es kennt."""

    code: ZeroQuestion
    numbers: tuple[int, ...]
    """Diese Parameter von LinuxCNC gehören dazu."""
    put_right: ZeroPoints
    """So stünde es, wenn nur das hier so wäre, wie er es kennt."""
    text: str


def leftovers(now: ZeroPoints, known: Known) -> tuple[Leftover, ...]:
    """Nenne alles, was anders gilt. Ob es auf ein Programm ankommt, weiß erst die Vorschau."""
    return tuple(_all_leftovers(now, known))


def _all_leftovers(now: ZeroPoints, known: Known) -> Iterator[Leftover]:
    believed = known.believed
    if now.system != believed.system:
        put_right = now.taking([SYSTEM], believed)
        text = _another_system(now.system, believed.system)
        yield Leftover("wcs_changed", (SYSTEM,), put_right, text)
    for numbers, text in (
        (SHIFTS, _shifted(now, known)),
        (SUSPENDED_SHIFTS, _brought_back(now)),
    ):
        if any(now[number] for number in numbers):
            put_right = now.taking(numbers, _NOTHING)
            yield Leftover("shift_changed", numbers, put_right, text)
    changed = now.changed_from(believed)
    for system in _SYSTEMS:
        numbers = numbers_of(system)
        if changed & {*numbers}:
            code, text = _moved_origin(system, now, known)
            put_right = now.taking(numbers, believed)
            yield Leftover(code, numbers, put_right, text)
    for fixed, places in FIXED_PLACES.items():
        if changed & {*places}:
            put_right = now.taking(places, believed)
            differences = _differences(_values(now, places), _values(believed, places))
            text = (
                f"Die Stelle, an die G{fixed} fährt, ist verstellt: {differences}. Das war ein "
                f"Programm mit G{fixed}.1. Stimmt sie nicht, an die richtige fahren, in MDI "
                f"G{fixed}.1 eingeben und neu prüfen."
            )
            yield Leftover("origin_changed", places, put_right, text)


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


def _shifted(now: ZeroPoints, known: Known) -> str:
    where = f"Alles ist um {_places(now, SHIFTS)} verschoben (G52 oder G92)"
    if _is_close(_values(now, SHIFTS), _values(known.points, SHIFTS)):
        return (
            f"{where}, auch in Koordinatensystemen, deren Nullpunkt ohne sie gesetzt ist. Soll die "
            "Verschiebung nicht gelten, in MDI G92.1 eingeben. Danach jeden Nullpunkt neu setzen, "
            "der mit ihr gesetzt ist, und neu prüfen."
        )
    return (
        f"{where}. Das hat ein Programm stehen lassen, nach einem „Stopp“ oder an seinem Ende. "
        "Soll es nicht gelten, in MDI G92.1 eingeben. Ist der Nullpunkt seither neu gesetzt, "
        "danach auch ihn noch einmal setzen. Dann neu prüfen."
    )


def _brought_back(now: ZeroPoints) -> str:
    return (
        "Das Programm holt mit G92.3 eine Verschiebung zurück, die ein früheres ausgesetzt hat: "
        f"{_places(now, SUSPENDED_SHIFTS)}."
    )


def _moved_origin(system: int, now: ZeroPoints, known: Known) -> tuple[ZeroQuestion, str]:
    """Erkläre, warum die Null woanders liegt, als der Bediener sie kennt."""
    name, here = _name(system), now.taking(SHIFTS, _NOTHING).zero_of(system)
    expected = known.believed.zero_of(system)
    for shift in (now, known.points):
        shifted = now.taking(SHIFTS, shift).zero_of(system)
        if any(_values(shift, SHIFTS)) and _is_close(shifted, expected):
            # Nullpunkt und Verschiebung zusammen stimmen, der Nullpunkt allein nicht.
            how = (
                "Dieses Programm nimmt sie zurück."
                if shift is now
                else "Ein Programm oder jemand in MDI hat sie zurückgenommen."
            )
            off = _differences(here, expected)
            return "shift_changed", (
                f"Der Nullpunkt {name} ist zusammen mit der Verschiebung um "
                f"{_places(shift, SHIFTS)} gesetzt (G52 oder G92). {how} Ohne sie liegt er "
                f"daneben: {off}. Stimmt das nicht, in MDI G92.1 eingeben, "
                "den Nullpunkt neu setzen und neu prüfen."
            )
    # Zählt er mit G52 von diesem Nullpunkt aus, geht es um den ohne die Verschiebung.
    carried = (known.carried.get(origin_number(system, axis), 0.0) for axis in range(3))
    differences = _differences(here, [e - c for e, c in zip(expected, carried, strict=True)])
    turned = now[rotation_number(system)] - known.points[rotation_number(system)]
    if abs(turned) > _SAME:
        by = f"gedreht um {decimal_text(round(turned, 3))}°"
        return "origin_changed", (
            f"Der Nullpunkt {name} ist verstellt: {', '.join(filter(None, (differences, by)))}. "
            f"Das war ein Programm. Stimmt er nicht: Die Drehung nimmt in MDI G10 L2 P{system} R0 "
            "zurück. Danach X und Y neu setzen und neu prüfen."
        )
    return "origin_changed", (
        f"Der Nullpunkt {name} ist verstellt: {differences}. Das war ein Programm, oder beim "
        "Setzen galt noch eine Verschiebung, eine Drehung oder die Länge eines anderen Werkzeugs. "
        "Stimmt er nicht, neu setzen und neu prüfen."
    )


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


def _places(points: ZeroPoints, numbers: Sequence[int]) -> str:
    return ", ".join(
        f"{axis.upper()} {decimal_text(round(points[number], 3))} mm"
        for axis, number in zip(AXES, numbers, strict=True)
        if points[number]
    )


def _name(system: int) -> str:
    return COORDINATE_SYSTEMS[system - 1].upper()
