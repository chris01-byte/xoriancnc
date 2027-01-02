"""Worauf der Service bei einem Nachweis achtet, Schritt für Schritt (ADR-0042).

Jede Aufsicht sieht alle 0,1 s dasselbe wie der Bildschirm. Was sie gesehen hat, steht in ``shown``,
was im Profil anders heißen muss, in ``fixes``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, cast

from config.profile import MachineProfile, SwitchHoming
from core.commissioning.items import Item
from core.texts import decimal_text, seconds_text

Step = Literal[
    "unplug",
    "trip",
    "clear",
    "pull_wire",
    "reconnect",
    "pull_wires",
    "compare",
    "switch_on",
    "drive",
    "home",
    "stop_it",
    "run",
    "answer",
    "measure",
]
SHORTEST_WAY_MM: Final = 5.0
"""So weit muss eine Achse für den Maßstab mindestens gefahren sein. Ein Hundertstel auf der Messuhr
sind dann 0,2 %."""
LARGEST_DEVIATION: Final = 0.005
_SHORTEST_STEP_MM: Final = 0.1
_LOOKS_EVERY_SECONDS: Final = 0.1
"""Genauer weiß der Service nicht, wann etwas geschah."""
_ROUNDING_MM: Final = 0.0015
"""So genau nennt der Status den Weg."""
_HOLDS_WITHIN_MM: Final = 0.1
_RESTS_FOR_SECONDS: Final = 10.0
_GOES_OFF_WITHIN_SECONDS: Final = 2.0


class NotAskedError(Exception):
    """Diese Antwort passt gerade nicht. Der Text geht an den Bediener."""


@dataclass(frozen=True)
class Fix:
    """Was im Profil anders heißen muss."""

    proof: str
    path: str
    value: float | bool | str
    before: float | bool | str | None
    text: str

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``commissioning.schema.json``."""
        return {
            "proof": self.proof,
            "path": self.path,
            "value": self.value,
            "before": self.before,
            "text": self.text,
        }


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
                place_mm=status["position"]["machine"],
                homed=status["homed"],
                turns=status["spindle"]["direction"],
            )
        except KeyError:
            return None


class _Steady:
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
        self.shown: dict[str, str] = {}
        """Nachgewiesen: der Punkt und was dabei zu sehen war."""
        self.fixes: list[Fix] = []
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
        """Nenne, wie weit die Achse seit dem Beginn gefahren ist."""
        return None

    def see(self, view: View) -> None:
        """Nimm den nächsten Augenblick."""

    def drop(self, proof_id: str) -> None:
        """Achte darauf nicht mehr. Jemand hat ihn übergangen."""
        if proof_id == self.item.id:
            self.is_done = True

    def answer(self, answer: str) -> None:
        """Nimm, was der Bediener gesehen hat."""
        raise NotAskedError("Danach ist hier nicht gefragt.")

    def measure(self, measured_mm: float) -> None:
        """Nimm, was er gemessen hat."""
        raise NotAskedError("Hier gibt es nichts zu messen.")

    def _has_shown(self, result: str) -> None:
        self.shown[self.item.id] = result
        self.is_done = True


# ---- Karte, Not-Aus, Schalter, Drähte ------------------------------------------------------------


class CableWatch(Watch):
    """Fällt die Karte aus, muss die Steuerung es merken und abschalten."""

    step: Step = "unplug"

    def see(self, view: View) -> None:
        if view.has_lost_the_card:
            self._has_shown("Abgezogen. Die Steuerung hat es bemerkt und abgeschaltet.")


