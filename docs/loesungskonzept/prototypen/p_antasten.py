"""P7: Antasten ohne Blockade gegen einen im HAL nachgebildeten Taster: alle Richtungen, Zyklen, Nullpunkte, Abbruch."""
from gegenstelle import *
EXTRA = f"""
loadusr -Wn taster python3 {HIER}/taster.py
net J0:pos-fb => taster.x
net J1:pos-fb => taster.y
net J2:pos-fb => taster.z
net taster-kontakt taster.kontakt => motion.probe-input
setp taster.laenge 40
setp taster.radius 2
"""
teil = sys.argv[1]; g = Gegenstelle(hal_extra=EXTRA).start(); g.bereit_machen()
def hin(x, y, spitze): assert g.mdi("G53 G0 Z0") == "ok"; g.mdi(f"G53 G0 X{x} Y{y}"); g.mdi(f"G53 G0 Z{spitze + 40}")
def miss(name, soll, start=None, **k):
    n = len(g.meldungen); lue = []; t = time.monotonic(); r = g.sende("antasten", zeige=False, schnell=600, fein=30, **k); assert r == "ok", r; x0 = [g.ist(i) for i in range(3)]; weg = 0
    g.warte(lambda s: s["taetigkeit"] == "antasten", 1)
    while g.status["taetigkeit"] == "antasten": lue.append(time.monotonic() - g.t_status); weg = max(weg, max(abs(g.ist(i) - x0[i]) for i in range(3))); time.sleep(0.01)
    time.sleep(0.05); m = [m for m in g.meldungen[n:] if m["art"] in ("messung", "stoerung", "fehler")]; w = m[-1].get("werte") if m else None
    fehler = None if not w or not isinstance(soll, dict) else max(abs(w[a] - soll[a]) for a in soll)
    gut = fehler is not None and fehler <= 0.01 if isinstance(soll, dict) else bool(m) and soll in m[-1]["text"]
    g.log(f"{'OK    ' if gut else 'FALSCH'} {name}: {w or [x['text'] for x in m]}" + (f", größte Abweichung {fehler:.4f} mm" if fehler is not None else f" (erwartet: {soll})") + f", Dauer {time.monotonic() - t:.1f} s, längste Statuslücke {max(lue, default=0) * 1000:.0f} ms")
if teil == "kanten":
    hin(85, 100, -105); miss("Kante X+", {"x": 100}, zyklus="kante", achse="x", richtung=1); hin(175, 100, -105); miss("Kante X-", {"x": 160}, zyklus="kante", achse="x", richtung=-1)
    g.sende("mdi", zeile=["G10 L2 P2 X33 Y-12 Z5", "G55", "G92 X5 Y7"], zeige=False); g.warte(lambda s: s["taetigkeit"] != "bereit", 1); g.warte(lambda s: s["taetigkeit"] == "bereit")
    hin(130, 65, -105); miss("Kante Y+ mit G55 und G92 aktiv", {"y": 80}, zyklus="kante", achse="y", richtung=1); hin(130, 135, -105); miss("Kante Y- mit G55 und G92 aktiv", {"y": 120}, zyklus="kante", achse="y", richtung=-1)
    g.mdi("G92.1"); g.mdi("G54"); hin(130, 100, -90); miss("Oberkante Z-", {"z": -60}, zyklus="kante", achse="z", richtung=-1)
if teil == "zyklen":
    hin(94, 95, -105); miss("Außenecke links unten", {"x": 100, "y": 80}, zyklus="aussenecke", sx=1, sy=1); hin(166, 105, -105); miss("Außenecke rechts oben", {"x": 160, "y": 120}, zyklus="aussenecke", sx=-1, sy=-1)
if teil == "bohrung":
    hin(253, 197, -105); miss("Bohrung, 3 mm neben der Mitte begonnen", {"x": 250, "y": 200}, zyklus="bohrung")
if teil == "laenge":
    import hal; g.ist(0)
    for l in (30.0, 45.0): subprocess.run(["halcmd", "setp", "taster.laenge", str(l)]); subprocess.run(["halcmd", "setp", "taster.radius", "0"]); g.mdi("G53 G0 Z-10"); g.mdi("G53 G0 X20 Y30"); miss(f"Werkzeuglänge {l:.0f} mm, Start weit neben dem Messtaster", {"laenge": l}, zyklus="laenge", x=350.0, y=250.0, bezug=-110.0)
if teil == "abbruch":
    hin(60, 20, -105); miss("kein Werkstück im Suchweg", "kein Kontakt", zyklus="kante", achse="x", richtung=1); g.log("       danach:", g.status["taetigkeit"])
    hin(60, 20, -105); g.sende("antasten", zyklus="kante", achse="x", richtung=1, zeige=False); time.sleep(3); g.sende("stopp"); dt, w = g.messe_stillstand(0); g.warte(lambda s: s["taetigkeit"] == "bereit", 2); g.log(f"       Abbruch: Stillstand nach {dt * 1000:.0f} ms, {w:.2f} mm, Zustand {g.status['taetigkeit']}")
    g.mdi("G53 G0 Z0"); g.mdi("G53 G0 X130 Y100"); g.mdi("G53 G1 Z-60.1 F600"); miss("Taster schon ausgelöst", "schon ausgelöst", zyklus="kante", achse="x", richtung=1)
    g.mdi("G53 G0 Z0"); g.log("       G90/G21 noch aktiv, Schritt möglich:", g.sende("schritt", achse="x", mm=1.0, v=5, zeige=False))
g.stop()
