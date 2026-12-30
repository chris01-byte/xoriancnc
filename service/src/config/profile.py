"""Laden der Maschinenprofile (ADR-0003, ADR-0029).

Was ein Profil bedeutet, steht hier. Ob es zusammenpasst, prüft ``config.profile_check``.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Final, Literal

from api.schemas import ApiSchemaValidator
from config.cards import CARDS, Card
from config.issues import ProfileIssue, schema_issues

PROFILE_VERSION: Final = 2
DEFAULT_BACKOFF_MM: Final = 1.0
_LIMITS_SINCE_VERSION_2: Final = {
    "max_accel_mm_s2": (20.0, 50_000.0),
    "max_velocity_mm_min": (0.0, 200_000.0),
}

Contact = Literal["normally_closed", "normally_open"]


class ProfileValidationError(ValueError):
    """Mit diesem Profil startet keine Steuerung. ``issues`` nennt jeden Grund einzeln."""

    def __init__(self, path: Path, issues: Sequence[ProfileIssue]) -> None:
        self.issues = tuple(issues)
        lines = "\n".join(f"- {issue}" for issue in self.issues)
        super().__init__(f"Das Profil {path} gilt nicht:\n{lines}")


@dataclass(frozen=True)
class ProfileWarning:
    """Erlaubt, aber mit Folgen, die der Bediener kennen muss."""

    code: str
    path: str
    message: str
    values: str = ""
    """Worauf sie sich bezieht. Ändert es sich, ist es eine andere Warnung."""

    @property
    def id(self) -> str:
        """Nenne die Kennung, mit der er sie bestätigt."""
        return ":".join(part for part in (self.code, self.path, self.values) if part)


@dataclass(frozen=True)
class InputSignal:
    """Ein Eingang der Karte und was für ein Kontakt daran hängt."""

    input: int
    contact: Contact

    @property
    def is_normally_closed(self) -> bool:
        """Melde, ob im Ruhezustand Strom fließt. Dann fällt ein abgerissener Draht auf."""
        return self.contact == "normally_closed"


Terminal = int | str
"""Ein Ausgang: seine Nummer oder der Name, den er auf der Karte trägt."""


@dataclass(frozen=True)
class DriveEnable:
    """Ausgang, der einen Antrieb freigibt."""

    output: Terminal
    inverted: bool


@dataclass(frozen=True)
class PulseTimes:
    """Was der Antrieb laut Datenblatt mindestens braucht, in Nanosekunden."""

    pulse_ns: int
    pause_ns: int
    dir_setup_ns: int
    dir_hold_ns: int

    @property
    def highest_frequency_hz(self) -> float:
        """Nenne, wie viele Schritte je Sekunde damit höchstens gehen."""
        return 1e9 / (self.pulse_ns + self.pause_ns)


@dataclass(frozen=True)
class StepDirDrive:
    """Antrieb mit Takt und Richtung an einem Schrittkanal der Karte."""

    channel: int
    steps_per_mm: float
    reverse: bool
    times: PulseTimes
    enable: DriveEnable | None = None
    fault: InputSignal | None = None


@dataclass(frozen=True)
class SwitchHoming:
    """Die Achse sucht ihren Referenzschalter."""

    sequence: int
    direction: Literal["plus", "minus"]
    velocity_mm_min: float
    backoff_mm: float


@dataclass(frozen=True)
class ManualHoming:
    """Jemand stellt die Achse an ihre Marke."""

    at_mm: float


@dataclass(frozen=True)
class AxisProfile:
    """Verfahrweg, Dynamik, Referenz und, an einer Karte, Antrieb und Schalter einer Achse."""

    travel_min_mm: float
    travel_max_mm: float
    max_velocity_mm_min: float
    max_accel_mm_s2: float
    homing: SwitchHoming | ManualHoming
    drive: StepDirDrive | None = None
    switches: Mapping[str, InputSignal] = field(default_factory=dict)
    """``min``, ``max`` und ``home``, soweit angeschlossen."""

    @property
    def stopping_seconds(self) -> float:
        """Nenne, wie lange sie aus voller Fahrt höchstens braucht, bis sie steht.

        SAFETY: LinuxCNC brakes rapids and single lines with only half of the acceleration.
        """
        return 2.0 * (self.max_velocity_mm_min / 60.0) / self.max_accel_mm_s2


@dataclass(frozen=True)
class ModbusRegister:
    """Profildefinierte Dekodierung eines Modbus-Holding-Registers."""

    address: int
    data_type: str
    scale: float
    unit: str
    byte_order: str
    word_order: str


@dataclass(frozen=True)
class ModbusProfile:
    """Reine Leseverbindung und Registerkarte der Spindeltelemetrie."""

    transport: str
    device: str | None
    baudrate: int | None
    parity: str | None
    slave_id: int | None
    timeout_ms: int
    poll_interval_ms: int
    failure_threshold: int
    registers: dict[str, ModbusRegister]
    fault_texts: dict[int, str]


@dataclass(frozen=True)
class SpindleStepDir:
    """Drehzahl als Takt an einem Schrittkanal."""

    channel: int
    steps_per_rev: float
    times: PulseTimes


@dataclass(frozen=True)
class SpindleProfile:
    """Drehzahlbereich und, an einer Karte, die Ansteuerung der Spindel."""

    rpm_min: float
    rpm_max: float
    output: Literal["analog", "step_dir", "on_off"] | None = None
    enable: Terminal | None = None
    reverse: Terminal | None = None
    spinup_s: float | None = None
    at_speed: InputSignal | None = None
    fault: InputSignal | None = None
    step_dir: SpindleStepDir | None = None
    modbus: ModbusProfile | None = None

    @property
    def can_reverse(self) -> bool:
        """Melde, ob sie links herum laufen kann, im Simulator immer.

        Mit Takt und Richtung gibt der Schrittkanal die Drehrichtung vor.
        """
        return self.output is None or self.reverse is not None or self.step_dir is not None

    @property
    def has_speeds(self) -> bool:
        """Melde, ob ``S`` ihre Drehzahl bestimmt. Hinter einem Relais stellt sie jemand ein."""
        return self.output != "on_off"

    @property
    def counts_turns(self) -> bool:
        """Melde, ob LinuxCNC ihre Umdrehungen zählt. Einen Drehgeber kennt das Profil nicht."""
        return self.output is None


@dataclass(frozen=True)
class CoolantProfile:
    """Ausgänge für M8 und M7."""

    flood: Terminal | None = None
    mist: Terminal | None = None


@dataclass(frozen=True)
class ProbeToolsetterProfile:
    """Fester Messtaster mit bekannten Maschinenkoordinaten und Referenzhöhe."""

    position_machine_mm: tuple[float, float, float]
    reference_height_mm: float


@dataclass(frozen=True)
class ProbeProfile:
    """Vollständig profilierte Bewegungs- und Signalparameter eines Tasters."""

    tip_diameter_mm: float
    input: InputSignal
    fast_feed_mm_min: float
    fine_feed_mm_min: float
    max_search_distance_mm: float
    retract_distance_mm: float
    toolsetter: ProbeToolsetterProfile | None = None
    simulation_trigger_position_mm: tuple[float, float, float] | None = None


@dataclass(frozen=True)
class MachineIdentity:
    """Daran ist eine Maschine zu erkennen, gleich welches Profil sie beschreibt (ADR-0030)."""

    name: str
    is_simulated: bool


@dataclass(frozen=True)
class MachineProfile:
    """Ein geprüftes Maschinenprofil."""

    source_path: Path
    runtime_name: str
    machine_name: str
    controller_type: Literal["sim", "mesa"]
    controller_board: str | None
    controller_ip: str | None
    axes: Mapping[str, AxisProfile]
    spindle: SpindleProfile
    coolant: CoolantProfile = field(default_factory=CoolantProfile)
    probe: ProbeProfile | None = None
    estop_feedback: InputSignal | None = None
    warnings: tuple[ProfileWarning, ...] = ()
    obstacle: str | None = None
    """Warum die Steuerung mit diesem Profil nicht startet. Dann stehen hier nur Platzhalter."""
    stands_for: MachineIdentity | None = None
    """Für diese Maschine stehen die Platzhalter, soweit bekannt."""

    @property
    def identity(self) -> MachineIdentity:
        """Nenne die Maschine, zu der Nullpunkte und Werkzeuge gehören."""
        return self.stands_for or MachineIdentity(self.machine_name, not self.has_card)

    @property
    def has_card(self) -> bool:
        """Melde, ob das Profil eine echte Karte beschreibt und nicht den Simulator."""
        return self.controller_type == "mesa"

    @property
    def manual_sequence(self) -> int:
        """Nenne die Nummer der Achsen mit Referenz von Hand. Sie kommen nach allen anderen."""
        homing = (axis.homing for axis in self.axes.values())
        return max((h.sequence for h in homing if isinstance(h, SwitchHoming)), default=-1) + 1

    @property
    def card(self) -> Card:
        """Beschreibe die Karte. Im Simulator gibt es keine."""
        assert self.controller_board is not None
        return CARDS[self.controller_board]


def load_profile(path: Path, schema_validator: ApiSchemaValidator | None = None) -> MachineProfile:
    """Lade ein TOML-Profil und prüfe es vollständig."""
    from config.profile_check import check_profile

    resolved_path = path.expanduser().resolve()
    document = _upgraded(resolved_path, _read(resolved_path))
    errors, schema = (schema_validator or ApiSchemaValidator()).profile_errors(document)
    if errors:
        raise ProfileValidationError(resolved_path, [*schema_issues(errors, schema)])
    profile = _to_machine_profile(document, resolved_path)
    issues, warnings = check_profile(profile)
    if issues:
        raise ProfileValidationError(resolved_path, issues)
    return replace(profile, warnings=tuple(warnings))


def _read(path: Path) -> dict[str, Any]:
    def refuse(message: str) -> ProfileValidationError:
        issue = ProfileIssue("Datei", "ein lesbares Profil", "etwas anderes", message)
        return ProfileValidationError(path, [issue])

    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise refuse("Es gibt sie nicht.") from error
    except (OSError, UnicodeDecodeError) as error:
        raise refuse(f"Sie lässt sich nicht lesen: {error}") from error
    open_lines = [str(n) for n, line in enumerate(text.splitlines(), start=1) if "TODO" in line]
    if open_lines:
        # SAFETY: A template must never run by accident, not even with plausible values in it.
        issue = ProfileIssue(
            f"Zeile {', '.join(open_lines)}",
            "ein geprüfter Wert der Maschine",
            "TODO",
            "Jedes TODO muss weg, auch das in einem Kommentar.",
        )
        raise ProfileValidationError(path, [issue])
    try:
        document: dict[str, Any] = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise refuse(f"Sie ist kein gültiges TOML: {error}") from error
    # Leer stand der Abschnitt in der alten Vorlage. Dann fehlt nichts.
    if document.pop("custom_hal", {}) not in ({}, {"lines": []}):
        # SAFETY: Its lines ran as commands, some of them with the rights of the system (B-37).
        # Leaving them out without a word would be dangerous, too.
        issue = ProfileIssue(
            "custom_hal",
            "kein solcher Abschnitt",
            "einer",
            "Eigene HAL-Zeilen gehören in die Datei /etc/xoriancnc/custom.hal, die nur root ändern "
            "kann (ADR-0028).",
        )
        raise ProfileValidationError(path, [issue])
    return document


def _upgraded(path: Path, document: dict[str, Any]) -> dict[str, Any]:
    """Setze ein Profil der ersten Fassung um, soweit das ohne Raten geht."""
    if "profile_version" in document:
        return document
    controller = document.get("controller")
    if isinstance(controller, dict) and controller.get("type") == "mesa":
        issue = ProfileIssue(
            "profile_version",
            f"{PROFILE_VERSION}",
            "nichts",
            "Dieses Profil stammt aus der ersten Fassung. Sie nannte Pins, die es an den Klemmen "
            "der Karte nicht gibt, und damit lief keine Maschine. Bitte mit der Vorlage "
            "profiles/vorlage-mesa.toml neu beginnen.",
        )
        raise ProfileValidationError(path, [issue])
    # Mehr hat sich für den Simulator nicht geändert. Was hier unbekannt ist, meldet das Schema.
    changed = {
        key: value
        for key, value in document.items()
        if key not in {"network", "program", "diagnostics", "safety"}
    }
    for section, names in (("machine", ("type", "units")), ("spindle", ("control", "analog"))):
        if isinstance(changed.get(section), dict):
            changed[section] = _without(changed[section], *names)
    axes = changed.get("axes")
    if isinstance(axes, dict):
        changed["axes"] = {name: _upgraded_axis(axis) for name, axis in axes.items()}
    probe = changed.get("probe")
    if isinstance(probe, dict) and isinstance(probe.get("input"), dict):
        contact = "normally_closed" if probe["input"].get("invert") else "normally_open"
        # Im Simulator hängt der Taster an keiner Klemme, und so hohe Nummern gibt es nicht mehr.
        changed["probe"] = {**probe, "input": {"input": 0, "contact": contact}}
    return {"profile_version": PROFILE_VERSION, **changed}


def _upgraded_axis(axis: object) -> object:
    if not isinstance(axis, dict):
        return axis
    changed = _without(axis, "drive", "limits")
    if isinstance(changed.get("homing"), dict):
        changed["homing"] = {"method": "switch", **changed["homing"]}
    for name, (least, most) in _LIMITS_SINCE_VERSION_2.items():
        value = changed.get(name)
        if isinstance(value, int | float) and value > 0:
            changed[name] = min(max(value, least), most)
    return changed


def _without(section: dict[str, Any], *names: str) -> dict[str, Any]:
    return {key: value for key, value in section.items() if key not in names}


def _to_machine_profile(document: dict[str, Any], source_path: Path) -> MachineProfile:
    controller = document["controller"]
    is_mesa = controller["type"] == "mesa"
    coolant = document.get("coolant", {})
    return MachineProfile(
        source_path=source_path,
        runtime_name=source_path.stem,
        machine_name=document["machine"]["name"],
        controller_type=controller["type"],
        controller_board=controller["board"] if is_mesa else None,
        controller_ip=controller["ip"] if is_mesa else None,
        axes={name: _to_axis(document["axes"][name]) for name in ("x", "y", "z")},
        spindle=_to_spindle(document["spindle"]),
        coolant=CoolantProfile(
            flood=_to_terminal(coolant.get("flood")), mist=_to_terminal(coolant.get("mist"))
        ),
        probe=_to_probe_profile(document["probe"]) if "probe" in document else None,
        estop_feedback=_to_input(document.get("safety", {}).get("estop_feedback")),
    )


def _to_axis(raw: Mapping[str, Any]) -> AxisProfile:
    return AxisProfile(
        travel_min_mm=float(raw["travel_min_mm"]),
        travel_max_mm=float(raw["travel_max_mm"]),
        max_velocity_mm_min=float(raw["max_velocity_mm_min"]),
        max_accel_mm_s2=float(raw["max_accel_mm_s2"]),
        homing=_to_homing(raw["homing"]),
        drive=_to_drive(raw["drive"]) if "drive" in raw else None,
        switches={
            name: signal
            for name, value in raw.get("switches", {}).items()
            if (signal := _to_input(value)) is not None
        },
    )


def _to_homing(raw: Mapping[str, Any]) -> SwitchHoming | ManualHoming:
    if raw["method"] == "manual":
        return ManualHoming(at_mm=float(raw["at_mm"]))
    return SwitchHoming(
        sequence=raw["sequence"],
        direction=raw["direction"],
        velocity_mm_min=float(raw["velocity_mm_min"]),
        backoff_mm=float(raw.get("backoff_mm", DEFAULT_BACKOFF_MM)),
    )


def _to_drive(raw: Mapping[str, Any]) -> StepDirDrive:
    enable = raw.get("enable")
    return StepDirDrive(
        channel=raw["channel"],
        steps_per_mm=float(raw["steps_per_mm"]),
        reverse=raw["reverse"],
        times=_to_times(raw),
        enable=DriveEnable(enable["output"], enable["inverted"]) if enable else None,
        fault=_to_input(raw.get("fault")),
    )


def _to_times(raw: Mapping[str, Any]) -> PulseTimes:
    return PulseTimes(
        pulse_ns=raw["pulse_ns"],
        pause_ns=raw["pause_ns"],
        dir_setup_ns=raw["dir_setup_ns"],
        dir_hold_ns=raw["dir_hold_ns"],
    )


def _to_spindle(raw: Mapping[str, Any]) -> SpindleProfile:
    clock = raw.get("step_dir")
    return SpindleProfile(
        rpm_min=float(raw["rpm_min"]),
        rpm_max=float(raw["rpm_max"]),
        output=raw.get("output"),
        enable=_to_terminal(raw.get("enable")),
        reverse=_to_terminal(raw.get("reverse")),
        spinup_s=float(raw["spinup_s"]) if "spinup_s" in raw else None,
        at_speed=_to_input(raw.get("at_speed")),
        fault=_to_input(raw.get("fault")),
        step_dir=SpindleStepDir(clock["channel"], float(clock["steps_per_rev"]), _to_times(clock))
        if clock
        else None,
        modbus=_to_modbus_profile(raw["modbus"]) if "modbus" in raw else None,
    )


def _to_terminal(raw: Mapping[str, Any] | None) -> Terminal | None:
    return raw["output"] if raw else None


def _to_input(raw: Mapping[str, Any] | None) -> InputSignal | None:
    return InputSignal(raw["input"], raw["contact"]) if raw else None


def _to_probe_profile(raw: Mapping[str, Any]) -> ProbeProfile:
    toolsetter, simulation = raw.get("toolsetter"), raw.get("simulation")
    signal = raw["input"]
    return ProbeProfile(
        tip_diameter_mm=float(raw["tip_diameter_mm"]),
        input=InputSignal(signal["input"], signal["contact"]),
        fast_feed_mm_min=float(raw["fast_feed_mm_min"]),
        fine_feed_mm_min=float(raw["fine_feed_mm_min"]),
        max_search_distance_mm=float(raw["max_search_distance_mm"]),
        retract_distance_mm=float(raw["retract_distance_mm"]),
        toolsetter=ProbeToolsetterProfile(
            position_machine_mm=_to_position(toolsetter["position_machine_mm"]),
            reference_height_mm=float(toolsetter["reference_height_mm"]),
        )
        if toolsetter
        else None,
        simulation_trigger_position_mm=_to_position(simulation["trigger_position_machine_mm"])
        if simulation
        else None,
    )


def _to_position(raw: Mapping[str, Any]) -> tuple[float, float, float]:
    return float(raw["x"]), float(raw["y"]), float(raw["z"])


def _to_modbus_profile(raw: Mapping[str, Any]) -> ModbusProfile:
    return ModbusProfile(
        transport=raw["transport"],
        device=raw.get("device"),
        baudrate=raw.get("baudrate"),
        parity=raw.get("parity"),
        slave_id=raw.get("slave_id"),
        timeout_ms=raw["timeout_ms"],
        poll_interval_ms=raw["poll_interval_ms"],
        failure_threshold=raw["failure_threshold"],
        registers={
            name: ModbusRegister(
                address=register["address"],
                data_type=register["data_type"],
                scale=float(register["scale"]),
                unit=register["unit"],
                byte_order=register["byte_order"],
                word_order=register["word_order"],
            )
            for name, register in raw["registers"].items()
        },
        fault_texts={int(number): text for number, text in raw["fault_texts"].items()},
    )
