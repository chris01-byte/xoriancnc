"""P13: Mesa-Generator mit echten Klemmen. Lädt das Generat unverändert, und wirken Störung, Drahtbruch, Drehzahl- und Kartenüberwachung?"""
from gegenstelle import *
from karten import erzeuge, Profilfehler, KARTEN
import copy
board = sys.argv[1]; O = lambda n: {"eingang": n, "kontakt": "oeffner"}; S = lambda n: {"eingang": n, "kontakt": "schliesser"}; A = dict(puls_ns=2500, pause_ns=2500, richtung_vor_ns=5000, richtung_nach_ns=5000)   # Zeiten: Beispielwerte, aus dem Datenblatt des Antriebs zu übernehmen
P = dict(board=board, ip="10.9.9.9", not_aus=O(0), taster=S(14), achsen={a: dict(kanal=i, schritte_je_mm=800, v_max=3000 if a != "z" else 1500, a_max=300, antrieb=A, min=O(1 + 4 * i), max=O(2 + 4 * i), referenz=O(3 + 4 * i), stoerung=O(4 + 4 * i)) for i, a in enumerate("xyz")},
         spindel=dict(art="analog", max=24000, drehzahl_erreicht=S(13)) if KARTEN[board]["analog"] else dict(art="takt", kanal=3, pulse_je_umdrehung=200, max=24000, hochlauf_s=2, antrieb=A, freigabe_ausgang=0, drehzahl_erreicht=S(13)))
if len(sys.argv) > 2 and sys.argv[2] == "profile":
    def probe(name, aendern):
        q = copy.deepcopy(P); aendern(q)
        try: _, w = erzeuge(q); print(f"{name:42s} angenommen, Warnungen: {w}")
        except Profilfehler as f: print(f"{name:42s} abgelehnt: {f}")
    probe("unverändert", lambda q: None); probe("Not-Aus als Schließer", lambda q: q["not_aus"].update(kontakt="schliesser")); probe("Eingang doppelt", lambda q: q["taster"].update(eingang=5)); probe("Eingang 40", lambda q: q["taster"].update(eingang=40)); probe("Analogspindel", lambda q: q.update(spindel=dict(art="analog", max=24000, drehzahl_erreicht=S(13)))); probe("kein Referenzschalter an Y", lambda q: q["achsen"]["y"].pop("referenz")); probe("Endschalter Schließer", lambda q: q["achsen"]["x"]["min"].update(kontakt="schliesser")); probe("Pulszeiten wie Treibervorgabe", lambda q: [x.update(antrieb=dict(A, puls_ns=163800, pause_ns=163800)) for x in q["achsen"].values()]); sys.exit()
g = Gegenstelle(); hal_text, _ = erzeuge(P); (g.ordner / "generat.hal").write_text(hal_text); pre = KARTEN[board]["prefix"]; stell = g.ordner / "stellwerk.json"
nur_treiber = [z for z in hal_text.split("\n") if z.startswith(("loadrt hostmot2", "loadrt hm2_eth", f"addf {pre}."))]   # nur das, was echte Hardware braucht, ersetzt die Attrappe
(g.ordner / "mesa.hal").write_text(f"loadusr -Wn {pre} python3 {HIER}/karte.py {board} {stell}\n" + "\n".join(z for z in hal_text.split("\n") if z not in nur_treiber)); g.log("ersetzte Treiberzeilen:", len(nur_treiber), "von", hal_text.count("\n"))
t = open(g.ini).read(); t = re.sub(r"\[HAL\].*?(?=\n\[)", "[HAL]\nHALFILE = mesa.hal\n", t, flags=re.S); open(g.ini, "w").write(t)
schalter = {}
for i, (lo, hi, ref, d) in enumerate(((-4, 404, -1, -1), (-4, 304, -1, -1), (-124, 4, 1, 1))): schalter |= {str(1 + 4 * i): [i, lo, -1, "oeffner"], str(2 + 4 * i): [i, hi, 1, "oeffner"], str(3 + 4 * i): [i, ref, d, "oeffner"]}
cfg = {"schalter": schalter, "fest": {"0": True, "4": True, "8": True, "12": True, "13": False}}
def stelle(**k): cfg.update(k); stell.write_text(json.dumps(cfg)); time.sleep(0.05)
stelle(); g.start(); g.log(f"{board}: Generat geladen, bereit nach {g.startdauer:.1f} s, Zustand {g.status.get('taetigkeit') or g.warte(lambda s: True, 2) and g.status['taetigkeit']}"); g.bereit_machen()
g.ist = lambda i, alt=g.ist: (alt(i) if g.beobachter is None else None, __import__("hal").get_value(f"{pre}.stepgen.{i:02d}.position-fb"))[1]
meld = lambda n: [m["text"] for m in g.meldungen[n:] if m["art"] in ("fehler", "stoerung", "ausfall")][:3]
def ein():
    if g.status["taetigkeit"] != "bereit": g.sende("ein", zeige=False); g.warte(lambda s: s["taetigkeit"] == "bereit", 5)
