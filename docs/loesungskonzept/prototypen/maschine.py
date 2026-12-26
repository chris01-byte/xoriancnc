#!/usr/bin/env python3
"""Prototyp des Maschinenprozesses (kein Produktivcode).

LinuxCNC startet dieses Programm als [DISPLAY]DISPLAY, also erst, wenn NML, HAL und Echtzeitteil
stehen. Es ist der einzige Teilnehmer, der mit LinuxCNC spricht. Endet es, räumt das Startskript auf.
Regeln: ein Takt von 20 ms, kein wait_complete(), jeder Ablauf ist ein Generator, der je Takt einen
Schritt macht. Das Lebenszeichen für den HAL-Watchdog entsteht nur, wenn der ganze Takt gesund war.
"""
import json, os, selectors, signal, socket, sys, time

import hal
import linuxcnc

TAKT = 0.02
TOTMANN = float(os.environ.get("XORIAN_TOTMANN", "0.5"))
ACHSEN = "xyz"
RUF = os.environ.get("XORIAN_RUF") != "aus"                # nur für p_ruf.py abschaltbar
TAUB = set(filter(None, os.environ.get("XORIAN_TAUB", "").split(",")))   # nur für p_leiter.py: diese Befehle bleiben wirkungslos
GEN = linuxcnc


class Stoerung(Exception):
    """Ein Ablauf ist gescheitert; der Text geht an den Bediener."""


