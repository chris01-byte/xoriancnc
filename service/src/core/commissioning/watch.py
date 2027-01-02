"""Was jede Aufsicht über einen Nachweis gemeinsam hat (ADR-0042).

Jede sieht alle 0,1 s dasselbe wie der Bildschirm. Was sie gesehen hat, steht in ``shown``, was sich
als falsch herausgestellt hat, in ``wrong``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

from core.commissioning.items import Item
from core.commissioning.proof import Fix

Step = Literal[
    "unplug",
    "release_estop",
    "wait",
    "trip",
    "already",
    "clear",
    "pull_wire",
    "reconnect",
    "pull_wires",
    "compare",
    "switch_on",
    "drive",
    "home",
    "run",
    "answer",
    "measure",
    "done",
    "abandoned",
]
ROUNDING_MM: Final = 0.0015
"""So genau nennt der Status den Weg."""


class NotAskedError(Exception):
    """Diese Antwort passt gerade nicht. Der Text geht an den Bediener."""


@dataclass(frozen=True)
class View:
    """Was der Service in einem Augenblick sieht."""

    now: float
    activity: str
    has_lost_the_card: bool
    estop_closed: bool
    tripped: Mapping[str, bool]
    """Jeder Eingang mit Aufgabe, nach seinem Namen: ausgelöst, gemeldet oder erreicht."""
    currents: tuple[bool, ...]
    """Jede Eingangsklemme: ob Strom fließt."""
    moved_mm: Mapping[str, float] | None
    """Weg im Einrichtbetrieb, ``None``, wenn er aus ist."""
    moving: str | None
    """Diese Achse fährt darin gerade einen Schritt."""
    place_mm: Mapping[str, float]
    homed: Mapping[str, bool]
    turns: str
    """``cw``, ``ccw`` oder ``stopped``."""

    @property
    def is_off(self) -> bool:
        """Melde, ob die Maschine ausgeschaltet ist."""
        return self.activity in {"off", "estop"}

    @classmethod
    def of(cls, status: Mapping[str, Any], now: float, *, lost_card: bool) -> View | None:
        """Lies ihn aus dem Status, ``None``, wenn darin etwas fehlt."""
        try:
            io, setup = status["io"], status["setup"]
            terminals = io["terminals"] or ()
            tripped = {
                use: terminal["current"] != terminal["normally_closed"]
                for terminal in terminals
                for use in terminal["uses"]
            }
            return cls(
                now=now,
                activity=status["activity"],
                has_lost_the_card=lost_card,
                estop_closed=io["estop_feedback"],
                tripped=tripped,
                currents=tuple(terminal["current"] for terminal in terminals),
                moved_mm=None if setup is None else setup["moved_mm"],
                moving=None if setup is None else setup["moving"],
                place_mm=status["position"]["machine"],
                homed=status["homed"],
                turns=status["spindle"]["direction"],
            )
        except KeyError:
            return None


class Steady:
    """Ein Wechsel gilt erst, wenn er sich zweimal nacheinander zeigt. Ein Zucken ist keiner."""

    def __init__(self, value: bool | None = None) -> None:
        self._last = self.value = value

    def take(self, now: bool) -> bool:
        """Nimm den nächsten Wert und nenne den, der gilt."""
        if self.value is None or now == self._last:
            self.value = now
        self._last = now
        return self.value


class Watch:
    """Achtet auf einen Punkt, oder auf alle Drähte zugleich."""

    step: Step

    def __init__(self, item: Item) -> None:
        self.item = item
        self.hint: str | None = None
        self.other_terminal: int | None = None
        """Genau diese Klemme hat sich statt der verlangten gemeldet."""
        self.shown: dict[str, str] = {}
        """Nachgewiesen: der Punkt und was dabei zu sehen war."""
        self.measured: dict[str, object] = {}
        """Das gilt dabei außer dem, was im Profil steht."""
        self.wrong: dict[str, tuple[Fix, ...]] = {}
        """Das gilt nicht mehr: der Punkt und was dazu im Profil anders heißen muss."""
        self.is_done = False

    @property
    def proof(self) -> str | None:
        """Nenne den Punkt, der an der Reihe ist."""
        return self.item.id

    @property
    def tripped(self) -> bool | None:
        """Melde, ob sich der verlangte Eingang gerade meldet."""
        return None

    @property
    def moved_mm(self) -> float | None:
        """Nenne, wie weit die Achse gefahren ist."""
        return None

    def see(self, view: View) -> None:
        """Nimm den nächsten Augenblick."""

    def start_again(self) -> None:
        """Vergiss, was zu sehen war. So wie es beim nächsten Blick ist, ist es in Ruhe."""

    def drop(self, proof_id: str) -> None:
        """Achte darauf nicht mehr. Jemand hat ihn übergangen."""
        if proof_id == self.item.id:
            self.is_done = True

    def answer(self, answer: str, terminal: int | None = None) -> None:
        """Nimm, was der Bediener gesehen hat. ``terminal`` stand dabei auf seinem Bildschirm."""
        raise NotAskedError("Danach ist hier nicht gefragt.")

    def measure(self, measured_mm: float) -> None:
        """Nimm, was er gemessen hat."""
        raise NotAskedError("Hier gibt es nichts zu messen.")

    def has_shown(self, result: str) -> None:
        """Der Punkt ist nachgewiesen."""
        self.shown[self.item.id] = result
        self.is_done = True

    def is_wrong(self, *fixes: Fix) -> None:
        """Der Punkt ist so weit geklärt, wie es mit diesem Profil geht."""
        self.wrong[self.item.id] = fixes
        self.is_done = True


def once_switched_on(view: View, step: Step) -> Step:
    """Nenne den nächsten Schritt. Ist die Maschine aus, kommt zuerst das Einschalten."""
    return "switch_on" if view.is_off else step


def listed(numbers: Mapping[int, object] | set[int] | frozenset[int]) -> str:
    """Zähle Klemmen in einem Satz auf."""
    *others, last = map(str, sorted(numbers))
    return f"{', '.join(others)} und {last}" if others else last
