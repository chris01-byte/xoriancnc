"""install.sh, update.sh und build.sh laufen wirklich, auf einem Rechner aus Attrappen."""

from __future__ import annotations

import fcntl
import os
import re
import shutil
import signal
import stat
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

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


def _checked_out(computer: Computer) -> str | None:
    """Diese Fassung liegt im Ordner des Programms, ``None``, wenn es keine ganze ist."""
    is_whole = computer.git("-c", "core.fileMode=false", "status", "--porcelain") == ""
    return computer.git("show", "HEAD:version").strip() if is_whole else None


def _guide(repository_root: Path, heading: str) -> list[str]:
    """Nenne die Befehle, die in der Anleitung unter dieser Überschrift stehen."""
    guide = (repository_root / "docs/service/kiosk-betrieb.md").read_text(encoding="utf-8")
    section = guide.split(f"\n### {heading}\n")[1].split("\n#")[0]
    return re.findall(r"```bash\n(.+?)\n```", section, re.DOTALL)


def _on_its_branch(computer: Computer, repository_root: Path) -> None:
    """Lege die neue Fassung auf den Zweig, den die Anleitung nennt, solange sie einen nennt."""
    named = re.search(r" --branch (\S+) ", " ".join(_guide(repository_root, _UNREADABLE)))
    if named is not None:
        computer.follows(named[1])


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
    assert _checked_out(computer) == "newer"


def test_an_update_says_when_the_computer_has_to_be_set_up_again(computer: Computer) -> None:
    """Units und Regeln des Systems ändert nur install.sh. Ohne den Hinweis blieben die alten."""
    assert computer.run("install.sh").returncode == 0
    settings = [path for path in (computer.program / "deploy").iterdir() if path.is_dir()]
    assert len(settings) > 3
    for number, folder in enumerate((None, *settings)):
        # So merkt es sich install.sh.
        done = computer.folder / "etc/xoriancnc/setup-commit"
        done.write_text(computer.git("rev-parse", "HEAD"), encoding="utf-8")
        changed = [] if folder is None else [next(folder.iterdir())]
        computer.publish(f"newer-{number}", *changed)
        result = computer.run("update.sh")
        assert result.returncode == 0, result.stderr
        assert ("Jetzt noch install.sh" in result.stdout) == bool(changed), folder


def test_the_new_version_starts_from_its_final_place(computer: Computer) -> None:
    """In den Startzeilen steht beim Bauen noch der Ordner daneben. Den gibt es danach nicht."""
    assert computer.run("install.sh").returncode == 0
    place = computer.program / ".venv"
    assert (place / "bin/xoriand").read_text("utf-8") == f"#!{place}/bin/python\n"
    assert (place / "pyvenv.cfg").read_text("utf-8") == f"command = {place}\n"


def test_everybody_can_read_what_a_strict_umask_hid(computer: Computer) -> None:
    """Mit ``umask 077`` geklont, hieß es, die Fassung könne mit diesem Profil nicht starten."""
    (computer.program / ".git/token").write_text("token", encoding="utf-8")
    for path in (computer.program, *computer.program.rglob("*")):
        path.chmod(stat.S_IMODE(path.stat().st_mode) & 0o700)

    assert computer.run("install.sh").returncode == 0

    script = computer.program / "deploy/kiosk-session.sh"
    assert stat.S_IMODE(computer.program.stat().st_mode) == 0o755
    assert stat.S_IMODE(script.stat().st_mode) == 0o755
    # In .git kann ein Zugangswort stehen.
    assert stat.S_IMODE((computer.program / ".git/token").stat().st_mode) & 0o077 == 0


def _named(computer: Computer) -> tuple[str, Path]:
    """Unter welchem Konto der eingerichtete Dienst läuft, und welche Profildatei er nennt."""
    unit = (computer.folder / "etc/systemd/system/xoriand.service").read_text("utf-8")
    user = re.search(r"^User=(\S+)$", unit, re.MULTILINE)
    profile = re.search(r"^ExecStart=.* --profile (\S+)$", unit, re.MULTILINE)
    assert user is not None and profile is not None
    return user[1], Path(profile[1])


def test_another_installation_keeps_what_the_service_names(computer: Computer) -> None:
    """# SAFETY: „Jetzt noch install.sh ausführen“, hieß es nach dem Update. Danach nannte der
    Dienst wieder den Simulator. Wer später die Schritte in seiner Datei berichtigte, fuhr still mit
    den alten weiter (B-279)."""
    mine, other = (computer.program / f"profiles/{name}.toml" for name in ("mine", "other"))
    mine.write_text("mine\n", encoding="utf-8")
    result = computer.run("install.sh", XORIAN_PROFILE=mine, XORIAN_USER="miller")
    assert result.returncode == 0, result.stderr
    for script in ("install.sh", "install.sh", "update.sh", "install.sh"):
        assert _named(computer) == ("miller", mine)
        result = computer.run(script)
        assert result.returncode == 0, result.stderr
    assert f"Profildatei: {mine}\n" in result.stdout
    # Die neue Fassung prüft er mit derselben.
    (check,) = [step for step in computer.steps if step.startswith("check ")]
    assert check.endswith(f" --profile {mine}")

    # Liegt sie nicht mehr da, sagt es der Service, und nennt jemand eine andere, zählt die.
    mine.unlink()
    assert computer.run("install.sh").returncode == 0
    assert _named(computer) == ("miller", mine)
    on_a_stick = computer.folder / "stick/mine.toml"
    assert computer.run("install.sh", XORIAN_PROFILE=on_a_stick).returncode == 0
    assert _named(computer) == ("miller", on_a_stick)
    other.write_text("other\n", encoding="utf-8")
    assert computer.run("install.sh", XORIAN_PROFILE=other).returncode == 0
    assert _named(computer) == ("miller", other)


@pytest.mark.parametrize("name", ["sim", "mine"])
def test_a_program_in_a_new_folder_names_the_file_there(computer: Computer, name: str) -> None:
    """Der Dienst von damals nennt noch den alten Ordner, und den sieht der neue nicht. Fehlt die
    Datei im neuen, sagt es der Installer und nimmt nicht still eine andere."""
    place = computer.old_home / "xoriancnc"
    shutil.copytree(computer.program / "profiles", place / "profiles")
    computer.has_installation_from_before(place)
    unit = computer.folder / "etc/systemd/system/xoriand.service"
    before = unit.read_text("utf-8").replace("/profiles/sim.toml", f"/profiles/{name}.toml")
    unit.write_text(before, encoding="utf-8")

    result = computer.run("install.sh")

    if name == "sim":
        assert result.returncode == 0, result.stderr
        assert _named(computer) == ("xorian", computer.program / "profiles/sim.toml")
    else:
        assert result.returncode != 0
        assert f"{place}/profiles/mine.toml liegt im Ordner eines Benutzers" in result.stderr
        assert unit.read_text("utf-8") == before
        # Wer tut, was da steht, ist fertig.
        (place / "profiles/mine.toml").write_text("mine\n", encoding="utf-8")
        (place / "profiles/mine.toml").rename(computer.program / "profiles/mine.toml")
        computer.types(next(line for line in result.stderr.splitlines() if "sudo env" in line))
        assert _named(computer) == ("xorian", computer.program / "profiles/mine.toml")


