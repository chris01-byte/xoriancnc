"""Nur für die Prüfung: umgeht VB-01 und VB-02, ohne das Repository zu ändern."""

import time

import linuxcnc

import core.simulator as simulator


def _wait_until_ready(self):
    deadline = time.monotonic() + self._startup_timeout_seconds
    time.sleep(1.0)
    while time.monotonic() < deadline:
        try:
            stat = linuxcnc.stat()
            stat.poll()
            ready = stat.task_state >= 1 and stat.g5x_index >= 1
        except Exception:
            ready = False
        if ready:
            self._stat = stat
            self._command = linuxcnc.command()
            self._error_channel = linuxcnc.error_channel()
            return
        time.sleep(0.3)
    raise simulator.SimulatorStartupError("LinuxCNC wurde nicht bereit.")


_original_render_ini = simulator._render_ini


def _render_ini(profile, **options):
    text = _original_render_ini(profile, **options)
    return text.replace("[EMCIO]\n", "[EMCIO]\nEMCIO = io\nCYCLE_TIME = 0.100\n")


simulator.SimulatorRuntime._wait_until_ready = _wait_until_ready
simulator._render_ini = _render_ini
