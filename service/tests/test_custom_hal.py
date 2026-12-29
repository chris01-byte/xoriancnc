"""Eigene HAL-Zeilen kommen nur aus einer Datei von root (ADR-0028, B-37)."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from config.profile import MachineProfile, load_profile
from core import simulator
from core.custom_hal import CUSTOM_HAL_FILE, read_custom_hal
from core.errors import SimulatorRuntimeError
from core.simulator import SimulatorRuntime
from tests import mesa_profiles

_LINES = ("# Bremse der Z-Achse", "net brake joint.2.amp-enable-out => hm2_7i95.0.gpio.023.out")


@pytest.fixture
def file(tmp_path: Path) -> Path:
    """Die Datei, wie sie root anlegt. Im Test ist man selbst root."""
    directory = tmp_path / "etc"
    directory.mkdir(mode=0o750)
    path = directory / "custom.hal"
    path.write_text("\n".join(_LINES) + "\n", encoding="utf-8")
    path.chmod(0o644)
    return path


def test_the_file_of_root_is_taken_as_it_is(file: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)

    assert Path("/etc/xoriancnc/custom.hal") == CUSTOM_HAL_FILE
    assert read_custom_hal(file, owner=os.getuid()) == _LINES
    assert "Eigene HAL-Zeilen" in caplog.text


def test_without_the_file_there_is_nothing_to_add(tmp_path: Path) -> None:
    assert read_custom_hal(tmp_path / "custom.hal") == ()


@pytest.mark.parametrize("target", ["file", "directory"])
@pytest.mark.parametrize("mode", [0o664, 0o646])
def test_what_others_can_change_stops_the_start(file: Path, target: str, mode: int) -> None:
    """# SAFETY: Wer nur den Ordner ändern darf, legt eine andere Datei an ihre Stelle."""
    (file if target == "file" else file.parent).chmod(mode | 0o700)

    with pytest.raises(SimulatorRuntimeError, match="müssen root gehören"):
        read_custom_hal(file, owner=os.getuid())


def test_a_file_of_somebody_else_stops_the_start(file: Path) -> None:
    """# SAFETY: Auch der Service selbst darf sie nicht besitzen. Er könnte sie sonst ändern."""
    with pytest.raises(SimulatorRuntimeError, match="müssen root gehören"):
        read_custom_hal(file, owner=os.getuid() + 1)


def test_an_unreadable_file_stops_the_start(tmp_path: Path) -> None:
    """Zeilen stillschweigend wegzulassen wäre gefährlich, vielleicht lösen sie eine Bremse."""
    (tmp_path / "custom.hal").mkdir()

    with pytest.raises(SimulatorRuntimeError, match="lässt sich nicht lesen"):
        read_custom_hal(tmp_path / "custom.hal", owner=os.getuid())


@pytest.mark.parametrize("leads_somewhere", [True, False])
def test_a_link_in_its_place_stops_the_start(file: Path, leads_somewhere: bool) -> None:
    """# SAFETY: Führte er ins Leere, fehlten die Zeilen sonst ohne ein Wort. Und wer den Ordner
    des Ziels ändern darf, legt dort eine andere Datei hin."""
    link = file.parent / "link.hal"
    link.symlink_to(file if leads_somewhere else file.parent / "missing.hal")

    with pytest.raises(SimulatorRuntimeError, match="ist nur ein Verweis"):
        read_custom_hal(link, owner=os.getuid())


def test_only_a_line_break_ends_a_line(file: Path) -> None:
    """LinuxCNC trennt auch nur dort. Der Rest eines Kommentars darf kein Befehl werden."""
    file.write_text("# erst\u2028net a b\x0bnet c d\x85net e f\r\nnet g h\n", encoding="utf-8")
    lines = read_custom_hal(file, owner=os.getuid())
    assert lines == ("# erst\u2028net a b\x0bnet c d\x85net e f", "net g h")

    file.write_text("", encoding="utf-8")
    assert read_custom_hal(file, owner=os.getuid()) == ()


def test_a_file_that_is_no_text_is_named(file: Path) -> None:
    file.write_bytes("# Bremse öffnen".encode("latin-1"))

    with pytest.raises(SimulatorRuntimeError, match=r"custom\.hal lässt sich nicht lesen"):
        read_custom_hal(file, owner=os.getuid())


def test_only_a_machine_with_a_card_gets_the_own_lines(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Im Simulator gibt es die Pins der Karte nicht, LinuxCNC bräche dort ab."""
    monkeypatch.setattr(simulator, "read_custom_hal", lambda: _LINES)

    def own_lines(profile: MachineProfile) -> list[str]:
        directory = SimulatorRuntime(profile, tmp_path / "run").generate().runtime_directory
        file = directory / "custom.hal"
        return file.read_text(encoding="utf-8").splitlines() if file.exists() else []

    assert own_lines(mesa_profiles.load(tmp_path)) == list(_LINES)
    assert own_lines(load_profile(repository_root / "profiles/sim.toml")) == []
