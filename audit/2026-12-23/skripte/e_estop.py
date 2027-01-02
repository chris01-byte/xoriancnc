"""Not-Aus mitten im Programm und Wiederanlauf."""
from labor import *
async def main():
    async with Labor({"p.ngc": "G21 G90 G54\nM3 S5000\nG0 X50 Y50\nG1 Z-20 F500\nG1 X300 F1500\nG0 Z-5\nM5\nM2\n"}) as l:
        await l.ready()
        await l.send("program.load", quiet=True, name="p.ngc"); await asyncio.sleep(0.3)
        await l.send("program.start", dry_run=False); await asyncio.sleep(7); l.show("läuft"); l.drain()
        l.log("HAL:", halcmd("show", "pin", "iocontrol.0.emc-enable-in").splitlines()[-1].strip())
        halcmd("unlinkp", "iocontrol.0.emc-enable-in"); halcmd("setp", "iocontrol.0.emc-enable-in", "FALSE")
        l.log("NOT-AUS (emc-enable-in = FALSE)"); await asyncio.sleep(1.0); s = l.show("nach Not-Aus"); l.log("homed", s["homed"], "Spindel", s["spindle"]["direction"], "estop_feedback", s["io"]["estop_feedback"]); l.drain()
        await l.send("machine.enable"); await asyncio.sleep(0.8); l.show("Einschalten bei gedrücktem Not-Aus"); l.drain()
        halcmd("setp", "iocontrol.0.emc-enable-in", "TRUE"); await asyncio.sleep(0.5); l.show("Not-Aus gelöst, nichts bedient")
        await l.send("machine.enable"); await asyncio.sleep(0.8); s = l.show("eingeschaltet"); l.log("homed", s["homed"]); l.drain()
        await l.send("program.start", dry_run=False); await asyncio.sleep(0.6); st = l.stat; l.show("Neustart"); l.log("   Zeile", st.motion_line, "Ziel fährt mit Z =", round(l.pos()["z"], 2), "zuerst X/Y im Eilgang"); await asyncio.sleep(1.5); l.show("weiter"); l.drain()
        await l.send("program.stop")
run(main())
