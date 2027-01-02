"""Prüfpunkt P11 am echten LinuxCNC: Keine Vorschau stört die Maschine, keine hält sie auf."""

from __future__ import annotations

import asyncio
import json
import os
import resource
import signal
import statistics
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from api.schemas import ApiSchemaValidator
from core.preview.job import PreviewError
from core.simulator import linuxcnc_available
from tests.hal.rig import LONG_PROGRAM, Rig
from tests.hal.workplace import Workplace, codes

pytestmark = [
    pytest.mark.linuxcnc,
    pytest.mark.skipif(not linuxcnc_available(), reason="LinuxCNC is not installed"),
]

TOOLS = [
    {
        "tool": number,
        "pocket": number,
        "type": "end_mill",
        "length_mm": 10.0,
        "diameter_mm": 6.0,
        "comment": "",
    }
    for number in (1, 2)
]
MOVES_FOREVER = "F2000\no100 while [1]\nG1 X10\nG1 X5\no100 endwhile\nM2\n"
COUNTS_FOREVER = "#1=0\no100 while [1]\n#1=[#1+1]\no100 endwhile\nM2\n"


@pytest.fixture(scope="module")
def shared(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Workplace]:
    directory = tmp_path_factory.mktemp("rig")
    with Rig(repository_root, directory, tools=TOOLS) as rig, Workplace(rig) as workplace:
        yield workplace


@pytest.fixture
def workplace(shared: Workplace) -> Workplace:
    shared.tidy_up()
    return shared


def test_endless_programs_end_and_hold_nothing_up(workplace: Workplace) -> None:
    """# SAFETY: Eine Vorschau blockierte den Service bis zu 9,8 s, und mit ihm jeden Stopp (B-11).
    Eine endlose füllte den Speicher, bis der Rechner stand (B-38)."""
    for name, text in (("moves.ngc", MOVES_FOREVER), ("counts.ngc", COUNTS_FOREVER)):
        workplace.store.put(name, text)
    workplace.rig.start_program(LONG_PROGRAM)

    async def scenario() -> tuple[list[object], list[float], float]:
        programs = workplace.service.programs
        previews = [
            asyncio.create_task(programs.preview_stored(name, 0.05))
            for name in ("moves.ngc", "counts.ngc")
        ]
        # Die beiden fahren nacheinander. Der Bediener hat seine eigene Vorschau und Kommandos.
        latencies = []
        begin = time.monotonic()
        while not all(preview.done() for preview in previews):
            sent = time.monotonic()
            response = await workplace.execute("override.set", target="feed", value=100.0)
            latencies.append(time.monotonic() - sent)
            assert response["status"] == "accepted"
            await asyncio.sleep(0.02)
        return (
            await asyncio.gather(*previews, return_exceptions=True),
            latencies,
            time.monotonic() - begin,
        )

    results, latencies, seconds = workplace.run(scenario())

    for result in results:
        assert isinstance(result, PreviewError)
        assert result.reason == "preview_limit", result
        assert "endlos" in str(result)
    assert seconds < 40.0
    assert statistics.median(latencies) < 0.1, sorted(latencies)
    assert max(latencies) < 1.0, sorted(latencies)[-5:]
    # Größer als erlaubt war keiner der beendeten Prozesse.
    assert resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss < 700 * 1024
    assert workplace.rig.activity == "program"
    workplace.accept("program.stop")

    # Die nächste Vorschau geht sofort.
    workplace.rig.until("idle")
    begin = time.monotonic()
    workplace.load("G1 X20 F3000\nM2\n")
    # Es fährt gleich zur Seite, und nach dem Stopp steht der Fräser vielleicht noch im Teil.
    assert codes(workplace.check()) == ["low_start"]
    assert time.monotonic() - begin < 3.0


def test_an_endless_program_can_still_warm_up_the_spindle(workplace: Workplace) -> None:
    """Es braucht eine Bestätigung, und sein Fortschritt heißt „unbekannt"."""
    workplace.load(MOVES_FOREVER)
    check = workplace.check()
    assert codes(check) == ["preview_failed"]
    assert workplace.start(check)["reason"] == "confirmation_required"

    assert workplace.start(check, "preview_failed")["status"] == "accepted"
    workplace.watch(lambda program: (program["line"] or 0) >= 3)

    program = workplace.program
    assert (program["progress"], program["path_index"], program["remaining_seconds"]) == (
        None,
        None,
        None,
    )
    workplace.accept("program.stop")
    assert workplace.program["state"] == "aborted"


