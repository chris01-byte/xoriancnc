"""Prüfstand mit nachgebildeter Mesa-Karte am echten LinuxCNC (P13).

Die erzeugte HAL-Datei bleibt, wie sie ist. Nur die vier Zeilen, die eine echte Karte ansprechen,
ersetzt ``card_model``.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path

from core.simulator import SimulatorRuntime
from core.tool_table import ToolTableStore
from tests import mesa_profiles
from tests.hal import card_model
from tests.hal.rig import Rig, halcmd

ESTOP, AT_SPEED = 0, 13
"""Eingänge der Profile für die großen Karten."""


class MesaRig(Rig):
    """Eine Fräse mit Karte: Ihre Achsen fahren, und ihre Schalter schalten, wo sie sitzen."""

    def __init__(self, directory: Path, board: str = "7i76e", **changes: object) -> None:
        self.directory = directory
        self.board = board
        self.profile = mesa_profiles.load(directory, board, **changes)
        self.tool_table = ToolTableStore(directory / "runtime")
        self.runtime = SimulatorRuntime(
            self.profile,
            runtime_directory=directory / "runtime",
            tool_table_store=self.tool_table,
        )
        self.start_mm = [6.0, 5.0, -5.0]
        self.missing_switches: set[str] = set()
        """Diese Schalter lösen nie aus, etwa ``x-home``. Durch ihren Draht fließt weiter Strom."""
        self.moved_switches: dict[str, float] = {}
        """Diese Schalter sitzen woanders, etwa ``{"x-max": 50.0}``."""

    def __enter__(self) -> MesaRig:
        self._replace_driver()
        self.runtime.start()
        for number in range(card_model.CARDS[self.board].inputs):
            self.current(number, number != AT_SPEED)
        return self

    def _replace_driver(self) -> None:
        card = card_model.CARDS[self.board]
        wiring = self.directory / "wiring.json"
        wiring.write_text(
            json.dumps({"start_mm": self.start_mm, "switches": self._switches()}), encoding="utf-8"
        )
        generated = self.runtime.generate()
        path = generated.hal_path
        model = f"{sys.executable} {card_model.__file__} {self.board} {wiring}"
        replaced = 0
        lines = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith(("loadrt hostmot2", f"addf {card.component}.")):
                replaced += 1
            elif line.startswith("loadrt hm2_eth"):
                replaced += 1
                lines.append(f"loadusr -Wn {card.component} {model}")
            else:
                lines.append(line)
        assert replaced == 4
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        # Das Modell rechnet in Python und hinkt auf einem vollen Rechner nach. Eine echte Karte
        # zählt jeden Schritt im selben Takt. Ein Schleppfehler wäre hier also keiner.
        ini = generated.ini_path.read_text(encoding="utf-8")
        ini, limits = re.subn(r"(?m)^((?:MIN_)?FERROR) = .*$", r"\1 = 1000", ini)
        assert limits == 6
        generated.ini_path.write_text(ini, encoding="utf-8")

    def _switches(self) -> dict[str, dict[str, object]]:
        """Setze die Endschalter 4 mm hinter den Verfahrweg, den Referenzschalter 1 mm."""
        switches: dict[str, dict[str, object]] = {}
        for index, (name, axis) in enumerate(self.profile.axes.items()):
            places = {
                "min": (axis.travel_min_mm - 4.0, -1),
                "max": (axis.travel_max_mm + 4.0, 1),
                "home": (1.0, 1) if name == "z" else (-1.0, -1),
            }
            for side, signal in axis.switches.items():
                if f"{name}-{side}" in self.missing_switches:
                    continue
                position, direction = places[side]
                position = self.moved_switches.get(f"{name}-{side}", position)
                # Teilen sich zwei einen Eingang, zählt im Modell der Referenzschalter.
                switches[str(signal.input)] = {
                    "axis": index,
                    "position": position,
                    "direction": direction,
                    "normally_closed": signal.is_normally_closed,
                }
        return switches

    def until(self, activity: str, seconds: float = 10.0) -> None:
        """Wie beim Simulator, aber ein Scheitern nennt, was gemeldet wurde."""
        try:
            super().until(activity, seconds)
        except AssertionError as error:
            texts = [event.get("message") for event in self.runtime.drain_events()]
            raise AssertionError(f"{error}, sondern {self.activity}: {texts}") from error

    def current(self, number: int, flows: bool) -> None:
        """Lass an einem Eingang ohne Schalter Strom fließen oder nicht."""
        halcmd("setp", f"card-model.input-{number:02d}", str(int(flows)))

    def tear_wire(self, number: int, torn: bool = True) -> None:
        """Reiß den Draht an einem Eingang ab."""
        halcmd("setp", f"card-model.broken-{number:02d}", str(int(torn)))

    def disturb(self, name: str, active: bool = True) -> None:
        """Störe die Karte: ``bite-watchdog`` oder ``lose-packets``."""
        halcmd("setp", f"card-model.{name}", str(int(active)))

    def place(self, joint: int) -> float:
        """Nenne, wo eine Achse wirklich steht."""
        return float(halcmd("getp", f"card-model.axis-{joint}"))

    def output(self, name: str) -> bool:
        """Melde, ob ein Ausgang der Karte eingeschaltet ist."""
        return halcmd("getp", f"{card_model.CARDS[self.board].component}.{name}").strip() == "TRUE"

    @property
    def io(self) -> Mapping[str, object]:
        """Der Teil des Status mit den Ein- und Ausgängen."""
        return self.runtime.snapshot()["io"]  # type: ignore[return-value]

    @property
    def release(self) -> Mapping[str, object]:
        """Der Teil des Status mit der Freigabekette."""
        return self.runtime.snapshot()["release"]  # type: ignore[return-value]
