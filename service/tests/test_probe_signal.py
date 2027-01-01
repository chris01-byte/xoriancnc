"""Der Weg des Tastersignals zu LinuxCNC, Takt für Takt gerechnet (ADR-0031).

Ohne LinuxCNC und in Sekunden. Dass es dort ebenso ist, prüfen ``test_probing.py`` und
``test_mesa_machine.py``.
"""

from __future__ import annotations

import math
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from random import Random

import pytest

from config.profile import InputSignal, MachineProfile, load_profile
from core.configuration import GeneratedConfiguration, generate_machine_configuration
from core.mesa_cards import CARD_PINS
from core.simulated_part import (
    BORE_DIAMETER_MM,
    BORE_X_MM,
    BORE_Y_MM,
    PLATE,
    POCKET,
    TIP_DIAMETER_MM,
    TOOLSETTER_TOP_MM,
    TOP_MM,
    Rectangle,
    tool_length_mm,
)
from tests.hal.netlist import CYCLE_SECONDS, Netlist
from tests.mesa_profiles import BOARDS, as_toml, changed, closed, load, probe, toolsetter

CONTROLLERS = ("sim", *BOARDS)


class Wired:
    """Eine erzeugte Verdrahtung, an der jemand den Taster anfasst."""

    def __init__(self, generated: GeneratedConfiguration, pins: Mapping[str, str]) -> None:
        self.hal = Netlist(generated.hal_path)
        self._pins = pins
        self.hal["hm2_7i76e.0.sserial.port-0.port_state"] = 3
        self.run(0.05)
        self.hal["xorian-gate.in-00"] = 1
        self.run(0.05)
        assert self.hal["motion.enable"] and not self.is_seen

    def run(self, seconds: float = CYCLE_SECONDS) -> None:
        """Lass Zeit vergehen, mit einem Lebenszeichen in jedem Takt."""
        for _ in range(round(seconds / CYCLE_SECONDS)):
            self.hal["xorian-echo.in-00"] = not self.hal["xorian-echo.in-00"]
            self.hal.run()

    def spindle_holds(self, *, probe: bool, surely: bool = True) -> None:
        """Sag, was der Maschinenprozess über die Spindel weiß."""
        self.hal["xorian-probe-is-in"] = probe
        self.hal["xorian-probe-may-be-in"] = probe or not surely

    def press(self, name: str, *, on: bool = True) -> None:
        """Löse einen von beiden aus oder lass ihn los."""
        self.hal[self._pins[name]] = on
        self.run()

    @property
    def is_seen(self) -> bool:
        """Melde, ob LinuxCNC eine Berührung sieht."""
        return bool(self.hal["motion.probe-input"])

    @property
    def stops_jogs(self) -> bool:
        """Melde, ob LinuxCNC gerade jeden Jog anhält."""
        return bool(self.hal["motion.jog-stop"])


def _wired(
    root: Path, directory: Path, controller: str, names: Sequence[str] = ("probe", "toolsetter")
) -> Wired:
    """Verdrahte Taster und Messtaster, jeden an seinem eigenen Eingang."""
    if controller == "sim":
        profile = _simulated(root, directory, names)
        # Im Simulator berührt der Taster das gedachte Teil. Hier fasst ihn der Test selbst an.
        pins = {"probe": "xorian-sim-probe", "toolsetter": "xorian-sim-toolsetter"}
        generated = generate_machine_configuration(profile, directory / "run")
        text = generated.hal_path.read_text("utf-8")
        for pin in (pins[name] for name in names):
            for line in (f"addf {pin} servo-thread\n", f"net {pin} {pin}.and\n"):
                assert line in text
                text = text.replace(line, "")
        generated.hal_path.write_text(text, encoding="utf-8")
        return Wired(generated, pins)
    first = 9 if controller == "7i96s" else 20
    numbers = {"probe": first, "toolsetter": first + 1}
    sections = {"probe": probe(closed(first)), "toolsetter": toolsetter(closed(first + 1))}
    return _card(directory, controller, {name: sections[name] for name in names}, numbers)


def _card(
    directory: Path, board: str, sections: Mapping[str, object], numbers: Mapping[str, int]
) -> Wired:
    profile = load(directory, board, **sections)
    generated = generate_machine_configuration(profile, directory / "run")
    pins = {
        name: CARD_PINS[board].input(InputSignal(number, "normally_closed"))
        for name, number in numbers.items()
    }
    return Wired(generated, pins)


def _simulated(root: Path, directory: Path, names: Sequence[str]) -> MachineProfile:
    source = tomllib.loads((root / "profiles" / "sim.toml").read_text(encoding="utf-8"))
    missing = {name: None for name in ("probe", "toolsetter") if name not in names}
    path = directory / "sim.toml"
    path.write_text(as_toml(changed(source, missing)), encoding="utf-8")
    return load_profile(path)