class _InputWatch(Watch):
    """Achtet auf einen Eingang und darauf, ob sich stattdessen ein anderer meldet."""

    def __init__(self, item: Item) -> None:
        super().__init__(item)
        assert item.use is not None
        self._use = item.use
        self._signal = _Steady()
        self._at_rest: tuple[bool, ...] | None = None
        """So war es an jeder Klemme, bevor jemand etwas betätigt hat."""
        self._others: dict[int, _Steady] = {}
        self._currents: tuple[bool, ...] = ()
        """So ist es jetzt."""
        self._lets_go: int | None = None
        """Diese Klemme war es. Jetzt soll sie nur noch wieder frei werden."""

    @property
    def tripped(self) -> bool | None:
        return self._signal.value if self._lets_go is None else True

    def _waits_for_the_other(self, view: View) -> bool:
        """Sage, ob nur noch zu warten ist, bis jemand den anderen Schalter loslässt.

        SAFETY: The next item may expect just that input. Held a moment too long, the same switch
        would count as the one that is asked for next.
        """
        self._currents = view.currents
        number = self._lets_go
        if number is not None and self._at_rest is not None:
            self.is_done = self._currents[number] == self._at_rest[number]
        return number is not None

    def _look_at_the_others(self, view: View) -> None:
        """Bemerke, wenn sich eine andere Klemme ändert als die verlangte."""
        assert self._at_rest is not None
        for number, (now, before) in enumerate(zip(view.currents, self._at_rest, strict=True)):
            if number == self._use.signal.input:
                continue
            steady = self._others.setdefault(number, _Steady(False))
            if steady.take(now != before):
                self.other_terminal = number

    def answer(self, answer: str) -> None:
        if answer != "this_switch" or self.other_terminal is None or self._at_rest is None:
            raise NotAskedError("Danach ist hier nicht gefragt.")
        number, signal, path = self.other_terminal, self._use.signal, self._use.path
        self.fixes.append(
            Fix(
                self.item.id,
                f"{path}.input",
                number,
                signal.input,
                f"{self._use.label}: Eingang {number} statt {signal.input}.",
            )
        )
        # SAFETY: At a normally closed contact current flows while nobody touches it.
        contact = "normally_closed" if self._at_rest[number] else "normally_open"
        if contact != signal.contact:
            self.fixes.append(self._other_contact(contact))
        self.step, self.other_terminal, self._lets_go = "clear", None, number
        self.is_done = self._currents[number] == self._at_rest[number]

    def _other_contact(self, contact: str) -> Fix:
        kind = "Öffner" if contact == "normally_closed" else "Schließer"
        return Fix(
            self.item.id,
            f"{self._use.path}.contact",
            contact,
            self._use.signal.contact,
            f"{self._use.label}: {kind}.",
        )


class SwitchWatch(_InputWatch):
    """Verlangt ist genau dieser Schalter. Sein Eingang muss sich melden und wieder frei werden."""

    def __init__(self, item: Item) -> None:
        super().__init__(item)
        self.step: Step = "trip"
        self._began_tripped = False

    def see(self, view: View) -> None:
        is_tripped = self._signal.take(view.tripped[self._use.name])
        if self._waits_for_the_other(view):
            return
        if self._at_rest is None:
            self._at_rest, self._began_tripped = view.currents, is_tripped
            if is_tripped:
                self.step, self.hint = "clear", _already_tripped(self._use.kind)
        elif self._began_tripped:
            if not is_tripped:
                # SAFETY: A switch the wrong way round looks just like this while somebody presses
                # it. Only he knows which of the two it was.
                self.step, self.hint = "answer", _FREE_NOW
        elif self.step == "trip":
            self._look_at_the_others(view)
            if is_tripped:
                self.step, self.other_terminal = "clear", None
        elif not is_tripped:
            number = self._use.signal.input
            self._has_shown(f"Eingang {number} hat sich gemeldet und ist wieder frei.")

    def answer(self, answer: str) -> None:
        if answer != "inverted":
            super().answer(answer)
            return
        if not self._began_tripped:
            raise NotAskedError(
                "Er hat sich erst gemeldet, als ihn jemand betätigt hat. Umgekehrt ist er nicht."
            )
        is_closed = self._use.signal.is_normally_closed
        self.fixes.append(self._other_contact("normally_open" if is_closed else "normally_closed"))
        self.is_done = True


_FREE_NOW: Final = (
    "Jetzt meldet er sich nicht mehr. Stand vorher die Achse darauf oder war der Draht ab, noch "
    "einmal beginnen. Drückt ihn gerade jemand, meldet er sich umgekehrt."
)


def _already_tripped(kind: str) -> str:
    if kind in {"drive_fault", "spindle_fault"}:
        return (
            "Hier liegt schon eine Störung an. Hat der Antrieb Strom? Sonst ist die Meldung als "
            "falsche Kontaktart eingetragen."
        )
    return (
        "Er meldet sich schon, obwohl ihn niemand betätigt. Steht die Achse darauf, von Hand "
        "wegschieben. Sonst ist sein Draht ab, oder er ist als falsche Kontaktart eingetragen."
    )


