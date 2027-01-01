"""Optionale End-to-End-Prüfung gegen einen installierten LinuxCNC-Simulator."""

from __future__ import annotations

import asyncio
import json
import os
import signal
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest
from websockets.asyncio.client import ClientConnection

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import MachineProfile, load_profile
from core.commands import MachineCommandService
from core.machine.supervision import running_instances
from core.preview.service import PreviewService
from core.profile_manager import ProfileManager, ProfileStore
from core.program_store import ProgramStore
from core.simulator import SimulatorRuntime, linuxcnc_available
from core.tool_table import ToolTableStore
from tests.hal.rig import LONG_PROGRAM
from tests.visitors import ACCESS_KEY, operator, operator_http, websocket_url
from xoriand.app import RuntimeSupervisor


@pytest.mark.linuxcnc
@pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed")
def test_linuxcnc_milestone_2_command_sequence(repository_root: Path, tmp_path: Path) -> None:
    """Simulator: einschalten, referenzieren, 10 mm joggen und mit MDI nach X25 fahren."""
    asyncio.run(_run_command_sequence(repository_root, tmp_path))


@pytest.mark.linuxcnc
@pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed")
def test_linuxcnc_milestone_4_program_lifecycle(repository_root: Path, tmp_path: Path) -> None:
    """Simulator: Programm laden, starten, pausieren, fortsetzen und Ende, zweimal nacheinander."""
    asyncio.run(_run_program_lifecycle(repository_root, tmp_path))


@pytest.mark.linuxcnc
@pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed")
def test_linuxcnc_milestone_5_two_tool_program(repository_root: Path, tmp_path: Path) -> None:
    """Simulator: zwei M6-Anforderungen werden bestätigt, danach endet das Programm regulär."""
    asyncio.run(_run_two_tool_program(repository_root, tmp_path))


@pytest.mark.linuxcnc
@pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed")
def test_linuxcnc_nothing_is_lost_while_nobody_is_connected(
    repository_root: Path, tmp_path: Path
) -> None:
    """Abnahme zu B-33 und B-42: Meldungen, offener Wechsel und Programmende warten auf das nächste
    Gerät."""
    asyncio.run(_run_without_a_listener(repository_root, tmp_path))


@pytest.mark.linuxcnc
@pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed")
def test_linuxcnc_milestone_9_profile_activation_restarts_the_control(
    repository_root: Path, tmp_path: Path
) -> None:
    """Simulator: Profil aktivieren startet LinuxCNC neu, der Service antwortet durchgehend."""
    asyncio.run(_run_profile_activation_restart(repository_root, tmp_path))


