"""Einzelsatz, Fortschritt und Restzeit bei Schleifen."""
from labor import *
from core.preview import PreviewService
from api.schemas import ApiSchemaValidator
L = "G21 G90 F1500\nG0 X0 Y0\no101 repeat [12]\nG91\nG1 X10\nG1 Y3\nG1 X-10\nG90\no101 endrepeat\n(Ende)\nG0 X0 Y0\nM2\n"
async def main():
    async with Labor({"e.ngc": "G21 G90\nG1 X5 F1200\nG1 X10\nG1 X15\nG1 X20\nM2\n", "l.ngc": L}) as l:
        await l.ready(); import linuxcnc
        await l.send("program.load", quiet=True, name="e.ngc"); await asyncio.sleep(0.3); await l.send("program.set_single_block", enabled=True); await l.send("program.start", dry_run=False)
        for i in range(5): await asyncio.sleep(1.0); l.show(f"Einzelsatz, Schritt {i+1}"); await l.send("program.resume")
        await asyncio.sleep(1.5); l.show("Ende"); l.drain(); await l.send("program.stop", quiet=True)
        c = linuxcnc.command(); c.mode(linuxcnc.MODE_MANUAL); c.wait_complete(); await l.send("program.load", quiet=True, name="l.ngc"); await asyncio.sleep(0.4); await l.send("program.set_single_block", quiet=True, enabled=False)
        doc = PreviewService(schema_validator=ApiSchemaValidator()).generate("l.ngc", l.defs["l.ngc"].path, context=l.runtime.preview_context()); l.service.record_program_preview("l.ngc", doc)
        t0 = time.monotonic(); await l.send("program.start", dry_run=False); w = []
        while time.monotonic() - t0 < 25:
            await asyncio.sleep(1.5); p = l.service.snapshot()["program"]; w.append((round(time.monotonic() - t0, 1), p["line"], None if p["progress"] is None else round(p["progress"] * 100), p["remaining_seconds"]))
            if any(e["name"] == "program_finished" for e in l.service.drain_events()): break
        l.log("Schleife 12x: (Zeit s, Zeile, Fortschritt %, Restzeit s):", w)
run(main())
