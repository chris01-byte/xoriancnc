"""Fragt vor dem Start nach Nullpunkten, die der Bediener so nicht kennt (ADR-0026, ADR-0037).

SAFETY: Nothing that a program has changed goes away by itself, except the choice of the system at
its end. So a question comes up whenever the next program would go somewhere else than it does from
the state the operator knows. Whether it would, the preview finds out by reading it from both.
Everything else is no question: Nobody reads the tenth one.

SAFETY: A shift by G52 or G92 is no question at all. While the program would go somewhere else
because of it, it does not start. What somebody means by a shift, no sentence could settle.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal

from core.state_machine import AXES, COORDINATE_SYSTEMS
from core.texts import decimal_text
from core.zero_history import Cause
from core.zero_points import (
    FIXED_PLACES,
    SHIFTS,
    SYSTEM,
    Doubt,
    Known,
    SystemUse,
    ZeroPoints,
    numbers_of,
    origin_number,
    rotation_number,
)

ZeroQuestion = Literal["wcs_changed", "shift_changed", "origin_changed"]

_SYSTEMS: Final = range(1, len(COORDINATE_SYSTEMS) + 1)
_SAME: Final = 0.001
_NO_NOTE: Final = "die Notiz dazu fehlt, etwa nach einem Update"
_HAPPENED: Final[Mapping[Doubt, str]] = {
    "power": (
        "Der Rechner ist ausgegangen, ohne dass die Steuerung beendet war. Die letzte Änderung "
        "kann fehlen."
    ),
    "axes": (
        "Im Profil ist an einer Achse geändert, wovon Maschinenkoordinaten abhängen: Verfahrweg, "
        "Referenzfahrt oder Antrieb."
    ),
    "older": (
        "Seit dem letzten Mal hat eine ältere Fassung der Steuerung gearbeitet, und es gelten ihre "
        "Nullpunkte."
    ),
    "restored": "Alle Nullpunkte stammen aus einer Sicherung und sind vielleicht nicht von heute.",
}


@dataclass(frozen=True)
class Leftover:
    """Etwas gilt anders, als der Bediener es kennt."""

    code: ZeroQuestion
    numbers: tuple[int, ...]
    """Diese Parameter von LinuxCNC gehören dazu."""
    put_right: ZeroPoints
    """So stünde es, wenn nur das hier so wäre, wie er es kennt."""


def leftovers(now: ZeroPoints, known: Known) -> tuple[Leftover, ...]:
    """Nenne alles, was anders gilt. Ob es auf ein Programm ankommt, weiß erst die Vorschau.

    Eine Verschiebung zählt hier nicht: Ein Programm, das mit ihr führe, startet gar nicht.
    """
    return tuple(_all_leftovers(now.without_shift, known))


def _all_leftovers(now: ZeroPoints, known: Known) -> Iterator[Leftover]:
    other = next((system for system in known.systems if system != now.system), None)
    if other is not None:
        yield Leftover("wcs_changed", (SYSTEM,), now.with_system(other))
    if known.maybe_shifted:
        yield Leftover("shift_changed", SHIFTS, now.with_elsewhere(known.maybe_shifted))
    changed = now.changed_from(known.points) | known.unclear | known.doubted
    for numbers in (*map(numbers_of, _SYSTEMS), *FIXED_PLACES.values()):
        if changed & {*numbers}:
            yield Leftover("origin_changed", numbers, now.taking(numbers, known.trusted))


def that_matter(
    found: Sequence[Leftover], altogether: Sequence[int | None], single: Sequence[int | None]
) -> list[tuple[Leftover, int]]:
    """Wähle aus, worauf es bei einem Programm ankommt, je mit der Zeile, ab der es das tut.

    ``altogether`` nennt für jeden Stand, mit dem der Bediener rechnet, die Zeile, ab der es von ihm
    aus einen anderen Weg fährt, und ``single`` für jedes ``put_right``. ``None``: denselben.
    """
    lines = [line for line in altogether if line is not None]
    if not lines:
        return []
    matters = [(one, line) for one, line in zip(found, single, strict=True) if line is not None]
    # Er rechnet mit einem anderen System, und dessen Nullpunkt hat jemand genau hierher gelegt.
    # Dann macht erst beides zusammen den Unterschied, und zu fragen ist nach dem System.
    others = [one for one in found if one.code == "wcs_changed"] or found
    return matters or [(one, min(lines)) for one in others]


@dataclass(frozen=True)
class Scene:
    """Worum es in einem Startdialog geht. Davon hängt ab, was seine Sätze sagen."""

    now: ZeroPoints
    known: Known
    uses: Sequence[SystemUse]
    """In diesen Systemen arbeitet das Programm."""
    is_guess: bool = False
    """Es gibt keine Vorschau, und niemand weiß es wirklich."""
    is_only_question: bool = True
    """Nach Nullpunkten fragt er sonst nichts."""
    changed_by: Mapping[int, Cause] = field(default_factory=dict)
    """Wodurch diese Parameter zuletzt auf ihren Wert kamen, soweit es der Verlauf weiß."""

    def by_whom(self, numbers: Iterable[int], code: str) -> str:
        """Sage, wodurch sie anders wurden. ``code`` ist der G-Code, mit dem das sonst geht."""
        causes = dict.fromkeys(_by_this(self.changed_by.get(number)) for number in numbers)
        told = [words for words in causes if words is not None]
        if not told:
            return f"Das war ein Programm oder eine Zeile in MDI ({code})."
        if None in causes:
            told.append(f"von einem Programm oder einer Zeile in MDI ({code})")
        *some, last = told
        return f"Zuletzt geändert {', '.join(some)}{', und ' if some else ''}{last}."


def _by_this(cause: Cause | None) -> str | None:
    """Nenne, wer oder was es war. ``None``: Das weiß der Verlauf nicht."""
    if cause is not None and cause.kind == "taken_back":
        return "mit „Zurücknehmen“"
    if cause is not None and cause.kind == "button":
        return "von Hand, unter „Einrichten“"
    if cause is not None and cause.kind == "program" and cause.detail:
        return f"vom Programm „{cause.detail}“"
    if cause is not None and cause.kind == "mdi" and cause.detail:
        return f"mit der Zeile „{cause.detail}“ in MDI"
    return None


def explain(one: Leftover, scene: Scene) -> str:
    """Sage dem Bediener, was anders ist und was er tun kann."""
    now, known = scene.now, scene.known
    if one.numbers == (SYSTEM,):
        return _another_system(now.system, one.put_right.system, is_unsure=bool(known.maybe_in))
    if one.numbers == SHIFTS:
        return _maybe_shifted(scene)
    for fixed, places in FIXED_PLACES.items():
        if one.numbers == places:
            return _moved_place(fixed, scene)
    system = next(system for system in _SYSTEMS if one.numbers == numbers_of(system))
    return _moved_origin(system, scene)


# ---- Verschiebungen ------------------------------------------------------------------------------


def no_start_with_shift(now: ZeroPoints) -> str:
    """Sage, warum ein Programm mit dieser Verschiebung nicht startet und wie es weitergeht.

    SAFETY: „G10 L20“ has taken the shift into account. Whoever has zeroed the new part like that
    and then follows the advice moves the zero point by just as much (B-181).
    """
    if amounts := _places(now.shift):
        says = (
            f"Es gilt eine Verschiebung um {amounts} (G52 oder G92), aus MDI oder von einem "
            "früheren Programm."
        )
    else:
        says = (
            f"Eine Verschiebung um {_places(now.suspended_shift)} ist mit G92.2 nur ausgesetzt, "
            "und G92.3 im Programm holt sie zurück."
        )
    return (
        f"{says} Programme starten hier nur ohne: In MDI G92.1 eingeben und neu prüfen. Wer mit "
        "G92 genullt hat, in MDI oder mit einem Programm, oder seither mit G10 L20, nullt danach "
        "noch einmal, am besten mit den Knöpfen. Ein zweites Teil bekommt ein eigenes "
        "Koordinatensystem, etwa G55."
    )


def goes_without_shift(now: ZeroPoints) -> str:
    """Weise darauf hin, dass eine Verschiebung gilt und dieses Programm trotzdem ohne sie fährt.

    SAFETY: And that the others do so, too. Otherwise he zeroes the first part, starts another
    program for the second, and it drills into the first (B-182).
    """
    return (
        f"Es gilt eine Verschiebung um {_places(now.shift)} (G52 oder G92). Dieses Programm fährt "
        "ohne sie, und kein anderes startet mit ihr."
    )


def _maybe_shifted(scene: Scene) -> str:
    """Sage, dass eine Verschiebung, an die er vielleicht noch denkt, für Programme nicht zählt.

    SAFETY: „G52 X60“ for the second part, then G92.1 to tidy up, and the program drills into the
    first one again (B-165). Or the program before has zeroed itself with G92, at the part of today,
    and this one goes to the zero point of yesterday (B-178).
    """
    known = scene.known
    asked = [
        use
        for use in (() if scene.is_guess else scene.uses)
        if known.maybe_shifted & {origin_number(use.system, axis) for axis in use.axes}
    ]
    systems = [use.system for use in asked]
    shifts = dict.fromkeys(
        _places(shift)
        for system in systems or known.shifts  # Ohne Vorschau weiß niemand, worin es arbeitet.
        for shift in known.shifts.get(system, ())
    )
    if shifts:
        says = (
            "In MDI oder von einem Programm ist eine Verschiebung um "
            f"{' und eine um '.join(shifts)} gesetzt oder zurückgenommen worden (G52 oder G92)."
        )
    else:
        says = (
            "Vielleicht hat jemand in MDI oder ein Programm eine Verschiebung gesetzt (G52, G92 "
            f"oder ein Unterprogramm mit M98), oder {_NO_NOTE}."
        )
    names = " und ".join(map(_name, systems))
    origins = f"vom Nullpunkt {names}" if len(systems) == 1 else f"von den Nullpunkten {names}"
    goes = f"Programme fahren hier immer ohne, dieses {origins} aus."
    advice = f"Liegt das Teil dort nicht, {_set_anew('ihn', systems, scene)} und neu prüfen."
    if not asked:
        goes = "Programme fahren hier immer ohne."
        advice = "Liegt das Teil nicht am Nullpunkt, ihn neu setzen."
    return " ".join(filter(None, (says, goes, only_passing_by(asked), advice)))


# ---- Koordinatensysteme --------------------------------------------------------------------------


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
    if not first.is_chosen and {*known.systems} != {first.system}:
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
    """Nenne die Systeme, in denen ein Programm wohl nicht fräst. Was er bestätigt, zählt dort nur
    für diesen Start: Von einem Teil hat er vielleicht nichts gesehen."""
    systems = [use.system for use in uses if not use.cuts]
    if not systems:
        return ""
    names = " und ".join(map(_name, systems))
    return (
        f"In {names} fährt dieses Programm vielleicht nur, ohne zu fräsen. Deshalb kann die Frage "
        "wiederkommen."
    )


def _another_system(now: int, expected: int, *, is_unsure: bool) -> str:
    if is_unsure:
        return (
            f"Jetzt gilt {_name(now)}, nicht {_name(expected)}. Beim Wechseln gab es eine "
            "Fehlermeldung, oder jemand hat es gestoppt."
        )
    why = (
        "LinuxCNC stellt am Ende jedes Programms auf G54 zurück."
        if now == 1
        else "Nach einem „Stopp“ bleibt das zuletzt benutzte stehen."
    )
    return f"Zuletzt galt {_name(expected)}, jetzt gilt {_name(now)}. {why}"


def _set_anew(what: str, systems: Iterable[int], scene: Scene) -> str:
    """Rate, einen Nullpunkt in diesen Systemen neu zu setzen.

    SAFETY: The buttons set the one of the system in force, and that is G54 after every program.
    Told to set the one for G55, he overwrote the one for G54. So the advice names the system. Only
    if it is in force and this is the only question, it goes without saying: After the advice of
    another question, G54 is in force instead of G55 (B-179). And where the program chooses none
    itself, the one it starts with has to be in force again afterwards.
    """
    here = scene.now.system
    stays = any(use.system == here and not use.is_chosen for use in scene.uses)
    one_by_one = sorted(systems, key=lambda system: stays and system == here)
    if one_by_one == [here] and scene.is_only_question:
        return f"{what} neu setzen"
    names = " und ".join(map(_name, one_by_one))
    choose = f"{'nacheinander ' if len(one_by_one) > 1 else ''}{names} wählen"
    back = f", wieder {_name(here)} wählen" if stays and here not in one_by_one else ""
    return f"{choose}, {what} neu setzen{back}"


# ---- Nullpunkte und feste Stellen ----------------------------------------------------------------


def _moved_place(fixed: int, scene: Scene) -> str:
    """Sage, dass eine feste Stelle woanders liegt, als er sie kennt."""
    now, known = scene.now, scene.known
    places = FIXED_PLACES[fixed]
    moved = [number for number in places if not _is_nothing(now[number] - known.points[number])]
    by = scene.by_whom(moved or places, f"G{fixed}.1")
    says = f"Ob die Stelle stimmt, an die G{fixed} fährt, ist unklar. {by}"
    if differences := _differences(_values(now, places), _values(known.points, places)):
        says = f"Die Stelle, an die G{fixed} fährt, ist verstellt: {differences}. {by}"
    elif happened := _what_happened(known, places):
        says = f"{happened} Stimmt die Stelle noch, an die G{fixed} fährt?"
    return (
        f"{says} Stimmt sie nicht, an die richtige fahren, in MDI G{fixed}.1 eingeben und neu "
        "prüfen."
    )


def _moved_origin(system: int, scene: Scene) -> str:
    """Sage, um wie viel ein Nullpunkt woanders liegt, als der Bediener ihn kennt."""
    now, known = scene.now, scene.known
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
        off = [
            n for n, there in zip(numbers, expected, strict=True) if not _is_nothing(now[n] - there)
        ]
        by_whom = scene.by_whom([*off, *([rotation] if by else [])], "G10")
        texts.append(f"Der Nullpunkt {name} ist verstellt: {moved}. {by_whom}")
    has_moved = {axis for axis in range(3) if not _is_nothing(now[numbers[axis]] - expected[axis])}
    if by or (now[rotation] and has_moved & {0, 1}):
        has_moved |= {0, 1}
    stays = [
        axis
        for axis, number in enumerate(numbers)
        if number in known.doubted and axis not in has_moved | unclear
    ]
    if stays:
        texts.append(
            f"Der Nullpunkt {name} liegt in {_named(stays)}, wo er zuletzt genullt oder gefräst "
            "wurde. Seither stand in einem Startdialog etwas anderes, oder in MDI ist eine Zeile "
            "mit G10 eingegeben worden."
        )
    happened = _what_happened(known, [numbers[axis] for axis in sorted(unclear)])
    if happened:
        texts.append(f"{happened} Stimmt der Nullpunkt {name} in {_named(sorted(unclear))} noch?")
    elif unclear:
        texts.append(
            f"Ob der Nullpunkt {name} in {_named(sorted(unclear))} stimmt, ist unklar: Beim "
            "Nullen galt eine Verschiebung (G52, G92), eine Drehung aus einem Programm oder die "
            f"Länge eines anderen Werkzeugs, es lief nicht bis zum Ende, oder {_NO_NOTE}."
        )
    what = "ihn"
    if by:
        line = f"G10 L2 P{system} R{round(known.points[rotation], 3):g}"
        what = f"in MDI {line} eingeben (das dreht ihn zurück), X und Y"
    advice = f"Stimmt er nicht, {_set_anew(what, [system], scene)} und neu prüfen."
    passes = only_passing_by([use for use in scene.uses if use.system == system])
    return " ".join(filter(None, (*texts, passes, advice)))


def _what_happened(known: Known, numbers: Sequence[int]) -> str:
    """Nenne den Anlass, wenn es für alles davon derselbe ist."""
    whys = {known.why.get(number) for number in numbers}
    why = whys.pop() if len(whys) == 1 else None
    return "" if why is None else _HAPPENED[why]


def _named(axes: Sequence[int]) -> str:
    *some, last = (AXES[axis].upper() for axis in axes)
    return f"{', '.join(some)} und {last}" if some else last


def _values(points: ZeroPoints, numbers: Sequence[int]) -> tuple[float, ...]:
    return tuple(points[number] for number in numbers)


def _is_nothing(value: float) -> bool:
    return abs(value) <= _SAME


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
