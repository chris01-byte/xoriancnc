"""Eine Fräse an einer Mesa-Karte, so wie der Service sie im Status sieht, und jemand davor."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from config.inputs import input_uses, uses_by_input
from config.profile import MachineProfile
from core.commissioning.items import PAGES
from core.commissioning.proof import Correction, Proof
from core.commissioning.record import Commissioning
from core.commissioning.watch import View
from tests import mesa_profiles

LOOKS_EVERY_SECONDS = 0.1
ME = "a"


class Mill:
    """Die Schalter sind in Ruhe, die Maschine ist aus, und der Not-Aus ist entriegelt."""

    def __init__(
        self,
        profile: MachineProfile,
        proofs: Mapping[str, Proof] | None = None,
        corrections: Mapping[str, Correction] | None = None,
    ) -> None:
        self.profile = profile
        self.proofs: dict[str, Proof] = dict(proofs or {})
        self.corrections: dict[str, Correction] = dict(corrections or {})
        self.commissioning = Commissioning(profile, lambda: self, self._keep)
        self.now = 1000.0
        self.activity = "off"
        self.link = "connected"
        self.lost_card = False
        self.moved: dict[str, float] | None = None
        self.moving: str | None = None
        self.place = {"x": 0.0, "y": 0.0, "z": 0.0}
        self.homed = {"x": False, "y": False, "z": False}
        self.turns = "stopped"
        self.pressed: set[str] = set()
        """Diese Schalter löst gerade jemand aus, nach ihrem Namen im Status."""
        self.broken: set[int] = set()
        """An diesen Klemmen ist der Draht ab."""
        self.current: dict[int, bool] = {}
        """An diesen Klemmen fließt Strom oder keiner, gleich was das Profil sagt. An einer freien
        fließt sonst nie welcher."""
        self.look()

    @classmethod
    def with_card(cls, directory: Path, board: str = "7i76e", **changes: object) -> Mill:
        """Eine Fräse mit allem, was diese Karte überwachen kann."""
        return cls(mesa_profiles.load(directory, board, **changes))

    def _keep(self, *, proofs: Mapping[str, Proof], corrections: Mapping[str, Correction]) -> None:
        self.proofs, self.corrections = dict(proofs), dict(corrections)

    # ---- Was der Service sieht ---------------------------------------------------------------

    def flows(self, number: int) -> bool:
        """Sage, ob an dieser Klemme Strom fließt."""
        if number in self.current:
            return self.current[number]
        uses = uses_by_input(self.profile).get(number, [])
        if not uses or number in self.broken:
            return False
        is_closed = uses[0].signal.is_normally_closed
        return is_closed != any(use.name in self.pressed for use in uses)

    def status(self) -> dict[str, Any]:
        terminals = None
        if self.profile.has_card:
            uses = uses_by_input(self.profile)
            terminals = [
                {
                    "current": self.flows(number),
                    "uses": [use.name for use in uses.get(number, [])],
                    "normally_closed": uses[number][0].signal.is_normally_closed
                    if number in uses
                    else None,
                }
                for number in range(self.profile.card.inputs)
            ]
        estop = next((use for use in input_uses(self.profile) if use.kind == "estop"), None)
        return {
            "activity": self.activity,
            "io": {
                "terminals": terminals,
                "estop_feedback": estop is None or self.flows(estop.signal.input),
            },
            "setup": None
            if self.moved is None
            else {"moving": self.moving, "moved_mm": self.moved},
            "position": {"machine": dict(self.place)},
            "homed": dict(self.homed),
            "spindle": {"direction": self.turns},
            "link": {"linuxcnc": self.link},
        }

    def look(self, times: int = 2) -> None:
        """Lass den Service so oft hinsehen."""
        for _ in range(times):
            self.now += LOOKS_EVERY_SECONDS
            self.commissioning.observe(self.status(), self.now, lost_card=self.lost_card)

    @property
    def view(self) -> View:
        view = View.of(self.status(), self.now, lost_card=self.lost_card)
        assert view is not None
        return view

    # ---- Was jemand tut ----------------------------------------------------------------------

    def begin(self, page: str, proof: str | None = None, *, client: str = ME) -> None:
        self.commissioning.begin(page, "AB", client, proof, self.view)  # type: ignore[arg-type]
        self.look()

    def answer(
        self, proof: str, answer: str, *, terminal: int | None = None, client: str = ME
    ) -> None:
        """Antworte, bei einer anderen Klemme mit der Nummer, die auf dem Bildschirm steht."""
        if answer == "this_switch" and terminal is None:
            terminal = (self.running or {})["other_terminal"]
        self.commissioning.answer(proof, answer, None, client, self.view, terminal=terminal)
        self.look()

    def measure(self, proof: str, measured_mm: float) -> None:
        self.commissioning.answer(proof, None, measured_mm, ME, self.view)
        self.look()

    def skip(self, proof: str, reason: str = "Geht hier nicht.") -> None:
        self.commissioning.skip(proof, "AB", reason, ME, self.view)

    def finish(self, *, client: str = ME) -> None:
        """Drücke „Prüfen beenden“."""
        self.commissioning.end(client, self.view)

    def press(self, *names: str, times: int = 2) -> None:
        """Löse diese Schalter zusammen aus und lass sie wieder los."""
        self.pressed |= set(names)
        self.look(times)
        self.pressed -= set(names)
        self.look()

    def pull(self, number: int) -> None:
        """Zieh einen Draht ab und klemme ihn wieder an."""
        self.broken.add(number)
        self.look()
        self.broken.discard(number)
        self.look()

    def drive(self, axis: str, *steps_mm: float) -> None:
        """Fahre Schritte im Einrichtbetrieb. Jeder ist zweimal unterwegs zu sehen, und dann steht
        die Achse."""
        if self.moved is None:
            self.activity, self.moved = "setup", {"x": 0.0, "y": 0.0, "z": 0.0}
            self.look(1)
        for step in steps_mm:
            self.moving = axis
            for _ in range(2):
                self._go(axis, step / 2.0)
                self.look(1)
            self.moving = None
            self.look(1)

    def drive_onto(self, axis: str, step_mm: float, *names: str, goes_off: bool = True) -> None:
        """Fahre einen Schritt, in dem sich diese Schalter melden. An einem Endschalter geht die
        Maschine aus, und der Einrichtbetrieb ist zu Ende. Was das heißt, steht kurz danach fest."""
        self.drive(axis)
        self.moving = axis
        self._go(axis, step_mm / 2.0)
        self.look(1)
        self.pressed |= set(names)
        self._go(axis, step_mm / 10.0)
        if goes_off:
            self.switch_off()
        self.look(4)
        self.moving = None

    def _go(self, axis: str, way_mm: float) -> None:
        assert self.moved is not None
        self.moved = {**self.moved, axis: round(self.moved[axis] + way_mm, 4)}
        self.place[axis] += way_mm

    def switch_off(self) -> None:
        self.activity, self.moved, self.moving = "off", None, None

    # ---- Stand -------------------------------------------------------------------------------

    @property
    def running(self) -> Mapping[str, Any] | None:
        return self.commissioning.summary()["running"]  # type: ignore[return-value]

    @property
    def step(self) -> str | None:
        """Was gerade zu tun ist, ``None``, wenn niemand etwas prüft."""
        return None if self.running is None else str(self.running["step"])

    @property
    def pages(self) -> Mapping[str, str]:
        return self.commissioning.summary()["pages"]  # type: ignore[return-value]

    def state(self, proof: str) -> str:
        return str(self._entry(proof)["state"])

    def result(self, proof: str) -> str:
        return str(self._entry(proof)["result"])

    def _entry(self, proof: str) -> Mapping[str, Any]:
        found: Any = self.commissioning.document()["proofs"]
        (entry,) = [one for one in found if one["id"] == proof]
        return entry  # type: ignore[no-any-return]

    def hint(self) -> str:
        return str((self.running or {})["hint"])

    @property
    def waits(self) -> set[str]:
        """Was sich mit den gefundenen Berichtigungen noch ändert."""
        found: Any = self.commissioning.document()["proofs"]
        return {one["id"] for one in found if one["waits"]}

    @property
    def fixes(self) -> dict[str, object]:
        """Was im Profil anders heißen soll."""
        found: Any = self.commissioning.document()["corrections"]
        return {fix["path"]: fix["value"] for fix in found}

    def done_before(self, page: str) -> Mill:
        """Alles vor dieser Seite ist schon nachgewiesen."""
        for item in self.commissioning._items.values():
            if PAGES.index(item.page) < PAGES.index(page):  # type: ignore[arg-type]
                self.proofs[item.id] = Proof("2027-01-01T08:00:00.000Z", "AB", "", item.basis)
        return self
