"""Vertragstests für Entwürfe, Profilaktivierung und Karten-Erkennung."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import threading
from collections.abc import Callable, Collection
from dataclasses import replace
from pathlib import Path
from typing import get_args

import pytest

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import MachineIdentity, MachineProfile
from core.machine_data import MachineFacts, facts_about, is_another_machine
from core.operation_log import LOGGER_NAME
from core.profile_manager import (
    MAX_PROFILE_BYTES,
    ProfileActivationResult,
    ProfileManager,
    ProfileStore,
    ProfileStoreError,
)
from core.state_machine import Activity
from core.stored_text import version_at
from tests import mesa_profiles
from tests.fakes import FakeMachineControl, FakeService
from tests.overwriting import replace_profile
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
    # Ohne Fassung gilt es als altes Simulatorprofil. Was fehlt, steht einzeln da.
    paths = {issue.path for issue in validation.errors}
    assert paths == {"controller", "axes", "spindle"}
    assert all(issue.expected and issue.found and issue.message for issue in validation.errors)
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
        _activate(manager, "sim")

    finish.set()
    saving.join()
    assert raised.value.reason == "busy"
    assert _activate(manager, "sim").status == "accepted"


def test_a_draft_never_undoes_an_activation(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Das Speichern schrieb den alten Namen zurück. Die Maschine lief mit den Grenzen des
    neuen Profils, und der nächste Start des Service nahm wieder die alten."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    text = manager.read("sim")
    manager.put("neu", text)
    assert _activate(manager, "neu").status == "accepted"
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


# ---- Wessen Nullpunkte und Werkzeuge danach gelten (ADR-0030) -----------------------------------


def test_the_check_says_whose_data_apply(repository_root: Path, tmp_path: Path) -> None:
    """Nach einer Kopie des Profils war die Werkzeugtabelle leer, und niemand sagte es (B-30)."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    has_tools = MachineFacts("Simulator", is_simulated=True, tools=17, systems=("g54", "g55"))
    activator.in_force = activator.already_there["Simulator"] = has_tools
    manager.put("kopie", manager.read("sim"))
    document = manager.validate("kopie").as_document()
    ApiSchemaValidator().validate_profile_validation(document)
    assert document["machine"] == {
        "name": "Simulator",
        "new": False,
        "tools": 17,
        "systems": ["g54", "g55"],
        "proofs": 0,
    }
    assert document["warnings"] == []
    # Mit einem Fehler darin beschreibt es noch keine.
    replace_profile(manager, "kopie", "[machine]")
    document = manager.validate("kopie").as_document()
    ApiSchemaValidator().validate_profile_validation(document)
    assert document["machine"] is None


