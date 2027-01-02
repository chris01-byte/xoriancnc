"""Tests für die Verdrahtung des produktiven Service-Zusammenbaus."""

from __future__ import annotations

import asyncio
import errno
import functools
import json
import os
import re
import resource
import signal
import socket
import ssl
import stat
import sys
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from contextlib import asynccontextmanager, nullcontext, suppress
from pathlib import Path
from typing import Any

import pytest
from aiohttp import ClientSession
from websockets.asyncio.client import ClientConnection, connect

from api.access_key import AccessKeyError, load_or_create_key
from api.status_stream import StatusWebSocketServer
from config import profile_check
from config.profile import MachineIdentity, MachineProfile, ProfileWarning, load_profile
from core.configuration import default_runtime_directory
from core.machine_data import MachineFacts, folder_of
from core.profile_manager import (
    ProfileActivationResult,
    ProfileManager,
    ProfileStore,
    ProfileStoreError,
)
from tests import mesa_profiles
from tests.overwriting import replace_profile
from tests.visitors import load_setup, log_in
from xoriand import app
from xoriand.app import RuntimeSupervisor, _allow_open_files, main, run_service
from xoriand.release import failed_update, release_of


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Ein leeres Benutzerkonto. Was der Service an den Rechten ändert, gilt nur für diesen Test."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr("api.access_key._IN_MEMORY", tmp_path / "run")
    monkeypatch.setattr("core.program_store.DEFAULT_PROGRAM_DIRECTORY", tmp_path / "programs")
    monkeypatch.setattr("core.profile_manager.DEFAULT_PROFILE_DIRECTORY", tmp_path / "profiles")
    before = os.umask(0o022)
    os.umask(before)
    yield tmp_path
    os.umask(before)


@pytest.fixture
def refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Startet der Service trotzdem, ist der Test sofort rot. Sonst liefe er für immer mit."""

    def started(_supervisor: RuntimeSupervisor) -> None:
        pytest.fail("Der Service ist trotzdem gestartet.")

    monkeypatch.setattr(RuntimeSupervisor, "start", started)


@asynccontextmanager
async def _service(
    home: Path, monkeypatch: pytest.MonkeyPatch, profile: Path | None, **options: object
) -> AsyncIterator[tuple[str, str]]:
    """Der ganze Service auf freien Ports. Adresse und Schlüssel stehen auf der Startseite."""
    (home / "ui").mkdir(exist_ok=True)
    (home / "ui" / "index.html").write_text("<main></main>", encoding="utf-8")
    anywhere = functools.partial(StatusWebSocketServer, port=0, network_port=0)
    monkeypatch.setattr(app, "StatusWebSocketServer", anywhere)
    page = home / ".xoriancnc" / "access" / "start.html"
    page.unlink(missing_ok=True)
    options.setdefault("lan_access_config_path", home / "lan-access.toml")
    running = asyncio.create_task(run_service(profile, ui_directory=home / "ui", **options))  # type: ignore[arg-type]
    try:
        async with asyncio.timeout(10.0):
            while not page.exists():
                assert not running.done(), running.exception()
                await asyncio.sleep(0.02)
        target = re.search(
            r"url=http://(127\.0\.0\.1:\d+)/#key=([\w-]+)", page.read_text(encoding="utf-8")
        )
        assert target is not None
        yield target[1], target[2]
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)


async def _status_until(
    websocket: ClientConnection, wanted: Callable[[Mapping[str, object]], bool]
) -> dict[str, object]:
    """Lies den Status weiter, bis er so aussieht."""
    status: dict[str, object] = {}
    async with asyncio.timeout(10.0):
        while not status or not wanted(status):
            message = json.loads(await websocket.recv())
            if message["type"] == "status":
                status = message["data"] if message["full"] else {**status, **message["data"]}
    return status


def test_a_busy_port_ends_the_service_before_linuxcnc_starts(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: Ein zweiter Service darf dem ersten nicht das LinuxCNC beenden.

    Das Startskript räumt jedes laufende LinuxCNC weg, auch eines, das gerade fährt.
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<main></main>", encoding="utf-8")
    started: list[str] = []

    async def occupied(_server: StatusWebSocketServer) -> None:
        raise OSError("address already in use")

    monkeypatch.setattr(StatusWebSocketServer, "start", occupied)
    monkeypatch.setattr(RuntimeSupervisor, "start", lambda _self: started.append("control"))

    exit_code = main(
        ["--profile", str(repository_root / "profiles" / "sim.toml"), "--ui-directory", str(ui)]
    )

    assert exit_code == 2
    assert started == []
    assert "address already in use" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("limits", "raised"),
    [
        ((1024, 524_288), (4096, 524_288)),
        ((1024, resource.RLIM_INFINITY), (4096, resource.RLIM_INFINITY)),
        ((1024, 2048), (2048, 2048)),
        ((8192, 524_288), None),
        ((resource.RLIM_INFINITY, resource.RLIM_INFINITY), None),
    ],
)
def test_a_rush_of_connections_finds_enough_open_files(
    monkeypatch: pytest.MonkeyPatch, limits: tuple[int, int], raised: tuple[int, int] | None
) -> None:
    """Bis der Server überzählige Verbindungen schließt, braucht jede eine Dateinummer."""
    changes: list[tuple[int, int]] = []
    monkeypatch.setattr(resource, "getrlimit", lambda _what: limits)
    monkeypatch.setattr(resource, "setrlimit", lambda _what, new: changes.append(new))

    _allow_open_files(4096)

    assert changes == ([] if raised is None else [raised])


@pytest.mark.parametrize("is_terminal", [True, False], ids=["at a terminal", "as a service"])
def test_only_somebody_at_the_terminal_sees_the_key(
    repository_root: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    is_terminal: bool,
) -> None:
    """# SAFETY: Mit der Adresse kann jeder bedienen. Im Systemjournal läsen sie auch andere Konten.

    Die Startseite führt in jedem Fall zur laufenden Oberfläche.
    """
    caplog.set_level("INFO")
    monkeypatch.setattr(RuntimeSupervisor, "start", lambda _self: None)
    monkeypatch.setattr("sys.stdout.isatty", lambda: is_terminal)

    async def scenario() -> str:
        async with _service(home, monkeypatch, repository_root / "profiles/sim.toml") as link:
            address, key = link
            async with connect(f"ws://{address}/ws") as websocket:
                await log_in(websocket, key)
            await asyncio.sleep(0.1)
            return key

    key = asyncio.run(scenario())
    output = capsys.readouterr()
    assert (f"/#key={key}" in output.out) == is_terminal
    assert key not in output.err + caplog.text
    log = "".join(path.read_text("utf-8") for path in (home / ".xoriancnc" / "log").iterdir())
    assert "start.html" in log and key not in log


def test_the_address_can_be_shown_again(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Wer das Fenster geschlossen hat, braucht den Service nicht neu zu starten."""
    assert main(["--show-link"]) == 2
    assert "kein gültiger Zugangsschlüssel" in capsys.readouterr().err

    key = load_or_create_key(home / ".xoriancnc" / "access")
    assert main(["--show-link"]) == 0
    assert capsys.readouterr().out == f"http://127.0.0.1:8400/#key={key}\n"


