"""Ein hängender Client (nimmt keine Daten mehr an): Bekommen die anderen noch Ereignisse? Last durch viele Clients."""
from server import *
import socket, base64
def roh():
    s = socket.create_connection(("127.0.0.1", 8400)); s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
    s.sendall(b"GET /ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " + base64.b64encode(os.urandom(16)) + b"\r\n\r\n"); s.recv(200); return s
which = sys.argv[1]
async def main():
    s = Server()
    try:
        a = await Client("A").open(); await a.ready(); await a.send("mdi.execute", line="G53 G0 X10")
        if which == "haengt":
            await asyncio.sleep(3)
            async def fehler(n=3):
                got = 0
                for _ in range(n):
                    e = len(a.events); r = await a.send("mdi.execute", line="M101"); await asyncio.sleep(0.6); got += (len(a.events) > e); assert r == "accepted", r
                return f"{got}/{n} Fehlermeldungen bei A angekommen"
            s.log("ohne hängenden Client:", await fehler())
            await a.send("tool.table.update", tools=[{"tool": i, "pocket": i, "type": "end_mill", "length_mm": 1.0, "diameter_mm": 1.0, "comment": "x" * 100} for i in range(1, 201)])
            h = roh(); s.log("Client H verbunden, liest nicht:", await fehler())
            def frame(t): m = os.urandom(4); b = t.encode(); return bytes([0x81, 0x80 | len(b)]) + m + bytes(c ^ m[i % 4] for i, c in enumerate(b))
            for i in range(120): h.sendall(frame(json.dumps({"v": 1, "type": "command", "id": f"h{i}", "action": "tool.table.get", "params": {}})))
            await asyncio.sleep(2); s.log("Sendepuffer von H voll (im Betrieb durch den Statusstrom nach einiger Zeit):", await fehler())
            n = a.count; await asyncio.sleep(1); s.log("Status bei A läuft weiter:", a.count - n, "Nachrichten/s"); e = len(a.events); h.close(); await asyncio.sleep(2); s.log("H getrennt; nachgeliefert:", len(a.events) - e, "|", await fehler())
        else:
            for N in (1, 5, 10, 20):
                cs = [await Client(f"C{i}").open() for i in range(N - 1)]; await asyncio.sleep(0.5); n = a.count; lat = []; t0 = time.monotonic(); u0 = os.times(); st0 = open(f"/proc/{s.proc.pid}/stat").read().split(); c0 = int(st0[13]) + int(st0[14])
                while time.monotonic() - t0 < 4: t = time.monotonic(); await a.send("override.set", target="feed", value=100); lat.append(time.monotonic() - t); await asyncio.sleep(0.05)
                st1 = open(f"/proc/{s.proc.pid}/stat").read().split(); cpu = (int(st1[13]) + int(st1[14]) - c0) / 100 / (time.monotonic() - t0) * 100
                s.log(f"{N:2d} Clients: {(a.count-n)/(time.monotonic()-t0):.1f} Status/s, Antwort Mittel {sum(lat)/len(lat)*1000:.0f} ms, Max {max(lat)*1000:.0f} ms, CPU des Service {cpu:.0f} %")
                for c in cs: await c.ws.close()
    finally: s.log("Beenden", s.stop(timeout=30))
asyncio.run(main())
