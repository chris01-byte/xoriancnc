"""P07: Antasten und Werkzeuglänge am echten LinuxCNC, gegen das gedachte Teil (ADR-0031).

Wo dieses Teil wirklich liegt, steht in ``core/simulated_part.py``. An einem echten Taster lief
nichts davon.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

import pytest

from core.simulated_part import (
    BORE_DIAMETER_MM,
    BORE_X_MM,
    BORE_Y_MM,
    PLATE,
    POCKET,
    TIP_DIAMETER_MM,
    TOP_MM,
    tool_length_mm,
)
from core.simulator import linuxcnc_available
from tests.fakes import validate_snapshot
from tests.hal.rig import Rig, halcmd
from tests.hal.workplace import Workplace, codes

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

PROBE, MILL, OTHER, WIDE, LONG = 99, 1, 2, 3, 150
DEEP = TOP_MM + tool_length_mm(PROBE) - 5.0
"""So tief steht die Spindel, wenn die Kugel 5 mm unter der Oberkante ist."""
ACCURATE_MM = 0.01
"""So genau muss jeder Ablauf messen, sagt das Lösungskonzept (P07)."""


def _tool(number: int, length_mm: float, diameter_mm: float = 6.0) -> dict[str, object]:
    return {
        "tool": number,
        "pocket": number,
        "type": "probe" if number == PROBE else "end_mill",
        "length_mm": length_mm,
        "diameter_mm": diameter_mm,
        "comment": "",
    }


TOOLS = [
    _tool(MILL, tool_length_mm(MILL)),
    _tool(OTHER, 35.0),  # Wirklich ist es 41 mm lang.
    _tool(WIDE, 35.0, 50.0),
    _tool(PROBE, tool_length_mm(PROBE), TIP_DIAMETER_MM),  # Schon kalibriert.
    _tool(LONG, 60.0),  # Wirklich ist es 115 mm lang und hängt auch ganz oben noch zu tief.
]
_COUNTS_THE_SPINDLE = (
    "loadrt updown names=turns",
    "addf turns servo-thread",
    "net xorian-spindle-enable => turns.countup",
)
"""So oft bekam die Spindel ihre Freigabe, und sei es für eine Tausendstelsekunde."""


class Mill(Workplace):
    """Ein Bedienplatz, an dem jemand antastet und misst."""

    def __init__(self, rig: Rig) -> None:
        super().__init__(rig)
        self.heard: list[str] = []
        """Alle Meldungen, die die Oberfläche dabei bekam."""

    def stand_at(self, x: float, y: float, z: float) -> None:
        """Fahr oben hinüber und dann hinunter, wie jemand, der von Hand joggt."""
        for line in ("G53 G0 Z-5", f"G53 G0 X{x} Y{y}", f"G53 G0 Z{z}"):
            self.rig.move(line)

    def begin(self, action: str, **params: object) -> None:
        """Beginne einen Ablauf. Danach fährt er."""
        self.accept(f"probe.{action}", **params)
        assert self.rig.activity == "probing"

    def probe(self, action: str, **params: object) -> dict[str, Any]:
        """Führe einen Ablauf bis zum Ende aus und liefere sein Ergebnis."""
        self.begin(action, **params)
        self.rig.until("idle", 60.0)
        result = self.result
        assert result is not None and result["failure"] is None, result
        return result

    @property
    def status(self) -> dict[str, Any]:
        """Der Status, so wie ihn die Oberfläche bekommt."""
        self.heard += [str(event["message"]) for event in self.service.drain_events()]
        snapshot = self.service.snapshot()
        validate_snapshot(snapshot)
        return cast(dict[str, Any], snapshot)

    @property
    def result(self) -> dict[str, Any] | None:
        """Das letzte Ergebnis, solange es gilt."""
        return cast("dict[str, Any] | None", self.status["probing"]["result"])

    @property
    def here(self) -> dict[str, float]:
        """Wo die Spindel steht, in Maschinenkoordinaten."""
        return cast(dict[str, float], self.status["position"]["machine"])


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Mill]:
    with (
        Rig(
            repository_root, tmp_path_factory.mktemp("rig"), _COUNTS_THE_SPINDLE, tools=TOOLS
        ) as rig,
        Mill(rig) as workplace,
    ):
        yield workplace


@pytest.fixture
def mill(shared: Mill) -> Mill:
    shared.tidy_up()
    shared.accept("tool.table.update", tools=TOOLS)
    shared.accept("tool.set_in_spindle", tool=PROBE)
    return shared


# ---- Jeder Ablauf findet das Teil ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("action", "params", "start", "spot"),
    [
        ("edge", {"axis": "x", "direction": "plus"}, (90, 130, DEEP), {"x": PLATE.left}),
        ("edge", {"axis": "x", "direction": "minus"}, (230, 130, DEEP), {"x": PLATE.right}),
        ("edge", {"axis": "y", "direction": "plus"}, (130, 70, DEEP), {"y": PLATE.front}),
        ("edge", {"axis": "y", "direction": "minus"}, (130, 190, DEEP), {"y": PLATE.back}),
        ("surface", {}, (108, 90, TOP_MM + tool_length_mm(PROBE) + 9), {"z": TOP_MM}),
        (
            "corner_outside",
            {"x_direction": "plus", "y_direction": "plus", "distance_mm": 12},
            (92, 88, DEEP),
            {"x": PLATE.left, "y": PLATE.front},
        ),
        (
            "corner_outside",
            {"x_direction": "minus", "y_direction": "minus", "distance_mm": 12},
            (228, 172, DEEP),
            {"x": PLATE.right, "y": PLATE.back},
        ),
        (
            "corner_inside",
            {"x_direction": "minus", "y_direction": "plus"},
            (122, 152, DEEP),
            {"x": POCKET.left, "y": POCKET.back},
        ),
        ("bore", {}, (187, 134, DEEP), {"x": BORE_X_MM, "y": BORE_Y_MM}),
        (
            "bore",
            {},
            (131, 124, DEEP),
            {
                "x": (POCKET.left + POCKET.right) / 2,
                "y": (POCKET.front + POCKET.back) / 2,
            },
        ),
    ],
)
def test_every_cycle_finds_the_part_where_it_is(
    mill: Mill,
    action: str,
    params: dict[str, object],
    start: tuple[float, float, float],
    spot: dict[str, float],
) -> None:
    """# SAFETY: Auf ein Hundertstel genau, in jeder Richtung, und danach steht alles frei."""
    mill.stand_at(*start)

    result = mill.probe(action, **params)

    assert result["spot"] == {axis: pytest.approx(at, abs=ACCURATE_MM) for axis, at in spot.items()}
    if action == "bore":
        wide = BORE_DIAMETER_MM if start[0] > 160 else POCKET.back - POCKET.front
        assert result["diameter_mm"] == pytest.approx(wide, abs=ACCURATE_MM)
        assert mill.here["x"] == pytest.approx(spot["x"], abs=ACCURATE_MM), "Er endet in der Mitte."
    assert mill.status["probing"]["probe"]["tripped"] is False


