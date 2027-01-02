"""Installation, Update und Rückweg (ADR-0033), auch bei einem Stromausfall an jeder Stelle."""

from __future__ import annotations

import io
import math
import tarfile
from collections.abc import Callable
from contextlib import suppress
from dataclasses import replace
from pathlib import Path

import pytest
from installer.computer import Failure
from installer.host import SCREEN, SERVICE, SOCKET, UNITS
from installer.releases import CURRENT, PROGRAM, Releases
from installer.updates import DATA, Updates

from tests.fake_computer import (
    CLONE,
    OPERATED,
    SYSTEM,
    URL,
    FakeComputer,
    PowerFailure,
    Version,
    backups_on,
)

OLD = Version("0.15.0", "a" * 40)
NEW = Version("0.16.0", "b" * 40)
NEWER = Version("0.17.0", "c" * 40)
OTHER_DATA = replace(NEW, data_format=2)
TOLD = f"{PROGRAM}/update-failed.txt"


def install(computer: FakeComputer) -> None:
    """Richte den Rechner aus dem Ordner ein, in dem der heutige Stand liegt."""
    Updates(computer).install(computer.clone(), "", has_realtime_kernel=True)


@pytest.fixture
def fresh(tmp_path: Path) -> FakeComputer:
    """Ein Ubuntu, auf dem noch nichts von XorianCNC liegt."""
    return FakeComputer(tmp_path, {"main": OLD})


@pytest.fixture
def machine(fresh: FakeComputer) -> FakeComputer:
    """Eine Maschine mit der alten Version, an der heute jemand gearbeitet hat."""
    install(fresh)
    fresh.operate()
    fresh.branches["main"] = NEW
    fresh.commands.clear()
    fresh.said.clear()
    return fresh


def running(computer: FakeComputer) -> dict[str, str]:
    """Nenne, was läuft und womit."""
    return {unit: computer.running.get(unit, "") for unit in (SERVICE, SCREEN, SOCKET)}


def all_with(version: Version) -> dict[str, str]:
    """Alles läuft mit dieser Version."""
    return dict.fromkeys((SERVICE, SCREEN, SOCKET), version.name)


# ---- Erste Installation ------------------------------------------------------------------------


def test_the_first_installation_brings_up_everything(fresh: FakeComputer) -> None:
    install(fresh)

    assert running(fresh) == all_with(OLD)
    assert fresh.target_of(CURRENT) == OLD.name
    for needed in ("linuxcnc-uspace", "cage", "grim", "linux-image-realtime"):
        assert needed in fresh.packages
    # Nach dem Ausschalten startet alles von selbst wieder.
    fresh.boot()
    assert running(fresh) == all_with(OLD)


def test_every_file_of_the_system_follows_the_version(fresh: FakeComputer) -> None:
    """Sonst liefe nach einem Update die neue Version mit den Diensten der alten."""
    install(fresh)

    used = set()
    for folder in ("/etc", "/usr/local"):
        for path in fresh.path(folder).rglob("*"):
            if path.is_symlink():
                target = str(path.readlink())
                assert target.startswith((f"{CURRENT}/", f"{UNITS}/")), path
                assert fresh.is_there(target), target
                used.add(Path(target).name)
    # Bis auf das Skript, das eine Unit aufruft, gehört jede Datei irgendwohin.
    assert {path.name for path in SYSTEM.iterdir()} - used == {"usb-stick.sh"}
    # Der Weg zurück gilt auch dann, wenn die neue Version nichts taugt. Er ist deshalb eine Kopie.
    assert not fresh.path(f"{UNITS}/xorian-way-back.service").is_symlink()


def test_nothing_restarts_services_while_packages_arrive(fresh: FakeComputer) -> None:
    """SAFETY: Ubuntu startet nach apt alle Dienste neu, die etwas davon benutzen."""
    seen = []
    run = fresh.run

    def watch(*command: str, **rest: object) -> str:
        if command[:2] == ("apt-get", "install"):
            seen.append(fresh.path("/etc/needrestart/conf.d/xoriancnc.conf").exists())
            assert rest["environment"]["NEEDRESTART_SUSPEND"] == "1"  # type: ignore[index]
        return run(*command, **rest)  # type: ignore[arg-type]

    fresh.run = watch  # type: ignore[method-assign]
    install(fresh)

    assert seen == [True, True]


