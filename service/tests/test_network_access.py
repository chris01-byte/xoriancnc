"""Der Zugang im Netz: nur zusehen, nur verschlüsselt, mit Sperre (ADR-0028, E10)."""

from __future__ import annotations

import asyncio
import grp
import importlib.util
import json
import logging
import os
import re
import socket
import ssl
import subprocess
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from types import ModuleType

import pytest
from aiohttp import ClientConnectorCertificateError, ClientSession, TCPConnector, WSMsgType

from api import network_access
from api.network_access import (
    LimitedListener,
    NetworkAccess,
    NetworkAccessError,
    PasswordGate,
    load_network_access,
    make_password_hash,
)
from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from core.program_store import ProgramStore
from tests.fakes import FakeService
from tests.visitors import ACCESS_KEY, login, operator, websocket_url

_PASSWORD = "Kühler Stahl 42"
_NAME = "fraese.local"


@pytest.fixture(scope="session")
def release(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Eine Freigabe, wie sie das Werkzeug der Installation schreibt."""
    file = tmp_path_factory.mktemp("etc") / "lan-access.toml"
    _setup(repository_root).write_release(
        file, "127.0.0.1", [_NAME, "127.0.0.1"], _PASSWORD, group=None
    )
    return file


def _setup(repository_root: Path) -> ModuleType:
    path = repository_root / "deploy" / "configure-lan-access.py"
    specification = importlib.util.spec_from_file_location("configure_lan_access", path)
    assert specification is not None and specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


class Visitor:
    """Ein Gerät im Netz. Dem Zertifikat vertraut es, wie nach dem ersten Öffnen im Browser."""

    def __init__(self, server: StatusWebSocketServer, http: ClientSession) -> None:
        assert server._network is not None
        self.port = server._network.server.sockets[0].getsockname()[1]
        self.address = f"https://127.0.0.1:{self.port}"
        self.http = http

    @asynccontextmanager
    async def socket(self, **options: object) -> AsyncIterator[Callable[..., object]]:
        """Verbinde dich. Heraus kommt eine Frage, die auf die nächste Antwort wartet."""
        async with self.http.ws_connect(f"{self.address}/ws", **options) as websocket:  # type: ignore[arg-type]

            async def ask(message: str | None = None, kind: str = "") -> dict[str, object]:
                if message is not None:
                    await websocket.send_str(message)
                async with asyncio.timeout(5.0):
                    while True:
                        received = await websocket.receive()
                        assert received.type is WSMsgType.TEXT, websocket.close_code
                        document = json.loads(received.data)
                        if kind in {"", document["type"]}:
                            return document

            yield ask


@asynccontextmanager
async def _machine(
    release: Path, programs: Path | None = None
) -> AsyncIterator[tuple[Visitor, StatusWebSocketServer, FakeService]]:
    service = FakeService()
    server = StatusWebSocketServer(
        service,
        ApiSchemaValidator(),
        command_handler=service,
        access_key=ACCESS_KEY,
        open_network=lambda: load_network_access(release),
        program_store=None if programs is None else ProgramStore(programs),
        port=0,
        network_port=0,
    )
    await server.start()
    trust = ssl.create_default_context(cafile=str(release.with_suffix(".pem")))
    trust.check_hostname = False
    try:
        async with ClientSession(connector=TCPConnector(ssl=trust)) as http:
            yield Visitor(server, http), server, service
    finally:
        await server.close()


# ---- Nur zusehen ---------------------------------------------------------------------------------


def test_who_knows_the_password_may_watch_and_nothing_else(release: Path, tmp_path: Path) -> None:
    """# SAFETY: Mit derselben PIN wurde ein Beobachter zum Bediener (B-35)."""

    async def scenario() -> None:
        async with _machine(release, tmp_path) as (visitor, server, service):  # noqa: SIM117
            async with visitor.socket() as ask:
                assert (await ask())["method"] == "password"
                answer = await ask(login(_PASSWORD))
                ApiSchemaValidator().validate_access_response(answer)
                assert (answer["status"], answer["role"]) == ("accepted", "observer")

                status = await ask(kind="status")
                ApiSchemaValidator().validate_status(status)
                assert status["data"]["access"] == {
                    "role": "observer",
                    "network": {
                        "state": "open",
                        "address": f"https://{_NAME}:{visitor.port}",
                        "cause": None,
                    },
                }
                for action in ("program.stop", "machine.enable", "tool.table.get"):
                    command = {"v": 1, "type": "command", "id": action, "action": action}
                    refused = await ask(json.dumps({**command, "params": {}}), "command.response")
                    assert (refused["status"], refused["reason"]) == ("rejected", "forbidden")
                assert service.control.names == []

                # Lesen darf er, was seine Ansicht zeigt. Jeder andere Weg ist zu, auch künftige.
                assert server._network is not None
                allowed = {"/ws", "/api/v1/health", "/api/v1/loaded-program"}
                allowed |= {"/api/v1/loaded-program/preview"}
                for route in server._network.runner.app.router.routes():
                    assert route.resource is not None
                    path = re.sub(r"\{\w+(:[^}]*)?\}", "x", route.resource.canonical)
                    headers = {"X-Xorian-Access": str(answer["access_token"])}
                    reply = await visitor.http.request(
                        route.method, visitor.address + path, headers=headers
                    )
                    assert (reply.status != 403) == (path in allowed), path

    asyncio.run(scenario())


def test_nobody_in_the_network_is_told_that_a_stop_is_underway(release: Path) -> None:
    """# SAFETY: Wer das liest, wartet, statt zum Not-Aus zu greifen."""

    async def scenario() -> list[object]:
        stop = {"v": 1, "type": "command", "id": "1", "action": "program.stop", "params": {}}
        async with _machine(release) as (visitor, _, _), visitor.socket() as ask:
            await ask()
            await ask(login(_PASSWORD), "access.response")
            seen = [await ask(json.dumps(stop))]
            while seen[-1]["type"] != "command.response":
                seen.append(await ask())
        return [message["type"] for message in seen if message.get("id") == "1"]

    assert asyncio.run(scenario()) == ["command.response"]


def test_the_key_of_the_machine_is_worth_nothing_in_the_network(release: Path) -> None:
    """# SAFETY: Aus dem Netz bedient niemand, auch nicht mit dem richtigen Schlüssel (E10)."""

    async def scenario() -> None:
        async with _machine(release) as (visitor, server, _):
            async with visitor.socket() as ask:
                await ask()
                assert (await ask(login(ACCESS_KEY)))["reason"] == "invalid_secret"
            # Und der Ausweis des Bedieners gilt nur an dem Zugang, der ihn ausgestellt hat.
            async with operator(websocket_url(server)):
                (token,) = server._local._tokens
                headers = {"X-Xorian-Access": token}
                address = f"{visitor.address}/api/v1/health"
                assert (await visitor.http.get(address, headers=headers)).status == 403

    asyncio.run(scenario())


def test_the_password_opens_nothing_at_the_machine(release: Path) -> None:
    """Hinter einem Proxy käme sonst jemand mit ihm an den Zugang des Bedieners."""

    async def scenario() -> None:
        async with (
            _machine(release) as (_, server, _service),
            ClientSession() as http,
            http.ws_connect(websocket_url(server)) as websocket,
        ):
            await websocket.receive_json(timeout=2)
            await websocket.send_str(login(_PASSWORD))
            assert (await websocket.receive_json(timeout=2))["reason"] == "invalid_secret"

    asyncio.run(scenario())


def test_before_the_login_the_network_learns_nothing(release: Path) -> None:
    """Am Rechner fragt das Update nach der Bereitschaft. Im Netz geht sie Fremde nichts an."""

    async def scenario() -> None:
        async with _machine(release) as (visitor, _, _service):
            for path in ("health", "loaded-program", "programs"):
                assert (await visitor.http.get(f"{visitor.address}/api/v1/{path}")).status == 403
            async with visitor.socket() as ask:
                await ask()
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(ask(), 0.3)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "boese.example"},
        {"Origin": "https://boese.example"},
        {"Origin": "http://127.0.0.1:8400"},
        {"Host": "192.0.2.7:8443"},
    ],
)
def test_foreign_pages_stay_outside_here_too(release: Path, headers: dict[str, str]) -> None:
    async def scenario() -> None:
        async with _machine(release) as (visitor, _, _service):
            answer = await visitor.http.get(f"{visitor.address}/ws", headers=headers)
            assert answer.status == 403

    asyncio.run(scenario())


