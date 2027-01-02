"""Der ganze Service mit LinuxCNC an einer nachgebildeten Karte, und Hände für jemanden davor.

Damit prüft ``ui/browser-tests/card.spec.ts`` die Inbetriebnahme von Anfang bis Ende (ADR-0042). Was
wirklich an der Maschine hängt, steht hier und in keinem Profil: Der Not-Aus liegt an einer anderen
Klemme, zwei Drähte sind vertauscht, eine Achse läuft verkehrt herum, und eine fährt zu weit. Finden
muss das die Inbetriebnahme.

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
from typing import Any, Final

from config.profile import MachineProfile
from core.simulator import SimulatorRuntime
from tests.hal.card_model import CARDS
from tests.hal.card_start import write_start_script
from tests.hal.rig import halcmd
from xoriand import app

HANDS_PORT: Final = 8500
_BOARD: Final = "7i76e"
_AT_SPEED: Final = 13
_TERMINALS: Final = {
    # Im Schaltplan liegt er an 0. Dort hängt in Wirklichkeit nichts.
    "estop": 15,
    **{"x-min": 1, "x-max": 2, "x-home": 3, "x-fault": 4},
    # Im Schaltplan liegt der Referenzschalter an 7 und die Störungsmeldung an 8.
    **{"y-min": 5, "y-max": 6, "y-home": 8, "y-fault": 7},
    **{"z-min": 9, "z-max": 10, "z-home": 11, "z-fault": 12},
    "spindle-fault": 14,
}
"""An diesen Eingängen hängt alles wirklich. Jeder Kontakt ist ein Öffner."""
_DRIVES: Final = frozenset(_TERMINALS[f"{axis}-fault"] for axis in "xyz")
"""Ihnen nimmt der Not-Aus den Strom, und dann melden sie eine Störung."""
_DRIVES_START_IN_SECONDS: Final = 1.0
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
        """Zuletzt standen die Achsen wirklich hier."""
        self._open: dict[str, frozenset[int]] = {}
        """Was den Strom gerade unterbricht, und an welchen Klemmen."""
        self._estop_released_at = 0.0
        self._folder = Path(tempfile.mkdtemp(prefix="card-mill-"))
        self._is_running = False
        self._one_at_a_time = threading.Lock()
        threading.Thread(target=self._go_on, daemon=True).start()

    # ---- Wie sie an der Steuerung hängt ------------------------------------------------------

    def start_script(self) -> str:
        """Nenne das Programm, das LinuxCNC an dieser Karte startet."""
        return write_start_script(self._folder, _BOARD, self._wiring)

    @property
    def _wiring(self) -> Path:
        return self._folder / "wiring.json"

    def connect(self) -> None:
        """Häng vor einem Start alles an die Karte, die Achsen dort, wo sie gerade stehen."""
        switches = {
            str(_TERMINALS[name]): {
                "axis": axis,
                "position": position,
                "direction": direction,
                "normally_closed": True,
            }
            for name, (axis, position, direction) in _SWITCHES.items()
        }
        self._wiring.write_text(
            json.dumps(
                {
                    "start_mm": self._place_mm,
                    "steps_per_mm": _STEPS_PER_MM,
                    "switches": switches,
                }
            ),
            encoding="utf-8",
        )

    def power_up(self) -> None:
        """Lass Strom fließen, wo etwas angeschlossen ist und es keiner betätigt."""
        connected = set(_TERMINALS.values())
        for number in range(CARDS[_BOARD].inputs):
            halcmd("setp", f"card-model.input-{number:02d}", str(int(number in connected)))
        self._is_running = True
        self._show_what_is_open()

    def power_down(self) -> None:
        """Die Steuerung endet. Die Achsen bleiben, wo sie stehen."""
        self._look_where_they_stand()
        self._is_running = False

    def _look_where_they_stand(self) -> None:
        if not self._is_running:
            return
        try:
            self._place_mm = [
                float(halcmd("getp", f"card-model.axis-{joint}")) for joint in range(3)
            ]
        except subprocess.SubprocessError:
            return  # Die Steuerung ist ausgefallen. Seitdem fährt nichts mehr.

    def _show_what_is_open(self) -> None:
        if not self._is_running:
            return
        interrupted = frozenset[int]().union(*self._open.values())
        for number in _TERMINALS.values():
            halcmd("setp", f"card-model.broken-{number:02d}", str(int(number in interrupted)))

    def _go_on(self) -> None:
        """Umrichter und Antriebe brauchen einen Moment, bis sie sich melden."""
        reported = False
        while True:
            time.sleep(0.25)
            if not self._is_running:
                reported = False
                continue
            try:
                turns = self.spindle != "stopped"
                if turns != reported:
                    time.sleep(0.5)
                    halcmd("setp", f"card-model.input-{_AT_SPEED:02d}", str(int(turns)))
                    reported = turns
                has_power = "press estop" not in self._open
                waited = time.monotonic() - self._estop_released_at
                if "no power" in self._open and has_power and waited >= _DRIVES_START_IN_SECONDS:
                    self._interrupt("no power", frozenset())
                    print(f"{time.strftime('%H:%M:%S')} Die Antriebe laufen wieder.", flush=True)
            except subprocess.SubprocessError:
                continue  # Die Steuerung ist gerade ausgefallen.

    # ---- Was jemand davor sieht --------------------------------------------------------------

    @property
    def place_mm(self) -> list[float]:
        """Wo die Achsen wirklich stehen, und nicht, wo die Steuerung sie glaubt."""
        self._look_where_they_stand()
        return self._place_mm

    @property
    def spindle(self) -> str:
        """Ob und wie herum sie läuft."""
        if not self._is_running or not self._output("7i76.0.0.spinena"):
            return "stopped"
        return "ccw" if self._output("7i76.0.0.spindir") else "cw"

    def _output(self, name: str) -> bool:
        return halcmd("getp", f"{_COMPONENT}.{name}") == "TRUE"

    # ---- Was jemand tut ----------------------------------------------------------------------

    def do(self, what: str, where: str) -> None:
        """``press`` und ``release`` nennen einen Schalter, ``tear`` und ``mend`` eine Klemme oder
        das, was daran hängt, und ``push`` eine Achse und wohin: ``push/x/398``."""
        match what:
            case "unplug":
                # Danach antwortet die Karte nicht mehr. Mit dem nächsten Start ist sie wieder da.
                self._look_where_they_stand()
                halcmd("setp", "card-model.lose-packets", "1")
            case "push":
                axis, _, place = where.partition("/")
                self._push("xyz".index(axis), float(place))
            case "press" | "release":
                is_pressed = what == "press"
                if where == "estop":
                    self._estop_released_at = time.monotonic()
                    if is_pressed:
                        self._interrupt("no power", _DRIVES)
                here = frozenset({_TERMINALS[where]})
                self._interrupt(f"press {where}", here if is_pressed else frozenset())
            case "tear" | "mend":
                number = _TERMINALS[where] if where in _TERMINALS else int(where)
                here = frozenset({number})
                self._interrupt(f"tear {number}", here if what == "tear" else frozenset())
            case _:
                raise KeyError(what)

    def _interrupt(self, cause: str, terminals: frozenset[int]) -> None:
        with self._one_at_a_time:
            self._open[cause] = terminals
            if not terminals:
                del self._open[cause]
            self._show_what_is_open()

    def _push(self, axis: int, place_mm: float) -> None:
        """Schieb eine Achse von Hand. Das geht nur, solange ihr Motor keinen Strom hat."""
        if not self._is_running:
            self._place_mm[axis] = place_mm
            return
        if self._output(f"stepgen.{axis:02d}.enable"):
            raise ValueError("Der Motor hält sie fest.")
        pin = f"card-model.push-{axis}"
        pushed = float(halcmd("getp", pin))
        halcmd("setp", pin, str(pushed + place_mm - self.place_mm[axis]))


MILL: Final = Mill()


class CardRuntime(SimulatorRuntime):
    """Wie im Betrieb, nur hängt an einer Mesa-Karte diese Fräse."""

    def __init__(self, profile: MachineProfile, *more: Any, **named: Any) -> None:
        if profile.has_card:
            named["executable"] = MILL.start_script()
        super().__init__(profile, *more, **named)

    def start(self) -> None:
        MILL.connect()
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
        switches = {name: place for name, (_, place, _) in _SWITCHES.items()}
        self._answer(200, {"place_mm": places, "spindle": MILL.spindle, "switch_mm": switches})

    def do_POST(self) -> None:
        what, _, where = self.path.strip("/").partition("/")
        print(f"{time.strftime('%H:%M:%S')} Hände: {what} {where}", flush=True)
        try:
            MILL.do(what, where)
        except (KeyError, ValueError) as error:
            self._answer(404, {"message": f"{self.path} geht nicht: {error}"})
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
        """Was jemand anfasst, steht schon darüber."""


def main() -> int:
    """Starte den Service mit dieser Fräse. Alle Argumente gehen an ihn."""
    hands = ThreadingHTTPServer(("127.0.0.1", HANDS_PORT), _Hands)
    threading.Thread(target=hands.serve_forever, daemon=True).start()
    app.SimulatorRuntime = CardRuntime  # type: ignore[misc]
    return app.main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