def test_a_link_into_somebodys_folder_names_the_file_itself(computer: Computer) -> None:
    """Sonst nennt die Absage den Verweis und verlangt, ihn dorthin zu bringen, wo er schon ist."""
    own, link = computer.old_home / "mill.toml", computer.program / "profiles/mine.toml"
    own.write_text("mine\n", encoding="utf-8")
    link.symlink_to(own)

    result = computer.run("install.sh", XORIAN_PROFILE=link)

    assert result.returncode != 0
    assert f"{own} liegt im Ordner eines Benutzers" in result.stderr
    own.rename(computer.program / "profiles/mill.toml")
    computer.types(next(line for line in result.stderr.splitlines() if "sudo env" in line))
    assert _named(computer) == ("xorian", computer.program / "profiles/mill.toml")


def test_an_old_installation_moves_with_its_data(computer: Computer) -> None:
    _from_before(computer)

    result = computer.run("install.sh")

    assert result.returncode == 0, result.stderr
    assert computer.service == Service("new", "new", computer.data)
    assert _named(computer) == ("xorian", computer.program / "profiles/sim.toml")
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
        ("update.sh", _installed, "git * fetch *"),
        ("update.sh", _installed, "git * merge *"),
        ("update.sh", _installed, "npm *"),
        ("update.sh", _installed, "check"),
        ("install.sh", _from_before, "npm *"),
        ("install.sh", _from_before, "check"),
        ("install.sh", _from_before, "python3 *configure-gdm-autologin.py*"),
        ("install.sh", _from_before, "cp -a *"),
        ("install.sh", _from_before, "mv *xoriand.service.new *"),
        ("install.sh", _from_before, "no .git"),
        ("install.sh", _from_before, "python3 -c import ensurepip"),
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
    elif pattern == "no .git":
        (computer.program / ".git").rename(computer.folder / "git")
    else:
        computer.fails(pattern)

    result = computer.run(script)

    assert result.returncode != 0
    assert computer.service is not None
    assert computer.service.program == computer.service.interface
    assert (computer.service.home, computer.zero_point) == (before.home, "1")
    assert computer.has_window


def test_no_space_for_the_move_is_noticed_before_anything_stops(computer: Computer) -> None:
    """Die Kopie der Daten blieb halb liegen und füllte die Platte. Die alte Fassung lief ohne Platz
    weiter, und auch der nächste Versuch scheiterte daran."""
    before = _from_before(computer).service
    computer.has_free(100, "data")

    result = computer.run("install.sh")

    assert result.returncode != 0
    assert "Für die Übernahme der Daten fehlt Platz" in result.stderr
    assert computer.service == before
    assert not [step for step in computer.steps if step.startswith("systemctl stop")]

    # Voll wird die Platte vielleicht auch erst beim Kopieren.
    computer.has_free(9999, "data")
    computer.fails("cp -a *")
    assert computer.run("install.sh").returncode != 0
    assert ".xoriancnc.new" not in _left_over(computer)


@pytest.mark.parametrize(
    ("script", "begin"), [("install.sh", _from_before), ("update.sh", _installed)]
)
def test_nobody_builds_until_the_disk_is_full(
    computer: Computer, script: str, begin: Callable[[Computer], Computer]
) -> None:
    """Auf voller Platte könnte auch der laufende Dienst nichts mehr sichern."""
    before = begin(computer).service
    computer.has_free(400, "program")
    result = computer.run(script)
    assert result.returncode != 0
    assert "Zum Bauen fehlt Platz" in result.stderr and "frei sind 400 MB" in result.stderr
    assert computer.service == before
    assert not [step for step in computer.steps if step.startswith("npm")]


def test_a_pull_that_broke_off_leaves_nothing_behind(computer: Computer) -> None:
    """Die Units des Kiosks starten Skripte, die hier liegen. Halbe starten nicht. Auf voller Platte
    blieben sie liegen, und danach scheiterte jedes Update an „lokalen Änderungen“."""
    before = _installed(computer).service
    # Vielleicht ist nicht einmal Platz, um sie zurückzunehmen.
    for pattern, left in {"git * merge *": "new", "git * @(merge|reset) *": None}.items():
        computer.fails(pattern)
        assert computer.run("update.sh").returncode != 0
        assert computer.service == before
        assert _checked_out(computer) == left

    computer.fails(None)
    result = computer.run("update.sh")
    assert result.returncode == 0, result.stderr
    assert computer.service == Service("newer", "newer", computer.data)
    assert _checked_out(computer) == "newer"


def test_a_pull_that_a_power_failure_hit_is_repeated(computer: Computer) -> None:
    """Nach dem Einschalten waren die eben geholten Dateien leer, neue lagen im Weg, und git fand
    noch seine eigene Sperre vor."""
    _installed(computer)
    # Diese Datei hat nur jemand berührt. Geändert ist sie nicht.
    (computer.program / "version").touch()
    trial = computer.copy(computer.folder.with_name("trial"))
    assert trial.run("update.sh").returncode == 0
    writes = next(n for n, step in enumerate(trial.steps, 1) if " merge " in step)
    assert trial.steps[writes].startswith("sync"), "Was geholt ist, muss gleich auf die Platte."
    # Mit echten Stromausfällen gemessen: Sonst war auch der Bestand von git selbst leer.
    assert "-c core.fsync=all" in trial.steps[writes - 1]

    _loses_power_at(computer, "git * merge *")
    assert _checked_out(computer) is None

    result = computer.run("update.sh")
    assert result.returncode == 0, result.stderr
    assert computer.service == Service("newer", "newer", computer.data)
    assert _checked_out(computer) == "newer"


def _half_pulled(computer: Computer) -> Computer:
    """Ein Rechner, dem der Strom ausfiel, während git die neuen Dateien schrieb."""
    _installed(computer)
    # Auch die Skripte und Vorlagen bringt die neue Fassung mit.
    computer.publish("half", computer.program / "deploy/require-rest.sh", *_units(computer))
    _loses_power_at(computer, "git * merge *")
    assert _checked_out(computer) is None
    return computer