def test_ubuntu_finishes_its_own_updates_first(fresh: FakeComputer) -> None:
    """Gleich nach dem ersten Start holt es welche, und so lange kommt sonst niemand an die Pakete.
    Wer der Anleitung folgt, beginnt genau dann."""
    fresh.ubuntu_is_busy_until = 300.0

    install(fresh)

    assert running(fresh) == all_with(OLD)
    assert len([text for text in fresh.said if "Ubuntu holt gerade selbst" in text]) == 1


def test_if_ubuntu_never_finishes_it_says_what_to_do(fresh: FakeComputer) -> None:
    fresh.ubuntu_is_busy_until = math.inf
    before = set(fresh.packages)

    with pytest.raises(Failure, match="neu starten"):
        install(fresh)

    assert fresh.packages == before
    assert not fresh.running


def test_only_missing_packages_are_fetched(fresh: FakeComputer) -> None:
    install(fresh)
    fresh.commands.clear()

    install(fresh)

    assert not [command for command in fresh.commands if command[0] == "apt-get"]
    assert running(fresh) == all_with(OLD)


@pytest.mark.parametrize(
    "system", ['ID=ubuntu\nVERSION_ID="24.04"\n', 'ID=debian\nVERSION_ID="13"\n', "", "Unsinn"]
)
def test_another_system_is_refused_before_anything_changes(
    fresh: FakeComputer, system: str
) -> None:
    fresh.put("/etc/os-release", system)
    fresh.clone()
    before = fresh.everything()

    with pytest.raises(Failure, match=r"Ubuntu 26\.04"):
        install(fresh)

    assert fresh.everything() == before


def test_a_desktop_keeps_the_screen_until_the_next_start(fresh: FakeComputer) -> None:
    """Zwei können den Bildschirm nicht zugleich haben."""
    fresh.has_desktop = True

    install(fresh)

    assert SCREEN not in fresh.running
    assert ("systemctl", "set-default", "multi-user.target") in fresh.commands
    fresh.boot()
    assert running(fresh) == all_with(OLD)


def test_a_first_version_that_does_not_start_says_where_to_look(fresh: FakeComputer) -> None:
    fresh.branches["main"] = replace(OLD, fault="silent")

    with pytest.raises(Failure, match=r"antwortet nicht.*journalctl"):
        install(fresh)


def test_own_settings_for_the_service_stay(fresh: FakeComputer) -> None:
    updates = Updates(fresh)
    updates.install(fresh.clone(), "--profile /etc/xoriancnc/meine.toml", has_realtime_kernel=False)
    assert "linux-image-realtime" not in fresh.packages

    install(fresh)

    settings = fresh.read("/etc/xoriancnc/service.env")
    assert settings == "XORIAN_ARGUMENTS=--profile /etc/xoriancnc/meine.toml\n"


# ---- Update ------------------------------------------------------------------------------------


def test_an_update_keeps_the_data_and_the_version_before(machine: FakeComputer) -> None:
    assert Updates(machine).update()

    assert running(machine) == all_with(NEW)
    assert machine.data["zero"] == "von heute"
    assert backups_on(machine)[-1]["zero"] == "von heute"
    previous = Releases(machine).previous()
    assert previous is not None
    assert previous.name == OLD.name
    assert not machine.path(f"{PROGRAM}/way-back").is_symlink()


def test_without_anything_new_nothing_happens(machine: FakeComputer) -> None:
    machine.branches["main"] = OLD
    before = machine.everything(), dict(machine.running)

    assert not Updates(machine).update()

    assert (machine.everything(), machine.running) == before


def test_only_the_last_two_versions_stay(machine: FakeComputer) -> None:
    Updates(machine).update()
    machine.branches["main"] = NEWER
    Updates(machine).update()

    assert {release.name for release in Releases(machine).all()} == {NEWER.name, NEW.name}


@pytest.mark.parametrize("activity", ["idle", "program", "program_paused", "jogging", "starting"])
def test_a_machine_that_is_on_keeps_its_version(machine: FakeComputer, activity: str) -> None:
    """SAFETY: Mit dem Service endet die Bewegung. Und Bauen belastet den Rechner."""
    machine.activity = activity
    before = machine.everything(), dict(machine.running)

    for does in (Updates(machine).update, lambda: Updates(machine).roll_back(lambda _: True)):
        with pytest.raises(Failure, match="nicht ausgeschaltet"):
            does()

    assert (machine.everything(), machine.running) == before


