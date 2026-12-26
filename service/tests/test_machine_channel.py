"""Kanal und Prozessaufsicht an echten Sockets und echten Prozessen, ohne LinuxCNC."""

from __future__ import annotations

import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from core.machine.channel import SOCKET_TYPE, MessageChannel
from core.machine.supervision import ProcessWatch, running_instances


@pytest.fixture
def channels() -> Iterator[tuple[MessageChannel, MessageChannel]]:
    """Zwei verbundene Enden derselben Verbindung."""
    left, right = socket.socketpair(socket.AF_UNIX, SOCKET_TYPE)
    pair = MessageChannel(left), MessageChannel(right)
    yield pair
    for channel in pair:
        channel.close()


def test_transmits_whole_messages_in_order(
    channels: tuple[MessageChannel, MessageChannel],
) -> None:
    """Jedes Paket ist genau eine Nachricht, auch wenn mehrere warten."""
    service, process = channels

    service.send({"type": "command", "id": "1", "name": "enable"})
    service.send({"type": "command", "id": "2", "name": "enable"})

    assert [message["id"] for message in process.receive()] == ["1", "2"]
    assert process.receive() == []
    assert process.closed is False


def test_a_stuck_reader_loses_status_but_no_event(
    channels: tuple[MessageChannel, MessageChannel],
) -> None:
    """Hängt der Service, wartet der Maschinenprozess nicht. Ereignisse kommen später an."""
    service, process = channels

    started = time.monotonic()
    for number in range(10_000):
        process.send({"type": "status", "number": number}, droppable=True)
    process.send({"type": "event", "name": "release_lost"})
    process.send({"type": "event", "name": "control_failed"})
    assert time.monotonic() - started < 2.0

    received = service.receive()
    process.flush()
    received += service.receive()
    assert len(received) < 10_000
    assert [m["name"] for m in received if m["type"] == "event"] == [
        "release_lost",
        "control_failed",
    ]


def test_notices_the_end_of_the_other_side(
    channels: tuple[MessageChannel, MessageChannel],
) -> None:
    """# SAFETY: Am Ende der Verbindung erkennt der Maschinenprozess den Tod des Service."""
    service, process = channels
    service.send({"type": "command", "id": "1", "name": "enable"})

    service.close()

    assert len(process.receive()) == 1
    assert process.closed is True
    process.send({"type": "event"})  # darf nicht scheitern


def test_watches_only_the_processes_of_its_own_ini(tmp_path: Path) -> None:
    """Ein fremdes LinuxCNC auf demselben Rechner täuscht keine Bereitschaft vor."""
    own, foreign = tmp_path / "own.ini", tmp_path / "foreign.ini"
    with _process(tmp_path, "milltask", foreign), _process(tmp_path, "io", own) as io:
        watch = ProcessWatch(str(own), ("milltask", "io"))
        assert _until(lambda: watch.find() == ("milltask",))

        with _process(tmp_path, "milltask", own):
            assert _until(lambda: watch.find() == ())
            assert watch.ended() == ()

            io.kill()
            # Ohne wait() bleibt er als Zombie stehen, wie die Kinder des Startskripts.
            assert _until(lambda: watch.ended() == ("io",))
        watch.close()


def test_names_the_ini_of_every_running_linuxcnc(tmp_path: Path) -> None:
    """Der Service erkennt vor dem Start, wessen LinuxCNC noch läuft."""
    ini = tmp_path / "machine.ini"
    with _process(tmp_path, "milltask", ini) as process:
        assert _until(lambda: running_instances().get(process.pid) == str(ini))
    assert process.pid not in running_instances()


class _process:  # noqa: N801
    """Ein echter Prozess, der heißt und aussieht wie einer von LinuxCNC."""

    def __init__(self, directory: Path, name: str, ini: Path) -> None:
        script = directory / name
        if not script.exists():
            script.write_text("#!/bin/sh\nwhile :; do sleep 0.05; done\n", encoding="utf-8")
            script.chmod(0o755)
        self._arguments = [str(script), "-ini", str(ini)]

    def __enter__(self) -> subprocess.Popen[bytes]:
        self._process = subprocess.Popen(self._arguments)
        return self._process

    def __exit__(self, *_: object) -> None:
        self._process.kill()
        self._process.wait()


def _until(condition, seconds: float = 3.0) -> bool:  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False
