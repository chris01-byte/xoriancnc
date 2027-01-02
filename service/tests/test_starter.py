"""Der Starter unter dem Konto von LinuxCNC (ADR-0033), mit nachgebildetem LinuxCNC."""

from __future__ import annotations

import json
import os
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from api.schemas import ApiSchemaValidator
from config.profile import load_profile
from core.errors import SimulatorRuntimeError, SimulatorStartupError
from core.machine.channel import SOCKET_TYPE, FileChannel, MessageChannel, as_file, content_of
from core.machine.control import Control, ControlUnavailableError, InstalledStarter, OwnStarter
from core.machine.order import StartOrder
from core.machine.starter import LONGEST_END_SECONDS
from core.operation_log import LOGGER_NAME
from tests.hal import fake_linuxcnc
from tests.starter_double import StarterInAThread

_SOURCE = Path(__file__).resolve().parents[1] / "src"
_PARAMETERS = "5161\t0.000000\n5221\t12.500000\n5390\t0.000000\n"
_TOOLS = "; Werkzeuge\nT1 P1 X0.5 Y-0.25 Z+41.250000 D6\nT99 P3 Z0 D2 ; Taster Ø 2\n"


@pytest.fixture(scope="module")
def profile(repository_root: Path) -> Mapping[str, Any]:
    """Inhalt eines gültigen Profils."""
    return load_profile(repository_root / "profiles/sim.toml").document


class Plant:
    """Ein Starter, mit dem der Test spricht wie der Service, und sein nachgebildetes LinuxCNC."""

    def __init__(self, directory: Path, scenario: str = fake_linuxcnc.SERVE) -> None:
        self.fake = directory / "fake"
        self.runs, self.memory = directory / "runs", directory / "memory"
        self.access = StarterInAThread(
            self.runs, self.memory, executable=fake_linuxcnc.install(self.fake, scenario)
        )
        self.service = FileChannel(self.access.open())
        self.machine: MessageChannel | None = None
        self.heard: list[dict[str, Any]] = []

    def order(self, order: StartOrder) -> None:
        self.service.send_with(as_file(order.as_text()), {"type": "start"})

    def hears(self, kind: str, seconds: float = 5.0) -> dict[str, Any]:
        """Warte auf eine Nachricht dieser Art. Jede ist gegen den Vertrag geprüft."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            found = [message for message in self.heard if message["type"] == kind]
            if found:
                self.heard.remove(found[0])
                return found[0]
            for message in self.service.receive():
                plain = {k: v for k, v in message.items() if k != FileChannel.ATTACHED}
                ApiSchemaValidator().validate_machine_start(plain)
                self.heard.append(message)
            time.sleep(0.005)
        raise AssertionError(f"„{kind}“ kam nicht, nur {self.heard}")

    def runs_with(self, order: StartOrder) -> dict[str, Any]:
        """Bring es bis zum laufenden Maschinenprozess."""
        self.order(order)
        launched = self.hears("launched")
        connection = self.hears("connected")[FileChannel.ATTACHED]
        self.machine = MessageChannel(socket.socket(fileno=connection))
        return launched

    def end(self) -> None:
        self.service.close()
        if self.machine is not None:
            self.machine.close()
        self.access.leave()

    @property
    def calls(self) -> list[str]:
        return fake_linuxcnc.calls(self.fake)


@pytest.fixture
def plant(tmp_path: Path, no_other_linuxcnc: None) -> Iterator[Plant]:
    plant = Plant(tmp_path)
    yield plant
    plant.end()


def _until(condition: Callable[[], bool], seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.005)
    return condition()


# ---- Der Auftrag ---------------------------------------------------------------------------------


def test_an_order_arrives_as_it_was_given(profile: Mapping[str, Any]) -> None:
    order = StartOrder(profile, _TOOLS, (0, 99), _PARAMETERS)

    ApiSchemaValidator().validate_start_order(json.loads(order.as_text()))
    received = StartOrder.from_text(order.as_text())

    assert received == order
    assert received.checked_profile() == load_profile_again(profile)


def load_profile_again(profile: Mapping[str, Any]) -> object:
    from config.profile import checked_profile

    return checked_profile(dict(profile), Path("profile.toml"))


@pytest.mark.parametrize(
    "changes",
    [
        {"tool_table": "T1 P1 Z0\nloadrt ../../tmp/x\n"},
        {"tool_table": "T1 P1 Z0 `id`\n"},
        {"parameters": "5221\t1.0\n#INCLUDE /etc/passwd\n"},
        {"parameters": "5221\t1.0 2.0\n"},
        {"last_tools": ["x"]},
        {"profile": "sim"},
        {"tool_table": None},
    ],
)
def test_an_order_holds_nothing_but_values(
    plant: Plant, profile: Mapping[str, Any], changes: dict[str, object]
) -> None:
    """# SAFETY: Der Starter darf den Echtzeitteil starten, und der hat Systemrechte. Was der
    Service schickt, kommt vielleicht von einem, der ihn übernommen hat."""
    document = json.loads(StartOrder(profile, _TOOLS, (), _PARAMETERS).as_text()) | changes
    plant.service.send_with(as_file(json.dumps(document).encode()), {"type": "start"})

    assert "unlesbar" in plant.hears("refused")["message"]
    assert _until(lambda: plant.service.receive() == [] and plant.service.closed)
    assert plant.calls == []


def test_the_starter_checks_the_profile_itself(plant: Plant, profile: Mapping[str, Any]) -> None:
    """# SAFETY: INI und HAL entstehen hier, nach denselben Prüfungen wie im Service."""
    axes = {**profile["axes"], "x": {**profile["axes"]["x"], "accel_mm_s2": "1\nloadrt evil"}}
    plant.order(StartOrder({**profile, "axes": axes}, _TOOLS))

    assert plant.hears("refused")["message"]
    assert plant.calls == []
    assert not list(plant.runs.rglob("*.hal"))


