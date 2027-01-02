"""Der Zugang am Rechner: Schlüssel, Herkunft und Rechnername (ADR-0028)."""

from __future__ import annotations

import asyncio
import errno
import grp
import json
import os
import re
import stat
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from html.parser import HTMLParser
from pathlib import Path

import pytest
from aiohttp import ClientSession, WSServerHandshakeError
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from api.access import KeyGate
from api.access_key import (
    AccessKeyError,
    default_access_directory,
    load_or_create_key,
    operator_link,
    read_key,
    write_start_page,
)
from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from core.program_store import ProgramStore
from tests.fakes import FakeService
from tests.visitors import ACCESS_KEY, log_in, login, operator_http, websocket_url

_FOREIGN = "http://boese.example"


@asynccontextmanager
async def _service(tmp_path: Path) -> AsyncIterator[tuple[StatusWebSocketServer, FakeService]]:
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<main></main>", encoding="utf-8")
    service = FakeService()
    server = StatusWebSocketServer(
        service,
        ApiSchemaValidator(),
        command_handler=service,
        access_key=ACCESS_KEY,
        program_store=ProgramStore(tmp_path / "programs"),
        static_directory=ui,
        port=0,
    )
    await server.start()
    try:
        yield server, service
    finally:
        await server.close()


# ---- Herkunft und Rechnername --------------------------------------------------------------------


def _strange_headers(port: int) -> dict[str, dict[str, str]]:
    own = f"127.0.0.1:{port}"
    return {
        "Webseite": {"Origin": _FOREIGN},
        "eigener Name mit anderem Port": {"Origin": f"http://127.0.0.1:{port + 1}"},
        "verschlüsselte Seite gleichen Namens": {"Origin": f"https://{own}"},
        "Datei auf dem Rechner": {"Origin": "null"},
        "umgebogener Name (DNS-Rebinding)": {"Host": f"boese.example:{port}"},
        "umgebogener Name mit eigener Herkunft": {
            "Host": f"boese.example:{port}",
            "Origin": f"http://boese.example:{port}",
        },
        "Name mit Anhang": {"Host": f"{own}.boese.example"},
        "ohne Port": {"Host": "127.0.0.1"},
        "Bild auf einer fremden Seite": {
            "Sec-Fetch-Site": "cross-site",
            "Sec-Fetch-Mode": "no-cors",
            "Sec-Fetch-Dest": "image",
        },
        "Rahmen auf einer fremden Seite": {
            "Sec-Fetch-Site": "cross-site",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Dest": "iframe",
        },
    }


def test_no_route_answers_a_stranger(tmp_path: Path) -> None:
    """# SAFETY: Eine beliebige Webseite im Browser des Rechners fuhr die Achsen (B-19).

    Geprüft wird jeder Weg, den der Service kennt, auch jeder künftige.
    """

    async def scenario() -> None:
        async with _service(tmp_path) as (server, service):
            assert server._runner is not None
            routes = [
                (route.method, re.sub(r"\{\w+(:[^}]*)?\}", "x", route.resource.canonical))
                for route in server._runner.app.router.routes()
                if route.resource is not None and route.method != "HEAD"
            ]
            assert len(routes) >= 19
            base = f"http://127.0.0.1:{server.bound_port}"
            # Selbst mit gültigem Ausweis.
            async with operator_http(websocket_url(server)) as http:
                for name, headers in _strange_headers(server.bound_port).items():
                    for method, path in [*routes, ("GET", "/etwas/anderes")]:
                        answer = await http.request(method, base + path, headers=headers)
                        assert answer.status == 403, f"{method} {path}: {name}"
                        assert (await answer.json())["reason"] == "forbidden"
                        assert "boese" not in await answer.text()
            assert service.control.names == ["jog.stop"]  # nur vom Trennen

    asyncio.run(scenario())