def _loses_power_at(computer: Computer, pattern: str) -> None:
    """Lass beim nächsten Update an diesem Schritt den Strom ausfallen, und schalte wieder ein."""
    computer.disturb(pattern, "power failure")
    assert computer.run("update.sh").returncode == -signal.SIGKILL
    computer.switch_on()


def _units(computer: Computer) -> list[Path]:
    return sorted((computer.program / "deploy/systemd").iterdir())


def test_what_is_taken_back_is_on_the_disk_before_the_note_is_gone(computer: Computer) -> None:
    """Sieben Sekunden nach dem Zurücknehmen fiel der Strom aus. Danach waren 57 Dateien leer, der
    Vermerk war weg, und jedes weitere Update scheiterte an „lokalen Änderungen“."""
    before = _installed(computer).service
    computer.fails("git * merge *")
    assert computer.run("update.sh").returncode != 0
    computer.loses_power()
    assert computer.service == before
    assert computer.has_window
    assert _checked_out(computer) == "new"


def test_a_power_failure_after_the_next_update_took_it_back_does_no_harm(
    computer: Computer,
) -> None:
    """Das Netz fehlt, und so endet das Update gleich nach dem Zurücknehmen."""
    _half_pulled(computer)
    computer.fails("git * fetch *")
    assert computer.run("update.sh").returncode != 0
    computer.loses_power()
    assert _checked_out(computer) == "new"
    assert computer.run("update.sh").returncode == 0
    assert _checked_out(computer) == "half"


@pytest.mark.parametrize("how", ["by update.sh", "by hand", "without git"])
def test_nobody_installs_from_a_half_pull(computer: Computer, how: str) -> None:
    """# SAFETY: Leer ist eine Unit für systemd gesperrt: kein Dienst, kein Fenster. Und mit einem
    leeren ``require-rest.sh`` gilt jede laufende Maschine als ruhend."""
    before = _half_pulled(computer).service
    if how != "by update.sh":
        (computer.program / ".half-pulled").unlink()
    if how == "without git":
        (computer.program / ".git/HEAD").write_bytes(b"")
    computer.says("program")

    result = computer.run("install.sh")

    assert result.returncode != 0
    found = _UNREADABLE if how == "without git" else "deploy/require-rest.sh"
    assert found in result.stderr
    assert not [step for step in computer.steps if step.startswith("systemctl stop")]
    computer.switch_on()
    assert computer.service == before


_UNREADABLE = "Git kann den Ordner nicht lesen"
_ALL_EMPTY = "Nach einem Stromausfall mitten im Update"
_EXACTLY = "Genau die Fassung von GitHub nehmen"
_FROM_BEFORE = "Eine Installation von vor LP-8"


@pytest.mark.parametrize("since", ["LP-8", "before LP-8"])
def test_the_guide_helps_when_all_scripts_are_empty(
    computer: Computer, repository_root: Path, since: str
) -> None:
    """Dann hilft kein Skript mehr. Gehört der Ordner nicht root, lehnte git die Befehle ab."""
    is_old = since == "before LP-8"
    (_from_before if is_old else _installed)(computer)
    scripts = [*(computer.program / "deploy").glob("*.sh")]
    computer.publish("half", *scripts)
    if is_old:
        # Dort holt man den neuen Stand von Hand.
        (computer.folder / "belongs-to-somebody").touch()
        computer.git("pull", "--quiet", "--ff-only")
        for script in scripts:
            script.write_bytes(b"")
    else:
        _loses_power_at(computer, "git * merge *")
    for command in _guide(repository_root, _ALL_EMPTY):
        computer.types(command)
    assert computer.has_window
    result = computer.run("install.sh" if is_old else "update.sh")
    assert result.returncode == 0, result.stderr
    assert (computer.service, _checked_out(computer)) == (
        Service("half", "half", computer.data),
        "half",
    )


@pytest.mark.parametrize("script", ["install.sh", "update.sh"])
def test_the_guide_replaces_git_and_leaves_the_program_alone(
    computer: Computer, repository_root: Path, script: str
) -> None:
    """# SAFETY: Der Rat hieß „umbenennen und neu klonen“. Darin lag das Programm, mit dem die
    Maschine lief. Ohne Netz blieb sie danach ohne Dienst und ohne Fenster. Danach holte er die
    Fassung von ``main``, solange die neue noch auf ihrem Zweig lag (B-150)."""
    _on_its_branch(computer, repository_root)
    before = _installed(computer).service
    (computer.program / ".git/HEAD").write_bytes(b"")
    told = " ".join(computer.run(script).stderr.split())
    assert "docs/service/kiosk-betrieb.md" in told and f"unter: {_UNREADABLE}" in told

    clone, swap = _guide(repository_root, _UNREADABLE)
    for command in (clone, swap):
        computer.types(command)
        # Auch wer hier aufhört oder neu einschaltet, hat seine Maschine noch.
        computer.switch_on()
        assert (computer.service, computer.has_window) == (before, True)
    # Zweimal eingegeben, war der Bestand von git danach ganz weg.
    with pytest.raises(subprocess.CalledProcessError):
        computer.types(swap)
    for command in _guide(repository_root, _ALL_EMPTY):
        computer.types(command)
    result = computer.run("update.sh")
    assert result.returncode == 0, result.stderr
    assert computer.service == Service("newer", "newer", computer.data)


def test_the_guide_goes_on_where_the_swap_broke_off(
    computer: Computer, repository_root: Path
) -> None:
    _on_its_branch(computer, repository_root)
    _installed(computer)
    clone, swap = _guide(repository_root, _UNREADABLE)
    computer.types(clone)
    (computer.program / ".git").rename(computer.program.with_name("xoriancnc-neu") / "alt")
    computer.types(swap)
    assert (computer.program / ".git/HEAD").exists()


def _on_a_branch(computer: Computer) -> Computer:
    """Eingerichtet ist die Fassung eines eigenen Zweigs, und auf ihm liegt schon eine neuere."""
    computer.follows("its-own-branch")
    return _installed(computer)


def _merged(computer: Computer) -> Computer:
    """Der Zweig ist inzwischen übernommen, und auf ``main`` ging es weiter."""
    _on_a_branch(computer).is_merged("squash")
    computer.publish("newest")
    return computer


