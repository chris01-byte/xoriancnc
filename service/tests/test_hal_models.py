"""Prüfstand und HAL-Modelle: Kontrollversuche für alle Integrationstests.

Sind die Tests mit LinuxCNC hier rot, liegt es an der Umgebung, nicht am Service.
In einem Container fehlt dann meist das Recht ``IPC_OWNER``.
"""

from __future__ import annotations

import json
from contextlib import suppress
from pathlib import Path
from random import Random

import pytest

from core.simulator import linuxcnc_available
from tests.hal import card_model, probe_model
from tests.hal.bench import run_hal, run_linuxcnc
from tests.hal.card_model import (
    CARDS,
    DRIVER_DEFAULTS,
    SerialLink,
    StepGenerator,
    Switch,
    input_level,
    pin_table,
    step_limits,
)
from tests.hal.probe_model import touches

needs_linuxcnc = pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed")


@pytest.mark.parametrize(
    ("x", "y", "tip_z", "tip_radius", "expected"),
    [
        (97.99, 100.0, -105.0, 2.0, False),  # Kante X, Kugel knapp davor
        (98.0, 100.0, -105.0, 2.0, True),  # Kante X, Kugel liegt an
        (98.0, 100.0, -99.9, 2.0, False),  # Kugel hängt über der Oberkante
        (130.0, 100.0, -99.99, 2.0, False),  # über der Fläche
        (130.0, 100.0, -100.0, 2.0, True),  # Unterseite der Kugel auf der Fläche
        (98.5, 78.5, -105.0, 2.0, False),  # Ecke: 2,12 mm entfernt
        (98.6, 78.6, -105.0, 2.0, True),  # Ecke: 1,98 mm entfernt
        (250.0, 200.0, -105.0, 2.0, False),  # Mitte der Bohrung
        (232.0, 200.0, -105.0, 2.0, True),  # Wand der Bohrung
        (232.1, 200.0, -105.0, 2.0, False),
        (350.0, 250.0, -110.0, 0.0, True),  # Werkzeugspitze auf dem Messtaster
        (350.0, 250.0, -109.99, 0.0, False),
        (361.0, 250.0, -120.0, 0.0, False),  # Werkzeugspitze neben dem Messtaster
    ],
)
def test_probe_touches_exactly_at_the_surface(
    x: float, y: float, tip_z: float, tip_radius: float, expected: bool
) -> None:
    """Die Geometrie stimmt auf ein Hundertstel, sonst taugt sie nicht als Maßstab."""
    assert touches(x, y, tip_z, tip_radius) is expected


def test_card_tables_match_the_terminals_of_the_boards() -> None:
    """Klemmenzahlen aus dem Handbuch: Die 7i95 hat keinen Analogausgang für die Spindel."""
    terminals = {name: (card.inputs, len(card.outputs)) for name, card in CARDS.items()}

    # An der 7i76E kommen zu den 16 Ausgängen die beiden Klemmen der Spindel.
    assert terminals == {"7i95": (24, 6), "7i76e": (32, 18), "7i96s": (11, 6)}
    assert "7i76.0.0.spinout" in pin_table(CARDS["7i76e"])
    assert not any("spin" in name for name in pin_table(CARDS["7i95"]))


def test_only_a_normally_closed_switch_reveals_a_broken_wire() -> None:
    """# SAFETY: Beim Schließer sieht ein Drahtbruch aus wie „nicht betätigt“."""
    normally_closed = Switch(axis=0, position=400.0, direction=1, normally_closed=True)
    normally_open = Switch(axis=0, position=400.0, direction=1, normally_closed=False)

    def level(switch: Switch | None, position: float, broken: bool = False) -> bool:
        return input_level(switch, [position], current=True, broken=broken)

    assert [level(normally_closed, x) for x in (399.0, 400.0)] == [True, False]
    assert [level(normally_open, x) for x in (399.0, 400.0)] == [False, True]
    assert level(normally_closed, 399.0, broken=True) == level(normally_closed, 400.0)
    assert level(normally_open, 400.0, broken=True) == level(normally_open, 399.0)
    assert level(None, 0.0) is True
    assert level(None, 0.0, broken=True) is False


def test_the_driver_gives_up_the_terminals_after_some_cycles() -> None:
    """So rechnet sserial.c: Danach bleiben alle Eingänge stehen, bis LinuxCNC neu startet."""
    link = SerialLink()
    assert [(link.advance(is_cut=False), link.state) for _ in range(4)] == [
        (False, 2),
        (True, 3),
        (True, 3),
        (True, 3),
    ]
    # Ein einzelner Aussetzer heilt.
    assert link.advance(is_cut=True) is False
    for _ in range(50):
        assert link.advance(is_cut=False) is True
    cycles = 0
    while link.state == SerialLink.RUNNING:
        assert link.advance(is_cut=True) is False
        cycles += 1
    assert cycles == 23
    assert (link.advance(is_cut=False), link.state) == (False, SerialLink.GIVEN_UP)


