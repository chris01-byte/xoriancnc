"""Was geprüft ist, das fährt die Maschine: am echten Interpreter und am HAL (ADR-0026).

Jeder Fall hier fuhr einmal woandershin als gezeigt, ohne einen Befund.
"""

from __future__ import annotations

import asyncio
import json
import math
import tempfile
import time
from collections.abc import Iterator
from dataclasses import replace
from functools import cache
from pathlib import Path

import pytest

from config.profile import load_profile
from core.configuration import generate_machine_configuration
from core.machine.offsets import Offsets
from core.preview.job import (
    Dynamics,
    OtherStart,
    ParameterUse,
    PreviewError,
    PreviewJob,
    StartState,
    Summary,
    Unsupported,
)
from core.preview.service import PreviewService
from core.simulator import linuxcnc_available
from core.state_machine import RunMode
from core.tool_data import ToolData
from core.zero_points import (
    NUMBERS,
    SYSTEM,
    ZeroPoints,
    fixed_place_number,
    origin_number,
    rotation_number,
    shift_number,
    suspended_number,
)
from tests.arc_bench import LOST, ArcBench
from tests.hal.observer import POSITIONS, REAL_Z, Z_LOCK, Observer, Sample
from tests.hal.rig import Rig
from tests.hal.workplace import Workplace, codes
from tests.test_operator_model import random_programs

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

_LENGTHS = {1: (4, 10.0), 5: (12, 50.0), 7: (3, 20.0), 9: (1, 0.0)}
"""Tasche und Länge je Werkzeug, mit Lücken und ungeordnet."""
_RANDOM_PROGRAMS = json.loads(
    (Path(__file__).parent / "fixtures" / "random_programs.json").read_text(encoding="utf-8")
)
"""Von einer Gegenprüfung ausgewürfelt: Ebenen, Bögen, Nullpunkte, Drehung, G92, Einheiten,
Werkzeuge und Längen bunt gemischt."""
_BUSY_LINES = {
    "loop of a single line": "G0 Z-10\no1 repeat [2]\nT1 M6 G0 Z-20\no1 endrepeat\nM2\n",
    "subprogram of a single line": (
        "o1 sub\nT[#1] M6 G43 G0 Z-60\no1 endsub\no1 call [1]\no1 call [5]\nG0 X50\nM2\n"
    ),
    "drilling in the line of the change": (
        "F1000\no1 repeat [2]\nT1 M6 G99 G81 X50 Y50 Z-30 R-20\no1 endrepeat\nG80\nM2\n"
    ),
    "inches in the line of the change": "G20 T5 M6\nG0 X5 Y4\nG0 Z-1\nM2\n",
    "back to millimetres in it": ("G20\nG0 X5 Y4\nG21 T5 M6\nG91 G0 X3 Z-20\nG90\nT0 M6\nM2\n"),
}
"""Hier steht im Satz des Wechsels noch mehr. Vor ``M6`` fährt Z mitten in ihm nach oben."""


# Mit G42 im Bogen hinein, eine Umdrehung hinab, im Bogen hinaus. Alle Zahlen sind gerundet.
_COMPENSATED = (
    "F600\nG0 X12.359 Y27.578\nG42.1 D8\nG1 X18.768 Y20.004\nG2 X14.710 Y14.213 I-4.924 J-0.867\n"
    "{}\nG2 X8.919 Y18.271 I-0.866 J4.924\nG40\nG1 X13.052 Y23.638\nM2\n"
)
_SWALLOWED = Unsupported("compensated_circle", 6)
_IN_HALVES = "G2 X11.394 Y33.063 I-1.658 J9.425 Z-6\nG2 X14.710 Y14.213 I1.658 J-9.425 Z-8"


# ---- Der echte Interpreter, ohne laufendes LinuxCNC ----------------------------------------------


def _preview(
    text: str,
    start: StartState | None = None,
    parameters: bytes = b"",
    other_starts: tuple[OtherStart, ...] = (),
) -> Summary:
    async def render() -> Summary:
        previews = PreviewService()
        job = PreviewJob(
            "part.ngc",
            text.encode(),
            start=start or StartState((5.0, 5.0, -5.0)),
            tools=tuple(ToolData(n, length, 6.0) for n, (_, length) in _LENGTHS.items()),
            dynamics=Dynamics(),
            parameters=parameters,
            ini=_ini(),
            other_starts=other_starts,
        )
        try:
            return (await previews.render(job, "library")).summary
        finally:
            await previews.close()

    return asyncio.run(render())


@cache
def _ini() -> bytes:
    """Dieselben Einstellungen wie auf der Maschine. Eine fehlende fiel hier einmal nicht auf."""
    profile = load_profile(Path(__file__).parents[2] / "profiles" / "sim.toml")
    with tempfile.TemporaryDirectory() as directory:
        return generate_machine_configuration(profile, Path(directory)).ini_path.read_bytes()


