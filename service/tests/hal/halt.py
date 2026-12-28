"""Hält einen Prozess an oder tötet ihn, aber nicht mit der Sperre des ganzen HAL in der Hand.

Der Maschinenprozess liest in jedem Takt einige Pins an ihrem Namen. Dafür nimmt er die Sperre, ein
paar Mikrosekunden lang. Trifft ihn das Signal genau dann, bleibt sie zu, und der Beobachter sieht
nichts mehr. In 9 von 6000 Versuchen war es so, und daran scheiterte ein Test.
"""

from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

_LOCK_OFFSET = 8
"""``hal_data_t`` beginnt mit ``int version; unsigned long mutex;`` (``hal_priv.h``)."""
_FREEZES_WITHIN_SECONDS = 0.02


def halt(pid: int, number: signal.Signals, *, with_lock: bool = False) -> float:
    """Schicke ``SIGSTOP`` oder ``SIGKILL``. Zurück kommt der Augenblick davor.

    ``with_lock``: Warte gerade auf den schlimmsten Augenblick. Das alles tut ein eigener Prozess.
    Wer am HAL teilnimmt, den beendet LinuxCNC beim Aufräumen.
    """
    words = [str(pid), str(int(number)), *(["with_lock"] if with_lock else [])]
    command = [sys.executable, str(Path(__file__).resolve()), *words]
    done = subprocess.run(command, capture_output=True, text=True, timeout=20.0, check=False)
    assert done.returncode == 0, done.stderr
    return float(done.stdout)


def _freeze(pid: int, *, with_lock: bool) -> float:
    """Friere ihn ein, sobald er die Sperre nicht hat, oder gerade dann, wenn er sie hat."""
    while True:
        event = time.monotonic()
        os.kill(pid, signal.SIGSTOP)
        if _is_frozen(pid) and _lock_is_free() is not with_lock:
            return event
        os.kill(pid, signal.SIGCONT)
        time.sleep(0.001)


def _is_frozen(pid: int) -> bool:
    deadline = time.monotonic() + _FREEZES_WITHIN_SECONDS
    while time.monotonic() < deadline:
        threads = Path(f"/proc/{pid}/task").glob("*/stat")
        if all(stat.read_text().rpartition(")")[2].split()[0] == "T" for stat in threads):
            return True
    return False


def _lock_is_free() -> bool:
    """Sieh nach, ob sie in der nächsten Millisekunde einmal frei ist. Andere nehmen sie auch."""
    library = ctypes.CDLL("liblinuxcnchal.so.0")
    start = ctypes.c_void_p.in_dll(library, "hal_data").value
    assert start is not None, "Dieser Prozess nimmt nicht am HAL teil."
    lock = ctypes.c_ulong.from_address(start + _LOCK_OFFSET)
    deadline = time.monotonic() + 0.001
    while time.monotonic() < deadline:
        if not lock.value & 1:
            return True
    return False


def main() -> int:
    """``halt.py PID SIGNAL [with_lock]``"""
    import hal

    component = hal.component("halt")
    component.ready()
    pid, number = int(sys.argv[1]), signal.Signals(int(sys.argv[2]))
    with_lock = "with_lock" in sys.argv
    event = _freeze(pid, with_lock=with_lock)
    os.kill(pid, number)
    print(event, flush=True)
    if with_lock:
        os._exit(0)  # Sich beim HAL abzumelden, hinge an derselben Sperre.
    return 0


if __name__ == "__main__":
    sys.exit(main())
