"""Testdoubles für alles oberhalb des Maschinenprozesses."""

from __future__ import annotations

import copy
import tempfile
import time
from array import array
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from api.schemas import ApiSchemaValidator
from config.profile import MachineProfile, load_profile
from core.commands import MachineCommandService
from core.commissioning.items import items_of
from core.commissioning.proof import Proof
from core.machine.control import Answer, ControlFailure, ControlUnavailableError
from core.machine.offsets import Offsets
from core.machine_notes import MachineNotes
from core.modbus import SpindleTelemetry
from core.preview.job import (
    DOCUMENT_FILE,
    ROUTE_FILE,
    Extent,
    PreviewError,
    PreviewJob,
    StartState,
    Summary,
)
from core.preview.service import Preview, PreviewOutdatedError, Purpose
from core.program_runner import MachineBasis
from core.program_store import ProgramStore
from core.run_copy import RunCopies
from core.state_machine import (
    COORDINATE_SYSTEMS,
    KEEPS_THE_CHECK_VALID,
    PROBING_ACTIONS,
    Activity,
    AxisName,
    ControlState,
    MachineState,
    ProgramState,
    RunMode,
)
from core.status_fields import spindle_field
from core.tool_data import AbortedChange, ToolsInUse, tools_from
from core.tool_table import ToolTableStore
from core.work_place import Whereabouts, WorkPlaces
from core.zero_history import PLACES, ZeroHistory
from core.zero_points import (
    SHIFTS,
    Confirmed,
    Known,
    ZeroPointMemory,
    ZeroPoints,
    numbers_of,
    rotation_number,
)

_VALIDATOR = ApiSchemaValidator()
_SIM_PROFILE = Path(__file__).resolve().parents[2] / "profiles" / "sim.toml"
# Diesen Ordner kann niemand anlegen, auch root nicht. Tests mit Programmen nennen einen eigenen.
_NO_PROGRAMS = Path("/dev/null/programs")


def let_him_know(memory: ZeroPointMemory, known: Known) -> None:
    """Tu so, als kenne der Bediener das."""
    memory.program_begins(Confirmed(known, known))
    memory.accepted(None)


