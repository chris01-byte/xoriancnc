"""Persistente, service-eigene Werkzeugtabelle für LinuxCNC.

Die JSON-Datei ist die einzige dauerhaft gespeicherte Wahrheit. Die daraus
gerenderte LinuxCNC-Datei wird vom Simulatoradapter erzeugt und darf niemals
von der UI oder durch manuelle Bearbeitung als Quelle verwendet werden.

Vorschau und Startprüfung fragen LinuxCNC selbst (``core.tool_data``): Was ``G10 L1``
dort geändert hat, steht hier erst, wenn es jemand übernimmt.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from typing import Final, Literal, cast

from core.durable import sync_directory
from core.errors import plain_reason
from core.texts import code_number
from core.tool_data import ToolData

_LOGGER = logging.getLogger("xoriand.tools")

ToolType = Literal["end_mill", "drill", "face_mill", "probe", "other"]

TOOL_TYPES: Final[frozenset[str]] = frozenset({"end_mill", "drill", "face_mill", "probe", "other"})
MAX_TOOLS: Final[int] = 200
DEFAULT_TOOL_TABLE_FILENAME: Final[str] = "xoriancnc.tools.json"
_NOT_STORED: Final = "Die Werkzeugtabelle konnte nicht sicher gespeichert werden."


class ToolTableError(ValueError):
    """Ungültige oder nicht sicher persistierbare Werkzeugtabellendaten."""


@dataclass(frozen=True)
class ToolDefinition:
    """Ein vollständig validierter Eintrag der Werkzeugtabelle."""

    tool: int
    pocket: int
    type: ToolType
    length_mm: float
    diameter_mm: float
    comment: str

    def as_document(self) -> dict[str, object]:
        """Forme den Eintrag in die API- und Speicherrepräsentation um."""
        return {
            "tool": self.tool,
            "pocket": self.pocket,
            "type": self.type,
            "length_mm": self.length_mm,
            "diameter_mm": self.diameter_mm,
            "comment": self.comment,
        }

    @classmethod
    def from_document(cls, document: object) -> ToolDefinition:
        """Erzeuge einen streng geprüften Eintrag aus einer API-Struktur."""
        if not isinstance(document, Mapping):
            raise ToolTableError("Werkzeugdaten müssen ein Objekt sein.")
        expected_keys = {"tool", "pocket", "type", "length_mm", "diameter_mm", "comment"}
        if set(document) != expected_keys:
            raise ToolTableError("Werkzeugdaten enthalten unbekannte oder fehlende Felder.")
        tool = _tool_number(document.get("tool"), "Werkzeugnummer")
        pocket = _tool_number(document.get("pocket"), "Taschennummer")
        raw_type = document.get("type")
        if raw_type not in TOOL_TYPES:
            raise ToolTableError("Die Werkzeugart ist ungültig.")
        length_mm = _finite_number(document.get("length_mm"), "Werkzeuglänge", -1000.0, 1000.0)
        diameter_mm = _finite_number(
            document.get("diameter_mm"), "Werkzeugdurchmesser", 0.0, 500.0, exclusive_minimum=True
        )
        comment = document.get("comment")
        if (
            not isinstance(comment, str)
            or len(comment) > 120
            or "\x00" in comment
            or "\r" in comment
            or "\n" in comment
        ):
            raise ToolTableError("Der Werkzeugkommentar ist ungültig.")
        return cls(
            tool=tool,
            pocket=pocket,
            type=cast(ToolType, raw_type),
            length_mm=length_mm,
            diameter_mm=diameter_mm,
            comment=comment,
        )


@dataclass(frozen=True)
class ToolTableSnapshot:
    """Revisionierter, unveränderlicher Schnappschuss der Werkzeugtabelle."""

    revision: int
    tools: tuple[ToolDefinition, ...]

    def as_document(self) -> dict[str, object]:
        """Liefere das vollständig schema-valide API-Dokument."""
        return {"revision": self.revision, "tools": [tool.as_document() for tool in self.tools]}

    @cached_property
    def checksum(self) -> str:
        """Kennzeichne den Inhalt. Die Revision genügt nicht: Jedes Profil zählt für sich."""
        tools = json.dumps([tool.as_document() for tool in self.tools], sort_keys=True)
        return hashlib.sha256(tools.encode("utf-8")).hexdigest()

    def by_tool(self, tool_number: int) -> ToolDefinition | None:
        """Suche eine Werkzeugnummer im gespeicherten Schnappschuss."""
        return next((tool for tool in self.tools if tool.tool == tool_number), None)

    def as_tool_data(self) -> tuple[ToolData, ...]:
        """Nenne, womit LinuxCNC danach rechnen soll."""
        return tuple(ToolData(tool.tool, tool.length_mm, tool.diameter_mm) for tool in self.tools)

    def with_measures(self, deviating: Iterable[ToolData]) -> ToolTableSnapshot:
        """Übernimm Länge und Durchmesser dieser Werkzeuge. Einen Versatz zur Seite und Werkzeuge,
        die hier nicht stehen, kennt die Tabelle nicht."""
        measured = {tool.number: tool for tool in deviating}
        tools = (
            tool
            if (found := measured.get(tool.tool)) is None
            else replace(tool, length_mm=found.length_mm, diameter_mm=found.diameter_mm)
            for tool in self.tools
        )
        return replace(self, tools=tuple(tools))

    def as_linuxcnc_file(self, deviating: Iterable[ToolData] = ()) -> str:
        """Erzeuge den Text der Datei, aus der LinuxCNC die Tabelle lädt.

        ``deviating`` sind Werkzeuge, mit denen es zuletzt anders rechnete.

        SAFETY: A restart must not change a length without a word. After „G10 L1“ the start dialog
        asks about it, and somebody goes on with the new one. The next morning the old one was back,
        and nobody asked any more.
        """
        pockets = {tool.tool: tool.pocket for tool in self.tools}
        free = (number for number in range(1, 10_000) if number not in pockets.values())
        tools = {tool.number: tool for tool in (*self.as_tool_data(), *deviating)}
        header = "; Generated by XorianCNC from xoriancnc.tools.json.\n"
        return header + "".join(
            f"{_linuxcnc_line(tools[number], pockets.get(number) or next(free))}\n"
            for number in sorted(tools)
        )


def _linuxcnc_line(tool: ToolData, pocket: int) -> str:
    """Schreibe einen Eintrag, ohne Kommentar: LinuxCNC teilt Zeilen nach 255 Byte und läse den Rest
    als weiteres Werkzeug."""
    aside = (
        f" X{code_number(tool.x_mm)} Y{code_number(tool.y_mm)}" if tool.x_mm or tool.y_mm else ""
    )
    return (
        f"T{tool.number} P{pocket}{aside} Z{code_number(tool.length_mm)} "
        f"D{code_number(tool.diameter_mm)}"
    )


class ToolTableStore:
    """Lese und ersetze eine Werkzeugtabelle atomar im Laufzeitverzeichnis."""

    def __init__(
        self,
        runtime_directory: Path,
        *,
        filename: str = DEFAULT_TOOL_TABLE_FILENAME,
    ) -> None:
        if not isinstance(filename, str) or not filename or Path(filename).name != filename:
            raise ValueError("filename must be a safe file name")
        self._runtime_directory = runtime_directory.expanduser().resolve()
        self._path = self._runtime_directory / filename
        self._in_force: ToolTableSnapshot | None = None

    @property
    def path(self) -> Path:
        """Gib den festen JSON-Speicherort zurück."""
        return self._path

    def snapshot(self) -> ToolTableSnapshot:
        """Liefere den geltenden Schnappschuss; eine neue Tabelle startet leer.

        Gelesen wird die Datei nur einmal. Niemand sonst ändert sie.
        """
        if self._in_force is None:
            self._in_force = self._read()
        return self._in_force

    def _read(self) -> ToolTableSnapshot:
        try:
            return _snapshot_from_document(json.loads(self._path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return ToolTableSnapshot(revision=0, tools=())
        except (OSError, ValueError) as error:
            reason = "Der Inhalt ist beschädigt."
            if isinstance(error, OSError):
                reason = plain_reason(error)
            elif isinstance(error, ToolTableError):
                reason = str(error)
            raise ToolTableError(
                f"Die Werkzeugtabelle lässt sich nicht lesen. {reason} Bitte {self._path} aus "
                "einer Sicherung zurückspielen oder umbenennen, dann beginnt eine leere."
            ) from error

    def check(self, raw_tools: object) -> ToolTableSnapshot:
        """Prüfe eine Tabelle und liefere den Schnappschuss, der beim Speichern entstünde."""
        tools = _tools_from_document(raw_tools)
        return ToolTableSnapshot(revision=self.snapshot().revision + 1, tools=tools)

    def replace(self, raw_tools: object) -> ToolTableSnapshot:
        """Prüfe und speichere den vollständigen Tabellenschnappschuss atomar."""
        snapshot = self.check(raw_tools)
        self.stage(snapshot).put_in_force()
        return snapshot

    def stage(self, snapshot: ToolTableSnapshot) -> StagedToolTable:
        """Schreibe die Tabelle neben die geltende.

        So ist sicher, dass sie auf die Platte passt, bevor LinuxCNC sie bekommt.
        """
        document = json.dumps(snapshot.as_document(), ensure_ascii=False, sort_keys=True) + "\n"
        temporary_path: Path | None = None
        try:
            self._runtime_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=f".{self._path.name}.", suffix=".tmp", dir=self._runtime_directory
            )
            temporary_path = Path(temporary_name)
            with os.fdopen(descriptor, "wb", closefd=True) as temporary_file:
                os.fchmod(temporary_file.fileno(), 0o600)
                temporary_file.write(document.encode("utf-8"))
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
        except OSError as error:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            raise ToolTableError(_NOT_STORED) from error
        return StagedToolTable(self, snapshot, temporary_path)

    def _replace_file(self, snapshot: ToolTableSnapshot, path: Path) -> None:
        os.replace(path, self._path)
        self._in_force = snapshot
        try:
            sync_directory(self._runtime_directory)
        except OSError as error:
            # SAFETY: From here on the table is in force, for everybody who reads it. „Not stored“
            # would give LinuxCNC the old lengths back while the display shows the new ones.
            _LOGGER.warning("Die Werkzeugtabelle übersteht einen Stromausfall nicht: %s", error)


@dataclass(frozen=True)
class StagedToolTable:
    """Eine Tabelle, die schon sicher auf der Platte liegt, aber noch nicht gilt."""

    _store: ToolTableStore
    _snapshot: ToolTableSnapshot
    _path: Path

    def put_in_force(self) -> None:
        """Ersetze die geltende Tabelle."""
        try:
            self._store._replace_file(self._snapshot, self._path)
        except OSError as error:
            raise ToolTableError(_NOT_STORED) from error

    def discard(self) -> None:
        """Räume auf. Gilt die Tabelle schon, ist nichts zu tun."""
        self._path.unlink(missing_ok=True)


def _snapshot_from_document(document: object) -> ToolTableSnapshot:
    if not isinstance(document, Mapping) or set(document) != {"revision", "tools"}:
        raise ToolTableError("Die gespeicherte Werkzeugtabelle hat ein ungültiges Format.")
    revision = document.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
        raise ToolTableError("Die Tabellenrevision ist ungültig.")
    return ToolTableSnapshot(revision=revision, tools=_tools_from_document(document.get("tools")))


def _tools_from_document(value: object) -> tuple[ToolDefinition, ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)) or len(value) > MAX_TOOLS:
        raise ToolTableError("Die Werkzeugtabelle ist ungültig.")
    tools = tuple(ToolDefinition.from_document(item) for item in value)
    tool_numbers = {tool.tool for tool in tools}
    pocket_numbers = {tool.pocket for tool in tools}
    if len(tool_numbers) != len(tools):
        raise ToolTableError("Werkzeugnummern dürfen nur einmal vorkommen.")
    if len(pocket_numbers) != len(tools):
        raise ToolTableError("Taschennummern dürfen nur einmal vorkommen.")
    return tuple(sorted(tools, key=lambda tool: tool.tool))


def _tool_number(value: object, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 9999:
        raise ToolTableError(f"{label} ist ungültig.")
    return value


def _finite_number(
    value: object,
    label: str,
    minimum: float,
    maximum: float,
    *,
    exclusive_minimum: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolTableError(f"{label} ist ungültig.")
    number = float(value)
    if not math.isfinite(number) or number > maximum or number < minimum:
        raise ToolTableError(f"{label} ist ungültig.")
    if exclusive_minimum and number <= minimum:
        raise ToolTableError(f"{label} ist ungültig.")
    return number