def test_the_service_has_the_last_word(machine: FakeComputer) -> None:
    """SAFETY: Jemand schaltet die Maschine ein, während die neue Version entsteht."""
    machine.refuses_to_end = True

    with pytest.raises(Failure, match="nicht ausgeschaltet"):
        Updates(machine).update()

    assert running(machine) == all_with(OLD)
    assert machine.target_of(CURRENT) == OLD.name
    # Gebaut ist sie trotzdem. Beim nächsten Mal geht es schnell.
    machine.refuses_to_end = False
    machine.commands.clear()
    Updates(machine).update()
    assert running(machine) == all_with(NEW)
    assert not [command for command in machine.commands if command[0] == "nice"]


@pytest.mark.parametrize(
    ("fault", "says"), [("build", "Typfehler in main.tsx"), ("check", "Das Profil passt nicht.")]
)
def test_a_version_that_is_no_good_is_never_switched_to(
    machine: FakeComputer, fault: str, says: str
) -> None:
    machine.branches["main"] = replace(NEW, fault=fault)

    with pytest.raises(Failure, match=says) as failure:
        Updates(machine).update()

    assert f"Es läuft weiter Version {OLD.name}." in str(failure.value)
    assert running(machine) == all_with(OLD)
    assert not [command for command in machine.commands if "SIGUSR1" in str(command)]


@pytest.mark.parametrize(
    ("fault", "says"),
    [
        ("silent", "antwortet nicht"),
        ("control", "startet mit der neuen Version nicht. Die Steuerung ist kaputt."),
        ("starting", "wird mit der neuen Version nicht fertig"),
        ("screen", "bleibt mit der neuen Version leer"),
    ],
)
@pytest.mark.parametrize("data_format", [1, 2])
def test_a_version_that_does_not_prove_itself_goes_away(
    machine: FakeComputer, fault: str, says: str, data_format: int
) -> None:
    machine.branches["main"] = replace(NEW, fault=fault, data_format=data_format)

    with pytest.raises(Failure, match=says) as failure:
        Updates(machine).update()

    assert f"Es läuft wieder Version {OLD.name}." in str(failure.value)
    assert running(machine) == all_with(OLD)
    assert machine.data == {"format": 1, "zero": "von heute"}
    told = machine.read(TOLD) or ""
    assert NEW.name in told
    assert says in told
    # Die nächste taugt etwas. Dann ist auch die Nachricht weg.
    machine.branches["main"] = NEWER
    Updates(machine).update()
    assert running(machine) == all_with(NEWER)
    assert machine.read(TOLD) is None
    previous = Releases(machine).previous()
    assert previous is not None
    assert previous.name == OLD.name


def test_work_done_during_the_trial_survives_the_way_back(machine: FakeComputer) -> None:
    """Passt der Aufbau der Daten, gelten die von jetzt und nicht die aus der Sicherung."""
    machine.branches["main"] = replace(NEW, fault="screen")

    def someone_works(computer: FakeComputer) -> None:
        computer.data = {**computer.data, "zero": "aus der Probezeit"}

    machine.on_sleep = someone_works
    with pytest.raises(Failure, match="leer"):
        Updates(machine).update()

    assert machine.data["zero"] == "aus der Probezeit"


def test_whoever_switches_the_machine_on_has_a_working_version(machine: FakeComputer) -> None:
    """SAFETY: Ist jemand schon bei der Arbeit, nimmt ihm die Probezeit die Maschine nicht weg."""
    machine.branches["main"] = replace(NEW, fault="screen")

    def switch_on(computer: FakeComputer) -> None:
        if computer.running.get(SERVICE) == NEW.name:
            computer.activity = OPERATED

    machine.on_sleep = switch_on
    Updates(machine).update()

    assert running(machine) == all_with(NEW)


def test_a_control_that_was_down_before_may_still_be_down(machine: FakeComputer) -> None:
    """Die Karte hat keinen Strom. Dafür kann die neue Version nichts."""
    machine.has_card_power = False

    Updates(machine).update()

    assert running(machine) == all_with(NEW)


