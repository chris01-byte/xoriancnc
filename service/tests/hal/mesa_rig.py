"""Prüfstände mit nachgebildeter Mesa-Karte am echten LinuxCNC (P13).

``MesaRig`` ersetzt den Treiber der Karte durch ``card_model``. Die erzeugte HAL-Datei bleibt sonst,
wie sie ist. ``DriverRig`` hängt an sie nur eine Zeile an: Dort läuft der echte Treiber, und
nachgebildet ist nur die Karte am anderen Ende des Netzwerkkabels (``card_server.c``).
"""

from __future__ import annotations

import ctypes
import json
import mmap
import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from config.inputs import uses_by_input
from core.machine.readings import limits_of
from core.mesa_cards import CARD_PINS
from core.simulator import SimulatorRuntime
from core.tool_table import ToolTableStore
from tests import mesa_profiles
from tests.hal import card_model
from tests.hal.rig import Rig, halcmd

ESTOP, AT_SPEED = 0, 13
"""Eingänge der Profile für die großen Karten."""


def without_following_error(ini_path: Path) -> None:
    """Nimm die Schleppfehlergrenze heraus.

    Ohne Echtzeitkern hinkt die Karte auf einem vollen Rechner nach. Eine echte zählt jeden Schritt
    im selben Takt.
    """
    ini = ini_path.read_text(encoding="utf-8")
    ini, limits = re.subn(r"(?m)^((?:MIN_)?FERROR) = .*$", r"\1 = 1000", ini)
    assert limits == 6
    ini_path.write_text(ini, encoding="utf-8")


def replace_driver(hal_path: Path, board: str, wiring: Path) -> None:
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


@dataclass(frozen=True)
class _Switch:
    """Ein Schalter an der Maschine, oder der Taster: an welchem Eingang, und wo er auslöst."""

    input: int
    axis: int
    position_mm: float
    direction: int
    is_normally_closed: bool


class _CardRig(Rig):
    """Eine Fräse mit Karte: Ihre Achsen fahren, und ihre Schalter schalten, wo sie sitzen."""

    def __init__(
        self,
        directory: Path,
        board: str = "7i76e",
        *,
        tools: Sequence[Mapping[str, object]] = (),
        **changes: object,
    ) -> None:
        self.directory = directory
        self.board = board
        self.profile = mesa_profiles.load(directory, board, **changes)
        self.tool_table = ToolTableStore(directory / "runtime")
        if tools:
            self.tool_table.replace([dict(tool) for tool in tools])
        self.runtime = self._new_runtime()
        self.start_mm = [6.0, 5.0, -5.0]
        self.missing_switches: set[str] = set()
        """Diese Schalter lösen nie aus, etwa ``x-home``. Durch ihren Draht fließt weiter Strom."""
        self.moved_switches: dict[str, float] = {}
        """Diese Schalter sitzen woanders, etwa ``{"x-max": 50.0}``."""
        self.table_at_mm: float | None = None
        """In dieser Höhe berührt der Taster etwas, in Maschinenkoordinaten von Z."""

    def _new_runtime(self) -> SimulatorRuntime:
        return SimulatorRuntime(
            self.profile,
            runtime_directory=self.directory / "runtime",
            tool_table_store=self.tool_table,
        )

    def switches(self) -> list[_Switch]:
        """Setze die Endschalter 4 mm hinter den Verfahrweg, den Referenzschalter 1 mm."""
        found = []
        if self.table_at_mm is not None:
            assert self.profile.probe is not None
            signal = self.profile.probe.input
            closed = signal.is_normally_closed
            found.append(_Switch(signal.input, 2, self.table_at_mm, -1, closed))
        for index, (name, axis) in enumerate(self.profile.axes.items()):
            places = {
                "min": (axis.travel_min_mm - 4.0, -1),
                "max": (axis.travel_max_mm + 4.0, 1),
                "home": (1.0, 1) if name == "z" else (-1.0, -1),
            }
            for side, signal in axis.switches.items():
                if f"{name}-{side}" not in self.missing_switches:
                    place, direction = places[side]
                    place = self.moved_switches.get(f"{name}-{side}", place)
                    closed = signal.is_normally_closed
                    found.append(_Switch(signal.input, index, place, direction, closed))
        return found

    def flows_at_rest(self, number: int) -> bool:
        """Sage, ob an diesem Eingang Strom fließt, solange niemand etwas auslöst.

        Wo nichts angeschlossen ist, fließt nie welcher. Mit Strom überall fiel nicht auf, dass sich
        ein Schalter an einer freien Klemme dort zum ersten Mal zeigt (B-415).
        """
        uses = uses_by_input(self.profile).get(number)
        return uses is not None and uses[0].signal.is_normally_closed

    def generate(self) -> Path:
        """Erzeuge die Konfiguration, die gleich startet, und liefere ihre HAL-Datei."""
        generated = self.runtime.generate()
        without_following_error(generated.ini_path)
        return generated.hal_path

    def until(self, activity: str, seconds: float = 10.0) -> None:
        """Wie beim Simulator, aber ein Scheitern nennt, was gemeldet wurde."""
        try:
            super().until(activity, seconds)
        except AssertionError as error:
            texts = [event.get("message") for event in self.runtime.drain_events()]
            raise AssertionError(f"{error}, sondern {self.activity}: {texts}") from error

    def notice_limit(self, axis: str) -> None:
        """Warte, bis LinuxCNC den Endschalter dieser Achse meldet. Am Pin steht er schon früher."""
        import linuxcnc

        stat = linuxcnc.stat()

        def is_told() -> bool:
            stat.poll()
            return any(limits_of(stat, "xyz".index(axis)))

        self.wait(is_told, f"Endschalter von {axis} im Status", 2.0)

    def leave_limit(self, axis: str, direction: str) -> None:
        """Fahre vom Endschalter weg wie jemand, der den Knopf hält.

        Auf einem vollen Rechner dauert das Einschalten manchmal zu lange. Dann hält er ihn noch
        einmal, wie es die Meldung verlangt.
        """
        self.notice_limit(axis)
        for _ in range(3):
            answer = self.request("axis.leave_limit", axis=axis, direction=direction)
            if "hat zu lange gedauert" not in str(answer.message):
                break
            self.until("off")
        assert answer.reason is None, answer

    @property
    def io(self) -> Mapping[str, object]:
        """Der Teil des Status mit den Ein- und Ausgängen."""
        return self.runtime.snapshot()["io"]  # type: ignore[return-value]

    @property
    def release(self) -> Mapping[str, object]:
        """Der Teil des Status mit der Freigabekette."""
        return self.runtime.snapshot()["release"]  # type: ignore[return-value]


