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
from tests.linuxcnc_double import Move, ToolEntry
from tests.machine_bench import Bench

MOTION = {"fast_mm_min": 600.0, "fine_mm_min": 60.0, "search_mm": 50.0, "retract_mm": 2.0}
PROBE, LENGTH, RADIUS = 99, 89.5, TIP_DIAMETER_MM / 2.0
BESIDE_LEFT, BESIDE_RIGHT = PLATE.left - RADIUS, PLATE.right + RADIUS
DEEP = TOP_MM + LENGTH - 5.0
SETTER = {
    "at": {"x": 390.0, "y": 290.0},
    "center": {"x": 390.0, "y": 290.0},
    "clear_mm": 21.0,
    "lowest_mm": -105.0,
}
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
    """# SAFETY: Erst ganz nach oben, dann zur Seite, dann hinunter, und danach wieder hinauf. Neben
    dem Messtaster endet der Eilgang: Wie lang das Werkzeug wirklich ist, weiß noch niemand."""
    bench = ProbeBench(1).stand_at(50.0, 60.0, -30.0)

    result = bench.probe(action, **SETTER)

    assert result["failure"] is None
    (contact,) = result["contacts"]
    assert contact["at"]["z"] == _near(TOOLSETTER_TOP_MM + 40.5)
    assert bench.here == (390.0, 290.0, 0.0)
    up, beside, over, *_, up_again = _moves(bench)
    assert (up, up_again) == ("G53 G0 Z0.000000000", "G53 G0 Z0.000000000")
    assert beside == "G53 G0 X369.000000000 Y290.000000000"
    assert re.fullmatch(r"G38\.3 X390\.0+ Y290\.0+ Z-?[\d.]+ F600\.0+", over)


def _moves(bench: Bench) -> list[str]:
    return [line for line in bench.machine.lines if re.match(r"G53 G0|G38", line)]


@pytest.mark.parametrize(
    ("start", "beside"),
    [
        ((50.0, 60.0), "X369.000000000 Y290.000000000"),
        ((380.0, 60.0), "X390.000000000 Y269.000000000"),
        # So nahe steht es schon, dass kein Eilgang mehr sicher ist, auch nicht der letzte Rest.
        ((372.0, 275.0), None),
        ((390.0, 290.0), None),
    ],
)
def test_beside_the_toolsetter_no_rapid_begins(
    start: tuple[float, float], beside: str | None
) -> None:
    bench = ProbeBench(1).stand_at(*start, -5.0)
    assert bench.probe("tool_length", **SETTER)["failure"] is None
    rapids = [line for line in _moves(bench) if "G53" in line and "X" in line]
    assert rapids == ([] if beside is None else [f"G53 G0 {beside}"])


def test_a_tool_that_hangs_too_low_stops_at_the_side_of_the_toolsetter() -> None:
    """# SAFETY: In der Tabelle steht es kürzer, als es ist. Im Eilgang fuhr es 8 mm hinter die
    Berührung, und zur Seite gibt der Messtaster nicht nach (B-365)."""
    bench = ProbeBench(1).stand_at(50.0, 60.0, -5.0)
    bench.machine.touches = _toolsetter(115.0)

    result = bench.probe("tool_length", **SETTER)

    assert result["failure"] == (
        "Das Werkzeug stößt schon ganz oben seitlich an den Messtaster. Es ist zu lang, um "
        "darüberzufahren. Bitte mit den Jog-Tasten zurück, bis er wieder frei ist."
    )
    assert result["contacts"] == []
    assert bench.here[0] == pytest.approx(382.0, abs=0.7) and bench.here[1:] == (290.0, 0.0)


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


