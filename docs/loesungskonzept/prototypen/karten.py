"""Klemmenmodell je Karte als Daten, nicht als Code. Pinnamen aus dem Handbuch hostmot2(9)/sserial(9) und hm2_eth.c von LinuxCNC 2.9.4."""
KARTEN = {
    "7i95": dict(prefix="hm2_7i95.0", eingaenge=24, ausgaenge=6, schrittkanaele=6, analog=False,
                 ein="inmux.00.input-{:02d}{}", aus="ssr.00.out-{:02d}", treiber="num_encoders=0 num_pwmgens=0 num_stepgens={}"),
    "7i76e": dict(prefix="hm2_7i76e.0", eingaenge=32, ausgaenge=16, schrittkanaele=5, analog=True,
                  ein="7i76.0.0.input-{:02d}{}", aus="7i76.0.0.output-{:02d}", treiber="num_encoders=0 num_pwmgens=0 num_stepgens={} sserial_port_0=00xxxx"),
}


def alle_pins(board):
    """Vollständige Pinliste der Karte, soweit sie der Generator benutzen darf: Grundlage der Attrappe."""
    k, p = KARTEN[board], {}
    for i in range(k["eingaenge"]):
        for n in ("", "-not"): p[k["ein"].format(i, n)] = ("bit", "aus")
    for i in range(k["ausgaenge"]): p[k["aus"].format(i)] = ("bit", "ein")
    for i in range(k["schrittkanaele"]):
        s = f"stepgen.{i:02d}."
        p |= {s + n: ("float", "ein") for n in ("position-cmd", "velocity-cmd")} | {s + n: ("float", "aus") for n in ("position-fb", "velocity-fb")}
        p |= {s + n: ("bit", "ein") for n in ("enable", "control-type")} | {s + n: ("float", "param") for n in ("position-scale", "maxvel", "maxaccel")} | {s + n: ("u32", "param") for n in ("steplen", "stepspace", "dirsetup", "dirhold", "step_type")}
    p |= {"watchdog.has_bit": ("bit", "beide"), "watchdog.timeout_ns": ("u32", "param"), "packet-error": ("bit", "aus"), "packet-error-level": ("s32", "aus"), "packet-error-exceeded": ("bit", "aus"), "io_error": ("bit", "param"), "dpll.01.timer-us": ("float", "ein"), "stepgen.timer-number": ("s32", "param")}
    if k["analog"]: p |= {"7i76.0.0.spinout": ("float", "ein"), "7i76.0.0.spinena": ("bit", "ein"), "7i76.0.0.spindir": ("bit", "ein")} | {f"7i76.0.0.spinout-{n}": ("float", "param") for n in ("maxlim", "minlim", "scalemax")}
    return p


class Profilfehler(ValueError):
    """Das Profil ist so nicht sicher oder nicht verdrahtbar."""


