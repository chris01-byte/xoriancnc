"""VB-01/VB-02 getrennt: Was passiert, wenn nur einer der beiden Fehler umgangen wird?"""
import sys, time, tempfile
from pathlib import Path
import testkorrektur as tk
import core.simulator as sim
from config.profile import load_profile
mode = sys.argv[1]
if mode == "nur_vb02":      # INI bleibt im Original (ohne EMCIO)
    sim._render_ini = tk._original_render_ini
elif mode == "nur_vb01":    # Statusverbindung bleibt im Original
    import importlib, inspect
    src = Path(sim.__file__).read_text()
    ns = {}
    ref = importlib.util.spec_from_file_location("orig_sim", sim.__file__)
    m = importlib.util.module_from_spec(ref); sys.modules["orig_sim"] = m; ref.loader.exec_module(m)
    sim.SimulatorRuntime._wait_until_ready = m.SimulatorRuntime._wait_until_ready
rt = sim.SimulatorRuntime(load_profile(Path("profiles/sim.toml")), runtime_directory=Path(tempfile.mkdtemp()))
t = time.monotonic()
try:
    if mode == "nur_vb02":
        import linuxcnc
        def wait(self):
            time.sleep(4)
            self._stat = linuxcnc.stat(); self._stat.poll(); self._command = linuxcnc.command(); self._error_channel = linuxcnc.error_channel()
        sim.SimulatorRuntime._wait_until_ready = wait
    rt.start(); print("Start gelungen nach %.1f s" % (time.monotonic() - t))
    s = rt._stat; s.poll(); print("task_state", s.task_state, "g5x_index", s.g5x_index)
    rt.enable(); time.sleep(1); s.poll(); print("nach machine.enable: task_state", s.task_state, "(4 = eingeschaltet)")
    print("Fehlermeldungen:", rt.drain_error_messages())
    try: print("snapshot:", rt.snapshot()["machine_state"])
    except Exception as e: print("snapshot-Fehler:", str(e)[:120])
except Exception as e:
    print("Start gescheitert nach %.1f s:" % (time.monotonic() - t), str(e)[:160])
finally:
    rt.stop()
