"""Stellt bekannte Befunde am echten LinuxCNC-Simulator nach."""

import asyncio
import sys
import tempfile
from pathlib import Path

import testkorrektur  # noqa: F401
from config.profile import load_profile
from core.commands import MachineCommandService, ProgramDefinition
from core.simulator import SimulatorRuntime
from core.tool_table import ToolTableStore

CUT = "G21\nG90\nM3 S1000\nG0 X10 Y10 Z-10\nG1 Z-20 F600\nG1 X40 F600\nG0 Z-5\nM5\nM2\n"
TOOLS = "G21\nG90\nT1 M6\nG43 H1\nG0 X10\nT2 M6\nG43 H2\nG0 X20\nM2\n"


def tool(number, length):
    return {
        "tool": number,
        "pocket": number,
        "type": "end_mill",
        "length_mm": length,
        "diameter_mm": 6.0,
        "comment": "Prüfwerkzeug",
    }


async def main(case):
    folder = Path(tempfile.mkdtemp())
    text = TOOLS if case == "werkzeug" else CUT
    path = folder / "test.ngc"
    path.write_text(text)
    definition = ProgramDefinition("test.ngc", path, len(text.splitlines()))
    profile = load_profile(Path("profiles/sim.toml"))
    store = ToolTableStore(folder / "runtime")
    store.replace([tool(1, 20.0), tool(2, 30.0)])
    runtime = SimulatorRuntime(
        profile, runtime_directory=folder / "runtime", tool_table_store=store
    )
    service = MachineCommandService(
        runtime, profile, program_resolver=lambda name: definition, tool_table_store=store
    )

    async def send(action, **params):
        command = {"v": 1, "type": "command", "id": action, "action": action, "params": params}
        answer = await service.execute(command, "pruefung")
        print(f"{action} {params}: {answer['status']} {answer.get('reason', '')}")

    def position():
        return runtime.read_state().position

    async def watch(seconds):
        lowest = position()["z"]
        for _ in range(int(seconds * 10)):
            await asyncio.sleep(0.1)
            lowest = min(lowest, position()["z"])
            for message in service.drain_error_messages():
                print("  LinuxCNC:", message)
            for event in service.drain_events():
                print("  Ereignis:", event["name"])
        return lowest

    runtime.start()
    try:
        await send("machine.enable")
        await asyncio.sleep(0.5)
        await send("axis.home", axis="all")
        while not all(service.snapshot()["homed"].values()):
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.5)
        if case == "abheben":
            await send("mdi.execute", line="G0 X20 Y20 Z-20")
            await watch(4)
            before = position()["x"]
            runtime.probe_retract("x", "plus", 2.0)
            await watch(2)
            print(f"X vor dem Abheben {before:.2f}, danach {position()['x']:.2f}, Soll 18.00")
            return
        await send("mdi.execute", line="G0 Z-5")
        await watch(2)
        await send("program.load", name="test.ngc")
        await asyncio.sleep(0.3)
        await send("program.start", dry_run=case == "probelauf")
        if case == "pause":
            await asyncio.sleep(1.5)
            print("Anzeige:", service.snapshot()["program"]["state"])
            await send("program.pause")
        lowest = await watch(10)
        if case == "probelauf":
            lift = profile.program.dry_run_z_lift_mm
            print(f"Tiefster Punkt Z={lowest:.2f}, programmiert -20.00, Anhebung laut Profil {lift}")
    finally:
        runtime.stop()


asyncio.run(main(sys.argv[1]))
