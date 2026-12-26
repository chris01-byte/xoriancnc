"""P2: Was nimmt der Service während eines Dauer-Jogs an? Danach MDI direkt hinter jog.stop."""
from labor import *
async def main():
    async with Labor({"p.ngc": "G21 G90\nG0 X5\nM2\n"}) as l:
        await l.ready(); await l.send("program.load", quiet=True, name="p.ngc")
        await l.send("jog.start", axis="x", direction="plus", velocity_mm_min=600.0); await asyncio.sleep(0.3)
        for client in ("pruefung", "anderer"):
            l.log("--- Absender:", client)
            await l.send("program.start", client=client, dry_run=False); await l.send("mdi.execute", client=client, line="G53 G0 X0"); await l.send("axis.home", client=client, axis="all")
            await l.send("jog.increment", client=client, axis="y", direction="plus", distance_mm=1.0, velocity_mm_min=300.0); await l.send("wcs.zero_axis", client=client, axis="x")
            await l.send("jog.start", quiet=True, axis="x", direction="plus", velocity_mm_min=600.0)
        await l.send("jog.stop", client="anderer", axis="x"); await asyncio.sleep(0.3); a = l.pos()["x"]; await asyncio.sleep(0.3); l.log("nach jog.stop durch den anderen Bediener:", "steht" if abs(l.pos()["x"] - a) < 1e-4 else "FÄHRT", round(a, 2)); l.drain()
run(main())
