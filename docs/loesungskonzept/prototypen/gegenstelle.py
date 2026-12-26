"""Prüfgerüst der Prototypen: spielt den Service, startet LinuxCNC mit maschine.py als DISPLAY und misst die wahre Achslage direkt im HAL."""
import json, os, re, signal, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

import testkorrektur  # noqa: F401  nur wegen [EMCIO]
from config.profile import load_profile
from core.simulator import SimulatorRuntime

HIER = Path(__file__).resolve().parent
HAL = """# Zusatzverdrahtung des Prototyps, nach basic_sim.tcl geladen
loadrt watchdog num_inputs=1
addf watchdog.set-timeouts servo-thread
addf watchdog.process servo-thread
setp watchdog.timeout-0 {frist}
newsig xorian-heartbeat bit
newsig xorian-watchdog-enable bit
newsig xorian-tool-changed bit
net xorian-heartbeat => watchdog.input-0
net xorian-watchdog-enable => watchdog.enable-in
net xorian-motion-ok watchdog.ok-out => motion.enable
unlinkp iocontrol.0.tool-change
unlinkp iocontrol.0.tool-changed
delsig tool:change-loop
net xorian-tool-change iocontrol.0.tool-change
net xorian-tool-changed => iocontrol.0.tool-changed
net xorian-tool-number iocontrol.0.tool-prep-number
# Vorstufe: bleibt das Lebenszeichen 0,15 s aus, bremst LinuxCNC geregelt, bevor der Wachhund nach 0,3 s abschaltet
loadrt oneshot names=puls
addf puls servo-thread
setp puls.width 0.15
setp puls.falling 1
net xorian-heartbeat => puls.in
net vorschub-halt puls.out-not => motion.feed-inhibit
# Freigabekette: gefährliche Ausgänge nur, solange das Lebenszeichen läuft UND die Achsregelung ein ist
loadrt and2 names=freigabe,spindelfreigabe,spindelausgang
addf freigabe servo-thread
addf spindelfreigabe servo-thread
addf spindelausgang servo-thread
net xorian-motion-ok => freigabe.in0
net sample:enable => freigabe.in1
net freigabe-ok freigabe.out => spindelfreigabe.in0
net spindel-befehl spindle.0.on => spindelfreigabe.in1
net spindel-frei spindelfreigabe.out => spindelausgang.in0
# Probelauf: Z im HAL festhalten. Gelöst wird erst, wenn Soll = Istlage UND der Spindelbefehl aus ist (Selbsthaltung in zsperre)
loadrt mux4 names=zhalt,zrueck
loadrt sum2 names=zdiff
loadrt wcomp names=zgleich
loadrt lut5 names=zsperre
loadrt not names=zungleich,zfrei
addf zhalt servo-thread
addf zrueck servo-thread
addf zdiff servo-thread
addf zgleich servo-thread
addf zungleich servo-thread
addf zsperre servo-thread
addf zfrei servo-thread
setp zsperre.function 0xfeaafeaa
setp zdiff.gain1 -1
setp zgleich.min -0.005
setp zgleich.max 0.005
unlinkp J2_pid.command
unlinkp joint.2.motor-pos-fb
newsig xorian-dry-run bit
net J2:pos-cmd => zhalt.in0 zrueck.in1 zdiff.in0
net z-wirklich zhalt.out => zhalt.in1 J2_pid.command zdiff.in1
net J2:pos-fb => zrueck.in0
net z-gemeldet zrueck.out => joint.2.motor-pos-fb
net z-diff zdiff.out => zgleich.in
net z-gleich zgleich.out => zungleich.in
net z-ungleich zungleich.out => zsperre.in-1
net spindel-befehl => zsperre.in-2
net xorian-dry-run => zsperre.in-0
net xorian-z-locked zsperre.out => zsperre.in-3 zhalt.sel0 zrueck.sel0 zfrei.in
net z-frei zfrei.out => spindelausgang.in1
"""


