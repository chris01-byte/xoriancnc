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
import time
from collections import OrderedDict
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal, get_args

from core.preview.job import (
    DOCUMENT_FILE,
    HEAD_FILE,
    INI_FILE,
    JOB_FILE,
    MINIMUM_DEVIATION_MM,
    PARAMETER_FILE,
    PROGRAM_FILE,
    ROUTE_FILE,
    SERVICE_VARIABLE,
    SUMMARY_FILE,
    PreviewError,
    PreviewJob,
    Summary,
)
from core.unsafe_code import first_unsafe_line

_LOGGER = logging.getLogger("xoriand.preview")
_SOURCE: Final = Path(__file__).resolve().parents[2]
# Der Prozess gibt nach 15 s Rechnen selbst auf und schreibt dann noch. Braucht er länger, bekommt
# er zu wenig Rechenzeit, oder er hängt.
_PATIENCE_SECONDS: Final = 25.0
_REMEMBERED: Final = 6
_TIME_TO_READ_SECONDS: Final = 10.0
"""So lange bleibt ein Ergebnis auf jeden Fall. Wer darauf gewartet hat, liest es erst noch."""
Purpose = Literal["display", "check", "comparison", "library"]
"""Anzeige des geladenen Programms, Startprüfung, ihr Vergleich mit einem anderen Stand der
Nullpunkte oder irgendein anderes Programm."""
_LEAST_URGENT_LAST: Final[tuple[Purpose, ...]] = ("check", "comparison", "display", "library")
_FOLDER_PREFIX: Final = "xorian-preview-"
"""Danach folgt die Nummer des Prozesses, dem der Ordner gehört."""
_OUTPUT_FILE: Final = "output.log"
_OUTPUT_BYTES: Final = 2000


@dataclass(frozen=True)
class Preview:
    """Eine fertige Vorschau. Ihre Dateien gibt es, solange der Service sie sich merkt."""

    key: str
    document: Path
    """Dokument nach ``preview.schema.json``."""
    head: Path
    """Dasselbe ohne Pfade."""
    route: Path
    """Länge und Dauer je Pfad, siehe ``core.route``."""
    summary: Summary


class PreviewOutdatedError(Exception):
    """Während die Vorschau rechnete, wurde zum selben Zweck eine neuere verlangt."""


@dataclass
class _Rendering:
    """Ein Auftrag und wofür er verlangt wurde."""

    task: asyncio.Task[Preview] = field(init=False)
    purposes: set[Purpose] = field(default_factory=set)
    waiting: int = 0
    """So viele Anfragende warten gerade darauf."""
    finished_at: float = 0.0

    def finish(self, task: asyncio.Task[Preview]) -> None:
        """Merke dir, seit wann es das Ergebnis gibt."""
        self.finished_at = time.monotonic()
        if not task.cancelled():
            task.exception()  # Sonst meldet asyncio einen Fehlschlag, den niemand abholt.


