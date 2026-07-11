#!/usr/bin/env python3
"""Schreibe atomar einen scrypt-PIN-Hash für die optionale LAN-Freigabe."""

from __future__ import annotations

import getpass
import hashlib
import os
import secrets
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    """Frage eine PIN ab, ohne sie in Argumenten oder Logs zu hinterlassen."""
    if len(argv) > 2:
        print(f"usage: {Path(argv[0]).name} [CONFIG_PATH]", file=sys.stderr)
        return 2
    destination = Path(argv[1]) if len(argv) == 2 else Path("/etc/xoriancnc/lan-access.toml")
    pin = getpass.getpass("LAN-PIN: ")
    confirmation = getpass.getpass("LAN-PIN wiederholen: ")
    if pin != confirmation:
        print("Die PIN-Eingaben stimmen nicht überein.", file=sys.stderr)
        return 2
    if not 4 <= len(pin) <= 128:
        print("Die PIN muss zwischen 4 und 128 Zeichen lang sein.", file=sys.stderr)
        return 2
    _write_config(destination, _make_pin_hash(pin))
    print(f"LAN-Freigabe konfiguriert: {destination} (Modus 0600)")
    return 0


def _make_pin_hash(pin: str) -> str:
    """Erzeuge das stabile Dateiformat, das der Service verifiziert."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(pin.encode("utf-8"), salt=salt, n=16_384, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${digest.hex()}"


def _write_config(destination: Path, pin_hash: str) -> None:
    """Ersetze die Konfiguration atomar und ausschließlich mit Modus 0600."""
    destination.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{secrets.token_hex(8)}.tmp")
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write("[lan_access]\n")
            handle.write(f'pin_hash = "{pin_hash}"\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
