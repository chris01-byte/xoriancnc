"""Gemeinsame Fehler der LinuxCNC-Anbindung."""

from __future__ import annotations

import errno

from core.state_machine import RejectionReason


class SimulatorRuntimeError(RuntimeError):
    """Basisfehler der Anbindung an LinuxCNC."""

    reason = "internal_error"
    """Vertraglicher Grund, falls der Fehler bis in eine HTTP-Antwort gelangt."""


class SimulatorUnavailableError(SimulatorRuntimeError):
    """LinuxCNC ist in der aktiven Umgebung nicht verfügbar."""


class SimulatorStartupError(SimulatorRuntimeError):
    """Der gestartete LinuxCNC-Simulator wurde nicht betriebsbereit."""


def plain_reason(error: OSError, place: str = "Die Festplatte") -> str:
    """Sage in einem deutschen Satz, was einer Datei fehlt. ``place`` ist, wo sie liegt."""
    sentences = {
        errno.ENOSPC: f"{place} ist voll.",
        errno.EDQUOT: f"{place} ist voll.",
        errno.EROFS: f"{place} lässt sich nur lesen.",
        errno.EIO: f"{place} meldet einen Fehler.",
        errno.EACCES: "Die Rechte reichen dafür nicht.",
        errno.EPERM: "Die Rechte reichen dafür nicht.",
        errno.ENOENT: "Es gibt sie nicht.",
    }
    return sentences.get(error.errno or 0, f"{error.strerror or error}.")


class CommandRejectedError(Exception):
    """Ein Kommando ist abgelehnt. Trägt Grund und, falls bekannt, eine genauere Meldung."""

    def __init__(
        self, reason: RejectionReason, message: str | None = None, *, begun: bool = False
    ) -> None:
        super().__init__(reason)
        self.reason: RejectionReason = reason
        self.message = message
        self.begun = begun
        """Der Maschinenprozess war schon dabei. Vielleicht hat es doch etwas bewirkt."""
