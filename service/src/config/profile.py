"""Laden und Validieren der TOML-Maschinenprofile."""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from api.schemas import ApiSchemaValidator, SchemaValidationError


class ProfileValidationError(ValueError):
    """Das Maschinenprofil verletzt Schema- oder Konsistenzregeln."""


@dataclass(frozen=True)
class HomingProfile:
    """Referenzfahrt-Parameter einer Achse."""

    sequence: int
    direction: str
    velocity_mm_min: float


@dataclass(frozen=True)
class AxisProfile:
    """Verfahrweg, Dynamik und Referenzfahrt einer Achse."""

    travel_min_mm: float
    travel_max_mm: float
    max_velocity_mm_min: float
    max_accel_mm_s2: float
    homing: HomingProfile


@dataclass(frozen=True)
class SpindleProfile:
    """Konfiguration der Spindel."""

    control: str
    rpm_min: float
    rpm_max: float


@dataclass(frozen=True)
class MachineProfile:
    """Typisiertes, gegen den API-Vertrag validiertes Maschinenprofil."""

    source_path: Path
    runtime_name: str
    machine_name: str
    connection_driver: str
    axes: dict[str, AxisProfile]
    spindle: SpindleProfile
    custom_hal_lines: tuple[str, ...]


def load_profile(path: Path, schema_validator: ApiSchemaValidator | None = None) -> MachineProfile:
    """Lade ein TOML-Profil und validiere es gegen den API-Vertrag."""
    resolved_path = path.expanduser().resolve()
    try:
        with resolved_path.open("rb") as profile_file:
            document: dict[str, Any] = tomllib.load(profile_file)
    except FileNotFoundError as error:
        message = f"Profile file not found: {resolved_path}"
        raise ProfileValidationError(message) from error
    except tomllib.TOMLDecodeError as error:
        message = f"Profile {resolved_path} contains invalid TOML: {error}"
        raise ProfileValidationError(message) from error

    validator = schema_validator or ApiSchemaValidator()
    try:
        validator.validate_profile(document)
    except SchemaValidationError as error:
        message = f"Profile {resolved_path} is invalid:\n{error}"
        raise ProfileValidationError(message) from error

    profile = _to_machine_profile(document, resolved_path)
    _validate_semantics(profile)
    return profile


def _to_machine_profile(document: dict[str, Any], source_path: Path) -> MachineProfile:
    machine = _as_mapping(document["machine"])
    connection = _as_mapping(document["connection"])
    raw_axes = _as_mapping(document["axes"])
    axes = {
        axis_name: _to_axis_profile(_as_mapping(raw_axes[axis_name]))
        for axis_name in ("x", "y", "z")
    }
    spindle_data = _as_mapping(document["spindle"])

    custom_hal_lines: tuple[str, ...] = ()
    if "custom_hal" in document:
        custom_hal = _as_mapping(document["custom_hal"])
        custom_hal_lines = tuple(_as_string(item) for item in _as_list(custom_hal["lines"]))

    return MachineProfile(
        source_path=source_path,
        runtime_name=source_path.stem,
        machine_name=_as_string(machine["name"]),
        connection_driver=_as_string(connection["driver"]),
        axes=axes,
        spindle=SpindleProfile(
            control=_as_string(spindle_data["control"]),
            rpm_min=_as_number(spindle_data["rpm_min"]),
            rpm_max=_as_number(spindle_data["rpm_max"]),
        ),
        custom_hal_lines=custom_hal_lines,
    )


def _to_axis_profile(raw_axis: dict[str, object]) -> AxisProfile:
    homing = _as_mapping(raw_axis["homing"])
    return AxisProfile(
        travel_min_mm=_as_number(raw_axis["travel_min_mm"]),
        travel_max_mm=_as_number(raw_axis["travel_max_mm"]),
        max_velocity_mm_min=_as_number(raw_axis["max_velocity_mm_min"]),
        max_accel_mm_s2=_as_number(raw_axis["max_accel_mm_s2"]),
        homing=HomingProfile(
            sequence=_as_integer(homing["sequence"]),
            direction=_as_string(homing["direction"]),
            velocity_mm_min=_as_number(homing["velocity_mm_min"]),
        ),
    )


def _validate_semantics(profile: MachineProfile) -> None:
    errors: list[str] = []
    for axis_name, axis in profile.axes.items():
        _append_non_finite_errors(
            errors,
            {
                f'$["axes"]["{axis_name}"]["travel_min_mm"]': axis.travel_min_mm,
                f'$["axes"]["{axis_name}"]["travel_max_mm"]': axis.travel_max_mm,
                f'$["axes"]["{axis_name}"]["max_velocity_mm_min"]': axis.max_velocity_mm_min,
                f'$["axes"]["{axis_name}"]["max_accel_mm_s2"]': axis.max_accel_mm_s2,
                f'$["axes"]["{axis_name}"]["homing"]["velocity_mm_min"]': (
                    axis.homing.velocity_mm_min
                ),
            },
        )
        if axis.travel_min_mm >= axis.travel_max_mm:
            errors.append(
                f'$["axes"]["{axis_name}"]: Expected travel_min_mm < travel_max_mm; '
                f"found {axis.travel_min_mm} >= {axis.travel_max_mm}."
            )
        if axis.homing.velocity_mm_min > axis.max_velocity_mm_min:
            errors.append(
                f'$["axes"]["{axis_name}"]["homing"]["velocity_mm_min"]: '
                f"Expected a value no greater than max_velocity_mm_min; found "
                f"{axis.homing.velocity_mm_min} > {axis.max_velocity_mm_min}."
            )

    _append_non_finite_errors(
        errors,
        {
            '$["spindle"]["rpm_min"]': profile.spindle.rpm_min,
            '$["spindle"]["rpm_max"]': profile.spindle.rpm_max,
        },
    )
    if profile.spindle.rpm_min > profile.spindle.rpm_max:
        errors.append(
            '$["spindle"]: Expected rpm_min <= rpm_max; '
            f"found {profile.spindle.rpm_min} > {profile.spindle.rpm_max}."
        )
    if "\n" in profile.machine_name or "\r" in profile.machine_name:
        errors.append('$["machine"]["name"]: Expected a single-line INI value; found a newline.')
    if not profile.runtime_name:
        errors.append("$: Expected a profile filename with a non-empty stem; found an empty stem.")

    if errors:
        formatted_errors = "\n".join(f"- {error}" for error in errors)
        message = f"Profile {profile.source_path} is invalid:\n{formatted_errors}"
        raise ProfileValidationError(message)


def _append_non_finite_errors(errors: list[str], values: dict[str, float]) -> None:
    for path, value in values.items():
        if not math.isfinite(value):
            errors.append(f"{path}: Expected a finite number; found {value!r}.")


def _as_mapping(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        return {str(key): item for key, item in value.items()}
    raise TypeError(f"Expected an object after schema validation, found {type(value).__name__}.")


def _as_list(value: object) -> list[object]:
    if isinstance(value, list):
        return value
    raise TypeError(f"Expected an array after schema validation, found {type(value).__name__}.")


def _as_string(value: object) -> str:
    if isinstance(value, str):
        return value
    raise TypeError(f"Expected a string after schema validation, found {type(value).__name__}.")


def _as_number(value: object) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    raise TypeError(f"Expected a number after schema validation, found {type(value).__name__}.")


def _as_integer(value: object) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise TypeError(f"Expected an integer after schema validation, found {type(value).__name__}.")
