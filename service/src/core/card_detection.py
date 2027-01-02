"""Fragt eine Mesa-Karte nach ihrem Namen (ADR-0029).

Das Protokoll ist LBP16 über UDP, so wie es der Treiber ``hm2_eth`` von LinuxCNC 2.9.4 beim Start
benutzt. Die Frage liest nur. An einer echten Karte ist sie nicht erprobt.
"""

from __future__ import annotations

import socket
from typing import Final

UDP_PORT: Final = 27181
# Lesen, 16 Bit je Wort, Bereich „Angaben zur Karte“, acht Worte ab Adresse 0.
QUESTION: Final = (0x5D88).to_bytes(2, "little") + bytes(2)
_NAME_LENGTH: Final = 16
_TRIES: Final = 3


def ask_for_name(address: str, port: int = UDP_PORT, seconds: float = 0.25) -> str | None:
    """Nenne, wie sich die Karte unter dieser Adresse meldet, ``None`` ohne brauchbare Antwort."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.settimeout(seconds)
        for _ in range(_TRIES):
            try:
                # Danach nimmt dieser Anschluss nur noch Antworten von dort an.
                connection.connect((address, port))
                connection.send(QUESTION)
                answer = connection.recv(64)
            except OSError:
                continue
            name = answer.split(b"\0")[0].decode("ascii", "replace")
            if len(answer) == _NAME_LENGTH and name.isascii() and name.isprintable():
                return name.strip() or None
    return None
