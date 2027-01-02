"""LAN-Freigabe: Wie schnell lässt sich die PIN durchprobieren? Reaktionszeit des Service dabei. Rolle Beobachten."""
from server import *
import hashlib, secrets, random
def cfg(pin):
    salt = secrets.token_bytes(16); d = hashlib.scrypt(pin.encode(), salt=salt, n=16384, r=8, p=1, dklen=32); p = os.path.expanduser("~/lan.toml")
    open(p, "w").write(f'[lan_access]\npin_hash = "scrypt$16384$8$1${salt.hex()}${d.hex()}"\n'); os.chmod(p, 0o600); return p
async def main():
    prof = os.path.expanduser("~/lan-sim.toml"); open(prof, "w").write(open("profiles/sim.toml").read().replace('bind_address = "127.0.0.1"', 'bind_address = "0.0.0.0"'))
    subprocess.run(["/usr/sbin/ip", "addr"], capture_output=True)
    ip = "10.9.9.9"; s = Server("--lan-access-config", cfg("7319"), profile=prof)
    url = f"ws://{ip}:8400/ws"
    try:
        a = await Client("Kiosk").open(); await a.ready(); s.log("Kiosk (localhost):", a.status["access"])
        async def versuch(pin, role="observer"):
            w = await connect(url); await w.send(json.dumps({"v": 1, "type": "access.authenticate", "id": "x", "role": role, "pin": pin})); return w
        # Angreifer wartet die verzögerte Ablehnung nicht ab, sondern öffnet neue Verbindungen
        t0 = time.monotonic(); n = 0; treffer = None; lat = []; pins = [f"{i:04d}" for i in range(7200, 7400)]; offen = []; lock = asyncio.Semaphore(24)
        async def einer(pin):
            nonlocal n, treffer
            async with lock:
                if treffer: return
                w = await versuch(pin, "operator"); n += 1
                try:
                    m = json.loads(await asyncio.wait_for(w.recv(), 2.0)); 
                    if m.get("status") == "accepted": treffer = (pin, m["role"], time.monotonic() - t0, w); return
                except (TimeoutError, Exception): pass
                asyncio.create_task(w.close())
        async def messen():
            while treffer is None and time.monotonic() - t0 < 45:
                t = time.monotonic(); await a.send("override.set", timeout=60, target="feed", value=100); lat.append(time.monotonic() - t); await asyncio.sleep(0.1)
        mt = asyncio.create_task(messen()); await asyncio.gather(*(einer(p) for p in pins)); await mt
        dt = time.monotonic() - t0; s.log(f"{n} Versuche in {dt:.1f} s = {n/dt:.1f}/s -> alle 10000 vierstelligen PINs in höchstens {10000/(n/dt)/60:.0f} min; Treffer:", treffer[:3] if treffer else None); s.log(f"Reaktionszeit des Kiosks währenddessen: Mittel {sum(lat)/len(lat)*1000:.0f} ms, Maximum {max(lat)*1000:.0f} ms")
        w = await versuch("7319", "observer"); m = json.loads(await w.recv()); s.log("Rolle observer mit derselben PIN:", m["status"], m.get("role")); tok = {"X-Xorian-Access": m["access_token"]}
        await w.send(json.dumps({"v": 1, "type": "command", "id": "c", "action": "program.stop", "params": {}}))
        while (m := json.loads(await w.recv())).get("type") != "command.response": pass
        s.log("Beobachter sendet program.stop:", m["status"], m.get("reason"))
        await w.send(json.dumps({"v": 1, "type": "access.authenticate", "id": "y", "role": "operator", "pin": "7319"}))
        while (m := json.loads(await w.recv())).get("type") != "access.response": pass
        s.log("Beobachter meldet sich mit derselben PIN als operator an:", m["status"], m.get("role"))
        import urllib.request
        def h(method, path, hd=None, body=None):
            try: return urllib.request.urlopen(urllib.request.Request(f"http://{ip}:8400{path}", data=body, method=method, headers=hd or {}), timeout=20).status
            except urllib.error.HTTPError as e: return e.code
        s.log("HTTP aus dem LAN ohne Token: programs", h("GET", "/api/v1/programs"), "profiles", h("GET", "/api/v1/profiles"), "health", h("GET", "/api/v1/health"), "| mit Beobachter-Token (jetzt operator): programs", h("GET", "/api/v1/programs", tok))
    finally: s.stop()
asyncio.run(main())