def test_the_interpreter_agrees_before_the_first_search(monkeypatch: pytest.MonkeyPatch) -> None:
    """# SAFETY: Nach einem Stopp rechnet er vielleicht noch mit einem Nullpunkt, den der Status
    nicht nennt. Misslingt der Abgleich, sucht auch niemand: Es ginge woandershin."""
    bench = ProbeBench().stand_at(90.0, 130.0, DEEP)
    entered = bench.process._command._do_mdi  # type: ignore[attr-defined]
    refuses = [True]

    def _do_mdi(line: str) -> None:
        if refuses[0] and line.startswith("G54 G10 L2"):
            bench.machine.report("Probe")
        else:
            entered(line)

    monkeypatch.setattr(bench.process._command, "_do_mdi", _do_mdi, raising=False)
    bench.request("mdi.execute", line="G0 X95")
    bench.run_for(0.04)
    bench.machine.interpreter.origins[1] = [50.0, 0.0, 0.0, *(0.0,) * 6]
    bench.request("program.stop")
    bench.run_for(3.0)
    bench.machine.lines.clear()

    refused = bench.request("probe.edge", axis="x", direction="plus", motion=MOTION)
    bench.run_until("idle")
    assert refused["status"] == "rejected"
    assert not any("G38" in line for line in bench.machine.lines)

    refuses[0] = False
    bench.stand_at(90.0, 130.0, DEEP)
    result = bench.probe("edge", axis="x", direction="plus")
    assert (result["failure"], result["contacts"][0]["at"]["x"]) == (None, _near(BESIDE_LEFT))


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
        ("tool_length", {**SETTER, "at": {"x": 401.0, "y": 290.0}}, (5.0, 5.0, -5.0)),
        ("tool_length", {**SETTER, "at": {"x": 390.0, "y": -1.0}}, (5.0, 5.0, -5.0)),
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


@pytest.mark.parametrize(("beside_mm", "counts"), [(0.04, True), (0.06, False), (150.0, False)])
def test_a_contact_that_is_not_on_the_way_is_no_contact(beside_mm: float, counts: bool) -> None:
    """# SAFETY: Der Status könnte noch die Stelle einer früheren Suche nennen. Ein paar Schritte
    daneben liegt aber auch die richtige: So genau kennt die Achse ihre Lage."""
    bench = ProbeBench()
    machine = bench.machine
    machine.touches = lambda place: place[0] > 98.0 + beside_mm
    bench.stand_at(98.0 + beside_mm, 130.0, DEEP)

    class Lies(type(machine)):
        @property
        def probed_position(self) -> tuple[float, ...]:
            return (98.0, 130.0, DEEP, *(0.0,) * 6)

        @probed_position.setter
        def probed_position(self, _value: object) -> None:
            return

    machine.__class__ = Lies
    says = None if counts else "LinuxCNC nennt eine Berührung, die nicht auf dem Weg liegt."
    assert bench.probe("edge", axis="x", direction="plus")["failure"] == says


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


def _jog(axis: str, direction: str, speed: float = 3000.0) -> dict[str, object]:
    return {"owner": "a", "axis": axis, "direction": direction, "velocity_mm_min": speed}


def _press(bench: ProbeBench, *jogs: tuple[str, str]) -> None:
    """Jogge gegen etwas, bis der Echtzeitteil anhält. ``fingers`` ist, was dabei auslöst."""
    pressing, bench.fingers = bench.fingers, set()
    bench.run_for(0.2)
    for axis, direction in jogs:
        assert bench.request("jog.start", **_jog(axis, direction))["status"] == "accepted"
    bench.fingers = pressing
    bench.run_for(0.02)
    for axis, _direction in jogs:
        bench.request("jog.stop", axis=axis)
    bench.run_until("idle")
    bench.machine.calls.clear()


def _refused(bench: ProbeBench) -> list[str]:
    """Nenne die Richtungen, in die gerade nichts joggt, weder gehalten noch im Schritt."""
    refused = []
    for axis in "xyz":
        for direction in ("minus", "plus"):
            step = {**_jog(axis, direction), "distance_mm": 0.01}
            del step["owner"]
            answers = [bench.request("jog.start", **_jog(axis, direction))]
            bench.request("jog.stop", axis=axis)
            bench.run_until("idle")
            answers.append(bench.request("jog.increment", **step))
            bench.run_until("idle")
            assert answers[0]["status"] == answers[1]["status"]
            if answers[0]["status"] == "rejected":
                assert {answer["reason"] for answer in answers} == {"not_available"}
                advice = "Bitte zurück oder nach oben, bis er wieder frei ist."
                assert str(answers[0]["message"]).endswith(advice)
                refused.append(f"{axis} {direction}")
    return refused