def test_who_only_mistyped_the_name_gets_a_sentence_to_read(tmp_path: Path) -> None:
    """Im Browser stand JSON mit ``\\u00e4``. Den fremden Namen wiederholt die Antwort nicht."""
    # So fragt ein Browser nach einer Seite. `Sec-Fetch-Dest` fehlt dabei ohne Verschlüsselung.
    headers = {
        "Host": "fraese.fritz.box:8443",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }

    async def scenario() -> None:
        async with _service(tmp_path) as (server, _), ClientSession() as http:
            answer = await http.get(f"http://127.0.0.1:{server.bound_port}/", headers=headers)
            text = await answer.text()
            assert (answer.status, answer.content_type) == (403, "text/plain")
            assert "beim Einrichten des Zugangs" in text
            assert "fritz" not in text and "\\u" not in text

    asyncio.run(scenario())


def test_a_foreign_page_gets_no_websocket(tmp_path: Path) -> None:
    """# SAFETY: Abgewiesen wird schon der Aufbau, vor dem ersten Status."""

    async def scenario() -> None:
        async with _service(tmp_path) as (server, _):
            for name, headers in _strange_headers(server.bound_port).items():
                async with ClientSession() as http:
                    with pytest.raises(WSServerHandshakeError) as refused:
                        await http.ws_connect(websocket_url(server), headers=headers)
                    assert refused.value.status == 403, name

    asyncio.run(scenario())


@pytest.mark.parametrize("name", ["127.0.0.1", "localhost", "LocalHost"])
def test_the_own_page_and_programs_without_a_browser_get_in(tmp_path: Path, name: str) -> None:
    """Auch der Sprung von der Startseite zur Oberfläche kommt aus Sicht des Browsers von fremd."""

    async def scenario() -> None:
        async with _service(tmp_path) as (server, _), ClientSession() as http:
            port = server.bound_port
            base, host = f"http://127.0.0.1:{port}", {"Host": f"{name}:{port}"}
            own = {**host, "Origin": f"http://{name.lower()}:{port}"}
            opened = {
                "Sec-Fetch-Site": "cross-site",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Dest": "document",
            }
            typed = {"Sec-Fetch-Site": "none"}
            same = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors"}
            for headers in (host, own, {**host, **opened}, {**host, **typed}, {**own, **same}):
                assert (await http.get(f"{base}/", headers=headers)).status == 200
                assert (await http.get(f"{base}/api/v1/health", headers=headers)).status == 200
            async with http.ws_connect(websocket_url(server), headers=own) as websocket:
                assert (await websocket.receive_json(timeout=2))["type"] == "access.required"

    asyncio.run(scenario())


def test_two_names_at_once_are_none(tmp_path: Path) -> None:
    """Welcher von beiden gilt, sieht jedes Programm unterwegs anders."""

    async def scenario() -> bytes:
        async with _service(tmp_path) as (server, _):
            port = server.bound_port
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            lines = ("GET / HTTP/1.1", f"Host: 127.0.0.1:{port}", f"Host: boese.example:{port}")
            writer.write("\r\n".join([*lines, "", ""]).encode())
            answer = await asyncio.wait_for(reader.readline(), 2.0)
            writer.close()
            return answer

    assert asyncio.run(scenario()).split()[1] in {b"400", b"403"}


def test_a_request_without_a_name_is_refused(tmp_path: Path) -> None:
    """Das kann nur ein sehr altes Programm sein. Prüfen ließe sich bei ihm nichts."""

    async def scenario() -> bytes:
        async with _service(tmp_path) as (server, _):
            reader, writer = await asyncio.open_connection("127.0.0.1", server.bound_port)
            writer.write(b"GET / HTTP/1.0\r\n\r\n")
            answer = await asyncio.wait_for(reader.readline(), 2.0)
            writer.close()
            return answer

    assert asyncio.run(scenario()).split()[1] == b"403"


