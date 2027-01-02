"""Vollständige Profile für jede Mesa-Karte und ein Weg, einzelne Angaben daran zu ändern."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from config.profile import MachineProfile, load_profile

BOARDS = ("7i76e", "7i95", "7i96s")
SPINDLES = (
    *(("7i76e", output) for output in ("analog", "step_dir", "on_off")),
    *(("7i95", output) for output in ("step_dir", "on_off")),
    *(("7i96s", output) for output in ("analog", "step_dir", "on_off")),
)
"""Jede Ansteuerung der Spindel, die es an jeder Karte gibt."""
_TIMES = {"pulse_ns": 2500, "pause_ns": 2500, "dir_setup_ns": 5000, "dir_hold_ns": 5000}


def closed(number: int) -> dict[str, object]:
    """Ein Öffner an diesem Eingang."""
    return {"input": number, "contact": "normally_closed"}


def opened(number: int) -> dict[str, object]:
    """Ein Schließer an diesem Eingang."""
    return {"input": number, "contact": "normally_open"}


_SPEEDS = {
    "overtravel_mm": 5,
    "fast_feed_mm_min": 600,
    "fine_feed_mm_min": 60,
    "retract_distance_mm": 2,
}


def probe(signal: Mapping[str, object]) -> dict[str, object]:
    """Ein Taster in der Spindel, der an diesem Eingang hängt."""
    return {"tool": 99, "input": signal, "max_search_distance_mm": 50, **_SPEEDS}


def toolsetter(signal: Mapping[str, object]) -> dict[str, object]:
    """Ein Messtaster vorn links auf dem Tisch."""
    return {"x_mm": 10, "y_mm": 10, "plate_diameter_mm": 20, "input": signal, **_SPEEDS}


def document(board: str = "7i76e") -> dict[str, Any]:
    """Beschreibe eine Fräse mit allem, was diese Karte überwachen kann."""
    # Zwölf Eingänge für die Achsen hat die 7i96S nicht. Dort hängen die Endschalter jeder Achse in
    # Reihe und alle Störungsmeldungen zusammen.
    is_small = board == "7i96s"
    axes = {}
    for index, (name, low, high) in enumerate((("x", 0, 400), ("y", 0, 300), ("z", -120, 0))):
        first = 1 + (2 if is_small else 4) * index
        switches = (
            {"min": closed(first), "max": closed(first), "home": closed(first + 1)}
            if is_small
            else {"min": closed(first), "max": closed(first + 1), "home": closed(first + 2)}
        )
        axes[name] = {
            "travel_min_mm": low,
            "travel_max_mm": high,
            "max_velocity_mm_min": 1500 if name == "z" else 3000,
            "max_accel_mm_s2": 300,
            "homing": {
                "method": "switch",
                "sequence": 0 if name == "z" else 1,
                "direction": "plus" if name == "z" else "minus",
                "velocity_mm_min": 600,
            },
            "drive": {
                "type": "step_dir",
                "channel": index,
                "steps_per_mm": 800,
                "reverse": False,
                **_TIMES,
                "fault": closed(7 if is_small else first + 3),
            },
            "switches": switches,
        }
    spindle: dict[str, Any] = {
        "rpm_min": 0,
        "rpm_max": 24000,
        "output": "analog",
        "enable": {"output": 0},
        "reverse": {"output": 1},
        "spinup_s": 2,
        "at_speed": opened(8 if is_small else 13),
        "fault": closed(7 if is_small else 14),
    }
    if board == "7i76e":
        spindle |= {"enable": {"output": "spinena"}, "reverse": {"output": "spindir"}}
    if board == "7i95":
        clock = {"channel": 3, "steps_per_rev": 200, **_TIMES}
        spindle |= {"output": "step_dir", "step_dir": clock}
    return {
        "profile_version": 2,
        "machine": {"name": f"Fräse mit {board}"},
        "controller": {"type": "mesa", "board": board, "ip": "10.9.9.9"},
        "safety": {"estop_feedback": closed(0)},
        "axes": axes,
        "spindle": spindle,
        "coolant": {"flood": {"output": 2}, "mist": {"output": 3}},
    }


def driven_by(output: str) -> dict[str, object]:
    """Nenne die Änderungen am Profil für diese Ansteuerung der Spindel."""
    clock = {"channel": 3, "steps_per_rev": 200, **_TIMES} if output == "step_dir" else None
    return {"spindle__output": output, "spindle__step_dir": clock}


def changed(source: Mapping[str, Any], changes: Mapping[str, object]) -> dict[str, Any]:
    """Setze einzelne Angaben, etwa ``{"axes.x.switches.min.input": 5}``. ``None`` entfernt sie."""
    result = copy.deepcopy(dict(source))
    for path, value in changes.items():
        *parents, last = path.split(".")
        node = result
        for parent in parents:
            node = node.setdefault(parent, {})
        if value is None:
            node.pop(last, None)
        else:
            node[last] = value
    return result


def as_toml(node: Mapping[str, Any], prefix: str = "") -> str:
    """Schreibe eine Struktur als TOML, erst die Werte, dann die Abschnitte."""
    values = "".join(
        f"{json.dumps(key)} = {json.dumps(value)}\n"
        for key, value in node.items()
        if not isinstance(value, dict)
    )
    tables = (
        f"[{prefix}{json.dumps(key)}]\n" + as_toml(value, f"{prefix}{json.dumps(key)}.")
        for key, value in node.items()
        if isinstance(value, dict)
    )
    return values + "".join(tables)


def load(directory: Path, board: str = "7i76e", **changes: object) -> MachineProfile:
    """Lade so ein Profil, wahlweise mit Änderungen (``axes__x__drive__reverse=True``)."""
    path = directory / f"mesa-{board}.toml"
    wanted = {name.replace("__", "."): value for name, value in changes.items()}
    path.write_text(as_toml(changed(document(board), wanted)), encoding="utf-8")
    return load_profile(path)