def test_nobody_in_the_network_sends_much(release: Path) -> None:
    """# SAFETY: Große Nachrichten auszupacken kostet Zeit, die jedem Stopp fehlt."""

    async def scenario() -> list[int | None]:
        codes: list[int | None] = []
        async with _machine(release) as (visitor, _, _service):
            for first in ([], [login(_PASSWORD)]):
                async with visitor.http.ws_connect(f"{visitor.address}/ws") as websocket:
                    for message in (*first, '{"x": "' + "y" * 5000 + '"}'):
                        await websocket.send_str(message)
                    async with asyncio.timeout(3.0):
                        while (await websocket.receive()).type is WSMsgType.TEXT:
                            pass
                    codes.append(websocket.close_code)
        return codes

    # Meist kommt der Grund (1009) noch an, manchmal ist die Leitung vorher zu.
    assert set(asyncio.run(scenario())) <= {1006, 1009}


# ---- Kennwort und Sperre -------------------------------------------------------------------------


class Clock:
    """Eine Uhr, die nur geht, wenn der Test es will."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rechne den Hash ohne Mühe, sonst dauert jeder Versuch 50 ms."""
    monkeypatch.setattr(network_access, "_digest", lambda text, _salt: text.encode()[:32].ljust(32))


def test_five_mistakes_lock_the_network_for_everybody(monkeypatch: pytest.MonkeyPatch) -> None:
    """Gezählt wird insgesamt. Mit mehr Verbindungen oder Geräten geht das Raten nicht schneller."""
    _quick(monkeypatch)
    clock = Clock()
    gate = PasswordGate(make_password_hash(_PASSWORD), monotonic=clock)

    async def attempt(secret: str) -> tuple[str | None, int | None]:
        admission = await gate.admit(secret)
        return admission.role or admission.reason, admission.locked_seconds

    async def scenario() -> None:
        wrong = [await attempt(f"falsch {number}") for number in range(5)]
        assert wrong == [("invalid_secret", None)] * 4 + [("locked", 60)]
        # Auch das richtige hilft jetzt nicht, und Raten verlängert die Sperre nicht.
        clock.now += 59.5
        assert await attempt(_PASSWORD) == ("locked", 1)
        # Danach hat man wieder einen Versuch. Jeder falsche verdoppelt die Sperre.
        clock.now += 0.5
        for expected in (120, 240, 480):
            assert await attempt("falsch") == ("locked", expected)
            clock.now += expected
        for _ in range(40):
            role, seconds = await attempt("falsch")
            assert role == "locked" and seconds is not None and 480 < seconds <= 86_400
            clock.now += seconds
        assert seconds == 86_400
        # Ein richtiges setzt die Zählung zurück.
        assert await attempt(_PASSWORD) == ("observer", None)
        assert [await attempt("falsch") for _ in range(4)] == [("invalid_secret", None)] * 4
        assert await attempt(_PASSWORD) == ("observer", None)

    asyncio.run(scenario())


