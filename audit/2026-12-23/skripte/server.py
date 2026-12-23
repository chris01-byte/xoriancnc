"""Startet xoriand (mit Testkorrektur) als eigenen Prozess und spricht über WebSocket/HTTP mit ihm."""
import asyncio, json, os, signal, subprocess, sys, time, urllib.request, urllib.error
import websockets
from websockets.asyncio.client import connect

BASE = "http://127.0.0.1:8400"

def http(method, path, body=None, headers=None, timeout=30):
    req = urllib.request.Request(BASE + path, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r: return r.status, r.read()
    except urllib.error.HTTPError as e: return e.code, e.read()
    except Exception as e: return None, str(e).encode()

def put_program(name, text):
    return http("PUT", f"/api/v1/programs/{name}", text.encode(), {"Content-Type": "text/plain; charset=utf-8"})

class Server:
    def __init__(self, *args, python=None, env=None, profile="profiles/sim.toml"):
        code = "import testkorrektur; from xoriand.app import main; raise SystemExit(main(%r))" % (["--profile", profile, *args],)
        self.proc = subprocess.Popen([python or ".venv/bin/python", "-c", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={**os.environ, **(env or {})})
        end = time.monotonic() + 30
        while time.monotonic() < end:
            if self.proc.poll() is not None: raise RuntimeError("xoriand beendet: " + self.proc.stdout.read().decode()[-400:])
            if http("GET", "/api/v1/health", timeout=2)[0] in (200, 503): break
            time.sleep(0.2)
        self.t0 = time.monotonic()
    def log(self, *a): print(f"[{time.monotonic()-self.t0:6.2f}]", *a, flush=True)
    def stop(self, sig=signal.SIGTERM, timeout=30):
        t = time.monotonic()
        if self.proc.poll() is None: self.proc.send_signal(sig)
        try: self.proc.wait(timeout)
        except subprocess.TimeoutExpired: self.proc.kill(); self.proc.wait(); return None
        return time.monotonic() - t

class Client:
    def __init__(self, name="A"): self.name, self.status, self.events, self.waiting, self.count, self.last = name, {}, [], {}, 0, 0.0; self.n = 0; self.closed = None
    async def open(self, **kw):
        self.ws = await connect("ws://127.0.0.1:8400/ws", max_size=None, **kw)
        self.task = asyncio.create_task(self._read()); return self
    async def _read(self):
        try:
            async for raw in self.ws:
                m = json.loads(raw)
                if m["type"] == "status": self.status.update(m["data"]); self.count += 1; self.last = time.monotonic()
                elif m["type"] == "event": self.events.append(m)
                elif m.get("id") in self.waiting: self.waiting.pop(m["id"]).set_result(m)
        except websockets.ConnectionClosed: pass
        self.closed = (self.ws.close_code, self.ws.close_reason)
    async def send(self, action, timeout=20, **params):
        self.n += 1; i = f"{self.name}{self.n}"; f = asyncio.get_running_loop().create_future(); self.waiting[i] = f
        await self.ws.send(json.dumps({"v": 1, "type": "command", "id": i, "action": action, "params": params}))
        r = await asyncio.wait_for(f, timeout); return r["status"] + (" " + r["reason"] if "reason" in r else "")
    async def ready(self, z=-5):
        await asyncio.sleep(0.3); await self.send("machine.enable"); await asyncio.sleep(0.4); await self.send("axis.home", axis="all")
        while not all(self.status.get("homed", {"x": False}).values()): await asyncio.sleep(0.1)
        await asyncio.sleep(1.0)
        if z is not None: await self.send("mdi.execute", line=f"G53 G0 Z{z}"); await asyncio.sleep(1.0)
    def p(self, a="x"): return self.status["position"]["machine"][a]

def halget(pin): return subprocess.run(["halcmd", "getp", pin], capture_output=True, text=True).stdout.strip()
