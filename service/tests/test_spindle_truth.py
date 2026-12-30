"""Was die Startprüfung über die Spindel sagt, gegen das, was LinuxCNC wirklich täte.

``rs274`` ist der Interpreter von LinuxCNC als eigenes Programm. Er nennt jeden Befehl an die
Maschine der Reihe nach, auch wenn er mit Fräserradiuskorrektur Fahrten zurückhält, wenn ein
Programm springt und wenn ``M73`` eine alte Drehzahl zurückholt. Mehrmals ließ die Startprüfung
gerade dort einen Fräser ohne Frage durch, der stand oder lief wie der vorige (B-235, B-241, B-242,
B-247, B-260, B-269). Was er nicht ansah, fand er nicht: zwei Lücken in einer Pause (B-284), eine
Drehzahl für eine Spindel, die jemand von Hand eingeschaltet hat, und die aus MDI (B-287).
"""

from __future__ import annotations

import multiprocessing
import os
import random
import re
import shutil
import subprocess
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from core.preview.interpreter import interpret
from core.preview.job import (
    PARAMETER_FILE,
    PROGRAM_FILE,
    Dynamics,
    PreviewError,
    PreviewJob,
    StartState,
    Summary,
)
from core.preview.spindle_watch import MOST_PLACES
from core.simulator import linuxcnc_available
from core.tool_data import ToolData

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

_PROGRAMS = 800
_TOOLS = (1, 5, 7)
_START = (5.0, 5.0, -5.0)
_FROM_MDI = 777.0
"""Diese Drehzahl gilt beim Start noch. Die Vorschau weiß nichts von ihr."""
_CALL = re.compile(r"^\s*\d+ +N\S* +([A-Z_]+)\((.*)\)\s*$")
_COMMENT = re.compile(r'"L(\d+)(?: S(\d+))?(?: D(\d))?')
_TURNS = re.compile(r"M([34])(?!\d)")
_STOPS = re.compile(r"M(?:5|6|72)(?!\d)")
_PAUSES = ("M0", "M1", "M60")
_WAIT = "M66 P0 L3 Q0.1"
_COMPENSATES = re.compile(r"G4[12]")


