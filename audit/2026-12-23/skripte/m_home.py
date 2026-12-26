"""Referenzfahrt des Mesa-Generats an der Kartenattrappe: mit Schalter, mit gerissenem Schalterdraht, Gegenprobe ohne HOME_IGNORE_LIMITS."""
import sys
from mesalabor import *
var = sys.argv[1]
setcfg(start=[50, 50, -50], switch=sw("schliesser" if var == "normal" else "gerissen"), estop_raw=False)
if var == "gegenprobe":
    r = sim._render_ini; sim._render_ini = lambda p, **o: r(p, **o).replace("HOME_IGNORE_LIMITS = YES", "HOME_IGNORE_LIMITS = NO")
async def main():
    async with Mesa(probe=False) as l:
        if var == "normal":
            ts = []
            for _ in range(8): await asyncio.sleep(0.12); t = time.monotonic(); l.service.snapshot(); ts.append((time.monotonic() - t) * 1000)
            l.log(f"Statusabfrage mit Mesa-Profil blockiert den Service je Takt: Mittel {sum(ts)/len(ts):.0f} ms, Maximum {max(ts):.0f} ms (Takt 100 ms)")
        s = l.service.snapshot(); l.log("Zustand", s["machine_state"], "Links", s["link"], "Warnungen", s["io"]["warnings"])
        await l.send("machine.enable"); await asyncio.sleep(0.5); l.show("ein"); l.drain()
        await l.send("jog.increment", axis="x", direction="plus", distance_mm=1.0, velocity_mm_min=100.0)
        await l.send("axis.home", axis="z" if var != "normal" else "all"); t0 = time.monotonic(); lim = None
        while time.monotonic() - t0 < (16 if var == "normal" else 45):
            await asyncio.sleep(0.2); st = l.stat; z = st.actual_position[2] - 0.0; phys = float(halcmd("getp", "hm2_7i95.0.stepgen.02.position-fb")) - 50
            if var != "normal" and lim is None and halcmd("getp", "joint.2.pos-lim-sw-in") == "TRUE": lim = phys; l.log(f"oberer Endschalter Z betätigt bei {phys:.1f} mm (Schalterlage +3), joint homing = {st.joint[2]['homing']}")
            if var == "normal" and all(st.homed[:3]): break
            if var != "normal" and lim is not None and phys > lim + 60: break
            if var != "normal" and lim is not None and not st.joint[2]["homing"]: break
        phys = [float(halcmd("getp", f"hm2_7i95.0.stepgen.0{i}.position-fb")) + o for i, o in enumerate((50, 50, -50))]
        l.log("Endzustand: homed", l.stat.homed[:3], "homing", [j["homing"] for j in l.stat.joint[:3]], "tatsächliche Lage X/Y/Z", [round(p, 1) for p in phys], "| Verfahrweg Z -120..0"); l.show("Ende"); l.drain()
run(main())