def test_linuxcnc_begins_with_what_the_order_says(plant: Plant, profile: Mapping[str, Any]) -> None:
    launched = plant.runs_with(StartOrder(profile, _TOOLS, (), _PARAMETERS))

    ini, place = Path(launched["ini"]), Path(launched["parameters"])
    assert ini.parent.parent == plant.runs / "run"
    assert (ini.parent / "xoriancnc.tbl").read_text("utf-8") == _TOOLS
    assert place.parent == plant.memory
    assert (place / "xoriancnc.var").read_text("utf-8") == _PARAMETERS
    # LinuxCNC findet sie über den Weg aus der INI.
    assert (ini.parent / "parameters/xoriancnc.var").samefile(place / "xoriancnc.var")
    with os.fdopen(launched[FileChannel.ATTACHED], "rb") as output:
        assert _until(lambda: b"Starting LinuxCNC" in os.pread(output.fileno(), 999, 0))
        with pytest.raises(OSError, match="Bad file descriptor"):
            os.write(output.fileno(), b"x")


# ---- Im Lauf -------------------------------------------------------------------------------------


def _asks(plant: Plant, kind: str, content: bytes, **fields: object) -> dict[str, Any]:
    plant.service.send_with(as_file(content), {"type": kind, "id": "1", **fields})
    assert _until(lambda: _answer(plant) is not None), plant.heard
    answer = _answer(plant)
    assert answer is not None
    plant.heard.remove(answer)
    return answer


def _answer(plant: Plant) -> dict[str, Any] | None:
    plant.heard += plant.service.receive()
    return next((message for message in plant.heard if message.get("id") == "1"), None)


def test_a_run_copy_lies_where_only_linuxcnc_writes(
    plant: Plant, profile: Mapping[str, Any]
) -> None:
    place = Path(plant.runs_with(StartOrder(profile, _TOOLS))["parameters"])

    path = Path(_asks(plant, "program", b"G21\nM2\n", name="part.ngc")["path"])

    assert path.read_bytes() == b"G21\nM2\n"
    assert (path.name, path.parents[1]) == ("part.ngc", place / "programs")
    assert stat.S_IMODE(path.stat().st_mode) == 0o400
    plant.service.send({"type": "program_forgotten", "path": str(path)})
    assert _until(lambda: not path.exists())


