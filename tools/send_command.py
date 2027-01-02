#!/usr/bin/env python3
"""Sende ein XorianCNC-M2-Kommando und warte auf seine Antwort."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedError

SERVICE_SOURCE = Path(__file__).resolve().parents[1] / "service" / "src"
if str(SERVICE_SOURCE) not in sys.path:
    sys.path.insert(0, str(SERVICE_SOURCE))

from api.access_key import (  # noqa: E402
    AccessKeyError,
    default_access_directory,
    login_message,
    read_key,
)
from api.schemas import ApiSchemaValidator, SchemaValidationError  # noqa: E402
from core.state_machine import COORDINATE_SYSTEMS  # noqa: E402

# SAFETY: Not an option. The key that operates the machine goes to nobody but this computer.
SERVICE = "ws://127.0.0.1:8400/ws"
_WITHOUT_PARAMETERS = frozenset(
    {
        "machine.enable",
        "machine.disable",
        "program.stop",
        "control.restart",
        "wcs.history.get",
        "position.measure_from_here",
    }
)


async def send(url: str, key: str, command: dict[str, object]) -> int:
    """Übermittle ein Kommando und drucke die korrelierte Antwort als JSON."""
    validator = ApiSchemaValidator()
    validator.validate_command_request(command)
    command_id = command["id"]
    if not isinstance(command_id, str):
        message = "The command id must be a string after schema validation."
        raise RuntimeError(message)
    started_at = datetime.now(UTC)
    try:
        # Ein Proxy aus der Umgebung führte nur vom eigenen Rechner weg.
        async with connect(url, proxy=None) as websocket:
            await websocket.send(login_message(key))
            async for payload in websocket:
                message = _decode_message(payload)
                message_type = message.get("type")
                if message_type in {"access.required", "access.response"}:
                    validator.validate_access(message)
                    if message.get("status") == "rejected":
                        print("The service refused the access key.", file=sys.stderr)
                        return 2
                    if message.get("status") == "accepted":
                        await websocket.send(json.dumps(command, allow_nan=False))
                    continue
                if message_type == "status":
                    validator.validate_status(message)
                    continue
                if message_type == "event":
                    validator.validate_event(message)
                    if datetime.fromisoformat(str(message["timestamp"])) < started_at:
                        continue  # Der Service liefert jedem Neuen die letzten 50 nach.
                    print(
                        json.dumps(message, ensure_ascii=False),
                        file=sys.stderr,
                        flush=True,
                    )
                    continue
                if message_type == "command.received":
                    validator.validate_command_receipt(message)
                    continue
                if message_type != "command.response":
                    raise SchemaValidationError("Unexpected WebSocket message type.")
                validator.validate_command_response(message)
                if message.get("id") != command_id:
                    continue
                print(
                    json.dumps(message, ensure_ascii=False, indent=2, sort_keys=True),
                    flush=True,
                )
                return 0 if message.get("status") == "accepted" else 1
    except ConnectionClosedError as error:
        print(f"Connection closed with an error: {error}", file=sys.stderr)
        return 2
    message = "Connection closed before the command response arrived."
    print(message, file=sys.stderr)
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    """Parse die M2-Kommandozeile und liefere einen Shell-Exit-Code."""
    parser = _parser()
    arguments = parser.parse_args(argv)
    try:
        command = _command_from_arguments(arguments)
        return asyncio.run(send(SERVICE, read_key(default_access_directory()), command))
    except (OSError, AccessKeyError, SchemaValidationError, ValueError) as error:
        print(f"send_command: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Send an XorianCNC command over WebSocket.")
    subparsers = parser.add_subparsers(dest="action", required=True)

    _action_parser(subparsers, "machine.enable")
    _action_parser(subparsers, "machine.disable")
    # SAFETY: Whoever can move an axis from here can also stop it from here.
    _action_parser(subparsers, "program.stop")
    _action_parser(subparsers, "control.restart")

    axis_home = _action_parser(subparsers, "axis.home")
    axis_home.add_argument("axis", choices=("x", "y", "z", "all"))
    axis_home.add_argument(
        "--on-switch",
        nargs="+",
        choices=("x", "y", "z"),
        default=[],
        help="Achsen, die nach Augenschein auf ihrem ausgelösten Referenzschalter stehen",
    )

    # Kein jog.start: Ein gehaltener Jog braucht eine Verbindung, die ihn erneuert.
    jog_increment = _action_parser(subparsers, "jog.increment")
    jog_increment.add_argument("axis", choices=("x", "y", "z"))
    jog_increment.add_argument("direction", choices=("plus", "minus"))
    jog_increment.add_argument("distance_mm", type=_positive_float)
    jog_increment.add_argument("velocity_mm_min", type=_positive_float)

    wcs_active = _action_parser(subparsers, "wcs.set_active")
    wcs_active.add_argument("wcs", choices=COORDINATE_SYSTEMS)

    wcs_zero = _action_parser(subparsers, "wcs.zero_axis")
    wcs_zero.add_argument("axis", choices=("x", "y", "z"))
    wcs_zero.add_argument("wcs", choices=COORDINATE_SYSTEMS)
    wcs_zero.add_argument("position_mm", type=_finite_float, nargs="?", default=0.0)

    take_back = _action_parser(subparsers, "wcs.take_back")
    take_back.add_argument("change", type=int)

    _action_parser(subparsers, "wcs.history.get")
    _action_parser(subparsers, "position.measure_from_here")

    mdi = _action_parser(subparsers, "mdi.execute")
    mdi.add_argument("line")

    override = _action_parser(subparsers, "override.set")
    override.add_argument("target", choices=("feed", "rapid", "spindle"))
    override.add_argument("value", type=_non_negative_float)
    return parser


def _action_parser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    action: str,
) -> argparse.ArgumentParser:
    return subparsers.add_parser(action, help=f"Send {action}")


def _command_from_arguments(arguments: argparse.Namespace) -> dict[str, object]:
    action = arguments.action
    params: dict[str, object]
    if action in _WITHOUT_PARAMETERS:
        params = {}
    elif action == "axis.home":
        params = {"axis": arguments.axis}
        if arguments.on_switch:
            params["on_switch"] = arguments.on_switch
    elif action == "jog.increment":
        params = {
            "axis": arguments.axis,
            "direction": arguments.direction,
            "distance_mm": arguments.distance_mm,
            "velocity_mm_min": arguments.velocity_mm_min,
        }
    elif action == "wcs.set_active":
        params = {"wcs": arguments.wcs}
    elif action == "wcs.zero_axis":
        params = {
            "axis": arguments.axis,
            "wcs": arguments.wcs,
            "position_mm": arguments.position_mm,
        }
    elif action == "wcs.take_back":
        params = {"change": arguments.change}
    elif action == "mdi.execute":
        params = {"line": arguments.line}
    elif action == "override.set":
        params = {"target": arguments.target, "value": arguments.value}
    else:
        message = f"Unsupported action: {action}."
        raise ValueError(message)
    return {
        "v": 1,
        "type": "command",
        "id": uuid.uuid4().hex,
        "action": action,
        "params": params,
    }


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise argparse.ArgumentTypeError("must be a finite value")
    return number


def _positive_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be a finite value greater than zero")
    return number


def _non_negative_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("must be a finite non-negative value")
    return number


def _decode_message(payload: str | bytes) -> dict[str, Any]:
    if not isinstance(payload, str):
        raise SchemaValidationError("Expected a JSON text frame.")
    document = json.loads(payload)
    if not isinstance(document, dict):
        raise SchemaValidationError("Expected a JSON object.")
    return {str(key): value for key, value in document.items()}


if __name__ == "__main__":
    raise SystemExit(main())
