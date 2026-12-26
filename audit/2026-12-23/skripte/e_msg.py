"""VB-25 und Meldungen: Probelauf-Kennzeichnung, program_finished und M0 bei harmlosen Meldungen."""
from labor import *
A = "G21 G90\nG1 X20 F1200\n(MSG,Bitte Spannung pruefen)\nG1 X60 F1200\nM2\n"
B = "G21 G90\nG1 X20 F1200\nM0\nG1 X40 F1200\nM2\n"
async def main():
    async with Labor({"a.ngc": A, "b.ngc": B}) as l:
        await l.ready()
        for dry in (False, True):
            await l.send("program.load", quiet=True, name="a.ngc"); await asyncio.sleep(0.3)
            await l.send("program.start", dry_run=dry); seen = []
            for _ in range(45):
                await asyncio.sleep(0.1); p = l.service.snapshot()["program"]; l.drain()
                k = (p["state"], p["dry_run"]);
                if not seen or seen[-1] != k: seen.append(k); l.log("   Anzeige:", p["state"], "Probelauf" if p["dry_run"] else "kein Probelauf", f"X={l.pos()['x']:.1f}")
            await l.wait_still(); l.drain(); await l.send("mdi.execute", quiet=True, line="G53 G0 X0"); await l.wait_still(); l.drain()
        l.log("--- M0 (programmierter Halt)")
        await l.send("program.load", quiet=True, name="b.ngc"); await asyncio.sleep(0.3)
        await l.send("program.start", dry_run=False); await asyncio.sleep(2.5); l.show("bei M0"); l.drain()
        await l.send("program.resume"); await asyncio.sleep(2.5); l.show("nach Fortsetzen"); l.drain()
run(main())