def test_a_broken_version_can_be_replaced(machine: FakeComputer) -> None:
    """Auch eine, die gar nicht mehr startet."""
    name = f"{PROGRAM}/{OLD.name}/version.json"
    text = (machine.read(name) or "").replace('"fault": ""', '"fault": "silent"')
    machine.put(name, text)
    machine.boot()
    assert machine.health() is None

    Updates(machine).update()

    assert running(machine) == all_with(NEW)


def test_the_tool_of_the_new_version_prepares_the_computer(machine: FakeComputer) -> None:
    """Nur sie weiß, welche Pakete sie braucht."""
    Updates(machine).update()

    prepared = [command for command in machine.commands if "prepare" in command]
    fetched = str(machine.path(f"{PROGRAM}/.fetched"))
    assert prepared == [("python3", f"{fetched}/deploy/xoriancnc", "prepare", fetched)]
    first_build = next(i for i, c in enumerate(machine.commands) if c[0] == "nice")
    assert machine.commands.index(prepared[0]) < first_build


def test_new_settings_never_stop_a_machine_at_work(machine: FakeComputer) -> None:
    """SAFETY: Jemand richtet das Zusehen im Netz ein, während ein Programm läuft."""
    machine.activity = "program"
    with pytest.raises(Failure, match="gilt aber erst nach dem nächsten Start"):
        Updates(machine).start_anew()
    assert running(machine) == all_with(OLD)
    assert machine.activity == "program"

    machine.activity = "off"
    machine.commands.clear()
    Updates(machine).start_anew()

    assert running(machine) == all_with(OLD)
    assert ("systemctl", "restart", "--no-block", SERVICE) in machine.commands


# ---- Zurückgehen -------------------------------------------------------------------------------


def test_going_back_keeps_what_was_done_since(machine: FakeComputer) -> None:
    Updates(machine).update()
    machine.data = {**machine.data, "zero": "danach"}

    Updates(machine).roll_back(lambda _: False)

    assert running(machine) == all_with(OLD)
    assert machine.data["zero"] == "danach"
    # Und wieder hin.
    Updates(machine).roll_back(lambda _: False)
    assert running(machine) == all_with(NEW)


def test_going_back_to_other_data_asks_first(machine: FakeComputer) -> None:
    machine.branches["main"] = OTHER_DATA
    Updates(machine).update()
    machine.data = {**machine.data, "zero": "danach"}

    with pytest.raises(Failure, match="bleibt alles"):
        Updates(machine).roll_back(lambda _: False)
    assert running(machine) == all_with(OTHER_DATA)
    assert machine.data["zero"] == "danach"

    Updates(machine).roll_back(lambda _: True)

    assert running(machine) == all_with(OLD)
    assert machine.data == {"format": 1, "zero": "von heute"}
    assert backups_on(machine)[-1]["zero"] == "danach", "Auch diese Daten sind noch da."


def test_without_the_data_of_then_nobody_goes_back(machine: FakeComputer) -> None:
    machine.branches["main"] = OTHER_DATA
    Updates(machine).update()
    for path in machine.path("/var/backups/xoriancnc").iterdir():
        path.unlink()

    with pytest.raises(Failure, match="gibt es nicht mehr"):
        Updates(machine).roll_back(lambda _: True)

    assert running(machine) == all_with(OTHER_DATA)


def test_nobody_goes_back_to_a_version_that_never_ran(machine: FakeComputer) -> None:
    with pytest.raises(Failure, match="keine andere Version"):
        Updates(machine).roll_back(lambda _: True)
    machine.refuses_to_end = True
    with suppress(Failure):
        Updates(machine).update()
    machine.refuses_to_end = False
    assert len(Releases(machine).all()) == 2

    with pytest.raises(Failure, match="keine andere Version"):
        Updates(machine).roll_back(lambda _: True)


# ---- Sicherung -----------------------------------------------------------------------------------


def _archive(computer: FakeComputer, **files: str) -> str:
    """Lege eine Sicherung auf einen Stick."""
    place = "/media/stick/Fraese.xoriancnc.tar.gz"
    computer.put(place, "")
    with tarfile.open(computer.path(place), "w:gz") as archive:
        for name, text in files.items():
            entry = tarfile.TarInfo(name.replace("__", "/").replace("_", "."))
            entry.size = len(text.encode())
            archive.addfile(entry, io.BytesIO(text.encode()))
    return place


