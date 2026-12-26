"""Wer in den Service hineinkommt und was er dort darf (ADR-0028).

SAFETY: No right ever follows from an address. A web page opened on the machine's own computer also
comes from 127.0.0.1, and in the trial one of them moved the axes. A role comes from a secret alone,
and which secret counts depends on the entrance.
"""

from __future__ import annotations

import hmac
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal, Protocol

if TYPE_CHECKING:
    # Das Werkzeug für die Netzfreigabe läuft als root und kommt ohne fremde Pakete aus.
    from multidict import CIMultiDictProxy

AccessRole = Literal["observer", "operator"]
AccessMethod = Literal["access_key", "password"]


@dataclass(frozen=True)
class Admission:
    """Antwort auf ein Geheimnis: eine Rolle oder der Grund, warum es keine gibt."""

    role: AccessRole | None = None
    reason: Literal["invalid_secret", "locked"] | None = None
    locked_seconds: int | None = None


INVALID_SECRET: Final = Admission(reason="invalid_secret")


class Gate(Protocol):
    """Prüft, ob jemand das Geheimnis eines Zugangs kennt."""

    @property
    def method(self) -> AccessMethod:
        """Nenne, was dieser Zugang verlangt."""

    async def admit(self, secret: str) -> Admission:
        """Vergib eine Rolle oder sage, warum nicht."""


class KeyGate:
    """Der Zugang am Rechner: Wer den Zugangsschlüssel kennt, darf bedienen."""

    method: AccessMethod = "access_key"

    def __init__(self, key: str) -> None:
        self._key = key.encode()

    async def admit(self, secret: str) -> Admission:
        """Vergleiche ohne Sperre. 256 zufällige Bit errät niemand."""
        # SAFETY: In constant time, and no lock: Nobody else's mistakes keep the operator out.
        if hmac.compare_digest(secret.encode(errors="replace"), self._key):
            return Admission("operator")
        return INVALID_SECRET


class Entrance:
    """Einer der Wege in den Service: seine Namen, sein Geheimnis und die Ausweise, die er gab."""

    def __init__(self, gate: Gate, scheme: Literal["http", "https"], names: Iterable[str]) -> None:
        self.gate = gate
        self.address = ""
        """Unter dieser Adresse öffnet ein Browser die Oberfläche."""
        self._scheme = scheme
        self._names = tuple(name.lower() for name in names)
        self._hosts: frozenset[str] = frozenset()
        self._origins: frozenset[str] = frozenset()
        self._tokens: dict[str, AccessRole] = {}

    @property
    def is_local(self) -> bool:
        """Melde, ob dieser Zugang nur vom Rechner selbst zu erreichen ist."""
        return self.gate.method == "access_key"

    def listen_on(self, port: int) -> None:
        """Lege fest, unter welchen Adressen die eigene Oberfläche läuft."""
        self.address = f"{self._scheme}://{self._names[0]}:{port}"
        self._hosts = frozenset(f"{name}:{port}" for name in self._names)
        self._origins = frozenset(f"{self._scheme}://{host}" for host in self._hosts)

    def objection(self, headers: CIMultiDictProxy[str]) -> str | None:
        """Sage, woran eine Anfrage scheitert, die nicht von der eigenen Oberfläche kommt.

        SAFETY: This is what keeps every other web page out. With a name of its own pointing to
        this computer (DNS rebinding) a page is its own origin, so the name has to be checked too.
        """
        hosts = headers.getall("Host", [])
        if len(hosts) != 1 or hosts[0].lower() not in self._hosts:
            return f"Rechnername {_quoted(hosts)}"
        origins = headers.getall("Origin", [])
        if any(origin not in self._origins for origin in origins):
            return f"Herkunft {_quoted(origins)}"
        # Bilder und Skripte fordert eine fremde Seite ohne „Origin“ an. Sie darf die Oberfläche
        # nur als ganze Seite öffnen, so wie es auch die Startseite tut.
        site = headers.get("Sec-Fetch-Site", "same-origin")
        opens_page = (headers.get("Sec-Fetch-Mode"), headers.get("Sec-Fetch-Dest")) == (
            "navigate",
            "document",
        )
        if site not in {"same-origin", "none"} and not opens_page:
            return f"fremde Seite ({_quoted([site])})"
        return None

    def issue_token(self, role: AccessRole) -> str:
        """Stelle einen Ausweis für die HTTP-Anfragen einer Verbindung aus."""
        token = secrets.token_urlsafe(32)
        self._tokens[token] = role
        return token

    def role_of(self, token: str | None) -> AccessRole | None:
        """Nenne die Rolle zu einem Ausweis dieses Zugangs."""
        return None if token is None else self._tokens.get(token)

    def revoke_token(self, token: str | None) -> None:
        """Ein Ausweis endet mit seiner Verbindung."""
        if token is not None:
            self._tokens.pop(token, None)


def _quoted(values: Iterable[str]) -> str:
    """Kürze, was ein Fremder geschickt hat. Es kommt ins Protokoll."""
    return ", ".join(repr(value[:80]) for value in values) or "fehlt"
