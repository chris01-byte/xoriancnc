"""Was ist an dieser Maschine nachzuweisen, und wovon hängt es ab? (ADR-0042)

Reine Rechnung auf dem Profil. Was darin nicht vorkommt, fehlt auch hier.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Final, Literal

from config.inputs import InputUse, input_uses, uses_by_input
from config.profile import MachineProfile, StepDirDrive, SwitchHoming
from config.profile_check import STEP_RATE_RESERVE
from core.state_machine import AXES, AxisName
from core.texts import decimal_text

Page = Literal[
    "card",
    "estop",
    "switches",
    "drives",
    "direction",
    "scale",
    "homing",
    "spindle",
    "probes",
]
PAGES: Final[tuple[Page, ...]] = (
    "card",
    "estop",
    "switches",
    "drives",
    "direction",
    "scale",
    "homing",
    "spindle",
    "probes",
)
PAGE_NAMES: Final[Mapping[Page, str]] = {
    "card": "Karte",
    "estop": "Not-Aus",
    "switches": "Schalter",
    "drives": "Antriebe",
    "direction": "Drehrichtung",
    "scale": "Maßstab",
    "homing": "Referenzfahrt",
    "spindle": "Spindel",
    "probes": "Taster",
}
_PAGE_OF: Final[Mapping[str, Page]] = {
    "limit": "switches",
    "home": "switches",
    "drive_fault": "switches",
    "spindle_fault": "switches",
    "probe": "probes",
    "toolsetter": "probes",
}
"""„Drehzahl erreicht“ zeigt sich erst, wenn die Spindel läuft."""


@dataclass(frozen=True)
class Item:
    """Ein Punkt der Inbetriebnahme."""

    id: str
    page: Page
    label: str
    """So heißt er in einem Satz, etwa „Endschalter X minus“."""
    basis: Mapping[str, object] = field(default_factory=dict)
    """Diese Werte aus dem Profil zeigt der Nachweis. Stehen dort andere, gilt er nicht mehr."""
    can_skip: bool = False
    terminals: tuple[int, ...] = ()
    about: str | None = None
    """Was dazu im Profil steht."""
    axis: AxisName | None = None
    use: InputUse | None = None
    """Der Eingang, um den es geht."""


def items_of(profile: MachineProfile) -> tuple[Item, ...]:
    """Nenne alles, was an dieser Maschine nachzuweisen ist, Seite für Seite."""
    found = [*_of_the_card(profile), *_of_the_axes(profile), *_of_the_spindle(profile)]
    return tuple(sorted(found, key=lambda item: PAGES.index(item.page)))


def _of_the_card(profile: MachineProfile) -> Iterator[Item]:
    """Im Simulator gibt es keine Karte, also auch keine Klemme."""
    if not profile.has_card or profile.obstacle is not None:
        return
    board, label = profile.controller_board, profile.card.label
    where = f"{label} unter {profile.controller_ip}"
    yield Item("card", "card", f"Karte {label}", {"board": board}, about=where)
    yield Item("cable", "card", "Netzwerkkabel der Karte", {"board": board}, can_skip=True)
    uses = uses_by_input(profile)
    for use in input_uses(profile):
        number = use.signal.input
        if use.kind == "at_speed":
            continue
        others = [other.label for other in uses[number] if other != use]
        about = f"Eingang {number}, {_contact(use)}"
        if others:
            # SAFETY: He must know that the service cannot tell them apart.
            about += f". Daran hängt auch: {', '.join(others)}"
        yield Item(
            _id_of(use),
            "estop" if use.kind == "estop" else _PAGE_OF[use.kind],
            use.label,
            {"board": board, "input": number, "contact": use.signal.contact},
            # SAFETY: Whoever cannot make a drive report a fault has at least pulled its wire.
            can_skip=use.kind in {"drive_fault", "spindle_fault"},
            terminals=(number,),
            about=about,
            use=use,
        )
    for number, here in uses.items():
        watched = [use for use in here if use.kind in _PAGE_OF]
        if not watched or not here[0].signal.is_normally_closed:
            continue  # An einem Schließer bleibt ein abgerissener Draht unbemerkt.
        yield Item(
            f"wire.{number}",
            _PAGE_OF[watched[0].kind],
            f"Draht an Eingang {number}",
            {"board": board, "input": number, "uses": [use.name for use in here]},
            can_skip=True,
            terminals=(number,),
            about=", ".join(use.label for use in here),
            use=watched[0],
        )


def _id_of(use: InputUse) -> str:
    match use.kind:
        case "limit" | "home":
            return f"switch.{use.axis}.{use.side}"
        case "drive_fault":
            return f"fault.{use.axis}"
        case "spindle_fault":
            return "fault.spindle"
        case "probe" | "toolsetter":
            return f"switch.{use.kind}"
    return use.kind


def _contact(use: InputUse) -> str:
    return "Öffner" if use.signal.is_normally_closed else "Schließer"


def _of_the_axes(profile: MachineProfile) -> Iterator[Item]:
    board = profile.controller_board
    for axis in AXES:
        name, values = axis.upper(), profile.axes[axis]
        drive, homing = values.drive, values.homing
        motor = {"board": board} if drive is None else {"board": board, "channel": drive.channel}
        turns = motor if drive is None else {**motor, "reverse": drive.reverse}
        steps = motor if drive is None else {**motor, "steps_per_mm": drive.steps_per_mm}
        if drive is not None:
            yield _calculation(axis, drive, values.max_velocity_mm_min)
        yield Item(f"direction.{axis}", "direction", f"Drehrichtung {name}", turns, axis=axis)
        about = None
        if drive is not None:
            about = f"{decimal_text(drive.steps_per_mm)} Schritte je mm"
        yield Item(f"scale.{axis}", "scale", f"Maßstab {name}", steps, about=about, axis=axis)
        limits = {
            side: [signal.input, signal.contact]
            for side, signal in values.switches.items()
            if side != "home"
        }
        if limits:
            yield Item(
                f"stop.{axis}",
                "homing",
                f"Halt am Endschalter {name}",
                {**turns, "limits": limits},
                can_skip=True,
                terminals=tuple(sorted({signal.input for signal in values.switches.values()})),
                axis=axis,
            )
        if isinstance(homing, SwitchHoming):
            home = values.switches.get("home")
            basis = {
                **turns,
                **steps,
                "direction": homing.direction,
                "home": None if home is None else [home.input, home.contact],
            }
            way = "plus" if homing.direction == "plus" else "minus"
            about = f"sucht nach {way} mit {decimal_text(homing.velocity_mm_min)} mm/min"
        else:
            basis = {**turns, **steps, "at_mm": homing.at_mm}
            about = f"von Hand an der Marke bei {decimal_text(homing.at_mm)} mm"
        label = f"Referenz {name}"
        yield Item(f"reference.{axis}", "homing", label, basis, about=about, axis=axis)
    if profile.axes["z"].drive is not None:
        yield Item("rest.z", "drives", "Z ohne Strom", {"board": board}, can_skip=True, axis="z")


def _calculation(axis: AxisName, drive: StepDirDrive, fastest_mm_min: float) -> Item:
    """Rechne vor, wie schnell der Takt sein muss und wie schnell er sein darf."""
    times = drive.times
    wanted = fastest_mm_min / 60.0 * drive.steps_per_mm
    possible = times.highest_frequency_hz / STEP_RATE_RESERVE
    about = (
        f"{decimal_text(fastest_mm_min)} mm/min bei {decimal_text(drive.steps_per_mm)} Schritten "
        f"je mm sind {_kilohertz(wanted)}. Mit {_microseconds(times.pulse_ns)} Puls und "
        f"{_microseconds(times.pause_ns)} Pause gehen {_kilohertz(possible)}, ein Viertel Reserve "
        f"schon abgezogen. Die Richtung steht {_microseconds(times.dir_setup_ns)} vor und "
        f"{_microseconds(times.dir_hold_ns)} nach jedem Schritt fest."
    )
    basis = {
        "steps_per_mm": drive.steps_per_mm,
        "fastest_mm_min": fastest_mm_min,
        "times_ns": [times.pulse_ns, times.pause_ns, times.dir_setup_ns, times.dir_hold_ns],
    }
    label = f"Antrieb {axis.upper()}"
    return Item(f"drive.{axis}", "drives", label, basis, about=about, axis=axis)


def _of_the_spindle(profile: MachineProfile) -> Iterator[Item]:
    spindle = profile.spindle
    clock = spindle.step_dir
    report = spindle.at_speed
    basis = {
        "board": profile.controller_board,
        "output": spindle.output,
        "enable": spindle.enable,
        "rpm_max": spindle.rpm_max,
        "clock": None if clock is None else [clock.channel, clock.steps_per_rev],
        "at_speed": None if report is None else [report.input, report.contact],
    }
    about = None
    if report is not None:
        about = f"„Drehzahl erreicht“ an Eingang {report.input}"
    terminals = () if report is None else (report.input,)
    yield Item(
        "spindle.cw",
        "spindle",
        "Spindel rechts herum",
        basis,
        can_skip=True,
        terminals=terminals,
        about=about,
    )
    if spindle.can_reverse:
        yield Item(
            "spindle.ccw",
            "spindle",
            "Spindel links herum",
            {**basis, "reverse": spindle.reverse},
            can_skip=True,
            terminals=terminals,
            about=about,
        )


def _kilohertz(frequency_hz: float) -> str:
    return f"{decimal_text(round(frequency_hz / 1000.0, 1))} kHz"


def _microseconds(nanoseconds: int) -> str:
    return f"{decimal_text(nanoseconds / 1000.0)} µs"
