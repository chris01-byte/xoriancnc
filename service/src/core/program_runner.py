"""Lädt, prüft, startet und verfolgt das Programm der Maschine (ADR-0026).

Hier kommen Laufkopie, Vorschau, Startprüfung und Fortschritt zusammen. Was LinuxCNC tut, sagt
allein der Maschinenprozess.
"""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Final, Protocol, cast

from config.profile import MachineProfile
from core.errors import CommandRejectedError
from core.machine.control import Answer
from core.machine_notes import MachineNotes
from core.preview.job import (
    Dynamics,
    OtherStart,
    PreviewError,
    PreviewJob,
    StartState,
    Summary,
    Vector,
)
from core.preview.program_text import (
    SpindleUse,
    line_that_probes,
    line_that_releases_the_brake,
    may_shift,
    spindle_use,
)
from core.preview.service import Preview, PreviewOutdatedError, PreviewService
from core.program_check import (
    Finding,
    Origin,
    ProgramCheck,
    Situation,
    WayOut,
    asks_about_the_height,
    find_problems,
    has_asked_about_the_table,
    name_of,
    other_parts,
    seconds_of,
    timestamp,
    tools_of,
)
from core.program_store import ProgramStore
from core.route import Route, RouteTracker
from core.run_beginning import (
    at_the_beginning,
    way_out,
    why_no_dry_run,
    why_not_from_there,
)
from core.run_copy import RunCopies, RunCopy, SourceWatch
from core.state_machine import (
    AXES,
    COORDINATE_SYSTEMS,
    Activity,
    AxisName,
    MachineState,
    RunMode,
    check_command,
)
from core.tool_data import AbortedChange, ToolData, ToolsInUse, wrong_axes
from core.unsafe_code import first_unsafe_line
from core.work_place import Meeting, Program, Whereabouts, is_beside_an_edge, zero_in
from core.zero_history import Cause, Change, ZeroHistory
from core.zero_points import (
    Confirmed,
    Known,
    LastingShift,
    SystemUse,
    ZeroPointMemory,
    ZeroPoints,
    numbers_of,
    origin_number,
)
from core.zero_questions import (
    Leftover,
    Scene,
    another_than_by_hand,
    explain,
    goes_without_shift,
    leftovers,
    no_start_with_shift,
    that_matter,
)
from core.zeroed_with import OtherLength, ZeroedWith, accept, shortened, with_new

# Mehrere Bediengeräte dürfen gleichzeitig prüfen. Gemerkt sind nur Prüfungen, die noch gelten.
_REMEMBERED_CHECKS: Final = 20
# Solange sich noch etwas tut, ist offen, welche Vorschau danach gilt.
_CHANGING: Final[frozenset[Activity]] = frozenset({"moving", "homing", "jogging"})

Send = Callable[[str, Mapping[str, object], float | None], Awaitable[Answer]]


@dataclass(frozen=True)
class MachineBasis:
    """Der Stand der Maschine, auf den sich Vorschau und Startprüfung stützen.

    SAFETY: Position, zero point, tool, ``finished_command``, ``aborted_change`` and ``revision``
    come from one and the same status. Files are read afterwards. If a command changes something in
    between, ``revision`` is outdated, and the machine process refuses the start.
    """

    state: MachineState
    revision: int
    program_path: str | None
    """Die Datei, die LinuxCNC offen hat."""
    start: StartState
    overrides: Mapping[str, float]
    rpm_word: float
    """Die zuletzt genannte Drehzahl. Ohne ein S läuft die Spindel mit ihr an."""
    spindle_is_on: bool
    tools: Mapping[int, ToolData]
    """Die Werkzeuge, mit denen LinuxCNC rechnet, nach ihrer Nummer."""
    aborted_change: AbortedChange | None
    run_interrupted: bool
    """Der letzte Lauf endete, bevor sein Programm zu Ende war."""
    parameters: bytes
    zero: ZeroPoints
    """Alle Nullpunkte, die jetzt gelten."""
    finished_command: object
    """Kennung der MDI-Zeile oder des Programms, das zuletzt bis zu seinem Ende gelaufen ist."""
    tool_told: bool
    """Seit dem Start der Steuerung steht fest, was in der Spindel steckt."""
    ini: bytes

    @property
    def wrong_axes(self) -> frozenset[int]:
        """Nenne die Achsen, in denen es daneben ginge, jetzt zu nullen, 0 für X."""
        return wrong_axes(self.start.offsets.tool, self.start.spindle, self.aborted_change)


