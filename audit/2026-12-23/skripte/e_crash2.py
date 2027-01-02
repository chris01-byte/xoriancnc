"""milltask stirbt während einer langen Vorschubbewegung: Fährt die Maschine weiter?"""
import signal
from labor import *
async def main():
    async with Labor({"p.ngc": "G21 G90\nG1 X300 F1200\nG1 X0\nM2\n"}) as l:
        await l.ready()
        await l.send("program.load", quiet=True, name="p.ngc"); await asyncio.sleep(0.3)
        await l.send("program.start", dry_run=False); await asyncio.sleep(2)
        pid = int(subprocess.run(["pgrep", "-x", "milltask"], capture_output=True, text=True).stdout.split()[0])
        l.log("milltask getötet bei X =", halcmd("getp", "joint.0.pos-fb")); os.kill(pid, signal.SIGKILL)
        for d in (1, 2):
            await asyncio.sleep(d)
            s = l.service.snapshot(); l.log(f"Anzeige: X={s['position']['machine']['x']:.1f}, {s['machine_state']}, linuxcnc={s['link']['linuxcnc']} | tatsächlich (HAL): X={float(halcmd('getp','joint.0.pos-fb')):.1f}")
        await l.send("program.stop"); await asyncio.sleep(0.2)
        l.log("tatsächlich nach Stopp: X =", halcmd("getp", "joint.0.pos-fb")); await asyncio.sleep(2)
        l.log("tatsächlich 2 s später: X =", halcmd("getp", "joint.0.pos-fb"), "amp-enable:", halcmd("getp", "joint.0.amp-enable-out"))
        await l.send("machine.disable"); await asyncio.sleep(0.5)
        l.log("nach Ausschalten: X =", halcmd("getp", "joint.0.pos-fb"), "amp-enable:", halcmd("getp", "joint.0.amp-enable-out")); await asyncio.sleep(2)
        l.log("2 s später: X =", halcmd("getp", "joint.0.pos-fb"))
run(main())