@pytest.mark.parametrize(
    ("tool", "name", "jogs", "refused"),
    [
        (PROBE, "probe", [("x", "plus")], ["x plus"]),
        (PROBE, "probe", [("z", "minus")], ["z minus"]),
        # Welche von beiden ihn trifft, weiß niemand.
        (PROBE, "probe", [("x", "minus"), ("y", "plus")], ["x minus", "y plus"]),
        (1, "toolsetter", [("z", "minus")], ["z minus"]),
        # Ein ausgesteckter Taster liegt im Schrank.
        (1, "probe", [("x", "plus")], []),
    ],
)
def test_nothing_jogs_further_into_what_it_touches(
    tool: int, name: str, jogs: list[tuple[str, str]], refused: list[str]
) -> None:
    """# SAFETY: Nach „Stopp“ drückt er vielleicht noch gegen das Teil. Zwölf Schritte weiter in
    dieselbe Richtung gingen 12 mm hinein (B-364). Alle anderen gehen, langsam."""
    bench = ProbeBench(tool).stand_at(200.0, 150.0, -20.0)
    bench.fingers = {name}
    _press(bench, *jogs)

    assert _refused(bench) == refused
    speeds = {
        round(abs(call[4]) * 60.0)  # type: ignore[arg-type]
        for call in bench.machine.calls
        if call[:2] == ("jog", bench.machine.JOG_CONTINUOUS)
    }
    assert speeds == {120 if refused else 3000}

    # Er prellt beim Loslassen. Erst danach ist er frei.
    touching = _machine(bench)["probing"]["touching"]
    assert touching == (name if refused else None)
    for _ in range(5):
        bench.fingers = set()
        bench.run_for(0.04)
        assert _machine(bench)["probing"]["touching"] == touching
        bench.fingers = {name}
        bench.run_for(0.02)
    assert _refused(bench) == refused
    bench.fingers = set()
    bench.run_for(0.1)
    assert _refused(bench) == []


def test_the_setup_mode_goes_no_further_into_it_either() -> None:
    """# SAFETY: Den Taster kann auch jemand einstecken, der nur Millimeter fährt."""
    bench = ProbeBench().stand_at(200.0, 150.0, -20.0)
    bench.fingers = {"probe"}
    _press(bench, ("x", "plus"))
    assert bench.request("setup.enter", owner="a")["status"] == "accepted"

    step = {"owner": "a", "axis": "x", "direction": "plus", "distance_mm": 1}
    refused = bench.request("setup.step", **step)
    assert refused["reason"] == "not_available" and "Taster" in str(refused["message"])
    assert bench.request("setup.step", **{**step, "direction": "minus"})["status"] == "accepted"


def test_a_step_into_something_counts_as_well() -> None:
    bench = ProbeBench().stand_at(200.0, 150.0, -20.0)
    step = {"axis": "y", "direction": "minus", "distance_mm": 5.0, "velocity_mm_min": 600.0}
    bench.send("jog.increment", **step)
    bench.run_for(0.1)
    bench.fingers = {"probe"}
    bench.run_until("idle")
    assert _refused(bench) == ["y minus"]


@pytest.mark.parametrize(
    ("line", "refused"),
    [("G53 G0 X190", ["x minus"]), ("G53 G0 X190 Y170", ["x minus", "y plus"])],
)
def test_what_a_typed_line_runs_into_counts_as_well(line: str, refused: list[str]) -> None:
    """# SAFETY: Danach gingen zwölf Schritte 12 mm in das Teil (B-376). Gemeint ist die Richtung,
    in die die Achse wirklich fuhr, und nicht die des Schritts davor."""
    bench = ProbeBench().stand_at(200.0, 150.0, -20.0)
    step = {"axis": "x", "direction": "plus", "distance_mm": 0.1, "velocity_mm_min": 600.0}
    assert bench.request("jog.increment", **step)["status"] == "accepted"
    bench.run_until("idle")
    bench.send("mdi.execute", line=line)
    bench.run_for(0.1)
    bench.fingers = {"probe"}
    bench.run_until("idle")
    assert _refused(bench) == refused


