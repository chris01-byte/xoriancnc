"""Kommandos zwischen API und Maschinenprozess.

Dieser Dienst löst auf, was der Maschinenprozess nicht wissen kann: Profilgrenzen, Werkzeugtabelle,
Ereignisse und, mit ``core.program_runner``, das Programm. Ob ein Kommando zulässig ist,
entscheidet der Maschinenprozess (ADR-0025). Vorab gilt hier dieselbe Regel mit dem letzten Status.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from concurrent.futures import Future
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Protocol, cast

from config.profile import MachineProfile, SwitchHoming
from core.configuration import LIMIT_MARGIN_MM
from core.errors import CommandRejectedError
from core.events import new_event, timestamp
from core.linuxcnc_messages import in_german
from core.machine.control import Answer, ControlFailure, ControlUnavailableError
from core.machine.offsets import Vector
from core.machine.probing import Kind
from core.machine_notes import LengthReference
from core.operation_log import FaultLog
from core.parameter_file import ParametersLostError
from core.preview.service import PreviewService
from core.probe_cycles import ProbeCycles, Result
from core.program_runner import ProgramMachine, ProgramRunner, without_own_delay
from core.program_store import ProgramStore, ProgramStoreError
from core.run_copy import RunCopies
from core.setup_commands import ACTIONS as SETUP_ACTIONS
from core.setup_commands import SetupCommands
from core.state_machine import (
    AXES,
    COORDINATE_SYSTEMS,
    PROBING_ACTIONS,
    STOPPING_ACTIONS,
    AxisName,
    ControlState,
    MachineState,
    RejectionReason,
    RunMode,
    check_command,
    check_control,
)
from core.status_fields import add_field
from core.texts import decimal_text, seconds_text
from core.tool_data import (
    ToolData,
    ToolsInUse,
    deviations,
    may_be_in,
    tool_documents,
)
from core.tool_table import (
    StagedToolTable,
    ToolDefinition,
    ToolTableError,
    ToolTableSnapshot,
    ToolTableStore,
)
from core.typed_line import act_of, obstacle_to
from core.zero_history import PLACES, Cause, Change, by_axis
from core.zero_points import Act, ZeroPoints, origin_number
from core.zeroed_with import NewLength, doubt_about_z, new_length

_LOGGER = logging.getLogger("xoriand.commands")

# Der Maschinenprozess hat für alles eine eigene, kürzere Frist. Diese hier ist nur ein Netz.
_ANSWER_TIMEOUT_SECONDS = 10.0
# Mehr nimmt auch die Werkzeugtabelle nicht an.
_LONGEST_TOOL_MM = 1000.0
_SAME_LENGTH_MM = 0.001


class MachineControl(ProgramMachine, Protocol):
    """Die Steuerung, so wie dieser Dienst sie braucht. Kennt kein LinuxCNC."""

    @property
    def control_state(self) -> ControlState:
        """Melde, ob die Steuerung startet, bereit oder ausgefallen ist."""

    @property
    def control_failure(self) -> ControlFailure | None:
        """Nenne die Ursache, wenn die Steuerung ausgefallen ist."""

    @property
    def tool_change(self) -> Mapping[str, int] | None:
        """Nenne die offene Anforderung eines Werkzeugs."""

    @property
    def machine(self) -> Mapping[str, object] | None:
        """Liefere, was der Maschinenprozess zuletzt über LinuxCNC sagte, ``None`` ohne ihn."""

    @property
    def run_copies(self) -> RunCopies:
        """Der Platz für Laufkopien."""

    def request(
        self, name: str, params: Mapping[str, object], sent_at: float | None = None
    ) -> Future[Answer]:
        """Schicke dem Maschinenprozess ein Kommando, ohne auf die Antwort zu warten.

        Ab ``sent_at`` zählt, ob es zu spät kommt. Ohne Angabe ist das jetzt.
        """

    def read_state(self) -> MachineState:
        """Liefere, was für die Zulässigkeit eines Kommandos zählt."""

    def position(self) -> Mapping[AxisName, float]:
        """Liefere die letzte Maschinenposition."""

    def snapshot(self) -> dict[str, object]:
        """Liefere den Status der Maschine ohne die Felder, die dieser Dienst ergänzt."""

    @property
    def tools(self) -> ToolsInUse:
        """Nenne die Werkzeuge, mit denen LinuxCNC rechnet."""

    @property
    def tools_in_linuxcnc(self) -> ToolsInUse | None:
        """Nenne die Werkzeuge, die LinuxCNC gemeldet hat, ``None``, solange es keines tat."""

    @property
    def zero_problem(self) -> str | None:
        """Sage, warum sich Nullpunkte gerade nicht festhalten lassen."""

    def save_notes(self) -> str | None:
        """Sichere die Notizen sofort und nenne, was dagegen spricht. Kann auf die Platte warten."""

    def write_tool_file(self, content: bytes) -> bytes:
        """Ersetze die Datei, aus der LinuxCNC die Tabelle lädt. Zurück kommt ihr alter Inhalt."""

    def drain_events(self) -> list[dict[str, object]]:
        """Liefere Ausfälle und Meldungen des Maschinenprozesses genau einmal."""

    def drain_telemetry_events(self) -> list[dict[str, object]]:
        """Liefere einmalige, nicht bewegungsrelevante Telemetrieereignisse."""


@dataclass(frozen=True)
class _PendingToolChange:
    """Offene Bestätigung zu genau einer Anforderung von LinuxCNC."""

    request: int
    number: int
    tool: ToolDefinition | None
    """``None`` bei T0: Die Spindel soll leer werden."""
    event_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    since: str = field(default_factory=timestamp)

    def as_document(self, *, spindle_at_rest: bool | None) -> dict[str, object]:
        """Liefere die Form aus ``status.schema.json``."""
        return {
            "event_id": self.event_id,
            "kind": "tool_change",
            "tool": self.tool.as_document() if self.tool else {"tool": self.number},
            "since": self.since,
            "spindle_at_rest": spindle_at_rest,
        }


class _InvalidCommandParametersError(ValueError):
    """Signalisiert eine defensive Parameterablehnung nach Schema-Validierung."""


class MachineCommandService:
    """Nimmt API-Kommandos an und ergänzt Status und Ereignisse der Steuerung."""

    def __init__(
        self,
        control: MachineControl,
        profile: MachineProfile,
        program_store: ProgramStore,
        previews: PreviewService,
        tool_table_store: ToolTableStore | None = None,
    ) -> None:
        self._control = control
        self._profile = profile
        self._tool_table_store = tool_table_store
        self._replacing_tool_table = asyncio.Lock()
        self._setting = asyncio.Lock()
        self.setup = SetupCommands(control, profile, self._send, self._limit_reason)
        self.programs = ProgramRunner(
            control,
            profile,
            program_store,
            control.run_copies,
            previews,
            self._send,
            lambda: self.setup.proofs.missing_for_programs,
        )
        self._probing = ProbeCycles(control, profile)
        self._running_program: tuple[str, object] | None = None
        """Name und Laufart."""
        self._pending_tool_change: _PendingToolChange | None = None
        self._refused_tool_request: int | None = None
        self._measured_from: Vector | None = None
        """Von dieser Stelle aus misst gerade jemand eine Strecke, in Maschinenkoordinaten."""
        self._events: deque[dict[str, object]] = deque()
        self._faults = FaultLog(_LOGGER)

    # ---- Kommandos ---------------------------------------------------------------------------

    async def execute(
        self, command: Mapping[str, object], client_id: str, arrived_at: float | None = None
    ) -> dict[str, object]:
        """Prüfe ein bereits schema-valides Kommando und liefere seine Antwort.

        ``arrived_at`` ist der früheste Zeitpunkt, zu dem es angekommen sein kann, siehe
        ``api.loop_lag``.
        """
        try:
            command_id = _command_id(command)
            action = _action(command)
            params = _params(command)
        except _InvalidCommandParametersError:
            return _rejected(_fallback_command_id(command), "invalid_params")
        try:
            data = await self._execute(action, params, client_id, arrived_at)
        except CommandRejectedError as error:
            if error.reason in {"control_failed", "control_starting"}:
                return control_rejection(command_id, error.reason, self._control.control_failure)
            if error.message is not None:
                return rejected_response(command_id, error.reason, error.message)
            return _rejected(command_id, error.reason)
        except ProgramStoreError as error:
            return rejected_response(command_id, error.reason, str(error))
        except FileNotFoundError:
            return _rejected(command_id, "not_found")
        except _InvalidCommandParametersError:
            return _rejected(command_id, "invalid_params")
        except ControlUnavailableError:
            # Die Steuerung ist zwischen Prüfung und Ausführung ausgefallen.
            return control_rejection(command_id, "control_failed", self._control.control_failure)
        except ParametersLostError as error:
            return rejected_response(command_id, "internal_error", str(error))
        except Exception:
            _LOGGER.exception("%s ist gescheitert.", action)
            return _rejected(command_id, "internal_error")
        return accepted_response(command_id, data)

    async def _execute(
        self,
        action: str,
        params: Mapping[str, object],
        client_id: str,
        arrived_at: float | None,
    ) -> Mapping[str, object] | None:
        if action == "tool.table.get":
            return self._tool_table_document()
        if action == "wcs.history.get":
            changes = self._control.zero_history.as_document()
            return {"changes": changes, "problem": self._control.zero_problem}
        if action.startswith("commissioning."):
            what = action.removeprefix("commissioning.")
            return self.setup.commission(what, params, client_id)
        if action == "program.check":
            mode = cast(RunMode, params["mode"])
            return await self.programs.check(self._control.basis(), self._stored_tools(), mode)
        if action in STOPPING_ACTIONS:
            # SAFETY: Stopping asks for no state. It only fails if nobody can receive it.
            _raise_if(check_control(self._control.control_state))
            if action == "jog.stop":
                await self._send(action, {"axis": _axis(params)})
            else:
                await self._send(
                    "machine.disable" if action == "machine.disable" else "program.stop"
                )
            return None
        _raise_if(check_command(action, self._control.read_state()))
        return await self._dispatch(action, params, client_id, arrived_at)

    async def _dispatch(
        self,
        action: str,
        params: Mapping[str, object],
        client_id: str,
        arrived_at: float | None,
    ) -> Mapping[str, object] | None:
        if action in SETUP_ACTIONS:
            await self.setup.execute(action, params, client_id, arrived_at)
        elif action == "axis.home":
            await self._home(params, client_id, arrived_at)
        elif action == "jog.start":
            axis, direction, velocity = _jog_start_parameters(params)
            _raise_if(self._limit_reason(axis, direction, velocity))
            await self._send(action, {**params, "owner": client_id}, arrived_at)
        elif action == "jog.renew":
            axis = _axis(params)
            await self._send(action, {"axis": axis, "owner": client_id}, arrived_at)
        elif action == "jog.increment":
            axis, direction, distance, velocity = _jog_increment_parameters(params)
            _raise_if(self._limit_reason(axis, direction, velocity, distance))
            await self._send(action, params, arrived_at)
        elif action == "wcs.set_active":
            await self._operator_sets(arrived_at, partial(_choosing, params))
        elif action == "wcs.zero_axis":
            await self._operator_sets(arrived_at, partial(_zeroing, params))
        elif action == "wcs.take_back":
            await self._operator_sets(arrived_at, partial(self._taking_back, params))
        elif action == "mdi.execute":
            line, basis = str(params["line"]), self._control.basis()
            loaded, probe = self.programs.copy, self._profile.probe
            number = None if probe is None else probe.tool
            notes, is_real = self._control.notes.now, self._profile.has_card
            maybe_in = () if basis.tool_told else notes.maybe_in(number, is_real=is_real)
            is_in = may_be_in(number, basis.start.tool, basis.aborted_change, maybe_in)
            obstacle = obstacle_to(
                line,
                self._profile.spindle,
                basis.rpm_word,
                b"" if loaded is None else loaded.content,
                number,
                holds_the_probe=is_in,
            )
            if obstacle is not None:
                raise CommandRejectedError("not_available", obstacle)
            await self._operator_sets(arrived_at, partial(_typing, line))
        elif action == "program.load":
            await self.programs.load(_program_name(params), arrived_at)
        elif action == "program.forget_parts":
            async with self._alone():  # Ein Start hält gerade fest, was dort steht.
                parts = cast(list[Mapping[str, str | None]], params["parts"])
                names = [(part["program"], str(part["wcs"])) for part in parts]
                self.programs.forget_parts(str(params["check_id"]), names)
        elif action == "program.start":
            async with self._alone():
                await self.programs.start(params, arrived_at)
        elif action == "tool.table.update":
            return await self._replace_tool_table(params, arrived_at)
        elif action == "tool.set_in_spindle":
            await self._name_tool(_tool_number(params), arrived_at)
        elif action == "position.measure_from_here":
            return self._measure_from_here()
        elif action == "tool.length_reference.set":
            await self._set_length_reference(_tool_number(params))
        elif action == "tool.length_from_position":
            return self._length_from_position()
        elif action == "tool_change.confirm":
            await self._confirm_tool(_event_id(params), _tool_number(params), arrived_at)
        elif action in PROBING_ACTIONS:
            await self._probe(cast(Kind, action.removeprefix("probe.")), params, arrived_at)
        elif action == "probe.apply":
            await self._operator_sets(arrived_at, partial(self._applying, params))
        else:
            await self._send(action, params, arrived_at)
        return None

    async def _operator_sets(
        self, sent_at: float | None, plan: Callable[[ZeroPoints], _Setting]
    ) -> None:
        """Führe etwas aus, womit der Bediener Nullpunkte setzt, und halte fest, was er setzt.

        SAFETY: Before it happens. Afterwards nobody could tell what a program had left behind. So
        the state is looked at once more, in the very status that names the zero points.
        """
        async with self._alone():
            basis, memory = self._control.basis(), self._control.zero_points
            history = self._control.zero_history
            setting = plan(basis.zero)
            _raise_if(check_command(setting.name, basis.state))
            memory.begins(setting.act, basis.zero, basis.wrong_axes, basis.finished_command)
            history.begins(setting.cause)
            try:
                answer = await self._send(setting.name, setting.params, sent_at)
            except CommandRejectedError as error:
                if error.begun:
                    memory.failed()
                else:
                    memory.refused()
                    history.refused()
                raise
            if setting.act.is_typed:
                memory.accepted(answer.id)
                return
            memory.done()
            if setting.name == "wcs.zero_axis":
                params = setting.params
                self.programs.touches(
                    str(params["wcs"]),
                    cast(AxisName, params["axis"]),
                    float(cast(float, params["position_mm"])),
                )
            if setting.takes_back is not None:
                self.programs.touched_by_mistake(setting.takes_back)
            if setting.applies is not None:
                result = setting.applies
                contacts = [(contact.axis, contact.at) for contact in result.contacts]
                self.programs.probed(str(setting.params["wcs"]), result.order.tool, contacts)

    def _taking_back(self, params: Mapping[str, object], now: ZeroPoints) -> _Setting:
        """Er nimmt eine Änderung aus dem Verlauf zurück.

        SAFETY: Only while everything it has set still holds. Otherwise a zero point that somebody
        has set since then would be gone.
        """
        history = self._control.zero_history
        change = history.find(cast(int, params["change"]))
        if change is None:
            text = "Diese Änderung steht nicht mehr im Verlauf."
            raise CommandRejectedError("not_found", text)
        if not history.can_be_taken_back(change, now):
            text = (
                "Zurücknehmen geht nur, solange noch gilt, was die Änderung gesetzt hat. Bitte im "
                "Verlauf nachsehen, was danach kam."
                if not change.still_holds(now)
                else "Seit dieser Änderung sind im Profil Achsen geändert. Dieselben Zahlen meinen "
                "jetzt eine andere Stelle. Bitte neu nullen."
            )
            raise CommandRejectedError("not_available", text)
        # Was er kennt, ändert das nicht: Danach gilt entweder wieder genau das, oder der Vergleich
        # findet einen Unterschied, und der nächste Start fragt.
        nothing = Act(now.system)
        values = by_axis(change.taken_back(now))
        order = {"place": change.place, "values": values}
        return _Setting("wcs.take_back", order, nothing, Cause("taken_back"), change)

    @asynccontextmanager
    async def _alone(self) -> AsyncIterator[None]:
        """Lehne ein zweites Kommando dieser Art ab, bis das erste beantwortet ist.

        SAFETY: Two devices can send at the same moment. Which of the two has set what, the numbers
        in LinuxCNC would not tell. The machine process refuses the second one anyway.
        """
        if self._setting.locked():
            raise CommandRejectedError("busy")
        async with self._setting:
            yield

    async def _send(
        self,
        name: str,
        params: Mapping[str, object] | None = None,
        sent_at: float | None = None,
    ) -> Answer:
        """Gib ein Kommando weiter und kehre zurück, sobald der Maschinenprozess geantwortet hat."""
        answer = asyncio.wrap_future(self._control.request(name, params or {}, sent_at))
        try:
            result = await asyncio.wait_for(answer, _ANSWER_TIMEOUT_SECONDS)
        except TimeoutError as error:
            raise ControlUnavailableError("Der Maschinenprozess hat nicht geantwortet.") from error
        if result.reason is not None:
            raise CommandRejectedError(result.reason, result.message, begun=result.begun)
        return result

    async def _home(
        self, params: Mapping[str, object], client_id: str, sent_at: float | None
    ) -> None:
        """Beginne eine Referenzfahrt, sofern jede Achse dorthin fährt, wo sie jemand erwartet."""
        moving = _home_target(params)
        self.setup.proofs.require_for_homing(moving)
        confirmed = cast(Sequence[str], params.get("on_switch", ()))
        at_mark = cast(Sequence[str], params.get("at_mark", ()))
        io = cast(Mapping[str, object] | None, self._control.snapshot().get("io"))
        if io is None:
            text = "Ob ein Referenzschalter schon ausgelöst ist, lässt sich gerade nicht lesen."
            raise CommandRejectedError("internal_error", text)
        switches = cast(Mapping[AxisName, Mapping[str, bool | None]], io["limits"])
        for axis in moving:
            if not isinstance(self._profile.axes[axis].homing, SwitchHoming):
                if axis not in at_mark:
                    # SAFETY: LinuxCNC takes her for referenced wherever she stands. Every limit and
                    # every zero point would be off by the distance to her mark.
                    text = (
                        f"Achse {axis.upper()} referenziert von Hand. Steht sie an ihrer Marke? "
                        "Erst dann stimmen Verfahrweg und Nullpunkte."
                    )
                    raise CommandRejectedError("confirmation_required", text)
                continue
            is_tripped = switches[axis]["home"]
            if is_tripped and axis not in confirmed:
                # SAFETY: LinuxCNC first drives away from a switch that is already tripped, against
                # the direction in the profile. In the trial Z went down 240 mm instead of up. The
                # machine process watches the same for switches that trip only later.
                text = (
                    f"Der Referenzschalter der Achse {axis.upper()} ist schon ausgelöst. Sie führe "
                    "zuerst von ihm weg. Bitte nachsehen, ob sie wirklich darauf steht."
                )
                raise CommandRejectedError("confirmation_required", text)
            if axis in confirmed and not is_tripped:
                # SAFETY: She stands on it, and it reports nothing. So it is broken, and she would
                # go on into her end stop.
                text = (
                    f"Achse {axis.upper()} soll auf ihrem Referenzschalter stehen, er ist aber "
                    "nicht ausgelöst. Bitte Schalter und Kabel prüfen."
                )
                raise CommandRejectedError("confirmation_required", text)
        self._refuse_to_push(moving, cast(Sequence[str], params.get("untouched", ())))
        confirmed_here = {"at_mark", "untouched"}
        wanted = {name: value for name, value in params.items() if name not in confirmed_here}
        await self._send("axis.home", {**wanted, "owner": client_id}, sent_at)
        if "z" in moving and self._homes_z_by_hand:
            # SAFETY: Nobody stops twice at exactly the same mark. Half a millimetre beside it would
            # be in every length measured from now on.
            self._control.notes.change(length_reference=None, toolsetter_reference=None)

    def _refuse_to_push(self, moving: Collection[AxisName], untouched: Collection[str]) -> None:
        """Lehne ab, solange eine dieser Achsen etwas weiter gegen Taster oder Messtaster drückte.

        SAFETY: LinuxCNC ends homing only where a contact begins. Its first try stopped beside the
        part, the second one drove the probe 45 mm on along it (B-378). So Z goes up first. Or
        somebody has seen that it touches nothing, for its cable may be torn.
        """
        homing = {
            axis: how
            for axis in moving
            if isinstance(how := self._profile.axes[axis].homing, SwitchHoming)
        }
        z = homing.pop("z", None)
        goes_up_first = z is not None and z.direction == "plus"
        if goes_up_first and all(z.sequence < other.sequence for other in homing.values()):
            return
        if z is None and not homing:
            return
        probing = cast(Mapping[str, Any] | None, self._control.snapshot().get("probing"))
        if probing is None:
            text = "Ob der Taster etwas berührt, lässt sich gerade nicht lesen."
            raise CommandRejectedError("internal_error", text)
        toolsetter = probing["toolsetter"]
        tripped = {
            # Liegt er im Schrank, zählt er nicht.
            "probe": probing["touching"] == "probe",
            "toolsetter": toolsetter is not None and bool(toolsetter["tripped"]),
        }
        for name, called in (("probe", "Der Taster"), ("toolsetter", "Der Messtaster")):
            if not tripped[name] or name in untouched:
                continue
            by_itself = isinstance(how := self._profile.axes["z"].homing, SwitchHoming)
            way_out = (
                "zuerst Z allein referenzieren, das fährt nach oben"
                if by_itself and how.direction == "plus"
                else "Z zuerst von Hand nach oben drehen, bis er frei ist"
            )
            text = (
                f"{called} ist ausgelöst. Berührt er etwas, hält davor nichts mehr an. Bitte "
                f"{way_out}. Berührt er nichts, ist wohl sein Kabel ab, und jemand muss das "
                "bestätigen."
            )
            raise CommandRejectedError("confirmation_required", text)

    @property
    def _homes_z_by_hand(self) -> bool:
        return not isinstance(self._profile.axes["z"].homing, SwitchHoming)

    @property
    def is_saving_tools(self) -> bool:
        """Melde, ob gerade eine neue Werkzeugtabelle zu LinuxCNC und auf die Platte geht."""
        return self._replacing_tool_table.locked()

    async def _replace_tool_table(
        self, params: Mapping[str, object], sent_at: float | None
    ) -> Mapping[str, object]:
        """Ersetze die Tabelle in LinuxCNC und auf der Platte, oder nirgends."""
        if self._replacing_tool_table.locked():
            # SAFETY: Both would write the one file LinuxCNC reads. The refused table could win.
            raise CommandRejectedError("busy")
        async with self._replacing_tool_table:
            began_at = time.monotonic()
            store = self._required_tool_table_store()
            if params.get("based_on") != self._tool_table_checksum():
                # SAFETY: Somebody at a second screen has corrected a length, or a program has
                # measured one. The whole table replaces it, and he would not even see it (B-95).
                raise CommandRejectedError("table_outdated")
            candidate = _checked_tool_table(store, params.get("tools"))
            self._refuse_to_forget_measures(candidate)
            try:
                # SAFETY: On the disk first, but not in force yet. If there is no room for the
                # table, LinuxCNC never gets it.
                staged = await asyncio.to_thread(store.stage, candidate)
                try:
                    sent_at = without_own_delay(sent_at, began_at)
                    await self._put_tools_in_force(candidate, staged, sent_at)
                finally:
                    await asyncio.to_thread(staged.discard)
            except ToolTableError as error:
                raise CommandRejectedError("internal_error", str(error)) from error
            self._observe_tools()
        return self._tool_table_document()

    def _refuse_to_forget_measures(self, wanted: ToolTableSnapshot) -> None:
        """Lehne eine Tabelle ab, mit der nebenbei verschwände, was LinuxCNC anders hat.

        SAFETY: A program had measured T2, and Z was zeroed with it. Then somebody added T5. The old
        length of T2 came along with it, and the next program went 6 mm too deep (B-296). Whoever
        sends the table unchanged has decided for its measures, and whoever sends all the other ones
        in it for those, as far as it can hold them.
        """
        stored, found = self._tool_table_snapshot(), self._deviations()
        if wanted.tools in (stored.tools, stored.with_measures(found).tools):
            return
        was, becomes = (
            {tool.number: tool for tool in table.as_tool_data()} for table in (stored, wanted)
        )
        for tool in found:
            if becomes.get(tool.number) == was.get(tool.number):
                text = (
                    f"LinuxCNC rechnet T{tool.number} gerade mit anderen Maßen als die Tabelle, "
                    "vielleicht hat ein Programm es vermessen. Beim Speichern gingen sie verloren. "
                    "Bitte zuerst „Vergleichen“."
                )
                raise CommandRejectedError("confirmation_required", text)

    async def _put_tools_in_force(
        self, table: ToolTableSnapshot, staged: StagedToolTable, sent_at: float | None
    ) -> None:
        before, change = self._control.tools, self._new_length(table)
        content = table.as_linuxcnc_file().encode("utf-8")
        previous = await asyncio.to_thread(self._control.write_tool_file, content)
        try:
            counts = change is None or change.counts
            await self._load_tools(table.as_tool_data(), sent_at, length_counts=counts)
            await asyncio.to_thread(staged.put_in_force)
        except Exception:
            # SAFETY: The file as LinuxCNC had left it, not as stored here: ``G10 L1`` may have
            # changed it in between.
            await asyncio.to_thread(self._control.write_tool_file, previous)
            if self._control.tools != before:
                await self._return_to(before)
            raise
        if change is not None:
            severity = "info" if change.is_harmless else "warning"
            self._events.append(new_event("message", severity, change.text))

    def _new_length(self, wanted: ToolTableSnapshot) -> NewLength | None:
        """Nenne die neue Länge des Werkzeugs in der Spindel, falls bisher seine alte gilt."""
        basis = self._control.basis()
        number, offsets = basis.start.tool, basis.start.offsets
        was = basis.tools.get(number)
        now = next((tool for tool in wanted.as_tool_data() if tool.number == number), None)
        if was is None or now is None:
            return None
        its = was.x_mm, was.y_mm, was.length_mm
        if any(abs(a - b) > _SAME_LENGTH_MM for a, b in zip(offsets.tool, its, strict=True)):
            return None
        if abs(now.length_mm - was.length_mm) <= _SAME_LENGTH_MM:
            return None
        known = self._control.notes.now.zeroed_with
        return new_length(known, basis.zero, number, was.length_mm, now.length_mm)

    async def _return_to(self, before: ToolsInUse) -> None:
        """LinuxCNC rechnet schon mit der neuen Tabelle, gespeichert ist weiter die alte."""
        try:
            await self._load_tools(before.tools, None, length_counts=True)
        except (CommandRejectedError, ControlUnavailableError):
            # Vorschau und Startprüfung nehmen, was LinuxCNC hat. Nur die Anzeige stimmt nicht.
            message = (
                "LinuxCNC rechnet mit einer anderen Werkzeugtabelle als angezeigt. "
                "Bitte die Werkzeugtabelle noch einmal speichern."
            )
            self._events.append(new_event("message", "error", message))

    async def _load_tools(
        self, tools: Sequence[ToolData], sent_at: float | None, *, length_counts: bool
    ) -> None:
        params = {"tools": tool_documents(tools), "length_counts": length_counts}
        await self._send("tool.table.update", params, sent_at)

    # ---- Strecke messen ----------------------------------------------------------------------

    def _measure_from_here(self) -> Mapping[str, object]:
        """Merke dir, wo die Achsen stehen. Kein Nullpunkt ändert sich, und kein Start fragt danach.

        Wer dafür „G92 X0“ in MDI schrieb, hatte danach eine Verschiebung, mit der nichts startet.
        """
        basis = self._control.basis()
        _raise_if(check_command("position.measure_from_here", basis.state))
        self._measured_from = basis.start.position_mm
        return dict(zip(AXES, self._measured_from, strict=True))

    def _measured(self, position: Mapping[str, object]) -> dict[str, object]:
        """Nenne den Weg seit der gemerkten Stelle, und diese Stelle."""
        begin = self._measured_from
        if begin is None or not self._control.read_state().all_homed:
            return {"measured": None, "measured_from": None}
        machine = cast(Mapping[AxisName, float], position["machine"])
        return {
            "measured": {axis: machine[axis] - at for axis, at in zip(AXES, begin, strict=True)},
            "measured_from": dict(zip(AXES, begin, strict=True)),
        }

    # ---- Werkzeug in der Spindel und seine Länge ---------------------------------------------

    async def _name_tool(self, tool: int, sent_at: float | None) -> None:
        """Jemand hat nachgesehen, was steckt. LinuxCNC rechnet danach mit Nummer und Länge."""
        entry = next((one for one in self._control.tools.tools if one.number == tool), None)
        if tool and entry is None:
            text = f"T{tool} steht nicht in der Werkzeugtabelle. Bitte zuerst dort anlegen."
            raise CommandRejectedError("not_found", text)
        length_mm = 0.0 if entry is None else entry.length_mm
        await self._send("tool.set_in_spindle", {"tool": tool, "length_mm": length_mm}, sent_at)
        # SAFETY: This is how a length comes into force that had to wait before. Without a word Z
        # said 5, and the tip stood 4 mm in the part (B-377).
        known, zero = self._control.notes.now.zeroed_with, self._control.basis().zero
        doubt = doubt_about_z(known, zero, tool, length_mm, {})
        if doubt is not None:
            self._events.append(new_event("message", "warning", doubt.text))

    async def _set_length_reference(self, tool: int) -> None:
        """Merke dir die Höhe des festen Punkts, den die leere Spindel oder dieses Werkzeug berührt.

        SAFETY: In machine coordinates. Whatever zero point, shift or length is in force, it counts
        for nothing here (B-41, B-118). And only with what is known to be in the spindle: 45 mm of a
        forgotten tool would be in every length measured afterwards.
        """
        basis = self._control.basis()
        _raise_if(check_command("tool.length_reference.set", basis.state))
        number = basis.start.tool
        is_known = basis.tool_told and basis.aborted_change is None
        if not is_known or number != tool:
            says = f"Laut Steuerung steckt T{number}." if number else "Laut Steuerung ist sie leer."
            if not is_known:
                says = "Was in der Spindel steckt, weiß die Steuerung nicht sicher."
            text = f"{says} Bitte zuerst unter „Werkzeuge“ angeben, was wirklich steckt."
            raise CommandRejectedError("wrong_tool", text)
        entry = basis.tools.get(tool)
        length_mm = 0.0 if entry is None else entry.length_mm
        if tool and length_mm == 0.0:
            text = (
                f"T{tool} hat in der Werkzeugtabelle keine Länge. Als Bezug taugt nur die leere "
                "Spindel oder ein Werkzeug, dessen Länge stimmt."
            )
            raise CommandRejectedError("not_available", text)
        height_mm = basis.start.position_mm[2] - length_mm
        fits_mm = (length_mm,) if tool else ()
        reference = LengthReference(height_mm, tool, timestamp(), fits_mm)
        notes = self._control.notes
        before = notes.now.length_reference
        notes.change(length_reference=reference)
        problem = await asyncio.to_thread(self._control.save_notes)
        if problem is not None:
            # SAFETY: After the next start the old one would be in force again, without a word.
            notes.change(length_reference=before)
            text = f"Die Bezugshöhe ließ sich nicht sichern und gilt nicht. {problem}"
            raise CommandRejectedError("internal_error", text)

    def _length_from_position(self) -> Mapping[str, object]:
        """Nenne die Länge des Werkzeugs, das jetzt denselben festen Punkt berührt."""
        basis = self._control.basis()
        _raise_if(check_command("tool.length_from_position", basis.state))
        reference = self._control.notes.now.length_reference
        if reference is None:
            why = " Z wird von Hand referenziert, danach gilt keine mehr." * self._homes_z_by_hand
            text = (
                f"Es gibt keine Bezugshöhe.{why} Zuerst mit der leeren Spindel oder einem Werkzeug "
                "bekannter Länge einen festen Punkt berühren und „Bezugshöhe merken“ drücken."
            )
            raise CommandRejectedError("not_available", text)
        why = reference.why_outdated(basis.tools)
        if why is not None:
            raise CommandRejectedError("not_available", f"{why} Bitte neu merken.")
        length_mm = round(basis.start.position_mm[2] - reference.height_mm, 4)
        if not 0.0 < length_mm <= _LONGEST_TOOL_MM:
            # SAFETY: A tool is never shorter than nothing. So it touches another spot.
            text = (
                f"Das ergäbe eine Länge von {decimal_text(length_mm)} mm. Berührt das Werkzeug "
                "wirklich denselben Punkt wie beim Merken der Bezugshöhe?"
            )
            raise CommandRejectedError("not_available", text)
        if basis.start.tool == reference.tool != 0:
            stored = basis.tools.get(reference.tool)
            kept = reference.with_its_tool_measured(stored, length_mm)
            self._control.notes.change(length_reference=kept)
        return {"length_mm": length_mm, "reference": reference.as_document()}

    async def _confirm_tool(self, event_id: str, tool: int, sent_at: float | None) -> None:
        pending = self._pending_tool_change
        if pending is None or pending.event_id != event_id:
            raise CommandRejectedError("not_found", "Dieser Werkzeugwechsel ist schon vorbei.")
        if tool != pending.number:
            text = (
                f"LinuxCNC wartet auf {_tool_name(pending.number)}, nicht auf {_tool_name(tool)}."
            )
            raise CommandRejectedError("wrong_tool", text)
        # SAFETY: The machine process checks once more that LinuxCNC waits for this very request.
        params = {"request": pending.request, "tool": tool}
        # Aus dem Status verschwindet sie erst, wenn LinuxCNC nicht mehr wartet. Vielleicht verlangt
        # es bis zur Antwort schon das nächste Werkzeug.
        await self._send("tool_change.confirm", params, sent_at)

    # ---- Antasten ----------------------------------------------------------------------------

    async def _probe(self, kind: Kind, params: Mapping[str, object], sent_at: float | None) -> None:
        """Beginne einen Antastablauf. Sein Ergebnis steht danach im Status (ADR-0031)."""
        async with self._alone():
            basis = self._control.basis()
            _raise_if(check_command(f"probe.{kind}", basis.state))
            is_a_probe = self._is_a_probe(basis.start.tool)
            order = self._probing.plan(kind, params, basis, is_a_probe=is_a_probe)
            spindle = cast(Mapping[str, object] | None, self._control.snapshot().get("spindle"))
            if spindle is None or spindle["at_rest"] is False:
                text = "Die Spindel steht noch nicht. Bitte warten, bis sie ausgelaufen ist."
                raise CommandRejectedError("busy", text)
            if spindle["at_rest"] is None:
                self._wait_until_she_may_stand()
            self._probing.begins(order)
            try:
                await self._send(f"probe.{kind}", order.params, sent_at)
            except CommandRejectedError as error:
                if not error.begun:
                    self._probing.refused()
                raise

    def _wait_until_she_may_stand(self) -> None:
        """Lehne ab, solange die Spindel gerade erst ausgeschaltet ist und niemand sie misst.

        SAFETY: A cutter that still turns ruins the tool setter. She runs down about as long as she
        runs up, and that is all anybody knows without a drive that answers (B-367).
        """
        machine = self._control.machine
        spindle = {} if machine is None else cast(Mapping[str, object], machine["spindle"])
        switched_at = cast(float | None, spindle.get("switched_at"))
        if switched_at is None:
            return
        still = (self._profile.spindle.spinup_s or 0.0) - (time.monotonic() - switched_at)
        if still > 0:
            text = (
                "Die Spindel ist gerade erst ausgeschaltet, und niemand misst, ob sie schon steht. "
                f"Bitte noch {seconds_text(math.ceil(still), digits=0)} warten."
            )
            raise CommandRejectedError("busy", text)

    def _is_a_probe(self, number: int) -> bool:
        """Melde, ob dieses Werkzeug in der Tabelle als Taster steht."""
        if self._tool_table_store is None:
            return False
        entry = self._tool_table_snapshot().by_tool(number)
        return entry is not None and entry.type == "probe"

    def _applying(self, params: Mapping[str, object], now: ZeroPoints) -> _Setting:
        """Er macht aus einer angetasteten Stelle einen Nullpunkt.

        SAFETY: From the result he had in front of him, in the system he has named, and wherever the
        axes stand by now (B-06, B-176).
        """
        result = self._probing.current(str(params["result_id"]), now)
        spot, system, wcs = result.measured.spot, _system(params), str(params["wcs"])
        if spot is None:
            text = "Dieser Ablauf hat keine Stelle gemessen, die ein Nullpunkt werden kann."
            raise CommandRejectedError("not_available", text)
        positions = cast(Mapping[AxisName, float], params.get("position_mm", {}))
        if not positions.keys() <= spot.keys():
            raise _InvalidCommandParametersError("position_mm names an axis that is not measured")
        if now.offsets(system).rotation_deg:
            text = f"{wcs.upper()} ist gedreht. Angetastete Stellen gelten nur ungedreht."
            raise CommandRejectedError("not_available", text)
        zero = {axis: at - positions.get(axis, 0.0) for axis, at in spot.items()}
        places = frozenset(origin_number(system, AXES.index(axis)) for axis in zero)
        act = Act(system, chooses_system=system != now.system, places=places)
        order = {"wcs": wcs, "zero": zero}
        return _Setting("probe.apply", order, act, Cause("probe"), applies=result)

    async def client_disconnected(self, client_id: str) -> None:
        """Beende Jogs und Einrichtbetrieb eines getrennten Clients sofort, ohne auf den Totmann zu
        warten."""
        ends = ["jog.stop", *(["setup.leave"] if self.setup.forget(client_id) else [])]
        for name in ends:
            try:
                await self._send(name, {"owner": client_id})
            except ControlUnavailableError:
                return  # Ohne Steuerung läuft auch kein Jog.
            except CommandRejectedError as error:
                # SAFETY: Then the deadman in the machine process stops the jogs.
                _LOGGER.error("%s für einen getrennten Client ist gescheitert: %s", name, error)

    # ---- Ereignisse --------------------------------------------------------------------------

    def drain_events(self) -> list[dict[str, object]]:
        """Liefere neue Ereignisse genau einmal.

        Der Aufrufer fragt zentral ab, damit mehrere Clients kein Ereignis mehrfach auslösen.
        """
        for event in self._control.drain_events():
            self._events.extend(self._translate(event))
        try:
            self._observe_program()
            self._observe_tool_change()
            self._observe_tools()
            self._probing.observe()
        except Exception as error:
            # Ein unlesbarer Status darf keine Meldung aufhalten, die schon vorliegt.
            self._faults.report("Der Programmlauf ließ sich nicht beobachten", error)
        try:
            self.setup.observe()
        except Exception as error:
            self._faults.report("Die Inbetriebnahme ließ sich nicht beobachten", error)
        events = [*self._events, *self._control.drain_telemetry_events()]
        self._events.clear()
        return events

    def last_events(self) -> list[dict[str, object]]:
        """Liefere, was nach dem Ende der Steuerung noch zu melden ist."""
        events = self.drain_events()
        events.extend(self._interrupted_program("endete mit der Steuerung"))
        return events

    def _translate(self, event: Mapping[str, object]) -> list[dict[str, object]]:
        """Übersetze eine Meldung des Maschinenprozesses in die Ereignisse des API-Vertrags."""
        name, message = str(event["name"]), str(event["message"])
        severity = str(event["severity"])
        if name == "program_ended":
            self._running_program = None
            ended = dict(cast(Mapping[str, object], event["data"]))
            ended["total_lines"] = self._total_lines(str(ended["program"]))
            return [new_event("program_ended", severity, message, ended)]
        if name == "control_failed":
            # Der Maschinenprozess kam selbst nicht mehr dazu.
            ended_run = self._interrupted_program("wurde durch einen Ausfall beendet")
            return [*ended_run, new_event("control_failed", severity, message)]
        if name == "deadman_stop":
            return [new_event(name, severity, message)]
        if name != "linuxcnc_message":
            return [new_event("message", severity, message)]
        german = in_german(message)
        if german is None:
            return [new_event("message", severity, message, sender="linuxcnc")]
        return [new_event("message", severity, german, sender="linuxcnc", original=message)]

    def _interrupted_program(self, how: str) -> list[dict[str, object]]:
        """Melde den Lauf, den es mit der Steuerung nicht mehr gibt, falls es einen gab."""
        if self._running_program is None:
            return []
        name, mode = self._running_program
        self._running_program = None
        message = f"Programm „{name}“ {how}. Das Teil ist nicht fertig."
        if mode == "z_locked":
            message = f"Der Probelauf von „{name}“ {how}."
        data = {
            "program": name,
            "outcome": "failed",
            "line": None,
            "total_lines": self._total_lines(name),
        }
        return [new_event("program_ended", "error", message, data)]

    def _total_lines(self, name: str) -> int:
        loaded = self.programs.copy
        return loaded.total_lines if loaded is not None and loaded.name == name else 1

    def _observe_program(self) -> None:
        """Verfolge den Lauf und merke ihn dir, falls die Steuerung mittendrin ausfällt."""
        machine, loaded = self._control.machine, self.programs.copy
        if machine is None:
            return
        now = self._control.read_state()
        if not now.all_homed:
            # SAFETY: After the next homing the same place has other coordinates.
            self._measured_from = None
        self.programs.observe(machine, now.activity)
        program = cast(Mapping[str, object], machine["program"])
        if loaded is not None and program["state"] == "active":
            self._running_program = loaded.name, program["mode"]

    def _observe_tool_change(self) -> None:
        """Mache aus jeder Anforderung von LinuxCNC genau eine offene Bestätigung."""
        requested = self._control.tool_change
        if requested is None:
            self._pending_tool_change = None
            return
        request, number = requested["request"], requested["tool"]
        pending = self._pending_tool_change
        if (pending is not None and pending.request == request) or (
            self._refused_tool_request == request
        ):
            return
        try:
            tool = self._tool_table_snapshot().by_tool(number) if number else None
            problem = f"Werkzeug T{number} ist nicht in der Werkzeugtabelle."
        except (CommandRejectedError, FileNotFoundError):
            tool, problem = None, "Die Werkzeugtabelle konnte nicht gelesen werden."
        if tool is None and number:
            # SAFETY: A program must not remain stuck at a tool that nobody can confirm.
            self._refused_tool_request = request
            self._control.request("program.stop", {"outcome": "failed"})
            text = f"{problem} Das Programm endet hier."
            self._events.append(new_event("message", "error", text))
            return
        self._pending_tool_change = _PendingToolChange(request, number, tool)
        # Bestätigt wird, was im Status steht. Das hier ist nur für Liste und Protokoll.
        text = f"LinuxCNC wartet auf {_tool_name(number)}."
        self._events.append(new_event("message", "info", text))

    def _observe_tools(self) -> None:
        """Merke dir über den nächsten Neustart, was LinuxCNC dabei vergisst.

        SAFETY: It begins with an empty spindle and with the tool table as stored here. A length
        that a program had measured would be gone, and nobody would hear of it.
        """
        machine, found = self._control.machine, self._control.tools_in_linuxcnc
        notes, now = self._control.notes, self._control.notes.now
        if machine is None or found is None:
            return
        if self._tool_table_store is not None:
            deviating = deviations(found.tools, self._tool_table_snapshot().as_tool_data())
            if deviating != now.tool_deviations:
                notes.change(tool_deviations=deviating)
        aborted = cast(Mapping[str, Sequence[int]] | None, machine["aborted_change"])
        requested = cast(Mapping[str, int] | None, machine["tool_change"])
        # SAFETY: From the request until somebody confirms it nobody knows which of the two is in,
        # nor after an aborted change. The next start named the old one, and with the probe in it
        # the spindle turned (B-361).
        wanted = {
            *(aborted["wanted"] if aborted is not None else ()),
            *((requested["tool"],) if requested is not None else ()),
        }
        if not machine["tool_told"] and not wanted:
            return
        known: int | None = cast(Mapping[str, int], machine["tool"])["number"]
        doubt: tuple[int, ...] = ()
        if wanted:
            before = {known} if machine["tool_told"] else {*now.last_tools}
            known, doubt = None, tuple(sorted(before | wanted))
        probe = None if self._profile.probe is None else self._profile.probe.tool
        if (known, doubt, probe) != (now.tool_in_spindle, now.tools_in_doubt, now.probe_tool):
            notes.change(tool_in_spindle=known, tools_in_doubt=doubt, probe_tool=probe)

    def _pending(self, spindle: Mapping[str, object] | None) -> list[dict[str, object]]:
        """Nenne, worauf die Maschine wartet, bis jemand bestätigt."""
        pending, requested = self._pending_tool_change, self._control.tool_change
        if pending is None or requested is None or requested["request"] != pending.request:
            return []
        at_rest = None if spindle is None else cast(bool | None, spindle["at_rest"])
        return [pending.as_document(spindle_at_rest=at_rest)]

    def _stored_tools(self) -> tuple[ToolData, ...]:
        """Nenne die Werkzeuge, wie sie der Bediener sieht. LinuxCNC rechnet vielleicht anders."""
        if self._tool_table_store is None:
            return self._control.tools.tools
        return self._tool_table_snapshot().as_tool_data()

    def _deviations(self) -> tuple[ToolData, ...]:
        """Nenne die Werkzeuge, mit denen LinuxCNC gerade anders rechnet, als in der Tabelle steht,
        ohne Steuerung die vom letzten Mal: Mit ihnen beginnt es wieder."""
        found = self._control.tools_in_linuxcnc
        if found is None:
            return self._control.notes.now.tool_deviations
        return deviations(found.tools, self._tool_table_snapshot().as_tool_data())

    def _tool_table_document(self) -> dict[str, object]:
        """Liefere die Form aus ``tool.schema.json``."""
        return {
            **self._tool_table_snapshot().as_document(),
            "checksum": self._tool_table_checksum(),
            "deviations": [tool.as_measures() for tool in self._deviations()],
        }

    def _tool_table_checksum(self) -> str | None:
        """Kennzeichne, was der Bediener sieht, samt dem, was LinuxCNC anders hat."""
        if self._tool_table_store is None:
            return None
        checksum, found = self._tool_table_snapshot().checksum, self._deviations()
        if not found:
            return checksum
        differing = json.dumps([checksum, *(tool.as_measures() for tool in found)])
        return hashlib.sha256(differing.encode("utf-8")).hexdigest()

    # ---- Status ------------------------------------------------------------------------------

    def snapshot(self) -> dict[str, object]:
        """Ergänze den Status der Steuerung um alles, was nur der Service weiß.

        Was sich nicht lesen lässt, fehlt.
        """
        snapshot = dict(self._control.snapshot())
        program = cast(Mapping[str, object], snapshot.get("program"))
        notes = self._control.notes.now
        if "position" in snapshot:
            position = cast(Mapping[str, object], snapshot["position"])
            add_field(
                snapshot,
                "position",
                lambda: {**position, **self._measured(position), "z_doubt": self._z_doubt()},
                self._faults,
            )
        if "tool" in snapshot:
            tool = cast(Mapping[str, object], snapshot["tool"])
            last = None if tool["confirmed"] else notes.tool_in_spindle
            doubtful = tool["doubtful_numbers"]
            if not tool["confirmed"] and not doubtful:
                doubtful = list(notes.tools_in_doubt)
            snapshot["tool"] = {**tool, "last_number": last, "doubtful_numbers": doubtful}
        if "probing" in snapshot:
            seen = cast(Mapping[str, object], snapshot["probing"])
            add_field(snapshot, "probing", lambda: self._probing.document(seen), self._faults)
        fields: Mapping[str, Callable[[], object]] = {
            "program": lambda: self.programs.status(
                program,
                cast(Mapping[str, float], snapshot["overrides"]),
                held=snapshot["activity"] == "program_paused" or bool(program["single_block"]),
            ),
            "preview_revision": lambda: self.programs.preview_revision,
            "pending": lambda: self._pending(
                cast(Mapping[str, object] | None, snapshot.get("spindle"))
            ),
            "origins": lambda: self._origins(cast(str | None, snapshot.get("active_wcs"))),
            "tool_table_checksum": self._tool_table_checksum,
            "length_reference": lambda: (
                None if notes.length_reference is None else notes.length_reference.as_document()
            ),
            "axes": lambda: _axes_document(self._profile),
            **self.setup.fields(),
        }
        for name, read in fields.items():
            add_field(snapshot, name, read, self._faults)
        # Von einer Aktivierung weiß nur die Aufsicht über die Steuerung. Sie trägt sie ein.
        snapshot["profile_activation"] = None
        return snapshot

    def _z_doubt(self) -> dict[str, object] | None:
        """Nenne, warum der Istwert von Z vielleicht nicht stimmt. Ein Programm ist darüber hinaus:
        Danach hat die Startprüfung schon gefragt."""
        machine, record = self._control.machine, self._control.zero_history.record
        if machine is None or record is None or record.now is None:
            return None
        if cast(Mapping[str, object], machine["program"])["state"] == "active":
            return None
        tool = cast(Mapping[str, Any], machine["tool"])
        doubt = doubt_about_z(
            self._control.notes.now.zeroed_with,
            record.now,
            tool["number"],
            tool["length_offset_mm"],
            {one.number: one for one in self._control.tools.tools},
        )
        return None if doubt is None else doubt.as_document()

    def _origins(self, active: str | None) -> dict[str, object]:
        """Nenne die Nullpunktsysteme, die jemand benutzt, und woran ein neuer Verlauf zu erkennen
        ist."""
        record = self._control.zero_history.record
        if record is None or record.now is None or self._control.control_state != "connected":
            return {"history_checksum": None, "systems": []}
        in_use = {COORDINATE_SYSTEMS[system - 1] for system in record.now.systems_in_use}
        programs = self._control.notes.now.last_programs
        return {
            "history_checksum": record.checksum,
            "systems": [
                {
                    "wcs": wcs,
                    "zero": by_axis(tuple(record.now[number] for number in PLACES[wcs])),
                    "program": programs.get(wcs),
                }
                for wcs in COORDINATE_SYSTEMS
                if wcs in in_use or wcs == active
            ],
        }

    # ---- Handgriffe --------------------------------------------------------------------------

    def _limit_reason(
        self, axis: AxisName, direction: str, velocity_mm_min: float, distance_mm: float = 0.0
    ) -> RejectionReason | None:
        """Prüfe einen Jog gegen Geschwindigkeit und Verfahrweg des Profils."""
        limits = self._profile.axes[axis]
        if velocity_mm_min > limits.max_velocity_mm_min:
            return "limit_violation"
        position = self._control.position()[axis]
        target = position + (distance_mm if direction == "plus" else -distance_mm)
        room = (
            position < limits.travel_max_mm
            if direction == "plus"
            else position > limits.travel_min_mm
        )
        # Ein Schritt genau bis zur Grenze darf nicht an der Rundung scheitern.
        low = limits.travel_min_mm - LIMIT_MARGIN_MM
        inside = low <= target <= limits.travel_max_mm + LIMIT_MARGIN_MM
        return None if room and inside else "limit_violation"

    def _required_tool_table_store(self) -> ToolTableStore:
        """Liefere die konfigurierte Tabelle oder eine kontrollierte Ablehnung."""
        if self._tool_table_store is None:
            raise FileNotFoundError("tool table store is not configured")
        return self._tool_table_store

    def _tool_table_snapshot(self) -> ToolTableSnapshot:
        """Lies die Werkzeugtabelle. Geht das nicht, liegt es nie an den Parametern."""
        try:
            return self._required_tool_table_store().snapshot()
        except ToolTableError as error:
            raise CommandRejectedError("internal_error", str(error)) from error


@dataclass(frozen=True)
class _Setting:
    """Etwas, womit der Bediener Nullpunkte setzt."""

    name: str
    """So heißt es für den Maschinenprozess."""
    params: Mapping[str, object]
    act: Act
    cause: Cause = field(default_factory=lambda: Cause("button"))
    takes_back: Change | None = None
    applies: Result | None = None
    """Ein Antastergebnis, das er übernimmt."""


def _choosing(params: Mapping[str, object], _: ZeroPoints) -> _Setting:
    """Er wählt ein Nullpunktsystem."""
    act = Act(_system(params), chooses_system=True)
    return _Setting("wcs.set_active", params, act)


def _zeroing(params: Mapping[str, object], now: ZeroPoints) -> _Setting:
    """Er legt den Nullpunkt in einer Achse danach, wo das Werkzeug steht.

    SAFETY: In the system he has named. After every program G54 is in force, and whoever means the
    part in G55 would move the zero point of the other one (B-176).
    """
    system = _system(params)
    place = origin_number(system, AXES.index(_axis(params)))
    act = Act(system, chooses_system=system != now.system, places=frozenset({place}))
    return _Setting("wcs.zero_axis", {"position_mm": 0.0, **params}, act)


def _typing(line: str, now: ZeroPoints) -> _Setting:
    """Er gibt eine Zeile in MDI ein."""
    return _Setting("mdi.execute", {"line": line}, act_of(line, now), Cause("mdi", line))


def _system(params: Mapping[str, object]) -> int:
    """Nenne das Nullpunktsystem, 1 ist G54."""
    return COORDINATE_SYSTEMS.index(str(params["wcs"])) + 1


def _raise_if(reason: RejectionReason | None) -> None:
    if reason is not None:
        raise CommandRejectedError(reason)


def _checked_tool_table(store: ToolTableStore, tools: object) -> ToolTableSnapshot:
    try:
        return store.check(tools)
    except ToolTableError as error:
        raise CommandRejectedError("invalid_params", str(error)) from error


def accepted_response(
    command_id: str, data: Mapping[str, object] | None = None
) -> dict[str, object]:
    """Erzeuge eine positive, optional datentragende Kommandoantwort."""
    response: dict[str, object] = {
        "v": 1,
        "type": "command.response",
        "id": command_id,
        "status": "accepted",
    }
    if data is not None:
        response["data"] = dict(data)
    return response


def _rejected(command_id: str, reason: RejectionReason) -> dict[str, object]:
    return {
        "v": 1,
        "type": "command.response",
        "id": command_id,
        "status": "rejected",
        "reason": reason,
        "message": _REJECTION_MESSAGES[reason],
    }


def control_rejection(
    command_id: str, reason: RejectionReason, failure: ControlFailure | None
) -> dict[str, object]:
    """Lehne ein Kommando an eine nicht bereite Steuerung ab und nenne die Ursache."""
    message = _REJECTION_MESSAGES[reason]
    if reason == "control_failed" and failure is not None:
        message = f"{failure.cause} {message}"
    return rejected_response(command_id, reason, message)


def rejected_response(command_id: str, reason: RejectionReason, message: str) -> dict[str, object]:
    """Liefere eine vertragskonforme Ablehnung mit einer genaueren Meldung als der üblichen."""
    response = _rejected(command_id, reason)
    response["message"] = message
    return response


_REJECTION_MESSAGES: dict[RejectionReason, str] = {
    "estop_active": "Not-Aus ist aktiv.",
    "not_enabled": "Die Maschine ist nicht eingeschaltet.",
    "not_homed": "Nicht alle Achsen sind referenziert.",
    "wrong_mode": "Das Kommando ist im aktuellen Modus nicht zulässig.",
    "busy": "Die Maschine ist beschäftigt.",
    "limit_violation": "Die angeforderte Bewegung überschreitet den Verfahrweg oder die Dynamik.",
    "program_not_loaded": "Es ist kein Programm geladen.",
    "wrong_program_state": "Das Programm ist nicht im erforderlichen Zustand.",
    "jog_ended": "Der Jog ist schon beendet. Zum Weiterfahren neu drücken.",
    "not_executed": "LinuxCNC hat das Kommando nicht ausgeführt.",
    "check_outdated": "Seit der Startprüfung hat sich etwas geändert. Bitte neu prüfen.",
    "start_blocked": "Die Startprüfung hat den Start gesperrt.",
    "confirmation_required": "Ein Befund der Startprüfung ist noch nicht bestätigt.",
    "invalid_params": "Die Kommando-Parameter sind ungültig.",
    "not_found": "Das Kommando ist nicht verfügbar.",
    "wrong_tool": "LinuxCNC wartet auf ein anderes Werkzeug.",
    "table_outdated": (
        "Die Werkzeugtabelle hat sich inzwischen geändert, an einem anderen Gerät oder durch ein "
        "Programm. Bitte noch einmal ansehen und dann ändern."
    ),
    "not_available": "Diese Funktion ist in dieser Version gesperrt.",
    "control_starting": "Die Steuerung startet noch.",
    "control_failed": (
        "Das Kommando hat die Maschine nicht erreicht. Bewegt sich noch etwas, Not-Aus drücken."
    ),
    "internal_error": "Das Kommando konnte nicht ausgeführt werden.",
}


_PROGRAM_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")


def _program_name(params: Mapping[str, object]) -> str:
    value = params.get("name")
    if _is_program_name(value):
        return value
    raise _InvalidCommandParametersError("name is missing or invalid")


def _event_id(params: Mapping[str, object]) -> str:
    """Lies die Kennung der Anforderung, die bestätigt werden soll."""
    value = params.get("event_id")
    if isinstance(value, str) and 1 <= len(value) <= 64:
        return value
    raise _InvalidCommandParametersError("event_id is missing or invalid")


def _tool_number(params: Mapping[str, object]) -> int:
    """Lies die Nummer des eingesetzten Werkzeugs, 0 bei leerer Spindel."""
    value = params.get("tool")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    raise _InvalidCommandParametersError("tool is missing or invalid")


def _tool_name(number: int) -> str:
    return f"Werkzeug T{number}" if number else "eine leere Spindel"


def _axes_document(profile: MachineProfile) -> dict[str, object]:
    """Nenne je Achse, was das Profil festlegt und die Oberfläche zum Bedienen braucht."""
    return {
        name: {
            "travel_min_mm": axis.travel_min_mm,
            "travel_max_mm": axis.travel_max_mm,
            "max_velocity_mm_min": axis.max_velocity_mm_min,
            "homing": {
                "method": "switch",
                "sequence": axis.homing.sequence,
                "direction": axis.homing.direction,
            }
            if isinstance(axis.homing, SwitchHoming)
            else {"method": "manual", "sequence": profile.manual_sequence, "direction": None},
            "holds_without_power": axis.holds_without_power,
        }
        for name, axis in profile.axes.items()
    }


def _is_program_name(value: object) -> bool:
    return isinstance(value, str) and _PROGRAM_NAME_PATTERN.fullmatch(value) is not None


def _command_id(command: Mapping[str, object]) -> str:
    value = command.get("id")
    if isinstance(value, str) and value:
        return value
    raise _InvalidCommandParametersError("id is missing or invalid")


def _fallback_command_id(command: Mapping[str, object]) -> str:
    value = command.get("id")
    return value if isinstance(value, str) and value else "invalid"


def _action(command: Mapping[str, object]) -> str:
    value = command.get("action")
    if isinstance(value, str):
        return value
    raise _InvalidCommandParametersError("action is missing or invalid")


def _params(command: Mapping[str, object]) -> Mapping[str, object]:
    value = command.get("params")
    if isinstance(value, Mapping):
        return value
    raise _InvalidCommandParametersError("params is missing or invalid")


def _axis(params: Mapping[str, object]) -> AxisName:
    value = params.get("axis")
    if value in AXES:
        return cast(AxisName, value)
    raise _InvalidCommandParametersError("axis is missing or invalid")


def _home_target(params: Mapping[str, object]) -> tuple[AxisName, ...]:
    """Nenne die Achsen, die fahren sollen."""
    return AXES if params.get("axis") == "all" else (_axis(params),)


def _jog_start_parameters(params: Mapping[str, object]) -> tuple[AxisName, str, float]:
    return _axis(params), _direction(params), _positive_number(params, "velocity_mm_min")


def _jog_increment_parameters(params: Mapping[str, object]) -> tuple[AxisName, str, float, float]:
    return (
        _axis(params),
        _direction(params),
        _positive_number(params, "distance_mm"),
        _positive_number(params, "velocity_mm_min"),
    )


def _direction(params: Mapping[str, object]) -> str:
    value = params.get("direction")
    if value in {"plus", "minus"}:
        return cast(str, value)
    raise _InvalidCommandParametersError("direction is missing or invalid")


def _positive_number(params: Mapping[str, object], key: str) -> float:
    value = _number(params, key)
    if value <= 0:
        raise _InvalidCommandParametersError(f"{key} must be greater than zero")
    return value


def _number(params: Mapping[str, object], key: str) -> float:
    value = params.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _InvalidCommandParametersError(f"{key} is missing or invalid")
    number = float(value)
    if not math.isfinite(number):
        raise _InvalidCommandParametersError(f"{key} must be finite")
    return number
