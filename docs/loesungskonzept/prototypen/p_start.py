"""P1: Startet und endet LinuxCNC sauber, wenn der Maschinenprozess das DISPLAY-Programm ist? Auch direkt nach kill -9?"""
from gegenstelle import *
def rest():
    shm = [z for z in subprocess.run(["ipcs", "-m"], capture_output=True, text=True).stdout.split("\n") if z.startswith("0x")]
    return f"Prozesse {prozesse()} Sperrdatei {os.path.exists('/tmp/linuxcnc.lock')} Speicher {len(shm)}"
art = sys.argv[1]
if art == "zyklen":
    for i in range(10):
        g = Gegenstelle(still=True).start(); s = g.startdauer; ok = g.warte(lambda s: s["taetigkeit"] == "not_aus", 3); t = time.monotonic(); g.stop(); print(f"Start {i + 1}: bereit nach {s:.2f} s, Zustand {'not_aus' if ok else g.status.get('taetigkeit')}, Ende {time.monotonic() - t:.1f} s, Exit {g.p.returncode}, {rest()}", flush=True)
else:                                     # alles hart beenden, sofort neu starten
    for i in range(4):
        g = Gegenstelle(still=True).start(); g.bereit_machen(); g.mdi(f"G53 G0 X{50 + 10 * i}"); x = g.status["pos"][0]
        subprocess.run("pkill -9 -x milltask; pkill -9 -x linuxcncsvr; pkill -9 -x io; pkill -9 -f maschine.py; pkill -9 -f /usr/bin/linuxcnc; pkill -9 -x rtapi_app", shell=True); time.sleep(0.2)
        r = rest(); n = Gegenstelle(still=True).start(); n.warte(lambda s: True, 3); time.sleep(0.2); st = n.status
        print(f"Runde {i + 1}: vorher X={x:.0f}; nach kill -9: {r}\n         neu bereit nach {n.startdauer:.2f} s: Zustand {st['taetigkeit']}, X={st['pos'][0]}, referenziert {st['referenziert']}, INI stimmt {n.hallo['ini'] == n.ini}", flush=True); n.stop()
