"""Schrittgenerator mit den Vorgabewerten von hostmot2 2.9.4 nachgebildet (maxaccel 1.0, steplen/stepspace 0x3FFF Takte bei 100 MHz)."""
import sys
from mesalabor import *
SRC = open("/home/pruefer/pruefung/hm2stub.py").read()
SRC = SRC.replace('if c[f"stepgen.{i:02d}.enable"]: pos[i] = c[f"stepgen.{i:02d}.position-cmd"]', 'if c[f"stepgen.{i:02d}.enable"]: folge(i, c[f"stepgen.{i:02d}.position-cmd"])')
SRC = SRC.replace("mt = 0\n", '''mt = 0
VMAX = [1e9 / (2 * 16383 * 10) / s for s in (320.0, 320.0, 640.0)]; vel = [0.0] * 3; tl = [time.monotonic()] * 3; A = float(os.environ.get("MAXACCEL", "1.0"))
def folge(i, cmd):
    n = time.monotonic(); dt = min(0.01, n - tl[i]); tl[i] = n; e = cmd - pos[i]
    want = max(-VMAX[i], min(VMAX[i], (abs(2 * A * abs(e)) ** 0.5) * (1 if e > 0 else -1)))
    vel[i] += max(-A * dt, min(A * dt, want - vel[i])); pos[i] += vel[i] * dt
''')
open("/tmp/hm2stub_dyn.py", "w").write(SRC); os.chmod("/tmp/hm2stub_dyn.py", 0o755)
_r = sim._render_mesa_hal
sim._render_mesa_hal = lambda p, w: _r(p, w).replace("/home/pruefer/pruefung/hm2stub.py", "/tmp/hm2stub_dyn.py")
setcfg(start=[1, 1, -1], switch=sw(), estop_raw=False, probe=None)
async def main():
    async with Mesa(probe=False) as l:
        l.log(f"rechnerisch höchste Geschwindigkeit X/Y mit Vorgabepulsen: {1e9/(2*16383*10)/320*60:.0f} mm/min (Profil: 3000)")
        await l.send("machine.enable"); await asyncio.sleep(0.5); await l.send("axis.home", axis="all")
        for _ in range(8):
            await asyncio.sleep(0.5); s = l.service.snapshot(); m = l.drain()
            if m or s["machine_state"] != "on": l.show("Ergebnis"); break
run(main())