# Die Zahlen sind am HAL gemessen.
@pytest.mark.parametrize(
    ("text", "axis", "low", "high"),
    [
        pytest.param(
            "F3000\nG0 X100 Y100\nG2 X140 Y100 I20 J0\nT5 M6\nG91\nG1 X30\nM2\n",
            *(0, 5.0, 170.0),
            id="arc before the change",
        ),
        pytest.param(
            "T7 M6 G43\nG0 X60\nG91\nG1 Z-20 F1000\nM2\n",
            *(2, -20.0, 0.0),
            id="length in the line of the change",
        ),
        pytest.param("G20\nT5 M6\nG0 X1 Y1\nG43 H5 Z-2.5\nM2\n", *(2, -13.5, 0.0), id="inches"),
        pytest.param("G20 T5 M6\nG0 X1\nM2\n", *(2, -5.0, 0.0), id="inches in one line"),
        pytest.param(
            "T5 M6\nG43\nG0 Z-60\nG20\nG53 G0 Z0\nG49\nG0 X1\nG21\nG43\nG0 Z-70\nM2\n",
            *(2, -20.0, 0.0),
            id="units switched in lines of their own",
        ),
        pytest.param(
            "o10 if [#<_task> EQ 0]\nG0 X20\no10 else\nG0 X200\no10 endif\nM2\n",
            *(0, 5.0, 200.0),
            id="asks where it runs",
        ),
        pytest.param(
            "F3000\nG0 X50 Y50\nG1 X70.02\nG3 X70 Y50 I-20 J0\nM2\n",
            *(1, 5.0, 69.995),
            id="full circle that ends a little inside",
        ),
        pytest.param("G7\nG0 X100\nG8\nG0 X60\nM2\n", *(0, 5.0, 60.0), id="diameters"),
        pytest.param(
            "G0 X100 Y50\nG92 X0 Y0\nT5 M6\nM2\n",
            *(0, 5.0, 100.0),
            id="change right before the end",
        ),
        pytest.param(
            "o100 sub\nM73\nG0 X100\nG92 X0\nG55\nG91\nT5 M6\no100 endsub\no100 call\nG0 X20\nM2\n",
            *(0, 5.0, 120.0),
            id="subprogram that restores its modes",
        ),
        pytest.param(
            "o<p> sub\nG21\nG0 X[#1]\nG28.1\nG20\no<p> endsub\n"
            "G20\nT5 M6\nG43\nG0 Z-2.2\no<p> call [10]\no<p> call [20]\nG28\nM2\n",
            *(2, -5.88, 0.0),
            id="units switched twice without a move in between",
        ),
        pytest.param(
            "F3000\nG0 X100 Y100 Z-20\nG42 D5\nG1 X120 Y110\nG1 X160\nG1 Y150\nG40\n"
            "M66 P0 L0\nG91\nG1 X10\nM2\n",
            *(0, 5.0, 173.0),
            id="waits for an input beside the programmed path",
        ),
        pytest.param(
            "\n%\nG61\nG20 T5 M6\nG0 X1\nM2\n%\n",
            *(2, -5.0, 0.0),
            id="blank line before the percent sign",
        ),
    ],
)
def test_the_interpreter_goes_where_the_machine_goes(
    text: str, axis: int, low: float, high: float
) -> None:
    summary = _preview(text)
    extent = summary.extents[axis]

    assert (extent.min_mm, extent.max_mm) == (
        pytest.approx(low, abs=0.01),
        pytest.approx(high, abs=0.01),
    )
    assert (summary.unsupported, summary.unset_parameter) == (None, None)


