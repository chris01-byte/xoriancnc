"""Womit LinuxCNC bei Werkzeugen rechnet.

Die Werkzeugtabelle des Service weiß nicht, was ``G10 L1`` in LinuxCNC geändert hat. Auch die Datei
sagt es nicht genau: LinuxCNC rundet darin. Verbindlich ist nur, was es im Speicher hat.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Final

_SAME_MM: Final = 1e-6
_SAME_LENGTH_MM: Final = 0.001


@dataclass(frozen=True)
class ToolData:
    """Was der Interpreter von einem Werkzeug wissen muss."""

    number: int
    length_mm: float
    diameter_mm: float
    x_mm: float = 0.0
    y_mm: float = 0.0

    @property
    def measures(self) -> dict[str, float]:
        """Nenne alle Maße in mm, so wie sie der Bediener kennt."""
        return {
            "Länge": self.length_mm,
            "Durchmesser": self.diameter_mm,
            "Versatz in X": self.x_mm,
            "Versatz in Y": self.y_mm,
        }

    def same_as(self, other: ToolData) -> bool:
        """Melde, ob LinuxCNC mit beiden gleich rechnet. Gerundet hat es beim Lesen der Datei."""
        theirs = other.measures
        return self.number == other.number and all(
            abs(mine - theirs[name]) <= _SAME_MM for name, mine in self.measures.items()
        )


def naming_lines(tool: int) -> str:
    """Nenne die beiden MDI-Zeilen, die LinuxCNC sagen, welches Werkzeug wirklich steckt.

    SAFETY: M61 alone keeps the old length. In the trial the next move went 20 mm too deep.
    """
    return f"M61 Q{tool} und dann " + (f"G43 H{tool}" if tool else "G49")


@dataclass(frozen=True)
class AbortedChange:
    """LinuxCNC rechnet weiter mit ``in_spindle``, vielleicht steckt schon eines aus ``wanted``.

    0 heißt jeweils: eine leere Spindel. Das zuletzt verlangte steht hinten.
    """

    wanted: tuple[int, ...]
    in_spindle: int

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``machine-process.schema.json``."""
        return {"wanted": list(self.wanted), "in_spindle": self.in_spindle}

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> AbortedChange:
        """Lies, was :meth:`as_document` geschrieben hat."""
        return cls(tuple(document["wanted"]), document["in_spindle"])


def wrong_axes(
    offset_mm: Sequence[float], spindle: ToolData | None, aborted: AbortedChange | None
) -> frozenset[int]:
    """Nenne die Achsen, in denen vielleicht nicht der Versatz des Werkzeugs gilt, 0 für X.

    SAFETY: After „T3 M6“ LinuxCNC goes on with the length of T1. A zero point in Z set then is off
    by the difference, and the next „G43 H3“ plunges the tool into the part by just as much. After
    an aborted change even the right length may belong to a tool that is out already. And a program
    with G43.1 leaves an offset to the side.

    SAFETY: No length in force is no fault: Whoever works without G43 zeroes like that, and if he
    just forgets it, the tool stays too high. Only a negative length, measured against a longer
    tool, would let it go too deep.
    """
    tool = spindle or ToolData(0, 0.0, 0.0)
    own = (tool.x_mm, tool.y_mm, tool.length_mm)
    return frozenset(
        axis
        for axis, (offset, its) in enumerate(zip(offset_mm, own, strict=True))
        if (axis == 2 and its < 0 and offset == 0)
        or (offset != 0 and (aborted is not None or abs(offset - its) > _SAME_LENGTH_MM))
    )


@dataclass(frozen=True)
class ToolsInUse:
    """Die Werkzeugtabelle im Speicher von LinuxCNC."""

    tools: tuple[ToolData, ...] = ()
    spindle: ToolData | None = None
    """LinuxCNC führt das Werkzeug in der Spindel getrennt. ``G43`` ohne H benutzt diese Werte."""

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``machine-process.schema.json``."""
        return {
            "tools": tool_documents(self.tools),
            "spindle": asdict(self.spindle) if self.spindle is not None else None,
        }

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> ToolsInUse:
        """Lies, was :meth:`as_document` geschrieben hat."""
        spindle = document["spindle"]
        return cls(
            tools_from(document["tools"]), ToolData(**spindle) if spindle is not None else None
        )

    def holds(self, tools: Iterable[ToolData]) -> bool:
        """Melde, ob genau diese Werkzeuge in der Tabelle stehen, gleich in welcher Reihenfolge."""
        mine = sorted(self.tools, key=lambda tool: tool.number)
        theirs = sorted(tools, key=lambda tool: tool.number)
        return len(mine) == len(theirs) and all(
            one.same_as(other) for one, other in zip(mine, theirs, strict=True)
        )


def tool_documents(tools: Iterable[ToolData]) -> list[dict[str, object]]:
    """Schreibe Werkzeuge für ein Kommando oder eine Meldung."""
    return [asdict(tool) for tool in tools]


def tools_from(documents: Iterable[Mapping[str, Any]]) -> tuple[ToolData, ...]:
    """Lies, was :func:`tool_documents` geschrieben hat."""
    return tuple(ToolData(**document) for document in documents)