# ---- Berührung und Prellen -----------------------------------------------------------------------


@pytest.mark.parametrize("name", ["probe", "toolsetter"])
@pytest.mark.parametrize("controller", CONTROLLERS)
def test_a_contact_counts_at_once_and_ends_only_after_bouncing(
    repository_root: Path, tmp_path: Path, controller: str, name: str
) -> None:
    """# SAFETY: Beim zweiten Schließen hat LinuxCNC die Suche beendet und hält es für einen
    Zusammenstoß. Gemessen: Ein prellender Kontakt bricht jede Messung ab."""
    mill = _wired(repository_root, tmp_path, controller)
    mill.spindle_holds(probe=True)
    mill.run()
    mill.press(name)
    assert mill.is_seen
    for gap in (0.001, 0.004, 0.02, 0.049):
        mill.press(name, on=False)
        mill.run(gap - CYCLE_SECONDS)
        assert mill.is_seen, gap
        mill.press(name)
        mill.run(0.001)
    mill.press(name, on=False)
    mill.run(0.048)
    assert mill.is_seen
    mill.run(0.002)
    assert not mill.is_seen


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_an_unplugged_probe_in_the_cupboard_disturbs_nobody(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Ein Öffner meldet ausgesteckt dauernd „ausgelöst“. Der Messtaster muss trotzdem
    gehen. Solange niemand weiß, was steckt, zählt der Taster aber mit."""
    mill = _wired(repository_root, tmp_path, controller)
    mill.spindle_holds(probe=False)
    mill.press("probe")
    assert not mill.is_seen
    mill.press("toolsetter")
    assert mill.is_seen
    mill.press("toolsetter", on=False)
    mill.run(0.06)
    assert not mill.is_seen
    mill.spindle_holds(probe=False, surely=False)
    mill.run()
    assert mill.is_seen


@pytest.mark.parametrize("name", ["probe", "toolsetter"])
@pytest.mark.parametrize("controller", CONTROLLERS)
def test_only_the_beginning_of_a_contact_stops_a_jog(
    repository_root: Path, tmp_path: Path, controller: str, name: str
) -> None:
    """# SAFETY: LinuxCNC selbst hielte die Achse ohne Rampe an (B-359). Danach muss sie aber vom
    Teil wegfahren können, solange der Taster noch ausgelöst ist."""
    mill = _wired(repository_root, tmp_path, controller)
    mill.spindle_holds(probe=True)
    mill.press(name)
    mill.run(0.002)
    assert mill.stops_jogs
    mill.run(0.02)
    assert mill.is_seen and not mill.stops_jogs
    mill.press(name, on=False)
    mill.run(0.1)
    assert not mill.stops_jogs
    ini = (tmp_path / "run" / "xoriancnc.ini").read_text("utf-8")
    assert "\nNO_PROBE_JOG_ERROR = 1\n" in ini.partition("[TRAJ]")[2].partition("[KINS]")[0]


@pytest.mark.parametrize(("stuck", "touches"), [("toolsetter", "probe"), ("probe", "toolsetter")])
@pytest.mark.parametrize("controller", CONTROLLERS)
def test_one_that_is_tripped_all_day_never_hides_the_other(
    repository_root: Path, tmp_path: Path, controller: str, stuck: str, touches: str
) -> None:
    """# SAFETY: Am Messtaster ist ein Draht gerissen, oder ein Span liegt darauf. LinuxCNC hält nur
    an, wo eine Berührung beginnt. Der Taster fuhr 36 mm in das Teil (B-371)."""
    mill = _wired(repository_root, tmp_path, controller)
    mill.spindle_holds(probe=True)
    mill.press(stuck)
    mill.run(1.0)
    for _ in range(2):
        assert mill.is_seen and not mill.stops_jogs
        mill.press(touches)
        assert not mill.is_seen, "Erst wieder frei, dann neu: Nur das hält LinuxCNC an."
        assert mill.stops_jogs
        mill.run()
        assert mill.is_seen and mill.stops_jogs
        mill.run(0.02)
        assert mill.is_seen and not mill.stops_jogs, "Danach muss er wegfahren können."
        mill.press(touches, on=False)
        mill.run(0.06)
        assert mill.is_seen


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_both_at_once_are_one_contact(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    mill = _wired(repository_root, tmp_path, controller)
    mill.spindle_holds(probe=True)
    mill.run()
    mill.hal[mill._pins["probe"]] = mill.hal[mill._pins["toolsetter"]] = True
    mill.run(0.002)
    assert mill.is_seen and mill.stops_jogs


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_without_a_heartbeat_jogs_stop_as_before(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Vor ``jog-stop`` liegt jetzt ein Glied mehr. Die Freigabekette kommt noch durch."""
    mill = _wired(repository_root, tmp_path, controller)
    assert not mill.stops_jogs
    mill.hal.run(0.2)
    assert mill.stops_jogs and mill.hal["motion.feed-inhibit"] and mill.hal["motion.feed-hold"]


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_the_spindle_never_turns_with_the_probe_in_it(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Sie risse Taster und Kabel ab. Auch dann, wenn keine Prüfung es kommen sah."""
    mill = _wired(repository_root, tmp_path, controller)
    signals = {"motion.motion-enabled": 1, "sample:enable": 1, "xorian-axes-enabled": 1}
    speed = {"on": 1, "forward": 1, "speed-out": 1000, "speed-out-abs": 1000}
    for name, value in {**signals, **{f"spindle.0.{pin}": v for pin, v in speed.items()}}.items():
        mill.hal[name] = value
    for holds_the_probe in (False, True, False):
        mill.spindle_holds(probe=holds_the_probe)
        mill.run(0.01)
        assert bool(mill.hal["xorian-spindle.and"]) is not holds_the_probe


@pytest.mark.parametrize("board", BOARDS)
def test_both_may_hang_on_one_terminal(repository_root: Path, tmp_path: Path, board: str) -> None:
    """Dann lässt sich nicht sagen, wer auslöst, und das Signal zählt immer."""
    number = {"7i76e": 31, "7i95": 23, "7i96s": 10}[board]
    sections = {"probe": probe(closed(number)), "toolsetter": toolsetter(closed(number))}
    mill = _card(tmp_path, board, sections, {"probe": number, "toolsetter": number})
    for is_in in (True, False):
        mill.spindle_holds(probe=is_in)
        mill.press("probe")
        assert mill.is_seen
        mill.press("probe", on=False)
        mill.run(0.06)
        assert not mill.is_seen


@pytest.mark.parametrize("name", ["probe", "toolsetter"])
@pytest.mark.parametrize("controller", CONTROLLERS)
def test_each_of_them_works_alone(
    repository_root: Path, tmp_path: Path, controller: str, name: str
) -> None:
    mill = _wired(repository_root, tmp_path, controller, [name])
    mill.spindle_holds(probe=True)
    mill.press(name)
    assert mill.is_seen
    text = (tmp_path / "run" / "xoriancnc.hal").read_text("utf-8")
    assert ("xorian-probe-is-in" in text) is (name == "probe")


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_a_machine_without_a_probe_is_wired_as_before(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    mill = _wired(repository_root, tmp_path, controller, [])
    text = "".join(path.read_text("utf-8") for path in (tmp_path / "run").glob("xoriancnc.*"))
    for word in ("probe", "PROBE", "touch", "timedelay", "xorian-sim", "PROVEN"):
        assert word not in text, word
    mill.hal.run(0.2)
    assert mill.stops_jogs


# ---- Was der Maschinenprozess davon erfährt ------------------------------------------------------


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_the_machine_process_learns_who_the_probe_is(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Nur im Simulator gilt das Signal als bewiesen. Dort steckt kein Kabel."""
    _wired(repository_root, tmp_path, controller)
    notes = (tmp_path / "run" / "xoriancnc.ini").read_text("utf-8").partition("[XORIAN]")[2]
    lines = notes.partition("\n[")[0].splitlines()
    signals = "xorian-sim" if controller == "sim" else "xorian-in"
    assert {f"INPUT = {name} {signals}-{name}" for name in ("probe", "toolsetter")} <= {*lines}
    assert [line for line in lines if line.startswith("PROVEN")] == (
        ["PROVEN = probe", "PROVEN = toolsetter"] if controller == "sim" else []
    )
    # Aus dieser Fahrt steht die langsamste Achse nach 5 mm, siehe test_profile.py.
    fastest = 1867 if controller == "sim" else 2279
    assert lines[lines.index("PROBE_TOOL = 99") :][2] == f"PROBE_JOG = {fastest}"


@pytest.mark.parametrize("last_tools", [(99,), (0,), (1, 99), ()])
def test_the_machine_process_learns_what_was_in_the_spindle(
    repository_root: Path, tmp_path: Path, last_tools: tuple[int, ...]
) -> None:
    """# SAFETY: Nach dem Neustart weiß LinuxCNC es nicht mehr, und der Taster steckt noch."""
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    generated = generate_machine_configuration(profile, tmp_path / "run", last_tools=last_tools)
    notes = generated.ini_path.read_text("utf-8").partition("[XORIAN]")[2].splitlines()
    named = [line for line in notes if line.startswith("LAST_TOOL")]
    assert named == [f"LAST_TOOL = {number}" for number in last_tools]


# ---- Das gedachte Teil ---------------------------------------------------------------------------


def _touches(profile: MachineProfile, number: int, x: float, y: float, tip: float) -> set[str]:
    """Rechne nach, was ein Werkzeug hier berührt. Unabhängig von den Bausteinen."""
    left, front = (profile.axes[axis].travel_min_mm for axis in "xy")
    setter, radius = profile.toolsetter, TIP_DIAMETER_MM / 2.0
    assert setter is not None
    touched = set()

    def is_inside(where: Rectangle, wider: float) -> bool:
        return (
            left + where.left - wider < x < left + where.right + wider
            and front + where.front - wider < y < front + where.back + wider
        )

    from_the_bore = math.dist((x, y), (left + BORE_X_MM, front + BORE_Y_MM))
    in_the_part = is_inside(PLATE, radius) and not is_inside(POCKET, -radius)
    in_the_part = in_the_part and from_the_bore >= BORE_DIAMETER_MM / 2.0 - radius
    if number == 99 and tip < TOP_MM and in_the_part:
        touched.add("probe")
    # Breite Werkzeuge stehen beim Messen bis zu 60 mm links von ihm.
    half = setter.plate_diameter_mm / 2.0
    on_the_plate = -60.0 - half < x - setter.x_mm < half and abs(y - setter.y_mm) < half
    if number > 0 and tip < TOOLSETTER_TOP_MM and on_the_plate:
        touched.add("toolsetter")
    return touched


@pytest.mark.parametrize("left", [0.0, -250.0])
def test_the_imaginary_part_is_where_the_description_says(
    repository_root: Path, tmp_path: Path, left: float
) -> None:
    """Sonst taugt der Simulator nicht als Maßstab. Auch mit einem anderen Verfahrweg."""
    source = tomllib.loads((repository_root / "profiles" / "sim.toml").read_text("utf-8"))
    path = tmp_path / "sim.toml"
    place = {"axes.x.travel_min_mm": left, "axes.x.travel_max_mm": left + 400.0}
    path.write_text(
        as_toml(changed(source, {**place, "toolsetter.x_mm": left + 390.0, "parking": None})),
        encoding="utf-8",
    )
    profile = load_profile(path)
    hal = Netlist(generate_machine_configuration(profile, tmp_path / "run").hal_path)
    dice, seen = Random(11), {"probe": 0, "toolsetter": 0, "nothing": 0}
    edges = [
        (left + PLATE.left - TIP_DIAMETER_MM / 2.0, 130.0),
        (left + PLATE.right + TIP_DIAMETER_MM / 2.0, 90.0),
        (left + POCKET.left + TIP_DIAMETER_MM / 2.0, 130.0),
        (left + POCKET.right - TIP_DIAMETER_MM / 2.0, 110.0),
        (left + BORE_X_MM + (BORE_DIAMETER_MM - TIP_DIAMETER_MM) / 2.0, BORE_Y_MM),
        (left + BORE_X_MM, BORE_Y_MM - (BORE_DIAMETER_MM - TIP_DIAMETER_MM) / 2.0),
        (left + 390.0 + 8.0, 290.0),
    ]
    places = [(x + step, y) for x, y in edges for step in (-0.01, 0.01)]
    places += [(left + dice.uniform(0, 400), dice.uniform(0, 300)) for _ in range(400)]
    places += [(left + dice.uniform(300, 400), dice.uniform(270, 300)) for _ in range(100)]
    for x, y in places:
        for number in (0, 1, 99, 120):
            for tip in (TOOLSETTER_TOP_MM + 0.01, TOOLSETTER_TOP_MM - 0.01, TOP_MM - 0.01):
                hal["iocontrol.0.tool-number"] = number
                hal["joint.0.pos-fb"], hal["joint.1.pos-fb"] = x, y
                # Es zählt, wo die Achse wirklich steht. Im Probelauf glaubt LinuxCNC etwas anderes.
                offset = dice.uniform(-3, 3)
                hal["joint.2.pos-fb"] = 0.0
                hal["joint.2.motor-offset"] = offset
                hal["xorian-sim-height.in0"] = tip + tool_length_mm(number) + offset
                hal.run()
                found = {n for n in ("probe", "toolsetter") if hal[f"xorian-sim-{n}.and"]}
                assert found == _touches(profile, number, x, y, tip), (x, y, number, tip)
                for name in found or {"nothing"}:
                    seen[name] += 1
    assert min(seen.values()) > 30
