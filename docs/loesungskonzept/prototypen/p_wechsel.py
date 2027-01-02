"""P5: Werkzeugwechsel über die HAL-Pins von iocontrol: wartet er wirklich, passt die Nummer, was passiert beim Abbruch?"""
from gegenstelle import *
g = Gegenstelle(ini=[("[EMCIO]\n", "[EMCIO]\nTOOL_CHANGE_QUILL_UP = 1\n")])
(g.ordner / "xoriancnc.tbl").write_text("".join(f"T{n} P{n} D6 Z{10 * n} ;\n" for n in (1, 2, 3)))
g.start(); g.bereit_machen(z=-20); wz = lambda s: s["taetigkeit"] == "werkzeugwechsel"; an = []
def horch():                                                  # falsche Aufforderungen während der Fahrt?
    while not g.zu:
        if g.status.get("werkzeug_angefordert"): an.append((round(time.monotonic() - g.t0, 2), g.status["werkzeug_angefordert"]))
        time.sleep(0.01)
threading.Thread(target=horch, daemon=True).start()
def steht(d): a = [g.ist(i) for i in range(3)]; time.sleep(d); return max(abs(g.ist(i) - a[i]) for i in range(3)) < 1e-3
g.programm("w.ngc", "G21 G90\nT1 M6\nG43 H1\nG1 X40 F1500\nT2\nG1 X80\nG1 X40\nM6\nG43 H2\nG1 X20\nT0 M6\nM2\n"); g.sende("start")
for nr in (1, 2, 0):
    n0 = len(an); assert g.warte(wz, 15), g.status; g.log(f"Aufforderung T{g.status['werkzeug_angefordert']} (erwartet T{nr}), Z steht oben: {g.ist(2):.1f}, X {g.ist(0):.1f}, 1,5 s ohne Bewegung: {steht(1.5)}")
    if nr == 1: g.log("   falsche Nummer quittiert:", g.sende("wechsel_fertig", werkzeug=7, zeige=False), "| Schritt:", g.sende("schritt", achse="x", mm=1.0, v=5, zeige=False), "| weiter:", g.sende("weiter", zeige=False))
    g.sende("wechsel_fertig", werkzeug=nr); g.warte(lambda s: not wz(s), 3)
    if nr == 1: vor = len(an); g.warte(lambda s: s["pos"][0] > 60, 5); g.log("   T2 vorgewählt, Achse fährt bei X", round(g.ist(0)), "-> Aufforderung:", g.status["werkzeug_angefordert"], "Zustand", g.status["taetigkeit"])
g.warte(lambda s: s["taetigkeit"] == "bereit"); g.log("Ende:", g.status["programm"]["zustand"], "| Aufforderungen nur für", sorted({n for _, n in an}))
g.sende("start", zeige=False); g.warte(wz, 10); g.log("zweiter Lauf wartet auf T", g.status["werkzeug_angefordert"]); g.sende("stopp"); g.warte(lambda s: s["taetigkeit"] == "bereit", 3); g.log("nach Stopp:", g.status["taetigkeit"], g.status["programm"]["zustand"], "Pin tool-change", g.hal("iocontrol.0.tool-change"), "| verspätete Quittung:", g.sende("wechsel_fertig", werkzeug=1, zeige=False))
g.sende("mdi", zeile="T3 M6"); g.warte(wz, 5); g.log("MDI fordert T", g.status["werkzeug_angefordert"]); g.sende("wechsel_fertig", werkzeug=3); g.warte(lambda s: s["taetigkeit"] == "bereit", 5); g.log("fertig:", g.status["taetigkeit"], [m["text"] for m in g.meldungen if m["art"] in ("fehler", "stoerung")]); g.stop()
