"""Was in jeder erzeugten Konfiguration steht, für den Simulator und für jede Karte."""

from __future__ import annotations

from configparser import ConfigParser
from pathlib import Path
from typing import cast

import pytest

from config.profile import SwitchHoming, load_profile
from core.configuration import (
    BUFFER_FILE_NAME,
    LIMIT_MARGIN_MM,
    generate_machine_configuration,
    release_timing,
)
from core.machine import release_chain
from core.simulator import SimulatorRuntime
from tests import mesa_profiles
from tests.hal.netlist import Netlist

CONTROLLERS = ("sim", *mesa_profiles.BOARDS)

# Abschnitte und Einträge aus sim/axis/axis_mm.ini, der Vorlage im Paket von LinuxCNC 2.9.4.
_REFERENCE_INI = {
    "EMC": ("VERSION", "MACHINE", "DEBUG"),
    "DISPLAY": (
        "DISPLAY",
        "CYCLE_TIME",
        "POSITION_OFFSET",
        "POSITION_FEEDBACK",
        "MAX_FEED_OVERRIDE",
        "MAX_SPINDLE_OVERRIDE",
        "PROGRAM_PREFIX",
    ),
    "TASK": ("TASK", "CYCLE_TIME"),
    "RS274NGC": ("PARAMETER_FILE",),
    "EMCMOT": ("EMCMOT", "COMM_TIMEOUT", "BASE_PERIOD", "SERVO_PERIOD"),
    "EMCIO": ("EMCIO", "CYCLE_TIME", "TOOL_TABLE"),
    "HAL": ("HALFILE",),
    "TRAJ": (
        "COORDINATES",
        "LINEAR_UNITS",
        "ANGULAR_UNITS",
        "DEFAULT_LINEAR_VELOCITY",
        "MAX_LINEAR_VELOCITY",
        "DEFAULT_LINEAR_ACCELERATION",
        "MAX_LINEAR_ACCELERATION",
    ),
    "KINS": ("KINEMATICS", "JOINTS"),
    **{
        f"AXIS_{name}": ("MAX_VELOCITY", "MAX_ACCELERATION", "MIN_LIMIT", "MAX_LIMIT")
        for name in "XYZ"
    },
    **{
        f"JOINT_{index}": (
            "TYPE",
            "HOME",
            "MAX_VELOCITY",
            "MAX_ACCELERATION",
            "BACKLASH",
            "MIN_LIMIT",
            "MAX_LIMIT",
            "FERROR",
            "MIN_FERROR",
            "HOME_OFFSET",
            "HOME_SEARCH_VEL",
            "HOME_LATCH_VEL",
            "HOME_USE_INDEX",
            "HOME_IGNORE_LIMITS",
            "HOME_SEQUENCE",
        )
        for index in range(3)
    },
}
# Bewusst nicht übernommen: Hilfe, Startbild und Schrittweiten gehören zur Oberfläche AXIS,
# FILTER wandelt Bilder in Programme, halui ersetzt der Maschinenprozess, POSITION_FILE merkt
# sich eine Lage, die ohne Referenzfahrt nicht gilt, TOOL_CHANGE_POSITION fährt vor M6 weg.