class ProgramMachine(Protocol):
    """Was dieser Dienst von der Steuerung braucht."""

    def basis(self) -> MachineBasis:
        """Lies den jetzigen Stand. Ohne bereite Steuerung mit Platzhaltern."""

    @property
    def revision(self) -> int | None:
        """Nenne den Stand, für den eine Startprüfung jetzt gälte, ``None`` ohne Steuerung."""

    @property
    def tools(self) -> ToolsInUse:
        """Nenne die Werkzeuge, mit denen LinuxCNC rechnet."""

    @property
    def parameters_version(self) -> int:
        """Zähle die Änderungen an Nullpunkten."""

    @property
    def zero_points(self) -> ZeroPointMemory:
        """Nenne das Gedächtnis für die Nullpunkte, die der Bediener kennt."""

    @property
    def zero_history(self) -> ZeroHistory:
        """Nenne den Verlauf der Nullpunkte."""

    @property
    def notes(self) -> MachineNotes:
        """Nenne, was sich der Service sonst zur Maschine merkt."""


@dataclass(frozen=True)
class _Checked:
    """Eine Prüfung und alles, was der Start daraus braucht."""

    check: ProgramCheck
    job: PreviewJob
    route: Route | None
    confirmed: Confirmed
    """Das bestätigt der Bediener, wenn er so startet."""
    cuts_in: tuple[str, ...] = ()
    """In diesen Nullpunktsystemen fräst es, soweit das feststeht."""
    work: Whereabouts | None = None
    """Wo es arbeitet, soweit das feststeht."""
    shortened: tuple[OtherLength, ...] = ()
    """Mit diesen Werkzeugen rechnet LinuxCNC kürzer als beim Nullen, und er bestätigt es."""

    @property
    def is_real(self) -> bool:
        """Melde, ob dabei gefräst wird. Sonst merkt sich der Service nichts davon."""
        return self.check.mode != "z_locked"

    @property
    def confirmed_by_running(self) -> Confirmed:
        """Nenne, was der Bediener weiß, wenn es bis zu seinem Ende läuft.

        SAFETY: After a dry run only what stood in the dialog. He has not seen how deep it goes.
        """
        confirmed = self.confirmed
        return confirmed if self.is_real else replace(confirmed, learned=confirmed.until_then)


@dataclass
class _Run:
    """Der letzte Lauf des geladenen Programms."""

    job: PreviewJob
    tracker: RouteTracker | None
    preview_revision: int
    """Zu dieser Vorschau gehört ``tracker.index``."""
    checked: _Checked
    """Damit ist er gestartet."""
    progress: float | None = field(default=0.0)


def without_own_delay(sent_at: float | None, began_at: float) -> float | None:
    """Zähle nicht als Verspätung, was der Service seit ``began_at`` selbst gebraucht hat.

    Der Maschinenprozess verwirft Kommandos, die lange unterwegs waren. Eine langsame Festplatte
    ließ so kein Speichern der Werkzeugtabelle und kein Laden mehr zu.
    """
    return None if sent_at is None else sent_at + time.monotonic() - began_at


def _where_it_works(uses: Sequence[SystemUse]) -> SystemUse:
    """Nenne das erste Nullpunktsystem, in dem ein Programm fräst. Tut es das nirgends, das erste
    überhaupt."""
    return next((use for use in uses if use.cuts), uses[0])