_FROM_THE_STICK = '{"format": 1, "zero": "vom Stick"}'
_HAL = "/etc/xoriancnc/custom.hal"


def test_a_backup_comes_back_only_after_a_question(machine: FakeComputer) -> None:
    place = _archive(machine, data_json=_FROM_THE_STICK)
    with pytest.raises(Failure, match="bleibt alles"):
        Updates(machine).restore(place, lambda _: False)
    assert machine.data["zero"] == "von heute"

    assert Updates(machine).restore(place, lambda _: True) == "Alle Daten sind zurück."

    assert machine.data["zero"] == "vom Stick"
    assert running(machine) == all_with(OLD)


def test_nobody_restores_while_the_machine_is_on(machine: FakeComputer) -> None:
    """SAFETY: Die alten Daten haben vielleicht andere Grenzen und andere Nullpunkte."""
    place = _archive(machine, data_json=_FROM_THE_STICK)
    machine.activity = OPERATED

    with pytest.raises(Failure, match="nicht ausgeschaltet"):
        Updates(machine).restore(place, lambda _: True)

    assert machine.data["zero"] == "von heute"
    assert running(machine) == all_with(OLD)


def test_own_hal_lines_come_back_only_if_somebody_has_read_them(machine: FakeComputer) -> None:
    """SAFETY: LinuxCNC lädt sie ohne Nachfrage in die Echtzeit."""
    place = _archive(machine, data_json=_FROM_THE_STICK, etc__custom_hal="net von-der-alten\n")
    machine.put(_HAL, "net von-heute\n")
    asked: list[str] = []

    def only_the_data(question: str) -> bool:
        asked.append(question)
        return "HAL" not in question

    Updates(machine).restore(place, only_the_data)

    assert "net von-der-alten" in asked[-1]
    assert machine.data["zero"] == "vom Stick"
    assert machine.read(_HAL) == "net von-heute\n"
    Updates(machine).restore(place, lambda _: True)
    assert machine.read(_HAL) == "net von-der-alten\n"
    # Jetzt sind es dieselben. Dann fragt auch niemand.
    asked.clear()
    Updates(machine).restore(place, lambda question: not asked.append(question))
    assert len(asked) == 1


# ---- Stromausfall ------------------------------------------------------------------------------


def _changes_of(computer: FakeComputer, work: Callable[[], object]) -> int:
    before = computer.changes
    work()
    return computer.changes - before


def _whole(computer: FakeComputer, *, allowed: tuple[Version, ...]) -> None:
    """Nach dem Einschalten läuft eine ganze Version mit allen Daten."""
    release = Releases(computer).current()
    assert release is not None
    version = next(version for version in allowed if version.name == release.name)
    assert running(computer) == all_with(version)
    assert computer.data["zero"] == "von heute"
    assert not computer.path(f"{PROGRAM}/way-back").is_symlink()


@pytest.mark.parametrize("new", [NEW, OTHER_DATA, replace(OTHER_DATA, fault="screen")])
def test_a_power_failure_never_costs_the_machine_its_service(tmp_path: Path, new: Version) -> None:
    """SAFETY: An jeder Stelle eines Updates, auch auf dem Rückweg."""
    good = replace(new, fault="")

    def prepared(number: int) -> FakeComputer:
        computer = FakeComputer(tmp_path / str(number), {"main": OLD})
        install(computer)
        computer.operate()
        computer.branches["main"] = new
        return computer

    def update(computer: FakeComputer) -> None:
        with suppress(Failure):
            Updates(computer).update()

    example = prepared(0)
    count = _changes_of(example, lambda: update(example))
    assert count > 40
    for moment in range(1, count + 1):
        computer = prepared(moment)
        computer.power_lasts = computer.changes + moment - 1
        with pytest.raises(PowerFailure):
            update(computer)

        computer.boot()

        _whole(computer, allowed=(OLD, good))
        # Danach gelingt dasselbe Update, falls die Version etwas taugt.
        computer.branches["main"] = replace(good, commit="d" * 40)
        Updates(computer).update()
        assert computer.running[SERVICE].endswith("-dddddddd")
        assert computer.data["zero"] == "von heute"