def test_pulse_times_and_maxvel_limit_the_axis() -> None:
    """Mit den Vorgabewerten des Treibers schafft eine Achse nur 229 mm/min (B-21)."""
    defaults = {**DRIVER_DEFAULTS, "position-scale": 800.0}
    configured = {**defaults, "steplen": 2500, "stepspace": 2500}

    assert step_limits(defaults).velocity * 60.0 == pytest.approx(229.0, abs=0.5)
    assert step_limits(configured).velocity == pytest.approx(250.0)
    assert step_limits({**configured, "maxvel": 62.5}).velocity == 62.5
    assert step_limits({**configured, "maxvel": 900.0}).velocity == pytest.approx(250.0)


@pytest.mark.parametrize(
    ("settings", "largest_error_mm"),
    [
        ({"steplen": 2500, "stepspace": 2500, "maxvel": 62.5, "maxaccel": 375.0}, (0.0, 0.3)),
        ({"steplen": 2500, "stepspace": 2500, "maxaccel": 0.0}, (0.0, 0.2)),
        ({"steplen": 2500, "stepspace": 2500}, (10.0, 100.0)),
        ({"maxaccel": 375.0}, (10.0, 100.0)),
    ],
    ids=["configured", "unlimited acceleration", "maxaccel forgotten", "pulse times forgotten"],
)
def test_axis_keeps_up_only_with_complete_settings(
    settings: dict[str, float], largest_error_mm: tuple[float, float]
) -> None:
    """Eine Fahrt von 100 mm mit 50 mm/s und 300 mm/s², auch bei ungleichmäßigem Takt."""
    generator = StepGenerator()
    pins = {**DRIVER_DEFAULTS, "position-scale": 800.0, "enable": 1.0, "control-type": 0.0}
    pins |= {"velocity-cmd": 0.0, "position-cmd": 0.0, "position-fb": 0.0, **settings}
    jitter = Random(1)
    now, error = 0.0, 0.0
    while now < 3.0:
        elapsed = jitter.uniform(0.001, 0.003)
        now += elapsed
        pins["position-cmd"] = _trapezoid(now, distance=100.0, velocity=50.0, acceleration=300.0)
        pins["position-fb"] += generator.advance(pins, elapsed)
        error = max(error, abs(pins["position-cmd"] - pins["position-fb"]))

    smallest, largest = largest_error_mm
    assert smallest <= error <= largest
    if largest < 1.0:
        assert pins["position-fb"] == pytest.approx(100.0, abs=0.001)


@pytest.mark.linuxcnc
@needs_linuxcnc
def test_linuxcnc_itself_moves_an_axis_here(tmp_path: Path) -> None:
    """Kontrollversuch ohne den Service: einschalten, referenzieren, fahren."""
    result = run_linuxcnc(
        tmp_path,
        """
        mdi("G21 G90")
        mdi("G1 X5 F1000")
        result["x"] = stat.actual_position[0]
        """,
    )

    assert result["x"] == pytest.approx(5.0, abs=0.001)


@pytest.mark.linuxcnc
@needs_linuxcnc
def test_linuxcnc_stops_a_search_at_the_modelled_surfaces(tmp_path: Path) -> None:
    """Der nachgebildete Taster beendet echte Suchfahrten an der richtigen Stelle."""
    result = run_linuxcnc(
        tmp_path,
        """
        mdi("G21 G90 G94")
        mdi("G53 G0 X96 Y100")
        mdi("G53 G0 Z-65")
        mdi("G38.3 X130 F60")
        result["edge"] = [stat.probe_tripped, stat.probed_position[0]]
        mdi("G53 G0 X96")
        mdi("G53 G0 Z0")
        mdi("G53 G0 X350 Y250")
        mdi("G53 G0 Z-68")
        mdi("G38.3 Z-80 F60")
        result["toolsetter"] = [stat.probe_tripped, stat.probed_position[2]]
        """,
        hal=f"""
        loadusr -Wn probe-model python3 {probe_model.__file__}
        setp probe-model.tool-length 40
        setp probe-model.tip-radius 2
        net J0:pos-fb => probe-model.x
        net J1:pos-fb => probe-model.y
        net J2:pos-fb => probe-model.z
        net probe-contact probe-model.contact => motion.probe-input
        """,
    )

    # Kugelmitte 2 mm vor der Kante bei X 100; Kugelunterseite auf dem Messtaster bei Z -110.
    assert result["edge"] == [True, pytest.approx(98.0, abs=0.01)]
    assert result["toolsetter"] == [True, pytest.approx(-70.0, abs=0.01)]


