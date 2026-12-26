"""Gemeinsame Fehler der LinuxCNC-Anbindung."""

from __future__ import annotations

from core.state_machine import RejectionReason


class SimulatorRuntimeError(RuntimeError):
    """Basisfehler der Anbindung an LinuxCNC."""

    reason = "internal_error"
    """Vertraglicher Grund, falls der Fehler bis in eine HTTP-Antwort gelangt."""


class SimulatorUnavailableError(SimulatorRuntimeError):
    """LinuxCNC ist in der aktiven Umgebung nicht verfügbar."""


class SimulatorStartupError(SimulatorRuntimeError):
    """Der gestartete LinuxCNC-Simulator wurde nicht betriebsbereit."""


class CommandRejectedError(Exception):
    """Ein Kommando ist abgelehnt. Trägt Grund und, falls bekannt, eine genauere Meldung."""

    def __init__(self, reason: RejectionReason, message: str | None = None) -> None:
        super().__init__(reason)
        self.reason: RejectionReason = reason
        self.message = message