class FakeMachineControl:
    """Der Maschinenprozess aus Sicht des Service.

    Er prüft jedes Kommando gegen den Vertrag, vermerkt es und ändert seinen Status so, wie es
    der echte nach getaner Arbeit täte.
    """

    def __init__(
        self,
        activity: Activity = "idle",
        *,
        homed: bool = True,
        program_state: ProgramState = "none",
        x: float = 100.0,
    ) -> None:
        self.activity: Activity = activity
        self.homed: dict[AxisName, bool] = {"x": homed, "y": homed, "z": homed}
        self.program: dict[str, object] = {
            "state": program_state,
            "mode": None,
            "name": "part.ngc" if program_state != "none" else None,
            "path": "/run/programs/part.ngc" if program_state != "none" else None,
            "line": None,
            "single_block": False,
            "travelled_mm": 0.0,
        }
        self.revision = 0
        self.origin = {"x": 10.0, "y": 20.0, "z": -60.0}
        self.follows_the_button = False
        """``True``: Beim Nullen verschiebt sich die Null sofort dorthin wie bei LinuxCNC. Sonst
        sagt der Test danach über ``origin``, wohin."""
        self.tool_number = 0
        self.tool_told = True
        self.tool_length_mm = self.tool_side_mm = 0.0
        """Der Versatz in Z und in X, mit dem LinuxCNC gerade rechnet."""
        self.parameters_version = 0
        self.finished_command: str | None = None
        self.finishes = {"mdi.execute", "program.start"}
        """Das läuft sofort bis zu seinem Ende. Sonst erst mit ``finish_the_last``."""
        self._last: str | None = None
        self.zero_points = ZeroPointMemory()
        self.g92 = (0.0, 0.0, 0.0)
        # In jedem Nullpunktsystem liegt die Null an derselben Stelle.
        self.parameters = b"5220\t1.000000\n" + b"".join(
            b"%d\t%.6f\n" % (number, place)
            for system in range(1, 10)
            for number, place in zip(numbers_of(system), self.origin.values(), strict=False)
        )
        self._origins: dict[int, float] = {}
        self.zero_history = ZeroHistory()
        self.zero_problem: str | None = None
        self.notes = MachineNotes()
        self.notes.change(places=WorkPlaces(is_complete=True))  # Der Tisch ist leer.
        self.tools = ToolsInUse()
        """Womit LinuxCNC rechnet."""
        self.tool_file = b""
        self._memory = tempfile.TemporaryDirectory()
        self.positions: dict[AxisName, float] = {"x": x, "y": 100.0, "z": -50.0}
        self.limits = {
            axis: {"min": False, "max": False, "home": False} for axis in ("x", "y", "z")
        }
        self.active_wcs = "g54"
        self.overrides = {"feed": 100.0, "rapid": 100.0, "spindle": 100.0}
        self.feed_rate_set = 600.0
        self.tool_change: Mapping[str, int] | None = None
        self.aborted_change: AbortedChange | None = None
        self.run_interrupted = False
        self.z_lock: dict[str, float] | None = None
        self.setup: dict[str, object] | None = None
        self.terminals: list[dict[str, object]] | None = None
        """Die Eingangsklemmen einer Karte. Im Simulator gibt es keine."""
        self.estop_closed = True
        """Was die Z-Sperre des Probelaufs meldet."""
        self.probing: dict[str, Any] = {
            "number": 0,
            "running": None,
            "contacts": [],
            "failure": None,
            "proven": ["probe", "toolsetter"],
            "jog_limit_mm_min": None,
            "touching": None,
        }
        """Der laufende oder letzte Antastablauf, siehe ``ends_probing``."""
        self.tripped: set[str] = set()
        """Wer von Taster und Messtaster ausgelöst ist."""
        self.measured: dict[str, Any] = {"rpm_actual": 12000.0, "stale": False}
        """Was der Umrichter über die Spindel sagt."""
        self.spindle_direction = "stopped"
        self.spindle_switched_at: float | None = None
        self.rpm_word = 0.0
        """Das zuletzt genannte S."""

        self.control_state: ControlState = "connected"
        self.control_failure: ControlFailure | None = None
        self.unreadable = False
        self.unreadable_fields: set[str] = set()
        """Felder, die im Status fehlen."""
        self.requests: list[tuple[str, Mapping[str, object]]] = []
        self.answers: dict[str, Answer | Exception] = {}
        """Womit er ein Kommando beantwortet, statt es auszuführen."""
        self.silent: set[str] = set()
        """Kommandos, auf die noch keine Antwort kommt."""
        self.occupied = False
        """Der Maschinenprozess führt gerade noch etwas aus."""
        self.open: list[Future[Answer]] = []
        self.sent_at: list[float | None] = []
        """Je Kommando die Zeit, ab der es zählt."""
        self.tool_files: list[bytes] = []
        self.events: list[dict[str, object]] = []
        self.telemetry_events: list[dict[str, object]] = []

    # ---- Was der Service aufruft --------------------------------------------------------------

    def request(
        self, name: str, params: Mapping[str, object], sent_at: float | None = None
    ) -> Future[Answer]:
        self.sent_at.append(sent_at)
        _VALIDATOR.validate_machine_process(
            {
                "v": 1,
                "type": "command",
                "id": "fake",
                "name": name,
                "params": dict(params),
                "sent_at": 0.0,
            }
        )
        if self.control_state != "connected":
            raise ControlUnavailableError("Die Steuerung ist nicht bereit.")
        self.requests.append((name, dict(params)))
        future: Future[Answer] = Future()
        prepared, identifier = self.answers.get(name), f"{name} {len(self.requests)}"
        if name == "program.start" and params["revision"] != self.revision:
            prepared = Answer("check_outdated", begun=False)
        if name not in KEEPS_THE_CHECK_VALID:
            self.revision += 1
        if name in self.silent:
            self.open.append(future)
        elif isinstance(prepared, Exception):
            future.set_exception(prepared)
        else:
            if prepared is None or prepared.reason is None:
                self._take_effect(name, params)
                if name in {"mdi.execute", "program.start"}:
                    self._last = identifier
                    if name in self.finishes:
                        self.finish_the_last()
            future.set_result(replace(prepared or Answer(), id=identifier))
        return future

    def finish_the_last(self) -> None:
        """Die letzte MDI-Zeile oder das letzte Programm ist bis zu seinem Ende gelaufen."""
        self.finished_command = self._last

    def read_state(self) -> MachineState:
        if self.unreadable:
            raise RuntimeError("Der Status ist nicht lesbar.")
        if self.control_state != "connected":
            return MachineState(self._activity_without_control(), {})
        program_state = cast(ProgramState, self.program["state"])
        return MachineState(self.activity, self.homed, program_state, occupied=self.occupied)

    def position(self) -> Mapping[AxisName, float]:
        return self.positions

    @property
    def run_copies(self) -> RunCopies:
        return RunCopies(lambda: Path(self._memory.name))

    @property
    def machine(self) -> Mapping[str, object] | None:
        """Der Teil des Status, der vom Maschinenprozess kommt, geprüft gegen dessen Vertrag."""
        if self.control_state != "connected":
            return None
        status = self._complete_status()
        spindle, tool = status["spindle"], status["tool"]
        assert isinstance(spindle, dict) and isinstance(tool, dict)
        machine = {
            name: status[name]
            for name in (
                *("machine_state", "mode", "homed", "position", "active_wcs", "overrides"),
                *("program", "active_gcodes", "active_mcodes", "feed_rate_set", "z_lock"),
                "setup",
            )
        } | {
            "spindle": {
                "direction": spindle["direction"],
                "rpm_set": spindle["rpm_set"],
                "rpm_word": self.rpm_word,
                "switched_at": self.spindle_switched_at,
            },
            "home_switches": {axis: limits["home"] for axis, limits in self.limits.items()},
            "tool": {
                name: tool[name] for name in ("number", "length_offset_active", "length_offset_mm")
            },
            "commanded_position": dict(self.positions),
            "tool_offset": {"x": self.tool_side_mm, "y": 0.0, "z": self.tool_length_mm},
            "offsets": self.offsets.as_document(),
            "tool_change": self.tool_change,
            "aborted_change": self.aborted_change.as_document() if self.aborted_change else None,
            "run_interrupted": self.run_interrupted,
            "tool_told": self.tool_told,
            "revision": self.revision,
            "finished_command": self.finished_command,
            "probing": copy.deepcopy(self.probing),
        }
        _VALIDATOR.validate_machine_process(
            {
                "v": 1,
                "type": "status",
                "measured_at": 0.0,
                "activity": self.activity,
                "machine": machine,
                "release": status["release"],
                "inputs": {},
                "longest_gap_ms": 0.0,
            }
        )
        return machine

    @property
    def offsets(self) -> Offsets:
        """Die Versätze, mit denen die nächste Bewegung rechnet."""
        return Offsets(
            COORDINATE_SYSTEMS.index(self.active_wcs) + 1,
            (self.origin["x"], self.origin["y"], self.origin["z"]),
            g92=self.g92,
            tool=(self.tool_side_mm, 0.0, self.tool_length_mm),
        )

    def basis(self) -> MachineBasis:
        x, y, z = (self.positions[axis] for axis in ("x", "y", "z"))
        return MachineBasis(
            state=self.read_state(),
            revision=self.revision,
            program_path=cast(str | None, self.program["path"]),
            start=StartState(
                (x, y, z),
                self.offsets,
                self.tool_number,
                next((tool for tool in self.tools.tools if tool.number == self.tool_number), None),
            ),
            overrides=dict(self.overrides),
            rpm_word=self.rpm_word,
            spindle_is_on=self.spindle_direction != "stopped",
            tools={tool.number: tool for tool in self.tools.tools},
            aborted_change=self.aborted_change,
            run_interrupted=self.run_interrupted,
            parameters=self.parameters,
            zero=self._zero(),
            finished_command=self.finished_command,
            tool_told=self.tool_told,
            ini=b"",
        )

    def _zero(self) -> ZeroPoints:
        """Auch die anderen Nullpunktsysteme behalten, was dort zuletzt galt."""
        stored = ZeroPoints.read(self.parameters)
        zero = ZeroPoints({**stored.values, **self._origins}).with_offsets(self.offsets)
        self._origins |= {number: zero[number] for number in numbers_of(zero.system)}
        self.zero_history.follow(zero)
        return zero

    @property
    def tools_in_linuxcnc(self) -> ToolsInUse | None:
        return self.tools if self.control_state == "connected" else None

    def save_notes(self) -> str | None:
        return self.zero_problem

    def write_tool_file(self, content: bytes) -> bytes:
        previous, self.tool_file = self.tool_file, content
        self.tool_files.append(content)
        return previous

    def drain_events(self) -> list[dict[str, object]]:
        events, self.events = self.events, []
        return events

    def drain_telemetry_events(self) -> list[dict[str, object]]:
        events, self.telemetry_events = self.telemetry_events, []
        return events

    def snapshot(self) -> dict[str, object]:
        """Liefere den Status ohne die Felder, die der Service ergänzt."""
        status = self._complete_status()
        return {name: value for name, value in status.items() if name not in self.unreadable_fields}

    def _complete_status(self) -> dict[str, object]:
        connected = self.control_state == "connected"
        activity = self.activity if connected else self._activity_without_control()
        power = {"estop": "estop", "off": "off"}.get(activity, "on")
        failure = self.control_failure
        return {
            "activity": activity,
            "machine_state": power if connected else "off",
            "mode": "manual",
            "homed": dict(self.homed),
            "position": {
                "machine": dict(self.positions),
                "work": dict(self.positions),
                "dtg": {"x": 0.0, "y": 0.0, "z": 0.0},
                "shifted": any(self.g92),
            },
            "z_lock": self.z_lock,
            "setup": self.setup,
            "active_wcs": self.active_wcs,
            "tool": {
                "number": self.tool_number,
                "length_offset_active": self.tool_length_mm != 0,
                "length_offset_mm": self.tool_length_mm,
                "doubtful_numbers": [],
                "confirmed": self.tool_told,
                "last_number": None,
            },
            "overrides": dict(self.overrides),
            "spindle": spindle_field(
                {
                    "direction": self.spindle_direction,
                    "rpm_set": 0.0,
                    "switched_at": self.spindle_switched_at,
                },
                SpindleTelemetry(
                    current_a=2.4,
                    temp_c=36.5,
                    fault_code=0,
                    fault_text="Kein Umrichterfehler",
                    link="sim",
                    measured_at=1.0,
                    **self.measured,
                ),
            ),
            "program": dict(self.program),
            "active_gcodes": [],
            "active_mcodes": [],
            "feed_rate_set": self.feed_rate_set,
            "io": {
                "limits": copy.deepcopy(self.limits),
                "drive_faults": {"x": None, "y": None, "z": None},
                "spindle_fault": None,
                "spindle_at_speed": None,
                "estop_feedback": self.estop_closed,
                "spindle_enable": False,
                "warnings": [],
                "terminals": copy.deepcopy(self.terminals),
            },
            "probing": {
                "running": self.probing["running"],
                "jog_limit_mm_min": self.probing["jog_limit_mm_min"],
                "touching": self.probing["touching"],
                "probe": {"tool": 99, "tripped": "probe" in self.tripped, "proven": True},
                "toolsetter": {"tripped": "toolsetter" in self.tripped, "proven": True},
            },
            "link": {
                "service": "connected",
                "linuxcnc": self.control_state,
                "linuxcnc_failure": failure.as_document() if failure is not None else None,
                "hostmot2": "sim",
                "modbus": "sim",
            },
            "release": {
                "granted": connected and power == "on",
                "heartbeat": connected,
                "card": None,
                "drives": None,
                "estop_chain": power != "estop",
            },
        }

    # ---- Handgriffe für Tests -------------------------------------------------------------------

    @property
    def names(self) -> list[str]:
        """Nur die Namen der empfangenen Kommandos."""
        return [name for name, _ in self.requests]

    def ends_probing(
        self,
        *contacts: tuple[str, str, tuple[float, float, float]],
        failure: str | None = None,
    ) -> None:
        """Der Ablauf ist zu Ende. Jede Berührung nennt Achse, Richtung und Lage der Spindel."""
        self.activity = "idle"
        self.probing |= {
            "running": None,
            "failure": failure,
            "contacts": [
                {"axis": axis, "direction": way, "at": dict(zip("xyz", at, strict=True))}
                for axis, way, at in contacts
            ],
        }

    def fail(self, cause: str = "milltask hat sich beendet.") -> None:
        """Lass die Steuerung ausfallen, so wie die Aufsicht es meldet."""
        self.control_state = "failed"
        self.control_failure = ControlFailure(cause, during="operation")
        self.events.append(process_event("control_failed", cause))

    def _activity_without_control(self) -> Activity:
        return "starting" if self.control_state == "starting" else "failed"

    def _take_effect(self, name: str, params: Mapping[str, object]) -> None:
        if name == "machine.enable" and self.activity in {"off", "estop"}:
            self.activity = "idle"
        elif name in {"machine.disable", "machine.park_and_disable"}:
            self.activity = "off"
        elif name == "setup.enter":
            self.activity = "setup"
            self.setup = {"moving": None, "moved_mm": {"x": 0.0, "y": 0.0, "z": 0.0}}
        elif name == "setup.leave" and self.setup is not None:
            self.activity, self.setup = "idle", None
        elif name == "axis.home":
            self.homed = {"x": True, "y": True, "z": True}
        elif name == "jog.start":
            self.activity = "jogging"
        elif name == "jog.stop":
            if self.activity == "jogging":  # Ausgeschaltet bleibt sie aus.
                self.activity = "idle"
        elif name == "override.set":
            self.overrides[str(params["target"])] = float(str(params["value"]))
        elif name == "tool.table.update":
            self.tools = ToolsInUse(tools_from(cast(list[dict[str, Any]], params["tools"])))
        elif name in {"wcs.set_active", "wcs.zero_axis"}:
            self.active_wcs = str(params["wcs"])
            if name == "wcs.zero_axis" and self.follows_the_button:
                axis, number_mm = str(params["axis"]), cast(float, params["position_mm"])
                spindle = self.basis().start.spindle
                length_mm = spindle.length_mm if spindle is not None and axis == "z" else 0.0
                self.origin[axis] = self.positions[axis] - length_mm - number_mm
        elif name == "tool.set_in_spindle":
            self.tool_number, self.tool_told = cast(int, params["tool"]), True
            self.tool_length_mm = cast(float, params["length_mm"])
        elif name == "wcs.take_back":
            place, values = str(params["place"]), cast(Mapping[str, float], params["values"])
            self._origins |= zip(PLACES[place], values.values(), strict=True)
            if place == self.active_wcs:
                self.origin = {axis: values[axis] for axis in ("x", "y", "z")}
        elif name == "program.load":
            self.program.update(state="loaded", mode=None, **params, line=None, travelled_mm=0.0)
        elif name == "program.set_single_block":
            self.program["single_block"] = params["enabled"]
        elif name in {"program.start", "program.resume"}:
            self.activity = "program"
            self.program["state"] = "active"
            if name == "program.start":
                self.program.update(mode=params["mode"], line=None, travelled_mm=0.0)
        elif name == "program.pause":
            self.activity = "program_paused"
        elif name == "program.stop" and self.program["state"] == "active":
            self.activity, self.program["state"] = "idle", "aborted"
        elif name == "tool_change.confirm":
            self.activity, self.tool_change = "program", None
        elif name in PROBING_ACTIONS:
            self.activity = "probing"
            self.probing |= {
                "number": self.probing["number"] + 1,
                "running": name.removeprefix("probe."),
                "contacts": [],
                "failure": None,
            }
        elif name == "probe.apply":
            self.active_wcs = str(params["wcs"])
            self.origin = {**self.origin, **cast(Mapping[str, float], params["zero"])}
            self.parameters_version += 1