def test_a_finger_blocks_nothing() -> None:
    """Gefahren ist dabei niemand, auch wenn es kurz nach einer Messung ist."""
    bench = ProbeBench().stand_at(90.0, 130.0, DEEP)
    assert bench.probe("edge", axis="x", direction="plus")["failure"] is None
    bench.run_for(0.1)
    bench.fingers = {"probe"}
    bench.run_for(0.1)
    assert _machine(bench)["probing"]["touching"] == "probe"
    assert _refused(bench) == []


@pytest.mark.parametrize(("tool", "name"), [(PROBE, "probe"), (1, "toolsetter")])
def test_the_way_up_is_always_free(tool: int, name: str) -> None:
    """# SAFETY: Reißt das Kabel auf dem Weg nach oben, war „Z+“ gesperrt. „Bitte zurück“ schickte
    den Bediener 21 mm hinunter, und dort hielt nichts mehr an (B-376)."""
    bench = ProbeBench(tool).stand_at(300.0, 250.0, -60.0)
    bench.fingers = {name}
    _press(bench, ("z", "plus"))
    assert _refused(bench) == []
    bench = ProbeBench(tool).stand_at(300.0, 250.0, -60.0)
    bench.fingers = {name}
    _press(bench, ("z", "plus"), ("x", "minus"))
    assert _refused(bench) == ["x minus"]


def test_a_contact_while_it_still_brakes_blocks_the_way_it_went() -> None:
    """# SAFETY: Losgelassen, und sofort zurück. Da war der Weg hinaus gesperrt und der in das Teil
    frei (B-376)."""
    bench = ProbeBench().stand_at(200.0, 150.0, -20.0)
    bench.request("jog.start", **_jog("x", "plus"))
    bench.run_for(0.2)
    bench.send("jog.stop", axis="x")
    bench.send("jog.start", **_jog("x", "minus"))
    bench.fingers = {"probe"}
    bench.run_for(0.02)
    furthest = bench.here[0]
    # Erst in diesem Takt sieht es jemand, und da fährt sie schon zurück.
    bench.run_for(0.02)
    assert bench.here[0] < furthest
    bench.request("jog.stop", axis="x")
    bench.run_until("idle")
    assert _refused(bench) == ["x plus"]


@pytest.mark.parametrize(("back_mm", "refused"), [(0.5, ["x minus", "x plus"]), (3.0, ["x minus"])])
def test_closing_again_on_the_way_off_never_leaves_only_the_way_into_it(
    back_mm: float, refused: list[str]
) -> None:
    """# SAFETY: Er prellt beim Wegfahren noch einmal. Nur diese Richtung gesperrt, bliebe allein
    die in das Teil. Nach oben geht es ja immer. Weiter weg ist es eine neue Stelle."""
    bench = ProbeBench().stand_at(200.0, 150.0, -20.0)
    bench.fingers = {"probe"}
    _press(bench, ("x", "plus"))
    bench.fingers = set()
    bench.run_for(0.2)
    bench.stand_at(bench.here[0] - back_mm + 0.1, 150.0, -20.0)
    step = {"axis": "x", "direction": "minus", "distance_mm": 0.1, "velocity_mm_min": 60.0}
    bench.send("jog.increment", **step)
    bench.run_for(0.06)
    bench.fingers = {"probe"}
    bench.run_until("idle")
    assert _refused(bench) == refused


