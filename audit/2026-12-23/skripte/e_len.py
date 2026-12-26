"""Vorzeichen der Werkzeuglänge: Der Simulatorpfad des Service misst ein kurzes und ein 15 mm längeres Werkzeug; danach G43 am echten LinuxCNC."""
from dataclasses import replace
from labor import *
import linuxcnc
async def main():
    async with Labor(tools=[tool(1, 1.0), tool(2, 1.0)]) as l:
        await l.ready()
        await l.send("mdi.execute", quiet=True, line="G53 G0 X20 Y20 Z-20"); await l.wait_still(); l.drain()
        for ziel in (20, 47):
            await l.send("mdi.execute", quiet=True, line=f"G53 G0 X{ziel}"); await l.wait_still(); l.drain()
            await l.send("probe.edge", quiet=True, axis="x", direction="plus", wcs="g54"); await asyncio.sleep(1.0); x = l.pos()["x"]
            l.log(f"Kante X+ am Simulator ab X={ziel} (Auslösepunkt laut Profil 50, Suchweg 50):", [(e["data"]["outcome"], e["data"]["result"]) for e in l.service.drain_events() if e["name"] == "probe_result"], f"Achse danach X={x:.1f}", l.service.drain_error_messages())
        # Spindelnase allein löst bei Z = -100 aus (Lage des Messtasters). Werkzeug 1: 30 mm, Werkzeug 2: 45 mm lang.
        for nr, laenge in ((1, 30.0), (2, 45.0)):
            kontakt = -100.0 + laenge
            l.runtime._profile = replace(l.profile, probe=replace(l.profile.probe, simulation_trigger_position_mm=(350.0, 250.0, kontakt)))
            await l.send("mdi.execute", quiet=True, line=f"G53 G0 Z{kontakt+3}"); await l.wait_still(); l.drain()
            await l.send("probe.tool_length", quiet=True, tool=nr); res = None
            while res is None:
                await asyncio.sleep(0.05); l.service.drain_error_messages()
                res = next((e for e in l.service.drain_events() if e["name"] == "probe_result"), None)
            l.log(f"Werkzeug {nr}: wahre Länge {laenge} mm, Kontakt bei Z={kontakt} -> gemessen {res['data']['result']}")
            await l.send("probe.apply", quiet=True, result_id=res["data"]["result_id"]); await asyncio.sleep(0.4); l.drain()
        t = {x["tool"]: x["length_mm"] for x in (await l.send("tool.table.get", quiet=True))["data"]["tools"]}; l.log("Werkzeugtabelle:", t, "| Unterschied laut Tabelle:", t[2] - t[1], "mm, in Wirklichkeit +15.0 mm")
        # Umkehrprobe G43: gleiche Programmhöhe, wohin fährt die Werkzeugspitze?
        for nr, wahr in ((1, 30.0), (2, 45.0)):
            await l.send("mdi.execute", quiet=True, line=f"T{nr} M6"); await asyncio.sleep(0.8); await l.send("mdi.execute", quiet=True, line=f"G43 H{nr}"); await asyncio.sleep(0.4); l.drain()
            off = l.stat.tool_offset[2]; l.log(f"T{nr}: G43-Versatz {off:.1f}; Spindel für Programmhöhe Z=h steht bei h+{off:.1f}, Werkzeugspitze also bei h{off - wahr:+.1f} (muss für beide Werkzeuge gleich sein)")
run(main())