class FakePreviews:
    """Vorschauen ohne LinuxCNC. Was herauskommt, bestimmt der Test."""

    def __init__(self) -> None:
        self.jobs: list[PreviewJob] = []
        self.purposes: list[Purpose] = []
        self.summary = Summary((Extent(0.0, 10.0), Extent(0.0, 10.0), Extent(-10.0, 0.0)))
        self.route: Sequence[tuple[float, ...]] = ((1, 10.0, 1.0, 0.0, 0.0),)
        """Je Pfad Zeile, Länge, Vorschub-, Eilgang- und Verweilzeit."""
        self.error: PreviewError | PreviewOutdatedError | None = None
        self.meanwhile: Callable[[], Awaitable[object]] | None = None
        """Was geschieht, während die Vorschau rechnet."""
        self.way: Callable[[ZeroPoints], object] = way_in_the_system_that_holds
        """Wohin das Programm führe, wenn diese Nullpunkte gälten."""
        self.whereabouts: Callable[[PreviewJob], Whereabouts] = lambda _: Whereabouts()
        """Wo es fräst und woran es dabei vorbeifährt."""
        self.cannot_compare: PreviewError | PreviewOutdatedError | None = None
        self._directory = tempfile.TemporaryDirectory()

    async def render(self, job: PreviewJob, purpose: Purpose) -> Preview:
        if job.other_starts:
            return self._compared(job)
        self.jobs.append(job)
        self.purposes.append(purpose)
        if self.meanwhile is not None:
            await self.meanwhile()
        if self.error is not None:
            raise self.error
        directory = Path(self._directory.name)
        with (directory / ROUTE_FILE).open("wb") as file:
            array("f", [value for row in self.route for value in row]).tofile(file)
        (directory / DOCUMENT_FILE).write_text(f'{{"program": "{job.name}"}}', encoding="ascii")
        summary = replace(self.summary, whereabouts=self.whereabouts(job))
        return Preview(job.key, directory / DOCUMENT_FILE, directory / ROUTE_FILE, summary)

    def _compared(self, job: PreviewJob) -> Preview:
        """Antworte wie der Vorschauprozess: Fährt es von den entscheidenden Ständen aus genauso,
        zählt keiner."""
        if self.cannot_compare is not None:
            raise self.cannot_compare
        here = self.way(ZeroPoints.read(job.parameters).with_offsets(job.start.offsets))
        same = [
            here == self.way(ZeroPoints.read(other.parameters).with_offsets(other.offsets))
            for other in job.other_starts
        ]
        is_same = all(same[: job.decisive_starts])
        differences = tuple(None if is_same or equal else 1 for equal in same)
        summary = replace(self.summary, differences=differences)
        return Preview(job.key, Path(), Path(), summary)

    async def close(self) -> None:
        """Der echte Dienst beendet hier seine Prozesse."""


