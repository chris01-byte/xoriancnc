"""Niemand überschreibt, was er nicht gesehen hat (B-40, ADR-0044).

Programme und Entwürfe von Profilen gehen denselben Weg, deshalb läuft fast alles hier mit beiden.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import time
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from aiohttp import ClientResponse, ClientSession

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from core import stored_text
from core.profile_manager import ProfileActivationResult, ProfileManager, ProfileStore
from core.program_store import ProgramStore
from tests.fakes import FakeService
from tests.visitors import ACCESS_KEY, operator_http, websocket_url

NAMES = {"programs": "teil.ngc", "profiles": "entwurf"}


class _Idle:
    """Gerade aktiviert niemand etwas."""

    activating = None

    def activate_profile(self, *_: object, **__: object) -> ProfileActivationResult:
        raise AssertionError


class Shelf:
    """Ein Gerät, das Texte einer Art liest und speichert."""

    def __init__(self, session: ClientSession, port: int, kind: str, folder: Path) -> None:
        self._session, self._kind = session, kind
        self._url = f"http://127.0.0.1:{port}/api/v1/{kind}"
        suffix = ".toml" if kind == "profiles" else ""
        self.file = folder / kind / f"{NAMES[kind]}{suffix}"

    async def get(self) -> ClientResponse:
        return await self._session.get(f"{self._url}/{NAMES[self._kind]}")

    async def listed(self) -> str | None:
        """Nenne die Fassung, die in der Liste steht."""
        document = await (await self._session.get(self._url)).json()
        ApiSchemaValidator().validate_profile_list(document)
        (own,) = (one for one in document["profiles"] if one["name"] == NAMES[self._kind])
        version = own["version"]
        assert version is None or isinstance(version, str)
        return version

    async def read(self) -> tuple[str, str | None]:
        """Nenne Text und Fassung."""
        answer = await self.get()
        assert answer.status == 200
        return await answer.text(), answer.headers.get("ETag")

    async def save(self, text: str, seen: str | None = None) -> ClientResponse:
        """Speichere. ``seen`` ist die Fassung, die das Gerät vor sich hatte."""
        headers = {"content-type": "text/plain; charset=utf-8"}
        answer = await self._session.put(
            f"{self._url}/{NAMES[self._kind]}",
            data=text.encode(),
            headers=headers if seen is None else {**headers, "If-Match": seen},
        )
        await answer.read()
        return answer

    async def remove(self, seen: str | None = None) -> ClientResponse:
        headers = {} if seen is None else {"If-Match": seen}
        return await self._session.delete(f"{self._url}/{NAMES[self._kind]}", headers=headers)

    async def refusal(self, answer: ClientResponse) -> tuple[int, str]:
        """Nenne, womit der Service ablehnt."""
        document, validator = await answer.json(), ApiSchemaValidator()
        if self._kind == "programs":
            validator.validate_http_error(document)
        else:
            validator.validate_profile_error(document)
        assert NAMES[self._kind] in document["message"]
        return answer.status, document["reason"]


Run = Callable[[Callable[[Shelf], Awaitable[None]]], None]


@pytest.fixture(params=["programs", "profiles"])
def kind(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture
def run(kind: str, repository_root: Path, tmp_path: Path) -> Iterator[Run]:
    profiles = ProfileStore(tmp_path / "profiles")
    profiles.initialize(repository_root / "profiles" / "sim.toml")

    def run(scenario: Callable[[Shelf], Awaitable[None]]) -> None:
        async def with_service() -> None:
            server = StatusWebSocketServer(
                FakeService(),
                ApiSchemaValidator(),
                program_store=ProgramStore(tmp_path / "programs"),
                profile_manager=ProfileManager(profiles, _Idle()),  # type: ignore[arg-type]
                access_key=ACCESS_KEY,
                port=0,
            )
            await server.start()
            try:
                async with operator_http(websocket_url(server)) as session:
                    await scenario(Shelf(session, server.bound_port, kind, tmp_path))
            finally:
                await server.close()

        asyncio.run(with_service())

    yield run


def _version(text: str) -> str:
    return f'"{hashlib.sha256(text.encode()).hexdigest()}"'


def test_a_text_comes_with_its_version(run: Run) -> None:
    async def scenario(shelf: Shelf) -> None:
        for text in ("; eins\n", "; zwei, mit Ümlaut\n"):
            seen = _version("; eins\n") if "zwei" in text else None
            answer = await shelf.save(text, seen)
            assert answer.status < 300
            assert answer.headers["ETag"] == _version(text)
            assert await shelf.read() == (text, _version(text))

    run(scenario)


def test_nobody_replaces_what_he_has_not_seen(run: Run) -> None:
    """„Programm hochladen“ ersetzte still, was unter diesem Namen stand (B-40)."""

    async def scenario(shelf: Shelf) -> None:
        await shelf.save("; eine Stunde Arbeit\n")
        answer = await shelf.save("; ein ganz anderes\n")
        assert await shelf.refusal(answer) == (428, "text_outdated")
        text, version = await shelf.read()
        assert text == "; eine Stunde Arbeit\n"
        # Womit es dann geht, steht in der Ablehnung: Genau danach fragt die Oberfläche.
        assert answer.headers["ETag"] == version
        assert (await shelf.save("; ein ganz anderes\n", version)).status < 300
        assert (await shelf.read())[0] == "; ein ganz anderes\n"

    run(scenario)


def test_somebody_else_was_faster(run: Run) -> None:
    """Zwei Geräte mit demselben Text: Der zweite, der speichert, weiß vom ersten nichts."""

    async def scenario(shelf: Shelf) -> None:
        await shelf.save("; vorher\n")
        _, seen_by_both = await shelf.read()
        assert (await shelf.save("; das eine\n", seen_by_both)).status < 300
        answer = await shelf.save("; das andere\n", seen_by_both)
        assert await shelf.refusal(answer) == (412, "text_outdated")
        assert await shelf.read() == ("; das eine\n", answer.headers["ETag"])

    run(scenario)


def test_what_is_gone_does_not_come_back_by_itself(run: Run) -> None:
    async def scenario(shelf: Shelf) -> None:
        await shelf.save("; vorher\n")
        _, seen = await shelf.read()
        assert (await shelf.remove(seen)).status < 300
        answer = await shelf.save("; nachher\n", seen)
        assert await shelf.refusal(answer) == (412, "text_outdated")
        assert "ETag" not in answer.headers and not shelf.file.exists()
        assert (await shelf.save("; nachher\n")).status < 300

    run(scenario)


def test_the_same_text_is_no_conflict(run: Run) -> None:
    """Das Gerät bekam keine Antwort und versucht es noch einmal."""

    async def scenario(shelf: Shelf) -> None:
        await shelf.save("; vorher\n")
        _, seen = await shelf.read()
        for version in (seen, seen, None):
            answer = await shelf.save("; nachher\n", version)
            assert answer.status < 300
            assert answer.headers["ETag"] == _version("; nachher\n")

    run(scenario)


def test_of_all_who_save_at_the_same_time_one_wins(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Alle vergleichen zuerst, und dann schreiben alle. Der letzte gewönne."""
    replace = os.replace

    def slow(*arguments: Any, **options: Any) -> None:
        time.sleep(0.05)
        replace(*arguments, **options)

    async def scenario(shelf: Shelf) -> None:
        await shelf.save("; vorher\n")
        _, seen = await shelf.read()
        monkeypatch.setattr(os, "replace", slow)
        texts = [f"; Gerät {number}\n" for number in range(6)]
        answers = await asyncio.gather(*(shelf.save(text, seen) for text in texts))
        won = [text for text, answer in zip(texts, answers, strict=True) if answer.status < 300]
        assert len(won) == 1
        assert await shelf.read() == (won[0], _version(won[0]))
        assert {answer.status for answer in answers} - {200, 201} == {412}

    run(scenario)


