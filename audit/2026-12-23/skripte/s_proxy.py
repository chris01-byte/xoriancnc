"""LAN-Modus mit Reverse-Proxy auf demselben Rechner (üblicher Weg für TLS): Welche Rolle erhält ein Gerät aus dem LAN?"""
from server import *
import hashlib, secrets, random
def cfg(pin):
    salt = secrets.token_bytes(16); d = hashlib.scrypt(pin.encode(), salt=salt, n=16384, r=8, p=1, dklen=32); p = os.path.expanduser("~/lan.toml")
    open(p, "w").write(f'[lan_access]\npin_hash = "scrypt$16384$8$1${salt.hex()}${d.hex()}"\n'); os.chmod(p, 0o600); return p
async def main():
    prof = os.path.expanduser("~/lan-sim.toml"); open(prof, "w").write(open("profiles/sim.toml").read().replace('bind_address = "127.0.0.1"', 'bind_address = "0.0.0.0"')); s = Server("--lan-access-config", cfg("7319"), profile=prof)
    async def leiten(r, w):
        r2, w2 = await asyncio.open_connection("127.0.0.1", 8400)
        async def pumpe(a, b):
            while d := await a.read(65536): b.write(d); await b.drain()
            b.close()
        await asyncio.gather(pumpe(r, w2), pumpe(r2, w), return_exceptions=True)
    px = await asyncio.start_server(leiten, "10.9.9.9", 9000)
    try:
        for titel, port in (("direkt", 8400), ("über Proxy", 9000)):
            w = await connect(f"ws://10.9.9.9:{port}/ws")
            try: m = json.loads(await asyncio.wait_for(w.recv(), 1.5)); s.log(f"LAN-Gerät {titel}, ohne PIN: Rolle {m['data']['access']['role']}")
            except TimeoutError: s.log(f"LAN-Gerät {titel}, ohne PIN: keine Daten, Anmeldung verlangt")
    finally: s.stop()
asyncio.run(main())