@pytest.mark.parametrize(
    ("how", "installed", "since"),
    [
        (how, installed, since)
        for how in ("merge", "squash")
        for installed in ("the last one", "an older one")
        for since in ("stays", "goes on", "is gone", "begins anew")
        # Sonst weiß niemand mehr, dass der Stand in main von diesem Zweig kam.
        if (how, installed) != ("squash", "an older one") or since in {"stays", "goes on"}
    ],
)
def test_an_update_goes_over_to_main_once_its_branch_is_merged(
    computer: Computer, how: Literal["merge", "squash"], installed: str, since: str
) -> None:
    """GitHub lässt den Zweig stehen. Das Update meldete deshalb jedes Mal Erfolg, und die Maschine
    bekam nie mehr etwas Neues (B-155). Ginge es auf ihm weiter, bekäme sie, was noch niemand
    übernommen hat."""
    _on_a_branch(computer)
    if installed == "the last one":
        result = computer.run("update.sh")
        assert result.returncode == 0, result.stderr
        assert "folgt dem Zweig its-own-branch." in result.stdout
    branch = computer.is_merged(how)
    if since == "goes on":
        computer.publish("unfinished", branch=branch)
    elif since == "is gone":
        computer.loses_branch(branch)
    elif since == "begins anew":
        computer.begins_anew(branch)
        computer.publish("unfinished", branch=branch)
    for version in ("newest", "even-newer"):
        computer.publish(version)
        result = computer.run("update.sh")
        assert result.returncode == 0, result.stderr
        # Nur beim ersten Mal ist etwas zu sagen. Danach ist es eine gewöhnliche Installation.
        assert ("ist in main übernommen" in result.stdout) == (version == "newest")
        assert "folgt dem Zweig" not in result.stdout
        assert computer.service == Service(version, version, computer.data)
        assert _checked_out(computer) == version


def _follows_the_next_one(computer: Computer) -> None:
    """Der Zweig ist übernommen, und jemand richtet den nächsten ein, der bei ``main`` beginnt."""
    _on_a_branch(computer)
    computer.is_merged("squash")
    assert computer.run("update.sh").returncode == 0
    computer.begins_anew("next")
    computer.publish("work", branch="next")
    computer.git("fetch", "--quiet")
    computer.git("switch", "--quiet", "next")


@pytest.mark.parametrize("does", ["takes over main", "takes its work back"])
def test_a_branch_that_contains_main_is_not_merged_itself(computer: Computer, does: str) -> None:
    """Auf GitHub genügt dafür der Knopf „Update branch“. ``main`` steckt dann im Zweig, nicht
    umgekehrt, und die Maschine bekäme eine ältere Fassung als die eingerichtete. Ebenso, wenn er
    nur zurücknimmt, was er getan hat, und dann wieder so aussieht wie ``main``."""
    _follows_the_next_one(computer)
    if does == "takes over main":
        computer.publish("hotfix")
        computer.takes_over_main("next")
    else:
        computer.takes_back("next")
    computer.publish("more-work", branch="next")
    result = computer.run("update.sh")
    assert result.returncode == 0, result.stderr
    assert computer.service == Service("more-work", "more-work", computer.data)
    assert "folgt dem Zweig next." in result.stdout


@pytest.mark.parametrize("option", ["--single-branch", "--depth=1"])
def test_a_clone_of_only_one_branch_is_updated_as_well(computer: Computer, option: str) -> None:
    """``origin/main`` gibt es darin nicht. Jedes Update endete mit „bad revision“, ohne einen
    Ausweg zu nennen, und davor hätte es nie bemerkt, dass der Zweig übernommen ist."""
    computer.follows("its-own-branch")
    computer.is_cloned_with(option)
    _installed(computer)
    for version in ("newer", "newest", "even-newer"):
        if version == "newest":
            computer.is_merged("squash")
        if version != "newer":
            computer.publish(version)
        result = computer.run("update.sh")
        assert result.returncode == 0, result.stderr
        assert ("ist in main übernommen" in result.stdout) == (version == "newest")
        assert computer.service == Service(version, version, computer.data)
        assert _checked_out(computer) == version
    # Einmal eintragen genügt.
    assert computer.git("config", "--get-all", "remote.origin.fetch").count("\n") == 2


def test_an_update_that_cannot_see_main_says_what_helps(computer: Computer) -> None:
    """Etwa, weil die Platte voll ist und git sich nicht merken kann, dass es main holen soll."""
    computer.follows("its-own-branch")
    computer.is_cloned_with("--single-branch")
    before = _installed(computer).service
    computer.fails("git * config --add *")
    result = computer.run("update.sh")
    assert result.returncode != 0
    assert "Der neue Stand ließ sich nicht holen" in result.stderr
    assert (computer.service, _checked_out(computer)) == (before, "new")


@pytest.mark.parametrize("how", ["merge", "squash", "fast forward", "not at all", "no branch"])
def test_an_update_never_loses_what_someone_committed(
    computer: Computer, repository_root: Path, how: str
) -> None:
    """Beim Wechsel zu ``main`` war es weg, und es hieß „Update abgeschlossen“ (B-155)."""
    branch = "main"
    if how == "no branch":
        _installed(computer)
    else:
        _on_a_branch(computer)
        branch = "its-own-branch"
    assert computer.run("update.sh").returncode == 0
    mine = computer.has_commit_of_its_own()
    if how in ("merge", "squash", "fast forward"):
        computer.is_merged(how)
    # Gibt es nichts Neues, stört es niemanden.
    if how in ("fast forward", "not at all", "no branch"):
        result = computer.run("update.sh")
        assert result.returncode == 0, result.stderr
        assert mine.exists()
    computer.publish("newest", branch=branch if how == "not at all" else None)
    before = computer.service

    result = computer.run("update.sh")

    assert result.returncode != 0
    assert "my own mill" in result.stderr and f"unter: {_EXACTLY}" in result.stderr
    assert "update.sh: Das" not in result.stderr
    assert mine.exists()
    assert (computer.service, computer.has_window) == (before, True)
    computer.types(_exactly(repository_root, branch if how == "not at all" else "main"))
    result = computer.run("update.sh")
    assert result.returncode == 0, result.stderr
    assert computer.service == Service("newest", "newest", computer.data)


def test_an_update_says_if_its_branch_begins_anew(computer: Computer) -> None:
    """Git sagte dazu nur „diverging“. Auf dem Rechner steht noch der Stand von davor."""
    before = _on_a_branch(computer).service
    branch = computer.is_merged("squash")
    computer.begins_anew(branch)
    computer.publish("unfinished", branch=branch)
    told = " ".join(computer.run("update.sh").stderr.split())
    assert "oder der Zweig hat auf GitHub neu begonnen." in told and f"unter: {_EXACTLY}" in told
    assert (computer.service, _checked_out(computer)) == (before, "new")


def test_an_update_says_if_it_follows_a_branch(computer: Computer) -> None:
    """Nicht jedes Übernehmen ist zu erkennen, und auf dem Zweig liegt vielleicht Unfertiges."""
    _on_a_branch(computer)
    computer.publish("unfinished", branch=computer.is_merged("with more"))
    result = computer.run("update.sh")
    assert result.returncode == 0, result.stderr
    assert computer.service == Service("unfinished", "unfinished", computer.data)
    assert "folgt dem Zweig its-own-branch. Dort liegt auch" in result.stdout


