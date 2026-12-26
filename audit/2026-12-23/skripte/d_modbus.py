"""P10: echter pymodbus-RTU-Weg über ein Pseudo-Terminal; Gegenstelle zeichnet Funktionscodes auf."""
import os, pty, struct, sys, threading, time, tty
from core.modbus import PymodbusRtuSource, SpindleTelemetryPoller
from config.profile import ModbusProfile, ModbusRegister
def crc(b):
    c = 0xFFFF
    for x in b:
        c ^= x
        for _ in range(8): c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
    return struct.pack("<H", c)
m, s = pty.openpty(); tty.setraw(m); tty.setraw(s); regs = {0: 0xFFFF, 1: 24, 2: 365, 3: 0}; stumm = threading.Event(); codes = []
def slave():
    buf = b""
    while True:
        try: buf += os.read(m, 64)
        except OSError: return
        while len(buf) >= 8:
            f, buf = buf[:8], buf[8:]; codes.append(f[1]); a, n = struct.unpack(">HH", f[2:6])
            if stumm.is_set(): continue
            d = b"".join(struct.pack(">H", regs[a + i]) for i in range(n)); r = bytes([f[0], 3, len(d)]) + d; os.write(m, r + crc(r))
threading.Thread(target=slave, daemon=True).start()
R = lambda a, t, k, u: ModbusRegister(a, t, k, u, "big", "big")
p = ModbusProfile("rtu", os.ttyname(s), 9600, "N", 1, 250, 200, 3, {"rpm_actual": R(0, "int16", 1.0, "rpm"), "current_a": R(1, "uint16", 0.1, "A"), "temp_c": R(2, "int16", 0.1, "C"), "drive_fault": R(3, "uint16", 1.0, "code")}, {0: "ok"})
q = SpindleTelemetryPoller(p, PymodbusRtuSource(p)); q.start(); time.sleep(1.2); t = q.snapshot(); print("Lesen über RTU:", t)
regs[0] = 0x8000; time.sleep(0.8); print("Grenzwert 0x8000 als int16:", q.snapshot().rpm_actual); regs[3] = 65535; time.sleep(0.8); print("Fehlercode 0xFFFF als uint16:", q.snapshot().fault_code, [e["message"] for e in q.drain_events()])
stumm.set(); t0 = time.monotonic()
while not q.snapshot().stale and time.monotonic() - t0 < 10: time.sleep(0.05)
print(f"Gegenstelle verstummt: veraltet nach {time.monotonic()-t0:.1f} s, link {q.snapshot().link},", [e["message"][:90] for e in q.drain_events()]); stumm.clear(); regs[3] = 0; time.sleep(1.5); print("Gegenstelle wieder da:", q.snapshot().stale, q.snapshot().link)
t0 = time.monotonic(); q.stop(); print(f"Beenden {time.monotonic()-t0:.2f} s; benutzte Funktionscodes:", sorted(set(codes)), "(3 = nur Lesen)")
