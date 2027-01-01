"""Einzelne Angaben eines Profils lesen und ändern, im Service und über HTTP (ADR-0042)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Collection
from pathlib import Path
from typing import Any

import pytest

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import MachineProfile
from core.machine_data import MachineFacts
from core.operation_log import LOGGER_NAME
from core.profile_manager import (
    ProfileActivationResult,
    ProfileContent,
    ProfileManager,
    ProfileStore,
    ProfileStoreError,
)
from tests import mesa_profiles
from tests.fakes import FakeService
from tests.visitors import ACCESS_KEY, operator_http, websocket_url


class _Ready:
    """Wechselt sofort auf jedes Profil."""

    activating: str | None = None
    uses_a_card = False

    def refusal(self) -> None:
        """Die Maschine ist aus."""

    def machines(self, profile: MachineProfile) -> tuple[MachineFacts, MachineFacts]:
        facts = MachineFacts(profile.machine_name, not profile.has_card)
        return facts, facts

    def activate_profile(
        self, name: str, _profile: MachineProfile, on_ready: Any, _on_failed: Any
    ) -> ProfileActivationResult:
        on_ready()
        return ProfileActivationResult(name, "accepted")


@pytest.fixture
def manager(repository_root: Path, tmp_path: Path) -> ProfileManager:
    store = ProfileStore(tmp_path / "profiles")
    store.initialize(repository_root / "profiles" / "sim.toml")
    return ProfileManager(store, _Ready())


def _document(content: ProfileContent) -> dict[str, Any]:
    document = content.as_document()
    ApiSchemaValidator().validate_profile_values(document)
    return document


def _paths(content: ProfileContent) -> set[str]:
    return {issue.path for issue in content.validation.errors}


def _activate(manager: ProfileManager, name: str, confirmed: Collection[str] = ()) -> None:
    answer = manager.activate(name, manager.read(name), confirmed)
    assert answer.status == "accepted", answer.message


def test_a_whole_profile_comes_out_as_it_is(manager: ProfileManager) -> None:
    content = manager.content("sim")

    document = _document(content)
    assert document["profile"]["active"] is True
    assert document["values"]["axes"]["x"]["travel_max_mm"] == 400.0
    assert document["unreadable"] is None
    assert document["validation"]["valid"] is True
    assert document["validation"] == manager.validate("sim").as_document()


def test_each_change_goes_into_a_draft_and_never_into_what_is_in_force(
    manager: ProfileManager,
) -> None:
    """# SAFETY: Womit die Maschine fährt, ändert nur, wer ein Profil aktiviert."""
    sim = manager.content("sim")
    change = [("axes.x.travel_max_mm", 420)]

    with pytest.raises(ProfileStoreError, match="schreibgeschützt"):
        manager.change("sim", "sim", sim.sha256, change)
    content = manager.change("sim-2", "sim", sim.sha256, change)

    assert content.descriptor.draft and not content.descriptor.active
    assert content.values["axes"]["x"]["travel_max_mm"] == 420  # type: ignore[index]
    assert content.validation.valid
    assert manager.content("sim").sha256 == sim.sha256
    # Und im Entwurf selbst geht es weiter.
    again = manager.change("sim-2", "sim-2", content.sha256, [("axes.y.travel_max_mm", 320)])
    axes: Any = again.values["axes"]
    assert (axes["x"]["travel_max_mm"], axes["y"]["travel_max_mm"]) == (420, 320)


def test_what_nobody_has_read_is_not_changed(manager: ProfileManager) -> None:
    """# SAFETY: Zwei Geräte am selben Entwurf. Die zweite Änderung baute auf alten Werten auf."""
    sim = manager.content("sim")
    first = manager.change("sim-2", "sim", sim.sha256, [("axes.x.travel_max_mm", 420)])
    second = manager.change("sim-2", "sim-2", first.sha256, [("axes.x.travel_min_mm", 5)])

    with pytest.raises(ProfileStoreError, match="lautet inzwischen anders") as refused:
        manager.change("sim-2", "sim-2", first.sha256, [("axes.x.travel_max_mm", 500)])

    assert refused.value.reason == "table_outdated"
    assert manager.content("sim-2").sha256 == second.sha256


