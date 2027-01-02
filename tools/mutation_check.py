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

In der CI teilen sich mehrere Rechner die Liste (``--part 1/3``).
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

import pytest

REPOSITORY = Path(__file__).resolve().parents[1]
COPIED = ("service", "docs/api", "docs/service", "profiles", "deploy")
# Prüfen nur Werkzeuge und die Installation, nicht den Service, und kosten je Durchlauf mehrere
# Sekunden.
UNRELATED = (
    "test_console_tools.py",
    "test_installer.py",
    "test_installer_parts.py",
    "test_integration_guard.py",
    "test_mutation_check.py",
    "test_screen.py",
    "test_system_units.py",
    "test_wiki.py",
)
# Starten Prozesse und warten auf sie. Sie laufen zuletzt, meist ist der Fehler dann schon bemerkt.
WAITING = ("test_control.py", "test_runtime_supervisor.py", "test_preview_service.py")
# Nur ein Netz. In der CI braucht der Service etwa 80 s, allein auf einem Rechner.
TEST_TIMEOUT_SECONDS = 900

COMMANDS = "core/commands.py"
SIMULATOR = "core/simulator.py"
CONFIGURATION = "core/configuration.py"
STATE_MACHINE = "core/state_machine.py"
STATUS_STREAM = "api/status_stream.py"
STATUS_READER = "api/status_reader.py"
STOP_MEMORY = "api/stop_memory.py"
STATUS_FIELDS = "core/status_fields.py"
OUTBOX = "api/outbox.py"
MESSAGE_STORE = "api/message_store.py"
LINUXCNC_MESSAGES = "core/linuxcnc_messages.py"
MODBUS = "core/modbus.py"
ACCESS = "api/access.py"
ACCESS_KEY = "api/access_key.py"
NETWORK_ACCESS = "api/network_access.py"
CUSTOM_HAL = "core/custom_hal.py"
PROFILE = "config/profile.py"
CARD_DETECTION = "core/card_detection.py"
PINS = "core/machine/pins.py"
RELEASE_PROOF = "core/machine/release_proof.py"
MESA_CARDS = "core/mesa_cards.py"
MESA_HAL = "core/mesa_hal.py"
PROFILE_CHECK = "config/profile_check.py"
CARDS = "config/cards.py"
PROGRAM_STORE = "core/program_store.py"
PROCESS = "core/machine/process.py"
OPERATIONS = "core/machine/operations.py"
HOMING_WATCH = "core/machine/homing_watch.py"
JOGS = "core/machine/jogs.py"
DRIVER = "core/machine/driver.py"
OFFSETS = "core/machine/offsets.py"
ACTIVITY = "core/machine/activity.py"
TOOL_CHANGE = "core/machine/tool_change.py"
READINGS = "core/machine/readings.py"
APPROACH = "core/preview/approach.py"
TOOL_DATA = "core/tool_data.py"
RECORDER = "core/preview/recorder.py"
WHEREABOUTS = "core/preview/whereabouts.py"
WORK_PLACE = "core/work_place.py"
ZEROED_WITH = "core/zeroed_with.py"
SPINDLE_WATCH = "core/preview/spindle_watch.py"
JOB = "core/preview/job.py"
ARCS = "core/preview/arcs.py"
INTERPRETER = "core/preview/interpreter.py"
PROGRAM_TEXT = "core/preview/program_text.py"
WORKER = "core/preview/worker.py"
PREVIEWS = "core/preview/service.py"
UNSAFE_CODE = "core/unsafe_code.py"
ROUTE = "core/route.py"
RUN_COPY = "core/run_copy.py"
PROBE_CYCLES = "core/probe_cycles.py"
PROBE_SIGNAL = "core/machine/probe_signal.py"
PROBING = "core/machine/probing.py"
CONTACT_WATCH = "core/machine/contact_watch.py"
PROGRAM_CHECK = "core/program_check.py"
PROGRAM_RUNNER = "core/program_runner.py"
RUN_BEGINNING = "core/run_beginning.py"
DRY_RUN = "core/machine/dry_run.py"
Z_LOCK = "core/machine/z_lock.py"
RELEASE_CHAIN = "core/machine/release_chain.py"
CONTROL = "core/machine/control.py"
STARTER = "core/machine/starter.py"
ORDER = "core/machine/order.py"
CHANNEL = "core/machine/channel.py"
BACKUP = "core/backup.py"
STICKS = "core/sticks.py"
STORAGE = "api/storage_http.py"
SERVICE_BACKUPS = "xoriand/backups.py"
RELEASE = "xoriand/release.py"
SUPERVISION = "core/machine/supervision.py"
APP = "xoriand/app.py"
PROFILE_MANAGER = "core/profile_manager.py"
OPERATION_LOG = "core/operation_log.py"
LOOP_LAG = "api/loop_lag.py"
LIFESIGN = "xoriand/lifesign.py"
ERRORS = "core/errors.py"
LAN_SETUP = "deploy/configure-lan-access.py"
UPDATES = "deploy/installer/updates.py"
RELEASES = "deploy/installer/releases.py"
HOST = "deploy/installer/host.py"
BUILDER = "deploy/installer/builder.py"
SOURCE = "deploy/installer/source.py"
COMPUTER = "deploy/installer/computer.py"
CARD_PORT = "deploy/installer/card_port.py"
CLI = "deploy/installer/cli.py"
SCREEN_RULES = "deploy/screen/rules.py"
SERVICE_UNIT = "deploy/system/xoriand.service"
MACHINE_UNIT = "deploy/system/xorian-machine@.service"
MACHINE_SOCKET = "deploy/system/xorian-machine.socket"
SCREEN_UNIT = "deploy/system/xorian-screen.service"
WAY_BACK_UNIT = "deploy/system/xorian-way-back.service"
STICK_SCRIPT = "deploy/system/usb-stick.sh"
APT_RULES = "deploy/system/xoriancnc.apt"
RESTART_RULES = "deploy/system/xoriancnc.needrestart"
PARAMETERS = "core/parameter_file.py"
ZERO_POINTS = "core/zero_points.py"
TYPED_LINE = "core/typed_line.py"
COMPARISON = "core/preview/comparison.py"
ZERO_HEIGHT = "core/preview/zero_height.py"
CUTS = "core/preview/cuts.py"
ZERO_QUESTIONS = "core/zero_questions.py"
TOOL_TABLE_STORE = "core/tool_table.py"
ZERO_HISTORY = "core/zero_history.py"
MACHINE_DATA = "core/machine_data.py"
MACHINE_NOTES = "core/machine_notes.py"
TEXTS = "core/texts.py"
SETUP_MODE = "core/machine/setup_mode.py"
SETUP_COMMANDS = "core/setup_commands.py"
PROOF_ITEMS = "core/commissioning/items.py"
PROOF_WATCH = "core/commissioning/watch.py"
PROOF_INPUTS = "core/commissioning/input_watches.py"
PROOF_AXES = "core/commissioning/axis_watches.py"
PROOF_SPINDLE = "core/commissioning/spindle_watch.py"
PROOF_RECORD = "core/commissioning/record.py"
PROOF_CORRECTIONS = "core/commissioning/corrections.py"
AFTER_ESTOP = "core/commissioning/after_estop.py"
PROOFS = "core/commissioning/proof.py"
INPUTS = "config/inputs.py"
PROFILE_TEXT = "config/profile_text.py"
STORED_TEXT = "core/stored_text.py"

# Womit ein Durchlauf beginnt, wenn die passende Testdatei nicht heißt wie das Modul.
FIRST_TESTS = {
    PROCESS: ("test_machine_process.py", "test_operations.py"),
    JOGS: ("test_operations.py", "test_probing.py"),
    PINS: ("test_pins.py",),
    Z_LOCK: ("test_z_lock.py",),
    RUN_BEGINNING: ("test_run_mode.py", "test_first_cut.py"),
    DRIVER: ("test_operations.py",),
    OFFSETS: ("test_operations.py", "test_comparison.py"),
    OPERATIONS: (
        "test_operations.py",
        "test_dry_run.py",
        "test_probing.py",
        "test_setup_mode.py",
        "test_parking.py",
    ),
    READINGS: ("test_readings.py", "test_operations.py"),
    TOOL_CHANGE: ("test_operations.py",),
    SIMULATOR: (
        "test_simulator_runtime.py",
        "test_custom_hal.py",
        "test_simulator_configuration.py",
        "test_runtime_supervisor.py",
        "test_app.py",
    ),
    CONFIGURATION: (
        "test_simulator_configuration.py",
        "test_z_lock.py",
        "test_mesa_logic.py",
        "test_mesa_hal.py",
        "test_probe_signal.py",
    ),
    RELEASE_CHAIN: ("test_simulator_configuration.py", "test_mesa_logic.py"),
    STATE_MACHINE: ("test_state_machine.py",),
    STATUS_STREAM: (
        "test_access.py",
        "test_network_access.py",
        "test_command_stream.py",
        "test_unseen_text.py",
        "test_program_http.py",
        "test_log_http.py",
        "test_health_and_static_hosting.py",
        "test_status_stream.py",
    ),
    ACCESS: ("test_access.py", "test_network_access.py"),
    ACCESS_KEY: ("test_access.py",),
    NETWORK_ACCESS: ("test_network_access.py", "test_status_stream.py"),
    CUSTOM_HAL: ("test_custom_hal.py",),
    SUPERVISION: ("test_control.py", "test_machine_channel.py"),
    STARTER: ("test_starter.py", "test_control.py"),
    ORDER: ("test_starter.py",),
    CHANNEL: ("test_machine_channel.py", "test_starter.py"),
    BACKUP: ("test_backup.py",),
    STICKS: ("test_sticks.py",),
    STORAGE: ("test_storage_http.py",),
    SERVICE_BACKUPS: ("test_service_backups.py", "test_app.py"),
    RUN_COPY: ("test_run_copy.py", "test_operations.py"),
    RELEASE: ("test_app.py",),
    PROGRAM_STORE: ("test_program_store.py", "test_unseen_text.py"),
    STORED_TEXT: ("test_unseen_text.py",),
    APP: ("test_app.py", "test_runtime_supervisor.py"),
    PROFILE: ("test_profile.py",),
    PROFILE_CHECK: ("test_profile.py", "test_commissioning_corrections.py"),
    CARDS: ("test_profile.py", "test_profile_management.py"),
    MESA_HAL: ("test_mesa_logic.py", "test_mesa_hal.py", "test_z_lock.py"),
    MESA_CARDS: ("test_mesa_hal.py",),
    RELEASE_PROOF: ("test_machine_process.py", "test_operations.py"),
    STATUS_READER: ("test_status_stream.py",),
    STATUS_FIELDS: (
        "test_commands.py",
        "test_tool_table.py",
        "test_modbus.py",
        "test_simulator_runtime.py",
    ),
    MESSAGE_STORE: ("test_command_stream.py",),
    COMMANDS: (
        "test_commands.py",
        "test_tool_table.py",
        "test_probe_commands.py",
        "test_program_runner.py",
        "test_run_mode.py",
    ),
    RECORDER: (
        "test_preview.py",
        "test_approach.py",
        "test_zero_height.py",
        "test_arcs.py",
        "test_work_place.py",
        "test_run_mode.py",
        "test_first_cut.py",
    ),
    CUTS: ("test_cuts.py", "test_first_cut.py"),
    TOOL_DATA: (
        "test_program_check.py",
        "test_operations.py",
        "test_probing.py",
        "test_tool_table.py",
    ),
    WHEREABOUTS: ("test_work_place.py", "test_first_cut.py"),
    WORK_PLACE: (
        "test_other_parts.py",
        "test_work_place.py",
        "test_first_cut.py",
        "test_program_runner.py",
    ),
    TYPED_LINE: ("test_typed_line.py", "test_commands.py", "test_probe_commands.py"),
    PROBE_CYCLES: ("test_probe_commands.py",),
    CONTACT_WATCH: ("test_probing.py",),
    PROGRAM_CHECK: (
        "test_program_check.py",
        "test_other_parts.py",
        "test_run_mode.py",
        "test_program_runner.py",
    ),
    PROGRAM_RUNNER: (
        "test_other_parts.py",
        "test_program_runner.py",
        "test_run_mode.py",
        "test_probe_commands.py",
    ),
    ZERO_POINTS: ("test_zero_points.py", "test_program_runner.py", "test_parameter_file.py"),
    ZEROED_WITH: ("test_zeroed_with.py", "test_tool_table.py"),
    MACHINE_NOTES: (
        "test_machine_notes.py",
        "test_simulator_runtime.py",
        "test_tool_table.py",
        "test_parameter_file.py",
        "test_program_runner.py",
    ),
    INTERPRETER: ("test_preview.py", "test_comparison.py"),
    JOB: ("test_preview.py", "test_comparison.py"),
    APPROACH: ("test_approach.py",),
    PROGRAM_TEXT: (
        "test_preview.py",
        "test_typed_line.py",
        "test_commands.py",
        "test_parameter_file.py",
    ),
    SPINDLE_WATCH: ("test_preview.py",),
    ZERO_HEIGHT: ("test_zero_height.py", "test_preview.py"),
    WORKER: ("test_preview.py", "test_preview_service.py"),
    PREVIEWS: ("test_preview_service.py",),
    PROFILE_MANAGER: (
        "test_profile_management.py",
        "test_unseen_text.py",
        "test_profile_edit.py",
        "test_app.py",
    ),
    ERRORS: ("test_app.py", "test_tool_table.py", "test_operation_log.py"),
    ZERO_HISTORY: ("test_zero_history.py", "test_commands.py"),
    MACHINE_DATA: (
        "test_machine_data.py",
        "test_profile_management.py",
        "test_runtime_supervisor.py",
    ),
    TEXTS: ("test_operations.py", "test_tool_table.py"),
    SETUP_MODE: ("test_setup_mode.py", "test_operations.py"),
    SETUP_COMMANDS: ("test_setup_commands.py", "test_commissioning.py"),
    PROOF_ITEMS: ("test_commissioning.py", "test_commissioning_axes.py"),
    PROOF_WATCH: ("test_commissioning.py", "test_commissioning_axes.py"),
    PROOF_INPUTS: ("test_commissioning.py", "test_commissioning_hands.py"),
    PROOF_AXES: ("test_commissioning_axes.py", "test_commissioning_corrections.py"),
    PROOF_SPINDLE: ("test_commissioning_axes.py",),
    PROOF_RECORD: (
        "test_commissioning.py",
        "test_commissioning_hands.py",
        "test_commissioning_corrections.py",
        "test_commissioning_axes.py",
        "test_setup_commands.py",
    ),
    PROOF_CORRECTIONS: ("test_commissioning_corrections.py", "test_commissioning.py"),
    AFTER_ESTOP: ("test_commissioning_hands.py",),
    PROOFS: ("test_machine_notes.py", "test_commissioning.py", "test_setup_commands.py"),
    INPUTS: ("test_profile.py", "test_commissioning.py"),
    PROFILE_TEXT: ("test_profile_text.py", "test_profile_edit.py"),
}
# Installation und Bildschirm prüfen nur diese Tests. Die übrigen kämen auch mit dem ärgsten Fehler
# darin aus.
DEPLOY_TESTS = {
    LAN_SETUP: ("test_network_access.py",),
    "deploy/installer/": ("test_installer.py", "test_installer_parts.py"),
    "deploy/screen/": ("test_screen.py",),
    "deploy/system/": ("test_system_units.py", "test_installer.py"),
}


@dataclass(frozen=True)
class Mutation:
    """Eine einzelne Änderung am Quelltext unter ``service/src`` oder an einem Skript."""

    name: str
    file: str
    old: str
    new: str
    occurrences: int = 1
    gap: str | None = None
    """Arbeitspaket, das eine bekannte Testlücke schließt oder den Code ersetzt."""

    @property
    def path(self) -> str:
        """Der Weg vom Ordner des Repositorys aus."""
        return self.file if self.file.startswith("deploy/") else f"service/src/{self.file}"


FAULTS: tuple[Mutation, ...] = (
    Mutation(
        "Losfahren in der Tiefe, und erst nach dem Schnitt geht es hoch: Niemand fragt",
        APPROACH,
        '            if self._phase == "lifted" and goes_on:\n',
        "            if False:\n",
    ),
    Mutation(
        "Wer am Ende nach oben fährt, muss jedes Mal etwas bestätigen",
        APPROACH,
        "goes_on = is_sideways and (is_rapid or",
        "goes_on = True and (is_rapid or",
    ),
    Mutation(
        "Der Eilgang in der Nut gilt als die Höhe, in der das Programm fahren will",
        APPROACH,
        '            if self._phase == "lifted" and goes_on:\n',
        "            if goes_on:\n",
    ),
    Mutation(
        "Die Höhe zum Wechseln gilt als die des Programms",
        APPROACH,
        '            self._phase = "changed"\n',
        '            self._phase = "lifted"\n',
    ),
    Mutation(
        "Im Eilgang hinab, und die Prüfung fragt trotzdem",
        APPROACH,
        'self._phase = "air" if is_rapid else "cut"',
        'self._phase = "cut"',
    ),
    Mutation(
        "Eine Kontur neben dem Teil beweist, dass der Weg dorthin frei war",
        APPROACH,
        '            elif is_sideways and not falls:\n                self._phase = "cut"\n',
        '            elif is_sideways and not falls:\n                self._phase = "settled"\n',
    ),
    Mutation(
        "Schräg aus dem Schnitt heraus zählt nur, wo es beginnt",
        APPROACH,
        "        self._judge(ends_mm - begins_mm, ends_mm,",
        "        self._judge(ends_mm - begins_mm, begins_mm,",
    ),
    Mutation(
        "Eine Rundung im Mikrometer verlangt eine Bestätigung",
        APPROACH,
        "        return height_mm > self._found_at_mm + _SAME_HEIGHT_MM\n",
        "        return height_mm > self._found_at_mm\n",
    ),
    Mutation(
        "Einen halben Millimeter zu tief bemerkt niemand",
        APPROACH,
        "_SAME_HEIGHT_MM: Final = 0.001",
        "_SAME_HEIGHT_MM: Final = 1.0",
    ),
    Mutation(
        "Nach einem Abbruch fährt das Programm ohne Frage los",
        APPROACH,
        "            if is_sideways or ends_mm < begins_mm - _SAME_HEIGHT_MM:\n",
        "            if False:\n",
    ),
    Mutation(
        "Nach einem Abbruch sticht das Programm ohne Frage tiefer",
        APPROACH,
        "            if is_sideways or ends_mm < begins_mm - _SAME_HEIGHT_MM:\n",
        "            if is_sideways:\n",
    ),
    Mutation(
        "Auch der Weg nach oben ist nach einem Abbruch eine Frage",
        APPROACH,
        "            if is_sideways or ends_mm < begins_mm - _SAME_HEIGHT_MM:\n",
        "            if True:\n",
    ),
    Mutation(
        "Nach einem Abbruch genügt jeder Schritt nach oben",
        APPROACH,
        "            self._was_on_top = ends_on_top\n",
        "            self._was_on_top = ends_mm > begins_mm\n",
    ),
    Mutation(
        "Nach einem Abbruch fragt der Dialog auch, wenn Z zuerst ganz nach oben fährt",
        APPROACH,
        "            self._was_on_top = ends_on_top\n",
        "",
    ),
    Mutation(
        "Nach einem Abbruch zählt die Fahrt nach oben vor M6 nicht",
        APPROACH,
        "        self._was_on_top = True\n",
        "",
    ),
    Mutation(
        "Ganz oben steht scheinbar schon die Spitze statt der Achse",
        RECORDER,
        "        return point[2] + self._tool_offset[2] > -_ON_TOP_MM\n",
        "        return point[2] > -_ON_TOP_MM\n",
    ),
    Mutation(
        "Nur X zählt als Fahrt zur Seite",
        RECORDER,
        "is_sideways = is_arc or math.dist(end[:2], start[:2]) > _SAME_PLACE_MM",
        "is_sideways = is_arc or abs(end[0] - start[0]) > _SAME_PLACE_MM",
    ),
    Mutation(
        "Jede Gerade gilt als Eilgang",
        RECORDER,
        'self._follow_approach([end], is_rapid=motion == "rapid", is_probe=is_probe)',
        "self._follow_approach([end], is_rapid=True, is_probe=is_probe)",
    ),
    Mutation(
        "Ob die Spitze tief steht, vergleicht die Prüfung ohne die Werkzeuglänge",
        RECORDER,
        "        return point[2] + self._tool_offset[2] - self._tools[0].length_mm\n",
        "        return point[2] + self._tool_offset[2]\n",
    ),
    Mutation(
        "Ein kleiner Schritt nach oben gilt als eigene Höhe",
        RECORDER,
        "        if source is None or self._text.may_compute",
        "        if self._text.may_compute",
    ),
    Mutation(
        "Eine Höhe, die aus der jetzigen Lage berechnet ist, gilt als eigene",
        RECORDER,
        "if source is None or self._text.may_compute_height_from_position(self._sequence):",
        "if source is None:",
    ),
    Mutation(
        "Jede berechnete Höhe gilt als vom Start gezählt",
        PROGRAM_TEXT,
        "            self._reads_position\n            and 0 < number",
        "            0 < number",
    ),
    Mutation(
        "Nach dem Nullen zählt die Länge laut Tabelle statt des Unterschieds",
        RECORDER,
        "deeper: float | None = held.excess_mm - zeroed.excess_mm",
        "deeper: float | None = held.excess_mm",
    ),
    Mutation(
        "Ein unbekanntes Werkzeug beim Nullen gilt als gleich lang",
        RECORDER,
        "            deeper = None\n",
        "            deeper = 0.0\n",
    ),
    Mutation(
        "Schritte mit G91 gelten als verschobene Stelle",
        PROGRAM_TEXT,
        "if counts_steps or _MACHINE_COORDINATES.search(code) is not None:",
        "if _MACHINE_COORDINATES.search(code) is not None:",
    ),
    Mutation(
        "Feste Stellen der Maschine gelten als verschoben",
        PROGRAM_TEXT,
        "if counts_steps or _MACHINE_COORDINATES.search(code) is not None:",
        "if counts_steps:",
    ),
    Mutation(
        "Eine getippte Zeile gilt als Werk des letzten Programms",
        COMMANDS,
        "await self._operator_sets(arrived_at, partial(_typing, line))",
        "await self._send(action, params, arrived_at)",
    ),
    Mutation(
        "Der Verlauf hält jeden Knopf für das Programm davor",
        COMMANDS,
        "            history.begins(setting.cause)\n",
        "",
    ),
    Mutation(
        "Ein abgelehnter Knopf gilt im Verlauf als Ursache",
        COMMANDS,
        "                    memory.refused()\n                    history.refused()\n",
        "                    memory.refused()\n",
    ),
    Mutation(
        "Zurücknehmen geht auch, wenn er seither neu genullt hat",
        COMMANDS,
        "        if not history.can_be_taken_back(change, now):\n",
        "        if False:\n",
    ),
    Mutation(
        "Wer speichert, überschreibt, was an einem anderen Gerät geändert ist",
        COMMANDS,
        'if params.get("based_on") != self._tool_table_checksum():',
        "if False:",
    ),
    Mutation(
        "Wer speichert, überschreibt, was ein Programm vermessen hat",
        COMMANDS,
        'if params.get("based_on") != self._tool_table_checksum():',
        'if params.get("based_on") != self._tool_table_snapshot().checksum:',
    ),
    Mutation(
        "Dass LinuxCNC mit einer anderen Länge rechnet, zeigt die Tabelle nicht",
        COMMANDS,
        '"deviations": [tool.as_measures() for tool in self._deviations()],',
        '"deviations": [],',
    ),
    Mutation(
        "Dass ein Programm ein Werkzeug vermessen hat, erfährt die offene Tabelle nicht",
        COMMANDS,
        "        if not found:\n            return checksum\n",
        "        return checksum\n",
    ),
    Mutation(
        "Nach einem Neustart gilt still wieder die alte Werkzeuglänge",
        COMMANDS,
        "                notes.change(tool_deviations=deviating)\n",
        "                pass\n",
    ),
    Mutation(
        "Ohne Steuerung ist vergessen, was ein Programm vermessen hat",
        COMMANDS,
        "        if machine is None or found is None:\n            return\n",
        "        if machine is None or found is None:\n"
        "            notes.change(tool_deviations=())\n            return\n",
    ),
    Mutation(
        "Welches Werkzeug steckte, weiß nach einem Neustart niemand",
        COMMANDS,
        "            notes.change(tool_in_spindle=known, tools_in_doubt=doubt, probe_tool=probe)\n",
        "            pass\n",
    ),
    Mutation(
        "Nach jedem Start heißt es, zuletzt sei die Spindel leer gewesen",
        COMMANDS,
        '        if not machine["tool_told"] and not wanted:\n            return\n',
        "",
    ),
    Mutation(
        "Nach einem abgebrochenen Wechsel nennt der Service das falsche Werkzeug",
        COMMANDS,
        "known, doubt = None, tuple(sorted(before | wanted))",
        "doubt = tuple(sorted(before | wanted))",
    ),
    Mutation(
        "Auch wenn es jemand bestätigt hat, steht noch „zuletzt“ da",
        COMMANDS,
        'last = None if tool["confirmed"] else notes.tool_in_spindle',
        "last = notes.tool_in_spindle",
    ),
    Mutation(
        "Ein Werkzeug, das nicht in der Tabelle steht, gilt mit der Länge 0",
        COMMANDS,
        "        if tool and entry is None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine Strecke zählt vom Nullpunkt statt von der gemerkten Stelle",
        COMMANDS,
        "axis: machine[axis] - at for",
        "axis: machine[axis] for",
    ),
    Mutation(
        "Eine Strecke gilt nach der nächsten Referenzfahrt weiter",
        COMMANDS,
        "            self._measured_from = None\n        self.programs",
        "            pass\n        self.programs",
    ),
    Mutation(
        "Ohne Referenz steht noch eine Strecke da",
        COMMANDS,
        "if begin is None or not self._control.read_state().all_homed:",
        "if begin is None:",
    ),
    Mutation(
        "Die Bezugshöhe entsteht mit einem vergessenen Werkzeug in der Spindel",
        COMMANDS,
        "        if not is_known or number != tool:\n",
        "        if False:\n",
    ),
    Mutation(
        "Nach einem Neustart entsteht die Bezugshöhe, ohne dass jemand nachsieht",
        COMMANDS,
        "is_known = basis.tool_told and basis.aborted_change is None",
        "is_known = basis.aborted_change is None",
    ),
    Mutation(
        "Nach einem abgebrochenen Wechsel entsteht die Bezugshöhe mit dem falschen Werkzeug",
        COMMANDS,
        "is_known = basis.tool_told and basis.aborted_change is None",
        "is_known = basis.tool_told",
    ),
    Mutation(
        "Ein Werkzeug ohne Länge gilt als Bezug",
        COMMANDS,
        "        if tool and length_mm == 0.0:\n",
        "        if False:\n",
    ),
    Mutation(
        "Die Länge des Bezugswerkzeugs fehlt in jeder gemessenen",
        COMMANDS,
        "height_mm = basis.start.position_mm[2] - length_mm",
        "height_mm = basis.start.position_mm[2]",
    ),
    Mutation(
        "Eine Werkzeuglänge hängt vom gewählten Nullpunktsystem ab",
        COMMANDS,
        "length_mm = round(basis.start.position_mm[2] - reference.height_mm, 4)",
        "z = basis.start.offsets.work_position(basis.start.position_mm)[2]\n"
        "        length_mm = round(z - reference.height_mm, 4)",
    ),
    Mutation(
        "Wer den Tisch statt des Endmaßes berührt, bekommt eine unmögliche Länge",
        COMMANDS,
        "        if not 0.0 < length_mm <= _LONGEST_TOOL_MM:\n",
        "        if False:\n",
    ),
    Mutation(
        "Wer G55 nennt, nullt für den Service weiter in G54",
        COMMANDS,
        "act = Act(system, chooses_system=system != now.system, places=frozenset({place}))",
        "place = origin_number(now.system, AXES.index(_axis(params)))\n"
        "    act = Act(now.system, places=frozenset({place}))",
    ),
    Mutation(
        "Wer G55 nennt, hat es für den Service nicht gewählt",
        COMMANDS,
        "chooses_system=system != now.system, places=frozenset({place}))",
        "places=frozenset({place}))",
    ),
    Mutation(
        "Die Oberfläche erfährt nicht, dass jemand auch G55 benutzt",
        COMMANDS,
        "if wcs in in_use or wcs == active",
        "if wcs == active",
    ),
    Mutation(
        "Das geltende Nullpunktsystem fehlt, solange dort 0 steht",
        COMMANDS,
        "if wcs in in_use or wcs == active",
        "if wcs in in_use",
    ),
    Mutation(
        "Ohne Steuerung zeigt der Status die Nullpunkte von vorhin",
        COMMANDS,
        ' or self._control.control_state != "connected":',
        ":",
    ),
    Mutation(
        "Dass jemand das Nullpunktsystem gewählt hat, merkt sich niemand",
        COMMANDS,
        "await self._operator_sets(arrived_at, partial(_choosing, params))",
        "await self._send(action, params, arrived_at)",
    ),
    Mutation(
        "Der Knopf für G55 wählt im Gedächtnis G54",
        COMMANDS,
        'COORDINATE_SYSTEMS.index(str(params["wcs"])) + 1',
        'COORDINATE_SYSTEMS.index(str(params["wcs"])) or 1',
    ),
    Mutation(
        "Zwischen zwei Blicken in den Status gilt ein Programm als Bediener",
        COMMANDS,
        "            _raise_if(check_command(setting.name, basis.state))\n",
        "",
    ),
    Mutation(
        "Eine mit G92.2 ausgesetzte Verschiebung gilt als wirksam",
        ZERO_POINTS,
        "        if not found.get(_SHIFT_COUNTS):\n",
        "        if False:\n",
    ),
    Mutation(
        "Nach einem Neustart der Steuerung zählt der ältere Stand von der Platte",
        ZERO_POINTS,
        "            known = self._known or known\n",
        "            known = known or self._known\n",
    ),
    Mutation(
        "Was der Bediener kennt, kommt nicht auf die Platte",
        PARAMETERS,
        "for kept in (self._known, self._history, self._notes):",
        "for kept in (self._history, self._notes):",
    ),
    Mutation(
        "Der Verlauf der Nullpunkte kommt nicht auf die Platte",
        PARAMETERS,
        "for kept in (self._known, self._history, self._notes):",
        "for kept in (self._known, self._notes):",
    ),
    Mutation(
        "Womit die Nullpunkte gemessen sind, kommt nicht auf die Platte",
        PARAMETERS,
        "for kept in (self._known, self._history, self._notes):",
        "for kept in (self._known, self._history):",
    ),
    Mutation(
        "Nach einem Stromausfall fragt niemand nach den Nullpunkten",
        PARAMETERS,
        "        self._lost_power = self._left_open.exists() and not _is_usable(self._valid)\n",
        "        self._lost_power = False\n",
    ),
    Mutation(
        "Nach jedem Absturz des Service ist jeder Nullpunkt zu bestätigen",
        PARAMETERS,
        "self._lost_power = self._left_open.exists() and not _is_usable(self._valid)",
        "self._lost_power = self._left_open.exists()",
    ),
    Mutation(
        "Dass die Steuerung lief, als der Strom ausfiel, steht nirgends",
        PARAMETERS,
        "            self._leave_a_mark()\n",
        "",
    ),
    Mutation(
        "Nach jedem ordentlichen Ende ist jeder Nullpunkt zu bestätigen",
        PARAMETERS,
        "                    self._left_open.unlink(missing_ok=True)\n",
        "                    pass\n",
    ),
    Mutation(
        "Mit anderen Achsen gelten die alten Nullpunkte still weiter",
        PARAMETERS,
        '            return "axes"\n',
        "            pass\n",
    ),
    Mutation(
        "Nach einem Update ist jeder Nullpunkt zu bestätigen",
        PARAMETERS,
        "if found is not None and notes.measured_with != self._measured_with:",
        "if notes.measured_with != self._measured_with:",
    ),
    Mutation(
        "Unlesbare Notizen zur Maschine gelten als „nichts geändert“",
        PARAMETERS,
        "if found is not None and notes.measured_with != self._measured_with:",
        "if self._notes.saved is not None and notes.measured_with != self._measured_with:",
    ),
    Mutation(
        "Mit anderen Achsen geht der Verlauf zurück zu falschen Stellen",
        PARAMETERS,
        'self.history.recall(self._history.saved, has_other_axes=doubt == "axes")',
        "self.history.recall(self._history.saved)",
    ),
    Mutation(
        "Nach einem Neustart ist der Verlauf leer",
        PARAMETERS,
        'self.history.recall(self._history.saved, has_other_axes=doubt == "axes")',
        'self.history.recall(None, has_other_axes=doubt == "axes")',
    ),
    Mutation(
        "Scheitert eine Aktivierung, gelten trotzdem die neuen Achsen",
        PARAMETERS,
        "        if not self._is_ready:\n            return True\n        with",
        "        with",
    ),
    Mutation(
        "Auch wenn die Steuerung läuft, kommt nichts auf die Platte",
        SIMULATOR,
        "            self._parameters.control_is_ready()\n",
        "",
    ),
    Mutation(
        "Scheitert ein Start nach einem Stromausfall, ist er vergessen",
        PARAMETERS,
        "                if self._is_ready or not self._lost_power:  # Sonst",
        "                if True:  # Sonst",
    ),
    Mutation(
        "Nach jedem gescheiterten Start sieht es aus wie ein Stromausfall",
        PARAMETERS,
        "                if self._is_ready or not self._lost_power:  # Sonst",
        "                if self._is_ready:  # Sonst",
    ),
    Mutation(
        "Dass die Platte voll ist, sagt der Verlauf nicht",
        PARAMETERS,
        "return self._not_followed or self._not_saved",
        "return self._not_followed",
    ),
    Mutation(
        "Eine Bezugshöhe, die sich nicht sichern lässt, gilt bis zum Ausschalten",
        COMMANDS,
        "        if problem is not None:\n            # SAFETY: After the next",
        "        if False:\n            # SAFETY: After the next",
    ),
    Mutation(
        "Die abgelehnte Bezugshöhe ersetzt trotzdem die alte",
        COMMANDS,
        "            notes.change(length_reference=before)\n",
        "",
    ),
    Mutation(
        "Mit berichtigter Länge gilt die falsche Bezugshöhe weiter",
        MACHINE_NOTES,
        "        if now is None or not self.fits_mm:\n",
        "        if True:\n",
    ),
    Mutation(
        "Ein neuer Fräser unter der alten Nummer macht die Bezugshöhe unbrauchbar",
        COMMANDS,
        "        if basis.start.tool == reference.tool != 0:\n",
        "        if False:\n",
    ),
    Mutation(
        "Referenziert Z von Hand neu, gilt die alte Bezugshöhe weiter",
        COMMANDS,
        '        if "z" in moving and self._homes_z_by_hand:\n',
        "        if False:\n",
    ),
    Mutation(
        "Die Bezugshöhe endet mit jeder Referenzfahrt",
        COMMANDS,
        '        if "z" in moving and self._homes_z_by_hand:\n',
        '        if "z" in moving:\n',
    ),
    Mutation(
        "Eine Bezugshöhe ohne ihre Länge gilt ungeprüft",
        MACHINE_NOTES,
        '        if document["tool"] and not fits_mm:\n            return None\n',
        "",
    ),
    Mutation(
        "Wer ein Werkzeug anlegt, verliert die gemessene Länge eines anderen",
        COMMANDS,
        "            self._refuse_to_forget_measures(candidate)\n",
        "",
    ),
    Mutation(
        "Wer sich für die Maße der Tabelle entscheidet, wird abgelehnt",
        COMMANDS,
        "        if wanted.tools in (stored.tools, stored.with_measures(found).tools):",
        "        if wanted.tools == stored.with_measures(found).tools:",
    ),
    Mutation(
        "Hat ein Programm ein Werkzeug auch zur Seite versetzt, lässt sich nichts mehr speichern",
        COMMANDS,
        "        if wanted.tools in (stored.tools, stored.with_measures(found).tools):",
        "        if wanted.tools == stored.tools:",
    ),
    Mutation(
        "Auch gemessen übernommen, lässt sich nichts speichern",
        COMMANDS,
        "            if becomes.get(tool.number) == was.get(tool.number):\n",
        "            if tool.number in becomes:\n",
    ),
    Mutation(
        "Der Verlauf bemerkt keine Änderung",
        PARAMETERS,
        "        self.history.follow(now)\n",
        "",
    ),
    Mutation(
        "Dass der Arbeitsspeicher voll ist, sagt der Verlauf nicht",
        PARAMETERS,
        "            self._not_followed = str(error)\n",
        "",
    ),
    Mutation(
        "Der Verlauf klagt weiter, wenn wieder Platz ist",
        PARAMETERS,
        "        self._not_followed = None\n        return True\n",
        "        return True\n",
    ),
    Mutation(
        "Was der Bediener ändert, bemerkt der Service erst beim nächsten Kommando",
        PARAMETERS,
        "        self.zero_points.follow(now, finished)\n",
        "",
    ),
    Mutation(
        "Nach „G52 Z0“ gilt weiter die Null von der Stelle beim Start",
        ZERO_HEIGHT,
        "        self._shift = self._suspended = _FIXED\n\n    def suspend",
        "        pass\n\n    def suspend",
    ),
    Mutation(
        "„G10 L20“ nach „G92“ gilt als neuer Nullpunkt an der Stelle vom Start",
        ZERO_HEIGHT,
        "self._origins[system] = self._here(excess_mm, tool) - self._shift",
        "self._origins[system] = self._here(excess_mm, tool)",
    ),
    Mutation(
        "G92 misst scheinbar nicht von dem Nullpunkt aus, der gerade gilt",
        ZERO_HEIGHT,
        "self._shift = self._here(excess_mm, tool) - self._origins.get(system, _EARLIER)",
        "self._shift = self._here(excess_mm, tool)",
    ),
    Mutation(
        "G92.2 nimmt die Null vom Start scheinbar nicht zurück",
        ZERO_HEIGHT,
        "        self._shift = _FIXED\n",
        "        pass\n",
    ),
    Mutation(
        "G92.3 holt die Null vom Start scheinbar nicht zurück",
        ZERO_HEIGHT,
        "        self._shift = self._suspended\n",
        "        pass\n",
    ),
    Mutation(
        "An der festen Stelle der Maschine steht Z scheinbar noch wie beim Start",
        ZERO_HEIGHT,
        "        self._tip = _FIXED\n",
        "        pass\n",
    ),
    Mutation(
        "Auf einer eigenen Höhe steht Z scheinbar noch wie beim Start",
        ZERO_HEIGHT,
        "        self._tip = self.zero(system) - Source(excess_mm=excess_mm)\n",
        "        pass\n",
    ),
    Mutation(
        "Welchen Nullpunkt ein berechnetes P setzt, gilt als unwichtig",
        ZERO_HEIGHT,
        "            self._origins = dict.fromkeys(range(1, 10), _UNCLEAR)\n",
        "            pass\n",
    ),
    Mutation(
        "Ein längeres Werkzeug steht beim Nullen scheinbar gleich hoch",
        ZERO_HEIGHT,
        "        self._tip -= Source(excess_mm=longer_by_mm)\n",
        "        pass\n",
    ),
    Mutation(
        "Steht Z wieder wie beim Start, merkt es niemand",
        ZERO_HEIGHT,
        "        self._tip = Source(start=1, excess_mm=-longer_by_mm)\n",
        "        pass\n",
    ),
    Mutation(
        "Nach G92 am Anfang gilt jede Höhe als eigene",
        RECORDER,
        'return source == "machine" or not self._zero_height.zero(self._system).start',
        "return True",
    ),
    Mutation(
        "Nach einem G92 am Anfang prüft niemand mehr die Werkzeuglängen",
        RECORDER,
        "            self._compare_with_zero(_HeldLength(zero.tool, zero.excess_mm))\n",
        "",
    ),
    Mutation(
        "Eine Null, die auch von früher kommt, gilt als ganz eigene",
        RECORDER,
        "            if not zero.earlier:\n                return\n",
        "            return\n",
    ),
    Mutation(
        "„G92 X0“ setzt scheinbar auch die Null in Z",
        RECORDER,
        '        elif not block.has("z"):\n            return\n',
        "",
    ),
    Mutation(
        "„G10 L2“ setzt die Null scheinbar an die Stelle der Spitze",
        RECORDER,
        'if target is None or block.has("l", 2.0):',
        "if target is None:",
    ),
    Mutation(
        "„G10 L20 P0“ meint scheinbar kein Nullpunktsystem",
        RECORDER,
        "None if place is None else round(place) or system",
        "None if place is None else round(place)",
    ),
    Mutation(
        "Nach G55 gilt für die Vorschau weiter G54",
        RECORDER,
        "self._system, self._wcs, self._zero = index, origin, None",
        "self._wcs, self._zero = origin, None",
    ),
    Mutation(
        "Ein berechnetes G55 gilt als geerbt",
        RECORDER,
        "is_chosen = self._chooses_system or system != self._first_system_in_force",
        "is_chosen = self._chooses_system",
    ),
    Mutation(
        "Ein ausdrückliches G54 gilt als geerbt",
        RECORDER,
        "is_chosen = self._chooses_system or system != self._first_system_in_force",
        "is_chosen = system != self._first_system_in_force",
    ),
    Mutation(
        "Führe das Programm woandershin, bemerkt es der Vergleich nicht",
        COMPARISON,
        "            if max(distances) > _SAME_MM:\n",
        "            if False:\n",
    ),
    Mutation(
        "Ein Weg, der früher endet, gilt als derselbe",
        COMPARISON,
        "        if len(mine) != len(theirs):\n",
        "        if False:\n",
    ),
    Mutation(
        "Verglichen wird nur der Anfang des Weges",
        COMPARISON,
        "for begin in range(0, min(len(mine), len(theirs)), _AT_ONCE):",
        "for begin in (0,):",
    ),
    Mutation(
        "Jede Rundung gilt als ein anderer Weg",
        COMPARISON,
        "_SAME_MM: Final = 0.001",
        "_SAME_MM: Final = 0.0",
    ),
    Mutation(
        "Der Dialog nennt die erste Zeile statt der, ab der sich die Wege trennen",
        COMPARISON,
        "return self._lines[max(0, bisect_right(self._begins, place) - 1)]",
        "return self._lines[0]",
    ),
    Mutation(
        "Der Vergleich liest zweimal denselben Stand",
        INTERPRETER,
        "            self._start = replace(self._job.start, offsets=other.offsets)\n",
        "",
    ),
    Mutation(
        "Beim Vergleich steht in der Parameterdatei weiter der jetzige Stand",
        INTERPRETER,
        "            self._initial_parameters = other.parameters\n",
        "",
    ),
    Mutation(
        "Liefe das Programm von dort aus gar nicht, gilt der Weg als derselbe",
        INTERPRETER,
        "differences.append(fault.line or 1)",
        "differences.append(None)",
    ),
    Mutation(
        "Der Vorschauprozess erfährt nicht, womit er vergleichen soll",
        JOB,
        'for other in options["other_starts"]',
        "for other in ()",
    ),
    Mutation(
        "Wählt ein Programm selbst ein anderes System als der Bediener, fragt niemand",
        PROGRAM_RUNNER,
        "        if by_hand is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Dass der Fräser frei ist, hat scheinbar immer jemand bestätigt",
        PROGRAM_RUNNER,
        '"height_confirmed": "low_start" in confirmed,',
        '"height_confirmed": True,',
    ),
    Mutation(
        "Gedreht hängt X scheinbar nicht an der Verschiebung in Y",
        OFFSETS,
        "frozenset({0, 1} if self.rotation_deg and axis < 2 else {axis})",
        "frozenset({axis})",
    ),
    Mutation(
        "Nach einem abgebrochenen Wechsel lässt sich Z mit der Länge des alten Werkzeugs nullen",
        OPERATIONS,
        "wrong_axes(self._offsets.tool, spindle, aborted)",
        "wrong_axes(self._offsets.tool, spindle, None)",
    ),
    Mutation(
        "In MDI genullt, zählt Z auch nach einem abgebrochenen Wechsel",
        PROGRAM_RUNNER,
        "self.start.spindle, self.aborted_change)",
        "self.start.spindle, None)",
    ),
    Mutation(
        "Zwei Geräte setzen im selben Augenblick Nullpunkte",
        COMMANDS,
        "        async with self._setting:\n            yield\n",
        "        yield\n",
    ),
    Mutation(
        "Zwei Schraubstöcke, von Hand genullt, sind bei jedem Start eine Frage",
        ZERO_POINTS,
        "return self.last_system in {0, system} or both",
        "return self.last_system in {0, system}",
    ),
    Mutation(
        "Auch was vor dem letzten Start genullt ist, gilt als eben vorbereitet",
        ZERO_POINTS,
        "            return replace(known, zeroed=frozenset())\n",
        "            return known\n",
    ),
    Mutation(
        "Wer beide Schraubstöcke nullt, wird beim zweiten Programm gefragt",
        ZERO_POINTS,
        " and self.zeroed <= {self.last_system}:",
        ":",
    ),
    Mutation(
        "Eine ausgesetzte Verschiebung fehlt beim Vergleich",
        ZERO_POINTS,
        "shift = SHIFTS if counts else SUSPENDED_SHIFTS",
        "shift = SHIFTS",
    ),
    Mutation(
        "Eine ausgesetzte Verschiebung gilt beim Vergleich als wirksam",
        ZERO_POINTS,
        "            _SHIFT_COUNTS: float(counts),\n",
        "            _SHIFT_COUNTS: 1.0,\n",
    ),
    Mutation(
        "Nach einem Stopp in G55 erklärt der Dialog, das Programmende sei schuld",
        ZERO_QUESTIONS,
        "        if now == 1\n",
        "        if True\n",
    ),
    Mutation(
        "Nur nach dem Nullpunkt G54 fragt der Dialog",
        ZERO_QUESTIONS,
        "(*map(numbers_of, _SYSTEMS), *FIXED_PLACES.values())",
        "(numbers_of(1), *FIXED_PLACES.values())",
    ),
    Mutation(
        "Hat ein unklarer Nullpunkt dieselbe Zahl wie vorher, findet der Vergleich nichts",
        ZERO_QUESTIONS,
        "now.taking(numbers, known.trusted)",
        "now.taking(numbers, mine)",
    ),
    Mutation(
        "Ob ein Programm G28 verlegt hat, sagt niemand",
        ZERO_QUESTIONS,
        "    for fixed, places in FIXED_PLACES.items():\n",
        "    for fixed, places in ():\n",
    ),
    Mutation(
        "Wechseln sich G54 und G55 ab, fragt der Dialog jedes Mal",
        ZERO_QUESTIONS,
        "    if known.expects(first.system):\n",
        "    if first.system == known.last_system:\n",
    ),
    Mutation(
        "Auch zu Ende gelaufen, gilt eine getippte Zeile für immer als unklar",
        COMMANDS,
        "memory.accepted(answer.id)",
        "memory.accepted(None)",
    ),
    Mutation(
        "Wählt eine getippte Zeile auch das System, zählt der Nullpunkt für das alte",
        TYPED_LINE,
        "            system, chooses_system = number, True\n",
        "            chooses_system = True\n",
    ),
    Mutation(
        "„M72“ schaltet in MDI die Spindel wieder ein",
        TYPED_LINE,
        'block.has("m", 70.0, 72.0, 73.0)',
        'block.has("m", 70.0, 73.0)',
    ),
    Mutation(
        "„M70“ und „M73“ gehen in MDI",
        TYPED_LINE,
        'block.has("m", 70.0, 72.0, 73.0)',
        'block.has("m", 72.0)',
    ),
    Mutation(
        "Getipptes „G55“ zählt nicht als Wahl",
        TYPED_LINE,
        "            system, chooses_system = number, True\n",
        "            system = number\n",
    ),
    Mutation(
        "Auch Achsen, die eine getippte Zeile nicht nennt, gelten als gesetzt",
        TYPED_LINE,
        ' for axis, letter in enumerate("xyz") if block.has(letter)]',
        ' for axis, letter in enumerate("xyz")]',
    ),
    Mutation(
        "Drückt jemand „auf 0 setzen“, wo schon null ist, gilt es über Nacht als unklar",
        PARAMETERS,
        "seen == self._seen and not self.zero_points.is_behind:",
        "seen == self._seen:",
    ),
    Mutation(
        "Ohne G43 lässt sich Z auch mit einem Werkzeug nullen, dessen Länge negativ ist",
        TOOL_DATA,
        "(axis == 2 and its < 0 and offset == 0)",
        "False",
    ),
    Mutation(
        "Gedreht lässt sich Y nullen, obwohl in X ein fremder Versatz gilt",
        OPERATIONS,
        "if wrong & {index, *offsets.axes_together(index)}:",
        "if index in wrong:",
    ),
    Mutation(
        "Kommt eine Zahl erst nach der Antwort an, gilt noch die alte",
        ZERO_POINTS,
        "            self._known = self._doing.known(now)\n        return self._known\n",
        "            self._known = self._doing.known(now)\n"
        '            if self._doing.result == "done":\n'
        "                self._doing = None\n"
        "        return self._known\n",
    ),
    Mutation(
        "Eine Zahl von eben, die noch in der Datei steht, bleibt hängen",
        ZERO_POINTS,
        "            self._known = self._doing.known(now)\n        return self._known\n",
        "            self._known = replace(self._doing, before=self._known).known(now)\n"
        "        return self._known\n",
    ),
    Mutation(
        "Ändert sich keine Zahl, erfährt das Gedächtnis nichts von der Handlung",
        ZERO_POINTS,
        "return self._doing is not None and self._doing is not self._followed",
        "return False",
    ),
    Mutation(
        "Ein unklarer Nullpunkt mit derselben Zahl wie vorher gilt als richtig",
        ZERO_POINTS,
        "                points = points.moved(number, ELSEWHERE_MM * _ORIGINS[number][0])\n",
        "                pass\n",
    ),
    Mutation(
        "In einem gedrehten System gelten nach „G10 L20 X0“ beide Achsen als gesetzt",
        ZERO_POINTS,
        "            points = points.with_place(number, now)\n",
        "            points = points.taking(numbers_of(_ORIGINS[number][0]), now)\n",
    ),
    Mutation(
        "Bei einem Programm für beide Schraubstöcke fragt der Dialog jedes Mal",
        ZERO_QUESTIONS,
        "    if not uses or known.last_system in {use.system for use in uses}:\n",
        "    if not uses:\n",
    ),
    Mutation(
        "Was ein Knopf gesetzt hat, gilt für immer als unklar",
        COMMANDS,
        "            memory.done()\n",
        "            memory.accepted(None)\n",
    ),
    Mutation(
        "Dass die Länge nicht zum Werkzeug passt, erfährt das Gedächtnis nicht",
        COMMANDS,
        "basis.zero, basis.wrong_axes, basis.finished_command)",
        "basis.zero, frozenset(), basis.finished_command)",
    ),
    Mutation(
        "Z lässt sich mit der Länge eines anderen Werkzeugs auf 0 setzen",
        OPERATIONS,
        "        if wrong & {index, *offsets.axes_together(index)}:\n",
        "        if False:\n",
    ),
    Mutation(
        "Genannt ist G55, genullt wird G54",
        OPERATIONS,
        "            yield from self._select_wcs(wcs)\n        offsets = self._offsets\n",
        "            pass\n        offsets = self._offsets\n",
    ),
    Mutation(
        "Der Knopf nennt nur die Nummer des Werkzeugs, und es gilt die alte Länge",
        OPERATIONS,
        'yield from self._issue(f"M61 Q{tool} " + (f"G43 H{tool}" if tool else "G49"))',
        'yield from self._issue(f"M61 Q{tool}")',
    ),
    Mutation(
        "Nimmt LinuxCNC das Werkzeug mit anderer Länge, heißt es trotzdem „angenommen“",
        OPERATIONS,
        "if readings.tool_in_spindle(stat) != tool or abs(offset[2] - length_mm) > _TOLERANCE_MM:",
        "if readings.tool_in_spindle(stat) != tool:",
    ),
    Mutation(
        "Mit dem Knopf genannt, bleibt offen, was in der Spindel steckt",
        OPERATIONS,
        "            )\n        self._tool_change.settle()\n        # SAFETY: Whoever puts in T2",
        "            )\n        # SAFETY: Whoever puts in T2",
    ),
    Mutation(
        "Mit dem Knopf genannt, dreht das neue Werkzeug so schnell wie das alte",
        OPERATIONS,
        "is_new_tool=is_new and not turns and self._resting_speed == 0.0",
        "is_new_tool=False",
    ),
    Mutation(
        "Wer nur nachsieht, was steckt, verliert die Drehzahl",
        OPERATIONS,
        "is_new_tool=is_new and not turns and self._resting_speed == 0.0",
        "is_new_tool=not turns and self._resting_speed == 0.0",
    ),
    Mutation(
        "Gleich nach dem Start heißt es, die Spindel sei sicher leer",
        TOOL_CHANGE,
        "        self.is_told = False\n",
        "        self.is_told = True\n",
    ),
    Mutation(
        "Abgelehnt ist das Nullen, und trotzdem gilt danach G55",
        OPERATIONS,
        "        if index not in wrong and self._offsets.wcs != wcs:\n",
        "        if self._offsets.wcs != wcs:\n",
    ),
    Mutation(
        "An der Kante gilt 0 statt des genannten Werts",
        OPERATIONS,
        "{axis.upper()}{code_number(position_mm)}",
        "{axis.upper()}0",
    ),
    Mutation(
        "Nach einem getippten G20 liegt die Null an der Kante 76 mm daneben",
        OPERATIONS,
        'yield from self._enter(f"G21 {line}")',
        "yield from self._enter(line)",
    ),
    Mutation(
        "Nach dem Nullen zählt seine nächste Zeile nicht mehr in Zoll",
        OPERATIONS,
        '        if others:\n            yield from self._enter(" ".join(sorted(others)))\n',
        "",
    ),
    Mutation(
        "Zurückgenommen wird immer das Nullpunktsystem, das gerade gilt",
        OPERATIONS,
        "system = COORDINATE_SYSTEMS.index(place) + 1",
        "system = self._driver.stat.g5x_index",
    ),
    Mutation(
        "Zurückgenommen, liegt die Stelle für G30 bei der von G28",
        OPERATIONS,
        'first = fixed_place_number(int(place.removeprefix("g")), 0)',
        "first = fixed_place_number(28, 0)",
    ),
    Mutation(
        "Winzige Zahlen machen eine Zeile ungültig",
        TEXTS,
        '    return f"{value:.6f}"\n',
        '    return format(value, ".15g")\n',
    ),
    Mutation(
        "In der Datei für LinuxCNC fehlt, was ein Programm vermessen hat",
        TOOL_TABLE_STORE,
        "for tool in (*self.as_tool_data(), *deviating)}",
        "for tool in self.as_tool_data()}",
    ),
    Mutation(
        "Der seitliche Versatz eines Werkzeugs ist nach einem Neustart weg",
        TOOL_TABLE_STORE,
        'if tool.x_mm or tool.y_mm else ""',
        'if False else ""',
    ),
    Mutation(
        "LinuxCNC startet mit den Längen aus der Tabelle statt mit den zuletzt gültigen",
        SIMULATOR,
        "as_linuxcnc_file(notes.tool_deviations)",
        "as_linuxcnc_file(())",
    ),
    Mutation(
        "Nach einem Neustart nennt der Startdialog nicht, was zuletzt steckte",
        PROGRAM_RUNNER,
        "last_tools=() if basis.tool_told else self._machine.notes.now.last_tools",
        "last_tools=()",
    ),
    Mutation(
        "Der Startdialog hält ein bestätigtes Werkzeug für eines von vor dem Neustart",
        PROGRAM_RUNNER,
        "last_tools=() if basis.tool_told else self._machine.notes.now.last_tools",
        "last_tools=self._machine.notes.now.last_tools",
    ),
    Mutation(
        "Jede Rundung von LinuxCNC gilt als vermessenes Werkzeug",
        TOOL_DATA,
        "abs(mine - theirs[name]) > _SAME_LENGTH_MM for name, mine",
        "abs(mine - theirs[name]) > 0.0 for name, mine",
    ),
    Mutation(
        "Ein Werkzeug, das nur LinuxCNC kennt, zeigt die Tabelle nicht",
        TOOL_DATA,
        "if tool.number not in known or tool.differs_from(known[tool.number])",
        "if tool.number in known and tool.differs_from(known[tool.number])",
    ),
    Mutation(
        "Zwei Schraubstöcke mit 0,05 mm Unterschied kosten bei jedem Start eine Frage",
        WORK_PLACE,
        "LOWER_MM: Final = 0.5\n",
        "LOWER_MM: Final = 0.0\n",
    ),
    Mutation(
        "5 mm tiefer gilt noch als gleich hoch",
        WORK_PLACE,
        "LOWER_MM: Final = 0.5\n",
        "LOWER_MM: Final = 5.0\n",
    ),
    Mutation(
        "Ein anderes Teil reicht nie weiter als 5 mm über das hinaus, was daran gefräst ist",
        WORK_PLACE,
        "BEYOND_MM: Final = 50.0\n",
        "BEYOND_MM: Final = 5.0\n",
    ),
    Mutation(
        "Von Hand muss er sein Teil auf den Hundertstel treffen",
        WORK_PLACE,
        "AROUND_MM: Final = 5.0\n",
        "AROUND_MM: Final = 0.0\n",
    ),
    Mutation(
        "Von einem Teil, an dem nur jemand genullt hat, zählt nur die berührte Ecke",
        WORK_PLACE,
        "        if not self.is_outlined:\n            return Area(",
        "        if False:\n            return Area(",
    ),
    Mutation(
        "Neben dem Loch in einer hohen Platte gilt das Werkzeug als frei",
        WORK_PLACE,
        "return self.region.wider(radius_mm)",
        "return Area.around_all(self.areas).wider(radius_mm)",
    ),
    Mutation(
        "Ein dicker Fräser gilt als so schmal wie seine Mitte",
        WORK_PLACE,
        "return self.region.wider(radius_mm)",
        "return self.region",
    ),
    Mutation(
        "Der Spalt, durch den beide Fräser fahren, gilt als dieselbe Stelle",
        WORK_PLACE,
        "            >= min(one[1] - one[0], two[1] - two[0]) / 2 - _SAME_MM\n",
        "            >= -_SAME_MM\n",
    ),
    Mutation(
        "Um eine berührte Stelle herum hat der Fräser keine Breite",
        WORK_PLACE,
        "area.wider(wider_mm if area.size_mm else radius_mm)",
        "area.wider(wider_mm)",
    ),
    Mutation(
        "Ein Messerkopf gilt als so schmal wie der Fräser von davor",
        WORK_PLACE,
        "wider_mm = max(0.0, radius_mm - self.radius_mm)",
        "wider_mm = 0.0",
    ),
    Mutation(
        "Auch der Rest reicht bis zum Nullpunkt des Teils daneben",
        WORK_PLACE,
        "reaches_zero=self.reaches_zero and is_there",
        "reaches_zero=self.reaches_zero",
    ),
    Mutation(
        "Wer an einem von zwei Teilen Z nullt, gibt auch dem anderen die neue Höhe",
        WORK_PLACE,
        "return tuple(area for area in place.areas if area.apart_from(tip) <= wide_mm)",
        "return place.areas",
    ),
    Mutation(
        "Unter seinem Nullpunkt gilt das Teil als Luft, wenn nur eine Kontur gefräst ist",
        WHEREABOUTS,
        "return max(z_mm, *(patch.solid_until_mm for patch in cuts))",
        "return max(patch.solid_until_mm for patch in cuts)",
    ),
    Mutation(
        "Auch ein anderes Teil gilt als nicht höher als seine Oberseite",
        WORK_PLACE,
        "top_mm = self.top_mm if is_from_here else None",
        "top_mm = self.top_mm",
    ),
    Mutation(
        "Fahren zwei Programme verschieden hoch über dasselbe Teil, fragt jeder Start",
        WORK_PLACE,
        "top_mm = self.top_mm if is_from_here else None",
        "top_mm = None",
    ),
    Mutation(
        "Kennt man die Oberseite, gilt sie auch über dem, wo es sonst schon frei fuhr",
        WORK_PLACE,
        "return min(self.free_above_mm, top_mm)",
        "return top_mm",
    ),
    Mutation(
        "Von zwei Programmen am selben Teil zählt nur, wie hoch das letzte fuhr",
        WORK_PLACE,
        "        if other.program == self.program or not is_same_zero(self.zero, other.zero):\n",
        "        if True:\n",
    ),
    Mutation(
        "Auf einer Stufe genullt, ist das Teil angeblich nur so hoch wie sie",
        WORK_PLACE,
        "top_mm = max(tip[2], zero[2])",
        "top_mm = tip[2]",
    ),
    Mutation(
        "Wer Z auf dem Teil genullt hat, dessen Oberseite kennt trotzdem niemand",
        WORK_PLACE,
        "free_above_mm=free_mm, top_mm=top_mm, z_set_at",
        "free_above_mm=free_mm, z_set_at",
    ),
    Mutation(
        "Nach dem ersten Programm ist die genullte Oberseite vergessen",
        WORK_PLACE,
        "            return replace(new, top_mm=top_mm)\n",
        "            return new\n",
    ),
    Mutation(
        "Die Oberseite des genullten gilt auch für ein höheres am selben Nullpunkt",
        WORK_PLACE,
        "return touched.top_mm if is_one and (is_on_it",
        "return touched.top_mm if (is_on_it",
    ),
    Mutation(
        "Wer X nullt, vergisst die Oberseite",
        WORK_PLACE,
        "                top_mm=known.top_mm,\n",
        "",
    ),
    Mutation(
        "Fräst eines über dem Nullpunkt, gilt der trotzdem als Oberseite",
        WORK_PLACE,
        "            top_mm=_higher(top_mm, other.top_mm),\n",
        "",
    ),
    Mutation(
        "Die Tiefe neben dem Teil gilt als Höhe, in der es frei fährt",
        WHEREABOUTS,
        'is_in_the_air = falls or came_up or (kind == "rapid" and not is_from_top)',
        "is_in_the_air = True",
    ),
    Mutation(
        "Von ganz oben neben das Teil hinab, und der Schnitt dort gilt als Fahrt",
        WHEREABOUTS,
        'is_in_the_air = falls or came_up or (kind == "rapid" and not is_from_top)',
        'is_in_the_air = falls or came_up or kind == "rapid"',
    ),
    Mutation(
        "Zwischen zwei Lagen gilt die Tiefe der oberen als freie Höhe",
        WHEREABOUTS,
        "is_beside = begins_on_top or is_as_deep_as_the_cut",
        "is_beside = begins_on_top",
    ),
    Mutation(
        "Zwischen zwei Lagen gilt die Tiefe der oberen als freie Höhe, wenn die Lage noch "
        "offen ist",
        WHEREABOUTS,
        "is_as_deep_as_the_cut = patch is not None and begin[2] <= patch.cut_mm + _SAME_MM",
        "is_as_deep_as_the_cut = False",
    ),
    Mutation(
        "Von einem fernen Nullpunkt bis zu seinen Schnitten gilt alles als eigener Grund",
        WHEREABOUTS,
        "return self.ground_around(patch.area) if self._is_here(patch) else patch.area",
        "return self.ground_around(patch.area)",
    ),
    Mutation(
        "Zwischen seinem Nullpunkt und seinen Schnitten ist kein eigener Grund",
        WHEREABOUTS,
        "return self.ground_around(patch.area) if self._is_here(patch) else patch.area",
        "return patch.area",
    ),
    Mutation(
        "Fährt es unter dem Nullpunkt, reicht das Teil trotzdem bis dorthin",
        WHEREABOUTS,
        "reaches_zero=free_mm >= place.zero[2],",
        "reaches_zero=True,",
    ),
    Mutation(
        "Wer dem Rat folgt und über sein eigenes Teil fährt, wird noch einmal gefragt",
        WHEREABOUTS,
        "    if is_at_home or _stays_at_home(part, ground, outline):\n",
        "    if is_at_home:\n",
    ),
    Mutation(
        "Auch auf dem Weg zum eigenen Teil zählt vom anderen nur, was daran gefräst ist",
        WHEREABOUTS,
        "    if is_at_home or _stays_at_home(part, ground, outline):\n",
        "    if True:\n",
    ),
    Mutation(
        "Eine tiefe erste Lage zeigt angeblich, wie hoch das Teil ist",
        WHEREABOUTS,
        "        patch.first_cut_mm > z_mm + _SAME_MM or patch.begun_mm > z_mm + "
        "_MOST_AT_ONCE_MM\n",
        "        patch.begun_mm > z_mm + _MOST_AT_ONCE_MM\n",
    ),
    Mutation(
        "Von zwei Lagen zählt nur die untere, wenn sie zusammengefasst sind",
        WHEREABOUTS,
        "        self._cut_before_mm = max(self.first_cut_mm, other.first_cut_mm)\n",
        "",
    ),
    Mutation(
        "Zwischen seinem Nullpunkt und seinen Bohrungen gilt das andere Teil als Luft",
        WHEREABOUTS,
        "areas = [Area.around_all((area, *corner)) for area in solid]",
        "areas = solid",
    ),
    Mutation(
        "Gleich neben dem eigenen Grund gilt das andere Teil als Luft",
        WHEREABOUTS,
        "for spot in ground if spot.area.has(at)] for at in",
        "for spot in ground if spot.area.wider(AROUND_MM).has(at)] for at in",
    ),
    Mutation(
        "Fräst es an einem von zwei Teilen, gilt auch das andere als ersetzt",
        WHEREABOUTS,
        "                    rest = rest and rest.without(patch.place, site.corner_for(patch))\n",
        "                    rest = None\n",
    ),
    Mutation(
        "Nach dem ersten Schnitt gilt das genullte Teil als Luft, auch neben den Schnitten",
        WHEREABOUTS,
        "                if rest is not None:\n",
        "                if rest is not None and rest is not place:\n",
    ),
    Mutation(
        "Bleibt es ganz an der eigenen Stelle, kostet der Rest trotzdem eine Frage",
        WHEREABOUTS,
        "                    if here:\n",
        "                    if False:\n",
    ),
    Mutation(
        "Was unter dem Überlauf des Messerkopfs liegt, kostet auf der eigenen Bahn keine Frage",
        WHEREABOUTS,
        "                        beside_mm = _deeper_in_a_cut(rest, leg, here, air_mm)\n",
        "                        beside_mm = 0.0\n",
    ),
    Mutation(
        "Eine Bohrung im Teil daneben kostet unter dem Überlauf keine Frage",
        WHEREABOUTS,
        "for way in ([leg] if milled.size_mm > _SAME_MM else [leg.within(one) for one in strips])",
        "for way in ([leg] if milled.size_mm > _SAME_MM else [])",
    ),
    Mutation(
        "Unter der eigenen Kontur zählt noch, wo jemand das vorige Teil berührt hat",
        WHEREABOUTS,
        "for way in ([leg] if milled.size_mm > _SAME_MM else [leg.within(one) for one in strips])",
        "for way in [leg]",
    ),
    Mutation(
        "Wo er eben genullt hat, gilt trotzdem eigener Grund",
        WHEREABOUTS,
        "spot for cut, spot in milled if all(cut.apart_from(area) > BEYOND_MM for area in touched)",
        "spot for cut, spot in milled",
    ),
    Mutation(
        "Rund um seine eigenen Schnitte gilt das eigene Teil als Luft",
        WHEREABOUTS,
        "part = leg.within(area.wider(BEYOND_MM + leg.radius_mm))",
        "part = leg.within(area.wider(AROUND_MM))",
    ),
    Mutation(
        "Zeigt es nicht, wie hoch sein Teil ist, zählt auch der letzte Lauf nicht",
        WHEREABOUTS,
        "is_own = is_replaced and shown_mm < math.inf",
        "is_own = is_replaced",
    ),
    Mutation(
        "Die Höhe vom Start gilt als die, in der es über sein Teil fährt",
        WHEREABOUTS,
        "self._came_mm if self._chose_height else math.inf",
        "self._came_mm",
    ),
    Mutation(
        "Steht es zu tief über seinem Teil und nennt keine Höhe, fragt niemand",
        WHEREABOUTS,
        "passed_mm = _NONE_YET if top_mm is None else top_mm",
        "passed_mm = _NONE_YET",
    ),
    Mutation(
        "Zeigt nur dieses Stück Weg, wie hoch das Teil ist, fragt der Dialog trotzdem",
        WHEREABOUTS,
        "passed_mm = _NONE_YET if top_mm is None else top_mm",
        "passed_mm = math.inf if top_mm is None else top_mm",
    ),
    Mutation(
        "Eine Fahrt im Vorschub räumt jedes Teil ab, an dem sie vorbeiführt",
        WHEREABOUTS,
        "        lowest = [patch for patch in self.patches if not patch.leads_deeper]\n",
        "        lowest = self.patches\n",
    ),
    Mutation(
        "Weiß niemand, wie hoch es fährt, zählt nur die unterste Lage",
        WHEREABOUTS,
        "patch for patch in self.patches if any(one.area.holds(patch.area) for one in lowest)",
        "patch for patch in lowest",
    ),
    Mutation(
        "Mit jeder Bahn in einer Tasche fragt es nach dem genullten Teil",
        WHEREABOUTS,
        "return is_for_it and patch.as_place(site.system, site.zero).is_touched_by(place)",
        "return False",
    ),
    Mutation(
        "Nach dem Nullen fragt der erste Start nach seinen eigenen Schnitten",
        WHEREABOUTS,
        "                if cut is not None and self._is_part_of_a_cut(cut):\n",
        "                if False:\n",
    ),
    Mutation(
        "Kommt es nur von ganz oben, fragt es nach dem Nullen nach jedem Schnitt",
        WHEREABOUTS,
        "return patch.is_cut(self._level_mm) if is_known else True",
        "return patch.is_cut(self._level_mm)",
    ),
    Mutation(
        "Wie hoch es vor einer Rampe stand, weiß niemand",
        WHEREABOUTS,
        "if had_chosen_height and (not is_sideways or (falls and entry_mm == math.inf)):",
        "if had_chosen_height and not is_sideways:",
    ),
    Mutation(
        "Steht es beim Start tiefer als sein Teil, gilt das als dessen Höhe",
        WHEREABOUTS,
        "if had_chosen_height and (not is_sideways or (falls and entry_mm == math.inf)):",
        "if not is_sideways or (falls and entry_mm == math.inf):",
    ),
    Mutation(
        "Fuhr es nur ganz oben zur Seite, gilt sein Teil als niedrig",
        WHEREABOUTS,
        "return _with_height(place, known) if is_known else place",
        "return _with_height(place, known) if is_known else replace(place, "
        "free_above_mm=self.zero[2])",
    ),
    Mutation(
        "Wer nur am Nachbarteil fräst, löscht damit die Höhe des genullten",
        WORK_PLACE,
        "if other.program is None and self.is_set_up_with(other) and self.is_touched_by(other):",
        "if other.program is None and self.is_set_up_with(other):",
    ),
    Mutation(
        "Zehn Millimeter neben dem genullten Teil gilt das flachere als dasselbe",
        WORK_PLACE,
        "return _higher(self.free_above_mm, other.free_above_mm) in (None, self.free_above_mm)",
        "return True",
    ),
    Mutation(
        "Ein genulltes Teil reicht nach dem ersten Programm weiter über den ganzen Tisch",
        WORK_PLACE,
        "return replace(self, is_outlined=True) if here and is_finished else self",
        "return self",
    ),
    Mutation(
        "Wo jetzt ein flacheres steht, gilt weiter die Höhe von davor",
        WORK_PLACE,
        "                rest = _rest_of(place, own)\n",
        "                rest = place\n",
    ),
    Mutation(
        "An der Ecke des anderen Teils hat der Fräser keine Breite",
        WHEREABOUTS,
        "corner = [area.wider(leg.radius_mm) for area in place.corner]",
        "corner = list(place.corner)",
    ),
    Mutation(
        "Wer im Spalt daneben fräst, räumt angeblich das andere Teil ab",
        WHEREABOUTS,
        "            self.stands = self.stands.without(milled)\n",
        "            self.stands = None\n",
    ),
    Mutation(
        "Solange es an einem von zwei Teilen fräst, sieht niemand nach dem anderen",
        WHEREABOUTS,
        "self._look_at(beside.only(left) if left and beside.is_outlined else None)",
        "self._look_at(None)",
    ),
    Mutation(
        "Wer in G55 genullt hat, wird nach einem Endmaß darauf nie gefragt",
        WHEREABOUTS,
        "            if is_zeroed_for_this and other.alert_mm == math.inf:\n",
        "            if is_zeroed_for_this:\n",
    ),
    Mutation(
        "Wer eben X und Y genullt hat, wird gefragt, was dort steht",
        WHEREABOUTS,
        "            if is_zeroed_for_this and other.alert_mm == math.inf:\n",
        "            if False:\n",
    ),
    Mutation(
        "Nach dem ersten Schnitt an einer Stelle fragt der Dialog weiter nach dem Teil von davor",
        WHEREABOUTS,
        "is_gone = nth >= since or (is_replaced and not is_from_here)",
        "is_gone = is_replaced and not is_from_here",
    ),
    Mutation(
        "Ein neues Teil im selben Schraubstock kostet eine Frage nach dem alten",
        WHEREABOUTS,
        "is_gone = nth >= since or (is_replaced and not is_from_here)",
        "is_gone = nth >= since",
    ),
    Mutation(
        "An einem bestätigten Weg vorbei am anderen Teil fragt jeder Start wieder",
        WHEREABOUTS,
        "                if self._known.is_free(leg):\n                    continue\n"
        "                # Sobald",
        "                # Sobald",
    ),
    Mutation(
        "Die erste Anfahrt im Vorschub gilt als Schnitt",
        WHEREABOUTS,
        'if is_sideways and kind == "feed" and not was_here:',
        "if False:",
    ),
    Mutation(
        "Ganz oben im Vorschub zur Seite gilt als gefräst",
        WHEREABOUTS,
        '        if kind == "feed" and begins_on_top and ends_on_top:\n',
        "        if False:\n",
    ),
    Mutation(
        "Wie hoch es fährt, gilt für beide Teile gemeinsam",
        WHEREABOUTS,
        "        if self.air_mm > _NONE_YET:\n            self._is_cut",
        "        if False:\n            self._is_cut",
    ),
    Mutation(
        "Auf dem Rückweg zählt nur das erste Stück",
        WHEREABOUTS,
        "is_seen = is_its_own and is_unclear and other.seen_in is leads_to",
        "is_seen = is_its_own and leads_to is not None and other.seen_in is leads_to",
    ),
    Mutation(
        "Nach dreißig Löchern am genullten Teil fragt der Dialog nach dem eigenen",
        WHEREABOUTS,
        "            if is_cut:\n                other.legs.forget_way_to(patch)\n",
        "",
    ),
    Mutation(
        "Wie hoch es am flachen fährt, gilt auch für das hohe",
        WHEREABOUTS,
        "is_known = bool(known) and all(",
        "is_known = bool(known) or all(",
    ),
    Mutation(
        "Wie hoch es am Ende wegfährt, gilt als freie Höhe",
        WHEREABOUTS,
        "if height_mm < math.inf and self._left.air_mm == _NONE_YET:",
        "if height_mm < math.inf:",
    ),
    Mutation(
        "Fährt es nach dem einzigen Schnitt tief zurück, gilt das als gefräst",
        WHEREABOUTS,
        "        self._level_mm = level_mm = max(self._level_mm, self._air_mm)\n",
        "        level_mm = self._level_mm\n",
    ),
    Mutation(
        "Zwei Werkzeuge ohne eingetragene Länge gelten als gleich lang",
        WORK_PLACE,
        "        if self.tool != leg.tool:\n            return None\n",
        "",
    ),
    Mutation(
        "Weiß niemand, wie hoch das andere Teil ist, fragt niemand",
        WORK_PLACE,
        "return air_mm is not None and part.lowest_mm >=",
        "return air_mm is None or part.lowest_mm >=",
    ),
    Mutation(
        "Ein freier Weg knapp über jedem Schnitt kostet nach dem nächsten Lauf wieder eine Frage",
        WORK_PLACE,
        "        return leg.lowest_mm >= max(self.solid_until_mm, self.top_mm + CLEARANCE_MM)\n",
        "        return False\n",
    ),
    Mutation(
        "Ein freier Weg bleibt frei, auch tiefer als die Oberseite des neuen Teils",
        WORK_PLACE,
        "max(self.solid_until_mm, self.top_mm + CLEARANCE_MM)",
        "self.solid_until_mm",
    ),
    Mutation(
        "Ein neues Teil an derselben Stelle steht neben dem alten",
        WORK_PLACE,
        "            return all(any(one.swallows(area) for one in self.areas) for area in "
        "other.areas)\n",
        "            return False\n",
    ),
    Mutation(
        "Überdeckt das neue nur eines von zwei Stücken, ist das alte Teil ganz weg",
        WORK_PLACE,
        "return all(any(one.swallows(area)",
        "return any(any(one.swallows(area)",
    ),
    Mutation(
        "Hat ein Programm am genullten Teil gefräst, reicht es weiter über den ganzen Tisch",
        WORK_PLACE,
        "        here = [] if self.is_outlined else [one",
        "        here = [] if True else [one",
    ),
    Mutation(
        "Nach einer Bestätigung fragt derselbe Weg bei jedem Stück wieder",
        WORK_PLACE,
        "        return any(leg.goes_along(way.leg) for way in self.free_ways)\n",
        "        return False\n",
    ),
    Mutation(
        "Ein freier Weg gilt auch 40 mm tiefer",
        WORK_PLACE,
        "Area.around(there).wider(_SAME_WAY_MM).has(here) and here[2] >= there[2] - LOWER_MM",
        "Area.around(there).wider(_SAME_WAY_MM).has(here)",
    ),
    Mutation(
        "Ein freier Weg gilt auch für einen dickeren Fräser",
        WORK_PLACE,
        "            and self.radius_mm <= way.radius_mm + _SAME_MM\n",
        "",
    ),
    Mutation(
        "Lief ein Programm ohne Vorschau, gilt der Tisch weiter als bekannt",
        WORK_PLACE,
        "        if work is None:\n"
        "            return replace(self, is_complete=False, in_one_go=())\n",
        "        if work is None:\n            return self\n",
    ),
    Mutation(
        "Kaum läuft das nächste Programm, ist das Teil von davor vergessen",
        WORK_PLACE,
        "self._places_with(own, lambda place: place.program == program)",
        "self._places_with(own, lambda _: True)",
    ),
    Mutation(
        "Was niemand weiß, fragt der Dialog vor jedem Start wieder",
        WORK_PLACE,
        "            self.is_complete or has_looked,\n",
        "            self.is_complete,\n",
    ),
    Mutation(
        "Auch ohne dass jemand nachgesehen hat, gilt der Tisch danach als bekannt",
        WORK_PLACE,
        "            self.is_complete or has_looked,\n",
        "            True,\n",
    ),
    Mutation(
        "Wer X an einer Kante nullt, lässt den Service vergessen, wie hoch das Teil ist",
        WORK_PLACE,
        "        elif known := next((one for one in shown if one.free_above_mm is not None), "
        "None):\n",
        "        elif known := None:\n",
    ),
    Mutation(
        "Schräg nach oben zählt nur, wie hoch es dabei endet",
        WHEREABOUTS,
        "            lowest_mm = min(begin[2], lowest_mm)\n",
        "",
    ),
    Mutation(
        "Nach dreißig Stücken Weg sieht niemand mehr hin",
        WHEREABOUTS,
        "            self.found[-1] = nth, last.joined_with(leg), is_from_here and "
        "was_from_here, None\n",
        "            pass\n",
    ),
    Mutation(
        "Jede Fahrt im Vorschub gilt als Schnitt, auch hoch über dem Teil",
        WHEREABOUTS,
        'is_cut = kind == "feed" and lowest_mm < level_mm - _SAME_MM',
        'is_cut = kind == "feed"',
    ),
    Mutation(
        "Wo ein Programm fräst, merkt sich erst sein Ende",
        PROGRAM_RUNNER,
        "            notes.change(places=places.with_begun(",
        "            _ = dict(places=places.with_begun(",
    ),
    Mutation(
        "Auch zu Ende gelaufen, fragt derselbe Weg wieder",
        PROGRAM_RUNNER,
        "            places = notes.now.places.with_finished(checked.work, program)\n"
        "            notes.change(places=places)\n",
        "            pass\n",
    ),
    Mutation(
        "Zwei Teile unter demselben Programmnamen gelten als dasselbe Programm",
        WORK_PLACE,
        "return cls(name, hashlib.sha256(content).hexdigest()[:16])",
        "return cls(name)",
    ),
    Mutation(
        "Von einer langen Bahn zählt nur ihr Ende",
        WHEREABOUTS,
        "            x_min, x_max = min(x_min, begin[0]), max(x_max, begin[0])\n"
        "            y_min, y_max = min(y_min, begin[1]), max(y_max, begin[1])\n",
        "            pass\n",
    ),
    Mutation(
        "Wo es zum ersten Schnitt hinabgeht, fragt der Dialog nach dem eigenen Teil",
        WHEREABOUTS,
        "                if nth >= min(first.settled_since, way.settled_since):\n",
        "                if nth >= first.since + 10**6:\n",
    ),
    Mutation(
        "In Schritten tief ins eigene Teil und wieder hoch, und niemand fragt",
        WHEREABOUTS,
        "        if is_sideways or rises:\n            self._descent",
        "        if is_sideways:\n            self._descent",
    ),
    Mutation(
        "Die Fahrt zum Teil und der Schnitt daran werden eine Fläche",
        WHEREABOUTS,
        "is_one = grown_mm <= _SAME_MM and (is_cut or apart_mm <= _SAME_MM)",
        "is_one = grown_mm <= _SAME_MM",
    ),
    Mutation(
        "Auch wo es im Vorschub weiterfräst, war angeblich Luft",
        WHEREABOUTS,
        'is_out = (kind == "rapid" or came_up) and not begins_on_top',
        "is_out = not begins_on_top",
    ),
    Mutation(
        "Wer in zwei Schritten herunterkommt, hat dort angeblich gefräst",
        WHEREABOUTS,
        "        return not self.has_gone_sideways and height_mm <= self.lowest_mm + _SAME_MM\n",
        "        return False\n",
    ),
    Mutation(
        "Bevor es antastet, fragt der Dialog nach dem eigenen Teil",
        WHEREABOUTS,
        "            self._ways[-1].legs.forget_since(self._descent.since)",
        "            pass",
    ),
    Mutation(
        "Ein freier Weg bleibt frei, auch wenn dort ein neues Teil steht",
        WORK_PLACE,
        "            if (way.is_own and way.program == program)\n"
        "            or all(place.is_missed_by",
        "            if True\n            or all(place.is_missed_by",
    ),
    Mutation(
        "Mit dem nächsten Stück verliert ein Programm seinen eigenen freien Weg",
        WORK_PLACE,
        "            if (way.is_own and way.program == program)\n            or all(",
        "            if all(",
    ),
    Mutation(
        "Nach sechzig Teilen merkt sich der Service kein neues mehr",
        WORK_PLACE,
        "known=self.known[-MOST_PLACES:], is_complete=False",
        "known=self.known[:MOST_PLACES], is_complete=False",
    ),
    Mutation(
        "Was es an einem Nullpunkt gefräst hat, ist mit dem nächsten vergessen",
        WHEREABOUTS,
        "        if not site.is_milled_anew or not any(patch.is_named for patch in cuts):\n",
        "        if True:\n",
    ),
    Mutation(
        "Nach dem dritten Nullpunkt ist das erste Teil vergessen",
        WHEREABOUTS,
        "            other for other in self._left_parts if other.legs.found or other in "
        "self._watched\n",
        "            other for other in self._left_parts if other.legs.found\n",
    ),
    Mutation(
        "Kam es zum ersten Teil von weiter oben, fragt der Dialog auf dem Weg zum gleich hohen "
        "zweiten",
        WHEREABOUTS,
        "max(min(one.free_mm, one.crossed_mm) for one in site.cuts(level_mm))",
        "max(one.free_mm for one in site.cuts(level_mm))",
    ),
    Mutation(
        "Jede Lage mit G52 gilt als ein anderes Teil",
        WHEREABOUTS,
        "        return is_same_corner(self.place.zero, site.zero)\n",
        "        return is_same_zero(self.place.zero, site.zero)\n",
    ),
    Mutation(
        "Eine Höhe, die am flachen Teil genannt ist, gilt auch am hohen",
        WHEREABOUTS,
        "            self._chose_height, self._crossed_mm = False, math.inf\n",
        "            pass\n",
    ),
    Mutation(
        "Nur vom Start bis zum ersten Schnitt zählt, wie es zu seinem Teil kommt",
        WHEREABOUTS,
        "        self._ways = [*self._ways[: _MOST_LEFT_PARTS - 1], _Way(self._nth)]\n",
        "        self._ways = self._ways or [_Way(self._nth)]\n",
    ),
    Mutation(
        "Die Fahrt zum Teil belegt selbst, dass dort Luft ist",
        WHEREABOUTS,
        "            came_mm = patch.came_named_mm if nth < patch.came_with else math.inf\n",
        "            came_mm = patch.came_named_mm\n",
    ),
    Mutation(
        "Dass es gleich danach höher dorthin kam, zählt nicht",
        WHEREABOUTS,
        "            came_mm = patch.came_named_mm if nth < patch.came_with else math.inf\n",
        "            came_mm = math.inf\n",
    ),
    Mutation(
        "Fährt es nur ganz oben zum nächsten Teil, fragt der Dialog nach der Fahrt davor",
        WHEREABOUTS,
        "        elif passed_mm == math.inf:\n            passed_mm = patch.came_mm\n",
        "",
    ),
    Mutation(
        "Eine Rampe, die in der Luft beginnt, macht die Oberseite unbekannt",
        WHEREABOUTS,
        "        flat_mm = self._flat_mm if self._flat_mm > _NONE_YET else self.lowest_mm\n",
        "        flat_mm = self.cut_mm\n",
    ),
    Mutation(
        "Eine Rampe in Stücken macht die Oberseite unbekannt",
        WHEREABOUTS,
        "            and not is_going_on\n",
        "",
    ),
    Mutation(
        "Im selben Schraubstock gelten die Bohrungen des vorigen Teils weiter",
        WHEREABOUTS,
        "                one.wider(AROUND_MM) for one in grounds if any(one.holds(area) for area "
        "in touched)\n",
        "                one for one in ()\n",
    ),
    Mutation(
        "Wer X und Y vergisst, hat dort angeblich trotzdem ein neues Teil",
        WHEREABOUTS,
        "for one in grounds if any(one.holds(area) for area in touched)",
        "for one in grounds",
    ),
    Mutation(
        "Auch ohne neues Nullen gilt das Teil daneben als weg",
        WHEREABOUTS,
        "        if any(is_same_zero(site.zero, place.zero) for site in sites):\n"
        "            return []\n",
        "",
    ),
    Mutation(
        "Ist Z weit weg gesetzt, gilt das alte Teil trotzdem als ersetzt",
        WHEREABOUTS,
        "            if touched and cuts and not is_near:\n                return True\n",
        "",
    ),
    Mutation(
        "Wer Z nahe an seinem Teil setzt, wird nach dem alten gefragt",
        WHEREABOUTS,
        "            if touched and cuts and not is_near:\n",
        "            if touched and cuts:\n",
    ),
    Mutation(
        "Auf dem Rückweg zum Nullpunkt ist vergessen, was das Programm davor gefräst hat",
        WHEREABOUTS,
        "            for area, inside in zip(place.areas, place.places, strict=True)\n"
        "        ]\n"
        "\n"
        "    def _ground_since",
        "            for area, inside in ()\n        ]\n\n    def _ground_since",
    ),
    Mutation(
        "Wer Z am höheren Teil vergisst, wird nicht gefragt",
        WHEREABOUTS,
        "                if edge_mm - free_mm > LOWER_MM:\n",
        "                if False:\n",
    ),
    Mutation(
        "Die Kante zählt auch, wenn sie mit einem anderen Werkzeug ohne Länge berührt ist",
        WHEREABOUTS,
        "                if edge_mm is None or free_mm is None or known.tool != place.tool:\n",
        "                if edge_mm is None or free_mm is None:\n",
    ),
    Mutation(
        "Bei einem Bogen zählt nur, wo er endet",
        WHEREABOUTS,
        "        way = Area.around(begin, *points)\n",
        "        way = Area.around(begin, points[-1])\n",
    ),
    Mutation(
        "Der Dialog hält ein Teil, an dem es schon gefräst hat, für eines, an dem es erst fräst",
        WHEREABOUTS,
        "            is_done=is_done,\n",
        "",
    ),
    Mutation(
        "Wer G54 neu nullt, nimmt auch das Teil in G55 vom Tisch",
        WORK_PLACE,
        "        if self.system != other.system or is_same_zero(self.zero, other.zero):\n",
        "        if is_same_zero(self.zero, other.zero):\n",
    ),
    Mutation(
        "Schon wer am flachen Teil Z nullt, nimmt das hohe daneben vom Tisch",
        WORK_PLACE,
        "        corner = () if other.program is None else other.corner\n",
        "        corner = other.corner\n",
    ),
    Mutation(
        "Wo der Messerkopf über das Teil hinausfuhr, steht es angeblich auch",
        WORK_PLACE,
        "        return [area.without_overrun(self.overrun_mm) for area in self.areas]\n",
        "        return list(self.areas)\n",
    ),
    Mutation(
        "Ein Weg bleibt frei, auch wenn niemand weiß, wie hoch das neue Teil ist",
        WORK_PLACE,
        "        if self.solid_until_mm is None or self.top_mm is None or self.tool != "
        "leg.tool:\n"
        "            return False\n"
        "        return leg.lowest_mm >= max(self.solid_until_mm, self.top_mm + CLEARANCE_MM)\n",
        "        if self.solid_until_mm is None or self.tool != leg.tool:\n"
        "            return False\n"
        "        return leg.lowest_mm >= self.solid_until_mm\n",
    ),
    Mutation(
        "Wer das Nullen von Z zurücknimmt, hat das Teil trotzdem gezeigt",
        WORK_PLACE,
        "                replace(place, **_NO_HEIGHTS)\n"
        "                if place.system == system and place.program is None\n",
        "                replace(place)\n"
        "                if place.system == system and place.program is None\n",
    ),
    Mutation(
        "Wer in G54 etwas zurücknimmt, löscht auch die Höhen in G55",
        WORK_PLACE,
        "                if place.system == system and place.program is None\n",
        "                if place.program is None\n",
    ),
    Mutation(
        "Wer ein Nullen zurücknimmt, löscht auch, was Programme gezeigt haben",
        WORK_PLACE,
        "                if place.system == system and place.program is None\n",
        "                if place.system == system\n",
    ),
    Mutation(
        "Was der Service vergisst, gilt als weg",
        WORK_PLACE,
        "known=self.known[-MOST_PLACES:], is_complete=False",
        "known=self.known[-MOST_PLACES:]",
    ),
    Mutation(
        "Mit einem Programm mehr vergisst der Service ein Teil, ohne es zu sagen",
        WORK_PLACE,
        "            self.is_complete or has_looked,\n        ).kept()\n",
        "            self.is_complete or has_looked,\n        )\n",
    ),
    Mutation(
        "Wer Z daneben auf dem Tisch nullt, hält ihn für die Oberseite",
        WORK_PLACE,
        "        if edge_mm is not None and free_mm is not None and edge_mm > free_mm:\n",
        "        if False:\n",
    ),
    Mutation(
        "Mit welchem Werkzeug die Kante berührt ist, spielt keine Rolle",
        WORK_PLACE,
        "        if not is_top and tool == new.tool:\n",
        "        if not is_top:\n",
    ),
    Mutation(
        "Wer Z zuerst nullt, muss danach sagen, wie hoch das Teil ist",
        WORK_PLACE,
        "        shown = sorted((*reversed(here), *reversed(first)), key=lambda one: one.program "
        "is not None)\n",
        "        shown = sorted(reversed(here), key=lambda one: one.program is not None)\n",
    ),
    Mutation(
        "Was das vorige Programm gezeigt hat, zählt mehr als die Berührung in Z",
        WORK_PLACE,
        "        shown = sorted((*reversed(here), *reversed(first)), key=lambda one: one.program "
        "is not None)\n",
        "        shown = [*reversed(here), *reversed(first)]\n",
    ),
    Mutation(
        "Wer Z zuerst nullt, hat danach zwei Teile auf dem Tisch",
        WORK_PLACE,
        "        return _is_near(self, touched) or touched.is_at(self.system, self.zero)\n",
        "        return _is_near(self, touched)\n",
    ),
    Mutation(
        "Was für G54 berührt ist, gilt auch in G55 als das eigene Teil",
        WORK_PLACE,
        "self.program is None and self.system == system and not self.is_outlined\n",
        "self.program is None and not self.is_outlined\n",
    ),
    Mutation(
        "Wo ein Programm gefräst hat, spielt die Ecke keine Rolle",
        WORK_PLACE,
        "        is_for_it = self.program is None and self.system == system and not "
        "self.is_outlined\n",
        "        is_for_it = self.system == system\n",
    ),
    Mutation(
        "Ohne Länge gelten die Höhen vom vorigen Fräser weiter",
        WORK_PLACE,
        "        if is_top and tool is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Schon an einer Kante vergisst der Service die Höhen mit diesem Werkzeug",
        WORK_PLACE,
        "        if is_top and tool is not None:\n",
        "        if tool is not None:\n",
    ),
    Mutation(
        "Ohne Länge bleiben die Wege vom vorigen Fräser frei",
        WORK_PLACE,
        "            ways = tuple(way for way in ways if way.leg.tool != tool)\n",
        "",
    ),
    Mutation(
        "Zwei Stellen gehören nur zum selben Grund, wenn sie sich berühren",
        WORK_PLACE,
        "            (near if one.apart_from(area) <= BEYOND_MM else far).append(one)\n",
        "            (near if one.apart_from(area) <= 0.0 else far).append(one)\n",
    ),
    Mutation(
        "Alles, was ein Programm fräst, steht auf einem Grund",
        WORK_PLACE,
        "            (near if one.apart_from(area) <= BEYOND_MM else far).append(one)\n",
        "            near.append(one)\n",
    ),
    Mutation(
        "Nach dem Zurücknehmen von X weiß der Service die Höhe nicht mehr",
        PROGRAM_RUNNER,
        "        if origin_number(system, 2) in change.numbers:\n",
        "        if True:\n",
    ),
    Mutation(
        "Auch wer etwas Getipptes zurücknimmt, hat nichts berührt",
        PROGRAM_RUNNER,
        "        if not by_hand or change.place not in COORDINATE_SYSTEMS:\n",
        "        if change.place not in COORDINATE_SYSTEMS:\n",
    ),
    Mutation(
        "Vom Zurücknehmen erfährt niemand, was auf dem Tisch steht",
        COMMANDS,
        "            if setting.takes_back is not None:\n",
        "            if False:\n",
    ),
    Mutation(
        "Das eigene, schon gefräste Teil heißt im Dialog wie eines, an dem es erst fräst",
        PROGRAM_CHECK,
        "    if first.is_done:\n",
        "    if False:\n",
    ),
    Mutation(
        "Wer Z vergessen hat, liest etwas von Luft und Endmaß",
        PROGRAM_CHECK,
        "    if place.program is None and place.free_above_mm is None and first.deeper_mm is not "
        "None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Unter der Oberseite am selben Nullpunkt entschuldigt sich ein Programm damit, dass es "
        "immer so tief fährt",
        WHEREABOUTS,
        "                    is_known = is_from_here and place.top_mm is not None\n",
        "                    is_known = False\n",
    ),
    Mutation(
        "Schräg von außen neben das eigene Teil hinab ist eine Frage",
        WHEREABOUTS,
        "        if patch is first and comes_down and patch.tool == leg.tool:\n",
        "        if False:\n",
    ),
    Mutation(
        "Schräg quer durch das eigene Teil hinab ist keine Frage",
        WHEREABOUTS,
        "    return 0.0 if top_mm is None or part is None else top_mm - part.lowest_mm\n",
        "    return 0.0\n",
    ),
    Mutation(
        "Auch das Ende einer schrägen Fahrt zählt als Teil",
        WHEREABOUTS,
        "    part = leg.without_its_end(AROUND_MM).within(first.area)\n",
        "    part = leg.within(first.area)\n",
    ),
    Mutation(
        "Wer X und Y von oben anpeilt, hat angeblich eine Kante berührt",
        WORK_PLACE,
        "            flanks.append(tip[2] if is_edge else None)\n",
        "            flanks.append(tip[2])\n",
    ),
    Mutation(
        "Ein Laserkreuz neben der Spindel gilt als Kante",
        WORK_PLACE,
        "    return 0.0 < abs(number_mm) <= _BESIDE_AN_EDGE_MM\n",
        "    return 0.0 < abs(number_mm)\n",
    ),
    Mutation(
        "Bei 0 berührt das Werkzeug angeblich eine Kante",
        WORK_PLACE,
        "    return 0.0 < abs(number_mm) <= _BESIDE_AN_EDGE_MM\n",
        "    return abs(number_mm) <= _BESIDE_AN_EDGE_MM\n",
    ),
    Mutation(
        "Stand die Spitze für X und Y nur angepeilt höher als für Z, gilt Z als Oberseite",
        WORK_PLACE,
        "            edges.append(tip[2])\n",
        "            edges.append(tip[2] if is_edge else None)\n",
    ),
    Mutation(
        "Eine Kante zählt auch, wenn sie mit einem anderen Werkzeug ohne Länge berührt ist",
        WORK_PLACE,
        "        same = [one for one in here if one.tool == new.tool]\n",
        "        same = here\n",
    ),
    Mutation(
        "Zwischen zwei Teilen hat er angeblich immer den Fräser gewechselt",
        WORK_PLACE,
        "                if place.tool == tool and (place.program or place.system not in before)\n",
        "                if place.tool == tool\n",
    ),
    Mutation(
        "Auch nach einem Lauf steckt angeblich noch derselbe Fräser",
        WORK_PLACE,
        "            return replace(self, is_complete=False, in_one_go=())\n",
        "            return replace(self, is_complete=False)\n",
    ),
    Mutation(
        "Ein fertiges Teil gilt als mit demselben Fräser gemessen",
        WORK_PLACE,
        "                if place.tool == tool and (place.program or place.system not in before)\n",
        "                if place.tool == tool and place.system not in before\n",
    ),
    Mutation(
        "Wer am selben Teil noch einmal nullt, hat angeblich noch denselben Fräser",
        WORK_PLACE,
        "        before = () if system in self.in_one_go else self.in_one_go\n",
        "        before = self.in_one_go\n",
    ),
    Mutation(
        "Wer ein Nullen zurücknimmt, hat danach angeblich einen anderen Fräser",
        WORK_PLACE,
        "            in_one_go=tuple(one for one in self.in_one_go if one != system),\n",
        "",
    ),
    Mutation(
        "Schon an einer Kante beginnt eine neue Reihe",
        WORK_PLACE,
        "            in_one_go=(*before, system) if is_top else self.in_one_go,\n",
        "            in_one_go=(*before, system),\n",
    ),
    Mutation(
        "Dass eine Kante berührt ist, erfährt die Regel nicht",
        PROGRAM_RUNNER,
        '            is_edge=axis != "z" and is_beside_an_edge(number_mm),\n',
        "",
    ),
    Mutation(
        "Welche Zahl er beim Nullen nennt, erfährt die Regel nicht",
        COMMANDS,
        '                    float(cast(float, params["position_mm"])),\n',
        "                    0.0,\n",
    ),
    Mutation(
        "Fährt es zu tief über sein eigenes Teil, liest er, er habe Z vergessen",
        PROGRAM_CHECK,
        "    if first.is_own:\n        return",
        "    if first.is_own and place.free_above_mm is not None:\n        return",
    ),
    Mutation(
        "Wer Z für G55 am hohen Teil setzt, nimmt es damit vom Tisch",
        WORK_PLACE,
        "            if place.system == system:\n"
        "                extent = _extent_of(place, self.known)\n",
        "            if True:\n                extent = _extent_of(place, self.known)\n",
    ),
    Mutation(
        "Wer X, Y und Z nacheinander nullt, hinterlässt ein Teil, das es nie gab",
        WORK_PLACE,
        "    if not place.is_outlined and not place.is_z_set:\n",
        "    if False:\n",
    ),
    Mutation(
        "Wer daneben nullt, nimmt mit, was nahe dabei gefräst ist",
        WORK_PLACE,
        "    if not _is_near(place, new) or not extent.wider(AROUND_MM + "
        "radius_mm).has(tip.corners[0]):\n",
        "    if not _is_near(place, new):\n",
    ),
    Mutation(
        "Auch nach Z gehört jede weitere Berührung noch zum selben Teil",
        WORK_PLACE,
        "            is_z_set=is_top or any(place.is_z_set for place in (*here, *first)),\n",
        "            is_z_set=False,\n",
    ),
    Mutation(
        "Eine Kante nach Z beginnt ein neues Einrichten",
        WORK_PLACE,
        "            is_z_set=is_top or any(place.is_z_set for place in (*here, *first)),\n",
        "            is_z_set=is_top or any(place.is_z_set for place in here),\n",
    ),
    Mutation(
        "Nach Z allein reicht das neue Teil bis zur Ecke des vorigen",
        WORK_PLACE,
        "        for area in (*one.places_in_it, *(one.corner if one.is_outlined else ()))\n",
        "        for area in (*one.places_in_it, *one.corner)\n",
    ),
    Mutation(
        "Zu einem Teil gehört auch, was an derselben Ecke auf einer anderen Höhe steht",
        WORK_PLACE,
        "    same = [one for one in known if _is_near(one, place) and _is_level(one, place)]\n",
        "    same = [one for one in known if _is_near(one, place)]\n",
    ),
    Mutation(
        "Nach X gehört zur nächsten Kante nur, was nahe bei der ersten gefräst ist",
        WORK_PLACE,
        "    same = [one for one in known if _is_near(one, place) and _is_level(one, place)]\n",
        "    same = [place]\n",
    ),
    Mutation(
        "Eine große Platte von gestern macht das Teil von heute so groß wie sie",
        WORK_PLACE,
        "        return is_same_zero(self.zero, other.zero) and self.apart_from(other) <= "
        "BEYOND_MM\n",
        "        return self.apart_from(other) <= BEYOND_MM\n",
    ),
    Mutation(
        "Von zwei Rohteilen, die in einem Zug geplant sind, bleibt nach dem Tausch des einen "
        "keines",
        WORK_PLACE,
        "                left += tuple(inside.minus(near))\n",
        "                pass\n",
    ),
    Mutation(
        "Ab dem 31. Schnitt wächst das Gemerkte über den Tisch hinweg zusammen",
        WORK_PLACE,
        "(least_mm <= _SAME_MM or (is_full and least_mm <= BEYOND_MM))",
        "(least_mm <= _SAME_MM or is_full)",
    ),
    Mutation(
        "Ab dem 31. Schnitt wachsen zwei Stellen eines Programms über das hohe Teil hinweg "
        "zusammen",
        WHEREABOUTS,
        "(is_one or (is_full and grown_mm <= BEYOND_MM))",
        "(is_one or is_full)",
    ),
    Mutation(
        "Zu eins werden die zwei Stellen, die am weitesten auseinanderliegen",
        WORK_PLACE,
        "        key=lambda pair: areas[pair[0]].grown_by(areas[pair[1]]),\n",
        "        key=lambda pair: -areas[pair[0]].grown_by(areas[pair[1]]),\n",
    ),
    Mutation(
        "Wird Platz gebraucht, geht eine Stelle verloren",
        WHEREABOUTS,
        "            alike[one].join(alike[two])\n",
        "",
    ),
    Mutation(
        "Wird Platz gebraucht, geht eine gemerkte Stelle verloren",
        WORK_PLACE,
        "            found[one] = found[one].joined_with(found.pop(two))\n",
        "            found.pop(two)\n",
    ),
    Mutation(
        "Die Stellen eines Programms werden mehr ohne Ende",
        WHEREABOUTS,
        "            self.patches.remove(alike[two])\n",
        "",
    ),
    Mutation(
        "Links vom neuen Teil steht vom alten nichts mehr",
        WORK_PLACE,
        "        beside = [replace(self, x=one) for one in ((x_min, x[0]), (x[1], x_max))]\n",
        "        beside = [replace(self, x=one) for one in ((x[1], x_max),)]\n",
    ),
    Mutation(
        "Rechts vom neuen Teil steht vom alten nichts mehr",
        WORK_PLACE,
        "        beside = [replace(self, x=one) for one in ((x_min, x[0]), (x[1], x_max))]\n",
        "        beside = [replace(self, x=one) for one in ((x_min, x[0]),)]\n",
    ),
    Mutation(
        "Vor dem neuen Teil steht vom alten nichts mehr",
        WORK_PLACE,
        "((y_min, y[0]), (y[1], y_max))]",
        "((y[1], y_max),)]",
    ),
    Mutation(
        "Hinter dem neuen Teil steht vom alten nichts mehr",
        WORK_PLACE,
        "((y_min, y[0]), (y[1], y_max))]",
        "((y_min, y[0]),)]",
    ),
    Mutation(
        "Dieselbe Datei im anderen Schraubstock fährt durch ihr eigenes Teil von eben",
        WORK_PLACE,
        "            if (way.is_own and way.program == program)\n",
        "            if way.program == program\n",
    ),
    Mutation(
        "Ein Trockenlauf ohne Teile gibt den Weg durch sie frei",
        WORK_PLACE,
        "            if not meeting.is_own or (meeting.place and "
        "meeting.place.is_milled_below(meeting.leg))\n",
        "",
    ),
    Mutation(
        "Auch der Weg über einem fertigen Teil bleibt nicht frei",
        WORK_PLACE,
        "            if not meeting.is_own or (meeting.place and "
        "meeting.place.is_milled_below(meeting.leg))\n",
        "            if not meeting.is_own\n",
    ),
    Mutation(
        "Jeder bestätigte Weg gilt als einer über das eigene Teil",
        WORK_PLACE,
        "            DrivenWay(program, meeting.leg, meeting.is_own)\n",
        "            DrivenWay(program, meeting.leg, True)\n",
    ),
    Mutation(
        "Über Nacht vergisst der Service, dass ein Weg über das eigene Teil führt",
        WORK_PLACE,
        '            bool(document.get("is_own", False)),\n',
        "            False,\n",
    ),
    Mutation(
        "Ein freier Weg gilt auch 5 mm weiter vorn",
        WORK_PLACE,
        "_SAME_WAY_MM: Final = 2.0",
        "_SAME_WAY_MM: Final = 5.0",
    ),
    Mutation(
        "Zwischen zwei weit entfernten eigenen Stellen steht angeblich auch das eigene Teil",
        WHEREABOUTS,
        "            if zero != other_zero or area.apart_from(other_area) > BEYOND_MM:\n",
        "            if zero != other_zero:\n",
    ),
    Mutation(
        "Vom Platz für den Werkzeugwechsel aus rät der Dialog, woanders zu beginnen",
        WHEREABOUTS,
        "min(self._arrived_at, self._parked_at)",
        "self._arrived_at",
    ),
    Mutation(
        "Das schmale hohe Teil zwischen zwei eigenen gilt als ersetzt",
        WORK_PLACE,
        "            if ground.has(other.zero) or any(ground.holds(spot) for spot in "
        "other.areas)\n",
        "            if any(ground.holds(spot) for spot in other.areas)\n",
    ),
    Mutation(
        "Nach jedem Teil im selben Schraubstock stehen angeblich noch die Bohrungen des letzten",
        WORK_PLACE,
        "    if any(area.wider(AROUND_MM).has(other.zero) for area in inside):\n"
        "        return grounds_of(single)\n",
        "",
    ),
    Mutation(
        "Was der Messerkopf vom Nachbarn überfährt, steht danach nicht mehr da",
        WHEREABOUTS,
        "                    rest = rest and rest.without(patch.place, site.corner_for(patch))\n",
        "                    rest = rest and rest.without(patch.area, site.corner_for(patch))\n",
    ),
    Mutation(
        "Eine Bahn, kürzer als der Fräser breit ist, liegt angeblich neben dem Teil",
        WORK_PLACE,
        "(low + over_mm, high - over_mm) if high - low > 2 * over_mm else (low, high)",
        "(low + over_mm, high - over_mm)",
    ),
    Mutation(
        "In einem Zug durchgeschnitten, gilt der Tisch als Oberseite der Platte",
        WHEREABOUTS,
        "        patch.first_cut_mm > z_mm + _SAME_MM or patch.begun_mm > z_mm + "
        "_MOST_AT_ONCE_MM\n",
        "        patch.first_cut_mm > z_mm + _SAME_MM\n",
    ),
    Mutation(
        "Wer neben der Platte den Tisch berührt hat, macht ihn zu ihrer Oberseite",
        WORK_PLACE,
        "if is_one and (is_on_it or self.begun_mm is None) else None",
        "if is_one else None",
    ),
    Mutation(
        "Ein zweiter Zug, der nichts wegnimmt, verrät angeblich die Oberseite",
        WHEREABOUTS,
        "        self.begun_mm = max(self.begun_mm, other.begun_mm)\n",
        "        self.begun_mm = other.begun_mm if other.begun_mm < self.begun_mm else _NONE_YET\n",
    ),
    Mutation(
        "Nach einem „Stopp“ verschweigt der Dialog das hohe Teil weiter hinten",
        PROGRAM_CHECK,
        "        if later:\n",
        "        if False:\n",
    ),
    Mutation(
        "Nach einem „Stopp“ nennt der Dialog ein Teil, gegen das der Rat davor schon hilft",
        PROGRAM_CHECK,
        "_what_it_meets(later, over_this_part), later[0].leg.line)",
        "_what_it_meets(meetings, over_this_part), meetings[0].leg.line)",
    ),
    Mutation(
        "Auch wer nach etwas anderem gefragt wurde, hat angeblich nach dem Tisch gesehen",
        PROGRAM_CHECK,
        "    return any(finding.message.startswith(_NOBODY_KNOWS_THE_TABLE) for finding in "
        "findings)\n",
        "    return True\n",
    ),
    Mutation(
        "Der Service fragt nach dem Tisch vor jedem Start wieder",
        PROGRAM_CHECK,
        "    return any(finding.message.startswith(_NOBODY_KNOWS_THE_TABLE) for finding in "
        "findings)\n",
        "    return False\n",
    ),
    Mutation(
        "Nach dem Start gilt der Tisch als angesehen, auch ohne Frage",
        PROGRAM_RUNNER,
        "        has_looked = has_asked_about_the_table(checked.check.findings)\n",
        "        has_looked = True\n",
    ),
    Mutation(
        "Der Dialog nennt das Programm, das gerade startet, statt dessen, dessen Höhe zählt",
        WORK_PLACE,
        "            program=self.program if free_mm == self.free_above_mm else other.program,\n",
        "            program=self.program,\n",
    ),
    Mutation(
        "Wer den Boden einer Tasche graviert, räumt das hohe Teil darum vom Tisch",
        WORK_PLACE,
        "        if one.is_second_height_of(place):\n            continue\n",
        "",
    ),
    Mutation(
        "Auch ein höheres Teil an derselben Ecke gilt nur als zweiter Nullpunkt",
        WORK_PLACE,
        "        return is_there and is_lower\n",
        "        return is_there\n",
    ),
    Mutation(
        "Ein tieferer Nullpunkt an irgendeiner Ecke gilt als zweiter am selben Teil",
        WORK_PLACE,
        "        is_there = self.system != other.system and is_same_corner(self.zero, "
        "other.zero)\n",
        "        is_there = self.system != other.system\n",
    ),
    Mutation(
        "Ein flacheres Teil im selben Nullpunktsystem lässt das vorige stehen",
        WORK_PLACE,
        "        is_there = self.system != other.system and is_same_corner(self.zero, "
        "other.zero)\n",
        "        is_there = is_same_corner(self.zero, other.zero)\n",
    ),
    Mutation(
        "Vom vorigen Teil bleibt stehen, was unter dem Rand der neuen Kontur liegt",
        WORK_PLACE,
        "area.without_overrun(less_around(self.overrun_mm)) for area in self.areas",
        "area.without_overrun(self.overrun_mm) for area in self.areas",
    ),
    Mutation(
        "Nach dem Lauf nimmt der Überlauf des Messerkopfs den Nachbarn doch vom Tisch",
        WORK_PLACE,
        "        for area in one.places if place.is_outlined else ():\n",
        "        for area in one.areas if place.is_outlined else ():\n",
    ),
    Mutation(
        "Die Ecke eines schmalen Teils gilt als die eigene, weil der Fräser dicht daran vorbeifuhr",
        WORK_PLACE,
        "        inside = (*own.places_in_it, *corner)\n",
        "        inside = (*own.areas, *corner)\n",
    ),
    Mutation(
        "Die Prüfung hält das schmale Teil für das eigene, weil der Fräser dicht daran vorbeifährt",
        WHEREABOUTS,
        "            inside = [zero, *(area for one in (*here, *cuts) for area in "
        "one.places_in_it)]\n",
        "            inside = areas\n",
    ),
    Mutation(
        "Vom vorigen Teil im selben Schraubstock bleibt stehen, was am Rand der Schnitte liegt",
        WORK_PLACE,
        "        return self.clear_of(grounds_beside(self, (*own.areas, *corner), inside))\n",
        "        return self.clear_of(grounds_beside(self, inside, inside))\n",
    ),
    Mutation(
        "Am Rand der eigenen Schnitte fragt der Dialog noch nach dem vorigen Teil",
        WHEREABOUTS,
        "            grounds = grounds_beside(place, areas, inside) if cuts else []\n",
        "            grounds = grounds_beside(place, inside, inside) if cuts else []\n",
    ),
    Mutation(
        "Nach dem Bohren von einem zweiten Nullpunkt ist der Rand des Teils vergessen",
        WORK_PLACE,
        "                    one.reaching(shared, place.radius_mm)\n",
        "                    one\n",
    ),
    Mutation(
        "Der Rand geht samt dem Überlauf des Planfräsers über",
        WORK_PLACE,
        "            for milled in self.places\n            for inside in other.places\n",
        "            for milled in self.places\n            for inside in other.areas\n",
    ),
    Mutation(
        "Vom alten Teil geht alles über, auch was weit weg noch steht",
        WORK_PLACE,
        "            and (piece := inside.common_with(_around_cut(milled, self.corner))) is not "
        "None\n",
        "            and (piece := inside) is not None\n",
    ),
    Mutation(
        "Der übernommene Rand zählt, als hätte ihn das breite Werkzeug gefräst",
        WORK_PLACE,
        "            radius_mm=min(self.radius_mm, radius_mm),\n        )\n\n    def without_edges",
        "            radius_mm=self.radius_mm,\n        )\n\n    def without_edges",
    ),
    Mutation(
        "Der übernommene Rand gilt als eigener Grund",
        WORK_PLACE,
        "(replace(edge, is_edge=True) for edge in edges)",
        "edges",
    ),
    Mutation(
        "Auf dem übernommenen Rand gilt das Teil daneben als Luft",
        WHEREABOUTS,
        "            for place in (known.without_edges() for known in self._known.known)\n",
        "            for place in self._known.known\n",
    ),
    Mutation(
        "Wer neu nullt, nimmt mit dem übernommenen Rand das Teil daneben weg",
        WHEREABOUTS,
        "                known.without_edges()\n                for known in self._known.known\n",
        "                known\n                for known in self._known.known\n",
    ),
    Mutation(
        "Mit der ersten Berührung verschwindet, was im übernommenen Rand steht",
        WORK_PLACE,
        "        own = other.without_edges()\n",
        "        own = other\n",
    ),
    Mutation(
        "Was im übernommenen Rand genullt ist, gilt als dasselbe Teil",
        WORK_PLACE,
        "for n, one in enumerate(own) if one.takes_over(place)",
        "for n, one in enumerate(new) if one.takes_over(place)",
    ),
    Mutation(
        "Vom letzten Teil bleibt stehen, was neben dem nächsten liegt",
        WORK_PLACE,
        "            if area.is_one and milled.leaves_no_room_for(inside):\n"
        "                continue\n",
        "",
    ),
    Mutation(
        "Nach dem nächsten Teil zählt an seiner Stelle noch der Rand des letzten",
        WORK_PLACE,
        "            and not (inside.is_one and milled.leaves_no_room_for(inside))\n",
        "",
    ),
    Mutation(
        "Überdeckt das nächste nur die Ecke des letzten, stehen angeblich beide da",
        WORK_PLACE,
        "        is_there = self.is_same_spot(other) or min(overlap_mm) >= OVERLAP_MM\n",
        "        is_there = self.is_same_spot(other)\n",
    ),
    Mutation(
        "Schon eine Fahrt in den Schnitt nimmt den Nachbarn vom Tisch",
        WORK_PLACE,
        "OVERLAP_MM: Final = 15.0\n",
        "OVERLAP_MM: Final = 5.0\n",
    ),
    Mutation(
        "Ein Absatz mitten im Teil gilt als kleineres an seiner Stelle",
        WORK_PLACE,
        "        return is_there and not other.wider(AROUND_MM).holds(self)\n",
        "        return is_there\n",
    ),
    Mutation(
        "Mit nur einem Nullpunkt bleibt vom letzten Teil das andere Ende stehen",
        WORK_PLACE,
        "                if area.is_one:\n                    pieces = []\n",
        "                if False:\n                    pieces = []\n",
    ),
    Mutation(
        "Nach dem Nullen gilt die große Platte weiter als ein einziges Teil",
        WORK_PLACE,
        "        before_it = [replace(area, is_one=False) for place in here",
        "        before_it = [area for place in here",
    ),
    Mutation(
        "Auch nach der eigenen Kontur zählt der Rand vom letzten Teil",
        WORK_PLACE,
        "    kept = (one for one in edges if not any(area.leaves_no_room_for(one) for area in "
        "outlines))\n",
        "    kept = edges\n",
    ),
    Mutation(
        "Zwei Stellen zusammen gelten als ein einziges Teil",
        WORK_PLACE,
        "one.is_one and one.holds(both) for one in",
        "one.is_one for one in",
    ),
    Mutation(
        "Nach dem Ausschalten ist vergessen, wo ein einziges Teil steht",
        WORK_PLACE,
        '            bool(document.get("is_one", False)),\n',
        "            False,\n",
    ),
    Mutation(
        "Auch eine geplante Fläche gilt als ein einziges Teil",
        WHEREABOUTS,
        "        return self._way_mm * wide_mm < (x_mm + wide_mm) * (y_mm + wide_mm) / 2\n",
        "        return True\n",
    ),
    Mutation(
        "Auch eine offene Bahn zeigt angeblich ein einziges Teil",
        WHEREABOUTS,
        "        if wide_mm <= 0.0 or self._back_after_mm <= x_mm + y_mm:\n",
        "        if wide_mm <= 0.0:\n",
    ),
    Mutation(
        "Eine L-förmige Platte gilt als volles Rechteck",
        WHEREABOUTS,
        "        if abs(self._enclosed_mm2) < _FULL * x_mm * y_mm:\n            return False\n",
        "",
    ),
    Mutation(
        "Im Uhrzeigersinn umfräst, zeigt eine Bahn kein einziges Teil",
        WHEREABOUTS,
        "        if abs(self._enclosed_mm2) < _FULL",
        "        if self._enclosed_mm2 < _FULL",
    ),
    Mutation(
        "Schon nach einem kurzen Stück gilt die Bahn als geschlossen",
        WHEREABOUTS,
        "self._back_after_mm <= x_mm + y_mm",
        "self._back_after_mm <= 0.0",
    ),
    Mutation(
        "Ein Fräser ohne Durchmesser zeigt immer ein einziges Teil",
        WHEREABOUTS,
        "        if wide_mm <= 0.0 or self._back_after_mm <=",
        "        if self._back_after_mm <=",
    ),
    Mutation(
        "Mit einer Rampe hinab zählt die Kontur nicht mehr als außen herum",
        WHEREABOUTS,
        "            if abs(there[2] - here[2]) <= _SAME_MM:\n"
        "                x, y, _ = self._began_at",
        "            if True:\n                x, y, _ = self._began_at",
    ),
    Mutation(
        "Mit einer Tasche darin zählt die Kontur nicht mehr als außen herum",
        WHEREABOUTS,
        "        self._is_one = both.is_one\n",
        "",
    ),
    Mutation(
        "Liegt ein eigener Schnitt im übernommenen Rand, ist er vergessen",
        WORK_PLACE,
        "for at, one in enumerate(found) if one.is_edge == area.is_edge\n",
        "for at, one in enumerate(found)\n",
    ),
    Mutation(
        "Nach dem Ausschalten gilt der übernommene Rand als eigener Grund",
        WORK_PLACE,
        '            bool(document.get("is_edge", False)),\n',
        "            False,\n",
    ),
    Mutation(
        "Was vom übernommenen Rand übrig bleibt, gilt als eigener Grund",
        WORK_PLACE,
        "        beside = [replace(self, x=one) for one",
        "        beside = [replace(self, x=one, is_edge=False) for one",
    ),
    Mutation(
        "Ohne seinen Überlauf gilt der übernommene Rand als eigener Grund",
        WORK_PLACE,
        "        return replace(self, x=x, y=y)\n",
        "        return replace(self, x=x, y=y, is_edge=False)\n",
    ),
    Mutation(
        "Was am selben Fleck gebohrt wird, übernimmt das ganze geplante Teil",
        WORK_PLACE,
        "            return all(any(one.swallows(area) for one in self.areas) for area in "
        "other.areas)\n",
        "            return all(any(one.is_same_spot(area) for one in self.areas) for area in "
        "other.areas)\n",
    ),
    Mutation(
        "Ein genulltes Teil behält einen halben Nullpunkt, auch wenn dort schon gefräst ist",
        WORK_PLACE,
        "            zero=near[0].zero,\n",
        "",
    ),
    Mutation(
        "Mit Z auf dem Tisch gehört jedes genullte Teil zu jedem Programm",
        WORK_PLACE,
        "self.program is None and self.system == system and not self.is_outlined\n",
        "self.program is None and self.system == system\n",
    ),
    Mutation(
        "Endet die eigene Bahn im Teil daneben, gilt der Schnitt als eigener",
        WHEREABOUTS,
        "        areas = self._solid if is_cut else [Area(*self.reach)]\n        return not all(",
        "        if self._beside is None:\n"
        "            return False\n"
        "        areas = self._beside.solid(self._radius_mm) if is_cut else [Area(*self.reach)]\n"
        "        return not all(",
    ),
    Mutation(
        "Wo der alte Planfräser nur überlief, steht nach einem Schnitt nichts mehr",
        WORK_PLACE,
        "                left += (inside if milled.is_same_spot(area) else area,)\n",
        "                left += () if milled.is_same_spot(area) else (area,)\n",
    ),
    Mutation(
        "Im Überlauf des alten Planfräsers steht das alte Teil weiter",
        WORK_PLACE,
        "                left += (inside if milled.is_same_spot(area) else area,)\n",
        "                left += (area,)\n",
    ),
    Mutation(
        "Mit nur einem Nullpunkt räumt der eigene Überlauf das Teil daneben weg",
        WHEREABOUTS,
        "self._ground_since(other.place, own, has_overrun=False))\n            if place is None:\n",
        "self._ground_since(other.place, own, has_overrun=True))\n            if place is None:\n",
    ),
    Mutation(
        "Auf dem Weg an das Ende seiner Bahn fragt er nach einem genullten Teil weit weg",
        WHEREABOUTS,
        "            home = self._ground_since(other.place, own, has_overrun=True)\n",
        "            home = self._ground_since(other.place, own, has_overrun=False)\n",
    ),
    Mutation(
        "Ein breiter Fräser läuft angeblich nirgends über",
        WHEREABOUTS,
        "        if is_sideways and self.radius_mm > AROUND_MM:\n"
        "            self._follow_pass(begin, points)\n",
        "",
    ),
    Mutation(
        "Ein Planfräser läuft angeblich auch quer zu seinen Bahnen über",
        WHEREABOUTS,
        "for one in (x_mm, y_mm))\n                self.overrun_mm",
        "for _ in (x_mm, y_mm))\n                self.overrun_mm",
    ),
    Mutation(
        "Der Schritt zur nächsten Bahn gilt als eigene Bahn über alles hinweg",
        WHEREABOUTS,
        "                self._pass_began = x, y\n",
        "",
    ),
    Mutation(
        "Schon eine kurze Bahn läuft über",
        WHEREABOUTS,
        "            if math.hypot(x_mm, y_mm) >= 2 * self.radius_mm:\n",
        "            if math.hypot(x_mm, y_mm) > _SAME_MM:\n",
    ),
    Mutation(
        "Ein schmaler Fräser fährt angeblich genau auf der Kante",
        WHEREABOUTS,
        "                    patch.overrun_mm = (self._radius_mm, self._radius_mm)\n",
        "                    pass\n",
    ),
    Mutation(
        "Haben zwei Fräser gearbeitet, zählt nur der Überlauf des einen",
        WORK_PLACE,
        "            overrun_mm=wider_of(one.overrun_mm for one, areas in told if areas),\n",
        "            overrun_mm=self.overrun_mm,\n",
    ),
    Mutation(
        "Ein älterer Vermerk zum Überlauf ist verloren",
        WORK_PLACE,
        '    x, y = document.get("overrun_mm", (wide_mm, wide_mm))\n',
        '    x, y = document.get("overrun_mm", (0.0, 0.0))\n',
    ),
    Mutation(
        "Ein Trockenlauf gibt den Weg durch das Teil frei, das es erst später fräst",
        WORK_PLACE,
        "            if not meeting.is_own or (meeting.place",
        "            if not meeting.is_done or (meeting.place",
    ),
    Mutation(
        "Mit Z auf dem Tisch wird der Weg über das eigene Teil nie frei",
        WORK_PLACE,
        "        begun_mm = self.solid_until_mm if self.begun_mm is None else self.begun_mm\n"
        "        return leg.lowest_mm >= max(self.solid_until_mm, begun_mm)\n",
        "        return False\n",
    ),
    Mutation(
        "Mit Z auf dem Tisch wird jeder Weg durch das eigene Teil frei",
        WORK_PLACE,
        "        begun_mm = self.solid_until_mm if self.begun_mm is None else self.begun_mm\n"
        "        return leg.lowest_mm >= max(self.solid_until_mm, begun_mm)\n",
        "        return True\n",
    ),
    Mutation(
        "Wo es tief eintauchte, wird der Weg durch das eigene Teil frei",
        WORK_PLACE,
        "        return leg.lowest_mm >= max(self.solid_until_mm, begun_mm)\n",
        "        return leg.lowest_mm >= self.solid_until_mm\n",
    ),
    Mutation(
        "Mit nur einem Nullpunkt verschwindet eine große Platte samt allem, was darauf steht",
        WORK_PLACE,
        "                    near = ground.wider(BEYOND_MM)\n"
        "                    pieces = [piece for one in pieces for piece in one.minus(near)]\n",
        "                    pieces = []\n",
    ),
    Mutation(
        "Von zwei Rohteilen unter einer einzigen Bahn bleibt keines",
        WORK_PLACE,
        "            *(one for one in beside if one.x[1] - one.x[0] > _SAME_MM),\n",
        "            *(one for one in beside if min(one.x[1] - one.x[0], one.y[1] - one.y[0]) > "
        "_SAME_MM),\n",
    ),
    Mutation(
        "Ragt das schmale hohe Teil vorn heraus, gilt es als ersetzt",
        WORK_PLACE,
        "            if ground.has(other.zero) or any(ground.holds(spot) for spot in "
        "other.areas)\n",
        "            if ground.has(other.zero)\n",
    ),
    Mutation(
        "Neben der Platte im Eilgang hinab, und der Tisch gilt als ihre Oberseite",
        WHEREABOUTS,
        "                if abs(begin[2] - zero[2]) <= CLEARANCE_MM:\n",
        "                if False:\n",
    ),
    Mutation(
        "Auch weit unter dem Nullpunkt gilt der Tisch als mögliche Oberseite",
        WHEREABOUTS,
        "                if abs(begin[2] - zero[2]) <= CLEARANCE_MM:\n",
        "                if begin[2] <= zero[2] + CLEARANCE_MM:\n",
    ),
    Mutation(
        "Kommt ein CAM erst schnell herunter, gilt die Höhe davor",
        WHEREABOUTS,
        "            self.begun_mm = begin[2]  # Manches CAM kommt erst schnell herunter und "
        "taucht dann ein.\n",
        "            pass\n",
    ),
    Mutation(
        "Wer Z mitten auf dem Teil genullt hat, wird nach dem tiefen Eintauchen trotzdem gefragt",
        WORK_PLACE,
        "and (is_on_it or self.begun_mm is None) else None",
        "and self.begun_mm is None else None",
    ),
    Mutation(
        "Wo Z genullt ist, vergisst er mit der nächsten Kante",
        WORK_PLACE,
        "                z_set_at=known.z_set_at,\n",
        "",
    ),
    Mutation(
        "Wo Z genullt ist, vergisst er mit dem ersten Programm",
        WORK_PLACE,
        "            z_set_at=self.z_set_at or other.z_set_at,\n",
        "",
    ),
    Mutation(
        "Beim Umspannen fragt der Dialog nach der ersten Seite",
        WORK_PLACE,
        "            left = left and left.without(area, one.corner)\n",
        "            left = left and left.without(area)\n",
    ),
    Mutation(
        "Schon während des Laufs fragt der Dialog nach der ersten Seite",
        WHEREABOUTS,
        "rest.without(patch.place, site.corner_for(patch))",
        "rest.without(patch.place)",
    ),
    Mutation(
        "Das Teil daneben reicht angeblich durch das eigene hindurch",
        WHEREABOUTS,
        "    reach = _reach_up_to(ground, place, leg.radius_mm)\n",
        "    reach = place.reach(leg.radius_mm)\n",
    ),
    Mutation(
        "Rechts vom anderen begrenzt das eigene Teil es nicht",
        WHEREABOUTS,
        "                x_max = min(x_max, own.x[0] + radius_mm - _SAME_MM)\n",
        "                pass\n",
    ),
    Mutation(
        "Links vom anderen begrenzt das eigene Teil es nicht",
        WHEREABOUTS,
        "                x_min = max(x_min, own.x[1] - radius_mm + _SAME_MM)\n",
        "                pass\n",
    ),
    Mutation(
        "Hinter dem anderen begrenzt das eigene Teil es nicht",
        WHEREABOUTS,
        "                y_max = min(y_max, own.y[0] + radius_mm - _SAME_MM)\n",
        "                pass\n",
    ),
    Mutation(
        "Vor dem anderen begrenzt das eigene Teil es nicht",
        WHEREABOUTS,
        "                y_min = max(y_min, own.y[1] - radius_mm + _SAME_MM)\n",
        "                pass\n",
    ),
    Mutation(
        "Auch schräg daneben begrenzt das eigene Teil das andere nach rechts und links",
        WHEREABOUTS,
        "        if own.y[0] <= known.y[1] and own.y[1] >= known.y[0]:\n",
        "        if True:\n",
    ),
    Mutation(
        "Auch schräg daneben begrenzt das eigene Teil das andere nach vorn und hinten",
        WHEREABOUTS,
        "        if own.x[0] <= known.x[1] and own.x[1] >= known.x[0]:\n",
        "        if True:\n",
    ),
    Mutation(
        "Das eigene Teil endet angeblich in der Mitte des Fräsers",
        WHEREABOUTS,
        "            swept = self.ground_around(swept)\n"
        "        return _Spot(self.zero, self.ground(patch), swept)\n",
        "            swept = self.ground_around(swept)\n"
        "        return _Spot(self.zero, self.ground(patch), self.ground(patch))\n",
    ),
    Mutation(
        "Der eigene Überlauf begrenzt das Teil daneben",
        WHEREABOUTS,
        "        swept = patch.place.wider(min(patch.radius_mm, AROUND_MM))\n",
        "        swept = patch.area.wider(patch.radius_mm)\n",
    ),
    Mutation(
        "Der Überlauf des Planfräsers gilt als Teil, obwohl die Kontur sein Ende zeigt",
        WHEREABOUTS,
        "        told = [one for one in cuts if not one.is_mere_overrun_of(cuts)]\n",
        "        told = cuts\n",
    ),
    Mutation(
        "Aus zwei Dateien gilt der Überlauf des Planfräsers als Teil",
        WORK_PLACE,
        "        told = [(self, self.told_beyond(other)), (other, other.told_beyond(self))]\n",
        "        told = [(self, self.areas), (other, other.areas)]\n",
    ),
    Mutation(
        "Eine große geplante Platte endet angeblich an der Kontur darin",
        WORK_PLACE,
        "    return any(area.wider(AROUND_MM).holds(inside) for area in others)\n",
        "    return any(area.wider(BEYOND_MM).holds(inside) for area in others)\n",
    ),
    Mutation(
        "Auch der schmale Fräser davor sagt nichts mehr über das Teil",
        WORK_PLACE,
        "        if self.radius_mm <= other.radius_mm:\n            return self.areas\n",
        "",
    ),
    Mutation(
        "Nach dreißig Stellen an einem Teil fallen die nächsten weg",
        WORK_PLACE,
        "            found[at] = found[at].joined_with(area)\n",
        "            pass\n",
    ),
    Mutation(
        "Viele Stücke Weg gelten als eines, quer durch die Mitte",
        WORK_PLACE,
        "        if self.is_anywhere:\n            box",
        "        if False:\n            box",
    ),
    Mutation(
        "Auch die Höhe, in der es zufällig losfährt, gilt als frei",
        WHEREABOUTS,
        "self._chose_height = had_chosen_height or names_height()",
        "self._chose_height = True",
    ),
    Mutation(
        "Vom Wechselplatz aus gilt es noch als bei seinem Teil",
        WHEREABOUTS,
        "            self._close_patch()\n            self._has_arrived = False\n",
        "            pass\n",
    ),
    Mutation(
        "Auch der Platz zum Wechseln gilt als Stelle am eigenen Teil",
        WHEREABOUTS,
        "        if is_sideways and named is None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Zwei verschieden hohe Teile in einem Programm: Beim zweiten Start fragt niemand",
        WHEREABOUTS,
        "            if site is not None and deeper_mm > LOWER_MM:\n",
        "            if False:\n",
    ),
    Mutation(
        "Weiß niemand, was auf dem Tisch steht, fragt auch niemand",
        WHEREABOUTS,
        "        if self._known.is_complete:\n            return\n",
        "        return\n",
    ),
    Mutation(
        "Wer ganz oben über sein Teil fährt, wird trotzdem nach dem unbekannten Tisch gefragt",
        WHEREABOUTS,
        "            if not (is_at_home or self._known.is_free(leg)):\n",
        "            if not self._known.is_free(leg):\n",
    ),
    Mutation(
        "Zwischen zwei eigenen Stellen steht angeblich nie etwas",
        WHEREABOUTS,
        "            if other is None or not Area.around_all((area, "
        "other_area)).swallows(other):\n",
        "            if True:\n",
    ),
    Mutation(
        "Mitten im Programm rät der Dialog, das Werkzeug vor dem Start umzustellen",
        WHEREABOUTS,
        "is_early=nth <= min(self._arrived_at, self._parked_at),",
        "is_early=True,",
    ),
    Mutation(
        "Dass ein Werkzeug keine Länge hat, erfährt der Vergleich nicht",
        WHEREABOUTS,
        "self._unmeasured = None if tool.length_mm else tool.number",
        "self._unmeasured = None",
    ),
    Mutation(
        "Mit zwei Werkzeugen ohne Länge gilt die Höhe des ersten für beide",
        WHEREABOUTS,
        "        if len(tools) > 1:\n            return place\n",
        "",
    ),
    Mutation(
        "Fahrten mit G53 zählen vom Nullpunkt aus",
        RECORDER,
        "        if any(self._text.axes_by_machine(self._sequence)):\n            return None\n"
        "        x, y, _",
        "        x, y, _",
    ),
    Mutation(
        "Verglichen wird, wo die Spindel ist, und nicht die Spitze",
        RECORDER,
        "            self._real(start),\n            [self._real(point) for point in points],\n",
        "            start,\n            points,\n",
    ),
    Mutation(
        "Kommt ein Programm tiefer an einem anderen Teil vorbei, fragt niemand",
        PROGRAM_CHECK,
        "    elif meetings:\n",
        "    elif False:\n",
    ),
    Mutation(
        "Der Dialog rät, nur Z hochzufahren, und das Programm kommt über dem hohen Teil herunter",
        PROGRAM_CHECK,
        "advice = _GO_TO_THE_TOP if is_about_the_top else over_this_part",
        "advice = over_this_part if can_approach else _GO_TO_THE_TOP",
    ),
    Mutation(
        "Mitten im Programm rät der Dialog etwas, was nicht hilft",
        PROGRAM_CHECK,
        "advice = over_this_part if first.is_early else _LIFT_IN_THE_PROGRAM",
        "advice = over_this_part",
    ),
    Mutation(
        "Zuerst nennt der Dialog, was niemand weiß, und nicht das bekannte Teil",
        PROGRAM_CHECK,
        "    return known + unknown\n",
        "    return unknown + known\n",
    ),
    Mutation(
        "Wer mit G92 nullt, wo das Werkzeug steht, wird auch noch nach dem Tisch gefragt",
        PROGRAM_CHECK,
        "        and (zeroed_from_start is None or meeting.leg.line < zeroed_from_start)\n",
        "",
    ),
    Mutation(
        "Ein G92 erst nach dem Losfahren gilt schon davor",
        PROGRAM_CHECK,
        "(zeroed_from_start is None or meeting.leg.line < zeroed_from_start)",
        "zeroed_from_start is None",
    ),
    Mutation(
        "Weiß niemand, wie hoch dort Luft ist, behauptet der Dialog 0 mm",
        PROGRAM_CHECK,
        "        if first.deeper_mm is None\n",
        "        if False\n",
    ),
    Mutation(
        "Von mehreren Teilen im Weg nennt der Dialog nur eines",
        PROGRAM_CHECK,
        'further = "" if len(others) == 1 else',
        'further = "" if True else',
    ),
    Mutation(
        "Wurde Z mit einem längeren Fräser genullt, fragt niemand",
        PROGRAM_CHECK,
        "    findings.extend(map(_zeroed_with_a_longer_one, situation.shortened))\n",
        "",
    ),
    Mutation(
        "Beim Nullen zählt die Höhe der Spindel statt der Spitze",
        PROGRAM_RUNNER,
        "            (x, y, z - tool.length_mm),\n            is_top",
        "            (x, y, z),\n            is_top",
    ),
    Mutation(
        "Neben der Sperre wegen einer Verschiebung steht noch die Frage nach der Höhe",
        PROGRAM_RUNNER,
        "meetings = () if is_blocked or work is None else work.meetings\n",
        "meetings = () if work is None else work.meetings\n",
    ),
    Mutation(
        "Die Vorschau erfährt nicht, was auf dem Tisch steht",
        INTERPRETER,
        "known=job.known",
        "known=None",
    ),
    Mutation(
        "Nach dem Ausschalten weiß niemand mehr, was auf dem Tisch steht",
        MACHINE_NOTES,
        "WorkPlaces.from_document(places) if isinstance(places, Mapping) else WorkPlaces(),",
        "WorkPlaces(),",
    ),
    Mutation(
        "Nach dem Ausschalten weiß niemand mehr, womit Z genullt ist",
        MACHINE_NOTES,
        'tuple(map(ZeroedWith.from_document, document.get("zeroed_with", ()))),',
        "(),",
    ),
    Mutation(
        "Mit einer anderen Z-Achse gilt die alte Bezugshöhe weiter",
        PARAMETERS,
        '    "length_reference": None,\n',
        "",
    ),
    Mutation(
        "Mit anderen Achsen gilt noch, was auf dem Tisch stand",
        PARAMETERS,
        '    "places": WorkPlaces(),\n',
        "",
    ),
    Mutation(
        "Nach einem Stromausfall gilt der Tisch als bekannt",
        PARAMETERS,
        "places=replace(notes.places, is_complete=False)",
        "places=notes.places",
    ),
    Mutation(
        "Welche Höhe beim Nullen von Z die Spitze hatte, zählt auch beim Nullen von X",
        PROGRAM_RUNNER,
        'is_top=axis == "z",\n            is_edge=axis != "z" and',
        'is_top=True,\n            is_edge=axis != "z" and',
    ),
    Mutation(
        "Ein bestätigter Fräser fragt vor jedem Start wieder",
        PROGRAM_RUNNER,
        "        notes.change(zeroed_with=accept(notes.now.zeroed_with, checked.shortened))\n",
        "",
    ),
    Mutation(
        "Womit Z genullt ist, merkt sich niemand",
        PROGRAM_RUNNER,
        '        if axis == "z":\n            origin_mm',
        "        if False:\n            origin_mm",
    ),
    Mutation(
        "Die Startprüfung erfährt nicht, dass ein Werkzeug kürzer geworden ist",
        PROGRAM_RUNNER,
        "                    shortened=shorter,\n",
        "",
    ),
    Mutation(
        "Wer einen Fräser um 0,1 mm nachstellt, wird vor jedem Programm gefragt",
        ZEROED_WITH,
        "NEGLIGIBLE_MM: Final = 0.5\n",
        "NEGLIGIBLE_MM: Final = 0.0\n",
    ),
    Mutation(
        "5 mm kürzer gilt als abgenutzt",
        ZEROED_WITH,
        "NEGLIGIBLE_MM: Final = 0.5\n",
        "NEGLIGIBLE_MM: Final = 5.0\n",
    ),
    Mutation(
        "Auch ein länger gewordenes Werkzeug kostet eine Frage",
        ZEROED_WITH,
        "if now.deeper_mm > NEGLIGIBLE_MM:",
        "if abs(now.deeper_mm) > NEGLIGIBLE_MM:",
    ),
    Mutation(
        "Auch nach neuem Nullen fragt der Dialog nach dem Fräser von davor",
        ZEROED_WITH,
        "(one for one in known if one.system == system and one.holds(zero))",
        "(one for one in known if one.system == system)",
    ),
    Mutation(
        "Ein Fräser aus G55 fragt auch in G54",
        ZEROED_WITH,
        "(one for one in known if one.system == system and one.holds(zero))",
        "(one for one in known if one.holds(zero))",
    ),
    Mutation(
        "Von mehrmals Nullen gilt das älteste",
        ZEROED_WITH,
        "    return (new, *others)[:MOST]\n",
        "    return (*others, new)[:MOST]\n",
    ),
    Mutation(
        "Nach dem Weg zurück und wieder vor gelten die alten Nullpunkte ohne Frage",
        PARAMETERS,
        "        if notes.is_from_older:\n",
        "        if False:\n",
    ),
    Mutation(
        "Nach dem Weg zurück fragt der Dialog bei jedem Einschalten wieder",
        PARAMETERS,
        "is_from_older=False, is_restored=False)",
        "is_restored=False)",
    ),
    Mutation(
        "Dass eine ältere Fassung gearbeitet hat, erfährt der nächste Start nicht",
        MACHINE_DATA,
        "Notes(is_from_older=True).as_text()",
        "Notes().as_text()",
    ),
    Mutation(
        "Eine nachgehende Uhr lässt die Arbeit der alten Fassung verfallen",
        MACHINE_DATA,
        "        if not folder.exists() or has_worked_on or is_newer:\n",
        "        if not folder.exists() or is_newer:\n",
    ),
    Mutation(
        "Arbeitet die alte Fassung weiter, gilt nach dem nächsten Update der Stand von davor",
        MACHINE_DATA,
        "        if not folder.exists() or has_worked_on or is_newer:\n",
        "        if not folder.exists():\n",
    ),
    Mutation(
        "Ein zweites Profil derselben Maschine bringt seine alten Nullpunkte mit",
        MACHINE_DATA,
        "        if not folder.exists() or has_worked_on or is_newer:\n",
        "        if True:\n",
    ),
    Mutation(
        "Die Nullpunkte von vor dem Update überschreiben bei jedem Start die neuen",
        MACHINE_DATA,
        "        if not found or settled == _digests(found):\n",
        "        if not found:\n",
    ),
    Mutation(
        "Der Stand von davor ist nach dem nächsten Update weg",
        MACHINE_DATA,
        "            folder.rename(before)\n",
        "            shutil.rmtree(folder)\n",
    ),
    Mutation(
        "Der Platzhalter ohne Steuerung übernimmt die Nullpunkte der echten Maschine",
        APP,
        "        if profile.obstacle is None:\n            try:\n"
        "                taken = take_over(",
        "        if True:\n            try:\n                taken = take_over(",
    ),
    Mutation(
        "Dass jetzt die Nullpunkte der alten Fassung gelten, steht nur im Protokoll",
        APP,
        "        if taken.before is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Nach dem Zurücknehmen heißt es, ein Programm habe den Nullpunkt verstellt",
        ZERO_QUESTIONS,
        'if cause is not None and cause.kind == "taken_back":',
        "if False:",
    ),
    Mutation(
        "Der Dialog nennt ein Programm, das den Nullpunkt gar nicht zuletzt geändert hat",
        ZERO_HISTORY,
        "            if abs(now[number] - new) <= _SAME\n        }\n",
        "        }\n",
    ),
    Mutation(
        "Verstellt ein Programm Z und nullt danach jemand X, heißt es für Z „von Hand“",
        ZERO_QUESTIONS,
        "if not _is_nothing(now[n] - there)",
        "if True",
    ),
    Mutation(
        "Von zwei Ursachen nennt der Dialog nur die letzte",
        ZERO_QUESTIONS,
        "{', '.join(some)}{', und ' if some else ''}{last}",
        "{last}",
    ),
    Mutation(
        "Weiß der Verlauf von einer Achse nichts, verschweigt es der Dialog",
        ZERO_QUESTIONS,
        "        if None in causes:\n",
        "        if False:\n",
    ),
    Mutation(
        "Wer beim Bezugswerkzeug nur nachsieht, macht die Bezugshöhe ungültig",
        MACHINE_NOTES,
        "*(() if stored is None else (stored.length_mm,)), length_mm)",
        "length_mm)",
    ),
    Mutation(
        "Eine leere oder unlesbare Profildatei gilt als lesbar",
        PROFILE_MANAGER,
        "is_missing = is_active and not self._is_readable(name)",
        "is_missing = is_active and not self._path_for(name).exists()",
    ),
    Mutation(
        "Eine leere Profildatei gilt als lesbar",
        PROFILE_MANAGER,
        "return bool(self.read(name).strip())",
        "return bool(self.read(name)) or True",
    ),
    Mutation(
        "Eine unlesbare Profildatei heißt auch noch „von Hand geändert“",
        PROFILE_MANAGER,
        "is_changed = is_active and not is_missing and self._is_changed_by_hand(state)",
        "is_changed = is_active and self._is_changed_by_hand(state)",
    ),
    Mutation(
        "Fehlt die Datei des aktiven Profils, lautet jede vom Start angeblich anders",
        PROFILE_MANAGER,
        "return None if text is None else text.encode()",
        "return None",
    ),
    Mutation(
        "Ohne seine Datei fehlt das aktive Profil in der Liste",
        PROFILE_MANAGER,
        "names = {*self._names(), *([] if active is None else [active])}",
        "names = {*self._names()}",
    ),
    Mutation(
        "Ohne seine Datei ist auch der aktivierte Wortlaut nicht mehr zu bekommen",
        PROFILE_MANAGER,
        "        state = self._state()\n        text = self._activated_text(state) if name",
        "        self._require_existing(name)\n        state = self._state()\n"
        "        text = self._activated_text(state) if name",
    ),
    Mutation(
        "Eine Verschiebung zählt nicht zum Nullpunkt",
        WORK_PLACE,
        "return *offsets.zero_point, offsets.rotation_deg",
        "return *offsets.origin, offsets.rotation_deg",
    ),
    Mutation(
        "Wer dort beginnt, wo er eben genullt hat, wird ohne Grund gefragt",
        WHEREABOUTS,
        "begins_here = self._nth == 1 and math.dist(begin[:2], zero[:2]) <= _SAME_MM",
        "begins_here = False",
    ),
    Mutation(
        "Vom eigenen Nullpunkt aus gilt auch der andere Schraubstock als erreicht",
        WHEREABOUTS,
        "if begins_here or (self._begins_at_zero and not self._has_cut):",
        "if begins_here:",
    ),
    Mutation(
        "Beginnt es gleich am Nullpunkt mit dem Vorschub, gilt das als Weg dorthin",
        WHEREABOUTS,
        'if is_sideways and kind == "feed" and not was_here:',
        'if is_sideways and kind == "feed":',
    ),
    Mutation(
        "Im Eilgang hinab auf die eben angetastete Stelle fragt niemand",
        WHEREABOUTS,
        "cut = leads_to if is_its_own and not lands else None",
        "cut = leads_to if is_its_own else None",
    ),
    Mutation(
        "Auch neben der angetasteten Stelle hinab fragt der Dialog",
        WHEREABOUTS,
        "area.wider(CLEARANCE_MM).has(at) for area in self.place.areas",
        "area.wider(BEYOND_MM).has(at) for area in self.place.areas",
    ),
    Mutation(
        "Nullt er für das nächste Stück neu, fragt der Dialog nach demselben Eilgang wieder",
        WHEREABOUTS,
        "return not self.place.is_outlined and any(",
        "return any(",
    ),
    Mutation(
        "Schräg hinab über das eigene Teil gilt als sicher",
        WHEREABOUTS,
        "stays_above = begins_on_top and (ends_on_top or all(self._is_placed))",
        "stays_above = begins_on_top",
    ),
    Mutation(
        "Es genügt, dass ein Programm X nennt",
        WHEREABOUTS,
        "self._has_arrived = all(self._is_placed) and not",
        "self._has_arrived = any(self._is_placed) and not",
    ),
    Mutation(
        "Ein Start, den LinuxCNC ablehnt, zählt als gelaufen",
        PROGRAM_RUNNER,
        "                notes.change(places=places)\n",
        "",
    ),
    Mutation(
        "Auch ein abgebrochener Lauf zählt als zu Ende",
        PROGRAM_RUNNER,
        'run.checked.is_real and program["state"] == "finished":',
        "run.checked.is_real:",
    ),
    Mutation(
        "Wo der Bediener nullt, merkt sich niemand",
        COMMANDS,
        '            if setting.name == "wcs.zero_axis":\n                params',
        "            if False:\n                params",
    ),
    Mutation(
        "Mit falscher Länge lassen sich auch X und Y nicht nullen",
        OPERATIONS,
        "        if wrong & {index, *offsets.axes_together(index)}:\n",
        "        if wrong:\n",
    ),
    Mutation(
        "Ohne Längenkorrektur lässt sich Z nicht nullen",
        TOOL_DATA,
        "        or (offset != 0 and (",
        "        or (True and (",
    ),
    Mutation(
        "Mit einer Länge, aber ohne Werkzeug lässt sich Z nullen",
        TOOL_DATA,
        "tool = spindle or ToolData(0, 0.0, 0.0)",
        "tool = spindle or ToolData(0, offset_mm[2], 0.0)",
    ),
    Mutation(
        "Ein Programm, das Z nur kurz hebt, löscht die Warnung nach dem Abbruch",
        OPERATIONS,
        ' and (run.outcome != "finished" or run.height_confirmed):\n',
        ":\n",
    ),
    Mutation(
        "Auch wer nachgesehen hat, wird nach dem nächsten Lauf wieder gefragt",
        OPERATIONS,
        ' and (run.outcome != "finished" or run.height_confirmed):\n',
        ' and run.outcome != "finished":\n',
    ),
    Mutation(
        "Dass gerade alles verschoben ist, sagt der Status nicht",
        READINGS,
        '"shifted": any(offsets.g92),',
        '"shifted": False,',
    ),
    Mutation(
        "G28 fällt der Vorschau nicht auf",
        PROGRAM_TEXT,
        "g(?!0*(?:[0-4]|1[7-9]|53|",
        "g(?!0*(?:[0-4]|1[7-9]|28|30|53|",
    ),
    Mutation(
        "Geht ein Bohrzyklus mit dem nächsten Werkzeug weiter, zählt dessen Länge nicht",
        RECORDER,
        "any(self._placed_axes) and self._drills_on:",
        "False:",
    ),
    Mutation(
        "Auch ein Eilgang nach einem Bohrzyklus gilt als Bohrung",
        PROGRAM_TEXT,
        "return names_axes is not None and _MOTION.search(code) is None",
        "return names_axes is not None",
    ),
    Mutation(
        "Dass beim Start ein anderes Werkzeug steckt, zählt nicht",
        PROGRAM_CHECK,
        "    if len({in_spindle, *(used.number for used in preview.tools)}) > 1:\n",
        "    if len(preview.tools) > 1:\n",
    ),
    Mutation(
        "Nach einem Neustart fragt niemand, ob Z mit einem anderen Werkzeug gesetzt ist",
        PROGRAM_CHECK,
        "    if len({in_spindle, *(used.number for used in preview.tools)}) > 1:\n",
        "    if len({in_spindle, *(used.number for used in preview.tools)} - {0}) > 1:\n",
    ),
    Mutation(
        "Schaltet ein Programm die Spindel ohne S ein, fragt niemand",
        PROGRAM_CHECK,
        "    if situation.rpm_word != 0.0 and preview.spindle_speed_line is not None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Sätze mit M3 sieht sich die Vorschau nicht an",
        PROGRAM_TEXT,
        'rb"|m(?!0*(?:[7-9]|',
        'rb"|m(?!0*(?:[37-9]|',
    ),
    Mutation(
        "Verschiebt eine Längenkorrektur zur Seite, fragt niemand",
        PROGRAM_CHECK,
        "    if preview.sideways_offset is not None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Nur in X bemerkt die Vorschau eine Längenkorrektur zur Seite",
        RECORDER,
        "max(abs(x - tool.x_mm), abs(y - tool.y_mm))",
        "abs(x - tool.x_mm)",
    ),
    Mutation(
        "Auch nach dem eigenen Versatz des Werkzeugs fragt der Startdialog",
        RECORDER,
        "max(abs(x - tool.x_mm), abs(y - tool.y_mm))",
        "max(abs(x), abs(y))",
    ),
    Mutation(
        "Hat ein Programm eine Werkzeuglänge geändert, fährt das nächste ohne Frage damit",
        PROGRAM_CHECK,
        "    findings.extend(_changed_tools(preview, tools, situation.stored_tools))\n",
        "",
    ),
    Mutation(
        "Ein Werkzeug, das nur LinuxCNC kennt, fällt nicht auf",
        PROGRAM_CHECK,
        "        if shown is None:\n            what = ",
        "        if shown is None:\n            continue\n            what = ",
    ),
    Mutation(
        "Ohne Vorschau fragt niemand nach verstellten Werkzeugen",
        PROGRAM_CHECK,
        "        lines = dict.fromkeys(tools)  # Ohne Vorschau kann es jedes sein.\n",
        "        lines = {}\n",
    ),
    Mutation(
        "Auch nach Werkzeugen, die das Programm nicht benutzt, fragt der Startdialog",
        PROGRAM_CHECK,
        "{used.number: used.line for used in preview.tools}",
        "dict.fromkeys(tools)",
    ),
    Mutation(
        "Einen verstellten Durchmesser bemerkt niemand",
        TOOL_DATA,
        '            "Durchmesser": self.diameter_mm,\n',
        "",
    ),
    Mutation(
        "Die Startprüfung vergleicht die Werkzeuge in LinuxCNC mit sich selbst",
        COMMANDS,
        "        return self._tool_table_snapshot().as_tool_data()\n",
        "        return self._control.tools.tools\n",
    ),
    Mutation(
        "Zu demselben Werkzeug fragt der Dialog zweimal",
        PROGRAM_CHECK,
        "    warned = {wrong.number for wrong in preview.wrong_lengths}\n",
        "    warned = set()\n",
    ),
    Mutation(
        "Ein Werkzeug gilt schon vor seinem G43 als eines ohne Länge",
        RECORDER,
        "        self._tool_noted = True\n        used = UsedTool(",
        "        self._tool_noted = True\n"
        "        if self._compensated and self._tool_offset[2] == 0:\n"
        "            number = max(0, self._tools[0].number)\n"
        "            self._without_length.setdefault(number, UsedTool(number, self.line))\n"
        "        used = UsedTool(",
    ),
    Mutation(
        "Auch ganz oben gilt der Fräser noch als im Werkstück",
        OPERATIONS,
        "if self._run_interrupted and self._stands_on_top:",
        "if False:",
    ),
    Mutation(
        "Ohne Referenz gilt Z als ganz oben",
        OPERATIONS,
        "        if not self._driver.now.all_homed:\n"
        "            return False\n"
        "        return readings",
        "        return readings",
    ),
    Mutation(
        "Nach G91 gilt trotzdem jede Höhe als absolut",
        RECORDER,
        "return bool(self._state.distance_mode == _COUNTS_IN_STEPS)",
        "return False",
    ),
    Mutation(
        "G91 im selben Satz bemerkt niemand",
        PROGRAM_TEXT,
        'is_absolute = not in_steps if mode is None else mode[1] == b"0"',
        "is_absolute = not in_steps",
    ),
    Mutation(
        "Bei der Werkzeuglänge zählen Eilgänge nicht",
        RECORDER,
        "        start = self._tip\n        self._note_length()\n        self._note_sideways",
        '        start = self._tip\n        if motion == "feed":\n            self._note_length()\n'
        "        self._note_sideways",
    ),
    Mutation(
        "Eine Fahrt nur zur Seite verlangt eine Bestätigung wegen der Länge",
        RECORDER,
        ' or self._clears_for_change or self._names_height != "work":',
        " or self._clears_for_change:",
    ),
    Mutation(
        "Nach einem Neustart fährt das Programm von gestern zu tief, und niemand fragt",
        RECORDER,
        "(tool.length_mm != 0 or used.number == 0)",
        "tool.length_mm != 0",
    ),
    Mutation(
        "Laut Steuerung steckt kein Werkzeug, und der Startdialog sagt es nicht",
        PROGRAM_CHECK,
        "        elif used.number == 0 and any(",
        "        elif False and any(",
    ),
    Mutation(
        "Eine negative Länge, die niemand benutzt, fällt nicht auf",
        RECORDER,
        "(tool.length_mm != 0 or used.number == 0)",
        "(tool.length_mm > 0 or used.number == 0)",
    ),
    Mutation(
        "Der Dialog nennt nur das weniger gefährliche Werkzeug",
        PROGRAM_CHECK,
        "tool is not None and tool.number not in named:",
        "tool is not None and not named:",
    ),
    Mutation(
        "Ein vergessenes G43 steht zweimal im Startdialog",
        PROGRAM_CHECK,
        "tool is not None and tool.number not in named:",
        "tool is not None:",
    ),
    Mutation(
        "Von mehreren Werkzeugen ohne Korrektur nennt der Dialog nur das erste",
        PROGRAM_CHECK,
        "    for used in preview.uncompensated:\n",
        "    for used in preview.uncompensated[:1]:\n",
    ),
    Mutation(
        "Ein nur herausgenommenes Werkzeug gilt als benutzt",
        RECORDER,
        "        if not self._tool_noted and not self._clears_for_change:\n",
        "        if not self._tool_noted:\n",
    ),
    Mutation(
        "Ein Werkzeug ohne Länge fällt mit G43 nicht auf",
        RECORDER,
        "        if self._compensated and offset == 0:\n",
        "        if False:\n",
    ),
    Mutation(
        "Zwei Werkzeuge mit negativer Länge gelten als gleich lang",
        RECORDER,
        "        if tool.length_mm != 0 or offset != 0:\n",
        "        if tool.length_mm > 0 or offset != 0:\n",
    ),
    Mutation(
        "Nach einem abgebrochenen Lauf fragt niemand strenger",
        PROGRAM_CHECK,
        "    if situation.run_interrupted and leaves",
        "    if False and leaves",
    ),
    Mutation(
        "Wer nach dem Stopp neu lädt, wird nicht gefragt",
        OPERATIONS,
        "        self._program = _Program(name, path)\n",
        "        self._program = _Program(name, path)\n        self._run_interrupted = False\n",
    ),
    Mutation(
        "Auch ein fertiges Programm gilt als abgebrochen",
        OPERATIONS,
        'self._run_interrupted = run.outcome != "finished"',
        "self._run_interrupted = True",
    ),
    Mutation(
        "Ein Nullpunkt, der vom Start abhängt, fällt nicht auf",
        PROGRAM_CHECK,
        "        if preview.zero_from_start_line is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Jedes G92 verlangt eine Bestätigung",
        RECORDER,
        "counts = abs(stands_at - self._start[axis]) <= _SAME_PLACE_MM",
        "counts = True",
    ),
    Mutation(
        "Ein Programm mit G84 läuft ohne Überwachung des Bereichs",
        PROGRAM_CHECK,
        '{"tool_table_changed", "probing", "tapping", ',
        '{"tool_table_changed", "probing", "tapping", "tapping_cycle", ',
    ),
    Mutation(
        "Ein Feld geht zwischen Vorschauprozess und Service verloren",
        JOB,
        'tapping_cycle_line=document["tapping_cycle_line"],  # type: ignore[arg-type]\n',
        "",
    ),
    Mutation(
        "Der Dialog nennt das letzte Gewinde statt des ersten",
        RECORDER,
        'block.has("g", *_TAPPING_CYCLES) and self._tapping_cycle_line is None:',
        'block.has("g", *_TAPPING_CYCLES):',
    ),
    Mutation(
        "Der Dialog nennt das letzte berechnete Gewinde statt des ersten",
        RECORDER,
        "state.motion_mode in _TAPPING_MODES and self._tapping_cycle_line is None:",
        "state.motion_mode in _TAPPING_MODES:",
    ),
    Mutation(
        "„G[80+7]“ kommt an der Sperre vorbei",
        RECORDER,
        "        if state.motion_mode in _UNFINISHED_MODES:\n",
        "        if False:\n",
    ),
    Mutation(
        "Nach G10 L1 fragt der Dialog zusätzlich nach Längen, die niemand kennt",
        PROGRAM_CHECK,
        "    if preview.tool_table_line is not None:\n        return  # Welche",
        "    if False:\n        return  # Welche",
    ),
    Mutation(
        "Jedes neue Kennwort bringt ein neues Zertifikat mit",
        LAN_SETUP,
        "is_new = not _still_fits(certificate, names)",
        "is_new = True",
    ),
    Mutation(
        "Ein Zertifikat, das bald abläuft, bleibt",
        LAN_SETUP,
        "return stated.returncode == 0 and set(found)",
        "return set(found)",
    ),
    Mutation(
        "Ein Zertifikat für einen anderen Namen bleibt",
        LAN_SETUP,
        " and set(found) == set(names)",
        "",
    ),
    Mutation(
        "Das Lebenszeichen an systemd kommt zu selten",
        LIFESIGN,
        "asyncio.sleep(hangs_after_seconds / 4)",
        "asyncio.sleep(hangs_after_seconds * 4)",
    ),
    Mutation(
        "Die kürzere Frist erreicht systemd nicht",
        LIFESIGN,
        'limit = f"WATCHDOG_USEC={hangs_after_seconds * 1_000_000:.0f}\\n"',
        'limit = ""',
    ),
    Mutation(
        "Nach einem Fehler schweigt das Lebenszeichen, und systemd beendet einen gesunden Service",
        LIFESIGN,
        '                _LOGGER.warning("systemd nimmt kein Lebenszeichen an: %s", error)\n',
        "                raise error\n",
    ),
    Mutation(
        "Der Service gibt systemd gar kein Lebenszeichen",
        APP,
        "    lifesigns = asyncio.create_task(give_lifesigns())\n",
        "    lifesigns = asyncio.create_task(asyncio.sleep(0))\n",
    ),
    Mutation(
        "Ein Name statt einer Adresse hält den Service 10 s auf",
        NETWORK_ACCESS,
        "        IPv4Address(address)\n",
        "        str(address)\n",
    ),
    Mutation(
        "Das Netz öffnet sich erst nach 50 Minuten",
        STATUS_STREAM,
        "_NETWORK_RETRY_SECONDS = 30.0",
        "_NETWORK_RETRY_SECONDS = 3000.0",
    ),
    Mutation(
        "Eine auslaufende Spindel gilt als Ruhe",
        STATUS_STREAM,
        '    return spindle.get("at_rest") is False\n',
        "    return False\n",
    ),
    Mutation(
        "Eine eingeschaltete Spindel ohne Messwert gilt als Ruhe",
        STATUS_STREAM,
        ' or spindle.get("direction") != "stopped":',
        ":",
    ),
    Mutation(
        "Auch ein Fenster ohne Anmeldung gilt als Bildschirm mit „Stopp“",
        STATUS_STREAM,
        'if session.role == "operator" and session.heard_at > silent\n',
        "if session.heard_at > silent\n",
    ),
    Mutation(
        "Ein eingefrorenes Fenster gilt als Bildschirm mit „Stopp“",
        STATUS_STREAM,
        'if session.role == "operator" and session.heard_at > silent\n',
        'if session.role == "operator"\n',
    ),
    Mutation(
        "Nach zehn Sekunden gilt jedes Fenster als eingefroren",
        STATUS_STREAM,
        "            session.heard_at = time.monotonic()\n",
        "",
    ),
    Mutation(
        "Auf voller Platte bekommt der Bildschirm keinen neuen Schlüssel",
        ACCESS_KEY,
        "        if _IN_MEMORY.stat().st_uid == os.geteuid():\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein Entwickler benutzt den Schlüsselordner des Dienstes",
        ACCESS_KEY,
        "        if _IN_MEMORY.stat().st_uid == os.geteuid():\n",
        "        if _IN_MEMORY.stat().st_uid >= 0:\n",
    ),
    Mutation(
        "Die Fahrt nach oben vor dem Wechsel verlangt eine Bestätigung",
        RECORDER,
        "            self._approach.lift_for_change()\n",
        "",
    ),
    Mutation(
        "Auch ganz oben fragt der Dialog, ob der Fräser frei steht",
        RECORDER,
        "Approach(on_top=start.position_mm[2] > -_ON_TOP_MM)",
        "Approach()",
    ),
    Mutation(
        "Knapp unter dem oberen Ende gilt der Fräser als frei",
        RECORDER,
        "_ON_TOP_MM: Final = 0.01",
        "_ON_TOP_MM: Final = 1.0",
    ),
    Mutation(
        "Losfahren in der Tiefe bemerkt niemand",
        RECORDER,
        '        self._follow_approach([end], is_rapid=motion == "rapid", is_probe=is_probe)\n',
        "",
    ),
    Mutation(
        "Losfahren mit einem Bogen in der Tiefe bemerkt niemand",
        RECORDER,
        "        self._follow_approach(points, is_rapid=False, is_arc=True)\n",
        "",
    ),
    Mutation(
        "Losfahren mit einem vollen Kreis in der Tiefe bemerkt niemand",
        RECORDER,
        "is_rapid=False, is_arc=True)",
        "is_rapid=False)",
    ),
    Mutation(
        "G87 und G88 fahren seitwärts aus der Bohrung, und niemand sperrt sie",
        RECORDER,
        '        if block.has("g", *_UNFINISHED_CYCLES):\n',
        "        if False:\n",
    ),
    Mutation(
        "Gewinde ohne Kopplung bestätigt niemand",
        RECORDER,
        'if block.has("g", *_TAPPING_CYCLES) and',
        "if False and",
    ),
    Mutation(
        "Die gefährlichen Bohrzyklen gelten als harmlose Zeilen",
        PROGRAM_TEXT,
        "8[0-3569]",
        "8\\d",
    ),
    Mutation(
        "Dass eine Werkzeuglänge nicht zählt, sagt niemand",
        RECORDER,
        "            self._uncompensated.setdefault(used.number, used)\n",
        "            pass\n",
    ),
    Mutation(
        "Unter G20 steht der Vorschub 25-mal zu klein da",
        READINGS,
        "25.4 if _INCHES in stat.gcodes[1:] else 1.0",
        "1.0",
    ),
    Mutation(
        "In Zeile 200 steht der Vorschub 25-mal zu groß da",
        READINGS,
        "_INCHES in stat.gcodes[1:]",
        "_INCHES in stat.gcodes",
    ),
    Mutation(
        "Die Meldung nennt M61 statt der Knöpfe, und das Werkzeug fährt mit der alten Länge",
        TOOL_DATA,
        "unter „Werkzeuge“ angeben, was wirklich in der Spindel steckt",
        "in MDI M61 mit der richtigen Nummer eingeben",
    ),
    Mutation(
        "Wer sich im Namen vertut, liest JSON",
        STATUS_STREAM,
        'if "text/html" in request.headers.get("Accept", ""):',
        "if False:",
    ),
    Mutation(
        "Wer sich ohne Verschlüsselung im Namen vertut, liest JSON",
        STATUS_STREAM,
        'if "text/html" in request.headers.get("Accept", ""):',
        'if request.headers.get("Sec-Fetch-Dest") == "document":',
    ),
    Mutation(
        "Großbuchstaben im Namen der Freigabe sperren alle Beobachter aus",
        ACCESS,
        "tuple(name.lower() for name in names)",
        "tuple(names)",
    ),
    Mutation(
        "Ein Schlüssel, der einem anderen Konto gehört, gilt",
        ACCESS_KEY,
        "status.st_uid != os.geteuid() or ",
        "",
    ),
    Mutation(
        "Nach einem gescheiterten Schreiben bleibt der Schlüssel in einer Zwischendatei liegen",
        ACCESS_KEY,
        ("    finally:\n        temporary.unlink(missing_ok=True)\n"),
        ("    finally:\n        pass\n"),
    ),
    Mutation(
        "Ohne Kennung des Rechnerstarts gilt ein Schlüssel für immer",
        ACCESS_KEY,
        "return secrets.token_hex(16)  # Dann",
        'return "unbekannt"  # Dann',
    ),
    Mutation(
        "Die Startseite leitet nicht weiter",
        ACCESS_KEY,
        '<meta http-equiv="refresh"',
        '<meta name="refresh"',
    ),
    Mutation(
        "Nach einem Neustart des Service ist der Port im Netz noch belegt",
        NETWORK_ACCESS,
        "            self.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n",
        "",
    ),
    Mutation(
        "OpenSSL fragt im Terminal nach dem Kennwort des Zertifikats",
        NETWORK_ACCESS,
        'load_cert_chain(certificate, password="")',
        "load_cert_chain(certificate)",
    ),
    Mutation(
        "Der Zugang im Netz bleibt beim Ende offen",
        STATUS_STREAM,
        "            network.server.close()\n",
        "",
    ),
    Mutation(
        "Solange die Freigabe gelesen wird, weist der Service den Bildschirm der Maschine ab",
        STATUS_STREAM,
        ("        self._local.listen_on(self.bound_port)\n        await self._start_network()\n"),
        ("        await self._start_network()\n        self._local.listen_on(self.bound_port)\n"),
    ),
    Mutation(
        "Die Regeln für Inhalte verbieten der Oberfläche ihre Verbindung",
        STATUS_STREAM,
        "connect-src 'self'; ",
        "",
    ),
    Mutation(
        "Eigene Zeilen mit fremder Kodierung: Die Meldung nennt die Datei nicht",
        CUSTOM_HAL,
        "except (OSError, UnicodeDecodeError) as error:",
        "except OSError as error:",
    ),
    Mutation(
        "Die Datei der Freigabe aus der Kommandozeile gilt nicht",
        APP,
        ("                arguments.ui_directory,\n                arguments.lan_access_config,\n"),
        "                arguments.ui_directory,\n",
    ),
    Mutation(
        "Die Aktivierung nennt die Ursache nicht mehr",
        APP,
        'cause = f" {error}" if isinstance(error, SimulatorRuntimeError) else ""',
        'cause = ""',
    ),
    Mutation(
        "Der Zugang im Netz ist nie angeschlossen",
        APP,
        "        open_network=lambda: load_network_access(lan_access_config_path),\n",
        "",
    ),
    Mutation(
        "Dasselbe falsche Kennwort zählt jedes Mal",
        NETWORK_ACCESS,
        "            if fingerprint in self._wrong:\n",
        "            if False:\n",
    ),
    Mutation(
        "Ein Umlaut, den das Gerät anders schreibt, macht das Kennwort falsch",
        NETWORK_ACCESS,
        'unicodedata.normalize("NFC", password).encode(',
        "password.encode(",
    ),
    Mutation(
        "Wer rät, füllt den Speicher des Rechners",
        NETWORK_ACCESS,
        (
            "            if len(self._wrong) >= _REMEMBERED_MISTAKES:\n"
            "                self._wrong.clear()\n"
        ),
        "",
    ),
    Mutation(
        "Ein Kennwort endet mit einem Leerzeichen, und niemand kommt hinein",
        NETWORK_ACCESS,
        "    if password != password.strip():\n",
        "    if False:\n",
    ),
    Mutation(
        "Fehlt beim Hochfahren die Adresse, bleibt das Netz für immer zu",
        STATUS_STREAM,
        (
            '        if self._network_state["state"] == "failed":\n'
            "            await self._start_network()\n"
        ),
        "        return\n",
    ),
    Mutation(
        "Der gestörte Zugang meldet sich alle 30 s neu",
        STATUS_STREAM,
        ("        if state == self._network_state:\n            return\n"),
        "",
    ),
    Mutation(
        "Ob andere zusehen, erfährt der Bildschirm erst nach dem Neuladen",
        STATUS_STREAM,
        '                session.outbox.grant({"role": session.role, "network": state})\n',
        "                pass\n",
    ),
    Mutation(
        "Nach einem Fehler hält der Service den Port im Netz selbst belegt",
        STATUS_STREAM,
        (
            "        except Exception:\n"
            "            listener.close()\n"
            "            await runner.cleanup()\n"
            "            raise\n"
        ),
        ("        except Exception:\n            raise\n"),
    ),
    Mutation(
        "Volle Platte nach einem Neustart: Der Service startet nicht",
        ACCESS_KEY,
        "        if stored is None:\n            raise",
        "        if True:\n            raise",
    ),
    Mutation(
        "Volle Platte nach einem Absturz: Die richtige Startseite gilt nicht",
        ACCESS_KEY,
        "        if not is_there:\n            _write(page, text)\n",
        "        _write(page, text)\n",
    ),
    Mutation(
        "Volle Platte: Die Maschine verliert ihren Bildschirm",
        APP,
        "        except AccessKeyError as error:\n            # SAFETY",
        "        except ZeroDivisionError as error:\n            # SAFETY",
    ),
    Mutation(
        "Ein ungültiges aktives Profil kostet die Maschine ihren Bildschirm",
        APP,
        "    except ProfileValidationError as error:\n        if name == _UNKNOWN",
        "    except ZeroDivisionError as error:\n        if name == _UNKNOWN",
    ),
    Mutation(
        "Eine fehlende Profildatei kostet die Maschine ihren Bildschirm",
        APP,
        "    except ProfileStoreError as error:\n        failure = error\n",
        "    except ZeroDivisionError as error:\n        failure = error\n",
    ),
    Mutation(
        "Der Platzhalter für ein kaputtes Profil trägt den Namen eines anderen",
        APP,
        "        runtime_name=name,\n",
        "",
    ),
    Mutation(
        "Fehlt die Datei des aktiven Profils, startet still ein anderes",
        PROFILE_MANAGER,
        "        return active if isinstance(active, str) else None\n",
        "        return active if active and self._path_for(str(active)).is_file() else None\n",
    ),
    Mutation(
        "Ist der Vermerk über das aktive Profil weg, startet still das erste",
        PROFILE_MANAGER,
        '        if known and state["from_file"] is None and not is_the_same:\n',
        "        if False:\n",
    ),
    Mutation(
        "Einen beschädigten Vermerk über das aktive Profil kann niemand reparieren",
        PROFILE_MANAGER,
        "        except ProfileStoreError:\n            return dict(_NOTHING_KNOWN)\n",
        "        except ZeroDivisionError:\n            raise\n",
    ),
    Mutation(
        "Nach einem beschädigten Vermerk lässt sich das richtige Profil überschreiben",
        PROFILE_MANAGER,
        "        except ProfileStoreError:\n            return dict(_NOTHING_KNOWN)\n",
        "        except ProfileStoreError:\n"
        '            return dict(_NOTHING_KNOWN) | {"drafts": self._names()}\n',
    ),
    Mutation(
        "Beim ersten Start gilt ein Profil, dessen Warnungen niemand gelesen hat",
        PROFILE_MANAGER,
        "        if warnings:\n            self._write_state(",
        "        if False:\n            self._write_state(",
    ),
    Mutation(
        "Ist der Entwurf geändert, zählt beim nächsten Start trotzdem die Datei",
        PROFILE_MANAGER,
        '        if state["active"] is not None or set(known).isdisjoint(state["drafts"]):\n',
        "        if True:\n",
    ),
    Mutation(
        "Wer die Datei berichtigt, bestätigt trotzdem den Entwurf davor",
        PROFILE_MANAGER,
        '        if state["from_file"] == name:\n',
        "        if False:\n",
    ),
    Mutation(
        "Dass die Datei anders lautet als der Entwurf, sagt niemand",
        PROFILE_MANAGER,
        "        if self.read(name) == _in_time(first, _text_of):\n",
        "        if True:\n",
    ),
    Mutation(
        "Dass eine ganz andere Datei nicht zählt, sagt niemand",
        PROFILE_MANAGER,
        '            return f"{_NOBODY_CHOSE} {first} zählt nicht, '
        'denn es gibt schon andere Entwürfe."\n',
        "            return _NOBODY_CHOSE\n",
    ),
    Mutation(
        "Auch einen geänderten Entwurf ersetzt beim nächsten Start die Datei",
        PROFILE_MANAGER,
        ' and origin.get("sha256") == self._digest(name)\n',
        "\n",
    ),
    Mutation(
        "Wer beim Installieren sein Profil nicht nennt, bekommt den Simulator",
        PROFILE_MANAGER,
        '        if state["from_file"] == name:\n',
        '        if state["from_file"] is not None:\n',
    ),
    Mutation(
        "Nennt beim Start niemand ein Profil, gilt der Simulator statt des Entwurfs",
        PROFILE_MANAGER,
        "            return _NOBODY_CHOSE\n        name = profile_name_of(first)\n",
        "            return None\n        name = profile_name_of(first)\n",
    ),
    Mutation(
        "„Steuerung neu starten“ übersieht, dass jemand die Datei berichtigt hat",
        APP,
        "        if profile.obstacle is None:\n            with suppress(ProfileStoreError):",
        "        if True:\n            with suppress(ProfileStoreError):",
    ),
    Mutation(
        "Nach einem Neustart gilt ungefragt, was der Speicher inzwischen nennt",
        APP,
        "                if self._is_settled():\n",
        "                if False:\n",
    ),
    Mutation(
        "Eine klemmende Platte hält den Neustart auf",
        APP,
        "asyncio.wait_for(looking, _LOOKS_AGAIN_FOR_SECONDS)",
        "asyncio.wait_for(looking, None)",
    ),
    Mutation(
        "Ist die Ablage beschädigt, sagt nach „Steuerung neu starten“ niemand, was fehlt",
        APP,
        "            with suppress(ProfileStoreError):  # Dann nennt",
        "            with suppress(KeyError):  # Dann nennt",
    ),
    Mutation(
        "Lässt sich nicht nachsehen, was gilt, startet die Steuerung mit den alten Werten",
        APP,
        "            profile = replace(profile, obstacle=_NOBODY_KNOWS_WHAT_COUNTS)\n",
        "            pass\n",
    ),
    Mutation(
        "„--check“ verschweigt, dass die Steuerung danach ausbleibt",
        APP,
        "        for reason in store.what_is_undecided(first_profile):\n",
        "        for reason in ():\n",
    ),
    Mutation(
        "Der Dienst weiß nicht, welche Datei zum Programm gehört",
        APP,
        "ProfileStore(program_file=_default_profile_path(), is_by_hand=is_by_hand)",
        'ProfileStore(program_file=Path("sim.toml"), is_by_hand=is_by_hand)',
    ),
    Mutation(
        "Dass jemand selbst gestartet hat, erfährt die Ablage nicht",
        APP,
        "is_by_hand=is_by_hand)",
        "is_by_hand=False)",
    ),
    Mutation(
        "Dass jemand selbst gestartet hat, geht unterwegs verloren",
        APP,
        "            is_by_hand,\n",
        "            False,\n",
    ),
    Mutation(
        "Ein Update fragt nach einer Datei, die niemand genannt hat",
        APP,
        "            _check(arguments.profile)\n",
        "            _check(arguments.profile or _default_profile_path())\n",
    ),
    Mutation(
        "„--check“ weiß nicht, welche Datei zum Programm gehört",
        APP,
        "    store = ProfileStore(program_file=_default_profile_path())\n    active",
        "    store = ProfileStore()\n    active",
    ),
    Mutation(
        "Endet der Service mitten im Aktivieren, gilt es als gescheitert",
        APP,
        "            return  # Welches gelten soll, fragt dann der nächste Start.\n",
        "            on_failed()\n            return\n",
    ),
    Mutation(
        "Ist das aktive Profil verloren, sagt niemand, dass auch die Datei geändert ist",
        APP,
        'obstacle=obstacle if question is None else f"{obstacle}\\n{question}"',
        "obstacle=obstacle",
    ),
    Mutation(
        "Nach dem Neustart mit der berichtigten Datei gilt sie noch als nicht aktiv",
        APP,
        "        if ready and had_none:\n",
        "        if False:\n",
    ),
    Mutation(
        "Was aus einer Aktivierung wurde, erfährt nur, wer in der Ansicht geblieben ist",
        APP,
        '        if state != "starting":\n',
        "        if False:\n",
    ),
    Mutation(
        "Die Meldung zu einer Aktivierung nennt den Grund nicht",
        APP,
        '            told = f"{text} {message}" if message is not None else text\n',
        "            told = text\n",
    ),
    Mutation(
        "Dass zu einem aktiven Profil etwas zu sagen ist, wiegt nichts",
        APP,
        '        severity = "error" if message is not None else severity\n',
        "",
    ),
    Mutation(
        "Mit einer geänderten Datei startet der Dienst, als wäre nichts",
        APP,
        "        if question is None:\n            return profile\n",
        "        return profile\n",
    ),
    Mutation(
        "Ein von Hand geändertes Profil gilt nach dem nächsten Einschalten ohne ein Wort",
        PROFILE_MANAGER,
        "        if self._is_changed_by_hand(state):\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein geänderter Kommentar im aktiven Profil hält die Maschine an",
        PROFILE_MANAGER,
        'content is not None and _digest_of_values(content) != in_force["sha256"]',
        'content is not None and _sha256(content) != in_force["sha256"]',
    ),
    Mutation(
        "Eine neue Warnung nach einem Update steht nur unter „Diagnose“",
        PROFILE_MANAGER,
        "        if unseen:\n            # SAFETY: A new version",
        "        if False:\n            # SAFETY: A new version",
    ),
    Mutation(
        "Bestätigte Warnungen sind beim nächsten Start vergessen",
        PROFILE_MANAGER,
        '        "confirmed": sorted(warning.id for warning in warnings),\n',
        '        "confirmed": [],\n',
    ),
    Mutation(
        "Eine Ablage von davor merkt sich nie, was gilt",
        PROFILE_MANAGER,
        '        if is_settled and state["active"] is not None and not is_complete:\n',
        "        if False:\n",
    ),
    Mutation(
        "Verglichen wird das geänderte Profil mit sich selbst",
        PROFILE_MANAGER,
        '        text = self._activated_text(state) if name == state["active"] else None\n',
        "        text = self.read(name)\n",
    ),
    Mutation(
        "Der Text eines Profils, das nicht gilt, kommt als der aktivierte",
        PROFILE_MANAGER,
        '        text = self._activated_text(state) if name == state["active"] else None\n',
        "        text = self._activated_text(state)\n",
    ),
    Mutation(
        "Beim Aktivieren hebt niemand den Text auf",
        PROFILE_MANAGER,
        '        "text": content.decode("utf-8", errors="replace"),\n',
        '        "text": None,\n',
    ),
    Mutation(
        "Ohne Vermerk gilt jede Warnung als bestätigt",
        PROFILE_MANAGER,
        'confirmed = in_force["confirmed"] if isinstance(in_force, Mapping) else []\n',
        'if in_force is None:\n            return []\n        confirmed = in_force["confirmed"]\n',
    ),
    Mutation(
        "Als gelesen gilt, was beim Fertigwerden in der Datei steht",
        PROFILE_MANAGER,
        "lambda: self._mark_active(name, stand), self._give_up",
        "lambda: self._mark_active(name, None), self._give_up",
    ),
    Mutation(
        "Die Liste verschweigt, dass jemand das aktive Profil geändert hat",
        PROFILE_MANAGER,
        "is_active, is_changed, is_missing, version)",
        "is_active, False, is_missing, version)",
    ),
    Mutation(
        "Jedes Profil der Liste heißt von Hand geändert",
        PROFILE_MANAGER,
        "is_changed = is_active and not is_missing and self._is_changed_by_hand(state)",
        "is_changed = not is_missing and self._is_changed_by_hand(state)",
    ),
    Mutation(
        "Ein Profil, das schon einmal galt, lässt sich löschen",
        PROFILE_MANAGER,
        'self._require_existing(name), self._state()\n        if name not in state["drafts"]:\n',
        "self._require_existing(name), self._state()\n        if False:\n",
    ),
    Mutation(
        "Ein Entwurf ist weg, während die Steuerung mit ihm startet",
        PROFILE_MANAGER,
        'raise ProfileStoreError("Das Profil wird gerade aktiviert.", reason="busy")\n'
        "            self._store.delete(name, seen)\n",
        "pass\n            self._store.delete(name, seen)\n",
    ),
    Mutation(
        "Ein neues Profil startet mit der alten Werkzeugtabelle",
        APP,
        "        if self._session.commands.is_saving_tools:\n",
        "        if False:\n",
    ),
    Mutation(
        "„Steuerung neu starten“ startet mit den alten Werten, obwohl die Datei geändert ist",
        APP,
        "                if self._is_settled():\n",
        "                if True:\n",
    ),
    Mutation(
        "Dass ein Aktivieren gescheitert ist, erfährt die Ablage nicht",
        APP,
        "await asyncio.wait_for(_in_own_thread(on_failed), _WAITS_FOR_THE_DISK_SECONDS)",
        "pass",
    ),
    Mutation(
        "Eine klemmende Platte verschweigt, dass das Aktivieren gescheitert ist",
        APP,
        "asyncio.wait_for(_in_own_thread(on_failed), _WAITS_FOR_THE_DISK_SECONDS)",
        "asyncio.wait_for(_in_own_thread(on_failed), None)",
    ),
    Mutation(
        "Wer die Datei berichtigt hat, bestätigt trotzdem die alten Werte",
        PROFILE_MANAGER,
        "        if corrected is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Gilt schon ein Profil, sperrt eine geänderte Datei vom Start jeden Wechsel",
        PROFILE_MANAGER,
        'if file is None or not (self._awaits_a_decision or self._state()["active"] is None):',
        "if file is None:",
    ),
    Mutation(
        "Eine gelöschte Datei vom Start sperrt das Aktivieren",
        PROFILE_MANAGER,
        "_bytes_in_time(file.path) not in (file.content, None) else None",
        "_bytes_in_time(file.path) != file.content else None",
    ),
    Mutation(
        "Aktiv wird, was gerade gespeichert ist, und nicht, was jemand geprüft hat",
        PROFILE_MANAGER,
        "        if self._store.read(name) != content:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine Datei in fremder Kodierung gilt als unverändert",
        PROFILE_MANAGER,
        "        return path.read_bytes()\n    except OSError:\n",
        '        return path.read_text(encoding="utf-8").encode()\n'
        "    except (OSError, UnicodeDecodeError):\n",
    ),
    Mutation(
        "An einer Datei in fremder Kodierung scheitert der Start",
        PROFILE_MANAGER,
        "        except UnicodeDecodeError as error:\n",
        "        except ZeroDivisionError as error:\n",
    ),
    Mutation(
        "Gefragt wird nur beim ersten Start mit der geänderten Datei",
        PROFILE_MANAGER,
        "bool(reasons)\n",
        'bool(reasons)\n            self._write_state(**state | {"settled_file": file.record})\n',
    ),
    Mutation(
        "Speichert jemand einen Entwurf, ist vergessen, was in der Datei vom Start stand",
        PROFILE_MANAGER,
        '"settled_file": settled_file or before["settled_file"]',
        '"settled_file": settled_file',
    ),
    Mutation(
        "Ist die Platte voll, startet die Steuerung nach einem Update nicht",
        PROFILE_MANAGER,
        "            with suppress(ProfileStoreError):\n                "
        'self._write_state(**state | {"settled_file": now, "in_force": stand})\n',
        "            if True:\n                self._write_state(**state | "
        '{"settled_file": now, "in_force": stand})\n',
    ),
    Mutation(
        "Auch nach dem Neustart gilt die Datei noch als geändert",
        PROFILE_MANAGER,
        "            self._first = self._look_at(first)\n",
        "            self._first = self._first or self._look_at(first)\n",
    ),
    Mutation(
        "Eine geänderte Datei vom Start fällt nicht auf",
        PROFILE_MANAGER,
        '        return file.digest != settled["sha256"]\n',
        "        return False\n",
    ),
    Mutation(
        "Ist beim Start eine Datei genannt, die es nicht gibt, gilt still das alte Profil",
        PROFILE_MANAGER,
        '        if settled is None or settled["path"] != file.place:\n            return True\n',
        '        if settled is None or settled["path"] != file.place:\n            '
        "return file.content is not None\n",
    ),
    Mutation(
        "Fehlt die Datei auf einmal, startet die Steuerung still mit den alten Werten",
        PROFILE_MANAGER,
        '            return not settled["is_missing"]\n',
        "            return False\n",
    ),
    Mutation(
        "Wer die Datei nach dem Installieren löscht, muss bei jedem Start entscheiden",
        PROFILE_MANAGER,
        '            return not settled["is_missing"]\n',
        "            return True\n",
    ),
    Mutation(
        "Geht der Stick wieder ab, ist die offene Frage vergessen",
        PROFILE_MANAGER,
        "        elif file.is_named and file.content is not None and before is not None:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Wer eine andere Datei nennt und es sich anders überlegt, muss trotzdem entscheiden",
        PROFILE_MANAGER,
        'before["is_missing"] and before["path"] != file.place',
        "False",
    ),
    Mutation(
        "Kommt der Stick unverändert zurück, gilt die Datei als geändert",
        PROFILE_MANAGER,
        "        is_known = self.content is None and before is not None and "
        'before["path"] == self.place\n',
        "        is_known = False\n",
    ),
    Mutation(
        "Ein Datenträger, der nicht antwortet, hält den ganzen Service auf",
        PROFILE_MANAGER,
        "found.result(_WAITS_FOR_THE_FILE_SECONDS)",
        "found.result()",
    ),
    Mutation(
        "Beim allerersten Start wartet der Service ohne Ende auf die Datei",
        PROFILE_MANAGER,
        "        warnings, text = _in_time(\n            source, lambda path: "
        "(load_profile(path).warnings, _text_of(path))\n        )\n",
        "        warnings, text = load_profile(source).warnings, _text_of(source)\n",
    ),
    Mutation(
        "Gibt es schon einen Entwurf, wartet der Start ohne Ende auf die Datei",
        PROFILE_MANAGER,
        "_in_time(first, _text_of)",
        "_text_of(first)",
    ),
    Mutation(
        "Beim Aktivieren wartet der Service ohne Ende auf die Datei",
        PROFILE_MANAGER,
        "_bytes_in_time(file.path) not in",
        "_bytes_if_there(file.path) not in",
    ),
    Mutation(
        "Fehlt die Datei, sagt niemand, dass sie nur wieder da sein muss",
        PROFILE_MANAGER,
        '            return "Ist sie wieder da, sieht „Steuerung neu starten“ noch einmal nach."\n',
        '            return ""\n',
    ),
    Mutation(
        "Trägt jemand das geltende Profil in die Datei ein, zählt danach noch der alte Stand",
        PROFILE_MANAGER,
        "            now = file.record(before)\n",
        "            now = before or file.record(before)\n",
    ),
    Mutation(
        "Ein Kommentar in der Datei hält die Steuerung auf",
        PROFILE_MANAGER,
        '        values = _with_plain_numbers(tomllib.loads(content.decode("utf-8")))\n '
        "       content = json.dumps(values, sort_keys=True, default=str).encode()\n",
        "        pass\n",
    ),
    Mutation(
        "Ob in der Datei noch ein TODO steht, ist gleich",
        PROFILE_MANAGER,
        'is_unfinished = b"TODO" in self.content',
        "is_unfinished = False",
    ),
    Mutation(
        "320 und 320.0 gelten als verschieden",
        PROFILE_MANAGER,
        '_with_plain_numbers(tomllib.loads(content.decode("utf-8")))',
        'tomllib.loads(content.decode("utf-8"))',
    ),
    Mutation(
        "„true“ und „1“ gelten in der Datei als gleich",
        PROFILE_MANAGER,
        "float(value) if type(value) is int else value",
        "float(value) if isinstance(value, int) else value",
    ),
    Mutation(
        "Stehen die Abschnitte der Datei anders herum, bleibt die Steuerung aus",
        PROFILE_MANAGER,
        "sort_keys=True, ",
        "",
    ),
    Mutation(
        "Ein TODO in einem Kommentar hält die Steuerung auf, obwohl jeder Wert gilt",
        PROFILE_MANAGER,
        "        return self.content is not None and _digest_of_values(self.content) "
        "== _digest_of_values(\n            values\n        )\n",
        "        return self.digest == _digest_of_values(values)\n",
    ),
    Mutation(
        "Den Inhalt der geänderten Datei muss jemand abtippen",
        PROFILE_MANAGER,
        "                    *([self._offer(file)] if is_about_the_file else []),\n",
        "",
    ),
    Mutation(
        "Auch wo es nicht um die Datei geht, liegt sie als Entwurf da",
        PROFILE_MANAGER,
        "if is_about_the_file else []",
        "if True else []",
    ),
    Mutation(
        "Jede Berichtigung der Datei legt einen weiteren Entwurf an",
        PROFILE_MANAGER,
        '        name = state["from_file"]\n        if name is None or',
        "        name = None\n        if name is None or",
    ),
    Mutation(
        "Der Inhalt der Datei überschreibt einen Entwurf, an dem jemand arbeitet",
        PROFILE_MANAGER,
        "            name = _free_name(wanted, known)",
        '            name = f"{wanted}-2"',
    ),
    Mutation(
        "Kommt ein Entwurf dazu, liegt der Inhalt der Datei bei jedem Start noch einmal da",
        PROFILE_MANAGER,
        "name = self._same_as(file) or self._draft_of(file)",
        "name = self._draft_of(file)",
    ),
    Mutation(
        "Jeder Wechsel zwischen Maschine und Simulator kostet Werkzeuge und Nullpunkte",
        PROFILE_MANAGER,
        "        for name in sorted(self._names(), key",
        '        for name in sorted(self._state()["drafts"], key',
    ),
    Mutation(
        "Von zwei gleichen Profilen nennt die Frage nicht das mit dem Namen der Datei",
        PROFILE_MANAGER,
        "key=lambda name: (name != file.path.stem.lower(), name)",
        "key=str",
    ),
    Mutation(
        "Ein Profil, das schon galt, heißt in der Frage ein Entwurf",
        PROFILE_MANAGER,
        "            is_draft = self.descriptor(name).draft\n",
        "            is_draft = True\n",
    ),
    Mutation(
        "Der Inhalt der Datei landet im Entwurf aus einer anderen mit ähnlichem Namen",
        PROFILE_MANAGER,
        're.fullmatch(rf"{wanted}(-\\d+)?", name) is None',
        "not name.startswith(wanted)",
    ),
    Mutation(
        "Der Entwurf aus der Datei heißt nach einer ganz anderen",
        PROFILE_MANAGER,
        're.fullmatch(rf"{wanted}(-\\d+)?", name) is None',
        "False",
    ),
    Mutation(
        "Ohne Platz für den Entwurf steht da, das aktive Profil sei kaputt",
        PROFILE_MANAGER,
        '        except ProfileStoreError as error:\n            return f"Der Inhalt',
        '        except ZeroDivisionError as error:\n            return f"Der Inhalt',
    ),
    Mutation(
        "Berichtigt jemand die Datei noch einmal, bestätigt er im Entwurf die alten Werte",
        PROFILE_MANAGER,
        'if file is None or not (self._awaits_a_decision or self._state()["active"] is None):',
        'if file is None or self._state()["active"] is not None:',
    ),
    Mutation(
        "Dass ein Aktivieren begonnen hat, steht nirgends",
        PROFILE_MANAGER,
        '        self._write_state(**state | {"activating": name})\n',
        "        pass\n",
    ),
    Mutation(
        "Ein abgebrochenes Aktivieren fällt beim nächsten Start nicht auf",
        PROFILE_MANAGER,
        "        if begun is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Auch nach einem Erfolg heißt es, das Aktivieren sei nicht zu Ende gekommen",
        PROFILE_MANAGER,
        "            settled_file=settled,\n            activating=None,\n",
        "            settled_file=settled,\n",
    ),
    Mutation(
        "Scheitert das nächste Aktivieren, ist das abgebrochene vergessen",
        PROFILE_MANAGER,
        '{"activating": self._interrupted}',
        '{"activating": None}',
    ),
    Mutation(
        "Speichert jemand einen Entwurf, ist das abgebrochene Aktivieren vergessen",
        PROFILE_MANAGER,
        'before["activating"] if activating is ... else activating',
        "None if activating is ... else activating",
    ),
    Mutation(
        "Ein abgelehntes Aktivieren gilt als abgebrochen",
        PROFILE_MANAGER,
        "            if not is_accepted:\n",
        "            if False:\n",
    ),
    Mutation(
        "Galt noch gar kein Profil, fragt der nächste Start nach einem abgebrochenen",
        PROFILE_MANAGER,
        "            settled_file=first.record(None),\n            activating=None,\n",
        "            settled_file=first.record(None),\n",
    ),
    Mutation(
        "Ist die Ablage beschädigt, lässt sich nichts mehr aktivieren",
        PROFILE_MANAGER,
        "        except ProfileStoreError:\n            return  # Nach einem Abbruch",
        "        except ZeroDivisionError:\n            return  # Nach einem Abbruch",
    ),
    Mutation(
        "Nach einem Update bleibt die Steuerung aus, obwohl der Dienst nur den Simulator nennt",
        PROFILE_MANAGER,
        '(settled is None or settled["path"] is None)',
        '(settled is not None and settled["path"] is None)',
    ),
    Mutation(
        "Was jemand vor dem Update in der Datei geändert hat, sagt niemand",
        PROFILE_MANAGER,
        '        if settled is None or settled["path"] != file.place:\n            return True\n',
        "        if settled is None:\n            return False\n        if "
        'settled["path"] != file.place:\n            return True\n',
    ),
    Mutation(
        "Ein neuer Simulator gilt als Änderung an der Fräse",
        PROFILE_MANAGER,
        "        if is_as_before and (file.content",
        "        if False and (file.content",
    ),
    Mutation(
        "Wird aus der mitgelieferten Datei von Hand eine für die Karte, fragt niemand",
        PROFILE_MANAGER,
        "is_as_before and (file.content is None or _is_for_the_simulator(file.content))",
        "is_as_before",
    ),
    Mutation(
        "Auch wenn jemand entschieden hat, bleibt die Steuerung aus",
        PROFILE_MANAGER,
        "            settled = self._first.record(settled)\n",
        "            pass\n",
    ),
    Mutation(
        "Was jemand kurz vor dem Aktivieren in der Datei ändert, gilt als gelesen",
        PROFILE_MANAGER,
        "settled = self._first.record(settled)",
        "settled = self._look_at(self._first.path).record(settled)",
    ),
    Mutation(
        "Ein Profil lässt sich speichern, aber nicht mehr aktivieren",
        PROFILE_MANAGER,
        "MAX_PROFILE_BYTES: Final[int] = 256 * 1024\n",
        "MAX_PROFILE_BYTES: Final[int] = 1000 * 1024\n",
    ),
    Mutation(
        "Auch wenn die Datei lautet wie das Profil, bleibt die Steuerung aus",
        PROFILE_MANAGER,
        "        if in_force is not None and file.says(in_force):\n",
        "        if False:\n",
    ),
    Mutation(
        "Wer den Simulator zum zweiten Mal nennt, bewegt still die echte Maschine",
        PROFILE_MANAGER,
        "        if self._is_by_hand and moves_a_machine and not self._has_decided:\n",
        "        if False:\n",
    ),
    Mutation(
        "Wer von Hand gestartet hat, muss nach jedem Ausfall wieder entscheiden",
        PROFILE_MANAGER,
        "moves_a_machine and not self._has_decided",
        "moves_a_machine",
    ),
    Mutation(
        "Von Hand gestartet, hält auch ein Simulator den anderen auf",
        PROFILE_MANAGER,
        "self._is_by_hand and moves_a_machine and",
        "self._is_by_hand and",
    ),
    Mutation(
        "Wer täglich von Hand startet, erfährt nicht, wie es ohne die Frage geht",
        APP,
        "        if store.asks_only_by_hand:\n",
        "        if False:\n",
    ),
    Mutation(
        "Nach einem halben Aktivieren verspricht die Frage einen Start, den es nicht gibt",
        PROFILE_MANAGER,
        "return self._is_by_hand and not self._reasons_in_the_store(self._read_state())",
        "return self._is_by_hand",
    ),
    Mutation(
        "Am Bildschirm der Maschine rät die Frage zu einem Start ohne --profile",
        PROFILE_MANAGER,
        "return self._is_by_hand and not self._reasons_in_the_store(self._read_state())",
        "return not self._reasons_in_the_store(self._read_state())",
    ),
    Mutation(
        "Ohne --profile fragt der Start nach einer Datei, die niemand genannt hat",
        PROFILE_MANAGER,
        "        if not file.is_named:\n            return False\n",
        "",
    ),
    Mutation(
        "Ein Start ohne --profile vergisst, wonach noch gefragt war",
        PROFILE_MANAGER,
        "        if file.is_named and is_settled:\n",
        "        if is_settled:\n",
    ),
    Mutation(
        "Wer ohne --profile etwas aktiviert, hat damit auch über die Datei entschieden",
        PROFILE_MANAGER,
        "        if self._first is not None and self._first.is_named:\n",
        "        if self._first is not None:\n",
    ),
    Mutation(
        "Hat jemand entschieden, sperrt eine neue Änderung an der Datei trotzdem das Aktivieren",
        PROFILE_MANAGER,
        "self._awaits_a_decision, self._has_decided = False, True",
        "self._has_decided = True",
    ),
    Mutation(
        "Klemmt die Platte, kommt „Stopp“ beim Aktivieren erst nach Sekunden an",
        PROFILE_MANAGER,
        "        if refusal is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine Ablage ohne Schreibrecht kostet den Bildschirm",
        PROFILE_MANAGER,
        "        temporary_path: Path | None = None\n",
        "        temporary_path: Path | None = Path(tempfile.mkstemp(dir=self._root)[1])\n",
    ),
    Mutation(
        "Scheitert das Speichern eines Profils, steht nicht da, woran",
        PROFILE_MANAGER,
        'f"{text} {plain_reason(error)}"',
        "text",
    ),
    Mutation(
        "Dass im Entwurf noch die alten Werte stehen, sagt niemand",
        APP,
        "        if name == _UNKNOWN_PROFILE:\n            obstacle = (\n",
        "        if False:\n            obstacle = (\n",
    ),
    Mutation(
        "Eine Datei mit einem Fehler nimmt der Maschine den Bildschirm",
        APP,
        "        if name == _UNKNOWN_PROFILE and not store.list():\n",
        "        if name == _UNKNOWN_PROFILE:\n",
    ),
    Mutation(
        "Dass der Dateiname nicht passt, fällt erst nach dem Installieren auf",
        APP,
        "        profile_name_of(path)  # Lieber jetzt ablehnen, als später ohne "
        "Profil dastehen.\n",
        "        pass\n",
    ),
    Mutation(
        "Das Installieren verschweigt, dass die Datei nicht mehr zählt",
        APP,
        "        print(instead)\n",
        "        pass\n",
    ),
    Mutation(
        "Zwei Profile teilen sich einen Ordner mit Nullpunkten",
        APP,
        "        return configured / profile.runtime_name\n",
        "        return configured\n",
    ),
    Mutation(
        "Beim Installieren steht nicht da, dass die Steuerung noch nicht startet",
        APP,
        "    elif profile.warnings:\n",
        "    elif False:\n",
    ),
    Mutation(
        "Jedes Update zählt die längst bestätigten Warnungen wieder auf",
        APP,
        "        return\n    instead = store.what_counts_instead_of(first_profile)\n",
        "    instead = store.what_counts_instead_of(first_profile)\n",
    ),
    Mutation(
        "Ein Profil in anderer Zeichenkodierung beendet den Service",
        PROFILE,
        "    except (OSError, UnicodeDecodeError) as error:\n",
        "    except ZeroDivisionError as error:\n",
    ),
    Mutation(
        "Eine beschädigte Werkzeugtabelle kostet die Maschine ihren Bildschirm",
        SIMULATOR,
        "            except ToolTableError as error:\n",
        "            except ZeroDivisionError as error:\n",
    ),
    Mutation(
        "Eine beschädigte Werkzeugtabelle gilt still als leer",
        TOOL_TABLE_STORE,
        '            reason = "Der Inhalt ist beschädigt."\n',
        "            return ToolTableSnapshot(revision=0, tools=())\n",
    ),
    Mutation(
        "Unvollständige Nullpunkte gelten, und was fehlt, steht auf 0",
        PARAMETERS,
        "        if not _is_usable(self._stored):\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein Protokollordner, der sich nicht anlegen lässt, kostet den Bildschirm",
        OPERATION_LOG,
        "        with contextlib.suppress(OSError):\n            self._directory.mkdir(",
        "        with contextlib.nullcontext():\n            self._directory.mkdir(",
    ),
    Mutation(
        "Auf voller Platte klagt das Protokoll bei jedem Eintrag von Neuem",
        OPERATION_LOG,
        "            if reason != self._complaint:\n",
        "            if True:\n",
    ),
    Mutation(
        "Auf voller Platte nennt der Bildschirm nur einen englischen Fehlercode",
        ERRORS,
        '        errno.ENOSPC: f"{place} ist voll.",\n',
        "",
    ),
    Mutation(
        "Niemand erfährt, dass ein anderes Profil gilt als das genannte",
        APP,
        "        if profile_path is not None and profile_path.stem != active_name:\n",
        "        if False:\n",
    ),
    Mutation(
        "Der Service weiß nicht, dass ihn jemand selbst gestartet hat",
        APP,
        "is_by_hand=_is_by_hand(),",
        "is_by_hand=False,",
    ),
    Mutation(
        "Ohne Terminal gestartet, hält sich der Service für den Dienst",
        APP,
        '_OWN_UNIT not in units or "user.slice" in units',
        "sys.stdout.isatty()",
    ),
    Mutation(
        "Ein Dienst mit ähnlichem Namen zählt als der eingerichtete",
        APP,
        "_OWN_UNIT not in units",
        "_OWN_UNIT not in groups",
    ),
    Mutation(
        "Wer seiner eigenen Unit denselben Namen gibt, gilt als der Dienst",
        APP,
        ' or "user.slice" in units',
        "",
    ),
    Mutation(
        "Lässt sich nicht lesen, wer ihn gestartet hat, hält er sich für den Dienst",
        APP,
        "    except OSError:\n        return True\n",
        "    except OSError:\n        return False\n",
    ),
    Mutation(
        "Der Dienst heißt anders, als der Service glaubt",
        APP,
        '_OWN_UNIT = "xoriand.service"',
        '_OWN_UNIT = "xorian.service"',
    ),
    Mutation(
        "Dass es ohne --profile die echte Maschine ist, steht nicht da",
        APP,
        '", also mit der echten Maschine" if profile.controller_board else ""',
        '""',
    ),
    Mutation(
        "Auch der Simulator heißt in der Frage echte Maschine",
        APP,
        '", also mit der echten Maschine" if profile.controller_board else ""',
        '", also mit der echten Maschine"',
    ),
    Mutation(
        "Was ein anderer Dienst startet, hält sich für den Dienst",
        APP,
        '_OWN_UNIT not in units or "user.slice" in units',
        '".service" not in groups',
    ),
    Mutation(
        "Bei jedem Einschalten fragt der Dienst nach dem Simulator",
        APP,
        '_OWN_UNIT not in units or "user.slice" in units',
        "True",
    ),
    Mutation(
        "Die Probe vor dem Update prüft nicht das Profil, das gilt",
        APP,
        "load_profile(path if active is None else store.path_for(active))",
        "load_profile(path)",
    ),
    Mutation(
        "Der Platzhalter für ein ungültiges Profil startet eine Steuerung",
        SIMULATOR,
        (
            "        if self._obstacle is not None:\n"
            "            raise SimulatorRuntimeError(self._obstacle)\n"
        ),
        "",
    ),
    Mutation(
        "Ein ungültiges Profil sieht aus wie eine verbundene Karte",
        SIMULATOR,
        (
            "        if self._profile.obstacle is not None:\n"
            '            hostmot2 = "not_configured"\n'
            "        elif "
        ),
        "        if ",
    ),
    Mutation(
        "Ein Verweis ins Leere sieht aus, als gäbe es keine eigenen Zeilen",
        CUSTOM_HAL,
        "    if path.is_symlink():\n",
        "    if False:\n",
    ),
    Mutation(
        "Ein seltener Umbruch teilt eine eigene Zeile",
        CUSTOM_HAL,
        'tuple(text.split("\\n")) if text else ()',
        "tuple(text.splitlines())",
    ),
    Mutation(
        "Ein ungültiges erstes Profil gilt für immer",
        PROFILE_MANAGER,
        "(load_profile(path).warnings, _text_of(path))",
        "((), _text_of(path))",
    ),
    Mutation(
        "Wer Kennwörter rät, macht das Protokoll voll",
        STATUS_STREAM,
        'self._faults.note("access", f"Anmeldung von {session.peer} abgelehnt, {cause}.")',
        'record("access", "warning", f"Anmeldung von {session.peer} abgelehnt, {cause}.")',
    ),
    Mutation(
        "Niemand erfährt, dass der Zugang im Netz gesperrt ist",
        NETWORK_ACCESS,
        """                record(
                    "access",
                    "warning",
                    f"{self._mistakes} falsche""",
        """                str(
                    f"{self._mistakes} falsche""",
    ),
    Mutation(
        "Große Antworten warten auf die Platte",
        STATUS_STREAM,
        "heartbeat=_PING_SECONDS, compress=False, max",
        "heartbeat=_PING_SECONDS, max",
    ),
    Mutation(
        "Fremde schicken beliebig große Nachrichten",
        STATUS_STREAM,
        "                if is_stranger and len(inbound.data) > _LONGEST_FROM_STRANGER:\n",
        "                if False:\n",
    ),
    Mutation(
        "Aus dem Netz kommen beliebig große Nachrichten",
        STATUS_STREAM,
        "longest = _LONGEST_MESSAGE if entrance.is_local else _LONGEST_FROM_STRANGER",
        "longest = _LONGEST_MESSAGE",
    ),
    Mutation(
        "Fremde Anfragen gehen durch",
        STATUS_STREAM,
        ("        if objection is None:\n            return await handler(request)\n"),
        ("        if True:\n            return await handler(request)\n"),
    ),
    Mutation(
        "Fremde Seiten dürfen Antworten einbetten",
        STATUS_STREAM,
        "        application.on_response_prepare.append(_protect)\n",
        "",
    ),
    Mutation(
        "Der Service verlangt die Anmeldung nicht ausdrücklich",
        STATUS_STREAM,
        "            session.outbox.post(_json_text(demand))\n",
        "",
    ),
    Mutation(
        "Über eine angemeldete Verbindung lässt sich weiter raten",
        STATUS_STREAM,
        'if is_stranger != (message.get("type") == "access.authenticate"):',
        'if is_stranger and message.get("type") != "access.authenticate":',
    ),
    Mutation(
        "Eine unbrauchbare Anmeldung kostet nichts",
        STATUS_STREAM,
        ("            await self._turn_away(session)\n            return\n        admission = "),
        ("            return\n        admission = "),
    ),
    Mutation(
        "Der Ausweis gilt nach dem Trennen weiter",
        STATUS_STREAM,
        "            entrance.revoke_token(session.access_token)\n",
        "",
    ),
    Mutation(
        "Beobachter lesen jedes Programm",
        STATUS_STREAM,
        'if role != "operator" and not (observer and role == "observer"):',
        "if role is None:",
    ),
    Mutation(
        "Beobachter lesen nicht einmal das geladene Programm",
        STATUS_STREAM,
        'if role != "operator" and not (observer and role == "observer"):',
        'if role != "operator":',
    ),
    Mutation(
        "Die Bereitschaft geht im Netz auch Fremde etwas an",
        STATUS_STREAM,
        "        if not request.app[_ENTRANCE].is_local and self._request_role(request) is None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine kaputte Freigabe hält die Maschine auf",
        STATUS_STREAM,
        ("        except Exception as error:\n            cause = _network_problem("),
        ("        except OSError as error:\n            cause = _network_problem("),
    ),
    Mutation(
        "Ein belegter Port im Netz hält die Maschine auf",
        STATUS_STREAM,
        ("        except Exception as error:\n            cause = _network_problem("),
        ("        except NetworkAccessError as error:\n            cause = _network_problem("),
    ),
    Mutation(
        "Wer nie verschlüsselt, bleibt eine Minute",
        STATUS_STREAM,
        "                ssl_handshake_timeout=_HANDSHAKE_SECONDS,\n",
        "",
    ),
    Mutation(
        "Der Zugang am Rechner steht dem ganzen Netz offen",
        STATUS_STREAM,
        '_LOCAL_ADDRESS = "127.0.0.1"\n',
        '_LOCAL_ADDRESS = "0.0.0.0"\n',
    ),
    Mutation(
        "Am Rechner bleiben überzählige Verbindungen offen",
        STATUS_STREAM,
        "        for transport in ranked[_LOCAL_CONNECTIONS:]:\n",
        "        for transport in ranked[100_000:]:\n",
    ),
    Mutation(
        "Am Rechner gilt eine andere Grenze als im Vertrag",
        STATUS_STREAM,
        "_LOCAL_CONNECTIONS = 32\n",
        "_LOCAL_CONNECTIONS = 100_000\n",
    ),
    Mutation(
        "Jeder Schlüssel passt",
        ACCESS,
        '        if hmac.compare_digest(secret.encode(errors="replace"), self._key):\n',
        "        if secret:\n",
    ),
    Mutation(
        "Der Rechnername wird nicht geprüft",
        ACCESS,
        "        if len(hosts) != 1 or hosts[0].lower() not in self._hosts:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine Anfrage ohne Rechnernamen stürzt ab",
        ACCESS,
        "        if len(hosts) != 1 or hosts[0]",
        "        if hosts[0]",
    ),
    Mutation(
        "Die Herkunft wird nicht geprüft",
        ACCESS,
        "        if any(origin not in self._origins for origin in origins):\n",
        "        if False:\n",
    ),
    Mutation(
        "Bilder und Skripte fremder Seiten gehen durch",
        ACCESS,
        '        if site not in {"same-origin", "none"} and not opens_page:\n',
        "        if False:\n",
    ),
    Mutation(
        "Die Startseite darf die Oberfläche nicht öffnen",
        ACCESS,
        '        if site not in {"same-origin", "none"} and not opens_page:\n',
        '        if site not in {"same-origin", "none"}:\n',
    ),
    Mutation(
        "Jeder Start des Service bringt einen neuen Schlüssel",
        ACCESS_KEY,
        "    if stored is not None and stored[0] == boot:\n",
        "    if False:\n",
    ),
    Mutation(
        "Der Schlüssel gilt über den Neustart des Rechners hinaus",
        ACCESS_KEY,
        "    if stored is not None and stored[0] == boot:\n",
        "    if stored is not None:\n",
    ),
    Mutation(
        "Ein Werkzeug nimmt einen Schlüssel von gestern",
        ACCESS_KEY,
        "    if stored is None or stored[0] != _boot_id():\n",
        "    if stored is None:\n",
    ),
    Mutation(
        "Der Ordner des Schlüssels bleibt offen",
        ACCESS_KEY,
        "        directory.chmod(0o700)\n",
        "",
    ),
    Mutation(
        "Ein Schlüssel, den andere lesen konnten, gilt weiter",
        ACCESS_KEY,
        " or stat.S_IMODE(status.st_mode) & 0o077:\n",
        ":\n",
    ),
    Mutation(
        "Ein leerer Schlüssel gilt",
        ACCESS_KEY,
        "    return (boot, key) if len(key) >= _SHORTEST_KEY else None\n",
        "    return boot, key\n",
    ),
    Mutation(
        "Kennwörter lassen sich ohne Sperre raten",
        NETWORK_ACCESS,
        "            if doublings >= 0:\n",
        "            if False:\n",
    ),
    Mutation(
        "Die Sperre wird nie länger",
        NETWORK_ACCESS,
        "_FIRST_LOCK_SECONDS * 2 ** min(doublings, 20)",
        "_FIRST_LOCK_SECONDS",
    ),
    Mutation(
        "Die Sperre wächst ohne Ende",
        NETWORK_ACCESS,
        "min(_FIRST_LOCK_SECONDS * 2 ** min(doublings, 20), _LONGEST_LOCK_SECONDS)",
        "_FIRST_LOCK_SECONDS * 2 ** min(doublings, 20)",
    ),
    Mutation(
        "Während der Sperre wird weiter geprüft",
        NETWORK_ACCESS,
        (
            "            if self._locked_seconds is not None:\n"
            '                return Admission(reason="locked", '
            "locked_seconds=self._locked_seconds)\n"
        ),
        "",
    ),
    Mutation(
        "Viele Versuche zugleich überholen die Zählung",
        NETWORK_ACCESS,
        "        async with self._turn:\n",
        "        async with asyncio.Lock():\n",
    ),
    Mutation(
        "Ein Kennwort zu prüfen hält alle auf",
        NETWORK_ACCESS,
        (
            "            is_right = await asyncio.get_running_loop().run_in_executor(\n"
            "                self._checking, self._is_right, secret\n"
            "            )\n"
        ),
        "            is_right = self._is_right(secret)\n",
    ),
    Mutation(
        "Ein richtiges Kennwort löscht alte Fehler nicht",
        NETWORK_ACCESS,
        ("                self._mistakes = 0\n                return"),
        "                return",
    ),
    Mutation(
        "Wer das Kennwort kennt, darf bedienen",
        NETWORK_ACCESS,
        '                return Admission("observer")\n',
        '                return Admission("operator")\n',
    ),
    Mutation(
        "Kurze Kennwörter sind erlaubt",
        NETWORK_ACCESS,
        "    if not SHORTEST_PASSWORD <= len(password) <= LONGEST_PASSWORD:\n",
        "    if len(password) > LONGEST_PASSWORD:\n",
    ),
    Mutation(
        "Andere Konten können die Freigabe lesen oder ändern",
        NETWORK_ACCESS,
        " or stat.S_IMODE(status.st_mode) & 0o027:\n",
        ":\n",
    ),
    Mutation(
        "Der private Schlüssel darf jedem offenstehen",
        NETWORK_ACCESS,
        "        _private_text(certificate)\n",
        "",
    ),
    Mutation(
        "Ein Gerät belegt alle Plätze im Netz",
        NETWORK_ACCESS,
        ("            self._open[device] >= CONNECTIONS_PER_DEVICE\n            or "),
        "            ",
    ),
    Mutation(
        "Alle Geräte im Netz zusammen belegen beliebig viele Plätze",
        NETWORK_ACCESS,
        ("\n            or self._open.total() >= CONNECTIONS_ALTOGETHER\n"),
        "\n",
    ),
    Mutation(
        "Im Netz gilt eine andere Grenze als im Vertrag",
        NETWORK_ACCESS,
        "CONNECTIONS_ALTOGETHER: Final = 256\n",
        "CONNECTIONS_ALTOGETHER: Final = 100_000\n",
    ),
    Mutation(
        "Wer im Netz geht, macht keinen Platz frei",
        NETWORK_ACCESS,
        "        if on_close is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "LinuxCNC startet, bevor der Port sicher ist",
        APP,
        ("        await server.start()\n        try:"),
        ("        supervisor.start()\n        await server.start()\n        try:"),
    ),
    Mutation(
        "Der Schlüssel steht im Systemjournal",
        APP,
        "    if sys.stdout.isatty():\n",
        "    if True:\n",
    ),
    Mutation(
        "Andere Konten des Rechners lesen mit",
        APP,
        "    os.umask(0o077)\n",
        "",
    ),
    Mutation(
        "Eine Datei, die andere ändern können, bringt Befehle mit",
        CUSTOM_HAL,
        " or stat.S_IMODE(status.st_mode) & 0o022:\n",
        ":\n",
    ),
    Mutation(
        "Eine Datei, die nicht root gehört, bringt Befehle mit",
        CUSTOM_HAL,
        "status.st_uid != owner or ",
        "",
    ),
    Mutation(
        "Der Ordner der eigenen Zeilen wird nicht geprüft",
        CUSTOM_HAL,
        "(os.fstat(file.fileno()), path.parent.stat())",
        "(os.fstat(file.fileno()),)",
    ),
    Mutation(
        "Unlesbare eigene Zeilen fehlen stillschweigend",
        CUSTOM_HAL,
        "    except FileNotFoundError:\n",
        "    except (FileNotFoundError, IsADirectoryError):\n",
    ),
    Mutation(
        "Der Simulator bekommt die Zeilen der Karte",
        SIMULATOR,
        "read_custom_hal() if self._profile.has_card else ()",
        "read_custom_hal()",
    ),
    Mutation(
        "Ein Profil bringt eigene Befehle mit",
        PROFILE,
        '    if document.pop("custom_hal", {}) not in ({}, {"lines": []}):\n',
        '    if document.pop("custom_hal", {}) is None:\n',
    ),
    Mutation(
        "Der Name der Maschine beginnt eine eigene Zeile",
        PROFILE_CHECK,
        "    if not profile.machine_name.isprintable():\n",
        "    if False:\n",
    ),
    Mutation(
        "Gefährlicher G-Code wird gespeichert",
        PROGRAM_STORE,
        ("        if unsafe is not None:\n            raise UnsafeProgramError(*unsafe)\n"),
        "",
    ),
    Mutation(
        "Beobachter dürfen Entwürfe rechnen lassen",
        STATUS_STREAM,
        ('ohne ihn zu speichern."""\n        denied = self._require_program_access(request)'),
        (
            'ohne ihn zu speichern."""\n'
            "        denied = self._require_program_access(request, observer=True)"
        ),
    ),
    Mutation(
        "Ein Fehler beendet die Verteilung an alle",
        STATUS_STREAM,
        '        except Exception as error:\n            self._faults.report(f"{work',
        '        except ArithmeticError as error:\n            self._faults.report(f"{work',
    ),
    Mutation(
        "Kommandos vor alten Werten gehen durch",
        STATUS_STREAM,
        "    if age > OUTDATED_AFTER_SECONDS:\n",
        "    if False:\n",
    ),
    Mutation(
        "Hinter einer trägen Leitung fährt ein gehaltener Jog weiter",
        STATUS_STREAM,
        "    if age > _ONLY_FRESH_SECONDS and (text",
        "    if action not in _HELD_JOG and age > _ONLY_FRESH_SECONDS and (text",
    ),
    Mutation(
        "Eine späte Bestätigung trifft die Hand, die noch einmal hineingreift",
        STATUS_STREAM,
        "    if age > _ONLY_FRESH_SECONDS and (text",
        "    if action in _HELD_JOG and age > _ONLY_FRESH_SECONDS and (text",
    ),
    Mutation(
        "Eine späte Erneuerung verlängert den Jog um die ganze Frist",
        STATUS_STREAM,
        "            if seconds is not None and action in _ONLY_FRESH:\n",
        "            if False:\n",
    ),
    Mutation(
        "Eine Bestätigung gilt noch eine Sekunde nach dem, was der Bediener sah",
        STATUS_STREAM,
        "            if seconds is not None and action in _ONLY_FRESH:\n",
        "            if seconds is not None and action in _HELD_JOG:\n",
    ),
    Mutation(
        "Als Kommazahl geschrieben umgeht eine Zeit die Prüfung",
        STATUS_STREAM,
        "if isinstance(seen_at, (int, float)) else None",
        "if isinstance(seen_at, int) else None",
    ),
    Mutation(
        "Ein Stopp scheitert an einem Feld, das er nicht braucht",
        STATUS_STREAM,
        "        message = _without_needless_fields(message)\n",
        "",
    ),
    Mutation(
        "Ein gewolltes Ende steht als Ausfall im Protokoll",
        APP,
        '            observed["Steuerung"] = "beendet"',
        '            observed["Steuerung"] = "ausgefallen"',
    ),
    Mutation(
        "LinuxCNC zu beenden hält jeden Stopp auf",
        APP,
        "        await _in_own_thread(session.runtime.stop)\n",
        "        session.runtime.stop()\n",
    ),
    Mutation(
        "LinuxCNC zu starten hält jeden Stopp auf",
        APP,
        "            await _in_own_thread(session.runtime.start)\n",
        "            session.runtime.start()\n",
    ),
    Mutation(
        "Das Ende der Steuerung wartet auf die Platte",
        APP,
        "        await _in_own_thread(session.runtime.stop)\n",
        "        await asyncio.to_thread(session.runtime.stop)\n",
    ),
    Mutation(
        "Fremde dürfen mehr als sich anmelden",
        STATUS_STREAM,
        "                if is_stranger:\n",
        "                if False:\n",
    ),
    Mutation(
        "Eine Antwort mit „keine Zahl“ geht hinaus",
        STATUS_STREAM,
        "            _json_text(response)  #",
        "            #",
    ),
    Mutation(
        "Was beim Ende des Service noch geschah, steht nirgends",
        STATUS_STREAM,
        "            await self._attempt(self._publish_events)\n",
        "",
    ),
    Mutation(
        "Die letzten Ereignisse einer Sitzung gehen verloren",
        APP,
        "        self._left_over += session.commands.last_events()\n",
        "",
    ),
    Mutation(
        "Unlesbarer Status hält die Meldung der Freigabekette zurück",
        APP,
        (
            "        events = [*left_over, *self._session.commands.drain_events()]\n"
            "        try:\n"
            "            self._log_changes()\n"
        ),
        (
            "        self._log_changes()\n"
            "        events = [*left_over, *self._session.commands.drain_events()]\n"
            "        try:\n"
            "            pass\n"
        ),
    ),
    Mutation(
        "Der Ping kommt alle zehn Minuten",
        STATUS_STREAM,
        "_PING_SECONDS = 5.0\n",
        "_PING_SECONDS = 600.0\n",
    ),
    Mutation(
        "Ruhe gilt als Hänger des Service",
        STATUS_STREAM,
        "            self._lag.running()\n",
        "",
    ),
    Mutation(
        "Die Zeit wird nach den Werten gelesen",
        STATUS_READER,
        (
            "            self._measured_at_ms = round(self._source.measured_at * 1000)\n"
            "            status = self._source.snapshot()\n"
        ),
        (
            "            status = self._source.snapshot()\n"
            "            self._measured_at_ms = round(self._source.measured_at * 1000)\n"
        ),
    ),
    Mutation(
        "Liegen gebliebene Werte gelten bei der Ankunft als neu",
        CONTROL,
        "                self._status_at = min(measured_at, self._last_message_at)\n",
        "                self._status_at = self._last_message_at\n",
    ),
    Mutation(
        "Eine Messzeit aus der Zukunft macht Werte frisch",
        CONTROL,
        "                self._status_at = min(measured_at, self._last_message_at)\n",
        "                self._status_at = measured_at\n",
    ),
    Mutation(
        "Der Maschinenprozess nennt die Zeit nach dem Lesen",
        PROCESS,
        "        self._measured_at = self._clock()\n        self._stat.poll()\n",
        "        self._stat.poll()\n        self._measured_at = self._clock()\n",
    ),
    Mutation(
        "Ein zweiter Umrichterfehler wird verschwiegen",
        MODBUS,
        "        reported = self._reported_faults.get(code)\n",
        "        reported = next(iter(self._reported_faults.values()), None)\n",
    ),
    Mutation(
        "Derselbe Umrichterfehler kommt nach jeder Lücke wieder",
        MODBUS,
        "        if away <= _GAP_SECONDS or now - self.reported_at < self.pause:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein zählendes Register meldet sich bei jeder Abfrage",
        MODBUS,
        "        if self._fault_budget < 1.0:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein wiederkehrender Umrichterfehler füllt die Meldungsliste",
        MODBUS,
        "_LONGEST_PAUSE_SECONDS)\n        return True\n",
        "_LONGEST_PAUSE_SECONDS)\n        self.pause = 0.0\n        return True\n",
    ),
    Mutation(
        "Die Abstände zwischen gleichen Umrichterfehlern wachsen ohne Grenze",
        MODBUS,
        "        self.pause = min(max(2 * self.pause, _SHORTEST_PAUSE_SECONDS), ",
        "        self.pause = max(max(2 * self.pause, _SHORTEST_PAUSE_SECONDS), ",
    ),
    Mutation(
        "Gemeldete Umrichterfehler belegen immer mehr Speicher",
        MODBUS,
        "            if len(self._reported_faults) > _REMEMBERED_FAULTS:\n",
        "            if False:\n",
    ),
    Mutation(
        "Vergessen wird der neueste statt der älteste Umrichterfehler",
        MODBUS,
        "                oldest = min(self._reported_faults, ",
        "                oldest = max(self._reported_faults, ",
    ),
    Mutation(
        "Nach langer Zeit ist derselbe Umrichterfehler nicht wieder neu",
        MODBUS,
        "        if away > _LONGEST_PAUSE_SECONDS:\n",
        "        if False:\n",
    ),
    Mutation(
        "Hängt die Abfrage des Umrichters, gelten seine Werte weiter",
        MODBUS,
        "            if silent_seconds <= self._patience_seconds:\n",
        "            if True:\n",
    ),
    Mutation(
        "Eine späte Bestätigung löscht die nächste Anforderung",
        COMMANDS,
        '        await self._send("tool_change.confirm", params, sent_at)\n',
        (
            '        await self._send("tool_change.confirm", params, sent_at)\n'
            "        self._pending_tool_change = None\n"
        ),
    ),
    Mutation(
        "Z bleibt beim Werkzeugwechsel in der Tasche stehen",
        CONFIGURATION,
        "TOOL_CHANGE_QUILL_UP = 1",
        "TOOL_CHANGE_QUILL_UP = 0",
    ),
    Mutation(
        "Vor einem Werkzeugwechsel fährt Z in den Tisch",
        PROFILE_CHECK,
        "    if z.travel_max_mm != 0.0:\n",
        "    if z.travel_max_mm < 0.0:\n",
    ),
    Mutation(
        "Vor einem Werkzeugwechsel soll Z über seine Grenze",
        PROFILE_CHECK,
        "    if z.travel_max_mm != 0.0:\n",
        "    if z.travel_max_mm > 0.0:\n",
    ),
    Mutation(
        "Der Service lässt jedes Werkzeug bestätigen",
        COMMANDS,
        "        if tool != pending.number:\n",
        "        if False:\n",
    ),
    Mutation(
        "Der Maschinenprozess lässt jedes Werkzeug bestätigen",
        TOOL_CHANGE,
        "(request, tool) != (self._request, self._tool)",
        "request != self._request",
    ),
    Mutation(
        "Verspätete Werkzeugbestätigung gilt",
        TOOL_CHANGE,
        "(request, tool) != (self._request, self._tool)",
        "tool != self._tool",
    ),
    Mutation(
        "Eine Drehzahl von vorhin gilt als Stillstand der Spindel",
        STATUS_FIELDS,
        "if measured.stale or rpm is None",
        "if rpm is None",
    ),
    Mutation(
        "Was der Umrichter vor dem Einschalten gemessen hat, gilt noch als Stillstand",
        STATUS_FIELDS,
        "return None if is_outdated or may_have_started else True",
        "return None if may_have_started else True",
    ),
    Mutation(
        "Verstummt der Umrichter beim Anlaufen, steht die Spindel angeblich noch",
        STATUS_FIELDS,
        "return None if is_outdated or may_have_started else True",
        "return None if is_outdated else True",
    ),
    Mutation(
        "Eine einzelne gestörte Abfrage bezweifelt den Stillstand einer ausgeschalteten Spindel",
        STATUS_FIELDS,
        'shall_turn and measured.link == "error"',
        'measured.link == "error"',
    ),
    Mutation(
        "Eine lange Abfrage gilt als gemessen, wenn sie endet",
        MODBUS,
        "measured_at=began_at",
        "measured_at=self._clock()",
    ),
    Mutation(
        "Niemand erfährt, wann die Spindel ein- oder ausging",
        OPERATIONS,
        "        if shall_turn != self._spindle_should_turn:\n",
        "        if False:\n",
    ),
    Mutation(
        "Jeder Takt zählt als Einschalten der Spindel",
        OPERATIONS,
        "        if shall_turn != self._spindle_should_turn:\n",
        "        if shall_turn:\n",
    ),
    Mutation(
        "Eine Spindel, die mit S0 eingeschaltet ist, gilt als drehend",
        READINGS,
        'if not spindle["direction"] or math.isclose(spindle["speed"], 0.0, abs_tol=1e-9):',
        'if not spindle["direction"]:',
    ),
    Mutation(
        "Eine Spindel im Linkslauf gilt als stehend",
        STATUS_FIELDS,
        "if abs(rpm) >= SPINDLE_AT_REST_RPM",
        "if rpm >= SPINDLE_AT_REST_RPM",
    ),
    Mutation(
        "Nach einem abgebrochenen Wechsel steht im Status kein Zweifel am Werkzeug",
        STATUS_FIELDS,
        'is_running else aborted["wanted"]',
        "is_running else None",
    ),
    Mutation(
        "Nach jedem gelungenen Wechsel blitzt ein Zweifel am Werkzeug auf",
        STATUS_FIELDS,
        "() if aborted is None or is_running else",
        "() if aborted is None else",
    ),
    Mutation(
        "Auf einem deutschen Rechner spricht LinuxCNC Deutsch",
        STARTER,
        '_ENGLISH: Final = {"LC_ALL": "C.UTF-8"}',
        "_ENGLISH: Final[dict[str, str]] = {}",
    ),
    Mutation(
        "LANGUAGE lässt LinuxCNC trotzdem Deutsch sprechen",
        STARTER,
        "left_out = (*_DESKTOP_VARIABLES, _LANGUAGE_VARIABLE)",
        "left_out = _DESKTOP_VARIABLES",
    ),
    Mutation(
        "Das Echo eines Fehlers verdeckt den Grund",
        OPERATIONS,
        "            if not says_nothing_new(text, self._told):\n",
        "            if True:\n",
    ),
    Mutation(
        "Ein Echo während des Anhaltens verdeckt den Grund",
        OPERATIONS,
        "                self._told.append(error.original)\n",
        "                pass\n",
    ),
    Mutation(
        "Wer es noch einmal versucht, erfährt keinen Grund mehr",
        OPERATIONS,
        "        self._told.clear()\n",
        "",
    ),
    Mutation(
        "Eine abgelehnte Fahrt bleibt ganz ohne Meldung",
        LINUXCNC_MESSAGES,
        "        return bool(told)\n",
        "        return True\n",
    ),
    Mutation(
        "Ein klemmender Referenzschalter heißt „kam nicht“",
        LINUXCNC_MESSAGES,
        '_LEAVING_THE_SWITCH = {"5", "10", "14"}',
        "_LEAVING_THE_SWITCH: set[str] = set()",
    ),
    Mutation(
        "Gelenk -1 heißt Achse Z",
        LINUXCNC_MESSAGES,
        "is_known = 0 <= number < len(AXES)",
        "is_known = number < len(AXES)",
    ),
    Mutation(
        "Eine misslungene Übersetzung lässt die Steuerung ausfallen",
        LINUXCNC_MESSAGES,
        "    except Exception:\n",
        "    except ArithmeticError:\n",
    ),
    Mutation(
        "Eine Lücke in der Reihenfolge der Referenzfahrt fällt nicht auf",
        PROFILE_CHECK,
        "(numbers[0] > 1 or numbers != [*range(numbers[0], numbers[0] + len(numbers))])",
        "numbers[0] > 1",
    ),
    Mutation(
        "Eine Achse verlässt einen ausgelösten Referenzschalter ohne Rückfrage",
        COMMANDS,
        "if is_tripped and axis not in confirmed:",
        "if False:",
    ),
    Mutation(
        "Die Bestätigung für eine Achse gilt für alle",
        COMMANDS,
        "if is_tripped and axis not in confirmed:",
        "if is_tripped and not confirmed:",
    ),
    Mutation(
        "Ein Schalter, der trotz Achse nicht auslöst, fällt niemandem auf",
        COMMANDS,
        "if axis in confirmed and not is_tripped:",
        "if False:",
    ),
    Mutation(
        "Eine Achse ohne Referenzschalter gilt überall als referenziert",
        COMMANDS,
        "                if axis not in at_mark:\n",
        "                if False:\n",
    ),
    Mutation(
        "Löst ein Referenzschalter erst unterwegs aus, fährt seine Achse trotzdem los",
        HOMING_WATCH,
        "            if axis not in self._confirmed:\n",
        "            if False:\n",
    ),
    Mutation(
        "Eine bestätigte Achse fährt von einem klemmenden Schalter weg, so weit sie will",
        HOMING_WATCH,
        "_SWITCHES_WITHIN_MM = 25.0",
        "_SWITCHES_WITHIN_MM = 2500.0",
    ),
    Mutation(
        "Klemmt ein Schalter, sobald er gefunden ist, fährt die Achse zurück, so weit sie will",
        HOMING_WATCH,
        "_LEAVES_IT_AGAIN = frozenset({10, 14})",
        "_LEAVES_IT_AGAIN = frozenset({14})",
    ),
    Mutation(
        "Findet eine Achse ihren Schalter nicht wieder, fährt sie bis zum Anschlag",
        HOMING_WATCH,
        "_RETURNS_TO_IT = frozenset({12})",
        "_RETURNS_TO_IT = frozenset({99})",
    ),
    Mutation(
        "Eine Achse auf ihrem freien Schalter sucht ihn im Anschlag",
        HOMING_WATCH,
        "            state in _SEARCHES\n            and axis in self._confirmed\n",
        "            False\n            and axis in self._confirmed\n",
    ),
    Mutation(
        "Dass ihr Schalter frei ist, fällt erst auf, wenn die Achse schon fährt",
        HOMING_WATCH,
        "state == _ABOUT_TO_SEARCH and is_tripped",
        "state == _ABOUT_TO_SEARCH",
    ),
    Mutation(
        "Eine Achse sucht ihren Schalter viel weiter, als ihr Verfahrweg lang ist",
        HOMING_WATCH,
        "elif way > room.to_the_switch_mm:",
        "elif way > 2 * room.to_the_switch_mm:",
    ),
    Mutation(
        "Ein flatternder Schalter setzt den Weg immer wieder auf null",
        HOMING_WATCH,
        "            self._left.add(axis)\n",
        "            self._left.add(axis)\n            if state == 4:\n"
        "                self._began_at.pop(axis, None)\n",
    ),
    Mutation(
        "Eine schwere Achse findet ihren Schalter nicht, weil der Bremsweg nicht mitzählt",
        HOMING_WATCH,
        "_SWITCHES_WITHIN_MM + 2 * run_out",
        "_SWITCHES_WITHIN_MM",
    ),
    Mutation(
        "Geht beim Anhalten die Maschine aus, erfährt niemand den ersten Fehler",
        OPERATIONS,
        "            if fault is None:\n                raise\n",
        "            raise\n",
    ),
    Mutation(
        "Nach dem Grund für einen Abbruch kommen noch andere Störungen",
        OPERATIONS,
        "            self._forward_errors()\n            self._report_failure(text)\n",
        "            self._report_failure(text)\n",
    ),
    Mutation(
        "Eine überfällige Abfrage des Umrichters sagt weiter, die Spindel stehe",
        MODBUS,
        'return replace(self._telemetry, link="error")',
        "return self._telemetry",
    ),
    Mutation(
        "Niemand wacht über die Referenzfahrt",
        OPERATIONS,
        "                watch.check(axis, self._switches.homing(joint), driver.clock())\n",
        "                pass\n",
    ),
    Mutation(
        "Ein loser Referenzschalter gibt der Achse eine falsche Referenz",
        HOMING_WATCH,
        "if apart > room.same_point_mm:",
        "if False:",
    ),
    Mutation(
        "Endet die Referenzfahrt zwischen zwei Takten, sieht niemand mehr nach",
        OPERATIONS,
        "        while True:\n            driver.raise_on_error()\n            for joint",
        "        while driver.now.homing or not all(driver.now.homed[n] for n in joints):\n"
        "            driver.raise_on_error()\n            for joint",
    ),
    Mutation(
        "Hält LinuxCNC ein Gelenk für unterwegs, geht die Maschine nie wieder an",
        OPERATIONS,
        'driver.send("unhome", joint)',
        'driver.send("unhome", -1)',
    ),
    Mutation(
        "Eine falsche Referenz überlebt den Abbruch",
        OPERATIONS,
        "self._halt(switch_off=isinstance(fault, UnsafeStateError))",
        "self._halt()",
    ),
    Mutation(
        "Ein Referenzschalter, der unter der Achse flackert, fällt nicht auf",
        HOMING_WATCH,
        "if state == _STANDS_ON_IT and last",
        "if False and last",
    ),
    Mutation(
        "Löst der Referenzschalter neben der Achse wieder aus, stört das niemanden",
        HOMING_WATCH,
        "            if state == _STANDS_BESIDE_IT:\n",
        "            if False:\n",
    ),
    Mutation(
        "Ein Referenzschalter, der nur prellt, gilt als lose",
        HOMING_WATCH,
        "_BOUNCES_FOR_SECONDS = 0.05",
        "_BOUNCES_FOR_SECONDS = 0.0",
    ),
    Mutation(
        "Geht der Referenzschalter zu früh wieder aus, stört das niemanden",
        HOMING_WATCH,
        "if state == _STANDS_BESIDE_IT and beyond > room.same_point_mm:",
        "if False:",
    ),
    Mutation(
        "Endet die zweite Messung, während jemand hinsieht, merkt es niemand",
        HOMING_WATCH,
        "self._first_offset.setdefault(axis, sample.offset_mm)",
        "self._first_offset[axis] = sample.offset_mm",
    ),
    Mutation(
        "Bei einer Achse, die nach plus sucht, ist vor und hinter dem Schalter vertauscht",
        HOMING_WATCH,
        "searches=1 if velocity > 0 else -1",
        "searches=-1",
    ),
    Mutation(
        "Der Sprung beim ersten Auslösen gilt schon als zweite Messung",
        HOMING_WATCH,
        "_MEASURES_AGAIN = range(9, 15)",
        "_MEASURES_AGAIN = range(7, 15)",
    ),
    Mutation(
        "Eine schnelle Achse verfehlt ihren eigenen Schaltpunkt",
        HOMING_WATCH,
        "_REPEATS_WITHIN_MM + speed * _REPORTED_WITHIN_SECONDS",
        "_REPEATS_WITHIN_MM",
    ),
    Mutation(
        "LinuxCNC nimmt aus dem Netz Kommandos von jedem an",
        CONFIGURATION,
        "{key} {options}",
        "{key} TCP=5005 xdr {options}",
    ),
    Mutation(
        "Der Referenzschalter der Karte hängt am Eingang für den Endschalter",
        MESA_HAL,
        'f"joint.{joint}.home-sw-in"',
        'f"joint.{joint}.neg-lim-sw-in"',
    ),
    Mutation(
        "Die Anzeige sagt nicht, dass die Spindel freigegeben ist",
        SIMULATOR,
        'spindle_on = release["granted"] is True and',
        'spindle_on = release["granted"] is None and',
    ),
    Mutation(
        "Der Status verschweigt die ausgelösten Referenzschalter",
        SIMULATOR,
        '"home": homes.get(name) if',
        '"home": False if',
    ),
    Mutation(
        "Ein Öffner an der Karte gilt verkehrt herum",
        MESA_CARDS,
        "needs_current = when_active != signal.is_normally_closed",
        "needs_current = when_active",
    ),
    Mutation(
        "Alle Endschalter der Karte stehen unter X",
        SIMULATOR,
        'inputs.get(f"{name}-min")',
        'inputs.get("x-min")',
    ),
    Mutation(
        "Beide Endschalter einer Achse stehen unter minus",
        SIMULATOR,
        'inputs.get(f"{name}-max")',
        'inputs.get(f"{name}-min")',
    ),
    Mutation(
        "Der Referenzschalter einer Achse, die nicht fährt, sperrt die Referenzfahrt",
        COMMANDS,
        "moving = _home_target(params)",
        "moving = AXES",
    ),
    Mutation(
        "Ohne lesbare Schalter fährt eine Achse trotzdem los",
        COMMANDS,
        """        if io is None:
            text = "Ob ein Referenzschalter""",
        """        if io is None:
            return await self._send("axis.home", {"axis": params["axis"]}, sent_at)
            text = "Ob ein Referenzschalter""",
    ),
    Mutation(
        "Eine Referenzfahrt, die bei 2 beginnt, fällt nicht auf",
        PROFILE_CHECK,
        "numbers[0] > 1 or numbers != [",
        "numbers != [",
    ),
    Mutation(
        "Vor einem Werkzeugwechsel zeigt der Status die falsche Zeile",
        READINGS,
        "    if tool_change or _clears_for_change(stat):\n",
        "    if False:\n",
    ),
    Mutation(
        "Nach einem Werkzeugwechsel springt die Zeile zurück",
        READINGS,
        "    return 0 if stat.current_line < 0 else max(0, stat.motion_line)\n",
        "    return max(0, stat.motion_line)\n",
    ),
    Mutation(
        "Die Vorschau hält die Fahrt vor einem Werkzeugwechsel für Zeile 1",
        RECORDER,
        "        if self._clears_for_change:\n            # Ohne eigene Zeile",
        "        if False:\n            # Ohne eigene Zeile",
    ),
    Mutation(
        "Die Spindel des Simulators läuft nach dem Ausschalten weiter",
        SIMULATOR,
        '        if spindle["direction"] == "stopped":\n            return 0.0\n',
        "",
    ),
    Mutation(
        "Eine Zeit von vor dem Neustart gilt als frisch",
        STATUS_STREAM,
        "    if age < -_CLOCK_TOLERANCE_SECONDS:\n",
        "    if False:\n",
    ),
    Mutation(
        "Health antwortet mit alten Werten",
        STATUS_STREAM,
        "            snapshot = {} if is_old else self._source.snapshot()\n",
        "            snapshot = self._source.snapshot()\n",
    ),
    Mutation(
        "Der Profilwechsel glaubt alten Werten",
        APP,
        "            {} if is_old else self.snapshot(), in_transition=self._in_transition\n",
        "            self.snapshot(), in_transition=self._in_transition\n",
    ),
    Mutation(
        "Keine Zahl im Status fällt nicht auf",
        STATUS_READER,
        "allow_nan=False",
        "allow_nan=True",
    ),
    Mutation(
        "Ein Feld gegen den Vertrag geht hinaus",
        STATUS_READER,
        "                self._validator.validate_status_field(name, value)\n",
        "",
    ),
    Mutation(
        "Ein unlesbares Feld nimmt den ganzen Status mit",
        STATUS_READER,
        "        except Exception as error:\n            self._faults.report(f",
        "        except ArithmeticError as error:\n            self._faults.report(f",
    ),
    Mutation(
        "Ohne Status kommt niemand mehr herein",
        STATUS_READER,
        '        except Exception as error:\n            self._faults.report("Der Status',
        '        except ArithmeticError as error:\n            self._faults.report("Der Status',
    ),
    Mutation(
        "Alte Werte tragen eine neue Zeit",
        SIMULATOR,
        "        return time.monotonic() if measured_at is None else measured_at\n",
        "        return time.monotonic()\n",
    ),
    Mutation(
        "Nach dem Ende gelten die letzten Werte weiter",
        CONTROL,
        '            return self._status_at if self._state == "connected" else None\n',
        "            return self._status_at\n",
    ),
    Mutation(
        "Ein wieder lesbares Feld fehlt für immer",
        OUTBOX,
        "        self._sent = fields\n",
        "        self._sent = {**self._sent, **fields}\n",
    ),
    Mutation(
        "Ein stummes Gerät füllt den Speicher",
        OUTBOX,
        "        if len(self._waiting) >= MAXIMUM_WAITING:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein langsames Gerät bekommt einen alten Status",
        OUTBOX,
        "        self._status = status\n",
        "        self._status = self._status or status\n",
    ),
    Mutation(
        "Ein Ereignis gegen den Vertrag beendet die Verteilung",
        MESSAGE_STORE,
        "            except Exception as error:\n",
        "            except ArithmeticError as error:\n",
    ),
    Mutation(
        "Ein Ereignis gegen den Vertrag verliert seinen Text",
        MESSAGE_STORE,
        "in (event, _plain_message(event)):",
        "in (event,):",
    ),
    Mutation(
        "Meldungen ohne Zuhörer gehen verloren",
        MESSAGE_STORE,
        "            self._recent.append(text)\n",
        "",
    ),
    Mutation(
        "Die Nummern der Meldungen haben Lücken",
        MESSAGE_STORE,
        "            self._number += 1\n",
        "            self._number += 2\n",
    ),
    Mutation(
        "Neue Geräte bekommen keine alten Meldungen",
        STATUS_STREAM,
        "        for message in self._messages.recent:\n",
        "        for message in ():\n",
    ),
    Mutation(
        "Niemand fragt, ob ein Gerät noch da ist",
        STATUS_STREAM,
        "heartbeat=_PING_SECONDS",
        "heartbeat=None",
    ),
    Mutation(
        "Ein voller Puffer hält die Verbindung für immer offen",
        STATUS_STREAM,
        "sonst ewig offen.\n            transport.abort()\n",
        "sonst ewig offen.\n",
    ),
    Mutation(
        "Eine Verbindung ohne Nachschub bleibt offen",
        STATUS_STREAM,
        "                session.transport.abort()\n",
        "                pass\n",
    ),
    Mutation(
        "Viele Meldungen auf einmal trennen jedes Gerät",
        STATUS_STREAM,
        "            await asyncio.sleep(0)\n",
        "",
    ),
    Mutation(
        "Leere Verbindungen sperren neue Geräte aus",
        STATUS_STREAM,
        "for transport in reversed(transports) if",
        "for transport in transports if",
    ),
    Mutation(
        "Wer bedient, verliert seine Verbindung zuerst",
        STATUS_STREAM,
        "        serving = {session.transport for session in self._sessions if session.ready}\n",
        "        serving: set[asyncio.Transport] = set()\n",
    ),
    Mutation(
        "Health hält eine unbekannte Tätigkeit für bereit",
        STATUS_STREAM,
        '        if "activity" not in snapshot:\n',
        "        if not snapshot:\n",
    ),
    Mutation(
        "Ein unlesbares Feld reißt den Status im Kern ab",
        STATUS_FIELDS,
        "    except Exception as error:\n",
        "    except ArithmeticError as error:\n",
    ),
    Mutation(
        "Ein gescheitertes Feld behält seinen halben Wert",
        STATUS_FIELDS,
        "        status.pop(name, None)\n",
        "",
    ),
    Mutation(
        "Ein erledigter Werkzeugwechsel steht weiter im Status",
        COMMANDS,
        "        if pending is None or requested is None"
        ' or requested["request"] != pending.request:\n',
        "        if pending is None:\n",
    ),
    Mutation(
        "Meldungen von LinuxCNC sehen aus wie eigene",
        COMMANDS,
        'severity, message, sender="linuxcnc")]',
        "severity, message)]",
    ),
    Mutation(
        "Übersetzte Meldungen von LinuxCNC sehen aus wie eigene",
        COMMANDS,
        'severity, german, sender="linuxcnc", original=message)]',
        "severity, german, original=message)]",
    ),
    Mutation(
        "Der Wortlaut einer übersetzten Meldung geht verloren",
        COMMANDS,
        'sender="linuxcnc", original=message)]',
        'sender="linuxcnc")]',
    ),
    Mutation(
        "Der Wortlaut einer übersetzten Meldung fehlt im Protokoll",
        MESSAGE_STORE,
        'for key in ("name", "original")',
        'for key in ("name",)',
    ),
    Mutation(
        "Eine übersetzte Meldung nennt die falsche Achse",
        LINUXCNC_MESSAGES,
        "AXES[number].upper()",
        "AXES[number - 1].upper()",
    ),
    Mutation(
        "Übersetzt wird auch, was einer Meldung nur ähnlich ist",
        LINUXCNC_MESSAGES,
        "pattern.fullmatch(text.strip())",
        "pattern.search(text.strip())",
    ),
    Mutation(
        "Der Status nennt eine falsche Höchstgeschwindigkeit",
        COMMANDS,
        '"max_velocity_mm_min": axis.max_velocity_mm_min,',
        '"max_velocity_mm_min": 2 * axis.max_velocity_mm_min,',
    ),
    Mutation(
        "Der Status nennt für die Referenzfahrt immer dieselbe Richtung",
        COMMANDS,
        '"direction": axis.homing.direction,',
        '"direction": "plus",',
    ),
    Mutation(
        "Der Status nennt für die Referenzfahrt keine Reihenfolge",
        COMMANDS,
        '"sequence": axis.homing.sequence,',
        '"sequence": 0,',
    ),
    Mutation(
        "Eine andere Werkzeugtabelle mit derselben Nummer fällt nicht auf",
        TOOL_TABLE_STORE,
        "        tools = json.dumps([tool.as_document() for tool in self.tools], sort_keys=True)\n",
        "        tools = json.dumps(self.revision)\n",
    ),
    Mutation(
        "Ein Fehler mit wechselndem Text füllt das Protokoll",
        OPERATION_LOG,
        "else _CHANGED_FAULT_SECONDS\n",
        "else 0.0\n",
    ),
    Mutation(
        "Viele Verbindungen verbrauchen alle Dateinummern",
        APP,
        "soft < wanted:\n",
        "soft > wanted:\n",
    ),
    Mutation(
        "Eine unlesbare Tätigkeit erlaubt den Profilwechsel",
        APP,
        '        return "wrong_mode", "Ob die Maschine ausgeschaltet ist,',
        '        return None and "Ob die Maschine ausgeschaltet ist,',
    ),
    Mutation(
        "Unmögliche Umrichterwerte gelten",
        MODBUS,
        "        if low <= value <= high and (",
        "        if math.isfinite(value) and (",
    ),
    Mutation(
        "Ein halber Fehlercode wird gerundet",
        MODBUS,
        "(not is_code or math.isclose(value, round(value)))",
        "(not is_code or value >= 0)",
    ),
    Mutation(
        "Ein Fehler beendet die Abfrage des Umrichters",
        MODBUS,
        "            except Exception as error:\n                # Endete",
        "            except OSError as error:\n                # Endete",
    ),
    Mutation(
        "Ein Wackelkontakt füllt die Meldungsliste",
        MODBUS,
        "        return since > _GAP_SECONDS\n",
        "        return True\n",
    ),
    Mutation(
        "Runde Ecken bleiben unerwähnt",
        RECORDER,
        "                self._rounding_line = self._cuts_corners_since\n",
        "                pass\n",
    ),
    Mutation(
        "Ein Hinweis sperrt den Start",
        PROGRAM_CHECK,
        '        return "note" if self.code in _ONLY_TO_READ else "block"\n',
        '        return "block"\n',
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
        STARTER,
        "            if script.poll() is not None:\n                return\n            watched",
        "            watched",
    ),
    Mutation(
        "Ausschalten hängt davon ab, dass der Status lesbar ist",
        COMMANDS,
        "        if action in STOPPING_ACTIONS:\n",
        "        if self._control.read_state() and action in STOPPING_ACTIONS:\n",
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
        "Jogs bremst die Freigabekette nicht",
        RELEASE_CHAIN,
        '"motion.feed-hold", JOG_STOP_PIN)',
        '"motion.feed-hold")',
    ),
    Mutation(
        "Ende während des Starts verklemmt den Service",
        SIMULATOR,
        "            if self._stopped:\n                self._control.stop()",
        "            if self._stopped:\n                pass",
    ),
    Mutation(
        "Werkzeugwechsel: beliebige Ereignis-ID quittiert",
        COMMANDS,
        "if pending is None or pending.event_id != event_id:",
        "if pending is None:",
    ),
    Mutation(
        "Referenzfahrt in Gegenrichtung",
        CONFIGURATION,
        'velocity = -velocity if homing.direction == "minus" else velocity',
        'velocity = velocity if homing.direction == "minus" else -velocity',
    ),
    Mutation(
        "Endschalter min/max vertauscht verdrahtet",
        MESA_HAL,
        '{"min": "neg-lim-sw-in", "max": "pos-lim-sw-in"}',
        '{"min": "pos-lim-sw-in", "max": "neg-lim-sw-in"}',
    ),
    Mutation(
        "Eingangspolarität umgekehrt (auch Not-Aus)",
        MESA_CARDS,
        'return name if needs_current else f"{name}-not"',
        'return f"{name}-not" if needs_current else name',
    ),
    Mutation(
        "Verbindungsende wird dem Kern nicht gemeldet",
        STATUS_STREAM,
        "                await self._command_handler.client_disconnected(session.identifier)\n",
        "                pass\n",
    ),
    Mutation(
        "Verfahrweg min >= max wird akzeptiert",
        PROFILE_CHECK,
        "    if low >= high:\n",
        "    if False:\n",
    ),
    Mutation(
        "Ein doppelt belegter Eingang wird akzeptiert",
        PROFILE_CHECK,
        "        elif not may_share(profile, uses):\n",
        "        elif False:\n",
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
        RELEASE_PROOF,
        "                lambda: not chain.released,\n                self._timing",
        "                lambda: True,\n                self._timing",
    ),
    Mutation(
        "Verspäteter Takt wird sofort nachgeholt",
        PROCESS,
        "now + _MINIMUM_PAUSE_SECONDS)",
        "now)",
    ),
    Mutation(
        "Ohne Service läuft der Maschinenprozess weiter, wenn das Abschalten scheitert",
        PROCESS,
        "        if end is not None and end.seconds_since_slower() >= _SHUT_DOWN_LIMIT_SECONDS:\n",
        "        if False:\n",
    ),
    Mutation(
        "Das Ende des Service schneidet langes Bremsen ab",
        PROCESS,
        "            self._shutting_down = Braking(self._driver)\n",
        "            self._shutting_down = Braking(self._driver)\n"
        "            self._shutting_down._speed = -1.0\n",
    ),
    Mutation(
        "Freigabekette bremst zu spät",
        RELEASE_CHAIN,
        "BRAKE_AFTER_SECONDS: Final = 0.15\n",
        "BRAKE_AFTER_SECONDS: Final = 1.5\n",
    ),
    Mutation(
        "Freigabekette schaltet zu spät ab",
        RELEASE_CHAIN,
        "return cls(BRAKE_AFTER_SECONDS + braking)",
        "return cls(BRAKE_AFTER_SECONDS + braking + 3.0)",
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
        "if not answered and asked_at - self._last_message_at >",
        "if False and asked_at - self._last_message_at >",
    ),
    Mutation(
        "Ein stockender Service hält die Steuerung für ausgefallen",
        CONTROL,
        "if not answered and asked_at - self._last_message_at >",
        "if time.monotonic() - self._last_message_at >",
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
        STARTER,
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
        STARTER,
        "                if not (Path(ini).parent / MACHINE_PROCESS_LAUNCHER).is_file():\n",
        "                if False:\n",
    ),
    Mutation(
        "Socket ist für andere Benutzer erreichbar",
        STARTER,
        'self._socket_directory = Path(tempfile.mkdtemp(prefix="xorian-"))\n',
        'self._socket_directory = Path(tempfile.mkdtemp(prefix="xorian-"))\n'
        "        self._socket_directory.chmod(0o755)\n",
    ),
    Mutation(
        "Neustart unterbricht eine laufende Steuerung",
        STATE_MACHINE,
        '    if control == "failed":\n        return None\n',
        "    if True:\n        return None\n",
    ),
    Mutation(
        "Profil gilt schon vor dem Start als aktiv",
        APP,
        '        self._set_activation(name, "starting")\n',
        '        on_ready()\n        self._set_activation(name, "starting")\n',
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
        "            if name == self._activator.activating:\n                # SAFETY",
        "            if False:\n                # SAFETY",
    ),
    Mutation(
        "Health meldet bereit trotz ausgefallener Steuerung",
        STATUS_STREAM,
        '        is_ready = link["service"] == "connected" and link["linuxcnc"] == "connected"\n',
        "        is_ready = True\n",
    ),
    # ---- LP-3: Zustand, Kommandos, Totmann, Stopp-Leiter
    Mutation(
        "Joggen ohne Referenz erlaubt",
        STATE_MACHINE,
        '"jog.start": CommandRule(frozenset({"idle", "jogging"}), requires_homed=True)',
        '"jog.start": CommandRule(frozenset({"idle", "jogging"}))',
    ),
    Mutation(
        "Zweite Referenzfahrt während der ersten erlaubt",
        STATE_MACHINE,
        '"axis.home": CommandRule(frozenset({"idle", "setup"})),',
        '"axis.home": CommandRule(_POWERED),',
    ),
    Mutation(
        "Eine referenzierte Achse genügt",
        STATE_MACHINE,
        "return all(bool(self.homed",
        "return any(bool(self.homed",
    ),
    Mutation(
        "Zwei Vorgänge gleichzeitig erlaubt",
        STATE_MACHINE,
        "    if state.occupied and action not in alongside:\n",
        "    if False:\n",
    ),
    Mutation(
        "Auf dem Weg zum Programm ist „Pause“ abgelehnt",
        STATE_MACHINE,
        "_ALONGSIDE_A_START if state.starts_a_program else _ALONGSIDE\n",
        "_ALONGSIDE\n",
    ),
    Mutation(
        "„Fortsetzen“ geht neben jedem Vorgang",
        STATE_MACHINE,
        "_ALONGSIDE_A_START if state.starts_a_program else _ALONGSIDE\n",
        "_ALONGSIDE_A_START\n",
    ),
    Mutation(
        "Programm fortsetzen im Not-Aus erlaubt",
        STATE_MACHINE,
        '"program.resume": CommandRule(frozenset({"program_paused"})),',
        '"program.resume": CommandRule(_EVERY),',
    ),
    Mutation(
        "Kommando gilt trotz startender Steuerung als angenommen",
        STATE_MACHINE,
        'return None if control == "connected" else',
        'return None if control != "failed" else',
    ),
    Mutation(
        "Bewegung zählt nicht als Tätigkeit",
        ACTIVITY,
        "and not (self.moving or self.homing or self.tool_change)",
        "and not (self.homing or self.tool_change)",
    ),
    Mutation(
        "Anstehende Bewegung zählt nicht als Tätigkeit",
        ACTIVITY,
        "            and self.queued == 0\n            and not (",
        "            and not (",
    ),
    Mutation(
        "Pause, während die Achse noch bremst",
        ACTIVITY,
        "        if self.moving or self.step_open:\n",
        "        if self.step_open:\n",
    ),
    Mutation(
        "Warten auf die Spindel gilt als Pause",
        ACTIVITY,
        (
            "            and self.in_position\n"
            "            and self.queued == 0\n"
            "        )\n"
            "\n"
            "    @property\n"
            "    def all_homed"
        ),
        "        )\n\n    @property\n    def all_homed",
    ),
    Mutation(
        "Gleich nach einem Einzelschritt gilt Pause",
        ACTIVITY,
        "        paused = held_ticks >= QUIET_TICKS and sequence is None\n",
        "        paused = observation.held and sequence is None\n",
    ),
    Mutation(
        "Zwischen zwei Referenzfahrten gilt bereit",
        ACTIVITY,
        '    if observation.homing or sequence == "axis.home":\n',
        "    if observation.homing:\n",
    ),
    Mutation(
        "Bereit trotz falscher Betriebsart",
        ACTIVITY,
        '        return self.mode == "manual" and (self.teleop or not self.all_homed)\n',
        "        return True\n",
    ),
    Mutation(
        "Not-Aus im Programm gilt als regulärer Abschluss",
        ACTIVITY,
        '        if observation.power != "on":\n            self.interrupt("failed")\n',
        "",
    ),
    Mutation(
        "Der letzte Grund für ein Programmende zählt",
        ACTIVITY,
        "        self._interrupted = self._interrupted or why\n",
        "        self._interrupted = why\n",
    ),
    Mutation(
        "Unbekannter Interpreterzustand gilt als fertig",
        READINGS,
        'if state == linuxcnc.INTERP_WAITING else "reading"',
        'if state == linuxcnc.INTERP_WAITING else "idle"',
    ),
    Mutation(
        "Not-Aus-Zustand wird als „aus“ angezeigt",
        READINGS,
        '        return "estop"\n',
        '        return "off"\n',
    ),
    Mutation(
        "Stopp bricht nicht ab",
        OPERATIONS,
        '            driver.send("abort")\n',
        "            pass\n",
    ),
    Mutation(
        "Ein gescheiterter Abbruch beendet das Stoppen",
        OPERATIONS,
        '        with suppress(driver.linuxcnc.error):\n            driver.send("abort")\n',
        '        driver.send("abort")\n',
    ),
    Mutation(
        "Wirkungsloser Abbruch führt nicht zum Ausschalten",
        OPERATIONS,
        "        if not self._at_rest() and not switch_off:\n",
        "        if False:\n",
    ),
    Mutation(
        "Stopp wartet beliebig lange auf den Stillstand",
        OPERATIONS,
        "_ABORT_MARGIN_SECONDS = 0.35\n",
        "_ABORT_MARGIN_SECONDS = 1e9\n",
    ),
    Mutation(
        "Ausschalten schneidet die Bremsrampe ab",
        OPERATIONS,
        "        yield from driver.wait_while_braking(self._at_rest, _ABORT_MARGIN_SECONDS)\n",
        "        yield\n",
    ),
    Mutation(
        "Schwaches Bremsen auf Bögen gilt als wirkungsloser Abbruch",
        DRIVER,
        "_WEAKEST_BRAKING = 0.1\n",
        "_WEAKEST_BRAKING = 0.5\n",
    ),
    Mutation(
        "Kaum merkliches Bremsen gilt als Bremsen",
        DRIVER,
        "_WEAKEST_BRAKING = 0.1\n",
        "_WEAKEST_BRAKING = 0.0\n",
    ),
    Mutation(
        "Ein Stopp beim Beschleunigen gilt als überhört",
        DRIVER,
        '        self._speed, self._since = float("inf"), driver.clock()\n',
        "        self._speed, self._since = driver.path_speed, driver.clock()\n",
    ),
    Mutation(
        "Wer ausschaltet, macht aus dem Stopp des anderen einen gescheiterten",
        OPERATIONS,
        '        if self._operation is not None and self._operation.name == "program.stop":\n',
        "        if False:\n",
    ),
    Mutation(
        "Stopps einer Verbindung häufen sich ohne Grenze",
        STATUS_STREAM,
        "                while len(session.commands) >= 3 * _MAXIMUM_OPEN_COMMANDS:\n",
        "                while False:\n",
    ),
    Mutation(
        "Eine hängende Platte hält den Neustart der Steuerung auf",
        APP,
        "            await _in_own_thread(session.runtime.start)\n",
        "            await asyncio.to_thread(session.runtime.start)\n",
    ),
    Mutation(
        "Das Ende des Service räumt LinuxCNC mitten im Bremsen weg",
        STARTER,
        "\nORDERLY_END_SECONDS = 15.0\n",
        "\nORDERLY_END_SECONDS = 3.0\n",
    ),
    Mutation(
        "Ein neuer Service räumt den alten Lauf mitten im Bremsen weg",
        STARTER,
        "PREVIOUS_INSTANCE_SECONDS = 17.0\n",
        "PREVIOUS_INSTANCE_SECONDS = 2.0\n",
    ),
    Mutation(
        "Ohne Startskript wird mitten im Bremsen aufgeräumt",
        STARTER,
        "ORPHANED_END_SECONDS = 11.0\n",
        "ORPHANED_END_SECONDS = 1.0\n",
    ),
    Mutation(
        "Ein langer Stopp gilt als nicht beantwortet",
        COMMANDS,
        "_ANSWER_TIMEOUT_SECONDS = 10.0\n",
        "_ANSWER_TIMEOUT_SECONDS = 2.0\n",
    ),
    Mutation(
        "Wer einmal langsamer wurde, bremst für immer",
        DRIVER,
        "            self._speed, self._since = driver.path_speed, now\n",
        "            self._since = now\n",
    ),
    Mutation(
        "In einer spitzen Ecke gilt die Maschine als stehend",
        READINGS,
        "    return float(stat.current_vel)\n",
        "    return max(speeds(stat))\n",
    ),
    Mutation(
        "Ausschalten sendet kein STATE_OFF",
        OPERATIONS,
        '            driver.send("state", driver.linuxcnc.STATE_OFF)\n',
        "            pass\n",
    ),
    Mutation(
        "Ignoriert LinuxCNC das Ausschalten, bleibt die Freigabe",
        OPERATIONS,
        '            raise ControlFailedError("LinuxCNC hat die Maschine nicht ausgeschaltet.")\n',
        "            return\n",
    ),
    Mutation(
        "Stehende Achsen genügen als Stillstand",
        OPERATIONS,
        "        return not self._driver.powered or self._driver.quiet_ticks > 0\n",
        "        return not self._driver.now.moving\n",
    ),
    Mutation(
        "Wiederholtes Stoppen beginnt die Leiter von vorn",
        OPERATIONS,
        "        if running is not None and name in _ALREADY_COVERED_BY.get(running.name, ()):\n",
        "        if False:\n",
    ),
    Mutation(
        "Ausschalten ersetzt ein laufendes Einschalten nicht",
        OPERATIONS,
        '    "program.stop": frozenset({"program.stop"}),\n',
        (
            '    "program.stop": frozenset({"program.stop"}),\n'
            '    "machine.enable": frozenset({"machine.disable"}),\n'
        ),
    ),
    Mutation(
        "Gescheiterter Vorgang lässt die Maschine weiterfahren",
        OPERATIONS,
        "yield from self._halt(switch_off=isinstance(fault, UnsafeStateError))",
        "pass",
    ),
    Mutation(
        "Verspätetes Kommando wird noch ausgeführt",
        OPERATIONS,
        "            if age > COMMAND_EXPIRES_AFTER_SECONDS:\n",
        "            if False:\n",
    ),
    Mutation(
        "Stopp verfällt nach einem Hänger",
        OPERATIONS,
        "        elif name not in STOPPING_ACTIONS:\n",
        "        else:\n",
    ),
    Mutation(
        "Alte Referenz gilt nach dem Einschalten weiter",
        OPERATIONS,
        "        yield from self._forget_references(range(len(driver.now.homed)))\n",
        "",
    ),
    Mutation(
        "Referenz gilt auch ohne Strom",
        OPERATIONS,
        "            axis: self._driver.powered and homed\n",
        "            axis: homed\n",
    ),
    Mutation(
        "Freigegebene Kette wird entschärft",
        OPERATIONS,
        "        if not chain.released:\n            # SAFETY: Only a chain",
        "        if True:\n            # SAFETY: Only a chain",
    ),
    Mutation(
        "Einschalten wartet nicht auf die Freigabekette",
        OPERATIONS,
        '                lambda: chain.released, 0.5, "Die Freigabekette',
        '                lambda: True, 0.5, "Die Freigabekette',
    ),
    Mutation(
        "Als gescheitert gemeldetes Einschalten wirkt später doch",
        OPERATIONS,
        '        driver.send("state", linuxcnc.STATE_OFF)\n        if in_estop:\n',
        "        if in_estop:\n",
    ),
    Mutation(
        "Referenzfahrt gilt nach der ersten Achse als beendet",
        OPERATIONS,
        "return not now.homing and all(now.homed[joint] for joint in joints)",
        "return not now.homing",
    ),
    Mutation(
        "Schritt fährt in die Gegenrichtung",
        OPERATIONS,
        "False, index, velocity, distance_mm)\n",
        "False, index, velocity, _signed(direction, distance_mm))\n",
    ),
    Mutation(
        "Verworfener Schritt bleibt unbemerkt",
        OPERATIONS,
        "_TOLERANCE_MM = 0.001\n",
        "_TOLERANCE_MM = 1e9\n",
    ),
    Mutation(
        "Jog 60-mal zu schnell",
        OPERATIONS,
        'self._jog_speed(params["velocity_mm_min"]))\n',
        'params["velocity_mm_min"])\n',
    ),
    Mutation(
        "Schritt 60-mal zu schnell",
        OPERATIONS,
        "_signed(direction, self._jog_speed(velocity_mm_min))",
        "_signed(direction, velocity_mm_min)",
    ),
    Mutation(
        "Vorgang läuft nach dem Not-Aus weiter",
        OPERATIONS,
        "            if operation.needs_power and not self._driver.powered:\n",
        "            if False:\n",
    ),
    Mutation(
        "Fehler im Programm gilt als regulärer Abschluss",
        OPERATIONS,
        '            if self._driver.errors:\n                self._run.interrupt("failed")\n',
        "",
    ),
    Mutation(
        "Nach dem Programm bleibt der Auto-Modus",
        OPERATIONS,
        '                yield from driver.switch_mode("manual")\n',
        "",
    ),
    Mutation(
        "Jog ohne Stillstand bleibt unbeachtet",
        OPERATIONS,
        "        if disobedient is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Verweigerte Werkzeugbestätigung bleibt unbeachtet",
        OPERATIONS,
        "            if not taken:\n",
        "            if False:\n",
    ),
    Mutation(
        "Totmann löst nie aus",
        JOGS,
        "                if now >= jog.expires_at:\n",
        "                if False:\n",
    ),
    Mutation(
        "Totmann mit fünf Sekunden Frist",
        JOGS,
        "JOG_LEASE_SECONDS = 0.5\n",
        "JOG_LEASE_SECONDS = 5.0\n",
    ),
    Mutation(
        "Frist des Totmanns läuft ab der Ankunft",
        JOGS,
        "        jog.expires_at = max(jog.expires_at, sent_at + JOG_LEASE_SECONDS)\n",
        "        jog.expires_at = self._driver.clock() + JOG_LEASE_SECONDS\n",
    ),
    Mutation(
        "Erneuerung belebt einen angehaltenen Jog",
        JOGS,
        (
            "        if jog is None or jog.stands_by is not None or jog.owner != owner:\n"
            '            return "jog_ended"\n'
        ),
        (
            "        if jog is None or jog.owner != owner:\n"
            '            return "jog_ended"\n'
            "        jog.stands_by = None\n"
        ),
    ),
    Mutation(
        "Fremder Client erneuert einen Jog",
        JOGS,
        " or jog.owner != owner:\n",
        ":\n",
    ),
    Mutation(
        "Fremder Client joggt eine weitere Achse",
        JOGS,
        "        if any(jog.owner != owner for jog in self._jogs.values()):\n",
        "        if False:\n",
    ),
    Mutation(
        "Bremsen eines Jogs wird nicht überwacht",
        JOGS,
        "            elif now > jog.stands_by:\n",
        "            elif False:\n",
    ),
    Mutation(
        "Gescheiterter Jog-Stopp beendet die Aufsicht",
        JOGS,
        "        with suppress(self._driver.linuxcnc.error):\n            self._driver.send(",
        "        if True:\n            self._driver.send(",
    ),
    Mutation(
        "Gescheiterter Jog-Beginn wird nicht angehalten",
        JOGS,
        "            self._end(axis, jog)\n            raise\n",
        "            raise\n",
    ),
    Mutation(
        "Jog überdauert den Not-Aus",
        JOGS,
        "            if not self._driver.powered:\n",
        "            if False:\n",
    ),
    Mutation(
        "Ruhe vor einem Kommando zählt danach weiter",
        DRIVER,
        "        self.quiet_ticks = self.held_ticks = 0\n        self.adjust",
        "        self.adjust",
    ),
    Mutation(
        "Meldungen von LinuxCNC werden nicht abgeholt",
        DRIVER,
        "_MESSAGES_UNTIL_SECONDS = 0.01\n",
        "_MESSAGES_UNTIL_SECONDS = 0.0\n",
    ),
    Mutation(
        "Hinweistext im Programm gilt als Störung",
        DRIVER,
        "                self._messages.append((is_error, text))\n",
        "                self._messages.append((True, text))\n",
    ),
    Mutation(
        "Schnelle Achse bekommt keine Zeit zum Bremsen",
        DRIVER,
        "        return self._speeds[joint] / self._accelerations[joint]\n",
        "        return 0.0\n",
    ),
    Mutation(
        "Werkzeugbestätigung bleibt stehen",
        TOOL_CHANGE,
        "        self._confirmation = None\n        self._changer.confirm_tool(False)\n",
        "        self._confirmation = None\n",
    ),
    Mutation(
        "Viele Kommandos verlängern den Takt ohne Grenze",
        PROCESS,
        "            if self._clock() >= until:\n                if not any(",
        "            if False:\n                if not any(",
    ),
    Mutation(
        "Stopp wartet hinter anderen Kommandos",
        PROCESS,
        (
            '                if not any(command["name"] in STOPPING_ACTIONS for '
            "command in self._inbox):\n"
        ),
        "                if True:\n",
    ),
    Mutation(
        "Ende des Service hält die Maschine nicht an",
        PROCESS,
        "            self._operations.shut_down()\n",
        "            pass\n",
    ),
    Mutation(
        "Wartende Kommandos erfahren nichts vom Ausfall",
        CONTROL,
        "            self._refuse_waiting()\n",
        "",
    ),
    Mutation(
        "Status einer ausgefallenen Steuerung gilt als aktuell",
        CONTROL,
        '            return self._status if self._state == "connected" else None\n',
        "            return self._status\n",
    ),
    Mutation(
        "Kommando geht an eine ausgefallene Steuerung",
        CONTROL,
        '            if self._state != "connected" or channel is None:\n',
        "            if channel is None:\n",
    ),
    Mutation(
        "Ausschalten hält nur an",
        COMMANDS,
        '"machine.disable" if action == "machine.disable" else "program.stop"',
        '"program.stop"',
    ),
    Mutation(
        "Stopp verlangt einen lesbaren Zustand",
        COMMANDS,
        "        if action in STOPPING_ACTIONS:\n",
        "        if self._control.read_state() and action in STOPPING_ACTIONS:\n",
    ),
    Mutation(
        "Verbindungsverlust stoppt Jog nicht",
        COMMANDS,
        '        ends = ["jog.stop", *(',
        "        ends = [*(",
    ),
    Mutation(
        "Alle Verbindungen teilen sich ihre Jogs",
        COMMANDS,
        '            await self._send(action, {**params, "owner": client_id}, arrived_at)\n',
        '            await self._send(action, {**params, "owner": "ui"}, arrived_at)\n',
    ),
    Mutation(
        "Jog: Geschwindigkeitsgrenze entfällt",
        COMMANDS,
        "        if velocity_mm_min > limits.max_velocity_mm_min:\n",
        "        if False:\n",
    ),
    Mutation(
        "Schritt: Verfahrgrenze entfällt",
        COMMANDS,
        "        return None if room and inside else",
        "        return None if room else",
    ),
    Mutation(
        "Jog: Endlage nicht geprüft",
        COMMANDS,
        "        return None if room and inside else",
        "        return None if inside else",
    ),
    Mutation(
        "Ablehnung des Maschinenprozesses gilt als angenommen",
        COMMANDS,
        "        if result.reason is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ausbleibende Antwort gilt als angenommen",
        COMMANDS,
        (
            '            raise ControlUnavailableError("Der Maschinenprozess hat '
            'nicht geantwortet.") from error\n'
        ),
        "            return\n",
    ),
    Mutation(
        "Abgelehnte Werkzeugtabelle bleibt im Laufordner",
        COMMANDS,
        "            await asyncio.to_thread(self._control.write_tool_file, previous)\n",
        "            pass\n",
    ),
    Mutation(
        "Unbekanntes Werkzeug lässt das Programm hängen",
        COMMANDS,
        '            self._control.request("program.stop", {"outcome": "failed"})\n',
        "            pass\n",
    ),
    Mutation(
        "Fremde Quittung bestätigt den Werkzeugwechsel",
        COMMANDS,
        "        if pending is None or pending.event_id != event_id:\n",
        "        if pending is None:\n",
    ),
    Mutation(
        "Ausfall im Programm bleibt ohne Programmende",
        COMMANDS,
        '            ended_run = self._interrupted_program("wurde durch einen Ausfall beendet")\n',
        "            ended_run: list[dict[str, object]] = []\n",
    ),
    Mutation(
        "Nach einem Ausfall im Probelauf heißt es, das Teil sei nicht fertig",
        COMMANDS,
        '        if mode == "z_locked":\n            message = f"Der Probelauf',
        '        if False:\n            message = f"Der Probelauf',
    ),
    Mutation(
        "Beobachter darf bedienen",
        STATUS_STREAM,
        '            if session.role != "operator":\n',
        "            if False:\n",
    ),
    Mutation(
        "Stopp wartet auf die Antwort des vorigen Kommandos",
        STATUS_STREAM,
        "                task.add_done_callback(session.commands.discard)\n",
        (
            "                task.add_done_callback(session.commands.discard)\n"
            "                await task\n"
        ),
    ),
    Mutation(
        "Verbindungsende vergisst begonnene Kommandos",
        STATUS_STREAM,
        "                await asyncio.wait(session.commands)\n            self._sessions",
        (
            "                for task in session.commands:\n"
            "                    task.cancel()\n"
            "            self._sessions"
        ),
    ),
    Mutation(
        "Profilwechsel bei eingeschalteter Maschine erlaubt",
        APP,
        '    if snapshot["activity"] not in {"estop", "off", "failed"}:\n',
        "    if False:\n",
    ),
    Mutation(
        "Referenz überdauert das Ausschalten (INI)",
        CONFIGURATION,
        '        "VOLATILE_HOME = 1",\n',
        '        "VOLATILE_HOME = 0",\n',
    ),
    Mutation(
        "Der Simulator bestätigt Werkzeugwechsel selbst",
        CONFIGURATION,
        '        "unlinkp iocontrol.0.tool-changed",\n        *_tool',
        "        *_tool",
    ),
    # ---- Gefunden bei der Gegenprüfung von LP-3
    Mutation(
        "Eine Bestätigung gilt auch für das nächste Werkzeug",
        TOOL_CHANGE,
        "        taken = pending is not None and (tool is None or not confirmed)\n",
        "        taken = pending is not None and tool is None\n",
    ),
    Mutation(
        "Der Echtzeitteil vergisst die Werkzeugbestätigung nicht",
        CONFIGURATION,
        '        "net xorian-tool-idle xorian-no-tool-change.nand => xorian-tool.reset",\n',
        "",
    ),
    Mutation(
        "Verweilzeit im Einzelsatz gilt als Pause",
        ACTIVITY,
        "        if self.moving or self.step_open:\n",
        "        if self.moving:\n",
    ),
    Mutation(
        "Nach Einzelschritten geht es hinter dem Programmende weiter",
        OPERATIONS,
        "            yield from self._pause_program()\n",
        "",
    ),
    Mutation(
        "Spindel dreht nach einem Programmfehler weiter",
        OPERATIONS,
        "        if self._driver.powered and (failed or self._driver.spindle_or_coolant_on):\n",
        "        if False:\n",
    ),
    Mutation(
        "Programm beginnt nicht im Zustand der Vorschau",
        OFFSETS,
        'f"{PROGRAM_START_CODES} M48"',
        '"M48"',
    ),
    Mutation(
        "M99 erreicht LinuxCNC als MDI-Zeile",
        OPERATIONS,
        '        return "M99 gibt es nur im Programm."\n',
        "        return None\n",
    ),
    Mutation(
        "Länge einer MDI-Zeile zählt Zeichen statt Byte",
        OPERATIONS,
        '    if len(line.encode("utf-8")) > _LONGEST_LINE:\n',
        "    if len(line) > _LONGEST_LINE:\n",
    ),
    Mutation(
        "Ein Wert, den das Python-Modul nicht nimmt, beendet die Steuerung",
        DRIVER,
        "        except (TypeError, ValueError, OverflowError) as error:\n",
        "        except OverflowError as error:\n",
    ),
    Mutation(
        "Der Ruf an milltask wartet nicht, bis alle Meldungen abgeholt sind",
        PROCESS,
        "        if self._driver.ticks_without_message < 2 and silent_for",
        "        if False and silent_for",
    ),
    Mutation(
        "Ein Jog mit stehender Achse gilt weiter",
        JOGS,
        "                elif now >= jog.moves_by and self._driver.stands(AXES.index(axis)):\n",
        "                elif False:\n",
    ),
    Mutation(
        "Eine falsche Uhr verlängert den Totmann",
        OPERATIONS,
        '        sent_at = min(float(message["sent_at"]), self._driver.clock())\n',
        '        sent_at = float(message["sent_at"])\n',
    ),
    Mutation(
        "Zwei Werkzeugtabellen werden zugleich geschrieben",
        COMMANDS,
        "        if self._replacing_tool_table.locked():\n",
        "        if False:\n",
    ),
    Mutation(
        "LinuxCNC behält eine Tabelle, die nicht gespeichert ist",
        COMMANDS,
        "            if self._control.tools != before:\n",
        "            if False:\n",
    ),
    Mutation(
        "T0 beendet das Programm",
        COMMANDS,
        "        if tool is None and number:\n",
        "        if tool is None:\n",
    ),
    Mutation(
        "Ein Stopp des Service zählt als Stopp des Bedieners",
        COMMANDS,
        '            self._control.request("program.stop", {"outcome": "failed"})\n',
        '            self._control.request("program.stop", {})\n',
    ),
    Mutation(
        "Ein Kommando aus einem Hänger gilt als neu",
        LOOP_LAG,
        "        return self._stalled_from if catching_up else self._running_at\n",
        "        return self._running_at\n",
    ),
    Mutation(
        "Nullpunkte werden nicht auf die Platte gesichert",
        PARAMETERS,
        "    temporary.replace(path)\n",
        "",
    ),
    Mutation(
        "Nach einem Absturz des Service gelten alte Nullpunkte",
        PARAMETERS,
        "        if _is_usable(self._valid):\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine alte Kopie im Speicher gilt nach dem übernächsten Start wieder",
        PARAMETERS,
        "                _write(self._stored, content)\n                self._valid.unlink()\n",
        "                _write(self._stored, content)\n",
    ),
    Mutation(
        "Ist im Speicher kein Platz mehr, geht verloren, was nur dort stand",
        PARAMETERS,
        "                _write(self._stored, content)\n                self._valid.unlink()\n",
        "                self._valid.unlink()\n",
    ),
    Mutation(
        "Was das alte LinuxCNC beim Ende schreibt, gilt für den neuen Service",
        STARTER,
        'place = self._memory / f"run-{os.urandom(6).hex()}"',
        'place = self._memory / "run-1"',
    ),
    Mutation(
        "Eine hängende Platte hält auch die gültige Kopie im Speicher auf",
        PARAMETERS,
        "                self._content = content\n",
        "                self._content = content\n                self._save()\n",
    ),
    Mutation(
        "Nach einem Stromausfall gilt noch der alte Nullpunkt",
        PARAMETERS,
        "        sync_directory(path.parent)\n",
        "        pass\n",
    ),
    Mutation(
        "Ein nie erreichtes G92 kommt auf die Platte",
        PARAMETERS,
        "            content = _corrected(path.read_bytes(), offsets)\n"
        "            self._notice(content, finished)\n"
        "            if content",
        "            content = path.read_bytes()\n"
        "            self._notice(content, finished)\n"
        "            if content",
    ),
    Mutation(
        "Die Startprüfung rechnet mit einem nie erreichten Nullpunkt",
        PARAMETERS,
        "            content = _corrected(content, offsets)\n",
        "",
    ),
    Mutation(
        "Nach dem Ende der Steuerung weiß niemand mehr, welcher Nullpunkt galt",
        SIMULATOR,
        "        status = self._control.last_status if self._control is not None else None\n"
        "        if status is None:\n",
        "        status = self._control.status if self._control is not None else None\n"
        "        if status is None:\n",
    ),
    Mutation(
        "Ein untergeschobener Ordner im Speicher wird benutzt",
        PARAMETERS,
        "        if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid():\n",
        "        if False:\n",
    ),
    # ---- Vorschau, Laufkopie, Startprüfung (LP-4)
    Mutation(
        "Softwaregrenzen in LinuxCNC weit offen",
        CONFIGURATION,
        'f"MAX_LIMIT = {number_text(axis.travel_max_mm + LIMIT_MARGIN_MM)}",',
        '"MAX_LIMIT = 9999",',
    ),
    Mutation(
        "LinuxCNC lehnt Fahrten bis genau an die Grenze ab",
        CONFIGURATION,
        "LIMIT_MARGIN_MM = 0.0001\n",
        "LIMIT_MARGIN_MM = 0.0\n",
    ),
    Mutation(
        "LinuxCNC wartet auf den Leser seiner Meldungen",
        CONFIGURATION,
        "_MESSAGE_BUFFER_BYTES = 4 * 1024 * 1024\n",
        "_MESSAGE_BUFFER_BYTES = 8192\n",
    ),
    Mutation(
        "Ein Start mit veralteter Prüfung geht durch",
        OPERATIONS,
        '            if params["revision"] != self._revision:\n',
        "            if False:\n",
    ),
    Mutation(
        "Eine Prüfung überlebt den nächsten Jog",
        OPERATIONS,
        "            self._revision += 1\n",
        "            pass\n",
    ),
    Mutation(
        "Eine Prüfung überlebt einen neuen Nullpunkt",
        STATE_MACHINE,
        '        "tool_change.confirm",\n    }\n)\n',
        '        "tool_change.confirm",\n        "wcs.zero_axis",\n    }\n)\n',
    ),
    Mutation(
        "Gestartet wird, was eine andere Oberfläche geöffnet hat",
        OPERATIONS,
        "        if driver.stat.file != program.path:\n",
        "        if False:\n",
    ),
    Mutation(
        "MDI führt Befehle des Rechners aus",
        OPERATIONS,
        "    unsafe = first_unsafe_line(line)\n",
        "    unsafe = None\n",
    ),
    Mutation(
        "Der Startwert des Wegzählers fehlt",
        ACTIVITY,
        "travelled_mm +=",
        "travelled_mm =",
    ),
    Mutation(
        "LinuxCNC öffnet das Original statt der Laufkopie",
        PROGRAM_RUNNER,
        '{"name": name, "path": str(copy.path)}',
        '{"name": name, "path": str(source)}',
    ),
    Mutation(
        "Geprüft wird die gespeicherte Datei statt der geladenen",
        PROGRAM_RUNNER,
        "        job = self._job(copy.name, copy.content, basis)\n        result",
        "        job = self._job(copy.name, copy.source.read_bytes(), basis)\n        result",
    ),
    Mutation(
        "Geprüft wird etwas anderes, als LinuxCNC offen hat",
        PROGRAM_RUNNER,
        "        if copy is None or str(copy.path) != basis.program_path:\n",
        "        if copy is None:\n",
    ),
    Mutation(
        "Eine Prüfung gilt auch für ein inzwischen geladenes Programm",
        PROGRAM_RUNNER,
        "        if self._copy is not copy:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein sperrender Befund sperrt nicht",
        PROGRAM_RUNNER,
        "        if blocking is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine Warnung braucht keine Bestätigung",
        PROGRAM_RUNNER,
        "        if open_finding is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Jeder Start beantwortet die Frage nach dem Werkzeug, auch ungefragt",
        PROGRAM_RUNNER,
        '"tool_confirmed": "tool_change_aborted" in confirmed,',
        '"tool_confirmed": True,',
    ),
    Mutation(
        "Kein Start beantwortet die Frage nach dem Werkzeug",
        OPERATIONS,
        '        if params["tool_confirmed"]:\n',
        "        if False:\n",
    ),
    Mutation(
        "Auch ein gescheiterter Start beantwortet die Frage nach dem Werkzeug",
        OPERATIONS,
        'cast(RunMode, params["mode"])\n        if program is None:\n',
        'cast(RunMode, params["mode"])\n'
        '        if params["tool_confirmed"]:\n            self._tool_change.settle()\n'
        "        if program is None:\n",
    ),
    Mutation(
        "Die Prüfung erfährt nichts von einem abgebrochenen Werkzeugwechsel",
        TOOL_CHANGE,
        "            self.aborted = AbortedChange((*others, wanted), in_spindle)\n",
        "            pass\n",
    ),
    Mutation(
        "Von zwei abgebrochenen Wechseln zählt nur der letzte",
        TOOL_CHANGE,
        "AbortedChange((*others, wanted), in_spindle)",
        "AbortedChange((wanted,), in_spindle)",
    ),
    Mutation(
        "Wer in MDI das alte Werkzeug nennt, wird trotzdem weiter gefragt",
        OPERATIONS,
        "        if _NAMES_THE_TOOL.match(_code_of(line)):\n",
        "        if False:\n",
    ),
    Mutation(
        "Jede MDI-Zeile räumt den Zweifel am Werkzeug aus",
        OPERATIONS,
        "        if _NAMES_THE_TOOL.match(_code_of(line)):\n",
        "        if True:\n",
    ),
    Mutation(
        "Eine Zeile, die LinuxCNC überliest, räumt den Zweifel am Werkzeug aus",
        OPERATIONS,
        '(r"(?!/).*M0*61',
        '(r".*M0*61',
    ),
    Mutation(
        "Ein Parameter namens m61 räumt den Zweifel am Werkzeug aus",
        OPERATIONS,
        "|<[^>]*>|",
        "|",
    ),
    Mutation(
        "Ein abgebrochener Werkzeugwechsel gilt erst als solcher, wenn er gemeldet ist",
        TOOL_CHANGE,
        "        if wanted != in_spindle:\n",
        "        if wanted != in_spindle and not confirmed:\n",
    ),
    Mutation(
        "Ein abgebrochener Werkzeugwechsel wird nicht gemeldet",
        TOOL_CHANGE,
        "        self._report_at = None\n        return self.aborted\n",
        "        self._report_at = None\n        return None\n",
    ),
    Mutation(
        "Auch ein gelungener Werkzeugwechsel gilt als abgebrochen",
        TOOL_CHANGE,
        "_KNOWN_AFTER_SECONDS = 0.3\n",
        "_KNOWN_AFTER_SECONDS = 0.0\n",
    ),
    Mutation(
        "Das genannte Werkzeug beendet den Zweifel nicht",
        TOOL_CHANGE,
        "        if self.aborted is not None and in_spindle != self.aborted.in_spindle:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine bestätigt leere Spindel beendet den Zweifel nicht",
        TOOL_CHANGE,
        "        elif confirmed:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Von zwei Bestätigungen zugleich bekommt eine keine Antwort",
        TOOL_CHANGE,
        "        if self._confirmation is not None or (request, tool)",
        "        if (request, tool)",
    ),
    Mutation(
        "Vor dem Start fragt niemand nach einem abgebrochenen Werkzeugwechsel",
        PROGRAM_CHECK,
        "    if isinstance(preview, Summary) and preview.first_tool != aborted.in_spindle:\n",
        "    if True:\n",
    ),
    Mutation(
        "Ohne Vorschau fragt niemand nach dem Werkzeug in der Spindel",
        PROGRAM_CHECK,
        "    if isinstance(preview, Summary) and preview.first_tool != aborted.in_spindle:\n",
        "    if getattr(preview, 'first_tool', None) != aborted.in_spindle:\n",
    ),
    Mutation(
        "Eine leere Spindel zählt nicht als das erste Werkzeug",
        RECORDER,
        "            self._first_tool = used.number\n",
        "            self._first_tool = used.number or None\n",
    ),
    Mutation(
        "Nach einem Werkzeug, das LinuxCNC noch verlangt, fragt auch die Startprüfung",
        RECORDER,
        "        if self._first_tool is None and self._tool_changes == 0:\n",
        "        if self._first_tool is None:\n",
    ),
    Mutation(
        "Von einem abgebrochenen Wechsel erfährt die Startprüfung nichts",
        SIMULATOR,
        "AbortedChange.from_document(aborted) if aborted is not None else None,\n",
        "None,\n",
    ),
    Mutation(
        "Eine schräge Fahrt durch die fertige Kontur fällt nicht auf",
        RECORDER,
        "        lines.setdefault(self.line, sideways)\n",
        "        pass\n",
    ),
    Mutation(
        "Eine schräge Fahrt, die harmlos scheint, bleibt ungesagt",
        PROGRAM_CHECK,
        "        if preview.slanting_move_in_air is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein Bogen fährt schräg durch die Kontur, und niemand merkt es",
        RECORDER,
        "            self._notice_slant(points[-1])\n",
        "",
    ),
    Mutation(
        "Vor einer schrägen Fahrt fragt niemand",
        PROGRAM_CHECK,
        "        if preview.slanting_move is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Von weiteren schrägen Fahrten erfährt niemand",
        RECORDER,
        "len(lines) - 1",
        "0",
    ),
    Mutation(
        "Ein X im Satz mit M6 verdeckt, dass Z davor schräg nach oben fährt",
        RECORDER,
        "        if not self._clears_for_change:\n            if self._view.is_compensating",
        "        if True:\n            if self._view.is_compensating",
    ),
    Mutation(
        "Wer X nennt, fährt trotzdem ungewollt schräg",
        RECORDER,
        "self._view.is_compensating or self._text.names_x_or_y(self._sequence)",
        "self._view.is_compensating",
    ),
    Mutation(
        "Ein Weg, den die Radiuskorrektur zurückhielt, gilt als schräge Fahrt",
        RECORDER,
        "self._view.is_compensating or self._text.names_x_or_y(self._sequence)",
        "self._text.names_x_or_y(self._sequence)",
    ),
    Mutation(
        "In Zoll fällt eine schräge Fahrt nicht auf",
        RECORDER,
        "            scale = self._unit_mm(None)\n            x, y, z = self._view.position\n",
        "            scale = 1.0\n            x, y, z = self._view.position\n",
    ),
    Mutation(
        "G28 ohne Achse gilt als schräge Fahrt",
        RECORDER,
        "            if math.dist(end[:2], believed[:2]) > _SAME_PLACE_MM:\n",
        "            if False:\n",
    ),
    Mutation(
        "Auch hoch über dem Werkstück fragt es nach einer schrägen Fahrt",
        RECORDER,
        "self._slanting_in_air if self._stays_above(end) else self._slanting",
        "self._slanting",
    ),
    Mutation(
        "Am Anfang gilt das Werkzeug als über dem Werkstück",
        RECORDER,
        "        if not self.paths or (descends and",
        "        if (descends and",
    ),
    Mutation(
        "Vor dem ersten Schnitt gilt auch eine Fahrt nach unten als harmlos",
        RECORDER,
        "        if not self.paths or (descends and self._cut_at_mm == _NEVER_MM):\n",
        "        if not self.paths:\n",
    ),
    Mutation(
        "Schräg nach unten ins Teil gilt als harmlos",
        RECORDER,
        "        lowest = min(begins, ends)\n",
        "        lowest = begins\n",
    ),
    Mutation(
        "Nach G49 gilt das Werkzeug als herausgefahren",
        RECORDER,
        "        return point[2] + self._tool_offset[2] - self._tools[0].length_mm\n",
        "        return point[2]\n",
    ),
    Mutation(
        "Wer im Eilgang neben dem Teil auf Tiefe fährt, gilt gleich darüber als frei",
        RECORDER,
        "        if descends:\n            self._descended_from_mm",
        "        if descends and cuts:\n            self._descended_from_mm",
    ),
    Mutation(
        "Nach einem Schnitt ohne Eintauchen gilt das Werkzeug als über dem Werkstück",
        RECORDER,
        "        return lowest > self._cut_at_mm and ",
        "        return ",
    ),
    Mutation(
        "Wenig höher in derselben Tasche gilt das Werkzeug als über dem Werkstück",
        RECORDER,
        " and lowest > self._plunged_from_mm - _SAME_PLACE_MM\n",
        "\n",
    ),
    Mutation(
        "Ein voller Kreis gilt nicht als Schnitt",
        RECORDER,
        "        is_sideways = len(points) > 1 or end[:2]",
        "        is_sideways = end[:2]",
    ),
    Mutation(
        "Nach einer neuen Drehung sucht niemand nach schrägen Fahrten",
        PROGRAM_TEXT,
        "        self.may_mislead = self.compensates or ",
        "        self.may_mislead = self.compensates and ",
    ),
    Mutation(
        "Das X in FIX gilt als Weg in X",
        PROGRAM_TEXT,
        r"(?<![a-z])[xy@^]",
        r"[xy@^]",
    ),
    Mutation(
        "Das X in XOR gilt als Weg in X",
        PROGRAM_TEXT,
        r"[xy@^](?!or)",
        r"[xy@^]",
    ),
    Mutation(
        "Ein Programm mit Bewegung im Satz des Wechsels läuft ungeprüft",
        RECORDER,
        "        if was_clearing:\n",
        "        if False:\n",
    ),
    Mutation(
        "Im Satz des Wechsels gilt die Lage in der alten Einheit",
        RECORDER,
        "            self._tell()\n            return\n",
        "            return\n",
    ),
    Mutation(
        "Nach dem Werkzeugwechsel gilt wieder die Zeile der Bewegung davor",
        ACTIVITY,
        "        if since == 0.0 or (is_same and since <= _COASTS_MM):\n",
        "        if False:\n",
    ),
    Mutation(
        "Läuft Z vor dem Wechsel aus, springt die Zeile zurück",
        ACTIVITY,
        "        if since == 0.0 or (is_same and since <= _COASTS_MM):\n",
        "        if since == 0.0:\n",
    ),
    Mutation(
        "Nach dem Wechsel fehlt die Zeile einer kurzen Bewegung",
        ACTIVITY,
        "        if since == 0.0 or (is_same and since <= _COASTS_MM):\n",
        "        if since <= _COASTS_MM:\n",
    ),
    Mutation(
        "Steckt das Werkzeug schon, springt die Zeile nach der Fahrt nach oben zurück",
        ACTIVITY,
        "        if observation.tool_change or observation.clearing:\n",
        "        if observation.tool_change:\n",
    ),
    Mutation(
        "Dass Z vor einem Wechsel nach oben fährt, erfährt niemand",
        READINGS,
        "        clearing=_clears_for_change(stat),\n",
        "        clearing=False,\n",
    ),
    Mutation(
        "Nach einem Werkzeugwechsel ändert sich die Zeile nie mehr",
        ACTIVITY,
        "        if since == 0.0 or (is_same and since <= _COASTS_MM):\n",
        "        if self._changed_at_mm >= 0.0:\n",
    ),
    Mutation(
        "Die Vorschau im Lauf beginnt mitten im Programm",
        PROGRAM_RUNNER,
        "            if run is not None and run.preview_revision == self._preview_revision:\n",
        "            if False:\n",
    ),
    Mutation(
        "Der Zeiger zählt die Pfade einer anderen Vorschau",
        PROGRAM_RUNNER,
        "            if run.preview_revision == self._preview_revision:\n",
        "            if True:\n",
    ),
    Mutation(
        "Ein Programm außerhalb des Verfahrwegs startet",
        PROGRAM_CHECK,
        "            if outside and line is not None:\n",
        "            if False:\n",
    ),
    Mutation(
        "Nur das obere Ende des Verfahrwegs zählt",
        PROGRAM_CHECK,
        "extent.min_mm < low - margin),",
        "False),",
    ),
    Mutation(
        "Ein fehlendes Werkzeug gilt nur als Warnung",
        PROGRAM_CHECK,
        "_TO_CONFIRM: Final[frozenset[FindingCode]] = frozenset(\n    {\n",
        '_TO_CONFIRM: Final[frozenset[FindingCode]] = frozenset(\n    {\n        "tool_missing",\n',
    ),
    Mutation(
        "Ohne Vorschau gilt alles als geprüft",
        PROGRAM_CHECK,
        "        findings.append(_without_preview(preview, situation))\n",
        "        pass\n",
    ),
    Mutation(
        "Ein gelöschtes Werkzeug in der Spindel fällt nicht auf",
        PROGRAM_CHECK,
        "(*preview.missing_tools, *preview.tools)",
        "preview.missing_tools",
    ),
    Mutation(
        "Ein fehlendes G43 nach dem Wechsel fällt nicht auf",
        RECORDER,
        "            differs = abs(now.excess_mm - first.excess_mm) > _SAME_LENGTH_MM\n",
        "            differs = False\n",
    ),
    Mutation(
        "Ohne G43 am Anfang wird das falsche Werkzeug genannt",
        RECORDER,
        "wrong = now if abs(now.excess_mm) > _SAME_LENGTH_MM else first",
        "wrong = now",
    ),
    Mutation(
        "Verweilen am Anfang fehlt in der Dauer",
        RECORDER,
        "            self._early_dwell_seconds += max(0.0, seconds)\n",
        "            pass\n",
    ),
    Mutation(
        "Zwei Lade-Kommandos laufen ineinander",
        PROGRAM_RUNNER,
        "        async with self._loading:\n",
        "        if True:\n",
    ),
    Mutation(
        "Ein abgelehntes Laden löscht auch die geöffnete Laufkopie",
        RUN_COPY,
        "        self._place.forget(copy.path)\n        self._paths.discard(copy.path)\n",
        "        for path in self._paths:\n            self._place.forget(path)\n",
    ),
    Mutation(
        "Ein zweites Gerät behält beim Start eine alte Vorschau",
        PROGRAM_RUNNER,
        "        if self._shown_jobs - {checked.job.key}:\n",
        "        if checked.job.key not in self._shown_jobs:\n",
    ),
    Mutation(
        "Eine überholte Vorschau liefert einen Fehler statt der neuen",
        PROGRAM_RUNNER,
        "            except PreviewOutdatedError:\n                continue",
        "            except PreviewOutdatedError:\n                raise",
    ),
    Mutation(
        "Veraltete Prüfungen füllen den Speicher",
        PROGRAM_RUNNER,
        "                del self._checks[check_id]\n",
        "                pass\n",
    ),
    Mutation(
        "Überholte Vorschauen halten die Startprüfung auf",
        PREVIEWS,
        "                    rendering.task.cancel()\n",
        "                    pass\n",
    ),
    Mutation(
        "Eine volle Platte gilt für immer als Fehlschlag",
        PREVIEWS,
        'return not isinstance(error, PreviewError) or error.reason == "internal_error"',
        "return False",
    ),
    Mutation(
        "Eine Anzeige bricht die Startprüfung ab",
        PREVIEWS,
        "                if not rendering.purposes:\n                    rendering.task.cancel()\n",
        "                rendering.task.cancel()\n",
    ),
    Mutation(
        "Eine überlange erste Zeile gilt als gültig",
        INTERPRETER,
        "    if too_long is not None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Ein Fehler des Servers gilt als Fehler im Programm",
        STATUS_STREAM,
        "        # Was keinen Grund nennt, liegt nie am Programm.\n"
        '        reason = _contract_reason(error, fallback="internal_error")\n',
        '        reason = _contract_reason(error, fallback="program_invalid")\n',
    ),
    Mutation(
        "G43 mit einem Werkzeug ohne Länge gilt als G49",
        RECORDER,
        'block is not None and block.has("g", 43.0, 43.1, 43.2)',
        "False",
    ),
    Mutation(
        "Stellt ein Unterprogramm G49 wieder her, heißt es „mit G43“",
        RECORDER,
        'block is not None and block.has("g", 43.0, 43.1, 43.2)',
        'block is None or not block.has("g", 49.0)',
    ),
    Mutation(
        "Ein Bogen zählt nur bis zu seinem Ende",
        RECORDER,
        "        self._stretch_arc(arc)\n",
        "",
    ),
    Mutation(
        "Die Vorschau vergisst die Drehung des Nullpunkts",
        RECORDER,
        "math.cos(math.radians(degrees)), math.sin(math.radians(degrees))",
        "1.0, 0.0",
    ),
    Mutation(
        "Die Vorschau zeichnet Sätze, die die Maschine überspringt",
        RECORDER,
        "        return SKIPS_OPTIONAL_BLOCKS\n",
        "        return False\n",
    ),
    Mutation(
        "Die Vorschau beginnt am Maschinennullpunkt",
        INTERPRETER,
        '        f"G53 G0 {place}",\n',
        '        "G53 G0 X0 Y0 Z0",\n',
    ),
    Mutation(
        "Werkzeuge werden mit ihrer Tasche verwechselt",
        INTERPRETER,
        "            place: known.get(number, ToolData(number, 0.0, 0.0))\n",
        "            number: known.get(number, ToolData(number, 0.0, 0.0))\n",
    ),
    Mutation(
        "Ändert ein Programm Werkzeuglängen, merkt es niemand",
        RECORDER,
        "                self._tool_table_line = self.line\n",
        "                pass\n",
    ),
    Mutation(
        "G10 L0 verwirft unbemerkt Bewegungen",
        RECORDER,
        '            if block.has("l", 0.0):\n',
        "            if False:\n",
    ),
    Mutation(
        "Ein Parameter von früher gilt als 0",
        INTERPRETER,
        "_without_earlier_values(initial) if earlier_values_unknown else initial\n",
        "initial\n",
    ),
    Mutation(
        "Das Ergebnis eines früheren Unterprogramms gilt als 0",
        RECORDER,
        "                self._view.forget_earlier_values()\n",
        "                pass\n",
    ),
    Mutation(
        "Eine Warnung im Unterprogramm nennt die Zeile des Aufrufs",
        INTERPRETER,
        "isinstance(fault, _InterpreterError) and self._text.has_calls",
        "False",
    ),
    Mutation(
        "Die Vorschau beginnt mit dem Nullpunkt aus der Parameterdatei",
        INTERPRETER,
        "        *start.offsets.lines_to_restore(PROGRAM_START_CODES),\n",
        "        PROGRAM_START_CODES,\n        start.offsets.wcs.upper(),\n",
    ),
    Mutation(
        "Ohne M2 am Ende ist gar nichts geprüft",
        INTERPRETER,
        "            recorder.note_missing_end()\n            return\n",
        "            pass\n",
    ),
    Mutation(
        "Was sperrt, lässt sich ohne Vorschau bestätigen",
        INTERPRETER,
        "            fault.unsupported = recorder.unsupported\n",
        "",
    ),
    Mutation(
        "Eine Wiederholung mit M98 L startet ohne Vorschau",
        INTERPRETER,
        "            fault.unsupported = fault.unsupported or text.counted_call()\n",
        "",
    ),
    Mutation(
        "Der Bahnanfang ist auf sechs Stellen gerundet",
        INTERPRETER,
        'f"{axis}{value:.9f}"',
        'f"{axis}{value:.6f}"',
    ),
    Mutation(
        "Auch ein ausgeblendetes M98 mit L sperrt",
        PROGRAM_TEXT,
        ' and not line.startswith(b"/")',
        "",
    ),
    Mutation(
        "Hinter dem letzten % zählt noch jede Zeile",
        PROGRAM_TEXT,
        "                break  # Weiter liest LinuxCNC nicht.\n",
        "                pass\n",
    ),
    Mutation(
        "Ein berechnetes G64 oder G41 fällt nicht auf",
        RECORDER,
        'block.has("dlpq")',
        'block.has("l")',
    ),
    Mutation(
        "Nach M66 fällt ein berechneter Parameter nicht auf",
        PROGRAM_TEXT,
        "            if measures and _READ_BY_NUMBER.search(line) is not None:\n",
        "            if False:\n",
    ),
    Mutation(
        "LinuxCNC zählt Wiederholungen nach einem Stopp falsch weiter",
        PROGRAM_TEXT,
        '                    return Unsupported("counted_call", number)\n',
        "                    return None\n",
    ),
    Mutation(
        "Vor dem Programmende vergleicht niemand mehr die Lage",
        PROGRAM_TEXT,
        "m(?!0*(?:[7-9]|",
        "m(?!0*(?:[27-9]|",
    ),
    Mutation(
        "Beim Verlassen eines Unterprogramms schlägt der Vergleich fehl",
        RECORDER,
        "        if self._text.is_control(self._sequence):\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein Wert, den erst die Maschine misst, fällt nicht auf",
        INTERPRETER,
        "    open_values = (text.first_open_value(), ",
        "    open_values = (None, ",
    ),
    Mutation(
        "Ein Spline startet, obwohl LinuxCNC ihn anders fährt",
        RECORDER,
        '            self._refuse("spline")\n',
        "            pass\n",
    ),
    Mutation(
        "Volle Umdrehungen, die LinuxCNC auslässt, fallen nicht auf",
        RECORDER,
        '                self._refuse("several_turns")\n',
        "                pass\n",
    ),
    Mutation(
        "Mehrere Umdrehungen sperren auch, wenn LinuxCNC sie fährt",
        RECORDER,
        "radius * (1 - math.cos(last_turn / 2)) < self._straightens_below_mm",
        "self._straightens_below_mm",
    ),
    Mutation(
        "Ganze Umdrehungen gelten als letzte Umdrehung ohne Länge",
        RECORDER,
        "                last_turn += TURN\n",
        "                pass\n",
    ),
    Mutation(
        "M72 holt eine Bahntoleranz zurück, von der niemand weiß",
        RECORDER,
        "self._straightens_below_mm = self._restored_mm = text.coarsest_restored_mm",
        "self._straightens_below_mm = self._restored_mm = 0.0",
    ),
    Mutation(
        "Eine Bahntoleranz in Zoll kommt in Millimetern zurück",
        PROGRAM_TEXT,
        "coarsest * (25.4 if in_inches else 1.0)",
        "coarsest",
    ),
    Mutation(
        "Eine berechnete Bahntoleranz gilt als keine",
        PROGRAM_TEXT,
        "math.inf if value is None else value",
        "value or 0.0",
    ),
    Mutation(
        "Bei G64 P Q zählt für Bögen das P",
        PROGRAM_TEXT,
        'for letter in "qp":',
        'for letter in "pq":',
    ),
    Mutation(
        "Eine Bahntoleranz unter 0,005 gilt als keine",
        PROGRAM_TEXT,
        ' if letter in b"gmtl" else float(number)',
        "",
    ),
    Mutation(
        "Mit Radiuskorrektur verschwindet ein voller Kreis unbemerkt",
        RECORDER,
        "            if self._circles_seen[line] < wanted:\n",
        "            if False:\n",
    ),
    Mutation(
        "Von zwei Kreisen derselben Zeile genügt einer",
        RECORDER,
        "            if self._circles_seen[line] < wanted:\n",
        "            if not self._circles_seen[line]:\n",
    ),
    Mutation(
        "Endet ein Programm mitten in der Radiuskorrektur, fehlt der Schluss",
        RECORDER,
        "        if self._view.is_compensating:\n",
        "        if False:\n",
    ),
    Mutation(
        "Nach einem Unterprogramm sieht niemand nach dem Kreis",
        PROGRAM_TEXT,
        "matters = jumps or is_arc or after_arc",
        "matters = is_arc or after_arc",
    ),
    Mutation(
        "Eine berechnete Nummer versteckt die Radiuskorrektur",
        PROGRAM_TEXT,
        r're.compile(rb"g(?:0*4[12](?!\d)|\D)")',
        r're.compile(rb"g0*4[12](?!\d)")',
    ),
    Mutation(
        "Hinter dem letzten % steht noch eine Marke",
        PROGRAM_TEXT,
        '_CONTROL_OR_FRAME: Final = re.compile(rb"%|/?',
        '_CONTROL_OR_FRAME: Final = re.compile(rb"/?',
    ),
    Mutation(
        "Ein Kreis, den LinuxCNC auslassen kann, startet trotzdem",
        RECORDER,
        '            self._refuse("lost_circle")\n',
        "            pass\n",
    ),
    Mutation(
        "Ein Gewinde dazwischen soll den Kreis retten",
        RECORDER,
        ("        if not pitch_mm:\n            # Das Ende einer"),
        ("        if True:\n            # Das Ende einer"),
    ),
    Mutation(
        "Dass ein Bogen ungenau endet, bleibt ohne Folgen",
        ARCS,
        "            driven = certain or onwards\n",
        "            driven = True\n",
    ),
    Mutation(
        "Ein voller Kreis, der ein wenig weiter außen endet, gilt als Bogen",
        RECORDER,
        "aside = abs(reach[0] * leave[1] - reach[1] * leave[0]) / max(radius, _NOWHERE_MM)",
        "aside = math.dist(reach, leave)",
    ),
    Mutation(
        "Ein voller Kreis, der eine Spur daneben beginnt, gilt als sicher",
        ARCS,
        "aside > max(_NOWHERE_MM, 2 * miss)",
        "aside > 2 * miss",
    ),
    Mutation(
        "Ein Weg, den LinuxCNC weglässt, gilt als Gerade",
        ARCS,
        "max(map(abs, distance)) >= _DROPPED_MM",
        "True",
    ),
    Mutation(
        "Ein Kreis gegen die Fahrtrichtung geht unbemerkt verloren",
        ARCS,
        " and _dot(arc.heading(0.0), self._heading) > -1e-6",
        "",
    ),
    Mutation(
        "Ein Kreis nach zwei Halbkreisen geht unbemerkt verloren",
        ARCS,
        "onwards = self._beyond and _dot(",
        "onwards = _dot(",
    ),
    Mutation(
        "Der zweite von zwei Kreisen geht unbemerkt verloren",
        ARCS,
        "        if same_place and miss <= _HARMLESS:\n",
        "        if same_place:\n            miss = 0.0\n",
    ),
    Mutation(
        "Nach sehr vielen Kreisen fällt die letzte Stelle nicht auf",
        ARCS,
        "            self._miss_mm = miss + radius * _LAST_DIGIT\n",
        "            self._miss_mm = miss\n",
    ),
    Mutation(
        "Im gedrehten System gilt jeder Halbkreis als genau",
        ARCS,
        "        elif is_half and sorted(map(abs, arc.outward(0.0)))[1] < _ROUNDING_MM:\n",
        "        elif is_half:\n",
    ),
    Mutation(
        "Übliche Halbkreise entlang einer Achse gelten als ungenau",
        ARCS,
        "        elif is_half and sorted(map(abs, arc.outward(0.0)))[1] < _ROUNDING_MM:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Ein Halbkreis, der ungenau beginnt, gilt als genau",
        ARCS,
        "(aside + miss) * max(radius, 1.0) < _HARMLESS",
        "aside * max(radius, 1.0) < _HARMLESS",
    ),
    Mutation(
        "Ein kleiner Halbkreis nach einem großen gilt als genau",
        ARCS,
        "nearest = max(aside - 2 * miss, ",
        "nearest = max(aside, ",
    ),
    Mutation(
        "Nur Bögen von genau 180 Grad gelten als ungenau",
        ARCS,
        "radius * min(_WORST_ANGLE, _LAST_DIGIT * radius / nearest)",
        "radius * (_WORST_ANGLE if aside < _ROUNDING_MM else 0.0)",
    ),
    Mutation(
        "Winzige Halbkreise gelten als genau",
        ARCS,
        "            if nearest * radius < 2 * _FULL_CIRCLE:\n",
        "            if False:\n",
    ),
    Mutation(
        "Auch nach einer Geraden gilt das Ende als ungenau",
        ARCS,
        "max(map(abs, distance)) >= _DROPPED_MM:\n            self._miss_mm = 0.0\n",
        "max(map(abs, distance)) >= _DROPPED_MM:\n            pass\n",
    ),
    Mutation(
        "Eine flache Spirale gilt als Halbkreis",
        ARCS,
        "is_half = not returns and ",
        "is_half = ",
    ),
    Mutation(
        "LinuxCNC rundet jede Ecke, so weit es will",
        STATE_MACHINE,
        "G64 P0.05 Q0",
        "G64",
    ),
    Mutation(
        "Die Prüfung kennt Längen aus G10 L1 nicht",
        SIMULATOR,
        "        return reported or ToolsInUse(",
        "        return ToolsInUse(",
    ),
    Mutation(
        "Die Prüfung rechnet mit einer Tabelle, die LinuxCNC noch ablehnen kann",
        SIMULATOR,
        "        reported = self._control.tools if self._control is not None else None\n",
        "        reported = None\n",
    ),
    Mutation(
        "Die Vorschau hält jedes Nullpunktsystem für G54",
        OFFSETS,
        '        system = COORDINATE_SYSTEMS.index(document["wcs"]) + 1\n',
        "        system = 1\n",
    ),
    Mutation(
        "Ein Vorschauprozess darf weitere Prozesse starten",
        WORKER,
        "    _limit(resource.RLIMIT_NPROC, 0)\n",
        "",
    ),
    Mutation(
        "Eine Vorschau darf allen Speicher nehmen",
        WORKER,
        "    _limit(resource.RLIMIT_AS, _MEMORY_BYTES)\n",
        "",
    ),
    Mutation(
        "Die Vorschau teilt sich die Werkzeugdaten mit LinuxCNC",
        PREVIEWS,
        '        "HOME": str(directory),\n',
        '        "HOME": os.path.expanduser("~"),\n',
    ),
    Mutation(
        "Die Vorschau tritt dem HAL der Maschine bei",
        PREVIEWS,
        "HAL_PIN_VARS = 0",
        "HAL_PIN_VARS = 1",
    ),
    Mutation(
        "Gesperrter Code erreicht den Vorschauinterpreter",
        PREVIEWS,
        "        if unsafe is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Wer in Vorschauen blättert, hält den Start auf",
        PREVIEWS,
        "        rendering.purposes.add(purpose)\n        self._slots",
        '        rendering.purposes.add("library")\n        self._slots',
    ),
    Mutation(
        "Die Startprüfung wartet hinter der Bibliothek auf dasselbe Programm",
        PREVIEWS,
        "        rendering.purposes.add(purpose)\n        self._slots.look_again()\n",
        "        rendering.purposes.add(purpose)\n",
    ),
    Mutation(
        "Eine geteilte Anzeige besetzt den Platz der Startprüfung",
        PREVIEWS,
        "purpose = max(usable, ",
        "purpose = min(usable, ",
    ),
    Mutation(
        "Ein abgebrochener Entwurf lässt seinen Ordner liegen",
        PREVIEWS,
        "            await asyncio.wait({writing})\n",
        "",
    ),
    Mutation(
        "Ein überlasteter Rechner bekommt keinen zweiten Versuch",
        PREVIEWS,
        '                "überlastet.",\n                reason="internal_error",\n',
        '                "überlastet.",\n                reason="preview_limit",\n',
    ),
    Mutation(
        "Leerzeichen verstecken LOGOPEN",
        UNSAFE_CODE,
        '    compact = _IGNORED.sub("", text).lower()\n',
        "    compact = text.lower()\n",
    ),
    Mutation(
        "Ein Unterprogramm darf heißen, wie es will",
        UNSAFE_CODE,
        'r"[a-z0-9_.-]+"',
        'r".+"',
    ),
    Mutation(
        "In einer Schleife springt der Fortschritt",
        ROUTE,
        "        first = bisect_left(candidates, self._index)\n",
        "        first = 0\n",
    ),
    Mutation(
        "Die Restzeit kennt den Vorschubregler nicht",
        ROUTE,
        "        return rest.total(feed, rapid)\n",
        "        return rest.total()\n",
    ),
    Mutation(
        "Abseits der Bahn bleibt der alte Fortschritt stehen",
        ROUTE,
        "            self._lost = self._lost or since > _LOST_AFTER_MM\n",
        "",
    ),
    Mutation(
        "Ein geändertes Original bleibt unbemerkt",
        RUN_COPY,
        "                same = source.read_bytes() == self._copy.content\n",
        "                same = True\n",
    ),
    Mutation(
        "Die Grundlage der Prüfung mischt zwei Lagen",
        SIMULATOR,
        "        status = self._status()\n        tools = self.tools\n",
        "        self._parameters.read()\n"
        "        status = self._status()\n"
        "        tools = self.tools\n",
    ),
    Mutation(
        "Ein neuer Nullpunkt lässt die Vorschau stehen",
        PARAMETERS,
        "                self._version += 1\n",
        "                self._version += 0\n",
    ),
    Mutation(
        "Nach einem Abbruch rechnet LinuxCNC anders als angezeigt",
        OPERATIONS,
        "                yield from self._align_if_possible()\n",
        "",
    ),
    Mutation(
        "Ein Stopp stellt auf das Nullpunktsystem des vorigen Laufs zurück",
        OPERATIONS,
        "            self._to_restore = self._offsets\n",
        "",
    ),
    Mutation(
        "Ein Stopp während des Abgleichs übernimmt ein nie erreichtes G92",
        OPERATIONS,
        "        wanted = self._to_restore = self._offsets\n",
        "        wanted = self._offsets\n",
    ),
    Mutation(
        "Ein Programm hinterlässt seine modalen G-Codes",
        OPERATIONS,
        (
            "        # moves, its G20 is none that the operator has typed.\n"
            "        self._aligned = False\n"
        ),
        "        # moves, its G20 is none that the operator has typed.\n",
    ),
    Mutation(
        "Ein abgelehntes Programm hinterlässt sein Nullpunktsystem",
        OPERATIONS,
        "            self._run, self._to_restore = None, checked\n",
        "            self._run = None\n",
    ),
    Mutation(
        "Ein Not-Aus beim Aufräumen macht ein fertiges Teil schlecht",
        OPERATIONS,
        "            self._run.complete()\n",
        "            pass\n",
    ),
    Mutation(
        "Der Service erfährt vorausgelesene Versätze statt der geltenden",
        OPERATIONS,
        '            "offsets": offsets.as_document(),\n',
        '            "offsets": Offsets.of(self._driver.stat).as_document(),\n',
    ),
    Mutation(
        "Nach einem Abbruch zeigt der Bildschirm Versätze, die nicht gelten",
        OPERATIONS,
        "                offsets,\n                tool=",
        "                Offsets.of(self._driver.stat),\n                tool=",
    ),
    Mutation(
        "Ein spätes „Fortsetzen“ läuft über das nächste M0 hinweg",
        STATUS_STREAM,
        '    "program.resume": "Die Verbindung war zu langsam',
        '    "program.pause": "Die Verbindung war zu langsam',
    ),
    Mutation(
        "Nach jedem Not-Aus steht da, dass das Aufräumen scheiterte",
        OPERATIONS,
        "        if self._driver.powered:\n            # Ausgeschaltet kann es nicht gelingen.",
        "        if True:\n            # Ausgeschaltet kann es nicht gelingen.",
    ),
    Mutation(
        "Nach dem Einschalten bleibt der Interpreter, wo er war",
        OPERATIONS,
        "            self._aligned = self._alignment_failed = False\n",
        "            pass\n",
    ),
    Mutation(
        "Vor dem Start gleicht niemand den Interpreter ab",
        OPERATIONS,
        "        self._typed_modes = None\n        yield from self._align_interpreter()\n",
        "        self._typed_modes = None\n",
    ),
    Mutation(
        "Ein Stopp vergisst die modalen G-Codes des Bedieners",
        OPERATIONS,
        "                self._typed_modes = modes_of(driver.stat)\n",
        "                pass\n",
    ),
    Mutation(
        "Ein Stopp hält die modalen G-Codes des Programms für getippt",
        OPERATIONS,
        "            if self._run is None and self._aligned:\n",
        "            if True:\n",
    ),
    Mutation(
        "Der Abgleich nimmt den Nullpunkt, den der Interpreter gespeichert hat",
        OFFSETS,
        '{self.system} {_words(self.origin)} "\n            f"R{self.rotation_deg:.9f}",\n',
        '{self.system}",\n',
    ),
    Mutation(
        "Ein nie erreichtes G92 verschiebt den Nullpunkt des Bedieners",
        OFFSETS,
        'f"G52 {_words(self.g92)}"',
        '"G92.3"',
    ),
    Mutation(
        "Der Abgleich prüft die modalen G-Codes nicht",
        OFFSETS,
        "            and _g_codes(modes_of(stat)) <= _g_codes(modes)\n",
        "",
    ),
    Mutation(
        "Nach einem Fehler sieht niemand mehr nach dem geprüften Bereich",
        OPERATIONS,
        "        if self._run is None or wanted is None:\n",
        '        if self._run is None or wanted is None or self._run.outcome != "finished":\n',
    ),
    Mutation(
        "Ein Fehler ohne Text gilt als gelungener Lauf",
        DRIVER,
        "            if is_error and not text:\n",
        "            if False:\n",
    ),
    Mutation(
        "Ein Entwurf macht die Aktivierung eines Profils rückgängig",
        PROFILE_MANAGER,
        "        with self._writing:\n            self._store.mark_active(name, stand)\n",
        "        self._store.mark_active(name, stand)\n",
    ),
    Mutation(
        "An einer langsamen Platte lässt sich kein Programm laden",
        PROGRAM_RUNNER,
        "opened, without_own_delay(sent_at, began_at))",
        "opened, sent_at)",
    ),
    Mutation(
        "An einer langsamen Platte lässt sich keine Werkzeugtabelle speichern",
        COMMANDS,
        "                    sent_at = without_own_delay(sent_at, began_at)\n",
        "",
    ),
    Mutation(
        "Eine geltende Werkzeugtabelle heißt abgelehnt",
        TOOL_TABLE_STORE,
        "        except OSError as error:\n            # SAFETY: From here on",
        "        except ValueError as error:\n            # SAFETY: From here on",
    ),
    Mutation(
        "Jeder Status wartet auf die Festplatte",
        RUN_COPY,
        "            self._in_background(self._look)\n",
        "            self._look()\n",
    ),
    Mutation(
        "Eine hängende Platte hält das Ende des Service auf",
        RUN_COPY,
        "daemon=True",
        "daemon=False",
    ),
    Mutation(
        "Ein Programm startet mit einem anderen Nullpunkt als geprüft",
        OPERATIONS,
        "        if not checked.same_as(Offsets.of(driver.stat)):\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine MDI-Zeile fährt trotz misslungenem Abgleich",
        OPERATIONS,
        'sie ab, scheitert der Vorgang damit."""\n        if not self._aligned:\n',
        'sie ab, scheitert der Vorgang damit."""\n        if False:\n',
    ),
    Mutation(
        "Der Abgleich glaubt dem Status und fragt den Interpreter nicht",
        OFFSETS,
        "            and not interpreter_uses_another_system(stat)\n",
        "",
    ),
    Mutation(
        "Ein Stopp nennt eine Werkzeugtabelle abgelehnt, die LinuxCNC hat",
        OPERATIONS,
        "        if self._operation is not None and self._operation.cannot_be_undone:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine Werkzeugtabelle gilt, die LinuxCNC nicht übernahm",
        OPERATIONS,
        "        if not readings.tools_in_use(driver.stat).holds(tools):\n",
        "        if False:\n",
    ),
    Mutation(
        "Neue Werkzeuglängen erreichen den Service erst nach dem neuen Zähler",
        PROCESS,
        "            self._channel.send(tools)\n",
        "            self._outbox.append(tools)\n",
    ),
    Mutation(
        "Ein Programm startet mit Längen, die der Service nicht kennt",
        OPERATIONS,
        "        if self._notice_tools():\n            raise",
        "        if False:\n            raise",
    ),
    Mutation(
        "Ein Programm verlässt den geprüften Bereich und fährt weiter",
        OPERATIONS,
        "            self._watch_range()\n",
        "",
    ),
    Mutation(
        "Der geprüfte Bereich erreicht den Maschinenprozess nicht",
        PROGRAM_RUNNER,
        '            "checked_range": checked.check.checked_range,\n',
        '            "checked_range": None,\n',
    ),
    Mutation(
        "Ein Bereich, der nicht feststeht, bricht ein bestätigtes Programm ab",
        PROGRAM_CHECK,
        "any(f.code in _RANGE_UNKNOWN for f in self.findings)",
        "False",
    ),
    Mutation(
        "Eine zerschnittene Meldung beendet den Maschinenprozess",
        DRIVER,
        "            if not isinstance(cause, UnicodeDecodeError):\n",
        "            if True:\n",
    ),
    Mutation(
        "Meldungen ohne Ende überschwemmen den Service",
        OPERATIONS,
        "            if self._notes.admit():\n",
        "            if True:\n",
    ),
    Mutation(
        "Nach einem Werkzeugwechsel rechnet die Vorschau mit alter Lage",
        RECORDER,
        "self._view.tell_position(self._sequence, self._told_position())",
        "pass",
    ),
    Mutation(
        "Nach einem Bogen kennt der Interpreter seine Höhe nicht",
        RECORDER,
        "        self._curve(points, length, radius, (shares[0], shares[1], shares[2]))\n"
        "        self._tell_position()\n",
        "        self._curve(points, length, radius, (shares[0], shares[1], shares[2]))\n",
    ),
    Mutation(
        "Nach M66 rechnet die Vorschau von einem anderen Punkt weiter",
        RECORDER,
        "self._view.move_to(self._told_position())",
        "pass",
    ),
    Mutation(
        "Die Vorschau zeigt eine Bahn, der LinuxCNC widerspricht",
        RECORDER,
        "        self._verify()\n        if",
        "        if",
    ),
    Mutation(
        "Ein Spline beginnt, wo sich LinuxCNC verrechnet hat",
        RECORDER,
        '        if block.has("g", *_SPLINES):\n',
        "        if False:\n",
    ),
    Mutation(
        "Ein Vorschub im Satz des Werkzeugwechsels fällt nicht auf",
        RECORDER,
        "        self._asks_after = self._sequence\n        self._position_asked = True\n",
        "        self._position_asked = True\n",
    ),
    Mutation(
        "Eine Bewegung im Satz von M66 fällt nicht auf",
        RECORDER,
        "            self._asks_after = self._sequence\n            if not (",
        "            if not (",
    ),
    Mutation(
        "Auch ein Eilgang im Satz des Werkzeugwechsels sperrt",
        RECORDER,
        " and last is not None and last[1] is not None:",
        " and last is not None:",
    ),
    Mutation(
        "In einer Schleife aus einem Satz fällt ein ausgelassener Vorschub nicht auf",
        RECORDER,
        "            self._notice_lost_move()\n            return\n",
        "            return\n",
    ),
    Mutation(
        "Ein Drehzyklus fällt nicht auf",
        RECORDER,
        '        if block.has("g", *_TURNING_CYCLES):\n',
        "        if False:\n",
    ),
    Mutation(
        "Nach einem winzigen Weg fehlt der Kreis im Bild",
        RECORDER,
        "self._tip = end  # Von dort geht es weiter",
        "pass  # Von dort geht es weiter",
    ),
    Mutation(
        "Ein Programm ohne Vorschub besteht die Startprüfung",
        RECORDER,
        "        if self._feed_mm_min == 0 and not self._cuts_a_thread:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein Gewinde mit G33 verlangt einen Vorschub",
        RECORDER,
        "        if self._feed_mm_min == 0 and not self._cuts_a_thread:\n",
        "        if self._feed_mm_min == 0:\n",
    ),
    Mutation(
        "Ein Zollprogramm steht nach dem Wechsel woanders",
        RECORDER,
        "_MM if (self._view.in_inches if named is None else named == 20) else 1.0",
        "1.0",
    ),
    Mutation(
        "Der zweite Wechsel der Einheit verstellt die Werkzeuglänge",
        RECORDER,
        "        if self._view.in_inches != self._told_in_inches:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein voller Kreis mit etwas anderem Halbmesser am Ende fehlt",
        ARCS,
        "    if small or math.dist(start, end) < _FULL_CIRCLE:\n",
        "    if math.dist(start, end) < _FULL_CIRCLE:\n",
    ),
    Mutation(
        "Ein Halbkreis gilt als voller Kreis",
        ARCS,
        "    small = angle < 1.0 and",
        "    small = angle < math.pi and",
    ),
    Mutation(
        "Ein vertipptes H fällt bei nur einem Werkzeug nicht auf",
        RECORDER,
        "            if differs or (offset != 0 and abs(now.excess_mm) > _SAME_LENGTH_MM):\n",
        "            if differs:\n",
    ),
    Mutation(
        "Eigene M-Befehle fallen erst mitten im Programm auf",
        RECORDER,
        '        self._refuse("user_code")\n',
        "        pass\n",
    ),
    Mutation(
        "M6 ohne T nimmt, was zufällig vorgewählt ist",
        RECORDER,
        "        if not self._tool_selected:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein zweiter Wechsel ohne neues T scheitert erst mitten im Programm",
        RECORDER,
        "        self._tool_selected = False\n        tool =",
        "        tool =",
    ),
    Mutation(
        "M61 im Programm fällt nicht auf",
        RECORDER,
        '        if block.has("m", 61.0):\n',
        "        if False:\n",
    ),
    Mutation(
        "Ein berechneter Befehl fällt nicht auf",
        RECORDER,
        '            self._refuse("computed_code")\n',
        "            pass\n",
    ),
    Mutation(
        "Hinter einem Semikolon meldet LinuxCNC keine Marke",
        PROGRAM_TEXT,
        "(line if code is None else code[1])",
        "line",
    ),
    Mutation(
        "Leerzeilen vor dem % verschieben alle Befunde",
        PROGRAM_TEXT,
        'for_linuxcnc(program).split(b"\\n")',
        'program.split(b"\\n")',
    ),
    Mutation(
        "Leerzeilen vor dem % verschieben die laufende Zeile",
        RUN_COPY,
        "path.write_bytes(for_linuxcnc(content))",
        "path.write_bytes(content)",
    ),
    Mutation(
        "Ein Programm mit M99 läuft endlos",
        INTERPRETER,
        " or _repeat(text, recorder.line)",
        "",
    ),
    Mutation(
        "Ein befehlswidriges Programm startet trotzdem",
        PROGRAM_CHECK,
        '    if found is not None:\n        yield Finding("unsupported_code"',
        '    if False:\n        yield Finding("unsupported_code"',
    ),
    Mutation(
        "Ein befehlswidriges Programm ohne Vorschau startet trotzdem",
        PROGRAM_CHECK,
        "        findings.append(_without_preview(preview, situation))\n"
        "        findings.extend(_unsupported(preview))\n",
        "        findings.append(_without_preview(preview, situation))\n",
    ),
    Mutation(
        "Fehlende Werkzeuge verschwinden, wenn die Vorschau aufgibt",
        PROGRAM_CHECK,
        "        findings.extend(_missing(preview.missing_tools))\n",
        "",
    ),
    Mutation(
        "Die Prüfung beginnt an der gemessenen statt der befohlenen Lage",
        SIMULATOR,
        '                position_mm=_vector(machine["commanded_position"]),\n',
        '                position_mm=_vector(machine["position"]["machine"]),\n',
    ),
    Mutation(
        "Eine Parameterdatei mit Lücken gilt als vollständig",
        PARAMETERS,
        "            raise ParametersLostError\n",
        "            pass\n",
    ),
    Mutation(
        "Das Speichern eines Programms hält jeden Stopp auf",
        STATUS_STREAM,
        'await asyncio.to_thread(store.put, request.match_info["name"], text, seen)',
        'store.put(request.match_info["name"], text, seen)',
    ),
    Mutation(
        "Viele offene Kommandos halten den eigenen Stopp auf",
        STATUS_STREAM,
        "                is_stop = isinstance(action, str) and action in STOPPING_ACTIONS\n",
        "                is_stop = False\n",
    ),
    Mutation(
        "Die Oberfläche erfährt nicht, wie spät es beim Service ist",
        STATUS_STREAM,
        '                if message.get("type") == "clock.request":\n',
        "                if False:\n",
    ),
    Mutation(
        "Der Service nennt eine andere Uhr als die des Status",
        STATUS_STREAM,
        "    now = round(time.monotonic() * 1000)\n",
        "    now = round(time.time() * 1000)\n",
    ),
    Mutation(
        "Der Empfang eines Stopps bleibt unbestätigt",
        STATUS_STREAM,
        "                    session.outbox.post(_json_text(receipt))\n",
        "                    del receipt\n",
    ),
    Mutation(
        "Auch andere Kommandos bestätigt der Service beim Empfang",
        STATUS_STREAM,
        '                if is_stop and session.role == "operator":\n',
        '                if session.role == "operator":\n',
    ),
    Mutation(
        "Der Service verspricht Beobachtern einen Stopp",
        STATUS_STREAM,
        '                if is_stop and session.role == "operator":\n',
        "                if is_stop:\n",
    ),
    Mutation(
        "Ein wiederholter Stopp bricht fremde Arbeit ab",
        STATUS_STREAM,
        '            if first is not None and first["status"] == "accepted":\n',
        "            if False:\n",
    ),
    Mutation(
        "Ein gescheiterter Stopp lässt sich nicht wiederholen",
        STATUS_STREAM,
        '            if first is not None and first["status"] == "accepted":\n',
        "            if first is not None:\n",
    ),
    Mutation(
        "Wer immer dieselbe Kennung schickt, kann nur einmal stoppen",
        STATUS_STREAM,
        "        if is_resent:\n",
        "        if True:\n",
    ),
    Mutation(
        "Ein wiederholter Stopp kommt dem ersten in die Quere",
        STOP_MEMORY,
        "        return await asyncio.shield(answer)\n",
        "        return answer.result() if answer.done() else None\n",
    ),
    Mutation(
        "Der Service merkt sich jeden Stopp für immer",
        STOP_MEMORY,
        "        if len(self._stops) > MAXIMUM_REMEMBERED:\n",
        "        if False:\n",
    ),
    Mutation(
        "Der Stopp des einen Geräts gilt als der des anderen",
        STATUS_STREAM,
        '        stop = Stop(session.peer, str(command["action"]), command_id)\n',
        '        stop = Stop("", str(command["action"]), command_id)\n',
    ),
    Mutation(
        "Nach einem Stopp gilt auch das Ausschalten als erledigt",
        STATUS_STREAM,
        '        stop = Stop(session.peer, str(command["action"]), command_id)\n',
        '        stop = Stop(session.peer, "", command_id)\n',
    ),
    Mutation(
        "Ein Stopp von gestern gilt heute noch als erledigt",
        STOP_MEMORY,
        " or self._clock() - came_at > REMEMBERED_SECONDS:",
        ":",
    ),
    Mutation(
        "Eine abgerissene Wiederholung nimmt dem ersten Stopp die Antwort",
        STOP_MEMORY,
        "asyncio.shield(answer)",
        "answer",
    ),
    Mutation(
        "Eine Liste als Kommando trennt die Verbindung",
        STATUS_STREAM,
        "isinstance(action, str) and action in STOPPING_ACTIONS",
        "action in STOPPING_ACTIONS",
    ),
    Mutation(
        "Ein Profil wird aktiviert, während jemand es überschreibt",
        PROFILE_MANAGER,
        "with self._writing:\n            if name == self._activator.activating:\n"
        "                #",
        "if True:\n            if name == self._activator.activating:\n                #",
    ),
    Mutation(
        "Ein alter Befund sperrt den Start weiter",
        PROGRAM_RUNNER,
        "        if checked is None or checked.check.revision != self._machine.revision:\n"
        "            # Verbindlich vergleicht",
        "        if checked is None:\n            # Verbindlich vergleicht",
    ),
    Mutation(
        "Verlassene Entwürfe halten die Vorschau besetzt",
        PREVIEWS,
        '            if not rendering.waiting and rendering.purposes == {"library"}:\n',
        "            if False:\n",
    ),
    Mutation(
        "Ein Ergebnis verschwindet, bevor es jemand gelesen hat",
        PREVIEWS,
        " and rendering.finished_at < read_by_now",
        "",
    ),
    Mutation(
        "Ein zweiter Abbruch räumt den Ordner unter dem Schreibenden weg",
        PREVIEWS,
        "            while not writing.done():\n",
        "            if not writing.done():\n",
    ),
    Mutation(
        "Eine Vorschau überlebt den Service, für den sie rechnet",
        WORKER,
        "    ctypes.CDLL(None).prctl(1, signal.SIGKILL)\n",
        "",
    ),
    Mutation(
        "Der Status nennt Fortschritt neben der Bahn",
        ROUTE,
        "        self._lost = expected - end > _LOST_AFTER_MM\n",
        "        self._lost = False\n",
    ),
    Mutation(
        "Auch eine abgebrochene MDI-Zeile gilt als ausgeführt",
        OPERATIONS,
        "        if error is None and operation.line is not None:\n",
        "        if operation.line is not None:\n",
    ),
    Mutation(
        "Dass eine MDI-Zeile zu Ende ist, sagt niemand",
        OPERATIONS,
        '            if self._operation is not None and name == "mdi.execute":\n',
        "            if False:\n",
    ),
    Mutation(
        "Eine Ablehnung verrät nicht, dass nichts begonnen hat",
        OPERATIONS,
        "self._respond(command_id, reason, text, begun=False)",
        "self._respond(command_id, reason, text)",
    ),
    Mutation(
        "Kommt ein Kommando zu spät, heißt es, es habe vielleicht gewirkt",
        OPERATIONS,
        '"not_executed", why, begun=False)',
        '"not_executed", why)',
    ),
    Mutation(
        "Dass nichts begonnen hat, geht unterwegs verloren",
        CONTROL,
        'Answer(reason, text, begun, str(response["id"]))',
        'Answer(reason, text, True, str(response["id"]))',
    ),
    Mutation(
        "Zu welcher MDI-Zeile eine Antwort gehört, geht unterwegs verloren",
        CONTROL,
        'Answer(reason, text, begun, str(response["id"]))',
        "Answer(reason, text, begun)",
    ),
    Mutation(
        "Was schon begonnen hat und scheitert, gilt als nie geschehen",
        COMMANDS,
        "raise CommandRejectedError(result.reason, result.message, begun=result.begun)",
        "raise CommandRejectedError(result.reason, result.message)",
    ),
    Mutation(
        "Lehnt LinuxCNC ein Kommando ab, ist vergessen, was davor noch lief",
        COMMANDS,
        "                if error.begun:\n",
        "                if True:\n",
    ),
    Mutation(
        "Eine MDI-Zeile gilt als ausgeführt, sobald LinuxCNC sie annimmt",
        COMMANDS,
        "            if setting.act.is_typed:\n",
        "            if False:\n",
    ),
    Mutation(
        "Setzen zwei Geräte zugleich etwas, wartet das zweite, statt abgelehnt zu werden",
        COMMANDS,
        "        if self._setting.locked():\n",
        "        if False:\n",
    ),
    Mutation(
        "Startet ein Gerät, während ein anderes nullt, gilt beides als Werk des Programms",
        COMMANDS,
        "            async with self._alone():\n"
        "                await self.programs.start(params, arrived_at)\n",
        "            await self.programs.start(params, arrived_at)\n",
    ),
    Mutation(
        "Nach einem abgelehnten Start ist die letzte Handlung vergessen",
        PROGRAM_RUNNER,
        "            if not error.begun:\n",
        "            if False:\n",
    ),
    Mutation(
        "Was ein gescheiterter Start verstellt hat, gilt als Werk des Bedieners",
        PROGRAM_RUNNER,
        "            if not error.begun:\n",
        "            if True:\n",
    ),
    Mutation(
        "Nach einem abgelehnten Kommando ist vergessen, was davor noch lief",
        ZERO_POINTS,
        "self._doing, self._set_aside = self._set_aside, None",
        "self._doing = self._set_aside = None",
    ),
    Mutation(
        "Jede MDI-Zeile gilt als die, die zuletzt zu Ende kam",
        ZERO_POINTS,
        "    if doing.line is None or doing.line != finished:\n",
        "    if doing.line is None:\n",
    ),
    Mutation(
        "Dass die letzte MDI-Zeile zu Ende kam, erfährt die Notiz auf der Platte nicht",
        PARAMETERS,
        "self.zero_points.follow(now, finished)",
        "self.zero_points.follow(now)",
    ),
    Mutation(
        "Dass die letzte MDI-Zeile zu Ende kam, erfährt das nächste Kommando nicht",
        COMMANDS,
        "basis.wrong_axes, basis.finished_command)",
        "basis.wrong_axes)",
    ),
    Mutation(
        "Drei Achsen zählt der Dialog mit „und“ und „und“ auf",
        ZERO_QUESTIONS,
        "f\"{', '.join(some)} und {last}\" if some else last",
        '" und ".join((*some, last))',
    ),
    Mutation(
        "Nach einem Neustart ist vergessen, was der Bediener kennt",
        PARAMETERS,
        "self.zero_points.recall(self._known.saved, is_first_time=is_first_time, doubt=doubt)",
        "self.zero_points.recall(None, is_first_time=is_first_time, doubt=doubt)",
    ),
    Mutation(
        "Nach einem Update gilt als bekannt, was ein Programm verstellt hatte",
        PARAMETERS,
        "        is_first_time = not self._stored.exists() and not self._valid.exists()\n",
        "        is_first_time = True\n",
    ),
    Mutation(
        "Nach einem Absturz ohne Notiz gelten die Nullpunkte aus dem Speicher als bekannt",
        PARAMETERS,
        "        is_first_time = not self._stored.exists() and not self._valid.exists()\n",
        "        is_first_time = not self._stored.exists()\n",
    ),
    Mutation(
        "Auch beim allerersten Start gilt jeder Nullpunkt als vergessen",
        ZERO_POINTS,
        "self._begins_with = Known.at_first if is_first_time else Known.forgotten",
        "self._begins_with = Known.forgotten",
    ),
    Mutation(
        "Ohne Notiz gilt jeder Nullpunkt als bekannt",
        ZERO_POINTS,
        "self._begins_with = Known.at_first if is_first_time else Known.forgotten",
        "self._begins_with = Known.at_first",
    ),
    Mutation(
        "Auch wer nur in Maschinenkoordinaten fährt, arbeitet scheinbar in G54",
        RECORDER,
        "        if not any(placed):\n            return\n",
        "",
    ),
    Mutation(
        "Auch der Eilgang zählt als Fräsen",
        RECORDER,
        'cuts = motion == "feed" and not is_probe and _may_cut(start, end)',
        "cuts = not is_probe and _may_cut(start, end)",
    ),
    Mutation(
        "Auch gerade nach oben zählt als Fräsen",
        RECORDER,
        'cuts = motion == "feed" and not is_probe and _may_cut(start, end)',
        'cuts = motion == "feed" and not is_probe',
    ),
    Mutation(
        "Ein gerader Schnitt zählt nicht als Fräsen",
        RECORDER,
        'cuts = motion == "feed" and not is_probe and _may_cut(start, end)',
        "cuts = False",
    ),
    Mutation(
        "Wer nur zur Seite fräst, fräst scheinbar nicht",
        RECORDER,
        "return end[2] < start[2] - _SAME_PLACE_MM or math.dist(start[:2], "
        "end[:2]) > _SAME_PLACE_MM",
        "return end[2] < start[2] - _SAME_PLACE_MM",
    ),
    Mutation(
        "Wer gerade nach unten bohrt, fräst scheinbar nicht",
        RECORDER,
        "return end[2] < start[2] - _SAME_PLACE_MM or math.dist(start[:2], "
        "end[:2]) > _SAME_PLACE_MM",
        "return math.dist(start[:2], end[:2]) > _SAME_PLACE_MM",
    ),
    Mutation(
        "Eine Höhe aus G53 zählt, als stammte sie aus dem Nullpunktsystem",
        RECORDER,
        "            if by_machine[axis]:\n",
        "            if False:\n",
    ),
    Mutation(
        "Nach einem Werkzeugwechsel zählt die Höhe noch, als stammte sie aus dem Programm",
        RECORDER,
        "placed, by_machine = (False, False, False), (False, False, True)",
        "placed, by_machine = (False, False, False), (False, False, False)",
    ),
    Mutation(
        "Zurück in einem bekannten System, zählt die Höhe noch aus dem anderen",
        RECORDER,
        "        self._nothing_new_in = None  # Kommt es dorthin zurück, zählt "
        "jeder Satz wieder.\n",
        "",
    ),
    Mutation(
        "Mit G28 fährt ein Programm scheinbar an eine Stelle im Nullpunktsystem",
        PROGRAM_TEXT,
        "        goes_home = _FIXED_PLACE.search(code) is not None\n        if not goes_home and",
        "        goes_home = False\n        if not goes_home and",
    ),
    Mutation(
        "Mit G53 fährt ein Programm scheinbar an eine Stelle im Nullpunktsystem",
        PROGRAM_TEXT,
        "        if not goes_home and _MACHINE_COORDINATES.search(code) is None:\n",
        "        if not goes_home:\n",
    ),
    Mutation(
        "Fährt G28 ohne Achse alle zur festen Stelle, merkt es die Vorschau nicht",
        PROGRAM_TEXT,
        "        is_all = goes_home and _ANY_AXIS.search(code) is None\n",
        "        is_all = False\n",
    ),
    Mutation(
        "Wo ein bestätigtes Programm nur fährt, gilt auch ein verstellter Nullpunkt als gesehen",
        ZERO_POINTS,
        "for use in uses for axis in use.cut_axes",
        "for use in uses for axis in use.axes",
    ),
    Mutation(
        "Fährt ein Programm für G55 in G54 nur hoch, zählt es als eines für G54",
        ZERO_POINTS,
        "        works_in = {use.system for use in uses if use.cuts} or "
        "{use.system for use in uses}\n",
        "        works_in = {use.system for use in uses}\n",
    ),
    Mutation(
        "Nach dem Bestätigen eines anderen Systems fragt der Dialog jedes Mal wieder",
        ZERO_POINTS,
        "        if self.last_system in works_in and self.zeroed <= {self.last_system}:\n",
        "        if True:\n",
    ),
    Mutation(
        "Jeder Start löscht, welches System der Bediener zuletzt gewählt hat",
        ZERO_POINTS,
        "        if self.last_system in works_in and self.zeroed <= {self.last_system}:\n",
        "        if False:\n",
    ),
    Mutation(
        "Gedreht und nur in X verstellt, liegt Y laut Dialog wieder, wo es war",
        ZERO_QUESTIONS,
        "        has_moved |= {0, 1}\n",
        "        pass\n",
    ),
    Mutation(
        "Gedreht und nur in Y unklar, hat laut Dialog ein Programm X verstellt",
        ZERO_QUESTIONS,
        "        unclear |= {0, 1}  # Gedreht hängen X und Y aneinander.\n",
        "        pass\n",
    ),
    Mutation(
        "Hat ein Programm die Drehung zurückgenommen, zählt für den Dialog jede Achse für sich",
        ZERO_QUESTIONS,
        "(now[rotation] or known.points[rotation])",
        "now[rotation]",
    ),
    Mutation(
        "Hat erst ein Programm gedreht, zählt für den Dialog jede Achse für sich",
        ZERO_QUESTIONS,
        "(now[rotation] or known.points[rotation])",
        "known.points[rotation]",
    ),
    Mutation(
        "Auch ohne Drehung sind X und Y laut Dialog zusammen unklar",
        ZERO_QUESTIONS,
        "if unclear & {0, 1} and (now[rotation] or known.points[rotation]):",
        "if unclear & {0, 1}:",
    ),
    Mutation(
        "Von einer unklaren Achse sagt der Dialog, sie liege wieder, wo sie lag",
        ZERO_QUESTIONS,
        "axis not in has_moved | unclear",
        "axis not in has_moved",
    ),
    Mutation(
        "Ohne Vorschau gilt jedes System als bestätigt",
        PROGRAM_RUNNER,
        "            until_then = learned = known.having_read(zero)\n",
        "            until_then = learned = known.confirming(zero, numbers, uses)\n",
    ),
    Mutation(
        "Ein Bogen zählt nicht als Fräsen",
        RECORDER,
        "self._note_system(points[-1], cuts=True)",
        "self._note_system(points[-1], cuts=False)",
    ),
    Mutation(
        "Auch eine Höhe der Maschine zählt als höchste Stelle im Nullpunktsystem",
        RECORDER,
        "        if placed[2]:\n            self._top_in[system]",
        "        if True:\n            self._top_in[system]",
    ),
    Mutation(
        "Als höchste Stelle zählt die letzte",
        RECORDER,
        "max(end[2], self._top_in.get(system, end[2]))",
        "end[2]",
    ),
    Mutation(
        "Ruft er in MDI ein Unterprogramm auf, fragt niemand",
        TYPED_LINE,
        'if text.calls_another(1) or (block is not None and block.has("g", None)):',
        'if block is not None and block.has("g", None):',
    ),
    Mutation(
        "Rechnet er in MDI den Befehl selbst aus, fragt niemand",
        TYPED_LINE,
        'if text.calls_another(1) or (block is not None and block.has("g", None)):',
        "if text.calls_another(1):",
    ),
    Mutation(
        "Auch ein gestopptes Programm meldet der Maschinenprozess als zu Ende",
        OPERATIONS,
        '        if run.outcome == "finished":\n            # SAFETY: Nothing else tells',
        "        if True:\n            # SAFETY: Nothing else tells",
    ),
    Mutation(
        "Dass ein Programm bis zu seinem Ende lief, meldet der Maschinenprozess nicht",
        OPERATIONS,
        "            self._finished_command = self._start_command\n",
        "            pass\n",
    ),
    Mutation(
        "Geht die Antwort verloren, gilt auf der Platte noch das Alte",
        ZERO_POINTS,
        "            self._before, self._known = known, self._doing.known(now)\n"
        "            return known\n",
        "            self._before = known\n            return known\n",
    ),
    Mutation(
        "Ein abgelehntes Kommando bleibt auf der Platte als unklar stehen",
        ZERO_POINTS,
        "                self._known = self._before\n",
        "                pass\n",
    ),
    Mutation(
        "Auch gestoppt hat ein Programm alles gezeigt",
        ZERO_POINTS,
        'return self.learned if self.result == "done" else self.until_then',
        "return self.learned",
    ),
    Mutation(
        "Auch zu Ende gelaufen hat ein Programm nichts gezeigt",
        ZERO_POINTS,
        'return self.learned if self.result == "done" else self.until_then',
        "return self.until_then",
    ),
    Mutation(
        "Vor dem Start merkt niemand, dass ab jetzt das Programm handelt",
        PROGRAM_RUNNER,
        "        zero_points.program_begins(checked.confirmed_by_running)\n",
        "",
    ),
    Mutation(
        "Was der Bediener bestätigt, fragt der Dialog jedes Mal wieder",
        PROGRAM_RUNNER,
        "        zero_points.accepted(answer.id)\n",
        "",
    ),
    Mutation(
        "Eine Prüfung gilt für beliebig viele Starts",
        PROGRAM_RUNNER,
        "        self._checks.clear()\n        zero_points.accepted(",
        "        zero_points.accepted(",
    ),
    Mutation(
        "Der Dialog zeigt den Nullpunkt, der beim Start gilt, statt den des Programms",
        PROGRAM_RUNNER,
        "first = _where_it_works(uses).system if uses else zero.system",
        "first = zero.system",
    ),
    Mutation(
        "Der Dialog zeigt G54, auch wenn das Programm dort nur hochfährt",
        PROGRAM_RUNNER,
        "first = _where_it_works(uses).system if uses else zero.system",
        "first = uses[0].system if uses else zero.system",
    ),
    Mutation(
        "Der Dialog nennt für das andere System die Zeile, in der es nur hochfährt",
        PROGRAM_RUNNER,
        "by_hand, _where_it_works(uses).line",
        "by_hand, uses[0].line",
    ),
    Mutation(
        "Fährt ein Programm in dem genullten System nur hoch, fragt niemand nach dem anderen",
        ZERO_QUESTIONS,
        "    uses = [use for use in uses if use.cuts] or uses\n",
        "",
    ),
    Mutation(
        "Dass er vielleicht G55 aus Versehen neu gesetzt hat, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "    if known.last_system in known.zeroed:\n",
        "    if False:\n",
    ),
    Mutation(
        "Auch wenn er G55 nur gewählt hat, spricht der Dialog vom neuen Setzen",
        ZERO_QUESTIONS,
        "    if known.last_system in known.zeroed:\n",
        "    if True:\n",
    ),
    Mutation(
        "Dass das Programm in G54 nur fährt, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        '    if not systems:\n        return ""\n',
        '    if True:\n        return ""\n',
    ),
    Mutation(
        "Dass das Programm dort nur fährt, fehlt bei einem verstellten Nullpunkt",
        ZERO_QUESTIONS,
        "    passes = only_passing_by([use for use in scene.uses if use.system == system])\n",
        '    passes = ""\n',
    ),
    Mutation(
        "Das Gedächtnis hat nur Platz für zwei Verschiebungen",
        ZERO_POINTS,
        "_SHIFTS_NAMED: Final = (200_000, 210_000, 220_000)",
        "_SHIFTS_NAMED: Final = (200_000, 210_000)",
    ),
    Mutation(
        "Gedreht und nur in X gefahren, gilt auch Y als gesehen",
        ZERO_POINTS,
        "            unclear |= behind & _ORIGINS.keys() if behind & "
        "now.changed_from(self.points) else set()\n",
        "",
    ),
    Mutation(
        "Dreht ein Programm das System nicht mehr, bleibt nach dem Bestätigen eine Achse unklar",
        ZERO_POINTS,
        "behind & _ORIGINS.keys() if behind & now.changed_from(self.points) else set()",
        "behind & _ORIGINS.keys()",
    ),
    Mutation(
        "Ohne Vorschau ist nach dem Start vergessen, womit er gerechnet hat",
        PROGRAM_RUNNER,
        "            return everything, False\n        if not found:",
        "            return everything, True\n        if not found:",
    ),
    Mutation(
        "Ohne Vorschau fragt niemand nach Nullpunkten",
        PROGRAM_RUNNER,
        "            return everything, False\n        if not found:",
        "            return [], False\n        if not found:",
    ),
    Mutation(
        "Der Vergleich liest auch dann alles noch einmal, wenn es auf nichts ankommt",
        INTERPRETER,
        "            if differences == [None] * self._job.decisive_starts:\n",
        "            if False:\n",
    ),
    Mutation(
        "Ohne Vorschau behauptet der Dialog, das Programm arbeite in G54",
        ZERO_QUESTIONS,
        "    if is_guess:\n        says = (",
        "    if False:\n        says = (",
    ),
    Mutation(
        "Dass die letzte MDI-Zeile zu Ende kam, erfährt die Startprüfung nicht",
        PROGRAM_RUNNER,
        "zero_points.look(zero, basis.finished_command)",
        "zero_points.look(zero)",
    ),
    Mutation(
        "Dass man für den Nullpunkt G55 zuerst G55 wählen muss, sagt der Rat nicht",
        ZERO_QUESTIONS,
        "    if one_by_one == [here] and scene.is_only_question:\n",
        "    if True:\n",
    ),
    Mutation(
        "Folgt er dem Rat, beginnt das Programm danach im falschen System",
        ZERO_QUESTIONS,
        'back = f", wieder {_name(here)} wählen" if stays and here not in one_by_one else ""',
        'back = ""',
    ),
    Mutation(
        "Folgt er dem Rat für zwei Systeme, gilt am Ende das falsche",
        ZERO_QUESTIONS,
        "one_by_one = sorted(systems, key=lambda system: stays and system == here)",
        "one_by_one = [*systems]",
    ),
    Mutation(
        "Der Dialog rät, das System zu wählen, das schon gilt",
        ZERO_QUESTIONS,
        "    if one_by_one == [here] and scene.is_only_question:\n",
        "    if False:\n",
    ),
    Mutation(
        "Auch wenn das Programm sein System selbst wählt, soll er das alte wieder wählen",
        ZERO_QUESTIONS,
        "stays = any(use.system == here and not use.is_chosen for use in scene.uses)",
        "stays = True",
    ),
    # ---- Programme starten nur ohne Verschiebung (ADR-0037)
    Mutation(
        "„G52 X60“ in MDI setzt scheinbar nichts",
        TYPED_LINE,
        'block.has("g", 92.0, 92.3) or (block.has("g", 52.0) and not is_zero)',
        'block.has("g", 92.0, 92.3)',
    ),
    Mutation(
        "Schon „G52 X0“ in MDI zählt als neue Verschiebung",
        TYPED_LINE,
        '(block.has("g", 52.0) and not is_zero)',
        'block.has("g", 52.0)',
    ),
    Mutation(
        "Eine berechnete Verschiebung in MDI gilt als zurückgenommen",
        TYPED_LINE,
        'block.number("xyz"[axis]) == 0 for',
        '(block.number("xyz"[axis]) or 0) == 0 for',
    ),
    Mutation(
        "„G92 X0“ in MDI setzt scheinbar nichts",
        TYPED_LINE,
        'block.has("g", 92.0, 92.3)',
        'block.has("g", 92.3)',
    ),
    Mutation(
        "„G92.3“ in MDI holt scheinbar nichts zurück",
        TYPED_LINE,
        'block.has("g", 92.0, 92.3)',
        'block.has("g", 92.0)',
    ),
    Mutation(
        "„G92.1“ in MDI nimmt scheinbar nichts zurück",
        TYPED_LINE,
        'block.has("g", 52.0, 92.1, 92.2)',
        'block.has("g", 52.0, 92.2)',
    ),
    Mutation(
        "„G92.2“ in MDI nimmt scheinbar nichts zurück",
        TYPED_LINE,
        'block.has("g", 52.0, 92.1, 92.2)',
        'block.has("g", 52.0, 92.1)',
    ),
    Mutation(
        "„G52 X0“ in MDI nimmt scheinbar nichts zurück",
        TYPED_LINE,
        'block.has("g", 52.0, 92.1, 92.2)',
        'block.has("g", 92.1, 92.2)',
    ),
    Mutation(
        "„G10 L2 P0“ in MDI fragt nur in dem System, das gerade gilt",
        TYPED_LINE,
        'if place is None or (place == 0 and not block.has("l", 20.0)):',
        "if place is None:",
    ),
    Mutation(
        "„G10 L20 P0“ in MDI fragt in allen Systemen",
        TYPED_LINE,
        '(place == 0 and not block.has("l", 20.0))',
        "place == 0",
    ),
    Mutation(
        "Rechnet eine Zeile in MDI das System aus, fragt niemand",
        TYPED_LINE,
        "        return every\n",
        "        return every if place == 0 else []\n",
    ),
    Mutation(
        "„G10 L20 P10“ in MDI legt das Gedächtnis lahm",
        TYPED_LINE,
        "return [round(place) or system] if 0 <= place <= len(every) else []",
        "return [round(place) or system]",
    ),
    Mutation(
        "Auch „G10 L2“ in MDI legt den Nullpunkt scheinbar hierher",
        TYPED_LINE,
        'is_here = block.has("l", 20.0)',
        "is_here = True",
    ),
    Mutation(
        "Eine eingegebene Drehung übersieht der Service",
        TYPED_LINE,
        'targets if block.has("r") else ()',
        "()",
    ),
    Mutation(
        "Rechnet eine Zeile das System aus, hat er scheinbar in G59.3 gearbeitet",
        ZERO_POINTS,
        "systems.pop() if len(systems) == 1 else 0",
        "max(systems, default=0)",
    ),
    Mutation(
        "Eine Verschiebung gehört scheinbar zu dem, was er kennt",
        ZERO_POINTS,
        '        object.__setattr__(self, "points", self.points.without_shift)\n',
        "",
    ),
    Mutation(
        "Nach der Antwort nennt der Dialog die alten Verschiebungen weiter",
        ZERO_POINTS,
        "if some and s in still_open}",
        "if some}",
    ),
    Mutation(
        "Ohne Notiz fragt niemand nach den Nullpunkten",
        ZERO_POINTS,
        "unclear=everything, maybe_shifted=everything",
        "maybe_shifted=everything",
    ),
    Mutation(
        "Ohne Notiz fragt niemand nach einer Verschiebung",
        ZERO_POINTS,
        "unclear=everything, maybe_shifted=everything",
        "unclear=everything",
    ),
    Mutation(
        "Beim allerersten Blick gilt jede Drehung als Absicht",
        ZERO_POINTS,
        "(SYSTEM, *map(rotation_number, _SYSTEMS))",
        "(SYSTEM,)",
    ),
    Mutation(
        "Beim allerersten Blick gilt jedes System als gewählt",
        ZERO_POINTS,
        "(SYSTEM, *map(rotation_number, _SYSTEMS))",
        "map(rotation_number, _SYSTEMS)",
    ),
    Mutation(
        "Was er gelesen oder eingegeben hat, gilt beim Vergleich als gewiss",
        ZERO_POINTS,
        "with_elsewhere(self.unclear | self.doubted)",
        "with_elsewhere(self.unclear)",
    ),
    Mutation(
        "Nach einer eingegebenen Verschiebung findet der Vergleich nichts",
        ZERO_POINTS,
        "self.points.with_elsewhere(self.unclear | self.doubted | self.maybe_shifted)",
        "self.trusted",
    ),
    Mutation(
        "Nach einem abgebrochenen Wechsel rechnet er scheinbar nur mit dem alten System",
        ZERO_POINTS,
        "(self.points.system, *sorted(self.maybe_in))",
        "(self.points.system,)",
    ),
    Mutation(
        "Ein abgebrochener Wechsel gilt als gelungen",
        ZERO_POINTS,
        "        if not is_done:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein abgebrochener Wechsel ist sofort vergessen",
        ZERO_POINTS,
        "return replace(known, maybe_in=self.maybe_in | {act.system})",
        "return known",
    ),
    Mutation(
        "Nach dem zweiten abgebrochenen Wechsel ist der erste vergessen",
        ZERO_POINTS,
        "maybe_in=self.maybe_in | {act.system}",
        "maybe_in=frozenset({act.system})",
    ),
    Mutation(
        "Auch nach einer gelungenen Wahl denkt er scheinbar noch an die abgebrochene",
        ZERO_POINTS,
        "points=self.points.with_system(system), maybe_in=frozenset())",
        "points=self.points.with_system(system))",
    ),
    Mutation(
        "Wer G55 wählt, hat scheinbar nicht darin gearbeitet",
        ZERO_POINTS,
        "last = act.system if act.chooses_system else act.sets_in",
        "last = act.sets_in",
    ),
    Mutation(
        "Wer in G55 nullt, hat scheinbar nicht darin gearbeitet",
        ZERO_POINTS,
        "last = act.system if act.chooses_system else act.sets_in",
        "last = act.system if act.chooses_system else 0",
    ),
    Mutation(
        "Nach „G4 P1“ in MDI ist vergessen, worin er zuletzt gearbeitet hat",
        ZERO_POINTS,
        "last_system=last or self.last_system",
        "last_system=last",
    ),
    Mutation(
        "Mit einer Drehung aus einem Programm genullt, gilt X als richtig",
        ZERO_POINTS,
        "if axis != 2 and not _same(now, points, rotation_number(system)):",
        "if False:",
    ),
    Mutation(
        "Eine Drehung aus einem Programm macht auch Z unklar",
        ZERO_POINTS,
        "if axis != 2 and not _same(now, points, rotation_number(system)):",
        "if not _same(now, points, rotation_number(system)):",
    ),
    Mutation(
        "Auch mit dem Knopf genullt, kennt er die Stelle nicht",
        ZERO_POINTS,
        "            points = points.with_place(number, now)\n",
        "",
    ),
    Mutation(
        "Auch neu genullt bleibt ein Nullpunkt unklar",
        ZERO_POINTS,
        "            unclear.discard(number)\n",
        "",
    ),
    Mutation(
        "Auch neu genullt zählt noch, was er nur gelesen hat",
        ZERO_POINTS,
        "            doubted.discard(number)\n",
        "",
    ),
    Mutation(
        "Der Knopf nimmt die Frage nach einer eingegebenen Verschiebung weg",
        ZERO_POINTS,
        "self.maybe_shifted - act.places if is_told else self.maybe_shifted",
        "self.maybe_shifted - act.places",
    ),
    Mutation(
        "Wer dem Rat des Dialogs folgt und nullt, liest dieselbe Frage noch einmal",
        ZERO_POINTS,
        "self.maybe_shifted - act.places if is_told else self.maybe_shifted",
        "self.maybe_shifted",
    ),
    Mutation(
        "Schon eine genullte Achse wählt das System",
        ZERO_POINTS,
        "known.reckoning_with(act.system) if here <= set_by_hand else known",
        "known.reckoning_with(act.system)",
    ),
    Mutation(
        "In G54 alles neu genullt, fragt der Dialog trotzdem nach G55",
        ZERO_POINTS,
        "known.reckoning_with(act.system) if here <= set_by_hand else known",
        "known",
    ),
    Mutation(
        "Nullt er X, Y und Z nacheinander, zählt nur die letzte Achse",
        ZERO_POINTS,
        "set_by_hand = self.set_by_hand | act.places",
        "set_by_hand = act.places",
    ),
    Mutation(
        "Eine Zeile mit G10 in MDI ist keine Frage",
        ZERO_POINTS,
        "known = replace(self, doubted=self.doubted | named)",
        "known = self",
    ),
    Mutation(
        "Dass „G10 L2 P1 X161“ in einem gedrehten System auch Y bewegt, sagt niemand",
        ZERO_POINTS,
        "named = {n for spot in spots for n in self._moving_with(origin_number(*spot), now)}",
        "named = {origin_number(*spot) for spot in spots}",
    ),
    Mutation(
        "Eine eingegebene Drehung ist keine Frage",
        ZERO_POINTS,
        "turns = {s for s in _SYSTEMS if rotation_number(s) in act.numbers}",
        "turns = set[int]()",
    ),
    Mutation(
        "Auch wer dem Rat folgt und G92.1 eingibt, liest danach noch eine Frage",
        ZERO_POINTS,
        "is_undone = is_told and not now.is_shifted",
        "is_undone = False",
    ),
    Mutation(
        "Räumt jemand mit G92.1 auf, ohne dass der Dialog es ihm sagte, fragt niemand",
        ZERO_POINTS,
        "is_undone = is_told and not now.is_shifted",
        "is_undone = not now.is_shifted",
    ),
    Mutation(
        "Nimmt er nur einen Teil der Verschiebung zurück, gilt das als erledigt",
        ZERO_POINTS,
        "is_undone = is_told and not now.is_shifted",
        "is_undone = is_told",
    ),
    Mutation(
        "Eine Verschiebung zurückzunehmen ist nie eine Frage",
        ZERO_POINTS,
        "act.takes_shift_back and before.is_shifted and not is_undone",
        "False",
    ),
    Mutation(
        "Auch „G92.1“, wo gar keine gilt, ist eine Frage",
        ZERO_POINTS,
        "act.takes_shift_back and before.is_shifted and not is_undone",
        "act.takes_shift_back and not is_undone",
    ),
    Mutation(
        "Eine eingegebene Verschiebung ist nur in dem System eine Frage, mit dem er rechnet",
        ZERO_POINTS,
        "for spot in product(_SYSTEMS, axes)}",
        "for spot in product((self.points.system,), axes)}",
    ),
    Mutation(
        "Von einer zurückgenommenen Verschiebung sagt der Dialog nicht, um wie viel",
        ZERO_POINTS,
        "every = (now.shift, now.suspended_shift, before.shift, before.suspended_shift)",
        "every = (now.shift, now.suspended_shift)",
    ),
    Mutation(
        "Von einer eingegebenen Verschiebung sagt der Dialog nicht, um wie viel",
        ZERO_POINTS,
        "every = (now.shift, now.suspended_shift, before.shift, before.suspended_shift)",
        "every = (before.shift, before.suspended_shift)",
    ),
    Mutation(
        "Dass er eine ausgesetzte Verschiebung zurückgenommen hat, sagt der Dialog nicht",
        ZERO_POINTS,
        "every = (now.shift, now.suspended_shift, before.shift, before.suspended_shift)",
        "every = (now.shift, now.suspended_shift, before.shift)",
    ),
    Mutation(
        "Von mehreren eingegebenen Verschiebungen nennt der Dialog nur die letzte",
        ZERO_POINTS,
        "_latest((*shifts, *self.shifts.get(s, ())))",
        "_latest(shifts)",
    ),
    Mutation(
        "Dieselbe Verschiebung steht im Dialog zweimal",
        ZERO_POINTS,
        "if not is_nothing and not any(_is_close(shift, other) for other in found):",
        "if not is_nothing:",
    ),
    Mutation(
        "Im Dialog steht auch eine Verschiebung um nichts",
        ZERO_POINTS,
        "if not is_nothing and not any(_is_close(shift, other) for other in found):",
        "if not any(_is_close(shift, other) for other in found):",
    ),
    Mutation(
        "Das Gedächtnis merkt sich mehr Verschiebungen, als in die Notiz passen",
        ZERO_POINTS,
        "return tuple(found[: len(_SHIFTS_NAMED)])",
        "return tuple(found)",
    ),
    Mutation(
        "Kannte er das System gedreht und ist es das nicht mehr, wandert scheinbar nur eine Achse",
        ZERO_POINTS,
        "return {*_carrying(number, now), *_carrying(number, self.points)}",
        "return {*_carrying(number, now)}",
    ),
    Mutation(
        "Hat erst jemand gedreht, wandert scheinbar nur eine Achse",
        ZERO_POINTS,
        "return {*_carrying(number, now), *_carrying(number, self.points)}",
        "return {*_carrying(number, self.points)}",
    ),
    Mutation(
        "Auch bestätigt gilt noch die alte Stelle",
        ZERO_POINTS,
        "            takes |= asked & behind\n",
        "",
    ),
    Mutation(
        "Ungefragt gilt eine eingegebene Verschiebung nach dem Start als erledigt",
        ZERO_POINTS,
        "self.maybe_shifted - (looked_at if asked & {*SHIFTS} else set())",
        "self.maybe_shifted - looked_at",
    ),
    Mutation(
        "Auch bestätigt fragt der Dialog bei jedem Start nach der eingegebenen Verschiebung",
        ZERO_POINTS,
        "self.maybe_shifted - (looked_at if asked & {*SHIFTS} else set())",
        "self.maybe_shifted",
    ),
    Mutation(
        "In G54 bestätigt, fragt nach der eingegebenen Verschiebung auch in G55 niemand mehr",
        ZERO_POINTS,
        "self.maybe_shifted - (looked_at if asked & {*SHIFTS} else set())",
        "self.maybe_shifted - (_ORIGINS.keys() if asked & {*SHIFTS} else set())",
    ),
    Mutation(
        "Wo das bestätigte Programm nicht fräst, hat er vom Nullpunkt "
        "scheinbar nicht einmal gelesen",
        ZERO_POINTS,
        "doubted=(self.doubted | self._told(now, asked)) - seen",
        "doubted=self.doubted - seen",
    ),
    Mutation(
        "Auch gesehen gilt ein Nullpunkt weiter als nur gelesen",
        ZERO_POINTS,
        "doubted=(self.doubted | self._told(now, asked)) - seen",
        "doubted=self.doubted | self._told(now, asked)",
    ),
    Mutation(
        "Auch bestätigt bleibt ein unklarer Nullpunkt unklar",
        ZERO_POINTS,
        "unclear=frozenset(unclear - seen)",
        "unclear=frozenset(unclear)",
    ),
    Mutation(
        "Auch wo das bestätigte Programm nicht fräst, ist danach nichts mehr unklar",
        ZERO_POINTS,
        "seen = asked & (looked_at | _FIXED)",
        "seen = asked",
    ),
    Mutation(
        "Eine bestätigte Stelle für G28 bleibt eine Frage",
        ZERO_POINTS,
        "seen = asked & (looked_at | _FIXED)",
        "seen = asked & looked_at",
    ),
    Mutation(
        "Eine bestätigte Stelle für G28 liegt beim nächsten Vergleich noch am alten Ort",
        ZERO_POINTS,
        "takes, unclear = asked & _FIXED, {*self.unclear}",
        "takes, unclear = set[int](), {*self.unclear}",
    ),
    Mutation(
        "Ein Programm, das G55 selbst wählt, macht es zum erwarteten",
        ZERO_POINTS,
        "known.reckoning_with(now.system) if SYSTEM in asked else known",
        "known.reckoning_with(now.system)",
    ),
    Mutation(
        "Auch was vor dem letzten Programm genullt ist, wählt das System",
        ZERO_POINTS,
        "            set_by_hand=frozenset(),\n        )\n        known = "
        "known.reckoning_with(now.system)",
        "        )\n        known = known.reckoning_with(now.system)",
    ),
    Mutation(
        "Was er vor einem „Stopp“ gelesen hat, ist vergessen",
        ZERO_POINTS,
        "self, doubted=self.doubted | self._told(now, {*asked}), set_by_hand=frozenset()",
        "self, set_by_hand=frozenset()",
    ),
    Mutation(
        "Nach einem „Stopp“ wählt auch, was davor genullt war, das System",
        ZERO_POINTS,
        "self, doubted=self.doubted | self._told(now, {*asked}), set_by_hand=frozenset()",
        "self, doubted=self.doubted | self._told(now, {*asked})",
    ),
    Mutation(
        "Auch was im Dialog nicht anders war, gilt danach als gelesen",
        ZERO_POINTS,
        "if number in asked and self._behind(number, now) & changed",
        "if number in asked",
    ),
    Mutation(
        "Nach einem „Stopp“ gilt auch als gelesen, wonach niemand gefragt hat",
        ZERO_POINTS,
        "if number in asked and self._behind(number, now) & changed",
        "if self._behind(number, now) & changed",
    ),
    Mutation(
        "Nach dem Bestätigen fragt der Dialog weiter nach der Drehung",
        ZERO_POINTS,
        "({rotation_number(system)} if axis != 2 else set())",
        "set()",
    ),
    Mutation(
        "Wer nur in Z bohrt, bestätigt auch eine Drehung",
        ZERO_POINTS,
        "({rotation_number(system)} if axis != 2 else set())",
        "{rotation_number(system)}",
    ),
    Mutation(
        "Auch was vor einem Neustart genullt ist, wählt das System",
        ZERO_POINTS,
        'aber mit ihr startet nichts."""\n        return replace(self, set_by_hand=frozenset())',
        'aber mit ihr startet nichts."""\n        return self',
    ),
    Mutation(
        "Eine Notiz aus einer früheren Fassung gilt, als wäre sie von dieser",
        ZERO_POINTS,
        "if _MAYBE_IN + max(_SYSTEMS) not in found or _LAST_SYSTEM not in found:",
        "if _LAST_SYSTEM not in found:",
    ),
    Mutation(
        "Nach einem Neustart gilt ein unklarer Nullpunkt als klar",
        ZERO_POINTS,
        "self._mark(number, self.unclear)",
        "0.0",
    ),
    Mutation(
        "Wer alles neu bestätigen soll, erfährt nichts von G28 und G30",
        ZERO_POINTS,
        "            doubted=self.doubted | _FIXED,\n",
        "",
    ),
    Mutation(
        "Nach einem Neustart steht nicht mehr da, warum er bestätigen soll",
        ZERO_POINTS,
        "return 1.0 if why is None else _DOUBTS[why]",
        "return 1.0",
    ),
    Mutation(
        "Er hat X neu genullt, und der Dialog hält X weiter für unsicher",
        ZERO_POINTS,
        "why = {number: doubt for number, doubt in self.why.items() if number in in_doubt}",
        "why = dict(self.why)",
    ),
    Mutation(
        "Nach einem Neustart ist eine eingegebene Verschiebung vergessen",
        ZERO_POINTS,
        "float(n in self.maybe_shifted)",
        "0.0",
    ),
    Mutation(
        "Nach einem Neustart ist vergessen, was er an Nullpunkten nur gelesen hat",
        ZERO_POINTS,
        "for n in (*_FIXED, *_ORIGINS)},\n        }",
        "for n in _FIXED},\n        }",
    ),
    Mutation(
        "Nach einem Neustart ist eine zweifelhafte Stelle für G28 gewiss",
        ZERO_POINTS,
        "for n in (*_FIXED, *_ORIGINS)},\n        }",
        "for n in _ORIGINS},\n        }",
    ),
    Mutation(
        "Nach einem Neustart ist ein abgebrochener Wechsel vergessen",
        ZERO_POINTS,
        "float(system in self.maybe_in)",
        "0.0",
    ),
    Mutation(
        "Hat eine gescheiterte Zeile doch etwas geändert, fragt niemand",
        ZERO_POINTS,
        'if self.result == "failed" and not now.changed_from(self.start):',
        'if self.result == "failed":',
    ),
    Mutation(
        "Nach einem Tippfehler fragt der Dialog",
        ZERO_POINTS,
        'if self.result == "failed" and not now.changed_from(self.start):',
        "if False:",
    ),
    Mutation(
        "Bricht das Nullen mit dem Knopf ab, gilt der Nullpunkt als bekannt",
        ZERO_POINTS,
        "return replace(known, unclear=known.unclear | act.places)",
        "return known",
    ),
    Mutation(
        "Eine mit „G28.1“ gesetzte Stelle kennt er nicht",
        ZERO_POINTS,
        "known = replace(known, points=known.points.taking(act.fixed, now))",
        "pass",
    ),
    Mutation(
        "Bricht „G28.1“ ab, gilt die Stelle als bekannt",
        ZERO_POINTS,
        "known = replace(known, doubted=known.doubted | act.fixed)",
        "pass",
    ),
    Mutation(
        "Dass in MDI mit der Länge eines anderen Werkzeugs genullt ist, sagt niemand",
        ZERO_POINTS,
        "off = self.wrong_axes | {axis",
        "off = {axis",
    ),
    Mutation(
        "Dass in einem gedrehten System X auch an Y hängt, fällt beim Nullen in MDI nicht auf",
        ZERO_POINTS,
        "off & {*_axes_with(number, now)}",
        "_ORIGINS[number][1] in off",
    ),
    Mutation(
        "Auch eine andere Verschiebung, als der Dialog genannt hat, lässt sich still zurücknehmen",
        ZERO_POINTS,
        "                not act.is_typed or _same(self._told, now, *_ANY_SHIFTS)\n",
        "                True\n",
    ),
    Mutation(
        "Gibt er nach dem Dialog noch eine Verschiebung ein, weiß er scheinbar trotzdem Bescheid",
        ZERO_POINTS,
        "self._told = None if act.sets_shift else self._told",
        "pass",
    ),
    Mutation(
        "Was der Dialog vor dem letzten Start sagte, gilt noch beim nächsten",
        ZERO_POINTS,
        "self._before, self._known, self._told = self._known, started.until_then, None",
        "self._before, self._known = self._known, started.until_then",
    ),
    Mutation(
        "Was der Dialog vor einem Neustart sagte, gilt danach noch",
        ZERO_POINTS,
        "self._doing = self._set_aside = self._followed = self._told = None",
        "self._doing = self._set_aside = self._followed = None",
    ),
    Mutation(
        "Was der Dialog zur Verschiebung sagt, erfährt das Gedächtnis nicht",
        ZERO_POINTS,
        "            self._told = now\n",
        "            pass\n",
    ),
    Mutation(
        "Eine nur ausgesetzte Verschiebung zählt nicht",
        ZERO_POINTS,
        "any(abs(self[number]) > _SAME for number in _ANY_SHIFTS)",
        "any(abs(self[number]) > _SAME for number in SHIFTS)",
    ),
    Mutation(
        "Ein Milliardstel gilt als Verschiebung",
        ZERO_POINTS,
        "any(abs(self[number]) > _SAME for number in _ANY_SHIFTS)",
        "any(self[number] for number in _ANY_SHIFTS)",
    ),
    Mutation(
        "Ohne Verschiebung heißt: Die ausgesetzte bleibt",
        ZERO_POINTS,
        "return self.taking(_ANY_SHIFTS, ZeroPoints())",
        "return self.taking(SHIFTS, ZeroPoints())",
    ),
    Mutation(
        "Dass ein anderes Nullpunktsystem gilt als zuletzt, fällt nicht auf",
        ZERO_QUESTIONS,
        "    if other is not None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Nach einem abgebrochenen Wechsel fragt der Dialog nur nach dem alten System",
        ZERO_QUESTIONS,
        "for system in known.systems if",
        "for system in known.systems[:1] if",
    ),
    Mutation(
        "Nach einer eingegebenen Verschiebung fragt niemand",
        ZERO_QUESTIONS,
        "    if known.maybe_shifted:\n",
        "    if False:\n",
    ),
    Mutation(
        "Nach einem unklaren Nullpunkt fragt niemand",
        ZERO_QUESTIONS,
        "changed = now.changed_from(known.points) | known.unclear | known.doubted",
        "changed = now.changed_from(known.points) | known.doubted",
    ),
    Mutation(
        "Nach einem Nullpunkt, den er gelesen oder eingegeben hat, fragt niemand",
        ZERO_QUESTIONS,
        "changed = now.changed_from(known.points) | known.unclear | known.doubted",
        "changed = now.changed_from(known.points) | known.unclear",
    ),
    Mutation(
        "Heben sich zwei Änderungen auf, fragt der Dialog trotzdem",
        ZERO_QUESTIONS,
        "    if not lines:\n        return []\n",
        "",
    ),
    Mutation(
        "Was erst zusammen einen Unterschied macht, nennt niemand",
        ZERO_QUESTIONS,
        "return matters or [(one, min(lines)) for one in others]",
        "return matters",
    ),
    Mutation(
        "Liegt G54 dort, wo G55 lag, fragt der Dialog auch nach Systemen, die "
        "das Programm nicht benutzt",
        ZERO_QUESTIONS,
        'others = [one for one in found if one.code == "wcs_changed"] or found',
        "others = found",
    ),
    Mutation(
        "Macht erst alles zusammen den Unterschied und gilt das richtige System, fragt niemand",
        ZERO_QUESTIONS,
        'others = [one for one in found if one.code == "wcs_changed"] or found',
        'others = [one for one in found if one.code == "wcs_changed"]',
    ),
    Mutation(
        "Der Dialog nennt nicht die erste Zeile, in der es woandershin geht",
        ZERO_QUESTIONS,
        "min(lines)",
        "max(lines)",
    ),
    Mutation(
        "Um wie viel eine ausgesetzte Verschiebung geht, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "    if amounts := _places(now.shift):\n",
        "    if (amounts := _places(now.shift)) or True:\n",
    ),
    Mutation(
        "Auch Achsen, die das Programm nicht fährt, zählen bei der eingegebenen Verschiebung",
        ZERO_QUESTIONS,
        "origin_number(use.system, axis) for axis in use.axes}",
        "origin_number(use.system, axis) for axis in range(3)}",
    ),
    Mutation(
        "Ohne Vorschau nennt der Dialog die eingegebene Verschiebung nicht",
        ZERO_QUESTIONS,
        "for system in systems or known.shifts  #",
        "for system in systems  #",
    ),
    Mutation(
        "Welche Verschiebung eingegeben war, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "    if shifts:\n",
        "    if False:\n",
    ),
    Mutation(
        "Dass das Programm in G54 vielleicht nur fährt, fehlt bei einer eingegebenen Verschiebung",
        ZERO_QUESTIONS,
        "only_passing_by(asked), advice)",
        "advice)",
    ),
    Mutation(
        "Von welchen Nullpunkten aus es fährt, sagt der Dialog bei zweien falsch",
        ZERO_QUESTIONS,
        'if len(systems) == 1 else f"von den Nullpunkten {names}"',
        'if systems else f"von den Nullpunkten {names}"',
    ),
    Mutation(
        "Ohne Vorschau nennt der Dialog ein System, in dem das Programm vielleicht nicht arbeitet",
        ZERO_QUESTIONS,
        "    if not asked:\n        goes = ",
        "    if False:\n        goes = ",
    ),
    Mutation(
        "Nach einem abgebrochenen Wechsel erklärt der Dialog, das Programmende sei schuld",
        ZERO_QUESTIONS,
        "    if is_unsure:\n",
        "    if False:\n",
    ),
    Mutation(
        "Nach jedem Wechsel spricht der Dialog von einer Fehlermeldung",
        ZERO_QUESTIONS,
        "is_unsure=bool(known.maybe_in)",
        "is_unsure=True",
    ),
    Mutation(
        "Um wie viel G28 verlegt ist, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "    if differences := _differences(_values(now, places), "
        "_values(known.points, places)):\n",
        "    if False:\n",
    ),
    Mutation(
        "Kannte er ihn gedreht, rät der Dialog trotzdem zu R0",
        ZERO_QUESTIONS,
        "R{round(known.points[rotation], 3):g}",
        "R0",
    ),
    Mutation(
        "Dass ein Nullpunkt liegt, wo er zuletzt war, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "    if stays:\n",
        "    if False:\n",
    ),
    Mutation(
        "Auch zu einem Nullpunkt, der stimmt, sagt der Dialog, dort habe anderes gestanden",
        ZERO_QUESTIONS,
        "if number in known.doubted and axis not in has_moved | unclear",
        "if axis not in has_moved | unclear",
    ),
    Mutation(
        "Wer G55 wählt und in G54 nullt, wird nicht gefragt",
        ZERO_QUESTIONS,
        "if not first.is_chosen and {*known.systems} != {first.system}:",
        "if not first.is_chosen:",
    ),
    Mutation(
        "Nach demselben Wechsel des Systems fragt der Dialog zweimal",
        ZERO_QUESTIONS,
        "if not first.is_chosen and {*known.systems} != {first.system}:",
        "if False:",
    ),
    Mutation(
        "Neben der Sperre stehen noch andere Fragen nach Nullpunkten",
        PROGRAM_RUNNER,
        "[about_shift, *(() if is_blocked else about_zero_points)]",
        "[about_shift, *about_zero_points]",
    ),
    Mutation(
        "Lässt sich nichts vergleichen, startet es trotz einer Verschiebung",
        PROGRAM_RUNNER,
        "if differences is None or line is not None:",
        "if line is not None:",
    ),
    Mutation(
        "Mit einer Verschiebung von vorher startet ein Programm",
        PROGRAM_RUNNER,
        "if differences is None or line is not None:",
        "if differences is None:",
    ),
    Mutation(
        "Auch zu einer Verschiebung, die nur ausgesetzt ist, steht ein Hinweis da",
        PROGRAM_RUNNER,
        'Finding("shift_ignored", goes_without_shift(zero)) if any(zero.shift) else None',
        'Finding("shift_ignored", goes_without_shift(zero))',
    ),
    Mutation(
        "Dass eine Verschiebung gilt und das Programm ohne sie fährt, sagt der Dialog nicht",
        PROGRAM_RUNNER,
        'Finding("shift_ignored", goes_without_shift(zero)) if any(zero.shift) else None',
        "None",
    ),
    Mutation(
        "Dass der Dialog eine Verschiebung genannt hat, erfährt das Gedächtnis nicht",
        PROGRAM_RUNNER,
        'if any(finding.code.startswith("shift_") for finding in about_zero_points):',
        "if False:",
    ),
    Mutation(
        "Auch ohne ein Wort zu Verschiebungen gilt der Dialog als Auskunft darüber",
        PROGRAM_RUNNER,
        'if any(finding.code.startswith("shift_") for finding in about_zero_points):',
        "if True:",
    ),
    Mutation(
        "Lässt sich nichts vergleichen, gilt trotzdem alles als gesehen",
        PROGRAM_RUNNER,
        "        if differences is None:\n            return everything, False\n",
        "        if differences is None:\n            return everything, True\n",
    ),
    Mutation(
        "Lässt sich nichts vergleichen, fragt niemand",
        PROGRAM_RUNNER,
        "        if differences is None:\n            return everything, False\n",
        "        if differences is None:\n            return [], True\n",
    ),
    Mutation(
        "Womit er rechnet, vergleicht der Service nicht",
        PROGRAM_RUNNER,
        "altogether, single = differences[: len(beliefs)], differences[len(beliefs) :]",
        "altogether, single = [None], differences[len(beliefs) :]",
    ),
    Mutation(
        "Der Hinweis auf eine Verschiebung sperrt den Start",
        PROGRAM_CHECK,
        '{"slanting_move_in_air", "corners_rounded", "shift_ignored"}',
        '{"slanting_move_in_air", "corners_rounded"}',
    ),
    Mutation(
        "Eine Verschiebung von vorher lässt sich bestätigen",
        PROGRAM_CHECK,
        '        "shift_changed",\n        "origin_changed",\n        "commissioning_open",\n'
        '        "probing",\n'
        '        "tapping",\n        "tapping_cycle",\n        "spindle_off",\n'
        '        "spindle_speed_unset",\n'
        '        "spindle_speed_limited",\n        "unset_parameter",\n'
        '        "preview_failed",\n    }\n',
        '        "shift_active",\n        "shift_changed",\n        "origin_changed",\n'
        '        "probing",\n        "tapping",\n        "tapping_cycle",\n'
        '        "spindle_off",\n        "spindle_speed_unset",\n        "spindle_speed_limited",\n'
        '        "unset_parameter",\n        "preview_failed",\n    }\n',
    ),
    Mutation(
        "„Null“ nimmt die Verschiebung der Achse nicht zurück",
        OPERATIONS,
        "        if offsets.g92[index] != 0:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine Annäherung in zwei Schritten zählt als Schnitt",
        RECORDER,
        "        if height - self._wcs[2] - self._g92[2] <= _SAME_PLACE_MM:\n",
        "        if True:\n",
    ),
    Mutation(
        "Die eigene Verschiebung des Programms fehlt, wo es auf seine Null kommt",
        RECORDER,
        "height - self._wcs[2] - self._g92[2] <= _SAME_PLACE_MM",
        "height - self._wcs[2] <= _SAME_PLACE_MM",
    ),
    Mutation(
        "Kommt ein Programm nirgends bis auf seine Null, zählt jede Fahrt im Vorschub",
        RECORDER,
        "{s: axes for s, axes in others.items() if s in deeper or not deeper}",
        "others",
    ),
    Mutation(
        "Kommt ein Programm nirgends tiefer, fräst es scheinbar nirgends",
        RECORDER,
        "if s in deeper or not deeper}",
        "if s in deeper}",
    ),
    Mutation(
        "Wo es bis auf seine Null kommt, muss es nicht tiefer kommen",
        RECORDER,
        "in self._reaches_zero_in.items() if s in deeper}",
        "in self._reaches_zero_in.items()}",
    ),
    Mutation(
        "Fährt ein Programm auf der Höhe vom Start an, hat es dort scheinbar gefräst",
        RECORDER,
        "        if self._placed_in[2] != system:\n            return  #",
        "        if False:\n            return  #",
    ),
    Mutation(
        "Stehen X und Y noch aus G55, hat es scheinbar in beiden gefräst",
        RECORDER,
        "        if len(systems) != 1:\n            return\n        (system,) = systems\n",
        "        if not systems:\n            return\n        system = self._system\n",
    ),
    Mutation(
        "Parkt ein Programm in der Höhe der Maschine, hat es dort scheinbar gefräst",
        RECORDER,
        "            if by_machine[axis]:\n                "
        "self._placed_in[axis] = _BY_MACHINE\n            elif",
        "            if",
    ),
    Mutation(
        "Die Vorschau nennt auch Achsen, die das Programm in einem System gar nicht fährt",
        RECORDER,
        "axes.update(axis for axis in range(3) if placed[axis])",
        "axes.update(range(3))",
    ),
    Mutation(
        "Nur das erste Nullpunktsystem eines Programms merkt sich die Vorschau",
        RECORDER,
        "systems=self._systems_used(),",
        "systems=self._systems_used()[:1],",
    ),
    Mutation(
        "Rechnet er mit zweien, sieht der Vergleich nur nach dem ersten System",
        INTERPRETER,
        "[None] * self._job.decisive_starts",
        "[None]",
    ),
    Mutation(
        "Der Vorschauprozess erfährt nicht, dass zwei Stände entscheiden",
        JOB,
        '        decisive_starts=options["decisive_starts"],\n',
        "",
    ),
    Mutation(
        "Der Service sagt dem Vergleich nicht, dass zwei Stände entscheiden",
        PROGRAM_RUNNER,
        "decisive=len(beliefs)",
        "decisive=1",
    ),
    Mutation(
        "Nach einem Programm, das selbst nullt, fragt niemand",
        ZERO_POINTS,
        "        if lasting is None:\n            return self\n",
        "        if True:\n            return self\n",
    ),
    Mutation(
        "Nullt ein Programm nur Z selbst, fragt der Dialog danach auch nach X",
        ZERO_POINTS,
        "self._after_shifts(lasting.axes, ",
        "self._after_shifts(range(3), ",
    ),
    Mutation(
        "Um wie viel ein Programm selbst verschoben hat, sagt der Dialog nicht",
        ZERO_POINTS,
        "() if lasting.shift is None else (lasting.shift,)",
        "()",
    ),
    Mutation(
        "Wer in G55 immer P1 tippt, wird nur nach G54 gefragt",
        ZERO_POINTS,
        "        spots |= {(act.system, axis) for _, axis in spots}\n",
        "",
    ),
    Mutation(
        "Unter einer Verschiebung in MDI genullt, gilt als klar",
        ZERO_POINTS,
        "self.wrong_axes | {axis for axis in range(3) if abs(self.start.shift[axis]) > _SAME}",
        "self.wrong_axes",
    ),
    Mutation(
        "Zwei unklare Nullpunkte heben sich auf",
        ZERO_POINTS,
        "ELSEWHERE_MM * _ORIGINS[number][0]",
        "ELSEWHERE_MM",
    ),
    Mutation(
        "Dass ein Programm selbst nullt, merkt die Vorschau nicht",
        RECORDER,
        'if block.has("g", 92.0) or (is_new and block.has("g", None)):\n        '
        "    zeroed = named\n",
        'if block.has("g", 92.0) or (is_new and block.has("g", None)):\n        '
        "    zeroed = set()\n",
    ),
    Mutation(
        "Nullt ein Programm mit einem berechneten Befehl selbst, merkt es die Vorschau nicht",
        RECORDER,
        'if block.has("g", 92.0) or (is_new and block.has("g", None)):',
        'if block.has("g", 92.0):',
    ),
    Mutation(
        "Jeder berechnete Befehl gilt als Nullen",
        RECORDER,
        '(is_new and block.has("g", None))',
        'block.has("g", None)',
    ),
    Mutation(
        "Nullt ein Programm selbst, wo schon ein Nullpunkt liegt, fragt danach niemand",
        RECORDER,
        'if block.has("g", 92.0) or (is_new and block.has("g", None)):',
        'if is_new and block.has("g", 92.0, None):',
    ),
    Mutation(
        "Was ein Programm am Ende verschiebt, ohne damit zu fahren, übersieht die Vorschau",
        RECORDER,
        "if not self._cuts_with_shift and math.hypot",
        "if False and math.hypot",
    ),
    Mutation(
        "Jedes Programm mit zwei Teilen hinterlässt eine Frage",
        RECORDER,
        "        if cuts:\n            self._cuts_with_shift = True\n",
        "",
    ),
    Mutation(
        "Was beim Start schon verschoben war, gilt als Werk des Programms",
        RECORDER,
        "        if self._begun:\n            self._note_shift(shift)\n",
        "        self._note_shift(shift)\n",
    ),
    Mutation(
        "Mit eigener Null gilt G54 als gesehen",
        RECORDER,
        "        if self._own_axes:\n",
        "        if False:\n",
    ),
    Mutation(
        "In G55 gilt für die Vorschau die eigene Null aus G54 weiter",
        RECORDER,
        "            self._own_axes = self._suspended_own_axes = set()\n",
        "            pass\n",
    ),
    Mutation(
        "Nach G52 gilt für die Vorschau die eigene Null weiter",
        RECORDER,
        "self._own_axes - named | zeroed",
        "self._own_axes | zeroed",
    ),
    Mutation(
        "Nach G92.1 gilt für die Vorschau die eigene Null weiter",
        RECORDER,
        '        elif is_new or block.has("g", 92.1, 92.2):\n',
        "        elif False:\n",
    ),
    Mutation(
        "Nimmt G92.1 gar nichts zurück, gilt für die Vorschau die eigene Null weiter",
        RECORDER,
        'elif is_new or block.has("g", 92.1, 92.2):',
        "elif is_new:",
    ),
    Mutation(
        "Ohne Vorschau fällt G92 im Text nicht auf",
        PROGRAM_TEXT,
        'rb"g[ \\t+]*(?:0*(?:52|92)',
        'rb"g[ \\t+]*(?:0*(?:52)',
    ),
    Mutation(
        "Ohne Vorschau fällt ein Unterprogramm im Text nicht auf",
        PROGRAM_TEXT,
        'rb")|m[ \\t+]*0*98(?!\\d)"\n    rb"|^[ \\t]*o.*call",\n',
        'rb")",\n',
    ),
    Mutation(
        "Was ein Programm selbst nullt, erfährt das Gedächtnis nicht",
        PROGRAM_RUNNER,
        "lasting = result.lasting_shift",
        "lasting = None",
    ),
    Mutation(
        "Ohne Vorschau fragt nach G92 im Programm danach niemand",
        PROGRAM_RUNNER,
        "LastingShift() if may_shift(copy.content) else None",
        "None",
    ),
    Mutation(
        "Nach jedem Programm ohne Vorschau fragt der Dialog nach einer Verschiebung",
        PROGRAM_RUNNER,
        "LastingShift() if may_shift(copy.content) else None",
        "LastingShift()",
    ),
    Mutation(
        "Gestoppt hinterlässt ein Programm mit eigener Null keine Frage",
        PROGRAM_RUNNER,
        "until_then.after_shift(lasting)",
        "until_then",
    ),
    Mutation(
        "Bis zu seinem Ende gelaufen, hinterlässt ein Programm mit eigener Null keine Frage",
        PROGRAM_RUNNER,
        "Confirmed(learned.after_shift(lasting), ",
        "Confirmed(learned, ",
    ),
    Mutation(
        "Unter mehreren Fragen sagt ein Rat nicht, für welches System er gilt",
        PROGRAM_RUNNER,
        "is_only_question = len(asked) == 1 and by_hand is None",
        "is_only_question = True",
    ),
    Mutation(
        "Fragt der Dialog auch nach dem System, sagt der Rat trotzdem nicht, für welches er gilt",
        PROGRAM_RUNNER,
        "is_only_question = len(asked) == 1 and by_hand is None",
        "is_only_question = len(asked) == 1",
    ),
    Mutation(
        "Der Dialog zeigt den Nullpunkt mit einer Verschiebung, ohne die das Programm fährt",
        PROGRAM_RUNNER,
        "position=dict(zip(AXES, position, strict=True)),",
        "position=dict(zip(AXES, zero.zero_of(first), strict=True)),",
    ),
    Mutation(
        "Der Hinweis sagt nicht, dass auch andere Programme ohne die Verschiebung fahren",
        ZERO_QUESTIONS,
        '"ohne sie, und kein anderes startet mit ihr."',
        '"ohne sie."',
    ),
    Mutation(
        "Der Dialog nennt die letzte Änderung irgendeines Nullpunkts",
        ZERO_HISTORY,
        "return next((c for c in reversed(self._record.changes) if c.place == place), None)",
        "return next(reversed(self._record.changes), None)",
    ),
    Mutation(
        "Ein Programm, das in jeder Lage nullt, füllt den ganzen Verlauf",
        ZERO_HISTORY,
        "        own = next((change for change in record.changes if change.id == mine), None)\n",
        "        own, others = None, [*record.changes]\n",
    ),
    Mutation(
        "Räumt ein Programm selbst auf, bleibt im Verlauf eine Änderung ohne Unterschied",
        ZERO_HISTORY,
        "        if _is_same(before, after):  # Es hat selbst wieder aufgeräumt.\n",
        "        if False:\n",
    ),
    Mutation(
        "Zurücknehmen wirft weg, was seither gesetzt ist",
        ZERO_HISTORY,
        "return change.id >= self._record.closed_before and change.still_holds(now)",
        "return change.id >= self._record.closed_before",
    ),
    Mutation(
        "Mit anderen Achsen gemessen, lässt sich trotzdem zurücknehmen",
        ZERO_HISTORY,
        "return change.id >= self._record.closed_before and change.still_holds(now)",
        "return change.still_holds(now)",
    ),
    Mutation(
        "Nimmt er X zurück, ist auch das neue Y weg",
        ZERO_HISTORY,
        "return tuple(numbers.get(n, (now[n],))[0] for n in PLACES[self.place])",
        "return self.before",
    ),
    Mutation(
        "Der Verlauf wächst ohne Ende",
        ZERO_HISTORY,
        "(*others, change)[-MOST_CHANGES:]",
        "(*others, change)",
    ),
    Mutation(
        "Nach einer Ablehnung gehört dem falschen, was das Programm ändert",
        ZERO_HISTORY,
        "            self._doing = self._before\n",
        "            pass\n",
    ),
    Mutation(
        "Eine zurückgespielte Sicherung steht nicht im Verlauf",
        ZERO_HISTORY,
        "self._record, self._doing = record, _Doing()",
        "self._record, self._doing = replace(record, now=None), _Doing()",
    ),
    Mutation(
        "Gerundetes von LinuxCNC gilt als Änderung",
        ZERO_HISTORY,
        "_SAME: Final = 1e-5",
        "_SAME: Final = 1e-7",
    ),
    Mutation(
        "Setzt eine Datei dieselbe Verschiebung noch einmal, fragt danach niemand",
        RECORDER,
        "        self._cuts_with_shift = False\n        self._own_axes",
        "        self._cuts_with_shift = self._cuts_with_shift and not is_new\n "
        "       self._own_axes",
    ),
    Mutation(
        "Antasten zählt als Fräsen",
        RECORDER,
        "and not is_probe and",
        "and",
    ),
    Mutation(
        "Wo der Taster etwas berührt hat, gilt als Stelle in G54",
        RECORDER,
        "self._stands_on_its_own(axis for axis in range(3) if self._names_axis(axis))",
        "self._stands_on_its_own(())",
    ),
    Mutation(
        "Nullt ein Programm mit G52 an der jetzigen Stelle, fragt danach niemand",
        RECORDER,
        "may_be = named if self._text.reads_places else set()",
        "may_be = set()",
    ),
    Mutation(
        "Jede berechnete Kopie mit G52 hinterlässt eine Frage",
        RECORDER,
        "may_be = named if self._text.reads_places else set()",
        "may_be = named",
    ),
    Mutation(
        "Holt G92.3 die eigene Null zurück, gilt G54 als gesehen",
        RECORDER,
        "zeroed = self._suspended_own_axes",
        "zeroed = set()",
    ),
    Mutation(
        "Nach dem Antasten nennt der Dialog eine erfundene Zahl",
        RECORDER,
        "is_known = self._probing_line is None",
        "is_known = True",
    ),
    Mutation(
        "Wo ein Programm nur anfährt, gilt der Nullpunkt als gesehen",
        RECORDER,
        "not_cut=not_cut",
        "not_cut=()",
    ),
    Mutation(
        "Eine Anfahrt vor der eigenen Null zählt als Fräsen",
        RECORDER,
        "{s: axes - self._zeroed_axes for",
        "{s: axes for",
    ),
    Mutation(
        "Wohin es nach einem Messwert fährt, zählt als Stelle in G54",
        PROGRAM_TEXT,
        "            if not self.reads_places:\n",
        "            if True:\n",
    ),
    Mutation(
        "Zwei Vermerke an einem Nullpunkt heben den am anderen auf",
        ZERO_POINTS,
        "self.points.with_elsewhere(self.unclear | self.doubted | self.maybe_shifted)",
        "self.trusted.with_elsewhere(self.maybe_shifted)",
    ),
    # ---- Profil 2 und Mesa-Karten (LP-9) ----
    Mutation(
        "Ein altes Profil für eine Karte gilt als vollständig",
        PROFILE,
        'if isinstance(controller, dict) and controller.get("type") == "mesa":',
        "if False:",
    ),
    Mutation(
        "Achsen mit Referenz von Hand kommen vor allen anderen",
        PROFILE,
        "default=-1) + 1",
        "default=-1) - 9",
    ),
    Mutation(
        "Die Bremszeit einer Achse vergisst, dass LinuxCNC in Bögen schwächer bremst",
        PROFILE,
        "2.0 * ",
        "1.0 * ",
    ),
    Mutation(
        "Eine Mesa-Karte kommt mit einem Schließer am Not-Aus aus",
        PROFILE_CHECK,
        "    if estop is not None and not estop.is_normally_closed:\n",
        "    if False:\n",
    ),
    Mutation(
        "Eine Achse soll an einem Schalter referenzieren, den es nicht gibt",
        PROFILE_CHECK,
        'if isinstance(axis.homing, SwitchHoming) and "home" not in axis.switches:',
        "if False:",
    ),
    Mutation(
        "Zu schnelle Schritte fallen nicht auf",
        PROFILE_CHECK,
        "    if frequency > possible:\n",
        "    if False:\n",
    ),
    Mutation(
        "Die Reserve des Schrittgenerators fehlt in der Rechnung",
        PROFILE_CHECK,
        "possible = times.highest_frequency_hz / STEP_RATE_RESERVE",
        "possible = times.highest_frequency_hz",
    ),
    Mutation(
        "Eine Klemme, die es nicht gibt, fällt nicht auf",
        PROFILE_CHECK,
        "        if number >= card.inputs:\n",
        "        if number > 31:\n",
    ),
    Mutation(
        "Öffner und Schließer an einem Eingang fallen nicht auf",
        PROFILE_CHECK,
        "        if not _agree_on_the_contact(uses):\n            yield",
        "        if False:\n            yield",
    ),
    Mutation(
        "Not-Aus und Endschalter dürfen sich einen Eingang teilen",
        PROFILE_CHECK,
        '    if kinds <= {"limit"} or kinds <= _FAULTS or kinds == _FEELERS:\n',
        '    if kinds <= {"limit", "estop"} or kinds <= _FAULTS or kinds == _FEELERS:\n',
    ),
    Mutation(
        "Referenzschalter und Endschalter am falschen Ende dürfen sich einen Eingang teilen",
        PROFILE_CHECK,
        "return is_her_own and isinstance(homing, SwitchHoming) and homing.direction in ends",
        "return is_her_own and isinstance(homing, SwitchHoming)",
    ),
    Mutation(
        "Der Referenzschalter teilt sich den Eingang mit dem Endschalter einer anderen Achse",
        PROFILE_CHECK,
        "return is_her_own and isinstance(homing",
        "return isinstance(homing",
    ),
    Mutation(
        "Eine Ausgangsklemme, die es nicht gibt, fällt nicht auf",
        PROFILE_CHECK,
        "        if not card.has_output(terminal):\n",
        "        if False:\n",
    ),
    Mutation(
        "Zwei Verbraucher an einem Ausgang fallen nicht auf",
        PROFILE_CHECK,
        "        if other != path and (inverted is None or inverted != other_inverted):\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein doppelt vergebener Schrittkanal fällt nicht auf",
        PROFILE_CHECK,
        "        elif (other := known.setdefault(channel, path)) != path:\n",
        "        elif (other := path) != path:\n",
    ),
    Mutation(
        "Niemand warnt vor einem fehlenden Endschalter",
        PROFILE_CHECK,
        "            if side not in axis.switches:\n",
        "            if False:\n",
    ),
    Mutation(
        "Niemand warnt vor einem Schließer",
        PROFILE_CHECK,
        "            if not use.signal.is_normally_closed:\n",
        "            if False:\n",
    ),
    Mutation(
        "Niemand warnt, wenn ein Antrieb keine Störung meldet",
        PROFILE_CHECK,
        "        if axis.drive is not None and axis.drive.fault is None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Niemand warnt vor geteilten Eingängen",
        PROFILE_CHECK,
        "        if len(watched) < 2:\n",
        "        if len(watched) < 9:\n",
    ),
    Mutation(
        "Niemand warnt, wenn Z nicht zuerst nach oben referenziert",
        PROFILE_CHECK,
        'if len(homing) > 1 and z is not None and not (is_first and z.direction == "plus"):',
        "if False:",
    ),
    Mutation(
        "Niemand warnt, dass Z ohne Strom absinken kann",
        PROFILE_CHECK,
        "    elif z.holds_without_power is None and z.drive is not None and "
        "z.drive.enable is not None:\n",
        "    elif False:\n",
    ),
    Mutation(
        "Eine Warnung bleibt dieselbe, obwohl sich die Angabe geändert hat",
        PROFILE,
        "for part in (self.code, self.path, self.values) if part",
        "for part in (self.code, self.path) if part",
    ),
    Mutation(
        "Ein Endschalter zählt auch während der Referenzfahrt nicht",
        CONFIGURATION,
        '"HOME_IGNORE_LIMITS = NO"',
        '"HOME_IGNORE_LIMITS = YES"',
    ),
    Mutation(
        "Eine Karte, die nicht mehr arbeitet, hält die Achsen nicht an",
        MESA_HAL,
        '"watchdog": f"{prefix}.watchdog.has_bit"',
        '"watchdog": f"{prefix}.packet-error"',
    ),
    Mutation(
        "Verlorene Pakete halten die Achsen nicht an",
        MESA_HAL,
        'f"{prefix}.packet-error-exceeded"',
        'f"{prefix}.packet-error"',
    ),
    Mutation(
        "Bleiben die Eingänge der 7i76E stehen, fällt es nicht auf",
        MESA_CARDS,
        '        link_state="sserial.port-0.port_state",\n',
        "",
    ),
    Mutation(
        "Die Störung eines Antriebs hält nur seine Achse an",
        MESA_HAL,
        'self.conditions["drives"] = "xorian-drives-ok"',
        "pass",
    ),
    Mutation(
        "LinuxCNC erfährt nicht, welcher Antrieb gestört ist",
        MESA_HAL,
        'targets[axis.drive.fault.input].append(f"joint.{joint}.amp-fault-in")',
        "targets[axis.drive.fault.input] += []",
    ),
    Mutation(
        "Die Freigabe der Spindel hängt nicht an der Freigabekette",
        MESA_HAL,
        "f\"net xorian-spindle-enable => {' '.join(dict.fromkeys(enables))}\"",
        "f\"net xorian-spindle-on => {' '.join(dict.fromkeys(enables))}\"",
    ),
    Mutation(
        "Der Vorschub wartet nicht auf die gerechnete Drehzahl",
        MESA_HAL,
        '        f"net {reached} => xorian-may-feed.in-00",\n',
        '        f"net {reached}",\n        "setp xorian-may-feed.in-00 1",\n',
    ),
    Mutation(
        "Im Simulator wartet der Vorschub auch auf eine Spindel, die aus ist",
        CONFIGURATION,
        '        *feed_wiring_lines("spindle-at-speed"),\n',
        '        "net spindle-at-speed => spindle.0.at-speed",\n',
    ),
    Mutation(
        "Im Simulator rechnet niemand aus, ob ein Vorschub warten muss",
        CONFIGURATION,
        '        *(f"addf {name} servo-thread" for name in FEED_GATES),\n',
        "",
    ),
    Mutation(
        "Bei M4 gilt eine stehende Spindel als hochgelaufen",
        MESA_HAL,
        '"net xorian-spindle-enable => xorian-spindle-driven.sel xorian-spindle-off.in-00"',
        '"net xorian-spindle-on => xorian-spindle-driven.sel xorian-spindle-off.in-00"',
    ),
    Mutation(
        "M4 schaltet eine Spindel ein, die nur rechts herum kann",
        MESA_HAL,
        "        if spindle.can_reverse:\n",
        "        if True:\n",
    ),
    Mutation(
        "Die Pulszeiten des Antriebs erreichen die Karte nicht",
        MESA_HAL,
        '            "steplen": times.pulse_ns,\n',
        "",
    ),
    Mutation(
        "Der Endschalter bleibt nach der Referenzfahrt ausgeblendet",
        MESA_HAL,
        'f"net {axis_name}-homing joint.{joint}.homing => {gate}.in-00"',
        'f"net {axis_name}-homing joint.{joint}.homed => {gate}.in-00"',
    ),
    Mutation(
        "Ein gemeinsamer Schalter schaltet die Maschine beim Referenzieren aus",
        MESA_HAL,
        "                if home is None or signal.input != home.input:\n",
        "                if True:\n",
    ),
    Mutation(
        "Die Karte überwacht den Rechner nicht",
        MESA_HAL,
        "_CARD_WATCHDOG_NS: Final = 5_000_000",
        "_CARD_WATCHDOG_NS: Final = 5_000_000_000",
    ),
    Mutation(
        "Die Freigabe eines Antriebs wirkt umgekehrt",
        MESA_HAL,
        "            if enable.inverted:\n",
        "            if not enable.inverted:\n",
    ),
    Mutation(
        "Karte und Antriebe gehören nicht zur Freigabekette",
        RELEASE_CHAIN,
        "enumerate(conditions, start=2)",
        "enumerate((), start=2)",
    ),
    Mutation(
        "Eine schwere Achse verliert ihre Freigabe in voller Fahrt",
        RELEASE_CHAIN,
        "min(max(_SHORTEST_BRAKING_SECONDS, *stopping_seconds), longest)",
        "_SHORTEST_BRAKING_SECONDS",
    ),
    Mutation(
        "Eine sehr schwere Achse fährt ohne Aufsicht sekundenlang weiter",
        RELEASE_CHAIN,
        "min(max(_SHORTEST_BRAKING_SECONDS, *stopping_seconds), longest)",
        "max(_SHORTEST_BRAKING_SECONDS, *stopping_seconds)",
    ),
    Mutation(
        "LinuxCNC wird beendet, während die Achsen noch bremsen",
        RELEASE_CHAIN,
        "return self.release_ends_after + 0.2",
        "return self.release_ends_after - 0.2",
    ),
    Mutation(
        "Der Maschinenprozess erfährt nichts von der Karte",
        PINS,
        'bool(self._component[f"{name}-ok"]) if name in self._conditions else None',
        "None",
    ),
    Mutation(
        "Die Kette beweist sich nie, wenn die Antriebe beim Start stromlos sind",
        OPERATIONS,
        "        if obstacle is None and not self._is_chain_proven:\n            # SAFETY",
        "        if False:\n            # SAFETY",
    ),
    Mutation(
        "Während des Beweises kommen Lebenszeichen von woanders",
        PROCESS,
        "            if self._operations.withholds_heartbeat:\n",
        "            if False:\n",
    ),
    Mutation(
        "Selbsttest: Bei einer Störung wird nicht geprüft, ob die Kette zurückhält",
        RELEASE_PROOF,
        "                if chain.released:\n",
        "                if False:\n",
    ),
    Mutation(
        "Selbsttest: Eine Kette, die sich selbst wieder einschaltet, besteht",
        RELEASE_PROOF,
        "            if chain.released:\n                raise UnprovenChainError(",
        "            if False:\n                raise UnprovenChainError(",
    ),
    Mutation(
        "Selbsttest: Eine durchgefallene Kette bleibt scharf",
        RELEASE_PROOF,
        """            if chain.released:
                raise UnprovenChainError("Die Freigabekette schaltet sich selbst wieder ein.")
        finally:
            chain.arm(False)
""",
        """            if chain.released:
                raise UnprovenChainError("Die Freigabekette schaltet sich selbst wieder ein.")
        finally:
            pass
""",
    ),
    Mutation(
        "Eine Kette, die sich nicht bewies, gilt als bewiesen",
        OPERATIONS,
        "raise OperationError(str(error)) from error",
        "print(error)",
    ),
    Mutation(
        "Die Maschine geht an, obwohl eine Achse auf dem Endschalter steht",
        OPERATIONS,
        '        if tripped:\n            raise OperationError(\n                f"Endschalter',
        '        if False:\n            raise OperationError(\n                f"Endschalter',
    ),
    Mutation(
        "Vom Endschalter weg: fährt auch weiter auf ihn zu",
        OPERATIONS,
        '        if at_min != at_max and at_min != (direction == "plus"):\n',
        "        if False:\n",
    ),
    Mutation(
        "Vom Endschalter weg: fährt 5 mm, obwohl unklar ist, welche Achse darauf steht",
        OPERATIONS,
        "goes_all_the_way = is_proven and readings.tripped_limits(driver.stat) == 1",
        "goes_all_the_way = is_proven and at_min != at_max",
    ),
    Mutation(
        "Vom Endschalter weg: fährt schnell",
        SETUP_MODE,
        "FASTEST_MM_PER_SECOND: Final = 2.0",
        "FASTEST_MM_PER_SECOND: Final = 50.0",
    ),
    Mutation(
        "Ein übergangener Endschalter bleibt nach einem Abbruch übergangen",
        OPERATIONS,
        (
            "        if readings.looks_past_limits(driver.stat):\n"
            '            driver.send("override_limits")\n'
        ),
        '        if False:\n            driver.send("override_limits")\n',
    ),
    Mutation(
        "Ein Endschalter, der ausgelöst blieb, gilt als frei",
        OPERATIONS,
        "        if still_on:\n            raise UnsafeStateError(\n",
        "        if False:\n            raise UnsafeStateError(\n",
    ),
    Mutation(
        "Niemand sagt, dass noch eine zweite Achse auf ihrem Endschalter steht",
        OPERATIONS,
        "        if still_on and axis not in still_on:\n",
        "        if False:\n",
    ),
    Mutation(
        "Niemand sagt, dass eine andere Achse auf dem Schalter stehen kann",
        OPERATIONS,
        "        if still_on and not goes_all_the_way:\n",
        "        if False:\n",
    ),
    Mutation(
        "Vom Endschalter weg: Nach einem Jog bewegt sie sich nicht",
        OPERATIONS,
        (
            '        driver.send("mode", driver.linuxcnc.MODE_MANUAL)\n'
            "        yield from driver.wait_for(\n"
            "            lambda: ("
        ),
        "        yield from driver.wait_for(\n            lambda: True or (",
    ),
    Mutation(
        "Vom Endschalter weg: LinuxCNC hält den Schalter weiter für ausgelöst",
        OPERATIONS,
        "            lambda: readings.looks_past_limits(driver.stat),\n            0.5,",
        "            lambda: True,\n            0.5,",
    ),
    Mutation(
        "Vom Endschalter weg: Sie fährt lange nach dem Loslassen los",
        OPERATIONS,
        "        if driver.clock() - begun > _STILL_MEANT_SECONDS:\n",
        "        if False:\n",
    ),
    Mutation(
        "Vom Endschalter weg: Eine abgebrochene Fahrt gilt als gelungen",
        OPERATIONS,
        "        if way < distance - _ON_TOP_MM:\n",
        "        if False:\n",
    ),
    Mutation(
        "Nach einem Fehlschlag am Endschalter bleibt die Maschine eingeschaltet",
        DRIVER,
        "class UnsafeStateError(OperationError):",
        "class UnsafeStateError(Exception):",
    ),
    Mutation(
        "Eine Störung während des Beweises zählt als bewiesen",
        RELEASE_PROOF,
        (
            "            if self._obstacle() is not None:\n"
            "                steps.close()\n"
            "                return False\n"
        ),
        "            if False:\n                return False\n",
    ),
    Mutation(
        "Wer beim Start den Not-Aus drückt, bekommt keine Steuerung",
        RELEASE_PROOF,
        (
            "                if self._obstacle() is not None:\n"
            "                    return False\n"
            "                raise\n"
        ),
        "                raise\n",
    ),
    Mutation(
        "Nach einem gestörten Beweis geht die Maschine trotzdem an",
        OPERATIONS,
        (
            "            if obstacle is None and not self._is_chain_proven:\n"
            "                obstacle ="
        ),
        "            if False:\n                obstacle =",
    ),
    Mutation(
        "Achsen ohne Referenzschalter gelten auch nach einem Stopp als referenziert",
        CONFIGURATION,
        "    velocity, sequence = 0.0, []\n",
        '    velocity, sequence = 0.0, ["HOME_SEQUENCE = 2"]\n',
    ),
    Mutation(
        "Achsen ohne Referenzschalter gelten schon vor den anderen als referenziert",
        OPERATIONS,
        "        if searching:\n            # Bei allen",
        (
            "        for joint in set(joints) - set(searching):\n"
            '            driver.send("home", joint)\n'
            "        if searching:\n"
            "            # Bei allen"
        ),
    ),
    Mutation(
        "Achsen ohne Referenzschalter werden nie referenziert",
        OPERATIONS,
        "            if joint in searching:\n                continue\n",
        "            if True:\n                continue\n",
    ),
    Mutation(
        "Ein gerechnetes Signal sieht aus wie ein gemeldetes",
        MESA_HAL,
        '            *feed_wiring_lines("xorian-speed-reached xorian-speed.and"),\n        ]\n',
        '            *feed_wiring_lines("xorian-speed-reached xorian-speed.and"),\n'
        "        ]\n"
        '        self.watched["at-speed"] = "xorian-feed-allowed"\n',
    ),
    Mutation(
        "Ein fehlender Taster sieht aus wie ein freier",
        SIMULATOR,
        '{"tripped": inputs.get(name), ',
        '{"tripped": inputs.get(name, False), ',
    ),
    Mutation(
        "Auch bei eingeschalteter Maschine fährt eine Achse vom Endschalter weg",
        STATE_MACHINE,
        '"axis.leave_limit": CommandRule(frozenset({"off", "estop"}))',
        '"axis.leave_limit": CommandRule(frozenset({"off", "estop", "idle"}))',
    ),
    Mutation(
        "Ein fehlender Endschalter sieht aus wie ein freier",
        SIMULATOR,
        'inputs.get(f"{name}-min")',
        'inputs.get(f"{name}-min", False)',
    ),
    Mutation(
        "Der Status sagt nicht, welche Achse keinen Referenzschalter hat",
        COMMANDS,
        '"method": "manual"',
        '"method": "switch"',
    ),
    Mutation(
        "Eine Spindel, die nicht links herum kann, bekommt M4",
        PROGRAM_CHECK,
        "    if not situation.spindle.can_reverse:\n",
        "    if False:\n",
    ),
    Mutation(
        "Eine Achse fährt im Takt einer Spindel, die niemand zählt",
        PROGRAM_CHECK,
        "        elif not situation.spindle.counts_turns:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Die Startprüfung weiß nicht, was die Spindel kann",
        PROGRAM_RUNNER,
        "                    spindle=self._profile.spindle,\n",
        "",
    ),
    Mutation(
        "Eine getippte Zeile mit M4 erreicht eine Spindel, die nur rechts herum kann",
        TYPED_LINE,
        "        if turns_back and not spindle.can_reverse:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine getippte Zeile mit G95 erreicht eine Karte ohne Drehgeber",
        TYPED_LINE,
        "        if use.synchronized_line is not None and not spindle.counts_turns:\n",
        "        if False:\n",
    ),
    Mutation(
        "M4 in einem gerufenen Unterprogramm fällt in MDI nicht auf",
        TYPED_LINE,
        'loaded if text.calls_another(1) else b""',
        'b""',
    ),
    Mutation(
        "Ohne Vorschau fällt M4 nicht auf",
        PROGRAM_CHECK,
        "        findings.extend(_beyond_the_spindle(situation.asks_of_the_spindle, situation))\n",
        "",
    ),
    Mutation(
        "Ohne Vorschau erfährt die Startprüfung nicht, was das Programm verlangt",
        PROGRAM_RUNNER,
        (
            "                    asks_of_the_spindle=spindle_use(copy.content)\n"
            "                    if isinstance(result, PreviewError)\n"
            "                    else SpindleUse(),\n"
        ),
        "",
    ),
    Mutation(
        "M4 fällt in der Vorschau nicht auf",
        RECORDER,
        'if block.has("m", 4.0) and self._reverse_line is None:',
        "if False:",
    ),
    Mutation(
        "G95 fällt in der Vorschau nicht auf",
        RECORDER,
        "if by_the_turn or state.motion_mode in _THREAD_MODES or",
        "if state.motion_mode in _THREAD_MODES or",
    ),
    Mutation(
        "Die Frage nach der Karte schreibt in ihren Speicher",
        CARD_DETECTION,
        "(0x5D88)",
        "(0xDD88)",
    ),
    Mutation(
        "Der Service fragt die Karte, während LinuxCNC mit ihr spricht",
        PROFILE_MANAGER,
        "        if self._activator.uses_a_card:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine fremde Karte passt zum Profil",
        PROFILE_MANAGER,
        "        if found in card.own_names:\n",
        "        if True:\n",
    ),
    Mutation(
        "Ein Profil startet mit Warnungen, die niemand gelesen hat",
        PROFILE_MANAGER,
        "[warning for warning in warnings if warning.id not in confirmed]",
        "[]",
    ),
    Mutation(
        "Eine andere Maschine beginnt still ohne Nullpunkte und Werkzeuge",
        PROFILE_MANAGER,
        "found = (is_another_machine(machine, in_force), will_measure_otherwise(profile, machine))",
        "found = (None, will_measure_otherwise(profile, machine))",
    ),
    Mutation(
        "Eine unlesbare Werkzeugtabelle gilt als leer",
        MACHINE_DATA,
        "        tools = None\n",
        "        tools = 0\n",
    ),
    Mutation(
        "Dass in G55 ein Nullpunkt liegt, sagt die Prüfung nicht",
        MACHINE_DATA,
        "zero = ZeroPoints.read((folder / PARAMETER_FILE_NAME).read_bytes())",
        "zero = ZeroPoints()",
    ),
    Mutation(
        "Simulator und echte Maschine teilen sich Nullpunkte, wenn sie gleich heißen",
        MACHINE_DATA,
        'hashlib.sha256(f"{kind}\\n{name}".encode())',
        "hashlib.sha256(name.encode())",
    ),
    Mutation(
        "Ein Leerzeichen mehr im Namen, und Werkzeuge und Nullpunkte sind weg",
        MACHINE_DATA,
        '" ".join(unicodedata.normalize("NFC", machine.name).lower().split())',
        'unicodedata.normalize("NFC", machine.name).lower()',
    ),
    Mutation(
        "Zwei Maschinen, die sich im Ordner gleich schreiben, teilen sich Werkzeuge",
        MACHINE_DATA,
        "f\"{readable or 'maschine'}-{digest}\"",
        "f\"{readable or 'maschine'}\"",
    ),
    Mutation(
        "Andere Schritte je Millimeter lassen jeden Nullpunkt still daneben liegen",
        MACHINE_DATA,
        '"steps": None if drive is None else [drive.steps_per_mm, drive.reverse],',
        '"steps": None,',
    ),
    Mutation(
        "Eine andere Referenzfahrt lässt jeden Nullpunkt still daneben liegen",
        MACHINE_DATA,
        "        reference = homing.at_mm\n",
        "        reference = 0.0\n",
    ),
    Mutation(
        "Ein anderer Verfahrweg lässt jeden Nullpunkt still daneben liegen",
        MACHINE_DATA,
        "[homing.direction, ends[homing.direction], homing.backoff_mm]",
        "[homing.direction, homing.backoff_mm]",
    ),
    Mutation(
        "Nach jeder geänderten Geschwindigkeit ist jeder Nullpunkt zu bestätigen",
        MACHINE_DATA,
        '        "reference": reference,\n',
        '        "reference": [reference, axis.max_velocity_mm_min],\n',
    ),
    Mutation(
        "Mit einem neuen Namen der Maschine kommen die Nullpunkte vom Tag des Updates zurück",
        MACHINE_DATA,
        "        if found and _settled(each) != _digests(found):\n",
        "        if False:\n",
    ),
    Mutation(
        "Was die alte Fassung nicht mehr sicherte, fehlt nach dem Update",
        MACHINE_DATA,
        "shutil.copyfile(newest_copy(file, memory), new / file.name)",
        "shutil.copyfile(file, new / file.name)",
    ),
    Mutation(
        "Ein Rest im Speicher gewinnt gegen das, was die alte Fassung gesetzt hat",
        MACHINE_DATA,
        "            shutil.rmtree(left, ignore_errors=True)\n",
        "",
    ),
    Mutation(
        "Dass die Achsen anders zählen, sagt vor dem Aktivieren niemand",
        PROFILE_MANAGER,
        "found = (is_another_machine(machine, in_force), will_measure_otherwise(profile, machine))",
        "found = (is_another_machine(machine, in_force), None)",
    ),
    Mutation(
        "Auch wo noch nichts eingerichtet ist, warnt die Prüfung vor anderen Achsen",
        MACHINE_DATA,
        "    if not facts.systems or facts.measured_with in (None, now):\n",
        "    if facts.measured_with in (None, now):\n",
    ),
    Mutation(
        "Wer die Achsen noch einmal ändert, hat das schon bestätigt",
        MACHINE_DATA,
        "        now[:12],\n",
        "",
    ),
    Mutation(
        "Wird nur ein anderer Schalter angeschlossen, gelten die Nullpunkte still weiter",
        MACHINE_DATA,
        '        "switches": {name: asdict(switch) for name, switch in axis.switches.items()},\n',
        "",
    ),
    Mutation(
        "Nach einem Update ist die Werkzeugtabelle leer",
        MACHINE_DATA,
        "KNOWN_FILE_NAME, DEFAULT_TOOL_TABLE_FILENAME)",
        "KNOWN_FILE_NAME)",
    ),
    Mutation(
        "Nullpunkte, von denen niemand weiß, wem sie gehören, gelten als bekannt",
        MACHINE_DATA,
        "names = _KEPT if folder != shared else",
        "names = _KEPT if True else",
    ),
    Mutation(
        "Bricht die Übernahme ab, startet die Maschine mit Werkzeugen und ohne Nullpunkte",
        MACHINE_DATA,
        'new = folder.with_name(f".{folder.name}.new")',
        "new = folder",
    ),
    Mutation(
        "Was sich nicht übernehmen lässt, fehlt still",
        MACHINE_DATA,
        "if os.path.lexists(folder / name)]",
        "if (folder / name).is_file()]",
    ),
    Mutation(
        "Ohne ihre alten Nullpunkte startet die Steuerung trotzdem",
        APP,
        'profile = replace(profile, obstacle=f"{text} {plain_reason(error)}{where}")',
        "del text, where",
    ),
    Mutation(
        "Ist offen, welches Profil gilt, zeigt „Werkzeuge“ die vom Simulator",
        APP,
        "        stands_for=store.machine_in_force or machine,\n",
        "",
    ),
    Mutation(
        "Jedes Profil beginnt wieder ohne Nullpunkte und Werkzeuge",
        APP,
        "return folder_of(profile.identity, self._data_root)",
        "return self._runtime_directory_for(profile)",
    ),
    Mutation(
        "Vor dem ersten Start sagt die Prüfung, es gebe noch keine Werkzeuge",
        APP,
        "older_data_for(folder, *old) or folder",
        "folder",
    ),
    Mutation(
        "„--check“ übersieht die Werkzeuge der Maschine",
        APP,
        "return older_data_for(folder, default_runtime_directory(profile)) or folder",
        "return default_runtime_directory(profile)",
    ),
    Mutation(
        "Welche Warnungen bestätigt sind, kommt nicht an",
        STATUS_STREAM,
        '                order["confirmed"],\n',
        "                [],\n",
    ),
    Mutation(
        "Welchen Text jemand geprüft hat, kommt beim Aktivieren nicht an",
        STATUS_STREAM,
        '                order["content"],\n',
        '                "",\n',
    ),
    Mutation(
        "Nach einem kurzen Halt rechnet der Hochlauf dort weiter, wo die Spindel war",
        MESA_HAL,
        'xorian-spindle-off.nand => xorian-restarting.load "\n',
        'xorian-spindle-off.nand => "\n',
    ),
    Mutation(
        "Dass eine Spindel beim Umkehren noch ausläuft, zählt nicht",
        MESA_HAL,
        'inputs = ["xorian-coasting-there.out", ',
        "inputs = [",
    ),
    Mutation(
        "Eine Meldung des Umrichters genügt, auch eine alte",
        MESA_HAL,
        '"xorian-no-wait.nand"]\n',
        '"xorian-no-wait.nand"][: 0 if report else 3]\n',
    ),
    Mutation(
        "Bei S0 beginnt der Vorschub ohne Spindel",
        MESA_HAL,
        '"xorian-restarting-there.out", "xorian-no-wait.nand"]',
        '"xorian-restarting-there.out"]',
    ),
    Mutation(
        "Der Hochlauf zählt schon, bevor die Spindel Strom hat",
        MESA_HAL,
        '"net xorian-spindle-enable => xorian-spindle-driven.sel xorian-spindle-off.in-00"',
        '"net xorian-spindle-has-speed => xorian-spindle-driven.sel xorian-spindle-off.in-00"',
    ),
    Mutation(
        "Nach einem Stopp läuft die Spindel weiter oder sogar an",
        RELEASE_CHAIN,
        '        "net xorian-spindle-on spindle.0.on => xorian-spindle.in-02",\n',
        '        "net xorian-spindle-on spindle.0.on",\n        "setp xorian-spindle.in-02 1",\n',
    ),
    Mutation(
        "Ein Relais zieht auch bei S0 an",
        RELEASE_CHAIN,
        'f"net {signal} => xorian-spindle.in-{number:02d}"',
        'f"setp xorian-spindle.in-{number:02d} 1"',
    ),
    Mutation(
        "Bei M4 steht eine Spindel, die Takt und Richtung bekommt",
        MESA_HAL,
        "        if spindle.can_reverse:\n",
        "        if spindle.reverse is not None:\n",
    ),
    Mutation(
        "Der Ausgang für die Drehrichtung bleibt an, wenn die Kette abschaltet",
        MESA_HAL,
        '"net xorian-spindle-enable => xorian-spindle-back.in-01"',
        '"setp xorian-spindle-back.in-01 1"',
    ),
    Mutation(
        "Ein Schnitt ohne Spindel wartet auf eine Meldung des Umrichters",
        MESA_HAL,
        '"net xorian-spindle-not-on xorian-not-on.nand => xorian-may-feed.in-01"',
        '"net xorian-spindle-not-on xorian-not-on.nand"',
    ),
    Mutation(
        "Nach einem Stopp sagt die Anzeige, dass die Spindel läuft",
        READINGS,
        'if not spindle["direction"] or',
        'if not spindle["enabled"] or',
    ),
    Mutation(
        "Neben einer stehenden Spindel steht noch ihre Drehzahl",
        READINGS,
        '0.0 if direction == "stopped" else abs(float(spindle["speed"]))',
        'abs(float(spindle["speed"]))',
    ),
    Mutation(
        "Nach einem Stopp glaubt der Interpreter noch an sein M3",
        OPERATIONS,
        "            # switched on by hand goes on turning.\n"
        '            yield from self._enter(f"M5 S{self._resting_speed:.15g}")\n',
        "            pass\n",
    ),
    Mutation(
        "Nach „Stopp“ gilt noch die Drehzahl eines anderen Fräsers",
        OPERATIONS,
        "            # switched on by hand goes on turning.\n"
        '            yield from self._enter(f"M5 S{self._resting_speed:.15g}")\n',
        '            yield from self._enter("M5")\n',
    ),
    Mutation(
        "Was sich ein Programm mit M70 gemerkt hat, überlebt es",
        OPERATIONS,
        '            yield from self._enter("M71")\n',
        "            pass\n",
    ),
    Mutation(
        "Nach „Stopp“ in Ruhe genügt ein M3 für die alte Drehzahl",
        OPERATIONS,
        'driver.now.mode != "manual" or speaks_of_the_spindle:',
        'driver.now.mode != "manual":',
    ),
    Mutation(
        "Nach „Stopp“ in Ruhe gilt ein getipptes S weiter",
        OPERATIONS,
        "            driver.spindle_or_coolant_on or readings.speed_word(stat) != "
        "self._resting_speed\n",
        "            driver.spindle_or_coolant_on\n",
    ),
    Mutation(
        "Jedes „Stopp“ in Ruhe stellt den Interpreter neu ein",
        OPERATIONS,
        'driver.now.mode != "manual" or speaks_of_the_spindle:',
        'driver.now.mode != "manual" or True:',
    ),
    Mutation(
        "Hinter einem Relais sperrt jeder Lauf das nächste M3",
        CONFIGURATION,
        '    return spindle.rpm_max if spindle.output == "on_off" else 0.0\n',
        "    return 0.0\n",
    ),
    Mutation(
        "Auch ohne Relais gilt nach jedem Lauf die größte Drehzahl",
        CONFIGURATION,
        '    return spindle.rpm_max if spindle.output == "on_off" else 0.0\n',
        "    return spindle.rpm_max\n",
    ),
    Mutation(
        "Vor jedem Programm geht eine von Hand eingeschaltete Spindel aus",
        OPERATIONS,
        "        if not self._aligned:\n            # SAFETY: The spindle stands since",
        "        if True:\n            # SAFETY: The spindle stands since",
    ),
    Mutation(
        "Beim zweiten Mal behalten Achsen ohne Referenzschalter still ihre alte Stelle",
        OPERATIONS,
        "        yield from self._forget_references(joints)\n",
        "",
    ),
    Mutation(
        "Stopp vor dem Wegfahren lässt die Maschine an und den Endschalter unbeachtet",
        OPERATIONS,
        "        switch_off = switch_off or readings.looks_past_limits(driver.stat)\n",
        "",
    ),
    Mutation(
        "Auch ohne Strom bleibt ein gemeinsamer End- und Referenzschalter ausgeblendet",
        MESA_HAL,
        'f"net xorian-axes-enabled => {gate}.in-01"',
        'f"setp {gate}.in-01 1"',
    ),
    Mutation(
        "Der Schrittkanal der Spindel läuft schneller hoch, als das Profil sagt",
        MESA_HAL,
        "acceleration=highest / spindle.spinup_s,",
        "acceleration=highest / spindle.spinup_s * STEP_RATE_RESERVE,",
    ),
    Mutation(
        "Die Klemme für die Drehzahl schaltet niemand ein",
        MESA_HAL,
        '            enables.append(f"{card.prefix}.{analog.enable}")\n',
        "",
    ),
    Mutation(
        "Hinter einem Relais zählt für den Hochlauf das S des Programms",
        CONFIGURATION,
        'return spindle.rpm_max if spindle.output == "on_off" else spindle.rpm_min',
        "return spindle.rpm_min",
    ),
    Mutation(
        "Nach M49 bremst die Freigabekette kein Programm mehr",
        RELEASE_CHAIN,
        '("motion.feed-inhibit", "motion.feed-hold", ',
        '("motion.feed-inhibit", ',
    ),
    Mutation(
        "Nach M51 P0 bremst die Freigabekette keinen Jog mehr",
        DRIVER,
        '        if not self.stat.spindle[0]["override_enabled"]:\n',
        "        if False:\n",
    ),
    Mutation(
        "Vor dem Jog schaltet sich der Regler der Spindel ab statt ein",
        DRIVER,
        'self.adjust("set_spindle_override", 1, 0)',
        'self.adjust("set_spindle_override", 0, 0)',
    ),
    Mutation(
        "M53 mit einem berechneten P fällt nicht auf",
        PROGRAM_TEXT,
        'block.has("p", 0.0, None)',
        'block.has("p", 0.0)',
    ),
    Mutation(
        "M53 P1 gilt als M53 P0",
        PROGRAM_TEXT,
        'block.has("m", 53.0, None) and block.has("p", 0.0, None)',
        'block.has("m", 53.0, None)',
    ),
    Mutation(
        "M53 P0 in einem Kommentar sperrt ein Programm",
        PROGRAM_TEXT,
        '        if block is not None and block.has("m", 53.0, None) and',
        '        if block is None or block.has("m", 53.0, None) and',
    ),
    Mutation(
        "M53 P0 lässt sich in MDI eingeben",
        TYPED_LINE,
        "        if line_that_releases_the_brake(program) is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "M3 ohne Drehzahl lässt sich in MDI eingeben",
        TYPED_LINE,
        "        if wants_it and speed == 0.0:\n",
        "        if False:\n",
    ),
    Mutation(
        "„S0“ allein lässt sich bei laufender Spindel eingeben",
        TYPED_LINE,
        'wants_it = turns or (block.has("s") and not block.has("m", 5.0))',
        "wants_it = turns",
    ),
    Mutation(
        "„T2 M6 M3“ getippt, und das neue Werkzeug läuft so schnell wie das alte",
        TYPED_LINE,
        '        if turns and is_new and not block.has("s") and spindle.output != "on_off":\n',
        "        if False:\n",
    ),
    Mutation(
        "Auch an einem Relais verlangt ein getippter Wechsel eine Drehzahl",
        TYPED_LINE,
        ' and not block.has("s") and spindle.output != "on_off":\n',
        ' and not block.has("s"):\n',
    ),
    Mutation(
        "„M5 S0“ lässt sich nicht eingeben",
        TYPED_LINE,
        '(block.has("s") and not block.has("m", 5.0))',
        'block.has("s")',
    ),
    Mutation(
        "M19 lässt sich in MDI eingeben",
        TYPED_LINE,
        "        if use.orient_line is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "M3 in MDI kennt die Drehzahl nicht, die gerade gilt",
        TYPED_LINE,
        'if block.has("s") else rpm_word',
        'if block.has("s") else 0.0',
    ),
    Mutation(
        "Die MDI-Zeile erfährt nicht, welche Drehzahl gerade gilt",
        COMMANDS,
        "                basis.rpm_word,\n                b",
        "                1.0,\n                b",
    ),
    Mutation(
        "M53 P0 in einem Programm sperrt den Start nicht",
        PROGRAM_CHECK,
        "    if situation.brake_line is not None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Ein Programm mit M3 S0 startet",
        PROGRAM_CHECK,
        "    if preview.standing_spindle_line is not None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Ohne jede Drehzahl wird nur gefragt",
        PROGRAM_CHECK,
        "    if situation.rpm_word == 0.0 and preview.spindle_speed_feed_line is not None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Fehlt die Drehzahl nur bis zum ersten Vorschub, startet es nicht",
        PROGRAM_CHECK,
        "    if situation.rpm_word == 0.0 and preview.spindle_speed_feed_line is not None:\n",
        "    if situation.rpm_word == 0.0 and preview.spindle_speed_line is not None:\n",
    ),
    Mutation(
        "Mit T2 läuft die Spindel so schnell wie mit T1, und niemand fragt",
        PROGRAM_CHECK,
        "    if carried:\n",
        "    if False:\n",
    ),
    Mutation(
        "Steht die Spindel beim Start, fragt der Dialog, als liefe sie schon",
        PROGRAM_CHECK,
        "preview.carried_from_start is not None and situation.spindle_is_on",
        "preview.carried_from_start is not None",
    ),
    Mutation(
        "Hinter einem Relais fragt der Dialog nach einer Drehzahl, die dort nichts ändert",
        PROGRAM_CHECK,
        '    if situation.spindle.output == "on_off":\n        return  # Dort',
        "    if False:\n        return  # Dort",
    ),
    Mutation(
        "Ein Programm mit M19 startet",
        PROGRAM_CHECK,
        "    if preview.orient_line is not None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Eine zu kleine Drehzahl fällt nicht auf",
        PROGRAM_CHECK,
        "slowest.rpm < spindle.rpm_min",
        "False",
    ),
    Mutation(
        "Eine zu große Drehzahl fällt nicht auf",
        PROGRAM_CHECK,
        "fastest.rpm > spindle.rpm_max",
        "False",
    ),
    Mutation(
        "An einem Relais fragt niemand nach der Drehzahl",
        PROGRAM_CHECK,
        '    if spindle.output == "on_off":\n',
        "    if False:\n",
    ),
    Mutation(
        "Eine unmögliche Drehzahl sperrt den Start",
        PROGRAM_CHECK,
        '        "spindle_speed_unset",\n        "spindle_speed_limited",\n'
        '        "unset_parameter",\n        "preview_failed",\n    }\n',
        '        "spindle_speed_unset",\n        "unset_parameter",\n'
        '        "preview_failed",\n    }\n',
    ),
    Mutation(
        "Die Startprüfung erfährt nicht, welche Drehzahl gerade gilt",
        PROGRAM_RUNNER,
        "                    rpm_word=basis.rpm_word,\n",
        "",
    ),
    Mutation(
        "Die Startprüfung sucht nicht nach M53 P0",
        PROGRAM_RUNNER,
        "                    brake_line=line_that_releases_the_brake(copy.content),\n",
        "",
    ),
    Mutation(
        "Dass die Spindel ohne S läuft, bemerkt die Vorschau nicht",
        SPINDLE_WATCH,
        "            self.unnamed_speed_line = self.unnamed_speed_line or held.on_line or line\n",
        "",
    ),
    Mutation(
        "Dreht sie nur in einer Pause ohne eigenes S, fragt niemand",
        SPINDLE_WATCH,
        "            if not pause.is_judged:\n                "
        "self._judge_turning(pause.line, during)\n",
        "            if not pause.is_judged and during.is_named:\n                "
        "self._judge_turning(pause.line, during)\n",
    ),
    Mutation(
        "Ein S in einem früheren Satz zählt nicht",
        SPINDLE_WATCH,
        "            else:\n                self._speeds_here",
        '            elif block.has("m", 3.0, 4.0):\n                self._speeds_here',
    ),
    Mutation(
        "S0 zählt als kleinste Drehzahl",
        SPINDLE_WATCH,
        "        if rpm == 0.0:\n            return\n",
        "",
    ),
    Mutation(
        "Eine Drehzahl zählt erst, wenn das Programm die Spindel selbst eingeschaltet hat",
        SPINDLE_WATCH,
        "        if rpm == 0.0:\n            return\n",
        "        if rpm == 0.0 or not self._was_turning:\n            return\n",
    ),
    Mutation(
        "Mitten im Satz gilt die alte Drehzahl als die, die er berechnet",
        SPINDLE_WATCH,
        "        if self._is_amid(line, following):\n",
        "        if False:\n",
    ),
    Mutation(
        "Fährt der Satz selbst, der eine Drehzahl berechnet, bleibt sie unbekannt",
        SPINDLE_WATCH,
        "and line != computed and following <= computed",
        "and following <= computed",
    ),
    Mutation(
        "Was nicht dreht, fährt mit S0",
        SPINDLE_WATCH,
        "self.standing_from_start_line or line\n            return\n",
        "self.standing_from_start_line or line\n",
    ),
    Mutation(
        "Holt M72 die Drehzahl vom Start zurück, sieht sie wie ein S0 des Programms aus",
        SPINDLE_WATCH,
        "stands and not self._keeps_the_start",
        "stands",
    ),
    Mutation(
        "Auch wenn sich das Programm nur Eigenes merkt, zählt ein S0 als ungenannt",
        SPINDLE_WATCH,
        'block.has("m", 70.0, 73.0) and not held.is_named',
        'block.has("m", 70.0, 73.0)',
    ),
    Mutation(
        "Was sich M73 vom Start merkt, bleibt unbemerkt",
        SPINDLE_WATCH,
        'block.has("m", 70.0, 73.0) and not held.is_named',
        'block.has("m", 70.0) and not held.is_named',
    ),
    Mutation(
        "Die kleinste Drehzahl ist die erste",
        SPINDLE_WATCH,
        "self.slowest is None or rpm < self.slowest.rpm",
        "self.slowest is None",
    ),
    Mutation(
        "Die größte Drehzahl ist die erste",
        SPINDLE_WATCH,
        "self.fastest is None or rpm > self.fastest.rpm",
        "self.fastest is None",
    ),
    Mutation(
        "Nach einem Werkzeugwechsel gilt die Spindel als nie geschaltet",
        SPINDLE_WATCH,
        'stops = block.has("m", 5.0, 6.0)',
        'stops = block.has("m", 5.0)',
    ),
    Mutation(
        "Einer Fahrt, die LinuxCNC noch zurückhält, rechnet die Vorschau das nächste M5 an",
        SPINDLE_WATCH,
        "self._reading = line if is_ahead else None",
        "self._reading = None",
    ),
    Mutation(
        "Eine zurückgehaltene Fahrt bekommt die Drehzahl der nächsten",
        SPINDLE_WATCH,
        "self._reading = line if is_ahead else None",
        'self._reading = line if is_ahead and not block.has("s") else None',
    ),
    Mutation(
        "Nach dem Ende der Radiuskorrektur gilt weiter, was vorher galt",
        SPINDLE_WATCH,
        "        self._read_ahead.clear()\n",
        "        pass\n",
    ),
    Mutation(
        "Wer das Werkzeug hebt, wird trotzdem nach der Spindel gefragt",
        RECORDER,
        "            goes_on = is_sideways or rises_mm < 0\n",
        "            goes_on = True\n",
    ),
    Mutation(
        "Ein Eilgang zur Seite gilt als Schnitt",
        RECORDER,
        "        if not (is_rapid or is_probe) and (",
        "        if not is_probe and (",
    ),
    Mutation(
        "Ein Bohrer, der mit stehender Spindel eintaucht, fällt nicht auf",
        RECORDER,
        "            goes_on = is_sideways or rises_mm < 0\n",
        "            goes_on = is_sideways\n",
    ),
    Mutation(
        "Ob das Programm die Spindel selbst ausgeschaltet hat, zählt nicht",
        SPINDLE_WATCH,
        "            elif self._may_cut and held.switches not in self._stood:\n",
        "            elif False:\n",
    ),
    Mutation(
        "Mit S0 nach oben fahren sperrt nicht",
        SPINDLE_WATCH,
        "elif held.rpm == 0.0 and self._feeds:",
        "elif held.rpm == 0.0 and self._may_cut:",
    ),
    Mutation(
        "Im Eilgang mit S0 sperrt schon",
        SPINDLE_WATCH,
        "elif held.rpm == 0.0 and self._feeds:",
        "elif held.rpm == 0.0:",
    ),
    Mutation(
        "Auch ganz oben fragt es nach der Spindel",
        RECORDER,
        "self._spindle.feed(may_cut=goes_on and not stays_on_top)",
        "self._spindle.feed(may_cut=goes_on)",
    ),
    Mutation(
        "Ein S vor dem ersten Vorschub kommt zu spät",
        SPINDLE_WATCH,
        "            if self._feeds:\n                self.unnamed_feed_line",
        "            if True:\n                self.unnamed_feed_line",
    ),
    Mutation(
        "Fahrten sieht sich niemand auf eine stehende Spindel hin an",
        RECORDER,
        "            self._spindle.feed(may_cut=goes_on and not stays_on_top)\n",
        "            pass\n",
    ),
    Mutation(
        "Ein Bogen taucht zwischen seinen Enden ein, und niemand fragt",
        RECORDER,
        "all(map(self._is_on_top, points))",
        "self._is_on_top(end)",
    ),
    Mutation(
        "Schräg vom höchsten Punkt hinab gilt als ganz oben",
        RECORDER,
        "self._is_on_top(start) and all(map(self._is_on_top, points))",
        "self._is_on_top(start)",
    ),
    Mutation(
        "Schräg bis ganz nach oben gilt als ganz oben",
        RECORDER,
        "self._is_on_top(start) and all(map(self._is_on_top, points))",
        "all(map(self._is_on_top, points))",
    ),
    Mutation(
        "Dass eine Drehzahl vom Werkzeug davor stammt, bemerkt die Vorschau nicht",
        SPINDLE_WATCH,
        "        if not held.is_meant:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine neue Drehzahl nach dem Wechsel gilt als die alte",
        SPINDLE_WATCH,
        "        self._meant.add(rpm)\n        self._latest",
        "        self._latest",
    ),
    Mutation(
        "Eine neue Drehzahl vor dem Wechsel gilt als die alte",
        SPINDLE_WATCH,
        "self._latest if self._is_unused else None",
        "None",
    ),
    Mutation(
        "Hat das neue Werkzeug sein eigenes S, gilt das von davor trotzdem weiter",
        SPINDLE_WATCH,
        "        self._latest, self._from_before = rpm, None\n",
        "        self._latest = rpm\n",
    ),
    Mutation(
        "Auch nach einem berechneten S gilt das von davor weiter",
        SPINDLE_WATCH,
        "            self._from_before = self._computed_in = None\n",
        "            self._computed_in = None\n",
    ),
    Mutation(
        "Ein S in der Zeile des Wechsels gilt nur, bis das neue Werkzeug ein anderes bekommt",
        SPINDLE_WATCH,
        "self._meant, self._directions = {*self._speeds_here}, {*self._directions_here}",
        "self._meant, self._directions = set(), {*self._directions_here}",
    ),
    Mutation(
        "Womit das neue Werkzeug schon lief, gilt nach dem nächsten S als fremd",
        SPINDLE_WATCH,
        "            self._meant.add(held.rpm)\n",
        "            pass\n",
    ),
    Mutation(
        "Wartet das Programm auf einen Eingang, läuft die Spindel angeblich nicht",
        SPINDLE_WATCH,
        '        if block.has("m", 66.0):  # Noch',
        "        if False:  # Noch",
    ),
    Mutation(
        "Dreht das neue Werkzeug nur in der Pause zu schnell, fragt niemand",
        SPINDLE_WATCH,
        "                self._judge_turning(pause.line, during)\n",
        "                pass\n",
    ),
    Mutation(
        "War die Spindel von Hand eingeschaltet, dreht T2 so schnell wie T1",
        SPINDLE_WATCH,
        "        elif held.is_doubtful:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Auch bei ausgeschalteter Spindel gilt das S vor dem Wechsel als benutzt",
        SPINDLE_WATCH,
        "            if is_turning or held.switches == 0:\n",
        "            if True:\n",
    ),
    Mutation(
        "Eine Drehzahl, mit der schon gefräst wurde, gilt auch als die des nächsten Werkzeugs",
        SPINDLE_WATCH,
        "self._latest if self._is_unused else None",
        "self._latest",
    ),
    Mutation(
        "Auch beim Antasten soll die Spindel laufen",
        RECORDER,
        "        if not (is_rapid or is_probe) and (",
        "        if not is_rapid and (",
    ),
    Mutation(
        "Was ein Satz von der Spindel verlangt, sieht die Vorschau nicht",
        RECORDER,
        "        self._spindle.end_line(self.line, state.spindle, state.speed, "
        "following=following)\n",
        "",
    ),
    Mutation(
        "Mit Radiuskorrektur hält die Vorschau nichts für zurückgehalten",
        RECORDER,
        "        is_ahead = self._text.compensates\n",
        "        is_ahead = False\n",
    ),
    Mutation(
        "In einer Schleife zählt nur, was beim letzten Durchlauf galt",
        SPINDLE_WATCH,
        "            return held | {now} if line == self._reading else held\n",
        "            return {now}\n",
    ),
    Mutation(
        "In einer Schleife zählt nur, was beim ersten Durchlauf galt",
        SPINDLE_WATCH,
        "self._read_ahead.setdefault(self._reading, set()).add(held)",
        "self._read_ahead.setdefault(self._reading, {held})",
    ),
    Mutation(
        "Was der letzte Satz verlangt, zählt für seine eigene Fahrt nicht",
        SPINDLE_WATCH,
        "            return held | {now} if line == self._reading else held\n",
        "            return held\n",
    ),
    Mutation(
        "Zwischen zwei markierten Zeilen gilt der Stand von jetzt",
        SPINDLE_WATCH,
        "        return {now} if before is None else self._read_ahead[before]\n",
        "        return {now}\n",
    ),
    Mutation(
        "Was vor langer Zeit galt, zählt für jede spätere Fahrt",
        SPINDLE_WATCH,
        "        if self._has_released and not self._feeds:\n            self.catch_up()\n",
        "",
    ),
    Mutation(
        "Mit einer berechneten Drehzahl gilt auch die alte, die M73 zurückholt, als neu",
        SPINDLE_WATCH,
        "if is_right_after or not self.brings_speeds_back or is_new:",
        "if True:",
    ),
    Mutation(
        "Dass M72 und M73 im Programm stehen, erfährt die Spindel nicht",
        RECORDER,
        "brings_speeds_back=text.brings_modes_back",
        "brings_speeds_back=False",
    ),
    Mutation(
        "S0 hält eine von Hand eingeschaltete Spindel an, und niemand fragt",
        SPINDLE_WATCH,
        "            if self._feeds and held.switches == 0 and held.rpm == 0 and held.is_named:\n",
        "            if False:\n",
    ),
    Mutation(
        "Dass ein S0 die eingeschaltete Spindel anhält, steht nicht im Dialog",
        PROGRAM_CHECK,
        "    elif preview.standing_from_start_line is not None and situation.spindle_is_on:\n",
        "    elif False:\n",
    ),
    Mutation(
        "Auch wenn die Spindel aus ist, sperrt ein S0 davor",
        PROGRAM_CHECK,
        "    elif preview.standing_from_start_line is not None and situation.spindle_is_on:\n",
        "    elif preview.standing_from_start_line is not None:\n",
    ),
    Mutation(
        "Auch ohne ein S0 im Programm heißt es, die Spindel stehe still",
        SPINDLE_WATCH,
        " and held.rpm == 0 and held.is_named:\n",
        " and held.rpm == 0:\n",
    ),
    Mutation(
        "Der Stand der Spindel ist der von der letzten neuen Zeile",
        RECORDER,
        "*self._view.spindle, is_ahead",
        "self._state.spindle, self._state.speed, is_ahead",
    ),
    Mutation(
        "Ein Vorschub, der nichts bewegt, zählt als Fahrt",
        RECORDER,
        " and (is_sideways or abs(rises_mm) > _SAME_PLACE_MM):\n",
        ":\n",
    ),
    Mutation(
        "Von einem neuen Werkzeug erfährt die Spindel nichts",
        RECORDER,
        "        self._spindle.change_tool(is_another=is_another)\n",
        "",
    ),
    Mutation(
        "Dasselbe Werkzeug noch einmal verlangt, und seine Drehzahl gilt als fremd",
        SPINDLE_WATCH,
        "        if not is_another:\n            return\n",
        "",
    ),
    Mutation(
        "Kommt ein Werkzeug zurück, gilt jede Drehzahl, die für ein anderes genannt war",
        SPINDLE_WATCH,
        "self._meant, self._directions = {*self._speeds_here}, {*self._directions_here}",
        "self._meant, self._directions = self._meant, {*self._directions_here}",
    ),
    Mutation(
        "Womit die Spindel warm lief, gilt auch dem nächsten Werkzeug",
        SPINDLE_WATCH,
        "            self._is_unused = self._is_unused and not is_turning\n",
        "",
    ),
    Mutation(
        "Eine Pause zählt nicht als Zeit, in der die Spindel läuft",
        SPINDLE_WATCH,
        '        if block.has("m", 0.0, 1.0, 60.0):\n',
        "        if False:\n",
    ),
    Mutation(
        "„M66 M5“: Beim Warten soll die Spindel schon stehen",
        SPINDLE_WATCH,
        "            self._wait_for_an_input(line, block, code, rpm)\n",
        "            self._pauses.append(_Pause(line, *_during(block, code, rpm), "
        "self._switches))\n",
    ),
    Mutation(
        "„M66 S500“: Beim Warten zählt noch die alte Drehzahl",
        SPINDLE_WATCH,
        'speed = block.number("s") if block.has("s") else rpm',
        "speed = rpm",
    ),
    Mutation(
        "„M66 S#1“: Was sich beim Warten dreht, zählt nicht",
        SPINDLE_WATCH,
        "self._pauses.append(_Pause(line, code, None, self._switches, is_judged=True))",
        "pass",
    ),
    Mutation(
        "„M66 S#1 T5 M6“: Beim Warten soll schon das neue Werkzeug drehen",
        SPINDLE_WATCH,
        "self._pauses.append(_Pause(line, code, None, self._switches, is_judged=True))",
        "self._pauses.append(_Pause(line, code, None, self._switches))",
    ),
    Mutation(
        "„M66 S#1 T5 M6“: Womit die Spindel beim Warten lief, gilt noch für ein drittes Werkzeug",
        SPINDLE_WATCH,
        "self._pauses.append(_Pause(line, code, None, self._switches, is_judged=True))",
        'self._pauses += [] if block.has("m", 6.0) else [_Pause(line, code, None, '
        "self._switches, True)]",
    ),
    Mutation(
        "Wartet ein Satz zweimal, zählt nur das zweite Mal",
        SPINDLE_WATCH,
        "self._pauses.append(_Pause(line, *_during(block, code, rpm), self._switches))",
        "self._pauses = [_Pause(line, *_during(block, code, rpm), self._switches)]",
    ),
    Mutation(
        "Eine Drehzahl, die noch niemand kennt, gilt als nie genannt",
        SPINDLE_WATCH,
        "        if not held.is_known:\n            return\n",
        "",
    ),
    Mutation(
        "Stand irgendwo S0, fällt beim Warten eine alte Drehrichtung nicht auf",
        SPINDLE_WATCH,
        "stands = held.is_known and held.is_named and held.rpm == 0.0",
        "stands = held.is_named and held.rpm == 0.0",
    ),
    Mutation(
        "„M66 S#1 T7 M6“: Dreht dabei T5 noch in der Richtung von T1, fragt niemand",
        SPINDLE_WATCH,
        "            self._judge_turning(line, self._with(code, 0.0)._replace(is_known=False))\n",
        "",
    ),
    Mutation(
        "„M72 S#1 M0“: Dass T5 in der Pause so schnell dreht wie T1, fällt nicht auf",
        SPINDLE_WATCH,
        "            if pause.code is not None and pause.rpm is None:\n",
        "            if pause.rpm is None:\n",
    ),
    Mutation(
        "„M66 S#1 T5 M6“: Dass die Spindel beim Warten schon von Hand lief, fällt unter den Tisch",
        SPINDLE_WATCH,
        "._replace(switches=pause.switches)",
        "",
    ),
    Mutation(
        "Was sich beim Warten mit M66 dreht, gilt für das nächste Werkzeug als unbenutzt",
        SPINDLE_WATCH,
        "        during = self._with(code, abs(speed))\n        self._note_time(during)\n",
        "        during = self._with(code, abs(speed))\n",
    ),
    Mutation(
        "Dreht das neue Werkzeug nur beim Warten mit M66 zu schnell, fragt niemand",
        SPINDLE_WATCH,
        "        self._note_time(during)\n        self._judge_turning(line, during)\n",
        "        self._note_time(during)\n",
    ),
    Mutation(
        "Dass M72 und M73 eine Spindel von Hand zurückholen, erfährt der Dialog nicht",
        RECORDER,
        "restores_spindle=self._spindle.brings_speeds_back",
        "restores_spindle=False",
    ),
    Mutation(
        "Holt M72 die alte Drehrichtung zurück, fragt niemand",
        SPINDLE_WATCH,
        "is_direction_meant=code in self._directions",
        "is_direction_meant=True",
    ),
    Mutation(
        "Welche Richtung für das vorige Werkzeug galt, gilt auch für das neue",
        SPINDLE_WATCH,
        "self._meant, self._directions = {*self._speeds_here}, {*self._directions_here}",
        "self._meant = {*self._speeds_here}",
    ),
    Mutation(
        "M4 in der Zeile des Wechsels gilt nicht für das neue Werkzeug",
        SPINDLE_WATCH,
        "self._meant, self._directions = {*self._speeds_here}, {*self._directions_here}",
        "self._meant, self._directions = {*self._speeds_here}, set()",
    ),
    Mutation(
        "Ohne eigene Drehzahl fällt eine alte Drehrichtung nicht auf",
        SPINDLE_WATCH,
        "stands = held.is_known and held.is_named and held.rpm == 0.0",
        "stands = held.rpm == 0.0",
    ),
    Mutation(
        "Mit S0 heißt es, die Spindel drehe verkehrt herum",
        SPINDLE_WATCH,
        "if held.code not in _TURNING or (stands and not self._keeps_the_start):",
        "if held.code not in _TURNING:",
    ),
    Mutation(
        "Dreht auch das dritte Werkzeug verkehrt herum, erfährt es niemand",
        SPINDLE_WATCH,
        "self._changes not in self._turned",
        "not self._turned",
    ),
    Mutation(
        "Zu jeder Zeile, in der sie verkehrt herum dreht, steht eine Stelle",
        SPINDLE_WATCH,
        "self._changes not in self._turned",
        "True",
    ),
    Mutation(
        "Alle Stellen mit alter Drehrichtung stehen da, und seien es hundert",
        SPINDLE_WATCH,
        "len(self.carried_directions) < MOST_PLACES and",
        "True and",
    ),
    Mutation(
        "Dieselbe Zeile mit alter Drehrichtung steht mehrmals da",
        SPINDLE_WATCH,
        "len(self.carried_directions) < MOST_PLACES and line not in self.carried_directions",
        "len(self.carried_directions) < MOST_PLACES",
    ),
    Mutation(
        "Schaltet M72 die Spindel aus, steht nur die Parkfahrt davor in der Frage",
        SPINDLE_WATCH,
        "            self._switches += 1\n            self._off_line = self._may_stop_line\n",
        "            self._off_line = self._may_stop_line\n",
    ),
    Mutation(
        "Die Frage nennt nicht, wo die Spindel ausging",
        SPINDLE_WATCH,
        "            self._off_line = self._may_stop_line\n",
        "            pass\n",
    ),
    Mutation(
        "„T5 M6 M3“ gilt als die Zeile, in der die Spindel ausging",
        SPINDLE_WATCH,
        "(stops and not self._directions_here) or",
        "stops or",
    ),
    Mutation(
        "Nach dem Ende eines Unterprogramms mit M73 nennt die Frage irgendeinen Satz davor",
        SPINDLE_WATCH,
        "self._may_stop_line = line if may_stop else 0",
        "self._may_stop_line = line",
    ),
    Mutation(
        "Dass M72 sie ausgeschaltet hat, steht nicht da",
        SPINDLE_WATCH,
        '(stops and not self._directions_here) or block.has("m", 72.0)',
        "(stops and not self._directions_here)",
    ),
    Mutation(
        "Lief die Spindel von Hand, steht nicht da, wo das Programm sie ausschaltet",
        SPINDLE_WATCH,
        "        if stops and self._switches == 0:\n",
        "        if False:\n",
    ),
    Mutation(
        "Jedes weitere M5 gilt als das, das sie ausgeschaltet hat",
        SPINDLE_WATCH,
        "        if stops and self._switches == 0:\n",
        "        if stops:\n",
    ),
    Mutation(
        "Die Frage nennt das letzte M5 und nicht das vor der ersten Stelle",
        SPINDLE_WATCH,
        "                if not self.off_lines:\n                    self.off_since",
        "                if True:\n                    self.off_since",
    ),
    Mutation(
        "Die Frage zeigt auf ein M3, bei dem die Drehzahl stimmt",
        SPINDLE_WATCH,
        "                self._latest, is_known = None, False\n",
        "                is_known = False\n",
    ),
    Mutation(
        "Endet nach einer Pause mit berechneter Drehzahl ein Unterprogramm, nennt die "
        "Frage die Pause",
        SPINDLE_WATCH,
        "            if pause.code is not None and pause.rpm is None:\n",
        "            if False:\n",
    ),
    Mutation(
        "Endet nach einer Pause ein Unterprogramm mit M73, zeigt die Frage auf die Pause",
        SPINDLE_WATCH,
        "code if pause.code is None else pause.code, rpm if pause.rpm is None else pause.rpm",
        "code, rpm",
    ),
    Mutation(
        "„M5 M0“: In der Pause soll sich die Spindel noch drehen",
        SPINDLE_WATCH,
        "        code = named[0] if named else 5\n",
        "        pass\n",
    ),
    Mutation(
        "„T5 M6 M0“: In der Pause soll sich die Spindel noch drehen",
        SPINDLE_WATCH,
        '    if named or block.has("m", 6.0):\n',
        "    if named:\n",
    ),
    Mutation(
        "„S900 M3 M0“ zählt mit der Drehzahl davor",
        SPINDLE_WATCH,
        "    return code, None if speed is None else abs(speed)\n",
        "    return code, abs(rpm)\n",
    ),
    Mutation(
        "„M72 M0“ zählt mit dem Stand davor",
        SPINDLE_WATCH,
        '    if block.has("m", 72.0):\n        return None, None\n',
        "",
    ),
    Mutation(
        "M0 fällt der Vorschau nicht auf",
        PROGRAM_TEXT,
        "m(?!0*(?:[7-9]|",
        "m(?!0*(?:[017-9]|",
    ),
    Mutation(
        "Auch gleich danach steht eine berechnete Drehzahl angeblich nicht fest",
        SPINDLE_WATCH,
        "            is_right_after = beginning == self._computed_in + 1\n",
        "            is_right_after = False\n",
    ),
    Mutation(
        "Nach „S#1 M72“ gilt die alte Drehzahl als die berechnete",
        SPINDLE_WATCH,
        '0 if block.has("m", 72.0, 98.0, 99.0) else line',
        "line",
    ),
    Mutation(
        "Welcher Satz als Nächstes kommt, erfährt die Spindelwache nicht",
        RECORDER,
        "state.speed, following=following)",
        "state.speed)",
    ),
    Mutation(
        "Nach einer berechneten Drehzahl fehlt die Marke in der Zeile danach",
        PROGRAM_TEXT,
        "        if self.brings_modes_back:\n            self._watch_computed_speeds()\n",
        "",
    ),
    Mutation(
        "Eine Drehzahl aus einer Funktion fällt der Vorschau nicht auf",
        PROGRAM_TEXT,
        'rb"|(?<![a-z])s(?:[.\\d]|" + _COMPUTED + rb"|[-+])"',
        'rb"|(?<![a-z])s[-+.\\d#\\[]"',
    ),
    Mutation(
        "Was eine Funktion gleich hinter dem Buchstaben ausrechnet, gilt als Zahl",
        PROGRAM_TEXT,
        '_COMPUTED: Final = rb"[-+]*(?:[\\[#]|" + _FUNCTION + rb"\\[)"',
        '_COMPUTED: Final = rb"[-+]*[\\[#]"',
    ),
    Mutation(
        "Nach der ersten Stelle mit stehender Spindel merkt sich die Vorschau keine weitere",
        SPINDLE_WATCH,
        "held.switches not in self._stood:",
        "not self.off_lines:",
    ),
    Mutation(
        "Jede Zeile mit stehender Spindel gilt als eigene Stelle",
        SPINDLE_WATCH,
        "                self._stood.add(held.switches)\n",
        "",
    ),
    Mutation(
        "Nach dem ersten Werkzeug mit alter Drehzahl bleibt jedes weitere unerwähnt",
        SPINDLE_WATCH,
        "        if (self._changes, speed.rpm) in self._carried:\n",
        "        if self._carried:\n",
    ),
    Mutation(
        "Der Dialog nennt nur die erste Stelle, an der ein Fräser steht",
        PROGRAM_CHECK,
        'f"Luft geht oder das Werkzeug keine Spindel braucht.{_also_from(others)}"',
        '"Luft geht oder das Werkzeug keine Spindel braucht."',
    ),
    Mutation(
        "Der Dialog nennt nur das erste Werkzeug mit alter Drehzahl",
        PROGRAM_CHECK,
        'f"oder M73 holt die alte zurück.{_also_from([other.line for other in others])}"',
        '"oder M73 holt die alte zurück."',
    ),
    Mutation(
        "Eine alte Drehrichtung steht nicht im Dialog",
        PROGRAM_CHECK,
        "    if preview.carried_direction_lines and preview.reverse_line is not None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Auch ohne ein einziges M4 fragt der Dialog nach der Drehrichtung",
        PROGRAM_CHECK,
        "    if preview.carried_direction_lines and preview.reverse_line is not None:\n",
        "    if preview.carried_direction_lines:\n",
    ),
    Mutation(
        "Der Dialog nennt nur die erste Stelle mit alter Drehrichtung",
        PROGRAM_CHECK,
        'f"bräche ein Fräser ab.{_also_from(lines)}"',
        '"bräche ein Fräser ab."',
    ),
    Mutation(
        "Hinter einem Relais fragt niemand nach der Drehrichtung",
        PROGRAM_CHECK,
        "    if preview.carried_direction_lines and",
        '    if situation.spindle.output != "on_off" and',
    ),
    Mutation(
        "Der Dialog sagt nicht, in welcher Zeile die Spindel ausging",
        PROGRAM_CHECK,
        "            if since is None\n",
        "            if True\n",
    ),
    Mutation(
        "Der Dialog sagt nicht, dass die Spindel vielleicht von Hand weiterläuft",
        PROGRAM_CHECK,
        "        if situation.spindle_is_on and preview.restores_spindle:\n",
        "        if False:\n",
    ),
    Mutation(
        "Der Dialog redet auch dann von Hand, wenn sie gar nicht läuft",
        PROGRAM_CHECK,
        "        if situation.spindle_is_on and preview.restores_spindle:\n",
        "        if preview.restores_spindle:\n",
    ),
    Mutation(
        "Der Dialog redet auch ohne M72 und M73 davon, dass etwas zurückkommt",
        PROGRAM_CHECK,
        "        if situation.spindle_is_on and preview.restores_spindle:\n",
        "        if situation.spindle_is_on:\n",
    ),
    Mutation(
        "Dass es noch mehr Stellen gibt, verschweigt der Dialog",
        PROGRAM_CHECK,
        '    last = "weiteren" if len(lines) > len(shown) else shown.pop()\n',
        "    last = shown.pop()\n",
    ),
    Mutation(
        "Nach einem getippten Werkzeugwechsel dreht M3 mit der Drehzahl des alten",
        OPERATIONS,
        "has_changed = self._tool_change.count != changes",
        "has_changed = False",
    ),
    Mutation(
        "Hinter einem Relais geht die Spindel nach „T5 M6 M3“ wieder aus",
        OPERATIONS,
        "is_new_tool=has_changed and not names_speed and self._resting_speed == 0.0",
        "is_new_tool=has_changed and not names_speed",
    ),
    Mutation(
        "Nach einem getippten Wechsel mit S gilt dieses S nicht",
        OPERATIONS,
        "is_new_tool=has_changed and not names_speed and self._resting_speed == 0.0",
        "is_new_tool=has_changed and self._resting_speed == 0.0",
    ),
    Mutation(
        "Nach einem getippten Wechsel steht die Spindel, aber M3 gilt weiter",
        OPERATIONS,
        '"M5 S0"',
        '"S0"',
    ),
    Mutation(
        "Nach jeder getippten Zeile ist die Drehzahl weg",
        OPERATIONS,
        "has_changed = self._tool_change.count != changes",
        "has_changed = True",
    ),
    Mutation(
        "Nach M61 dreht M3 das neue Werkzeug mit der Drehzahl des alten",
        OPERATIONS,
        "            has_changed = not readings.spindle_is_switched_on(self._driver.stat)\n",
        "",
    ),
    Mutation(
        "Wer bei laufender Spindel nur die Nummer berichtigt, schaltet sie aus",
        OPERATIONS,
        "has_changed = not readings.spindle_is_switched_on(self._driver.stat)",
        "has_changed = True",
    ),
    Mutation(
        "„M61 Q2 M3“ in einer Zeile dreht T2 so schnell wie T1",
        TYPED_LINE,
        'is_new = block.has("m", 6.0, 61.0)',
        'is_new = block.has("m", 6.0)',
    ),
    Mutation(
        "Ein getippter Aufruf darf ein Werkzeug mit M61 nennen",
        PROGRAM_TEXT,
        'block.has("m", 6.0, 61.0, None) for block in blocks',
        'block.has("m", 6.0, None) for block in blocks',
    ),
    Mutation(
        "Eine berechnete Drehzahl, die niemand erfährt, fällt nicht auf",
        SPINDLE_WATCH,
        "                self.lost_speed_line = self.lost_speed_line or self._computed_while\n",
        "",
    ),
    Mutation(
        "Auch ohne dass Zeit vergeht, fragt es nach der berechneten Drehzahl",
        SPINDLE_WATCH,
        "self._computed_while = line if _takes_time(block) else None",
        "self._computed_while = line",
    ),
    Mutation(
        "Die Drehzahl vom Start gilt als die berechnete",
        SPINDLE_WATCH,
        "is_new = rpm not in self._named and not (rpm == 0.0 and self._keeps_the_start)",
        "is_new = rpm not in self._named",
    ),
    Mutation(
        "Fährt der Satz mit der berechneten Drehzahl, zählt das nicht",
        SPINDLE_WATCH,
        'return block.has("xyzijk") or block.has("g", 4.0)',
        'return block.has("g", 4.0)',
    ),
    Mutation(
        "Wartet der Satz mit der berechneten Drehzahl, zählt das nicht",
        SPINDLE_WATCH,
        ' or block.has("m", 0.0, 1.0, 60.0, 66.0)\n',
        "\n",
    ),
    Mutation(
        "Dass sich eine berechnete Drehzahl nicht prüfen ließ, sagt der Startdialog nicht",
        PROGRAM_CHECK,
        "if preview.lost_speed_line is not None and spindle.has_speeds:",
        "if False:",
    ),
    Mutation(
        "Auch hinter einem Relais fragt es nach der berechneten Drehzahl",
        PROGRAM_CHECK,
        "if preview.lost_speed_line is not None and spindle.has_speeds:",
        "if preview.lost_speed_line is not None:",
    ),
    Mutation(
        "Schaltet ein getipptes Unterprogramm ohne S ein, wartet der nächste Vorschub ohne Ende",
        OPERATIONS,
        "        if not (is_new_tool if has_speed else is_on):\n",
        "        if not (is_new_tool and has_speed):\n",
    ),
    Mutation(
        "Dass die Spindel nach einem Unterprogramm wieder aus ist, sagt niemand",
        OPERATIONS,
        "            self._report_failure(_IS_OFF_AGAIN)\n",
        "            pass\n",
    ),
    Mutation(
        "Auch nach „T5 M6“ heißt es, die Spindel sei wieder aus",
        OPERATIONS,
        "        if is_on:\n            self._report_failure(_IS_OFF_AGAIN)\n",
        "        self._report_failure(_IS_OFF_AGAIN)\n",
    ),
    Mutation(
        "Die Nummer eines Satzes gilt als M3",
        READINGS,
        "{3, 4}.isdisjoint(stat.mcodes[1:])",
        "{3, 4}.isdisjoint(stat.mcodes)",
    ),
    Mutation(
        "Ein getippter Aufruf wechselt das Werkzeug, und niemand prüft die Drehzahl",
        TYPED_LINE,
        '(spindle.output != "on_off" or spindle.can_reverse) and changes_tools(called)',
        "False",
    ),
    Mutation(
        "Auch hinter einem Relais darf kein getippter Aufruf das Werkzeug wechseln",
        TYPED_LINE,
        '(spindle.output != "on_off" or spindle.can_reverse) and changes_tools(called)',
        "changes_tools(called)",
    ),
    Mutation(
        "Steht im geladenen Programm ein Wechsel, geht auch ein getippter nicht mehr",
        TYPED_LINE,
        "spindle.can_reverse) and changes_tools(called)",
        "spindle.can_reverse) and changes_tools(loaded)",
    ),
    Mutation(
        "Ein Umrichter ohne Drehrichtung wechselt in einem getippten Aufruf das Werkzeug",
        TYPED_LINE,
        '(spindle.output != "on_off" or spindle.can_reverse) and changes_tools(called)',
        "spindle.can_reverse and changes_tools(called)",
    ),
    Mutation(
        "Eine getippte Drehzahl unter der kleinsten nimmt LinuxCNC still anders",
        TYPED_LINE,
        "if not spindle.rpm_min <= abs(rpm) <= spindle.rpm_max:",
        "if not abs(rpm) <= spindle.rpm_max:",
    ),
    Mutation(
        "Eine getippte Drehzahl über der größten nimmt LinuxCNC still anders",
        TYPED_LINE,
        "if not spindle.rpm_min <= abs(rpm) <= spindle.rpm_max:",
        "if not spindle.rpm_min <= abs(rpm):",
    ),
    Mutation(
        "Was eine berechnete Drehzahl ergibt, prüft in MDI niemand",
        TYPED_LINE,
        "    if not spindle.has_speeds or rpm == 0.0:\n",
        "    if not spindle.has_speeds or not rpm:\n",
    ),
    Mutation(
        "Auch hinter einem Relais zählt, welche Drehzahl jemand eingibt",
        TYPED_LINE,
        "    if not spindle.has_speeds or rpm == 0.0:\n",
        "    if rpm == 0.0:\n",
    ),
    Mutation(
        "Ein M3 allein nimmt eine Drehzahl, die es an der Spindel nicht gibt",
        TYPED_LINE,
        '        if turns or block.has("s"):\n',
        '        if block.has("s"):\n',
    ),
    Mutation(
        "Neben M5 darf eine Drehzahl stehen, die es an der Spindel nicht gibt",
        TYPED_LINE,
        '        if turns or block.has("s"):\n',
        "        if wants_it:\n",
    ),
    Mutation(
        "Was ein gerufenes Unterprogramm für Drehzahlen nennt, prüft niemand",
        TYPED_LINE,
        "    if any(_obstacle_to_speed(speed, spindle) is not None for speed in "
        "speeds_in(called)):\n",
        "    if False:\n",
    ),
    Mutation(
        "Mit Leerzeichen oder Kommentar geschrieben, fällt eine Drehzahl nicht auf",
        PROGRAM_TEXT,
        '_lines_that_may_name(rb"s~[\\d.\\[#a-z]")',
        '_lines_that_may_name(rb"s[\\d.\\[#a-z]")',
    ),
    Mutation(
        "Eine berechnete Drehzahl im Unterprogramm fällt nicht auf",
        PROGRAM_TEXT,
        '_lines_that_may_name(rb"s~[\\d.\\[#a-z]")',
        '_lines_that_may_name(rb"s~[\\d.]")',
    ),
    Mutation(
        "Mit S12.000 dreht die Spindel zwölfmal in der Minute, und niemand fragt",
        PROGRAM_CHECK,
        "return 0.0 < abs(rpm) <= spindle.rpm_max / 400.0",
        "return False",
    ),
    Mutation(
        "Jede langsame Drehzahl gilt als eine mit vergessenen Tausendern",
        PROGRAM_CHECK,
        "return 0.0 < abs(rpm) <= spindle.rpm_max / 400.0",
        "return 0.0 < abs(rpm) <= spindle.rpm_max / 10.0",
    ),
    Mutation(
        "S30.000 gilt an einer Spindel bis 24000 als gewollt",
        PROGRAM_CHECK,
        "return 0.0 < abs(rpm) <= spindle.rpm_max / 400.0",
        "return 0.0 < abs(rpm) <= spindle.rpm_max / 1000.0",
    ),
    Mutation(
        "Zu S12.000 fragt der Startdialog zweimal",
        PROGRAM_CHECK,
        "slowest.rpm < spindle.rpm_min and not is_a_slip",
        "slowest.rpm < spindle.rpm_min",
    ),
    Mutation(
        "Hinter einem Relais mit zwei Drehrichtungen wechselt ein getippter Aufruf das Werkzeug",
        TYPED_LINE,
        '(spindle.output != "on_off" or spindle.can_reverse) and',
        'spindle.output != "on_off" and',
    ),
    Mutation(
        "Nach einem Tippfehler sagt niemand, dass die Spindel aus ist",
        OPERATIONS,
        "        if was_turning and self._driver.powered:\n",
        "        if False:\n",
    ),
    Mutation(
        "Nur nach einer Zeile in MDI steht da, dass die Spindel aus ist",
        OPERATIONS,
        "        if was_turning and self._driver.powered:\n",
        "        is_a_line = self._operation is not None and self._operation.name == "
        '"mdi.execute"\n        if was_turning and is_a_line and self._driver.powered:\n',
    ),
    Mutation(
        "Auch wenn die Spindel schon stand, soll sie eben ausgegangen sein",
        OPERATIONS,
        "self._run is None and readings.spindle_shall_turn(self._driver.stat)",
        "self._run is None",
    ),
    Mutation(
        "Geht die Maschine dabei aus, ist von der Spindel die Rede statt davon",
        OPERATIONS,
        "        if was_turning and self._driver.powered:\n",
        "        if was_turning:\n",
    ),
    Mutation(
        "Dass die Spindel aus ist, steht hinter dem Grund und passt nicht mehr in die Zeile",
        OPERATIONS,
        'f"Die Spindel ist dabei ausgegangen. {fault}"',
        'f"{fault} Die Spindel ist dabei ausgegangen."',
    ),
    Mutation(
        "Schaltet ein Unterprogramm mit M4 ohne S ein, wartet der nächste Vorschub ohne Ende",
        READINGS,
        "{3, 4}.isdisjoint",
        "{3}.isdisjoint",
    ),
    Mutation(
        "Ein Wechsel mit berechneter Nummer fällt im Unterprogramm nicht auf",
        PROGRAM_TEXT,
        'block.has("m", 6.0, 61.0, None) for block',
        'block.has("m", 6.0, 61.0) for block',
    ),
    Mutation(
        "Ein Wechsel mit Kommentar im Wort fällt im Unterprogramm nicht auf",
        PROGRAM_TEXT,
        '_lines_that_may_name(rb"m~(?:61?(?!\\d)|[\\[#a-z])")',
        're.compile(rb"^.*m0*(?:61?(?!\\d)|\\[).*$", re.I | re.M)',
    ),
    Mutation(
        "Nach G40 rechnet die Vorschau weiter mit der alten Spindel",
        RECORDER,
        "            self._spindle.catch_up()\n",
        "            pass\n",
    ),
    Mutation(
        "G96 bemerkt die Vorschau nicht",
        RECORDER,
        "        if _SURFACE_SPEED in state.gcodes[1:] and self._surface_speed_line is None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Zeile 960 gilt als G96",
        RECORDER,
        "_SURFACE_SPEED in state.gcodes[1:]",
        "_SURFACE_SPEED in state.gcodes",
    ),
    Mutation(
        "Schneidet ein Programm vor dem ersten M3, fragt niemand",
        PROGRAM_CHECK,
        "    if preview.spindle_off_from_start_line is not None and not situation.spindle_is_on:\n",
        "    if False:\n",
    ),
    Mutation(
        "Auch bei laufender Spindel fragt der Startdialog danach",
        PROGRAM_CHECK,
        "    if preview.spindle_off_from_start_line is not None and not situation.spindle_is_on:\n",
        "    if preview.spindle_off_from_start_line is not None:\n",
    ),
    Mutation(
        "Fehlt nach einem Werkzeugwechsel das M3, fragt niemand",
        PROGRAM_CHECK,
        "    if preview.spindle_off_lines:\n",
        "    if False:\n",
    ),
    Mutation(
        "G96 darf laufen",
        PROGRAM_CHECK,
        "    if preview.surface_speed_line is not None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Ob die Spindel schon läuft, erfährt die Startprüfung nicht",
        PROGRAM_RUNNER,
        "                    spindle_is_on=basis.spindle_is_on,\n",
        "",
    ),
    Mutation(
        "Die Startprüfung hält die Spindel immer für aus",
        SIMULATOR,
        'spindle_is_on=spindle["direction"] != "stopped",',
        "spindle_is_on=False,",
    ),
    Mutation(
        "Die Startprüfung hält die Spindel immer für an",
        SIMULATOR,
        'spindle_is_on=spindle["direction"] != "stopped",',
        "spindle_is_on=True,",
    ),
    Mutation(
        "In MDI geht ein berechneter Befehl durch",
        TYPED_LINE,
        '    if block is not None and block.has("gm", None):\n',
        "    if False:\n",
    ),
    Mutation(
        "In MDI geht G96 durch",
        TYPED_LINE,
        "        if use.surface_speed_line is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "M[53] P0 in einem Programm ohne Vorschau fällt nicht auf",
        PROGRAM_TEXT,
        'block.has("m", 53.0, None) and',
        'block.has("m", 53.0) and',
    ),
    Mutation(
        "Ein Kommentar mitten in M53 versteckt es",
        PROGRAM_TEXT,
        "lambda _: gap, word)",
        'lambda _: b"", word)',
    ),
    Mutation(
        "Ein Pluszeichen versteckt M53",
        PROGRAM_TEXT,
        'rb"(?:[ \\t0+-]|',
        'rb"(?:[ \\t0]|',
    ),
    Mutation(
        "Eine Funktion versteckt M53",
        PROGRAM_TEXT,
        'rb"m~(?:53|[\\[#a-z])"',
        'rb"m~(?:53|[\\[#])"',
    ),
    Mutation(
        "Ein Pluszeichen versteckt jeden anderen Befehl",
        PROGRAM_TEXT,
        '    return _PLUS.sub(rb"\\1", line) if b"+" in line else line\n',
        "    return line\n",
    ),
    Mutation(
        "M19 fällt im Text nicht auf",
        PROGRAM_TEXT,
        '        if block.has("m", 19.0):\n',
        "        if False:\n",
    ),
    Mutation(
        "M19 bemerkt die Vorschau nicht",
        RECORDER,
        '        if block.has("m", 19.0) and self._orient_line is None:\n',
        "        if False:\n",
    ),
    Mutation(
        "G96 in einem Programm ohne Vorschau fällt nicht auf",
        PROGRAM_TEXT,
        '        if block.has("g", 96.0):\n',
        "        if False:\n",
    ),
    Mutation(
        "Statt der Drehzahl meldet der Maschinenprozess den Vorschub",
        READINGS,
        "float(stat.settings[2])",
        "float(stat.settings[1])",
    ),
    Mutation(
        "Vor dem Weg hinter dem Referenzschalter warnt niemand",
        PROFILE_CHECK,
        "    if way <= HARMLESS_OVERRUN_MM:\n",
        "    if True:\n",
    ),
    Mutation(
        "Der Weg hinter dem Referenzschalter ist zu kurz gerechnet",
        PROFILE_CHECK,
        "speed**2 / (2.0 * braking)",
        "speed**2 / (4.0 * braking)",
    ),
    Mutation(
        "Der Rat für eine langsamere Suche genügt nicht",
        PROFILE_CHECK,
        "{math.floor(slower * 6.0) * 10} mm/min",
        "{math.ceil(slower * 6.0) * 10} mm/min",
    ),
    Mutation(
        "Ohne Störungsmeldung der Spindel warnt niemand, wenn sie ihre Drehzahl meldet",
        PROFILE_CHECK,
        "    elif spindle.fault is None:\n",
        "    elif False:\n",
    ),
    Mutation(
        "An der Klemme für die Drehzahl darf auch die Kühlung hängen",
        PROFILE_CHECK,
        '    if spindle.output == "analog" and voltage is not None:\n',
        "    if False:\n",
    ),
    Mutation(
        "Ein altes Simulatorprofil mit träger Achse lädt nicht mehr",
        PROFILE,
        "min(max(value, least), most)",
        "min(value, most)",
    ),
    Mutation(
        "Ein altes Simulatorprofil mit rasender Achse lädt nicht mehr",
        PROFILE,
        "min(max(value, least), most)",
        "max(value, least)",
    ),
    Mutation(
        "Die Karte darf im Internet stehen",
        PROFILE_CHECK,
        "    if not is_card_address(profile.controller_ip):\n",
        "    if False:\n",
    ),
    Mutation(
        "Der Service fragt auch im Internet nach einer Karte",
        PROFILE_MANAGER,
        "        if board not in CARDS or not is_card_address(address):\n",
        "        if board not in CARDS or not address:\n",
    ),
    Mutation(
        "Statt der eigenen Netze gilt jede Adresse von 172 an",
        CARDS,
        '"172.16.0.0/12"',
        '"172.0.0.0/8"',
    ),
    Mutation(
        "Die Pinliste der Karte verdrängt den Grund des Fehlstarts",
        CONTROL,
        "            if says_nothing(text):\n",
        "            if False:\n",
    ),
    Mutation(
        "Die Zeile, an der der Start scheiterte, fehlt",
        CONTROL,
        "        if failed_at is None or failed_at in lines:\n",
        "        if True:\n",
    ),
    Mutation(
        "Warum die Karte nicht startet, sagt niemand",
        CONTROL,
        '        if cause and during == "start" and (',
        "        if False and (",
    ),
    Mutation(
        "Fehlende 24 V sehen aus wie eine falsche Firmware",
        LINUXCNC_MESSAGES,
        "    if part in _BEHIND_THE_SERIAL_LINE:\n",
        "    if False:\n",
    ),
    Mutation(
        "Eine andere Karte als im Profil fällt nicht auf",
        LINUXCNC_MESSAGES,
        "    if found(_UNKNOWN_CARD) and (name := found(_DISCOVERED)):\n",
        "    if False and (name := found(_DISCOVERED)):\n",
    ),
    Mutation(
        "Ein früheres Profil lässt sich überschreiben",
        PROFILE_MANAGER,
        "        if is_new and name in self._names():\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein neuer Entwurf gilt nach einem Stromausfall als altes Profil",
        PROFILE_MANAGER,
        '            self._write_state(active=state["active"], drafts={*state["drafts"], name})\n'
        "        self._write_text(name, text)\n",
        "            self._write_text(name, text)\n"
        '            self._write_state(active=state["active"], drafts={*state["drafts"], name})\n'
        "        self._write_text(name, text)\n",
    ),
    Mutation(
        "Ein Tippfehler in den eigenen HAL-Zeilen heißt „Firmware“",
        LINUXCNC_MESSAGES,
        "    if own is not None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Eine Warnung zu den eigenen HAL-Zeilen gilt als Fehler",
        LINUXCNC_MESSAGES,
        "(?!Warning)",
        "",
    ),
    Mutation(
        "Zu den eigenen HAL-Zeilen nennt LinuxCNC die falsche Datei",
        CONFIGURATION,
        "        files[directory / CUSTOM_HAL_FILE.name] = list(custom_hal)\n",
        "        files[generated.hal_path] = [*hal, *custom_hal]\n",
    ),
    Mutation(
        "Die eigenen HAL-Zeilen lädt niemand",
        CONFIGURATION,
        "[path.name for path in files]",
        "[generated.hal_path.name]",
    ),
    Mutation(
        "Neben einem offenen halrun startet die Steuerung trotzdem",
        STARTER,
        "        if hal_is_open():\n",
        "        if False:\n",
    ),
    Mutation(
        "Das eigene Aufräumen gilt als offenes halrun",
        SUPERVISION,
        'any(arguments and "-U" not in arguments for arguments in running)',
        "any(arguments for arguments in running)",
    ),
    Mutation(
        "Ein beendetes halrun sperrt die Steuerung",
        SUPERVISION,
        'any(arguments and "-U" not in arguments for arguments in running)',
        'any("-U" not in arguments for arguments in running)',
    ),
    Mutation(
        "Worauf eine frühere Fahrt gewartet hat, bricht die nächste ab",
        DRIVER,
        '    "Was waiting for atspeed on motion id",\n',
        "",
    ),
    Mutation(
        "Ebenso beim Warten auf eine Umdrehung der Spindel",
        DRIVER,
        '    "Was waiting for index on motion id",\n',
        "",
    ),
    Mutation(
        "Ein Taster darf so schnell suchen, dass er bricht",
        PROFILE_CHECK,
        "    if way > feeler.overtravel_mm:\n",
        "    if False:\n",
    ),
    Mutation(
        "Der Bremsweg nach einer Berührung ist nur halb so lang gerechnet",
        PROFILE,
        "return speed**2 / accel_mm_s2 + speed",
        "return speed**2 / (2 * accel_mm_s2) + speed",
    ),
    Mutation(
        "Wie spät das Signal kommt, zählt beim Bremsweg nicht",
        PROFILE,
        " + speed * _SIGNAL_TAKES_SECONDS\n",
        "\n",
    ),
    Mutation(
        "Gerechnet wird mit der schnellsten statt der langsamsten Achse",
        PROFILE_CHECK,
        "slowest = min(axis.max_accel_mm_s2 for axis in axes)",
        "slowest = max(axis.max_accel_mm_s2 for axis in axes)",
    ),
    Mutation(
        "Die genaue Suche darf schneller sein als die erste",
        PROFILE_CHECK,
        "    if feeler.fine_feed_mm_min > feeler.fast_feed_mm_min:\n",
        "    if False:\n",
    ),
    Mutation(
        "Der Messtaster darf außerhalb des Verfahrwegs stehen",
        PROFILE_CHECK,
        '    for name, value in (("x", toolsetter.x_mm), ("y", toolsetter.y_mm)):\n',
        "    for name, value in ():\n",
    ),
    Mutation(
        "Der Taster darf mit einem Endschalter an einem Eingang hängen",
        PROFILE_CHECK,
        "kinds == _FEELERS:\n",
        "kinds & _FEELERS:\n",
    ),
    Mutation(
        "Ein Taster als Schließer warnt nicht",
        PROFILE_CHECK,
        "            if use.kind in _FEELERS and not use.signal.is_normally_closed:\n",
        "            if False:\n",
    ),
    Mutation(
        "Ein altes Simulatorprofil mit Taster lädt nicht mehr",
        PROFILE,
        "    if not is_simulated or not isinstance(probe, dict)",
        "    if True or not isinstance(probe, dict)",
    ),
    Mutation(
        "Auch an einer Karte rät der Service die Werte des Tasters",
        PROFILE,
        "    if not is_simulated or not isinstance(probe, dict)",
        "    if not isinstance(probe, dict)",
    ),
    Mutation(
        "Ein breites Werkzeug steht neben dem Messtaster am Ende des Verfahrwegs",
        PROFILE,
        'away = -radius_mm if self.tooth_direction == "plus" else radius_mm',
        'away = radius_mm if self.tooth_direction == "plus" else -radius_mm',
    ),
    Mutation(
        "Mit dem Taster darin dreht die Spindel",
        PROBE_SIGNAL,
        "return [SPINDLE_CONDITION] if self._probe is not None else []",
        "return []",
    ),
    Mutation(
        "Ein ausgesteckter Taster macht jede Messung am Messtaster unmöglich",
        PROBE_SIGNAL,
        "self._is_told_apart = probe is not None and probe != toolsetter",
        "self._is_told_apart = False",
    ),
    Mutation(
        "Das Prellen des Tasters kommt bei LinuxCNC an",
        PROBE_SIGNAL,
        "RELEASED_AFTER_SECONDS: Final = 0.05",
        "RELEASED_AFTER_SECONDS: Final = 0.0",
    ),
    Mutation(
        "Eine Berührung kommt 50 ms zu spät an",
        PROBE_SIGNAL,
        'f"setp {touch}.on-delay 0",',
        'f"setp {touch}.on-delay 0.05",',
    ),
    Mutation(
        "Eine Berührung beim Joggen hält die Achse nicht an",
        PROBE_SIGNAL,
        'f"net {touched} {touched}.out => xorian-jog-stop.in-{number + 1:02d}",',
        'f"net {touched} {touched}.out",',
    ),
    Mutation(
        "Solange der Taster etwas berührt, joggt niemand mehr weg",
        PROBE_SIGNAL,
        'f"net {touched} {touched}.out => xorian-jog-stop.in-{number + 1:02d}",',
        'f"net {touch} => xorian-jog-stop.in-{number + 1:02d}",',
    ),
    Mutation(
        "Beim Joggen bremst LinuxCNC selbst, ohne Rampe",
        CONFIGURATION,
        '"NO_PROBE_JOG_ERROR = 1",',
        '"NO_PROBE_JOG_ERROR = 0",',
    ),
    Mutation(
        "Hängt etwas zwischen Kette und Bremse, bremst die Freigabekette keinen Jog",
        RELEASE_CHAIN,
        "{' '.join([*BRAKE_PINS[:-1], jog_stop])}",
        "{' '.join(BRAKE_PINS[:-1])}",
    ),
    Mutation(
        "Dem Echtzeitteil sagt niemand, dass der Taster steckt",
        PINS,
        'self._component["probe-is-in"] = is_in',
        'self._component["probe-is-in"] = False',
    ),
    Mutation(
        "Dem Echtzeitteil sagt niemand, dass der Taster stecken kann",
        PINS,
        'self._component["probe-may-be-in"] = may_be_in',
        'self._component["probe-may-be-in"] = is_in',
    ),
    Mutation(
        "Der Maschinenprozess erfährt nicht, was vor dem Neustart steckte",
        CONFIGURATION,
        '        *(f"LAST_TOOL = {number}" for number in last_tools),\n',
        "",
    ),
    Mutation(
        "Der Service sagt dem Generator nicht, was vor dem Neustart steckte",
        SIMULATOR,
        "            notes.maybe_in(probe, is_real=self._profile.has_card),\n",
        "            (),\n",
    ),
    Mutation(
        "Mit dem Taster in der Spindel ist das Joggen nicht begrenzt",
        CONFIGURATION,
        'f"PROBE_JOG = {fastest}",',
        '"PROBE_JOG = 100000",',
    ),
    Mutation(
        "Mit dem Taster joggt die Achse so schnell wie ohne",
        OPERATIONS,
        "return min(wanted_mm_min, self._probing.jog_limit_mm_min) / 60.0",
        "return wanted_mm_min / 60.0",
    ),
    Mutation(
        "Mit ausgelöstem Taster joggt die Achse schnell weiter",
        PROBING,
        '        is_sure = "probe" in self.proven and not self._is_tripped\n',
        '        is_sure, touches = "probe" in self.proven, False\n',
    ),
    Mutation(
        "Kann der Taster nur stecken, joggt die Achse so schnell wie ohne",
        PROBING,
        "        if not self.may_hold_the_probe:\n"
        "            return _JOGS_SLOWLY_MM_MIN if touches else math.inf\n",
        "        if not self.holds_the_probe:\n"
        "            return _JOGS_SLOWLY_MM_MIN if touches else math.inf\n",
    ),
    Mutation(
        "Ein Programm wartet ohne ein Wort auf die Spindel, weil der Taster steckt",
        OPERATIONS,
        "        if shall_turn and is_in and not self._probe_would_turn:\n",
        "        if False:\n",
    ),
    Mutation(
        "Nach einem abgebrochenen Wechsel auf den Taster dreht die Spindel",
        TOOL_DATA,
        "wanted = () if aborted is None else aborted.wanted\n    return tool",
        "wanted = ()\n    return tool",
    ),
    Mutation(
        "Nach einem Neustart dreht die Spindel mit dem Taster",
        TOOL_DATA,
        "tool in {in_spindle, *last_tools, *wanted}",
        "tool in {in_spindle, *wanted}",
    ),
    Mutation(
        "Angetastet wird auch, wenn niemand weiß, was in der Spindel steckt",
        OPERATIONS,
        "        if not self._tool_change.is_told or self._tool_change.aborted is not None:\n"
        "            # SAFETY: Every contact",
        "        if False:\n            # SAFETY: Every contact",
    ),
    Mutation(
        "Angetastet wird auch mit einem Fräser",
        PROBING,
        '        if name == "probe" and not self.holds_the_probe:\n',
        "        if False:\n",
    ),
    Mutation(
        "Der Taster fährt auf den Messtaster",
        PROBING,
        '        if name == "toolsetter" and self.holds_the_probe:\n',
        "        if False:\n",
    ),
    Mutation(
        "Angetastet wird bei laufender Spindel",
        PROBING,
        "        if readings.spindle_is_switched_on(self._driver.stat):\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein ausgelöster Taster beginnt zu suchen",
        PROBING,
        "        if inputs[name]:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein ausgesteckter Taster beginnt zu suchen",
        PROBING,
        "        if name not in self.proven:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein Taster, der immer ausgelöst war, gilt als geprüft",
        PROBING,
        "                self._has_shown[name] = False\n",
        "                self._has_shown[name] = True\n",
    ),
    Mutation(
        "Nach dem Wiedereinsetzen des Tasters prüft niemand sein Kabel",
        PROBING,
        'is_away = name == "probe" and not self.holds_the_probe',
        "is_away = False",
    ),
    Mutation(
        "Nach dem Einschalten prüft niemand das Kabel des Tasters",
        PROBING,
        "            if is_away or not self._driver.powered:\n",
        "            if is_away:\n",
    ),
    Mutation(
        "Löst der andere Taster aus, misst der eine trotzdem",
        PROBING,
        "        if self._is_tripped:\n            other = ",
        "        if False:\n            other = ",
    ),
    Mutation(
        "Es zählt die erste, schnelle Berührung",
        PROBING,
        "self._cycle.contacts.append(Contact(axis, sign, second))\n        return second[index]",
        "self._cycle.contacts.append(Contact(axis, sign, first))\n        return first[index]",
    ),
    Mutation(
        "Die zweite Suche ist so schnell wie die erste",
        PROBING,
        "second = yield from self._search(axis, further, motion.fine_mm_min)",
        "second = yield from self._search(axis, further, motion.fast_mm_min)",
    ),
    Mutation(
        "Zwei Berührungen an verschiedenen Stellen zählen als eine",
        PROBING,
        "_AGREE_WITHIN_MM: Final = 0.3",
        "_AGREE_WITHIN_MM: Final = 30.0",
    ),
    Mutation(
        "Der Taster hebt nach der Messung nicht ab",
        PROBING,
        "        yield from self._back_off(axis, second[index] - sign * motion.retract_mm, "
        "begins_at)\n",
        "",
    ),
    Mutation(
        "In einer engen Nut hebt der Taster in die andere Wand ab",
        PROBING,
        "yield from self._traverse({axis: min(wanted, begins_at, key=lambda to: abs(to - here))})",
        "yield from self._traverse({axis: wanted})",
    ),
    Mutation(
        "Ein klemmender Taster fällt nach dem Abheben nicht auf",
        PROBING,
        "        yield from self._driver.wait_at_most(lambda: not self._is_tripped, "
        "_FREE_WITHIN_SECONDS)\n"
        "        if self._is_tripped:\n",
        "        if False:\n",
    ),
    Mutation(
        "Der Taster fährt über das Ende des Verfahrwegs hinaus",
        PROBING,
        "return max(lowest, min(place, self._end_of(axis, 1) - _INSIDE_THE_LIMIT_MM))",
        "return place",
    ),
    Mutation(
        "Auf dem Weg um die Ecke zählt eine Berührung nicht",
        PROBING,
        "        if obstacle is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Um die Ecke fährt der Taster ohne Rücksicht auf seine Kugel",
        PROBING,
        "beside = y - y_sign * (distance + radius + motion.retract_mm)",
        "beside = y - y_sign * distance",
    ),
    Mutation(
        "An der Außenecke misst er die Kante in Y neben dem Teil",
        PROBING,
        "edge + x_sign * (radius + distance)",
        "edge - x_sign * (radius + distance)",
    ),
    Mutation(
        "An der Außenecke sucht er weiter, als die Kante liegen kann",
        PROBING,
        'yield from self._touch("y", y_sign, motion, until=y)',
        'yield from self._touch("y", y_sign, motion)',
    ),
    Mutation(
        "Beim Suchen gilt der Regler für den Vorschub",
        PROBING,
        '        yield from self._enter("M50 P0")\n',
        "",
    ),
    Mutation(
        "Zum Messtaster fährt Z nicht zuerst ganz nach oben",
        PROBING,
        '        yield from self._traverse({"z": 0.0})\n        yield from self._approach(',
        "        yield from self._approach(",
    ),
    Mutation(
        "Nach dem Messen der Länge bleibt Z unten",
        PROBING,
        "        yield from self._with_fixed_feed(self._over_and_down(params, motion))\n"
        '        yield from self._traverse({"z": 0.0})\n',
        "        yield from self._with_fixed_feed(self._over_and_down(params, motion))\n",
    ),
    Mutation(
        "Ohne Werkzeug drückt die Spannmutter den Messtaster zusammen",
        PROBING,
        'yield from self._touch("z", -1, motion, until=params["lowest_mm"])',
        'yield from self._touch("z", -1, motion)',
    ),
    Mutation(
        "Findet die Suche nichts, zählt ihr Ende als Berührung",
        PROBING,
        "        if not stat.probe_tripped:\n            return None\n",
        "",
    ),
    Mutation(
        "Eine Berührung neben dem Weg zählt",
        PROBING,
        "        if not low - _ON_THE_WAY_WITHIN_MM <= contact[index] <= high + "
        "_ON_THE_WAY_WITHIN_MM:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ist der Taster schon ausgelöst, zählt die Stelle, an der die Achse steht",
        PROBING,
        "        if self._is_tripped:\n            # SAFETY: LinuxCNC would report",
        "        if False:\n            # SAFETY: LinuxCNC would report",
    ),
    Mutation(
        "Bei gedrehtem Nullpunkt sucht der Taster schräg",
        PROBING,
        'words = " ".join(f"{name}{value:.9f}" for name, value in zip("XYZ", place, strict=True))',
        'words = f"{axis.upper()}{place[index]:.9f}"',
    ),
    Mutation(
        "Nach dem Antasten gelten nicht mehr die Befehle des Bedieners",
        OPERATIONS,
        "        self._typed_modes = modes_of(self._driver.stat)\n"
        "        self._to_restore, self._aligned = self._offsets, False\n"
        "        yield from self._enter(PROGRAM_START_CODES)\n"
        "        yield from self._probing",
        "        yield from self._enter(PROGRAM_START_CODES)\n        yield from self._probing",
    ),
    Mutation(
        "Das Angetastete liegt um eine alte Verschiebung daneben",
        OPERATIONS,
        "        if shifted:\n            # SAFETY: As in zeroing",
        "        if False:\n            # SAFETY: As in zeroing",
    ),
    Mutation(
        "Ein gedrehtes System nimmt eine angetastete Stelle an",
        OPERATIONS,
        "        if self._offsets.rotation_deg:\n"
        "            raise OperationError(\n"
        '                f"{wcs.upper()} ist gedreht. Angetastete',
        "        if False:\n"
        "            raise OperationError(\n"
        '                f"{wcs.upper()} ist gedreht. Angetastete',
    ),
    Mutation(
        "Übernommen wird in dem System, das gerade gilt",
        OPERATIONS,
        "        if self._offsets.wcs != wcs:\n"
        "            yield from self._select_wcs(wcs)\n"
        "        if self._offsets.rotation_deg:\n"
        "            raise OperationError(\n"
        '                f"{wcs.upper()} ist gedreht. Angetastete',
        "        if self._offsets.rotation_deg:\n"
        "            raise OperationError(\n"
        '                f"{wcs.upper()} ist gedreht. Angetastete',
    ),
    Mutation(
        "Die Kante liegt um den Durchmesser der Kugel daneben",
        PROBE_CYCLES,
        "return contact.place - offset + contact.sign * tool.diameter_mm / 2.0",
        "return contact.place - offset - contact.sign * tool.diameter_mm / 2.0",
    ),
    Mutation(
        "Der seitliche Versatz des Tasters zählt nicht",
        PROBE_CYCLES,
        "return contact.place - offset + contact.sign",
        "return contact.place + contact.sign",
    ),
    Mutation(
        "Die Oberfläche liegt um den Radius der Kugel zu tief",
        PROBE_CYCLES,
        'Measured({"z": round(contacts[0].at[2] - tool.length_mm, _ACCURATE_TO_DIGITS)})',
        'Measured({"z": round(contacts[0].at[2] - tool.length_mm - tool.diameter_mm / 2.0, '
        "_ACCURATE_TO_DIGITS)})",
    ),
    Mutation(
        "Die Oberfläche kommt ohne die Länge des Tasters heraus",
        PROBE_CYCLES,
        "round(contacts[0].at[2] - tool.length_mm, _ACCURATE_TO_DIGITS)",
        "round(contacts[0].at[2], _ACCURATE_TO_DIGITS)",
    ),
    Mutation(
        "Die gemessene Länge hat das falsche Vorzeichen",
        PROBE_CYCLES,
        "round(contacts[0].at[2] - order.reference.height_mm, _ACCURATE_TO_DIGITS)",
        "round(order.reference.height_mm - contacts[0].at[2], _ACCURATE_TO_DIGITS)",
    ),
    Mutation(
        "Eine unmögliche Länge zählt als gemessen",
        PROBE_CYCLES,
        "        if not 0.0 < length_mm <= _LONGEST_TOOL_MM:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein schief liegender Ring fällt nicht auf",
        PROBE_CYCLES,
        "    if abs(in_x - in_y) > _ROUND_WITHIN_MM:\n",
        "    if False:\n",
    ),
    Mutation(
        "Ein falscher Durchmesser des Rings fällt nicht auf",
        PROBE_CYCLES,
        "    if abs(diameter - order.tool.diameter_mm) > _TIP_DIFFERS_AT_MOST_MM:\n",
        "    if False:\n",
    ),
    Mutation(
        "Beim Kalibrieren zählt eine Sehne statt des Durchmessers",
        PROBE_CYCLES,
        "y_upper, y_lower, x_upper, x_lower = (contact.place for contact in contacts[2:])",
        "x_upper, x_lower, y_upper, y_lower = (contact.place for contact in contacts[:4])",
    ),
    Mutation(
        "Ein Ergebnis gilt für immer",
        PROBE_CYCLES,
        "        if machine is None or self._clock() >= result.ends_at:\n",
        "        if machine is None:\n",
    ),
    Mutation(
        "Ein Ergebnis gilt auch nach dem Verlust der Referenz",
        PROBE_CYCLES,
        "        if not all(homed[axis] for axis in AXES) or now is None",
        "        if now is None",
    ),
    Mutation(
        "Ein Ergebnis gilt auch mit einem anderen Werkzeug",
        PROBE_CYCLES,
        "now is None or number != tool.number:\n",
        "now is None:\n",
    ),
    Mutation(
        "Ein Ergebnis gilt auch, wenn jemand die Maße des Tasters geändert hat",
        PROBE_CYCLES,
        "        if now.differs_from(tool):\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein Ergebnis gilt auch, nachdem jemand einen Nullpunkt gesetzt hat",
        PROBE_CYCLES,
        "return not zero.changed_from(result.zero) - {SYSTEM}",
        "return True",
    ),
    Mutation(
        "Wer nur ein anderes System wählt, verliert das Ergebnis",
        PROBE_CYCLES,
        "return not zero.changed_from(result.zero) - {SYSTEM}",
        "return not zero.changed_from(result.zero)",
    ),
    Mutation(
        "Eine alte Kennung übernimmt das neue Ergebnis",
        PROBE_CYCLES,
        "            or result.id != result_id\n",
        "",
    ),
    Mutation(
        "Nach dem nächsten Ablauf gilt das alte Ergebnis noch",
        PROBE_CYCLES,
        "        self._order, self._result = order, None\n",
        "        self._order = order\n",
    ),
    Mutation(
        "Angetastet wird mit einem Fräser, der unter der Nummer des Tasters steht",
        PROBE_CYCLES,
        "        if tool is None or not is_a_probe or tool.diameter_mm <= 0:\n",
        "        if tool is None or tool.diameter_mm <= 0:\n",
    ),
    Mutation(
        "Ein Taster ohne Länge misst Oberflächen",
        PROBE_CYCLES,
        '        if kind == "surface" and tool.length_mm <= 0:\n',
        "        if False:\n",
    ),
    Mutation(
        "Ein Planfräser wird in der hohlen Mitte gemessen",
        PROBE_CYCLES,
        "        if tool.diameter_mm > setter.plate_diameter_mm:\n",
        "        if False:\n",
    ),
    Mutation(
        "Der Messtaster wird mit einem Werkzeug ohne Länge eingerichtet",
        PROBE_CYCLES,
        "        elif tool.length_mm <= 0:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Ohne Werkzeug sucht Z bis auf den Messtaster hinunter",
        PROBE_CYCLES,
        "lowest = reference.height_mm + _STAYS_ABOVE_MM",
        "lowest = reference.height_mm - 50.0",
    ),
    Mutation(
        "Gemessen wird ein anderes Werkzeug, als der Bediener glaubt",
        PROBE_CYCLES,
        "        if named is not None and named != number:\n",
        "        if False:\n",
    ),
    Mutation(
        "Steht der Messtaster woanders, gilt seine alte Höhe weiter",
        PROBE_CYCLES,
        "        if reference.at_mm != (setter.x_mm, setter.y_mm):\n            raise",
        "        if False:\n            raise",
    ),
    Mutation(
        "Mit berichtigter Länge gilt die Höhe des Messtasters weiter",
        PROBE_CYCLES,
        "        why = reference.why_outdated(basis.tools)\n"
        "        if why is not None:\n"
        '            raise _not_available(f"{why} Bitte den Messtaster neu einrichten.")\n',
        "",
    ),
    Mutation(
        "Die Oberfläche hält einen versetzten Messtaster für eingerichtet",
        PROBE_CYCLES,
        "            if reference is not None and reference.at_mm != (setter.x_mm, setter.y_mm):\n",
        "            if False:\n",
    ),
    Mutation(
        "Eine Außenspindel, die noch ausläuft, reißt den Taster ab",
        COMMANDS,
        '            if spindle is None or spindle["at_rest"] is False:\n'
        '                text = "Die Spindel steht noch nicht.',
        '            if False:\n                text = "Die Spindel steht noch nicht.',
    ),
    Mutation(
        "Die Zahl beim Übernehmen hat das falsche Vorzeichen",
        COMMANDS,
        "zero = {axis: at - positions.get(axis, 0.0) for axis, at in spot.items()}",
        "zero = {axis: at + positions.get(axis, 0.0) for axis, at in spot.items()}",
    ),
    Mutation(
        "Der Service nimmt eine angetastete Stelle auch in einem gedrehten System an",
        COMMANDS,
        "        if now.offsets(system).rotation_deg:\n"
        '            text = f"{wcs.upper()} ist gedreht. Angetastete',
        '        if False:\n            text = f"{wcs.upper()} ist gedreht. Angetastete',
    ),
    Mutation(
        "Eine Zahl für eine Achse, die niemand angetastet hat, fällt nicht auf",
        COMMANDS,
        "        if not positions.keys() <= spot.keys():\n",
        "        if False:\n",
    ),
    Mutation(
        "Nach dem Übernehmen weiß der Service nicht, dass dort ein Teil steht",
        COMMANDS,
        "            if setting.applies is not None:\n",
        "            if False:\n",
    ),
    Mutation(
        "Referenziert Z von Hand neu, gilt die alte Höhe des Messtasters weiter",
        COMMANDS,
        "self._control.notes.change(length_reference=None, toolsetter_reference=None)",
        "self._control.notes.change(length_reference=None)",
    ),
    Mutation(
        "Mit anderen Achswerten gilt die alte Höhe des Messtasters weiter",
        PARAMETERS,
        '    "toolsetter_reference": None,\n',
        "",
    ),
    Mutation(
        "In MDI schaltet jemand die Spindel mit dem Taster darin ein",
        TYPED_LINE,
        "        if turns and (puts_it_in if is_new else holds_the_probe):\n",
        "        if False:\n",
    ),
    Mutation(
        "„T99 M6 M3“ in MDI dreht den Taster",
        TYPED_LINE,
        "(puts_it_in if is_new else holds_the_probe)",
        "(not is_new and holds_the_probe)",
    ),
    Mutation(
        "Ein Programm, das den Taster dreht, darf starten",
        PROGRAM_CHECK,
        "        *((tool, True) for tool in preview.turning_tools),\n",
        "",
    ),
    Mutation(
        "Ein Programm darf starten, obwohl vielleicht noch der Taster steckt",
        PROGRAM_CHECK,
        "        elif tool.number == situation.in_spindle and situation.may_hold_the_probe:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Die Startprüfung erfährt nicht, welches Werkzeug der Taster ist",
        PROGRAM_RUNNER,
        "                    probe_tool=probe,\n",
        "                    probe_tool=None,\n",
    ),
    Mutation(
        "Die Vorschau meldet nicht, womit sich die Spindel dreht",
        RECORDER,
        "        self._turning.setdefault(number, UsedTool(number, self.line))\n",
        "",
    ),
    Mutation(
        "Dreht die Spindel erst nach dem Wechsel in derselben Zeile, zählt das alte Werkzeug",
        RECORDER,
        '            if not block.has("m", 6.0):\n                self._note_turning()\n',
        "            self._note_turning()\n",
    ),
    Mutation(
        "Wer Angetastetes zurücknimmt, dessen Teil steht für den Service noch auf dem Tisch",
        PROGRAM_RUNNER,
        'by_hand = change.cause.kind in {"button", "probe"}',
        'by_hand = change.cause.kind == "button"',
    ),
    Mutation(
        "Wie hoch das angetastete Teil ist, merkt sich niemand",
        PROGRAM_RUNNER,
        '                is_top=axis == "z",\n                is_edge=axis != "z",\n',
        '                is_top=False,\n                is_edge=axis != "z",\n',
    ),
    Mutation(
        "Im Protokoll fehlt der Name für das Antasten",
        APP,
        '    "probing": "Antasten",\n',
        "",
    ),
    Mutation(
        "Eine neue Länge gilt erst, wenn jemand das Werkzeug neu nennt",
        OPERATIONS,
        "        if length_counts and before is not None and now is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine neue Länge gilt auch, wenn der Service sie nicht will",
        OPERATIONS,
        "        if length_counts and before is not None and now is not None:\n",
        "        if before is not None and now is not None:\n",
    ),
    Mutation(
        "Neben einer fremden Längenkorrektur gilt plötzlich die der Tabelle",
        OPERATIONS,
        "if not followed.same_as(offsets) or wanted.same_as(offsets):",
        "if wanted.same_as(offsets):",
    ),
    Mutation(
        "Ohne Referenzfahrt scheitert das Speichern der Werkzeugtabelle",
        OPERATIONS,
        "        if not self._driver.powered or not self._driver.now.all_homed:\n"
        "            # Zeilen",
        "        if False:\n            # Zeilen",
    ),
    Mutation(
        "Vor der Referenzfahrt vergisst er die neue Länge",
        OPERATIONS,
        "            self._to_restore, self._aligned = wanted, False\n            return\n",
        "            return\n",
    ),
    Mutation(
        "Ob LinuxCNC mit der neuen Länge rechnet, prüft niemand",
        OPERATIONS,
        "        if not wanted.same_as(Offsets.of(self._driver.stat)):\n"
        "            raise OperationError(\n"
        '                f"LinuxCNC rechnet noch',
        "        if False:\n"
        "            raise OperationError(\n"
        '                f"LinuxCNC rechnet noch',
    ),
    Mutation(
        "Mit der neuen Länge verschiebt sich ein genulltes Teil still",
        COMMANDS,
        "            counts = change is None or change.counts\n",
        "            counts = True\n",
    ),
    Mutation(
        "Auch ein nachgestellter Fräser rechnet mit der alten Länge weiter",
        ZEROED_WITH,
        "        and abs(one.length_mm - length_mm) > NEGLIGIBLE_MM\n",
        "        and one.length_mm != length_mm\n",
    ),
    Mutation(
        "Dass jetzt eine andere Länge gilt, sagt niemand",
        COMMANDS,
        '            self._events.append(new_event("message", severity, change.text))\n',
        "            pass\n",
    ),
    Mutation(
        "Dass die alte Länge weiter gilt, steht nicht als Warnung da",
        COMMANDS,
        'severity = "info" if change.is_harmless else "warning"',
        'severity = "info"',
    ),
    Mutation(
        "Nach gescheitertem Sichern bleibt LinuxCNC bei der neuen Länge",
        COMMANDS,
        "await self._load_tools(before.tools, None, length_counts=True)",
        "await self._load_tools(before.tools, None, length_counts=False)",
    ),
    Mutation(
        "Mit einem anderen Werkzeug genullt zählt wie mit diesem",
        ZEROED_WITH,
        "        and one.tool == tool\n",
        "",
    ),
    Mutation(
        "Mitten im Wechsel beendet, gilt nach dem Start das alte Werkzeug",
        COMMANDS,
        '            *((requested["tool"],) if requested is not None else ()),\n',
        "",
    ),
    Mutation(
        "Nach zwei Neustarts ohne Antwort ist vergessen, was stecken kann",
        COMMANDS,
        'before = {known} if machine["tool_told"] else {*now.last_tools}',
        "before = {known}",
    ),
    Mutation(
        "Was nach einem abgebrochenen Wechsel stecken kann, steht nach dem Neustart nirgends",
        MACHINE_NOTES,
        "return self.tools_in_doubt if self.tool_in_spindle is None else (self.tool_in_spindle,)",
        "return () if self.tool_in_spindle is None else (self.tool_in_spindle,)",
    ),
    Mutation(
        "Der Zweifel übersteht das Speichern der Notizen nicht",
        MACHINE_NOTES,
        'tuple(map(int, document.get("tools_in_doubt", ()))),',
        "(),",
    ),
    Mutation(
        "Nach dem Neustart nennt der Status nicht, welche Werkzeuge stecken können",
        COMMANDS,
        "                doubtful = list(notes.tools_in_doubt)\n",
        "                pass\n",
    ),
    Mutation(
        "Ist bestätigt, was steckt, bleibt der alte Zweifel im Status",
        COMMANDS,
        '            if not tool["confirmed"] and not doubtful:\n',
        "            if not doubtful:\n",
    ),
    Mutation(
        "Solange LinuxCNC auf den Taster wartet, dreht die Spindel",
        OPERATIONS,
        "is_in = self._tool_change.wanted == probing.tool or may_be_in(",
        "is_in = may_be_in(",
    ),
    Mutation(
        "„Zuletzt war sie leer“ steht da, obwohl vielleicht etwas steckte",
        TOOL_DATA,
        '    if not names:\n        return "Zuletzt war sie leer."\n',
        '    if 0 in last_tools:\n        return "Zuletzt war sie leer."\n',
    ),
    Mutation(
        "Nach einer Berührung joggt eine zweite Achse schnell weiter",
        OPERATIONS,
        "        self._jogs.end_faster_than(self._probing.jog_limit_mm_min)\n",
        "",
    ),
    Mutation(
        "Auch ein langsamer Jog endet, sobald etwas berührt",
        JOGS,
        "abs(jog.velocity_mm_s) * 60.0 > limit_mm_min + _ROUNDING:",
        "jog.velocity_mm_s:",
    ),
    Mutation(
        "Nur Jogs nach plus enden, wenn es langsamer gehen muss",
        JOGS,
        "abs(jog.velocity_mm_s) * 60.0 > limit",
        "jog.velocity_mm_s * 60.0 > limit",
    ),
    Mutation(
        "Nach dem Stopp geht jeder weitere Schritt tiefer in das Teil",
        OPERATIONS,
        "            against = "
        '_not_available(self._probing.obstacle_to_jogging(params["axis"], sign))\n',
        "            against = None if sign else None\n",
    ),
    Mutation(
        "Gesperrt ist nur der dauernde Jog, nicht der Schritt",
        OPERATIONS,
        '_JOGS = frozenset({"jog.start", "jog.increment", "setup.step"})',
        '_JOGS = frozenset({"jog.start", "setup.step"})',
    ),
    Mutation(
        "Gesperrt ist der Weg zurück statt der ins Teil",
        PROBING,
        "            if (axis, sign) in contact.blocked:\n",
        "            if (axis, -sign) in contact.blocked:\n",
    ),
    Mutation(
        "Klemmt der Taster, kommt niemand mehr in diese Richtung",
        CONTACT_WATCH,
        "is_back = (furthest - place) * sign >= _PRESSES_NO_LONGER_MM",
        "is_back = False",
    ),
    Mutation(
        "Ein prellender Kontakt gibt die Richtung ins Teil frei",
        CONTACT_WATCH,
        "if self.is_tripped and now - self._free_since >= RELEASED_AFTER_SECONDS:",
        "if self.is_tripped:",
    ),
    Mutation(
        "Eine zweite Bewegung verdeckt, in welche Richtung es ins Teil ging",
        CONTACT_WATCH,
        "        if not self.is_tripped:\n",
        "        if True:\n",
    ),
    Mutation(
        "Ein Taster im Schrank sperrt eine Richtung",
        PROBING,
        'counts = name == "toolsetter" or self.may_hold_the_probe',
        "counts = True",
    ),
    Mutation(
        "Der Messtaster sperrt keine Richtung",
        PROBING,
        'counts = name == "toolsetter" or self.may_hold_the_probe',
        'counts = name == "probe" and self.may_hold_the_probe',
    ),
    Mutation(
        "Mit einem Taster ohne Signal joggt die Achse schnell",
        PROBING,
        'is_sure = "probe" in self.proven and not self._is_tripped',
        "is_sure = not self._is_tripped",
    ),
    Mutation(
        "Drückt etwas auf den Messtaster, joggt die Achse schnell weiter",
        PROBING,
        "            return _JOGS_SLOWLY_MM_MIN if touches else math.inf\n",
        "            return math.inf\n",
    ),
    Mutation(
        "Klemmt der Messtaster, hält eine Berührung des Tasters nichts an",
        PROBE_SIGNAL,
        '"net xorian-not-second xorian-second.out-not => xorian-contact-again.in-01",',
        '"setp xorian-contact-again.in-01 1",',
    ),
    Mutation(
        "Für LinuxCNC endet die Berührung, sobald der zweite auslöst",
        PROBE_SIGNAL,
        '"net xorian-not-second xorian-second.out-not => xorian-contact-again.in-01",',
        '"net xorian-not-both xorian-both.and => xorian-contact-again.in-01",',
    ),
    Mutation(
        "Ein laut Tabelle zu langes Werkzeug fährt seitlich in den Messtaster",
        PROBE_CYCLES,
        "            if reference.height_mm + tool.length_mm > -_PASSES_ABOVE_BY_MM:\n",
        "            if False:\n",
    ),
    Mutation(
        "Zum Messtaster geht es ganz im Eilgang",
        PROBING,
        '            yield from self._pass(axis, params["at"][axis], motion, too_long)\n',
        '            yield from self._traverse({axis: params["at"][axis]})\n',
    ),
    Mutation(
        "Der Eilgang endet erst über dem Messtaster",
        PROBING,
        "            beside = center[side] + math.copysign(clear_mm, away[side])\n",
        "            beside = center[side]\n",
    ),
    Mutation(
        "Der Eilgang führt auf die andere Seite des Messtasters",
        PROBING,
        "math.copysign(clear_mm, away[side])",
        "math.copysign(clear_mm, -away[side])",
    ),
    Mutation(
        "Wie breit das Werkzeug ist, zählt beim Heranfahren nicht",
        PROBE_CYCLES,
        '"clear_mm": setter.plate_diameter_mm / 2.0 + radius_mm + _ENDS_BESIDE_BY_MM,',
        '"clear_mm": setter.plate_diameter_mm / 2.0 + _ENDS_BESIDE_BY_MM,',
    ),
    Mutation(
        "Das Profil erlaubt am Messtaster ein Tempo, bei dem X zu spät steht",
        PROFILE_CHECK,
        'yield from _speed_issues("toolsetter", profile.toolsetter, profile.axes.values())',
        'yield from _speed_issues("toolsetter", profile.toolsetter, [z])',
    ),
    Mutation(
        "Niemand fragt, wo ein breites Werkzeug am tiefsten ist",
        PROBE_CYCLES,
        "            if lowest_point is None:\n",
        "            if False:\n",
    ),
    Mutation(
        "Ein Senker wird außen gemessen",
        PROBE_CYCLES,
        '            if lowest_point == "edge":\n',
        "            if True:\n",
    ),
    Mutation(
        "Wohin die Schneide zeigen soll, steht nicht im Status",
        PROBE_CYCLES,
        '                directions = {"x": self._profile.tooth_direction}\n',
        "                pass\n",
    ),
    Mutation(
        "In welche Richtung gesucht wird, steht nicht im Status",
        PROBE_CYCLES,
        "directions=_directions_of(params)",
        "directions={}",
    ),
    Mutation(
        "Die Richtung der letzten Suche steht auch danach noch im Status",
        PROBE_CYCLES,
        'order = self._order if seen.get("running") is not None else None',
        "order = self._order",
    ),
    Mutation(
        "Gleich nach M5 fährt ein noch drehender Fräser auf den Messtaster",
        COMMANDS,
        '            if spindle["at_rest"] is None:\n'
        "                self._wait_until_she_may_stand()\n",
        "",
    ),
    Mutation(
        "Nach dem Ausschalten der Spindel geht nie wieder eine Messung",
        COMMANDS,
        '        if still > 0:\n            text = (\n                "Die Spindel ist gerade',
        '        if True:\n            text = (\n                "Die Spindel ist gerade',
    ),
    Mutation(
        "Eine gestreifte Ecke wird zum Nullpunkt",
        PROBE_CYCLES,
        '    if order.kind == "corner_outside":\n'
        "        _require_flat_contacts(tool, contacts, places)\n",
        "",
    ),
    Mutation(
        "Der Versatz des Tasters zählt bei der gestreiften Ecke nicht",
        PROBE_CYCLES,
        "stood = contact.at[index] - (tool.x_mm, tool.y_mm, 0.0)[index]",
        "stood = contact.at[index]",
    ),
    Mutation(
        "Ein Programm fräst mit dem Taster",
        PROGRAM_CHECK,
        "        *((tool, False) for tool in preview.feeding_tools),\n",
        "",
    ),
    Mutation(
        "Ein Programm, das mit dem Taster nur antastet, darf nicht starten",
        RECORDER,
        "tool for tool in self._feeding.values() if tool.number not in self._probes_with",
        "tool for tool in self._feeding.values()",
    ),
    Mutation(
        "Ohne Vorschau steht nicht da, dass der Taster steckt",
        PROGRAM_CHECK,
        "    if situation.may_hold_the_probe:\n        maybe",
        "    if False:\n        maybe",
    ),
    Mutation(
        "Nach G7 landet X auf der halben Stelle",
        OPERATIONS,
        '            yield from self._enter("G8")\n',
        "            pass\n",
    ),
    Mutation(
        "Nach dem Nullen zählt seine nächste Zeile im Radius statt im Durchmesser",
        OPERATIONS,
        'others = {"G7", "G20"} & {*modes_of(self._driver.stat).split()}',
        'others = {"G20"} & {*modes_of(self._driver.stat).split()}',
    ),
    Mutation(
        "Nach dem Antasten schneidet LinuxCNC die Ecken beliebig ab",
        OFFSETS,
        '    if "G64" not in codes or tolerance <= 0:\n',
        "    if True:\n",
    ),
    Mutation(
        "In Zoll gilt danach die Bahntoleranz einer anderen Einheit",
        OFFSETS,
        '    millimetres = 25.4 if "G20" in codes else 1.0\n',
        "    millimetres = 1.0\n",
    ),
    Mutation(
        "Die Bahntoleranz in mm gilt nach G20 als Zoll",
        OFFSETS,
        'lines += [f"G64 P{tolerance}", codes] if is_named else [modes]',
        'lines += [codes, f"G64 P{tolerance}"] if is_named else [modes]',
    ),
    Mutation(
        "Eine Lage, die nur auf ein paar Schritte genau ist, bricht die Messung ab",
        PROBING,
        "        if not low - _ON_THE_WAY_WITHIN_MM <= contact[index] <= high + "
        "_ON_THE_WAY_WITHIN_MM:\n",
        "        if not low <= contact[index] <= high:\n",
    ),
    Mutation(
        "Dreht ein Programm den Taster und fräst dann mit ihm, steht es zweimal da",
        PROGRAM_CHECK,
        "        if tool.number in told:\n            continue\n",
        "",
    ),
    Mutation(
        "Womit ein Programm fräst, merkt sich die Vorschau nicht",
        RECORDER,
        "        if number not in self._feeding:\n"
        "            self._feeding[number] = UsedTool(number, self.line)\n",
        "",
    ),
    Mutation(
        "Als Stelle zum Fräsen mit dem Taster steht die letzte da, nicht die erste",
        RECORDER,
        "        if number not in self._feeding:\n            self._feeding[number]",
        "        if True:\n            self._feeding[number]",
    ),
    Mutation(
        "Wie weit die Achse zurück ist, zählt von der Berührung statt von der weitesten Stelle",
        CONTACT_WATCH,
        "            elif (place - furthest) * sign > 0:\n"
        "                self._furthest[way] = place\n",
        "",
    ),
    Mutation(
        "Neben einer seitlichen Korrektur steht da, dass jetzt die neue Länge gilt",
        COMMANDS,
        "for a, b in zip(offsets.tool, its, strict=True)):\n            return None\n",
        "for a, b in zip(offsets.tool[2:], its[2:], strict=True)):\n            return None\n",
    ),
    Mutation(
        "Reißt das Kabel auf dem Weg nach oben, geht es nur noch hinunter",
        CONTACT_WATCH,
        '        return frozenset(ways - {("z", 1)})\n',
        "        return frozenset(ways)\n",
    ),
    Mutation(
        "Wer schnell umkehrt, kommt vom Teil nicht mehr weg",
        CONTACT_WATCH,
        "_LOOKS_BACK_SECONDS: Final = 0.06\n",
        "_LOOKS_BACK_SECONDS: Final = 0.02\n",
    ),
    Mutation(
        "Prellt der Taster beim Wegfahren, ist nur der Weg hinaus gesperrt",
        CONTACT_WATCH,
        "for way in ways | same}",
        "for way in ways}",
    ),
    Mutation(
        "Überall sonst gilt er noch als dieselbe Berührung",
        CONTACT_WATCH,
        "<= _MAY_BE_THE_SAME_MM\n",
        "<= 100.0\n",
    ),
    Mutation(
        "Wo er aufging, merkt sich niemand",
        CONTACT_WATCH,
        "{way: self._free_at[AXES.index(way[0])] for way in self._furthest}",
        "{way: here[AXES.index(way[0])] for way in self._furthest}",
    ),
    Mutation(
        "Am Ende des Verfahrwegs bleibt eine Richtung für immer gesperrt",
        CONTACT_WATCH,
        "if is_back or (place - self._end_of(axis, -sign)) * sign <= _AT_THE_END_MM:",
        "if is_back:",
    ),
    Mutation(
        "Springt beim Referenzieren die Zahl, gilt das als Fahrt",
        PROBING,
        "if self._driver.powered and not self._driver.now.homing:",
        "if self._driver.powered:",
    ),
    Mutation(
        "Wer ohne Strom eine Achse verstellt, sperrt damit eine Richtung",
        PROBING,
        "if self._driver.powered and not self._driver.now.homing:",
        "if not self._driver.now.homing:",
    ),
    Mutation(
        "Mit gedrücktem Taster fährt eine getippte Zeile weiter in das Teil",
        OPERATIONS,
        "            elif ProgramText(block).may_hit_something(1):\n",
        "            elif False:\n",
    ),
    Mutation(
        "Mit gedrücktem Messtaster beginnt ein Programm",
        OPERATIONS,
        '        elif name == "program.start":\n'
        "            against = _not_available(self._probing.obstacle_to_moving())\n",
        '        elif name == "program.start":\n            against = None\n',
    ),
    Mutation(
        "G28 fällt in MDI nicht als Fahrt auf",
        PROGRAM_TEXT,
        "if self.calls_another(number) or _FIXED_PLACE.search(code) is not None:",
        "if self.calls_another(number):",
    ),
    Mutation(
        "Dass ein gerufenes Unterprogramm fahren kann, fällt in MDI nicht auf",
        PROGRAM_TEXT,
        "if self.calls_another(number) or _FIXED_PLACE.search(code) is not None:",
        "if _FIXED_PLACE.search(code) is not None:",
    ),
    Mutation(
        "Nullen mit G10 gilt als Fahrt",
        PROGRAM_TEXT,
        " or _SETS_NUMBERS.search(code) is not None:",
        ":",
    ),
    Mutation(
        "G92.1 mit einer Stelle dahinter gilt nicht als Fahrt",
        PROGRAM_TEXT,
        "(?:10|52|92)(?![\\d.])",
        "(?:10|52|92)(?!\\d)",
    ),
    Mutation(
        "Eine dynamische Länge und eine Fahrt in einer Zeile gelten nicht als Fahrt",
        PROGRAM_TEXT,
        "(?:10|52|92)(?![\\d.])",
        "(?:10|43\\.[12]|52|92)(?![\\d.])",
    ),
    Mutation(
        "Ein Kreis ohne X und Y fällt nicht als Fahrt auf",
        PROGRAM_TEXT,
        "[xyzijk](?!or)|[@^]",
        "[xyz](?!or)|[@^]",
    ),
    Mutation(
        "Polarkoordinaten fallen nicht als Fahrt auf",
        PROGRAM_TEXT,
        "[xyzijk](?!or)|[@^]",
        "[xyzijk](?!or)",
    ),
    Mutation(
        "Nach oben und dabei zur Seite gilt als Weg hinaus",
        PROGRAM_TEXT,
        '            and all(letter in "fgnz" for letter, _ in block.words)\n',
        "",
    ),
    Mutation(
        "Mit G53 nach unten gilt als Weg hinaus",
        PROGRAM_TEXT,
        '            and block.number("z") == 0.0\n',
        "",
    ),
    Mutation(
        "Auf Z0 über dem Teil gilt als Weg hinaus",
        PROGRAM_TEXT,
        '            block.has("g", 53.0)\n            and ',
        "            ",
    ),
    Mutation(
        "Steckt der Taster, stört ein dauernd ausgelöster Messtaster niemanden",
        PROBING,
        "is_in_doubt = self.may_hold_the_probe and toolsetter.is_tripped",
        "is_in_doubt = False",
    ),
    Mutation(
        "Drückt ein Fräser auf den Messtaster, sagt es niemand",
        PROBING,
        'return "toolsetter" if toolsetter.blocked or is_in_doubt else None',
        'return "toolsetter" if is_in_doubt else None',
    ),
    Mutation(
        "Nach einem abgebrochenen Wechsel auf ihn darf der Taster weiter in das Teil",
        OPERATIONS,
        "        probing.may_hold_the_probe = is_in\n",
        "        probing.may_hold_the_probe = in_spindle == probing.tool\n",
    ),
    Mutation(
        "Die zweite Referenzfahrt schiebt den Taster am Teil entlang",
        COMMANDS,
        '        self._refuse_to_push(moving, cast(Sequence[str], params.get("untouched", ())))\n',
        "",
    ),
    Mutation(
        "Referenziert Z nach unten, drückt es den Taster in das Teil",
        COMMANDS,
        'goes_up_first = z is not None and z.direction == "plus"',
        "goes_up_first = z is not None",
    ),
    Mutation(
        "Fährt X beim Referenzieren mit Z zusammen los, fragt niemand",
        COMMANDS,
        "all(z.sequence < other.sequence for other in homing.values())",
        "all(z.sequence <= other.sequence for other in homing.values())",
    ),
    Mutation(
        "Auf den Messtaster achtet die Referenzfahrt nicht",
        COMMANDS,
        '"toolsetter": toolsetter is not None and bool(toolsetter["tripped"]),',
        '"toolsetter": False,',
    ),
    Mutation(
        "Ein Taster im Schrank hält jede Referenzfahrt auf",
        COMMANDS,
        '"probe": probing["touching"] == "probe",',
        '"probe": bool(probing["probe"]["tripped"]),',
    ),
    Mutation(
        "Wer nachgesehen hat, dass nichts den Taster berührt, kommt trotzdem nicht weiter",
        COMMANDS,
        "if not tripped[name] or name in untouched:",
        "if not tripped[name]:",
    ),
    Mutation(
        "Auch eine Achse, die stehen bleibt, braucht einen freien Taster",
        COMMANDS,
        "        if z is None and not homing:\n            return\n",
        "",
    ),
    Mutation(
        "Weiß niemand, ob der Taster etwas berührt, fährt X trotzdem los",
        COMMANDS,
        '        if probing is None:\n            text = "Ob der Taster',
        '        if probing is None:\n            return\n            text = "Ob der Taster',
    ),
    Mutation(
        "Eine kürzere Länge gilt sofort, obwohl Z mit der alten genullt ist",
        ZEROED_WITH,
        "would_be_too_deep = any(one.length_mm > length_mm for one in does_not_fit)",
        "would_be_too_deep = False",
    ),
    Mutation(
        "Auch eine längere Länge wartet, bis Z neu gesetzt ist",
        ZEROED_WITH,
        "counts=length_mm >= in_force_mm or not (would_be_too_deep or may_be_too_deep),",
        "counts=not (would_be_too_deep or may_be_too_deep),",
    ),
    Mutation(
        "Ist Z in MDI genullt, gilt eine kürzere Länge sofort",
        ZEROED_WITH,
        "may_be_too_deep = is_unknown and in_force_mm - length_mm > NEGLIGIBLE_MM",
        "may_be_too_deep = False",
    ),
    Mutation(
        "Wo Z noch nie genullt ist, wartet die neue Länge auf einen Nullpunkt",
        ZEROED_WITH,
        "origin_mm != 0 and newest(known, zero, zero.system) is None",
        "newest(known, zero, zero.system) is None",
    ),
    Mutation(
        "Mit G92 in Z verschoben gilt eine kürzere Länge sofort",
        ZEROED_WITH,
        "is_unknown = bool(shift_mm) or ",
        "is_unknown = ",
    ),
    Mutation(
        "Ob Z genullt ist, wird immer in G54 nachgesehen",
        ZEROED_WITH,
        "newest(known, zero, zero.system) is None",
        "newest(known, zero, 1) is None",
    ),
    Mutation(
        "Dass die Spitze höher steht als angezeigt, sagt niemand",
        ZEROED_WITH,
        "return now if abs(now.deeper_mm) > NEGLIGIBLE_MM else None",
        "return now if now.deeper_mm > NEGLIGIBLE_MM else None",
    ),
    Mutation(
        "Mit einem anderen Fräser in der Spindel gilt ein falscher Nullpunkt als richtig",
        ZEROED_WITH,
        "    elif zeroed.tool in tools:\n",
        "    elif False:\n",
    ),
    Mutation(
        "Auch neben einer Verschiebung zweifelt der Bildschirm am Nullpunkt",
        ZEROED_WITH,
        "zeroed = None if zero.shift[2] else newest(known, zero, zero.system)",
        "zeroed = newest(known, zero, zero.system)",
    ),
    Mutation(
        "Wer sagt, was steckt, erfährt nicht, dass Z nicht mehr passt",
        COMMANDS,
        '            self._events.append(new_event("message", "warning", doubt.text))\n',
        "            pass\n",
    ),
    Mutation(
        "Der Bildschirm zeigt Z, ohne zu sagen, dass es nicht passt",
        COMMANDS,
        "        return None if doubt is None else doubt.as_document()\n",
        "        return None\n",
    ),
    Mutation(
        "Auch im Lauf zweifelt der Bildschirm noch am Nullpunkt",
        COMMANDS,
        '        if cast(Mapping[str, object], machine["program"])["state"] == "active":\n',
        "        if False:\n",
    ),
    Mutation(
        "Steht der Taster jetzt unter einer anderen Nummer, dreht die Spindel mit ihm",
        MACHINE_NOTES,
        "says_nothing = self.probe_tool != probe if self.last_tools else is_real",
        "says_nothing = is_real and not self.last_tools",
    ),
    Mutation(
        "Weiß an einer echten Maschine niemand, was steckt, dreht die Spindel",
        MACHINE_NOTES,
        "says_nothing = self.probe_tool != probe if self.last_tools else is_real",
        "says_nothing = self.probe_tool != probe if self.last_tools else False",
    ),
    Mutation(
        "Auch im Simulator dreht die Spindel erst, wenn jemand sagt, was steckt",
        MACHINE_NOTES,
        "says_nothing = self.probe_tool != probe if self.last_tools else is_real",
        "says_nothing = self.probe_tool != probe if self.last_tools else True",
    ),
    Mutation(
        "Unter welcher Nummer der Taster stand, schreibt niemand auf",
        COMMANDS,
        "tools_in_doubt=doubt, probe_tool=probe)",
        "tools_in_doubt=doubt)",
    ),
    Mutation(
        "In MDI dreht die Spindel mit einem Taster, der früher anders hieß",
        COMMANDS,
        "maybe_in = () if basis.tool_told else notes.maybe_in(number, is_real=is_real)",
        "maybe_in = () if basis.tool_told else notes.last_tools",
    ),
    Mutation(
        "Ein Programm dreht die Spindel mit einem Taster, der früher anders hieß",
        PROGRAM_CHECK,
        "before = (*self.last_tools, *self.maybe_in)",
        "before = self.last_tools",
    ),
    Mutation(
        "Die Messung beginnt eine Sekunde, bevor die Spindel stehen kann",
        COMMANDS,
        "        if still > 0:\n",
        "        if still > 1:\n",
    ),
    # ---- Probelauf und „Sicher anfahren“ (LP-12) ----
    Mutation(
        "Endet die Sperre, springt Z in die Tiefe des Programms",
        Z_LOCK,
        '            f"setp xorian-z-together.min {-_SAME_PLACE_MM}",\n',
        '            "setp xorian-z-together.min -1000",\n',
    ),
    Mutation(
        "Endet die Sperre, springt Z nach oben",
        Z_LOCK,
        '            f"setp xorian-z-together.max {_SAME_PLACE_MM}",\n',
        '            "setp xorian-z-together.max 1000",\n',
    ),
    Mutation(
        "Ein halber Millimeter Sprung gilt als dieselbe Stelle",
        Z_LOCK,
        "_SAME_PLACE_MM: Final = 0.002\n",
        "_SAME_PLACE_MM: Final = 0.5\n",
    ),
    Mutation(
        "Endet die Sperre, läuft die Spindel an",
        Z_LOCK,
        '"xorian-z-busy": NAND | 2,',
        '"xorian-z-busy": NAND | 1,',
    ),
    Mutation(
        "Wer die Sperre nicht mehr verlangt, hat Z sofort wieder",
        Z_LOCK,
        '"xorian-z-lock": OR | 2,',
        '"xorian-z-lock": OR | 1,',
    ),
    Mutation(
        "Nach einem Not-Aus glaubt LinuxCNC weiter an die Tiefe des Programms",
        Z_LOCK,
        '"xorian-z-imagined": AND | 2,',
        '"xorian-z-imagined": AND | 1,',
    ),
    Mutation(
        "Im Probelauf laufen Spindel und Pumpen",
        Z_LOCK,
        '"xorian-z-unlocked": NAND | 1,',
        '"xorian-z-unlocked": NAND | 2,',
    ),
    Mutation(
        "LinuxCNC merkt, dass Z nicht folgt, und bricht ab",
        Z_LOCK,
        "{_TO_LINUXCNC}.in1 xorian-z-way.in0",
        "{_TO_LINUXCNC}.in2 xorian-z-way.in0",
    ),
    Mutation(
        "Gesperrt ist Z bei Maschinennull statt dort, wo es steht",
        Z_LOCK,
        "=> {_TO_DRIVE}.in1 xorian-z-way.in1",
        "=> {_TO_DRIVE}.in2 xorian-z-way.in1",
    ),
    Mutation(
        "Vor dem Antrieb steht ein Takt lang der alte Sollwert",
        Z_LOCK,
        'return ["xorian-z-way", "xorian-z-together", *self.gates]',
        'return [*self.gates, "xorian-z-way", "xorian-z-together"]',
    ),
    Mutation(
        "An der Karte darf die Spindel im Probelauf drehen",
        MESA_HAL,
        "[_HAS_SPEED, WHILE_Z_IS_FREE, *feeler.spindle_conditions]",
        "[_HAS_SPEED, *feeler.spindle_conditions]",
    ),
    Mutation(
        "An der Karte fließt im Probelauf Kühlmittel",
        MESA_HAL,
        "self._gates[gate] = AND | 2",
        "self._gates[gate] = AND | 1",
    ),
    Mutation(
        "Im Probelauf wartet jeder Vorschub ohne Ende auf die Spindel",
        MESA_HAL,
        '"xorian-may-feed": OR | 3',
        '"xorian-may-feed": OR | 2',
    ),
    Mutation(
        "An der Karte hält der Probelauf Y statt Z",
        MESA_HAL,
        '        if name == "z":\n            self._through_the_lock',
        '        if name == "y":\n            self._through_the_lock',
    ),
    Mutation(
        "An der Karte entscheidet die Sperre erst nach ihr",
        MESA_HAL,
        '            *self._at_the_end,\n            f"addf {card.prefix}.write servo-thread",\n',
        '            f"addf {card.prefix}.write servo-thread",\n            *self._at_the_end,\n',
    ),
    Mutation(
        "Im Simulator darf die Spindel im Probelauf drehen",
        CONFIGURATION,
        "for_the_spindle = [WHILE_Z_IS_FREE, *way.spindle_conditions]",
        "for_the_spindle = [*way.spindle_conditions]",
    ),
    Mutation(
        "Im Simulator hinkt Z hinter X und Y her",
        CONFIGURATION,
        'f"addf {lock.to_drive} servo-thread 3",',
        'f"addf {lock.to_drive} servo-thread",',
    ),
    Mutation(
        "Der Generator lädt dieselbe Art Baustein zweimal",
        RELEASE_CHAIN,
        "            names[kind] += some\n",
        "            names[kind] = list(some)\n",
    ),
    Mutation(
        "Die Bitte um die Z-Sperre kommt nie an",
        PINS,
        'self._component["z-hold"] = active',
        'self._component["z-hold"] = False',
    ),
    Mutation(
        "Ob Z gesperrt ist, liest niemand",
        PINS,
        'return bool(self._component["z-held"])',
        "return True",
    ),
    Mutation(
        "Z bewegt sich im Probelauf, und niemand hält an",
        DRY_RUN,
        "        elif abs(self._holder.z_place_mm - self._place_mm) > _HOLDS_WITHIN_MM:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Die Sperre reißt ab, und das Programm fährt weiter",
        DRY_RUN,
        '        if not self.is_held:\n            fault = "Die Z-Sperre',
        '        if False:\n            fault = "Die Z-Sperre',
    ),
    Mutation(
        "Ob die Sperre hält, sieht vor dem Start niemand nach",
        DRY_RUN,
        "        yield from self._driver.wait_for(\n"
        '            lambda: self.is_held, _LOCK_TIMEOUT_SECONDS, "Die Z-Sperre hält nicht."\n'
        "        )\n",
        "        yield\n",
    ),
    Mutation(
        "Ob sich die Sperre löst, sieht danach niemand nach",
        DRY_RUN,
        "        yield from self._driver.wait_for(\n"
        "            lambda: not self.is_held, _LOCK_TIMEOUT_SECONDS, "
        '"Die Z-Sperre löst sich nicht."\n'
        "        )\n",
        "        yield\n",
    ),
    Mutation(
        "Nach dem Probelauf bleibt die gedachte Achse in der Tiefe",
        DRY_RUN,
        "        yield from self._enter(UP)\n",
        "        yield\n",
    ),
    Mutation(
        "Steht der Eilgang auf null, kommt die gedachte Achse nach dem Probelauf nie an",
        DRY_RUN,
        '        yield from self._enter("M50 P0")\n',
        "        yield\n",
    ),
    Mutation(
        "Nach dem Probelauf wirken die Regler des Bedieners nicht mehr",
        DRY_RUN,
        '        yield from self._enter("M50 P1")\n',
        "        yield\n",
    ),
    Mutation(
        "„Pause“ auf dem Weg zum Programm hält nur die nächste Zeile auf",
        OPERATIONS,
        "            driver.run_program(linuxcnc.AUTO_PAUSE)\n        elif not hold",
        "            pass\n        elif not hold",
    ),
    Mutation(
        "Wer gleich nach „Start“ pausiert, bekommt auf den Start keine Antwort",
        OPERATIONS,
        'if mode != "normal" or self._is_on_hold:',
        'if mode != "normal":',
    ),
    Mutation(
        "Wer kurz nach „Start“ pausiert, bekommt auf den Start keine Antwort",
        OPERATIONS,
        "        self._accept_early()\n        if hold:\n",
        "        if hold:\n",
    ),
    Mutation(
        "Wer gleich nach „Start“ pausiert, dessen Lauf gilt dem Service als beendet",
        OPERATIONS,
        "        if self._run is None:\n            return  # Noch gleicht es nur ab.",
        "        if False:\n            return  # Noch gleicht es nur ab.",
    ),
    Mutation(
        "Kommt „Pause“ beim letzten Bremsen, beginnt „Fortsetzen“ das Programm von selbst",
        OPERATIONS,
        '        yield from self._while_on_hold()\n        yield from driver.switch_mode("auto")\n',
        '        yield from driver.switch_mode("auto")\n',
    ),
    Mutation(
        "Trotz „Pause“ fährt die nächste Zeile auf dem Weg zum Programm los",
        OPERATIONS,
        "        yield from self._while_on_hold()\n        self._driver.send",
        "        self._driver.send",
    ),
    Mutation(
        "Trotz „Pause“ beginnt nach dem Anfahren das Programm",
        OPERATIONS,
        "        yield from self._while_on_hold()\n        run.begins()\n",
        "        run.begins()\n",
    ),
    Mutation(
        "„Fortsetzen“ auf dem Weg zum Programm erreicht LinuxCNC nicht",
        OPERATIONS,
        "            driver.run_program(linuxcnc.AUTO_RESUME)\n\n    @property",
        "\n    @property",
    ),
    Mutation(
        "Nach einer Störung in der Pause wird die Maschine nicht wieder bereit",
        OPERATIONS,
        "            self._operation.is_on_hold = self._operation.is_held_by_linuxcnc = False\n",
        "            pass\n",
    ),
    Mutation(
        "Auf dem Weg zum Programm angehalten, sagt der Status trotzdem „Programm läuft“",
        ACTIVITY,
        "        paused = paused or (on_hold and ",
        "        paused = paused or (False and ",
    ),
    Mutation(
        "„Stopp“ im Probelauf gilt erst als erfüllt, wenn die gedachte Achse oben ist",
        OPERATIONS,
        "                    self._accept_early()\n                    self._operation.has_stopped",
        "                    self._operation.has_stopped",
    ),
    Mutation(
        "Ein zweiter Druck auf „Stopp“ wartet im Probelauf auf die gedachte Achse",
        OPERATIONS,
        "            if running.has_stopped and name",
        "            if False and name",
    ),
    Mutation(
        "Nach „Stopp“ im Probelauf steht die zuletzt gelesene Zeile da, nicht die, in der er hielt",
        OPERATIONS,
        "                    self._end_run()\n                    self._accept_early()\n",
        "                    self._accept_early()\n",
    ),
    Mutation(
        "Auch ohne Sperre bestätigt sich ein Werkzeugwechsel von selbst",
        DRY_RUN,
        "            if tool is None or not self.is_held:\n",
        "            if tool is None:\n",
    ),
    Mutation(
        "Die Bestätigung bleibt stehen, und der nächste Wechsel wartet ohne Ende",
        DRY_RUN,
        "        self._passing = None\n        changer.confirm_tool(False)\n",
        "        self._passing = None\n",
    ),
    Mutation(
        "LinuxCNC nimmt den Wechsel nicht an, und niemand sagt es",
        DRY_RUN,
        "        if tool == wanted:\n            raise OperationError(",
        "        if False:\n            raise OperationError(",
    ),
    Mutation(
        "Fällt im Probelauf der Strom aus, wartet der nächste echte Wechsel ohne Ende",
        DRY_RUN,
        "            self._changer.confirm_tool(False)\n"
        "            self._passing = None\n"
        "        self.is_on",
        "            self._passing = None\n        self.is_on",
    ),
    Mutation(
        "Auf dem Bildschirm steht Z fest, auch wenn es sich bewegt",
        DRY_RUN,
        '"machine_mm": self._machine_mm + self._holder.z_place_mm - self._place_mm,',
        '"machine_mm": self._machine_mm,',
    ),
    Mutation(
        "Die wirkliche Höhe zählt ab dem Antrieb statt ab Maschinennull",
        DRY_RUN,
        '"machine_mm": self._machine_mm + self._holder.z_place_mm - self._place_mm,',
        '"machine_mm": self._holder.z_place_mm,',
    ),
    Mutation(
        "Nach dem Probelauf glaubt LinuxCNC an ein Werkzeug, das nicht steckt",
        OPERATIONS,
        '            yield from self._enter(f"M61 Q{tool}")\n',
        "            yield\n",
    ),
    Mutation(
        "Nimmt LinuxCNC das Werkzeug nach dem Probelauf nicht an, geht es trotzdem weiter",
        OPERATIONS,
        "        is_right = tool is None or readings.tool_in_spindle(driver.stat) == tool\n",
        "        is_right = True\n",
    ),
    Mutation(
        "Fehlt das Werkzeug in der Tabelle, geht nach dem Probelauf nichts mehr",
        OPERATIONS,
        "            if tool and _tool_with(tool, ",
        "            if False and _tool_with(tool, ",
    ),
    Mutation(
        "Fehlt das Werkzeug in der Tabelle, fragt danach niemand, was steckt",
        OPERATIONS,
        "                tool, self._tool_change.is_told = 0, False\n",
        "                tool = 0\n",
    ),
    Mutation(
        "Eine neue Länge zählt nach dem Probelauf für das Werkzeug des Programms",
        OPERATIONS,
        "        number = self._tool_in_spindle\n        before = _tool_with",
        "        number = readings.tool_in_spindle(driver.stat)\n        before = _tool_with",
    ),
    Mutation(
        "Eine nach dem Probelauf gemessene Länge geht mit der Referenzfahrt verloren",
        DRY_RUN,
        "        offset, self._offset_before = self._offset_before, None\n",
        "        offset = self._offset_before if self.tool is not None else None\n",
    ),
    Mutation(
        "Nach dem Probelauf fehlt der seitliche Versatz des Werkzeugs",
        DRY_RUN,
        "readings.tool_in_spindle(stat), Offsets.of(stat).tool\n",
        "(\n            readings.tool_in_spindle(stat),\n"
        "            (0.0, 0.0, Offsets.of(stat).tool[2]),\n        )\n",
    ),
    Mutation(
        "Nach dem Probelauf gilt die Länge des letzten Werkzeugs im Programm",
        OPERATIONS,
        "replace(self._offsets, tool=offset)",
        "replace(self._offsets)",
    ),
    Mutation(
        "Ein Probelauf beginnt, ohne dass Z oben ist",
        OPERATIONS,
        "        if not self._stands_on_top:\n            raise",
        "        if False:\n            raise",
    ),
    Mutation(
        "„Sicher anfahren“ fährt zur Seite, ohne Z zu heben",
        OPERATIONS,
        "        yield from self._enter(UP)\n"
        "        yield from driver.until_settled()\n"
        "        if not self._stands_on_top:\n"
        '            raise OperationError("Z ist nicht ganz oben angekommen.")\n',
        "",
    ),
    Mutation(
        "Ob X und Y über dem ersten Schnitt angekommen sind, prüft niemand",
        OPERATIONS,
        "        if any(abs(position[at] - mm) > _TOLERANCE_MM for at, mm in places.items()):\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein Probelauf ohne Sperre",
        OPERATIONS,
        '        if mode == "z_locked":\n            yield from self._dry_run.begin()\n',
        "",
    ),
    Mutation(
        "Solange Z gesperrt ist, heißt es schon „Bereit“",
        OPERATIONS,
        'return "moving" if activity == "idle" and self._dry_run.is_held else activity',
        "return activity",
    ),
    Mutation(
        "Einschalten geht, obwohl Z noch gesperrt ist",
        OPERATIONS,
        "        if self._dry_run.is_held:\n            # SAFETY: With a spindle",
        "        if False:\n            # SAFETY: With a spindle",
    ),
    Mutation(
        "Nach einem Probelauf warnt niemand mehr vor dem Fräser im Teil",
        OPERATIONS,
        'if run.mode != "z_locked" and (',
        "if (",
    ),
    Mutation(
        "Ein Probelauf endet mit „fertig“",
        OPERATIONS,
        '(_DRY_OUTCOMES if run.mode == "z_locked" else _OUTCOMES)[run.outcome]',
        "_OUTCOMES[run.outcome]",
    ),
    Mutation(
        "Löst sich die Sperre nicht, bleibt die Maschine an",
        OPERATIONS,
        "        if self._driver.powered:\n"
        "            yield from self._halt(switch_off=True)\n"
        "            raise",
        "        if self._driver.powered:\n            raise",
    ),
    Mutation(
        "Versagt die Sperre, hält die Steuerung nur an, statt auszuschalten",
        OPERATIONS,
        'Die Maschine wird ausgeschaltet.", switch_off=True)',
        'Die Maschine wird ausgeschaltet.")',
    ),
    Mutation(
        "Auch ohne Strom verlangt noch jemand die Sperre",
        OPERATIONS,
        "            self._dry_run.let_go()\n",
        "",
    ),
    Mutation(
        "Der Bediener erfährt nicht, dass hier ein Werkzeug dran wäre",
        OPERATIONS,
        "        if wanted is not None and self._notes.admit():\n",
        "        if False:\n",
    ),
    Mutation(
        "Auf dem Weg zum Anfang gilt noch der Bereich des letzten Programms",
        OPERATIONS,
        "        self._checked_range = None\n        program.state, program.mode",
        "        program.state, program.mode",
    ),
    Mutation(
        "Laut Status dreht die Spindel im Probelauf",
        OPERATIONS,
        "                spindle_is_held_back=self._dry_run.is_held,\n",
        "                spindle_is_held_back=False,\n",
    ),
    Mutation(
        "Laut Status steckt im Probelauf das Werkzeug des Programms",
        OPERATIONS,
        "                tool=self._tool_in_spindle,\n                spindle_is",
        "                tool=readings.tool_in_spindle(self._driver.stat),\n"
        "                spindle_is",
    ),
    Mutation(
        "Im Probelauf gilt die Spindel als eben eingeschaltet",
        OPERATIONS,
        " and not self._dry_run.is_held\n        if shall_turn",
        "\n        if shall_turn",
    ),
    Mutation(
        "Der Weg zum Anfang zählt schon als Weg des Programms",
        ACTIVITY,
        "        if not self._is_underway:\n            return\n",
        "",
    ),
    Mutation(
        "Jede Startprüfung gilt dem echten Lauf",
        COMMANDS,
        'mode = cast(RunMode, params["mode"])',
        'mode: RunMode = "normal"',
    ),
    Mutation(
        "Die Prüfung rechnet „Sicher anfahren“ von hier aus",
        RUN_BEGINNING,
        '    if mode == "safe_approach" and first_cut is not None:\n',
        "    if False:\n",
    ),
    Mutation(
        "Die Prüfung rechnet den Probelauf von der jetzigen Höhe aus",
        RUN_BEGINNING,
        "return replace(start, position_mm=(x, y, 0.0), is_z_held",
        "return replace(start, position_mm=here, is_z_held",
    ),
    Mutation(
        "Zählt ein Programm vom Werkzeug aus, fräst es nach „Sicher anfahren“ woanders",
        RUN_BEGINNING,
        "    line = from_here.zero_from_start_line\n"
        "    if line is None and _is_same(here, there) and "
        "_mill_the_same(from_here, from_there):\n",
        "    line = from_here.zero_from_start_line\n    if line is None:\n",
    ),
    Mutation(
        "Nach „Sicher anfahren“ nullt ein Programm über dem ersten Schnitt",
        RUN_BEGINNING,
        "    line = from_here.zero_from_start_line\n"
        "    if line is None and _is_same(here, there) and "
        "_mill_the_same(from_here, from_there):\n",
        "    line = from_here.zero_from_start_line\n    if _is_same(here, there):\n",
    ),
    Mutation(
        "Nach einem Probelauf liegt der Nullpunkt ganz oben",
        RUN_BEGINNING,
        "        if line is None and _is_same(here, there) and "
        "_mill_the_same(from_here, from_there):\n            return None\n",
        "        if _is_same(here, there):\n            return None\n",
    ),
    Mutation(
        "Im Probelauf zählt ein Programm seine Höhe von ganz oben",
        RUN_BEGINNING,
        "        if line is None and _is_same(here, there) and "
        "_mill_the_same(from_here, from_there):\n            return None\n",
        "        if line is None:\n            return None\n",
    ),
    Mutation(
        "Der erste Schnitt darf woanders tief sein",
        RUN_BEGINNING,
        "return math.dist(one, other) <=",
        "return math.dist(one[:2], other[:2]) <=",
    ),
    Mutation(
        "„Sicher anfahren“ geht auch ohne ersten Schnitt",
        RUN_BEGINNING,
        "    if here is None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Geprüft ist ein Probelauf, und starten lässt sich damit alles",
        PROGRAM_RUNNER,
        '        if params["mode"] != mode:\n',
        "        if False:\n",
    ),
    Mutation(
        "Ein Probelauf gilt als Arbeit am Teil",
        PROGRAM_RUNNER,
        'return self.check.mode != "z_locked"',
        "return True",
    ),
    Mutation(
        "Nach einem Probelauf gilt jeder Nullpunkt als gesehen",
        PROGRAM_RUNNER,
        "return confirmed if self.is_real else replace(",
        "return confirmed if True else replace(",
    ),
    Mutation(
        "Wohin „Sicher anfahren“ fährt, erfährt der Maschinenprozess nicht",
        PROGRAM_RUNNER,
        '            if mode != "safe_approach"\n',
        "            if True\n",
    ),
    Mutation(
        "Nach einem Probelauf steht das Teil als gefräst auf dem Tisch",
        PROGRAM_RUNNER,
        'run.checked.is_real and program["state"] == "finished":',
        'program["state"] == "finished":',
    ),
    Mutation(
        "Auch über dem ersten Schnitt warnt die Prüfung vor dem Fräser im Teil",
        PROGRAM_RUNNER,
        "replace(basis, start=start, run_interrupted=False)",
        "replace(basis, start=start)",
    ),
    Mutation(
        "Im Probelauf kündigt der Dialog Werkzeugwechsel an",
        PROGRAM_RUNNER,
        'return 0 if mode == "z_locked" else result.tool_changes',
        "return result.tool_changes",
    ),
    Mutation(
        "Der Probelauf fragt nach Längen und Spindel",
        PROGRAM_CHECK,
        '    if situation.mode == "z_locked":\n        findings = [',
        "    if False:\n        findings = [",
    ),
    Mutation(
        "Im Probelauf fehlt, dass eine Achse über ihr Ende führe",
        PROGRAM_CHECK,
        '        "corners_rounded",\n    }\n)\n_ORDER',
        '        "corners_rounded",\n        "travel_exceeded",\n    }\n)\n_ORDER',
    ),
    Mutation(
        "Warum es in dieser Laufart nicht geht, steht nirgends",
        PROGRAM_CHECK,
        "    if situation.about_the_beginning is not None:\n",
        "    if False:\n",
    ),
    Mutation(
        "Im Probelauf wartet die Achse ohne Ende auf die stehende Spindel",
        PROGRAM_CHECK,
        '        if situation.mode == "z_locked":\n            yield',
        "        if False:\n            yield",
    ),
    Mutation(
        "Im Probelauf fehlt, dass das Werkzeug zur Seite versetzt ist",
        PROGRAM_CHECK,
        "        if isinstance(preview, Summary) and preview.sideways_offset is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Wer schon „Sicher anfahren“ gewählt hat, bekommt den Rat noch einmal",
        PROGRAM_CHECK,
        '    if situation.mode == "safe_approach":\n        over_this_part',
        "    if False:\n        over_this_part",
    ),
    Mutation(
        "Der Startdialog schickt den Bediener von Hand hin, obwohl es einen Knopf gibt",
        PROGRAM_RUNNER,
        '            mode == "normal"\n            and isinstance(from_here, Summary)\n',
        '            mode == "z_locked"\n            and isinstance(from_here, Summary)\n',
    ),
    Mutation(
        "Der Startdialog rät zu „Sicher anfahren“, und dort ist der Start gesperrt",
        RUN_BEGINNING,
        '    return "by_hand" if counts_from_here else "drive"\n',
        '    return "approach"\n',
    ),
    Mutation(
        "Wer von dort aus zählt, wo das Werkzeug steht, soll Z ganz nach oben fahren",
        RUN_BEGINNING,
        '    return "by_hand" if counts_from_here else "drive"\n',
        '    return "drive"\n',
    ),
    Mutation(
        "Jede Startprüfung rechnet die Vorschau zweimal",
        PROGRAM_RUNNER,
        "            and asks_about_the_height(from_here, meetings, "
        "run_interrupted=basis.run_interrupted)\n",
        "",
    ),
    Mutation(
        "Nach einem abgebrochenen Lauf fehlt der Rat zu „Sicher anfahren“",
        PROGRAM_CHECK,
        "    leaves = run_interrupted and preview.low_start_line_after_a_stop is not None\n",
        "    leaves = False\n",
    ),
    Mutation(
        "Im Probelauf fährt der Taster mit, auch wenn das Programm mit dem Fräser beginnt",
        PROGRAM_CHECK,
        '    if situation.mode != "normal" and all(one.code',
        '    if situation.mode == "safe_approach" and all(one.code',
    ),
    Mutation(
        "Mit „Sicher anfahren“ fährt der Taster im Eilgang über den Tisch",
        PROGRAM_CHECK,
        '    if situation.mode != "normal" and all(one.code',
        '    if situation.mode == "z_locked" and all(one.code',
    ),
    Mutation(
        "Mit dem Taster in der Spindel rät der Dialog zu „Sicher anfahren“",
        PROGRAM_CHECK,
        "    always = None if situation.may_hold_the_probe else ",
        "    always = None if situation.way_out is None else ",
    ),
    Mutation(
        "Ein Probelauf geht auch mit einem Werkzeug, das LinuxCNC danach nicht mehr nimmt",
        PROGRAM_CHECK,
        "        findings.extend(_nobody_can_name_it_again(situation.in_spindle, tools))\n",
        "",
    ),
    Mutation(
        "Ganz oben fährt ein langes Werkzeug ohne Frage durch ein hohes Teil",
        PROGRAM_CHECK,
        "    findings.extend(_at_the_very_top(situation))\n",
        "",
    ),
    Mutation(
        "Die Frage nach einem hohen Teil rät, Z nach oben zu fahren",
        PROGRAM_CHECK,
        "in situation.meetings if not meeting.is_at_the_top]\n",
        "in situation.meetings]\n",
    ),
    Mutation(
        "Der Dialog rät zu „Sicher anfahren“, mitten durch ein hohes Teil",
        RUN_BEGINNING,
        '        return "around" if on_the_way else "approach"\n',
        '        return "approach"\n',
    ),
    Mutation(
        "Der Weg zum ersten Schnitt wird nicht gegen hohe Teile gehalten",
        RUN_BEGINNING,
        "position_mm=(x, y, 0.0), came_from_mm=here[:2])",
        "position_mm=(x, y, 0.0))",
    ),
    Mutation(
        "Im Probelauf zählt das Werkzeug des Programms, nicht das in der Spindel",
        RECORDER,
        "held=in_spindle if start.is_z_held else None)",
        "held=None)",
    ),
    Mutation(
        "Im Probelauf zählen nur die Fahrten, die auch das Programm ganz oben macht",
        WHEREABOUTS,
        "        if is_sideways and self._held is not None:\n",
        "        if is_sideways and self._held is not None and begins_on_top:\n",
    ),
    Mutation(
        "Was das Programm selbst ganz oben fährt, hält niemand gegen hohe Teile",
        WHEREABOUTS,
        "        elif is_sideways and begins_on_top and ends_on_top:\n",
        "        elif False:\n",
    ),
    Mutation(
        "In einem Bogen ganz oben zählt nur sein Anfang",
        WHEREABOUTS,
        "            there = (x, y, -tool.length_mm)\n",
        "            there = (x, y, 0.0)\n",
    ),
    Mutation(
        "Nach dem bestätigten Lauf fragt der Dialog noch einmal nach dem hohen Teil",
        WHEREABOUTS,
        "            if place is None or is_replaced or self._known.is_free(leg):\n",
        "            if place is None or is_replaced:\n",
    ),
    Mutation(
        "Ganz oben genügt es nicht, höher zu sein als das Teil",
        WHEREABOUTS,
        "        if leg.lowest_mm >= height_mm - LOWER_MM:\n            return\n"
        "        if leg.within(place.reach",
        "        if leg.within(place.reach",
    ),
    Mutation(
        "Ist Z noch nie genullt, gilt die Spindelnase als Oberkante des Teils",
        WHEREABOUTS,
        "    return zero[2] <= max(patch.most_mm for patch in cuts) + _SAME_MM\n",
        "    return True\n",
    ),
    Mutation(
        "Kommt nur der kurze Fräser über das Teil, weiß niemand, wie hoch es ist",
        WHEREABOUTS,
        "    return zero[2] <= max(patch.most_mm for patch in cuts) + _SAME_MM\n",
        "    return zero[2] <= min(patch.most_mm for patch in cuts) + _SAME_MM\n",
    ),
    Mutation(
        "Fräst der lange an derselben Stelle weiter, weiß niemand mehr, wie hoch das Teil ist",
        WHEREABOUTS,
        "        self.most_mm = max(self.most_mm, other.most_mm)\n",
        "        self.most_mm = min(self.most_mm, other.most_mm)\n",
    ),
    Mutation(
        "Fräst danach der lange daran, gilt die genullte Oberkante nicht mehr",
        WORK_PLACE,
        "            is_zero_reached=self.is_zero_reached or other.is_zero_reached,\n",
        "            is_zero_reached=self.is_zero_reached,\n",
    ),
    Mutation(
        "Wer nur X nullt, hat damit auch gezeigt, wie hoch das Teil ist",
        WORK_PLACE,
        "            is_zero_reached=is_top,\n",
        "",
    ),
    Mutation(
        "Wer nach Z noch X nullt, vergisst, wie hoch das Teil ist",
        WORK_PLACE,
        "                is_zero_reached=known.is_zero_reached,\n",
        "",
    ),
    Mutation(
        "Ganz oben fährt ein langer Fräser ohne Frage durch das Teil aus demselben Programm",
        WHEREABOUTS,
        "            *self._meets_its_own_at_the_top(sites),\n",
        "",
    ),
    Mutation(
        "Im Probelauf reicht der lange Fräser ohne Frage in das Teil dieses Programms",
        WHEREABOUTS,
        "                crossings = [(first.since, Leg(first.line, at, at, "
        "self._held.diameter_mm / 2))]\n",
        "                crossings = []\n",
    ),
    Mutation(
        "Ging es einmal gut, fragt ganz oben niemand mehr nach dem eigenen Teil",
        WHEREABOUTS,
        "            is_own = any(other.is_at(site) for site, _ in own)\n",
        "            is_own = False\n",
    ),
    Mutation(
        "Das eigene Teil nennt der Dialog ganz oben eine fremde Stelle",
        WHEREABOUTS,
        "part.meeting_at_the_top(leg, part.place, is_own=True)",
        "part.meeting_at_the_top(leg, part.place, is_own=False)",
    ),
    Mutation(
        "Ragt das eigene Teil so hoch, rät der Dialog, es wegzunehmen",
        PROGRAM_CHECK,
        '    if first.is_own:\n        where, is_there = "über das Teil',
        '    if False:\n        where, is_there = "über das Teil',
    ),
    Mutation(
        "Dasselbe Teil zählt zweimal, wenn es genullt und gefräst ist",
        PROGRAM_CHECK,
        '_count(len(parts) - 1)}." if len(parts) > 1',
        '_count(len(met) - 1)}." if len(met) > 1',
    ),
    Mutation(
        "120 mm neben dem genullten Teil heißt es „über eine Stelle, an der jemand genullt hat“",
        PROGRAM_CHECK,
        "        elif place.is_outlined:\n            where = ",
        "        elif True:\n            where = ",
    ),
    Mutation(
        "Reicht der Fräser ins eigene Teil, rät der Dialog, außen herumzufahren",
        RUN_BEGINNING,
        "        if any(meeting.is_own for meeting in on_the_way):\n",
        "        if False:\n",
    ),
    Mutation(
        "„Sicher anfahren“ gilt auch, wenn der erste Schnitt 1 mm daneben läge",
        RUN_BEGINNING,
        "_SAME_PLACE_MM: Final = 0.01\n",
        "_SAME_PLACE_MM: Final = 1.0\n",
    ),
    Mutation(
        "Liegt ein späterer Schnitt nach „Sicher anfahren“ woanders, merkt es niemand",
        RUN_BEGINNING,
        "    return mine.are_same_as(theirs)\n",
        "    return True\n",
    ),
    Mutation(
        "Dass ein Schnitt weiter links und einer weiter rechts liegt, hebt sich auf",
        CUTS,
        "            *(sum(map(mul, axis, axis)) for axis in axes),\n",
        "            *(0.0 for _ in axes),\n",
    ),
    Mutation(
        "In welcher Reihenfolge geschnitten wird, ist gleichgültig",
        CUTS,
        "            *(sum(map(mul, axis, remaining)) for axis in axes),\n",
        "            *(0.0 for _ in axes),\n",
    ),
    Mutation(
        "Steht das Werkzeug schon über dem ersten Schnitt, heißt es, das Programm zähle von dort",
        CUTS,
        "            found.append(sums)\n",
        "            pass\n",
    ),
    Mutation(
        "Fahrten zur Seite vor dem ersten Schnitt dürfen sich unterscheiden",
        CUTS,
        "            if any(abs(one - at) > _SAME_MM for one, at in "
        "zip(point, self.place, strict=False)):\n                break\n",
        "",
    ),
    Mutation(
        "Wer am Ende an den Anfang zurückfährt, darf nicht sicher anfahren",
        RECORDER,
        '            if path.motion == "feed":\n                # Die erste Stelle',
        "            if True:\n                # Die erste Stelle",
    ),
    Mutation(
        "Verglichen wird nur, wo ein Schnitt endet, und nicht, wo er beginnt",
        RECORDER,
        '                if before != "feed" and leads_sideways(',
        "                if False and leads_sideways(",
    ),
    Mutation(
        "Geht es gerade hinab, zählt auch, von wie hoch",
        RECORDER,
        '                if before != "feed" and leads_sideways(',
        '                if before != "feed" or leads_sideways(',
    ),
    Mutation(
        "Wo ein Programm tastet, vergleicht niemand",
        CUTS,
        "    places.extend(searches)\n",
        "",
    ),
    Mutation(
        "Wo eine Suche zur Seite beginnt, vergleicht niemand",
        RECORDER,
        "(*start, *end) if leads_sideways(start, end) else end",
        "end",
    ),
    Mutation(
        "Tastet es gerade hinab, zählt auch, von wie hoch",
        RECORDER,
        "(*start, *end) if leads_sideways(start, end) else end",
        "(*start, *end)",
    ),
    Mutation(
        "Steht Z schon ganz oben, gilt „G53 G0 Z0“ als Höhe vom Start",
        RECORDER,
        "                if counts and not self._zero_height.is_placed_in_the_machine:\n",
        "                if counts:\n",
    ),
    Mutation(
        "Ein „G92“ mitten im Programm sieht nach „Sicher anfahren“ aus wie eines am Start",
        PROGRAM_RUNNER,
        "                result = replace(result, "
        "zero_from_start_line=from_here.zero_from_start_line)\n",
        "                pass\n",
    ),
    Mutation(
        "Vielleicht steckt noch der Taster, und der Probelauf fährt trotzdem",
        PROGRAM_CHECK,
        "    if not situation.may_hold_the_probe:\n",
        "    if situation.in_spindle != situation.probe_tool:\n",
    ),
    Mutation(
        "Eine Suche in die Luft setzt im Probelauf einen falschen Nullpunkt",
        PROGRAM_RUNNER,
        "            if (refusal := why_no_dry_run(probes)) is not None:\n",
        "            if (refusal := why_no_dry_run(None)) is not None:\n",
    ),
    Mutation(
        "Ohne Vorschau merkt niemand, dass ein Programm im Probelauf antastet",
        PROGRAM_RUNNER,
        "                else line_that_probes(copy.content)\n",
        "                else None\n",
    ),
    Mutation(
        "Als erster Schnitt gilt der tiefste",
        WHEREABOUTS,
        "min(cuts, key=lambda one: one[1].since)",
        "min(cuts, key=lambda one: one[1].lowest_mm)",
    ),
    Mutation(
        "Wächst eine Stelle zusammen, beginnt sie dort, wo sie aufhört",
        WHEREABOUTS,
        "        if other.since < self.since:\n            self.begins_at",
        "        if other.since > self.since:\n            self.begins_at",
    ),
    Mutation(
        "Der erste Schnitt liegt am Ende der Rampe",
        WHEREABOUTS,
        "patch.line, patch.begins_at, patch.at = line, begin, at\n",
        "patch.line, patch.begins_at, patch.at = line, end, at\n",
    ),
    Mutation(
        "Wo der erste Schnitt liegt, hängt davon ab, woher das Werkzeug kommt",
        WHEREABOUTS,
        "min([first.lowest_mm, *here])",
        "first.lowest_mm",
    ),
    Mutation(
        "Nur wer X nullt, legt auch die Höhe fest",
        RECORDER,
        '                if letter == "z":\n                    self._zero_height_line',
        '                if letter == "x":\n                    self._zero_height_line',
    ),
    Mutation(
        "Der Einrichtbetrieb bleibt an, auch wenn ihn jemand vergessen hat",
        SETUP_MODE,
        "UNUSED_AFTER_SECONDS: Final = 300.0",
        "UNUSED_AFTER_SECONDS: Final = 300_000.0",
    ),
    Mutation(
        "Eine langsame Achse bekommt im Einrichtbetrieb mehr, als sie kann",
        SETUP_MODE,
        "        return min(FASTEST_MM_PER_SECOND, self._fastest_mm_s[joint])\n",
        "        return FASTEST_MM_PER_SECOND\n",
    ),
    Mutation(
        "Ein Schritt, den LinuxCNC wegließ, gilt als gefahren",
        SETUP_MODE,
        "        if abs(driver.stat.joint_position[joint] - target) > _TOLERANCE_MM:\n",
        "        if False:\n",
    ),
    Mutation(
        "Im Einrichtbetrieb fährt minus nach plus",
        SETUP_MODE,
        '        sign = 1.0 if direction == "plus" else -1.0\n',
        "        sign = 1.0\n",
    ),
    Mutation(
        "Ein Schritt zählt nicht als Benutzung: Mitten im Einrichten ist nach fünf Minuten Schluss",
        SETUP_MODE,
        "        self._used_at, self._moving = driver.clock(), axis\n",
        "        self._moving = axis\n",
    ),
    Mutation(
        "Der Weg im Einrichtbetrieb zählt ab Maschinennull statt ab dem Einschalten",
        SETUP_MODE,
        "        self._began_at = self._places()\n",
        "        self._began_at = (0.0,) * len(AXES)\n",
    ),
    Mutation(
        "Ohne Referenz fährt im Einrichtbetrieb nichts: LinuxCNC bleibt im Achsbetrieb",
        SETUP_MODE,
        "    if driver.now.teleop:\n",
        "    if False:\n",
    ),
    Mutation(
        "Schwingt die Karte nach, sieht es aus, als führe die Achse zurück",
        SETUP_MODE,
        "self._driver.stat.joint_position[: len(AXES)]",
        "self._driver.stat.joint_actual_position[: len(AXES)]",
    ),
    Mutation(
        "Mit laufender Spindel beginnt der Einrichtbetrieb",
        OPERATIONS,
        '_NEEDS_A_RESTING_SPINDLE = frozenset({"setup.enter", "spindle.try"})',
        '_NEEDS_A_RESTING_SPINDLE = frozenset({"spindle.try"})',
    ),
    Mutation(
        "Ein „Stopp“ lässt den Einrichtbetrieb an",
        OPERATIONS,
        "        self._jogs.forget()\n        self._setup.end()\n",
        "        self._jogs.forget()\n",
    ),
    Mutation(
        "Nach fünf Minuten geht der Einrichtbetrieb nicht aus",
        OPERATIONS,
        "        elif self._setup.is_forgotten and self._operation is None:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Beim Ausschalten bleibt der Einrichtbetrieb stehen und gilt nach dem Einschalten weiter",
        OPERATIONS,
        "            self._dry_run.let_go()\n            self._setup.end()\n",
        "            self._dry_run.let_go()\n",
    ),
    Mutation(
        "Nach einer Referenzfahrt im Einrichtbetrieb fährt noch ein Schritt ohne Grenze",
        OPERATIONS,
        "        self._setup.end()\n        yield from into_joint_mode(driver)\n",
        "        yield from into_joint_mode(driver)\n",
    ),
    Mutation(
        "Mit gedrücktem Taster fährt ein Schritt im Einrichtbetrieb tiefer in das Teil",
        OPERATIONS,
        '_JOGS = frozenset({"jog.start", "jog.increment", "setup.step"})',
        '_JOGS = frozenset({"jog.start", "jog.increment"})',
    ),
    Mutation(
        "Im Einrichtbetrieb stellt sich LinuxCNC nach jedem Schritt zurück in den Achsbetrieb",
        OPERATIONS,
        "        if not driver.settled or not driver.powered or self._setup.is_on:\n",
        "        if not driver.settled or not driver.powered:\n",
    ),
    Mutation(
        "Ein Schritt geht auch ohne Einrichtbetrieb",
        STATE_MACHINE,
        '    "setup.step": CommandRule(frozenset({"setup"})),\n',
        '    "setup.step": CommandRule(frozenset({"setup", "idle"})),\n',
    ),
    Mutation(
        "Der Einrichtbetrieb beginnt mitten im Programm",
        STATE_MACHINE,
        '    "setup.enter": CommandRule(_IDLE),\n',
        '    "setup.enter": CommandRule(_POWERED),\n',
    ),
    Mutation(
        "Im Einrichtbetrieb heißt die Maschine bereit",
        ACTIVITY,
        '    if setup:\n        return "setup"\n',
        "",
    ),
    Mutation(
        "Mit unbekannter Drehrichtung fährt die Achse 5 mm statt 1 mm",
        OPERATIONS,
        "        goes_all_the_way = is_proven and ",
        "        goes_all_the_way = ",
    ),
    Mutation(
        "Parken geht, obwohl niemand weiß, was in der Spindel steckt",
        OPERATIONS,
        "        if not self._tool_change.is_told or self._tool_change.aborted is not None:\n"
        '            text = f"Es steht nicht fest, was in der Spindel steckt.',
        '        if False:\n            text = f"Es steht nicht fest, was in der Spindel steckt.',
    ),
    Mutation(
        "Nach einem abgebrochenen Werkzeugwechsel gilt zum Parken, was vorher steckte",
        OPERATIONS,
        "        if not self._tool_change.is_told or self._tool_change.aborted is not None:\n"
        '            text = f"Es steht',
        '        if not self._tool_change.is_told:\n            text = f"Es steht',
    ),
    Mutation(
        "Beim Parken fährt Z nicht zuerst nach oben",
        OPERATIONS,
        "        yield from self._go(UP, {2: 0.0})\n",
        "",
    ),
    Mutation(
        "Beim Parken fährt Z hinab, während die Spindel noch ausläuft",
        OPERATIONS,
        '        while not self._spindle_has_come_to_rest(params["spindle_coasts_s"]):\n'
        "            yield\n",
        "",
    ),
    Mutation(
        "Beim Parken bleibt die Spindel an",
        OPERATIONS,
        '        yield from self._enter(f"M5 S{self._resting_speed:.15g}")\n'
        '        yield from self._enter("M9")\n',
        '        yield from self._enter("M9")\n',
    ),
    Mutation(
        "Beim Parken läuft die Kühlung weiter",
        OPERATIONS,
        '        yield from self._enter("M9")\n        # SAFETY: Otherwise inches',
        "        # SAFETY: Otherwise inches",
    ),
    Mutation(
        "Beim Parken gelten die Zoll des Bedieners",
        OPERATIONS,
        "        yield from self._enter(PROGRAM_START_CODES)\n        self._accept_early()\n"
        "        yield from self._go(UP",
        "        self._accept_early()\n        yield from self._go(UP",
    ),
    Mutation(
        "Beim Parken fährt Z im Eilgang hinab",
        OPERATIONS,
        'f"G53 G1 Z{code_number(z)} F{code_number(feed)}"',
        'f"G53 G0 Z{code_number(z)} F{code_number(feed)}"',
    ),
    Mutation(
        "Nach einer misslungenen Fahrt schaltet das Parken trotzdem aus",
        OPERATIONS,
        "            raise OperationError(text, error.reason) from error\n"
        "        if self._operation is not None:\n            self._operation.needs_power = False",
        "            self._report_failure(text)\n        if self._operation is not None:\n"
        "            self._operation.needs_power = False",
    ),
    Mutation(
        "Ob die Achse beim Parken ankam, prüft niemand",
        OPERATIONS,
        "            if abs(position[index] - place) > _TOLERANCE_MM:\n"
        '                raise OperationError(f"{AXES[index].upper()} ist nicht angekommen.")\n',
        "            pass\n",
    ),
    Mutation(
        "Nach dem Parken bleibt die Maschine an",
        OPERATIONS,
        '        yield from self._halt(switch_off=True)\n        self._event("parked"',
        '        self._event("parked"',
    ),
    Mutation(
        "Parken lässt sich auch ohne Referenz verlangen",
        STATE_MACHINE,
        '"machine.park_and_disable": CommandRule(_IDLE, requires_homed=True)',
        '"machine.park_and_disable": CommandRule(_IDLE)',
    ),
    Mutation(
        "Eine Parkstelle außerhalb des Verfahrwegs gilt",
        PROFILE_CHECK,
        "        if value is not None and not axis.travel_min_mm <= value <= "
        'axis.travel_max_mm:\n            yield ProfileIssue(\n                f"parking.',
        '        if False:\n            yield ProfileIssue(\n                f"parking.',
    ),
    Mutation(
        "Wer weiß, dass Z absinkt, wird nicht mehr gewarnt",
        PROFILE_CHECK,
        "    if z.holds_without_power is False:\n",
        "    if False:\n",
    ),
    Mutation(
        "Auch wer nachgemessen hat, dass Z hält, wird weiter gewarnt",
        PROFILE_CHECK,
        "    elif z.holds_without_power is None and z.drive",
        "    elif z.drive",
    ),
    Mutation(
        "Auch an X lässt sich eintragen, dass sie ohne Strom absinkt",
        PROFILE_CHECK,
        "        if profile.axes[name].holds_without_power is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine Spindelprobe kehrt die auslaufende Spindel um",
        OPERATIONS,
        '        elif name == "spindle.try" and not '
        'self._spindle_has_come_to_rest(params["coasts_s"]):\n',
        "        elif False:\n",
    ),
    Mutation(
        "Nach der Probe läuft die Spindel weiter",
        OPERATIONS,
        '            yield\n        yield from self._enter(f"M5 S{self._resting_speed:.15g}")\n'
        "        yield from self._driver.until_settled()\n",
        "            yield\n",
    ),
    Mutation(
        "Die Spindel läuft zur Probe immer rechts herum",
        OPERATIONS,
        "{'M3' if direction == 'cw' else 'M4'} S",
        "M3 S",
    ),
    Mutation(
        "Mit Werkzeug in der Spindel läuft sie zur Probe",
        SETUP_COMMANDS,
        "        if basis.start.tool or not basis.tool_told or basis.aborted_change is not None:\n",
        "        if not basis.tool_told or basis.aborted_change is not None:\n",
    ),
    Mutation(
        "Zur Probe läuft die Spindel, obwohl niemand weiß, ob etwas darin steckt",
        SETUP_COMMANDS,
        "        if basis.start.tool or not basis.tool_told or basis.aborted_change is not None:\n",
        "        if basis.start.tool:\n",
    ),
    Mutation(
        "Die Probe endet, bevor die Spindel ihre Drehzahl haben kann",
        SETUP_COMMANDS,
        '            "seconds": ramp + _TRIES_THE_SPINDLE_FOR_SECONDS,\n',
        '            "seconds": _TRIES_THE_SPINDLE_FOR_SECONDS,\n',
    ),
    Mutation(
        "Der Einrichtbetrieb beginnt mit ungeprüften Antrieben",
        SETUP_COMMANDS,
        '                self.proofs.require(BEFORE_SETUP, "Der Einrichtbetrieb")\n',
        "",
    ),
    Mutation(
        "Ein Schritt über den Verfahrweg fällt still weg",
        SETUP_COMMANDS,
        "                self._stay_within_the_travel(params)\n",
        "",
    ),
    Mutation(
        "Ohne Referenz ist jeder Schritt am Rand gesperrt",
        SETUP_COMMANDS,
        "        if not self._control.read_state().homed.get(axis):\n            return\n",
        "",
    ),
    Mutation(
        "Geht ein Gerät verloren, bleibt sein Einrichtbetrieb an",
        SETUP_COMMANDS,
        "        was_in_setup = client_id in self._in_setup\n",
        "        was_in_setup = False\n",
    ),
    Mutation(
        "Z fährt zum Parken schneller, als sie laut Profil darf",
        SETUP_COMMANDS,
        '            "down_mm_min": min(_PARKS_WITH_MM_MIN, '
        'self._profile.axes["z"].max_velocity_mm_min),\n',
        '            "down_mm_min": _PARKS_WITH_MM_MIN,\n',
    ),
    Mutation(
        "Ein fehlgeschlagener Jog-Stopp lässt den Einrichtbetrieb an",
        COMMANDS,
        '                _LOGGER.error("%s für einen getrennten Client ist '
        'gescheitert: %s", name, error)\n',
        '                _LOGGER.error("%s für einen getrennten Client ist '
        'gescheitert: %s", name, error)\n                return\n',
    ),
    Mutation(
        "Kein Programmstart fragt nach fehlenden Nachweisen",
        COMMANDS,
        "            lambda: self.setup.proofs.missing_for_programs,\n",
        "",
    ),
    Mutation(
        "Die fehlenden Nachweise kommen in der Startprüfung nicht an",
        PROGRAM_RUNNER,
        "                    missing_proofs=self._missing_proofs(),\n",
        "",
    ),
    Mutation(
        "Im Simulator verlangt das Einschalten Nachweise",
        PROOF_RECORD,
        "        return self._profile.has_card and self._profile.obstacle is None\n",
        "        return self._profile.obstacle is None\n",
    ),
    Mutation(
        "An einer Karte ist ohne Nachweis nichts gesperrt",
        PROOF_RECORD,
        "        return self._profile.has_card and self._profile.obstacle is None\n",
        "        return False\n",
    ),
    Mutation(
        "Zum Einschalten genügen Karte und Not-Aus, die Endschalter prüft niemand",
        PROOF_RECORD,
        '= ("card", "estop", "switches")\n"""Ohne',
        '= ("card", "estop")\n"""Ohne',
    ),
    Mutation(
        "Der Einrichtbetrieb fragt nicht nach den Antrieben",
        PROOF_RECORD,
        '= (*BEFORE_POWER, "drives")',
        "= (*BEFORE_POWER,)",
    ),
    Mutation(
        "Ein fehlender Taster hält jeden Programmstart auf",
        PROOF_RECORD,
        'for page in PAGES if page != "probes" and self._is_open(page))',
        "for page in PAGES if self._is_open(page))",
    ),
    Mutation(
        "Schalter prüft jemand mit eingeschalteter Maschine",
        PROOF_RECORD,
        "        if page in _WITHOUT_POWER and not view.is_off:\n",
        "        if False:\n",
    ),
    Mutation(
        "Wird mitten im Prüfen der Schalter eingeschaltet, geht es einfach weiter",
        PROOF_RECORD,
        "        if run.page in _WITHOUT_POWER and not view.is_off:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein Schalter, der am Ende der Seite ausgelöst bleibt, fällt nicht auf",
        PROOF_RECORD,
        "        if run.watch is None and view is not None:\n"
        "            self._look_once_more(run.page, view)\n",
        "",
    ),
    Mutation(
        "Der erste Blick auf den nächsten Schalter zählt nicht mit",
        PROOF_RECORD,
        "                run.watch.see(view)  # So war es, bevor jemand nach dem "
        "nächsten greift.\n",
        "",
    ),
    Mutation(
        "Ist das Gerät weg, prüft der Service allein weiter",
        PROOF_RECORD,
        "        if run is None or run.client != client:\n            return\n",
        "        if True:\n            return\n",
    ),
    Mutation(
        "Der Abbau irgendeiner Verbindung bricht die Prüfung ab",
        PROOF_RECORD,
        "        if run is None or run.client != client:\n            return\n",
        "        if run is None:\n            return\n",
    ),
    Mutation(
        "Jede Antwort zählt für den Punkt, der gerade dran ist",
        PROOF_RECORD,
        "watch is None or watch.proof != proof_id or run.pause",
        "watch is None or run.pause",
    ),
    Mutation(
        "Übergehen lässt sich alles, auch der Not-Aus",
        PROOF_RECORD,
        "        if not item.can_skip:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein übergangener Draht hält die Seite weiter auf",
        PROOF_RECORD,
        "            self._run.watch.drop(proof_id)\n",
        "            pass\n",
    ),
    Mutation(
        "Was übergangen ist, heißt nachgewiesen",
        PROOF_RECORD,
        '        return "skipped" if proof.is_skipped else "proven"\n',
        '        return "proven"\n',
    ),
    Mutation(
        "Die Karte muss jemand von Hand nachweisen",
        PROOF_RECORD,
        '        if "card" in self._items and self._state("card") != "proven":\n',
        "        if False:\n",
    ),
    Mutation(
        "Der Not-Aus fehlt in der Inbetriebnahme",
        PROOF_ITEMS,
        '        if use.kind == "at_speed":\n            continue\n',
        '        if use.kind in {"at_speed", "estop"}:\n            continue\n',
    ),
    Mutation(
        "Jeder Schalter lässt sich übergehen",
        PROOF_ITEMS,
        '            can_skip=use.kind in {"drive_fault", "spindle_fault"},\n',
        "            can_skip=True,\n",
    ),
    Mutation(
        "Auch der Draht eines Schließers steht in der Liste, und niemand kann ihn prüfen",
        PROOF_ITEMS,
        "        if not watched or not here[0].signal.is_normally_closed:\n",
        "        if not watched:\n",
    ),
    Mutation(
        "Hängen zwei Schalter an einem Eingang, sagt es niemand",
        PROOF_ITEMS,
        "        if others:\n",
        "        if False:\n",
    ),
    Mutation(
        "Mit anderen Pulszeiten gilt der Antrieb weiter als geprüft",
        PROOF_ITEMS,
        '        "times_ns": [times.pulse_ns, times.pause_ns, times.dir_setup_ns, '
        "times.dir_hold_ns],\n",
        "",
    ),
    Mutation(
        "Eine Spindel, die nur rechts herum darf, muss links herum laufen",
        PROOF_ITEMS,
        "    if spindle.can_reverse:\n",
        "    if True:\n",
    ),
    Mutation(
        "Im Simulator verlangt die Inbetriebnahme eine Karte",
        PROOF_ITEMS,
        "    if not profile.has_card or profile.obstacle is not None:\n",
        "    if profile.obstacle is not None:\n",
    ),
    Mutation(
        "Nachweise überleben keinen Neustart",
        MACHINE_NOTES,
        "                str(name): Proof.from_document(proof)\n",
        "                str(name): Proof.from_document(proof)\n                if False\n"
        '                else Proof("", None, "")\n',
    ),
    Mutation(
        "Nach dem Neustart heißt Übergangenes nachgewiesen",
        PROOFS,
        '            document.get("is_skipped") is True,\n',
        "            False,\n",
    ),
    Mutation(
        "Freie Klemmen zeigen nie Strom",
        SIMULATOR,
        '                current = inputs.get(f"input-{number:02d}", False)\n',
        "                current = False\n",
    ),
    Mutation(
        "Ein Öffner mit Strom sieht ausgelöst aus",
        SIMULATOR,
        "                current = is_tripped is not None and is_tripped != is_closed\n",
        "                current = bool(is_tripped)\n",
    ),
    Mutation(
        "Den Not-Aus zeigt die Klemme nicht",
        SIMULATOR,
        '            elif here[0].kind == "estop":\n                current = estop_closed\n',
        "",
    ),
    Mutation(
        "Die freien Klemmen liest niemand",
        MESA_HAL,
        "        self._free_terminals()\n",
        "",
    ),
    Mutation(
        "Eine Zahl aus der Vorlage steht im Assistenten wie gemessen",
        PROFILE_TEXT,
        "            _put_in(values, place, None)\n            _unmark(item)\n",
        "            _unmark(item)\n",
    ),
    Mutation(
        "Wer die Klemme nennt, bestätigt den Kontakt daneben mit",
        PROFILE_TEXT,
        "        if any(_is_below(one, place) for one in wanted):\n",
        "        if False:\n",
    ),
    Mutation(
        "Nach dem Ändern steht das TODO noch da",
        PROFILE_TEXT,
        "        if any(_touches(one, place) for one in wanted):\n            _unmark(item)",
        "        if False:\n            _unmark(item)",
    ),
    Mutation(
        "Der Service prüft nicht, was er ins Profil geschrieben hat",
        PROFILE_TEXT,
        "    if not says_the_same or not unmarked <= settled:\n",
        "    if False:\n",
    ),
    Mutation(
        "Mit dem TODO verschwindet auch, was davor stand",
        PROFILE_TEXT,
        "    kept = item.trivia.comment.partition(TODO)[0].rstrip()\n",
        '    kept = ""\n',
    ),
    Mutation(
        "Ein neuer Abschnitt steht unter der Überschrift des nächsten",
        PROFILE_TEXT,
        "    behind = _taken_from_the_end(section)\n",
        "    behind = list[tuple[Any, Item]]()\n",
    ),
    Mutation(
        "Ein TODO ohne Wert daneben fällt niemandem auf",
        PROFILE_TEXT,
        "for number, line in enumerate(lines, start=1) if TODO in line)",
        "for number, line in enumerate(lines, start=1) if False)",
    ),
    Mutation(
        "Ein älteres Profil bleibt nach einer Änderung in der alten Form",
        PROFILE_TEXT,
        "    target, marked = copy.deepcopy(_todays(now)), _marked(document)\n",
        "    target, marked = copy.deepcopy(now), _marked(document)\n",
    ),
    Mutation(
        "Unendlich lässt sich als Verfahrweg eintragen",
        PROFILE_TEXT,
        "    if not all(map(_is_finite, wanted.values())):\n",
        "    if False:\n",
    ),
    Mutation(
        "Ein neues Profil beginnt mit Z null unten",
        PROFILE_TEXT,
        "[axes.z]\ntravel_max_mm = 0.0\n",
        "[axes.z]\ntravel_min_mm = 0.0\n",
    ),
    Mutation(
        "Was an einer Maschine bestätigt ist, gilt auch an der nächsten",
        PROFILE_MANAGER,
        "        if not isinstance(in_force, Mapping) or self.machine_in_force != machine:\n",
        "        if not isinstance(in_force, Mapping):\n",
    ),
    Mutation(
        "Beim Umbenennen kopiert der Service, und der alte Name behält alte Nullpunkte",
        MACHINE_DATA,
        "    place.symlink_to(folder.name)\n",
        "    if folder.exists():\n        shutil.copytree(folder, place)\n    else:\n"
        "        place.mkdir()\n",
    ),
    Mutation(
        "Ein Versuch unter dem neuen Namen verhindert das Umbenennen",
        MACHINE_DATA,
        "    if os.path.lexists(place):\n        place.rename(_free_name(place))",
        "    if False:\n        place.rename(_free_name(place))",
    ),
    Mutation(
        "Eine Maschine nur mit Nachweisen gilt als neu",
        MACHINE_DATA,
        "        return self.tools == 0 and not self.systems and not self.proofs\n",
        "        return self.tools == 0 and not self.systems\n",
    ),
    Mutation(
        "Ohne Antwort nimmt jede neue Maschine die Daten der alten mit",
        PROFILE_MANAGER,
        "        if is_the_same_machine and any(",
        "        if any(",
    ),
    Mutation(
        "Gelingt das Mitnehmen nicht, beginnt die Maschine still bei null",
        PROFILE_MANAGER,
        "                raise ProfileStoreError(\n"
        '                    f"Die Daten der Maschine ließen sich nicht mitnehmen. '
        '{plain_reason(error)}",\n                    reason="internal_error",\n'
        "                ) from error\n",
        "                del error\n",
    ),
    Mutation(
        "Ob es dieselbe Maschine ist, kommt beim Aktivieren nicht an",
        STATUS_STREAM,
        '                is_the_same_machine=order.get("same_machine", False),\n',
        "",
    ),
    Mutation(
        "Die Seiten nennen ein Profil fertig, in dem noch ein TODO steht",
        PROFILE_TEXT,
        "    issues = [still_marked(found.marked_lines)] if found.marked_lines else []\n",
        "    issues = list[ProfileIssue]()\n",
    ),
    Mutation(
        "Mit Unendlich im Profil kann der Browser die Antwort nicht lesen",
        PROFILE_TEXT,
        '            "values": _without_what_json_lacks(self.values),\n',
        '            "values": self.values,\n',
    ),
    Mutation(
        "Was noch fehlt, sagt im Assistenten niemand",
        PROFILE_TEXT,
        "        issues += error.issues\n",
        "        del error\n",
    ),
    Mutation(
        "Wer neu beginnt, bekommt ein ganz leeres Blatt",
        PROFILE_TEXT,
        "    content = EMPTY_PROFILE if text is None else text\n",
        '    content = "" if text is None else text\n',
    ),
    Mutation(
        "Profile ändern darf jeder im Netz",
        STATUS_STREAM,
        """        denied = self._require_profile_access(request)
        if denied is not None:
            return denied
        try:
            order = cast(dict[str, Any], _parse_json(await request.text()))
""",
        """        try:
            order = cast(dict[str, Any], _parse_json(await request.text()))
""",
    ),
    Mutation(
        "Der Maschinenprozess erfährt nicht, welche Achsen auf ihrem Schalter stehen",
        COMMANDS,
        '{**wanted, "owner": client_id}',
        '{"axis": params["axis"], "owner": client_id}',
    ),
    Mutation(
        "Eine Referenzfahrt, die im Service hing, beginnt trotzdem",
        COMMANDS,
        '{**wanted, "owner": client_id}, sent_at)',
        '{**wanted, "owner": client_id})',
    ),
    Mutation(
        "Der Maschinenprozess erfährt nicht, von welchem Gerät eine Referenzfahrt kommt",
        COMMANDS,
        '{**wanted, "owner": client_id}',
        '{**wanted, "owner": "?"}',
    ),
    Mutation(
        "Nach einem Ausfall der Karte sehen ihre Schalter frei aus",
        PROCESS,
        '        if self._chain.condition("card") is False:\n'
        "            raise ControlFailedError(self._why_the_card_is_lost)\n",
        "        pass\n",
    ),
    Mutation(
        "Ohne Antwort der Karte gilt die Steuerung als bereit",
        PROCESS,
        '        if self._chain.condition("card") is False:\n'
        "            return self._why_the_card_is_lost\n",
        "        pass\n",
    ),
    Mutation(
        "Ein verspäteter Takt heißt „die Karte antwortet nicht mehr“",
        PROCESS,
        "return CARD_SILENT if self._chain.card_is_silent else CARD_FAILED",
        "return CARD_SILENT",
    ),
    Mutation(
        "Ein abgezogenes Kabel heißt „die Karte hat sich abgeschaltet“",
        PROCESS,
        "return CARD_SILENT if self._chain.card_is_silent else CARD_FAILED",
        "return CARD_FAILED",
    ),
    Mutation(
        "Ob die Karte noch antwortet, erfährt niemand",
        PINS,
        'return self._notices_silence and bool(self._component["card-silent"])',
        "return False",
    ),
    Mutation(
        "Jedes Gerät fährt im Einrichtbetrieb eines anderen mit",
        SETUP_MODE,
        "        if not self.is_on or owner == self._owner:\n            return None\n",
        "        if True:\n            return None\n",
    ),
    Mutation(
        "Der Abbau einer Verbindung beendet auch den Einrichtbetrieb eines anderen",
        SETUP_MODE,
        "        return mine is not None and owner in (None, mine)\n",
        "        return mine is not None\n",
    ),
    Mutation(
        "Reißt die Verbindung, während der Einrichtbetrieb angeht, bleibt er an",
        SETUP_MODE,
        "        mine = self._owner or self._enters\n",
        "        mine = self._owner\n",
    ),
    Mutation(
        "Der Einrichtbetrieb geht an, obwohl niemand mehr davor steht",
        SETUP_MODE,
        "        if self._enters is None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Wer den Einrichtbetrieb nicht mehr braucht, bekommt ihn nicht aus",
        OPERATIONS,
        '            if self._setup.leaves(params.get("owner")):\n',
        "            if False:\n",
    ),
    Mutation(
        "Ein zweites Gerät fährt einen Schritt, während das erste zusieht",
        OPERATIONS,
        '            against = self._setup.obstacle_to(params.get("owner"))\n',
        "            against = None\n",
    ),
    Mutation(
        "Ein zweites Gerät schickt alle Achsen auf die Referenzfahrt, während jemand einrichtet",
        OPERATIONS,
        '_BELONGS_TO_THE_SETUP_MODE = frozenset({"setup.step", "axis.home"})',
        '_BELONGS_TO_THE_SETUP_MODE = frozenset({"setup.step"})',
    ),
    Mutation(
        "Parken geht auch mit einem zu langen Werkzeug",
        OPERATIONS,
        "        elif number and length_mm > max_tool_mm + _TOLERANCE_MM:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Parken geht mit einem Werkzeug, dessen Länge niemand gemessen hat",
        OPERATIONS,
        "        elif number and length_mm <= 0.0:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Parken geht mit einem Werkzeug, obwohl laut Profil keines stecken darf",
        OPERATIONS,
        "        if number and max_tool_mm <= 0.0:\n",
        "        if False:\n",
    ),
    Mutation(
        "Parken beginnt mit einem Regler auf null, und Z fährt irgendwann später hinab",
        OPERATIONS,
        "            if factor <= 0.0:\n",
        "            if False:\n",
    ),
    Mutation(
        "Nach einer Parkstelle bei X 0 fährt niemand",
        OPERATIONS,
        '        if params["x_mm"] is not None:\n',
        '        if params["x_mm"]:\n',
    ),
    Mutation(
        "Kommt Z beim Parken unten nicht an, geht die Maschine trotzdem aus",
        OPERATIONS,
        'code_number(feed)}", {2: z})\n',
        'code_number(feed)}", {})\n',
    ),
    Mutation(
        "Kommt Y beim Parken nicht an, fährt Z trotzdem hinab",
        OPERATIONS,
        "{0: x, 1: y})\n",
        "{0: x})\n",
    ),
    Mutation(
        "Ein Schreibfehler im Namen der Maschine fällt niemandem auf",
        MACHINE_DATA,
        "    if not new.is_new:\n"
        "        return None\n"
        "    return ProfileWarning(\n"
        '        "new_machine",',
        '    if True:\n        return None\n    return ProfileWarning(\n        "new_machine",',
    ),
    Mutation(
        "Wer zu einer Maschine zurückkehrt, bestätigt, dass dort nichts ist",
        MACHINE_DATA,
        "    if not new.is_new:\n"
        "        return None\n"
        "    return ProfileWarning(\n"
        '        "new_machine",',
        '    return ProfileWarning(\n        "new_machine",',
    ),
    Mutation(
        "Vor dem allerersten Einrichten ist zu bestätigen, dass nichts da ist",
        MACHINE_DATA,
        " or in_force.is_new:\n",
        ":\n",
    ),
    Mutation(
        "Nach dem Simulator ist zu bestätigen, dass an der echten Maschine noch nichts ist",
        MACHINE_DATA,
        "    if new.is_simulated != in_force.is_simulated or in_force.is_new:\n",
        "    if in_force.is_new:\n",
    ),
    Mutation(
        "Eine neue Maschine mit einem früheren Namen beginnt mit fremden Nachweisen, "
        "und niemand sagt es",
        MACHINE_DATA,
        "new.folder == in_force.folder and new.name != in_force.name:",
        "False:",
    ),
    Mutation(
        "Zur Probe läuft die Spindel schneller, als sie laut Profil darf",
        SETUP_COMMANDS,
        "        if not spindle.rpm_min <= rpm <= spindle.rpm_max:\n",
        "        if False:\n",
    ),
    Mutation(
        "Wer bei einer Spindel am Relais 1000 verlangt, bekommt die volle Drehzahl",
        SETUP_COMMANDS,
        "        if not spindle.has_speeds and rpm != spindle.rpm_max:\n",
        "        if False:\n",
    ),
    Mutation(
        "An einer Karte schaltet die Maschine ein, bevor Not-Aus und Endschalter geprüft sind",
        SETUP_COMMANDS,
        "        self.proofs.require(BEFORE_POWER, what)\n",
        "",
    ),
    Mutation(
        "Ein zweites Gerät schaltet ein, während jemand Drähte abzieht",
        SETUP_COMMANDS,
        "        self.proofs.require_nobody_inside(what)\n",
        "",
    ),
    Mutation(
        "Jede Drehrichtung gilt als nachgewiesen",
        SETUP_COMMANDS,
        '                is_proven = params["axis"] not in self.proofs.unproven_axes\n',
        "                is_proven = True\n",
    ),
    Mutation(
        "Eine Seite der Inbetriebnahme beginnt mit ausgefallener Steuerung",
        SETUP_COMMANDS,
        "                if reason is not None:\n"
        "                    raise CommandRejectedError(reason)\n",
        "                if False:\n                    raise CommandRejectedError(reason)\n",
    ),
    Mutation(
        "Während die Maschine einschaltet, darf jemand an die Drähte",
        SETUP_COMMANDS,
        "if self._switching_on or (view is not None and view.moving is not None):",
        "if view is not None and view.moving is not None:",
    ),
    Mutation(
        "Während eine Achse noch fährt, beginnt schon der nächste Nachweis",
        SETUP_COMMANDS,
        "if self._switching_on or (view is not None and view.moving is not None):",
        "if self._switching_on:",
    ),
    Mutation(
        "Nach einem abgelehnten Einschalten darf niemand mehr etwas prüfen",
        SETUP_COMMANDS,
        "        finally:\n            self._switching_on -= 1\n",
        "        finally:\n            pass\n",
    ),
    Mutation(
        "Jeder Ausfall der Steuerung gilt als abgezogenes Kabel",
        SETUP_COMMANDS,
        "        return failure is not None and failure.cause == CARD_SILENT\n",
        "        return failure is not None\n",
    ),
    Mutation(
        "Ein zweites Gerät beendet, was das erste prüft",
        PROOF_RECORD,
        "        if run.client is not None:\n            self.require_same_device(client)\n",
        "",
    ),
    Mutation(
        "Die Nummer von der Taste kommt beim Nachweis nicht an",
        SETUP_COMMANDS,
        '                    terminal=params.get("terminal"),\n',
        "",
    ),
    Mutation(
        "Eine Referenz gibt es ohne jeden Nachweis",
        COMMANDS,
        "        self.setup.proofs.require_for_homing(moving)\n",
        "",
    ),
    Mutation(
        "Mit anderer Umkehr bleibt die Drehrichtung nachgewiesen",
        PROOF_ITEMS,
        "    return {**_motor(profile, axis), **({} if drive is None else "
        '{"reverse": drive.reverse})}\n',
        "    return _motor(profile, axis)\n",
    ),
    Mutation(
        "Mit anderem Maßstab bleibt er nachgewiesen",
        PROOF_ITEMS,
        '    scale = {} if drive is None else {"steps_per_mm": drive.steps_per_mm}\n',
        "    scale: dict[str, object] = {}\n",
    ),
    Mutation(
        "Wer den Referenzschalter umklemmt, muss die Referenz nicht noch einmal zeigen",
        PROOF_ITEMS,
        '            "home": None if home is None else [home.input, home.contact],\n',
        "",
    ),
    Mutation(
        "Mit anderer Suchrichtung bleibt die Referenz nachgewiesen",
        PROOF_ITEMS,
        '            "direction": homing.direction,\n',
        "",
    ),
    Mutation(
        "Wie weit eine Achse vom Schalter wegfährt, ändert am Nachweis nichts",
        PROOF_ITEMS,
        '            "backoff_mm": homing.backoff_mm,\n',
        "",
    ),
    Mutation(
        "Mit anderer Freigabeklemme bleibt die Spindel nachgewiesen",
        PROOF_ITEMS,
        '        "enable": spindle.enable,\n',
        "",
    ),
    Mutation(
        "Mit anderer Klemme für links bleibt der Linkslauf nachgewiesen",
        PROOF_ITEMS,
        '            {**basis, "reverse": spindle.reverse},\n',
        "            basis,\n",
    ),
    Mutation(
        "Mit anderer Freigabe gilt weiter, dass Z ohne Strom hält",
        PROOF_ITEMS,
        '            "enable": None if z.drive.enable is None else asdict(z.drive.enable),\n',
        "",
    ),
    Mutation(
        "Widerspricht das Profil der Messung, gilt „Z ohne Strom“ trotzdem",
        PROOF_ITEMS,
        "        if z.holds_without_power is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "X und Y fahren zu ihren Enden, bevor Z oben ist",
        PROOF_ITEMS,
        '        return axis != "z", number, AXES.index(axis)\n',
        '        return axis == "z", number, AXES.index(axis)\n',
    ),
    Mutation(
        "Z steht nach der Fahrt auf ihre Schalter unten",
        PROOF_ITEMS,
        '    for kind, side in ((away, away), ("home", at), (at, at)):\n',
        '    for kind, side in ((at, at), ("home", at), (away, away)):\n',
    ),
    Mutation(
        "Wo der Referenzschalter sitzt, zeigt niemand",
        PROOF_ITEMS,
        'for kind, side in ((away, away), ("home", at), (at, at)):',
        "for kind, side in ((away, away), (at, at)):",
    ),
    Mutation(
        "Ein Schalter für beides ist zweimal anzufahren",
        PROOF_ITEMS,
        '(kind == "home" and home is not None and home.input in limits)',
        "False",
    ),
    Mutation(
        "Sucht die Achse andersherum, sitzt ihr Referenzschalter trotzdem nachweislich richtig",
        PROOF_ITEMS,
        '            basis["searches"] = _WAYS[side]\n',
        "",
    ),
    Mutation(
        "Der Bildschirm nennt bei einem Endschalter das falsche Ende",
        PROOF_ITEMS,
        '        return "min" if use.side == "min" else "max"\n',
        '        return "max" if use.side == "min" else "min"\n',
    ),
    Mutation(
        "Ein Endschalter ist nachgewiesen, auch wenn er an einer anderen Klemme hängt",
        PROOF_ITEMS,
        '        basis = {**_turns(profile, axis), "switch": [number, signal.contact]}\n',
        "        basis = _turns(profile, axis)\n",
    ),
    Mutation(
        "Ein Nachweis gilt auch nach dem Umklemmen weiter",
        PROOF_RECORD,
        "        if not proof.fits(item.basis):\n",
        "        if False:\n",
    ),
    Mutation(
        "Was im Profil anders heißt als beim Nachweis, macht nichts",
        PROOFS,
        "return all(name in self.basis and self.basis[name] == basis[name] for name in basis)",
        "return all(name in self.basis for name in basis)",
    ),
    Mutation(
        "Ein veralteter Nachweis hält nichts auf",
        PROOF_RECORD,
        'return self._state(item.id) in {"open", "outdated"}',
        'return self._state(item.id) == "open"',
    ),
    Mutation(
        "Jede Seite geht auf, auch wenn davor etwas fehlt",
        PROOF_RECORD,
        "        if earlier is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Hat sich die Drehrichtung als falsch gezeigt, geht es auf der Seite danach weiter",
        PROOF_RECORD,
        "if run.page in _IN_A_ROW and self._open_before(run.page) is None:",
        "if run.page in _IN_A_ROW:",
    ),
    Mutation(
        "Den Maßstab misst jemand mit dem Spiel der Spindel darin",
        PROOF_RECORD,
        "abs(came_from_mm) < LEAD_IN_MM - ROUNDING_MM",
        "came_from_mm == 0.0",
    ),
    Mutation(
        "Nach dem Umkehren zählt der ganze Weg als Vorlauf",
        PROOF_RECORD,
        "way if has_turned_back else self._ways[axis] + way",
        "self._ways[axis] + way",
    ),
    Mutation(
        "Nach dem Ausschalten gilt noch, woher die Achse zuletzt kam",
        PROOF_RECORD,
        "            self._ways = dict.fromkeys(AXES, 0.0)",
        "            pass",
    ),
    Mutation(
        "Nach jedem Schalter muss jemand den nächsten von Hand aufrufen",
        PROOF_RECORD,
        'frozenset[Page]({"switches", "homing", "probes"})\n"""Hier',
        'frozenset[Page]()\n"""Hier',
    ),
    Mutation(
        "Ein Schritt gleich nach dem Beginn fehlt im Maßstab",
        PROOF_RECORD,
        "            watch.see(view)\n        if proof_id is not None:\n",
        "            pass\n        if proof_id is not None:\n",
    ),
    Mutation(
        "Im Protokoll fehlt, wer etwas nachgewiesen hat",
        PROOF_RECORD,
        "proof=item.id, by=by, basis=basis)",
        "proof=item.id, basis=basis)",
    ),
    Mutation(
        "Der Bildschirm erfährt nicht, dass sich an den Nachweisen etwas geändert hat",
        PROOF_RECORD,
        'corrections=corrections)\n        self._revision += 1\n        what = "übergangen"',
        'corrections=corrections)\n        what = "übergangen"',
    ),
    Mutation(
        "Der Bildschirm erfährt nicht, dass etwas zu berichtigen ist",
        PROOF_RECORD,
        'corrections=corrections)\n        self._revision += 1\n        what = "Im Profil',
        'corrections=corrections)\n        what = "Im Profil',
    ),
    Mutation(
        "Eine Berichtigung verschwindet, sobald sie gefunden ist",
        PROOF_RECORD,
        "            corrections[item.id] = Correction(fixes, item.basis)\n",
        "            pass\n",
    ),
    Mutation(
        "Nach „Noch einmal“ gilt das alte Ergebnis weiter",
        PROOF_RECORD,
        "            # old result must not keep the machine released (B-404).\n"
        "            self._correct(item, ())\n",
        "            pass\n",
    ),
    Mutation(
        "Was sich als falsch gezeigt hat, bleibt nachgewiesen",
        PROOF_RECORD,
        "        was_shown = not is_shown and proofs.pop(item.id, None) is not None\n",
        "        was_shown = False\n",
    ),
    Mutation(
        "Gemessen und falsch eingetragen heißt: Z ist noch einmal zu messen",
        PROOF_RECORD,
        "is_shown=proof_id in watch.shown)",
        "is_shown=False)",
    ),
    Mutation(
        "„Weiter prüfen“ springt zu dem zurück, was schon zu berichtigen ist",
        PROOF_RECORD,
        "next((item for item in self._open_items(page) if item.id not in waiting), None)",
        "next(iter(self._open_items(page)), None)",
    ),
    Mutation(
        "Ein Draht ist abzuziehen, obwohl seine Klemme gleich eine andere Aufgabe bekommt",
        PROOF_RECORD,
        "                if _is_a_wire(other) and other.id not in waiting\n",
        "                if _is_a_wire(other)\n",
    ),
    Mutation(
        "Was mit einer Berichtigung anders wird, heißt weiter „offen“",
        PROOF_RECORD,
        "        return {item.id for item in changes} | set(late)\n",
        "        return set(self._corrections)\n",
    ),
    Mutation(
        "Verlangt ist eine Referenzfahrt, die der Service danach ablehnt",
        PROOF_RECORD,
        "        return {item.id for item in changes} | set(late)\n",
        "        return {item.id for item in changes}\n",
    ),
    Mutation(
        "Eine Berichtigung bleibt stehen, auch wenn das Profil schon anders lautet",
        PROOF_RECORD,
        "            and self._items[proof_id].basis == correction.basis\n"
        "            and still_fits(self._profile, correction)\n",
        "",
    ),
    Mutation(
        "Nachgewiesen und trotzdem noch zu berichtigen",
        PROOF_RECORD,
        "        corrections.pop(item.id, None)\n        self._keep(",
        "        self._keep(",
    ),
    Mutation(
        "Eine fertige Seite beginnt von selbst wieder von vorn",
        PROOF_RECORD,
        "            if item is None:\n                text = (",
        "            if item is None:\n"
        "                item = of_the_page[0]\n"
        "            if item is None:\n"
        "                text = (",
    ),
    Mutation(
        "Ein anderes Gerät antwortet für den, der gerade prüft",
        PROOF_RECORD,
        "        if run is None or run.client == client:\n            return\n",
        "        if True:\n            return\n",
    ),
    Mutation(
        "Auch auf den anderen Seiten sperrt eine Prüfung das Einschalten",
        PROOF_RECORD,
        "        if run is not None and run.page in _WITHOUT_POWER:\n",
        "        if run is not None:\n",
    ),
    Mutation(
        "Wer den letzten Punkt einer Seite übergeht, umgeht den letzten Blick",
        PROOF_RECORD,
        "        elif view is not None and not self._is_open(item.page):\n",
        "        elif False:\n",
    ),
    Mutation(
        "Eine Referenz geht ohne geprüfte Antriebe",
        PROOF_RECORD,
        '        self.require(BEFORE_SETUP, "Referenzieren")\n',
        "",
    ),
    Mutation(
        "Eine Referenz geht, solange die Drehrichtung unbekannt ist",
        PROOF_RECORD,
        'item.id.startswith(("direction.", "scale.", "stop."))',
        'item.id.startswith(("scale.", "stop."))',
    ),
    Mutation(
        "Eine Referenz geht mit ungeprüftem Maßstab",
        PROOF_RECORD,
        'item.id.startswith(("direction.", "scale.", "stop."))',
        'item.id.startswith(("direction.", "stop."))',
    ),
    Mutation(
        "Eine Referenz geht, bevor jemand weiß, wo die Schalter sitzen",
        PROOF_RECORD,
        'item.id.startswith(("direction.", "scale.", "stop."))',
        'item.id.startswith(("direction.", "scale."))',
    ),
    Mutation(
        "Was einer Achse fehlt, hält auch jede andere auf",
        PROOF_RECORD,
        "                if item.axis == axis and self._holds_a_reference_up(item)\n",
        "                if self._holds_a_reference_up(item)\n",
    ),
    Mutation(
        "Ein übergangenes Ende gilt als nachgewiesen",
        PROOF_RECORD,
        '                self._state(proof_id) != "proven"\n',
        '                self._state(proof_id) == "open"\n',
    ),
    Mutation(
        "Vom Endschalter weg geht es weit, obwohl niemand weiß, an welchem Ende er sitzt",
        PROOF_RECORD,
        'for proof_id in (f"direction.{axis}", f"stop.{axis}.min", f"stop.{axis}.max")',
        'for proof_id in (f"direction.{axis}",)',
    ),
    Mutation(
        "Nach dem Halt am Endschalter ist gleich die nächste Fahrt verlangt, ohne Strom",
        PROOF_WATCH,
        '    return "switch_on" if view.is_off else step\n',
        "    return step\n",
    ),
    Mutation(
        "Fällt das Kabel aus, bekommt niemand den Nachweis",
        PROOF_INPUTS,
        "        if view.has_lost_the_card:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein Zucken am Schalter genügt als Nachweis",
        PROOF_WATCH,
        "        if self.value is None or now == self._last:\n",
        "        if True:\n",
    ),
    Mutation(
        "Ein Schalter gilt als geprüft, ohne dass er wieder frei wurde",
        PROOF_INPUTS,
        '            if reports.is_over:\n                self.has_shown(f"Eingang',
        '            if True:\n                self.has_shown(f"Eingang',
    ),
    Mutation(
        "Ein Schalter gilt als geprüft, obwohl er von Anfang an ausgelöst war",
        PROOF_INPUTS,
        "counts = self._suspect is None and not self._began_tripped and not reports.is_told",
        "counts = self._suspect is None and not reports.is_told",
    ),
    Mutation(
        "Meldet sich die falsche Klemme, sagt es niemand",
        PROOF_INPUTS,
        "            self._suspect = self.other_terminal = number\n",
        "            self._suspect = number\n",
    ),
    Mutation(
        "An der anderen Klemme bleibt die Kontaktart, auch wenn sie nicht stimmt",
        PROOF_INPUTS,
        "        if contact != self._use.signal.contact:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein Öffner lässt sich als Schließer eintragen, obwohl er richtig gemeldet hat",
        PROOF_INPUTS,
        '        if self.step != "answer" or reports is None:\n',
        "        if reports is None:\n",
    ),
    Mutation(
        "Zwei Schalter zugleich zählen als der verlangte",
        PROOF_INPUTS,
        '        if len(found) > 1:\n            self.hint = f"Zugleich',
        "        if len(found) > 1 and self._mine in found:\n"
        "            return self._mine\n"
        "        if len(found) > 1:\n"
        '            self.hint = f"Zugleich',
    ),
    Mutation(
        "Nach dem falschen Schalter zählt gleich der nächste",
        PROOF_INPUTS,
        "        if suspect is not None and suspect != number:\n",
        "        if False:\n",
    ),
    Mutation(
        "Was nicht zählte, zählt, wenn es jemand lange genug festhält",
        PROOF_INPUTS,
        "        return bool(self.found) and self._told == self.found\n",
        "        return False\n",
    ),
    Mutation(
        "Bleibt einer von zwei Schaltern gedrückt, geht es nie weiter",
        PROOF_INPUTS,
        "self.is_stuck = self.is_told and bool(self.now) and self.now != self.found and rests",
        "self.is_stuck = False",
    ),
    Mutation(
        "Ins Profil kommt eine andere Klemme als die auf der Taste",
        PROOF_INPUTS,
        " or reports is None or terminal != number:\n",
        " or reports is None:\n",
    ),
    Mutation(
        "Ein zu lang gehaltener Schalter weist gleich den nächsten nach",
        PROOF_INPUTS,
        "        if self._found_at not in reports.now:\n            self.is_wrong(*self._found)\n",
        "        if True:\n            self.is_wrong(*self._found)\n",
    ),
    Mutation(
        "Wer den falschen Schalter loslässt, kommt trotzdem nicht weiter",
        PROOF_INPUTS,
        "        if self._found_at not in reports.now:\n            self.is_wrong(*self._found)\n",
        "        if False:\n            self.is_wrong(*self._found)\n",
    ),
    Mutation(
        "Beim Not-Aus genügt ein Druck, den Draht zieht niemand ab",
        PROOF_INPUTS,
        '        self._phase, self.step = "pull", "pull_wire"\n',
        '        self._phase, self.step = "connect", "reconnect"\n',
    ),
    Mutation(
        "Der Draht des Not-Aus zählt, auch wenn sich dabei noch andere melden",
        PROOF_INPUTS,
        "if found is None or self._names_exactly_one(found, again) != self._mine:",
        "if found is None or self._mine not in found:",
    ),
    Mutation(
        "Ein Draht, der mit dem Not-Aus nichts zu tun hat, weist ihn nach",
        PROOF_INPUTS,
        "        if self._has_reacted:\n"
        '            self._phase, self.step = "connect", "reconnect"\n'
        "            return\n",
        "        if True:\n"
        '            self._phase, self.step = "connect", "reconnect"\n'
        "            return\n",
    ),
    Mutation(
        "Läuft ein Antrieb nach dem Not-Aus wieder an, gilt das als Meldung",
        PROOF_INPUTS,
        "            if lasts and self._only_when_opening and flows:\n",
        "            if False:\n",
    ),
    Mutation(
        "Nach dem Umklemmen des Not-Aus ist das neue Profil ungültig",
        PROOF_CORRECTIONS,
        "    known = (*known, *_making_room(profile, known))\n",
        "",
    ),
    Mutation(
        "Dass eine freie Klemme auf den Not-Aus reagiert, sagt niemand",
        PROOF_INPUTS,
        "        if self._has_reacted and unused:\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein Draht gilt als geprüft, ohne dass ihn jemand wieder angeklemmt hat",
        PROOF_INPUTS,
        "            elif not flows:\n                self._was_pulled.add(number)\n",
        "            elif not flows:\n"
        "                self._was_pulled.add(number)\n"
        '                self.shown[item.id] = "Abgezogen."\n',
    ),
    Mutation(
        "Ein Draht, an dem nie Strom floss, gilt als geprüft",
        PROOF_INPUTS,
        "            if not flows and number not in self._was_connected:\n",
        "            if False:\n",
    ),
    Mutation(
        "Nach dem Ausschalten wartet niemand, ob Z langsam sinkt",
        PROOF_AXES,
        "        if seconds < _RESTS_FOR_SECONDS:\n            still",
        "        if False:\n            still",
    ),
    Mutation(
        "Zehn Sekunden genügen für Z ohne Strom",
        PROOF_AXES,
        "_RESTS_FOR_SECONDS: Final = 30.0",
        "_RESTS_FOR_SECONDS: Final = 10.0",
    ),
    Mutation(
        "Ob Z hält, zeigt schon das Ausschalten",
        PROOF_AXES,
        '        elif self.step == "trip" and is_pressed:\n',
        '        elif self.step == "trip":\n',
    ),
    Mutation(
        "Die Zeit zählt weiter, wenn der Not-Aus entriegelt ist",
        PROOF_AXES,
        "        self._pressed_at = None  # Ab jetzt",
        "        self._rested_seconds = 99.0  # Ab jetzt",
    ),
    Mutation(
        "Ein kurz gedrückter Not-Aus genügt für Z ohne Strom",
        PROOF_AXES,
        "        if self._rested_seconds < _RESTS_FOR_SECONDS:\n            self.step",
        "        if False:\n            self.step",
    ),
    Mutation(
        "Sinkt Z um ein Zehntel, heißt es, sie hält",
        PROOF_AXES,
        "        holds = measured_mm <= 0.0\n",
        "        holds = measured_mm <= 0.1\n",
    ),
    Mutation(
        "Was gemessen ist, hält der Nachweis nicht fest",
        PROOF_AXES,
        '        self.measured["holds"] = holds\n',
        "",
    ),
    Mutation(
        "Die Drehrichtung ist nachgewiesen, ohne dass etwas fuhr",
        PROOF_AXES,
        '        if self.step != "answer":\n'
        '            raise NotAskedError(f"Achse {name} ist noch nicht gefahren.")\n',
        "",
    ),
    Mutation(
        "Fährt die Achse verkehrt herum, gilt sie als richtig",
        PROOF_AXES,
        '        if answer == "as_shown":\n            way',
        '        if answer in {"as_shown", "reversed"}:\n            way',
    ),
    Mutation(
        "Die berichtigte Drehrichtung ist dieselbe wie vorher",
        PROOF_AXES,
        "not drive.reverse, drive.reverse, text)",
        "drive.reverse, drive.reverse, text)",
    ),
    Mutation(
        "Gefragt ist nach allen Schritten zusammen, und der Pfeil zeigt woandershin als die Achse",
        PROOF_AXES,
        "        if self._has_stood or way * self._step_mm < 0.0:\n",
        "        if False:\n",
    ),
    Mutation(
        "Zwei Schritte ohne Halt dazwischen gelten als einer, auch hin und zurück",
        PROOF_AXES,
        "        if self._has_stood or way * self._step_mm < 0.0:\n",
        "        if self._has_stood:\n",
    ),
    Mutation(
        "Ein Schritt, der kurz stockt, beginnt von vorn",
        PROOF_AXES,
        "self._has_stood = self._has_stood or view.moving != self._axis",
        "self._has_stood = True",
    ),
    Mutation(
        "Nach „gar nicht“ zählt der Schritt von eben weiter",
        PROOF_AXES,
        '            self._step_mm, self.step = 0.0, "drive"\n',
        "",
    ),
    Mutation(
        "Für den Maßstab genügt ein halber Millimeter",
        PROOF_AXES,
        "SHORTEST_WAY_MM: Final = 5.0",
        "SHORTEST_WAY_MM: Final = 0.5",
    ),
    Mutation(
        "Mit Umkehrspiel gemessen gilt der Maßstab trotzdem",
        PROOF_AXES,
        "            if self._moved_mm * self._sign < self._farthest_mm - ROUNDING_MM:\n",
        "            if False:\n",
    ),
    Mutation(
        "Gegen den Vorlauf gemessen gilt der Maßstab trotzdem",
        PROOF_AXES,
        "        is_far_enough = self._moved_mm * self._sign >= SHORTEST_WAY_MM - "
        "ROUNDING_MM\n"
        "        is_ready = is_far_enough and not self._is_spoiled\n",
        "        is_ready = abs(self._moved_mm) >= SHORTEST_WAY_MM - ROUNDING_MM\n",
    ),
    Mutation(
        "Nach einer Pause im Einrichtbetrieb misst die Uhr einfach weiter",
        PROOF_AXES,
        '            self._spoil("Der Einrichtbetrieb war zwischendurch aus.")\n',
        "            self._from_mm = None\n",
    ),
    Mutation(
        "Zwei Zehntel Vorlauf genügen",
        PROOF_AXES,
        "LEAD_IN_MM: Final = 2.0",
        "LEAD_IN_MM: Final = 0.2",
    ),
    Mutation(
        "Ein Maßstab mit 3 % Fehler gilt als richtig",
        PROOF_AXES,
        "LARGEST_DEVIATION: Final = 0.005",
        "LARGEST_DEVIATION: Final = 0.05",
    ),
    Mutation(
        "Der berichtigte Maßstab verdoppelt den Fehler",
        PROOF_AXES,
        "before * moved / measured_mm",
        "before * measured_mm / moved",
    ),
    Mutation(
        "Der Halt am Endschalter gilt, obwohl die Maschine weiterläuft",
        PROOF_AXES,
        '        if self._kind != "home" and not view.is_off:\n',
        "        if False:\n",
    ),
    Mutation(
        "Geht die Maschine am Endschalter nicht aus, sagt es niemand",
        PROOF_AXES,
        "            if since > _GOES_OFF_WITHIN_SECONDS:\n",
        "            if False:\n",
    ),
    Mutation(
        "Eine Hand am Endschalter genügt, auch wenn die Achse steht",
        PROOF_AXES,
        "        if self._went is None or not self._is_going(view):\n",
        "        if self._went is None:\n",
    ),
    Mutation(
        "Nach der Fahrt auf den Schalter blitzt ein Auftrag auf, der nicht stimmt",
        PROOF_AXES,
        "if self._contradicts is not None or self._hit is not None or self._is_going(view):",
        "if self._contradicts is not None or self._hit is not None:",
    ),
    Mutation(
        "Solange noch nicht feststeht, wer sich gemeldet hat, ist die Achse neu hinzustellen",
        PROOF_AXES,
        "if self._contradicts is not None or self._hit is not None or self._is_going(view):",
        "if self._contradicts is not None:",
    ),
    Mutation(
        "Der Schalter am falschen Ende gilt als richtig",
        PROOF_AXES,
        "        fitting = {kind for kind in now if self._sign_of(kind) == sign}\n",
        "        fitting = set(now)\n",
    ),
    Mutation(
        "Der Referenzschalter gilt auch am falschen Ende als richtig",
        PROOF_AXES,
        'return self._wanted if kind == "home" else _SIGNS[kind]',
        'return 0 if kind == "home" else _SIGNS[kind]',
    ),
    Mutation(
        "Auf dem Weg zum Endschalter zählt schon der Referenzschalter",
        PROOF_AXES,
        '(kind for kind in self._switches if kind != "home" or self._kind == "home")',
        "(kind for kind in self._switches)",
    ),
    Mutation(
        "Ein Referenzschalter hinter dem Endschalter gilt als gut",
        PROOF_AXES,
        '        if self._kind == "home" and view.is_off:\n',
        "        if False:\n",
    ),
    Mutation(
        "Ein Zucken am Endschalter gilt als angefahren",
        PROOF_AXES,
        '        if not now:\n            self.hint = "Er hat',
        '        if False:\n            self.hint = "Er hat',
    ),
    Mutation(
        "Melden sich beide Enden zugleich, gilt eines als angefahren",
        PROOF_AXES,
        "        if len({self._switches[kind].input for kind in now}) > 1:\n",
        "        if False:\n",
    ),
    Mutation(
        "Das letzte Stück bis zum Schalter zählt nicht, und es heißt, die Achse stand",
        PROOF_AXES,
        "        if abs(way) > _JITTER_MM:\n            self._went",
        "        if abs(way) > _JITTER_MM and view.moved_mm is not None:\n            self._went",
    ),
    Mutation(
        "Widersprechen sich zwei Antworten, sind immer die Schalter vertauscht",
        PROOF_AXES,
        '        if answer == "reversed":\n            # SAFETY: So',
        "        if False:\n            # SAFETY: So",
    ),
    Mutation(
        "Zu tauschen ist nur der eine Endschalter",
        PROOF_AXES,
        '        now = {"min": self._switches["max"], "max": self._switches["min"]}\n',
        '        now = {"min": self._switches["max"]}\n',
    ),
    Mutation(
        "Beim Tausch der Enden bleibt die Kontaktart stehen",
        PROOF_AXES,
        "            if signal.contact != was.contact:\n",
        "            if False:\n",
    ),
    Mutation(
        "Beim Tausch der Enden bleibt der gemeinsame Referenzschalter zurück",
        PROOF_AXES,
        "            if home.input == self._switches[at].input:\n",
        "            if False:\n",
    ),
    Mutation(
        "Steht die Achse schon auf dem Schalter, sagt es niemand",
        PROOF_AXES,
        "            if self._kind in now:\n                self.hint = _STANDS",
        "            if False:\n                self.hint = _STANDS",
    ),
    Mutation(
        "Eine Referenz von vorher zählt als Nachweis",
        PROOF_AXES,
        "        if self._had_none is None:\n            self._had_none = False\n",
        "        if self._had_none is None:\n            self._had_none = True\n",
    ),
    Mutation(
        "Ein Referenzschalter, der nach der Fahrt ausgelöst bleibt, gilt als gut",
        PROOF_AXES,
        "        elif view.tripped.get(self._name, False):\n",
        "        elif False:\n",
    ),
    Mutation(
        "Kommt „Drehzahl erreicht“ nie, fällt es nicht auf",
        PROOF_SPINDLE,
        "        if self._reports and self._reached_after is None:\n",
        "        if False:\n",
    ),
    Mutation(
        "„Drehzahl erreicht“ bleibt an, und niemand sagt es",
        PROOF_SPINDLE,
        "            if view.now - self._ended_at > self._coasts_s + _LATE_AFTER_SECONDS:\n",
        "            if False:\n",
    ),
    Mutation(
        "Die falsche Drehrichtung der Spindel gilt als nachgewiesen",
        PROOF_SPINDLE,
        '        if answer == "right_way":\n',
        '        if answer in {"right_way", "wrong_way"}:\n',
    ),
    Mutation(
        "Eine schnelle Spindel meldet ihre Drehzahl angeblich schon vor dem Lauf",
        PROOF_SPINDLE,
        "                    if was_reached\n",
        "                    if self._is_reached\n",
    ),
    Mutation(
        "Ein Umrichter, der immer „Drehzahl erreicht“ meldet, fällt nicht auf",
        PROOF_SPINDLE,
        "                    if was_reached\n",
        "                    if False\n",
    ),
    Mutation(
        "Stimmt rechts schon, soll trotzdem jemand die Motorkabel tauschen",
        PROOF_SPINDLE,
        "        elif self.item.id == _LEFT and self._is_right_proven:\n",
        "        elif False:\n",
    ),
    Mutation(
        "Nach dem Umdrehen der Spindel gilt der Linkslauf weiter als richtig",
        PROOF_SPINDLE,
        "            self.wrong[_LEFT] = ()",
        "            pass",
    ),
    Mutation(
        "Parken mit Werkzeug geht, ohne dass jemand erfährt, von wo aus die Längen zählen",
        PROFILE_CHECK,
        "    yield from _parking_warnings(profile)\n",
        "",
    ),
    Mutation(
        "Nach dem letzten Schalter ist die Maschine sofort wieder frei",
        PROOF_RECORD,
        "            run.watch = None\n        else:\n            self._run = None\n",
        "            self._run = None\n        else:\n            self._run = None\n",
    ),
    Mutation(
        "Geht ein Tablet schlafen, ist die Maschine wieder frei",
        PROOF_RECORD,
        "        if run.page in _WITHOUT_POWER:\n"
        "            run.client = None\n"
        "        else:\n"
        "            self._run = None\n",
        "        self._run = None\n",
    ),
    Mutation(
        "Ist das Gerät weg, bleibt die Prüfung auch dort stehen, wo etwas fährt",
        PROOF_RECORD,
        "        if run.page in _WITHOUT_POWER:\n"
        "            run.client = None\n"
        "        else:\n"
        "            self._run = None\n",
        "        run.client = None\n",
    ),
    Mutation(
        "Was verlangt ist, zählt auch, wenn es niemand mehr liest",
        PROOF_RECORD,
        "        if run is None or run.client is None:\n"
        "            return\n"
        "        if run.page in _WITHOUT_POWER and not view.is_off:\n",
        "        if run is None:\n"
        "            return\n"
        "        if run.page in _WITHOUT_POWER and not view.is_off:\n",
    ),
    Mutation(
        "Der Bildschirm verschweigt, dass das andere Gerät weg ist",
        PROOF_RECORD,
        '        if self.client is None:\n            return "abandoned"\n',
        "",
    ),
    Mutation(
        "Wer sein Gerät verloren hat, bekommt die Maschine nie wieder frei",
        PROOF_RECORD,
        "        if run.client is not None:\n            self.require_same_device(client)\n",
        "        self.require_same_device(client)\n",
    ),
    Mutation(
        "Nach einem Neustart der Steuerung weiß niemand mehr, wer in die Maschine fasst",
        SETUP_COMMANDS,
        "        self.proofs.go_on_from(previous.proofs)\n",
        "        del previous\n",
    ),
    Mutation(
        "Ein Neustart der Steuerung löst die Sperre",
        APP,
        "        self._session.commands.setup.go_on_from(previous.commands.setup)\n",
        "",
    ),
    Mutation(
        "Nach einem Neustart fährt eine Prüfung weiter, die niemand mehr sieht",
        PROOF_RECORD,
        "        if run is not None and run.page in _WITHOUT_POWER:\n"
        "            self._run = _Run(run.page, run.by, run.client, None)\n",
        "        if run is not None:\n"
        "            self._run = _Run(run.page, run.by, run.client, None)\n",
    ),
    Mutation(
        "Nach einem Neustart gehört die Prüfung niemandem mehr",
        PROOF_RECORD,
        "            self._run = _Run(run.page, run.by, run.client, None)\n",
        "            self._run = _Run(run.page, run.by, None, None)\n",
    ),
    Mutation(
        "Während jemand Drähte abzieht, wechselt das Profil",
        APP,
        '            self._session.commands.setup.proofs.require_nobody_inside("Ein Profil zu '
        'aktivieren")\n',
        "            pass\n",
    ),
    Mutation(
        "Ein Not-Aus dazwischen weist Drähte nach",
        PROOF_RECORD,
        "            if pause is not None:\n"
        "                return\n"
        "        if run.watch is None:\n",
        "        if run.watch is None:\n",
    ),
    Mutation(
        "Nach einem Not-Aus zählt, was davor zu sehen war",
        PROOF_RECORD,
        "            elif pause is None and was_paused:\n                run.watch.start_again()\n",
        "",
    ),
    Mutation(
        "Bei gedrücktem Not-Aus begonnen, gilt das als Ruhe",
        PROOF_RECORD,
        "        pause = self._after_estop.take(view) if page in _WITH_THE_ESTOP_RELEASED else "
        "None\n"
        "        if pause is None:\n",
        "        pause = None\n        if pause is None:\n",
    ),
    Mutation(
        "Auch auf der Seite Not-Aus ist er zuerst zu entriegeln",
        PROOF_RECORD,
        '_WITH_THE_ESTOP_RELEASED: Final = frozenset[Page]({"switches", "probes"})',
        '_WITH_THE_ESTOP_RELEASED: Final = frozenset[Page]({"estop", "switches", "probes"})',
    ),
    Mutation(
        "Solange nichts zählt, nimmt der Service trotzdem eine Antwort",
        PROOF_RECORD,
        "watch.proof != proof_id or run.pause is not None:",
        "watch.proof != proof_id:",
    ),
    Mutation(
        "Solange nichts zählt, steht auf dem Bildschirm, was davor war",
        PROOF_RECORD,
        "        seen = watch if run.pause is None and run.client is not None else None\n",
        "        seen = watch\n",
    ),
    Mutation(
        "Gleich nach dem Entriegeln zählt schon wieder alles",
        AFTER_ESTOP,
        "        if self._is_over:\n            return None\n        if self._closed_at is None:\n",
        "        if True:\n            return None\n        if self._closed_at is None:\n",
    ),
    Mutation(
        "Ein gedrückter Not-Aus hält nichts auf",
        AFTER_ESTOP,
        "        if not view.estop_closed:\n"
        "            self.begin()\n"
        '            return "release_estop"\n',
        "",
    ),
    Mutation(
        "Nach dem Not-Aus wartet niemand, bis die Antriebe laufen",
        AFTER_ESTOP,
        "_STARTS_WITHIN_SECONDS: Final = 3.0",
        "_STARTS_WITHIN_SECONDS: Final = 0.0",
    ),
    Mutation(
        "Auf einen langsamen Antrieb wartet niemand",
        AFTER_ESTOP,
        "            _WAITS_NO_LONGER_THAN_SECONDS if has_fault else _STARTS_WITHIN_SECONDS\n",
        "            _STARTS_WITHIN_SECONDS\n",
    ),
    Mutation(
        "Auf einen Antrieb mit Störung wartet der Service für immer",
        AFTER_ESTOP,
        "_WAITS_NO_LONGER_THAN_SECONDS: Final = 10.0",
        "_WAITS_NO_LONGER_THAN_SECONDS: Final = 1.0e9",
    ),
    Mutation(
        "Auch wenn sich noch etwas ändert, geht es nach dem Not-Aus weiter",
        AFTER_ESTOP,
        "        self._is_over = is_quiet and is_long_enough\n",
        "        self._is_over = is_long_enough\n",
    ),
    Mutation(
        "Nach einem Ausfall der Steuerung zählen ihre Platzhalter",
        PROOF_RECORD,
        '        if status["link"]["linuxcnc"] != "connected":\n'
        "            self._go_on_without_the_control(view)\n"
        "            return\n",
        "",
    ),
    Mutation(
        "Nach einem Ausfall der Steuerung geht es sofort weiter",
        PROOF_RECORD,
        "        self._after_estop.begin()\n        run = self._run\n",
        "        run = self._run\n",
    ),
    Mutation(
        "Fällt die Steuerung aus, fährt die Prüfung der Achsen danach weiter",
        PROOF_RECORD,
        "        if run.page not in _WITHOUT_POWER:\n"
        "            self._run = None\n"
        "        elif isinstance",
        "        if False:\n            self._run = None\n        elif isinstance",
    ),
    Mutation(
        "Hält er ihn wieder, heißt es noch, er melde sich nicht",
        PROOF_INPUTS,
        '        if self.step == "answer":\n'
        "            self.hint = _what_it_does_now(self._use.kind, is_tripped=is_tripped)\n",
        "",
    ),
    Mutation(
        "Gleich nach einem Wechsel zählt die Antwort auf die Frage davor",
        PROOF_INPUTS,
        "        if reports.lasts_for < _SETTLES_AFTER_SECONDS:\n",
        "        if False:\n",
    ),
    Mutation(
        "Die Berichtigung zählt schon, bevor er losgelassen hat",
        PROOF_INPUTS,
        "        self._found_at, self._found = number, tuple(fixes)\n",
        "        self._found_at, self._found = number, tuple(fixes)\n"
        "        self.wrong[self.item.id] = self._found\n",
    ),
    Mutation(
        "Wer umgekehrt antwortet und noch hält, bekommt gleich den nächsten",
        PROOF_INPUTS,
        "        self._knows(self._mine, fixes, reports)\n",
        "        self.is_wrong(*fixes)\n",
    ),
    Mutation(
        "Kommt er nicht in Ruhe, sagt niemand, warum",
        PROOF_INPUTS,
        "            self.hint = self._still_reports\n",
        "            self.hint = None\n",
    ),
    Mutation(
        "Von zweien an einem Eingang wird nur einer umgekehrt",
        PROOF_INPUTS,
        "        fixes = (_other_contact(use, contact) for use in self._together)\n",
        "        fixes = (_other_contact(self._use, contact),)\n",
    ),
    Mutation(
        "Ein Antrieb ist verkehrt angeschlossen, und der Bildschirm redet von einem Finger",
        PROOF_INPUTS,
        "def _what_it_does_now(kind: str, *, is_tripped: bool) -> str:\n",
        'def _what_it_does_now(kind: str, *, is_tripped: bool) -> str:\n    kind = "limit"\n',
    ),
    Mutation(
        "Läuft ein Antrieb lange nicht an, ist von einem Finger die Rede",
        PROOF_INPUTS,
        "        self._still_reports = _still_not_at_rest(self._use.kind)\n",
        '        self._still_reports = _still_not_at_rest("limit")\n',
    ),
    Mutation(
        "Zuckt gerade ein Signal, beginnt es trotzdem von vorn",
        PROOF_INPUTS,
        "        rests = self.lasts_for >= _SETTLES_AFTER_SECONDS and self.now == seen\n",
        "        rests = self.lasts_for >= _SETTLES_AFTER_SECONDS\n",
    ),
    Mutation(
        "Am Ende der Seite sagt niemand, was sich noch meldet",
        PROOF_RECORD,
        "                run.hint = self._what_still_reports(run.page, view)\n",
        "                run.hint = None\n",
    ),
    Mutation(
        "Ein Not-Aus am Ende der Seite löscht Nachweise",
        PROOF_RECORD,
        "        if page not in _WITH_THE_ESTOP_RELEASED or self._after_estop.take(view) is not "
        "None:\n",
        "        if page not in _WITH_THE_ESTOP_RELEASED:\n",
    ),
    Mutation(
        "Eine Berichtigung, die nicht zur Ruhe passt, bleibt",
        PROOF_RECORD,
        "            elif any(proof_id == item.id for proof_id, _ in fixes):\n"
        "                signal = signals[use.path]\n",
        "            elif False:\n                signal = signals[use.path]\n",
    ),
    Mutation(
        "Verglichen wird mit dem alten Kontakt",
        PROOF_RECORD,
        "                signal = signals[use.path]\n",
        "                signal = use.signal\n",
    ),
    Mutation(
        "Eine überholte Berichtigung hält die ganze Inbetriebnahme an",
        PROOF_RECORD,
        "            and still_fits(self._profile, correction)\n",
        "",
    ),
    Mutation(
        "Steht dort inzwischen etwas anderes, wird es trotzdem berichtigt",
        PROOF_CORRECTIONS,
        "    return all(_value_at(profile, _place_of(fix.path)) == fix.before for fix in "
        "correction.fixes)\n",
        "    return all(_value_at(profile, _place_of(fix.path)) is not None for fix in "
        "correction.fixes)\n",
    ),
    Mutation(
        "Läuft sie doch verkehrt herum, bleiben ihre Enden vertauscht",
        PROOF_RECORD,
        '        if item.id.startswith("direction."):\n',
        "        if False:\n",
    ),
    Mutation(
        "Läuft eine Achse verkehrt herum, fallen die Enden aller weg",
        PROOF_RECORD,
        'if one.startswith(f"stop.{item.axis}.")]:',
        'if one.startswith("stop.")]:',
    ),
    Mutation(
        "Was Platz machen muss, kommt an eine Klemme, die schon vergeben ist",
        PROOF_CORRECTIONS,
        "        free = next((place for place in left if place not in taken), None)\n",
        "        free = next(iter(left), None)\n",
    ),
    Mutation(
        "Auch wer sich einen Eingang teilen darf, muss weichen",
        PROOF_CORRECTIONS,
        "        if not came or not stayed or may_share(after, here):\n",
        "        if not came or not stayed:\n",
    ),
    Mutation(
        "Für zwei, die Platz machen, bleibt dieselbe Klemme",
        PROOF_CORRECTIONS,
        "        taken.add(int(free))\n",
        "",
    ),
    Mutation(
        "Sitzt der Referenzschalter am anderen Ende, sucht sie ihn trotzdem wie bisher",
        PROOF_CORRECTIONS,
        "        if cause is not None and is_sure and ends and _END_OF[axis.homing.direction] "
        "not in ends:\n",
        "        if False:\n",
    ),
    Mutation(
        "Wo der Referenzschalter hängt, gilt als sicher, bevor ihn jemand gedrückt hat",
        PROOF_CORRECTIONS,
        '        is_sure = f"{path}home" in shown or f"{path}home{_TERMINAL}" in causes\n',
        "        is_sure = True\n",
    ),
    Mutation(
        "Dass der Referenzschalter sich gezeigt hat, zählt nicht",
        PROOF_RECORD,
        'if item.use is not None and not _is_a_wire(item) and self._state(item.id) == "proven"',
        "if False",
    ),
    Mutation(
        "Ist kein Platz mehr frei, ist der Entwurf ungültig",
        PROOF_CORRECTIONS,
        "    return (*known, *_turning_searches_round(profile, known, everywhere))\n",
        "    return tuple(known)\n",
    ),
    Mutation(
        "Gleicher Eingang, anderer Kontakt: Beide bleiben",
        PROFILE_CHECK,
        "    if not _agree_on_the_contact(uses):\n        return False\n",
        "",
    ),
    Mutation(
        "Nach dem Tausch der Enden sucht Z nach unten",
        PROOF_AXES,
        '                if self._axis == "z" and now[at].input not in self._inputs_of_others:\n',
        "                if False:\n",
    ),
    Mutation(
        "Nach dem Tausch hängt die Referenz von Z an einer anderen Achse",
        PROOF_AXES,
        '                if self._axis == "z" and now[at].input not in self._inputs_of_others:\n',
        '                if self._axis == "z":\n',
    ),
    Mutation(
        "Nach dem Tausch zieht auch der Referenzschalter von X um",
        PROOF_AXES,
        '                if self._axis == "z" and now[at].input not in self._inputs_of_others:\n',
        "                if now[at].input not in self._inputs_of_others:\n",
    ),
    Mutation(
        "Ohne Referenzschalter fährt Z zuletzt an ihre Enden",
        PROOF_ITEMS,
        '        return axis != "z", number, AXES.index(axis)\n',
        "        return False, number, AXES.index(axis)\n",
    ),
    Mutation(
        "Ein Not-Aus weist den Endschalter nach",
        PROOF_AXES,
        "        if not view.estop_closed:\n            # SAFETY: Then the E-stop has",
        "        if False:\n            # SAFETY: Then the E-stop has",
    ),
    Mutation(
        "Geht die Maschine erst nach zwei Sekunden aus, war es trotzdem der Endschalter",
        PROOF_AXES,
        "_GOES_OFF_WITHIN_SECONDS: Final = 0.5",
        "_GOES_OFF_WITHIN_SECONDS: Final = 2.0",
    ),
    Mutation(
        "Wer den Strom genommen hat, wartet niemand ab",
        PROOF_AXES,
        "        if since < _SHOWS_WITHIN_SECONDS:\n            return\n",
        "",
    ),
    Mutation(
        "Dass die Achse auf dem Schalter steht, heißt es noch, wenn sie längst frei ist",
        PROOF_AXES,
        "        elif self._kind not in now and self.hint in (_STANDS_ON_A_LIMIT, "
        "_STANDS_ON_IT):\n"
        "            self.hint = None\n",
        "",
    ),
    Mutation(
        "Mit Referenz soll sie auf einen Schalter fahren, den sie nie erreicht",
        PROOF_AXES,
        "        if view.homed[self._axis]:\n            # Mit Referenz",
        "        if False:\n            # Mit Referenz",
    ),
    Mutation(
        "Ohne Referenz heißt es noch, sie habe eine",
        PROOF_AXES,
        "        elif self.hint == _KNOWS_HER_END:\n            self.hint = None\n",
        "",
    ),
    Mutation(
        "Ausgeschaltet statt Not-Aus gedrückt: Z hält scheinbar",
        PROOF_AXES,
        '        elif self.step == "trip" and self._went_off_otherwise(view):\n',
        "        elif False:\n",
    ),
    Mutation(
        "Kommt der Not-Aus einen Blick später an, ist Z neu hinzustellen",
        PROOF_AXES,
        "        return self._off_since is not None and view.now - self._off_since >= "
        "_SHOWS_WITHIN_SECONDS\n",
        "        return self._off_since is not None\n",
    ),
    Mutation(
        "Beim zweiten Mal zählt noch, dass die Maschine vorhin aus war",
        PROOF_AXES,
        '            self._off_since = None\n        elif self.step == "trip" and is_pressed:\n',
        '        elif self.step == "trip" and is_pressed:\n',
    ),
    Mutation(
        "Vom Endschalter weg geht es tiefer hinein, obwohl es schon bekannt ist",
        SETUP_COMMANDS,
        '                self.proofs.require_a_way_off(cast(AxisName, params["axis"]))\n',
        "",
    ),
    Mutation(
        "Nur vertauschte Enden sperren den falschen Weg, eine verkehrte Drehrichtung nicht",
        PROOF_RECORD,
        '        known = (f"direction.{axis}", f"stop.{axis}.min", f"stop.{axis}.max")\n',
        '        known = (f"stop.{axis}.min", f"stop.{axis}.max")\n',
    ),
    Mutation(
        "Dass die Enden vertauscht sind, hält niemanden auf",
        PROOF_RECORD,
        '        known = (f"direction.{axis}", f"stop.{axis}.min", f"stop.{axis}.max")\n',
        '        known = (f"direction.{axis}",)\n',
    ),
    Mutation(
        "Wer keine Fassung nennt, überschreibt still, was dort steht",
        STORED_TEXT,
        "    if current != seen:\n",
        "    if seen is not None and current != seen:\n",
    ),
    Mutation(
        "Wer eine alte Fassung nennt, überschreibt die neue",
        STORED_TEXT,
        "    if current != seen:\n",
        "    if seen is None and current is not None:\n",
    ),
    Mutation(
        "Der zweite Versuch mit demselben Text gilt als fremde Änderung",
        STORED_TEXT,
        "    if current == version_of(text):\n        return False\n",
        "",
    ),
    Mutation(
        "Zeilenenden aus Windows machen jeden Text zu einem fremden",
        STORED_TEXT,
        "return cls(text, hashlib.sha256(content).hexdigest())",
        "return cls(text, version_of(text))",
    ),
    Mutation(
        "Zwei Geräte vergleichen zugleich, und das langsamere überschreibt das Programm",
        PROGRAM_STORE,
        "        with self._writing:\n            if is_to_write(",
        "        if self._writing:\n            if is_to_write(",
    ),
    Mutation(
        "Zwei Geräte vergleichen zugleich, und das langsamere überschreibt den Entwurf",
        PROFILE_MANAGER,
        "        with self._writing:\n            if name == self._activator.activating:\n"
        "                # SAFETY: The machine",
        "        if self._writing:\n            if name == self._activator.activating:\n"
        "                # SAFETY: The machine",
    ),
    Mutation(
        "Gelöscht wird auch, was auf dem Bildschirm gar nicht stand",
        PROGRAM_STORE,
        "                require_seen(name, target, seen)\n",
        "",
    ),
    Mutation(
        "Mit „*“ ersetzt jemand, was er nie gesehen hat",
        STATUS_STREAM,
        "    if named is None:\n        return None\n    version = _ONE_VERSION",
        '    if named in (None, "*"):\n        return None\n    version = _ONE_VERSION',
    ),
    Mutation(
        "Die Ablehnung verrät nicht, welche Fassung jetzt dort steht",
        STATUS_STREAM,
        "    if error.version is not None:\n        response.headers",
        "    if False:\n        response.headers",
    ),
    Mutation(
        "Zu einem gelesenen Text fehlt die Fassung",
        STATUS_STREAM,
        "    response.headers.extend(_version_header(stored.version))\n",
        "",
    ),
    Mutation(
        "Nach dem Speichern eines Programms kennt niemand die neue Fassung",
        STATUS_STREAM,
        "status=201, headers=_version_header(version_of(text))",
        "status=201",
    ),
    Mutation(
        "Nach dem Speichern eines Entwurfs kennt niemand die neue Fassung",
        STATUS_STREAM,
        "web.json_response(document, headers=_version_header(version_of(text)))",
        "web.json_response(document)",
    ),
    Mutation(
        "Ändert sich die Datei vom Start zweimal, bleibt ihr Entwurf beim ersten Mal",
        PROFILE_MANAGER,
        "        self.put(name, text, version_at(self._path_for(name)))\n",
        "        self.put(name, text)\n",
    ),
    Mutation(
        "Wer frühere Teile vergessen lässt, löscht das ganze Gedächtnis",
        WORK_PLACE,
        "known=tuple(place for place in self.known if place not in gone)",
        "known=()",
    ),
    Mutation(
        "Sind die bekannten Teile weg, gilt der ganze Tisch als leer",
        WORK_PLACE,
        "known=tuple(place for place in self.known if place not in gone))",
        "known=tuple(place for place in self.known if place not in gone), is_complete=True)",
    ),
    Mutation(
        "Das eigene Teil steht unter den früheren",
        PROGRAM_CHECK,
        "        for part in reversed(known.known)\n        if not part.is_at_one_of(own)\n",
        "        for part in reversed(known.known)\n",
    ),
    Mutation(
        "Nachzusehen ist nur am Nullpunkt und nicht, wo gefräst ist",
        PROGRAM_CHECK,
        "self._on_the_table(part.place.region)",
        "self._on_the_table(Area.around(part.place.zero).wider(50.0))",
    ),
    Mutation(
        "Was gleich daneben steht, liegt nicht im Bereich",
        WORK_PLACE,
        "return Area.around_all((*self.areas, *self.corner)).wider(BEYOND_MM)",
        "return Area.around_all((*self.areas, *self.corner))",
    ),
    Mutation(
        "Der Bereich reicht nicht bis zum Nullpunkt",
        WORK_PLACE,
        "return Area.around_all((*self.areas, *self.corner)).wider(BEYOND_MM)",
        "return Area.around_all(self.areas or self.corner).wider(BEYOND_MM)",
    ),
    Mutation(
        "Der Bereich reicht weiter, als eine Achse kommt",
        PROGRAM_CHECK,
        "round(min(max(end, travel.travel_min_mm), travel.travel_max_mm), 1)",
        "round(end, 1)",
    ),
    Mutation(
        "X und Y sind im Bereich vertauscht",
        PROGRAM_CHECK,
        '("x", self.axes["x"], region.x),',
        '("x", self.axes["x"], region.y),',
    ),
    Mutation(
        "Beim zweiten Programm am selben Teil gilt es als ein fremdes",
        PROGRAM_CHECK,
        "OtherPart(part, any(part.may_be(place) for place in places))",
        "OtherPart(part, False)",
    ),
    Mutation(
        "Jedes frühere Teil gilt als vielleicht das eigene, und der Knopf vergisst keines",
        PROGRAM_CHECK,
        "OtherPart(part, any(part.may_be(place) for place in places))",
        "OtherPart(part, True)",
    ),
    Mutation(
        "Was dort steht, wo auch dieses Programm fräst, fehlt in der Liste",
        PROGRAM_CHECK,
        "        for part in reversed(known.known)\n        if not part.is_at_one_of(own)\n",
        "        for part in reversed(known.known)\n"
        "        if not part.is_at_one_of(own) and not any(part.may_be(one) for one in places)\n",
    ),
    Mutation(
        "Dass es vielleicht das eigene Teil ist, sagt der Service nicht",
        PROGRAM_CHECK,
        '"may_be_own": part.may_be_own,',
        '"may_be_own": False,',
    ),
    Mutation(
        "Nur was sich überdeckt, gilt als dasselbe Teil",
        WORK_PLACE,
        "any(self.region.apart_from(there) <= 0.0 for there in own.places)",
        "any(one.apart_from(two) <= 0.0 for one in self.places for two in own.places)",
    ),
    Mutation(
        "In einem gedrehten System liegt der Nullpunkt nach G52 falsch",
        RECORDER,
        "self._zero = (*self._machine_position((0.0, 0.0, 0.0)), self._rotation_deg)",
        "x, y, z = (a + b for a, b in zip(self._wcs, self._g92, strict=True))\n"
        "            self._zero = (x, y, z, self._rotation_deg)",
    ),
    Mutation(
        "Ein Entwurf eines Profils verschwindet, auch wenn ihn inzwischen jemand geändert hat",
        PROFILE_MANAGER,
        "        require_seen(name, path, seen)\n",
        "",
    ),
    Mutation(
        "Wer beim Löschen keine Fassung nennt, löscht, was er nie gesehen hat",
        STORED_TEXT,
        "    if current is not None and current != seen:\n",
        "    if seen is not None and current is not None and current != seen:\n",
    ),
    Mutation(
        "Was die Platte nicht hergibt, lässt sich nie mehr löschen",
        STORED_TEXT,
        "    except OSError:\n        return None\n\n\ndef require_seen",
        "    except FileNotFoundError:\n        return None\n\n\ndef require_seen",
    ),
    Mutation(
        "Was kein Text ist, lässt sich nie mehr löschen",
        STATUS_STREAM,
        "        if isinstance(version, str):\n            response.headers",
        "        if False:\n            response.headers",
    ),
    Mutation(
        "In der Liste der Profile fehlt die Fassung",
        PROFILE_MANAGER,
        "version = readable_version_at(self._path_for(name))",
        "version = None",
    ),
    Mutation(
        "Die Nummern der Teile sind beim Nennen und beim Vergessen verschieden",
        PROGRAM_CHECK,
        "for number, part in enumerate(self.other_parts, start=1)",
        "for number, part in enumerate(reversed(self.other_parts), start=1)",
    ),
    Mutation(
        "Der Dialog bietet das Vergessen bei jedem Start an",
        PROGRAM_CHECK,
        "    if all(place is None or place.is_at_one_of(own) for place in asked):\n",
        "    if False:\n",
    ),
    Mutation(
        "Ein Probelauf nennt Teile, über die er hinwegfährt",
        PROGRAM_CHECK,
        'if mode != "z_locked" or meeting.is_at_the_top',
        "if True",
    ),
    Mutation(
        "Nullt ein Programm selbst, gilt sein eigenes Teil als früheres",
        PROGRAM_CHECK,
        "    own = {*zeros, *((place.system, place.zero) for place in places)}\n",
        "    own = {*zeros}\n",
    ),
    Mutation(
        "Was jemand an seinem Teil nur berührt hat, gilt als früheres",
        PROGRAM_CHECK,
        "    own = {*zeros, *((place.system, place.zero) for place in places)}\n",
        "    own = {(place.system, place.zero) for place in places}\n",
    ),
    Mutation(
        "Vergessen lässt sich auch nach einer überholten Prüfung",
        PROGRAM_RUNNER,
        "        if checked is None or checked.check.revision != self._machine.revision:\n"
        '            raise CommandRejectedError("check_outdated")\n        named',
        "        if checked is None:\n"
        '            raise CommandRejectedError("check_outdated")\n        named',
    ),
    Mutation(
        "Was die Prüfung nicht nennt, überhört der Service still",
        PROGRAM_RUNNER,
        "        if not named.keys() >= set(numbers):\n",
        "        if False:\n",
    ),
    Mutation(
        "Vergessen sind auch die Teile, die noch dastehen",
        PROGRAM_RUNNER,
        "gone = [named[number].place for number in numbers]",
        "gone = [part.place for part in named.values()]",
    ),
    Mutation(
        "Der Editor nennt den ersten Schnitt in Maschinenkoordinaten",
        RECORDER,
        "*in_the_program(zero, x, y)",
        "x, y",
    ),
    Mutation(
        "Der Editor zeigt als ersten Schnitt die erste Bewegung",
        RECORDER,
        "return self._path_at(since).line, system",
        "return self._path_at(0).line, system",
    ),
    Mutation(
        "Der Editor bekommt die ganze Bahn, auch wenn er sie nicht will",
        WORKER,
        "zip(paths, ends, strict=True) if has_paths else ()",
        "zip(paths, ends, strict=True)",
    ),
    Mutation(
        "Ohne Bahn verlangt, kommt sie trotzdem",
        STATUS_STREAM,
        '{"true": True, "false": False}',
        '{"true": True, "false": True}',
    ),
    Mutation(
        "Zu einem Fehler im Text eines Profils fehlt die Zeile",
        PROFILE,
        "last if line is None else int(line[1])",
        "None",
    ),
    Mutation(
        "Zu einem TODO im Text eines Profils fehlt die Zeile",
        PROFILE,
        "        lines[0],\n",
        "        None,\n",
    ),
    Mutation(
        "Die Zeile eines Fehlers im Profil kommt beim Editor nicht an",
        PROFILE_MANAGER,
        '                    "line": issue.line,\n',
        '                    "line": None,\n',
    ),
    Mutation(
        "Der Starter prüft das Profil nicht noch einmal",
        ORDER,
        '        return checked_profile(dict(self.profile), Path("profile.toml"))',
        "        from config.profile import parse_profile\n"
        "\n"
        '        return parse_profile(dict(self.profile), Path("profile.toml"))',
    ),
    Mutation(
        "In der Werkzeugdatei des Auftrags darf alles stehen",
        ORDER,
        "        if not _TOOL_LINE.fullmatch(line):\n",
        "        if False:\n",
    ),
    Mutation(
        "In den Nullpunkten des Auftrags darf alles stehen",
        ORDER,
        "            if line and not _PARAMETER_LINE.fullmatch(line):\n",
        "            if False:\n",
    ),
    Mutation(
        "Eine Werkzeugdatei im Lauf prüft der Starter nicht",
        STARTER,
        '                check_tool_table(content.decode("utf-8"))\n',
        "",
    ),
    Mutation(
        "Der Starter nimmt auch ohne Auftrag etwas an",
        STARTER,
        '                if message["type"] != "start":\n'
        '                    raise _RefusedError("Der Starter erwartet zuerst einen '
        'Auftrag.")\n',
        "",
    ),
    Mutation(
        "Der Starter behält die Verbindung des Maschinenprozesses",
        STARTER,
        'self._service.send_with(connection.detach(), {"type": "connected"})',
        "self._kept = connection.dup()\n"
        '        self._service.send_with(connection.detach(), {"type": "connected"})',
    ),
    Mutation(
        "Nach dem Lauf bleibt das Programm im Speicher liegen",
        STARTER,
        "        self._copies.forget_all()\n",
        "",
    ),
    Mutation(
        "Eine Ablehnung nennt nicht, woran der Start gescheitert ist",
        STARTER,
        "details = list(error.details) if isinstance(error, _RefusedError) else []",
        "details: list[str] = []",
    ),
    Mutation(
        "In einem fremden Ordner im Speicher liegen die Nullpunkte",
        STARTER,
        "            if found.st_uid != os.geteuid():\n",
        "            if False:\n",
    ),
    Mutation(
        "Kommt systemd dazwischen, weiß der Maschinenprozess nichts davon",
        STARTER,
        "                signal.pidfd_send_signal(self._machine_process, signal.SIGTERM)\n"
        "        with suppress(subprocess.TimeoutExpired):\n"
        "            script.wait(FROZEN",
        "                pass\n"
        "        with suppress(subprocess.TimeoutExpired):\n"
        "            script.wait(FROZEN",
    ),
    Mutation(
        "Nach dem Einschalten wartet niemand auf die Karte",
        STARTER,
        "_JUST_SWITCHED_ON_SECONDS: Final = 120.0",
        "_JUST_SWITCHED_ON_SECONDS: Final = 0.0",
    ),
    Mutation(
        "Ein gesperrtes Programm darf der Maschinenprozess starten",
        RUN_COPY,
        "        folder = self.folder / _BLOCKED if is_blocked else self.folder\n",
        "        folder = self.folder\n",
    ),
    Mutation(
        "Der Maschinenprozess startet auch aus dem Ordner der gesperrten",
        RUN_COPY,
        "    return may_be_opened(path, folder) and not "
        "PurePath(path).is_relative_to(folder / _BLOCKED)\n",
        "    return may_be_opened(path, folder)\n",
    ),
    Mutation(
        "LinuxCNC öffnet jede Datei, die der Service nennt",
        RUN_COPY,
        '    return wanted.is_relative_to(folder) and wanted != folder and ".." not '
        "in wanted.parts\n",
        "    return True\n",
    ),
    Mutation(
        "Mit .. im Pfad öffnet LinuxCNC auch etwas anderes",
        RUN_COPY,
        ' and ".." not in wanted.parts',
        "",
    ),
    Mutation(
        "Der Name eines Programms bestimmt den Ordner",
        RUN_COPY,
        '        if PurePath(name).name != name or name in {"", ".."}:\n',
        '        if name in {"", ".."}:\n',
    ),
    Mutation(
        "Eine Sicherung ohne Verzeichnis gilt",
        BACKUP,
        "    if manifest is None:\n        raise BackupError(\n",
        "    if manifest is None:\n"
        '        manifest = {"files": digests, "created_at": '
        '"2027-01-01T00:00:00+00:00", "release": "", "machine": "", '
        '"active_profile": None}\n'
        "    if False:\n"
        "        raise BackupError(\n",
    ),
    Mutation(
        "Eine beschädigte Sicherung gilt",
        BACKUP,
        '    if digests != manifest["files"]:\n',
        '    if digests.keys() != manifest["files"].keys():\n',
    ),
    Mutation(
        "In einer Sicherung steht eine Datei, die ihr Verzeichnis nicht nennt",
        BACKUP,
        '    if digests != manifest["files"]:\n',
        '    if not manifest["files"].items() <= digests.items():\n',
    ),
    Mutation(
        "Hinter dem Verzeichnis darf noch etwas stehen",
        BACKUP,
        "            if manifest is not None:\n",
        "            if False:\n",
    ),
    Mutation(
        "Eine Sicherung aus einer neueren Version gilt",
        BACKUP,
        '    if document["data_format"] > DATA_FORMAT:\n',
        "    if False:\n",
    ),
    Mutation(
        "Aus einer Sicherung kommen auch andere Ordner",
        BACKUP,
        "    if not is_known and entry.name != _CUSTOM_HAL:\n",
        "    if False:\n",
    ),
    Mutation(
        "Eine Sicherung schreibt mit .. an jeden Ort",
        BACKUP,
        '    if ".." in name.parts or name.is_absolute() or str(name) != entry.name:\n',
        "    if False:\n",
    ),
    Mutation(
        "Ein Verweis in einer Sicherung darf überallhin zeigen",
        BACKUP,
        '        if len(name.parts) != 2 or name.parts[0] != "machines" or len(link.parts) != 1:\n',
        "        if False:\n",
    ),
    Mutation(
        "Ein Verweis in einer Sicherung darf den Ordner darüber meinen",
        BACKUP,
        '        if link.name in {"", "..", "."}:\n',
        "        if False:\n",
    ),
    Mutation(
        "Ein Eintrag zweimal: Es gilt der zweite",
        BACKUP,
        "            if entry.name in digests:\n",
        "            if False:\n",
    ),
    Mutation(
        "Eine Sicherung darf die Platte füllen",
        BACKUP,
        "            if count > _MOST_ENTRIES or size > _LARGEST_UNPACKED_BYTES:\n",
        "            if count > _MOST_ENTRIES:\n",
    ),
    Mutation(
        "Eine Sicherung darf beliebig viele Dateien haben",
        BACKUP,
        "            if count > _MOST_ENTRIES or size > _LARGEST_UNPACKED_BYTES:\n",
        "            if size > _LARGEST_UNPACKED_BYTES:\n",
    ),
    Mutation(
        "Die Nachweise der Inbetriebnahme kommen aus der Sicherung statt von heute",
        BACKUP,
        "            notes = replace(notes, proofs=today.proofs, corrections=today.corrections)\n",
        "            pass\n",
    ),
    Mutation(
        "Eine andere Maschine bekommt Nachweise aus einer Datei",
        BACKUP,
        '            notes, result = replace(notes, proofs={}, corrections={}), "missing"\n',
        '            result = "missing"\n',
    ),
    Mutation(
        "Nach dem Zurückspielen fragt der Startdialog nicht nach den Nullpunkten",
        BACKUP,
        "write_bytes(replace(notes, is_restored=True).as_text())",
        "write_bytes(notes.as_text())",
    ),
    Mutation(
        "Nach dem Zurückspielen gilt die Kopie der Nullpunkte aus dem Speicher",
        BACKUP,
        "    for folder in _machines_in(root):\n        shutil.rmtree(folder_in_memory",
        "    for folder in []:\n        shutil.rmtree(folder_in_memory",
    ),
    Mutation(
        "Nach einem Stromausfall beim Tauschen beginnt es von vorn",
        BACKUP,
        "        if not new.exists():\n            continue  # Schon getauscht.\n",
        "",
    ),
    Mutation(
        "Getauscht wird, was nur geprüft und nie beschlossen wurde",
        BACKUP,
        "    except (OSError, ValueError):\n        # Nur geprüft und nie beschlossen.\n",
        "    except ValueError:\n        # Nur geprüft und nie beschlossen.\n",
    ),
    Mutation(
        "Hat sich seit der Prüfung etwas geändert, geht es verloren",
        BACKUP,
        ' or fingerprint(root) != plan["basis"]',
        "",
    ),
    Mutation(
        "Zurückgespielt wird auch ein anderer Plan als der gezeigte",
        BACKUP,
        ' or plan_id not in (None, plan["plan_id"])',
        "",
    ),
    Mutation(
        "Der Stand vor dem Zurückspielen ist nicht gesichert",
        BACKUP,
        "        kept = keep_backup(root, origin)\n",
        '        kept = root / _BACKUPS / "davor"\n',
    ),
    Mutation(
        "Es bleiben alle Sicherungen von vor dem Zurückspielen", BACKUP, "[:-_KEEPS]:", "[:0]:"
    ),
    Mutation(
        "Halb Geschriebenes kommt mit in die Sicherung",
        BACKUP,
        " and not _PASSING.fullmatch(path.name):\n                yield path",
        ":\n                yield path",
    ),
    Mutation(
        "Eine umbenannte Maschine verliert mit der Sicherung ihre Daten",
        BACKUP,
        "        entry.type, entry.linkname = tarfile.SYMTYPE, os.readlink(path)\n",
        "        entry.type, entry.linkname = tarfile.REGTYPE, os.readlink(path)\n",
    ),
    Mutation(
        "Das Protokoll von heute verschwindet beim Zurückspielen",
        BACKUP,
        "        if not (log / month.name).exists():\n",
        "        if True:\n",
    ),
    Mutation(
        "Der Vergleich nennt geänderte Dateien nicht",
        BACKUP,
        "tuple(name for name in then if name in now and now[name] != then[name]),",
        "(),",
    ),
    Mutation(
        "Der Vergleich nennt nicht, was verschwindet",
        BACKUP,
        "tuple(name for name in now if name not in then),",
        "(),",
    ),
    Mutation(
        "Nullpunkte vergleicht niemand",
        BACKUP,
        'for kind, look in (("zero_points", _zero_points_in), ("tools", _tools_in)):',
        'for kind, look in (("tools", _tools_in),):',
    ),
    Mutation(
        "Ein Verweis auf dem Stick führt irgendwohin auf dem Rechner",
        STICKS,
        "        if file.resolve() != file or not file.is_file():\n",
        "        if not file.is_file():\n",
    ),
    Mutation(
        "Von einem Stick lässt sich jede Datei lesen",
        STICKS,
        " or not _is_wanted(wanted.name):\n",
        ":\n",
    ),
    Mutation(
        "Eine andere Datei auf dem Stick wird überschrieben",
        STICKS,
        "            if target.exists() and _digest_of(target) != digest.hexdigest():\n",
        "            if False:\n",
    ),
    Mutation(
        "Was auf dem Stick ankam, prüft niemand",
        STICKS,
        "            if _digest_of(half) != digest.hexdigest():\n",
        "            if False:\n",
    ),
    Mutation("Ein Ordner ohne Stick gilt als Stick", STICKS, " and self._is_mounted(place)", ""),
    Mutation(
        "Nach einem Fehler liegt auf dem Stick eine halbe Datei",
        STICKS,
        "                half.unlink(missing_ok=True)\n",
        "                pass\n",
    ),
    Mutation(
        "Auf den Stick kommt jeder Name",
        STICKS,
        "        if not _NAME.fullmatch(name):\n",
        "        if False:\n",
    ),
    Mutation(
        "Ein Stick ohne Ende hält die Liste auf",
        STICKS,
        "        if count >= _MOST_ENTRIES or len(found) >= _MOST_FILES:\n",
        "        if len(found) >= _MOST_FILES:\n",
    ),
    Mutation(
        "Wer nur zusieht, spielt eine Sicherung zurück",
        STORAGE,
        '            if self._role_of(request) != "operator":\n',
        "            if self._role_of(request) is None:\n",
    ),
    Mutation(
        "Eine zu große Datei füllt die Platte",
        STORAGE,
        "        if size > LARGEST_BYTES:\n",
        "        if False:\n",
    ),
    Mutation(
        "Zurückgespielt wird auch bei eingeschalteter Maschine",
        SERVICE_BACKUPS,
        "        if refusal is not None:\n"
        "            raise BackupError(refusal[1], refusal[0])\n"
        "        if not self._supervisor.may_end_now():\n"
        '            raise BackupError("Die Maschine ist nicht mehr ausgeschaltet.", '
        '"wrong_mode")\n',
        "",
    ),
    Mutation(
        "Nach einem gescheiterten Zurückspielen nimmt die Maschine nichts mehr an",
        SERVICE_BACKUPS,
        "            self._supervisor.goes_on()\n",
        "            pass\n",
    ),
    Mutation(
        "Warum ein Update nicht blieb, erfährt am Bildschirm niemand",
        APP,
        "    if failed is not None:\n        supervisor.tell_that_the_update_failed(failed)\n",
        "",
    ),
    Mutation(
        "Ein Update beginnt, während die Maschine fräst",
        UPDATES,
        '        if health is not None and (health["activity"] or '
        'health["linuxcnc"]) not in _RESTS:\n',
        "        if False:\n",
    ),
    Mutation(
        "Eine angehaltene Bearbeitung gilt als ausgeschaltet",
        UPDATES,
        '_RESTS: Final = frozenset({"off", "estop", "failed"})',
        '_RESTS: Final = frozenset({"off", "estop", "failed", "program_paused"})',
    ),
    Mutation(
        "Der Service endet auch, wenn jemand die Maschine gerade eingeschaltet hat",
        UPDATES,
        "                if waited > _REFUSES_WITHIN_SECONDS and computer.health() "
        "is not None:\n"
        "                    raise Failure(_NOT_OFF)\n",
        "                if waited > _REFUSES_WITHIN_SECONDS and computer.health() "
        "is not None:\n"
        "                    break\n",
    ),
    Mutation(
        "Eine neue Version gilt ohne Probezeit",
        UPDATES,
        "            if problem is not None:\n",
        "            if False:\n",
    ),
    Mutation(
        "In der Probezeit genügt, dass der Service antwortet",
        UPDATES,
        '        if health is None:\n            return "Die neue Version antwortet nicht."\n',
        "        if health is None:\n"
        '            return "Die neue Version antwortet nicht."\n'
        "        return None\n",
    ),
    Mutation(
        "Ein leerer Bildschirm zählt in der Probezeit nicht",
        UPDATES,
        '        if before.get("has_screen") and not health["has_screen"]:\n',
        "        if False:\n",
    ),
    Mutation(
        "Mit einer Karte ohne Strom bleibt jedes Update aus",
        UPDATES,
        '        if before.get("linuxcnc") == "connected" and health["linuxcnc"] != "connected":\n',
        '        if health["linuxcnc"] != "connected":\n',
    ),
    Mutation(
        "Eine Steuerung, die nur noch startet, gilt als fertig",
        UPDATES,
        '        if health["linuxcnc"] == "starting":\n',
        "        if False:\n",
    ),
    Mutation(
        "In der Probezeit antwortet noch die alte Version, und niemand merkt es",
        UPDATES,
        '        if health.get("release", new.name) != new.name:\n',
        "        if False:\n",
    ),
    Mutation(
        "Die Probezeit nimmt jemandem die eingeschaltete Maschine weg",
        UPDATES,
        '        if health["activity"] not in _RESTS | {"starting"}:\n',
        "        if False:\n",
    ),
    Mutation(
        "Nach einem Stromausfall in der Probezeit gilt die neue Version",
        UPDATES,
        "                    self.releases.begin_trial(Trial(old.name, new.name, backup))\n",
        "                    pass\n",
    ),
    Mutation(
        "Der Weg zurück entsteht erst nach dem Umschalten",
        RELEASES,
        "        self._computer.link(WAY_BACK, trial.old)\n",
        "",
    ),
    Mutation(
        "Auf dem Rückweg verschwindet der Weg zurück zu früh",
        UPDATES,
        "        self.releases.choose(old)\n        self.host.link_up()\n",
        "        self.releases.end_trial()\n"
        "        self.releases.choose(old)\n"
        "        self.host.link_up()\n",
    ),
    Mutation(
        "Auf dem Rückweg gelten die Daten der neuen Version",
        UPDATES,
        "            self._restore(old, trial.backup)\n",
        "            pass\n",
    ),
    Mutation(
        "Auf dem Rückweg gelten immer die Daten von davor",
        UPDATES,
        " and tried.data_format != old.data_format:\n",
        ":\n",
    ),
    Mutation(
        "Vor einem Update sichert niemand die Daten",
        UPDATES,
        '                backup = self._save_data(old or new, f"vor-{new.name}")\n',
        "                backup = None\n",
    ),
    Mutation(
        "Zurück auf andere Daten geht es ohne Frage",
        UPDATES,
        "            if not agrees(question):\n",
        "            if False:\n",
    ),
    Mutation(
        "Zurück geht es mit Daten, die die alte Version nicht versteht",
        UPDATES,
        "                if data is not None:\n                    self._restore(new, data)\n",
        "",
    ),
    Mutation(
        "Zurückgehen führt zu einer Version, die nie lief",
        RELEASES,
        "        return self._behind(PREVIOUS)\n",
        "        return next((r for r in self.all() if r != self.current()), None)\n",
    ),
    Mutation(
        "Nach einem Update ist die Version davor weg",
        RELEASES,
        "for release in (self.current(), self.previous(), self.way_back())",
        "for release in (self.current(), self.way_back())",
    ),
    Mutation(
        "Alte Versionen füllen die Platte",
        RELEASES,
        "            if name not in needed:\n                self.remove(name)\n",
        "            pass\n",
    ),
    Mutation(
        "Nach einem Stromausfall gilt eine halb gelöschte Version als fertig",
        RELEASES,
        '        self._computer.remove(f"{PROGRAM}/{name}/{NOTE}")\n',
        "",
    ),
    Mutation(
        "Eine halb gebaute Version gilt als fertig",
        BUILDER,
        "        computer.sync()  # Erst muss alles auf der Platte stehen, dann gilt "
        "sie als fertig.\n"
        '        computer.write(f"{folder}/{NOTE}", release.as_text())\n',
        "        computer.sync()\n",
    ),
    Mutation(
        "Die neue Version prüft vorher niemand mit den gespeicherten Daten",
        UPDATES,
        '            self._ask_the_service(release, "--check")\n',
        "            pass\n",
    ),
    Mutation(
        "Nach einem gescheiterten Update sagt niemand, warum",
        UPDATES,
        "        computer.write(\n            _FAILED_UPDATE,\n",
        "        computer.say(\n",
    ),
    Mutation(
        "Die Nachricht vom gescheiterten Update bleibt für immer",
        UPDATES,
        "            computer.remove(_FAILED_UPDATE)\n",
        "",
    ),
    Mutation(
        "Ein Desktop und das Fenster streiten um den Bildschirm",
        UPDATES,
        "        if self.host.has_desktop:\n",
        "        if False:\n",
    ),
    Mutation(
        "Die Installation beginnt auf jedem Ubuntu",
        HOST,
        '        if system != ("ubuntu", "26.04"):\n',
        '        if system[0] != "ubuntu":\n',
    ),
    Mutation(
        "Beim Holen der Pakete startet Ubuntu Dienste neu",
        HOST,
        '_QUIETLY: Final = {"DEBIAN_FRONTEND": "noninteractive", "NEEDRESTART_SUSPEND": "1"}',
        '_QUIETLY: Final = {"DEBIAN_FRONTEND": "noninteractive"}',
    ),
    Mutation(
        "Die Regeln für apt kommen erst nach den Paketen",
        HOST,
        "            if self._computer.target_of(place) is None:\n                text",
        "            if False:\n                text",
    ),
    Mutation(
        "Der Weg zurück stammt aus der Version auf Probe",
        HOST,
        "        text = "
        'self._computer.read(f"{release.folder}/deploy/system/{_WAY_BACK_UNIT}")\n'
        '        place = f"{UNITS}/{_WAY_BACK_UNIT}"\n'
        "        if text is not None and self._computer.read(place) != text:\n"
        "            self._computer.write(place, text)\n",
        '        place = f"{UNITS}/{_WAY_BACK_UNIT}"\n'
        '        self._point(place, f"{CURRENT}/deploy/system/{_WAY_BACK_UNIT}")\n',
    ),
    Mutation(
        "Nach dem Ausschalten startet der Service nicht von selbst",
        HOST,
        '    f"{UNITS}/multi-user.target.wants/{SERVICE}": SERVICE,\n',
        "",
    ),
    Mutation(
        "Eine alte Installation verliert, was jemand dort geschrieben hat",
        HOST,
        "            computer.move(PROGRAM, _PROGRAM_BEFORE)\n",
        "            computer.remove(PROGRAM)\n",
    ),
    Mutation(
        "Eine Maschine, die nicht antwortet, gilt als ausgeschaltet",
        UPDATES,
        "        if self._is_active(SERVICE) and self._computer.health() is None:\n"
        "            raise Failure(_NOT_OFF)\n",
        "",
    ),
    Mutation(
        "Fremde Pakete bauen als root",
        BUILDER,
        '                *("runuser", "-u", _BUILDER, "--", "setpriv", "--no-new-privs"),\n',
        "",
    ),
    Mutation(
        "Beim Bauen lassen sich Rechte gewinnen", BUILDER, ', "setpriv", "--no-new-privs"),', "),"
    ),
    Mutation(
        "Als root holt pip noch etwas aus dem Netz",
        BUILDER,
        '"install", "--quiet", "--no-index",',
        '"install", "--quiet",',
    ),
    Mutation(
        "Gebaut wird, bis die Platte voll ist",
        BUILDER,
        "    if free < _NEEDED_MEGABYTES:\n",
        "    if False:\n",
    ),
    Mutation(
        "Ein Update wechselt nie zu main",
        SOURCE,
        "    follows_main = _MAIN in found and found[_MAIN] >= "
        "found.get(source.branch, (0, 0, 0))\n",
        "    follows_main = source.branch not in found\n",
    ),
    Mutation(
        "Ein Update geht auf ein älteres main zurück",
        SOURCE,
        "    follows_main = _MAIN in found and found[_MAIN] >= "
        "found.get(source.branch, (0, 0, 0))\n",
        "    follows_main = _MAIN in found\n",
    ),
    Mutation(
        "Versionen werden als Text verglichen",
        SOURCE,
        "(int(found[1]), int(found[2]), int(found[3]))",
        "(found[1], found[2], found[3])",
    ),
    Mutation(
        "Ein Zweig, den es nicht mehr gibt, beendet jedes Update",
        SOURCE,
        "            complaints.append(str(failure))\n            continue\n",
        "            raise\n",
    ),
    Mutation(
        "Nach einem Stromausfall ist eine neue Datei leer",
        COMPUTER,
        "                self._onto_the_disk(file.fileno())\n",
        "",
    ),
    Mutation(
        "Eine halb geschriebene Datei gilt",
        COMPUTER,
        '        new = path.with_name(f".{path.name}.new")\n'
        "        new.unlink(missing_ok=True)\n"
        "        try:\n",
        "        new = path\n        new.unlink(missing_ok=True)\n        try:\n",
    ),
    Mutation(
        "Ein geschlossenes Terminal beendet die Probezeit",
        COMPUTER,
        "(signal.SIGINT, signal.SIGTERM, signal.SIGHUP)",
        "(signal.SIGINT, signal.SIGTERM)",
    ),
    Mutation(
        "Hört niemand mehr zu, bricht das Update ab",
        COMPUTER,
        "        except OSError:\n            sys.stdout",
        "        except ValueError:\n            sys.stdout",
    ),
    Mutation(
        "Zwei Updates laufen zugleich",
        COMPUTER,
        "                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)\n",
        "                pass\n",
    ),
    Mutation(
        "Ohne einen Menschen gilt jede Frage als bejaht",
        COMPUTER,
        "        if not sys.stdin.isatty():\n            return False\n",
        "        if not sys.stdin.isatty():\n            return True\n",
    ),
    Mutation(
        "Zwei Netze mit demselben Bereich: Die Karte antwortet nur manchmal",
        CARD_PORT,
        "            if ipaddress.ip_interface(address).network.overlaps(network):\n",
        "            if False:\n",
    ),
    Mutation(
        "Der Rechner nimmt sich die Adresse der Karte",
        CARD_PORT,
        "(1 if int(ipaddress.ip_address(card)) % 256 != 1 else 2)",
        "1",
    ),
    Mutation(
        "Für die Karte wird auch das WLAN angeboten",
        CARD_PORT,
        ' or (folder / "wireless").exists()',
        "",
    ),
    Mutation(
        "Ein leerer Bildschirm gilt als Bild",
        SCREEN_RULES,
        "    return len(colours) < _EMPTY_BELOW_COLOURS\n",
        "    return len(colours) < 2\n",
    ),
    Mutation(
        "Ein halbes Bild gilt als leer",
        SCREEN_RULES,
        "    if head is None or len(picture) - head.end() != int(head[1]) * "
        "int(head[2]) * 3:\n"
        "        return None\n",
        "    if head is None or len(picture) - head.end() != int(head[1]) * "
        "int(head[2]) * 3:\n"
        "        return True\n",
    ),
    Mutation(
        "Das Fenster öffnet fremde Adressen",
        SCREEN_RULES,
        "        return (wanted.scheme, wanted.hostname, wanted.port) == "
        "(own.scheme, own.hostname, own.port)\n",
        '        return wanted.scheme in {"http", "https"}\n',
    ),
    Mutation(
        "Auf einem langsamen Rechner lädt die Seite ohne Ende neu",
        SCREEN_RULES,
        "        self._limit = min(2 * self._limit, self.at_most_seconds)\n",
        "",
    ),
    Mutation(
        "Nach einem langsamen Start bleibt eine eingefrorene Seite lange stehen",
        SCREEN_RULES,
        "            self._limit = self.at_first_seconds\n",
        "            pass\n",
    ),
    Mutation(
        "Ohne 3D-Vorschau bleibt es bei der ersten Art zu zeichnen",
        SCREEN_RULES,
        "            if self.seen.get(way, (True, True)) == (True, True):\n",
        "            if self.seen.get(way, (True, True))[0]:\n",
    ),
    Mutation(
        "Nach dem Austausch der Grafikkarte gilt, was mit der alten ging",
        SCREEN_RULES,
        '            if document["computer"] == computer:\n',
        "            if True:\n",
    ),
    Mutation(
        "Ohne Service steht nicht da, dass sich die Maschine nicht anhalten lässt",
        SCREEN_RULES,
        "<p><strong>Anhalten lässt sich die Maschine von hier aus gerade nicht.</strong>\n"
        "Im Notfall hält nur der Not-Aus sie an.</p>",
        "",
    ),
    Mutation(
        "systemd beendet den Echtzeitteil zusammen mit dem Starter",
        MACHINE_UNIT,
        "KillMode=process\n",
        "KillMode=mixed\n",
    ),
    Mutation(
        "LinuxCNC läuft ohne Echtzeit, weil ihm die Rechte fehlen",
        MACHINE_UNIT,
        "ProtectHome=yes\n",
        "ProtectHome=yes\nProtectKernelTunables=yes\n",
    ),
    Mutation(
        "LinuxCNC bekommt zum Anhalten zu wenig Zeit",
        MACHINE_UNIT,
        "TimeoutStopSec=60\n",
        "TimeoutStopSec=20\n",
    ),
    Mutation(
        "Ein zu großes Programm beendet die Maschine", SERVICE_UNIT, "OOMPolicy=continue\n", ""
    ),
    Mutation(
        "Ein hängender Service bleibt stehen",
        SERVICE_UNIT,
        "WatchdogSec=60\n",
        "WatchdogSec=600000\n",
    ),
    Mutation(
        "Der Service darf das Programm ändern, das root startet",
        SERVICE_UNIT,
        "ProtectSystem=strict\n",
        "ProtectSystem=yes\n",
    ),
    Mutation("Der Service kann sich Rechte verschaffen", SERVICE_UNIT, "NoNewPrivileges=yes\n", ""),
    Mutation(
        "systemd gibt den Service nach fünf Versuchen auf",
        SERVICE_UNIT,
        "StartLimitIntervalSec=0\n",
        "",
    ),
    Mutation(
        "Jedes Konto darf den Echtzeitteil starten",
        MACHINE_SOCKET,
        "SocketMode=0660\n",
        "SocketMode=0666\n",
    ),
    Mutation("Zwei Starter zugleich", MACHINE_SOCKET, "MaxConnections=1\n", "MaxConnections=2\n"),
    Mutation(
        "Ein beendetes Fenster bleibt weg", SCREEN_UNIT, "Restart=always\n", "Restart=on-failure\n"
    ),
    Mutation(
        "Das Fenster wartet auf den Service, statt es zu sagen",
        SCREEN_UNIT,
        "After=xorian-way-back.service\n",
        "After=xorian-way-back.service xoriand.service\n",
    ),
    Mutation(
        "Den Weg zurück geht das Werkzeug der neuen Version",
        WAY_BACK_UNIT,
        "/opt/xoriancnc/way-back/deploy/xoriancnc",
        "/opt/xoriancnc/current/deploy/xoriancnc",
    ),
    Mutation(
        "Nach einem Stromausfall startet zuerst die neue Version",
        WAY_BACK_UNIT,
        "Before=sockets.target xorian-machine.socket xoriand.service xorian-screen.service\n",
        "Before=sockets.target\n",
    ),
    Mutation(
        "Von einem Stick lässt sich etwas ausführen",
        STICK_SCRIPT,
        "options=nosuid,nodev,noexec,noatime",
        "options=nosuid,nodev,noatime",
    ),
    Mutation(
        "Ein schreibgeschützter Stick geht gar nicht",
        STICK_SCRIPT,
        ' || mount -o "$options,ro" "$device" "$place"',
        "",
    ),
    Mutation(
        "Ubuntu spielt mitten im Programm Updates ein",
        APT_RULES,
        'APT::Periodic::Unattended-Upgrade "0";',
        'APT::Periodic::Unattended-Upgrade "1";',
    ),
    Mutation(
        "Nach einem apt startet Ubuntu den Service neu",
        RESTART_RULES,
        "$nrconf{override_rc}{qr(^xorian)} = 0;\n",
        "",
    ),
    Mutation(
        "Ein zweites Fenster gilt als der Bildschirm der Maschine",
        STATUS_STREAM,
        '"has_screen": any(session.is_screen for session in operators),',
        '"has_screen": bool(operators),',
    ),
    Mutation(
        "Die Installation fragt den Service über einen Proxy",
        COMPUTER,
        "urllib.request.build_opener(urllib.request.ProxyHandler({}))",
        "urllib.request.build_opener()",
    ),
    Mutation(
        "Fremde Bausteine kommen in irgendeiner Version",
        BUILDER,
        '"--wheel-dir", f"{_WORK}/wheels", "--constraint", f"{source}/service/constraints.txt"),',
        '"--wheel-dir", f"{_WORK}/wheels"),',
    ),
    Mutation(
        "Die erste Installation will einen Dienst beenden, den es noch nicht gibt",
        UPDATES,
        "        if self._is_known(SERVICE):\n",
        "        if True:\n",
    ),
    Mutation(
        "Die Installation wartet nicht, bis Ubuntu mit seinen Updates fertig ist",
        HOST,
        "        self._wait_for_ubuntu()\n",
        "",
    ),
    Mutation(
        "Die Installation wartet ohne Ende auf Ubuntu",
        HOST,
        "if computer.now() > end:",
        "if False:",
    ),
    Mutation(
        "Die Sperre von apt erkennt niemand",
        COMPUTER,
        "            except (BlockingIOError, PermissionError):\n                return True\n",
        "            except (BlockingIOError, PermissionError):\n                return False\n",
    ),
    Mutation(
        "Der Anschluss der Karte lässt sich mitten in der Fahrt umstellen",
        CLI,
        "            updates.refuse_unless_off()\n\n            def choose(",
        "            def choose(",
    ),
    Mutation(
        "Wer beim Auswählen die Maschine einschaltet, verliert die Karte",
        CLI,
        "                updates.refuse_unless_off()\n                return port\n",
        "                return port\n",
    ),
)

# Zurzeit ist kein Test bekannt, der ein falsches Verhalten festschreibt.
CORRECTIONS: tuple[Mutation, ...] = ()


class UnusableMutationError(RuntimeError):
    """Die Änderung passt nicht zum heutigen Quelltext oder ergibt keinen lauffähigen Code."""


def first_red_test(returncode: int, stdout: str) -> str | None:
    """Lies aus einem Lauf mit ``pytest -q -x``, welcher Test zuerst rot wurde."""
    if returncode == 0:
        return None
    match = re.search(r"^(?:FAILED|ERROR) \S+?::([^\s\[]+)", stdout, re.MULTILINE)
    if match is None:
        # Lässt sich schon eine Testdatei nicht laden, hat kein Test etwas bemerkt.
        raise UnusableMutationError("Tests lassen sich nicht laden")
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
        shutil.copy(REPOSITORY / ".gitignore", copy)
        if mutation is not None:
            _apply(mutation, copy / mutation.path)
        own, others = _tests_in_order(copy / "service" / "tests", mutation)
        says_why = mutation is None
        return _first_red_test_in(own, copy, says_why=says_why) or _first_red_test_in(
            others, copy, says_why=says_why
        )


def _first_red_test_in(files: Sequence[Path], copy: Path, *, says_why: bool) -> str | None:
    if not files:
        return None
    options = ("-q", "-x", "-m", "not linuxcnc", "-p", "no:cacheprovider")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pytest", *options, *map(str, files)],
            cwd=copy / "service",
            capture_output=True,
            text=True,
            timeout=TEST_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        message = f"Tests finden in {TEST_TIMEOUT_SECONDS} s kein Ende"
        raise UnusableMutationError(message) from None
    if result.returncode == pytest.ExitCode.NO_TESTS_COLLECTED:
        return None  # In diesen Dateien braucht jeder Test LinuxCNC.
    if result.returncode and says_why:
        print(result.stdout[-6000:], file=sys.stderr)  # Sonst sähe in der CI niemand, woran es lag.
    return first_red_test(result.returncode, result.stdout)


def _tests_in_order(directory: Path, mutation: Mutation | None) -> tuple[list[Path], list[Path]]:
    """Nenne die Testdateien für die geänderte Datei und danach alle übrigen.

    Meist genügen die eigenen, dann laden die übrigen gar nicht erst. Von denen kommen die
    wartenden zuletzt. Am Ergebnis ändert die Reihenfolge nichts.
    """
    if mutation is not None and mutation.path == mutation.file:
        names = next(
            tests for place, tests in DEPLOY_TESTS.items() if mutation.file.startswith(place)
        )
        return [directory / name for name in names], []
    module = mutation.file.removesuffix(".py").replace("/", ".") if mutation else ""
    named_alike = f"test_{module.rpartition('.')[2]}.py"
    first = FIRST_TESTS.get(mutation.file, (named_alike,)) if mutation else ()
    files = [path for path in sorted(directory.glob("test_*.py")) if path.name not in UNRELATED]
    own = [path for name in first for path in files if path.name == name]
    others = [path for path in files if path not in own]
    others.sort(key=lambda path: (module not in path.read_text("utf-8"), path.name in WAITING))
    return own, others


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


def share(part: str) -> slice:
    """Lies ``2/3`` als „jede dritte Änderung ab der zweiten“."""
    match = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", part)
    if match is None or int(match[1]) > int(match[2]):
        raise argparse.ArgumentTypeError(f"{part!r} is not a part like 2/3")
    return slice(int(match[1]) - 1, None, int(match[2]))


def main(argv: Sequence[str] | None = None) -> int:
    """Prüfe alle oder ausgewählte Änderungen und liefere einen Exit-Code für die CI."""
    parser = argparse.ArgumentParser(
        description="Check whether the tests notice deliberate faults."
    )
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1, help="Parallel test runs")
    parser.add_argument("--only", default="", help="Run only changes whose name contains this text")
    parser.add_argument(
        "--part", type=share, default="1/1", help="Run only this part of the list, like 2/3"
    )
    arguments = parser.parse_args(argv)
    changes = [
        (item, item in CORRECTIONS)
        for item in (*FAULTS, *CORRECTIONS)
        if arguments.only.lower() in item.name.lower()
    ][arguments.part]
    if not changes:
        parser.error(f"no change contains {arguments.only!r}")
    try:
        broken = first_failing_test(None)
    except UnusableMutationError as error:
        broken = str(error)
    if broken is not None:
        print(f"Tests sind schon ohne absichtlichen Fehler rot: {broken}", file=sys.stderr)
        return 1
    results: list[tuple[str, str | None]] = []
    with ThreadPoolExecutor(max_workers=arguments.jobs) as executor:
        for result in executor.map(lambda change: judge(change[0], correction=change[1]), changes):
            print(result[0], flush=True)
            results.append(result)
    noticed = sum(line.startswith("bemerkt") for line, _ in results)
    faults = sum(not correction for _, correction in changes)
    print(f"\nBemerkt: {noticed} von {faults} absichtlichen Fehlern")
    problems = [problem for _, problem in results if problem is not None]
    if problems:
        print("\nZu klären:\n- " + "\n- ".join(problems), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
