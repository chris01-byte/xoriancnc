"""Steht an der Stelle von ``linuxcnc`` und hängt vor dem Start eine nachgebildete Karte an.

INI und HAL schreibt der Starter in seinem eigenen Prozess (ADR-0033). Was ein Prüfstand daran
ändert, geschieht deshalb zwischen dem Schreiben und dem Start, und der Weg dorthin bleibt derselbe
wie an der Maschine.
"""

from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path
from typing import Final

from tests.hal import card_model

_SERVICE: Final = Path(__file__).resolve().parents[2]


def write_start_script(directory: Path, board: str, wiring: Path | None = None) -> str:
    """Lege das Programm an, das LinuxCNC startet, und nenne seinen Ort.

    Mit ``wiring`` rechnet ``card_model`` in Python und liest dort, was an der Karte hängt. Ohne
    bleibt der echte Treiber.
    """
    change = shlex.join([sys.executable, "-m", __name__, board, str(wiring or "")])
    script = directory / "linuxcnc-with-card"
    directory.mkdir(parents=True, exist_ok=True)
    script.write_text(
        "#!/bin/sh\n"
        f'PYTHONPATH={shlex.quote(f"{_SERVICE}:{_SERVICE}/src")} {change} "$2" || exit 1\n'
        'exec linuxcnc "$@"\n',
        encoding="utf-8",
    )
    script.chmod(0o755)
    return str(script)


def _without_following_error(ini_path: Path) -> None:
    """Nimm die Schleppfehlergrenze heraus.

    Ohne Echtzeitkern hinkt die Karte auf einem vollen Rechner nach. Eine echte zählt jeden Schritt
    im selben Takt.
    """
    ini = ini_path.read_text(encoding="utf-8")
    ini, limits = re.subn(r"(?m)^((?:MIN_)?FERROR) = .*$", r"\1 = 1000", ini)
    assert limits == 6
    ini_path.write_text(ini, encoding="utf-8")


def _replace_driver(hal_path: Path, board: str, wiring: str) -> None:
    """Setz in der erzeugten HAL-Datei ``card_model`` an die Stelle des Treibers."""
    card = card_model.CARDS[board]
    model = f"{sys.executable} {card_model.__file__} {board} {wiring}"
    replaced = 0
    lines = []
    for line in hal_path.read_text(encoding="utf-8").splitlines():
        if line.startswith(("loadrt hostmot2", f"addf {card.component}.")):
            replaced += 1
        elif line.startswith("loadrt hm2_eth"):
            replaced += 1
            lines.append(f"loadusr -Wn {card.component} {model}")
        else:
            lines.append(line)
    assert replaced == 4
    hal_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """Ändere, was der Starter eben geschrieben hat."""
    board, wiring, ini = sys.argv[1:]
    _without_following_error(Path(ini))
    if wiring:
        _replace_driver(Path(ini).with_name("xoriancnc.hal"), board, wiring)


if __name__ == "__main__":
    main()