class EstopWatch(_InputWatch):
    """Drücken, entriegeln, Draht abziehen, anklemmen: alle vier Wechsel."""

    _STEPS: Final[Sequence[Step]] = ("trip", "clear", "pull_wire", "reconnect")

    def __init__(self, item: Item) -> None:
        super().__init__(item)
        self._seen = 0
        self.step: Step = "trip"

    def see(self, view: View) -> None:
        is_open = self._signal.take(not view.estop_closed)
        if self._waits_for_the_other(view):
            return
        if self._at_rest is None:
            if is_open:
                self.step = "clear"
                self.hint = (
                    "Die Kette ist schon offen. Zuerst alle Not-Aus-Taster entriegeln und, wenn es "
                    "eines gibt, das Sicherheitsrelais zurücksetzen."
                )
                return
            self._at_rest, self.step, self.hint = view.currents, "trip", None
            return
        if self._seen == 0:
            self._look_at_the_others(view)
        # Der erste und der dritte Schritt öffnen die Kette.
        if is_open == (self._seen % 2 == 0):
            self._seen, self.other_terminal = self._seen + 1, None
            if self._seen == len(self._STEPS):
                self._has_shown(
                    "Gedrückt, entriegelt, Draht abgezogen und angeklemmt: jedes Mal gesehen."
                )
                return
            self.step = self._STEPS[self._seen]


class WiresWatch(Watch):
    """Achtet auf alle Drähte zugleich. Wer einen Stecker abzieht, erledigt mehrere auf einmal."""

    step: Step = "pull_wires"

    def __init__(self, items: Sequence[Item]) -> None:
        super().__init__(items[0])
        self._open = {item.terminals[0]: item for item in items}
        self._signals = {number: _Steady() for number in self._open}
        self._was_connected: set[int] = set()
        self._was_pulled: set[int] = set()

    @property
    def proof(self) -> str | None:
        return None

    def drop(self, proof_id: str) -> None:
        self._open = {n: item for n, item in self._open.items() if item.id != proof_id}
        self.is_done = not self._open

    def see(self, view: View) -> None:
        dead = []
        for number, item in list(self._open.items()):
            flows = self._signals[number].take(view.currents[number])
            if not flows and number not in self._was_connected:
                dead.append(number)
            elif not flows:
                self._was_pulled.add(number)
            elif number in self._was_pulled:
                self.shown[item.id] = "Abgezogen gemeldet und angeklemmt wieder frei."
                del self._open[number]
            else:
                self._was_connected.add(number)
        self.hint = None
        if dead:
            numbers = ", ".join(map(str, dead))
            self.hint = (
                f"An Eingang {numbers} fließt schon jetzt kein Strom. Ist dort etwas ausgelöst?"
            )
        self.is_done = not self._open


# ---- Antriebe und Achsen -------------------------------------------------------------------------


class CompareWatch(Watch):
    """Die Rechnung ist schon aufgegangen, sonst gälte das Profil nicht. Ob die Zahlen darin
    stimmen, steht nur im Datenblatt."""

    step: Step = "compare"

    def answer(self, answer: str) -> None:
        if answer != "compared":
            super().answer(answer)
        self._has_shown("Mit dem Datenblatt verglichen.")


