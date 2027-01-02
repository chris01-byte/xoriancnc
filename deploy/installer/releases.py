"""Die Versionen auf diesem Rechner und welche davon gilt.

Jede hat ihren eigenen Ordner, und ``current`` zeigt auf die, die gilt. Umgeschaltet wird mit einem
einzigen Umbenennen. Solange sich eine neue bewähren muss, zeigt ``way-back`` auf die davor. Hat sie
sich bewährt, zeigt ``previous`` dorthin.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Final

from installer.computer import Computer

PROGRAM: Final = "/opt/xoriancnc"
CURRENT: Final = f"{PROGRAM}/current"
WAY_BACK: Final = f"{PROGRAM}/way-back"
PREVIOUS: Final = f"{PROGRAM}/previous"
_TRIAL: Final = f"{PROGRAM}/trial.json"
NOTE: Final = "release.json"
"""Liegt in jedem Ordner, und zwar als Letztes: Ohne sie ist die Version nicht vollständig."""
_NAME: Final = re.compile(r"\d+\.\d+\.\d+-[0-9a-z]{4,40}")


@dataclass(frozen=True)
class Release:
    """Eine fertig gebaute Version."""

    name: str
    commit: str
    built_at: str
    data_format: int
    """Aufbau der Daten, siehe ``core.backup.DATA_FORMAT``."""

    @property
    def folder(self) -> str:
        """Hier liegt sie."""
        return f"{PROGRAM}/{self.name}"

    @property
    def python(self) -> str:
        """Mit diesem Python läuft ihr Service."""
        return f"{self.folder}/.venv/bin/python"

    def as_text(self) -> str:
        """Schreibe sie auf."""
        return json.dumps(asdict(self), indent=1) + "\n"


@dataclass(frozen=True)
class Trial:
    """Die neue Version muss sich noch bewähren."""

    old: str
    new: str
    backup: str | None
    """Die Daten von unmittelbar davor."""


def name_of(version: str, commit: str) -> str:
    """Nenne eine Version so, dass zwei Stände nie denselben Ordner bekommen."""
    return f"{version}-{commit[:8]}"


class Releases:
    """Alle Versionen auf diesem Rechner."""

    def __init__(self, computer: Computer) -> None:
        self._computer = computer

    def all(self) -> list[Release]:
        """Nenne alle vollständigen."""
        found = [self._read(name) for name in self._names()]
        return [release for release in found if release is not None]

    def current(self) -> Release | None:
        """Nenne die, die gilt."""
        return self._behind(CURRENT)

    def previous(self) -> Release | None:
        """Nenne die, die davor galt. Was nur gebaut und nie benutzt wurde, zählt nicht."""
        return self._behind(PREVIOUS)

    def way_back(self) -> Release | None:
        """Nenne die, zu der ein laufender Versuch zurückführt."""
        return self._behind(WAY_BACK)

    def trial(self) -> Trial | None:
        """Nenne den laufenden Versuch."""
        try:
            document = json.loads(self._computer.read(_TRIAL) or "")
            return Trial(str(document["old"]), str(document["new"]), document["backup"])
        except (ValueError, KeyError, TypeError):
            return None

    def begin_trial(self, trial: Trial) -> None:
        """Merke dir den Weg zurück, bevor die neue Version gilt.

        SAFETY: In this order. Once the link is there, the next start of the computer goes back.
        """
        self._computer.write(_TRIAL, json.dumps(asdict(trial), indent=1) + "\n")
        self._computer.link(WAY_BACK, trial.old)

    def pass_trial(self) -> None:
        """Die neue Version hat sich bewährt."""
        old = self.way_back()
        if old is not None:
            self._computer.link(PREVIOUS, old.name)
        self.end_trial()

    def end_trial(self) -> None:
        """Ab jetzt gilt, was ``current`` sagt, auch nach einem Stromausfall."""
        self._computer.remove(WAY_BACK)
        self._computer.remove(_TRIAL)

    def choose(self, release: Release) -> None:
        """Lass diese Version gelten. Alles davor und danach lässt sich wiederholen, nur das hier
        entscheidet."""
        self._computer.link(CURRENT, release.name)

    def tidy_up(self) -> None:
        """Entferne, was niemand mehr braucht. Die jetzige und die davor bleiben."""
        needed = {
            release.name
            for release in (self.current(), self.previous(), self.way_back())
            if release is not None
        }
        for name in self._names():
            if name not in needed:
                self.remove(name)

    def remove_unfinished(self) -> None:
        """Entferne, was ein abgebrochenes Bauen hinterlassen hat."""
        for name in self._names():
            if self._read(name) is None:
                self.remove(name)

    def remove(self, name: str) -> None:
        """Entferne eine Version.

        Zuerst das, was sie vollständig macht. Sonst gälte nach einem Stromausfall als fertig, wovon
        schon die Hälfte fehlt.
        """
        self._computer.remove(f"{PROGRAM}/{name}/{NOTE}")
        self._computer.remove(f"{PROGRAM}/{name}")

    def _names(self) -> list[str]:
        folder = self._computer.path(PROGRAM)
        if not folder.is_dir():
            return []
        return sorted(
            entry.name
            for entry in folder.iterdir()
            if entry.is_dir() and not entry.is_symlink() and _NAME.fullmatch(entry.name)
        )

    def _behind(self, place: str) -> Release | None:
        name = self._computer.target_of(place)
        return None if name is None else self._read(name)

    def _read(self, name: str) -> Release | None:
        try:
            document: Mapping[str, Any] = json.loads(
                self._computer.read(f"{PROGRAM}/{name}/{NOTE}") or ""
            )
            return Release(
                str(document["name"]),
                str(document["commit"]),
                str(document["built_at"]),
                int(document["data_format"]),
            )
        except (ValueError, KeyError, TypeError):
            return None