class MesaRig(_CardRig):
    """Ohne den Treiber: ``card_model`` rechnet in Python und bietet dieselben Pins an."""

    def __enter__(self) -> MesaRig:
        self._replace_driver()
        self.runtime.start()
        for number in range(card_model.CARDS[self.board].inputs):
            self.current(number, self.flows_at_rest(number))
        return self

    def _replace_driver(self) -> None:
        wiring = self.directory / "wiring.json"
        # Teilen sich zwei einen Eingang, zählt im Modell der letzte, also der Referenzschalter.
        switches = {
            str(switch.input): {
                "axis": switch.axis,
                "position": switch.position_mm,
                "direction": switch.direction,
                "normally_closed": switch.is_normally_closed,
            }
            for switch in self.switches()
        }
        wiring.write_text(
            json.dumps({"start_mm": self.start_mm, "switches": switches}), encoding="utf-8"
        )
        replace_driver(self.generate(), self.board, wiring)

    def current(self, number: int, flows: bool) -> None:
        """Lass an einem Eingang ohne Schalter Strom fließen oder nicht."""
        halcmd("setp", f"card-model.input-{number:02d}", str(int(flows)))

    def tear_wire(self, number: int, torn: bool = True) -> None:
        """Reiß den Draht an einem Eingang ab."""
        halcmd("setp", f"card-model.broken-{number:02d}", str(int(torn)))

    def disturb(self, name: str, active: bool = True) -> None:
        """Störe die Karte: ``bite-watchdog``, ``lose-packets`` oder ``cut-terminals``."""
        halcmd("setp", f"card-model.{name}", str(int(active)))

    def place(self, joint: int) -> float:
        """Nenne, wo eine Achse wirklich steht."""
        return float(halcmd("getp", f"card-model.axis-{joint}"))

    def output(self, name: str) -> bool:
        """Melde, ob ein Ausgang der Karte eingeschaltet ist."""
        return halcmd("getp", f"{card_model.CARDS[self.board].component}.{name}").strip() == "TRUE"


# ---- Mit dem echten Treiber ----------------------------------------------------------------------


class _WorldSwitch(ctypes.Structure):
    _fields_ = [
        *((name, ctypes.c_int32) for name in ("input", "channel", "direction", "normally_closed")),
        ("position_mm", ctypes.c_double),
    ]


