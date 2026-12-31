"""Was eine MDI-Zeile an Nullpunkten setzt, und ob diese Maschine sie ausführen kann.

SAFETY: The numbers in LinuxCNC do not tell. „G10 L2 P1 X145“ may store the very number that is
there already, and still somebody expects another place. With a button the service knows what is
meant. A typed line only says what it touches, and the next start asks about that (ADR-0037).
"""

from __future__ import annotations

from typing import Final

from config.profile import SpindleProfile
from core.preview.program_text import (
    SYSTEM_CODES,
    Block,
    ProgramText,
    changes_tools,
    line_that_releases_the_brake,
    speeds_in,
    spindle_use,
)
from core.program_check import (
    BRAKE_STAYS_ON,
    SPINDLE_COUNTS_NO_TURNS,
    SPINDLE_FOLLOWS_X,
    SPINDLE_NEVER_ORIENTS,
    SPINDLE_NEVER_REVERSES,
    in_thousands,
    looks_like_thousands,
)
from core.tool_data import SAY_WHAT_IS_IN_IT
from core.zero_points import FIXED_PLACES, Act, ZeroPoints, origin_number, rotation_number

# SAFETY: At the end of the loaded file the call would come after the main program, and that one
# would run first (B-285).
_IN_A_FILE_OF_ITS_OWN: Final = (
    "das Unterprogramm, darunter den Aufruf und darunter M2 in eine eigene Datei schreiben und sie "
    "starten."
)


def obstacle_to(
    line: str,
    spindle: SpindleProfile,
    rpm_word: float,
    loaded: bytes = b"",
    probe: int | None = None,
    *,
    holds_the_probe: bool = False,
) -> str | None:
    """Nenne, warum es diese Zeile hier nicht gibt.

    ``loaded`` ist das geladene Programm, denn eine Zeile kann eines seiner Unterprogramme rufen.
    ``rpm_word`` ist die zuletzt genannte Drehzahl. ``probe`` ist die Nummer des Tasters, und mit
    ``holds_the_probe`` steckt er in der Spindel oder kann stecken.

    SAFETY: LinuxCNC would accept what the spindle cannot do, show a running spindle and wait for it
    without an end.
    """
    typed = line.encode("utf-8")
    text = ProgramText(typed)
    block = text.block(1)
    if block is not None and block.has("gm", None):
        # SAFETY: What it means only LinuxCNC calculates, and none of the rules below would see it.
        return (
            "Bitte jeden G- und M-Befehl als Zahl eingeben. Was ein berechneter tut, kann hier "
            "niemand vorher prüfen."
        )
    if block is not None and block.has("m", 70.0, 72.0, 73.0):
        # SAFETY: After „M70“ and a tool change, „M72“ set the new tool going at once, as fast as
        # the old one and without any M3 (B-261).
        return (
            "M70, M72 und M73 holen einen früheren Zustand zurück, auch eine laufende Spindel. "
            "Einzeln eingegeben geht das nicht. Bitte jeden Befehl nennen, der gelten soll."
        )
    if block is not None:
        turns = block.has("m", 3.0, 4.0)
        is_new = block.has("m", 6.0, 61.0)
        puts_it_in = probe is not None and probe in {block.number("t"), block.number("q")}
        if turns and (puts_it_in if is_new else holds_the_probe):
            # SAFETY: She would tear off probe and cable.
            return (
                f"In der Spindel steckt dann T{probe}, der Taster, oder er kann noch stecken. Mit "
                f"ihm dreht sie sich nicht. Steckt etwas anderes, bitte {SAY_WHAT_IS_IN_IT}."
            )
        if turns and is_new and not block.has("s") and spindle.output != "on_off":
            # SAFETY: In this line the new tool would begin as fast as the one before it, no matter
            # whether it is changed or only named (B-250, B-289).
            return (
                "Bitte eine Drehzahl nennen, etwa M3 S12000. Für ein neues Werkzeug gilt die des "
                "vorigen nicht mehr."
            )
        speed = block.number("s") if block.has("s") else rpm_word
        # Läuft sie, hielte auch „S0“ allein sie an, und der nächste Vorschub wartete ohne Ende.
        wants_it = turns or (block.has("s") and not block.has("m", 5.0))
        if wants_it and speed == 0.0:
            return (
                "Ohne Drehzahl bliebe die Spindel stehen. Bitte eine nennen, etwa M3 S12000. "
                "Zum Ausschalten M5."
            )
        if turns or block.has("s"):
            obstacle = _obstacle_to_speed(speed, spindle)
            if obstacle is not None:
                return obstacle
    called = loaded if text.calls_another(1) else b""
    if (spindle.output != "on_off" or spindle.can_reverse) and changes_tools(called):
        # SAFETY: In a program somebody is asked, when a cutter turns as fast as another one or the
        # other way round. Here nobody is. The service looked afterwards which speed was left, and
        # four times it let a wrong one pass or switched the spindle off without a word (B-244,
        # B-250, B-268). A relay has one speed, but maybe two directions (B-272).
        return (
            "Im geladenen Programm steht ein Werkzeugwechsel (M6 oder M61), und wie sich danach "
            "jedes Werkzeug dreht, prüft in MDI niemand. Bitte Wechsel, G43 und M3 mit S einzeln "
            f"eingeben. Oder {_IN_A_FILE_OF_ITS_OWN} Unterprogramme ohne Wechsel gehen aus einer "
            "Datei, in der weder M6 noch M61 steht."
        )
    if any(_obstacle_to_speed(speed, spindle) is not None for speed in speeds_in(called)):
        return (
            "Eine Drehzahl (S) im geladenen Programm ist berechnet, oder diese Spindel hat sie "
            "laut Profil nicht, und in MDI fragt danach niemand. Bitte "
            f"{_IN_A_FILE_OF_ITS_OWN} Unterprogramme ohne S gehen aus einer Datei, in der keines "
            "steht."
        )
    for program in (typed, called):
        if line_that_releases_the_brake(program) is not None:
            return BRAKE_STAYS_ON
        use = spindle_use(program)
        turns_back = use.reverse_line is not None or use.tapping_cycle_line is not None
        if turns_back and not spindle.can_reverse:
            return SPINDLE_NEVER_REVERSES
        if use.synchronized_line is not None and not spindle.counts_turns:
            return SPINDLE_COUNTS_NO_TURNS
        if use.surface_speed_line is not None:
            return SPINDLE_FOLLOWS_X
        if use.orient_line is not None:
            return SPINDLE_NEVER_ORIENTS
    return None