def test_many_attempts_at_once_do_not_overtake_the_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sonst prüfte der Service alle 256 Verbindungen, ehe er die ersten fünf gezählt hat."""
    _quick(monkeypatch)
    checked: list[str] = []
    is_right = PasswordGate._is_right

    def slow(gate: PasswordGate, secret: str) -> bool:
        checked.append(secret)
        time.sleep(0.002)
        return is_right(gate, secret)

    monkeypatch.setattr(PasswordGate, "_is_right", slow)
    gate = PasswordGate(make_password_hash(_PASSWORD))

    async def scenario() -> list[str | None]:
        attempts = [gate.admit(f"falsch {number}") for number in range(100)]
        return [admission.reason for admission in await asyncio.gather(*attempts, gate.admit(""))]

    reasons = asyncio.run(scenario())
    assert len(checked) == 5
    assert reasons.count("locked") == 97


def test_checking_a_password_holds_up_nobody() -> None:
    """# SAFETY: Eine Prüfung dauert 50 ms. In der Ereignisschleife verzögerte sie jeden Stopp."""
    gate = PasswordGate(make_password_hash(_PASSWORD))

    async def scenario() -> float:
        attempts = asyncio.gather(*(gate.admit("falsches Kennwort") for _ in range(4)))
        longest, last = 0.0, time.monotonic()
        while not attempts.done():
            await asyncio.sleep(0.001)
            longest, last = max(longest, time.monotonic() - last), time.monotonic()
        return longest

    assert asyncio.run(scenario()) < 0.04


