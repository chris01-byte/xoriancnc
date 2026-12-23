"""Laborgerüst der Prüfung: echter Service-Code gegen echtes LinuxCNC 2.9.4 (Simulator)."""

import asyncio
import os
import subprocess
import tempfile
import time
from pathlib import Path

import testkorrektur  # noqa: F401  (umgeht VB-01/VB-02 nur zur Laufzeit)
from config.profile import load_profile
from core.commands import MachineCommandService, ProgramDefinition
from core.simulator import SimulatorRuntime
from core.tool_table import ToolTableStore


def tool(number, length, diameter=6.0, pocket=None):
    return {"tool": number, "pocket": pocket or number, "type": "end_mill",
            "length_mm": length, "diameter_mm": diameter, "comment": "Prüfwerkzeug"}


def halcmd(*args):
    r = subprocess.run(["halcmd", *args], capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()


class Labor:
    def __init__(self, programs=None, tools=None, profile="profiles/sim.toml"):
        self.folder = Path(tempfile.mkdtemp())
        self.defs = {}
        for name, text in (programs or {}).items():
            path = self.folder / name
            path.write_text(text)
            self.defs[name] = ProgramDefinition(name, path, max(1, len(text.splitlines())))
        self.profile = load_profile(Path(profile))
        self.store = ToolTableStore(self.folder / "runtime")
        if tools:
            self.store.replace(tools)
        self.runtime = SimulatorRuntime(
            self.profile, runtime_directory=self.folder / "runtime", tool_table_store=self.store)
        self.service = MachineCommandService(
            self.runtime, self.profile, program_resolver=self._resolve, tool_table_store=self.store)
        self.t0 = time.monotonic()

    def _resolve(self, name):
        if name not in self.defs:
            raise FileNotFoundError(name)
        return self.defs[name]

    def log(self, *args):
        print(f"[{time.monotonic() - self.t0:6.2f}]", *args, flush=True)

    async def __aenter__(self):
        self.runtime.start()
        self.t0 = time.monotonic()
        return self

    async def __aexit__(self, *exc):
        self.runtime.stop()

    async def send(self, action, client="pruefung", quiet=False, **params):
        cmd = {"v": 1, "type": "command", "id": action, "action": action, "params": params}
        t = time.monotonic()
        answer = await self.service.execute(cmd, client)
        if not quiet:
            self.log(f"{action} {params} -> {answer['status']} {answer.get('reason', '')}"
                     f" ({(time.monotonic() - t) * 1000:.0f} ms)")
        return answer

    @property
    def stat(self):
        self.runtime._stat.poll()
        return self.runtime._stat

    def pos(self):
        return self.runtime.read_state().position

    def show(self, note=""):
        s = self.service.snapshot()
        st = self.stat
        p = s["position"]["machine"]
        self.log(note, "Zustand", s["machine_state"], "Modus", s["mode"], "busy", s["busy"],
                 "Programm", s["program"]["state"], "dry_run", s["program"]["dry_run"],
                 "interp", st.interp_state, f"X{p['x']:.3f} Y{p['y']:.3f} Z{p['z']:.3f}")
        return s

    def drain(self):
        out = [("LinuxCNC", m) for m in self.service.drain_error_messages()]
        out += [("Ereignis", e["name"], e["severity"], e["message"]) for e in self.service.drain_events()]
        for item in out:
            self.log("  ", *item)
        return out

    async def wait_still(self, timeout=20.0, settle=0.3):
        end = time.monotonic() + timeout
        last = self.pos(); still = time.monotonic()
        while time.monotonic() < end:
            await asyncio.sleep(0.05)
            now = self.pos()
            if any(abs(now[a] - last[a]) > 1e-4 for a in "xyz"):
                still = time.monotonic()
            last = now
            if time.monotonic() - still > settle:
                return True
        return False

    async def ready(self, z=-5):
        await self.send("machine.enable", quiet=True)
        await asyncio.sleep(0.4)
        await self.send("axis.home", quiet=True, axis="all")
        while not all(self.service.snapshot()["homed"].values()):
            await asyncio.sleep(0.05)
        await self.wait_still()
        if z is not None:
            await self.send("mdi.execute", quiet=True, line=f"G53 G0 Z{z}")
            await self.wait_still()
        self.drain()
        self.t0 = time.monotonic()
        self.log("bereit (referenziert)")


def run(coro):
    asyncio.run(coro)
