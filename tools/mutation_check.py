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
# Prüfen nur Werkzeuge, nicht den Service, und kosten je Durchlauf mehrere Sekunden.
UNRELATED = ("tests/test_integration_guard.py", "tests/test_mutation_check.py")
TEST_TIMEOUT_SECONDS = 120

COMMANDS = "core/commands.py"
SIMULATOR = "core/simulator.py"
CONFIGURATION = "core/configuration.py"
PROBE = "core/probe.py"
STATE_MACHINE = "core/state_machine.py"
STATUS_STREAM = "api/status_stream.py"
ACCESS = "api/access.py"
PROFILE = "config/profile.py"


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
        "Ausschalten bricht Programm nicht ab",
        COMMANDS,
        (
            "            # SAFETY: Abort a program explicitly before removing machine enable.\n"
            "            self._control.program_stop()\n"
        ),
        "",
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
        "        if self._active_probe is not None and action not in {",
        "        if False and action not in {",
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
        "Adapter: Ausschalten sendet kein STATE_OFF",
        SIMULATOR,
        '        _call_command(command, "state", _linuxcnc_constant(interface, "STATE_OFF"))\n',
        "",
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
        result = subprocess.run(
            [sys.executable, "-m", "pytest", *options, *(f"--ignore={name}" for name in UNRELATED)],
            cwd=copy / "service",
            capture_output=True,
            text=True,
            timeout=TEST_TIMEOUT_SECONDS,
            check=False,
        )
    return first_red_test(result.returncode, result.stdout)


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
    with ThreadPoolExecutor(max_workers=arguments.jobs) as executor:
        fault_results = list(executor.map(lambda item: judge(item, correction=False), faults))
        fix_results = list(executor.map(lambda item: judge(item, correction=True), corrections))
    results = [*fault_results, *fix_results]
    for line, _ in results:
        print(line)
    noticed = sum(line.startswith("bemerkt") for line, _ in fault_results)
    print(f"\nBemerkt: {noticed} von {len(faults)} absichtlichen Fehlern")
    problems = [problem for _, problem in results if problem is not None]
    if problems:
        print("\nZu klären:\n- " + "\n- ".join(problems), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