@pytest.mark.linuxcnc
@needs_linuxcnc
@pytest.mark.parametrize("board", sorted(CARDS))
def test_card_model_moves_switches_and_fails_like_the_card(tmp_path: Path, board: str) -> None:
    """Fahrt, Endschalter, Drahtbruch und Watchdog sind über echte HAL-Pins sichtbar."""
    card = CARDS[board]
    wiring = tmp_path / "wiring.json"
    limit = {"axis": 0, "position": 60.0, "direction": 1, "normally_closed": True}
    wiring.write_text(
        json.dumps({"start_mm": [50.0, 0.0, 0.0], "switches": {"2": limit}}), encoding="utf-8"
    )
    board_name, limit_pin = card.component, card.input_pin.format(2)
    estop_pin = card.input_pin.format(0)

    values = run_hal(
        tmp_path,
        f"""
        loadusr -Wn {board_name} python3 {card_model.__file__} {board} {wiring}
        setp {board_name}.stepgen.00.position-scale 800
        setp {board_name}.stepgen.00.steplen 2500
        setp {board_name}.stepgen.00.stepspace 2500
        setp {board_name}.stepgen.00.maxaccel 0
        setp {board_name}.stepgen.00.enable 1
        setp card-model.input-00 1
        setp {board_name}.stepgen.00.position-cmd 9
        loadusr -w sleep 0.3
        getp card-model.axis-0
        getp {board_name}.{limit_pin}-not
        getp {board_name}.{estop_pin}
        setp {board_name}.stepgen.00.position-cmd 11
        setp card-model.broken-00 1
        loadusr -w sleep 0.3
        getp card-model.axis-0
        getp {board_name}.{limit_pin}-not
        getp {board_name}.{estop_pin}
        setp card-model.broken-00 0
        loadusr -w sleep 0.1
        setp card-model.bite-watchdog 1
        loadusr -w sleep 0.1
        setp {board_name}.stepgen.00.position-cmd 0
        setp card-model.broken-00 1
        loadusr -w sleep 0.3
        getp card-model.axis-0
        getp {board_name}.{estop_pin}
        getp {board_name}.watchdog.has_bit
        """,
    )

    before_limit, beyond_limit = values[:3], values[3:6]
    assert before_limit == ["59", "FALSE", "TRUE"]
    assert beyond_limit == ["61", "TRUE", "FALSE"]
    # Nach dem Watchdog steht die Achse, und die Eingänge melden nichts Neues mehr.
    assert values[6:] == ["61", "TRUE", "TRUE"]


@pytest.mark.linuxcnc
@needs_linuxcnc
@pytest.mark.parametrize("configured", [True, False], ids=["configured", "driver defaults"])
def test_linuxcnc_drives_the_card_only_with_configured_pulse_times(
    tmp_path: Path, configured: bool
) -> None:
    """Vergessene Antriebszeiten brechen schon die erste Fahrt ab (B-21)."""
    wiring = tmp_path / "wiring.json"
    wiring.write_text(json.dumps({"start_mm": [0.0, 0.0, 0.0], "switches": {}}), encoding="utf-8")
    channel = "hm2_7i95.0.stepgen.00"
    drive = f"""
        setp {channel}.steplen 2500
        setp {channel}.stepspace 2500
        setp {channel}.maxvel 125
        setp {channel}.maxaccel 1250
        """

    result = run_linuxcnc(
        tmp_path,
        """
        mdi("G21 G90")
        mdi("G1 X20 F1000")
        result["on"] = stat.task_state == linuxcnc.STATE_ON
        result["x"] = stat.actual_position[0]
        """,
        hal=f"""
        loadusr -Wn hm2_7i95.0 python3 {card_model.__file__} 7i95 {wiring}
        setp {channel}.position-scale 800
        {drive if configured else ""}
        unlinkp joint.0.motor-pos-fb
        net J0:pos-cmd => {channel}.position-cmd
        net sample:enable => {channel}.enable
        net card-position {channel}.position-fb => joint.0.motor-pos-fb
        """,
    )

    if configured:
        assert result == {"on": True, "x": pytest.approx(20.0, abs=0.01)}
    else:
        assert result["on"] is False
        assert result["x"] < 10.0  # type: ignore[operator]


@pytest.mark.linuxcnc
@needs_linuxcnc
def test_bench_leaves_no_process_behind_after_a_timeout(tmp_path: Path) -> None:
    """Ein hängender Lauf darf die folgenden Tests nicht mitreißen."""
    with pytest.raises(TimeoutError, match="hing länger als 5 s"):
        run_linuxcnc(tmp_path, "time.sleep(60)", timeout_seconds=5.0)

    assert _running_linuxcnc_processes() == set()


def _running_linuxcnc_processes() -> set[str]:
    """Nenne laufende Teile von LinuxCNC; beendete, nur noch nicht abgeholte zählen nicht."""
    running = set()
    for path in Path("/proc").glob("[0-9]*/stat"):
        with suppress(OSError):  # Der Prozess kann beim Lesen schon beendet sein.
            name, _, fields = path.read_text(encoding="utf-8").partition("(")[2].rpartition(") ")
            if not fields.startswith("Z"):
                running.add(name)
    return running & {"linuxcncsvr", "milltask", "rtapi_app"}


def _trapezoid(now: float, *, distance: float, velocity: float, acceleration: float) -> float:
    """Liefere den Sollweg einer Fahrt mit Anfahren, gleichmäßiger Fahrt und Bremsen."""
    ramp = velocity / acceleration
    end = distance / velocity + ramp
    if now >= end:
        return distance
    if now > end - ramp:
        return distance - acceleration * (end - now) ** 2 / 2.0
    if now > ramp:
        return velocity * (now - ramp / 2.0)
    return acceleration * now**2 / 2.0
