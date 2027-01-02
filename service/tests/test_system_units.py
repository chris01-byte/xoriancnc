"""Die Dateien in ``deploy/system``, nach denen systemd, udev und apt sich richten (ADR-0033)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from core import sticks
from core.machine import starter
from xoriand import app
from xoriand.lifesign import HANGS_AFTER_SECONDS

REPOSITORY = Path(__file__).resolve().parents[2]
SYSTEM = REPOSITORY / "deploy" / "system"
UNITS = sorted(path.name for path in SYSTEM.iterdir() if path.suffix in {".service", ".socket"})
CURRENT = "/opt/xoriancnc/current/"
_OF_UBUNTU = {"dialout", "video", "render", "root"}

NO_MORE_RIGHTS = {
    *("NoNewPrivileges", "SystemCallFilter", "SystemCallArchitectures", "SystemCallLog"),
    *("RestrictAddressFamilies", "RestrictNamespaces", "RestrictRealtime", "RestrictSUIDSGID"),
    *("PrivateDevices", "ProtectKernelTunables", "ProtectKernelModules", "ProtectKernelLogs"),
    *("ProtectClock", "ProtectHostname", "MemoryDenyWriteExecute", "LockPersonality"),
    *("DynamicUser", "CapabilityBoundingSet", "PrivateUsers"),
}
"""Laut systemd.exec(5) schaltet jedes davon ``NoNewPrivileges`` mit ein."""


def settings_of(unit: str) -> dict[str, list[str]]:
    """Lies alle Angaben einer Unit, jede so oft, wie sie dasteht."""
    settings: dict[str, list[str]] = {}
    for line in (SYSTEM / unit).read_text("utf-8").splitlines():
        name, separator, value = line.partition("=")
        if separator and not line.startswith("#"):
            settings.setdefault(name, []).append(value)
    return settings


def accounts() -> set[str]:
    """Nenne alle Konten, die die Installation anlegt."""
    lines = (SYSTEM / "xoriancnc.sysusers").read_text("utf-8").splitlines()
    return {line.split()[1] for line in lines if line.startswith("u ")}


@pytest.mark.parametrize("unit", UNITS)
def test_a_unit_names_only_what_there_is(unit: str) -> None:
    text = (SYSTEM / unit).read_text("utf-8")
    for place in re.findall(rf"{re.escape(CURRENT)}([\w./@-]+)", text):
        if not place.startswith(".venv/"):
            assert (REPOSITORY / place).exists(), place
    settings = settings_of(unit)
    named = {
        name
        for key in ("User", "Group", "SupplementaryGroups", "SocketUser", "SocketGroup")
        for value in settings.get(key, [])
        for name in value.split()
    }
    assert named <= accounts() | _OF_UBUNTU
    for page in settings.get("Documentation", []):
        assert (REPOSITORY / page.partition("/blob/main/")[2]).is_file(), page


# ---- Der Service -------------------------------------------------------------------------------


def test_the_service_knows_the_name_of_its_unit() -> None:
    """Hieße sie anders, fragte die Maschine bei jedem Einschalten, welches Profil gilt. An einem
    echten systemd prüft das ``tools/check_service_unit.sh``."""
    assert app._OWN_UNIT in UNITS


def test_the_service_gets_no_rights_and_writes_only_its_own_data() -> None:
    """SAFETY: Er ist von außen zu erreichen. Wer ihn übernimmt, ändert sonst das Programm, das
    root beim nächsten Update startet."""
    unit = settings_of("xoriand.service")

    assert unit["NoNewPrivileges"] == ["yes"]
    assert unit["CapabilityBoundingSet"] == [""]
    assert unit["ProtectSystem"] == ["strict"]
    assert unit["ProtectHome"] == ["yes"]
    assert unit["ReadWritePaths"] == [f"-{sticks.STICKS}"]
    assert unit["StateDirectory"] == ["xoriancnc"]
    assert unit["Environment"] == ["HOME=/var/lib/xoriancnc PYTHONUNBUFFERED=1"]
    assert unit["UMask"] == ["0077"]


def test_systemd_ends_a_service_that_hangs() -> None:
    """SAFETY: Sonst fährt ein Programm weiter, und niemand hört mehr auf „Stopp“."""
    unit = settings_of("xoriand.service")
    # Beim Start gibt es noch kein Lebenszeichen. Danach verkürzt der Service die Frist selbst.
    assert int(unit["WatchdogSec"][0]) >= 6 * HANGS_AFTER_SECONDS
    # So lange darf er seinen Stand ins Journal schreiben. Danach endet er ohne Rückfrage.
    assert int(unit["TimeoutAbortSec"][0]) <= 5
    assert unit["Restart"] == ["on-failure"]


@pytest.mark.parametrize("unit", ["xoriand.service", "xorian-screen.service"])
def test_systemd_never_gives_up_the_screen(unit: str) -> None:
    """SAFETY: Nach fünf Versuchen blieb der Bildschirm schwarz, auch als die Platte wieder frei
    war."""
    settings = settings_of(unit)
    assert settings["StartLimitIntervalSec"] == ["0"]
    assert settings["Restart"][0] in {"on-failure", "always"}


@pytest.mark.parametrize("unit", ["xoriand.service", "xorian-machine@.service"])
def test_a_program_too_large_for_the_memory_does_not_end_the_machine(unit: str) -> None:
    """SAFETY: Trifft es die Vorschau, beendet systemd sonst den ganzen Dienst und LinuxCNC."""
    assert settings_of(unit)["OOMPolicy"] == ["continue"]


def test_service_and_window_mean_the_same_page() -> None:
    service, screen = settings_of("xoriand.service"), settings_of("xorian-screen.service")
    window = (REPOSITORY / "deploy/screen/window.py").read_text("utf-8")

    assert f'"/run/{service["RuntimeDirectory"][0]}/start.html"' in window
    (group,) = screen["Group"]
    assert f"--screen-group {group}" in service["ExecStart"][0]
    # SAFETY: Weitergeben kann der Service die Seite nur an eine Gruppe, zu der er selbst gehört.
    assert group in service["SupplementaryGroups"][0].split()
    # Durch den Ordner hindurch darf jeder, aber niemand sieht, was sonst darin liegt.
    assert service["RuntimeDirectoryMode"] == ["0711"]


@pytest.mark.parametrize(
    ("unit", "module"),
    [("xoriand.service", "xoriand"), ("xorian-machine@.service", "core.machine.starter")],
)
def test_the_program_knows_every_option_of_its_unit(unit: str, module: str) -> None:
    (command,) = settings_of(unit)["ExecStart"]
    assert f"-m {module} " in command
    shown = subprocess.run(
        [sys.executable, "-m", module, "--help"],
        env={**os.environ, "PYTHONPATH": str(REPOSITORY / "service/src")},
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    options = re.findall(r" (--[a-z-]+)", command)
    assert options
    for option in options:
        assert option in shown


# ---- LinuxCNC ----------------------------------------------------------------------------------


def test_the_realtime_part_keeps_its_rights() -> None:
    """SAFETY: rtapi_app ist ein Setuid-Programm. Ohne Systemrechte liefe LinuxCNC ohne Echtzeit."""
    assert not NO_MORE_RIGHTS & set(settings_of("xorian-machine@.service"))


def test_systemd_never_kills_the_realtime_part_with_the_service() -> None:
    """SAFETY: Mit ``KillMode=mixed`` tötet systemd sofort alles. Am echten LinuxCNC endete die
    Achse dann ohne Rampe, und Freigabe und Spindelausgang blieben im HAL auf „an“ stehen."""
    assert settings_of("xorian-machine@.service")["KillMode"] == ["process"]


@pytest.mark.parametrize("unit", ["xoriand.service", "xorian-machine@.service"])
def test_linuxcnc_has_the_time_it_needs_to_end(unit: str) -> None:
    """SAFETY: Eine schwere Maschine bremst allein vier Sekunden."""
    assert int(settings_of(unit)["TimeoutStopSec"][0]) >= starter.LONGEST_END_SECONDS + 10


def test_only_the_service_reaches_the_starter() -> None:
    """SAFETY: Wer dort anklopft, startet den Echtzeitteil."""
    socket, service = settings_of("xorian-machine.socket"), settings_of("xoriand.service")
    machine = settings_of("xorian-machine@.service")

    (place,) = socket["ListenSequentialPacket"]
    assert f"--starter-socket {place}" in service["ExecStart"][0]
    assert socket["SocketGroup"] == service["Group"]
    assert socket["SocketMode"] == ["0660"]
    assert socket["Accept"] == ["yes"]
    assert socket["MaxConnections"] == ["1"]
    assert machine["StandardInput"] == ["socket"]
    assert "xorian-machine.socket" in service["Requires"][0]


def test_linuxcnc_and_the_service_cannot_change_each_other() -> None:
    """SAFETY: Der Service liest nur, was LinuxCNC ablegt, und umgekehrt sieht es nichts von ihm."""
    machine, service = settings_of("xorian-machine@.service"), settings_of("xoriand.service")

    assert machine["User"] != service["User"]
    assert machine["Group"][0] in service["SupplementaryGroups"][0].split()
    assert machine["UMask"] == ["0027"]
    assert machine["StateDirectoryMode"] == machine["RuntimeDirectoryMode"] == ["0750"]
    assert not {"xorian", "xorian-screen"} & set(machine["SupplementaryGroups"][0].split())
    # Beim Herunterfahren endet zuerst der Service. Dann hält er die Maschine selbst an.
    assert "xoriand.service" in machine["Before"][0]


# ---- Der Bildschirm ----------------------------------------------------------------------------


def test_the_window_comes_back_at_once() -> None:
    """SAFETY: Ohne Fenster gibt es an der Maschine kein „Stopp“."""
    unit = settings_of("xorian-screen.service")

    assert unit["Restart"] == ["always"]
    assert unit["RestartSec"] == ["200ms"]
    assert int(unit["WatchdogSec"][0]) <= 20
    assert int(unit["TimeoutStopSec"][0]) <= 5
    assert "xoriand.service" not in " ".join(unit.get("Requires", []) + unit["After"])


def test_the_window_gets_no_rights() -> None:
    unit = settings_of("xorian-screen.service")

    assert unit["NoNewPrivileges"] == ["yes"]
    assert unit["ProtectSystem"] == ["strict"]
    assert unit["User"] == ["xorian-screen"]
    assert not {"xorian", "xorian-machine"} & set(unit["SupplementaryGroups"][0].split())


# ---- Nach einem Stromausfall, USB, Pakete --------------------------------------------------------


def test_the_way_back_comes_before_everything_else() -> None:
    """SAFETY: Was beim Stromausfall noch auf Probe lief, startet nie von selbst."""
    unit = settings_of("xorian-way-back.service")

    assert {"xorian-machine.socket", "xoriand.service", "xorian-screen.service"} <= set(
        unit["Before"][0].split()
    )
    # Mit dem Werkzeug der alten Version: Von dem ist bekannt, dass es geht.
    assert unit["ExecStart"] == [
        "/usr/bin/python3 /opt/xoriancnc/way-back/deploy/xoriancnc go-back"
    ]
    assert unit["ConditionPathIsSymbolicLink"] == ["/opt/xoriancnc/way-back"]
    for other in ("xoriand.service", "xorian-screen.service"):
        assert "xorian-way-back.service" in " ".join(settings_of(other)["After"])


def test_no_update_of_ubuntu_restarts_a_unit() -> None:
    """SAFETY: needrestart beendet sonst mitten im Programm den Service, und mit ihm LinuxCNC."""
    text = (SYSTEM / "xoriancnc.needrestart").read_text("utf-8")
    patterns = re.findall(r"qr\((\^\w+)\)\} = 0;", text)
    for unit in [*UNITS, "seatd.service"]:
        assert any(re.match(pattern, unit) for pattern in patterns), unit
    apt = (SYSTEM / "xoriancnc.apt").read_text("utf-8")
    assert 'APT::Periodic::Unattended-Upgrade "0";' in apt.splitlines()


@pytest.fixture
def stick(tmp_path: Path) -> Path:
    """Ersetzt alles, was das Skript am echten Rechner täte, und schreibt es auf."""
    for name, does in {
        "lsblk": '[ "$3" = LABEL ] && echo "MEIN STICK" || echo "${KIND:-vfat}"',
        "mount": 'echo "mount $*" >> "$LOG"; [ "${FAILS:-}" = all ] && exit 1\n'
        'case "$2" in *,ro) exit 0;; esac; [ -z "${FAILS:-}" ]',
        "umount": 'echo "umount $*" >> "$LOG"',
        "id": 'echo "7$1"',
    }.items():
        file = tmp_path / "bin" / name
        file.parent.mkdir(exist_ok=True)
        file.write_text(f"#!/bin/sh\n{does}\n", encoding="utf-8")
        file.chmod(0o755)
    return tmp_path


def _plug(stick: Path, action: str, **environment: str) -> tuple[int, list[str]]:
    log = stick / "log"
    log.write_text("", encoding="utf-8")
    result = subprocess.run(
        ["sh", str(SYSTEM / "usb-stick.sh"), action, "sda1"],
        env={
            "PATH": f"{stick / 'bin'}:{os.environ['PATH']}",
            "XORIAN_USB_FOLDER": str(stick / "usb"),
            "LOG": str(log),
            **environment,
        },
        check=False,
    )
    return result.returncode, log.read_text("utf-8").splitlines()


def test_nothing_on_a_stick_is_ever_run(stick: Path) -> None:
    """SAFETY: Auf einem Stick kann alles liegen."""
    for kind in ("vfat", "ext4"):
        code, (line,) = _plug(stick, "add", KIND=kind)
        assert code == 0
        assert line.startswith("mount -o nosuid,nodev,noexec,")
        assert ("uid=7-u" in line) == (kind == "vfat"), line
        assert (stick / "usb/sda1.label").read_text("utf-8") == "MEIN STICK\n"
        _plug(stick, "remove")
        assert list((stick / "usb").iterdir()) == []


def test_a_write_protected_stick_can_still_be_read(stick: Path) -> None:
    code, lines = _plug(stick, "add", FAILS="writing")
    assert code == 0
    assert [",ro " in line for line in lines] == [False, True]


def test_a_stick_that_cannot_be_used_leaves_nothing_behind(stick: Path) -> None:
    code, _ = _plug(stick, "add", FAILS="all")
    assert code == 1
    assert list((stick / "usb").iterdir()) == []


def test_the_release_for_the_network_needs_no_foreign_package() -> None:
    """SAFETY: Das Werkzeug läuft als root. Pakete aus dem Netz sollen dabei nichts ausführen."""
    for tool in ("configure-lan-access.py", "xoriancnc"):
        result = subprocess.run(
            [sys.executable, "-I", "-S", f"deploy/{tool}", "--help"],
            cwd=REPOSITORY,
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
