"""Womit Z genullt ist, und ob dieses Werkzeug für LinuxCNC noch so lang ist (ADR-0030)."""

from __future__ import annotations

import json
import random
from dataclasses import asdict

import pytest

from core.tool_data import ToolData
from core.zero_points import ZeroPoints, origin_number
from core.zeroed_with import (
    MOST,
    ZeroedWith,
    accept,
    doubt_about_z,
    new_length,
    shortened,
    with_new,
)

_G54 = ZeroedWith(1, -86.25, 2, 36.25)
_G55 = ZeroedWith(2, -50.0, 5, 40.0)
_ZERO = ZeroPoints({5223: -86.25, 5243: -50.0})


def _tools(**lengths: float) -> dict[int, ToolData]:
    return {int(name[1:]): ToolData(int(name[1:]), mm, 6.0) for name, mm in lengths.items()}


@pytest.mark.parametrize(
    ("length_mm", "expected"),
    [(36.25, []), (35.8, []), (35.7, [35.7]), (30.0, [30.0]), (-3.0, [-3.0]), (50.0, [])],
)
def test_only_a_tool_that_became_shorter_goes_too_deep(
    length_mm: float, expected: list[float]
) -> None:
    """# SAFETY: Mit 30 statt 36,25 mm fuhr das nächste Programm 6,25 mm zu tief (B-311). Wer einen
    abgenutzten Fräser nachstellt, will genau das, und länger heißt in der Luft."""
    found = shortened([_G54], _ZERO, _tools(t2=length_mm), [1])
    assert [one.length_mm for one in found] == expected
    assert [one.deeper_mm for one in found] == [pytest.approx(36.25 - mm) for mm in expected]


def test_it_is_about_the_zero_points_the_program_uses() -> None:
    known, tools = [_G54, _G55], _tools(t2=30.0, t5=10.0)
    for systems in ([1], [2], [2, 1], [3], []):
        found = shortened(known, _ZERO, tools, systems)
        assert [one.zeroed.system for one in found] == [n for n in systems if n != 3]
    # Steht es nicht mehr in der Tabelle, sperrt schon das den Start, oder niemand benutzt es.
    assert shortened(known, _ZERO, _tools(t5=40.0), [1, 2]) == ()


def test_it_counts_while_the_zero_point_does() -> None:
    """Wer danach mit etwas anderem nullt oder eine Zahl eingibt, meint nicht mehr dieses
    Werkzeug. Nimmt er das zurück, gilt wieder die Notiz von davor."""
    tools = _tools(t2=30.0, t5=40.0)
    known = with_new((_G54,), ZeroedWith(1, -91.0, 5, 40.0))
    assert shortened(known, ZeroPoints({5223: -91.0}), tools, [1]) == ()
    assert shortened(known, ZeroPoints({5223: -91.5}), tools, [1]) == ()
    (again,) = shortened(known, _ZERO, tools, [1])
    assert again.zeroed == _G54
    # Auf der Platte stehen sechs Stellen.
    assert shortened(known, ZeroPoints({5223: -86.2500004}), tools, [1]) == (again,)


def test_the_last_word_counts_at_the_same_height() -> None:
    other = ZeroedWith(1, -86.25, 5, 40.0)
    assert with_new((_G54, _G55), other) == (other, _G55)
    known: tuple[ZeroedWith, ...] = ()
    for number in range(MOST + 5):
        known = with_new(known, ZeroedWith(1, -float(number), 2, 36.25))
    assert len(known) == MOST
    assert known[0].origin_mm == -float(MOST + 4)


def test_what_somebody_has_confirmed_is_the_length_from_now_on() -> None:
    """Unter derselben Nummer steckt ein anderer Fräser. Wird es noch kürzer, fragt es wieder."""
    known, tools = (_G54, _G55), _tools(t2=30.0, t5=10.0)
    confirmed = accept(known, shortened(known, _ZERO, tools, [1]))
    assert confirmed == (ZeroedWith(1, -86.25, 2, 30.0), _G55)
    assert shortened(confirmed, _ZERO, tools, [1]) == ()
    assert shortened(confirmed, _ZERO, _tools(t2=20.0), [1]) != ()


