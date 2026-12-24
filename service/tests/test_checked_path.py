"""Was geprüft ist, das fährt die Maschine: am echten Interpreter und am HAL (ADR-0026).

Jeder Fall hier fuhr einmal woandershin als gezeigt, ohne einen Befund.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from core.preview.job import (
    Dynamics,
    ParameterUse,
    PreviewError,
    PreviewJob,
    StartState,
    Summary,
    Unsupported,
)
from core.preview.service import PreviewService
from core.simulator import linuxcnc_available
from core.tool_data import ToolData
from tests.hal.observer import POSITIONS, Observer
from tests.hal.rig import Rig
from tests.hal.workplace import Workplace, codes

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


# ---- Der echte Interpreter, ohne laufendes LinuxCNC ----------------------------------------------


def _preview(text: str, start: StartState | None = None, parameters: bytes = b"") -> Summary:
    async def render() -> Summary:
        previews = PreviewService()
        job = PreviewJob(
            "part.ngc",
            text.encode(),
            start=start or StartState((5.0, 5.0, -5.0)),
            tools=tuple(ToolData(n, length, 6.0) for n, (_, length) in _LENGTHS.items()),
            dynamics=Dynamics(),
            parameters=parameters,
            ini=b"[RS274NGC]\nPARAMETER_FILE = x\n[TRAJ]\nLINEAR_UNITS = mm\n",
        )
        try:
            return (await previews.render(job, "library")).summary
        finally:
            await previews.close()

    return asyncio.run(render())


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
            *(2, -25.0, -5.0),
            id="length in the line of the change",
        ),
        pytest.param("G20\nT5 M6\nG0 X1 Y1\nG43 H5 Z-2.5\nM2\n", *(2, -13.5, -5.0), id="inches"),
        pytest.param("G20 T5 M6\nG0 X1\nM2\n", *(2, -5.0, -5.0), id="inches in one line"),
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
            "o<p> sub\nG21\nG0 X[#1]\nG28.1\nG20\no<p> endsub\n"
            "G20\nT5 M6\nG43\nG0 Z-2.2\no<p> call [10]\no<p> call [20]\nG28\nM2\n",
            *(2, -5.88, -5.0),
            id="units switched twice without a move in between",
        ),
        pytest.param(
            "F3000\nG0 X100 Y100 Z-20\nG42 D5\nG1 X120 Y110\nG1 X160\nG1 Y150\nG40\n"
            "M66 P0 L0\nG91\nG1 X10\nM2\n",
            *(0, 5.0, 173.0),
            id="waits for an input beside the programmed path",
        ),
        pytest.param(
            "F3000\nG0 X50 Y50\nG2 X50 Y50 I10 J0 Z-20\nG5 X70 Y70 I5 J5 P-5 Q-5\n"
            "T5 M6\nG91\nG0 Z-1\nM2\n",
            *(2, -21.0, -5.0),
            id="spline after a screw",
        ),
        pytest.param(
            "\n%\nG61\nG20 T5 M6\nG0 X1\nM2\n%\n",
            *(2, -5.0, -5.0),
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
        ("G5 X20 Y20 P-5 Q-5 F600\nM2\n", (None, 1)),  # zum ersten Mal ohne I und J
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
        ("F600\nG1 X9\nG10 L0\nM2\n", Unsupported("tool_table_reload", 3)),
        # Hier kehrt M99 aus einem Unterprogramm zurück, und das ist in Ordnung. Nach einem % fängt
        # LinuxCNC nicht noch einmal an.
        ("O1\nM98 P100 L2\nM2\nO100\nG1 X20 F3000\nM99\n", None),
        ("%\nG91\nG1 X9 F600\nM99\n%\n", None),
        ("G42 D5\nF600\nG1 X20\nT5\nG1 Y20\nG40\nG0 X30\nM6\nM2\n", None),
        ("G0 X9\nM2\nM61 Q5\n", None),
    ],
)
def test_what_the_machine_would_do_differently_is_refused(
    text: str, found: Unsupported | None
) -> None:
    assert _preview(text).unsupported == found


def test_a_spline_from_an_uncertain_place_has_no_preview() -> None:
    """# SAFETY: LinuxCNC dreht den Nullpunkt, übergeht dabei das G52 und fährt den Spline von
    irgendwo her. Ohne Spline ist die Bahn trotzdem richtig."""
    turned = "F3000\nG0 X9 Y9\nG52 X3\nG10 L2 P1 R40\n"
    assert _preview(turned + "G1 X20 Y20\nM2\n").extents[0].max_mm > 5.0

    with pytest.raises(PreviewError) as error:
        _preview(turned + "G5 X20 Y20 I5 J5 P-5 Q-5\nM2\n")

    assert error.value.line == 5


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


@pytest.mark.parametrize("program", _RANDOM_PROGRAMS, ids=["first", "second"])
def test_random_programs_run_as_checked(
    workplace: Workplace, observer: Observer, program: dict
) -> None:
    """# SAFETY: Was niemand vorhergesehen hat, findet am ehesten der Zufall. In beiden stand die
    Achse nach einem Wechsel der Einheit bis zu 13 mm neben der gezeigten Bahn."""
    for number, (x, y, z, rotation) in program["origins"].items():
        workplace.rig.move(f"G10 L2 P{number} X{x} Y{y} Z{z} R{rotation}")
    workplace.rig.move("G53 G0 X150 Y120 Z-5")
    workplace.load(program["text"])
    check = workplace.check()

    begin = time.monotonic()
    assert workplace.start(check, *codes(check))["status"] == "accepted"
    while workplace.rig.activity != "idle":
        change = workplace.rig.runtime.tool_change
        if change is not None:
            workplace.rig.request("event.ack", **change)
        time.sleep(0.02)
        assert time.monotonic() < begin + 50.0

    assert workplace.program["state"] == "finished"
    time.sleep(0.05)
    for name, pin in zip("xyz", POSITIONS, strict=True):
        places = [sample.pins[pin] for sample in observer.samples() if sample.time >= begin]
        extent = check["axes"][name]
        assert min(places) == pytest.approx(extent["min_mm"], abs=0.05), name
        assert max(places) == pytest.approx(extent["max_mm"], abs=0.05), name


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
