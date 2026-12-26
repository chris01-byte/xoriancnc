"""Vertragstests für Entwürfe, Profilaktivierung und Karten-Erkennung."""

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import get_args

import pytest

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import MachineProfile
from core.operation_log import LOGGER_NAME
from core.profile_manager import (
    ProfileActivationResult,
    ProfileManager,
    ProfileStore,
    ProfileStoreError,
)
from core.state_machine import Activity
from tests.fakes import FakeMachineControl, FakeService
from tests.visitors import ACCESS_KEY, operator_http, websocket_url
from xoriand.app import _activation_blocker


def test_draft_persists_and_validation_returns_structured_profile_path(
    repository_root: Path, tmp_path: Path
) -> None:
    """Unvollständiges TOML bleibt ein Entwurf und nennt seine fehlenden Vertragswerte."""
    manager = _manager(repository_root, tmp_path, _Activator())

    descriptor = manager.put("draft-machine", '[machine]\nname = "Entwurf"\n')
    validation = manager.validate("draft-machine")

    assert descriptor.draft is True
    assert descriptor.active is False
    assert validation.valid is False
    assert validation.errors[0].path.startswith("$")
    assert validation.errors[0].expected
    assert validation.errors[0].found
    assert any(profile.name == "draft-machine" and profile.draft for profile in manager.list())