@pytest.mark.parametrize("gone", ["its branch", "any branch"])
def test_an_update_names_the_way_to_main_if_it_cannot_tell(computer: Computer, gone: str) -> None:
    """Eigene Änderungen liegen dem Befehl vielleicht im Weg. Ohne ``-f`` scheiterte er daran, und
    ``update.sh`` nannte ihn wieder."""
    before = _on_a_branch(computer).service
    branch = computer.is_merged("with more")
    if gone == "its branch":
        computer.loses_branch(branch)
    else:
        computer.git("checkout", "--quiet", "--detach")
    computer.publish("newest")
    (computer.program / "version").write_text("mine\n", encoding="utf-8")
    result = computer.run("update.sh")
    assert result.returncode != 0
    said = "Den Zweig its-own-branch, dem" if gone == "its branch" else "folgt keinem Zweig."
    assert said in result.stderr
    assert (computer.service, computer.has_window) == (before, True)

    (command,) = re.findall(r"^sudo sh -c .+$", result.stderr, re.MULTILINE)
    computer.types(command)
    result = computer.run("update.sh")
    assert result.returncode == 0, result.stderr
    assert computer.service == Service("newest", "newest", computer.data)


def _exactly(repository_root: Path, branch: str) -> str:
    """Setze in den Befehl der Anleitung diesen Zweig ein."""
    (command,) = _guide(repository_root, _EXACTLY)
    return command.replace(_branch_in(command), branch)


def _branch_in(command: str) -> str:
    """Nenne den Zweig in dem Befehl. Sein Name steht darin nur einmal."""
    (branch,) = re.findall(r"zweig=(\S+);", command)
    assert command.count(branch) == 1
    return str(branch)


def test_the_guide_takes_no_version_from_before(computer: Computer, repository_root: Path) -> None:
    """# SAFETY: Mit ``main`` eingegeben, solange dort noch die Fassung von vor LP-8 steht, öffnete
    das nächste Fenster eine Seite ohne Zugang und ohne „Stopp“."""
    _on_a_branch(computer)
    with pytest.raises(subprocess.CalledProcessError):
        computer.types(_exactly(repository_root, "main"))
    assert _checked_out(computer) == "new"
    computer.git("fetch", "--quiet")
    computer.types(_exactly(repository_root, "its-own-branch"))
    assert _checked_out(computer) == "newer"


def test_nobody_is_sent_to_a_main_from_before(computer: Computer) -> None:
    """# SAFETY: Auf ``main`` steht noch die Fassung von vor LP-8. Mit ihr öffnete der Kiosk eine
    Seite ohne Zugang und ohne „Stopp“, und beide Skripte lehnten danach ab (B-155)."""
    before = _on_a_branch(computer).service
    computer.loses_branch("its-own-branch")
    result = computer.run("update.sh")
    assert result.returncode != 0
    assert "in main steht nur eine noch ältere" in result.stderr
    assert "origin/main" not in result.stderr
    assert (computer.service, _checked_out(computer)) == (before, "new")


def test_an_update_never_trusts_an_empty_script(computer: Computer, repository_root: Path) -> None:
    """# SAFETY: Jemand wechselt von Hand die Fassung, und der Strom fällt aus. Danach öffnet sich
    das Fenster wie immer. Ein leeres ``require-rest.sh`` hält jede Maschine für ruhend, und das
    nächste Update startete den Dienst mitten in der Fahrt neu (B-156)."""
    before = _installed(computer).service
    for script, activity in (("require-rest.sh", "program"), ("build.sh", "idle")):
        (computer.program / "deploy" / script).write_bytes(b"")
        computer.says(activity)
        told = " ".join(computer.run("update.sh").stderr.split())
        assert f"{script} ist leer" in told and f"unter: {_ALL_EMPTY}" in told
        assert computer.service == before
        assert not [step for step in computer.steps if step.startswith("systemctl stop")]
        for command in _guide(repository_root, _ALL_EMPTY):
            computer.types(command)
    computer.says("idle")
    assert computer.run("update.sh").returncode == 0
    assert computer.service == Service("newer", "newer", computer.data)


@pytest.mark.parametrize("since", ["LP-8", "before LP-8"])
def test_half_a_pull_by_hand_can_be_finished(
    computer: Computer, repository_root: Path, since: str
) -> None:
    """Git hat neue Dateien schon hingelegt und den Zweig noch nicht umgestellt. Dann hält es sie
    für fremde und holt nichts mehr (B-155)."""
    (exactly,) = _guide(repository_root, _EXACTLY)
    branch = _branch_in(exactly)
    if branch != "main":  # Solange die Anleitung einen Zweig nennt.
        computer.follows(branch)
    computer.publish("newer", computer.program / "deploy/update.sh")
    if since == "LP-8":
        assert computer.run("install.sh").returncode == 0
    else:
        computer.git("switch", "--quiet", "--force", "main")
        _from_before(computer)
    computer.git("fetch", "--quiet")
    for name in ("profiles/newer.toml", "deploy/build.sh", "deploy/update.sh"):
        (computer.program / name).write_bytes(b"")
    (computer.program / ".git/index.lock").write_bytes(b"")

    for command in _guide(repository_root, _ALL_EMPTY):
        computer.types(command)
    if since == "LP-8":
        told = " ".join(computer.run("update.sh").stderr.split())
        assert f"unter: {_EXACTLY}" in told
        computer.types(exactly)
        result = computer.run("update.sh")
        assert result.returncode == 0, result.stderr
    else:
        *fetching, install = _guide(repository_root, _FROM_BEFORE)
        for command in fetching[:-1]:
            computer.types(command)
        with pytest.raises(subprocess.CalledProcessError):
            computer.types(fetching[-1])
        computer.types(exactly)
        computer.types(install)
    assert computer.service == Service("newer", "newer", computer.data)
    assert _checked_out(computer) == "newer"


def test_git_of_an_older_version_is_not_swapped_in(
    computer: Computer, repository_root: Path
) -> None:
    """# SAFETY: ``reset --hard`` holte danach die alten Skripte. Der Kiosk öffnete eine Seite ohne
    Zugang und ohne „Stopp“ (B-150)."""
    computer.follows("its-own-branch")
    _installed(computer)
    clone, swap = _guide(repository_root, _UNREADABLE)
    computer.types(re.sub(r" --branch \S+", "", clone))
    head = computer.git("rev-parse", "HEAD")
    with pytest.raises(subprocess.CalledProcessError):
        computer.types(swap)
    assert computer.git("rev-parse", "HEAD") == head


