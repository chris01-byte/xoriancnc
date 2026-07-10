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
from core.commands import MachineCommandService
from core.simulator import SimulatorRuntime, SimulatorRuntimeError


async def run_service(profile_path: Path, continuous_jog_timeout_seconds: float = 1.0) -> None:
    """Starte Simulator, Status-Stream und den validierten Kommando-Kanal."""
    profile = load_profile(profile_path)
    runtime = SimulatorRuntime(profile)
    command_service = MachineCommandService(runtime, profile, continuous_jog_timeout_seconds)
    server = StatusWebSocketServer(
        command_service, ApiSchemaValidator(), command_handler=command_service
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
    arguments = parser.parse_args(argv)
    try:
        asyncio.run(run_service(arguments.profile, arguments.jog_timeout_seconds))
    except (ProfileValidationError, SimulatorRuntimeError) as error:
        print(f"xoriand: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    return 0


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


def _install_signal_handlers(
    loop: asyncio.AbstractEventLoop,
    stop_requested: asyncio.Event,
) -> None:
    for signal_number in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signal_number, stop_requested.set)
        except NotImplementedError:
            signal.signal(signal_number, lambda _number, _frame: stop_requested.set())