@pytest.mark.parametrize("ends", ["power", "homing"])
def test_what_is_no_drive_tells_no_direction(ends: str) -> None:
    """Ohne Strom verstellt jemand die Achse von Hand, und beim Referenzieren springt die Zahl."""
    bench = ProbeBench().stand_at(200.0, 150.0, -20.0)
    if ends == "power":
        bench.request("machine.disable")
        bench.run_until("off")
    else:
        bench.request("axis.home", axis="x")
        bench.run_for(0.1)
        assert bench.activity == "homing"
    bench.chain.inputs["probe"] = True
    bench.machine.axes[1].position += 5.0
    bench.run_for(0.02)
    contact = bench.process._operations._probing._contacts["probe"]
    assert (contact.is_tripped, contact.blocked) == (True, frozenset())


def test_a_stopped_search_counts_as_well() -> None:
    """„Stopp“ genau in der Berührung. Danach steht der Taster am Teil an."""
    bench = ProbeBench().stand_at(90.0, 130.0, DEEP)
    bench.request("probe.edge", axis="x", direction="plus", motion=MOTION)
    while not bench.chain.inputs["probe"]:
        bench.run_for(0.02)
    bench.request("program.stop")
    bench.run_until("idle")
    assert bench.chain.inputs["probe"]
    assert _refused(bench) == ["x plus"]


@pytest.mark.parametrize("tool", [PROBE, 1])
def test_a_broken_wire_blocks_no_direction_for_ever(tool: int) -> None:
    """Reißt es beim Joggen, bleibt das Signal. So weit zurück drückt dort nichts mehr."""
    bench = ProbeBench(tool).stand_at(200.0, 150.0, -20.0)
    bench.fingers = {"probe" if tool == PROBE else "toolsetter"}
    _press(bench, ("x", "plus"))
    # Von MDI darf er noch weiter hinein. Zurück zählt es von dort, wo er am weitesten war.
    bench.stand_at(260.0, 150.0, -20.0)
    for distance, refused in ((19.0, ["x plus"]), (6.0, []), (-50.0, [])):
        bench.stand_at(bench.here[0] - distance, 150.0, -20.0)
        assert _refused(bench) == refused
    probing = _machine(bench)["probing"]
    # Der Taster selbst spürt dann nichts mehr. Mit einem Fräser braucht ihn niemand.
    assert (probing["jog_limit_mm_min"], probing["touching"]) == (
        (120.0, "probe") if tool == PROBE else (None, None)
    )


@pytest.mark.parametrize(
    ("way", "begins_at", "ends_at"),
    [(("z", "minus"), -8.0, 0.0), (("y", "plus"), 8.0, 0.0), (("y", "minus"), 292.0, 300.0)],
)
def test_at_the_end_of_the_travel_nothing_stays_blocked(
    way: tuple[str, str], begins_at: float, ends_at: float
) -> None:
    """Hinter der Achse sind keine 20 mm mehr. Sonst käme sie dort nie wieder herunter."""
    places = {"x": 200.0, "y": 150.0, "z": -20.0, way[0]: begins_at}
    bench = ProbeBench(1).stand_at(**places)
    bench.fingers = {"toolsetter"}
    _press(bench, way)
    assert _refused(bench) == [" ".join(way)]
    places[way[0]] = ends_at
    bench.stand_at(**places)
    assert _refused(bench) == []


def test_a_toolsetter_in_the_drawer_disturbs_nobody() -> None:
    """Ein Öffner meldet ausgesteckt vom ersten Augenblick an „ausgelöst“. Das ist kein Anstoß."""
    bench = ProbeBench(1)
    bench.chain.inputs["toolsetter"] = True
    fresh = ProbeBench.__new__(ProbeBench)
    Bench.__init__(fresh, probe=ProbeSetup(PROBE, 1860.0, frozenset({"probe"})))
    fresh.chain.inputs = {"probe": False, "toolsetter": True}
    fresh.machine.tool_table = bench.machine.tool_table
    fresh.ready().homed()
    ProbeBench.put_in(fresh, 1)
    ProbeBench.stand_at(fresh, 200.0, 150.0, -20.0)
    assert _refused(fresh) == []
    assert _machine(fresh)["probing"]["jog_limit_mm_min"] is None