def _obstacle_to_speed(rpm: float | None, spindle: SpindleProfile) -> str | None:
    """Nenne, warum es diese Drehzahl hier nicht gibt. ``None`` heißt, sie ist berechnet.

    SAFETY: LinuxCNC takes the nearest one that the spindle has and says nothing. A big cutter ran
    with 6000 instead of 500 (B-282). In a program the start dialog asks.
    """
    if not spindle.has_speeds or rpm == 0.0:
        return None
    if rpm is None:
        return (
            "Bitte die Drehzahl als Zahl eingeben, etwa S12000. Was eine berechnete ergibt, kann "
            "hier niemand vorher prüfen."
        )
    if looks_like_thousands(rpm, spindle):
        return in_thousands(rpm)
    if not spindle.rpm_min <= abs(rpm) <= spindle.rpm_max:
        return (
            f"Diese Spindel läuft laut Profil mit {spindle.rpm_min:.0f} bis {spindle.rpm_max:.0f} "
            "U/min. LinuxCNC nähme still die nächste davon."
        )
    return None


def act_of(line: str, now: ZeroPoints) -> Act:
    """Nenne, was eine Zeile setzt. ``now`` gilt vor ihr."""
    text = ProgramText(line.encode("utf-8"))
    block = text.block(1)
    if text.calls_another(1) or (block is not None and block.has("g", None)):
        # SAFETY: „M98 P100“ calls a subroutine of the program that is loaded, and there may be a
        # G52 in it. The numbers do not tell, if the same shift was in force before (B-166).
        return Act(now.system, is_typed=True, sets_shift=True)
    if block is None:
        return Act(now.system, is_typed=True)
    system, chooses_system = now.system, False
    for number, code in enumerate(SYSTEM_CODES, start=1):
        if block.has("g", code):
            # Steht noch etwas anderes im Satz, wählt LinuxCNC zuerst.
            system, chooses_system = number, True
    axes = [axis for axis, letter in enumerate("xyz") if block.has(letter)]
    targets = _systems_set_by(block, system)
    origins = frozenset(origin_number(target, axis) for target in targets for axis in axes)
    rotations = frozenset(map(rotation_number, targets if block.has("r") else ()))
    is_here = block.has("l", 20.0)  # „Hier ist null“, sonst nennt er die Zahl.
    # „G52 X0“ nimmt zurück. Rechnet LinuxCNC den Wert erst aus, ist er None.
    is_zero = all(block.number("xyz"[axis]) == 0 for axis in axes)
    return Act(
        system,
        chooses_system,
        places=origins if is_here else frozenset(),
        numbers=rotations | (frozenset() if is_here else origins),
        fixed=frozenset(
            number
            for place, code in ((28, 28.1), (30, 30.1))
            if block.has("g", code)
            for number in FIXED_PLACES[place]
        ),
        is_typed=True,
        sets_shift=block.has("g", 92.0, 92.3) or (block.has("g", 52.0) and not is_zero),
        takes_shift_back=block.has("g", 52.0, 92.1, 92.2),
    )


def _systems_set_by(block: Block, system: int) -> list[int]:
    """Nenne die Nullpunktsysteme, die ein Satz mit G10 vielleicht setzt. ``system`` gilt gerade."""
    if not block.has("g", 10.0) or not block.has("l", 2.0, 20.0, None):
        return []
    place, every = block.number("p"), [*range(1, len(SYSTEM_CODES) + 1)]
    if place is None or (place == 0 and not block.has("l", 20.0)):
        # SAFETY: LinuxCNC still has to calculate it. Or it is „G10 L2 P0“, the system in force. But
        # with other controls that is the offset of all the systems (B-173).
        return every
    return [round(place) or system] if 0 <= place <= len(every) else []
