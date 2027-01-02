"""Woher neue Versionen kommen.

Auf der Maschine liegt keine Kopie von git. Jedes Update holt die Version neu. Deshalb gibt es auch
keinen Bestand, den ein Stromausfall beschädigen könnte.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Final

from installer.computer import Computer, Failure

_NOTE: Final = "/etc/xoriancnc/source.json"
_MAIN: Final = "main"
_VERSION: Final = re.compile(r'^__version__ = "(\d+)\.(\d+)\.(\d+)"$', re.MULTILINE)
_VERSION_FILE: Final = "service/src/xoriand/__init__.py"
_SAFE_BRANCH: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,200}")


@dataclass(frozen=True)
class Source:
    """Ein Repository und der Zweig darin, dem diese Installation folgt."""

    url: str = "https://github.com/chris01-byte/xoriancnc.git"
    branch: str = _MAIN


@dataclass(frozen=True)
class Tree:
    """Der Quelltext einer Version."""

    folder: str
    version: str
    commit: str
    source: Source


def remembered(computer: Computer) -> Source:
    """Nenne, woher die jetzige Version kam."""
    try:
        document = json.loads(computer.read(_NOTE) or "")
        source = Source(str(document["url"]), str(document["branch"]))
    except (ValueError, KeyError, TypeError):
        return Source()
    return source if _SAFE_BRANCH.fullmatch(source.branch) else Source(source.url)


def remember(computer: Computer, source: Source) -> None:
    """Merke dir, wo das nächste Update nachsieht."""
    if remembered(computer) != source or computer.read(_NOTE) is None:
        computer.write(_NOTE, json.dumps(asdict(source), indent=1) + "\n")


def here(computer: Computer, folder: str) -> Tree:
    """Beschreibe den Quelltext, aus dem jemand gerade installiert."""
    version = _version_in(computer.read(f"{folder}/{_VERSION_FILE}") or "")
    if version is None:
        raise Failure(f"In {folder} liegt kein vollständiges XorianCNC.")
    git = ("git", "-c", "safe.directory=*", "-C", str(computer.path(folder)))
    try:
        commit = computer.run(*git, "rev-parse", "HEAD").strip()
        branch = computer.run(*git, "symbolic-ref", "--quiet", "--short", "HEAD").strip()
        url = computer.run(*git, "remote", "get-url", "origin").strip()
    except Failure:
        # Als Archiv heruntergeladen. Dann sagt nur der Inhalt, welcher Stand es ist.
        digest = computer.run("sh", "-c", f"cd '{computer.path(folder)}' && tar c . | sha256sum")
        return Tree(folder, _text(version), digest[:40], Source())
    return Tree(folder, _text(version), commit, Source(url, branch))


def fetch(computer: Computer, source: Source, folder: str) -> Tree:
    """Hole die neueste Version in einen leeren Ordner.

    Ist ein Zweig in ``main`` angekommen, steht dort mindestens dieselbe Nummer. Dann folgt die
    Installation von da an ``main``, von selbst.
    """
    git = ("git", "-C", str(computer.path(folder)))
    computer.path(folder).mkdir(parents=True)
    computer.run(*git, "init", "--quiet")
    found: dict[str, tuple[int, int, int]] = {}
    complaints = []
    for branch in dict.fromkeys((source.branch, _MAIN)):
        reference = f"refs/heads/{branch}"
        try:
            computer.run(
                *git, "fetch", "--quiet", "--depth=1", source.url, f"+{reference}:{reference}"
            )
            text = computer.run(*git, "show", f"{reference}:{_VERSION_FILE}")
        except Failure as failure:
            complaints.append(str(failure))
            continue
        version = _version_in(text)
        if version is not None:
            found[branch] = version
    if not found:
        raise Failure(
            "Der neue Stand ließ sich nicht holen. Fehlt das Netz?\n" + "\n".join(complaints)
        )
    follows_main = _MAIN in found and found[_MAIN] >= found.get(source.branch, (0, 0, 0))
    branch = _MAIN if follows_main else source.branch
    computer.run(*git, "checkout", "--quiet", branch)
    commit = computer.run(*git, "rev-parse", "HEAD").strip()
    return Tree(folder, _text(found[branch]), commit, Source(source.url, branch))


def _version_in(text: str) -> tuple[int, int, int] | None:
    found = _VERSION.search(text)
    return None if found is None else (int(found[1]), int(found[2]), int(found[3]))


def _text(version: tuple[int, int, int]) -> str:
    return ".".join(map(str, version))
