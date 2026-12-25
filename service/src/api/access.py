"""PIN-geschützte Rollen für bewusst freigegebenen LAN-Zugriff.

Die Implementierung verwendet ausschließlich ``hashlib.scrypt`` aus der
Standardbibliothek. Der PIN verlässt den Anmeldeaufruf nicht und wird weder
geloggt noch persistent im Service gehalten.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import secrets
import stat
import time
import tomllib
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from weakref import WeakValueDictionary

AccessRole = Literal["observer", "operator"]
Sleep = Callable[[float], Awaitable[None]]


class LanAccessError(ValueError):
    """Die lokale Deploy-Konfiguration für eine LAN-Freigabe ist unsicher."""


@dataclass(frozen=True)
class LanAccessConfig:
    """Validierter scrypt-Hash aus der ausschließlich lokalen Deploy-Datei."""

    pin_hash: str


@dataclass(frozen=True)
class AccessResult:
    """Ergebnis eines LAN-Handshakes ohne den übermittelten PIN zu behalten."""

    accepted: bool
    role: AccessRole | None
    token: str | None
    reason: Literal["invalid_pin", "internal_error"] | None = None


class LanAccessPolicy:
    """Prüft Rollen und HTTP-Token für eine einzelne Service-Instanz."""

    def __init__(
        self,
        config: LanAccessConfig | None,
        *,
        sleeper: Sleep = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        token_factory: Callable[[], str] = lambda: secrets.token_urlsafe(32),
    ) -> None:
        self._config = config
        self._sleeper = sleeper
        self._monotonic = monotonic
        self._token_factory = token_factory
        # SAFETY: Checking a PIN takes 50 ms. In the event loop it would hold up every stop, and in
        # the threads of asyncio.to_thread everything that needs one of them.
        self._checking = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pin")
        self._turns: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        """Jedes Gerät hat nur einen Versuch zugleich, über alle seine Verbindungen."""
        self._failed_attempts: dict[str, int] = {}
        self._tokens: dict[str, tuple[AccessRole, float]] = {}

    @property
    def lan_enabled(self) -> bool:
        return self._config is not None

    def initial_role(self, peer: str | None, token: str | None = None) -> AccessRole | None:
        """Liefere localhost sofort Bedienrecht, sonst nur ein gültiges Token."""
        if self._config is None or is_loopback(peer):
            return "operator"
        if token is None:
            return None
        stored = self._tokens.get(token)
        if stored is None:
            return None
        role, expires_at = stored
        if expires_at <= self._monotonic():
            self._tokens.pop(token, None)
            return None
        return role

    async def authenticate(self, peer: str | None, role: AccessRole, pin: str) -> AccessResult:
        """Prüfe eine PIN und bremse jeden Fehlversuch pro Gegenstelle."""
        config = self._config
        if config is None or is_loopback(peer):
            token = self._token_factory()
            self._tokens[token] = ("operator", self._monotonic() + 8 * 60 * 60)
            return AccessResult(True, "operator", token)
        key = _peer_key(peer)
        turn = self._turns.get(key)
        if turn is None:
            turn = self._turns[key] = asyncio.Lock()
        async with turn:
            is_right = await asyncio.get_running_loop().run_in_executor(
                self._checking, _verify_pin, pin, config.pin_hash
            )
            if is_right:
                self._failed_attempts.pop(key, None)
                token = self._token_factory()
                self._tokens[token] = (role, self._monotonic() + 8 * 60 * 60)
                return AccessResult(True, role, token)
            attempts = self._failed_attempts.get(key, 0) + 1
            self._failed_attempts[key] = attempts
            # SAFETY: A remote PIN guess never reaches machine commands and is
            # deliberately slowed before a new response can invite the next try.
            await self._sleeper(min(0.25 * (2 ** (attempts - 1)), 4.0))
            return AccessResult(False, None, None, "invalid_pin")

    def revoke(self, token: str | None) -> None:
        """Mache den HTTP-Token beim Ende seiner WebSocket-Sitzung ungültig."""
        if token is not None:
            self._tokens.pop(token, None)


def load_lan_access_config(bind_address: str, path: Path) -> LanAccessConfig | None:
    """Lade den Hash nur dann, wenn das Profil den Service ins LAN öffnet."""
    if is_loopback(bind_address):
        return None
    try:
        file_status = path.lstat()
    except OSError as error:
        raise LanAccessError("LAN-Freigabe verlangt /etc/xoriancnc/lan-access.toml.") from error
    if not stat.S_ISREG(file_status.st_mode):
        raise LanAccessError("Die LAN-Freigabe-Datei muss eine reguläre Datei sein.")
    if stat.S_IMODE(file_status.st_mode) != 0o600:
        raise LanAccessError("Die LAN-Freigabe-Datei muss Modus 0600 haben.")
    try:
        document = tomllib.loads(path.read_text(encoding="utf-8"))
        raw = document["lan_access"]["pin_hash"]
    except (KeyError, OSError, tomllib.TOMLDecodeError) as error:
        raise LanAccessError("Die LAN-Freigabe-Datei enthält keinen gültigen PIN-Hash.") from error
    if not isinstance(raw, str) or not _valid_pin_hash(raw):
        raise LanAccessError("Die LAN-Freigabe-Datei enthält keinen gültigen scrypt-PIN-Hash.")
    return LanAccessConfig(pin_hash=raw)


def make_pin_hash(pin: str) -> str:
    """Erzeuge einen serialisierbaren scrypt-Hash für das Deploy-Werkzeug."""
    if not isinstance(pin, str) or not 4 <= len(pin) <= 128:
        raise LanAccessError("Die PIN muss zwischen 4 und 128 Zeichen lang sein.")
    salt = secrets.token_bytes(16)
    n, r, p = 16_384, 8, 1
    digest = hashlib.scrypt(pin.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${digest.hex()}"


def _verify_pin(pin: str, encoded: str) -> bool:
    try:
        _name, raw_n, raw_r, raw_p, raw_salt, raw_digest = encoded.split("$", 5)
        digest = hashlib.scrypt(
            pin.encode("utf-8"),
            salt=bytes.fromhex(raw_salt),
            n=int(raw_n),
            r=int(raw_r),
            p=int(raw_p),
            dklen=len(bytes.fromhex(raw_digest)),
        )
        return hmac.compare_digest(digest, bytes.fromhex(raw_digest))
    except (TypeError, ValueError):
        return False


def _valid_pin_hash(value: str) -> bool:
    parts = value.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n, r, p = (int(part) for part in parts[1:4])
        salt = bytes.fromhex(parts[4])
        digest = bytes.fromhex(parts[5])
    except ValueError:
        return False
    # Die Parameter sind bewusst fest verdrahtet. Eine manipulierte lokale
    # Konfigurationsdatei darf beim ersten Login keinen unverhältnismäßig
    # teuren scrypt-Aufruf auslösen.
    return (n, r, p) == (16_384, 8, 1) and len(salt) == 16 and len(digest) == 32


def is_loopback(peer: str | None) -> bool:
    if peer is None:
        return False
    try:
        return ipaddress.ip_address(peer).is_loopback
    except ValueError:
        return False


def _peer_key(peer: str | None) -> str:
    return peer if peer is not None else "unknown"
