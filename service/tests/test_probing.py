"""Suchen, abheben, vorbeifahren und die Abläufe daraus im Maschinenprozess (ADR-0031).

LinuxCNC ist hier nachgebildet, damit sich Störungen einbauen lassen. Dieselben Abläufe fährt
``test_probing_live.py`` am echten LinuxCNC gegen dasselbe Teil.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from typing import Any, cast

import pytest

from core.machine.probing import ProbeSetup
from core.simulated_part import (
    BORE_DIAMETER_MM,
    BORE_X_MM,
    BORE_Y_MM,
    PLATE,
    POCKET,
    TIP_DIAMETER_MM,
    TOOLSETTER_TOP_MM,
    TOP_MM,
)
from tests.linuxcnc_double import ToolEntry
from tests.machine_bench import Bench

MOTION = {"fast_mm_min": 600.0, "fine_mm_min": 60.0, "search_mm": 50.0, "retract_mm": 2.0}
PROBE, LENGTH, RADIUS = 99, 89.5, TIP_DIAMETER_MM / 2.0
BESIDE_LEFT, BESIDE_RIGHT = PLATE.left - RADIUS, PLATE.right + RADIUS
DEEP = TOP_MM + LENGTH - 5.0
SETTER = {"at": {"x": 390.0, "y": 290.0}, "lowest_mm": -105.0}
Place = tuple[float, float, float]


def _part(place: Place) -> bool:
    """Berührt der Taster die Platte des Simulators?"""
    x, y, z = place

    def is_inside(where: Any, wider: float) -> bool:
        return bool(
            where.left - wider < x < where.right + wider
            and where.front - wider < y < where.back + wider
        )

    in_the_bore = math.dist((x, y), (BORE_X_MM, BORE_Y_MM)) < BORE_DIAMETER_MM / 2.0 - RADIUS
    is_solid = is_inside(PLATE, RADIUS) and not is_inside(POCKET, -RADIUS) and not in_the_bore
    return z - LENGTH < TOP_MM and is_solid


def _toolsetter(length: float) -> Callable[[Place], bool]:
    return lambda place: (
        math.dist(place[:2], (390.0, 290.0)) < 8.0 and place[2] - length < TOOLSETTER_TOP_MM
    )


class ProbeBench(Bench):
    """Eine referenzierte Maschine, in deren Spindel sicher ein bestimmtes Werkzeug steckt."""

    def __init__(self, tool: int = PROBE, *, proven: bool = True, **setup: object) -> None:
        names = frozenset({"probe", "toolsetter"}) if proven else frozenset[str]()
        super().__init__(probe=ProbeSetup(PROBE, 1860.0, names))
        self.machine.tool_file = (ToolEntry(1, 40.5, 6.0), ToolEntry(PROBE, LENGTH, 4.0))
        self.machine.tool_table = (ToolEntry(), *self.machine.tool_file)
        self.chain.inputs = {"probe": False, "toolsetter": False}
        self.fingers: set[str] = set()
        """Wen gerade jemand antippt."""
        self.clock.on_sleep = lambda _now: self._read_the_signals()
        self.ready().homed()
        self.machine.touches = _part if tool == PROBE else _toolsetter(40.5)
        self.put_in(tool)

    def _read_the_signals(self) -> None:
        place = self.machine.position
        touches = self.machine.touches((place[0], place[1], place[2]))
        for name in self.chain.inputs:
            is_his = (name == "probe") is (self.machine.tool_in_spindle == PROBE)
            self.chain.inputs[name] = name in self.fingers or (touches and is_his)

    def put_in(self, tool: int) -> None:
        """Sag, was steckt."""
        lengths = {0: 0.0, 1: 40.5, PROBE: LENGTH}
        answer = self.request("tool.set_in_spindle", tool=tool, length_mm=lengths[tool])
        assert answer["status"] == "accepted", answer
        self.run_until("idle")

    def stand_at(self, x: float, y: float, z: float) -> ProbeBench:
        """Stell die Achsen dorthin, wie von Hand gejoggt."""
        for axis, place in zip(self.machine.axes, (x, y, z), strict=True):
            axis.position = place
        self.run_for(0.2)
        self.machine.lines.clear()
        return self

    def probe(self, action: str, **params: object) -> dict[str, Any]:
        """Führe einen Ablauf bis zum Ende aus. Zurück kommt sein Stand."""
        answer = self.request(f"probe.{action}", **{"motion": MOTION, **params})
        assert answer["status"] == "accepted", answer
        assert self.activity == "probing"
        self.run_until("idle", 120.0)
        return self.result

    def refusal(self, action: str, **params: object) -> tuple[object, object]:
        """Verlange einen Ablauf, der gar nicht erst beginnt."""
        before = len(self.machine.lines)
        answer = self.request(f"probe.{action}", **{"motion": MOTION, **params})
        assert answer["status"] == "rejected" and answer["begun"] is False
        assert len(self.machine.lines) == before and self.result["number"] == 0
        return answer["reason"], answer["message"]

    @property
    def result(self) -> dict[str, Any]:
        """Der laufende oder letzte Ablauf."""
        return cast(dict[str, Any], _machine(self)["probing"])

    @property
    def here(self) -> tuple[float, ...]:
        return tuple(round(axis.position, 3) for axis in self.machine.axes)


def _machine(bench: Bench) -> dict[str, Any]:
    return cast(dict[str, Any], bench.status["machine"])


def _near(value: float) -> object:
    """Bis auf den Weg eines Takts bei der langsamen Suche."""
    return pytest.approx(value, abs=0.003)


# ---- Die Abläufe ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("action", "params", "start", "contacts", "ends_at"),
    [
        (
            "edge",
            {"axis": "x", "direction": "plus"},
            (90.0, 130.0, DEEP),
            [("x", "plus", BESIDE_LEFT)],
            (BESIDE_LEFT - 2.0, 130.0, DEEP),
        ),
        (
            "edge",
            {"axis": "x", "direction": "minus"},
            (230.0, 130.0, DEEP),
            [("x", "minus", BESIDE_RIGHT)],
            (BESIDE_RIGHT + 2.0, 130.0, DEEP),
        ),
        (
            "edge",
            {"axis": "y", "direction": "minus"},
            (130.0, 190.0, DEEP),
            [("y", "minus", PLATE.back + RADIUS)],
            (130.0, PLATE.back + RADIUS + 2.0, DEEP),
        ),
        (
            "surface",
            {},
            (110.0, 90.0, -20.0),
            [("z", "minus", TOP_MM + LENGTH)],
            (110.0, 90.0, TOP_MM + LENGTH + 2.0),
        ),
        (
            "calibrate_length",
            {},
            (110.0, 90.0, -39.0),
            [("z", "minus", TOP_MM + LENGTH)],
            (110.0, 90.0, -39.0),  # Von dort kam er, höher hebt er nicht ab.
        ),
        (
            "corner_inside",
            {"x_direction": "minus", "y_direction": "plus"},
            (125.0, 150.0, DEEP),
            [("x", "minus", POCKET.left + RADIUS), ("y", "plus", POCKET.back - RADIUS)],
            (125.0, POCKET.back - RADIUS - 2.0, DEEP),
        ),
        (
            "corner_outside",
            {
                "x_direction": "plus",
                "y_direction": "plus",
                "distance_mm": 15.0,
                "tip_radius_mm": 2.0,
            },
            (90.0, 92.0, DEEP),
            [("x", "plus", BESIDE_LEFT), ("y", "plus", PLATE.front - RADIUS)],
            (BESIDE_LEFT + 17.0, PLATE.front - RADIUS - 2.0, DEEP),
        ),
        (
            "corner_outside",
            {
                "x_direction": "minus",
                "y_direction": "minus",
                "distance_mm": 10.0,
                "tip_radius_mm": 2.0,
            },
            (230.0, 175.0, DEEP),
            [("x", "minus", BESIDE_RIGHT), ("y", "minus", PLATE.back + RADIUS)],
            (BESIDE_RIGHT - 12.0, PLATE.back + RADIUS + 2.0, DEEP),
        ),
    ],
)
def test_every_cycle_finds_the_part_where_it_is(
    action: str,
    params: dict[str, object],
    start: Place,
    contacts: list[tuple[str, str, float]],
    ends_at: Place,
) -> None:
    """Gemessen wird die zweite, langsame Berührung, nicht die Stelle nach dem Bremsen (B-02)."""
    bench = ProbeBench().stand_at(*start)

    result = bench.probe(action, **params)

    assert (result["failure"], result["running"], result["number"]) == (None, None, 1)
    assert [(axis, way, _near(place)) for axis, way, place in contacts] == [
        (contact["axis"], contact["direction"], contact["at"][contact["axis"]])
        for contact in result["contacts"]
    ]
    assert bench.here == tuple(_near(place) for place in ends_at)


@pytest.mark.parametrize("action", ["bore", "calibrate_tip"])
def test_a_bore_is_measured_through_its_middle(action: str) -> None:
    """Neben der Mitte ist die erste Sehne kürzer als der Durchmesser. Die Mitte stimmt trotzdem."""
    bench = ProbeBench().stand_at(BORE_X_MM + 3.0, BORE_Y_MM - 5.0, DEEP)

    result = bench.probe(action)

    half = BORE_DIAMETER_MM / 2.0 - RADIUS
    chord = math.sqrt(half**2 - 5.0**2)
    assert [(c["axis"], c["direction"], c["at"][c["axis"]]) for c in result["contacts"]] == [
        ("x", "plus", _near(BORE_X_MM + chord)),
        ("x", "minus", _near(BORE_X_MM - chord)),
        ("y", "plus", _near(BORE_Y_MM + half)),
        ("y", "minus", _near(BORE_Y_MM - half)),
        *(
            [("x", "plus", _near(BORE_X_MM + half)), ("x", "minus", _near(BORE_X_MM - half))]
            if action == "calibrate_tip"
            else []
        ),
    ]
    assert bench.here == (_near(BORE_X_MM), _near(BORE_Y_MM), DEEP)


@pytest.mark.parametrize("action", ["tool_length", "calibrate_toolsetter"])
def test_a_tool_is_measured_from_the_very_top(action: str) -> None:
    """# SAFETY: Erst ganz nach oben, dann zur Seite, dann hinunter, und danach wieder hinauf."""
    bench = ProbeBench(1).stand_at(50.0, 60.0, -30.0)

    result = bench.probe(action, **SETTER)

    assert result["failure"] is None
    (contact,) = result["contacts"]
    assert contact["at"]["z"] == _near(TOOLSETTER_TOP_MM + 40.5)
    assert bench.here == (390.0, 290.0, 0.0)
    moves = [line for line in bench.machine.lines if line.startswith("G53 G0")]
    assert moves[0] == "G53 G0 Z0.000000000"
    assert moves[1] == "G53 G0 X390.000000000 Y290.000000000"
    assert moves[-1] == "G53 G0 Z0.000000000"


