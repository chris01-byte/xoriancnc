"""LinuxCNC-Prozesse im Betrieb töten: Was meldet der Service?"""
import signal, sys
from labor import *
which = sys.argv[1]
async def main():
    async with Labor({"p.ngc": "G21 G90\nG1 X300 F1000\nM2\n"}) as l:
        await l.ready()
        await l.send("program.load", quiet=True, name="p.ngc"); await asyncio.sleep(0.3)
        await l.send("program.start", dry_run=False); await asyncio.sleep(2); l.show("läuft")
        pids = subprocess.run(["pgrep", "-x", which], capture_output=True, text=True).stdout.split()
        l.log("töte", which, len(pids), "Prozesse"); [os.kill(int(p), signal.SIGKILL) for p in pids if int(p) != os.getpid()]
        for d in (0.5, 2.5):
            await asyncio.sleep(d)
            try:
                s = l.show(f"+{d}s"); l.log("   link", s["link"])
            except Exception as e: l.log("snapshot-Fehler:", type(e).__name__, str(e)[:150])
        l.log("Prozess laut Service beendet?", l.runtime._process.poll())
        try: await asyncio.wait_for(l.send("program.stop"), 20)
        except Exception as e: l.log("stop:", type(e).__name__)
        try: await asyncio.wait_for(l.send("machine.disable"), 20)
        except Exception as e: l.log("disable:", type(e).__name__)
        await asyncio.sleep(0.5)
        try: l.show("nach disable")
        except Exception as e: l.log("snapshot-Fehler:", type(e).__name__, str(e)[:150])
run(main())
