"""Bleiben Nullpunkte und Werkzeuge erhalten? Neustart, Absturz (kill -9), Profilwechsel."""
from server import *
import linuxcnc, pathlib
async def lage(s, a, titel):
    st = linuxcnc.stat(); st.poll(); r = json.loads("{}"); a.n += 1
    f = asyncio.get_running_loop().create_future(); a.waiting["tt"] = f; await a.ws.send(json.dumps({"v": 1, "type": "command", "id": "tt", "action": "tool.table.get", "params": {}})); t = (await f)["data"]["tools"]
    s.log(titel, "G54-Versatz", [round(v, 1) for v in st.g5x_offset[:3]], "Werkzeuge", [(x["tool"], x["length_mm"]) for x in t])
async def main():
    s = Server(); a = await Client("A").open(); await a.ready()
    await a.send("tool.table.update", tools=[{"tool": 1, "pocket": 1, "type": "end_mill", "length_mm": 85.0, "diameter_mm": 10.0, "comment": ""}])
    await a.send("mdi.execute", line="G53 G0 X50 Y40 Z-30"); await asyncio.sleep(3)
    for ax in "xyz": await a.send("wcs.zero_axis", axis=ax); await asyncio.sleep(0.4)
    await lage(s, a, "eingerichtet:"); s.stop()
    s = Server(); a = await Client("A").open(); await asyncio.sleep(0.5); await lage(s, a, "nach sauberem Neustart:")
    # Profilwechsel: aktives Profil ist schreibgeschützt, also Kopie mit einer kleinen Änderung
    text = open("profiles/sim.toml").read().replace("max_velocity_mm_min = 1500.0", "max_velocity_mm_min = 1200.0")
    s.log("PUT aktives Profil:", http("PUT", "/api/v1/profiles/sim", text.encode(), {"Content-Type": "text/plain"})); s.log("PUT Kopie:", http("PUT", "/api/v1/profiles/draft-sim", text.encode(), {"Content-Type": "text/plain"})[0])
    t = time.monotonic(); s.log("Aktivieren:", http("POST", "/api/v1/profiles/draft-sim/activate", b"", timeout=60)[1][:160], f"{time.monotonic()-t:.1f} s"); a = await Client("B").open(); await asyncio.sleep(0.8)
    await lage(s, a, "nach Profilwechsel:"); await a.ready(); s.log("G43 H1 mit T1:", await a.send("mdi.execute", line="T1 M6")); await asyncio.sleep(1); await a.send("mdi.execute", line="G43 H1"); await asyncio.sleep(0.6); s.log("wirksame Längenkorrektur", a.status["tool"], [e["message"] for e in a.events][-2:])
    s.stop()
    s = Server(); a = await Client("A").open(); await a.ready(); await a.send("mdi.execute", line="G53 G0 X70 Y60 Z-20"); await asyncio.sleep(3)
    for ax in "xyz": await a.send("wcs.zero_axis", axis=ax); await asyncio.sleep(0.4)
    await lage(s, a, "neu eingerichtet:"); s.proc.kill(); s.proc.wait(); subprocess.run("pkill -9 -x 'milltask|rtapi_app|linuxcncsvr|halui|io|linuxcnc'", shell=True); time.sleep(1); subprocess.run("rm -f /tmp/linuxcnc.lock; ipcrm -a; halrun -U", shell=True, capture_output=True); time.sleep(1)
    s = Server(); a = await Client("A").open(); await asyncio.sleep(0.5); await lage(s, a, "nach Absturz/Stromausfall:"); s.stop()
asyncio.run(main())
