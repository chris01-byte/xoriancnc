"""Zeige den XorianCNC-Status-Stream in einer Entwicklungs-Konsole an."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedError

from api.access_key import AccessKeyError, default_access_directory, login_message, read_key
from api.schemas import ApiSchemaValidator, SchemaValidationError

# SAFETY: Not an option. The key that operates the machine goes to nobody but this computer.
SERVICE = "ws://127.0.0.1:8400/ws"


async def watch(url: str, key: str) -> int:
    """Verbinde den WebSocket, validiere Nachrichten und zeige die DRO an."""
    validator = ApiSchemaValidator()
    state: dict[str, object] = {}
    expected_sequence = 0
    received_full_status = False
    try:
        async with connect(url, proxy=None) as websocket:
            await websocket.send(login_message(key))
            async for payload in websocket:
                try:
                    message = json.loads(payload)
                except (json.JSONDecodeError, SchemaValidationError) as error:
                    print(f"Schema violation: {error}", file=sys.stderr)
                    return 2

                if not isinstance(message, dict):
                    print("Schema violation: message is not an object", file=sys.stderr)
                    return 2
                if message.get("type") == "event":
                    try:
                        validator.validate_event(message)
                    except SchemaValidationError as error:
                        print(f"Schema violation: {error}", file=sys.stderr)
                        return 2
                    print(f"Event: {message['message']}", file=sys.stderr, flush=True)
                    continue
                if str(message.get("type")).startswith("access."):
                    if message.get("status") == "rejected":
                        print("The service refused the access key.", file=sys.stderr)
                        return 2
                    continue
                try:
                    validator.validate_status(message)
                except SchemaValidationError as error:
                    print(f"Schema violation: {error}", file=sys.stderr)
                    return 2
                if message["seq"] != expected_sequence:
                    print(
                        f"Protocol violation: expected seq {expected_sequence}, "
                        f"got {message['seq']}",
                        file=sys.stderr,
                    )
                    return 2
                if not received_full_status and message["full"] is not True:
                    print(
                        "Protocol violation: first status message must be full=true",
                        file=sys.stderr,
                    )
                    return 2
                data = message["data"]
                if not isinstance(data, dict):
                    print(
                        "Schema violation: status data is not an object",
                        file=sys.stderr,
                    )
                    return 2
                state = _updated(state, data, full=message["full"] is True)
                print(_format_dro(state), flush=True)
                expected_sequence += 1
                received_full_status = True
    except ConnectionClosedError as error:
        print(f"Connection closed with an error: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"Connection failed: {error}", file=sys.stderr)
        return 2
    if not received_full_status:
        print(
            "Protocol violation: stream closed before the initial full status",
            file=sys.stderr,
        )
        return 2
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Parse Argumente und starte den Statusbeobachter."""
    parser = argparse.ArgumentParser(description="Watch the XorianCNC status stream.")
    parser.parse_args(argv)
    try:
        return asyncio.run(watch(SERVICE, read_key(default_access_directory())))
    except AccessKeyError as error:
        print(error, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


def _updated(state: dict[str, object], data: dict[str, object], *, full: bool) -> dict[str, object]:
    """Übernimm eine Nachricht. Was gerade nicht lesbar ist, gilt auch mit altem Wert nicht mehr."""
    merged = data if full else {**state, **data}
    invalid = merged.get("invalid")
    missing = invalid if isinstance(invalid, list) else []
    return {name: value for name, value in merged.items() if name not in missing}


def _format_dro(state: dict[str, object]) -> str:
    if "position" not in state:
        return "DRO not readable"
    position = state.get("position")
    if not isinstance(position, dict):
        return "Waiting for DRO position …"
    work_position = position.get("work")
    if not isinstance(work_position, dict):
        return "Waiting for DRO position …"
    try:
        x = float(work_position["x"])
        y = float(work_position["y"])
        z = float(work_position["z"])
    except (KeyError, TypeError, ValueError):
        return "Waiting for complete DRO position …"
    return f"DRO  X {x:10.3f} mm  Y {y:10.3f} mm  Z {z:10.3f} mm"


if __name__ == "__main__":
    raise SystemExit(main())