def test_no_foreign_page_can_use_an_answer(tmp_path: Path) -> None:
    """Auch nicht eingebettet, in einem Rahmen oder mit eigenen Skripten darin."""

    async def scenario() -> None:
        async with _service(tmp_path) as (server, _), ClientSession() as http:
            base = f"http://127.0.0.1:{server.bound_port}"
            foreign = {"Origin": _FOREIGN}
            answers = [
                await http.get(f"{base}/"),
                await http.get(f"{base}/api/v1/health"),
                await http.get(f"{base}/api/v1/programs"),
                await http.get(f"{base}/", headers=foreign),
            ]
            assert [answer.status for answer in answers] == [200, 200, 403, 403]
            for answer in answers:
                assert answer.headers["X-Content-Type-Options"] == "nosniff"
                assert answer.headers["Cross-Origin-Resource-Policy"] == "same-origin"
                assert "Access-Control-Allow-Origin" not in answer.headers
                policy = answer.headers["Content-Security-Policy"].split("; ")
                # Jede fehlende Zeile dürfte alles. Ohne „connect-src“ schickte ein fremdes Skript
                # den Schlüssel davon.
                assert policy[0] == "default-src 'none'"
                own = {f"{kind}-src 'self'" for kind in ("script", "font", "connect")}
                assert {*own, "base-uri 'none'", "form-action 'none'"} <= set(policy)
                assert "frame-ancestors 'none'" in policy

    asyncio.run(scenario())


# ---- Anmeldung -----------------------------------------------------------------------------------


@pytest.mark.parametrize("secret", ["x", ACCESS_KEY[:-1], ACCESS_KEY + "x", ACCESS_KEY.upper()])
def test_the_address_of_the_computer_gives_no_right(tmp_path: Path, secret: str) -> None:
    """# SAFETY: Wer von 127.0.0.1 kam, durfte alles, auch hinter einem Proxy (B-35)."""

    async def scenario() -> None:
        async with _service(tmp_path) as (server, _):
            async with connect(websocket_url(server)) as websocket:
                demand = json.loads(await websocket.recv())
                assert demand == {"v": 1, "type": "access.required", "method": "access_key"}
                await websocket.send(login(secret))
                answer = json.loads(await websocket.recv())
                ApiSchemaValidator().validate_access_response(answer)
                assert (answer["status"], answer["reason"]) == ("rejected", "invalid_secret")
                # Kein Status, keine Meldung.
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(websocket.recv(), 0.3)
                # Und kein Ausschluss: Das richtige Geheimnis hilft sofort.
                await websocket.send(login())
                assert json.loads(await websocket.recv())["role"] == "operator"
            async with ClientSession() as http:
                base = f"http://127.0.0.1:{server.bound_port}/api/v1"
                for path in ("programs", "profiles", "log", "loaded-program"):
                    assert (await http.get(f"{base}/{path}")).status == 403

    asyncio.run(scenario())


_COMMAND = {"v": 1, "type": "command", "id": "a", "action": "program.stop", "params": {}}
_LOGIN = json.loads(login())


@pytest.mark.parametrize(
    "message",
    [
        json.dumps(_COMMAND),
        json.dumps({"v": 1, "type": "clock.request", "id": "a"}),
        json.dumps({"id": "a"}),
        json.dumps({"tief": [[[[[]]]]]}),
        json.dumps({**_LOGIN, **{f"x{number}": 0 for number in range(100)}}),
        json.dumps({**_LOGIN, "role": "operator"}),
        json.dumps({**_LOGIN, "secret": "x" * 129}),
        json.dumps(_LOGIN) + " " * 5000,
    ],
    ids=["command", "clock", "nonsense", "nested", "useless", "role", "too long", "endless"],
)
def test_before_the_login_only_the_login_counts(tmp_path: Path, message: str) -> None:
    """# SAFETY: Alles andere zu prüfen kostet Zeit, die jedem Stopp fehlt. Mit 32 Verbindungen
    waren es bis zu 14 s."""

    async def scenario() -> None:
        async with _service(tmp_path) as (server, service):
            async with connect(websocket_url(server)) as websocket:
                await websocket.recv()
                await websocket.send(message)
                with pytest.raises(ConnectionClosed) as closed:
                    await asyncio.wait_for(websocket.recv(), 3.0)
                assert closed.value.rcvd is not None and closed.value.rcvd.code == 1008
            assert "program.stop" not in service.control.names
            # Das längste erlaubte Geheimnis geht trotzdem durch, auch mit lauter Sonderzeichen.
            async with connect(websocket_url(server)) as websocket:
                await websocket.recv()
                await websocket.send(login("🔩" * 128))
                assert json.loads(await websocket.recv())["reason"] == "invalid_secret"

    asyncio.run(scenario())


