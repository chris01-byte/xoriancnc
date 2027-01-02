"""Findet G-Code, der über die Maschine hinausgreift: Dateien schreiben, Befehle ausführen (B-73).

SAFETY: LinuxCNC expands the name of a subprogram (``o<…>``) with ``wordexp``, so a program can run
any command of this computer. Every text has to pass here before an interpreter of LinuxCNC reads
it, on the machine as well as in the preview.

Geprüft wird bewusst grob. Lieber fällt eine harmlose Zeile auf als eine gefährliche nicht.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Final

# LinuxCNC überliest Leerzeichen und Großschreibung, außer in Kommentaren. Hier gilt es überall.
_IGNORED: Final = re.compile(r"[ \t\r\v\f]+")
_SUBPROGRAM_NAME: Final = re.compile(r"o<([^>\n]*)")
_HARMLESS_NAME: Final = re.compile(r"[a-z0-9_.-]+")
_FORBIDDEN: Final = (
    (
        re.compile(r"[(;](?:logopen|logappend|probeopen)"),
        "Sie schreibt eine Datei (LOGOPEN, LOGAPPEND oder PROBEOPEN).",
    ),
    (re.compile(r"[(;](?:py,|pyrun,|pyreload)"), "Sie führt Python-Code aus."),
)
_BAD_NAME: Final = (
    "Der Name des Unterprogramms enthält Zeichen, die LinuxCNC als Befehl des Rechners oder als "
    "Pfad deutet. Erlaubt sind Buchstaben, Ziffern, Punkt, Strich und Unterstrich. Ist es nur ein "
    "Kommentar, hilft es, „<“ dort durch ein Wort zu ersetzen, etwa „unter 500“."
)


def first_unsafe_line(text: str) -> tuple[int, str] | None:
    """Nenne die erste Zeile, die LinuxCNC nie bekommen darf, und den Grund."""
    compact = _IGNORED.sub("", text).lower()
    place, reason = min(_findings(compact), default=(0, None))
    # Nur hier endet für LinuxCNC eine Zeile. ``splitlines`` trennt an mehr Stellen.
    return (compact.count("\n", 0, place) + 1, reason) if reason is not None else None


def _findings(compact: str) -> Iterator[tuple[int, str]]:
    for pattern, reason in _FORBIDDEN:
        match = pattern.search(compact)
        if match is not None:
            yield match.start(), reason
    for match in _SUBPROGRAM_NAME.finditer(compact):
        if not _HARMLESS_NAME.fullmatch(match[1]):
            yield match.start(), _BAD_NAME
            return
