"""Lässt Vorschauen in eigenen Prozessen rechnen und merkt sich die letzten Ergebnisse.

SAFETY: The service never interprets a program itself. Whatever a program does to the interpreter,
endless loops, too much memory or a crash, ends with its process, and stops never have to wait.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import signal
import sys
import tempfile
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from core.preview.job import (
    DOCUMENT_FILE,
    INI_FILE,
    JOB_FILE,
    MINIMUM_DEVIATION_MM,
    PARAMETER_FILE,
    PROGRAM_FILE,
    ROUTE_FILE,
    SUMMARY_FILE,
    PreviewError,
    PreviewJob,
    Summary,
)
from core.unsafe_code import first_unsafe_line

_LOGGER = logging.getLogger("xoriand.preview")
_SOURCE: Final = Path(__file__).resolve().parents[2]
# Der Prozess gibt nach 15 s Rechnen selbst auf und schreibt dann noch. Danach hängt er.
_PATIENCE_SECONDS: Final = 25.0
_REMEMBERED: Final = 6
_OUTPUT_FILE: Final = "output.log"
_OUTPUT_BYTES: Final = 2000


@dataclass(frozen=True)
class Preview:
    """Eine fertige Vorschau. Ihre Dateien gibt es, solange der Service sie sich merkt."""

    key: str
    document: Path
    """Dokument nach ``preview.schema.json``."""
    route: Path
    """Länge und Dauer je Pfad, siehe ``core.route``."""
    summary: Summary


class PreviewService:
    """Nimmt Aufträge an. Gleiche Aufträge rechnet er nur einmal, auch solche, die scheitern."""

    def __init__(
        self,
        *,
        patience_seconds: float = _PATIENCE_SECONDS,
        worker: Sequence[str] = ("-m", "core.preview.worker"),
    ) -> None:
        self._patience_seconds = patience_seconds
        self._worker = tuple(worker)
        self._directory: Path | None = None
        self._results: OrderedDict[str, asyncio.Task[Preview]] = OrderedDict()
        # Wer nur in fremden Programmen blättert, soll den Start nie aufhalten.
        self._slots = {True: asyncio.Semaphore(2), False: asyncio.Semaphore(1)}

    async def render(self, job: PreviewJob, *, urgent: bool = False) -> Preview:
        """Rechne eine Vorschau oder nimm eine gemerkte. Scheitert mit :class:`PreviewError`.

        ``urgent`` ist, worauf der Bediener an der Maschine wartet.
        """
        if not job.max_deviation_mm >= MINIMUM_DEVIATION_MM:
            raise PreviewError(
                f"max_deviation_mm muss mindestens {MINIMUM_DEVIATION_MM} sein.",
                reason="invalid_params",
            )
        key = job.key
        task = self._results.get(key)
        if task is None or task.cancelled():
            task = asyncio.create_task(self._render(job, key, self._slots[urgent]))
            # Sonst meldet asyncio einen Fehlschlag, den niemand mehr abholt, als vergessen.
            task.add_done_callback(lambda done: done.cancelled() or done.exception())
            self._results[key] = task
        self._results.move_to_end(key)
        self._forget_old_results(key)
        # Geht der Anfragende, rechnet der Prozess weiter: Gleich fragt jemand noch einmal.
        return await asyncio.shield(task)

    async def close(self) -> None:
        """Beende alle Prozesse und räume auf."""
        tasks = list(self._results.values())
        self._results.clear()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._directory is not None:
            shutil.rmtree(self._directory, ignore_errors=True)
            self._directory = None

    def _forget_old_results(self, wanted: str) -> None:
        """Behalte die letzten Ergebnisse, auf jeden Fall aber das gerade verlangte."""
        finished = [key for key, task in self._results.items() if task.done() and key != wanted]
        for key in finished[: max(0, len(self._results) - _REMEMBERED)]:
            task = self._results.pop(key)
            if not task.cancelled() and task.exception() is None:
                shutil.rmtree(task.result().document.parent, ignore_errors=True)

    async def _render(self, job: PreviewJob, key: str, slot: asyncio.Semaphore) -> Preview:
        text = job.program.decode("utf-8", errors="replace")
        unsafe = await asyncio.to_thread(first_unsafe_line, text)
        if unsafe is not None:
            line, reason = unsafe
            raise PreviewError(f"Diese Zeile ist gesperrt. {reason}", line=line)
        async with slot:
            directory = self._new_directory()
            try:
                outcome = await self._run(job, directory)
            except BaseException:
                shutil.rmtree(directory, ignore_errors=True)
                raise
        error = outcome.get("error")
        if error is not None:
            shutil.rmtree(directory, ignore_errors=True)
            if error["reason"] == "internal_error":
                _LOGGER.error("Vorschau von %s: %s", job.name, error["message"])
            raise PreviewError(error["message"], line=error["line"], reason=error["reason"])
        return Preview(
            key=key,
            document=directory / DOCUMENT_FILE,
            route=directory / ROUTE_FILE,
            summary=Summary.from_document(outcome["summary"]),
        )

    def _new_directory(self) -> Path:
        if self._directory is None:
            self._directory = Path(tempfile.mkdtemp(prefix="xorian-preview-"))
        return Path(tempfile.mkdtemp(dir=self._directory))

    async def _run(self, job: PreviewJob, directory: Path) -> dict[str, dict]:
        """Starte den Prozess und warte auf sein Ergebnis."""
        for name, content in (
            (PROGRAM_FILE, job.program),
            (PARAMETER_FILE, job.parameters),
            (INI_FILE, _without_hal(job.ini)),
            (JOB_FILE, job.options()),
        ):
            (directory / name).write_bytes(content)
        with (directory / _OUTPUT_FILE).open("wb") as output:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-P",
                *self._worker,
                str(directory),
                cwd=directory,
                env=_environment(directory, has_ini=bool(job.ini)),
                stdin=asyncio.subprocess.DEVNULL,
                # Ein Programm kann beliebig viel ausgeben, etwa mit (PRINT,…). Das braucht niemand.
                stdout=asyncio.subprocess.DEVNULL,
                stderr=output,
            )
        try:
            code = await asyncio.wait_for(process.wait(), self._patience_seconds)
        except TimeoutError as error:
            raise PreviewError(
                "Die Vorschau antwortet nicht und wurde beendet. Das Programm ist endlos oder "
                "sehr groß.",
                reason="preview_limit",
            ) from error
        finally:
            if process.returncode is None:
                # SAFETY: This may hit at any moment. The process shares nothing with LinuxCNC.
                process.kill()
                await process.wait()
        try:
            return json.loads((directory / SUMMARY_FILE).read_bytes())
        except (OSError, ValueError) as error:
            output = _last_output(directory)
            _LOGGER.error("Vorschau von %s ohne Ergebnis. %s", job.name, output)
            raise _crash(code) from error


def _environment(directory: Path, *, has_ini: bool) -> dict[str, str]:
    """Gib dem Prozess nur mit, was er braucht."""
    environment = {
        "PATH": os.environ.get("PATH", os.defpath),
        "PYTHONPATH": str(_SOURCE),
        "HOME": str(directory),
        # Fehlermeldungen von LinuxCNC werden ausgewertet, also nie übersetzt.
        "LC_ALL": "C.UTF-8",
    }
    if has_ini:
        environment["INI_FILE_NAME"] = str(directory / INI_FILE)
    return environment


def _last_output(directory: Path) -> str:
    """Lies, was der Prozess zuletzt gemeldet hat, für das Protokoll."""
    with (directory / _OUTPUT_FILE).open("rb") as output:
        output.seek(max(0, output.seek(0, os.SEEK_END) - _OUTPUT_BYTES))
        return output.read().decode("utf-8", errors="replace").strip()


def _without_hal(ini: bytes) -> bytes:
    """Verbiete dem Interpreter, HAL-Pins zu lesen.

    SAFETY: For that he would join the HAL of the running machine. Killed at the wrong moment, he
    would leave its lock behind.
    """
    return ini.replace(b"[RS274NGC]\n", b"[RS274NGC]\nHAL_PIN_VARS = 0\n")


def _crash(code: int) -> PreviewError:
    if code in (-signal.SIGXCPU, -signal.SIGXFSZ):
        return PreviewError(
            "Die Vorschau wurde abgebrochen. Das Programm ist endlos oder sehr groß.",
            reason="preview_limit",
        )
    how = f"Signal {-code}" if code < 0 else f"Exit-Code {code}"
    return PreviewError(f"Der Vorschauinterpreter ist abgestürzt ({how}).", reason="internal_error")