_TABLE = "#101=10\n#102=20\n#1=1\no10 while [#1 LE 2]\nG0 X#[100+#1]\n#1=[#1+1]\no10 endwhile\nM2\n"


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("o10 if [#100 EQ 0]\n#100=30\no10 endif\nG0 X#100\nM2\n", ("#100", 1)),
        ("o10 if [#114 NE 1]\nG0 X30\no10 endif\n#114=1\nM2\n", ("#114", 1)),
        ("G0 X9\no10 if [FIX[#115/10] GT 1]\nT5 M6\no10 endif\nM2\n", ("#115", 2)),
        ("G0 X[10+#101]\n#102=[#101+40]\n#101=#102\nM2\n", ("#101", 1)),
        ("G0 X#5500\nM2\n", ("#5500", 1)),
        ("#1=5\nG0 X#[100+#1]\nM2\n", (None, 2)),
        ("o100 sub\nG1 X[#1] F3000\no100 endsub\nG0 X#1\no100 call [20]\nM2\n", ("#1", 4)),
        (
            "o10 if [EXISTS[#<_shift>]]\no10 else\n#<_shift>=20\no10 endif\nG0 X#<_shift>\nM2\n",
            ("#<_shift>", 1),
        ),
        ("#5399=0\nM66 P0 L0\no10 if [#5399 EQ 1]\nG0 X9\no10 endif\nM2\n", ("#5399", 3)),
        ("M66 P0 L0\no10 if [#[5399] EQ 1]\nG0 X9\no10 endif\nM2\n", (None, 2)),
        ("o10 if [#<_rpm> GT 100]\nG0 X9\no10 endif\nM2\n", ("#<_rpm>", 1)),
        # M73 schreibt am Ende des Unterprogramms alles zurück, auch die Drehzahl.
        ("o100 sub\nM73\nG91\nG0 X3\no100 endsub\no100 call\nG0 X9\nM2\n", None),
        ("G0 X#<_value>\nM2\n", (None, 1)),
        ("o100 sub\no100 endsub [7]\no100 call\nG0 X#<_value>\nM2\n", None),
        # Beim Aufräumen nennt LinuxCNC die Zeile des Aufrufs.
        ("o100 sub\nG0 X[#100+10]\no100 endsub\n#5=3\no100 call [#5]\nM2\n", ("#100", 2)),
        ("M98 P7\nM2\nO7\nG91\nG0 X#100\nG90\nM99\n", ("#100", 5)),
        ("#1=0\no100 while [#1 LT 5]\nG0 X[#1*10]\n#1=[#1+1]\no100 endwhile\nM2\n", None),
        ("o100 sub\nG1 X[#1] F3000\no100 endsub\n#50=20\no100 call [#50]\nM2\n", None),
        ("#<_depth>=-20\nT5 M6\nG43\nG0 Z[#<_depth>-#5403]\nM2\n", None),
        ("o10 if [0]\nG0 X#100\no10 endif\nG0 X9\nM2\n", None),  # dorthin kommt es nie
        (_TABLE, None),
    ],
)
def test_a_value_from_an_earlier_run_is_noticed(
    text: str, found: tuple[str | None, int] | None
) -> None:
    """# SAFETY: Gemessen: geprüft X 30, gefahren 120 (B-83). LinuxCNC selbst hält an der Zeile, die
    so einen Wert liest."""
    unset = _preview(text).unset_parameter

    assert unset == (None if found is None else ParameterUse(*found))


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("G0 X9\nM61 Q5\nM2\n", Unsupported("tool_number", 2)),
        ("G0 X9\nM61. Q5\nM2\n", Unsupported("tool_number", 2)),
        ("G0 X9\nM[60+1] Q5\nM2\n", Unsupported("computed_code", 2)),
        ("G91\nG1 X9 F600\nM99.\n", Unsupported("repeat", 3)),
        ("G0 X9\nM101\nM2\n", Unsupported("user_code", 2)),
        ("G0 X9\no10 if [9 LT 5]\nT5\no10 endif\nM6\nM2\n", Unsupported("tool_change", 5)),
        ("T5 M6\nG0 X9\nM6\nM2\n", Unsupported("tool_change", 3)),
        ("F600\nG1 X9\nT5 M6 X20\nM2\n", Unsupported("lost_move", 3)),
        ("F600\nG1 X9\nM66 P0 L0 X20\nM2\n", Unsupported("lost_move", 3)),
        # Einen Eilgang hält LinuxCNC nicht zurück, und mit einem endet auch jeder Zyklus.
        ("F600\nG1 X9\nM66 P0 L0 G0 X20\nM2\n", None),
        ("F600\nT5 M6 G81 X9 Y9 Z-9 R-5\nM2\n", None),
        ("F600\nG1 X9\nG10 L0\nM2\n", Unsupported("tool_table_reload", 3)),
        # Den Zähler behält LinuxCNC nach einem Stopp, auch für das nächste Programm.
        ("O1\nM98 P100 L2\nM2\nO100\nG1 X20 F3000\nM99\n", Unsupported("counted_call", 2)),
        ("O1\n/M98 P100 L2\nM2\nO100\nG1 X20 F3000\nM99\n", None),
        ("G5 X20 Y20 I5 J5 P-5 Q-5 F600\nM2\n", Unsupported("spline", 1)),
        ("G5.2 X9 Y9 P1 L3 F600\nX20 Y9 P1\nG5.3\nM2\n", Unsupported("spline", 1)),
        (
            "F600\nG0 X40\nG64 P0.05\nG3 X39.9 Y6.7 I-20 J0 P3\nM2\n",
            Unsupported("several_turns", 4),
        ),
        ("F600\nG0 X40\nG64 P0.05\nG3 X40 Y5 I-20 J0 P3\nM2\n", None),
        ("F600\nG0 X40\nG3 X39.9 Y6.7 I-20 J0 P3\nM2\n", None),
        (
            "F600\nG0 X40\nG64 P0.05\nM70\nG61\nM72\nG3 X39.9 Y6.7 I-20 J0 P3\nM2\n",
            Unsupported("several_turns", 7),
        ),
        (
            "o7 sub\nM73\nG61\no7 endsub\nF600\nG0 X40\nG64 P0.05\no7 call\n"
            "G3 X39.9 Y6.7 I-20 J0 P3\nM2\n",
            Unsupported("several_turns", 9),
        ),
        (_COMPENSATED.format("G2 X14.710 Y14.213 I-1.658 J9.425 Z-8"), _SWALLOWED),
        (_COMPENSATED.format(_IN_HALVES), None),
        ("%\n" + _COMPENSATED.format(_IN_HALVES) + "%\n", None),
        (
            "%\nF600\nG0 X0 Y0\nG42.1 D8\nG1 X10 Y10\nG1 X30\n%\n",
            Unsupported("open_compensation", 7),
        ),
        ("%\nF600\nG0 X0 Y0\nG42.1 D8\nG1 X10 Y10\nG1 X30\nM30\n%\n", None),
        (
            "F600\nG0 X20 Y20\nG42.1 D8\nG1 X30 Y30\nG2 X40 Y20 I0 J-10\nG2 X40 Y20 I-10 J0 Z-8\n"
            "G2 X30 Y10 I-10 J0\nG40\nG1 X20\nM2\n",
            None,
        ),
        (
            "F600\nG0 X0 Y0\nG3 X-5.4 Y-4.9 I-2.7 J-2.45\nG2 X-5.4 Y-4.9 I1.5 J1.36\nM2\n",
            Unsupported("lost_circle", 4),
        ),
        (
            "F600\nG0 X0 Y0\nG3 X-5.406 Y-4.896 I-2.703 J-2.448\nG2 X-5.405 Y-4.896 I5 J0\nM2\n",
            Unsupported("lost_circle", 4),
        ),
        # So fräst man Bohrungen, und das fährt LinuxCNC auch.
        ("F600\nG0 X0 Y0\nG3 X6 Y8 I3 J4\nG3 X6 Y8 I-6 J-8\nG3 X0 Y0 I-3 J-4\nM2\n", None),
        ("G0 X9\nG0 X12\n", Unsupported("no_end", 2)),
        ("%\nG0 X9\nG0 X12\n", Unsupported("no_end", 3)),
        # Hier kehrt M99 aus einem Unterprogramm zurück, und das ist in Ordnung. Nach einem % fängt
        # LinuxCNC nicht noch einmal an.
        ("O1\nM98 P100\nM2\nO100\nG1 X20 F3000\nM99\n", None),
        ("%\nG91\nG1 X9 F600\nM99\n%\n", None),
        ("G42 D5\nF600\nG1 X20\nT5\nG1 Y20\nG40\nG0 X30\nM6\nM2\n", None),
        # Der Vorschub im ersten Durchgang fehlt, der Eilgang im zweiten verdeckte das.
        (
            "F600\n#1=1\n#2=1\no1 repeat [2]\nT[#1] M6 G[#2] X[100+#1*10] Z-20\n#1=5\n#2=0\n"
            "o1 endrepeat\nM2\n",
            Unsupported("lost_move", 5),
        ),
        (
            "G18\nF400\nO100 SUB\nG0 Z-12 X14\nG1 Z-10 X14\nG1 X10 Z-10\nG1 X5 Z0\nO100 ENDSUB\n"
            "G70 Q100 X15 Z4 D1 P1\nM2\n",
            Unsupported("turning_cycle", 9),
        ),
        ("F600 S600 M3\nG0 X9\nG88 X9 Y9 Z-9 R-5 P0\nM2\n", Unsupported("unfinished_cycle", 3)),
        (
            "F600 S600 M3\nG0 X9\nG87 X9 Y9 Z-9 R-5 I1 J1 K-6\nM2\n",
            Unsupported("unfinished_cycle", 3),
        ),
        ("G0 X9\nM2\nM61 Q5\n", None),
    ],
)
def test_what_the_machine_would_do_differently_is_refused(
    text: str, found: Unsupported | None
) -> None:
    assert _preview(text).unsupported == found


