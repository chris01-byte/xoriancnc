"""Laufordner: Jeder Start der Steuerung bekommt seinen eigenen (ADR-0023)."""

from __future__ import annotations

import itertools
import re
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

RUNS_DIRECTORY = "run"
_KEEP_FOR = timedelta(days=30)
_KEEP_AT_LEAST = 5
_NAME_FORMAT = "%Y%m%d-%H%M%S"
_NAME_PATTERN = re.compile(r"(\d{8}-\d{6})(?:-\d+)?")


def create_run_directory(runtime_directory: Path) -> Path:
    """Lege einen neuen, leeren Laufordner an und räume sehr alte weg.

    Der Name ist nie zweimal derselbe. Daran erkennt der Maschinenprozess, dass ein Status
    wirklich zu seinem LinuxCNC gehört und nicht aus liegengebliebenem Speicher stammt.
    """
    runs = runtime_directory.expanduser().resolve() / RUNS_DIRECTORY
    runs.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    _remove_old_runs(runs, now)
    stem = now.strftime(_NAME_FORMAT)
    for suffix in itertools.count(1):
        candidate = runs / (stem if suffix == 1 else f"{stem}-{suffix}")
        try:
            candidate.mkdir()
        except FileExistsError:
            continue
        return candidate
    raise AssertionError("unreachable")


def _remove_old_runs(runs: Path, now: datetime) -> None:
    dated = sorted(
        (datetime.strptime(match[1], _NAME_FORMAT).replace(tzinfo=UTC), entry)
        for entry in runs.iterdir()
        if (match := _NAME_PATTERN.fullmatch(entry.name)) and entry.is_dir()
    )
    for created, entry in dated[:-_KEEP_AT_LEAST]:
        if now - created > _KEEP_FOR:
            shutil.rmtree(entry, ignore_errors=True)
