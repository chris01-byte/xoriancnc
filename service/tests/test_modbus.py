"""Tests für die reine Modbus-Spindeltelemetrie ohne Hardwarezugriff."""

from __future__ import annotations

import itertools
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from api.schemas import ApiSchemaValidator
from config.profile import ModbusProfile, ModbusRegister, ProfileValidationError, load_profile
from core.events import new_event
from core.modbus import (
    SimulatedDrive,
    SimulatedModbusSource,
    SpindleTelemetryPoller,
    _ReportedFault,
    decode_register_value,
    encode_register_value,
)
from core.simulator import SimulatorRuntime
from core.status_fields import spindle_field
from tests.fakes import FakeMachineControl, command_service, validate_event, validate_snapshot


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


def simulated_source(profile: ModbusProfile) -> SimulatedModbusSource:
    """Ein Umrichter, der immer dasselbe misst."""
    source = SimulatedModbusSource()
    values = {"rpm_actual": 12000.0, "current_a": 2.4, "temp_c": 36.5, "drive_fault": 0.0}
    for name, value in values.items():
        source.set_measurement(profile.registers[name], value)
    return source


def test_the_simulated_spindle_runs_up_and_down(repository_root: Path) -> None:
    """Sie meldete immer 12 000 U/min, auch im Stillstand."""
    profile = _modbus_profile(repository_root)
    now, wanted = 0.0, 0.0
    drive = SimulatedDrive(profile, 24000.0, lambda: wanted, lambda: now)
    poller = SpindleTelemetryPoller(profile, drive)

    def after(seconds: float) -> tuple[float | None, float | None]:
        nonlocal now
        now += seconds
        poller.poll_once()
        measured = poller.snapshot()
        return measured.rpm_actual, measured.current_a

    assert after(5.0) == (0.0, 0.0)
    wanted = 9000.0
    assert after(0.0) == (0.0, 0.0)
    assert after(1.0) == (6000.0, pytest.approx(2.4))
    assert after(1.0) == (9000.0, pytest.approx(2.4))
    wanted = 0.0
    assert after(0.5) == (6000.0, pytest.approx(2.4))
    assert after(2.0) == (0.0, 0.0)
    wanted = 99999.0  # Mehr gibt der Umrichter nicht her.
    assert after(60.0) == (24000.0, pytest.approx(2.4))


@pytest.mark.parametrize(
    ("spindle", "override", "wanted"),
    [
        ({"direction": "cw", "rpm_set": 5000.0}, 120.0, 6000.0),
        ({"direction": "ccw", "rpm_set": 5000.0}, 100.0, 5000.0),
        ({"direction": "stopped", "rpm_set": 5000.0}, 100.0, 0.0),
        (None, 100.0, 0.0),  # Ohne Steuerung schaltet die Freigabekette sie ab.
    ],
)
def test_the_simulated_spindle_does_what_linuxcnc_wants(
    repository_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    spindle: dict[str, object] | None,
    override: float,
    wanted: float,
) -> None:
    runtime = SimulatorRuntime(
        load_profile(repository_root / "profiles/sim.toml"), runtime_directory=tmp_path
    )
    machine = {"spindle": spindle, "overrides": {"spindle": override}} if spindle else None
    monkeypatch.setattr(SimulatorRuntime, "machine", machine)
    poller = runtime._telemetry_poller
    assert poller is not None

    poller.poll_once()
    time.sleep(0.05)
    drive = poller._source
    assert isinstance(drive, SimulatedDrive)
    drive._followed_at -= 10.0  # So lange ist die Rampe längst zu Ende.
    poller.poll_once()

    assert runtime.snapshot()["spindle"]["rpm_actual"] == wanted  # type: ignore[index]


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
    assert [(event["name"], event["severity"]) for event in warnings] == [("message", "warning")]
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