def test_the_ball_is_measured_in_a_ring(mill: Mill) -> None:
    """Auf dem Papier hat sie 4 mm. Damit läge jede Kante um 0,015 mm daneben."""
    mill.accept("tool.table.update", tools=[*TOOLS[:3], _tool(PROBE, 89.5, 4.0), TOOLS[4]])
    mill.stand_at(BORE_X_MM + 3, BORE_Y_MM - 2, DEEP)
    result = mill.probe("calibrate_tip", diameter_mm=BORE_DIAMETER_MM)
    assert result["diameter_mm"] == pytest.approx(TIP_DIAMETER_MM, abs=ACCURATE_MM)


# ---- Übernehmen ----------------------------------------------------------------------------------


def test_a_probed_corner_becomes_the_zero_point(mill: Mill) -> None:
    """# SAFETY: Dort liegt er, wo gemessen ist, nicht wo die Achsen inzwischen stehen (B-06). Eine
    Verschiebung von vorher verschwindet dabei."""
    mill.type("G52 X7 Y-4")
    before = mill.rig.runtime.basis().zero
    mill.stand_at(92, 88, DEEP)
    corner = {"x_direction": "plus", "y_direction": "plus", "distance_mm": 12}
    result = mill.probe("corner_outside", **corner)
    mill.stand_at(300, 200, -5)

    mill.accept(
        "probe.apply",
        result_id=result["result_id"],
        wcs="g55",
        position_mm={"x": 0, "y": -10},
    )

    assert mill.status["active_wcs"] == "g55" and mill.result is None
    mill.type("G0 X20 Y5")
    assert mill.here["x"] == pytest.approx(PLATE.left + 20, abs=ACCURATE_MM)
    assert mill.here["y"] == pytest.approx(PLATE.front + 15, abs=ACCURATE_MM)
    changes = mill.accept("wcs.history.get")["data"]["changes"]
    assert (changes[0]["cause"]["kind"], changes[0]["place"]) == ("probe", "g55")
    mill.accept("wcs.take_back", change=changes[0]["id"])
    assert mill.rig.runtime.basis().zero.offsets(2).origin == before.offsets(2).origin


