"""Gemeinsame Fehler der LinuxCNC-Anbindung."""

from __future__ import annotations


class SimulatorRuntimeError(RuntimeError):
    """Basisfehler des LinuxCNC-Simulator-Laufzeitadapters."""


class SimulatorUnavailableError(SimulatorRuntimeError):
    """LinuxCNC ist in der aktiven Umgebung nicht verfügbar."""


class SimulatorStartupError(SimulatorRuntimeError):
    """Der gestartete LinuxCNC-Simulator wurde nicht betriebsbereit."""
