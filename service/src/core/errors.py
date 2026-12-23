"""Gemeinsame Fehler der LinuxCNC-Anbindung."""

from __future__ import annotations


class SimulatorRuntimeError(RuntimeError):
    """Basisfehler der Anbindung an LinuxCNC."""

    reason = "internal_error"
    """Vertraglicher Grund, falls der Fehler bis in eine HTTP-Antwort gelangt."""


class SimulatorUnavailableError(SimulatorRuntimeError):
    """LinuxCNC ist in der aktiven Umgebung nicht verfügbar."""


class SimulatorStartupError(SimulatorRuntimeError):
    """Der gestartete LinuxCNC-Simulator wurde nicht betriebsbereit."""
