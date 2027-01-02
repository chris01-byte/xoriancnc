"""Langes Programm: Pause/Fortsetzen über die Anzeige, dann Datei des laufenden Programms ersetzen."""
from server import *
LANG = "G21 G90 F1500\n" + "".join(f"G1 X{10+(i%2)*20} Y{i*0.05:.2f}\n" for i in range(4000)) + "M2\n"
NEU = "G21 G90 F1500\n" + "".join(f"G1 X{100+(i%2)*20} Y{i*0.05:.2f} Z-60\n" for i in range(4000)) + "M2\n"
async def main():
    s = Server()
    try:
        a = await Client("A").open(); await a.ready(); put_program("p.ngc", LANG)
        await a.send("program.load", name="p.ngc"); await asyncio.sleep(0.5); await a.send("program.start", dry_run=False); await asyncio.sleep(1.5)
        zust = lambda: (a.status["program"]["state"], "busy" if a.status["busy"] else "bereit", "Zeile", a.status["program"]["line"])
        s.log("läuft:", zust()); 
        if a.status["program"]["state"] == "running": s.log("Pause:", await a.send("program.pause")); await asyncio.sleep(1.0); s.log("pausiert:", zust())
        s.log("Fortsetzen:", await a.send("program.resume")); await asyncio.sleep(1.0); s.log("Anzeige:", zust())
        x0 = float(halget("joint.0.pos-fb")); await asyncio.sleep(0.25); s.log("fährt wirklich:", abs(float(halget("joint.0.pos-fb")) - x0) > 0.05)
        r = put_program("p.ngc", NEU); s.log("PUT der laufenden Datei:", r[0], r[1][:120])
        for _ in range(8):
            await asyncio.sleep(1.0); s.log("  X", round(a.p("x"), 1), "Y", round(a.p("y"), 2), "Z", round(a.p("z"), 1), zust())
        s.log([e["message"] for e in a.events][-3:]); s.log("Stopp:", await a.send("program.stop"))
    finally: s.stop()
asyncio.run(main())