class RestWatch(Watch):
    """Einschalten, Not-Aus drücken, warten, und jemand misst, wie weit Z gesunken ist (ADR-0043).

    SAFETY: Switching the machine off proves nothing. Without an output for its enable a drive keeps
    its motor under power then, and the heaviest Z would seem to hold. The E-stop takes the power
    from every drive, and it is also what lets her sink when nobody expects it.
    """

    def __init__(self, item: Item, holds: bool | None) -> None:
        super().__init__(item)
        self.step: Step = "switch_on"
        self._holds = holds
        self._chain = _Steady()
        self._pressed_at: float | None = None
        self._rested_seconds = 0.0

    def see(self, view: View) -> None:
        is_pressed = not self._chain.take(view.estop_closed)
        if not view.is_off:
            self.step, self.hint, self._pressed_at, self._rested_seconds = "trip", None, None, 0.0
        elif self.step == "trip" and is_pressed:
            self.step, self._pressed_at = "measure", view.now
        if self._pressed_at is None:
            return
        if is_pressed:
            self._rested_seconds = view.now - self._pressed_at
            return
        self._pressed_at = None  # Ab jetzt hat der Antrieb vielleicht wieder Strom.
        if self._rested_seconds < _RESTS_FOR_SECONDS:
            self.step = "switch_on"
            self.hint = (
                f"Der Not-Aus war nur {seconds_text(self._rested_seconds, digits=0)} gedrückt. Z "
                "sinkt vielleicht nur langsam. Bitte noch einmal, mindestens zehn Sekunden lang."
            )

    def measure(self, measured_mm: float) -> None:
        if self.step != "measure":
            raise NotAskedError("Zuerst die Maschine einschalten und dann den Not-Aus drücken.")
        seconds = self._rested_seconds
        if seconds < _RESTS_FOR_SECONDS:
            still = math.ceil(_RESTS_FOR_SECONDS - seconds)
            raise NotAskedError(f"Bitte noch {still} s warten. Z sinkt vielleicht nur langsam.")
        holds = measured_mm <= _HOLDS_WITHIN_MM
        if holds != self._holds:
            self.fixes.append(
                Fix(
                    self.item.id,
                    "axes.z.holds_without_power",
                    holds,
                    self._holds,
                    "Z bleibt ohne Strom stehen." if holds else "Z sinkt ohne Strom ab.",
                )
            )
        waited = seconds_text(seconds, digits=0)
        self._has_shown(f"In {waited} ohne Strom {decimal_text(measured_mm)} mm gesunken.")


class _WayWatch(Watch):
    """Verfolgt, wie weit eine Achse im Einrichtbetrieb seit dem Beginn gefahren ist."""

    def __init__(self, item: Item, profile: MachineProfile) -> None:
        super().__init__(item)
        assert item.axis is not None
        self.step: Step = "drive"
        self._axis = item.axis
        self._drive = profile.axes[item.axis].drive
        self._from_mm: float | None = None
        self._moved_mm = 0.0

    @property
    def moved_mm(self) -> float | None:
        return round(self._moved_mm, 3)

    def see(self, view: View) -> None:
        if view.moved_mm is None:
            self._from_mm = None
            return
        now = view.moved_mm[self._axis]
        if self._from_mm is None:
            # Neu eingeschaltet, zählt er wieder ab null. Was davor war, gilt weiter.
            self._from_mm = now - self._moved_mm
        self._moved_mm = now - self._from_mm


class DirectionWatch(_WayWatch):
    """Ein Schritt ist gefahren, und jemand sagt, wohin."""

    def see(self, view: View) -> None:
        super().see(view)
        has_moved = abs(self._moved_mm) >= _SHORTEST_STEP_MM - _ROUNDING_MM
        self.step = "answer" if has_moved else _once_switched_on(view, "drive")

    def answer(self, answer: str) -> None:
        name = self._axis.upper()
        if answer not in {"as_shown", "reversed", "did_not_move"}:
            super().answer(answer)
        if self.step != "answer":
            raise NotAskedError(f"Achse {name} ist noch nicht gefahren.")
        if answer == "as_shown":
            way = decimal_text(abs(round(self._moved_mm, 3)))
            self._has_shown(f"In Richtung des Pfeils gefahren, {way} mm.")
        elif answer == "did_not_move":
            self.hint = (
                "Die Steuerung hat Schritte ausgegeben. Hat der Antrieb Strom, ist er freigegeben, "
                "und stimmt der Schrittkanal?"
            )
        elif self._drive is None:
            self.hint = "Im Simulator gibt es keinen Antrieb, den man umkehren könnte."
        else:
            turned = not self._drive.reverse
            path = f"axes.{self._axis}.drive.reverse"
            text = f"Achse {name} fährt künftig andersherum."
            self.fixes.append(Fix(self.item.id, path, turned, self._drive.reverse, text))
            self.is_done = True


