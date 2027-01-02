"""IT-Sicherheit am echten Server: Origin, Host (DNS-Rebinding), einfache POST-Anfragen, Dateischreiben über G-Code."""
from server import *
async def main():
    s = Server()
    try:
        a = await Client("A").open(); await a.ready()
        evil = await Client("E").open(origin="http://boese.example", additional_headers={"User-Agent": "Mozilla/5.0"}); await asyncio.sleep(0.4)
        x = evil.p(); s.log("WebSocket mit Origin http://boese.example: Rolle", evil.status["access"]["role"], "| MDI:", await evil.send("mdi.execute", line="G53 G0 X5")); await asyncio.sleep(1.2); s.log(f"   X {x:.1f} -> {evil.p():.1f}")
        H = {"Host": "boese.example:8400", "Origin": "http://boese.example:8400"}
        s.log("Host boese.example (DNS-Rebinding): GET programs", http("GET", "/api/v1/programs", headers=H)[0], "| PUT", http("PUT", "/api/v1/programs/e.ngc", b"M2\n", {**H, "Content-Type": "text/plain"})[0], "| DELETE", http("DELETE", "/api/v1/programs/e.ngc", headers=H)[0])
        s.log("Fremde Seite, einfache Anfrage: POST /profiles/sim/activate:", http("POST", "/api/v1/profiles/sim/activate", b"", {"Origin": "http://boese.example", "Content-Type": "text/plain"}))
        for name in ("run.txt", "vorschau.txt", "mdi.txt"):
            try: os.remove(os.path.expanduser("~/" + name))
            except FileNotFoundError: pass
        home = os.path.expanduser("~")
        put_program("log.ngc", f"G21 G90\n(LOGOPEN,{home}/vorschau.txt)\n(LOG,von der Vorschau geschrieben)\n(LOGCLOSE)\nM2\n")
        s.log("Vorschau:", http("GET", "/api/v1/programs/log.ngc/preview")[0], "| Datei durch Vorschau geschrieben:", os.path.exists(home + "/vorschau.txt"))
        s.log("MDI LOGOPEN:", await a.send("mdi.execute", line=f"(LOGOPEN,{home}/mdi.txt)")); await asyncio.sleep(0.3); await a.send("mdi.execute", line="(LOG,echo hallo)"); await asyncio.sleep(0.3); await a.send("mdi.execute", line="(LOGCLOSE)"); await asyncio.sleep(0.5)
        s.log("   Datei durch MDI:", open(home + "/mdi.txt").read().strip() if os.path.exists(home + "/mdi.txt") else "nicht vorhanden", "|", [e["message"] for e in a.events][-2:])
        for pfad in ("/../../../../etc/passwd", "/%2e%2e/%2e%2e/%2e%2e/etc/passwd", "/..%2f..%2f..%2f..%2fetc/passwd", "/api/v1/programs/..%2f..%2f.bashrc", "/api/v1/profiles/..%2f.profiles.json"):
            r = http("GET", pfad); s.log("Pfadtest", pfad, "->", r[0])
        s.log("Shell-M-Code M101 per MDI:", await a.send("mdi.execute", line="M101")); await asyncio.sleep(0.4); s.log("  ", [e["message"] for e in a.events][-1:])
    finally: s.stop()
asyncio.run(main())
