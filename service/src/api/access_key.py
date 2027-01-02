"""Der Zugangsschlüssel am Maschinenrechner und die Startseite dazu (ADR-0028)."""

from __future__ import annotations

import html
import json
import logging
import os
import secrets
import shutil
import stat
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Final

from core.durable import sync_directory

_LOGGER = logging.getLogger(__name__)

_BOOT_ID: Final = Path("/proc/sys/kernel/random/boot_id")
_IN_MEMORY: Final = Path("/run/xoriancnc")
_KEY_FILE: Final = "key.json"
_START_PAGE: Final = "start.html"
_SHORTEST_KEY: Final = 32


class AccessKeyError(RuntimeError):
    """Der Zugangsschlüssel lässt sich nicht lesen oder nicht anlegen."""


def default_access_directory() -> Path:
    """Gib den üblichen Ordner des Schlüssels zurück.

    SAFETY: For the installed service it is in memory. On a full disk a new key could not be stored,
    and the screen of the machine would stand there without „Stopp“. systemd creates the folder and
    keeps it over every restart of the service (``RuntimeDirectory``).
    """
    with suppress(OSError):
        if _IN_MEMORY.stat().st_uid == os.geteuid():
            return _IN_MEMORY
    return Path.home() / ".xoriancnc" / "access"


def load_or_create_key(directory: Path) -> str:
    """Nimm den Schlüssel seit dem letzten Start des Rechners oder lege einen neuen an.

    SAFETY: Not a new one for every start of the service. After a crash the screen of the machine
    would hold the old one, and the operator would have no „Stopp“ until somebody opened it again.
    """
    boot = _boot_id()
    stored = _stored_key(directory)
    if stored is not None and stored[0] == boot:
        return stored[1]
    key = secrets.token_urlsafe(32)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if directory != _IN_MEMORY:  # Den legt systemd an, und hindurch muss auch das Fenster.
            directory.chmod(0o700)
        _write(directory / _KEY_FILE, json.dumps({"boot_id": boot, "key": key}))
    except OSError as error:
        reason = f"nicht in {directory} ablegen: {error.strerror}."
        if stored is None:
            raise AccessKeyError(f"Der Zugangsschlüssel lässt sich {reason}") from error
        # SAFETY: Better an old key than no screen with „Stopp“ at the machine. Only this account
        # could read it.
        _LOGGER.warning("Ein neuer Zugangsschlüssel lässt sich %s Der alte gilt weiter.", reason)
        return stored[1]
    return key


def read_key(directory: Path) -> str:
    """Lies den Schlüssel des laufenden Service, etwa für ein Diagnoseprogramm."""
    stored = _stored_key(directory)
    if stored is None or stored[0] != _boot_id():
        raise AccessKeyError(
            f"In {directory} liegt kein gültiger Zugangsschlüssel. Er entsteht beim Start des "
            "Service, und lesen kann ihn nur dessen Benutzerkonto."
        )
    return stored[1]


def operator_link(address: str, key: str) -> str:
    """Baue die Adresse, mit der ein Browser bedienen darf.

    Was hinter dem ``#`` steht, schickt kein Browser an einen Server.
    """
    return f"{address}/#key={key}"


def login_message(key: str) -> str:
    """Baue die Anmeldung, die ein Programm am Rechner als Erstes schickt."""
    login = {"v": 1, "type": "access.authenticate", "id": "login", "secret": key}
    return json.dumps(login)


def write_start_page(directory: Path, address: str, key: str, group: str | None = None) -> Path:
    """Schreibe die Seite, die ein Browserfenster mit dem Schlüssel zur Oberfläche schickt.

    So steht der Schlüssel nicht auf der Kommandozeile des Browsers, die jeder lesen kann. Außer
    diesem Konto darf sie nur ``group`` lesen.
    """
    target = html.escape(operator_link(address, key))
    text = (
        '<!doctype html>\n<html lang="de">\n<meta charset="utf-8">\n<title>XorianCNC</title>\n'
        f'<meta http-equiv="refresh" content="0; url={target}">\n</html>\n'
    )
    page = directory / _START_PAGE
    is_there = False
    with suppress(OSError, UnicodeDecodeError):
        # Nach einem Absturz ist vielleicht kein Platz mehr, sie neu zu schreiben.
        is_there = page.read_text(encoding="utf-8") == text
    try:
        if not is_there:
            _write(page, text)
        if group is not None:
            # SAFETY: First whom it belongs to, then who may read it. Never the other way round.
            shutil.chown(page, group=group)
            page.chmod(0o640)
    except LookupError as error:
        raise AccessKeyError(f"Die Gruppe {group} für die Startseite gibt es nicht.") from error
    except OSError as error:
        raise AccessKeyError(
            f"Die Startseite lässt sich nicht in {directory} ablegen: {error.strerror}."
        ) from error
    return page


def _stored_key(directory: Path) -> tuple[str, str] | None:
    """Lies Rechnerstart und Schlüssel. Was andere lesen oder ändern konnten, gilt nicht."""
    try:
        with (directory / _KEY_FILE).open(encoding="utf-8") as file:
            status = os.fstat(file.fileno())
            if status.st_uid != os.geteuid() or stat.S_IMODE(status.st_mode) & 0o077:
                return None
            document = json.load(file)
        boot, key = str(document["boot_id"]), str(document["key"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return (boot, key) if len(key) >= _SHORTEST_KEY else None


def _boot_id() -> str:
    try:
        return _BOOT_ID.read_text(encoding="ascii").strip()
    except OSError:
        return secrets.token_hex(16)  # Dann gilt jeder Schlüssel nur für einen Start.


def _write(path: Path, text: str) -> None:
    """Ersetze eine Datei ganz oder gar nicht. Lesen darf sie nur das eigene Benutzerkonto."""
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
        with suppress(OSError):
            sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)
