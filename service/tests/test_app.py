"""Tests für die Verdrahtung des produktiven Service-Zusammenbaus."""

from __future__ import annotations

import asyncio
import functools
import os
import re
import resource
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest
from websockets.asyncio.client import connect

from api.access_key import load_or_create_key
from api.status_stream import StatusWebSocketServer
from tests.visitors import log_in
from xoriand import app
from xoriand.app import RuntimeSupervisor, _allow_open_files, main, run_service


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Ein leeres Benutzerkonto. Was der Service an den Rechten ändert, gilt nur für diesen Test."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr("core.program_store.DEFAULT_PROGRAM_DIRECTORY", tmp_path / "programs")
    monkeypatch.setattr("core.profile_manager.DEFAULT_PROFILE_DIRECTORY", tmp_path / "profiles")
    before = os.umask(0o022)
    os.umask(before)
    yield tmp_path
    os.umask(before)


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


@pytest.mark.parametrize(
    ("limits", "raised"),
    [
        ((1024, 524_288), (4096, 524_288)),
        ((1024, resource.RLIM_INFINITY), (4096, resource.RLIM_INFINITY)),
        ((1024, 2048), (2048, 2048)),
        ((8192, 524_288), None),
        ((resource.RLIM_INFINITY, resource.RLIM_INFINITY), None),
    ],
)
def test_a_rush_of_connections_finds_enough_open_files(
    monkeypatch: pytest.MonkeyPatch, limits: tuple[int, int], raised: tuple[int, int] | None
) -> None:
    """Bis der Server überzählige Verbindungen schließt, braucht jede eine Dateinummer."""
    changes: list[tuple[int, int]] = []
    monkeypatch.setattr(resource, "getrlimit", lambda _what: limits)
    monkeypatch.setattr(resource, "setrlimit", lambda _what, new: changes.append(new))

    _allow_open_files(4096)

    assert changes == ([] if raised is None else [raised])


@pytest.mark.parametrize("is_terminal", [True, False], ids=["at a terminal", "as a service"])
def test_only_somebody_at_the_terminal_sees_the_key(
    repository_root: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    is_terminal: bool,
) -> None:
    """# SAFETY: Mit der Adresse kann jeder bedienen. Im Systemjournal läsen sie auch andere Konten.

    Die Startseite führt in jedem Fall zur laufenden Oberfläche.
    """
    caplog.set_level("INFO")
    (home / "ui").mkdir()
    (home / "ui" / "index.html").write_text("<main></main>", encoding="utf-8")
    monkeypatch.setattr(RuntimeSupervisor, "start", lambda _self: None)
    anywhere = functools.partial(StatusWebSocketServer, port=0, network_port=0)
    monkeypatch.setattr(app, "StatusWebSocketServer", anywhere)
    monkeypatch.setattr("sys.stdout.isatty", lambda: is_terminal)
    page = home / ".xoriancnc" / "access" / "start.html"

    async def scenario() -> str:
        running = asyncio.create_task(
            run_service(
                repository_root / "profiles" / "sim.toml",
                ui_directory=home / "ui",
                lan_access_config_path=home / "lan-access.toml",
            )
        )
        try:
            async with asyncio.timeout(10.0):
                while not page.exists():
                    await asyncio.sleep(0.02)
            text = page.read_text(encoding="utf-8")
            target = re.search(r"url=http://(127\.0\.0\.1:\d+)/#key=([\w-]+)", text)
            assert target is not None
            async with connect(f"ws://{target[1]}/ws") as websocket:
                await log_in(websocket, target[2])
            await asyncio.sleep(0.1)
            return target[2]
        finally:
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)

    key = asyncio.run(scenario())
    output = capsys.readouterr()
    assert (f"/#key={key}" in output.out) == is_terminal
    assert key not in output.err + caplog.text
    log = "".join(path.read_text("utf-8") for path in (home / ".xoriancnc" / "log").iterdir())
    assert "start.html" in log and key not in log


def test_the_address_can_be_shown_again(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Wer das Fenster geschlossen hat, braucht den Service nicht neu zu starten."""
    assert main(["--show-link"]) == 2
    assert "kein gültiger Zugangsschlüssel" in capsys.readouterr().err

    key = load_or_create_key(home / ".xoriancnc" / "access")
    assert main(["--show-link"]) == 0
    assert capsys.readouterr().out == f"http://127.0.0.1:8400/#key={key}\n"


def test_without_a_key_the_service_does_not_start(
    repository_root: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Sonst liefe eine Maschine, die niemand anhalten kann."""
    (home / "ui").mkdir()
    (home / "ui" / "index.html").write_text("<main></main>", encoding="utf-8")
    (home / ".xoriancnc").mkdir()
    (home / ".xoriancnc" / "access").write_text("im Weg", encoding="utf-8")
    profile = str(repository_root / "profiles" / "sim.toml")

    assert main(["--profile", profile, "--ui-directory", str(home / "ui")]) == 2
    assert "Zugangsschlüssel lässt sich nicht" in capsys.readouterr().err


def test_other_accounts_see_nothing_of_the_service(repository_root: Path, home: Path) -> None:
    """Auch LinuxCNC erbt das. Sein gemeinsamer Speicher nimmt sonst von anderen Kommandos an."""
    run = home / "run"
    profile = str(repository_root / "profiles" / "sim.toml")

    assert main(["--profile", profile, "--generate-only", "--runtime-directory", str(run)]) == 0
    modes = {stat.S_IMODE(path.lstat().st_mode) for path in (run, *run.rglob("*"))}
    assert modes and not [mode for mode in modes if mode & 0o077 and mode != 0o777]
