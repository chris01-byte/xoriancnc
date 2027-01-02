"""Verdrahtung der Mesa-Karten (ADR-0029). Ob sie auch wirkt, prüft ``test_mesa_machine.py``."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from configparser import ConfigParser
from pathlib import Path

import pytest

from config.cards import CARDS as TERMINALS
from config.inputs import uses_by_input
from config.profile import MachineProfile
from core.configuration import generate_machine_configuration
from core.mesa_cards import CARD_PINS
from tests.hal.card_model import CARDS, DRIVER_DEFAULTS, pin_table
from tests.mesa_profiles import BOARDS, closed, driven_by, load, opened, probe, toolsetter


class Wiring:
    """Eine erzeugte HAL-Datei, zerlegt in Signale, Einstellungen und Funktionen."""

    def __init__(self, profile: MachineProfile, directory: Path) -> None:
        self.generated = generate_machine_configuration(profile, directory / "run")
        self.lines = self.generated.hal_path.read_text(encoding="utf-8").splitlines()
        self.pins: dict[str, list[str]] = defaultdict(list)
        self.settings: dict[str, str] = {}
        self.functions: list[str] = []
        for line in self.lines:
            words = [word for word in line.split() if word != "=>"]
            if words[:1] == ["net"]:
                self.pins[words[1]] += words[2:]
            elif words[:1] == ["setp"]:
                assert words[1] not in self.settings, f"zweimal gesetzt: {words[1]}"
                self.settings[words[1]] = words[2]
            elif words[:1] == ["addf"]:
                self.functions.append(words[1])

    def signal_at(self, pin: str) -> str:
        """Nenne das Signal an einem Pin."""
        (signal,) = [name for name, pins in self.pins.items() if pin in pins]
        return signal

    def source_of(self, pin: str) -> str:
        """Nenne den Pin der Karte, der diesen Pin speist."""
        (source,) = [p for p in self.pins[self.signal_at(pin)] if p.startswith("hm2_")]
        return source

    def ini(self, joint: int) -> dict[str, str]:
        ini = ConfigParser(strict=False, interpolation=None)
        ini.read(self.generated.ini_path, encoding="utf-8")
        return {key.upper(): value for key, value in ini[f"JOINT_{joint}"].items()}


def _wiring(directory: Path, board: str = "7i76e", **changes: object) -> Wiring:
    return Wiring(load(directory, board, **changes), directory)


# ---- Für jede Karte ------------------------------------------------------------------------------


@pytest.mark.parametrize("board", BOARDS)
def test_uses_only_pins_the_driver_creates_and_each_once(tmp_path: Path, board: str) -> None:
    """Ein falscher Name fiel erst beim Laden auf, und damit lief bisher keine Karte (B-26)."""
    enable = {"axes__x__drive__enable": {"output": 4, "inverted": True}}
    wiring = _wiring(tmp_path, board, **enable)
    prefix, table = CARDS[board].component, pin_table(CARDS[board])
    assert prefix == CARD_PINS[board].prefix
    used = [pin for pins in wiring.pins.values() for pin in pins] + list(wiring.settings)
    of_the_card = [pin.removeprefix(f"{prefix}.") for pin in used if pin.startswith("hm2_")]
    assert len(of_the_card) > 60
    assert set(of_the_card) <= set(table)
    # An jedem Pin hängt genau ein Signal, und an jedem Signal genau eine Quelle.
    twice = [pin for pin, count in Counter(used).items() if count > 1]
    assert twice == []
    for signal, pins in wiring.pins.items():
        sources = [
            p for p in pins if p.startswith(prefix) and table[p[len(prefix) + 1 :]][1] == "out"
        ]
        assert len(sources) <= 1, signal


@pytest.mark.parametrize("board", BOARDS)
def test_both_tables_of_the_cards_agree(board: str) -> None:
    """Was die Prüfung erlaubt, hat auch einen Pin."""
    terminals, pins, model = TERMINALS[board], CARD_PINS[board], CARDS[board]
    assert terminals.inputs == model.inputs
    assert terminals.step_channels == model.step_channels
    named = [*range(terminals.outputs), *terminals.spindle_terminals]
    names = {pins.output(terminal).removeprefix(f"{pins.prefix}."): terminal for terminal in named}
    assert set(names) == set(model.outputs)
    for name, terminal in names.items():
        assert pins.inverts(terminal) == f"{pins.prefix}.{model.outputs[name]}"
    assert terminals.has_analog_output is (pins.analog is not None) is bool(model.analog)


@pytest.mark.parametrize("board", BOARDS)
def test_every_step_channel_gets_all_its_times(tmp_path: Path, board: str) -> None:
    """# SAFETY: Mit den Vorgaben des Treibers schafft eine Achse nur 229 mm/min (B-21)."""
    wiring = _wiring(tmp_path, board, axes__y__drive__reverse=True)
    for joint, (velocity, scale) in enumerate(((62.5, 800), (62.5, -800), (31.25, 800))):
        channel = f"{CARDS[board].component}.stepgen.{joint:02d}"
        found = {name: float(wiring.settings[f"{channel}.{name}"]) for name in _STEP_SETTINGS}
        assert found == {
            "step_type": 0,
            "control-type": 0,
            "position-scale": scale,
            "maxvel": velocity,
            "maxaccel": 375,
            "steplen": 2500,
            "stepspace": 2500,
            "dirsetup": 5000,
            "dirhold": 5000,
        }
        assert wiring.signal_at(f"{channel}.enable") == wiring.signal_at(
            f"joint.{joint}.amp-enable-out"
        )
        # Bei Z liegt in beide Richtungen die Sperre des Probelaufs dazwischen (ADR-0032).
        there, back = f"{channel}.position-cmd", f"joint.{joint}.motor-pos-fb"
        if joint == 2:
            assert wiring.signal_at(there) == wiring.signal_at("xorian-z-to-drive.out")
            assert wiring.signal_at(back) == wiring.signal_at("xorian-z-to-linuxcnc.out")
            there, back = "xorian-z-to-drive.in0", "xorian-z-to-linuxcnc.in0"
        assert wiring.signal_at(there) == wiring.signal_at(f"joint.{joint}.motor-pos-cmd")
        assert wiring.source_of(back) == f"{channel}.position-fb"
    # Nichts davon bleibt, wie der Treiber es vorgibt.
    assert DRIVER_DEFAULTS["steplen"] == 163830


