"""Tests für die Verdrahtung des produktiven Service-Zusammenbaus."""

from __future__ import annotations

from pathlib import Path

import pytest

from api.status_stream import StatusWebSocketServer
from xoriand.app import RuntimeSupervisor, main


def test_a_busy_port_ends_the_service_before_linuxcnc_starts(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: Ein zweiter Service darf dem ersten nicht das LinuxCNC beenden.

    Das Startskript räumt jedes laufende LinuxCNC weg, auch eines, das gerade fährt.
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<main></main>", encoding="utf-8")
    started: list[str] = []

    async def occupied(_server: StatusWebSocketServer) -> None:
        raise OSError("address already in use")

    monkeypatch.setattr(StatusWebSocketServer, "start", occupied)
    monkeypatch.setattr(RuntimeSupervisor, "start", lambda _self: started.append("control"))

    exit_code = main(
        ["--profile", str(repository_root / "profiles" / "sim.toml"), "--ui-directory", str(ui)]
    )

    assert exit_code == 2
    assert started == []
    assert "address already in use" in capsys.readouterr().err