class ScaleWatch(_WayWatch):
    """Weg laut Steuerung gegen Weg laut Messuhr.

    SAFETY: Only in one direction, and the one she came from. Otherwise the play of the screw is
    measured along, and the new value would be wrong by that.
    """

    def __init__(self, item: Item, profile: MachineProfile, came_from: int) -> None:
        super().__init__(item, profile)
        self._came_from = came_from
        self._farthest_mm = 0.0
        self._has_turned_back = False

    def see(self, view: View) -> None:
        super().see(view)
        way = self._moved_mm * self._came_from
        self._farthest_mm = max(self._farthest_mm, way)
        if way < self._farthest_mm - _ROUNDING_MM:
            self._has_turned_back = True
            self.hint = (
                "Die Achse ist zurückgefahren. Dabei zählt ihr Spiel mit. Bitte zwei Schritte in "
                "einer Richtung fahren, die Messuhr auf null stellen und neu beginnen."
            )
        is_far_enough = way >= SHORTEST_WAY_MM - _ROUNDING_MM and not self._has_turned_back
        self.step = "measure" if is_far_enough else _once_switched_on(view, "drive")

    def measure(self, measured_mm: float) -> None:
        name, moved = self._axis.upper(), abs(round(self._moved_mm, 3))
        if self._has_turned_back:
            raise NotAskedError(str(self.hint))
        if self.step != "measure":
            raise NotAskedError(
                f"Achse {name} ist erst {decimal_text(moved)} mm gefahren. Für ein genaues Maß "
                f"braucht es mindestens {decimal_text(SHORTEST_WAY_MM)} mm, besser 10."
            )
        if measured_mm <= 0.0:
            raise NotAskedError("Zeigt die Messuhr null, ist die Achse nicht gefahren.")
        deviation = measured_mm / moved - 1.0
        percent = f"{decimal_text(round(abs(deviation) * 100.0, 2))} %"
        compared = f"{decimal_text(measured_mm)} mm gemessen, {decimal_text(moved)} mm gefahren"
        if abs(deviation) < LARGEST_DEVIATION:
            self._has_shown(f"{compared}, {percent} Abweichung.")
            return
        if self._drive is None:
            self.hint = "Im Simulator stimmt der Maßstab immer."
            return
        before = self._drive.steps_per_mm
        # SAFETY: Too few millimetres for the steps means too few steps for a millimetre.
        wanted = float(f"{before * moved / measured_mm:.6g}")
        path = f"axes.{self._axis}.drive.steps_per_mm"
        text = (
            f"Achse {name}: {decimal_text(wanted)} statt {decimal_text(before)} Schritte je mm. "
            f"{compared}.{_suspicion(measured_mm / moved)}"
        )
        self.fixes.append(Fix(self.item.id, path, wanted, before, text))
        self.is_done = True


_PARTS: Final[Mapping[int, str]] = {
    2: "die Hälfte",
    4: "ein Viertel",
    5: "ein Fünftel",
    8: "ein Achtel",
    10: "ein Zehntel",
    16: "ein Sechzehntel",
}


def _suspicion(ratio: float) -> str:
    """Nenne eine naheliegende Ursache, wenn der Fehler ein glattes Verhältnis ist."""
    for factor, part in _PARTS.items():
        if abs(ratio / factor - 1.0) < 0.02:
            what = f"{factor}-mal so weit wie verlangt"
        elif abs(ratio * factor - 1.0) < 0.02:
            what = f"nur {part} des verlangten Wegs"
        else:
            continue
        return (
            f" Sie fährt {what}. Meist stimmt dann die Einstellung der Schritte am Antrieb oder "
            "die Steigung nicht."
        )
    return ""


def _once_switched_on(view: View, step: Step) -> Step:
    """Nenne den nächsten Schritt. Ist die Maschine aus, kommt zuerst das Einschalten."""
    return "switch_on" if view.is_off else step


# ---- Referenzfahrt -------------------------------------------------------------------------------


