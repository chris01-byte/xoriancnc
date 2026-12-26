"""Eigene HAL-Zeilen der Maschine, etwa für eine Bremse oder ein Handrad (ADR-0028).

SAFETY: LinuxCNC runs what they say, and its realtime part does so with the rights of the system.
So they never come from a profile, which everybody who may operate can change, only from a file that
belongs to root.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Final

from core.errors import SimulatorRuntimeError
from core.operation_log import record

CUSTOM_HAL_FILE: Final = Path("/etc/xoriancnc/custom.hal")


def read_custom_hal(path: Path = CUSTOM_HAL_FILE, owner: int = 0) -> tuple[str, ...]:
    """Lies die eigenen Zeilen. Ohne Datei gibt es keine.

    SAFETY: A file that somebody else could have changed stops the start. Leaving its lines out
    would be worse: They may release a brake or switch something off.
    """
    if path.is_symlink():
        # SAFETY: One that leads nowhere would look like a missing file.
        raise SimulatorRuntimeError(
            f"{path} ist nur ein Verweis. Die Datei selbst muss dort liegen. Bis dahin startet die "
            "Steuerung nicht."
        )
    try:
        with path.open(encoding="utf-8") as file:
            for status in (os.fstat(file.fileno()), path.parent.stat()):
                if status.st_uid != owner or stat.S_IMODE(status.st_mode) & 0o022:
                    raise SimulatorRuntimeError(
                        f"{path} und ihr Ordner müssen root gehören, und niemand sonst darf darin "
                        "schreiben. Bis dahin startet die Steuerung nicht."
                    )
            text = file.read().removesuffix("\n")
            # Nur der Zeilenumbruch trennt, wie bei LinuxCNC. ``splitlines`` kennt noch andere.
            lines = tuple(text.split("\n")) if text else ()
    except FileNotFoundError:
        return ()
    except (OSError, UnicodeDecodeError) as error:
        raise SimulatorRuntimeError(f"{path} lässt sich nicht lesen: {error}.") from error
    record("control", "info", f"Eigene HAL-Zeilen aus {path}: {len(lines)}.")
    return lines