def fahrt(name, stoere, heile):
    g.mdi("G53 G0 X50 Y50 Z-10"); g.programm("p.ngc", "G21 G90\nG1 X300 Y200 F1500\nM2\n"); n = len(g.meldungen); g.sende("start", zeige=False); assert g.warte(lambda s: s["pos"][0] > 70, 5), (name, g.status, g.meldungen[-3:]); stoere(); dt, w = g.messe_stillstand(0, 5); time.sleep(0.3)
    g.log(f"{name}: " + (f"alle Achsen stehen nach {dt * 1000:.0f} ms, {w:.1f} mm" if dt is not None else "FÄHRT WEITER"), "| Zustand", g.status["taetigkeit"], g.status["programm"]["zustand"], meld(n)); heile(); time.sleep(0.2); ein()
g.programm("s.ngc", "G21 G90\nM3 S12000\nG1 X60 F1500\nM5\nM2\n"); g.sende("start", zeige=False); time.sleep(1.5); x0 = g.ist(0); aus = g.hal(f"{pre}.7i76.0.0.spinena" if KARTEN[board]["analog"] else f"{pre}.ssr.00.out-00"); soll = g.hal(f"{pre}.7i76.0.0.spinout") if KARTEN[board]["analog"] else g.hal(f"{pre}.stepgen.03.velocity-cmd") * 60; time.sleep(0.5); steht = abs(g.ist(0) - x0) < 1e-4; stelle(fest={**cfg["fest"], "13": True}); time.sleep(0.4)
g.log(f"Vorschub wartet auf 'Drehzahl erreicht': {steht}, danach fährt er: {abs(g.ist(0) - x0) > 1}; Spindelfreigabe {aus}, Sollwert {soll:.0f} U/min"); g.warte(lambda s: s["taetigkeit"] == "bereit", 10)
f = cfg["fest"]
fahrt("Störung am Antrieb Y", lambda: stelle(fest={**f, "8": False}), lambda: stelle(fest={**f, "8": True})); fahrt("Watchdog der Karte", lambda: stelle(watchdog=True), lambda: (stelle(watchdog=False), subprocess.run(["halcmd", "sets", "karte-watchdog", "0"]))); fahrt("Pakete verloren", lambda: stelle(pakete=True), lambda: stelle(pakete=False)); fahrt("Draht am Endschalter Y ab", lambda: stelle(draht_ab=[5]), lambda: stelle(draht_ab=[])); fahrt("Draht an der Not-Aus-Rückmeldung ab", lambda: stelle(draht_ab=[0]), lambda: stelle(draht_ab=[]))
g.mdi("G53 G0 X20 Y20 Z-20"); z0 = g.ist(2); g.programm("d.ngc", "G21 G90\nM3 S3000\nG0 Z-60\nG1 X60 F1500\nM2\n"); g.sende("start", probelauf=True, zeige=False); g.warte(lambda s: s["probelauf"], 5); z = []
while g.status["taetigkeit"] != "bereit": z.append(g.ist(2)); time.sleep(0.01)
g.log(f"Probelauf an der Karte: Z-Schritte während des Laufs {max(z) - min(z):.6f} mm, Ende {g.status['programm']['zustand']}"); g.stop()