class _Writer:
    """Würfelt ein Programm: Fahrten, Spindel, Werkzeuge, Schleifen, Unterprogramme und Radius-
    korrektur, bunt gemischt. Manche Drehzahl kommt mehrmals vor, auch für andere Werkzeuge."""

    def __init__(self, seed: int) -> None:
        self._dice = dice = random.Random(seed)
        self.lines: list[tuple[str, int | None]] = [("G21 G90 F500", None)]
        """Jede Zeile und die Drehzahl, die sie nennt."""
        self._names = 0
        self._speeds = [900]
        self._compensates = self._comes_from_compensation = False
        self._keeps_modes = dice.random() < 0.4
        self._subs: list[str] = []
        for number in range(dice.randint(0, 2)):
            self._write(f"o<sub{number}> sub")
            if dice.random() < 0.6:
                self._write("M73")
            self._body(dice.randint(1, 6), depth=1, is_sub=True)
            self._end_compensation()
            self._write(f"o<sub{number}> endsub")
            self._subs.append(f"o<sub{number}> call")
        if dice.random() < 0.7:
            self._name_speed("M3")
        self._body(dice.randint(4, 14), depth=0)
        self._end_compensation()
        self._write("M2")

    def _write(self, code: str, speed: int | None = None) -> None:
        if _WAIT in code and (self._compensates or self._comes_from_compensation):
            # Mit Radiuskorrektur wartet LinuxCNC nicht. Gleich danach fragt es die Maschine, wo sie
            # steht, und ``rs274`` nicht: Dort zöge ein Weg gerade nach oben noch zur Seite.
            code = code.replace(_WAIT, "").strip() or "M8"
        self._comes_from_compensation = code == "G40" or (
            self._comes_from_compensation and " X" not in code
        )
        self.lines.append((code, speed))

    def _body(self, count: int, *, depth: int, is_sub: bool = False) -> None:
        dice = self._dice
        for _ in range(count):
            chance = dice.random()
            if chance < 0.42:
                self._move()
            elif chance < 0.64:
                self._switch()
            elif chance < 0.70:
                if dice.random() < 0.4:
                    self._write_everything_at_once()
                    continue
                waits = [_WAIT, _WAIT, f"{_WAIT} M5", f"{_WAIT} M4"]
                self._write(dice.choice([*_PAUSES, "M8", "G4 P0.1", *waits]))
            elif chance < 0.76 and not self._compensates:
                self._write(dice.choice(["G41.1 D1", "G42.1 D1"]))
                self._compensates = True
                self._write(f"G1 {self._place()}")
            elif chance < 0.80:
                self._end_compensation()
            elif chance < 0.90 and not self._compensates:
                self._change_tool()
            elif chance < 0.95 and depth < 2:
                self._loop(depth, is_sub=is_sub)
            elif self._compensates or is_sub:
                self._move()
            elif self._subs and dice.random() < 0.7:
                self._write(dice.choice(self._subs))
            elif self._keeps_modes:
                self._write("M70")
                self._body(dice.randint(1, 3), depth=2, is_sub=is_sub)
                self._end_compensation()
                self._write("M72")

    def _write_everything_at_once(self) -> None:
        """Ein Satz kann warten, wechseln, schalten und noch einmal warten."""
        dice, words = self._dice, list[str]()
        if dice.random() < 0.7:
            words.append(_WAIT)
        if dice.random() < 0.4 and not self._compensates:
            words.append(f"T{dice.choice(_TOOLS)} M6")
        if dice.random() < 0.6:
            words.append(dice.choice(["M3", "M4", "M5"]))
        if dice.random() < 0.6:
            words.append(dice.choice(_PAUSES))
        if dice.random() < 0.6:
            self._name_speed(" ".join(words))
        else:
            self._write(" ".join(words) or "M8")

    def _place(self) -> str:
        return f"X{self._dice.randrange(0, 100, 10)} Y{self._dice.randrange(0, 100, 10)}"

    def _move(self) -> None:
        depth = f"Z-{self._dice.randint(6, 40)}"
        choices = [f"G1 {self._place()}"] * 4 + [f"G1 {depth}", f"G1 {self._place()} {depth}"]
        self._write(self._dice.choice([*choices, f"G0 {self._place()}", f"G0 {depth}"]))

    def _switch(self) -> None:
        dice, chance = self._dice, self._dice.random()
        if chance < 0.4:
            self._name_speed(dice.choice(["M3", "M4", ""]))
        elif chance < 0.5:
            self._write("S0", 0)
        elif chance < 0.7:
            self._write(dice.choice(["M3", "M4"]))
        else:
            self._write(dice.choice(["M5", "M5", f"M5 G1 {self._place()}"]))

    def _name_speed(self, code: str) -> None:
        dice = self._dice
        if dice.random() < 0.7:
            self._speeds.append(self._speeds[-1] + 1)
        speed = dice.choice(self._speeds[-3:])
        words = [f"S{speed}"] * 8 + [f"S[{speed - 1}+1]", f"S FIX[{speed}.5]"]
        self._write(f"{dice.choice(words)} {code}".strip(), speed)

    def _change_tool(self) -> None:
        tool, chance = self._dice.choice(_TOOLS), self._dice.random()
        if chance < 0.2:
            self._name_speed(f"T{tool} M6{self._dice.choice(['', ' M3', ' M4', f' {_WAIT}'])}")
            return
        if chance < 0.4:
            self._name_speed("")
        self._write(f"T{tool} M6{f' {_WAIT}' if chance > 0.9 else ''}")

    def _loop(self, depth: int, *, is_sub: bool) -> None:
        self._names += 1
        name, before = f"o{100 + self._names}", self._compensates
        self._write(f"{name} repeat [{self._dice.randint(2, 3)}]")
        self._body(self._dice.randint(1, 5), depth=depth + 1, is_sub=is_sub)
        if not before:
            self._end_compensation()
        self._write(f"{name} endrepeat")

    def _end_compensation(self) -> None:
        if self._compensates:
            self._write("G40")
            self._compensates = False


@dataclass
class _Stop:
    """Einmal steht sie, seit einem Satz, der sie ausschaltet."""

    since: set[int | None]
    """Dort ging sie aus. ``None``: am Ende eines Unterprogramms mit ``M73``."""
    passed: set[int]
    """Diese Zeilen kommen bis zum ersten Schnitt. „Ab hier“ darf jede davon heißen. Mit Radius-
    korrektur auch jede danach: Welche von mehreren Fahrten zuerst kam, weiß dann niemand."""
    cuts: bool = False