def test_every_search_goes_to_an_absolute_place_with_its_own_feed() -> None:
    """# SAFETY: Ein stehen gebliebenes G91 fuhr die nächste getippte Zeile woandershin (B-03). Der
    Regler für den Vorschub ließe die Achse mit 200 % viermal so weit nachlaufen."""
    bench = ProbeBench().stand_at(90.0, 130.0, DEEP)
    assert bench.request("override.set", target="feed", value=200.0)["status"] == "accepted"
    bench.request("mdi.execute", line="G91 G20")
    bench.run_until("idle")
    bench.machine.lines.clear()
    speeds: list[float] = []
    bench.clock.on_sleep = lambda _now: (
        speeds.append(bench.machine.current_vel) if bench.machine._searching else None,
        bench._read_the_signals(),
    )[0]

    assert bench.probe("edge", axis="x", direction="plus")["failure"] is None

    lines = bench.machine.lines
    searches = [line for line in lines if "G38" in line]
    assert [line.split(" F")[1] for line in searches] == ["600.000000000", "60.000000000"]
    absolute = re.compile(r"G38\.3 X[\d.-]+ Y[\d.-]+ Z[\d.-]+ F[\d.]+")
    assert all(absolute.fullmatch(line) for line in searches)
    assert not any("G91 " in f"{line} " for line in lines[: lines.index(searches[-1])])
    first = lines.index(searches[0])
    assert "M50 P0" in lines[:first] and "M50 P1" not in lines[:first]
    assert max(speeds) == pytest.approx(10.0)
    # Danach gilt wieder, was der Bediener eingestellt hatte.
    assert {"G20", "G91"} <= {*_machine(bench)["active_gcodes"]}
    assert any("M48" in line for line in lines[lines.index("M50 P1") :])


