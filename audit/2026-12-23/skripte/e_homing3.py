"""Weglaufende Achse nach zweitem Referenzkommando: Varianten, Wegende, Wirkung von Stopp/Ausschalten."""
import sys
from labor import *
second, delay, halt = sys.argv[1], float(sys.argv[2]), sys.argv[3]
async def main():
    async with Labor() as l:
        await l.send("machine.enable", quiet=True); await asyncio.sleep(0.4)
        await l.send("axis.home", axis="all"); await asyncio.sleep(delay)
        s = l.show("während"); l.log("homed", s["homed"], "homing", [j["homing"] for j in l.stat.joint[:3]])
        await l.send("axis.home", axis=second)
        t = time.monotonic(); peak = {a: 0.0 for a in "xyz"}; nxt = 0
        while time.monotonic() - t < (38 if halt == "nichts" else 6):
            await asyncio.sleep(0.1); p = l.pos()
            for a in "xyz": peak[a] = max(peak[a], abs(p[a]))
            if time.monotonic() - t > nxt:
                nxt += 6; l.log(f"X{p['x']:.1f} Y{p['y']:.1f} Z{p['z']:.1f} homed", list(l.service.snapshot()["homed"].values()), "homing", [j["homing"] for j in l.stat.joint[:3]], "vel", [round(j["velocity"], 1) for j in l.stat.joint[:3]])
        l.log("größter Betrag je Achse:", {a: round(v, 1) for a, v in peak.items()}); l.drain()
        if halt != "nichts":
            before = l.pos(); await l.send(halt); await asyncio.sleep(1.0); a = l.pos(); await asyncio.sleep(1.0); b = l.pos()
            l.log(f"nach {halt}: Y {before['y']:.1f} -> {a['y']:.1f} -> {b['y']:.1f}", "steht" if abs(a['y'] - b['y']) < 0.01 else "FÄHRT WEITER"); l.show("Ende"); l.drain()
run(main())
