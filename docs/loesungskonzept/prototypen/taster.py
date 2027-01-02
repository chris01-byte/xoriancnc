#!/usr/bin/env python3
"""Tastermodell im HAL (nur Prüfstand): bildet Quader, Bohrung und Messtaster nach und setzt motion.probe-input.

Lage in Maschinenkoordinaten der Tastspitze: Quader X 100..160, Y 80..120, Oberkante -100; Platte mit
Bohrung um (250, 200), Radius 20, Oberkante -100; Messtaster bei (350, 250), Oberkante -110.
"""
import math, time
import hal

h = hal.component("taster")
for n in ("x", "y", "z", "laenge", "radius"): h.newpin(n, hal.HAL_FLOAT, hal.HAL_IN)
h.newpin("kontakt", hal.HAL_BIT, hal.HAL_OUT); h.newpin("zyklen", hal.HAL_U32, hal.HAL_OUT); h.ready()


def beruehrt(x, y, unten, r):
    """Kugel mit Mittelpunkt (x, y, unten + r) gegen die Körper; r = 0 ist ein Werkzeug."""
    m = unten + r
    dx, dy, dz = max(100 - x, 0, x - 160), max(80 - y, 0, y - 120), max(m + 100, 0)
    if math.sqrt(dx * dx + dy * dy + dz * dz) <= r + 1e-9: return True
    a = math.hypot(x - 250, y - 200)
    if 25 < a + 25 and abs(x - 250) < 40 and abs(y - 200) < 40 and m < -100 and a + r >= 20: return True
    return math.hypot(x - 350, y - 250) < 10 and unten <= -110


while True:
    h["kontakt"] = beruehrt(h["x"], h["y"], h["z"] - h["laenge"], h["radius"]); h["zyklen"] = (h["zyklen"] + 1) & 0xFFFFFFFF
    time.sleep(0.0005)
