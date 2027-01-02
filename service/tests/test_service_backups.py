"""Zurückspielen, solange der Service läuft: nur mit ausgeschalteter Maschine (ADR-0033)."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

import pytest

from config.profile import MachineProfile, load_profile
from core.backup import BackupError, finish_restore
from core.machine_data import folder_of
from core.profile_manager import ProfileStore
from core.state_machine import RejectionReason
from xoriand.backups import ServiceBackups


class FakeSupervisor:
    """Die Aufsicht über eine Maschine, die an oder aus ist."""

    def __init__(self, profile: MachineProfile) -> None:
        self.profile = profile
        self.is_on = False
        self.switches_on_at_the_last_moment = False
        self.takes_orders = True

    def refusal(self) -> tuple[RejectionReason, str] | None:
        """Sage, warum die Steuerung nicht enden darf."""
        return ("wrong_mode", "Die Maschine ist eingeschaltet.") if self.is_on else None

    def may_end_now(self) -> bool:
        """Nimm nichts mehr an, wenn sie aus ist."""
        self.takes_orders = self.switches_on_at_the_last_moment
        return not self.switches_on_at_the_last_moment

    def goes_on(self) -> None:
        """Nimm doch wieder Kommandos an."""
        self.takes_orders = True


class Place:
    """Der Service mit seinen Daten und einer Sicherung davon."""

    def __init__(self, root: Path, profile: MachineProfile) -> None:
        self.root = root
        for area in ("machines", "profiles", "programs", "log"):
            (root / area).mkdir(parents=True)
        folder_of(profile.identity, root).mkdir(parents=True)
        self.program = root / "programs" / "part.ngc"
        self.program.write_text("M2\n", encoding="utf-8")
        self.supervisor = FakeSupervisor(profile)
        self.starts: list[str] = []
        self.backups = ServiceBackups(
            root,
            "0.15.0-a1b2c3d4",
            self.supervisor,
            ProfileStore(root / "profiles"),
            lambda: self.starts.append("noch einmal"),
        )
        content = io.BytesIO()
        self.backups.write(content)
        self.content = content.getvalue()
        self.program.write_text("M30\n", encoding="utf-8")

    def check(self) -> str:
        """Prüfe die Sicherung und nenne den Plan."""
        return self.backups.check(io.BytesIO(self.content)).plan_id

    def restore(self, plan_id: str) -> str:
        """Führe ihn aus."""
        return asyncio.run(self.backups.restore(plan_id))


@pytest.fixture
def place(tmp_path: Path, repository_root: Path) -> Place:
    return Place(tmp_path / "data", load_profile(repository_root / "profiles" / "sim.toml"))


def test_with_the_machine_off_the_next_start_has_the_old_data(place: Place) -> None:
    kept = place.restore(place.check())

    assert place.starts == ["noch einmal"]
    assert not place.supervisor.takes_orders, "Bis zum Neustart schaltet sie niemand mehr ein."
    assert place.program.read_text("utf-8") == "M30\n", "Getauscht wird erst beim Start."
    assert finish_restore(place.root) is not None
    assert place.program.read_text("utf-8") == "M2\n"
    assert (place.root / "backups" / kept).is_file()


@pytest.mark.parametrize("when", ["is_on", "switches_on_at_the_last_moment"])
def test_with_the_machine_on_nothing_is_restored(place: Place, when: str) -> None:
    """# SAFETY: Mit dem Service endet die Bewegung, und danach gälten andere Grenzen."""
    plan = place.check()
    setattr(place.supervisor, when, True)

    with pytest.raises(BackupError) as refused:
        place.restore(plan)

    assert refused.value.reason == "wrong_mode"
    assert place.starts == []
    assert place.supervisor.takes_orders
    assert finish_restore(place.root) is None
    assert place.program.read_text("utf-8") == "M30\n"


def test_after_a_refusal_the_machine_works_on(place: Place) -> None:
    """# SAFETY: Sonst ginge sie bis zum nächsten Neustart nicht mehr an."""
    place.check()

    with pytest.raises(BackupError) as refused:
        place.restore("ein anderer Plan")

    assert refused.value.reason == "check_outdated"
    assert place.starts == []
    assert place.supervisor.takes_orders
