"""Einstieg des Vorschauprozesses. Der Service startet ihn für jede Vorschau neu (ADR-0026).

Aufruf: ``python -m core.preview.worker ORDNER``. Auftrag und Ergebnis liegen in diesem Ordner,
und außerhalb schreibt er nichts.
"""

from __future__ import annotations

import ctypes
import json
import os
import resource
import signal
import sys
from array import array
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Final

from core.preview.interpreter import interpret
from core.preview.job import (
    DOCUMENT_FILE,
    HEAD_FILE,
    JOB_FILE,
    PROGRAM_FILE,
    ROUTE_FILE,
    SERVICE_VARIABLE,
    SUMMARY_FILE,
    PreviewError,
    PreviewJob,
    Summary,
    job_from_options,
)
from core.preview.recorder import Limits, Recorder
from core.state_machine import COORDINATE_SYSTEMS

_MEMORY_BYTES: Final = 600 * 1024 * 1024
_FILE_BYTES: Final = 256 * 1024 * 1024
# Nur ein Netz. Rechnet der Interpreter ordentlich, gibt schon die Aufzeichnung auf.
_CPU_SECONDS: Final = 30
_COMPARING_SECONDS: Final = 8.0
"""Darauf wartet der Bediener noch nach der eigentlichen Vorschau."""
_ZERO_BOUNDS: Final = {"min": [0.0, 0.0, 0.0], "max": [0.0, 0.0, 0.0]}


def main(arguments: Sequence[str]) -> int:
    """Rechne eine Vorschau. Ein Fehler steht danach in der Zusammenfassung."""
    directory = Path(arguments[0])
    end_with_the_service()
    limit_resources()
    try:
        job = job_from_options((directory / JOB_FILE).read_bytes())
        job = PreviewJob(**{**vars(job), "program": (directory / PROGRAM_FILE).read_bytes()})
        if job.other_starts:
            _, summary = interpret(job, directory, limits=Limits(_COMPARING_SECONDS))
        else:
            recorder, summary = interpret(job, directory)
            now = datetime.now(UTC)
            for name, has_paths in ((DOCUMENT_FILE, True), (HEAD_FILE, False)):
                with (directory / name).open("w", encoding="ascii") as document:
                    write_document(document, job, recorder, summary, now, has_paths=has_paths)
            write_route(directory / ROUTE_FILE, recorder)
        outcome = {"summary": json.loads(summary.as_json())}
    except PreviewError as error:
        outcome = {"error": error.as_document()}
    except MemoryError:
        text = "Die Vorschau braucht zu viel Speicher. Das Programm ist endlos oder sehr groß."
        outcome = {"error": PreviewError(text, reason="preview_limit").as_document()}
    (directory / SUMMARY_FILE).write_text(json.dumps(outcome), encoding="ascii")
    return 0


def end_with_the_service() -> None:
    """Ende auch dann, wenn der Service ohne Vorwarnung verschwindet, etwa durch ``kill -9``."""
    # PR_SET_PDEATHSIG. Sonst rechnete ein Endlosprogramm noch 15 s neben dem neuen Service weiter.
    ctypes.CDLL(None).prctl(1, signal.SIGKILL)
    if os.environ.get(SERVICE_VARIABLE, str(os.getppid())) != str(os.getppid()):
        sys.exit("Der Service ist schon beendet.")  # kein Signal mehr für einen, der eher starb


def limit_resources() -> None:
    """Nimm diesem Prozess alles, womit ein Programm dem Rechner schaden könnte."""
    os.nice(10)
    _limit(resource.RLIMIT_AS, _MEMORY_BYTES)
    _limit(resource.RLIMIT_FSIZE, _FILE_BYTES)
    _limit(resource.RLIMIT_CPU, _CPU_SECONDS)
    _limit(resource.RLIMIT_CORE, 0)
    # SAFETY: LinuxCNC hands the names of subprograms to a shell. The service refuses such
    # programs before (core.unsafe_code), this is the second barrier: No other process, no shell.
    _limit(resource.RLIMIT_NPROC, 0)


def _limit(what: int, amount: int) -> None:
    _, hard = resource.getrlimit(what)
    if hard != resource.RLIM_INFINITY:
        amount = min(amount, hard)
    resource.setrlimit(what, (amount, amount))


def write_document(
    file: IO[str],
    job: PreviewJob,
    recorder: Recorder,
    summary: Summary,
    now: datetime,
    *,
    has_paths: bool = True,
) -> None:
    """Schreibe das Dokument nach ``preview.schema.json``, Pfad für Pfad, um Speicher zu sparen."""
    points, paths = recorder.points, recorder.paths
    # Jeder Pfad reicht bis zum Anfang des nächsten. Ein Programm ohne Bewegung hat keinen.
    ends = [*(path.first_point for path in paths), len(points) // 3][1:]
    lengths = {
        motion: round(sum(path.length_mm for path in paths if path.motion == motion), 3)
        for motion in ("feed", "rapid")
    }
    head = {
        "v": 1,
        "program": job.name,
        "units": "mm",
        "generated_at": now.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "max_deviation_mm": job.max_deviation_mm,
        "bounds": _bounds(points),
        "stats": {
            "length_feed_mm": lengths["feed"],
            "length_rapid_mm": lengths["rapid"],
            "estimated_seconds": round(summary.seconds.total() or 0.0, 1),
            "path_count": len(paths),
        },
        "tools": [{"tool": tool.number, "first_line": tool.line} for tool in summary.tools],
        "first_cut": _first_cut(recorder, summary),
    }
    file.write(json.dumps(head, separators=(",", ":"))[:-1])
    file.write(',"paths":[')
    for index, (path, end) in enumerate(zip(paths, ends, strict=True) if has_paths else ()):
        coordinates = [round(value, 4) for value in points[3 * path.first_point : 3 * end]]
        document = {
            "motion": path.motion,
            "line": path.line,
            "tool": path.tool,
            "points": coordinates,
        }
        file.write("," if index else "")
        file.write(json.dumps(document, separators=(",", ":")))
    file.write("]}")


def _first_cut(recorder: Recorder, summary: Summary) -> dict[str, object] | None:
    found = recorder.first_cut(summary.whereabouts)
    if found is None:
        return None
    line, system, x_mm, y_mm = found
    wcs = COORDINATE_SYSTEMS[system - 1]
    return {"line": line, "wcs": wcs, "x_mm": round(x_mm, 4), "y_mm": round(y_mm, 4)}


def _bounds(points: array[float]) -> dict[str, list[float]]:
    if not points:
        return dict(_ZERO_BOUNDS)
    return {
        "min": [round(min(points[axis::3]), 4) for axis in range(3)],
        "max": [round(max(points[axis::3]), 4) for axis in range(3)],
    }


def write_route(target: Path, recorder: Recorder) -> None:
    """Schreibe je Pfad Zeile, Länge und die drei Zeiten. ``core.route`` liest das."""
    table = array("f")
    for path in recorder.paths:
        feed = path.seconds if path.motion == "feed" else 0.0
        table.extend((path.line, path.length_mm, feed, path.seconds - feed, path.dwell_seconds))
    with target.open("wb") as file:
        table.tofile(file)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
