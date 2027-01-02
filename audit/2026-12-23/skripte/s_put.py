"""Folgen der falschen Laufanzeige: Datei des laufenden Programms ersetzen/löschen, Werkzeugtabelle ändern, Update-Sperre."""
from server import *
P1 = "G21 G90\nG1 X20 F1200\nG1 X200 F1200\nG1 Y50\nM2\n"
async def main():
    s = Server()
    try:
        a = await Client("A").open(); await a.ready(); put_program("p.ngc", P1)
        await a.send("program.load", name="p.ngc"); await asyncio.sleep(0.3); await a.send("program.start", dry_run=False); await asyncio.sleep(1.0)
        s.log("Anzeige während der Fahrt:", a.status["program"]["state"], "| PUT:", put_program("p.ngc", P1 + "(neu)\n")[0])
        s.log("Bediener drückt 'Fortsetzen':", await a.send("program.resume")); await asyncio.sleep(0.5)
        x0 = float(halget("joint.0.pos-fb")); await asyncio.sleep(0.3)
        s.log("Anzeige:", a.status["program"]["state"], "busy", a.status["busy"], "Modus", a.status["mode"], "| fährt wirklich:", abs(float(halget("joint.0.pos-fb")) - x0) > 0.1, "| Health program_state:", json.loads(http("GET", "/api/v1/health")[1])["program_state"])
        s.log("tool.table.update im Lauf:", await a.send("tool.table.update", tools=[]))
        s.log("PUT der laufenden Datei:", put_program("p.ngc", "G21 G90\nG1 X20 F1200\nG1 X200 F1200\nG1 Y50\n(anderer Inhalt)\nG1 Z-100 F3000\nM2\n"))
        await asyncio.sleep(1.0); x0 = float(halget("joint.0.pos-fb")); await asyncio.sleep(0.3); s.log("fährt noch:", abs(float(halget("joint.0.pos-fb")) - x0) > 0.1, "X", x0)
        s.log("DELETE der laufenden Datei:", http("DELETE", "/api/v1/programs/p.ngc")[0])
        for _ in range(60):
            await asyncio.sleep(0.2)
            if abs(a.p("y") - 50) < 0.01: break
        await asyncio.sleep(1.5); s.log("Ende: X", round(a.p("x"), 1), "Y", round(a.p("y"), 1), "Z", round(a.p("z"), 1), [e["message"] for e in a.events][-4:])
    finally: s.stop()
asyncio.run(main())
