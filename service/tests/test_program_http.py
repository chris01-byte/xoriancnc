"""HTTP-Integrationstests für die service-eigene Programmablage."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any

import pytest
from yarl import URL

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from core.preview.job import PreviewError
from core.program_store import ProgramStore
from core.stored_text import version_of
from tests.fakes import FakeService
from tests.loop_turns import counted_turns
from tests.visitors import ACCESS_KEY, operator_http, websocket_url


def test_program_http_lifecycle_and_preview_are_contract_valid(tmp_path: Path) -> None:
    """Upload, Liste, Download, Vorschau und Löschen verwenden den v1-Vertrag."""
    asyncio.run(_program_lifecycle(tmp_path))


def test_preview_endpoint_response_validates_directly_against_preview_schema(
    tmp_path: Path,
) -> None:
    """M4-Review: Der HTTP-Body der Vorschau wird direkt gegen preview.schema geprüft."""
    asyncio.run(_direct_preview_schema_validation(tmp_path))


def test_program_http_rejects_encoded_path_escape_and_missing_program(tmp_path: Path) -> None:
    """Auch URL-dekodierte Pfadtrennzeichen werden nicht vom Router versteckt."""
    asyncio.run(_path_escape_and_missing_program(tmp_path))


def test_preview_syntax_error_is_a_contract_error_with_its_source_line(tmp_path: Path) -> None:
    """Fehler des LinuxCNC-Interpreters bleiben für die Programmansicht lokalisierbar."""
    asyncio.run(_preview_syntax_error(tmp_path))


def test_a_preview_that_gave_up_is_no_server_error(tmp_path: Path) -> None:
    """Ein Endlosprogramm ist erlaubt. Es hat nur keine Vorschau."""
    asyncio.run(_preview_limit(tmp_path))


def test_a_fault_of_the_server_never_blames_the_program(tmp_path: Path) -> None:
    """Bei voller Platte stand dort „Programm ungültig: [Errno 28]“."""
    asyncio.run(_server_fault(tmp_path))


def test_a_draft_is_checked_without_being_saved(tmp_path: Path) -> None:
    """Der Editor überschrieb zum Prüfen das gespeicherte Programm."""
    asyncio.run(_draft(tmp_path))


def test_dangerous_code_is_refused_with_its_line(tmp_path: Path) -> None:
    """# SAFETY: Bisher sagte das erst die Vorschau, da lag es schon im Ordner (B-37)."""

    async def scenario() -> None:
        server = _server(tmp_path, ApiSchemaValidator())
        await server.start()
        try:
            async with operator_http(websocket_url(server)) as session:
                base = f"http://127.0.0.1:{server.bound_port}/api/v1/programs"
                answer = await session.put(
                    f"{base}/log.ngc",
                    data=b"G21\n(LOGOPEN,/tmp/x)\nM2\n",
                    headers={"content-type": "text/plain; charset=utf-8"},
                )
                document = await answer.json()
                ApiSchemaValidator().validate_http_error(document)
                assert (answer.status, document["reason"]) == (422, "program_invalid")
                assert document["line"] == 2
                assert (await (await session.get(base)).json())["programs"] == []
        finally:
            await server.close()

    asyncio.run(scenario())


