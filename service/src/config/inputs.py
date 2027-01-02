"""Was hängt laut Profil an welchem Eingang der Karte? (ADR-0029)"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from config.profile import InputSignal, MachineProfile

InputKind = Literal[
    "estop",
    "limit",
    "home",
    "drive_fault",
    "spindle_fault",
    "at_speed",
    "probe",
    "toolsetter",
]
_SWITCH_LABELS: Final[Mapping[str, str]] = {
    "min": "Endschalter {} minus",
    "max": "Endschalter {} plus",
    "home": "Referenzschalter {}",
}


@dataclass(frozen=True)
class InputUse:
    """Wofür ein Eingang da ist."""

    path: str
    kind: InputKind
    name: str
    """So heißt er im Maschinenprozess und im Status, etwa ``x-min``."""
    label: str
    signal: InputSignal
    axis: str = ""
    side: str = ""


def input_uses(profile: MachineProfile) -> tuple[InputUse, ...]:
    """Nenne alles, was laut Profil einen Eingang hat, in einer festen Reihenfolge."""
    found: list[InputUse] = []

    def add(
        path: str,
        kind: InputKind,
        name: str,
        label: str,
        signal: InputSignal | None,
        *place: str,
    ) -> None:
        if signal is not None:
            found.append(InputUse(path, kind, name, label, signal, *place))

    add("safety.estop_feedback", "estop", "estop", "Not-Aus", profile.estop_feedback)
    for axis_name, axis in profile.axes.items():
        upper = axis_name.upper()
        for side, signal in axis.switches.items():
            add(
                f"axes.{axis_name}.switches.{side}",
                "home" if side == "home" else "limit",
                f"{axis_name}-{side}",
                _SWITCH_LABELS[side].format(upper),
                signal,
                axis_name,
                side,
            )
        if axis.drive is not None:
            path, label = f"axes.{axis_name}.drive.fault", f"Störungsmeldung {upper}"
            add(path, "drive_fault", f"{axis_name}-fault", label, axis.drive.fault, axis_name)
    spindle = profile.spindle
    add("spindle.at_speed", "at_speed", "at-speed", "„Drehzahl erreicht“", spindle.at_speed)
    fault_label = "Störungsmeldung der Spindel"
    add("spindle.fault", "spindle_fault", "spindle-fault", fault_label, spindle.fault)
    if profile.probe is not None:
        add("probe.input", "probe", "probe", "Taster", profile.probe.input)
    if profile.toolsetter is not None:
        signal = profile.toolsetter.input
        add("toolsetter.input", "toolsetter", "toolsetter", "Messtaster", signal)
    return tuple(found)


def uses_by_input(profile: MachineProfile) -> dict[int, list[InputUse]]:
    """Ordne jedem belegten Eingang zu, was an ihm hängt."""
    by_input: dict[int, list[InputUse]] = defaultdict(list)
    for use in input_uses(profile):
        by_input[use.signal.input].append(use)
    return dict(sorted(by_input.items()))


def listed(uses: Sequence[InputUse]) -> str:
    """Zähle sie in einem Satz auf."""
    *others, last = [use.label for use in uses]
    return f"{', '.join(others)} und {last}" if others else last
