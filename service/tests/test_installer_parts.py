"""Die Teile der Installation, die ``fake_computer`` nur nachbildet, hier am echten Rechner."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.metadata import distribution
from pathlib import Path

import pytest
from installer import card_port, cli, computer, source
from installer.computer import Computer, Failure
from installer.source import Source
from installer.updates import Updates
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from tests.fake_computer import FakeComputer, Version

# ---- Dateien -----------------------------------------------------------------------------------


def test_a_file_is_on_the_disk_before_it_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SAFETY: Sonst wäre sie nach einem Stromausfall leer und gälte trotzdem."""
    order: list[str] = []
    replace, sync = Path.replace, os.fsync
    monkeypatch.setattr(os, "fsync", lambda number: order.append("sync") or sync(number))
    monkeypatch.setattr(
        Path, "replace", lambda self, target: order.append("replace") or replace(self, target)
    )
    place = str(tmp_path / "neuer Ordner/datei")

    Computer().write(place, "äöü", 0o600)
    Computer().link(str(tmp_path / "verweis"), "datei")

    assert order == ["sync", "replace", "sync", "replace", "sync"]
    assert Path(place).read_text("utf-8") == "äöü"
    assert Path(place).stat().st_mode & 0o777 == 0o600
    assert Computer().target_of(str(tmp_path / "verweis")) == "datei"


def test_half_a_file_never_counts(tmp_path: Path) -> None:
    place = tmp_path / "sicherung"
    place.write_text("von gestern", encoding="utf-8")

    with pytest.raises(OSError, match="voll"), Computer().new_file(str(place)) as file:
        file.write(b"halb")
        raise OSError("voll")

    assert [path.name for path in tmp_path.iterdir()] == ["sicherung"]
    assert place.read_text("utf-8") == "von gestern"


def test_removing_a_link_leaves_what_it_points_to(tmp_path: Path) -> None:
    (tmp_path / "version").mkdir()
    (tmp_path / "version/datei").touch()
    (tmp_path / "current").symlink_to("version")

    Computer().remove(str(tmp_path / "current"))
    Computer().remove(str(tmp_path / "gibt es nicht"))

    assert (tmp_path / "version/datei").exists()
    Computer().remove(str(tmp_path / "version"))
    assert list(tmp_path.iterdir()) == []