class StopWatch(Watch):
    """Jemand löst ihren Endschalter aus, und die Achse steht. Am besten, während sie fährt."""

    def __init__(self, item: Item, profile: MachineProfile) -> None:
        super().__init__(item)
        assert item.axis is not None
        self._axis = item.axis
        axis = profile.axes[item.axis]
        home = axis.switches.get("home")
        self._limits = [
            f"{item.axis}-{side}"
            for side, signal in axis.switches.items()
            # An ihrem eigenen Referenzschalter soll sie in der Referenzfahrt nicht anhalten.
            if side != "home" and (home is None or signal.input != home.input)
        ]
        self._while_homing = isinstance(axis.homing, SwitchHoming) and bool(self._limits)
        if not self._limits:
            self._limits = [f"{item.axis}-{side}" for side in axis.switches if side != "home"]
        self.step: Step = "home" if self._while_homing else "switch_on"
        self._tripped_at: tuple[float, float] | None = None
        """Als sich der Schalter zum ersten Mal meldete, und wo sie davor zuletzt zu sehen war."""
        self._last_mm: float | None = None
        self._is_tripped = False

    @property
    def tripped(self) -> bool | None:
        return self._is_tripped

    def see(self, view: View) -> None:
        here = view.place_mm[self._axis]
        before, self._last_mm = here if self._last_mm is None else self._last_mm, here
        stands = abs(here - before) < _ROUNDING_MM
        self._is_tripped = any(view.tripped[name] for name in self._limits)
        if self._tripped_at is not None:
            self._wait_for_the_stop(view, here, stands=stands)
            return
        was_watching = self.step == "stop_it"
        if self._while_homing:
            self._watch_the_homing(view, was_watching=was_watching)
        else:
            is_over = view.is_off and not (was_watching and self._is_tripped)
            self.step = "switch_on" if is_over else "stop_it"
        if was_watching and self._is_tripped:
            self._tripped_at = view.now, before

    def _watch_the_homing(self, view: View, *, was_watching: bool) -> None:
        if view.activity == "homing":
            self.step, self.hint = "stop_it", None
            return
        if was_watching and self._is_tripped:
            return
        self.step = _once_switched_on(view, "home")
        if was_watching:
            self.hint = (
                "Die Referenzfahrt war zu Ende, ohne dass sich der Endschalter gemeldet hat. Bitte "
                "noch einmal, und ihn festhalten, bis die Achse steht."
            )

    def _wait_for_the_stop(self, view: View, here: float, *, stands: bool) -> None:
        assert self._tripped_at is not None
        at, place = self._tripped_at
        if view.is_off and stands:
            # Zwischen zwei Blicken weiß niemand genauer, wo sie dabei war. Also nie zu wenig.
            way = decimal_text(math.ceil(abs(here - place) * 10.0) / 10.0)
            how = (
                f"Sie stand nach höchstens {way} mm."
                if self._while_homing
                else "Die Maschine ging aus."
            )
            self._has_shown(f"Ausgelöst. {how}")
        elif view.now - at > _GOES_OFF_WITHIN_SECONDS:
            # SAFETY: The very thing this is about. Nobody may overlook it.
            self._tripped_at, self.step = None, "home" if self._while_homing else "switch_on"
            self.hint = (
                "Der Endschalter hat sich gemeldet, aber die Maschine ging nicht aus. Nicht "
                "weiterarbeiten, bis das geklärt ist."
            )


class ReferenceWatch(Watch):
    """Die Achse hat ihren Schalter gefunden, und er ist danach wieder frei."""

    step: Step = "home"

    def __init__(self, item: Item, profile: MachineProfile) -> None:
        super().__init__(item)
        assert item.axis is not None
        self._axis = item.axis
        self._on_switch = isinstance(profile.axes[item.axis].homing, SwitchHoming)
        self._had_none: bool | None = None
        self._name = f"{item.axis}-home"

    def see(self, view: View) -> None:
        self.step = _once_switched_on(view, "home")
        if not view.homed[self._axis]:
            # SAFETY: One from before proves nothing about what the switch does now.
            self._had_none, self.hint = True, None
            return
        if self._had_none is None:
            self._had_none = False
            self.hint = (
                "Die Achse ist schon referenziert. Bitte noch einmal beginnen."
                if self._on_switch
                else "Die Achse ist schon referenziert. Bitte die Maschine aus- und wieder "
                "einschalten und die Achse an ihre Marke stellen."
            )
        if not self._had_none or view.activity != "idle":
            return
        self._had_none = False
        if not self._on_switch:
            self._has_shown("An der Marke gesetzt.")
        elif view.tripped.get(self._name, False):
            self.hint = (
                "Referenziert, aber der Schalter ist noch ausgelöst. Im Profil den Weg danach "
                "(backoff_mm) größer eintragen, sonst fährt die Achse beim nächsten Mal zuerst "
                "falsch herum los."
            )
        else:
            self._has_shown("Schalter gefunden, und er ist wieder frei.")


