"""P9/P7: Welche unsinnigen Profil- und Kommandowerte werden angenommen?"""
import asyncio, re, sys, tempfile
sys.path.insert(0, "service")
from pathlib import Path
from config.profile import load_profile, ProfileValidationError
from api.schemas import ApiSchemaValidator, SchemaValidationError
SIM = Path("profiles/sim.toml").read_text(); MESA = Path("service/tests/fixtures/mesa-7i95.toml").read_text(); d = Path(tempfile.mkdtemp())
def pruefe(titel, text, n=[0]):
    n[0] += 1; p = d / f"p{n[0]}.toml"; p.write_text(text)
    try: load_profile(p); print("angenommen ", titel)
    except ProfileValidationError as e: print("abgelehnt  ", titel, "|", str(e).splitlines()[-1][:110])
z = SIM.index("[axes.z.homing]")
pruefe("Z referenziert nach unten (Werkzeug auf den Tisch)", SIM[:z] + SIM[z:].replace('direction = "plus"', 'direction = "minus"', 1))
pruefe("Z referenziert zuletzt statt zuerst", SIM[:z] + SIM[z:].replace("sequence = 0", "sequence = 9", 1))
pruefe("Achse X mit 1e9 mm/min und 1e9 mm/s²", SIM.replace("max_velocity_mm_min = 3000.0\nmax_accel_mm_s2 = 300.0", "max_velocity_mm_min = 1e9\nmax_accel_mm_s2 = 1e9", 1))
pruefe("Probelauf-Anhebung 5000 mm bei 120 mm Z-Weg", SIM.replace("dry_run_z_lift_mm = 10.0", "dry_run_z_lift_mm = 5000.0"))
pruefe("Antastvorschub 100000 mm/min", SIM.replace("fast_feed_mm_min = 120.0", "fast_feed_mm_min = 100000.0"))
pruefe("vertauschte Verfahrgrenzen", SIM.replace("travel_min_mm = 0.0\ntravel_max_mm = 400.0", "travel_min_mm = 400.0\ntravel_max_mm = 0.0"))
pruefe("position_scale = 0", MESA.replace("position_scale = 320.0", "position_scale = 0.0", 1))
pruefe("position_scale = 0.0001", MESA.replace("position_scale = 320.0", "position_scale = 0.0001", 1))
pruefe("Stepgen-Kanal 31 (7i95 hat 6)", MESA.replace("channel = 0\n", "channel = 31\n", 1))
pruefe("GPIO 200 (7i95 hat deutlich weniger)", MESA.replace("gpio = 10\n", "gpio = 200\n", 1))
pruefe("Mesa: Endschalter vorhanden, aber kein Referenzschalter für X", MESA.replace("[axes.x.limits.home]\ngpio = 12\ninvert = false\n", ""))
from core.simulator import _mesa_warnings
p = d / "w.toml"; p.write_text(MESA.replace("[axes.x.limits.home]\ngpio = 12\ninvert = false\n", "")); print("   Warnungen dazu:", _mesa_warnings(load_profile(p)))
pruefe("Umrichter-Zieladresse 8.8.8.8 als Mesa-IP", MESA.replace("192.168.1.121", "8.8.8.8"))
v = ApiSchemaValidator()
def k(action, **p):
    try: v.validate_command_request({"v": 1, "type": "command", "id": "x", "action": action, "params": p}); return "angenommen"
    except SchemaValidationError: return "abgelehnt"
print("Schema:", {"MDI mit Zeilenumbruch": k("mdi.execute", line="G0 X1\nG0 X2"), "MDI nur Leerzeichen": k("mdi.execute", line="   "), "Jog 1e-300 mm/min": k("jog.start", axis="x", direction="plus", velocity_mm_min=1e-300), "Schritt 1e12 mm": k("jog.increment", axis="x", direction="plus", distance_mm=1e12, velocity_mm_min=1), "override 250": k("override.set", target="feed", value=250), "Boolescher Wert als Zahl": k("override.set", target="feed", value=True), "unbekanntes Feld": k("machine.enable", x=1)})
import json
g = json.load(open("docs/api/common.schema.json"))["$defs"]["rejection_reason"]["enum"]; de = Path("ui/src/i18n/de.ts").read_text(); ts = Path("ui/src/api/protocol.ts").read_text(); cr = de[de.index("commandReasons"):de.index("localErrors")]
print("Ablehnungsgründe ohne deutschen Text:", [r for r in g if r + ":" not in cr], "| nicht in protocol.ts:", [r for r in g if f"'{r}'" not in ts])
ev = json.load(open("docs/api/event.schema.json"))["properties"]["name"]["enum"]; print("Ereignisse nicht in protocol.ts:", [r for r in ev if f"'{r}'" not in ts])
from tests.fakes import FakeMachineControl, machine_state
from core.commands import MachineCommandService
p = d / "langsam.toml"; p.write_text(re.sub(r"max_velocity_mm_min = \d+\.0", "max_velocity_mm_min = 100.0", SIM).replace("velocity_mm_min = 600.0", "velocity_mm_min = 10.0").replace("velocity_mm_min = 400.0", "velocity_mm_min = 10.0"))
s = MachineCommandService(FakeMachineControl(machine_state()), load_profile(p))
for a, q in (("jog.start", {}), ("jog.increment", {"distance_mm": 0.1})): print(f"Vorsichtiges Profil (100 mm/min wie UHPC-Vorlage), {a} mit dem festen UI-Wert 500 mm/min:", asyncio.run(s.execute({"v": 1, "type": "command", "id": "x", "action": a, "params": {"axis": "x", "direction": "plus", "velocity_mm_min": 500, **q}}, "A")).get("reason"))