def way_in_the_system_that_holds(zero: ZeroPoints) -> object:
    """So fährt ein Programm, das selbst nichts wählt, setzt oder verschiebt.

    Zwei Systeme liegen hier nie aufeinander.
    """
    system = zero.system
    return system, _rounded((*zero.zero_of(system), zero[rotation_number(system)]))


def way_without_shift(system: int = 0) -> Callable[[ZeroPoints], object]:
    """So fährt eines, das mit ``G52 X0 Y0 Z0`` beginnt, und mit ``G55``, wenn es 2 heißt."""

    def way(zero: ZeroPoints) -> object:
        alone = zero.taking(SHIFTS, ZeroPoints())
        return _rounded(alone.zero_of(system or zero.system))

    return way


def way_in(system: int) -> Callable[[ZeroPoints], object]:
    """So fährt eines, das selbst dieses System wählt."""
    return lambda zero: _rounded(zero.zero_of(system))


def _rounded(values: Iterable[float]) -> tuple[float, ...]:
    return tuple(round(value, 3) for value in values)


def all_proofs(profile: MachineProfile) -> dict[str, Proof]:
    """An dieser Maschine ist alles nachgewiesen."""
    return {
        item.id: Proof("2027-01-01T08:00:00.000Z", "CB", "gesehen", item.basis)
        for item in items_of(profile)
    }


