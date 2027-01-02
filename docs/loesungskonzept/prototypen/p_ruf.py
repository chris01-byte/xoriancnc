"""P6: Welches Kommando taugt als Lebenszeichen von milltask? Dauer und Nebenwirkung in jedem Zustand, auch während M6 wartet."""
from gegenstelle import *
import linuxcnc
g = Gegenstelle(umgebung={"XORIAN_RUF": "aus"}); (g.ordner / "xoriancnc.tbl").write_text("T1 P1 D6 Z10 ;\n"); g.start(); c, s, e = linuxcnc.command(), linuxcnc.stat(), linuxcnc.error_channel()
kand = {"set_optional_stop": lambda: c.set_optional_stop(s.optional_stop), "set_block_delete": lambda: c.set_block_delete(s.block_delete), "feedrate": lambda: c.feedrate(s.feedrate), "debug": lambda: c.debug(0)}
def probe(zustand, namen=("set_optional_stop", "set_block_delete", "feedrate", "debug")):
    out = []
    for n in namen:
        s.poll(); d = []
        for _ in range(10):
            t = time.monotonic(); kand[n](); d.append((time.monotonic() - t) * 1000)
        out.append(f"{n} max {max(d):.0f} ms")
    time.sleep(0.1); m = []
    while (x := e.poll()): m.append(x[1])
    g.log(f"{zustand:22s}", "; ".join(out), "| Meldungen", m[:2], "| Zustand danach", g.status["taetigkeit"])
time.sleep(0.3); probe("Not-Aus"); g.bereit_machen(z=-5); probe("bereit")
g.programm("a.ngc", "G21 G90\nG1 X200 F1500\nG4 P2\nM0\nG1 X100\nT1 M6\nG1 X0\nM2\n"); g.sende("start", zeige=False); time.sleep(1); probe("Programm fährt")
g.warte(lambda s: s["taetigkeit"] == "programm_pausiert", 20); probe("M0 wartet"); g.sende("weiter", zeige=False); g.warte(lambda s: s["taetigkeit"] == "werkzeugwechsel", 20); probe("M6 wartet", ("set_optional_stop", "set_block_delete", "feedrate")); g.sende("wechsel_fertig", werkzeug=1, zeige=False); time.sleep(0.5); probe("nach dem Wechsel", ("set_optional_stop",)); g.warte(lambda s: s["taetigkeit"] == "bereit", 20)
g.sende("schritt", achse="x", mm=30.0, v=10, zeige=False); time.sleep(0.5); probe("Schritt fährt", ("set_optional_stop", "set_block_delete")); g.warte(lambda s: s["taetigkeit"] == "bereit", 20); g.sende("referenz", achse="alle", zeige=False); time.sleep(0.5); probe("Referenzfahrt", ("set_optional_stop", "set_block_delete")); g.warte(lambda s: s["taetigkeit"] == "bereit", 20); g.log("Programm:", g.status["programm"]); g.stop()
