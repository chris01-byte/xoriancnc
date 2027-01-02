"""Was der Service aus Berührungen macht, wie lange es gilt und was daraus wird (ADR-0031).

Den Maschinenprozess spielt hier ``FakeMachineControl``. Was er dabei fährt, prüft
``test_probing.py``, und beides zusammen am echten LinuxCNC ``test_probing_live.py``.
"""

from __future__ import annotations

import asyncio
import tomllib
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from config.profile import MachineProfile, load_profile
from core.commands import MachineCommandService
from core.machine.control import Answer
from core.machine_notes import LengthReference
from core.probe_cycles import EXPIRES_AFTER_SECONDS
from core.state_machine import PROBE_ACTIONS, PROBING_ACTIONS
from core.tool_data import AbortedChange, ToolData, ToolsInUse
from core.tool_table import ToolTableStore
from core.zero_points import origin_number
from core.zeroed_with import ZeroedWith
from tests.fakes import FakeMachineControl, command_service, execute, validate_snapshot
from tests.mesa_profiles import as_toml, changed

PROBE, MILL, FACE_MILL, UNMEASURED, LONG = 99, 1, 5, 7, 8
LENGTHS = {PROBE: 89.5, MILL: 40.5, FACE_MILL: 42.5, UNMEASURED: 0.0, LONG: 107.5}
DIAMETERS = {PROBE: 4.0, MILL: 6.0, FACE_MILL: 50.0, UNMEASURED: 6.0, LONG: 6.0}
PARAMS: dict[str, dict[str, object]] = {
    "probe.edge": {"axis": "x", "direction": "plus"},
    "probe.surface": {},
    "probe.corner_outside": {"x_direction": "plus", "y_direction": "minus", "distance_mm": 15.0},
    "probe.corner_inside": {"x_direction": "plus", "y_direction": "minus"},
    "probe.bore": {},
    "probe.tool_length": {"tool": MILL},
    "probe.calibrate_length": {},
    "probe.calibrate_tip": {"diameter_mm": 30.0},
    "probe.calibrate_toolsetter": {"tool": MILL},
}
AT_THE_TOOLSETTER = ("probe.tool_length", "probe.calibrate_toolsetter")
SETTER_AT = (390.0, 290.0)


class Workplace:
    """Ein Service, in dessen Maschine ein bestimmtes Werkzeug steckt. Alles ist eingerichtet."""

    def __init__(self, root: Path, directory: Path, tool: int = PROBE, **changes: object) -> None:
        self.control = FakeMachineControl()
        self.control.measured = {"rpm_actual": 0.0, "stale": False}
        self.now = 1000.0
        profile = _profile(root, directory, changes)
        store = ToolTableStore(directory / "tools")
        store.replace([_entry(number) for number in LENGTHS])
        self.service: MachineCommandService = command_service(self.control, profile, tools=store)
        self.service._probing._clock = lambda: self.now
        self.control.tools = ToolsInUse(
            tuple(ToolData(n, length, DIAMETERS[n]) for n, length in LENGTHS.items())
        )
        self.put_in(tool)
        self.control.notes.change(
            length_reference=LengthReference(-120.0, MILL, "2026-12-31T08:00:00.000Z", (40.5,)),
            toolsetter_reference=LengthReference(
                -110.0, MILL, "2026-12-31T09:00:00.000Z", (40.5,), SETTER_AT
            ),
        )

    def put_in(self, tool: int) -> None:
        """Sag, was steckt."""
        self.control.tool_number, self.control.tool_length_mm = tool, LENGTHS.get(tool, 0.0)

    def request(self, action: str, params: Mapping[str, object] | None = None) -> dict[str, object]:
        """Schicke ein Kommando ab, ohne Angabe mit üblichen Werten."""
        return asyncio.run(execute(self.service, action, params or PARAMS.get(action, {})))

    def probe(
        self,
        action: str,
        *contacts: tuple[str, str, tuple[float, float, float]],
        failure: str | None = None,
        **params: object,
    ) -> dict[str, Any]:
        """Fahre einen Ablauf bis zum Ende. Zurück kommt sein Ergebnis."""
        answer = self.request(f"probe.{action}", {**PARAMS[f"probe.{action}"], **params})
        assert answer["status"] == "accepted", answer
        assert self.state["result"] is None and self.state["running"] == action
        self.control.ends_probing(*contacts, failure=failure)
        result = self.state["result"]
        assert result is not None and self.state["directions"] == {}
        return cast(dict[str, Any], result)

    @property
    def state(self) -> dict[str, Any]:
        """Was im Status über das Antasten steht."""
        self.service.drain_events()
        snapshot = self.service.snapshot()
        validate_snapshot(snapshot)
        return cast(dict[str, Any], snapshot["probing"])

    @property
    def sent(self) -> dict[str, Any]:
        """Was der Maschinenprozess zuletzt bekam."""
        return dict(self.control.requests[-1][1])


def _profile(root: Path, directory: Path, changes: Mapping[str, object]) -> MachineProfile:
    source = tomllib.loads((root / "profiles" / "sim.toml").read_text(encoding="utf-8"))
    path = directory / "sim.toml"
    wanted = {key.replace("__", "."): value for key, value in changes.items()}
    path.write_text(as_toml(changed(source, wanted)), encoding="utf-8")
    return load_profile(path)


def _entry(number: int, kind: str | None = None) -> dict[str, object]:
    return {
        "tool": number,
        "pocket": number,
        "type": kind or ("probe" if number == PROBE else "end_mill"),
        "length_mm": LENGTHS[number],
        "diameter_mm": DIAMETERS[number],
        "comment": "",
    }


