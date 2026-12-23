"""Baue absichtlich Fehler in Kopien des Service ein: Bemerken die Tests sie?

Grüne Tests beweisen nur etwas, wenn sie bei einem Fehler rot werden. Dieses
Werkzeug ändert je Durchlauf genau eine Stelle in einer Kopie und führt dort die
Tests ohne LinuxCNC aus. Das Repository selbst bleibt unverändert.

Drei Dinge gelten als Fehler (Exit-Code 1):

* Ein Fehler bleibt unbemerkt, der nicht als bekannte Lücke eingetragen ist.
* Eine bekannte Lücke ist geschlossen. Dann gehört ihr ``gap`` entfernt.
* Eine Änderung ist unbrauchbar: Die Stelle gibt es nicht mehr, oder der
  geänderte Code lässt sich gar nicht laden. Wer Code ersetzt, passt die Liste an.

Zusätzlich dürfen richtige Korrekturen (``CORRECTIONS``) nicht an Tests
scheitern, die nur das heutige falsche Verhalten festschreiben.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
COPIED = ("service", "docs/api", "docs/service", "profiles", "deploy")
# Prüfen nur Werkzeuge und Skripte, nicht den Service, und kosten je Durchlauf mehrere Sekunden.
UNRELATED = ("test_deploy_scripts.py", "test_integration_guard.py", "test_mutation_check.py")
# Starten Prozesse und warten auf sie. Sie laufen zuletzt, meist ist der Fehler dann schon bemerkt.
WAITING = ("test_control.py", "test_runtime_supervisor.py")
TEST_TIMEOUT_SECONDS = 90

COMMANDS = "core/commands.py"
SIMULATOR = "core/simulator.py"
CONFIGURATION = "core/configuration.py"
PROBE = "core/probe.py"
STATE_MACHINE = "core/state_machine.py"
STATUS_STREAM = "api/status_stream.py"
ACCESS = "api/access.py"
PROFILE = "config/profile.py"
PROCESS = "core/machine/process.py"
RELEASE_CHAIN = "core/machine/release_chain.py"
CONTROL = "core/machine/control.py"
APP = "xoriand/app.py"
PROFILE_MANAGER = "core/profile_manager.py"
OPERATION_LOG = "core/operation_log.py"


@dataclass(frozen=True)
class Mutation:
    """Eine einzelne Änderung am Quelltext unter ``service/src``."""

    name: str
    file: str
    old: str
    new: str
    occurrences: int = 1
    gap: str | None = None
    """Arbeitspaket, das eine bekannte Testlücke schließt oder den Code ersetzt."""


FAULTS: tuple[Mutation, ...] = (
    Mutation(
        "Probelauf ist nicht mehr gesperrt",
        STATE_MACHINE,
        '= ("dry_run", "probe")\n',
        '= ("probe",)\n',
    ),
    Mutation(
        "Antasten ist nicht mehr gesperrt",
        STATE_MACHINE,
        '= ("dry_run", "probe")\n',
        '= ("dry_run",)\n',
    ),
    Mutation(
        "Ausschalten sendet kein disable",
        COMMANDS,
        "            self._control.disable()\n",
        "            pass\n",
    ),
    Mutation(
        "Totmann-Zeitablauf stoppt nicht",
        COMMANDS,
        "        await self._stop_axes((axis,), cancel_timeout=False, suppress_errors=True)\n",
        "        pass\n",
    ),
    Mutation(
        "Verbindungsverlust stoppt Jog nicht",
        COMMANDS,
        "        await self._stop_axes(owned_axes, suppress_errors=True)\n",
        "        pass\n",
    ),
    Mutation(
        "Ausschalten bricht Bewegungen nicht ab",
        PROCESS,
        "            self._command.abort()\n        # SAFETY: Brake first.",
        "            pass\n        # SAFETY: Brake first.",
    ),
    Mutation(
        "Ausschalten schneidet die Bremsrampe ab",
        PROCESS,
        "        yield from self._wait_at_most(self._stands_still, _BRAKE_BEFORE_OFF_SECONDS)\n",
        "        yield\n",
    ),
    Mutation(
        "Ausschalten wartet beliebig lange auf den Stillstand",
        PROCESS,
        "_BRAKE_BEFORE_OFF_SECONDS = 0.5\n",
        "_BRAKE_BEFORE_OFF_SECONDS = 1e9\n",
    ),
    Mutation(
        "Ignoriert LinuxCNC das Ausschalten, bleibt die Freigabe",
        PROCESS,
        "            raise ControlFailedError(fault)\n        self._respond(identifier, None)\n",
        "            raise _SequenceError(fault)\n        self._respond(identifier, None)\n",
    ),
    Mutation(
        "Ein früherer Not-Aus beendet das nächste Einschalten",
        PROCESS,
        "            self._estop_opened_at = None\n            return\n",
        "            return\n",
    ),
    Mutation(
        "Echos werden nie wieder auf null gezählt",
        PROCESS,
        "            self._last_echo, self._beats_without_echo = echo, 0\n",
        "            self._last_echo = echo\n",
    ),
    Mutation(
        "LinuxCNC fragt den Not-Aus zu selten ab",
        CONFIGURATION,
        'for it several times.",\n        "CYCLE_TIME = 0.010",\n',
        'for it several times.",\n        "CYCLE_TIME = 0.100",\n',
    ),
    Mutation(
        "Totes Startskript bleibt unbemerkt",
        CONTROL,
        "            if self._require_process().poll() is not None:\n",
        "            if False:\n",
    ),
    Mutation(
        "Fehler beim Bekanntgeben der Werkzeugtabelle verwaist LinuxCNC",
        APP,
        "            session.commands.announce_tool_table()\n        except Exception:\n",
        "            session.commands.announce_tool_table()\n        except ArithmeticError:\n",
    ),
    Mutation(
        "Ausschalten hängt davon ab, dass der Status lesbar ist",
        COMMANDS,
        "        if action in STOPPING_ACTIONS:\n",
        "        if self._control.read_state() and action in STOPPING_ACTIONS:\n",
    ),
    Mutation(
        "Ausschalten wartet auf den Antastzyklus",
        COMMANDS,
        "            self._control.disable()\n            self._forget_run()\n",
        (
            "            await self._abort_probe(suppress_errors=True)\n"
            "            self._control.disable()\n"
            "            self._forget_run()\n"
        ),
    ),
    Mutation(
        "Ausschalten ersetzt ein laufendes Einschalten nicht",
        PROCESS,
        "            self._sequence = self._disable(identifier)\n",
        "            self._sequence = self._sequence or self._disable(identifier)\n",
    ),
    Mutation(
        "Ausschalten gilt als erledigt, bevor es geschehen ist",
        PROCESS,
        "        if self._stat.task_state == self._linuxcnc.STATE_ON:\n            fault =",
        "        if False:\n            fault =",
    ),
    Mutation(
        "Ausschalten verfällt nach einem Hänger",
        PROCESS,
        '        elif name == "disable":\n',
        '        elif name == "disable" and age < COMMAND_EXPIRES_AFTER_SECONDS:\n',
    ),
    Mutation(
        "Abbruch und Ausschalten in einem Takt",
        PROCESS,
        "        yield from self._wait_at_most(self._stands_still, _BRAKE_BEFORE_OFF_SECONDS)\n",
        "",
    ),
    Mutation(
        "Ausfall und Ausschalten vergessen Programm und Jogs nicht",
        COMMANDS,
        "        self._program_run = None\n        self._pending_tool_change = None\n"
        "        self._acknowledged_tool_change_number = None\n        for active_jog",
        "        for active_jog",
    ),
    Mutation(
        "Nicht bemerkter Not-Aus bleibt unbemerkt",
        PROCESS,
        "        if now - self._estop_opened_at > _ESTOP_LIMIT_SECONDS:\n",
        "        if False:\n",
    ),
    Mutation(
        "Kurz geöffneter Not-Aus zählt nicht",
        PROCESS,
        (
            "        if self._estop_opened_at is None:\n"
            "            if not self._chain.estop_chain_closed:\n"
        ),
        (
            "        if self._estop_opened_at is None or self._chain.estop_chain_closed:\n"
            "            self._estop_opened_at = None\n"
            "            if not self._chain.estop_chain_closed:\n"
        ),
    ),
    Mutation(
        "Stehender Echtzeitteil bleibt unbemerkt",
        PROCESS,
        "        elif self._beats_without_echo > _BEATS_WITHOUT_ECHO:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Abgebrochener Ablauf bleibt ohne Meldung",
        PROCESS,
        (
            '            self._event("sequence_failed", '
            'f"LinuxCNC hat ein Kommando nicht angenommen: {error}")\n'
        ),
        "",
    ),
    Mutation(
        "Jogs bremst die Freigabekette nicht",
        RELEASE_CHAIN,
        '("motion.feed-inhibit", "motion.jog-stop")',
        '("motion.feed-inhibit",)',
    ),
    Mutation(
        "Verlorenes Kommando gilt als angenommen",
        SIMULATOR,
        "    if time.monotonic() - started > _COMMAND_LOST_AFTER_SECONDS:\n",
        "    if False:\n",
    ),
    Mutation(
        "Nach dem Ende gilt der alte Status weiter",
        SIMULATOR,
        (
            "        self._stat = None\n"
            "        self._command = None\n"
            "        self._error_channel = None\n"
            "        self._interface = None\n"
        ),
        "",
    ),
    Mutation(
        "Ende während des Starts verklemmt den Service",
        SIMULATOR,
        "            if self._stopped:\n                self._control.stop()",
        "            if self._stopped:\n                pass",
    ),
    Mutation(
        "halcmd wird mitten in der Arbeit getötet",
        SIMULATOR,
        "            process.terminate()\n",
        "            process.kill()\n",
    ),
    Mutation(
        "Jog: Geschwindigkeitsgrenze entfällt",
        COMMANDS,
        "    if velocity_mm_min > axis_profile.max_velocity_mm_min:\n",
        "    if False:\n",
    ),
    Mutation(
        "Schritt-Jog: Verfahrgrenze entfällt",
        COMMANDS,
        "    if not axis_profile.travel_min_mm <= target <= axis_profile.travel_max_mm:\n",
        "    if False:\n",
    ),
    Mutation(
        "Dauer-Jog: Endlage nicht geprüft",
        COMMANDS,
        '    if direction == "plus" and position >= axis_profile.travel_max_mm:\n',
        "    if False:\n",
    ),
    Mutation(
        "Werkzeugwechsel: beliebige Ereignis-ID quittiert",
        COMMANDS,
        "if pending is None or pending.event_id != event_id:",
        "if pending is None:",
    ),
    Mutation(
        "Beenden des Dienstes bricht Programm nicht ab",
        COMMANDS,
        (
            "            self._control.program_stop()\n"
            "        self._program_run = None\n"
            "        self._pending_tool_change = None\n"
            "        await self._abort_probe"
        ),
        (
            "            pass\n"
            "        self._program_run = None\n"
            "        self._pending_tool_change = None\n"
            "        await self._abort_probe"
        ),
    ),
    Mutation(
        "Während Antasten sind andere Kommandos erlaubt",
        COMMANDS,
        "        if self._active_probe is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Fremder Client übernimmt laufenden Jog",
        COMMANDS,
        "            if active_jog is not None and active_jog.owner != client_id:\n",
        "            if False:\n",
    ),
    Mutation(
        "Laufende Programmdatei darf ersetzt werden",
        COMMANDS,
        '        if state.program_state in {"running", "paused", "tool_change"} or state.busy:\n',
        "        if False:\n",
    ),
    Mutation(
        "Antasten startet trotz aktivem Taster (Kommando)",
        COMMANDS,
        "            if control.probe_signal_active():\n",
        "            if False:\n",
    ),
    Mutation(
        "program.stop bricht Antasten nicht ab",
        COMMANDS,
        (
            "            self._acknowledged_tool_change_number = None\n"
            "            await self._abort_probe(suppress_errors=True)\n"
        ),
        "            self._acknowledged_tool_change_number = None\n",
    ),
    Mutation(
        "Stopp sendet kein abort an LinuxCNC",
        SIMULATOR,
        '        _call_command(command, "abort")\n',
        "        pass\n",
    ),
    Mutation(
        "Probelauf: Spindelsperre bleibt offen",
        SIMULATOR,
        "        self._set_dry_run_spindle_gate(enabled=not dry_run)\n",
        "        self._set_dry_run_spindle_gate(enabled=True)\n",
        gap="LP-3",
    ),
    Mutation(
        "Probelauf: Sperre nach Anhebung nicht geschlossen",
        SIMULATOR,
        "            self._set_dry_run_spindle_gate(enabled=False)\n",
        "",
        gap="LP-3",
    ),
    Mutation(
        "Abheben fährt INS Werkstück",
        SIMULATOR,
        (
            '        signed_distance = -distance_mm if direction == "plus" else distance_mm\n'
            "        # SAFETY: Retract"
        ),
        (
            '        signed_distance = distance_mm if direction == "plus" else -distance_mm\n'
            "        # SAFETY: Retract"
        ),
    ),
    Mutation(
        "Suchfahrt in Gegenrichtung",
        SIMULATOR,
        (
            '        signed_distance = distance_mm if direction == "plus" else -distance_mm\n'
            "        # SAFETY: Direction"
        ),
        (
            '        signed_distance = -distance_mm if direction == "plus" else distance_mm\n'
            "        # SAFETY: Direction"
        ),
        gap="LP-11",
    ),
    Mutation(
        "Referenzfahrt in Gegenrichtung",
        CONFIGURATION,
        'return -velocity if axis.homing.direction == "minus" else velocity',
        'return velocity if axis.homing.direction == "minus" else -velocity',
    ),
    Mutation(
        "Endschalter min/max vertauscht verdrahtet",
        CONFIGURATION,
        '{"min": "neg-lim-sw-in", "max": "pos-lim-sw-in"',
        '{"min": "pos-lim-sw-in", "max": "neg-lim-sw-in"',
    ),
    Mutation(
        "Eingangspolarität umgekehrt (auch Not-Aus)",
        CONFIGURATION,
        'suffix = "in-not" if signal_value.invert else "in"',
        'suffix = "in" if signal_value.invert else "in-not"',
    ),
    Mutation(
        "Softwaregrenzen der Gelenke weit offen",
        CONFIGURATION,
        (
            '                "OUTPUT_SCALE = 1",\n'
            '                f"MIN_LIMIT = {number_text(axis.travel_min_mm)}",\n'
            '                f"MAX_LIMIT = {number_text(axis.travel_max_mm)}",'
        ),
        (
            '                "OUTPUT_SCALE = 1",\n'
            '                "MIN_LIMIT = -99999",\n'
            '                "MAX_LIMIT = 99999",'
        ),
    ),
    Mutation(
        "Jog 60-mal zu schnell",
        SIMULATOR,
        "    velocity_mm_s = velocity_mm_min / 60.0\n",
        "    velocity_mm_s = velocity_mm_min\n",
    ),
    Mutation(
        "Ausschalten sendet kein STATE_OFF",
        PROCESS,
        (
            "            self._command.state(self._linuxcnc.STATE_OFF)\n"
            "        yield from self._wait_at_most("
            "lambda: self._stat.task_state != self._linuxcnc.STATE_ON, 1.0)\n"
        ),
        (
            "            pass\n"
            "        yield from self._wait_at_most("
            "lambda: self._stat.task_state != self._linuxcnc.STATE_ON, 1.0)\n"
        ),
    ),
    Mutation(
        "busy meldet immer Leerlauf",
        SIMULATOR,
        "    return interpreter_state in busy_states\n",
        "    return False\n",
    ),
    Mutation(
        "Not-Aus-Zustand wird als 'aus' angezeigt",
        SIMULATOR,
        '        return "estop"\n',
        '        return "off"\n',
    ),
    Mutation(
        "M6-Wartezustand nie erkannt",
        SIMULATOR,
        "        if not waiting or requested_tool <= 0:\n",
        "        if True:\n",
        gap="LP-6",
    ),
    Mutation(
        "Kante: Tastradius mit falschem Vorzeichen",
        PROBE,
        "            surface = contact_position + _direction_sign(direction) * radius\n",
        "            surface = contact_position - _direction_sign(direction) * radius\n",
    ),
    Mutation(
        "Ecke: Y-Radius mit falschem Vorzeichen",
        PROBE,
        '"y": y_contact + _direction_sign(y_direction) * radius',
        '"y": y_contact - _direction_sign(y_direction) * radius',
        occurrences=2,
    ),
    Mutation(
        "Abbruch des Antastens hebt nicht ab",
        PROBE,
        "        control.probe_retract(*retract, profile.retract_distance_mm)\n",
        "        pass\n",
    ),
    Mutation(
        "Endschalter im Antastzyklus ignoriert",
        PROBE,
        "    if control.probe_limit_active():\n",
        "    if False:\n",
        occurrences=4,
    ),
    Mutation(
        "Feinantasten entfällt (schneller Wert zählt)",
        PROBE,
        "    return fine\n",
        "    return fast\n",
    ),
    Mutation(
        "jog.start ohne Referenz erlaubt",
        STATE_MACHINE,
        (
            '    "jog.start": CommandRule(\n'
            "        requires_enabled=True,\n"
            "        requires_homed=True,"
        ),
        (
            '    "jog.start": CommandRule(\n'
            "        requires_enabled=True,\n"
            "        requires_homed=False,"
        ),
    ),
    Mutation(
        "probe.corner ohne Referenz erlaubt",
        STATE_MACHINE,
        (
            '    "probe.corner": CommandRule(\n'
            "        requires_enabled=True,\n"
            "        requires_homed=True,"
        ),
        (
            '    "probe.corner": CommandRule(\n'
            "        requires_enabled=True,\n"
            "        requires_homed=False,"
        ),
    ),
    Mutation(
        "probe.apply bei laufender Bewegung erlaubt",
        STATE_MACHINE,
        (
            '    "probe.apply": CommandRule(\n'
            "        requires_enabled=True,\n"
            "        requires_homed=True,\n"
            '        allowed_modes=frozenset({"manual", "mdi"}),\n'
            "        requires_idle=True,"
        ),
        (
            '    "probe.apply": CommandRule(\n'
            "        requires_enabled=True,\n"
            "        requires_homed=True,\n"
            '        allowed_modes=frozenset({"manual", "mdi"}),\n'
            "        requires_idle=False,"
        ),
    ),
    Mutation(
        "program.resume im Not-Aus/aus erlaubt",
        STATE_MACHINE,
        ('    "program.resume": CommandRule(\n        requires_enabled=True,'),
        ('    "program.resume": CommandRule(\n        requires_enabled=False,'),
    ),
    Mutation(
        "Beobachter darf bedienen",
        STATUS_STREAM,
        '                if session.role != "operator":\n',
        "                if False:\n",
    ),
    Mutation(
        "Verbindungsende wird dem Kern nicht gemeldet",
        STATUS_STREAM,
        "                await self._command_handler.client_disconnected(session.identifier)\n",
        "                pass\n",
    ),
    Mutation(
        "PIN-Bremse entfällt",
        ACCESS,
        "        await self._sleeper(min(0.25 * (2 ** (attempts - 1)), 4.0))\n",
        "",
    ),
    Mutation(
        "Verfahrweg min >= max wird akzeptiert",
        PROFILE,
        "        if axis.travel_min_mm >= axis.travel_max_mm:\n",
        "        if False:\n",
    ),
    Mutation(
        "doppelte Pinbelegung wird akzeptiert",
        PROFILE,
        ("    existing = assignments.setdefault(gpio, path)\n    if existing != path:\n"),
        ("    existing = assignments.setdefault(gpio, path)\n    if False:\n"),
    ),
    Mutation(
        "Lebenszeichen kommt vor dem Takt statt danach",
        PROCESS,
        "        try:\n            self._work()\n",
        "        self._beat()\n        try:\n            self._work()\n",
    ),
    Mutation(
        "Ende eines LinuxCNC-Prozesses bleibt unbemerkt",
        PROCESS,
        "        self._receive()\n        ended = self._watch.ended()\n",
        "        self._receive()\n        ended = ()\n",
    ),
    Mutation(
        "Hängender milltask bleibt unbemerkt",
        PROCESS,
        "        if self._called_at - now > _CALL_FAILED_AFTER_SECONDS:\n",
        "        if False:\n",
    ),
    Mutation(
        "Selbsttest der Freigabekette entfällt",
        PROCESS,
        "            self._prove_release_chain()\n",
        "",
    ),
    Mutation(
        "Selbsttest: Abschalten ohne Lebenszeichen wird nicht geprüft",
        PROCESS,
        '            "schaltet nicht ab ohne Lebenszeichen",\n        )\n',
        ('            "schaltet nicht ab ohne Lebenszeichen",\n        ) if False else None\n'),
    ),
    Mutation(
        "Verspätetes Kommando wird noch ausgeführt",
        PROCESS,
        "        elif age > COMMAND_EXPIRES_AFTER_SECONDS:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Verspäteter Takt wird sofort nachgeholt",
        PROCESS,
        "now + _MINIMUM_PAUSE_SECONDS)",
        "now)",
    ),
    Mutation(
        "Freigegebene Kette wird entschärft",
        PROCESS,
        "        if not self._chain.released:\n",
        "        if True:\n",
    ),
    Mutation(
        "Einschalten wartet nicht auf die Freigabekette",
        PROCESS,
        (
            "            yield from self._wait_for(\n"
            "                lambda: self._chain.released, 0.5, "
            '"Die Freigabekette gibt die Maschine nicht frei."\n'
            "            )\n"
        ),
        "            yield\n",
    ),
    Mutation(
        "Ende des Service bricht die Bewegung nicht ab",
        PROCESS,
        "            self._command.abort()\n        yield from",
        "            pass\n        yield from",
    ),
    Mutation(
        "Ende des Service schaltet nicht aus",
        PROCESS,
        (
            "            self._command.state(self._linuxcnc.STATE_OFF)\n"
            "        yield from self._wait_at_most("
            "lambda: self._stat.task_state != self._linuxcnc.STATE_ON, 0.5)\n"
        ),
        (
            "            pass\n"
            "        yield from self._wait_at_most("
            "lambda: self._stat.task_state != self._linuxcnc.STATE_ON, 0.5)\n"
        ),
    ),
    Mutation(
        "Ohne Service läuft der Maschinenprozess weiter, wenn das Abschalten scheitert",
        PROCESS,
        "        if self._stop_deadline is not None and self._clock() >= self._stop_deadline:\n",
        "        if False:\n",
    ),
    Mutation(
        "Freigabekette bremst zu spät",
        RELEASE_CHAIN,
        "BRAKE_AFTER_SECONDS = 0.15\n",
        "BRAKE_AFTER_SECONDS = 1.5\n",
    ),
    Mutation(
        "Freigabekette schaltet zu spät ab",
        RELEASE_CHAIN,
        "RELEASE_ENDS_AFTER_SECONDS = 0.3\n",
        "RELEASE_ENDS_AFTER_SECONDS = 3.0\n",
    ),
    Mutation(
        "Spindelausgang hängt nicht an der Freigabekette",
        RELEASE_CHAIN,
        "=> {RELEASE_PIN} xorian-spindle.in-00",
        "=> {RELEASE_PIN}",
    ),
    Mutation(
        "Schweigende Steuerung gilt weiter als bereit",
        CONTROL,
        "            if not answered and asked_at - self._last_message_at > SILENT",
        "            if False and asked_at - self._last_message_at > SILENT",
    ),
    Mutation(
        "Ein stockender Service hält die Steuerung für ausgefallen",
        CONTROL,
        "            if not answered and asked_at - self._last_message_at > SILENT",
        "            if time.monotonic() - self._last_message_at > SILENT",
    ),
    Mutation(
        "Endet die Aufsicht an einem Fehler, gilt die Steuerung weiter als bereit",
        CONTROL,
        (
            "                # SAFETY: Whatever went wrong above, nobody may take this control for "
            'ready.\n                self._state = "failed"\n'
        ),
        "",
    ),
    Mutation(
        "Eingefrorene Steuerung hinterlässt den Echtzeitteil",
        CONTROL,
        "        if self._machine_process is not None:\n            # Zuerst nur",
        "        if False:\n            # Zuerst nur",
    ),
    Mutation(
        "Ausfallmeldung des Maschinenprozesses wird ignoriert",
        CONTROL,
        '            if message["name"] == "control_failed":\n',
        "            if False:\n",
    ),
    Mutation(
        "Fremdes LinuxCNC wird beim Start beendet",
        CONTROL,
        "                if not (Path(ini).parent / MACHINE_PROCESS_LAUNCHER).is_file():\n",
        "                if False:\n",
    ),
    Mutation(
        "Socket ist für andere Benutzer erreichbar",
        CONTROL,
        'self._socket_directory = Path(tempfile.mkdtemp(prefix="xorian-"))\n',
        (
            'self._socket_directory = Path(tempfile.mkdtemp(prefix="xorian-"))\n'
            "        self._socket_directory.chmod(0o755)\n"
        ),
    ),
    Mutation(
        "Kommando gilt trotz ausgefallener Steuerung als angenommen",
        STATE_MACHINE,
        '    if control == "connected" or action in ACTIONS_WITHOUT_CONTROL:\n',
        "    if True:\n",
    ),
    Mutation(
        "Neustart unterbricht eine laufende Steuerung",
        STATE_MACHINE,
        '    if control == "failed":\n        return None\n',
        "    if True:\n        return None\n",
    ),
    Mutation(
        "Status einer toten Instanz gilt als aktuell",
        SIMULATOR,
        "        if not self._connected or interface is None or stat is None:\n",
        "        if interface is None or stat is None:\n",
    ),
    Mutation(
        "Kommando geht an ein ausgefallenes LinuxCNC",
        SIMULATOR,
        "        if not self._connected or interface is None or command is None:\n",
        "        if interface is None or command is None:\n",
    ),
    Mutation(
        "LinuxCNC startet, bevor der Port sicher ist",
        APP,
        "        await server.start()\n        supervisor.start()\n",
        "        supervisor.start()\n        await server.start()\n",
    ),
    Mutation(
        "Profil gilt schon vor dem Start als aktiv",
        APP,
        '        self._set_activation(name, "starting")\n',
        '        on_ready()\n        self._set_activation(name, "starting")\n',
    ),
    Mutation(
        "Profilwechsel bei eingeschalteter Maschine erlaubt",
        APP,
        '    if snapshot.get("machine_state") == "on":\n',
        "    if False:\n",
    ),
    Mutation(
        "Beenden wartet erst auf jeden Client",
        STATUS_STREAM,
        "        if self._command_handler is not None:\n            # SAFETY: Stopping the machine",
        (
            "        await asyncio.wait({farewell}, timeout=_FAREWELL_SECONDS)\n"
            "        if self._command_handler is not None:\n"
            "            # SAFETY: Stopping the machine"
        ),
    ),
    Mutation(
        "Beobachter dürfen das Protokoll lesen",
        STATUS_STREAM,
        (
            '        if self._request_role(request) != "operator":\n'
            "            return self._http_error(\n"
            '                "forbidden", "Diese Verbindung darf das Protokoll nicht lesen."'
        ),
        (
            "        if self._request_role(request) is None:\n"
            "            return self._http_error(\n"
            '                "forbidden", "Diese Verbindung darf das Protokoll nicht lesen."'
        ),
    ),
    Mutation(
        "Ein unmöglicher Eintrag beendet das Protokoll",
        OPERATION_LOG,
        "        except Exception as error:\n            # Ein Fehler hier beendete",
        "        except ArithmeticError as error:\n            # Ein Fehler hier beendete",
    ),
    Mutation(
        "Profil lässt sich während seiner Aktivierung ändern",
        PROFILE_MANAGER,
        "        if name == self._activator.activating:\n",
        "        if False:\n",
    ),
    Mutation(
        "Unlesbarer Status hält die Meldung der Freigabekette zurück",
        APP,
        (
            "        events = self._session.commands.drain_events()\n"
            "        try:\n"
            "            self._log_changes()\n"
        ),
        (
            "        self._log_changes()\n"
            "        events = self._session.commands.drain_events()\n"
            "        try:\n"
            "            pass\n"
        ),
    ),
    Mutation(
        "Health meldet bereit trotz ausgefallener Steuerung",
        STATUS_STREAM,
        '        is_ready = link["service"] == "connected" and link["linuxcnc"] == "connected"\n',
        "        is_ready = True\n",
    ),
)

CORRECTIONS: tuple[Mutation, ...] = (
    Mutation(
        "Werkzeuglänge mit richtigem Vorzeichen",
        PROBE,
        "    return reference_height_mm - contact_z_mm\n",
        "    return contact_z_mm - reference_height_mm\n",
    ),
    Mutation(
        "Anhebung als gültige G-Code-Zeile",
        SIMULATOR,
        'self.mdi_execute(f"G91 G0 Z{number_text(z_lift_mm)} G90 M5")',
        (
            'for line in ("M5", f"G91 G0 Z{number_text(z_lift_mm)}", "G90"):\n'
            "                self.mdi_execute(line)"
        ),
    ),
    Mutation(
        "hm2-Pinname in_not",
        CONFIGURATION,
        'suffix = "in-not" if',
        'suffix = "in_not" if',
    ),
)


class UnusableMutationError(RuntimeError):
    """Die Änderung passt nicht zum heutigen Quelltext oder ergibt keinen lauffähigen Code."""


def first_red_test(returncode: int, stdout: str) -> str | None:
    """Lies aus einem Lauf mit ``pytest -q -x``, welcher Test zuerst rot wurde."""
    if returncode == 0:
        return None
    match = re.search(r"^(?:FAILED|ERROR) \S+?::([^\s\[]+)", stdout, re.MULTILINE)
    if match is None:
        # Lässt sich schon eine Testdatei nicht laden, hat kein Test etwas bemerkt.
        raise UnusableMutationError("Tests lassen sich mit der Änderung nicht laden")
    return match.group(1)


def first_failing_test(mutation: Mutation | None) -> str | None:
    """Wende die Änderung in einer Kopie an und nenne den ersten roten Test.

    Ohne Änderung ist das der Gegenlauf: Er muss grün sein, sonst gälte jeder
    Fehler als bemerkt.
    """
    with tempfile.TemporaryDirectory(prefix="mutation-") as directory:
        copy = Path(directory)
        for name in COPIED:
            shutil.copytree(
                REPOSITORY / name,
                copy / name,
                ignore=shutil.ignore_patterns("__pycache__", ".*_cache", "build", "*.egg-info"),
            )
        if mutation is not None:
            _apply(mutation, copy / "service" / "src" / mutation.file)
        options = ("-q", "-x", "-m", "not linuxcnc", "-p", "no:cacheprovider")
        tests = _tests_in_order(copy / "service" / "tests", mutation)
        try:
            result = subprocess.run(
                [sys.executable, "-m", "pytest", *options, *tests],
                cwd=copy / "service",
                capture_output=True,
                text=True,
                timeout=TEST_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            message = f"Tests finden mit der Änderung in {TEST_TIMEOUT_SECONDS} s kein Ende"
            raise UnusableMutationError(message) from None
    return first_red_test(result.returncode, result.stdout)


def _tests_in_order(directory: Path, mutation: Mutation | None) -> list[str]:
    """Nenne alle Testdateien, zuerst die für die geänderte Datei, zuletzt die wartenden.

    Der Lauf endet beim ersten roten Test. Die Reihenfolge spart deshalb viel Zeit, am Ergebnis
    ändert sie nichts.
    """
    module = mutation.file.removesuffix(".py").replace("/", ".") if mutation else ""
    own_tests = f"test_{module.rpartition('.')[2]}.py"

    def later(path: Path) -> tuple[bool, bool, bool]:
        return (
            path.name != own_tests,
            module not in path.read_text("utf-8"),
            path.name in WAITING,
        )

    files = [path for path in sorted(directory.glob("test_*.py")) if path.name not in UNRELATED]
    return [str(path) for path in sorted(files, key=later)]


def _apply(mutation: Mutation, path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    found = text.count(mutation.old)
    if found != mutation.occurrences:
        message = f"Stelle {found}-mal gefunden, erwartet {mutation.occurrences}-mal"
        raise UnusableMutationError(message)
    path.write_text(text.replace(mutation.old, mutation.new), encoding="utf-8")


def judge(mutation: Mutation, *, correction: bool) -> tuple[str, str | None]:
    """Liefere die Anzeigezeile und, falls etwas nicht stimmt, die Beanstandung."""
    try:
        test = first_failing_test(mutation)
    except UnusableMutationError as error:
        return f"UNBRAUCHBAR      {mutation.name}", f"{mutation.name}: {error}"
    if correction:
        if test is None:
            return f"zugelassen       {mutation.name}", None
        return (
            f"BLOCKIERT        {mutation.name}  [{test}]",
            f"{mutation.name}: Diese richtige Korrektur scheitert an {test}",
        )
    if test is not None:
        line = f"bemerkt          {mutation.name}  [{test}]"
        if mutation.gap is None:
            return line, None
        return line, f"{mutation.name}: Lücke geschlossen, gap={mutation.gap!r} entfernen"
    if mutation.gap is None:
        return f"UNBEMERKT        {mutation.name}", f"{mutation.name}: kein Test bemerkt den Fehler"
    return f"bekannte Lücke   {mutation.name}  ({mutation.gap})", None


def main(argv: Sequence[str] | None = None) -> int:
    """Prüfe alle oder ausgewählte Änderungen und liefere einen Exit-Code für die CI."""
    parser = argparse.ArgumentParser(
        description="Check whether the tests notice deliberate faults."
    )
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1, help="Parallel test runs")
    parser.add_argument("--only", default="", help="Run only changes whose name contains this text")
    arguments = parser.parse_args(argv)
    faults = [item for item in FAULTS if arguments.only.lower() in item.name.lower()]
    corrections = [item for item in CORRECTIONS if arguments.only.lower() in item.name.lower()]
    if not faults and not corrections:
        parser.error(f"no change contains {arguments.only!r}")
    try:
        broken = first_failing_test(None)
    except UnusableMutationError:
        broken = "Testdateien lassen sich nicht laden"
    if broken is not None:
        print(f"Tests sind schon ohne absichtlichen Fehler rot: {broken}", file=sys.stderr)
        return 1
    results: list[tuple[str, str | None]] = []
    changes = [*((item, False) for item in faults), *((item, True) for item in corrections)]
    with ThreadPoolExecutor(max_workers=arguments.jobs) as executor:
        for result in executor.map(lambda change: judge(change[0], correction=change[1]), changes):
            print(result[0], flush=True)
            results.append(result)
    noticed = sum(line.startswith("bemerkt") for line, _ in results)
    print(f"\nBemerkt: {noticed} von {len(faults)} absichtlichen Fehlern")
    problems = [problem for _, problem in results if problem is not None]
    if problems:
        print("\nZu klären:\n- " + "\n- ".join(problems), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
