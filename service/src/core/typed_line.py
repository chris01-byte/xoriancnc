"""Was der Bediener mit einer MDI-Zeile an Nullpunkten setzt.

SAFETY: The numbers in LinuxCNC do not tell. Where „G92 Y0“ is in force, „G10 L20 P2 Y0“ may store
the very number that is there already, and still mean another place. And the same shift can come
from G92, which names a place, or from G52, which names an amount. With a button the service knows
what is meant. A typed line it has to read. What it does not understand stays unknown.
"""

from __future__ import annotations

from core.preview.program_text import SYSTEM_CODES, ProgramText
from core.state_machine import SKIPS_OPTIONAL_BLOCKS
from core.zero_points import (
    FIXED_PLACES,
    SHIFTS,
    SUSPENDED_SHIFTS,
    Act,
    ZeroPoints,
    origin_number,
    rotation_number,
    shift_number,
)


def act_of(line: str, now: ZeroPoints) -> Act:
    """Nenne, was eine Zeile setzt. ``now`` gilt vor ihr."""
    block = ProgramText(line.encode("utf-8")).block(1)
    if block is None or (SKIPS_OPTIONAL_BLOCKS and line.lstrip().startswith("/")):
        return Act(now.system)
    system, chooses_system = now.system, False
    for number, code in enumerate(SYSTEM_CODES, start=1):
        if block.has("g", code):
            # Steht noch etwas anderes im Satz, wählt LinuxCNC zuerst.
            system, chooses_system = number, True
    axes = [axis for axis, letter in enumerate("xyz") if block.has(letter)]
    numbers: set[int] = set()
    places: set[int] = set()
    if block.has("g", 10.0):
        place = block.number("p")  # Rechnet LinuxCNC es erst aus, ist es None.
        if place is not None and 0 <= place <= len(SYSTEM_CODES):
            target = round(place) or system
            origins = {origin_number(target, axis) for axis in axes}
            if block.has("l", 20.0):
                places |= origins
            elif block.has("l", 2.0):
                numbers |= origins | ({rotation_number(target)} if block.has("r") else set())
    elif block.has("g", 52.0, 92.0):
        numbers.update(map(shift_number, axes), SUSPENDED_SHIFTS)
        if block.has("g", 92.0):
            places.update(origin_number(system, axis) for axis in axes)
    elif block.has("g", 92.1, 92.2):
        # G92.3 fehlt mit Absicht: Was es zurückholt, hat vielleicht ein Programm ausgesetzt.
        numbers.update(SHIFTS, SUSPENDED_SHIFTS)
    for fixed, code in ((28, 28.1), (30, 30.1)):
        if block.has("g", code):
            numbers.update(FIXED_PLACES[fixed])
    return Act(system, chooses_system, frozenset(numbers), frozenset(places), "#" in line)