@pytest.mark.parametrize(
    ("in_force_mm", "length_mm", "counts"),
    [
        (36.25, 30.0, False),
        # Wer einen abgenutzten Fräser nachstellt, will genau das. Gezählt wird ab dem Nullen: In
        # zwei Schritten, erst wenig und dann der Rest, galt auch die viel kürzere (B-377).
        (36.25, 35.8, True),
        (35.8, 35.7, False),
        (35.8, 30.0, False),
        # Mit der längeren steht die Spitze nie tiefer als angezeigt.
        (36.25, 43.0, True),
        (30.0, 36.0, True),
        (20.0, 30.0, True),
        (43.0, 36.25, True),
    ],
)
def test_the_longer_one_counts_until_z_is_set_anew(
    in_force_mm: float, length_mm: float, counts: bool
) -> None:
    """# SAFETY: Die Länge steckt im Nullpunkt von Z. Gälte eine kürzere, stünde die Spitze im Teil,
    während der Bildschirm Z 5 zeigt."""
    change = new_length((_G54,), _ZERO, 2, in_force_mm, length_mm)
    assert change.counts is counts
    fits = abs(length_mm - 36.25) <= 0.5
    assert change.zeroed == (() if fits else (_G54,))
    assert change.is_harmless is (counts and fits)


@pytest.mark.parametrize(
    ("zero", "tool", "counts"),
    [
        # Womit Z genullt ist, weiß niemand: getippt, von einem Programm, oder mit G92 verschoben.
        ({5223: -99.0}, 2, False),
        ({5223: -86.25, 5213: 3.0}, 5, False),
        ({5223: 0.0, 5213: 3.0}, 2, False),
        # Mit einem anderen, oder noch nie.
        ({5223: -86.25}, 5, True),
        ({5223: 0.0}, 2, True),
    ],
)
def test_nobody_knows_is_no_reason_to_go_deeper(
    zero: dict[int, float], tool: int, counts: bool
) -> None:
    """# SAFETY: Mit „G10 L20 P1 Z0“ in MDI genullt, galt die kürzere Länge sofort (B-377)."""
    change = new_length((_G54,), ZeroPoints(zero), tool, 40.0, 30.0)
    assert change.counts is counts
    assert new_length((_G54,), ZeroPoints(zero), tool, 40.0, 39.6).counts
    if not counts:
        assert change.text.startswith(
            "T2 ist jetzt 30 mm lang. Womit Z in G54 genullt ist, weiß hier aber niemand."
            if 5213 not in zero or tool != 5
            else "T5 ist jetzt 30 mm lang. Womit Z in G54 genullt ist, weiß hier aber niemand."
        )


def test_it_is_about_the_system_that_is_in_force() -> None:
    """In G54 weiß es jeder, in G56 niemand, und gerade gilt G56."""
    zero = ZeroPoints({5223: -86.25, 5263: -70.0})
    known = (ZeroedWith(1, -86.25, 99, 89.5),)
    assert new_length(known, zero, 2, 40.0, 30.0).counts
    change = new_length(known, zero.with_system(3), 2, 40.0, 30.0)
    assert not change.counts
    assert "Womit Z in G56 genullt ist, weiß hier aber niemand." in change.text


