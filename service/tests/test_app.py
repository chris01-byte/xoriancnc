"""Tests für die Verdrahtung des produktiven Service-Zusammenbaus."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from api.status_stream import StatusWebSocketServer
from core.preview import PreviewContext
from core.program_store import ProgramStore
from xoriand.app import RuntimeSupervisor, _preview_provider, _program_resolver, main


def test_program_resolver_returns_only_a_store_authorized_path(tmp_path: Path) -> None:
    """Der App-Zusammenbau zählt Zeilen, ohne freie Dateipfade zu akzeptieren."""
    store = ProgramStore(tmp_path / "programs")
    store.put("nut.ngc", "G21\nM2\n")
    resolver = _program_resolver(store)

    definition = resolver("nut.ngc")

    assert definition.name == "nut.ngc"
    assert definition.path == tmp_path / "programs" / "nut.ngc"
    assert definition.total_lines == 2
    with pytest.raises(FileNotFoundError):
        resolver("missing.ngc")


def test_preview_provider_captures_machine_context_before_rendering_in_a_worker() -> None:
    """Die HTTP-Vorschau erhält den WCS-/Werkzeug-Schnappschuss vom Runtime-Adapter."""
    runtime = _Runtime()
    preview = _Preview()

    document = asyncio.run(
        _preview_provider(runtime, preview)(
            "nut.ngc", Path("/programs/nut.ngc"), max_deviation_mm=0.1
        )
    )

    assert document == {"v": 1}
    assert runtime.calls == 1
    assert preview.arguments == (
        "nut.ngc",
        Path("/programs/nut.ngc"),
        0.1,
        runtime.context,
    )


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


class _Runtime:
    def __init__(self) -> None:
        self.calls = 0
        self.context = PreviewContext(active_wcs="g55")

    def preview_context(self) -> PreviewContext:
        self.calls += 1
        return self.context


class _Preview:
    def __init__(self) -> None:
        self.arguments: tuple[str, Path, float, PreviewContext] | None = None

    def generate(
        self,
        name: str,
        path: Path,
        *,
        max_deviation_mm: float,
        context: PreviewContext,
    ) -> dict[str, object]:
        self.arguments = (name, path, max_deviation_mm, context)
        return {"v": 1}
