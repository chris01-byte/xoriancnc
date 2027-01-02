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
from collections.abc import Iterable, Mapping
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Final

from config.profile import (
    AxisProfile,
    MachineIdentity,
    MachineProfile,
    ProfileWarning,
    SwitchHoming,
)
from core.configuration import PARAMETER_FILE_NAME
from core.durable import sync_directory, sync_file
from core.machine_notes import Notes
from core.parameter_file import MEMORY, folder_in_memory, newest_copy
from core.state_machine import COORDINATE_SYSTEMS
from core.tool_table import DEFAULT_TOOL_TABLE_FILENAME, ToolTableError, ToolTableStore
from core.zero_points import ZeroPoints

KNOWN_FILE_NAME: Final = "xoriancnc.known"
"""Was der Bediener davon kennt, siehe :mod:`core.zero_points`."""
NOTES_FILE_NAME: Final = "xoriancnc.notes"
"""Was sich der Service sonst zur Maschine merkt, siehe :mod:`core.machine_notes`."""
_SETTLED_FILE_NAME: Final = "xoriancnc.taken-over.json"
"""Steht im Ordner einer älteren Fassung, sobald davon nichts mehr zu übernehmen ist."""
_MACHINES: Final = "machines"
_KEPT: Final = (PARAMETER_FILE_NAME, KNOWN_FILE_NAME, DEFAULT_TOOL_TABLE_FILENAME)
_SPELLED_OUT: Final = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def folder_of(machine: MachineIdentity, root: Path) -> Path:
    """Nenne den Ordner mit den Daten dieser Maschine unterhalb von ``root``.

    SAFETY: The simulator never shares anything with a real machine, not even under the same name.
    Whoever has made his profile from the one of the simulator would start with its zero points.
    """
    place = _place_of(machine, root)
    try:
        return place.with_name(place.readlink().name)
    except OSError:
        return place  # Diesen Namen hatte sie immer schon.


def _place_of(machine: MachineIdentity, root: Path) -> Path:
    # Zwei Schreibweisen desselben Namens sehen gleich aus und sind es auch.
    name = " ".join(unicodedata.normalize("NFC", machine.name).lower().split())
    kind = "simulator" if machine.is_simulated else "card"
    digest = hashlib.sha256(f"{kind}\n{name}".encode()).hexdigest()[:8]
    readable = re.sub(r"[^a-z0-9]+", "-", name.translate(_SPELLED_OUT))[:40].strip("-")
    return root / _MACHINES / f"{readable or 'maschine'}-{digest}"


def give_another_name(known: MachineIdentity, machine: MachineIdentity, root: Path) -> None:
    """Lass die Daten der bekannten Maschine auch unter dem neuen Namen gelten.

    Der neue Name zeigt auf denselben Ordner, und der alte bleibt gültig.

    SAFETY: Never a copy. Whoever goes back to the old profile would find the zero points of the day
    on which somebody renamed the machine.
    """
    folder, place = folder_of(known, root), _place_of(machine, root)
    if os.path.lexists(place):
        place.rename(_free_name(place))  # Eingerichtet ist dort nichts.
    place.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    place.symlink_to(folder.name)
    with suppress(OSError):  # Nicht jedes Dateisystem kann das.
        sync_directory(place.parent)


def measured_with(profile: MachineProfile) -> str:
    """Kennzeichne alles, wovon abhängt, wo in Maschinenkoordinaten eine Stelle liegt.

    SAFETY: With other steps per millimetre or another reference the same spot has other
    coordinates, and every zero point and the reference height are off.
    """
    axes = {name: _what_places_it(axis) for name, axis in profile.axes.items()}
    return hashlib.sha256(json.dumps(axes, sort_keys=True).encode()).hexdigest()


def _what_places_it(axis: AxisProfile) -> dict[str, object]:
    """Nenne, was an einer Achse eine Stelle verschieben kann. Wer nur ihre Geschwindigkeit oder das
    Ende ohne Referenzschalter ändert, soll nicht jeden Nullpunkt bestätigen müssen."""
    homing, drive = axis.homing, axis.drive
    if isinstance(homing, SwitchHoming):
        ends = {"minus": axis.travel_min_mm, "plus": axis.travel_max_mm}
        reference: object = [homing.direction, ends[homing.direction], homing.backoff_mm]
    else:
        reference = homing.at_mm
    return {
        "reference": reference,
        "steps": None if drive is None else [drive.steps_per_mm, drive.reverse],
        "switches": {name: asdict(switch) for name, switch in axis.switches.items()},
    }


