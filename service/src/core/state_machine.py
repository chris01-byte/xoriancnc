"""Verbindliche Zustandsmaschine für XorianCNC-Kommandos.

Die Regeln in diesem Modul werden vor jeder Maschinenaktion geprüft. Sie
kennen weder WebSocket- noch LinuxCNC-Details und bleiben dadurch direkt gegen
die dokumentierte Zustandsmatrix testbar.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

AxisName = Literal["x", "y", "z"]
MachineMode = Literal["manual", "auto", "mdi"]
MachinePowerState = Literal["estop", "off", "on"]
ProgramState = Literal["none", "loaded", "running", "paused", "tool_change"]
RejectionReason = Literal[
    "estop_active",
    "not_enabled",
    "not_homed",
    "wrong_mode",
    "busy",
    "limit_violation",
    "program_not_loaded",
    "wrong_program_state",
    "invalid_params",
    "not_found",
    "not_available",
    "control_starting",
    "control_failed",
    "internal_error",
]
ControlState = Literal["starting", "connected", "failed"]
UnavailableFunction = Literal["dry_run", "probe"]

AXES: tuple[AxisName, ...] = ("x", "y", "z")

# SAFETY: The dry run moves Z to full depth, probing can search in the wrong direction and
# cannot be aborted (findings B-01 to B-06, audit/2026-12-23). Both stay locked until
# LP-12 and LP-11 have replaced them. Never unlock them by configuration.
UNAVAILABLE_FUNCTIONS: tuple[UnavailableFunction, ...] = ("dry_run", "probe")

# Nur was der Service allein beantwortet, geht auch ohne bereite Steuerung.
ACTIONS_WITHOUT_CONTROL = frozenset({"tool.table.get"})


# SAFETY: Allowed in every state, so they never depend on being able to read the state (B-13).
STOPPING_ACTIONS = frozenset({"machine.disable", "program.stop", "jog.stop", "probe.abort"})


@dataclass(frozen=True)
class MachineState:
    """Der für die Zulässigkeitsentscheidung relevante Maschinenzustand."""

    machine_state: MachinePowerState
    mode: MachineMode
    homed: Mapping[str, bool]
    busy: bool
    position: Mapping[str, float]
    program_state: ProgramState = "none"

    @property
    def enabled(self) -> bool:
        """Melde, ob die Antriebe eingeschaltet sind."""
        return self.machine_state == "on"

    @property
    def estop_active(self) -> bool:
        """Melde, ob der (gespiegelte) Not-Aus aktiv ist."""
        return self.machine_state == "estop"

    @property
    def all_homed(self) -> bool:
        """Melde, ob alle vom v1-Vertrag beschriebenen Achsen referenziert sind."""
        return all(bool(self.homed.get(axis)) for axis in AXES)


@dataclass(frozen=True)
class CommandRule:
    """Eine deklarative Berechtigungsregel für eine Kommandoaktion."""

    allows_estop: bool = False
    requires_enabled: bool = False
    requires_homed: bool = False
    allowed_modes: frozenset[MachineMode] | None = None
    requires_idle: bool = False
    allowed_program_states: frozenset[ProgramState] | None = None


COMMAND_RULES: dict[str, CommandRule] = {
    # machine.enable is the controlled simulator transition from software E-stop to on.
    "machine.enable": CommandRule(allows_estop=True),
    # SAFETY: disabling and stopping jog are deliberately allowed in every state.
    "machine.disable": CommandRule(allows_estop=True),
    # Service may safely switch from idle MDI back to manual for motion commands.
    "axis.home": CommandRule(
        requires_enabled=True,
        allowed_modes=frozenset({"manual", "mdi"}),
        requires_idle=True,
    ),
    "jog.start": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"manual", "mdi"}),
        requires_idle=True,
    ),
    "jog.stop": CommandRule(allows_estop=True),
    "jog.increment": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"manual", "mdi"}),
        requires_idle=True,
    ),
    # MDI commands safely switch from manual to MDI only while the interpreter is idle.
    "wcs.set_active": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"manual", "mdi"}),
        requires_idle=True,
    ),
    "wcs.zero_axis": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"manual", "mdi"}),
        requires_idle=True,
    ),
    "mdi.execute": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"manual", "mdi"}),
        requires_idle=True,
    ),
    # Overrides are useful while a program runs and do not move an axis themselves.
    "override.set": CommandRule(requires_enabled=True),
    # Opening a stored program must never interrupt a running interpreter.
    "program.load": CommandRule(allows_estop=True, requires_idle=True),
    "program.start": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"manual", "mdi"}),
        requires_idle=True,
        allowed_program_states=frozenset({"loaded"}),
    ),
    "program.pause": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"auto"}),
        allowed_program_states=frozenset({"running"}),
    ),
    "program.resume": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"auto"}),
        allowed_program_states=frozenset({"paused"}),
    ),
    # SAFETY: Program abort remains available independently of machine state.
    "program.stop": CommandRule(allows_estop=True),
    "program.set_single_block": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"manual", "mdi"}),
        requires_idle=True,
        allowed_program_states=frozenset({"loaded"}),
    ),
    # Tool data is service-owned and can be inspected even while the machine is off.
    "tool.table.get": CommandRule(allows_estop=True),
    # Replacing the source table must never race a running interpreter.
    "tool.table.update": CommandRule(allows_estop=True, requires_idle=True),
    # SAFETY: Only the waiting M6 path may release LinuxCNC's tool-change handshake.
    "event.ack": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"auto", "mdi"}),
        allowed_program_states=frozenset({"tool_change"}),
    ),
    # SAFETY: Probe motion is allowed only under the same hard preconditions as jogging.
    "probe.edge": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"manual", "mdi"}),
        requires_idle=True,
    ),
    "probe.corner": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"manual", "mdi"}),
        requires_idle=True,
    ),
    "probe.bore": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"manual", "mdi"}),
        requires_idle=True,
    ),
    "probe.tool_length": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"manual", "mdi"}),
        requires_idle=True,
    ),
    "probe.apply": CommandRule(
        requires_enabled=True,
        requires_homed=True,
        allowed_modes=frozenset({"manual", "mdi"}),
        requires_idle=True,
    ),
    # SAFETY: A probe abort remains reachable even if a preceding probe changed state.
    "probe.abort": CommandRule(allows_estop=True),
}


def check_availability(action: str, params: Mapping[str, object]) -> RejectionReason | None:
    """Lehne Kommandos gesperrter Funktionen unabhängig vom Maschinenzustand ab."""
    function: UnavailableFunction | None = None
    if action == "program.start" and params.get("dry_run") is True:
        function = "dry_run"
    elif action.startswith("probe.") and action != "probe.abort":
        function = "probe"
    return "not_available" if function in UNAVAILABLE_FUNCTIONS else None


def check_control(action: str, control: ControlState) -> RejectionReason | None:
    """Lehne jedes Kommando an die Maschine ab, solange die Steuerung nicht bereit ist.

    Das gilt auch für Stopp und Ausschalten: Sie hätten keine Wirkung, und der Bediener muss das
    erfahren. Angehalten hat dann schon die Freigabekette (ADR-0024).
    """
    # SAFETY: Never report a command as accepted that LinuxCNC cannot receive (B-09).
    if control == "connected" or action in ACTIONS_WITHOUT_CONTROL:
        return None
    return "control_starting" if control == "starting" else "control_failed"


def check_restart(control: ControlState) -> RejectionReason | None:
    """Erlaube ``control.restart`` nur nach einem Ausfall."""
    # SAFETY: Restarting a running control would drop the references of a possibly moving machine.
    if control == "failed":
        return None
    return "busy" if control == "starting" else "wrong_mode"


def check_command(action: str, state: MachineState) -> RejectionReason | None:
    """Prüfe ``action`` gegen ``state`` und gib sonst den Ablehnungsgrund zurück.

    Die Reihenfolge ist absichtlich stabil und in
    ``docs/service/zustandsmaschine.md`` dokumentiert. Damit erhält ein
    Client bei mehreren gleichzeitig verletzten Vorbedingungen immer dieselbe
    maschinenlesbare Antwort.
    """
    rule = COMMAND_RULES.get(action)
    if rule is None:
        return "not_found"
    if state.estop_active and not rule.allows_estop:
        return "estop_active"
    if rule.requires_enabled and not state.enabled:
        return "not_enabled"
    if rule.requires_idle and state.busy:
        return "busy"
    if rule.requires_homed and not state.all_homed:
        return "not_homed"
    if rule.allowed_modes is not None and state.mode not in rule.allowed_modes:
        return "wrong_mode"
    if (
        rule.allowed_program_states is not None
        and state.program_state not in rule.allowed_program_states
    ):
        if state.program_state == "none":
            return "program_not_loaded"
        return "wrong_program_state"
    return None
