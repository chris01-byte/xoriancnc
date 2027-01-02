"""Lebenszeichen an systemd: Ein Service, der hängt, darf nicht für immer hängen."""

from __future__ import annotations

import asyncio
import socket
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from xoriand.lifesign import HANGS_AFTER_SECONDS, give_lifesigns


@pytest.fixture
def systemd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[socket.socket]:
    """Der Socket, an dem systemd zuhört."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as listener:
        listener.bind(str(tmp_path / "notify"))
        listener.setblocking(False)
        monkeypatch.setenv("NOTIFY_SOCKET", str(tmp_path / "notify"))
        monkeypatch.setenv("WATCHDOG_USEC", "60000000")
        yield listener


def _heard(listener: socket.socket) -> list[str]:
    messages = []
    while True:
        try:
            messages.append(listener.recv(4096).decode())
        except BlockingIOError:
            return messages


def test_systemd_hears_from_a_service_that_runs(systemd: socket.socket) -> None:
    """# SAFETY: Hing er, wirkte „Stopp“ nicht mehr, und niemand beendete ihn. Im Versuch fuhr eine
    Achse 45 s weiter."""

    async def scenario() -> tuple[list[str], list[str], list[str]]:
        signs = asyncio.create_task(give_lifesigns(0.2))
        await asyncio.sleep(0.3)
        running = _heard(systemd)
        time.sleep(0.3)  # Hier hängt die Schleife.
        hanging = _heard(systemd)
        await asyncio.sleep(0.1)
        signs.cancel()
        return running, hanging, _heard(systemd)

    running, hanging, afterwards = asyncio.run(scenario())
    # In der Unit steht eine längere Frist, damit auch ein langsamer Start gelingt.
    assert running[0] == "WATCHDOG_USEC=200000\nWATCHDOG=1"
    assert set(running[1:]) == {"WATCHDOG=1"}
    assert hanging == []
    assert afterwards


def test_without_systemd_nobody_waits_for_a_sign(monkeypatch: pytest.MonkeyPatch) -> None:
    """So läuft der Service im Terminal."""
    monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
    asyncio.run(asyncio.wait_for(give_lifesigns(), 1.0))

    monkeypatch.setenv("NOTIFY_SOCKET", "/nowhere")
    monkeypatch.delenv("WATCHDOG_USEC", raising=False)
    asyncio.run(asyncio.wait_for(give_lifesigns(), 1.0))


def test_a_deaf_systemd_does_not_stop_the_signs(
    systemd: socket.socket, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Sonst beendete ein einziger Fehler einen gesunden Service."""

    async def scenario() -> list[str]:
        monkeypatch.setenv("NOTIFY_SOCKET", str(tmp_path / "later"))
        signs = asyncio.create_task(give_lifesigns(0.1))
        await asyncio.sleep(0.1)
        (tmp_path / "notify").rename(tmp_path / "later")
        await asyncio.sleep(0.1)
        signs.cancel()
        return _heard(systemd)

    assert asyncio.run(scenario())[0].startswith("WATCHDOG_USEC=100000\n")


def test_the_limit_leaves_room_for_every_usual_delay() -> None:
    assert 5.0 <= HANGS_AFTER_SECONDS <= 15.0
