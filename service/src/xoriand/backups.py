"""Was der Service und sein Werkzeug mit Sicherungen tun (ADR-0033)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import IO, Final, Protocol

from config.profile import MachineProfile, ProfileValidationError, load_profile
from core.backup import (
    BackupError,
    Change,
    Origin,
    Proofs,
    Restoration,
    backup_name,
    decide,
    unpack,
    write_backup,
)
from core.machine_data import folder_of
from core.profile_manager import ProfileStore, ProfileStoreError
from core.state_machine import RejectionReason


class Supervisor(Protocol):
    """Was es dafür von der Aufsicht über die Steuerung braucht."""

    @property
    def profile(self) -> MachineProfile:
        """Das Profil, das gerade gilt."""

    def refusal(self) -> tuple[RejectionReason, str] | None:
        """Warum die Steuerung gerade nicht enden darf."""

    def may_end_now(self) -> bool:
        """Nimm nichts mehr an, wenn die Maschine aus ist."""

    def goes_on(self) -> None:
        """Nimm doch wieder Kommandos an."""


class ServiceBackups:
    """Sicherungen, solange der Service läuft."""

    def __init__(
        self,
        root: Path,
        release: str,
        supervisor: Supervisor,
        profiles: ProfileStore,
        start_again: Callable[[], None],
    ) -> None:
        """``start_again`` beendet den Service geordnet und startet ihn neu."""
        self._root, self._release = root, release
        self._supervisor, self._profiles = supervisor, profiles
        self._start_again = start_again

    def write(self, target: IO[bytes]) -> str:
        """Schreibe eine Sicherung und nenne ihren Namen."""
        origin = self._origin
        write_backup(self._root, target, origin)
        return backup_name(origin.machine)

    def check(self, source: IO[bytes]) -> Restoration:
        """Prüfe eine und sage, was sich ändern würde."""
        folder = folder_of(self._supervisor.profile.identity, self._root)
        return unpack(source, self._root, self._profiles.remembered_name(), folder.name)

    async def restore(self, plan_id: str) -> str:
        """Beschließe das Zurückspielen und starte den Service neu. Erst dabei ändert sich etwas.

        SAFETY: The old data may belong to another profile, with other limits and other steps per
        millimetre. So only with the machine off, and nobody can switch it on from here to the end.
        """
        refusal = self._supervisor.refusal()
        if refusal is not None:
            raise BackupError(refusal[1], refusal[0])
        if not self._supervisor.may_end_now():
            raise BackupError("Die Maschine ist nicht mehr ausgeschaltet.", "wrong_mode")
        try:
            kept = await asyncio.to_thread(decide, self._root, self._origin, plan_id)
        except BaseException:
            self._supervisor.goes_on()
            raise
        self._start_again()
        return kept.name

    @property
    def _origin(self) -> Origin:
        name = self._supervisor.profile.identity.name
        return Origin(self._release, name, self._profiles.remembered_name())


def stored_origin(profiles: ProfileStore, release: str) -> tuple[Origin, str | None]:
    """Nenne, was zuletzt galt, ohne dass der Service läuft, und den Ordner dieser Maschine."""
    name = profiles.remembered_name()
    machine = profiles.machine_in_force
    if machine is None and name is not None:
        try:
            machine = load_profile(profiles.path_for(name)).identity
        except (ProfileStoreError, ProfileValidationError, OSError):
            machine = None  # Auch eine kaputte Installation lässt sich sichern.
    if machine is None:
        return Origin(release, "", name), None
    return Origin(release, machine.name, name), folder_of(machine, profiles.root.parent).name


_AREAS: Final = {
    "profiles": "Profile",
    "zero_points": "Nullpunkte",
    "tools": "Werkzeuge",
    "programs": "Programme",
}
_PROOFS: Final[dict[Proofs, str]] = {
    "kept": "Die Nachweise der Inbetriebnahme bleiben, wie sie heute sind.",
    "taken_over": "Die Nachweise der Inbetriebnahme kommen aus der Sicherung.",
    "missing": "Die Sicherung stammt von einer anderen Maschine. Sie ist neu in Betrieb zu nehmen.",
}


def told(restoration: Restoration) -> list[str]:
    """Sage in Worten, was sich beim Zurückspielen ändert."""
    at = datetime.fromisoformat(restoration.created_at).astimezone()
    lines = [
        f"Sicherung der Maschine „{restoration.machine}“ vom {at:%d.%m.%Y, %H:%M} Uhr, geschrieben "
        f"von Version {restoration.release}."
    ]
    if restoration.active_before != restoration.active_after:
        lines.append(
            f"Statt des Profils „{restoration.active_before}“ gilt danach "
            f"„{restoration.active_after}“."
        )
    lines += [_told_about(change) for change in restoration.changes]
    if not restoration.changes:
        lines.append("Profile, Nullpunkte, Werkzeuge und Programme sind schon genau so.")
    return [*lines, _PROOFS[restoration.proofs]]


def _told_about(change: Change) -> str:
    kinds = (("neu", change.new), ("anders", change.changed), ("danach weg", change.gone))
    parts = [f"{kind} {_listed(names)}" for kind, names in kinds if names]
    return f"{_AREAS[change.area]}: {'; '.join(parts)}."


def _listed(names: tuple[str, ...], most: int = 12) -> str:
    rest = len(names) - most
    return ", ".join(names[:most]) + (f" und {rest} weitere" if rest > 0 else "")