def test_a_client_that_leaves_ends_its_preview(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Der Editor bricht die Anfrage ab, sobald der Text sich ändert. Ein Fehler ist das nicht."""
    asyncio.run(_client_that_leaves(tmp_path))

    assert [entry.getMessage() for entry in caplog.records if entry.levelno > logging.INFO] == []


@pytest.mark.parametrize("method", ["put", "get", "delete"])
def test_a_slow_disk_never_holds_up_the_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    """# SAFETY: Das Speichern wartete auf die Platte, und jeder Stopp mit ihm."""
    asyncio.run(_slow_disk(tmp_path, monkeypatch, method))


def test_the_loaded_program_has_its_own_text_and_preview(tmp_path: Path) -> None:
    """Die gespeicherte Datei darf inzwischen anders aussehen oder fehlen (B-36)."""
    asyncio.run(_loaded_program(tmp_path))


async def _program_lifecycle(tmp_path: Path) -> None:
    validator = ApiSchemaValidator()
    server = _server(tmp_path, validator)
    await server.start()
    try:
        base_url = f"http://127.0.0.1:{server.bound_port}/api/v1/programs"
        async with operator_http(websocket_url(server)) as session:
            initial = await session.get(base_url)
            assert initial.status == 200
            initial_document = await initial.json()
            validator.validate_program_list(initial_document)
            assert initial_document == {"v": 1, "programs": []}

            uploaded = await session.put(
                f"{base_url}/nut.ngc",
                data=b"G21\nG0 X1 Y2\nM2\n",
                headers={"content-type": "text/plain; charset=utf-8"},
            )
            assert uploaded.status == 201
            uploaded_document = await uploaded.json()
            validator.validate_program_upload(uploaded_document)
            assert uploaded_document["program"]["name"] == "nut.ngc"

            listed = await session.get(base_url)
            assert listed.status == 200
            listed_document = await listed.json()
            validator.validate_program_list(listed_document)
            assert [entry["name"] for entry in listed_document["programs"]] == ["nut.ngc"]

            downloaded = await session.get(f"{base_url}/nut.ngc")
            assert downloaded.status == 200
            assert downloaded.content_type == "text/plain"
            assert await downloaded.text() == "G21\nG0 X1 Y2\nM2\n"

            preview = await session.get(f"{base_url}/nut.ngc/preview?max_deviation_mm=25")
            assert preview.status == 200
            preview_document = await preview.json()
            validator.validate_preview(preview_document)
            assert preview_document["program"] == "nut.ngc"
            assert preview_document["max_deviation_mm"] == 25.0

            assert preview.headers["Cache-Control"] == "no-store"
            for wrong in ("0", "nan", "abc", "0.05&dry_run=true"):
                refused = await session.get(f"{base_url}/nut.ngc/preview?max_deviation_mm={wrong}")
                assert refused.status == 400

            seen = (await session.get(f"{base_url}/nut.ngc")).headers["ETag"]
            deleted = await session.delete(f"{base_url}/nut.ngc", headers={"If-Match": seen})
            assert deleted.status == 204
            assert await deleted.read() == b""
    finally:
        await server.close()


async def _direct_preview_schema_validation(tmp_path: Path) -> None:
    validator = ApiSchemaValidator()
    server = _server(tmp_path, validator)
    await server.start()
    try:
        base_url = f"http://127.0.0.1:{server.bound_port}/api/v1/programs"
        async with operator_http(websocket_url(server)) as session:
            uploaded = await session.put(
                f"{base_url}/schema-preview.ngc",
                data=b"G21\nG0 X1\nM2\n",
                headers={"content-type": "text/plain; charset=utf-8"},
            )
            assert uploaded.status == 201
            response = await session.get(f"{base_url}/schema-preview.ngc/preview")
            assert response.status == 200
            validator.validate_preview(await response.json())
    finally:
        await server.close()


async def _path_escape_and_missing_program(tmp_path: Path) -> None:
    validator = ApiSchemaValidator()
    server = _server(tmp_path, validator)
    await server.start()
    try:
        base_url = f"http://127.0.0.1:{server.bound_port}/api/v1/programs"
        async with operator_http(websocket_url(server)) as session:
            escaped_url = URL(f"{base_url}/%2E%2E%2Foutside.ngc", encoded=True)
            rejected = await session.put(
                escaped_url,
                data=b"G21\nM2\n",
                headers={"content-type": "text/plain; charset=utf-8"},
            )
            assert rejected.status == 400
            rejected_document = await rejected.json()
            validator.validate_http_error(rejected_document)
            assert rejected_document["reason"] == "invalid_params"
            assert not (tmp_path / "outside.ngc").exists()

            missing = await session.get(f"{base_url}/does-not-exist.ngc")
            assert missing.status == 404
            missing_document = await missing.json()
            validator.validate_http_error(missing_document)
            assert missing_document["reason"] == "not_found"
    finally:
        await server.close()


async def _preview_syntax_error(tmp_path: Path) -> None:
    programs = _Programs(tmp_path)
    programs.failure = PreviewError("Unbekannter G-Code.", line=2)
    status, document = await _ask_for_preview(tmp_path, programs)

    assert status == 422
    assert document == {
        "error": "program_invalid",
        "reason": "program_invalid",
        "message": "Unbekannter G-Code.",
        "line": 2,
    }


async def _preview_limit(tmp_path: Path) -> None:
    programs = _Programs(tmp_path)
    programs.failure = PreviewError("Das Programm ist endlos.", reason="preview_limit")
    status, document = await _ask_for_preview(tmp_path, programs)

    assert (status, document["reason"]) == (422, "preview_limit")


async def _server_fault(tmp_path: Path) -> None:
    programs = _Programs(tmp_path)
    programs.failure = OSError(28, "No space left on device")
    status, document = await _ask_for_preview(tmp_path, programs)

    assert (status, document["reason"]) == (500, "internal_error")
    assert document["message"] == "Die Vorschau ist derzeit nicht verfügbar."

    explained = "Die Vorschau kann ihre Dateien nicht anlegen (No space left on device)."
    programs.failure = PreviewError(explained, reason="internal_error")
    status, document = await _ask_for_preview(tmp_path, programs)
    assert (status, document["message"]) == (500, explained)


async def _ask_for_preview(tmp_path: Path, programs: _Programs) -> tuple[int, dict[str, object]]:
    validator = ApiSchemaValidator()
    server = _server(tmp_path, validator, programs)
    await server.start()
    try:
        url = f"http://127.0.0.1:{server.bound_port}/api/v1/programs/part.ngc/preview"
        async with operator_http(websocket_url(server)) as session:
            response = await session.get(url)
            document = await response.json()
            validator.validate_http_error(document)
            return response.status, document
    finally:
        await server.close()


async def _draft(tmp_path: Path) -> None:
    validator = ApiSchemaValidator()
    programs = _Programs(tmp_path)
    server = _server(tmp_path, validator, programs)
    await server.start()
    try:
        base_url = f"http://127.0.0.1:{server.bound_port}/api/v1/programs"
        headers = {"content-type": "text/plain; charset=utf-8"}
        async with operator_http(websocket_url(server)) as session:
            saved = await session.put(f"{base_url}/part.ngc", data=b"M2\n", headers=headers)
            assert saved.status == 201
            url = f"{base_url}/part.ngc/preview"
            answer = await session.post(url, data="G0 X1 (für später)\n".encode(), headers=headers)
            validator.validate_preview(await answer.json())
            assert programs.drafts == [("part.ngc", "G0 X1 (für später)\n")]
            for query, status in (("paths=false", 200), ("paths=maybe", 400), ("path=false", 400)):
                answer = await session.post(f"{url}?{query}", data=b"M2\n", headers=headers)
                assert answer.status == status
            assert programs.asks_for_paths == [True, False]
            assert await (await session.get(f"{base_url}/part.ngc")).text() == "M2\n"
            assert programs.changed == ["part.ngc"]

            too_big = b"x" * (1024 * 1024 + 1)
            for wrong in ({"data": b"\xff"}, {"data": b"M2\x00"}, {"data": too_big}, {"json": {}}):
                options = wrong if "json" in wrong else {**wrong, "headers": headers}
                # Was sich nicht speichern lässt, gilt auch als Entwurf nicht.
                for request in (session.post(url, **options), session.put(url[:-8], **options)):
                    refused = await request
                    assert refused.status == 400
                    validator.validate_http_error(await refused.json())
    finally:
        await server.close()


async def _loaded_program(tmp_path: Path) -> None:
    validator = ApiSchemaValidator()
    programs = _Programs(tmp_path)
    server = _server(tmp_path, validator, programs)
    await server.start()
    try:
        base_url = f"http://127.0.0.1:{server.bound_port}/api/v1"
        async with operator_http(websocket_url(server)) as session:
            missing = await session.get(f"{base_url}/loaded-program")
            assert missing.status == 404
            validator.validate_http_error(await missing.json())

            programs.loaded = b"G21\nM2\n"
            text = await session.get(f"{base_url}/loaded-program")
            assert (text.content_type, await text.read()) == ("text/plain", programs.loaded)
            preview = await session.get(f"{base_url}/loaded-program/preview")
            validator.validate_preview(await preview.json())

            headers = {"content-type": "text/plain; charset=utf-8"}
            for request, data in ((session.put, b"G21\nG0 X12\nM2\n"), (session.delete, None)):
                answer = await request(f"{base_url}/programs/part.ngc", data=data, headers=headers)
                assert answer.status in {201, 204}
                headers["If-Match"] = answer.headers.get("ETag", "")
            assert programs.changed == ["part.ngc", "part.ngc"]
            assert await (await session.get(f"{base_url}/loaded-program")).read() == programs.loaded
    finally:
        await server.close()


async def _client_that_leaves(tmp_path: Path) -> None:
    programs = _Programs(tmp_path)
    ended = asyncio.Event()

    async def endless(*_: object, **__: object) -> Path:
        try:
            await asyncio.Event().wait()
        finally:
            ended.set()
        raise AssertionError

    programs.draft_preview = endless  # type: ignore[method-assign]
    server = _server(tmp_path, ApiSchemaValidator(), programs)
    await server.start()
    try:
        url = f"http://127.0.0.1:{server.bound_port}/api/v1/programs/part.ngc/preview"
        headers = {"content-type": "text/plain; charset=utf-8"}
        async with operator_http(websocket_url(server)) as session:
            request = asyncio.create_task(session.post(url, data=b"M2\n", headers=headers))
            await asyncio.sleep(0.1)
            assert not ended.is_set()
            request.cancel()
        await asyncio.wait_for(ended.wait(), 2.0)
    finally:
        await server.close()


_STORED = "M2\n"


async def _slow_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, method: str) -> None:
    server = _server(tmp_path, ApiSchemaValidator())
    ProgramStore(tmp_path / "programs").put("part.ngc", _STORED)
    await server.start()
    try:
        url = f"http://127.0.0.1:{server.bound_port}/api/v1/programs/part.ngc"
        async with operator_http(websocket_url(server)) as session, counted_turns() as turns:
            for call in ("fsync", "open"):
                original = getattr(os, call)

                def slow(*arguments: object, original: Any = original, **options: object) -> object:
                    turns.wait_for_some()
                    return original(*arguments, **options)

                monkeypatch.setattr(f"core.program_store.os.{call}", slow)
            seen = f'"{version_of(_STORED)}"'
            headers = {"content-type": "text/plain; charset=utf-8", "If-Match": seen}
            data = b"M30\n" if method == "put" else None
            answer = await session.request(method, url, headers=headers, data=data)
            assert answer.status < 300
    finally:
        monkeypatch.undo()
        await server.close()
    assert turns.went_on
    assert all(turns.went_on)


