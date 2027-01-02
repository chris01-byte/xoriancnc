"""Was ist an dieser Maschine nachzuweisen, und wovon hängt es ab? (ADR-0042)

Reine Rechnung auf dem Profil. Was darin nicht vorkommt, fehlt auch hier.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Final, Literal

from config.inputs import InputUse, input_uses, uses_by_input
from config.profile import MachineProfile, StepDirDrive, SwitchHoming
from config.profile_check import STEP_RATE_RESERVE
from core.commissioning.proof import Fix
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
Side = Literal["min", "max"]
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
    side: Side | None = None
    """An diesem Ende des Wegs sitzt der Schalter, um den es geht."""
    use: InputUse | None = None
    """Der Eingang, um den es geht."""


def items_of(profile: MachineProfile) -> tuple[Item, ...]:
    """Nenne alles, was an dieser Maschine nachzuweisen ist, Seite für Seite."""
    found = [
        *_of_the_card(profile),
        *_of_the_axes(profile),
        *_of_the_ends(profile),
        *_of_the_spindle(profile),
    ]
    return tuple(sorted(found, key=lambda item: PAGES.index(item.page)))


def corrected(profile: MachineProfile, fixes: Iterable[Fix]) -> MachineProfile:
    """Nenne das Profil so, wie es mit diesen Berichtigungen lautet. Ob es gilt, prüft hier niemand.

    Im Profil steht die Rückmeldung des Not-Aus unter ``safety``, hier nicht.
    """
    for fix in fixes:
        profile = _changed(profile, fix.path.removeprefix("safety.").split("."), fix.value)
    return profile


def _changed(node: Any, path: list[str], value: object) -> Any:
    name, *rest = path
    if isinstance(node, Mapping):
        return {**node, name: _changed(node[name], rest, value) if rest else value}
    return replace(node, **{name: _changed(getattr(node, name), rest, value) if rest else value})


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
            side=_side_of(use, profile),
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


def _side_of(use: InputUse, profile: MachineProfile) -> Side | None:
    """Nenne das Ende, an dem dieser Schalter laut Profil sitzt.

    SAFETY: „X minus“ alone tells nobody which one to press. Taken for the other one, he is wired
    the wrong way round in the profile, and the way off a limit switch leads further onto it.
    """
    if use.kind == "limit":
        return "min" if use.side == "min" else "max"
    if use.kind != "home":
        return None
    homing = profile.axes[use.axis].homing
    if not isinstance(homing, SwitchHoming):
        return None
    return "min" if homing.direction == "minus" else "max"


def _contact(use: InputUse) -> str:
    return "Öffner" if use.signal.is_normally_closed else "Schließer"


def _of_the_axes(profile: MachineProfile) -> Iterator[Item]:
    for axis in AXES:
        name, values = axis.upper(), profile.axes[axis]
        drive = values.drive
        if drive is not None:
            yield _calculation(axis, drive, values.max_velocity_mm_min)
        turns, steps = _turns(profile, axis), _steps(profile, axis)
        yield Item(f"direction.{axis}", "direction", f"Drehrichtung {name}", turns, axis=axis)
        about = None
        if drive is not None:
            about = f"{decimal_text(drive.steps_per_mm)} Schritte je mm"
        yield Item(f"scale.{axis}", "scale", f"Maßstab {name}", steps, about=about, axis=axis)
    z = profile.axes["z"]
    if z.drive is not None:
        basis = {
            **_motor(profile, "z"),
            "enable": None if z.drive.enable is None else asdict(z.drive.enable),
        }
        if z.holds_without_power is not None:
            # SAFETY: Measured is not enough. As long as the profile says something else, nobody is
            # warned that she sinks.
            basis["holds"] = z.holds_without_power
        yield Item("rest.z", "drives", "Z ohne Strom", basis, can_skip=True, axis="z")


def _motor(profile: MachineProfile, axis: AxisName) -> dict[str, object]:
    """Nenne, woran der Motor hängt."""
    drive = profile.axes[axis].drive
    channel = {} if drive is None else {"channel": drive.channel}
    return {"board": profile.controller_board, **channel}


def _turns(profile: MachineProfile, axis: AxisName) -> dict[str, object]:
    """Nenne, wovon abhängt, wohin die Achse fährt."""
    drive = profile.axes[axis].drive
    return {**_motor(profile, axis), **({} if drive is None else {"reverse": drive.reverse})}


def _steps(profile: MachineProfile, axis: AxisName) -> dict[str, object]:
    """Nenne, wovon abhängt, wie weit sie fährt."""
    drive = profile.axes[axis].drive
    scale = {} if drive is None else {"steps_per_mm": drive.steps_per_mm}
    return {**_motor(profile, axis), **scale}


def _of_the_ends(profile: MachineProfile) -> Iterator[Item]:
    """Nenne zuerst jeden Schalter, auf den eine Achse fahren soll, dann jede Referenz.

    SAFETY: In the order in which the axes search their references, and that is Z first. X and Y
    would else go to their ends while the tool still hangs down (B-409).
    """

    def turn(axis: AxisName) -> tuple[int, int]:
        homing = profile.axes[axis].homing
        number = homing.sequence if isinstance(homing, SwitchHoming) else len(AXES)
        return number, AXES.index(axis)

    for axis in sorted(AXES, key=turn):
        yield from _of_her_switches(profile, axis)
    for axis in sorted(AXES, key=turn):
        yield _reference(profile, axis)


_WAYS: Final[Mapping[Side, str]] = {"min": "minus", "max": "plus"}


def _of_her_switches(profile: MachineProfile, axis: AxisName) -> Iterator[Item]:
    """Nenne zuletzt das Ende, an dem sie ihre Referenz sucht. Dort steht Z dann schon oben."""
    values, name = profile.axes[axis], axis.upper()
    homing = values.homing
    at: Side = "min" if isinstance(homing, SwitchHoming) and homing.direction == "minus" else "max"
    away: Side = "max" if at == "min" else "min"
    limits = {values.switches[side].input for side in _WAYS if side in values.switches}
    home = values.switches.get("home")
    for kind, side in ((away, away), ("home", at), (at, at)):
        signal = values.switches.get(kind)
        if signal is None or (kind == "home" and home is not None and home.input in limits):
            continue  # Hängt er mit einem Endschalter zusammen, zeigt es schon der.
        number = signal.input
        basis = {**_turns(profile, axis), "switch": [number, signal.contact]}
        label = f"Fahrt auf Endschalter {name} {_WAYS[side]}"
        if kind == "home":
            basis["searches"] = _WAYS[side]
            label = f"Fahrt auf Referenzschalter {name}"
        yield Item(
            f"stop.{axis}.{kind}",
            "homing",
            label,
            basis,
            can_skip=True,
            terminals=(number,),
            about=f"Eingang {number}",
            axis=axis,
            side=side,
        )


def _reference(profile: MachineProfile, axis: AxisName) -> Item:
    values = profile.axes[axis]
    homing = values.homing
    basis = {**_turns(profile, axis), **_steps(profile, axis)}
    if isinstance(homing, SwitchHoming):
        home = values.switches.get("home")
        basis |= {
            "direction": homing.direction,
            "home": None if home is None else [home.input, home.contact],
            "backoff_mm": homing.backoff_mm,
        }
        about = f"sucht nach {homing.direction} mit {decimal_text(homing.velocity_mm_min)} mm/min"
    else:
        basis["at_mm"] = homing.at_mm
        about = f"von Hand an der Marke bei {decimal_text(homing.at_mm)} mm"
    label = f"Referenz {axis.upper()}"
    return Item(f"reference.{axis}", "homing", label, basis, about=about, axis=axis)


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