def test_killing_a_preview_never_disturbs_the_machine(workplace: Workplace) -> None:
    """# SAFETY: Mit den Werkzeugdaten der Steuerung hielte ein Prozess deren Sperre. Endet er
    gerade dann, steht milltask, und nach 0,6 s fällt die Steuerung aus."""
    rig = workplace.rig
    tool_data = Path.home() / ".tool.mmap"
    before = tool_data.stat()
    text = "T1 M6\nG43\nG0 Z-20\nT2 M6\nG43\nG0 Z-30\n" * 40 + "M2\n"
    for index in range(12):
        workplace.store.put(f"tools{index}.ngc", f"G0 X{index}\n{text}")
    rig.start_program(LONG_PROGRAM)

    async def killed_after(index: int, seconds: float) -> bool:
        preview = asyncio.create_task(
            workplace.service.programs.preview_stored(f"tools{index}.ngc", 0.05)
        )
        await asyncio.sleep(seconds)
        for pid in _children():
            if "core.preview.worker" in _command_line(pid):
                os.kill(pid, signal.SIGKILL)
        result = (await asyncio.gather(preview, return_exceptions=True))[0]
        return isinstance(result, PreviewError) and "Signal 9" in str(result)

    killed = [workplace.run(killed_after(index, 0.02 + 0.01 * index)) for index in range(12)]
    assert killed.count(True) >= 4, killed

    after = tool_data.stat()
    assert (after.st_ino, after.st_size) == (before.st_ino, before.st_size)
    assert rig.activity == "program"
    workplace.accept("program.stop")
    rig.until("idle")
    # LinuxCNC findet seine Werkzeuge noch.
    rig.accept("mdi.execute", line="T2 M6")
    rig.until("tool_change")
    requested = rig.runtime.tool_change
    assert requested is not None
    rig.accept("tool_change.confirm", **requested)
    rig.until("idle")
    rig.move("G43")
    assert rig.machine["tool"]["length_offset_mm"] == 10.0  # type: ignore[index]


def test_a_preview_never_writes_the_zero_points(workplace: Workplace) -> None:
    """# SAFETY: Der Interpreter schrieb bei jedem Aufruf in die Datei der Steuerung (B-71)."""
    rig = workplace.rig
    rig.move("G10 L2 P1 X12.5")
    file = rig.ini.parent / "parameters" / "xoriancnc.var"
    rig.wait(lambda: b"12.500000" in file.read_bytes(), "Nullpunkt in der Datei")
    before = (file.stat().st_ino, file.stat().st_mtime_ns, file.read_bytes())

    workplace.load("G10 L2 P1 X99\nG92 X3\nG28.1\nG0 X1\nM2\n")
    workplace.check()

    assert (file.stat().st_ino, file.stat().st_mtime_ns, file.read_bytes()) == before
    assert rig.machine["position"]["machine"]["x"] - rig.machine["position"]["work"]["x"] == 12.5  # type: ignore[index]


@pytest.mark.parametrize(
    ("text", "line", "wcs", "place"),
    [
        # Im Unterprogramm steht der Satz, nicht im Aufruf.
        (
            "o7 sub\nG0 X#1 Y5\nG1 Z-2 F600\nG0 Z5\no7 endsub\nG0 X0 Z5\no7 call [30]",
            3,
            "g54",
            (30, 5),
        ),
        # Beim ersten Durchgang der Schleife, und das System wählt das Programm selbst.
        (
            "G55\nG0 X0 Y0 Z5\no1 repeat [3]\nG91 G0 X10\nG90 G1 Z-2 F600\nG0 Z5\no1 endrepeat",
            5,
            "g55",
            (10, 0),
        ),
        # Im gedrehten System verschiebt `G52` seinen Nullpunkt mit gedreht.
        ("G55\nG52 X20 Y5\nG0 X10 Y3 Z5\nG1 Z-2 F600\nG52 X0 Y0", 4, "g55", (10, 3)),
        # In Zoll geschrieben, in Millimetern genannt.
        ("G20\nG0 X1 Y2 Z1\nG1 Z-0.1 F20", 3, "g54", (25.4, 50.8)),
        # Mit Werkzeug und Länge, und der Satz davor ist eine Zeile mit mehreren Befehlen.
        (
            "T1 M6\nG43 H1\n\n(tief)\nG0 X3 Y4 Z5 M3 S500\nG2 X13 Y4 I5 J0 Z-1 F300",
            6,
            "g54",
            (3, 4),
        ),
        ("G0 X10 Y10 Z5\nG0 X20", None, None, None),
    ],
)
def test_the_editor_learns_where_a_draft_first_cuts(
    workplace: Workplace,
    text: str,
    line: int | None,
    wcs: str | None,
    place: tuple[float, float] | None,
) -> None:
    """Die Zeile zählt der Interpreter von LinuxCNC, auch in Unterprogrammen und Schleifen."""
    workplace.rig.move("G10 L2 P1 X100 Y50 Z-60")
    workplace.rig.move("G10 L2 P2 X150 Y60 Z-70 R90")
    programs = workplace.service.programs
    preview = workplace.run(programs.preview_draft("draft.ngc", f"{text}\nM2\n", 0.05))
    document = json.loads(preview.head.read_text(encoding="ascii"))
    ApiSchemaValidator().validate_preview(document)
    assert document["paths"] == [] and document["stats"]["path_count"] > 0
    found = document["first_cut"]
    if place is None:
        assert found is None
        return
    assert (found["line"], found["wcs"]) == (line, wcs)
    assert (found["x_mm"], found["y_mm"]) == pytest.approx(place, abs=0.001)


def _children() -> list[int]:
    own = str(os.getpid())
    listed = Path(f"/proc/{own}/task/{own}/children").read_text(encoding="ascii")
    return [int(pid) for pid in listed.split()]


def _command_line(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cmdline").read_text(encoding="utf-8").replace("\0", " ")
    except OSError:
        return ""
