"""Gemeinsame Fixtures für die xoriand-Tests."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def repository_root() -> Path:
    """Gib das Wurzelverzeichnis des Repositorys zurück."""
    return Path(__file__).resolve().parents[2]


@pytest.fixture
def no_other_linuxcnc(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verdecke ein LinuxCNC, das auf dem Entwicklungsrechner gerade läuft.

    Die Aufsicht startet sonst zu Recht nicht. Tests am echten LinuxCNC benutzen das nicht.
    """
    monkeypatch.setattr("core.machine.control.running_instances", dict)


@pytest.fixture
def functions_unlocked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hebe die Sperre aus LP-0 nur im Test auf.

    Der Code hinter der Sperre bleibt so geprüft, bis LP-11 und LP-12 ihn ersetzen.
    Im Betrieb gibt es bewusst keinen Weg, sie aufzuheben.
    """
    monkeypatch.setattr("core.state_machine.UNAVAILABLE_FUNCTIONS", ())
    monkeypatch.setattr("core.commands.UNAVAILABLE_FUNCTIONS", ())