_CONTOUR = "G42 D5\nF600\nG1 X20 Y9 Z-20\nT5\nG1 Y20\n"
"""Endet am Teil. Der Fräser steht um seinen Halbmesser neben dem Punkt, den das Programm nennt."""
_TURNED = "F600\nG1 X20 Y9 Z-20\nG52 X-9 Y5\nG10 L2 P0 X8 R-30\n"
_WITH_LENGTH = "T5 M6\nG43 H5\nG0 Z-55\nG42 D5\nF600\nG1 X20 Y9 Z-70\nG1 Y20\n"
"""Dasselbe mit Längenkorrektur, hier 50 mm."""


@pytest.mark.parametrize(
    ("text", "line"),
    [
        (_CONTOUR + "G40\nM6\nM2\n", 7),
        (_CONTOUR + "G40\nG0 Z-4\nM6\nM2\n", 7),
        (_CONTOUR + "G40\nG53 G0 Z0\nM6\nM2\n", 7),
        (_CONTOUR + "G40\nG1 Z[FIX[-4.5]]\nM6\nM2\n", 7),
        (_CONTOUR + "G40 G0 Z-4\nM6\nM2\n", 6),
        (_CONTOUR + "G40\nG91 G28 Z0\nG90\nM6\nM2\n", 7),
        # Ein Stück höher in derselben Tasche hilft nicht.
        ("G0 Z-10\n" + _CONTOUR + "G1 Z-15\nG40\nG0 Z-4\nM6\nM2\n", 9),
        ("G42 D5\nF600\nG1 X20 Y9 Z-9\nG1 Y20 Z-20\nG0 Z-12\nG40\nG0 Z-4\nM2\n", 7),
        # Im Eilgang neben dem Teil auf Tiefe, und danach nur wenig angehoben.
        ("G0 Z-20\nG42 D5\nF600\nG1 X20 Y9\nG1 Y20\nG0 Z-18\nG40\nG0 Z-4\nM2\n", 8),
        # Eine neue Drehung verschiebt bei LinuxCNC auch, was G52 verschoben hat, um 4 mm gemessen.
        (_TURNED + "T5 M6\nM2\n", 5),
        (_TURNED + "G0 X0 Y0\nT5 M6\nM2\n", None),
        ("F600\nG1 X20 Y9 Z-20\nG10 L2 P0 X8 R-30\nG52 X-9 Y5\nT5 M6\nM2\n", None),
        # Ganz am Anfang steht das Werkzeug vielleicht noch im Werkstück.
        ("G52 X-9 Y5\nG10 L2 P0 X8 R-30\nT5 M6\nM2\n", 3),
        # In Zoll, und nach einem vollen Kreis, der im Eilgang erreicht wurde.
        ("G20\nG42 D5\nF20\nG1 X1 Y1 Z-1\nG1 Y2\nG40\nG0 Z-0.2\nG21\nM2\n", 7),
        ("G0 Z-20\nG42 D5\nF600\nG1 X30 Y0\nG3 X30 Y0 I-20\nG40\nG0 Z-4\nM2\n", 7),
        # G49 und ein anderes H ändern nur die Rechnung. Die Spitze steht noch genauso tief.
        (_WITH_LENGTH + "G40 G49\nG53 G0 Z0\nM2\n", 9),
        (_WITH_LENGTH + "G40 G49\nT1 M6\nM2\n", 9),
        (_WITH_LENGTH + "G40\nG43 H1\nG0 Z-20\nM2\n", 10),
        (_WITH_LENGTH + "G0 G40 G49 Z-4\nM2\n", 8),
        # Auch schräg nach unten: Er steht danach um seinen Halbmesser im Teil.
        (_CONTOUR + "G0 Z-4\nG40\nG1 Z-20\nM2\n", 8),
        (_CONTOUR + "G0 Z-4\nG40\nG0 Z-6\nG1 Z-20\nM2\n", 8),
        ("G0 X20 Y9 Z-4\nG52 X-9 Y5\nG10 L2 P0 X8 R-30\nG0 Z-20\nM2\n", 4),
        (_TURNED + "G3 I5 J0\nM2\n", 5),
        (_CONTOUR + "G40\nG0 Z[-4 - [1 XOR 1]]\nM2\n", 7),
        # So ist es richtig: mit einem Weg in X und Y,
        (_CONTOUR + "G40 G1 X30 Y30\nM6\nM2\n", None),
        (_CONTOUR + "G40\nG1 X20 Y20\nM6\nM2\n", None),
        # oder erst heraus und dann abschalten. In der Luft schadet es nicht.
        (_CONTOUR + "G0 Z-4\nG40\nM6\nM2\n", None),
        # M66 wartet, und danach fragt LinuxCNC die Maschine, wo sie steht.
        (_CONTOUR + "G40\nM66 P0 L0\nM6\nM2\n", None),
        (_CONTOUR + "G40\nM66 P0 L0\nG0 Z-4\nM6\nM2\n", None),
    ],
)
def test_z_rises_at_a_slant_only_with_a_question(text: str, line: int | None) -> None:
    """# SAFETY: Nach ``G40`` fährt LinuxCNC mit dem nächsten Satz zum Punkt aus dem Programm, auch
    wenn er nur Z nennt, im Eilgang durch die fertige Kontur (B-105)."""
    summary = _preview(text)

    assert summary.unsupported is None
    found = summary.slanting_move
    assert (found.line if found is not None else None) == line