class _Slots:
    """Je Zweck rechnet ein Auftrag zugleich. So hält eine Anzeige nie eine Startprüfung auf."""

    def __init__(self) -> None:
        self._free: set[Purpose] = set(get_args(Purpose))
        self._waiting: list[asyncio.Future[None]] = []

    async def take(self, rendering: _Rendering) -> Purpose:
        """Warte auf den ersten freien Platz.

        Die Zwecke können beim Warten mehr werden: Was in der Bibliothek ansteht und jetzt gestartet
        werden soll, wartet nicht weiter auf das Programm davor.
        """
        while not (usable := rendering.purposes & self._free):
            woken = asyncio.get_running_loop().create_future()
            self._waiting.append(woken)
            try:
                await woken
            finally:
                self._waiting.remove(woken)
        # Den Platz der Startprüfung zuletzt. Sonst wartet die nächste darauf, dass eine Anzeige
        # zu Ende rechnet.
        purpose = max(usable, key=_LEAST_URGENT_LAST.index)
        self._free.remove(purpose)
        return purpose

    def give_back(self, purpose: Purpose) -> None:
        """Gib den Platz frei."""
        self._free.add(purpose)
        self.look_again()

    def look_again(self) -> None:
        """Wecke alle Wartenden, der Reihe nach."""
        for woken in self._waiting:
            if not woken.done():
                woken.set_result(None)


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
        self._results: OrderedDict[str, _Rendering] = OrderedDict()
        self._slots = _Slots()
        self._closed = False

    async def render(self, job: PreviewJob, purpose: Purpose) -> Preview:
        """Rechne eine Vorschau oder nimm eine gemerkte. Scheitert mit :class:`PreviewError`.

        Zum geladenen Programm zählt je Zweck nur der neueste Auftrag. Wer noch auf einen älteren
        wartet, bekommt :class:`PreviewOutdatedError`.
        """
        if not job.max_deviation_mm >= MINIMUM_DEVIATION_MM:
            raise PreviewError(
                f"max_deviation_mm muss mindestens {MINIMUM_DEVIATION_MM} sein.",
                reason="invalid_params",
            )
        if self._closed:
            raise PreviewError("Der Service wird gerade beendet.", reason="internal_error")
        key = job.key
        self._give_up_outdated(key, purpose)
        rendering = self._results.get(key)
        if rendering is None or _is_gone(rendering.task):
            rendering = self._results[key] = _Rendering()
            rendering.task = asyncio.create_task(self._render(job, key, rendering))
            rendering.task.add_done_callback(rendering.finish)
        rendering.purposes.add(purpose)
        self._slots.look_again()
        self._results.move_to_end(key)
        self._forget_old_results(key)
        rendering.waiting += 1
        try:
            # Geht einer der Anfragenden, rechnet der Prozess für die anderen weiter.
            await asyncio.wait({rendering.task})
            if rendering.task.cancelled():
                raise PreviewOutdatedError
            return rendering.task.result()
        finally:
            rendering.waiting -= 1
            if not rendering.waiting and rendering.purposes == {"library"}:
                # Der Editor schickt beim Tippen einen Entwurf nach dem anderen. Verlassene hielten
                # den Platz je 15 s lang besetzt. Nach dem geladenen Programm fragt gleich wieder
                # jemand.
                rendering.task.cancel()

    async def close(self) -> None:
        """Beende alle Prozesse und räume auf."""
        self._closed = True
        tasks = [rendering.task for rendering in self._results.values()]
        self._results.clear()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._directory is not None:
            shutil.rmtree(self._directory, ignore_errors=True)
            self._directory = None

    def _give_up_outdated(self, wanted: str, purpose: Purpose) -> None:
        """Beende, worauf zum selben Zweck niemand mehr wartet.

        Sonst hielte ein Endlosprogramm nach jedem geänderten Nullpunkt 15 s lang seinen Platz, und
        die Startprüfung käme erst danach an die Reihe.
        """
        if purpose == "library":
            return  # Zwei Bediengeräte blättern in verschiedenen Programmen.
        for key, rendering in self._results.items():
            if key != wanted and not rendering.task.done():
                rendering.purposes.discard(purpose)
                if not rendering.purposes:
                    rendering.task.cancel()

    def _forget_old_results(self, wanted: str) -> None:
        """Behalte die letzten Ergebnisse, auf jeden Fall aber das gerade verlangte."""
        read_by_now = time.monotonic() - _TIME_TO_READ_SECONDS
        old = [
            key
            for key, rendering in self._results.items()
            if key != wanted and rendering.task.done() and rendering.finished_at < read_by_now
        ]
        for key in old[: max(0, len(old) + 1 - _REMEMBERED)]:
            task = self._results.pop(key).task
            if not task.cancelled() and task.exception() is None:
                _discard(task.result().document.parent)

    async def _render(self, job: PreviewJob, key: str, rendering: _Rendering) -> Preview:
        text = job.program.decode("utf-8", errors="replace")
        unsafe = await asyncio.to_thread(first_unsafe_line, text)
        if unsafe is not None:
            line, reason = unsafe
            raise PreviewError(f"Diese Zeile ist gesperrt. {reason}", line=line)
        slot = await self._slots.take(rendering)
        directory: Path | None = None
        try:
            directory = self._new_directory()
            outcome = await self._run(job, directory)
        except BaseException as error:
            if directory is not None:
                _discard(directory)
            if isinstance(error, OSError):
                raise PreviewError(
                    f"Die Vorschau kann ihre Dateien nicht anlegen ({error.strerror}).",
                    reason="internal_error",
                ) from error
            raise
        finally:
            self._slots.give_back(slot)
        error = outcome.get("error")
        if error is not None:
            _discard(directory)
            if error["reason"] == "internal_error":
                _LOGGER.error("Vorschau von %s: %s", job.name, error["message"])
            raise PreviewError.from_document(error)
        return Preview(
            key=key,
            document=directory / DOCUMENT_FILE,
            head=directory / HEAD_FILE,
            route=directory / ROUTE_FILE,
            summary=Summary.from_document(outcome["summary"]),
        )

    def _new_directory(self) -> Path:
        # Nach Wochen ohne Neustart räumt Ubuntu unbenutzte Ordner aus /tmp weg.
        if self._directory is None or not self._directory.is_dir():
            _remove_leftovers()
            self._directory = Path(tempfile.mkdtemp(prefix=f"{_FOLDER_PREFIX}{os.getpid()}-"))
        return Path(tempfile.mkdtemp(dir=self._directory))

    async def _run(self, job: PreviewJob, directory: Path) -> dict[str, dict]:
        """Starte den Prozess und warte auf sein Ergebnis."""
        writing = asyncio.create_task(asyncio.to_thread(_write_job, job, directory))
        try:
            await asyncio.shield(writing)
        except asyncio.CancelledError:
            # Den Thread hält niemand auf. Erst danach lässt sich der Ordner wegräumen, auch wenn
            # uns inzwischen noch jemand abbricht.
            while not writing.done():
                with suppress(asyncio.CancelledError):
                    await asyncio.wait({writing})
            writing.exception()  # Sonst meldet asyncio einen Fehlschlag als vergessen.
            raise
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
            # Zu lange gerechnet hat er nicht, das merkt er selbst. Beim nächsten Mal hat er
            # vielleicht den Rechner für sich.
            raise PreviewError(
                "Die Vorschau antwortet nicht und wurde beendet. Vielleicht ist der Rechner gerade "
                "überlastet.",
                reason="internal_error",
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


def _discard(directory: Path) -> None:
    """Räume einen Ordner nebenher weg. Bis zu 100 MB zu löschen kann dauern."""
    asyncio.get_running_loop().run_in_executor(None, _remove, directory)


def _remove(directory: Path) -> None:
    shutil.rmtree(directory, ignore_errors=True)


def _write_job(job: PreviewJob, directory: Path) -> None:
    for name, content in (
        (PROGRAM_FILE, job.program),
        (PARAMETER_FILE, job.parameters),
        (INI_FILE, _without_hal(job.ini)),
        (JOB_FILE, job.options()),
    ):
        (directory / name).write_bytes(content)


def _remove_leftovers() -> None:
    """Räume weg, was ein getöteter Service zurückließ."""
    for folder in Path(tempfile.gettempdir()).glob(f"{_FOLDER_PREFIX}*"):
        owner = folder.name.removeprefix(_FOLDER_PREFIX).partition("-")[0]
        with suppress(OSError):
            ours = folder.lstat().st_uid == os.getuid()
            if ours and owner.isdigit() and not Path(f"/proc/{owner}").exists():
                shutil.rmtree(folder)


def _is_gone(task: asyncio.Task[Preview]) -> bool:
    """Melde, ob es dieses Ergebnis nicht mehr gibt oder es nicht mehr gelten muss."""
    if not task.done():
        return bool(task.cancelling())
    if task.cancelled():
        return True
    error = task.exception()
    if error is not None:
        # Eine volle Platte kann inzwischen wieder Platz haben. Ein falsches Programm bleibt falsch.
        return not isinstance(error, PreviewError) or error.reason == "internal_error"
    return not task.result().document.is_file()


def _environment(directory: Path, *, has_ini: bool) -> dict[str, str]:
    """Gib dem Prozess nur mit, was er braucht."""
    environment = {
        "PATH": os.environ.get("PATH", os.defpath),
        "PYTHONPATH": str(_SOURCE),
        "HOME": str(directory),
        SERVICE_VARIABLE: str(os.getpid()),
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
