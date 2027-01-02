"""P15: Fortschritt und Restzeit aus der Bewegungsliste der Vorschau. Stimmt das auch bei Schleifen und Unterprogrammen?"""
from gegenstelle import *
from core.preview import LinuxCncPreviewInterpreter
import math
V_EIL, A = {"xy": 50.0, "z": 25.0}, 200.0
P = {"Schleife 12-fach": "G21 G90 G64 P0.05\nF3000\nG0 X20 Y20\n#1 = 0\no100 while [#1 LT 12]\nG1 X60\nG1 Y40\nG1 X20\nG1 Y20\n#1 = [#1 + 1]\no100 endwhile\nG0 X0 Y0\nM2\n",
     "Unterprogramm und Bögen": "G21 G90 G64 P0.05\no200 sub\nG91\nG1 X10 F1200\nG2 X10 Y0 I5 J0\nG1 Y6\nG90\no200 endsub\nG0 X10 Y10\no101 repeat [4]\no200 call\no101 endrepeat\nG4 P1\nG1 X0 Y0 F2000\nM2\n"}
def dauer(m, naechste):
    """Zeit einer Bewegung: Weg durch Vorschub, dazu Brems- und Anfahrzeit, wenn die Richtung danach stark wechselt."""
    q = m.points_mm; l = sum(math.dist(a, b) for a, b in zip(q, q[1:])); v = (V_EIL["xy"] if m.motion != "feed" else m.feed_rate_mm_min / 60) or 1.0
    if l == 0: return 0.0, 0.0
    ecke = True
    if naechste is not None and len(naechste.points_mm) > 1 and len(q) > 1:
        a, b = [q[-1][i] - q[-2][i] for i in range(3)], [naechste.points_mm[1][i] - naechste.points_mm[0][i] for i in range(3)]; n = math.hypot(*a) * math.hypot(*b); ecke = n == 0 or sum(x * y for x, y in zip(a, b)) / n < 0.8
    return (l / v + (v / A if ecke else 0) if l > v * v / A else 2 * math.sqrt(l / A)), l
g = Gegenstelle().start(); g.bereit_machen(z=-5); import linuxcnc; s = linuxcnc.stat()
for name, text in P.items():
    g.programm("r.ngc", text); moves = [m for m in LinuxCncPreviewInterpreter().render(g.ordner / "r.ngc", 0.05).moves if len(m.points_mm) > 1]; zl = [dauer(m, moves[i + 1] if i + 1 < len(moves) else None) for i, m in enumerate(moves)]; rest = [0.0]
    for z, _ in reversed(zl): rest.append(rest[-1] + z)
    rest = rest[::-1]; i = 0; proben = []; g.sende("start", zeige=False); g.warte(lambda st: st["taetigkeit"] == "programm", 2); t0 = time.monotonic()
    while g.status["taetigkeit"] == "programm":
        s.poll(); zeile = s.motion_line
        if zeile and moves[i].line != zeile:
            for j in range(i + 1, min(i + 200, len(moves))):
                if moves[j].line == zeile: i = j; break
        l = zl[i][1]; offen = min(1.0, s.distance_to_go / l) if l else 0; proben.append((time.monotonic() - t0, rest[i + 1] + zl[i][0] * offen)); time.sleep(0.02)
    ende = proben[-1][0]; gesamt = rest[0]; fehler = [abs((ende - t) - r) for t, r in proben if t > 0.3]; rueck = max((b - a for (_, a), (_, b) in zip(proben, proben[1:])), default=0)
    g.log(f"{name}: {len(moves)} Bewegungen, vorhergesagt {gesamt:.1f} s, wirklich {ende:.1f} s; Restzeit höchstens {max(fehler):.1f} s daneben ({100 * max(fehler) / ende:.0f} %), größter Rücksprung {rueck:.2f} s, Zeiger am Ende {i + 1}/{len(moves)}")
g.stop()