def command_service(
    control: FakeMachineControl,
    profile: MachineProfile | None = None,
    programs: ProgramStore | None = None,
    *,
    previews: FakePreviews | None = None,
    tools: ToolTableStore | None = None,
    proven: bool = True,
) -> MachineCommandService:
    """Baue den Kommandodienst über einer nachgebildeten Maschine.

    Mit ``proven`` ist an einer Karte die Inbetriebnahme schon fertig, wie im Betrieb (ADR-0042).
    """
    if proven and profile is not None:
        control.notes.change(proofs=all_proofs(profile))
    return MachineCommandService(
        control,
        profile or load_profile(_SIM_PROFILE),
        programs or ProgramStore(_NO_PROGRAMS),
        previews or FakePreviews(),  # type: ignore[arg-type]
        tools,
    )


class FakeService(MachineCommandService):
    """Der echte Kommandodienst über einer nachgebildeten Maschine, für Tests der Verbindung."""

    def __init__(
        self,
        control: FakeMachineControl | None = None,
        *,
        tools: ToolTableStore | None = None,
    ) -> None:
        self.control = control or FakeMachineControl()
        self.closed = False
        self.frozen_since: float | None = None
        """Seit wann von der Maschine nichts Neues kommt."""
        super().__init__(
            self.control,
            load_profile(_SIM_PROFILE),
            ProgramStore(_NO_PROGRAMS),
            FakePreviews(),  # type: ignore[arg-type]
            tools,
        )

    @property
    def measured_at(self) -> float:
        """Im Betrieb nennt das die Aufsicht."""
        return time.monotonic() if self.frozen_since is None else self.frozen_since

    async def close(self) -> None:
        """Im Betrieb beendet hier die Aufsicht die Steuerung."""
        self.closed = True