@pytest.mark.parametrize("by", ["update.sh", "the guide"])
def test_what_a_power_failure_leaves_of_a_pull_by_hand_is_repaired(
    computer: Computer, repository_root: Path, by: str
) -> None:
    """Von sich aus wartet git nicht auf die Platte. Danach waren auch seine eigenen Dateien leer,
    und jedes weitere Update scheiterte mit „bad object“ (B-150)."""
    _installed(computer)
    computer.git("pull", "--quiet", "--ff-only")
    for name in ("refs/remotes/origin/main", "ORIG_HEAD", "index.lock"):
        (computer.program / ".git" / name).write_bytes(b"")
    computer.publish("newest")
    if by == "the guide":
        for command in _guide(repository_root, _ALL_EMPTY):
            computer.types(command)
        computer.git("fetch")
    result = computer.run("update.sh")
    assert result.returncode == 0, result.stderr
    assert computer.service == Service("newest", "newest", computer.data)


def test_the_guide_deletes_nothing_if_git_has_lost_its_branch(
    computer: Computer, repository_root: Path
) -> None:
    """# SAFETY: ``git reset --hard`` löschte dann das ganze Programm und meldete Erfolg (B-150)."""
    _installed(computer)
    (computer.program / ".git/refs/heads/main").write_bytes(b"")
    empty, reset, _ = _guide(repository_root, _ALL_EMPTY)
    computer.types(empty)
    with pytest.raises(subprocess.CalledProcessError):
        computer.types(reset)
    assert (computer.program / "deploy/update.sh").stat().st_size > 0
    # Dann hilft der nächste Abschnitt.
    assert f"unter: {_UNREADABLE}" in " ".join(computer.run("update.sh").stderr.split())


def test_an_old_installation_pulled_by_hand_is_on_the_disk(
    computer: Computer, repository_root: Path
) -> None:
    """Fiel der Strom kurz danach aus, waren sechs Dateien leer, auch install.sh, und das endete
    ohne ein Wort."""
    _from_before(computer)
    (computer.folder / "belongs-to-somebody").touch()
    computer.publish("newer", *(computer.program / "deploy").glob("*.sh"))
    pull, *_, install = _guide(repository_root, _FROM_BEFORE)
    assert "-c core.fsync=all" in pull
    computer.types(pull)
    computer.loses_power()
    assert _checked_out(computer) == "newer"
    computer.types(install)
    assert computer.service == Service("newer", "newer", computer.data)


def test_an_old_installation_finds_the_new_version_on_its_branch(
    computer: Computer, repository_root: Path
) -> None:
    """# SAFETY: Folgt sie ``main``, meldete ``git pull`` nur „Already up to date“. Danach lief das
    alte install.sh. Es fragt nicht, ob die Maschine ruht (B-150)."""
    pull, *switch, install = _guide(repository_root, _FROM_BEFORE)
    if switch:  # Nur, solange die Anleitung einen Zweig nennt.
        computer.follows(switch[0].split()[-3])
        computer.git("fetch", "--quiet")
        computer.git("switch", "--quiet", "--force", "main")
    before = _from_before(computer).service
    computer.types(pull)
    if switch:
        # Fiel beim Wechseln der Strom aus, liegt vielleicht schon eine neue Datei da (B-155).
        for lies_there in (False, True):
            if lies_there:
                (computer.program / "deploy/build.sh").write_bytes(b"")
            with pytest.raises(subprocess.CalledProcessError):
                computer.types(install)
            assert computer.service == before
        (computer.program / "deploy/build.sh").unlink()
        computer.types(switch[0])
    computer.types(install)
    assert computer.service == Service("new", "new", computer.data)


def test_a_note_that_nobody_can_read_does_not_stay(computer: Computer) -> None:
    """install.sh verlangte jedes Mal zuerst update.sh, und das ließ ihn liegen."""
    _installed(computer)
    (computer.program / ".half-pulled").write_bytes(b"\0" * 82)
    computer.fails("git * fetch *")
    assert computer.run("update.sh").returncode != 0
    computer.fails(None)
    result = computer.run("install.sh")
    assert result.returncode == 0, result.stderr


def test_the_message_after_a_half_pull_leads_out_of_it(computer: Computer) -> None:
    """Ist auch update.sh leer, tut es nichts und klagt nicht. Es hieß aber: „hilft update.sh“."""
    _installed(computer)
    scripts = [computer.program / "deploy" / name for name in ("update.sh", "require-rest.sh")]
    computer.publish("half", *scripts)
    _loses_power_at(computer, "git * merge *")
    assert (computer.run("update.sh").returncode, _checked_out(computer)) == (0, None)

    told = computer.run("install.sh").stderr.splitlines()
    (command,) = [line for line in told if line.startswith("sudo git ")]
    computer.types(command)

    # Der Rest ist noch halb. Das nimmt nur update.sh zurück.
    told = computer.run("install.sh").stderr
    assert "Das letzte Update kam nur halb an. Zuerst update.sh ausführen." in told
    assert computer.run("update.sh").returncode == 0
    assert _checked_out(computer) == "half"
    assert computer.run("install.sh").returncode == 0
    assert computer.service == Service("half", "half", computer.data)


def test_new_files_that_arrived_empty_are_fetched_again(computer: Computer) -> None:
    """Der neue Stand galt als ganz angekommen, sobald alles Geänderte stimmte. Was erst er
    mitbrachte, blieb leer."""
    _installed(computer)
    computer.pull_halfway(committed=True)
    (computer.program / "profiles/newer.toml").write_bytes(b"")
    assert computer.run("update.sh").returncode == 0
    assert _checked_out(computer) == "newer"


def test_a_folder_that_became_a_file_becomes_a_folder_again(computer: Computer) -> None:
    """Beim Aufräumen war die neue Datei schon wieder ein Ordner. Daran scheiterte jedes weitere
    Update."""
    _installed(computer)
    computer.publish("file", turns_into_a_file="deploy/logind")
    computer.pull_halfway(committed=False)
    # Ohne Netz bleibt es beim Zurücknehmen.
    computer.fails("git * fetch *")
    assert "lässt sich nicht zurücknehmen" not in computer.run("update.sh").stderr
    assert _checked_out(computer) == "new"
    computer.fails(None)
    assert computer.run("update.sh").returncode == 0
    assert _checked_out(computer) == "file"


