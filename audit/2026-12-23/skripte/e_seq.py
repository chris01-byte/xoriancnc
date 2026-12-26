"""Referenzfolge: Lücken in HOME_SEQUENCE; nimmt LinuxCNC an, was das Profil zulässt?"""
import sys, tempfile
from labor import *
seq = sys.argv[1].split(",")
t = open("profiles/sim.toml").read(); parts = t.split("sequence = "); out = parts[0]
for i, p in enumerate(parts[1:]): out += "sequence = " + seq[i] + p[1:]
f = tempfile.mktemp(suffix=".toml", dir="/tmp", prefix="seq"); open(f, "w").write(out)
async def main():
    async with Labor(profile=f) as l:
        await l.send("machine.enable", quiet=True); await asyncio.sleep(0.4); await l.send("axis.home", axis="all"); await asyncio.sleep(7); s = l.show(f"Folge X,Y,Z = {seq}"); l.log("homed", s["homed"]); l.drain()
run(main())
