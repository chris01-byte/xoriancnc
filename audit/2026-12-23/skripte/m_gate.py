"""Spindelsperre des Probelaufs (and2.0) an der Kartenattrappe."""
from mesalabor import *
import linuxcnc
setcfg(start=[1, 1, -1], switch=sw(), estop_raw=False, probe=None)
PROG = "%\nG21 G90\nM3 S5000\nG1 X10 F600\nG1 X20\n%\n"
def g(): return f"spindle.0.on={halcmd('getp','spindle.0.on')} Sperre and2.0.in1={halcmd('getp','and2.0.in1')} -> Freigabeausgang={halcmd('getp','and2.0.out')}"
async def main():
    async with Mesa(probe=False, programs={"d.ngc": PROG}) as l:
        await l.send("machine.enable", quiet=True); await asyncio.sleep(0.5); await l.send("axis.home", quiet=True, axis="all")
        while not all(l.service.snapshot()["homed"].values()): await asyncio.sleep(0.1)
        await l.wait_still(); l.drain()
        await l.send("mdi.execute", quiet=True, line="G53 G0 Z-20"); await l.wait_still()
        l.log("vor Probelauf:", g()); await l.send("program.load", quiet=True, name="d.ngc"); await asyncio.sleep(0.3)
        # Freigabeausgang während des Starts eng abtasten
        w = subprocess.Popen(["bash", "-c", "for i in $(seq 1 400); do halcmd getp and2.0.out; done | sort | uniq -c"], stdout=subprocess.PIPE, text=True)
        await l.send("program.start", dry_run=True); l.drain()
        for _ in range(4): await asyncio.sleep(0.8); s = l.service.snapshot(); l.log("im Probelauf:", g(), "| Anzeige Spindel:", s["spindle"]["direction"], "spindle_enable", s["io"]["spindle_enable"], "Probelauf-Kennzeichen", s["program"]["dry_run"], s["program"]["state"])
        l.log("Abtastung Freigabeausgang:", w.communicate()[0].split())
        l.log("nach Programmende (ohne M5/M2, Ende mit %):", g())
        await l.send("wcs.zero_axis", axis="x"); l.log("  (Auto-Sperre, siehe Befund) -> Moduswechsel von Hand, wie nach deren Behebung")
        c = linuxcnc.command(); c.mode(linuxcnc.MODE_MANUAL); c.wait_complete(); await asyncio.sleep(0.3); l.log("nach Wechsel auf Manuell:", g())
        await l.send("mdi.execute", line="M3 S3000"); await asyncio.sleep(0.4); l.log("MDI M3:", g()); 
        l.runtime._set_dry_run_spindle_gate(enabled=False); l.log("Sperre zu (Zustand wie nach Probelauf), Spindelbefehl steht noch:", g())
        await l.send("wcs.zero_axis", axis="x"); await asyncio.sleep(0.4); l.log("nach 'Achse X nullen':", g())
run(main())
