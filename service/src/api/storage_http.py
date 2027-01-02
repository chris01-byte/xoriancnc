"""HTTP-Wege für Sicherung, Zurückspielen und USB-Sticks (ADR-0033).

SAFETY: Disks and sticks take their time, and every „Stopp“ goes through the same event loop. So
nothing here touches a file except in a thread of its own.
"""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Callable
from typing import IO, Final, Protocol
from urllib.parse import quote

from aiohttp import web

from api.access import AccessRole
from api.schemas import ApiSchemaValidator
from core.backup import LARGEST_BYTES, BackupError, Restoration
from core.errors import plain_reason
from core.sticks import StickError, Sticks

_STATUS: Final = {
    "invalid_params": 400,
    "forbidden": 403,
    "not_found": 404,
    "internal_error": 500,
}
"""Alles andere ist ein Konflikt mit dem, was gerade gilt."""


class BackupStore(Protocol):
    """Was der Service mit Sicherungen kann."""

    def write(self, target: IO[bytes]) -> str:
        """Schreibe eine Sicherung und nenne ihren Namen."""

    def check(self, source: IO[bytes]) -> Restoration:
        """Prüfe eine und sage, was sich ändern würde."""

    async def restore(self, plan_id: str) -> str:
        """Beschließe das Zurückspielen und nenne die Sicherung mit dem Stand von eben."""


class StorageRoutes:
    """Die Wege und wer sie gehen darf."""

    def __init__(
        self,
        backups: BackupStore,
        sticks: Sticks,
        validator: ApiSchemaValidator,
        role_of: Callable[[web.Request], AccessRole | None],
    ) -> None:
        self._backups, self._sticks = backups, sticks
        self._validator, self._role_of = validator, role_of

    def routes(self) -> list[web.RouteDef]:
        """Nenne alle Wege."""
        return [
            web.get("/api/v1/backup", self._guarded(self._get_backup)),
            web.post("/api/v1/restore/check", self._guarded(self._check)),
            web.post("/api/v1/restore", self._guarded(self._restore)),
            web.get("/api/v1/sticks", self._guarded(self._list_sticks)),
            web.get("/api/v1/sticks/{stick}/files/{path:.*}", self._guarded(self._get_file)),
            web.put("/api/v1/sticks/{stick}/files/{path:.*}", self._guarded(self._put_file)),
        ]

    def _guarded(self, work: Callable[[web.Request], object]) -> Callable[[web.Request], object]:
        """Lass nur Bediener herein und mache aus jedem Fehler eine Antwort nach Vertrag."""

        async def handle(request: web.Request) -> web.StreamResponse:
            if self._role_of(request) != "operator":
                return self._refuse("forbidden", "Diese Verbindung darf nur zusehen.")
            try:
                return await work(request)  # type: ignore[misc, no-any-return]
            except (BackupError, StickError) as error:
                return self._refuse(error.reason, str(error))
            except OSError as error:
                return self._refuse("internal_error", plain_reason(error))

        return handle

    def _refuse(self, reason: str, message: str) -> web.Response:
        document = {"v": 1, "reason": reason, "message": message}
        self._validator.validate_storage_error(document)
        return web.json_response(document, status=_STATUS.get(reason, 409))

    # ---- Sicherung ---------------------------------------------------------------------------

    async def _get_backup(self, _request: web.Request) -> web.StreamResponse:
        file = tempfile.TemporaryFile()  # noqa: SIM115 - die Antwort schließt sie
        name = await asyncio.to_thread(self._backups.write, file)
        size = file.seek(0, 2)
        file.seek(0)
        return web.Response(
            body=file,
            headers={
                "Content-Type": "application/gzip",
                "Content-Length": str(size),
                "Content-Disposition": f'attachment; filename="{name}"',
            },
        )

    async def _check(self, request: web.Request) -> web.Response:
        with tempfile.TemporaryFile() as file:
            await _receive(request, file)
            plan = (await asyncio.to_thread(self._backups.check, file)).as_document()
        self._validator.validate_restore_plan(plan)
        return web.json_response(plan)

    async def _restore(self, request: web.Request) -> web.Response:
        try:
            document = await request.json()
            self._validator.validate_restore_request(document)
        except ValueError as error:
            raise BackupError("Die Anfrage nennt keinen Plan.") from error
        kept = await self._backups.restore(str(document["plan_id"]))
        answer = {"v": 1, "kept_as": kept}
        self._validator.validate_restore_started(answer)
        return web.json_response(answer, status=202)

    # ---- USB-Sticks --------------------------------------------------------------------------

    async def _list_sticks(self, _request: web.Request) -> web.Response:
        document = {"v": 1, "sticks": await asyncio.to_thread(self._sticks.documents)}
        self._validator.validate_stick_list(document)
        return web.json_response(document)

    async def _get_file(self, request: web.Request) -> web.StreamResponse:
        found = await asyncio.to_thread(
            self._sticks.find, request.match_info["stick"], request.match_info["path"]
        )
        return web.FileResponse(
            found,
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(found.name)}",
            },
        )

    async def _put_file(self, request: web.Request) -> web.Response:
        with tempfile.TemporaryFile() as file:
            await _receive(request, file)
            written = await asyncio.to_thread(
                self._sticks.write, request.match_info["stick"], request.match_info["path"], file
            )
        document = {"v": 1, "file": written.as_document()}
        self._validator.validate_stick_written(document)
        return web.json_response(document, status=201)


async def _receive(request: web.Request, file: IO[bytes]) -> None:
    """Nimm den ganzen Body an, ohne ihn im Speicher zu sammeln."""
    size = 0
    async for part in request.content.iter_chunked(256 * 1024):
        size += len(part)
        if size > LARGEST_BYTES:
            raise BackupError("Die Datei ist zu groß.")
        await asyncio.to_thread(file.write, part)
    await asyncio.to_thread(file.seek, 0)