_STEP_SETTINGS = (
    "step_type",
    "control-type",
    "position-scale",
    "maxvel",
    "maxaccel",
    "steplen",
    "stepspace",
    "dirsetup",
    "dirhold",
)


@pytest.mark.parametrize("board", BOARDS)
def test_everything_happens_in_one_cycle_in_the_right_order(tmp_path: Path, board: str) -> None:
    """# SAFETY: Die Karte bekommt das Ergebnis dieses Takts, nicht das des vorigen."""
    wiring = _wiring(tmp_path, board, spindle__at_speed=None)
    functions = wiring.functions
    prefix = CARDS[board].component
    assert (functions[0], functions.index(f"{prefix}.write")) == (
        f"{prefix}.read",
        len(functions) - 1 - len({"xorian-no-tool-change", "xorian-tool"}),
    )
    order = [functions.index(name) for name in _ORDER]
    assert order == sorted(order)
    # Jeder geladene Baustein rechnet auch.
    loaded = {
        name
        for line in wiring.lines
        if (match := re.search(r"^loadrt (?!hm2|host|watchdog).* names=(\S+)", line))
        for name in match[1].split(",")
    }
    assert loaded <= set(functions)
    assert len(functions) == len(set(functions))
    # Und jede Funktion gehört zu einem geladenen Baustein.
    others = {"motion-command-handler", "motion-controller", "watchdog.process"}
    others |= {"watchdog.set-timeouts", f"{prefix}.read", f"{prefix}.write"}
    assert set(functions) - loaded == others