def test_a_probed_surface_carries_a_program(mill: Mill) -> None:
    """# SAFETY: Mit Länge und ohne Radius: „Z 0“ im Programm ist danach genau die Oberfläche. Den
    Fräser misst der Messtaster gegen dieselbe Höhe."""
    mill.stand_at(108, 90, TOP_MM + tool_length_mm(PROBE) + 9)
    result = mill.probe("surface")
    mill.accept("probe.apply", result_id=result["result_id"], wcs="g54")
    mill.accept("tool.set_in_spindle", tool=MILL)
    mill.rig.move("G53 G0 X20 Y20 Z-5")

    text = "G21 G90\nG0 X30 Y30\nG43 H1\nG0 Z20\nG1 Z0 F3000\nG0 Z20\nM2\n"
    mill.load(text)
    check = mill.check()
    low = check["axes"]["z"]["min_mm"]
    assert low == pytest.approx(TOP_MM + tool_length_mm(MILL), abs=ACCURATE_MM)


# ---- Gedreht, verschoben, mit Länge --------------------------------------------------------------


def test_with_a_turned_and_shifted_zero_point_it_still_searches_straight(mill: Mill) -> None:
    """# SAFETY: ``G38.3`` rechnet im geltenden System. Gesucht wird aber entlang der Maschine."""
    for line in ("G10 L2 P2 X33 Y-12 Z-7 R30", "G55", "G52 X3 Y4 Z-2", "G43"):
        mill.type(line)
    mill.stand_at(90, 130, DEEP)
    for line in ("G64 P0.01 Q0.02", "G7 G91 G20"):
        mill.type(line)
    offsets = mill.rig.runtime.basis().start.offsets

    result = mill.probe("edge", axis="x", direction="plus")

    assert result["spot"]["x"] == pytest.approx(PLATE.left, abs=ACCURATE_MM)
    assert mill.here["y"] == pytest.approx(130, abs=0.002)
    assert mill.here["z"] == pytest.approx(DEEP, abs=0.002)
    # Danach gilt wieder, was der Bediener eingestellt hat.
    assert mill.rig.runtime.basis().start.offsets == offsets
    assert {"G7", "G20", "G91", "G43", "G55"} <= set(mill.status["active_gcodes"])
    # SAFETY: Ohne die Bahntoleranz rundet LinuxCNC Ecken, so weit es will.
    assert _stat().settings[3:5] == pytest.approx((0.01 / 25.4, 0.02 / 25.4), rel=1e-3)
    refused = mill.request("probe.apply", result_id=result["result_id"], wcs="g55")
    assert refused["reason"] == "not_available" and "gedreht" in refused["message"]
    # SAFETY: Mit G7 halbiert LinuxCNC jedes X, das jemand eingibt.
    mill.accept("probe.apply", result_id=result["result_id"], wcs="g54")
    zero = mill.rig.runtime.basis().start.offsets
    assert (zero.wcs, zero.origin[0]) == ("g54", pytest.approx(PLATE.left, abs=ACCURATE_MM))
    assert {"G7", "G20", "G91"} <= set(mill.status["active_gcodes"])


# ---- Werkzeuglänge -------------------------------------------------------------------------------


def _stat() -> Any:
    """Der Status, wie LinuxCNC selbst ihn nennt."""
    import linuxcnc

    stat = linuxcnc.stat()
    stat.poll()
    return stat


