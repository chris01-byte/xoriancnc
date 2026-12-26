"""Was der Bediener mit einer MDI-Zeile ausdrücklich an Nullpunkten setzt.

SAFETY: The service sees a zero point being set by its number changing. But where „G92 Y0“ is in
force, „G10 L20 P2 Y0“ may store the very number that is there already, and still mean another
place. A program that takes the shift back then went beside the part, and nobody asked. With the
button the service knows what was set. A typed line it has to read. And only there it finds out
whether a shift comes from G92, which names a place, or from G52, which names an amount.
"""

from __future__ import annotations

from core.preview.program_text import SYSTEM_CODES, ProgramText
from core.state_machine import SKIPS_OPTIONAL_BLOCKS
from core.zero_points import (
    FIXED_PLACES,
    SHIFTS,
    SYSTEM,
    ZeroPoints,
    here_number,
    origin_number,
    rotation_number,
    shift_number,
)


def zero_points_set_by(line: str, now: ZeroPoints) -> frozenset[int]:
    """Nenne die Parameter, die eine Zeile setzt, auch auf den Wert, den sie schon haben.

    ``now`` gilt vor ihr. Was erst LinuxCNC ausrechnet, fehlt.
    """
    block = ProgramText(line.encode("utf-8")).block(1)
    if block is None or (SKIPS_OPTIONAL_BLOCKS and line.lstrip().startswith("/")):
        return frozenset()
    system = now.system
    found: set[int] = set()
    for number, code in enumerate(SYSTEM_CODES, start=1):
        if block.has("g", code):
            system = number  # Steht beides in einem Satz, wählt LinuxCNC zuerst.
            found.add(SYSTEM)
    axes = [axis for axis, letter in enumerate("xyz") if block.has(letter)]
    if block.has("g", 10.0) and block.has("l", 2.0, 20.0):
        place = block.number("p")
        if place is not None:
            target = round(place) or system
            found.update(origin_number(target, axis) for axis in axes)
            if block.has("r"):
                found.add(rotation_number(target))
            if block.has("l", 20.0):
                # Wo keine Verschiebung gilt, liegt die Null genau hier. Weiß er noch von einer, die
                # ein Programm zurückgenommen hat, ist sie damit erledigt.
                found.update(shift for shift in map(shift_number, axes) if now[shift] == 0)
    elif block.has("g", 52.0, 92.0):
        found.update(map(shift_number, axes))
        if block.has("g", 92.0):
            found.update(map(here_number, axes))
    elif block.has("g", 92.1):
        found.update(SHIFTS)
    for fixed, code in ((28, 28.1), (30, 30.1)):
        if block.has("g", code):
            found.update(FIXED_PLACES[fixed])
    return frozenset(found)


def calculates(line: str) -> bool:
    """Melde, ob eine Zeile mit Parametern rechnet, deren Werte niemand dabei sieht."""
    return "#" in line