_ORDER = (
    "xorian-drives",
    "xorian-card",
    "xorian-z-to-linuxcnc",
    "motion-command-handler",
    "motion-controller",
    "xorian-spindle-turns",
    "watchdog.process",
    "xorian-gate",
    "xorian-spindle",
    "xorian-spindle-back",
    "xorian-spindle-off",
    "xorian-spindle-driven",
    "xorian-coasting",
    "xorian-coasting-there",
    "xorian-speed",
    "xorian-not-on",
    "xorian-z-way",
    "xorian-z-lock",
    "xorian-z-unlocked",
    "xorian-z-to-drive",
    "xorian-flood",
)


@pytest.mark.parametrize("board", BOARDS)
def test_card_and_drives_are_part_of_the_release_chain(tmp_path: Path, board: str) -> None:
    """# SAFETY: Fällt eines aus, gibt sie keine Achse mehr frei (B-21)."""
    wiring = _wiring(tmp_path, board)
    prefix = CARDS[board].component
    assert set(wiring.pins["xorian-card-ok"]) == {"xorian-card.nor", "xorian-gate.in-02"}
    assert wiring.source_of("xorian-card.in-00") == f"{prefix}.watchdog.has_bit"
    assert wiring.source_of("xorian-card.in-01") == f"{prefix}.packet-error-exceeded"
    assert set(wiring.pins["xorian-drives-ok"]) == {"xorian-drives.nor", "xorian-gate.in-03"}
    # Nur an der 7i76E können die Eingänge stehen bleiben, während die Karte weiterarbeitet.
    if board == "7i76e":
        assert wiring.source_of("xorian-terminals.in") == f"{prefix}.sserial.port-0.port_state"
        lost = wiring.pins[wiring.signal_at("xorian-card.in-02")]
        assert set(lost) == {"xorian-terminals-lost.nand", "xorian-card.in-02"}
        for bit in ("00", "01"):
            assert set(wiring.pins[wiring.signal_at(f"xorian-terminals.out-{bit}")]) == {
                f"xorian-terminals.out-{bit}",
                f"xorian-terminals-lost.in-{bit}",
            }
        functions = wiring.functions
        watch = ["xorian-terminals", "xorian-terminals-lost", "xorian-card"]
        assert functions[functions.index(watch[0]) :][:3] == watch
    else:
        assert not any("terminals" in line for line in wiring.lines)
    assert float(wiring.settings[f"{prefix}.watchdog.timeout_ns"]) == 5e6
    for joint in range(3):
        # LinuxCNC nennt den Antrieb, die Kette hält alle an.
        pins = wiring.pins[wiring.signal_at(f"joint.{joint}.amp-fault-in")]
        assert [pin for pin in pins if pin.startswith("xorian-drives.in-")] != []
    pins = wiring.pins[wiring.signal_at("spindle.0.amp-fault-in")]
    assert [pin for pin in pins if pin.startswith("xorian-drives.in-")] != []


def test_without_any_fault_input_the_chain_does_not_wait_for_one(tmp_path: Path) -> None:
    changes: dict[str, object] = {f"axes__{a}__drive__fault": None for a in "xyz"}
    wiring = _wiring(tmp_path, spindle__fault=None, **changes)
    assert not any("drives" in line for line in wiring.lines if not line.startswith("#"))
    ini = wiring.generated.ini_path.read_text(encoding="utf-8")
    assert "CONDITION = card xorian-card-ok" in ini
    # Nur das heißt „sie antwortet nicht mehr“. Watchdog und fehlende 24 V sind etwas anderes.
    assert "CARD_SILENT = xorian-card-packets" in ini
    assert "CONDITION = drives" not in ini


# ---- Eingänge ------------------------------------------------------------------------------------


@pytest.mark.parametrize(("contact", "suffix"), [(closed, "-not"), (opened, "")])
def test_a_torn_wire_at_a_normally_closed_contact_counts_as_actuated(
    tmp_path: Path, contact: object, suffix: str
) -> None:
    """# SAFETY: Ohne Strom ist ein Öffner ausgelöst. Genau das sieht man bei einem Drahtbruch."""
    assert callable(contact)
    wiring = _wiring(
        tmp_path,
        axes__x__switches__min=contact(1),
        axes__x__switches__home=contact(3),
        axes__x__drive__fault=contact(4),
        spindle__at_speed=contact(13),
        spindle__fault=contact(14),
    )
    for pin, number in (
        ("joint.0.neg-lim-sw-in", 1),
        ("joint.0.home-sw-in", 3),
        ("joint.0.amp-fault-in", 4),
        ("xorian-speed.in-03", 13),
        ("spindle.0.amp-fault-in", 14),
    ):
        assert wiring.source_of(pin) == f"hm2_7i76e.0.7i76.0.0.input-{number:02d}{suffix}"