@pytest.mark.parametrize("rights", [None, 0o755, 0o644], ids=["of somebody else", "755", "644"])
def test_whose_folder_it_is_does_not_matter(computer: Computer, rights: int | None) -> None:
    """Entpackt mit einer Nummer, zu der es keinen Benutzer gibt, oder von einem Stick kopiert,
    ließ er sich nicht einrichten. „Unvollständig“ war daran nichts. Und fehlte den Skripten das
    Recht, startete der Kiosk nie."""
    if rights is None:
        (computer.folder / "belongs-to-somebody").touch()
    else:
        for path in computer.git("ls-files").split():
            (computer.program / path).chmod(rights)
    _installed(computer)
    scripts = [*(computer.program / "deploy").glob("*.sh")]
    assert len(scripts) > 5 and all(os.access(script, os.X_OK) for script in scripts)
    result = computer.run("update.sh")
    assert result.returncode == 0, result.stderr
    assert _checked_out(computer) == "newer"


def test_a_complete_pull_stays_whatever_the_rights_are(computer: Computer) -> None:
    """Nur der Vermerk blieb liegen. Zurückgenommen wird davon nichts, auch ohne Netz nicht."""
    _installed(computer)
    computer.pull_halfway(committed=True)
    for path in computer.git("ls-files").split():
        (computer.program / path).chmod(0o755)
    computer.fails("git * fetch *")
    assert computer.run("update.sh").returncode != 0
    assert _checked_out(computer) == "newer"


@pytest.mark.parametrize("script", ["update.sh", "install.sh"])
def test_whoever_stopped_the_services_has_them_again(computer: Computer, script: str) -> None:
    """# SAFETY: Antwortet er nicht, raten die Skripte dazu und versprechen: „Danach laufen sie
    wieder.“ Endeten sie dann an etwas anderem, blieb die Maschine ohne Bedienung."""
    if script == "update.sh":
        before = _from_before(computer).service
    else:
        before = _installed(computer).service
        with (computer.program / "deploy/kiosk-session.sh").open("a", encoding="utf-8") as file:
            file.write("# Meins\n")
    computer.systemctl("stop", "xorian-kiosk.service", "xoriand.service")

    result = computer.run(script)

    assert result.returncode != 0
    assert computer.service == before
    assert computer.has_window


def test_own_changes_survive_the_way_back(computer: Computer) -> None:
    """Der Vermerk liegt nach dem Stromausfall noch da. Was jemand danach selbst ändert, verwarf das
    nächste Update ohne ein Wort. Und mit eigenen Änderungen davor ging danach keines mehr."""
    _installed(computer)
    mine = computer.program / "profiles/sim.toml"
    mine.write_text("mine\n", encoding="utf-8")
    _loses_power_at(computer, "git * merge *")
    also_mine = computer.program / "README.txt"
    also_mine.write_text("mine as well\n", encoding="utf-8")

    result = computer.run("update.sh")

    assert result.returncode == 0, result.stderr
    assert computer.service == Service("newer", "newer", computer.data)
    assert mine.read_text("utf-8") == "mine\n"
    assert also_mine.read_text("utf-8") == "mine as well\n"


@pytest.mark.parametrize("changed", [False, True], ids=["clean", "with own changes"])
def test_a_note_left_behind_by_a_complete_pull_takes_nothing_back(
    computer: Computer, changed: bool
) -> None:
    """Der Strom fiel nach dem Holen aus, und nur der Vermerk blieb liegen. Das nächste Update ohne
    Netz stellte die alte Fassung wieder her, und ``install.sh`` richtete sie ein."""
    _installed(computer)
    _loses_power_at(computer, "rm * */.half-pulled")
    assert (computer.program / ".half-pulled").exists()
    if changed:
        (computer.program / "profiles/sim.toml").write_text("mine\n", encoding="utf-8")

    computer.fails("git * fetch *")
    assert computer.run("update.sh").returncode != 0

    assert computer.git("show", "HEAD:version") == "newer\n"
    assert (computer.program / "version").read_text("utf-8") == "newer\n"
    assert not (computer.program / ".half-pulled").exists()


def test_as_soon_as_everything_is_there_the_note_is_gone(computer: Computer) -> None:
    """Das Bauen dauert Minuten. Änderte so lange jemand eine der neuen Dateien, gälte sie als halb
    angekommen, und das Update nähme die ganze Fassung wieder zurück."""
    _installed(computer)
    _loses_power_at(computer, "npm *")
    assert not (computer.program / ".half-pulled").exists()
    assert _checked_out(computer) == "newer"


def test_a_note_about_another_version_is_outdated(computer: Computer) -> None:
    """Inzwischen hat jemand von Hand etwas anderes geholt."""
    before, target = "1" * 40, "2" * 40
    _installed(computer)
    (computer.program / ".half-pulled").write_text(f"{before} {target}\n", encoding="utf-8")
    result = computer.run("update.sh")
    assert result.returncode == 0, result.stderr
    assert computer.service == Service("newer", "newer", computer.data)


def test_nobody_takes_the_lock_of_a_git_that_still_runs(computer: Computer) -> None:
    """Vielleicht arbeitet gerade jemand im Ordner des Programms."""
    before = _installed(computer).service
    (computer.folder / "git-runs").touch()
    lock = computer.program / ".git/index.lock"
    lock.touch()
    assert computer.run("update.sh").returncode != 0
    assert lock.exists()
    assert computer.service == before


@pytest.mark.parametrize("note", ["", "\0" * 82, "{head} 12ab"], ids=["empty", "zeros", "cut off"])
def test_a_note_that_never_reached_the_disk_is_no_note(computer: Computer, note: str) -> None:
    """So sieht sie aus, wenn der Strom ausfällt, bevor sie geschrieben ist."""
    _installed(computer)
    head = computer.git("rev-parse", "HEAD").strip()
    (computer.program / ".half-pulled").write_text(note.format(head=head), encoding="utf-8")
    result = computer.run("update.sh")
    assert result.returncode == 0, result.stderr
    assert computer.service == Service("newer", "newer", computer.data)


@pytest.mark.parametrize("which", ["first update", "second update", "the one to main"])
@pytest.mark.parametrize(
    ("name", "goes_on"),
    [
        ("profiles/sim.toml", True),
        ("profiles/my-mill.toml", True),
        # Diese beiden bringt auch die nächste Fassung mit.
        ("version", False),
        ("profiles/newest.toml", False),
    ],
)
def test_an_update_never_throws_away_what_somebody_wrote(
    computer: Computer, name: str, goes_on: bool, which: str
) -> None:
    """Steht es im Weg, scheitert das Update, und git sagt, woran."""
    if which == "the one to main":
        _on_a_branch(computer).is_merged("squash")
    else:
        _installed(computer)
    if which == "second update":
        assert computer.run("update.sh").returncode == 0
    computer.publish("newest")
    mine = computer.program / name
    mine.write_text("mine\n", encoding="utf-8")

    result = computer.run("update.sh")

    assert (result.returncode == 0) == goes_on, result.stderr
    assert goes_on or name in result.stderr
    assert mine.read_text("utf-8") == "mine\n"
    # Auch dann nicht, wenn die Platte gerade voll ist.
    computer.publish("even-newer")
    for command in ("merge", "--keep"):
        computer.fails(f"git * {command} *")
        computer.run("update.sh")
        assert mine.read_text("utf-8") == "mine\n"
    if not goes_on:
        # So sagt es die Meldung.
        assert "woanders hin kopieren und hier löschen" in " ".join(result.stderr.split())
        computer.fails(None)
        mine.unlink()
        result = computer.run("update.sh")
        assert result.returncode == 0, result.stderr
        assert computer.service == Service("even-newer", "even-newer", computer.data)