@pytest.mark.parametrize("line", ["(LOGOPEN,/tmp/x)", "o<a$(id)> call", ";py,1"])
def test_a_program_with_a_blocked_command_lies_apart(
    plant: Plant, profile: Mapping[str, Any], line: str
) -> None:
    """Laden darf man es: Die Oberfläche zeigt die gesperrte Zeile. Starten lässt es der
    Maschinenprozess nicht, siehe ``test_operations.py``."""
    place = Path(plant.runs_with(StartOrder(profile, _TOOLS))["parameters"])

    path = _asks(plant, "program", f"G21\n{line}\nM2\n".encode(), name="part.ngc")["path"]

    assert Path(path).is_relative_to(place / "programs/blocked")


@pytest.mark.parametrize("name", ["../../x", "/etc/x", "a/b.ngc"])
def test_a_name_never_leads_out_of_the_folder(
    plant: Plant, profile: Mapping[str, Any], name: str
) -> None:
    plant.runs_with(StartOrder(profile, _TOOLS))

    assert _asks(plant, "program", b"M2\n", name=name)["type"] == "refused"


def test_nobody_has_a_foreign_folder_removed(
    plant: Plant, profile: Mapping[str, Any], tmp_path: Path
) -> None:
    place = Path(plant.runs_with(StartOrder(profile, _TOOLS))["parameters"])
    (tmp_path / "foreign").mkdir()
    others = [tmp_path / "foreign" / "x", place / "programs/../x", place / "programs/x"]
    for path in others:
        plant.service.send({"type": "program_forgotten", "path": str(path)})
    kept = Path(_asks(plant, "program", b"M2\n", name="part.ngc")["path"])

    assert kept.exists() and (tmp_path / "foreign").exists() and place.exists()


def test_the_tool_file_is_replaced_and_the_old_one_comes_back(
    plant: Plant, profile: Mapping[str, Any]
) -> None:
    ini = Path(plant.runs_with(StartOrder(profile, _TOOLS))["ini"])
    file = ini.parent / "xoriancnc.tbl"
    # So schreibt LinuxCNC sie nach „G10 L1“ selbst, mit jeder Achse und einem Kommentar.
    rewritten = b"T7   P3   X+0.000000 Z+81.500000 D+4.000000 I+0.0 Q0 ;Nutfr\xc3\xa4ser\n"
    file.write_bytes(rewritten)

    answer = _asks(plant, "tool_table", b"T9 P9 Z99 D9\n")

    assert content_of(answer[FileChannel.ATTACHED]) == rewritten
    assert file.read_bytes() == b"T9 P9 Z99 D9\n"
    assert _asks(plant, "tool_table", rewritten)["type"] == "done"
    assert _asks(plant, "tool_table", b"net a b\n")["type"] == "refused"
    assert file.read_bytes() == rewritten


# ---- Ende ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["the service dies", "the service asks", "systemd asks"])
def test_linuxcnc_ends_whoever_wants_it(plant: Plant, profile: Mapping[str, Any], how: str) -> None:
    """# SAFETY: Auch wenn der Service nicht wiederkommt, bleibt von LinuxCNC nichts übrig."""
    plant.runs_with(StartOrder(profile, _TOOLS, (), _PARAMETERS))
    assert plant.machine is not None and plant.access.starter is not None
    if how == "the service dies":
        plant.service.close()
        plant.machine.close()
    elif how == "the service asks":
        plant.machine.close()
        plant.service.send({"type": "end", "is_silent": False})
        ended = plant.hears("ended")
        assert (ended["exit_code"], ended["disk_is_full"]) == (0, False)
    else:
        plant.access.starter.request_stop()
        assert plant.hears("ended")["exit_code"] != 0  # Dem nachgebildeten fehlt die Rampe.

    plant.access.leave()

    (place,) = plant.memory.glob("run-*")
    # Die Nullpunkte liest der Service danach noch. Programme braucht niemand mehr.
    assert [path.name for path in place.iterdir()] == ["xoriancnc.var"]


def test_the_connection_to_the_machine_process_belongs_to_the_service_alone(
    plant: Plant, profile: Mapping[str, Any]
) -> None:
    """# SAFETY: Behielte der Starter sie auch, bemerkte der Maschinenprozess den Tod des Service
    nicht, und die Maschine führe weiter."""
    plant.runs_with(StartOrder(profile, _TOOLS))
    assert plant.machine is not None

    plant.machine.close()

    assert _until(lambda: "service gone" in plant.calls)