def test_the_estop_chain_is_closed_only_while_current_flows(tmp_path: Path) -> None:
    """# SAFETY: Ein abgerissener Draht ist ein gedrückter Not-Aus. Kein Ausgang wirkt dorthin."""
    wiring = _wiring(tmp_path)
    assert wiring.pins["xorian-estop-closed"] == [
        "hm2_7i76e.0.7i76.0.0.input-00",
        "iocontrol.0.emc-enable-in",
    ]


@pytest.mark.parametrize("board", BOARDS)
def test_the_machine_process_can_read_every_input(tmp_path: Path, board: str) -> None:
    free = 9 if board == "7i96s" else 15
    both = {"probe": probe(closed(free)), "toolsetter": toolsetter(closed(free + 1))}
    profile = load(tmp_path, board, **both)
    wiring = Wiring(profile, tmp_path)
    notes = dict(
        line.removeprefix("INPUT = ").split()
        for line in wiring.generated.ini_path.read_text("utf-8").splitlines()
        if line.startswith("INPUT = ")
    )
    sides = ("min", "max", "home", "fault")
    unused = {name for name in notes if name.startswith("input-")}
    assert set(notes) - unused == {
        *(f"{axis}-{side}" for axis in "xyz" for side in sides),
        *("spindle-fault", "at-speed", "probe", "toolsetter"),
    }
    assert set(notes.values()) <= set(wiring.pins)
    assert wiring.signal_at("joint.1.home-sw-in") == notes["y-home"]
    assert wiring.signal_at("joint.2.amp-fault-in") == notes["z-fault"]


@pytest.mark.parametrize("board", BOARDS)
def test_no_terminal_stays_out_of_sight(tmp_path: Path, board: str) -> None:
    """Ein Schalter an der falschen Klemme fällt nur auf, wenn jemand auch sie sieht (ADR-0042)."""
    profile = load(tmp_path, board)
    wiring, pins = Wiring(profile, tmp_path), CARD_PINS[board]
    taken = set(uses_by_input(profile))
    connected = {pin for pins_of_signal in wiring.pins.values() for pin in pins_of_signal}

    for number in range(profile.card.inputs):
        pin = f"{pins.prefix}.{pins.input_name(number)}"
        free = f"xorian-input-{number:02d}"
        if number in taken:
            assert free not in wiring.pins
            assert {pin, f"{pin}-not"} & connected, number
        else:
            # Ohne Aufgabe führt sie auch nirgends hin.
            assert wiring.pins[free] == [pin]


# ---- Referenzfahrt -------------------------------------------------------------------------------


def test_limits_count_while_homing(tmp_path: Path) -> None:
    """# SAFETY: Löst der Referenzschalter nie aus, hält der Endschalter dahinter sie an (B-08)."""
    wiring = _wiring(tmp_path)
    assert [wiring.ini(joint)["HOME_IGNORE_LIMITS"] for joint in range(3)] == ["NO"] * 3
    assert not any(".homing" in line for line in wiring.lines)