@pytest.mark.parametrize("tool_length", [True, False])
@pytest.mark.parametrize("rotation", [0.0, 30.0])
def test_zero_point_rotation_and_tool_length_change_nothing(
    rotation: float, tool_length: bool
) -> None:
    """# SAFETY: ``G38.3`` kennt kein ``G53``. Das Ziel muss hier jemand umrechnen."""
    bench = ProbeBench()
    if not tool_length:
        bench.request("mdi.execute", line="G49")
        bench.run_until("idle")
    interpreter = bench.machine.interpreter
    interpreter.origins[2] = [12.5, -7.25, -33.0, *[0.0] * 6]
    bench.request("mdi.execute", line="G55")
    bench.run_until("idle")
    bench.machine.rotation_xy = interpreter.rotation = rotation
    bench.request("mdi.execute", line="G52 X4 Y-3 Z2")
    bench.run_until("idle")
    bench.stand_at(90.0, 130.0, DEEP)

    result = bench.probe("edge", axis="x", direction="plus")

    assert result["failure"] is None
    (contact,) = result["contacts"]
    at = contact["at"]
    assert (at["x"], at["y"], at["z"]) == (_near(BESIDE_LEFT), _near(130.0), _near(DEEP))
    offsets = _machine(bench)["offsets"]
    assert (offsets["wcs"], offsets["rotation_deg"]) == ("g55", rotation)
    assert offsets["origin"] == {"x": 12.5, "y": -7.25, "z": -33.0}
    assert offsets["g92"] == {"x": 4.0, "y": -3.0, "z": 2.0}


def test_a_search_never_leaves_the_travel() -> None:
    """Sonst lehnt LinuxCNC sie ab, und bis zur Grenze könnte noch etwas liegen."""
    bench = ProbeBench().stand_at(380.0, 20.0, -20.0)
    result = bench.probe("edge", axis="x", direction="plus")
    assert result["failure"] == (
        "Der Taster hat auf 20 mm nichts berührt. Dort endet der Verfahrweg."
    )
    assert bench.here[0] == _near(400.0)
    assert bench.machine.messages == []


# ---- Was nicht beginnt ---------------------------------------------------------------------------


