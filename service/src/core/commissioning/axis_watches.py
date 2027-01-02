"""Antriebe und Achsen: Jemand vergleicht, misst oder sieht hin, und die Achse fährt (ADR-0042)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from config.inputs import input_uses
from config.profile import InputSignal, MachineProfile, StepDirDrive, SwitchHoming
from core.commissioning.corrections import turned_round
from core.commissioning.items import Item
from core.commissioning.proof import Fix
from core.commissioning.watch import (
    ROUNDING_MM,
    NotAskedError,
    Steady,
    Step,
    View,
    Watch,
    once_switched_on,
)
from core.texts import decimal_text, seconds_text

SHORTEST_WAY_MM: Final = 5.0
"""So weit muss eine Achse für den Maßstab mindestens gefahren sein. Ein Hundertstel auf der Messuhr
sind dann 0,2 %."""
LEAD_IN_MM: Final = 2.0
"""SAFETY: So weit fährt sie davor in derselben Richtung. Nach weniger steckt noch Spiel darin, und
aus 0,4 mm davon wurde ein Maßstab, der 2 % falsch ist (B-419)."""
LARGEST_DEVIATION: Final = 0.005
_SHORTEST_STEP_MM: Final = 0.1
_JITTER_MM: Final = 0.005
"""So weit schwingt die gemessene Lage einer stehenden Achse."""
_STILL_GOING_SECONDS: Final = 0.35
"""Zwischen zwei Blicken weiß niemand genauer, ob sie noch fuhr, als sich der Schalter meldete."""
_RESTS_FOR_SECONDS: Final = 30.0
_SHOWS_WITHIN_SECONDS: Final = 0.25
"""Ein Not-Aus nimmt manchem Schalter den Strom, noch bevor seine eigene Meldung ankommt."""
_GOES_OFF_WITHIN_SECONDS: Final = 0.5
"""So schnell schaltet LinuxCNC an einem Endschalter ab, und so schnell ist niemand am Not-Aus."""


def _reversed(axis: str, drive: StepDirDrive) -> Fix:
    text = f"Achse {axis.upper()} fährt künftig andersherum."
    return Fix(f"axes.{axis}.drive.reverse", not drive.reverse, drive.reverse, text)


# ---- Antriebe ------------------------------------------------------------------------------------


class CompareWatch(Watch):
    """Die Rechnung ist schon aufgegangen, sonst gälte das Profil nicht. Ob die Zahlen darin
    stimmen, steht nur im Datenblatt."""

    step: Step = "compare"

    def answer(self, answer: str, terminal: int | None = None) -> None:
        if answer != "compared":
            super().answer(answer, terminal)
        self.has_shown("Mit dem Datenblatt verglichen.")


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
        self._chain = Steady()
        self._pressed_at: float | None = None
        self._rested_seconds = 0.0
        self._off_since: float | None = None
        """Seitdem ist die Maschine aus, ohne dass jemand den Not-Aus gedrückt hat."""

    def see(self, view: View) -> None:
        is_pressed = not self._chain.take(view.estop_closed)
        if not view.is_off:
            self.step, self.hint, self._pressed_at, self._rested_seconds = "trip", None, None, 0.0
            self._off_since = None
        elif self.step == "trip" and is_pressed:
            self.step, self._pressed_at = "measure", view.now
        elif self.step == "trip" and self._went_off_otherwise(view):
            # SAFETY: A drive that is switched off with the machine has no power now. Z sank all the
            # way down, and with the E-stop pressed minutes later she seemed to hold (B-436).
            self.step, self.hint = "switch_on", _WENT_OFF_OTHERWISE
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
                f"sinkt vielleicht nur langsam. Bitte noch einmal, mindestens "
                f"{seconds_text(_RESTS_FOR_SECONDS, digits=0)} lang."
            )

    def _went_off_otherwise(self, view: View) -> bool:
        """Sage, ob die Maschine aus ist und die Kette geschlossen blieb."""
        if view.estop_closed and self._off_since is None:
            self._off_since = view.now
        elif not view.estop_closed:
            self._off_since = None
        return self._off_since is not None and view.now - self._off_since >= _SHOWS_WITHIN_SECONDS

    def measure(self, measured_mm: float) -> None:
        if self.step != "measure":
            raise NotAskedError("Zuerst die Maschine einschalten und dann den Not-Aus drücken.")
        seconds = self._rested_seconds
        if seconds < _RESTS_FOR_SECONDS:
            still = math.ceil(_RESTS_FOR_SECONDS - seconds)
            raise NotAskedError(f"Bitte noch {still} s warten. Z sinkt vielleicht nur langsam.")
        # SAFETY: A tenth in half a minute is a centimetre in an hour. Whatever can be seen counts.
        holds = measured_mm <= 0.0
        if holds != self._holds:
            text = "Z bleibt ohne Strom stehen." if holds else "Z sinkt ohne Strom ab."
            fix = Fix("axes.z.holds_without_power", holds, self._holds, text)
            self.wrong[self.item.id] = (fix,)
        self.measured["holds"] = holds
        sunk = "nicht" if holds else f"{decimal_text(measured_mm)} mm"
        self.has_shown(f"In {seconds_text(seconds, digits=0)} ohne Strom {sunk} gesunken.")


_WENT_OFF_OTHERWISE: Final = (
    "Die Maschine ging aus, aber nicht durch den Not-Aus. Vielleicht ist Z dabei schon gesunken. "
    "Bitte Z wieder in die Mitte stellen, einschalten und erst dann den Not-Aus drücken."
)


# ---- Im Einrichtbetrieb --------------------------------------------------------------------------


class _StepWatch(Watch):
    """Verfolgt den letzten Schritt einer Achse im Einrichtbetrieb.

    SAFETY: Only the last one. Whoever is asked where she went has that one before his eyes. Two
    steps forth and one back gave an arrow forth, and the wrong direction counted as proven (B-403).
    """

    def __init__(self, item: Item, profile: MachineProfile) -> None:
        super().__init__(item)
        assert item.axis is not None
        self.step: Step = "drive"
        self._axis: Final = item.axis
        self._drive: Final = profile.axes[item.axis].drive
        self._last_mm: float | None = None
        self._was_in_setup: bool | None = None
        self._step_mm = 0.0
        self._has_stood = True

    @property
    def moved_mm(self) -> float | None:
        return round(self._step_mm, 3)

    def see(self, view: View) -> None:
        was_in_setup, self._was_in_setup = self._was_in_setup, view.moved_mm is not None
        if view.moved_mm is None:
            self._last_mm = None
            return
        now = view.moved_mm[self._axis]
        if self._last_mm is None:
            # Neu eingeschaltet, zählt er wieder ab null. Vielleicht fuhr sie seitdem schon.
            self._last_mm, self._has_stood = (now if was_in_setup is None else 0.0), True
        way, self._last_mm = now - self._last_mm, now
        if abs(way) < ROUNDING_MM:
            self._has_stood = self._has_stood or view.moving != self._axis
            return
        if self._has_stood or way * self._step_mm < 0.0:
            self._step_mm = 0.0
        self._step_mm, self._has_stood = self._step_mm + way, False


class DirectionWatch(_StepWatch):
    """Ein Schritt ist gefahren, und jemand sagt, wohin."""

    def see(self, view: View) -> None:
        super().see(view)
        has_moved = abs(self._step_mm) >= _SHORTEST_STEP_MM - ROUNDING_MM
        self.step = "answer" if has_moved else once_switched_on(view, "drive")

    def answer(self, answer: str, terminal: int | None = None) -> None:
        name = self._axis.upper()
        if answer not in {"as_shown", "reversed", "did_not_move"}:
            super().answer(answer, terminal)
        if self.step != "answer":
            raise NotAskedError(f"Achse {name} ist noch nicht gefahren.")
        if answer == "as_shown":
            way = decimal_text(abs(round(self._step_mm, 3)))
            self.has_shown(f"In Richtung des Pfeils gefahren, {way} mm.")
        elif answer == "did_not_move":
            self._step_mm, self.step = 0.0, "drive"
            self.hint = (
                "Die Steuerung hat Schritte ausgegeben. Hat der Antrieb Strom, ist er freigegeben, "
                "und stimmt der Schrittkanal?"
            )
        elif self._drive is None:
            self.hint = "Im Simulator gibt es keinen Antrieb, den man umkehren könnte."
        else:
            self.is_wrong(_reversed(self._axis, self._drive))


class ScaleWatch(Watch):
    """Weg laut Steuerung gegen Weg laut Messuhr.

    SAFETY: Only in one direction, and the one she came from. Otherwise the play of the screw is
    measured along, and the new value would be wrong by that.
    """

    def __init__(self, item: Item, profile: MachineProfile, came_from_mm: float) -> None:
        """``came_from_mm``: so weit fuhr sie zuletzt in einer Richtung, mit Vorzeichen."""
        super().__init__(item)
        assert item.axis is not None
        self.step: Step = "drive"
        self._axis: Final = item.axis
        self._drive: Final = profile.axes[item.axis].drive
        self._sign: Final = math.copysign(1.0, came_from_mm)
        self._from_mm: float | None = None
        self._moved_mm = self._farthest_mm = 0.0
        self._is_spoiled = False

    @property
    def moved_mm(self) -> float | None:
        return round(self._moved_mm, 3)

    def see(self, view: View) -> None:
        if view.moved_mm is None:
            # SAFETY: Meanwhile she may have gone anywhere, and the gauge with her.
            self._spoil("Der Einrichtbetrieb war zwischendurch aus.")
        elif self._from_mm is None:
            self._from_mm = view.moved_mm[self._axis]
        elif not self._is_spoiled:
            self._moved_mm = view.moved_mm[self._axis] - self._from_mm
            self._farthest_mm = max(self._farthest_mm, self._moved_mm * self._sign)
            if self._moved_mm * self._sign < self._farthest_mm - ROUNDING_MM:
                self._spoil("Die Achse ist zurückgefahren. Dabei zählt ihr Spiel mit.")
        is_far_enough = self._moved_mm * self._sign >= SHORTEST_WAY_MM - ROUNDING_MM
        is_ready = is_far_enough and not self._is_spoiled
        self.step = "measure" if is_ready else once_switched_on(view, "drive")

    def _spoil(self, why: str) -> None:
        self._is_spoiled = True
        self.hint = (
            f"{why} Bitte {decimal_text(LEAD_IN_MM)} mm in einer Richtung fahren, die Messuhr auf "
            "null stellen und noch einmal beginnen."
        )

    def measure(self, measured_mm: float) -> None:
        name, moved = self._axis.upper(), abs(round(self._moved_mm, 3))
        if self._is_spoiled:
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
            self.has_shown(f"{compared}, {percent} Abweichung.")
            return
        if self._drive is None:
            self.hint = "Im Simulator stimmt der Maßstab immer."
            return
        before = self._drive.steps_per_mm
        # SAFETY: Too few millimetres for the steps means too few steps for a millimetre.
        wanted = float(f"{before * moved / measured_mm:.6g}")
        text = (
            f"Achse {name}: {decimal_text(wanted)} statt {decimal_text(before)} Schritte je mm. "
            f"{compared}.{_suspicion(measured_mm / moved)}"
        )
        self.is_wrong(Fix(f"axes.{self._axis}.drive.steps_per_mm", wanted, before, text))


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


# ---- Referenzfahrt -------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Hit:
    """Ein Schalter hat sich gemeldet, während die Achse fuhr."""

    at: float
    sign: int
    """In diese Richtung fuhr sie."""


_SIGNS: Final[Mapping[str, int]] = {"min": -1, "max": 1}
_LABELS: Final[Mapping[str, str]] = {
    "min": "Endschalter {} minus",
    "max": "Endschalter {} plus",
    "home": "Referenzschalter {}",
}


class StopWatch(_StepWatch):
    """Die Achse fährt in Schritten auf einen ihrer Schalter, und der sitzt, wo er soll.

    SAFETY: „X minus“ may be the one at the other end, if somebody pressed that one on the page with
    the switches. The way off it would lead further onto it (B-405). Only the axis herself can tell,
    so nothing counts but a report while she goes towards it. Nobody needs a hand there.
    """

    def __init__(self, item: Item, profile: MachineProfile) -> None:
        super().__init__(item, profile)
        assert item.side is not None
        self._kind: Final = item.id.rsplit(".", 1)[1]
        self._wanted: Final = _SIGNS[item.side]
        self._values: Final = profile.axes[self._axis]
        self._switches: Final[Mapping[str, InputSignal]] = self._values.switches
        self._inputs_of_others: Final = frozenset(
            use.signal.input for use in input_uses(profile) if use.axis != self._axis
        )
        self._reported: frozenset[str] | None = None
        self._went: tuple[float, int] | None = None
        """Wann und in welche Richtung sie zuletzt fuhr."""
        self._place_mm: float | None = None
        self._hit: _Hit | None = None
        self._contradicts: str | None = None
        """Dieser Schalter hat sich am falschen Ende gemeldet."""

    @property
    def tripped(self) -> bool | None:
        return self._reported is not None and self._kind in self._reported

    def see(self, view: View) -> None:
        self._notice_the_way(view)
        before, now = self._reported, self._reports_in(view)
        self._reported = now
        if self._contradicts is not None:
            return  # Jetzt ist der Bediener dran.
        if before is None:
            if self._kind in now:
                self.hint = _STANDS_ON_A_LIMIT if self._kind != "home" else _STANDS_ON_IT
        elif self._hit is not None:
            self._judge(self._hit, now, view)
        elif now - before:
            self._notice_a_report(now - before, view)
        elif self._kind not in now and self.hint in (_STANDS_ON_A_LIMIT, _STANDS_ON_IT):
            self.hint = None
        if self._contradicts is not None or self._hit is not None or self._is_going(view):
            return  # Sonst stünde einen Augenblick lang da, sie sei neu hinzustellen.
        self.step = once_switched_on(view, "drive")
        if view.homed[self._axis]:
            # Mit Referenz hält sie am Ende ihres Verfahrwegs an, und der Schalter liegt dahinter.
            self.step, self.hint = "switch_on", _KNOWS_HER_END
        elif self.hint == _KNOWS_HER_END:
            self.hint = None

    def _reports_in(self, view: View) -> frozenset[str]:
        # Den Referenzschalter überfährt sie auf dem Weg zum Endschalter. Das zählt hier nicht.
        kinds = (kind for kind in self._switches if kind != "home" or self._kind == "home")
        return frozenset(kind for kind in kinds if view.tripped[f"{self._axis}-{kind}"])

    def _notice_the_way(self, view: View) -> None:
        """Merke dir, wohin sie fährt. Geht die Maschine aus, endet auch der Einrichtbetrieb, und
        das letzte Stück zeigt nur noch die Anzeige."""
        was_in_setup = self._was_in_setup
        super().see(view)
        before, self._place_mm = self._place_mm, view.place_mm[self._axis]
        if not was_in_setup or before is None:
            return
        way = self._place_mm - before
        if abs(way) > _JITTER_MM:
            self._went = view.now, 1 if way > 0.0 else -1
            if view.moved_mm is None:
                self._step_mm = self._step_mm + way if self._step_mm * way > 0.0 else way

    def _is_going(self, view: View) -> bool:
        """Sage, ob sie gerade noch fuhr."""
        return self._went is not None and view.now - self._went[0] <= _STILL_GOING_SECONDS

    def _notice_a_report(self, new: frozenset[str], view: View) -> None:
        if self._went is None or not self._is_going(view):
            if self._kind in new:
                self.hint = (
                    "Er hat sich gemeldet, aber die Achse fuhr gerade nicht. Gezählt wird nur, "
                    "wenn sie selbst darauf fährt."
                )
            return
        self.hint, self._hit = None, _Hit(view.now, self._went[1])

    def _judge(self, hit: _Hit, now: frozenset[str], view: View) -> None:
        """Kurz danach steht fest, wer sich meldet, und ob die Maschine von selbst ausging."""
        if not view.estop_closed:
            # SAFETY: Then the E-stop has switched her off. Whoever presses it at once, as he is
            # told, had proven just what did not work. And it may be the E-stop that took the power
            # from the switch (B-434).
            self._hit = self._went = None
            self.hint = (
                "Der Not-Aus kam dazwischen. Ob sich der Schalter von selbst gemeldet und die "
                "Maschine abgeschaltet hätte, hat sich so nicht gezeigt. Bitte noch einmal."
            )
            return
        since = view.now - hit.at
        if since < _SHOWS_WITHIN_SECONDS:
            return
        if self._kind != "home" and not view.is_off:
            if since > _GOES_OFF_WITHIN_SECONDS:
                # SAFETY: The very thing this is about. Nobody may overlook it.
                self._hit = self._went = None
                self.hint = (
                    "Der Endschalter hat sich gemeldet, aber die Maschine ging nicht aus. Nicht "
                    "weiterarbeiten, bis das geklärt ist."
                )
            return
        self._hit = self._went = None
        if self._kind == "home" and view.is_off:
            self.hint = (
                "Die Maschine ging aus, bevor sich der Referenzschalter allein gemeldet hat. Er "
                "muss vor dem Endschalter kommen, sonst findet ihn die Achse nie."
            )
            return
        if not now:
            self.hint = "Er hat sich nur kurz gemeldet. Bitte zurückfahren und noch einmal."
            return
        self._compare(hit.sign, now)

    def _compare(self, sign: int, now: frozenset[str]) -> None:
        """Vergleiche, wohin sie fuhr, mit dem Ende, an dem der Schalter laut Profil sitzt."""
        fitting = {kind for kind in now if self._sign_of(kind) == sign}
        if len({self._switches[kind].input for kind in now}) > 1:
            self.hint = "Zugleich haben sich beide Endschalter gemeldet. Bitte ihre Drähte prüfen."
        elif self._kind in fitting:
            self.has_shown(
                "Angefahren. Er hat sich gemeldet, und die Maschine ging aus."
                if self._kind != "home"
                else "Angefahren. Er sitzt dort, wo die Achse ihn sucht."
            )
        elif fitting:
            other = _LABELS[next(iter(fitting))].format(self._axis.upper())
            self.hint = f"Das war {other}. Verlangt ist das andere Ende."
        else:
            self._contradicts, self.step = next(iter(now)), "answer"
            self.hint = (
                f"Gemeldet hat sich {_LABELS[self._contradicts].format(self._axis.upper())}, und "
                "der sollte am anderen Ende sitzen."
            )

    def _sign_of(self, kind: str) -> int:
        return self._wanted if kind == "home" else _SIGNS[kind]

    def answer(self, answer: str, terminal: int | None = None) -> None:
        if answer not in {"as_shown", "reversed"}:
            super().answer(answer, terminal)
        if self._contradicts is None:
            raise NotAskedError("Danach ist hier nicht gefragt.")
        if answer == "reversed":
            # SAFETY: So the answer on the page with the directions was wrong. Every way would be.
            fixes = () if self._drive is None else (_reversed(self._axis, self._drive),)
            self.wrong[f"direction.{self._axis}"] = fixes
            self.is_done = True
            return
        fixes = self._other_way_round()
        if fixes:
            self.is_wrong(*fixes)
            return
        # Nur ein Endschalter ist angeschlossen. Den trägt jemand von Hand beim anderen Ende ein.
        self._contradicts, self.step = None, "switch_on"
        other = "plus" if self._kind == "min" else "minus"
        self.hint = (
            f"{_LABELS[self._kind].format(self._axis.upper())} sitzt am anderen Ende. Unter "
            f"„Angaben“ gehört sein Eingang zum Endschalter {other}, und dieser hier entfällt."
        )
        self.wrong[self.item.id] = ()

    def _other_way_round(self) -> tuple[Fix, ...]:
        """Nenne, was im Profil zu tauschen ist, damit jeder Schalter an seinem Ende steht."""
        name, homing = self._axis.upper(), self._values.homing
        if self._kind == "home":
            assert isinstance(homing, SwitchHoming)
            return (turned_round(self._axis, homing),)
        if not {"min", "max"} <= self._switches.keys():
            return ()
        now = {"min": self._switches["max"], "max": self._switches["min"]}
        home, fixes = self._switches.get("home"), []
        if home is not None and isinstance(homing, SwitchHoming):
            at = "min" if homing.direction == "minus" else "max"
            if home.input == self._switches[at].input:
                # Er hängt mit dem Endschalter zusammen, zu dem sie sucht, und sitzt jetzt also am
                # anderen Ende.
                if self._axis == "z" and now[at].input not in self._inputs_of_others:
                    # SAFETY: Z has to go up for her reference. The switch up there can be both.
                    now["home"] = now[at]
                else:
                    fixes.append(turned_round(self._axis, homing))
        for kind, signal in now.items():
            was, label = self._switches[kind], _LABELS[kind].format(name)
            path = f"axes.{self._axis}.switches.{kind}"
            if signal.input != was.input:
                text = f"{label}: Eingang {signal.input} statt {was.input}."
                fixes.append(Fix(f"{path}.input", signal.input, was.input, text))
            if signal.contact != was.contact:
                kind_of_contact = "Öffner" if signal.is_normally_closed else "Schließer"
                text = f"{label}: {kind_of_contact}."
                fixes.append(Fix(f"{path}.contact", signal.contact, was.contact, text))
        return tuple(fixes)


_STANDS_ON_A_LIMIT: Final = (
    "Die Achse steht schon auf diesem Endschalter. Zuerst mit „Vom Endschalter wegfahren“ oder, "
    "bei gedrücktem Not-Aus, von Hand herunter."
)
_STANDS_ON_IT: Final = (
    "Die Achse steht schon auf diesem Schalter. Zuerst ein paar Schritte zurückfahren."
)
_KNOWS_HER_END: Final = (
    "Die Achse hat noch ihre Referenz. Damit hält sie vor dem Schalter an. Bitte die Maschine "
    "ausschalten und wieder einschalten, dann ist die Referenz weg."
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
        self.step = once_switched_on(view, "home")
        if not view.homed[self._axis]:
            # SAFETY: One from before proves nothing about what the switch does now.
            self._had_none, self.hint = True, None
            return
        if self._had_none is None:
            self._had_none = False
            self.hint = (
                "Die Achse ist schon referenziert. Bitte die Referenzfahrt noch einmal starten."
                if self._on_switch
                else "Die Achse ist schon referenziert. Bitte die Maschine aus- und wieder "
                "einschalten und die Achse an ihre Marke stellen."
            )
        if not self._had_none or view.activity != "idle":
            return
        self._had_none = False
        if not self._on_switch:
            self.has_shown("An der Marke gesetzt.")
        elif view.tripped.get(self._name, False):
            self.hint = (
                "Referenziert, aber der Schalter ist noch ausgelöst. Unter „Angaben“ bei „Danach "
                "weg vom Schalter“ einen größeren Weg eintragen, sonst fährt die Achse beim "
                "nächsten Mal zuerst falsch herum los."
            )
        else:
            self.has_shown("Schalter gefunden, und er ist wieder frei.")