def test_the_tool_setter_measures_every_other_tool(mill: Mill) -> None:
    """# SAFETY: Mit dem richtigen Vorzeichen und am richtigen Ort (B-04, B-05). Ein Planfräser
    steht dabei neben ihm, denn in der Mitte ist er hohl."""
    mill.accept("tool.set_in_spindle", tool=MILL)
    mill.stand_at(50, 60, -30)
    first = mill.probe("calibrate_toolsetter", tool=MILL)
    assert first["shift_mm"] is None
    reference = mill.status["probing"]["toolsetter"]["reference"]
    assert reference["tool"] == MILL
    for number, measured in ((OTHER, {}), (WIDE, {"lowest_point": "edge"})):
        mill.accept("tool.set_in_spindle", tool=number)
        result = mill.probe("tool_length", tool=number, **measured)
        assert result["length_mm"] == pytest.approx(tool_length_mm(number), abs=ACCURATE_MM)
        assert mill.here["z"] == pytest.approx(0, abs=0.001), "Er endet ganz oben."
    beside = mill.here["x"]
    assert beside == pytest.approx(mill.rig.profile.toolsetter.x_mm - 25.0, abs=0.01)  # type: ignore[union-attr]
    # Dieselbe Länge kommt heraus, wenn sie schon in der Tabelle steht.
    entry = _tool(WIDE, result["length_mm"], 50.0)
    mill.accept("tool.table.update", tools=[*TOOLS[:2], entry, *TOOLS[3:]])
    assert mill.result is None, "Mit anderen Maßen gilt das Ergebnis nicht mehr."
    refused = mill.request("probe.tool_length", tool=WIDE)
    assert refused["reason"] == "not_available" and "tiefste Stelle" in refused["message"]
    again = mill.probe("tool_length", tool=WIDE, lowest_point="center")
    assert mill.here["x"] == pytest.approx(mill.rig.profile.toolsetter.x_mm, abs=0.01)  # type: ignore[union-attr]
    assert again["length_mm"] == pytest.approx(result["length_mm"], abs=ACCURATE_MM)


def _save(mill: Mill, number: int, length_mm: float) -> None:
    """Übernimm die Länge in die Tabelle, wie der Knopf im Dialog."""
    tools = [_tool(number, length_mm) if tool["tool"] == number else tool for tool in TOOLS]
    mill.accept("tool.table.update", tools=tools)
    mill.rig.until("idle")


def test_a_measured_length_counts_at_once(mill: Mill) -> None:
    """# SAFETY: T2 steht mit 35 mm in der Tabelle, wirklich ist es 41 mm lang. Nach dem Speichern
    rechnete LinuxCNC weiter mit 35, und nach „G0 Z10“ stand die Spitze bei 4 (B-360)."""
    mill.type("G10 L2 P1 Z-130")
    mill.accept("tool.set_in_spindle", tool=MILL)
    mill.probe("calibrate_toolsetter", tool=MILL)
    mill.accept("tool.set_in_spindle", tool=OTHER)
    result = mill.probe("tool_length", tool=OTHER)
    mill.heard.clear()

    _save(mill, OTHER, result["length_mm"])

    real = tool_length_mm(OTHER)
    assert mill.status["tool"]["length_offset_mm"] == pytest.approx(real, abs=ACCURATE_MM)
    assert any("so rechnet die Steuerung ab sofort" in text for text in mill.heard), mill.heard
    mill.stand_at(300, 200, -5)
    mill.type("G0 Z10")
    tip = mill.here["z"] - real + 130.0
    assert tip == pytest.approx(10.0, abs=ACCURATE_MM)

    # Mit genau dieser Länge genullt, bleibt sie, bis jemand es anders will.
    mill.accept("wcs.zero_axis", axis="z", wcs="g54", position_mm=0)
    mill.heard.clear()
    _save(mill, OTHER, 35.0)
    assert mill.status["tool"]["length_offset_mm"] == pytest.approx(real, abs=ACCURATE_MM)
    assert any("Z ist aber in G54 mit" in text for text in mill.heard), mill.heard


