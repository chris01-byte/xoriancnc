"""Tests für die Verdrahtung des produktiven Service-Zusammenbaus."""

from __future__ import annotations

import asyncio
import functools
import json
import os
import re
import resource
import socket
import ssl
import stat
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from websockets.asyncio.client import ClientConnection, connect

from api.access_key import AccessKeyError, load_or_create_key
from api.status_stream import StatusWebSocketServer
from core.profile_manager import (
    ProfileActivationResult,
    ProfileManager,
    ProfileStore,
    ProfileStoreError,
)
from tests import mesa_profiles
from tests.visitors import load_setup, log_in
from xoriand import app
from xoriand.app import RuntimeSupervisor, _allow_open_files, main, run_service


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
    home: Path, monkeypatch: pytest.MonkeyPatch, profile: Path, **options: object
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
        "xoriancnc.tools.json lässt sich nicht lesen. Der Inhalt ist beschädigt.",
    ),
    "tools unreadable": (
        lambda home: _instead(home / _TOOLS, Path.mkdir),
        "xoriancnc.tools.json lässt sich nicht lesen.",
    ),
    "tools of a newer version": (
        lambda home: _instead(home / _TOOLS, lambda path: path.write_text(_NEWER_TOOLS)),
        "Werkzeugdaten enthalten unbekannte oder fehlende Felder.",
    ),
}
_TOOLS = ".xoriancnc/runtime/sim/xoriancnc.tools.json"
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
    store.put("mine", corrected)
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
    """Eine Steuerung, die jedes Profil nimmt."""

    activating: str | None = None
    uses_a_card = False

    def activate_profile(self, name: str, *_: object) -> ProfileActivationResult:
        return ProfileActivationResult(name, "accepted")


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
    # Gilt erst eines, zählt sie nicht mehr. Die Steuerung ließe sich dafür auch nicht neu starten.
    store.mark_active("mine")
    first.write_text(_risky(home), encoding="utf-8")
    store.put("other", corrected)
    assert manager.activate("other", store.read("other"), ids).status == "accepted"


def test_a_file_that_does_not_count_any_more_is_named(home: Path) -> None:
    """# SAFETY: Ohne Warnungen gilt die Datei sofort. Dann antwortete die Karte nicht, und er
    berichtigte Adresse und Schritte darin. Es blieb bei den alten, ohne ein Wort dazu (B-31)."""
    first = home / "mine.toml"
    text = mesa_profiles.as_toml(mesa_profiles.document())
    first.write_text(text, encoding="utf-8")
    store = ProfileStore(home / "profiles")
    profile = app._active_profile(store, first)
    assert (profile.obstacle, profile.note) == (None, None)

    first.write_text(_risky(home, axes__x__drive__steps_per_mm=400), encoding="utf-8")
    for again in (
        app._profile_again(store, first, profile),
        app._active_profile(ProfileStore(home / "profiles"), first),
    ):
        assert again.axes == profile.axes
        assert "Die geänderte Profildatei wirkt nicht" in str(again.note)
        assert str(first) in str(again.note)
    first.write_text(f"{text}# für Holz\n", encoding="latin-1")
    assert "wirkt nicht" in str(app._profile_again(store, first, profile).note)
    first.write_text(text, encoding="utf-8")
    assert app._profile_again(store, first, profile).note is None
    first.unlink()
    assert app._profile_again(store, first, profile).note is None


def _told_at_two_starts(home: Path, first: Path) -> tuple[bool, bool]:
    """Zwei Starts nacheinander, jeder mit frischem Gedächtnis. Ist die Rede von der Datei?"""
    one, two = (
        app._active_profile(ProfileStore(home / "profiles"), first).note is not None
        for _ in range(2)
    )
    return one, two


def test_a_changed_file_is_told_until_somebody_activates_a_profile(home: Path) -> None:
    """# SAFETY: Er änderte darin die Schritte je Millimeter und startete neu. Es lief mit den
    alten, und niemand sagte es (B-31). Nur beim ersten Mal genügt auch nicht: Da sah vielleicht
    gerade niemand hin (B-258)."""
    first = home / "mine.toml"
    text = mesa_profiles.as_toml(mesa_profiles.document())
    first.write_text(text, encoding="utf-8")
    assert _told_at_two_starts(home, first) == (False, False)
    first.write_text(f"{text}# eins\n", encoding="utf-8")
    assert _told_at_two_starts(home, first) == (True, True)
    ProfileStore(home / "profiles").put("draft", text)  # Ein Entwurf ändert daran nichts.
    assert _told_at_two_starts(home, first) == (True, True)
    first.write_text(text, encoding="utf-8")
    assert _told_at_two_starts(home, first) == (False, False)

    first.write_text(f"{text}# zwei\n", encoding="utf-8")
    store = ProfileStore(home / "profiles")
    running = app._active_profile(store, first)
    store.put("other", _risky(home))
    store.mark_active("other")
    # Dass sie nicht zählt, stand da, und trotzdem gilt jetzt dieses.
    assert _told_at_two_starts(home, first) == (False, False)
    # Trägt er dort dasselbe ein, was ohnehin gilt, fehlt nichts.
    first.write_text(store.read("other"), encoding="utf-8")
    assert _told_at_two_starts(home, first) == (False, False)

    # Hier hat er sie erst danach geändert. Das weiß er noch nicht.
    first.write_text(f"{text}# drei\n", encoding="utf-8")
    store.put("third", _risky(home))
    store.mark_active("third")
    assert _told_at_two_starts(home, first) == (True, True)
    # „Steuerung neu starten“ sagt es ihm ebenso.
    assert app._profile_again(store, first, running).note is not None
    store.mark_active("other")
    assert _told_at_two_starts(home, first) == (False, False)


