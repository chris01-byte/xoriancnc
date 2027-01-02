"""Der Zugang im Netz: Freigabedatei, Kennwort und Verschlüsselung (ADR-0028).

Wer hier hereinkommt, darf zusehen, sonst nichts. Eingerichtet wird er mit
``deploy/configure-lan-access.py``. Ohne die Datei gibt es ihn nicht.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import math
import os
import secrets
import socket
import ssl
import stat
import time
import tomllib
import unicodedata
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from ipaddress import IPv4Address
from pathlib import Path
from typing import Final

from api.access import AccessMethod, Admission
from core.errors import plain_reason
from core.operation_log import record

DEFAULT_CONFIGURATION: Final = Path("/etc/xoriancnc/lan-access.toml")
NETWORK_PORT: Final = 8443
SHORTEST_PASSWORD: Final = 8
LONGEST_PASSWORD: Final = 128
CONNECTIONS_PER_DEVICE: Final = 32
CONNECTIONS_ALTOGETHER: Final = 256
_FREE_MISTAKES: Final = 5
_FIRST_LOCK_SECONDS: Final = 60.0
_LONGEST_LOCK_SECONDS: Final = 24 * 60 * 60.0
_REMEMBERED_MISTAKES: Final = 1000
# Feste Werte: Eine geänderte Datei darf keine Prüfung verlangen, die den Rechner lahmlegt.
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 16_384, 8, 1


class NetworkAccessError(ValueError):
    """Die Netzfreigabe ist unvollständig oder nicht sicher abgelegt."""


@dataclass(frozen=True)
class NetworkAccess:
    """Alles, was der Zugang im Netz braucht."""

    address: str
    """Netzwerkkarte, auf der er wartet; ``0.0.0.0`` heißt auf allen."""
    names: tuple[str, ...]
    """Unter diesen Namen und Adressen rufen andere Geräte den Rechner auf."""
    password_hash: str
    encryption: ssl.SSLContext


def _reason(error: Exception) -> str:
    return plain_reason(error) if isinstance(error, OSError) else f"{error}."


def load_network_access(path: Path) -> NetworkAccess | None:
    """Lies die Freigabe. Ohne Datei gibt es keine.

    Zertifikat und privater Schlüssel liegen daneben, in einer Datei mit der Endung ``.pem``.
    """
    try:
        document = tomllib.loads(_private_text(path))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise NetworkAccessError(f"{path} lässt sich nicht lesen. {_reason(error)}") from error
    settings = document.get("lan_access")
    settings = settings if isinstance(settings, dict) else {}
    address, names = settings.get("address"), settings.get("names")
    password_hash = settings.get("password_hash")
    if (
        not isinstance(address, str)
        or not isinstance(names, list)
        or not names
        or not all(isinstance(name, str) and name for name in names)
        or not isinstance(password_hash, str)
        or _parsed_hash(password_hash) is None
    ):
        raise NetworkAccessError(
            f"{path} ist unvollständig oder von einer älteren Fassung. Bitte mit "
            "deploy/configure-lan-access.py neu einrichten."
        )
    try:
        IPv4Address(address)
    except ValueError as error:
        # SAFETY: A name would be looked up in the network. That stopped the whole service for 10 s
        # every time, and with it every „Stopp“.
        raise NetworkAccessError(
            f"In {path} steht als Adresse „{address}“. Dort muss eine IPv4-Adresse stehen."
        ) from error
    certificate = path.with_suffix(".pem")
    encryption = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        _private_text(certificate)
        # Ohne Kennwort fragte OpenSSL im Terminal danach, und der Service startete nicht zu Ende.
        encryption.load_cert_chain(certificate, password="")
    except (OSError, UnicodeDecodeError) as error:
        raise NetworkAccessError(
            f"Die Datei {certificate} mit dem Zertifikat lässt sich nicht benutzen. "
            f"{_reason(error)}"
        ) from error
    return NetworkAccess(address, tuple(names), password_hash, encryption)


def _private_text(path: Path) -> str:
    """Lies eine Datei, die weder andere Konten lesen noch die Gruppe ändern kann."""
    with path.open(encoding="utf-8") as file:
        status = os.fstat(file.fileno())
        if status.st_uid not in {0, os.geteuid()} or stat.S_IMODE(status.st_mode) & 0o027:
            raise NetworkAccessError(
                f"{path} muss root oder dem Benutzerkonto des Service gehören und die Rechte 0640 "
                "oder 0600 haben."
            )
        return file.read()


def make_password_hash(password: str) -> str:
    """Erzeuge den Hash, der in der Freigabedatei steht."""
    if not SHORTEST_PASSWORD <= len(password) <= LONGEST_PASSWORD:
        raise NetworkAccessError(
            f"Das Kennwort braucht {SHORTEST_PASSWORD} bis {LONGEST_PASSWORD} Zeichen."
        )
    if password != password.strip():
        raise NetworkAccessError(
            "Das Kennwort darf nicht mit einem Leerzeichen anfangen oder aufhören."
        )
    salt = secrets.token_bytes(16)
    digest = _digest(password, salt)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def _bytes(password: str) -> bytes:
    """Schreibe Umlaute immer gleich. Manches Gerät schickt sie als Buchstabe und zwei Punkte."""
    return unicodedata.normalize("NFC", password).encode(errors="replace")


def _digest(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        _bytes(password),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=32,
    )


def _parsed_hash(encoded: str) -> tuple[bytes, bytes] | None:
    """Zerlege einen Hash in Salz und Prüfwert."""
    prefix = f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}$"
    salt, _, digest = encoded.removeprefix(prefix).partition("$")
    with suppress(ValueError):
        parsed = bytes.fromhex(salt), bytes.fromhex(digest)
        if (len(parsed[0]), len(parsed[1])) == (16, 32):
            return parsed
    return None


class PasswordGate:
    """Der Zugang im Netz: Wer das Kennwort kennt, darf zusehen."""

    method: AccessMethod = "password"

    def __init__(
        self, password_hash: str, *, monotonic: Callable[[], float] = time.monotonic
    ) -> None:
        parsed = _parsed_hash(password_hash)
        if parsed is None:
            raise NetworkAccessError("Der Hash des Kennworts ist ungültig.")
        self._salt, self._digest = parsed
        self._monotonic = monotonic
        self._wrong: set[bytes] = set()
        """Geprüfte falsche Kennwörter. Dasselbe noch einmal hilft niemandem beim Raten."""
        # SAFETY: Checking a password takes 50 ms. In the event loop it would hold up every stop,
        # and in the threads of asyncio.to_thread everything that needs one of them.
        self._checking = ThreadPoolExecutor(max_workers=1, thread_name_prefix="password")
        self._turn = asyncio.Lock()
        """Nur ein Versuch zugleich, über alle Geräte. Sonst überholten viele die Zählung."""
        self._mistakes = 0
        self._locked_until = -math.inf

    async def admit(self, secret: str) -> Admission:
        """Prüfe ein Kennwort. Nach fünf falschen ist der Zugang für alle eine Zeit lang zu.

        Dasselbe falsche zählt nur einmal. Nach einem neuen Kennwort sperrten sonst ein paar offene
        Tablets, die noch das alte kennen, das Netz auch für das richtige.
        """
        async with self._turn:
            fingerprint = hashlib.sha256(self._salt + _bytes(secret)).digest()
            if fingerprint in self._wrong:
                return Admission(reason="invalid_secret", locked_seconds=self._locked_seconds)
            if self._locked_seconds is not None:
                return Admission(reason="locked", locked_seconds=self._locked_seconds)
            is_right = await asyncio.get_running_loop().run_in_executor(
                self._checking, self._is_right, secret
            )
            if is_right:
                self._mistakes = 0
                return Admission("observer")
            if len(self._wrong) >= _REMEMBERED_MISTAKES:
                self._wrong.clear()
            self._wrong.add(fingerprint)
            self._mistakes += 1
            doublings = self._mistakes - _FREE_MISTAKES
            if doublings >= 0:
                # Größere Potenzen als nötig wären irgendwann keine Zahl mehr.
                seconds = min(_FIRST_LOCK_SECONDS * 2 ** min(doublings, 20), _LONGEST_LOCK_SECONDS)
                self._locked_until = self._monotonic() + seconds
                record(
                    "access",
                    "warning",
                    f"{self._mistakes} falsche Kennwörter nacheinander. Der Zugang im Netz ist "
                    f"{seconds:.0f} s lang gesperrt.",
                )
            return Admission(reason="invalid_secret", locked_seconds=self._locked_seconds)

    @property
    def _locked_seconds(self) -> int | None:
        """Nenne, wie lange die Sperre noch dauert, ohne eine ``None``."""
        seconds = self._locked_until - self._monotonic()
        return math.ceil(seconds) if seconds > 0 else None

    def _is_right(self, secret: str) -> bool:
        return hmac.compare_digest(_digest(secret, self._salt), self._digest)


class LimitedListener(socket.socket):
    """Nimmt nur so viele Verbindungen an, dass für die Maschine genug übrig bleibt.

    SAFETY: Every connection costs a file number, also one that never finishes its encryption and
    that the web server therefore does not know. Without any left nobody gets in any more, not even
    the machine's own screen.
    """

    def __init__(self, address: str, port: int) -> None:
        super().__init__(socket.AF_INET, socket.SOCK_STREAM)
        self._open: Counter[str] = Counter()
        try:
            self.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.bind((address, port))
        except OSError:
            self.close()
            raise

    def accept(self) -> tuple[socket.socket, tuple[str, int]]:
        """Nimm die nächste Verbindung an oder weise sie ab, wenn es zu viele sind."""
        accepted, peer = super().accept()
        device = str(peer[0])
        if (
            self._open[device] >= CONNECTIONS_PER_DEVICE
            or self._open.total() >= CONNECTIONS_ALTOGETHER
        ):
            accepted.close()
            raise ConnectionAbortedError  # So übergeht asyncio sie und nimmt die nächste.
        self._open[device] += 1
        connection = _CountedConnection(self.family, self.type, self.proto, accepted.detach())
        connection.on_close = lambda: self._forget(device)
        return connection, peer

    def _forget(self, device: str) -> None:
        self._open[device] -= 1
        if self._open[device] <= 0:
            del self._open[device]


class _CountedConnection(socket.socket):
    """Meldet, wenn sie zu ist."""

    on_close: Callable[[], None] | None = None

    def close(self) -> None:
        """Schließe die Verbindung und gib ihren Platz frei."""
        super().close()
        on_close, self.on_close = self.on_close, None
        if on_close is not None:
            on_close()
