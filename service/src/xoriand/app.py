"""Zusammenbau und Lebenszyklus des zustandsgeprüften Machine-Service."""

from __future__ import annotations

import argparse
import asyncio
import copy
import math
import signal
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from api.access import LanAccessError, LanAccessPolicy, load_lan_access_config
from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import MachineProfile, ProfileValidationError, load_profile
from core.commands import MachineCommandService, ProgramDefinition
from core.configuration import default_runtime_directory
from core.errors import SimulatorRuntimeError
from core.preview import PreviewService
from core.profile_manager import (
    ProfileActivationResult,
    ProfileManager,
    ProfileStore,
    ProfileStoreError,
)
from core.program_store import ProgramNotFoundError, ProgramStore
from core.simulator import SimulatorRuntime
from core.tool_table import ToolTableError, ToolTableStore


async def run_service(
    profile_path: Path,
    continuous_jog_timeout_seconds: float = 1.0,
    runtime_directory: Path | None = None,
    ui_directory: Path | None = None,
    lan_access_config_path: Path = Path("/etc/xoriancnc/lan-access.toml"),
) -> None:
    """Starte LinuxCNC, API und das gebaute UI auf dem gemeinsamen lokalen Port."""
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
        host=profile.network.bind_address,
        static_directory=selected_ui_directory,
    )
    supervisor.set_reconnect_callback(server.reconnect_clients)
    stop_requested = asyncio.Event()
    _install_signal_handlers(asyncio.get_running_loop(), stop_requested)
    try:
        supervisor.start()
        if not stop_requested.is_set():
            await server.start()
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
    """Hält genau eine aktive LinuxCNC-Sitzung und aktiviert Profile rücksetzbar."""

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
        self._session: _RuntimeSession | None = None
        self._last_snapshot: dict[str, object] | None = None
        self._restarting = False
        self._reconnect_clients: Callable[[], Awaitable[None]] | None = None

    def start(self) -> None:
        """Starte die anfängliche LinuxCNC-Sitzung vor dem API-Server."""
        session = self._new_session(self._initial_profile)
        session.runtime.start()
        self._session = session

    def set_reconnect_callback(self, callback: Callable[[], Awaitable[None]]) -> None:
        """Registriere den API-Server, der Clients vor dem Neustart trennt."""
        self._reconnect_clients = callback

    def snapshot(self) -> dict[str, object]:
        """Liefere den aktiven Status oder während des Neustarts einen sicheren Cache."""
        session = self._require_session()
        try:
            snapshot = session.commands.snapshot()
        except Exception:
            if not self._restarting or self._last_snapshot is None:
                raise
            return _restarting_snapshot(self._last_snapshot)
        self._last_snapshot = copy.deepcopy(snapshot)
        return snapshot

    async def execute(self, command: Mapping[str, object], client_id: str) -> dict[str, object]:
        """Leite WebSocket-Kommandos an die aktuell aktive Sitzung weiter."""
        return await self._require_session().commands.execute(command, client_id)

    async def client_disconnected(self, client_id: str) -> None:
        """Beende einem getrennten Client zugeordnete Jogs der aktiven Sitzung."""
        await self._require_session().commands.client_disconnected(client_id)

    async def close(self) -> None:
        """Beende Service-Kommandos und LinuxCNC geordnet."""
        session = self._session
        if session is None:
            return
        await session.commands.close()
        session.runtime.stop()
        self._session = None

    def drain_error_messages(self) -> list[str]:
        """Liefere LinuxCNC-Fehler der aktiven Sitzung."""
        return self._require_session().commands.drain_error_messages()

    def ensure_program_write_allowed(self, name: str) -> None:
        """Prüfe vor HTTP-Persistenz, ob die Programmlaufdatei gesperrt ist."""
        self._require_session().commands.ensure_program_write_allowed(name)

    def program_file_saved(self, name: str) -> bool:
        """Lade ein nach PUT geändertes, bisher nur geladenes Programm neu."""
        return self._require_session().commands.program_file_saved(name)

    def drain_events(self) -> list[dict[str, object]]:
        """Liefere Lebenszyklus- und Telemetrieereignisse der aktiven Sitzung."""
        return self._require_session().commands.drain_events()

    def pending_events(self) -> list[dict[str, object]]:
        """Liefere offene quittierbare Ereignisse nach einem Client-Reconnect."""
        return self._require_session().commands.pending_events()

    async def preview(
        self, name: str, path: Path, *, dry_run: bool, max_deviation_mm: float
    ) -> dict[str, object]:
        """Erzeuge eine Vorschau gegen den Kontext des aktuell aktiven Profils."""
        session = self._require_session()
        lift = session.profile.program.dry_run_z_lift_mm if dry_run else 0.0
        document = await _preview_provider(session.runtime, self._preview_service)(
            name, path, dry_run_z_lift_mm=lift, max_deviation_mm=max_deviation_mm
        )
        # Die Restzeit übernimmt ausschließlich diese vom Service erzeugte
        # Geometrie, niemals einen vom Browser gelieferten Schätzwert.
        session.commands.record_program_preview(name, document)
        return document

    async def activate_profile(self, profile: MachineProfile) -> ProfileActivationResult:
        """Starte LinuxCNC nur in sicherem Leerlauf gegen ein geprüftes Kandidatenprofil neu."""
        session = self._require_session()
        snapshot = self.snapshot()
        blocker = _activation_blocker(snapshot)
        if blocker is not None:
            reason, message = blocker
            # SAFETY: A running power stage must never be reconfigured or restarted.
            return _activation_rejected(
                profile.runtime_name,
                reason,
                message,
            )

        candidate = self._new_session(profile)
        try:
            candidate.runtime.generate()
        except Exception:
            return ProfileActivationResult(
                name=profile.runtime_name,
                status="rejected",
                active=False,
                restarted=False,
                rollback=True,
                reason="internal_error",
                message="Die Generierung ist fehlgeschlagen; das aktive Profil bleibt unverändert.",
            )

        self._restarting = True
        callback = self._reconnect_clients
        if callback is not None:
            await callback()
        await session.commands.close()
        session.runtime.stop()
        try:
            candidate.runtime.start()
        except Exception:
            candidate.runtime.stop()
            rollback = self._restart_previous(session.profile)
            self._restarting = False
            return ProfileActivationResult(
                name=profile.runtime_name,
                status="rejected",
                active=False,
                restarted=False,
                rollback=rollback,
                reason="internal_error",
                message=(
                    "Der Neustart ist fehlgeschlagen; das vorherige Profil wurde wiederhergestellt."
                ),
            )
        self._session = candidate
        self._restarting = False
        self._last_snapshot = None
        return ProfileActivationResult(
            name=profile.runtime_name,
            status="accepted",
            active=True,
            restarted=True,
            rollback=False,
            message="Profil wurde aktiviert; LinuxCNC startet mit der neuen Konfiguration neu.",
        )

    def _restart_previous(self, profile: MachineProfile) -> bool:
        """Starte das zuletzt aktive Profil nach einem gescheiterten Kandidaten erneut."""
        try:
            previous = self._new_session(profile)
            previous.runtime.start()
        except Exception:
            return False
        self._session = previous
        return True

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

    def _require_session(self) -> _RuntimeSession:
        if self._session is None:
            raise SimulatorRuntimeError("LinuxCNC runtime is not available.")
        return self._session


def _activation_rejected(name: str, reason: str, message: str) -> ProfileActivationResult:
    return ProfileActivationResult(
        name=name,
        status="rejected",
        active=False,
        restarted=False,
        rollback=False,
        reason=reason,
        message=message,
    )


def _activation_blocker(snapshot: Mapping[str, object]) -> tuple[str, str] | None:
    """Prüfe die Sicherheitsvorbedingungen vor jedem Profilneustart."""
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


def _restarting_snapshot(previous: Mapping[str, object]) -> dict[str, object]:
    snapshot = copy.deepcopy(dict(previous))
    link = snapshot.get("link")
    if isinstance(link, dict):
        link["service"] = "connected"
        link["linuxcnc"] = "disconnected"
        link["hostmot2"] = "disconnected"
    return snapshot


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
