"""Prüfstand und HAL-Modelle: Kontrollversuche für alle Integrationstests.

Sind die Tests mit LinuxCNC hier rot, liegt es an der Umgebung, nicht am Service.
In einem Container fehlt dann meist das Recht ``IPC_OWNER``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.simulator import linuxcnc_available
from tests.hal import card_model, probe_model
from tests.hal.bench import run_hal, run_linuxcnc
from tests.hal.card_model import CARDS, Switch, fastest_travel_mm_s, pin_table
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
    terminals = {name: (card.inputs, card.outputs) for name, card in CARDS.items()}

    assert terminals == {"7i95": (24, 6), "7i76e": (32, 16)}
    assert "7i76.0.0.spinout" in pin_table(CARDS["7i76e"])
    assert not any("spin" in name for name in pin_table(CARDS["7i95"]))


def test_normally_closed_switch_reports_a_broken_wire_like_an_actuation() -> None:
    """# SAFETY: Nur ein Öffner macht den Drahtbruch sichtbar."""
    normally_closed = Switch(axis=0, position=400.0, direction=1, normally_closed=True)
    normally_open = Switch(axis=0, position=400.0, direction=1, normally_closed=False)

    assert normally_closed.conducts(399.0) is True
    assert normally_closed.conducts(400.0) is False
    assert normally_open.conducts(399.0) is False
    assert normally_open.conducts(400.0) is True


def test_pulse_timing_limits_the_axis_speed() -> None:
    """Mit den Vorgabewerten des Treibers schafft eine Achse nur 229 mm/min."""
    assert fastest_travel_mm_s(2500, 2500, 800.0) == pytest.approx(250.0)
    assert fastest_travel_mm_s(163800, 163800, 800.0) * 60.0 == pytest.approx(229.0, abs=0.1)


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
        setp card-model.bite-watchdog 1
        loadusr -w sleep 0.1
        setp {board_name}.stepgen.00.position-cmd 0
        loadusr -w sleep 0.3
        getp card-model.axis-0
        getp {board_name}.watchdog.has_bit
        """,
    )

    assert values == ["59", "FALSE", "TRUE", "61", "TRUE", "FALSE", "61", "TRUE"]
