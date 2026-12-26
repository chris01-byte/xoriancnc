"""Zeichnet auf, was der Maschinenprozess am echten LinuxCNC sieht, für ``test_activity.py``.

Nötig nur nach einem Wechsel der LinuxCNC-Version. Aufruf im Ordner ``service``::

    PYTHONPATH=src python -m tests.hal.record_status tests/fixtures/status_sequences.json
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from collections.abc import Sequence
from itertools import groupby, pairwise
from pathlib import Path

from tests.hal.observer import TOOL_CHANGE, Observer, Sample
from tests.hal.rig import ESTOP_CHAIN, SHIM, Rig
from tests.test_status_truth import SITUATIONS, TOOL

FIELDS = (
    "task_state", "task_mode", "interp_state", "exec_state", "task_paused", "inpos", "queue",
    "motion_mode", "motion_line", "current_line", "read_line", "velocity", "homing", "homed",
    "auto", "tool_change", "really_moves",
)  # fmt: skip
CONSTANTS = (
    "STATE_ESTOP", "STATE_ESTOP_RESET", "STATE_OFF", "STATE_ON",
    "MODE_MANUAL", "MODE_AUTO", "MODE_MDI",
    "INTERP_IDLE", "INTERP_READING", "INTERP_PAUSED", "INTERP_WAITING",
    "EXEC_DONE", "EXEC_WAITING_FOR_MOTION", "EXEC_WAITING_FOR_DELAY",
    "TRAJ_MODE_FREE", "TRAJ_MODE_COORD", "TRAJ_MODE_TELEOP",
    "JOG_STOP", "JOG_CONTINUOUS", "JOG_INCREMENT",
    "AUTO_RUN", "AUTO_PAUSE", "AUTO_RESUME", "AUTO_STEP",
    "NML_ERROR", "NML_TEXT", "NML_DISPLAY",
    "OPERATOR_ERROR", "OPERATOR_TEXT", "OPERATOR_DISPLAY",
)  # fmt: skip


def main(target: Path) -> int:
    """Spiele alle Lagen durch und schreibe ihre Statusfolgen."""
    import linuxcnc

    root = Path(__file__).resolve().parents[3]
    situations: dict[str, object] = {}
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        record = directory / "status.jsonl"
        os.environ.update(XORIAN_SHIM_RECORD=str(record), PYTHONPATH=str(SHIM))
        with (
            Rig(root, directory, custom_hal=ESTOP_CHAIN, tools=[TOOL]) as rig,
            Observer(directory / "samples.jsonl") as observer,
        ):
            for situation, (action, _expected, _outcome) in SITUATIONS.items():
                rig.reset()
                begin = time.monotonic()
                action(rig)
                rig.until("idle", 25.0)
                time.sleep(0.2)
                ticks = _ticks(record, begin)
                samples = [s for s in observer.samples() if s.time >= begin - 0.1]
                situations[situation] = _encoded(ticks, samples)
                print(f"{situation}: {len(ticks)} Takte", flush=True)
    document = {
        "linuxcnc": linuxcnc.version,
        "constants": {name: getattr(linuxcnc, name) for name in CONSTANTS},
        "fields": FIELDS,
        "situations": situations,
    }
    target.write_text(_one_line_per_entry(document), encoding="utf-8")
    return 0


def _ticks(record: Path, begin: float) -> list[dict[str, object]]:
    """Lies je Takt den Status und das Programmkommando, das der Takt danach gegeben hat."""
    ticks: list[dict[str, object]] = []
    for line in record.read_text("utf-8").splitlines():
        row = json.loads(line)
        if row["time"] < begin:
            continue
        if "auto" not in row:
            ticks.append({**row, "auto": None})
        elif ticks:
            ticks[-1]["auto"] = row["auto"]
    return ticks


def _encoded(ticks: Sequence[dict[str, object]], samples: Sequence[Sample]) -> list[object]:
    """Fasse gleiche Takte zusammen: ``[Anzahl, Werte]``."""
    moves = [(b.time, b.moved_since(a)) for a, b in pairwise(samples)]
    rows = []
    for tick in ticks:
        moment = float(str(tick["time"]))
        near = [moved for at, moved in moves if abs(at - moment) < 0.01]
        following = next((s for s in samples if s.time >= moment), samples[-1])
        velocity = [int(abs(v) > 1e-6) for v in tick["velocity"]]  # type: ignore[attr-defined]
        rows.append(
            [
                *(tick[name] for name in FIELDS[:11]),
                velocity,
                tick["homing"],
                tick["homed"],
                tick["auto"],
                int(following.pins[TOOL_CHANGE]),
                int(any(near)),
            ]
        )
    return [[len(list(group)), values] for values, group in groupby(rows)]


def _one_line_per_entry(document: dict[str, object]) -> str:
    """Schreibe so, dass ein Vergleich zweier Aufzeichnungen lesbar bleibt."""
    lines = ["{"]
    for name in ("linuxcnc", "constants", "fields"):
        lines.append(f" {json.dumps(name)}: {json.dumps(document[name])},")
    lines.append(' "situations": {')
    blocks = [
        f"  {json.dumps(name)}: [\n" + ",\n".join(f"   {json.dumps(row)}" for row in rows) + "\n  ]"
        for name, rows in document["situations"].items()  # type: ignore[attr-defined]
    ]
    return "\n".join([*lines, ",\n".join(blocks), " }", "}"]) + "\n"


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
