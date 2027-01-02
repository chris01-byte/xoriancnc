"""Jemand ersetzt einen gespeicherten Text, den er vorher gesehen hat (ADR-0044)."""

from __future__ import annotations

from core.profile_manager import ProfileManager, ProfileStore
from core.program_store import ProgramStore
from core.stored_text import version_at


def replace_program(store: ProgramStore, name: str, text: str) -> None:
    """Ersetze ein gespeichertes Programm."""
    store.put(name, text, version_at(store.path_for(name)))


def replace_profile(store: ProfileStore | ProfileManager, name: str, text: str) -> None:
    """Ersetze einen Entwurf."""
    store.put(name, text, store.read_stored(name).version)
