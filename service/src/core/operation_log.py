"""Protokoll: Was wurde wann von wem verlangt, und was geschah (B-50).

Jedes Modul meldet sich über das gewöhnliche ``logging``. :func:`record` ergänzt Art und
Einzelheiten. Ein eigener Thread schreibt ins Systemjournal und in eine Datei je Monat. Eine träge
Platte hält deshalb nie ein Kommando auf.
"""

from __future__ import annotations

import contextlib
import json
import logging
import logging.handlers
import os
import queue
import re
import sys
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Literal, cast

from core.errors import plain_reason

Kind = Literal[
    "command",
    "state",
    "message",
    "control",
    "profile",
    "program",
    "commissioning",
    "access",
    "fault",
]
Severity = Literal["info", "warning", "error"]

LOGGER_NAME = "xoriand"
_LEVELS = {"info": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}
_MONTH = re.compile(r"\d{4}-(?:0[1-9]|1[0-2])")
_SUFFIX = ".jsonl"
_READ_BLOCK_BYTES = 65_536
# Grenzen, weil manches von fremden Geräten kommt und das Protokoll nicht die Platte füllen darf.
_TEXT_LIMIT = 500
_TRACE_LIMIT = 4_000
_DETAILS_LIMIT = 8_000
_MONTH_LIMIT_BYTES = 100 * 1024 * 1024
_REPEAT_FAULT_SECONDS = 600.0
# Nennt der Text einen Messwert, ist er in jedem Takt ein anderer.
_CHANGED_FAULT_SECONDS = 10.0


def record(kind: Kind, severity: Severity, text: str, **data: object) -> None:
    """Halte einen Vorgang im Protokoll fest."""
    logging.getLogger(LOGGER_NAME).log(
        _LEVELS[severity], "%s", text, extra={"kind": kind, "data": data}
    )


def journal_only(text: str) -> None:
    """Schreibe eine Zeile nur ins Systemjournal, etwa die Ausgabe von LinuxCNC."""
    logging.getLogger(LOGGER_NAME).info("%s", text, extra={"kind": None, "data": {}})


class FaultLog:
    """Protokolliert, was sich in jedem Takt wiederholt, nur alle paar Minuten."""

    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger
        self._last: dict[str, tuple[str, float]] = {}

    def report(self, place: str, error: Exception) -> None:
        """Halte ``error`` mit Fehlerspur fest, wenn er neu ist oder schon lange anhält."""
        if self._is_news(place, str(error)):
            self._logger.error(place, exc_info=error)

    def note(self, kind: Kind, text: str) -> None:
        """Halte ebenso etwas fest, das kein Fehler des Service ist, etwa was Fremde schicken."""
        if self._is_news(kind, text):
            record(kind, "warning", text)

    def _is_news(self, place: str, text: str) -> bool:
        now = time.monotonic()
        last_text, last_at = self._last.get(place, (None, float("-inf")))
        pause = _REPEAT_FAULT_SECONDS if text == last_text else _CHANGED_FAULT_SECONDS
        if now - last_at <= pause:
            return False
        self._last[place] = (text, now)
        return True


def default_log_directory() -> Path:
    """Gib den üblichen Ordner des Protokolls zurück."""
    return Path.home() / ".xoriancnc" / "log"