def test_nothing_is_moved_over_something_else(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()

    with pytest.raises(Failure, match="gibt es schon"):
        Computer().move(str(tmp_path / "a"), str(tmp_path / "b"))

    assert (tmp_path / "a").exists()


# ---- Programme ---------------------------------------------------------------------------------


def test_a_program_that_fails_says_why() -> None:
    computer = Computer()

    with pytest.raises(Failure, match="kein Platz") as on_error:
        computer.run("sh", "-c", "echo kein Platz >&2; exit 1")
    with pytest.raises(Failure, match="Typfehler"):
        computer.run("sh", "-c", "echo Typfehler; exit 2")
    with pytest.raises(Failure, match=r"„false“ ist gescheitert\.$"):
        computer.run("false")

    assert on_error.value.said == "kein Platz"
    assert computer.succeeds("true")
    assert not computer.succeeds("false")
    assert not computer.succeeds("dieses-programm-gibt-es-nicht")
    assert computer.run("pwd") == "/\n", "Wo jemand steht, kann gerade weg sein."


def test_what_goes_in_and_comes_out_stays_as_it_is(tmp_path: Path) -> None:
    data = bytes(range(256)) * 1000
    (tmp_path / "hinein").write_bytes(data)

    with (tmp_path / "hinein").open("rb") as source, (tmp_path / "hinaus").open("wb") as output:
        said = Computer().run("cat", source=source, output=output)

    assert (tmp_path / "hinaus").read_bytes() == data
    assert said == ""


def test_only_one_installs_at_a_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("installer.computer._LOCK", str(tmp_path / "lock"))

    with (
        Computer().alone(),
        pytest.raises(Failure, match="läuft schon"),
        Computer().alone(),
    ):
        pytest.fail("Zwei zugleich")
    with Computer().alone():
        pass


def test_it_sees_the_lock_of_another_program(tmp_path: Path) -> None:
    """So sperren apt und dpkg: mit fcntl und nicht mit flock."""
    place = tmp_path / "lock-frontend"
    assert not Computer().is_locked(str(place))
    script = (
        "import fcntl, sys; lock = open(sys.argv[1], 'w'); fcntl.lockf(lock, fcntl.LOCK_EX);"
        " print('da', flush=True); sys.stdin.read()"
    )
    with subprocess.Popen(
        [sys.executable, "-c", script, str(place)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as other:
        assert other.stdout is not None and other.stdin is not None
        other.stdout.readline()
        assert Computer().is_locked(str(place))
        other.stdin.close()
    assert not Computer().is_locked(str(place))


def test_a_closed_terminal_does_not_stop_a_trial() -> None:
    """SAFETY: Mittendrin aufzuhören ließe die Maschine ohne Service zurück."""
    code = (
        "import os, signal, sys\n"
        "from installer.computer import Computer\n"
        "with Computer().undisturbed():\n"
        "    for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):\n"
        "        os.kill(os.getpid(), number)\n"
        "    print('weiter')\n"
        "os.kill(os.getpid(), signal.SIGTERM)\n"
        "print('danach nicht mehr')\n"
    )
    result = subprocess.run(
        ["python3", "-c", code],
        env={**os.environ, "PYTHONPATH": str(Path(cli.__file__).parents[1])},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == -15
    assert result.stdout.count("nicht mehr abbrechen") == 3
    # Wann Python ein Signal behandelt, entscheidet es selbst, das letzte auch erst danach.
    assert "weiter" in result.stdout.splitlines()
    assert "danach nicht mehr" not in result.stdout


def test_it_goes_on_if_nobody_listens_any_more() -> None:
    """SAFETY: Das Terminal ist zu. Ein Fehler beim Ausgeben beendete sonst die Probezeit."""
    code = (
        "import sys\n"
        "from installer.computer import Computer\n"
        "sys.stdin.readline()\n"
        "for _ in range(3):\n"
        "    Computer().say('x' * 100_000)\n"
        "print('weiter', file=sys.stderr)\n"
    )
    process = subprocess.Popen(
        ["python3", "-c", code],
        env={**os.environ, "PYTHONPATH": str(Path(cli.__file__).parents[1])},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None
    process.stdout.close()

    _, said = process.communicate(b"los\n", timeout=20)

    assert said == b"weiter\n"
    assert process.returncode == 0


@pytest.mark.parametrize("status", [200, 503])
def test_the_service_is_asked_directly(status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ein Proxy für das Internet hat damit nichts zu tun, und 503 ist auch eine Antwort."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(status)
            self.end_headers()
            self.wfile.write(b'{"release": "0.15.0"}')

        def log_message(self, format: str, *args: object) -> None:
            return

    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        monkeypatch.setattr(computer, "HEALTH", f"http://127.0.0.1:{server.server_port}/")
        threading.Thread(target=server.handle_request, daemon=True).start()
        assert Computer().health() == {"release": "0.15.0"}
    assert Computer().health() is None


def test_without_a_person_the_answer_is_no() -> None:
    result = subprocess.run(
        ["python3", "-c", "from installer.computer import Computer; print(Computer().asks('?'))"],
        env={**os.environ, "PYTHONPATH": str(Path(cli.__file__).parents[1])},
        input="j\n",
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout == "False\n"


# ---- Woher die Versionen kommen, mit echtem git --------------------------------------------------


class Repository:
    """Ein Repository, aus dem sich die Installation bedient."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir()
        self.git("init", "--quiet", "--initial-branch=main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")

    def git(self, *arguments: str) -> str:
        """Führe git aus."""
        return subprocess.run(
            ["git", "-C", str(self.folder), *arguments], capture_output=True, text=True, check=True
        ).stdout.strip()

    def release(self, number: str, branch: str = "main") -> str:
        """Lege auf einem Zweig eine Version ab und nenne ihren Stand."""
        known = self.git("branch", "--list", branch)
        if self.git("rev-list", "--all", "--count") != "0":
            self.git("checkout", "--quiet", *([] if known else ["-b"]), branch)
        file = self.folder / "service/src/xoriand/__init__.py"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f'"""Paket."""\n\n__version__ = "{number}"\n', encoding="utf-8")
        self.git("add", "--all")
        self.git("commit", "--quiet", "--allow-empty", "--message", number)
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def repository(tmp_path: Path) -> Repository:
    return Repository(tmp_path / "netz")


def test_the_newest_version_arrives_without_its_history(
    repository: Repository, tmp_path: Path
) -> None:
    repository.release("0.14.0")
    commit = repository.release("0.15.0")
    target = tmp_path / "geholt"

    tree = source.fetch(Computer(), Source(f"file://{repository.folder}"), str(target))

    assert (tree.version, tree.commit, tree.source.branch) == ("0.15.0", commit, "main")
    assert '"0.15.0"' in (target / "service/src/xoriand/__init__.py").read_text("utf-8")
    count = subprocess.run(
        ["git", "-C", str(target), "rev-list", "--count", "HEAD"], capture_output=True, text=True
    )
    assert count.stdout.strip() == "1"


@pytest.mark.parametrize(
    ("main", "branch", "follows"),
    [
        ("0.14.0", "0.15.0", "neu/teil-1"),
        ("0.15.0", "0.15.0", "main"),
        ("0.16.0", "0.15.0", "main"),
        ("0.9.0", "0.10.0", "neu/teil-1"),  # Als Zahlen verglichen, nicht als Text.
    ],
)
def test_it_goes_over_to_main_as_soon_as_everything_is_there(
    repository: Repository, tmp_path: Path, main: str, branch: str, follows: str
) -> None:
    repository.release(main)
    repository.release(branch, "neu/teil-1")
    where = Source(str(repository.folder), "neu/teil-1")

    tree = source.fetch(Computer(), where, str(tmp_path / "geholt"))

    assert tree.source == Source(str(repository.folder), follows)
    assert tree.version == (main if follows == "main" else branch)


def test_a_branch_that_is_gone_leads_to_main(repository: Repository, tmp_path: Path) -> None:
    repository.release("0.15.0")

    tree = source.fetch(
        Computer(), Source(str(repository.folder), "gab/es"), str(tmp_path / "geholt")
    )

    assert tree.source.branch == "main"


def test_a_repository_out_of_reach_says_so(tmp_path: Path) -> None:
    with pytest.raises(Failure, match="Fehlt das Netz"):
        source.fetch(Computer(), Source(str(tmp_path / "nirgends")), str(tmp_path / "geholt"))


def test_a_clone_knows_where_it_came_from(repository: Repository, tmp_path: Path) -> None:
    repository.release("0.15.0")
    commit = repository.release("0.16.0", "neu/teil-1")
    clone = tmp_path / "ordner mit leerzeichen"
    subprocess.run(
        ["git", "clone", "--quiet", "--branch=neu/teil-1", str(repository.folder), str(clone)],
        check=True,
    )

    tree = source.here(Computer(), str(clone))

    assert (tree.version, tree.commit) == ("0.16.0", commit)
    assert tree.source == Source(str(repository.folder), "neu/teil-1")


def test_an_unpacked_archive_is_known_by_its_content(
    repository: Repository, tmp_path: Path
) -> None:
    """Auf GitHub lässt sich der Ordner auch ohne git herunterladen."""
    repository.release("0.15.0")
    folders = [tmp_path / name for name in ("eins", "zwei")]
    for folder in folders:
        folder.mkdir()
        subprocess.run(
            f"git -C '{repository.folder}' archive main | tar -x -C '{folder}'",
            shell=True,
            check=True,
        )
    (folders[1] / "neu").touch()

    first, second = (source.here(Computer(), str(folder)) for folder in folders)

    assert first.version == second.version == "0.15.0"
    assert first.commit != second.commit
    assert first.source == Source()


def test_a_folder_without_the_program_is_refused(tmp_path: Path) -> None:
    with pytest.raises(Failure, match="kein vollständiges XorianCNC"):
        source.here(Computer(), str(tmp_path))


@pytest.mark.parametrize(
    "note",
    [None, "", "kaputt", "[]", '{"url": "u"}', '{"url": "u", "branch": "--upload-pack=x"}'],
)
def test_a_note_that_says_nothing_leads_to_main(tmp_path: Path, note: str | None) -> None:
    computer = FakeComputer(tmp_path, {"main": Version("0.15.0", "a" * 40)})
    if note is not None:
        computer.put("/etc/xoriancnc/source.json", note)

    assert source.remembered(computer).branch == "main"


# ---- Fremde Bausteine ----------------------------------------------------------------------------


def test_what_comes_onto_the_machine_has_a_fixed_version(
    repository_root: Path, tmp_path: Path
) -> None:
    """Sonst träfe eine unverträgliche neue Fassung zuerst die Maschine und nicht den Test."""
    text = (repository_root / "service" / "constraints.txt").read_text("utf-8")
    pins = [Requirement(line) for line in text.splitlines() if line and not line.startswith("#")]
    fixed = {canonicalize_name(pin.name): pin for pin in pins if _holds(pin)}
    needed, waiting = set[str](), ["xoriand"]
    while waiting:
        for line in distribution(waiting.pop()).requires or ():
            requirement = Requirement(line)
            name = canonicalize_name(requirement.name)
            if _holds(requirement) and name not in needed:
                needed.add(name)
                waiting.append(name)
                (version,) = fixed[name].specifier
                assert version.operator == "=="
                assert requirement.specifier.contains(version.version), line
    assert needed <= set(fixed)

    fake = FakeComputer(tmp_path, {"main": Version("0.15.0", "a" * 40)})
    Updates(fake).install(fake.clone(), "", has_realtime_kernel=True)
    (wheel,) = [command for command in fake.commands if "wheel" in command]
    constraints = Path(wheel[wheel.index("--constraint") + 1])
    assert constraints.parts[-2:] == ("service", "constraints.txt")


def _holds(requirement: Requirement) -> bool:
    return requirement.marker is None or requirement.marker.evaluate({"extra": ""})


# ---- Der Anschluss für die Karte -----------------------------------------------------------------


class Ports(FakeComputer):
    """Ein Rechner mit Netzwerkanschlüssen."""

    listed: list[dict[str, object]]

    def add(
        self, name: str, address: str = "", *, cable: bool = True, kind: str = "device"
    ) -> None:
        """Baue einen Anschluss ein."""
        if not hasattr(self, "listed"):
            self.listed = []
        self.put(f"/sys/class/net/{name}/{kind}", "")
        if kind == "wireless":
            self.put(f"/sys/class/net/{name}/device", "")
        found = [{"family": "inet6", "local": "fe80::1", "prefixlen": 64}]
        if address:
            local, length = address.split("/")
            found.append({"family": "inet", "local": local, "prefixlen": int(length)})  # type: ignore[dict-item]
        self.listed.append(
            {
                "ifname": name,
                "address": "00:60:1b:00:00:01",
                "flags": ["UP", "LOWER_UP"] if cable else ["UP"],
                "addr_info": found,
            }
        )

    def run(self, *command: str, **rest: object) -> str:
        if command[0] == "ip":
            return json.dumps(self.listed)
        return super().run(*command, **rest)  # type: ignore[arg-type]


@pytest.fixture
def ports(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Ports:
    monkeypatch.setattr(card_port, "_ask_for_name", lambda _: "Karte 7i95")
    computer = Ports(tmp_path, {})
    computer.add("enp1s0", "192.168.178.20/24")
    computer.add("enp2s0", cable=False)
    computer.add("wlp3s0", "192.168.178.21/24", kind="wireless")
    computer.add("lo", "127.0.0.1/8", kind="virtual")
    return computer


def test_only_sockets_for_a_cable_are_offered(ports: Ports) -> None:
    found = card_port.ports_of(ports)

    assert [port.name for port in found] == ["enp1s0", "enp2s0"]
    assert found[0].told == (
        "enp1s0 (00:60:1b:00:00:01), Kabel steckt, benutzt als 192.168.178.20/24"
    )
    assert found[1].told == "enp2s0 (00:60:1b:00:00:01), kein Kabel"


def test_the_port_gets_an_address_next_to_the_card(ports: Ports) -> None:
    said = card_port.set_up(ports, "192.168.1.121", lambda found: found[1])

    assert said == "Unter 192.168.1.121 meldet sich eine Karte 7i95."
    settings = ports.read("/etc/netplan/60-xoriancnc-card.yaml") or ""
    assert "    enp2s0:\n      dhcp4: false\n" in settings
    assert "addresses: [192.168.1.1/24]" in settings
    assert "optional: true" in settings, "Sonst wartet der Start auf eine Karte ohne Strom."
    assert ports.path("/etc/netplan/60-xoriancnc-card.yaml").stat().st_mode & 0o777 == 0o600
    assert ("netplan", "apply") in ports.commands


def test_the_card_never_gets_its_own_address_twice(ports: Ports) -> None:
    card_port.set_up(ports, "10.10.10.1", lambda found: found[1])

    assert "[10.10.10.2/24]" in (ports.read("/etc/netplan/60-xoriancnc-card.yaml") or "")


@pytest.mark.parametrize("address", ["192.168.1.30/24", "192.168.0.5/16"])
def test_two_networks_with_the_same_range_are_refused(ports: Ports, address: str) -> None:
    """SAFETY: Sonst findet der Rechner die Karte nur manchmal, auch mitten im Programm."""
    ports.listed.clear()
    ports.add("enp1s0", address)
    ports.add("enp2s0")

    with pytest.raises(Failure, match=r"enp1s0 benutzt schon.*10\.10\.10\.10"):
        card_port.set_up(ports, "192.168.1.121", lambda found: found[1])

    assert ports.read("/etc/netplan/60-xoriancnc-card.yaml") is None
    assert ("netplan", "apply") not in ports.commands


def test_a_card_without_power_is_no_failure(ports: Ports, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(card_port, "_ask_for_name", lambda _: None)

    said = card_port.set_up(ports, "192.168.1.121", lambda found: found[1])

    assert "ist eingerichtet" in said
    assert "Hat sie Strom" in said


@pytest.mark.parametrize("card", ["karte", "192.168.1", "fe80::1", "192.168.1.121/24"])
def test_something_else_than_an_address_is_refused(ports: Ports, card: str) -> None:
    with pytest.raises(Failure, match="keine Adresse"):
        card_port.set_up(ports, card, lambda found: found[0])


def test_a_computer_without_a_socket_says_so(tmp_path: Path) -> None:
    computer = Ports(tmp_path, {})
    computer.add("lo", "127.0.0.1/8", kind="virtual")

    with pytest.raises(Failure, match="keinen Netzwerkanschluss"):
        card_port.set_up(computer, "192.168.1.121", lambda found: found[0])


# ---- Die Befehle -------------------------------------------------------------------------------


@pytest.fixture
def as_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("installer.cli.os.geteuid", lambda: 0)


def test_without_rights_nothing_begins(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setattr("installer.cli.os.geteuid", lambda: 1000)

    assert cli.main(["update"], FakeComputer(tmp_path, {})) == 1

    assert "sudo xoriancnc" in capsys.readouterr().err


@pytest.mark.usefixtures("as_root")
def test_every_command_says_if_nothing_is_installed(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    for command in ("status", "update", "rollback", "backup", "show-link", "restore x"):
        assert cli.main(command.split(), FakeComputer(tmp_path, {})) == 1
        assert "noch nicht installiert" in capsys.readouterr().err, command


@pytest.mark.usefixtures("as_root")
def test_the_commands_from_the_installation_to_the_way_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    computer = FakeComputer(tmp_path / "rechner", {"main": Version("0.15.0", "a" * 40)})
    monkeypatch.setattr(
        "installer.cli.Path.resolve",
        lambda self: (
            computer.path("/root/xoriancnc/deploy/installer/cli.py")
            if self.name == "cli.py"
            else self.absolute()
        ),
    )
    computer.clone()

    def tell(*arguments: str) -> str:
        computer.said.clear()
        assert cli.main(arguments, computer) == 0, capsys.readouterr().err
        return "\n".join(computer.said)

    assert "Version 0.15.0-aaaaaaaa" in tell("install")
    told = tell("status")
    for line in ("0.15.0-aaaaaaaa", "Davor:         keine", "bereit", "verbunden", "ja", "keine"):
        assert line in told
    assert "nichts Neues" in tell("update")
    computer.branches["main"] = Version("0.16.0", "b" * 40)
    assert "Jetzt läuft Version 0.16.0-bbbbbbbb." in tell("update")
    assert "läuft wieder Version 0.15.0-aaaaaaaa" in tell("rollback")
    stick = tmp_path / "stick"
    stick.mkdir()
    assert f"Und dort: {stick}/2027-" in tell("backup", str(stick))
    computer.answers = [True]
    backup = computer.path("/var/backups/xoriancnc")
    newest = sorted(path.name for path in backup.iterdir())[-1]
    assert "Alle Daten sind zurück." in tell("restore", f"/var/backups/xoriancnc/{newest}")


@pytest.mark.usefixtures("as_root")
@pytest.mark.parametrize("switched_on", ["before", "while choosing"])
def test_the_network_of_the_card_changes_only_with_the_machine_off(
    ports: Ports,
    switched_on: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SAFETY: netplan baut die Anschlüsse neu auf. Mitten in der Fahrt verstummte so die Karte."""
    ports.branches["main"] = Version("0.15.0", "a" * 40)
    Updates(ports).install(ports.clone(), "", has_realtime_kernel=True)
    ports.activity = "program" if switched_on == "before" else "off"

    def choose(found: list[card_port.Port]) -> card_port.Port:
        assert switched_on == "while choosing"
        ports.activity = "idle"
        return found[1]

    monkeypatch.setattr(cli, "_choose_port", choose)

    assert cli.main(["card-port"], ports) == 1

    assert "nicht ausgeschaltet" in capsys.readouterr().err
    assert ("netplan", "apply") not in ports.commands
    assert ports.read("/etc/netplan/60-xoriancnc-card.yaml") is None


@pytest.mark.usefixtures("as_root")
def test_whoever_breaks_off_hears_only_what_is_true(
    ports: Ports, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Pakete sind dann vielleicht schon da, und der Anschluss ist eingerichtet."""

    def interrupted(_: str) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_choose_port", lambda found: found[1])
    monkeypatch.setattr(card_port, "_ask_for_name", interrupted)

    assert cli.main(["card-port"], ports) == 130

    assert ("netplan", "apply") in ports.commands
    said = capsys.readouterr().err
    assert "Abgebrochen" in said
    assert "Geändert ist nichts" not in said
