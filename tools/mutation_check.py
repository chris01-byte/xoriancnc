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
# Prüfen nur Werkzeuge und Skripte, nicht den Service, und kosten je Durchlauf mehrere Sekunden.
UNRELATED = (
    "test_console_tools.py",
    "test_deploy_scripts.py",
    "test_installation.py",
    "test_integration_guard.py",
    "test_mutation_check.py",
    "test_wiki.py",
)
# Starten Prozesse und warten auf sie. Sie laufen zuletzt, meist ist der Fehler dann schon bemerkt.
WAITING = ("test_control.py", "test_runtime_supervisor.py", "test_preview_service.py")
# Nur ein Netz. Der Service braucht in der CI etwa 80 s, die Installation bis zu zehn Minuten, wenn
# vier Durchläufe sich einen Rechner teilen.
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
JOB = "core/preview/job.py"
ARCS = "core/preview/arcs.py"
INTERPRETER = "core/preview/interpreter.py"
PROGRAM_TEXT = "core/preview/program_text.py"
WORKER = "core/preview/worker.py"
PREVIEWS = "core/preview/service.py"
UNSAFE_CODE = "core/unsafe_code.py"
ROUTE = "core/route.py"
RUN_COPY = "core/run_copy.py"
PROGRAM_CHECK = "core/program_check.py"
PROGRAM_RUNNER = "core/program_runner.py"
RELEASE_CHAIN = "core/machine/release_chain.py"
CONTROL = "core/machine/control.py"
APP = "xoriand/app.py"
PROFILE_MANAGER = "core/profile_manager.py"
OPERATION_LOG = "core/operation_log.py"
LOOP_LAG = "api/loop_lag.py"
LIFESIGN = "xoriand/lifesign.py"
ERRORS = "core/errors.py"
BUILD_SCRIPT = "deploy/build.sh"
INSTALL_SCRIPT = "deploy/install.sh"
UPDATE_SCRIPT = "deploy/update.sh"
REST_SCRIPT = "deploy/require-rest.sh"
KIOSK_SCRIPT = "deploy/kiosk-session.sh"
SERVICE_UNIT = "deploy/systemd/xoriand.service"
KIOSK_UNIT = "deploy/systemd/xorian-kiosk.service"
LOGIN_RULES = "deploy/logind/xoriancnc.conf"
LAN_SETUP = "deploy/configure-lan-access.py"
PARAMETERS = "core/parameter_file.py"
ZERO_POINTS = "core/zero_points.py"
TYPED_LINE = "core/typed_line.py"
COMPARISON = "core/preview/comparison.py"
ZERO_HEIGHT = "core/preview/zero_height.py"
ZERO_QUESTIONS = "core/zero_questions.py"
TOOL_TABLE_STORE = "core/tool_table.py"

