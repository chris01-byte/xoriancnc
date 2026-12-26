"""install.sh, update.sh und build.sh laufen wirklich, auf einem Rechner aus Attrappen."""

from __future__ import annotations

import fcntl
import os
import shutil
import signal
import stat
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from tests.computer import Computer, Disturbance, Service


@pytest.fixture
def computer(tmp_path: Path, repository_root: Path) -> Computer:
    """Ein Rechner, auf dem noch nichts eingerichtet ist."""
    return Computer.assemble(tmp_path / "computer", repository_root)


def _installed(computer: Computer) -> Computer:
    """Richte die jetzige Fassung ein und veröffentliche danach eine neuere."""
    result = computer.run("install.sh")
    assert result.returncode == 0, result.stderr
    computer.zero_point = "1"
    computer.publish("newer")
    return computer


def _from_before(computer: Computer) -> Computer:
    """Ein Rechner mit einer Installation von vor LP-8, auf dem ``git pull`` schon lief."""
    computer.has_installation_from_before()
    computer.zero_point = "1"
    return computer


def _left_over(computer: Computer) -> list[str]:
    places = (computer.program, computer.program / "ui", computer.data)
    places += (computer.folder / "etc/systemd/system",)
    names = [path.name for place in places for path in place.iterdir()]
    return sorted(name for name in names if name.endswith((".new", ".old", ".committed")))


def test_the_first_installation_brings_up_service_and_window(computer: Computer) -> None:
    result = computer.run("install.sh")

    assert result.returncode == 0, result.stderr
    assert computer.service == Service("new", "new", computer.data)
    assert computer.has_window
    assert _left_over(computer) == []
    computer.switch_on()
    assert computer.service == Service("new", "new", computer.data)
    assert computer.has_window


def test_an_update_changes_program_and_page_together(computer: Computer) -> None:
    """Blieb die Oberfläche von gestern, verstand sie den Service nicht mehr."""
    _installed(computer)

    result = computer.run("update.sh")

    assert result.returncode == 0, result.stderr
    assert computer.service == Service("newer", "newer", computer.data)
    assert computer.has_window
    assert computer.zero_point == "1"
    assert _left_over(computer) == []


def test_the_new_version_starts_from_its_final_place(computer: Computer) -> None:
    """In den Startzeilen steht beim Bauen noch der Ordner daneben. Den gibt es danach nicht."""
    assert computer.run("install.sh").returncode == 0
    place = computer.program / ".venv"
    assert (place / "bin/xoriand").read_text("utf-8") == f"#!{place}/bin/python\n"
    assert (place / "pyvenv.cfg").read_text("utf-8") == f"command = {place}\n"


def test_everybody_can_read_what_a_strict_umask_hid(computer: Computer) -> None:
    """Mit ``umask 077`` geklont, hieß es, die Fassung könne mit diesem Profil nicht starten."""
    (computer.program / ".git/config").write_text("token", encoding="utf-8")
    for path in (computer.program, *computer.program.rglob("*")):
        path.chmod(stat.S_IMODE(path.stat().st_mode) & 0o700)

    assert computer.run("install.sh").returncode == 0

    script = computer.program / "deploy/kiosk-session.sh"
    assert stat.S_IMODE(computer.program.stat().st_mode) == 0o755
    assert stat.S_IMODE(script.stat().st_mode) == 0o755
    # In .git kann ein Zugangswort stehen.
    assert stat.S_IMODE((computer.program / ".git/config").stat().st_mode) & 0o077 == 0


def test_an_old_installation_moves_with_its_data(computer: Computer) -> None:
    _from_before(computer)

    result = computer.run("install.sh")

    assert result.returncode == 0, result.stderr
    assert computer.service == Service("new", "new", computer.data)
    assert computer.zero_point == "1"
    assert (computer.old_home / ".xoriancnc/zero").exists()
    # Der Probelauf galt den Daten von damals und nicht dem leeren neuen Ordner.
    (check,) = [step for step in computer.steps if step.startswith("check ")]
    assert check.startswith(f"check {computer.old_home} ")


@pytest.mark.parametrize(
    ("script", "begin"), [("install.sh", _from_before), ("update.sh", _installed)]
)
@pytest.mark.parametrize("later", [False, True], ids=["from the start", "while building"])
@pytest.mark.parametrize(
    ("activity", "spindle_turns", "said"),
    [("program", False, "beschäftigt (program)"), ("idle", True, "Die Spindel dreht sich")],
    ids=["a program", "the spindle"],
)
def test_a_machine_at_work_keeps_its_service(
    computer: Computer,
    script: str,
    begin: Callable[[Computer], Computer],
    later: bool,
    activity: str,
    spindle_turns: bool,
    said: str,
) -> None:
    """# SAFETY: Das Bauen dauert Minuten. Mitten darin fuhr eine Achse los, und am Ende startete
    der Dienst neu."""
    before = begin(computer).service
    computer.says(activity, spindle_turns=spindle_turns, later=later)

    result = computer.run(script)

    assert result.returncode != 0
    assert said in result.stderr
    assert computer.service == before
    assert not [step for step in computer.steps if "systemctl stop" in step]


