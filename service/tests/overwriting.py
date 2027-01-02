"""Jemand ersetzt einen gespeicherten Text, den er vorher gesehen hat (ADR-0044)."""

from __future__ import annotations

from core.profile_manager import ProfileManager, ProfileStore
from core.program_store import ProgramNotFoundError, ProgramStore
from core.stored_text import version_at


def replace_program(store: ProgramStore, name: str, text: str) -> None:
    """Ersetze ein gespeichertes Programm, oder lege es an, wenn es noch keines gibt."""
    try:
        seen = version_at(store.path_for(name))
    except ProgramNotFoundError:
        seen = None
    store.put(name, text, seen)


def delete_program(store: ProgramStore, name: str) -> None:
    """Lösche ein gespeichertes Programm."""
    store.delete(name, version_at(store.path_for(name)))


def replace_profile(store: ProfileStore | ProfileManager, name: str, text: str) -> None:
    """Ersetze einen Entwurf."""
    store.put(name, text, store.read_stored(name).version)
