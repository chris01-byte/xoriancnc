"""Antastrechnung von Hand nachgeprüft: Z-Fläche und Außenecke mit einem geometrisch richtigen Taster (Kugelradius 2 mm)."""
import asyncio, sys
from pathlib import Path
from config.profile import load_profile
from core.probe import ProbeRequest, run_probe_cycle
prof = load_profile(Path("profiles/sim.toml")).probe; r = prof.tip_diameter_mm / 2
class Welt:
    """Werkstück: Quader x>=100, y>=100, Oberkante z=-50. Kugelmittelpunkt = (x, y, z+r); z zählt an der Kugelunterseite."""
    def __init__(s, x, y, z): s.p = {"x": x, "y": y, "z": z}; s.weg = []
    def probe_signal_active(s): return False
    def probe_contact_may_block(s): return False
    def probe_limit_active(s): return False
    def probe_position(s): return s.p
    def probe_abort(s): pass
    def beruehrt(s, q):
        dx = max(100 - q["x"], 0); dy = max(100 - q["y"], 0); dz = max(q["z"] + r - (-50), 0); return dx * dx + dy * dy + dz * dz <= r * r + 1e-9
    def probe_contact(s, kind, axis, direction, dist, feed):
        d = 0.0; v = 1 if direction == "plus" else -1; q = dict(s.p)
        while d < dist:
            if s.beruehrt(q): s.p = q; s.weg.append((axis, direction, "Kontakt", round(q[axis], 2))); return q[axis]
            q[axis] += v * 0.01; d += 0.01
        s.p = q; s.weg.append((axis, direction, "kein Kontakt", round(q[axis], 2))); return None
    def probe_retract(s, axis, direction, dist): s.p = dict(s.p); s.p[axis] += -dist if direction == "plus" else dist
def lauf(titel, w, req, soll): e = asyncio.run(run_probe_cycle(w, prof, req, lambda: False)); print(f"{titel}: {e.outcome} {({k: round(v, 2) for k, v in e.wcs_values.items()})} | Soll {soll} | Weg {w.weg}")
lauf("Kante X+ (linke Seite)", Welt(80, 150, -60), ProbeRequest("edge", "g54", axis="x", direction="plus"), {"x": 100})
lauf("Fläche Z- (Oberkante)", Welt(150, 150, -40), ProbeRequest("edge", "g54", axis="z", direction="minus"), {"z": -50})
for dy in ("plus", "minus"): lauf(f"Außenecke links unten, X+ dann Y {dy}, Start neben der linken Seite", Welt(80, 110, -60), ProbeRequest("corner", "g54", x_direction="plus", y_direction=dy), {"x": 100, "y": 100})