@pytest.fixture
def place(repository_root: Path, tmp_path: Path) -> Workplace:
    return Workplace(repository_root, tmp_path)


@pytest.fixture
def at_the_setter(repository_root: Path, tmp_path: Path) -> Workplace:
    return Workplace(repository_root, tmp_path, MILL)


# ---- Jedes Kommando: Gutfall und Ablehnung -------------------------------------------------------


@pytest.mark.parametrize("action", PROBING_ACTIONS)
def test_every_cycle_reaches_the_machine_process(
    repository_root: Path, tmp_path: Path, action: str
) -> None:
    """Mit allem, was er nicht wissen kann: Vorschübe aus dem Profil, Maße aus der Tabelle."""
    is_at_the_setter = action in AT_THE_TOOLSETTER
    place = Workplace(repository_root, tmp_path, MILL if is_at_the_setter else PROBE)
    assert place.request(action)["status"] == "accepted"
    assert place.control.names == [action]
    motion = {"fast_mm_min": 600.0, "fine_mm_min": 60.0, "retract_mm": 2.0}
    assert place.sent.pop("motion") == {**motion, "search_mm": 120.0 if is_at_the_setter else 50.0}
    assert place.sent.keys() - {"motion"} == {
        "probe.edge": {"axis", "direction"},
        "probe.corner_outside": {"x_direction", "y_direction", "distance_mm", "tip_radius_mm"},
        "probe.corner_inside": {"x_direction", "y_direction"},
        "probe.tool_length": {"at", "center", "clear_mm", "lowest_mm"},
        "probe.calibrate_toolsetter": {"at", "center", "clear_mm", "lowest_mm"},
    }.get(action, set())


@pytest.mark.parametrize("action", PROBE_ACTIONS)
def test_a_cycle_needs_a_machine_that_is_ready(
    repository_root: Path, tmp_path: Path, action: str
) -> None:
    """# SAFETY: Ohne Referenz gibt es keine absolute Stelle, und in Bewegung keinen Anfang."""
    place = Workplace(repository_root, tmp_path, MILL if action in AT_THE_TOOLSETTER else PROBE)
    params = PARAMS.get(action, {"result_id": "x", "wcs": "g54"})
    place.control.homed["y"] = False
    assert place.request(action, params)["reason"] == "not_homed"
    place.control.homed["y"] = True
    for activity, reason in (("program", "busy"), ("probing", "busy"), ("off", "not_enabled")):
        place.control.activity = activity  # type: ignore[assignment]
        assert place.request(action, params)["reason"] == reason
    assert place.control.requests == []


@pytest.mark.parametrize("action", PROBING_ACTIONS)
def test_what_the_machine_process_refuses_never_was_a_cycle(
    repository_root: Path, tmp_path: Path, action: str
) -> None:
    """Etwa weil der Taster noch ausgelöst ist. Später darf daraus auch kein Ergebnis werden."""
    place = Workplace(repository_root, tmp_path, MILL if action in AT_THE_TOOLSETTER else PROBE)
    refusal = Answer("not_available", "Der Taster ist ausgelöst.", begun=False)
    place.control.answers[action] = refusal
    answer = place.request(action)
    assert (answer["reason"], answer["message"]) == ("not_available", "Der Taster ist ausgelöst.")
    assert place.state["result"] is None
    # Was danach jemand anders misst, gehört nicht dazu.
    place.control.probing["number"] = 1
    place.control.ends_probing(("z", "minus", (0.0, 0.0, -50.0)))
    assert place.state["result"] is None


def test_a_cycle_that_fails_at_its_beginning_says_why(place: Workplace) -> None:
    """Der Maschinenprozess war schon dabei. Der Grund steht auch im Ergebnis."""
    text = "Achse X hat in dieser Richtung keinen Platz zum Suchen."
    place.control.answers["probe.edge"] = Answer("not_executed", text, begun=True)
    assert place.request("probe.edge")["message"] == text
    place.control.probing["number"] = 1
    place.control.ends_probing(failure=text)
    result = place.state["result"]
    assert (result["failure"], result["spot"], result["kind"]) == (text, None, "edge")


# ---- Was dafür stimmen muss ----------------------------------------------------------------------


@pytest.mark.parametrize("action", PROBING_ACTIONS)
def test_nobody_measures_with_a_tool_that_nobody_knows(
    repository_root: Path, tmp_path: Path, action: str
) -> None:
    """# SAFETY: Mit fremder Länge läge jede Höhe daneben, mit fremder Kugel jede Kante."""
    place = Workplace(repository_root, tmp_path, MILL if action in AT_THE_TOOLSETTER else PROBE)
    place.control.tool_told = False
    assert place.request(action)["reason"] == "wrong_tool"
    place.control.tool_told = True
    place.control.aborted_change = AbortedChange((2,), place.control.tool_number)
    assert place.request(action)["reason"] == "wrong_tool"
    place.control.aborted_change = None
    place.put_in(UNMEASURED if action != "probe.calibrate_toolsetter" else 0)
    answer = place.request(action)
    assert answer["reason"] == "wrong_tool"
    assert ("T99" in str(answer["message"])) is (action not in AT_THE_TOOLSETTER)
    assert place.control.requests == []


@pytest.mark.parametrize("action", AT_THE_TOOLSETTER)
def test_the_probe_itself_never_goes_to_the_toolsetter(place: Workplace, action: str) -> None:
    """# SAFETY: Wie weit der eine nachgibt, sagt nichts über den anderen."""
    answer = place.request(action, {"tool": PROBE})
    assert answer["reason"] == "wrong_tool"
    assert "gehört nicht auf den Messtaster" in str(answer["message"])


