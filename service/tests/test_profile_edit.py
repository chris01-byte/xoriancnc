"""Was die Seiten unter „Konfiguration“ vom Service bekommen (ADR-0042)."""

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
from config.profile_text import Edited, ProfileTextError, edited
from core.machine_data import MachineFacts
from core.profile_manager import ProfileActivationResult, ProfileManager, ProfileStore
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
def simulator(repository_root: Path) -> str:
    return (repository_root / "profiles" / "sim.toml").read_text("utf-8")


@pytest.fixture
def manager(repository_root: Path, tmp_path: Path) -> ProfileManager:
    store = ProfileStore(tmp_path / "profiles")
    store.initialize(repository_root / "profiles" / "sim.toml")
    return ProfileManager(store, _Ready())


def _document(answer: Edited) -> dict[str, Any]:
    document = answer.as_document()
    json.dumps(document, allow_nan=False)
    ApiSchemaValidator().validate_profile_edit(document)
    return document


def _paths(answer: Edited) -> set[str]:
    return {issue.path for issue in answer.issues}


def _activate(manager: ProfileManager, name: str, confirmed: Collection[str] = ()) -> None:
    answer = manager.activate(name, manager.read(name), confirmed)
    assert answer.status == "accepted", answer.message


def test_a_whole_profile_comes_out_as_it_is(simulator: str) -> None:
    document = _document(edited(simulator, []))

    assert document["content"] == simulator
    assert document["values"]["axes"]["x"]["travel_max_mm"] == 400.0
    assert (document["unreadable"], document["errors"]) == (None, [])


def test_a_change_says_at_once_what_no_longer_fits(simulator: str) -> None:
    """Wer das Feld verlässt, soll es dort lesen und nicht erst beim Aktivieren."""
    answer = edited(simulator, [("axes.x.travel_min_mm", 500)])

    (issue,) = [issue for issue in answer.issues if issue.path == "axes.x.travel_min_mm"]
    assert "unter 400" in issue.expected
    assert answer.values["axes"]["x"]["travel_min_mm"] == 500


def test_an_empty_profile_says_what_is_missing() -> None:
    answer = edited(None, [("machine.name", "Fräse"), ("controller.type", "sim")])

    missing = _paths(answer)
    assert {"axes.x.travel_max_mm", "axes.z.travel_min_mm", "spindle.rpm_max"} <= missing
    assert "axes.z.travel_max_mm" not in missing and "machine.name" not in missing
    _document(answer)


def test_an_example_counts_as_missing(repository_root: Path, manager: ProfileManager) -> None:
    """# SAFETY: Sonst hielte jemand die Zahlen der Vorlage für die seiner Maschine."""
    template = (repository_root / "profiles" / "vorlage-mesa.toml").read_text("utf-8")

    assert {"axes.x.travel_max_mm", "axes.x.drive.steps_per_mm", "safety.estop_feedback.input"} <= (
        _paths(edited(template, []))
    )
    answer = edited(template, [("axes.x.travel_max_mm", 400)])
    assert "axes.x.travel_max_mm" not in _paths(answer)
    manager.put("fraese", answer.content)
    assert not manager.validate("fraese").valid, "Im Text stehen noch TODO."


def test_a_lone_mark_keeps_a_profile_from_being_complete(
    simulator: str, manager: ProfileManager
) -> None:
    """Die Seiten nennen dieselbe Sperre wie das Aktivieren."""
    text = f"# TODO Endschalter tauschen\n{simulator}"

    assert _paths(edited(text, [])) == {"Zeile 1"}
    manager.put("marked", text)
    assert not manager.validate("marked").valid


def test_what_is_no_toml_says_why() -> None:
    document = _document(edited("[machine\n", []))
    assert document["values"] == {} and "kein gültiges TOML" in document["unreadable"]
    with pytest.raises(ProfileTextError, match="kein gültiges TOML"):
        edited("[machine\n", [("machine.name", "x")])


def test_what_json_does_not_know_is_left_out(simulator: str) -> None:
    """Ein Browser könnte die ganze Antwort sonst nicht lesen."""
    text = simulator.replace("travel_max_mm = 400.0", "travel_max_mm = inf")
    answer = edited(text.replace('name = "Simulator"', "name = 2027-01-01"), [])

    document = _document(answer)
    assert document["values"]["machine"] == {}
    assert "travel_max_mm" not in document["values"]["axes"]["x"]
    assert document["errors"] != []
    with pytest.raises(ProfileTextError, match="zu groß"):
        edited(simulator, [("axes.x.travel_max_mm", float("inf"))])


def test_a_confirmed_warning_stays_confirmed_for_this_machine_only(
    manager: ProfileManager,
) -> None:
    """# SAFETY: Was jemand an einer Maschine in Kauf nimmt, will er an der nächsten vielleicht
    nicht."""
    wanted = mesa_profiles.changed(mesa_profiles.document(), {"axes.y.switches.max": None})
    text = mesa_profiles.as_toml(wanted)

    def confirmed(name: str, **changes: object) -> dict[str, bool]:
        places = [(path.replace("__", "."), value) for path, value in changes.items()]
        manager.put(name, edited(text, places).content)
        document = manager.validate(name).as_document()
        ApiSchemaValidator().validate_profile_validation(document)
        warnings: Any = document["warnings"]
        return {one["path"]: one["confirmed"] for one in warnings}

    assert set(confirmed("fraese").values()) == {False}
    _activate(manager, "fraese", [one.id for one in manager.validate("fraese").warnings])

    assert set(confirmed("faster", axes__x__max_velocity_mm_min=2500).values()) == {True}
    fewer = confirmed("fewer", axes__x__switches__max=None)
    assert fewer["axes.y.switches.max"] is True and fewer["axes.x.switches.max"] is False
    assert set(confirmed("other", machine__name="Andere").values()) == {False}


def test_edits_over_http(manager: ProfileManager, simulator: str) -> None:
    """Gespeichert ist danach nichts. Das tut weiter nur, wer „Speichern“ drückt."""
    validator = ApiSchemaValidator()

    async def scenario() -> None:
        server = StatusWebSocketServer(
            FakeService(), validator, profile_manager=manager, access_key=ACCESS_KEY, port=0
        )
        await server.start()
        try:
            url = f"http://127.0.0.1:{server.bound_port}/api/v1/profile-edit"
            async with operator_http(websocket_url(server)) as session:
                change = {"path": "axes.x.travel_max_mm", "value": 420}
                order: dict[str, Any] = {"v": 1, "content": simulator, "changes": [change]}
                answer = await session.post(url, json=order)
                document = await answer.json()
                assert answer.status == 200, document
                validator.validate_profile_edit(document)
                assert document["values"]["axes"]["x"]["travel_max_mm"] == 420
                assert document["errors"] == []

                empty = await session.post(url, json={**order, "content": None, "changes": []})
                assert (await empty.json())["values"]["profile_version"] == 2

                endless = json.dumps(order).replace("420", "NaN", 1)
                for body in (
                    json.dumps({**order, "changes": [{"path": "../x", "value": 1}]}),
                    json.dumps({**order, "content": "[machine"}),
                    json.dumps({"v": 1, "content": simulator}),
                    *(endless, "[]", "", "{"),
                ):
                    refused = await session.post(url, data=body)
                    problem = await refused.json()
                    validator.validate_profile_error(problem)
                    assert (refused.status, problem["reason"]) == (400, "invalid_params"), body
        finally:
            await server.close()

    asyncio.run(scenario())

    assert [one.name for one in manager.list()] == ["sim"]