@dataclass
class _Truth:
    """Was die Maschine täte. Zu jeder Frage die Zeilen, in denen es so ist."""

    off: list[_Stop] = field(default_factory=list)
    off_from_start: set[int] = field(default_factory=set)
    standing: set[int] = field(default_factory=set)
    carried: dict[tuple[int, float], set[int]] = field(default_factory=lambda: defaultdict(set))
    """Je Werkzeugwechsel und Drehzahl. Auch wo sie damit eingeschaltet wird, darf dort stehen."""
    turned: dict[int, set[int]] = field(default_factory=lambda: defaultdict(set))
    """Je Werkzeugwechsel, wo sie in der Richtung des vorigen dreht."""
    unnamed: set[int] = field(default_factory=set)
    """Hier dreht sie, bevor das Programm überhaupt eine Drehzahl nennt."""
    speeds: set[float] = field(default_factory=set)
    """Womit sie sich dreht, soweit es das Programm genannt hat."""


def _calls(lines: list[tuple[str, int | None]], directory: Path) -> list[tuple[str, ...]] | None:
    """Lass ``rs274`` das Programm lesen, ``None``, wenn es fehlerhaft ist.

    Ein Kommentar in jeder Zeile sagt, welche gerade dran ist. Auch ihn hält LinuxCNC zurück.
    """
    program = directory / "program.ngc"
    marked = [
        code
        if code.startswith("o")
        else f"{code} (L{number}{'' if speed is None else f' S{speed}'}{_direction_in(code)})"
        for number, (code, speed) in enumerate(lines, start=1)
    ]
    begin = f"S{_FROM_MDI:.0f}\nG0 X5 Y5 Z-5\n"
    program.write_text(begin + "\n".join(marked) + "\n", encoding="utf-8")
    table = directory / "tool.tbl"
    table.write_text("".join(f"T{tool} P{n} Z0 D6 ;\n" for n, tool in enumerate(_TOOLS, start=1)))
    output = subprocess.run(
        ["rs274", "-g", "-t", str(table), str(program)],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "HOME": str(directory)},
    ).stdout
    if "PROGRAM_END" not in output:
        return None
    return [call.groups() for call in map(_CALL.match, output.splitlines()) if call is not None]


def _direction_in(code: str) -> str:
    found = _TURNS.search(code)
    return "" if found is None else f" D{found[1]}"


