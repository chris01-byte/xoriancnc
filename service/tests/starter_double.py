"""Ein Starter im selben Prozess wie der Test.

Es ist der echte, nur läuft er in einem Thread statt als eigenes Programm. So kann ein Test seine
Fristen verkürzen und ihm ein fremdes LinuxCNC vormachen. Als eigenes Programm läuft er in den Tests
am echten LinuxCNC.
"""

from __future__ import annotations

import socket
import threading
from collections.abc import Sequence
from pathlib import Path

from core.machine.channel import SOCKET_TYPE, FileChannel
from core.machine.starter import Starter


class StarterInAThread:
    """Steht für :class:`core.machine.control.OwnStarter`."""

    def __init__(
        self,
        runs: Path,
        memory: Path,
        *,
        executable: str = "linuxcnc",
        extra_hal: Sequence[str] = (),
    ) -> None:
        self._runs, self._memory = runs, memory
        self._executable, self._extra_hal = executable, extra_hal
        self._thread: threading.Thread | None = None
        self.starter: Starter | None = None
        """Der jetzige, oder der vom letzten Lauf."""

    def open(self) -> socket.socket:
        ours, theirs = socket.socketpair(socket.AF_UNIX, SOCKET_TYPE)
        self.starter = Starter(
            FileChannel(theirs),
            self._runs,
            self._memory,
            executable=self._executable,
            extra_hal=self._extra_hal,
        )
        self._thread = threading.Thread(target=self.starter.run, name="starter", daemon=True)
        self._thread.start()
        return ours

    def leave(self) -> str | None:
        if self._thread is not None:
            self._thread.join(40.0)
            assert not self._thread.is_alive()
        return None
