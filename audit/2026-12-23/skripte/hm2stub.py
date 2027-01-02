#!/usr/bin/python3
"""Attrappe einer Mesa-Karte: stellt die im erzeugten HAL verwendeten Pins bereit und bildet Achsen, Schalter und Taster nach."""
import hal, json, os, re, sys, time
halfile, cfgfile = sys.argv[1], sys.argv[2]
cfg = json.load(open(cfgfile))
c = hal.component("hm2_7i95.0"); seen = {}
for line in open(halfile):
    if line.startswith("#"): continue
    for name in re.findall(r"hm2_7i95\.0\.([\w.\-]+)", line):
        if name in seen or name in ("read", "write"): continue
        t = hal.HAL_FLOAT if re.search(r"position|\.value$|scale$", name) else hal.HAL_BIT
        if line.startswith("setp"): c.newparam(name, t, hal.HAL_RW)
        else: c.newpin(name, t, hal.HAL_OUT if re.search(r"\.(in|in_not|position-fb)$", name) else hal.HAL_IN)
        seen[name] = 1
c.ready()
pos = [0.0, 0.0, 0.0]; log = open("/tmp/stub.json", "w")
def setin(gpio, raw):
    if f"gpio.{gpio:03d}.in" in seen: c[f"gpio.{gpio:03d}.in"] = raw
    if f"gpio.{gpio:03d}.in_not" in seen: c[f"gpio.{gpio:03d}.in_not"] = not raw
mt = 0
while True:
    try:
        if os.path.getmtime(cfgfile) != mt: mt = os.path.getmtime(cfgfile); cfg = json.load(open(cfgfile))
    except Exception: pass
    for i in range(3):
        if c[f"stepgen.{i:02d}.enable"]: pos[i] = c[f"stepgen.{i:02d}.position-cmd"]
        c[f"stepgen.{i:02d}.position-fb"] = pos[i]
        phys = pos[i] + cfg["start"][i]                      # tatsächliche Lage der Achse
        for k in ("min", "max", "home"):
            s = cfg["switch"][i][k]                          # [gpio, Position, Richtung, Verdrahtung]
            on = phys <= s[1] if s[2] < 0 else phys >= s[1]
            raw = {"schliesser": on, "oeffner": not on, "gerissen": False}[s[3]]
            setin(s[0], raw)
    setin(20, cfg.get("estop_raw", False))
    p = cfg.get("probe")
    if p: setin(p[0], (pos[p[1]] >= p[2]) if p[3] > 0 else (pos[p[1]] <= p[2]))
    time.sleep(0.0007)