def test_nobody_logs_in_twice(tmp_path: Path) -> None:
    """Sonst ließe sich über eine angemeldete Verbindung weiter raten."""

    async def scenario() -> None:
        async with _service(tmp_path) as (server, _), connect(websocket_url(server)) as websocket:
            await log_in(websocket)
            await websocket.send(login("noch einmal"))
            with pytest.raises(ConnectionClosed) as closed:
                async with asyncio.timeout(3.0):
                    while True:
                        assert json.loads(await websocket.recv())["type"] == "status"
            assert closed.value.rcvd is not None and closed.value.rcvd.code == 1008

    asyncio.run(scenario())


def test_a_pass_ends_with_its_connection(tmp_path: Path) -> None:
    """Danach soll niemand mehr mit ihm Programme löschen."""

    async def scenario() -> None:
        async with _service(tmp_path) as (server, _), ClientSession() as http:
            url = f"http://127.0.0.1:{server.bound_port}/api/v1/programs"

            async def status(token: str) -> int:
                return (await http.get(url, headers={"X-Xorian-Access": token})).status

            async with connect(websocket_url(server)) as first:
                async with connect(websocket_url(server)) as second:
                    tokens = [await log_in(first), await log_in(second)]
                    assert tokens[0] != tokens[1]
                    assert [await status(token) for token in tokens] == [200, 200]
                await asyncio.sleep(0.1)
                assert [await status(token) for token in tokens] == [200, 403]
            await asyncio.sleep(0.1)
            assert [await status(token) for token in tokens] == [403, 403]

    asyncio.run(scenario())