def erzeuge(profil, frist=0.3):
    """Erzeugt die vollständige HAL-Datei. Jeder Schutz ist Teil des Generats, nichts ist freiwillig."""
    k, b = KARTEN[profil["board"]], profil["board"]; pre = k["prefix"]; benutzt = {}; z = []
    def ein(sig, wofuer, ausgeloest=True):
        """Pin, der TRUE ist, wenn der Schalter ausgelöst (bzw. der Zustand erreicht) ist."""
        n = sig["eingang"]
        if not 0 <= n < k["eingaenge"]: raise Profilfehler(f"{wofuer}: Eingang {n} gibt es an der {b} nicht (0 bis {k['eingaenge'] - 1})")
        if ("ein", n) in benutzt: raise Profilfehler(f"Eingang {n} doppelt belegt: {benutzt['ein', n]} und {wofuer}")
        benutzt["ein", n] = wofuer; oeffner = sig["kontakt"] == "oeffner"
        return f"{pre}." + k["ein"].format(n, "-not" if oeffner == ausgeloest else "")
    def aus(n, wofuer):
        if not 0 <= n < k["ausgaenge"]: raise Profilfehler(f"{wofuer}: Ausgang {n} gibt es an der {b} nicht")
        if ("aus", n) in benutzt: raise Profilfehler(f"Ausgang {n} doppelt belegt")
        benutzt["aus", n] = wofuer; return f"{pre}." + k["aus"].format(n)
    if profil["not_aus"]["kontakt"] != "oeffner": raise Profilfehler("Not-Aus-Rückmeldung muss ein Öffner sein: ein Drahtbruch bliebe sonst unbemerkt")
    warn = [f"{a}: Endschalter {w} ist ein Schließer, Drahtbruch bleibt unbemerkt" for a, x in profil["achsen"].items() for w in ("min", "max") if x.get(w) and x[w]["kontakt"] != "oeffner"]
    achsen = list(profil["achsen"].items()); sp = profil["spindel"]; kanaele = len(achsen) + (sp["art"] == "takt")
    z += ["loadrt trivkins coordinates=XYZ", f"loadrt motmod servo_period_nsec=1000000 num_joints={len(achsen)}", "loadrt hostmot2", f'loadrt hm2_eth board_ip={profil["ip"]} config="{k["treiber"].format(kanaele)}"',
          "loadrt watchdog num_inputs=1", "loadrt oneshot names=puls", "loadrt and2 names=freigabe,spindelfreigabe,spindelausgang", "loadrt lut5 names=stoerung,karte,zsperre", "loadrt not names=keine-stoerung,karte-ok,zungleich,zfrei", "loadrt logic names=kette personality=0x104", "loadrt mux4 names=zhalt,zrueck", "loadrt sum2 names=zdiff", "loadrt wcomp names=zgleich"]
    z += [f"addf {pre}.read servo-thread", "addf motion-command-handler servo-thread", "addf motion-controller servo-thread", "addf watchdog.set-timeouts servo-thread", "addf puls servo-thread", "addf watchdog.process servo-thread"] + [f"addf {c} servo-thread" for c in "stoerung keine-stoerung karte karte-ok kette freigabe zhalt zrueck zdiff zgleich zungleich zsperre zfrei spindelfreigabe spindelausgang".split()] + [f"addf {pre}.write servo-thread"]
    z += [f"setp {pre}.watchdog.timeout_ns 5000000", f"setp {pre}.dpll.01.timer-us -50", f"setp {pre}.stepgen.timer-number 1", f"setp watchdog.timeout-0 {frist}", f"setp puls.width {frist / 2}", "setp puls.falling 1"]
    z += [f"newsig xorian-{n} bit" for n in ("heartbeat", "watchdog-enable", "tool-changed", "dry-run")] + ["net xorian-heartbeat => watchdog.input-0 puls.in", "net vorschub-halt puls.out-not => motion.feed-inhibit", "net xorian-watchdog-enable => watchdog.enable-in", "net lebenszeichen-ok watchdog.ok-out => kette.in-00"]
    # Not-Aus-Rückmeldung wird nur gespiegelt; die Hardwarekette trennt selbst
    z += [f"net notaus-kette-zu {ein(profil['not_aus'], 'Not-Aus', ausgeloest=False)} => iocontrol.0.emc-enable-in"]
    # Störungen der Karte und der Antriebe halten ALLE Achsen an
    z += ["setp karte.function 0xfffefffe", f"net karte-watchdog {pre}.watchdog.has_bit => karte.in-0", f"net karte-pakete {pre}.packet-error-exceeded => karte.in-1", "net karte-stoerung karte.out => karte-ok.in", "net karte-in-ordnung karte-ok.out => kette.in-01", "setp stoerung.function 0xfffffffe"]
    for i, (a, x) in enumerate(achsen):
        if x.get("stoerung"): z += [f"net antriebsstoerung-{a} {ein(x['stoerung'], a + ' Störung')} => stoerung.in-{i} joint.{i}.amp-fault-in"]
    z += ["net antriebsstoerung stoerung.out => keine-stoerung.in", "net antriebe-in-ordnung keine-stoerung.out => kette.in-02", "setp kette.in-03 1", "net xorian-motion-ok kette.and => motion.enable freigabe.in0", "net achsen-ein motion.motion-enabled => freigabe.in1", "net freigabe-ok freigabe.out => spindelfreigabe.in0"]
    for i, (a, x) in enumerate(achsen):
        s = f"{pre}.stepgen.{x['kanal']:02d}"; v = x["v_max"] / 60; t = x["antrieb"]; grenze = 1e9 / (t["puls_ns"] + t["pause_ns"]) / x["schritte_je_mm"]
        if x["kanal"] >= k["schrittkanaele"]: raise Profilfehler(f"{a}: Schrittkanal {x['kanal']} gibt es an der {b} nicht")
        if v * 1.25 > grenze: raise Profilfehler(f"{a}: {x['v_max']} mm/min verlangt {v * x['schritte_je_mm'] / 1000:.0f} kHz, mit diesen Pulszeiten sind höchstens {grenze * 60:.0f} mm/min möglich")
        z += [f"setp {s}.step_type 0", f"setp {s}.position-scale {x['schritte_je_mm'] * (-1 if x.get('drehrichtung_umkehren') else 1)}", f"setp {s}.maxvel {v * 1.25:.4f}", f"setp {s}.maxaccel {x['a_max'] * 1.25:.2f}"] + [f"setp {s}.{n} {t[q]}" for n, q in (("steplen", "puls_ns"), ("stepspace", "pause_ns"), ("dirsetup", "richtung_vor_ns"), ("dirhold", "richtung_nach_ns"))]
        z += [f"net {a}-freigabe joint.{i}.amp-enable-out => {s}.enable" + (f" {aus(x['freigabe_ausgang'], a + ' Freigabe')}" if x.get("freigabe_ausgang") is not None else "")]
        if a == "z": z += ["setp zsperre.function 0xfeaafeaa", "setp zdiff.gain1 -1", "setp zgleich.min -0.005", "setp zgleich.max 0.005", f"net z-soll joint.{i}.motor-pos-cmd => zhalt.in0 zrueck.in1 zdiff.in0", f"net z-wirklich zhalt.out => zhalt.in1 {s}.position-cmd zdiff.in1", f"net z-ist {s}.position-fb => zrueck.in0", f"net z-gemeldet zrueck.out => joint.{i}.motor-pos-fb", "net z-diff zdiff.out => zgleich.in", "net z-gleich zgleich.out => zungleich.in", "net z-ungleich zungleich.out => zsperre.in-1", "net xorian-dry-run => zsperre.in-0", "net xorian-z-locked zsperre.out => zsperre.in-3 zhalt.sel0 zrueck.sel0 zfrei.in", "net z-frei zfrei.out => spindelausgang.in1"]
        else: z += [f"net {a}-soll joint.{i}.motor-pos-cmd => {s}.position-cmd", f"net {a}-ist {s}.position-fb => joint.{i}.motor-pos-fb"]
        for w, pin in (("min", "neg-lim-sw-in"), ("max", "pos-lim-sw-in"), ("referenz", "home-sw-in")):
            if x.get(w): z += [f"net {a}-{w} {ein(x[w], f'{a} {w}')} => joint.{i}.{pin}"]
        if not x.get("referenz"): raise Profilfehler(f"{a}: kein Referenzschalter angegeben")
    z += ["net spindel-befehl spindle.0.on => spindelfreigabe.in1 zsperre.in-2", "net spindel-frei spindelfreigabe.out => spindelausgang.in0"]
    if sp["art"] == "analog":
        if not k["analog"]: raise Profilfehler(f"Die {b} hat keinen Analogausgang. Spindel über Takt/Richtung ansteuern oder die 7i76E nehmen")
        z += [f"setp {pre}.7i76.0.0.spinout-scalemax {sp['max']}", f"setp {pre}.7i76.0.0.spinout-maxlim {sp['max']}", f"setp {pre}.7i76.0.0.spinout-minlim 0", f"net spindel-drehzahl spindle.0.speed-out-abs => {pre}.7i76.0.0.spinout", f"net spindel-ein spindelausgang.out => {pre}.7i76.0.0.spinena", f"net spindel-links spindle.0.reverse => {pre}.7i76.0.0.spindir"]
    else:
        s = f"{pre}.stepgen.{sp['kanal']:02d}"; t = sp["antrieb"]
        z += [f"setp {s}.control-type 1", f"setp {s}.step_type 0", f"setp {s}.position-scale {sp['pulse_je_umdrehung']}", f"setp {s}.maxvel {sp['max'] / 60:.3f}", f"setp {s}.maxaccel {sp['max'] / 60 / sp['hochlauf_s']:.3f}"] + [f"setp {s}.{n} {t[q]}" for n, q in (("steplen", "puls_ns"), ("stepspace", "pause_ns"), ("dirsetup", "richtung_vor_ns"), ("dirhold", "richtung_nach_ns"))]
        z += [f"net spindel-drehzahl spindle.0.speed-out-rps => {s}.velocity-cmd", f"net spindel-ein spindelausgang.out => {s}.enable {aus(sp['freigabe_ausgang'], 'Spindelfreigabe')}"]
    z += [f"net spindel-drehzahl-erreicht {ein(sp['drehzahl_erreicht'], 'Drehzahl erreicht')} => spindle.0.at-speed"]
    if profil.get("taster"): z += [f"net taster {ein(profil['taster'], 'Taster')} => motion.probe-input"]
    z += ["net wechsel-vorbereiten iocontrol.0.tool-prepare => iocontrol.0.tool-prepared", "net xorian-tool-change iocontrol.0.tool-change", "net xorian-tool-changed => iocontrol.0.tool-changed", "net xorian-tool-number iocontrol.0.tool-prep-number"]
    return "\n".join(z) + "\n", warn
