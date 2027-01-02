"""P4: Sagt das neue Zustandsmodell die Wahrheit? Vergleich mit der wirklichen Bewegung (HAL, alle 4 ms)."""
from gegenstelle import *
class Waechter(threading.Thread):
    """Zeichnet Bewegung und gemeldete Tätigkeit auf und sucht Widersprüche."""
    def __init__(self, g): super().__init__(daemon=True); self.g, self.an, self.z = g, True, []; g.ist(0)
    def run(self):
        alt = [self.g.ist(i) for i in range(3)]; ta = time.monotonic()
        while self.an:
            time.sleep(0.004); neu = [self.g.ist(i) for i in range(3)]; t = time.monotonic(); v = max(abs(a - b) for a, b in zip(neu, alt)) / (t - ta); self.z.append((t, v > 0.02, self.g.status["taetigkeit"])); alt, ta = neu, t
    def urteil(self, name, erlaubt):
        time.sleep(0.4); z, self.z = self.z, []; ruhe = ("bereit", "aus", "not_aus", "programm_pausiert")
        falsch = spaet = 0.0; seit = None; gesehen = []
        for (t0, f0, z0), (t1, f1, z1) in zip(z, z[1:]):
            if z1 not in gesehen: gesehen.append(z1)
            if f1 and z1 in ruhe:                              # fährt, Anzeige sagt Ruhe
                seit = seit or t0; falsch = max(falsch, t1 - seit)
            else: seit = None
        bew = sum(t1 - t0 for (t0, _, _), (t1, f1, _) in zip(z, z[1:]) if f1)
        ende = max((t for t, f, _ in z if f), default=None); erst = next((t for t, f, s in z if ende and t > ende and s in ruhe), None)
        gut = falsch < 0.1 and all(s in erlaubt + ("bereit",) for s in gesehen)
        self.g.log(f"{'OK    ' if gut else 'FALSCH'} {name}: gefahren {bew:.1f} s, gemeldet {gesehen}, längster Widerspruch {falsch * 1000:.0f} ms, 'bereit' {1000 * (erst - ende):.0f} ms nach Stillstand" if ende and erst else f"{'OK    ' if gut else 'FALSCH'} {name}: gemeldet {gesehen}, gefahren {bew:.1f} s, längster Widerspruch {falsch * 1000:.0f} ms")
teil = sys.argv[1]; g = Gegenstelle().start(); g.bereit_machen(z=-5); w = Waechter(g); w.start(); fertig = lambda f=40: g.warte(lambda s: s["taetigkeit"] == "bereit", f)
def lauf(name, text, erwartet, tun=lambda: None, erlaubt=("programm", "faehrt")):
    g.programm("p.ngc", text); w.z.clear(); r = g.sende("start", zeige=False); assert r == "ok", r; g.warte(lambda s: s["taetigkeit"] == "programm", 2); tun(); fertig(); w.urteil(name, erlaubt); g.log("       Ende:", g.status["programm"]["zustand"], "(erwartet", erwartet + ")", [m["art"] + ": " + m["text"] for m in g.meldungen if m["art"] not in ("totmann",)][-2:]); g.meldungen.clear()
if teil == "programme":
    lauf("kurzes Programm (3 Zeilen)", "G21 G90\nG1 X40 F1500\nM2\n", "beendet")
    lauf("zweiter Lauf direkt danach", "G21 G90\nG1 X0 F1500\nM2\n", "beendet")
    lauf("Ende nur mit %", "%\nG21 G90\nG1 X30 F1500\n%\n", "beendet")
    lauf("langes Programm (600 Zeilen)", "G21 G90 G64 P0.05\n" + "".join(f"G1 X{30 + (i % 2) * 0.4:.1f} Y{i * 0.01:.2f} F3000\n" for i in range(600)) + "M2\n", "beendet")
    def vorschub0():
        time.sleep(0.8); g.sende("vorschub", prozent=0); time.sleep(0.8); g.log("       Vorschub 0 %:", g.status["taetigkeit"], "steht", not abs(g.ist(0) - (time.sleep(0.2) or g.ist(0))) > 1e-3); g.sende("vorschub", prozent=100)
    lauf("Vorschub zwischendurch 0 %", "G21 G90\nG1 X60 F1500\nM2\n", "beendet", vorschub0)
    lauf("Verweilzeit 1,5 s", "G21 G90\nG1 X20 F1500\nG4 P1.5\nG1 X10\nM2\n", "beendet")
    lauf("Spindelhochlauf, Hinweistext", "G21 G90\nM3 S6000\n(MSG,Bitte Spannung pruefen)\nG1 X40 F1500\nM5\nM2\n", "beendet")