class World(ctypes.Structure):
    """Was um die Karte herum geschieht. Die Felder erklärt ``card_server.c``."""

    _fields_ = [
        *((name, ctypes.c_uint32) for name in ("board", "switched_on", "current", "broken")),
        *((name, ctypes.c_uint32) for name in ("terminals_off", "unplugged", "switch_count", "_")),
        ("switches", _WorldSwitch * 32),
        *((name, ctypes.c_double * 8) for name in ("mm_per_step", "start_mm")),
        ("watchdog_slack", ctypes.c_double),
        *((name, ctypes.c_uint32) for name in ("running", "outputs", "bitten", "requests")),
        ("times_ns", ctypes.c_uint32 * 4),
        *((name, ctypes.c_double * 8) for name in ("place_mm", "steps_per_second")),
        ("analog", ctypes.c_double),
    ]


WORLD_VARIABLE = "XORIAN_CARD_WORLD"
"""Diese Umgebungsvariable setzt ``run_with_card.sh``. Ohne sie gibt es keine Karte."""


class DriverRig(_CardRig):
    """Der echte Treiber hm2_eth lädt die erzeugte HAL-Datei.

    ``answers_as`` lässt eine andere Karte antworten als die aus dem Profil.
    """

    def __init__(
        self,
        directory: Path,
        board: str = "7i76e",
        *,
        answers_as: str | None = None,
        **changes: object,
    ) -> None:
        super().__init__(directory, board, **changes)
        self.answers_as = answers_as or board
        with Path(os.environ[WORLD_VARIABLE]).open("r+b") as file:
            assert os.fstat(file.fileno()).st_size == ctypes.sizeof(World)
            self.world = World.from_buffer(mmap.mmap(file.fileno(), 0))
        drives = [axis.drive for axis in self.profile.axes.values()]
        self._drives = [drive for drive in drives if drive is not None]

    def __enter__(self) -> DriverRig:
        self.switch_card_on()
        self.generate()
        self.start()
        return self

    def switch_card_on(self) -> None:
        """Schalte die Karte frisch ein, mit allen Schaltern an ihrem Platz."""
        world = self.world
        world.board = mesa_profiles.BOARDS.index(self.answers_as)
        world.current = sum(1 << number for number in range(32) if self.flows_at_rest(number))
        world.broken = world.terminals_off = world.unplugged = 0
        # Ohne Echtzeitkern verspätet sich der Takt manchmal um mehr als die 5 ms der Karte.
        world.watchdog_slack = 20.0
        switches = self.switches()
        for index, switch in enumerate(switches):
            channel = self._drives[switch.axis].channel
            world.switches[index] = _WorldSwitch(
                switch.input,
                channel,
                switch.direction,
                int(switch.is_normally_closed),
                switch.position_mm,
            )
        world.switch_count = len(switches)
        for drive, start in zip(self._drives, self.start_mm, strict=True):
            world.mm_per_step[drive.channel] = (-1 if drive.reverse else 1) / drive.steps_per_mm
            world.start_mm[drive.channel] = start
        world.switched_on += 1
        self.wait(lambda: world.running == world.switched_on, "Karte eingeschaltet", 2.0)

    def generate(self) -> Path:
        """Wie sonst, aber mehr Pakete dürfen zu spät kommen, bis der Treiber aufgibt.

        Von sich aus gibt er nach fünf hintereinander auf, also nach 5 ms. So lange lässt ein voller
        Rechner ohne Echtzeitkern die Karte manchmal warten, auch schon beim Start.
        """
        path = super().generate()
        with path.open("a", encoding="utf-8") as file:
            file.write(f"setp {CARD_PINS[self.board].prefix}.packet-error-limit 300\n")
        return path

    def restart(self) -> None:
        """Starte die Steuerung nach einem Ausfall neu, wie der Knopf in der Oberfläche."""
        self.runtime.stop()
        self.runtime = self._new_runtime()
        self.generate()
        self.start()

    def start(self) -> None:
        """Starte die Steuerung."""
        self.runtime.start()

    def current(self, number: int, flows: bool) -> None:
        """Lass an einem Eingang ohne Schalter Strom fließen oder nicht."""
        self.world.current = _with_bit(self.world.current, number, flows)

    def tear_wire(self, number: int, torn: bool = True) -> None:
        """Reiß den Draht an einem Eingang ab."""
        self.world.broken = _with_bit(self.world.broken, number, torn)

    def place(self, joint: int) -> float:
        """Nenne, wo eine Achse wirklich steht."""
        return float(self.world.place_mm[self._drives[joint].channel])

    def output(self, terminal: int | str) -> bool:
        """Melde, ob eine Ausgangsklemme der Karte wirklich eingeschaltet ist."""
        bit = {"spinena": 16, "spindir": 17}[terminal] if isinstance(terminal, str) else terminal
        return bool(self.world.outputs >> bit & 1)


def _with_bit(bits: int, number: int, value: bool) -> int:
    return bits | 1 << number if value else bits & ~(1 << number)