@pytest.mark.parametrize("how", ["in two steps", "in another system", "typed"])
def test_the_tip_never_stands_deeper_than_the_screen_says(mill: Mill, how: str) -> None:
    """# SAFETY: T2 steht mit 50 mm in der Tabelle, wirklich sind es 41, und Z ist damit genullt.
    Auf jedem dieser Wege galt danach sofort die kürzere Länge: Der Bildschirm zeigte Z 5, und die
    Spitze stand 4 mm im Teil (B-377)."""
    real, wcs = tool_length_mm(OTHER), "g55" if how == "in another system" else "g54"
    mill.accept("tool.set_in_spindle", tool=OTHER)
    _save(mill, OTHER, 50.0)
    mill.stand_at(300, 200, TOP_MM + real)
    if how == "typed":
        mill.type("G10 L20 P1 Z0")
    else:
        mill.accept("wcs.zero_axis", axis="z", wcs=wcs, position_mm=0)
        mill.rig.until("idle")
    mill.type("G54")
    mill.heard.clear()

    for length_mm in (49.7, 41.0) if how == "in two steps" else (41.0,):
        _save(mill, OTHER, length_mm)

    mill.type(f"{wcs.upper()} G0 Z5")
    status = mill.status
    assert status["position"]["work"]["z"] == pytest.approx(5.0, abs=0.001)
    assert mill.here["z"] - real - TOP_MM > 4.6
    assert status["position"]["z_doubt"] is None
    assert any("vorerst mit" in text for text in mill.heard), mill.heard
    if how == "typed":
        return  # Womit da genullt ist, weiß niemand.

    # Jetzt sagt jemand, dass T2 steckt. Damit gilt die neue, und der Bildschirm warnt.
    mill.heard.clear()
    mill.accept("tool.set_in_spindle", tool=OTHER)
    mill.rig.until("idle")
    doubt = {"tool": OTHER, "zeroed_length_mm": 50.0, "length_mm": 41.0}
    assert mill.status["position"]["z_doubt"] == doubt
    assert any("9 mm tiefer, als Z anzeigt" in text for text in mill.heard), mill.heard
    mill.accept("wcs.zero_axis", axis="z", wcs=wcs, position_mm=5)
    mill.rig.until("idle")
    assert mill.status["position"]["z_doubt"] is None


def test_a_new_length_waits_for_the_reference(mill: Mill) -> None:
    """Ausgeschaltet nimmt LinuxCNC keine Zeile an. Nach der Referenzfahrt gilt sie von selbst."""
    mill.accept("tool.set_in_spindle", tool=OTHER)
    mill.accept("machine.disable")
    mill.rig.until("off")
    tools = [_tool(OTHER, 47.0) if tool["tool"] == OTHER else tool for tool in TOOLS]
    mill.accept("tool.table.update", tools=tools)
    assert mill.status["tool"]["length_offset_mm"] == 47.0
    assert _stat().tool_offset[2] == 35.0
    mill.rig.make_ready()
    mill.rig.wait(lambda: _stat().tool_offset[2] == 47.0, "abgeglichen")
    assert mill.status["tool"]["length_offset_mm"] == 47.0


def test_a_tool_that_hangs_too_low_only_nudges_the_toolsetter(mill: Mill) -> None:
    """# SAFETY: Es ist länger, als in der Tabelle steht. Im Eilgang fuhr es 8 mm hinter die erste
    Berührung, und zur Seite gibt ein Messtaster nicht nach (B-365)."""
    mill.accept("tool.set_in_spindle", tool=MILL)
    mill.probe("calibrate_toolsetter", tool=MILL)
    mill.stand_at(390, 200, 0)
    mill.accept("tool.set_in_spindle", tool=LONG)
    mill.begin("tool_length", tool=LONG)
    mill.rig.until("idle", 20.0)
    result = mill.result
    assert result is not None and "zu lang" in result["failure"], result
    setter = mill.rig.profile.toolsetter
    assert setter is not None
    into = mill.here["y"] - (setter.y_mm - setter.plate_diameter_mm / 2.0)
    assert 0.0 < into < 1.0, "So weit bremst Y aus 600 mm/min."
    # Höher kommt es nicht, also zurück, woher es kam.
    assert mill.status["probing"]["touching"] == "toolsetter"
    assert _step(mill, "y", "plus") == "not_available"
    assert _step(mill, "y", "minus") is None
    mill.rig.wait(lambda: mill.status["probing"]["touching"] is None, "wieder frei")
    # Laut Tabelle zu lang: Dann fährt es gar nicht erst los.
    _save(mill, LONG, 115.0)
    refused = mill.request("probe.tool_length", tool=LONG)
    assert refused["reason"] == "not_available" and "115 mm lang" in refused["message"]


def test_the_probe_measures_its_own_length_at_the_fixed_point(mill: Mill) -> None:
    """# SAFETY: Gegen dieselbe Höhe wie alle anderen Werkzeuge, sonst läge jede Z-Null daneben."""
    unmeasured = _tool(PROBE, 0.0, TIP_DIAMETER_MM)
    mill.accept("tool.table.update", tools=[*TOOLS[:3], unmeasured, TOOLS[4]])
    mill.accept("tool.set_in_spindle", tool=MILL)
    # Von Hand: T1 berührt die Platte, Nummer 1 gibt aber kein Signal.
    mill.stand_at(108, 90, TOP_MM + tool_length_mm(MILL))
    mill.accept("tool.length_reference.set", tool=MILL)
    mill.stand_at(108, 90, -5)
    mill.accept("tool.set_in_spindle", tool=PROBE)
    mill.stand_at(108, 90, TOP_MM + tool_length_mm(PROBE) + 9)
    assert mill.request("probe.surface")["reason"] == "not_available", "Ohne Länge keine Höhe."
    result = mill.probe("calibrate_length")
    assert result["length_mm"] == pytest.approx(tool_length_mm(PROBE), abs=ACCURATE_MM)