def test_every_system_that_does_not_fit_any_more_is_named() -> None:
    """# SAFETY: In G55 ist Z mit T2 genullt, gerade gilt G54. „G55 G0 Z5“ ging 4 mm in das Teil,
    und niemand hatte G55 genannt (B-377)."""
    known = (ZeroedWith(1, -86.25, 99, 89.5), ZeroedWith(2, -50.0, 2, 36.25))
    change = new_length(known, _ZERO, 2, 36.25, 30.0)
    assert (change.counts, change.is_harmless) == (False, False)
    assert change.text == (
        "T2 ist jetzt 30 mm lang. Z ist aber in G55 mit 36,25 mm genullt. Damit die Spitze nicht "
        "zu tief steht, rechnet die Steuerung vorerst mit 36,25 mm weiter. Bitte unter "
        "„Werkzeuge“ angeben, was wirklich in der Spindel steckt, und danach dort Z neu setzen."
    )
    change = new_length(known, _ZERO, 2, 36.25, 41.0)
    assert (change.counts, change.is_harmless) == (True, False)
    assert change.text == (
        "T2 ist jetzt 41 mm lang, und so rechnet die Steuerung ab sofort. Z ist damit aber in G55 "
        "mit 36,25 mm genullt. Ist es noch derselbe Fräser, dort bitte neu setzen."
    )
    # Niemand nullt dort mit T5, und was es nicht mehr gibt, hält nichts auf.
    assert new_length(known, _ZERO, 5, 40.0, 30.0).is_harmless
    gone = ZeroPoints({5223: -86.25, 5243: -51.0})
    assert new_length(known, gone, 2, 36.25, 30.0).is_harmless
    known = (_G54, ZeroedWith(2, -50.0, 2, 41.0))
    change = new_length(known, _ZERO, 2, 36.25, 30.0)
    assert "Z ist aber in G54 mit 36,25 mm und in G55 mit 41 mm genullt. Damit" in change.text


@pytest.mark.parametrize(
    ("tool", "in_force_mm", "table", "expected"),
    [
        (2, 36.25, {"t2": 30.0}, None),
        (2, 35.8, {}, None),
        (2, 30.0, {}, (30.0, 6.25, "6,25 mm tiefer")),
        (2, 50.0, {}, (50.0, -13.75, "13,75 mm höher")),
        # Ohne Längenkorrektur steht jede Spitze tiefer.
        (2, 0.0, {"t2": 36.25}, (0.0, 36.25, "36,25 mm tiefer")),
        # Auch T5 kommt falsch heraus, wenn die Länge von T2 nicht gestimmt hat.
        (5, 40.0, {"t2": 30.0, "t5": 40.0}, (30.0, 6.25, "6,25 mm tiefer")),
        (5, 40.0, {"t2": 36.25, "t5": 40.0}, None),
        (5, 40.0, {"t5": 40.0}, None),
    ],
)
def test_somebody_sees_that_z_does_not_fit(
    tool: int,
    in_force_mm: float,
    table: dict[str, float],
    expected: tuple[float, float, str] | None,
) -> None:
    """# SAFETY: Bei einem Programm fragt die Startprüfung. In MDI fragt niemand, und auf dem
    Bildschirm stand Z 5 (B-377)."""
    doubt = doubt_about_z((_G54, _G55), _ZERO, tool, in_force_mm, _tools(**table))
    if expected is None:
        assert doubt is None
        return
    length_mm, deeper_mm, says = expected
    assert doubt is not None
    assert (doubt.length_mm, doubt.deeper_mm) == (length_mm, pytest.approx(deeper_mm))
    assert says in doubt.text
    assert doubt.as_document() == {
        "tool": 2,
        "zeroed_length_mm": 36.25,
        "length_mm": length_mm,
    }


def test_about_another_zero_point_nobody_says_anything() -> None:
    """Gefragt ist das geltende System. Und mit einer Verschiebung liegt die Null woanders."""
    for system, expected in ((1, _G54), (2, None), (3, None)):
        doubt = doubt_about_z((_G54, _G55), _ZERO.with_system(system), 2, 30.0, {})
        assert (None if doubt is None else doubt.zeroed) == expected
    shifted = ZeroPoints({**_ZERO.values, 5213: 3.0})
    assert doubt_about_z((_G54,), shifted, 2, 30.0, {}) is None


