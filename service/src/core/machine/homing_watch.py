"""Aufsicht über die Referenzfahrt (ADR-0025).

SAFETY: While homing LinuxCNC heeds no limit. It moves in several sections, and each of them ends
at the switch or only after twice the travel. A jammed switch, a loose wire or a chip is enough, and
the axis runs into her end stop. So every section ends here after the way it can reasonably need.

And LinuxCNC believes whatever trips. With a loose wire an axis counted as homed and stood 163 mm
away from where the screen showed her, and so did her limits. So the switch itself is watched too.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass

from core.machine.driver import OperationError, UnsafeStateError
from core.state_machine import AxisName

# Die Abschnitte aus home_state_t in homing.c von LinuxCNC 2.9.4. Vor jeder Bewegung wartet es
# 0,1 s, dafür steht jeweils die erste Zahl.
_LEAVES_HER_SWITCH = frozenset({4, 5})  # HOME_INITIAL_BACKOFF_START, HOME_INITIAL_BACKOFF_WAIT
# Jede Achse beginnt mit 6, auch eine auf ihrem Schalter. Sie kommt von dort erst zu 4.
_ABOUT_TO_SEARCH = 6  # HOME_INITIAL_SEARCH_START
_SEARCHES = frozenset({_ABOUT_TO_SEARCH, 7})  # HOME_INITIAL_SEARCH_WAIT
# Danach springt die Koordinate, und die Achse misst den Schaltpunkt noch einmal langsam. Hier zählt
# nur die Bewegung selbst, sonst zählte der Sprung mit.
_LEAVES_IT_AGAIN = frozenset({10, 14})  # HOME_FINAL_BACKOFF_WAIT, HOME_FALL_SEARCH_WAIT
_RETURNS_TO_IT = frozenset({12})  # HOME_RISE_SEARCH_WAIT
_STANDS_ON_IT = 9  # HOME_FINAL_BACKOFF_START
_STANDS_BESIDE_IT = 11  # HOME_RISE_SEARCH_START
_MEASURES_AGAIN = range(9, 15)

_SWITCHES_WITHIN_MM = 25.0
"""So nah am Schaltpunkt schaltet jeder übliche Schalter um."""
_REPEATS_WITHIN_MM = 0.25
"""So genau trifft jeder brauchbare Schalter seinen Punkt wieder. Gemessen waren es 0,09 mm."""
_REPORTED_WITHIN_SECONDS = 0.01
"""So spät meldet ihn ein träger Eingang. Beim schnellen Suchen macht das mehr aus."""
_BOUNCES_FOR_SECONDS = 0.05
"""So lange prellt ein Schalter höchstens nach."""


class WrongReferenceError(UnsafeStateError):
    """Eine Achse hat an der falschen Stelle referenziert. Ein Abbruch ändert daran nichts mehr.

    SAFETY: Whoever switches on again starts without any reference (E8).
    """


@dataclass(frozen=True)
class HomingRoom:
    """Wie weit eine Achse in der Referenzfahrt höchstens fährt und wo ihr Schalter liegt."""

    at_the_switch_mm: float
    """Während sie den Schalter verlässt und wieder anfährt."""
    to_the_switch_mm: float
    """Während sie ihn sucht."""
    same_point_mm: float
    """So weit liegen die beiden Messungen seines Schaltpunkts höchstens auseinander."""
    switch_at_mm: float
    """Diese Lage bekommt der Schaltpunkt, sobald LinuxCNC ihn zum ersten Mal sieht."""
    searches: int
    """In welche Richtung sie ihn sucht, 1 oder -1."""

    @classmethod
    def from_ini(cls, value: Callable[[str], float]) -> HomingRoom:
        """Lies es aus dem Abschnitt des Gelenks in der INI."""
        velocity = value("HOME_SEARCH_VEL")
        speed = abs(velocity)
        # Aus der Suche heraus bremst sie zweimal: hinter dem Schalter und nachdem er frei ist.
        run_out = speed**2 / (2 * value("MAX_ACCELERATION"))
        return cls(
            at_the_switch_mm=_SWITCHES_WITHIN_MM + 2 * run_out,
            to_the_switch_mm=value("MAX_LIMIT") - value("MIN_LIMIT") + _SWITCHES_WITHIN_MM,
            same_point_mm=_REPEATS_WITHIN_MM + speed * _REPORTED_WITHIN_SECONDS,
            switch_at_mm=value("HOME_OFFSET"),
            searches=1 if velocity > 0 else -1,
        )


@dataclass(frozen=True)
class HomingSample:
    """Was in einem Augenblick von einem Gelenk zu sehen ist."""

    state: int
    """``joint.N.home-state``"""
    is_tripped: bool
    """Ob LinuxCNC ihren Referenzschalter als ausgelöst sieht."""
    offset_mm: float
    """``joint.N.motor-offset``. Damit gibt LinuxCNC dem Schaltpunkt bei jeder Messung seine Lage,
    ohne dass sich die Achse bewegt."""
    place_mm: float
    """``joint.N.pos-cmd``"""


class HomingWatch:
    """Begleitet eine Referenzfahrt und weiß, wo jede Achse ihren Abschnitt begann."""

    def __init__(
        self, confirmed: Collection[AxisName], rooms: Mapping[AxisName, HomingRoom]
    ) -> None:
        self._confirmed = confirmed
        """Hier hat jemand nachgesehen, dass die Achse auf ihrem Schalter steht."""
        self._rooms = rooms
        self._left: set[AxisName] = set()
        self._began_at: dict[AxisName, float] = {}
        self._found_at: dict[AxisName, float] = {}
        self._last: dict[AxisName, HomingSample] = {}
        self._since: dict[AxisName, float] = {}
        """Seit wann der jetzige Abschnitt dauert."""
        self._first_offset: dict[AxisName, float] = {}

    def check(self, axis: AxisName, sample: HomingSample, now: float) -> None:
        """Beende die Referenzfahrt, wenn diese Achse anders fährt als angekündigt.

        :param now: Zeit in Sekunden, von wann ``sample`` ist
        """
        self._check_the_switch(axis, sample, now)
        self._check_the_way(axis, sample.state, sample.is_tripped, sample.place_mm)

    def _check_the_switch(self, axis: AxisName, sample: HomingSample, now: float) -> None:
        """Sieh nach, ob der Schalter wackelt, während LinuxCNC ihn misst."""
        room, name = self._rooms[axis], axis.upper()
        state, last = sample.state, self._last.get(axis)
        self._last[axis] = sample
        if last is None or last.state != state:
            self._since[axis] = now
            beyond = (sample.place_mm - room.switch_at_mm) * room.searches
            if state == _STANDS_BESIDE_IT and beyond > room.same_point_mm:
                raise _ended(
                    f"Der Referenzschalter der Achse {name} ging schon {_mm(beyond)} vor seinem "
                    "Schaltpunkt wieder aus.",
                    "Ist sein Kabel lose?",
                )
        if sample.is_tripped and now - self._since[axis] > _BOUNCES_FOR_SECONDS:
            if state == _STANDS_ON_IT and last is not None and not last.is_tripped:
                raise _ended(
                    f"Der Referenzschalter der Achse {name} ging aus und wieder an, obwohl sie "
                    "darauf stand.",
                    "Ist sein Kabel lose?",
                )
            if state == _STANDS_BESIDE_IT:
                raise _ended(
                    f"Der Referenzschalter der Achse {name} löste wieder aus, obwohl sie ihn "
                    "gerade verlassen hatte.",
                    "Ist sein Kabel lose?",
                )
        if state in _MEASURES_AGAIN:
            # Der erste Wert ist der richtige. Während des letzten kann die zweite Messung enden.
            self._first_offset.setdefault(axis, sample.offset_mm)
        elif axis in self._first_offset:
            apart = abs(sample.offset_mm - self._first_offset.pop(axis))
            if apart > room.same_point_mm:
                raise WrongReferenceError(
                    f"Der Referenzschalter der Achse {name} löste an zwei Stellen aus, "
                    f"{_mm(apart)} auseinander. Sie wäre falsch referenziert, die Maschine wird "
                    "ausgeschaltet. Ist sein Kabel lose?"
                )

    def _check_the_way(self, axis: AxisName, state: int, is_tripped: bool, place: float) -> None:
        """Sieh nach, wohin und wie weit sie in diesem Abschnitt fährt."""
        room, name = self._rooms[axis], axis.upper()
        if state in _LEAVES_HER_SWITCH:
            if axis not in self._confirmed:
                # SAFETY: The service has asked before the start, but a homing takes minutes. The
                # switch of X tripped while Z was still moving, and X ran 800 mm the other way.
                raise _ended(
                    f"Der Referenzschalter der Achse {name} hat ausgelöst, bevor sie an der Reihe "
                    "war.",
                    "Bitte nachsehen, ob sie wirklich darauf steht.",
                )
            self._left.add(axis)
        elif (
            state in _SEARCHES
            and axis in self._confirmed
            and axis not in self._left
            and not (state == _ABOUT_TO_SEARCH and is_tripped)
        ):
            # SAFETY: She stands on her switch, and it is open. She would run into her end stop.
            raise _ended(
                f"Achse {name} soll auf ihrem Referenzschalter stehen, aber er ist frei.",
                "Bitte Schalter und Kabel prüfen.",
            )

        if state in _LEAVES_HER_SWITCH | _SEARCHES:
            way = abs(place - self._began_at.setdefault(axis, place))
        elif state in _LEAVES_IT_AGAIN | _RETURNS_TO_IT:
            way = abs(place - self._found_at.setdefault(axis, place))
        else:
            return
        if state in _LEAVES_HER_SWITCH | _LEAVES_IT_AGAIN:
            if way > room.at_the_switch_mm:
                raise _ended(
                    f"Achse {name} ist {room.at_the_switch_mm:.0f} mm von ihrem Referenzschalter "
                    "weggefahren, und er ist noch immer ausgelöst.",
                    "Klemmt er, oder ist er falsch angeschlossen?",
                )
        elif state in _RETURNS_TO_IT or axis in self._left:
            if way > room.at_the_switch_mm:
                raise _ended(
                    f"Achse {name} fand ihren Referenzschalter nicht wieder, der eben noch "
                    "ausgelöst war.",
                    "Ist sein Kabel lose?",
                )
        elif way > room.to_the_switch_mm:
            raise _ended(
                f"Achse {name} hat auf ihrem ganzen Verfahrweg keinen Referenzschalter gefunden.",
                "Bitte nachsehen, wo sie steht.",
            )


def _mm(length: float) -> str:
    return f"{length:.1f} mm".replace(".", ",")


def _ended(what: str, advice: str) -> OperationError:
    return OperationError(f"{what} Die Referenzfahrt ist abgebrochen. {advice}")
