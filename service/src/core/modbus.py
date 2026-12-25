"""Lesende, austauschbare Modbus-RTU-Telemetrie für Spindelumrichter.

Dieser Modulpfad kennt keine Bewegungs- oder Sicherheitsentscheidung. Er
liefert ausschließlich Messwerte, deren Frische und Meldungen dazu an den Service.
"""

from __future__ import annotations

import logging
import math
import struct
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from config.profile import ModbusProfile, ModbusRegister
from core.events import new_event
from core.operation_log import FaultLog

_LOGGER = logging.getLogger("xoriand.telemetry")

# Kein Umrichter kann mehr messen. Weit gefasst, weil das Profil keinen Messbereich nennt: So
# fallen falsche Datentypen und vertauschte Bytes auf, keine kleinen Messfehler (ADR-0034).
_PLAUSIBLE: Mapping[str, tuple[float, float]] = {
    "rpm_actual": (-200_000.0, 200_000.0),
    "current_a": (-1_000.0, 1_000.0),
    "temp_c": (-60.0, 250.0),
    "drive_fault": (0.0, 4_294_967_295.0),
}
_QUANTITY_NAMES: Mapping[str, str] = {
    "rpm_actual": "die Drehzahl",
    "current_a": "den Strom",
    "temp_c": "die Temperatur",
    "drive_fault": "den Fehlercode",
}
# Was kürzer weg war, ist nicht neu. Sonst füllte ein Wackelkontakt die Meldungsliste.
_GAP_SECONDS = 10.0
# So viele verschiedene Umrichterfehler meldet der Service auf einmal, danach einen je Minute. Ein
# Register, das gar kein Fehlercode ist, nennt vielleicht bei jeder Abfrage einen anderen.
_FAULTS_AT_ONCE = 5.0
_SECONDS_PER_FAULT = 60.0
_REMEMBERED_FAULTS = 100
# Kommt derselbe Fehler immer wieder, meldet ihn der Service in wachsenden Abständen.
_SHORTEST_PAUSE_SECONDS = 60.0
_LONGEST_PAUSE_SECONDS = 3600.0
# So lange braucht die Spindel des Simulators bis zur Höchstdrehzahl und wieder zurück.
_SIMULATED_RAMP_SECONDS = 4.0


class ModbusTelemetryError(RuntimeError):
    """Ein lesender Modbus-Zugriff oder seine Antwort ist ungültig."""


class ModbusRegisterSource(Protocol):
    """Kleine, synchron lesende Grenze für reale und simulierte Quellen."""

    def read_holding_registers(self, address: int, count: int, slave_id: int) -> list[int]:
        """Lese genau ``count`` Holding-Register ab ``address``."""


@dataclass
class _ReportedFault:
    """Ein Umrichterfehler, der schon in der Meldungsliste steht."""

    seen_at: float
    reported_at: float
    pause: float = 0.0
    """So lange nach einer Meldung steht derselbe Fehler nicht noch einmal in der Liste."""

    def comes_back(self, now: float) -> bool:
        """Sieh ihn wieder. ``True`` heißt: Er war weg, und eine neue Meldung ist fällig."""
        away, self.seen_at = now - self.seen_at, now
        if away > _LONGEST_PAUSE_SECONDS:
            self.pause = 0.0
        if away <= _GAP_SECONDS or now - self.reported_at < self.pause:
            return False
        self.reported_at = now
        self.pause = min(max(2 * self.pause, _SHORTEST_PAUSE_SECONDS), _LONGEST_PAUSE_SECONDS)
        return True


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
    measured_at: float | None = None
    """Wann die Abfrage begann, aus der diese Werte kommen, nach ``time.monotonic``."""

    def as_status_fields(self) -> dict[str, object]:
        """Rendere ausschließlich die Telemetrie-Felder des Statusvertrags."""
        return {
            "rpm_actual": self.rpm_actual,
            "current_a": self.current_a,
            "temp_c": self.temp_c,
            "drive_fault": {"code": self.fault_code, "text": self.fault_text},
            "stale": self.stale,
        }


