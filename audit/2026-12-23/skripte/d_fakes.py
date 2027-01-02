"""Versuche mit den Stellvertretern des Projekts (Nachweis D): eingespeiste Fehler."""
import asyncio, json, math, struct, sys, time
from dataclasses import replace
from pathlib import Path
sys.path.insert(0, "service")
from tests.fakes import FakeMachineControl, machine_state
from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import load_profile, ModbusRegister
from core.commands import MachineCommandService
from core.modbus import SpindleTelemetryPoller, simulated_source
from websockets.asyncio.client import connect
prof = load_profile(Path("profiles/sim.toml"))
def cmd(action, **params): return {"v": 1, "type": "command", "id": action, "action": action, "params": params}
def ops(c): return [x[0] if isinstance(x, tuple) else x for x in c.calls]
def ready(): return machine_state(machine_state="on", homed=True) if "machine_state" in machine_state.__code__.co_varnames else None
async def d1():
    c = FakeMachineControl(STATE()); s = MachineCommandService(c, prof, 0.2)
    j = cmd("jog.start", axis="x", direction="plus", velocity_mm_min=100.0)
    a = (await s.execute(j, "A"))["status"]; c.failing_operations.add("jog_start"); b = await s.execute(j, "A"); c.failing_operations.clear()
    await asyncio.sleep(0.8); print("VB-09  Jog", a, "| Erneuerung", b["status"], b.get("reason"), "| jog_stop nach 4x Totmannzeit gesendet:", "jog_stop" in ops(c))
async def d2():
    c = FakeMachineControl(STATE()); s = MachineCommandService(c, prof, 0.2)
    await s.execute(cmd("jog.start", axis="x", direction="plus", velocity_mm_min=100.0), "A"); c.failing_operations.add("jog_stop"); await asyncio.sleep(0.5); n = ops(c).count("jog_stop"); c.failing_operations.clear(); await asyncio.sleep(0.8); await s.client_disconnected("A")
    print("NEU    Totmann-Stopp scheitert einmal: Versuche", n, "| spätere Versuche (auch bei Verbindungsverlust):", ops(c).count("jog_stop") - n, "| gemeldet:", s.drain_events())
async def d3():
    c = FakeMachineControl(STATE()); s = MachineCommandService(c, prof, 0.2); c.failing_operations.add("program_stop")
    r = await s.execute(cmd("machine.disable"), "A"); print("VB-10  machine.disable:", r["status"], r.get("reason"), "| disable gesendet:", "disable" in ops(c))
async def d5():
    class Slow(FakeMachineControl):
        def probe_contact_may_block(self): return True
        def probe_contact(self, *a): time.sleep(3.0); return None
    c = Slow(STATE()); s = MachineCommandService(c, prof, 0.2); await s.execute(cmd("probe.edge", axis="x", direction="plus", wcs="g54"), "A"); await asyncio.sleep(0.2)
    t = time.monotonic(); r = await s.execute(cmd("machine.disable"), "A"); print(f"NEU    machine.disable während Antasten (GIL frei gedacht): {r['status']} erst nach {time.monotonic()-t:.1f} s; Reihenfolge der Aufrufe:", [o for o in ops(c) if o in ('program_stop','probe_abort','probe_retract','disable')])
class Src:
    def __init__(self, c): self.c = c; self.extra = {}
    def snapshot(self): 
        d = self.svc.snapshot(); d["spindle"] = {**d["spindle"], **self.extra}; return d
async def server(c, svc):
    src = Src(c); src.svc = svc; srv = StatusWebSocketServer(src, ApiSchemaValidator(), command_handler=svc, host="127.0.0.1", port=0); await srv.start(); return src, srv
async def count(ws, sec):
    n = 0; ev = []; end = time.monotonic() + sec
    while time.monotonic() < end:
        try: m = json.loads(await asyncio.wait_for(ws.recv(), max(0.01, end - time.monotonic())))
        except TimeoutError: break
        except Exception as e: return n, ev, f"{type(e).__name__} {getattr(ws,'close_code',None)}"
        n += m["type"] == "status"
        if m["type"] == "event": ev.append(m["name"])
    return n, ev, "offen"