# ---- Anhalten ------------------------------------------------------------------------------------


def _seconds_until_x_stands(mill: Mill, action: str) -> float:
    """Schicke ein Kommando ab und miss an LinuxCNC selbst, wie lange X danach noch fährt."""
    import linuxcnc

    stat = linuxcnc.stat()
    begin = moved = time.monotonic()
    answer = mill.rig.runtime.request(action, {})
    place = None
    while (now := time.monotonic()) < begin + 0.6:
        stat.poll()
        if stat.actual_position[0] != place:
            place, moved = stat.actual_position[0], now
        time.sleep(0.002)
    assert answer.result(5.0).reason is None
    return moved - begin


def test_stop_ends_a_search_at_once(mill: Mill) -> None:
    """# SAFETY: Früher wirkte während der ganzen Suche kein Stopp der Software (B-03). Danach fährt
    nichts von selbst, und die nächste Suche geht wieder."""
    mill.stand_at(60, 130, DEEP)
    mill.begin("edge", axis="x", direction="plus")
    mill.rig.wait(lambda: mill.here["x"] > 66, "Achse fährt")
    took = _seconds_until_x_stands(mill, "program.stop")

    assert took < 0.2
    assert mill.here["x"] < 75
    mill.rig.until("idle", 2.0)
    result = mill.result
    assert result is not None and result["spot"] is None
    assert "angehalten" in result["failure"]
    found = mill.probe("edge", axis="x", direction="plus")
    assert found["spot"]["x"] == pytest.approx(PLATE.left, abs=ACCURATE_MM)


def test_without_a_part_it_says_so_and_stays(mill: Mill) -> None:
    mill.stand_at(20, 20, -5)
    mill.begin("edge", axis="x", direction="plus")
    mill.rig.until("idle", 20.0)
    result = mill.result
    assert result is not None
    assert result["failure"] == "Der Taster hat auf 50 mm nichts berührt."
    assert mill.here["x"] == pytest.approx(70, abs=0.01)


def test_a_machine_that_switches_itself_off_ends_it(mill: Mill) -> None:
    """# SAFETY: Auch in der Suche. Ohne Referenz gilt danach kein Ergebnis mehr."""
    mill.stand_at(60, 130, DEEP)
    mill.begin("edge", axis="x", direction="plus")
    mill.rig.wait(lambda: mill.here["x"] > 62, "Achse fährt")
    mill.rig.trip_the_chain()
    assert mill.here["x"] < 80
    assert mill.result is None and mill.status["probing"]["running"] is None


# ---- Der Taster in der Spindel -------------------------------------------------------------------


def _jog(mill: Mill, direction: str, velocity_mm_min: float, seconds: float) -> None:
    """Halte die Taste so lange, wie die Oberfläche es täte."""
    mill.rig.start_jog("x", direction, velocity_mm_min)
    end = time.monotonic() + seconds
    while time.monotonic() < end and mill.rig.activity == "jogging":
        time.sleep(0.1)
        mill.rig.request("jog.renew", owner="test", axis="x")
    mill.rig.request("jog.stop", axis="x")
    mill.rig.until("idle", 3.0)