def test_the_secret_is_never_logged(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Das Protokoll lässt sich herunterladen und weitergeben."""
    caplog.set_level("DEBUG")

    async def scenario() -> str:
        async with _service(tmp_path) as (server, _), connect(websocket_url(server)) as websocket:
            await websocket.recv()
            await websocket.send(login("beinahe-" + ACCESS_KEY))
            await websocket.recv()
            await websocket.send(login())
            return str(json.loads(await websocket.recv())["access_token"])

    token = asyncio.run(scenario())
    # Der Client dieses Tests schreibt selbst mit, was er schickt.
    entries = [str(vars(record)) for record in caplog.records if record.name != "websockets.client"]
    assert any("Anmeldung angenommen" in entry for entry in entries)
    assert any("abgelehnt, das Geheimnis stimmt nicht" in entry for entry in entries)
    assert not [entry for entry in entries if ACCESS_KEY in entry or token in entry]


def test_nobody_fills_the_log_with_wrong_keys(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Auch ein Programm auf demselben Rechner nicht, das den Schlüssel nicht lesen darf."""
    caplog.set_level("INFO")

    async def scenario() -> None:
        async with _service(tmp_path) as (server, _):
            for _ in range(30):
                async with connect(websocket_url(server)) as websocket:
                    await websocket.recv()
                    await websocket.send(login("x" * 43))
                    await websocket.recv()

    asyncio.run(scenario())
    entries = [record for record in caplog.records if "Anmeldung" in record.getMessage()]
    assert len(entries) == 1


def test_after_the_end_nobody_gets_in(tmp_path: Path) -> None:
    """Wer sich jetzt noch verbindet, bekäme Werte, die niemand mehr pflegt."""

    async def scenario() -> None:
        async with _service(tmp_path) as (server, _):
            server._stopping.set()
            with pytest.raises(InvalidStatus):
                await connect(websocket_url(server))

    asyncio.run(scenario())


def test_the_key_is_compared_as_a_whole() -> None:
    async def scenario() -> list[str | None]:
        gate = KeyGate(ACCESS_KEY)
        return [
            (await gate.admit(secret)).role
            for secret in (ACCESS_KEY, "", ACCESS_KEY + "\0", "\ud800")
        ]

    assert asyncio.run(scenario()) == ["operator", None, None, None]


# ---- Zugangsschlüssel ----------------------------------------------------------------------------


@pytest.fixture
def boot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Die Kennung, die Linux bei jedem Start des Rechners neu vergibt."""
    path = tmp_path / "boot_id"
    path.write_text("erster Start\n", encoding="ascii")
    monkeypatch.setattr("api.access_key._BOOT_ID", path)
    return path


def test_the_key_survives_the_service_but_not_the_computer(tmp_path: Path, boot: Path) -> None:
    """# SAFETY: Nach einem Absturz des Service meldet sich der Bildschirm von selbst wieder an.
    Sonst stünde der Bediener ohne „Stopp" da."""
    directory = tmp_path / "access"
    first = load_or_create_key(directory)

    assert len(first) >= 43
    assert load_or_create_key(directory) == first
    assert read_key(directory) == first

    boot.write_text("zweiter Start\n", encoding="ascii")
    with pytest.raises(AccessKeyError):
        read_key(directory)
    second = load_or_create_key(directory)
    assert second != first
    assert read_key(directory) == second


def test_the_key_of_the_installed_service_needs_no_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Auf voller Platte ließ sich nach einem Neustart kein neuer ablegen, und der
    Bildschirm der Maschine stand ohne „Stopp“ da. Den Ordner im Speicher legt systemd an."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr("api.access_key._IN_MEMORY", tmp_path / "run")
    assert default_access_directory() == tmp_path / "home" / ".xoriancnc" / "access"

    (tmp_path / "run").mkdir()
    assert default_access_directory() == tmp_path / "run"

    # Gehört er dem Dienst, geht er einen Entwickler am selben Rechner nichts an.
    monkeypatch.setattr("os.geteuid", lambda: os.getuid() + 1)
    assert default_access_directory() == tmp_path / "home" / ".xoriancnc" / "access"


def test_the_window_may_read_the_start_page_and_nothing_else(
    tmp_path: Path, boot: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Das Fenster am Rechner läuft unter einem eigenen Konto (ADR-0033)."""
    directory = tmp_path / "run"
    directory.mkdir()
    directory.chmod(0o711)  # So legt systemd ihn an.
    monkeypatch.setattr("api.access_key._IN_MEMORY", directory)
    key = load_or_create_key(directory)
    group = grp.getgrgid(os.getgid()).gr_name

    for _ in range(2):  # Auch wenn sie schon da ist.
        page = write_start_page(directory, "http://127.0.0.1:8400", key, group)
        assert stat.S_IMODE(page.stat().st_mode) == 0o640

    assert stat.S_IMODE(directory.stat().st_mode) == 0o711
    assert stat.S_IMODE((directory / "key.json").stat().st_mode) == 0o600
    with pytest.raises(AccessKeyError, match="nobody-knows-it"):
        write_start_page(directory, "http://127.0.0.1:8400", key, "nobody-knows-it")


def test_only_the_own_account_can_read_the_key(tmp_path: Path, boot: Path) -> None:
    """Auch dann, wenn der Ordner schon da war und offenstand."""
    directory = tmp_path / "access"
    directory.mkdir(mode=0o755)
    key = load_or_create_key(directory)
    page = write_start_page(directory, "http://127.0.0.1:8400", key)

    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert {path.name for path in directory.iterdir()} == {"key.json", "start.html"}
    assert {stat.S_IMODE(path.stat().st_mode) for path in directory.iterdir()} == {0o600}
    assert operator_link("http://127.0.0.1:8400", key) in page.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "damage",
    [
        lambda path, _key: path.chmod(0o640),
        lambda path, _key: path.write_text("", encoding="utf-8"),
        lambda path, _key: path.write_text('{"boot_id": "erster Start"}', encoding="utf-8"),
        lambda path, _key: path.write_text(
            '{"boot_id": "erster Start", "key": ""}', encoding="utf-8"
        ),
        lambda path, _key: path.write_text("[]", encoding="utf-8"),
    ],
    ids=["readable for others", "empty", "without a key", "empty key", "something else"],
)
def test_a_doubtful_key_is_replaced(tmp_path: Path, boot: Path, damage) -> None:  # type: ignore[no-untyped-def]
    """Was andere lesen konnten, ist kein Geheimnis mehr."""
    key = load_or_create_key(tmp_path / "access")
    damage(tmp_path / "access" / "key.json", key)

    assert load_or_create_key(tmp_path / "access") not in {key, ""}


def _full_disk(*_args: object, **_kwargs: object) -> tuple[int, str]:
    raise OSError(errno.ENOSPC, "No space left on device")


def test_a_full_disk_takes_the_key_from_nobody(
    tmp_path: Path, boot: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """# SAFETY: Nach einem Absturz muss der Bildschirm wieder „Stopp" haben, auch dann."""
    directory, address = tmp_path / "access", "http://127.0.0.1:8400"
    key = load_or_create_key(directory)
    page = write_start_page(directory, address, key)
    before = page.read_text(encoding="utf-8")
    monkeypatch.setattr("api.access_key.tempfile.mkstemp", _full_disk)

    assert load_or_create_key(directory) == key
    assert write_start_page(directory, address, key) == page
    assert not caplog.records

    # Auch nach einem Neustart des Rechners. Besser ein alter Schlüssel als kein Bildschirm.
    boot.write_text("zweiter Start\n", encoding="ascii")
    assert load_or_create_key(directory) == key
    assert "gilt weiter" in caplog.text and key not in caplog.text
    assert page.read_text(encoding="utf-8") == before

    # Eine Seite, die niemand schreiben kann, ist noch ein Fehler. Der Aufrufer entscheidet.
    with pytest.raises(AccessKeyError, match="No space left"):
        write_start_page(directory, "http://127.0.0.1:8401", key)


def test_only_the_file_counts_not_whether_its_folder_is_safe(
    tmp_path: Path, boot: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nicht jedes Dateisystem kann einen Ordner sichern. Nach einem Stromausfall gilt ohnehin
    ein neuer Schlüssel."""
    monkeypatch.setattr("api.access_key.sync_directory", _full_disk)
    key = load_or_create_key(tmp_path / "access")

    assert read_key(tmp_path / "access") == key


class _Tags(HTMLParser):
    """Liest eine Seite so wie ein Browser. Der Name des Elements steht unter ``""``."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[dict[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.found.append({"": tag, **dict(attrs)})


def test_the_start_page_leads_to_the_interface_with_the_key_of_today(tmp_path: Path) -> None:
    """Nach einem Neustart des Rechners käme der Kiosk mit dem alten Schlüssel nicht mehr herein."""
    (tmp_path / "access").mkdir()
    for key in ("k" * 43, "n" * 43):
        page = write_start_page(tmp_path / "access", "http://127.0.0.1:8400", key)
        reader = _Tags()
        reader.feed(page.read_text(encoding="utf-8"))
        assert {
            "": "meta",
            "http-equiv": "refresh",
            "content": f"0; url=http://127.0.0.1:8400/#key={key}",
        } in reader.found


def test_a_failed_write_leaves_no_key_behind(
    tmp_path: Path, boot: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("api.access_key.os.replace", _full_disk)

    with pytest.raises(AccessKeyError):
        load_or_create_key(tmp_path / "access")
    assert list((tmp_path / "access").iterdir()) == []


def test_a_key_of_another_account_is_none(
    tmp_path: Path, boot: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Wer die Datei besitzt, kennt den Schlüssel."""
    key = load_or_create_key(tmp_path / "access")
    monkeypatch.setattr("api.access_key.os.geteuid", lambda: os.getuid() + 1)

    with pytest.raises(AccessKeyError):
        read_key(tmp_path / "access")
    assert load_or_create_key(tmp_path / "access") != key


def test_without_a_name_for_the_start_of_the_computer_no_key_lasts(
    tmp_path: Path, boot: Path
) -> None:
    """Eine feste Kennung an ihrer Stelle machte jeden Schlüssel für immer gültig."""
    boot.unlink()
    first = load_or_create_key(tmp_path / "access")

    assert load_or_create_key(tmp_path / "access") != first


def test_without_a_place_for_the_key_the_reason_is_told(tmp_path: Path) -> None:
    """Ohne Schlüssel könnte niemand bedienen. Dann startet der Service nicht."""
    (tmp_path / "access").write_text("keine Ablage", encoding="utf-8")

    with pytest.raises(AccessKeyError, match="Zugangsschlüssel lässt sich nicht in"):
        load_or_create_key(tmp_path / "access")
