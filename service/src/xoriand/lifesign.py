"""Meldet systemd, dass die Ereignisschleife läuft (``WatchdogSec``).

SAFETY: Every „Stopp“ goes through this loop. If it hangs for good, the machine goes on and nobody
at the screen can stop it. systemd then ends the service. The machine process notices that, stops
with a ramp and switches off, and the screen comes back a few seconds later.
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
from typing import Final

_LOGGER = logging.getLogger("xoriand.lifesign")

HANGS_AFTER_SECONDS: Final = 10.0
"""So lange darf die Schleife stehen. In der Unit steht mehr, denn der Start dauert."""


async def give_lifesigns(hangs_after_seconds: float = HANGS_AFTER_SECONDS) -> None:
    """Melde dich regelmäßig, falls systemd darauf wartet. Endet nur durch Abbruch."""
    address = os.environ.get("NOTIFY_SOCKET", "")
    if not address or "WATCHDOG_USEC" not in os.environ:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]  # So heißen Sockets, die in keinem Ordner liegen.
    limit = f"WATCHDOG_USEC={hangs_after_seconds * 1_000_000:.0f}\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as systemd:
        systemd.setblocking(False)
        while True:
            try:
                systemd.sendto(f"{limit}WATCHDOG=1".encode(), address)
                limit = ""
            except OSError as error:
                _LOGGER.warning("systemd nimmt kein Lebenszeichen an: %s", error)
            await asyncio.sleep(hangs_after_seconds / 4)