@pytest.mark.usefixtures("refused")
def test_without_a_key_the_service_does_not_start(
    repository_root: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Sonst liefe eine Maschine, die niemand anhalten kann."""
    (home / "ui").mkdir()
    (home / "ui" / "index.html").write_text("<main></main>", encoding="utf-8")
    (home / ".xoriancnc").mkdir()
    (home / ".xoriancnc" / "access").write_text("im Weg", encoding="utf-8")
    profile = str(repository_root / "profiles" / "sim.toml")

    assert main(["--profile", profile, "--ui-directory", str(home / "ui")]) == 2
    assert "Zugangsschlüssel lässt sich nicht" in capsys.readouterr().err


def test_the_address_is_shown_wherever_somebody_asks(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Das Dienstkonto darf den Ordner dessen, der fragt, meist nicht betreten."""

    def forbidden(_path: Path, **_options: object) -> os.stat_result:
        raise PermissionError(13, "Permission denied")

    key = load_or_create_key(home / ".xoriancnc" / "access")
    monkeypatch.setattr("xoriand.app.Path.cwd", lambda: Path("/home/somebody"))
    monkeypatch.setattr("xoriand.app.Path.stat", forbidden)

    assert main(["--show-link"]) == 0
    assert key in capsys.readouterr().out


def test_a_full_disk_does_not_cost_the_machine_its_screen(
    repository_root: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """# SAFETY: Nach einem Absturz kommt der Service wieder, auch wenn kein Byte mehr passt."""

    def no_room(*_args: object) -> Path:
        raise AccessKeyError("Die Startseite lässt sich nicht ablegen: kein Platz.")

    monkeypatch.setattr(RuntimeSupervisor, "start", lambda _self: started.set())
    started = asyncio.Event()

    async def scenario() -> None:
        async with _service(home, monkeypatch, repository_root / "profiles/sim.toml"):
            pass
        assert started.is_set()
        started.clear()
        monkeypatch.setattr(app, "write_start_page", no_room)
        running = asyncio.create_task(
            run_service(repository_root / "profiles/sim.toml", ui_directory=home / "ui")
        )
        try:
            await asyncio.wait_for(started.wait(), 10.0)
        finally:
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)

    asyncio.run(scenario())
    assert "kein Platz" in caplog.text


@pytest.mark.parametrize(
    ("damage", "said"),
    [
        ('\n[custom_hal]\nlines = ["net a b"]\n', "/etc/xoriancnc/custom.hal"),
        ("\n# TODO\n", "TODO"),
        ("\n[machine]\n", "TOML"),
    ],
    ids=["own lines", "unfinished", "no TOML"],
)
def test_a_profile_that_no_longer_counts_leaves_the_screen_on(
    repository_root: Path, home: Path, monkeypatch: pytest.MonkeyPatch, damage: str, said: str
) -> None:
    """# SAFETY: Nach einem Update stand der Bediener sonst vor einem schwarzen Bildschirm.

    Er sieht den Grund und kann ein anderes Profil aktivieren. Ein Simulator ist das nicht.
    """
    profile = repository_root / "profiles" / "sim.toml"
    ProfileStore(home / "profiles").initialize(profile)
    stored = home / "profiles" / "sim.toml"
    stored.write_text(stored.read_text(encoding="utf-8") + damage, encoding="utf-8")

    async def scenario() -> dict[str, object]:
        async with (
            _service(home, monkeypatch, profile) as (address, key),
            connect(f"ws://{address}/ws", max_size=None) as websocket,
        ):
            await log_in(websocket, key)
            return await _status_until(websocket, lambda status: status["activity"] == "failed")

    link = asyncio.run(scenario())["link"]
    assert isinstance(link, dict)
    cause = link["linuxcnc_failure"]["cause"]
    assert "Maschinenprofil „sim“ gilt nicht" in cause and said in cause
    assert link["hostmot2"] == "not_configured"


def test_systemd_notices_when_the_service_hangs(
    repository_root: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Hing der Service, fuhr ein Programm weiter, und „Stopp“ kam nirgends mehr an."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as systemd:
        systemd.bind(str(home / "notify"))
        systemd.setblocking(False)
        monkeypatch.setenv("NOTIFY_SOCKET", str(home / "notify"))
        monkeypatch.setenv("WATCHDOG_USEC", "60000000")

        async def scenario() -> None:
            async with _service(home, monkeypatch, repository_root / "profiles/sim.toml"):
                pass

        asyncio.run(scenario())
        assert systemd.recv(4096).endswith(b"WATCHDOG=1")


def _instead(path: Path, make: Callable[[Path], object]) -> None:
    """Setze etwas anderes an die Stelle einer Datei."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    make(path)


def _profile_elsewhere(profiles: Path) -> None:
    real = profiles / "sim.toml"
    moved = real.rename(profiles.parent / "anderswo.toml")
    real.symlink_to(moved)


# Was an den Daten kaputt sein kann, und woran der Bediener es erkennt. Ein Ordner an der Stelle
# einer Datei ist auch für root nicht zu lesen, anders als eine ohne Rechte.
_BROKEN: Mapping[str, tuple[Callable[[Path], object], str]] = {
    "profile in another encoding": (
        lambda home: (home / "profiles/sim.toml").write_bytes("# Fräse\n".encode("latin-1")),
        "Das Maschinenprofil „sim“ gilt nicht.",
    ),
    "profile missing": (
        lambda home: (home / "profiles/sim.toml").unlink(),
        "Das aktive Profil „sim“ lässt sich nicht laden.",
    ),
    "profile elsewhere": (
        lambda home: _profile_elsewhere(home / "profiles"),
        "Das aktive Profil „sim“ lässt sich nicht laden.",
    ),
    "state cut off": (
        lambda home: (home / "profiles/.profiles.json").write_text('{"active": "si'),
        "Welches Profil gilt, steht in ",
    ),
    "state empty": (
        lambda home: (home / "profiles/.profiles.json").write_text(""),
        "Welches Profil gilt, steht in ",
    ),
    "state unreadable": (
        lambda home: _instead(home / "profiles/.profiles.json", Path.mkdir),
        "Welches Profil gilt, steht in ",
    ),
    "state of another kind": (
        lambda home: (home / "profiles/.profiles.json").write_text('["sim"]'),
        "Welches Profil gilt, steht in ",
    ),
    "tools cut off": (
        lambda home: _instead(home / _TOOLS, lambda path: path.write_text('{"revision": 3, "to')),
        "Die Werkzeugtabelle lässt sich nicht lesen. Der Inhalt ist beschädigt. Bitte /",
    ),
    "tools unreadable": (
        lambda home: _instead(home / _TOOLS, Path.mkdir),
        "xoriancnc.tools.json aus einer Sicherung zurückspielen oder umbenennen",
    ),
    "tools of a newer version": (
        lambda home: _instead(home / _TOOLS, lambda path: path.write_text(_NEWER_TOOLS)),
        "Werkzeugdaten enthalten unbekannte oder fehlende Felder.",
    ),
    # So lagen sie vor LP-10. Ohne ein Wort begänne die Maschine ohne ein Werkzeug.
    "old tools cut off": (
        lambda home: _instead(home / _OLD_TOOLS, lambda path: path.write_text('{"revision": 3')),
        "Die Werkzeugtabelle lässt sich nicht lesen. Der Inhalt ist beschädigt. Bitte /",
    ),
    "old tools unreadable": (
        lambda home: _instead(home / _OLD_TOOLS, Path.mkdir),
        "Nullpunkte und Werkzeuge ließen sich nicht in den neuen Ordner übernehmen.",
    ),
}
_MACHINE = folder_of(MachineIdentity("Simulator", is_simulated=True), Path(".xoriancnc"))
_TOOLS = _MACHINE / "xoriancnc.tools.json"
_OLD_TOOLS = Path(".xoriancnc/runtime/sim/xoriancnc.tools.json")
_NEWER_TOOLS = json.dumps({"revision": 3, "tools": [{"tool": 1, "holder": "ER20"}]})


@pytest.mark.parametrize("name", _BROKEN)
def test_broken_data_cost_only_the_control(
    repository_root: Path, home: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """# SAFETY: Der Service startete gar nicht, und der Grund stand nur im Journal von systemd."""
    damage, said = _BROKEN[name]
    profile = repository_root / "profiles" / "sim.toml"
    ProfileStore(home / "profiles").initialize(profile)
    damage(home)

    async def scenario() -> dict[str, object]:
        async with (
            _service(home, monkeypatch, profile) as (address, key),
            connect(f"ws://{address}/ws", max_size=None) as websocket,
        ):
            await log_in(websocket, key)
            return await _status_until(websocket, lambda status: status["activity"] == "failed")

    link = asyncio.run(scenario())["link"]
    assert isinstance(link, dict)
    assert said in link["linuxcnc_failure"]["cause"]


@pytest.mark.parametrize("in_the_way", [".xoriancnc/log", "profiles"])
def test_a_folder_that_cannot_be_created_does_not_cost_the_screen(
    repository_root: Path, home: Path, monkeypatch: pytest.MonkeyPatch, in_the_way: str
) -> None:
    """# SAFETY: So ist es, wenn nach dem Zurückspielen einer Sicherung alles root gehört."""
    (home / ".xoriancnc").mkdir()
    (home / in_the_way).write_text("im Weg", encoding="utf-8")

    async def scenario() -> object:
        async with (
            _service(home, monkeypatch, repository_root / "profiles/sim.toml") as (address, key),
            connect(f"ws://{address}/ws", max_size=None) as websocket,
        ):
            await log_in(websocket, key)
            # Ohne Protokoll startet LinuxCNC, wo es installiert ist, ganz gewöhnlich.
            status = await _status_until(websocket, lambda status: status["activity"] != "starting")
            return status["link"]

    assert isinstance(asyncio.run(scenario()), dict)


def test_no_other_profile_takes_the_place_of_a_lost_one(repository_root: Path, home: Path) -> None:
    """# SAFETY: Statt „fraese“ lief still der Simulator, mit anderen Grenzen und Nullpunkten."""
    simulator = repository_root / "profiles" / "sim.toml"
    store = ProfileStore(home / "profiles")
    store.initialize(simulator)
    store.put("fraese", simulator.read_text(encoding="utf-8"))
    store.mark_active("fraese")

    lost = home / "profiles" / "fraese.toml"
    lost.rename(home / "fraese.toml")
    profile = app._active_profile(store, simulator)
    assert (profile.runtime_name, store.remembered_name()) == ("fraese", "fraese")
    assert "„fraese“ lässt sich nicht laden" in str(profile.obstacle)

    (home / "fraese.toml").rename(lost)
    assert app._active_profile(store, simulator).obstacle is None
    (home / "profiles" / ".profiles.json").unlink()
    profile = app._active_profile(store, simulator)
    assert "Welches Profil gilt, steht nicht mehr in" in str(profile.obstacle)
    assert store.remembered_name() is None


def test_an_interrupted_first_start_is_no_obstacle(repository_root: Path, home: Path) -> None:
    """Fiel der Strom zwischen Profil und Vermerk weg, beginnt es einfach noch einmal."""
    simulator = repository_root / "profiles" / "sim.toml"
    store = ProfileStore(home / "profiles")
    store.initialize(simulator)
    (home / "profiles" / ".profiles.json").unlink()

    assert app._active_profile(store, simulator).obstacle is None
    assert store.remembered_name() == "sim"


def test_a_first_profile_waits_until_somebody_has_read_its_warnings(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """# SAFETY: „--profile“ galt beim ersten Start sofort, auch ohne einen einzigen Endschalter,
    und niemand bekam es gesagt (B-220)."""
    risky = mesa_profiles.load(home, axes__y__switches__max=None)
    first, (warning,) = risky.source_path, risky.warnings
    store = ProfileStore(home / "profiles")

    for _ in range(2):
        obstacle = str(app._active_profile(store, first).obstacle)
        assert "noch eine Warnung zu bestätigen" in obstacle and warning.message in obstacle
    (draft,) = store.list()
    assert (draft.name, draft.draft, draft.active) == (first.stem, True, False)
    assert store.remembered_name() is None

    # Fällt der Strom zwischen Text und Vermerk weg, beginnt es noch einmal von vorn.
    (home / "profiles" / ".profiles.json").unlink()
    assert "noch eine Warnung" in str(app._active_profile(store, first).obstacle)

    # Schon beim Installieren steht es da.
    (home / "profiles" / ".profiles.json").unlink()
    assert main(["--check", "--profile", str(first)]) == 0
    said = capsys.readouterr().out
    assert "erst, wenn" in said and warning.message in said
    store.mark_active(first.stem)
    assert app._active_profile(store, first).obstacle is None
    assert main(["--check", "--profile", str(first)]) == 0
    assert warning.message not in capsys.readouterr().out


def _wait_for_somebody(home: Path, text: str) -> tuple[ProfileStore, Path]:
    """Der erste Start mit diesem Profil. Es hat eine Warnung und wird nur ein Entwurf."""
    first = home / "mine.toml"
    first.write_text(text, encoding="utf-8")
    store = ProfileStore(home / "profiles")
    assert "noch eine Warnung" in str(app._active_profile(store, first).obstacle)
    return store, first


def _with_other_steps(home: Path) -> str:
    """Eine Fräse ohne Warnungen, die mit denselben Kommandos anders weit fährt."""
    path = mesa_profiles.load(home, axes__x__drive__steps_per_mm=640).source_path
    return path.read_text(encoding="utf-8")


def _risky(home: Path, **changes: object) -> str:
    path = mesa_profiles.load(home, axes__y__switches__max=None, **changes).source_path
    return path.read_text(encoding="utf-8")


def test_a_corrected_file_counts_until_somebody_works_with_the_draft(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """# SAFETY: Wer nach den Warnungen die Datei berichtigte, bestätigte danach die alten Schritte
    je Millimeter. „--check“ sagte dazu „passt“, und niemand nannte den Unterschied (B-228)."""
    corrected = _risky(home, axes__x__drive__steps_per_mm=400)
    store, first = _wait_for_somebody(home, _risky(home))
    first.write_text(corrected, encoding="utf-8")
    assert main(["--check", "--profile", str(first)]) == 0
    assert "Entwurf" not in capsys.readouterr().out
    assert "noch eine Warnung" in str(app._active_profile(store, first).obstacle)
    assert store.read("mine") == corrected
    # Auch wer es im Assistenten nur durchblättert, hat nichts geändert.
    store.put("mine", corrected)
    first.write_text(_risky(home, axes__x__travel_max_mm=250), encoding="utf-8")
    app._active_profile(store, first)
    assert store.read("mine") == first.read_text(encoding="utf-8")

    # Von jetzt an zählt der Entwurf, und das steht überall, wo jemand etwas anderes glauben kann.
    replace_profile(store, "mine", corrected)
    obstacle = str(app._active_profile(store, first).obstacle)
    assert "Es ist noch kein Profil aktiviert" in obstacle
    assert f"{first} zählt nicht mehr" in obstacle
    assert main(["--check", "--profile", str(first)]) == 0
    assert f"{first} zählt nicht mehr" in capsys.readouterr().out
    assert store.read("mine") == corrected
    another = home / "other.toml"
    another.write_text(corrected, encoding="utf-8")
    assert f"{another} zählt nicht" in str(app._active_profile(store, another).obstacle)
    first.write_text(corrected, encoding="utf-8")
    assert "zählt nicht" not in str(app._active_profile(store, first).obstacle)
    store.mark_active("mine")
    assert app._active_profile(store, first).obstacle is None


def test_a_file_without_warnings_starts_once_it_is_corrected(home: Path) -> None:
    store, first = _wait_for_somebody(home, _risky(home))
    store.begin_activation("mine")  # Auch wenn der Service dabei endete: Gegolten hat noch nichts.
    first.write_text(mesa_profiles.as_toml(mesa_profiles.document()), encoding="utf-8")
    profile = app._active_profile(store, first)
    assert (profile.obstacle, profile.warnings, store.remembered_name()) == (None, (), "mine")
    assert not store.descriptor("mine").draft


def test_a_file_that_got_worse_does_not_cost_the_screen(home: Path) -> None:
    """# SAFETY: Nur beim allerersten Start sitzt jemand davor, der den Grund im Terminal liest."""
    store, first = _wait_for_somebody(home, _risky(home))
    first.write_text("[machine]\n", encoding="utf-8")
    obstacle = str(app._active_profile(store, first).obstacle)
    assert "mine.toml gilt nicht" in obstacle
    # Sonst bestätigt jemand unter „Konfiguration“ die Werte, die er gerade ändern wollte.
    assert "stehen noch die Werte von davor" in obstacle
    assert store.descriptor("mine").draft


class _Accepts:
    """Eine Steuerung, die jedes Profil nimmt. Wie es ausgeht, sagt sie nie von selbst."""

    activating: str | None = None
    uses_a_card = False
    answer: ProfileActivationResult | None = ProfileActivationResult("", "accepted")
    on_failed: Callable[[], object]

    def refusal(self) -> None:
        """Die Maschine ist aus."""

    def machines(self, profile: MachineProfile) -> tuple[MachineFacts, MachineFacts]:
        """An keiner ist etwas eingerichtet."""
        return (MachineFacts(profile.machine_name, not profile.has_card),) * 2

    def activate_profile(self, *order: Any) -> ProfileActivationResult:
        assert self.answer is not None
        self.on_failed = order[-1]
        return self.answer


def test_nobody_confirms_the_old_values_after_correcting_the_file(home: Path) -> None:
    """# SAFETY: Er berichtigte darin die Schritte je Millimeter, startete nichts neu und aktivierte
    den Entwurf, wie es die Meldung sagt. Die Fräse fuhr mit den alten (B-245)."""
    store, first = _wait_for_somebody(home, _risky(home))
    manager = ProfileManager(store, _Accepts())
    ids = [warning.id for warning in manager.validate("mine").warnings]
    corrected = _risky(home, axes__x__drive__steps_per_mm=400)
    first.write_text(corrected, encoding="utf-8")

    for _ in range(2):
        answer = manager.activate("mine", store.read("mine"), ids)
        assert (answer.status, answer.reason) == ("rejected", "confirmation_required")
        assert str(first) in str(answer.message) and "neu starten" in str(answer.message)
    # Nach dem Neustart steht im Entwurf, was in der Datei steht.
    app._active_profile(store, first)
    assert store.read("mine") == corrected
    assert manager.activate("mine", store.read("mine"), ids).status == "accepted"

    # Auch in anderer Kodierung: Manche Editoren speichern so (B-245).
    first.write_text(f"{corrected}# für Holz\n", encoding="latin-1")
    answer = manager.activate("mine", store.read("mine"), ids)
    assert (answer.status, answer.reason) == ("rejected", "confirmation_required")

    # Eine Datei, die es nicht mehr gibt, sagt nichts anderes.
    first.unlink()
    assert manager.activate("mine", store.read("mine"), ids).status == "accepted"
    # Gilt erst eines, hält sie niemanden auf. Dann fragt der nächste Start.
    store.mark_active("mine")
    first.write_text(_risky(home), encoding="utf-8")
    store.put("other", corrected)
    assert manager.activate("other", store.read("other"), ids).status == "accepted"


def _asks(home: Path, first: Path | None, **options: Any) -> str | None:
    """Zwei Starts nacheinander, jeder mit frischem Gedächtnis. Was muss jemand entscheiden?"""
    one, two = (
        app._active_profile(ProfileStore(home / "profiles", **options), first).obstacle
        for _ in range(2)
    )
    assert one == two
    return one


def _running(home: Path, **options: Any) -> tuple[ProfileStore, Path, str]:
    """Eine Fräse ohne Warnungen, die schon beim ersten Start läuft."""
    first, text = home / "mine.toml", mesa_profiles.as_toml(mesa_profiles.document())
    first.write_text(text, encoding="utf-8")
    assert _asks(home, first, **options) is None
    return ProfileStore(home / "profiles", **options), first, text


def test_with_a_changed_file_nothing_starts_until_somebody_decides(home: Path) -> None:
    """# SAFETY: Die Karte antwortete nicht, und er berichtigte Adresse und Schritte darin. Es blieb
    bei den alten (B-31). Eine Meldung dazu genügte nicht: Sie ging unter, oder wer irgendein
    anderes Profil aktivierte, bekam sie nie mehr zu sehen (B-258, B-264)."""
    store, first, text = _running(home)
    corrected = _risky(home, axes__x__drive__steps_per_mm=400)
    first.write_text(corrected, encoding="utf-8")
    question = str(_asks(home, first))
    assert f"Die Profildatei {first} ist geändert." in question
    assert "Bisher galt „mine“." in question and "als Entwurf „mine-2“" in question
    assert [(one.name, one.draft, one.active) for one in store.list()] == [
        ("mine", False, True),
        ("mine-2", True, False),
    ]
    assert (store.read("mine"), store.read("mine-2")) == (text, corrected)

    # Berichtigt er sie noch einmal, steht das im selben Entwurf, bis ihn jemand ändert.
    again = _risky(home, axes__x__drive__steps_per_mm=160)
    first.write_text(again, encoding="utf-8")
    assert "als Entwurf „mine-2“" in str(_asks(home, first))
    assert store.read("mine-2") == again
    store.put("another", text)  # Auch danach liegt er nur einmal da.
    assert "als Entwurf „mine-2“" in str(_asks(home, first))
    assert [one.name for one in store.list()] == ["mine", "another", "mine-2"]
    replace_profile(store, "mine-2", corrected)
    assert "als Entwurf „mine-3“" in str(_asks(home, first))
    assert (store.read("mine-2"), store.read("mine-3")) == (corrected, again)
    # Den Entwurf aus einer Datei mit ähnlichem Namen lässt er in Ruhe.
    longer = home / "mine-3-tall.toml"
    longer.write_text(_risky(home, axes__z__travel_min_mm=-200), encoding="utf-8")
    assert "als Entwurf „mine-3-tall“" in str(_asks(home, longer))
    first.write_text(_risky(home, axes__x__drive__steps_per_mm=1600), encoding="utf-8")
    assert "als Entwurf „mine-4“" in str(_asks(home, first))
    assert store.read("mine-3-tall") == longer.read_text(encoding="utf-8")

    # Nimmt er es zurück, ist nichts mehr zu entscheiden.
    first.write_text(text, encoding="utf-8")
    assert _asks(home, first) is None


def test_whoever_activates_a_profile_has_decided(home: Path) -> None:
    store, first, _text = _running(home)
    decided = _risky(home, axes__x__drive__steps_per_mm=400)
    first.write_text(decided, encoding="utf-8")
    assert app._active_profile(store, first).obstacle is not None
    store.mark_active("mine")  # Auch das bisherige.
    assert _asks(home, first) is None

    # Was er geändert hat, bevor er zuletzt etwas aktivierte, aber nach dem Start, weiß niemand.
    running = ProfileStore(home / "profiles")
    assert app._active_profile(running, first).obstacle is None
    first.write_text(_risky(home, axes__x__drive__steps_per_mm=160), encoding="utf-8")
    running.put("other", _risky(home))
    running.mark_active("other")
    assert "Bisher galt „other“." in str(_asks(home, first))
    # Trägt er in der Datei ein, was ohnehin gilt, bleibt nichts offen. Danach meint auch der alte
    # Inhalt wieder etwas anderes.
    first.write_text(_risky(home), encoding="utf-8")
    assert _asks(home, first) is None
    first.write_text(decided, encoding="utf-8")
    assert _asks(home, first) is not None


def test_a_decision_holds_as_long_as_the_service_runs(home: Path) -> None:
    """Ändert danach jemand die Datei, hält das niemanden auf. Der nächste Start fragt."""
    store, first, _text = _running(home)
    manager = ProfileManager(store, _Accepts())
    first.write_text(_risky(home), encoding="utf-8")
    assert app._active_profile(store, first).obstacle is not None
    store.mark_active("mine")
    first.write_text(_risky(home, axes__x__drive__steps_per_mm=160), encoding="utf-8")
    store.put("other", store.read("mine"))
    assert manager.activate("other", store.read("other")).status == "accepted"


def test_whoever_names_the_simulator_never_moves_the_mill(
    home: Path, repository_root: Path
) -> None:
    """# SAFETY: Er wollte gefahrlos probieren, nannte beim Start „sim.toml“ und bewegte die echte
    Maschine. Auf dem Bildschirm stand „Keine Meldungen“ (B-263)."""
    simulator = repository_root / "profiles/sim.toml"
    store, first, _text = _running(home, program_file=simulator)
    question = str(_asks(home, simulator, program_file=simulator))
    assert f"eine andere Profildatei genannt als bisher: {simulator}." in question
    assert "als Entwurf „sim“" in question
    # Ebenso, wenn er es in seiner eigenen Datei einträgt.
    first.write_text(simulator.read_text(encoding="utf-8"), encoding="utf-8")
    assert "ist geändert" in str(_asks(home, first, program_file=simulator))
    first.write_text(_risky(home), encoding="utf-8")
    assert "als Entwurf „mine-2“" in str(_asks(home, first, program_file=simulator))
    assert store.read("sim") == simulator.read_text(encoding="utf-8")

    # Vertippt er sich, zählt die Datei auch nicht still als die alte.
    question = str(_asks(home, home / "mein.toml", program_file=simulator))
    assert "genannt als bisher" in question and "Sie fehlt oder ist nicht zu lesen." in question
    assert "Entwurf" not in question


@pytest.fixture
def cannot_be_read(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[Path, str], None]]:
    """Macht eine Datei unlesbar. Rechte allein genügen nicht, die Tests laufen auch als root."""
    monkeypatch.setattr("core.profile_manager._WAITS_FOR_THE_FILE_SECONDS", 0.2)
    waiting, is_over = list[Path](), threading.Event()

    def let_go() -> None:
        """Lass nach 6 s jeden los, der noch wartet. Sonst hinge der ganze Test."""
        is_over.wait(6.0)
        while not is_over.wait(0.05):
            for path in waiting:
                with suppress(OSError):  # Es wartet niemand.
                    if path.is_fifo():
                        os.close(os.open(path, os.O_WRONLY | os.O_NONBLOCK))

    def make(path: Path, how: str) -> None:
        path.unlink()
        if how == "locked":
            path.mkdir()
        elif how == "hangs":
            # Wer eine Warteschlange liest, wartet, bis jemand hineinschreibt, so wie bei einer
            # Platte, die klemmt.
            os.mkfifo(path)
            waiting.append(path)

    helper = threading.Thread(target=let_go)
    helper.start()
    yield make
    is_over.set()
    helper.join()


@pytest.mark.parametrize("how", ["gone", "locked", "hangs"])
def test_a_file_that_cannot_be_read_may_have_changed(
    home: Path, cannot_be_read: Callable[[Path, str], None], how: str
) -> None:
    """# SAFETY: Er hatte darin die Schritte berichtigt, und die Frage stand schon da. Dann zog er
    den Stick ab und startete neu. Die Fräse lief still mit den alten Werten (B-274)."""
    store, first, text = _running(home)
    first.write_text(_risky(home), encoding="utf-8")
    assert "ist geändert" in str(_asks(home, first))
    for _ in range(2):
        cannot_be_read(first, how)
        begin = time.monotonic()
        question = str(_asks(home, first))
        assert time.monotonic() - begin < 5.0
        assert f"Die Profildatei {first} fehlt oder ist nicht zu lesen." in question
        assert "Ist sie wieder da, sieht „Steuerung neu starten“ noch einmal nach." in question
        assert "Bisher galt „mine“." in question
        assert "Entwurf" not in question
        first.rmdir() if how == "locked" else first.unlink(missing_ok=how == "gone")
        # Kommt sie unverändert wieder, ist nichts zu entscheiden.
        first.write_text(text, encoding="utf-8")
        assert _asks(home, first) is None
    assert store.read("mine") == text


@pytest.mark.parametrize("is_edited", [False, True])
def test_the_screen_comes_up_even_if_the_first_file_never_answers(
    home: Path, cannot_be_read: Callable[[Path, str], None], is_edited: bool
) -> None:
    """Beim ersten Start wartete der Service ohne Ende auf den Stick, und niemand sah, warum
    (B-280)."""
    store, first = ProfileStore(home / "profiles"), home / "mine.toml"
    first.write_text(_risky(home), encoding="utf-8")
    if is_edited:
        assert app._active_profile(store, first).obstacle is not None
        replace_profile(store, "mine", _risky(home, axes__x__drive__steps_per_mm=640))
    cannot_be_read(first, "hangs")
    begin = time.monotonic()
    obstacle = str(app._active_profile(store, first).obstacle)
    assert time.monotonic() - begin < 5.0
    assert f"{first} antwortet nicht." in obstacle
    first.unlink()
    first.write_text(_risky(home), encoding="utf-8")
    assert "antwortet nicht" not in str(app._active_profile(store, first).obstacle)


def test_activating_does_not_wait_for_a_file_that_never_answers(
    home: Path, cannot_be_read: Callable[[Path, str], None]
) -> None:
    """# SAFETY: Dieselbe Schleife trägt auch „Stopp“."""
    store, first, _text = _running(home)
    first.write_text(_risky(home), encoding="utf-8")
    assert app._active_profile(store, first).obstacle is not None
    cannot_be_read(first, "hangs")
    begin = time.monotonic()
    assert store.corrected_file is None
    assert time.monotonic() - begin < 5.0


def test_a_missing_file_counts_once_somebody_has_decided(home: Path) -> None:
    """Sonst müsste er bei jedem Start entscheiden, der die Datei nach dem Installieren löscht."""
    _store, first, text = _running(home)

    def start() -> tuple[ProfileStore, str | None]:
        store = ProfileStore(home / "profiles")
        return store, app._active_profile(store, first).obstacle

    first.unlink()
    store, question = start()
    assert question is not None
    store.mark_active("mine")
    assert store.what_is_undecided(first) == []
    assert _asks(home, first) is None
    # Auch nicht, wenn jemand dazwischen eine andere genannt und es sich anders überlegt hat.
    elsewhere = home / "elsewhere.toml"
    elsewhere.write_text(_risky(home), encoding="utf-8")
    assert _asks(home, elsewhere) is not None
    assert _asks(home, first) is None
    # Unverändert ist sie dieselbe wie davor, geändert nicht.
    store.put("other", _risky(home, axes__x__drive__steps_per_mm=640))
    first.write_text(_risky(home), encoding="utf-8")
    assert "ist geändert" in str(_asks(home, first))
    # SAFETY: Die Frage bleibt offen, auch wenn der Stick wieder weg ist (B-274).
    first.unlink()
    assert "fehlt oder ist nicht zu lesen" in str(_asks(home, first))
    store, _ = start()
    store.mark_active("other")
    first.write_text(text, encoding="utf-8")
    assert _asks(home, first) is None
    # Seit sie wieder da war, ist es auch neu, wenn sie fehlt.
    first.unlink()
    assert "fehlt oder ist nicht zu lesen" in str(_asks(home, first))


def test_a_profile_changed_by_hand_moves_nothing_until_somebody_decides(
    home: Path, repository_root: Path
) -> None:
    """# SAFETY: Am Bildschirm ist das aktive Profil schreibgeschützt, für einen Editor nicht.
    „Konfiguration“ zeigte dann die neuen Werte, die Maschine fuhr mit den alten, und nach dem
    nächsten Einschalten mit denen, die niemand gelesen hatte."""
    without = {"program_file": repository_root / "profiles/sim.toml"}
    store, first, text = _running(home)
    kept = store.path_for("mine")
    assert [one.changed_by_hand for one in store.list()] == [False]
    # Nur ein Kommentar ändert an der Maschine nichts.
    kept.write_text(f"# Von mir.\n{text}", encoding="utf-8")
    assert _asks(home, first) is None

    other = _with_other_steps(home)
    kept.write_text(other, encoding="utf-8")
    question = str(_asks(home, first))
    assert "Das Profil „mine“ ist in der Ablage geändert" in question
    assert "Bisher galt „mine“." in question and "als Entwurf" not in question
    # Auch, wenn niemand eine Datei nennt. Dann hilft auch keine andere Zeile im Terminal.
    assert _asks(home, None, **without) == question
    by_hand = str(_asks(home, None, **without, is_by_hand=True))
    assert "Ohne „--profile“" not in by_hand
    assert [one.changed_by_hand for one in store.list()] == [True]
    assert store.read_activated("mine") == text, "damit fuhr die Maschine"
    assert "in der Ablage geändert" in " ".join(store.what_is_undecided(first))
    # Aktiviert er es wieder, kennt er es.
    store.mark_active("mine")
    assert _asks(home, first) is None
    assert [one.changed_by_hand for one in store.list()] == [False]
    # Was gar kein Profil mehr ist, sagt selbst, warum.
    kept.write_text("name = ", encoding="utf-8")
    assert "gilt nicht" in str(_asks(home, first))


def test_whose_zero_points_were_in_force_does_not_depend_on_the_file(
    home: Path, repository_root: Path
) -> None:
    """# SAFETY: Jemand berichtigte darin den Namen der Maschine oder vertippte sich. Niemand sagte
    ihm, dass Nullpunkte und Werkzeuge bei der bisherigen bleiben."""
    store, first, text = _running(home)
    simulator = repository_root / "profiles/sim.toml"

    def in_force() -> MachineIdentity:
        store = ProfileStore(home / "profiles", program_file=simulator)
        return app._active_profile(store, first).identity

    before = in_force()
    name = json.dumps(before.name)
    assert text.count(name) == 1
    for changed in (text.replace(name, '"Andere"'), "name = "):
        store.path_for("mine").write_text(changed, encoding="utf-8")
        assert in_force() == before
    # Bis dahin hob das niemand auf. Dann sagt es nur die Datei, falls sie sich lesen lässt.
    state = home / "profiles" / ".profiles.json"
    document = json.loads(state.read_text("utf-8"))
    del document["in_force"]["text"]
    state.write_text(json.dumps(document), encoding="utf-8")
    store.path_for("mine").write_text(text.replace(name, '"Andere"'), encoding="utf-8")
    assert in_force() == MachineIdentity("Andere", before.is_simulated)
    store.path_for("mine").write_text(text, encoding="utf-8")
    assert in_force() == before
    assert json.loads(state.read_text("utf-8"))["in_force"]["text"] == text, "ab jetzt weiß er es"


def test_a_new_version_that_knows_a_new_danger_asks_before_it_moves_anything(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """# SAFETY: Nach einem Update stand sie nur unter „Diagnose“. Bestätigt hatte sie niemand."""
    store, first = _wait_for_somebody(home, _risky(home))
    store.mark_active("mine")
    assert _asks(home, first) is None

    before = profile_check.check_profile

    def knows_more(profile: MachineProfile) -> Any:
        issues, warnings = before(profile)
        return issues, [*warnings, ProfileWarning("new", "axes.x", "Davon wusste niemand.")]

    monkeypatch.setattr(profile_check, "check_profile", knows_more)
    question = str(_asks(home, first))
    assert "Zu diesem Profil gibt es noch eine Warnung zu bestätigen" in question
    assert "Davon wusste niemand." in question
    # Das Update sagt es schon vorher.
    assert main(["--check", "--profile", str(first)]) == 0
    assert "Davon wusste niemand." in capsys.readouterr().out
    store.mark_active("mine")
    assert _asks(home, first) is None


def test_a_version_that_remembers_nothing_yet_asks_only_about_warnings(
    home: Path, repository_root: Path
) -> None:
    """Bis LP-9 hielt der Service nicht fest, was bestätigt ist."""
    _store, first, _text = _running(home)
    state = home / "profiles" / ".profiles.json"

    def forget() -> None:
        document = json.loads(state.read_text("utf-8"))
        del document["in_force"]
        state.write_text(json.dumps(document), encoding="utf-8")

    forget()
    assert _asks(home, first) is None
    assert json.loads(state.read_text("utf-8"))["in_force"] is not None, "ab jetzt weiß er es"

    store = ProfileStore(home / "profiles")
    store.put("risky", _risky(home))
    store.mark_active("risky")
    forget()
    simulator = repository_root / "profiles/sim.toml"
    assert "eine Warnung zu bestätigen" in str(_asks(home, None, program_file=simulator))


def test_whoever_names_a_file_by_hand_means_it_every_time(
    home: Path, repository_root: Path
) -> None:
    """# SAFETY: Beim ersten Mal wählte er das Profil der Karte. Beim nächsten Mal tippte er
    dasselbe, um zu probieren, und die echte Maschine fuhr, ohne ein Wort (B-276)."""
    simulator = repository_root / "profiles/sim.toml"
    _store, first, text = _running(home, program_file=simulator)
    by_hand = {"program_file": simulator, "is_by_hand": True}
    other = home / "other.toml"
    other.write_text(_risky(home), encoding="utf-8")
    for file in (simulator, simulator, other, other, home / "nowhere.toml", home / "nowhere.toml"):
        question = str(_asks(home, file, **by_hand))
        assert "Bisher galt „mine“." in question, file
        # Wer täglich so startet, liest auch, wie es ohne die Frage geht, und womit.
        way = "Ohne „--profile“ startet sie gleich mit „mine“, also mit der echten Maschine."
        assert question.endswith(way), file
        store = ProfileStore(home / "profiles", **by_hand)
        app._active_profile(store, file)
        store.mark_active("mine")
        # Bis der Service endet, gilt die Entscheidung. Sonst bliebe sie nach jedem Ausfall aus.
        assert store.what_is_undecided(file) == []
        assert app._active_profile(store, file).obstacle is None
    assert _asks(home, first, **by_hand) is None  # Sie lautet wie das, was gilt.
    assert _asks(home, None, **by_hand) is None  # So, wie es die Meldung sagt.

    # Kam ein Aktivieren nicht zu Ende, fragt er auch ohne. Dann verspricht er nichts anderes.
    store = ProfileStore(home / "profiles", **by_hand)
    store.begin_activation("mine")
    question = str(_asks(home, simulator, **by_hand))
    assert "nicht zu Ende gekommen" in question and "Ohne „--profile“" not in question
    store.mark_active("mine")
    # Ebenso, wenn das Profil, das gilt, selbst nicht mehr zu laden ist.
    kept = store.path_for("mine")
    kept.rename(home / "lost.toml")
    question = str(_asks(home, simulator, **by_hand))
    assert "genannt als bisher" in question and "Ohne „--profile“" not in question
    (home / "lost.toml").rename(kept)

    # Nennt sie der Dienst, hat es jemand so eingerichtet und einmal entschieden.
    question = str(_asks(home, simulator, program_file=simulator))
    assert "Bisher galt „mine“." in question and "--profile" not in question
    store = ProfileStore(home / "profiles", program_file=simulator)
    app._active_profile(store, simulator)
    store.mark_active("mine")
    assert _asks(home, simulator, program_file=simulator) is None

    # Zwei Simulatoren bewegen nichts. Nach manchem Update lauten sie anders.
    app._active_profile(store, simulator)
    replace_profile(
        store, "sim", text := simulator.read_text(encoding="utf-8").replace("400.0", "500.0")
    )
    assert text != simulator.read_text(encoding="utf-8")
    store.mark_active("sim")
    assert _asks(home, simulator, **by_hand) is None
    # Nennt die Datei dagegen eine Karte, bewegt sich ohne sie nichts.
    question = str(_asks(home, other, **by_hand))
    assert question.endswith("Ohne „--profile“ startet sie gleich mit „sim“.")


def test_without_a_file_there_is_nothing_to_ask_about(
    home: Path, repository_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Beim Update hieß es, eine andere Profildatei sei genannt und die Steuerung starte nicht.
    Beides stimmte nicht (B-277)."""
    simulator = repository_root / "profiles/sim.toml"
    store, first, text = _running(home, program_file=simulator)
    for by_hand in (False, True):
        assert _asks(home, None, program_file=simulator, is_by_hand=by_hand) is None
    assert main(["--check"]) == 0
    assert capsys.readouterr().out == "Das Profil „mine“ passt zu dieser Fassung.\n"
    first.write_text(_risky(home), encoding="utf-8")
    assert _asks(home, None, program_file=simulator) is None
    # Was mit der eigenen ist, bleibt offen, auch wenn dazwischen jemand etwas aktiviert.
    store = ProfileStore(home / "profiles", program_file=simulator)
    app._active_profile(store, None)
    store.put("other", text)
    store.mark_active("other")
    assert "ist geändert" in str(_asks(home, first, program_file=simulator))


def test_only_the_values_of_the_file_count(home: Path) -> None:
    """Sonst bliebe die Steuerung aus, weil ein Editor die Zeilen anders beendet."""
    _store, first, text = _running(home)
    turned = _turned_around(mesa_profiles.document())
    moved = home / "elsewhere" / "mine.toml"
    moved.parent.mkdir()
    for file, same in (
        (first, f"{text}# eins\n"),
        (first, text.replace("\n", "\r\n")),
        (first, re.sub(r"= (\d+)\n", r"= \1.0\n", text)),
        (first, mesa_profiles.as_toml(turned)),
        (first, f"{text}# TODO: nachmessen\n"),
        (moved, text),
    ):
        assert file == moved or same != text
        file.write_text(same, encoding="utf-8", newline="")
        assert _asks(home, file) is None, same[:80]
    # „true“ und „1“ sind verschiedene Werte.
    as_number = text.replace("= false\n", "= 0\n")
    assert as_number != text
    moved.write_text(as_number, encoding="utf-8")
    assert _asks(home, moved) is not None


def _turned_around(node: Mapping[str, Any]) -> dict[str, Any]:
    """Dieselben Werte, aber jeder Abschnitt steht an einer anderen Stelle."""
    return {
        key: _turned_around(value) if isinstance(value, dict) else value
        for key, value in reversed(node.items())
    }


def test_a_finished_file_is_another_one(home: Path) -> None:
    """Mit einem TODO gilt sie nicht. Ist es weg, hat sie jemand fertig ausgefüllt."""
    store, first, _text = _running(home)
    first.write_text(f"{_risky(home)}# TODO\n", encoding="utf-8")
    assert app._active_profile(store, first).obstacle is not None
    store.mark_active("mine")
    assert _asks(home, first) is None
    first.write_text(_risky(home), encoding="utf-8")
    assert "ist geändert" in str(_asks(home, first))


def test_the_same_values_keep_their_profile(home: Path, repository_root: Path) -> None:
    """Bei jedem Wechsel zwischen Maschine und Simulator entstand sonst ein weiteres Profil, ohne
    die Werkzeuge und Nullpunkte des ersten (B-277)."""
    simulator = repository_root / "profiles/sim.toml"
    store, first, text = _running(home, program_file=simulator)
    for file, name in ((simulator, "sim"), (first, "mine")) * 2:
        assert f"„{name}“" in str(_asks(home, file, program_file=simulator))
        store = ProfileStore(home / "profiles", program_file=simulator)
        app._active_profile(store, file)
        store.mark_active(name)
    assert sorted(one.name for one in store.list()) == ["mine", "sim"]
    # Gibt es mehrere, heißt es am besten wie die Datei.
    store.put("a-copy", simulator.read_text(encoding="utf-8"))
    question = str(_asks(home, simulator, program_file=simulator))
    assert "Dasselbe steht schon im Profil „sim“." in question and "Entwurf" not in question
    assert store.read("mine") == text


def test_an_update_of_the_program_decides_nothing(home: Path, repository_root: Path) -> None:
    """Wer ohne eigene Datei installiert, startet mit der vom Simulator. Die ändert manches Update,
    und nicht er. Wird daraus aber von Hand eine für seine Karte, meint er seine Maschine."""
    shipped, simulator = (
        home / "sim.toml",
        (repository_root / "profiles/sim.toml").read_text("utf-8"),
    )
    shipped.write_text(simulator, encoding="utf-8")
    assert _asks(home, shipped, program_file=shipped) is None
    store = ProfileStore(home / "profiles", program_file=shipped)
    updated = simulator.replace('name = "Simulator"', 'name = "Simulator 2"')
    assert updated != simulator
    store.put("mine", _risky(home, axes__x__drive__steps_per_mm=640))
    for active in ("sim", "mine"):
        store.mark_active(active)
        shipped.write_text(updated, encoding="utf-8")
        assert _asks(home, shipped, program_file=shipped) is None, active
        shipped.write_text(_risky(home), encoding="utf-8")
        assert "ist geändert" in str(_asks(home, shipped, program_file=shipped)), active
        # Auch darüber entscheidet er nur einmal.
        app._active_profile(store, shipped)
        store.mark_active(active)
        assert _asks(home, shipped, program_file=shipped) is None, active
        shipped.write_text(simulator, encoding="utf-8")
        assert _asks(home, shipped, program_file=shipped) is None, active
    # Fehlt sie, hat das Programm einen Schaden. Gemeint hat damit niemand etwas.
    placeholder = home / "placeholder.toml"
    shipped.rename(placeholder)
    assert _asks(home, shipped, program_file=shipped) is None


def test_nobody_is_asked_about_an_untouched_file(home: Path) -> None:
    """# SAFETY: Er berichtigte den Entwurf auf der Seite und aktivierte ihn. Am nächsten Tag hieß
    es, die Datei laute anders. Wer dem folgte, trug die alten Werte wieder ein (B-258)."""
    store, first = _wait_for_somebody(home, _risky(home))
    replace_profile(store, "mine", _risky(home, axes__x__drive__steps_per_mm=640))
    store.mark_active("mine")
    assert _asks(home, first) is None
    first.write_text(_risky(home, axes__x__drive__steps_per_mm=160), encoding="utf-8")
    assert _asks(home, first) is not None


@pytest.mark.parametrize("is_there", [True, False])
def test_a_store_from_before_asks_once(
    home: Path, monkeypatch: pytest.MonkeyPatch, repository_root: Path, is_there: bool
) -> None:
    """# SAFETY: Er hatte die Datei vor dem Update geändert. Ob sie seitdem anders ist oder das
    Profil weiterentwickelt, weiß niemand mehr, und gefragt hat auch niemand (B-276)."""
    first = home / "mine.toml"
    if is_there:
        first.write_text(_risky(home), encoding="utf-8")
    store = ProfileStore(home / "profiles")
    store.put("mine", _with_other_steps(home))
    # So steht es auch in einer Fassung vom 30.12.2026, mit der Prüfsumme des ganzen Textes.
    state = {"active": "mine", "drafts": [], "from_file": None, "file_seen": "0" * 64}
    (home / "profiles" / ".profiles.json").write_text(json.dumps(state), encoding="utf-8")

    # Der Dienst nennt meist die vom Programm. Dann ist nichts zu entscheiden, auch nicht, wenn sich
    # das auf einer vollen Platte nicht vermerken lässt.
    simulator = repository_root / "profiles/sim.toml"
    with monkeypatch.context() as patch:
        patch.setattr(ProfileStore, "_atomic_write", _is_full)
        assert _asks(home, simulator, program_file=simulator) is None
        assert "Bisher galt „mine“." in str(app._active_profile(store, first).obstacle)
    question = str(_asks(home, first))
    assert ("lautet anders als das Profil, das gilt." if is_there else "fehlt oder ist") in question
    app._active_profile(store, first)
    store.mark_active("mine")
    assert _asks(home, first) is None
    first.write_text(_risky(home, axes__x__drive__steps_per_mm=160), encoding="utf-8")
    # Was in der fehlenden stand, wusste nie jemand.
    assert ("ist geändert" if is_there else "lautet anders als") in str(_asks(home, first))


@pytest.mark.parametrize("content", [None, ""])
def test_a_named_file_is_compared_with_what_was_activated(home: Path, content: str | None) -> None:
    """Die Datei des aktiven Profils ist weg oder leer. Dann hieß es, die vom Start laute anders,
    auch wenn Wort für Wort dasselbe darin stand."""
    first = home / "mine.toml"
    first.write_text(_risky(home), encoding="utf-8")
    store, _ = _wait_for_somebody(home, _risky(home))
    store.mark_active("mine")
    assert _asks(home, first) is None
    file = home / "profiles" / "mine.toml"
    file.unlink() if content is None else file.write_text(content, encoding="utf-8")
    for is_by_hand in (False, True):
        question = str(_asks(home, first, is_by_hand=is_by_hand))
        assert "lautet anders" not in question, question
        assert "„mine“" in question
    # Ändert jemand sie, sagt es das weiterhin.
    first.write_text(_with_other_steps(home), encoding="utf-8")
    assert f"Die Profildatei {first} ist geändert." in str(_asks(home, first, is_by_hand=True))


def _is_full(*_: object) -> None:
    raise ProfileStoreError("Es ist kein Platz mehr.", reason="internal_error")


@pytest.mark.parametrize(
    ("name", "text", "encoding", "reason"),
    [
        ("mine", "# für Holz\n", "latin-1", "nicht in UTF-8 gespeichert"),
        ("mine", f'[more]\nlong = "{"x" * 256 * 1024}"\n', "utf-8", "länger als 256 KiB"),
        ("Fräse 2", "# zwei\n[more]\n", "utf-8", "„fraese-2.toml“"),
        ("other", "das ist kein TOML", "utf-8", None),
    ],
)
def test_nothing_starts_even_if_the_file_cannot_be_a_draft(
    home: Path, name: str, text: str, encoding: str, reason: str | None
) -> None:
    """# SAFETY: Woran es liegt, steht dabei. Still beim alten zu bleiben, wäre gefährlich."""
    _store, _first, before = _running(home)
    file = home / f"{name}.toml"
    file.write_text(f"{before}{text}", encoding=encoding)
    question = str(_asks(home, file))
    assert "Bisher galt „mine“." in question
    assert (f"Entwurf „{name}“ bereit" if reason is None else reason) in question


def test_a_full_disk_leaves_the_question_open(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """# SAFETY: Ohne Platz für den Entwurf bliebe sonst alles beim Alten."""
    store, first, _text = _running(home)
    first.write_text(_risky(home), encoding="utf-8")
    monkeypatch.setattr(store, "_atomic_write", _is_full)
    question = str(app._active_profile(store, first).obstacle)
    assert "ließ sich nicht als Entwurf ablegen. Es ist kein Platz mehr." in question


@pytest.mark.parametrize(
    ("step", "number", "reason"),
    [
        ("tempfile.mkstemp", errno.EACCES, "Die Rechte reichen dafür nicht."),
        ("tempfile.mkstemp", errno.EROFS, "Die Festplatte lässt sich nur lesen."),
        ("os.fsync", errno.ENOSPC, "Die Festplatte ist voll."),
    ],
)
def test_a_store_that_cannot_be_written_does_not_cost_the_screen(
    home: Path, monkeypatch: pytest.MonkeyPatch, step: str, number: int, reason: str
) -> None:
    """# SAFETY: Der Service endete mit einem Fehler, und der Bildschirm blieb schwarz (B-277)."""
    store, first, _text = _running(home)
    first.write_text(_risky(home), encoding="utf-8")

    def fails(*_: object, **__: object) -> None:
        raise OSError(number, os.strerror(number))

    monkeypatch.setattr(f"core.profile_manager.{step}", fails)
    question = str(app._active_profile(store, first).obstacle)
    assert "ist geändert" in question and "ließ sich nicht als Entwurf ablegen" in question
    assert reason in question


def test_nobody_confirms_the_draft_of_a_file_that_has_changed_again(home: Path) -> None:
    """# SAFETY: Im Entwurf stehen die Werte von davor (B-245)."""
    store, first, _text = _running(home)
    manager = ProfileManager(store, _Accepts())
    corrected = _risky(home, axes__x__drive__steps_per_mm=400)
    ids = [warning.id for warning in mesa_profiles.load(home, axes__y__switches__max=None).warnings]
    first.write_text(_risky(home), encoding="utf-8")
    # Solange die Steuerung läuft, hält die Datei niemanden auf. Der nächste Start fragt.
    store.put("other", corrected)
    assert manager.activate("other", corrected, ids).status == "accepted"
    app._active_profile(store, first)
    first.write_text(corrected, encoding="utf-8")
    answer = manager.activate("mine-2", store.read("mine-2"), ids)
    assert (answer.status, answer.reason) == ("rejected", "confirmation_required")
    assert str(first) in str(answer.message) and "neu starten" in str(answer.message)
    app._active_profile(store, first)
    assert manager.activate("mine-2", store.read("mine-2"), ids).status == "accepted"


def test_an_interrupted_activation_is_not_forgotten(home: Path) -> None:
    """# SAFETY: Der Service endete, während das neue Profil startete. Danach lief wieder das alte,
    und niemand sagte es (B-266)."""
    store, first, text = _running(home)
    manager = ProfileManager(store, _Accepts())
    store.put("neu", text)
    assert manager.activate("neu", text).status == "accepted"
    question = str(_asks(home, first))
    assert "Das Aktivieren von „neu“ ist nicht zu Ende gekommen." in question
    assert "Bisher galt „mine“." in question
    assert "Entwurf" not in question and "Dasselbe" not in question

    # Scheitert danach ein drittes, ist das noch immer nicht entschieden.
    store.put("drittes", text)
    assert manager.activate("drittes", text).status == "accepted"
    assert "„drittes“ ist nicht" in str(_asks(home, first))
    manager._give_up()
    assert "„neu“ ist nicht" in str(_asks(home, first))
    # Auch wenn inzwischen jemand einen Entwurf speichert.
    store.put("viertes", text)
    assert "„neu“ ist nicht" in str(_asks(home, first))
    store.mark_active("neu")
    assert _asks(home, first) is None


@pytest.mark.parametrize("fails", ["rejected", "raises", "later"])
def test_an_activation_that_came_to_nothing_leaves_no_question(home: Path, fails: str) -> None:
    store, first, text = _running(home)
    control = _Accepts()
    manager = ProfileManager(store, control)
    store.put("neu", text)
    if fails == "rejected":
        control.answer = ProfileActivationResult("neu", "rejected", "wrong_mode", "Erst aus.")
    elif fails == "raises":
        control.answer = None
    with pytest.raises(AssertionError) if fails == "raises" else nullcontext():
        manager.activate("neu", text)
    if fails == "later":
        control.on_failed()
    assert _asks(home, first) is None


def test_without_a_note_nothing_is_activated(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """# SAFETY: Endete der Service mitten darin, wüsste es sonst niemand. Und danach ließe sich
    auch nicht vermerken, dass es gilt."""
    store, _first, text = _running(home)
    store.put("neu", text)
    monkeypatch.setattr(store, "_atomic_write", _is_full)
    with pytest.raises(ProfileStoreError, match="kein Platz"):
        ProfileManager(store, _Accepts()).activate("neu", text)


def test_a_broken_store_does_not_keep_anybody_from_activating(home: Path) -> None:
    """Das schreibt sie neu. Bis dahin startet ohnehin nichts."""
    store, first, text = _running(home)
    metadata = home / "profiles" / ".profiles.json"
    metadata.write_text("{", encoding="utf-8")
    assert ProfileManager(store, _Accepts()).activate("mine", text).status == "accepted"
    assert metadata.read_text(encoding="utf-8") == "{"
    assert "nicht zu lesen" in str(app._active_profile(store, first).obstacle)


def test_a_lost_profile_does_not_hide_the_question(home: Path) -> None:
    """# SAFETY: Wer nur das eine liest und irgendein anderes aktiviert, erführe es nie."""
    store, first, _text = _running(home)
    (home / "profiles" / "mine.toml").unlink()
    first.write_text(_risky(home), encoding="utf-8")
    obstacle = str(app._active_profile(store, first).obstacle)
    assert "„mine“ lässt sich nicht laden" in obstacle and f"{first} ist geändert" in obstacle


def test_a_draft_corrected_by_hand_counts_as_well(home: Path) -> None:
    """# SAFETY: Wer ihn in der Ablage berichtigte, bekam ihn beim nächsten Start still wieder durch
    die alte Datei ersetzt (B-228)."""
    store, first = _wait_for_somebody(home, _risky(home))
    corrected = _risky(home, axes__x__drive__steps_per_mm=400)
    (home / "profiles" / "mine.toml").write_text(corrected, encoding="utf-8")
    obstacle = str(app._active_profile(store, first).obstacle)
    assert f"{first} zählt nicht mehr" in obstacle
    assert store.read("mine") == corrected


def test_another_file_counts_only_as_long_as_there_is_no_draft(home: Path) -> None:
    """Wer noch einmal installiert und dabei sein Profil nicht nennt, bekäme sonst den Simulator."""
    store, first = _wait_for_somebody(home, _risky(home))
    other = home / "other.toml"
    other.write_text(mesa_profiles.as_toml(mesa_profiles.document()), encoding="utf-8")
    obstacle = str(app._active_profile(store, other).obstacle)
    assert f"{other} zählt nicht, denn es gibt schon andere Entwürfe" in obstacle
    assert [profile.name for profile in store.list()] == ["mine"]
    # Ohne eine Datei gilt erst recht keine, auch nicht die vom Programm.
    shipped = ProfileStore(home / "profiles", program_file=other)
    obstacle = str(app._active_profile(shipped, None).obstacle)
    assert obstacle.startswith("Es ist noch kein Profil aktiviert. Unter")
    assert [profile.name for profile in store.list()] == ["mine"]
    # Die eigene zählt danach weiter.
    first.write_text(mesa_profiles.as_toml(mesa_profiles.document()), encoding="utf-8")
    assert app._active_profile(store, first).obstacle is None


@pytest.mark.parametrize(
    ("file", "better"),
    [
        ("Meine_Fraese", "meine-fraese"),
        ("7i95", "profil-7i95"),
        ("Fräse Süd", "fraese-sued"),
        ("__", "profil"),
    ],
)
def test_a_file_whose_name_does_not_fit_is_named_before_anything_happens(
    home: Path, capsys: pytest.CaptureFixture[str], file: str, better: str
) -> None:
    """„--check“ sagte „passt“. Danach blieb die Steuerung aus, und die Liste war leer (B-230)."""
    path = home / f"{file}.toml"
    path.write_text(_risky(home), encoding="utf-8")
    assert main(["--check", "--profile", str(path)]) == 2
    passed, said = capsys.readouterr()
    assert passed == "" and f"„{file}.toml“" in said and f"„{better}.toml“" in said
    assert better in str(app._active_profile(ProfileStore(home / "profiles"), path).obstacle)


def test_the_finished_service_lets_others_watch(
    repository_root: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Freigabe und Zugang sind einzeln geprüft. Hier zählt, dass der Service sie auch benutzt."""
    release = home / "etc" / "lan-access.toml"
    load_setup(repository_root).write_release(
        release, "127.0.0.1", ["127.0.0.1"], "Kühler Stahl 42", group=None
    )
    monkeypatch.setattr(RuntimeSupervisor, "start", lambda _self: None)
    trust = ssl.create_default_context(cafile=str(release.with_suffix(".pem")))
    profile = repository_root / "profiles" / "sim.toml"

    async def scenario() -> tuple[str, str]:
        async with (
            _service(home, monkeypatch, profile, lan_access_config_path=release) as (address, key),
            connect(f"ws://{address}/ws", max_size=None) as screen,
        ):
            await log_in(screen, key)
            access = (await _status_until(screen, lambda _status: True))["access"]
            assert isinstance(access, dict)
            network = access["network"]
            async with connect(f"{network['address']}/ws".replace("https", "wss"), ssl=trust) as w:
                return network["state"], json.loads(await w.recv())["method"]

    assert asyncio.run(scenario()) == ("open", "password")


def test_the_named_release_is_the_one_that_counts(
    repository_root: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: list[object] = []

    async def noted(*arguments: object, **_options: object) -> None:
        given.extend(arguments)

    monkeypatch.setattr(app, "run_service", noted)
    assert main(["--lan-access-config", str(home / "mine.toml")]) == 0
    assert given[-1] == home / "mine.toml"


@pytest.mark.usefixtures("refused")
def test_a_first_profile_that_does_not_count_is_not_remembered(
    repository_root: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Danach startete der Service sonst mit keinem Profil mehr."""
    unfinished = str(repository_root / "profiles" / "vorlage-mesa.toml")
    (home / "ui").mkdir()
    (home / "ui" / "index.html").write_text("<main></main>", encoding="utf-8")

    assert main(["--profile", unfinished, "--ui-directory", str(home / "ui")]) == 2
    assert "TODO" in capsys.readouterr().err
    assert ProfileStore(home / "profiles").remembered_name() is None


def test_who_starts_the_service_reads_which_profile_applies(
    repository_root: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """# SAFETY: ``--profile`` zählt nur beim ersten Mal. Wer den Simulator nennt, bekäme sonst ohne
    ein Wort die echte Karte."""
    profile = repository_root / "profiles" / "sim.toml"
    monkeypatch.setattr(RuntimeSupervisor, "start", lambda _self: None)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)

    async def output(path: Path | None) -> str:
        async with _service(home, monkeypatch, path):
            await asyncio.sleep(0.1)
        return capsys.readouterr().out

    assert "Es gilt das Profil „sim“." in asyncio.run(output(profile))
    store = ProfileStore(home / "profiles")
    store.put("mill", profile.read_text(encoding="utf-8"))
    store.mark_active("mill")
    said = asyncio.run(output(profile))
    assert "Achtung: Es gilt das zuletzt aktivierte Profil „mill“, nicht „sim“." in said
    # Wer keines nennt, hat auch kein anderes gemeint.
    said = asyncio.run(output(None))
    assert "Es gilt das Profil „mill“." in said and "Achtung" not in said


_USER = "0::/user.slice/user-1000.slice/user@1000.service"


@pytest.mark.parametrize(
    ("groups", "is_by_hand"),
    [
        # Auch wenn eine Shell davor steht oder das Rechnersystem die alte Art benutzt.
        ("0::/system.slice/xoriand.service\n", False),
        (
            "2:pids:/system.slice/xoriand.service\n1:name=systemd:/system.slice/xoriand.service\n0::/\n",
            False,
        ),
        (f"{_USER}/app.slice/app-org.gnome.Terminal.slice/vte-spawn-1.scope\n", True),
        # So sieht es mit „systemd-run --user“ aus, und mit einem Symbol unter KDE.
        (f"{_USER}/app.slice/run-r12.service\n", True),
        ("0::/system.slice/my-xoriand.service\n", True),
        # Den Namen kann jeder auch einer eigenen Unit geben.
        (f"{_USER}/app.slice/xoriand.service\n", True),
        ("0::/\n", True),
        (None, True),
    ],
)
def test_the_service_knows_whether_somebody_has_started_it_by_hand(
    home: Path, monkeypatch: pytest.MonkeyPatch, groups: str | None, is_by_hand: bool
) -> None:
    """# SAFETY: Mit „nohup“, aus einem Skript oder mit „systemd-run“ nannte er den Simulator, und
    der Service hielt sich für den Dienst. Die echte Maschine fuhr, ohne ein Wort (B-278)."""
    started = list[tuple[object, object]]()

    async def start(profile_path: object, *_: object, is_by_hand: bool, **_more: object) -> bool:
        started.append((profile_path, is_by_hand))
        return False

    monkeypatch.setattr(app, "run_service", start)
    monkeypatch.setattr(app, "_allow_open_files", lambda _count: None)
    monkeypatch.setattr(app, "_CONTROL_GROUPS", home / "cgroup")
    if groups is not None:
        (home / "cgroup").write_text(groups, encoding="utf-8")
    for is_a_terminal in (True, False):
        for name in ("stdin", "stdout", "stderr"):
            monkeypatch.setattr(f"sys.{name}.isatty", lambda answer=is_a_terminal: answer)
        assert main(["--profile", "mine.toml"]) == 0
        assert main([]) == 0
    assert started == [(Path("mine.toml"), is_by_hand), (None, is_by_hand)] * 2


def test_whoever_begins_with_the_simulator_is_asked_when_naming_it_by_hand(
    repository_root: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """# SAFETY: So, wie es der Leitfaden sagt: mit dem Simulator beginnen und auf der Seite das
    Profil der Karte aktivieren. Nennt danach jemand von Hand den Simulator, meint er ihn (B-278).
    """
    simulator = repository_root / "profiles/sim.toml"
    monkeypatch.setattr(RuntimeSupervisor, "start", lambda _self: None)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)

    async def output(**options: object) -> str:
        async with _service(home, monkeypatch, simulator, **options):
            await asyncio.sleep(0.1)
        return capsys.readouterr().out

    assert "Es gilt das Profil „sim“." in asyncio.run(output())
    store = ProfileStore(home / "profiles")
    store.put("mine", _risky(home))
    store.mark_active("mine")
    assert "Es gilt das zuletzt aktivierte Profil „mine“" in asyncio.run(output())
    for _ in range(2):
        assert "Die Steuerung startet nicht." in asyncio.run(output(is_by_hand=True))


def test_the_service_knows_which_file_belongs_to_the_program(
    repository_root: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Sonst bliebe nach manchem Update die Steuerung aus, obwohl niemand etwas geändert hat."""
    shipped, simulator = (
        home / "sim.toml",
        (repository_root / "profiles/sim.toml").read_text("utf-8"),
    )
    monkeypatch.setattr(app, "_default_profile_path", lambda: shipped)
    monkeypatch.setattr(RuntimeSupervisor, "start", lambda _self: None)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)

    async def start() -> None:
        async with _service(home, monkeypatch, shipped):
            await asyncio.sleep(0.1)

    for text in (simulator, simulator.replace('name = "Simulator"', 'name = "Simulator 2"')):
        shipped.write_text(text, encoding="utf-8")
        assert main(["--check", "--profile", str(shipped)]) == 0
        assert "startet" not in capsys.readouterr().out
        asyncio.run(start())
        assert "Es gilt das Profil „sim“." in capsys.readouterr().out


def test_an_update_can_ask_whether_the_stored_profile_still_fits(
    repository_root: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Gefragt wird die neue Fassung, solange die alte noch läuft. Sie darf nichts ändern."""
    simulator = str(repository_root / "profiles" / "sim.toml")
    assert main(["--check", "--profile", simulator]) == 0
    assert "„sim“ passt" in capsys.readouterr().out
    assert not [path for path in home.rglob("*") if path.is_file()]

    ProfileStore(home / "profiles").initialize(Path(simulator))
    stored = home / "profiles" / "sim.toml"
    before = {path: path.read_bytes() for path in home.rglob("*") if path.is_file()}
    assert main(["--check", "--profile", "/nowhere.toml"]) == 0
    assert {path: path.read_bytes() for path in home.rglob("*") if path.is_file()} == before
    capsys.readouterr()
    # Ein Update nennt keine Datei, und dann ist auch keine andere genannt (B-277).
    assert main(["--check"]) == 0
    assert capsys.readouterr().out == "Das Profil „sim“ passt zu dieser Fassung.\n"

    # Bleibt danach die Steuerung aus, steht das schon hier.
    app._active_profile(ProfileStore(home / "profiles"), Path(simulator))
    capsys.readouterr()
    before = {path: path.read_bytes() for path in home.rglob("*") if path.is_file()}
    assert main(["--check", "--profile", "/nowhere.toml"]) == 0
    assert "eine andere Profildatei genannt als bisher: /nowhere.toml" in capsys.readouterr().out
    assert {path: path.read_bytes() for path in home.rglob("*") if path.is_file()} == before

    stored.write_text("machine = 1\n", encoding="utf-8")
    assert main(["--check"]) == 2
    assert "sim.toml gilt nicht" in capsys.readouterr().err


def test_other_accounts_see_nothing_of_the_service(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Auch LinuxCNC erbt das. Sein gemeinsamer Speicher nimmt sonst von anderen Kommandos an."""
    run = home / "run"
    profile = mesa_profiles.load(home, axes__x__switches__min=mesa_profiles.opened(1))

    arguments = ["--profile", str(profile.source_path), "--generate-only"]
    assert main([*arguments, "--runtime-directory", str(run)]) == 0
    # Wer nur die Dateien ansieht, liest dabei auch, was an diesem Profil heikel ist.
    (warning,) = profile.warnings
    assert f"Warnung: {warning.message}\n" in capsys.readouterr().out
    modes = {stat.S_IMODE(path.lstat().st_mode) for path in (run, *run.rglob("*"))}
    assert modes and not [mode for mode in modes if mode & 0o077 and mode != 0o777]


def test_as_long_as_somebody_has_to_decide_the_data_are_those_of_the_machine(home: Path) -> None:
    """Für die Steuerung springt das Profil vom Simulator ein. „Werkzeuge“ zeigte sonst dessen
    Tabelle."""
    first = home / "mine.toml"
    first.write_text(mesa_profiles.as_toml(mesa_profiles.document()), encoding="utf-8")
    store = ProfileStore(home / "profiles")
    real = app._active_profile(store, first)
    assert (real.obstacle, real.identity.is_simulated) == (None, False)
    other = mesa_profiles.load(home, axes__x__travel_max_mm=250).source_path
    first.write_text(other.read_text(encoding="utf-8"), encoding="utf-8")
    placeholder = app._active_profile(store, first)
    assert placeholder.obstacle is not None and not placeholder.has_card
    assert placeholder.identity == real.identity
    # Auch, wenn sich die Datei nicht mehr lesen lässt.
    store.path_for("mine").write_text("{", encoding="utf-8")
    assert app._active_profile(store, first).identity == real.identity
    # Weiß es niemand mehr, zeigt sie lieber nichts als die falschen.
    (home / "profiles" / ".profiles.json").write_text("{", encoding="utf-8")
    unknown = app._active_profile(store, first).identity
    assert unknown not in (real.identity, load_profile(app._default_profile_path()).identity)


@pytest.mark.parametrize("before_the_first_start", [True, False])
def test_the_check_before_an_update_reads_the_tools_of_the_machine(
    home: Path, capsys: pytest.CaptureFixture[str], before_the_first_start: bool
) -> None:
    """Es sagte „passt“, und danach startete die Steuerung nicht."""
    first = home / "mine.toml"
    first.write_text(mesa_profiles.as_toml(mesa_profiles.document()), encoding="utf-8")
    assert main(["--check", "--profile", str(first)]) == 0
    profile = load_profile(first)
    folder = folder_of(profile.identity, home / ".xoriancnc")
    if before_the_first_start:
        folder = default_runtime_directory(profile)
    folder.mkdir(parents=True)
    (folder / "xoriancnc.tools.json").write_text("{", encoding="utf-8")
    assert main(["--check", "--profile", str(first)]) == 2
    assert str(folder / "xoriancnc.tools.json") in capsys.readouterr().err
    assert [path.name for path in folder.iterdir()] == ["xoriancnc.tools.json"]


# ---- Ende auf Bitte, Sicherung und Version (ADR-0033) --------------------------------------------


@pytest.mark.parametrize("is_off", [True, False])
def test_an_update_ends_the_service_only_if_the_machine_is_off(
    repository_root: Path, home: Path, monkeypatch: pytest.MonkeyPatch, is_off: bool
) -> None:
    """# SAFETY: Das Update sieht von außen nach, und im nächsten Augenblick schaltet jemand ein.
    Deshalb fragt es nicht, sondern bittet, und der Service entscheidet."""
    monkeypatch.setattr(RuntimeSupervisor, "start", lambda _self: None)
    monkeypatch.setattr(RuntimeSupervisor, "may_end_now", lambda _self: is_off)

    async def scenario() -> bool:
        async with _service(home, monkeypatch, repository_root / "profiles/sim.toml") as (at, _):
            os.kill(os.getpid(), signal.SIGUSR1)
            await asyncio.sleep(0.5)
            with suppress(OSError):
                async with ClientSession() as http, http.get(f"http://{at}/api/v1/health"):
                    return False
            return True

    assert asyncio.run(scenario()) is is_off


def _with_data(home: Path, text: str) -> Path:
    programs = home / ".xoriancnc" / "programs"
    programs.mkdir(parents=True, exist_ok=True)
    (programs / "part.ngc").write_text(text, encoding="utf-8")
    return programs / "part.ngc"


def test_a_backup_comes_back_over_the_page(
    repository_root: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sichern, ändern, zurückspielen: Der Service startet dazu neu und sagt danach, was gilt."""
    monkeypatch.setattr(RuntimeSupervisor, "start", lambda _self: None)
    monkeypatch.setattr(RuntimeSupervisor, "refusal", lambda _self: None)
    monkeypatch.setattr(
        "core.profile_manager.DEFAULT_PROFILE_DIRECTORY", home / ".xoriancnc" / "profiles"
    )
    program = _with_data(home, "M2\n")
    profile = repository_root / "profiles" / "sim.toml"

    async def scenario() -> dict[str, object]:
        async with _service(home, monkeypatch, profile) as (address, key):
            async with connect(f"ws://{address}/ws") as websocket:
                headers = {"X-Xorian-Access": await log_in(websocket, key)}
                async with ClientSession(f"http://{address}/api/v1/", headers=headers) as http:
                    async with http.get("backup") as response:
                        content = await response.read()
                    program.write_text("M30\n", encoding="utf-8")
                    async with http.post("restore/check", data=content) as response:
                        plan = await response.json()
                    assert [change["area"] for change in plan["changes"]] == ["programs"]
                    request = {"v": 1, "plan_id": plan["plan_id"]}
                    async with http.post("restore", json=request) as response:
                        assert response.status == 202
                        kept = (await response.json())["kept_as"]
            await asyncio.sleep(0.5)
            # Bis hierhin ist nichts getauscht. Das tut erst der nächste Start.
            assert program.read_text("utf-8") == "M30\n"
        assert (home / ".xoriancnc" / "backups" / kept).is_file()
        async with _service(home, monkeypatch, profile) as (address, key):
            assert program.read_text("utf-8") == "M2\n"
            async with connect(f"ws://{address}/ws") as websocket, asyncio.timeout(5.0):
                await log_in(websocket, key)
                while True:
                    message = json.loads(await websocket.recv())
                    if message["type"] == "event" and "Sicherung" in str(message["message"]):
                        return dict(message)

    told = asyncio.run(scenario())
    assert told["severity"] == "warning"
    assert "Der Startdialog fragt nach jedem Nullpunkt" in str(told["message"])


def test_a_service_that_begins_anew_keeps_its_arguments(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def start(*_: object, **_more: object) -> bool:
        return True

    monkeypatch.setattr(app, "run_service", start)
    monkeypatch.setattr(app, "_allow_open_files", lambda _count: None)
    monkeypatch.setattr("sys.orig_argv", ["python3", "-m", "xoriand", "--screen-group", "x"])
    begun: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(os, "execv", lambda path, arguments: begun.append((path, arguments)))

    assert main([]) == 0

    expected = [sys.executable, "-m", "xoriand", "--screen-group", "x"]
    assert begun == [(sys.executable, expected)]


def test_a_restore_that_fails_leaves_the_screen_on(
    repository_root: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Ohne den Service hätte die Maschine keinen Bildschirm, der sagt, was fehlt."""

    def broken(_root: Path) -> None:
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr(app, "finish_restore", broken)
    monkeypatch.setattr(RuntimeSupervisor, "start", lambda _self: None)

    async def scenario() -> None:
        async with _service(home, monkeypatch, repository_root / "profiles/sim.toml"):
            pass

    asyncio.run(scenario())
    log = "".join(path.read_text("utf-8") for path in (home / ".xoriancnc" / "log").iterdir())
    assert "ließ sich nicht zurückspielen. Die Festplatte lässt sich nur lesen." in log


def test_a_backup_works_without_the_service(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """So sichert und stellt das Werkzeug ``xoriancnc`` her, auch wenn der Service nicht startet."""
    program, file = _with_data(home, "M2\n"), home / "backup.tar.gz"
    assert main(["--backup", str(file)]) == 0
    program.write_text("M30\n", encoding="utf-8")

    assert main(["--restore-check", str(file)]) == 0
    assert "Programme: anders part.ngc." in capsys.readouterr().out
    assert program.read_text("utf-8") == "M30\n"
    assert main(["--restore-now"]) == 0

    assert program.read_text("utf-8") == "M2\n"
    assert "Der Stand davor liegt in" in capsys.readouterr().out
    assert main(["--restore-now"]) == 2
    assert "noch einmal prüfen" in capsys.readouterr().err
    file.write_bytes(b"nonsense")
    assert main(["--restore-check", str(file)]) == 2


def test_the_version_comes_from_its_folder(tmp_path: Path) -> None:
    places = [tmp_path / name / "release.json" for name in ("missing", "broken", "good")]
    for place in places[1:]:
        place.parent.mkdir()
    places[1].write_text("{", encoding="utf-8")
    places[2].write_text('{"name": "0.15.0-a1b2c3d4"}', encoding="utf-8")

    assert release_of(places) == "0.15.0-a1b2c3d4"
    assert release_of(places[:2]).endswith("-dev")


def test_whoever_opens_the_page_learns_that_an_update_failed(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, version = tmp_path / "home", tmp_path / "program" / "0.15.0-a1b2c3d4"
    for folder in (home, version):
        folder.mkdir(parents=True)
    (version / "release.json").write_text('{"name": "0.15.0-a1b2c3d4"}', encoding="utf-8")
    told = "Der Wechsel zu Version 0.16.0-b ist gescheitert."
    (tmp_path / "program" / "update-failed.txt").write_text(told, encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(version)
    monkeypatch.setattr(RuntimeSupervisor, "start", lambda _self: None)

    async def watch() -> dict[str, object]:
        profile = repository_root / "profiles/sim.toml"
        async with (
            _service(home, monkeypatch, profile) as (address, key),
            connect(f"ws://{address}/ws") as websocket,
            asyncio.timeout(5.0),
        ):
            await log_in(websocket, key)
            while True:
                message = json.loads(await websocket.recv())
                if message["type"] == "event":
                    return dict(message)

    event = asyncio.run(watch())

    assert event["message"] == told
    assert event["severity"] == "warning"


def test_the_reason_for_a_failed_update_is_told_at_the_screen(tmp_path: Path) -> None:
    """Sonst wüsste es nur, wer beim Update am Textbildschirm saß."""
    version = tmp_path / "0.15.0-a1b2c3d4"
    version.mkdir()
    places = [tmp_path / "fehlt" / "release.json", version / "release.json"]
    note = tmp_path / "update-failed.txt"
    note.write_text("Die neue Version antwortet nicht.\n", encoding="utf-8")
    assert failed_update(places) is None, "Aus diesem Ordner entwickelt jemand nur."

    places[1].write_text('{"name": "0.15.0-a1b2c3d4"}', encoding="utf-8")
    assert failed_update(places) == "Die neue Version antwortet nicht."

    note.write_bytes(b"\xff\xfe")
    assert failed_update(places) is None
    note.unlink()
    assert failed_update(places) is None
