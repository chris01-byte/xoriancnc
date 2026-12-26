"""Welche Attribute der Statusschnittstelle, auf die der Service baut, gibt es wirklich?"""
import linuxcnc
from labor import *
async def main():
    async with Labor() as l:
        s = l.stat
        for n in ["tool_prepped","pocket_prepped","tool_in_spindle","actual_position","probed_position","g5x_index","motion_line","rotation_xy","dtg","homed","task_state","interp_state","feedrate","rapidrate","single_block","file","inpos","probe_tripped","probing","probe_val","tool_table"]:
            v = getattr(s, n, "FEHLT")
            print(f"{n}: {'FEHLT' if isinstance(v,str) and v=='FEHLT' else type(v).__name__}")
        print("spindle[0]:", sorted(s.spindle[0].keys()))
        print("tool_table[0..1]:", s.tool_table[:2])
        print("INTERP:", {k:getattr(linuxcnc,k) for k in ("INTERP_IDLE","INTERP_READING","INTERP_PAUSED","INTERP_WAITING")})
run(main())