def _follow(
    calls: list[tuple[str, ...]], lines: list[tuple[str, int | None]], *, is_on: bool
) -> _Truth:
    """Spiele die Befehle nach. ``is_on`` heißt, dass die Spindel beim Start schon läuft."""
    truth, line, place = _Truth(), 0, _START
    has_switched = is_unused = has_turned = compensates = waits = False
    speed, latest, tool, selected = 0.0, 0.0, 0, 0
    changes, direction = 0, "3"
    on_line, switched_on = 0, defaultdict[tuple[int, float], set[int]](set)
    """Wo sie zuletzt eingeschaltet wurde, und wo je Werkzeugwechsel und Drehzahl."""
    named, own = set[float](), set[float]()
    """Alle genannten, und die für das Werkzeug in der Spindel."""
    own_directions = set[str]()
    named_here: tuple[set[float], set[str]] = set(), set()
    """Beides aus der Zeile, die gerade dran ist."""
    waiting: float | None = None
    """Vor dem Wechsel genannt und unbenutzt. Zählt, bis dieses Werkzeug eine eigene hat."""

    def time_passes() -> None:
        """Merke dir, wenn sie sich dabei dreht, wie es für ein anderes Werkzeug gemeint war."""
        nonlocal is_unused, has_turned
        if not is_on:
            return
        has_turned = True
        is_unused = is_unused and speed != latest
        if speed == waiting:
            own.add(speed)
        if speed in named:
            truth.speeds.add(speed)
        if speed == 0.0 and speed in named:
            return
        if has_switched and direction not in own_directions:
            truth.turned[changes].add(line)
        if has_switched and speed not in named:
            truth.unnamed.add(line)
        if speed in named and speed not in own:
            truth.carried[changes, speed] |= {line, *switched_on[changes, speed]}

    def stops() -> None:
        nonlocal is_on, has_switched
        # „T5 M6 M3“ schaltet zuletzt ein. Geht sie danach aus, war es das Ende mit M73.
        is_word = _STOPS.search(lines[line - 1][0]) is not None and on_line != line
        since: set[int | None] = {line if is_word else None}
        if truth.off and not (is_on and has_turned):
            # Sie stand schon, oder sie war nur an, ohne dass Zeit verging.
            since = truth.off[-1].since | (since if is_on else set())
        truth.off.append(_Stop(since, {line} if is_word else set()))
        is_on, has_switched = False, True

    for name, arguments in calls:
        if name == "COMMENT":
            comment = _COMMENT.match(arguments)
            if comment is not None:
                line = int(comment[1])
                named_here = {float(comment[2])} if comment[2] else set(), {*(comment[3] or "")}
                if comment[2] is not None:
                    latest, is_unused, waiting = float(comment[2]), True, None
                    named.add(latest)
                own |= named_here[0]
                own_directions |= named_here[1]
                compensates = _COMPENSATES.search(code := lines[line - 1][0]) is not None or (
                    compensates and "G40" not in code
                )
                if truth.off and (compensates or not truth.off[-1].cuts):
                    truth.off[-1].passed.add(line)
                # Das meldet ``rs274`` nicht. LinuxCNC wartet nach dem S und vor allem anderen.
                waits = _WAIT in code and comment[2] is not None
                if _WAIT in code and not waits:
                    time_passes()
        elif name == "SET_SPINDLE_SPEED":
            speed = float(arguments.split(",")[1])
            if waits:
                time_passes()
                waits = False
        elif name.startswith("START_SPINDLE"):
            has_turned = has_turned and is_on
            is_on = has_switched = True
            direction = "4" if "COUNTER" in name else "3"
            if direction in named_here[1]:
                on_line = line
                switched_on[changes, speed].add(line)
        elif name == "STOP_SPINDLE_TURNING":
            stops()
        elif name == "SELECT_TOOL":
            selected = int(arguments)
        elif name == "CHANGE_TOOL":
            if selected != tool:
                waiting = latest if is_unused else None
                own, own_directions = {*named_here[0]}, {*named_here[1]}
                changes += 1
            tool = selected
            stops()
        elif name in {"DWELL", "PROGRAM_STOP", "OPTIONAL_PROGRAM_STOP"}:
            time_passes()
        elif name in {"STRAIGHT_FEED", "ARC_FEED", "STRAIGHT_TRAVERSE"}:
            numbers = [float(number) for number in arguments.split(",")]
            is_arc, begin = name == "ARC_FEED", place
            place = (numbers[0], numbers[1], numbers[5 if is_arc else 2])
            sideways = is_arc or max(abs(place[0] - begin[0]), abs(place[1] - begin[1])) > 1e-3
            rises = place[2] - begin[2]
            if line == 0 or not (sideways or abs(rises) > 1e-3):
                continue  # Die Fahrt zum Start, oder es bewegt sich nichts.
            feeds = name != "STRAIGHT_TRAVERSE"
            time_passes()
            if not is_on and feeds and (sideways or rises < 0):
                if has_switched:
                    truth.off[-1].cuts = True
                    truth.off[-1].passed.add(line)
                else:
                    truth.off_from_start.add(line)
            elif is_on and speed == 0.0 and speed in named and feeds:
                truth.standing.add(line)
    return truth


def _summary(text: str) -> Summary | None:
    """Rechne die Vorschau wie der Service, aber ohne eigenen Dienst. Jede braucht einen neuen
    Prozess, denn LinuxCNC legt seine Werkzeugdaten darin nur einmal an."""
    job = PreviewJob(
        "part.ngc",
        text.encode(),
        start=StartState(_START),
        tools=tuple(ToolData(tool, 0.0, 6.0) for tool in _TOOLS),
        dynamics=Dynamics(),
    )
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        (directory / PROGRAM_FILE).write_bytes(job.program)
        (directory / PARAMETER_FILE).write_bytes(job.parameters)
        try:
            return interpret(job, directory)[1]
        except PreviewError:
            return None