def test_only_her_own_shared_switch_is_ignored_while_an_axis_homes(tmp_path: Path) -> None:
    """# SAFETY: Den muss sie treffen. Der am anderen Ende und die der anderen gelten weiter."""
    wiring = _wiring(tmp_path, axes__x__switches__home=closed(1))
    source = "hm2_7i76e.0.7i76.0.0.input-01-not"
    assert wiring.source_of("joint.0.home-sw-in") == source
    assert wiring.pins[wiring.signal_at("joint.0.neg-lim-sw-in")] == [
        "xorian-x-min.and",
        "joint.0.neg-lim-sw-in",
    ]
    assert wiring.source_of("xorian-x-min.in-00") == source
    assert set(wiring.pins[wiring.signal_at("xorian-x-min.in-01")]) == {
        "xorian-x-not-homing.nand",
        "xorian-x-min.in-01",
    }
    assert set(wiring.pins["x-homing"]) == {"joint.0.homing", "xorian-x-not-homing.in-00"}
    assert wiring.source_of("joint.0.pos-lim-sw-in").endswith("input-02-not")
    assert wiring.source_of("joint.1.neg-lim-sw-in").endswith("input-05-not")
    # Das Glied rechnet, bevor LinuxCNC die Achse führt.
    functions = wiring.functions
    assert functions.index("xorian-x-min") < functions.index("motion-controller")
    assert functions.index("xorian-x-not-homing") < functions.index("xorian-x-min")


def test_both_ends_on_one_line_are_ignored_together(tmp_path: Path) -> None:
    shared = {f"axes__x__switches__{side}": closed(1) for side in ("min", "max", "home")}
    wiring = _wiring(tmp_path, **shared)
    assert {"xorian-x-min", "xorian-x-max"} <= set(wiring.functions)
    assert wiring.functions.count("xorian-x-not-homing") == 1
    for side, pin in (("min", "neg"), ("max", "pos")):
        assert f"xorian-x-{side}.and" in wiring.pins[wiring.signal_at(f"joint.0.{pin}-lim-sw-in")]


def test_all_limits_in_one_line_reach_every_joint(tmp_path: Path) -> None:
    shared = {f"axes__{a}__switches__{side}": closed(1) for a in "xyz" for side in ("min", "max")}
    wiring = _wiring(tmp_path, **shared)
    pins = set(wiring.pins[wiring.signal_at("joint.0.neg-lim-sw-in")])
    assert pins == {
        "hm2_7i76e.0.7i76.0.0.input-01-not",
        *(f"joint.{joint}.{end}-lim-sw-in" for joint in range(3) for end in ("neg", "pos")),
    }


def test_a_manual_reference_moves_nothing(tmp_path: Path) -> None:
    """Ohne Suchgeschwindigkeit gilt die Achse als referenziert, wo sie steht."""
    wiring = _wiring(
        tmp_path,
        axes__y__homing={"method": "manual", "at_mm": 12.5},
        axes__y__switches__home=None,
    )
    joint = wiring.ini(1)
    assert [joint[name] for name in ("HOME_SEARCH_VEL", "HOME_LATCH_VEL")] == ["0", "0"]
    assert [joint[name] for name in ("HOME", "HOME_OFFSET")] == ["12.5", "12.5"]
    # SAFETY: Ohne Nummer referenziert sie nur der Maschinenprozess, nach allen anderen. Mit einer
    # käme sie auch nach einem Stopp an die Reihe (B-191).
    assert [wiring.ini(index).get("HOME_SEQUENCE") for index in range(3)] == ["1", None, "0"]


def test_the_travel_begins_behind_the_reference_switch(tmp_path: Path) -> None:
    wiring = _wiring(tmp_path, axes__x__homing__backoff_mm=3, axes__z__homing__backoff_mm=0.5)
    x, z = wiring.ini(0), wiring.ini(2)
    assert (x["HOME_OFFSET"], x["HOME"], x["HOME_SEARCH_VEL"]) == ("-3", "0", "-10")
    assert (z["HOME_OFFSET"], z["HOME"], z["HOME_SEARCH_VEL"]) == ("0.5", "0", "10")


# ---- Spindel, Freigaben, Kühlung -----------------------------------------------------------------


@pytest.mark.parametrize("board", BOARDS)
def test_nothing_starts_the_spindle_past_the_release_chain(tmp_path: Path, board: str) -> None:
    """# SAFETY: Ist milltask tot, steht sein Spindelbefehl noch an."""
    wiring = _wiring(tmp_path, board)
    prefix = CARDS[board].component
    enable = {"7i76e": "7i76.0.0.spinena"}.get(board, "ssr.00.out-00")
    pins = wiring.pins["xorian-spindle-enable"]
    assert pins[0] == "xorian-spindle.and"
    extra = {"7i95": "stepgen.03.enable", "7i96s": "pwmgen.00.enable"}
    wanted = [enable, *([extra[board]] if board in extra else [])]
    assert [pin for pin in pins if pin.startswith("hm2_")] == [f"{prefix}.{n}" for n in wanted]


