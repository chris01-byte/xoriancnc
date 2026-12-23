"""Meilenstein-10-Tests für Antastzyklen, Ergebnisübernahme und Fehlerpfade."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from api.schemas import ApiSchemaValidator, SchemaValidationError
from config.profile import MachineProfile, load_profile
from core.commands import MachineCommandService
from core.probe import bore_center, edge_wcs_value, tool_length
from core.tool_table import ToolTableStore
from tests.fakes import FakeMachineControl, machine_state

pytestmark = pytest.mark.usefixtures("functions_unlocked")


@pytest.fixture
def profile(repository_root: Path) -> MachineProfile:
    """Das Simulatorprofil ist der verbindliche Satz expliziter Antastwerte."""
    return load_profile(repository_root / "profiles" / "sim.toml")


def test_probe_result_math_compensates_tip_and_calculates_centres() -> None:
    """Radius und Bohrungsmitte sind unabhängig von LinuxCNC prüfbar.

    Die Werkzeuglänge fehlt hier absichtlich: Ihr Vorzeichen ist falsch (B-04),
    ein Test auf den heutigen Wert würde die Korrektur in LP-11 verhindern.
    """
    assert edge_wcs_value("minus", 4.0) == 2.0
    assert edge_wcs_value("plus", 4.0) == -2.0
    assert bore_center(48.0, 52.0, 38.0, 42.0) == {"x": 50.0, "y": 40.0}


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("probe.edge", {"axis": "x", "direction": "minus", "wcs": "g54"}),
        ("probe.corner", {"x_direction": "minus", "y_direction": "plus", "wcs": "g54"}),
        ("probe.bore", {"wcs": "g54"}),
        ("probe.tool_length", {"tool": 1}),
        ("probe.apply", {"result_id": "missing"}),
        ("probe.abort", {}),
    ],
)
def test_probe_commands_have_schema_valid_requests(action: str, params: dict[str, object]) -> None:
    """Jede neue Kommando-Route bleibt vollständig durch den API-Vertrag begrenzt."""
    ApiSchemaValidator().validate_command_request(_command(action, params))


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("probe.edge", {"axis": "q", "direction": "minus", "wcs": "g54"}),
        ("probe.corner", {"x_direction": "minus", "y_direction": "bad", "wcs": "g54"}),
        ("probe.bore", {"wcs": "g60"}),
        ("probe.tool_length", {"tool": 0}),
        ("probe.apply", {}),
        ("probe.abort", {"unexpected": True}),
    ],
)
def test_probe_commands_reject_schema_failures(action: str, params: dict[str, object]) -> None:
    """Ungültige Zyklusparameter erreichen niemals den Service-Kern."""
    with pytest.raises(SchemaValidationError):
        ApiSchemaValidator().validate_command_request(_command(action, params))


def test_simulated_edge_cycle_keeps_result_separate_then_applies_wcs(
    profile: MachineProfile,
) -> None:
    """Integrationsmarker: X-minus am Simulator ergibt erst nach Bestätigung G54 X+Radius."""
    control = FakeMachineControl()
    asyncio.run(_edge_cycle_then_apply(profile, control))

    assert ("probe_contact", "edge", "x", "minus", 50.0, 120.0) in control.calls
    assert ("probe_contact", "edge", "x", "minus", 4.0, 30.0) in control.calls
    assert ("apply_probe_wcs", "g54", {"x": 46.0}) in control.calls


def test_bore_cycle_finds_centre_from_four_contacts(profile: MachineProfile) -> None:
    """Der Bohrungszyklus fährt alle vier Richtungen und bietet die Mitte getrennt an."""
    control = FakeMachineControl()
    asyncio.run(_bore_cycle(profile, control))

    contacts = [call for call in control.calls if call[0] == "probe_contact"]
    assert {(call[2], call[3]) for call in contacts} == {
        ("x", "minus"),
        ("x", "plus"),
        ("y", "minus"),
        ("y", "plus"),
    }


def test_corner_cycle_compensates_the_tip_on_both_axes(profile: MachineProfile) -> None:
    """Jede Fläche liegt in Suchrichtung einen Kugelradius hinter der Tastermitte."""
    params = {"x_direction": "minus", "y_direction": "plus", "wcs": "g54"}
    event = asyncio.run(_measure(profile, FakeMachineControl(), "probe.corner", params))

    assert event["data"]["result"] == {"x": 46.0, "y": 54.0}  # type: ignore[index]


def test_only_the_slow_second_contact_counts(profile: MachineProfile) -> None:
    """Der schnelle Kontakt findet die Kante nur, gemessen wird mit dem langsamen."""
    event = asyncio.run(_measure(profile, OverrunningControl(), "probe.edge", _edge_params()))

    assert event["data"]["result"] == {"x": 46.0}  # type: ignore[index]


def test_a_running_cycle_blocks_every_other_motion(profile: MachineProfile) -> None:
    """# SAFETY: Zwei Bewegungen dürfen sich nie überlagern."""
    control = FakeMachineControl()
    asyncio.run(_jog_during_a_cycle(profile, control))

    assert not any(call[0] == "jog_start" for call in control.calls)