def test_nothing_starts_unless_the_tool_is_known() -> None:
    """# SAFETY: Jede Berührung rechnet mit Länge und Kugel dieses Werkzeugs."""
    bench = ProbeBench.__new__(ProbeBench)
    Bench.__init__(bench, probe=ProbeSetup(PROBE, 1860.0, frozenset({"probe"})))
    bench.chain.inputs = {"probe": False}
    bench.ready().homed()
    reason, text = bench.refusal("surface")
    assert reason == "wrong_tool"
    assert text == (
        "Es steht nicht fest, was in der Spindel steckt. Bitte unter „Werkzeuge“ angeben, was "
        "wirklich in der Spindel steckt."
    )
    # Und nicht nach einem abgebrochenen Wechsel.
    known = ProbeBench()
    known.request("mdi.execute", line="T1 M6")
    known.run_for(0.2)
    known.request("program.stop")
    known.run_until("idle")
    assert known.refusal("surface")[0] == "wrong_tool"


@pytest.mark.parametrize(
    ("tool", "action", "params", "says"),
    [
        (1, "surface", {}, "Dafür muss T99 stecken, der Taster."),
        (0, "surface", {}, "Dafür muss T99 stecken, der Taster."),
        (PROBE, "tool_length", SETTER, "Der Taster gehört nicht auf den Messtaster."),
    ],
)
def test_only_the_right_tool_measures(
    tool: int, action: str, params: dict[str, object], says: str
) -> None:
    bench = ProbeBench(tool)
    assert bench.refusal(action, **params) == ("wrong_tool", says)


@pytest.mark.parametrize("name", ["probe", "toolsetter"])
def test_without_a_probe_in_the_profile_there_is_nothing_to_measure_with(name: str) -> None:
    bench = ProbeBench(PROBE if name == "probe" else 1)
    del bench.chain.inputs[name]
    refused = bench.refusal("surface" if name == "probe" else "tool_length", **SETTER_OF[name])
    called = "Der Taster" if name == "probe" else "Der Messtaster"
    assert refused == ("not_available", f"{called} steht nicht im Profil dieser Maschine.")


SETTER_OF: Mapping[str, dict[str, object]] = {"probe": {}, "toolsetter": SETTER}


def test_nothing_is_probed_with_a_turning_spindle() -> None:
    """# SAFETY: Auch „M3 S0“ zählt. Das nächste S setzte sie in Gang."""
    bench = ProbeBench(1)
    bench.machine.is_switched_on_without_speed = True
    bench.run_for(0.1)
    reason, text = bench.refusal("tool_length", **SETTER)
    assert (reason, text) == (
        "busy",
        "Die Spindel ist eingeschaltet. Bitte zuerst ausschalten, etwa mit M5.",
    )


@pytest.mark.parametrize("name", ["probe", "toolsetter"])
def test_a_tripped_probe_starts_nothing(name: str) -> None:
    """# SAFETY: LinuxCNC meldete sofort eine Berührung, genau dort, wo die Achse steht."""
    bench = ProbeBench(PROBE if name == "probe" else 1)
    bench.fingers = {name}
    bench.run_for(0.1)
    action, called = "surface", "Der Taster"
    if name == "toolsetter":
        action, called = "tool_length", "Der Messtaster"
    refused = bench.refusal(action, **SETTER_OF[name])
    assert refused == ("not_available", f"{called} ist ausgelöst. Bitte zuerst freifahren.")


def test_the_other_probe_must_not_be_tripped_either() -> None:
    """# SAFETY: Beide führen zum selben Pin. Die Suche endete, bevor sie beginnt."""
    bench = ProbeBench()
    bench.machine.touches = lambda _place: True
    bench.clock.on_sleep = lambda _now: bench.chain.inputs.update(probe=False, toolsetter=True)
    bench.run_for(0.1)
    assert bench.refusal("surface") == (
        "not_available",
        "Der Messtaster ist ausgelöst. So lange lässt sich nichts messen.",
    )


# ---- Das Signal muss sich gezeigt haben ----------------------------------------------------------


def _is_unproven(bench: ProbeBench) -> bool:
    holds_the_probe = bench.machine.tool_in_spindle == PROBE
    action = "surface" if holds_the_probe else "tool_length"
    params = SETTER_OF["probe" if holds_the_probe else "toolsetter"]
    answer = bench.request(f"probe.{action}", **{"motion": MOTION, **params})
    if answer["status"] == "rejected":
        assert "noch nicht gemeldet" in str(answer["message"])
        return True
    bench.request("program.stop")
    bench.run_until("idle")
    return False


@pytest.mark.parametrize("tool", [PROBE, 1])
def test_somebody_has_to_touch_it_once(tool: int) -> None:
    """# SAFETY: Ein Schließer mit gezogenem Stecker meldet für immer „frei“. Die Achse drückte ihn
    in das Teil. Ein Signal, das nur kommt und nicht wieder geht, beweist auch nichts."""
    bench = ProbeBench(tool, proven=False).stand_at(110.0, 90.0, -20.0)
    name = "probe" if tool == PROBE else "toolsetter"
    other = "toolsetter" if tool == PROBE else "probe"
    assert _is_unproven(bench)
    bench.fingers = {other}
    bench.run_for(0.1)
    bench.fingers = set()
    bench.run_for(0.1)
    assert _is_unproven(bench)
    bench.fingers = {name}
    bench.run_for(0.1)
    assert bench.result["proven"] == ([] if other == "probe" else ["toolsetter"])
    bench.fingers = set()
    bench.run_for(0.1)
    assert name in bench.result["proven"]
    assert not _is_unproven(bench)