# ---- Spindel -------------------------------------------------------------------------------------


class SpindleWatch(Watch):
    """Sie lief, „Drehzahl erreicht“ kam und ging, und jemand sagt, wie herum."""

    def __init__(self, item: Item, profile: MachineProfile) -> None:
        super().__init__(item)
        self.step: Step = "run"
        self._wanted = item.id.removeprefix("spindle.")
        self._reports = profile.spindle.at_speed is not None
        self._coasts_s = profile.spindle.spinup_s or 0.0
        self._began_at: float | None = None
        self._ended_at = 0.0
        self._reached_after: float | None = None
        self._has_run = self._is_reached = False

    @property
    def tripped(self) -> bool | None:
        return self._is_reached if self._reports else None

    def see(self, view: View) -> None:
        was_reached, self._is_reached = self._is_reached, view.tripped.get("at-speed", False)
        if view.turns == self._wanted:
            if self._began_at is None:
                self._began_at, self._reached_after = view.now, None
                self._has_run = True
                self.hint = (
                    "„Drehzahl erreicht“ stand schon an, bevor die Spindel lief."
                    if was_reached
                    else None
                )
            if self._is_reached and self._reached_after is None and self.hint is None:
                # Ein schneller Umrichter meldet es noch vor dem nächsten Blick.
                self._reached_after = max(view.now - self._began_at, _LOOKS_EVERY_SECONDS)
            self._ended_at = view.now
            return
        self._began_at = None
        if not self._has_run:
            return
        if self._is_reached:
            if view.now - self._ended_at > self._coasts_s + _GOES_OFF_WITHIN_SECONDS:
                self.hint = "„Drehzahl erreicht“ steht noch an, obwohl die Spindel aus ist."
            return  # Sonst läuft sie noch aus.
        if self._reports and self._reached_after is None:
            self._has_run = False
            self.hint = self.hint or (
                "„Drehzahl erreicht“ kam nicht. Meldet der Umrichter es an diesem Eingang, und "
                "erreicht die Spindel ihre Drehzahl?"
            )
            return
        self.step = "answer"

    def answer(self, answer: str) -> None:
        if answer not in {"right_way", "wrong_way", "did_not_turn"}:
            super().answer(answer)
        if self.step != "answer":
            raise NotAskedError("Die Spindel ist noch nicht gelaufen.")
        if answer == "right_way":
            after = self._reached_after
            reached = (
                "" if after is None else f" Drehzahl erreicht nach {seconds_text(after, digits=1)}."
            )
            self._has_shown(f"Richtig herum.{reached}")
            return
        self.step, self._has_run = "run", False
        self.hint = (
            "Dreht sie falsch herum: bei Drehstrom am Umrichter zwei Motorphasen tauschen, oder "
            "dort die Drehrichtung umkehren."
            if answer == "wrong_way"
            else "Die Steuerung hat sie eingeschaltet. Stimmen Freigabe und Sollwert am Umrichter?"
        )


def watch_for(item: Item, profile: MachineProfile, came_from: int) -> Watch:
    """Nenne die Aufsicht für diesen Punkt. ``came_from``: in welche Richtung die Achse zuletzt
    fuhr, 0, wenn sie noch nicht gefahren ist."""
    kind = item.id.split(".")[0]
    if kind == "scale":
        return ScaleWatch(item, profile, came_from)
    with_profile: Mapping[str, type[Any]] = {
        "direction": DirectionWatch,
        "stop": StopWatch,
        "reference": ReferenceWatch,
        "spindle": SpindleWatch,
    }
    if kind in with_profile:
        return cast(Watch, with_profile[kind](item, profile))
    if kind == "rest":
        return RestWatch(item, profile.axes["z"].holds_without_power)
    alone: Mapping[str, type[Watch]] = {
        "cable": CableWatch,
        "estop": EstopWatch,
        "switch": SwitchWatch,
        "fault": SwitchWatch,
        "drive": CompareWatch,
    }
    return alone[kind](item)
