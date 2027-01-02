"""Welche Version von XorianCNC hier läuft (ADR-0033)."""

from __future__ import annotations

import json
from collections.abc import Iterable
from contextlib import suppress
from pathlib import Path
from typing import Final

from xoriand import __version__

RELEASE_FILE: Final = "release.json"
"""Liegt im Ordner jeder installierten Version. Die Installation schreibt sie."""
_FAILED_UPDATE: Final = "update-failed.txt"
"""Liegt neben diesen Ordnern, von einem gescheiterten Update bis zum nächsten, das gelingt."""


def release_of(places: Iterable[Path]) -> str:
    """Lies den Namen der Version aus der ersten dieser Dateien, die es gibt.

    In einem Ordner, aus dem jemand entwickelt, gibt es keine. Dort steht nur die Nummer.
    """
    for place in places:
        with suppress(OSError, ValueError, KeyError, TypeError):
            return str(json.loads(place.read_text(encoding="utf-8"))["name"])
    return f"{__version__}-dev"


def failed_update(places: Iterable[Path]) -> str | None:
    """Nenne, warum die letzte neue Version nicht blieb.

    Sonst wüsste es nur, wer beim Update am Textbildschirm saß.
    """
    for place in places:
        if place.is_file():
            with suppress(OSError, UnicodeDecodeError):
                note = place.parent.parent / _FAILED_UPDATE
                return note.read_text(encoding="utf-8").strip() or None
            return None
    return None