class Maschine:
    def __init__(self, ini):
        self.ini = ini
        self.c, self.s, self.e = linuxcnc.command(), linuxcnc.stat(), linuxcnc.error_channel()
        self.h = hal.component("xorian")
        for name in ("heartbeat", "watchdog-enable", "tool-changed", "dry-run"):
            self.h.newpin(name, hal.HAL_BIT, hal.HAL_OUT)
        for name in ("motion-ok", "tool-change", "z-locked"):
            self.h.newpin(name, hal.HAL_BIT, hal.HAL_IN)
        self.h.newpin("tool-number", hal.HAL_S32, hal.HAL_IN)
        self.h.ready()
        for name in ("heartbeat", "watchdog-enable", "tool-changed", "dry-run", "motion-ok", "tool-change", "z-locked", "tool-number"):
            hal.connect(f"xorian.{name}", f"xorian-{name}")
        self.leases = {}            # Achse -> Ablaufzeit des Totmanns
        self.ablauf = None          # laufender Generator
        self.ablauf_name = None
        self.programm = {"zustand": "keins", "name": None}
        self.stopp_grund = None     # warum ein Lauf endet: bediener / stoerung / None (regulär)
        self.meldungen = []
        self.ausfall = None
        self.pids = {}
        self.takt_max = 0.0
        self.ruhig_seit = None
        self.letzter_ruf = 0.0
        self.z_halt = 0.0

    # ---- Überwachung -----------------------------------------------------------------------------
    def finde_prozesse(self):
        """Merkt sich die Prozesse dieser Instanz als pidfd: meldet Ende sofort, auch als Zombie."""
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                name = open(f"/proc/{pid}/comm").read().strip()
            except OSError:
                continue
            if name in ("milltask", "io", "linuxcncsvr", "rtapi_app") and name not in self.pids:
                # linuxcncsvr teilt sich beim Start: der Elternteil bleibt kurz als Zombie stehen
                if open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] != "Z":
                    self.pids[name] = os.pidfd_open(int(pid))
        return {"milltask", "io", "linuxcncsvr", "rtapi_app"} <= set(self.pids)

    def pruefe_prozesse(self):
        sel = selectors.DefaultSelector()
        for name, fd in self.pids.items():
            sel.register(fd, selectors.EVENT_READ, name)
        tot = [k.data for k, _ in sel.select(0)]
        sel.close()
        return tot

    # ---- Zustand aus echten Signalen ---------------------------------------------------------------
    def bewegung(self):
        """True, solange irgendetwas fährt, wartet oder noch in der Warteschlange steht."""
        s = self.s
        return (any(j["homing"] for j in s.joint[:3]) or not s.inpos or s.queue > 0
                or any(abs(j["velocity"]) > 1e-6 for j in s.joint[:3]))

    def lauf_aktiv(self):
        s = self.s
        return (s.interp_state != GEN.INTERP_IDLE or s.exec_state != GEN.EXEC_DONE or self.bewegung())

    def taetigkeit(self):
        """Was tut die Maschine gerade? Genau eine Antwort, 'bereit' nur mit Beweis."""
        s = self.s
        if self.ausfall:
            return "ausgefallen"
        if s.task_state == GEN.STATE_ESTOP:
            return "not_aus"
        if s.task_state != GEN.STATE_ON:
            return "aus"
        if self.h["tool-change"]:
            return "werkzeugwechsel"
        if any(j["homing"] for j in s.joint[:3]) or self.ablauf_name == "referenz":
            return "referenzfahrt"
        if self.leases:
            return "joggen"
        if self.ablauf_name == "antasten":
            return "antasten"
        if self.ablauf_name in ("start", "aufraeumen") or self.programm["zustand"] in ("laeuft", "pausiert"):   # 'bereit' erst, wenn das Ende festgestellt ist
            steht = not any(abs(j["velocity"]) > 1e-6 for j in s.joint[:3])
            if steht and (s.paused or s.task_paused or s.interp_state == GEN.INTERP_PAUSED):
                return "programm_pausiert"                  # erst, wenn die Achsen wirklich stehen
            return "programm"
        if self.lauf_aktiv() or self.ablauf is not None:
            return "faehrt"
        return "bereit"

    def referenziert(self):
        return [bool(h) for h in self.s.homed[:3]]

    # ---- Halten: jede Stufe wird überprüft, die nächste kommt von allein ---------------------------------
    def befehl(self, name, tun, *args):
        """Sendet einen Haltebefehl. Ein Fehler dabei ist kein Grund aufzuhören, sondern einer für die nächste Stufe."""
        if name in TAUB: return
        try: tun(*args)
        except linuxcnc.error as f: self.melde("stoerung", f"{name}: {f}")

    def beende_jog(self, achsen):
        for a in achsen:
            self.leases.pop(a, None); self.befehl("jog_stop", self.c.jog, GEN.JOG_STOP, False, ACHSEN.index(a))
        if self.ablauf is None: self.starte("auslauf", self.a_auslauf(achsen))

    def a_auslauf(self, achsen):
        """Stufe 1 prüfen: steht die Achse nach 0,2 s nicht, wird alles abgebrochen."""
        ende = time.monotonic() + 0.2
        while any(abs(self.s.joint[ACHSEN.index(a)]["velocity"]) > 1e-6 for a in achsen if a not in self.leases):
            if time.monotonic() > ende:
                self.melde("stoerung", "Stopp-Stufe jog_stop wirkt nicht"); yield from self.a_stopp("stoerung"); return
            yield

    # ---- Abläufe -----------------------------------------------------------------------------------
    def warte(self, bedingung, frist, text):
        ende = time.monotonic() + frist
        while not bedingung():
            if time.monotonic() > ende:
                raise Stoerung(text)
            yield

    def modus(self, m):
        if self.s.task_mode != m:
            self.c.mode(m)
            yield from self.warte(lambda: self.s.task_mode == m, 1.0, "Betriebsart wechselt nicht")

    def starte(self, name, gen):
        self.ablauf_name, self.ablauf = name, gen

    def a_ein(self):
        self.c.state(GEN.STATE_ESTOP_RESET)
        yield from self.warte(lambda: self.s.task_state != GEN.STATE_ESTOP, 1.0, "Not-Aus steht noch an")
        # Wachhund scharf schalten: steigende Flanke, während das Lebenszeichen läuft
        self.h["watchdog-enable"] = False
        yield; yield
        self.h["watchdog-enable"] = True
        yield from self.warte(lambda: self.h["motion-ok"], 0.5, "HAL-Watchdog gibt nicht frei")
        self.c.state(GEN.STATE_ON)
        yield from self.warte(lambda: self.s.task_state == GEN.STATE_ON, 1.0, "Maschine schaltet nicht ein")
        yield from self.modus(GEN.MODE_MANUAL)
        yield from self.a_loesen()

    def a_referenz(self, achse):
        yield from self.modus(GEN.MODE_MANUAL)
        self.c.teleop_enable(0)
        yield from self.warte(lambda: self.s.motion_mode == GEN.TRAJ_MODE_FREE, 1.0, "Gelenkbetrieb nicht erreicht")
        self.c.home(-1 if achse == "alle" else ACHSEN.index(achse))
        soll = range(3) if achse == "alle" else [ACHSEN.index(achse)]
        yield from self.warte(lambda: any(j["homing"] for j in self.s.joint[:3]), 1.0, "Referenzfahrt beginnt nicht")
        ende, still = time.monotonic() + 120, None             # zwischen zwei Achsgruppen steht kurz alles still: erst nach 0,5 s aufgeben
        while any(j["homing"] for j in self.s.joint[:3]) or not all(self.s.homed[i] for i in soll):
            still = None if any(j["homing"] for j in self.s.joint[:3]) else still or time.monotonic()
            if time.monotonic() > ende or (still and time.monotonic() - still > 0.5) or self.s.task_state != GEN.STATE_ON:
                raise Stoerung("Referenzfahrt nicht vollständig")
            yield

    def a_einricht_schritt(self, i, v, mm):
        yield from self.modus(GEN.MODE_MANUAL)
        if self.s.motion_mode != GEN.TRAJ_MODE_FREE:
            self.c.teleop_enable(0); yield from self.warte(lambda: self.s.motion_mode == GEN.TRAJ_MODE_FREE, 1.0, "Gelenkbetrieb nicht erreicht")
        self.c.jog(GEN.JOG_INCREMENT, True, i, v if mm > 0 else -v, abs(mm)); yield; yield
        yield from self.warte(lambda: not self.bewegung(), 10.0, "Schritt endet nicht")

    def a_mdi(self, zeilen):
        yield from self.modus(GEN.MODE_MDI)
        for z in zeilen:
            self.fehler_seit = len(self.meldungen)
            self.c.mdi(z)
            yield; yield
            yield from self.warte(lambda: not self.lauf_aktiv(), 600.0, "Bewegung endet nicht")
            if self.neuer_fehler():
                raise Stoerung(f"LinuxCNC lehnt ab: {z}")
        yield from self.modus(GEN.MODE_MANUAL)

    def a_loesen(self):
        """Probelauf beenden: Spindelbefehl löschen, die gedachte Z-Achse zur wirklichen zurückholen, Sperre lösen lassen."""
        if not self.h["z-locked"]: return
        yield from self.modus(GEN.MODE_MDI)
        yield from self.fahre("M5")
        yield from self.fahre(f"G21 G90 G49 G53 G0 Z{self.z_halt:.6f}")
        self.h["dry-run"] = False
        yield from self.warte(lambda: not self.h["z-locked"], 1.0, "Z bleibt gesperrt: Soll und Ist stimmen nicht überein")
        yield from self.modus(GEN.MODE_MANUAL)

    def a_probelauf(self):
        """Z ganz nach oben, im HAL festhalten, dann das Programm unverändert laufen lassen."""
        self.stopp_grund = None
        yield from self.modus(GEN.MODE_MDI)
        self.z_halt = self.s.axis[2]["max_position_limit"]
        yield from self.fahre(f"G21 G90 G53 G0 Z{self.z_halt:.6f}")
        self.h["dry-run"] = True
        yield from self.warte(lambda: self.h["z-locked"], 0.5, "Z-Sperre greift nicht")
        yield from self.a_start()

    def a_start(self):
        self.stopp_grund = None
        yield from self.modus(GEN.MODE_AUTO)
        self.c.auto(GEN.AUTO_RUN, 0)
        self.programm["zustand"] = "laeuft"
        yield from self.warte(self.lauf_aktiv, 1.0, "Programm startet nicht")

    def a_stopp(self, grund, aus=False):
        """Stopp-Leiter: abbrechen, ausschalten, Lebenszeichen einstellen. Fertig erst, wenn alles steht (und bei 'aus' die Maschine aus ist)."""
        self.stopp_grund = self.stopp_grund or grund
        for a in list(self.leases):
            self.befehl("jog_stop", self.c.jog, GEN.JOG_STOP, False, ACHSEN.index(a))
        self.leases.clear()
        stufen = [("abbrechen", lambda: self.befehl("abort", self.c.abort)), ("ausschalten", lambda: self.befehl("aus", self.c.state, GEN.STATE_OFF)), ("lebenszeichen", self.falle_aus)]
        for stufe, tun in stufen[1:] if aus else stufen:
            tun()
            ende = time.monotonic() + 0.4
            while time.monotonic() < ende:
                yield
                if not self.lauf_aktiv() and not (aus and self.s.task_state == GEN.STATE_ON):
                    return
            self.melde("stoerung", f"Stopp-Stufe {stufe} wirkt nicht")

    def falle_aus(self):
        self.ausfall = "Stopp wirkungslos"

    def ablauf_schritt(self):
        if self.ablauf is None:
            return
        try:
            next(self.ablauf)
        except StopIteration:
            self.ablauf = self.ablauf_name = None
        except Stoerung as f:
            self.ablauf = self.ablauf_name = None
            self.melde("stoerung", str(f))

    def a_aufraeumen(self):
        yield from self.a_loesen()
        yield from self.modus(GEN.MODE_MANUAL)

    # ---- Programmende -------------------------------------------------------------------------------
    def verfolge_programm(self):
        if self.programm["zustand"] not in ("laeuft", "pausiert"):
            return
        s = self.s
        if s.task_state != GEN.STATE_ON:
            self.stopp_grund = self.stopp_grund or "stoerung"
        aktiv = s.task_mode == GEN.MODE_AUTO and s.task_state == GEN.STATE_ON and (self.lauf_aktiv() or self.ablauf_name == "start" or self.h["tool-change"])
        if aktiv:
            self.ruhig_seit = None
            self.programm["zustand"] = "pausiert" if self.taetigkeit() == "programm_pausiert" else "laeuft"
            return
        self.ruhig_seit = self.ruhig_seit or time.monotonic()
        if time.monotonic() - self.ruhig_seit < 0.06:      # drei ruhige Takte als Beweis
            return
        self.ruhig_seit = None
        ende = {None: "beendet", "bediener": "abgebrochen", "stoerung": "gestoert"}[self.stopp_grund]
        self.programm["zustand"] = ende
        self.melde(ende, f"Programm {self.programm['name']}: {ende}, Zeile {s.motion_line}")
        if s.task_state == GEN.STATE_ON and self.ablauf is None:
            self.starte("aufraeumen", self.a_aufraeumen())

    # ---- Meldungen ------------------------------------------------------------------------------------
    def melde(self, art, text):
        self.meldungen.append({"t": round(time.monotonic(), 3), "art": art, "text": text})

    def lies_meldungen(self):
        while (m := self.e.poll()) is not None:
            art = {GEN.NML_ERROR: "fehler", GEN.OPERATOR_ERROR: "fehler", GEN.NML_TEXT: "hinweis", GEN.OPERATOR_TEXT: "hinweis", GEN.NML_DISPLAY: "anzeige", GEN.OPERATOR_DISPLAY: "anzeige"}.get(m[0], "fehler")
            self.melde(art, m[1])
            if art == "fehler" and self.programm["zustand"] in ("laeuft", "pausiert"):
                self.stopp_grund = self.stopp_grund or "stoerung"

    def neuer_fehler(self):
        return any(m["art"] == "fehler" for m in self.meldungen[self.fehler_seit:])

    # ---- Kommandos --------------------------------------------------------------------------------------
    def kommando(self, k):
        """Prüft gegen den bewiesenen Zustand. Stopp und Aus sind immer erlaubt."""
        a, t = k["a"], self.taetigkeit()
        if a == "stopp":
            self.starte("stopp", self.a_stopp("bediener")); return "ok"
        if a == "aus":
            self.starte("stopp", self.a_stopp("bediener", aus=True)); return "ok"
        if a == "jog_stop":
            if k["achse"] in self.leases: self.beende_jog([k["achse"]])
            return "ok"
        if t == "ausgefallen":
            return "ausgefallen"
        if a == "vorschub":
            self.c.feedrate(k["prozent"] / 100); return "ok"
        if a == "ein":
            if t not in ("not_aus", "aus"): return "schon_ein"
            self.starte("ein", self.a_ein()); return "ok"
        if a == "jog":
            if k["achse"] in self.leases:
                self.leases[k["achse"]] = time.monotonic() + TOTMANN; return "ok"
            if t not in ("bereit", "joggen"): return f"beschaeftigt:{t}"
            if not all(self.referenziert()): return "nicht_referenziert"
            if self.s.motion_mode != GEN.TRAJ_MODE_TELEOP: self.c.teleop_enable(1)
            self.leases[k["achse"]] = time.monotonic() + TOTMANN      # Frist zuerst: scheitert das Kommando, stoppt der Totmann trotzdem
            self.c.jog(GEN.JOG_CONTINUOUS, False, ACHSEN.index(k["achse"]), k["v"]); return "ok"
        if a == "weiter":
            if t != "programm_pausiert": return f"falscher_zustand:{t}"
            self.c.auto(GEN.AUTO_RESUME); return "ok"
        if a == "pause":
            if t != "programm": return f"falscher_zustand:{t}"
            self.c.auto(GEN.AUTO_PAUSE); return "ok"
        if a == "wechsel_fertig":
            if not self.h["tool-change"] or k.get("werkzeug") != self.h["tool-number"]: return "kein_wechsel_offen"
            self.starte("wechsel", self.a_wechsel()); return "ok"
        if t != "bereit":
            return f"beschaeftigt:{t}"
        if a == "referenz":
            self.starte("referenz", self.a_referenz(k["achse"])); return "ok"
        if a == "einricht_schritt":                            # Einrichtbetrieb: ein Gelenk, ohne Referenz, kurz und langsam
            if abs(k["mm"]) > 1.0 or k["v"] > 2.0: return "zu_weit_oder_zu_schnell"
            self.starte("einrichten", self.a_einricht_schritt(ACHSEN.index(k["achse"]), k["v"], k["mm"])); return "ok"
        if not all(self.referenziert()): return "nicht_referenziert"
        if a == "schritt":
            i = ACHSEN.index(k["achse"])
            if self.s.motion_mode != GEN.TRAJ_MODE_TELEOP: self.c.teleop_enable(1)
            self.c.jog(GEN.JOG_INCREMENT, False, i, k["v"], k["mm"]); self.starte("schritt", self.kurz()); return "ok"
        if a == "mdi":
            self.starte("mdi", self.a_mdi([k["zeile"]] if isinstance(k["zeile"], str) else k["zeile"])); return "ok"
        if a == "antasten":
            self.starte("antasten", self.a_antasten(k)); return "ok"
        if a == "laden":
            self.c.program_open(k["datei"]); self.programm = {"zustand": "geladen", "name": os.path.basename(k["datei"])}; self.starte("laden", self.kurz()); return "ok"
        if a == "start":
            if self.programm["zustand"] == "keins": return "kein_programm"
            self.starte("start", self.a_probelauf() if k.get("probelauf") else self.a_start()); return "ok"
        return "unbekannt"

    def kurz(self):
        yield; yield

    def a_wechsel(self):
        self.h["tool-changed"] = True
        yield from self.warte(lambda: not self.h["tool-change"], 1.0, "Wechsel wird nicht quittiert")
        self.h["tool-changed"] = False

    # ---- Antasten: jede Suchfahrt ist ein gewöhnlicher Ablauf, nichts wartet blockierend --------------------
    def ms(self, i): return self.s.actual_position[i]

    def programmkoordinate(self, i, maschine):
        """Maschinenkoordinate -> Koordinate im aktiven Nullpunktsystem, damit das Ziel absolut angegeben werden kann."""
        s = self.s
        return maschine - s.g5x_offset[i] - s.g92_offset[i] - s.tool_offset[i]

    def fahre(self, zeile, frist=120):
        self.fehler_seit = len(self.meldungen); self.c.mdi(zeile); yield; yield
        yield from self.warte(lambda: not self.lauf_aktiv(), frist, "Bewegung endet nicht")
        if self.neuer_fehler(): raise Stoerung(f"LinuxCNC lehnt ab: {zeile}")

    def suche(self, i, richtung, weg, vorschub):
        """Suchfahrt bis zum Kontakt. Ergebnis: Maschinenposition im Augenblick des Kontakts, nicht nach dem Abbremsen."""
        if self.s.probe_val: raise Stoerung("Taster ist schon ausgelöst")
        ziel = self.ms(i) + richtung * weg; j = self.s.axis[i]
        if not j["min_position_limit"] <= ziel <= j["max_position_limit"]: ziel = min(max(ziel, j["min_position_limit"]), j["max_position_limit"])
        yield from self.fahre(f"G21 G90 G94 G38.3 {ACHSEN[i].upper()}{self.programmkoordinate(i, ziel):.6f} F{vorschub:.3f}")
        if not self.s.probe_tripped: raise Stoerung("kein Kontakt innerhalb des Suchwegs")
        return self.s.probed_position[i]

    def schutzfahrt(self, **ziele):
        """Positionieren als Suchfahrt: löst der Taster dabei aus, ist etwas im Weg."""
        if self.s.probe_val: raise Stoerung("Taster ist schon ausgelöst")
        yield from self.fahre("G21 G90 G94 G38.3 " + " ".join(f"{a.upper()}{self.programmkoordinate(ACHSEN.index(a), z):.6f}" for a, z in ziele.items()) + " F1200")
        if self.s.probe_tripped: raise Stoerung("Hindernis beim Positionieren")

    def ab(self, i, wert):
        yield from self.fahre(f"G21 G90 G53 G0 {ACHSEN[i].upper()}{wert:.6f}")

    def kante(self, i, richtung, weg=50, abheben=2):
        grob = yield from self.suche(i, richtung, weg, self.schnell); yield from self.ab(i, grob - richtung * abheben)
        genau = yield from self.suche(i, richtung, 2 * abheben, self.fein); yield from self.ab(i, genau - richtung * abheben)
        return genau

    def a_antasten(self, k):
        self.schnell, self.fein = k.get("schnell", 120), k.get("fein", 30)
        yield from self.modus(GEN.MODE_MDI)
        if self.s.rotation_xy: raise Stoerung("Antasten bei gedrehtem Nullpunkt nicht möglich")
        z, r, erg, start = k["zyklus"], k.get("radius", 2.0), {}, [self.ms(i) for i in range(3)]
        if z == "kante":
            i, d = ACHSEN.index(k["achse"]), k["richtung"]; p = yield from self.kante(i, d); erg[k["achse"]] = p + d * r if i < 2 else p
        elif z == "aussenecke":                                # Start: neben der X-Fläche; sx, sy zeigen ins Werkstück
            sx, sy, frei, tief = k["sx"], k["sy"], k.get("frei", 25), k.get("tief", 15)
            p = yield from self.kante(0, sx); erg["x"] = p + sx * r
            yield from self.schutzfahrt(x=start[0]); yield from self.schutzfahrt(y=start[1] - sy * frei); yield from self.schutzfahrt(x=erg["x"] + sx * tief)
            p = yield from self.kante(1, sy); erg["y"] = p + sy * r
        elif z == "bohrung":
            for i in (0, 1):
                a = yield from self.kante(i, 1); yield from self.schutzfahrt(**{ACHSEN[i]: start[i]}); b = yield from self.kante(i, -1)
                erg[ACHSEN[i]] = (a + b) / 2; yield from self.schutzfahrt(**{ACHSEN[i]: erg[ACHSEN[i]]})
        elif z == "laenge":                                    # erst Z nach oben, dann über den Messtaster, dann suchen
            oben = self.s.axis[2]["max_position_limit"]; yield from self.ab(2, oben)
            yield from self.fahre(f"G21 G90 G53 G0 X{k['x']:.6f} Y{k['y']:.6f}"); p = yield from self.kante(2, -1, weg=k.get("weg", 110))
            erg["laenge"] = p - k["bezug"]; yield from self.ab(2, oben)
        yield from self.modus(GEN.MODE_MANUAL)
        self.meldungen.append({"t": time.monotonic(), "art": "messung", "text": z, "werte": {a: round(v, 4) for a, v in erg.items()}})

    # ---- Takt ----------------------------------------------------------------------------------------------
    def takt(self):
        tot = self.pruefe_prozesse()
        if tot and not self.ausfall:
            self.ausfall = "Prozess beendet: " + ", ".join(tot)
            self.leases.clear(); self.ablauf = self.ablauf_name = None
            if self.programm["zustand"] in ("laeuft", "pausiert"): self.programm["zustand"] = "gestoert"
            self.melde("ausfall", self.ausfall)
        if self.ausfall:
            return                                           # kein Lebenszeichen mehr -> HAL-Watchdog schaltet ab
        jetzt = time.monotonic()
        if jetzt - self.letzter_ruf > 0.2:                    # lebt milltask? Quittung bleibt aus -> dieser Takt hängt -> kein Lebenszeichen
            self.letzter_ruf = jetzt; RUF and self.c.set_optional_stop(self.s.optional_stop)
        self.s.poll()
        self.lies_meldungen()
        jetzt = time.monotonic()
        for a in [a for a, bis in self.leases.items() if jetzt > bis]:
            self.beende_jog([a]); self.melde("totmann", f"Achse {a} gestoppt")
        self.verfolge_programm()
        self.ablauf_schritt()
        self.h["heartbeat"] = not self.h["heartbeat"]

    def status(self):
        s = self.s
        return {"t": time.monotonic(), "taetigkeit": self.taetigkeit(), "programm": dict(self.programm), "pos": [round(p, 4) for p in s.actual_position[:3]],
                "referenziert": self.referenziert(), "motion_ok": bool(self.h["motion-ok"]), "probelauf": bool(self.h["z-locked"]), "ausfall": self.ausfall,
                "werkzeug_angefordert": int(self.h["tool-number"]) if self.h["tool-change"] else None, "roh": [s.task_state, s.task_mode, s.interp_state, s.exec_state, bool(s.inpos), s.queue, bool(s.paused)], "takt_max_ms": round(self.takt_max * 1000, 1)}