@pytest.mark.parametrize("direction", ["plus", "minus"])
def test_a_second_axis_never_goes_on_with_full_speed(direction: str) -> None:
    """# SAFETY: X fährt gegen das Teil, und im selben Augenblick drückt jemand auch Y. Der
    Echtzeitteil hat X schon angehalten, da kommt Y erst an: 18 mm mit 1867 mm/min (B-362)."""
    bench = ProbeBench().stand_at(200.0, 150.0, -20.0)
    assert bench.request("jog.start", **_jog("x", direction))["status"] == "accepted"
    bench.run_for(0.1)
    assert bench.request("jog.start", **_jog("y", direction))["status"] == "accepted"
    bench.fingers = {"probe"}
    bench.machine.calls.clear()
    bench.run_for(0.06)
    stops = [call for call in bench.machine.calls if call[1] == bench.machine.JOG_STOP]
    assert {call[3] for call in stops} == {0, 1}
    bench.run_for(0.2)
    assert bench.machine.current_vel == 0.0
    # Langsam geht es danach weiter, nur nicht dorthin.
    bench.run_until("idle")
    assert _refused(bench) == [f"x {direction}", f"y {direction}"]


@pytest.mark.parametrize(
    ("line", "moves"),
    [
        ("G0 X190", True),
        ("X190", True),
        ("G53 G1 Z-10 F100", True),
        ("G53 G0 Z0 X10", True),
        ("G0 Z0", True),
        ("G2 I5", True),
        ("G28", True),
        ("G38.5 Z-20 F100", True),
        # Beides braucht die Zahl nicht selbst, also fährt LinuxCNC dorthin.
        ("G92.1 X5", True),
        ("G43.2 X5", True),
        ("G53 G0 Z0", False),
        ("G53 G1 Z0.000 F500", False),
        ("T1 M6", False),
        ("G55", False),
        ("G10 L2 P1 X5", False),
        ("G52 X0 Y0", False),
        ("G92 Z0", False),
        ("M5", False),
    ],
)
def test_nothing_drives_off_while_a_contact_stops_nothing(line: str, moves: bool) -> None:
    """# SAFETY: LinuxCNC bricht eine Fahrt nur ab, wo eine Berührung beginnt. Drückte er schon,
    fuhr eine getippte Zeile ihn 4,6 mm weiter in das Teil, ohne ein Wort (B-376)."""
    bench = ProbeBench().stand_at(200.0, 150.0, -20.0)
    bench.fingers = {"probe"}
    bench.run_for(0.1)
    bench.machine.lines.clear()

    answer = bench.request("mdi.execute", line=line)

    if moves:
        assert (answer["status"], answer["reason"]) == ("rejected", "not_available")
        assert str(answer["message"]).startswith("Der Taster ist ausgelöst. So lange hält")
        assert bench.machine.lines == []
        bench.fingers = set()
        bench.run_for(0.1)
        answer = bench.request("mdi.execute", line=line)
    assert answer["status"] == "accepted"


def test_no_program_begins_while_a_contact_stops_nothing() -> None:
    """Auch der Messtaster zählt, aber nur, solange etwas auf ihn drückt."""
    bench = ProbeBench(1).stand_at(200.0, 150.0, -20.0)
    bench.loaded([Move(1, 210.0)])
    bench.fingers = {"toolsetter"}
    _press(bench, ("x", "plus"))

    answer = bench.request("program.start")

    assert (answer["status"], answer["reason"]) == ("rejected", "not_available")
    assert str(answer["message"]).startswith("Der Messtaster ist ausgelöst.")
    bench.stand_at(bench.here[0] - 25.0, 150.0, -20.0)
    assert bench.request("program.start")["status"] == "accepted"


def test_a_program_that_probes_lifts_off_after_its_own_contact() -> None:
    """Im Einzelsatz steht es nach ``G38.2`` genau dort, und der nächste Satz führt hinaus."""
    bench = ProbeBench().stand_at(200.0, 150.0, -20.0)
    bench.loaded([Move(1, 210.0), Move(2, 190.0)])
    bench.request("program.set_single_block", enabled=True)
    bench.request("program.start")
    bench.run_for(1.0)
    # Der erste Schritt liest nur den ersten Satz ein.
    for _ in range(2):
        bench.request("program.resume")
        bench.run_for(1.0)
    assert bench.here[0] == 210.0
    bench.fingers = {"probe"}
    bench.run_for(0.1)
    assert _machine(bench)["probing"]["touching"] == "probe"

    assert bench.request("program.resume")["status"] == "accepted"
    bench.run_for(1.0)

    assert bench.here[0] == 190.0


