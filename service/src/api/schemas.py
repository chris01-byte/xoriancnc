"""JSON-Schema-Validierung für den XorianCNC-API-Vertrag."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

# Im Repository verweisen diese Dateien auf docs/api, beim Bauen des Pakets werden sie kopiert.
# So gehört zu jedem installierten Service genau der Vertrag, mit dem er gebaut wurde.
_CONTRACTS_DIRECTORY = Path(__file__).resolve().parent / "contracts"


class SchemaValidationError(ValueError):
    """Beschreibt verständlich, warum ein API-Dokument nicht valide ist."""


class ApiSchemaValidator:
    """Validiert API-Dokumente gegen die versionierten JSON-Schemas."""

    def __init__(self) -> None:
        self._registry = _schema_registry(_CONTRACTS_DIRECTORY)
        self._validators: dict[str, Draft202012Validator] = {}

    def profile_errors(self, document: object) -> tuple[list[ValidationError], dict[str, Any]]:
        """Nenne alle Fehler eines nach TOML geparsten Maschinenprofils und sein Schema dazu."""
        name = "profile.schema.json"
        validator = self._validator(name, name)
        schema = validator.schema
        assert isinstance(schema, dict)
        return sorted(validator.iter_errors(document), key=_error_sort_key), schema

    def validate_status(self, document: object) -> None:
        """Validiere eine Service-zu-UI-Statusnachricht."""
        self._validate(document, "status.schema.json")

    @property
    def status_fields(self) -> tuple[str, ...]:
        """Nenne die Felder des Status, die für jede Verbindung gleich sind."""
        definitions = _read_schema(_CONTRACTS_DIRECTORY / "status.schema.json")["$defs"]
        names = definitions["status_data"]["properties"]
        return tuple(name for name in names if name not in {"invalid", "access"})

    def validate_status_field(self, name: str, value: object) -> None:
        """Validiere ein einzelnes Feld des Status."""
        self._validate_definition(value, "status.schema.json", f"status_data/properties/{name}")

    def validate_clock_request(self, document: object) -> None:
        """Validiere die Frage der UI nach der Zeit des Service."""
        self._validate_definition(document, "clock.schema.json", "request")

    def validate_clock_response(self, document: object) -> None:
        """Validiere die Antwort darauf."""
        self._validate_definition(document, "clock.schema.json", "response")

    def validate_command_request(self, document: object) -> None:
        """Validiere ein UI-zu-Service-Kommando gegen genau die Anfrageform."""
        self._validate_definition(document, "command.schema.json", "request")

    def validate_command_receipt(self, document: object) -> None:
        """Validiere die Bestätigung, dass ein anhaltendes Kommando angekommen ist."""
        self._validate_definition(document, "command.schema.json", "receipt")

    def validate_command_response(self, document: object) -> None:
        """Validiere eine Service-zu-UI-Kommandoantwort gegen genau die Antwortform."""
        self._validate_definition(document, "command.schema.json", "response")

    def validate_access(self, document: object) -> None:
        """Validiere irgendeine Nachricht der LAN-Anmeldung."""
        self._validate(document, "access.schema.json")

    def validate_access_request(self, document: object) -> None:
        """Validiere eine LAN-Anmeldung vor jeder Status- oder Kommandofreigabe."""
        self._validate_definition(document, "access.schema.json", "request")

    def validate_access_response(self, document: object) -> None:
        """Validiere die service-seitige Rollenentscheidung einer LAN-Anmeldung."""
        self._validate_definition(document, "access.schema.json", "response")

    def validate_event(self, document: object) -> None:
        """Validiere ein asynchrones Service-zu-UI-Ereignis."""
        self._validate(document, "event.schema.json")

    def validate_machine_process(self, document: object) -> None:
        """Validiere eine Nachricht zwischen Service und Maschinenprozess."""
        self._validate(document, "machine-process.schema.json")

    def validate_machine_start(self, document: object) -> None:
        """Validiere eine Nachricht zwischen Service und Starter."""
        self._validate(document, "machine-start.schema.json")

    def validate_start_order(self, document: object) -> None:
        """Validiere den Auftrag, der an ``start`` hängt."""
        self._validate_definition(document, "machine-start.schema.json", "order")

    def validate_health(self, document: object) -> None:
        """Validiere den kompakten HTTP-Bereitschaftsschnappschuss."""
        self._validate(document, "health.schema.json")

    def validate_storage_error(self, document: object) -> None:
        """Validiere eine Ablehnung bei Sicherungen und USB-Sticks."""
        self._validate_definition(document, "backup.schema.json", "error")

    def validate_restore_plan(self, document: object) -> None:
        """Validiere, was sich beim Zurückspielen ändern würde."""
        self._validate_definition(document, "backup.schema.json", "restore_plan")

    def validate_restore_request(self, document: object) -> None:
        """Validiere den Auftrag, eine geprüfte Sicherung zurückzuspielen."""
        self._validate_definition(document, "backup.schema.json", "restore_request")

    def validate_restore_started(self, document: object) -> None:
        """Validiere die Antwort darauf."""
        self._validate_definition(document, "backup.schema.json", "restore_started")

    def validate_backup_manifest(self, document: object) -> None:
        """Validiere das Verzeichnis am Ende einer Sicherung."""
        self._validate_definition(document, "backup.schema.json", "manifest")

    def validate_stick_list(self, document: object) -> None:
        """Validiere die Liste der USB-Sticks."""
        self._validate_definition(document, "stick.schema.json", "stick_list")

    def validate_stick_written(self, document: object) -> None:
        """Validiere die Antwort auf eine geschriebene Datei."""
        self._validate_definition(document, "stick.schema.json", "written")

    def validate_log(self, document: object) -> None:
        """Validiere eine Antwort mit Einträgen des Protokolls."""
        self._validate_definition(document, "log.schema.json", "log")

    def validate_profile_list(self, document: object) -> None:
        """Validiere die Liste gespeicherter Profile."""
        self._validate_definition(document, "profile-management.schema.json", "profile_list")

    def validate_profile_put(self, document: object) -> None:
        """Validiere die Antwort eines gespeicherten Profilentwurfs."""
        self._validate_definition(document, "profile-management.schema.json", "profile_put")

    def validate_profile_delete(self, document: object) -> None:
        """Validiere die Antwort auf das Löschen eines Entwurfs."""
        self._validate_definition(document, "profile-management.schema.json", "profile_delete")

    def validate_profile_edit_request(self, document: object) -> None:
        """Prüfe die Frage, wie ein Profiltext mit einer Änderung lautet."""
        self._validate_definition(
            document, "profile-management.schema.json", "profile_edit_request"
        )

    def validate_profile_edit(self, document: object) -> None:
        """Prüfe die Antwort darauf."""
        self._validate_definition(document, "profile-management.schema.json", "profile_edit")

    def validate_profile_validation(self, document: object) -> None:
        """Validiere strukturierte Fehler eines vollständigen Profilchecks."""
        self._validate_definition(document, "profile-management.schema.json", "profile_validation")

    def validate_profile_activation_request(self, document: object) -> None:
        """Validiere den Auftrag zur Aktivierung mit den bestätigten Warnungen."""
        self._validate_definition(
            document, "profile-management.schema.json", "profile_activation_request"
        )

    def validate_profile_activation(self, document: object) -> None:
        """Validiere die kontrollierte Aktivierungsantwort."""
        self._validate_definition(document, "profile-management.schema.json", "profile_activation")

    def validate_controller_detection(self, document: object) -> None:
        """Validiere die lesende Aktion ``controller.detect``."""
        self._validate_definition(
            document, "profile-management.schema.json", "controller_detection"
        )

    def validate_profile_error(self, document: object) -> None:
        """Validiere eine Fehlerantwort der Profilverwaltung."""
        self._validate_definition(document, "profile-management.schema.json", "profile_error")

    def validate_tool_table(self, document: object) -> None:
        """Validiere einen revisionsnummerierten Werkzeugtabellen-Schnappschuss."""
        self._validate_definition(document, "tool.schema.json", "tool_table")

    def validate_length_from_position(self, document: object) -> None:
        """Prüfe eine Werkzeuglänge aus der Z-Position."""
        self._validate_definition(document, "tool.schema.json", "length_from_position")

    def validate_zero_history(self, document: object) -> None:
        """Prüfe den Verlauf der Nullpunkte."""
        self._validate_definition(document, "zero.schema.json", "zero_history")

    def validate_commissioning(self, document: object) -> None:
        """Prüfe die Antwortdaten von ``commissioning.get``."""
        self._validate_definition(document, "commissioning.schema.json", "document")

    def validate_preview(self, document: object) -> None:
        """Validiere eine serverseitig erzeugte Vorschau-Geometrie."""
        self._validate(document, "preview.schema.json")

    def validate_program_list(self, document: object) -> None:
        """Validiere die JSON-Antwort der Programmliste."""
        self._validate_definition(document, "program.schema.json", "program_list")

    def validate_program_upload(self, document: object) -> None:
        """Validiere die JSON-Antwort eines Programm-Uploads."""
        self._validate_definition(document, "program.schema.json", "program_upload")

    def validate_program_check(self, document: object) -> None:
        """Validiere die Antwortdaten einer Startprüfung."""
        self._validate_definition(document, "program.schema.json", "program_check")

    def validate_http_error(self, document: object) -> None:
        """Validiere eine HTTP-Fehlerantwort der Programmablage."""
        self._validate_definition(document, "program.schema.json", "http_error")

    def _validate(self, document: object, schema_name: str) -> None:
        self._validate_with_schema(document, schema_name, schema_name)

    def _validate_definition(self, document: object, schema_name: str, definition: str) -> None:
        validator_key = f"{schema_name}#/$defs/{definition}"
        wrapper = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$ref": validator_key,
        }
        self._validate_with_schema(document, validator_key, wrapper)

    def _validate_with_schema(
        self,
        document: object,
        validator_key: str,
        schema: str | dict[str, object],
    ) -> None:
        validator = self._validator(validator_key, schema)
        errors = sorted(validator.iter_errors(document), key=_error_sort_key)
        if errors:
            formatted_errors = "\n".join(f"- {_format_error(error)}" for error in errors)
            raise SchemaValidationError(f"{validator_key} validation failed:\n{formatted_errors}")

    def _validator(
        self, validator_key: str, schema: str | dict[str, object]
    ) -> Draft202012Validator:
        validator = self._validators.get(validator_key)
        if validator is None:
            schema_document = (
                _read_schema(_CONTRACTS_DIRECTORY / schema) if isinstance(schema, str) else schema
            )
            validator = Draft202012Validator(
                schema_document,
                registry=self._registry,
                format_checker=Draft202012Validator.FORMAT_CHECKER,
            )
            self._validators[validator_key] = validator
        return validator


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
