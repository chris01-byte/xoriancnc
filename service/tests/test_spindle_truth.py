"""Was die Startprüfung über die Spindel sagt, gegen das, was LinuxCNC wirklich täte.

``rs274`` ist der Interpreter von LinuxCNC als eigenes Programm. Er nennt jeden Befehl an die
Maschine der Reihe nach, auch wenn er mit Fräserradiuskorrektur Fahrten zurückhält, wenn ein
Programm springt und wenn ``M73`` eine alte Drehzahl zurückholt. Mehrmals ließ die Startprüfung
gerade dort einen Fräser ohne Frage durch, der stand oder so schnell lief wie der vorige (B-235,
B-241, B-242, B-247, B-260).
"""

from __future__ import annotations

import multiprocessing
import os
import random
import re
import shutil
import subprocess
import tempfile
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
from core.simulator import linuxcnc_available
from core.tool_data import ToolData

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

_PROGRAMS = 800
_TOOLS = (1, 5, 7)
_START = (5.0, 5.0, -5.0)
_CALL = re.compile(r"^\s*\d+ +N\S* +([A-Z_]+)\((.*)\)\s*$")
_COMMENT = re.compile(r'"L(\d+) ?(S(\d+))?')


class _Writer:
    """Würfelt ein Programm: Fahrten, Spindel, Werkzeuge, Schleifen, Unterprogramme und Radius-
    korrektur, bunt gemischt. Manche Drehzahl kommt mehrmals vor, auch für andere Werkzeuge."""

    def __init__(self, seed: int) -> None:
        self._dice = dice = random.Random(seed)
        self.lines: list[tuple[str, int | None]] = [("G21 G90 F500", None)]
        """Jede Zeile und die Drehzahl, die sie nennt."""
        self._names = 0
        self._speeds = [900]
        self._compensates = False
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
                self._write(dice.choice(["M0", "M8", "G4 P0.1", "M66 P0 L3 Q0.1"]))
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
            self._name_speed(f"T{tool} M6")
            return
        if chance < 0.4:
            self._name_speed("")
        self._write(f"T{tool} M6")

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
class _Truth:
    """Was die Maschine täte. Zu jeder Frage die Zeilen, in denen es so ist."""

    off: set[int] = field(default_factory=set)
    off_from_start: set[int] = field(default_factory=set)
    standing: set[int] = field(default_factory=set)
    carried: set[int] = field(default_factory=set)


def _calls(lines: list[tuple[str, int | None]], directory: Path) -> list[tuple[str, ...]] | None:
    """Lass ``rs274`` das Programm lesen, ``None``, wenn es fehlerhaft ist.

    Ein Kommentar in jeder Zeile sagt, welche gerade dran ist. Auch ihn hält LinuxCNC zurück.
    """
    program = directory / "program.ngc"
    marked = [
        code
        if code.startswith("o")
        else f"{code} (L{number} {'' if speed is None else f'S{speed}'})"
        for number, (code, speed) in enumerate(lines, start=1)
    ]
    program.write_text("G0 X5 Y5 Z-5\n" + "\n".join(marked) + "\n", encoding="utf-8")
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


def _follow(calls: list[tuple[str, ...]], *, is_on: bool) -> _Truth:
    """Spiele die Befehle nach. ``is_on`` heißt, dass die Spindel beim Start schon läuft."""
    truth, line, place = _Truth(), 0, _START
    has_switched = is_unused = False
    speed, latest, tool, selected = 0.0, 0.0, 0, 0
    named, own = set[float](), set[float]()
    """Alle genannten, und die für das Werkzeug in der Spindel."""
    waiting: float | None = None
    """Vor dem Wechsel genannt und unbenutzt. Zählt, bis dieses Werkzeug eine eigene hat."""

    def time_passes() -> bool:
        """Melde, ob sie sich dabei mit der Drehzahl eines anderen Werkzeugs dreht."""
        nonlocal is_unused
        if not is_on:
            return False
        is_unused = is_unused and speed != latest
        if speed == waiting:
            own.add(speed)
        return speed != 0.0 and speed in named and speed not in own

    for name, arguments in calls:
        if name == "COMMENT":
            comment = _COMMENT.match(arguments)
            if comment is not None:
                line = int(comment[1])
                if comment[3] is not None:
                    latest, is_unused, waiting = float(comment[3]), True, None
                    named.add(latest)
                    own.add(latest)
        elif name == "SET_SPINDLE_SPEED":
            speed = float(arguments.split(",")[1])
        elif name.startswith("START_SPINDLE"):
            is_on = has_switched = True
        elif name == "STOP_SPINDLE_TURNING":
            is_on, has_switched = False, True
        elif name == "SELECT_TOOL":
            selected = int(arguments)
        elif name == "CHANGE_TOOL":
            if selected != tool:
                waiting = latest if is_unused else None
                own.clear()
            tool, is_on, has_switched = selected, False, True
        elif name in {"DWELL", "PROGRAM_STOP", "WAIT"}:
            if time_passes():
                truth.carried.add(line)
        elif name in {"STRAIGHT_FEED", "ARC_FEED", "STRAIGHT_TRAVERSE"}:
            numbers = [float(number) for number in arguments.split(",")]
            is_arc, begin = name == "ARC_FEED", place
            place = (numbers[0], numbers[1], numbers[5 if is_arc else 2])
            sideways = is_arc or max(abs(place[0] - begin[0]), abs(place[1] - begin[1])) > 1e-3
            rises = place[2] - begin[2]
            if line == 0 or not (sideways or abs(rises) > 1e-3):
                continue  # Die Fahrt zum Start, oder es bewegt sich nichts.
            feeds = name != "STRAIGHT_TRAVERSE"
            if not is_on:
                if feeds and (sideways or rises < 0):
                    (truth.off if has_switched else truth.off_from_start).add(line)
                continue
            if time_passes():
                truth.carried.add(line)
            elif speed == 0.0 and speed in named and feeds:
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
        truth, by_hand = _follow(calls, is_on=False), _follow(calls, is_on=True)
        for found, true_lines in (
            (one.spindle_off_lines, truth.off),
            (one.spindle_off_from_start_line, truth.off_from_start),
            (one.standing_spindle_line, truth.standing),
            (one.carried_speeds, truth.carried),
            # Hat sie jemand vor dem Start eingeschaltet, kommt manches dazu.
            (one.spindle_off_lines, by_hand.off),
            (one.standing_spindle_line or one.standing_from_start_line, by_hand.standing),
            (one.carried_speeds or one.carried_from_start, by_hand.carried),
        ):
            assert found or not true_lines, f"{sorted(true_lines)}\n{text}"
            if found and not true_lines:
                needless.add(text)
    assert compared > 0.9 * _PROGRAMS
    assert len(needless) < 0.01 * _PROGRAMS, "\n\n".join(needless)
