"""Restprüfungen: MDI mit Zeilenumbruch, lange Rechenschleife beim MDI/Stopp, Referenzreihenfolge mit Lücken, zwei Bediener."""
import sys
from labor import *
async def main():
    async with Labor({"w.ngc": "G21 G90\nG1 X5 F600\n#1=0\no100 while [#1 LT 3000000]\n#1=[#1+1]\no100 endwhile\nG1 X9\nM2\n"}) as l:
        await l.ready()
        await l.send("mdi.execute", line="G53 G0 X5\nG53 G0 X9"); await l.wait_still(); l.log("X nach MDI mit Zeilenumbruch:", round(l.pos()["x"], 2)); l.drain()
        l.log("--- zwei Bediener gleichzeitig"); await l.send("jog.start", client="A", axis="x", direction="plus", velocity_mm_min=600.0); r = await l.send("jog.start", client="B", axis="y", direction="plus", velocity_mm_min=600.0); await l.send("jog.start", client="B", axis="x", direction="minus", velocity_mm_min=600.0); await l.send("jog.stop", client="B", axis="x"); await l.service.client_disconnected("B"); await l.wait_still(); l.show("nach Ende"); l.drain()
        l.log("--- Stopp während einer langen Rechenschleife im Programm"); await l.send("program.load", quiet=True, name="w.ngc"); await asyncio.sleep(0.3); await l.send("program.start", dry_run=False); await asyncio.sleep(2.0); l.show("rechnet"); t = time.monotonic(); await l.send("program.stop"); l.log(f"Stopp-Kommando blockierte {time.monotonic()-t:.1f} s"); await asyncio.sleep(1); l.show("danach"); l.drain()
run(main())
