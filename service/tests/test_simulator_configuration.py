"""Tests für die deterministische Simulator-Konfigurationsgenerierung."""

from __future__ import annotations

import re
from configparser import ConfigParser
from pathlib import Path

import pytest

from config.profile import load_profile
from core.configuration import (
    BUFFER_FILE_NAME,
    LIMIT_MARGIN_MM,
    generate_mesa_configuration,
    generate_simulator_configuration,
)
from core.simulator import SimulatorRuntime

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

    first = generate_simulator_configuration(profile, tmp_path / "first")
    second = generate_simulator_configuration(profile, tmp_path / "second")

    assert first.ini_path.read_bytes() == second.ini_path.read_bytes()
    assert first.hal_path.read_bytes() == second.hal_path.read_bytes()
    assert first.tool_table_path.read_bytes() == second.tool_table_path.read_bytes()
    ini = first.ini_path.read_text(encoding="utf-8")
    assert "HALFILE = LIB:basic_sim.tcl -no_use_hal_manualtoolchange" in ini
    assert "MAX_FORWARD_VELOCITY = 24000" in ini
    assert "setp J0_switch.home-pos -1" in first.hal_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("controller", ["sim", "mesa"])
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
    generated = generate_simulator_configuration(profile, tmp_path)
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
        expected = axis.homing.velocity_mm_min / 60.0
        assert search_velocity == pytest.approx(
            -expected if axis.homing.direction == "minus" else expected
        )


@pytest.mark.parametrize("controller", ["sim", "mesa"])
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


@pytest.mark.parametrize("controller", ["sim", "mesa"])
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


@pytest.mark.parametrize("controller", ["sim", "mesa"])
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