def test_a_short_password_cannot_be_chosen() -> None:
    for password in ("", "7319", "sieben7", "x" * 129):
        with pytest.raises(NetworkAccessError, match="8 bis 128"):
            make_password_hash(password)
    assert "acht--8!" not in make_password_hash("acht--8!")


# ---- Verschlüsselung und Freigabe ----------------------------------------------------------------


def test_the_network_only_speaks_encrypted(release: Path) -> None:
    """Kennwort und Programme ließen sich sonst mitlesen."""

    async def scenario() -> None:
        async with _machine(release) as (visitor, _, _service):
            reader, writer = await asyncio.open_connection("127.0.0.1", visitor.port)
            writer.write(f"GET / HTTP/1.1\r\nHost: {_NAME}:{visitor.port}\r\n\r\n".encode())
            assert b"HTTP" not in await asyncio.wait_for(reader.read(), 3.0)
            writer.close()
            old = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            old.check_hostname, old.verify_mode = False, ssl.CERT_NONE
            old.maximum_version = ssl.TLSVersion.TLSv1_1
            with pytest.raises(OSError):
                await asyncio.open_connection("127.0.0.1", visitor.port, ssl=old)
            # Wer das Zertifikat nicht kennt, wird gewarnt. Es gilt für die eingetragenen Namen.
            async with ClientSession() as http:
                with pytest.raises(ClientConnectorCertificateError):
                    await http.get(visitor.address)
            strict = ssl.create_default_context(cafile=str(release.with_suffix(".pem")))
            for name in (_NAME, "127.0.0.1"):
                _, encrypted = await asyncio.open_connection(
                    "127.0.0.1", visitor.port, ssl=strict, server_hostname=name
                )
                encrypted.close()

    asyncio.run(scenario())


def test_without_a_release_nothing_listens_in_the_network(tmp_path: Path) -> None:
    """Eine Freigabe entsteht nur bewusst, und ein Profil genügt dafür nicht."""

    async def scenario() -> object:
        service = FakeService()
        server = StatusWebSocketServer(
            service,
            ApiSchemaValidator(),
            access_key=ACCESS_KEY,
            open_network=lambda: load_network_access(tmp_path / "lan-access.toml"),
            port=0,
            network_port=0,
        )
        await server.start()
        try:
            assert server._network is None
            assert server._site is not None and server._site._server is not None
            addresses = {sock.getsockname()[0] for sock in server._site._server.sockets}
            assert addresses == {"127.0.0.1"}
            return server._network_state
        finally:
            await server.close()

    assert asyncio.run(scenario()) == {"state": "closed", "address": None, "cause": None}