def main():
    ini = sys.argv[sys.argv.index("-ini") + 1]
    m = Maschine(ini)
    verbindung = socket.socket(socket.AF_UNIX); verbindung.connect(os.environ["XORIAN_SOCKET"]); verbindung.setblocking(False)
    puffer = b""
    ende = time.monotonic() + 10                             # Bereitschaft: Status ist lesbar und gehört zu DIESER Instanz
    while True:
        try:
            m.s.poll()
            if m.finde_prozesse() and m.s.ini_filename == ini and m.s.echo_serial_number >= 0 and m.s.g5x_index >= 1: break
        except linuxcnc.error: pass
        if time.monotonic() > ende: sys.exit(3)
        time.sleep(0.02)
    def sende(d):
        try: verbindung.sendall((json.dumps(d) + "\n").encode())
        except BlockingIOError: pass
    sende({"art": "bereit", "ini": ini, "pid": os.getpid()})
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    naechster, zaehler, gesendet, ende_um = time.monotonic(), 0, 0, None
    while True:
        beginn = time.monotonic()
        try:
            daten = verbindung.recv(65536)
            if not daten:                                    # Service ist weg: anhalten, geordnet enden
                if not m.ausfall: m.c.abort(); m.c.state(linuxcnc.STATE_OFF)
                return
            puffer += daten
        except BlockingIOError: pass
        while b"\n" in puffer:
            zeile, puffer = puffer.split(b"\n", 1); k = json.loads(zeile); t = time.monotonic()
            sende({"art": "antwort", "id": k["id"], "ergebnis": m.kommando(k), "ms": round((time.monotonic() - t) * 1000, 1)})
        m.takt()
        while gesendet < len(m.meldungen): sende({"art": "meldung", **m.meldungen[gesendet]}); gesendet += 1
        zaehler += 1
        if zaehler % 2 == 0: sende({"art": "status", **m.status()})
        if m.ausfall and m.pruefe_prozesse():                # Ausfall gemeldet, Rest geordnet beenden: LinuxCNC räumt auf
            ende_um = ende_um or time.monotonic() + 0.5
            if time.monotonic() > ende_um: sys.exit(4)
        m.takt_max = max(m.takt_max, time.monotonic() - beginn)
        naechster += TAKT
        rest = naechster - time.monotonic()
        if rest > 0: time.sleep(rest)
        else: naechster = time.monotonic()


if __name__ == "__main__":
    main()
