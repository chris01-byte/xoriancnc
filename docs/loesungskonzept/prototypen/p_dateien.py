"""P12: Welche G-Code-Kommentare schreiben Dateien? Und welche Schreibweisen muss ein Filter kennen?"""
from gegenstelle import *
g = Gegenstelle().start(); g.bereit_machen(z=-5); z = Path(os.environ["HOME"]) / "ziel"; z.mkdir(exist_ok=True)
for i, (name, zeilen) in enumerate({"LOGOPEN": ["(LOGOPEN,{f})", "(LOG,hallo)", "(LOGCLOSE)"], "LOGAPPEND": ["(LOGAPPEND,{f})", "(LOG,hallo)", "(LOGCLOSE)"], "PROBEOPEN": ["(PROBEOPEN {f})", "(PROBECLOSE)"], "klein geschrieben": ["(logopen,{f})", "(log,hallo)", "(logclose)"], "mit Leerzeichen": ["( LOGOPEN ,{f})", "(LOG,hallo)", "(LOGCLOSE)"], "gesperrt geschrieben": ["(L O G O P E N,{f})", "(LOG,hallo)", "(LOGCLOSE)"], "Semikolon": [";LOGOPEN,{f}", ";LOG,hallo", ";LOGCLOSE"], "PYRUN/py": ["(PY,open('{f}','w').write('x'))"], "DEBUG": ["(DEBUG,{f})"]}.items()):
    f = z / f"d{i}.txt"; f.unlink(missing_ok=True); [g.mdi(l.format(f=f)) for l in zeilen]
    g.log(f"{name:22s} Datei geschrieben: {f.exists()}")
p = z / "prog.txt"; p.unlink(missing_ok=True); g.programm("p.ngc", f"G21 G90\n(LOGOPEN,{p})\n(LOG,aus einem Programm)\n(LOGCLOSE)\nM2\n"); g.sende("start", zeige=False); time.sleep(1.5); g.log("LOGOPEN im Programm   Datei geschrieben:", p.exists()); g.stop()