@pytest.mark.parametrize(
    ("script", "begin"), [("install.sh", _from_before), ("update.sh", _installed)]
)
def test_the_last_question_comes_right_before_the_end_of_the_service(
    computer: Computer, script: str, begin: Callable[[Computer], Computer]
) -> None:
    """# SAFETY: Bis dahin kann jemand etwas starten und findet „Stopp“ am Bildschirm."""
    begin(computer)
    assert computer.run(script).returncode == 0
    steps = [step for step in computer.steps if not step.startswith("python3")]
    end = steps.index("systemctl stop xoriand.service")
    assert steps[end - 1].startswith("curl")


@pytest.mark.parametrize("was_stopped", [False, True], ids=["running", "stopped by hand"])
@pytest.mark.parametrize(
    ("script", "begin", "pattern"),
    [
        ("update.sh", _installed, "git *pull*"),
        ("update.sh", _installed, "npm *"),
        ("update.sh", _installed, "check"),
        ("install.sh", _from_before, "npm *"),
        ("install.sh", _from_before, "check"),
        ("install.sh", _from_before, "python3 *configure-gdm-autologin.py*"),
        ("install.sh", _from_before, "cp -a *"),
        ("install.sh", _from_before, "mv *xoriand.service.new *"),
    ],
)
def test_after_a_failure_the_machine_has_its_service(
    computer: Computer,
    script: str,
    begin: Callable[[Computer], Computer],
    pattern: str,
    was_stopped: bool,
) -> None:
    """Auch dann, wenn jemand ihn dafür angehalten hat, so wie das Skript es verlangt."""
    before = begin(computer).service
    assert before is not None
    if was_stopped:
        computer.systemctl("stop", "xorian-kiosk.service", "xoriand.service")
    if pattern == "check":
        computer.does_not_fit()
    else:
        computer.fails(pattern)

    result = computer.run(script)

    assert result.returncode != 0
    assert computer.service is not None
    assert computer.service.program == computer.service.interface
    assert (computer.service.home, computer.zero_point) == (before.home, "1")
    assert computer.has_window


@pytest.mark.parametrize("kind", ["power failure", "Ctrl+C", "failure"])
@pytest.mark.parametrize(
    ("script", "begin"),
    [("install.sh", _from_before), ("update.sh", _installed)],
    ids=["installation over an old one", "update"],
)
def test_no_disturbance_costs_the_machine_its_service_or_its_data(
    computer: Computer, script: str, begin: Callable[[Computer], Computer], kind: Disturbance
) -> None:
    """# SAFETY: Kommt irgendwo etwas dazwischen, hat die Maschine danach ihren Bildschirm.

    Und nie springen ihre Daten zurück: Nach einem gescheiterten Umzug arbeitete der alte Dienst
    weiter, und der nächste Versuch nahm die Kopie von davor.
    """
    begin(computer)

    def copy(number: int) -> Computer:
        return computer.copy(computer.folder.with_name(f"another-{number}"))

    trial = copy(0)
    assert trial.run(script).returncode == 0
    end = trial.steps.index("systemctl stop xoriand.service")
    changes = ("cp", "mv", "rm", "touch", "systemctl")
    numbers = [
        number
        for number, step in enumerate(trial.steps, 1)
        if number > end and step.partition(" ")[0] in changes
    ]
    assert len(numbers) > 10

    def disturbed(number: int) -> str | None:
        victim = copy(number)
        victim.disturb(number, kind)
        result = victim.run(script)
        step = victim.steps[number - 1]
        # Manches darf scheitern. Aber wem der Strom ausfällt, der endet auch.
        ends = {"power failure": -signal.SIGKILL, "Ctrl+C": -signal.SIGINT}
        assert result.returncode == ends.get(kind, result.returncode), step
        if kind == "power failure":
            victim.switch_on()
        victim.disturb(0, None)
        service = victim.service
        if service is None or service.program != service.interface or not victim.has_window:
            return f"{step}: {service}, window {victim.has_window}\n{result.stderr}"
        if victim.zero_point != "1":
            return f"{step}: Der Nullpunkt ist {victim.zero_point}."
        victim.zero_point = "2"
        again = victim.run(script)
        if again.returncode != 0 or victim.zero_point != "2" or _left_over(victim):
            return f"{step}: Danach {victim.zero_point}, {_left_over(victim)}\n{again.stderr}"
        shutil.rmtree(victim.folder)
        return None

    with ThreadPoolExecutor(4) as pool:
        faults = [fault for fault in pool.map(disturbed, numbers) if fault]
    assert not faults, "\n".join(faults)


def test_a_stopped_service_stays_stopped(computer: Computer) -> None:
    """Startet das Fenster neu, brachte es sonst den Dienst mit, mitten in einem Update."""
    _installed(computer)
    computer.systemctl("stop", "xoriand.service")
    computer.systemctl("restart", "xorian-kiosk.service")
    assert computer.has_window
    assert computer.service is None


@pytest.mark.parametrize("script", ["install.sh", "update.sh"])
def test_two_at_once_do_not_build_into_the_same_folder(computer: Computer, script: str) -> None:
    before = _installed(computer).service
    descriptor = os.open(computer.program, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        result = computer.run(script)
    finally:
        os.close(descriptor)
    assert result.returncode != 0
    assert "Es läuft schon" in result.stderr
    assert computer.service == before
    assert not [step for step in computer.steps if step.startswith("npm")]
