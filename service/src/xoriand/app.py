"""Zusammenbau und Lebenszyklus des zustandsgeprüften Machine-Service."""

from __future__ import annotations

import argparse
import asyncio
import math
import signal
import sys
from collections.abc import Sequence
from pathlib import Path

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import ProfileValidationError, load_profile
from core.commands import MachineCommandService, ProgramDefinition
from core.preview import PreviewService
from core.program_store import ProgramNotFoundError, ProgramStore
from core.simulator import SimulatorRuntime, SimulatorRuntimeError, default_runtime_directory
from core.tool_table import ToolTableError, ToolTableStore


async def run_service(
    profile_path: Path,
    continuous_jog_timeout_seconds: float = 1.0,
    runtime_directory: Path | None = None,
    ui_directory: Path | None = None,
) -> None:
    """Starte LinuxCNC, API und das gebaute UI auf dem gemeinsamen lokalen Port."""
    profile = load_profile(profile_path)
    selected_runtime_directory = runtime_directory or default_runtime_directory(profile)
    selected_ui_directory = _resolve_ui_directory(ui_directory)
    tool_table_store = ToolTableStore(selected_runtime_directory)
    runtime = SimulatorRuntime(
        profile,
        runtime_directory=selected_runtime_directory,
        tool_table_store=tool_table_store,
    )
    schema_validator = ApiSchemaValidator()
    program_store = ProgramStore()
    preview_service = PreviewService(schema_validator=schema_validator)
    command_service = MachineCommandService(
        runtime,
        profile,
        continuous_jog_timeout_seconds,
        program_resolver=_program_resolver(program_store),
        tool_table_store=tool_table_store,
    )
    server = StatusWebSocketServer(
        command_service,
        schema_validator,
        command_handler=command_service,
        program_store=program_store,
        preview_provider=_preview_provider(runtime, preview_service),
        host=profile.network.bind_address,
        static_directory=selected_ui_directory,
    )
    stop_requested = asyncio.Event()
    _install_signal_handlers(asyncio.get_running_loop(), stop_requested)
    try:
        runtime.start()
        if not stop_requested.is_set():
            await server.start()
            await stop_requested.wait()
    finally:
        await server.close()
        runtime.stop()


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
            )
        )
    except (ProfileValidationError, SimulatorRuntimeError, ToolTableError) as error:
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


def _preview_provider(runtime: SimulatorRuntime, preview_service: PreviewService):
    """Halte den LinuxCNC-Kontext vor der nebenläufigen Vorschau fest."""

    async def generate(
        name: str,
        path: Path,
        *,
        max_deviation_mm: float,
    ) -> dict[str, object]:
        context = runtime.preview_context()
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