def test_the_voltage_for_the_speed_needs_its_own_terminal(tmp_path: Path) -> None:
    """An der 7i76E bleibt die Spannung sonst 0, und die Spindel steht mit Freigabe (B-204)."""
    wiring = _wiring(tmp_path, spindle__enable={"output": 0})
    outputs = [pin for pin in wiring.pins["xorian-spindle-enable"] if pin.startswith("hm2_")]
    assert outputs == [f"hm2_7i76e.0.7i76.0.0.{name}" for name in ("output-00", "spinena")]
    relay = _wiring(tmp_path, spindle__enable={"output": 0}, spindle__output="on_off")
    assert not any("spinena" in line for line in relay.lines)


def test_the_speed_reaches_the_card_in_its_own_way(tmp_path: Path) -> None:
    analog = _wiring(tmp_path, "7i76e")
    assert "hm2_7i76e.0.7i76.0.0.spinout" in analog.pins["xorian-spindle-speed"]
    assert analog.settings["hm2_7i76e.0.7i76.0.0.spinout-scalemax"] == "24000"
    assert analog.settings["hm2_7i76e.0.7i76.0.0.spinout-maxlim"] == "24000"
    small = _wiring(tmp_path, "7i96s")
    assert "hm2_7i96s.0.pwmgen.00.value" in small.pins["xorian-spindle-speed"]
    assert small.settings["hm2_7i96s.0.pwmgen.00.scale"] == "24000"
    clock = _wiring(tmp_path, "7i95")
    channel = "hm2_7i95.0.stepgen.03"
    assert clock.pins["xorian-spindle-clock"] == [
        "spindle.0.speed-out-rps",
        f"{channel}.velocity-cmd",
    ]
    # 24000 U/min sind 400 Umdrehungen je Sekunde, erreicht in 2 s und nicht schneller.
    values = {name: clock.settings[f"{channel}.{name}"] for name in _STEP_SETTINGS}
    assert (values["control-type"], values["position-scale"]) == ("1", "200")
    assert (values["maxvel"], values["maxaccel"]) == ("500", "200")
    assert "num_stepgens=4" in next(line for line in clock.lines if "hm2_eth" in line)


def test_a_spindle_without_a_reverse_output_never_turns_for_m4(tmp_path: Path) -> None:
    """# SAFETY: Sonst liefe sie rechts herum, obwohl das Programm links verlangt."""
    wiring = _wiring(tmp_path, spindle__reverse=None)
    assert wiring.pins["xorian-spindle-has-speed"] == ["xorian-spindle.in-03", "spindle.0.forward"]
    both = _wiring(tmp_path)
    assert both.pins["xorian-spindle-has-speed"][1] == "xorian-spindle-turns.or"
    direction = both.pins["xorian-spindle-back"]
    assert direction == ["xorian-spindle-back.and", "hm2_7i76e.0.7i76.0.0.spindir"]


@pytest.mark.parametrize(
    ("board", "output", "speed"),
    [("7i76e", "analog", 0), ("7i95", "step_dir", 0), ("7i95", "on_off", 24000)],
)
def test_only_behind_a_relay_a_speed_outlives_the_program(
    tmp_path: Path, board: str, output: str, speed: int
) -> None:
    """# SAFETY: Sonst liefe der große Fräser nach einem ``M3`` so schnell wie der kleine
    davor (B-225). Ein Relais kennt nur eine, dort sperrte es nur gute Programme (B-238)."""
    ini = _wiring(tmp_path, board, **driven_by(output)).generated.ini_path.read_text("utf-8")
    assert f"\nRESTING_SPEED = {speed}\n" in ini