def _compared(one: Summary, truth: _Truth, by_hand: _Truth) -> tuple[list[str], list[str]]:
    """Nenne, was die Startprüfung verschweigt, und was sie ohne Grund fragt. In ``by_hand`` lief
    die Spindel beim Start schon."""
    stops, stops_by_hand = ([stop for stop in each.off if stop.cuts] for each in (truth, by_hand))
    silent, needless = list[str](), list[str]()
    for name, found, places in (
        ("steht", one.spindle_off_lines, stops),
        ("steht beim Start", one.spindle_off_from_start_line, truth.off_from_start),
        ("S0", one.standing_spindle_line, truth.standing),
        ("alte Drehzahl", one.carried_speeds, truth.carried),
        ("alte Richtung", one.carried_direction_lines, truth.turned),
        ("ohne Drehzahl", one.spindle_speed_line, truth.unnamed),
        # Hat sie jemand vor dem Start eingeschaltet, kommt manches dazu.
        ("Hand: steht", one.spindle_off_lines, stops_by_hand),
        ("Hand: S0", one.standing_spindle_line or one.standing_from_start_line, by_hand.standing),
        ("Hand: Drehzahl", one.carried_speeds or one.carried_from_start, by_hand.carried),
    ):
        if places and not found:
            silent.append(f"{name}: {places}")
        elif found and not places:
            needless.append(f"{name}: {found}")
    # Fragen darf es auch nach einer, mit der sich nie etwas dreht.
    turns = by_hand.speeds - {0.0}
    if turns and not (
        one.slowest_speed is not None
        and one.fastest_speed is not None
        and one.slowest_speed.rpm <= min(turns) <= max(turns) <= one.fastest_speed.rpm
    ):
        silent.append(f"dreht mit {turns}, bekannt {one.slowest_speed} bis {one.fastest_speed}")
    # Der Betreiber sieht jede Stelle, nicht nur die erste (B-248, B-269).
    for name, shown, all_places in (
        ("steht", one.spindle_off_lines, [stop.passed for stop in stops]),
        ("alte Drehzahl", [each.line for each in one.carried_speeds], truth.carried.values()),
        ("alte Richtung", one.carried_direction_lines, truth.turned.values()),
    ):
        if len(shown) < MOST_PLACES:
            hidden = [sorted(lines) for lines in all_places if lines.isdisjoint(shown)]
            silent += [f"{name}, weitere Stelle: {lines} neben {shown}" for lines in hidden]
    # Und wo sie vor der ersten ausging.
    first = one.spindle_off_lines[:1]
    since = set().union(*(stop.since for stop in stops if not stop.passed.isdisjoint(first)))
    if since and one.spindle_off_since not in since:
        silent.append(f"ausgeschaltet: {since}, genannt ist {one.spindle_off_since}")
    return silent, needless


def test_no_standing_cutter_and_no_old_speed_goes_unnoticed(tmp_path: Path) -> None:
    """# SAFETY: Hier kommt es auf jede einzelne an. Eine Frage zu viel darf dagegen vorkommen: In
    einer Schleife zählt für eine Zeile alles, was in irgendeinem Durchgang galt."""
    assert shutil.which("rs274"), "Der Interpreter gehört zum Paket von LinuxCNC."
    programs = [_Writer(seed).lines for seed in range(_PROGRAMS)]
    texts = ["\n".join(code for code, _ in lines) + "\n" for lines in programs]
    # Abgespalten von diesem Prozess, schrieben alle in dieselbe Werkzeugdatei und stürzten ab:
    # LinuxCNC merkt sich ihren Ort, sobald es ein Test davor hier benutzt hat.
    clean = multiprocessing.get_context("forkserver")
    clean.set_forkserver_preload([__name__])
    with clean.Pool(maxtasksperchild=1) as pool:
        answers = pool.imap(_summary, texts)
        # Wer abstürzt, antwortet nie. Ohne Frist stand hier alles still, bis die CI aufgab.
        summaries = [answers.next(timeout=60) for _ in texts]

    compared, needless = 0, set[str]()
    for lines, text, one in zip(programs, texts, summaries, strict=True):
        calls = _calls(lines, tmp_path)
        if calls is None:
            continue  # Etwa ein Weg in eine Ecke, in die der Fräser nicht passt.
        assert one is not None, text
        compared += 1
        truth, by_hand = (_follow(calls, lines, is_on=is_on) for is_on in (False, True))
        silent, extra = _compared(one, truth, by_hand)
        assert silent == [], "\n".join([*silent, text])
        if extra:
            needless.add(text)
    assert compared > 0.9 * _PROGRAMS
    assert len(needless) < 0.01 * _PROGRAMS, "\n\n".join(needless)
