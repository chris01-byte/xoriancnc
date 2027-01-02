"""HAL-Anschlüsse des Maschinenprozesses.

Freigabekette (ADR-0024), Werkzeugwechsel (ADR-0027), Referenzschalter (ADR-0035), die Eingänge
einer Karte (ADR-0029), der Taster in der Spindel (ADR-0031) und die Z-Sperre (ADR-0032).
"""

from __future__ import annotations

from collections.abc import Mapping
from types import ModuleType

from core.machine.homing_watch import HomingSample
from core.machine.release_chain import BRAKE_PINS, RELEASE_PIN

_COMPONENT = "xorian"
_ESTOP_CHAIN_PIN = "iocontrol.0.emc-enable-in"


class Pins:
    """Gibt das Lebenszeichen, bedient den Werkzeugwechsel und liest, was der Status nicht nennt."""

    def __init__(
        self,
        hal: ModuleType,
        conditions: Mapping[str, str] | None = None,
        inputs: Mapping[str, str] | None = None,
        *,
        z_place: str,
        has_probe: bool = False,
        card_silent: str | None = None,
    ) -> None:
        """``z_place`` ist das Signal, an dem der Antrieb meldet, wo Z steht, ``card_silent`` das,
        an dem ihr Treiber meldet, dass die Karte nicht mehr antwortet."""
        self._hal = hal
        self._conditions = dict(conditions or {})
        self._inputs = dict(inputs or {})
        self._component = hal.component(_COMPONENT)
        # SAFETY: Pins of its own instead of asking for those of the card by their names. That needs
        # the lock of the whole HAL, and it stays closed if this process dies with it in its hand.
        watched = {
            **{f"{name}-ok": signal for name, signal in self._conditions.items()},
            **{f"in-{name}": signal for name, signal in self._inputs.items()},
            **({} if card_silent is None else {"card-silent": card_silent}),
        }
        self._notices_silence = card_silent is not None
        signals = {**watched, "z-place": z_place}
        self._has_probe = has_probe
        about_the_probe = ("probe-is-in", "probe-may-be-in") if has_probe else ()
        pins = {
            "heartbeat": (hal.HAL_BIT, hal.HAL_OUT),
            "arm": (hal.HAL_BIT, hal.HAL_OUT),
            "heartbeat-ok": (hal.HAL_BIT, hal.HAL_IN),
            "heartbeat-echo": (hal.HAL_BIT, hal.HAL_IN),
            "tool-change": (hal.HAL_BIT, hal.HAL_IN),
            "tool-number": (hal.HAL_S32, hal.HAL_IN),
            "tool-confirm": (hal.HAL_BIT, hal.HAL_OUT),
            "tool-changed": (hal.HAL_BIT, hal.HAL_IN),
            "z-hold": (hal.HAL_BIT, hal.HAL_OUT),
            "z-held": (hal.HAL_BIT, hal.HAL_IN),
            "z-place": (hal.HAL_FLOAT, hal.HAL_IN),
            **dict.fromkeys(watched, (hal.HAL_BIT, hal.HAL_IN)),
            **dict.fromkeys(about_the_probe, (hal.HAL_BIT, hal.HAL_OUT)),
        }
        for name, (kind, direction) in pins.items():
            self._component.newpin(name, kind, direction)
        self._component.ready()
        for name in pins:
            # Die Signale legt der Generator an: release_chain, probe_signal, z_lock und
            # configuration.
            hal.connect(f"{_COMPONENT}.{name}", signals.get(name, f"{_COMPONENT}-{name}"))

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

    def condition(self, name: str) -> bool | None:
        """Melde, ob ``card`` oder ``drives`` die Freigabe zulässt. ``None``: Niemand prüft es."""
        return bool(self._component[f"{name}-ok"]) if name in self._conditions else None

    @property
    def card_is_silent(self) -> bool:
        """Melde, ob die Karte nicht mehr antwortet. Sonst hat sie selbst etwas abgeschaltet."""
        return self._notices_silence and bool(self._component["card-silent"])

    @property
    def inputs(self) -> dict[str, bool]:
        """Nenne die Eingänge der Karte: ausgelöst, gemeldet oder erreicht."""
        return {name: bool(self._component[f"in-{name}"]) for name in self._inputs}

    def tell_about_the_probe(self, *, is_in: bool, may_be_in: bool) -> None:
        """Sag dem Echtzeitteil, ob der Taster in der Spindel steckt, und ob es sein kann."""
        if self._has_probe:
            self._component["probe-is-in"] = is_in
            self._component["probe-may-be-in"] = may_be_in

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

    def hold_z(self, active: bool) -> None:
        """Verlange die Z-Sperre. Ohne das löst sie sich, sobald nichts mehr dagegen spricht."""
        self._component["z-hold"] = active

    @property
    def z_is_held(self) -> bool:
        """Melde, ob der Echtzeitteil Z gerade festhält."""
        return bool(self._component["z-held"])

    @property
    def z_place_mm(self) -> float:
        """Nenne, wo Z wirklich steht, so wie es der Antrieb zählt."""
        return float(self._component["z-place"])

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
