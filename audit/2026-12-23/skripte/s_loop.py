"""Vorschau eines Programms mit Endlosschleife: Speicher, Reaktionszeit, Totmann."""
from server import *
which = sys.argv[1]
PROG = {"endlos": "G21 G90\no100 while [1 EQ 1]\nG1 X10 F1000\nG1 X0\no100 endwhile\nM2\n", "rechnen": "G21 G90\n#1=0\no100 while [1 EQ 1]\n#1=[#1+1]\no100 endwhile\nM2\n",
        "gross": "G21 G90 F1000\n" + "".join(f"G1 X{i%200}.{i%997:03d} Y{(i*7)%200}\n" for i in range(52000)) + "M2\n", "boegen": "G21 G90 F1000\nG0 X100 Y100\n" + "G2 X100 Y100 I50 J0\n" * 20000 + "M2\n"}[which]
def rss(pid): return int([l for l in open(f"/proc/{pid}/status") if l.startswith("VmRSS")][0].split()[1]) // 1024
async def main():
    s = Server()
    try:
        a = await Client("A").open(); await a.ready(); s.log("PUT", put_program("e.ngc", PROG)[0], f"{len(PROG)/1024:.0f} KiB", "RSS", rss(s.proc.pid), "MiB")
        t0 = time.monotonic(); res = {}
        def vorschau(): res["r"] = http("GET", "/api/v1/programs/e.ngc/preview" + ("?max_deviation_mm=0.0001" if which == "boegen" else ""), timeout=40); res["t"] = time.monotonic() - t0
        fut = asyncio.create_task(asyncio.to_thread(vorschau)); await asyncio.sleep(1.0)
        lat = []; gaps = []; last = a.count
        for i in range(12):
            t = time.monotonic()
            try: await a.send("override.set", timeout=30, target="feed", value=100); lat.append(time.monotonic() - t)
            except Exception as e: lat.append(99.0); s.log("Kommando:", type(e).__name__); break
            await asyncio.sleep(0.2)
        s.log(f"Antwortzeit während Vorschau: Mittel {sum(lat)/len(lat)*1000:.0f} ms, Maximum {max(lat)*1000:.0f} ms; RSS {rss(s.proc.pid)} MiB; Status-Nachrichten/s {(a.count-last)/max(0.1,time.monotonic()-t0-1):.1f}")
        # Totmann: Jog starten, nicht erneuern (Soll 1,0 s)
        x0 = float(halget("joint.0.pos-fb")); t = time.monotonic(); r = await a.send("jog.start", timeout=30, axis="x", direction="plus", velocity_mm_min=600.0); lastx = x0; ende = time.monotonic()
        while time.monotonic() - t < 8:
            await asyncio.sleep(0.05); x = float(halget("joint.0.pos-fb"))
            if abs(x - lastx) > 1e-3: ende = time.monotonic()
            lastx = x
        s.log(f"Totmann ohne Erneuerung: {r}, Achse stand nach {ende-t:.2f} s (Soll 1,0), Weg {lastx-x0:.1f} mm")
        await asyncio.sleep(6); s.log("RSS", rss(s.proc.pid), "MiB; Vorschau fertig:", res.get("r", (None,))[0], f"{res.get('t', 0):.1f} s", f"{len(res['r'][1])/1e6:.1f} MB" if "r" in res else "")
    finally: s.log("Beenden:", s.stop(timeout=8))
asyncio.run(main())
