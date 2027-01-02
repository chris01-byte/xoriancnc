"""Was hat welche Mesa-Karte? Für die Prüfung eines Profils (ADR-0029).

Wie LinuxCNC die Klemmen nennt, steht nicht hier, sondern in ``core.mesa_cards``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
from typing import Final, TypeGuard

_OWN_NETWORKS: Final = tuple(
    map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"))
)


@dataclass(frozen=True)
class Card:
    """Klemmen einer Karte, gezählt ab 0 wie in ihrem Handbuch."""

    label: str
    own_names: tuple[str, ...]
    """So nennen sich die Karten selbst, wenn man sie über das Netz fragt."""
    inputs: int
    outputs: int
    step_channels: int
    has_analog_output: bool
    spindle_terminals: tuple[str, ...] = ()
    """Ausgänge nur für die Spindel, die auf der Karte einen Namen statt einer Nummer haben."""
    analog_terminal: str | None = None
    """Nur wenn dieser Ausgang an ist, gibt die Karte eine Spannung für die Drehzahl aus."""

    def has_output(self, terminal: int | str) -> bool:
        """Melde, ob es diese Ausgangsklemme gibt."""
        if isinstance(terminal, str):
            return terminal in self.spindle_terminals
        return 0 <= terminal < self.outputs


# Quellen: sserial(9) und hostmot2(9), die Tabelle in pncconf und hm2_eth.c, alles LinuxCNC 2.9.4.
CARDS: Final[Mapping[str, Card]] = {
    "7i76e": Card(
        label="7i76E",
        own_names=("7I76E-16", "7I76EU"),
        inputs=32,
        outputs=16,
        step_channels=5,
        has_analog_output=True,
        spindle_terminals=("spinena", "spindir"),
        # Das sagt der Entwickler der Karten, nicht ihr Handbuch zu LinuxCNC (ADR-0029).
        analog_terminal="spinena",
    ),
    "7i95": Card(
        label="7i95",
        own_names=("7I95", "7I95T"),
        inputs=24,
        outputs=6,
        step_channels=6,
        has_analog_output=False,
    ),
    "7i96s": Card(
        label="7i96S",
        own_names=("7I96S",),
        inputs=11,
        outputs=6,
        step_channels=5,
        has_analog_output=True,
    ),
}


def is_card_address(address: object) -> TypeGuard[str]:
    """Kann dort eine Karte am eigenen Netzwerkkabel hängen?"""
    # SAFETY: The driver sends a thousand packets a second to this address. Beyond the own network
    # they would reach a stranger.
    try:
        return isinstance(address, str) and any(
            IPv4Address(address) in network for network in _OWN_NETWORKS
        )
    except ValueError:
        return False