@pytest.mark.parametrize("controller", ["sim", "mesa"])
def test_both_generators_contain_the_same_release_chain(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Ohne Lebenszeichen bremst der Echtzeitteil und nimmt dann die Freigabe weg."""
    hal = _generate(repository_root, tmp_path, controller).hal_path.read_text(encoding="utf-8")
    lines = hal.splitlines()

    for line in (
        "setp xorian-pulse.width 0.15",
        "setp watchdog.timeout-0 0.3",
        "net xorian-heartbeat => watchdog.input-0 xorian-pulse.in xorian-echo.in-00",
        "net xorian-heartbeat-echo xorian-echo.and",
        # feed-inhibit hält nur Programme an, einen Jog hält erst jog-stop an.
        "net xorian-brake xorian-pulse.out-not => motion.feed-inhibit motion.jog-stop",
        "net xorian-arm => watchdog.enable-in xorian-gate.in-00",
        "net xorian-watchdog-ok watchdog.ok-out => xorian-gate.in-01",
        "net xorian-release xorian-gate.and => motion.enable xorian-spindle.in-00",
        "net xorian-spindle-command spindle.0.on => xorian-spindle.in-02",
        "net xorian-spindle-enable xorian-spindle.and",
    ):
        assert lines.count(line) == 1, line
    functions = ("xorian-pulse", "watchdog.process", "xorian-gate", "xorian-spindle", "xorian-echo")
    for function in functions:
        assert f"addf {function} servo-thread" in lines


def test_mesa_outputs_follow_the_release_chain_in_the_same_cycle(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Die Karte bekommt das Ergebnis der Kette, nie den rohen Spindelbefehl."""
    hal = _generate(repository_root, tmp_path, "mesa").hal_path.read_text(encoding="utf-8")
    lines = hal.splitlines()

    assert (
        "net xorian-spindle-enable => hm2_7i95.0.pwmgen.00.enable hm2_7i95.0.gpio.021.out" in lines
    )
    assert [line for line in lines if "spindle.0.on" in line] == [
        "net xorian-spindle-command spindle.0.on => xorian-spindle.in-02"
    ]
    write = lines.index("addf hm2_7i95.0.write servo-thread")
    for function in ("xorian-pulse", "watchdog.process", "xorian-gate", "xorian-spindle"):
        assert lines.index(f"addf {function} servo-thread") < write


def test_generates_deterministic_mesa_hal_with_limits_and_estop(
    repository_root: Path,
    tmp_path: Path,
) -> None:
    profile = load_profile(repository_root / "service/tests/fixtures/mesa-7i95.toml")
    own = ["# verified custom machine addition"]
    first = generate_mesa_configuration(profile, tmp_path / "first", custom_hal=own)
    second = generate_mesa_configuration(profile, tmp_path / "second", custom_hal=own)

    assert first.ini_path.read_bytes() == second.ini_path.read_bytes()
    assert first.hal_path.read_bytes() == second.hal_path.read_bytes()
    hal = first.hal_path.read_text(encoding="utf-8")
    assert (
        'loadrt hm2_eth board_ip=192.168.1.121 config="num_stepgens=3 num_encoders=0 num_pwmgens=1"'
        in hal
    )
    # SAFETY: Am falschen Eingang sähe LinuxCNC den Referenzschalter nie.
    for joint, (axis, gpio, suffix) in enumerate(
        (("x", 10, "in"), ("y", 13, "in[-_]not"), ("z", 16, "in"))
    ):
        for offset, (switch, pin) in enumerate(
            (("min", "neg-lim-sw-in"), ("max", "pos-lim-sw-in"), ("home", "home-sw-in"))
        ):
            wiring = rf"net {axis}-{switch}-switch hm2_7i95\.0\.gpio\.0{gpio + offset}\.{suffix}"
            assert re.search(rf"^{wiring} => joint\.{joint}\.{pin}$", hal, re.MULTILINE)
    # Der Treiber nennt den Pin in_not. Der Generator schreibt noch in-not (B-26, LP-9),
    # deshalb lässt der Test beide Schreibweisen zu, aber keinen nicht invertierten Eingang.
    assert re.search(
        r"net estop-feedback hm2_7i95\.0\.gpio\.020\.in[-_]not => iocontrol\.0\.emc-enable-in", hal
    )
    assert "setp hm2_7i95.0.gpio.000.is_output true" in hal
    assert "setp hm2_7i95.0.gpio.000.out.is_output" not in hal
    assert hal.rstrip().endswith("# verified custom machine addition")
    assert first.warnings == ()


def test_mesa_generator_warns_when_no_limits_are_configured(
    repository_root: Path,
    tmp_path: Path,
) -> None:
    source = (repository_root / "service/tests/fixtures/mesa-7i95.toml").read_text(encoding="utf-8")
    no_limits = tmp_path / "no-limits.toml"
    stripped: list[str] = []
    in_limit_table = False
    for line in source.splitlines():
        if line.startswith("[axes.") and ".limits." in line:
            in_limit_table = True
            continue
        if in_limit_table and line.startswith("["):
            in_limit_table = False
        if not in_limit_table:
            stripped.append(line)
    no_limits.write_text("\n".join(stripped) + "\n", encoding="utf-8")
    # Empty limit tables are valid and intentionally trigger a visible warning.
    profile = load_profile(no_limits)
    generated = generate_mesa_configuration(profile, tmp_path / "output")

    assert generated.warnings == (
        "Kein Referenzschalter im Profil: X, Y, Z. Ohne ihn gibt es keine Referenzfahrt.",
        "Kein Endschalter im Profil, Richtung minus: X, Y, Z.",
        "Kein Endschalter im Profil, Richtung plus: X, Y, Z.",
    )
    assert "# WARNING: Kein Referenzschalter" in generated.hal_path.read_text(encoding="utf-8")


def test_mesa_generator_wires_a_profiled_probe_input(repository_root: Path, tmp_path: Path) -> None:
    """Ein Mesa-Taster bleibt ein Eingang und wird nur mit motion.probe-input verbunden."""
    source = (repository_root / "service/tests/fixtures/mesa-7i95.toml").read_text(encoding="utf-8")
    probe_profile = tmp_path / "mesa-probe.toml"
    probe_profile.write_text(
        source
        + """
[probe]
tip_diameter_mm = 4.0
fast_feed_mm_min = 120.0
fine_feed_mm_min = 30.0
max_search_distance_mm = 50.0
retract_distance_mm = 2.0

[probe.input]
gpio = 30
invert = false
""",
        encoding="utf-8",
    )

    generated = generate_mesa_configuration(load_profile(probe_profile), tmp_path / "output")

    assert (
        "net probe-input hm2_7i95.0.gpio.030.in => motion.probe-input"
        in generated.hal_path.read_text(encoding="utf-8")
    )


@pytest.mark.parametrize("controller", ["sim", "mesa"])
def test_no_axis_keeps_its_reference_without_power(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Entscheidung E8. Stromlos kann eine Achse absinken, ohne dass es jemand merkt."""
    ini = ConfigParser(strict=False, interpolation=None)
    ini.read(_generate(repository_root, tmp_path, controller).ini_path, encoding="utf-8")

    assert [ini.get(f"JOINT_{index}", "VOLATILE_HOME") for index in range(3)] == ["1"] * 3


@pytest.mark.parametrize("controller", ["sim", "mesa"])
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


@pytest.mark.parametrize("controller", ["sim", "mesa"])
def test_the_request_of_linuxcnc_clears_the_confirmation(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Sonst gälte eine Bestätigung auch für das nächste Werkzeug. Ob die Bausteine so
    wirken, prüft ``test_hal_models.py`` am echten Echtzeitteil."""
    hal = _generate(repository_root, tmp_path, controller).hal_path.read_text("utf-8").splitlines()

    assert (
        "loadrt logic names=xorian-gate,xorian-spindle,xorian-echo,xorian-no-tool-change "
        "personality=0x102,0x103,0x101,0x801"
    ) in hal
    for line in (
        "addf xorian-no-tool-change servo-thread",
        "addf xorian-tool servo-thread",
        "net xorian-tool-change iocontrol.0.tool-change => xorian-no-tool-change.in-00",
        "net xorian-tool-idle xorian-no-tool-change.nand => xorian-tool.reset",
        "setp xorian-tool.data true",
        "net xorian-tool-confirm => xorian-tool.clk",
    ):
        assert line in hal


@pytest.mark.parametrize("controller", ["sim", "mesa"])
def test_linuxcnc_listens_to_nobody_on_the_network(
    repository_root: Path, tmp_path: Path, controller: str
) -> None:
    """# SAFETY: Mit ``TCP=5005`` nähme es von jedem Kommandos an, ohne PIN und ohne Prüfung."""
    generated = _generate(repository_root, tmp_path, controller)
    buffers = generated.ini_path.with_name(BUFFER_FILE_NAME).read_text(encoding="utf-8")
    assert buffers.count("SHMEM localhost") == 5
    assert "TCP" not in buffers and "UDP" not in buffers


def test_simulator_diagnostics_marks_io_as_simulation(
    repository_root: Path, tmp_path: Path
) -> None:
    profile = load_profile(repository_root / "profiles/sim.toml")
    runtime = SimulatorRuntime(profile, runtime_directory=tmp_path)

    switches = {"x": False, "y": True, "z": False}
    io = runtime._read_io(
        {"machine_state": "on", "spindle": {"direction": "cw"}, "home_switches": switches}
    )
    link = runtime._links("idle", connected=True, io_read=True)

    assert io["estop_feedback"] is True
    assert io["spindle_enable"] is True
    assert io["probe"] is False
    # Die Referenzschalter des Simulators sind so echt wie die einer Karte.
    limits = io["limits"]
    assert isinstance(limits, dict)
    assert {axis: limits[axis]["home"] for axis in limits} == switches
    assert link["linuxcnc"] == "connected"
    assert link["linuxcnc_failure"] is None
    assert link["hostmot2"] == "sim"


def _generate(repository_root: Path, directory: Path, controller: str):  # type: ignore[no-untyped-def]
    if controller == "sim":
        profile = load_profile(repository_root / "profiles" / "sim.toml")
        return generate_simulator_configuration(profile, directory)
    profile = load_profile(repository_root / "service/tests/fixtures/mesa-7i95.toml")
    return generate_mesa_configuration(profile, directory)
