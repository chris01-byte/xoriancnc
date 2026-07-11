"""Lesende, austauschbare Modbus-RTU-Telemetrie für Spindelumrichter.

Dieser Modulpfad kennt keine Bewegungs- oder Sicherheitsentscheidung. Er
liefert ausschließlich Messwerte, deren Frische und nicht quittierbare
Diagnoseereignisse an den Service-Status.
"""

from __future__ import annotations

import struct
import threading
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from config.profile import ModbusProfile, ModbusRegister


class ModbusTelemetryError(RuntimeError):
    """Ein lesender Modbus-Zugriff oder seine Antwort ist ungültig."""


class ModbusRegisterSource(Protocol):
    """Kleine, synchron lesende Grenze für reale und simulierte Quellen."""

    def read_holding_registers(self, address: int, count: int, slave_id: int) -> list[int]:
        """Lese genau ``count`` Holding-Register ab ``address``."""


@dataclass(frozen=True)
class SpindleTelemetry:
    """Letzter bekannter Telemetrie-Schnappschuss für den Statusvertrag."""

    rpm_actual: float | None
    current_a: float | None
    temp_c: float | None
    fault_code: int | None
    fault_text: str | None
    stale: bool
    link: str

    def as_status_fields(self) -> dict[str, object]:
        """Rendere ausschließlich die Telemetrie-Felder des Statusvertrags."""
        return {
            "rpm_actual": self.rpm_actual,
            "current_a": self.current_a,
            "temp_c": self.temp_c,
            "drive_fault": {"code": self.fault_code, "text": self.fault_text},
            "stale": self.stale,
        }


class SimulatedModbusSource:
    """Injizierbare Modbus-Quelle für Simulator- und Einheitstests."""

    def __init__(self) -> None:
        self._registers: dict[int, int] = {}
        self._outage = False
        self._queued_failures = 0
        self._lock = threading.Lock()

    def set_measurement(self, register: ModbusRegister, value: float) -> None:
        """Kodiere einen plausiblen Messwert gemäß seiner Profilregisterkarte."""
        encoded = encode_register_value(register, value)
        with self._lock:
            for offset, item in enumerate(encoded):
                self._registers[register.address + offset] = item

    def set_outage(self, active: bool) -> None:
        """Simuliere eine anhaltende, lesende Verbindungsunterbrechung."""
        with self._lock:
            self._outage = active

    def fail_next_reads(self, count: int = 1) -> None:
        """Lasse die nächsten Lesezugriffe kontrolliert fehlschlagen."""
        if count <= 0:
            raise ValueError("count must be greater than zero")
        with self._lock:
            self._queued_failures += count

    def read_holding_registers(self, address: int, count: int, slave_id: int) -> list[int]:
        """Lies die simulierte Registerbank; ``slave_id`` bleibt absichtlich sichtbar."""
        del slave_id
        with self._lock:
            if self._outage or self._queued_failures > 0:
                if self._queued_failures > 0:
                    self._queued_failures -= 1
                raise ModbusTelemetryError("simulated Modbus connection is unavailable")
            try:
                return [self._registers[address + offset] for offset in range(count)]
            except KeyError as error:
                raise ModbusTelemetryError(
                    f"simulated register {error.args[0]} is not configured"
                ) from error


class PymodbusRtuSource:
    """Kapselt den seriellen, ausschließlich lesenden PyModbus-Client."""

    def __init__(self, profile: ModbusProfile) -> None:
        if profile.transport != "rtu" or profile.device is None:
            raise ValueError("PymodbusRtuSource requires a complete RTU profile")
        try:
            from pymodbus.client import ModbusSerialClient
        except ModuleNotFoundError as error:
            message = "pymodbus is not installed; install the xoriand runtime dependencies."
            raise ModbusTelemetryError(message) from error
        self._slave_id = _required_integer(profile.slave_id, "slave_id")
        self._client = ModbusSerialClient(
            profile.device,
            baudrate=_required_integer(profile.baudrate, "baudrate"),
            parity=_required_string(profile.parity, "parity"),
            timeout=profile.timeout_ms / 1000.0,
            retries=0,
        )

    def read_holding_registers(self, address: int, count: int, slave_id: int) -> list[int]:
        """Führe eine einzelne Funktionscode-03-Abfrage aus, niemals einen Schreibzugriff."""
        if slave_id != self._slave_id:
            raise ModbusTelemetryError("unexpected slave id for RTU source")
        if not self._client.connected and not self._client.connect():
            raise ModbusTelemetryError("could not connect to Modbus RTU device")
        try:
            response = self._client.read_holding_registers(
                address,
                count=count,
                device_id=slave_id,
            )
        except Exception as error:
            raise ModbusTelemetryError(f"Modbus RTU read failed: {error}") from error
        if response.isError():
            raise ModbusTelemetryError(f"Modbus RTU returned an error for register {address}")
        registers = getattr(response, "registers", None)
        if not isinstance(registers, list) or len(registers) != count:
            raise ModbusTelemetryError(
                f"Modbus RTU returned an incomplete register response for {address}"
            )
        if any(not isinstance(value, int) or not 0 <= value <= 0xFFFF for value in registers):
            raise ModbusTelemetryError(f"Modbus RTU returned invalid register values for {address}")
        return registers

    def close(self) -> None:
        """Schließe den seriellen Leseclient beim Service-Shutdown."""
        self._client.close()


