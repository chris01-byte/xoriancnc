"""Zusammenbau und Lebenszyklus des zustandsgeprüften Machine-Service."""

from __future__ import annotations

import argparse
import asyncio
import logging
import math
import signal
import sys
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast

from api.access import LanAccessError, LanAccessPolicy, load_lan_access_config
from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import MachineProfile, ProfileValidationError, load_profile
from core.commands import (
    MachineCommandService,
    ProgramDefinition,
    accepted_response,
    rejected_response,
)
from core.configuration import default_runtime_directory
from core.errors import SimulatorRuntimeError
from core.operation_log import FaultLog, OperationLog, Severity, default_log_directory, record
from core.preview import PreviewService
from core.profile_manager import (
    ProfileActivationResult,
    ProfileManager,
    ProfileStore,
    ProfileStoreError,
)
from core.program_store import ProgramNotFoundError, ProgramStore
from core.simulator import SimulatorRuntime
from core.state_machine import ControlState, RejectionReason, check_restart
from core.tool_table import ToolTableError, ToolTableStore

_LOGGER = logging.getLogger("xoriand.supervisor")


async def run_service(
    profile_path: Path,
    continuous_jog_timeout_seconds: float = 1.0,
    runtime_directory: Path | None = None,
    ui_directory: Path | None = None,
    lan_access_config_path: Path = Path("/etc/xoriancnc/lan-access.toml"),
) -> None:
    """Starte API und UI, danach im Hintergrund die Steuerung."""
    operation_log = OperationLog(default_log_directory())
    operation_log.start()
    try:
        await _run_with_log(
            operation_log,
            profile_path,
            continuous_jog_timeout_seconds,
            runtime_directory,
            ui_directory,
            lan_access_config_path,
        )
    finally:
        operation_log.close()


