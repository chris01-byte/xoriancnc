"""Der Auftrag: alles, womit LinuxCNC beginnt, so wie es der Service dem Starter schickt (ADR-0033).

SAFETY: Only what somebody entered, never a file that LinuxCNC would run. The starter has the right
to start the realtime part, and that runs with the rights of the system. So it checks everything
here again and writes INI and HAL itself.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from config.profile import MachineProfile, checked_profile
from core.errors import SimulatorRuntimeError

_NUMBER: Final = r"[+-]?\d{1,9}(?:\.\d{0,12})?(?:[eE][+-]?\d{1,2})?"
_PARAMETER_LINE: Final = re.compile(rf"\d{{1,5}}[ \t]+{_NUMBER}[ \t]*")
_TOOL_LINE: Final = re.compile(rf"[ \t]*(?:[A-Z]{_NUMBER}[ \t]*)*(?:;[^\x00-\x08\x0a-\x1f]*)?\r?")


@dataclass(frozen=True)
class StartOrder:
    """Ein Auftrag, LinuxCNC zu starten."""

    profile: Mapping[str, Any]
    """Inhalt des Profils, siehe ``MachineProfile.document``."""
    tool_table: str
    last_tools: tuple[int, ...] = ()
    """Eines davon steckte zuletzt. Leer: Das weiß niemand."""
    parameters: str = ""

    def as_text(self) -> bytes:
        """Liefere die Form aus ``machine-start.schema.json``."""
        document = {
            "v": 1,
            "profile": self.profile,
            "tool_table": self.tool_table,
            "last_tools": list(self.last_tools),
            "parameters": self.parameters,
        }
        return json.dumps(document, ensure_ascii=False).encode("utf-8")

    @classmethod
    def from_text(cls, content: bytes) -> StartOrder:
        """Lies einen Auftrag und lehne alles ab, was keiner ist."""
        try:
            document = json.loads(content)
            order = cls(
                dict(document["profile"]),
                _text(document["tool_table"]),
                tuple(int(number) for number in document["last_tools"]),
                _text(document["parameters"]),
            )
        except (ValueError, KeyError, TypeError) as error:
            raise SimulatorRuntimeError("Der Auftrag an den Starter ist unlesbar.") from error
        check_tool_table(order.tool_table)
        for number, line in enumerate(order.parameters.splitlines(), start=1):
            if line and not _PARAMETER_LINE.fullmatch(line):
                raise SimulatorRuntimeError(f"Zeile {number} der Nullpunkte ist unlesbar.")
        return order

    def checked_profile(self) -> MachineProfile:
        """Prüfe das Profil genauso wie der Service, bevor daraus INI und HAL entstehen."""
        return checked_profile(dict(self.profile), Path("profile.toml"))


def check_tool_table(text: str) -> None:
    """Lehne eine Werkzeugdatei ab, in der etwas anderes steht als Zahlen und Kommentare."""
    for number, line in enumerate(text.split("\n"), start=1):
        if not _TOOL_LINE.fullmatch(line):
            raise SimulatorRuntimeError(f"Zeile {number} der Werkzeugdatei ist unlesbar.")


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError
    return value