@pytest.mark.parametrize(
    ("text", "line"),
    [
        (_CONTOUR + "G0 Z-4\nG40\nM6\nM2\n", 8),
        (_CONTOUR + "G0 Z-4\nG40\nG0 Z-3\nG0 Z-2\nM2\n", 8),
        (_WITH_LENGTH + "G0 Z-54\nG40 G49\nT1 M6\nM2\n", 10),
        (_CONTOUR + "G0 Z-4\nG40\nG0 X50 Y50\nM2\n", None),
        (_CONTOUR + "G40\nG0 Z-4\nM2\n", None),  # Danach wird schon ausdrücklich gefragt.
    ],
)
def test_what_seems_harmless_is_still_said(text: str, line: int | None) -> None:
    """# SAFETY: Ob der Fräser schon über dem Teil steht, schließt die Prüfung aus den Schnitten
    davor. Zweimal irrte sie sich dabei, und niemand erfuhr von der schrägen Fahrt."""
    found = _preview(text).slanting_move_in_air
    assert (found.line if found is not None else None) == line


@pytest.mark.parametrize("approach", ["", "G0 X0 Y0\n"])
@pytest.mark.parametrize("x", [150.7681781542, 163.4969863395, 147.8965230953])
def test_a_program_may_begin_with_a_circle_at_a_new_zero_point(x: float, approach: str) -> None:
    """# SAFETY: Nach dem Joggen Nullpunkt gesetzt, Start. Die Vorschau zeigte keinen Kreis, und die
    Überwachung hielt die Maschine nach 1,2 mm an."""
    position = (x, 112.6126834593, -16.6905863149)
    start = StartState(position, Offsets(1, (round(x, 9), 112.612683459, -16.690586315)))

    summary = _preview(f"F1500\n{approach}G2 X0 Y0 Z-1 I6 J0\nM2\n", start)

    assert summary.unsupported is None
    assert summary.extents[0].max_mm == pytest.approx(x + 12.0, abs=0.01)


_KNOWN = {origin_number(1, 0): 10.0, origin_number(2, 0): 200.0, origin_number(2, 2): -1.0}
_LEFT = {
    "shift": {shift_number(0): 60.0},
    "g54": {origin_number(1, 0): 15.0},
    "g55": {origin_number(2, 0): 215.0},
    "turned": {rotation_number(1): 30.0},
    "system": {SYSTEM: 2.0},
    "g28": {fixed_place_number(28, 0): 33.0},
    "suspended": {suspended_number(0): 60.0},
}
"""Das hat ein früheres Programm stehen lassen."""


@pytest.mark.parametrize(
    ("text", "matters"),
    [
        # Es wählt nichts und setzt nichts.
        ("G0 X1", "shift g54 turned system"),
        ("G0 Z1", "system"),
        ("G53 G0 X1", ""),
        ("G91 G0 X1", "turned"),
        ("G91 G2 I10 F600", "turned"),
        ("G91 G81 X1 Z-1 R2 F600", "turned"),
        ("G91 G0 Z1", ""),
        # Es wählt selbst.
        ("G54 G0 X1", "shift g54 turned"),
        ("G55 G0 X1", "shift g55"),
        ("G55\nG0 X1\nG54 X1", "shift g54 g55 turned"),
        ("G81 X1 Y1 Z-1 R2 F600\nG55\nX2", "shift g54 g55 turned system"),
        # Es nimmt die Verschiebung selbst zurück oder setzt sie.
        ("G92.1\nG0 X1", "g54 turned system"),
        ("G52 X9\nG54 G0 X1", "g54 turned"),
        ("G52 X#1\nG54 G0 X1", "g54 turned"),
        # Es setzt den Nullpunkt selbst.
        ("G10 L2 P1 X5\nG54 G0 X1", "shift turned"),
        ("G10 L2 P1 X5 Y6 R0\nG54 G0 X1", "shift"),
        ("G10 L20 P1 X0 Y0\nG54 G0 X1 Y1", "turned"),
        ("G10 L20 P1 X0 Y0\nG92.1\nG54 G0 X1 Y1", "shift turned"),
        ("G10 L20 P#5220 X0 Y0\nG52 X0 Y0\nG0 X1 Y1", "shift turned"),
        # Danach wählt es ein anderes System als das, in dem es genullt hat.
        ("G10 L20 P0 X0 Y0\nG54 G0 X1 Y1", "turned system"),
        ("G92 X0 Y0\nG54 G0 X1 Y1", "turned system"),
        ("G92 X0 Y0\nG0 X1 Y1", "turned"),
        ("G92 X0\nG55 G0 X1", "g54 g55 turned system"),
        # Steht beides in einem Satz, wählt LinuxCNC zuerst.
        ("G55 G10 L20 P0 X0 Y0\nG0 X1\nG54 X2", "shift g54 turned"),
        # Am Ende gilt wieder das System vom Start.
        ("M70\nG54 G0 Z1\nM72\nG0 X1", "shift g54 turned system"),
        ("G91 G28 X0", "turned g28"),
        ("G28.1\nG28", ""),
        ("G92.3\nG54 G0 X1", "shift g54 turned suspended"),
        ("G92.1\nG92.3\nG54 G0 X1", "g54 turned"),
        ("G54 G92.1\nG0 X[#5241+1]", "g54 g55 turned"),
        ("o1 sub\nG0 X1\no1 endsub\nG54 G92.1\no1 call", "g54 turned"),
        ("G54 G92.1\nG42.1 D2\nG1 X20 F600\nG1 Y30\nG40\nG1 X40", "g54 turned"),
        ("T5 M6\nM3 S900", ""),
    ],
)
def test_the_check_asks_exactly_when_linuxcnc_goes_elsewhere(text: str, matters: str) -> None:
    """# SAFETY: Jeder dieser Reste führte einmal ein Programm neben oder ins Teil (B-124)."""
    # Fährt es schon vom ersten aus denselben Weg, zählen die übrigen nicht. Dort ist alles anders.
    elsewhere = {number: float(place) for place, number in enumerate(NUMBERS, start=7)}
    states = [elsewhere | {SYSTEM: 3.0}, *(_KNOWN | left for left in _LEFT.values())]
    others = tuple(
        OtherStart(points.offsets(), points.written_into(b"")) for points in map(ZeroPoints, states)
    )
    known = ZeroPoints(_KNOWN)
    start = StartState((5.0, 5.0, -5.0), known.offsets())
    _, *differences = _preview(f"{text}\nM2\n", start, known.written_into(b""), others).differences
    found = [name for name, line in zip(_LEFT, differences, strict=True) if line is not None]
    assert found == [name for name in _LEFT if name in matters.split()]