def test_another_machine_begins_from_zero_only_after_a_confirmation(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Wer nur den Namen der Maschine berichtigt, stünde mit Nullpunkten auf 0 und ohne
    ein Werkzeug da."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    activator.in_force = MachineFacts("Simulator", is_simulated=True, systems=("g54",))
    text = manager.read("sim").replace('name = "Simulator"', 'name = "Simulatro"')
    manager.put("neu", text)
    (warning,) = manager.validate("neu").warnings
    assert (warning.code, warning.path) == ("new_machine", "machine.name")
    assert warning.message == (
        "Für die Maschine „Simulatro“ gibt es noch keine Nullpunkte, keine Werkzeuge und keine "
        "Nachweise. Bisher gilt „Simulator“."
    )
    document = manager.validate("neu").as_document()
    ApiSchemaValidator().validate_profile_validation(document)
    assert document["warnings"][0]["asks_for_identity"] is True  # type: ignore[index]
    answer = manager.activate("neu", text)
    assert (answer.status, answer.reason) == ("rejected", "confirmation_required")
    assert warning.message in str(answer.message)
    assert manager.activate("neu", text, [warning.id]).status == "accepted"
    assert activator.renamed == []


def test_a_former_name_needs_a_confirmation(repository_root: Path, tmp_path: Path) -> None:
    """# SAFETY: Die neue Fräse hieß wie einmal die alte und begann mit deren Nachweisen (B-432)."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    activator.in_force = MachineFacts("Fräse alt", is_simulated=True, proofs=47, folder=tmp_path)
    activator.already_there["Simulator"] = replace(activator.in_force, name="Simulator")

    (warning,) = manager.validate("sim").warnings
    assert (warning.code, warning.asks_for_identity) == ("former_name", False)
    text = manager.read("sim")
    assert manager.activate("sim", text).reason == "confirmation_required"
    assert manager.activate("sim", text, [warning.id]).status == "accepted"
    assert activator.renamed == []


def test_the_same_machine_takes_her_data_along(repository_root: Path, tmp_path: Path) -> None:
    """Ob sie es ist, weiß nur der Bediener."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    activator.in_force = MachineFacts("Simulator", is_simulated=True, proofs=12)
    text = manager.read("sim").replace('name = "Simulator"', 'name = "Fräse"')
    manager.put("neu", text)
    (warning,) = manager.validate("neu").warnings

    # SAFETY: Erst die Warnung, dann die Antwort darauf.
    assert manager.activate("neu", text, is_the_same_machine=True).status == "rejected"
    assert activator.renamed == []
    answer = manager.activate("neu", text, [warning.id], is_the_same_machine=True)
    assert (answer.status, activator.renamed) == ("accepted", ["Fräse"])
    # Wonach niemand fragt, darauf braucht es keine Antwort.
    manager.activate("sim", manager.read("sim"), is_the_same_machine=True)
    assert activator.renamed == ["Fräse"]


def test_without_her_data_the_same_machine_does_not_start(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Sie stünde bei null, und er hat gesagt, dass sie das nicht soll."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    activator.in_force = MachineFacts("Simulator", is_simulated=True, systems=("g54",))
    activator.cannot_rename = True
    text = manager.read("sim").replace('name = "Simulator"', 'name = "Fräse"')
    manager.put("neu", text)
    (warning,) = manager.validate("neu").warnings

    with pytest.raises(ProfileStoreError, match="ließen sich nicht mitnehmen"):
        manager.activate("neu", text, [warning.id], is_the_same_machine=True)

    assert activator.activated is None


def test_with_other_axes_nothing_is_lost_without_a_word(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Danach fragt der Start nach jedem Nullpunkt, und die Bezugshöhe ist weg. Wer das
    erst hinterher erfährt, hat sie schon verloren (B-299)."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    activator.in_force = MachineFacts(
        "Simulator", is_simulated=True, systems=("g54",), measured_with="other axes"
    )
    activator.already_there["Simulator"] = activator.in_force
    text = manager.read("sim")
    manager.put("neu", text)
    (warning,) = manager.validate("neu").warnings
    assert (warning.code, warning.path) == ("axes_changed", "axes")
    assert manager.activate("neu", text).reason == "confirmation_required"
    assert manager.activate("neu", text, [warning.id]).status == "accepted"


@pytest.mark.parametrize(
    ("new", "in_force"),
    [
        # Sie war schon einmal da.
        (MachineFacts("B", False, tools=1), MachineFacts("A", False, tools=1)),
        # Bisher hat niemand etwas eingerichtet.
        (MachineFacts("B", False), MachineFacts("A", False)),
        # Nach dem Simulator kommt die erste echte. Dass dort noch nichts ist, weiß er.
        (MachineFacts("B", False), MachineFacts("A", True, tools=1)),
    ],
)
def test_nobody_confirms_what_loses_nothing(new: MachineFacts, in_force: MachineFacts) -> None:
    assert is_another_machine(new, in_force) is None


def test_a_table_that_cannot_be_read_counts_as_something(tmp_path: Path) -> None:
    """# SAFETY: Dort liegen vielleicht Werkzeuge. Ohne die Warnung schiene es keine zu geben."""
    machine = MachineIdentity("A", is_simulated=False)
    assert facts_about(machine, tmp_path) == MachineFacts("A", False)
    (tmp_path / "xoriancnc.tools.json").write_text("{", encoding="utf-8")
    (tmp_path / "xoriancnc.var").write_text("5243\t-3.000000\n5220\t1.000000\n", encoding="utf-8")
    facts = facts_about(machine, tmp_path)
    assert (facts.tools, facts.systems, facts.is_new) == (None, ("g55",), False)
    assert is_another_machine(MachineFacts("B", False), facts) is not None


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


def test_a_profile_that_was_active_stays_as_it_was(repository_root: Path, tmp_path: Path) -> None:
    """# SAFETY: Wer nach einem Versuch zurück wollte und den Namen des richtigen Profils eintippte,
    überschrieb es beim Prüfen mit dem Versuch (B-218)."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    right = manager.read("sim")
    trial = f"{right}\n# Versuch\n"
    manager.put("versuch", trial)
    assert _activate(manager, "versuch").status == "accepted"
    activator.on_ready()
    assert manager.descriptor("versuch").active

    with pytest.raises(ProfileStoreError, match="„sim“ galt schon einmal") as error:
        manager.put("sim", trial)
    assert error.value.reason == "invalid_params"
    assert manager.read("sim") == right
    assert _activate(manager, "sim").status == "accepted"
    activator.on_ready()
    listed = {profile.name: (profile.draft, profile.active) for profile in manager.list()}
    assert listed == {"sim": (False, True), "versuch": (False, False)}


def test_a_new_draft_is_one_even_after_a_power_failure(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stünde nur der Text da, gälte er als altes Profil und ließe sich nie mehr ändern."""
    store = ProfileStore(tmp_path)
    store.initialize(repository_root / "profiles" / "sim.toml")
    written: list[str] = []
    replace = os.replace

    def note(source: str, target: Path) -> None:
        written.append(Path(target).name)
        replace(source, target)

    monkeypatch.setattr("core.profile_manager.os.replace", note)
    store.put("neu", "a = 1\n")
    replace_profile(store, "neu", "a = 2\n")
    assert written == [".profiles.json", "neu.toml", "neu.toml"]
    assert (store.read("neu"), store.descriptor("neu").draft) == ("a = 2\n", True)


def test_a_draft_that_cannot_be_read_can_still_be_replaced(
    repository_root: Path, tmp_path: Path
) -> None:
    """So liegt sie da, nachdem jemand sie von Hand mit einem alten Editor geändert hat."""
    store = ProfileStore(tmp_path)
    store.initialize(repository_root / "profiles" / "sim.toml")
    store.put("neu", "a = 1\n")
    (tmp_path / "neu.toml").write_bytes('name = "Fräse"\n'.encode("latin-1"))
    with pytest.raises(ProfileStoreError, match="lässt sich nicht lesen") as error:
        store.read("neu")
    assert error.value.reason == "internal_error"
    store.put("neu", "a = 2\n", version_at(tmp_path / "neu.toml"))
    assert store.read("neu") == "a = 2\n"


def test_a_draft_can_be_deleted_even_if_nobody_can_read_it(
    repository_root: Path, tmp_path: Path
) -> None:
    """Er ließ sich weder öffnen noch ersetzen. Es blieb nur ein anderer Name."""
    manager = _manager(repository_root, tmp_path, _Activator())
    manager.put("draft", "name = 'x'")
    manager.put("other", "name = 'y'")
    (tmp_path / "profiles/draft.toml").write_bytes(b"\xff\xfe")
    with pytest.raises(ProfileStoreError, match="lässt sich nicht lesen"):
        manager.read("draft")
    version = next(one.version for one in manager.list() if one.name == "draft")
    manager.delete("draft", version)
    assert [(one.name, one.draft) for one in manager.list()] == [("sim", False), ("other", True)]
    with pytest.raises(ProfileStoreError) as refused:
        manager.delete("draft")
    assert refused.value.reason == "not_found"
    # Unter dem Namen kann es wieder einen geben.
    assert manager.put("draft", "name = 'z'").draft


def test_nobody_deletes_a_profile_that_was_ever_in_force(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Zu ihm geht jemand zurück, wenn ein neues nicht taugt. Es gibt keine Kopie."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    manager.put("mine", manager.read("sim"))
    activator.activating = "mine"
    with pytest.raises(ProfileStoreError, match="wird gerade aktiviert"):
        manager.delete("mine")
    activator.activating = None
    assert _activate(manager, "mine").status == "accepted"
    activator.on_ready()
    for name in ("sim", "mine"):
        with pytest.raises(ProfileStoreError, match="Löschen lassen sich nur Entwürfe"):
            manager.delete(name)
    assert {one.name for one in manager.list()} == {"sim", "mine"}


def test_what_somebody_has_confirmed_is_kept_with_what_he_has_read(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Ändert jemand die Datei, während die Steuerung noch startet, läuft die Maschine mit
    dem Geprüften. Als bekannt gilt dann das und nicht die Datei."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    text = manager.read("sim")
    manager.put("mine", text)
    path = tmp_path / "profiles/mine.toml"
    changed = text.replace("400.0", "500.0")
    assert changed != text
    assert _activate(manager, "mine").status == "accepted"
    path.write_text(changed, encoding="utf-8")
    activator.on_ready()
    listed = [(one.name, one.active, one.changed_by_hand) for one in manager.list()]
    assert listed == [("mine", True, True), ("sim", False, False)]
    # Vergleichen lässt es sich mit dem, womit sie fährt. Sonst wäre kein Unterschied zu sehen.
    assert (manager.read("mine"), manager.read_activated("mine")) == (changed, text)
    with pytest.raises(ProfileStoreError, match="ist nicht bekannt") as refused:
        manager.read_activated("sim")
    assert refused.value.reason == "not_found"
    with pytest.raises(ProfileStoreError, match="wurde nicht gefunden"):
        manager.read_activated("fraese")


@pytest.mark.parametrize("content", [None, b"", b"\n \n", b"\xff\xfe[machine]"])
def test_without_its_file_a_profile_comes_back_as_it_was_activated(
    repository_root: Path, tmp_path: Path, content: bytes | None
) -> None:
    """Es gilt weiter, auch wenn seine Datei fehlt, leer ist oder sich nicht lesen lässt. Der Weg
    zurück führt dann über den Wortlaut, mit dem es aktiviert ist (B-318, B-322)."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    text = manager.read("sim")
    manager.put("mine", text)
    assert _activate(manager, "mine").status == "accepted"
    activator.on_ready()
    path = tmp_path / "profiles/mine.toml"
    path.unlink() if content is None else path.write_bytes(content)
    (mine, other) = [one.as_document() for one in manager.list()]
    version = None if content is None else f'"{hashlib.sha256(content).hexdigest()}"'
    assert mine == {
        "name": "mine",
        "draft": False,
        "active": True,
        # Verglichen ist damit nichts mehr.
        "changed_by_hand": False,
        "version": version,
        "file_missing": True,
    }
    assert (other["name"], other["active"], other["file_missing"]) == ("sim", False, False)
    assert manager.read_activated("mine") == text
    if content is not None:
        assert manager.descriptor("mine").as_document() == mine


@pytest.mark.parametrize("damage", ['{"active": "si', "", "[]", '{"active": 3, "drafts": []}'])
def test_who_activates_a_profile_repairs_a_broken_state(
    repository_root: Path, tmp_path: Path, damage: str
) -> None:
    """Sonst käme niemand ohne Handarbeit an der Datei wieder heraus.

    # SAFETY: Welche schon galten, weiß dann niemand mehr. Als Entwürfe ließen sie sich
    überschreiben, auch das richtige und auch noch nach dem nächsten Aktivieren (B-222).
    """
    simulator = repository_root / "profiles" / "sim.toml"
    store = ProfileStore(tmp_path)
    store.initialize(simulator)
    store.put("fraese", simulator.read_text(encoding="utf-8"))
    (tmp_path / ".profiles.json").write_text(damage, encoding="utf-8")

    with pytest.raises(ProfileStoreError, match="nicht zu lesen"):
        store.remembered_name()
    listed = {profile.name: (profile.draft, profile.active) for profile in store.list()}
    assert listed == {"fraese": (False, False), "sim": (False, False)}

    store.mark_active("fraese")
    assert store.remembered_name() == "fraese"
    store.put("neu", "a = 1\n")
    assert [profile.name for profile in store.list() if profile.draft] == ["neu"]
    for name in ("fraese", "sim"):
        with pytest.raises(ProfileStoreError, match="schreibgeschützt"):
            store.put(name, "a = 1\n")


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
    assert "/etc/xoriancnc/custom.hal" in issue.message
    assert (issue.path, issue.found) == ("custom_hal", "einer")
    activator.activate_profile = pytest.fail  # type: ignore[method-assign, assignment]
    assert _activate(manager, "evil").reason == "profile_invalid"


def test_only_what_has_been_checked_is_activated(repository_root: Path, tmp_path: Path) -> None:
    """# SAFETY: Er drückte „aktivieren“, die Platte klemmte, und in der Zwischenzeit speicherte er
    andere Schritte je Millimeter. Aktiv wurden die, die niemand aktivieren wollte (B-251)."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    checked = manager.read("sim")
    manager.put("neu", checked)
    replace_profile(manager, "neu", f"{checked}\n# danach geändert\n")

    answer = manager.activate("neu", checked)
    assert (answer.status, answer.reason) == ("rejected", "confirmation_required")
    assert "„neu“ lautet inzwischen anders" in str(answer.message)
    assert activator.activated is None
    assert manager.activate("neu", manager.read("neu")).status == "accepted"


def test_every_warning_has_to_be_confirmed(repository_root: Path, tmp_path: Path) -> None:
    """# SAFETY: Ein doppelt vergebener Eingang sieht aus wie Absicht. Erst wer jede Warnung
    bestätigt hat, bekommt eine Maschine, die damit fährt."""
    activator = _Activator()
    manager = _manager(repository_root, tmp_path, activator)
    wanted = mesa_profiles.changed(
        mesa_profiles.document(),
        {"axes.x.switches.min": mesa_profiles.opened(1), "axes.y.switches.max": None},
    )
    manager.put("fraese", mesa_profiles.as_toml(wanted))
    result = manager.validate("fraese")
    assert result.valid
    ids = [warning.id for warning in result.warnings]
    assert len(ids) == 2

    for confirmed in ((), ids[:1], ids[1:], ["alle"]):
        answer = _activate(manager, "fraese", confirmed)
        assert (answer.status, answer.reason) == ("rejected", "confirmation_required")
    assert "noch eine Warnung zu bestätigen" in str(_activate(manager, "fraese", ids[:1]).message)
    assert activator.activated is None

    assert _activate(manager, "fraese", ids).status == "accepted"
    assert activator.activated == "fraese"
    # SAFETY: Wer den Entwurf danach ändert, bestätigt die neue Angabe noch einmal.
    wanted["axes"]["x"]["switches"]["min"]["input"] = 20
    replace_profile(manager, "fraese", mesa_profiles.as_toml(wanted))
    assert _activate(manager, "fraese", ids).reason == "confirmation_required"


@pytest.mark.parametrize(
    ("answer", "matches", "text"),
    [
        ("7I76E-16", True, "Das passt."),
        ("7I76EU", True, "Das passt."),
        ("7I95T", False, "im Profil steht 7i76E"),
        (None, None, "antwortet keine Karte"),
    ],
)
def test_says_which_card_answers(
    repository_root: Path, tmp_path: Path, answer: str | None, matches: bool | None, text: str
) -> None:
    activator = _Activator()
    asked: list[str] = []

    def ask(address: str) -> str | None:
        asked.append(address)
        return answer

    manager = _manager(repository_root, tmp_path, activator, ask)
    manager.put("fraese", mesa_profiles.as_toml(mesa_profiles.document()))

    found = manager.detect("fraese")

    assert (found.board, found.card, found.matches) == ("7i76e", answer, matches)
    assert text in found.message
    assert asked == ["10.9.9.9"]
    ApiSchemaValidator().validate_controller_detection(found.as_document("fraese"))
    # SAFETY: Eine zweite Stimme am Netz nähme dem Treiber seine Antworten weg.
    activator.uses_a_card = True
    assert manager.detect("fraese").card is None
    assert asked == ["10.9.9.9"]


@pytest.mark.parametrize("address", ["", "10.9.9", "karte.local", "10.9.9.9; reboot", 5, "8.8.8.8"])
def test_asks_only_an_address_of_the_own_network(
    repository_root: Path, tmp_path: Path, address: object
) -> None:
    manager = _manager(repository_root, tmp_path, _Activator(), pytest.fail)
    wanted = mesa_profiles.changed(mesa_profiles.document(), {"controller.ip": address})
    manager.put("fraese", mesa_profiles.as_toml(wanted))
    assert "eine Adresse im eigenen Netz" in manager.detect("fraese").message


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
            sim = {
                "name": "sim",
                "draft": False,
                "active": True,
                "changed_by_hand": False,
                "version": (await session.get(f"{base_url}/sim")).headers["ETag"],
                "file_missing": False,
            }
            assert initial_document["profiles"] == [sim]
            activated = await session.get(f"{base_url}/sim/activated")
            assert (activated.status, activated.content_type) == (200, "text/plain")
            assert await activated.text() == sim_toml
            unknown = await session.get(f"{base_url}/other/activated")
            assert unknown.status == 404
            ApiSchemaValidator().validate_profile_error(await unknown.json())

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
                "changed_by_hand": False,
                "version": stored.headers["ETag"],
                "file_missing": False,
            }

            validation = await session.post(f"{base_url}/draft-machine/validate")
            validation_document = await validation.json()
            assert validation.status == 200
            ApiSchemaValidator().validate_profile_validation(validation_document)
            assert validation_document["valid"] is False
            assert "axes" in {error["path"] for error in validation_document["errors"]}
            assert validation_document["warnings"] == []
            # Was fehlt, steht in keiner Zeile. Was nicht zu lesen ist, in genau einer.
            assert {error["line"] for error in validation_document["errors"]} == {None}
            await session.put(
                f"{base_url}/broken",
                data="[machine]\nname = \n",
                headers={"content-type": "text/plain; charset=utf-8"},
            )
            broken = await (await session.post(f"{base_url}/broken/validate")).json()
            ApiSchemaValidator().validate_profile_validation(broken)
            assert [error["line"] for error in broken["errors"]] == [2]
            listed = (await (await session.get(base_url)).json())["profiles"]
            seen = {one["name"]: {"If-Match": one["version"]} for one in listed}
            for name, status in (
                ("broken", 200),
                ("throwaway", 404),
                ("sim", 400),
                ("draft-machine", 200),
            ):
                deleted = await session.delete(f"{base_url}/{name}", headers=seen.get(name))
                assert deleted.status == status, name
            ApiSchemaValidator().validate_profile_delete(await deleted.json())
            text = '[machine]\nname = "Entwurf"\n'
            assert (await session.put(f"{base_url}/draft-machine", data=text)).status == 200

            detected = await session.post(f"{base_url}/sim/detect")
            detected_document = await detected.json()
            assert detected.status == 200
            ApiSchemaValidator().validate_controller_detection(detected_document)
            assert detected_document["controller"] == {
                "type": "sim",
                "board": None,
                "card": None,
                "matches": None,
                "message": "Der Simulator braucht keine Karte.",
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
            whole = {"v": 1, "content": manager.read("new-sim"), "confirmed": []}
            for body in (
                *("", "[]", '{"v": 1}'),
                json.dumps(whole | {"confirmed": "alle"}),
                json.dumps({name: whole[name] for name in ("v", "confirmed")}),
            ):
                unclear = await session.post(f"{base_url}/new-sim/activate", data=body)
                assert unclear.status == 400, body
                document = await unclear.json()
                ApiSchemaValidator().validate_profile_error(document)
                # So fragt nur eine Seite, die noch von vor dem Update stammt (B-259).
                assert "Seite neu laden" in str(document)
            rejected = await session.post(f"{base_url}/new-sim/activate", json=whole)
            rejected_document = await rejected.json()
            assert rejected.status == 409
            ApiSchemaValidator().validate_profile_activation(rejected_document)
            assert rejected_document["reason"] == "wrong_mode"

            activator.result = ProfileActivationResult(name="new-sim", status="accepted")
            accepted = await session.post(f"{base_url}/new-sim/activate", json=whole)
            accepted_document = await accepted.json()
            assert accepted.status == 202
            ApiSchemaValidator().validate_profile_activation(accepted_document)
            # Aktiv ist ein Profil erst, wenn die Steuerung damit wirklich läuft.
            assert manager.descriptor("sim").active is True
            activator.on_ready()
            assert manager.descriptor("new-sim").active is True

            # Was sich speichern lässt, lässt sich auch aktivieren, selbst wenn in JSON jedes
            # Zeichen doppelt so lang ist (B-259).
            tabs = "\t" * (MAX_PROFILE_BYTES - len(sim_toml.encode("utf-8")) - 2)
            longest = f"{sim_toml}#{tabs}\n"
            for more in ("\n", "\n" * 1024 * 1024):
                refused = await session.put(f"{base_url}/longest", data=longest + more)
                assert refused.status == 400
                assert (await refused.json())["message"] == "Der Profiltext ist länger als 256 KiB."
            saved = await session.put(f"{base_url}/longest", data=longest)
            assert saved.status == 200, await saved.text()
            activator.result = ProfileActivationResult(name="longest", status="accepted")
            whole["content"] = longest
            accepted = await session.post(f"{base_url}/longest/activate", json=whole)
            assert accepted.status == 202, await accepted.text()

            # SAFETY: Was der Bediener bestätigt hat, muss auch über das Netz ankommen.
            wanted = mesa_profiles.changed(mesa_profiles.document(), {"axes.y.switches.max": None})
            await session.put(f"{base_url}/fraese", data=mesa_profiles.as_toml(wanted))
            checked = await (await session.post(f"{base_url}/fraese/validate")).json()
            ApiSchemaValidator().validate_profile_validation(checked)
            ids = [warning["id"] for warning in checked["warnings"]]
            assert ids != []
            order = {"v": 1, "content": manager.read("fraese"), "confirmed": []}
            unconfirmed = await session.post(f"{base_url}/fraese/activate", json=order)
            assert unconfirmed.status == 409
            assert (await unconfirmed.json())["reason"] == "confirmation_required"
            activator.result = ProfileActivationResult(name="fraese", status="accepted")
            order["confirmed"] = ids
            confirmed = await session.post(f"{base_url}/fraese/activate", json=order)
            assert confirmed.status == 202, await confirmed.text()

            # Und ob es dieselbe Maschine ist.
            activator.in_force = MachineFacts("Simulator", is_simulated=True, systems=("g54",))
            renamed = sim_toml.replace('name = "Simulator"', 'name = "Anders"')
            await session.put(f"{base_url}/anders", data=renamed)
            checked = await (await session.post(f"{base_url}/anders/validate")).json()
            order = {"v": 1, "content": renamed, "same_machine": True}
            order["confirmed"] = [warning["id"] for warning in checked["warnings"]]
            answer = await session.post(f"{base_url}/anders/activate", json=order)
            assert answer.status == 202, await answer.text()
            assert activator.renamed == ["Anders"]
    finally:
        await server.close()


def _activate(
    manager: ProfileManager, name: str, confirmed: Collection[str] = ()
) -> ProfileActivationResult:
    """Aktiviere, was gerade gespeichert ist."""
    return manager.activate(name, manager.read(name), confirmed)


def _manager(
    repository_root: Path,
    tmp_path: Path,
    activator: _Activator,
    ask_for_name: Callable[[str], str | None] = lambda _address: None,
) -> ProfileManager:
    store = ProfileStore(tmp_path / "profiles")
    store.initialize(repository_root / "profiles" / "sim.toml")
    return ProfileManager(store, activator, ask_for_name=ask_for_name)


class _Activator:
    def __init__(self) -> None:
        self.result = ProfileActivationResult(name="sim", status="accepted")
        self.on_ready: Callable[[], object] = lambda: None
        self.activating: str | None = None
        self.uses_a_card = False
        self.activated: str | None = None
        self.in_force = MachineFacts("Simulator", is_simulated=True)
        self.already_there: dict[str, MachineFacts] = {}
        """Was an Maschinen schon eingerichtet ist, nach ihrem Namen."""
        self.renamed: list[str] = []
        self.cannot_rename = False

    def refusal(self) -> None:
        """Die Maschine ist aus."""

    def machines(self, profile: MachineProfile) -> tuple[MachineFacts, MachineFacts]:
        name = profile.machine_name
        new = self.already_there.get(name, MachineFacts(name, not profile.has_card))
        return new, self.in_force

    def is_the_same_machine(self, profile: MachineProfile) -> None:
        if self.cannot_rename:
            raise OSError(28, "No space left on device")
        self.renamed.append(profile.machine_name)

    def activate_profile(
        self,
        name: str,
        profile: MachineProfile,
        on_ready: Callable[[], object],
        on_failed: Callable[[], object],
    ) -> ProfileActivationResult:
        self.activated = name
        self.on_ready = on_ready
        return self.result
