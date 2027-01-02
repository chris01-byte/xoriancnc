"""P10: Z verliert die Referenz beim Ausschalten (VOLATILE_HOME), Einrichtbetrieb ohne Referenz, Endschalter wirkt in der Referenzfahrt."""
from gegenstelle import *
g = Gegenstelle(ini=[("[JOINT_2]\n", "[JOINT_2]\nVOLATILE_HOME = 1\n")]).start(); g.warte(lambda s: s["taetigkeit"] == "not_aus"); fertig = lambda f=30: (time.sleep(0.12), g.warte(lambda s: s["taetigkeit"] == "bereit", f))
g.sende("ein"); fertig(); g.log("ohne Referenz: gewöhnlicher Schritt ->", g.sende("schritt", achse="x", mm=1.0, v=2, zeige=False), "| Dauer-Jog ->", g.sende("jog", achse="x", v=2, zeige=False))
x = [g.ist(i) for i in range(3)]
for a, mm in (("x", 1.0), ("y", -0.5), ("z", 0.2)): g.sende("einricht_schritt", achse=a, mm=mm, v=2.0); fertig()
g.log("Einrichtschritte gefahren:", [round(g.ist(i) - x[i], 3) for i in range(3)], "(soll 1.0, -0.5, 0.2) | 5 mm ->", g.sende("einricht_schritt", achse="x", mm=5.0, v=2, zeige=False), "| 20 mm/s ->", g.sende("einricht_schritt", achse="x", mm=1.0, v=20, zeige=False))
g.sende("referenz", achse="alle"); g.warte(lambda s: all(s["referenziert"]), 30); fertig(); g.mdi("G53 G0 X20 Y20 Z-30"); g.log("referenziert", g.status["referenziert"])
g.sende("aus"); g.warte(lambda s: s["taetigkeit"] == "aus"); time.sleep(0.2); g.sende("ein"); fertig(); g.log("nach Aus und Ein: referenziert", g.status["referenziert"], "| MDI ->", g.sende("mdi", zeile="G0 X5", zeige=False)); g.sende("referenz", achse="z"); g.warte(lambda s: s["referenziert"][2], 20); fertig(); g.log("nur Z neu referenziert:", g.status["referenziert"], "X, Y unverändert bei", round(g.ist(0), 2), round(g.ist(1), 2), "| MDI ->", g.mdi("G53 G0 X25"))
# Referenzschalter defekt, Endschalter muss halten (HOME_IGNORE_LIMITS = NO)
subprocess.run("halcmd unlinkp joint.0.home-sw-in; halcmd setp joint.0.home-sw-in 0", shell=True); g.sende("referenz", achse="x"); time.sleep(1.0); x0 = g.ist(0); subprocess.run("halcmd setp joint.0.neg-lim-sw-in 1", shell=True); dt, w = g.messe_stillstand(0); g.log(f"Referenzschalter tot, Endschalter betätigt: Stillstand nach {dt * 1000:.0f} ms, {w:.2f} mm, Zustand {g.status['taetigkeit']}", [m["text"] for m in g.meldungen][-3:]); g.stop()
