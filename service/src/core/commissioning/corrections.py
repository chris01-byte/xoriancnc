"""Was im Profil anders heißen muss, und was deshalb Platz machen muss (ADR-0042)."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import replace
from typing import Any, Final

from config.inputs import uses_by_input
from config.profile import MachineProfile, SwitchHoming
from config.profile_check import may_share
from core.commissioning.proof import Correction, Fix

_TERMINAL: Final = ".input"
_END_OF: Final[Mapping[str, str]] = {"minus": "min", "plus": "max"}


def corrected(profile: MachineProfile, fixes: Iterable[Fix]) -> MachineProfile:
    """Nenne das Profil so, wie es mit diesen Berichtigungen lautet. Ob es gilt, prüft hier
    niemand."""
    for fix in fixes:
        profile = _changed(profile, _place_of(fix.path), fix.value)
    return profile


def still_fits(profile: MachineProfile, correction: Correction) -> bool:
    """Melde, ob im Profil noch überall steht, was sie berichtigen soll.

    SAFETY: Somebody may have changed or taken out one of the values by hand meanwhile. The whole
    commissioning stopped at such a correction, and every page with it (B-445).
    """
    return all(_value_at(profile, _place_of(fix.path)) == fix.before for fix in correction.fixes)


def turned_round(axis: str, homing: SwitchHoming) -> Fix:
    """Diese Achse sucht ihren Referenzschalter künftig nach der anderen Seite."""
    other = "plus" if homing.direction == "minus" else "minus"
    text = f"Achse {axis.upper()} sucht ihren Referenzschalter künftig nach {other}."
    return Fix(f"axes.{axis}.homing.direction", other, homing.direction, text)


def with_what_follows(
    profile: MachineProfile, found: Collection[tuple[str, Fix]], shown: Collection[str] = ()
) -> tuple[tuple[str, Fix], ...]:
    """Nenne sie samt dem, was sonst noch anders heißen muss, damit der Entwurf gilt.

    Zu jeder gehört der Punkt, bei dem sie sich zeigte. ``shown`` nennt, was sich an seiner Klemme
    schon gezeigt hat, nach seinem Pfad im Profil.
    """
    known = (*found, *_turning_searches_round(profile, found, shown))
    known = (*known, *_making_room(profile, known))
    # Wo niemand weiß, woran er hängt, und auch kein Platz mehr frei ist, bleibt nur das.
    everywhere = [f"axes.{name}.switches.home" for name in profile.axes]
    return (*known, *_turning_searches_round(profile, known, everywhere))


def _turning_searches_round(
    profile: MachineProfile, found: Collection[tuple[str, Fix]], shown: Collection[str]
) -> Iterator[tuple[str, Fix]]:
    """Hängt ein Referenzschalter mit dem Endschalter am anderen Ende zusammen, sitzt er auch dort,
    und die Achse muss ihn dort suchen."""
    causes = {fix.path: proof for proof, fix in found}
    after = corrected(profile, (fix for _, fix in found))
    for name, axis in after.axes.items():
        home, path = axis.switches.get("home"), f"axes.{name}.switches."
        if home is None or not isinstance(axis.homing, SwitchHoming):
            continue
        is_sure = f"{path}home" in shown or f"{path}home{_TERMINAL}" in causes
        ends = {end for end in _END_OF.values() if axis.switches.get(end) == home}
        cause = next((causes[one] for one in causes if one.startswith(path)), None)
        if cause is not None and is_sure and ends and _END_OF[axis.homing.direction] not in ends:
            yield cause, turned_round(name, axis.homing)


def _making_room(
    profile: MachineProfile, found: Collection[tuple[str, Fix]]
) -> Iterator[tuple[str, Fix]]:
    """Was dort stand, kommt an die Klemme, die frei geworden ist. Vermutlich ist es vertauscht.

    Ohne das wäre das neue Profil ungültig, und weiter käme niemand. Ob es stimmt, zeigt sich, wenn
    das Verdrängte selbst an der Reihe ist.
    """
    moved = {fix.path: (proof, fix) for proof, fix in found if fix.path.endswith(_TERMINAL)}
    after = corrected(profile, (fix for _, fix in found))
    by_input = uses_by_input(after)
    taken = set(by_input)
    for number, here in by_input.items():
        came = [moved[use.path + _TERMINAL] for use in here if use.path + _TERMINAL in moved]
        stayed = [use for use in here if use.path + _TERMINAL not in moved]
        if not came or not stayed or may_share(after, here):
            continue
        left = (fix.before for _, fix in (*came, *moved.values()))
        free = next((place for place in left if place not in taken), None)
        if free is None:
            continue  # Dann sagt die Prüfung des Entwurfs, was sich widerspricht.
        taken.add(int(free))
        for use in stayed:
            text = (
                f"{use.label}: Eingang {free} statt {number}, vermutlich vertauscht. Ob es stimmt, "
                "zeigt sich, wenn er selbst an der Reihe ist."
            )
            yield came[0][0], Fix(f"{use.path}{_TERMINAL}", free, number, text)


def _place_of(path: str) -> list[str]:
    """Im Profil steht die Rückmeldung des Not-Aus unter ``safety``, in seinem Modell nicht."""
    return path.removeprefix("safety.").split(".")


def _changed(node: Any, path: list[str], value: object) -> Any:
    name, *rest = path
    if isinstance(node, Mapping):
        return {**node, name: _changed(node[name], rest, value) if rest else value}
    return replace(node, **{name: _changed(getattr(node, name), rest, value) if rest else value})


def _value_at(node: Any, path: list[str]) -> object:
    for name in path:
        node = node.get(name) if isinstance(node, Mapping) else getattr(node, name, None)
    return node