def test_an_end_mill_under_the_number_of_the_probe_is_no_probe(place: Workplace) -> None:
    """# SAFETY: Ein Fräser gibt kein Signal. Die Achse drückte ihn in das Teil."""
    store = place.service._tool_table_store
    assert store is not None
    store.replace([_entry(PROBE, "end_mill")])
    answer = place.request("probe.edge")
    assert answer["reason"] == "not_available"
    assert "nicht als Taster" in str(answer["message"])


def test_a_height_needs_the_length_of_the_probe(place: Workplace) -> None:
    """# SAFETY: Mit 0 läge der Nullpunkt um die ganze Länge zu hoch, und niemand sähe es."""
    place.control.tools = ToolsInUse((ToolData(PROBE, 0.0, 4.0), ToolData(MILL, 40.5, 6.0)))
    assert "keine Länge" in str(place.request("probe.surface")["message"])
    # Für alles andere braucht es sie nicht, auch nicht, um sie zu messen.
    assert place.request("probe.edge")["status"] == "accepted"
    place.control.ends_probing(("x", "plus", (98.0, 0.0, 0.0)))
    assert place.request("probe.calibrate_length")["status"] == "accepted"


@pytest.mark.parametrize(
    ("section", "action", "called"),
    [("probe", "probe.edge", "Taster"), ("toolsetter", "probe.tool_length", "Messtaster")],
)
def test_a_machine_may_lack_one_of_them(
    repository_root: Path, tmp_path: Path, section: str, action: str, called: str
) -> None:
    tool = PROBE if section == "probe" else MILL
    place = Workplace(repository_root, tmp_path, tool, **{section: None})
    answer = place.request(action)
    assert answer["reason"] == "not_available"
    assert answer["message"] == f"Im Profil dieser Maschine steht kein {called}."
    assert place.service._profile.obstacle is None


def test_nothing_is_probed_while_the_spindle_runs_down(place: Workplace) -> None:
    """# SAFETY: Ausgeschaltet heißt nicht, dass sie steht."""
    place.control.measured = {"rpm_actual": 800.0, "stale": False}
    answer = place.request("probe.edge")
    assert (answer["reason"], place.control.requests) == ("busy", [])
    place.control.unreadable_fields = {"spindle"}
    assert place.request("probe.edge")["reason"] == "busy"


