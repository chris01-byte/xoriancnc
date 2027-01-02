"""Eine Fräse, wie sie wirklich verdrahtet ist, und jemand, der nur tut, was der Bildschirm sagt.

Die Inbetriebnahme darin ist echt. LinuxCNC und die Mechanik sind grob nachgebildet: Ein ausgelöster
Endschalter oder eine Störung schaltet ab, ein Not-Aus nimmt manchem den Strom, und jede Achse fährt
so weit und dorthin, wie ihr Antrieb wirklich eingestellt ist.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from random import Random
from typing import Any, Final, NamedTuple

from config.inputs import input_uses
from config.profile import MachineProfile, SwitchHoming
from config.profile_check import check_profile
from core.commissioning.corrections import corrected
from core.commissioning.proof import Correction, Fix, Proof
from core.errors import CommandRejectedError
from tests import mesa_profiles
from tests.commissioning_bench import LOOKS_EVERY_SECONDS, Mill

AXES: Final = ("x", "y", "z")
_LENGTH_MM: Final = 100.0
_MIDDLE_MM: Final = 50.0
_LIMIT_MM: Final = 5.0
"""So weit vom Ende des Wegs schaltet ein Endschalter."""
_HOME_MM: Final = 10.0
_LOOKS_UNTIL_THE_DRIVES_RUN: Final = 15
_CLOSED: Final = "normally_closed"
_OPENED: Final = "normally_open"


class Device(NamedTuple):
    """Ein Kontakt und die Klemme, an der er hängt."""

    terminal: int
    contact: str

    def as_signal(self) -> dict[str, object]:
        """So steht er im Profil."""
        return {"input": self.terminal, "contact": self.contact}


@dataclass
class World:
    """Was an der Maschine ist, gleich was im Profil steht."""

    devices: Mapping[str, Device]
    """``estop`` und je Achse ``x-left``, ``x-right``, ``x-home`` und ``x-fault``."""
    reverse: Mapping[str, bool]
    """So muss ``reverse`` im Profil stehen, damit Plus nach rechts führt."""
    homes: Mapping[str, str]
    """An diesem Ende sitzt der Referenzschalter: ``left`` oder ``right``."""
    home_is_the_limit: bool
    """Referenzschalter und Endschalter daneben sind ein und derselbe."""
    estop_cuts: str
    """Wem der Not-Aus den Strom nimmt: ``nothing``, ``drives`` oder ``everything``."""
    sinks: bool
    steps_per_mm: float = 800.0
    places: dict[str, float] = field(default_factory=lambda: dict.fromkeys(AXES, _MIDDLE_MM))
    is_estop_pressed: bool = False
    drives_run_at: float = 0.0
    held: set[str] = field(default_factory=set)
    """Diese Schalter betätigt gerade jemand, oder dieser Antrieb hat keinen Strom."""
    cut: set[str] = field(default_factory=set)
    """An diesen Kontakten ist der Draht ab."""
    unplugged: set[int] = field(default_factory=set)
    """An diesen Klemmen ist der Draht ab."""
    touched: set[str] = field(default_factory=set)
    """Was davon jemals wirklich geschehen ist: betätigt, abgezogen oder angefahren."""

    def flows(self, terminal: int, now: float) -> bool:
        """Sage, ob hier Strom fließt: Öffner liegen in Reihe, Schließer nebeneinander."""
        here = {name: one for name, one in self.devices.items() if one.terminal == terminal}
        if not here or terminal in self.unplugged:
            return False
        closed = [self._is_closed(name, one, now) for name, one in here.items()]
        in_series = next(iter(here.values())).contact == _CLOSED
        return all(closed) if in_series else any(closed)

    def _is_closed(self, name: str, device: Device, now: float) -> bool:
        if name in self.cut or not self._has_power(name, now):
            return False
        return self.is_active(name) != (device.contact == _CLOSED)

    def _has_power(self, name: str, now: float) -> bool:
        if name == "estop" or self.estop_cuts == "nothing":
            return True
        if name.endswith("-fault"):
            return not self.is_estop_pressed and now >= self.drives_run_at
        return self.estop_cuts == "drives" or not self.is_estop_pressed

    def is_active(self, name: str) -> bool:
        """Sage, ob dieser Schalter betätigt ist oder dieser Antrieb eine Störung hat."""
        if name == "estop":
            return self.is_estop_pressed
        axis, kind = name.split("-")
        if kind == "fault" or name in self.held:
            return name in self.held
        end = self.homes[axis] if kind == "home" else kind
        if self.home_is_the_limit and f"{axis}-home" in self.held and end == self.homes[axis]:
            return True
        reach = _HOME_MM if kind == "home" and not self.home_is_the_limit else _LIMIT_MM
        place = self.places[axis]
        return place <= reach if end == "left" else place >= _LENGTH_MM - reach


class RealMill(Mill):
    """Der Service sieht von ihr nur, was an den Klemmen ankommt."""

    def __init__(
        self,
        profile: MachineProfile,
        world: World,
        proofs: Mapping[str, Proof] | None = None,
        corrections: Mapping[str, Correction] | None = None,
    ) -> None:
        self.world = world
        super().__init__(profile, proofs, corrections)

    def flows(self, number: int) -> bool:
        return self.world.flows(number, self.now)

    def reports(self, *kinds: str) -> set[str]:
        """Nenne alles von dieser Art, was sich laut Profil gerade meldet."""
        return {
            use.name
            for use in input_uses(self.profile)
            if use.kind in kinds and self.flows(use.signal.input) != use.signal.is_normally_closed
        }

    def look(self, times: int = 2) -> None:
        for _ in range(times):
            if self.reports("estop"):
                self._goes_off("estop")
            elif self.activity == "estop":
                self.activity = "off"
            if self.activity != "off" and self.reports("limit", "drive_fault"):
                self._goes_off("off")
            super().look(1)

    def _goes_off(self, activity: str) -> None:
        if self.activity not in {"off", "estop"}:
            self.switch_off()
        self.homed = dict.fromkeys(AXES, False)
        self.activity = activity

    def enable(self) -> bool:
        """Drücke „Einschalten“. Melde, ob sie danach an ist."""
        self.commissioning.require_nobody_inside("Einschalten")
        self.commissioning.require(("card", "estop", "switches"), "Einschalten")
        if self.activity == "off" and not self.reports("estop", "limit", "drive_fault"):
            self.activity = "idle"
            self.look(3)
        return self.activity not in {"off", "estop"}

    def drives_right(self, axis: str, way: float) -> float:
        """Nenne, wie weit sie wirklich fährt, nach rechts mit Plus, wenn ``way`` verlangt ist."""
        drive = self.profile.axes[axis].drive
        assert drive is not None
        sign = 1.0 if drive.reverse == self.world.reverse[axis] else -1.0
        return way * sign * drive.steps_per_mm / self.world.steps_per_mm

    def jog(self, axis: str, sign: float) -> None:
        """Fahre im Einrichtbetrieb einen Schritt von 1 mm, oder bis die Maschine ausgeht."""
        if self.moved is None:
            self.activity, self.moved = "setup", dict.fromkeys(AXES, 0.0)
            self.look(2)
        self.moving = axis
        for _ in range(5):
            if self.moved is None:
                break
            self._go(axis, 0.2 * sign)
            self._move(axis, self.drives_right(axis, 0.2 * sign))
            self._touch_what_she_stands_on(axis)
            self.look(1)
        self.moving = None
        self.look(5)

    def _move(self, axis: str, way: float) -> None:
        place = self.world.places[axis] + way
        assert -1.0 < place < _LENGTH_MM + 1.0, f"{axis} fährt in den Anschlag"
        self.world.places[axis] = place

    def _touch_what_she_stands_on(self, axis: str) -> None:
        for kind in ("left", "right", "home"):
            name = f"{axis}-{kind}"
            if name in self.world.devices and self.world.is_active(name):
                self.world.touched.add(f"driven onto {name}")

    def leave_the_limit(self, axis: str) -> None:
        """Fahre mit „Vom Endschalter wegfahren“ 1 mm weit, in die Richtung auf der Taste."""
        self.commissioning.require_nobody_inside("Wegfahren")
        self.commissioning.require_a_way_off(axis)  # type: ignore[arg-type]
        sign = 1.0 if f"{axis}-min" in self.reports("limit") else -1.0
        self._move(axis, self.drives_right(axis, sign))
        self.place[axis] += sign
        self.look()

    def home(self, axis: str) -> None:
        """Lass sie ihre Referenz suchen, oder setze sie von Hand."""
        self.commissioning.require_for_homing((axis,))  # type: ignore[arg-type]
        homing = self.profile.axes[axis].homing
        self.moved, self.activity, self.homed[axis] = None, "homing", False
        self.look(1)
        if isinstance(homing, SwitchHoming):
            sign = 1.0 if homing.direction == "plus" else -1.0
            while f"{axis}-home" not in self.reports("home"):
                self._move(axis, self.drives_right(axis, 0.5 * sign))
            self._move(axis, self.drives_right(axis, -5.0 * sign))
        self.activity, self.homed[axis] = "idle", True
        self.look(3)


class GaveUpError(AssertionError):
    """Wer tut, was dasteht, kommt hier nicht weiter."""


class Person:
    """Tut, was der Bildschirm verlangt, antwortet ehrlich und weiß sonst nichts."""

    def __init__(
        self, profile: MachineProfile, world: World, dice: Random, *, mixes_up: str | None
    ) -> None:
        """``mixes_up``: Er steht hinter der Maschine und verwechselt die beiden Enden dieser
        Achse, bis sie selbst darauf fährt."""
        self.mill = RealMill(profile, world)
        self.world = world
        self.dice = dice
        self.mixes_up = mixes_up
        self.disturbance = 0.0
        """So oft drückt jemand den Not-Aus, hört er mittendrin auf oder greift zu früh hin."""
        self.story: list[str] = []
        self.drafts = 0
        self._zero_mm = self._was_at = 0.0

    # ---- Der Reihe nach ----------------------------------------------------------------------

    def set_up(self) -> MachineProfile:
        """Arbeite Seite für Seite ab, bis nur noch die Spindel fehlt."""
        for _ in range(120):
            page = str(self.mill.commissioning.summary()["next"])
            if page == "spindle":
                if self.mill.fixes:
                    self._activate_the_draft()  # Ob Z absinkt, hält keine Seite auf.
                    continue
                return self.mill.profile
            items = [one for one in self._proofs(page) if one["state"] in {"open", "outdated"}]
            if all(one["waits"] for one in items):
                self._activate_the_draft()
            else:
                self._work_on(page)
        raise GaveUpError("\n".join(self.story[-40:]))

    def _proofs(self, page: str) -> list[Mapping[str, Any]]:
        found: Any = self.mill.commissioning.document()["proofs"]
        return [one for one in found if one["page"] == page]

    def _next_one(self, page: str) -> Mapping[str, Any]:
        return next(
            one for one in self._proofs(page) if one["state"] != "proven" and not one["waits"]
        )

    def _activate_the_draft(self) -> None:
        document: Any = self.mill.commissioning.document()["corrections"]
        fixes = [Fix(one["path"], one["value"], one["before"], one["text"]) for one in document]
        self.story.append("Entwurf: " + " ".join(fix.text for fix in fixes))
        self.drafts += 1
        profile = corrected(self.mill.profile, fixes)
        issues, _ = check_profile(profile)
        if issues or not fixes or self.drafts > 8:
            raise GaveUpError("\n".join([*self.story[-40:], *map(str, issues)]))
        old = self.mill
        self.mill = RealMill(profile, self.world, old.proofs, old.corrections)
        self.mill.now = old.now
        self.mill.look()

    def _work_on(self, page: str) -> None:
        if page == "card":
            self.mill.skip("cable")
            return
        if page in {"estop", "switches"} and self.mill.activity not in {"off", "estop"}:
            self.mill.switch_off()
        if page != "estop":
            self._put_every_axis_in_the_middle()
        early = self._early_finger() if page == "switches" else None
        if page in {"direction", "scale"}:
            self._switch_on()
        if page == "scale":
            self._put_the_gauge_on(self._next_one(page)["id"][-1])
        self.mill.begin(page)
        if early is not None:
            self._let_go(early)
        for _ in range(300):
            running = self.mill.running
            if running is None:
                return
            if self._happens(0.02) and page != "scale":
                self.story.append("   hört mittendrin auf")
                self._let_go(*self.world.held)
                self.world.cut.clear()  # Seinen Draht klemmt er vorher wieder an.
                self.mill.finish()
                return
            self._obey(page, running)
        raise GaveUpError("\n".join(self.story[-40:]))

    def _happens(self, chance: float) -> bool:
        return self.dice.random() < chance * self.disturbance

    def _obey(self, page: str, running: Mapping[str, Any]) -> None:
        """Tu genau das, was als Nächstes verlangt ist."""
        self.story.append(f"{running['proof']} {running['step']}: {running['hint']}")
        if page in {"switches", "direction", "homing"} and self._happens(0.03):
            self._somebody_presses_the_estop()
            return
        match running["step"]:
            case "done":
                self.mill.finish()
            case "release_estop":
                self._release_the_estop()
            case "wait":
                self.mill.look(10)
            case "switch_on":
                self._switch_on_for(running["proof"])
            case "pull_wires":
                self._pull_the_next_wire()
            case _:
                getattr(self, f"_at_{running['proof'].split('.')[0]}")(running)

    # ---- Not-Aus und von Hand ------------------------------------------------------------------

    def _press_the_estop(self) -> None:
        self.world.is_estop_pressed = True
        self.mill.look(7)

    def _release_the_estop(self) -> None:
        self.world.is_estop_pressed = False
        wait = _LOOKS_UNTIL_THE_DRIVES_RUN * LOOKS_EVERY_SECONDS
        self.world.drives_run_at = self.mill.now + wait
        self.mill.look(_LOOKS_UNTIL_THE_DRIVES_RUN + 5)

    def _somebody_presses_the_estop(self) -> None:
        self.story.append("   jemand drückt den Not-Aus")
        self._let_go(*self.world.held)
        self._press_the_estop()
        self._release_the_estop()

    def _push(self, axis: str, to_mm: float) -> None:
        """Schieb sie bei gedrücktem Not-Aus von Hand dorthin."""
        self._press_the_estop()
        self.world.places[axis] = to_mm
        self._release_the_estop()

    def _put_every_axis_in_the_middle(self) -> None:
        for axis in AXES:
            if not 20.0 < self.world.places[axis] < 80.0:
                self._push(axis, _MIDDLE_MM)

    def _hold(self, name: str) -> None:
        self.world.held.add(name)
        self.world.touched.add(name)
        self.mill.look(8)

    def _let_go(self, *names: str) -> None:
        self.world.held -= set(names)
        self.mill.look(8)

    def _at_estop(self, running: Mapping[str, Any]) -> None:
        proof, step = "estop", running["step"]
        if running["other_terminal"] is not None:
            self.mill.answer(proof, "this_switch")
        elif step == "trip" and self.world.is_estop_pressed:
            self._release_the_estop()  # „Ist er noch gedrückt, zuerst entriegeln.“
        elif step == "trip" or (step == "clear" and not self.world.is_estop_pressed):
            self._press_the_estop()  # „Oder er hängt an einer anderen Klemme: Dann … drücken.“
        elif step == "clear":
            self._release_the_estop()
        elif step == "pull_wire":
            self.mill.look(10)
            self.world.cut.add("estop")
            self.world.touched.add("pulled estop")
            self.mill.look(8)
        else:
            self.world.cut.clear()
            self.mill.look(8)

    # ---- Schalter ------------------------------------------------------------------------------

    def _device_for(self, proof: str) -> str:
        """Nenne, wonach er greift. Der Bildschirm nennt das Ende in Worten."""
        kind, axis, *side = proof.split(".")
        if kind == "fault":
            return f"{axis}-fault"
        if side == ["home"]:
            return f"{axis}-home"
        is_left = (side == ["min"]) != (self.mixes_up == axis)
        return f"{axis}-{'left' if is_left else 'right'}"

    def _early_finger(self) -> str | None:
        """Manchmal hält er den ersten Schalter schon, bevor er die Seite beginnt."""
        if not self._happens(0.3):
            return None
        name = self._device_for("switch.x.min")
        self.story.append(f"   greift zu früh nach {name}")
        self._hold(name)
        return name

    def _at_switch(self, running: Mapping[str, Any]) -> None:
        proof, name = running["proof"], self._device_for(running["proof"])
        if running["step"] == "clear" and name not in self.world.held:
            self.mill.look(40)
            if self._wants_it_again():
                self.mill.begin("switches", proof)
            return
        if running["step"] == "answer" and name not in self.world.held:
            # Er hat ihn nicht betätigt, als er aufhörte, sich zu melden.
            self.mill.begin("switches", proof)
            return
        self._hold(name)
        now = self.mill.running or {}
        if now.get("proof") == proof and self.dice.random() < 0.5:
            self._let_go(name)  # Er antwortet erst, wenn er wieder am Bildschirm steht.
            now = self.mill.running or {}
        if now.get("proof") == proof:
            self._say_what_it_was(proof, name, now)
        self._let_go(name)

    _at_fault = _at_switch

    def _wants_it_again(self) -> bool:
        return (self.mill.running or {}).get("hint") is not None

    def _say_what_it_was(self, proof: str, name: str, running: Mapping[str, Any]) -> None:
        if running["other_terminal"] is not None:
            self.mill.answer(proof, "this_switch")
        elif running["step"] == "answer":
            is_held = name in self.world.held
            # „Betätigt ihn gerade jemand“ oder „niemand“, je nachdem, was er gerade tut.
            if is_held != running["tripped"]:
                self.mill.answer(proof, "inverted")
            else:
                self._let_go(name)
                self.mill.begin("switches", proof)

    def _pull_the_next_wire(self) -> None:
        (number,) = self._next_one("switches")["terminals"]
        self.world.unplugged.add(number)
        self.world.touched.add(f"wire.{number}")
        self.mill.look(3)
        self.world.unplugged.clear()
        self.mill.look(3)

    # ---- Antriebe und Achsen -------------------------------------------------------------------

    def _switch_on(self) -> None:
        for _ in range(20):
            if self.mill.activity not in {"off", "estop"} or self.mill.enable():
                return
            limits = self.mill.reports("limit")
            if not limits:
                self.mill.look(10)
                continue
            # Mehrere können an einem Eingang hängen. Welche Achse darauf steht, sieht er.
            axis = next(one for one in AXES if not 5.0 < self.world.places[one] < 95.0)
            before = self.world.places[axis]
            try:
                self.mill.leave_the_limit(axis)
            except CommandRejectedError as refused:
                assert "von Hand wegdrehen" in str(refused.message)
                self._push(axis, _MIDDLE_MM)
            if abs(self.world.places[axis] - 50.0) > abs(before - 50.0):
                self._push(axis, _MIDDLE_MM)  # Sie fährt tiefer hinein. Dann von Hand.
        raise GaveUpError("\n".join([*self.story[-40:], "Sie lässt sich nicht einschalten."]))

    def _switch_on_for(self, proof: str) -> None:
        kind, axis, *side = proof.split(".")
        if kind == "stop":
            self._put_just_before_it(axis, side[0])
        elif kind == "rest" or not 20.0 < self.world.places[axis] < 80.0:
            self._push(axis, _MIDDLE_MM)
        if self.mill.homed[axis]:
            self.mill.switch_off()
            self.mill.homed = dict.fromkeys(AXES, False)
            self.mill.look()
        self._switch_on()

    def _put_just_before_it(self, axis: str, kind: str) -> None:
        """Vor den Schalter, den er sieht. Den Referenzschalter erkennt er, gleich was dasteht."""
        end = {"min": "left", "max": "right", "home": self.world.homes[axis]}[kind]
        reach = _HOME_MM if kind == "home" and not self.world.home_is_the_limit else _LIMIT_MM
        place = reach + 3.0
        self._push(axis, place if end == "left" else _LENGTH_MM - place)

    def _at_drive(self, running: Mapping[str, Any]) -> None:
        self.mill.answer(running["proof"], "compared")

    def _at_rest(self, running: Mapping[str, Any]) -> None:
        if running["step"] == "trip":
            self._press_the_estop()
            return
        self.mill.look(310)
        self.mill.measure(running["proof"], 3.0 if self.world.sinks else 0.0)
        self._release_the_estop()

    def _jog(self, axis: str, sign: float) -> None:
        if self.mill.activity not in {"idle", "setup"}:
            self._switch_on()
        self._was_at = self.world.places[axis]
        self.mill.jog(axis, sign)

    def _looks_right(self, axis: str, moved_mm: float) -> str:
        """Vergleiche, wohin sie gefahren ist, mit dem Pfeil auf dem Bildschirm."""
        went_right = self.world.places[axis] > self._was_at
        return "as_shown" if went_right == (moved_mm > 0.0) else "reversed"

    def _at_direction(self, running: Mapping[str, Any]) -> None:
        axis = running["proof"][-1]
        if running["step"] == "drive":
            self._jog(axis, 1.0)
        else:
            self.mill.answer(running["proof"], self._looks_right(axis, running["moved_mm"]))

    def _put_the_gauge_on(self, axis: str) -> None:
        for _ in range(2):
            self._jog(axis, 1.0)
        self._zero_mm = self.world.places[axis]

    def _at_scale(self, running: Mapping[str, Any]) -> None:
        proof, axis = running["proof"], running["proof"][-1]
        if running["hint"] is not None:
            self._put_the_gauge_on(axis)
            self.mill.begin("scale", proof)
        elif running["step"] == "drive":
            self._jog(axis, 1.0)
        else:
            way = abs(self.world.places[axis] - self._zero_mm)
            self.mill.measure(proof, round(way, 2))

    def _at_stop(self, running: Mapping[str, Any]) -> None:
        proof = running["proof"]
        _, axis, kind = proof.split(".")
        if running["step"] == "answer":
            self.mill.answer(proof, self._looks_right(axis, running["moved_mm"]))
            self.mixes_up = None  # Spätestens jetzt sieht er, welches Ende welches ist.
            return
        (side,) = [one["side"] for one in self._proofs("homing") if one["id"] == proof]
        sign = -1.0 if side == "min" else 1.0
        goes_left = self.mill.drives_right(axis, sign) < 0.0
        if kind == "home" and goes_left != (self.world.homes[axis] == "left"):
            sign = -sign  # Er sieht ihn auf der anderen Seite und fährt eben dorthin.
        self._jog(axis, sign)

    def _at_reference(self, running: Mapping[str, Any]) -> None:
        axis = running["proof"][-1]
        if not 20.0 < self.world.places[axis] < 80.0:
            self._push(axis, _MIDDLE_MM)
            self._switch_on()
        self.mill.home(axis)


# ---- Ob es stimmt --------------------------------------------------------------------------------


def devices_in(profile: MachineProfile) -> Iterator[tuple[str, Device]]:
    """Nenne jeden Schalter so, wie er laut Profil hängt, aber mit seinem Platz an der Maschine."""
    yield "estop", Device(profile.estop_feedback.input, profile.estop_feedback.contact)
    for name, axis in profile.axes.items():
        for kind, signal in axis.switches.items():
            place = {"min": "left", "max": "right"}.get(kind, kind)
            yield f"{name}-{place}", Device(signal.input, signal.contact)
        assert axis.drive is not None
        if axis.drive.fault is not None:
            yield f"{name}-fault", Device(axis.drive.fault.input, axis.drive.fault.contact)


def what_nobody_did(mill: Mill, world: World) -> list[str]:
    """Nenne jeden Nachweis, zu dem an der Maschine nie geschah, was er behauptet."""
    found = []
    for name, proof in mill.proofs.items():
        kind, *place = name.split(".")
        ends = {"min": "left", "max": "right"}
        where = "-".join(ends.get(one, one) for one in place)
        needed = {
            "estop": "pulled estop",
            "switch": where,
            "fault": f"{where}-fault",
            "wire": name,
            "stop": f"driven onto {where}",
        }.get(kind)
        if needed is not None and not proof.is_skipped and needed not in world.touched:
            found.append(f"{name}: {proof.result}")
    return found


def what_is_wrong(profile: MachineProfile, world: World) -> list[str]:
    """Vergleiche das fertige Profil mit der Maschine."""
    found = [
        f"{name}: {device} statt {world.devices.get(name)}"
        for name, device in devices_in(profile)
        if world.devices.get(name) != device
    ]
    for name, axis in profile.axes.items():
        drive = axis.drive
        assert drive is not None
        if drive.reverse != world.reverse[name]:
            found.append(f"{name} läuft verkehrt herum")
        if abs(drive.steps_per_mm / world.steps_per_mm - 1.0) > 0.005:
            found.append(f"{name}: {drive.steps_per_mm} Schritte je mm")
        if isinstance(axis.homing, SwitchHoming):
            wanted = "minus" if world.homes[name] == "left" else "plus"
            if axis.homing.direction != wanted:
                found.append(f"{name} sucht nach {axis.homing.direction}")
    if profile.axes["z"].holds_without_power == world.sinks:
        found.append("Ob Z absinkt, ist falsch eingetragen")
    return found


# ---- Zufällige Maschinen und Pläne ---------------------------------------------------------------


@dataclass(frozen=True)
class Job:
    """Eine Maschine, der Plan dazu und jemand, der sie einrichtet."""

    world: World
    profile: MachineProfile
    mixes_up: str | None
    mistakes: tuple[str, ...]


def any_job(dice: Random, directory: Path) -> Job:
    """Würfle eine Maschine und einen Plan, in dem bis zu drei Dinge nicht stimmen."""
    homes = {"x": dice.choice(["left", "right"]), "y": dice.choice(["left", "right"])}
    homes["z"] = "right"  # Dort ist oben.
    home_is_the_limit = dice.random() < 0.3
    devices = _wired(dice, homes, home_is_the_limit=home_is_the_limit)
    world = World(
        devices,
        {axis: dice.random() < 0.5 for axis in AXES},
        homes,
        home_is_the_limit,
        dice.choice(["nothing", "drives", "drives", "everything"]),
        dice.random() < 0.5,
    )
    plan = dict(devices)
    reverse, steps = dict(world.reverse), dict.fromkeys(AXES, world.steps_per_mm)
    searches = {axis: "minus" if homes[axis] == "left" else "plus" for axis in AXES}
    mixes_up, mistakes = None, []
    for _ in range(dice.choice([0, 1, 1, 2, 3])):
        what = dice.choice(
            ["swap", "swap", "contact", "elsewhere", "reverse", "scale", "search", "ends"]
        )
        mistakes.append(what)
        axis = dice.choice("xy")
        if what == "ends":
            if {f"{axis}-left", f"{axis}-right"} <= devices.keys():
                mixes_up = axis
        elif what == "reverse":
            reverse[axis] = not world.reverse[axis]
        elif what == "scale":
            steps[axis] = dice.choice([400.0, 1600.0, 820.0, 760.0])
        elif what == "search":
            if not home_is_the_limit:
                searches[axis] = "plus" if homes[axis] == "left" else "minus"
        else:
            _mistake(dice, plan, what)
    return Job(
        world, _written_down(directory, plan, reverse, steps, searches), mixes_up, tuple(mistakes)
    )


def _wired(dice: Random, homes: Mapping[str, str], *, home_is_the_limit: bool) -> dict[str, Device]:
    terminals = iter(range(1, 20))
    devices = {"estop": Device(0, _CLOSED)}

    def any_contact() -> str:
        return dice.choice([_CLOSED, _CLOSED, _CLOSED, _OPENED])

    for axis in AXES:
        near = homes[axis]
        far = "right" if near == "left" else "left"
        devices[f"{axis}-{near}"] = Device(next(terminals), any_contact())
        if axis == "z" or dice.random() < 0.7:
            together = not home_is_the_limit and dice.random() < 0.2
            devices[f"{axis}-{far}"] = (
                devices[f"{axis}-{near}"] if together else Device(next(terminals), any_contact())
            )
        devices[f"{axis}-home"] = (
            devices[f"{axis}-{near}"]
            if home_is_the_limit
            else Device(next(terminals), any_contact())
        )
        devices[f"{axis}-fault"] = Device(next(terminals), any_contact())
    return devices


def _mistake(dice: Random, plan: dict[str, Device], what: str) -> None:
    """Schreib etwas falsch in den Plan, und zwar für alles an dieser Klemme."""
    used = sorted({device.terminal for device in plan.values()})
    if what == "contact":
        terminal = dice.choice([one for one in used if one != plan["estop"].terminal])
        for name, device in plan.items():
            if device.terminal == terminal:
                other = _OPENED if device.contact == _CLOSED else _CLOSED
                plan[name] = Device(terminal, other)
        return
    one = dice.choice(used)
    other = (
        dice.choice([number for number in range(20, 24) if number not in used])
        if what == "elsewhere"
        else dice.choice([number for number in used if number != one])
    )
    swapped = {one: other, other: one}
    for name, device in plan.items():
        plan[name] = Device(swapped.get(device.terminal, device.terminal), device.contact)


def _written_down(
    directory: Path,
    plan: Mapping[str, Device],
    reverse: Mapping[str, bool],
    steps: Mapping[str, float],
    searches: Mapping[str, str],
) -> MachineProfile:
    """Trag den Plan ins Profil ein."""
    changes: dict[str, object] = {"safety__estop_feedback": plan["estop"].as_signal()}
    for axis in AXES:
        places = {"min": f"{axis}-left", "max": f"{axis}-right", "home": f"{axis}-home"}
        changes[f"axes__{axis}__switches"] = {
            kind: plan[name].as_signal() for kind, name in places.items() if name in plan
        }
        changes[f"axes__{axis}__drive__fault"] = plan[f"{axis}-fault"].as_signal()
        changes[f"axes__{axis}__drive__reverse"] = reverse[axis]
        changes[f"axes__{axis}__drive__steps_per_mm"] = steps[axis]
        changes[f"axes__{axis}__homing__direction"] = searches[axis]
    changes |= {"spindle__at_speed": None, "spindle__fault": None}
    return mesa_profiles.load(directory, **changes)
