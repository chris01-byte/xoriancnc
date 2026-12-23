"""Zweites Referenzkommando während laufender Referenzfahrt (busy ist fälschlich false)."""
from labor import *
async def main():
    async with Labor() as l:
        await l.send("machine.enable", quiet=True); await asyncio.sleep(0.4)
        await l.send("axis.home", axis="all"); await asyncio.sleep(1.2)
        s = l.show("während"); l.log("homed", s["homed"])
        await l.send("axis.home", axis="x")
        for d in (1, 4, 8):
            await asyncio.sleep(d); s = l.show(f"+{d}s"); l.log("homed", s["homed"], "joint homing:", [j["homing"] for j in l.stat.joint[:3]]); l.drain()
        await l.send("axis.home", axis="all"); await asyncio.sleep(9); s = l.show("nach erneutem home all"); l.log("homed", s["homed"]); l.drain()
run(main())
