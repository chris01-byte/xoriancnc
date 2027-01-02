"""P2: Steht die Maschine, wenn ein Teil der Steuerung ausfällt? Wahre Achslage aus dem HAL."""
from gegenstelle import *
art = sys.argv[1]
g = Gegenstelle().start(); g.bereit_machen(z=-5)
g.programm("lang.ngc", "G21 G90\nM3 S3000\n" + "".join(f"G1 X{350 if i % 2 == 0 else 20} F{sys.argv[2] if len(sys.argv) > 2 else 1500}\n" for i in range(40)) + "M2\n")
g.sende("start"); g.warte(lambda s: s["pos"][0] > 30); time.sleep(0.3)
pid = lambda n: subprocess.run(["pgrep", "-x", n], capture_output=True, text=True).stdout.split()[-1]
def bericht(name):
    if name.startswith(("milltask", "Maschinenprozess eingefroren")):
        x0 = g.ist(0); tf, v = g.messe_abschaltung(0); weg = abs(g.ist(0) - x0); time.sleep(0.1)
        return g.log(f"{name}: Freigabe fällt nach {tf:.2f} s, Achse hat dann noch {v:.1f} mm/s, Weg {weg:.1f} mm | Achsen frei", g.hal("joint.0.amp-enable-out"), "| Spindelbefehl", g.hal("spindle.0.on"), "-> Spindelausgang", g.hal("spindelausgang.out"))
    dt, weg = g.messe_stillstand(0, 6)
    if g.entladen: return g.log(f"{name}: LinuxCNC hat nach {dt:.2f} s den Echtzeitteil entladen, bis dahin {weg:.1f} mm (an der Karte schaltet dann deren eigener Watchdog ab)")
    g.log(f"{name}: " + (f"Stillstand nach {dt:.2f} s, {weg:.1f} mm" if dt is not None else f"FÄHRT NACH 6 s NOCH, {weg:.0f} mm"), "| motion-ok", g.hal("watchdog.ok-out"), "| Achsen frei", g.hal("joint.0.amp-enable-out"), "| Spindelbefehl", g.hal("spindle.0.on"), "-> Spindelausgang", g.hal("spindelfreigabe.out"))
g.log("läuft:", g.status["taetigkeit"], "Spindelausgang", g.hal("spindelausgang.out"), "X", round(g.ist(0), 1))
if art == "task_tot":
    os.kill(int(pid("milltask")), signal.SIGKILL); bericht("milltask mit kill -9 beendet"); g.log("Anzeige:", g.status.get("taetigkeit"), g.status.get("ausfall"), "| Stopp-Antwort:", g.sende("stopp", zeige=False), "| Schritt:", g.sende("schritt", achse="x", mm=1.0, v=5, zeige=False)); g.loslassen(); g.p.wait(10); g.log("Maschinenprozess beendet sich, LinuxCNC räumt auf: Exit", g.p.returncode, "übrig", prozesse())
elif art == "task_haengt":
    os.kill(int(pid("milltask")), signal.SIGSTOP); bericht("milltask eingefroren (SIGSTOP)"); os.kill(int(pid("milltask")), signal.SIGCONT); time.sleep(1); g.log("wieder frei:", g.status.get("taetigkeit"), g.status.get("programm"))
elif art == "maschine_tot":
    os.kill(g.hallo["pid"], signal.SIGKILL); bericht("Maschinenprozess mit kill -9 beendet"); g.loslassen(); g.p.wait(10); g.log("LinuxCNC räumt selbst auf: Exit", g.p.returncode, "übrig", prozesse())
elif art == "maschine_haengt":
    os.kill(g.hallo["pid"], signal.SIGSTOP); bericht("Maschinenprozess eingefroren (SIGSTOP)"); os.kill(g.hallo["pid"], signal.SIGCONT); time.sleep(1); g.log("wieder frei:", g.status.get("taetigkeit"), g.status.get("programm"), [m["text"] for m in g.meldungen[-2:]])
elif art == "service_tot":
    g.v.close(); bericht("Service-Verbindung geschlossen"); g.loslassen(); g.p.wait(10); g.log("LinuxCNC räumt selbst auf: Exit", g.p.returncode, "übrig", prozesse())
elif art == "stopp":
    t = time.monotonic(); g.sende("stopp"); bericht("Stopp-Kommando"); time.sleep(0.3); g.log(g.status["taetigkeit"], g.status["programm"])
elif art == "last":
    n = os.cpu_count() * 2; ps = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(n)]; t = time.monotonic(); aus = 0; st = []
    while time.monotonic() - t < 25: aus += not g.hal("watchdog.ok-out"); st.append(time.monotonic() - g.t_status); time.sleep(0.02)
    [p.kill() for p in ps]; g.log(f"25 s mit {n} rechnenden Prozessen auf {os.cpu_count()} Kernen: Wachhund ausgelöst {aus} mal, längster Takt {g.status['takt_max_ms']} ms, Status höchstens {max(st) * 1000:.0f} ms alt, Zustand {g.status['taetigkeit']}")
if g.p.poll() is None: g.stop()