# Womit ein Durchlauf beginnt, wenn die passende Testdatei nicht heißt wie das Modul.
FIRST_TESTS = {
    PROCESS: ("test_machine_process.py", "test_operations.py"),
    JOGS: ("test_operations.py",),
    DRIVER: ("test_operations.py",),
    OFFSETS: ("test_operations.py",),
    TOOL_CHANGE: ("test_operations.py",),
    SIMULATOR: ("test_simulator_runtime.py", "test_custom_hal.py"),
    CONFIGURATION: ("test_simulator_configuration.py",),
    RELEASE_CHAIN: ("test_simulator_configuration.py",),
    STATE_MACHINE: ("test_state_machine.py", "test_unavailable_functions.py"),
    STATUS_STREAM: (
        "test_access.py",
        "test_network_access.py",
        "test_command_stream.py",
        "test_program_http.py",
        "test_log_http.py",
        "test_health_and_static_hosting.py",
        "test_status_stream.py",
    ),
    ACCESS: ("test_access.py", "test_network_access.py"),
    ACCESS_KEY: ("test_access.py",),
    NETWORK_ACCESS: ("test_network_access.py", "test_status_stream.py"),
    CUSTOM_HAL: ("test_custom_hal.py",),
    PROGRAM_STORE: ("test_program_store.py",),
    APP: ("test_app.py", "test_runtime_supervisor.py"),
    PROFILE: ("test_profile.py",),
    STATUS_READER: ("test_status_stream.py",),
    STATUS_FIELDS: ("test_commands.py", "test_tool_table.py"),
    MESSAGE_STORE: ("test_command_stream.py",),
    COMMANDS: ("test_commands.py", "test_tool_table.py", "test_program_runner.py"),
    RECORDER: ("test_preview.py", "test_approach.py", "test_zero_height.py"),
    TOOL_DATA: ("test_program_check.py", "test_operations.py"),
    INTERPRETER: ("test_preview.py", "test_comparison.py"),
    JOB: ("test_preview.py", "test_comparison.py"),
    APPROACH: ("test_approach.py",),
    PROGRAM_TEXT: ("test_preview.py",),
    ZERO_HEIGHT: ("test_zero_height.py", "test_preview.py"),
    WORKER: ("test_preview.py", "test_preview_service.py"),
    PREVIEWS: ("test_preview_service.py",),
    PROFILE_MANAGER: ("test_profile_management.py", "test_app.py"),
    ERRORS: ("test_app.py", "test_tool_table.py", "test_operation_log.py"),
}
# Skripte und Units prüfen nur diese Tests. Die übrigen kämen auch mit dem ärgsten Fehler darin aus.
SCRIPT_TESTS = {
    KIOSK_SCRIPT: ("test_deploy_scripts.py",),
    LAN_SETUP: ("test_network_access.py",),
}
# Die einen dauern Sekunden, die anderen Minuten.
ANY_SCRIPT_TESTS = ("test_deploy_scripts.py", "test_installation.py")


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
        "ends_on_top=end[2] + self._tool_offset[2] > -_ON_TOP_MM,",
        "ends_on_top=end[2] > -_ON_TOP_MM,",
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
        'self._follow_approach(end, is_rapid=motion == "rapid")',
        "self._follow_approach(end, is_rapid=True)",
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
        "await self._operator_sets(action, params, arrived_at, partial(act_of, line))",
        "await self._send(action, params, arrived_at)",
    ),
    Mutation(
        "Dass jemand das Nullpunktsystem gewählt hat, merkt sich niemand",
        COMMANDS,
        "await self._operator_sets(action, params, arrived_at, partial(_choosing, chosen))",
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
        "            _raise_if(check_command(action, basis.state))\n",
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
        "            if known is not None and known != self._saved_known:\n",
        "            if False:\n",
    ),
    Mutation(
        "Was der Bediener ändert, bemerkt der Service erst beim nächsten Kommando",
        PARAMETERS,
        "        self.zero_points.follow(ZeroPoints.read(content), finished)\n",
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
        "self._system, self._wcs = index, (x * _MM, y * _MM, z * _MM)",
        "self._wcs = (x * _MM, y * _MM, z * _MM)",
    ),
    Mutation(
        "Nur das erste Nullpunktsystem eines Programms merkt sich die Vorschau",
        RECORDER,
        "systems=tuple(map(self._with_its_shift, self._systems.values())),",
        "systems=tuple(map(self._with_its_shift, self._systems.values()))[:1],",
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
        "Heben sich zwei Änderungen auf, fragt der Dialog trotzdem",
        PROGRAM_RUNNER,
        "        if altogether is None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Was erst zusammen einen Unterschied macht, nennt niemand",
        PROGRAM_RUNNER,
        "return matters or [(one, altogether) for one in found]",
        "return matters",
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
        "Ein Nullpunkt, mit fremder Drehung gesetzt, gilt als richtig",
        ZERO_POINTS,
        "axis == 2 or _same(now, known, rotation_number(system))",
        "True",
    ),
    Mutation(
        "Gedreht hängt X scheinbar nicht an der Verschiebung in Y",
        OFFSETS,
        "frozenset({0, 1} if self.rotation_deg and axis < 2 else {axis})",
        "frozenset({axis})",
    ),
    Mutation(
        "Eine fremde Drehung macht auch Z zweifelhaft",
        ZERO_POINTS,
        "axis == 2 or _same(now, known, rotation_number(system))",
        "_same(now, known, rotation_number(system))",
    ),
    Mutation(
        "Nach einem abgebrochenen Wechsel lässt sich Z mit der Länge des alten Werkzeugs nullen",
        OPERATIONS,
        "wrong_axes(offsets.tool, spindle, aborted)",
        "wrong_axes(offsets.tool, spindle, None)",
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
        "In MDI mit der Länge eines anderen Werkzeugs genullt, gilt Z als richtig",
        ZERO_POINTS,
        "    if wrong_axes & now.offsets(system).axes_together(axis):\n",
        "    if False:\n",
    ),
    Mutation(
        "Dass in einem gedrehten System X auch an Y hängt, fällt beim Nullen nicht auf",
        ZERO_POINTS,
        "    if wrong_axes & now.offsets(system).axes_together(axis):\n",
        "    if axis in wrong_axes:\n",
    ),
    Mutation(
        "Die Rückfrage nach dem Nullpunktsystem vergisst, wer es von Hand gewählt hat",
        ZERO_POINTS,
        "act.system if act.chooses_system or act.system in systems else",
        "act.system if act.system in systems else",
    ),
    Mutation(
        "Wer in G55 nullt, wird bei einem Programm für G54 nicht gefragt",
        ZERO_POINTS,
        "else max(systems, default=0)",
        "else 0",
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
        "Dass ein anderes Nullpunktsystem gilt als zuletzt, fällt nicht auf",
        ZERO_QUESTIONS,
        "    if now.system != mine.system:\n",
        "    if False:\n",
    ),
    Mutation(
        "Nach einem Stopp in G55 erklärt der Dialog, das Programmende sei schuld",
        ZERO_QUESTIONS,
        "        if now == 1\n",
        "        if True\n",
    ),
    Mutation(
        "Nach einer zurückgeholten Verschiebung fragt niemand",
        ZERO_QUESTIONS,
        "    if not _is_close(_values(now, SUSPENDED_SHIFTS), _NO_SHIFT):\n",
        "    if False:\n",
    ),
    Mutation(
        "Nur nach dem Nullpunkt G54 fragt der Dialog",
        ZERO_QUESTIONS,
        "(*map(numbers_of, _SYSTEMS), *FIXED_PLACES.values())",
        "(numbers_of(1), *FIXED_PLACES.values())",
    ),
    Mutation(
        "Nach einem unklaren Nullpunkt fragt niemand",
        ZERO_QUESTIONS,
        "changed = now.changed_from(mine) | known.unclear",
        "changed = now.changed_from(mine)",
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
        "Wer G55 wählt und in G54 nullt, wird nicht gefragt",
        ZERO_QUESTIONS,
        "    if not first.is_chosen and first.system != known.points.system:\n",
        "    if not first.is_chosen:\n",
    ),
    Mutation(
        "Nach demselben Wechsel des Systems fragt der Dialog zweimal",
        ZERO_QUESTIONS,
        "    if not first.is_chosen and first.system != known.points.system:\n",
        "    if False:\n",
    ),
    Mutation(
        "Auch zu Ende gelaufen, gilt eine getippte Zeile für immer als unklar",
        COMMANDS,
        "memory.accepted(answer.id)",
        "memory.accepted(None)",
    ),
    Mutation(
        "„G10 L20 P0“ in einer getippten Zeile gilt für G54 statt für das jetzige System",
        TYPED_LINE,
        "target = round(place) or system",
        "target = round(place) or 1",
    ),
    Mutation(
        "Wählt eine getippte Zeile auch das System, zählt der Nullpunkt für das alte",
        TYPED_LINE,
        "            system, chooses_system = number, True\n",
        "            chooses_system = True\n",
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
        "Auch bei „G10 L2“ in MDI gilt eine zurückgenommene Verschiebung als erledigt",
        TYPED_LINE,
        '            if block.has("l", 20.0):\n',
        "            if True:\n",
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
        " & offsets.axes_together(index):",
        " & {index}:",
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
        "Was eine getippte Zeile ausrechnet, gilt als gesehen",
        ZERO_POINTS,
        "is_doubtful = act.is_computed and bool(unknown)",
        "is_doubtful = False",
    ),
    Mutation(
        "Auch wer alles kennt, darf in MDI nicht rechnen",
        ZERO_POINTS,
        "is_doubtful = act.is_computed and bool(unknown)",
        "is_doubtful = act.is_computed",
    ),
    Mutation(
        "Wer mit einem unklaren Nullpunkt rechnet, kennt scheinbar das Ergebnis",
        ZERO_POINTS,
        "- {SYSTEM} | unclear\n",
        "- {SYSTEM}\n",
    ),
    Mutation(
        "Nach jedem Programm in G55 gilt eine gerechnete Zeile als unklar",
        ZERO_POINTS,
        "- {SYSTEM} | unclear\n",
        "| unclear\n",
    ),
    Mutation(
        "Ein unklarer Nullpunkt mit derselben Zahl wie vorher gilt als richtig",
        ZERO_POINTS,
        "            points = points.moved(number, ELSEWHERE_MM)\n",
        "            pass\n",
    ),
    Mutation(
        "Dreht er eine verschobene Null weg, sagt es ihm niemand",
        ZERO_POINTS,
        "self.unclear | self._turned_away(points)",
        "self.unclear",
    ),
    Mutation(
        "Nennt er in einem gedrehten System beide Zahlen, fragt der Dialog trotzdem",
        ZERO_POINTS,
        "if len(act.numbers & {*pair}) == 1 for",
        "if act.numbers & {*pair} for",
    ),
    Mutation(
        "In einem gedrehten System gelten nach „G10 L20 X0“ beide Achsen als gesetzt",
        ZERO_POINTS,
        "            points = points.with_place(number, now)\n",
        "            points = points.taking(numbers_of(_ORIGINS[number][0]), now)\n",
    ),
    Mutation(
        "„G10 L20 P10“ in MDI legt das Gedächtnis lahm",
        TYPED_LINE,
        "place is not None and 0 <= place <= len(SYSTEM_CODES):",
        "place is not None:",
    ),
    Mutation(
        "Schon eine genullte Achse wählt das System",
        ZERO_POINTS,
        "is_all = bool(act.origins) and here <= set_by_hand",
        "is_all = bool(act.origins)",
    ),
    Mutation(
        "In G54 alles neu genullt, fragt der Dialog trotzdem nach G55",
        ZERO_POINTS,
        "is_all = bool(act.origins) and here <= set_by_hand",
        "is_all = False",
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
        "                memory.done()\n",
        "                memory.accepted(None)\n",
    ),
    Mutation(
        "Der Knopf „Null“ nimmt auch die Verschiebung des Bedieners zurück",
        COMMANDS,
        "is_foreign = shift in basis.zero.changed_from(known.points)",
        "is_foreign = True",
    ),
    Mutation(
        "Der Knopf „Null“ lässt stehen, was ein Programm verschoben hat",
        COMMANDS,
        "is_foreign = shift in basis.zero.changed_from(known.points)",
        "is_foreign = False",
    ),
    Mutation(
        "Dass die Länge nicht zum Werkzeug passt, erfährt das Gedächtnis nicht",
        COMMANDS,
        "basis.zero, basis.wrong_axes, basis.finished_command)",
        "basis.zero, frozenset(), basis.finished_command)",
    ),
    Mutation(
        "„Null“ nimmt die Verschiebung der Achse nicht zurück",
        OPERATIONS,
        "        if clears_shift and offsets.g92[index] != 0:\n",
        "        if False:\n",
    ),
    Mutation(
        "Der Maschinenprozess nimmt jede Verschiebung zurück, auch ungefragt",
        OPERATIONS,
        "        if clears_shift and offsets.g92[index] != 0:\n",
        "        if offsets.g92[index] != 0:\n",
    ),
    Mutation(
        "Z lässt sich mit der Länge eines anderen Werkzeugs auf 0 setzen",
        OPERATIONS,
        "        if wrong_axes(offsets.tool, spindle, aborted) & offsets.axes_together(index):\n",
        "        if False:\n",
    ),
    Mutation(
        "Mit falscher Länge lassen sich auch X und Y nicht nullen",
        OPERATIONS,
        "        if wrong_axes(offsets.tool, spindle, aborted) & offsets.axes_together(index):\n",
        "        if wrong_axes(offsets.tool, spindle, aborted):\n",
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
        '        if run.outcome != "finished" or run.height_confirmed:\n',
        "        if True:\n",
    ),
    Mutation(
        "Auch wer nachgesehen hat, wird nach dem nächsten Lauf wieder gefragt",
        OPERATIONS,
        '        if run.outcome != "finished" or run.height_confirmed:\n',
        '        if run.outcome != "finished":\n',
    ),
    Mutation(
        "Dass gerade alles verschoben ist, sagt der Status nicht",
        READINGS,
        '"shifted": any(offsets.g92),',
        '"shifted": False,',
    ),
    Mutation(
        "Neue Dateien, die leer ankamen, gelten als vollständig",
        UPDATE_SCRIPT,
        'with_pulled_files ADMT diff --quiet "$target"',
        'with_pulled_files a diff --quiet "$target"',
    ),
    Mutation(
        "Wo vorher ein Ordner war, liegt die neue Datei beim Aufräumen im Weg",
        UPDATE_SCRIPT,
        "    with_pulled_files A rm || return 1\n"
        '    with_pulled_files a restore --source="$before" || return 1\n',
        '    with_pulled_files a restore --source="$before" || return 1\n'
        "    with_pulled_files A rm || return 1\n",
    ),
    Mutation(
        "Lehnt update.sh ab, bleiben angehaltene Dienste stehen",
        UPDATE_SCRIPT,
        "trap start_both EXIT\n",
        "",
    ),
    Mutation(
        "Mit einem halb angekommenen Stand lässt sich installieren",
        INSTALL_SCRIPT,
        '  [[ ! -s "$repository_root/.half-pulled" ]] \\\n',
        "  true \\\n",
    ),
    Mutation(
        "Dürfen alle Dateien ausgeführt werden, gelten sie als geändert",
        INSTALL_SCRIPT,
        " -c core.fileMode=false",
        "",
    ),
    Mutation(
        "Fehlt den Skripten das Recht dazu, startet der Kiosk nach dem Einrichten nie",
        INSTALL_SCRIPT,
        '  chmod a+x "$script_directory"/*.sh\n',
        "",
    ),
    Mutation(
        "Mit anderen Rechten kopiert, scheitert jedes Update an „lokalen Änderungen“",
        UPDATE_SCRIPT,
        "-c core.fsync=all -c core.fileMode=false",
        "-c core.fsync=all",
    ),
    Mutation(
        "Mit anderen Rechten kopiert, gilt ein ganzer Stand als halber",
        UPDATE_SCRIPT,
        "git -c core.fileMode=false --literal-pathspecs",
        "git --literal-pathspecs",
    ),
    Mutation(
        "Ein unlesbarer Vermerk bleibt liegen, und install.sh verlangt jedes Mal update.sh",
        UPDATE_SCRIPT,
        '    rm -f "$half_pulled"\n    return 0\n',
        "    return 0\n",
    ),
    Mutation(
        "Gehört der Ordner jemand anderem, lässt er sich nicht einrichten",
        INSTALL_SCRIPT,
        "git -c safe.directory='*' -c core.fileMode=false",
        "git -c core.fileMode=false",
    ),
    Mutation(
        "Der Weg aus einem halben Stand scheitert an der Sperre von git",
        INSTALL_SCRIPT,
        "archive HEAD deploy | sudo tar -x -C '$repository_root' && sync",
        "restore -- deploy && sync",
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
        "        if preview.spindle_speed_line is not None:\n",
        "        if False:\n",
    ),
    Mutation(
        "Dass vor M3 kein S steht, bemerkt die Vorschau nicht",
        RECORDER,
        '        elif block.has("m", 3.0, 4.0) and not self._names_speed:\n',
        "        elif False:\n",
    ),
    Mutation(
        "Ein S in einem früheren Satz zählt nicht",
        RECORDER,
        "            self._names_speed = True\n",
        "            pass\n",
    ),
    Mutation(
        "Sätze mit M3 sieht sich die Vorschau nicht an",
        PROGRAM_TEXT,
        'rb"|m(?!0*(?:[0157-9]|',
        'rb"|m(?!0*(?:[013-57-9]|',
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
        "    if run_interrupted and preview",
        "    if False and preview",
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
        "Der Tausch der Fassungen vergisst die Oberfläche",
        BUILD_SCRIPT,
        'for place in "$repository_root/.venv" "$repository_root/ui/dist"; do',
        'for place in "$repository_root/.venv"; do',
    ),
    Mutation(
        "Nach dem Tausch steht in den Startzeilen noch der Ordner vom Bauen",
        BUILD_SCRIPT,
        "xargs -r sed -i",
        "xargs -r true",
    ),
    Mutation(
        "Fällt beim Tausch der Strom aus, weiß danach niemand mehr davon",
        BUILD_SCRIPT,
        '  [[ -e "$committed" ]] || return 0\n',
        '  [[ -e "$committed" ]] || return 0\n  rm -f "$committed"\n',
    ),
    Mutation(
        "Ein angefangener Tausch lässt sich nicht vollenden",
        BUILD_SCRIPT,
        '    [[ -e "$place.new" ]] || continue  # Dann ist sie schon an ihrem Platz.\n',
        "",
    ),
    Mutation(
        "Mit strenger umask geklont, darf der Dienst nichts lesen",
        BUILD_SCRIPT,
        "! -type l -exec chmod go+rX {} +",
        "! -type l -exec true {} +",
    ),
    Mutation(
        "Auch das Zugangswort in .git kann danach jeder lesen",
        BUILD_SCRIPT,
        'find "$repository_root" -path "$repository_root/.git" -prune -o ! -type l',
        'find "$repository_root" ! -type l',
    ),
    Mutation(
        "Das Update hört nicht auf die Antwort der zweiten Frage",
        UPDATE_SCRIPT,
        "|| die 'Update abgebrochen, es bleibt bei der alten Fassung.'",
        "|| true",
    ),
    Mutation(
        "Das Update tauscht auch, was mit dem Profil nicht startet",
        UPDATE_SCRIPT,
        "|| die 'Die neue Fassung kann mit diesem Profil nicht starten. Es bleibt bei der alten.'",
        "|| true",
    ),
    Mutation(
        "Nach einem gescheiterten Update hat die Maschine keinen Dienst",
        UPDATE_SCRIPT,
        "trap bring_back EXIT\n",
        "",
    ),
    Mutation(
        "Ein zweites Strg+C bricht im Update auch den Start des Dienstes ab",
        UPDATE_SCRIPT,
        "  trap '' HUP INT TERM  # Sonst bricht ein zweites Strg+C auch das hier ab.\n",
        "",
    ),
    Mutation(
        "Strg+C im falschen Augenblick beendet das Update ohne den Dienst",
        UPDATE_SCRIPT,
        "trap 'bring_back; exit 130' HUP INT TERM\n",
        "",
    ),
    Mutation(
        "Fällt nach git pull der Strom aus, sind die Skripte des Bildschirms leer",
        UPDATE_SCRIPT,
        "sync  # Sonst sind nach einem Stromausfall auch die Skripte leer",
        ":  # Sonst sind nach einem Stromausfall auch die Skripte leer",
    ),
    Mutation(
        "Nach einem gescheiterten git pull bleibt ein halber Stand liegen",
        UPDATE_SCRIPT,
        "  undo_half_a_pull || true\n",
        "",
    ),
    Mutation(
        "Das Update löscht eine eigene Datei, die der neuen Fassung im Weg ist",
        UPDATE_SCRIPT,
        'read-tree --dry-run -m -u "$before" "$target"; then',
        'cat-file -e "$target"; then',
    ),
    Mutation(
        "Nach einem Stromausfall bleibt git an seiner eigenen Sperre hängen",
        UPDATE_SCRIPT,
        "\\( -name '*.lock' -o -empty \\)",
        "-empty",
    ),
    Mutation(
        "Nach „git pull“ von Hand und einem Stromausfall scheitert jedes Update an git",
        UPDATE_SCRIPT,
        "\\( -name '*.lock' -o -empty \\)",
        "-name '*.lock'",
    ),
    Mutation(
        "Klagt git über den Ordner, nennt das Update keinen Ausweg",
        UPDATE_SCRIPT,
        'Fehlt das Netz?\n$broken"',
        'Fehlt das Netz?"',
    ),
    Mutation(
        "Das Update nimmt einem laufenden git die Sperre weg",
        UPDATE_SCRIPT,
        "pgrep -x git >/dev/null \\\n  || find",
        "find",
    ),
    Mutation(
        "Ein Vermerk, der nicht mehr auf die Platte kam, hält jedes Update auf",
        UPDATE_SCRIPT,
        'if [[ ! "$before $target" =~ ^[0-9a-f]{40,}\\ [0-9a-f]{40,}$ ]]; then',
        "if false; then",
    ),
    Mutation(
        "Nach einem Stromausfall ist auch der Bestand von git leer",
        UPDATE_SCRIPT,
        '"$repository_root" -c core.fsync=all',
        '"$repository_root"',
    ),
    Mutation(
        "Auch wenn alles angekommen ist, gilt der Vermerk über das Holen weiter",
        UPDATE_SCRIPT,
        'rm -f "$half_pulled"\nif [[ "$goes_over_to_main" == true ]]; then\n',
        'if [[ "$goes_over_to_main" == true ]]; then\n',
    ),
    Mutation(
        "Nach einem halben git pull scheitert jedes weitere Update",
        UPDATE_SCRIPT,
        "  local before='' target='' head\n",
        "  return 0\n",
    ),
    Mutation(
        "Das Zurücknehmen verwirft, was jemand im Repository geändert hat",
        UPDATE_SCRIPT,
        'reset --quiet "$before"',
        'reset --quiet --hard "$before"',
    ),
    Mutation(
        "Mit einer eigenen Änderung merkt das Update sich nicht, was es holt",
        UPDATE_SCRIPT,
        "if in_repository read-tree --dry-run",
        'if [[ -z "$(in_repository diff --name-only)" ]] && in_repository read-tree --dry-run',
    ),
    Mutation(
        "Eine nur berührte Datei gilt als geändert, und das Update merkt sich nichts",
        UPDATE_SCRIPT,
        "in_repository update-index -q --refresh || true",
        ":",
    ),
    Mutation(
        "Neue Dateien eines halben git pull bleiben liegen, und git stolpert darüber",
        UPDATE_SCRIPT,
        "    with_pulled_files A rm || return 1\n",
        "",
    ),
    Mutation(
        "Fällt nach dem Zurücknehmen der Strom aus, sind die Skripte leer",
        UPDATE_SCRIPT,
        "  sync  # Erst muss alles auf der Platte stehen, dann darf der Vermerk weg.\n",
        "",
    ),
    Mutation(
        "Ein übrig gebliebener Vermerk stellt die alte Fassung wieder her",
        UPDATE_SCRIPT,
        '    || { [[ "$head" == "$target" ]] '
        '&& ! with_pulled_files ADMT diff --quiet "$target"; }; then\n',
        '    || [[ "$head" == "$target" ]]; then\n',
    ),
    Mutation(
        "Hat git seinen Zeiger schon umgestellt, bleiben leere Dateien liegen",
        UPDATE_SCRIPT,
        '    || { [[ "$head" == "$target" ]] '
        '&& ! with_pulled_files ADMT diff --quiet "$target"; }; then\n',
        "    || false; then\n",
    ),
    Mutation(
        "Ein Vermerk über einen anderen Stand hält jedes Update auf",
        UPDATE_SCRIPT,
        '  if [[ "$head" == "$before" ]] \\\n',
        "  if true \\\n",
    ),
    Mutation(
        "Das Update nimmt auch eine Einrichtung von vor LP-8",
        UPDATE_SCRIPT,
        " || ! grep -qs -- 'build.sh --finish' /etc/systemd/system/xoriand.service; then",
        "; then",
    ),
    Mutation(
        "Ein zweiter Versuch tauscht das Programm unter dem alten Dienst",
        BUILD_SCRIPT,
        '      rm -f "$committed"\n    else\n',
        "      finish\n    else\n",
    ),
    Mutation(
        "Ein halber Tausch bleibt liegen, während die nächste Fassung entsteht",
        BUILD_SCRIPT,
        "    else\n      finish\n    fi\n",
        '    else\n      rm -f "$committed"\n    fi\n',
    ),
    Mutation(
        "Ein Abbruch zwischen zwei Umbenennungen kostet die Maschine ihr Programm",
        BUILD_SCRIPT,
        ' \\\n      && [[ -e "$repository_root/.venv" && -e "$repository_root/ui/dist" ]]; then\n',
        "; then\n",
    ),
    Mutation(
        "Nach einem Stromausfall beim Holen richtet install.sh leere Units ein",
        INSTALL_SCRIPT,
        '  [[ -z "$incomplete" ]] \\\n',
        "  true \\\n",
    ),
    Mutation(
        "Ist der Bestand von git beschädigt, installiert install.sh trotzdem",
        INSTALL_SCRIPT,
        '    || die "Git kann $repository_root nicht lesen.',
        '    || : "Git kann $repository_root nicht lesen.',
    ),
    Mutation(
        "Gebaut wird, bis die Platte voll ist",
        BUILD_SCRIPT,
        "((free >= needed_mb))",
        "((free >= 0))",
    ),
    Mutation(
        "Die Übernahme der Daten beginnt auch ohne Platz",
        INSTALL_SCRIPT,
        "((free >= needed))",
        "((free >= 0))",
    ),
    Mutation(
        "Eine halbe Kopie der Daten bleibt auf der vollen Platte liegen",
        INSTALL_SCRIPT,
        '  rm -rf "$data_directory/.xoriancnc.new" || true\n',
        "",
    ),
    Mutation(
        "Ein zweites Strg+C bricht in der Installation auch den Start des Dienstes ab",
        INSTALL_SCRIPT,
        "  trap '' HUP INT TERM  # Sonst bricht ein zweites Strg+C auch das hier ab.\n",
        "",
    ),
    Mutation(
        "Strg+C im falschen Augenblick beendet die Installation ohne den Dienst",
        INSTALL_SCRIPT,
        "  trap 'bring_back; exit 130' HUP INT TERM\n",
        "",
    ),
    Mutation(
        "Die neue Regel für logind gilt erst nach dem nächsten Einschalten",
        INSTALL_SCRIPT,
        "run systemctl reload systemd-logind.service \\\n",
        "true \\\n",
    ),
    Mutation(
        "Ändert sich die Regel für logind, sagt das Update nicht, dass install.sh fehlt",
        UPDATE_SCRIPT,
        "deploy/journald deploy/logind deploy/chromium",
        "deploy/journald deploy/chromium",
    ),
    Mutation(
        "Meldet sich der Kiosk ab, verliert LinuxCNC seinen Speicher",
        LOGIN_RULES,
        "RemoveIPC=no\n",
        "",
    ),
    Mutation(
        "Heißt der Rechner anders, bleibt der Bildschirm leer",
        KIOSK_SCRIPT,
        'rm -f "$profile"/Singleton*\n',
        "",
    ),
    Mutation(
        "Ist ein Programm zu groß für den Speicher, endet mit der Vorschau der ganze Dienst",
        SERVICE_UNIT,
        "OOMPolicy=continue\n",
        "",
    ),
    Mutation(
        "Zwei Updates zugleich bauen in denselben Ordner",
        UPDATE_SCRIPT,
        "flock --nonblock 9 || die 'Es läuft schon ein Update oder eine Installation.'",
        "true",
    ),
    Mutation(
        "Die Installation hört nicht auf die Antwort der zweiten Frage",
        INSTALL_SCRIPT,
        "|| die 'Abgebrochen, es bleibt bei der alten Fassung.'",
        "|| true",
    ),
    Mutation(
        "Nach einer gescheiterten Installation hat die Maschine keinen Dienst",
        INSTALL_SCRIPT,
        "  trap bring_back EXIT\n",
        "",
    ),
    Mutation(
        "Der Probelauf bekommt den leeren neuen Ordner statt der alten Daten",
        INSTALL_SCRIPT,
        '--check "$service_user" "$stored_in"',
        '--check "$service_user" "$data_directory"',
    ),
    Mutation(
        "Die Nullpunkte springen auf eine Kopie von einem früheren Versuch zurück",
        INSTALL_SCRIPT,
        '  stored_in="$(sed -n',
        '  [[ -e "$data_directory/.xoriancnc" ]] || stored_in="$(sed -n',
    ),
    Mutation(
        "Die Daten ziehen um, bevor der alte Dienst steht",
        INSTALL_SCRIPT,
        "  run systemctl stop xoriand.service\n",
        '  run cp -a "$stored_in/.xoriancnc" "$data_directory/.xoriancnc"\n'
        '  stored_in="$data_directory"\n'
        "  run systemctl stop xoriand.service\n",
    ),
    Mutation(
        "Eine laufende Spindel gilt beim Update als Ruhe",
        REST_SCRIPT,
        'if rests and health["spindle_turns"] else',
        "if False else",
    ),
    Mutation(
        "Antwortet der Service nicht, gilt das als Ruhe",
        REST_SCRIPT,
        "    inactive|failed) exit 0 ;;",
        "    *) exit 0 ;;",
    ),
    Mutation(
        "Das Update wartet für immer auf einen Service, der hängt",
        REST_SCRIPT,
        "--max-time 3 ",
        "",
    ),
    Mutation(
        "Der Kiosk wartet nicht auf die Startseite",
        KIOSK_SCRIPT,
        '  [[ -r "$start_page" ]] && break\n',
        "  break\n",
    ),
    Mutation(
        "Nach git pull zeigt eine ältere Installation nichts mehr",
        KIOSK_SCRIPT,
        '[[ -r "$start_page" ]] || address="$service/"\n',
        '[[ -r "$start_page" ]] || exit 1\n',
    ),
    Mutation(
        "Ein abgestürztes Fenster bleibt für immer schwarz",
        KIOSK_SCRIPT,
        "missing=$((missing + 1))",
        "missing=0",
    ),
    Mutation(
        "Ohne Service geht das Fenster immer wieder zu",
        KIOSK_SCRIPT,
        "missing=0  # Ohne Service",
        "missing=$((missing + 1))  # Ohne Service",
    ),
    Mutation(
        "Ein langsamer Rechner bekommt nie ein Fenster",
        KIOSK_SCRIPT,
        "missing=0 patience=12",
        "missing=0 patience=3",
    ),
    Mutation(
        "Chromium überlebt seine Sitzung, und das nächste startet nicht",
        KIOSK_SCRIPT,
        "trap 'kill $(jobs -p) 2>/dev/null || true' EXIT\n",
        "",
    ),
    Mutation(
        "Der Kiosk startet einen angehaltenen Dienst wieder",
        KIOSK_UNIT,
        "After=xoriand.service ",
        "Wants=xoriand.service\nAfter=xoriand.service ",
    ),
    Mutation(
        "Nach einem Stromausfall holt niemand den Rest des Tauschs nach",
        SERVICE_UNIT,
        "ExecStartPre=-+@XORIAN_ROOT@/deploy/build.sh --finish\n",
        "",
    ),
    Mutation(
        "Einen Service, der hängt, beendet niemand",
        SERVICE_UNIT,
        "WatchdogSec=60\n",
        "",
    ),
    Mutation(
        "Jeder Neustart des Service wirft den Schlüssel weg",
        SERVICE_UNIT,
        "RuntimeDirectoryPreserve=yes\n",
        "",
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
        'session.role == "operator" and session.heard_at > silent for',
        "session.heard_at > silent for",
    ),
    Mutation(
        "Ein eingefrorenes Fenster gilt als Bildschirm mit „Stopp“",
        STATUS_STREAM,
        'session.role == "operator" and session.heard_at > silent for',
        'session.role == "operator" for',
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
        '        self._follow_approach(end, is_rapid=motion == "rapid")\n',
        "",
    ),
    Mutation(
        "Losfahren mit einem Bogen in der Tiefe bemerkt niemand",
        RECORDER,
        "        self._follow_approach(points[-1], is_rapid=False, is_arc=True)\n",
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
        "Die Meldung nennt M61 ohne die Länge, und das Werkzeug fährt zu tief",
        TOOL_DATA,
        'f"M61 Q{tool} und dann " + (f"G43 H{tool}" if tool else "G49")',
        'f"M61 Q{tool}"',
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
        '        if page.read_text(encoding="utf-8") == text:\n',
        "        if False:\n",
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
        "    except ProfileStoreError as error:\n        failure: Exception = error\n",
        "    except ZeroDivisionError as error:\n        failure: Exception = error\n",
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
        "        if known and (known != [name] or self.read(name) != text):\n",
        "        if False:\n",
    ),
    Mutation(
        "Einen beschädigten Vermerk über das aktive Profil kann niemand reparieren",
        PROFILE_MANAGER,
        "        except ProfileStoreError:\n"
        '            return {"active": None, "drafts": self._names()}\n',
        "        except ZeroDivisionError:\n            raise\n",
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
        "        if source.exists() and not self._is_usable(source):\n",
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
        "        if active_name != named:\n",
        "        if False:\n",
    ),
    Mutation(
        "Die Probe vor dem Update prüft nicht das Profil, das gilt",
        APP,
        "load_profile(first_profile if active is None else store.path_for(active))",
        "load_profile(first_profile)",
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
        ("        load_profile(source)\n        try:\n            text"),
        "        try:\n            text",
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
        'is_real = self._profile.controller_type == "mesa"',
        "is_real = True",
    ),
    Mutation(
        "Ein Profil bringt eigene Befehle mit",
        PROFILE,
        '    if document.pop("custom_hal", {}) not in ({}, {"lines": []}):\n',
        '    if document.pop("custom_hal", {}) is None:\n',
    ),
    Mutation(
        "Der Name der Maschine beginnt eine eigene Zeile",
        PROFILE,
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
        PROFILE,
        "    if z.travel_max_mm != 0.0:\n",
        "    if z.travel_max_mm < 0.0:\n",
    ),
    Mutation(
        "Vor einem Werkzeugwechsel soll Z über seine Grenze",
        PROFILE,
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
        'spindle["enabled"] and spindle["speed"] * spindle["override"]',
        'spindle["enabled"]',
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
        CONTROL,
        '_ENGLISH = {"LC_ALL": "C.UTF-8"}',
        "_ENGLISH: dict[str, str] = {}",
    ),
    Mutation(
        "LANGUAGE lässt LinuxCNC trotzdem Deutsch sprechen",
        CONTROL,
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
        PROFILE,
        "if numbers[0] > 1 or numbers != list(range(numbers[0], numbers[0] + len(numbers))):",
        "if numbers[0] > 1:",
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
        "Eine Achse ohne Referenzschalter sucht ihn bis zum Anschlag",
        COMMANDS,
        'if lacks_switch(self._profile, axis, "home"):',
        "if False:",
    ),
    Mutation(
        "Der Maschinenprozess erfährt nicht, welche Achsen auf ihrem Schalter stehen",
        COMMANDS,
        'self._send("axis.home", params, sent_at)',
        'self._send("axis.home", {"axis": params["axis"]}, sent_at)',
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
        "self._halt(switch_off=isinstance(fault, WrongReferenceError))",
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
        CONFIGURATION,
        '"home": "home-sw-in"',
        '"home": "neg-lim-sw-in"',
    ),
    Mutation(
        "Eine Referenzfahrt, die im Service hing, beginnt trotzdem",
        COMMANDS,
        'self._send("axis.home", params, sent_at)',
        'self._send("axis.home", params)',
    ),
    Mutation(
        "Die Anzeige sagt nicht, dass die Karte die Spindel freigibt",
        SIMULATOR,
        'gpio_pin(prefix, analog.enable_gpio, "out")',
        'gpio_pin(prefix, analog.enable_gpio, "in")',
    ),
    Mutation(
        "Der Status verschweigt die ausgelösten Referenzschalter",
        SIMULATOR,
        '"home": tripped[axis]',
        '"home": False',
    ),
    Mutation(
        "Ein Öffner an der Karte gilt verkehrt herum",
        SIMULATOR,
        "self._read_hal_bit(input_pin(prefix, signal_value))",
        'self._read_hal_bit(gpio_pin(prefix, signal_value.gpio, "in"))',
    ),
    Mutation(
        "Alle Endschalter der Karte stehen unter X",
        SIMULATOR,
        "                    limits[axis_name][name] = ",
        '                    limits["x"][name] = ',
    ),
    Mutation(
        "Beide Endschalter einer Achse stehen unter minus",
        SIMULATOR,
        "                    limits[axis_name][name] = ",
        '                    limits[axis_name]["min"] = ',
    ),
    Mutation(
        "Die Schalter der Karte sind bis zu eine Minute alt",
        SIMULATOR,
        "            pause = 0.1\n",
        "            pause = 60.0\n",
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
        PROFILE,
        "if numbers[0] > 1 or numbers != list(range(numbers[0], numbers[0] + len(numbers))):",
        "if numbers != list(range(numbers[0], numbers[0] + len(numbers))):",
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
        '"direction": axis.homing.direction}',
        '"direction": "plus"}',
    ),
    Mutation(
        "Der Status nennt für die Referenzfahrt keine Reihenfolge",
        COMMANDS,
        '"homing": {"sequence": axis.homing.sequence,',
        '"homing": {"sequence": 0,',
    ),
    Mutation(
        "Ein unlesbarer Eingang gilt als nicht betätigt",
        SIMULATOR,
        "            raise SimulatorRuntimeError(self._mesa_io)\n",
        "            return _empty_io()\n",
    ),
    Mutation(
        "Ein hängendes halcmd hält den Service ständig auf",
        SIMULATOR,
        "str(error), 1.0\n",
        "str(error), 0.1\n",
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
        '("motion.feed-inhibit", "motion.jog-stop")',
        '("motion.feed-inhibit",)',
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
        "Werkzeugwechsel: beliebige Ereignis-ID quittiert",
        COMMANDS,
        "if pending is None or pending.event_id != event_id:",
        "if pending is None:",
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
        "Verbindungsende wird dem Kern nicht gemeldet",
        STATUS_STREAM,
        "                await self._command_handler.client_disconnected(session.identifier)\n",
        "                pass\n",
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
        "        if name == self._activator.activating:\n",
        "        if False:\n",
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
        '"axis.home": CommandRule(_IDLE),',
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
        "    if state.occupied and action not in _ALONGSIDE:\n",
        "    if False:\n",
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
        CONTROL,
        "_ORDERLY_END_SECONDS = 15.0\n",
        "_ORDERLY_END_SECONDS = 3.0\n",
    ),
    Mutation(
        "Ein neuer Service räumt den alten Lauf mitten im Bremsen weg",
        CONTROL,
        "_PREVIOUS_INSTANCE_SECONDS = 17.0\n",
        "_PREVIOUS_INSTANCE_SECONDS = 2.0\n",
    ),
    Mutation(
        "Ohne Startskript wird mitten im Bremsen aufgeräumt",
        CONTROL,
        "_ORPHANED_END_SECONDS = 11.0\n",
        "_ORPHANED_END_SECONDS = 1.0\n",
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
        "yield from self._halt(switch_off=isinstance(fault, WrongReferenceError))",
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
        "        if any(driver.now.homed):\n",
        "        if False:\n",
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
        "if not driver.now.homing and all(driver.now.homed[joint] for joint in joints):",
        "if not driver.now.homing:",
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
        'params["velocity_mm_min"] / 60.0)\n',
        'params["velocity_mm_min"])\n',
    ),
    Mutation(
        "Schritt 60-mal zu schnell",
        OPERATIONS,
        "_signed(direction, velocity_mm_min / 60.0)",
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
        '            await self._send("jog.stop", {"owner": client_id})\n',
        "            return\n",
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
        "            if self._running_program is not None:\n",
        "            if False:\n",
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
        '                "VOLATILE_HOME = 1",\n',
        '                "VOLATILE_HOME = 0",\n',
    ),
    Mutation(
        "Der Simulator bestätigt Werkzeugwechsel selbst",
        CONFIGURATION,
        '            "unlinkp iocontrol.0.tool-changed",\n            *_tool',
        "            *_tool",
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
        "        if self._is_usable(self._valid):\n",
        "        if False:\n",
    ),
    Mutation(
        "Eine alte Kopie im Speicher gilt nach dem übernächsten Start wieder",
        PARAMETERS,
        "                source.unlink()\n                source = self._stored\n",
        "",
    ),
    Mutation(
        "Ist im Speicher kein Platz mehr, geht verloren, was nur dort stand",
        PARAMETERS,
        "                _write(self._stored, source.read_bytes())\n",
        "",
    ),
    Mutation(
        "Nach einem Absturz im Lauf gilt ein nie erreichter Nullpunkt",
        PARAMETERS,
        "            source = self._valid\n",
        "            source = next("
        'self._directory.glob(f"run-*/{self.path.name}"), self._stored)\n',
    ),
    Mutation(
        "Was das alte LinuxCNC beim Ende schreibt, gilt für den neuen Service",
        PARAMETERS,
        'Path(tempfile.mkdtemp(prefix="run-", dir=self._directory))',
        "self._directory",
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
        "            content = _corrected(self.path.read_bytes(), offsets)\n",
        "            content = self.path.read_bytes()\n",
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
        '            outdated = message["params"]["revision"] != self._revision\n',
        "            outdated = False\n",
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
        "        if tool_confirmed:\n",
        "        if False:\n",
    ),
    Mutation(
        "Auch ein gescheiterter Start beantwortet die Frage nach dem Werkzeug",
        OPERATIONS,
        "        driver, program = self._driver, self._program\n        if program is None:\n",
        "        driver, program = self._driver, self._program\n"
        "        if tool_confirmed:\n            self._tool_change.settle()\n"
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
        '    {\n        "tool_length_zero",\n',
        '    {\n        "tool_missing",\n        "tool_length_zero",\n',
    ),
    Mutation(
        "Ohne Vorschau gilt alles als geprüft",
        PROGRAM_CHECK,
        "        findings.append(_without_preview(preview))\n",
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
        "        shutil.rmtree(copy.path.parent, ignore_errors=True)\n",
        "        shutil.rmtree(self._folder, ignore_errors=True)\n",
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
        "m(?!0*(?:[0157-9]|",
        "m(?!0*(?:[01257-9]|",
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
        "before = is_arc or _CONTROL.match(line) is not None",
        "before = is_arc",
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
        ' and not line.startswith(b"%")',
        "",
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
        "            self._version += 1\n",
        "",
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
        "                offsets,\n                spindle_switched_at",
        "                Offsets.of(self._driver.stat),\n                spindle_switched_at",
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
        "            and set(modes_of(stat).split()) <= set(modes.split())\n",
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
        "        with self._writing:\n            self._store.mark_active(name)\n",
        "        self._store.mark_active(name)\n",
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
        "        if not self._aligned:\n            yield from",
        "        if False:\n            yield from",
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
        "copy.path.write_bytes(for_linuxcnc(content))",
        "copy.path.write_bytes(content)",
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
        "        findings.append(_without_preview(preview))\n"
        "        findings.extend(_unsupported(preview))\n",
        "        findings.append(_without_preview(preview))\n",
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
        'await asyncio.to_thread(store.put, request.match_info["name"], text)',
        'store.put(request.match_info["name"], text)',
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
        "        with self._writing:\n            if name",
        "        if True:\n            if name",
    ),
    Mutation(
        "Ein alter Befund sperrt den Start weiter",
        PROGRAM_RUNNER,
        "        if checked is None or checked.check.revision != self._machine.revision:\n",
        "        if checked is None:\n",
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
        '            if action == "mdi.execute":\n',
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
        "Hat eine gescheiterte Zeile doch etwas geändert, fragt niemand",
        ZERO_POINTS,
        "return before.doubting(act.only(now.changed_from(self.start), now), now)",
        "return before",
    ),
    Mutation(
        "Nach einem Tippfehler gilt der Nullpunkt als unklar",
        ZERO_POINTS,
        "return before.doubting(act.only(now.changed_from(self.start), now), now)",
        "return before.doubting(act, now)",
    ),
    Mutation(
        "Jede MDI-Zeile gilt als die, die zuletzt zu Ende kam",
        ZERO_POINTS,
        "    if doing.line is None or doing.line != finished:\n",
        "    if doing.line is None:\n",
    ),
    Mutation(
        "Ist „G92 X0“ gescheitert und gilt trotzdem, fragt niemand",
        ZERO_POINTS,
        "            if {_shift_for(number), *_carrying(number, now)} & {*changed}\n",
        "            if False\n",
    ),
    Mutation(
        "Rechnet LinuxCNC gerade in Zoll, verschiebt der Rat das Teil um das 25-Fache",
        ZERO_QUESTIONS,
        '("G21 G52", *words)',
        '("G52", *words)',
    ),
    Mutation(
        "„G52 X0“ im Programm nimmt scheinbar auch Y zurück",
        RECORDER,
        "if not names_axes or block.has(name)}",
        "if True}",
    ),
    Mutation(
        "Einen Zweig, den es auf GitHub nicht mehr gibt, hält das Update für unverändert",
        UPDATE_SCRIPT,
        "fetch --quiet --prune",
        "fetch --quiet",
    ),
    Mutation(
        "Dass es den Zweig nicht mehr gibt, sagt das Update nicht",
        UPDATE_SCRIPT,
        'if [[ -z "$target" ]]; then\n',
        'if [[ -z "$target" ]]; then\n  die "$not_fetched"\n',
    ),
    Mutation(
        "Dass die letzte MDI-Zeile zu Ende kam, erfährt die Notiz auf der Platte nicht",
        PARAMETERS,
        "follow(ZeroPoints.read(content), finished)",
        "follow(ZeroPoints.read(content))",
    ),
    Mutation(
        "Dass die letzte MDI-Zeile zu Ende kam, erfährt das nächste Kommando nicht",
        COMMANDS,
        "basis.wrong_axes, basis.finished_command)",
        "basis.wrong_axes)",
    ),
    Mutation(
        "Dass der Zweig der Installation übernommen ist, bemerkt das Update nie",
        UPDATE_SCRIPT,
        'if [[ -n "$branch" && "$followed" != origin/main ]] && main_is_new_enough',
        "if false && main_is_new_enough",
    ),
    Mutation(
        "Heißen die Commits in main anders, erkennt das Update das Übernehmen nicht",
        UPDATE_SCRIPT,
        '  contents="$(in_repository log --format=%T "$@" --)"\n',
        '  in_repository merge-base --is-ancestor "${@: -1}" origin/main; return\n',
    ),
    Mutation(
        "Geht es auf dem übernommenen Zweig weiter, holt das Update das Unfertige",
        UPDATE_SCRIPT,
        '  main_had "" -1 "$before" && return 0\n',
        "",
    ),
    Mutation(
        "Ist eine ältere Fassung des Zweigs eingerichtet, übersieht das Update das Übernehmen",
        UPDATE_SCRIPT,
        '  [[ -n "$target" ]] || return 1\n',
        "  return 1\n",
    ),
    Mutation(
        "Das Update führt auf eine Fassung ohne Zugang und ohne „Stopp“",
        UPDATE_SCRIPT,
        "  in_repository cat-file -e origin/main:deploy/build.sh 2>/dev/null\n",
        "  true\n",
    ),
    Mutation(
        "Nach dem Wechsel zu main folgt die Installation weiter dem alten Zweig",
        UPDATE_SCRIPT,
        "  in_repository branch --quiet --set-upstream-to=origin/main || true\n",
        "",
    ),
    Mutation(
        "Fällt beim Wechsel zu main der Strom aus, geht kein Update mehr",
        UPDATE_SCRIPT,
        "sync  # Sonst sind nach",
        '[[ "${move[0]}" == merge ]] '
        "|| in_repository branch --quiet --set-upstream-to=origin/main\n"
        "sync  # Sonst sind nach",
    ),
    Mutation(
        "Ein leeres require-rest.sh hält beim Update jede Maschine für ruhend",
        UPDATE_SCRIPT,
        '  [[ -s "$script" ]] \\\n',
        "  true \\\n",
    ),
    Mutation(
        "Dass die Installation einem anderen Zweig folgt, sagt das Update nicht",
        UPDATE_SCRIPT,
        '[[ "$followed" == origin/main ]] \\\n  || printf \'Diese',
        "true \\\n  || printf 'Diese",
    ),
    Mutation(
        "Der genannte Befehl scheitert an eigenen Änderungen",
        UPDATE_SCRIPT,
        "switch -f -C main origin/main",
        "switch -C main origin/main",
    ),
    Mutation(
        "Gedreht gilt Y als sicher, obwohl X unklar ist",
        ZERO_QUESTIONS,
        "    if now[rotation_number(system)]:  # Gedreht hängen X und Y aneinander.\n",
        "    if False:\n",
    ),
    Mutation(
        "Drei Achsen zählt der Dialog mit „und“ und „und“ auf",
        ZERO_QUESTIONS,
        "f\"{', '.join(some)} und {last}\" if some else last",
        '" und ".join((*some, last))',
    ),
    Mutation(
        "Ist ein Stand dazwischen übernommen, übersieht das Update das Übernehmen",
        UPDATE_SCRIPT,
        ' || main_had "$before" "$before..$target" ^origin/main\n',
        "\n",
    ),
    Mutation(
        "Holt der Zweig etwas aus main, gilt er als übernommen, und die Fassung wird älter",
        UPDATE_SCRIPT,
        '"$before..$target" ^origin/main\n',
        '"$before..$target"\n',
    ),
    Mutation(
        "Nimmt der Zweig zurück, was er getan hat, gilt er als übernommen",
        UPDATE_SCRIPT,
        ' ${since:+"^$since"} -- |',
        " -- |",
    ),
    Mutation(
        "Hat jemand etwas festgehalten, sieht das Update den übernommenen Zweig nicht",
        UPDATE_SCRIPT,
        '  in_repository merge-base --is-ancestor "$target" origin/main \\\n    || main_had',
        "  main_had",
    ),
    Mutation(
        "Wer nur einen Zweig geklont hat, bekommt kein Update mehr",
        UPDATE_SCRIPT,
        '  in_repository config --add remote.origin.fetch "$all_branches" || true\n',
        "",
    ),
    Mutation(
        "Fehlt main, endet das Update mit einer Meldung von git statt mit einem Ausweg",
        UPDATE_SCRIPT,
        " \\\n  || ! in_repository rev-parse --verify --quiet origin/main >/dev/null; then\n",
        "; then\n",
    ),
    Mutation(
        "Wer nur einen Zweig geklont hat, dem fügt jedes Update dieselbe Zeile noch einmal an",
        UPDATE_SCRIPT,
        'grep -xF -- "$all_branches" >/dev/null; then',
        "grep -xF -- nothing >/dev/null; then",
    ),
    Mutation(
        "Beim Wechsel zu main geht verloren, was jemand hier festgehalten hat",
        UPDATE_SCRIPT,
        '  own="$(in_repository log -n 5 --format=\'  %h %s\' "$before" ^"$target" '
        '^origin/main --)"\n',
        "  true\n",
    ),
    Mutation(
        "Hat jemand etwas festgehalten, geht auch ohne etwas Neues kein Update mehr",
        UPDATE_SCRIPT,
        '  own=""  # Es gibt nichts Neues, und dann bleibt alles, wie es ist.\n',
        "  true\n",
    ),
    Mutation(
        "Beginnt der Zweig neu, geht kein Update mehr, obwohl main alles hat",
        UPDATE_SCRIPT,
        'if [[ -n "$target" ]] && ! main_had "" -1 "$before"; then',
        'if [[ -n "$target" ]]; then',
    ),
    Mutation(
        "„G92.2“ in MDI nimmt scheinbar nichts zurück",
        TYPED_LINE,
        'elif block.has("g", 92.1, 92.2, 92.3):',
        'elif block.has("g", 92.1, 92.3):',
    ),
    Mutation(
        "Was „G92.3“ in MDI zurückholt, gilt als Verschiebung eines Programms",
        TYPED_LINE,
        'elif block.has("g", 92.1, 92.2, 92.3):',
        'elif block.has("g", 92.1, 92.2):',
    ),
    Mutation(
        "Nach einem Neustart ist vergessen, was der Bediener kennt",
        PARAMETERS,
        "        self.zero_points.recall(self._saved_known, is_first_time=is_first_time)\n",
        "        self.zero_points.recall(None, is_first_time=is_first_time)\n",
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
        'cuts=motion == "feed" and _may_cut(start, end)',
        "cuts=_may_cut(start, end)",
    ),
    Mutation(
        "Auch gerade nach oben zählt als Fräsen",
        RECORDER,
        'cuts=motion == "feed" and _may_cut(start, end)',
        'cuts=motion == "feed"',
    ),
    Mutation(
        "Ein gerader Schnitt zählt nicht als Fräsen",
        RECORDER,
        'cuts=motion == "feed" and _may_cut(start, end)',
        "cuts=False",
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
        "Stehen X und Y noch aus G55, hat es scheinbar in beiden gefräst",
        RECORDER,
        "len({place.system for place in where if place}) != 1:",
        "not where:",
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
        "Fährt es erst und fräst dann, sieht die Vorschau das Fräsen nicht mehr",
        RECORDER,
        "        if self._has_seen_all_of(system, phases):\n",
        "        if all(phases.get(axis, [])[-1:] == [axis in self._own_shift] "
        "for axis in range(3)):\n",
    ),
    Mutation(
        "Zurück in einem bekannten System, zählt die Höhe noch aus dem anderen",
        RECORDER,
        "            self._rested_in = system\n            return\n",
        "            return\n",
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
        "Dass eine getippte Zeile rechnet, erfährt das Gedächtnis nicht",
        TYPED_LINE,
        'is_computed="#" in line',
        "is_computed=False",
    ),
    Mutation(
        "„G92“ in MDI nennt einen Betrag und keine Stelle",
        TYPED_LINE,
        "        if is_g92:\n",
        "        if False:\n",
    ),
    Mutation(
        "„G52“ in MDI nennt eine Stelle und keinen Betrag",
        TYPED_LINE,
        "        if is_g92:\n",
        "        if True:\n",
    ),
    Mutation(
        "„G92 X0“ in MDI nimmt scheinbar eine Verschiebung zurück",
        TYPED_LINE,
        'if is_g92 or block.number("xyz"[axis]) != 0)',
        'if block.number("xyz"[axis]) != 0)',
    ),
    Mutation(
        "„G52 X0“ in MDI setzt scheinbar eine Verschiebung",
        TYPED_LINE,
        "sets.update(shift_number(axis) for axis in axes if is_g92 or "
        'block.number("xyz"[axis]) != 0)',
        "sets.update(shift_number(axis) for axis in axes)",
    ),
    Mutation(
        "Eine gerechnete Verschiebung gilt als zurückgenommen",
        TYPED_LINE,
        'block.number("xyz"[axis]) != 0)',
        '(block.number("xyz"[axis]) or 0) != 0)',
    ),
    Mutation(
        "Holt er mit G92.3 eine Verschiebung zurück, fragt niemand",
        TYPED_LINE,
        '        if block.has("g", 92.3) and any(',
        "        if False and any(",
    ),
    Mutation(
        "Auch wenn G92.3 nichts zurückholt, fragt der Dialog",
        TYPED_LINE,
        'if block.has("g", 92.3) and any(now[number] for number in (*SHIFTS, *SUSPENDED_SHIFTS)):',
        'if block.has("g", 92.3):',
    ),
    Mutation(
        "Eine ausgesetzte Verschiebung, die G92.3 zurückholt, übersieht der Service",
        TYPED_LINE,
        "any(now[number] for number in (*SHIFTS, *SUSPENDED_SHIFTS))",
        "any(now[number] for number in SHIFTS)",
    ),
    Mutation(
        "Auch wo ein Programm nur fährt, hat er den Nullpunkt gesehen",
        ZERO_POINTS,
        "        return self.cuts and axis in self.axes and is_with_it\n",
        "        return axis in self.axes and is_with_it\n",
    ),
    Mutation(
        "Eine Verschiebung bestätigt man auch in Achsen, die das Programm nicht fährt",
        ZERO_POINTS,
        "        return self.cuts and axis in self.axes and is_with_it\n",
        "        return self.cuts and is_with_it\n",
    ),
    Mutation(
        "Nimmt ein Programm die Verschiebung vor dem Fräsen zurück, gilt sie als gesehen",
        ZERO_POINTS,
        "is_with_it = _is_nothing(shift) or axis not in self.never_cuts_with",
        "is_with_it = True",
    ),
    Mutation(
        "Nimmt ein Programm eine Verschiebung zurück, wo keine gilt, fragt der Dialog jedes Mal",
        ZERO_POINTS,
        "is_with_it = _is_nothing(shift) or axis not in self.never_cuts_with",
        "is_with_it = axis not in self.never_cuts_with",
    ),
    Mutation(
        "Fährt ein Programm mit der Verschiebung nur hoch, hat es scheinbar mit ihr gefräst",
        ZERO_POINTS,
        "        return self.never_with | frozenset(self.axes) - {*self.cuts_with}\n",
        "        return self.never_with\n",
    ),
    Mutation(
        "Wo ein Programm nur fährt, rät der Dialog, als nähme es die Verschiebung zurück",
        ZERO_POINTS,
        "        if not self.cuts:\n            return self.never_with\n",
        "",
    ),
    Mutation(
        "Ohne Notiz fragt niemand nach den Nullpunkten",
        ZERO_POINTS,
        "            unclear=everything,\n"
        "            unclear_shift=everything,\n"
        "            typed_since=everything,\n",
        "            unclear_shift=everything,\n            typed_since=everything,\n",
    ),
    Mutation(
        "Ohne Notiz fragt niemand nach einer Verschiebung",
        ZERO_POINTS,
        "            unclear=everything,\n"
        "            unclear_shift=everything,\n"
        "            typed_since=everything,\n",
        "            unclear=everything,\n",
    ),
    Mutation(
        "Fehlt die Notiz, nimmt G92.1 jeden Zweifel an der Verschiebung weg",
        ZERO_POINTS,
        "            unclear=everything,\n"
        "            unclear_shift=everything,\n"
        "            typed_since=everything,\n",
        "            unclear=everything,\n            unclear_shift=everything,\n",
    ),
    Mutation(
        "Eine halbe Notiz über die Nullpunkte gilt als ganze",
        ZERO_POINTS,
        "if _TYPED_SINCE + max(_ORIGINS) not in found or _LAST_SYSTEM not in found:",
        "if _LAST_SYSTEM not in found:",
    ),
    Mutation(
        "Nach einem Neustart ist vergessen, dass seither eine Verschiebung eingegeben ist",
        ZERO_POINTS,
        "**{_TYPED_SINCE + number: float(number in self.typed_since) for number in _ORIGINS},",
        "**{_TYPED_SINCE + number: 0.0 for number in _ORIGINS},",
    ),
    Mutation(
        "Nach einem Neustart ist vergessen, wo er mit G92 genullt hat",
        ZERO_POINTS,
        "            _G92_IN: float(self.g92_in),\n",
        "            _G92_IN: 0.0,\n",
    ),
    Mutation(
        "Eine eingegebene Verschiebung ist nirgends eine Frage",
        ZERO_POINTS,
        "            if (shift := _shift_for(number)) in act.sets_shifts\n"
        "            or (shift in act.numbers and number in self.shifts)\n",
        "            if (shift := _shift_for(number)) in act.numbers and number in self.shifts\n",
    ),
    Mutation(
        "Eine Verschiebung einzugeben ist nur in dem System eine Frage, das gerade gilt",
        ZERO_POINTS,
        "            if (shift := _shift_for(number)) in act.sets_shifts\n",
        "            if (shift := _shift_for(number)) in act.sets_shifts and "
        "_ORIGINS[number][0] == act.system\n",
    ),
    Mutation(
        "Nimmt er die gesehene Verschiebung zurück und gibt sie wieder ein, fragt niemand",
        ZERO_POINTS,
        "            or (shift in act.numbers and number in self.shifts)\n",
        "",
    ),
    Mutation(
        "Auch wer eine Verschiebung zurücknimmt, von der er nie wusste, wird danach gefragt",
        ZERO_POINTS,
        "            or (shift in act.numbers and number in self.shifts)\n",
        "            or shift in act.numbers\n",
    ),
    Mutation(
        "Eine Verschiebung bis zum Ende eingegeben, fragt der Dialog nicht",
        ZERO_POINTS,
        "        typed_since = {*(self.typed_since | self.opened_by(act) | "
        "named & self.shifts.keys())}\n",
        "        typed_since = {*(self.typed_since | named & self.shifts.keys())}\n",
    ),
    Mutation(
        "Nennt er die Zahl eines verschoben gesehenen Nullpunkts, fragt niemand",
        ZERO_POINTS,
        "        typed_since = {*(self.typed_since | self.opened_by(act) | "
        "named & self.shifts.keys())}\n",
        "        typed_since = {*(self.typed_since | self.opened_by(act))}\n",
    ),
    Mutation(
        "Nennt er die Zahl selbst, fragt der Dialog auch nach einer Verschiebung, die es nie gab",
        ZERO_POINTS,
        "named & self.shifts.keys())}",
        "named)}",
    ),
    Mutation(
        "Bricht die Zeile ab, ist nach G92.1 auch die Verschiebung davor keine Frage mehr",
        ZERO_POINTS,
        "            typed_since=self.typed_since | self.opened_by(act),\n",
        "",
    ),
    Mutation(
        "Nach einer abgebrochenen Zeile sagt der Dialog, die Null liege noch "
        "dort, wo er mit G92 stand",
        ZERO_POINTS,
        "            g92_in=0 if named else self.g92_in,\n",
        "",
    ),
    Mutation(
        "Wo seither eine Verschiebung eingegeben ist, findet der Vergleich nichts",
        ZERO_POINTS,
        "        unsure = self.typed_since | self.unclear_shift\n",
        "        unsure = self.unclear_shift\n",
    ),
    Mutation(
        "Nach einer abgebrochenen Verschiebung fragt niemand",
        ZERO_POINTS,
        "        unsure = self.typed_since | self.unclear_shift\n",
        "        unsure = self.typed_since\n",
    ),
    Mutation(
        "Gilt keine mehr, fragt niemand nach der eingegebenen Verschiebung",
        ZERO_POINTS,
        "        numbers = {*self.shifts} | self.typed_since | self.unclear_shift\n",
        "        numbers = {*self.shifts} | self.unclear_shift\n",
    ),
    Mutation(
        "Hat ein Programm eine bestätigte Verschiebung zurückgenommen, fragt niemand",
        ZERO_POINTS,
        "        numbers = {*self.shifts} | self.typed_since | self.unclear_shift\n",
        "        numbers = self.typed_since | self.unclear_shift\n",
    ),
    Mutation(
        "Ist nur eine Verschiebung unklar, fragt niemand",
        ZERO_POINTS,
        "        numbers = {*self.shifts} | self.typed_since | self.unclear_shift\n",
        "        numbers = {*self.shifts} | self.typed_since\n",
    ),
    Mutation(
        "Eine eingegebene Verschiebung ist sofort wieder vergessen",
        ZERO_POINTS,
        "            known = known._having_typed(act, _shift_of(points))\n",
        "            pass\n",
    ),
    Mutation(
        "Was ein Programm verschoben hat, gilt nach der nächsten Zeile als eingegeben",
        ZERO_POINTS,
        "known._having_typed(act, _shift_of(points))",
        "known._having_typed(act, _shift_of(now))",
    ),
    Mutation(
        "Eine Zeile bis zum Ende nimmt den Zweifel an der Verschiebung nicht weg",
        ZERO_POINTS,
        "                number for number in self.unclear_shift if "
        "_shift_for(number) not in act.numbers\n",
        "                number for number in self.unclear_shift\n",
    ),
    Mutation(
        "Jede Zeile bis zum Ende nimmt jeden Zweifel an einer Verschiebung weg",
        ZERO_POINTS,
        "                number for number in self.unclear_shift if "
        "_shift_for(number) not in act.numbers\n",
        "                number for number in self.unclear_shift if not act.numbers\n",
    ),
    Mutation(
        "Wo er mit G92 genullt hat, weiß der Dialog nicht",
        ZERO_POINTS,
        "            g92_in=act.system if act.is_g92 else 0,\n",
        "            g92_in=0,\n",
    ),
    Mutation(
        "Auch nach einem G52 sagt der Dialog, er habe mit G92 genullt",
        ZERO_POINTS,
        "            g92_in=act.system if act.is_g92 else 0,\n",
        "            g92_in=act.system if act.is_g92 else self.g92_in,\n",
    ),
    Mutation(
        "Von mehreren Verschiebungen, die er eingegeben hat, nennt der Dialog nur die letzte",
        ZERO_POINTS,
        "(shift, *others)[: len(_TYPED)]",
        "(shift,)",
    ),
    Mutation(
        "Nennt er die Zahl selbst, weiß der Dialog nicht mehr, mit welcher "
        "Verschiebung er sie kannte",
        ZERO_POINTS,
        "            known = known._and_typed(system, self.shift_in(system))\n",
        "            pass\n",
    ),
    Mutation(
        "Ist seither eine Verschiebung eingegeben, wandert die Null beim Drehen scheinbar nicht",
        ZERO_POINTS,
        "        shifted = self.shifts.keys() | self.typed_since\n",
        "        shifted = self.shifts.keys()\n",
    ),
    Mutation(
        "Wo ein bestätigtes Programm nur fährt, gilt auch ein verstellter Nullpunkt als gesehen",
        ZERO_POINTS,
        "            origin_number(use.system, axis) for use in uses if "
        "use.cuts for axis in use.axes\n",
        "            origin_number(use.system, axis) for use in uses for axis in use.axes\n",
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
        "Auch bestätigt fragt der Dialog weiter nach der Verschiebung",
        ZERO_POINTS,
        "            known = known._having_read(use, _shift_of(now))\n",
        "            pass\n",
    ),
    Mutation(
        "Eine bestätigte Verschiebung ist sofort wieder unbekannt",
        ZERO_POINTS,
        "            shifts[origin_number(use.system, axis)] = shift[axis]\n",
        "            shifts[origin_number(use.system, axis)] = 0.0\n",
    ),
    Mutation(
        "Auch bestätigt zählt noch, was er davor eingegeben hat",
        ZERO_POINTS,
        "            typed = _agreeing(typed, axis, shift[axis])\n",
        "",
    ),
    Mutation(
        "Auch bestätigt bleibt eine unklare Verschiebung unklar",
        ZERO_POINTS,
        "            unclear_shift=self.unclear_shift - numbers,\n",
        "",
    ),
    Mutation(
        "Auch bestätigt bleibt offen, ob er an eine andere Verschiebung denkt",
        ZERO_POINTS,
        "            typed_since=self.typed_since - numbers,\n",
        "",
    ),
    Mutation(
        "Hat er von einer Verschiebung nur gelesen, fragt danach niemand mehr nach ihr",
        ZERO_POINTS,
        "        known = replace(self, typed_since=self.typed_since | others)\n",
        "        known = self\n",
    ),
    Mutation(
        "Auch wo sich gar nichts unterscheidet, fragt der Dialog nach dem Bestätigen wieder",
        ZERO_POINTS,
        "            for axis, seen in enumerate(self.shift_in(system))\n"
        "            if not _is_nothing(shift[axis] - seen)\n",
        "            for axis, seen in enumerate(self.shift_in(system))\n",
    ),
    Mutation(
        "Auch was vor einem Neustart genullt ist, wählt das System",
        ZERO_POINTS,
        "            typed_since=self.typed_since | moved | self.shifts.keys(),\n"
        "            set_by_hand=frozenset(),\n",
        "            typed_since=self.typed_since | moved | self.shifts.keys(),\n",
    ),
    Mutation(
        "Gilt nach einem Neustart noch eine Verschiebung, fragt niemand",
        ZERO_POINTS,
        "            typed_since=self.typed_since | moved | self.shifts.keys(),\n"
        "            set_by_hand=frozenset(),\n",
        "            typed_since=self.typed_since | self.shifts.keys(),\n"
        "            set_by_hand=frozenset(),\n",
    ),
    Mutation(
        "Hat er die Null unter einer fremden Verschiebung gesehen, fragt nach "
        "einem Neustart niemand",
        ZERO_POINTS,
        "            typed_since=self.typed_since | moved | self.shifts.keys(),\n"
        "            set_by_hand=frozenset(),\n",
        "            typed_since=self.typed_since | moved,\n            set_by_hand=frozenset(),\n",
    ),
    Mutation(
        "Nach jedem Neustart fragt der Dialog nach einer Verschiebung, auch wenn keine gilt",
        ZERO_POINTS,
        "        moved = {n for n in _ORIGINS if not _is_nothing(self.points[_shift_for(n)])}\n",
        "        moved = {*_ORIGINS}\n",
    ),
    Mutation(
        "Nach einem Neustart gilt ein unklarer Nullpunkt als klar",
        ZERO_POINTS,
        "float(n in self.unclear | self.only_read)",
        "float(n in self.only_read)",
    ),
    Mutation(
        "Nach einem Neustart ist vergessen, was er nur gelesen hat",
        ZERO_POINTS,
        "float(n in self.unclear | self.only_read)",
        "float(n in self.unclear)",
    ),
    Mutation(
        "Nullt er nach der Verschiebung neu, fragt der Dialog trotzdem",
        ZERO_POINTS,
        "            for doubts in (unclear, only_read, unclear_shift, typed_since):\n",
        "            for doubts in (unclear, only_read, unclear_shift):\n",
    ),
    Mutation(
        "Auch neu und richtig gesetzt bleibt ein Nullpunkt unklar",
        ZERO_POINTS,
        "            for doubts in (unclear, only_read, unclear_shift, typed_since):\n",
        "            for doubts in (only_read, unclear_shift, typed_since):\n",
    ),
    Mutation(
        "Neu genullt, bleibt unklar, ob dort eine Verschiebung gilt",
        ZERO_POINTS,
        "            for doubts in (unclear, only_read, unclear_shift, typed_since):\n",
        "            for doubts in (unclear, only_read, typed_since):\n",
    ),
    Mutation(
        "Auch neu genullt zählt noch, was er nur gelesen hat",
        ZERO_POINTS,
        "            for doubts in (unclear, only_read, unclear_shift, typed_since):\n",
        "            for doubts in (unclear, unclear_shift, typed_since):\n",
    ),
    Mutation(
        "Nennt er die Zahl selbst, zählt noch, was er nur gelesen hat",
        ZERO_POINTS,
        "        only_read = {*self.only_read - act.numbers}\n",
        "        only_read = {*self.only_read}\n",
    ),
    Mutation(
        "Rechnet er mit einem Nullpunkt, von dem er nur gelesen hat, kennt er "
        "scheinbar das Ergebnis",
        ZERO_POINTS,
        "unclear = before.unclear | before.only_read | before.unclear_shift",
        "unclear = before.unclear | before.unclear_shift",
    ),
    Mutation(
        "Dreht er ein System, von dem er nur gelesen hat, weiß er scheinbar, "
        "wohin die Null wandert",
        ZERO_POINTS,
        "unclear = self.unclear | self.only_read | self.unclear_shift",
        "unclear = self.unclear | self.unclear_shift",
    ),
    Mutation(
        "Ohne Vorschau gestartet, weiß niemand mehr, dass ein Nullpunkt verstellt war",
        ZERO_POINTS,
        "replace(self, only_read=only_read, set_by_hand=frozenset())",
        "replace(self, set_by_hand=frozenset())",
    ),
    Mutation(
        "Was er nur gelesen hat, gilt beim Vergleich als gewiss",
        ZERO_POINTS,
        "self.points.with_elsewhere(self.unclear | self.only_read)",
        "self.points.with_elsewhere(self.unclear)",
    ),
    Mutation(
        "Nach einem Stopp ist auch unklar, wonach niemand gefragt hat",
        ZERO_POINTS,
        "n in asked and self._behind(n, now) & changed)",
        "self._behind(n, now) & changed)",
    ),
    Mutation(
        "Ohne Vorschau gestartet, fällt eine fremde Drehung danach nicht mehr auf",
        ZERO_POINTS,
        "n in asked and self._behind(n, now) & changed)",
        "n in asked and n in changed)",
    ),
    Mutation(
        "Wo das bestätigte Programm nicht fräst, hat er vom Nullpunkt "
        "scheinbar nicht einmal gelesen",
        ZERO_POINTS,
        "            only_read=(self.only_read | self._told(now, asked)) - (asked & looked_at),\n",
        "            only_read=self.only_read - (asked & looked_at),\n",
    ),
    Mutation(
        "Auch gesehen gilt ein Nullpunkt weiter als nur gelesen",
        ZERO_POINTS,
        "            only_read=(self.only_read | self._told(now, asked)) - (asked & looked_at),\n",
        "            only_read=self.only_read | self._told(now, asked),\n",
    ),
    Mutation(
        "Ein Programm, das G55 selbst wählt, macht es zum erwarteten",
        ZERO_POINTS,
        "        asked, known = {*asked}, self\n",
        "        asked, known = {*asked, SYSTEM}, self\n",
    ),
    Mutation(
        "Hat ein Programm die Verschiebung geändert, hat er die Null scheinbar "
        "noch mit G92 gezeigt",
        ZERO_POINTS,
        "            known = replace(known, g92_in=0)\n",
        "            pass\n",
    ),
    Mutation(
        "Auch was vor dem letzten Programm genullt ist, wählt das System",
        ZERO_POINTS,
        "            only_read=(self.only_read | self._told(now, asked)) - (asked & looked_at),\n"
        "            set_by_hand=frozenset(),\n",
        "            only_read=(self.only_read | self._told(now, asked)) - (asked & looked_at),\n",
    ),
    Mutation(
        "Nach etwas, das er nur gelesen hat, fragt niemand",
        ZERO_QUESTIONS,
        "changed = now.changed_from(mine) | known.unclear | known.only_read",
        "changed = now.changed_from(mine) | known.unclear",
    ),
    Mutation(
        "Dass der Nullpunkt wieder liegt, wo er war, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "    if is_back and not by:\n",
        "    if False:\n",
    ),
    Mutation(
        "Ist das System noch gedreht, liegt die Null laut Dialog wieder, wo sie war",
        ZERO_QUESTIONS,
        "    if is_back and not by:\n",
        "    if is_back:\n",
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
        "Parkt ein Programm in der Höhe der Maschine, hat es dort scheinbar gefräst",
        RECORDER,
        "if height_from == _BY_MACHINE or len(",
        "if len(",
    ),
    Mutation(
        "Auch im Vorschub über dem Teil gefahren zählt als gefräst",
        RECORDER,
        "        below = self._top_in.get(system, -math.inf) - _SAME_PLACE_MM\n",
        "        below = math.inf\n",
    ),
    Mutation(
        "Fährt ein Programm auf der Höhe vom Start an, hat es dort scheinbar gefräst",
        RECORDER,
        "            if height_from is None:\n"
        "                continue  # So hoch steht das Werkzeug seit dem Start.\n",
        "",
    ),
    Mutation(
        "Kommt ein Programm nirgends tiefer, fräst es scheinbar nirgends",
        RECORDER,
        "        if all(self._cuts_in(system) is None for system in self._systems):\n",
        "        if False:\n",
    ),
    Mutation(
        "Fräst ein Programm in G55, zählt auch die Fahrt im Vorschub in G54",
        RECORDER,
        "        if all(self._cuts_in(system) is None for system in self._systems):\n",
        "        if cuts is None:\n",
    ),
    Mutation(
        "Auch ohne die Verschiebung vom Start gefräst, gilt sie als gesehen",
        RECORDER,
        "for each in (_ANY_AXIS,) if place.is_own else (_ANY_AXIS, axis):",
        "for each in (_ANY_AXIS, axis):",
    ),
    Mutation(
        "Kommt es nirgends tiefer, gilt die Verschiebung vom Start auch ohne sie als gesehen",
        RECORDER,
        "perhaps |= set() if place.is_own else {axis}",
        "perhaps |= {axis}",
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
        "Eine übersprungene Zeile in MDI zählt",
        TYPED_LINE,
        '    if SKIPS_OPTIONAL_BLOCKS and line.lstrip().startswith("/"):\n',
        "    if False:\n",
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
        "Was ein Programm verstellt, gilt als Werk des Bedieners",
        ZERO_POINTS,
        "            self._set_aside, self._doing = self._doing, started\n"
        "            self._before, self._known = self._known, started.until_then\n",
        "            self._before, self._known = self._known, started.until_then\n",
    ),
    Mutation(
        "Geht die Antwort auf den Start verloren, ist vergessen, was er dabei gelesen hat",
        ZERO_POINTS,
        "            self._set_aside, self._doing = self._doing, started\n"
        "            self._before, self._known = self._known, started.until_then\n",
        "            self._set_aside, self._doing = self._doing, started\n"
        "            self._before = self._known\n",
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
        "Bestätigt er nur den Nullpunkt, gilt auch die Verschiebung als gesehen",
        ZERO_POINTS,
        "        for use in uses if asked & {*SHIFTS} else ():\n            # Der Dialog",
        "        for use in uses:\n            # Der Dialog",
    ),
    Mutation(
        "Stoppt er, gilt auch eine Verschiebung als gelesen, nach der niemand gefragt hat",
        ZERO_POINTS,
        "        for use in uses if asked & {*SHIFTS} else ():\n"
        "            known = known._has_read_about(use, _shift_of(now))\n",
        "        for use in uses:\n"
        "            known = known._has_read_about(use, _shift_of(now))\n",
    ),
    Mutation(
        "Was in einer Achse gilt, die das Programm nicht fräst, ist nach dem Bestätigen vergessen",
        ZERO_POINTS,
        "        return known._has_read_about(use, shift)\n",
        "        return known\n",
    ),
    Mutation(
        "Ohne Vorschau gestartet, ist vergessen, welche Verschiebung dabei galt",
        ZERO_POINTS,
        "            known = known._has_read_about(use, _shift_of(now))\n",
        "            pass\n",
    ),
    Mutation(
        "Dass ein Programm die Verschiebung zurücknimmt, hat er scheinbar nicht gelesen",
        ZERO_POINTS,
        "        return self._may_count_on(use.system, (x, y, "
        "z))._may_count_on(use.system, shift)\n",
        "        return self._may_count_on(use.system, shift)\n",
    ),
    Mutation(
        "Nimmt ein Programm die Verschiebung zurück, ist vergessen, dass sie beim Start galt",
        ZERO_POINTS,
        "        return self._may_count_on(use.system, (x, y, "
        "z))._may_count_on(use.system, shift)\n",
        "        return self._may_count_on(use.system, (x, y, z))\n",
    ),
    Mutation(
        "Was ein Programm mit G92.3 zurückholt, ist nach dem Bestätigen vergessen",
        ZERO_POINTS,
        "            known = known._may_count_on(use.system, _shift_of(now, SUSPENDED_SHIFTS))\n"
        "        works_in",
        "            pass\n        works_in",
    ),
    Mutation(
        "Was ein Programm mit G92.3 zurückholt, ist nach einem Stopp vergessen",
        ZERO_POINTS,
        "            known = known._may_count_on(use.system, _shift_of(now, SUSPENDED_SHIFTS))\n"
        "        return known\n",
        "            pass\n        return known\n",
    ),
    Mutation(
        "Was er vor dem Stopp gelesen hat, nimmt die Startprüfung für gesehen",
        PROGRAM_RUNNER,
        "            until_then = known.having_read(zero, numbers, uses)\n",
        "            until_then = known.confirming(zero, numbers, uses)\n",
    ),
    Mutation(
        "Was er vor dem Stopp gelesen hat, vergisst die Startprüfung",
        PROGRAM_RUNNER,
        "            until_then = known.having_read(zero, numbers, uses)\n",
        "            until_then = known\n",
    ),
    Mutation(
        "Gedreht hängt Y auch an X, und nach dem Bestätigen fragt der Dialog wieder",
        ZERO_POINTS,
        "        return {*_carrying(number, now), *_carrying(number, self.points)} | turns_with\n",
        "        return {number} | turns_with\n",
    ),
    Mutation(
        "Nach dem Bestätigen fragt der Dialog weiter nach der Drehung",
        ZERO_POINTS,
        "        turns_with = {rotation_number(system)} if axis != 2 else set()\n",
        "        turns_with = set[int]()\n",
    ),
    Mutation(
        "Wer nur in Z bohrt, bestätigt auch eine Drehung",
        ZERO_POINTS,
        "        turns_with = {rotation_number(system)} if axis != 2 else set()\n",
        "        turns_with = {rotation_number(system)}\n",
    ),
    Mutation(
        "Vor dem Start merkt niemand, dass ab jetzt das Programm handelt",
        PROGRAM_RUNNER,
        "        zero_points.program_begins(checked.confirmed)\n",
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
        "Dass die Verschiebung beim Nullen schon galt, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "            zero.system for zero in stays if is_any and "
        "_is_close(zero.known, self._in_force)\n",
        "            zero.system for zero in stays if False\n",
    ),
    Mutation(
        "Galt nur eine Achse davon schon beim Nullen, sagt der Dialog es von allen",
        ZERO_QUESTIONS,
        "            zero.system for zero in stays if is_any and "
        "_is_close(zero.known, self._in_force)\n",
        "            zero.system for zero in stays if is_any and _is_shift(zero.known)\n",
    ),
    Mutation(
        "Gilt gar keine, sagt der Dialog, sie habe schon beim Nullen gegolten",
        ZERO_QUESTIONS,
        "            zero.system for zero in stays if is_any and "
        "_is_close(zero.known, self._in_force)\n",
        "            zero.system for zero in stays if _is_close(zero.known, self._in_force)\n",
    ),
    Mutation(
        "Neben dem Namen der verlorenen steht noch, dass eine eingegeben war",
        ZERO_QUESTIONS,
        "not (is_any or self._lost[zero.system])",
        "not is_any",
    ),
    Mutation(
        "Gilt keine, behauptet der Dialog nach einem Update, jemand habe eine eingegeben",
        ZERO_QUESTIONS,
        '    f"(M98), oder {_NO_NOTE}. Jetzt gilt keine."\n',
        '    "(M98). Jetzt gilt keine."\n',
    ),
    Mutation(
        "Dass auch ein Unterprogramm der Grund sein kann, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        '    "in MDI eine Verschiebung eingegeben (G52 oder G92) oder ein '
        'Unterprogramm aufgerufen worden "\n'
        '    f"(M98), oder',
        '    "in MDI eine Verschiebung eingegeben worden "\n    f"(G52 oder G92), oder',
    ),
    Mutation(
        "Der Dialog zeigt den Nullpunkt, der beim Start gilt, statt den des Programms",
        PROGRAM_RUNNER,
        "first = _where_it_works(uses).system if uses else basis.zero.system",
        "first = basis.zero.system",
    ),
    Mutation(
        "Der Dialog zeigt G54, auch wenn das Programm dort nur hochfährt",
        PROGRAM_RUNNER,
        "first = _where_it_works(uses).system if uses else basis.zero.system",
        "first = uses[0].system if uses else basis.zero.system",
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
        "Auch zu einem richtigen Nullpunkt sagt der Dialog, die Frage komme wieder",
        ZERO_QUESTIONS,
        "only_passing_by([use for use in self._uses if self._is_in_question(use)])",
        "only_passing_by(self._uses)",
    ),
    Mutation(
        "Dass das Programm dort nur fährt, fehlt bei einem verstellten Nullpunkt",
        ZERO_QUESTIONS,
        "    passes = only_passing_by([use for use in uses if use.system == system])\n",
        '    passes = ""\n',
    ),
    Mutation(
        "Auch in Achsen, die das Programm nicht fährt, galt die Verschiebung angeblich schon",
        ZERO_QUESTIONS,
        "            if known.typed_since & {origin_number(use.system, axis) "
        "for axis in use.axes}\n"
        "            and not",
        "            if known.typed_since & {*numbers_of(use.system)}\n            and not",
    ),
    Mutation(
        "Dass jemand eine Verschiebung eingegeben hat und keine mehr gilt, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "        return is_moved or self._has_lost_one or bool(self._holds_none)\n",
        "        return is_moved or self._has_lost_one\n",
    ),
    Mutation(
        "Dass er mit G92 in einem anderen System genullt hat, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "        if not here or not _is_close(self._in_force, _shift_of(self._known.points)):\n",
        "        if True:\n",
    ),
    Mutation(
        "Hat ein Programm die Verschiebung geändert, gilt sein G92 im Dialog noch",
        ZERO_QUESTIONS,
        "        if not here or not _is_close(self._in_force, _shift_of(self._known.points)):\n",
        "        if not here:\n",
    ),
    Mutation(
        "Auch wo das Programm nur fährt, sagt der Dialog, wo die Null nach G92 liegt",
        ZERO_QUESTIONS,
        "            if use.cuts and _is_shift(_only(way, matters)) and "
        "self._is_in_question(use):\n",
        "            if _is_shift(_only(way, matters)) and self._is_in_question(use):\n",
    ),
    Mutation(
        "Auch in einer Achse, die das Programm nicht fräst, liegt die Null "
        "nach G92 angeblich falsch",
        ZERO_QUESTIONS,
        "            if use.cuts and _is_shift(_only(way, matters)) and "
        "self._is_in_question(use):\n",
        "            if use.cuts and _is_shift(way) and self._is_in_question(use):\n",
    ),
    Mutation(
        "Auch nach dem Bestätigen sagt der Dialog, wo die Null nach G92 liegt",
        ZERO_QUESTIONS,
        "            if use.cuts and _is_shift(_only(way, matters)) and "
        "self._is_in_question(use):\n",
        "            if use.cuts and _is_shift(_only(way, matters)):\n",
    ),
    Mutation(
        "Der Dialog sagt nicht, welche Verschiebung jetzt gilt",
        ZERO_QUESTIONS,
        '        return " ".join((f"Jetzt gilt {_places(self._in_force)}.", *how))\n',
        '        return " ".join(how) or "Jetzt gilt eine andere."\n',
    ),
    Mutation(
        "Dass das Programm die Verschiebung am Ende zurücknimmt, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "            if not _is_shift(self._gone):\n",
        "            if True:\n",
    ),
    Mutation(
        "Dass die Verschiebung nach dem Programm bleibt, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        'return f"Dieses Programm nimmt {it} nicht zurück." if holds else ""',
        'return ""',
    ),
    Mutation(
        "Auch wo keine gilt, sagt der Dialog, das Programm nehme sie nicht zurück",
        ZERO_QUESTIONS,
        "                holds = _is_shift(self._in_force)\n",
        "                holds = True\n",
    ),
    Mutation(
        "Dass G52 und G92 einander ersetzen, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        '    return f"{says} {_ONLY_ONE_COUNTS}"\n',
        "    return says\n",
    ),
    Mutation(
        "Der Dialog rät zu G52, auch wenn das Programm es wieder zurücknimmt",
        ZERO_QUESTIONS,
        "_is_nothing((0.0 if axis in use.never_cuts_with else shift[axis]) - wanted[axis])",
        "_is_nothing(shift[axis] - wanted[axis])",
    ),
    Mutation(
        "Der Dialog rät zu einem G52, mit dem das Programm nur hochfährt",
        ZERO_QUESTIONS,
        "_is_nothing((0.0 if axis in use.never_cuts_with else shift[axis]) - wanted[axis])",
        "_is_nothing((0.0 if axis in use.never_with else shift[axis]) - wanted[axis])",
    ),
    Mutation(
        "Kennt er die Null nur verschoben, sagt der Rat nichts vom neuen Nullen",
        ZERO_QUESTIONS,
        "if shifts and not seen and is_all and not self._where_g92_has_shown_zero():",
        "if shifts and is_all and not self._where_g92_has_shown_zero():",
    ),
    Mutation(
        "Hilft keine der Verschiebungen überall, sagt der Rat nichts vom neuen Nullen",
        ZERO_QUESTIONS,
        "if shifts and not seen and is_all and not self._where_g92_has_shown_zero():",
        "if shifts and not seen and not self._where_g92_has_shown_zero():",
    ),
    Mutation(
        "Nach G92 im falschen System sagt der Rat nichts vom neuen Nullen",
        ZERO_QUESTIONS,
        "if shifts and not seen and is_all and not self._where_g92_has_shown_zero():",
        "if shifts and not seen and is_all:",
    ),
    Mutation(
        "Der Rat sagt immer, den Nullpunkt neu zu setzen",
        ZERO_QUESTIONS,
        "if shifts and not seen and is_all and not self._where_g92_has_shown_zero():",
        "if False:",
    ),
    Mutation(
        "Galt die Verschiebung schon beim Nullen, ist im Rat unklar, welche er meint",
        ZERO_QUESTIONS,
        "        only_one = len(lost | seen) == 1 and not self._held_before\n",
        "        only_one = len(lost | seen) == 1\n",
    ),
    Mutation(
        "Der Rat behält eine Verschiebung, die das Programm in diesem System zurücknimmt",
        ZERO_QUESTIONS,
        "        return is_right and not any(\n"
        "            use.never_cuts_with for use in self._uses if use.system in others\n"
        "        )\n",
        "        return is_right\n",
    ),
    Mutation(
        "Dass auch ein System neu zu nullen ist, in dem keine der "
        "Verschiebungen passt, fehlt im Rat",
        ZERO_QUESTIONS,
        "        found |= {\n            use.system\n",
        "        _ = {\n            use.system\n",
    ),
    Mutation(
        "Eine Achse, die das Programm nicht fährt, zählt beim Rat mit",
        ZERO_QUESTIONS,
        "matters = {axis for use in self._uses for axis in {*use.axes} - use.never_cuts_with}",
        "matters = {0, 1, 2}",
    ),
    Mutation(
        "Dass vielleicht nur die Notiz fehlt, sagt der Dialog bei einer Verschiebung nicht",
        ZERO_QUESTIONS,
        'f"hat mit # gerechnet, oder {_NO_NOTE}. Jetzt',
        'f"hat mit # gerechnet. Jetzt',
    ),
    Mutation(
        "Ohne Vorschau stellt der Dialog eine Frage ohne Text",
        ZERO_QUESTIONS,
        '        texts.append(f"Seit dem letzten Mal ist {_SOMETHING_TYPED}")\n',
        '        texts.append("")\n',
    ),
    Mutation(
        "Ohne Vorschau sagt der Dialog nicht, wo er mit G92 genullt hat",
        ZERO_QUESTIONS,
        "    if known.g92_in and _is_close(in_force, _shift_of(known.points)):\n",
        "    if False:\n",
    ),
    Mutation(
        "Beim allerersten Blick gilt jede Verschiebung als Absicht",
        ZERO_POINTS,
        "        return cls(now.taking(doubtful, ZeroPoints()))\n",
        "        return cls(now)\n",
    ),
    Mutation(
        "Nach einem Neustart zählt noch, was er davor gesetzt hat",
        ZERO_POINTS,
        "            self._doing = self._set_aside = self._followed = None\n"
        "            self._begins_with",
        "            self._begins_with",
    ),
    Mutation(
        "Eine Notiz aus einer früheren Fassung gilt, als wäre sie von dieser",
        ZERO_POINTS,
        "_TYPED_SINCE: Final = 260_000",
        "_TYPED_SINCE: Final = 130_000",
    ),
    Mutation(
        "Nach einem Neustart ist vergessen, was er eingegeben hat",
        ZERO_POINTS,
        "for place, shift in zip(_TYPED, self.typed_in(system), strict=False)",
        "for place, shift in zip(_TYPED, (), strict=False)",
    ),
    Mutation(
        "Nach einem Neustart zählt nur noch die letzte Verschiebung, die er eingegeben hat",
        ZERO_POINTS,
        "for place, shift in zip(_TYPED, self.typed_in(system), strict=False)",
        "for place, shift in zip(_TYPED[:1], self.typed_in(system), strict=False)",
    ),
    Mutation(
        "Eine Verschiebung, die er gesehen hat, fehlt im bekannten Stand",
        ZERO_POINTS,
        "_with_each_shift(points, self.shifts).with_elsewhere(unsure)",
        "_with_each_shift(points, {}).with_elsewhere(unsure)",
    ),
    Mutation(
        "„G92“ gehört zum selben Zug wie sein G52, und nach dem Messen ist es vergessen",
        ZERO_POINTS,
        "        return self.places != self.zeroes\n",
        "        return False\n",
    ),
    Mutation(
        "Nennt er die Zahl selbst, rechnet er scheinbar nie mit der Verschiebung von vorher",
        ZERO_POINTS,
        "            known = known._and_typed(system, self.shift_in(system))\n",
        "            pass\n",
    ),
    Mutation(
        "Eine eingegebene Verschiebung zählt nur in dem System, das gerade gilt",
        ZERO_POINTS,
        "        for system in _SYSTEMS:\n            seen, before",
        "        for system in (act.system,):\n            seen, before",
    ),
    Mutation(
        "„G52 Y20“ macht auch eine Verschiebung in X bekannt",
        ZERO_POINTS,
        "                else seen[axis]\n",
        "                else shift\n",
    ),
    Mutation(
        "Nach „G52 X60“ und „G52 Y20“ kennt er scheinbar nur die zweite",
        ZERO_POINTS,
        "                or any(_is_nothing(shift - other[axis]) for other in before)\n",
        "",
    ),
    Mutation(
        "Das Gedächtnis hat nur Platz für zwei Verschiebungen",
        ZERO_POINTS,
        "_TYPED: Final = (200_000, 210_000, 220_000)",
        "_TYPED: Final = (200_000, 210_000)",
    ),
    Mutation(
        "Dieselbe Verschiebung noch einmal drängt eine andere aus dem Gedächtnis",
        ZERO_POINTS,
        "[each for each in self.typed_in(system) if not _is_close(each, shift)]",
        "[*self.typed_in(system)]",
    ),
    Mutation(
        "Kehrt er zur gesehenen zurück, drängt das eine andere aus dem Gedächtnis",
        ZERO_POINTS,
        "        if _is_close(shift, self.shift_in(system)):\n            return self\n",
        "",
    ),
    Mutation(
        "Unter einer Verschiebung genullt, gilt die Null scheinbar auch ohne sie",
        ZERO_POINTS,
        "            shifts[number] = now[shift]\n            system, axis",
        "            shifts.pop(number, None)\n            system, axis",
    ),
    Mutation(
        "Neu genullt, zählt noch, was er davor eingegeben hat",
        ZERO_POINTS,
        "            typed[system] = _agreeing(typed.get(system, ()), axis, now[shift])\n",
        "",
    ),
    Mutation(
        "Bestätigt ist auch, wonach niemand gefragt hat",
        ZERO_POINTS,
        "            points=self.points.taking(asked - elsewhere, now),\n",
        "            points=now,\n",
    ),
    Mutation(
        "Auch wo das bestätigte Programm nicht fährt, gilt der Nullpunkt als gesehen",
        ZERO_POINTS,
        "            points=self.points.taking(asked - elsewhere, now),\n",
        "            points=self.points.taking(asked, now),\n",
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
        "Nach jedem Start gilt alles Unklare als bestätigt",
        ZERO_POINTS,
        "unclear=frozenset(unclear - (asked & looked_at)),",
        "unclear=frozenset(),",
    ),
    Mutation(
        "Auch bestätigt bleibt ein unklarer Nullpunkt unklar",
        ZERO_POINTS,
        "unclear=frozenset(unclear - (asked & looked_at)),",
        "unclear=frozenset(unclear),",
    ),
    Mutation(
        "Auch wo das bestätigte Programm gar nicht fährt, ist danach nichts mehr unklar",
        ZERO_POINTS,
        "unclear=frozenset(unclear - (asked & looked_at)),",
        "unclear=frozenset(unclear - asked),",
    ),
    Mutation(
        "Fährt ein Programm zwischendurch doch verschoben, gilt es nach dem "
        "Bestätigen als unverschoben",
        ZERO_POINTS,
        "frozenset(self.begins_without) & {*self.ends_without} - {*self.alternates}",
        "frozenset(self.begins_without) & {*self.ends_without}",
    ),
    Mutation(
        "Ohne Vorschau ist nach dem Start vergessen, womit er gerechnet hat",
        PROGRAM_RUNNER,
        "            return everything, False\n        if not found:",
        "            return everything, True\n        if not found:",
    ),
    Mutation(
        "Lässt sich nichts vergleichen, gilt trotzdem alles als bestätigt",
        PROGRAM_RUNNER,
        "        except PreviewError:\n            return everything, False\n",
        "        except PreviewError:\n            return everything, True\n",
    ),
    Mutation(
        "Lässt sich nichts vergleichen, fragt niemand",
        PROGRAM_RUNNER,
        "        except PreviewError:\n            return everything, False\n",
        "        except PreviewError:\n            return [], False\n",
    ),
    Mutation(
        "Ohne Vorschau fragt niemand nach Nullpunkten",
        PROGRAM_RUNNER,
        "            return everything, False\n        if not found:",
        "            return [], False\n        if not found:",
    ),
    Mutation(
        "Führt eine Änderung das Programm woandershin, fragt trotzdem niemand",
        PROGRAM_RUNNER,
        "        if altogether is None:\n            return [], True\n",
        "        return [], True\n",
    ),
    Mutation(
        "Nimmt das Programm die Verschiebung zurück, bestätigt man sie trotzdem",
        RECORDER,
        "begins_without=tuple(axis for axis in range(3) if phases[axis][0]),",
        "begins_without=(),",
    ),
    Mutation(
        "Fährt das Programm verschoben, gilt die bestätigte Verschiebung als zurückgenommen",
        RECORDER,
        "begins_without=tuple(axis for axis in range(3) if phases[axis][0]),",
        "begins_without=(0, 1, 2),",
    ),
    Mutation(
        "Nimmt ein Programm die Verschiebung erst mittendrin zurück, merkt es die Vorschau nicht",
        RECORDER,
        "ends_without=tuple(axis for axis in range(3) if phases[axis][-1]),",
        "ends_without=tuple(axis for axis in range(3) if phases[axis][0]),",
    ),
    Mutation(
        "Holt ein Programm die Verschiebung wieder zurück, merkt es die Vorschau nicht",
        RECORDER,
        "alternates=tuple(axis for axis in range(3) if len(phases[axis]) > 2),",
        "alternates=(),",
    ),
    Mutation(
        "Schon ein Wechsel gilt der Vorschau als Hin und Her",
        RECORDER,
        "if len(phases[axis]) > 2),",
        "if len(phases[axis]) > 1),",
    ),
    Mutation(
        "Der Vergleich liest auch dann alles noch einmal, wenn es auf nichts ankommt",
        INTERPRETER,
        "            if differences == [None]:\n",
        "            if False:\n",
    ),
    Mutation(
        "Dass die Null nur zuerst woanders liegt, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        '        when = "zuerst" if first else "zuletzt"\n',
        '        when = "zuletzt"\n',
    ),
    Mutation(
        "Wechselt die Null hin und her, sagt der Dialog nur zuerst oder zuletzt",
        ZERO_QUESTIONS,
        "return f\"{'zeitweise' if self.alternates else when} woanders: {first or last}\"",
        'return f"{when} woanders: {first or last}"',
    ),
    Mutation(
        "Liegt die Null erst hier und dann dort, nennt der Dialog nur das Ende",
        ZERO_QUESTIONS,
        "        if first == last:\n",
        "        if last:\n",
    ),
    Mutation(
        "Wechselt die Null zwischen zwei Stellen, sagt der Dialog nur zuerst und dann",
        ZERO_QUESTIONS,
        '("teils", "teils") if self.alternates else ("zuerst", "dann")',
        '("zuerst", "dann")',
    ),
    Mutation(
        "Dass eine Verschiebung unklar ist, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "        if self._unclear:\n            yield _unclear_shift(self._now, self._unclear)\n",
        "        if False:\n            yield _unclear_shift(self._now, self._unclear)\n",
    ),
    Mutation(
        "Was aus seiner Verschiebung geworden ist, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "        elif how := self._what_became_of_it():\n",
        '        elif how := "":\n',
    ),
    Mutation(
        "Kennt er eines von zwei Systemen ohne Verschiebung, sagt der Dialog das Falsche",
        ZERO_QUESTIONS,
        '        if not all(_is_shift(zero.known) for zero in self._off):\n            return ""\n',
        "",
    ),
    Mutation(
        "Neben einer Verschiebung, die er kennt, verschweigt der Dialog die andere",
        ZERO_QUESTIONS,
        "        if self._has_lost_one or not self._off:\n",
        "        if not self._off:\n",
    ),
    Mutation(
        "Neben einer unklaren Verschiebung verschweigt der Dialog, was in G56 gilt",
        ZERO_QUESTIONS,
        "            zero.system in named\n            and zero",
        "            zero",
    ),
    Mutation(
        "Dass das Programm die Verschiebung erst später zurücknimmt, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "return _is_close(self.first, way) and _is_close(self.last, way)",
        "return _is_close(self.first, way)",
    ),
    Mutation(
        "Dass das Programm die Verschiebung nur zuerst zurücknimmt, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "return _is_close(self.first, way) and _is_close(self.last, way)",
        "return _is_close(self.last, way)",
    ),
    Mutation(
        "Nimmt das Programm nur einen Teil zurück, behauptet der Dialog alles",
        ZERO_QUESTIONS,
        'return it if _is_close(shift, self._in_force) else f"{_places(shift)} davon"',
        "return it",
    ),
    Mutation(
        "Was nach dem Programm nicht mehr gilt, merkt die Vorschau nicht",
        RECORDER,
        "leaves_without=tuple(sorted(self._own_shift)),",
        "leaves_without=(),",
    ),
    Mutation(
        "Fährt das Programm danach nur noch in X, behauptet der Dialog, in Z gelte sie weiter",
        ZERO_QUESTIONS,
        'for shift, how in ((self._gone, ""), (for_a_while, "zeitweise "))',
        'for shift, how in ((_minus(self._taken_back, for_a_while), ""), '
        '(for_a_while, "zeitweise "))',
    ),
    Mutation(
        "Kommt sie wieder, behauptet der Dialog, sie sei nach dem Programm weg",
        ZERO_QUESTIONS,
        'for shift, how in ((self._gone, ""), (for_a_while, "zeitweise "))',
        'for shift, how in ((self._taken_back, ""),)',
    ),
    Mutation(
        "Dass das Programm die Verschiebung zurücknimmt, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "        return f\"Dieses Programm nimmt {' und '.join(does)}.\"\n",
        '        return ""\n',
    ),
    Mutation(
        "Eine verlorene Verschiebung nennt der Dialog nicht",
        ZERO_QUESTIONS,
        '        if not self._has_lost_one:\n            return ""\n',
        '        if True:\n            return ""\n',
    ),
    Mutation(
        "Für welche Systeme er eine Verschiebung eingegeben hat, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "        if len({*self._lost.values()}) == 1:\n",
        "        if True:\n",
    ),
    Mutation(
        "Der Dialog zählt jedes System auf, auch wenn die Verschiebung für alle dieselbe war",
        ZERO_QUESTIONS,
        "        if len({*self._lost.values()}) == 1:\n",
        "        if False:\n",
    ),
    Mutation(
        "Neben der geltenden klingt die verlorene Verschiebung wie die einzige",
        ZERO_QUESTIONS,
        'also = " auch" if is_another else ""',
        'also = ""',
    ),
    Mutation(
        "Hat ein Programm die Verschiebung geändert, heißt es zurückgenommen",
        ZERO_QUESTIONS,
        '"geändert oder zurückgenommen" if _is_shift(_shift_of(now)) else "zurückgenommen"',
        '"zurückgenommen"',
    ),
    Mutation(
        "Gilt sie noch, nennt der Dialog sie verloren",
        ZERO_QUESTIONS,
        "        and any(counts[axis] and not _is_nothing(shift[axis] - "
        "in_force[axis]) for axis in range(3))\n",
        "        and any(counts)\n",
    ),
    Mutation(
        "Hat er sie selbst ersetzt, klagt der Dialog trotzdem über die alte",
        ZERO_QUESTIONS,
        "        and (is_as_seen or _is_nothing(there) or not _is_nothing(there - mine[axis]))\n",
        "",
    ),
    Mutation(
        "Hat er sie selbst zurückgenommen, verschweigt es der Dialog",
        ZERO_QUESTIONS,
        "(is_as_seen or _is_nothing(there) or not _is_nothing(there - mine[axis]))",
        "(is_as_seen or not _is_nothing(there - mine[axis]))",
    ),
    Mutation(
        "Kehrt er zur gesehenen zurück, verschweigt der Dialog die andere",
        ZERO_QUESTIONS,
        "(is_as_seen or _is_nothing(there) or not _is_nothing(there - mine[axis]))",
        "(_is_nothing(there) or not _is_nothing(there - mine[axis]))",
    ),
    Mutation(
        "In einer unklaren Achse nennt der Dialog einen Betrag",
        ZERO_QUESTIONS,
        "        number not in known.unclear_shift\n        and (is_as_seen",
        "        (is_as_seen",
    ),
    Mutation(
        "Auch die eigene Verschiebung schiebt der Dialog einem Programm zu",
        ZERO_QUESTIONS,
        "{a for a in range(3) if not _is_nothing(in_force[a] - mine[a])}",
        "{0, 1, 2}",
    ),
    Mutation(
        "Dass ein Programm die Verschiebung stehen ließ, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        '    if not _is_shift(foreign):\n        return ""\n',
        '    if True:\n        return ""\n',
    ),
    Mutation(
        "Der Dialog schiebt alles einem Programm zu, auch wenn nur ein Teil von ihm ist",
        ZERO_QUESTIONS,
        'what = "Das" if _is_close(foreign, in_force) else f"{_places(foreign)} davon"',
        'what = "Das"',
    ),
    Mutation(
        "Nach einer abgebrochenen Zeile rät der Dialog, einen richtigen Nullpunkt neu zu setzen",
        ZERO_QUESTIONS,
        "        if self._unclear and not takes_it_back_itself:\n"
        "            return _ADVICE_IF_UNCLEAR\n",
        "",
    ),
    Mutation(
        "Nimmt das Programm sie selbst zurück, rät der Dialog zu einem G52, das nichts hilft",
        ZERO_QUESTIONS,
        "        if self._unclear and not takes_it_back_itself:\n",
        "        if self._unclear:\n",
    ),
    Mutation(
        "Ist unklar, was gilt, nennt der Rat trotzdem eine bestimmte Verschiebung",
        ZERO_QUESTIONS,
        "shifts = [] if self._unclear else self._shifts_that_help()",
        "shifts = self._shifts_that_help()",
    ),
    Mutation(
        "Der Dialog rät zu einem G52, das in G55 falsch ist",
        ZERO_QUESTIONS,
        "for wanted in self._wanted(use)) for use in self._uses\n            ):",
        "for wanted in self._wanted(use)) for use in self._uses[:1]\n            ):",
    ),
    Mutation(
        "Kommen zwei Verschiebungen in Frage, nennt der Rat nur eine",
        ZERO_QUESTIONS,
        "    texts, some = [], [shift for shift in shifts if _is_shift(shift)]\n",
        "    texts, some = [], [shift for shift in shifts if _is_shift(shift)][:1]\n",
    ),
    Mutation(
        "Statt der verlorenen Verschiebung nennt der Rat nur die alte",
        ZERO_QUESTIONS,
        "return (*others, *self._lost[use.system], self._known.shift_in(use.system))",
        "return (*others, self._known.shift_in(use.system))",
    ),
    Mutation(
        "Statt der alten Verschiebung nennt der Rat nur die verlorene",
        ZERO_QUESTIONS,
        "return (*others, *self._lost[use.system], self._known.shift_in(use.system))",
        "return (*others, *self._lost[use.system])",
    ),
    Mutation(
        "Dass die geltende auch für ein anderes System eingegeben ist, zählt beim Rat nicht",
        ZERO_QUESTIONS,
        "return (*others, *self._lost[use.system], self._known.shift_in(use.system))",
        "return (*self._lost[use.system], self._known.shift_in(use.system))",
    ),
    Mutation(
        "Nimmt das Programm sie nur in einem System zurück, sagt der Rat nichts vom neuen Nullen",
        ZERO_QUESTIONS,
        "        return (*self._known.typed_in(use.system), self._known.shift_in(use.system))\n",
        "        return self._worth_a_line(use)\n",
    ),
    Mutation(
        "Dass das Programm die Verschiebung nur in einem System zurücknimmt, sagt der Dialog nicht",
        ZERO_QUESTIONS,
        "        is_everywhere = len(there) == len(self._uses)\n",
        "        is_everywhere = True\n",
    ),
    Mutation(
        "Der Rat nennt eine Verschiebung, die für dieses Programm nichts ändert",
        ZERO_QUESTIONS,
        "            if makes_a_difference and all(\n",
        "            if all(\n",
    ),
    Mutation(
        "Vor dem neuen Nullen rät der Dialog nicht, die Verschiebung zurückzunehmen",
        ZERO_QUESTIONS,
        'anew = "" if not _is_shift(self._in_force) or self._is_needed else '
        '"in MDI G92.1 eingeben, "',
        'anew = ""',
    ),
    Mutation(
        "Der Dialog rät zu G92.1, obwohl keine Verschiebung gilt",
        ZERO_QUESTIONS,
        'anew = "" if not _is_shift(self._in_force) or self._is_needed else '
        '"in MDI G92.1 eingeben, "',
        'anew = "" if self._is_needed else "in MDI G92.1 eingeben, "',
    ),
    Mutation(
        "Der Dialog rät zu G92.1, obwohl das andere System mit ihr stimmt",
        ZERO_QUESTIONS,
        'anew = "" if not _is_shift(self._in_force) or self._is_needed else '
        '"in MDI G92.1 eingeben, "',
        'anew = "" if not _is_shift(self._in_force) else "in MDI G92.1 eingeben, "',
    ),
    Mutation(
        "Der Rat nennt nur Systeme, die gerade woanders liegen",
        ZERO_QUESTIONS,
        "            if not all(_fits(use, self._in_force, wanted) for wanted "
        "in self._wanted(use))\n",
        "            if False\n",
    ),
    Mutation(
        "Neu setzen soll er den Nullpunkt in jedem System des Programms",
        ZERO_QUESTIONS,
        "        return [use.system for use in self._uses if use.system in found or not found]\n",
        "        return [use.system for use in self._uses]\n",
    ),
    Mutation(
        "Im Rat fehlt das System, dessen Verschiebung unklar ist",
        ZERO_QUESTIONS,
        "        found = {*self._unclear, *(zero.system for zero in self._off)}\n",
        "        found = {zero.system for zero in self._off}\n",
    ),
    Mutation(
        "Der Rat mit G52 lässt eine Achse verschoben, die er nicht nennt",
        ZERO_QUESTIONS,
        "        if wanted or not _is_nothing(now)\n",
        "        if wanted\n",
    ),
    Mutation(
        "Dass keine Verschiebung auch richtig wäre, sagt der Rat nicht",
        ZERO_QUESTIONS,
        "    if len(some) < len(shifts):\n",
        "    if False:\n",
    ),
    Mutation(
        "Ohne Vorschau rät der Dialog nach einer abgebrochenen Zeile zu irgendeiner Verschiebung",
        ZERO_QUESTIONS,
        '    if known.unclear_shift:\n        return " ".join((*texts, _ADVICE_IF_UNCLEAR))\n',
        "",
    ),
    Mutation(
        "Ohne Vorschau verschweigt der Dialog, dass das Programm sie vielleicht zurücknimmt",
        ZERO_QUESTIONS,
        "    if _is_shift(in_force):  # Mit einer Vorschau wüsste jemand etwas darüber.\n",
        "    if False:\n",
    ),
    Mutation(
        "Ohne Vorschau nennt der Dialog nicht, was er eingegeben hat",
        ZERO_QUESTIONS,
        "dict.fromkeys((known.shift_in(system), *_typed_and_gone(system, now, known)))",
        "(known.shift_in(system),)",
    ),
    Mutation(
        "Ohne Vorschau nennt der Dialog nicht, womit er seine Nullpunkte kennt",
        ZERO_QUESTIONS,
        "dict.fromkeys((known.shift_in(system), *_typed_and_gone(system, now, known)))",
        "_typed_and_gone(system, now, known)",
    ),
    Mutation(
        "Ohne Vorschau steht die geltende Verschiebung auch als verlorene da",
        ZERO_QUESTIONS,
        "if _is_shift(shift) and not _is_close(shift, in_force):",
        "if _is_shift(shift):",
    ),
    Mutation(
        "Ohne Vorschau rät der Dialog zu jeder von neun Verschiebungen",
        ZERO_QUESTIONS,
        "    if len(others) <= _FEW:\n",
        "    if True:\n",
    ),
    Mutation(
        "Ohne Vorschau sagt der Dialog nicht, dass G92.1 die geltende zurücknimmt",
        ZERO_QUESTIONS,
        "    if _is_shift(in_force):\n        texts.append(_type_none(",
        "    if False:\n        texts.append(_type_none(",
    ),
    Mutation(
        "Gilt sie für alle neun Systeme, zählt der Dialog sie auf",
        ZERO_QUESTIONS,
        "    if len(others) == 1 and len(*systems_of.values()) == len(_SYSTEMS):\n",
        "    if False:\n",
    ),
    Mutation(
        "Galt sie nur für zwei Systeme, verschweigt es der Dialog",
        ZERO_QUESTIONS,
        "    if len(others) == 1 and len(*systems_of.values()) == len(_SYSTEMS):\n",
        "    if len(others) == 1:\n",
    ),
    Mutation(
        "Ohne Vorschau behauptet der Dialog, das Programm arbeite in G54",
        ZERO_QUESTIONS,
        "    if is_guess:\n        says = (",
        "    if False:\n        says = (",
    ),
    Mutation(
        "Dass vielleicht nur die Notiz fehlt, sagt der Dialog bei einem Nullpunkt nicht",
        ZERO_QUESTIONS,
        'f"gerechnet oder lief nicht bis zum Ende, oder {_NO_NOTE}."',
        '"gerechnet oder lief nicht bis zum Ende."',
    ),
    Mutation(
        "Nach einem Neustart ist vergessen, mit welcher Verschiebung er einen Nullpunkt kennt",
        ZERO_POINTS,
        "self.shifts.get(number, 0.0) for number in _ORIGINS},",
        "0.0 for number in _ORIGINS},",
    ),
    Mutation(
        "Nach einem Neustart gilt eine unklare Verschiebung als klar",
        ZERO_POINTS,
        "**{_UNCLEAR_SHIFT + number: float(number in self.unclear_shift) for",
        "**{_UNCLEAR_SHIFT + number: 0.0 for",
    ),
    Mutation(
        "Eine Verschiebung, die der Bediener kennt, zählt beim Vergleich doppelt",
        ZERO_POINTS,
        "return ZeroPoints({**values, **dict.fromkeys(SHIFTS, 0.0)})",
        "return ZeroPoints(values)",
    ),
    Mutation(
        "Was ein Programm ausgesetzt hat, gilt als gewollt",
        ZERO_POINTS,
        "self.shifted(self.trusted.taking(SUSPENDED_SHIFTS, ZeroPoints()))",
        "self.shifted(self.trusted)",
    ),
    Mutation(
        "Getipptes G52 macht einen verstellten Nullpunkt bekannt",
        ZERO_POINTS,
        "        points = known.points.taking(act.numbers, now)\n",
        "        points = now if act.numbers & {*SHIFTS} else "
        "known.points.taking(act.numbers, now)\n",
    ),
    Mutation(
        "Nennt er die Zahl selbst, hängt sie scheinbar weiter an der Verschiebung",
        ZERO_POINTS,
        "for number, shift in self.shifts.items() if number not in named}",
        "for number, shift in self.shifts.items()}",
    ),
    Mutation(
        "Wer in MDI misst, meint scheinbar das System, das gerade gilt",
        ZERO_POINTS,
        "        set_by_hand = self.set_by_hand | act.origins\n",
        "        set_by_hand = self.set_by_hand | act.origins | act.places\n",
    ),
    Mutation(
        "Eine getippte Verschiebung gilt als Arbeit in dem System, das gerade gilt",
        ZERO_POINTS,
        "{_ORIGINS[number][0] for number in act.origins}",
        "{_ORIGINS[number][0] for number in act.origins | act.places}",
    ),
    Mutation(
        "Mit G92 genullt, gilt der Nullpunkt wie mit dem Knopf gesetzt",
        ZERO_POINTS,
        "frozenset(n for n in self.places if _shift_for(n) not in self.numbers)",
        "self.places",
    ),
    Mutation(
        "Mit falscher Länge oder Drehung genullt, ist nichts unklar",
        ZERO_POINTS,
        "            if not is_reliable:\n                unclear.add(number)\n",
        "            if False:\n                unclear.add(number)\n",
    ),
    Mutation(
        "In einem System genullt, das ein Programm gedreht hat, ist nichts unklar",
        ZERO_POINTS,
        "    return axis == 2 or _same(now, known, rotation_number(system))\n",
        "    return True\n",
    ),
    Mutation(
        "Z gilt als unklar, wenn ein Programm das System gedreht hat",
        ZERO_POINTS,
        "    return axis == 2 or _same(now, known, rotation_number(system))\n",
        "    return _same(now, known, rotation_number(system))\n",
    ),
    Mutation(
        "„G10 L20“ in MDI macht auch die Verschiebung eines Programms zu seiner",
        ZERO_POINTS,
        "            if _is_nothing(now[shift]):\n                # Der Knopf",
        "            if True:\n                # Der Knopf",
    ),
    Mutation(
        "Hat der Knopf eine Verschiebung zurückgenommen, gilt sie scheinbar noch als seine",
        ZERO_POINTS,
        "            if _is_nothing(now[shift]):\n                # Der Knopf",
        "            if False:\n                # Der Knopf",
    ),
    Mutation(
        "Zeigt die Anzeige schon null, sagt ihm nach G92 niemand, dass die Null nicht hier liegt",
        ZERO_POINTS,
        "            if is_reliable and number not in act.zeroes:\n",
        "            if False:\n",
    ),
    Mutation(
        "Nach jedem G92 über einem verstellten Nullpunkt verschweigt der Dialog, um wie viel",
        ZERO_POINTS,
        "is_reliable = not _is_nothing(now[shift] - shifts.get(number, 0.0)) or _same(",
        "is_reliable = _same(",
    ),
    Mutation(
        "Dass „G10 L2 P1 X161“ in einem gedrehten System auch Y bewegt, sagt ihm niemand",
        ZERO_POINTS,
        "        unclear |= _half_named(act, now, points)\n",
        "",
    ),
    Mutation(
        "Hat ein Programm die Drehung zurückgenommen, gilt eine halb genannte Stelle als bekannt",
        ZERO_POINTS,
        "if now[rotation_number(system)] or known[rotation_number(system)]\n",
        "if now[rotation_number(system)]\n",
    ),
    Mutation(
        "Hat ein Programm ein System gedreht, gilt eine halb genannte Stelle als bekannt",
        ZERO_POINTS,
        "if now[rotation_number(system)] or known[rotation_number(system)]\n",
        "if known[rotation_number(system)]\n",
    ),
    Mutation(
        "Dreht er ein verschobenes System, sagt ihm niemand, dass die Null wandert",
        ZERO_POINTS,
        "            and (shifted | unclear) & {*numbers_of(system)[:2]}\n",
        "            and unclear & {*numbers_of(system)[:2]}\n",
    ),
    Mutation(
        "Was vor dem Drehen in X unklar war, ist es danach nicht in Y",
        ZERO_POINTS,
        "            and (shifted | unclear) & {*numbers_of(system)[:2]}\n",
        "            and shifted & {*numbers_of(system)[:2]}\n",
    ),
    Mutation(
        "Dreht er G55, gilt es wegen seiner Verschiebung in G54 als unklar",
        ZERO_POINTS,
        "            and (shifted | unclear) & {*numbers_of(system)[:2]}\n",
        "            and (shifted | unclear)\n",
    ),
    Mutation(
        "Bricht ein Stopp die Zeile ab, gilt weiter, was davor war",
        ZERO_POINTS,
        "return before.working_in(act).doubting(act, now)",
        "return before.working_in(act)",
    ),
    Mutation(
        "Eine gerechnete oder abgebrochene Verschiebung gilt als gesehen",
        ZERO_POINTS,
        "            unclear_shift=self.unclear_shift | named,\n",
        "",
    ),
    Mutation(
        "Bricht die Zeile ab, ist die Verschiebung nur in dem System unklar, das gerade gilt",
        ZERO_POINTS,
        "for number in _ORIGINS if _shift_for(number) in act.numbers}",
        "for number in _ORIGINS if _shift_for(number) in act.numbers and "
        "_ORIGINS[number][0] == act.system}",
    ),
    Mutation(
        "Nullt eine gerechnete Zeile an eine Stelle, gilt das als gesehen",
        ZERO_POINTS,
        "unclear=self.unclear | act.zeroes | hangs_on_it | turned,",
        "unclear=self.unclear | hangs_on_it | turned,",
    ),
    Mutation(
        "Eine gerechnete Zahl für einen Nullpunkt gilt als gesehen",
        ZERO_POINTS,
        "unclear=self.unclear | act.zeroes | hangs_on_it | turned,",
        "unclear=self.unclear | act.zeroes | turned,",
    ),
    Mutation(
        "Eine gerechnete Drehung gilt als gesehen",
        ZERO_POINTS,
        "unclear=self.unclear | act.zeroes | hangs_on_it | turned,",
        "unclear=self.unclear | act.zeroes | hangs_on_it,",
    ),
    Mutation(
        "Eine gerechnete Zahl bewegt in einem gedrehten System scheinbar nur eine Achse",
        ZERO_POINTS,
        "{n for n in _ORIGINS if act.numbers & {*_carrying(n, now)}}",
        "{n for n in _ORIGINS if n in act.numbers}",
    ),
    Mutation(
        "Was in einer Achse gilt, die das Programm nicht fährt, sagt die Vorschau falsch",
        RECORDER,
        "driven.get(axis) or [axis in self._own_shift]",
        "driven.get(axis) or [False]",
    ),
    Mutation(
        "Die Vorschau nennt auch Achsen, die das Programm in einem System gar nicht fährt",
        RECORDER,
        "axes=tuple(sorted(driven)),",
        "axes=(0, 1, 2),",
    ),
    Mutation(
        "Fuhr es in einem System schon einmal, übersieht die Vorschau dort jede neue Verschiebung",
        RECORDER,
        "                self._nothing_new_in = None\n                self._own_shift = own\n",
        "                self._own_shift = own\n",
    ),
    Mutation(
        "Die Verschiebung vom Start gilt als die des Programms",
        RECORDER,
        "        if not self._begun:\n            self._first_shift = self._g92\n",
        "        if False:\n            self._first_shift = self._g92\n",
    ),
    Mutation(
        "Ein Wechsel nach G55 gilt als eigene Verschiebung des Programms",
        RECORDER,
        "own = (self._own_shift | changed | named) - back",
        "own = {0, 1, 2}",
    ),
    Mutation(
        "Nennt das Programm dieselbe Verschiebung noch einmal, gilt sie nicht als seine",
        RECORDER,
        "own = (self._own_shift | changed | named) - back",
        "own = (self._own_shift | changed) - back",
    ),
    Mutation(
        "Eine berechnete Verschiebung des Programms entgeht der Vorschau",
        RECORDER,
        "own = (self._own_shift | changed | named) - back",
        "own = (self._own_shift | named) - back",
    ),
    Mutation(
        "Holt G92.3 die Verschiebung vom Start zurück, gilt sie als eigene des Programms",
        RECORDER,
        "own = (self._own_shift | changed | named) - back",
        "own = self._own_shift | changed | named",
    ),
    Mutation(
        "Nennt das Programm selbst denselben Betrag wie beim Start, gilt er als der vom Start",
        RECORDER,
        "back = {a for a in changed - named if",
        "back = {a for a in changed if",
    ),
    Mutation(
        "Holt G92.3 eine andere Verschiebung zurück, gilt sie als die vom Start",
        RECORDER,
        "if abs(self._g92[a] - first[a]) <= _SAME_PLACE_MM}",
        "if True}",
    ),
    Mutation(
        "Nur mit G52 nimmt ein Programm eine Verschiebung zurück",
        RECORDER,
        'block.has("g", 52.0, 92.0, 92.1, 92.2)',
        'block.has("g", 52.0, 92.0)',
    ),
    Mutation(
        "Dass die letzte MDI-Zeile zu Ende kam, erfährt die Startprüfung nicht",
        PROGRAM_RUNNER,
        "zero_points.look(zero, basis.finished_command)",
        "zero_points.look(zero)",
    ),
    Mutation(
        "Eine übrig gebliebene Verschiebung bestätigt niemand",
        ZERO_QUESTIONS,
        "    if _is_shift(_shift_of(now)) or known.shifted_systems:\n",
        "    if known.shifted_systems:\n",
    ),
    Mutation(
        "Hat ein Programm die Verschiebung des Bedieners zurückgenommen, fragt niemand",
        ZERO_QUESTIONS,
        "    if _is_shift(_shift_of(now)) or known.shifted_systems:\n",
        "    if _is_shift(_shift_of(now)):\n",
    ),
    Mutation(
        "Nach der getippten Verschiebung fragt der Dialog nicht für sich",
        ZERO_QUESTIONS,
        'yield Leftover("shift_changed", SHIFTS, known.shifted(now))',
        'yield Leftover("shift_changed", SHIFTS, known.shifted(now)[:1])',
    ),
    Mutation(
        "Ohne Vorschau verschweigt der Dialog, was er in anderen Systemen kennt",
        ZERO_QUESTIONS,
        "    if is_guess or not question.says_something:\n",
        "    if not question.says_something:\n",
    ),
    Mutation(
        "Hat der Dialog zu den Systemen des Programms nichts zu sagen, sagt er nichts Brauchbares",
        ZERO_QUESTIONS,
        "    if is_guess or not question.says_something:\n",
        "    if is_guess:\n",
    ),
    Mutation(
        "Auch mit Vorschau nennt der Dialog Systeme, in denen das Programm nicht arbeitet",
        ZERO_QUESTIONS,
        "    if is_guess or not question.says_something:\n",
        "    if True:\n",
    ),
    Mutation(
        "Liegt die Null nur am Anfang woanders, sagt es der Dialog nicht",
        ZERO_QUESTIONS,
        "return _is_shift(self.first) or _is_shift(self.last)",
        "return _is_shift(self.last)",
    ),
    Mutation(
        "Liegt die Null erst am Ende woanders, sagt es der Dialog nicht",
        ZERO_QUESTIONS,
        "return _is_shift(self.first) or _is_shift(self.last)",
        "return _is_shift(self.first)",
    ),
    Mutation(
        "Der Dialog hält eine andere Verschiebung für die, die er kennt",
        ZERO_QUESTIONS,
        'return self._what_the_program_does("sie") if is_the_same else ""',
        'return self._what_the_program_does("sie")',
    ),
    Mutation(
        "Neben einer Verschiebung für alles verschweigt der Dialog, was in G55 woanders liegt",
        ZERO_QUESTIONS,
        "        if self._is_said_for_all():\n            return\n",
        "        return\n",
    ),
    Mutation(
        "Der Dialog sagt alles doppelt",
        ZERO_QUESTIONS,
        "        if self._is_said_for_all():\n            return\n",
        "",
    ),
    Mutation(
        "Der Dialog sagt nicht, dass das Programm die Verschiebung nur zeitweise zurücknimmt",
        ZERO_QUESTIONS,
        '(for_a_while, "zeitweise ")',
        '(for_a_while, "")',
    ),
    Mutation(
        "Dass man für den Nullpunkt G55 zuerst G55 wählen muss, sagt der Rat nicht",
        ZERO_QUESTIONS,
        "    if one_by_one == [here]:\n",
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
        "    if one_by_one == [here]:\n",
        "    if False:\n",
    ),
    Mutation(
        "Auch wenn das Programm sein System selbst wählt, soll er das alte wieder wählen",
        ZERO_QUESTIONS,
        "stays = any(use.system == here and not use.is_chosen for use in uses)",
        "stays = True",
    ),
    Mutation(
        "In einer unklaren Achse nennt der Dialog eine Entfernung",
        ZERO_QUESTIONS,
        "_gap(_where_clear(use.system, his, shift, now, known), shift, use.system, now)",
        "_gap(his, shift, use.system, now)",
    ),
    Mutation(
        "In einem gedrehten System nennt der Dialog die falsche Strecke",
        ZERO_QUESTIONS,
        "return _minus(_zero_with(shift, system, now), _zero_with(expected, system, now))",
        "return _minus(shift, expected)",
    ),
    Mutation(
        "Dass G92.1 hilft, sagt der Dialog bei einer ausgesetzten Verschiebung nicht",
        ZERO_QUESTIONS,
        'Soll sie nicht gelten, in MDI G92.1 eingeben und neu prüfen."\n    )\n\n\ndef _moved',
        '"\n    )\n\n\ndef _moved',
    ),
)

CORRECTIONS: tuple[Mutation, ...] = (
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
        return _first_red_test_in(own, copy) or _first_red_test_in(others, copy)


def _first_red_test_in(files: Sequence[Path], copy: Path) -> str | None:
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
    return first_red_test(result.returncode, result.stdout)


def _tests_in_order(directory: Path, mutation: Mutation | None) -> tuple[list[Path], list[Path]]:
    """Nenne die Testdateien für die geänderte Datei und danach alle übrigen.

    Meist genügen die eigenen, dann laden die übrigen gar nicht erst. Von denen kommen die
    wartenden zuletzt. Am Ergebnis ändert die Reihenfolge nichts.
    """
    if mutation is not None and mutation.path == mutation.file:
        names = SCRIPT_TESTS.get(mutation.file, ANY_SCRIPT_TESTS)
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