class SpindleTelemetryPoller:
    """Pollt eine reine Messquelle außerhalb des LinuxCNC- und Bewegungswegs."""

    def __init__(self, profile: ModbusProfile, source: ModbusRegisterSource) -> None:
        self._profile = profile
        self._source = source
        self._lock = threading.Lock()
        self._stop_requested = threading.Event()
        self._thread: threading.Thread | None = None
        self._consecutive_failures = 0
        self._outage_notified = False
        self._last_fault_code = 0
        self._event_sequence = 0
        self._events: deque[dict[str, object]] = deque()
        self._telemetry = SpindleTelemetry(
            rpm_actual=None,
            current_a=None,
            temp_c=None,
            fault_code=None,
            fault_text=None,
            stale=True,
            link="sim" if profile.transport == "sim" else "disconnected",
        )

    def start(self) -> None:
        """Starte den Hintergrundpoller einmalig nach erfolgreichem LinuxCNC-Start."""
        with self._lock:
            if self._thread is not None:
                return
            self._stop_requested.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="xoriand-modbus-telemetry",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        """Beende die Beobachtung ohne irgendeinen Modbus-Schreibzugriff."""
        self._stop_requested.set()
        with self._lock:
            thread = self._thread
            self._thread = None
        if thread is not None:
            thread.join(timeout=(self._profile.timeout_ms / 1000.0) + 1.0)
        close = getattr(self._source, "close", None)
        if callable(close):
            close()

    def poll_once(self) -> None:
        """Führe einen einzelnen vollständigen Registerpoll aus; für Tests öffentlich."""
        try:
            decoded = {
                name: decode_register_value(
                    self._source.read_holding_registers(
                        register.address,
                        register_word_count(register.data_type),
                        _required_integer(self._profile.slave_id, "slave_id"),
                    ),
                    register,
                )
                for name, register in self._profile.registers.items()
            }
        except Exception as error:
            self._record_failure(error)
            return
        self._record_success(decoded)

    def snapshot(self) -> SpindleTelemetry:
        """Liefere den letzten atomar festgehaltenen Telemetrie-Schnappschuss."""
        with self._lock:
            return self._telemetry

    def drain_events(self) -> list[dict[str, object]]:
        """Liefere Warn- und Umrichterfehler genau einmal für den Event-Stream."""
        with self._lock:
            events = list(self._events)
            self._events.clear()
        return events

    def _run(self) -> None:
        self.poll_once()
        interval_seconds = self._profile.poll_interval_ms / 1000.0
        while not self._stop_requested.wait(interval_seconds):
            self.poll_once()

    def _record_failure(self, error: Exception) -> None:
        with self._lock:
            self._consecutive_failures += 1
            stale = self._consecutive_failures >= self._profile.failure_threshold
            if stale and not self._outage_notified:
                self._events.append(
                    _modbus_stale_event(
                        self._next_event_id("spindle-modbus-stale"),
                        self._consecutive_failures,
                        error,
                    )
                )
                self._outage_notified = True
            current = self._telemetry
            self._telemetry = SpindleTelemetry(
                rpm_actual=current.rpm_actual,
                current_a=current.current_a,
                temp_c=current.temp_c,
                fault_code=current.fault_code,
                fault_text=current.fault_text,
                stale=stale,
                link="error",
            )

    def _record_success(self, decoded: Mapping[str, float]) -> None:
        fault_code = round(decoded["drive_fault"])
        fault_text = self._profile.fault_texts.get(
            fault_code,
            f"Unbekannter Umrichterfehler ({fault_code})",
        )
        with self._lock:
            previous_fault = self._last_fault_code
            self._consecutive_failures = 0
            self._outage_notified = False
            self._last_fault_code = fault_code
            self._telemetry = SpindleTelemetry(
                rpm_actual=decoded["rpm_actual"],
                current_a=decoded["current_a"],
                temp_c=decoded["temp_c"],
                fault_code=fault_code,
                fault_text=fault_text,
                stale=False,
                link="sim" if self._profile.transport == "sim" else "connected",
            )
            if fault_code != 0 and fault_code != previous_fault:
                self._events.append(
                    _drive_fault_event(
                        self._next_event_id("spindle-drive-fault"), fault_code, fault_text
                    )
                )

    def _next_event_id(self, prefix: str) -> str:
        self._event_sequence += 1
        return f"{prefix}-{self._event_sequence}"


