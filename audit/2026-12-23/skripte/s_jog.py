"""Stoppzeiten beim Joggen über den echten Server: normal, Verbindungsabriss, blockierter Service, stockender Taskprozess."""
from server import *
import linuxcnc
which = sys.argv[1]
V = 1500.0
async def main():
    s = Server(); st = linuxcnc.stat()
    def x(): st.poll(); return st.actual_position[0]
    async def still(t0, x0, limit=25):
        last = x(); ende = time.monotonic()
        while time.monotonic() - t0 < limit:
            await asyncio.sleep(0.005); n = x()
            if abs(n - last) > 1e-4: ende = time.monotonic()
            last = n
            if time.monotonic() - ende > 0.6: break
        return ende - t0, last - x0
    async def jog(c, seconds, raise_err=False):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            c.n += 1; await c.ws.send(json.dumps({"v": 1, "type": "command", "id": f"j{c.n}", "action": "jog.start", "params": {"axis": "x", "direction": "plus", "velocity_mm_min": V}})); await asyncio.sleep(0.25)
    try:
        a = await Client("A").open(); await a.ready()
        if which == "normal":
            for i in range(5):
                await a.send("mdi.execute", line="G53 G0 X0"); await asyncio.sleep(3.0)
                await jog(a, 1.5); t0 = time.monotonic(); x0 = x(); await a.send("jog.stop", axis="x"); d = await still(t0, x0); s.log(f"loslassen -> Stillstand: {d[0]*1000:.0f} ms, Nachlauf {d[1]:.2f} mm bei {V/60:.0f} mm/s")
        elif which == "abriss":
            await jog(a, 1.5); t0 = time.monotonic(); x0 = x(); a.ws.transport.abort(); d = await still(t0, x0); s.log(f"TCP-Abriss (RST/Schließen) -> Stillstand: {d[0]:.2f} s, {d[1]:.1f} mm")
            b = await Client("B").open(); await asyncio.sleep(0.5); await jog(b, 1.5); t0 = time.monotonic(); x0 = x(); d = await still(t0, x0); s.log(f"keine Erneuerung mehr (WLAN weg, Verbindung halb offen) -> Stillstand: {d[0]:.2f} s, {d[1]:.1f} mm")
        elif which == "blockiert":
            put_program("r.ngc", "G21 G90\n#1=0\no100 while [1 EQ 1]\n#1=[#1+1]\no100 endwhile\nM2\n")
            tj = asyncio.create_task(jog(a, 3.0)); await asyncio.sleep(1.0)
            asyncio.get_running_loop().run_in_executor(None, lambda: http("GET", "/api/v1/programs/r.ngc/preview", timeout=50)); s.log("Vorschau (Rechenschleife) angefordert, Jog wird noch 2 s gehalten")
            await tj; t0 = time.monotonic(); x0 = x(); a.n += 1; await a.ws.send(json.dumps({"v": 1, "type": "command", "id": "stop", "action": "jog.stop", "params": {"axis": "x"}})); s.log(f"losgelassen bei X={x0:.1f}")
            d = await still(t0, x0, 30); s.log(f"Stillstand nach {d[0]:.2f} s, Nachlauf {d[1]:.1f} mm (X={x():.1f}, Grenze 400)")
        elif which == "stocken":
            pid = int(subprocess.run(["pgrep", "-x", "milltask"], capture_output=True, text=True).stdout.split()[0])
            tj = asyncio.create_task(jog(a, 1.6)); await asyncio.sleep(1.0)
            os.kill(pid, signal.SIGSTOP); s.log("milltask 1,2 s angehalten (Lastspitze), Jog läuft"); await asyncio.sleep(1.2); os.kill(pid, signal.SIGCONT); await tj
            t0 = time.monotonic(); x0 = x(); s.log(f"milltask läuft wieder, keine Erneuerung mehr ab X={x0:.1f} (Totmann-Soll 1 s)"); d = await still(t0, x0, 22); s.log(f"Stillstand nach {d[0]:.2f} s, Weg {d[1]:.1f} mm, X={x():.1f} (Grenze 400), Anzeige busy={a.status['busy']}")
    finally: s.stop(timeout=5)
asyncio.run(main())