def _tap(bench: ProbeBench, name: str) -> None:
    bench.fingers = {name}
    bench.run_for(0.1)
    bench.fingers = set()
    bench.run_for(0.1)


def test_the_proof_ends_with_the_tool_and_with_the_power() -> None:
    """# SAFETY: Beim Wechseln zieht jemand den Stecker, und ausgeschaltet auch."""
    bench = ProbeBench(proven=False)
    for name in ("probe", "toolsetter"):
        _tap(bench, name)
    assert bench.result["proven"] == ["probe", "toolsetter"]
    bench.put_in(1)
    assert bench.result["proven"] == ["toolsetter"]
    # Solange er nicht steckt, beweist auch Antippen nichts.
    _tap(bench, "probe")
    bench.put_in(PROBE)
    assert bench.result["proven"] == ["toolsetter"]
    _tap(bench, "probe")
    assert bench.result["proven"] == ["probe", "toolsetter"]
    bench.request("machine.disable")
    bench.run_for(0.5)
    assert bench.result["proven"] == []


# ---- Störungen unterwegs -------------------------------------------------------------------------


def test_nothing_found_is_no_result() -> None:
    """Und danach fährt nichts mehr von selbst. Wohin es frei ist, sieht nur der Bediener."""
    bench = ProbeBench().stand_at(20.0, 130.0, DEEP)
    result = bench.probe("edge", axis="x", direction="plus")
    assert (result["failure"], result["contacts"]) == (
        "Der Taster hat auf 50 mm nichts berührt.",
        [],
    )
    assert bench.here == (_near(70.0), 130.0, DEEP)
    assert bench.events("sequence_failed") == [result["failure"]]


@pytest.mark.parametrize("gives_way_mm", [0.4, 5.0])
def test_a_loose_part_gives_no_result(gives_way_mm: float) -> None:
    """# SAFETY: Die erste Berührung schob es weg. Eine Kante, die wandert, ist keine."""
    bench = ProbeBench().stand_at(90.0, 130.0, DEEP)
    moved = 0.0

    def touches(place: Place) -> bool:
        nonlocal moved
        if moved == 0.0 and _part(place):
            moved = gives_way_mm
            return True
        return _part((place[0] - moved, place[1], place[2]))

    bench.machine.touches = touches
    result = bench.probe("edge", axis="x", direction="plus")
    assert "nicht an derselben Stelle" in str(result["failure"])
    assert result["contacts"] == []


def test_a_probe_that_stays_pressed_ends_the_cycle() -> None:
    """# SAFETY: Mit einem klemmenden Taster fände die nächste Suche überall etwas."""
    bench = ProbeBench().stand_at(90.0, 130.0, DEEP)
    has_touched = False

    def touches(place: Place) -> bool:
        nonlocal has_touched
        has_touched = has_touched or _part(place)
        return has_touched

    bench.machine.touches = touches
    result = bench.probe("edge", axis="x", direction="plus")
    assert "nach dem Abheben noch ausgelöst" in str(result["failure"])
    assert len([line for line in bench.machine.lines if "G38" in line]) == 1


def test_behind_the_corner_nobody_searches_further_than_the_start() -> None:
    """# SAFETY: Die Kante in Y kann nicht weiter weg liegen als die Stelle, an der er begann. Dort
    lag das Teil in X neben ihm. Findet er sie bis dahin nicht, ist etwas anders als gedacht."""
    bench = ProbeBench().stand_at(90.0, 85.0, DEEP)
    corner = {"x_direction": "plus", "y_direction": "plus"}
    # Nur ein schmaler Streifen, keine Platte: Hinter seiner Ecke ist nichts.
    front = PLATE.front - RADIUS
    bench.machine.touches = lambda at: BESIDE_LEFT < at[0] < BESIDE_LEFT + 5.0 and at[1] > front

    result = bench.probe("corner_outside", **corner, distance_mm=10.0, tip_radius_mm=2.0)

    assert result["failure"] == "Der Taster hat auf 14 mm nichts berührt."
    assert bench.here[1] == _near(85.0)


def test_a_touch_just_before_the_search_is_no_measurement() -> None:
    """# SAFETY: LinuxCNC meldete sofort eine Berührung, genau dort, wo die Achse gerade steht."""
    bench = ProbeBench().stand_at(90.0, 130.0, DEEP)

    def somebody_leans_on_it(_now: float) -> None:
        if "M50 P0" in bench.machine.lines:
            bench.machine.touches = lambda _place: True
        bench._read_the_signals()

    bench.clock.on_sleep = somebody_leans_on_it
    answer = bench.request("probe.edge", axis="x", direction="plus", motion=MOTION)
    bench.run_until("idle")

    said = f"{answer['message']} {bench.result['failure']}"
    assert "Der Taster ist schon vor der Suche ausgelöst." in said
    assert bench.here == (90.0, 130.0, DEEP) and bench.result["contacts"] == []


