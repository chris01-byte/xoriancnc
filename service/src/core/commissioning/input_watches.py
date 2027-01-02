"""Karte, Not-Aus, Schalter und Drähte: Dafür bleibt die Maschine aus (ADR-0042)."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping, Sequence
from typing import Final, Literal

from config.inputs import uses_by_input
from config.profile import MachineProfile
from core.commissioning.items import Item
from core.commissioning.proof import Fix
from core.commissioning.watch import NotAskedError, Steady, Step, View, Watch, listed

_SETTLES_AFTER_SECONDS: Final = 0.5
"""Hat sich so lange nichts mehr geändert, steht fest, wer sich alles gemeldet hat. Zwei Schalter an
derselben Nocke lösen kurz nacheinander aus."""


class CableWatch(Watch):
    """Antwortet die Karte nicht mehr, muss die Steuerung es merken und abschalten."""

    step: Step = "unplug"

    def see(self, view: View) -> None:
        if view.has_lost_the_card:
            self.has_shown("Abgezogen. Die Steuerung hat es bemerkt und abgeschaltet.")


class _Reports:
    """Sammelt jede Klemme, die sich von einem Loslassen zum nächsten gemeldet hat."""

    def __init__(self, view: View, *, only_when_opening: bool = False) -> None:
        """``only_when_opening``: Es geht um einen Öffner. Beginnt irgendwo erst jetzt Strom zu
        fließen, hat sich dort nichts gemeldet, sondern es kam etwas in Ruhe."""
        self._only_when_opening = only_when_opening
        self.start_again(view)

    def start_again(self, view: View) -> None:
        """So, wie es jetzt ist, ist es in Ruhe."""
        self.at_rest = list(view.currents)
        self._steady = [Steady(False) for _ in view.currents]
        self._grew_at = self._changed_at = view.now
        self.found = self.now = frozenset[int]()
        """Was sich seit dem letzten Loslassen gemeldet hat, und was sich gerade meldet."""
        self.is_settled = self.is_stuck = False
        self._told = frozenset[int]()

    def take(self, view: View) -> None:
        """Nimm den nächsten Augenblick."""
        if self.is_over:
            self.found = self._told = frozenset()
        now = set()
        for number, flows in enumerate(view.currents):
            if not self._steady[number].take(flows != self.at_rest[number]):
                continue
            if self._only_when_opening and flows:
                self.at_rest[number], self._steady[number] = True, Steady(False)
            else:
                now.add(number)
        if now != self.now:
            self.now, self._changed_at = frozenset(now), view.now
        if not self.now <= self.found:
            self.found |= self.now
            self._grew_at = view.now
        lasts = view.now - self._grew_at >= _SETTLES_AFTER_SECONDS
        self.is_settled = bool(self.found) and (lasts or not self.now)
        # Einer von mehreren bleibt, wie er ist, etwa weil die Achse jetzt auf ihm steht.
        rests = view.now - self._changed_at >= _SETTLES_AFTER_SECONDS
        self.is_stuck = self.is_told and bool(self.now) and self.now != self.found and rests

    @property
    def is_over(self) -> bool:
        """Melde, ob alles wieder so ist wie am Anfang."""
        return bool(self.found) and not self.now

    @property
    def is_told(self) -> bool:
        """Melde, ob :meth:`verdict` darüber schon gesprochen hat."""
        return bool(self.found) and self._told == self.found

    def verdict(self) -> frozenset[int] | None:
        """Nenne, wer sich alles gemeldet hat, sobald es feststeht, und jedes Mal nur einmal.

        SAFETY: Whatever did not count while it was held down must not count a moment later, just
        because it is still held.
        """
        if not self.is_settled or self.is_told:
            return None
        self._told = self.found
        return self.found


class _InputWatch(Watch):
    """Achtet auf einen Eingang und darauf, ob sich stattdessen oder zugleich ein anderer meldet."""

    def __init__(self, item: Item) -> None:
        super().__init__(item)
        assert item.use is not None
        self._use = item.use
        self._mine: Final = item.use.signal.input
        self._signal = Steady()
        self._reports: _Reports | None = None
        self._suspect: int | None = None
        """Diese Klemme hat sich zuletzt allein gemeldet und ist nicht die verlangte."""
        self._found_at: int | None = None
        """Diese ist es wirklich. Jetzt soll sie nur noch wieder in Ruhe kommen."""

    @property
    def tripped(self) -> bool | None:
        return self._signal.value if self._found_at is None else True

    def _waits_for_rest(self, reports: _Reports) -> bool:
        """Sage, ob nur noch zu warten ist, bis jemand den gefundenen Schalter loslässt.

        SAFETY: The next item may expect just that input. Held a moment too long, the same switch
        would count as the one that is asked for next.
        """
        if self._found_at is None:
            return False
        self.is_done = self._found_at not in reports.now
        return True

    def _names_exactly_one(self, found: Collection[int], again: str) -> int | None:
        """Nenne die Klemme, die sich gemeldet hat, wenn es ohne Zweifel nur eine war.

        SAFETY: Two at once prove nothing about either of them, and neither do two after another
        (B-411, B-416). The E-stop takes the power from the drives, and their faults drop with it.
        Then the key on the screen would name one of them, and it would go into the profile.
        """
        suspect, self._suspect, self.other_terminal = self._suspect, None, None
        if len(found) > 1:
            self.hint = f"Zugleich haben sich Eingang {listed(set(found))} gemeldet. {again}"
            return None
        (number,) = found
        if suspect is not None and suspect != number:
            both = listed({suspect, number})
            self.hint = f"Nacheinander haben sich Eingang {both} gemeldet. {again}"
            return None
        self.hint = None
        if number != self._mine:
            self._suspect = self.other_terminal = number
        return number

    def answer(self, answer: str, terminal: int | None = None) -> None:
        if answer != "this_switch":
            super().answer(answer, terminal)
        number, reports = self.other_terminal, self._reports
        if number is None or reports is None or terminal != number:
            # SAFETY: He answered what stood on his screen a moment ago. Another terminal than that
            # one must not get into the profile.
            raise NotAskedError(
                "Inzwischen hat sich etwas anderes gemeldet. Bitte noch einmal auslösen und erst "
                "dann antworten."
            )
        self.wrong[self.item.id] = tuple(self._fixes_for(number, reports))
        self._found_at, self.other_terminal, self.hint = number, None, None
        self.step = "clear"
        self.is_done = number not in reports.now

    def _fixes_for(self, number: int, reports: _Reports) -> Iterator[Fix]:
        """Nenne, was im Profil anders heißen muss, wenn er wirklich an dieser Klemme hängt."""
        text = f"{self._use.label}: Eingang {number} statt {self._mine}."
        yield Fix(f"{self._use.path}.input", number, self._mine, text)

    def _other_contact(self, contact: str) -> Fix:
        kind = "Öffner" if contact == "normally_closed" else "Schließer"
        text = f"{self._use.label}: {kind}."
        return Fix(f"{self._use.path}.contact", contact, self._use.signal.contact, text)


class SwitchWatch(_InputWatch):
    """Verlangt ist genau dieser Schalter. Nur sein Eingang meldet sich und wird wieder frei."""

    def __init__(self, item: Item) -> None:
        super().__init__(item)
        self.step: Step = "trip"
        self._began_tripped = False
        self._again = f"Bitte nur {self._use.label} auslösen, von Hand und nicht mit der Achse."

    def see(self, view: View) -> None:
        is_tripped = self._signal.take(view.tripped[self._use.name])
        reports = self._reports
        if reports is None or (self._found_at is None and reports.is_stuck):
            # So wie es jetzt ist, bleibt es. Von hier aus zählt es neu.
            self._reports, self._began_tripped, self._suspect = _Reports(view), is_tripped, None
            self.step = "clear" if is_tripped else "trip"
            if is_tripped:
                self.hint = _already_tripped(self._use.kind)
            return
        reports.take(view)
        if self._waits_for_rest(reports) or not reports.found:
            return
        counts = self._suspect is None and not self._began_tripped and not reports.is_told
        if counts and reports.found == {self._mine}:
            self.step, self.hint = "clear", None
            if reports.is_over:
                self.has_shown(f"Eingang {self._mine} hat sich gemeldet und ist wieder frei.")
        elif (found := reports.verdict()) is not None:
            self.step = "clear" if self._began_tripped else "trip"
            if self._names_exactly_one(found, self._again) == self._mine:
                # SAFETY: It reported from the beginning. A switch the wrong way round looks just
                # like this while somebody presses it. Only he knows which of the two it was.
                self.step, self.hint = "answer", _FREE_NOW

    def answer(self, answer: str, terminal: int | None = None) -> None:
        if answer != "inverted":
            super().answer(answer, terminal)
            return
        if self.step != "answer":
            raise NotAskedError(
                "Umgekehrt ist er nur, wenn er sich von Anfang an meldet und damit aufhört, "
                "sobald ihn jemand betätigt."
            )
        is_closed = self._use.signal.is_normally_closed
        self.is_wrong(self._other_contact("normally_open" if is_closed else "normally_closed"))

    def _fixes_for(self, number: int, reports: _Reports) -> Iterator[Fix]:
        yield from super()._fixes_for(number, reports)
        # SAFETY: At a normally closed contact current flows while nobody touches it.
        contact = "normally_closed" if reports.at_rest[number] else "normally_open"
        if contact != self._use.signal.contact:
            yield self._other_contact(contact)


_FREE_NOW: Final = (
    "Jetzt meldet er sich nicht mehr. Stand vorher die Achse darauf oder war der Draht ab, noch "
    "einmal beginnen. Drückt ihn gerade jemand, meldet er sich umgekehrt."
)


def _already_tripped(kind: str) -> str:
    elsewhere = "Oder er hängt an einer anderen Klemme: Dann einfach auslösen, und sie zeigt sich."
    if kind in {"drive_fault", "spindle_fault"}:
        return (
            "Hier liegt schon eine Störung an. Hat der Antrieb Strom? Sonst ist die Meldung als "
            f"falsche Kontaktart eingetragen. {elsewhere}"
        )
    return (
        "Er meldet sich schon, obwohl ihn niemand betätigt. Steht die Achse darauf, von Hand "
        "wegschieben. Sonst ist sein Draht ab, oder er ist als falsche Kontaktart eingetragen. "
        f"{elsewhere}"
    )


class EstopWatch(_InputWatch):
    """Drücken, entriegeln, Draht abziehen, anklemmen: alle vier Wechsel.

    SAFETY: Pressing does not tell which input is his. Everything drops that loses its power with
    the drives. Only his own wire tells, and only if nothing else reports while it is off (B-411).
    """

    def __init__(self, item: Item, profile: MachineProfile) -> None:
        super().__init__(item)
        self.step: Step = "trip"
        self._uses: Final = uses_by_input(profile)
        self._phase: Literal["press", "release", "pull", "connect"] = "press"
        self._has_reacted = False
        """Beim Drücken hat sich der Eingang aus dem Profil gemeldet."""

    def see(self, view: View) -> None:
        self._signal.take(not view.estop_closed)
        reports = self._reports
        if reports is None:
            self._reports = _Reports(view, only_when_opening=True)
            if not view.currents[self._mine]:
                self.step, self.hint = "clear", _CHAIN_IS_OPEN
            return
        reports.take(view)
        if self._waits_for_rest(reports):
            return
        match self._phase:
            case "press":
                self._watch_the_button(reports)
            case "release":
                self._wait_for_the_release(reports, view)
            case "pull":
                self._watch_his_wire(reports, view)
        if self._phase == "connect" and self._mine not in reports.now:
            self.has_shown(
                "Gedrückt, entriegelt, Draht abgezogen und angeklemmt: jedes Mal gesehen."
            )

    def _watch_the_button(self, reports: _Reports) -> None:
        if self._mine in reports.found:
            self._has_reacted, self._phase, self.step, self.hint = True, "release", "clear", None
        elif reports.is_settled:
            self._phase, self.step = "release", "clear"
            self.hint = (
                f"Eingang {self._mine} hat sich dabei nicht gemeldet, dafür Eingang "
                f"{listed(reports.found)}. Welcher zum Not-Aus gehört, zeigt danach sein Draht."
            )
        elif self.step == "clear" and reports.at_rest[self._mine]:
            self.step, self.hint = "trip", None  # Jetzt ist die Kette geschlossen.

    def _wait_for_the_release(self, reports: _Reports, view: View) -> None:
        """Warte auf ihn selbst. Die Antriebe brauchen danach noch eine Weile, bis sie laufen."""
        is_pressed = (
            self._mine in reports.now if self._has_reacted else reports.now == reports.found
        )
        if is_pressed:
            return
        unused = reports.found - self._uses.keys()
        if self._has_reacted and unused:
            self.hint = (
                f"Auch Eingang {listed(unused)} hat sich gemeldet. Im Profil hat er keine Aufgabe. "
                "Hängt der Not-Aus in Wirklichkeit dort, zeigt es sein Draht."
            )
        self._phase, self.step = "pull", "pull_wire"
        reports.start_again(view)

    def _watch_his_wire(self, reports: _Reports, view: View) -> None:
        if reports.is_stuck:
            reports.start_again(view)
            return
        found = reports.verdict()
        again = "Bitte nur den einen Draht abziehen, am Hilfskontakt des Not-Aus."
        if found is None or self._names_exactly_one(found, again) != self._mine:
            return
        if self._has_reacted:
            self._phase, self.step = "connect", "reconnect"
            return
        self.hint = (
            f"Das war der Draht an Eingang {self._mine}. Beim Drücken hat er sich aber nicht "
            "gemeldet. Hängt er wirklich am Hilfskontakt des Not-Aus?"
        )

    def answer(self, answer: str, terminal: int | None = None) -> None:
        super().answer(answer, terminal)
        self.step = "reconnect"

    def _fixes_for(self, number: int, reports: _Reports) -> Iterator[Fix]:
        yield from super()._fixes_for(number, reports)
        for use in self._uses.get(number, ()):
            # Ohne das wäre das neue Profil ungültig, und weiter käme hier niemand.
            text = (
                f"{use.label}: Eingang {self._mine} statt {number}, vermutlich vertauscht. Ob es "
                "stimmt, zeigt sich, wenn er selbst an der Reihe ist."
            )
            yield Fix(f"{use.path}.input", self._mine, number, text)


_CHAIN_IS_OPEN: Final = (
    "Die Kette ist schon offen. Zuerst alle Not-Aus-Taster entriegeln und, wenn es eines gibt, das "
    "Sicherheitsrelais zurücksetzen. Sind alle entriegelt, ist der Draht ab, oder er hängt an "
    "einer anderen Klemme: Dann den Not-Aus drücken, und sie zeigt sich."
)


class WiresWatch(Watch):
    """Achtet auf alle Drähte zugleich. Wer einen Stecker abzieht, erledigt mehrere auf einmal."""

    step: Step = "pull_wires"

    def __init__(self, items: Sequence[Item]) -> None:
        super().__init__(items[0])
        self._open: Mapping[int, Item] = {item.terminals[0]: item for item in items}
        self._signals = {number: Steady() for number in self._open}
        self._was_connected: set[int] = set()
        self._was_pulled: set[int] = set()

    @property
    def proof(self) -> str | None:
        return None

    def drop(self, proof_id: str) -> None:
        self._open = {n: item for n, item in self._open.items() if item.id != proof_id}
        self.is_done = not self._open

    def see(self, view: View) -> None:
        dead, still_open = [], dict(self._open)
        for number, item in self._open.items():
            flows = self._signals[number].take(view.currents[number])
            if not flows and number not in self._was_connected:
                dead.append(number)
            elif not flows:
                self._was_pulled.add(number)
            elif number in self._was_pulled:
                self.shown[item.id] = "Abgezogen gemeldet und angeklemmt wieder frei."
                del still_open[number]
            else:
                self._was_connected.add(number)
        self._open, self.hint = still_open, None
        if dead:
            numbers = ", ".join(map(str, dead))
            self.hint = (
                f"An Eingang {numbers} fließt schon jetzt kein Strom. Ist dort etwas ausgelöst?"
            )
        self.is_done = not self._open