@pytest.mark.parametrize("source", ["sim", None])
def test_a_new_draft_overwrites_nothing(manager: ProfileManager, source: str | None) -> None:
    sim = manager.content("sim")
    manager.change("mine", "sim", sim.sha256, [("machine.name", "Meine")])
    before = manager.read("mine")

    with pytest.raises(ProfileStoreError, match="gibt es schon"):
        manager.change("mine", source, source and sim.sha256, [("machine.name", "Andere")])

    assert manager.read("mine") == before


def test_an_empty_profile_says_what_is_missing(manager: ProfileManager) -> None:
    content = manager.change(
        "fraese", None, None, [("machine.name", "Fräse"), ("controller.type", "sim")]
    )

    assert not content.validation.valid
    missing = _paths(content)
    assert {"axes.x.travel_max_mm", "axes.z.travel_min_mm", "spindle.rpm_max"} <= missing
    assert "axes.z.travel_max_mm" not in missing and "machine.name" not in missing


def test_an_example_counts_as_missing(manager: ProfileManager, repository_root: Path) -> None:
    """# SAFETY: Sonst hielte jemand die Zahlen der Vorlage für die seiner Maschine."""
    template = (repository_root / "profiles" / "vorlage-mesa.toml").read_text("utf-8")
    manager.put("fraese", template)

    content = manager.content("fraese")

    assert {"axes.x.travel_max_mm", "axes.x.drive.steps_per_mm", "safety.estop_feedback.input"} <= (
        _paths(content)
    )
    changed = manager.change("fraese", "fraese", content.sha256, [("axes.x.travel_max_mm", 400)])
    assert "axes.x.travel_max_mm" not in _paths(changed)
    assert not manager.validate("fraese").valid, "Im Text stehen noch TODO."


def test_a_lone_mark_keeps_a_profile_from_starting(manager: ProfileManager) -> None:
    """Die Seiten nennen dieselbe Sperre wie das Aktivieren."""
    text = manager.read("sim")
    manager.put("marked", f"# TODO Endschalter tauschen\n{text}")

    content = manager.content("marked")

    assert [issue.path for issue in content.validation.errors] == ["Zeile 1"]
    assert not manager.validate("marked").valid


def test_what_is_no_toml_says_why(manager: ProfileManager) -> None:
    manager.put("broken", "[machine\n")

    content = manager.content("broken")

    document = _document(content)
    assert document["values"] == {} and "kein gültiges TOML" in document["unreadable"]
    assert document["validation"]["valid"] is False
    with pytest.raises(ProfileStoreError, match="kein gültiges TOML") as refused:
        manager.change("broken", "broken", content.sha256, [("machine.name", "x")])
    assert refused.value.reason == "invalid_params"


def test_what_json_does_not_know_is_left_out(manager: ProfileManager) -> None:
    """Ein Browser könnte die ganze Antwort sonst nicht lesen."""
    text = manager.read("sim").replace("travel_max_mm = 400.0", "travel_max_mm = inf")
    manager.put("strange", text.replace('name = "Simulator"', "name = 2027-01-01"))

    content = manager.content("strange")

    document = _document(content)
    json.dumps(document, allow_nan=False)
    assert document["values"]["machine"] == {}
    assert "travel_max_mm" not in document["values"]["axes"]["x"]
    assert document["validation"]["valid"] is False
    with pytest.raises(ProfileStoreError, match="zu groß"):
        sim = manager.content("sim").sha256
        manager.change("huge", "sim", sim, [("axes.x.travel_max_mm", float("inf"))])


