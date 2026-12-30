"""Was jemand an einer Maschine eingerichtet hat, und wo es liegt (ADR-0030).

Nullpunkte und Werkzeuge gehören zur Maschine und nicht zum Profil. Zwei Profile, die dieselbe
nennen, sind zwei Stände von ihr und teilen sich alles.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import unicodedata
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Final

from config.profile import MachineIdentity, MachineProfile, ProfileWarning
from core.configuration import PARAMETER_FILE_NAME
from core.durable import sync_directory, sync_file
from core.state_machine import COORDINATE_SYSTEMS
from core.tool_table import DEFAULT_TOOL_TABLE_FILENAME, ToolTableError, ToolTableStore
from core.zero_points import ZeroPoints

KNOWN_FILE_NAME: Final = "xoriancnc.known"
"""Was der Bediener davon kennt, siehe :mod:`core.zero_points`."""
_MACHINES: Final = "machines"
_KEPT: Final = (PARAMETER_FILE_NAME, KNOWN_FILE_NAME, DEFAULT_TOOL_TABLE_FILENAME)
_SPELLED_OUT: Final = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
_MOVES_NO_ZERO_POINT: Final = frozenset({"max_velocity_mm_min", "max_accel_mm_s2"})


def folder_of(machine: MachineIdentity, root: Path) -> Path:
    """Nenne den Ordner mit den Daten dieser Maschine unterhalb von ``root``.

    SAFETY: The simulator never shares anything with a real machine, not even under the same name.
    Whoever has made his profile from the one of the simulator would start with its zero points.
    """
    # Zwei Schreibweisen desselben Namens sehen gleich aus und sind es auch.
    name = " ".join(unicodedata.normalize("NFC", machine.name).lower().split())
    kind = "simulator" if machine.is_simulated else "card"
    digest = hashlib.sha256(f"{kind}\n{name}".encode()).hexdigest()[:8]
    readable = re.sub(r"[^a-z0-9]+", "-", name.translate(_SPELLED_OUT))[:40].strip("-")
    return root / _MACHINES / f"{readable or 'maschine'}-{digest}"


def measured_with(profile: MachineProfile) -> str:
    """Kennzeichne alles, wovon abhängt, wo in Maschinenkoordinaten eine Stelle liegt.

    SAFETY: With other steps per millimetre or another reference the same spot has other
    coordinates, and every zero point and the reference height are off.
    """
    axes = {
        name: {key: value for key, value in asdict(axis).items() if key not in _MOVES_NO_ZERO_POINT}
        for name, axis in profile.axes.items()
    }
    return hashlib.sha256(json.dumps(axes, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class MachineFacts:
    """Was an einer Maschine schon eingerichtet ist."""

    name: str
    is_simulated: bool
    tools: int | None = 0
    """So viele Werkzeuge stehen in der Tabelle, ``None``, wenn sie nicht zu lesen ist."""
    systems: tuple[str, ...] = ()
    """In diesen Nullpunktsystemen liegt ein Nullpunkt."""

    @property
    def is_new(self) -> bool:
        """Melde, ob hier noch niemand etwas eingerichtet hat."""
        return self.tools == 0 and not self.systems

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``profile-management.schema.json``."""
        return {
            "name": self.name,
            "new": self.is_new,
            "tools": self.tools,
            "systems": list(self.systems),
        }


def facts_about(machine: MachineIdentity, folder: Path) -> MachineFacts:
    """Sieh nach, was in diesem Ordner liegt. Ändern darf das nichts."""
    try:
        tools: int | None = len(ToolTableStore(folder).snapshot().tools)
    except ToolTableError:
        tools = None
    zero = ZeroPoints()
    with suppress(OSError):
        zero = ZeroPoints.read((folder / PARAMETER_FILE_NAME).read_bytes())
    systems = tuple(COORDINATE_SYSTEMS[system - 1] for system in zero.systems_in_use)
    return MachineFacts(machine.name, machine.is_simulated, tools, systems)


def is_another_machine(new: MachineFacts, in_force: MachineFacts) -> ProfileWarning | None:
    """Warne, wenn ein Profil bei null beginnt, obwohl an der bisherigen etwas eingerichtet ist.

    SAFETY: Whoever has only corrected its name would start from zero points at 0 and without a tool
    (B-30).
    """
    if not new.is_new or in_force.is_new or new.is_simulated != in_force.is_simulated:
        return None
    return ProfileWarning(
        "new_machine",
        "machine.name",
        f"Für die Maschine „{new.name}“ gibt es noch keine Nullpunkte und keine Werkzeuge. Bisher "
        f"gilt „{in_force.name}“. Soll es dieselbe bleiben, im Entwurf wieder diesen Namen "
        "eintragen.",
        in_force.name,
    )


def take_over(folder: Path, sources: Iterable[Path], shared: Path | None = None) -> Path | None:
    """Übernimm für eine Maschine ohne Daten, was eine ältere Fassung je Profil abgelegt hat.

    ``shared`` ist ein Ordner, den sich einmal alle Profile geteilt haben. Zurück kommt der Ordner,
    aus dem etwas kam. Dort bleibt alles liegen: Geht das Update schief, läuft die alte Fassung
    damit weiter.

    SAFETY: All of it or nothing. With the tools and without the zero points the first program would
    start from 0.
    """
    if folder.exists():
        return None
    for source in (*sources, *(() if shared is None else (shared,))):
        # SAFETY: Whose zero points those are nobody knows. Without the note about them the next
        # start asks about each.
        names = _KEPT if source != shared else tuple(n for n in _KEPT if n != KNOWN_FILE_NAME)
        # SAFETY: Whatever stands there, even if it is not a file. Skipped, the machine would begin
        # without a word as if nobody had ever set anything.
        found = [source / name for name in names if os.path.lexists(source / name)]
        if not found:
            continue
        new = folder.with_name(f".{folder.name}.new")
        shutil.rmtree(new, ignore_errors=True)
        new.mkdir(mode=0o700, parents=True)
        for file in found:
            shutil.copyfile(file, new / file.name)
            sync_file(new / file.name)
        with suppress(OSError):  # Nicht jedes Dateisystem kann das.
            sync_directory(new)
        new.rename(folder)
        with suppress(OSError):
            sync_directory(folder.parent)
        return source
    return None
