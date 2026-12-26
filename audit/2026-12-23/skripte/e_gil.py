"""VB-04 über die echte Servicefunktion und: Reagiert der Service während der G38-Fahrt?"""
from labor import *
async def main():
    async with Labor() as l:
        await l.ready()
        await l.send("mdi.execute", quiet=True, line="G53 G0 X20 Y20 Z-20"); await l.wait_still(); l.drain()
        gaps = []; stop = False
        async def ticker():
            last = time.monotonic()
            while not stop:
                await asyncio.sleep(0.01); now = time.monotonic(); gaps.append((now - last, now - l.t0)); last = now
        tick = asyncio.create_task(ticker()); await asyncio.sleep(0.2)
        l.log("Suchfahrt X plus, 5 mm, 60 mm/min ab X=20 (Soll: höchstens bis X=25)")
        async def abort_after(d):
            await asyncio.sleep(d); t = time.monotonic(); l.runtime.probe_abort(); l.log(f"probe_abort ausgeführt, geplant bei t+{d} s")
        ab = asyncio.create_task(abort_after(1.0)); t = time.monotonic()
        try:
            await asyncio.to_thread(l.runtime._probe_contact_with_linuxcnc, "x", "plus", 5.0, 60.0)
            l.log("G38-Funktion kehrte zurück ohne Fehler")
        except Exception as e:
            l.log("G38-Funktion:", type(e).__name__, str(e)[:100])
        l.log(f"Dauer {time.monotonic()-t:.2f} s, X jetzt {l.pos()['x']:.3f}")
        await ab; await asyncio.sleep(0.3); stop = True; await tick
        g = max(gaps); l.log(f"längste Blockade des Service (Ereignisschleife): {g[0]:.2f} s"); l.drain()
run(main())
