"""Gemeinsame Fixtures für die xoriand-Tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.starter_double import StarterInAThread


@pytest.fixture(scope="session")
def repository_root() -> Path:
    """Gib das Wurzelverzeichnis des Repositorys zurück."""
    return Path(__file__).resolve().parents[2]


@pytest.fixture
def no_other_linuxcnc(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verdecke ein LinuxCNC, das auf dem Entwicklungsrechner gerade läuft.

    Die Aufsicht startet sonst zu Recht nicht. Tests am echten LinuxCNC benutzen das nicht.
    """
    monkeypatch.setattr("core.machine.starter.running_instances", dict)
    monkeypatch.setattr("core.machine.starter.hal_is_open", bool)
    monkeypatch.setattr("core.simulator.OwnStarter", StarterInAThread)
