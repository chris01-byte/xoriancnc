"""M0, Fortsetzen während der Fahrt, Einzelsatz."""
from labor import *
B = "G21 G90\nG1 X20 F1200\nM0\nG1 X40 F1200\nG1 X60\nG1 X80\nM2\n"
async def main():
    async with Labor({"b.ngc": B}) as l:
        await l.ready()
        await l.send("program.load", quiet=True, name="b.ngc"); await asyncio.sleep(0.3)
        await l.send("program.start", dry_run=False); await asyncio.sleep(0.5); l.show("fährt")
        await l.send("program.resume"); await asyncio.sleep(0.3); l.show("nach Fortsetzen in der Fahrt"); l.drain()
        await asyncio.sleep(2); l.show("bei M0"); l.drain()
        await l.send("program.resume"); await asyncio.sleep(0.6); l.show("weiter"); await l.send("program.pause"); await l.wait_still(); l.show("Ende"); l.drain()
run(main())
