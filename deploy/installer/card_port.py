"""Richtet den Netzwerkanschluss ein, an dem die Mesa-Karte steckt.

Die Karte hat eine feste Adresse und vergibt keine. Der Anschluss braucht deshalb eine im selben
Bereich, und an ihm darf nichts anderes hängen.
"""

from __future__ import annotations

import ipaddress
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from installer.computer import Computer, Failure

USUAL_CARD: Final = "192.168.1.121"
_SETTINGS: Final = "/etc/netplan/60-xoriancnc-card.yaml"
_PORTS: Final = "/sys/class/net"


@dataclass(frozen=True)
class Port:
    """Ein Netzwerkanschluss dieses Rechners."""

    name: str
    hardware: str
    has_cable: bool
    addresses: tuple[str, ...]
    """IPv4, mit der Länge des Netzes dahinter."""

    @property
    def told(self) -> str:
        """Beschreibe ihn so, dass man ihn am Gehäuse wiederfindet."""
        cable = "Kabel steckt" if self.has_cable else "kein Kabel"
        used = f", benutzt als {', '.join(self.addresses)}" if self.addresses else ""
        return f"{self.name} ({self.hardware}), {cable}{used}"


def ports_of(computer: Computer) -> list[Port]:
    """Nenne alle Anschlüsse mit Kabel, kein WLAN und nichts Gedachtes."""
    listed = json.loads(computer.run("ip", "-j", "address") or "[]")
    found = []
    for entry in listed:
        folder = computer.path(f"{_PORTS}/{entry['ifname']}")
        if not (folder / "device").exists() or (folder / "wireless").exists():
            continue
        addresses = tuple(
            f"{address['local']}/{address['prefixlen']}"
            for address in entry.get("addr_info", ())
            if address["family"] == "inet"
        )
        has_cable = "LOWER_UP" in entry.get("flags", ())
        found.append(Port(entry["ifname"], entry.get("address", "?"), has_cable, addresses))
    return found


def settings_for(port: Port, card: str, others: list[Port]) -> str:
    """Baue die Datei für netplan.

    SAFETY: If another network of this computer uses the same range, nobody knows which cable a
    packet takes. The card would fall silent now and then, in the middle of a program.
    """
    network = ipaddress.ip_network(f"{card}/24", strict=False)
    for other in others:
        for address in other.addresses:
            if ipaddress.ip_interface(address).network.overlaps(network):
                raise Failure(
                    f"Der Anschluss {other.name} benutzt schon {address}, also denselben Bereich "
                    f"wie die Karte ({card}). Dann findet der Rechner sie nur manchmal. Die Karte "
                    "mit ihrer Steckbrücke auf 10.10.10.10 umstellen und hier noch einmal beginnen:"
                    " sudo xoriancnc card-port --card 10.10.10.10"
                )
    own = network.network_address + (1 if int(ipaddress.ip_address(card)) % 256 != 1 else 2)
    return (
        "# Erzeugt von „xoriancnc card-port“: Hier steckt die Mesa-Karte und sonst nichts.\n"
        "network:\n  version: 2\n  ethernets:\n"
        f"    {port.name}:\n"
        "      dhcp4: false\n      dhcp6: false\n      link-local: []\n"
        # Sonst wartete der Start bis zu zwei Minuten auf eine Karte ohne Strom.
        "      optional: true\n"
        f"      addresses: [{own}/24]\n"
    )


def set_up(computer: Computer, card: str, choose: Callable[[list[Port]], Port]) -> str:
    """Richte den Anschluss ein und sage, ob sich dort eine Karte meldet."""
    try:
        ipaddress.IPv4Address(card)
    except ValueError as error:
        raise Failure(f"„{card}“ ist keine Adresse wie {USUAL_CARD}.") from error
    ports = ports_of(computer)
    if not ports:
        raise Failure("Dieser Rechner hat keinen Netzwerkanschluss für ein Kabel.")
    port = choose(ports)
    others = [other for other in ports if other.name != port.name]
    computer.write(_SETTINGS, settings_for(port, card, others), 0o600)
    computer.run("netplan", "apply")
    for _ in range(10):
        name = _ask_for_name(card)
        if name is not None:
            return f"Unter {card} meldet sich eine {name}."
        computer.sleep(1.0)
    return (
        f"Der Anschluss {port.name} ist eingerichtet. Unter {card} meldet sich noch keine Karte. "
        "Hat sie Strom, und steckt das Kabel?"
    )


def _ask_for_name(card: str) -> str | None:
    source = str(Path(__file__).resolve().parents[2] / "service" / "src")
    if source not in sys.path:
        sys.path.insert(0, source)
    from core.card_detection import ask_for_name

    return ask_for_name(card)