@pytest.mark.parametrize("seen", ["*", "{0}", 'W/"{0}"', '"{0}", "{0}"', '""', '"abc"'])
def test_exactly_one_version_can_be_named(run: Run, seen: str) -> None:
    """Mit „*“ ersetzte jemand, was auch immer dort steht, also auch, was er nie gesehen hat."""

    async def scenario(shelf: Shelf) -> None:
        await shelf.save("; vorher\n")
        bare = _version("; vorher\n").strip('"')
        answer = await shelf.save("; nachher\n", seen.format(bare))
        document = await answer.json()
        assert (answer.status, document["reason"]) == (400, "invalid_params")
        assert "If-Match" in document["message"]
        assert (await shelf.read())[0] == "; vorher\n"

    run(scenario)


def test_only_what_was_on_the_screen_is_deleted(run: Run) -> None:
    """Jemand hat darunter inzwischen etwas anderes gespeichert. Entwürfe von Profilen verschwanden
    trotzdem, und Programme, wenn der Absender gar nichts nannte."""

    async def scenario(shelf: Shelf) -> None:
        await shelf.save("# vorher\n")
        _, seen = await shelf.read()
        await shelf.save("# eine Stunde Arbeit\n", seen)
        for names, status in ((seen, 412), (None, 428)):
            refused = await shelf.remove(names)
            assert await shelf.refusal(refused) == (status, "text_outdated")
            text, version = await shelf.read()
            assert text == "# eine Stunde Arbeit\n"
            assert refused.headers["ETag"] == version
        assert (await shelf.remove("*")).status == 400
        assert (await shelf.remove(version)).status < 300
        assert (await shelf.remove(version)).status == 404

    run(scenario)


