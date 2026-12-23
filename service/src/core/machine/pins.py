"""HAL-Anschlüsse des Maschinenprozesses an der Freigabekette (ADR-0024)."""

from __future__ import annotations

from types import ModuleType

from core.machine.release_chain import BRAKE_PIN, RELEASE_PIN

_COMPONENT = "xorian"
_ESTOP_CHAIN_PIN = "iocontrol.0.emc-enable-in"


class Pins:
    """Gibt das Lebenszeichen und liest, was die Freigabekette daraus macht."""

    def __init__(self, hal: ModuleType) -> None:
        self._hal = hal
        self._component = hal.component(_COMPONENT)
        self._component.newpin("heartbeat", hal.HAL_BIT, hal.HAL_OUT)
        self._component.newpin("arm", hal.HAL_BIT, hal.HAL_OUT)
        self._component.newpin("heartbeat-ok", hal.HAL_BIT, hal.HAL_IN)
        self._component.ready()
        for pin in ("heartbeat", "arm", "heartbeat-ok"):
            # Die Signale legt der Generator mit release_chain.wiring_lines an.
            hal.connect(f"{_COMPONENT}.{pin}", f"{_COMPONENT}-{pin}")

    def beat(self) -> None:
        """Gib ein Lebenszeichen: Der Echtzeitteil achtet auf den Wechsel, nicht auf den Wert."""
        self._component["heartbeat"] = not self._component["heartbeat"]

    def arm(self, active: bool) -> None:
        """Schärfe die Kette. Nur die steigende Flanke hebt ein früheres Auslösen auf."""
        self._component["arm"] = active

    @property
    def heartbeat_seen(self) -> bool:
        """Melde, ob das Lebenszeichen im Echtzeitteil ankommt."""
        return bool(self._component["heartbeat-ok"])

    # Diese drei lesen absichtlich die Pins von LinuxCNC selbst, nicht die Signale der Kette.
    # Nur so fällt auf, wenn eigene HAL-Zeilen sie anders verdrahten.

    @property
    def braking(self) -> bool:
        """Melde, ob LinuxCNC den Vorschub anhält."""
        return bool(self._hal.get_value(BRAKE_PIN))

    @property
    def released(self) -> bool:
        """Melde, ob LinuxCNC die Achsen freigeben darf."""
        return bool(self._hal.get_value(RELEASE_PIN))

    @property
    def estop_chain_closed(self) -> bool:
        """Melde die Not-Aus-Kette so, wie LinuxCNC sie sieht."""
        return bool(self._hal.get_value(_ESTOP_CHAIN_PIN))
