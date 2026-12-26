"""P3: Stimmen Tabelle des Service, LinuxCNC-Datei und wirksame Korrektur nach einer Änderung überein?"""
from labor import *
async def main():
    async with Labor(tools=[tool(1, 10.0), tool(2, 20.0), tool(3, 30.0, pocket=7)]) as l:
        await l.ready()
        async def wirksam():
            out = {}
            for n in (1, 2, 3):
                await l.send("mdi.execute", quiet=True, line=f"G43 H{n}"); await asyncio.sleep(0.35); out[n] = round(l.stat.tool_offset[2], 2)
            await l.send("mdi.execute", quiet=True, line="G49"); await asyncio.sleep(0.2); m = l.service.drain_error_messages(); return out, m
        def datei(): return [x.split(";")[0].strip() for x in (l.folder / "runtime/xoriancnc.tbl").read_text().splitlines()[1:]]
        l.log("Start:   Datei", datei(), "| wirksam", await wirksam())
        for runde, w in enumerate(([11.0, 21.0, 31.0], [12.0, 22.0, 32.0], [13.0, 23.0, 33.0]), 1):
            r = await l.send("tool.table.update", quiet=True, tools=[tool(1, w[0]), tool(2, w[1]), tool(3, w[2], pocket=7)]); await asyncio.sleep(0.8)
            l.log(f"Runde {runde}: Antwort {r['status']} Datei", datei(), "| wirksam", await wirksam(), "Soll", w)
        await l.send("mdi.execute", quiet=True, line="T2 M6"); await asyncio.sleep(0.8); await l.send("mdi.execute", quiet=True, line="G43"); await asyncio.sleep(0.4); l.log("T2 im Einsatz, G43 ohne H:", round(l.stat.tool_offset[2], 2))
        r = await l.send("tool.table.update", quiet=True, tools=[tool(1, 14.0), tool(2, 24.0), tool(3, 34.0, pocket=7)]); await asyncio.sleep(0.8)
        l.log("T2 auf 24 geändert, G43 noch aktiv: wirksamer Versatz", round(l.stat.tool_offset[2], 2), "| Anzeige length_offset_mm", l.service.snapshot()["tool"]["length_offset_mm"]); await l.send("mdi.execute", quiet=True, line="G43"); await asyncio.sleep(0.4); l.log("nach erneutem G43 (ohne H):", round(l.stat.tool_offset[2], 2)); await l.send("mdi.execute", quiet=True, line="G43 H2"); await asyncio.sleep(0.4); l.log("nach G43 H2:", round(l.stat.tool_offset[2], 2)); l.drain()
        await l.send("mdi.execute", quiet=True, line="M61 Q2"); await asyncio.sleep(0.5); await l.send("mdi.execute", quiet=True, line="G43"); await asyncio.sleep(0.4); l.log("nach M61 Q2 + G43:", round(l.stat.tool_offset[2], 2)); l.drain()
        r = await l.send("tool.table.update", quiet=True, tools=[tool(5, 50.0, pocket=5000), tool(9, 5e-05, pocket=9)]); await asyncio.sleep(0.8); l.drain()
        for n in (5, 9): await l.send("mdi.execute", quiet=True, line=f"G43 H{n}"); await asyncio.sleep(0.4); l.log(f"T{n}:", l.stat.tool_offset[2]); l.drain()
run(main())
