"""Gegenprüfung: Welches Teilkommando löst die weglaufende Achse aus? Reine LinuxCNC-Befehle, ohne Service-Logik."""
import sys, linuxcnc
from labor import *
var = sys.argv[1]
async def main():
    async with Labor() as l:
        c = linuxcnc.command(); await l.send("machine.enable", quiet=True); await asyncio.sleep(0.4)
        await l.send("axis.home", quiet=True, axis="all"); await asyncio.sleep(1.2); l.log("Referenzfahrt läuft, homing", [j["homing"] for j in l.stat.joint[:3]])
        if "mode" in var: c.mode(linuxcnc.MODE_MANUAL); c.wait_complete(0.5)
        if "teleop" in var: c.teleop_enable(0)
        if "home" in var: c.home(0)
        await asyncio.sleep(6); p = l.pos(); l.log(f"{var}: nach 6 s X{p['x']:.1f} Y{p['y']:.1f} homed {l.stat.homed[:3]} ->", "NORMAL" if abs(p["y"]) < 3 else "ACHSE Y LÄUFT WEG")
        if abs(p["y"]) >= 3:
            for k in ("jog.stop", "program.stop"):
                r = await l.send(k, **({"axis": "y"} if k == "jog.stop" else {})); await asyncio.sleep(0.6); a = l.pos()["y"]; await asyncio.sleep(0.6); b = l.pos()["y"]; l.log(f"   nach {k}: Y {a:.1f} -> {b:.1f}", "steht" if abs(a - b) < 0.01 else "läuft weiter")
run(main())