def test_a_jog_into_the_part_ends_softly(mill: Mill) -> None:
    """# SAFETY: LinuxCNC hielte die Achse ohne Rampe an, und ein Schrittmotor verlöre Schritte
    (B-359). So bremst sie, und zwar innerhalb dessen, was ein Taster nachgibt."""
    limit = mill.status["probing"]["jog_limit_mm_min"]
    assert limit == 1867
    mill.stand_at(80, 130, DEEP)
    mill.heard.clear()

    _jog(mill, "plus", 6000.0, 3.0)

    deep = mill.here["x"] - (PLATE.left - TIP_DIAMETER_MM / 2)
    speed = limit / 60.0
    assert speed**2 / (2 * 300.0) * 0.8 < deep < mill.rig.profile.probe.overtravel_mm  # type: ignore[union-attr]
    state = mill.status["probing"]
    assert state["probe"]["tripped"] is True
    assert state["jog_limit_mm_min"] == 120
    assert len(mill.heard) == 1 and "Taster" in mill.heard[0], mill.heard
    assert mill.request("probe.surface")["reason"] == "not_available"
    # SAFETY: Nicht noch weiter hinein, auch nicht in kleinen Schritten (B-364).
    step = {"axis": "x", "distance_mm": 1.0, "velocity_mm_min": 600.0}
    refused = mill.request("jog.increment", direction="plus", **step)
    assert refused["reason"] == "not_available" and "zurück" in refused["message"]
    # Zurück geht es, nur langsam.
    begin, place = time.monotonic(), mill.here["x"]
    _jog(mill, "minus", 6000.0, 1.5)
    way = place - mill.here["x"]
    assert 1.0 < way < 2.5 * (time.monotonic() - begin)
    mill.rig.wait(lambda: not mill.status["probing"]["probe"]["tripped"], "wieder frei")
    time.sleep(0.1)
    mill.accept("jog.increment", direction="plus", **{**step, "distance_mm": 0.05})
    mill.rig.until("idle")


def _step(mill: Mill, axis: str, direction: str) -> object:
    """Jogge einen Schritt von 1 mm. Zurück kommt, warum es nicht ging."""
    step = {"axis": axis, "direction": direction, "distance_mm": 1.0, "velocity_mm_min": 600.0}
    answer = mill.request("jog.increment", **step)
    mill.rig.until("idle", 20.0)
    return answer.get("reason")


def test_after_a_typed_line_into_the_part_nothing_goes_further(mill: Mill) -> None:
    """# SAFETY: Zwölf Schritte danach gingen 12 mm in das Teil und noch eine Zeile 4,6 mm, beides
    ohne ein Wort (B-376)."""
    mill.stand_at(90, 130, DEEP)
    mill.rig.request("mdi.execute", line="G53 G1 X110 F600")
    mill.rig.until("idle", 10.0)
    place = mill.here["x"]
    assert 0.0 < place - (PLATE.left - TIP_DIAMETER_MM / 2) < 1.0
    assert mill.status["probing"]["touching"] == "probe"

    assert _step(mill, "x", "plus") == "not_available"
    refused = mill.request("mdi.execute", line="G53 G1 X115 F600")
    assert refused["reason"] == "not_available" and "ausgelöst" in refused["message"]
    assert mill.here["x"] == pytest.approx(place, abs=0.001)

    mill.type("G53 G0 Z0")
    mill.rig.wait(lambda: mill.status["probing"]["touching"] is None, "wieder frei")
    assert _step(mill, "x", "plus") is None


def test_homing_never_pushes_the_probe_along_the_part(mill: Mill) -> None:
    """# SAFETY: Aus und Ein, und der Taster steht tief neben dem Teil. LinuxCNC hält X an, wo die
    Berührung beginnt. Beim zweiten Versuch war sie schon da, und X fuhr 45 mm weiter (B-378)."""
    mill.stand_at(230, 130, DEEP)
    mill.accept("machine.disable")
    mill.rig.until("off")
    mill.accept("machine.enable")
    mill.rig.until("idle")
    mill.rig.request("axis.home", axis="x")
    mill.rig.until("idle", 20.0)
    contact = PLATE.right + TIP_DIAMETER_MM / 2
    place = _stat().joint_actual_position[0]
    assert 0.0 < contact - place < 1.0

    refused = mill.request("axis.home", axis="x")

    assert refused["reason"] == "confirmation_required" and "zuerst Z" in refused["message"]
    assert _stat().joint_actual_position[0] == place
    # Alle zusammen beginnen mit Z, und damit ist er frei.
    mill.rig.make_ready()
    assert mill.status["probing"]["touching"] is None


@contextmanager
def _a_broken_wire_at(name: str) -> Iterator[None]:
    """Ein Öffner meldet dann dauernd „ausgelöst“."""
    halcmd("unlinkp", f"xorian-sim-{name}.and")
    halcmd("sets", f"xorian-sim-{name}", "1")
    try:
        yield
    finally:
        halcmd("net", f"xorian-sim-{name}", f"xorian-sim-{name}.and")