@pytest.mark.parametrize("board", BOARDS)
def test_what_nobody_reports_is_not_shown(tmp_path: Path, board: str) -> None:
    """Gerechnet ist nicht gemeldet. Wie der Vorschub wartet, prüft ``test_mesa_logic.py``."""
    for reported, changes in ((True, {}), (False, {"spindle__at_speed": None})):
        wiring = _wiring(tmp_path, board, **changes)
        ini = wiring.generated.ini_path.read_text("utf-8")
        assert ("INPUT = at-speed" in ini) is reported
        assert wiring.pins[wiring.signal_at("spindle.0.at-speed")][0] == "xorian-may-feed.or"


def test_drives_may_share_an_inverted_enable(tmp_path: Path) -> None:
    together = {f"axes__{a}__drive__enable": {"output": 5, "inverted": True} for a in "xy"}
    wiring = _wiring(tmp_path, **together)
    output = "hm2_7i76e.0.7i76.0.0.output-05"
    assert wiring.pins["x-enable"][-1] == output
    assert wiring.settings[f"{output}-invert"] == "1"
    assert output not in wiring.pins["y-enable"]


def test_coolant_reaches_its_outputs(tmp_path: Path) -> None:
    wiring = _wiring(tmp_path)
    for name, number in (("flood", 2), ("mist", 3)):
        output = f"hm2_7i76e.0.7i76.0.0.output-{number:02d}"
        # Der Probelauf hält es zurück. Dass er es wirklich tut, prüft ``test_z_lock.py``.
        gate = f"xorian-{name}"
        assert wiring.signal_at(f"iocontrol.0.coolant-{name}") == wiring.signal_at(f"{gate}.in-00")
        assert wiring.signal_at("xorian-z-unlocked.nand") == wiring.signal_at(f"{gate}.in-01")
        assert wiring.pins[gate] == [f"{gate}.and", output]
    dry = _wiring(tmp_path, coolant=None)
    assert not any("coolant" in line or "xorian-flood" in line for line in dry.lines)


def test_own_lines_come_last_in_a_file_of_their_own(tmp_path: Path) -> None:
    """LinuxCNC nennt zu einem Fehler Datei und Zeile. So sind es die der eigenen Datei."""
    profile = load(tmp_path)
    own = ["# verified addition", "net brake motion.motion-enabled"]
    first = generate_machine_configuration(profile, tmp_path / "a", custom_hal=own)
    second = generate_machine_configuration(profile, tmp_path / "b", custom_hal=own)
    without = generate_machine_configuration(profile, tmp_path / "c")
    for name in ("xoriancnc.hal", "xoriancnc.ini", "custom.hal"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()
    assert first.hal_path.read_bytes() == without.hal_path.read_bytes()
    assert (tmp_path / "a" / "custom.hal").read_text(encoding="utf-8") == "\n".join(own) + "\n"
    files = re.findall(r"^HALFILE = (.*)$", second.ini_path.read_text(encoding="utf-8"), re.M)
    assert files == ["xoriancnc.hal", "custom.hal"]
    assert not (tmp_path / "c" / "custom.hal").exists()
    assert "custom.hal" not in without.ini_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("board", BOARDS)
def test_the_guide_names_every_part_that_is_already_loaded(
    repository_root: Path, tmp_path: Path, board: str
) -> None:
    """LinuxCNC lädt keinen zweimal. Wer eigene Zeilen schreibt, muss wissen, welche fehlen."""
    guide = (repository_root / "docs/service/kiosk-betrieb.md").read_text(encoding="utf-8")
    (names,) = re.findall(r"LinuxCNC lädt keinen Baustein zweimal\.(.*?)\n\n", guide, re.DOTALL)
    free = 9 if board == "7i96s" else 15
    both = {"probe": probe(closed(free)), "toolsetter": toolsetter(closed(free + 1))}
    wiring = _wiring(tmp_path, board, **both)
    loaded = {line.split()[1] for line in wiring.lines if line.startswith("loadrt ")}
    own = {name for name in loaded if "[" not in name} - {"hostmot2", "hm2_eth"}

    assert own <= set(re.findall(r"`(\w+)`", names))
    assert "mux4" in own, "Sonst sähe das hier nach nichts."