def test_an_update_tries_the_new_version_with_the_data_in_use(computer: Computer) -> None:
    result = _installed(computer).run("update.sh")
    assert result.returncode == 0, result.stderr
    (check,) = [step for step in computer.steps if step.startswith("check ")]
    assert check.startswith(f"check {computer.data} ")


def test_an_old_installation_is_never_just_updated(computer: Computer) -> None:
    """Ihr Dienst holt beim Start nicht nach, was nach einem Stromausfall vom Tausch noch fehlt."""
    before = _from_before(computer).service
    computer.publish("newer")
    result = computer.run("update.sh")
    assert result.returncode != 0
    assert "install.sh" in result.stderr
    assert computer.service == before
    assert not [step for step in computer.steps if step.startswith(("git", "npm"))]


def test_a_program_is_never_missing_after_a_half_swap(computer: Computer) -> None:
    """# SAFETY: Das alte Programm hieß schon ``.venv.old``, das neue noch ``.venv.new``. Der
    nächste Versuch hielt das für einen Tausch, der nie begann, und scheiterte dann am Netz."""
    _installed(computer)
    program, interface = computer.program / ".venv", computer.program / "ui/dist"
    for place in (program, interface):
        shutil.copytree(place, place.with_name(f"{place.name}.new"))
    program.rename(program.with_name(".venv.old"))
    (computer.program / ".committed").touch()
    computer.fails("npm *")

    assert computer.run("build.sh").returncode != 0

    computer.switch_on()
    assert computer.service == Service("new", "new", computer.data)
    assert _left_over(computer) == []


def test_a_second_try_never_swaps_the_program_below_the_old_service(computer: Computer) -> None:
    """# SAFETY: Der erste Versuch endete kurz vor den neuen Units. Der zweite tauschte zuerst das
    Programm und scheiterte dann am Netz. Nach dem Neustart fand der Kiosk seine Seite nicht."""
    before = _from_before(computer).service
    computer.fails("mv *xorian-kiosk.service.new *")
    assert computer.run("install.sh").returncode != 0
    assert (computer.program / ".committed").exists()

    computer.fails("npm *")
    assert computer.run("install.sh").returncode != 0
    computer.switch_on()
    assert computer.service == before
    computer.fails(None)
    assert computer.run("install.sh").returncode == 0
    assert computer.service == Service("new", "new", computer.data)
    assert _left_over(computer) == []


def test_a_half_swap_is_finished_before_anything_new_is_built(computer: Computer) -> None:
    """# SAFETY: Sonst gälte der Vermerk auch für die nächste Fassung, solange sie noch entsteht."""
    _installed(computer)
    interface = computer.program / "ui/dist"
    shutil.copytree(interface, interface.with_name("dist.new"))
    (interface.with_name("dist.new") / "version").write_text("swapped\n", encoding="utf-8")
    (computer.program / ".committed").touch()
    computer.fails("npm *")

    assert computer.run("build.sh").returncode != 0

    assert (interface / "version").read_text("utf-8") == "swapped\n"
    assert _left_over(computer) == []


def test_logging_out_takes_nothing_away_from_linuxcnc(computer: Computer) -> None:
    """# SAFETY: Endet die letzte Anmeldung eines Kontos, löscht logind seinen gemeinsamen Speicher.
    Zehn Sekunden nach einem Absturz der grafischen Sitzung stand die Achse mitten im Programm."""
    assert computer.run("install.sh").returncode == 0
    text = (computer.folder / "etc/systemd/logind.conf.d/xoriancnc.conf").read_text("utf-8")
    assert "\nRemoveIPC=no\n" in text
    assert "systemctl reload systemd-logind.service" in computer.steps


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


# Diese dauern am längsten und stehen deshalb am Ende.
@pytest.mark.parametrize("kind", ["power failure", "lucky power failure", "Ctrl+C", "failure"])
@pytest.mark.parametrize(
    ("script", "begin"),
    [("install.sh", _from_before), ("update.sh", _installed), ("update.sh", _merged)],
    ids=["installation over an old one", "update", "update that goes over to main"],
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
    fetches = ("git", "sync")
    changes = ("cp", "mv", "rm", "touch", "systemctl")
    numbers = [
        number
        for number, step in enumerate(trial.steps, 1)
        if step.partition(" ")[0] in (*fetches, *(changes if number > end else ()))
    ]
    assert len(numbers) > 15

    def disturbed(number: int) -> str | None:
        victim = copy(number)
        victim.disturb(number, kind)
        result = victim.run(script)
        step = victim.steps[number - 1]
        # Manches darf scheitern. Aber wem der Strom ausfällt, der endet auch.
        if "power failure" in kind:
            assert result.returncode == -signal.SIGKILL, step
            victim.switch_on()
        elif kind == "Ctrl+C" and "abgeschlossen" not in result.stdout:  # Danach kommt es zu spät.
            assert result.returncode == 128 + signal.SIGINT, step
        victim.disturb(0, None)
        if number % 2:
            victim.loses_power()  # Ein Unglück kommt selten allein.
        service = victim.service
        if service is None or service.program != service.interface or not victim.has_window:
            return f"{step}: {service}, window {victim.has_window}\n{result.stderr}"
        if victim.zero_point != "1":
            return f"{step}: Der Nullpunkt ist {victim.zero_point}."
        victim.zero_point = "2"
        again = victim.run(script)
        if again.returncode != 0 or victim.zero_point != "2" or _left_over(victim):
            return f"{step}: Danach {victim.zero_point}, {_left_over(victim)}\n{again.stderr}"
        if _checked_out(victim) != victim.service.program:
            return f"{step}: {victim.git('status', '--short')}"
        shutil.rmtree(victim.folder)
        return None

    with ThreadPoolExecutor(4) as pool:
        faults = [fault for fault in pool.map(disturbed, numbers) if fault]
    assert not faults, "\n".join(faults)
