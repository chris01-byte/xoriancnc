"""P8: Vorschau gegen tatsächlich gefahrene Bahn (Maschinenkoordinaten), größter Abstand der gefahrenen Punkte von der Vorschaubahn."""
from server import *
import linuxcnc, math
PROGS = {
 "g17": "G21 G90 G17\nG0 X50 Y50 Z-10\nG2 X70 Y50 I10 J0 F1500\nG3 X50 Y50 I-10 J0\nM2\n",
 "g18g19": "G21 G90 G18\nG0 X50 Y50 Z-20\nG2 X70 Z-20 I10 K0 F1500\nG19\nG3 Y70 Z-20 J10 K0\nG17\nM2\n",
 "helix": "G21 G90 G17\nG0 X60 Y50 Z-5\nG2 X60 Y50 I10 J0 Z-15 F1500\nM2\n",
 "zoll": "G20 G90\nG0 X2 Y2 Z-0.4\nG1 X3 F60\nG2 X3 Y3 I0 J0.5\nG21\nM2\n",
 "g92": "G21 G90\nG0 X40 Y40 Z-10\nG92 X0 Y0\nG1 X20 Y10 F1500\nG92.1\nG1 X60 Y60\nM2\n",
 "wcs": "G21 G90\nG10 L2 P2 X100 Y50 Z0\nG0 X10 Y10 Z-10\nG55\nG0 X10 Y10\nG1 X30 Y20 F1500\nG54\nG1 X20\nM2\n",
 "rot": "G21 G90\nG10 L2 P1 R30\nG0 X60 Y10 Z-10\nG1 X90 Y10 F1500\nG2 X90 Y30 I0 J10\nG10 L2 P1 R0\nM2\n",
 "sub": "G21 G90 F1500\no100 sub\nG91\nG1 X10\nG1 Y5\nG90\no100 endsub\nG0 X20 Y20 Z-10\no101 repeat [3]\no100 call\no101 endrepeat\nM2\n",
 "g41": "G21 G90 G17\nT1 M6\nG0 X20 Y20 Z-10\nG41 D1\nG1 X40 Y20 F1500\nG1 X40 Y60\nG1 X80 Y60\nG40\nG0 X100 Y80\nM2\n",
 "g43": "G21 G90\nT1 M6\nG43 H1\nG0 X20 Y20 Z-40\nG1 X40 F1500\nG49\nM2\n",
 "g28": "G21 G90\nG0 X50 Y50 Z-20\nG28 X50 Y50 Z-10\nG1 X30 Y30 F1500\nG53 G0 Z0\nM2\n",
}
def seg(p, a, b):
    d = [b[i] - a[i] for i in range(3)]; L = sum(x * x for x in d); t = 0 if L == 0 else max(0, min(1, sum((p[i] - a[i]) * d[i] for i in range(3)) / L)); return math.dist(p, [a[i] + t * d[i] for i in range(3)])
async def main():
    names = sys.argv[1].split(","); s = Server(); st = linuxcnc.stat(); c = linuxcnc.command()
    try:
        a = await Client("A").open(); await a.ready(z=None)
        await a.send("tool.table.update", tools=[{"tool": 1, "pocket": 1, "type": "end_mill", "length_mm": 25.0, "diameter_mm": 10.0, "comment": ""}])
        for wcsx in (0,) if len(sys.argv) > 2 else (0, 7):
            c.mode(linuxcnc.MODE_MANUAL); c.wait_complete(); await a.send("mdi.execute", line=f"G10 L2 P1 X{wcsx} Y0 Z0 R0"); await asyncio.sleep(0.4)
            if len(sys.argv) > 2: await a.send("mdi.execute", line="G4 P0.01"); await asyncio.sleep(0.4)
            for n in names:
                put_program(n + ".ngc", PROGS[n]); await a.send("program.load", name=n + ".ngc"); await asyncio.sleep(0.4)
                code, body = http("GET", f"/api/v1/programs/{n}.ngc/preview"); d = json.loads(body)
                if code != 200: s.log(n, "Vorschaufehler", code, d["message"]); continue
                segs = []
                for p in d["paths"]:
                    q = p["points"]; pts = [q[i:i+3] for i in range(0, len(q), 3)]; segs += list(zip(pts, pts[1:]))
                st.poll(); start = st.actual_position[:3]; e0 = len(a.events); r = await a.send("program.start", dry_run=False); path = []; idle = 0
                while idle < 12:
                    await asyncio.sleep(0.02); st.poll(); q = st.position[:3]; idle = idle + 1 if (path and math.dist(q, path[-1]) < 1e-5 and math.dist(q, start) > 1.0) else 0; path.append(q)
                    if len(path) > 1500: break
                # Anfahrt vom Startpunkt zur ersten Position ausnehmen
                first = segs[0][1] if segs else start; dev = 0.0; wo = None
                segs2 = segs + [(list(start), first)]
                for q in path[::2]:
                    m = min(seg(q, *x) for x in segs2)
                    if m > dev: dev = m; wo = [round(v, 1) for v in q]
                s.log(f"G54 X={wcsx} {n:7s} Start {r}: Vorschau {d['bounds']['min']} .. {d['bounds']['max']} | gefahren {[round(min(q[i] for q in path),1) for i in range(3)]} .. {[round(max(q[i] for q in path),1) for i in range(3)]} | größte Abweichung {dev:.3f} mm", f"bei {wo}" if dev > 0.1 else "", [e['message'] for e in a.events[:len(a.events)-e0] if e['name'] == 'error'][-1:])
                c.mode(linuxcnc.MODE_MANUAL); c.wait_complete(); await asyncio.sleep(0.1)
                await a.send("mdi.execute", line="G49 G40 G17 G21 G90 G54"); await asyncio.sleep(0.2); await a.send("mdi.execute", line="G92.1"); await asyncio.sleep(0.2); await a.send("mdi.execute", line="G53 G0 X0 Y0 Z0"); await asyncio.sleep(2.2)
                c.mode(linuxcnc.MODE_MANUAL); c.wait_complete()
    finally: s.stop()
asyncio.run(main())
