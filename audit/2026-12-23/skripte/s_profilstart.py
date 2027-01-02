"""VB-20: Wirken eine geänderte Profildatei oder ein anderes --profile nach dem ersten Start?"""
from server import *
import pathlib
T = open("profiles/sim.toml").read(); d = pathlib.Path(os.path.expanduser("~/p")); d.mkdir(exist_ok=True)
def start(datei, x):
    (d / datei).write_text(T.replace("travel_max_mm = 400.0", f"travel_max_mm = {x}")); s = Server(profile=str(d / datei)); g = halget("ini.x.max_limit"); a = [p["name"] for p in json.loads(http("GET", "/api/v1/profiles")[1])["profiles"] if p["active"]]; s.stop(); aus = s.proc.stdout.read().decode(); print(f"Start mit --profile {datei} (X-Grenze {x}): LinuxCNC-Grenze {g}, aktives Profil {a}, Hinweis in der Ausgabe: {'profil' in aus.lower()}", flush=True)
start("sim.toml", 400.0); start("sim.toml", 360.0); start("uhpc.toml", 380.0)
