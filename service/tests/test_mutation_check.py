"""Die Mutationsprüfung zählt nur, was ein Test wirklich bemerkt hat (B-60)."""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from types import ModuleType

import pytest


@pytest.fixture
def tool(repository_root: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Lade das Werkzeug aus ``tools/``, das nicht zum Service-Paket gehört."""
    path = repository_root / "tools" / "mutation_check.py"
    spec = importlib.util.spec_from_file_location("mutation_check", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "mutation_check", module)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("tests", "expected"),
    [
        ("def test_a(): pass\n", None),
        ("def test_a(): pass\ndef test_b(): assert False\n", "test_b"),
        (
            "import pytest\n@pytest.fixture\ndef machine(): raise OSError\n"
            "def test_c(machine): pass\n",
            "test_c",
        ),
    ],
    ids=["green", "failed", "failed in a fixture"],
)
def test_names_the_test_that_noticed_the_fault(
    tool: ModuleType, tmp_path: Path, tests: str, expected: str | None
) -> None:
    """Geprüft wird an echten Ausgaben der installierten pytest-Version."""
    assert tool.first_red_test(*_pytest(tmp_path, tests)) == expected


@pytest.mark.parametrize("tests", ["def test_a(:\n", "import does_not_exist\n"])
def test_code_that_cannot_be_loaded_is_no_proof(
    tool: ModuleType, tmp_path: Path, tests: str
) -> None:
    """Sonst gälte ein Tippfehler in der Liste als bemerkter Fehler."""
    with pytest.raises(tool.UnusableMutationError):
        tool.first_red_test(*_pytest(tmp_path, tests))


def _can_run(path: str, source: str) -> bool:
    if path.endswith(".sh"):
        return subprocess.run(["bash", "-n"], input=source.encode(), check=False).returncode == 0
    if path.endswith(".py"):
        with suppress(SyntaxError):
            return bool(ast.parse(source).body)
        return False
    return True


def test_every_entry_still_fits_the_source(tool: ModuleType, repository_root: Path) -> None:
    """Sonst fiele erst nach zwanzig Minuten auf, dass ein Umbau einen Eintrag verwaist hat."""
    useless = []
    for entry in (*tool.FAULTS, *tool.CORRECTIONS):
        source = (repository_root / entry.path).read_text(encoding="utf-8")
        if not _can_run(entry.path, source.replace(entry.old, entry.new)):
            useless.append(f"{entry.name}: nicht lauffähig")
        if source.count(entry.old) != entry.occurrences:
            useless.append(f"{entry.name}: verwaist")
    assert useless == []


def test_every_file_in_the_list_has_tests_of_its_own(
    tool: ModuleType, repository_root: Path
) -> None:
    """Sonst sucht jeder seiner Fehler in allen Tests nach dem, der ihn bemerkt. Bei einer Datei mit
    144 Einträgen lief der Auftrag auf GitHub so in seine Zeitgrenze."""
    directory = repository_root / "service" / "tests"
    entries = {entry.file: entry for entry in (*tool.FAULTS, *tool.CORRECTIONS)}
    lost = {
        name for name, entry in entries.items() if not tool._tests_in_order(directory, entry)[0]
    }
    assert lost == set()


def test_a_red_test_without_any_fault_says_why(
    tool: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Sonst steht in der CI nur sein Name, und niemand sieht, woran es lag."""
    (tmp_path / "service").mkdir()
    file = tmp_path / "service" / "test_red.py"
    file.write_text("def test_a():\n    assert 1 == 2\n", encoding="ascii")
    for says_why in (False, True):
        assert tool._first_red_test_in([file], tmp_path, says_why=says_why) == "test_a"
        assert ("assert 1 == 2" in capsys.readouterr().err) is says_why


def test_tests_that_never_end_are_no_proof(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In der CI hinge sonst der ganze Auftrag, ohne einen einzigen Test zu nennen."""
    monkeypatch.setattr(tool, "TEST_TIMEOUT_SECONDS", 0.05)

    with pytest.raises(tool.UnusableMutationError, match="kein Ende"):
        tool.first_failing_test(None)


def test_the_true_reason_is_named_when_nothing_can_be_checked(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Eine Sekunde zu langsam hieß „lassen sich nicht laden". So sucht jeder am falschen Ort."""
    monkeypatch.setattr(tool, "TEST_TIMEOUT_SECONDS", 0.05)

    assert tool.main(["--only", "Stopps einer Verbindung"]) != 0
    assert "kein Ende" in "".join(capsys.readouterr())


def test_a_selection_without_a_match_is_an_error(tool: ModuleType) -> None:
    """„0 von 0“ darf nicht wie ein bestandener Lauf aussehen."""
    with pytest.raises(SystemExit) as raised:
        tool.main(["--only", "gibt es nicht"])

    assert raised.value.code == 2


def test_the_parts_of_the_list_leave_nothing_out(tool: ModuleType) -> None:
    """In der CI prüft jeder Rechner nur einen Teil. Zu dritt müssen sie alles prüfen."""
    changes = list(range(260))

    parts = [changes[tool.share(f"{number}/3")] for number in (1, 2, 3)]

    assert sorted(change for part in parts for change in part) == changes


@pytest.mark.parametrize("part", ["0/3", "4/3", "2", "2/0", "eins/3"])
def test_a_part_that_does_not_exist_is_an_error(tool: ModuleType, part: str) -> None:
    with pytest.raises(SystemExit) as raised:
        tool.main(["--part", part])

    assert raised.value.code == 2


def _pytest(directory: Path, tests: str) -> tuple[int, str]:
    (directory / "test_sample.py").write_text(tests, encoding="utf-8")
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"]
    result = subprocess.run(
        [*command, str(directory)], cwd=directory, capture_output=True, text=True, check=False
    )
    return result.returncode, result.stdout