def test_until_its_signal_has_shown_up_the_probe_only_creeps() -> None:
    """# SAFETY: Ist sein Stecker nicht drin, hält ihn auch beim Joggen nichts an (B-369)."""
    bench = ProbeBench(proven=False)
    assert _machine(bench)["probing"]["jog_limit_mm_min"] == 120.0
    _tap(bench, "probe")
    assert _machine(bench)["probing"]["jog_limit_mm_min"] == 1860.0
    # Jetzt meldet der Messtaster etwas. Was LinuxCNC dann noch bemerkt, ist weniger sicher.
    bench.machine.touches = lambda _place: True
    bench.clock.on_sleep = lambda _now: bench.chain.inputs.update(probe=False, toolsetter=True)
    bench.run_for(0.1)
    assert _machine(bench)["probing"]["jog_limit_mm_min"] == 120.0
    assert _machine(bench)["probing"]["touching"] == "toolsetter"


def test_the_probe_that_may_be_in_runs_into_something_as_well() -> None:
    """# SAFETY: LinuxCNC rechnet nach dem abgebrochenen Wechsel weiter mit T1. Steckt schon der
    Taster, drückt jeder weitere Schritt ihn tiefer hinein."""
    bench = ProbeBench(1).stand_at(200.0, 150.0, -20.0)
    bench.request("mdi.execute", line=f"T{PROBE} M6")
    bench.run_for(0.2)
    bench.request("program.stop")
    bench.run_until("idle")
    assert bench.machine.tool_in_spindle == 1
    bench.fingers = {"probe"}
    _press(bench, ("x", "minus"))
    assert _machine(bench)["probing"]["touching"] == "probe"
    assert _refused(bench) == ["x minus"]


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
    # Solange LinuxCNC auf ihn wartet, setzt ihn jemand ein.
    bench.request("mdi.execute", line=f"T{PROBE} M6")
    bench.run_for(0.2)
    assert bench.activity == "tool_change"
    assert (chain.probe_is_in, chain.probe_may_be_in) == (True, True)
    # Ein abgebrochener Wechsel auf ihn: Vielleicht steckt er schon.
    bench.request("program.stop")
    bench.run_until("idle")
    assert (chain.probe_is_in, chain.probe_may_be_in) == (True, True)
    bench.put_in(1)
    assert (chain.probe_is_in, chain.probe_may_be_in) == (False, False)


@pytest.mark.parametrize("last_tools", [(PROBE,), (1, PROBE), (1,), ()])
def test_after_a_restart_the_probe_may_still_be_in(last_tools: tuple[int, ...]) -> None:
    """# SAFETY: LinuxCNC beginnt mit einer leeren Spindel, was auch steckt. Das erste „M3“ risse
    den Taster ab, und die Achse führe mit ihm so schnell wie ohne."""
    bench = ProbeBench.__new__(ProbeBench)
    Bench.__init__(bench, probe=ProbeSetup(PROBE, 1860.0, last_tools=frozenset(last_tools)))
    bench.machine.tool_table = (ToolEntry(), ToolEntry(1, 40.5), ToolEntry(PROBE, LENGTH))
    bench.ready().homed()
    was_the_probe = PROBE in last_tools
    assert (bench.chain.probe_is_in, bench.chain.probe_may_be_in) == (was_the_probe, True)
    jog = {"owner": "a", "axis": "x", "direction": "plus", "velocity_mm_min": 3000.0}
    bench.request("jog.start", **jog)
    speed = bench.machine.current_vel * 60.0
    # Hat sich sein Signal noch nie gezeigt, hielte ihn auch nichts an.
    assert speed == pytest.approx(120.0 if was_the_probe else 3000.0)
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
