"""JSON-Schema-Validierung für den XorianCNC-API-Vertrag."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012


class SchemaValidationError(ValueError):
    """Beschreibt verständlich, warum ein API-Dokument nicht valide ist."""


class ApiSchemaValidator:
    """Validiert Profile und Statusnachrichten gegen die versionierten Schemas."""

    def __init__(self, api_directory: Path | None = None) -> None:
        self._api_directory = (api_directory or _find_api_directory()).resolve()
        self._registry = _schema_registry(self._api_directory)
        self._validators: dict[str, Draft202012Validator] = {}

    def validate_profile(self, document: object) -> None:
        """Validiere ein nach TOML geparstes Maschinenprofil."""
        self._validate(document, "profile.schema.json")

    def validate_status(self, document: object) -> None:
        """Validiere eine Service-zu-UI-Statusnachricht."""
        self._validate(document, "status.schema.json")

    def _validate(self, document: object, schema_name: str) -> None:
        validator = self._validators.get(schema_name)
        if validator is None:
            schema_path = self._api_directory / schema_name
            schema = _read_schema(schema_path)
            validator = Draft202012Validator(
                schema,
                registry=self._registry,
                format_checker=Draft202012Validator.FORMAT_CHECKER,
            )
            self._validators[schema_name] = validator
        errors = sorted(validator.iter_errors(document), key=_error_sort_key)
        if errors:
            formatted_errors = "\n".join(f"- {_format_error(error)}" for error in errors)
            raise SchemaValidationError(f"{schema_name} validation failed:\n{formatted_errors}")


def _find_api_directory() -> Path:
    candidates = (Path.cwd(), *Path(__file__).resolve().parents)
    for candidate in candidates:
        api_directory = candidate / "docs" / "api"
        if api_directory.is_dir():
            return api_directory
    packaged_contracts = Path(__file__).resolve().parent / "contracts"
    if packaged_contracts.is_dir():
        return packaged_contracts
    message = "Could not find docs/api for the XorianCNC API contract."
    raise FileNotFoundError(message)


def _read_schema(schema_path: Path) -> dict[str, Any]:
    with schema_path.open(encoding="utf-8") as schema_file:
        schema = json.load(schema_file)
    if not isinstance(schema, dict):
        message = f"Schema {schema_path} must contain a JSON object."
        raise ValueError(message)
    return schema


def _schema_registry(api_directory: Path) -> Registry:
    resources = []
    for schema_path in sorted(api_directory.glob("*.schema.json")):
        schema = _read_schema(schema_path)
        resource = Resource.from_contents(schema, default_specification=DRAFT202012)
        resources.append((schema_path.name, resource))
        resources.append((schema_path.as_uri(), resource))
    return Registry().with_resources(resources)


def _error_sort_key(error: ValidationError) -> tuple[str, ...]:
    return tuple(str(part) for part in error.absolute_path)


def _format_error(error: ValidationError) -> str:
    path = "$"
    for part in error.absolute_path:
        if isinstance(part, int):
            path += f"[{part}]"
        else:
            path += f"[{json.dumps(str(part), ensure_ascii=False)}]"

    expected = _as_json(error.validator_value)
    found = _as_json(error.instance)
    return f"{path}: Expected {expected}; found {found}. {error.message}"


def _as_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
