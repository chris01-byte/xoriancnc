"""Verbindliche Regeln: Welches Kommando ist bei welcher Tätigkeit erlaubt? (ADR-0025)

Der Maschinenprozess prüft damit jedes Kommando gegen den aktuellen Zustand, der Service vorab
gegen den letzten Status. Das Modul kennt weder WebSocket noch LinuxCNC und lädt nichts nach.
Beschrieben sind die Regeln in ``docs/service/zustandsmaschine.md``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

AxisName = Literal["x", "y", "z"]
MachineMode = Literal["manual", "auto", "mdi"]
MachinePowerState = Literal["estop", "off", "on"]
ProgramState = Literal["none", "loaded", "active", "finished", "aborted", "failed"]
ProgramOutcome = Literal["finished", "aborted", "failed"]
RunMode = Literal["normal", "z_locked", "safe_approach"]
"""Wie ein Programm läuft: von hier aus, als Probelauf oder mit „Sicher anfahren“ (ADR-0032)."""
Activity = Literal[
    "starting",
    "failed",
    "estop",
    "off",
    "tool_change",
    "homing",
    "probing",
    "jogging",
    "setup",
    "program_paused",
    "program",
    "moving",
    "idle",
]
RejectionReason = Literal[
    "estop_active",
    "not_enabled",
    "not_homed",
    "wrong_mode",
    "busy",
    "limit_violation",
    "program_not_loaded",
    "wrong_program_state",
    "jog_ended",
    "not_executed",
    "check_outdated",
    "start_blocked",
    "confirmation_required",
    "invalid_params",
    "not_found",
    "wrong_tool",
    "table_outdated",
    "not_available",
    "control_starting",
    "control_failed",
    "internal_error",
]
ControlState = Literal["starting", "connected", "failed"]

AXES: tuple[AxisName, ...] = ("x", "y", "z")
# In der Reihenfolge, in der LinuxCNC sie ab 1 zählt.
COORDINATE_SYSTEMS = ("g54", "g55", "g56", "g57", "g58", "g59", "g59.1", "g59.2", "g59.3")

# SAFETY: Preview and program both begin like this. Otherwise inches or G91, left over from a typed
# line or a stopped program, would move the axes somewhere else than the preview shows (B-67).
# G43 is not among them: Without its length the tool would go too deep. The preview shows the path
# of its tip in either case.
# G64 without P would let LinuxCNC cut every corner as far as it likes, 1.5 mm at 3000 mm/min. The
# preview shows sharp ones. Q0: With a tolerance here it also replaces whole arcs by straight moves.
PROGRAM_START_CODES = "G8 G17 G21 G40 G64 P0.05 Q0 G80 G90 G91.1 G94 G97 G98"
# LinuxCNC überspringt Sätze mit einem Schrägstrich am Anfang, die Vorschau ebenso.
SKIPS_OPTIONAL_BLOCKS = True

# SAFETY: Allowed in every state, so they never depend on being able to read the state (B-13).
STOPPING_ACTIONS = frozenset({"machine.disable", "program.stop", "jog.stop"})

# SAFETY: A status older than this says nothing about what the machine does now. Nothing may start
# because of it, and it does not count as "at rest".
OUTDATED_AFTER_SECONDS: Final = 2.0

# Was auch neben einem offenen Vorgang geht. Auch eine MDI-Zeile kann auf ein Werkzeug warten.
_ALONGSIDE = STOPPING_ACTIONS | {
    "override.set",
    "jog.renew",
    "tool_change.confirm",
    "setup.leave",
}
# SAFETY: The start of a program may first move the machine to where it begins. Whoever presses
# „Pause“ then wants her to stand (B-382).
_ALONGSIDE_A_START = _ALONGSIDE | {"program.pause", "program.resume", "program.set_single_block"}

_EVERY = frozenset(
    {
        "estop",
        "off",
        "tool_change",
        "homing",
        "probing",
        "jogging",
        "setup",
        "program_paused",
        "program",
        "moving",
        "idle",
    }
)
_POWERED = _EVERY - {"estop", "off"}
_IDLE = frozenset({"idle"})
# LinuxCNC öffnet Programme und Werkzeugtabellen auch ausgeschaltet. Dabei bewegt sich nichts.
_NOTHING_MOVES = frozenset({"idle", "off", "estop"})


@dataclass(frozen=True)
class MachineState:
    """Was für die Entscheidung über ein Kommando zählt."""

    activity: Activity
    homed: Mapping[str, bool]
    program_state: ProgramState = "none"
    occupied: bool = False
    """Ein Vorgang ist offen. Bei ausgeschalteter Maschine sagt das die Tätigkeit nicht."""
    starts_a_program: bool = False
    """Und zwar der Start eines Programms, vielleicht mit einer Fahrt zu seinem Anfang."""

    @property
    def all_homed(self) -> bool:
        """Melde, ob alle Achsen referenziert sind."""
        return all(bool(self.homed.get(axis)) for axis in AXES)


@dataclass(frozen=True)
class CommandRule:
    """Wann eine Aktion erlaubt ist."""

    allowed: frozenset[str]
    requires_homed: bool = False
    requires_program: bool = False


PROBING_ACTIONS: Final = (
    "probe.edge",
    "probe.surface",
    "probe.corner_outside",
    "probe.corner_inside",
    "probe.bore",
    "probe.tool_length",
    "probe.calibrate_length",
    "probe.calibrate_tip",
    "probe.calibrate_toolsetter",
)
"""Diese Kommandos beginnen einen Antastablauf (ADR-0031)."""
PROBE_ACTIONS: Final = (*PROBING_ACTIONS, "probe.apply")

COMMAND_RULES: dict[str, CommandRule] = {
    # SAFETY: Stopping needs no permission.
    "machine.disable": CommandRule(_EVERY),
    "program.stop": CommandRule(_EVERY),
    "jog.stop": CommandRule(_EVERY),
    "machine.enable": CommandRule(_EVERY),
    # SAFETY: First somewhere where Z does no harm without power, then off. Only an axis that knows
    # where she is can go there.
    "machine.park_and_disable": CommandRule(_IDLE, requires_homed=True),
    "axis.home": CommandRule(frozenset({"idle", "setup"})),
    # Solange ein Endschalter ausgelöst ist, lässt sich die Maschine nicht einschalten.
    "axis.leave_limit": CommandRule(frozenset({"off", "estop"})),
    "jog.start": CommandRule(frozenset({"idle", "jogging"}), requires_homed=True),
    "jog.renew": CommandRule(frozenset({"jogging"})),
    "jog.increment": CommandRule(_IDLE, requires_homed=True),
    # SAFETY: The only way to move an axis that has no reference, a millimetre at a time.
    "setup.enter": CommandRule(_IDLE),
    "setup.step": CommandRule(frozenset({"setup"})),
    "setup.leave": CommandRule(_EVERY),
    "spindle.try": CommandRule(_IDLE, requires_homed=True),
    "wcs.set_active": CommandRule(_IDLE, requires_homed=True),
    "wcs.zero_axis": CommandRule(_IDLE, requires_homed=True),
    "wcs.take_back": CommandRule(_IDLE, requires_homed=True),
    "position.measure_from_here": CommandRule(_IDLE, requires_homed=True),
    "mdi.execute": CommandRule(_IDLE, requires_homed=True),
    # Ein Override bewegt nichts von selbst und muss während eines Programms wirken.
    "override.set": CommandRule(_POWERED),
    "program.load": CommandRule(_NOTHING_MOVES),
    "program.set_single_block": CommandRule(frozenset({"idle", "program_paused"})),
    "program.check": CommandRule(_IDLE, requires_homed=True, requires_program=True),
    "program.forget_parts": CommandRule(_IDLE, requires_homed=True, requires_program=True),
    "program.start": CommandRule(_IDLE, requires_homed=True, requires_program=True),
    "program.pause": CommandRule(frozenset({"program"})),
    "program.resume": CommandRule(frozenset({"program_paused"})),
    # SAFETY: Only while LinuxCNC really waits for a tool.
    "tool_change.confirm": CommandRule(frozenset({"tool_change"})),
    "tool.table.update": CommandRule(_NOTHING_MOVES),
    "tool.set_in_spindle": CommandRule(_IDLE, requires_homed=True),
    # SAFETY: Both read where Z is. Before homing its numbers say nothing.
    "tool.length_reference.set": CommandRule(_IDLE, requires_homed=True),
    "tool.length_from_position": CommandRule(_IDLE, requires_homed=True),
    # SAFETY: Every one of them goes to absolute places. Before homing there are none.
    **dict.fromkeys(PROBE_ACTIONS, CommandRule(_IDLE, requires_homed=True)),
}

# SAFETY: Everything else can change where the axes are, the zero point, the tool or the program. A
# start check made before is worthless then. New commands belong here only on purpose.
KEEPS_THE_CHECK_VALID = frozenset(
    {
        "jog.stop",
        "jog.renew",
        "override.set",
        "program.set_single_block",
        "program.pause",
        "program.resume",
        "tool_change.confirm",
    }
)
# Diese beantwortet der Service allein. An der Maschine ändern sie nichts, eine Prüfung gilt weiter.
ANSWERED_BY_THE_SERVICE = frozenset(
    {
        "position.measure_from_here",
        "program.forget_parts",
        "tool.length_reference.set",
        "tool.length_from_position",
    }
)

_WITHOUT_MACHINE: Mapping[str, RejectionReason] = {
    "starting": "control_starting",
    "failed": "control_failed",
    "estop": "estop_active",
    "off": "not_enabled",
}
_BELONGS_TO_A_RUN = frozenset({"program.pause", "program.resume", "tool_change.confirm"})


def check_control(control: ControlState) -> RejectionReason | None:
    """Lehne jedes Kommando an die Maschine ab, solange die Steuerung nicht bereit ist.

    Das gilt auch für Stopp und Ausschalten: Sie hätten keine Wirkung, und der Bediener muss das
    erfahren. Angehalten hat dann schon die Freigabekette (ADR-0024).
    """
    # SAFETY: Never report a command as accepted that LinuxCNC cannot receive (B-09).
    return None if control == "connected" else _WITHOUT_MACHINE[control]


def check_restart(control: ControlState) -> RejectionReason | None:
    """Erlaube ``control.restart`` nur nach einem Ausfall."""
    # SAFETY: Restarting a running control would drop the references of a possibly moving machine.
    if control == "failed":
        return None
    return "busy" if control == "starting" else "wrong_mode"


def check_command(action: str, state: MachineState) -> RejectionReason | None:
    """Prüfe ``action`` gegen ``state`` und nenne sonst den Ablehnungsgrund.

    Die Reihenfolge ist fest, damit dieselbe Lage immer dieselbe Antwort ergibt.
    """
    rule = COMMAND_RULES.get(action)
    if rule is None:
        return "not_found"
    if state.activity not in rule.allowed:
        return _refusal(action, state.activity)
    alongside = _ALONGSIDE_A_START if state.starts_a_program else _ALONGSIDE
    if state.occupied and action not in alongside:
        return "busy"
    if rule.requires_homed and not state.all_homed:
        return "not_homed"
    if rule.requires_program and state.program_state == "none":
        return "program_not_loaded"
    return None


def _refusal(action: str, activity: Activity) -> RejectionReason:
    if activity in _WITHOUT_MACHINE:
        return _WITHOUT_MACHINE[activity]
    if action in _BELONGS_TO_A_RUN:
        return "wrong_program_state"
    if action in {"axis.leave_limit", "setup.step"}:
        return "wrong_mode"
    return "jog_ended" if action == "jog.renew" else "busy"
