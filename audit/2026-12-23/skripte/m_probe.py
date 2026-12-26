"""Echter Antastpfad (G38.2) des Service an der Kartenattrappe: Fläche bei X=130 (Tasterkugel 4 mm)."""
import sys
from mesalabor import *
var = sys.argv[1]
setcfg(start=[1, 1, -1], switch=sw(), estop_raw=False, probe=[22, 0, 1e9, 1])
async def main():
    async with Mesa() as l:
        await l.send("machine.enable", quiet=True); await asyncio.sleep(0.5); await l.send("axis.home", quiet=True, axis="all")
        while not all(l.service.snapshot()["homed"].values()): await asyncio.sleep(0.1)
        await l.wait_still(); l.drain(); start = {"kante": "G53 G0 X120 Y20 Z-20", "relativ": "G53 G0 X120 Y20 Z-20", "laenge": "G53 G0 X10 Y20 Z-20"}[var]
        await l.send("mdi.execute", quiet=True, line=start); await l.wait_still(timeout=30); l.drain()
        if var == "relativ": await l.send("mdi.execute", quiet=True, line="G91"); await asyncio.sleep(0.3)   # macht aus G38.2 X30 zufällig eine relative Fahrt
        off = float(halcmd("getp", "hm2_7i95.0.stepgen.00.position-fb")) - l.pos()["x"]
        zoff = float(halcmd("getp", "hm2_7i95.0.stepgen.02.position-fb")) - l.pos()["z"]
        if var in ("kante", "relativ"): setcfg(probe=[22, 0, 128.0 + off, 1])          # Kugelmitte bei Kontakt X=128, Fläche bei 130
        else: setcfg(probe=[22, 2, -45.0 + zoff, -1])
        await asyncio.sleep(0.2); l.show("vor dem Antasten"); gaps = []; stop = []
        async def tick():
            last = time.monotonic()
            while not stop: await asyncio.sleep(0.01); n = time.monotonic(); gaps.append(n - last); last = n
        tk = asyncio.create_task(tick())
        if var == "laenge": await l.send("tool.table.update", quiet=True, tools=[tool(1, 50.0)]); await l.send("probe.tool_length", tool=1)
        else: await l.send("probe.edge", axis="x", direction="plus", wcs="g54")
        res = None; t0 = time.monotonic()
        while res is None and time.monotonic() - t0 < 60:
            await asyncio.sleep(0.05)
            for m in l.service.drain_error_messages(): l.log("   LinuxCNC:", m)
            for e in l.service.drain_events():
                if e["name"] == "probe_result": res = e; l.log("Ergebnis:", e["data"]["outcome"], e["data"]["result"], "|", e["message"])
        stop.append(1); await tk; l.log(f"längste Blockade des Service: {max(gaps):.1f} s; Dauer {time.monotonic()-t0:.1f} s"); l.log("probed_position LinuxCNC:", [round(v, 3) for v in l.stat.probed_position[:3]]); await l.wait_still(); l.show("danach"); l.drain()
        if res and res["data"]["outcome"] == "measured" and var != "laenge":
            await l.send("probe.apply", result_id=res["data"]["result_id"]); await asyncio.sleep(0.6); l.log("G54 X nach Übernahme:", round(l.stat.g5x_offset[0], 3), "(Fläche liegt bei 130)"); l.drain()
run(main())
