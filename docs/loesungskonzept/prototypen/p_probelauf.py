"""P8: Probelauf mit im HAL festgehaltener Z-Achse. Wirkliche Lage = Ausgang zum Antrieb, gedachte Lage = Sollwert von LinuxCNC."""
from gegenstelle import *
P = {
 "einfach": "G21 G90\nM3 S3000\nG0 X20 Y20 Z-20\nG1 Z-40 F900\nG1 X60 F1500\nG0 Z-10\nM5\nM2\n",
 "G55": "G21 G90\nM3 S3000\nG10 L2 P2 X5 Y5 Z-10\nG55\nG0 X20 Y20 Z-20\nG1 X60 F1500\nG54\nM2\n",
 "G53 Z0": "G21 G90\nG53 G0 Z0\nM3 S3000\nG0 X20 Y20\nG1 Z-60 F1500\nG1 X60\nG53 G0 Z0\nM2\n",
 "G28": "G21 G90\nM3 S3000\nG0 X50 Y50 Z-30\nG28 X50 Y50 Z-10\nG1 X30 F1500\nM2\n",
 "G92": "G21 G90\nG0 X40 Y40 Z-10\nG92 X0 Y0 Z0\nM3 S3000\nG1 Z-25 F900\nG1 X20 F1500\nG92.1\nM2\n",
 "G43 und M6": "G21 G90\nT1 M6\nG43 H1\nM3 S3000\nG0 X20 Y20 Z-40\nG1 X50 F1500\nG49\nM2\n",
 "ohne M5 und M2": "%\nG21 G90\nM3 S3000\nG0 X20 Y20 Z-50\nG1 X50 F1500\n%\n",
}
teil = sys.argv[1]; g = Gegenstelle(ini=[("[AXIS_Z]\n", "[AXIS_Z]\nOFFSET_AV_RATIO = 0.5\n")] if teil == "versatz" else ()); (g.ordner / "xoriancnc.tbl").write_text("T1 P1 D6 Z10 ;\n"); g.start(); g.bereit_machen(z=-15); fertig = lambda f=40: g.warte(lambda s: s["taetigkeit"] == "bereit", f)
wirklich = lambda: g.hal("J2_mux.out"); gedacht = lambda: g.hal("joint.2.motor-pos-cmd")
def fahr(name, text, tun=None):
    g.programm("p.ngc", text); n = len(g.meldungen); r = g.sende("start", probelauf=True, zeige=False); assert r == "ok", (r, g.status); lage, tief, spindel, befehl, marke, x = [], 0.0, False, False, True, []
    g.warte(lambda s: s["probelauf"], 5); t = time.monotonic()
    while g.status["taetigkeit"] != "bereit" and time.monotonic() - t < 30:
        if g.status["probelauf"]: lage.append(wirklich()); tief = min(tief, gedacht())
        spindel |= g.hal("spindelausgang.out"); befehl |= g.hal("spindle.0.on"); x.append(g.ist(0))
        if g.status["taetigkeit"] == "werkzeugwechsel": g.sende("wechsel_fertig", werkzeug=g.status["werkzeug_angefordert"], zeige=False)
        if tun and tun(time.monotonic() - t): break
        time.sleep(0.005)
    fertig(10); ende = wirklich(); hub = max(lage) - min(lage)
    gut = hub < 1e-6 and not spindel and not g.status["probelauf"] and not g.hal("spindle.0.on") and abs(ende - lage[0]) < 0.006
    g.log(f"{'OK    ' if gut else 'FALSCH'} {name:15s}: Z wirklich {lage[0]:.3f}, Bewegung {hub:.6f} mm; gedacht bis {tief:.1f}; X gefahren {max(x) - min(x):.0f} mm; Spindelbefehl kam {befehl}, Ausgang je an {spindel}; danach gelöst {not g.status['probelauf']}, Sprung beim Lösen {abs(ende - lage[0]):.4f} mm; Ende {g.status['programm']['zustand']}", [m["text"] for m in g.meldungen[n:] if m["art"] in ("fehler", "stoerung")])
