"""Sicherung, Zurückspielen und USB-Sticks über HTTP (ADR-0033)."""

from __future__ import annotations

import asyncio
import io
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import IO

import pytest
from aiohttp import ClientResponse, ClientSession, web

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from api.storage_http import StorageRoutes
from core.backup import BackupError, Restoration
from core.sticks import Sticks
from tests.fakes import FakeMachineControl, FakeService
from tests.visitors import ACCESS_KEY, operator_http, websocket_url


class FakeBackups:
    """Nimmt und gibt Sicherungen, ohne dass es Daten gibt."""

    def __init__(self) -> None:
        self.received = b""
        self.refuses: BackupError | None = None

    def write(self, target: IO[bytes]) -> str:
        target.write(b"backup" * 100_000)
        return "Fraese.xoriancnc.tar.gz"

    def check(self, source: IO[bytes]) -> Restoration:
        self.received = source.read()
        if self.refuses is not None:
            raise self.refuses
        created = "2027-01-02T15:00:00+00:00"
        return Restoration(
            created, "0.15.0", "Fräse", "a", "b", True, (), "kept", False, "x", "the plan"
        )

    async def restore(self, plan_id: str) -> str:
        if plan_id != "the plan":
            raise BackupError("Bitte noch einmal prüfen.", "check_outdated")
        return "before.xoriancnc.tar.gz"


Visit = Callable[[ClientSession, str, FakeBackups], Awaitable[None]]


def _visit(tmp_path: Path, visit: Visit, *, logs_in: bool = True) -> None:
    async def run() -> None:
        backups = FakeBackups()
        server = StatusWebSocketServer(
            FakeService(FakeMachineControl("idle")),
            ApiSchemaValidator(),
            access_key=ACCESS_KEY,
            port=0,
            backups=backups,
            sticks=Sticks(tmp_path, is_mounted=Path.is_dir),
        )
        await server.start()
        try:
            address = f"http://127.0.0.1:{server.bound_port}"
            if logs_in:
                async with operator_http(websocket_url(server)) as session:
                    await visit(session, f"{address}/api/v1", backups)
            else:
                async with ClientSession() as session:
                    await visit(session, f"{address}/api/v1", backups)
        finally:
            await server.close()

    asyncio.run(run())


async def _refused(response: ClientResponse) -> tuple[int, str]:
    document = await response.json()
    ApiSchemaValidator().validate_storage_error(document)
    return response.status, document["reason"]


def test_only_an_operator_gets_in(tmp_path: Path) -> None:
    """# SAFETY: In der Sicherung steht alles, und zurückspielen ersetzt alles."""

    async def visit(session: ClientSession, base: str, _backups: FakeBackups) -> None:
        for method, path in (
            ("GET", "backup"),
            ("POST", "restore/check"),
            ("POST", "restore"),
            ("GET", "sticks"),
            ("GET", "sticks/sda1/files/x.ngc"),
            ("PUT", "sticks/sda1/files/x.ngc"),
        ):
            async with session.request(method, f"{base}/{path}", data=b"") as response:
                assert await _refused(response) == (403, "forbidden"), path

    _visit(tmp_path, visit, logs_in=False)


def test_whoever_only_watches_gets_nothing_of_it(tmp_path: Path) -> None:
    """# SAFETY: Ein Tablet im Netz ist angemeldet und darf trotzdem nur zusehen."""

    async def run() -> None:
        backups = FakeBackups()
        routes = StorageRoutes(
            backups,
            Sticks(tmp_path, is_mounted=Path.is_dir),
            ApiSchemaValidator(),
            role_of=lambda _request: "observer",
        )
        application = web.Application()
        application.add_routes(routes.routes())
        runner = web.AppRunner(application)
        await runner.setup()
        try:
            await web.TCPSite(runner, "127.0.0.1", 0).start()
            host, port = runner.addresses[0]
            async with ClientSession(f"http://{host}:{port}/api/v1/") as session:
                async with session.get("backup") as response:
                    assert await _refused(response) == (403, "forbidden")
                async with session.post("restore/check", data=b"x") as response:
                    assert await _refused(response) == (403, "forbidden")
            assert backups.received == b""
        finally:
            await runner.cleanup()

    asyncio.run(run())


