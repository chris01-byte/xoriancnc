"""Was geht nach einem regulär beendeten Programm noch?"""
from labor import *
async def main():
    async with Labor({"p.ngc": "G21 G90\nG0 X5\nM2\n"}) as l:
        await l.ready()
        await l.send("program.load", quiet=True, name="p.ngc"); await asyncio.sleep(0.3)
        await l.send("program.start", dry_run=False); await asyncio.sleep(2); l.show("Programm beendet"); l.drain()
        async def alle():
            await l.send("mdi.execute", line="G0 X6"); await l.send("jog.increment", axis="x", direction="plus", distance_mm=1.0, velocity_mm_min=500.0)
            await l.send("jog.start", axis="x", direction="plus", velocity_mm_min=500.0); await l.send("wcs.zero_axis", axis="x"); await l.send("axis.home", axis="all")
            await l.send("probe.edge", axis="x", direction="plus", wcs="g54"); await l.send("program.start", dry_run=False)
        await alle()
        l.log("--- Versuch, aus AUTO herauszukommen")
        await l.send("program.stop"); await l.send("program.load", name="p.ngc"); await asyncio.sleep(0.3); await l.send("program.start", dry_run=False)
        await l.send("machine.disable"); await asyncio.sleep(0.5); await l.send("machine.enable"); await asyncio.sleep(0.8); l.show("nach Aus/Ein"); l.drain()
        await l.send("program.start", dry_run=False); await l.send("axis.home", axis="all"); await l.send("mdi.execute", line="G0 X6")
        l.show("Ende")
run(main())