def test_nobody_fills_the_log_with_wrong_passwords(
    release: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """# SAFETY: Es nimmt je Monat nur 100 MB auf. Danach stünde nichts mehr darin."""
    caplog.set_level(logging.INFO)

    async def scenario() -> None:
        async with _machine(release) as (visitor, _, _):
            for _ in range(30):
                async with visitor.socket() as ask:
                    await ask()
                    await ask(login("falsches Kennwort"), "access.response")

    asyncio.run(scenario())
    texts = [record.getMessage() for record in caplog.records]
    assert len([text for text in texts if "Anmeldung von 127.0.0.1" in text]) == 1
    assert [text for text in texts if "gesperrt" in text] == [
        "5 falsche Kennwörter nacheinander. Der Zugang im Netz ist 60 s lang gesperrt."
    ]


def _spoil(file: Path, text: str) -> None:
    file.write_text(text, encoding="utf-8")


def _lock_the_key(certificate: Path) -> None:
    """Sichere den privaten Schlüssel mit einem Kennwort, das niemand eingeben wird."""
    command = ["openssl", "pkey", "-in", str(certificate), "-aes256", "-passout", "pass:geheim"]
    locked = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    text = certificate.read_text("utf-8")
    certificate.write_text(locked + text[text.index("-----BEGIN CERTIFICATE") :], encoding="utf-8")


@pytest.mark.parametrize(
    ("damage", "cause"),
    [
        (lambda file: file.chmod(0o644), "0640 oder 0600"),
        (lambda file: file.chmod(0o660), "0640 oder 0600"),
        (lambda file: file.with_suffix(".pem").chmod(0o604), "0640 oder 0600"),
        (lambda file: file.with_suffix(".pem").unlink(), "Zertifikat"),
        (lambda file: _spoil(file.with_suffix(".pem"), "kein Zertifikat"), "Zertifikat"),
        (lambda file: _lock_the_key(file.with_suffix(".pem")), "Zertifikat"),
        (lambda file: _spoil(file, "[lan_access"), "lässt sich nicht lesen"),
        # So sah die Datei bis ADR-0028 aus. Ihre PIN durfte vier Ziffern haben.
        (lambda file: _spoil(file, '[lan_access]\npin_hash = "scrypt$1"\n'), "neu einrichten"),
        (lambda file: _spoil(file, "lan_access = 5\n"), "neu einrichten"),
        (
            lambda file: _spoil(file, file.read_text("utf-8").replace("$16384$", "$1048576$")),
            "neu einrichten",
        ),
        (
            lambda file: _spoil(file, re.sub(r"names = .*", "names = []", file.read_text("utf-8"))),
            "neu einrichten",
        ),
        (
            lambda file: _spoil(file, file.read_text("utf-8").replace('"127.0.0.1"\n', '"x"\n')),
            "Name or service|not known|resolution|gaierror|address",
        ),
    ],
    ids=[
        *("others read it", "group writes it", "others read the certificate", "no certificate"),
        *("broken certificate", "locked key", "no TOML", "from before", "wrong type"),
        *("expensive hash", "no names", "no such address"),
    ],
)
def test_a_faulty_release_never_stops_the_machine(
    release: Path,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    damage: Callable[[Path], object],
    cause: str,
) -> None:
    """# SAFETY: Der Bildschirm der Maschine läuft ohne das Netz weiter, und der Grund steht da."""
    caplog.set_level(logging.INFO)
    file = tmp_path / release.name
    for suffix in (".toml", ".pem"):
        copy = file.with_suffix(suffix)
        copy.write_bytes(release.with_suffix(suffix).read_bytes())
        copy.chmod(0o600)
    damage(file)

    async def scenario() -> None:
        service = FakeService()
        server = StatusWebSocketServer(
            service,
            ApiSchemaValidator(),
            command_handler=service,
            access_key=ACCESS_KEY,
            open_network=lambda: load_network_access(file),
            port=0,
            network_port=0,
        )
        await server.start()
        try:
            async with operator(websocket_url(server)) as websocket:
                status = json.loads(await websocket.recv())
                ApiSchemaValidator().validate_status(status)
                network = status["data"]["access"]["network"]
                assert (network["state"], network["address"]) == ("failed", None)
                assert re.search(cause, network["cause"]), network["cause"]
        finally:
            await server.close()

    asyncio.run(scenario())
    assert any("Der Zugang im Netz ist zu" in record.getMessage() for record in caplog.records)


def test_a_busy_port_in_the_network_does_not_stop_the_machine_either(release: Path) -> None:
    async def scenario() -> object:
        with socket.create_server(("127.0.0.1", 0)) as occupied:
            server = StatusWebSocketServer(
                FakeService(),
                ApiSchemaValidator(),
                access_key=ACCESS_KEY,
                open_network=lambda: load_network_access(release),
                port=0,
                network_port=occupied.getsockname()[1],
            )
            await server.start()
            try:
                return server._network_state["state"]
            finally:
                await server.close()

    assert asyncio.run(scenario()) == "failed"


# ---- Grenze der Verbindungen ---------------------------------------------------------------------


def test_the_network_cannot_use_up_all_connections(
    release: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Jede kostet eine Dateinummer, auch eine, die nie mit der Verschlüsselung beginnt.
    Ohne freie käme auch der Bildschirm der Maschine nicht mehr herein."""
    monkeypatch.setattr(network_access, "CONNECTIONS_PER_DEVICE", 3)
    monkeypatch.setattr(network_access, "CONNECTIONS_ALTOGETHER", 5)

    def count(connections: list[socket.socket]) -> int:
        open_ones = 0
        for connection in connections:
            connection.setblocking(False)
            try:
                open_ones += connection.recv(1) != b""
            except BlockingIOError:
                open_ones += 1
            except ConnectionError:
                pass
        return open_ones

    async def scenario() -> None:
        async with _machine(release) as (visitor, server, _):

            def crowd(device: str, size: int) -> list[socket.socket]:
                target = ("127.0.0.1", visitor.port)
                return [socket.create_connection(target, 1.0, (device, 0)) for _ in range(size)]

            first = crowd("127.0.0.2", 10)
            await asyncio.sleep(0.1)
            assert count(first) == 3
            others = crowd("127.0.0.3", 10)
            await asyncio.sleep(0.1)
            assert (count(first), count(others)) == (3, 2)
            async with operator(websocket_url(server)) as websocket:
                assert json.loads(await websocket.recv())["type"] == "status"
            # Wer geht, macht Platz.
            for connection in (*first, *others):
                connection.close()
            await asyncio.sleep(0.1)
            async with visitor.socket() as ask:
                assert (await ask())["type"] == "access.required"

    asyncio.run(scenario())


def test_who_never_encrypts_is_soon_gone(release: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sonst besetzt ein Gerät eine Minute lang alle Plätze, ohne etwas zu tun."""
    monkeypatch.setattr("api.status_stream._HANDSHAKE_SECONDS", 0.2)

    async def scenario() -> bytes:
        async with _machine(release) as (visitor, _, _service):
            reader, writer = await asyncio.open_connection("127.0.0.1", visitor.port)
            answer = await asyncio.wait_for(reader.read(), 2.0)
            writer.close()
            return answer

    assert asyncio.run(scenario()) == b""


def test_a_refused_connection_leaves_nothing_behind(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(network_access, "CONNECTIONS_PER_DEVICE", 1)
    with LimitedListener("127.0.0.1", 0) as listener:
        listener.listen()
        listener.settimeout(2.0)
        target = listener.getsockname()
        clients = [socket.create_connection(target) for _ in range(2)]
        accepted, _ = listener.accept()
        with pytest.raises(ConnectionAbortedError):
            listener.accept()
        assert listener._open == {"127.0.0.1": 1}
        accepted.close()
        accepted.close()
        assert listener._open == {}
        for client in clients:
            client.close()


# ---- Das Werkzeug der Installation ---------------------------------------------------------------


def test_the_setup_asks_for_everything_and_shows_the_fingerprint(
    repository_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    setup = _setup(repository_root)
    file = tmp_path / "etc" / "lan-access.toml"
    monkeypatch.setattr("builtins.input", lambda _question: "Fraese.local 192.168.1.20")
    monkeypatch.setattr("getpass.getpass", lambda _question: _PASSWORD)

    assert setup.main(["--file", str(file), "--group", grp.getgrgid(os.getgid()).gr_name]) == 0

    access = load_network_access(file)
    assert isinstance(access, NetworkAccess)
    assert (access.address, access.names) == ("0.0.0.0", ("fraese.local", "192.168.1.20"))
    output = capsys.readouterr().out
    assert "https://fraese.local:8443" in output
    assert setup.fingerprint(file.with_suffix(".pem")) in output
    assert _PASSWORD not in output + file.read_text(encoding="utf-8")
    assert [path.name for path in sorted(file.parent.iterdir())] == [
        "lan-access.pem",
        "lan-access.toml",
    ]


@pytest.mark.parametrize(
    ("names", "passwords"),
    [
        ("fraese.local", ("Kühler Stahl 42", "Kühler Stahl 43")),
        ("fraese.local", ("7319", "7319")),
        ("fraese.local,IP:1.2.3.4", (_PASSWORD, _PASSWORD)),
        ("https://fraese", (_PASSWORD, _PASSWORD)),
    ],
    ids=["different", "too short", "two in one", "an address of a page"],
)
def test_the_setup_changes_nothing_on_a_mistake(
    repository_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    names: str,
    passwords: tuple[str, str],
) -> None:
    setup = _setup(repository_root)
    answers = iter(passwords)
    monkeypatch.setattr("builtins.input", lambda _question: names)
    monkeypatch.setattr("getpass.getpass", lambda _question: next(answers))

    assert setup.main(["--file", str(tmp_path / "lan-access.toml")]) == 2
    assert list(tmp_path.iterdir()) == []
