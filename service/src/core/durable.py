"""Was eine Datei braucht, um einen Stromausfall zu überstehen."""

from __future__ import annotations

import os
from pathlib import Path


def sync_file(path: Path) -> None:
    """Warte, bis der Inhalt dieser Datei auf der Platte ist."""
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def sync_directory(directory: Path) -> None:
    """Sichere, welche Dateien in diesem Ordner stehen und wie sie heißen.

    Erst danach gilt auch ein Umbenennen, sonst bis zu 5 s lang noch die alte Datei. Nicht jedes
    Dateisystem kann das, dann scheitert es mit ``OSError``.
    """
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
