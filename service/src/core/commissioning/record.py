"""Hält fest, was nachgewiesen ist, und was ohne Nachweis nicht geht (ADR-0042).

SAFETY: The order of the pages is part of the protection. First the E-stop and the switches have
been seen to work, then the drives get power, and only then something moves.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from config.profile import MachineProfile, SwitchHoming
from core.commissioning.items import PAGE_NAMES, PAGES, Item, Page, items_of
from core.commissioning.proof import Proof
from core.commissioning.watches import Fix, NotAskedError, View, Watch, WiresWatch, watch_for
from core.errors import CommandRejectedError
from core.operation_log import record
from core.state_machine import AXES, AxisName
from core.texts import timestamp

BEFORE_POWER: Final[tuple[Page, ...]] = ("card", "estop", "switches")
"""Ohne diese Seiten lässt sich die Maschine nicht einschalten."""
BEFORE_SETUP: Final[tuple[Page, ...]] = (*BEFORE_POWER, "drives")
_WITHOUT_POWER: Final = frozenset[Page]({"card", "estop", "switches", "probes"})
"""SAFETY: There somebody pulls wires and presses switches, with his hands in the machine."""
_IN_A_ROW: Final = frozenset[Page]({"switches", "probes"})
"""Hier geht es nach einem Punkt von selbst mit dem nächsten weiter."""
_WHERE: Final = "Unter „Konfiguration“ die „Inbetriebnahme“ öffnen."


@dataclass
class _Run:
    """Gerade prüft jemand etwas."""

    page: Page
    by: str
    client: str
    watch: Watch


class Commissioning:
    """Die Inbetriebnahme einer Maschine mit ihrem jetzigen Profil."""

    def __init__(
        self,
        profile: MachineProfile,
        proofs: Callable[[], Mapping[str, Proof]],
        keep: Callable[[Mapping[str, Proof]], None],
    ) -> None:
        """``proofs`` nennt die Nachweise dieser Maschine, ``keep`` hebt sie auf."""
        self._profile = profile
        self._items = {item.id: item for item in items_of(profile)}
        self._proofs = proofs
        self._keep = keep
        self._run: _Run | None = None
        self._fixes: dict[str, tuple[Fix, ...]] = {}
        self._revision = 0
        self._ways: dict[AxisName, int] = dict.fromkeys(AXES, 0)
        """In diese Richtung fuhr jede Achse im Einrichtbetrieb zuletzt, 0 für noch gar nicht."""
        self._last_moved: Mapping[str, float] | None = None

    # ---- Was ohne Nachweis nicht geht --------------------------------------------------------

    @property
    def is_required(self) -> bool:
        """Melde, ob ohne Nachweise etwas gesperrt ist. Im Simulator kann nichts geschehen."""
        return self._profile.has_card and self._profile.obstacle is None

    def require(self, pages: Collection[Page], what: str) -> None:
        """Lehne ab, solange auf einer dieser Seiten etwas fehlt."""
        missing = [PAGE_NAMES[page] for page in PAGES if page in pages and self._is_open(page)]
        if self.is_required and missing:
            names = " und ".join([", ".join(missing[:-1]), missing[-1]] if missing[1:] else missing)
            text = f"{what} geht erst, wenn die Inbetriebnahme so weit ist. Es fehlt: {names}."
            raise CommandRejectedError("not_available", f"{text} {_WHERE}")

    def require_directions(self, axes: Iterable[AxisName]) -> None:
        """Lehne eine Referenzfahrt ab, solange eine dieser Achsen vielleicht verkehrt herum fährt.

        SAFETY: She searches her switch. The wrong way round she never finds it and runs into the
        other end of her travel.
        """
        names = [
            axis.upper()
            for axis in axes
            if axis in self.directions_unproven
            and isinstance(self._profile.axes[axis].homing, SwitchHoming)
        ]
        if names:
            text = (
                f"Ob {' und '.join(names)} in die richtige Richtung fährt, hat noch niemand "
                "nachgewiesen. Ihren Referenzschalter fände sie sonst vielleicht nie."
            )
            raise CommandRejectedError("not_available", f"{text} {_WHERE}")

    @property
    def directions_unproven(self) -> tuple[AxisName, ...]:
        """Nenne die Achsen, von denen niemand weiß, wohin sie fahren."""
        if not self.is_required:
            return ()
        return tuple(axis for axis in AXES if self._state(f"direction.{axis}") != "proven")

    @property
    def missing_for_programs(self) -> tuple[str, ...]:
        """Nenne die Seiten, auf denen noch etwas fehlt, was ein Programm voraussetzt."""
        if not self.is_required:
            return ()
        return tuple(PAGE_NAMES[page] for page in PAGES if page != "probes" and self._is_open(page))

    # ---- Stand -------------------------------------------------------------------------------

    def _state(self, proof_id: str) -> str:
        item, proof = self._items.get(proof_id), self._proofs().get(proof_id)
        if item is None or proof is None:
            return "open"
        if proof.basis != item.basis:
            # SAFETY: It was shown at another terminal or with another drive.
            return "outdated"
        return "skipped" if proof.is_skipped else "proven"

    def _open_items(self, page: Page) -> list[Item]:
        return [
            item
            for item in self._items.values()
            if item.page == page and self._state(item.id) in {"open", "outdated"}
        ]

    def _is_open(self, page: Page) -> bool:
        return bool(self._open_items(page))

    def summary(self) -> dict[str, object]:
        """Liefere das Statusfeld."""
        used = {item.page for item in self._items.values()}
        pages = {
            page: "absent" if page not in used else "open" if self._is_open(page) else "done"
            for page in PAGES
        }
        return {
            "revision": self._revision,
            "pages": pages,
            "next": next((page for page in PAGES if pages[page] == "open"), None),
            "running": self._running(),
            "required": self.is_required,
            "directions_unproven": list(self.directions_unproven),
        }

    def _running(self) -> dict[str, object] | None:
        run = self._run
        if run is None:
            return None
        watch = run.watch
        return {
            "page": run.page,
            "proof": watch.proof,
            "by": run.by,
            "step": watch.step,
            "tripped": watch.tripped,
            "other_terminal": watch.other_terminal,
            "moved_mm": watch.moved_mm,
            "hint": watch.hint,
        }

    def document(self) -> dict[str, object]:
        """Liefere die Antwort auf ``commissioning.get``."""
        proofs = self._proofs()
        found = []
        for item in self._items.values():
            proof, state = proofs.get(item.id), self._state(item.id)
            found.append(
                {
                    "id": item.id,
                    "page": item.page,
                    "state": state,
                    "can_skip": item.can_skip,
                    "terminals": list(item.terminals),
                    "about": item.about,
                    "result": None if proof is None else proof.result,
                    "by": None if proof is None else proof.by,
                    "at": None if proof is None else proof.at,
                }
            )
        return {
            "revision": self._revision,
            "machine": self._profile.machine_name,
            "proofs": found,
            "corrections": [fix.as_document() for fixes in self._fixes.values() for fix in fixes],
        }

    # ---- Prüfen ------------------------------------------------------------------------------

    def begin(
        self, page: Page, by: str, client: str, proof_id: str | None, view: View | None
    ) -> None:
        """Achte ab jetzt auf die Signale dieser Seite."""
        of_the_page = [item for item in self._items.values() if item.page == page]
        if not of_the_page:
            text = (
                f"Auf der Seite „{PAGE_NAMES[page]}“ gibt es an dieser Maschine nichts zu prüfen."
            )
            raise CommandRejectedError("not_available", text)
        before = PAGES[: PAGES.index(page)]
        missing = [PAGE_NAMES[other] for other in before if self._is_open(other)]
        if missing:
            # SAFETY: See above. This is not for the screen to decide.
            text = f"Zuerst kommt die Seite „{missing[0]}“."
            raise CommandRejectedError("not_available", text)
        if view is None:
            raise CommandRejectedError("internal_error", "Der Status ist gerade nicht lesbar.")
        if page in _WITHOUT_POWER and not view.is_off:
            text = "Dafür muss die Maschine ausgeschaltet sein: Hier fasst jemand Schalter und "
            raise CommandRejectedError("busy", f"{text}Drähte an.")
        if proof_id is None:
            item = next(iter(self._open_items(page)), of_the_page[0])
        elif (found := self._items.get(proof_id)) is None or found.page != page:
            raise CommandRejectedError("not_found", "Diesen Punkt gibt es auf dieser Seite nicht.")
        else:
            item = found
        watch = self._watch(item, repeats=proof_id is not None)
        # SAFETY: From this very moment on. A step right after it would be missing in the scale.
        watch.see(view)
        self._run = _Run(page, by.strip(), client, watch)

    def _watch(self, item: Item, *, repeats: bool = False) -> Watch:
        if item.id == "card":
            text = "Die Karte erkennt die Steuerung von selbst, sobald sie mit ihr läuft."
            raise CommandRejectedError("not_available", text)
        if item.id.startswith("wire."):
            wires = [other for other in self._open_items(item.page) if _is_a_wire(other)]
            # Wer einen Draht noch einmal prüft, meint nur diesen.
            return WiresWatch([item] if repeats and item not in wires else wires or [item])
        came_from = self._ways[item.axis] if item.axis is not None else 0
        if item.id.startswith("scale.") and came_from == 0:
            text = (
                "Bitte zuerst zwei Schritte in die Richtung fahren, in der gemessen wird. Dann "
                "ist das Spiel heraus. Danach die Messuhr auf null stellen."
            )
            raise CommandRejectedError("not_available", text)
        self._fixes.pop(item.id, None)
        return watch_for(item, self._profile, came_from)

    def end(self) -> None:
        """Achte nicht weiter darauf. Was nachgewiesen ist, bleibt."""
        self._run = None

    def client_disconnected(self, client: str) -> None:
        """Wer es begonnen hat, ist weg. Dann sieht niemand, was verlangt ist."""
        if self._run is not None and self._run.client == client:
            self.end()

    def observe(self, status: Mapping[str, Any], now: float, *, lost_card: bool) -> None:
        """Nimm den nächsten Status. Kommt alle 0,1 s, auch wenn gerade niemand etwas prüft."""
        view = View.of(status, now, lost_card=lost_card)
        if view is None:
            return
        is_ready = status["link"]["linuxcnc"] == "connected"
        if is_ready:
            self._follow_the_ways(view)
            if "card" in self._items and self._state("card") != "proven":
                self._show("card", None, f"Die Steuerung läuft mit der {self._profile.card.label}.")
        run = self._run
        if run is None or not (is_ready or lost_card):
            return
        if run.page in _WITHOUT_POWER and is_ready and not view.is_off:
            self.end()  # Jemand hat eingeschaltet.
            return
        watch = run.watch
        if not watch.is_done:
            watch.see(view)
        for proof_id, result in watch.shown.items():
            self._show(proof_id, run.by, result)
        watch.shown.clear()
        self._go_on(run, view)

    def _go_on(self, run: _Run, view: View) -> None:
        """Ist dieser Punkt erledigt, komm zum nächsten, oder höre auf."""
        watch = run.watch
        if watch.fixes:
            self._fixes[watch.item.id] = tuple(watch.fixes)
            watch.fixes = []
            self._revision += 1
        if not watch.is_done:
            return
        if run.page in _IN_A_ROW:
            left = [item for item in self._open_items(run.page) if item.id not in self._fixes]
            if left:
                run.watch = self._watch(left[0])
                run.watch.see(view)  # So war es, bevor jemand nach dem nächsten greift.
                return
            self._look_once_more(run.page, view)
        self.end()

    def _look_once_more(self, page: Page, view: View) -> None:
        """Am Ende einer Seite muss jeder Schalter in Ruhe sein.

        SAFETY: One wired the wrong way round may have slipped through: pressed when it should have
        been free, and the other way round.
        """
        for item in self._items.values():
            use = item.use
            if item.page != page or use is None or _is_a_wire(item):
                continue
            if view.tripped.get(use.name) and self._state(item.id) == "proven":
                self.discard(item.id)

    def _follow_the_ways(self, view: View) -> None:
        """Merke dir, in welche Richtung jede Achse im Einrichtbetrieb zuletzt fuhr."""
        before, self._last_moved = self._last_moved, view.moved_mm
        if view.moved_mm is None:
            self._ways = dict.fromkeys(AXES, 0)  # Inzwischen kann jemand woanders gefahren sein.
        elif before is not None:
            for axis in AXES:
                way = view.moved_mm[axis] - before[axis]
                if abs(way) > 0.0005:
                    self._ways[axis] = 1 if way > 0 else -1

    # ---- Was nur ein Mensch weiß -------------------------------------------------------------

    def answer(
        self, proof_id: str, answer: str | None, measured_mm: float | None, view: View | None
    ) -> None:
        """Nimm, was der Bediener gesehen oder gemessen hat."""
        run = self._run
        if run is None or run.watch.proof != proof_id:
            raise CommandRejectedError("not_available", "Dieser Punkt ist gerade nicht dran.")
        try:
            if measured_mm is not None:
                run.watch.measure(measured_mm)
            else:
                run.watch.answer(str(answer))
        except NotAskedError as error:
            raise CommandRejectedError("not_available", str(error)) from error
        for shown, result in run.watch.shown.items():
            self._show(shown, run.by, result)
        run.watch.shown.clear()
        if view is not None:
            self._go_on(run, view)

    def skip(self, proof_id: str, by: str, reason: str) -> None:
        """Übergehe einen Punkt, der sich an dieser Maschine nicht prüfen lässt."""
        item = self._items.get(proof_id)
        if item is None:
            raise CommandRejectedError(
                "not_found", "Diesen Punkt gibt es an dieser Maschine nicht."
            )
        if not item.can_skip:
            text = f"{item.label} lässt sich nicht übergehen."
            raise CommandRejectedError("not_available", text)
        self._show(proof_id, by.strip(), reason.strip(), is_skipped=True)
        if self._run is not None:
            self._run.watch.drop(proof_id)

    def discard(self, proof_id: str) -> None:
        """Dieser Punkt ist neu nachzuweisen."""
        if proof_id not in self._items:
            raise CommandRejectedError(
                "not_found", "Diesen Punkt gibt es an dieser Maschine nicht."
            )
        proofs = dict(self._proofs())
        if proofs.pop(proof_id, None) is None:
            return
        self._keep(proofs)
        self._revision += 1
        label = self._items[proof_id].label
        record("commissioning", "info", f"{label}: neu nachzuweisen.", proof=proof_id)

    def _show(
        self, proof_id: str, by: str | None, result: str, *, is_skipped: bool = False
    ) -> None:
        item = self._items[proof_id]
        proof = Proof(timestamp(datetime.now(UTC)), by, result, item.basis, is_skipped)
        self._keep({**self._proofs(), proof_id: proof})
        self._revision += 1
        what = "übergangen" if is_skipped else "nachgewiesen"
        text = f"{item.label} {what}. {result}"
        record("commissioning", "info", text, proof=proof_id, by=by, basis=dict(item.basis))


def _is_a_wire(item: Item) -> bool:
    return item.id.startswith("wire.")
