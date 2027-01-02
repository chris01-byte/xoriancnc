"""Der ganze Service mit LinuxCNC an einer nachgebildeten Karte, und Hände für jemanden davor.

Damit prüft ``ui/browser-tests/card.spec.ts`` die Inbetriebnahme von Anfang bis Ende (ADR-0042). Was
wirklich an der Maschine hängt, steht hier und in keinem Profil: Zwei Drähte sind vertauscht, eine
Achse läuft verkehrt herum, und eine fährt zu weit. Finden muss das die Inbetriebnahme.

Gestartet wird es wie der Service, im Ordner ``service``::

    python -m tests.hal.card_mill --profile ../profiles/sim.toml

Die Hände bedient man über HTTP, zum Beispiel ``POST /press/x-min``.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Final

from core.configuration import GeneratedConfiguration
from core.simulator import SimulatorRuntime
from tests.hal.card_model import CARDS
from tests.hal.mesa_rig import replace_driver, without_following_error
from tests.hal.rig import halcmd
from xoriand import app

HANDS_PORT: Final = 8500
_BOARD: Final = "7i76e"
_AT_SPEED: Final = 13
_TERMINALS: Final = {
    "estop": 0,
    **{"x-min": 1, "x-max": 2, "x-home": 3, "x-fault": 4},
    # Im Schaltplan liegt der Referenzschalter an 7 und die Störungsmeldung an 8.
    **{"y-min": 5, "y-max": 6, "y-home": 8, "y-fault": 7},
    **{"z-min": 9, "z-max": 10, "z-home": 11, "z-fault": 12},
    "spindle-fault": 14,
}
"""An diesen Eingängen hängt alles wirklich. Jeder Kontakt ist ein Öffner."""
_SWITCHES: Final = {
    **{"x-min": (0, -4.0, -1), "x-max": (0, 404.0, 1), "x-home": (0, -1.0, -1)},
    **{"y-min": (1, -4.0, -1), "y-max": (1, 304.0, 1), "y-home": (1, -1.0, -1)},
    **{"z-min": (2, -124.0, -1), "z-max": (2, 4.0, 1), "z-home": (2, 1.0, 1)},
}
"""Zu welcher Achse jeder gehört, wo er sitzt, und in welcher Richtung sie auf ihn fährt."""
_STEPS_PER_MM: Final = (640.0, -800.0, 800.0)
"""Im Datenblatt stehen überall 800, und Y hat denselben Motor wie die anderen."""
_COMPONENT: Final = CARDS[_BOARD].component


class Mill:
    """Die Fräse vor der Karte. Sie bleibt dieselbe, auch wenn die Steuerung neu startet."""

    def __init__(self) -> None:
        self._place_mm = [30.0, 25.0, -20.0]
        self._open: set[int] = set()
        """An diesen Eingängen ist der Strom unterbrochen: betätigt oder Draht ab."""
        self._folder = Path(tempfile.mkdtemp(prefix="card-mill-"))
        self._is_running = False
        threading.Thread(target=self._drive_answers, daemon=True).start()

    # ---- Wie sie an der Steuerung hängt ------------------------------------------------------

    def connect(self, generated: GeneratedConfiguration) -> None:
        """Setz die Karte mit allem, was daran hängt, in die erzeugte Konfiguration."""
        wiring = self._folder / "wiring.json"
        switches = {
            str(_TERMINALS[name]): {
                "axis": axis,
                "position": position,
                "direction": direction,
                "normally_closed": True,
            }
            for name, (axis, position, direction) in _SWITCHES.items()
        }
        wiring.write_text(
            json.dumps(
                {
                    "start_mm": self._place_mm,
                    "steps_per_mm": _STEPS_PER_MM,
                    "switches": switches,
                }
            ),
            encoding="utf-8",
        )
        without_following_error(generated.ini_path)
        replace_driver(generated.hal_path, _BOARD, wiring)

    def power_up(self) -> None:
        """Lass Strom fließen, wo keiner etwas betätigt."""
        for number in range(CARDS[_BOARD].inputs):
            halcmd("setp", f"card-model.input-{number:02d}", str(int(number != _AT_SPEED)))
        for number in self._open:
            halcmd("setp", f"card-model.broken-{number:02d}", "1")
        self._is_running = True

    def power_down(self) -> None:
        """Die Steuerung endet. Die Achsen bleiben, wo sie stehen."""
        if self._is_running:
            self._place_mm = self.place_mm
        self._is_running = False

    def _drive_answers(self) -> None:
        """Der Umrichter meldet eine halbe Sekunde später, dass die Spindel läuft oder steht."""
        reported = False
        while True:
            time.sleep(0.5)
            if not self._is_running:
                reported = False
                continue
            try:
                turns = self.spindle != "stopped"
                if turns != reported:
                    halcmd("setp", f"card-model.input-{_AT_SPEED:02d}", str(int(turns)))
                    reported = turns
            except subprocess.SubprocessError:
                continue  # Die Steuerung ist gerade ausgefallen.

    # ---- Was jemand davor sieht --------------------------------------------------------------

    @property
    def place_mm(self) -> list[float]:
        """Wo die Achsen wirklich stehen, und nicht, wo die Steuerung sie glaubt."""
        if not self._is_running:
            return self._place_mm
        return [float(halcmd("getp", f"card-model.axis-{joint}")) for joint in range(3)]

    @property
    def spindle(self) -> str:
        """Ob und wie herum sie läuft."""
        if not self._is_running or not self._output("spinena"):
            return "stopped"
        return "ccw" if self._output("spindir") else "cw"

    def _output(self, name: str) -> bool:
        return halcmd("getp", f"{_COMPONENT}.7i76.0.0.{name}") == "TRUE"

    # ---- Was jemand tut ----------------------------------------------------------------------

    def do(self, what: str, where: str) -> None:
        """``press`` und ``release`` nennen einen Schalter, ``tear`` und ``mend`` eine Klemme."""
        match what:
            case "unplug":
                # Danach antwortet die Karte nicht mehr. Mit dem nächsten Start ist sie wieder da.
                halcmd("setp", "card-model.lose-packets", "1")
                return
            case "press" | "release":
                number, is_open = _TERMINALS[where], what == "press"
            case "tear" | "mend":
                number, is_open = int(where), what == "tear"
            case _:
                raise KeyError(what)
        self._open = self._open | {number} if is_open else self._open - {number}
        if self._is_running:
            halcmd("setp", f"card-model.broken-{number:02d}", str(int(is_open)))


MILL: Final = Mill()


class CardRuntime(SimulatorRuntime):
    """Wie im Betrieb, nur hängt an einer Mesa-Karte diese Fräse."""

    def generate(self) -> GeneratedConfiguration:
        generated = super().generate()
        if self._profile.has_card:
            MILL.connect(generated)
        return generated

    def start(self) -> None:
        super().start()
        if self._profile.has_card:
            MILL.power_up()

    def stop(self) -> None:
        MILL.power_down()
        super().stop()


class _Hands(BaseHTTPRequestHandler):
    """``GET /`` sagt, was zu sehen ist, ``POST /press/x-min`` tut etwas."""

    def do_GET(self) -> None:
        places = dict(zip("xyz", MILL.place_mm, strict=True))
        self._answer(200, {"place_mm": places, "spindle": MILL.spindle})

    def do_POST(self) -> None:
        what, _, where = self.path.strip("/").partition("/")
        try:
            MILL.do(what, where)
        except (KeyError, ValueError):
            self._answer(404, {"message": f"{self.path} gibt es nicht."})
            return
        self._answer(200, {})

    def _answer(self, status: int, document: dict[str, object]) -> None:
        body = json.dumps(document).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:
        """Was jemand anfasst, steht schon im Test."""


def main() -> int:
    """Starte den Service mit dieser Fräse. Alle Argumente gehen an ihn."""
    hands = ThreadingHTTPServer(("127.0.0.1", HANDS_PORT), _Hands)
    threading.Thread(target=hands.serve_forever, daemon=True).start()
    app.SimulatorRuntime = CardRuntime  # type: ignore[misc]
    return app.main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