def test_an_obstacle_on_the_way_around_the_corner_ends_the_cycle() -> None:
    """# SAFETY: Auch dieser Weg ist eine Suchfahrt. Dort sitzt gern eine Spannpratze."""
    bench = ProbeBench().stand_at(90.0, 92.0, DEEP)

    def touches(place: Place) -> bool:
        x, y, _ = place
        return _part(place) or (x < 95.0 and 70.0 < y < 80.0)

    bench.machine.touches = touches
    corner = {"x_direction": "plus", "y_direction": "plus", "tip_radius_mm": 2.0}
    result = bench.probe("corner_outside", **corner, distance_mm=15.0)
    assert result["failure"] == (
        "Auf dem Weg zur nächsten Stelle ist etwas im Weg, bei Y 80 in Maschinenkoordinaten."
    )
    # Auch hier hält LinuxCNC nur mit halber Kraft an.
    assert 79.2 < bench.here[1] < 79.9


def test_a_corner_further_away_than_told_is_noticed() -> None:
    """# SAFETY: Statt vor der Ecke steht er noch daneben. Er liefe in das Teil."""
    bench = ProbeBench().stand_at(90.0, 130.0, DEEP)
    corner = {"x_direction": "plus", "y_direction": "plus", "tip_radius_mm": 2.0}
    result = bench.probe("corner_outside", **corner, distance_mm=15.0)
    assert "ist etwas im Weg, bei X 98,0" in str(result["failure"])


@pytest.mark.parametrize(
    ("action", "params", "start"),
    [
        (
            "corner_outside",
            {
                "x_direction": "plus",
                "y_direction": "plus",
                "tip_radius_mm": 2.0,
                "distance_mm": 90.0,
            },
            (90.0, 92.0, DEEP),
        ),
        ("tool_length", {"at": {"x": 401.0, "y": 290.0}, "lowest_mm": -105.0}, (5.0, 5.0, -5.0)),
        ("tool_length", {"at": {"x": 390.0, "y": -1.0}, "lowest_mm": -105.0}, (5.0, 5.0, -5.0)),
    ],
)
def test_a_way_behind_the_end_of_the_travel_never_begins(
    action: str, params: dict[str, object], start: Place
) -> None:
    bench = ProbeBench(PROBE if action == "corner_outside" else 1).stand_at(*start)
    answer = bench.request(f"probe.{action}", **{"motion": MOTION, **params})
    assert answer["reason"] == "limit_violation"
    bench.run_until("idle")
    assert bench.here == start


def test_there_has_to_be_room_for_a_search() -> None:
    """Eine Suche ohne Weg ist für LinuxCNC ein Fehler, den niemand versteht."""
    bench = ProbeBench().stand_at(399.8, 130.0, -20.0)
    answer = bench.request("probe.edge", axis="x", direction="plus", motion=MOTION)
    assert answer["message"] == "Achse X hat in dieser Richtung keinen Platz zum Suchen."


def test_it_never_backs_off_behind_its_start() -> None:
    """# SAFETY: In einer engen Nut stößt die Kugel sonst im Eilgang an die andere Wand."""
    bench = ProbeBench()
    # Eine Nut von 3,2 mm Spiel: Wände bei 100 und 103,2.
    bench.machine.touches = lambda place: not 100.0 < place[0] < 103.2
    bench.stand_at(100.6, 130.0, DEEP)
    result = bench.probe("edge", axis="x", direction="plus")
    assert result["failure"] is None
    assert bench.here[0] == _near(101.2)
    bench.stand_at(102.9, 130.0, DEEP)
    assert bench.probe("edge", axis="x", direction="plus")["failure"] is None
    assert bench.here[0] == _near(102.9)


def test_a_contact_that_is_not_on_the_way_is_no_contact() -> None:
    """# SAFETY: Der Status könnte noch die Stelle einer früheren Suche nennen."""
    bench = ProbeBench().stand_at(90.0, 130.0, DEEP)
    machine = bench.machine

    class Lies(type(machine)):
        @property
        def probed_position(self) -> tuple[float, ...]:
            return (250.0, 130.0, DEEP, *(0.0,) * 6)

        @probed_position.setter
        def probed_position(self, _value: object) -> None:
            return

    machine.__class__ = Lies
    result = bench.probe("edge", axis="x", direction="plus")
    assert result["failure"] == "LinuxCNC nennt eine Berührung, die nicht auf dem Weg liegt."


