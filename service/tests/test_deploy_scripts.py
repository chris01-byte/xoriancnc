"""Verhalten der Deployment-Skripte ohne Zielsystem-Mutation."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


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


def test_update_refuses_a_running_program_before_any_system_mutation(
    repository_root: Path,
    tmp_path: Path,
) -> None:
    """Ein laufendes Programm ist ein harter Sicherheitsblocker für Updates."""
    fake_curl = tmp_path / "curl"
    health_document = (
        '{"v":1,"service":"ready","linuxcnc":"connected",'
        '"link":{"service":"connected","linuxcnc":"connected",'
        '"hostmot2":"sim","modbus":"sim"},"program_state":"running"}'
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
    assert "running" in result.stderr
