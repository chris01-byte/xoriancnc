"""Wo ein Programm beginnt: hier, ganz oben oder über seinem ersten Schnitt (ADR-0032).

Reine Rechnung. Wer dorthin fährt, ist der Maschinenprozess.
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Final

from core.preview.job import PreviewError, StartState, Summary
from core.program_check import Finding, WayOut
from core.state_machine import RunMode
from core.work_place import Point

_SAME_PLACE_MM: Final = 0.01
_COUNTS_FROM_HERE: Final = (
    "von dort aus, wo das Werkzeug beim Start steht (etwa mit G91, G92, G10 L20 oder G38)"
)


def at_the_beginning(
    start: StartState, mode: RunMode, from_here: Summary | PreviewError
) -> StartState:
    """Nenne den Stand der Maschine, bei dem LinuxCNC das Programm zu lesen beginnt.

    ``from_here`` ist die Vorschau, wenn es gleich von hier aus begänne. Steht darin nicht, wo es
    zum ersten Mal schneidet, bleiben X und Y, wo sie sind.
    """
    if mode == "normal":
        return start
    x, y, _ = here = start.position_mm
    first_cut = _first_cut(from_here)
    if mode == "safe_approach" and first_cut is not None:
        x, y, _ = first_cut
        return replace(start, position_mm=(x, y, 0.0), came_from_mm=here[:2])
    return replace(start, position_mm=(x, y, 0.0), is_z_held=mode == "z_locked")


def why_no_dry_run(probing_line: int | None) -> Finding | None:
    """Nenne, warum ein Programm, das antastet, nicht als Probelauf laufen darf.

    SAFETY: Z stands, and the probe touches nothing. „G38.3“ then ends without an error, and the
    program goes on with the end of the search. A zero point made of it stays (B-393).
    """
    if probing_line is None:
        return None
    return Finding(
        "depends_on_start",
        "Ein Probelauf geht hier nicht: Das Programm tastet an, Z steht dabei oben, und so berührt "
        "der Taster nichts. Alles, was das Programm daraus rechnet, wäre falsch, auch ein "
        "Nullpunkt, und der bliebe danach stehen.",
        probing_line,
    )


def why_not_from_there(
    mode: RunMode, from_here: Summary | PreviewError, from_there: Summary | PreviewError
) -> Finding | None:
    """Nenne, warum das Programm in dieser Laufart nicht beginnen darf.

    SAFETY: A program that counts from wherever the tool is mills somewhere else when it begins
    somewhere else. Following single words through it is not enough, for a place may be calculated.
    So it is read from both beginnings, and every cut has to be the same one. In a dry run only the
    height is another one, but „G10 L20 Z0“ would leave the zero point at the very top.
    """
    if mode == "normal":
        return None
    here, there = _first_cut(from_here), _first_cut(from_there)
    if mode == "z_locked":
        if isinstance(from_there, PreviewError):
            return None  # X und Y zeigt er trotzdem, und Z steht.
        # Nur von hier aus: Ganz oben stünde Z auch, wenn ein Programm selbst dorthin fährt.
        line = None if isinstance(from_here, PreviewError) else from_here.height_from_start_line
        if line is None and _is_same(here, there) and _mill_the_same(from_here, from_there):
            return None
        return Finding(
            "depends_on_start",
            f"Ein Probelauf geht hier nicht: Das Programm zählt seine Höhe {_COUNTS_FROM_HERE}. Im "
            "Probelauf steht es ganz oben, und dort läge danach vielleicht auch der Nullpunkt.",
            line,
        )
    if isinstance(from_here, PreviewError) or isinstance(from_there, PreviewError):
        return Finding(
            "depends_on_start",
            "„Sicher anfahren“ geht hier nicht: Ohne Vorschau steht nicht fest, wo das Programm "
            "zum ersten Mal schneidet.",
        )
    if here is None:
        return Finding(
            "depends_on_start",
            "„Sicher anfahren“ geht hier nicht: Das Programm schneidet nirgends, und so steht "
            "nicht fest, wohin es zuerst will.",
        )
    line = from_here.zero_from_start_line
    if line is None and _is_same(here, there) and _mill_the_same(from_here, from_there):
        return None
    return Finding(
        "depends_on_start",
        f"„Sicher anfahren“ geht hier nicht: Das Programm zählt {_COUNTS_FROM_HERE}. Von woanders "
        "fräste oder tastete es an einer anderen Stelle. Bitte das Werkzeug von Hand dorthin "
        "fahren, wo es beginnen soll, und normal starten.",
        line,
    )


def way_out(from_here: Summary, from_there: Summary | PreviewError) -> WayOut:
    """Sage, was hilft, wenn das Werkzeug für ein Programm zu tief steht.

    „Sicher anfahren“ nur, wo es auch geht. Sonst schickte der Dialog dort wieder zurück.
    """
    if why_not_from_there("safe_approach", from_here, from_there) is None:
        assert isinstance(from_there, Summary)
        # Zeile 0: auf dem Weg dorthin, bevor das Programm beginnt.
        on_the_way = [
            meeting
            for meeting in from_there.whereabouts.meetings
            if meeting.is_at_the_top and not meeting.leg.line
        ]
        if any(meeting.is_own for meeting in on_the_way):
            return "shorter"  # Dorthin muss es ja.
        return "around" if on_the_way else "approach"
    counts_from_here = _first_cut(from_here) is not None and isinstance(from_there, Summary)
    return "by_hand" if counts_from_here else "drive"


def _first_cut(preview: Summary | PreviewError) -> Point | None:
    return None if isinstance(preview, PreviewError) else preview.whereabouts.first_cut


def _mill_the_same(from_here: Summary | PreviewError, from_there: Summary) -> bool:
    """Melde, ob alle Schnitte an derselben Stelle liegen, nicht nur der erste.

    SAFETY: „#1=#5420“ keeps the place where the tool stood at the start, and „G28.1“ does so as
    well. The first cut was the same, and a later one 90 mm beside it (B-391).
    """
    if isinstance(from_here, PreviewError):
        return False
    mine, theirs = from_here.cuts, from_there.cuts
    if mine is None or theirs is None:
        return mine is theirs
    return mine.are_same_as(theirs)


def _is_same(one: Point | None, other: Point | None) -> bool:
    if one is None or other is None:
        return one is other
    return math.dist(one, other) <= _SAME_PLACE_MM