class Gegenstelle:
    def __init__(self, hal_extra="", ini=(), frist=0.3, umgebung=None, profil="profiles/sim.toml", ordner=None, still=False):
        self.t0 = time.monotonic(); self.still = still
        self.ordner = Path(ordner or tempfile.mkdtemp(prefix="lauf-"))
        g = SimulatorRuntime(load_profile(Path(profil)), runtime_directory=self.ordner).generate()
        text = open(g.ini_path).read()
        text = text.replace("DISPLAY = halui", f"DISPLAY = {HIER}/maschine.py").replace("HOME_IGNORE_LIMITS = YES", "HOME_IGNORE_LIMITS = NO").replace("HALFILE = xoriancnc.hal\n", "HALFILE = xoriancnc.hal\nHALFILE = prototyp.hal\n")
        for a, b in ini:
            assert a in text, a
            text = text.replace(a, b)
        self.ini = str(self.ordner / f"xoriancnc-{os.getpid()}-{int(time.time() * 1000)}.ini")   # je Start ein eigener Name
        open(self.ini, "w").write(text); (self.ordner / "prototyp.hal").write_text(HAL.format(frist=frist) + hal_extra)
        self.dose = str(self.ordner / "maschine.sock"); Path(self.dose).unlink(missing_ok=True)
        self.umgebung = {**os.environ, "XORIAN_SOCKET": self.dose, **(umgebung or {})}
        self.status, self.meldungen, self.antworten, self.n, self.beobachter, self.spur, self.zu, self.entladen = {}, [], {}, 0, None, [], False, False

    def log(self, *a):
        if not self.still: print(f"[{time.monotonic() - self.t0:6.2f}]", *a, flush=True)

    def start(self, frist=20):
        horcher = socket.socket(socket.AF_UNIX); horcher.bind(self.dose); horcher.listen(1); horcher.settimeout(frist)
        self.ausgabe = open(self.ordner / "linuxcnc.log", "wb"); t = time.monotonic()
        self.p = subprocess.Popen(["linuxcnc", "-r", self.ini], cwd=self.ordner, stdin=subprocess.DEVNULL, stdout=self.ausgabe, stderr=self.ausgabe, env=self.umgebung, start_new_session=True)
        try: self.v, _ = horcher.accept()
        except TimeoutError: raise RuntimeError("kein Kontakt: " + open(self.ordner / "linuxcnc.log", errors="replace").read()[-900:]) from None
        self.bereit = threading.Event(); threading.Thread(target=self._lies, daemon=True).start()
        if not self.bereit.wait(frist): raise RuntimeError("nicht bereit")
        self.startdauer = time.monotonic() - t
        return self

    def _lies(self):
        puffer = b""
        while True:
            try: d = self.v.recv(65536)
            except OSError: d = b""
            if not d: self.zu = True; return
            puffer += d
            while b"\n" in puffer:
                z, puffer = puffer.split(b"\n", 1); m = json.loads(z); a = m.pop("art_", None) or m.get("art")
                if "taetigkeit" in m: self.status = m; self.t_status = time.monotonic()
                elif a == "antwort": self.antworten[m["id"]] = m
                elif a == "bereit": self.hallo = m; self.bereit.set()
                else: self.meldungen.append(m)

    def sende(self, a, frist=3, zeige=True, **k):
        self.n += 1; i = self.n; self.v.sendall((json.dumps({"id": i, "a": a, **k}) + "\n").encode()); ende = time.monotonic() + frist
        while i not in self.antworten:
            if time.monotonic() > ende: self.log(a, k, "-> KEINE ANTWORT"); return None
            time.sleep(0.002)
        r = self.antworten.pop(i)
        if zeige: self.log(a, k or "", "->", r["ergebnis"], f"({r['ms']} ms)")
        return r["ergebnis"]

    def warte(self, f, frist=30):
        ende = time.monotonic() + frist
        while time.monotonic() < ende:
            if self.status and f(self.status): return True
            time.sleep(0.005)
        return False

    def bereit_machen(self, z=None):
        self.warte(lambda s: s["taetigkeit"] in ("not_aus", "aus"))
        self.sende("ein", zeige=False); assert self.warte(lambda s: s["taetigkeit"] == "bereit", 5), (self.status, self.meldungen[-3:])
        self.sende("referenz", achse="alle", zeige=False); self.warte(lambda s: s["taetigkeit"] == "referenzfahrt", 2); assert self.warte(lambda s: s["taetigkeit"] == "bereit" and all(s["referenziert"]), 60), (self.status, self.meldungen[-3:])
        if z is not None: self.mdi(f"G53 G0 Z{z}")
        self.log("bereit, referenziert")

    def mdi(self, zeile, frist=60, zeige=False):
        r = self.sende("mdi", zeile=zeile, zeige=zeige)
        if r == "ok": self.warte(lambda s: s["taetigkeit"] != "bereit", 0.5); self.warte(lambda s: s["taetigkeit"] == "bereit", frist)
        return r

    def programm(self, name, text):
        p = self.ordner / name; p.write_text(text); r = self.sende("laden", datei=str(p), zeige=False); time.sleep(0.15); return r

    def ist(self, i):
        import hal
        if self.beobachter is None:
            self.beobachter = hal.component("beobachter"); self.beobachter.ready()
            signal.signal(signal.SIGTERM, signal.SIG_IGN)      # hal.py macht daraus sonst KeyboardInterrupt; LinuxCNC beendet beim Aufräumen alle HAL-Teilnehmer
        return hal.get_value(f"joint.{i}.motor-pos-fb")

    def hal(self, name):
        self.ist(0); import hal
        return hal.get_value(name)

    def messe_abschaltung(self, i=0, frist=3):
        """Geschwindigkeit der Achse in dem Augenblick, in dem die Freigabe fällt (mm/s): 0 heißt, sie wurde vorher geregelt gebremst."""
        t0 = time.monotonic(); alt, ta, v = self.ist(i), time.monotonic(), 0.0
        while time.monotonic() - t0 < frist and self.hal("watchdog.ok-out"):
            time.sleep(0.004); x, t = self.ist(i), time.monotonic()
            if x != alt or t - ta > 0.02: v = abs(x - alt) / (t - ta)
            alt, ta = x, t
        return time.monotonic() - t0, v

    def messe_stillstand(self, i=0, frist=8, eps=2e-4):
        """Zeit bis die Achse wirklich steht (0,1 s ohne Änderung)."""
        t0 = time.monotonic(); alt, seit, x0 = self.ist(i), None, self.ist(i)
        while time.monotonic() - t0 < frist:
            time.sleep(0.004)
            try: x = self.ist(i)
            except RuntimeError: self.entladen = True; return time.monotonic() - t0, abs(alt - x0)   # Echtzeitteil ist weg
            if abs(x - alt) > eps: seit = None
            elif seit is None: seit = time.monotonic()
            elif time.monotonic() - seit > 0.1: return seit - t0, abs(x - x0)
            alt = x
        return None, abs(self.ist(i) - x0)

    def loslassen(self):
        """Meldet den Beobachter im HAL ab, sonst wartet das Aufräumen von LinuxCNC auf das Prüfprogramm."""
        if self.beobachter is not None: self.beobachter.exit(); self.beobachter = None

    def stop(self):
        self.loslassen()
        try: self.v.close()
        except OSError: pass
        t = time.monotonic()
        try: self.p.wait(15)
        except subprocess.TimeoutExpired: os.killpg(self.p.pid, signal.SIGKILL)
        self.log(f"beendet nach {time.monotonic() - t:.1f} s, Exit {self.p.returncode}")


def prozesse():
    r = subprocess.run(["ps", "-eo", "stat=,comm="], capture_output=True, text=True).stdout.split("\n")
    return sorted({z.split()[1] for z in r if z and not z.startswith("Z") and any(n in z for n in ("milltask", "linuxcncsvr", "rtapi_app", "halui", "maschine", " io"))})