def test_a_power_failure_while_the_way_back_runs(tmp_path: Path) -> None:
    """SAFETY: Der Strom ist noch nicht stabil und geht gleich noch einmal aus."""
    for moment in range(1, 60):
        computer = FakeComputer(tmp_path / str(moment), {"main": OLD})
        install(computer)
        computer.operate()
        computer.branches["main"] = replace(OTHER_DATA, fault="starting")

        def power_off(running_computer: FakeComputer) -> None:
            if running_computer.running.get(SERVICE) == OTHER_DATA.name:
                raise PowerFailure

        computer.on_sleep = power_off
        with pytest.raises(PowerFailure):
            Updates(computer).update()
        computer.on_sleep = None
        before = computer.changes

        computer.boot_until(moment - 1)
        is_through = computer.changes - before < moment - 1
        computer.boot()

        _whole(computer, allowed=(OLD,))
        assert computer.data["format"] == 1
        if is_through:
            assert moment > 5
            return
    pytest.fail("Der Rückweg nahm kein Ende.")


def test_a_power_failure_during_the_first_installation(tmp_path: Path) -> None:
    """Noch einmal dasselbe tun hilft immer."""
    example = FakeComputer(tmp_path / "0", {"main": OLD})
    count = _changes_of(example, lambda: install(example))
    for moment in range(1, count + 1):
        computer = FakeComputer(tmp_path / str(moment), {"main": OLD})
        computer.power_lasts = moment - 1
        with pytest.raises(PowerFailure):
            install(computer)
        if computer.target_of(CURRENT) is not None:
            computer.boot()
        computer.power_lasts = None

        install(computer)

        assert running(computer) == all_with(OLD)
        computer.boot()
        assert running(computer) == all_with(OLD)


def test_a_power_failure_while_going_back_to_old_data(tmp_path: Path) -> None:
    """Danach gelten die Daten von heute oder die von damals, und zwar ganz und passend."""

    def prepared(number: int) -> FakeComputer:
        computer = FakeComputer(tmp_path / str(number), {"main": OLD})
        install(computer)
        computer.operate()
        computer.branches["main"] = OTHER_DATA
        Updates(computer).update()
        computer.data = {**computer.data, "zero": "danach"}
        return computer

    example = prepared(0)
    count = _changes_of(example, lambda: Updates(example).roll_back(lambda _: True))
    for moment in range(1, count + 1):
        computer = prepared(moment)
        computer.power_lasts = computer.changes + moment - 1
        with pytest.raises(PowerFailure):
            Updates(computer).roll_back(lambda _: True)

        computer.boot()

        release = Releases(computer).current()
        assert release is not None
        expected = {
            OLD.name: {"format": 1, "zero": "von heute"},
            OTHER_DATA.name: {"format": 2, "zero": "danach"},
        }
        assert computer.data == expected[release.name], moment
        assert computer.running[SERVICE] == release.name


# ---- Was vorher da war -------------------------------------------------------------------------


@pytest.fixture
def from_before(fresh: FakeComputer) -> FakeComputer:
    """Eine Maschine mit einer Installation von vor Version 0.15."""
    fresh.put(f"{PROGRAM}/.git/HEAD", "main\n" + "9" * 40)
    fresh.put(f"{PROGRAM}/profiles/meine.toml", "eigene Datei")
    fresh.put(f"{UNITS}/{SERVICE}", "[Service]\nExecStart=/opt/xoriancnc/.venv/bin/python\n")
    fresh.put(f"{UNITS}/xorian-kiosk.service", "[Service]\n")
    fresh.put("/etc/gdm3/custom.conf", "AutomaticLogin=xorian\n")
    fresh.put("/etc/gdm3/custom.conf.xoriancnc-backup", "ohne Anmeldung\n")
    fresh.put(f"{DATA}/.xoriancnc/profiles/data.json", '{"format": 1, "zero": "von heute"}')
    fresh.has_desktop = True
    return fresh


def test_an_old_installation_moves_aside_with_its_data_kept(from_before: FakeComputer) -> None:
    install(from_before)
    from_before.boot()

    assert running(from_before) == all_with(OLD)
    assert from_before.data["zero"] == "von heute"
    assert from_before.read("/etc/gdm3/custom.conf") == "ohne Anmeldung\n"
    assert not from_before.path(f"{UNITS}/xorian-kiosk.service").exists()
    # Was jemand dort selbst geschrieben hat, löscht niemand.
    assert from_before.read("/opt/xoriancnc-before-0.15/profiles/meine.toml") == "eigene Datei"