# Was in den Registern stehen kann, je Datentyp: beide Enden, Null und bei Kommazahlen alles, was
# keine gewöhnliche Zahl ist.
_EXTREMES = {
    "int16": [(0x0000,), (0x8000,), (0x7FFF,), (0xFFFF,)],
    "uint16": [(0x0000,), (0x8000,), (0x7FFF,), (0xFFFF,)],
    "int32": [(0, 0), (0x8000, 0), (0x7FFF, 0xFFFF), (0xFFFF, 0xFFFF)],
    "uint32": [(0, 0), (0x8000, 0), (0x7FFF, 0xFFFF), (0xFFFF, 0xFFFF)],
    "float32": [
        *[(0, 0), (0x8000, 0), (0x0000, 0x0001), (0x7F7F, 0xFFFF), (0xFF7F, 0xFFFF)],
        *[(0x7F80, 0x0000), (0xFF80, 0x0000), (0x7FC0, 0x0000), (0xFFFF, 0xFFFF)],
    ],
}
_QUANTITIES = ("rpm_actual", "current_a", "temp_c", "drive_fault")


@pytest.mark.parametrize("quantity", _QUANTITIES)
@pytest.mark.parametrize("data_type", sorted(_EXTREMES))
def test_whatever_a_register_holds_the_status_stays_valid(
    repository_root: Path, quantity: str, data_type: str
) -> None:
    """„Keine Zahl" beendete die Abfrage für immer, -1 als Fehlercode trennte jede Verbindung."""
    profile = _with_register(_modbus_profile(repository_root), quantity, data_type)
    source = simulated_source(profile)
    poller = SpindleTelemetryPoller(profile, source)
    validator = ApiSchemaValidator()

    for registers in _EXTREMES[data_type]:
        source.set_registers(profile.registers[quantity].address, registers)
        poller.poll_once()

        validator.validate_status_field("spindle", _spindle_field(poller))
        for event in poller.drain_events():
            validate_event(event)

        source.set_measurement(profile.registers[quantity], 7.0)
        poller.poll_once()
        fields = poller.snapshot().as_status_fields()
        fault = fields["drive_fault"]
        assert isinstance(fault, dict)
        assert (fault["code"] if quantity == "drive_fault" else fields[quantity]) == 7


@pytest.mark.parametrize(
    ("quantity", "value", "shown"),
    [
        ("rpm_actual", float("nan"), "keine Zahl"),
        ("current_a", 1.0e9, "1e+09"),
        ("temp_c", -273.5, "-273,5"),
        ("drive_fault", -1.0, "-1"),
        ("drive_fault", 41.6, "41,6"),
    ],
)
def test_an_impossible_value_is_empty_and_named_once(
    repository_root: Path, quantity: str, value: float, shown: str
) -> None:
    """Nur der eine Wert fehlt. Alle anderen gelten weiter, und nichts davon ist veraltet."""
    profile = _with_register(_modbus_profile(repository_root), quantity, "float32")
    source = simulated_source(profile)
    poller = SpindleTelemetryPoller(profile, source)
    source.set_measurement(profile.registers[quantity], value)

    for _ in range(5):
        poller.poll_once()

    telemetry = poller.snapshot()
    values = {
        "rpm_actual": telemetry.rpm_actual,
        "current_a": telemetry.current_a,
        "temp_c": telemetry.temp_c,
        "drive_fault": telemetry.fault_code,
    }
    assert values.pop(quantity) is None
    assert None not in values.values()
    assert telemetry.stale is False
    (warning,) = poller.drain_events()
    assert (warning["name"], warning["severity"]) == ("message", "warning")
    assert f"({shown})" in str(warning["message"])


