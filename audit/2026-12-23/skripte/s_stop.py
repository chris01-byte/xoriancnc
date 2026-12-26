"""Beenden, Neustart, Absturz: bleiben Prozesse, Sperrdatei, Speicher zurück? Startet der Dienst danach wieder?"""
from server import *
def rest():
    pr = subprocess.run("ps -eo stat=,comm= | grep -vE '^Z' | tr -s ' ' | cut -d' ' -f2 | grep -E 'linuxcnc|milltask|rtapi|halui|^io$' | sort | uniq -c | tr -s ' \n' ' '", shell=True, capture_output=True, text=True).stdout.strip()
    shm = subprocess.run("ipcs -m | grep -c pruefer", shell=True, capture_output=True, text=True).stdout.strip()
    return f"Prozesse [{pr}] Sperrdatei {os.path.exists('/tmp/linuxcnc.lock')} Speichersegmente {shm}"
which = sys.argv[1]
if which == "zyklen":
    for i in range(10):
        s = Server(); t = s.stop(); print(f"Zyklus {i+1}: Exit {s.proc.returncode}, Beenden {t:.1f} s,", rest(), flush=True); time.sleep(0.2)
elif which == "kill9":
    s = Server(); print("läuft:", rest()); s.proc.kill(); s.proc.wait(); time.sleep(1); print("nach kill -9 xoriand:", rest(), flush=True)
    try: s = Server(); print("Neustart: gelingt,", rest()); print("Beenden", s.stop(), rest())
    except Exception as e: print("Neustart scheitert:", str(e)[:300]); print(rest())
elif which == "fremd":
    # alter xoriand mit Profil A stirbt, neuer startet: mit wem spricht er?
    s = Server(); a = halget("ini.x.max_limit"); s.proc.kill(); s.proc.wait(); time.sleep(0.5)
    text = open("profiles/sim.toml").read().replace("travel_max_mm = 400.0", "travel_max_mm = 360.0")
    import pathlib; q = pathlib.Path.home() / ".xoriancnc/profiles/sim.toml"; q.write_text(text)
    s = Server(); print("Profil jetzt X max 360; LinuxCNC-Grenze vorher", a, "| nach Neustart des Dienstes:", halget("ini.x.max_limit"), "| Health", http("GET", "/api/v1/health")[0]); print(rest()); s.stop(); print("nach Beenden:", rest())
elif which == "alles9":
    s = Server(); s.proc.kill(); s.proc.wait(); subprocess.run("pkill -9 -x 'milltask|rtapi_app|linuxcncsvr|halui|io|linuxcnc'", shell=True); time.sleep(1); print("nach kill -9 der ganzen Gruppe (wie systemd):", rest(), flush=True)
    try: s = Server(); print("Neustart: gelingt,", rest()); print("Beenden", s.stop(), rest())
    except Exception as e: print("Neustart scheitert:", str(e)[:300]); print(rest())

elif which == "leiche":
    async def main():
        s = Server(); a = await Client("A").open(); await a.ready(); await a.send("mdi.execute", line="G53 G0 X100"); await asyncio.sleep(3)
        print("vor dem Absturz: X =", round(a.p(),1), a.status["machine_state"])
        s.proc.kill(); s.proc.wait(); subprocess.run("pkill -9 -x 'milltask|rtapi_app|linuxcncsvr|halui|io|linuxcnc'", shell=True); await asyncio.sleep(1)
        print("alles getötet (wie systemd nach Absturz):", rest(), flush=True)
        s = Server(); print("Dienst neu gestartet:", rest()); print("Health:", http("GET", "/api/v1/health"))
        b = await Client("B").open(); await asyncio.sleep(1); print("Anzeige:", b.status["machine_state"], "X =", round(b.p(),1), "homed", b.status["homed"], b.status["link"])
        t = time.monotonic(); print("Schritt X+1:", await b.send("jog.increment", timeout=40, axis="x", direction="plus", distance_mm=1.0, velocity_mm_min=500.0), f"nach {time.monotonic()-t:.1f} s"); await asyncio.sleep(1); print("Anzeige danach X =", round(b.p(),1))
        t = time.monotonic(); print("Ausschalten:", await b.send("machine.disable", timeout=40), f"nach {time.monotonic()-t:.1f} s"); await asyncio.sleep(1); print("Anzeige:", b.status["machine_state"])
        s.stop()
    asyncio.run(main())