def test_an_old_installation_at_work_stays(from_before: FakeComputer) -> None:
    """SAFETY: Ohne Antwort weiß niemand, was die Maschine gerade tut."""
    from_before.running[SERVICE] = "0.1.0-alt"
    version = Version("0.1.0", "9" * 40, fault="silent")
    from_before.branches["alt"] = version
    from_before.put(
        f"{PROGRAM}/0.1.0-alt/version.json", '{"number": "0.1.0", "commit": "9", "fault": "silent"}'
    )

    with pytest.raises(Failure, match="nicht ausgeschaltet"):
        install(from_before)

    assert from_before.running[SERVICE] == "0.1.0-alt"
    assert from_before.path(f"{PROGRAM}/.git").exists()


def test_a_power_failure_while_the_old_installation_leaves(tmp_path: Path) -> None:
    for moment in range(1, 40):
        computer = FakeComputer(tmp_path / str(moment), {"main": OLD})
        computer.put(f"{PROGRAM}/.git/HEAD", "main\n" + "9" * 40)
        computer.put(f"{UNITS}/{SERVICE}", "[Service]\n")
        computer.put(f"{DATA}/.xoriancnc/profiles/data.json", '{"format": 1, "zero": "von heute"}')
        computer.power_lasts = moment
        with suppress(PowerFailure):
            install(computer)
        computer.power_lasts = None

        install(computer)
        computer.boot()

        assert running(computer) == all_with(OLD)
        assert computer.data["zero"] == "von heute"


# ---- Woher die Versionen kommen ----------------------------------------------------------------


def test_an_installation_follows_its_branch_until_main_has_it(fresh: FakeComputer) -> None:
    fresh.branches = {"main": replace(OLD, number="0.14.0"), "neu/0.15": OLD}
    Updates(fresh).install(fresh.clone("neu/0.15"), "", has_realtime_kernel=False)
    fresh.branches["neu/0.15"] = NEW
    Updates(fresh).update()
    assert fresh.running[SERVICE] == NEW.name

    # Der Zweig ist in main angekommen und wird danach gelöscht.
    fresh.branches = {"main": NEWER, "neu/0.15": NEW}
    Updates(fresh).update()
    assert fresh.running[SERVICE] == NEWER.name
    fresh.branches = {"main": Version("0.18.0", "e" * 40)}
    Updates(fresh).update()
    assert fresh.running[SERVICE] == "0.18.0-eeeeeeee"


def test_without_the_network_everything_stays(machine: FakeComputer) -> None:
    machine.branches.clear()
    before = machine.everything()

    with pytest.raises(Failure, match="Fehlt das Netz"):
        Updates(machine).update()

    assert machine.everything() == before


def test_the_address_of_the_repository_is_remembered(machine: FakeComputer) -> None:
    assert URL in (machine.read("/etc/xoriancnc/source.json") or "")
    assert CLONE not in "".join(machine.everything())[0]


# ---- Bauen -------------------------------------------------------------------------------------


def test_nothing_from_other_people_runs_as_root(machine: FakeComputer) -> None:
    """SAFETY: Ein Paket darf alles, was das Konto darf, unter dem es gebaut wird (B-37)."""
    Updates(machine).update()

    for command in machine.commands:
        text = " ".join(command)
        if command[0] == "nice":
            assert "runuser -u xorian-build -- setpriv --no-new-privs env" in text
        elif "/.venv/bin/python" in text and "-u xorian " not in text:
            # Fertige Pakete packt pip nur aus, und holen darf es dabei nichts.
            assert "pip install --quiet --no-index" in text, text
        else:
            assert "npm" not in text.split(), text
            assert "/var/tmp/xorian-build/builder" not in text, text


def test_too_little_space_is_noticed_before_building(machine: FakeComputer) -> None:
    machine.free_megabytes = lambda _: 300  # type: ignore[method-assign]

    with pytest.raises(Failure, match="Nötig sind 900 MB, frei sind 300 MB"):
        Updates(machine).update()

    assert running(machine) == all_with(OLD)
    assert not [command for command in machine.commands if command[0] == "nice"]