def test_program_stop_also_ends_a_running_cycle(profile: MachineProfile) -> None:
    """# SAFETY: Stopp hält alles an, nicht nur Programme."""
    control = FakeMachineControl()
    asyncio.run(_stop_during_a_cycle(profile, control))

    assert ("probe_abort",) in control.calls


def test_tool_length_is_written_only_after_explicit_probe_apply(
    profile: MachineProfile, tmp_path: Path
) -> None:
    """Die Messung verändert die Werkzeugtabelle nicht, `probe.apply` dagegen atomar."""
    control = FakeMachineControl()
    store = ToolTableStore(tmp_path / "runtime")
    store.replace([_tool(1, 1)])
    asyncio.run(_tool_length_cycle_then_apply(profile, control, store))

    assert store.snapshot().by_tool(1) is not None
    assert store.snapshot().by_tool(1).length_mm == _measured_length(profile)  # type: ignore[union-attr]
    assert any(call[0] == "apply_tool_table" for call in control.calls)


def test_probe_rejects_an_already_active_signal_with_a_clear_message(
    profile: MachineProfile,
) -> None:
    """Ein eingedrückter Taster startet keinen G38-Zyklus und erklärt den Grund."""
    control = FakeMachineControl()
    control.probe_active = True
    response = asyncio.run(_execute_once(profile, control, "probe.edge", _edge_params()))

    assert response["status"] == "rejected"
    assert response["reason"] == "limit_violation"
    assert "bereits aktiv" in str(response["message"])
    assert not any(call[0] == "probe_contact" for call in control.calls)


def test_probe_no_contact_stops_without_a_second_search_or_wcs_change(
    profile: MachineProfile,
) -> None:
    """Ein fehlender Kontakt endet am Suchweg; es gibt weder Feinsuche noch Übernahme."""
    control = FakeMachineControl()
    control.probe_contacts[("x", "minus")] = None
    asyncio.run(_no_contact_cycle(profile, control))

    contacts = [call for call in control.calls if call[0] == "probe_contact"]
    assert len(contacts) == 1
    assert not any(call[0] == "apply_probe_wcs" for call in control.calls)


def test_probe_limit_stops_the_cycle_without_further_motion(profile: MachineProfile) -> None:
    """Ein Endschalter beendet den Zyklus als Limitfehler und löst keinen Suchschritt aus."""
    control = FakeMachineControl()
    control.probe_limit = True
    asyncio.run(_limit_cycle(profile, control))

    assert ("probe_abort",) in control.calls
    assert not any(call[0] == "probe_contact" for call in control.calls)


def test_probe_abort_is_always_available_and_retracts(profile: MachineProfile) -> None:
    """# SAFETY: Abort stoppt G38 und hebt auch bei aktivem Zyklus sicher ab."""
    control = FakeMachineControl(machine_state(machine_power_state="estop", homed=False))
    service = MachineCommandService(control, profile)
    try:
        response = asyncio.run(service.execute(_command("probe.abort", {}), "ui"))
    finally:
        asyncio.run(service.close())
    assert response["status"] == "accepted"

    control = FakeMachineControl()
    asyncio.run(_abort_running_edge(profile, control))
    assert ("probe_abort",) in control.calls
    assert ("probe_retract", "x", "minus", 2.0) in control.calls