@pytest.mark.parametrize("content", [b"; f\xfcr den Halter\n", b"; \x00", b"; " + b"x" * 2**21])
@pytest.mark.parametrize("kind", ["programs"], indirect=True)
def test_what_nobody_can_read_can_be_deleted(run: Run, content: bytes) -> None:
    """Sonst bliebe es für immer liegen. Welche Fassung das ist, sagt die Ablehnung beim Lesen."""

    async def scenario(shelf: Shelf) -> None:
        shelf.file.parent.mkdir(exist_ok=True)
        shelf.file.write_bytes(content)
        answer = await shelf.get()
        assert answer.status == 400
        assert answer.headers["ETag"] == f'"{hashlib.sha256(content).hexdigest()}"'
        assert (await shelf.remove(answer.headers["ETag"])).status == 204
        assert not shelf.file.exists()

    run(scenario)


@pytest.mark.parametrize("kind", ["profiles"], indirect=True)
def test_the_list_of_profiles_tells_their_versions(run: Run) -> None:
    """In der Liste steht kein Text. Gelöscht wird, was darin stand, und nicht, was inzwischen ein
    anderer unter dem Namen gespeichert hat."""

    async def scenario(shelf: Shelf) -> None:
        await shelf.save("# vorher\n")
        listed = await shelf.listed()
        assert listed == (await shelf.read())[1]
        await shelf.save("# eine Stunde Arbeit\n", listed)
        assert (await shelf.remove(listed)).status == 412
        # Auch was sich nicht lesen lässt, hat eine, und was die Platte nicht hergibt, keine.
        shelf.file.write_bytes(b"\xff\xfe")
        assert await shelf.listed() == f'"{hashlib.sha256(bytes([255, 254])).hexdigest()}"'
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(stored_text, "version_at", _fails)
            assert await shelf.listed() is None
            assert (await shelf.remove()).status == 200

    run(scenario)


def _fails(_path: Path) -> str:
    raise PermissionError


def test_line_ends_from_windows_are_no_conflict(run: Run) -> None:
    """Jemand hat den Text am Rechner geschrieben. Im Editor sind seine Zeilenenden nicht zu sehen,
    und geändert hat ihn seither niemand."""

    async def scenario(shelf: Shelf) -> None:
        await shelf.save("; vorher\n")
        shelf.file.write_bytes(b"; von Hand\r\n; am Rechner\r\n")
        text, seen = await shelf.read()
        assert text.splitlines() == ["; von Hand", "; am Rechner"]
        assert (await shelf.save("; nachher\n", seen)).status < 300

    run(scenario)


@pytest.mark.parametrize("kind", ["programs"], indirect=True)
def test_even_what_nobody_can_read_is_not_replaced_unseen(run: Run) -> None:
    """Jemand hat die Datei am Rechner in den Ordner kopiert, in einer anderen Kodierung."""

    async def scenario(shelf: Shelf) -> None:
        shelf.file.parent.mkdir(exist_ok=True)
        shelf.file.write_bytes(b"; f\xfcr den Halter\n")
        answer = await shelf.save("; neu\n")
        assert await shelf.refusal(answer) == (428, "text_outdated")
        assert shelf.file.read_bytes() == b"; f\xfcr den Halter\n"
        assert (await shelf.save("; neu\n", answer.headers["ETag"])).status < 300

    run(scenario)
