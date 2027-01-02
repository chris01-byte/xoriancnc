"""Lässt den Mesa-Pfad des Service am echten LinuxCNC laufen; nur die hm2-Zeilen werden durch die Attrappe ersetzt."""
import json, re
from labor import *
import core.simulator as sim
CFG = "/tmp/stubcfg.json"
def sw(art_home="schliesser", art_lim="schliesser"):
    out = []
    for i, (lo, hi, homedir, g, inv) in enumerate([(0, 400, -1, 10, False), (0, 300, -1, 13, True), (-120, 0, 1, 16, False)]):
        f = lambda art: ("oeffner" if inv else art) if art == "schliesser" else art
        out.append({"min": [g, lo - 3, -1, f(art_lim)], "max": [g + 1, hi + 3, 1, f(art_lim)], "home": [g + 2, (lo - 1) if homedir < 0 else hi + 1, homedir, f(art_home) if i != 1 or art_home == "schliesser" else "gerissen"]})
    return out
def setcfg(**kw):
    try: d = json.load(open(CFG))
    except Exception: d = {"start": [50, 50, -50], "switch": sw(), "estop_raw": False}
    d.update(kw); json.dump(d, open(CFG + ".n", "w")); os.replace(CFG + ".n", CFG)
_orig = sim._render_mesa_hal
KORR = True
def _render(profile, warnings):
    t = _orig(profile, warnings)
    if not KORR: return t
    t = t.replace(".in-not", ".in_not")
    t = re.sub(r"loadrt hm2_eth.*\n", "loadrt trivkins coordinates=XYZ\nloadrt motmod servo_period_nsec=1000000 num_joints=3 num_spindles=1\nloadusr -Wn hm2_7i95.0 /home/pruefer/pruefung/hm2stub.py /tmp/gen.hal " + CFG + "\n", t)
    t = re.sub(r"addf hm2_7i95\.0\.(read|write).*\n", "", t)
    open("/tmp/gen.hal", "w").write(t)
    return t
sim._render_mesa_hal = _render
if sim._input_pin("p", sim.InputSignal(1, True)).endswith("in-not"):
    _ip = sim._input_pin
    sim._input_pin = lambda prefix, s: _ip(prefix, s).replace("in-not", "in_not")
def profil(probe=True):
    text = open("/home/pruefer/xoriancnc/service/tests/fixtures/mesa-7i95.toml").read()
    if probe:
        text += '\n[probe]\ntip_diameter_mm = 4.0\nfast_feed_mm_min = 300.0\nfine_feed_mm_min = 60.0\nmax_search_distance_mm = 30.0\nretract_distance_mm = 2.0\n[probe.input]\ngpio = 22\ninvert = false\n[probe.toolsetter]\nposition_machine_mm = { x = 350.0, y = 250.0, z = -80.0 }\nreference_height_mm = 100.0\n'
    p = "/tmp/mesa-audit.toml"; open(p, "w").write(text); return p
class Mesa(Labor):
    def __init__(self, probe=True, **kw): super().__init__(profile=profil(probe), **kw)
