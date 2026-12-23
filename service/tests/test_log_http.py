"""Kommandos, Meldungen und Änderungen landen im Protokoll und sind über HTTP lesbar (B-50)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path

import pytest
from aiohttp import ClientSession, WSMsgType

from api.access import LanAccessConfig, LanAccessPolicy, make_pin_hash
from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import load_profile
from core.commands import MachineCommandService
from core.machine.control import ControlFailure
from core.operation_log import OperationLog, current_month
from core.program_store import ProgramStore
from tests.fakes import FakeMachineControl, machine_state


@pytest.fixture
def log(tmp_path: Path) -> Iterator[OperationLog]:
    log = OperationLog(tmp_path / "log")
    log.start()
    yield log
    log.close()


class Client:
    """Ein Client am laufenden Service, der Kommandos schickt und das Protokoll liest."""

    def __init__(self, session: ClientSession, port: int) -> None:
        self._session = session
        self.base = f"http://127.0.0.1:{port}/api/v1"
        self._url = f"ws://127.0.0.1:{port}/ws"

    async def send(self, *commands: tuple[str, dict[str, object]]) -> list[dict[str, object]]:
        responses = []
        async with self._session.ws_connect(self._url) as websocket:
            for number, (action, params) in enumerate(commands):
                await websocket.send_json(
                    {"v": 1, "type": "command", "id": str(number), "action": action}
                    | {"params": params}
                )
                while True:
                    message = await websocket.receive(timeout=5)
                    assert message.type is WSMsgType.TEXT
                    document = json.loads(message.data)
                    if document.get("id") == str(number):
                        responses.append(document)
                        break
        return responses

    async def entries(self, query: str = "") -> list[dict[str, object]]:
        """Lies das Protokoll, sobald der schreibende Thread nachgekommen ist."""
        await asyncio.sleep(0.05)
        response = await self._session.get(f"{self.base}/log{query}")
        assert response.status == 200
        document = await response.json()
        ApiSchemaValidator().validate_log(document)
        return document["entries"]

    async def get(self, path: str) -> tuple[int, str, dict[str, str]]:
        response = await self._session.get(f"{self.base}{path}")
        return response.status, await response.text(), dict(response.headers)

    async def put(self, path: str, text: str) -> int:
        headers = {"content-type": "text/plain; charset=utf-8"}
        return (await self._session.put(f"{self.base}{path}", data=text, headers=headers)).status

    async def delete(self, path: str) -> int:
        return (await self._session.delete(f"{self.base}{path}")).status


@pytest.fixture
def run(repository_root: Path, tmp_path: Path, log: OperationLog) -> Callable[..., None]:
    """Führe einen Ablauf gegen einen Service mit nachgebildeter Maschine aus."""

    def execute(
        scenario: Callable[[Client], Awaitable[None]],
        control: FakeMachineControl,
        policy: LanAccessPolicy | None = None,
        peer: str = "127.0.0.1",
    ) -> None:
        async def main() -> None:
            commands = MachineCommandService(
                control, load_profile(repository_root / "profiles" / "sim.toml")
            )
            server = StatusWebSocketServer(
                commands,
                ApiSchemaValidator(),
                command_handler=commands,
                program_store=ProgramStore(tmp_path / "programs"),
                operation_log=log,
                access_policy=policy,
                peer_resolver=lambda _request: peer,
                host="127.0.0.1",
                port=0,
                event_poll_interval_seconds=0.02,
            )
            await server.start()
            try:
                async with ClientSession() as session:
                    await scenario(Client(session, server.bound_port))
            finally:
                await server.close()

        asyncio.run(main())

    return execute


def test_every_command_is_logged_with_sender_result_and_duration(run) -> None:  # type: ignore[no-untyped-def]
    """Angenommen, abgelehnt und gescheitert, jeweils mit Zeit, Client und Ursache."""
    control = FakeMachineControl(machine_state(machine_power_state="off", homed=False))
    control.failing_operations = {"disable"}

    async def scenario(client: Client) -> None:
        await client.send(
            ("machine.enable", {}),
            ("mdi.execute", {"line": "G0 X10"}),
            ("jog.start", {"axis": "q"}),
            ("machine.disable", {}),
        )
        entries = [entry for entry in await client.entries() if entry["kind"] == "command"]
        failed, invalid, rejected, accepted = entries

        assert accepted["text"] == "machine.enable angenommen"
        assert accepted["severity"] == "info"
        assert accepted["data"]["peer"] == "127.0.0.1"
        assert accepted["data"]["role"] == "operator"
        assert accepted["data"]["duration_ms"] >= 0.0
        assert len({entry["data"]["client"] for entry in entries}) == 1

        assert rejected["severity"] == "warning"
        assert rejected["text"].startswith("mdi.execute abgelehnt: ")
        assert rejected["data"]["params"] == {"line": "G0 X10"}
        assert rejected["data"]["reason"] == "not_homed"
        assert invalid["data"]["reason"] == "invalid_params"

        assert failed["severity"] == "error"
        assert failed["data"]["reason"] == "internal_error"
        (fault,) = [entry for entry in await client.entries() if entry["kind"] == "fault"]
        assert fault["text"] == "machine.disable ist gescheitert."
        assert "RuntimeError" in fault["data"]["trace"]

    run(scenario, control)


def test_a_held_jog_is_logged_once(run) -> None:  # type: ignore[no-untyped-def]
    """Die UI erneuert viermal je Sekunde. Im Protokoll stehen Beginn und Ende."""
    jog = ("jog.start", {"axis": "x", "direction": "plus", "velocity_mm_min": 500.0})

    async def scenario(client: Client) -> None:
        await client.send(jog, jog, jog, ("jog.stop", {"axis": "x"}), jog)
        texts = [entry["text"] for entry in await client.entries() if entry["kind"] == "command"]
        assert texts == ["jog.start angenommen", "jog.stop angenommen", "jog.start angenommen"]

    run(scenario, FakeMachineControl())


def test_messages_and_failures_are_logged(run) -> None:  # type: ignore[no-untyped-def]
    """Meldungen von LinuxCNC und Ausfälle stehen auch dann im Protokoll, wenn niemand zusieht."""
    control = FakeMachineControl()
    control.errors = ["joint 0 following error"]

    async def scenario(client: Client) -> None:
        await asyncio.sleep(0.05)
        (message,) = [entry for entry in await client.entries() if entry["kind"] == "message"]
        assert message["text"] == "joint 0 following error"
        assert message["severity"] == "error"

        control.control_state = "failed"
        control.control_failure = ControlFailure("milltask hat sich beendet.")
        (response,) = await client.send(("program.stop", {}))
        assert response["reason"] == "control_failed"
        newest = (await client.entries())[0]
        assert newest["severity"] == "error"
        assert "milltask hat sich beendet." in newest["text"]

    run(scenario, control)


def test_changes_to_programs_are_logged(run) -> None:  # type: ignore[no-untyped-def]
    """Wer ein Programm ersetzt oder löscht, hinterlässt eine Spur."""

    async def scenario(client: Client) -> None:
        assert await client.put("/programs/nut.ngc", "G21\nM2\n") == 201
        assert await client.delete("/programs/nut.ngc") == 204
        entries = [entry for entry in await client.entries() if entry["kind"] == "program"]
        assert [entry["text"] for entry in entries] == [
            "Programm nut.ngc gelöscht.",
            "Programm nut.ngc gespeichert, 7 Byte.",
        ]
        assert entries[0]["data"] == {"peer": "127.0.0.1"}

    run(scenario, FakeMachineControl())


def test_the_log_can_be_limited_and_saved(run) -> None:  # type: ignore[no-untyped-def]
    """Die Oberfläche liest die neuesten Einträge, die ganze Datei lässt sich speichern."""

    async def scenario(client: Client) -> None:
        await client.send(*[("override.set", {"target": "feed", "value": 90.0})] * 5)

        assert len(await client.entries("?limit=2")) == 2
        status, text, headers = await client.get(f"/log/{current_month()}")
        assert status == 200
        assert headers["Content-Type"].startswith("application/x-ndjson")
        assert "attachment" in headers["Content-Disposition"]
        assert all(json.loads(line)["time"] for line in text.splitlines())

        for path in ("/log?limit=0", "/log?limit=1001", "/log?limit=viele"):
            assert (await client.get(path))[0] == 400
        for path in ("/log?month=2020-01", "/log/2020-01", "/log/..%2Fsecret"):
            assert (await client.get(path))[0] == 404

    run(scenario, FakeMachineControl())


def test_only_operators_read_the_log(run) -> None:  # type: ignore[no-untyped-def]
    """Es nennt Adressen, Zeiten und G-Code. Beobachter und Fremde sehen nichts davon."""
    policy = LanAccessPolicy(LanAccessConfig(make_pin_hash("1234")))

    async def scenario(client: Client) -> None:
        assert (await client.get("/log"))[0] == 403
        assert (await client.get(f"/log/{current_month()}"))[0] == 403

    run(scenario, FakeMachineControl(), policy, peer="192.168.1.50")


def test_a_fault_in_every_cycle_is_logged_once(run, caplog: pytest.LogCaptureFixture) -> None:  # type: ignore[no-untyped-def]
    """Ein Fehler, der zehnmal je Sekunde auftritt, füllt nicht die Platte."""
    control = FakeMachineControl()
    control.failing_operations = {"drain_error_messages"}

    async def scenario(client: Client) -> None:
        await asyncio.sleep(0.3)
        faults = [entry for entry in await client.entries() if entry["kind"] == "fault"]
        assert len(faults) == 1

    caplog.set_level(logging.CRITICAL)
    run(scenario, control)
