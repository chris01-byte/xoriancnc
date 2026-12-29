"""Anschluss des Maschinenprozesses an ein nachgebildetes HAL. Am echten prüft ihn der Prüfstand."""

from __future__ import annotations

from typing import Any

import pytest

from core.machine.homing_watch import HomingSample
from core.machine.pins import Pins


class HalDouble:
    """Das Modul ``hal`` von LinuxCNC, soweit ``Pins`` es braucht."""

    HAL_BIT, HAL_S32, HAL_IN, HAL_OUT = "bit", "s32", "in", "out"

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        """Pins und Signale anderer. Gelesen werden sie beim Namen, mit der Sperre des HAL."""
        self.read_by_name: list[str] = []
        self.own: dict[str, Any] = {}
        self.directions: dict[str, str] = {}
        self.wires: dict[str, str] = {}
        self.is_ready = False

    def component(self, name: str) -> HalDouble:
        assert name == "xorian"
        return self

    def newpin(self, name: str, kind: str, direction: str) -> None:
        assert not self.is_ready
        self.own[name], self.directions[name] = 0 if kind == self.HAL_S32 else False, direction

    def ready(self) -> None:
        self.is_ready = True

    def connect(self, pin: str, signal: str) -> None:
        assert self.is_ready
        self.wires[pin.removeprefix("xorian.")] = signal

    def __getitem__(self, name: str) -> object:
        return self.own[name]

    def __setitem__(self, name: str, value: object) -> None:
        assert self.directions[name] == self.HAL_OUT
        self.own[name] = value

    def get_value(self, name: str) -> object:
        self.read_by_name.append(name)
        return self.values[name]


@pytest.fixture
def hal() -> HalDouble:
    return HalDouble()


def test_reads_card_and_drives_from_pins_of_its_own(hal: HalDouble) -> None:
    """# SAFETY: Ohne sie erfährt niemand, dass die Karte ausgefallen ist. Beim Namen gelesen bliebe
    das ganze HAL gesperrt, wenn der Prozess dabei stirbt."""
    pins = Pins(hal, {"card": "xorian-card-ok"}, {"x-min": "in-x-min", "y-fault": "in-y-fault"})  # type: ignore[arg-type]
    wires = {name: hal.wires[name] for name in ("card-ok", "in-x-min", "in-y-fault")}
    assert wires == {
        "card-ok": "xorian-card-ok",
        "in-x-min": "in-x-min",
        "in-y-fault": "in-y-fault",
    }

    assert (pins.condition("card"), pins.condition("drives")) == (False, None)
    hal.own["card-ok"] = hal.own["in-y-fault"] = True
    assert pins.condition("card") is True
    assert pins.inputs == {"x-min": False, "y-fault": True}
    assert hal.read_by_name == []


def test_a_simulator_has_neither_card_nor_drives(hal: HalDouble) -> None:
    pins = Pins(hal)  # type: ignore[arg-type]
    assert (pins.condition("card"), pins.condition("drives"), pins.inputs) == (None, None, {})
    assert hal.wires == {name: f"xorian-{name}" for name in hal.own}


def test_every_heartbeat_changes_the_level(hal: HalDouble) -> None:
    """# SAFETY: Der Echtzeitteil achtet auf den Wechsel. Ein Pegel, der bleibt, ist keiner."""
    pins = Pins(hal)  # type: ignore[arg-type]
    levels = []
    for _ in range(4):
        pins.beat()
        levels.append(hal.own["heartbeat"])
    assert levels == [True, False, True, False]
    pins.arm(True)
    assert (hal.own["arm"], pins.heartbeat_seen, pins.heartbeat_echo) == (True, False, False)
    hal.own["heartbeat-ok"] = hal.own["heartbeat-echo"] = True
    assert (pins.heartbeat_seen, pins.heartbeat_echo) == (True, True)


def test_sees_the_release_as_linuxcnc_sees_it(hal: HalDouble) -> None:
    """# SAFETY: An den Pins von LinuxCNC selbst, sonst fiele eine überbrückte Kette nicht auf."""
    pins = Pins(hal)  # type: ignore[arg-type]
    hal.values = {
        "motion.enable": True,
        "iocontrol.0.emc-enable-in": False,
        "motion.feed-inhibit": True,
        "motion.feed-hold": True,
        "motion.jog-stop": False,
    }
    assert (pins.released, pins.estop_chain_closed, pins.braking) == (True, False, False)
    hal.values["motion.jog-stop"] = True
    assert pins.braking
    hal.values["motion.feed-hold"] = False
    assert not pins.braking


def test_reads_the_tool_change_and_the_homing(hal: HalDouble) -> None:
    pins = Pins(hal)  # type: ignore[arg-type]
    hal.own["tool-number"] = 7
    assert pins.requested_tool is None
    hal.own["tool-change"] = True
    assert (pins.requested_tool, pins.tool_confirmed) == (7, False)
    pins.confirm_tool(True)
    hal.own["tool-changed"] = True
    assert (hal.own["tool-confirm"], pins.tool_confirmed) == (True, True)

    hal.values = {
        "joint.1.home-sw-in": True,
        "joint.1.home-state": 5,
        "joint.1.motor-offset": 1.5,
        "joint.1.pos-cmd": -2.0,
    }
    assert pins.homing(1) == HomingSample(state=5, is_tripped=True, offset_mm=1.5, place_mm=-2.0)
