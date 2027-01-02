"""P3: Totmann im Maschinenprozess: Loslassen, Service blockiert, Kommando wirkungslos."""
from gegenstelle import *
g = Gegenstelle().start(); g.bereit_machen(z=-5); V = 25.0
def jog(dauer, richtung=1):
    ende = time.monotonic() + dauer
    while time.monotonic() < ende: r = g.sende("jog", achse="x", v=V * richtung, zeige=False); assert r == "ok", r; time.sleep(0.12)
for i in range(4):
    jog(0.8, 1); g.sende("jog_stop", achse="x", zeige=False); dt, w = g.messe_stillstand(0); g.log(f"losgelassen: Stillstand nach {dt * 1000:.0f} ms, {w:.1f} mm"); time.sleep(0.2)
for i in range(3):
    jog(0.8, -1 if i % 2 else 1); t = time.monotonic()
    while time.monotonic() - t < 0.02: pass
    dt, w = g.messe_stillstand(0)                          # der Service rechnet ab jetzt und erneuert nicht mehr
    g.log(f"Service blockiert, keine Erneuerung: Stillstand nach {dt:.2f} s, {w:.1f} mm; Meldung {g.meldungen[-1]['text']}"); time.sleep(0.2)
g.log("bereit für den nächsten Befehl:", g.warte(lambda s: s["taetigkeit"] == "bereit", 1))
jog(0.8, 1); pid = int(subprocess.run(["pgrep", "-x", "milltask"], capture_output=True, text=True).stdout); os.kill(pid, signal.SIGSTOP); g.sende("jog_stop", achse="x", zeige=False, frist=0.05)
dt, w = g.messe_stillstand(0); g.log(f"losgelassen, aber milltask nimmt den Stopp nicht an: Stillstand nach {dt:.2f} s, {w:.1f} mm, motion-ok {g.hal('watchdog.ok-out')}"); os.kill(pid, signal.SIGCONT); time.sleep(0.5); g.stop()