@pytest.mark.parametrize("action", ["probe.edge", "probe.tool_length"])
def test_without_a_measured_speed_it_waits_as_long_as_she_runs_up(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    """# SAFETY: Ohne Umrichter mit Modbus weiß niemand, ob sie steht. Gleich nach „M5“ fuhr ein
    Fräser, der sich noch drehte, auf den Messtaster (B-367)."""
    tool = MILL if action in AT_THE_TOOLSETTER else PROBE
    place = Workplace(repository_root, tmp_path, tool, spindle__spinup_s=4.0)
    place.control.measured = {"rpm_actual": None, "stale": True}
    monkeypatch.setattr("core.commands.time.monotonic", lambda: 1003.2)
    place.control.spindle_switched_at = 1002.0

    refused = place.request(action)

    assert (refused["reason"], place.control.requests) == ("busy", [])
    assert refused["message"] == (
        "Die Spindel ist gerade erst ausgeschaltet, und niemand misst, ob sie schon steht. Bitte "
        "noch 3 s warten."
    )
    # Auch in der letzten Sekunde davon noch nicht.
    place.control.spindle_switched_at = 999.3
    assert "Bitte noch 1 s warten." in str(place.request(action)["message"])
    place.control.spindle_switched_at = 999.0
    assert place.request(action)["status"] == "accepted"


@pytest.mark.parametrize(
    ("action", "params", "directions"),
    [
        ("edge", {"axis": "y", "direction": "minus"}, {"y": "minus"}),
        (
            "corner_outside",
            {"x_direction": "plus", "y_direction": "minus", "distance_mm": 10.0},
            {"x": "plus", "y": "minus"},
        ),
        (
            "corner_inside",
            {"x_direction": "minus", "y_direction": "plus"},
            {"x": "minus", "y": "plus"},
        ),
        ("bore", {}, {}),
        ("surface", {}, {}),
    ],
)
def test_the_status_says_where_it_searches(
    place: Workplace, action: str, params: dict[str, object], directions: dict[str, str]
) -> None:
    """Die Skizze zeigt auch an einem zweiten Gerät, wohin die Achsen gerade fahren."""
    assert place.state["directions"] == {}
    assert place.request(f"probe.{action}", params)["status"] == "accepted"
    assert place.state["directions"] == directions
    # Hat der Maschinenprozess noch nicht begonnen, sucht auch noch niemand.
    place.control.probing |= {"running": None, "number": 0}
    assert place.state["directions"] == {}


# ---- Am Messtaster -------------------------------------------------------------------------------


def test_a_tool_is_measured_against_the_height_of_the_toolsetter(at_the_setter: Workplace) -> None:
    """# SAFETY: Länge ist Kontakthöhe minus Bezugshöhe. Bisher kam sie mit falschem Vorzeichen
    heraus (B-05). Ohne Werkzeug endet die Suche über dem Messtaster."""
    result = at_the_setter.probe("tool_length", ("z", "minus", (390.0, 290.0, -69.75)))
    sent = at_the_setter.sent
    assert sent["at"] == sent["center"] == {"x": 390.0, "y": 290.0}
    # Halbe Tastfläche, halber Fräser und 1 cm Luft: Bis dorthin geht es im Eilgang.
    assert (sent["lowest_mm"], sent["clear_mm"]) == (-105.0, 8.0 + 3.0 + 10.0)
    assert (result["length_mm"], result["tool"], result["failure"]) == (40.25, MILL, None)
    assert (result["spot"], result["diameter_mm"], result["shift_mm"]) == (None, None, None)


@pytest.mark.parametrize(("setter_x", "stands_at"), [(390.0, 365.0), (30.0, 55.0)])
def test_a_wide_tool_is_measured_at_its_tooth(
    repository_root: Path, tmp_path: Path, setter_x: float, stands_at: float
) -> None:
    """# SAFETY: In der Mitte ist ein Planfräser hohl. Seine Länge käme zu kurz heraus."""
    place = Workplace(repository_root, tmp_path, FACE_MILL, toolsetter__x_mm=setter_x)
    reference = place.control.notes.now.toolsetter_reference
    assert reference is not None
    moved = replace(reference, at_mm=(setter_x, 290.0))
    place.control.notes.change(toolsetter_reference=moved)
    order = {"tool": FACE_MILL, "lowest_point": "edge"}
    assert place.request("probe.tool_length", order)["status"] == "accepted"
    assert place.sent["at"] == {"x": stands_at, "y": 290.0}
    assert (place.sent["center"], place.sent["clear_mm"]) == ({"x": setter_x, "y": 290.0}, 43.0)
    # Dorthin muss die Schneide zeigen, damit sie über seiner Mitte steht.
    direction = place.state["toolsetter"]["tooth_direction"]
    assert direction == ("plus" if stands_at < setter_x else "minus")
    assert place.state["directions"] == {"x": direction}


@pytest.mark.parametrize("action", ["tool_length", "calibrate_toolsetter"])
def test_for_a_wide_tool_somebody_has_to_say_where_it_is_lowest(
    repository_root: Path, tmp_path: Path, action: str
) -> None:
    """# SAFETY: Ein dicker Bohrer, ein Senker und ein V-Nutfräser haben ihre Spitze in der Mitte.
    An der Schneide gemessen kamen sie bis zu 8 mm zu kurz heraus (B-366)."""
    place = Workplace(repository_root, tmp_path, FACE_MILL)
    refused = place.request(f"probe.{action}", {"tool": FACE_MILL})
    assert (refused["reason"], place.control.requests) == ("not_available", [])
    assert "in der Mitte liegt oder außen an den Schneiden" in str(refused["message"])

    order = {"tool": FACE_MILL, "lowest_point": "center"}
    assert place.request(f"probe.{action}", order)["status"] == "accepted"
    assert place.sent["at"] == place.sent["center"] == {"x": 390.0, "y": 290.0}
    assert place.sent["clear_mm"] == 8.0 + 25.0 + 10.0
    assert place.state["directions"] == {}


def test_a_narrow_tool_always_stands_above_the_middle(at_the_setter: Workplace) -> None:
    """Dort trifft es die Tastfläche so oder so."""
    order = {"tool": MILL, "lowest_point": "edge"}
    assert at_the_setter.request("probe.tool_length", order)["status"] == "accepted"
    assert at_the_setter.sent["at"] == {"x": 390.0, "y": 290.0}
    assert at_the_setter.state["directions"] == {}


def test_a_tool_that_cannot_pass_above_the_toolsetter_never_goes_there(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Seine Bezugshöhe ist -110 mm. Ein Werkzeug mit 107,5 mm hängt auch ganz oben nur
    2,5 mm darüber, und eines mit 115 mm traf ihn von der Seite (B-365)."""
    place = Workplace(repository_root, tmp_path, LONG)
    refused = place.request("probe.tool_length", {"tool": LONG})
    assert (refused["reason"], place.control.requests) == ("not_available", [])
    assert "T8 ist laut Tabelle 107,5 mm lang" in str(refused["message"])
    place.control.tools = ToolsInUse((ToolData(LONG, 107.0, 6.0), ToolData(MILL, 40.5, 6.0)))
    assert place.request("probe.tool_length", {"tool": LONG})["status"] == "accepted"


@pytest.mark.parametrize(
    ("contact_z", "says"), [(-110.0, "eine Länge von 0 mm"), (-112.0, "eine Länge von -2 mm")]
)
def test_a_tool_shorter_than_nothing_is_none(
    at_the_setter: Workplace, contact_z: float, says: str
) -> None:
    result = at_the_setter.probe("tool_length", ("z", "minus", (390.0, 290.0, contact_z)))
    assert says in result["failure"] and result["length_mm"] is None


def test_setting_up_the_toolsetter_counts_at_once(at_the_setter: Workplace) -> None:
    result = at_the_setter.probe("calibrate_toolsetter", ("z", "minus", (390.0, 290.0, -69.2)))
    assert at_the_setter.sent["lowest_mm"] == -120.0
    assert (result["shift_mm"], result["length_mm"], result["failure"]) == (0.3, None, None)
    reference = at_the_setter.control.notes.now.toolsetter_reference
    assert reference is not None
    assert (reference.height_mm, reference.tool) == (pytest.approx(-109.7), MILL)
    assert at_the_setter.state["toolsetter"]["reference"]["tool"] == MILL
    again = at_the_setter.probe("tool_length", ("z", "minus", (390.0, 290.0, -69.2)))
    assert again["length_mm"] == 40.5


def test_only_a_measured_tool_sets_up_the_toolsetter(repository_root: Path, tmp_path: Path) -> None:
    place = Workplace(repository_root, tmp_path, UNMEASURED)
    answer = place.request("probe.calibrate_toolsetter", {"tool": UNMEASURED})
    assert (answer["reason"], place.control.requests) == ("not_available", [])
    assert "keine Länge" in str(answer["message"])


def test_a_toolsetter_without_a_height_measures_nothing(at_the_setter: Workplace) -> None:
    """# SAFETY: Auch keiner, der seither woanders steht oder dessen Werkzeug anders lang ist."""
    notes = at_the_setter.control.notes
    reference = notes.now.toolsetter_reference
    assert reference is not None
    for wrong, says in (
        (None, "noch nicht eingerichtet"),
        (replace(reference, at_mm=(380.0, 290.0)), "an einer anderen Stelle"),
        (replace(reference, fits_mm=(41.0,)), "als 41 mm in der Tabelle standen"),
    ):
        notes.change(toolsetter_reference=wrong)
        answer = at_the_setter.request("probe.tool_length")
        assert (answer["reason"], says in str(answer["message"])) == ("not_available", True), says
    assert at_the_setter.control.requests == []
    notes.change(toolsetter_reference=replace(reference, at_mm=(380.0, 290.0)))
    assert at_the_setter.state["toolsetter"]["reference"] is None


def test_a_new_cutter_under_the_same_number_keeps_the_reference(at_the_setter: Workplace) -> None:
    """Gegen die Bezugshöhe gemessen passt auch die neue Länge zu ihr."""
    result = at_the_setter.probe("tool_length", ("z", "minus", (390.0, 290.0, -72.0)))
    assert result["length_mm"] == 38.0
    at_the_setter.control.tools = ToolsInUse((ToolData(MILL, 38.0, 6.0),))
    assert at_the_setter.state["result"] is None  # Gespeichert, also erledigt.
    assert at_the_setter.request("probe.tool_length")["status"] == "accepted"
    at_the_setter.control.ends_probing(("z", "minus", (390.0, 290.0, -72.0)))
    at_the_setter.control.tools = ToolsInUse((ToolData(MILL, 45.0, 6.0),))
    answer = at_the_setter.request("probe.tool_length")
    assert "Jetzt sind es 45 mm" in str(answer["message"])


# ---- Am Teil -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("axis", "direction", "at", "edge"),
    [
        ("x", "plus", (98.0, 130.0, -45.0), 100.0),
        ("x", "minus", (222.0, 130.0, -45.0), 220.0),
        ("y", "plus", (130.0, 78.0, -45.0), 80.0),
        ("y", "minus", (130.0, 182.0, -45.0), 180.0),
    ],
)
def test_an_edge_lies_one_radius_in_front_of_the_ball(
    place: Workplace, axis: str, direction: str, at: tuple[float, float, float], edge: float
) -> None:
    result = place.probe("edge", (axis, direction, at), axis=axis, direction=direction)
    assert result["spot"] == {axis: edge}
    assert (result["tool"], result["diameter_mm"], result["length_mm"]) == (PROBE, None, None)


def test_a_surface_lies_one_length_below_the_spindle(place: Workplace) -> None:
    """# SAFETY: Ohne Radius. Mit ihm läge jede Höhe 2 mm daneben (B-04)."""
    result = place.probe("surface", ("z", "minus", (110.0, 90.0, -40.5)))
    assert result["spot"] == {"z": -130.0}


def test_a_probe_that_stands_beside_the_spindle_is_calculated_like_that(place: Workplace) -> None:
    """Der Versatz aus der Werkzeugtabelle, so wie LinuxCNC ihn rechnet."""
    place.control.tools = ToolsInUse((ToolData(PROBE, 89.5, 4.0, 0.1, -0.2),))
    edge = place.probe("edge", ("x", "plus", (98.0, 0.0, -45.0)))
    assert edge["spot"] == {"x": 99.9}
    edge = place.probe("edge", ("y", "plus", (0.0, 98.0, -45.0)), axis="y")
    assert edge["spot"] == {"y": 100.2}


@pytest.mark.parametrize("offset_mm", [0.0, 0.2, -0.2])
@pytest.mark.parametrize(
    ("beside", "says"),
    [
        ((98.0, 180.04, -45.0), None),
        ((98.0, 180.1, -45.0), "Bei der Suche in X stand der Taster schon neben der Ecke"),
        ((98.0, 182.5, -45.0), "Bei der Suche in X"),
    ],
)
def test_a_ball_that_grazes_the_corner_measures_nothing(
    place: Workplace, offset_mm: float, beside: tuple[float, float, float], says: str | None
) -> None:
    """# SAFETY: Mit ihrer Flanke trifft sie die Ecke später, bis zu 1,4 mm. Die Kante in Y fand sie
    danach trotzdem, und der Nullpunkt in X lag ohne ein Wort daneben (B-368). Ob die Kugel neben
    der Mitte der Spindel sitzt, ändert daran nichts."""
    place.control.tools = ToolsInUse((ToolData(PROBE, 89.5, 4.0, 0.0, offset_mm),))
    contacts = (("x", "plus", beside), ("y", "minus", (115.0, 182.0, -45.0)))
    result = place.probe("corner_outside", *contacts)
    assert (result["failure"] is None) is (says is None)
    assert (says or "") in (result["failure"] or "")
    assert (result["spot"] is None) is (says is not None)


def test_the_way_around_the_corner_has_to_end_beside_the_part(place: Workplace) -> None:
    """Auch die zweite Kante trifft sie mit der Seite, oder es ist keine Messung."""
    contacts = (("x", "plus", (98.0, 170.0, -45.0)), ("y", "minus", (99.0, 182.0, -45.0)))
    result = place.probe("corner_outside", *contacts)
    assert "Bei der Suche in Y" in result["failure"]


@pytest.mark.parametrize("action", ["corner_outside", "corner_inside"])
def test_a_corner_is_two_edges(place: Workplace, action: str) -> None:
    contacts = (("x", "plus", (98.0, 92.0, -45.0)), ("y", "minus", (115.0, 182.0, -45.0)))
    result = place.probe(action, *contacts)
    assert result["spot"] == {"x": 100.0, "y": 180.0}
    if action == "corner_outside":
        assert (place.sent["distance_mm"], place.sent["tip_radius_mm"]) == (15.0, 2.0)


def test_a_bore_has_a_middle_and_a_diameter(place: Workplace) -> None:
    """Die erste Sehne geht nicht durch die Mitte. Nur die zweite ist der Durchmesser."""
    contacts = (
        ("x", "plus", (202.0, 125.0, -45.0)),
        ("x", "minus", (178.0, 125.0, -45.0)),
        ("y", "plus", (190.0, 143.0, -45.0)),
        ("y", "minus", (190.0, 117.0, -45.0)),
    )
    result = place.probe("bore", *contacts)
    assert (result["spot"], result["diameter_mm"]) == ({"x": 190.0, "y": 130.0}, 30.0)


def _in_a_ring(in_x: float, in_y: float) -> tuple[tuple[str, str, tuple[float, float, float]], ...]:
    first = (("x", "plus", (200.0, 126.0, -45.0)), ("x", "minus", (180.0, 126.0, -45.0)))
    x, y = 190.0 + in_x / 2.0, 130.0 + in_y / 2.0
    return (
        *first,
        ("y", "plus", (190.0, y, -45.0)),
        ("y", "minus", (190.0, y - in_y, -45.0)),
        ("x", "plus", (x, 130.0, -45.0)),
        ("x", "minus", (x - in_x, 130.0, -45.0)),
    )


@pytest.mark.parametrize(
    ("in_x", "in_y", "diameter", "says"),
    [
        (26.03, 26.03, 3.97, None),
        (26.0, 26.04, 3.98, None),
        (26.0, 26.06, None, "in X 26 mm und in Y 26,06 mm"),
        (28.0, 28.0, None, "Stimmt der Durchmesser des Rings?"),
        (25.4, 25.4, None, "Damit wirkte die Kugel 4,6 mm groß"),
    ],
)
def test_the_ball_is_as_big_as_its_way_in_the_ring_is_shorter(
    place: Workplace, in_x: float, in_y: float, diameter: float | None, says: str | None
) -> None:
    """# SAFETY: Die Hälfte eines Fehlers steckt danach in jeder Kante. Die erste Sehne zählt nicht,
    denn sie geht nicht durch die Mitte."""
    result = place.probe("calibrate_tip", *_in_a_ring(in_x, in_y))
    assert result["diameter_mm"] == diameter
    assert (result["failure"] is None) is (says is None)
    assert (says or "") in (result["failure"] or "")
    assert result["spot"] is None


def test_the_length_of_the_probe_comes_from_the_reference_height(place: Workplace) -> None:
    """So passt sie zu allen Fräsern, die gegen dieselbe Fläche gemessen sind."""
    result = place.probe("calibrate_length", ("z", "minus", (50.0, 60.0, -30.4)))
    assert (result["length_mm"], result["spot"]) == (89.6, None)
    place.control.notes.change(length_reference=None)
    answer = place.request("probe.calibrate_length")
    assert (answer["reason"], "keine Bezugshöhe" in str(answer["message"])) == (
        "not_available",
        True,
    )
    outdated = LengthReference(-120.0, MILL, "2026-12-31T08:00:00.000Z", (30.0,))
    place.control.notes.change(length_reference=outdated)
    assert "Bitte neu merken." in str(place.request("probe.calibrate_length")["message"])


# ---- Wie lange es gilt ---------------------------------------------------------------------------

EDGE = ("x", "plus", (98.0, 130.0, -45.0))


def test_a_result_ends_after_ten_minutes(place: Workplace) -> None:
    """# SAFETY: Danach weiß niemand mehr, was inzwischen am Tisch geschah (B-56)."""
    result = place.probe("edge", EDGE)
    assert result["expires_at"] > result["measured_at"]
    place.now += EXPIRES_AFTER_SECONDS - 1.0
    assert place.state["result"] == result
    place.now += 1.0
    assert place.state["result"] is None
    assert place.control.notes.now.toolsetter_reference is not None


@pytest.mark.parametrize(
    "what", ["reference", "tool", "its twin", "length", "zero", "other zero", "failed"]
)
def test_a_result_ends_with_what_it_was_measured_with(place: Workplace, what: str) -> None:
    """# SAFETY: Neu referenziert hat dieselbe Stelle andere Koordinaten. Und wer seither selbst
    genullt hat, rechnet nicht damit, dass ein Tipp alles umwirft."""
    control = place.control
    place.probe("edge", EDGE)
    if what == "reference":
        control.homed["z"] = False
    elif what == "tool":
        place.put_in(MILL)
    elif what == "its twin":
        # Dieselben Maße, aber eine andere Nummer: Jemand hat gewechselt.
        control.tools = ToolsInUse((ToolData(PROBE, 89.5, 4.0), ToolData(98, 89.5, 4.0)))
        control.tool_number = 98
    elif what == "length":
        control.tools = ToolsInUse((ToolData(PROBE, 90.0, 4.0),))
    elif what == "zero":
        control.origin["y"] = 21.0
        control.parameters_version += 1
    elif what == "other zero":
        control._origins[5261] = 7.0
        control.parameters_version += 1
    else:
        control.fail()
        place.service.drain_events()
        assert place.service._probing.document({"probe": {}, "toolsetter": {}})["result"] is None
        return
    assert place.state["result"] is None


def test_choosing_another_system_keeps_the_result(place: Workplace) -> None:
    """Gemessen ist in der Maschine. Welches Nullpunktsystem gerade gilt, ändert daran nichts."""
    result = place.probe("edge", EDGE)
    place.control.active_wcs = "g55"
    place.control.parameters_version += 1
    assert place.state["result"] == result


def test_the_next_cycle_replaces_it(place: Workplace) -> None:
    first = place.probe("edge", EDGE)
    second = place.probe("edge", failure="Der Taster hat auf 50 mm nichts berührt.")
    assert first["result_id"] != second["result_id"]
    assert (second["failure"], second["spot"]) == (
        "Der Taster hat auf 50 mm nichts berührt.",
        None,
    )
    answer = place.request("probe.apply", {"result_id": first["result_id"], "wcs": "g54"})
    assert answer["reason"] == "not_found"


def test_a_cycle_of_somebody_else_is_no_result(place: Workplace) -> None:
    """Etwa von einem Service, der inzwischen neu gestartet ist. Was er wollte, weiß niemand."""
    place.control.probing["number"] = 3
    place.control.ends_probing(EDGE)
    assert place.state["result"] is None
    assert place.probe("edge", EDGE)["spot"] == {"x": 100.0}


def test_the_status_waits_until_the_machine_is_readable(place: Workplace) -> None:
    """Scheitert das Auswerten, gehört das Ergebnis trotzdem zu diesem Ablauf."""
    assert place.request("probe.edge")["status"] == "accepted"
    place.control.ends_probing(EDGE)
    readable = place.control.basis
    place.control.basis = lambda: 1 / 0  # type: ignore[assignment, return-value]
    assert place.state["result"] is None
    place.control.basis = readable  # type: ignore[method-assign]
    assert place.state["result"]["spot"] == {"x": 100.0}


# ---- Übernehmen ----------------------------------------------------------------------------------


def test_applying_moves_the_zero_point_to_the_measured_spot(place: Workplace) -> None:
    """# SAFETY: Dorthin, wo die Kante ist, nicht dorthin, wo die Achse nach dem Abheben steht."""
    result = place.probe("edge", EDGE)
    answer = place.request("probe.apply", {"result_id": result["result_id"], "wcs": "g54"})
    assert answer["status"] == "accepted", answer
    assert place.control.requests[-1] == ("probe.apply", {"wcs": "g54", "zero": {"x": 100.0}})
    place.control.basis()
    record = place.control.zero_history.record
    assert record is not None
    assert (record.changes[-1].cause.kind, record.changes[-1].place) == ("probe", "g54")
    # SAFETY: Er hat ihn selbst gesetzt. Fragte der nächste Start danach, läse bald niemand mehr
    # eine Frage.
    known = place.control.zero_points.look(place.control.basis().zero)
    assert known.points[origin_number(1, 0)] == 100.0
    # Übernommen heißt erledigt. Ein zweiter Tipp trifft nichts mehr.
    assert place.state["result"] is None
    again = place.request("probe.apply", {"result_id": result["result_id"], "wcs": "g54"})
    assert again["reason"] == "not_found"


def test_applying_takes_a_number_for_every_axis(place: Workplace) -> None:
    contacts = (("x", "plus", (98.0, 92.0, -45.0)), ("y", "minus", (115.0, 182.0, -45.0)))
    result = place.probe("corner_outside", *contacts)
    order = {"result_id": result["result_id"], "wcs": "g55", "position_mm": {"y": -2.5}}
    assert place.request("probe.apply", order)["status"] == "accepted"
    assert place.sent == {"wcs": "g55", "zero": {"x": 100.0, "y": 182.5}}


def test_only_what_is_measured_can_be_applied(place: Workplace) -> None:
    result = place.probe("edge", EDGE)
    order = {"result_id": result["result_id"], "wcs": "g54", "position_mm": {"z": 0.0}}
    assert place.request("probe.apply", order)["reason"] == "invalid_params"
    assert place.request("probe.apply", {"result_id": "x", "wcs": "g54"})["reason"] == "not_found"
    length = place.probe("calibrate_length", ("z", "minus", (50.0, 60.0, -30.4)))
    answer = place.request("probe.apply", {"result_id": length["result_id"], "wcs": "g54"})
    assert answer["reason"] == "not_available"
    assert "probe.apply" not in place.control.names


def test_a_rotated_system_takes_no_measured_spot(place: Workplace) -> None:
    """# SAFETY: Dort ist eine Kante quer zu X der Maschine keine quer zu X des Teils."""
    result = place.probe("edge", EDGE)
    place.control._origins[5250] = 3.0  # Die Drehung von G55.
    order = {"result_id": result["result_id"], "wcs": "g54"}
    answer = place.request("probe.apply", {**order, "wcs": "g55"})
    assert answer["reason"] == "not_found"  # Seit der Messung ist etwas anders.
    result = place.probe("edge", EDGE)
    answer = place.request("probe.apply", {"result_id": result["result_id"], "wcs": "g55"})
    assert (answer["reason"], "gedreht" in str(answer["message"])) == ("not_available", True)
    answer = place.request("probe.apply", {"result_id": result["result_id"], "wcs": "g54"})
    assert answer["status"] == "accepted"


def test_what_somebody_has_set_in_between_stays(place: Workplace) -> None:
    """# SAFETY: Verglichen wird im selben Augenblick, in dem das Kommando hinausgeht."""
    result = place.probe("edge", EDGE)
    place.control.origin["x"] = 55.0
    answer = place.request("probe.apply", {"result_id": result["result_id"], "wcs": "g54"})
    assert answer["reason"] == "not_found"
    assert "probe.apply" not in place.control.names


def test_a_probed_part_is_known_like_one_that_somebody_touched(place: Workplace) -> None:
    """Danach weiß die Startprüfung, dass dort ein Teil steht und wie hoch es ist (ADR-0030)."""
    surface = place.probe("surface", ("z", "minus", (110.0, 90.0, -40.5)))
    place.request("probe.apply", {"result_id": surface["result_id"], "wcs": "g54"})
    notes = place.control.notes.now
    (part,) = notes.places.known
    assert (part.system, part.top_mm, part.z_set_at) == (1, -130.0, (110.0, 90.0))
    assert notes.zeroed_with == (ZeroedWith(1, -130.0, PROBE, 89.5),)
    edge = place.probe("edge", ("x", "plus", (98.0, 90.0, -45.0)))
    place.request("probe.apply", {"result_id": edge["result_id"], "wcs": "g54"})
    part = place.control.notes.now.places.known[-1]
    # Neben der Kante stand die Kugel tiefer als die Oberseite. Die Höhe bleibt, wie sie war.
    assert (part.top_mm, part.edge_mm, part.flank_mm) == (-130.0, -134.5, -134.5)
    assert place.control.notes.now.zeroed_with == (ZeroedWith(1, -130.0, PROBE, 89.5),)


def test_a_taken_back_height_was_perhaps_never_a_part(place: Workplace) -> None:
    result = place.probe("surface", ("z", "minus", (110.0, 90.0, -40.5)))
    place.request("probe.apply", {"result_id": result["result_id"], "wcs": "g54"})
    place.control.basis()
    record = place.control.zero_history.record
    assert record is not None and place.control.notes.now.places.known[0].top_mm == -130.0
    answer = place.request("wcs.take_back", {"change": record.changes[-1].id})
    assert answer["status"] == "accepted", answer
    assert all(part.top_mm is None for part in place.control.notes.now.places.known)


# ---- Was sonst noch davon abhängt ----------------------------------------------------------------


def test_homing_z_by_hand_forgets_both_heights(repository_root: Path, tmp_path: Path) -> None:
    """# SAFETY: Niemand trifft dieselbe Marke zweimal genau."""
    by_hand = {"method": "manual", "at_mm": 0.0}
    place = Workplace(repository_root, tmp_path, axes__z__homing=by_hand)
    assert place.request("axis.home", {"axis": "z", "at_mark": ["z"]})["status"] == "accepted"
    notes = place.control.notes.now
    assert (notes.length_reference, notes.toolsetter_reference) == (None, None)


def test_without_probe_and_toolsetter_the_status_says_so(
    repository_root: Path, tmp_path: Path
) -> None:
    place = Workplace(repository_root, tmp_path, probe=None, toolsetter=None)
    seen = {"running": None, "probe": None, "toolsetter": None}
    assert place.service._probing.document(seen) == {**seen, "directions": {}, "result": None}


@pytest.mark.parametrize(
    ("line", "refused"),
    [
        ("M3 S9000", True),
        ("G0 X9 M4 S9000", True),
        ("T1 M6 M3 S9000", False),
        ("M61 Q1 M3 S9000", False),
        ("M5", False),
        ("S9000", False),
        ("G0 X9 (M3)", False),
    ],
)
def test_nobody_switches_the_spindle_on_with_the_probe(
    place: Workplace, line: str, refused: bool
) -> None:
    """# SAFETY: Sie risse Taster und Kabel ab."""
    answer = place.request("mdi.execute", {"line": line})
    assert (answer["status"] == "rejected") is refused
    if refused:
        assert answer["reason"] == "not_available" and "T99, der Taster" in str(answer["message"])


@pytest.mark.parametrize(
    ("known", "line", "refused"),
    [
        ("a mill", "M3 S9000", False),
        ("a mill", "T99 M6 M3 S9000", True),
        ("a mill", "M61 Q99 M3 S9000", True),
        # LinuxCNC beginnt nach jedem Neustart mit einer leeren Spindel, was auch steckt.
        ("the probe before the restart", "M3 S9000", True),
        ("a mill before the restart", "M3 S9000", False),
        # Damals stand der Taster im Profil unter einer anderen Nummer, oder noch gar nicht.
        ("a mill before the restart with another profile", "M3 S9000", True),
        ("nothing before the restart", "M3 S9000", False),
        ("a change to the probe that was stopped", "M3 S9000", True),
    ],
)
def test_the_number_of_linuxcnc_alone_does_not_tell_what_is_in(
    at_the_setter: Workplace, known: str, line: str, refused: bool
) -> None:
    """# SAFETY: Der Taster kann stecken, auch wenn LinuxCNC eine andere Nummer nennt."""
    control = at_the_setter.control
    if "restart" in known:
        control.tool_told, control.tool_number = False, 0
        last = {"the probe": PROBE, "a mill": MILL}.get(known.partition(" before the restart")[0])
        was_its_number = None if "another profile" in known else PROBE
        control.notes.change(tool_in_spindle=last, probe_tool=was_its_number)
    elif "stopped" in known:
        control.aborted_change = AbortedChange((PROBE,), MILL)
    answer = at_the_setter.request("mdi.execute", {"line": line})
    assert (answer["status"] == "rejected") is refused, answer
