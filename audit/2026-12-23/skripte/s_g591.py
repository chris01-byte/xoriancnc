"""VB-08 am echten Server: G59.1 friert die Anzeige ein; Kommandos und Neuverbindung danach."""
from server import *
async def main():
    s = Server()
    try:
        a = await Client("A").open(); await a.ready()
        put_program("lang.ngc", "G21 G90\nG59.1\nG1 X200 F600\nM2\n")
        s.log("Laden:", await a.send("program.load", name="lang.ngc")); await asyncio.sleep(0.3)
        s.log("Start:", await a.send("program.start", dry_run=False)); await asyncio.sleep(1.5)
        n = a.count; x = a.p(); hal = float(halget("joint.0.pos-fb")); await asyncio.sleep(2)
        s.log(f"Statusnachrichten in 2 s: {a.count-n} (Soll 20); Verbindung offen: {a.closed is None}; Anzeige X={x:.2f}->{a.p():.2f}, tatsächlich {hal:.2f}->{float(halget('joint.0.pos-fb')):.2f}")
        s.log("Health:", http("GET", "/api/v1/health")[0])
        b = await Client("B").open(); await asyncio.sleep(1.0)
        s.log("neue Verbindung: Statusnachrichten", b.count, "geschlossen:", b.closed)
        try: s.log("Stopp über alte Verbindung:", await a.send("program.stop"))
        except Exception as e: s.log("Stopp über alte Verbindung:", type(e).__name__)
        await asyncio.sleep(0.5); x1 = float(halget("joint.0.pos-fb")); await asyncio.sleep(0.5); s.log("steht:", abs(float(halget("joint.0.pos-fb"))-x1) < 0.01)
        s.log("Weiteres Kommando ohne Anzeige (Schritt X+1):", await a.send("jog.increment", axis="x", direction="plus", distance_mm=1.0, velocity_mm_min=500.0))
        c = await Client("C").open(); await asyncio.sleep(1.0); s.log("dritte Verbindung: Statusnachrichten", c.count, "geschlossen:", c.closed)
    finally:
        s.log("Beenden dauerte", s.stop())
asyncio.run(main())
