"""Tests für die reine Modbus-Spindeltelemetrie ohne Hardwarezugriff."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from api.schemas import ApiSchemaValidator
from config.profile import ModbusRegister, ProfileValidationError, load_profile
from core.commands import MachineCommandService
from core.modbus import (
    SpindleTelemetryPoller,
    decode_register_value,
    encode_register_value,
    simulated_source,
)
from core.simulator import SimulatorRuntime
from tests.fakes import FakeMachineControl


def test_decodes_signed_scaled_and_reordered_register_types() -> None:
    """Datentyp, Vorzeichen, Skalierung und beide Reihenfolgen bleiben profilgesteuert."""
    cases = (
        (ModbusRegister(0, "int16", 0.1, "C", "big", "big"), -12.3),
        (ModbusRegister(0, "uint16", 0.1, "A", "little", "big"), 12.4),
        (ModbusRegister(0, "int32", 0.01, "rpm", "big", "little"), -1234.56),
        (ModbusRegister(0, "uint32", 1.0, "rpm", "little", "little"), 123456.0),
        (ModbusRegister(0, "float32", 1.0, "A", "big", "little"), 23.75),
    )

    for specification, value in cases:
        registers = encode_register_value(specification, value)
        assert decode_register_value(registers, specification) == pytest.approx(value, abs=1e-5)


def test_marks_telemetry_stale_once_and_recovers(repository_root: Path) -> None:
    """Ein Ausfall blockiert nichts, erzeugt aber genau eine sichtbare Warnung."""
    profile = _modbus_profile(repository_root)
    source = simulated_source(profile)
    poller = SpindleTelemetryPoller(profile, source)

    poller.poll_once()
    assert poller.snapshot().stale is False
    source.set_outage(True)
    for _ in range(profile.failure_threshold):
        poller.poll_once()

    stale = poller.snapshot()
    assert stale.stale is True
    assert stale.link == "error"
    assert stale.rpm_actual == 12000.0
    warnings = poller.drain_events()
    assert [event["name"] for event in warnings] == ["warning"]
    poller.poll_once()
    assert poller.drain_events() == []

    source.set_outage(False)
    poller.poll_once()
    recovered = poller.snapshot()
    assert recovered.stale is False
    assert recovered.link == "sim"


def test_injected_drive_fault_generates_exactly_one_event(repository_root: Path) -> None:
    """Derselbe aktive Fehlercode darf das Ereignisprotokoll nicht fluten."""
    profile = _modbus_profile(repository_root)
    source = simulated_source(profile)
    poller = SpindleTelemetryPoller(profile, source)

    source.set_measurement(profile.registers["drive_fault"], 42.0)
    poller.poll_once()
    first = poller.drain_events()
    poller.poll_once()

    assert first[0]["name"] == "spindle_drive_fault"
    assert first[0]["data"] == {"code": 42, "text": "Simulierter Umrichterfehler"}
    assert poller.drain_events() == []


def test_extended_fake_status_validates_against_the_contract(repository_root: Path) -> None:
    profile = load_profile(repository_root / "profiles/sim.toml")
    status = MachineCommandService(FakeMachineControl(), profile).snapshot()
    status["access"] = {"role": "operator", "lan_enabled": False}
    document = {"v": 1, "type": "status", "seq": 0, "full": True, "data": status}

    ApiSchemaValidator().validate_status(document)


def test_command_service_forwards_telemetry_events_once(repository_root: Path) -> None:
    """Der gemeinsame Event-Poller erreicht den WebSocket-Kanal ohne Bewegungsweg."""
    control = FakeMachineControl()
    control.telemetry_events.append(
        {
            "v": 1,
            "type": "event",
            "event_id": "spindle-drive-fault-1",
            "name": "spindle_drive_fault",
            "severity": "error",
            "message": "Umrichterfehler 42: Simulierter Umrichterfehler",
            "requires_ack": False,
            "data": {"code": 42, "text": "Simulierter Umrichterfehler"},
            "timestamp": "2026-07-11T12:00:00Z",
        }
    )
    service = MachineCommandService(control, load_profile(repository_root / "profiles/sim.toml"))

    events = service.drain_events()

    assert [event["name"] for event in events] == ["spindle_drive_fault"]
    assert service.drain_events() == []


def test_simulator_profile_exposes_plausible_telemetry_in_status(
    repository_root: Path, tmp_path: Path
) -> None:
    """Die Simulationsquelle erreicht denselben Status-Adapter wie eine RTU-Quelle."""
    profile = load_profile(repository_root / "profiles/sim.toml")
    modbus = profile.spindle.modbus
    assert modbus is not None
    runtime = SimulatorRuntime(
        profile,
        runtime_directory=tmp_path,
        telemetry_source=simulated_source(modbus),
    )
    poller = runtime._telemetry_poller
    assert poller is not None
    poller.poll_once()
    status: dict[str, object] = {"spindle": {"rpm_actual": None}}
    links: dict[str, str] = {}

    runtime._apply_spindle_telemetry(status, links)

    spindle = status["spindle"]
    assert isinstance(spindle, dict)
    assert spindle["rpm_actual"] == pytest.approx(12000.0)
    assert spindle["current_a"] == pytest.approx(2.4)
    assert spindle["temp_c"] == pytest.approx(36.5)
    assert spindle["drive_fault"] == {"code": 0, "text": "Kein Umrichterfehler"}
    assert spindle["stale"] is False
    assert links["modbus"] == "sim"


def test_rejects_unknown_modbus_data_type_and_nonpositive_interval(
    repository_root: Path, tmp_path: Path
) -> None:
    source = (repository_root / "profiles/sim.toml").read_text(encoding="utf-8")
    unknown_type = tmp_path / "unknown-modbus-type.toml"
    unknown_type.write_text(source.replace('data_type = "uint16"', 'data_type = "word"', 1))
    invalid_interval = tmp_path / "invalid-modbus-interval.toml"
    invalid_interval.write_text(source.replace("poll_interval_ms = 100", "poll_interval_ms = 0"))

    with pytest.raises(ProfileValidationError, match=r'\["data_type"\]'):
        load_profile(unknown_type)
    with pytest.raises(ProfileValidationError, match=r'\["poll_interval_ms"\]'):
        load_profile(invalid_interval)


def _modbus_profile(repository_root: Path):
    profile = load_profile(repository_root / "profiles/sim.toml")
    modbus = profile.spindle.modbus
    assert modbus is not None
    return replace(modbus, failure_threshold=3)