class OperationLog:
    """Schreibt das Protokoll, solange der Service läuft, und liest es für die Oberfläche."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory.expanduser()
        journal = logging.StreamHandler(sys.stderr)
        journal.setFormatter(_JournalFormatter())
        records: queue.SimpleQueue[logging.LogRecord] = queue.SimpleQueue()
        self._running = False
        self._handler = _QueueHandler(records)
        self._listener = logging.handlers.QueueListener(
            records, _MonthlyFileHandler(self._directory), journal
        )

    def start(self) -> None:
        """Nimm ab jetzt alles auf, was der Service und seine Bibliotheken melden.

        SAFETY: A folder that cannot be created must not cost the machine its screen. Then only the
        system journal has everything.
        """
        with contextlib.suppress(OSError):
            self._directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        logging.getLogger(LOGGER_NAME).setLevel(logging.INFO)
        logging.getLogger().addHandler(self._handler)
        self._listener.start()
        self._running = True

    def close(self) -> None:
        """Schreibe alles Ausstehende und höre auf."""
        if not self._running:
            return
        self._running = False
        logging.getLogger().removeHandler(self._handler)
        self._listener.stop()
        for handler in self._listener.handlers:
            if isinstance(handler, _MonthlyFileHandler):
                handler.close()

    def months(self) -> list[str]:
        """Nenne die Monate, zu denen es eine Datei gibt, den neuesten zuerst."""
        if not self._directory.is_dir():
            return []
        names = (entry.stem for entry in self._directory.glob(f"*{_SUFFIX}"))
        return sorted((name for name in names if _MONTH.fullmatch(name)), reverse=True)

    def path_for(self, month: str) -> Path | None:
        """Gib die Datei eines Monats zurück. Andere Namen als Monate gibt es nicht."""
        if not _MONTH.fullmatch(month):
            return None
        path = self._directory / f"{month}{_SUFFIX}"
        return path if path.is_file() else None

    def entries(self, month: str, limit: int) -> list[dict[str, object]]:
        """Lies die neuesten Einträge eines Monats, den jüngsten zuerst."""
        path = self.path_for(month)
        if path is None:
            return []
        found: list[dict[str, object]] = []
        for line in reversed(_last_lines(path, limit)):
            # Nach einem Stromausfall kann die letzte Zeile abgeschnitten sein.
            with contextlib.suppress(ValueError):
                found.append(json.loads(line))
        return found


def current_month() -> str:
    """Nenne den laufenden Monat in UTC."""
    return datetime.now(UTC).strftime("%Y-%m")


class _QueueHandler(logging.handlers.QueueHandler):
    """Reicht Meldungen an den schreibenden Thread weiter, ohne je zu warten."""

    def prepare(self, record: logging.LogRecord) -> logging.LogRecord:
        # Die Fehlerspur gehört zu den Einzelheiten, nicht in den Satz für den Bediener.
        trace = (
            logging.Formatter().formatException(record.exc_info)
            if record.exc_info is not None
            else None
        )
        prepared = super().prepare(record)
        if trace is not None:
            prepared.trace = trace
            prepared.msg = prepared.message = str(prepared.msg).split("\n", 1)[0]
        return prepared


class _MonthlyFileHandler(logging.Handler):
    """Hängt jeden Eintrag an die Datei seines Monats an."""

    def __init__(self, directory: Path) -> None:
        super().__init__()
        self._directory = directory
        self._month: str | None = None
        self._file: IO[str] | None = None
        self._complaint: str | None = None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            entry = _entry(record)
            if entry is not None:
                self._write(entry)
                self._complaint = None
        except Exception as error:
            # Ein Fehler hier beendete sonst den schreibenden Thread und damit das Protokoll. Der
            # nächste Eintrag versucht es mit einer neu geöffneten Datei.
            self._close_file()
            reason = plain_reason(error) if isinstance(error, OSError) else str(error)
            if reason != self._complaint:
                self._complaint = reason
                text = f"In {self._directory} steht vorerst kein Protokoll. {reason}"
                print(text, file=sys.stderr, flush=True)

    def close(self) -> None:
        self._close_file()
        super().close()

    def _write(self, entry: dict[str, object]) -> None:
        file = self._file_for(str(entry["time"])[:7])
        if os.fstat(file.fileno()).st_size >= _MONTH_LIMIT_BYTES:
            return
        file.write(_line(entry))
        file.flush()
        if os.fstat(file.fileno()).st_size >= _MONTH_LIMIT_BYTES:
            text = "Das Protokoll dieses Monats ist voll. Neues steht nur noch im Systemjournal."
            notice = {"kind": "fault", "severity": "error", "text": text, "data": {}}
            file.write(_line({"time": entry["time"], **notice}))
            file.flush()

    def _close_file(self) -> None:
        file, self._file = self._file, None
        if file is not None:
            # Auf einer vollen Platte scheitert auch das Schließen am letzten Rest.
            with contextlib.suppress(OSError):
                file.close()

    def _file_for(self, month: str) -> IO[str]:
        if self._file is None or month != self._month:
            self._close_file()
            descriptor = os.open(
                self._directory / f"{month}{_SUFFIX}",
                os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                0o600,
            )
            # Ein halbes Zeichenpaar lässt JSON durch, UTF-8 nicht.
            self._file = os.fdopen(descriptor, "a", encoding="utf-8", errors="backslashreplace")
            self._month = month
        return self._file


_JOURNAL_PRIORITIES = {"info": 6, "warning": 4, "error": 3}


class _JournalFormatter(logging.Formatter):
    """Zeigt im Terminal die Zeit, dem Systemjournal stattdessen die Dringlichkeit."""

    def __init__(self) -> None:
        super().__init__()
        self._to_journal = "JOURNAL_STREAM" in os.environ

    def format(self, record: logging.LogRecord) -> str:
        lines = [record.getMessage(), *str(getattr(record, "trace", "")).splitlines()]
        if self._to_journal:
            prefix = f"<{_JOURNAL_PRIORITIES[_severity(record)]}>"
        else:
            prefix = f"{datetime.fromtimestamp(record.created):%H:%M:%S} "
        return "\n".join(f"{prefix}{line}" for line in lines)


def _entry(record: logging.LogRecord) -> dict[str, object] | None:
    """Forme eine Meldung in einen Eintrag nach ``log.schema.json`` um."""
    # Meldungen ohne Art stammen aus Bibliotheken oder von unerwarteten Fehlern.
    kind = getattr(record, "kind", "fault")
    if kind is None:
        return None
    data = dict(getattr(record, "data", {}))
    trace = getattr(record, "trace", None)
    if trace is not None:
        data["trace"] = str(trace)[-_TRACE_LIMIT:]  # die Ursache steht am Ende
    if kind == "fault":
        data["source"] = record.name
    moment = datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds")
    return {
        "time": moment.replace("+00:00", "Z"),
        "kind": kind,
        "severity": _severity(record),
        "text": record.getMessage()[:_TEXT_LIMIT] or "ohne Text",
        "data": _details(data),
    }


def _details(data: dict[str, object]) -> dict[str, object]:
    """Mache Einzelheiten kurz und für jedes Programm lesbar."""
    text = json.dumps(data, ensure_ascii=False, default=str)
    if len(text) > _DETAILS_LIMIT:
        return {"shortened": text[:_DETAILS_LIMIT]}
    # Python schreibt NaN und Infinity, obwohl JSON sie nicht kennt. Hier werden sie zu Text.
    return cast(dict[str, object], json.loads(text, parse_constant=str))


def _line(entry: Mapping[str, object]) -> str:
    return json.dumps(entry, ensure_ascii=False) + "\n"


def _severity(record: logging.LogRecord) -> Severity:
    if record.levelno >= logging.ERROR:
        return "error"
    return "warning" if record.levelno >= logging.WARNING else "info"


def _last_lines(path: Path, limit: int) -> list[str]:
    """Lies höchstens ``limit`` Zeilen vom Ende her, ohne die ganze Datei zu laden."""
    with path.open("rb") as file:
        position = file.seek(0, os.SEEK_END)
        data = b""
        while position > 0 and data.count(b"\n") <= limit:
            size = min(_READ_BLOCK_BYTES, position)
            position -= size
            file.seek(position)
            data = file.read(size) + data
    lines = data.split(b"\n")
    if position > 0:
        lines = lines[1:]  # die erste ist wahrscheinlich nur ein Rest
    return [line.decode("utf-8", errors="replace") for line in lines if line][-limit:]
