"""Passt das Profil in sich zusammen und zur Karte? (ADR-0029)

Fehler verhindern die Aktivierung, Warnungen bestätigt der Bediener einzeln.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import fields, is_dataclass
from typing import Final

from config.cards import is_card_address
from config.inputs import InputUse, listed, uses_by_input
from config.issues import ProfileIssue
from config.profile import (
    AxisProfile,
    MachineProfile,
    ManualHoming,
    ParkingProfile,
    ProbeProfile,
    ProfileWarning,
    PulseTimes,
    SwitchHoming,
    Terminal,
    ToolsetterProfile,
    fastest_within,
    overshoot_mm,
)

LONGEST_BRAKING_SECONDS: Final = 1.0
"""Länger lässt die Freigabekette den Achsen ohne Aufsicht nicht zum Bremsen (ADR-0024)."""

HARMLESS_OVERRUN_MM: Final = 1.0
"""So viel Platz ist hinter jedem Schalter."""
# So lange dauert es, bis LinuxCNC einen Schalter bemerkt und die Karte wieder etwas anderes tut.
_NOTICED_AFTER_SECONDS: Final = 0.003

# SAFETY: The step generator needs a reserve to catch up after a late cycle. Without it the axis
# falls behind at full speed, and LinuxCNC stops the program with a following error.
STEP_RATE_RESERVE: Final = 1.25

_FAULTS: Final = frozenset({"drive_fault", "spindle_fault"})
_FEELERS: Final = frozenset({"probe", "toolsetter"})
_ENDS: Final[Mapping[str, str]] = {"min": "minus", "max": "plus"}
_OUTPUT_LABELS: Final[Mapping[str, str]] = {
    **{f"axes.{axis}.drive.enable": f"die Freigabe von {axis.upper()}" for axis in "xyz"},
    "spindle.enable": "die Freigabe der Spindel",
    "spindle.reverse": "den Linkslauf der Spindel",
    "coolant.flood": "die Flutkühlung",
    "coolant.mist": "den Kühlnebel",
}
_CHANNEL_LABELS: Final[Mapping[str, str]] = {
    **{f"axes.{axis}.drive": f"Achse {axis.upper()}" for axis in "xyz"},
    "spindle.step_dir": "die Spindel",
}


def check_profile(profile: MachineProfile) -> tuple[list[ProfileIssue], list[ProfileWarning]]:
    """Nenne alle Fehler und, wenn es keine gibt, alle Warnungen."""
    issues = [*_not_finite(profile), *_general_issues(profile)]
    if profile.has_card:
        issues += _card_issues(profile)
    if issues:
        return issues, []
    of_the_card = _card_warnings(profile) if profile.has_card else ()
    return [], [*_general_warnings(profile), *of_the_card]


# ---- Fehler, die es auch im Simulator gibt -------------------------------------------------------


def _general_issues(profile: MachineProfile) -> Iterator[ProfileIssue]:
    if not profile.machine_name.isprintable():
        # SAFETY: A line break would begin a line of its own in the INI, and LinuxCNC runs some.
        yield ProfileIssue(
            "machine.name",
            "nur druckbare Zeichen",
            "andere",
            "Ein Zeilenumbruch begänne eine eigene Zeile in der Konfiguration von LinuxCNC.",
        )
    if not profile.runtime_name:
        yield ProfileIssue("Datei", "ein Name vor .toml", "keiner", "So heißt das Profil.")
    for name, axis in profile.axes.items():
        yield from _axis_issues(f"axes.{name}", axis)
    z = profile.axes["z"]
    if z.travel_max_mm != 0.0:
        # SAFETY: Before every tool change, and at G53 G0 Z0, Z moves to zero, not to its upper
        # limit. With 0..120 that would be into the table.
        yield ProfileIssue(
            "axes.z.travel_max_mm",
            "0",
            _number(z.travel_max_mm),
            "Vor jedem Werkzeugwechsel fährt Z auf die Maschinennull, und die muss oben liegen. "
            f"Das untere Ende liegt dann bei {_number(z.travel_min_mm - z.travel_max_mm)} statt "
            f"{_number(z.travel_min_mm)}, und jede andere Höhe in Maschinenkoordinaten verschiebt "
            "sich ebenso.",
        )
    numbers = sorted({homing.sequence for homing in _homing_on_switches(profile).values()})
    if numbers and (numbers[0] > 1 or numbers != [*range(numbers[0], numbers[0] + len(numbers))]):
        # SAFETY: LinuxCNC stops homing at a gap and tells nobody. The axes behind it stay where
        # they are, although the operator was told that they would move.
        yield ProfileIssue(
            "axes.*.homing.sequence",
            "Nummern ab 0 oder 1 ohne Lücke",
            ", ".join(map(str, numbers)),
            "An einer Lücke hört LinuxCNC auf und sagt nichts. Gleiche Nummern fahren zusammen.",
        )
    for name in ("x", "y"):
        if profile.axes[name].holds_without_power is not None:
            yield ProfileIssue(
                f"axes.{name}.holds_without_power",
                "nichts",
                "eine Angabe",
                "Absinken kann nur Z.",
            )
    if profile.parking is not None:
        yield from _parking_issues(profile, profile.parking)
    spindle = profile.spindle
    if spindle.rpm_min > spindle.rpm_max:
        yield ProfileIssue(
            "spindle.rpm_min",
            f"höchstens die größte, also {_number(spindle.rpm_max)}",
            _number(spindle.rpm_min),
            "Sonst gäbe es keine erlaubte Drehzahl.",
        )
    device = spindle.modbus.device if spindle.modbus else None
    if device is not None and not device.startswith("/dev/serial/by-id/"):
        yield ProfileIssue(
            "spindle.modbus.device",
            "ein Pfad unter /dev/serial/by-id/",
            f"„{device}“",
            "Nur dort bleibt der Name nach dem Umstecken gleich.",
        )
    if profile.probe is not None:
        yield from _speed_issues("probe", profile.probe, profile.axes.values())
        yield from _search_issues(profile.probe)
    if profile.toolsetter is not None:
        # SAFETY: On the last bit of the way there it searches in X and Y as well, for a tool that
        # is longer than anybody thinks (B-365).
        yield from _speed_issues("toolsetter", profile.toolsetter, profile.axes.values())
        yield from _place_issues(profile, profile.toolsetter)


def _axis_issues(path: str, axis: AxisProfile) -> Iterator[ProfileIssue]:
    low, high = axis.travel_min_mm, axis.travel_max_mm
    if low >= high:
        yield ProfileIssue(
            f"{path}.travel_min_mm",
            f"weniger als am anderen Ende, also unter {_number(high)}",
            _number(low),
            "Sonst hätte die Achse keinen Verfahrweg.",
        )
        return
    homing = axis.homing
    if isinstance(homing, ManualHoming):
        if not low <= homing.at_mm <= high:
            yield ProfileIssue(
                f"{path}.homing.at_mm",
                f"eine Stelle zwischen {_number(low)} und {_number(high)}",
                _number(homing.at_mm),
                "Die Marke liegt im Verfahrweg, sonst stünde die Achse danach außerhalb.",
            )
        return
    if homing.velocity_mm_min > axis.max_velocity_mm_min:
        yield ProfileIssue(
            f"{path}.homing.velocity_mm_min",
            f"höchstens {_number(axis.max_velocity_mm_min)}",
            _number(homing.velocity_mm_min),
            "Schneller fährt die Achse nie.",
        )
    if homing.backoff_mm >= high - low:
        yield ProfileIssue(
            f"{path}.homing.backoff_mm",
            f"weniger als der Verfahrweg, also unter {_number(high - low)}",
            _number(homing.backoff_mm),
            "So weit fährt die Achse nach dem Referenzieren von ihrem Schalter weg.",
        )


def _speed_issues(
    path: str, feeler: ProbeProfile | ToolsetterProfile, axes: Iterable[AxisProfile]
) -> Iterator[ProfileIssue]:
    """Prüfe, ob eine Achse nach der Berührung steht, bevor der Taster ganz eingedrückt ist."""
    slowest = min(axis.max_accel_mm_s2 for axis in axes)
    way = overshoot_mm(feeler.fast_feed_mm_min, slowest)
    if way > feeler.overtravel_mm:
        # SAFETY: The axis goes on after the contact, and the probe gives way only so far. Then it
        # breaks, or it pushes the part away.
        fastest = math.floor(fastest_within(feeler.overtravel_mm, slowest) / 10.0) * 10
        yield ProfileIssue(
            f"{path}.fast_feed_mm_min",
            f"höchstens {fastest}",
            _number(feeler.fast_feed_mm_min),
            f"Nach der Berührung führe die Achse noch {_millimetres(way)} weiter. Nachgeben kann "
            f"der Taster nur {_number(feeler.overtravel_mm)} mm.",
        )
    if feeler.fine_feed_mm_min > feeler.fast_feed_mm_min:
        yield ProfileIssue(
            f"{path}.fine_feed_mm_min",
            f"höchstens so schnell wie die erste Suche, also {_number(feeler.fast_feed_mm_min)}",
            _number(feeler.fine_feed_mm_min),
            "Die zweite Suche ist die genaue.",
        )


def _search_issues(probe: ProbeProfile) -> Iterator[ProfileIssue]:
    if probe.retract_distance_mm >= probe.max_search_distance_mm:
        yield ProfileIssue(
            "probe.retract_distance_mm",
            f"weniger als der längste Suchweg, also unter {_number(probe.max_search_distance_mm)}",
            _number(probe.retract_distance_mm),
            "Sonst fände die zweite Suche nichts.",
        )


def _place_issues(profile: MachineProfile, toolsetter: ToolsetterProfile) -> Iterator[ProfileIssue]:
    for name, value in (("x", toolsetter.x_mm), ("y", toolsetter.y_mm)):
        axis = profile.axes[name]
        if not axis.travel_min_mm <= value <= axis.travel_max_mm:
            yield ProfileIssue(
                f"toolsetter.{name}_mm",
                f"eine Stelle zwischen {_number(axis.travel_min_mm)} und "
                f"{_number(axis.travel_max_mm)}",
                _number(value),
                "Dorthin muss die Achse fahren können.",
            )


def _parking_issues(profile: MachineProfile, parking: ParkingProfile) -> Iterator[ProfileIssue]:
    places = {"x": parking.x_mm, "y": parking.y_mm, "z": parking.z_mm}
    for name, value in places.items():
        axis = profile.axes[name]
        if value is not None and not axis.travel_min_mm <= value <= axis.travel_max_mm:
            yield ProfileIssue(
                f"parking.{name}_mm",
                f"eine Stelle zwischen {_number(axis.travel_min_mm)} und "
                f"{_number(axis.travel_max_mm)}",
                _number(value),
                "Dorthin muss die Achse fahren können.",
            )


# ---- Fehler an der Karte -------------------------------------------------------------------------


def _card_issues(profile: MachineProfile) -> Iterator[ProfileIssue]:
    card, estop, spindle = profile.card, profile.estop_feedback, profile.spindle
    if not is_card_address(profile.controller_ip):
        yield ProfileIssue(
            "controller.ip",
            "eine Adresse mit 10., 172.16. bis 172.31., 192.168. oder 169.254. am Anfang",
            f"„{profile.controller_ip}“",
            "Nur solche gibt es im eigenen Netz. Alle anderen gehören Fremden oder niemandem.",
        )
    if estop is not None and not estop.is_normally_closed:
        # SAFETY: With a normally open contact a torn wire looks like a released button.
        yield ProfileIssue(
            "safety.estop_feedback.contact",
            "„normally_closed“",
            f"„{estop.contact}“",
            "Mit einem Schließer bliebe ein abgerissener Draht unbemerkt, und die Steuerung hielte "
            "einen gedrückten Not-Aus für frei.",
        )
    for name, axis in profile.axes.items():
        path = f"axes.{name}"
        if isinstance(axis.homing, SwitchHoming) and "home" not in axis.switches:
            # SAFETY: Without a switch the axis goes on searching for it, into her end stop.
            yield ProfileIssue(
                f"{path}.switches.home",
                "ein Eingang",
                "nichts",
                "Die Achse soll an einem Schalter referenzieren. Hängt der Referenzschalter am "
                "Endschalter, denselben Eingang noch einmal nennen. Gibt es keinen, referenziert "
                "die Achse von Hand (manual).",
            )
        if isinstance(axis.homing, ManualHoming) and "home" in axis.switches:
            yield ProfileIssue(
                f"{path}.switches.home",
                "nichts",
                "ein Eingang",
                "Bei einer Referenz von Hand sucht niemand diesen Schalter.",
            )
        if axis.drive is not None:
            highest = axis.max_velocity_mm_min / 60.0 * axis.drive.steps_per_mm
            yield from _too_fast(
                f"{path}.drive",
                axis.drive.times,
                highest,
                f"{_number(axis.max_velocity_mm_min)} mm/min bei "
                f"{_number(axis.drive.steps_per_mm)} Schritten je mm",
                axis.max_velocity_mm_min,
                "mm/min",
            )
    if spindle.output == "analog" and not card.has_analog_output:
        yield ProfileIssue(
            "spindle.output",
            "„step_dir“ oder „on_off“",
            "„analog“",
            f"Die {card.label} hat keinen Analogausgang.",
        )
    if spindle.step_dir is not None:
        highest = spindle.rpm_max / 60.0 * spindle.step_dir.steps_per_rev
        yield from _too_fast(
            "spindle.step_dir",
            spindle.step_dir.times,
            highest,
            f"{_number(spindle.rpm_max)} U/min bei "
            f"{_number(spindle.step_dir.steps_per_rev)} Schritten je Umdrehung",
            spindle.rpm_max,
            "U/min",
        )
    yield from _input_issues(profile)
    yield from _output_issues(profile)
    yield from _channel_issues(profile)


def _too_fast(
    path: str, times: PulseTimes, frequency: float, wanted: str, speed: float, unit: str
) -> Iterator[ProfileIssue]:
    """Rechne nach, ob der Antrieb so viele Schritte je Sekunde überhaupt erkennt."""
    possible = times.highest_frequency_hz / STEP_RATE_RESERVE
    if frequency > possible:
        yield ProfileIssue(
            path,
            f"höchstens {_kilohertz(possible)}",
            _kilohertz(frequency),
            f"{wanted} verlangen {_kilohertz(frequency)}. Mit {times.pulse_ns} ns Puls und "
            f"{times.pause_ns} ns Pause erkennt der Antrieb {_kilohertz(possible)}, das sind "
            f"{speed * possible / frequency:.0f} {unit}. Eingerechnet ist ein Viertel Reserve. "
            "Der Antrieb verlöre sonst Schritte.",
        )


def _input_issues(profile: MachineProfile) -> Iterator[ProfileIssue]:
    card = profile.card
    for number, uses in uses_by_input(profile).items():
        if number >= card.inputs:
            for use in uses:
                yield ProfileIssue(
                    f"{use.path}.input",
                    f"0 bis {card.inputs - 1}",
                    str(number),
                    f"Mehr Eingänge hat die {card.label} nicht.",
                )
            continue
        names = listed(uses)
        if not _agree_on_the_contact(uses):
            yield ProfileIssue(
                f"{uses[1].path}.contact",
                "dieselbe Kontaktart an einem Eingang",
                "beide",
                f"{names} hängen an Eingang {number}, einer als Öffner und einer als Schließer.",
            )
        elif not may_share(profile, uses):
            yield ProfileIssue(
                f"{uses[1].path}.input",
                "ein freier Eingang",
                str(number),
                f"{names} können sich keinen Eingang teilen. Erlaubt sind mehrere Endschalter, "
                "mehrere Störungsmeldungen, Taster und Messtaster und der Referenzschalter "
                "zusammen mit dem Endschalter, zu dem die Achse beim Referenzieren fährt.",
            )


def _agree_on_the_contact(uses: Sequence[InputUse]) -> bool:
    return len({use.signal.contact for use in uses}) == 1


def may_share(profile: MachineProfile, uses: Sequence[InputUse]) -> bool:
    """Dürfen sie sich einen Eingang teilen? Nur, wenn ihr Signal für alle dasselbe bedeutet."""
    if len(uses) == 1:
        return True
    if not _agree_on_the_contact(uses):
        return False
    kinds = {use.kind for use in uses}
    if kinds <= {"limit"} or kinds <= _FAULTS or kinds == _FEELERS:
        return True
    homes = [use for use in uses if use.kind == "home"]
    if kinds != {"limit", "home"} or len(homes) != 1:
        return False
    # SAFETY: While this axis homes, the realtime part looks past the limit switches on this line.
    # So no other axis may depend on it, and the axis has to run towards one that is on it.
    axis = homes[0].axis
    homing = profile.axes[axis].homing
    ends = {_ENDS[use.side] for use in uses if use.kind == "limit" and use.axis == axis}
    is_her_own = all(use.axis == axis for use in uses)
    return is_her_own and isinstance(homing, SwitchHoming) and homing.direction in ends


def _output_issues(profile: MachineProfile) -> Iterator[ProfileIssue]:
    card = profile.card
    known: dict[Terminal, tuple[str, bool | None]] = {}
    spindle, voltage = profile.spindle, card.analog_terminal
    if spindle.output == "analog" and voltage is not None:
        # SAFETY: It is on whenever the spindle shall turn, whatever else hangs there. The enable of
        # the spindle itself may be the same one.
        known[voltage] = ("spindle.enable", None)
    for path, terminal, inverted in _outputs(profile):
        if not card.has_output(terminal):
            names = ", ".join(card.spindle_terminals)
            yield ProfileIssue(
                f"{path}.output",
                f"0 bis {card.outputs - 1}" + (f" oder {names}" if names else ""),
                f"„{terminal}“" if isinstance(terminal, str) else str(terminal),
                f"Diese Ausgangsklemme hat die {card.label} nicht.",
            )
            continue
        other, other_inverted = known.setdefault(terminal, (path, inverted))
        # ``None``: kein Antrieb. Nur Freigaben von Antrieben dürfen sich einen Ausgang teilen.
        if other != path and (inverted is None or inverted != other_inverted):
            yield ProfileIssue(
                f"{path}.output",
                "ein freier Ausgang",
                str(terminal),
                f"Er schaltet schon {_OUTPUT_LABELS[other]}. Teilen dürfen ihn sich nur Antriebe, "
                "die alle gleich freigegeben werden.",
            )


def _outputs(profile: MachineProfile) -> Iterator[tuple[str, Terminal, bool | None]]:
    for name, axis in profile.axes.items():
        if axis.drive is not None and axis.drive.enable is not None:
            enable = axis.drive.enable
            yield f"axes.{name}.drive.enable", enable.output, enable.inverted
    others = {
        "spindle.enable": profile.spindle.enable,
        "spindle.reverse": profile.spindle.reverse,
        "coolant.flood": profile.coolant.flood,
        "coolant.mist": profile.coolant.mist,
    }
    for path, terminal in others.items():
        if terminal is not None:
            yield path, terminal, None


def _channel_issues(profile: MachineProfile) -> Iterator[ProfileIssue]:
    channels = {
        f"axes.{name}.drive": axis.drive.channel
        for name, axis in profile.axes.items()
        if axis.drive is not None
    }
    if profile.spindle.step_dir is not None:
        channels["spindle.step_dir"] = profile.spindle.step_dir.channel
    known: dict[int, str] = {}
    for path, channel in channels.items():
        if channel >= profile.card.step_channels:
            yield ProfileIssue(
                f"{path}.channel",
                f"0 bis {profile.card.step_channels - 1}",
                str(channel),
                f"Mehr Schrittkanäle hat die {profile.card.label} nicht.",
            )
        elif (other := known.setdefault(channel, path)) != path:
            yield ProfileIssue(
                f"{path}.channel",
                "ein freier Schrittkanal",
                str(channel),
                f"Ihn benutzt schon {_CHANNEL_LABELS[other]}.",
            )


# ---- Warnungen -----------------------------------------------------------------------------------


def _general_warnings(profile: MachineProfile) -> Iterator[ProfileWarning]:
    for name, axis in profile.axes.items():
        if axis.stopping_seconds > LONGEST_BRAKING_SECONDS:
            speed, seconds = axis.max_velocity_mm_min / 60.0, axis.stopping_seconds
            yield ProfileWarning(
                "slow_braking",
                f"axes.{name}.max_accel_mm_s2",
                f"Achse {name.upper()} braucht aus voller Fahrt bis zu {seconds:.1f} s und "
                f"{speed * seconds / 2:.0f} mm, bis sie steht. Fällt die Steuerung aus, endet ihre "
                f"Freigabe nach {LONGEST_BRAKING_SECONDS:g} s, und sie bleibt ohne Rampe stehen.",
                f"{speed:g}/{axis.max_accel_mm_s2:g}",
            )
    homing = _homing_on_switches(profile)
    z = homing.get("z")
    is_first = z is not None and all(
        z.sequence < other.sequence for name, other in homing.items() if name != "z"
    )
    if len(homing) > 1 and z is not None and not (is_first and z.direction == "plus"):
        yield ProfileWarning(
            "z_not_first",
            "axes.z.homing.sequence",
            "Z fährt beim Referenzieren nicht zuerst nach oben. Steckt ein Werkzeug über oder in "
            "einem Teil, trifft es beim Fahren von X und Y.",
            f"{z.direction}/" + "/".join(str(other.sequence) for other in homing.values()),
        )


def _card_warnings(profile: MachineProfile) -> Iterator[ProfileWarning]:
    for name, axis in profile.axes.items():
        label, path = name.upper(), f"axes.{name}"
        for side, where in (("min", "unteren"), ("max", "oberen")):
            if side not in axis.switches:
                yield ProfileWarning(
                    "no_limit_switch",
                    f"{path}.switches.{side}",
                    f"Achse {label} hat am {where} Ende keinen Endschalter. Verliert sie Schritte "
                    "oder stimmt ihre Referenz nicht, fährt sie dort bis an den Anschlag.",
                )
        yield from _overrun_warnings(name, axis)
        if isinstance(axis.homing, ManualHoming):
            yield ProfileWarning(
                "manual_reference",
                f"{path}.homing.method",
                f"Achse {label} referenziert von Hand. Steht sie dabei nicht genau an ihrer Marke, "
                "liegen Nullpunkte und Verfahrweg um so viel daneben.",
                f"{axis.homing.at_mm:g}",
            )
        if axis.drive is not None and axis.drive.fault is None:
            yield ProfileWarning(
                "no_drive_fault",
                f"{path}.drive.fault",
                f"Meldet der Antrieb {label} eine Störung, erfährt es die Steuerung nicht. Die "
                "anderen Achsen fahren weiter. Das verdirbt das Teil oder bricht das Werkzeug.",
            )
    yield from _sinking_warnings(profile)
    yield from _parking_warnings(profile)
    yield from _spindle_warnings(profile)
    yield from _contact_warnings(profile)


def _sinking_warnings(profile: MachineProfile) -> Iterator[ProfileWarning]:
    """Sage, was mit Z ohne Strom geschieht, soweit es jemand weiß (ADR-0043)."""
    z = profile.axes["z"]
    if z.holds_without_power is False:
        help_text = (
            "„Parken und ausschalten“ fährt sie vorher dorthin, wo es nichts ausmacht, aber nur, "
            "wenn jemand diese Taste drückt."
            if profile.parking is not None
            else "Mit einer Parkstelle im Profil fährt „Parken und ausschalten“ sie vorher "
            "dorthin, wo es nichts ausmacht."
        )
        yield ProfileWarning(
            "z_sinks",
            "axes.z.holds_without_power",
            "Ohne Strom sinkt Z ab, auch bei Not-Aus und nach jedem Ausfall. Das Werkzeug trifft, "
            f"was darunter liegt. {help_text} Sicher davor schützt nur eine Bremse oder ein "
            "Gewichtsausgleich.",
            "parking" if profile.parking is not None else "",
        )
    elif z.holds_without_power is None and z.drive is not None and z.drive.enable is not None:
        yield ProfileWarning(
            "z_loses_power",
            "axes.z.drive.enable",
            "Bei „Maschine aus“ und nach jedem Ausfall wird der Motor der Z-Achse stromlos. Sinkt "
            "sie dann ab, trifft das Werkzeug, was darunter liegt. Ohne diese Angabe hält der "
            "Motor sie fest, solange der Antrieb Strom hat. Ob sie absinkt, misst die "
            "Inbetriebnahme.",
            str(z.drive.enable.output),
        )


def _parking_warnings(profile: MachineProfile) -> Iterator[ProfileWarning]:
    """Sage, worauf es ankommt, wenn beim Parken ein Werkzeug stecken darf.

    SAFETY: The height of the place is that of the empty spindle. A tool table measured against
    something else, such as the first tool, calls a long tool short (B-406).
    """
    parking = profile.parking
    if parking is not None and parking.max_tool_mm > 0.0:
        yield ProfileWarning(
            "parking_with_tool",
            "parking.max_tool_mm",
            "Beim Parken darf ein Werkzeug stecken. Das geht nur gut, wenn jede Länge in der "
            "Werkzeugtabelle ab der Nase der leeren Spindel gemessen ist. Sonst hält die Steuerung "
            "ein langes für kurz und fährt es auf den Tisch.",
            f"{parking.max_tool_mm:g}",
        )


def _overrun_warnings(name: str, axis: AxisProfile) -> Iterator[ProfileWarning]:
    """Rechne vor, wie weit die Achse hinter ihrem Referenzschalter noch fährt.

    SAFETY: She brakes only when he has tripped. Behind him there may be nothing but her end stop,
    and only the operator knows how far away that is.
    """
    if not isinstance(axis.homing, SwitchHoming):
        return
    speed, braking = axis.homing.velocity_mm_min / 60.0, axis.max_accel_mm_s2
    way = speed * _NOTICED_AFTER_SECONDS + speed**2 / (2.0 * braking)
    if way <= HARMLESS_OVERRUN_MM:
        return
    # Die Geschwindigkeit, bei der genau so viel herauskommt.
    slower = braking * (
        math.sqrt(_NOTICED_AFTER_SECONDS**2 + 2.0 * HARMLESS_OVERRUN_MM / braking)
        - _NOTICED_AFTER_SECONDS
    )
    yield ProfileWarning(
        "homing_overrun",
        f"axes.{name}.homing.velocity_mm_min",
        f"Beim Referenzieren fährt Achse {name.upper()} noch bis zu {_millimetres(way)} hinter "
        "ihren Schalter, bis sie steht. Ist dort weniger Platz, trifft sie den Endschalter oder "
        f"den Anschlag. Mit {math.floor(slower * 6.0) * 10} mm/min wäre es höchstens "
        f"{HARMLESS_OVERRUN_MM:g} mm.",
        f"{speed:g}/{braking:g}",
    )


def _spindle_warnings(profile: MachineProfile) -> Iterator[ProfileWarning]:
    spindle = profile.spindle
    if spindle.at_speed is None and spindle.fault is None:
        yield ProfileWarning(
            "spindle_unwatched",
            "spindle.at_speed",
            "Ob die Spindel wirklich dreht, erfährt die Steuerung nicht. Der Vorschub beginnt "
            f"nach der gerechneten Hochlaufzeit, höchstens {spindle.spinup_s:g} s, auch wenn sie "
            "steht.",
            f"{spindle.spinup_s:g}",
        )
    elif spindle.fault is None:
        yield ProfileWarning(
            "no_spindle_fault",
            "spindle.fault",
            "Bleibt die Spindel im Schnitt stehen, erfährt es die Steuerung nicht, denn „Drehzahl "
            "erreicht“ zählt nur, bevor der Vorschub beginnt. Die Achsen fahren weiter, und das "
            "Werkzeug bricht.",
        )
    if spindle.at_speed is not None and spindle.at_speed.is_normally_closed:
        yield ProfileWarning(
            "at_speed_normally_closed",
            "spindle.at_speed.contact",
            "„Drehzahl erreicht“ hängt an einem Öffner. Reißt der Draht, gilt sie als erreicht, "
            "und der Vorschub beginnt mit stehender Spindel.",
            str(spindle.at_speed.input),
        )


def _contact_warnings(profile: MachineProfile) -> Iterator[ProfileWarning]:
    for number, uses in uses_by_input(profile).items():
        for use in uses:
            if use.kind in _FEELERS and not use.signal.is_normally_closed:
                # SAFETY: The axis would push him into the part and wait for a signal that never
                # comes. Whoever touches him with a finger before (ADR-0031) finds a plug that is
                # out, but not a wire that breaks later.
                yield ProfileWarning(
                    "normally_open",
                    f"{use.path}.contact",
                    f"{use.label} hängt an einem Schließer. Reißt der Draht, meldet er keine "
                    "Berührung mehr, und die Achse fährt weiter, bis er bricht.",
                    str(number),
                )
        watched = [use for use in uses if use.kind in {"limit", "home", *_FAULTS}]
        for use in watched:
            if not use.signal.is_normally_closed:
                yield ProfileWarning(
                    "normally_open",
                    f"{use.path}.contact",
                    f"{use.label} hängt an einem Schließer. Reißt der Draht, merkt es niemand, und "
                    "er schützt nicht mehr.",
                    str(number),
                )
        if len(watched) < 2:
            continue
        homes = [use for use in watched if use.kind == "home"]
        if homes:
            text = (
                f"{listed(watched)} hängen an Eingang {number}. Während Achse "
                f"{homes[0].axis.upper()} referenziert, schützt dort kein Endschalter."
            )
        else:
            text = (
                f"{listed(watched)} hängen an Eingang {number}. Kommt das Signal, weiß die "
                "Steuerung nicht, von wem."
            )
        paths = "+".join(use.path for use in watched)
        yield ProfileWarning("shared_input", watched[0].path, text, f"{number}/{paths}")


# ---- Gemeinsames ---------------------------------------------------------------------------------


def _homing_on_switches(profile: MachineProfile) -> dict[str, SwitchHoming]:
    return {
        name: axis.homing
        for name, axis in profile.axes.items()
        if isinstance(axis.homing, SwitchHoming)
    }


def _not_finite(profile: MachineProfile) -> Iterator[ProfileIssue]:
    """TOML kennt ``inf`` und ``nan``, und das Schema lässt sie durch."""

    def visit(node: object, path: str) -> Iterator[ProfileIssue]:
        if isinstance(node, float) and not math.isfinite(node):
            yield ProfileIssue(path, "eine endliche Zahl", str(node), "Damit rechnet niemand.")
        elif isinstance(node, Mapping):
            for name, value in node.items():
                yield from visit(value, f"{path}.{name}".strip("."))
        elif isinstance(node, tuple):
            for value in node:
                yield from visit(value, path)
        elif is_dataclass(node):
            for each in fields(node):
                yield from visit(getattr(node, each.name), f"{path}.{each.name}".strip("."))

    yield from visit(profile, "")


def _number(value: float) -> str:
    return f"{value:.10g}"


def _millimetres(distance: float) -> str:
    """Schreibe einen Weg, nie zu kurz."""
    return f"{math.ceil(distance * 10.0) / 10.0:.1f} mm".replace(".", ",")


def _kilohertz(frequency: float) -> str:
    return f"{frequency / 1000.0:.1f} kHz".replace(".", ",")