class _Workshop:
    """Zwei Fräser, drei Teile und jemand, der nullt, misst, einträgt und wechselt.

    Er weiß nicht, was der Service weiß, nur wie lang die Fräser wirklich sind.
    """

    def __init__(self, chance: random.Random) -> None:
        self._chance = chance
        self._real = {tool: round(chance.uniform(30.0, 60.0), 3) for tool in (1, 2)}
        # Wie viele Tabellen ist auch diese am Anfang falsch.
        self._table = {
            tool: round(length + chance.choice((0.0, chance.uniform(-12.0, 12.0))), 3)
            for tool, length in self._real.items()
        }
        self._top_of = {system: chance.uniform(-150.0, -100.0) for system in (1, 2, 3)}
        self._origins: dict[int, float] = {}
        self._set_with: dict[int, tuple[int, float]] = {}
        self.lowered_mm = 0.0
        """So viel tiefer als beim Nullen kam die Spitze durch eine Zahl in der Tabelle allein."""
        self._known: tuple[ZeroedWith, ...] = ()
        self._system, self._tool, self._in_force = 1, 1, self._table[1]

    def goes_on(self) -> None:
        """Tu irgendetwas davon."""
        what = self._chance.random()
        if what < 0.2:
            touches_at = self._top_of[self._system] + self._real[self._tool]
            origin = self._origins[self._system] = touches_at - self._in_force
            zeroed = ZeroedWith(self._system, origin, self._tool, self._in_force)
            self._known = with_new(self._known, zeroed)
            self._set_with[self._system] = self._tool, self._in_force
        elif what < 0.4:
            self._system = self._chance.choice((1, 2, 3))
        elif what < 0.7:
            self._measures(self._chance.choice((self._tool, 1, 2)))
        else:
            self._tool = self._chance.choice((1, 2))
            self._in_force = self._table[self._tool]

    def _measures(self, tool: int) -> None:
        """Trag die wirkliche Länge ein, manchmal in kleinen Schritten."""
        by_mm = self._real[tool] - self._table[tool]
        if self._chance.random() < 0.4:
            by_mm = max(-0.45, min(0.45, by_mm))
        was, now = self._table[tool], round(self._table[tool] + by_mm, 3)
        self._table[tool] = now
        if tool == self._tool and self._in_force == was != now:
            change = new_length(self._known, self._zero, tool, was, now)
            self._in_force = now if change.counts else was
            if self._in_force < was:
                zeroed_at = [mm for by, mm in self._set_with.values() if by == tool]
                self.lowered_mm = max([self.lowered_mm, *(mm - now for mm in zeroed_at)])

    @property
    def _zero(self) -> ZeroPoints:
        origins = {origin_number(system, 2): z for system, z in self._origins.items()}
        return ZeroPoints(origins).with_system(self._system)

    @property
    def deeper_mm(self) -> float:
        """Um so viel steht die Spitze tiefer, als auf dem Bildschirm steht."""
        if self._system not in self._origins:
            return 0.0
        top_mm, real_mm = self._top_of[self._system], self._real[self._tool]
        return top_mm + real_mm - self._origins[self._system] - self._in_force

    @property
    def everything_is_measured(self) -> bool:
        """Was noch niemand gemessen hat, kann auch der Service nicht wissen."""
        return self._table == self._real

    @property
    def says_something(self) -> bool:
        """Melde, ob der Bildschirm sagt, dass Z nicht passt."""
        tools = _tools(t1=self._table[1], t2=self._table[2])
        doubt = doubt_about_z(self._known, self._zero, self._tool, self._in_force, tools)
        return doubt is not None


def test_the_tip_is_never_deeper_than_shown_without_a_word() -> None:
    """# SAFETY: In jeder Reihenfolge, in jedem System und in beliebig vielen Schritten (B-377)."""
    warned = 0
    for seed in range(600):
        workshop = _Workshop(random.Random(seed))
        for _ in range(40):
            workshop.goes_on()
            if not workshop.everything_is_measured:
                continue
            deeper_mm, says = workshop.deeper_mm, workshop.says_something
            assert says or deeper_mm < 0.502, seed
            assert not says or abs(deeper_mm) > 0.498, seed
            warned += says
        assert workshop.lowered_mm < 0.502, seed
    assert warned > 500


def test_it_outlives_the_service() -> None:
    document = json.loads(json.dumps(asdict(_G54)))
    assert ZeroedWith.from_document(document) == _G54