def test_generates_byte_identical_configuration_for_the_same_profile(
    repository_root: Path,
    tmp_path: Path,
) -> None:
    """Gleiches Profil erzeugt unabhängig vom Zielpfad exakt gleiche Dateien."""
    profile = load_profile(repository_root / "profiles" / "sim.toml")

    first = generate_machine_configuration(profile, tmp_path / "first")
    second = generate_machine_configuration(profile, tmp_path / "second")

    assert first.ini_path.read_bytes() == second.ini_path.read_bytes()
    assert first.hal_path.read_bytes() == second.hal_path.read_bytes()
    assert first.tool_table_path.read_bytes() == second.tool_table_path.read_bytes()
    ini = first.ini_path.read_text(encoding="utf-8")
    assert "HALFILE = LIB:basic_sim.tcl -no_use_hal_manualtoolchange" in ini
    assert "MAX_FORWARD_VELOCITY = 24000" in ini
    assert "setp J0_switch.home-pos -1" in first.hal_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_z_moves_up_before_every_tool_change(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Sonst griffe der Bediener zwischen Werkzeug und Werkstück (ADR-0027)."""
    generated = _generate(repository_root, tmp_path, controller)
    ini = ConfigParser(strict=False, interpolation=None)
    ini.read(generated.ini_path, encoding="utf-8")

    assert ini.getint("EMCIO", "TOOL_CHANGE_QUILL_UP") == 1
    assert "TOOL_CHANGE_POSITION" not in ini["EMCIO"]
    assert "TOOL_CHANGE_AT_G30" not in ini["EMCIO"]
    assert "TOOL_CHANGE_WITH_SPINDLE_ON" not in ini["EMCIO"]


def test_ini_carries_travel_and_homing_direction_of_every_axis(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Softwaregrenzen und Suchrichtung gelten in LinuxCNC genau wie im Profil."""
    profile = load_profile(repository_root / "profiles" / "sim.toml")
    generated = generate_machine_configuration(profile, tmp_path)
    ini = ConfigParser(strict=False, interpolation=None)
    ini.read(generated.ini_path, encoding="utf-8")

    for index, name in enumerate(("x", "y", "z")):
        axis = profile.axes[name]
        for section in (f"AXIS_{name.upper()}", f"JOINT_{index}"):
            # Mit etwas Luft, sonst scheiterte G53 G0 Z0 an der Rundung (B-76).
            assert ini.getfloat(section, "MIN_LIMIT") == axis.travel_min_mm - LIMIT_MARGIN_MM
            assert ini.getfloat(section, "MAX_LIMIT") == axis.travel_max_mm + LIMIT_MARGIN_MM
            assert 1e-9 < LIMIT_MARGIN_MM <= 0.001
        search_velocity = ini.getfloat(f"JOINT_{index}", "HOME_SEARCH_VEL")
        assert isinstance(axis.homing, SwitchHoming)
        expected = axis.homing.velocity_mm_min / 60.0
        assert search_velocity == pytest.approx(
            -expected if axis.homing.direction == "minus" else expected
        )


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_linuxcnc_has_room_for_thousands_of_messages(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Sonst wartet LinuxCNC auf den Leser und der Leser auf LinuxCNC."""
    generated = _generate(repository_root, tmp_path, controller)
    ini = ConfigParser(strict=False, interpolation=None)
    ini.read(generated.ini_path, encoding="utf-8")

    buffers = (generated.runtime_directory / ini.get("EMC", "NML_FILE")).read_text("ascii")

    (errors,) = [line.split() for line in buffers.splitlines() if line.startswith("B emcError")]
    # Eine Meldung braucht rund 300 Byte. In einem Zug liest LinuxCNC höchstens 1000 Zeilen.
    assert int(errors[4]) >= 3 * 1000 * 300
    # Unter dem üblichen Schlüssel kann ein alter, kleiner Puffer liegen.
    assert errors[9] != "1003"


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_ini_is_as_complete_as_the_template_of_linuxcnc(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """Ein fehlender Eintrag ließ LinuxCNC starten, aber nie aus dem Not-Aus kommen (B-23)."""
    ini = ConfigParser(strict=False, interpolation=None)
    ini.read(_generate(repository_root, tmp_path, controller).ini_path, encoding="utf-8")

    missing = [
        f"[{section}]{key}"
        for section, keys in _REFERENCE_INI.items()
        for key in keys
        if not ini.has_option(section, key)
    ]

    assert missing == []
    assert ini.get("EMCIO", "EMCIO") == "io"


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_ini_starts_the_machine_process_and_keeps_offsets_between_runs(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """Das DISPLAY-Programm gehört zum Laufordner, die Nullpunkte überdauern ihn."""
    ini = ConfigParser(strict=False, interpolation=None)
    ini.read(_generate(repository_root, tmp_path, controller).ini_path, encoding="utf-8")

    assert ini.get("DISPLAY", "DISPLAY") == "./machine-process"
    assert ini.get("RS274NGC", "PARAMETER_FILE") == "parameters/xoriancnc.var"
    # SAFETY: So oft fragt LinuxCNC die Not-Aus-Kette ab. milltask wartet dabei mehrmals auf io,
    # mit den üblichen 0,1 s fehlte so lange auch das Lebenszeichen.
    assert ini.getfloat("EMCIO", "CYCLE_TIME") == 0.010


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_every_configuration_contains_the_same_release_chain(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Ohne Lebenszeichen bremst der Echtzeitteil und nimmt dann die Freigabe weg."""
    hal = _generate(repository_root, tmp_path, controller).hal_path.read_text(encoding="utf-8")
    lines = hal.splitlines()

    # Im Simulator gibt es einen Taster, dort liegt vor jog-stop noch ein Glied (ADR-0031).
    jog_stop = "xorian-jog-stop.in-00" if controller == "sim" else "motion.jog-stop"
    for line in (
        "setp xorian-pulse.width 0.15",
        # Aus voller Fahrt steht X nach 2 x 50 / 300 s, das kommt zu den 0,15 s dazu.
        "setp watchdog.timeout-0 0.483",
        "net xorian-heartbeat => watchdog.input-0 xorian-pulse.in xorian-echo.in-00",
        "net xorian-heartbeat-echo xorian-echo.and",
        # Die ersten beiden halten nur Programme an, einen Jog hält erst jog-stop an.
        f"net xorian-brake xorian-pulse.out-not => motion.feed-inhibit motion.feed-hold {jog_stop}",
        "net xorian-arm => watchdog.enable-in xorian-gate.in-00",
        "net xorian-watchdog-ok watchdog.ok-out => xorian-gate.in-01",
        "net xorian-release xorian-gate.and => motion.enable xorian-spindle.in-00",
        # Nach einem Abbruch nennt LinuxCNC noch eine Drehzahl, aber „on“ bleibt aus.
        "net xorian-spindle-on spindle.0.on => xorian-spindle.in-02",
        "net xorian-spindle-enable xorian-spindle.and",
    ):
        assert lines.count(line) == 1, line
    functions = ("xorian-pulse", "watchdog.process", "xorian-gate", "xorian-spindle", "xorian-echo")
    for function in functions:
        assert f"addf {function} servo-thread" in lines


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_no_axis_keeps_its_reference_without_power(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Entscheidung E8. Stromlos kann eine Achse absinken, ohne dass es jemand merkt."""
    ini = ConfigParser(strict=False, interpolation=None)
    ini.read(_generate(repository_root, tmp_path, controller).ini_path, encoding="utf-8")

    assert [ini.get(f"JOINT_{index}", "VOLATILE_HOME") for index in range(3)] == ["1"] * 3


def test_in_the_simulator_a_spindle_at_rest_holds_back_nothing(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Geübt wird hier wie an der Maschine. Nach jedem Lauf fuhr die erste getippte Zeile
    mit G1 erst los, wenn niemand mehr damit rechnete (B-240)."""
    hal = Netlist(_generate(repository_root, tmp_path, "sim").hal_path)
    waits = []
    for is_on, has_its_speed in ((0, 0), (1, 0), (1, 1), (0, 0)):
        # Das zweite Signal gehört zu basic_sim.tcl.
        hal["spindle.0.on"], hal["spindle-at-speed"] = is_on, has_its_speed
        hal.run()
        waits.append(not hal["spindle.0.at-speed"])
    assert waits == [False, True, False, False]


def test_in_the_simulator_the_lock_sits_right_behind_linuxcnc(
    repository_root: Path, tmp_path: Path
) -> None:
    """Der dritte Platz ist der hinter ``motion-controller``. Weiter hinten hinkte Z einen Takt
    hinter X und Y her, und jede Rampe wäre eine Stufe."""
    profile = load_profile(repository_root / "profiles/sim.toml")
    hal = generate_machine_configuration(profile, tmp_path).hal_path.read_text(encoding="utf-8")
    assert "addf xorian-z-to-drive servo-thread 3\n" in hal


def test_each_kind_of_part_is_loaded_once_with_all_its_names() -> None:
    """Ein zweites ``loadrt`` derselben Art nimmt LinuxCNC nicht an."""
    lines = release_chain.part_lines({"sum2": ["a", "b"], "mux4": ["c"]}, {"sum2": ["d"]})
    assert lines == ["loadrt sum2 names=a,b,d", "loadrt mux4 names=c"]


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_only_the_machine_process_confirms_a_tool_change(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: basic_sim.tcl bestätigt jeden Wechsel selbst. Die Maschine führe einfach weiter."""
    hal = _generate(repository_root, tmp_path, controller).hal_path.read_text("utf-8").splitlines()

    confirmation = [line for line in hal if "iocontrol.0.tool-changed" in line]
    wired = "net xorian-tool-changed xorian-tool.out => iocontrol.0.tool-changed"
    freed = "unlinkp iocontrol.0.tool-changed"
    assert confirmation == ([freed, wired] if controller == "sim" else [wired])
    assert "net xorian-tool-number iocontrol.0.tool-prep-number" in hal


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_the_request_of_linuxcnc_clears_the_confirmation(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Sonst gälte eine Bestätigung auch für das nächste Werkzeug. Ob die Bausteine so
    wirken, prüft ``test_hal_models.py`` am echten Echtzeitteil."""
    hal = _generate(repository_root, tmp_path, controller).hal_path.read_text("utf-8").splitlines()

    (loaded,) = [line for line in hal if line.startswith("loadrt logic ")]
    names, kinds = (part.split("=")[1].split(",") for part in loaded.split()[2:])
    gates = dict(zip(names, kinds, strict=True))
    # Karte und Antriebe sind zwei weitere Bedingungen der Freigabe.
    assert gates["xorian-gate"] == ("0x102" if controller == "sim" else "0x104")
    # Die Spindel einer Karte braucht außerdem eine Drehzahl, die des Simulators eine Spindel ohne
    # Taster. An diesen Karten hängt keiner. Und im Probelauf dreht keine.
    assert gates["xorian-spindle"] == "0x105"
    assert gates["xorian-echo"] == "0x101"
    assert gates["xorian-no-tool-change"] == "0x801"
    for line in (
        "addf xorian-no-tool-change servo-thread",
        "addf xorian-tool servo-thread",
        "net xorian-tool-change iocontrol.0.tool-change => xorian-no-tool-change.in-00",
        "net xorian-tool-idle xorian-no-tool-change.nand => xorian-tool.reset",
        "setp xorian-tool.data true",
        "net xorian-tool-confirm => xorian-tool.clk",
    ):
        assert line in hal


@pytest.mark.parametrize("controller", CONTROLLERS)
def test_linuxcnc_listens_to_nobody_on_the_network(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Mit ``TCP=5005`` nähme es von jedem Kommandos an, ohne PIN und ohne Prüfung."""
    generated = _generate(repository_root, tmp_path, controller)
    buffers = generated.ini_path.with_name(BUFFER_FILE_NAME).read_text(encoding="utf-8")
    assert buffers.count("SHMEM localhost") == 5
    assert "TCP" not in buffers and "UDP" not in buffers


def test_the_simulator_shows_only_what_it_has(repository_root: Path, tmp_path: Path) -> None:
    """# SAFETY: Ein Endschalter, den es nicht gibt, ist nicht „frei“."""
    profile = load_profile(repository_root / "profiles/sim.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path)
    switches = {"x": False, "y": True, "z": False}
    status = {
        "machine": {"spindle": {"direction": "cw"}, "home_switches": switches},
        "release": {"granted": True, "card": None, "drives": None, "estop_chain": True},
        "inputs": {},
    }

    io, link = runtime._read_io(status), runtime._links("idle", status)

    assert (io["estop_feedback"], io["spindle_enable"]) == (True, True)
    # Die Referenzschalter des Simulators sind so echt wie die einer Karte.
    limits = io["limits"]
    assert isinstance(limits, dict)
    assert {axis: limits[axis]["home"] for axis in limits} == switches
    assert {limits[axis][end] for axis in limits for end in ("min", "max")} == {None}
    assert io["drive_faults"] == {"x": None, "y": None, "z": None}
    assert (io["spindle_fault"], io["spindle_at_speed"]) == (None, None)
    assert (link["linuxcnc"], link["linuxcnc_failure"]) == ("connected", None)
    assert link["hostmot2"] == "sim"
    assert io["terminals"] is None
    released = {**status, "release": {**status["release"], "granted": False}}
    assert runtime._read_io(released)["spindle_enable"] is False


@pytest.mark.parametrize(
    ("inputs", "tripped"),
    [
        ({"probe": True, "toolsetter": False}, (True, False)),
        ({"toolsetter": True}, (None, True)),
        (None, (None, None)),
    ],
)
def test_nobody_calls_a_probe_free_whose_signal_is_unknown(
    repository_root: Path,
    tmp_path: Path,
    inputs: dict[str, bool] | None,
    tripped: tuple[bool | None, bool | None],
) -> None:
    """# SAFETY: Solange die Steuerung nichts gemeldet hat, weiß niemand, ob er frei ist."""
    profile = load_profile(repository_root / "profiles/sim.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path)
    probing = {
        "running": "edge",
        "proven": ["toolsetter"],
        "jog_limit_mm_min": 120.0,
        "touching": "probe",
    }

    seen = runtime._read_probing(
        {"probing": probing}, None if inputs is None else {"inputs": inputs}
    )

    assert seen == {
        "running": "edge",
        "jog_limit_mm_min": 120.0,
        "touching": "probe",
        "probe": {"tool": 99, "tripped": tripped[0], "proven": False},
        "toolsetter": {"tripped": tripped[1], "proven": True},
    }


@pytest.mark.parametrize("board", mesa_profiles.BOARDS)
def test_a_card_shows_every_wired_input(tmp_path: Path, board: str) -> None:
    profile = mesa_profiles.load(tmp_path, board, axes__y__switches__max=None)
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path)
    status = {
        "machine": {
            "spindle": {"direction": "stopped"},
            "home_switches": {"x": True, "y": False, "z": False},
        },
        "release": {"granted": False, "card": True, "drives": False, "estop_chain": False},
        "inputs": {"x-min": True, "y-min": False, "y-fault": True, "at-speed": False},
    }

    io, link = runtime._read_io(status), runtime._links("off", status)

    limits = io["limits"]
    assert isinstance(limits, dict)
    assert limits["x"] == {"min": True, "max": None, "home": True}
    assert limits["y"] == {"min": False, "max": None, "home": False}
    assert io["drive_faults"] == {"x": None, "y": True, "z": None}
    assert (io["spindle_at_speed"], io["estop_feedback"]) == (False, False)
    assert io["warnings"] == [warning.message for warning in profile.warnings] != []
    assert link["hostmot2"] == "connected"
    assert runtime._links("failed", None)["hostmot2"] == "disconnected"


def test_every_terminal_says_whether_current_flows(tmp_path: Path) -> None:
    """Beim Öffner heißt „ausgelöst“, dass keiner fließt, beim Schließer umgekehrt (ADR-0042)."""
    opened = mesa_profiles.opened
    profile = mesa_profiles.load(
        tmp_path, axes__y__switches__max=opened(6), axes__x__switches__max=mesa_profiles.closed(1)
    )
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path)
    inputs = {name: False for name in ("x-min", "x-max", "x-home", "y-min", "y-max", "y-home")}
    status = {
        "machine": {
            "spindle": {"direction": "stopped"},
            "home_switches": {"x": False, "y": False, "z": False},
        },
        "release": {"granted": False, "card": True, "drives": False, "estop_chain": True},
        "inputs": {**inputs, "x-home": True, "y-max": True, "input-02": True, "input-20": False},
    }

    terminals = cast(list[dict[str, object]], runtime._read_io(status)["terminals"])

    def says(number: int) -> tuple[object, object, object]:
        found = terminals[number]
        return found["current"], found["uses"], found["normally_closed"]

    assert len(terminals) == profile.card.inputs == 32
    assert says(0) == (True, ["estop"], True)
    assert says(1) == (True, ["x-min", "x-max"], True)
    assert says(2) == (True, [], None), "Hier hängt etwas, das im Profil nicht steht."
    assert says(3) == (False, ["x-home"], True)
    assert says(6) == (True, ["y-max"], False)
    assert says(20) == (False, [], None)


@pytest.mark.parametrize(
    ("velocity", "acceleration", "seconds"),
    [(3000, 300, 0.483), (600, 300, 0.3), (6000, 200, 1.15), (6000, 20, 1.15)],
)
def test_a_heavy_machine_gets_more_time_to_brake(
    tmp_path: Path, velocity: int, acceleration: int, seconds: float
) -> None:
    """# SAFETY: Bisher blieben jeder 0,15 s, eine schwere verlor die Freigabe in voller Fahrt
    (B-94). Länger als 1 s fährt keine ohne Aufsicht weiter."""
    changes: dict[str, object] = {}
    for name in "xyz":
        changes[f"axes__{name}__max_velocity_mm_min"] = velocity
        changes[f"axes__{name}__max_accel_mm_s2"] = acceleration
    timing = release_timing(mesa_profiles.load(tmp_path, **changes))
    assert timing.release_ends_after == pytest.approx(seconds, abs=0.001)
    # SAFETY: Vorher darf der Service LinuxCNC nicht beenden, sonst stünden die Achsen ohne Rampe.
    assert timing.silent_after > timing.release_ends_after


def _generate(repository_root: Path, directory: Path, controller: str):  # type: ignore[no-untyped-def]
    if controller == "sim":
        profile = load_profile(repository_root / "profiles" / "sim.toml")
    else:
        profile = mesa_profiles.load(directory, controller)
    return generate_machine_configuration(profile, directory)
