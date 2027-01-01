"""Liest den Status von LinuxCNC: für das Zustandsmodell und für den Service (ADR-0025).

Läuft im Maschinenprozess, also vor jedem Lebenszeichen. Nichts hier darf an einem unerwarteten
Wert scheitern, sonst hielte ein Anzeigefehler die Maschine an.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from types import ModuleType
from typing import TYPE_CHECKING, Any, Final, Literal

from core.machine.activity import Observation
from core.state_machine import AXES, AxisName, MachineMode, MachinePowerState
from core.tool_data import ToolData, ToolsInUse

if TYPE_CHECKING:
    from core.machine.offsets import Offsets

STANDSTILL_MM_PER_SECOND = 1e-6
_INCHES: Final = 200
"""G20, so wie LinuxCNC die aktiven G-Codes zählt."""


def observe(
    linuxcnc: ModuleType, stat: Any, *, tool_change: bool, step_from: tuple[int, int] | None
) -> Observation:
    """Fasse zusammen, was das Zustandsmodell braucht.

    ``step_from`` ist die Stelle, an der der letzte Einzelschritt begann, siehe :func:`place`.
    """
    joints = stat.joint[: stat.joints]
    return Observation(
        power=_power(linuxcnc, stat.task_state),
        mode=_mode(linuxcnc, stat.task_mode),
        interpreter=_interpreter(linuxcnc, stat.interp_state),
        executed=stat.exec_state == linuxcnc.EXEC_DONE,
        task_paused=bool(stat.task_paused),
        step_open=step_from is not None and _is_still_at(linuxcnc, stat, step_from),
        in_position=bool(stat.inpos),
        queued=stat.queue,
        moving=any(abs(joint["velocity"]) > STANDSTILL_MM_PER_SECOND for joint in joints),
        homing=any(joint["homing"] for joint in joints),
        homed=tuple(bool(homed) for homed in stat.homed[: stat.joints]),
        teleop=stat.motion_mode == linuxcnc.TRAJ_MODE_TELEOP,
        tool_change=tool_change,
        line=_line(stat, tool_change=tool_change),
        clearing=_clears_for_change(stat),
    )


def _clears_for_change(stat: Any) -> bool:
    """Melde, ob Z vor einem Werkzeugwechsel nach oben fährt.

    Nur dabei nennt LinuxCNC keine Zeile, obwohl es sich bewegt.
    """
    return bool(stat.current_line < 0 and stat.queue > 0)


def _line(stat: Any, *, tool_change: bool) -> int:
    """Nenne die Zeile, die gerade wirkt, oder 0, wenn LinuxCNC keine nennt.

    Für die Fahrt nach oben vor einem Werkzeugwechsel nennt es keine. Es liest aber erst weiter,
    wenn gewechselt ist, bis dahin ist es also die zuletzt gelesene. Danach liest es voraus.
    """
    if tool_change or _clears_for_change(stat):
        return max(0, stat.read_line)
    return 0 if stat.current_line < 0 else max(0, stat.motion_line)


def place(stat: Any) -> tuple[int, int]:
    """Nenne die Zeile, die LinuxCNC als Nächstes ausführt, und die seiner jetzigen Bewegung."""
    return stat.current_line, stat.motion_line


def _is_still_at(linuxcnc: ModuleType, stat: Any, step_from: tuple[int, int]) -> bool:
    """Melde, ob ein Einzelschritt noch läuft. So entscheidet auch LinuxCNC selbst.

    Es hält an, sobald der nächste Satz eine andere Zeile hat. Begann der Schritt in einer Pause
    mitten in der Warteschlange, zählt stattdessen die Zeile der nächsten Bewegung.
    """
    line, motion_line = step_from
    if stat.interp_state == linuxcnc.INTERP_PAUSED:
        return bool(stat.queue > 0 and stat.motion_line == motion_line)
    return bool(stat.current_line == line)


def spindle_shall_turn(stat: Any) -> bool:
    """Melde, ob LinuxCNC gerade eine Drehzahl verlangt. ``M3 S0`` ist noch keine."""
    spindle = stat.spindle[0]
    return _spindle_direction(spindle) != "stopped" and spindle["override"] != 0


def spindle_is_switched_on(stat: Any) -> bool:
    """Melde, ob ``M3`` oder ``M4`` gilt, auch wenn keine Drehzahl dazu genannt ist."""
    return not {3, 4}.isdisjoint(stat.mcodes[1:])  # Vorn steht die Nummer eines Satzes.


def speed_word(stat: Any) -> float:
    """Nenne das letzte ``S``. So schnell liefe die Spindel nach einem ``M3`` ohne ``S``."""
    return float(stat.settings[2])


def spindle_or_coolant_on(stat: Any) -> bool:
    """Melde, ob Spindel oder Kühlmittel eingeschaltet sind."""
    return bool(stat.spindle[0]["direction"] or stat.flood or stat.mist)


def speeds(stat: Any) -> tuple[float, ...]:
    """Nenne die Geschwindigkeit jedes Gelenks in mm/s, ohne Vorzeichen."""
    return tuple(abs(joint["velocity"]) for joint in stat.joint[: stat.joints])


def path_speed(stat: Any) -> float:
    """Nenne die Geschwindigkeit auf der Bahn in mm/s.

    Wo zwei Wege ineinander übergehen, zählt LinuxCNC beide zusammen. Die Gelenke dagegen stehen
    in einer spitzen Ecke fast, obwohl beide Wege noch fahren.
    """
    return float(stat.current_vel)


def machine_document(
    linuxcnc: ModuleType,
    stat: Any,
    offsets: Offsets,
    *,
    tool: int,
    spindle_is_held_back: bool,
    spindle_switched_at: float | None,
) -> dict[str, object]:
    """Übersetze den Status in die Namen und Einheiten von ``status.schema.json``.

    ``offsets`` gelten für die nächste Bewegung. Nach einem Abbruch nennt LinuxCNC erst noch andere.
    ``tool`` steckt wirklich, und wird die Spindel zurückgehalten, dreht sie sich nicht: Im
    Probelauf stimmt beides nicht, so wie LinuxCNC es nennt.
    """
    spindle = stat.spindle[0]
    direction = "stopped" if spindle_is_held_back else _spindle_direction(spindle)
    machine = _coordinates(stat.actual_position)
    return {
        "machine_state": _power(linuxcnc, stat.task_state),
        "mode": _mode(linuxcnc, stat.task_mode),
        "position": {
            "machine": _by_axis(machine),
            "work": _by_axis(offsets.work_position(machine)),
            "dtg": _by_axis(_coordinates(stat.dtg)),
            "shifted": any(offsets.g92),
        },
        "commanded_position": _by_axis(commanded_position(stat)),
        "active_wcs": offsets.wcs,
        "tool_offset": _by_axis(offsets.tool),
        "tool": {
            "number": tool,
            "length_offset_active": not math.isclose(offsets.tool[2], 0.0, abs_tol=1e-9),
            "length_offset_mm": offsets.tool[2],
        },
        "overrides": {
            "feed": _percentage(stat.feedrate, 200.0),
            "rapid": _percentage(stat.rapidrate, 100.0),
            "spindle": _percentage(spindle["override"], 200.0),
        },
        "spindle": {
            "direction": direction,
            "rpm_set": 0.0 if direction == "stopped" else abs(float(spindle["speed"])),
            "rpm_word": speed_word(stat),
            "switched_at": spindle_switched_at,
        },
        # Ganz vorn steht kein Code, sondern die Zeilennummer.
        "active_gcodes": [g_code_name(code) for code in stat.gcodes[1:] if code != -1],
        "active_mcodes": [f"M{code}" for code in stat.mcodes[1:] if code != -1],
        "feed_rate_set": max(0.0, float(stat.settings[1])) * _unit_mm(stat),
    }


def _unit_mm(stat: Any) -> float:
    """Nenne die Einheit des Programms. LinuxCNC nennt den Vorschub so, wie er geschrieben steht."""
    # Ganz vorn steht die Zeilennummer.
    return 25.4 if _INCHES in stat.gcodes[1:] else 1.0


def tool_in_spindle(stat: Any) -> int:
    """Nenne das Werkzeug, mit dem LinuxCNC rechnet, 0 für eine leere Spindel."""
    return max(0, int(stat.tool_in_spindle))


def tools_in_use(stat: Any) -> ToolsInUse:
    """Lies die Werkzeugtabelle, mit der LinuxCNC rechnet. Sie steht im gemeinsamen Speicher."""
    entries = [
        ToolData(entry.id, entry.zoffset, entry.diameter, entry.xoffset, entry.yoffset)
        for entry in stat.tool_table
    ]
    # Der erste Eintrag ist das Werkzeug in der Spindel. Freie Plätze haben die Nummer -1.
    spindle = entries[0] if entries and entries[0].number > 0 else None
    return ToolsInUse(tuple(tool for tool in entries[1:] if tool.number > 0), spindle)


def commanded_position(stat: Any) -> tuple[float, float, float]:
    """Nenne die Sollposition der Achsen. Sie steht wirklich still, wenn die Maschine steht."""
    return _coordinates(stat.position)


def _interpreter(
    linuxcnc: ModuleType, state: int
) -> Literal["idle", "reading", "paused", "waiting"]:
    if state == linuxcnc.INTERP_IDLE:
        return "idle"
    if state == linuxcnc.INTERP_PAUSED:
        return "paused"
    # Alles Unbekannte gilt als „noch nicht fertig".
    return "waiting" if state == linuxcnc.INTERP_WAITING else "reading"


def _power(linuxcnc: ModuleType, task_state: int) -> MachinePowerState:
    if task_state == linuxcnc.STATE_ESTOP:
        return "estop"
    return "on" if task_state == linuxcnc.STATE_ON else "off"


def _mode(linuxcnc: ModuleType, task_mode: int) -> MachineMode:
    if task_mode == linuxcnc.MODE_AUTO:
        return "auto"
    return "mdi" if task_mode == linuxcnc.MODE_MDI else "manual"


def _spindle_direction(spindle: Mapping[str, Any]) -> str:
    # SAFETY: Not by „enabled“, that only means that there is a speed. After every abort LinuxCNC
    # repeats the last one, and a spindle at rest looked as if it were running (B-207).
    if not spindle["direction"] or math.isclose(spindle["speed"], 0.0, abs_tol=1e-9):
        return "stopped"
    return "ccw" if spindle["direction"] < 0 else "cw"


def g_code_name(code: int) -> str:
    """Übersetze die Zählung in Zehnteln: 540 ist G54, 591 ist G59.1."""
    whole, tenth = divmod(code, 10)
    return f"G{whole}.{tenth}" if tenth else f"G{whole}"


def _percentage(factor: float, maximum: float) -> float:
    return min(max(float(factor) * 100.0, 0.0), maximum)


def _coordinates(values: Sequence[float]) -> tuple[float, float, float]:
    return float(values[0]), float(values[1]), float(values[2])


def _by_axis(values: Sequence[float]) -> dict[str, float]:
    return dict(zip(AXES, values, strict=True))


def limits_of(stat: Any, joint: int) -> tuple[bool, bool]:
    """Melde, ob der untere und der obere Endschalter dieses Gelenks ausgelöst ist."""
    now = stat.joint[joint]
    return bool(now["min_hard_limit"]), bool(now["max_hard_limit"])


def axes_on_a_limit(stat: Any) -> tuple[AxisName, ...]:
    """Nenne die Achsen, von denen ein Endschalter ausgelöst ist."""
    return tuple(axis for joint, axis in enumerate(AXES) if any(limits_of(stat, joint)))


def tripped_limits(stat: Any) -> int:
    """Zähle die ausgelösten Endschalter aller Achsen. Hängen mehrere an einem Eingang, sind es
    mehrere, auch wenn nur eine Achse darauf steht."""
    return sum(sum(limits_of(stat, joint)) for joint in range(len(AXES)))


def moves_joints(linuxcnc: ModuleType, stat: Any) -> bool:
    """Melde, ob LinuxCNC im Gelenkbetrieb ist, und nicht in Achsen oder auf einer Bahn."""
    return bool(stat.motion_mode == linuxcnc.TRAJ_MODE_FREE)


def looks_past_limits(stat: Any) -> bool:
    """Melde, ob LinuxCNC gerade über ausgelöste Endschalter hinwegsieht."""
    return bool(stat.joint[0]["override_limits"])
