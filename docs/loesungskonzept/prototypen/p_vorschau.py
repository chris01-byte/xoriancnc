"""P11: Vorschau in eigenem Prozess mit Zeit- und Speichergrenze. Bleibt der Service dabei flink?"""
import asyncio, json, os, resource, sys, tempfile, time
from pathlib import Path
GRENZE = dict(zeit=15.0, speicher=600 << 20, punkte=2_000_000)
KIND = """
import json, os, resource, sys, time
resource.setrlimit(resource.RLIMIT_AS, ({speicher}, {speicher})); resource.setrlimit(resource.RLIMIT_CPU, ({cpu}, {cpu})); os.nice(10)
from pathlib import Path
from core.preview import LinuxCncPreviewInterpreter
import core.preview as p
n = 0; alt = p._LinuxCncPreviewCanon._record
def zaehle(self, motion, points):
    global n; n += len(points)
    if n > {punkte}: print(json.dumps({{"fehler": "zu viele Punkte: Programm ist zu groß oder endlos"}}), flush=True); os._exit(7)
    return alt(self, motion, points)
p._LinuxCncPreviewCanon._record = zaehle
try:
    c = LinuxCncPreviewInterpreter().render(Path(sys.argv[1]), float(sys.argv[2])); print(json.dumps({{"bewegungen": len(c.moves)}}), flush=True)
except p.PreviewError as e: print(json.dumps({{"fehler": str(e)}}), flush=True); os._exit(9)
except MemoryError: print(json.dumps({{"fehler": "zu wenig Speicher: Programm ist zu groß"}}), flush=True); os._exit(8)
"""
async def vorschau(datei, toleranz=0.05):
    t = time.monotonic(); p = await asyncio.create_subprocess_exec(sys.executable, "-c", KIND.format(cpu=int(GRENZE["zeit"]) + 1, **GRENZE), str(datei), str(toleranz), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try: aus, _ = await asyncio.wait_for(p.communicate(), GRENZE["zeit"]); d = json.loads(aus) if aus else {"fehler": f"abgebrochen (Exit {p.returncode})"}
    except TimeoutError: p.kill(); await p.wait(); d = {"fehler": f"nach {GRENZE['zeit']:.0f} s abgebrochen: rechnet endlos"}
    return d, time.monotonic() - t
async def main():
    o = Path(tempfile.mkdtemp()); f = {}
    def datei(n, t): f[n] = o / (n.split()[0] + ".ngc"); f[n].write_text(t)
    datei("klein", Path("profiles/beispiele/nut.ngc").read_text() if Path("profiles/beispiele/nut.ngc").exists() else "G21 G90\nG1 X10 F100\nM2\n")
    datei("gross (52 000 Zeilen)", "G21 G90\n" + "".join(f"G1 X{i % 400 * 0.5:.3f} Y{i % 300 * 0.5:.3f} F1500\n" for i in range(52000)) + "M2\n")
    datei("endlos mit Bewegung", "G21 G90 F1000\no100 while [1]\nG1 X10\nG1 X0\no100 endwhile\nM2\n"); datei("rechenschleife endlos", "#1 = 0\no100 while [1]\n#1 = [#1 + 1]\no100 endwhile\nM2\n"); datei("bogen mit winziger Toleranz", "G21 G90 G17 F1000\nG2 X0 Y0 I100 J0\n" * 200 + "M2\n")
    luecken = []; an = [True]
    async def puls():                                          # steht für Statusstrom, Kommandos, Totmann des Service
        while an[0]: t = time.monotonic(); await asyncio.sleep(0.01); luecken.append(time.monotonic() - t - 0.01)
    w = asyncio.create_task(puls())
    async def eins(n, tol=0.05): luecken.clear(); d, dt = await vorschau(f[n], tol); print(f"{n:28s} {dt:5.1f} s  {d}  | Service höchstens {1000 * max(luecken):.0f} ms verzögert", flush=True)
    await eins("klein"); await eins("gross (52 000 Zeilen)"); await eins("endlos mit Bewegung"); await eins("rechenschleife endlos"); await eins("bogen mit winziger Toleranz", 0.000001); await eins("klein"); an[0] = False; print("Speicher des Service am Ende:", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "MiB")
asyncio.run(main())