def test_the_polling_survives_every_error(
    repository_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# Sonst stünden die letzten Werte für immer als frisch da, und niemand merkte es (B-34)."""
    profile = replace(_modbus_profile(repository_root), poll_interval_ms=5)
    source = simulated_source(profile)
    poller = SpindleTelemetryPoller(profile, source)
    broken = True
    record_success = poller._record_success

    def fail_at_first(measured: dict[str, float], began_at: float) -> None:
        if broken:
            raise ArithmeticError("Probe")
        record_success(measured, began_at)

    monkeypatch.setattr(poller, "_record_success", fail_at_first)
    poller.start()
    try:
        _wait_until(lambda: poller._consecutive_failures >= profile.failure_threshold)
        assert poller.snapshot().stale is True
        source.set_measurement(profile.registers["rpm_actual"], 5.0)
        broken = False
        _wait_until(lambda: poller.snapshot().rpm_actual == 5.0)
        assert poller.snapshot().stale is False
    finally:
        poller.stop()


def test_a_loose_contact_does_not_flood_the_messages(repository_root: Path) -> None:
    """Bei jeder Abfrage eine Meldung, und die Liste enthielte nach Sekunden nichts anderes."""
    profile = _modbus_profile(repository_root)
    source = simulated_source(profile)
    clock = _Clock()
    poller = SpindleTelemetryPoller(profile, source, clock)

    def names_after(seconds: float) -> list[object]:
        """Immer wieder viermal keine Antwort, dann viermal eine, jede zweite mit Fehlercode."""
        for poll in range(round(seconds * 10)):
            source.set_outage(poll % 8 < 4)
            source.set_measurement(profile.registers["drive_fault"], 42.0 * (poll % 2))
            poller.poll_once()
            clock.now += 0.1
        return [event["name"] for event in poller.drain_events()]

    assert names_after(60.0) == ["message", "spindle_drive_fault"]

    # War alles länger in Ordnung, ist derselbe Fehler wieder neu.
    source.set_outage(False)
    source.set_measurement(profile.registers["drive_fault"], 0.0)
    poller.poll_once()
    clock.now += 60.0
    assert names_after(1.0) == ["message", "spindle_drive_fault"]


def test_a_fault_that_keeps_coming_back_is_named_as_what_it_is(repository_root: Path) -> None:
    """Nach fünf Meldungen hieß es „ständig andere Fehler, bitte im Profil prüfen". Der Bediener
    suchte dann im Profil statt am Umrichter."""
    profile = _modbus_profile(repository_root)
    source = simulated_source(profile)
    clock = _Clock()
    poller = SpindleTelemetryPoller(profile, source, clock)

    reported_at = []
    for _ in range(4 * 60):
        for code in (3.0, 0.0):
            source.set_measurement(profile.registers["drive_fault"], code)
            poller.poll_once()
            for event in poller.drain_events():
                assert event["message"].startswith("Umrichterfehler 3")  # type: ignore[attr-defined]
                reported_at.append(clock.now)
            clock.now += 1.0 if code else 14.0

    # Eine Stunde lang alle 15 s. Die Abstände wachsen, verschwiegen wird er aber nie ganz.
    pauses = [later - earlier for earlier, later in itertools.pairwise(reported_at)]
    assert pauses == [15.0, 60.0, 120.0, 240.0, 480.0, 960.0]

    # War er lange weg, ist er wieder neu, und die Abstände beginnen von vorn.
    clock.now += 3700.0
    for _ in range(2):
        source.set_measurement(profile.registers["drive_fault"], 3.0)
        poller.poll_once()
        assert len(poller.drain_events()) == 1
        source.set_measurement(profile.registers["drive_fault"], 0.0)
        poller.poll_once()
        clock.now += 61.0


def test_a_fault_that_never_stops_coming_back_is_named_every_hour() -> None:
    """Wüchsen die Abstände immer weiter, stünde er nach zwei Tagen gar nicht mehr in der Liste."""
    fault = _ReportedFault(seen_at=0.0, reported_at=0.0)
    reported_at = [now for now in range(0, 48 * 3600, 60) if fault.comes_back(float(now))]

    pauses = [later - earlier for earlier, later in itertools.pairwise(reported_at)]
    assert pauses[-20:] == [3600] * 20


def test_only_so_many_faults_are_remembered(repository_root: Path) -> None:
    """Ein zählendes Register belegte sonst immer mehr Speicher. Vergessen wird der älteste."""
    profile = _modbus_profile(repository_root)
    source = simulated_source(profile)
    clock = _Clock()
    poller = SpindleTelemetryPoller(profile, source, clock)
    for code in range(1, 141):
        source.set_measurement(profile.registers["drive_fault"], float(code))
        poller.poll_once()
        clock.now += 60.0

    remembered = sorted(poller._reported_faults)
    assert len(remembered) == 100
    assert remembered[-1] == 140
    assert remembered[0] > 30


def test_a_register_that_only_counts_is_no_flood_of_faults(repository_root: Path) -> None:
    """Steht im Profil die falsche Adresse, ändert sich der „Fehlercode" bei jeder Abfrage."""
    profile = _modbus_profile(repository_root)
    source = simulated_source(profile)
    clock = _Clock()
    poller = SpindleTelemetryPoller(profile, source, clock)

    codes: Iterator[int] = itertools.count(1)
    for _ in range(600):
        source.set_measurement(profile.registers["drive_fault"], float(next(codes)))
        poller.poll_once()
        clock.now += 0.1

    names = [event["name"] for event in poller.drain_events()]
    # Fünf auf einmal, danach einer je Minute, und einmal der Hinweis auf das Profil.
    assert names[:6] == ["spindle_drive_fault"] * 5 + ["message"]
    assert len(names) <= 7
    assert poller.snapshot().fault_code == 600


def test_every_fault_is_reported_however_short_it_was(repository_root: Path) -> None:
    """Der zweite von zweien, die je zwei Sekunden anstanden, stand nirgends, auch nicht im
    Protokoll. Dabei nennt oft erst er die Ursache."""
    profile = _modbus_profile(repository_root)
    source = simulated_source(profile)
    clock = _Clock()
    poller = SpindleTelemetryPoller(profile, source, clock)

    for code in (3.0, 7.0, 3.0, 0.0, 7.0):
        source.set_measurement(profile.registers["drive_fault"], code)
        for _ in range(20):
            poller.poll_once()
            clock.now += 0.1

    events = poller.drain_events()
    assert [str(event["message"]).split(":")[0] for event in events] == [
        "Umrichterfehler 3",
        "Umrichterfehler 7",
    ]


def test_values_get_old_when_a_poll_never_returns(repository_root: Path) -> None:
    """# SAFETY: Ein Aufruf, der hängt, meldet auch keinen Fehler. Angezeigt blieben 12 000 U/min
    als frisch, tatsächlich waren es fünf."""
    profile = _modbus_profile(repository_root)
    source = simulated_source(profile)
    clock, go_on = _Clock(), threading.Event()
    go_on.set()
    poller = SpindleTelemetryPoller(profile, source, clock)
    read = source.read_holding_registers

    def sticky(address: int, count: int, slave_id: int) -> list[int]:
        go_on.wait(10.0)
        return read(address, count, slave_id)

    source.read_holding_registers = sticky  # type: ignore[method-assign]
    poller.start()
    try:
        assert _until(lambda: not poller.snapshot().stale)
        go_on.clear()
        time.sleep(0.3)
        clock.now += 1.0
        assert not poller.snapshot().stale

        clock.now += 9.0
        for _ in range(3):
            assert (poller.snapshot().stale, poller.snapshot().link) == (True, "error")
        (message,) = poller.drain_events()
        assert "hängt seit" in str(message["message"])

        go_on.set()
        assert _until(lambda: not poller.snapshot().stale)
    finally:
        go_on.set()
        poller.stop()


def test_a_spindle_that_stood_before_she_was_switched_on_does_not_stand_now(
    repository_root: Path,
) -> None:
    """# SAFETY: Der Umrichter antwortete genau beim Anlaufen nicht mehr. Nach dem „Stopp“ hieß es
    2,4 s lang „Spindel steht“, bei 13 000 U/min."""
    profile = _modbus_profile(repository_root)
    source = simulated_source(profile)
    source.set_measurement(profile.registers["rpm_actual"], 0.0)
    clock = _Clock()
    poller = SpindleTelemetryPoller(profile, source, clock)
    read = source.read_holding_registers

    def slow(address: int, count: int, slave_id: int) -> list[int]:
        clock.now += 0.5  # So lange dauert die Abfrage. Gemessen wird irgendwann darin.
        return read(address, count, slave_id)

    source.read_holding_registers = slow  # type: ignore[method-assign]
    began_at = clock.now
    poller.poll_once()

    assert _spindle_field(poller)["at_rest"] is True
    assert _spindle_field(poller, began_at - 0.1)["at_rest"] is True
    assert _spindle_field(poller, began_at + 0.1)["at_rest"] is None
    assert "switched_at" not in _spindle_field(poller)

    source.set_measurement(profile.registers["rpm_actual"], 300.0)
    poller.poll_once()
    assert _spindle_field(poller, clock.now + 1.0)["at_rest"] is False


def test_a_silent_drive_no_longer_says_that_a_switched_on_spindle_stands(
    repository_root: Path,
) -> None:
    """Sie lief gerade an, und bis zum dritten Fehlversuch hieß es „Spindel ein, aber steht“."""
    profile = _modbus_profile(repository_root)
    source = simulated_source(profile)
    source.set_measurement(profile.registers["rpm_actual"], 0.0)
    poller = SpindleTelemetryPoller(profile, source, _Clock())
    poller.poll_once()
    assert _spindle_field(poller, direction="cw")["at_rest"] is True

    def silent(*_: object) -> list[int]:
        raise OSError("keine Antwort")

    source.read_holding_registers = silent  # type: ignore[method-assign]
    poller.poll_once()

    assert _spindle_field(poller, direction="cw")["at_rest"] is None
    # Ist sie aus, läuft sie auch jetzt nicht an. Eine einzelne Störung ändert daran nichts.
    assert _spindle_field(poller)["at_rest"] is True


def test_an_overdue_poll_no_longer_says_that_a_switched_on_spindle_stands(
    repository_root: Path,
) -> None:
    """Kehrt die Abfrage gar nicht zurück, hieß es noch 2,5 s lang „Spindel ein, aber steht“."""
    profile = _modbus_profile(repository_root)
    source = simulated_source(profile)
    source.set_measurement(profile.registers["rpm_actual"], 0.0)
    clock = _Clock()
    poller = SpindleTelemetryPoller(profile, source, clock)
    poller.poll_once()

    clock.now += (profile.poll_interval_ms + len(profile.registers) * profile.timeout_ms) / 1000.0
    assert _spindle_field(poller, direction="cw")["at_rest"] is True
    clock.now += 0.01
    assert _spindle_field(poller, direction="cw")["at_rest"] is None
    assert _spindle_field(poller)["at_rest"] is True
    assert not poller.snapshot().stale


def test_extended_fake_status_validates_against_the_contract(repository_root: Path) -> None:
    profile = load_profile(repository_root / "profiles/sim.toml")

    validate_snapshot(command_service(FakeMachineControl(), profile).snapshot())


def test_command_service_forwards_telemetry_events_once(repository_root: Path) -> None:
    """Der gemeinsame Event-Poller erreicht den WebSocket-Kanal ohne Bewegungsweg."""
    control = FakeMachineControl()
    control.telemetry_events.append(
        new_event("spindle_drive_fault", "error", "Probe", {"code": 42, "text": "Probe"})
    )
    service = command_service(control, load_profile(repository_root / "profiles/sim.toml"))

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

    status = runtime.snapshot()

    spindle, links = status["spindle"], status["link"]
    assert isinstance(spindle, dict) and isinstance(links, dict)
    assert spindle["rpm_actual"] == pytest.approx(12000.0)
    assert spindle["current_a"] == pytest.approx(2.4)
    assert spindle["temp_c"] == pytest.approx(36.5)
    assert spindle["drive_fault"] == {"code": 0, "text": "Kein Umrichterfehler"}
    assert spindle["stale"] is False
    # SAFETY: LinuxCNC hat sie ausgeschaltet. Sie dreht trotzdem noch.
    assert (spindle["direction"], spindle["at_rest"]) == ("stopped", False)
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


class _Clock:
    """Eine Uhr, die nur der Test stellt."""

    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def _wait_until(condition: Callable[[], bool]) -> None:
    until = time.monotonic() + 5.0
    while not condition():
        assert time.monotonic() < until, "Darauf wartet der Test vergeblich."
        time.sleep(0.005)


def _with_register(profile: ModbusProfile, quantity: str, data_type: str) -> ModbusProfile:
    """Lies eine Größe aus eigenen Registern mit diesem Datentyp."""
    register = ModbusRegister(100, data_type, 1.0, "test", "big", "big")
    return replace(profile, registers={**profile.registers, quantity: register})


def _spindle_field(
    poller: SpindleTelemetryPoller, switched_at: float | None = None, direction: str = "stopped"
) -> dict[str, object]:
    wanted = {"direction": direction, "rpm_set": 0.0, "switched_at": switched_at}
    return spindle_field(wanted, poller.snapshot())


def _modbus_profile(repository_root: Path) -> ModbusProfile:
    profile = load_profile(repository_root / "profiles/sim.toml")
    modbus = profile.spindle.modbus
    assert modbus is not None
    return replace(modbus, failure_threshold=3)


def _until(condition: Callable[[], bool], seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True
