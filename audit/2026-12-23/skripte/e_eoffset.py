"""Bewertung der Probelauf-Varianten am echten LinuxCNC: Nullpunktversatz gegen externen Z-Versatz (axis.z.eoffset). Anhebung 10 mm."""
import sys, linuxcnc
from labor import *
import core.simulator as sim
var = sys.argv[1]
r = sim._render_ini; sim._render_ini = lambda p, **o: r(p, **o).replace("[AXIS_Z]\n", "[AXIS_Z]\nOFFSET_AV_RATIO = 0.5\n")
T = {"einfach": "G0 Z-20\nG1 X20 F1500\nG1 Z-40\n", "G55": "G10 L2 P2 X0 Y0 Z0\nG55\nG0 Z-20\nG1 X20 F1500\nG1 Z-40\nG54\n", "G53": "G53 G0 Z-40\nG1 X20 F1500\n", "G28": "G28 Z-40\nG1 X20 F1500\nG0 Z-40\n", "G92": "G92 Z0\nG0 Z-20\nG1 X20 F1500\nG92.1\n", "G43": "T1 M6\nG43 H1\nG0 Z-60\nG1 X20 F1500\nG49\n"}
if len(sys.argv) > 2: T = {k: T[k] for k in sys.argv[2].split(",")}
async def main():
    async with Labor({k + ".ngc": "G21 G90\n" + v + "M2\n" for k, v in T.items()}, tools=[tool(1, 20.0)]) as l:
        await l.ready(z=-15); c = linuxcnc.command()
        async def lauf(name):
            await l.send("program.load", quiet=True, name=name + ".ngc"); await asyncio.sleep(0.3); tief = 0; c.mode(linuxcnc.MODE_AUTO); c.wait_complete(); c.auto(linuxcnc.AUTO_RUN, 0); t = time.monotonic(); await asyncio.sleep(0.3)
            while time.monotonic() - t < 12:
                await asyncio.sleep(0.02); tief = min(tief, float(l.stat.joint_actual_position[2]))
                if l.stat.interp_state == 1 and l.stat.inpos and time.monotonic() - t > 1: break
            c.mode(linuxcnc.MODE_MDI); c.wait_complete(); c.mdi("G54 G49 G90"); c.wait_complete(3); return round(tief, 1)
        for name in T:
            ohne = None
            for art in ("ohne", "mit"):
                if art == "mit" and var == "nullpunkt": c.mdi("G10 L2 P1 Z10"); c.wait_complete(3)
                if art == "mit" and var == "eoffset":
                    # Reihenfolge zählt: erst freigeben, dann zählen; sonst gilt der Zählerstand als Nullpunkt und der Versatz kommt beim Zurücksetzen NACH UNTEN
                    halcmd("setp", "axis.z.eoffset-counts", "0"); halcmd("setp", "axis.z.eoffset-scale", "0.001"); halcmd("setp", "axis.z.eoffset-enable", "1"); await asyncio.sleep(0.2); halcmd("setp", "axis.z.eoffset-counts", "10000"); await asyncio.sleep(1.0); ist = float(halcmd("getp", "axis.z.eoffset")); assert abs(ist - 10) < 0.01, ist
                z = await lauf(name)
                if art == "ohne": ohne = z
                c.mdi("G10 L2 P1 Z0"); c.wait_complete(3); halcmd("setp", "axis.z.eoffset-counts", "0"); await asyncio.sleep(0.8); halcmd("setp", "axis.z.eoffset-enable", "0"); c.mdi("G53 G0 X0 Z-15"); c.wait_complete(6)
            l.log(f"{var:9s} {name:8s}: tiefster Punkt ohne {ohne}, mit Anhebung {z} ->", "angehoben" if abs(z - ohne - 10) < 0.2 else f"NICHT angehoben (nur {z-ohne:+.1f} statt +10)")
        l.drain()
run(main())
