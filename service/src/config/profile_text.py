"""Liest und ändert einzelne Angaben im Text eines Profils (ADR-0042).

Kommentare und alles andere bleiben stehen. Gelesen wird mit ``tomllib``, geschrieben mit
``tomlkit``, und nach jeder Änderung müssen beide dasselbe sagen.
"""

from __future__ import annotations

import copy
import json
import math
import tomllib
from collections.abc import Iterator, Mapping, Sequence, Set
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final, cast

import tomlkit
from tomlkit.container import Container
from tomlkit.items import AbstractTable, Comment, InlineTable, Item, Table, Whitespace

from config.issues import ProfileIssue
from config.profile import (
    PROFILE_VERSION,
    TODO,
    ProfileValidationError,
    checked_profile,
    in_todays_form,
    still_marked,
)

EMPTY_PROFILE: Final = f"""\
# Maschinenprofil, angelegt unter „Konfiguration“.
# Was jede Angabe bedeutet, steht in docs/wiki/referenz/maschinenprofil.md.

profile_version = {PROFILE_VERSION}

[machine]

[controller]

[axes.x]

[axes.x.homing]
sequence = 1

[axes.y]

[axes.y.homing]
sequence = 1

# Null ist ganz oben, nach unten zählt es negativ.
[axes.z]
travel_max_mm = 0.0

# Z fährt zuerst, damit das Werkzeug aus dem Teil ist.
[axes.z.homing]
sequence = 0
direction = "plus"

[spindle]
"""
"""Damit beginnt ein neues Profil. Vorbelegt ist nur, was für jede Fräse gilt."""
_TERMINALS: Final = ({"input", "contact"}, {"output", "inverted"})
"""Solche kleinen Abschnitte stehen in einer Zeile."""

_TOO_UNUSUAL: Final = (
    "Dieses Profil ist so geschrieben, dass sich einzelne Angaben darin nicht sicher ändern "
    "lassen. Im Expertenmodus geht es."
)

_PLACE: Final = Path("Entwurf")
"""Der Text liegt noch in keiner Datei."""

Place = tuple[str, ...]
Section = Container | AbstractTable


class ProfileTextError(ValueError):
    """Der Text ist so nicht zu lesen oder zu ändern. Die Meldung ist für den Bediener."""


@dataclass(frozen=True)
class Given:
    """Was in einem Profil steht, auch wenn noch etwas fehlt."""

    values: dict[str, Any]
    """Ohne Angaben, neben denen noch ``TODO`` steht. Ihr Wert ist nur ein Beispiel."""
    marked_lines: tuple[int, ...]
    """Zeilen, in denen ``TODO`` allein steht, also neben keiner Angabe."""


