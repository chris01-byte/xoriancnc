"""Prüfpunkt P11 am echten LinuxCNC: Keine Vorschau stört die Maschine, keine hält sie auf."""

from __future__ import annotations

import asyncio
import os
import resource
import signal
import statistics
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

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


def _children() -> list[int]:
    own = str(os.getpid())
    listed = Path(f"/proc/{own}/task/{own}/children").read_text(encoding="ascii")
    return [int(pid) for pid in listed.split()]


def _command_line(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cmdline").read_text(encoding="utf-8").replace("\0", " ")
    except OSError:
        return ""