def test_switching_off_does_not_wait_for_a_probe_cycle(profile: MachineProfile) -> None:
    """# SAFETY: Wer ausschaltet, erwartet Stillstand. Auch das Abheben entfällt dann (B-13)."""
    control = FakeMachineControl()
    asyncio.run(_disable_running_edge(profile, control))

    assert ("disable",) in control.calls
    assert not [call for call in control.calls if call[0] == "probe_retract"]


def test_probe_routes_are_rejected_by_the_state_machine_before_motion(
    profile: MachineProfile,
) -> None:
    """Nicht eingeschaltete oder unreferenzierte Maschine erreicht keinen G38-Adapter."""
    control = FakeMachineControl(machine_state(machine_power_state="off", homed=False))
    response = asyncio.run(_execute_once(profile, control, "probe.edge", _edge_params()))

    assert response["reason"] == "not_enabled"
    assert not any(call[0] == "probe_contact" for call in control.calls)


class OverrunningControl(FakeMachineControl):
    """Überfährt die Kante beim schnellen Antasten um 0,3 mm, wie jede echte Achse."""

    def probe_contact(
        self, kind: object, axis: str, direction: str, distance_mm: float, feed_mm_min: float
    ) -> float | None:
        contact = super().probe_contact(kind, axis, direction, distance_mm, feed_mm_min)  # type: ignore[arg-type]
        if contact is None or feed_mm_min < 100.0:
            return contact
        return contact - 0.3 if direction == "minus" else contact + 0.3


async def _measure(
    profile: MachineProfile, control: FakeMachineControl, action: str, params: dict[str, object]
) -> dict[str, object]:
    service = MachineCommandService(control, profile)
    try:
        started = await service.execute(_command(action, params), "ui")
        assert started["status"] == "accepted"
        event = await _probe_event(service)
        assert event["data"]["outcome"] == "measured"  # type: ignore[index]
        return event
    finally:
        await service.close()


async def _jog_during_a_cycle(profile: MachineProfile, control: FakeMachineControl) -> None:
    service = MachineCommandService(control, profile)
    jog = {"axis": "x", "direction": "plus", "velocity_mm_min": 500.0}
    try:
        started = await service.execute(_command("probe.edge", _edge_params()), "ui")
        assert started["status"] == "accepted"
        rejected = await service.execute(_command("jog.start", jog), "ui")
        assert rejected["reason"] == "busy"
    finally:
        await service.close()


async def _stop_during_a_cycle(profile: MachineProfile, control: FakeMachineControl) -> None:
    service = MachineCommandService(control, profile)
    try:
        started = await service.execute(_command("probe.edge", _edge_params()), "ui")
        assert started["status"] == "accepted"
        stopped = await service.execute(_command("program.stop", {}), "ui")
        assert stopped["status"] == "accepted"
        event = await _probe_event(service)
        assert event["data"]["outcome"] == "aborted"  # type: ignore[index]
    finally:
        await service.close()


async def _edge_cycle_then_apply(profile: MachineProfile, control: FakeMachineControl) -> None:
    service = MachineCommandService(control, profile)
    try:
        start = await service.execute(_command("probe.edge", _edge_params()), "ui")
        assert start["status"] == "accepted"
        assert service.snapshot()["busy"] is True
        event = await _probe_event(service)
        ApiSchemaValidator().validate_event(event)
        assert event["data"]["outcome"] == "measured"  # type: ignore[index]
        assert not any(call[0] == "apply_probe_wcs" for call in control.calls)
        result_id = event["data"]["result_id"]  # type: ignore[index]
        applied = await service.execute(_command("probe.apply", {"result_id": result_id}), "ui")
        assert applied["status"] == "accepted"
    finally:
        await service.close()


async def _bore_cycle(profile: MachineProfile, control: FakeMachineControl) -> None:
    service = MachineCommandService(control, profile)
    try:
        response = await service.execute(_command("probe.bore", {"wcs": "g54"}), "ui")
        assert response["status"] == "accepted"
        event = await _probe_event(service)
        assert event["data"]["result"] == {"x": 50.0, "y": 50.0}  # type: ignore[index]
    finally:
        await service.close()