@pytest.mark.parametrize("line", ["G38.3", "G53 G0", "M50 P0"])
def test_a_line_that_linuxcnc_refuses_ends_the_cycle(
    line: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench = ProbeBench().stand_at(90.0, 130.0, DEEP)
    send = bench.process._command._do_mdi

    def refusing(text: str) -> None:
        if text.startswith(line):
            bench.machine.report("Bad number format")
        else:
            send(text)

    monkeypatch.setattr(bench.process._command, "_do_mdi", refusing, raising=False)
    answer = bench.request("probe.edge", axis="x", direction="plus", motion=MOTION)
    bench.run_until("idle")
    assert "Bad number format" in str(bench.result["failure"])
    assert (answer["status"] == "rejected") is (line != "G53 G0")


# ---- Anhalten ------------------------------------------------------------------------------------


def test_stop_ends_a_search_within_a_fifth_of_a_second() -> None:
    """# SAFETY: Bisher lief sie 7 s weiter, und niemand konnte es verhindern (B-04, P07)."""
    bench = ProbeBench().stand_at(20.0, 130.0, DEEP)
    bench.request("probe.edge", axis="x", direction="plus", motion=MOTION)
    bench.run_for(1.0)
    assert bench.machine.current_vel == pytest.approx(10.0)
    assert bench.activity == "probing"
    begun, place = bench.clock.now, bench.machine.position[0]
    bench.send("program.stop")
    while bench.machine.current_vel:
        bench.run_for(0.02)
    assert bench.clock.now - begun < 0.2
    assert bench.machine.position[0] - place < 1.0
    lines = len([line for line in bench.machine.lines if re.match(r"G38|G53", line)])
    bench.run_until("idle")
    bench.run_for(2.0)
    assert len([line for line in bench.machine.lines if re.match(r"G38|G53", line)]) == lines
    assert (bench.result["running"], bench.result["failure"]) == (
        None,
        "Der Ablauf wurde angehalten.",
    )


def test_losing_power_ends_a_search() -> None:
    bench = ProbeBench().stand_at(20.0, 130.0, DEEP)
    bench.request("probe.edge", axis="x", direction="plus", motion=MOTION)
    bench.run_for(0.5)
    bench.chain.estop_chain_closed = False
    bench.run_until("estop")
    bench.run_for(0.2)
    assert bench.result["failure"] == "Abgebrochen, die Maschine ging dabei aus."


def test_a_new_cycle_forgets_the_one_before() -> None:
    bench = ProbeBench().stand_at(20.0, 130.0, DEEP)
    assert bench.probe("edge", axis="x", direction="plus")["failure"] is not None
    bench.stand_at(90.0, 130.0, DEEP)
    result = bench.probe("edge", axis="x", direction="plus")
    assert (result["number"], result["failure"], len(result["contacts"])) == (2, None, 1)


# ---- Joggen mit dem Taster -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "tripped", "wanted", "expected"),
    [
        (PROBE, False, 3000.0, 1860.0),
        (PROBE, False, 600.0, 600.0),
        (PROBE, True, 3000.0, 120.0),
        (PROBE, True, 60.0, 60.0),
        (1, False, 3000.0, 3000.0),
        (1, True, 3000.0, 3000.0),
    ],
)
def test_with_the_probe_nobody_jogs_too_fast(
    tool: int, tripped: bool, wanted: float, expected: float
) -> None:
    """# SAFETY: Sonst steht die Achse nach einer Berührung erst, wenn er ganz eingedrückt ist. Und
    wer schon an etwas anliegt, kennt vielleicht die Richtung nicht."""
    bench = ProbeBench(tool)
    bench.fingers = {"probe"} if tripped else set()
    bench.run_for(0.1)
    limit = None if tool == 1 else 120.0 if tripped else 1860.0
    assert bench.status["machine"]["probing"]["jog_limit_mm_min"] == limit  # type: ignore[index]
    jog = {"owner": "a", "axis": "x", "direction": "plus", "velocity_mm_min": wanted}
    assert bench.request("jog.start", **jog)["status"] == "accepted"
    assert bench.machine.current_vel * 60.0 == pytest.approx(expected)
    bench.request("jog.stop", axis="x")
    bench.run_until("idle")
    step = {"axis": "x", "direction": "plus", "distance_mm": 2.0, "velocity_mm_min": wanted}
    bench.request("jog.increment", **step)
    assert ("jog", 2, False, 0, pytest.approx(expected / 60.0), 2.0) in bench.machine.calls


# ---- Die Spindel und der Taster ------------------------------------------------------------------


def test_the_realtime_part_learns_what_is_in_the_spindle() -> None:
    """# SAFETY: Solange es niemand weiß, zählt der Taster mit. Sonst nur, wenn er steckt."""
    bench = ProbeBench.__new__(ProbeBench)
    Bench.__init__(bench, probe=ProbeSetup(PROBE, 1860.0))
    bench.machine.tool_table = (ToolEntry(), ToolEntry(1, 40.5), ToolEntry(PROBE, LENGTH))
    chain = bench.chain
    bench.ready().homed()
    assert (chain.probe_is_in, chain.probe_may_be_in) == (False, True)
    bench.put_in(1)
    assert (chain.probe_is_in, chain.probe_may_be_in) == (False, False)
    bench.put_in(PROBE)
    assert (chain.probe_is_in, chain.probe_may_be_in) == (True, True)
    bench.put_in(1)
    # Ein abgebrochener Wechsel auf ihn: Vielleicht steckt er schon.
    bench.request("mdi.execute", line=f"T{PROBE} M6")
    bench.run_for(0.2)
    bench.request("program.stop")
    bench.run_until("idle")
    assert (chain.probe_is_in, chain.probe_may_be_in) == (True, True)
    bench.put_in(1)
    assert (chain.probe_is_in, chain.probe_may_be_in) == (False, False)


