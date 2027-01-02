"""Baut eine Version in ihrem eigenen Ordner. Scheitert das, hat sich sonst nichts geändert."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, datetime
from typing import Final

from installer.computer import Computer, Failure
from installer.releases import NOTE, Release, name_of
from installer.source import Tree

_BUILDER: Final = "xorian-build"
_WORK: Final = "/var/tmp/xorian-build"
_NEEDED_MEGABYTES: Final = 900
"""Gemessen waren es beim Bauen 560, danach bleiben 180."""
_LEFT_OUT: Final = ("node_modules", ".venv", "dist", "__pycache__")
_DATA_FORMAT: Final = re.compile(r"^DATA_FORMAT: Final = (\d+)$", re.MULTILINE)


def build(computer: Computer, tree: Tree) -> Release:
    """Baue Service und Oberfläche.

    SAFETY: Whatever comes from other people, packages and their build scripts, runs only under an
    account that owns nothing and cannot gain any rights. The result belongs to root. So neither the
    service nor one of these packages can change what root runs at the next update (B-37).
    """
    release = Release(
        name_of(tree.version, tree.commit),
        tree.commit,
        datetime.now(UTC).isoformat(timespec="seconds"),
        data_format=0,
    )
    free = computer.free_megabytes("/opt" if computer.path("/opt").exists() else "/")
    if free < _NEEDED_MEGABYTES:
        raise Failure(
            f"Zum Bauen fehlt Platz auf der Platte: Nötig sind {_NEEDED_MEGABYTES} MB, frei sind "
            f"{free} MB."
        )
    computer.say(f"Version {release.name} wird gebaut. Das dauert einige Minuten.")
    folder = release.folder
    computer.remove(folder)
    computer.remove(_WORK)
    try:
        _copy(computer, tree, folder)
        _copy(computer, tree, f"{_WORK}/source")
        for place in ("home", "wheels"):
            computer.path(f"{_WORK}/{place}").mkdir(parents=True)
        computer.run("chown", "-R", f"{_BUILDER}:", _WORK)
        _build_parts(computer, release.name)
        _assemble(computer, release)
        release = replace(release, data_format=_data_format_of(computer, folder))
        computer.run("chown", "-R", "root:root", folder)
        computer.run("chmod", "-R", "u+rwX,go+rX,go-w", folder)
        computer.sync()  # Erst muss alles auf der Platte stehen, dann gilt sie als fertig.
        computer.write(f"{folder}/{NOTE}", release.as_text())
    except BaseException:
        computer.remove(folder)
        raise
    finally:
        computer.remove(_WORK)
    return release


def _data_format_of(computer: Computer, folder: str) -> int:
    """Lies nur den Text. Ausgeführt wird von dem, was gebaut wurde, hier nichts."""
    found = _DATA_FORMAT.search(computer.read(f"{folder}/service/src/core/backup.py") or "")
    if found is None:
        raise Failure("Diese Version sagt nicht, wie ihre Daten aufgebaut sind.")
    return int(found[1])


def _copy(computer: Computer, tree: Tree, target: str) -> None:
    """Nimm nur, was im Repository steht, nicht, was sonst noch herumliegt."""
    computer.path(target).mkdir(parents=True)
    origin, place = computer.path(tree.folder), computer.path(target)
    give = f"git -c safe.directory='*' -C '{origin}' archive {tree.commit}"
    if not computer.path(f"{tree.folder}/.git").exists():
        left_out = " ".join(f"--exclude='{name}'" for name in _LEFT_OUT)
        give = f"tar -C '{origin}' {left_out} -c ."
    computer.run("bash", "-c", f"set -o pipefail; {give} | tar -C '{place}' -x")


def _build_parts(computer: Computer, name: str) -> None:
    def as_builder(what: str, *command: str) -> None:
        try:
            computer.run(
                # Ganz hinten in der Reihe: Jemand kann die Maschine inzwischen wieder benutzen.
                *("nice", "-n", "19", "ionice", "-c", "3"),
                *("runuser", "-u", _BUILDER, "--", "setpriv", "--no-new-privs"),
                *("env", f"HOME={_WORK}/home", f"VITE_RELEASE={name}", *command),
                folder=_WORK,
            )
        except Failure as failure:
            raise Failure(f"{what} ging schief:\n{failure.said}") from failure

    source = f"{_WORK}/source"
    as_builder("Eine Umgebung zum Bauen anlegen", "python3", "-m", "venv", f"{_WORK}/builder")
    as_builder(
        "Den Service bauen",
        *(f"{_WORK}/builder/bin/python", "-m", "pip", "wheel", "--quiet"),
        *("--wheel-dir", f"{_WORK}/wheels", "--constraint", f"{source}/service/constraints.txt"),
        f"{source}/service",
    )
    npm = ("npm", "--prefix", f"{source}/ui")
    as_builder("Die Pakete der Oberfläche holen", *npm, "ci", "--no-fund", "--no-audit")
    as_builder("Die Oberfläche bauen", *npm, "run", "build")


def _assemble(computer: Computer, release: Release) -> None:
    """Ab hier läuft nichts mehr von dem, was gebaut wurde. Fertige Pakete packt pip nur aus."""
    folder = release.folder
    computer.run("python3", "-m", "venv", "--system-site-packages", f"{folder}/.venv")
    computer.run(
        *(release.python, "-m", "pip", "install", "--quiet", "--no-index", "--ignore-installed"),
        *("--find-links", f"{_WORK}/wheels", "xoriand"),
    )
    built, place = computer.path(f"{_WORK}/source/ui/dist"), computer.path(f"{folder}/ui/dist")
    computer.run("cp", "-r", str(built), str(place))
    for needed in (f"{folder}/ui/dist/index.html", f"{folder}/deploy/xoriancnc"):
        if not computer.path(needed).is_file():
            raise Failure(f"Beim Bauen fehlt am Ende {needed}.")
