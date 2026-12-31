"""Antasten im Maschinenprozess (ADR-0031): suchen, abheben, an etwas vorbeifahren.

Aus diesen drei Fahrten besteht jeder Ablauf. Jede hat ein absolutes Ziel im Verfahrweg, und wo ein
Teil sein kann, ist es eine Suchfahrt. Hier steht nur, wo der Taster ausgelöst hat. Was das für
einen Nullpunkt oder eine Werkzeuglänge heißt, rechnet der Service aus.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Generator, Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from core.machine import readings
from core.machine.driver import Driver, OperationError, Steps
from core.machine.offsets import Offsets, Vector
from core.machine.probe_signal import RELEASED_AFTER_SECONDS
from core.state_machine import AXES, AxisName, RejectionReason
from core.texts import decimal_text

Feeler = Literal["probe", "toolsetter"]
Kind = Literal[
    "edge",
    "surface",
    "corner_outside",
    "corner_inside",
    "bore",
    "tool_length",
    "calibrate_length",
    "calibrate_tip",
    "calibrate_toolsetter",
]
_AT_THE_TOOLSETTER: Final = frozenset({"tool_length", "calibrate_toolsetter"})
_ON_THE_TABLE: Final[tuple[AxisName, ...]] = ("x", "y")
_CALLED: Final[Mapping[Feeler, str]] = {"probe": "Der Taster", "toolsetter": "Der Messtaster"}

# So viel weiter als beim ersten Mal sucht er beim zweiten.
_SEARCHES_FURTHER_MM: Final = 1.0
_AGREE_WITHIN_MM: Final = 0.3
# Näher an ihrer Grenze sucht keine Achse. Eine Suche ohne Weg ist für LinuxCNC ein Fehler.
_SHORTEST_SEARCH_MM: Final = 0.3
_ARRIVED_WITHIN_MM: Final = 0.001
# Wo er auslöste, nennt LinuxCNC so genau, wie die Achse ihre Lage kennt: auf ein paar Schritte.
_ON_THE_WAY_WITHIN_MM: Final = 0.05
# Nach dem Loslassen wartet der Echtzeitteil 50 ms, ob es noch prellt.
_FREE_WITHIN_SECONDS: Final = 0.5
# Durch Rundung darf kein Ziel hinter der Grenze liegen, LinuxCNC lehnt es dann ab.
_INSIDE_THE_LIMIT_MM: Final = 0.0002
_JOGS_SLOWLY_MM_MIN: Final = 120.0
# Ist die Achse so weit zurück, drückt dort nichts mehr. Dann klemmt er, oder ein Kabel ist ab.
_PRESSES_NO_LONGER_MM: Final = 20.0


@dataclass(frozen=True)
class ProbeSetup:
    """Was der Generator dem Maschinenprozess über Taster und Messtaster sagt."""

    tool: int | None = None
    """Mit dieser Nummer in der Spindel steckt der Taster. ``None``: Es gibt keinen."""
    jog_mm_min: float = math.inf
    """Schneller joggt niemand mit ihm. Er gäbe nicht weit genug nach."""
    proven: frozenset[str] = frozenset()
    """Deren Signal muss sich nicht zeigen, weil es kein Kabel gibt."""
    last_tools: frozenset[int] = frozenset()
    """Eines dieser Werkzeuge steckte vor dem Neustart. Danach beginnt LinuxCNC mit einer leeren
    Spindel."""


@dataclass(frozen=True)
class Motion:
    """Wie schnell und wie weit gesucht wird."""

    fast_mm_min: float
    fine_mm_min: float
    search_mm: float
    retract_mm: float


@dataclass(frozen=True)
class Contact:
    """Hier stand die Spindel, als der Taster auslöste, in Maschinenkoordinaten."""

    axis: AxisName
    sign: int
    at: Vector

    def as_document(self) -> dict[str, object]:
        """Liefere die Form aus ``probe.schema.json``."""
        return {
            "axis": self.axis,
            "direction": "plus" if self.sign > 0 else "minus",
            "at": dict(zip(AXES, self.at, strict=True)),
        }


@dataclass
class _Cycle:
    """Der laufende oder letzte Ablauf."""

    kind: Kind | None = None
    failure: str | None = None
    contacts: list[Contact] = field(default_factory=list)
    called: str = ""
    """So heißt in Meldungen, wer dabei auslösen soll."""


class _Contact:
    """Verfolgt das Signal eines der beiden, und wohin die Maschine fuhr, als es kam."""

    def __init__(self) -> None:
        self._was_free, self._free_since = False, math.inf
        self._furthest: dict[AxisName, tuple[int, float]] = {}
        """In einer dieser Richtungen drückt etwas dagegen, und so weit kam die Achse darin. Leer,
        solange nichts drückt oder niemand weiß, wohin es dabei ging."""

    @property
    def directions(self) -> dict[AxisName, int]:
        """Nenne die Richtungen, in denen vielleicht etwas im Weg ist."""
        return {axis: sign for axis, (sign, _) in self._furthest.items()}

    def observe(
        self, now: float, heading: Mapping[AxisName, int], here: Vector, *, is_tripped: bool
    ) -> None:
        """Kommt in jedem Takt. Kontakte prellen, also ist er erst nach einer Weile wieder frei."""
        if not is_tripped:
            self._free_since = min(self._free_since, now)
            if now - self._free_since >= RELEASED_AFTER_SECONDS:
                self._was_free, self._furthest = True, {}
            return
        if self._was_free:
            self._furthest = {
                axis: (sign, here[AXES.index(axis)]) for axis, sign in heading.items()
            }
        self._was_free, self._free_since = False, math.inf
        for axis, (sign, furthest) in tuple(self._furthest.items()):
            place = here[AXES.index(axis)]
            if (furthest - place) * sign >= _PRESSES_NO_LONGER_MM:
                # Und dabei bleibt es, auch wenn die Achse wieder dorthin fährt.
                del self._furthest[axis]
            elif (place - furthest) * sign > 0:
                self._furthest[axis] = sign, place


class Probing:
    """Fährt die Abläufe und verfolgt die Signale von Taster und Messtaster."""

    def __init__(
        self,
        driver: Driver,
        inputs: Callable[[], Mapping[str, bool]],
        enter: Callable[[str], Steps],
        setup: ProbeSetup,
    ) -> None:
        self._driver = driver
        self._inputs = inputs
        self._enter = enter
        self._setup = setup
        self._number = 0
        self._cycle = _Cycle()
        self._has_shown: dict[Feeler, bool] = {}
        """Falsch, solange einer ausgelöst ist, und wahr, sobald er danach wieder frei war."""
        self._begun: Callable[[], None] = lambda: None
        self._heading: Mapping[AxisName, int] = {}
        """Dorthin begann die letzte Fahrt. Leer, wenn sie nicht entlang der Achsen ging."""
        self._contacts = {name: _Contact() for name in _CALLED}
        self.may_hold_the_probe = False
        """Der Taster steckt oder kann stecken, siehe ``tool_data.may_be_in``. Das trägt ein, wer
        den Werkzeugwechsel verfolgt."""

    # ---- Signale -------------------------------------------------------------------------------

    @property
    def tool(self) -> int | None:
        """Nenne die Werkzeugnummer des Tasters, falls es einen gibt."""
        return self._setup.tool

    @property
    def last_tools(self) -> frozenset[int]:
        """Nenne, was vor dem Neustart gesteckt haben kann, soweit es jemand weiß."""
        return self._setup.last_tools

    @property
    def holds_the_probe(self) -> bool:
        """Melde, ob LinuxCNC mit dem Taster in der Spindel rechnet."""
        return readings.tool_in_spindle(self._driver.stat) == self._setup.tool

    def observe(self) -> None:
        """Verfolge, wessen Signal sich zeigt. Kommt in jedem Takt.

        SAFETY: A plug that is out looks just like a probe that touches nothing, and the axis would
        push it into the part. So somebody touches it with a finger first. With every other tool the
        probe loses its proof again, for then somebody has pulled its plug.
        """
        inputs = self._inputs()
        for name in _CALLED:
            is_away = name == "probe" and not self.holds_the_probe
            if is_away or not self._driver.powered:
                self._has_shown.pop(name, None)
            elif inputs.get(name):
                self._has_shown[name] = False
            elif name in self._has_shown:
                self._has_shown[name] = True
        now, here = self._driver.clock(), self._here
        for name, contact in self._contacts.items():
            # Ein ausgesteckter Taster im Schrank drückt gegen nichts.
            counts = name == "toolsetter" or self.may_hold_the_probe
            is_tripped = counts and inputs.get(name, False)
            contact.observe(now, self._heading, here, is_tripped=is_tripped)

    def heads_to(self, directions: Mapping[AxisName, int]) -> None:
        """Gleich beginnt eine Fahrt in diese Richtungen. Ohne eine geht sie irgendwohin."""
        self._heading = directions

    def obstacle_to_jogging(self, axis: AxisName, sign: int) -> str | None:
        """Nenne, warum diese Achse jetzt nicht in diese Richtung joggen darf.

        SAFETY: After a stop the probe may still press against the part, and nobody sees it on the
        screen. Every further step in the same direction was carried out, twelve of them went 12 mm
        into it. All the other directions stay free, for only the operator knows the way out.
        """
        for name, contact in self._contacts.items():
            if contact.directions.get(axis) == sign:
                return (
                    f"{_CALLED[name]} ist in dieser Richtung schon gegen etwas gefahren. Bitte "
                    "zurück, bis er wieder frei ist."
                    if name == "probe"
                    else "Hier drückt schon etwas auf den Messtaster. Bitte zurück, bis er wieder "
                    "frei ist."
                )
        return None

    @property
    def proven(self) -> list[str]:
        """Nenne, wessen Signal sich gezeigt hat."""
        shown = {name for name, has_shown in self._has_shown.items() if has_shown}
        return sorted(shown | self._setup.proven)

    @property
    def jog_limit_mm_min(self) -> float:
        """Nenne die höchste Geschwindigkeit, mit der jetzt jemand joggen darf.

        SAFETY: Only so fast that the axis stands before the probe is pressed in completely. And
        slowly while anything is tripped: The realtime part stops a jog where a contact begins, and
        after that nobody knows which direction leads away from it. Slowly as well until its signal
        has shown up once: With its plug out nothing would stop the axis (B-369).
        """
        presses = any(contact.directions for contact in self._contacts.values())
        if not self.may_hold_the_probe:
            return _JOGS_SLOWLY_MM_MIN if presses else math.inf
        is_sure = "probe" in self.proven and not self._is_tripped
        touches = presses or self._inputs().get("probe", False)
        return self._setup.jog_mm_min if is_sure and not touches else _JOGS_SLOWLY_MM_MIN

    def obstacle_to(self, kind: Kind) -> tuple[RejectionReason, str] | None:
        """Nenne, warum dieser Ablauf jetzt nicht beginnen darf."""
        inputs, name = self._inputs(), _feeler_of(kind)
        called = _CALLED[name]
        if name not in inputs:
            return "not_available", f"{called} steht nicht im Profil dieser Maschine."
        if name == "probe" and not self.holds_the_probe:
            return "wrong_tool", f"Dafür muss T{self._setup.tool} stecken, der Taster."
        if name == "toolsetter" and self.holds_the_probe:
            # SAFETY: How far the one gives way says nothing about the other. Its length comes from
            # the surface where the reference height is from.
            return "wrong_tool", "Der Taster gehört nicht auf den Messtaster."
        if readings.spindle_is_switched_on(self._driver.stat):
            return "busy", "Die Spindel ist eingeschaltet. Bitte zuerst ausschalten, etwa mit M5."
        if inputs[name]:
            return "not_available", f"{called} ist ausgelöst. Bitte zuerst freifahren."
        if name not in self.proven:
            return "not_available", (
                f"{called} hat sich seit dem Einschalten noch nicht gemeldet. Bitte einmal mit dem "
                "Finger antippen. Dann steht fest, dass sein Signal ankommt."
            )
        if self._is_tripped:
            other = _CALLED["toolsetter" if name == "probe" else "probe"]
            return "not_available", f"{other} ist ausgelöst. So lange lässt sich nichts messen."
        return None

    def document(self) -> dict[str, object]:
        """Liefere die Form aus ``machine-process.schema.json``."""
        limit = self.jog_limit_mm_min
        return {
            "number": self._number,
            "running": self._cycle.kind,
            "contacts": [contact.as_document() for contact in self._cycle.contacts],
            "failure": self._cycle.failure,
            "proven": self.proven,
            "jog_limit_mm_min": None if math.isinf(limit) else limit,
        }

    @property
    def _is_tripped(self) -> bool:
        """Melde, ob LinuxCNC eine Berührung sieht, gleich von wem."""
        return bool(self._driver.stat.probe_val)

    # ---- Abläufe -------------------------------------------------------------------------------

    def run(self, kind: Kind, params: Mapping[str, Any], begun: Callable[[], None]) -> Steps:
        """Führe einen Ablauf aus. ``begun`` kommt, sobald die erste Fahrt angenommen ist.

        SAFETY: However it ends, nothing moves on its own afterwards. Which way is free only the
        operator can see.
        """
        self._number += 1
        self._begun = begun
        self._cycle = cycle = _Cycle(kind, "Der Ablauf wurde angehalten.")
        cycle.called = _CALLED[_feeler_of(kind)]
        motion = Motion(**params["motion"])
        try:
            if kind in _AT_THE_TOOLSETTER:
                yield from self._tool_length(params, motion)
            else:
                yield from self._with_fixed_feed(self._at_the_part(kind, params, motion))
            cycle.failure = None
        except OperationError as error:
            cycle.failure = str(error)
            raise
        except self._driver.linuxcnc.error as error:
            cycle.failure = f"LinuxCNC hat ein Kommando nicht angenommen: {error}"
            raise
        finally:
            cycle.kind = None

    def _at_the_part(self, kind: Kind, params: Mapping[str, Any], motion: Motion) -> Steps:
        match kind:
            case "edge":
                yield from self._touch(params["axis"], _sign(params["direction"]), motion)
            case "surface" | "calibrate_length":
                yield from self._touch("z", -1, motion)
            case "corner_inside":
                yield from self._corner_inside(params, motion)
            case "corner_outside":
                yield from self._corner_outside(params, motion)
            case _:
                yield from self._bore(motion, twice=kind == "calibrate_tip")

    def _corner_inside(self, params: Mapping[str, Any], motion: Motion) -> Steps:
        x, _, _ = self._here
        yield from self._touch("x", _sign(params["x_direction"]), motion)
        yield from self._pass("x", x, motion)
        yield from self._touch("y", _sign(params["y_direction"]), motion)

    def _corner_outside(self, params: Mapping[str, Any], motion: Motion) -> Steps:
        """Miss die Kante in X, fahre um die Ecke herum und miss die in Y."""
        x_sign, y_sign = _sign(params["x_direction"]), _sign(params["y_direction"])
        distance, radius = params["distance_mm"], params["tip_radius_mm"]
        x, y, _ = self._here
        # So weit vor der zweiten Kante hat die Kugel auf jeden Fall Platz.
        beside = y - y_sign * (distance + radius + motion.retract_mm)
        self._require_inside("y", beside)
        edge = yield from self._touch("x", x_sign, motion)
        yield from self._pass("x", x, motion)
        yield from self._pass("y", beside, motion)
        yield from self._pass("x", edge + x_sign * (radius + distance), motion)
        # Weiter als dort, wo es begann, kann die Kante nicht liegen.
        yield from self._touch("y", y_sign, motion, until=y)

    def _bore(self, motion: Motion, *, twice: bool) -> Steps:
        """Miss die Mitte, erst in X, dann in Y.

        Die Mitte jeder Sehne liegt auf dem Durchmesser quer zu ihr. Erst in Y geht es also durch
        die Mitte, und nur dort ist der Weg der ganze Durchmesser. Mit ``twice`` auch noch in X.
        """
        axes: tuple[AxisName, ...] = ("x", "y", "x") if twice else ("x", "y")
        for axis in axes:
            begins_at = self._here[AXES.index(axis)]
            upper = yield from self._touch(axis, 1, motion)
            yield from self._pass(axis, begins_at, motion)
            lower = yield from self._touch(axis, -1, motion)
            yield from self._pass(axis, (upper + lower) / 2.0, motion)

    def _tool_length(self, params: Mapping[str, Any], motion: Motion) -> Steps:
        """Fahre ganz oben über den Messtaster, suche ihn nach unten und fahre wieder hinauf."""
        for axis in _ON_THE_TABLE:
            self._require_inside(axis, params["at"][axis])
        yield from self._traverse({"z": 0.0})
        yield from self._approach(params["center"], params["clear_mm"])
        yield from self._with_fixed_feed(self._over_and_down(params, motion))
        yield from self._traverse({"z": 0.0})

    def _approach(self, center: Mapping[AxisName, float], clear_mm: float) -> Steps:
        """Fahre im Eilgang so weit heran, wie das Werkzeug den Messtaster nicht berühren kann.

        Es endet auf der Seite, auf der es beginnt. Näher als dort kommt es ihm unterwegs nirgends.
        """
        away = {axis: self._here[AXES.index(axis)] - center[axis] for axis in _ON_THE_TABLE}
        side = max(_ON_THE_TABLE, key=lambda axis: abs(away[axis]))
        if abs(away[side]) > clear_mm:
            beside = center[side] + math.copysign(clear_mm, away[side])
            yield from self._traverse({**center, side: beside})

    def _over_and_down(self, params: Mapping[str, Any], motion: Motion) -> Steps:
        """Fahre im Suchgang über den Messtaster und suche ihn dann nach unten.

        SAFETY: Nobody knows how long the tool really is. One that hangs lower than the tool setter
        even at the very top hit it from the side, in rapid.
        """
        too_long = (
            "Das Werkzeug stößt schon ganz oben seitlich an den Messtaster. Es ist zu lang, um "
            "darüberzufahren."
        )
        for axis in _ON_THE_TABLE:
            yield from self._pass(axis, params["at"][axis], motion, too_long)
        yield from self._touch("z", -1, motion, until=params["lowest_mm"])

    def _with_fixed_feed(self, steps: Steps) -> Steps:
        """Lass die Regler für den Vorschub nicht gelten, solange gesucht wird.

        SAFETY: At 200 % the axis would go on four times as far after the contact. At 0 % it would
        stay on the part. „Stopp“ stops it in any case.
        """
        yield from self._enter("M50 P0")
        yield from steps
        yield from self._enter("M50 P1")

    # ---- Fahrten -------------------------------------------------------------------------------

    @property
    def _here(self) -> Vector:
        return readings.commanded_position(self._driver.stat)

    def _touch(
        self, axis: AxisName, sign: int, motion: Motion, *, until: float | None = None
    ) -> Generator[None, None, float]:
        """Miss eine Fläche: schnell suchen, abheben, langsam suchen, abheben.

        SAFETY: Only the second contact counts, and only close to the first one. Otherwise the part
        is loose, or the signal was a disturbance.
        """
        index = AXES.index(axis)
        begins_at = self._here[index]
        wanted = begins_at + sign * motion.search_mm if until is None else until
        target = self._inside(axis, wanted)
        way, called = sign * (target - begins_at), self._cycle.called
        if way < _SHORTEST_SEARCH_MM:
            raise OperationError(
                f"Achse {axis.upper()} hat in dieser Richtung keinen Platz zum Suchen."
            )
        first = yield from self._search(axis, target, motion.fast_mm_min)
        if first is None:
            ends = " Dort endet der Verfahrweg." if target != wanted else ""
            raise OperationError(f"{called} hat auf {_mm(way)} mm nichts berührt.{ends}")
        yield from self._back_off(axis, first[index] - sign * motion.retract_mm, begins_at)
        further = self._inside(axis, first[index] + sign * _SEARCHES_FURTHER_MM)
        second = yield from self._search(axis, further, motion.fine_mm_min)
        if second is None or abs(second[index] - first[index]) > _AGREE_WITHIN_MM:
            raise OperationError(
                f"{called} hat beim zweiten Mal nicht an derselben Stelle ausgelöst. Sitzt alles "
                "fest, auch der Stecker?"
            )
        yield from self._back_off(axis, second[index] - sign * motion.retract_mm, begins_at)
        self._cycle.contacts.append(Contact(axis, sign, second))
        return second[index]

    def _search(
        self, axis: AxisName, target: float, feed_mm_min: float
    ) -> Generator[None, None, Vector | None]:
        """Fahre im Suchgang dorthin. Zurück kommt, wo der Taster auslöste, sonst ``None``.

        SAFETY: The target is absolute. All three coordinates stand in the line, for with a rotated
        zero point the way along one axis is one along two.
        """
        stat, index, here = self._driver.stat, AXES.index(axis), self._here
        if self._is_tripped:
            # SAFETY: LinuxCNC would report a contact at once, just where the axis stands.
            raise OperationError(f"{self._cycle.called} ist schon vor der Suche ausgelöst.")
        machine = [*here[:index], target, *here[index + 1 :]]
        place = Offsets.of(stat).work_position(machine)
        words = " ".join(f"{name}{value:.9f}" for name, value in zip("XYZ", place, strict=True))
        self.heads_to({axis: 1 if target > here[index] else -1})
        yield from self._travel(f"G38.3 {words} F{feed_mm_min:.9f}")
        if not stat.probe_tripped:
            return None
        contact = _vector(stat.probed_position)
        low, high = sorted((here[index], target))
        if not low - _ON_THE_WAY_WITHIN_MM <= contact[index] <= high + _ON_THE_WAY_WITHIN_MM:
            raise OperationError("LinuxCNC nennt eine Berührung, die nicht auf dem Weg liegt.")
        return contact

    def _back_off(self, axis: AxisName, wanted: float, begins_at: float) -> Steps:
        """Hebe ab, aber nie hinter die Stelle, an der es vor der Suche frei war.

        SAFETY: In a narrow slot the ball would hit the other wall, and in rapid.
        """
        here = self._here[AXES.index(axis)]
        yield from self._traverse({axis: min(wanted, begins_at, key=lambda to: abs(to - here))})
        yield from self._driver.wait_at_most(lambda: not self._is_tripped, _FREE_WITHIN_SECONDS)
        if self._is_tripped:
            raise OperationError(
                f"{self._cycle.called} ist nach dem Abheben noch ausgelöst. Klemmt er, oder hat "
                "sein Kabel einen Wackelkontakt?"
            )

    def _pass(self, axis: AxisName, target: float, motion: Motion, why: str | None = None) -> Steps:
        """Fahre an etwas vorbei. Auch das ist eine Suchfahrt: Löst er aus, ist etwas im Weg."""
        self._require_inside(axis, target)
        if abs(target - self._here[AXES.index(axis)]) < _ARRIVED_WITHIN_MM:
            return
        obstacle = yield from self._search(axis, target, motion.fast_mm_min)
        if obstacle is not None:
            raise OperationError(
                why
                or f"Auf dem Weg zur nächsten Stelle ist etwas im Weg, bei {axis.upper()} "
                f"{_mm(obstacle[AXES.index(axis)])} in Maschinenkoordinaten."
            )

    def _traverse(self, targets: Mapping[AxisName, float]) -> Steps:
        """Fahre im Eilgang zu diesen Maschinenkoordinaten."""
        words = " ".join(f"{axis.upper()}{place:.9f}" for axis, place in targets.items())
        self.heads_to({})
        yield from self._travel(f"G53 G0 {words}")
        for axis, place in targets.items():
            if abs(self._here[AXES.index(axis)] - place) > _ARRIVED_WITHIN_MM:
                raise OperationError(f"Achse {axis.upper()} ist nicht dort, wo sie sein sollte.")

    def _travel(self, line: str) -> Steps:
        yield from self._enter(line)
        self._begun()
        yield from self._driver.until_settled()

    # ---- Verfahrweg ----------------------------------------------------------------------------

    def _inside(self, axis: AxisName, place: float) -> float:
        """Nenne die nächste Stelle im Verfahrweg."""
        limits = self._driver.stat.axis[AXES.index(axis)]
        lowest = limits["min_position_limit"] + _INSIDE_THE_LIMIT_MM
        return max(lowest, min(place, limits["max_position_limit"] - _INSIDE_THE_LIMIT_MM))

    def _require_inside(self, axis: AxisName, place: float) -> None:
        if abs(self._inside(axis, place) - place) > _ARRIVED_WITHIN_MM:
            raise OperationError(
                f"Achse {axis.upper()} müsste dafür über das Ende ihres Verfahrwegs hinaus.",
                "limit_violation",
            )


def _feeler_of(kind: Kind) -> Feeler:
    return "toolsetter" if kind in _AT_THE_TOOLSETTER else "probe"


def _sign(direction: str) -> int:
    return 1 if direction == "plus" else -1


def _vector(values: Any) -> Vector:
    return float(values[0]), float(values[1]), float(values[2])


def _mm(value: float) -> str:
    return decimal_text(round(value, 2))