def test_every_run_finds_its_own_empty_folder(
    tmp_path: Path, profile: Mapping[str, Any], no_other_linuxcnc: None
) -> None:
    """# SAFETY: Nach einem Absturz schreibt das alte LinuxCNC noch einmal."""
    places = []
    for _ in range(2):
        plant = Plant(tmp_path)
        places.append(Path(plant.runs_with(StartOrder(profile, _TOOLS))["parameters"]))
        plant.end()

    assert places[0] != places[1]
    assert list((tmp_path / "memory").iterdir()) == [places[1]]


@pytest.mark.parametrize("why", ["somebody else was faster", "no memory"])
def test_without_a_place_in_memory_linuxcnc_works_on_the_disk(
    tmp_path: Path, profile: Mapping[str, Any], no_other_linuxcnc: None, why: str
) -> None:
    """In ``/dev/shm`` darf jeder Benutzer schreiben. Ein untergeschobener Ordner zählt nicht."""
    if why == "no memory":
        (tmp_path / "memory").write_text("", encoding="utf-8")
    else:
        (tmp_path / "foreign").mkdir()
        (tmp_path / "memory").symlink_to(tmp_path / "foreign")
    plant = Plant(tmp_path)

    launched = plant.runs_with(StartOrder(profile, _TOOLS, (), _PARAMETERS))

    assert launched["parameters"] == str(Path(launched["ini"]).parent / "parameters")
    assert "bleiben auf der Platte" in plant.hears("note")["message"]
    assert Path(launched["parameters"], "xoriancnc.var").read_text("utf-8") == _PARAMETERS
    plant.end()


# ---- Der Weg dorthin -----------------------------------------------------------------------------


class Gatekeeper:
    """Steht für systemd: nimmt Verbindungen an und startet für jede einen Starter, aber nie zwei
    zugleich (``Accept=yes``, ``MaxConnections=1``)."""

    def __init__(self, directory: Path, access: StarterInAThread) -> None:
        self.path = directory / "starter.socket"
        self._access = access
        self._listener = socket.socket(socket.AF_UNIX, SOCKET_TYPE)
        self._listener.bind(str(self.path))
        self._listener.listen()
        self.busy_until = 0.0
        self.turned_away = 0
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            connection, _ = self._listener.accept()
            if time.monotonic() < self.busy_until:
                self.turned_away += 1
                connection.close()
                continue
            inner = self._access.open()
            threading.Thread(target=_relay, args=(connection, inner), daemon=True).start()


def _relay(outside: socket.socket, inside: socket.socket) -> None:
    """Verbinde beide. Echte Starter bekommen die Verbindung selbst."""

    def one_way(source: socket.socket, target: socket.socket) -> None:
        while True:
            data, files, _, _ = socket.recv_fds(source, 65_536, 1)
            if not data:
                target.shutdown(socket.SHUT_RDWR)
                return
            socket.send_fds(target, [data], files)
            for file in files:
                os.close(file)

    threading.Thread(target=one_way, args=(inside, outside), daemon=True).start()
    one_way(outside, inside)


def test_the_service_waits_until_an_earlier_run_is_gone(
    tmp_path: Path, profile: Mapping[str, Any], no_other_linuxcnc: None
) -> None:
    """Räumt der vorige Starter noch auf, weist systemd die neue Verbindung ab, ohne ein Wort."""
    executable = fake_linuxcnc.install(tmp_path / "fake")
    inner = StarterInAThread(tmp_path / "runs", tmp_path / "memory", executable=executable)
    gatekeeper = Gatekeeper(tmp_path, inner)
    gatekeeper.busy_until = time.monotonic() + 1.0
    control = Control(StartOrder(profile, _TOOLS), InstalledStarter(gatekeeper.path))
    control.start()
    try:
        control.wait_until_connected()
        assert gatekeeper.turned_away >= 2
        assert control.state == "connected"
        assert control.put_program("part.ngc", b"M2\n").read_bytes() == b"M2\n"
    finally:
        control.stop()


def test_without_its_socket_the_failure_names_the_starter(
    tmp_path: Path, profile: Mapping[str, Any]
) -> None:
    control = Control(StartOrder(profile, ""), InstalledStarter(tmp_path / "missing"))
    control.start()

    with pytest.raises(SimulatorStartupError, match="Starter von LinuxCNC ist nicht zu erreichen"):
        control.wait_until_connected()


