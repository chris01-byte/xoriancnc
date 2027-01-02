"""Programm über die Verfahrgrenze: Was sieht der Bediener? Dazu Zahlen in Exponentialschreibweise (G10 L2)."""
from labor import *
async def main():
    async with Labor({"g.ngc": "G21 G90\nG1 X10 F1200\nG1 X500 F1200\nM2\n"}) as l:
        await l.ready()
        l.log("--- apply_probe_wcs mit 1.4210854715202e-14 (Rundungsrest einer Messung)")
        l.runtime.apply_probe_wcs("g54", {"x": 1.4210854715202e-14, "y": 12.5}); await asyncio.sleep(0.5); l.drain(); l.log("G54 X/Y jetzt:", l.stat.g5x_offset[:2], "Soll (0, 12.5)")
        l.runtime.apply_probe_wcs("g54", {"x": 0.0, "y": 12.5}); await asyncio.sleep(0.5); l.drain(); l.log("Gegenprobe mit 0.0:", l.stat.g5x_offset[:2])
        l.runtime.apply_probe_wcs("g54", {"x": 0.0, "y": 0.0}); await asyncio.sleep(0.5)
        await l.send("program.load", quiet=True, name="g.ngc"); await asyncio.sleep(0.3)
        await l.send("program.start", dry_run=False); await asyncio.sleep(2.5); l.show("Grenze"); l.drain()
run(main())
