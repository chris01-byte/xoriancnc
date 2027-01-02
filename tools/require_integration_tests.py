"""Schlage fehl, wenn Integrationstests fehlen oder übersprungen wurden.

``pytest`` meldet übersprungene Tests als Erfolg. Ohne LinuxCNC wäre ein Lauf
deshalb grün, obwohl nichts geprüft wurde. Dieses Skript liest den
JUnit-Bericht von ``pytest --junitxml`` und besteht darauf, dass mindestens die
erwartete Zahl an Tests wirklich ausgeführt wurde. Ob sie bestanden haben,
entscheidet weiterhin ``pytest`` selbst.
"""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ElementTree
from collections.abc import Sequence
from pathlib import Path


def missing_tests(report: Path, minimum: int) -> str | None:
    """Beschreibe, was am Bericht unvollständig ist, oder liefere ``None``."""
    try:
        cases = list(ElementTree.parse(report).getroot().iter("testcase"))
    except (OSError, ElementTree.ParseError) as error:
        return f"Testbericht nicht lesbar: {error}"
    # Auch erwartete Fehlschläge (xfail) zählen: pytest führt sie als übersprungen.
    skipped = [str(case.get("name")) for case in cases if case.find("skipped") is not None]
    if skipped:
        return f"{len(skipped)} übersprungen: {', '.join(skipped)}"
    if len(cases) < minimum:
        return f"nur {len(cases)} gefunden, mindestens {minimum} erwartet"
    return None


def main(argv: Sequence[str] | None = None) -> int:
    """Werte die Kommandozeile aus und liefere einen Exit-Code für die CI."""
    parser = argparse.ArgumentParser(
        description="Fail if integration tests are missing or were skipped."
    )
    parser.add_argument("report", type=Path, help="JUnit XML written by pytest")
    parser.add_argument("--minimum", type=int, required=True, help="Expected number")
    arguments = parser.parse_args(argv)
    problem = missing_tests(arguments.report, arguments.minimum)
    if problem is not None:
        print(f"Integrationstests unvollständig: {problem}", file=sys.stderr)
        return 1
    print("Integrationstests vollständig ausgeführt, keiner übersprungen.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