@pytest.fixture
def own(tmp_path: Path, profile: Mapping[str, Any]) -> Iterator[Control]:
    """Eine Steuerung, deren Starter wirklich ein eigenes Programm ist."""
    executable = fake_linuxcnc.install(tmp_path / "fake")
    starter = OwnStarter(tmp_path / "runs", tmp_path / "memory", executable=executable)
    control = Control(StartOrder(profile, _TOOLS, (), _PARAMETERS), starter)
    control.start()
    control.wait_until_connected()
    yield control
    control.stop()


def test_as_a_program_of_its_own_it_does_the_same(own: Control, tmp_path: Path) -> None:
    """So läuft es auf jedem Entwicklungsrechner."""
    path = own.put_program("part.ngc", b"G21\nM2\n")
    assert path.read_bytes() == b"G21\nM2\n"
    assert own.replace_tool_file(b"T9 P9 Z99 D9\n").decode() == _TOOLS
    with pytest.raises(SimulatorRuntimeError, match="unlesbar"):
        own.replace_tool_file(b"loadrt x\n")
    own.forget_program(path)
    assert _until(lambda: not path.exists())

    own.stop()

    assert own.failure is None
    assert fake_linuxcnc.calls(tmp_path / "fake")[-2:] == ["service gone", "end"]
    with pytest.raises(ControlUnavailableError):
        own.put_program("part.ngc", b"M2\n")


def test_a_dead_starter_stops_the_machine(
    own: Control, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """# SAFETY: Ohne ihn räumte niemand mehr auf. Der Maschinenprozess hält an, sobald der Service
    die Verbindung schließt."""
    caplog.set_level("INFO", logger=LOGGER_NAME)
    starter = _children_running("core.machine.starter")
    assert len(starter) == 1

    os.kill(starter[0], signal.SIGKILL)

    assert _until(lambda: own.state == "failed")
    assert own.failure is not None
    assert own.failure.cause == "Der Starter von LinuxCNC hat sich beendet."
    assert _until(lambda: "service gone" in fake_linuxcnc.calls(tmp_path / "fake"))


def _children_running(module: str) -> list[int]:
    found = []
    for entry in Path("/proc").iterdir():
        try:
            arguments = (entry / "cmdline").read_bytes().split(b"\0")
            parent = (entry / "stat").read_text().rpartition(")")[2].split()[1]
        except (OSError, IndexError):
            continue
        if module.encode() in arguments and parent == str(os.getpid()):
            found.append(int(entry.name))
    return found


def test_a_broken_starter_is_not_asked_for_ever(
    tmp_path: Path, profile: Mapping[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fehlt nach einem halben Update ein Baustein, endet er sofort. Der Grund steht im Journal."""
    monkeypatch.setenv("PYTHONHOME", str(tmp_path / "missing"))
    control = Control(StartOrder(profile, ""), OwnStarter(tmp_path / "runs", tmp_path / "memory"))
    control.start()

    began = time.monotonic()
    with pytest.raises(SimulatorStartupError, match=r"hat sich beendet \(Exit-Code 1\)"):
        control.wait_until_connected()
    assert time.monotonic() - began < 5.0


def test_the_side_of_linuxcnc_loads_nothing_that_speaks_with_the_network() -> None:
    """Der Starter und der Maschinenprozess kommen ohne aiohttp aus. So läuft LinuxCNC, das nur
    unter der GPL 2 weitergegeben wird, in keinem Prozess mit dessen Apache-Lizenz zusammen
    (``docs/lizenzen.md``)."""
    modules = (
        "core.machine.starter, core.machine.process, core.machine.pins, core.preview.worker, "
        "core.configuration"
    )
    command = f"import sys, {modules}; print(*{{name.split('.')[0] for name in sys.modules}})"
    loaded = subprocess.run(
        [sys.executable, "-P", "-c", command],
        env={**os.environ, "PYTHONPATH": str(_SOURCE)},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()

    foreign = {"aiohttp", "multidict", "yarl", "websockets", "pymodbus", "ssl", "asyncio"}
    assert "core" in loaded
    assert not foreign & set(loaded)


def test_nobody_gives_up_before_the_starter_does() -> None:
    """Der Service wartet länger als jede Frist des Starters zusammen, und systemd noch länger."""
    assert LONGEST_END_SECONDS == 37.0
