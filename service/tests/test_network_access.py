"""Der Zugang im Netz: nur zusehen, nur verschlüsselt, mit Sperre (ADR-0028, E10)."""

from __future__ import annotations

import asyncio
import errno
import grp
import json
import logging
import os
import pty
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import unicodedata
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import pytest
from aiohttp import (
    ClientConnectorCertificateError,
    ClientError,
    ClientSession,
    TCPConnector,
    WSMsgType,
)
from multidict import CIMultiDict, CIMultiDictProxy

from api import network_access, status_stream
from api.access import Entrance, KeyGate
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
from tests.loop_turns import counted_turns
from tests.visitors import ACCESS_KEY, load_setup, login, operator, websocket_url

_PASSWORD = "Kühler Stahl 42"
_NAME = "fraese.local"


@pytest.fixture(scope="session")
def release(repository_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Eine Freigabe, wie sie das Werkzeug der Installation schreibt."""
    file = tmp_path_factory.mktemp("etc") / "lan-access.toml"
    load_setup(repository_root).write_release(
        file, "127.0.0.1", [_NAME, "127.0.0.1"], _PASSWORD, group=None
    )
    return file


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
        # Auch das fünfte ist geprüft. Wer es gespeichert hat, soll es vergessen.
        assert wrong == [("invalid_secret", None)] * 4 + [("invalid_secret", 60)]
        # Auch das richtige hilft jetzt nicht, und Raten verlängert die Sperre nicht.
        clock.now += 59.5
        assert await attempt(_PASSWORD) == ("locked", 1)
        assert await attempt("noch nie versucht") == ("locked", 1)
        # Danach hat man wieder einen Versuch. Jeder falsche verdoppelt die Sperre.
        clock.now += 0.5
        for expected in (120, 240, 480):
            assert await attempt(f"falsch nach {expected}") == ("invalid_secret", expected)
            clock.now += expected
        for number in range(40):
            reason, seconds = await attempt(f"noch ein falsches {number}")
            assert reason == "invalid_secret"
            assert seconds is not None and 480 < seconds <= 86_400
            clock.now += seconds
        assert seconds == 86_400
        # Ein richtiges setzt die Zählung zurück.
        assert await attempt(_PASSWORD) == ("observer", None)
        assert [await attempt(f"wieder {number}") for number in range(4)] == wrong[:4]
        assert await attempt(_PASSWORD) == ("observer", None)

    asyncio.run(scenario())


def test_devices_with_the_old_password_lock_out_nobody(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nach einem neuen Kennwort versucht es jedes offene Tablet noch einmal mit dem alten."""
    _quick(monkeypatch)
    clock = Clock()
    gate = PasswordGate(make_password_hash(_PASSWORD), monotonic=clock)

    async def attempt(secret: str) -> tuple[str | None, int | None]:
        admission = await gate.admit(secret)
        return admission.role or admission.reason, admission.locked_seconds

    async def scenario() -> None:
        assert {await attempt("das alte Kennwort") for _ in range(50)} == {("invalid_secret", None)}
        assert await attempt(_PASSWORD) == ("observer", None)
        # Es bleibt falsch, auch in einer Sperre. So vergisst es das Gerät.
        for number in range(5):
            await attempt(f"falsch {number}")
        assert await attempt("das alte Kennwort") == ("invalid_secret", 60)
        # Gemerkt wird nur eine begrenzte Zahl.
        for number in range(1100):
            clock.now += 100_000
            await attempt(f"geraten {number}")
        assert len(gate._wrong) <= 1000

    asyncio.run(scenario())


def test_umlauts_count_however_a_device_writes_them() -> None:
    """Manches Gerät schickt „ü“ als u und zwei Punkte."""
    gate = PasswordGate(make_password_hash(_PASSWORD))
    apart = unicodedata.normalize("NFD", _PASSWORD)

    assert apart != _PASSWORD
    assert asyncio.run(gate.admit(apart)).role == "observer"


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
    assert (reasons.count("invalid_secret"), reasons.count("locked")) == (5, 96)


def test_checking_a_password_holds_up_nobody() -> None:
    """# SAFETY: Eine Prüfung dauert 50 ms. In der Ereignisschleife verzögerte sie jeden Stopp."""
    gate = PasswordGate(make_password_hash(_PASSWORD))

    async def scenario() -> int:
        async with counted_turns() as turns:
            await asyncio.gather(*(gate.admit("falsches Kennwort") for _ in range(4)))
        return turns.count

    # Stünde die Schleife bei jeder Prüfung, käme sie nur dazwischen je einmal herum.
    assert asyncio.run(scenario()) >= 20


def test_a_short_password_cannot_be_chosen() -> None:
    for password in ("", "7319", "sieben7", "x" * 129):
        with pytest.raises(NetworkAccessError, match="8 bis 128"):
            make_password_hash(password)
    for password in (" acht--8!", "acht--8! "):  # Die Oberfläche schneidet den Rand ab.
        with pytest.raises(NetworkAccessError, match="Leerzeichen"):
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
            for number in range(30):
                async with visitor.socket() as ask:
                    await ask()
                    await ask(login(f"falsches Kennwort {number}"), "access.response")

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
        (lambda file: file.with_suffix(".pem").unlink(), r"nicht benutzen\. Es gibt sie nicht\."),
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
        # Nach einem Namen fragte der Service im Netz. Schwieg es, stand er jedes Mal 10 s.
        (
            lambda file: _spoil(
                file, file.read_text("utf-8").replace('"127.0.0.1"\n', '"localhost"\n')
            ),
            "Adresse „localhost“. Dort muss eine IPv4-Adresse stehen",
        ),
        # Ein unsichtbares Zeichen in der Datei hielt den ganzen Service auf.
        (
            lambda file: _spoil(
                file, file.read_text("utf-8").replace('"127.0.0.1"\n', '"127.0.0.1\\u0000"\n')
            ),
            "Dort muss eine IPv4-Adresse stehen",
        ),
        (
            lambda file: _spoil(
                file, file.read_text("utf-8").replace('"127.0.0.1"\n', '"203.0.113.7"\n')
            ),
            r"Die Adresse 203\.0\.113\.7 gibt es an diesem Rechner nicht",
        ),
    ],
    ids=[
        *("others read it", "group writes it", "others read the certificate", "no certificate"),
        *("broken certificate", "locked key", "no TOML", "from before", "wrong type"),
        *("expensive hash", "no names", "a name", "invisible sign", "no such address"),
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


def test_a_failed_attempt_does_not_occupy_the_port_itself(
    release: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sonst scheiterte jeder weitere Versuch an dem Port, den der erste noch hält."""
    listeners: list[LimitedListener] = []

    class Unwilling(LimitedListener):
        def listen(self, *_arguments: int) -> None:
            listeners.append(self)
            raise OSError(errno.EADDRINUSE, "Address already in use")

    monkeypatch.setattr("api.status_stream.LimitedListener", Unwilling)

    async def scenario() -> None:
        server = StatusWebSocketServer(
            FakeService(),
            ApiSchemaValidator(),
            access_key=ACCESS_KEY,
            open_network=lambda: load_network_access(release),
            port=0,
            network_port=0,
        )
        await server.start()
        try:
            assert [listener.fileno() for listener in listeners] == [-1]
        finally:
            await server.close()

    asyncio.run(scenario())


def test_a_busy_port_in_the_network_does_not_stop_the_machine_either(
    release: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Sobald er frei ist, geht der Zugang von selbst auf, und der Bildschirm zeigt es."""
    assert 5 <= status_stream._NETWORK_RETRY_SECONDS <= 60  # So steht es in der Anleitung.
    monkeypatch.setattr("api.status_stream._NETWORK_RETRY_SECONDS", 0.05)
    service = FakeService()

    async def scenario() -> list[dict[str, object]]:
        occupied = socket.create_server(("127.0.0.1", 0))
        port = occupied.getsockname()[1]
        server = StatusWebSocketServer(
            service,
            ApiSchemaValidator(),
            command_handler=service,
            access_key=ACCESS_KEY,
            open_network=lambda: load_network_access(release),
            port=0,
            network_port=port,
        )
        await server.start()
        try:
            async with operator(websocket_url(server)) as websocket, asyncio.timeout(5.0):
                seen = [json.loads(await websocket.recv())["data"]["access"]["network"]]
                assert seen[0]["cause"] == (
                    f"Port {port} ist belegt, vielleicht von einem anderen Programm."
                )
                await asyncio.sleep(0.3)
                occupied.close()
                while len(seen) == 1:
                    message = json.loads(await websocket.recv())
                    if message["type"] == "status" and "access" in message["data"]:
                        seen.append(message["data"]["access"]["network"])
                return seen
        finally:
            occupied.close()
            await server.close()

    assert [network["state"] for network in asyncio.run(scenario())] == ["failed", "open"]
    # Jeder Versuch scheitert gleich. Einmal genügt im Protokoll.
    assert len([r for r in caplog.records if "ist belegt" in r.getMessage()]) == 1


def test_the_screen_of_the_machine_does_not_wait_for_the_network(release: Path) -> None:
    """# SAFETY: Eine langsame Platte hielte sonst auch „Stopp" auf."""
    read = threading.Event()

    def slowly() -> NetworkAccess | None:
        read.wait(5.0)
        return load_network_access(release)

    async def scenario() -> None:
        service = FakeService()
        server = StatusWebSocketServer(
            service,
            ApiSchemaValidator(),
            command_handler=service,
            access_key=ACCESS_KEY,
            open_network=slowly,
            port=0,
            network_port=0,
        )
        starting = asyncio.create_task(server.start())
        try:
            async with asyncio.timeout(3.0):
                while server._site is None:
                    await asyncio.sleep(0.01)
                async with operator(websocket_url(server)):
                    assert not starting.done()
        finally:
            read.set()
            await starting
            await server.close()

    asyncio.run(scenario())


def test_after_the_end_nobody_reaches_the_network_port(release: Path) -> None:
    async def scenario() -> None:
        async with _machine(release) as (visitor, server, _):
            socket.create_connection(("127.0.0.1", visitor.port), 1.0).close()
            await server.close()
            with pytest.raises(ConnectionRefusedError):
                socket.create_connection(("127.0.0.1", visitor.port), 1.0)

    asyncio.run(scenario())


def test_after_a_crash_the_network_opens_again_at_once() -> None:
    """Verbindungen, die der Service zuerst geschlossen hat, belegen den Port noch eine Minute."""
    with LimitedListener("127.0.0.1", 0) as listener:
        listener.listen()
        port = listener.getsockname()[1]
        visitor = socket.create_connection(("127.0.0.1", port))
        accepted, _ = listener.accept()
        accepted.close()
        assert visitor.recv(1) == b""
        visitor.close()

    with LimitedListener("127.0.0.1", port) as again:
        assert again.getsockname()[1] == port


def test_nobody_asks_for_a_password_in_the_terminal(release: Path, tmp_path: Path) -> None:
    """Wer den Service von Hand startet, sähe sonst eine Frage von OpenSSL, und er käme nie hoch."""
    file = tmp_path / release.name
    for suffix in (".toml", ".pem"):
        copy = file.with_suffix(suffix)
        copy.write_bytes(release.with_suffix(suffix).read_bytes())
        copy.chmod(0o600)
    _lock_the_key(file.with_suffix(".pem"))
    program = (
        "import os, sys; from pathlib import Path; os.open(os.ttyname(0), os.O_RDWR)\n"
        "from api.network_access import NetworkAccessError, load_network_access\n"
        "try: load_network_access(Path(sys.argv[1]))\n"
        "except NetworkAccessError: print('gescheitert')\n"
    )
    ours, theirs = pty.openpty()
    try:
        result = subprocess.run(
            [sys.executable, "-c", program, str(file)],
            stdin=theirs,
            stdout=subprocess.PIPE,
            start_new_session=True,
            timeout=20,
            check=True,
            env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
        )
    finally:
        os.close(ours)
        os.close(theirs)
    assert result.stdout == b"gescheitert\n"


def test_capital_letters_in_a_name_make_no_difference() -> None:
    """Browser schreiben Namen klein, wer sie einträgt, vielleicht nicht."""
    entrance = Entrance(KeyGate(ACCESS_KEY), "https", ["Fraese.LOCAL"])
    entrance.listen_on(8443)

    for host in ("fraese.local:8443", "FRAESE.local:8443"):
        headers = CIMultiDict({"Host": host, "Origin": "https://fraese.local:8443"})
        assert entrance.objection(CIMultiDictProxy(headers)) is None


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

    async def settle(expected: list[int], *crowds: list[socket.socket]) -> None:
        """Warte, bis der Service alle abgewiesen hat, und sieh nach, ob es dabei bleibt."""
        for _ in range(250):
            if [count(crowd) for crowd in crowds] == expected:
                break
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.1)
        assert [count(crowd) for crowd in crowds] == expected

    async def scenario() -> None:
        async with _machine(release) as (visitor, server, _):

            def crowd(device: str, size: int) -> list[socket.socket]:
                target = ("127.0.0.1", visitor.port)
                return [socket.create_connection(target, 1.0, (device, 0)) for _ in range(size)]

            first = crowd("127.0.0.2", 10)
            await settle([3], first)
            others = crowd("127.0.0.3", 10)
            await settle([3, 2], first, others)
            async with operator(websocket_url(server)) as websocket:
                assert json.loads(await websocket.recv())["type"] == "status"
            # Wer geht, macht Platz, sobald der Service es merkt.
            for connection in (*first, *others):
                connection.close()
            for _ in range(250):
                with suppress(ClientError, OSError):
                    async with visitor.socket() as ask:
                        assert (await ask())["type"] == "access.required"
                        return
                await asyncio.sleep(0.02)
            pytest.fail("Kein Platz wird frei.")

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
    setup = load_setup(repository_root)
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


def test_a_new_password_alone_keeps_the_certificate(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sonst müsste jedes Gerät es neu annehmen. Ein offenes Tablet versuchte es für immer."""
    setup = load_setup(repository_root)
    file = tmp_path / "lan-access.toml"
    certificate = file.with_suffix(".pem")
    names = ["fraese.local", "192.168.1.20"]

    def write(password: str, names: list[str]) -> tuple[bool, bytes]:
        is_new = setup.write_release(file, "0.0.0.0", names, password, group=None)
        return is_new, certificate.read_bytes()

    is_new, first = write(_PASSWORD, names)
    assert is_new
    assert write("Ein neues Kennwort", names[::-1]) == (False, first)
    access = load_network_access(file)
    assert access is not None
    gate = PasswordGate(access.password_hash)
    assert asyncio.run(gate.admit("Ein neues Kennwort")).role == "observer"

    # Für einen anderen Namen gilt es nicht, und bald abgelaufen soll es auch nicht sein.
    for changed in (["fraese.local"], ["fraese.local", "192.168.1.21"]):
        is_new, now = write(_PASSWORD, changed)
        assert is_new and now != first
    monkeypatch.setattr(setup, "RENEW_BEFORE_DAYS", setup.VALID_DAYS + 1)
    assert write(_PASSWORD, ["fraese.local", "192.168.1.21"])[0]
    certificate.write_text("kaputt", encoding="ascii")
    assert write(_PASSWORD, names)[0]


@pytest.mark.parametrize(
    ("names", "passwords", "address", "said"),
    [
        ("fraese.local", ("Kühler Stahl 42", "Kühler Stahl 43"), "0.0.0.0", "stimmen nicht"),
        ("fraese.local", ("7319", "7319"), "0.0.0.0", "8 bis 128"),
        ("fraese.local", ("Stahl 2026 ",) * 2, "0.0.0.0", "Leerzeichen"),
        ("fraese.local,IP:1.2.3.4", (_PASSWORD, _PASSWORD), "0.0.0.0", "kein Name"),
        ("https://fraese", (_PASSWORD, _PASSWORD), "0.0.0.0", "kein Name"),
        ("192.168.1.300", (_PASSWORD, _PASSWORD), "0.0.0.0", "„192.168.1.300“ ist keine"),
        ("fraese.local", (_PASSWORD, _PASSWORD), "eth0", "„eth0“ ist keine IPv4-Adresse"),
    ],
    ids=[
        *("different", "too short", "space at the end", "two in one", "an address of a page"),
        *("no such address", "the name of a network card"),
    ],
)
def test_the_setup_changes_nothing_on_a_mistake(
    repository_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    names: str,
    passwords: tuple[str, str],
    address: str,
    said: str,
) -> None:
    setup = load_setup(repository_root)
    answers = iter(passwords)
    monkeypatch.setattr("builtins.input", lambda _question: names)
    monkeypatch.setattr("getpass.getpass", lambda _question: next(answers))

    assert setup.main(["--file", str(tmp_path / "lan-access.toml"), "--address", address]) == 2
    assert said in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []
