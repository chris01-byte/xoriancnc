"""Werkzeugwechsel ohne Simulator-Selbstquittierung (entspricht dem Mesa-Generat: Pins unverbunden)."""
from labor import *
TOOLS = "G21\nG90\nT1 M6\nG43 H1\nG0 X10\nT2 M6\nG43 H2\nG0 X20\nM2\n"
async def main():
    async with Labor({"t.ngc": TOOLS}, tools=[tool(1, 20.0), tool(2, 30.0)]) as l:
        await l.ready()
        l.log("HAL vorher:", halcmd("show", "pin", "iocontrol.0.tool-changed").splitlines()[-1].strip())
        l.log("setp auf verbundenen Pin:", halcmd("setp", "iocontrol.0.tool-changed", "TRUE") or "ok")
        halcmd("unlinkp", "iocontrol.0.tool-changed"); halcmd("setp", "iocontrol.0.tool-changed", "FALSE")
        await l.send("program.load", name="t.ngc")
        await asyncio.sleep(0.3)
        await l.send("program.start", dry_run=False)
        for _ in range(3):
            await asyncio.sleep(1.0)
            l.drain(); l.show("M6 wartet?")
            st = l.stat
            l.log("   tool-change-Pin:", halcmd("getp", "iocontrol.0.tool-change"), "pocket_prepped", st.pocket_prepped, "tool_in_spindle", st.tool_in_spindle,
                  "| Service sieht angefordertes Werkzeug:", l.runtime.pending_tool_change_number())
        await l.send("event.ack", event_id="beliebig")
        await l.send("program.resume")
        await asyncio.sleep(0.5); l.show("nach resume"); l.drain()
        await l.send("program.stop"); await asyncio.sleep(0.5); l.show("nach stop"); l.drain()
run(main())