@pytest.mark.linuxcnc
@pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed")
def test_linuxcnc_failure_is_visible_within_a_second_and_restartable(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Abnahme zu B-09: Ausfall im Programmlauf sehen, nichts vortäuschen, neu starten."""
    asyncio.run(_run_failure_and_restart(repository_root, tmp_path))


class _Service(MachineCommandService):
    """Der Kommandodienst ohne die Aufsicht, die im Betrieb die Steuerung beendet."""

    def __init__(
        self,
        runtime: SimulatorRuntime,
        profile: MachineProfile,
        directory: Path,
        tools: ToolTableStore | None = None,
    ) -> None:
        self.stored = ProgramStore(directory / "programs")
        self._runtime = runtime
        self._previews = PreviewService()
        super().__init__(runtime, profile, self.stored, self._previews, tools)

    @property
    def measured_at(self) -> float:
        """Auch das nennt im Betrieb die Aufsicht."""
        return self._runtime.measured_at

    async def close(self) -> None:
        """Den Lauf beendet hier der Test."""
        await self._previews.close()


async def _run_command_sequence(repository_root: Path, tmp_path: Path) -> None:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path / "runtime")
    commands = _Service(runtime, profile, tmp_path)
    # Wie im Betrieb: Erst der Command-Service macht aus dem Rohstatus einen vertragsgemäßen.
    server = StatusWebSocketServer(
        commands,
        ApiSchemaValidator(),
        command_handler=commands,
        access_key=ACCESS_KEY,
        port=0,
        rate_hz=10.0,
    )
    runtime.start()
    try:
        await server.start()
        async with operator(websocket_url(server)) as websocket:
            state = await _receive_status(websocket, {})
            await _send_accepted(websocket, state, "enable", "machine.enable", {})

            await _send_accepted(websocket, state, "home", "axis.home", {"axis": "all"})
            state = await _wait_for_state(
                websocket,
                state,
                lambda status: status["activity"] == "idle" and _homed(status),
                timeout_seconds=30.0,
            )

            before_x = _machine_x(state)
            await _send_accepted(
                websocket,
                state,
                "jog",
                "jog.increment",
                {"axis": "x", "direction": "plus", "distance_mm": 10.0, "velocity_mm_min": 500.0},
            )
            # Erst am Ziel und im Leerlauf ist das nächste Kommando überhaupt zulässig.
            state = await _wait_for_state(
                websocket,
                state,
                lambda status: (
                    abs(_machine_x(status) - before_x - 10.0) < 0.001
                    and status["activity"] == "idle"
                ),
            )

            # SAFETY: Ein Schritt nach minus muss auch nach minus führen (B-66).
            await _send_accepted(
                websocket,
                state,
                "jog-back",
                "jog.increment",
                {"axis": "x", "direction": "minus", "distance_mm": 4.0, "velocity_mm_min": 500.0},
            )
            state = await _wait_for_state(
                websocket,
                state,
                lambda status: (
                    abs(_machine_x(status) - before_x - 6.0) < 0.001
                    and status["activity"] == "idle"
                ),
            )

            # Ein anderes Ziel als das des Jogs, sonst bliebe eine verschluckte Zeile unbemerkt.
            await _send_accepted(websocket, state, "mdi", "mdi.execute", {"line": "G0 X25"})
            await _wait_for_state(
                websocket,
                state,
                lambda status: (
                    abs(_machine_x(status) - 25.0) < 0.1 and status["activity"] == "idle"
                ),
            )

            # Danach stand früher die Anzeige still, und die Achse fuhr unbemerkt weiter (B-10).
            await _send_accepted(websocket, state, "wcs", "mdi.execute", {"line": "G59.1"})
            await _wait_for_state(
                websocket,
                state,
                lambda s: s["active_wcs"] == "g59.1" and s["activity"] == "idle",
            )
            await _send_accepted(websocket, state, "on", "mdi.execute", {"line": "G53 G0 X30"})
            await _wait_for_state(websocket, state, lambda s: abs(_machine_x(s) - 30.0) < 0.1)
    finally:
        await server.close()
        runtime.stop()


async def _run_program_lifecycle(repository_root: Path, tmp_path: Path) -> None:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path / "runtime")
    commands = _Service(runtime, profile, tmp_path)
    commands.stored.put("lifecycle.ngc", _PROGRAM_WITH_DWELL)
    server = StatusWebSocketServer(
        commands,
        ApiSchemaValidator(),
        command_handler=commands,
        program_store=commands.stored,
        access_key=ACCESS_KEY,
        port=0,
        rate_hz=10.0,
        event_poll_interval_seconds=0.05,
    )
    runtime.start()
    try:
        await server.start()
        async with operator(websocket_url(server)) as websocket:
            state = await _receive_status(websocket, {})
            await _send_accepted(websocket, state, "enable", "machine.enable", {})
            await _send_accepted(websocket, state, "home", "axis.home", {"axis": "all"})
            state = await _wait_for_state(
                websocket,
                state,
                lambda status: status["activity"] == "idle" and _homed(status),
                timeout_seconds=30.0,
            )

            await _send_accepted(
                websocket,
                state,
                "load",
                "program.load",
                {"name": "lifecycle.ngc"},
            )
            state = await _wait_for_state(
                websocket,
                state,
                lambda status: _program_state(status) == "loaded",
            )
            # Zweimal nacheinander: Nach dem ersten Lauf war früher alles gesperrt (B-25).
            for run in ("first", "second"):
                await _check_and_start(websocket, state)
                await _wait_for_state(websocket, state, lambda s: s["activity"] == "program")
                await _send_accepted(websocket, state, f"pause-{run}", "program.pause", {})
                await _wait_for_state(websocket, state, lambda s: s["activity"] == "program_paused")
                assert _program_state(state) == "active"
                await _send_accepted(websocket, state, f"resume-{run}", "program.resume", {})
                await _wait_for_state(websocket, state, lambda s: s["activity"] == "program")

                ended = await _wait_for_event(
                    websocket, "program_ended", timeout_seconds=20.0, state=state
                )
                assert ended["data"] == {
                    "program": "lifecycle.ngc",
                    "outcome": "finished",
                    "line": 8,
                    "total_lines": len(_PROGRAM_WITH_DWELL.splitlines()),
                }
                await _wait_for_state(websocket, state, lambda s: s["activity"] == "idle")
                assert _program_state(state) == "finished"
                assert _machine_x(state) == pytest.approx(30.0, abs=0.001)
    finally:
        await server.close()
        runtime.stop()


async def _run_two_tool_program(repository_root: Path, tmp_path: Path) -> None:
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    runtime_directory = tmp_path / "runtime"
    tool_store = ToolTableStore(runtime_directory)
    tool_store.replace(
        [
            _tool(1, 1, "end_mill", 20.0, 6.0, "Schaftfräser 6 mm"),
            _tool(2, 2, "drill", 30.0, 4.0, "Bohrer 4 mm"),
        ]
    )
    runtime = SimulatorRuntime(
        profile,
        runtime_directory=runtime_directory,
        tool_table_store=tool_store,
    )
    commands = _Service(runtime, profile, tmp_path, tool_store)
    commands.stored.put("two-tools.ngc", _TWO_TOOL_PROGRAM)
    server = StatusWebSocketServer(
        commands,
        ApiSchemaValidator(),
        command_handler=commands,
        program_store=commands.stored,
        access_key=ACCESS_KEY,
        port=0,
        rate_hz=10.0,
        event_poll_interval_seconds=0.05,
    )
    runtime.start()
    try:
        await server.start()
        async with operator(websocket_url(server)) as websocket:
            state = await _receive_status(websocket, {})
            await _send_accepted(websocket, state, "enable", "machine.enable", {})
            await _send_accepted(websocket, state, "home", "axis.home", {"axis": "all"})
            state = await _wait_for_state(
                websocket,
                state,
                lambda status: status["activity"] == "idle" and _homed(status),
                timeout_seconds=30.0,
            )
            await _send_accepted(
                websocket, state, "load", "program.load", {"name": "two-tools.ngc"}
            )
            await _check_and_start(websocket, state)

            for tool in (1, 2):
                await _wait_for_state(websocket, state, lambda s, n=tool: _requested(s) == [n])
                await _confirm(websocket, state)
            ended = await _wait_for_event(websocket, "program_ended", timeout_seconds=20.0)
            assert ended["data"]["outcome"] == "finished"  # type: ignore[index]
    finally:
        await server.close()
        runtime.stop()


async def _run_without_a_listener(repository_root: Path, tmp_path: Path) -> None:
    tools = ToolTableStore(tmp_path / "runtime" / "sim")
    tools.replace([_tool(1, 1, "end_mill", 20.0, 6.0, "")])
    supervisor, server, program_store = _supervised_server(repository_root, tmp_path)
    notes = [f"Zeile {number}" for number in range(20)]
    program_store.put(
        "talkative.ngc", "\n".join([*(f"(MSG, {note})" for note in notes), "T1 M6", "M2", ""])
    )
    try:
        await server.start()
        supervisor.start()
        url = f"ws://127.0.0.1:{server.bound_port}/ws"
        async with operator(url) as websocket:
            state = await _wait_for_state(
                websocket, {}, lambda status: _control(status) == "connected", timeout_seconds=25.0
            )
            await _send_accepted(websocket, state, "enable", "machine.enable", {})
            await _send_accepted(websocket, state, "home", "axis.home", {"axis": "all"})
            await _wait_for_state(
                websocket,
                state,
                lambda status: status["activity"] == "idle" and _homed(status),
                timeout_seconds=30.0,
            )
            await _send_accepted(
                websocket, state, "load", "program.load", {"name": "talkative.ngc"}
            )
            await _check_and_start(websocket, state)
        await asyncio.sleep(2.0)

        async with operator(url) as websocket:
            state = await _receive_status(websocket, {})
            assert (state["activity"], _requested(state)) == ("tool_change", [1])
            messages = [
                await _wait_for_event(websocket, "message", timeout_seconds=2.0) for _ in range(21)
            ]
            assert [message["message"] for message in messages] == [
                *notes,
                "LinuxCNC wartet auf Werkzeug T1.",
            ]
            assert {message["sender"] for message in messages[:-1]} == {"linuxcnc"}
            await _confirm(websocket, state)
        await asyncio.sleep(1.0)

        async with operator(url) as websocket:
            ended = await _wait_for_event(websocket, "program_ended", timeout_seconds=2.0)
            assert ended["data"]["outcome"] == "finished"  # type: ignore[index]
            assert ended["number"] == 22
    finally:
        await server.close()


def _supervised_server(
    repository_root: Path, tmp_path: Path
) -> tuple[RuntimeSupervisor, StatusWebSocketServer, ProgramStore]:
    """Baue den Service so zusammen, wie ``xoriand`` es tut."""
    profile_store = ProfileStore(tmp_path / "profiles")
    profile_store.initialize(repository_root / "profiles" / "sim.toml")
    program_store = ProgramStore(tmp_path / "programs")
    supervisor = RuntimeSupervisor(
        load_profile(repository_root / "profiles" / "sim.toml"),
        runtime_directory=tmp_path / "runtime",
        program_store=program_store,
        preview_service=PreviewService(),
    )
    server = StatusWebSocketServer(
        supervisor,
        ApiSchemaValidator(),
        command_handler=supervisor,
        program_store=program_store,
        program_service=supervisor,
        profile_manager=ProfileManager(profile_store, supervisor),
        access_key=ACCESS_KEY,
        port=0,
        rate_hz=10.0,
    )
    return supervisor, server, program_store


async def _run_failure_and_restart(repository_root: Path, tmp_path: Path) -> None:
    tools = ToolTableStore(tmp_path / "runtime" / "sim")
    tools.replace([_tool(1, 1, "end_mill", 20.0, 6.0, "")])
    supervisor, server, program_store = _supervised_server(repository_root, tmp_path)
    program_store.put("long.ngc", LONG_PROGRAM)
    program_store.put("tools.ngc", "G21 G90\nT1 M6\nG43 H1\nG0 X10 Y10 Z-20\nM2\n")
    try:
        await server.start()
        supervisor.start()
        base = f"127.0.0.1:{server.bound_port}"
        async with (
            operator_http(f"ws://{base}/ws") as session,
            operator(f"ws://{base}/ws") as websocket,
        ):
            state = await _wait_for_state(
                websocket, {}, lambda status: _control(status) == "connected", timeout_seconds=25.0
            )
            # Eine Vorschau brauchte früher das laufende LinuxCNC und stürzte ohne es ab.
            preview = f"http://{base}/api/v1/programs/tools.ngc/preview"
            assert (await session.get(preview)).status == 200
            await _send_accepted(websocket, state, "enable", "machine.enable", {})
            await _send_accepted(websocket, state, "home", "axis.home", {"axis": "all"})
            await _wait_for_state(
                websocket,
                state,
                lambda status: status["activity"] == "idle" and _homed(status),
                timeout_seconds=30.0,
            )
            await _send_accepted(websocket, state, "load", "program.load", {"name": "long.ngc"})
            loaded = f"http://{base}/api/v1/loaded-program"
            assert await (await session.get(loaded)).text() == LONG_PROGRAM
            document = await (await session.get(f"{loaded}/preview")).json()
            ApiSchemaValidator().validate_preview(document)
            await _check_and_start(websocket, state)
            await _wait_for_state(websocket, state, lambda s: _machine_x(s) > 30.0)
            position = state["program"]["path_index"]  # type: ignore[index]
            assert document["paths"][position]["motion"] == "feed"

            (milltask,) = running_instances()
            died = asyncio.get_running_loop().time()
            os.kill(milltask, signal.SIGKILL)
            interrupted = await _wait_for_event(
                websocket, "program_ended", timeout_seconds=2.0, state=state
            )
            event = await _wait_for_event(
                websocket, "control_failed", timeout_seconds=2.0, state=state
            )
            # Stirbt milltask, während es den Status schreibt, bleibt dessen Sperre gesetzt. Dann
            # hängt der Maschinenprozess daran, und der Service bemerkt die Stille.
            cause = event["message"]
            assert cause in {"milltask hat sich beendet.", "Die Steuerung antwortet nicht."}
            assert interrupted["data"]["outcome"] == "failed"  # type: ignore[index]
            while _control(state) != "failed":
                await _receive_status(websocket, state)
            assert asyncio.get_running_loop().time() - died < 1.0

            health = await session.get(f"http://{base}/api/v1/health")
            assert health.status == 503
            # Der Editor prüft die Syntax auch ohne Steuerung.
            assert (await session.get(preview)).status == 200
            assert (await health.json())["cause"] == cause
            for action in ("program.stop", "machine.disable"):
                rejected = await _send(websocket, state, action, action, {})
                assert rejected["reason"] == "control_failed"

            await _send_accepted(websocket, state, "restart", "control.restart", {})
            await _wait_for_state(
                websocket, state, lambda s: _control(s) == "connected", timeout_seconds=25.0
            )
            assert state["machine_state"] == "estop"
            assert not _homed(state)
            assert _program_state(state) == "none"
            await _send_accepted(websocket, state, "enable-2", "machine.enable", {})
            await _wait_for_state(websocket, state, lambda s: s["activity"] == "idle")
    finally:
        await server.close()


async def _run_profile_activation_restart(repository_root: Path, tmp_path: Path) -> None:
    supervisor, server, _program_store = _supervised_server(repository_root, tmp_path)
    try:
        await server.start()
        supervisor.start()
        base = f"127.0.0.1:{server.bound_port}"
        async with (
            operator_http(f"ws://{base}/ws") as session,
            operator(f"ws://{base}/ws") as websocket,
        ):
            state = await _wait_for_state(
                websocket, {}, lambda status: _control(status) == "connected", timeout_seconds=25.0
            )
            sim = f"http://{base}/api/v1/profiles/sim"
            content = await (await session.get(sim)).text()
            response = await session.post(
                f"{sim}/activate", json={"v": 1, "content": content, "confirmed": []}
            )
            assert response.status == 202
            document = await response.json()
            ApiSchemaValidator().validate_profile_activation(document)

            # Health antwortet während des ganzen Wechsels, auf derselben Verbindung.
            health: list[int] = []
            while (await _receive_status(websocket, state))["profile_activation"] != {
                "name": "sim",
                "state": "ready",
                "message": None,
            }:
                answer = await session.get(f"http://{base}/api/v1/health")
                health.append(answer.status)
            # Ist die Steuerung bereit, weiß Health es etwas früher als der nächste Status. Davor
            # und dazwischen darf es das nie behaupten.
            assert health[0] == 503
            assert health == sorted(health, reverse=True)
            assert _control(state) == "connected"
            assert (await session.get(f"http://{base}/api/v1/health")).status == 200
    finally:
        await server.close()


async def _send_accepted(
    websocket: ClientConnection,
    state: dict[str, object],
    command_id: str,
    action: str,
    params: dict[str, object],
) -> None:
    response = await _send(websocket, state, command_id, action, params)
    if response["status"] != "accepted":
        # Schaltet sich die Maschine ab, steht der Grund erst danach im Protokoll des Tests.
        await asyncio.sleep(1.0)
    assert response["status"] == "accepted", response


async def _check_and_start(websocket: ClientConnection, state: dict[str, object]) -> None:
    """Prüfe das geladene Programm und starte es, so wie der Startdialog."""
    response = await _send(websocket, state, "check", "program.check", {"mode": "normal"})
    check = response["data"]
    assert isinstance(check, dict), response
    ApiSchemaValidator().validate_program_check(check)
    assert check["findings"] == []
    params = {"check_id": check["check_id"], "mode": "normal", "confirmed": []}
    await _send_accepted(websocket, state, "start", "program.start", params)


async def _send(
    websocket: ClientConnection,
    state: dict[str, object],
    command_id: str,
    action: str,
    params: dict[str, object],
) -> dict[str, object]:
    await websocket.send(
        json.dumps(
            {"v": 1, "type": "command", "id": command_id, "action": action, "params": params}
        )
    )
    while True:
        message = await _receive_json(websocket)
        if message["type"] == "status":
            _apply_status(state, message)
            continue
        if message["type"] == "event":
            _check_harmless(message)
        if message["type"] == "command.response" and message["id"] == command_id:
            ApiSchemaValidator().validate_command_response(message)
            return message


def _check_harmless(event: Mapping[str, object]) -> None:
    """Ein Hinweis darf dazwischenkommen, eine Störung nicht."""
    assert event["severity"] == "info", f"LinuxCNC meldet: {event['message']}"


def _requested(state: Mapping[str, object]) -> list[int]:
    """Nenne die Werkzeuge, auf deren Bestätigung die Maschine wartet."""
    return [entry["tool"]["tool"] for entry in state["pending"]]  # type: ignore[attr-defined]


async def _confirm(websocket: ClientConnection, state: dict[str, object]) -> None:
    """Bestätige den offenen Werkzeugwechsel aus dem Status."""
    (pending,) = state["pending"]  # type: ignore[misc]
    params = {"event_id": pending["event_id"], "tool": pending["tool"]["tool"]}
    await _send_accepted(websocket, state, "confirm", "tool_change.confirm", params)


async def _wait_for_state(
    websocket: ClientConnection,
    state: dict[str, object],
    predicate: Callable[[dict[str, object]], bool],
    timeout_seconds: float = 10.0,
) -> dict[str, object]:
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while asyncio.get_running_loop().time() < deadline:
        message = await _receive_json(
            websocket, timeout_seconds=deadline - asyncio.get_running_loop().time()
        )
        if message["type"] == "status":
            _apply_status(state, message)
            if predicate(state):
                return state
        elif message["type"] == "event":
            _check_harmless(message)
    raise AssertionError("Timed out waiting for the requested LinuxCNC state.")


async def _receive_status(
    websocket: ClientConnection, state: dict[str, object]
) -> dict[str, object]:
    while True:
        message = await _receive_json(websocket)
        if message["type"] == "status":
            _apply_status(state, message)
            return state


async def _receive_json(
    websocket: ClientConnection,
    timeout_seconds: float = 10.0,
) -> dict[str, object]:
    payload = await asyncio.wait_for(websocket.recv(), timeout=timeout_seconds)
    if not isinstance(payload, str):
        raise AssertionError("The WebSocket did not return a JSON text frame.")
    document = json.loads(payload)
    if not isinstance(document, Mapping):
        raise AssertionError("The WebSocket did not return a JSON object.")
    message = {str(key): value for key, value in document.items()}
    if message.get("type") == "status":
        ApiSchemaValidator().validate_status(message)
    elif message.get("type") == "event":
        ApiSchemaValidator().validate_event(message)
    return message


def _apply_status(state: dict[str, object], message: Mapping[str, object]) -> None:
    data = message["data"]
    if not isinstance(data, Mapping):
        raise AssertionError("Status data is not an object.")
    if message["full"] is True:
        state.clear()
    state.update(data)


def _homed(state: Mapping[str, object]) -> bool:
    homed = state["homed"]
    assert isinstance(homed, Mapping)
    return all(homed.values())


def _control(state: Mapping[str, object]) -> object:
    link = state["link"]
    return link["linuxcnc"] if isinstance(link, Mapping) else None


def _machine_x(state: Mapping[str, object]) -> float:
    position = state["position"]
    if not isinstance(position, Mapping):
        raise AssertionError("Status position is not an object.")
    machine = position["machine"]
    if not isinstance(machine, Mapping):
        raise AssertionError("Machine position is not an object.")
    return float(machine["x"])


async def _wait_for_event(
    websocket: ClientConnection,
    name: str,
    *,
    timeout_seconds: float,
    state: dict[str, object] | None = None,
) -> dict[str, object]:
    """Warte auf ein Ereignis. ``state`` übernimmt die Statusänderungen, die vorher kommen."""
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while asyncio.get_running_loop().time() < deadline:
        message = await _receive_json(
            websocket, timeout_seconds=deadline - asyncio.get_running_loop().time()
        )
        if message.get("type") == "event" and message.get("name") == name:
            return message
        if message.get("type") == "status" and state is not None:
            _apply_status(state, message)
    raise AssertionError(f"Timed out waiting for event {name}.")


def _program_state(status: Mapping[str, object]) -> str | None:
    program = status.get("program")
    return program.get("state") if isinstance(program, Mapping) else None


_PROGRAM_WITH_DWELL = """G21
G90 M3 S6000
G53 G0 Z0
G0 X10 Y10
G0 Z-5
G1 X20 Y10 F400
G4 P1
G1 X30 Y10 F400
M2
"""


def _tool(
    tool: int,
    pocket: int,
    type: str,
    length_mm: float,
    diameter_mm: float,
    comment: str,
) -> dict[str, object]:
    return {
        "tool": tool,
        "pocket": pocket,
        "type": type,
        "length_mm": length_mm,
        "diameter_mm": diameter_mm,
        "comment": comment,
    }


# Z bleibt auch mit Werkzeuglänge (20 und 30 mm) unter dem oberen Ende des Verfahrwegs.
_TWO_TOOL_PROGRAM = """G21
G90
T1 M6
G43 H1
G0 X10 Y10
G0 Z-50
T2 M6
G43 H2
G0 X20 Y10
G0 Z-50
M2
"""
