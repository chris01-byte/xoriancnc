"""VB-14 (UDP/TCP) und alte Antastergebnisse."""
import asyncio, socket, sys, threading
sys.path.insert(0, "service")
from pathlib import Path
from core.profile_manager import _mesa_tcp_reachable
u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); u.bind(("127.0.0.1", 27181)); print("VB-14: Karte antwortet auf UDP 27181, Erkennung des Service meldet erreichbar:", _mesa_tcp_reachable("127.0.0.1"))
from tests.fakes import FakeMachineControl, machine_state
from config.profile import load_profile
from core.commands import MachineCommandService
def cmd(a, **p): return {"v": 1, "type": "command", "id": a, "action": a, "params": p}
async def main():
    c = FakeMachineControl(machine_state()); s = MachineCommandService(c, load_profile(Path("profiles/sim.toml"))); c.probe_contact = lambda *a: 50.0
    await s.execute(cmd("probe.edge", axis="x", direction="plus", wcs="g54"), "A"); await asyncio.sleep(0.1); e = [x for x in s.drain_events() if x["name"] == "probe_result"][0]; print("Messung:", e["data"]["outcome"], e["data"]["result"])
    for a, p in (("machine.disable", {}), ("machine.enable", {}), ("axis.home", {"axis": "all"})): await s.execute(cmd(a, **p), "A")
    r = await s.execute(cmd("probe.apply", result_id=e["data"]["result_id"]), "B"); print("nach Aus/Ein und neuer Referenzfahrt, von anderem Client übernommen:", r["status"], [x for x in c.calls if "apply_probe_wcs" in x])
asyncio.run(main())