@dataclass(frozen=True)
class MachineFacts:
    """Was an einer Maschine schon eingerichtet ist."""

    name: str
    is_simulated: bool
    tools: int | None = 0
    """So viele Werkzeuge stehen in der Tabelle, ``None``, wenn sie nicht zu lesen ist."""
    systems: tuple[str, ...] = ()
    """In diesen Nullpunktsystemen liegt ein Nullpunkt."""
    measured_with: str | None = None
    """Mit diesen Achswerten, ``None``, wenn das niemand festgehalten hat."""
    proofs: int = 0
    """So viele Nachweise der Inbetriebnahme gibt es (ADR-0042)."""
    folder: Path | None = field(default=None, compare=False)
    """Hier liegt das alles. Zwei Namen für einen Ordner sind dieselbe Maschine."""

    @property
    def is_new(self) -> bool:
        """Melde, ob hier noch niemand etwas eingerichtet hat."""
        return self.tools == 0 and not self.systems and not self.proofs

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``profile-management.schema.json``."""
        return {
            "name": self.name,
            "new": self.is_new,
            "tools": self.tools,
            "systems": list(self.systems),
            "proofs": self.proofs,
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
    notes = None
    with suppress(OSError):
        notes = Notes.from_text((folder / NOTES_FILE_NAME).read_bytes())
    measured, proofs = (None, 0) if notes is None else (notes.measured_with, len(notes.proofs))
    return MachineFacts(
        machine.name, machine.is_simulated, tools, systems, measured, proofs, folder
    )


def will_measure_otherwise(profile: MachineProfile, facts: MachineFacts) -> ProfileWarning | None:
    """Warne, wenn die Nullpunkte einer Maschine mit anderen Achswerten gemessen sind.

    SAFETY: The next start asks about each of them, and the reference height is gone. Whoever hears
    of that only afterwards has already lost it.
    """
    now = measured_with(profile)
    if not facts.systems or facts.measured_with in (None, now):
        return None
    return ProfileWarning(
        "axes_changed",
        "axes",
        "Die Achsen zählen damit anders als bisher, also liegt vielleicht jeder Nullpunkt daneben. "
        "Danach fragt der Start in jedem Koordinatensystem einmal nach, von davor lässt sich "
        "nichts mehr zurücknehmen, und die Bezugshöhe ist neu zu merken.",
        now[:12],
    )


def is_another_machine(new: MachineFacts, in_force: MachineFacts) -> ProfileWarning | None:
    """Warne, wenn ein Profil bei null beginnt, obwohl an der bisherigen etwas eingerichtet ist,
    oder wenn es einen früheren Namen von ihr nennt.

    SAFETY: Whoever has only corrected its name would start from zero points at 0 and without a tool
    (B-30). Only a human knows whether it is the same machine (``give_another_name``). And whoever
    gives its former name to a new one would find every switch of it proven already (B-432).
    """
    if new.is_simulated != in_force.is_simulated or in_force.is_new:
        return None
    if new.folder is not None and new.folder == in_force.folder and new.name != in_force.name:
        return ProfileWarning(
            "former_name",
            "machine.name",
            f"„{new.name}“ ist ein früherer Name der Maschine „{in_force.name}“. Es gelten "
            "dieselben Nullpunkte, Werkzeuge und Nachweise. Ist es eine andere Maschine, braucht "
            "sie einen eigenen Namen.",
            in_force.name,
        )
    if not new.is_new:
        return None
    return ProfileWarning(
        "new_machine",
        "machine.name",
        f"Für die Maschine „{new.name}“ gibt es noch keine Nullpunkte, keine Werkzeuge und keine "
        f"Nachweise. Bisher gilt „{in_force.name}“.",
        in_force.name,
        asks_for_identity=True,
    )


def older_data_for(folder: Path, old: Path, shared: Path | None = None) -> Path | None:
    """Nenne den Ordner einer älteren Fassung, dessen Daten für diese Maschine zu übernehmen sind.

    ``old`` ist der Ordner, den bis LP-9 das Profil hatte, ``shared`` einer, den sich noch früher
    alle Profile geteilt haben.

    SAFETY: Each of them only once. After the second update the zero points of the first one were
    in force again, and with another name for the machine those of the day of the update (B-298).
    But if the older version has worked on since then, it is the one that knows where the part is.
    That shows in the files. The clock of a computer without a network may be hours behind (B-309),
    and only where nobody has noted them down there is nothing better.
    """
    for source in (old, *(() if shared is None else (shared,))):
        found, settled = _older_files(source, shared), _settled(source)
        if not found or settled == _digests(found):
            continue
        has_worked_on = settled is not None
        is_newer = _last_change(found) > _last_change(_older_files(folder))
        if not folder.exists() or has_worked_on or is_newer:
            return source
    return None


@dataclass(frozen=True)
class TakenOver:
    """Was von einer älteren Fassung kam."""

    source: Path
    before: Path | None = None
    """Hier liegt jetzt, was die Maschine bis dahin hatte. ``None``: Sie hatte noch nichts."""


def take_over(
    folder: Path, old: Path, shared: Path | None = None, memory: Path = MEMORY
) -> TakenOver | None:
    """Übernimm für eine Maschine, was eine ältere Fassung zuletzt abgelegt hat, falls es zählt.

    Im alten Ordner bleibt alles liegen: Geht das Update schief, läuft die alte Fassung damit
    weiter. Hatte die Maschine schon Daten, liegen sie danach daneben, und der nächste Start fragt
    nach jedem Nullpunkt.

    SAFETY: All of it or nothing. With the tools and without the zero points the first program would
    start from 0.
    """
    source, before = older_data_for(folder, old, shared), None
    if source is not None:
        new = folder.with_name(f".{folder.name}.new")
        shutil.rmtree(new, ignore_errors=True)
        new.mkdir(mode=0o700, parents=True)
        for file in _older_files(source, shared):
            # Kam die alte Fassung nicht mehr zum Sichern, liegt ihr letzter Stand im Speicher.
            shutil.copyfile(newest_copy(file, memory), new / file.name)
            sync_file(new / file.name)
        if folder.exists():
            (new / NOTES_FILE_NAME).write_bytes(Notes(is_from_older=True).as_text())
            sync_file(new / NOTES_FILE_NAME)
        with suppress(OSError):  # Nicht jedes Dateisystem kann das.
            sync_directory(new)
        if folder.exists():
            # SAFETY: What is left of it in the memory would win over what comes in now.
            left = folder_in_memory(folder / PARAMETER_FILE_NAME, memory)
            shutil.rmtree(left, ignore_errors=True)
            before = _free_name(folder)
            folder.rename(before)
        new.rename(folder)
        with suppress(OSError):
            sync_directory(folder.parent)
    # Ab jetzt zählt davon nur noch, was die alte Fassung daran ändert.
    for each in (old, *(() if shared is None else (shared,))):
        found = _older_files(each, shared)
        if found and _settled(each) != _digests(found):
            _settle(each, _digests(found))
    return None if source is None else TakenOver(source, before)


def _older_files(folder: Path, shared: Path | None = None) -> list[Path]:
    # SAFETY: Whose zero points those in the shared folder are nobody knows. Without the note about
    # them the next start asks about each.
    names = _KEPT if folder != shared else tuple(name for name in _KEPT if name != KNOWN_FILE_NAME)
    # SAFETY: Whatever stands there, even if it is not a file. Skipped, the machine would begin
    # without a word as if nobody had ever set anything.
    return [folder / name for name in names if os.path.lexists(folder / name)]


def _digests(files: Iterable[Path]) -> dict[str, str | None]:
    digests: dict[str, str | None] = {}
    for file in files:
        digests[file.name] = None
        with suppress(OSError):
            digests[file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
    return digests


def _last_change(files: Iterable[Path]) -> int:
    return max((file.lstat().st_mtime_ns for file in files), default=0)


def _settled(folder: Path) -> object:
    """Nenne, was davon schon übernommen ist oder nicht mehr zählt."""
    with suppress(OSError, ValueError):
        return json.loads((folder / _SETTLED_FILE_NAME).read_bytes())
    return None


def _settle(folder: Path, digests: Mapping[str, str | None]) -> None:
    note, new = folder / _SETTLED_FILE_NAME, folder / f"{_SETTLED_FILE_NAME}.saving"
    new.write_text(json.dumps(digests, indent=2) + "\n", encoding="utf-8")
    sync_file(new)
    new.replace(note)


def _free_name(folder: Path) -> Path:
    """Nenne einen Namen daneben, den es noch nicht gibt."""
    number = 1
    while (other := folder.with_name(f"{folder.name}.before-{number}")).exists():
        number += 1
    return other
