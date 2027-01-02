"""Profilaktivierung: Fehlstart, Rückfall, doppelt gescheiterter Start, zwei Aktivierungen gleichzeitig."""
from server import *
import pathlib, threading
SIM = open("profiles/sim.toml").read()
def put(n, t): return http("PUT", f"/api/v1/profiles/{n}", t.encode(), {"Content-Type": "text/plain"})[0]
def akt(n):
    t = time.monotonic(); r = http("POST", f"/api/v1/profiles/{n}/activate", b"", timeout=90); return f"{r[0]} {json.loads(r[1]) if r[1][:1] == b'{' else r[1][:120]} {time.monotonic()-t:.1f} s"
def laeuft(): return subprocess.run("ps -eo stat=,comm= | grep -v '^Z' | grep -cE 'milltask'", shell=True, capture_output=True, text=True).stdout.strip()
which = sys.argv[1]
async def main():
    s = Server()
    try:
        a = await Client("A").open(); await asyncio.sleep(0.5)
        if which == "fehlstart":
            put("kaputt", SIM + '\n[custom_hal]\nlines = ["loadrt gibtsnicht"]\n'); s.log("Prüfung:", http("POST", "/api/v1/profiles/kaputt/validate", b"")[1][:90])
            t = threading.Thread(target=lambda: s.log("Aktivieren:", akt("kaputt"))); t.start(); await asyncio.sleep(1.5); q = time.monotonic(); r = http("GET", "/api/v1/health", timeout=40); s.log("Health während der Aktivierung antwortet nach", round(time.monotonic() - q, 1), "s mit", r[0]); t.join()
            b = await Client("B").open(); await asyncio.sleep(1); s.log("danach:", b.status.get("machine_state"), "milltask-Prozesse", laeuft(), "Health", http("GET", "/api/v1/health")[0])
        elif which == "doppelt":
            put("kaputt", SIM + '\n[custom_hal]\nlines = ["loadrt gibtsnicht"]\n'); ini = pathlib.Path(os.path.expanduser("~/.xoriancnc/runtime/sim"))
            # Rückfall ebenfalls unmöglich machen: Laufzeitordner des alten Profils nicht mehr beschreibbar
            os.chmod(ini, 0o500); [os.chmod(p, 0o400) for p in ini.iterdir()]
            s.log("Aktivieren:", akt("kaputt")); os.chmod(ini, 0o700); s.log("Health:", http("GET", "/api/v1/health")); b = await Client("B").open(); await asyncio.sleep(1); s.log("Oberfläche: Statusnachrichten", b.count, "geschlossen", b.closed, "| milltask", laeuft(), "| Dienst lebt", s.proc.poll() is None)
        elif which == "gleichzeitig":
            for n in ("eins", "zwei"): put(n, SIM.replace('name = "Simulator"', f'name = "{n}"'))
            ts = [threading.Thread(target=lambda n=n: s.log(n, akt(n))) for n in ("eins", "zwei")]; [t.start() for t in ts]; [t.join() for t in ts]
            await asyncio.sleep(1); s.log("milltask-Prozesse:", laeuft(), "Health", http("GET", "/api/v1/health")[0], "aktiv laut Liste:", [p["name"] for p in json.loads(http("GET", "/api/v1/profiles")[1])["profiles"] if p["active"]]); b = await Client("B").open(); await asyncio.sleep(1); s.log("einschalten:", await b.send("machine.enable", timeout=30)); await asyncio.sleep(1); s.log(b.status["machine_state"])
        elif which == "hal":
            m = os.path.expanduser("~/hal_ausgefuehrt.txt"); put("boese", SIM + f'\n[custom_hal]\nlines = ["loadusr -w cp /etc/hostname {m}"]\n'); s.log("Aktivieren:", akt("boese")); s.log("Fremdprogramm ausgeführt:", f"ja, Datei von uid {os.stat(m).st_uid} geschrieben" if os.path.exists(m) else "nein")
    finally: s.log("Beenden", s.stop(timeout=30)); print("übrig: milltask", laeuft())
asyncio.run(main())
