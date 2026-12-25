"""Schiebt sich im Maschinenprozess vor das echte Modul ``linuxcnc``.

Damit lassen sich am echten LinuxCNC Kommandos verschlucken und aufzeichnen, was der Prozess in
jedem Takt sieht. Eingeschaltet wird das über Umgebungsvariablen, siehe ``tests/hal/rig.py``:

``XORIAN_SHIM_DEAF``
    Datei mit Kommandos, die LinuxCNC nie erreichen, je Zeile eines. ``jog 0`` meint nur
    ``command.jog(0, …)``. Sie wird vor jedem Kommando gelesen.
``XORIAN_SHIM_RECORD``
    Datei, in die jeder Status und jedes Programmkommando als JSON-Zeile geschrieben werden.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
from pathlib import Path
from types import ModuleType

_HERE = Path(__file__).resolve().parent


def _load_the_real_module():  # type: ignore[no-untyped-def]
    this = sys.modules[__name__]
    for directory in sys.path:
        if Path(directory or ".").resolve() == _HERE:
            continue
        for path in Path(directory or ".").glob("linuxcnc*.so"):
            spec = importlib.util.spec_from_file_location("linuxcnc", path)
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            # Das echte Modul trägt sich beim Laden selbst unter seinem Namen ein.
            sys.modules[__name__] = this
            return module
    raise ImportError("Das echte Modul linuxcnc ist nicht zu finden.")


_real = _load_the_real_module()
globals().update({name: value for name, value in vars(_real).items() if name[:2] != "__"})

_DEAF = os.environ.get("XORIAN_SHIM_DEAF")
_RECORD = os.environ.get("XORIAN_SHIM_RECORD")
_FIELDS = (
    "task_state", "task_mode", "interp_state", "exec_state", "task_paused", "inpos", "queue",
    "motion_mode", "motion_line", "current_line", "read_line",
)  # fmt: skip


def _record(row: dict[str, object]) -> None:
    if _RECORD is not None:
        with open(_RECORD, "a", encoding="utf-8") as file:
            file.write(json.dumps({"time": time.monotonic(), **row}) + "\n")


class Command:
    """``linuxcnc.command``, das bei Bedarf nichts weitergibt."""

    def __init__(self) -> None:
        self._command = _real.command()

    def __getattr__(self, name: str):  # type: ignore[no-untyped-def]
        method = getattr(self._command, name)

        def send(*arguments: object) -> object:
            if _DEAF is not None:
                deaf = set(Path(_DEAF).read_text(encoding="utf-8").splitlines())
                if deaf & {name, f"{name} {arguments[0]}" if arguments else name}:
                    return None
            if name == "auto":
                _record({"auto": arguments[0]})
            return method(*arguments)

        return send


class Stat:
    """``linuxcnc.stat``, das bei Bedarf mitschreibt."""

    def __init__(self) -> None:
        object.__setattr__(self, "_stat", _real.stat())

    def __getattr__(self, name: str):  # type: ignore[no-untyped-def]
        return getattr(self._stat, name)

    def poll(self) -> None:
        self._stat.poll()
        joints = self._stat.joint[: self._stat.joints]
        _record(
            {
                **{name: getattr(self._stat, name) for name in _FIELDS},
                "velocity": [joint["velocity"] for joint in joints],
                "homing": [joint["homing"] for joint in joints],
                "homed": list(self._stat.homed[: self._stat.joints]),
            }
        )


# Unter diesen Namen sucht der Maschinenprozess sie.
command, stat = Command, Stat


class _Shim(ModuleType):
    """Reicht Einstellungen wie ``nmlfile`` an das echte Modul weiter."""

    def __setattr__(self, name: str, value: object) -> None:
        super().__setattr__(name, value)
        setattr(_real, name, value)


sys.modules[__name__].__class__ = _Shim