def test_the_systems_of_a_program_are_the_ones_it_works_in() -> None:
    """# SAFETY: Was es darin gefräst hat, gilt danach als gesehen, außer es hat selbst genullt. Die
    Testhilfen kannten eine Meldung von LinuxCNC nicht, und das Modell des Bedieners rechnete mit
    ihnen (B-157, B-178)."""
    place, have_zeroed = (100.0, 100.0, 0.0), 0
    for program, now in random_programs(seed=2, number=120):
        text = "\n".join((*program.lines, "M2", ""))
        seen = _preview(text, StartState(place, now.offsets()), now.written_into(b""))
        assert tuple(replace(use, line=1) for use in seen.systems) == program.uses(now), text
        found, expected = seen.lasting_shift, replace(program, tool=place).lasting_shift(now)
        assert (found is None) is (expected is None), text
        if found is not None and expected is not None:
            assert found.axes == expected.axes, text
            assert found.shift == pytest.approx(expected.shift, abs=1e-3), text
            have_zeroed += 1
    assert have_zeroed > 10


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("G43\nG81 X1 Y1 Z-5 R2 F600\nT7 M6\nX2", 4),
        ("G43\nG81 X1 Y1 Z-5 R2 F600\nT7 M6\nG0 X2\nG43\nG0 Z5", None),
        ("G43\nG81 X1 Y1 Z-5 R2 F600\nT7 M6\nG80\nG0 X2\nG43\nG0 Z5", None),
        ("G43\nG81 X1 Y1 Z-5 R2 F600\nT7 M6\nG43 X2", None),
        ("G43\nG81 X1 Y1 Z-5 R2 F600\nT7 M6\nG91 X2", None),
    ],
    ids=["goes on", "rapid", "cancelled", "right length", "in steps"],
)
def test_a_cycle_goes_on_with_the_next_tool(text: str, line: int | None) -> None:
    """# SAFETY: „X2“ nach dem Wechsel bohrt weiter, ohne Z noch einmal zu nennen. Dass T7 dabei mit
    der Länge von T5 rechnet, sagte niemand."""
    start = StartState((5.0, 5.0, -5.0), tool=5, spindle=ToolData(5, 50.0, 6.0))
    wrong = _preview(f"{text}\nM2\n", start).wrong_lengths
    assert [(tool.number, tool.line) for tool in wrong] == ([] if line is None else [(7, line)])


@pytest.mark.parametrize(
    ("text", "turning", "feeding"),
    [
        ("S900 M3\nG2 X9 I2 F99", {9: 1}, {9: 2}),
        ("G81 X1 Y1 Z-9 R2 F600", {}, {9: 1}),
        # Nirgends steht ein M3 mit T7, und trotzdem dreht es sich, ab der Zeile danach.
        ("S900 M3\nM70\nM5\nT7 M6\nM72\nG0 X1", {9: 1, 7: 6}, {}),
        ("o1 sub\nM73\nM5\nT7 M6\no1 endsub\nS900 M3\no1 call\nG0 X1", {9: 6, 7: 8}, {}),
        ("G38.3 Z-9 F99\nG1 Z2\nG2 X9 I2", {}, {}),
    ],
    ids=["arc", "cycle", "M72", "M73", "probing"],
)
def test_the_preview_knows_what_turns_and_what_mills(
    text: str, turning: dict[int, int], feeding: dict[int, int]
) -> None:
    """# SAFETY: Danach entscheidet sich, ob ein Programm den Taster drehen oder mit ihm fräsen
    würde (B-363). Was die Testhilfen nicht kennen, zeigt nur der echte Interpreter."""
    start = StartState((5.0, 5.0, -5.0), tool=9, spindle=ToolData(9, 0.0, 6.0))
    seen = _preview(f"{text}\nM2\n", start)
    assert {tool.number: tool.line for tool in seen.turning_tools} == turning
    assert {tool.number: tool.line for tool in seen.feeding_tools} == feeding


def test_a_fault_in_a_subprogram_names_its_own_line() -> None:
    with pytest.raises(PreviewError) as error:
        _preview("G0 X9\nM98 P7\nM2\nO7\nG0 X12\nG999\nM99\n")

    assert error.value.line == 6


