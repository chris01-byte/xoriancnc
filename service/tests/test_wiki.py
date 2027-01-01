"""Das Wiki stimmt mit Vertrag, Code und Oberfläche überein.

Menschen und KI-Agenten schlagen darin nach. Eine falsche Anleitung ist schlimmer als keine.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import sys
import tomllib
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import load_profile
from core.state_machine import COMMAND_RULES
from tests import mesa_profiles
from tests.fakes import FakeService
from tests.visitors import ACCESS_KEY, websocket_url

ROOT = Path(__file__).resolve().parents[2]
WIKI = ROOT / "docs" / "wiki"
# Zeitdokumente, die niemand mehr ändert.
FINISHED = ("docs/tasks/", "docs/projektbericht.md")


def _pages() -> list[Path]:
    everywhere = [*ROOT.glob("*.md"), ROOT / "llms.txt", *(ROOT / "docs").rglob("*.md")]
    return [page for page in sorted(everywhere) if not _name(page).startswith(FINISHED)]


def _name(page: Path) -> str:
    return page.relative_to(ROOT).as_posix()


def _without_code(text: str) -> str:
    return re.sub(r"```.*?```|`[^`\n]*`", "", text, flags=re.DOTALL)


def _anchors(page: Path) -> set[str]:
    """Bilde die Anker der Überschriften so, wie GitHub es tut."""
    seen: Counter[str] = Counter()
    anchors = set()
    text = re.sub(r"```.*?```", "", page.read_text("utf-8"), flags=re.DOTALL)
    for heading in re.findall(r"^#{1,6} +(.+?) *$", text, re.MULTILINE):
        words = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
        anchor = re.sub(r"[^\w\- ]", "", words.lower()).replace(" ", "-")
        anchors.add(f"{anchor}-{seen[anchor]}" if seen[anchor] else anchor)
        seen[anchor] += 1
    return anchors


@pytest.mark.parametrize("page", _pages(), ids=_name)
def test_every_link_in_the_documentation_leads_somewhere(page: Path) -> None:
    """Ein toter Verweis kostet Menschen Zeit. Ein Agent erfindet dann, was dort stehen könnte."""
    dead = []
    for target in re.findall(r"\]\(([^)\s]+)\)", _without_code(page.read_text("utf-8"))):
        if re.match(r"[a-z]+:", target):
            continue
        path, _, anchor = target.partition("#")
        file = (page.parent / path).resolve() if path else page
        if not file.exists() or (anchor and file.suffix == ".md" and anchor not in _anchors(file)):
            dead.append(target)
    assert dead == []


def test_the_reference_pages_are_up_to_date() -> None:
    """Sonst: ``python3 tools/build_wiki.py`` ausführen."""
    pages = _builder().render(ROOT)
    outdated = [
        name.as_posix() for name, text in pages.items() if (ROOT / name).read_text("utf-8") != text
    ]
    assert outdated == []
    assert {_name(page) for page in (WIKI / "referenz").iterdir()} == {
        name.as_posix() for name in pages
    }


def test_the_wiki_names_every_button_as_the_interface_does() -> None:
    """Texte der Oberfläche stehen im Wiki **„so“**. Nach einem Knopf, den es nicht gibt, sucht man
    vergeblich."""
    source = (ROOT / "ui/src/i18n/de.ts").read_text("utf-8")
    texts = [text.replace("\\'", "'") for text in re.findall(r"'((?:[^'\\\n]|\\.)*)'", source)]
    known = [
        re.compile(re.sub(r"\\\{\w+\\\}", ".+", re.escape(text)))
        for text in texts
        if re.search(r"[^\W\d_]", re.sub(r"\{\w+\}", "", text))  # Sonst passte „{kind}“ auf alles.
    ]
    line = r"(?:[^„“\n]|„[^“\n]*“)+"  # Auch darin kann etwas in Anführungszeichen stehen.
    unknown = {
        f"{_name(page)}: {label}"
        for page in WIKI.glob("*.md")
        for label in re.findall(rf"\*\*„({line}(?:\n{line})?)“\*\*", page.read_text("utf-8"))
        if not any(text.fullmatch(re.sub(r"\s+", " ", label)) for text in known)
    }
    assert unknown == set()


def test_the_wiki_names_only_commands_that_exist() -> None:
    document = json.loads((ROOT / "docs/api/command.schema.json").read_text("utf-8"))
    commands = set(document["$defs"]["request"]["properties"]["action"]["enum"])
    assert set(COMMAND_RULES) <= commands
    families = "|".join(sorted({command.split(".")[0] for command in commands}))
    named = {
        name
        for page in WIKI.rglob("*.md")
        for name in re.findall(rf"`((?:{families})\.[a-z_.]+)`", page.read_text("utf-8"))
    }
    fields = json.loads((ROOT / "docs/api/status.schema.json").read_text("utf-8"))
    status = fields["$defs"]["status_data"]["properties"]
    statuses = {name for name in named if name.split(".")[0] in status}
    assert named - statuses - commands == set()


def test_every_example_command_fits_the_contract() -> None:
    page = (WIKI / "referenz/kommandos.md").read_text("utf-8")
    examples = [json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", page)]
    assert len(examples) == 50
    for example in examples:
        ApiSchemaValidator().validate_command_request(example)


def test_every_message_shown_on_the_interface_page_fits_the_contract() -> None:
    """Der aufgezeichnete Ablauf dient als Vorlage. Eine veraltete Nachricht führt in die Irre."""
    page = (WIKI / "schnittstelle.md").read_text("utf-8")
    recorded = [json.loads(line) for line in re.findall(r"^[→←] (\{.*\})$", page, re.MULTILINE)]
    blocks = [
        json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", page, flags=re.DOTALL)
    ]
    finding = blocks.pop()
    schemas = ApiSchemaValidator()
    validate = {
        "access.required": schemas.validate_access,
        "access.authenticate": schemas.validate_access,
        "access.response": schemas.validate_access,
        "command": schemas.validate_command_request,
        "command.response": schemas.validate_command_response,
        "status": schemas.validate_status,
        "event": schemas.validate_event,
    }
    complete = [message for message in recorded if "…" not in message.get("data", {})]
    assert (len(recorded), len(recorded) - len(complete), len(blocks)) == (22, 1, 2)
    for message in [*complete, *blocks]:
        validate[message["type"]](message)
    (check,) = [m["data"] for m in recorded if "check_id" in m.get("data", {})]
    schemas.validate_program_check({**check, "findings": [finding]})


def test_every_page_can_be_found() -> None:
    """Menschen beginnen auf der Startseite, KI-Agenten bei llms.txt."""
    pages = {_name(page) for page in WIKI.rglob("*.md")}
    start = (WIKI / "README.md").read_text("utf-8")
    from_start = {f"docs/wiki/{link}" for link in re.findall(r"\]\(([\w/-]+\.md)\)", start)}
    from_index = set(re.findall(r"\]\(([\w./-]+\.md)\)", (ROOT / "llms.txt").read_text("utf-8")))
    assert pages - from_start == {"docs/wiki/README.md"}
    assert pages - from_index == set()


def test_the_example_for_a_probe_is_valid(tmp_path: Path) -> None:
    """Wer es in sein Profil abschreibt, bekommt weder Fehler noch Warnung."""
    page = (WIKI / "antasten.md").read_text("utf-8")
    (example,) = re.findall(r"```toml\n(.*?)```", page, re.DOTALL)
    path = tmp_path / "card.toml"
    machine = {**mesa_profiles.document(), **tomllib.loads(example)}
    path.write_text(mesa_profiles.as_toml(machine), encoding="utf-8")
    profile = load_profile(path)
    assert profile.probe is not None and profile.toolsetter is not None
    assert profile.warnings == ()


def test_the_example_program_of_the_wiki_works(tmp_path: Path) -> None:
    """Wer es abschreibt, soll gleich einen Status sehen."""
    page = (WIKI / "schnittstelle.md").read_text("utf-8")
    (program,) = re.findall(r"```python\n(.*?)```", page, re.DOTALL)
    access = tmp_path / ".xoriancnc" / "access"
    access.mkdir(parents=True)
    (access / "key.json").write_text(json.dumps({"key": ACCESS_KEY}), encoding="utf-8")

    async def scenario() -> str:
        service = FakeService()
        server = StatusWebSocketServer(
            service, ApiSchemaValidator(), command_handler=service, access_key=ACCESS_KEY, port=0
        )
        await server.start()
        assert "ws://127.0.0.1:8400/ws" in program
        process = await asyncio.create_subprocess_exec(
            *(sys.executable, "-u", "-c"),
            program.replace("ws://127.0.0.1:8400/ws", websocket_url(server)),
            env={**os.environ, "HOME": str(tmp_path)},
            stdout=asyncio.subprocess.PIPE,
        )
        assert process.stdout is not None
        try:
            async with asyncio.timeout(20):
                return (await process.stdout.readline()).decode()
        finally:
            process.kill()
            await process.wait()
            await server.close()

    assert asyncio.run(scenario()).startswith("idle {'x': ")


@pytest.fixture(autouse=True)
def _keep_the_module_search_path() -> Iterator[None]:
    """Das Werkzeug ergänzt beim Laden seinen eigenen Pfad."""
    before = list(sys.path)
    yield
    sys.path[:] = before


def _builder() -> ModuleType:
    specification = importlib.util.spec_from_file_location(
        "build_wiki", ROOT / "tools/build_wiki.py"
    )
    assert specification is not None and specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module
