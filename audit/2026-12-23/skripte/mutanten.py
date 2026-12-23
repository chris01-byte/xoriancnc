"""P13: gezielte Fehler in Kopien des Codes; welche bemerkt die Testsuite (ohne LinuxCNC)?"""
import concurrent.futures as cf, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
R = Path("/home/pruefer/xoriancnc")
C, S, P, Z, W, A, F = ("core/commands.py", "core/simulator.py", "core/probe.py", "core/state_machine.py", "api/status_stream.py", "api/access.py", "config/profile.py")
M = [
 ("Ausschalten sendet kein disable", C, "            self._control.disable()\n", "            pass\n", 1),
 ("Totmann-Zeitablauf stoppt nicht", C, "        await self._stop_axes((axis,), cancel_timeout=False, suppress_errors=True)\n", "        pass\n", 1),
 ("Verbindungsverlust stoppt Jog nicht", C, "        await self._stop_axes(owned_axes, suppress_errors=True)\n", "        pass\n", 1),
 ("Ausschalten bricht Programm nicht ab", C, "            # SAFETY: Abort a program explicitly before removing machine enable.\n            self._control.program_stop()\n", "", 1),
 ("Jog: Geschwindigkeitsgrenze entfällt", C, "    if velocity_mm_min > axis_profile.max_velocity_mm_min:\n", "    if False:\n", 1),
 ("Schritt-Jog: Verfahrgrenze entfällt", C, "    if not axis_profile.travel_min_mm <= target <= axis_profile.travel_max_mm:\n", "    if False:\n", 1),
 ("Dauer-Jog: Endlage nicht geprüft", C, '    if direction == "plus" and position >= axis_profile.travel_max_mm:\n', "    if False:\n", 1),
 ("Werkzeugwechsel: beliebige Ereignis-ID quittiert", C, "if pending is None or pending.event_id != event_id:", "if pending is None:", 1),
 ("Beenden des Dienstes bricht Programm nicht ab", C, "            self._control.program_stop()\n        self._program_run = None\n        self._pending_tool_change = None\n        await self._abort_probe", "            pass\n        self._program_run = None\n        self._pending_tool_change = None\n        await self._abort_probe", 1),
 ("Während Antasten sind andere Kommandos erlaubt", C, "        if self._active_probe is not None and action not in {", "        if False and action not in {", 1),
 ("Fremder Client übernimmt laufenden Jog", C, "            if active_jog is not None and active_jog.owner != client_id:\n", "            if False:\n", 1),
 ("Laufende Programmdatei darf ersetzt werden", C, '        if state.program_state in {"running", "paused", "tool_change"} or state.busy:\n', "        if False:\n", 1),
 ("Antasten startet trotz aktivem Taster (Kommando)", C, "            if control.probe_signal_active():\n", "            if False:\n", 1),
 ("program.stop bricht Antasten nicht ab", C, "            self._acknowledged_tool_change_number = None\n            await self._abort_probe(suppress_errors=True)\n", "            self._acknowledged_tool_change_number = None\n", 1),
 ("Stopp sendet kein abort an LinuxCNC", S, '        _call_command(command, "abort")\n', "        pass\n", 1),
 ("Probelauf: Spindelsperre bleibt offen", S, "        self._set_dry_run_spindle_gate(enabled=not dry_run)\n", "        self._set_dry_run_spindle_gate(enabled=True)\n", 1),
 ("Probelauf: Sperre nach Anhebung nicht geschlossen", S, "            self._set_dry_run_spindle_gate(enabled=False)\n", "", 1),
 ("Abheben fährt INS Werkstück", S, '        signed_distance = -distance_mm if direction == "plus" else distance_mm\n        # SAFETY: Retract', '        signed_distance = distance_mm if direction == "plus" else -distance_mm\n        # SAFETY: Retract', 1),
 ("Suchfahrt in Gegenrichtung", S, '        signed_distance = distance_mm if direction == "plus" else -distance_mm\n        # SAFETY: Direction', '        signed_distance = -distance_mm if direction == "plus" else distance_mm\n        # SAFETY: Direction', 1),
 ("Referenzfahrt in Gegenrichtung", S, 'return -velocity if axis.homing.direction == "minus" else velocity', 'return velocity if axis.homing.direction == "minus" else -velocity', 1),
 ("Endschalter min/max vertauscht verdrahtet", S, '{"min": "neg-lim-sw-in", "max": "pos-lim-sw-in"', '{"min": "pos-lim-sw-in", "max": "neg-lim-sw-in"', 1),
 ("Eingangspolarität umgekehrt (auch Not-Aus)", S, 'suffix = "in-not" if signal_value.invert else "in"', 'suffix = "in" if signal_value.invert else "in-not"', 1),
 ("Softwaregrenzen der Gelenke weit offen", S, '                "OUTPUT_SCALE = 1",\n                f"MIN_LIMIT = {_number_text(axis.travel_min_mm)}",\n                f"MAX_LIMIT = {_number_text(axis.travel_max_mm)}",', '                "OUTPUT_SCALE = 1",\n                "MIN_LIMIT = -99999",\n                "MAX_LIMIT = 99999",', 1),
 ("Jog 60-mal zu schnell", S, "    velocity_mm_s = velocity_mm_min / 60.0\n", "    velocity_mm_s = velocity_mm_min\n", 1),
 ("Adapter: Ausschalten sendet kein STATE_OFF", S, '        _call_command(command, "state", _linuxcnc_constant(interface, "STATE_OFF"))\n', "", 1),
 ("busy meldet immer Leerlauf", S, "    return interpreter_state in busy_states\n", "    return False\n", 1),
 ("Not-Aus-Zustand wird als 'aus' angezeigt", S, '        return "estop"\n', '        return "off"\n', 1),
 ("M6-Wartezustand nie erkannt", S, "        if not waiting or requested_tool <= 0:\n", "        if True:\n", 1),
 ("Kante: Tastradius mit falschem Vorzeichen", P, "            surface = contact_position + _direction_sign(direction) * radius\n", "            surface = contact_position - _direction_sign(direction) * radius\n", 1),
 ("Ecke: Y-Radius mit falschem Vorzeichen", P, '"y": y_contact + _direction_sign(y_direction) * radius', '"y": y_contact - _direction_sign(y_direction) * radius', 2),
 ("Abbruch des Antastens hebt nicht ab", P, "        control.probe_retract(*retract, profile.retract_distance_mm)\n", "        pass\n", 1),
 ("Endschalter im Antastzyklus ignoriert", P, "    if control.probe_limit_active():\n", "    if False:\n", 4),
 ("Feinantasten entfällt (schneller Wert zählt)", P, "    return fine\n", "    return fast\n", 1),
 ("jog.start ohne Referenz erlaubt", Z, '    "jog.start": CommandRule(\n        requires_enabled=True,\n        requires_homed=True,', '    "jog.start": CommandRule(\n        requires_enabled=True,\n        requires_homed=False,', 1),
 ("probe.corner ohne Referenz erlaubt", Z, '    "probe.corner": CommandRule(\n        requires_enabled=True,\n        requires_homed=True,', '    "probe.corner": CommandRule(\n        requires_enabled=True,\n        requires_homed=False,', 1),
 ("probe.apply bei laufender Bewegung erlaubt", Z, '    "probe.apply": CommandRule(\n        requires_enabled=True,\n        requires_homed=True,\n        allowed_modes=frozenset({"manual", "mdi"}),\n        requires_idle=True,', '    "probe.apply": CommandRule(\n        requires_enabled=True,\n        requires_homed=True,\n        allowed_modes=frozenset({"manual", "mdi"}),\n        requires_idle=False,', 1),
 ("program.resume im Not-Aus/aus erlaubt", Z, '    "program.resume": CommandRule(\n        requires_enabled=True,', '    "program.resume": CommandRule(\n        requires_enabled=False,', 1),
 ("Beobachter darf bedienen", W, '                if session.role != "operator":\n', "                if False:\n", 1),
 ("Verbindungsende wird dem Kern nicht gemeldet", W, "                await self._command_handler.client_disconnected(session.identifier)\n", "                pass\n", 1),
 ("PIN-Bremse entfällt", A, "        await self._sleeper(min(0.25 * (2 ** (attempts - 1)), 4.0))\n", "", 1),
 ("Verfahrweg min >= max wird akzeptiert", F, "        if axis.travel_min_mm >= axis.travel_max_mm:\n", "        if False:\n", 1),
 ("doppelte Pinbelegung wird akzeptiert", F, "    existing = assignments.setdefault(gpio, path)\n    if existing != path:\n", "    existing = assignments.setdefault(gpio, path)\n    if False:\n", 1),
 # richtige Korrekturen, die an Tests scheitern
 ("KORREKTUR: Werkzeuglänge mit richtigem Vorzeichen", P, "    return reference_height_mm - contact_z_mm\n", "    return contact_z_mm - reference_height_mm\n", 1),
 ("KORREKTUR: Anhebung als gültige G-Code-Zeile", S, 'self.mdi_execute(f"G91 G0 Z{_number_text(z_lift_mm)} G90 M5")', 'self.mdi_execute(f"M5"); self.mdi_execute(f"G91 G0 Z{_number_text(z_lift_mm)}"); self.mdi_execute("G90")', 1),
 ("KORREKTUR: hm2-Pinname in_not", S, 'suffix = "in-not" if', 'suffix = "in_not" if', 1),
]
def lauf(m):
    name, file, old, new, n = m; d = Path(tempfile.mkdtemp(prefix="mut")); shutil.copytree(R / "service", d / "service", ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "build", "*.egg-info")); shutil.copytree(R / "docs", d / "docs"); shutil.copytree(R / "profiles", d / "profiles"); shutil.copytree(R / "deploy", d / "deploy"); shutil.copytree(R / "ui/dist", d / "ui/dist")
    for f in ("README.md", "AGENTS.md", "LICENSE"): shutil.copy(R / f, d / f)
    p = d / "service/src" / file; t = p.read_text()
    if t.count(old) != n: return name, "NICHT ANWENDBAR", str(t.count(old))
    p.write_text(t.replace(old, new)); r = subprocess.run([str(R / ".venv/bin/python"), "-W", "ignore", "-m", "pytest", "-q", "-x", "-m", "not linuxcnc", "-p", "no:cacheprovider"], cwd=d / "service", capture_output=True, text=True, timeout=120, env={**os.environ, "PYTHONPATH": str(d / "service/src")})
    f = re.findall(r"FAILED (\S+?)(?:\[| |$)", r.stdout); shutil.rmtree(d); return name, "bemerkt" if r.returncode else "NICHT BEMERKT", (f[0].split("::")[-1] if f else "")
with cf.ThreadPoolExecutor(4) as ex:
    res = list(ex.map(lauf, M))
echt = [r for r in res if not r[0].startswith("KORREKTUR")]
for r in res: print(f"{r[1]:14s} {r[0]}" + (f"  [{r[2]}]" if r[2] else ""))
print(f"\nBemerkt: {sum(r[1]=='bemerkt' for r in echt)} von {len(echt)}")
