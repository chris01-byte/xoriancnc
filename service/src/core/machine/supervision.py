"""Aufsicht über die Prozesse einer LinuxCNC-Instanz."""

from __future__ import annotations

import os
import select
from collections.abc import Sequence
from pathlib import Path

LINUXCNC_PROCESSES = ("milltask", "io", "linuxcncsvr", "rtapi_app")
# Der Echtzeitteil kennt keine INI. Es kann ihn je Rechner nur einmal geben.
_WITHOUT_INI = "rtapi_app"

_PROC = Path("/proc")


class ProcessWatch:
    """Findet die Prozesse der eigenen Instanz und bemerkt ihr Ende sofort.

    Ein ``pidfd`` meldet das Ende auch dann, wenn der Prozess als Zombie stehen bleibt
    oder seine Nummer neu vergeben wird.
    """

    def __init__(self, ini: str, names: Sequence[str] = LINUXCNC_PROCESSES) -> None:
        self._ini = ini
        self._names = tuple(names)
        self._handles: dict[str, int] = {}

    def find(self) -> tuple[str, ...]:
        """Suche die Prozesse der Instanz und nenne die, die noch fehlen."""
        for pid in _process_ids():
            name = _name(pid)
            if name not in self._names or name in self._handles or not self._is_ours(pid, name):
                continue
            try:
                handle = os.pidfd_open(pid)
            except ProcessLookupError:
                continue
            # Zwischen Lesen und Öffnen kann der Prozess enden und die Nummer neu vergeben sein.
            if _name(pid) == name and self._is_ours(pid, name):
                self._handles[name] = handle
            else:
                os.close(handle)
        return tuple(name for name in self._names if name not in self._handles)

    def ended(self) -> tuple[str, ...]:
        """Nenne die Prozesse, die sich beendet haben."""
        if not self._handles:
            return ()
        ready, _, _ = select.select(list(self._handles.values()), [], [], 0)
        return tuple(name for name, handle in self._handles.items() if handle in ready)

    def close(self) -> None:
        """Gib die Prozesse frei."""
        for handle in self._handles.values():
            os.close(handle)
        self._handles.clear()

    def _is_ours(self, pid: int, name: str) -> bool:
        arguments = _arguments(pid)
        # Ein Zombie hat keine Argumente mehr. Er ist nie der gesuchte Prozess.
        return bool(arguments) and (name == _WITHOUT_INI or self._ini in arguments)


def running_instances() -> dict[int, str]:
    """Nenne zu jedem laufenden ``milltask`` die INI, mit der er gestartet wurde."""
    instances: dict[int, str] = {}
    for pid in _process_ids():
        if _name(pid) != "milltask":
            continue
        arguments = _arguments(pid)
        if "-ini" in arguments[:-1]:
            instances[pid] = arguments[arguments.index("-ini") + 1]
    return instances


def hal_is_open() -> bool:
    """Melde, ob jemand mit ``halrun`` arbeitet. ``halrun -U`` räumt nur auf."""
    # Ein Zombie hat keine Argumente mehr. Er arbeitet nicht.
    running = (_arguments(pid) for pid in _process_ids() if _name(pid) == "halrun")
    return any(arguments and "-U" not in arguments for arguments in running)


def processes_of(ini: str, group: int) -> list[int]:
    """Nenne alle lebenden Prozesse eines Laufs, die auf Signale hören.

    Die meisten gehören zur Prozessgruppe des Startskripts. Manche lösen sich davon, tragen aber
    die INI in den Argumenten. Ein Zombie lebt nicht mehr: In einem Container holt ihn vielleicht
    nie jemand ab.
    """
    found = []
    for pid in _process_ids():
        state, process_group = _state_and_group(pid)
        if state in {"", "Z"} or _name(pid) == _WITHOUT_INI:
            continue
        if process_group == group or ini in _arguments(pid):
            found.append(pid)
    return found


def _process_ids() -> list[int]:
    return [int(entry) for entry in os.listdir(_PROC) if entry.isdigit()]


def _state_and_group(pid: int) -> tuple[str, int]:
    # Der Name in Klammern kann selbst Leerzeichen und Klammern enthalten.
    fields = _read(pid, "stat").rpartition(")")[2].split()
    return (fields[0], int(fields[2])) if len(fields) > 2 else ("", 0)


def _name(pid: int) -> str:
    return _read(pid, "comm").strip()


def _arguments(pid: int) -> list[str]:
    return [argument for argument in _read(pid, "cmdline").split("\0") if argument]


def _read(pid: int, file: str) -> str:
    try:
        return (_PROC / str(pid) / file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
