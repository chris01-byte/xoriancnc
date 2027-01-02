"""Ein Rechner zum Ausprobieren der Installation: echte Dateien, nachgebildete Programme.

Der Strom kann bei jeder Änderung ausgehen (``power_lasts``). Danach ändert sich nichts mehr, auch
beim Aufräumen nicht, bis ihn ``boot`` wieder einschaltet.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import tarfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import IO, Any, Final

from installer.computer import Computer, Failure
from installer.host import SCREEN, SERVICE, SOCKET, UNITS
from installer.releases import CURRENT, NOTE, PROGRAM
from installer.updates import BACKUPS, DATA, Updates

REPOSITORY: Final = Path(__file__).resolve().parents[2]
SYSTEM: Final = REPOSITORY / "deploy" / "system"
CLONE: Final = "/root/xoriancnc"
URL: Final = "https://example.invalid/xoriancnc.git"
_DATA: Final = f"{DATA}/.xoriancnc"
_WAY_BACK: Final = "xorian-way-back.service"

OPERATED: Final = "idle"


class PowerFailure(BaseException):
    """Der Strom ist weg."""


@dataclass(frozen=True)
class Version:
    """Ein Stand im Repository und was mit ihm nicht stimmt."""

    number: str
    commit: str
    data_format: int = 1
    fault: str = ""
    """``build``, ``check``, ``silent``, ``control``, ``screen``, ``starting`` oder leer."""

    @property
    def name(self) -> str:
        """So heißt ihr Ordner."""
        return f"{self.number}-{self.commit[:8]}"


@dataclass
class FakeComputer(Computer):
    """Ein Ubuntu mit einem Maschinen-Service, der nur so tut."""

    root: Path
    branches: dict[str, Version]
    """Was es im Netz gibt."""
    power_lasts: int | None = None
    """Nach so vielen Änderungen ist der Strom weg."""
    activity: str = "off"
    """Was die Maschine gerade tut, sobald der Service läuft."""
    refuses_to_end: bool = False
    """Jemand hat sie im letzten Augenblick eingeschaltet."""
    has_card_power: bool = True
    has_desktop: bool = False
    has_tty: bool = True
    answers: list[bool] = field(default_factory=list)
    packages: set[str] = field(default_factory=set)
    running: dict[str, str] = field(default_factory=dict)
    """Dienste und die Version, mit der sie laufen."""
    commands: list[tuple[str, ...]] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    changes: int = 0
    clock: float = 0.0
    ubuntu_is_busy_until: float = 0.0
    """So lange holt Ubuntu selbst Updates und sperrt dabei die Pakete."""
    on_sleep: Callable[[FakeComputer], None] | None = None
    service_hangs: bool = False
    """Ein Neustart bewirkt nichts, es antwortet weiter die alte Version."""

    _before: str = ""

    def __post_init__(self) -> None:
        for place, text in {
            "/etc/os-release": 'ID=ubuntu\nVERSION_ID="26.04"\nPRETTY_NAME="Ubuntu 26.04 LTS"\n',
            "/usr/sbin/update-grub": "",
        }.items():
            self.put(place, text)
        for folder in ("/opt", "/var/lib", "/var/tmp", UNITS):
            self.path(folder).mkdir(parents=True, exist_ok=True)

    # ---- Von außen ---------------------------------------------------------------------------

    def put(self, place: str, text: str) -> None:
        """Lege eine Datei hin, ohne dass es als Änderung des Werkzeugs zählt."""
        self.path(place).parent.mkdir(parents=True, exist_ok=True)
        self.path(place).write_text(text, encoding="utf-8")

    def clone(self, branch: str = "main") -> str:
        """Lege den Ordner an, aus dem jemand installiert."""
        self._lay_out(self.branches[branch], self.path(CLONE))
        self.put(f"{CLONE}/.git/HEAD", f"{branch}\n{self.branches[branch].commit}")
        return CLONE

    def boot(self) -> None:
        """Schalte den Rechner ein. systemd startet, was eingerichtet ist."""
        self.power_lasts = None
        self.running.clear()
        self.activity = "off"
        is_set_up = self.is_there(f"{UNITS}/multi-user.target.wants/{_WAY_BACK}")
        if is_set_up and self.path(f"{PROGRAM}/way-back").is_symlink():
            Updates(self).go_back("Der Rechner ging dabei aus.", starts=False)
        self._start_all()

    def boot_until(self, changes: int) -> None:
        """Schalte ihn ein, und nach so vielen Änderungen ist der Strom wieder weg."""
        with contextlib.suppress(PowerFailure):
            self.power_lasts = self.changes + changes
            self.running.clear()
            Updates(self).go_back("Der Rechner ging dabei aus.", starts=False)

    def _start_all(self) -> None:
        for target, unit in (
            ("sockets", SOCKET),
            ("multi-user", SERVICE),
            ("multi-user", SCREEN),
        ):
            if self.is_there(f"{UNITS}/{target}.target.wants/{unit}"):
                self._start(unit)

    def operate(self) -> None:
        """Jemand richtet heute etwas ein."""
        document = self.data
        document["zero"] = "von heute"
        self.data = document

    @property
    def data(self) -> dict[str, Any]:
        """Was auf der Maschine gespeichert ist."""
        return dict(json.loads(self.path(f"{_DATA}/profiles/data.json").read_text("utf-8")))

    @data.setter
    def data(self, document: Mapping[str, Any]) -> None:
        self.put(f"{_DATA}/profiles/data.json", json.dumps(document))

    def everything(self) -> dict[str, str]:
        """Halte fest, was es gibt, um später zu vergleichen."""
        found = {}
        for path in sorted(self.root.rglob("*")):
            place = str(path.relative_to(self.root))
            if path.is_symlink():
                found[place] = f"-> {path.readlink()}"
            elif path.is_file():
                found[place] = path.read_text("utf-8", errors="replace")
        return found

    # ---- Computer ----------------------------------------------------------------------------

    def path(self, place: str) -> Path:
        # Was es schon als echten Ort gibt, bleibt: Manche Befehle nennen ihn.
        if place.startswith(str(self.root)):
            return Path(place)
        return self.root / place.lstrip("/")

    def is_there(self, place: str) -> bool:
        """Melde, ob es dort etwas gibt, und folge dabei allen Verweisen in diesem Rechner."""
        reached = "/"
        parts = [part for part in place.split("/") if part]
        for _ in range(100):
            if not parts:
                return self.path(reached).exists()
            reached = f"{reached.rstrip('/')}/{parts.pop(0)}"
            target = self.target_of(reached)
            if target is not None:
                inside = target if target.startswith("/") else f"{Path(reached).parent}/{target}"
                parts, reached = [part for part in inside.split("/") if part] + parts, "/"
        raise AssertionError(f"Im Kreis: {place}")

    def _change(self) -> None:
        if self.power_lasts is not None and self.changes >= self.power_lasts:
            raise PowerFailure
        self.changes += 1

    @contextlib.contextmanager
    def new_file(self, place: str, mode: int = 0o644) -> Iterator[IO[bytes]]:
        self._change()
        with super().new_file(place, mode) as file:
            yield file
            self._change()

    def make_folder(self, place: str, mode: int = 0o755) -> None:
        if not self.path(place).is_dir():
            self._change()
        super().make_folder(place, mode)

    def link(self, place: str, target: str) -> None:
        self._change()
        super().link(place, target)

    def move(self, place: str, target: str) -> None:
        self._change()
        super().move(place, target)

    def remove(self, place: str) -> None:
        path = self.path(place)
        if not path.exists() and not path.is_symlink():
            return
        self._change()
        if path.is_dir() and not path.is_symlink():
            # Ein Ordner verschwindet nicht auf einmal, und in welcher Reihenfolge, weiß niemand.
            # Hier bleibt bis zuletzt, was ihn vollständig aussehen ließe.
            for entry in path.iterdir():
                if entry.name not in {NOTE, "version.json"}:
                    shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
            self._change()
        super().remove(place)

    def sync(self) -> None:
        self._change()

    def free_megabytes(self, place: str) -> int:
        return 5000

    def now(self) -> float:
        return self.clock

    def date(self) -> datetime:
        self.clock += 1.0
        return datetime(2027, 1, 2) + timedelta(seconds=self.clock)

    @staticmethod
    def _onto_the_disk(descriptor: int) -> None:
        """Nicht wirklich: Hier geht es nur um die Reihenfolge, und die prüft ``_change``."""

    def sleep(self, seconds: float) -> None:
        self.clock += seconds
        assert self.clock < 24 * 3600.0, "Hier wartet jemand ohne Ende."
        if self.on_sleep is not None:
            self.on_sleep(self)

    def say(self, text: str) -> None:
        self.said.append(text)

    def is_locked(self, place: str) -> bool:
        assert place.startswith("/var/"), place
        return self.clock < self.ubuntu_is_busy_until

    def asks(self, question: str) -> bool:
        self.said.append(question)
        return self.answers.pop(0) if self.answers else False

    @contextlib.contextmanager
    def alone(self) -> Iterator[None]:
        yield

    @contextlib.contextmanager
    def undisturbed(self) -> Iterator[None]:
        yield

    def health(self) -> Mapping[str, Any] | None:
        version = self._version_of(self.running.get(SERVICE))
        if version is None or version.fault == "silent":
            return None
        state = "connected" if self.has_card_power else "failed"
        if version.fault in {"control", "starting"}:
            state = {"control": "failed", "starting": "starting"}[version.fault]
        has_window = SCREEN in self.running and version.fault != "screen"
        return {
            "release": version.name,
            "linuxcnc": state,
            "cause": "Die Steuerung ist kaputt." if state == "failed" else None,
            "activity": self.activity if state == "connected" else state,
            "has_screen": has_window,
        }

    def run(
        self,
        *command: str,
        folder: str | None = None,
        environment: Mapping[str, str] | None = None,
        output: IO[bytes] | None = None,
        source: IO[bytes] | None = None,
        shows: bool = False,
    ) -> str:
        self.commands.append(command)
        match command:
            case ("uname", "-m"):
                return "x86_64\n"
            case ("uname", "-r"):
                return "7.0.0-56-realtime\n"
            case ("systemctl", *rest):
                return self._systemctl(rest)
            case ("runuser", "-u", "xorian", "--", "env", _home, python, "-m", "xoriand", *asked):
                return self._ask_service(python, asked, output, source)
            case ("nice", *rest):
                # Nach „env“ kommen zwei Angaben und dann der eigentliche Befehl.
                return self._build(rest[rest.index("env") + 3 :])
            case ("git", *rest):
                return self._git(rest)
            case ("bash", "-c", script):
                return self._copy(script)
            case ("dpkg-query", *_, package):
                if package not in self.packages:
                    raise Failure("no packages found")
                return "install ok installed"
            case ("apt-get" | "dpkg", *_) if self.clock < self.ubuntu_is_busy_until:
                raise Failure("Could not get lock. It is held by process 1234 (unattended-upgr)")
            case ("apt-get", "install", *rest):
                for package in rest:
                    if not package.startswith("-"):
                        self._change()
                        self.packages.add(package)
            case ("python3", "-m", "venv", *_, place):
                self._change()
                self.put(f"{place}/bin/python", "")
            case ("cp", "-r", origin, place):
                self._change()
                shutil.copytree(self.path(origin), self.path(place))
            case _:
                self._change()
        return ""

    # ---- Die Programme -------------------------------------------------------------------------

    def _systemctl(self, arguments: list[str]) -> str:
        match arguments:
            case ["is-active", "--quiet", "display-manager.service"]:
                if not self.has_desktop:
                    raise Failure("inactive")
            case ["is-active", "--quiet", unit]:
                if unit not in self.running:
                    raise Failure("inactive")
            case ["list-units", *_]:
                return "xorian-machine@1.service" if "linuxcnc" in self.running else ""
            case ["kill", "--signal=SIGUSR1", "--kill-whom=main", unit]:
                self._change()
                if self.activity == "off" and not self.refuses_to_end:
                    self._stop(unit)
            case ["show", "--property=LoadState", "--value", unit]:
                return "loaded\n" if self._knows(unit) else "not-found\n"
            case ["stop", unit]:
                if not self._knows(unit):
                    raise Failure(f"Failed to stop {unit}: Unit {unit} not loaded.")
                self._change()
                self._before = self.running.get(SERVICE, "")
                self._stop(unit)
            case ["disable", "--now", unit]:
                self._change()
                self._stop(unit)
                self.path(f"{UNITS}/multi-user.target.wants/{unit}").unlink(missing_ok=True)
            case ["restart", "systemd-journald.service"]:
                self._change()
            case ["restart", *_, unit]:
                self._change()
                if unit == SERVICE and self.service_hangs:
                    self.running[SERVICE] = self._before
                else:
                    self._stop(unit)
                    self._start(unit)
            case ["set-default", _]:
                self._change()
                self.has_desktop = False
            case ["daemon-reload"]:
                self._change()
            case _:
                raise AssertionError(f"Unbekannt: systemctl {arguments}")
        return ""

    def _knows(self, unit: str) -> bool:
        """Wie systemd: Ein Verweis ins Leere ist keine Unit."""
        return unit in self.running or self.is_there(f"{UNITS}/{unit}")

    def _stop(self, unit: str) -> None:
        self.running.pop(unit, None)
        if unit == SERVICE:
            self.running.pop("linuxcnc", None)
            self.activity = "off"

    def _start(self, unit: str) -> None:
        # Wohin die Unit zeigt, dort muss es sie auch geben.
        assert self.is_there(f"{UNITS}/{unit}"), unit
        name = self.target_of(CURRENT)
        version = self._version_of(name)
        assert version is not None, name
        folder = f"{PROGRAM}/{name}"
        for needed in (".venv/bin/python", "ui/dist/index.html", "deploy/xoriancnc"):
            assert self.path(f"{folder}/{needed}").exists(), needed
        self.running[unit] = version.name
        if unit == SERVICE and version.fault != "silent":
            self._migrate(version)
            if version.fault != "control":
                self.running["linuxcnc"] = version.name

    def _migrate(self, version: Version) -> None:
        if not self.path(f"{_DATA}/profiles/data.json").exists():
            self.data = {"format": version.data_format, "zero": "vom ersten Tag"}
        document = self.data
        assert document["format"] <= version.data_format, "Diese Daten versteht die Version nicht."
        self.data = {**document, "format": version.data_format}

    def _ask_service(
        self, python: str, asked: list[str], output: IO[bytes] | None, source: IO[bytes] | None
    ) -> str:
        version = self._version_of(Path(python).parents[2].name)
        assert version is not None
        assert self.path(python).exists()
        staged = f"{_DATA}/restore.json"
        match asked:
            case ["--check"]:
                if version.fault == "check":
                    raise Failure("Das Profil passt nicht.")
            case ["--backup", "-"]:
                assert output is not None
                output.write(json.dumps(self.data).encode())
            case ["--restore-check", "-"]:
                assert source is not None
                document = json.loads(_data_in(source.read()))
                if document["format"] > version.data_format:
                    raise Failure("Diese Sicherung stammt aus einer neueren Version.")
                self._change()
                self.put(staged, json.dumps(document))
                return "Zurück kommen alle Daten."
            case ["--restore-now"]:
                self._change()
                self.data = json.loads(self.path(staged).read_text("utf-8"))
                self.path(staged).unlink()
                return "Alle Daten sind zurück."
            case _:
                raise AssertionError(asked)
        return ""

    def _build(self, command: list[str]) -> str:
        self._change()
        if command[0] == "npm" and command[-1] == "build":
            version = self._version_in(self.path(command[2]).parent)
            if version.fault == "build":
                raise Failure("„npm“ ist gescheitert", "Typfehler in main.tsx")
            self.put(f"{command[2]}/dist/index.html", version.name)
        return ""

    def _git(self, arguments: list[str]) -> str:
        if arguments[0] == "-c":
            arguments = arguments[2:]
        folder, rest = self.path(arguments[1]), arguments[2:]
        match rest:
            case ["fetch", *_, url, reference]:
                assert url == URL
                branch = reference.partition(":")[2].removeprefix("refs/heads/")
                if branch not in self.branches:
                    raise Failure(f"couldn't find remote ref {branch}")
                self._change()
            case ["show", asked]:
                branch = asked.partition(":")[0].removeprefix("refs/heads/")
                return _version_file(self.branches[branch])
            case ["checkout", "--quiet", branch]:
                self._change()
                self._lay_out(self.branches[branch], folder)
                self.put(f"{folder}/.git/HEAD", f"{branch}\n{self.branches[branch].commit}")
            case ["rev-parse", "HEAD"]:
                return (folder / ".git/HEAD").read_text("utf-8").split("\n")[1]
            case ["symbolic-ref", *_]:
                return (folder / ".git/HEAD").read_text("utf-8").split("\n")[0]
            case ["remote", "get-url", "origin"]:
                return URL
            case ["init", "--quiet"]:
                self._change()
            case _:
                raise AssertionError(rest)
        return ""

    def _copy(self, script: str) -> str:
        found = re.search(r"-C '([^']+)' archive (\w+) \| tar -C '([^']+)' -x", script)
        assert found is not None, script
        self._change()
        self._lay_out(self._by_commit(found[2]), Path(found[3]))
        return ""

    # ---- Die Versionen -------------------------------------------------------------------------

    def _lay_out(self, version: Version, folder: Path) -> None:
        for place, text in {
            "service/src/xoriand/__init__.py": _version_file(version),
            "service/src/core/backup.py": f"DATA_FORMAT: Final = {version.data_format}\n",
            "deploy/xoriancnc": version.name,
            "ui/package.json": "{}",
            "version.json": json.dumps(version.__dict__),
        }.items():
            (folder / place).parent.mkdir(parents=True, exist_ok=True)
            (folder / place).write_text(text, encoding="utf-8")
        (folder / "deploy/system").mkdir(exist_ok=True)
        for path in SYSTEM.iterdir():
            text = path.read_text("utf-8")
            if path.name == _WAY_BACK:
                text += f"# {version.name}\n"
            (folder / "deploy/system" / path.name).write_text(text, encoding="utf-8")

    def _by_commit(self, commit: str) -> Version:
        for path in (CLONE, f"{PROGRAM}/.fetched"):
            file = self.path(f"{path}/version.json")
            if file.exists():
                version = Version(**json.loads(file.read_text("utf-8")))
                if version.commit == commit:
                    return version
        raise AssertionError(commit)

    @staticmethod
    def _version_in(folder: Path) -> Version:
        return Version(**json.loads((folder / "version.json").read_text("utf-8")))

    def _version_of(self, name: str | None) -> Version | None:
        if name is None:
            return None
        return self._version_in(self.path(f"{PROGRAM}/{name}"))


def _data_in(backup: bytes) -> bytes:
    """Lies die Daten aus einer Sicherung, auch aus einem Archiv."""
    if not backup.startswith(b"\x1f\x8b"):
        return backup
    with tarfile.open(fileobj=io.BytesIO(backup)) as archive:
        file = archive.extractfile("data.json")
        assert file is not None
        return file.read()


def _version_file(version: Version) -> str:
    return f'__version__ = "{version.number}"\n'


def backups_on(computer: FakeComputer) -> list[dict[str, Any]]:
    """Lies alle Sicherungen auf diesem Rechner."""
    folder = computer.path(BACKUPS)
    return [json.loads(path.read_text("utf-8")) for path in sorted(folder.glob("*.tar.gz"))]