def test_a_preview_begins_with_the_offsets_that_count() -> None:
    """# SAFETY: Von Hand getippt steht ``#5221=77`` nur in der Parameterdatei. Der Status nennt
    X 0, und damit fährt LinuxCNC."""
    parameters = b"".join(
        b"%d\t%f\n" % (number, {5220: 1, 5221: 77, 5210: 1, 5212: 33}.get(number, 0))
        for number in (*range(5161, 5170), *range(5181, 5190), *range(5210, 5391))
    )
    offsets = Offsets(1, (0.0, 10.0, 0.0), 90.0, (1.0, 0.0, 0.0))

    summary = _preview("G0 X20 Y0\nM2\n", StartState((5.0, 5.0, -5.0), offsets), parameters)

    x, y, _ = summary.extents
    assert (x.max_mm, y.max_mm) == pytest.approx((5.0, 31.0))


# ---- Am HAL --------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Workplace]:
    tools = [
        {
            "tool": number,
            "pocket": pocket,
            "type": "end_mill",
            "length_mm": length,
            "diameter_mm": 6.0,
            "comment": "",
        }
        for number, (pocket, length) in _LENGTHS.items()
    ]
    directory = tmp_path_factory.mktemp("rig")
    with Rig(repository_root, directory, tools=tools) as rig, Workplace(rig) as workplace:
        yield workplace


@pytest.fixture
def workplace(shared: Workplace) -> Workplace:
    shared.tidy_up()
    return shared


@pytest.fixture
def observer(workplace: Workplace, tmp_path: Path) -> Iterator[Observer]:
    with Observer(tmp_path / "samples.jsonl") as observer:
        yield observer


@pytest.mark.parametrize(
    "program",
    [*_RANDOM_PROGRAMS, *({"origins": {}, "text": text} for text in _BUSY_LINES.values())],
    ids=["first", "second", *_BUSY_LINES],
)
def test_unusual_programs_run_as_checked(
    workplace: Workplace, observer: Observer, program: dict
) -> None:
    """# SAFETY: Was niemand vorhergesehen hat, findet am ehesten der Zufall. In den ersten beiden
    stand die Achse nach einem Wechsel der Einheit bis zu 13 mm neben der gezeigten Bahn. Die
    anderen ließen sich nicht prüfen, und dann läuft ein Programm ohne die Überwachung."""
    _runs_as_checked(workplace, observer, program, "normal")


@pytest.mark.parametrize("mode", ["z_locked", "safe_approach"])
@pytest.mark.parametrize("program", _RANDOM_PROGRAMS, ids=["first", "second"])
def test_they_do_so_in_every_mode(
    workplace: Workplace, observer: Observer, program: dict, mode: RunMode
) -> None:
    """# SAFETY: Ein Probelauf und „Sicher anfahren“ beginnen woanders, und von dort hat die Prüfung
    gerechnet. Im Probelauf fährt LinuxCNC denselben Weg wie sonst, nur die Achse Z nicht."""
    samples = _runs_as_checked(workplace, observer, program, mode)

    locked = [sample for sample in samples if sample.pins[Z_LOCK]]
    assert bool(locked) is (mode == "z_locked")
    places = [sample.pins[REAL_Z] for sample in locked or samples]
    assert (max(places) - min(places) < 0.001) is (mode == "z_locked")


def _runs_as_checked(
    workplace: Workplace, observer: Observer, program: dict, mode: RunMode
) -> list[Sample]:
    """Lass es laufen und vergleiche, wie weit jede Achse kam."""
    for number, (x, y, z, rotation) in program["origins"].items():
        workplace.rig.move(f"G10 L2 P{number} X{x} Y{y} Z{z} R{rotation}")
    workplace.rig.move("G53 G0 X150 Y120 Z-5")
    workplace.load(program["text"])
    check = workplace.check(mode)
    assert "preview_failed" not in codes(check)

    begin = time.monotonic()
    assert workplace.start(check, *codes(check))["status"] == "accepted"
    if mode == "safe_approach":
        # Der Weg dorthin gehört nicht zum Programm.
        rig = workplace.rig
        rig.wait(lambda: rig.machine["mode"] == "auto", "das Programm beginnt", 20.0)
        begin = time.monotonic()
    while workplace.rig.activity != "idle":
        change = workplace.rig.runtime.tool_change
        if change is not None:
            workplace.rig.request("tool_change.confirm", **change)
        time.sleep(0.02)
        assert time.monotonic() < begin + 50.0

    assert workplace.program["state"] == "finished"
    time.sleep(0.05)
    samples = [sample for sample in observer.samples() if sample.time >= begin]
    if mode == "z_locked":  # Gesperrt wird ganz oben, und dort beginnt es.
        samples = [sample for sample in samples if sample.pins[Z_LOCK]]
    for name, pin in zip("xyz", POSITIONS, strict=True):
        places = [sample.pins[pin] for sample in samples]
        extent = check["axes"][name]
        assert min(places) == pytest.approx(extent["min_mm"], abs=0.05), name
        assert max(places) == pytest.approx(extent["max_mm"], abs=0.05), name
    return samples


def test_a_circle_right_after_zeroing_runs_to_the_end(workplace: Workplace) -> None:
    """# SAFETY: Joggen, Nullpunkt setzen, Start: Das Programm hielt nach 1,2 mm an. So krumm steht
    eine Achse nach dem Joggen, an jeder zweiten Stelle ging es schief."""
    rig = workplace.rig
    rig.move("G53 G0 X150.76817815453578 Y112.61268345859254 Z-24.690586310017537")
    for axis in "xyz":
        workplace.accept("wcs.zero_axis", axis=axis)

    text = "F1500\nG2 X0 Y0 Z-1 I6 J0\nG0 Z0\nM2\n"
    ended = workplace.run_to_the_end(text, "tool_length_unused")

    assert ended == "finished"
    assert rig.runtime.machine["program"]["travelled_mm"] == pytest.approx(38.7, abs=0.2)