def validate_snapshot(snapshot: Mapping[str, object]) -> None:
    """Prüfe einen Status so, wie ihn eine neue Verbindung bekäme: vollständig und lesbar."""
    network = {"state": "closed", "address": None, "cause": None}
    access = {"role": "operator", "network": network}
    _VALIDATOR.validate_status(
        {
            "v": 1,
            "type": "status",
            "seq": 0,
            "full": True,
            "sent_at": 0,
            "data": {**snapshot, "invalid": [], "access": access},
        }
    )


def validate_event(event: Mapping[str, object]) -> None:
    """Prüfe ein Ereignis. Seine Nummer bekommt es erst beim Verteilen."""
    _VALIDATOR.validate_event({**event, "number": 1})


def process_event(
    name: str, message: str, severity: str = "error", data: Mapping[str, object] | None = None
) -> dict[str, object]:
    """Erzeuge ein Ereignis des Maschinenprozesses und prüfe es gegen den Vertrag."""
    event: dict[str, object] = {
        "v": 1,
        "type": "event",
        "name": name,
        "severity": severity,
        "message": message,
    }
    if data is not None:
        event["data"] = dict(data)
    _VALIDATOR.validate_machine_process(event)
    return event


def stored_programs(directory: Path, *names: str, lines: int = 8) -> ProgramStore:
    """Lege Programme mit so vielen Zeilen ab."""
    store = ProgramStore(directory / "programs")
    for name in names:
        store.put(name, "G0 X1\n" * (lines - 1) + "M2\n")
    return store


