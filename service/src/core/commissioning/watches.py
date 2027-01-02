"""Zu jedem Punkt der Inbetriebnahme die Aufsicht, die darauf achtet (ADR-0042)."""

from __future__ import annotations

from config.profile import MachineProfile
from core.commissioning.axis_watches import (
    CompareWatch,
    DirectionWatch,
    ReferenceWatch,
    RestWatch,
    ScaleWatch,
    StopWatch,
)
from core.commissioning.input_watches import CableWatch, EstopWatch, SwitchWatch
from core.commissioning.items import Item
from core.commissioning.spindle_watch import SpindleWatch
from core.commissioning.watch import Watch


def watch_for(
    item: Item, profile: MachineProfile, *, came_from_mm: float, is_right_proven: bool
) -> Watch:
    """Nenne die Aufsicht für diesen Punkt.

    ``came_from_mm``: so weit fuhr die Achse zuletzt in einer Richtung, mit Vorzeichen.
    ``is_right_proven``: rechts herum läuft die Spindel nachweislich richtig.
    """
    match item.id.split(".")[0]:
        case "cable":
            return CableWatch(item)
        case "estop":
            return EstopWatch(item, profile)
        case "switch" | "fault":
            return SwitchWatch(item, profile)
        case "drive":
            return CompareWatch(item)
        case "rest":
            return RestWatch(item, profile.axes["z"].holds_without_power)
        case "direction":
            return DirectionWatch(item, profile)
        case "scale":
            return ScaleWatch(item, profile, came_from_mm)
        case "stop":
            return StopWatch(item, profile)
        case "reference":
            return ReferenceWatch(item, profile)
        case "spindle":
            return SpindleWatch(item, profile, is_right_proven=is_right_proven)
    raise LookupError(item.id)