if teil == "arten1": [fahr(n, P[n]) for n in ("einfach", "G55", "G53 Z0", "G28")]
if teil == "arten2": [fahr(n, P[n]) for n in ("G92", "G43 und M6", "ohne M5 und M2")]; g.sende("start", zeige=False); g.warte(lambda s: s["taetigkeit"] == "programm", 2); time.sleep(3.5); g.log("Echtlauf danach: Z wirklich", round(wirklich(), 2), "Spindelausgang", g.hal("spindelausgang.out"), "Probelauf", g.status["probelauf"]); fertig()
if teil == "stoerfaelle":
    lang = "G21 G90\nM3 S3000\nG0 Z-50\nG1 X200 F1500\nM2\n"; einmal = [0]
    def stopp(t):
        if t > 1.5 and not einmal[0]: einmal[0] = 1; g.sende("stopp")
    fahr("Stopp im Lauf", lang, stopp); einmal[0] = 0
    g.programm("p.ngc", lang); g.sende("start", probelauf=True, zeige=False); g.warte(lambda s: s["pos"][0] > 10, 20); z0 = wirklich()
    subprocess.run(["halcmd", "unlinkp", "iocontrol.0.emc-enable-in"]); subprocess.run(["halcmd", "setp", "iocontrol.0.emc-enable-in", "0"]); g.warte(lambda s: s["taetigkeit"] == "not_aus", 2); time.sleep(0.3); g.log("Not-Aus im Probelauf: gesperrt", g.status["probelauf"], "Z wirklich", round(wirklich(), 4), "gedacht", round(gedacht(), 1), "Spindelausgang", g.hal("spindelausgang.out"))
    subprocess.run(["halcmd", "setp", "iocontrol.0.emc-enable-in", "1"]); g.sende("ein"); z = []; t = time.monotonic()
    while time.monotonic() - t < 6 and not (g.status["taetigkeit"] == "bereit" and time.monotonic() - t > 1): z.append(wirklich()); time.sleep(0.005)
    g.log(f"nach Ein: gelöst {not g.status['probelauf']}, Z hat sich höchstens {max(abs(a - z0) for a in z):.4f} mm bewegt, Zustand {g.status['taetigkeit']}", [m["text"] for m in g.meldungen if m["art"] == "stoerung"]); g.log("Schritt Z danach:", g.sende("schritt", achse="z", mm=-5.0, v=10, zeige=False)); g.warte(lambda s: s["taetigkeit"] == "faehrt", 1); fertig(); g.log("Z wirklich", round(wirklich(), 3), "(erwartet", round(z0 - 5, 3), ")")
if teil == "versatz":                                          # zum Vergleich: Anhebung über den externen Versatz, Verfahrgrenze oben = 0
    for a in (("setp", "axis.z.eoffset-scale", "0.001"), ("setp", "axis.z.eoffset-enable", "1")): subprocess.run(["halcmd", *a])
    time.sleep(0.2); g.mdi("G53 G0 Z-30"); subprocess.run(["halcmd", "setp", "axis.z.eoffset-counts", "10000"]); time.sleep(1); g.log("Versatz", g.hal("axis.z.eoffset"))
    for n in ("einfach", "G53 Z0"):
        k = len(g.meldungen); g.programm("p.ngc", P[n]); g.sende("start", zeige=False); g.warte(lambda s: s["taetigkeit"] == "programm", 2); t0, tief = time.monotonic(), 0
        while g.status["taetigkeit"] == "programm" and time.monotonic() - t0 < 15: tief = min(tief, wirklich()); time.sleep(0.005)
        g.log(f"Versatz +10 mm, {n}: tiefster Punkt {tief:.1f} (Programm: {-40 if n == 'einfach' else -60}), Ende {g.status['programm']['zustand']}, Zustand {g.status['taetigkeit']}", [m["text"] for m in g.meldungen[k:] if m["art"] in ("fehler", "stoerung")][:2])
        if g.status["taetigkeit"] != "bereit": g.sende("ein", zeige=False); fertig(5)
g.stop()
