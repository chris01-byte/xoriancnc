"""Das gedachte Teil und der Messtaster im Simulator (ADR-0031).

Im Echtzeitteil liegt eine Platte auf dem Tisch, mit einer rechteckigen Tasche und einer Bohrung.
Nur der Taster berührt sie, ein Fräser fährt hindurch. Den Messtaster berührt jedes Werkzeug.

Alle Maße zählen von der linken vorderen Ecke des Verfahrwegs aus, alle Höhen von Maschinennull. Die
Tests prüfen dagegen, was die Abläufe messen. Beschrieben ist es auch in ``docs/wiki/antasten.md``.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Final

from config.profile import MachineProfile, ProbeProfile
from core.machine.release_chain import AND, NAND
from core.mesa_hal import number_text


@dataclass(frozen=True)
class Rectangle:
    """Achsparalleles Rechteck von oben gesehen, in mm."""

    left: float
    right: float
    front: float
    back: float


PLATE: Final = Rectangle(left=100.0, right=220.0, front=80.0, back=180.0)
POCKET: Final = Rectangle(left=115.0, right=155.0, front=100.0, back=160.0)
BORE_X_MM: Final = 190.0
BORE_Y_MM: Final = 130.0
BORE_DIAMETER_MM: Final = 30.0
TOP_MM: Final = -130.0
"""So tief unter Maschinennull liegt die Oberseite der Platte."""
TIP_DIAMETER_MM: Final = 3.97
"""So groß wirkt die Tastkugel. Auf dem Papier hat sie 4 mm, deshalb kalibriert man."""
TOOLSETTER_TOP_MM: Final = -110.0

# Einen Planfräser misst der Messtaster an einer Schneide. So weit steht er dann neben ihm.
_WIDEST_TOOL_RADIUS_MM: Final = 60.0
_SHORTEST_TOOL_MM: Final = 40.0
_LONGER_PER_NUMBER_MM: Final = 0.5


def tool_length_mm(number: int) -> float:
    """Sage, wie lang dieses Werkzeug im Simulator wirklich ist. Sonst gäbe es nichts zu messen."""
    return _SHORTEST_TOOL_MM + _LONGER_PER_NUMBER_MM * number


class SimulatedPart:
    """Baut Platte und Messtaster aus Bausteinen des Echtzeitteils."""

    def __init__(self, profile: MachineProfile) -> None:
        self._loads: defaultdict[str, list[str]] = defaultdict(list)
        self._functions: list[str] = []
        self._wires: list[str] = []
        self._gates: dict[str, int] = {}
        self.probe: str | None = None
        """Das Signal des Tasters, falls es ihn gibt."""
        self.toolsetter: str | None = None
        if profile.probe is None and profile.toolsetter is None:
            return
        self._find_the_tip(list(profile.axes).index("z"))
        if profile.probe is not None:
            corner = [profile.axes[axis].travel_min_mm for axis in "xy"]
            self.probe = self._build_the_plate(profile.probe, corner[0], corner[1])
        if profile.toolsetter is not None:
            self.toolsetter = self._build_the_toolsetter(profile)

    @property
    def gates(self) -> dict[str, int]:
        """Nenne die logischen Glieder, siehe ``release_chain.gates``."""
        return self._gates

    @property
    def parts(self) -> dict[str, list[str]]:
        """Nenne die übrigen Bausteine nach ihrer Art, siehe ``release_chain.part_lines``."""
        return self._loads

    def lines(self) -> list[str]:
        """Rechne und verdrahte alles. Laden muss es der Generator."""
        if not self._functions:
            return []
        return [
            "",
            "# An imaginary plate on the table and a tool setter, see core/simulated_part.py.",
            *(f"addf {name} servo-thread" for name in self._functions),
            *self._wires,
        ]

    def _find_the_tip(self, joint: int) -> None:
        number = self._part("conv_s32_float", "number")
        height, tip = self._part("sum2", "height"), self._part("sum2", "tip")
        self._wires += [
            "net xorian-sim-x joint.0.pos-fb",
            "net xorian-sim-y joint.1.pos-fb",
            f"net xorian-sim-tool iocontrol.0.tool-number => {number}.in",
            f"net xorian-sim-number {number}.out => {tip}.in1",
            "# Where Z really is. In the dry run LinuxCNC believes it to be somewhere else.",
            f"net J{joint}:pos-fb => {height}.in0",
            f"net xorian-sim-offset joint.{joint}.motor-offset => {height}.in1",
            f"setp {height}.gain1 -1",
            "# The longer the tool, the lower its tip.",
            f"net xorian-sim-z {height}.out => {tip}.in0",
            f"setp {tip}.gain1 {number_text(-_LONGER_PER_NUMBER_MM)}",
            f"setp {tip}.offset {number_text(-_SHORTEST_TOOL_MM)}",
            f"net xorian-sim-tip {tip}.out",
        ]

    def _build_the_plate(self, probe: ProbeProfile, left: float, front: float) -> str:
        radius = TIP_DIAMETER_MM / 2.0
        beside_the_pocket = self._gate(
            "beside-pocket", NAND, *self._inside("pocket", POCKET, left, front, -radius)
        )
        from_the_centre = self._square_of_the_distance(left + BORE_X_MM, front + BORE_Y_MM)
        free = (BORE_DIAMETER_MM / 2.0 - radius) ** 2
        beside_the_bore = self._gate(
            "beside-bore", NAND, self._between("bore", from_the_centre, -1.0, free)
        )
        return self._gate(
            "probe",
            AND,
            *self._inside("plate", PLATE, left, front, radius),
            self._lower_than("plate-z", TOP_MM),
            self._between("is-probe", "number", probe.tool - 0.5, probe.tool + 0.5),
            beside_the_pocket,
            beside_the_bore,
        )

    def _build_the_toolsetter(self, profile: MachineProfile) -> str:
        setter = profile.toolsetter
        assert setter is not None
        half, y = setter.plate_diameter_mm / 2.0, setter.y_mm
        # Ein breites Werkzeug steht dabei neben ihm. Wie breit es ist, weiß der Echtzeitteil nicht.
        ends = sorted((setter.x_mm, profile.beside_the_toolsetter(_WIDEST_TOOL_RADIUS_MM)))
        return self._gate(
            "toolsetter",
            AND,
            self._between("setter-x", "x", ends[0] - half, ends[1] + half),
            self._between("setter-y", "y", y - half, y + half),
            self._lower_than("setter-z", TOOLSETTER_TOP_MM),
            self._between("has-tool", "number", 0.5, 1e6),
        )

    # ---- Bausteine -----------------------------------------------------------------------------

    def _inside(
        self, name: str, where: Rectangle, left: float, front: float, wider: float
    ) -> tuple[str, str]:
        """Sieh nach, ob die Spindel über diesem Rechteck steht, um ``wider`` größer nach allen
        Seiten. Eine Kugel berührt eine Kante schon, wenn ihre Mitte noch einen Radius weg ist."""
        x = self._between(f"{name}-x", "x", left + where.left - wider, left + where.right + wider)
        y = self._between(f"{name}-y", "y", front + where.front - wider, front + where.back + wider)
        return x, y

    def _part(self, kind: str, name: str) -> str:
        full = f"xorian-sim-{name}"
        self._loads[kind].append(full)
        self._functions.append(full)
        return full

    def _between(self, name: str, value: str, low: float, high: float) -> str:
        """Vergleiche ein Signal mit zwei Grenzen. Zurück kommt der Pin, der dazwischen wahr ist."""
        part = self._part("wcomp", name)
        self._wires += [
            f"net xorian-sim-{value} => {part}.in",
            f"setp {part}.min {number_text(low)}",
            f"setp {part}.max {number_text(high)}",
        ]
        return f"{part}.out"

    def _lower_than(self, name: str, height: float) -> str:
        part = self._part("comp", name)
        self._wires += [
            f"net xorian-sim-tip => {part}.in0",
            f"setp {part}.in1 {number_text(height)}",
        ]
        return f"{part}.out"

    def _square_of_the_distance(self, x: float, y: float) -> str:
        """Rechne den Abstand der Spindel von dieser Stelle aus, zum Quadrat."""
        squares = []
        for axis, centre in (("x", x), ("y", y)):
            way, square = self._part("sum2", f"way-{axis}"), self._part("mult2", f"square-{axis}")
            self._wires += [
                f"net xorian-sim-{axis} => {way}.in0",
                f"setp {way}.offset {number_text(-centre)}",
                f"net {way} {way}.out => {square}.in0 {square}.in1",
            ]
            squares.append(square)
        total = self._part("sum2", "distance")
        self._wires += [
            *(f"net {square} {square}.out => {total}.in{n}" for n, square in enumerate(squares)),
            f"net {total} {total}.out",
        ]
        return "distance"

    def _gate(self, name: str, kind: int, *pins: str) -> str:
        """Verknüpfe diese Pins. Zurück kommt das Signal, das daraus wird."""
        full = f"xorian-sim-{name}"
        self._gates[full] = kind | len(pins)
        self._functions.append(full)
        self._wires += [
            *(
                f"net {pin.removesuffix('.out')} {pin} => {full}.in-{number:02d}"
                if pin.endswith(".out")
                else f"net {pin} => {full}.in-{number:02d}"
                for number, pin in enumerate(pins)
            ),
            f"net {full} {full}.{'and' if kind == AND else 'nand'}",
        ]
        return full
