"""Was fährt aus einer getippten Zeile wirklich? Das sagt LinuxCNCs eigener Interpreter.

Solange Taster oder Messtaster ausgelöst ist, lehnt der Maschinenprozess jede Zeile ab, die eine
Achse dorthin fahren kann, wo etwas im Weg ist (``ProgramText.may_hit_something``, ADR-0031). Was
dazu zählt, steht dort in wenigen Mustern. Beim ersten Mal fehlte darin ``G92.1 X5``: Das nimmt eine
Verschiebung zurück, und LinuxCNC fährt dabei nach X5.
"""

from __future__ import annotations

import os
import random
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Final

import pytest

from core.preview.program_text import ProgramText
from core.simulator import linuxcnc_available

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

_LINES: Final = 1500
_BEFORE: Final = "G21 G90 G17 G94 G40 G49 G80 G54\n#5=7\nF300 S100\nG0 X5 Y6 Z-20\n"
_MODES: Final = ("G0", "G1", "G91 G0", "G81 R-10 Z-25 X5 Y6", "G80")
_NUMBERS: Final = (
    *("0", "-0", "+0", ".0", "5", "-20", "12.5", "-3.25", "0.0001"),
    *("[0]", "[5+1]", "#5", "#[2+3]", "#<_z>", "ABS[-5]", "COS[90]"),
)
_WORDS: Final = (
    *("G0", "G1", "G2", "G3", "G00", "G01", "g1", "G4", "G5", "G10", "G17", "G18", "G19"),
    *("G28", "G28.1", "G30", "G33", "G38.2", "G38.3", "G38.5", "G40", "G41", "G43", "G43.1"),
    *("G43.2", "G49", "G52", "G53", "G53", "G53", "G54", "G55", "G61", "G64", "G73", "G76"),
    *("G80", "G81", "G83", "G90", "G91", "G92", "G92.1", "G92.2", "G92.3", "G94", "G98"),
    *("M0", "M3", "M5", "M6", "M61", "M66", "M70", "M72"),
)
_UP: Final = ("G53 G0 Z0", "G53G0Z0", "G53 G1 Z0.0 F200", "g53 g00 z-0", "G0 G53 Z0 (hoch)")
_MOVE: Final = re.compile(
    r"(STRAIGHT_\w+|ARC_FEED|RIGID_TAP|NURBS_FEED|SPINDLE_SYNC\w*)\(([^)]*)\)"
)


def _rolled(chance: random.Random) -> str:
    """Würfle eine Zeile. Die meisten nimmt LinuxCNC gar nicht an."""
    words = [chance.choice(_WORDS) for _ in range(chance.choice((1, 1, 2, 2, 3)))]
    for letter in chance.sample("XYZXYZIJKRPQLHFSDN", chance.choice((0, 1, 1, 2, 3))):
        words.append(chance.choice((letter, letter.lower())) + chance.choice(_NUMBERS))
    if chance.random() < 0.1:
        words.append(chance.choice(("(X5)", "; X5", "@5 ^90", "(MSG,Z0)", "M66 P0 L0")))
    return chance.choice(("", "", "", "/")) + chance.choice((" ", "")).join(words)


def _drives(home: Path, mode: str, line: str) -> bool:
    """Melde, ob LinuxCNC dabei irgendwohin fährt, außer gerade nach oben auf Maschinennull.

    ``home`` gehört nur diesem Aufruf: Darin liegen die Werkzeugdaten, und zwei Interpreter zugleich
    brächten einander zum Absturz.
    """
    home.mkdir()
    program, table = home / "line.ngc", home / "tool.tbl"
    program.write_text(f"{_BEFORE}{mode}\n(DEBUG,jetzt)\n{line}\n(DEBUG,fertig)\nM2\n", "utf-8")
    table.write_text("T0 P0\nT1 P1 Z0 D6\nT5 P5 Z0 D6\n", "utf-8")
    run = subprocess.run(
        ["rs274", "-g", "-t", str(table), str(program)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env={**os.environ, "HOME": str(home)},
    )
    before, _, after = run.stdout.partition("jetzt")
    assert after, (
        f"Der Interpreter kam nicht bis zu {line!r}: {run.returncode}, {run.stderr[-300:]}"
    )
    stood = _place(_MOVE.findall(before)[-1][1])
    for kind, values in _MOVE.findall(after.partition("fertig")[0]):
        if not kind.startswith("STRAIGHT_"):
            return True
        x, y, z = _place(values)
        if (x, y, z) != stood and ((x, y) != stood[:2] or z != 0.0):
            return True
        stood = x, y, z
    return False


def _place(values: str) -> tuple[float, float, float]:
    x, y, z = (float(value) + 0.0 for value in values.split(",")[:3])
    return x, y, z


def test_every_typed_line_that_drives_counts_as_one(tmp_path: Path) -> None:
    """# SAFETY: Sonst schöbe sie den Taster weiter in das Teil, und nichts hielte sie an."""
    assert shutil.which("rs274"), "Der Interpreter gehört zum Paket von LinuxCNC."
    chance = random.Random(11)
    lines = [(chance.choice(_MODES), _rolled(chance)) for _ in range(_LINES)]
    with ThreadPoolExecutor(4) as pool:
        drives = list(
            pool.map(lambda job: _drives(tmp_path / str(job[0]), *job[1]), enumerate(lines)),
        )
    driven = [job for job, does in zip(lines, drives, strict=True) if does]
    assert len(driven) > 60
    missed = [job for job in driven if not ProgramText(job[1].encode()).may_hit_something(1)]
    assert missed == []
    for number, line in enumerate(_UP):
        assert not _drives(tmp_path / f"up{number}", "G0", line)
        assert not ProgramText(line.encode()).may_hit_something(1)
