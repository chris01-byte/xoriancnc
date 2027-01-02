"""Frage aus P2: Löst vorgewähltes T2 eine falsche Wechselaufforderung aus? Heute und nach bloßer Berichtigung des Feldnamens. Dazu MDI direkt nach jog.stop."""
import sys
from labor import *
import core.simulator as sim
if sys.argv[1] == "berichtigt":
    a = sim._attribute; sim._attribute = lambda v, n, d=None: a(v, "pocket_prepped" if n == "tool_prepped" else n, d)
PROG = "G21 G90 F1200\nT1 M6\nG1 X10\nT2\nG1 X60\nG1 X10\nG1 X60\nM2\n"
async def main():
    async with Labor({"t.ngc": PROG}, tools=[tool(1, 20.0), tool(2, 30.0)]) as l:
        await l.ready(); await l.send("jog.start", quiet=True, axis="x", direction="plus", velocity_mm_min=2000.0); await asyncio.sleep(0.8); await l.send("jog.stop", axis="x"); await l.send("mdi.execute", line="G53 G0 X0"); await l.wait_still(); l.log("X nach MDI direkt hinter jog.stop:", round(l.pos()["x"], 2), "(Soll 0)"); l.drain(); await l.send("mdi.execute", quiet=True, line="G53 G0 X0"); await l.wait_still()
        await l.send("program.load", quiet=True, name="t.ngc"); await asyncio.sleep(0.3); await l.send("program.start", dry_run=False); seen = None
        for _ in range(90):
            await asyncio.sleep(0.1); ev = [e["message"] for e in l.service.drain_events()]; l.service.drain_error_messages(); s = l.service.snapshot(); k = (s["program"]["state"], tuple(ev))
            if k != seen and (ev or seen is None or k[0] != seen[0]): l.log("Anzeige", s["program"]["state"], f"X={l.pos()['x']:.1f} T{s['tool']['number']} im Einsatz", ev)
            seen = k
run(main())
