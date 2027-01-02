"""Der API-Vertrag hat genau eine Quelle: ``docs/api`` (B-58)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from api.schemas import ApiSchemaValidator


def test_package_contains_every_schema_unchanged(repository_root: Path) -> None:
    """Ein neues oder geändertes Schema kann beim Paket nicht vergessen werden."""
    contract = _schemas(repository_root / "docs" / "api")
    package = _schemas(repository_root / "service" / "src" / "api" / "contracts")

    assert contract, "docs/api enthält keine Schemata"
    assert package == contract


def test_service_uses_its_own_contract_in_any_working_directory(tmp_path: Path) -> None:
    """Ein fremder Ordner ``docs/api`` darf den Vertrag des Service nicht austauschen."""
    foreign = tmp_path / "docs" / "api"
    foreign.mkdir(parents=True)
    (foreign / "health.schema.json").write_text('{"not": {}}', encoding="utf-8")
    source = Path(sys.modules[ApiSchemaValidator.__module__].__file__ or "").parents[1]
    program = (
        "import sys; sys.path.insert(0, sys.argv[1]);"
        "from api.schemas import ApiSchemaValidator;"
        "link = {'service': 'connected', 'linuxcnc': 'connected',"
        " 'hostmot2': 'sim', 'modbus': 'sim'};"
        "ApiSchemaValidator().validate_health({'v': 1, 'service': 'ready', 'cause': None,"
        " 'linuxcnc': 'connected', 'link': link, 'activity': 'idle', 'spindle_turns': False,"
        " 'operators': 0, 'has_screen': False, 'release': '0.15.0'})"
    )

    result = subprocess.run(
        [sys.executable, "-c", program, str(source)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


def _schemas(directory: Path) -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in directory.glob("*.schema.json")}