@pytest.mark.parametrize("last_tool", [PROBE, 1, None])
def test_after_a_restart_the_probe_may_still_be_in(last_tool: int | None) -> None:
    """# SAFETY: LinuxCNC beginnt mit einer leeren Spindel, was auch steckt. Das erste „M3“ risse
    den Taster ab, und die Achse führe mit ihm so schnell wie ohne."""
    bench = ProbeBench.__new__(ProbeBench)
    Bench.__init__(bench, probe=ProbeSetup(PROBE, 1860.0, last_tool=last_tool))
    bench.machine.tool_table = (ToolEntry(), ToolEntry(1, 40.5), ToolEntry(PROBE, LENGTH))
    bench.ready().homed()
    was_the_probe = last_tool == PROBE
    assert (bench.chain.probe_is_in, bench.chain.probe_may_be_in) == (was_the_probe, True)
    jog = {"owner": "a", "axis": "x", "direction": "plus", "velocity_mm_min": 3000.0}
    bench.request("jog.start", **jog)
    speed = bench.machine.current_vel * 60.0
    assert speed == pytest.approx(1860.0 if was_the_probe else 3000.0)
    bench.request("jog.stop", axis="x")
    bench.run_until("idle")
    bench.request("mdi.execute", line="S500")
    bench.run_until("idle")
    bench.request("mdi.execute", line="O<TURN> CALL")
    bench.run_for(0.5)
    failures = bench.events("sequence_failed")
    assert ("Vielleicht steckt noch T99" in str(failures)) is was_the_probe
    assert (bench.machine.spindle_speed == 0.0) is was_the_probe
    bench.put_in(1)
    assert (bench.chain.probe_is_in, bench.chain.probe_may_be_in) == (False, False)


def test_a_spindle_that_shall_turn_the_probe_ends_everything() -> None:
    """# SAFETY: Der Echtzeitteil lässt sie nicht drehen. Ein Programm wartete dann für immer auf
    ihre Drehzahl."""
    bench = ProbeBench()
    bench.request("mdi.execute", line="S500")
    bench.run_until("idle")
    bench.request("mdi.execute", line="O<TURN> CALL")
    bench.run_for(0.5)
    bench.run_until("idle")
    assert bench.events("sequence_failed") == ["Mit T99, dem Taster, dreht sich die Spindel nicht."]
    assert bench.machine.spindle_speed == 0.0
    # Mit einem Fräser geht es.
    bench.put_in(1)
    bench.request("mdi.execute", line="S500")
    bench.run_until("idle")
    bench.request("mdi.execute", line="O<TURN> CALL")
    bench.run_for(0.5)
    assert bench.machine.spindle_speed == 500.0


# ---- Übernehmen ----------------------------------------------------------------------------------


def _origin(bench: Bench, system: int) -> list[float]:
    return [round(value, 6) for value in bench.machine.interpreter.origins[system][:3]]


@pytest.mark.parametrize("shifted", [False, True])
def test_a_measured_place_becomes_the_zero_point(shifted: bool) -> None:
    """# SAFETY: Es zählt die gemessene Stelle, nicht die, an der die Achsen jetzt stehen (B-06). In
    dem System, das der Bediener nennt (B-176), und ohne eine Verschiebung in diesen Achsen."""
    bench = ProbeBench().stand_at(33.0, 44.0, -5.0)
    bench.machine.interpreter.origins[2] = [1.0, 2.0, 3.0, *[0.0] * 6]
    if shifted:
        bench.request("mdi.execute", line="G52 X4 Y5 Z6")
        bench.run_until("idle")
    answer = bench.request("probe.apply", wcs="g55", zero={"x": 100.25, "z": -130.5})
    assert answer["status"] == "accepted", answer
    bench.run_until("idle")
    assert _origin(bench, 2) == [100.25, 2.0, -130.5]
    assert _origin(bench, 1) == [0.0, 0.0, 0.0]
    machine = _machine(bench)
    assert machine["active_wcs"] == "g55"
    # Y ist nicht gemessen, dort bleibt alles, wie es war.
    assert machine["offsets"]["g92"] == {"x": 0.0, "y": 5.0 if shifted else 0.0, "z": 0.0}
    assert bench.here == (33.0, 44.0, -5.0)


def test_a_rotated_zero_point_takes_no_measured_place() -> None:
    """# SAFETY: Eine Kante in X der Maschine ist dort keine in X des Teils."""
    bench = ProbeBench()
    bench.machine.rotation_xy = bench.machine.interpreter.rotation = 10.0
    answer = bench.request("probe.apply", wcs="g54", zero={"x": 100.0})
    assert (answer["status"], answer["reason"]) == ("rejected", "not_available")
    assert _origin(bench, 1) == [0.0, 0.0, 0.0]


def test_a_zero_point_that_did_not_arrive_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    """# SAFETY: Der Bediener startet gleich mit diesem Nullpunkt (B-27)."""
    bench = ProbeBench()
    send = bench.process._command._do_mdi
    monkeypatch.setattr(
        bench.process._command,
        "_do_mdi",
        lambda line: None if "G10 L2 P1 X" in line and "R" not in line else send(line),
        raising=False,
    )
    answer = bench.request("probe.apply", wcs="g54", zero={"x": 100.0})
    assert answer["message"] == "Der Nullpunkt in G54 wurde nicht gesetzt."
