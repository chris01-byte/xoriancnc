"""HAL-Anschlüsse des Maschinenprozesses.

Freigabekette (ADR-0024), Werkzeugwechsel (ADR-0027) und Referenzschalter (ADR-0035).
"""

from __future__ import annotations

from types import ModuleType

from core.machine.homing_watch import HomingSample
from core.machine.release_chain import BRAKE_PINS, RELEASE_PIN

_COMPONENT = "xorian"
_ESTOP_CHAIN_PIN = "iocontrol.0.emc-enable-in"


class Pins:
    """Gibt das Lebenszeichen, bedient den Werkzeugwechsel und liest, was der Status nicht nennt."""

    def __init__(self, hal: ModuleType) -> None:
        self._hal = hal
        self._component = hal.component(_COMPONENT)
        pins = {
            "heartbeat": (hal.HAL_BIT, hal.HAL_OUT),
            "arm": (hal.HAL_BIT, hal.HAL_OUT),
            "heartbeat-ok": (hal.HAL_BIT, hal.HAL_IN),
            "heartbeat-echo": (hal.HAL_BIT, hal.HAL_IN),
            "tool-change": (hal.HAL_BIT, hal.HAL_IN),
            "tool-number": (hal.HAL_S32, hal.HAL_IN),
            "tool-confirm": (hal.HAL_BIT, hal.HAL_OUT),
            "tool-changed": (hal.HAL_BIT, hal.HAL_IN),
        }
        for name, (kind, direction) in pins.items():
            self._component.newpin(name, kind, direction)
        self._component.ready()
        for name in pins:
            # Die Signale legt der Generator an, siehe release_chain und configuration.
            hal.connect(f"{_COMPONENT}.{name}", f"{_COMPONENT}-{name}")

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

    @property
    def heartbeat_echo(self) -> bool:
        """Lies das Lebenszeichen, wie der Echtzeitteil es zuletzt weitergegeben hat."""
        return bool(self._component["heartbeat-echo"])

    @property
    def requested_tool(self) -> int | None:
        """Nenne das Werkzeug, auf das LinuxCNC wartet. ``None``, solange es nicht wartet."""
        return int(self._component["tool-number"]) if self._component["tool-change"] else None

    @property
    def tool_confirmed(self) -> bool:
        """Melde, ob LinuxCNC eine Bestätigung sieht. Sie verfällt, sobald es sie genommen hat."""
        return bool(self._component["tool-changed"])

    def confirm_tool(self, active: bool) -> None:
        """Bestätige das eingesetzte Werkzeug. Nur die steigende Flanke zählt."""
        self._component["tool-confirm"] = active

    # Diese drei lesen absichtlich die Pins von LinuxCNC selbst, nicht die Signale der Kette.
    # Nur so fällt auf, wenn eigene HAL-Zeilen sie anders verdrahten.

    @property
    def braking(self) -> bool:
        """Melde, ob LinuxCNC Programme und Jogs anhält."""
        return all(self._hal.get_value(pin) for pin in BRAKE_PINS)

    @property
    def released(self) -> bool:
        """Melde, ob LinuxCNC die Achsen freigeben darf."""
        return bool(self._hal.get_value(RELEASE_PIN))

    @property
    def estop_chain_closed(self) -> bool:
        """Melde die Not-Aus-Kette so, wie LinuxCNC sie sieht."""
        return bool(self._hal.get_value(_ESTOP_CHAIN_PIN))

    def home_switch_tripped(self, joint: int) -> bool:
        """Melde, ob LinuxCNC den Referenzschalter dieses Gelenks als ausgelöst sieht."""
        return bool(self._hal.get_value(f"joint.{joint}.home-sw-in"))

    def homing(self, joint: int) -> HomingSample:
        """Lies, wie weit die Referenzfahrt dieses Gelenks ist (``core.machine.homing_watch``)."""
        return HomingSample(
            state=int(self._hal.get_value(f"joint.{joint}.home-state")),
            is_tripped=self.home_switch_tripped(joint),
            offset_mm=float(self._hal.get_value(f"joint.{joint}.motor-offset")),
            place_mm=float(self._hal.get_value(f"joint.{joint}.pos-cmd")),
        )
