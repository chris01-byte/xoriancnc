"""P2: Stopp-Leiter. Haltebefehle bleiben nacheinander wirkungslos; steht die Achse trotzdem?"""
from gegenstelle import *
for was, taub in (("Jog losgelassen", ""), ("Jog losgelassen", "jog_stop"), ("Jog losgelassen", "jog_stop,abort"), ("Jog losgelassen", "jog_stop,abort,aus"), ("Stopp im Programm", "abort"), ("Stopp im Programm", "abort,aus"), ("Maschine aus im Programm", "aus")):
    g = Gegenstelle(umgebung={"XORIAN_TAUB": taub}, still=True).start(); g.bereit_machen(z=-5); n = len(g.meldungen)
    if was.startswith("Jog"):
        t = time.monotonic()
        while time.monotonic() - t < 0.8: g.sende("jog", achse="x", v=25.0, zeige=False); time.sleep(0.1)
        g.sende("jog_stop", achse="x", zeige=False)
    else:
        g.programm("p.ngc", "G21 G90\nG1 X350 F1500\nM2\n"); g.sende("start", zeige=False); g.warte(lambda s: s["pos"][0] > 20); g.sende("stopp" if was.startswith("Stopp") else "aus", zeige=False)
    dt, w = g.messe_stillstand(0, 5); time.sleep(0.3)
    print(f"{was:26s} wirkungslos: {taub or '-':20s} -> " + (f"steht nach {dt:.2f} s, {w:5.1f} mm" if dt is not None else "FÄHRT WEITER"), "| Zustand", g.status["taetigkeit"], "|", [m["text"].replace("Stopp-Stufe ", "") for m in g.meldungen[n:] if m["art"] == "stoerung"], flush=True); g.stop()
