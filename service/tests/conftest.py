"""Gemeinsame Fixtures für die xoriand-Tests."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def repository_root() -> Path:
    """Gib das Wurzelverzeichnis des Repositorys zurück."""
    return Path(__file__).resolve().parents[2]