async def _tool_length_cycle_then_apply(
    profile: MachineProfile, control: FakeMachineControl, store: ToolTableStore
) -> None:
    service = MachineCommandService(control, profile, tool_table_store=store)
    try:
        start = await service.execute(_command("probe.tool_length", {"tool": 1}), "ui")
        assert start["status"] == "accepted"
        event = await _probe_event(service)
        assert event["data"]["result"] == {"length_mm": _measured_length(profile)}  # type: ignore[index]
        assert store.snapshot().by_tool(1).length_mm == 12.5  # type: ignore[union-attr]
        result_id = event["data"]["result_id"]  # type: ignore[index]
        applied = await service.execute(_command("probe.apply", {"result_id": result_id}), "ui")
        assert applied["status"] == "accepted"
    finally:
        await service.close()


async def _no_contact_cycle(profile: MachineProfile, control: FakeMachineControl) -> None:
    service = MachineCommandService(control, profile)
    try:
        response = await service.execute(_command("probe.edge", _edge_params()), "ui")
        assert response["status"] == "accepted"
        event = await _probe_event(service)
        assert event["data"]["outcome"] == "no_contact"  # type: ignore[index]
    finally:
        await service.close()


async def _limit_cycle(profile: MachineProfile, control: FakeMachineControl) -> None:
    service = MachineCommandService(control, profile)
    try:
        response = await service.execute(_command("probe.edge", _edge_params()), "ui")
        assert response["status"] == "accepted"
        event = await _probe_event(service)
        assert event["data"]["outcome"] == "limit"  # type: ignore[index]
    finally:
        await service.close()


async def _abort_running_edge(profile: MachineProfile, control: FakeMachineControl) -> None:
    service = MachineCommandService(control, profile)
    try:
        started = await service.execute(_command("probe.edge", _edge_params()), "ui")
        assert started["status"] == "accepted"
        aborted = await service.execute(_command("probe.abort", {}), "ui")
        assert aborted["status"] == "accepted"
        event = await _probe_event(service)
        assert event["data"]["outcome"] == "aborted"  # type: ignore[index]
    finally:
        await service.close()


async def _disable_running_edge(profile: MachineProfile, control: FakeMachineControl) -> None:
    service = MachineCommandService(control, profile)
    try:
        started = await service.execute(_command("probe.edge", _edge_params()), "ui")
        assert started["status"] == "accepted"
        disabled = await service.execute(_command("machine.disable", {}), "ui")
        assert disabled["status"] == "accepted"
    finally:
        await service.close()


async def _probe_event(service: MachineCommandService) -> dict[str, object]:
    for _ in range(100):
        await asyncio.sleep(0.001)
        events = service.drain_events()
        if events:
            event = events[0]
            assert event["name"] == "probe_result"
            return event
    raise AssertionError("Probe cycle did not emit a result event.")


async def _execute_once(
    profile: MachineProfile,
    control: FakeMachineControl,
    action: str,
    params: dict[str, object],
) -> dict[str, object]:
    service = MachineCommandService(control, profile)
    try:
        return await service.execute(_command(action, params), "ui")
    finally:
        await service.close()


def _measured_length(profile: MachineProfile) -> float:
    """Ergebnis der heutigen Formel; ob sie stimmt, prüft LP-11 am nachgebildeten Taster."""
    assert profile.probe is not None and profile.probe.toolsetter is not None
    return tool_length(profile.probe.toolsetter.reference_height_mm, -80.0)


def _edge_params() -> dict[str, object]:
    return {"axis": "x", "direction": "minus", "wcs": "g54"}


def _tool(tool: int, pocket: int) -> dict[str, object]:
    return {
        "tool": tool,
        "pocket": pocket,
        "type": "end_mill",
        "length_mm": 12.5,
        "diameter_mm": 6.0,
        "comment": "Antasttest",
    }


def _command(action: str, params: dict[str, object]) -> dict[str, object]:
    return {"v": 1, "type": "command", "id": "probe-test", "action": action, "params": params}
