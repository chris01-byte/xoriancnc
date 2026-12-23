"""HTTP-Integrationstests für die service-eigene Programmablage."""

from __future__ import annotations

import asyncio
from pathlib import Path

from aiohttp import ClientSession
from yarl import URL

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from core.commands import ProgramWriteBlockedError
from core.machine.control import NO_RELEASE
from core.preview import PreviewError
from core.program_store import ProgramStore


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


def test_program_save_reloads_loaded_file_and_rejects_running_file(tmp_path: Path) -> None:
    """M11: Die HTTP-Grenze setzt die Dateisperre auch ohne Browser durch."""
    asyncio.run(_program_save_guard(tmp_path))


async def _program_lifecycle(tmp_path: Path) -> None:
    validator = ApiSchemaValidator()
    server = _server(tmp_path, validator)
    await server.start()
    try:
        base_url = f"http://127.0.0.1:{server.bound_port}/api/v1/programs"
        async with ClientSession() as session:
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

            deleted = await session.delete(f"{base_url}/nut.ngc")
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
        async with ClientSession() as session:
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
        async with ClientSession() as session:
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
    validator = ApiSchemaValidator()
    store = ProgramStore(tmp_path / "programs")
    store.put("invalid.ngc", "G21\nG999\n")

    def invalid_preview(
        name: str, path: Path, *, dry_run: bool, max_deviation_mm: float
    ) -> dict[str, object]:
        assert name == "invalid.ngc"
        assert path.is_file()
        assert dry_run is False
        assert max_deviation_mm > 0
        raise PreviewError("Unbekannter G-Code.", line=2)

    server = StatusWebSocketServer(
        _StaticStatusSource(),
        validator,
        program_store=store,
        preview_provider=invalid_preview,
        host="127.0.0.1",
        port=0,
    )
    await server.start()
    try:
        url = f"http://127.0.0.1:{server.bound_port}/api/v1/programs/invalid.ngc/preview"
        async with ClientSession() as session:
            response = await session.get(url)
            assert response.status == 422
            document = await response.json()
            validator.validate_http_error(document)
            assert document == {
                "error": "program_invalid",
                "reason": "program_invalid",
                "message": "Unbekannter G-Code.",
                "line": 2,
            }
    finally:
        await server.close()


async def _program_save_guard(tmp_path: Path) -> None:
    validator = ApiSchemaValidator()
    handler = _ProgramHandler()
    server = StatusWebSocketServer(
        _StaticStatusSource(),
        validator,
        command_handler=handler,
        program_store=ProgramStore(tmp_path / "programs"),
        preview_provider=_preview_document,
        host="127.0.0.1",
        port=0,
    )
    await server.start()
    try:
        base_url = f"http://127.0.0.1:{server.bound_port}/api/v1/programs"
        async with ClientSession() as session:
            reloaded = await session.put(
                f"{base_url}/loaded.ngc",
                data=b"G21\nM2\n",
                headers={"content-type": "text/plain; charset=utf-8"},
            )
            assert reloaded.status == 201
            document = await reloaded.json()
            validator.validate_program_upload(document)
            assert document["reloaded"] is True
            assert handler.saved == ["loaded.ngc"]

            handler.blocked = True
            blocked = await session.put(
                f"{base_url}/loaded.ngc",
                data=b"G21\nG0 X12\nM2\n",
                headers={"content-type": "text/plain; charset=utf-8"},
            )
            assert blocked.status == 409
            error = await blocked.json()
            validator.validate_http_error(error)
            assert error["reason"] == "busy"
    finally:
        await server.close()


def _server(tmp_path: Path, validator: ApiSchemaValidator) -> StatusWebSocketServer:
    return StatusWebSocketServer(
        _StaticStatusSource(),
        validator,
        program_store=ProgramStore(tmp_path / "programs"),
        preview_provider=_preview_document,
        host="127.0.0.1",
        port=0,
    )


def _preview_document(
    name: str, path: Path, *, dry_run: bool, max_deviation_mm: float
) -> dict[str, object]:
    """Testdouble: Die HTTP-Schicht bekommt bereits vom Service berechnete Geometrie."""
    assert path.name == name
    assert path.is_file()
    assert isinstance(dry_run, bool)
    return {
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
        "paths": [
            {"motion": "feed", "line": 2, "tool": 0, "points": [0.0, 0.0, 0.0, 1.0, 2.0, -1.0]}
        ],
    }


class _StaticStatusSource:
    def snapshot(self) -> dict[str, object]:
        return {
            "machine_state": "off",
            "mode": "manual",
            "busy": False,
            "homed": {"x": False, "y": False, "z": False},
            "position": {
                "machine": {"x": 0.0, "y": 0.0, "z": 0.0},
                "work": {"x": 0.0, "y": 0.0, "z": 0.0},
                "dtg": {"x": 0.0, "y": 0.0, "z": 0.0},
            },
            "active_wcs": "g54",
            "tool": {"number": 0, "length_offset_active": False, "length_offset_mm": 0.0},
            "overrides": {"feed": 100.0, "rapid": 100.0, "spindle": 100.0},
            "spindle": {
                "direction": "stopped",
                "rpm_set": 0.0,
                "rpm_actual": 12000.0,
                "current_a": 2.4,
                "temp_c": 36.5,
                "drive_fault": {"code": 0, "text": "Kein Umrichterfehler"},
                "stale": False,
            },
            "program": {
                "state": "none",
                "name": None,
                "line": None,
                "total_lines": None,
                "progress": None,
                "single_block": False,
                "dry_run": False,
                "remaining_seconds": None,
                "remaining_paused": False,
            },
            "preview_revision": 0,
            "active_gcodes": [],
            "active_mcodes": [],
            "feed_rate_set": 0.0,
            "io": {
                "limits": {
                    "x": {"min": False, "max": False, "home": False},
                    "y": {"min": False, "max": False, "home": False},
                    "z": {"min": False, "max": False, "home": False},
                },
                "probe": False,
                "probe_configured": False,
                "toolsetter_configured": False,
                "probe_parameters": None,
                "estop_feedback": True,
                "spindle_enable": False,
                "warnings": [],
            },
            "link": {
                "service": "connected",
                "linuxcnc": "connected",
                "linuxcnc_failure": None,
                "hostmot2": "sim",
                "modbus": "sim",
            },
            "unavailable_functions": [],
            "release": dict(NO_RELEASE),
            "profile_activation": None,
        }


class _ProgramHandler:
    """Kleines HTTP-Doppel für die beiden M11-Dateiübergänge."""

    def __init__(self) -> None:
        self.blocked = False
        self.saved: list[str] = []

    def ensure_program_write_allowed(self, name: str) -> None:
        if self.blocked:
            raise ProgramWriteBlockedError(f"{name} is running")

    def program_file_saved(self, name: str) -> bool:
        self.saved.append(name)
        return True

    async def execute(self, command: object, client_id: str) -> dict[str, object]:
        del command, client_id
        return {"v": 1, "type": "command.response", "id": "x", "status": "accepted"}

    async def client_disconnected(self, client_id: str) -> None:
        del client_id

    async def close(self) -> None:
        return None

    def drain_error_messages(self) -> list[str]:
        return []
