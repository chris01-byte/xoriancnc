"""Probelauf am Simulator: Kennzeichnung (VB-25), Spindel, Meldung bei langer Anhebung."""
from labor import *
C = "G21\nG90\nM3 S1000\nG0 X10 Y10 Z-10\nG1 Z-20 F300\nG1 X60 F600\nG0 Z-5\nM5\nM2\n"
async def main():
    async with Labor({"c.ngc": C}) as l:
        await l.ready()
        await l.send("program.load", quiet=True, name="c.ngc"); await asyncio.sleep(0.3)
        await l.send("program.start", dry_run=True); seen = None
        for _ in range(80):
            await asyncio.sleep(0.1); l.drain(); s = l.service.snapshot(); p = s["program"]
            k = (p["state"], p["dry_run"], s["spindle"]["direction"])
            if k != seen: seen = k; l.log("   Anzeige:", p["state"], "PROBELAUF" if p["dry_run"] else "keine Probelauf-Kennzeichnung", "| Spindel:", s["spindle"]["direction"], s["spindle"]["rpm_set"], "| spindle.0.on =", halcmd("getp", "spindle.0.on"), f"| Z={l.pos()['z']:.1f}")
run(main())