async def start_program(
    service: MachineCommandService, confirmed: Sequence[str] = (), mode: RunMode = "normal"
) -> dict[str, object]:
    """Prüfe und starte das geladene Programm."""
    checked = await execute(service, "program.check", {"mode": mode})
    assert checked["status"] == "accepted", checked
    return await execute(service, "program.start", start_params(checked, confirmed))


def start_params(checked: Mapping[str, object], confirmed: Sequence[str] = ()) -> dict[str, object]:
    """Baue aus der Antwort auf ``program.check`` die Parameter für den Start."""
    check = checked["data"]
    assert isinstance(check, dict)
    return {"check_id": check["check_id"], "mode": check["mode"], "confirmed": list(confirmed)}


async def execute(
    service: MachineCommandService,
    action: str,
    params: Mapping[str, object] | None = None,
    client: str = "ui",
    arrived_at: float | None = None,
) -> dict[str, object]:
    """Führe ein Kommando so aus, wie es über die Verbindung käme, mit Prüfung beider Seiten.

    Wie die Oberfläche nennt es beim Speichern der Werkzeugtabelle den Stand, den sie gerade zeigt.
    """
    if action == "tool.table.update":
        params = {"based_on": service.snapshot()["tool_table_checksum"], **(params or {})}
    elif action == "program.check":
        params = {"mode": "normal", **(params or {})}
    command = {
        "v": 1,
        "type": "command",
        "id": "test",
        "action": action,
        "params": dict(params or {}),
    }
    _VALIDATOR.validate_command_request(command)
    response = await service.execute(command, client, arrived_at or time.monotonic())
    _VALIDATOR.validate_command_response(response)
    if action == "program.check" and response["status"] == "accepted":
        _VALIDATOR.validate_program_check(response["data"])
    return response
