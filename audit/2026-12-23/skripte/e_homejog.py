"""P2: Jog, MDI und Programmstart während der ersten und während einer erneuten Referenzfahrt."""
from labor import *
def homing(l): return [j['homing'] for j in l.stat.joint[:3]]
async def versuche(l, wann):
    erg = {}
    for i in range(40):
        for name, action, params in (("Schritt Y", "jog.increment", dict(axis="y", direction="plus", distance_mm=1.0, velocity_mm_min=300.0)), ("Dauer-Jog X", "jog.start", dict(axis="x", direction="plus", velocity_mm_min=300.0)), ("MDI", "mdi.execute", dict(line="G53 G0 Y7")), ("Programmstart", "program.start", dict(dry_run=False))):
            if any(homing(l)):
                a = await l.send(action, quiet=True, **params); k = (name, a["status"], a.get("reason", "")); erg[k] = erg.get(k, 0) + 1
                if a["status"] == "accepted" and action == "jog.start": await l.send("jog.stop", quiet=True, axis="x")
        await asyncio.sleep(0.05)
        if all(l.service.snapshot()["homed"].values()) and not any(homing(l)) and i > 5: break
    for k, n in sorted(erg.items()): l.log(f"{wann}: {k[0]:13s} {k[1]} {k[2]} ({n}x)")
    await l.wait_still(); l.show("danach"); l.log("homed", l.service.snapshot()["homed"]); l.drain()
async def main():
    async with Labor({"p.ngc": "G21 G90\nG0 X5\nM2\n"}) as l:
        await l.send("machine.enable", quiet=True); await asyncio.sleep(0.4); await l.send("program.load", quiet=True, name="p.ngc")
        await l.send("axis.home", axis="all"); await asyncio.sleep(0.15); await versuche(l, "erste Referenzfahrt")
        await l.send("mdi.execute", line="G53 G0 X60 Y60 Z-20"); await l.wait_still()
        await l.send("axis.home", axis="all"); await asyncio.sleep(0.15); await versuche(l, "erneute Referenzfahrt")
run(main())
