"""P1: erzeugte INI Abschnitt für Abschnitt gegen die LinuxCNC-Beispiele."""
import glob, re, sys, tempfile
from pathlib import Path
import core.simulator as sim
from config.profile import load_profile
def lies(t):
    d, s = {}, None
    for z in t.splitlines():
        z = z.strip()
        if m := re.match(r"\[(\w+)\]", z): s = m[1]; d.setdefault(s, set())
        elif s and (m := re.match(r"(\w+)\s*=", z)): d[s].add(m[1])
    return d
g = lies(sim._render_ini(load_profile(Path("profiles/sim.toml")))); alle = [lies(Path(p).read_text(errors="replace")) for p in glob.glob("/usr/share/doc/linuxcnc/examples/sample-configs/sim/axis/*.ini")]
print(len(alle), "Beispielkonfigurationen aus sim/axis")
for s in sorted({k for a in alle for k in a}):
    n = sum(s in a for a in alle); zahl = {}
    for a in alle:
        for k in a.get(s, ()): zahl[k] = zahl.get(k, 0) + 1
    fehlt = sorted(k for k, v in zahl.items() if v >= 0.7 * n and k not in g.get(s, set()))
    if n >= 0.7 * len(alle) and (fehlt or s not in g): print(f"[{s}] fehlend, aber in mindestens 70 % der Beispiele:", fehlt if s in g else "ganzer Abschnitt")
