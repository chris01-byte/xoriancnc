"""Kein Programm erreicht den Rechner hinter der Maschine (B-73)."""

from __future__ import annotations

import time

import pytest

from core.unsafe_code import first_unsafe_line


@pytest.mark.parametrize(
    "line",
    [
        # Alle diese Schreibweisen führt oder schreibt LinuxCNC 2.9.4 wirklich aus.
        "o<$(reboot)> call",
        "O < $(sh</tmp/x) > CALL",
        "o<`id`> call",
        "o<';'$(touch /tmp/X)> call",
        "N10 o<$(id)>if [1]",
        "(LOGOPEN,/home/user/.profile)",
        "( logopen,/tmp/x)",
        "G0 X1 (LogAppend,/tmp/x)",
        "(PROBEOPEN /tmp/x)",
        # Und diese liefe mit einer anderen Konfiguration.
        "(PY,import os)",
        ";py,import os",
        "(PYRUN,import os)",
        # Dateien außerhalb der Laufkopie.
        "o</home/user/part> call",
        "o<~/part> call",
        "o<../part> call",
        "o<> call",
    ],
)
def test_a_line_that_reaches_beyond_the_machine_is_found(line: str) -> None:
    """# SAFETY: LinuxCNC reicht den Namen eines Unterprogramms an eine Shell weiter."""
    found = first_unsafe_line(f"G21\nG0 X1\n{line}\nM2\n")

    assert found is not None
    assert found[0] == 3
    assert found[1].endswith(".")


@pytest.mark.parametrize(
    "line",
    [
        "G0 X1 Y2",
        "o100 while [#1 LT 12]",
        "o<pocket_2> sub",
        "O<Drill-3.1> CALL [1] [2]",
        "o[#101] call",
        "M98 P2000",
        "(LOG,Text)",
        "(LOGCLOSE)",
        "(PRINT,Wert #1)",
        "(DEBUG,logopen ist hier nur ein Wort)",
        "(Kopie von part)",
        "(Zoll < 5 mm)",
        "#<_depth> = -3",
        "G1 X#<x> F500",
        "",
    ],
)
def test_ordinary_code_passes(line: str) -> None:
    assert first_unsafe_line(f"{line}\nM2\n") is None


def test_a_comment_that_only_looks_like_one_can_be_helped() -> None:
    """Die Prüfung ist absichtlich grob. Dann muss sie aber sagen, wie es weitergeht."""
    found = first_unsafe_line("G21\n(Vorschub so < 500)\nM2\n")
    assert found is not None
    line, reason = found
    assert line == 2 and "„<“ dort durch ein Wort zu ersetzen, etwa „unter 500“" in reason
    assert first_unsafe_line("G21\n(Vorschub so unter 500)\nM2\n") is None


def test_the_first_line_counts_and_only_line_feeds_end_a_line() -> None:
    """Für LinuxCNC endet eine Zeile nur am Zeilenvorschub. Die Meldung soll die richtige nennen."""
    text = "G21\r\nG0 X1\x0bG0 X2\u2028G0 X3\n(LOGOPEN,a)\no<$(id)> call\n"

    assert first_unsafe_line(text) == first_unsafe_line("\n\n(LOGOPEN,a)")


def test_a_long_program_is_checked_quickly() -> None:
    """Das geschieht beim Laden und vor jeder Vorschau."""
    text = "G1 X12.345 Y67.890 Z-1.234 (o<part>)\n" * 30_000
    begin = time.perf_counter()

    assert first_unsafe_line(text) is None
    assert time.perf_counter() - begin < 0.5