@dataclass(frozen=True)
class Edited:
    """Ein Profiltext nach einer Änderung, und was die Prüfung daran findet."""

    content: str
    values: Mapping[str, Any]
    issues: tuple[ProfileIssue, ...]
    unreadable: str | None = None

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``profile-management.schema.json``."""
        return {
            "v": 1,
            "content": self.content,
            "values": _without_what_json_lacks(self.values),
            "unreadable": self.unreadable,
            "errors": [asdict(issue) for issue in self.issues],
        }


def edited(text: str | None, changes: Sequence[tuple[str, object]]) -> Edited:
    """Sag, wie der Text mit diesen Änderungen lautet, was dann darin steht und was noch fehlt.

    ``None`` beginnt mit einem leeren Profil. Gespeichert wird nichts.

    SAFETY: What stands next to a TODO is left out, here and for the check. It is only an example,
    and the check names the field as missing.
    """
    content = EMPTY_PROFILE if text is None else text
    if changes:
        content = changed(content, changes)
    try:
        found = given(content)
    except ProfileTextError as error:
        return Edited(content, {}, (), str(error))
    issues = [still_marked(found.marked_lines)] if found.marked_lines else []
    try:
        checked_profile(found.values, _PLACE)
    except ProfileValidationError as error:
        issues += error.issues
    return Edited(content, found.values, tuple(issues))


def given(text: str) -> Given:
    """Lies, was im Text steht, in der heutigen Form."""
    document, values = _parsed(text), tomllib.loads(text)
    for place, item in _statements(document):
        if _is_marked(item):
            _put_in(values, place, None)
            _unmark(item)
    lines = tomlkit.dumps(document).splitlines()
    marked = tuple(number for number, line in enumerate(lines, start=1) if TODO in line)
    return Given(_todays(values), marked)


def changed(text: str, changes: Sequence[tuple[str, object]]) -> str:
    """Trage diese Angaben ein, ``None`` entfernt eine. Ihr ``TODO`` verschwindet, mehr nicht.

    SAFETY: The machine moves with what is written there. So the new text is read back with the
    parser that the service itself uses. If it says anything but the old values with exactly these
    changes, nobody gets it.
    """
    document, now = _parsed(text), tomllib.loads(text)
    target, marked = copy.deepcopy(_todays(now)), _marked(document)
    wanted = {tuple(dotted.split(".")): value for dotted, value in changes}
    if not all(map(_is_finite, wanted.values())):
        raise ProfileTextError("Eine der Zahlen ist zu groß.")
    for place in marked:
        if any(_is_below(one, place) for one in wanted):
            # SAFETY: Whoever names the input has said nothing about the contact next to it.
            _put_in(target, place, None)
    for place, value in wanted.items():
        _put_in(target, place, value)
    try:
        _adapt(document, now, target, set(wanted), ())
        result = tomlkit.dumps(document)
        if not text.endswith("\n\n"):
            result = f"{result.rstrip()}\n"
        says_the_same = _canonical(tomllib.loads(result)) == _canonical(target)
        unmarked = marked ^ _marked(_parsed(result))
    except (ValueError, LookupError, TypeError, AttributeError) as error:
        raise ProfileTextError(_TOO_UNUSUAL) from error
    settled = {one for one in marked for place in wanted if _touches(place, one)}
    if not says_the_same or not unmarked <= settled:
        raise ProfileTextError(_TOO_UNUSUAL)
    return result


def _parsed(text: str) -> tomlkit.TOMLDocument:
    try:
        tomllib.loads(text)
        return tomlkit.parse(text)
    except ValueError as error:
        raise ProfileTextError(f"Das Profil ist kein gültiges TOML: {error}") from error


def _todays(values: dict[str, Any]) -> dict[str, Any]:
    try:
        return in_todays_form(values, _PLACE)
    except ProfileValidationError as error:
        raise ProfileTextError(error.issues[0].message) from error


def _canonical(values: object) -> str:
    """Für Python ist ``1 == True``. Im Profil nicht."""
    return json.dumps(values, sort_keys=True, ensure_ascii=False)


# ---- Werte ---------------------------------------------------------------------------------------


def _put_in(values: dict[str, Any], place: Place, value: object) -> None:
    *above, name = place
    for part in above:
        below = values.get(part)
        if value is None and below is None:
            return
        if not isinstance(below, dict):
            below = values[part] = {}
        values = below
    if value is None:
        values.pop(name, None)
    else:
        values[name] = value


def _without_what_json_lacks(value: Any) -> Any:
    """In TOML gibt es auch ein Datum und Unendlich. Beides passt in kein Feld, und die Prüfung
    nennt es."""
    if isinstance(value, Mapping):
        plain = {name: _without_what_json_lacks(one) for name, one in value.items()}
        return {name: one for name, one in plain.items() if one is not None}
    if isinstance(value, list):
        return [_without_what_json_lacks(one) for one in value]
    is_known = isinstance(value, str | int | float) and _is_finite(value)
    return value if is_known else None


def _is_finite(value: object) -> bool:
    if isinstance(value, Mapping):
        return all(map(_is_finite, value.values()))
    return not isinstance(value, float) or math.isfinite(value)


def _is_below(place: Place, other: Place) -> bool:
    return len(place) > len(other) and place[: len(other)] == other


def _touches(place: Place, other: Place) -> bool:
    return place == other or _is_below(place, other) or _is_below(other, place)


# ---- Text ----------------------------------------------------------------------------------------


def _adapt(
    section: Section,
    now: Mapping[str, Any],
    target: Mapping[str, Any],
    wanted: Set[Place],
    at: Place,
) -> None:
    """Ändere am Text, was anders lauten soll."""
    for name in now:
        if name not in target:
            del section[name]
    for name, value in target.items():
        place = (*at, name)
        if name not in now:
            _add(section, name, value)
            continue
        item = _item(section, name)
        if isinstance(value, Mapping) and not isinstance(item, InlineTable):
            _adapt(cast(Section, item), now[name], value, wanted, place)
            continue
        if _canonical(now[name]) != _canonical(value):
            section[name] = _as_item(value)
            item = _item(section, name)
        if any(_touches(one, place) for one in wanted):
            _unmark(item)  # Auch wenn der Wert schon so dastand: Jetzt hat ihn jemand bestätigt.


def _item(section: Section, name: str) -> Item:
    return cast(Item, _contents(section).item(name))


def _contents(section: Section) -> Container:
    return section.value if isinstance(section, AbstractTable) else section


def _add(section: Section, name: str, value: object) -> None:
    item = _as_item(value)
    if not isinstance(item, Table):
        section.append(name, item)
        return
    # Was über der nächsten Überschrift steht, gehört für TOML noch zum Abschnitt davor.
    behind = _taken_from_the_end(section)
    section.append(name, item)
    end = _last_section(item)
    end.extend(behind or [(None, tomlkit.nl())])


def _taken_from_the_end(section: Section) -> list[tuple[Any, Item]]:
    body, taken = _last_section(section), list[tuple[Any, Item]]()
    while body and isinstance(body[-1][1], Whitespace | Comment):
        taken.insert(0, body.pop())
    if taken and body:
        body.append((None, tomlkit.nl()))
    return taken


def _last_section(section: Section) -> list[tuple[Any, Item]]:
    """Nenne den Inhalt des Abschnitts, der in diesem als letzter steht."""
    body = _contents(section).body
    if body and isinstance(body[-1][1], Table):
        return _last_section(body[-1][1])
    return body


def _as_item(value: object) -> Item:
    if not isinstance(value, Mapping):
        return tomlkit.item(value)
    if value and any(set(value) <= terminal for terminal in _TERMINALS):
        entries = ", ".join(
            f"{name} = {tomlkit.item(one).as_string()}" for name, one in value.items()
        )
        return tomlkit.parse(f"x = {{ {entries} }}\n").item("x")
    table = tomlkit.table()
    for name, one in value.items():
        table.append(name, _as_item(one))
    return table


# ---- Die Marke -----------------------------------------------------------------------------------


def _statements(section: Section, at: Place = ()) -> Iterator[tuple[Place, Item]]:
    """Gehe alle Angaben durch. Was in einer Zeile steht, ist eine."""
    for key, item in _contents(section).body:
        if key is None:
            continue
        place = (*at, *(part.key for part in key))
        if isinstance(item, Table):
            yield from _statements(item, place)
        else:
            yield place, item


def _marked(document: tomlkit.TOMLDocument) -> set[Place]:
    return {place for place, item in _statements(document) if _is_marked(item)}


def _is_marked(item: Item) -> bool:
    return TODO in item.as_string() or TODO in item.trivia.comment


def _unmark(item: Item) -> None:
    kept = item.trivia.comment.partition(TODO)[0].rstrip()
    item.trivia.comment = "" if kept == "#" else kept
    if not item.trivia.comment:
        item.trivia.comment_ws = ""