def simulated_source(profile: ModbusProfile) -> SimulatedModbusSource:
    """Erzeuge plausible Startwerte der Simulator-Spindel aus ihrer Registerkarte."""
    source = SimulatedModbusSource()
    defaults = {"rpm_actual": 12000.0, "current_a": 2.4, "temp_c": 36.5, "drive_fault": 0.0}
    for name, value in defaults.items():
        source.set_measurement(profile.registers[name], value)
    return source


def decode_register_value(registers: list[int], specification: ModbusRegister) -> float:
    """Dekodiere vorzeichen- und reihenfolgetreu und wende die Profilschritte an."""
    expected_count = register_word_count(specification.data_type)
    if len(registers) != expected_count:
        raise ModbusTelemetryError(
            f"Expected {expected_count} registers for {specification.data_type}; "
            f"found {len(registers)}."
        )
    words = list(registers)
    if specification.word_order == "little" and len(words) > 1:
        words.reverse()
    payload = b"".join(
        value.to_bytes(2, byteorder="big")[::-1]
        if specification.byte_order == "little"
        else value.to_bytes(2, byteorder="big")
        for value in words
    )
    format_code = _STRUCT_FORMATS[specification.data_type]
    return float(struct.unpack(f">{format_code}", payload)[0]) * specification.scale


def encode_register_value(specification: ModbusRegister, value: float) -> list[int]:
    """Kodiert Test- und Simulatorwerte spiegelbildlich zur Registerdekodierung."""
    format_code = _STRUCT_FORMATS[specification.data_type]
    unscaled = value / specification.scale
    packed_value: float | int
    if specification.data_type.startswith(("int", "uint")):
        packed_value = round(unscaled)
    else:
        packed_value = unscaled
    try:
        payload = struct.pack(f">{format_code}", packed_value)
    except struct.error as error:
        raise ModbusTelemetryError(
            f"Cannot encode {value!r} as {specification.data_type}."
        ) from error
    words = [payload[index : index + 2] for index in range(0, len(payload), 2)]
    if specification.byte_order == "little":
        words = [word[::-1] for word in words]
    if specification.word_order == "little" and len(words) > 1:
        words.reverse()
    return [int.from_bytes(word, byteorder="big") for word in words]


def register_word_count(data_type: str) -> int:
    """Gib die dokumentierte Holding-Registeranzahl eines Datentyps zurück."""
    try:
        return _REGISTER_COUNTS[data_type]
    except KeyError as error:
        raise ModbusTelemetryError(f"Unsupported Modbus data type: {data_type!r}.") from error


def _drive_fault_event(event_id: str, code: int, text: str) -> dict[str, object]:
    return {
        "v": 1,
        "type": "event",
        "event_id": event_id,
        "name": "spindle_drive_fault",
        "severity": "error",
        "message": f"Umrichterfehler {code}: {text}",
        "requires_ack": False,
        "data": {"code": code, "text": text},
        "timestamp": _timestamp(),
    }


def _modbus_stale_event(event_id: str, failures: int, error: Exception) -> dict[str, object]:
    return {
        "v": 1,
        "type": "event",
        "event_id": event_id,
        "name": "warning",
        "severity": "warning",
        "message": f"Modbus-Spindeltelemetrie ist nach {failures} Fehlversuchen veraltet: {error}",
        "requires_ack": False,
        "timestamp": _timestamp(),
    }


def _timestamp() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _required_integer(value: int | None, name: str) -> int:
    if value is None:
        raise ModbusTelemetryError(f"Modbus profile is missing {name}.")
    return value


def _required_string(value: str | None, name: str) -> str:
    if value is None:
        raise ModbusTelemetryError(f"Modbus profile is missing {name}.")
    return value


_STRUCT_FORMATS = {"int16": "h", "uint16": "H", "int32": "i", "uint32": "I", "float32": "f"}
_REGISTER_COUNTS = {"int16": 1, "uint16": 1, "int32": 2, "uint32": 2, "float32": 2}