def _server(
    tmp_path: Path, validator: ApiSchemaValidator, programs: _Programs | None = None
) -> StatusWebSocketServer:
    return StatusWebSocketServer(
        FakeService(),
        validator,
        program_store=ProgramStore(tmp_path / "programs"),
        program_service=programs or _Programs(tmp_path),
        access_key=ACCESS_KEY,
        port=0,
    )


class _Programs:
    """Testdouble: Die HTTP-Schicht bekommt vom Vorschaudienst fertige Dateien."""

    def __init__(self, directory: Path) -> None:
        self._document = directory / "preview.json"
        self.loaded: bytes | None = None
        self.failure: Exception | None = None
        self.changed: list[str] = []
        self.drafts: list[tuple[str, str]] = []
        self.asks_for_paths: list[bool] = []

    def loaded_program(self) -> bytes | None:
        return self.loaded

    def program_source_changed(self, name: str) -> None:
        self.changed.append(name)

    async def loaded_program_preview(self) -> Path:
        return await self.stored_program_preview("loaded.ngc", 0.05)

    async def draft_preview(
        self, name: str, text: str, max_deviation_mm: float, *, has_paths: bool = True
    ) -> Path:
        self.drafts.append((name, text))
        self.asks_for_paths.append(has_paths)
        return await self.stored_program_preview(name, max_deviation_mm)

    async def stored_program_preview(self, name: str, max_deviation_mm: float) -> Path:
        if self.failure is not None:
            raise self.failure
        document = {
            "v": 1,
            "program": name,
            "units": "mm",
            "generated_at": "2026-07-10T12:00:00Z",
            "max_deviation_mm": max_deviation_mm,
            "bounds": {"min": [0.0, 0.0, -1.0], "max": [1.0, 2.0, 0.0]},
            "stats": {
                "length_feed_mm": 2.0,
                "length_rapid_mm": 1.0,
                "estimated_seconds": None,
                "path_count": 1,
            },
            "tools": [],
            "first_cut": {"line": 2, "wcs": "g54", "x_mm": 0.0, "y_mm": 0.0},
            "paths": [
                {"motion": "feed", "line": 2, "tool": 0, "points": [0.0, 0.0, 0.0, 1.0, 2.0, -1.0]}
            ],
        }
        self._document.write_text(json.dumps(document), encoding="utf-8")
        return self._document
