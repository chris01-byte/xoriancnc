"""Mesa-Generat: unverbundene Pins, die an der Maschine zählen; Not-Aus-Polarität bei stromlosem Eingang."""
from mesalabor import *
setcfg(start=[1, 1, -1], switch=sw(), estop_raw=False, probe=None)
async def main():
    async with Mesa(probe=False) as l:
        for p in ("spindle.0.at-speed", "joint.0.amp-fault-in", "joint.2.amp-fault-in", "iocontrol.0.tool-changed", "iocontrol.0.tool-change", "iocontrol.0.tool-prepared", "iocontrol.0.lube_level", "motion.feed-hold", "iocontrol.0.user-enable-out"):
            l.log(p, "=", halcmd("getp", p), "| verbunden:", "<=" in halcmd("show", "pin", p) or "=>" in halcmd("show", "pin", p))
        await l.send("machine.enable"); await asyncio.sleep(0.5); s = l.show("Not-Aus-Eingang stromlos (raw=FALSE, invert=true wie im Mesa-Beispielprofil)"); l.log("estop_feedback:", s["io"]["estop_feedback"])
        setcfg(estop_raw=True); await asyncio.sleep(0.6); s = l.show("Eingang bestromt"); l.log("estop_feedback:", s["io"]["estop_feedback"])
run(main())