@pytest.mark.parametrize(("spindle", "cycle"), [("M3", "G84"), ("M4", "G74")])
def test_the_feed_override_does_not_slow_down_a_tapping_cycle(
    workplace: Workplace, observer: Observer, spindle: str, cycle: str
) -> None:
    """Der Dialog sagt das. Wer den Regler zudreht, um den Bohrer zu schonen, erreicht nichts."""
    workplace.accept("override.set", target="feed", value=50.0)
    workplace.load(f"S600 {spindle}\nF600\nG0 X20 Y20\n{cycle} X20 Y20 Z-35 R-5\nG80\nM2\n")
    check = workplace.check()
    assert codes(check) == ["tool_length_unused", "tapping_cycle"]

    begin = time.monotonic()
    assert workplace.start(check, *codes(check))["status"] == "accepted"
    assert workplace.finish() == "finished"

    samples = [sample for sample in observer.samples() if sample.time >= begin]
    depths = [sample.pins[POSITIONS[2]] for sample in samples]
    assert min(depths) == pytest.approx(check["axes"]["z"]["min_mm"], abs=0.05)
    down = [next(sample.time for sample in samples if sample.pins[POSITIONS[2]] < z)
            for z in (-10.0, -30.0)]  # fmt: skip
    # 20 mm mit 600 mm/min. Mit dem halben Vorschub wären es 4 s.
    assert down[1] - down[0] == pytest.approx(2.0, abs=0.6)


def test_a_corner_is_as_sharp_as_the_preview_shows(
    workplace: Workplace, observer: Observer
) -> None:
    """Ohne eigene Angabe rundete LinuxCNC jede Ecke, so weit es wollte, hier um 1,5 mm (B-91)."""
    workplace.run_to_the_end(_CORNER)

    assert _distance_to_the_corner(observer) < 0.06


def test_a_program_that_rounds_its_corners_is_told_so(
    workplace: Workplace, observer: Observer
) -> None:
    """Mit eigenem ``G64`` ohne ``P`` gilt die Vorschau an Ecken nicht mehr."""
    workplace.load(f"G64\n{_CORNER}")
    check = workplace.check()

    assert [(found["code"], found["severity"]) for found in check["findings"]] == [
        ("corners_rounded", "note")
    ]
    assert workplace.start(check)["status"] == "accepted"
    assert workplace.finish() == "finished"
    assert _distance_to_the_corner(observer) > 1.0


def test_the_circles_that_linuxcnc_leaves_out_are_the_ones_foretold(
    workplace: Workplace, observer: Observer
) -> None:
    """Darauf beruht die Sperre für solche Kreise (B-92). Fährt eine neue Version sie alle, kann die
    Sperre weg."""
    half = ((-5.406, -4.896), (-2.703, -2.448), 1)
    chains = [
        LOST["back again"][0],
        LOST["after not quite 180 degrees"][0],
        [half, ((-5.406, -4.896), (-3.907, -3.538), 1)],
        [half, ((-5.406, -4.896), (-3.906, -3.538), -1)],
    ]
    lines, foretold = ["G90.1"], []
    for height, chain in enumerate(chains):
        bench = ArcBench()
        foretold.append([bench.arc(*arc) for arc in chain][-1])
        lines += ["G0 Z20", "G0 X0 Y0", f"G0 Z{height}"]
        lines += [
            f"G{3 if turns > 0 else 2} X{x} Y{y} I{i} J{j} F3000" for (x, y), (i, j), turns in chain
        ]
    workplace.rig.move("G10 L2 P1 X151.234 Y142.567 Z-40 R0")

    workplace.rig.start_program("\n".join([*lines, "M2", ""]))
    workplace.rig.until("idle", 50.0)

    time.sleep(0.05)
    assert workplace.program["state"] == "finished"
    driven = []
    for height, chain in enumerate(chains):
        (x, y), (i, j), _ = chain[-1]
        opposite = (2 * i - x + 151.234, 2 * j - y + 142.567, height - 40.0)
        places = ([sample.pins[pin] for pin in POSITIONS] for sample in observer.samples())
        driven.append(min(math.dist(place, opposite) for place in places) < 0.5)
    assert driven == foretold
    assert set(driven) == {True, False}, "sonst beweist es nichts"


@pytest.mark.parametrize("last", ["M2", "G1 X\nM2"], ids=["fine", "faulty"])
def test_the_machine_stops_soon_after_leaving_the_checked_range(
    workplace: Workplace, observer: Observer, last: str
) -> None:
    """# SAFETY: Das letzte Netz für alles, was die Prüfung nicht weiß. Bis zu einer fehlerhaften
    Zeile fährt LinuxCNC weiter, und auch dann muss es halten."""
    rig = workplace.rig
    rig.load_program(f"G1 X60 F3000\nG1 X200\nG1 X300\nG1 X390\n{last}\n")
    checked = {"min": {"x": 5.0, "y": 5.0, "z": -5.0}, "max": {"x": 60.0, "y": 5.0, "z": -5.0}}

    rig.accept("program.start", checked_range=checked)
    rig.until("idle", 20.0)

    machine = rig.machine
    assert machine["program"]["state"] == "failed"  # type: ignore[index]
    time.sleep(0.05)
    farthest = max(sample.pins[POSITIONS[0]] for sample in observer.samples())
    # Bei 50 mm/s waren es 10 mm: rund 0,1 s, bis der Abbruch wirkt, dann der Bremsweg.
    assert 60.0 < farthest < 75.0
    messages = [str(event["message"]) for event in rig.runtime.drain_events()]
    assert any("verlässt den geprüften Bereich" in message for message in messages)


_CORNER = "G53 G0 Z0\nG0 X20 Y20\nG1 X60 F3000\nG1 Y60\nM2\n"


def _distance_to_the_corner(observer: Observer) -> float:
    """Miss, wie nah die Achsen der Ecke bei X60 Y20 kamen."""
    time.sleep(0.05)
    x, y = POSITIONS[:2]
    return min(
        math.hypot(sample.pins[x] - 60.0, sample.pins[y] - 20.0) for sample in observer.samples()
    )
