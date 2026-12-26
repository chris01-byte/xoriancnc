#!/usr/bin/env python3
"""Attrappe einer Mesa-Karte. Bietet genau die Pins an, die die echte Karte laut Handbuch hat, und bildet Achsen und Schalter nach."""
import json, os, sys, time
import hal
from karten import KARTEN, alle_pins

board, stellwerk = sys.argv[1], sys.argv[2]; k = KARTEN[board]; h = hal.component(k["prefix"])
TYP = {"bit": hal.HAL_BIT, "float": hal.HAL_FLOAT, "u32": hal.HAL_U32, "s32": hal.HAL_S32}
for n, (t, r) in alle_pins(board).items():
    h.newparam(n, TYP[t], hal.HAL_RW) if r == "param" else h.newpin(n, TYP[t], {"ein": hal.HAL_IN, "aus": hal.HAL_OUT, "beide": hal.HAL_IO}[r])
h.ready(); zeit = 0; cfg = {}; lage = [50.0, 60.0, -40.0]; alt = [0.0] * 3; t0 = time.monotonic()
while True:
    m = os.stat(stellwerk).st_mtime_ns
    if m != zeit:
        try: cfg = json.load(open(stellwerk)); zeit = m
        except ValueError: pass
    for i in range(3):
        s = f"stepgen.{i:02d}."; grenze = 1e9 / max(1, h[s + "steplen"] + h[s + "stepspace"]) / max(1e-9, abs(h[s + "position-scale"])); t = time.monotonic()
        if h[s + "enable"] and not h["watchdog.has_bit"]:
            d = h[s + "position-cmd"] - h[s + "position-fb"]; d = max(-grenze * 0.01, min(grenze * 0.01, d)); h[s + "position-fb"] += d; lage[i] += d
    ein = {}
    for n, w in cfg.get("schalter", {}).items():               # Eingang: [Achse, Lage, Richtung, Kontakt]
        a, wo, richtung, kontakt = w; gedrueckt = (lage[a] - wo) * richtung >= 0 or int(n) in cfg.get("betaetigt", []); ein[int(n)] = gedrueckt != (kontakt == "oeffner")
    for n, w in cfg.get("fest", {}).items(): ein[int(n)] = w
    for n in cfg.get("draht_ab", []): ein[n] = False
    for n in range(k["eingaenge"]): h[k["ein"].format(n, "")] = ein.get(n, False); h[k["ein"].format(n, "-not")] = not ein.get(n, False)
    if cfg.get("watchdog"): h["watchdog.has_bit"] = True
    h["packet-error-exceeded"] = bool(cfg.get("pakete")); time.sleep(0.001)