class ProgramRunner:
    """Hält höchstens ein Programm, seine Laufkopie und seinen letzten Lauf."""

    def __init__(
        self,
        machine: ProgramMachine,
        profile: MachineProfile,
        programs: ProgramStore,
        copies: RunCopies,
        previews: PreviewService,
        send: Send,
        missing_proofs: Callable[[], tuple[str, ...]] = tuple,
    ) -> None:
        """``missing_proofs`` nennt die Seiten der Inbetriebnahme, auf denen noch etwas fehlt."""
        self._missing_proofs = missing_proofs
        self._machine = machine
        self._profile = profile
        self._programs = programs
        self._copies = copies
        self._previews = previews
        self._send = send
        self._copy: RunCopy | None = None
        self._source: SourceWatch | None = None
        self._unsafe: tuple[int, str] | None = None
        self._checks: OrderedDict[str, _Checked] = OrderedDict()
        self._run: _Run | None = None
        self._running = False
        self._loading = asyncio.Lock()
        self._preview_revision = 0
        self._shown_context: object = None
        self._shown_jobs: set[str] = set()
        """Aufträge, deren Vorschau unter der jetzigen Nummer schon jemand bekommen hat."""

    # ---- Laden, prüfen, starten --------------------------------------------------------------

    @property
    def copy(self) -> RunCopy | None:
        """Nenne die Laufkopie des geladenen Programms."""
        return self._copy

    async def load(self, name: str, sent_at: float | None) -> None:
        """Lege die Laufkopie an und lass LinuxCNC sie öffnen."""
        # SAFETY: One after the other. A second load, from another device or a bouncing touch
        # screen, otherwise removed the copy that LinuxCNC had just opened for the first.
        async with self._loading:
            began_at = time.monotonic()
            # SAFETY: A disk can take seconds to answer. Meanwhile stops have to get through.
            text = await asyncio.to_thread(self._programs.read, name)
            source = await asyncio.to_thread(self._programs.path_for, name)
            unsafe = await asyncio.to_thread(first_unsafe_line, text)
            copy = self._copies.create(name, text.encode("utf-8"), source)
            opened = {"name": name, "path": str(copy.path)}
            try:
                await self._send("program.load", opened, without_own_delay(sent_at, began_at))
            except CommandRejectedError:
                self._copies.remove(copy)
                raise
            self._copy = copy
            self._copies.keep_only(copy)
            self._source = SourceWatch(copy, time.monotonic)
            self._unsafe = unsafe
            self._run, self._running = None, False
            self._checks.clear()
            self._new_preview()

    async def check(
        self, basis: MachineBasis, stored: Iterable[ToolData], mode: RunMode
    ) -> dict[str, object]:
        """Prüfe das geladene Programm von diesem Stand der Maschine aus, so wie es laufen soll.

        ``stored`` sind die Werkzeuge, wie sie in der Werkzeugtabelle stehen.
        """
        copy = self._copy
        reason = check_command("program.check", basis.state)
        if reason is not None:
            raise CommandRejectedError(reason)
        if copy is None or str(copy.path) != basis.program_path:
            # SAFETY: What is checked has to be what LinuxCNC has open. If the answer to a load
            # got lost, it may have a newer version than this service knows of.
            raise CommandRejectedError("program_not_loaded")
        zero = basis.zero
        known = self._machine.zero_points.look(zero, basis.finished_command)
        job = self._job(copy.name, copy.content, basis)
        result: Summary | PreviewError
        from_here: Summary | PreviewError | None = None
        if mode != "normal":
            # SAFETY: Everything below counts from where LinuxCNC will begin to read it.
            from_here = await self._look_at(job)
            start = at_the_beginning(basis.start, mode, from_here)
            basis = replace(basis, start=start, run_interrupted=False)
            job = self._job(copy.name, copy.content, basis)
        route: Route | None = None
        try:
            preview = await self._previews.render(job, "check")
            result = preview.summary
            if isinstance(from_here, Summary):
                # Ob es an der Stelle nullt, an der das Werkzeug jetzt steht, sieht man nur von
                # hier aus. Über dem ersten Schnitt sieht auch manches andere so aus.
                result = replace(result, zero_from_start_line=from_here.zero_from_start_line)
            route = await self._route_of(preview, job)
        except PreviewError as error:
            result = error
        except PreviewOutdatedError:
            raise CommandRejectedError("check_outdated") from None
        about_shift = await self._about_shift(job, result, zero)
        is_blocked = about_shift is not None and about_shift.blocks
        if not is_blocked:
            asked, is_compared = await self._what_matters(job, result, zero, known)
        else:  # Erst muss sie weg. Was sonst anders ist, fragt die nächste Prüfung.
            asked, is_compared = [], False
        work = result.whereabouts if isinstance(result, Summary) else None
        # Mit einer Verschiebung, die erst weg muss, startet es nicht, und ohne sie fährt es
        # woanders.
        meetings = () if is_blocked or work is None else work.meetings
        helps = await self._way_out(copy, basis, mode, result, meetings)
        if self._copy is not copy:
            raise CommandRejectedError("check_outdated", "Inzwischen ist ein Programm neu geladen.")
        is_guess = isinstance(result, PreviewError)
        # Ohne Vorschau spricht am meisten dafür, dass es dort arbeitet, wo die Maschine ist.
        uses = (
            (SystemUse(zero.system, 1, is_chosen=False),)
            if isinstance(result, PreviewError)
            else result.systems
        )
        by_hand = another_than_by_hand(uses, known, is_guess=is_guess)
        is_only_question = len(asked) == 1 and by_hand is None
        scene = Scene(
            zero,
            known,
            uses,
            is_guess=is_guess,
            is_only_question=is_only_question,
            changed_by=self._machine.zero_history.causes(zero),
        )
        about_zero_points = [Finding(one.code, explain(one, scene), line) for one, line in asked]
        if by_hand is not None:
            about_zero_points.append(Finding("wcs_changed", by_hand, _where_it_works(uses).line))
        if about_shift is not None:
            about_zero_points = [about_shift, *(() if is_blocked else about_zero_points)]
        if any(finding.code.startswith("shift_") for finding in about_zero_points):
            self._machine.zero_points.tells_about_shifts(zero)
        origin = self._origin(zero, uses)
        probe = None if self._profile.probe is None else self._profile.probe.tool
        zeroed_with = self._machine.notes.now.zeroed_with
        shorter = shortened(zeroed_with, zero, basis.tools, [use.system for use in uses])
        check = ProgramCheck(
            program=copy.name,
            revision=basis.revision,
            findings=find_problems(
                result,
                self._unsafe,
                self._profile.axes,
                basis.tools,
                Situation(
                    mode=mode,
                    about_the_beginning=self._about_the_beginning(copy, mode, from_here, result),
                    about_zero_points=tuple(about_zero_points),
                    stored_tools={tool.number: tool for tool in stored},
                    in_spindle=basis.start.tool,
                    last_tools=() if basis.tool_told else self._machine.notes.now.last_tools,
                    maybe_in=()
                    if basis.tool_told
                    else self._machine.notes.now.maybe_in(probe, is_real=self._profile.has_card),
                    aborted=basis.aborted_change,
                    run_interrupted=basis.run_interrupted,
                    shortened=shorter,
                    meetings=meetings,
                    missing_proofs=self._missing_proofs(),
                    way_out=helps,
                    spindle=self._profile.spindle,
                    rpm_word=basis.rpm_word,
                    spindle_is_on=basis.spindle_is_on,
                    probe_tool=probe,
                    brake_line=line_that_releases_the_brake(copy.content),
                    asks_of_the_spindle=spindle_use(copy.content)
                    if isinstance(result, PreviewError)
                    else SpindleUse(),
                ),
            ),
            origin=origin,
            axes=self._profile.axes,
            mode=mode,
            first_cut=None
            if work is None or work.first_cut is None
            else origin.in_the_program(*work.first_cut[:2]),
            other_parts=()
            if isinstance(result, PreviewError) or is_blocked
            else other_parts(
                job.known,
                result,
                [(use.system, zero_in(zero.offsets(use.system))) for use in result.systems],
                mode,
            ),
            extents=result.extents if isinstance(result, Summary) else None,
            tools=tools_of(result, basis.tools),
            tool_changes=_changes_in(result, mode),
            seconds=seconds_of(
                result, basis.overrides["feed"] / 100.0, basis.overrides["rapid"] / 100.0
            ),
        )
        for check_id, older in list(self._checks.items()):
            if older.check.revision != check.revision:
                del self._checks[check_id]
        numbers = [number for one, _ in asked for number in one.numbers]
        if is_compared:
            until_then = known.having_read(zero, numbers)
            learned = known.confirming(zero, numbers, uses)
        else:  # Was es benutzt, sagt nur der Vergleich.
            until_then = learned = known.having_read(zero)
        if isinstance(result, PreviewError):
            lasting = LastingShift() if may_shift(copy.content) else None
        else:
            lasting = result.lasting_shift
        confirmed = Confirmed(learned.after_shift(lasting), until_then.after_shift(lasting))
        cuts_in = tuple(
            COORDINATE_SYSTEMS[use.system - 1] for use in uses if use.cuts and not is_guess
        )
        self._checks[check.check_id] = _Checked(
            check, job, route, confirmed, cuts_in, work, shorter
        )
        while len(self._checks) > _REMEMBERED_CHECKS:
            self._checks.popitem(last=False)
        return check.as_document()

    @staticmethod
    def _about_the_beginning(
        copy: RunCopy,
        mode: RunMode,
        from_here: Summary | PreviewError | None,
        from_there: Summary | PreviewError,
    ) -> Finding | None:
        """Nenne, warum das Programm in dieser Laufart nicht geht."""
        if from_here is None:
            return None
        if mode == "z_locked":
            probes = (
                from_there.probing_line
                if isinstance(from_there, Summary)
                else line_that_probes(copy.content)
            )
            if (refusal := why_no_dry_run(probes)) is not None:
                return refusal
        return why_not_from_there(mode, from_here, from_there)

    async def _way_out(
        self,
        copy: RunCopy,
        basis: MachineBasis,
        mode: RunMode,
        from_here: Summary | PreviewError,
        meetings: Sequence[Meeting],
    ) -> WayOut:
        """Finde, was hilft, wenn das Werkzeug zu tief steht. Gerechnet wird nur, wenn es das tut.

        Wer danach „Sicher anfahren“ wählt, bekommt dieselbe Vorschau gleich.
        """
        asks = (
            mode == "normal"
            and isinstance(from_here, Summary)
            and asks_about_the_height(from_here, meetings, run_interrupted=basis.run_interrupted)
        )
        if not asks or isinstance(from_here, PreviewError):
            return "drive"
        if from_here.whereabouts.first_cut is None:
            return "drive"
        start = at_the_beginning(basis.start, "safe_approach", from_here)
        job = self._job(copy.name, copy.content, replace(basis, start=start))
        return way_out(from_here, await self._look_at(job))

    async def _look_at(self, job: PreviewJob) -> Summary | PreviewError:
        """Rechne die Vorschau von hier aus, auch wenn das Programm woanders beginnen wird."""
        try:
            return (await self._previews.render(job, "check")).summary
        except PreviewError as error:
            return error
        except PreviewOutdatedError:
            raise CommandRejectedError("check_outdated") from None

    async def _what_matters(
        self, job: PreviewJob, result: Summary | PreviewError, zero: ZeroPoints, known: Known
    ) -> tuple[Sequence[tuple[Leftover, int | None]], bool]:
        """Finde, was der Bediener anders kennt und das Programm woandershin führt, und die Zeile,
        ab der es das tut. Sage dazu, ob sich das wirklich vergleichen ließ.

        SAFETY: Whatever cannot be compared counts. A question too many is better than one too few.
        If a shift is in force here, the program goes without it (``_about_shift``).
        """
        found = leftovers(zero, known)
        everything = [(one, None) for one in found]
        if isinstance(result, PreviewError):
            return everything, False
        if not found:
            return [], True
        beliefs = known.beliefs
        states = (*beliefs, *(one.put_right for one in found))
        differences = await self._compare(job, states, decisive=len(beliefs))
        if differences is None:
            return everything, False
        altogether, single = differences[: len(beliefs)], differences[len(beliefs) :]
        return that_matter(found, altogether, single), True

    async def _about_shift(
        self, job: PreviewJob, result: Summary | PreviewError, zero: ZeroPoints
    ) -> Finding | None:
        """Sperre den Start, wenn das Programm wegen G52 oder G92 von vorher woandershin führe.

        SAFETY: One shift moves all the systems, it outlives the end of a program and the power, and
        what somebody means by it, no question could settle (ADR-0037). So nothing starts with it.
        Without a preview nobody can tell whether the program takes it back.
        """
        if not zero.is_shifted:
            return None
        differences = None
        if not isinstance(result, PreviewError):
            differences = await self._compare(job, (zero.without_shift,), decisive=1)
        line = None if differences is None else differences[0]
        if differences is None or line is not None:
            return Finding("shift_active", no_start_with_shift(zero), line)
        return Finding("shift_ignored", goes_without_shift(zero)) if any(zero.shift) else None

    async def _compare(
        self, job: PreviewJob, states: Iterable[ZeroPoints], *, decisive: int
    ) -> Sequence[int | None] | None:
        """Nenne je Stand die Zeile, ab der das Programm von ihm aus einen anderen Weg fährt als von
        hier. ``None``: Das ließ sich nicht vergleichen.

        ``decisive``: Fährt es von den ersten so vielen aus denselben, zählen die übrigen nicht.
        """
        tool = job.start.offsets.tool
        others = tuple(
            OtherStart(state.offsets(tool=tool), state.written_into(job.parameters))
            for state in states
        )
        comparison = replace(job, other_starts=others, decisive_starts=decisive)
        try:
            preview = await self._previews.render(comparison, "comparison")
        except PreviewError:
            return None
        except PreviewOutdatedError:
            raise CommandRejectedError("check_outdated") from None
        return preview.summary.differences

    def _origin(self, zero: ZeroPoints, uses: Sequence[SystemUse]) -> Origin:
        """Nenne den Nullpunkt, in dem das Programm zuerst fräst, auch wenn es ihn selbst wählt.

        SAFETY: Without a shift that is in force. No program goes with it, and shown here it told
        the very place where this one does not go (B-182).
        """
        first = _where_it_works(uses).system if uses else zero.system
        *position, rotation = (zero[number] for number in numbers_of(first))
        wcs = COORDINATE_SYSTEMS[first - 1]
        return Origin(
            wcs=wcs,
            position=dict(zip(AXES, position, strict=True)),
            rotation_deg=rotation,
            last_change=self._machine.zero_history.last_at(wcs),
        )

    async def _route_of(self, preview: Preview, job: PreviewJob) -> Route:
        """Lies die Pfade für den Fortschritt. Gleiche Prüfungen teilen sie sich."""
        for checked in self._checks.values():
            if checked.job.key == job.key and checked.route is not None:
                return checked.route
        return await asyncio.to_thread(Route.load, preview.route)

    def forget_parts(self, check_id: str, names: Collection[tuple[str | None, str]]) -> None:
        """Vergiss die Teile aus dieser Prüfung, die so heißen. Sie stehen nicht mehr auf dem Tisch.

        SAFETY: Nobody can look whether that is true. So it takes exactly those whose names somebody
        has read, and never the part of this program.
        """
        checked = self._checks.get(check_id)
        if checked is None or checked.check.revision != self._machine.revision:
            raise CommandRejectedError("check_outdated")
        named = checked.check.other_parts
        if not {name_of(part) for part in named}.issuperset(names):
            raise CommandRejectedError("invalid_params", "Diese Teile nennt die Prüfung nicht.")
        gone = [part for part in named if name_of(part) in names]
        notes = self._machine.notes
        notes.change(places=notes.now.places.without(gone))

    async def start(self, params: Mapping[str, object], sent_at: float | None) -> None:
        """Starte, was geprüft ist, und nur das."""
        checked = self._checks.get(str(params["check_id"]))
        if checked is None or checked.check.revision != self._machine.revision:
            # Verbindlich vergleicht der Maschinenprozess. Hier geht es um die richtige Antwort:
            # Ein Befund von vorhin sagt nichts mehr.
            raise CommandRejectedError("check_outdated")
        mode = checked.check.mode
        if params["mode"] != mode:
            # SAFETY: Somebody has looked at the findings of a dry run, and the questions about the
            # depth are not among them.
            raise CommandRejectedError("check_outdated", "Geprüft ist eine andere Laufart.")
        # SAFETY: The interface greys out the button, but this is what keeps the program from
        # starting.
        blocking = checked.check.blocking
        if blocking is not None:
            raise CommandRejectedError("start_blocked", blocking.text)
        open_finding = checked.check.unconfirmed(cast(list[str], params["confirmed"]))
        if open_finding is not None:
            raise CommandRejectedError("confirmation_required", open_finding.text)
        # Alles, was zu bestätigen war, ist jetzt bestätigt.
        confirmed = {finding.code for finding in checked.check.findings}
        order = {
            "revision": checked.check.revision,
            "checked_range": checked.check.checked_range,
            "tool_confirmed": "tool_change_aborted" in confirmed,
            "height_confirmed": "low_start" in confirmed,
            "mode": mode,
            "begin_at": None
            if mode != "safe_approach"
            else dict(zip("xy", checked.job.start.position_mm, strict=False)),
        }
        # SAFETY: Before it is sent. Even if the answer gets lost, the program may run, and what it
        # changes then is not the doing of the operator.
        zero_points, history = self._machine.zero_points, self._machine.zero_history
        name = checked.check.program
        zero_points.program_begins(checked.confirmed_by_running)
        history.begins(Cause("program", name))
        notes = self._machine.notes
        places = notes.now.places
        if checked.is_real:
            program = Program.of(name, checked.job.program)
            has_looked = has_asked_about_the_table(checked.check.findings)
            notes.change(places=places.with_begun(checked.work, program, has_looked=has_looked))
        try:
            answer = await self._send("program.start", order, sent_at)
        except CommandRejectedError as error:
            if not error.begun:
                zero_points.refused()
                history.refused()
                notes.change(places=places)
            raise
        self._checks.clear()
        zero_points.accepted(answer.id)
        if checked.is_real:
            notes.remember_program(name, checked.cuts_in)
        if self._shown_jobs - {checked.job.key}:
            # Mindestens ein Bediengerät zeigt eine Bahn von woanders.
            self._new_preview()
        tracker = RouteTracker(checked.route) if checked.route is not None else None
        self._run = _Run(
            checked.job,
            tracker,
            self._preview_revision,
            checked,
            None if tracker is None else 0.0,
        )
        self._running = True

    def touches(self, wcs: str, axis: AxisName, number_mm: float) -> None:
        """Jemand hat eben mit dem Werkzeug genullt: Die Achse ist hier ``number_mm``. Es steht also
        an diesem Teil, und seine Länge steckt im Nullpunkt von Z."""
        basis, notes = self._machine.basis(), self._machine.notes
        x, y, z = basis.start.position_mm
        tool = basis.start.spindle or ToolData(basis.start.tool, 0.0, 0.0)
        system = COORDINATE_SYSTEMS.index(wcs) + 1
        places = notes.now.places.with_touch(
            system,
            zero_in(basis.zero.offsets(system)),
            (x, y, z - tool.length_mm),
            is_top=axis == "z",
            is_edge=axis != "z" and is_beside_an_edge(number_mm),
            radius_mm=tool.diameter_mm / 2,
            tool=None if tool.length_mm else tool.number,
        )
        notes.change(places=places)
        if axis == "z":
            origin_mm = basis.zero[origin_number(system, 2)]
            length_mm = basis.start.offsets.tool[2]
            new = ZeroedWith(system, origin_mm, basis.start.tool, length_mm)
            notes.change(zeroed_with=with_new(notes.now.zeroed_with, new))

    def probed(self, wcs: str, tool: ToolData, contacts: Iterable[tuple[AxisName, Vector]]) -> None:
        """Jemand hat eben eine angetastete Stelle übernommen. Dort steht also ein Teil, und so hoch
        ist es. ``contacts`` sind Achse und Lage der Spindel bei jeder Berührung."""
        basis, notes = self._machine.basis(), self._machine.notes
        system = COORDINATE_SYSTEMS.index(wcs) + 1
        zero = zero_in(basis.zero.offsets(system))
        for axis, (x, y, z) in contacts:
            places = notes.now.places.with_touch(
                system,
                zero,
                (x, y, z - tool.length_mm),
                is_top=axis == "z",
                is_edge=axis != "z",
                radius_mm=tool.diameter_mm / 2,
                tool=None if tool.length_mm else tool.number,
            )
            notes.change(places=places)
            if axis == "z":
                origin_mm = basis.zero[origin_number(system, 2)]
                new = ZeroedWith(system, origin_mm, tool.number, tool.length_mm)
                notes.change(zeroed_with=with_new(notes.now.zeroed_with, new))

    def touched_by_mistake(self, change: Change) -> None:
        """Jemand hat diese Änderung zurückgenommen. Hat er damit Z genullt, stand die Spitze
        vielleicht gar nicht auf seinem Teil."""
        notes = self._machine.notes
        by_hand = change.cause.kind in {"button", "probe"}
        if not by_hand or change.place not in COORDINATE_SYSTEMS:
            return
        system = COORDINATE_SYSTEMS.index(change.place) + 1
        if origin_number(system, 2) in change.numbers:
            notes.change(places=notes.now.places.with_zero_taken_back(system))

    def source_changed(self, name: str) -> None:
        """Eine gespeicherte Datei ist neu, geändert oder gelöscht."""
        if self._source is not None and self._copy is not None and self._copy.name == name:
            self._source.look_again()

    # ---- Vorschau ----------------------------------------------------------------------------

    async def preview(self) -> Preview:
        """Liefere die Vorschau der Laufkopie.

        Im Lauf und danach ist es die vom Start, bis zum Programm eine andere gehört. Sonst nennte
        der Status einen Pfad, der in dieser Vorschau etwas anderes ist.
        """
        while True:
            copy, run = self._copy, self._run
            if copy is None:
                raise PreviewError("Es ist kein Programm geladen.", reason="not_found")
            if run is not None and run.preview_revision == self._preview_revision:
                job = run.job
            else:
                job = self._job(copy.name, copy.content, self._machine.basis())
            self._shown_jobs.add(job.key)
            try:
                return await self._previews.render(job, "display")
            except PreviewOutdatedError:
                continue  # Inzwischen hat sich etwas geändert. Gefragt ist der jetzige Stand.

    async def preview_stored(self, name: str, max_deviation_mm: float) -> Preview:
        """Liefere die Vorschau eines gespeicherten Programms."""
        text = await asyncio.to_thread(self._programs.read, name)
        return await self.preview_draft(name, text, max_deviation_mm)

    async def preview_draft(self, name: str, text: str, max_deviation_mm: float) -> Preview:
        """Liefere die Vorschau eines Textes, ohne ihn zu speichern. So prüft der Editor."""
        self._programs.check_name(name)
        job = self._job(name, text.encode("utf-8"), self._machine.basis(), max_deviation_mm)
        return await self._previews.render(job, "library")

    def _job(
        self,
        name: str,
        content: bytes,
        basis: MachineBasis,
        max_deviation_mm: float | None = None,
    ) -> PreviewJob:
        axes = [self._profile.axes[axis] for axis in AXES]
        job = PreviewJob(
            name=name,
            program=content,
            start=basis.start,
            tools=tuple(basis.tools.values()),
            dynamics=Dynamics(
                (
                    axes[0].max_velocity_mm_min / 60.0,
                    axes[1].max_velocity_mm_min / 60.0,
                    axes[2].max_velocity_mm_min / 60.0,
                ),
                (axes[0].max_accel_mm_s2, axes[1].max_accel_mm_s2, axes[2].max_accel_mm_s2),
            ),
            parameters=basis.parameters,
            ini=basis.ini,
            known=self._machine.notes.now.places,
        )
        if max_deviation_mm is None:
            return job
        return PreviewJob(**{**vars(job), "max_deviation_mm": max_deviation_mm})

    # ---- Status ------------------------------------------------------------------------------

    def observe(self, machine: Mapping[str, object], activity: Activity) -> None:
        """Verfolge den Lauf. Der Service ruft das zehnmal je Sekunde auf, auch ohne Client."""
        program = cast(Mapping[str, object], machine["program"])
        active = program["state"] == "active"
        run = self._run
        if run is not None and run.tracker is not None and active and self._running:
            run.tracker.follow(
                cast(int | None, program["line"]), cast(float, program["travelled_mm"])
            )
            run.progress = run.tracker.progress
        if self._running and not active:
            self._running = False
            if run is not None and run.checked.is_real and program["state"] == "finished":
                self._came_to_its_end(run.checked)
        if not active and activity not in _CHANGING:
            # Im Lauf gilt weiter die Vorschau vom Start: Sie beginnt am Programmanfang. Nach einem
            # Stopp nennt LinuxCNC für einen Augenblick ein anderes Nullpunktsystem.
            self._watch_context(machine)

    def _came_to_its_end(self, checked: _Checked) -> None:
        """Was er dafür bestätigt hat, hat sich gezeigt."""
        notes = self._machine.notes
        if checked.work is not None:
            program = Program.of(checked.job.name, checked.job.program)
            places = notes.now.places.with_finished(checked.work, program)
            notes.change(places=places)
        notes.change(zeroed_with=accept(notes.now.zeroed_with, checked.shortened))

    def _watch_context(self, machine: Mapping[str, object]) -> None:
        """Bemerke, wenn zum geladenen Programm eine andere Vorschau gehört."""
        tool = cast(Mapping[str, object], machine["tool"])
        context = (
            machine["active_wcs"],
            tool["number"],
            machine["tool_offset"],
            self._machine.parameters_version,
            self._machine.tools,
        )
        if self._shown_context is not None and context != self._shown_context:
            self._new_preview()
        self._shown_context = context

    def _new_preview(self) -> None:
        """Zum Programm gehört ab jetzt eine andere Vorschau. Alle Bediengeräte holen sie neu."""
        self._preview_revision += 1
        self._shown_jobs.clear()

    @property
    def preview_revision(self) -> int:
        """Nummer der Vorschau, die zum geladenen Programm gehört."""
        return self._preview_revision

    def status(
        self, program: Mapping[str, object], overrides: Mapping[str, float], *, held: bool
    ) -> dict[str, object]:
        """Ergänze den Programmteil des Status um alles, was nur der Service weiß."""
        copy = self._copy
        if copy is None or program["path"] != str(copy.path):
            return {**_line_and_state(program), **_NOTHING_LOADED}
        run, state = self._run, program["state"]
        if state == "active" and not self._running:
            run = None  # Er läuft schon, nur die Antwort auf den Start steht noch aus.
        index = progress = remaining = None
        if state == "finished":
            progress = 1.0
        elif run is not None and state != "loaded":
            progress = run.progress
        if run is not None and run.tracker is not None:
            if run.preview_revision == self._preview_revision:
                index = run.tracker.count if state == "finished" else run.tracker.index
            if state == "active":
                remaining = _rounded(
                    run.tracker.remaining_seconds(
                        overrides["feed"] / 100.0, overrides["rapid"] / 100.0
                    )
                )
        return {
            **_line_and_state(program),
            "total_lines": copy.total_lines,
            "progress": None if progress is None else round(progress, 3),
            "path_index": index,
            "remaining_seconds": remaining,
            "remaining_paused": state == "active" and held,
            "checksum": copy.checksum,
            "loaded_at": timestamp(copy.loaded_at),
            "source": self._source.state if self._source is not None else None,
        }


_NOTHING_LOADED: Final[Mapping[str, object]] = {
    "total_lines": None,
    "progress": None,
    "path_index": None,
    "remaining_seconds": None,
    "remaining_paused": False,
    "checksum": None,
    "loaded_at": None,
    "source": None,
}


def _line_and_state(program: Mapping[str, object]) -> dict[str, object]:
    return {name: program[name] for name in ("state", "mode", "name", "line", "single_block")}


def _changes_in(result: Summary | PreviewError, mode: RunMode) -> int | None:
    """Zähle, wie oft jemand ein Werkzeug wechseln muss, im Probelauf nie."""
    if isinstance(result, PreviewError):
        return None
    return 0 if mode == "z_locked" else result.tool_changes


def _rounded(seconds: float | None) -> float | None:
    """Runde auf fünf Sekunden. Genauer ist die Schätzung nicht."""
    if seconds is None:
        return None
    return max(5.0, float(round(seconds / 5.0) * 5)) if seconds > 0 else 0.0