async def d6():
    for titel, reg, roh in (("rpm_actual = NaN (float32)", {"rpm_actual": float("nan")}, None), ("Umrichterfehler -1 (int16)", {"drive_fault": {"code": -1, "text": "x"}}, None)):
        c = FakeMachineControl(STATE()); svc = MachineCommandService(c, prof, 0.5); src, srv = await server(c, svc)
        async with connect(f"ws://127.0.0.1:{srv.bound_port}/ws") as ws:
            n0 = await count(ws, 0.5); src.extra = reg; n1 = await count(ws, 1.0); await ws.send(json.dumps(cmd("jog.increment", axis="x", direction="plus", distance_mm=1.0, velocity_mm_min=100.0))) if n1[2] == "offen" else None; await asyncio.sleep(0.2)
            print("NEU    Telemetrie", titel, "| vorher", n0[0], "Statusnachrichten/0,5 s | danach", n1[0], "| Verbindung:", n1[2], "| Kommando noch ausgeführt:", "jog_increment" in ops(c))
            if n1[2] != "offen":
                try:
                    async with connect(f"ws://127.0.0.1:{srv.bound_port}/ws") as w2: print("       Neuverbindung:", await count(w2, 0.5))
                except Exception as e: print("       Neuverbindung:", type(e).__name__)
        await srv.close()
async def d7():
    regs = dict(prof.spindle.modbus.registers); regs["drive_fault"] = ModbusRegister(3, "int16", 1.0, "code", "big", "big"); mp = replace(prof.spindle.modbus, registers=regs)
    q = simulated_source(mp); p = SpindleTelemetryPoller(mp, q); q.set_measurement(regs["drive_fault"], -1); p.poll_once(); ev = p.drain_events()
    c = FakeMachineControl(STATE()); svc = MachineCommandService(c, prof, 0.5); src, srv = await server(c, svc)
    async with connect(f"ws://127.0.0.1:{srv.bound_port}/ws") as ws:
        await count(ws, 0.3); orig = c.drain_telemetry_events; c.drain_telemetry_events = lambda: ev; await asyncio.sleep(0.25); c.drain_telemetry_events = orig
        c.error_messages = ["Achse 2 Schleppfehler"]; c.drain_error_messages = lambda m=["Achse 2 Schleppfehler"]: [m.pop()] if m else []
        r = await count(ws, 1.0); print("NEU    Ereignis mit Fehlercode -1:", ev[0]["message"], "| Ereignisverteilung läuft noch:", not srv._event_task.done(), "| danach gemeldeter Schleppfehler kommt an:", "error" in r[1])
    await srv.close()
    regs["drive_fault"] = ModbusRegister(3, "float32", 1.0, "code", "big", "big"); mp = replace(prof.spindle.modbus, registers=regs, poll_interval_ms=50); q = simulated_source(mp); p = SpindleTelemetryPoller(mp, q); p.start(); await asyncio.sleep(0.2)
    q.set_measurement(regs["drive_fault"], float("nan")); await asyncio.sleep(0.3); q.set_measurement(regs["rpm_actual"], 5.0); await asyncio.sleep(0.3)
    print("NEU    Fehlerregister NaN: Abfrage-Thread lebt:", p._thread.is_alive(), "| Anzeige:", p.snapshot().rpm_actual, "U/min (tatsächlich 5), veraltet =", p.snapshot().stale)
async def d11():
    c = FakeMachineControl(STATE()); svc = MachineCommandService(c, prof, 0.5); src, srv = await server(c, svc); msgs = ["joint 2 following error"]; c.drain_error_messages = lambda: [msgs.pop()] if msgs else []
    await asyncio.sleep(0.4)
    async with connect(f"ws://127.0.0.1:{srv.bound_port}/ws") as ws: r = await count(ws, 0.6); print("NEU    Fehlermeldung ohne verbundene Oberfläche: aus LinuxCNC abgeholt:", not msgs, "| spätere Verbindung erhält sie:", "error" in r[1])
    await srv.close()
import inspect; print("machine_state-Signatur:", inspect.signature(machine_state))
def STATE(): return machine_state(machine_state="on", homed={"x": True, "y": True, "z": True}) if "machine_state" in inspect.signature(machine_state).parameters else machine_state()
async def main():
    for f in (d1, d2, d3, d5, d6, d7, d11):
        try: await f()
        except Exception as e: print(f.__name__, "Versuchsfehler:", type(e).__name__, e)
asyncio.run(main())
