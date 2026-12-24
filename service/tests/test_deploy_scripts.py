"""Verhalten der Deployment-Skripte ohne Zielsystem-Mutation."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import get_args

import pytest

from core.state_machine import Activity


@pytest.fixture
def degraded_service() -> Iterator[str]:
    """Ein Service, der läuft, dessen Steuerung aber ausgefallen ist: Health liefert 503."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(503)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/api/v1/health"
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize(("goal", "expected"), [("ready", 1), ("reachable", 0), ("fertig", 2)])
def test_kiosk_starts_without_a_control_but_an_update_does_not_count_as_done(
    repository_root: Path, degraded_service: str, goal: str, expected: int
) -> None:
    """Der Kiosk muss zeigen, warum die Steuerung fehlt. Ein Update verlangt mehr."""
    assert _wait_for_health(repository_root, degraded_service, goal) == expected


def test_nobody_waits_for_a_missing_service_forever(repository_root: Path) -> None:
    """Ohne Service ist auch die Oberfläche nicht erreichbar."""
    assert _wait_for_health(repository_root, "http://127.0.0.1:1/", "reachable") == 1


def test_only_the_kiosk_is_content_with_a_reachable_service(repository_root: Path) -> None:
    """Die beiden Aufrufer benutzen das richtige Ziel."""
    (kiosk,) = (repository_root / "deploy" / "systemd").glob("*kiosk*")
    update = (repository_root / "deploy" / "update.sh").read_text(encoding="utf-8")
    assert "/api/v1/health 60 reachable" in kiosk.read_text(encoding="utf-8")
    assert "reachable" not in update


def _wait_for_health(repository_root: Path, url: str, goal: str) -> int:
    return subprocess.run(
        ["bash", "deploy/wait-for-health.sh", url, "1", goal],
        cwd=repository_root,
        check=False,
        capture_output=True,
        env={key: value for key, value in os.environ.items() if "proxy" not in key.lower()},
    ).returncode


def test_systemd_never_kills_the_realtime_part_with_the_service(repository_root: Path) -> None:
    """# SAFETY: Nach einem Absturz des Service braucht der Maschinenprozess Zeit zum Bremsen.

    Mit ``KillMode=mixed`` tötet systemd sofort alles. Am echten LinuxCNC endete die Achse dann
    ohne Rampe, und Freigabe und Spindelausgang blieben im HAL auf „an" stehen.
    """
    unit = (repository_root / "deploy/systemd/xoriand.service").read_text("utf-8").splitlines()

    assert [line for line in unit if line.startswith("KillMode=")] == ["KillMode=process"]


def test_install_dry_run_lists_prerequisites_and_actions(repository_root: Path) -> None:
    """Der Pflicht-Trockenlauf bleibt auch ohne LinuxCNC erfolgreich und schreibfrei."""
    result = subprocess.run(
        ["bash", "deploy/install.sh", "--dry-run"],
        cwd=repository_root,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert "Trockenlauf" in result.stdout
    assert "CHECK linuxcnc:" in result.stdout
    assert "systemctl restart xoriand.service" in result.stdout
    assert "configure GDM autologin" in result.stdout


@pytest.mark.parametrize(
    "activity", [*sorted(set(get_args(Activity)) - {"idle", "off", "estop"}), "etwas Neues"]
)
def test_update_refuses_a_busy_machine_before_any_system_mutation(
    repository_root: Path, tmp_path: Path, activity: str
) -> None:
    """# SAFETY: Auch eine Pause, ein Jog oder etwas Unbekanntes verhindert das Update."""
    fake_curl = tmp_path / "curl"
    health_document = (
        '{"v":1,"service":"ready","linuxcnc":"connected",'
        '"link":{"service":"connected","linuxcnc":"connected",'
        '"hostmot2":"sim","modbus":"sim"},"activity":"' + activity + '"}'
    )
    fake_curl.write_text(
        "#!/usr/bin/env bash\nprintf '%s' '" + health_document + "'\n",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)
    environment = os.environ | {"CURL_BIN": str(fake_curl), "PYTHON_BIN": sys.executable}

    result = subprocess.run(
        ["bash", "deploy/update.sh"],
        cwd=repository_root,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert "Update verweigert" in result.stderr
    assert activity in result.stderr
