"""Fassungen gespeicherter Texte: Niemand ersetzt, was er nicht gesehen hat (ADR-0044)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final


class UnseenTextError(RuntimeError):
    """Unter diesem Namen steht ein anderer Text als der, um den es dem Absender geht."""

    reason: Final = "text_outdated"

    def __init__(self, name: str, version: str | None, *, is_named: bool, verb: str) -> None:
        if version is None:
            text = f"„{name}“ gibt es nicht mehr."
        elif is_named:
            text = f"„{name}“ ist inzwischen geändert. Bitte ansehen und dann noch einmal {verb}."
        elif verb == "löschen":
            text = f"Zum Löschen von „{name}“ ist die Fassung zu nennen, die man gesehen hat."
        else:
            text = (
                f"„{name}“ gibt es schon, mit einem anderen Text. Zum Ersetzen ist die Fassung zu "
                "nennen, die man gesehen hat."
            )
        super().__init__(text)
        self.version = version
        """Die Fassung, die jetzt dort steht. ``None``: Dort steht nichts."""
        self.is_named = is_named
        """Der Absender hat eine Fassung genannt, nur nicht diese."""


@dataclass(frozen=True)
class StoredText:
    """Ein Text und die Fassung, in der er gerade dort steht."""

    text: str
    version: str

    @classmethod
    def of(cls, content: bytes) -> StoredText:
        """Lies ihn aus der Datei. Zeilenenden aus Windows sind im Text einfache, in der Fassung
        zählen sie."""
        text = re.sub(r"\r\n?", "\n", content.decode("utf-8"))
        return cls(text, hashlib.sha256(content).hexdigest())


def version_of(text: str) -> str:
    """Nenne die Fassung dieses Textes."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def version_at(path: Path) -> str | None:
    """Nenne die Fassung dessen, was dort liegt, auch wenn es kein lesbarer Text ist. ``None``:
    Dort liegt nichts."""
    try:
        with path.open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest()
    except FileNotFoundError:
        return None


def is_to_write(name: str, path: Path, text: str, seen: str | None) -> bool:
    """Melde, ob dieser Text noch zu schreiben ist. Steht er dort schon, ist nichts zu tun: Beim
    ersten Mal ging nur die Antwort verloren.

    ``seen`` ist die Fassung, die der Absender ersetzen will. ``None``: Er will nur anlegen.

    SAFETY: The caller holds a lock from here until the text is written. Otherwise two devices
    would both find what they have seen, and the second would take the work of the first away.
    """
    current = version_at(path)
    if current == version_of(text):
        return False
    if current != seen:
        raise UnseenTextError(name, current, is_named=seen is not None, verb="speichern")
    return True


def readable_version_at(path: Path) -> str | None:
    """Nenne die Fassung dessen, was dort liegt. ``None``: Dort liegt nichts, oder die Platte gibt
    es nicht her."""
    try:
        return version_at(path)
    except OSError:
        return None


def require_seen(name: str, path: Path, seen: str | None) -> None:
    """Wirf ``UnseenTextError``, wenn dort etwas anderes liegt als diese Fassung. Was die Platte
    nicht hergibt, hat niemand je gesehen, und es lässt sich trotzdem löschen.

    SAFETY: The caller holds the same lock as for writing.
    """
    current = readable_version_at(path)
    if current is not None and current != seen:
        raise UnseenTextError(name, current, is_named=seen is not None, verb="löschen")