def test_a_confirmed_warning_stays_confirmed_for_this_machine_only(
    manager: ProfileManager,
) -> None:
    """# SAFETY: Was jemand an einer Maschine in Kauf nimmt, will er an der nächsten vielleicht
    nicht."""
    wanted = mesa_profiles.changed(mesa_profiles.document(), {"axes.y.switches.max": None})
    manager.put("fraese", mesa_profiles.as_toml(wanted))
    first = manager.content("fraese")
    assert {one["confirmed"] for one in _document(first)["validation"]["warnings"]} == {False}
    _activate(manager, "fraese", [one.id for one in first.validation.warnings])

    faster = manager.change(
        "fraese-2", "fraese", first.sha256, [("axes.x.max_velocity_mm_min", 2500)]
    )
    assert {one["confirmed"] for one in _document(faster)["validation"]["warnings"]} == {True}
    fewer = manager.change("fraese-3", "fraese", first.sha256, [("axes.x.switches.max", None)])
    states = {one["path"]: one["confirmed"] for one in _document(fewer)["validation"]["warnings"]}
    assert states["axes.y.switches.max"] is True and states["axes.x.switches.max"] is False
    other = manager.change("other", "fraese", first.sha256, [("machine.name", "Andere")])
    assert {one["confirmed"] for one in _document(other)["validation"]["warnings"]} == {False}


def test_values_over_http(manager: ProfileManager, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger=LOGGER_NAME)
    validator = ApiSchemaValidator()

    async def scenario() -> None:
        server = StatusWebSocketServer(
            FakeService(), validator, profile_manager=manager, access_key=ACCESS_KEY, port=0
        )
        await server.start()
        try:
            base = f"http://127.0.0.1:{server.bound_port}/api/v1/profiles"
            async with operator_http(websocket_url(server)) as session:
                answer = await session.get(f"{base}/sim/values")
                sim = await answer.json()
                assert answer.status == 200
                validator.validate_profile_values(sim)

                order = {
                    "v": 1,
                    "from": "sim",
                    "based_on": sim["sha256"],
                    "changes": [
                        {"path": f"axes.{axis}.{end}", "value": value}
                        for axis, end, value in (
                            ("x", "travel_max_mm", 420),
                            ("y", "travel_max_mm", 320),
                            ("z", "travel_min_mm", -130),
                            ("x", "max_velocity_mm_min", 2500),
                            ("y", "max_velocity_mm_min", 2500),
                            ("z", "max_velocity_mm_min", 1200),
                        )
                    ],
                }
                changed = await session.post(f"{base}/sim-2/values", json=order)
                document = await changed.json()
                assert changed.status == 200, document
                validator.validate_profile_values(document)
                assert document["profile"] == {
                    "name": "sim-2",
                    "draft": True,
                    "active": False,
                    "changed_by_hand": False,
                    "file_missing": False,
                }

                for body, status, reason in (
                    ({**order, "from": "sim-2"}, 409, "table_outdated"),
                    (order, 400, "invalid_params"),
                    ({**order, "changes": []}, 400, "invalid_params"),
                    (
                        {**order, "changes": [{"path": "../x", "value": 1}]},
                        400,
                        "invalid_params",
                    ),
                    ({**order, "from": "missing"}, 404, "not_found"),
                ):
                    name = "new" if body is not order and body["from"] != "sim-2" else "sim-2"
                    refused = await session.post(f"{base}/{name}/values", json=body)
                    problem = await refused.json()
                    validator.validate_profile_error(problem)
                    assert (refused.status, problem["reason"]) == (status, reason), body
                endless = json.dumps(order).replace("2500", "NaN", 1)
                assert (await session.post(f"{base}/new/values", data=endless)).status == 400
                assert (await session.get(f"{base}/missing/values")).status == 404
        finally:
            await server.close()

    asyncio.run(scenario())

    assert {one.name for one in manager.list()} == {"sim", "sim-2"}
    assert [entry.getMessage() for entry in caplog.records if "Entwurf" in entry.getMessage()] == [
        "Entwurf sim-2 geändert: axes.x.travel_max_mm, axes.y.travel_max_mm, "
        "axes.z.travel_min_mm, axes.x.max_velocity_mm_min, axes.y.max_velocity_mm_min "
        "und 1 weitere."
    ]
