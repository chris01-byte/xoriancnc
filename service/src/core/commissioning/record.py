"""Hält fest, was nachgewiesen ist, und was ohne Nachweis nicht geht (ADR-0042).

SAFETY: The order of the pages is part of the protection. First the E-stop and the switches have
been seen to work, then the drives get power, and only then something moves.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any, Final, Protocol

from config.inputs import input_uses
from config.profile import MachineProfile
from core.commissioning.after_estop import AfterEstop
from core.commissioning.axis_watches import LEAD_IN_MM
from core.commissioning.corrections import corrected, still_fits, with_what_follows
from core.commissioning.input_watches import CableWatch, WiresWatch
from core.commissioning.items import PAGE_NAMES, PAGES, Item, Page, items_of
from core.commissioning.proof import Correction, Fix, Proof
from core.commissioning.watch import ROUNDING_MM, NotAskedError, Step, View, Watch
from core.commissioning.watches import watch_for
from core.errors import CommandRejectedError
from core.operation_log import record
from core.state_machine import AXES, AxisName
from core.texts import decimal_text, timestamp

BEFORE_POWER: Final[tuple[Page, ...]] = ("card", "estop", "switches")
"""Ohne diese Seiten lässt sich die Maschine nicht einschalten."""
BEFORE_SETUP: Final[tuple[Page, ...]] = (*BEFORE_POWER, "drives")
_WITHOUT_POWER: Final = frozenset[Page]({"card", "estop", "switches", "probes"})
"""SAFETY: There somebody pulls wires and presses switches, with his hands in the machine."""
_WITH_THE_ESTOP_RELEASED: Final = frozenset[Page]({"switches", "probes"})
"""SAFETY: Pressed, it takes the power from drives and switches, and every input tells only that."""
_IN_A_ROW: Final = frozenset[Page]({"switches", "homing", "probes"})
"""Hier geht es nach einem Punkt von selbst mit dem nächsten weiter."""
_WHERE: Final = "Unter „Konfiguration“ die „Inbetriebnahme“ öffnen."


class Stored(Protocol):
    """Was davon bei den Daten der Maschine liegt."""

    @property
    def proofs(self) -> Mapping[str, Proof]: ...

    @property
    def corrections(self) -> Mapping[str, Correction]: ...


@dataclass
class _Run:
    """Gerade prüft jemand etwas."""

    page: Page
    by: str
    client: str | None
    """``None``: Dieses Gerät ist nicht mehr verbunden."""
    watch: Watch | None
    """``None``: Hier geht gerade nichts mehr. Nur hat noch niemand gesagt, dass alle Hände heraus
    sind."""
    pause: Step | None = None
    """So lange zählt nichts, was sich meldet."""
    hint: str | None = None
    """Was noch nicht in Ruhe ist, wenn hier nichts mehr geht."""

    @property
    def step(self) -> Step:
        """Nenne, was jetzt zu tun ist."""
        if self.client is None:
            return "abandoned"
        return "done" if self.watch is None else self.pause or self.watch.step


class Commissioning:
    """Die Inbetriebnahme einer Maschine mit ihrem jetzigen Profil."""

    def __init__(
        self, profile: MachineProfile, stored: Callable[[], Stored], keep: Callable[..., None]
    ) -> None:
        """``stored`` nennt, was zu dieser Maschine schon festgehalten ist. ``keep`` hebt auf, was
        mit ``proofs`` und ``corrections`` kommt."""
        self._profile = profile
        self._items = {item.id: item for item in items_of(profile)}
        self._stored = stored
        self._keep = keep
        self._run: _Run | None = None
        self._after_estop = AfterEstop()
        self._revision = 0
        self._ways: dict[AxisName, float] = dict.fromkeys(AXES, 0.0)
        """So weit fuhr jede Achse im Einrichtbetrieb, seit sie zuletzt umkehrte."""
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
            text = f"{what} geht erst, wenn die Inbetriebnahme so weit ist. Es fehlt: "
            raise CommandRejectedError("not_available", f"{text}{_listed(missing)}. {_WHERE}")

    def require_for_homing(self, axes: Iterable[AxisName]) -> None:
        """Lehne eine Referenz ab, solange von einer dieser Achsen etwas nicht feststeht.

        SAFETY: With a reference she goes far and fast, no matter whether she searched her switch or
        somebody set her at a mark. The wrong way round she runs into the other end of her travel,
        and with a wrong scale four times as far and as fast as anybody expects (B-407, B-408).
        """
        if not self.is_required:
            return
        self.require(BEFORE_SETUP, "Referenzieren")
        for axis in axes:
            missing = [
                item.label
                for item in self._items.values()
                if item.axis == axis and self._holds_a_reference_up(item)
            ]
            if missing:
                text = (
                    f"Achse {axis.upper()} bekommt erst dann eine Referenz, wenn feststeht, wohin "
                    f"und wie weit sie fährt. Es fehlt: {_listed(missing)}."
                )
                raise CommandRejectedError("not_available", f"{text} {_WHERE}")

    def _holds_a_reference_up(self, item: Item) -> bool:
        """Sage, ob die Achse dieses Punkts noch keine Referenz bekommt, weil er fehlt."""
        return item.id.startswith(("direction.", "scale.", "stop.")) and self._is_missing(item)

    def require_nobody_inside(self, what: str) -> None:
        """Lehne ab, solange jemand Schalter und Drähte anfasst, weil der Bildschirm es verlangt.

        SAFETY: Whoever pulls a wire does not see that somebody else presses „Einschalten“ (B-410).
        """
        run = self._run
        if run is None or run.page not in _WITHOUT_POWER:
            return
        text = (
            f"Gerade prüft {run.by} die Seite „{PAGE_NAMES[run.page]}“ und fasst dafür in die "
            f"Maschine. {what} geht erst, wenn dort „Prüfen beenden“ gedrückt ist."
            if run.client is not None
            else f"{_abandoned(run)} {what} geht erst danach. {_WHERE}"
        )
        raise CommandRejectedError("busy", text)

    def require_a_way_off(self, axis: AxisName) -> None:
        """Lehne „Vom Endschalter wegfahren“ ab, wenn es tiefer hineinführt.

        SAFETY: LinuxCNC only goes away from the switch that reports. With the two ends swapped in
        the profile, or a drive that runs the wrong way round, that is further onto it. Here it is
        known already, and only the corrected profile is still missing (B-447).
        """
        known = (f"direction.{axis}", f"stop.{axis}.min", f"stop.{axis}.max")
        if any(proof_id in self._corrections for proof_id in known):
            text = (
                f"Achse {axis.upper()} führe so noch tiefer hinein: Im Profil sind ihre Enden "
                "vertauscht, oder sie läuft verkehrt herum. Bei gedrücktem Not-Aus von Hand "
                "wegdrehen."
            )
            raise CommandRejectedError("not_available", text)

    @property
    def unproven_axes(self) -> tuple[AxisName, ...]:
        """Nenne die Achsen, von denen niemand weiß, wohin sie fahren oder wo ihre Endschalter
        sitzen."""
        if not self.is_required:
            return ()
        return tuple(
            axis
            for axis in AXES
            if any(
                self._state(proof_id) != "proven"
                for proof_id in (f"direction.{axis}", f"stop.{axis}.min", f"stop.{axis}.max")
                if proof_id in self._items
            )
        )

    @property
    def missing_for_programs(self) -> tuple[str, ...]:
        """Nenne die Seiten, auf denen noch etwas fehlt, was ein Programm voraussetzt."""
        if not self.is_required:
            return ()
        return tuple(PAGE_NAMES[page] for page in PAGES if page != "probes" and self._is_open(page))

    # ---- Stand -------------------------------------------------------------------------------

    def _state(self, proof_id: str) -> str:
        item, proof = self._items.get(proof_id), self._stored().proofs.get(proof_id)
        if item is None or proof is None:
            return "open"
        if not proof.fits(item.basis):
            # SAFETY: It was shown at another terminal or with another drive.
            return "outdated"
        return "skipped" if proof.is_skipped else "proven"

    def _is_missing(self, item: Item) -> bool:
        return self._state(item.id) in {"open", "outdated"}

    def _open_items(self, page: Page) -> list[Item]:
        return [
            item for item in self._items.values() if item.page == page and self._is_missing(item)
        ]

    def _is_open(self, page: Page) -> bool:
        return bool(self._open_items(page))

    @property
    def _corrections(self) -> dict[str, Correction]:
        """Nenne, was noch zu berichtigen ist. Stehen im Profil andere Werte, ist es erledigt."""
        return {
            proof_id: correction
            for proof_id, correction in self._stored().corrections.items()
            if proof_id in self._items
            and self._items[proof_id].basis == correction.basis
            and still_fits(self._profile, correction)
        }

    @property
    def _fixes(self) -> list[tuple[str, Fix]]:
        """Nenne jeden Wert, der sich als falsch gezeigt hat, mit dem Punkt, bei dem."""
        return [
            (proof_id, fix)
            for proof_id, correction in self._corrections.items()
            for fix in correction.fixes
        ]

    def _draft(self) -> tuple[tuple[str, Fix], ...]:
        """Nenne alles, was in einem neuen Entwurf anders heißen muss, damit er gilt."""
        shown = {
            item.use.path
            for item in self._items.values()
            if item.use is not None and not _is_a_wire(item) and self._state(item.id) == "proven"
        }
        return with_what_follows(self._profile, self._fixes, shown)

    def _waiting(self) -> set[str]:
        """Nenne alles, was mit diesem Profil nicht mehr gelingt, weil eine Berichtigung wartet.

        Nicht nur der vertauschte Schalter selbst. Wer den Draht an seiner Klemme abzieht, müsste es
        danach noch einmal tun, und seine Achse bekommt so lange keine Referenz.
        """
        fixes = [fix for _, fix in self._fixes]
        if not fixes:
            return set()
        after = {item.id: item.basis for item in items_of(corrected(self._profile, fixes))}
        changes = [item for item in self._items.values() if after.get(item.id) != item.basis]
        late = [f"reference.{item.axis}" for item in changes if self._holds_a_reference_up(item)]
        return {item.id for item in changes} | set(late)

    def _next_on(self, page: Page) -> Item | None:
        """Nenne, was auf dieser Seite als Nächstes zu prüfen ist."""
        waiting = self._waiting()
        return next((item for item in self._open_items(page) if item.id not in waiting), None)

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
            "unproven_axes": list(self.unproven_axes),
        }

    def _running(self) -> dict[str, object] | None:
        run = self._run
        if run is None:
            return None
        watch = run.watch
        # Was die Aufsicht davor sah, gilt nicht, solange nichts zählt.
        seen = watch if run.pause is None and run.client is not None else None
        return {
            "page": run.page,
            "proof": None if watch is None else watch.proof,
            "by": run.by,
            "step": run.step,
            "tripped": None if seen is None else seen.tripped,
            "other_terminal": None if seen is None else seen.other_terminal,
            "moved_mm": None if seen is None else seen.moved_mm,
            "hint": run.hint if seen is None else seen.hint,
        }

    def document(self) -> dict[str, object]:
        """Liefere die Antwort auf ``commissioning.get``."""
        proofs, spindle = self._stored().proofs, self._profile.spindle
        found, waiting = [], self._waiting()
        for item in self._items.values():
            proof, state = proofs.get(item.id), self._state(item.id)
            found.append(
                {
                    "id": item.id,
                    "page": item.page,
                    "state": state,
                    "waits": item.id in waiting and self._is_missing(item),
                    "can_skip": item.can_skip,
                    "terminals": list(item.terminals),
                    "side": item.side,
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
            "corrections": [{"proof": proof_id, **asdict(fix)} for proof_id, fix in self._draft()],
            "spindle": {
                "lowest_rpm": spindle.rpm_min,
                "highest_rpm": spindle.rpm_max,
                "is_fixed": not spindle.has_speeds,
            },
        }

    # ---- Prüfen ------------------------------------------------------------------------------

    def begin(
        self, page: Page, by: str, client: str, proof_id: str | None, view: View | None
    ) -> None:
        """Achte ab jetzt auf die Signale dieser Seite."""
        self.require_same_device(client)
        of_the_page = [item for item in self._items.values() if item.page == page]
        if not of_the_page:
            text = (
                f"Auf der Seite „{PAGE_NAMES[page]}“ gibt es an dieser Maschine nichts zu prüfen."
            )
            raise CommandRejectedError("not_available", text)
        earlier = self._open_before(page)
        if earlier is not None:
            # SAFETY: See above. This is not for the screen to decide.
            text = f"Zuerst kommt die Seite „{PAGE_NAMES[earlier]}“."
            raise CommandRejectedError("not_available", text)
        if view is None:
            raise CommandRejectedError("internal_error", "Der Status ist gerade nicht lesbar.")
        if page in _WITHOUT_POWER and not view.is_off:
            text = "Dafür muss die Maschine ausgeschaltet sein: Hier fasst jemand Schalter und "
            raise CommandRejectedError("busy", f"{text}Drähte an.")
        if proof_id is None:
            item = self._next_on(page)
            if item is None:
                text = (
                    "Auf dieser Seite fehlt nur noch, was im Profil zu berichtigen ist. Zuerst den "
                    "Entwurf mit diesen Werten aktivieren."
                    if self._is_open(page)
                    else "Auf dieser Seite fehlt nichts mehr. Ein einzelner Punkt geht mit „Noch "
                    "einmal“."
                )
                raise CommandRejectedError("not_available", text)
        elif (found := self._items.get(proof_id)) is None or found.page != page:
            raise CommandRejectedError("not_found", "Diesen Punkt gibt es auf dieser Seite nicht.")
        else:
            item = found
        watch = self._watch(item)
        pause = self._after_estop.take(view) if page in _WITH_THE_ESTOP_RELEASED else None
        if pause is None:
            # SAFETY: From this very moment on. A step right after it would be missing in the scale.
            watch.see(view)
        if proof_id is not None:
            # SAFETY: He doubts it. Whatever comes of the new check, and even if he gives it up, the
            # old result must not keep the machine released (B-404).
            self._correct(item, ())
        self._run = _Run(page, by.strip(), client, watch, pause)

    def _open_before(self, page: Page) -> Page | None:
        return next((other for other in PAGES[: PAGES.index(page)] if self._is_open(other)), None)

    def require_same_device(self, client: str) -> None:
        """Lehne ab, solange jemand an einem anderen Gerät prüft.

        SAFETY: Nobody else sees what the axis or the switch does, and his answer would stand in the
        log under the name of whoever began (B-410).
        """
        run = self._run
        if run is None or run.client == client:
            return
        text = (
            f"Gerade prüft {run.by} an einem anderen Gerät die Seite „{PAGE_NAMES[run.page]}“. "
            "Hier geht es erst weiter, wenn dort „Prüfen beenden“ gedrückt ist."
            if run.client is not None
            else _abandoned(run)
        )
        raise CommandRejectedError("busy", text)

    def _watch(self, item: Item) -> Watch:
        if item.id == "card":
            text = "Die Karte erkennt die Steuerung von selbst, sobald sie mit ihr läuft."
            raise CommandRejectedError("not_available", text)
        if item.id.startswith("wire."):
            waiting = self._waiting()
            wires = [
                other
                for other in self._open_items(item.page)
                if _is_a_wire(other) and other.id not in waiting
            ]
            # Wer einen Draht noch einmal prüft, meint nur diesen.
            return WiresWatch(wires if item in wires else [item])
        came_from_mm = self._ways[item.axis] if item.axis is not None else 0.0
        if item.id.startswith("scale.") and abs(came_from_mm) < LEAD_IN_MM - ROUNDING_MM:
            text = (
                f"Bitte zuerst {decimal_text(LEAD_IN_MM)} mm in die Richtung fahren, in der "
                "gemessen wird. Dann ist das Spiel heraus. Danach die Messuhr auf null stellen."
            )
            raise CommandRejectedError("not_available", text)
        is_right_proven = self._state("spindle.cw") == "proven"
        return watch_for(
            item, self._profile, came_from_mm=came_from_mm, is_right_proven=is_right_proven
        )

    def end(self, client: str, view: View | None) -> None:
        """Jemand sagt, dass er fertig ist und nichts mehr anfasst. Was nachgewiesen ist, bleibt.

        SAFETY: Only the device that began may say so, or anybody, once that one is gone (B-435).
        """
        run = self._run
        if run is None:
            return
        if run.client is not None:
            self.require_same_device(client)
        if run.watch is None and view is not None:
            self._look_once_more(run.page, view)
        self._run = None

    def client_disconnected(self, client: str) -> None:
        """Wer es begonnen hat, ist weg. Dann sieht niemand mehr, was verlangt ist.

        SAFETY: His hands may still be in the machine. A tablet goes to sleep while he pulls wires,
        and then somebody else could have switched her on (B-435).
        """
        run = self._run
        if run is None or run.client != client:
            return
        if run.page in _WITHOUT_POWER:
            run.client = None
        else:
            self._run = None

    def go_on_from(self, previous: Commissioning) -> None:
        """Die Steuerung startet neu. Wer gerade in die Maschine fasst, tut es danach immer noch."""
        run = previous._run
        if run is not None and run.page in _WITHOUT_POWER:
            self._run = _Run(run.page, run.by, run.client, None)

    def observe(self, status: Mapping[str, Any], now: float, *, lost_card: bool) -> None:
        """Nimm den nächsten Status. Kommt alle 0,1 s, auch wenn gerade niemand etwas prüft."""
        view = View.of(status, now, lost_card=lost_card)
        if view is None:
            return
        if status["link"]["linuxcnc"] != "connected":
            self._go_on_without_the_control(view)
            return
        pause = self._after_estop.take(view)
        self._follow_the_ways(view)
        if "card" in self._items and self._state("card") != "proven":
            card = self._items["card"]
            self._show(card, None, f"Die Steuerung läuft mit der {self._profile.card.label}.")
        run = self._run
        if run is None or run.client is None:
            return
        if run.page in _WITHOUT_POWER and not view.is_off:
            self._run = None  # Jemand hat eingeschaltet.
            return
        if run.page in _WITH_THE_ESTOP_RELEASED:
            was_paused, run.pause = run.pause is not None, pause
            if run.watch is None:
                run.hint = self._what_still_reports(run.page, view)
            elif pause is None and was_paused:
                run.watch.start_again()
            if pause is not None:
                return
        if run.watch is None:
            return
        if not run.watch.is_done:
            run.watch.see(view)
        self._go_on(run, run.watch, view)

    def _go_on_without_the_control(self, view: View) -> None:
        """Jetzt enthält der Status nur Platzhalter.

        SAFETY: With them every opener seems to report, and the axes seem to have jumped to zero.
        That had proven a reference switch (B-437). Only the cable is meant to be seen like this.
        """
        self._after_estop.begin()
        run = self._run
        if run is None or run.client is None:
            return
        if run.page not in _WITHOUT_POWER:
            self._run = None
        elif isinstance(run.watch, CableWatch):
            run.watch.see(view)
            self._go_on(run, run.watch, view)
        elif run.page in _WITH_THE_ESTOP_RELEASED:
            run.pause = "wait"

    def _go_on(self, run: _Run, watch: Watch, view: View) -> None:
        """Ist dieser Punkt erledigt, komm zum nächsten, oder höre auf."""
        self._take(run, watch)
        if not watch.is_done:
            return
        # Vielleicht hat sich gerade gezeigt, dass auf einer Seite davor doch etwas nicht stimmt.
        if run.page in _IN_A_ROW and self._open_before(run.page) is None:
            item = self._next_on(run.page)
            if item is not None:
                run.watch = self._watch(item)
                run.watch.see(view)  # So war es, bevor jemand nach dem nächsten greift.
                return
        if run.page in _WITHOUT_POWER:
            # SAFETY: He has just let go of the last switch, and his hand is still in there. Nobody
            # switches on until he says that he is done (B-435).
            run.watch = None
        else:
            self._run = None

    def _take(self, run: _Run, watch: Watch) -> None:
        """Halte fest, was sich gezeigt hat."""
        for proof_id, result in watch.shown.items():
            self._show(self._items[proof_id], run.by, result, watch.measured)
        for proof_id, fixes in watch.wrong.items():
            if proof_id in self._items:
                self._correct(self._items[proof_id], fixes, is_shown=proof_id in watch.shown)
        watch.shown.clear()
        watch.wrong.clear()

    def _not_at_rest(self, page: Page, view: View) -> list[Item]:
        """Nenne jeden Schalter dieser Seite, der sich so meldet, wie er jetzt eingetragen ist oder
        eingetragen werden soll.

        SAFETY: At the end of a page nobody touches any of them. One wired the wrong way round may
        have slipped through: pressed when it should have been free, and the other way round.
        """
        if page not in _WITH_THE_ESTOP_RELEASED or self._after_estop.take(view) is not None:
            return []
        found, fixes = [], self._fixes
        after = corrected(self._profile, (fix for _, fix in fixes))
        signals = {use.path: use.signal for use in input_uses(after)}
        for item in self._items.values():
            use = item.use
            if item.page != page or use is None or _is_a_wire(item):
                continue
            if self._state(item.id) == "proven":
                signal = use.signal
            elif any(proof_id == item.id for proof_id, _ in fixes):
                signal = signals[use.path]
            else:
                continue
            if view.currents[signal.input] != signal.is_normally_closed:
                found.append(item)
        return found

    def _what_still_reports(self, page: Page, view: View) -> str | None:
        names = [item.label for item in self._not_at_rest(page, view)]
        if not names:
            return None
        return (
            "Jetzt sollte sich nichts mehr melden. Es meldet sich aber noch: "
            f"{_listed(names)}. Ist dort nichts betätigt, abgezogen oder ausgesteckt, stimmt die "
            "Kontaktart nicht. Wer so beendet, prüft es danach noch einmal."
        )

    def _look_once_more(self, page: Page, view: View) -> None:
        for item in self._not_at_rest(page, view):
            self._correct(item, ())

    def _follow_the_ways(self, view: View) -> None:
        """Merke dir, wie weit jede Achse im Einrichtbetrieb schon in einer Richtung fährt."""
        before, self._last_moved = self._last_moved, view.moved_mm
        if view.moved_mm is None:
            self._ways = dict.fromkeys(AXES, 0.0)  # Jetzt kann jemand woanders hingefahren sein.
        elif before is not None:
            for axis in AXES:
                way = view.moved_mm[axis] - before[axis]
                if abs(way) < ROUNDING_MM:
                    continue
                has_turned_back = way * self._ways[axis] < 0.0
                self._ways[axis] = way if has_turned_back else self._ways[axis] + way

    # ---- Was nur ein Mensch weiß -------------------------------------------------------------

    def answer(
        self,
        proof_id: str,
        answer: str | None,
        measured_mm: float | None,
        client: str,
        view: View | None,
        *,
        terminal: int | None = None,
    ) -> None:
        """Nimm, was der Bediener gesehen oder gemessen hat."""
        self.require_same_device(client)
        run = self._run
        watch = None if run is None else run.watch
        if run is None or watch is None or watch.proof != proof_id or run.pause is not None:
            raise CommandRejectedError("not_available", "Dieser Punkt ist gerade nicht dran.")
        try:
            if measured_mm is not None:
                watch.measure(measured_mm)
            else:
                watch.answer(str(answer), terminal)
        except NotAskedError as error:
            raise CommandRejectedError("not_available", str(error)) from error
        self._take(run, watch)
        if view is not None:
            self._go_on(run, watch, view)

    def skip(self, proof_id: str, by: str, reason: str, client: str, view: View | None) -> None:
        """Übergehe einen Punkt, der sich an dieser Maschine nicht prüfen lässt."""
        self.require_same_device(client)
        item = self._item(proof_id)
        if not item.can_skip:
            text = f"{item.label} lässt sich nicht übergehen."
            raise CommandRejectedError("not_available", text)
        self._show(item, by.strip(), reason.strip(), is_skipped=True)
        if self._run is not None:
            if self._run.watch is not None:
                self._run.watch.drop(proof_id)
        elif view is not None and not self._is_open(item.page):
            self._look_once_more(item.page, view)

    def discard(self, proof_id: str, client: str) -> None:
        """Dieser Punkt ist neu nachzuweisen."""
        self.require_same_device(client)
        self._correct(self._item(proof_id), ())

    def _item(self, proof_id: str) -> Item:
        item = self._items.get(proof_id)
        if item is None:
            raise CommandRejectedError(
                "not_found", "Diesen Punkt gibt es an dieser Maschine nicht."
            )
        return item

    # ---- Festhalten --------------------------------------------------------------------------

    def _show(
        self,
        item: Item,
        by: str | None,
        result: str,
        measured: Mapping[str, object] | None = None,
        *,
        is_skipped: bool = False,
    ) -> None:
        """Dieser Punkt ist nachgewiesen oder übergangen. Zu berichtigen ist dazu nichts mehr."""
        basis = {**item.basis, **(measured or {})}
        proof = Proof(timestamp(datetime.now(UTC)), by, result, basis, is_skipped)
        corrections = self._corrections
        corrections.pop(item.id, None)
        self._keep(proofs={**self._stored().proofs, item.id: proof}, corrections=corrections)
        self._revision += 1
        what = "übergangen" if is_skipped else "nachgewiesen"
        text = f"{item.label} {what}. {result}"
        record("commissioning", "info", text, proof=item.id, by=by, basis=basis)

    def _correct(self, item: Item, fixes: tuple[Fix, ...], *, is_shown: bool = False) -> None:
        """Mit diesem Profil stimmt dieser Punkt nicht, oder er ist neu nachzuweisen.

        SAFETY: Then whatever was shown before is void at once. Only „Z ohne Strom“ can be both:
        measured, and written down wrongly or not at all in the profile.
        """
        proofs, corrections = dict(self._stored().proofs), self._corrections
        was_shown = not is_shown and proofs.pop(item.id, None) is not None
        was_wrong = corrections.pop(item.id, None) is not None
        if item.id.startswith("direction."):
            # SAFETY: Which of her switches sits at which end was concluded from the way she went.
            # Turned round as well, the draft had the two ends swapped once too often (B-444).
            for proof_id in [one for one in corrections if one.startswith(f"stop.{item.axis}.")]:
                del corrections[proof_id]
        if fixes:
            corrections[item.id] = Correction(fixes, item.basis)
        elif not (was_shown or was_wrong):
            return
        self._keep(proofs=proofs, corrections=corrections)
        self._revision += 1
        what = "Im Profil zu berichtigen." if fixes else "Neu nachzuweisen."
        text = " ".join([f"{item.label}: {what}", *(fix.text for fix in fixes)])
        record("commissioning", "info", text, proof=item.id)


def _is_a_wire(item: Item) -> bool:
    return item.id.startswith("wire.")


def _abandoned(run: _Run) -> str:
    return (
        f"Das Gerät, an dem {run.by} die Seite „{PAGE_NAMES[run.page]}“ geprüft hat, ist nicht "
        "mehr verbunden. Bitte nachsehen, ob noch jemand in die Maschine fasst, und dann dort "
        "„Prüfen beenden“ drücken."
    )


def _listed(names: list[str]) -> str:
    """Zähle sie in einem Satz auf."""
    *others, last = names
    return f"{', '.join(others)} und {last}" if others else last
