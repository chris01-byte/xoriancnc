"""Der Wächter der CI: Übersprungen gilt nie als bestanden (B-59)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("tests", "minimum", "complete"),
    [
        ("def test_a(): pass\ndef test_b(): assert False\n", 2, True),
        ("def test_a(): pass\n", 2, False),
        ("import pytest\n@pytest.mark.skip\ndef test_a(): pass\n", 1, False),
        ("import pytest\n@pytest.mark.xfail\ndef test_a(): assert False\n", 1, False),
    ],
    ids=["failed counts as executed", "one is missing", "skipped", "expected to fail"],
)
def test_guard_accepts_only_executed_tests(
    repository_root: Path, tmp_path: Path, tests: str, minimum: int, complete: bool
) -> None:
    """Geprüft wird an echten Berichten der installierten pytest-Version."""
    (tmp_path / "test_sample.py").write_text(tests, encoding="utf-8")
    report = tmp_path / "report.xml"
    command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", f"--junitxml={report}"]
    subprocess.run([*command, str(tmp_path)], cwd=tmp_path, capture_output=True, check=False)

    result = _guard(repository_root, report, minimum)

    assert (result.returncode == 0) is complete, result.stdout + result.stderr


def test_guard_rejects_a_missing_report(repository_root: Path, tmp_path: Path) -> None:
    """Bricht pytest vorzeitig ab, gibt es keinen Bericht und damit keinen Nachweis."""
    result = _guard(repository_root, tmp_path / "missing.xml", 1)

    assert result.returncode == 1
    assert "nicht lesbar" in result.stderr


def _guard(repository_root: Path, report: Path, minimum: int) -> subprocess.CompletedProcess[str]:
    script = repository_root / "tools" / "require_integration_tests.py"
    return subprocess.run(
        [sys.executable, str(script), str(report), "--minimum", str(minimum)],
        capture_output=True,
        text=True,
        check=False,
    )