@pytest.mark.parametrize(("name", "tool"), [("probe", PROBE), ("toolsetter", MILL)])
def test_a_wire_that_breaks_on_the_way_up_leaves_it_free(mill: Mill, name: str, tool: int) -> None:
    """# SAFETY: Gesperrt war „Z+“, und „Bitte zurück“ schickte den Bediener 21 mm hinunter, wo
    nichts mehr anhielt (B-376)."""
    mill.accept("tool.set_in_spindle", tool=tool)
    mill.stand_at(300, 200, -60)
    mill.rig.start_jog("z", "plus", 600.0)
    time.sleep(0.3)
    with _a_broken_wire_at(name):
        mill.rig.until("idle", 5.0)
        place = mill.here["z"]
        assert -60.0 < place < -50.0
        assert _step(mill, "z", "plus") is None
        assert mill.here["z"] == pytest.approx(place + 1.0, abs=0.01)


def test_a_broken_wire_at_the_toolsetter_takes_nothing_from_the_probe(mill: Mill) -> None:
    """# SAFETY: LinuxCNC hält nur an, wo eine Berührung beginnt. Beide führen zu demselben Pin, und
    solange der eine ausgelöst war, fuhr der andere 36 mm in das Teil (B-371)."""
    contact = PLATE.left - TIP_DIAMETER_MM / 2
    mill.stand_at(96.5, 130, DEEP)
    with _a_broken_wire_at("toolsetter"):
        mill.rig.wait(lambda: mill.status["probing"]["jog_limit_mm_min"] == 120, "langsam")
        _jog(mill, "plus", 6000.0, 3.0)
        assert 0.0 < mill.here["x"] - contact < 0.2
        # Schneller geht es so nicht: Erst muss jemand nach dem Messtaster sehen.
        mill.type("G53 G0 Z0")
        mill.rig.wait(lambda: mill.status["probing"]["touching"] == "toolsetter", "Taster frei")
        refused = mill.request("mdi.execute", line="G53 G0 X80")
        assert refused["reason"] == "not_available" and "Der Messtaster" in refused["message"]
    assert any("Taster" in text for text in mill.heard), mill.heard


def test_the_spindle_never_turns_with_the_probe(mill: Mill) -> None:
    """# SAFETY: Sie risse Taster und Kabel ab. In MDI sagt es der Service, im Programm die
    Startprüfung, und wo beides nichts sieht, hält der Echtzeitteil sie zurück."""
    refused = mill.request("mdi.execute", line="M3 S1000")
    assert (refused["reason"], "T99" in refused["message"]) == ("not_available", True)
    mill.load("G21 G90\nM3 S1000\nG1 X20 F500\nM2\n")
    check = mill.check()
    assert "probe_in_spindle" in codes(check)
    assert mill.start(check)["reason"] == "start_blocked"
    assert halcmd("gets", "xorian-probe-is-in") == "TRUE"

    # Am Service vorbei, so wie ein Unterprogramm.
    mill.heard.clear()
    mill.rig.request("mdi.execute", line="M3 S1000")
    seen = set()
    end = time.monotonic() + 0.5
    while time.monotonic() < end:
        seen.add(halcmd("gets", "xorian-spindle-enable"))
    mill.rig.until("idle", 3.0)
    assert seen == {"FALSE"}
    assert mill.status["probing"]["running"] is None
    assert any("dreht sich die Spindel nicht" in text for text in mill.heard), mill.heard

    mill.accept("tool.set_in_spindle", tool=MILL)
    before = int(halcmd("getp", "turns.count"))
    mill.type("M3 S1000")
    assert halcmd("gets", "xorian-spindle-enable") == "TRUE"
    mill.type("M5")
    assert int(halcmd("getp", "turns.count")) == before + 1


def test_the_spindle_is_not_released_while_the_probe_goes_in(mill: Mill) -> None:
    """# SAFETY: „T99“, dann „M6 M3“. LinuxCNC schaltet sie ein, sobald der Wechsel bestätigt ist,
    und bis der Maschinenprozess davon erfuhr, vergingen bis zu 5 ms."""
    before = int(halcmd("getp", "turns.count"))
    for _ in range(3):
        mill.accept("tool.set_in_spindle", tool=MILL)
        mill.type(f"T{PROBE}")
        mill.accept("mdi.execute", line="M6 M3 S3000")
        mill.rig.until("tool_change")
        (pending,) = mill.status["pending"]
        mill.accept("tool_change.confirm", event_id=pending["event_id"], tool=PROBE)
        mill.rig.until("idle", 5.0)
        time.sleep(0.2)
    assert int(halcmd("getp", "turns.count")) == before
    assert any("dreht sich die Spindel nicht" in text for text in mill.heard), mill.heard
