"""HTTP-Tests für Kiosk-Bereitschaft und das vom Service ausgelieferte UI."""

from __future__ import annotations

import asyncio
from pathlib import Path

from aiohttp import ClientSession

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from tests.fakes import FakeMachineControl


def test_health_endpoint_reports_ready_and_disconnected_linuxcnc() -> None:
    """Health ist für den Kiosk nur bei verbundenem LinuxCNC erfolgreich."""
    ready, disconnected = asyncio.run(_health_documents())
    validator = ApiSchemaValidator()

    assert ready[0] == 200
    validator.validate_health(ready[1])
    assert ready[1]["service"] == "ready"
    assert ready[1]["linuxcnc"] == "connected"

    assert disconnected[0] == 503
    validator.validate_health(disconnected[1])
    assert disconnected[1]["service"] == "degraded"
    assert disconnected[1]["linuxcnc"] == "disconnected"


def test_service_hosts_ui_index_and_asset_from_the_same_port(tmp_path: Path) -> None:
    """Der Produktions-Build braucht weder Vite noch einen zweiten Netzwerk-Port."""
    asyncio.run(_static_files_are_served(tmp_path))


async def _health_documents() -> tuple[
    tuple[int, dict[str, object]], tuple[int, dict[str, object]]
]:
    source = _HealthSource()
    server = StatusWebSocketServer(source, ApiSchemaValidator(), host="127.0.0.1", port=0)
    await server.start()
    try:
        base_url = f"http://127.0.0.1:{server.bound_port}/api/v1/health"
        async with ClientSession() as session:
            ready_response = await session.get(base_url)
            ready = (ready_response.status, await ready_response.json())
            source.linuxcnc = "disconnected"
            disconnected_response = await session.get(base_url)
            disconnected = (disconnected_response.status, await disconnected_response.json())
    finally:
        await server.close()
    return ready, disconnected


async def _static_files_are_served(tmp_path: Path) -> None:
    ui_directory = tmp_path / "dist"
    assets_directory = ui_directory / "assets"
    assets_directory.mkdir(parents=True)
    (ui_directory / "index.html").write_text("<main>XorianCNC</main>", encoding="utf-8")
    (assets_directory / "app.js").write_text("console.log('xorian');", encoding="utf-8")
    server = StatusWebSocketServer(
        _HealthSource(),
        ApiSchemaValidator(),
        host="127.0.0.1",
        port=0,
        static_directory=ui_directory,
    )
    await server.start()
    try:
        base_url = f"http://127.0.0.1:{server.bound_port}"
        async with ClientSession() as session:
            index = await session.get(f"{base_url}/")
            asset = await session.get(f"{base_url}/assets/app.js")
            health = await session.get(f"{base_url}/api/v1/health")
            assert index.status == 200
            assert await index.text() == "<main>XorianCNC</main>"
            assert index.headers["Cache-Control"] == "no-cache"
            assert asset.status == 200
            assert await asset.text() == "console.log('xorian');"
            assert asset.headers["Cache-Control"] == "public, max-age=31536000, immutable"
            assert health.status == 200
    finally:
        await server.close()


class _HealthSource:
    def __init__(self) -> None:
        self.linuxcnc = "connected"
        self._control = FakeMachineControl()

    def snapshot(self) -> dict[str, object]:
        snapshot = self._control.snapshot()
        link = dict(snapshot["link"])
        link["linuxcnc"] = self.linuxcnc
        snapshot["link"] = link
        return snapshot
