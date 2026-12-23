"""P9: Überlebt ein eben gesetzter Nullpunkt einen harten Abbruch? Mit und ohne erzwungenes Schreiben."""
from gegenstelle import *
var = lambda g: {int(a): float(b) for a, b in (z.split() for z in open(g.ordner / "xoriancnc.var"))} if (g.ordner / "xoriancnc.var").exists() else {}
def hart(): subprocess.run("pkill -9 -x milltask; pkill -9 -x linuxcncsvr; pkill -9 -x io; pkill -9 -f maschine.py; pkill -9 -f /usr/bin/linuxcnc; pkill -9 -x rtapi_app", shell=True); time.sleep(0.3)
g = Gegenstelle().start(); ordner = g.ordner; g.bereit_machen(z=-20)
g.mdi("G10 L20 P1 Z0"); g.log("G54-Z laut Datei direkt nach dem Setzen (und Rückkehr auf Manuell):", var(g).get(5223), "(wirklich -20)")
for i, z in enumerate(("G10 L20 P1 X0", "G10 L20 P2 Z0", "G10 L2 P9 X7 Y8 Z9")):
    t = time.monotonic(); g.sende("mdi", zeile=[z, "G4 P0"], zeige=False); g.warte(lambda s: s["taetigkeit"] != "bereit", 0.5); g.warte(lambda s: s["taetigkeit"] == "bereit"); v = var(g); g.log(f"{z} + G4 P0: {1000 * (time.monotonic() - t):.0f} ms, Datei: G54-Z {v.get(5223)}, G55-Z {v.get(5243)}, G59.3 {[v.get(5381 + k) for k in range(3)]}")
hart(); n = Gegenstelle(ordner=ordner).start(); n.warte(lambda s: True); v = var(n); n.log("nach kill -9 und Neustart, Datei: G54-Z", v.get(5223), "G55-Z", v.get(5243), "G59.3-Z", v.get(5383)); n.bereit_machen(); import linuxcnc; s = linuxcnc.stat(); s.poll(); n.log("LinuxCNC benutzt G54:", [round(x, 3) for x in s.g5x_offset[:3]]); n.stop()
