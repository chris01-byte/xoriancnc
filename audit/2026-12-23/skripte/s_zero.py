"""Bedienablauf: Achse verfahren, Nullpunkt setzen, Programm laden, Vorschau ansehen, starten. Stimmt die Vorschau?"""
from server import *
import linuxcnc
def bounds(): return json.loads(http("GET", "/api/v1/programs/n.ngc/preview")[1])["bounds"]
async def main():
    s = Server(); st = linuxcnc.stat()
    try:
        a = await Client("A").open(); await a.ready(z=-5); put_program("n.ngc", "G21 G90\nG0 X0 Y0 Z2\nG1 Z-1 F1500\nG1 X30\nG1 Y20\nG0 Z2\nM2\n")
        await a.send("program.load", name="n.ngc"); await asyncio.sleep(0.5); s.log("Vorschau vor dem Nullen (max X/Y):", bounds()["max"][:2])
        await a.send("mdi.execute", line="G53 G0 X100 Y80 Z-30"); await asyncio.sleep(4)
        for ax in "xyz": s.log(f"Achse {ax} nullen:", await a.send("wcs.zero_axis", axis=ax)); await asyncio.sleep(0.4)
        r0 = a.status["preview_revision"]; await asyncio.sleep(1.0); s.log("Statusanzeige: G54, Arbeitsposition", a.status["position"]["work"], "preview_revision", r0)
        b = bounds(); s.log("Vorschau nach dem Nullen: X/Y max", b["max"][:2], "Z min", b["min"][2], "| Soll X/Y max [130, 100], Z min -31")
        await a.send("program.load", name="n.ngc"); await asyncio.sleep(0.5); s.log("nach erneutem Laden:", bounds()["max"][:2])
        var = open(os.path.expanduser("~/.xoriancnc/runtime/sim/xoriancnc.var")).read() if os.path.exists(os.path.expanduser("~/.xoriancnc/runtime/sim/xoriancnc.var")) else ""
        s.log("Parameterdatei G54 X (5221):", [l.split()[1] for l in var.splitlines() if l.startswith("5221")], "LinuxCNC tatsächlich:", (st.poll(), st.g5x_offset[0])[1])
        s.log("Start:", await a.send("program.start", dry_run=False)); mx = 0; my = 0
        for _ in range(60): await asyncio.sleep(0.1); st.poll(); mx = max(mx, st.actual_position[0]); my = max(my, st.actual_position[1])
        s.log(f"tatsächlich gefahren bis X={mx:.1f} Y={my:.1f}"); s.log("Vorschau nach dem Lauf:", bounds()["max"][:2])
    finally: s.stop()
    # Absturz statt sauberem Ende: Bleibt der Nullpunkt erhalten?
asyncio.run(main())