def test_a_backup_comes_as_a_file_with_a_name(tmp_path: Path) -> None:
    async def visit(session: ClientSession, base: str, _backups: FakeBackups) -> None:
        async with session.get(f"{base}/backup") as response:
            assert response.headers["Content-Disposition"] == (
                'attachment; filename="Fraese.xoriancnc.tar.gz"'
            )
            assert await response.read() == b"backup" * 100_000

    _visit(tmp_path, visit)


def test_restoring_takes_two_steps(tmp_path: Path) -> None:
    async def visit(session: ClientSession, base: str, backups: FakeBackups) -> None:
        # Größer als das größte Programm.
        content = b"x" * (3 * 1024 * 1024)
        async with session.post(f"{base}/restore/check", data=content) as response:
            plan = await response.json()
            assert (response.status, plan["plan_id"]) == (200, "the plan")
        assert backups.received == content
        for body, expected in (
            ({"v": 1, "plan_id": "another"}, (409, "check_outdated")),
            ({"v": 1}, (400, "invalid_params")),
            ("nonsense", (400, "invalid_params")),
        ):
            async with session.post(f"{base}/restore", json=body) as response:
                assert await _refused(response) == expected
        async with session.post(
            f"{base}/restore", json={"v": 1, "plan_id": "the plan"}
        ) as response:
            assert response.status == 202
            assert await response.json() == {"v": 1, "kept_as": "before.xoriancnc.tar.gz"}

    _visit(tmp_path, visit)


def test_a_bad_backup_is_refused_with_its_reason(tmp_path: Path) -> None:
    async def visit(session: ClientSession, base: str, backups: FakeBackups) -> None:
        backups.refuses = BackupError("Zu neu.", "not_available")
        async with session.post(f"{base}/restore/check", data=b"x") as response:
            assert await _refused(response) == (409, "not_available")

    _visit(tmp_path, visit)


def test_too_large_is_noticed_on_the_way(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("api.storage_http.LARGEST_BYTES", 1000)

    async def visit(session: ClientSession, base: str, backups: FakeBackups) -> None:
        async with session.post(f"{base}/restore/check", data=b"x" * 1001) as response:
            assert await _refused(response) == (400, "invalid_params")
        assert backups.received == b""

    _visit(tmp_path, visit)


def test_a_stick_is_read_and_written(tmp_path: Path) -> None:
    (tmp_path / "sda1" / "teile").mkdir(parents=True)
    (tmp_path / "sda1" / "teile" / "Ø 5 #1.ngc").write_text("M2\n", encoding="utf-8")

    async def visit(session: ClientSession, base: str, _backups: FakeBackups) -> None:
        async with session.get(f"{base}/sticks") as response:
            (stick,) = (await response.json())["sticks"]
            assert [file["path"] for file in stick["files"]] == ["teile/Ø 5 #1.ngc"]
        path = f"{base}/sticks/sda1/files"
        async with session.get(f"{path}/teile/%C3%98%205%20%231.ngc") as response:
            assert await response.read() == b"M2\n"
        async with session.get(f"{path}/..%2F..%2Fetc%2Fpasswd") as response:
            assert await _refused(response) == (404, "not_found")
        async with session.put(f"{path}/log.jsonl", data=io.BytesIO(b"{}\n")) as response:
            assert response.status == 201
            assert (await response.json())["file"]["size_bytes"] == 3
        async with session.put(f"{path}/log.jsonl", data=b"another") as response:
            assert await _refused(response) == (409, "text_outdated")

    _visit(tmp_path, visit)
    assert (tmp_path / "sda1" / "log.jsonl").read_bytes() == b"{}\n"
