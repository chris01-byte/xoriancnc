"""Fragt vor dem Start nach Nullpunkten, die der Bediener so nicht kennt (ADR-0026).

SAFETY: Nothing that a program has changed goes away by itself, except the choice of the system at
its end. So a question comes up whenever the next program calculates with something the operator has
neither set nor confirmed. What it sets itself before, or does not use at all, is no question:
Nobody reads the tenth one.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import Final, Literal

from core.preview.job import PreviewError, Summary
from core.state_machine import AXES, COORDINATE_SYSTEMS
from core.texts import decimal_text
from core.zero_points import (
    FIXED_PLACES,
    SHIFTS,
    SUSPENDED_SHIFTS,
    FirstSystem,
    Known,
    ZeroPoints,
    numbers_of,
    rotation_number,
)

ZeroQuestion = Literal["wcs_changed", "shift_changed", "origin_changed"]
_Lines = Mapping[int, int | None]

_SYSTEMS: Final = range(1, len(COORDINATE_SYSTEMS) + 1)


def used_numbers(preview: Summary | PreviewError, now: ZeroPoints) -> _Lines:
    """Nenne je Parameter die erste Zeile, die damit rechnet. Ohne Vorschau kann es alles sein."""
    if isinstance(preview, Summary):
        return dict(preview.zero_use)
    return dict.fromkeys((*SHIFTS, *numbers_of(now.system)))


def first_system(preview: Summary | PreviewError, now: ZeroPoints) -> FirstSystem | None:
    """Nenne das erste Nullpunktsystem, in dem es arbeitet, ``None``, wenn es keines benutzt."""
    if isinstance(preview, Summary):
        return preview.first_system
    return FirstSystem(now.system, 1, is_chosen=False)


def zero_questions(
    preview: Summary | PreviewError, now: ZeroPoints, known: Known
) -> Iterator[tuple[ZeroQuestion, str, int | None]]:
    """Vergleiche, was gilt, mit dem, was der Bediener kennt. Liefere Art, Text und Zeile."""
    first = first_system(preview, now)
    if first is not None:
        yield from _about_the_system(first, known)
    unknown = now.changed_from(known.points)
    lines = {n: line for n, line in used_numbers(preview, now).items() if n in unknown}
    for numbers, explain in ((SHIFTS, _shifted), (SUSPENDED_SHIFTS, _brought_back)):
        moved = [number for number in numbers if number in lines]
        if moved:
            yield "shift_changed", explain(now, known.points), _first(lines, moved)
    for system in _SYSTEMS:
        moved = [number for number in numbers_of(system) if number in lines]
        if moved:
            text = _origin(system, moved, now, known.points)
            yield "origin_changed", text, _first(lines, moved)
    for code, places in FIXED_PLACES.items():
        moved = [number for number in places if number in lines]
        if moved:
            text = (
                f"Die Stelle, an die G{code} fährt, ist verstellt: "
                f"{_differences(places, moved, now, known.points)}. Das war ein Programm mit "
                f"G{code}.1. Stimmt sie nicht, an die richtige fahren, in MDI G{code}.1 eingeben "
                "und neu prüfen."
            )
            yield "origin_changed", text, _first(lines, moved)


def _about_the_system(
    first: FirstSystem, known: Known
) -> Iterator[tuple[ZeroQuestion, str, int | None]]:
    name = _name(first.system)
    if first.is_chosen:
        by_hand = known.system_by_hand
        if by_hand not in {0, first.system}:
            text = (
                f"Das Programm arbeitet in {name}, von Hand gewählt oder gesetzt ist zuletzt "
                f"{_name(by_hand)}. Liegt der Nullpunkt für dieses Teil dort, fährt es an die "
                "falsche Stelle."
            )
            yield "wcs_changed", text, first.line
    elif first.system != known.points.system:
        why = (
            "LinuxCNC stellt am Ende jedes Programms und nach jedem Neustart auf G54 zurück."
            if first.system == 1
            else "Nach einem „Stopp“ bleibt das zuletzt benutzte stehen."
        )
        text = f"Zuletzt galt {_name(known.points.system)}, jetzt gilt {name}. {why}"
        yield "wcs_changed", text, None


def _shifted(now: ZeroPoints, known: ZeroPoints) -> str:
    if any(now[number] for number in SHIFTS):
        return (
            f"Alles ist um {_places(now, SHIFTS)} verschoben (G52 oder G92). Das hat ein Programm "
            "stehen lassen, nach einem „Stopp“ oder an seinem Ende. Soll es nicht gelten, in MDI "
            "G92.1 eingeben. Ist der Nullpunkt seither neu gesetzt, danach auch ihn noch einmal "
            "setzen. Dann neu prüfen."
        )
    return (
        f"Die Verschiebung um {_places(known, SHIFTS)} (G52 oder G92) gilt nicht mehr. Ein "
        "Programm hat sie zurückgenommen."
    )


def _brought_back(now: ZeroPoints, _known: ZeroPoints) -> str:
    return (
        "Das Programm holt mit G92.3 eine Verschiebung zurück, die ein früheres ausgesetzt hat: "
        f"{_places(now, SUSPENDED_SHIFTS) or 'keine mehr'}."
    )


def _origin(system: int, moved: Sequence[int], now: ZeroPoints, known: ZeroPoints) -> str:
    differences = _differences(numbers_of(system)[:3], moved, now, known)
    rotation = rotation_number(system)
    is_turned = rotation in moved
    if is_turned:
        degrees = decimal_text(round(now[rotation] - known[rotation], 3))
        differences = ", ".join(filter(None, (differences, f"gedreht um {degrees}°")))
    how = (
        f"Stimmt er nicht: Die Drehung nimmt in MDI G10 L2 P{system} R0 zurück. Danach X und Y neu "
        "setzen und neu prüfen."
        if is_turned
        else "Stimmt er nicht, neu setzen und neu prüfen."
    )
    return (
        f"Der Nullpunkt {_name(system)} ist verstellt: {differences}. Das war ein Programm, oder "
        f"beim Setzen galt noch eine Verschiebung oder Drehung aus einem Programm. {how}"
    )


def _differences(
    numbers: Sequence[int], moved: Sequence[int], now: ZeroPoints, known: ZeroPoints
) -> str:
    return ", ".join(
        f"{axis.upper()} um {decimal_text(round(now[number] - known[number], 3))} mm"
        for axis, number in zip(AXES, numbers, strict=True)
        if number in moved
    )


def _places(points: ZeroPoints, numbers: Sequence[int]) -> str:
    return ", ".join(
        f"{axis.upper()} {decimal_text(round(points[number], 3))} mm"
        for axis, number in zip(AXES, numbers, strict=True)
        if points[number]
    )


def _name(system: int) -> str:
    return COORDINATE_SYSTEMS[system - 1].upper()


def _first(lines: _Lines, numbers: Sequence[int]) -> int | None:
    found = [line for number in numbers if (line := lines[number]) is not None]
    return min(found, default=None)
