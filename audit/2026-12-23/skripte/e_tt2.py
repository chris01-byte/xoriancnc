"""Kommt eine Tabellenänderung direkt nach einer abgelehnten MDI-Zeile (wie beim Antasten) in LinuxCNC an?"""
import sys
from labor import *
async def main():
    async with Labor(tools=[tool(1, 1.0)]) as l:
        await l.ready(); ok = {}
        for art in ("nach Fehler, 0 ms", "nach Fehler, 20 ms", "nach Fehler, 100 ms", "ohne Fehler"):
            gut = 0; N = 8
            for i in range(N):
                w = 10.0 + i + 20 * len(ok)
                if art != "ohne Fehler":
                    l.runtime.probe_retract("z", "minus", 2.0)
                    if "20" in art: await asyncio.sleep(0.02)
                    if "100" in art: await asyncio.sleep(0.1)
                r = await l.send("tool.table.update", quiet=True, tools=[tool(1, w)]); await asyncio.sleep(0.35)
                await l.send("mdi.execute", quiet=True, line="G43 H1"); await asyncio.sleep(0.3); v = l.stat.tool_offset[2]; gut += abs(v - w) < 1e-6
                if i == 0 or abs(v - w) > 1e-6: l.log(f"   {art}: Antwort {r['status']}, Tabelle {w}, wirksam {v}")
                l.service.drain_error_messages(); l.service.drain_events()
            ok[art] = f"{gut}/{N} wirksam"
        l.log(ok)
run(main())
