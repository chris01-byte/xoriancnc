"""Alles, womit das Werkzeug den Rechner anfasst. Die Tests ersetzen es durch eine Attrappe."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator, Mapping, Sequence
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import IO, Any, Final

HEALTH: Final = "http://127.0.0.1:8400/api/v1/health"
_LOCK: Final = "/run/lock/xoriancnc.lock"


class Failure(Exception):  # noqa: N818 - so heißt es auch in den Meldungen
    """Daraus wird nichts. Der Text sagt, warum und was hilft."""

    def __init__(self, text: str, said: str = "") -> None:
        super().__init__(text)
        self.said = said
        """Was ein gescheitertes Programm selbst dazu gesagt hat."""


class Computer:
    """Der echte Rechner."""

    def path(self, place: str) -> Path:
        """Nenne den Ort einer Datei."""
        return Path(place)

    # ---- Dateien -----------------------------------------------------------------------------

    def read(self, place: str) -> str | None:
        """Lies eine Datei, ``None``, wenn es sie nicht gibt."""
        with suppress(OSError, UnicodeDecodeError):
            return self.path(place).read_text(encoding="utf-8")
        return None

    @contextlib.contextmanager
    def new_file(self, place: str, mode: int = 0o644) -> Iterator[IO[bytes]]:
        """Ersetze eine Datei, sodass auch ein Stromausfall nie eine halbe hinterlässt.

        Sie gilt erst, wenn der Block ohne Fehler endet.
        """
        path = self.path(place)
        self.make_folder(str(Path(place).parent))
        new = path.with_name(f".{path.name}.new")
        new.unlink(missing_ok=True)
        try:
            with new.open("xb") as file:
                new.chmod(mode)
                yield file
                file.flush()
                self._onto_the_disk(file.fileno())
            new.replace(path)
        finally:
            new.unlink(missing_ok=True)
        self._sync_folder(path.parent)

    def write(self, place: str, text: str, mode: int = 0o644) -> None:
        """Ersetze eine Textdatei, ganz oder gar nicht."""
        with self.new_file(place, mode) as file:
            file.write(text.encode("utf-8"))

    def make_folder(self, place: str, mode: int = 0o755) -> None:
        """Lege einen Ordner an, falls er fehlt."""
        self.path(place).mkdir(mode=mode, parents=True, exist_ok=True)

    def link(self, place: str, target: str) -> None:
        """Lass ``place`` auf ``target`` zeigen, in einem einzigen Schritt."""
        path = self.path(place)
        self.make_folder(str(Path(place).parent))
        new = path.with_name(f".{path.name}.new")
        new.unlink(missing_ok=True)
        new.symlink_to(target)
        new.replace(path)
        self._sync_folder(path.parent)

    def target_of(self, place: str) -> str | None:
        """Nenne, wohin ein Verweis zeigt, ``None``, wenn dort keiner ist."""
        with suppress(OSError):
            return os.readlink(self.path(place))
        return None

    def remove(self, place: str) -> None:
        """Entferne eine Datei, einen Verweis oder einen ganzen Ordner."""
        path = self.path(place)
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
        with suppress(OSError):
            self._sync_folder(path.parent)

    def move(self, place: str, target: str) -> None:
        """Benenne etwas um. Das Ziel darf es noch nicht geben."""
        if self.path(target).exists():
            raise Failure(f"{target} gibt es schon.")
        self.path(place).rename(self.path(target))
        self._sync_folder(self.path(target).parent)

    def sync(self) -> None:
        """Warte, bis alles auf der Platte steht."""
        os.sync()

    def free_megabytes(self, place: str) -> int:
        """Nenne den freien Platz."""
        return shutil.disk_usage(self.path(place)).free // (1024 * 1024)

    def _sync_folder(self, folder: Path) -> None:
        descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            self._onto_the_disk(descriptor)
        finally:
            os.close(descriptor)

    @staticmethod
    def _onto_the_disk(descriptor: int) -> None:
        os.fsync(descriptor)

    # ---- Programme ---------------------------------------------------------------------------

    def run(
        self,
        *command: str,
        folder: str | None = None,
        environment: Mapping[str, str] | None = None,
        output: IO[bytes] | None = None,
        source: IO[bytes] | None = None,
        shows: bool = False,
    ) -> str:
        """Führe ein Programm aus und liefere, was es ausgibt. Scheitert es, sagt der Fehler warum.

        ``output`` nimmt seine Ausgabe auf, ``source`` ist seine Eingabe, und mit ``shows`` sieht
        sie, wer vor dem Rechner sitzt.
        """
        result = subprocess.run(
            command,
            # Der Ordner, in dem jemand steht, kann gerade der einer alten Version sein.
            cwd=self.path(folder or "/"),
            env=None if environment is None else {**os.environ, **environment},
            stdin=source or subprocess.DEVNULL,
            stdout=output or (None if shows else subprocess.PIPE),
            stderr=None if shows else subprocess.PIPE,
            check=False,
        )
        if result.returncode:
            # Manche sagen es auf der einen Ausgabe, manche auf der anderen.
            told = (result.stderr or b"").strip() or (result.stdout or b"").strip()
            said = told[-2000:].decode("utf-8", "replace")
            text = f"„{' '.join(command)[:90]}“ ist gescheitert"
            raise Failure(f"{text}:\n{said}" if said else f"{text}.", said)
        return (result.stdout or b"").decode("utf-8", "replace") if output is None else ""

    def succeeds(self, *command: str) -> bool:
        """Melde nur, ob ein Programm ohne Fehler endet."""
        try:
            self.run(*command)
        except (Failure, OSError):
            return False
        return True

    def health(self) -> Mapping[str, Any] | None:
        """Frage den Service nach seinem Zustand, ``None``, wenn er nicht antwortet."""
        # Ein Proxy hat hier nichts zu suchen.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(HEALTH, timeout=3.0) as response:
                return dict(json.load(response))
        except urllib.error.HTTPError as error:
            # 503 ist auch eine Antwort: Der Service läuft, nur die Steuerung nicht.
            with suppress(ValueError):
                return dict(json.load(error))
        except (OSError, ValueError):
            pass
        return None

    # ---- Zeit und Mensch ---------------------------------------------------------------------

    def now(self) -> float:
        """Eine Uhr, die nur vorwärts geht."""
        return time.monotonic()

    def date(self) -> datetime:
        """Die Uhrzeit."""
        return datetime.now()

    def sleep(self, seconds: float) -> None:
        """Warte."""
        time.sleep(seconds)

    def say(self, text: str) -> None:
        """Sage etwas.

        SAFETY: A closed terminal must not break off a trial. Then nobody listens, and it goes on.
        """
        try:
            print(text, flush=True)
        except OSError:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115

    def asks(self, question: str) -> bool:
        """Frage den Menschen vor dem Rechner. Ohne einen ist die Antwort Nein."""
        if not sys.stdin.isatty():
            return False
        return input(f"{question} [j/N] ").strip().lower() in {"j", "ja"}

    def is_locked(self, place: str) -> bool:
        """Melde, ob ein anderes Programm gerade diese Sperre hält, so wie apt und dpkg."""
        with suppress(FileNotFoundError), self.path(place).open("r+b") as lock:
            try:
                fcntl.lockf(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (BlockingIOError, PermissionError):
                return True
        return False

    @contextlib.contextmanager
    def alone(self) -> Iterator[None]:
        """Lass niemanden sonst zugleich installieren oder aktualisieren."""
        place = self.path(_LOCK)
        place.parent.mkdir(parents=True, exist_ok=True)
        with place.open("w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise Failure("Es läuft schon ein Update oder eine Installation.") from error
            yield

    @contextlib.contextmanager
    def undisturbed(self) -> Iterator[None]:
        """Lass niemanden mittendrin abbrechen, auch kein geschlossenes Terminal."""
        numbers: Sequence[signal.Signals] = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

        def wait(*_: object) -> None:
            self.say("Das lässt sich jetzt nicht mehr abbrechen. Es dauert nicht lange.")

        before = {number: signal.signal(number, wait) for number in numbers}
        try:
            yield
        finally:
            for number, handler in before.items():
                signal.signal(number, handler)
