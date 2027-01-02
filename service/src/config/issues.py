"""Was an einem Profil nicht stimmt, so gesagt, dass man es beheben kann."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from jsonschema.exceptions import ValidationError


@dataclass(frozen=True)
class ProfileIssue:
    """Ein Fehler: wo, was dort stehen müsste, was dort steht und warum das wichtig ist."""

    path: str
    expected: str
    found: str
    message: str
    line: int | None = None
    """Die Zeile im Text, falls es eine einzelne ist."""

    def __str__(self) -> str:
        return f"{self.path}: Erwartet: {self.expected}; gefunden: {self.found}. {self.message}"


_TYPES: Final[Mapping[str, str]] = {
    "object": "ein Abschnitt",
    "array": "eine Liste",
    "string": "ein Text",
    "number": "eine Zahl",
    "integer": "eine ganze Zahl",
    "boolean": "true oder false",
}
_BOUNDS: Final[Mapping[str, str]] = {
    "minimum": "mindestens {}",
    "maximum": "höchstens {}",
    "exclusiveMinimum": "mehr als {}",
    "exclusiveMaximum": "weniger als {}",
    "minLength": "mindestens {} Zeichen",
    "maxLength": "höchstens {} Zeichen",
}


def schema_issues(
    errors: Iterable[ValidationError], schema: Mapping[str, Any]
) -> Iterator[ProfileIssue]:
    """Übersetze, was die Schemaprüfung findet. Die Erklärung steht im Schema selbst."""
    for error in errors:
        place = [str(part) for part in error.absolute_path]
        if error.validator == "required" and isinstance(error.instance, Mapping):
            yield from _missing(schema, place, error, error.validator_value)
        elif error.validator == "dependentRequired" and isinstance(error.instance, Mapping):
            needed = [name for names in error.validator_value.values() for name in names]
            yield from _missing(schema, place, error, needed)
        elif error.validator == "additionalProperties" and isinstance(error.instance, Mapping):
            known = error.schema.get("properties", {})
            for name in error.instance:
                if name not in known:
                    names = ", ".join(known)
                    yield ProfileIssue(
                        _dotted([*place, name]),
                        f"eine der Angaben {names}",
                        "eine unbekannte",
                        "Vielleicht ein Schreibfehler, oder sie gehört an eine andere Stelle.",
                    )
        else:
            yield _issue(schema, place, _expected(error), _found(error.instance))


def _missing(
    schema: Mapping[str, Any], place: Sequence[str], error: ValidationError, names: Iterable[str]
) -> Iterator[ProfileIssue]:
    # jsonschema nennt je Fehler nur einen Namen, und nur im englischen Satz.
    for name in names:
        if name not in error.instance and repr(name) in error.message:
            yield _issue(schema, [*place, name], "eine Angabe", "nichts")


def _expected(error: ValidationError) -> str:
    value = error.validator_value
    match error.validator:
        case "type":
            kinds = [value] if isinstance(value, str) else value
            return " oder ".join(_TYPES.get(kind, kind) for kind in kinds)
        case "const":
            return _found(value)
        case "enum":
            return "eines von " + ", ".join(_found(item) for item in value)
        case "anyOf":
            return "eine der beschriebenen Formen"
        case "format":
            return "eine IPv4-Adresse wie 192.168.1.121" if value == "ipv4" else str(value)
        case "pattern":
            return f"die Form {value}"
        case str(name) if name in _BOUNDS:
            return _BOUNDS[name].format(value)
        case "not":
            return "hier nichts"
        case _:
            return str(value)


def _found(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Mapping):
        return "ein Abschnitt"
    if isinstance(value, list):
        return "eine Liste"
    return f"„{value}“" if isinstance(value, str) else str(value)


def _issue(
    schema: Mapping[str, Any], place: Sequence[str], expected: str, found: str
) -> ProfileIssue:
    message = _description(schema, place) or "Diese Angabe braucht jedes Profil."
    return ProfileIssue(_dotted(place) or "Profil", expected, found, message)


def _dotted(place: Sequence[str]) -> str:
    return ".".join(place)


def _description(schema: Mapping[str, Any], place: Sequence[str]) -> str | None:
    """Folge dem Weg durch das Schema. Die Beschreibung an der Stelle geht vor der des Bausteins."""
    node: Mapping[str, Any] = schema
    text: str | None = None
    for name in place:
        node = _resolved(schema, node)
        found = node.get("properties", {}).get(name)
        if not isinstance(found, Mapping):
            return None
        node, text = found, found.get("description")
    return text or _resolved(schema, node).get("description")


def _resolved(schema: Mapping[str, Any], node: Mapping[str, Any]) -> Mapping[str, Any]:
    prefix = "#/$defs/"
    while str(node.get("$ref", "")).startswith(prefix):
        node = schema["$defs"][node["$ref"].removeprefix(prefix)]
    return node