NOT_MEASURED = SpindleTelemetry(
    rpm_actual=None,
    current_a=None,
    temp_c=None,
    fault_code=None,
    fault_text=None,
    stale=True,
    link="not_configured",
)
"""Kein Umrichter, der etwas misst."""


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

    def set_registers(self, address: int, values: Sequence[int]) -> None:
        """Lege Registerinhalte ab, auch solche, die keine Zahl ergeben."""
        with self._lock:
            for offset, value in enumerate(values):
                self._registers[address + offset] = value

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

    def __init__(
        self,
        profile: ModbusProfile,
        source: ModbusRegisterSource,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._profile = profile
        self._source = source
        self._clock = clock
        self._lock = threading.Lock()
        self._stop_requested = threading.Event()
        self._thread: threading.Thread | None = None
        self._consecutive_failures = 0
        self._last_seen: dict[str, float] = {}
        """Wann eine Störung zuletzt anhielt, je Art."""
        self._reported_faults: dict[int, _ReportedFault] = {}
        """Welche Umrichterfehler schon gemeldet sind, je Code."""
        self._fault_budget, self._fault_budget_at = _FAULTS_AT_ONCE, clock()
        self._polled_at: float | None = None
        """Wann die letzte Abfrage zu Ende ging, gleich wie."""
        cycle_ms = profile.poll_interval_ms + len(profile.registers) * profile.timeout_ms
        self._longest_cycle_seconds = cycle_ms / 1000.0
        self._patience_seconds = profile.failure_threshold * self._longest_cycle_seconds + 1.0
        self._events: deque[dict[str, object]] = deque()
        self._faults = FaultLog(_LOGGER)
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
            self._polled_at = self._clock()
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
        began_at = self._clock()
        try:
            measured = {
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
        self._record_success(measured, began_at)

    def snapshot(self) -> SpindleTelemetry:
        """Liefere die letzten Werte und sage, ob sie veraltet sind."""
        with self._lock:
            if self._polled_at is None:
                return self._telemetry
            silent_seconds = self._clock() - self._polled_at
            if silent_seconds <= self._longest_cycle_seconds:
                return self._telemetry
            if silent_seconds <= self._patience_seconds:
                # Die Abfrage ist überfällig. Dass die Spindel steht, kann schon vorbei sein.
                return replace(self._telemetry, link="error")
            # SAFETY: A call that never returns reports no failure either. Without this the old
            # values would count as fresh for ever.
            if self._is_new("hang"):
                text = f"Die Abfrage des Umrichters hängt seit {silent_seconds:.0f} s."
                self._events.append(
                    new_event("message", "warning", f"{text} Seine Werte sind veraltet.")
                )
            return replace(self._telemetry, stale=True, link="error")

    def drain_events(self) -> list[dict[str, object]]:
        """Liefere Warn- und Umrichterfehler genau einmal für den Event-Stream."""
        with self._lock:
            events = list(self._events)
            self._events.clear()
        return events

    def _run(self) -> None:
        interval_seconds = self._profile.poll_interval_ms / 1000.0
        while True:
            try:
                self.poll_once()
            except Exception as error:
                # Endete der Thread hier, stünden die letzten Werte für immer als frisch da (B-34).
                self._faults.report("Die Umrichterwerte ließen sich nicht übernehmen", error)
                self._record_failure(error)
            if self._stop_requested.wait(interval_seconds):
                return

    def _record_failure(self, error: Exception) -> None:
        with self._lock:
            self._polled_at = self._clock()
            self._consecutive_failures += 1
            stale = self._consecutive_failures >= self._profile.failure_threshold
            if stale and self._is_new("outage"):
                self._events.append(
                    new_event(
                        "message",
                        "warning",
                        f"Die Werte des Umrichters sind nach {self._consecutive_failures} "
                        f"Fehlversuchen veraltet: {error}",
                    )
                )
            self._telemetry = replace(self._telemetry, stale=stale, link="error")

    def _record_success(self, measured: Mapping[str, float], began_at: float) -> None:
        with self._lock:
            self._polled_at = self._clock()
            values = {name: self._plausible(name, value) for name, value in measured.items()}
            fault = values["drive_fault"]
            fault_code = None if fault is None else round(fault)
            fault_text = None
            if fault_code is not None:
                fault_text = self._profile.fault_texts.get(
                    fault_code, f"Unbekannter Umrichterfehler ({fault_code})"
                )
                self._notice_fault(fault_code, fault_text)
            self._consecutive_failures = 0
            self._telemetry = SpindleTelemetry(
                rpm_actual=values["rpm_actual"],
                current_a=values["current_a"],
                temp_c=values["temp_c"],
                fault_code=fault_code,
                fault_text=fault_text,
                stale=False,
                link="sim" if self._profile.transport == "sim" else "connected",
                measured_at=began_at,
            )

    def _plausible(self, name: str, value: float) -> float | None:
        """Gib einen Messwert weiter oder melde ihn als unmöglich."""
        low, high = _PLAUSIBLE[name]
        # Keine Zahl ist weder größer noch kleiner, und nur ganze Zahlen sind ein Fehlercode.
        is_code = name == "drive_fault"
        if low <= value <= high and (not is_code or math.isclose(value, round(value))):
            return value
        if self._is_new(name):
            text = f"{value:g}".replace(".", ",") if math.isfinite(value) else "keine Zahl"
            self._events.append(
                new_event(
                    "message",
                    "warning",
                    f"Der Umrichter meldet für {_QUANTITY_NAMES[name]} einen unmöglichen Wert "
                    f"({text}). Bitte Datentyp, Skalierung und Bytefolge im Profil prüfen.",
                )
            )
        return None

    def _notice_fault(self, code: int, text: str) -> None:
        """Melde einen Umrichterfehler, wenn er neu ist. Den jetzigen nennt immer der Status."""
        if code == 0:
            return
        now = self._clock()
        reported = self._reported_faults.get(code)
        if reported is not None:
            if not reported.comes_back(now):
                return
        elif self._may_report_another(now):
            self._reported_faults[code] = _ReportedFault(now, now)
            if len(self._reported_faults) > _REMEMBERED_FAULTS:
                oldest = min(self._reported_faults, key=lambda c: self._reported_faults[c].seen_at)
                del self._reported_faults[oldest]
        else:
            if self._is_new("fault_flood"):
                self._events.append(
                    new_event(
                        "message",
                        "warning",
                        "Der Umrichter meldet ständig andere Fehler. Bitte im Profil "
                        "prüfen, ob das Register wirklich den Fehlercode enthält.",
                    )
                )
            return
        self._events.append(
            new_event(
                "spindle_drive_fault",
                "error",
                f"Umrichterfehler {code}: {text}",
                {"code": code, "text": text},
            )
        )

    def _may_report_another(self, now: float) -> bool:
        """Sage, ob noch ein anderer Fehlercode in die Meldungsliste darf, und zähle ihn mit."""
        earned = (now - self._fault_budget_at) / _SECONDS_PER_FAULT
        self._fault_budget = min(_FAULTS_AT_ONCE, self._fault_budget + earned)
        self._fault_budget_at = now
        if self._fault_budget < 1.0:
            return False
        self._fault_budget -= 1.0
        return True

    def _is_new(self, trouble: str) -> bool:
        """Sage, ob eine Störung neu ist oder nur anhält, auch mit kurzen Lücken."""
        now = self._clock()
        since = now - self._last_seen.get(trouble, float("-inf"))
        self._last_seen[trouble] = now
        return since > _GAP_SECONDS


class SimulatedDrive(SimulatedModbusSource):
    """Umrichter des Simulators: Die gemessene Drehzahl folgt der verlangten mit einer Rampe.

    Wie eine echte Spindel läuft sie nach dem Ausschalten noch aus.
    """

    def __init__(
        self,
        profile: ModbusProfile,
        rpm_max: float,
        wanted_rpm: Callable[[], float],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__()
        self._registers_of = profile.registers
        self._rpm_max = rpm_max
        self._wanted_rpm = wanted_rpm
        self._clock = clock
        self._rpm, self._followed_at = 0.0, clock()
        self.set_measurement(profile.registers["temp_c"], 36.5)
        self.set_measurement(profile.registers["drive_fault"], 0.0)

    def read_holding_registers(self, address: int, count: int, slave_id: int) -> list[int]:
        """Lies die Registerbank mit der Drehzahl dieses Augenblicks."""
        now = self._clock()
        step = self._rpm_max * (now - self._followed_at) / _SIMULATED_RAMP_SECONDS
        self._followed_at = now
        wanted = min(self._wanted_rpm(), self._rpm_max)
        self._rpm += min(max(wanted - self._rpm, -step), step)
        self.set_measurement(self._registers_of["rpm_actual"], self._rpm)
        self.set_measurement(self._registers_of["current_a"], 2.4 if self._rpm else 0.0)
        return super().read_holding_registers(address, count, slave_id)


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
