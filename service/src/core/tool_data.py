"""Womit LinuxCNC bei Werkzeugen rechnet.

Die Werkzeugtabelle des Service weiß nicht, was ``G10 L1`` in LinuxCNC geändert hat. Auch die Datei
sagt es nicht genau: LinuxCNC rundet darin. Verbindlich ist nur, was es im Speicher hat.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Final

_SAME_MM: Final = 1e-6
_SAME_LENGTH_MM: Final = 0.001
# SAFETY: The buttons there tell LinuxCNC number and length together. In MDI these are two lines,
# and with „M61 Q3“ alone the next move went 20 mm too deep.
SAY_WHAT_IS_IN_IT: Final = "unter „Werkzeuge“ angeben, was wirklich in der Spindel steckt"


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

    def differs_from(self, other: ToolData) -> bool:
        """Melde, ob ein Fräser damit anders führe. Dezimalen nach dem Mikrometer zählen nicht."""
        theirs = other.measures
        return any(
            abs(mine - theirs[name]) > _SAME_LENGTH_MM for name, mine in self.measures.items()
        )

    def as_measures(self) -> dict[str, object]:
        """Liefere die Form aus ``tool.schema.json``."""
        return {
            "tool": self.number,
            "length_mm": self.length_mm,
            "diameter_mm": self.diameter_mm,
            "x_mm": self.x_mm,
            "y_mm": self.y_mm,
        }


def deviations(in_linuxcnc: Iterable[ToolData], stored: Iterable[ToolData]) -> tuple[ToolData, ...]:
    """Nenne die Werkzeuge, mit denen LinuxCNC anders rechnet, als sie in der Tabelle stehen.

    Das kommt von ``G10 L1``, ``L10`` oder ``L11``. Auch solche, die dort gar nicht stehen.
    """
    known = {tool.number: tool for tool in stored}
    return tuple(
        tool
        for tool in sorted(in_linuxcnc, key=lambda tool: tool.number)
        if tool.number not in known or tool.differs_from(known[tool.number])
    )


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


def may_be_in(
    tool: int | None, in_spindle: int, aborted: AbortedChange | None, last_tools: Iterable[int]
) -> bool:
    """Melde, ob dieses Werkzeug in der Spindel steckt oder stecken kann. ``None`` gibt es nicht.

    SAFETY: The number of LinuxCNC alone is not enough. After an aborted change the new tool may be
    in already. And after a restart LinuxCNC begins with an empty spindle, whatever is really in it.
    One of ``last_tools`` was in before, as long as nobody has named another one since.
    """
    wanted = () if aborted is None else aborted.wanted
    return tool is not None and tool in {in_spindle, *last_tools, *wanted}


def what_was_in(last_tools: Collection[int]) -> str:
    """Sage in einem Satz, was zuletzt in der Spindel steckte. 0 heißt: nichts."""
    names = " oder ".join(f"T{number}" for number in sorted(last_tools) if number)
    if not names:
        return "Zuletzt war sie leer."
    begins = "Zuletzt war sie leer, oder es steckte" if 0 in last_tools else "Zuletzt steckte"
    return f"{begins} {names}."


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