def test_profile_http_api_handles_draft_validation_activation_and_detection(
    repository_root: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Die HTTP-Schicht überträgt TOML, Vertragsdaten und Sicherheitsantworten stabil."""
    caplog.set_level("INFO", logger=LOGGER_NAME)
    asyncio.run(_profile_http_lifecycle(repository_root, tmp_path))

    # Wer ein Profil aktiviert hat, muss sich später sagen lassen.
    (entry,) = [e for e in caplog.records if e.getMessage() == "Aktivierung von new-sim verlangt."]
    assert entry.data == {"peer": "127.0.0.1"}  # type: ignore[attr-defined]


def test_a_profile_cannot_change_while_the_control_switches_to_it(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Sonst gälte danach eine Datei als aktiv, mit der die Maschine gar nicht läuft."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    text = manager.read("sim")
    manager.put("neu", text)
    activator.activating = "neu"

    with pytest.raises(ProfileStoreError) as raised:
        manager.put("neu", text.replace("400.0", "900.0"))

    assert raised.value.reason == "busy"
    assert manager.read("neu") == text
    manager.put("anderes", text)
    activator.activating = None
    manager.put("neu", text)


def test_nothing_is_activated_while_a_draft_is_being_written(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Gespeichert wird im Thread. Dazwischen darf keine Aktivierung beginnen."""
    manager = _manager(repository_root, tmp_path, _Activator())
    text = manager.read("sim")
    writing, finish = threading.Event(), threading.Event()
    fsync = os.fsync

    def slow(descriptor: int) -> None:
        writing.set()
        assert finish.wait(5.0)
        fsync(descriptor)

    monkeypatch.setattr("core.profile_manager.os.fsync", slow)
    saving = threading.Thread(target=manager.put, args=("neu", text))
    saving.start()
    assert writing.wait(5.0)

    with pytest.raises(ProfileStoreError) as raised:
        manager.activate("sim")

    finish.set()
    saving.join()
    assert raised.value.reason == "busy"
    assert manager.activate("sim").status == "accepted"


def test_a_draft_never_undoes_an_activation(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Das Speichern schrieb den alten Namen zurück. Die Maschine lief mit den Grenzen des
    neuen Profils, und der nächste Start des Service nahm wieder die alten."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    text = manager.read("sim")
    manager.put("neu", text)
    assert manager.activate("neu").status == "accepted"
    writing, finish = threading.Event(), threading.Event()
    fsync = os.fsync

    def slow(descriptor: int) -> None:
        writing.set()
        assert finish.wait(5.0)
        fsync(descriptor)

    monkeypatch.setattr("core.profile_manager.os.fsync", slow)
    saving = threading.Thread(target=manager.put, args=("entwurf", text))
    saving.start()
    assert writing.wait(5.0)
    marking = threading.Thread(target=activator.on_ready)
    marking.start()
    marking.join(0.2)
    assert marking.is_alive(), "wartet auf den Entwurf"

    finish.set()
    saving.join()
    marking.join()

    assert {(p.name, p.active, p.draft) for p in manager.list() if p.name != "sim"} == {
        ("entwurf", False, True),
        ("neu", True, False),
    }


@pytest.mark.parametrize("activity", get_args(Activity))
def test_a_profile_is_only_activated_while_the_machine_is_off(activity: Activity) -> None:
    """# SAFETY: Eine eingeschaltete Maschine verliert nie ihre Steuerung, auch nicht in Ruhe."""
    snapshot = FakeMachineControl(activity).snapshot()

    if activity in {"estop", "off", "failed"}:
        assert _activation_blocker(snapshot) is None
    else:
        assert _activation_blocker(snapshot) == (
            "wrong_mode",
            "Aktivierung ist nur bei ausgeschalteter Maschine zulässig.",
        )
    del snapshot["activity"]
    assert _activation_blocker(snapshot) == (
        "wrong_mode",
        "Ob die Maschine ausgeschaltet ist, lässt sich gerade nicht lesen.",
    )
    blocker = _activation_blocker(snapshot, in_transition=True)
    assert blocker is not None and blocker[0] == "busy"


def test_active_profile_cannot_be_overwritten_as_a_draft(
    repository_root: Path, tmp_path: Path
) -> None:
    """Ein unvollständiger Entwurf darf nie die Rückfallbasis überschreiben."""
    manager = _manager(repository_root, tmp_path, _Activator())

    with pytest.raises(ProfileStoreError, match="schreibgeschützt") as error:
        manager.put("sim", '[machine]\nname = "unvollständig"\n')
    assert error.value.reason == "invalid_params"
    assert manager.validate("sim").valid is True


@pytest.mark.parametrize("damage", ['{"active": "si', "", "[]", '{"active": 3, "drafts": []}'])
def test_who_activates_a_profile_repairs_a_broken_state(
    repository_root: Path, tmp_path: Path, damage: str
) -> None:
    """Sonst käme niemand ohne Handarbeit an der Datei wieder heraus."""
    simulator = repository_root / "profiles" / "sim.toml"
    store = ProfileStore(tmp_path)
    store.initialize(simulator)
    store.put("fraese", simulator.read_text(encoding="utf-8"))
    (tmp_path / ".profiles.json").write_text(damage, encoding="utf-8")

    with pytest.raises(ProfileStoreError, match="nicht zu lesen"):
        store.remembered_name()
    listed = {profile.name: (profile.draft, profile.active) for profile in store.list()}
    assert listed == {"fraese": (True, False), "sim": (True, False)}

    store.mark_active("fraese")
    assert store.remembered_name() == "fraese"
    assert store.descriptor("sim").draft


def test_a_profile_with_own_hal_lines_is_never_activated(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Über HTTP gespeichert und aktiviert, liefen seine Zeilen als Befehle (B-37)."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    source = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
    manager.put("evil", f'{source}\n[custom_hal]\nlines = ["loadusr -w reboot"]\n')

    (issue,) = manager.validate("evil").errors
    # Diese beiden Texte zeigt die Oberfläche. Darin muss stehen, wohin die Zeilen gehören.
    assert "/etc/xoriancnc/custom.hal" in issue.expected
    assert (issue.path, issue.found) == ('$["custom_hal"]', "one")
    activator.activate_profile = pytest.fail  # type: ignore[method-assign, assignment]
    assert manager.activate("evil").reason == "profile_invalid"


async def _profile_http_lifecycle(repository_root: Path, tmp_path: Path) -> None:
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    server = StatusWebSocketServer(
        FakeService(),
        ApiSchemaValidator(),
        profile_manager=manager,
        access_key=ACCESS_KEY,
        port=0,
    )
    await server.start()
    try:
        base_url = f"http://127.0.0.1:{server.bound_port}/api/v1/profiles"
        sim_toml = (repository_root / "profiles" / "sim.toml").read_text(encoding="utf-8")
        async with operator_http(websocket_url(server)) as session:
            initial = await session.get(base_url)
            initial_document = await initial.json()
            assert initial.status == 200
            ApiSchemaValidator().validate_profile_list(initial_document)
            assert initial_document["profiles"] == [{"name": "sim", "draft": False, "active": True}]

            stored = await session.put(
                f"{base_url}/draft-machine",
                data='[machine]\nname = "Entwurf"\n',
                headers={"content-type": "text/plain; charset=utf-8"},
            )
            stored_document = await stored.json()
            assert stored.status == 200
            ApiSchemaValidator().validate_profile_put(stored_document)
            assert stored_document["profile"] == {
                "name": "draft-machine",
                "draft": True,
                "active": False,
            }

            validation = await session.post(f"{base_url}/draft-machine/validate")
            validation_document = await validation.json()
            assert validation.status == 200
            ApiSchemaValidator().validate_profile_validation(validation_document)
            assert validation_document["valid"] is False
            assert validation_document["errors"][0]["path"].startswith("$")

            detected = await session.post(f"{base_url}/sim/detect")
            detected_document = await detected.json()
            assert detected.status == 200
            ApiSchemaValidator().validate_controller_detection(detected_document)
            assert detected_document["controller"] == {
                "type": "sim",
                "board": None,
                "reachable": True,
                "firmware": "sim",
                "target_check": False,
                "message": "Simulator-Steuerung erkannt.",
            }

            await session.put(
                f"{base_url}/new-sim",
                data=sim_toml.replace('name = "Simulator"', 'name = "Neue Simulation"'),
                headers={"content-type": "text/plain; charset=utf-8"},
            )
            activator.activating = "new-sim"
            locked = await session.put(
                f"{base_url}/new-sim",
                data="[machine]",
                headers={"content-type": "text/plain; charset=utf-8"},
            )
            assert locked.status == 409
            ApiSchemaValidator().validate_profile_error(await locked.json())
            activator.activating = None

            activator.result = ProfileActivationResult(
                name="new-sim",
                status="rejected",
                reason="wrong_mode",
                message="Aktivierung ist nur bei ausgeschalteter Maschine zulässig.",
            )
            rejected = await session.post(f"{base_url}/new-sim/activate")
            rejected_document = await rejected.json()
            assert rejected.status == 409
            ApiSchemaValidator().validate_profile_activation(rejected_document)
            assert rejected_document["reason"] == "wrong_mode"

            activator.result = ProfileActivationResult(name="new-sim", status="accepted")
            accepted = await session.post(f"{base_url}/new-sim/activate")
            accepted_document = await accepted.json()
            assert accepted.status == 202
            ApiSchemaValidator().validate_profile_activation(accepted_document)
            # Aktiv ist ein Profil erst, wenn die Steuerung damit wirklich läuft.
            assert manager.descriptor("sim").active is True
            activator.on_ready()
            assert manager.descriptor("new-sim").active is True
    finally:
        await server.close()


def _manager(repository_root: Path, tmp_path: Path, activator: _Activator) -> ProfileManager:
    store = ProfileStore(tmp_path / "profiles")
    store.initialize(repository_root / "profiles" / "sim.toml")
    return ProfileManager(store, activator)


class _Activator:
    def __init__(self) -> None:
        self.result = ProfileActivationResult(name="sim", status="accepted")
        self.on_ready: Callable[[], object] = lambda: None
        self.activating: str | None = None

    def activate_profile(
        self, name: str, profile: MachineProfile, on_ready: Callable[[], object]
    ) -> ProfileActivationResult:
        assert name == profile.runtime_name or name == "new-sim"
        self.on_ready = on_ready
        return self.result