async def _run_with_log(
    operation_log: OperationLog,
    profile_path: Path,
    continuous_jog_timeout_seconds: float,
    runtime_directory: Path | None,
    ui_directory: Path | None,
    lan_access_config_path: Path,
) -> None:
    profile_store = ProfileStore()
    active_name = profile_store.initialize(profile_path)
    profile = load_profile(profile_store.path_for(active_name))
    access_policy = LanAccessPolicy(
        load_lan_access_config(profile.network.bind_address, lan_access_config_path)
    )
    selected_ui_directory = _resolve_ui_directory(ui_directory)
    schema_validator = ApiSchemaValidator()
    program_store = ProgramStore()
    preview_service = PreviewService(schema_validator=schema_validator)
    supervisor = RuntimeSupervisor(
        profile,
        continuous_jog_timeout_seconds,
        runtime_directory=runtime_directory,
        program_store=program_store,
        preview_service=preview_service,
    )
    profile_manager = ProfileManager(profile_store, supervisor)
    server = StatusWebSocketServer(
        supervisor,
        schema_validator,
        command_handler=supervisor,
        program_store=program_store,
        preview_provider=supervisor.preview,
        profile_manager=profile_manager,
        access_policy=access_policy,
        operation_log=operation_log,
        host=profile.network.bind_address,
        static_directory=selected_ui_directory,
    )
    stop_requested = asyncio.Event()
    _install_signal_handlers(asyncio.get_running_loop(), stop_requested)
    try:
        # SAFETY: The port comes first. A second service fails here, before its LinuxCNC start
        # script could terminate the LinuxCNC of the first one.
        await server.start()
        supervisor.start()
        await stop_requested.wait()
    finally:
        await server.close()


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI-Argumente und gib einen für Shells geeigneten Exit-Code zurück."""
    parser = argparse.ArgumentParser(description="Start the XorianCNC Machine-Service.")
    parser.add_argument(
        "--profile",
        type=Path,
        default=_default_profile_path(),
        help="Path to a TOML machine profile (default: profiles/sim.toml).",
    )
    parser.add_argument(
        "--jog-timeout-seconds",
        type=_positive_float,
        default=1.0,
        help="Maximum continuous jog duration without a renewed jog.start (default: 1.0).",
    )
    parser.add_argument(
        "--generate-only",
        action="store_true",
        help="Generate INI/HAL files without starting LinuxCNC or accessing hardware.",
    )
    parser.add_argument(
        "--runtime-directory",
        type=Path,
        help="Directory for generated runtime files (default: ~/.xoriancnc/runtime/<profile>).",
    )
    parser.add_argument(
        "--ui-directory",
        type=Path,
        help="Directory containing the production UI build (default: ui/dist).",
    )
    parser.add_argument(
        "--lan-access-config",
        type=Path,
        default=Path("/etc/xoriancnc/lan-access.toml"),
        help="Local scrypt PIN configuration required only for a non-local bind address.",
    )
    arguments = parser.parse_args(argv)
    try:
        if arguments.generate_only:
            _generate_only(arguments.profile, arguments.runtime_directory)
            return 0
        asyncio.run(
            run_service(
                arguments.profile,
                arguments.jog_timeout_seconds,
                arguments.runtime_directory,
                arguments.ui_directory,
                arguments.lan_access_config,
            )
        )
    except (
        ProfileStoreError,
        ProfileValidationError,
        LanAccessError,
        SimulatorRuntimeError,
        ToolTableError,
    ) as error:
        print(f"xoriand: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        # Meist ist der Port belegt, weil schon ein Service läuft.
        print(f"xoriand: Der Service konnte nicht starten: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    return 0


def _generate_only(profile_path: Path, runtime_directory: Path | None = None) -> None:
    """Erzeuge überprüfbare Dateien, ohne LinuxCNC oder Mesa zu starten."""
    profile = load_profile(profile_path)
    selected_runtime_directory = runtime_directory or default_runtime_directory(profile)
    tool_table_store = ToolTableStore(selected_runtime_directory)
    generated = SimulatorRuntime(
        profile,
        runtime_directory=selected_runtime_directory,
        tool_table_store=tool_table_store,
    ).generate()
    print(f"INI: {generated.ini_path}")
    print(f"HAL: {generated.hal_path}")
    for warning in generated.warnings:
        print(f"WARNING: {warning}")


def _positive_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a number") from error
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be a finite value greater than zero")
    return number


def _default_profile_path() -> Path:
    current_directory_candidate = Path.cwd() / "profiles" / "sim.toml"
    if current_directory_candidate.is_file():
        return current_directory_candidate
    repository_candidate = Path(__file__).resolve().parents[3] / "profiles" / "sim.toml"
    return repository_candidate


def _resolve_ui_directory(ui_directory: Path | None) -> Path:
    """Finde den produzierten Vite-Build oder brich vor dem LinuxCNC-Start klar ab."""
    if ui_directory is not None:
        candidate = ui_directory.expanduser()
        if candidate.is_dir() and (candidate / "index.html").is_file():
            return candidate
        message = f"UI build directory does not contain index.html: {candidate}"
        raise SimulatorRuntimeError(message)
    candidates = (
        Path.cwd() / "ui" / "dist",
        Path(__file__).resolve().parents[3] / "ui" / "dist",
    )
    for candidate in candidates:
        if candidate.is_dir() and (candidate / "index.html").is_file():
            return candidate
    message = "UI build missing. Run `pnpm --dir ui build` or pass --ui-directory."
    raise SimulatorRuntimeError(message)


def _program_resolver(program_store: ProgramStore):
    """Löse einen schema-validen Namen zu einer geprüften Laufdatei auf."""

    def resolve(name: str) -> ProgramDefinition:
        try:
            text = program_store.read(name)
            path = program_store.path_for(name)
        except ProgramNotFoundError as error:
            # Der Command-Kern kennt keinen Speicherfehler und kann diesen
            # Standardfehler stabil als `not_found` an den Client geben.
            raise FileNotFoundError(name) from error
        return ProgramDefinition(
            name=name,
            path=path,
            total_lines=max(1, len(text.splitlines())),
        )

    return resolve


@dataclass
class _RuntimeSession:
    """Ein laufendes Profil mit seinem LinuxCNC-Adapter und Command-Service."""

    profile: MachineProfile
    runtime: SimulatorRuntime
    commands: MachineCommandService


class RuntimeSupervisor:
    """Hält genau eine Steuerung und startet, erneuert oder wechselt sie im Hintergrund.

    Es läuft immer höchstens ein solcher Vorgang. Der Service antwortet währenddessen weiter und
    zeigt den Stand der Sitzung, die gerade startet.
    """

    def __init__(
        self,
        profile: MachineProfile,
        continuous_jog_timeout_seconds: float,
        *,
        runtime_directory: Path | None,
        program_store: ProgramStore,
        preview_service: PreviewService,
    ) -> None:
        self._initial_profile = profile
        self._continuous_jog_timeout_seconds = continuous_jog_timeout_seconds
        self._configured_runtime_directory = runtime_directory
        self._program_store = program_store
        self._preview_service = preview_service
        self._session = self._new_session(profile)
        self._transition: asyncio.Task[None] | None = None
        self._activation: dict[str, object] | None = None
        self._observed: dict[str, str] = {}
        self._faults = FaultLog(_LOGGER)
        self._closing = False

    # ---- Vorgänge im Hintergrund -------------------------------------------------------------

    def start(self) -> None:
        """Beginne mit dem Start der Steuerung. Den Stand zeigt der Status."""
        self._begin(self._bring_up(self._session))

    def activate_profile(
        self, name: str, profile: MachineProfile, on_ready: Callable[[], object]
    ) -> ProfileActivationResult:
        """Beginne den Wechsel auf ein geprüftes Profil, aber nur bei ausgeschalteter Maschine."""
        blocker = _activation_blocker(self.snapshot(), in_transition=self._in_transition)
        if blocker is not None:
            # SAFETY: A running power stage must never be reconfigured or restarted.
            reason, message = blocker
            return ProfileActivationResult(name, "rejected", reason, message)
        try:
            candidate = self._new_session(profile)
            candidate.runtime.generate()
        except Exception:
            _LOGGER.exception("Die Konfiguration für %s ließ sich nicht erzeugen.", name)
            return ProfileActivationResult(
                name,
                "rejected",
                "internal_error",
                "Die Konfiguration ließ sich nicht erzeugen. Das aktive Profil läuft weiter.",
            )
        self._set_activation(name, "starting")
        self._begin(self._switch(name, candidate, on_ready))
        return ProfileActivationResult(name, "accepted")

    @property
    def activating(self) -> str | None:
        """Nenne das Profil, auf das die Steuerung gerade wechselt."""
        activation = self._activation
        if activation is None or activation["state"] != "starting":
            return None
        return str(activation["name"])

    def _restart(self, command_id: str) -> dict[str, object]:
        """Beantworte ``control.restart``: neue Steuerung, gleiches Profil."""
        state: ControlState = "starting" if self._in_transition else self._control_state
        reason = check_restart(state)
        if reason is not None:
            return rejected_response(command_id, reason, _RESTART_REJECTIONS[reason])
        previous = self._session
        self._session = self._new_session(previous.profile)
        self._begin(self._renew(previous, self._session))
        return accepted_response(command_id)

    def _begin(self, transition: Coroutine[object, object, object]) -> None:
        async def run() -> None:
            try:
                await transition
            except Exception:
                _LOGGER.exception("Der Wechsel der Steuerung ist unerwartet gescheitert.")
                activation = self._activation
                if activation is not None and activation["state"] == "starting":
                    self._set_activation(
                        str(activation["name"]), "failed", "Unerwarteter Fehler, siehe Protokoll."
                    )

        self._transition = asyncio.get_running_loop().create_task(run())

    @property
    def _in_transition(self) -> bool:
        return self._transition is not None and not self._transition.done()

    @property
    def _control_state(self) -> ControlState:
        return self._session.runtime.control_state

    async def _bring_up(self, session: _RuntimeSession) -> bool:
        """Starte die Steuerung der Sitzung. Warum es scheitert, steht danach in der Sitzung."""
        if self._closing:
            return False
        try:
            await asyncio.to_thread(session.runtime.start)
        except SimulatorRuntimeError:
            return False
        return True

    async def _take_down(self, session: _RuntimeSession) -> None:
        """Beende die Steuerung der Sitzung. Danach ist von ihr nichts mehr übrig."""
        await session.commands.close()
        await asyncio.to_thread(session.runtime.stop)

    async def _replace(self, previous: _RuntimeSession, session: _RuntimeSession) -> bool:
        await self._take_down(previous)
        return await self._bring_up(session)

    async def _renew(self, previous: _RuntimeSession, session: _RuntimeSession) -> None:
        """Starte dasselbe Profil neu."""
        ready = await self._replace(previous, session)
        activation = self._activation
        if ready and activation is not None and activation["state"] == "failed":
            # Jetzt läuft das vorherige Profil wieder. „Keine Steuerung aktiv" wäre falsch.
            self._set_activation(
                str(activation["name"]), "rolled_back", cast(str | None, activation["message"])
            )

    def _use_other_profile(self, session: _RuntimeSession) -> None:
        """Zeige ab jetzt eine Sitzung mit anderem Profil. Dazu gehören andere Werkzeuge."""
        self._session = session
        try:
            session.commands.announce_tool_table()
        except Exception:
            # Der Wechsel geht vor. Sonst liefe die alte Steuerung unbeachtet weiter.
            _LOGGER.exception("Die Werkzeugtabelle ließ sich nicht bekannt geben.")

    async def _switch(
        self, name: str, candidate: _RuntimeSession, on_ready: Callable[[], object]
    ) -> None:
        """Wechsle auf den Kandidaten und bei Misserfolg zurück zum vorherigen Profil."""
        previous = self._session
        self._use_other_profile(candidate)
        if await self._replace(previous, candidate):
            try:
                on_ready()
            except ProfileStoreError as error:
                self._set_activation(
                    name, "ready", f"Das Profil läuft, ist aber nicht als aktiv vermerkt: {error}"
                )
                return
            self._set_activation(name, "ready")
            return
        if self._closing:
            return
        failure = candidate.runtime.control_failure
        cause = failure.summary if failure is not None else "Der Start wurde abgebrochen."
        self._use_other_profile(self._new_session(previous.profile))
        recovered = await self._replace(candidate, self._session)
        self._set_activation(name, "rolled_back" if recovered else "failed", cause)

    def _set_activation(self, name: str, state: str, message: str | None = None) -> None:
        self._activation = {"name": name, "state": state, "message": message}
        severity, text = _ACTIVATION_LOG[state]
        record("profile", severity, text.format(name=name), state=state, message=message)

    # ---- Was API-Server und Oberfläche sehen ---------------------------------------------------

    def snapshot(self) -> dict[str, object]:
        """Liefere den Status der aktuellen Sitzung, ohne Steuerung mit Platzhaltern."""
        snapshot = self._session.commands.snapshot()
        snapshot["profile_activation"] = self._activation
        if self._in_transition:
            # Erst wenn der Vorgang ganz fertig ist, samt Aufräumen nach einem Fehlschlag, nimmt
            # die Aufsicht den nächsten Auftrag an. Bis dahin heißt der Zustand „startet".
            link = cast(Mapping[str, object], snapshot["link"])
            snapshot["link"] = {**link, "linuxcnc": "starting", "linuxcnc_failure": None}
        return snapshot

    async def execute(self, command: Mapping[str, object], client_id: str) -> dict[str, object]:
        """Führe ein Kommando aus. ``control.restart`` richtet sich an die Aufsicht selbst."""
        if command.get("action") == "control.restart":
            return self._restart(str(command.get("id")))
        return await self._session.commands.execute(command, client_id)

    async def client_disconnected(self, client_id: str) -> None:
        """Beende einem getrennten Client zugeordnete Jogs der aktiven Sitzung."""
        await self._session.commands.client_disconnected(client_id)

    async def close(self) -> None:
        """Halte die Maschine an und beende die Steuerung, auch mitten in einem Vorgang."""
        self._closing = True
        await self._take_down(self._session)
        if self._transition is not None:
            await asyncio.gather(self._transition, return_exceptions=True)

    def drain_error_messages(self) -> list[str]:
        """Liefere LinuxCNC-Fehler der aktiven Sitzung."""
        return self._session.commands.drain_error_messages()

    def ensure_program_write_allowed(self, name: str) -> None:
        """Prüfe vor HTTP-Persistenz, ob die Programmlaufdatei gesperrt ist."""
        self._session.commands.ensure_program_write_allowed(name)

    def program_file_saved(self, name: str) -> bool:
        """Lade ein nach PUT geändertes, bisher nur geladenes Programm neu."""
        return self._session.commands.program_file_saved(name)

    def drain_events(self) -> list[dict[str, object]]:
        """Liefere Lebenszyklus- und Telemetrieereignisse der aktiven Sitzung."""
        events = self._session.commands.drain_events()
        try:
            self._log_changes()
        except Exception as error:
            # Ein unlesbarer Status darf keine Meldung aufhalten, die schon vorliegt.
            self._faults.report("Der Zustand der Maschine ließ sich nicht beobachten", error)
        return events

    def _log_changes(self) -> None:
        """Halte Zustandswechsel fest. Der API-Server ruft das alle 0,1 s auf, auch ohne Client."""
        observed = _observed_state(self.snapshot())
        for name, value in observed.items():
            before = self._observed.get(name)
            if before is not None and before != value:
                record("state", "info", f"{name}: {before} → {value}", before=before, after=value)
        self._observed.update(observed)

    def pending_events(self) -> list[dict[str, object]]:
        """Liefere offene quittierbare Ereignisse nach einem Client-Reconnect."""
        return self._session.commands.pending_events()

    async def preview(
        self, name: str, path: Path, *, dry_run: bool, max_deviation_mm: float
    ) -> dict[str, object]:
        """Erzeuge eine Vorschau gegen den Kontext des aktuell aktiven Profils."""
        session = self._session
        lift = session.profile.program.dry_run_z_lift_mm if dry_run else 0.0
        document = await _preview_provider(session.runtime, self._preview_service)(
            name, path, dry_run_z_lift_mm=lift, max_deviation_mm=max_deviation_mm
        )
        # Die Restzeit übernimmt ausschließlich diese vom Service erzeugte
        # Geometrie, niemals einen vom Browser gelieferten Schätzwert.
        session.commands.record_program_preview(name, document)
        return document

    def _new_session(self, profile: MachineProfile) -> _RuntimeSession:
        runtime_directory = self._runtime_directory_for(profile)
        tool_table_store = ToolTableStore(runtime_directory)
        runtime = SimulatorRuntime(
            profile,
            runtime_directory=runtime_directory,
            tool_table_store=tool_table_store,
        )
        commands = MachineCommandService(
            runtime,
            profile,
            self._continuous_jog_timeout_seconds,
            program_resolver=_program_resolver(self._program_store),
            tool_table_store=tool_table_store,
        )
        return _RuntimeSession(profile=profile, runtime=runtime, commands=commands)

    def _runtime_directory_for(self, profile: MachineProfile) -> Path:
        configured = self._configured_runtime_directory
        if configured is None:
            return default_runtime_directory(profile)
        initial_name = self._initial_profile.runtime_name
        if profile.runtime_name == initial_name:
            return configured
        return configured.parent / profile.runtime_name


_ACTIVATION_LOG: Mapping[str, tuple[Severity, str]] = {
    "starting": ("info", "Profil {name} wird aktiviert."),
    "ready": ("info", "Profil {name} ist aktiv."),
    "rolled_back": ("warning", "Profil {name} startet nicht, das vorherige läuft wieder."),
    "failed": ("error", "Profil {name} startet nicht, und keine Steuerung ist aktiv."),
}


def _observed_state(snapshot: Mapping[str, object]) -> dict[str, str]:
    """Fasse zusammen, wessen Wechsel ins Protokoll gehören."""
    link = cast(Mapping[str, object], snapshot["link"])
    observed = {"Steuerung": _name(link["linuxcnc"])}
    if link["linuxcnc"] != "connected":
        return observed  # alles Übrige sind nur Platzhalter
    release = cast(Mapping[str, object], snapshot["release"])
    program = cast(Mapping[str, object], snapshot["program"])
    homed = cast(Mapping[str, object], snapshot["homed"])
    axes = "".join(axis.upper() for axis, done in homed.items() if done)
    program_state = _name(program["state"])
    return {
        **observed,
        "Maschine": _name(snapshot["machine_state"]),
        "Modus": _name(snapshot["mode"]),
        "Referenziert": axes or "keine",
        "Freigabekette": "frei" if release["granted"] else "aus",
        "Programm": " ".join(str(part) for part in (program["name"], program_state) if part),
    }


_STATE_NAMES = {
    "starting": "startet",
    "connected": "bereit",
    "failed": "ausgefallen",
    "estop": "Not-Aus",
    "off": "aus",
    "on": "ein",
    "manual": "Manuell",
    "auto": "Auto-Modus",
    "mdi": "MDI",
    "none": "keins",
    "loaded": "geladen",
    "running": "läuft",
    "paused": "Pause",
    "tool_change": "Werkzeugwechsel",
}


def _name(value: object) -> str:
    """Nenne einen Vertragswert so, wie ihn auch die Oberfläche nennt."""
    return _STATE_NAMES.get(str(value), str(value))


_RESTART_REJECTIONS: Mapping[RejectionReason, str] = {
    "busy": "Die Steuerung startet bereits.",
    "wrong_mode": "Die Steuerung läuft. Ein Neustart ist nur nach einem Ausfall möglich.",
}


def _activation_blocker(
    snapshot: Mapping[str, object], *, in_transition: bool = False
) -> tuple[str, str] | None:
    """Prüfe die Sicherheitsvorbedingungen vor jedem Profilwechsel."""
    if in_transition:
        return "busy", "Die Steuerung startet gerade. Bitte warten, bis sie bereit ist."
    if snapshot.get("machine_state") == "on":
        return "wrong_mode", "Aktivierung ist nur bei ausgeschalteter Maschine zulässig."
    program = snapshot.get("program")
    program_state = program.get("state") if isinstance(program, Mapping) else "none"
    # SAFETY: A running or paused machining cycle must never lose its LinuxCNC runtime.
    if bool(snapshot.get("busy")) or program_state in {"running", "paused", "tool_change"}:
        return (
            "busy",
            "Aktivierung ist während eines laufenden oder pausierten Programms unzulässig.",
        )
    return None


def _preview_provider(runtime: SimulatorRuntime, preview_service: PreviewService):
    """Halte den LinuxCNC-Kontext vor der nebenläufigen Vorschau fest."""

    async def generate(
        name: str,
        path: Path,
        *,
        dry_run_z_lift_mm: float = 0.0,
        max_deviation_mm: float,
    ) -> dict[str, object]:
        context = runtime.preview_context()
        if dry_run_z_lift_mm > 0:
            context = replace(context, dry_run_z_lift_mm=dry_run_z_lift_mm)
        return await asyncio.to_thread(
            preview_service.generate,
            name,
            path,
            max_deviation_mm=max_deviation_mm,
            context=context,
        )

    return generate


def _install_signal_handlers(
    loop: asyncio.AbstractEventLoop,
    stop_requested: asyncio.Event,
) -> None:
    for signal_number in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signal_number, stop_requested.set)
        except NotImplementedError:
            signal.signal(signal_number, lambda _number, _frame: stop_requested.set())
