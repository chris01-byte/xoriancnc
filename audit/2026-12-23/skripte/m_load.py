"""Lädt das erzeugte Mesa-HAL schrittweise in LinuxCNC und zeigt die jeweils erste Fehlermeldung."""
import re, subprocess, sys, tempfile, time
from pathlib import Path
import testkorrektur, core.simulator as sim
from config.profile import load_profile
var = sys.argv[1]
d = Path(tempfile.mkdtemp()); g = sim.generate_mesa_configuration(load_profile(Path("service/tests/fixtures/mesa-7i95.toml")), d)
t = g.hal_path.read_text(); ini = g.ini_path.read_text()
if var == "original": pass
if var in ("ohne_hm2", "mit_motmod"): t = "".join(l for l in t.splitlines(True) if "hm2_" not in l)
if var == "mit_motmod": t = "loadrt trivkins coordinates=XYZ\nloadrt motmod servo_period_nsec=1000000 num_joints=3\n" + t
g.hal_path.write_text(t)
r = subprocess.Popen(["linuxcnc", "-r", str(g.ini_path)], cwd=d, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL)
try: out = r.communicate(timeout=12)[0]
except subprocess.TimeoutExpired:
    print(var, ": LinuxCNC läuft (HAL geladen)"); r.terminate(); out = r.communicate(timeout=20)[0]
dbg = "\n".join(p.read_text(errors="replace") for p in Path.home().glob("linuxcnc_*.txt"))
for l in (out + "\n" + dbg).splitlines():
    if re.search(r"error|not found|failed|does not exist|Can't", l, re.I) and "tool mmap" not in l: print(var, ":", l.strip()[:200])
