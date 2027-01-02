"""Was sich der Service außer den Nullpunkten zu einer Maschine merkt (ADR-0030)."""

from __future__ import annotations

import json
import math
import threading
from collections.abc import Iterable, Mapping
from dataclasses import asdict, astuple, dataclass, field, replace
from typing import Any, Final

from core.commissioning.proof import Correction, Proof
from core.texts import decimal_text
from core.tool_data import ToolData
from core.work_place import WorkPlaces
from core.zeroed_with import ZeroedWith

# Näher liegt niemand, der eine Länge berichtigt.
_SAME_LENGTH_MM: Final = 0.01


@dataclass(frozen=True)
class LengthReference:
    """Gemerkte Höhe, gegen die der Service Werkzeuglängen rechnet."""

    height_mm: float
    """Maschinenkoordinate in Z, bei der die leere Spindelnase den festen Punkt berührt."""
    tool: int
    """Damit ist sie gesetzt, 0 für die leere Spindel."""
    set_at: str
    fits_mm: tuple[float, ...] = ()
    """Mit einer dieser Längen steht ihr Werkzeug in der Tabelle, solange sie stimmt: der von damals
    oder der, die gegen sie gemessen ist."""
    at_mm: tuple[float, float] | None = None
    """Dort steht der Messtaster, dessen Höhe es ist, in X und Y. ``None`` für den festen Punkt, den
    jemand von Hand berührt."""

    def __post_init__(self) -> None:
        if not math.isfinite(self.height_mm) or self.tool < 0:
            raise ValueError("no such height")

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``tool.schema.json``."""
        return {"tool": self.tool, "set_at": self.set_at}

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> LengthReference | None:
        """Lies sie aus den Notizen. Mit welcher Länge sie gesetzt ist, hielt die erste Fassung noch
        nicht fest. Dann ist sie nur mit der leeren Spindel zu gebrauchen."""
        fits_mm = tuple(map(float, document.get("fits_mm", ())))
        if document["tool"] and not fits_mm:
            return None
        at_mm = None
        if document.get("at_mm") is not None:
            x, y = document["at_mm"]
            at_mm = float(x), float(y)
        return cls(document["height_mm"], document["tool"], document["set_at"], fits_mm, at_mm)

    def why_outdated(self, tools: Mapping[int, ToolData]) -> str | None:
        """Nenne, warum sie mit den jetzigen Werkzeuglängen nicht mehr gilt.

        SAFETY: The length of its tool was wrong and is corrected. Then the height is wrong as well,
        and every tool measured against it goes too deep by that much.
        """
        now = tools.get(self.tool)
        if now is None or not self.fits_mm:
            return None
        if any(abs(now.length_mm - fits) <= _SAME_LENGTH_MM for fits in self.fits_mm):
            return None
        what, done, whose = "Die Bezugshöhe", "gemerkt", "die Bezugshöhe"
        if self.at_mm is not None:
            what, done, whose = "Der Messtaster", "eingerichtet", "seine Höhe"
        return (
            f"{what} ist mit T{self.tool} {done}, als {decimal_text(self.fits_mm[0])} mm in der "
            f"Tabelle standen. Jetzt sind es {decimal_text(now.length_mm)} mm. War das vorher "
            f"falsch, ist es {whose} auch."
        )

    def with_its_tool_measured(self, stored: ToolData | None, length_mm: float) -> LengthReference:
        """Nenne sie so, dass sie auch noch gilt, wenn diese Länge in der Tabelle steht.

        Es ist ein anderer Fräser unter derselben Nummer. Gegen sie gemessen, passt er auch zu ihr.
        Vielleicht sieht jemand auch nur nach. Was in der Tabelle steht, passt dann weiter.
        """
        lengths = (self.fits_mm[0], *(() if stored is None else (stored.length_mm,)), length_mm)
        return replace(self, fits_mm=tuple(dict.fromkeys(lengths)))


@dataclass(frozen=True)
class Notes:
    """Ein Stand davon. Was fehlt, weiß niemand."""

    measured_with: str | None = None
    """Mit diesen Achswerten sind die Nullpunkte gemessen, siehe ``machine_data.measured_with``."""
    last_programs: Mapping[str, str] = field(default_factory=dict)
    """Je Nullpunktsystem das Programm, das darin zuletzt gefräst hat."""
    tool_in_spindle: int | None = None
    """Dieses steckte zuletzt, 0 für keines. ``None``: Das weiß niemand."""
    tools_in_doubt: tuple[int, ...] = ()
    """Dann ist es eines von diesen: LinuxCNC hatte ein anderes verlangt, und niemand hat bestätigt,
    dass es steckt. Leer: Nicht einmal das weiß jemand."""
    probe_tool: int | None = None
    """Unter dieser Nummer stand dabei der Taster im Profil."""
    tool_deviations: tuple[ToolData, ...] = ()
    """Mit diesen Werkzeugen rechnete LinuxCNC zuletzt anders, als sie in der Tabelle stehen."""
    length_reference: LengthReference | None = None
    toolsetter_reference: LengthReference | None = None
    """Dasselbe für den Messtaster (ADR-0031)."""
    places: WorkPlaces = field(default_factory=WorkPlaces)
    """Was auf dem Tisch steht."""
    zeroed_with: tuple[ZeroedWith, ...] = ()
    """Womit Z genullt ist, das Neueste vorn."""
    proofs: Mapping[str, Proof] = field(default_factory=dict)
    """Was bei der Inbetriebnahme nachgewiesen ist (ADR-0042)."""
    corrections: Mapping[str, Correction] = field(default_factory=dict)
    """Und was sich dabei als falsch herausgestellt hat, je Punkt."""
    is_from_older: bool = False
    """Seit dem letzten Mal hat eine ältere Fassung gearbeitet, und es gilt, was sie hinterließ."""
    is_restored: bool = False
    """Alles hier stammt aus einer Sicherung (:mod:`core.backup`)."""

    @property
    def last_tools(self) -> tuple[int, ...]:
        """Nenne, was zuletzt gesteckt haben kann. Leer: Das weiß niemand."""
        return self.tools_in_doubt if self.tool_in_spindle is None else (self.tool_in_spindle,)

    def maybe_in(self, probe: int | None, *, is_real: bool) -> tuple[int, ...]:
        """Nenne, was nach einem Neustart noch stecken kann, bis jemand nachgesehen hat.

        SAFETY: Written down while the profile had another number for the probe, or none yet, it
        does not say whether the probe is in. With T99 in the spindle and now T98 in the profile,
        „M3“ would tear it off. On a real machine an empty sheet says as little, for one because
        the machine has got a new name (B-379). Nothing tears in the simulator.
        """
        says_nothing = self.probe_tool != probe if self.last_tools else is_real
        if probe is None or not says_nothing:
            return self.last_tools
        return (*self.last_tools, probe)

    def as_text(self) -> bytes:
        """Schreibe es auf."""
        document = {
            **asdict(self),
            "tool_deviations": [astuple(tool) for tool in self.tool_deviations],
        }
        return (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode()

    @classmethod
    def from_text(cls, content: bytes) -> Notes | None:
        """Lies es wieder, ``None``, wenn es beschädigt ist."""
        try:
            document = json.loads(content)
            return cls._from_document(document) if isinstance(document, Mapping) else None
        except (ValueError, TypeError, KeyError, AttributeError):
            return None

    @classmethod
    def _from_document(cls, document: Mapping[str, Any]) -> Notes:
        measured_with, programs = document.get("measured_with"), document.get("last_programs", {})
        tool, reference = document.get("tool_in_spindle"), document.get("length_reference")
        of_the_toolsetter = document.get("toolsetter_reference")
        places = document.get("places")
        return cls(
            measured_with if isinstance(measured_with, str) else None,
            {str(wcs): str(name) for wcs, name in programs.items()},
            tool if isinstance(tool, int) and tool >= 0 else None,
            tuple(map(int, document.get("tools_in_doubt", ()))),
            probe if isinstance(probe := document.get("probe_tool"), int) else None,
            tuple(
                ToolData(int(number), *map(float, measures))
                for number, *measures in document.get("tool_deviations", ())
            ),
            None if reference is None else LengthReference.from_document(reference),
            None if of_the_toolsetter is None else LengthReference.from_document(of_the_toolsetter),
            # Die erste Fassung hielt nur das letzte Teil fest, als Liste.
            WorkPlaces.from_document(places) if isinstance(places, Mapping) else WorkPlaces(),
            tuple(map(ZeroedWith.from_document, document.get("zeroed_with", ()))),
            {
                str(name): Proof.from_document(proof)
                for name, proof in document.get("proofs", {}).items()
            },
            {
                str(name): Correction.from_document(correction)
                for name, correction in document.get("corrections", {}).items()
            },
            document.get("is_from_older") is True,
            document.get("is_restored") is True,
        )


class MachineNotes:
    """Hält den jetzigen Stand. Auf die Platte bringt ihn ``core.parameter_file``."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._notes = Notes()

    @property
    def now(self) -> Notes:
        """Nenne den jetzigen Stand."""
        with self._lock:
            return self._notes

    def recall(self, notes: Notes) -> None:
        """Beginne mit dem vom letzten Mal."""
        with self._lock:
            self._notes = notes

    def change(self, **values: Any) -> None:
        """Halte etwas Neues fest."""
        with self._lock:
            self._notes = replace(self._notes, **values)

    def remember_program(self, name: str, systems: Iterable[str]) -> None:
        """Dieses Programm fräst jetzt in diesen Nullpunktsystemen."""
        with self._lock:
            programs = {**self._notes.last_programs, **dict.fromkeys(systems, name)}
            self._notes = replace(self._notes, last_programs=programs)