def test_nobody_is_sent_back_to_the_values_of_an_untouched_file(home: Path) -> None:
    """# SAFETY: Er berichtigte den Entwurf auf der Seite und aktivierte ihn. Am nächsten Tag hieß
    es, die Datei laute anders. Wer dem folgte, trug die alten Werte wieder ein (B-258)."""
    store, first = _wait_for_somebody(home, _risky(home))
    store.put("mine", _risky(home, axes__x__drive__steps_per_mm=640))
    store.mark_active("mine")
    assert _told_at_two_starts(home, first) == (False, False)
    first.write_text(_risky(home, axes__x__drive__steps_per_mm=160), encoding="utf-8")
    assert _told_at_two_starts(home, first) == (True, True)


def test_a_store_from_before_knows_nothing_of_an_older_change(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ob die Datei geändert ist oder das Profil weiterentwickelt, weiß dann niemand. Ist die Platte
    voll, startet die Steuerung trotzdem."""
    first = home / "mine.toml"
    first.write_text(_risky(home), encoding="utf-8")
    store = ProfileStore(home / "profiles")
    store.put("mine", _risky(home, axes__x__drive__steps_per_mm=640))
    state = {"active": "mine", "drafts": [], "from_file": None}
    (home / "profiles" / ".profiles.json").write_text(json.dumps(state), encoding="utf-8")

    def is_full(*_: object) -> None:
        raise ProfileStoreError("Es ist kein Platz mehr.", reason="internal_error")

    with monkeypatch.context() as patch:
        patch.setattr(store, "_atomic_write", is_full)
        profile = app._active_profile(store, first)
        assert (profile.obstacle, profile.note) == (None, None)
    assert _told_at_two_starts(home, first) == (False, False)
    first.write_text(_risky(home, axes__x__drive__steps_per_mm=160), encoding="utf-8")
    assert _told_at_two_starts(home, first) == (True, True)


def test_an_update_of_the_simulator_means_nothing_to_a_mill(
    home: Path, repository_root: Path
) -> None:
    """Wer ohne eigene Datei installiert, startet mit der vom Simulator. Die ändert manches Update,
    und nicht er."""
    first, simulator = home / "sim.toml", (repository_root / "profiles/sim.toml").read_text("utf-8")
    first.write_text(simulator, encoding="utf-8")
    store = ProfileStore(home / "profiles")
    app._active_profile(store, first)
    store.put("mine", _risky(home))
    store.mark_active("mine")
    first.write_text(f"{simulator}# neu\n", encoding="utf-8")
    assert _told_at_two_starts(home, first) == (False, False)
    # Wird daraus von Hand eine für eine Karte, meint er seine Maschine.
    first.write_text(_risky(home, axes__x__drive__steps_per_mm=640), encoding="utf-8")
    assert _told_at_two_starts(home, first) == (True, True)
    first.write_text(f"{simulator}# neu\n", encoding="utf-8")
    store.mark_active("sim")
    assert _told_at_two_starts(home, first) == (True, True)


def test_a_restart_looks_for_another_profile_only_if_none_ran(home: Path) -> None:
    """# SAFETY: Bisher gab es keines, und die Meldung bat, die Datei zu berichtigen (B-228). Lief
    schon eines, bleibt es dabei, was auch immer der Speicher inzwischen nennt: Das andere hat
    niemand bestätigt."""
    store, first = _wait_for_somebody(home, _risky(home))
    waiting = app._active_profile(store, first)
    first.write_text(mesa_profiles.as_toml(mesa_profiles.document()), encoding="utf-8")
    running = app._profile_again(store, first, waiting)
    assert (running.obstacle, running.runtime_name) == (None, "mine")

    store.put("other", _risky(home, axes__x__drive__steps_per_mm=400))
    store.mark_active("other")
    assert app._active_profile(store, first).runtime_name == "other"
    assert app._profile_again(store, first, running) == running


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

    async def noted(*arguments: object) -> None:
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

    async def output(path: Path) -> str:
        async with _service(home, monkeypatch, path):
            await asyncio.sleep(0.1)
        return capsys.readouterr().out

    assert "Es gilt das Profil „sim“." in asyncio.run(output(profile))
    store = ProfileStore(home / "profiles")
    store.put("mill", profile.read_text(encoding="utf-8"))
    store.mark_active("mill")
    said = asyncio.run(output(profile))
    assert "Achtung: Es gilt das zuletzt aktivierte Profil „mill“, nicht „sim“." in said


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