if teil == "pause":
    def pause():
        time.sleep(0.6); g.sende("pause"); g.warte(lambda s: s["taetigkeit"] == "programm_pausiert", 2); time.sleep(0.6); x = g.ist(0); time.sleep(0.4); g.log("       pausiert, steht:", abs(g.ist(0) - x) < 1e-3, "| Schritt in der Pause:", g.sende("schritt", achse="y", mm=1.0, v=5, zeige=False)); g.sende("weiter")
    lauf("Pause und Weiter, kurz eingelesen", "G21 G90\nG1 X60 F1500\nM2\n", "beendet", pause, ("programm", "programm_pausiert", "faehrt"))
    lauf("Pause und Weiter, lang", "G21 G90\n" + "".join(f"G1 X{60 if i % 2 else 10} F2500\n" for i in range(4)) + "M2\n", "beendet", pause, ("programm", "programm_pausiert", "faehrt"))
    def m0(): g.warte(lambda s: s["taetigkeit"] == "programm_pausiert", 10); g.log("       M0 erkannt"); time.sleep(0.3); g.sende("weiter"); time.sleep(0.1); g.log("       nach Weiter:", g.status["taetigkeit"])
    lauf("M0 mitten im Programm", "G21 G90\nG1 X30 F1500\nM0\nG1 X60 F1500\nG1 X10\nM2\n", "beendet", m0, ("programm", "programm_pausiert", "faehrt"))
    lauf("Stopp mitten im Lauf", "G21 G90\nG1 X200 F1500\nG1 X10\nM2\n", "abgebrochen", lambda: (time.sleep(1), g.sende("stopp")))
    lauf("Fehler in Zeile 4", "G21 G90\nG1 X30 F1500\nG1 X20\nG1 X10 Q\nG1 X0\nM2\n", "gestoert")
if teil == "stoerung":
    def notaus():
        time.sleep(1.0); subprocess.run(["halcmd", "unlinkp", "iocontrol.0.emc-enable-in"]); subprocess.run(["halcmd", "setp", "iocontrol.0.emc-enable-in", "0"]); g.warte(lambda s: s["taetigkeit"] == "not_aus", 2)
    g.programm("p.ngc", "G21 G90\nG1 X300 F1500\nM2\n"); w.z.clear(); g.sende("start", zeige=False); notaus(); w.urteil("Not-Aus im Lauf", ("programm", "not_aus")); g.log("       Ende:", g.status["programm"]["zustand"], "(erwartet gestoert)", [m["text"] for m in g.meldungen][-2:], "Start jetzt:", g.sende("start", zeige=False))
    subprocess.run(["halcmd", "setp", "iocontrol.0.emc-enable-in", "1"]); g.log("wieder ein:", g.sende("ein", zeige=False)); fertig(5); g.log("       ", g.status["taetigkeit"], "referenziert", g.status["referenziert"])
if teil == "einzeln":
    w.z.clear(); g.sende("schritt", achse="x", mm=40.0, v=10, zeige=False); g.warte(lambda s: s["taetigkeit"] == "faehrt", 1); g.log("       während Schritt:", {k: g.sende(k, zeige=False, **a) for k, a in {"mdi": {"zeile": "G10 L20 P1 X0"}, "referenz": {"achse": "x"}, "start": {}, "schritt": {"achse": "y", "mm": 1.0, "v": 5}, "jog": {"achse": "y", "v": 5}}.items()}); fertig(); w.urteil("Schritt 40 mm", ("faehrt",))
    g.sende("mdi", zeile="G1 X10 F900", zeige=False); g.warte(lambda s: s["taetigkeit"] == "faehrt", 1); g.log("       während MDI:", g.sende("schritt", achse="y", mm=1.0, v=5, zeige=False)); fertig(); w.urteil("lange MDI-Fahrt", ("faehrt",))
    t = time.monotonic()
    while time.monotonic() - t < 1: g.sende("jog", achse="y", v=20, zeige=False); time.sleep(0.1)
    g.sende("jog_stop", achse="y", zeige=False); fertig(); w.urteil("Dauer-Jog", ("joggen", "faehrt"))
    g.sende("referenz", achse="alle", zeige=False); time.sleep(0.5); g.log("       zweites Referenzkommando:", g.sende("referenz", achse="x", zeige=False)); fertig(); w.urteil("Referenzfahrt", ("referenzfahrt",)); g.log("       referenziert:", g.status["referenziert"], "Lage", [round(g.ist(i), 2) for i in range(3)])
w.an = False; time.sleep(0.05); g.stop()
