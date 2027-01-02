"""Laden, prüfen, starten, verfolgen: das Programm aus Sicht des Service (ADR-0026)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from config.profile import MachineProfile
from core.commands import MachineCommandService
from core.machine.control import Answer, ControlUnavailableError
from core.machine_notes import Notes
from core.preview.job import (
    Extent,
    PreviewError,
    PreviewJob,
    SpindleSpeed,
    Summary,
    UsedTool,
)
from core.preview.service import PreviewOutdatedError
from core.program_store import ProgramStore, ProgramStoreError
from core.state_machine import COORDINATE_SYSTEMS
from core.tool_data import AbortedChange, ToolData, ToolsInUse
from core.tool_table import ToolTableStore
from core.work_place import Area, Leg, Meeting, Program, Whereabouts, WorkPlace, Zero
from core.zero_history import Cause, Change, Record
from core.zero_points import FIXED_PLACES, LastingShift, SystemUse, ZeroPoints, origin_number
from core.zeroed_with import ZeroedWith
from tests import mesa_profiles
from tests.fakes import (
    FakeMachineControl,
    FakePreviews,
    command_service,
    execute,
    start_params,
    start_program,
    stored_programs,
    way_in,
    way_in_the_system_that_holds,
    way_without_shift,
)
from tests.overwriting import delete_program, replace_program

FITS = Summary((Extent(0.0, 10.0), Extent(0.0, 10.0), Extent(-10.0, 0.0)))
TOO_FAR = Summary((Extent(0.0, 900.0, None, 3), *FITS.extents[1:]))
PROBES = Summary(FITS.extents, probing_line=2)


class Shop:
    """Der Kommandodienst mit nachgebildeter Maschine, Ablage und Vorschau."""

    def __init__(self, directory: Path, profile: MachineProfile | None = None) -> None:
        self.control = FakeMachineControl()
        self.previews = FakePreviews()
        self.store: ProgramStore = stored_programs(directory, "part.ngc", "other.ngc")
        self.service: MachineCommandService = command_service(
            self.control, profile, programs=self.store, previews=self.previews
        )

    def run(self, action: str, params: dict[str, object] | None = None) -> dict[str, object]:
        return asyncio.run(execute(self.service, action, params))

    def load(self, name: str = "part.ngc") -> None:
        assert self.run("program.load", {"name": name})["status"] == "accepted"

    def check(self) -> dict[str, object]:
        response = self.run("program.check")
        assert response["status"] == "accepted", response
        return response

    def start(self, *confirmed: str) -> dict[str, object]:
        return asyncio.run(start_program(self.service, confirmed))

    @property
    def program(self) -> dict[str, object]:
        """Der Programmteil des Status, so wie ihn die Oberfläche sieht."""
        self.service.drain_events()
        program = self.service.snapshot()["program"]
        assert isinstance(program, dict)
        return program

    def source_becomes(self, state: str) -> None:
        """Nach der gespeicherten Datei sieht der Service nebenher."""
        deadline = time.monotonic() + 5.0
        while self.program["source"] != state:
            assert time.monotonic() < deadline, self.program["source"]
            time.sleep(0.01)

    @property
    def revision(self) -> object:
        self.service.drain_events()
        return self.service.snapshot()["preview_revision"]


@pytest.fixture
def shop(tmp_path: Path) -> Shop:
    return Shop(tmp_path)


def _codes(response: dict[str, object]) -> list[object]:
    check = response["data"]
    assert isinstance(check, dict)
    return [finding["code"] for finding in check["findings"]]


# ---- Laden ---------------------------------------------------------------------------------------


def test_linuxcnc_opens_the_copy_and_never_the_stored_file(shop: Shop, tmp_path: Path) -> None:
    """# SAFETY: Das Original darf sich im Lauf ändern (B-36)."""
    text = shop.store.read("part.ngc")
    shop.load()

    name, params = shop.control.requests[0]
    path = Path(str(params["path"]))
    assert (name, params["name"], path.read_text(encoding="utf-8")) == (
        "program.load",
        "part.ngc",
        text,
    )
    assert tmp_path not in path.parents

    replace_program(shop.store, "part.ngc", "M2\n")
    assert path.read_text(encoding="utf-8") == text
    delete_program(shop.store, "part.ngc")
    assert path.read_text(encoding="utf-8") == text


def test_the_status_describes_the_loaded_version(shop: Shop) -> None:
    before = shop.program
    assert (before["checksum"], before["loaded_at"], before["source"]) == (None, None, None)

    shop.load()
    loaded = shop.program

    assert loaded["total_lines"] == 8
    assert loaded["source"] == "unchanged"
    assert len(str(loaded["checksum"])) == 64
    assert datetime.fromisoformat(str(loaded["loaded_at"])).tzinfo is not None

    replace_program(shop.store, "part.ngc", "M2\n")
    shop.service.programs.source_changed("part.ngc")
    shop.source_becomes("changed")
    assert shop.program["checksum"] == loaded["checksum"]

    delete_program(shop.store, "part.ngc")
    shop.service.programs.source_changed("part.ngc")
    shop.source_becomes("deleted")


def test_a_slow_disk_does_not_make_a_command_late(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Der Maschinenprozess verwirft, was über 0,5 s unterwegs war. Brauchte schon das Lesen so
    lang, ließ sich gar kein Programm mehr laden."""
    read = shop.store.read

    def slowly(name: str) -> str:
        time.sleep(0.2)
        return read(name)

    monkeypatch.setattr(shop.store, "read", slowly)
    arrived_at = time.monotonic() - 0.1
    command = {"v": 1, "type": "command", "id": "load", "action": "program.load"}

    response = asyncio.run(
        shop.service.execute({**command, "params": {"name": "part.ngc"}}, "ui", arrived_at)
    )

    assert response["status"] == "accepted"
    (sent_at,) = shop.control.sent_at
    assert sent_at is not None and arrived_at + 0.2 <= sent_at <= time.monotonic() - 0.09


def test_a_load_whose_answer_got_lost_is_not_startable(shop: Shop) -> None:
    """# SAFETY: LinuxCNC hat dann die neue Fassung offen, der Service kennt nur die alte."""
    shop.load()
    checked = shop.check()
    replace_program(shop.store, "part.ngc", "G1 Z-50 F100\nM2\n")
    lose_answers = shop.control.request

    def without_answer(*arguments: object, **options: object) -> object:
        lose_answers(*arguments, **options)  # type: ignore[arg-type]
        raise ControlUnavailableError("Der Maschinenprozess hat nicht geantwortet.")

    shop.control.request = without_answer  # type: ignore[assignment,method-assign]
    assert shop.run("program.load", {"name": "part.ngc"})["status"] == "rejected"
    shop.control.request = lose_answers  # type: ignore[method-assign]

    assert shop.program["name"] == "part.ngc"
    assert (shop.program["checksum"], shop.program["source"]) == (None, None)
    assert shop.run("program.check")["reason"] == "program_not_loaded"
    assert shop.run("program.start", start_params(checked))["reason"] == "check_outdated"

    shop.load()
    assert shop.check()["status"] == "accepted"


def test_a_refused_program_leaves_the_loaded_one(shop: Shop) -> None:
    shop.load()
    path = Path(str(shop.control.requests[0][1]["path"]))
    shop.control.answers["program.load"] = Answer("busy")

    assert shop.run("program.load", {"name": "other.ngc"})["reason"] == "busy"

    assert shop.program["name"] == "part.ngc"
    assert path.exists()


@pytest.mark.parametrize("second", [None, "busy"], ids=["accepted", "refused"])
def test_two_loads_at_once_never_remove_the_open_copy(shop: Shop, second: str | None) -> None:
    """# SAFETY: Zwei Geräte oder ein prellender Touchscreen. Der Status sagte „geladen“, und der
    Start scheiterte, weil die Datei fehlte."""

    async def scenario() -> None:
        loads = [
            asyncio.create_task(execute(shop.service, "program.load", {"name": name}))
            for name in ("part.ngc", "other.ngc")
        ]
        opening = shop.control.open
        for number, reason in enumerate((None, second), start=1):
            while len(opening) < number:
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.3)  # So lange hätte das andere Zeit, dazwischenzukommen.
            assert len(opening) == number, "eins nach dem anderen"
            opening[-1].set_result(Answer(reason))
        await asyncio.gather(*loads)

    shop.control.silent = {"program.load"}
    asyncio.run(scenario())

    opened = shop.service.programs.copy
    assert opened is not None and opened.path.exists()
    assert opened.name == ("other.ngc" if second is None else "part.ngc")
    assert len(list(opened.path.parent.parent.iterdir())) == 1


def test_the_old_copy_goes_once_the_new_one_is_open(shop: Shop) -> None:
    shop.load()
    shop.load("other.ngc")

    paths = [Path(str(params["path"])) for _, params in shop.control.requests]
    assert [path.exists() for path in paths] == [False, True]


# ---- Prüfen --------------------------------------------------------------------------------------


def test_checked_is_the_loaded_version_not_the_stored_one(shop: Shop) -> None:
    """# SAFETY: Sonst gälte die Prüfung einem anderen Programm als dem, das gleich fährt."""
    text = shop.store.read("part.ngc")
    shop.load()
    replace_program(shop.store, "part.ngc", "M2\n")

    shop.check()
    asyncio.run(shop.service.programs.preview())

    assert [job.program for job in shop.previews.jobs] == [text.encode()] * 2


def test_a_check_uses_the_state_of_the_machine(shop: Shop) -> None:
    """# SAFETY: Lage, Nullpunkt und Werkzeug entscheiden, wohin das Programm fährt."""
    shop.load()
    shop.control.positions = {"x": 12.0, "y": 34.0, "z": -5.0}
    shop.control.active_wcs = "g55"
    shop.control.tool_number, shop.control.tool_length_mm = 5, 42.0
    shop.control.parameters = b"5241\t7.0\n"

    data = shop.check()["data"]

    job = shop.previews.jobs[-1]
    assert job.start.position_mm == (12.0, 34.0, -5.0)
    assert (job.start.offsets, job.start.tool) == (shop.control.offsets, 5)
    assert (job.start.offsets.wcs, job.start.offsets.tool[2]) == ("g55", 42.0)
    assert job.parameters == b"5241\t7.0\n"
    assert job.program == shop.store.read("part.ngc").encode()
    # Aus dem Simulatorprofil: 3000 und 1500 mm/min.
    assert job.dynamics.velocities_mm_s == (50.0, 50.0, 25.0)
    assert isinstance(data, dict)
    assert data["origin"]["wcs"] == "g55"
    assert data["axes"]["x"] == {
        "min_mm": 0.0,
        "max_mm": 10.0,
        "travel_min_mm": 0.0,
        "travel_max_mm": 400.0,
    }


@pytest.mark.parametrize(
    ("prepare", "reason"),
    [
        (lambda shop: None, "program_not_loaded"),
        (lambda shop: (shop.load(), setattr(shop.control, "activity", "off")), "not_enabled"),
        (lambda shop: (shop.load(), setattr(shop.control, "activity", "program")), "busy"),
        (lambda shop: (shop.load(), shop.control.homed.update(x=False)), "not_homed"),
        (lambda shop: (shop.load(), shop.control.fail()), "control_failed"),
    ],
)
def test_a_check_is_possible_whenever_a_start_is(
    shop: Shop, prepare: Callable[[Shop], object], reason: str
) -> None:
    prepare(shop)

    assert shop.run("program.check")["reason"] == reason
    assert shop.previews.jobs == []


def test_the_dialog_says_which_tool_was_in_the_spindle_before_the_restart(shop: Shop) -> None:
    """LinuxCNC beginnt mit einer leeren. Hat jemand nachgesehen, ist das von vorhin erledigt."""
    shop.control.tools = ToolsInUse((ToolData(3, 45.0, 6.0),))
    shop.control.notes.change(tool_in_spindle=3)
    shop.previews.summary = replace(FITS, uncompensated=(UsedTool(0, 1),))
    shop.load()

    def says() -> str:
        findings = shop.check()["data"]["findings"]  # type: ignore[index]
        return " ".join(one["message"] for one in findings if one["code"] == "tool_length_unused")

    shop.control.tool_told = False
    assert "Zuletzt steckte T3." in says()
    shop.control.tool_told = True
    assert says().startswith("Laut Steuerung ist kein Werkzeug in der Spindel.")


@pytest.mark.parametrize(
    ("notes", "is_blocked"),
    [
        ({"tool_in_spindle": 98, "probe_tool": 98}, True),
        ({"tool_in_spindle": 3, "probe_tool": 99}, False),
    ],
)
def test_a_probe_that_had_another_number_may_still_be_in(
    shop: Shop, notes: dict[str, int], is_blocked: bool
) -> None:
    """# SAFETY: Was unter einem anderen Profil aufgeschrieben ist, sagt nicht, ob er steckt."""
    shop.control.notes.change(**notes)
    shop.previews.summary = replace(FITS, turning_tools=(UsedTool(0, 2),))
    shop.load()
    shop.control.tool_told, shop.control.tool_number = False, 0
    assert ("probe_in_spindle" in _codes(shop.check())) is is_blocked


def test_a_check_uses_the_tools_linuxcnc_has(tmp_path: Path) -> None:
    """# SAFETY: Nicht die einer Tabelle, die erst unterwegs ist oder abgelehnt wird."""
    shop = Shop(tmp_path)
    shop.service = command_service(
        shop.control,
        programs=shop.store,
        previews=shop.previews,
        tools=ToolTableStore(tmp_path / "tools"),
    )
    shop.load()
    tool = {"tool": 5, "pocket": 1, "type": "drill", "diameter_mm": 4.0, "comment": ""}
    shop.run("tool.table.update", {"tools": [{**tool, "length_mm": 50.0}]})
    shop.control.silent.add("tool.table.update")

    async def both() -> None:
        update = {"tools": [{**tool, "length_mm": 10.0}]}
        updating = asyncio.create_task(execute(shop.service, "tool.table.update", update))
        while not shop.control.open:
            await asyncio.sleep(0.001)
        assert (await execute(shop.service, "program.check"))["status"] == "accepted"
        shop.control.open[-1].set_result(Answer("not_executed"))
        assert (await updating)["reason"] == "not_executed"

    asyncio.run(both())

    assert [tool.length_mm for tool in shop.previews.jobs[-1].tools] == [50.0]


def test_a_tool_that_only_linuxcnc_has_changed_is_asked_for_until_somebody_saves_it(
    tmp_path: Path,
) -> None:
    """# SAFETY: „G10 L1“ geht am Service vorbei, die Tabelle zeigt weiter die alte Länge."""
    shop = Shop(tmp_path)
    shop.service = command_service(
        shop.control,
        programs=shop.store,
        previews=shop.previews,
        tools=ToolTableStore(tmp_path / "tools"),
    )
    shop.previews.summary = replace(shop.previews.summary, tools=(UsedTool(5, 1),))
    shop.load()
    tool = {"tool": 5, "pocket": 1, "type": "drill", "diameter_mm": 4.0, "comment": ""}
    shop.run("tool.table.update", {"tools": [{**tool, "length_mm": 50.0}]})
    assert _codes(shop.check()) == []

    shop.control.tools = ToolsInUse((ToolData(5, 14.0, 4.0),))
    checked = shop.check()
    assert _codes(checked) == ["tool_data_differs"]
    assert shop.run("program.start", start_params(checked))["reason"] == "confirmation_required"

    shop.run("tool.table.update", {"tools": [{**tool, "length_mm": 50.0}]})
    assert _codes(shop.check()) == []


def test_a_program_loaded_meanwhile_is_not_the_checked_one(shop: Shop) -> None:
    """# SAFETY: Die Prüfung dauert bis zu 20 s, ein zweites Bediengerät kann neu laden."""
    shop.load()
    shop.previews.meanwhile = lambda: execute(shop.service, "program.load", {"name": "other.ngc"})

    assert shop.run("program.check")["reason"] == "check_outdated"


def test_a_command_during_the_check_makes_it_worthless(shop: Shop) -> None:
    """# SAFETY: Auch der Nullpunkt kann sich ändern, während die Vorschau noch rechnet."""
    shop.load()
    shop.previews.meanwhile = lambda: execute(
        shop.service, "wcs.zero_axis", {"axis": "z", "wcs": "g54"}
    )
    checked = shop.check()
    shop.previews.meanwhile = None

    assert shop.run("program.start", start_params(checked))["reason"] == "check_outdated"


# ---- Starten -------------------------------------------------------------------------------------


def test_a_checked_program_starts_with_the_revision_of_its_check(shop: Shop) -> None:
    shop.load()
    revision = shop.control.revision
    checked = shop.check()

    assert shop.run("program.start", start_params(checked))["status"] == "accepted"

    name, order = shop.control.requests[-1]
    assert (name, order["revision"]) == ("program.start", revision)
    # SAFETY: Verlässt eine Achse diesen Bereich, hält der Maschinenprozess an.
    assert order["checked_range"] == {
        "min": {"x": 0.0, "y": 0.0, "z": -10.0},
        "max": {"x": 10.0, "y": 10.0, "z": 0.0},
    }


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("mdi.execute", {"line": "G0 X1"}),
        ("wcs.set_active", {"wcs": "g55"}),
        ("wcs.zero_axis", {"axis": "z", "wcs": "g54"}),
        ("axis.home", {"axis": "all"}),
        ("program.load", {"name": "part.ngc"}),
        ("machine.disable", {}),
    ],
)
def test_a_start_after_a_change_is_refused(
    shop: Shop, action: str, params: dict[str, object]
) -> None:
    """# SAFETY: Die Kennung gilt nur für den Stand, bei dem die Prüfung begann."""
    shop.load()
    checked = shop.check()
    shop.run(action, params)
    shop.control.activity = "idle"

    response = shop.run("program.start", start_params(checked))

    assert response["reason"] == "check_outdated"
    assert shop.control.program["state"] != "active"


@pytest.mark.parametrize("summary", [TOO_FAR, PROBES])
def test_an_old_finding_no_longer_counts(shop: Shop, summary: Summary) -> None:
    """Sonst hieße es „gesperrt“, obwohl der Bediener den Grund gerade beseitigt hat."""
    shop.load()
    shop.previews.summary = summary
    checked = shop.check()
    shop.run("wcs.zero_axis", {"axis": "x", "wcs": "g54"})
    shop.control.activity = "idle"

    assert shop.run("program.start", start_params(checked))["reason"] == "check_outdated"


def test_overrides_do_not_spoil_a_check(shop: Shop) -> None:
    shop.load()
    checked = shop.check()
    shop.run("override.set", {"target": "feed", "value": 50.0})
    shop.run("program.set_single_block", {"enabled": True})

    assert shop.run("program.start", start_params(checked))["status"] == "accepted"


def test_an_unknown_or_used_check_starts_nothing(shop: Shop) -> None:
    """# SAFETY"""
    shop.load()
    made_up = {"check_id": "made-up", "mode": "normal", "confirmed": []}
    assert shop.run("program.start", made_up)["reason"] == "check_outdated"

    checked = shop.check()
    revision = shop.control.revision
    assert shop.run("program.start", start_params(checked))["status"] == "accepted"
    shop.control.activity, shop.control.program["state"] = "idle", "finished"
    # Der Status hinkt bis zu 40 ms hinterher. Der Zähler darin ist dann noch der alte.
    shop.control.revision = revision

    assert shop.run("program.start", start_params(checked))["reason"] == "check_outdated"
    assert shop.control.names.count("program.start") == 1


def test_a_blocking_finding_cannot_be_confirmed_away(shop: Shop) -> None:
    """# SAFETY: Die Oberfläche graut den Knopf aus, aber darauf verlässt sich niemand."""
    shop.load()
    shop.previews.summary = TOO_FAR
    checked = shop.check()
    assert _codes(checked) == ["travel_exceeded"]

    response = shop.run("program.start", start_params(checked, ["travel_exceeded"]))

    assert response["reason"] == "start_blocked"
    assert "900" in str(response["message"])
    assert "program.start" not in shop.control.names


def test_every_warning_needs_its_confirmation(shop: Shop) -> None:
    """# SAFETY"""
    shop.load()
    shop.previews.summary = PROBES
    checked = shop.check()

    refused = shop.run("program.start", start_params(checked, ["wcs_changed"]))
    assert refused["reason"] == "confirmation_required"
    assert "program.start" not in shop.control.names

    assert shop.run("program.start", start_params(checked, ["probing"]))["status"] == "accepted"


def test_without_a_preview_a_confirmed_start_is_possible(shop: Shop) -> None:
    """Ein Programm zum Warmlaufen endet nie und hat deshalb keine Vorschau."""
    shop.load()
    shop.previews.error = PreviewError("Das Programm ist endlos.", reason="preview_limit")
    checked = shop.check()
    assert _codes(checked) == ["preview_failed"]
    assert shop.run("program.start", start_params(checked))["reason"] == "confirmation_required"

    accepted = shop.run("program.start", start_params(checked, ["preview_failed"]))

    assert accepted["status"] == "accepted"
    shop.control.program.update(line=2, travelled_mm=50.0)
    program = shop.program
    assert (program["progress"], program["path_index"], program["remaining_seconds"]) == (
        None,
        None,
        None,
    )


def test_without_a_preview_the_text_tells_what_the_spindle_cannot_do(tmp_path: Path) -> None:
    """# SAFETY: Sonst ließe sich der Start bestätigen, und der Vorschub wartete ohne Ende."""
    shop = Shop(tmp_path, mesa_profiles.load(tmp_path))
    replace_program(
        shop.store, "part.ngc", "G21 G90\nO100 while [1]\nG95 F0.1\nO100 endwhile\nM2\n"
    )
    shop.load()
    shop.previews.error = PreviewError("Das Programm ist endlos.", reason="preview_limit")

    assert _codes(shop.check()) == ["spindle_unable", "preview_failed"]


def test_dangerous_code_never_starts(shop: Shop) -> None:
    """# SAFETY: Auch wenn der Vorschaudienst es durchließe und jemand die Datei in den Ordner
    kopiert hat, statt sie hochzuladen."""
    shop.store.root.mkdir(parents=True, exist_ok=True)
    (shop.store.root / "bad.ngc").write_text("G21\no<$(reboot)> call\nM2\n", encoding="utf-8")
    shop.load("bad.ngc")
    checked = shop.check()

    assert _codes(checked) == ["unsafe_code"]
    response = shop.run("program.start", start_params(checked, ["unsafe_code"]))
    assert response["reason"] == "start_blocked"


def test_two_operators_can_check_at_the_same_time(shop: Shop) -> None:
    shop.load()
    first = shop.check()
    for _ in range(10):
        shop.check()

    # Solange sich an der Maschine nichts ändert, gilt auch die erste noch.
    assert shop.run("program.start", start_params(first))["status"] == "accepted"


def test_only_checks_that_still_count_are_remembered(shop: Shop) -> None:
    """Jede hält ihre Bahn fest, bei großen Programmen viele Megabyte."""
    shop.load()
    outdated = shop.check()
    shop.control.revision += 1

    shop.check()

    assert len(shop.service.programs._checks) == 1
    assert shop.run("program.start", start_params(outdated))["reason"] == "check_outdated"


def test_a_check_overtaken_by_another_one_is_outdated(shop: Shop) -> None:
    """Dann hat ein zweites Gerät etwas geändert und selbst geprüft."""
    shop.load()
    shop.previews.error = PreviewOutdatedError()

    assert shop.run("program.check")["reason"] == "check_outdated"


# ---- Nullpunktsystem -----------------------------------------------------------------------------


class Zeros:
    """Der Bediener an einer Maschine, deren Programme Nullpunkte verstellen."""

    def __init__(self, shop: Shop) -> None:
        self.shop, self.control = shop, shop.control
        self.lasting_shift: LastingShift | None = None
        """So nullt oder verschiebt das geladene Programm selbst."""
        shop.load()

    def loads(self, way: Way = way_in_the_system_that_holds, chooses: int = 0) -> None:
        """So fährt das geladene Programm, und dieses System wählt es selbst."""
        self.shop.previews.way, self._chooses = way, chooses

    def asks(self) -> list[object]:
        """Prüfe das Programm und nenne die Fragen."""
        system = self._chooses or COORDINATE_SYSTEMS.index(self.control.active_wcs) + 1
        use = SystemUse(system, 1, is_chosen=self._chooses != 0)
        self.shop.previews.summary = replace(FITS, systems=(use,), lasting_shift=self.lasting_shift)
        return _codes(self.shop.check())

    def runs(self, *confirmed: str) -> None:
        """Starte. Was danach anders wird, war das Programm."""
        assert self.asks() == list(confirmed)
        self.starts(*confirmed)

    def starts(self, *confirmed: str) -> None:
        assert self.shop.start(*dict.fromkeys(confirmed))["status"] == "accepted"
        self.control.activity, self.control.program["state"] = "idle", "finished"
        self.control.revision += 1

    def says(self) -> str:
        """Prüfe das Programm und lies, was der Dialog dazu sagt."""
        self.asks()
        findings = self.shop.check()["data"]["findings"]  # type: ignore[index]
        return " ".join(one["message"] for one in findings)

    def types(self, line: str) -> None:
        assert self.shop.run("mdi.execute", {"line": line})["status"] == "accepted"

    def shifts(self, line: str, *shift: float) -> None:
        """Gib eine Verschiebung ein. Danach gilt ``shift``, sonst keine."""
        self.types(line)
        self.control.g92 = (shift[0], shift[1], shift[2]) if shift else (0.0, 0.0, 0.0)

    def zeroes(self, *axes: str) -> None:
        """Drücke „auf 0 setzen“."""
        for axis in axes:
            assert self.shop.run("wcs.zero_axis", self.here(axis))["status"] == "accepted"

    def here(self, axis: str) -> dict[str, object]:
        """Nenne die Achse und das System, das gilt. So tut es die Oberfläche, wenn er nur dieses
        benutzt."""
        return {"axis": axis, "wcs": self.control.active_wcs}

    def chooses(self, wcs: str) -> None:
        """Drücke den Knopf für ein Nullpunktsystem."""
        self.shop.run("wcs.set_active", {"wcs": wcs})
        self.control.active_wcs = wcs

    def looks(self) -> None:
        """Der Service sieht alle Zehntelsekunden in Status und Parameterdatei."""
        basis = self.control.basis()
        self.control.zero_points.follow(basis.zero, basis.finished_command)


@pytest.fixture
def zeros(shop: Shop) -> Zeros:
    zeros = Zeros(shop)
    zeros.loads()
    return zeros


Way = Callable[[ZeroPoints], object]


@pytest.mark.parametrize("chosen_by", ["button", "typed line"])
def test_a_second_start_in_another_zero_point_must_be_confirmed(
    zeros: Zeros, chosen_by: str
) -> None:
    """# SAFETY: M2 stellt auf G54 zurück, ohne dass der Bediener etwas getan hat (B-75)."""
    zeros.asks()
    if chosen_by == "button":
        zeros.shop.run("wcs.set_active", {"wcs": "g55"})
    else:
        zeros.types("G55")
        zeros.control.active_wcs = "g55"
    zeros.runs()
    zeros.control.active_wcs = "g54"

    assert zeros.asks() == ["wcs_changed"]

    zeros.shop.run("wcs.set_active", {"wcs": "g55"})
    assert zeros.asks() == []


def test_a_system_that_a_program_chose_is_nobodys_choice(zeros: Zeros) -> None:
    """# SAFETY: Es wählt G55 und wird gestoppt. Das nächste wählt keines und liefe dort weiter."""
    zeros.loads(way_in(2), chooses=2)
    zeros.runs()
    zeros.control.active_wcs = "g55"
    assert zeros.asks() == []
    zeros.loads()
    assert zeros.asks() == ["wcs_changed"]
    # Mit dem Knopf wählt der Bediener dasselbe, und dann weiß er es.
    zeros.shop.run("wcs.set_active", {"wcs": "g55"})
    assert zeros.asks() == []


def test_who_names_another_system_while_zeroing_has_chosen_it(zeros: Zeros) -> None:
    """# SAFETY: Nach M2 gilt G54, und er nullt sein Teil in G55 (B-176). Dort fragt danach nichts.
    Stellt das Programmende wieder zurück, liefe das nächste in G54, und das meint er nicht."""
    zeros.asks()
    params = {"axis": "x", "wcs": "g55"}
    assert zeros.shop.run("wcs.zero_axis", params)["status"] == "accepted"
    assert zeros.asks() == []
    zeros.control.active_wcs = "g54"
    assert zeros.asks() == ["wcs_changed"]


# ---- Verschiebung --------------------------------------------------------------------------------


def test_no_program_starts_with_a_shift(zeros: Zeros) -> None:
    """# SAFETY: G52 und G92 überleben den Stopp und jedes Programmende. Wer ein Teil in Lagen fräst
    und jede mit „G52 Z…“ tiefer legt, begann nach einem Stopp um zwei Lagen zu tief (B-124). Elf
    Regeln, nach denen der Dialog danach fragte, hatten alle eine Lücke (ADR-0037)."""
    zeros.runs()
    zeros.control.g92 = (0.0, 0.0, -8.0)
    zeros.control.origin["x"] += 45.0
    # Erst muss sie weg. Eine zweite Frage daneben läse niemand.
    assert zeros.asks() == ["shift_active"]
    (finding,) = zeros.shop.check()["data"]["findings"]  # type: ignore[index]
    assert (finding["severity"], finding["line"]) == ("block", 1)
    assert finding["message"].startswith("Es gilt eine Verschiebung um Z -8 mm (G52 oder G92)")
    params = {**start_params(zeros.shop.check()), "confirmed": ["shift_active"]}
    refused = zeros.shop.run("program.start", params)
    assert refused["reason"] == "start_blocked" and "G92.1" in str(refused["message"])
    assert zeros.control.names.count("program.start") == 1
    # Er folgt dem Rat, und dann kommt, was sonst noch anders ist.
    zeros.shifts("G92.1")
    zeros.runs("origin_changed")
    zeros.runs()


def test_next_to_the_block_nothing_else_is_asked(zeros: Zeros) -> None:
    """Auch nicht, ob das Programm im richtigen System arbeitet."""
    zeros.chooses("g55")
    zeros.zeroes("x")
    zeros.loads(way_in(1), chooses=1)
    assert zeros.asks() == ["wcs_changed"]
    zeros.control.g92 = (60.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_active"]


def test_only_what_the_dialog_has_said_counts_as_said(zeros: Zeros) -> None:
    """# SAFETY: Er prüft ein Programm für G55, und dort ist alles geklärt. Von der Verschiebung
    stand im Dialog kein Wort. Nullt er danach in G54, rechnet er vielleicht weiter mit ihr."""
    zeros.shifts("G52 X60", 60.0, 0.0, 0.0)
    zeros.shifts("G92.1")
    zeros.loads(way_in(2), chooses=2)
    zeros.runs("shift_changed")
    assert zeros.asks() == []
    zeros.zeroes("x", "y", "z")
    zeros.loads(way_in(1), chooses=1)
    assert zeros.asks() == ["shift_changed"]


def test_a_shift_that_makes_up_for_something_else_stops_the_start_as_well(zeros: Zeros) -> None:
    """# SAFETY: Es führe genau dorthin, wo er es erwartet. Sobald das nächste Programm sie
    zurücknimmt, stimmt es nicht mehr."""
    zeros.runs()
    zeros.control.g92 = (60.0, 0.0, 0.0)
    zeros.control.origin["x"] -= 60.0
    assert zeros.asks() == ["shift_active"]


def test_a_program_that_takes_it_back_itself_may_start(zeros: Zeros) -> None:
    """Viele beginnen mit „G92.1“ oder „G52 X0 Y0 Z0“. Eine Sperre wäre dort nur lästig."""
    zeros.runs()
    zeros.control.g92 = (0.0, 0.0, -8.0)
    zeros.loads(way_without_shift())
    assert zeros.asks() == ["shift_ignored"]
    assert zeros.says() == (
        "Es gilt eine Verschiebung um Z -8 mm (G52 oder G92). Dieses Programm fährt ohne sie, und "
        "kein anderes startet mit ihr."
    )
    zeros.starts()
    # Stoppt er es, bevor es so weit kam, gilt sie noch.
    zeros.loads()
    assert zeros.asks() == ["shift_active"]


def test_the_dialog_shows_where_programs_start_from(zeros: Zeros) -> None:
    """# SAFETY: Mit „G52 X60“ zeigte er X 70, und das Programm fuhr von X 10 aus (B-182)."""
    zeros.runs()
    zeros.control.g92 = (60.0, 0.0, -8.0)
    for way in (way_without_shift(), way_in_the_system_that_holds):
        zeros.loads(way)
        zeros.asks()
        data = zeros.shop.check()["data"]
        assert isinstance(data, dict)
        assert data["origin"]["position"] == zeros.control.origin


@pytest.mark.parametrize("ends", ["finished", "stopped"])
def test_the_zero_point_of_one_program_is_a_question_for_the_next(zeros: Zeros, ends: str) -> None:
    """# SAFETY: Das Schruppen nullt mit G92 selbst am Teil von heute und räumt danach auf. Das
    Schlichten fuhr ohne ein Wort vom Nullpunkt von gestern aus (B-178)."""
    zeros.runs()
    zeros.control.finishes = {"program.start"} if ends == "finished" else set()
    zeros.lasting_shift = LastingShift((0, 1, 2), (50.0, 10.0, 5.0))
    zeros.loads(lambda _zero: "wo das Werkzeug steht")
    for _ in range(2):  # Sich selbst fragt es nach nichts.
        zeros.runs()
    zeros.lasting_shift = None
    zeros.loads()
    assert zeros.asks() == ["shift_changed"]
    assert "eine Verschiebung um X 50 mm, Y 10 mm, Z 5 mm gesetzt" in zeros.says()
    zeros.control.finishes = {"program.start"}
    zeros.starts("shift_changed")
    assert zeros.asks() == []


@pytest.mark.parametrize(("text", "asks"), [("G92 X0 Y0", ["shift_changed"]), ("G4 P600", [])])
def test_without_a_preview_a_program_may_have_zeroed_itself(
    zeros: Zeros, text: str, asks: list[str]
) -> None:
    """# SAFETY: Dann sagt nur sein Text, ob es das vielleicht tut. Eines zum Warmlaufen tut es
    nicht, und danach fragt auch niemand."""
    zeros.runs()
    zeros.shop.store.put("own.ngc", f"G21 G90\n{text}\nM2\n")
    zeros.shop.load("own.ngc")
    zeros.shop.previews.error = PreviewError("Endlos.", reason="preview_limit")
    assert _codes(zeros.shop.check()) == ["preview_failed"]
    zeros.starts("preview_failed")
    zeros.shop.previews.error = None
    zeros.shop.load()
    assert zeros.asks() == asks


def test_who_is_asked_more_than_once_reads_the_name_of_each_system(zeros: Zeros) -> None:
    """# SAFETY: G55 gilt. „G54 wählen, ihn neu setzen“, und zu G55 nur „ihn neu setzen“: Da gilt
    schon G54, und dessen Null liegt danach am zweiten Schraubstock (B-179)."""
    zeros.runs()
    zeros.control.active_wcs = "g55"
    zeros.chooses("g55")
    zeros.types("G10 L2 P2 X0")
    zeros.loads(way_in(2), chooses=2)
    assert zeros.asks() == ["origin_changed"]
    assert "Stimmt er nicht, ihn neu setzen und" in zeros.says()
    zeros.types("G92.3")
    assert zeros.asks() == ["shift_changed", "origin_changed"]
    assert zeros.says().count("G55 wählen, ihn neu setzen und") == 2


def test_the_question_about_another_system_counts_as_well(zeros: Zeros) -> None:
    """# SAFETY: Wer danach G54 wählt, setzt sonst mit „ihn neu setzen“ den falschen."""
    zeros.runs()
    zeros.types("G10 L2 P2 X0")
    zeros.runs("origin_changed", "wcs_changed")
    zeros.zeroes("x", "y", "z")
    zeros.loads(way_in(2), chooses=2)
    assert zeros.asks() == ["origin_changed", "wcs_changed"]
    # Auch wenn nach einem Stopp G55 schon gilt.
    zeros.control.active_wcs = "g55"
    assert zeros.asks() == ["origin_changed", "wcs_changed"]
    assert "Stimmt er nicht, G55 wählen, ihn neu setzen und" in zeros.says()


def test_a_suspended_shift_that_a_program_brings_back_stops_the_start(zeros: Zeros) -> None:
    """# SAFETY: „G92.2“ setzt sie nur aus. „G92.3“ im nächsten Programm holt sie zurück, mitten in
    der Bahn, und in der Anzeige steht davor nichts davon."""
    zeros.runs()
    zeros.control.parameters += b"5210\t0.0\n5211\t60.0\n"
    assert zeros.asks() == []
    zeros.loads(lambda zero: (way_in_the_system_that_holds(zero), zero.suspended_shift))
    assert zeros.asks() == ["shift_active"]
    assert zeros.says().startswith("Eine Verschiebung um X 60 mm ist mit G92.2 nur ausgesetzt")


@pytest.mark.parametrize("missing", ["preview", "comparison"])
def test_without_a_comparison_every_shift_stops_the_start(zeros: Zeros, missing: str) -> None:
    """# SAFETY: Ob das Programm sie zurücknimmt, weiß dann niemand."""
    zeros.runs()
    zeros.control.g92 = (60.0, 0.0, 0.0)
    zeros.loads(way_without_shift())
    error = PreviewError("Zu groß.", reason="preview_limit")
    if missing == "preview":
        zeros.shop.previews.error = error
        assert _codes(zeros.shop.check()) == ["shift_active", "preview_failed"]
    else:
        zeros.shop.previews.cannot_compare = error
        assert zeros.asks() == ["shift_active"]
        zeros.shop.previews.cannot_compare = PreviewOutdatedError()
        assert zeros.shop.run("program.check")["reason"] == "check_outdated"


def test_who_follows_the_advice_is_not_asked_again(zeros: Zeros) -> None:
    """Ein Programm hat 60 mm stehen lassen. Der Dialog sagt es und rät zu „G92.1“."""
    zeros.runs()
    zeros.control.g92 = (60.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_active"]
    zeros.shifts("G92.1")
    assert zeros.asks() == []


@pytest.mark.parametrize("back", ["G52 X0", "G92.1"])
def test_every_typed_shift_is_one_question_in_each_vice(zeros: Zeros, back: str) -> None:
    """# SAFETY: „G52 X60“ für das zweite Teil. Er räumt es auf, weil er es für ein altes hält, oder
    ein Kollege tut es, und gebohrt wird noch einmal im ersten (B-165)."""
    zeros.chooses("g55")
    zeros.zeroes("x")
    zeros.chooses("g54")
    zeros.zeroes("x")
    zeros.runs()
    zeros.shifts("G52 X60", 60.0, 0.0, 0.0)
    zeros.shifts(back)
    for system in (1, 2):
        zeros.loads(way_in(system), chooses=system)
        assert zeros.asks() == ["shift_changed"]
        assert "Programm ist eine Verschiebung um X 60 mm gesetzt oder zurückgen" in zeros.says()
        assert f"immer ohne, dieses vom Nullpunkt G5{3 + system} aus." in zeros.says()
        zeros.runs("shift_changed")
        zeros.runs()


def test_even_after_the_dialog_has_named_it_a_typed_one_is_a_question(zeros: Zeros) -> None:
    """# SAFETY: Er hat mit „G92 X0“ genullt, und der Dialog rät zu „G92.1“ und den Knöpfen. Die
    vergisst er, und das Programm führe zum alten Nullpunkt."""
    zeros.runs()
    zeros.shifts("G92 X0", 45.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_active"]
    zeros.shifts("G92.1")
    assert zeros.asks() == ["shift_changed"]
    # Tut er es, ist es gut.
    zeros.zeroes("x", "y", "z")
    assert zeros.asks() == []
    # Und nimmt das Programm sie selbst zurück, steht beides da.
    zeros.shifts("G92 X0", 45.0, 0.0, 0.0)
    zeros.loads(way_without_shift())
    assert zeros.asks() == ["shift_changed", "shift_ignored"]


def test_a_button_does_not_hide_a_typed_shift(zeros: Zeros) -> None:
    """# SAFETY: „G52 X60“ für das zweite Teil, dann nullt er das erste mit den Knöpfen. Er denkt,
    die 60 mm kämen noch dazu, und bohrte im ersten (B-171)."""
    zeros.runs()
    zeros.shifts("G52 X60 Z4", 60.0, 0.0, 4.0)
    zeros.zeroes("x")
    zeros.control.g92, zeros.control.origin["x"] = (0.0, 0.0, 4.0), 30.0
    assert zeros.asks() == ["shift_active"]
    zeros.shifts("G92.1")
    assert zeros.asks() == ["shift_changed"]
    assert "eine Verschiebung um X 60 mm, Z 4 mm gesetzt" in zeros.says()
    # Jetzt hat er es gelesen. Nullt er noch einmal, wie der Dialog es rät, ist es gut.
    zeros.zeroes("x", "y", "z")
    assert zeros.asks() == []


# ---- Getippte Nullpunkte -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "x"), [("G91 G10 L2 P1 X-0.2", -0.2), ("G10 L20 P1 X0", 30.0), ("G10 L2 P1 X0", None)]
)
def test_every_typed_zero_point_is_one_question(zeros: Zeros, line: str, x: float | None) -> None:
    """# SAFETY: „0,2 zurück“ heißt die erste Zeile an anderen Steuerungen. LinuxCNC setzt X auf
    -0,2, und gebohrt wurde 100 mm daneben, ohne eine Frage (B-173). Auch wenn die Zahl dieselbe
    bleibt, hat er vielleicht etwas anderes erwartet."""
    zeros.runs()
    zeros.types(line)
    if x is not None:
        zeros.control.origin["x"] = x
    assert zeros.asks() == ["origin_changed"]
    assert f"mit der Zeile „{line}“ in MDI" in zeros.says() or "eine Zeile mit G10" in zeros.says()
    zeros.runs("origin_changed")
    zeros.runs()
    # Mit dem Knopf gesetzt, ist es keine.
    zeros.types(line)
    zeros.zeroes("x")
    assert zeros.asks() == []


def test_the_check_says_what_has_moved_the_zero_point_last(zeros: Zeros) -> None:
    """Wer etwas zurückgenommen hatte, las danach, ein Programm oder eine Zeile sei es gewesen."""
    zeros.runs()
    for cause, x_mm, says in (
        (Cause("program", "other.ngc"), 7.0, "vom Programm „other.ngc“"),
        (Cause("taken_back"), 9.0, "mit „Zurücknehmen“"),
    ):
        zeros.control.zero_history.begins(cause)
        zeros.control.origin["x"] = x_mm
        assert f"Zuletzt geändert {says}." in zeros.says()


def test_with_a_shift_that_has_to_go_first_nobody_asks_about_the_height(shop: Shop) -> None:
    """Mit ihr startet es nicht, und ohne sie fährt es woanders. Sonst stünden da zwei Befunde, und
    der zweite stimmte nicht."""
    shop.load()
    _runs(shop, HIGH)
    assert _asks_for(shop, FLAT)
    shop.control.g92 = (0.0, 0.0, -8.0)
    shop.previews.way = way_in_the_system_that_holds
    assert _codes(shop.check()) == ["shift_active"]


def test_what_a_line_does_not_say_is_a_question(zeros: Zeros) -> None:
    """# SAFETY: Ein Unterprogramm kann alles verstellen."""
    zeros.asks()
    zeros.types("o<null> call")
    zeros.control.origin["x"] = 30.0
    assert zeros.asks() == ["shift_changed", "origin_changed"]
    assert "Vielleicht hat jemand in MDI oder ein Programm eine Verschiebung ges" in zeros.says()


@pytest.mark.parametrize("what", ["wrong length", "aborted change", "to the side"])
def test_a_place_typed_with_the_offset_of_another_tool_is_unclear(zeros: Zeros, what: str) -> None:
    """# SAFETY: Den Knopf lehnt der Maschinenprozess dann ab. In MDI geht alles, und „G43 H3“ im
    Programm führe mit T3 um den Unterschied zu tief (B-135)."""
    control = zeros.control
    control.tool_number, control.tools = 3, ToolsInUse((ToolData(3, 30.0, 6.0),))
    control.tool_length_mm = 50.0 if what == "wrong length" else 30.0
    if what == "aborted change":
        control.aborted_change = AbortedChange((1,), 3)
    if what == "to the side":
        control.tool_side_mm = 5.0
    zeros.types("G10 L20 P1 X0 Z0")
    control.tool_length_mm, control.tool_side_mm, control.aborted_change = 30.0, 0.0, None
    # Ein zweites Fenster prüft gleich danach und nimmt den Zweifel nicht weg.
    zeros.asks()
    control.origin["x"], control.origin["z"] = 1.0, 2.0
    zeros.looks()
    assert zeros.asks() == ["origin_changed"]
    axis = "X" if what == "to the side" else "Z"
    assert f"Ob der Nullpunkt G54 in {axis} stimmt, ist unklar" in zeros.says()


# ---- Zugleich, abgelehnt, gestoppt ---------------------------------------------------------------


def test_what_a_second_window_may_not_do_takes_nothing_from_the_first(zeros: Zeros) -> None:
    """# SAFETY: In einem Fenster tippt jemand „G52 X60“, und bevor es gilt, drückt einer im zweiten
    „G54“. LinuxCNC ist beschäftigt und lehnt ab. Danach war die Verschiebung vergessen (B-151)."""
    zeros.asks()
    control = zeros.control
    control.finishes = set()
    zeros.types("G52 X60")
    control.answers["wcs.set_active"] = Answer("busy", begun=False)
    assert zeros.shop.run("wcs.set_active", {"wcs": "g54"})["reason"] == "busy"
    # Erst jetzt kommt sie an und läuft zu Ende.
    control.g92 = (60.0, 0.0, 0.0)
    control.finish_the_last()
    zeros.loads(way_without_shift())
    assert zeros.asks() == ["shift_changed", "shift_ignored"]
    assert "um X 60 mm gesetzt oder zurückgenommen" in zeros.says()


def test_two_devices_never_set_something_at_the_same_moment(zeros: Zeros) -> None:
    """# SAFETY: An den Zahlen in LinuxCNC wäre nicht zu sehen, wer davon was gesetzt hat."""
    checked = start_params(zeros.shop.check())
    control, service = zeros.control, zeros.shop.service
    control.silent = {"wcs.zero_axis"}

    async def both() -> list[dict[str, object]]:
        first = asyncio.create_task(
            execute(service, "wcs.zero_axis", {"axis": "x", "wcs": "g54"}, client="a")
        )
        await asyncio.sleep(0)
        others = [
            await execute(service, "mdi.execute", {"line": "G52 X60"}, client="b"),
            await execute(service, "program.start", checked, client="b"),
        ]
        control.open[0].set_result(Answer())
        return [await first, *others]

    answers = asyncio.run(both())
    assert [answer.get("reason") for answer in answers] == [None, "busy", "busy"]
    assert control.names[-1] == "wcs.zero_axis"
    control.silent = set()
    assert zeros.shop.run("mdi.execute", {"line": "G52 X60"})["status"] == "accepted"


@pytest.mark.parametrize("what", ["stopped", "no answer"])
def test_what_linuxcnc_may_not_have_done_is_a_question(zeros: Zeros, what: str) -> None:
    """# SAFETY: „G52 X60“ aus einem Programm gilt noch. Er tippt „G4 P1 G92.1“ und stoppt in der
    Pause, oder die Antwort geht verloren. Die Verschiebung gilt weiter und zählte als bekannt: Das
    nächste Programm bohrte 60 mm daneben (B-152)."""
    zeros.runs()
    zeros.control.g92 = (60.0, 0.0, 0.0)
    if what == "stopped":
        zeros.control.finishes = set()
        zeros.types("G4 P1 G92.1")
    else:
        zeros.control.answers["mdi.execute"] = ControlUnavailableError("Probe")
        zeros.shop.run("mdi.execute", {"line": "G92.1"})
    assert zeros.asks() == ["shift_active"]
    zeros.loads(way_without_shift())
    assert zeros.asks() == ["shift_changed", "shift_ignored"]


def test_a_line_that_came_to_its_end_is_known_to_the_next_command(zeros: Zeros) -> None:
    """Er tippt „G55“ und drückt gleich „X auf 0 setzen“, bevor der Service wieder in den Status
    gesehen hat. Sonst zählte G55 als abgebrochen, und der Dialog fragte nach G54."""
    zeros.asks()
    zeros.types("G55")
    zeros.control.active_wcs = "g55"
    zeros.zeroes("x")
    assert zeros.asks() == []


def test_a_choice_that_was_interrupted_may_mean_either_system(zeros: Zeros) -> None:
    """# SAFETY: Er stoppt „G4 P5 G55“, und G55 gilt noch nicht. Oder er stoppt „G55 G1 X60“ in der
    Fahrt, und es gilt schon. Ein Programm, das selbst keines wählt, bohrte dort ohne ein Wort
    (B-177)."""
    zeros.asks()
    zeros.control.finishes = set()
    for line, holds, other in (("G4 P5 G55", "g54", "G55"), ("G55 G1 X60", "g55", "G54")):
        zeros.loads(lambda zero: zero.system)
        zeros.types(line)
        zeros.control.active_wcs = holds
        assert zeros.asks() == ["wcs_changed"]
        assert f"Jetzt gilt {holds.upper()}, nicht {other}. Beim Wechseln gab" in zeros.says()
        zeros.loads(way_in(2), chooses=2)
        assert zeros.asks() == []


def test_a_typing_error_is_no_reason_to_ask(zeros: Zeros) -> None:
    """Die Meldung sagt ihm, dass nichts geschehen ist. Danach darf ihn niemand fragen."""
    zeros.asks()
    zeros.control.answers["mdi.execute"] = Answer("not_executed", "Probe")
    for line in ("G52 X60 Y", "G10 L2 P1 X5 Y"):
        assert zeros.shop.run("mdi.execute", {"line": line})["status"] == "rejected"
        assert zeros.asks() == []
    # Hat LinuxCNC davor doch etwas geändert, fragt der Dialog.
    zeros.control.origin["x"] = 5.0
    assert zeros.asks() == ["origin_changed"]


def test_what_he_has_stopped_he_has_not_seen(zeros: Zeros) -> None:
    """# SAFETY: Er bestätigt, das Werkzeug fährt woandershin als gedacht, und er drückt „Stopp“.
    Beim nächsten Druck auf „Start“ fuhr es ohne ein Wort wieder dorthin (B-169)."""
    zeros.runs()
    zeros.control.origin["x"] += 45.0
    zeros.types("M98 P100")
    asks, says = zeros.asks(), zeros.says()
    assert asks == ["shift_changed", "origin_changed"]
    zeros.control.finishes = set()
    for _ in range(2):
        zeros.starts(*asks)
        # Dieselben Fragen mit denselben Worten.
        assert (zeros.asks(), zeros.says()) == (asks, says)
    zeros.starts(*asks)
    zeros.control.finish_the_last()
    assert zeros.asks() == []


def test_what_he_has_read_before_he_stopped_he_may_count_on(zeros: Zeros) -> None:
    """# SAFETY: G54 ist um 45 mm verstellt, das nächste Teil liegt dort, und er bestätigt es. Nach
    dem „Stopp“ räumt ein Programm es auf, und seines bohrte still im alten Teil (B-169)."""
    zeros.runs()
    zeros.control.origin["x"] += 45.0
    zeros.control.finishes = set()
    zeros.runs("origin_changed")
    zeros.control.origin["x"] -= 45.0
    assert zeros.asks() == ["origin_changed"]
    assert "liegt in X, wo er zuletzt genullt oder gefräst wurde" in zeros.says()


def test_a_start_that_was_refused_at_once_takes_nothing_away(zeros: Zeros) -> None:
    """# SAFETY: Im zweiten Fenster drückt jemand „Start“, während „G10 L2 P1 X10“ noch läuft. Dort
    liegt X schon. Dass jemand die Zeile eingegeben hat, weiß also nur das Gedächtnis."""
    checked = start_params(zeros.shop.check())
    control, revision = zeros.control, zeros.control.revision
    control.finishes = set()
    zeros.types(f"G10 L2 P1 X{control.origin['x']}")
    control.revision = revision
    control.answers["program.start"] = Answer("busy", begun=False)
    assert zeros.shop.run("program.start", checked)["reason"] == "busy"
    control.finish_the_last()
    assert zeros.asks() == ["origin_changed"]


# ---- Nullpunkte ----------------------------------------------------------------------------------


def test_all_three_axes_zeroed_in_a_system_choose_it(zeros: Zeros) -> None:
    """Das Programm davor lief in G55, und „M2“ stellte auf G54. Nullt er dort alle drei, meint er
    G54. Nur in Z hält er es vielleicht noch für G55."""
    zeros.shop.run("wcs.set_active", {"wcs": "g55"})
    zeros.runs()
    zeros.control.active_wcs = "g54"
    for axis, asks in (("z", ["wcs_changed"]), ("x", ["wcs_changed"]), ("y", [])):
        zeros.shop.run("wcs.zero_axis", zeros.here(axis))
        assert zeros.asks() == asks


def test_what_only_matters_together_is_asked_as_a_whole(zeros: Zeros) -> None:
    """# SAFETY: Einzeln macht hier keines einen Unterschied, beide zusammen schon."""
    zeros.runs()
    first, second = origin_number(1, 0), origin_number(6, 0)
    zeros.control.origin["x"] = 5.0
    zeros.control.parameters += b"%d\t5.0\n" % second

    # Stellt man nur eines richtig, bleibt es beim falschen Weg.
    zeros.loads(lambda zero: zero[first] == 5.0 or zero[second] == 5.0)
    assert zeros.asks() == ["origin_changed", "origin_changed"]
    # Jedes für sich bringt es zurück.
    zeros.loads(lambda zero: zero[first] == 5.0 and zero[second] == 5.0)
    assert zeros.asks() == ["origin_changed", "origin_changed"]


def test_without_a_comparison_everything_counts(zeros: Zeros) -> None:
    """# SAFETY: Ist das Programm zu groß, um es noch einmal zu lesen, weiß niemand, was zählt."""
    zeros.runs()
    zeros.control.origin["x"] = 5.0
    place = FIXED_PLACES[28][2]
    zeros.control.parameters += b"%d\t-4.0\n" % place
    zeros.loads(way_in(3), chooses=3)
    assert zeros.asks() == []
    zeros.shop.previews.cannot_compare = PreviewError("Zu groß.", reason="preview_limit")
    zeros.runs("origin_changed", "origin_changed")
    # SAFETY: Bestätigt hat er es für G56 und ohne G28. In G54 lag der Nullpunkt danach still
    # daneben, und das nächste Programm fuhr still an die verstellte Stelle (B-163).
    zeros.shop.previews.cannot_compare = None
    for way in (way_in_the_system_that_holds, lambda zero: zero[place]):
        zeros.loads(way)
        assert zeros.asks() == ["origin_changed"]
    zeros.shop.previews.cannot_compare = PreviewOutdatedError()
    assert zeros.shop.run("program.check")["reason"] == "check_outdated"


def test_without_a_preview_everything_counts_every_time(zeros: Zeros) -> None:
    """# SAFETY: Ein früheres hat G59 verstellt. Ob dieses dort arbeitet, weiß niemand. Also merkt
    sich auch niemand, dass er es bestätigt hat. Sonst galt nach einem Programm für G55 auch G54 als
    bestätigt (B-163)."""
    zeros.runs()
    zeros.control.active_wcs = "g55"
    zeros.types("M98 P100")
    moved = b"%d\t-4.0\n%d\t7.0\n" % (FIXED_PLACES[28][2], origin_number(6, 0))
    zeros.control.parameters += moved
    zeros.shop.previews.error = PreviewError("Endlos.", reason="preview_limit")
    asks = ["preview_failed", "wcs_changed", "shift_changed", "origin_changed", "origin_changed"]
    for _ in range(2):
        assert _codes(zeros.shop.check()) == asks
        zeros.starts(*asks)
    zeros.shop.previews.error = None
    for system, codes in ((1, ["shift_changed"]), (6, ["shift_changed", "origin_changed"])):
        zeros.loads(way_in(system), chooses=system)
        assert zeros.asks() == codes


def test_without_a_preview_nobody_says_where_the_program_works(zeros: Zeros) -> None:
    zeros.runs()
    zeros.types("G10 L20 P2 X0")
    zeros.shop.previews.error = PreviewError("Endlos.", reason="preview_limit")
    findings = zeros.shop.check()["data"]["findings"]  # type: ignore[index]
    text = next(one["message"] for one in findings if one["code"] == "wcs_changed")
    assert text.startswith("Wählt das Programm nicht selbst ein Koordinatensystem, arbeitet es in")


def test_two_vices_zeroed_by_hand_are_no_question(zeros: Zeros) -> None:
    """Vor jedem Lauf nullt er in G54 und in G55. Die Frage kam jedes Mal."""
    zeros.loads(way_in(1), chooses=1)
    for place in (1.0, 2.0, 3.0):
        for wcs in ("g54", "g55"):
            zeros.shop.run("wcs.set_active", {"wcs": wcs})
            zeros.shop.run("wcs.zero_axis", zeros.here("x"))
            zeros.control.origin["x"] = place
        zeros.runs()
        zeros.control.active_wcs = "g54"


def test_a_zero_point_moved_by_a_program_is_a_question(zeros: Zeros) -> None:
    """# SAFETY: „G10 L2“ bleibt nach dem Stopp und nach dem Ende (D). Wer selbst nullt, weiß es."""
    zeros.control.revision = 1
    zeros.asks()
    zeros.zeroes("x")
    zeros.control.origin["x"] = 30.0
    zeros.runs()
    zeros.control.origin["x"] = 90.0
    assert zeros.asks() == ["origin_changed"]
    # Auch wer danach etwas anderes eingibt, kennt sie noch nicht.
    zeros.types("G4 P0")
    assert zeros.asks() == ["origin_changed"]
    zeros.zeroes("x")
    assert zeros.asks() == []


def test_the_dialog_names_the_zero_point_that_the_program_chooses(zeros: Zeros) -> None:
    """Es zeigte G54, auch wenn alles in G55 läuft."""
    zeros.control.parameters = b"5220\t1.0\n5241\t7.0\n5243\t-9.5\n5250\t30.0\n"
    moment = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    change = Change(1, moment, Cause("program", "part.ngc"), "g55", (0.0,) * 4, (1.0,) * 4)
    zeros.control.zero_history.recall(Record((change,), next_id=2))
    zeros.loads(way_in(2), chooses=2)
    zeros.asks()
    data = zeros.shop.check()["data"]
    assert isinstance(data, dict)
    assert data["origin"] == {
        "wcs": "g55",
        "position": {"x": 7.0, "y": 0.0, "z": -9.5},
        "rotation_deg": 30.0,
        "changed_at": "2026-12-26T12:00:00.000Z",
        "changed_by": {"kind": "program", "detail": "part.ngc"},
    }
    zeros.loads()
    zeros.asks()
    data = zeros.shop.check()["data"]
    assert isinstance(data, dict)
    assert data["origin"]["wcs"] == "g54"


def test_the_dialog_shows_the_zero_point_in_which_the_program_cuts(zeros: Zeros) -> None:
    """# SAFETY: Es fährt in G54 nur hoch und fräst in G55. Mit der Lage von G54 vor Augen startete
    er ein Programm für den anderen Schraubstock (B-167)."""
    up, cuts = SystemUse(1, 1, is_chosen=False, cuts=False), SystemUse(2, 5, True)
    zeros.shop.previews.summary = replace(FITS, systems=(up, cuts))
    data = zeros.shop.check()["data"]
    assert isinstance(data, dict)
    assert data["origin"]["wcs"] == "g55"
    # Und genullt hat er G54. Woran der Dialog zweifelt, zeigt seine Zeile.
    zeros.shop.run("wcs.zero_axis", zeros.here("x"))
    (finding,) = zeros.shop.check()["data"]["findings"]  # type: ignore[index]
    assert (finding["code"], finding["line"]) == ("wcs_changed", 5)
    assert "Das Programm arbeitet in G55" in finding["message"]
    # Fräst es nirgends, zählt, wo es zuerst fährt.
    zeros.shop.previews.summary = replace(FITS, systems=(up, replace(up, system=2, line=5)))
    data = zeros.shop.check()["data"]
    assert isinstance(data, dict)
    assert data["origin"]["wcs"] == "g54"


def test_what_the_operator_does_right_after_a_run_is_known_at_once(zeros: Zeros) -> None:
    """Schaltet er danach aus, fragte sonst am Morgen der Dialog nach seinem eigenen Nullpunkt."""
    zeros.runs()
    zeros.zeroes("x")
    zeros.control.origin["x"] = 30.0
    zeros.looks()
    known = zeros.control.zero_points.known
    assert known is not None and known.points == zeros.control.basis().zero
    assert zeros.asks() == []


def test_after_a_start_that_came_too_late_the_operator_goes_on(zeros: Zeros) -> None:
    """Der Stand ist noch derselbe wie bei der Prüfung. Trotzdem war das Nullen danach seins."""
    checked = start_params(zeros.shop.check())
    revision = zeros.control.revision
    zeros.control.answers["program.start"] = Answer("not_executed", "Probe")
    assert zeros.shop.run("program.start", checked)["status"] == "rejected"
    zeros.control.revision = revision
    zeros.zeroes("x")
    zeros.control.origin["x"] = 30.0
    assert zeros.asks() == []


def test_a_check_with_a_status_from_before_the_start_changes_nothing(zeros: Zeros) -> None:
    """# SAFETY: Ein zweites Gerät prüft, bevor der Status vom Lauf weiß."""
    revision = zeros.control.revision
    zeros.runs()
    zeros.control.revision = revision
    zeros.asks()
    zeros.types("G4 P0")
    zeros.control.origin["x"] = 70.0
    zeros.looks()
    zeros.control.revision += 1
    assert zeros.asks() == ["origin_changed"]


@pytest.mark.parametrize("starts", [True, False], ids=["accepted", "refused"])
def test_what_changes_once_a_start_is_sent_was_not_the_operator(zeros: Zeros, starts: bool) -> None:
    """# SAFETY: Beim Lesen verstellt LinuxCNC schon alles, was weit hinten im Programm steht, auch
    wenn der Start daran scheitert. Und ein zweites Gerät prüft vielleicht noch mit altem Status."""
    zeros.zeroes("x")
    zeros.control.origin["x"] = 20.0
    checked = start_params(zeros.shop.check())
    control = zeros.control
    before = control.basis().zero
    if not starts:
        control.answers["program.start"] = Answer("not_executed", "Probe")
    request = control.request

    def and_another_device_checks(*order: Any) -> Any:
        answer = request(*order)
        if order[0] == "program.start":
            zeros.control.zero_points.look(before, control.finished_command)
            control.origin["x"] = 70.0
            zeros.looks()
        return answer

    control.request = and_another_device_checks  # type: ignore[method-assign]
    response = zeros.shop.run("program.start", checked)
    assert (response["status"] == "accepted") is starts
    control.activity, control.program["state"] = "idle", "finished"
    control.revision += 1
    assert zeros.asks() == ["origin_changed"]


def test_whoever_acts_while_a_program_runs_is_not_the_one_who_changes_things(zeros: Zeros) -> None:
    """# SAFETY: Zwischen zwei Blicken in den Status hat vielleicht gerade ein Programm begonnen."""
    zeros.runs()
    control = zeros.control
    idle, control.activity = control.read_state(), "program"
    control.read_state = lambda: idle  # type: ignore[method-assign]
    basis = control.basis

    def running() -> Any:
        return replace(basis(), state=replace(idle, activity="program"))

    control.basis = running  # type: ignore[method-assign]
    assert zeros.shop.run("mdi.execute", {"line": "G4 P0"})["status"] == "rejected"
    assert "mdi.execute" not in control.names
    control.origin["x"] = 70.0
    control.zero_points.follow(basis().zero)
    del control.read_state, control.basis  # type: ignore[method-assign]
    control.activity = "idle"
    assert zeros.asks() == ["origin_changed"]


def test_an_ordinary_program_in_g54_never_asks(shop: Shop) -> None:
    shop.load()
    for _ in range(2):
        assert _codes(shop.check()) == []
        assert shop.start()["status"] == "accepted"
        shop.control.activity, shop.control.program["state"] = "idle", "finished"


# ---- Abgebrochener Werkzeugwechsel ---------------------------------------------------------------


@pytest.fixture
def doubtful(shop: Shop) -> Shop:
    """Der Bediener stoppte, während LinuxCNC auf T7 wartete. Es rechnet weiter mit T5."""
    shop.control.tool_number = 5
    shop.control.tools = ToolsInUse((ToolData(5, 50.0, 6.0), ToolData(7, 50.0, 6.0)))
    shop.previews.summary = replace(shop.previews.summary, tools=(UsedTool(5, 1),), first_tool=5)
    shop.load()
    assert _codes(shop.check()) == []
    shop.control.aborted_change = AbortedChange((7,), 5)
    return shop


def test_only_who_has_looked_starts_from_where_the_last_run_was_interrupted(shop: Shop) -> None:
    """# SAFETY: Ein kleines Programm hebt den Fräser um 1 mm, und danach fragte niemand mehr
    (B-137). Gefragt wird es selbst nicht, denn es fährt nicht zur Seite."""
    shop.load()
    shop.control.run_interrupted = True
    for line, asks in ((None, []), (3, ["low_start"])):
        shop.previews.summary = replace(FITS, low_start_line_after_a_stop=line)
        assert _codes(shop.check()) == asks
        assert shop.start(*asks)["status"] == "accepted"
        order = shop.control.requests[-1][1]
        assert order["height_confirmed"] is bool(asks)
        shop.control.activity, shop.control.program["state"] = "idle", "finished"
        shop.control.revision += 1


def _tool_confirmed(shop: Shop) -> object:
    """Ob der Maschinenprozess beim letzten Start erfuhr, dass jemand nachgesehen hat."""
    name, order = shop.control.requests[-1]
    assert name == "program.start"
    return order["tool_confirmed"]


def test_the_question_for_the_tool_comes_back_until_somebody_has_looked(doubtful: Shop) -> None:
    assert _codes(doubtful.check()) == ["tool_change_aborted"]
    refused = doubtful.run("program.start", start_params(doubtful.check()))
    assert refused["reason"] == "confirmation_required"

    assert doubtful.start("tool_change_aborted")["status"] == "accepted"
    assert _tool_confirmed(doubtful) is True


def test_after_an_interrupted_run_the_check_is_stricter(shop: Shop) -> None:
    """# SAFETY: Der Fräser steht dann meist noch im Werkstück, auch nach dem Laden."""
    summary = replace(shop.previews.summary, low_start_line_after_a_stop=1)
    shop.previews.summary = summary
    shop.load()
    assert _codes(shop.check()) == []

    shop.control.run_interrupted = True
    assert _codes(shop.check()) == ["low_start"]


HIGH, FLAT = (60.0, 60.0, -40.0, 0.0), (200.0, 60.0, -80.0, 0.0)
"""Zwei Nullpunkte, je auf einem Teil. Das Werkzeug steht zwischen ihnen."""


def _comes_down_early(zero: Zero | None) -> Callable[[PreviewJob], Whereabouts]:
    """Es beginnt mit „G0 Z5“ und fährt erst dann über sein Teil. ``None``: Es bewegt sich nicht.

    Der Vorschauprozess hält dabei jede Fahrt gegen das, was der Service vom Tisch weiß.
    """

    def look(job: PreviewJob) -> Whereabouts:
        if zero is None:
            return Whereabouts()
        (x, y, _), height = job.start.position_mm, zero[2] + 5.0
        leg = Leg(1, (x, y, height), (*zero[:2], height))
        area = Area.around(zero).wider(20.0)
        own = WorkPlace(1 if zero is HIGH else 2, zero, (area,), height)
        others = (place for place in job.known.known if place.system != own.system)
        met = (Meeting(leg, place, 1.0) for place in others if not place.is_missed_by(leg))
        return Whereabouts((own,), () if job.known.is_free(leg) else tuple(met))

    return look


def _runs(
    shop: Shop,
    zero: Zero | None,
    *confirmed: str,
    name: str = "",
    answer: Answer | None = None,
    ends: str = "finished",
) -> None:
    """Ein Programm für diesen Nullpunkt läuft."""
    shop.previews.whereabouts = _comes_down_early(zero)
    shop.control.revision += 1
    if answer is not None:
        shop.control.answers["program.start"] = answer
    wanted = "accepted" if answer is None else "rejected"
    assert shop.start(*confirmed)["status"] == wanted
    shop.control.answers.pop("program.start", None)
    if answer is None:
        shop.control.activity, shop.control.program["state"] = "idle", ends
        shop.service.drain_events()
    shop.control.revision += 1


def _asks_for(shop: Shop, zero: Zero) -> bool:
    """Fragt der Start eines Programms für diesen Nullpunkt, ob das Werkzeug überall frei ist?"""
    shop.previews.whereabouts = _comes_down_early(zero)
    return _codes(shop.check()) == ["low_start"]


def _systems(shop: Shop) -> list[int]:
    return [place.system for place in shop.control.notes.now.places.known]


def test_two_parts_of_different_height_never_mix(shop: Shop) -> None:
    """# SAFETY: In G54 ein hohes, in G55 ein flaches. Das eine Programm endet über dem hohen, das
    andere beginnt mit „G0 Z5“ und führe dort hinein (B-130, B-292, B-297, B-306)."""
    shop.load()
    _runs(shop, HIGH)
    (place,) = shop.control.notes.now.places.known
    part = Program.of("part.ngc", shop.store.read("part.ngc").encode())
    assert (place.zero, place.program) == (HIGH, part)
    assert not _asks_for(shop, HIGH)
    assert _asks_for(shop, FLAT)
    # Eines, das nichts bewegt, ändert nichts, und eines, das LinuxCNC nicht begann, auch nicht.
    before = shop.control.notes.now.places
    _runs(shop, None)
    _runs(shop, FLAT, "low_start", answer=Answer("busy", begun=False))
    assert shop.control.notes.now.places == before
    assert _asks_for(shop, FLAT)
    # Begann es und kam nicht weit, etwa bei einem „Stopp“ während des Startens, stehen beide da.
    for what in ({"answer": Answer("not_executed", begun=True)}, {"ends": "aborted"}):
        shop.control.notes.change(places=before)
        _runs(shop, FLAT, "low_start", **what)  # type: ignore[arg-type]
        assert _systems(shop) == [1, 2]
        assert shop.control.notes.now.places.free_ways == ()
        assert _asks_for(shop, FLAT)
    # Kam es bis zum Ende, war der Weg frei, bis am hohen wieder jemand arbeitet.
    _runs(shop, FLAT, "low_start")
    (way,) = shop.control.notes.now.places.free_ways
    assert (way.program, way.leg.line) == (part, 1)
    assert not _asks_for(shop, FLAT)
    assert not _asks_for(shop, HIGH)


def test_what_is_on_the_table_outlives_the_service(shop: Shop, tmp_path: Path) -> None:
    """# SAFETY: Am nächsten Morgen sind beide Teile noch gespannt."""
    shop.load()
    _runs(shop, HIGH)
    kept = Notes.from_text(shop.control.notes.now.as_text())
    assert kept is not None
    (tmp_path / "next").mkdir()
    next_day = Shop(tmp_path / "next")
    next_day.control.notes.recall(kept)
    next_day.load()
    assert (_asks_for(next_day, FLAT), _asks_for(next_day, HIGH)) == (True, False)


def test_what_nobody_knows_is_confirmed_once(shop: Shop) -> None:
    """Der Vorschauprozess fragt, und danach weiß es der Service."""
    shop.load()
    unknown = Meeting(Leg(3, (0.0, 0.0, 0.0), (0.0, 0.0, -9.0)))
    shop.control.notes.recall(Notes())
    shop.previews.whereabouts = lambda job: Whereabouts(
        meetings=() if job.known.is_complete else (unknown,)
    )
    assert _codes(shop.check()) == ["low_start"]
    assert shop.start("low_start")["status"] == "accepted"
    assert shop.control.notes.now.places.is_complete
    shop.control.activity, shop.control.program["state"] = "idle", "finished"
    shop.control.revision += 1
    assert _codes(shop.check()) == []


def test_what_the_dialog_did_not_ask_nobody_has_confirmed(shop: Shop) -> None:
    """# SAFETY: Nach dem Stromausfall läuft zuerst ein Programm mit ``G92 Z0``. Danach, ob es dort
    richtig steht, fragt der Dialog, nach dem Tisch nicht. Das nächste muss danach fragen."""
    shop.load()
    unknown = Meeting(Leg(3, (0.0, 0.0, 0.0), (0.0, 0.0, -9.0)))
    shop.control.notes.recall(Notes())
    shop.previews.whereabouts = lambda job: Whereabouts(
        meetings=() if job.known.is_complete else (unknown,)
    )
    asks = shop.previews.summary
    shop.previews.summary = replace(asks, zero_from_start_line=2)
    assert _codes(shop.check()) == ["zero_from_position"]
    assert shop.start("zero_from_position")["status"] == "accepted"
    assert not shop.control.notes.now.places.is_complete
    shop.control.activity, shop.control.program["state"] = "idle", "finished"
    shop.control.revision += 1
    shop.previews.summary = asks
    assert _codes(shop.check()) == ["low_start"]


def test_without_a_preview_the_table_is_no_longer_known(shop: Shop) -> None:
    """# SAFETY: Wo es fräst, weiß dann niemand, auch wenn es bis zum Ende läuft."""
    shop.load()
    shop.previews.error = PreviewError("Zu lang.")
    assert shop.start("preview_failed")["status"] == "accepted"
    shop.control.activity, shop.control.program["state"] = "idle", "finished"
    shop.service.drain_events()
    assert not shop.control.notes.now.places.is_complete


def test_who_zeroes_stands_at_the_part_it_is_about(shop: Shop) -> None:
    """# SAFETY: Nach einem Fräserwechsel sind beide neu genullt, zuletzt der am hohen. Das Programm
    für das flache fragte dann nicht."""
    shop.load()
    control = shop.control
    control.origin.update(x=HIGH[0], y=HIGH[1], z=HIGH[2])
    control.tools = ToolsInUse((ToolData(1, 30.0, 6.0), ToolData(2, 0.0, 6.0)))
    control.tool_number = 1
    control.positions["z"] = HIGH[2] + 30.0
    zero = {"axis": "z", "wcs": "g54"}
    assert shop.run("wcs.zero_axis", zero)["status"] == "accepted"
    (place,) = control.notes.now.places.known
    x, y, _ = control.basis().start.position_mm
    assert (place.system, place.zero, place.areas) == (1, HIGH, (Area.around((x, y)),))
    assert (place.free_above_mm, place.tool, place.is_outlined) == (HIGH[2] + 1.0, None, False)
    assert (_asks_for(shop, HIGH), _asks_for(shop, FLAT)) == (False, True)
    # Der Knopf sagt, um welches System es geht, und nicht, welches gerade gilt. Ohne Länge ist die
    # Höhe die der Spindelnase, und an einer Kante sagt sie nichts.
    control.tool_number = 2
    assert shop.run("wcs.zero_axis", {**zero, "axis": "x"})["status"] == "accepted"
    assert control.notes.now.places.known[-1].free_above_mm == HIGH[2] + 1.0
    assert shop.run("wcs.zero_axis", {**zero, "wcs": "g55"})["status"] == "accepted"
    (_, other) = control.notes.now.places.known
    assert (other.system, other.tool, other.free_above_mm) == (2, 2, HIGH[2] + 31.0)


@pytest.mark.parametrize(
    ("number", "is_edge"), [(-3.0, True), (15.0, True), (None, False), (0.0, False), (-45.0, False)]
)
def test_only_beside_an_edge_the_part_reaches_up_to_the_tip(
    shop: Shop, number: float | None, is_edge: bool
) -> None:
    """„X ist hier -3“ sagt man an einer Kante. Bei 0 steht das Werkzeug über ihr, und bei -45
    leuchtet dort ein Laserkreuz."""
    shop.load()
    control = shop.control
    control.tools, control.tool_number = ToolsInUse((ToolData(1, 30.0, 6.0),)), 1
    control.positions["z"] = -10.0
    said = {} if number is None else {"position_mm": number}
    params = {"axis": "x", "wcs": "g54", **said}
    assert shop.run("wcs.zero_axis", params)["status"] == "accepted"
    (place,) = control.notes.now.places.known
    assert (place.edge_mm, place.flank_mm) == (-40.0, -40.0 if is_edge else None)


def test_who_takes_z_back_has_not_stood_on_top_of_it(shop: Shop) -> None:
    """# SAFETY: An der Kante des hohen drückt er Z statt X. Danach hielt der Service sie für dessen
    Oberseite, auch als er es gleich zurücknahm (B-329)."""
    shop.load()
    control = shop.control
    control.origin.update(x=HIGH[0], y=HIGH[1], z=HIGH[2])
    control.tools, control.tool_number = ToolsInUse((ToolData(1, 30.0, 6.0),)), 1
    control.follows_the_button = True
    control.basis()  # So sieht der Service die Nullpunkte vorher.

    def takes_back(kind: str = "button") -> None:
        (change, *_) = control.zero_history.record.changes[::-1]
        assert change.cause.kind == kind
        answer = shop.run("wcs.take_back", {"change": change.id})
        assert answer["status"] == "accepted", answer

    def zeroes(axis: str, at_mm: float) -> None:
        control.positions[axis] = at_mm + (30.0 if axis == "z" else 0.0)
        assert shop.run("wcs.zero_axis", {"axis": axis, "wcs": "g54"})["status"] == "accepted"
        control.basis()
        assert control.origin[axis] == at_mm

    zeroes("z", HIGH[2] - 20.0)
    (place,) = control.notes.now.places.known
    assert place.free_above_mm is not None
    # X an der falschen Stelle sagt über die Höhe nichts.
    zeroes("x", HIGH[0] + 2.0)
    takes_back()
    before = control.notes.now.places.known
    assert all(place.free_above_mm is not None for place in before)
    # Und was er getippt hat, hat er nicht berührt.
    assert shop.run("mdi.execute", {"line": "G10 L2 P1 Z-7"})["status"] == "accepted"
    control.origin["z"] = -7.0
    control.basis()
    takes_back("mdi")
    assert control.notes.now.places.known == before
    zeroes("z", HIGH[2] - 21.0)
    takes_back()
    for place in control.notes.now.places.known:
        assert (place.free_above_mm, place.top_mm) == (None, None)


def test_a_length_that_was_shortened_after_zeroing_is_asked_about(shop: Shop) -> None:
    """# SAFETY: Ein Programm hat T2 mit 36,25 mm vermessen, und Z ist damit genullt. Dann wählt
    jemand die 30 mm aus der Tabelle, und das nächste fuhr 6,25 mm zu tief (B-311)."""
    in_g54 = SystemUse(1, 1, is_chosen=False)
    shop.previews.summary = replace(shop.previews.summary, systems=(in_g54,))
    shop.load()
    control = shop.control
    control.tools = ToolsInUse((ToolData(2, 36.25, 6.0),))
    control.tool_number, control.tool_length_mm = 2, 36.25
    control.positions["z"] = -50.0

    def zeroes(axis: str, wcs: str = "g54") -> None:
        assert shop.run("wcs.zero_axis", {"axis": axis, "wcs": wcs})["status"] == "accepted"

    zeroes("z")
    assert [asdict(one) for one in control.notes.now.zeroed_with] == [
        {"system": 1, "origin_mm": control.origin["z"], "tool": 2, "length_mm": 36.25}
    ]
    assert _codes(shop.check()) == []
    control.tools = ToolsInUse((ToolData(2, 30.0, 6.0),))
    control.revision += 1
    asks = ["tool_length_changed"]
    assert _codes(shop.check()) == asks
    assert shop.start()["reason"] == "confirmation_required"
    # X zu nullen, ändert daran nichts, und es übersteht das Ausschalten.
    zeroes("x")
    kept = Notes.from_text(control.notes.now.as_text())
    assert kept is not None and kept.zeroed_with == control.notes.now.zeroed_with
    # Ein Stopp mitten darin hat noch nichts gezeigt, erst der Lauf bis zum Ende.
    for ends, still_asks in (("aborted", asks), ("finished", [])):
        control.revision += 1
        assert shop.start(*asks)["status"] == "accepted"
        control.activity, control.program["state"] = "idle", ends
        shop.service.drain_events()
        control.revision += 1
        assert _codes(shop.check()) == still_asks


def test_zeroing_anew_settles_the_shortened_length(shop: Shop) -> None:
    in_g54 = SystemUse(1, 1, is_chosen=False)
    shop.previews.summary = replace(shop.previews.summary, systems=(in_g54,))
    shop.load()
    control = shop.control
    control.tools = ToolsInUse((ToolData(2, 30.0, 6.0),))
    longer = ZeroedWith(1, control.origin["z"], 2, 36.25)
    control.notes.change(zeroed_with=(longer, replace(longer, system=2, origin_mm=0.0)))
    assert _codes(shop.check()) == ["tool_length_changed"]
    # Ohne Vorschau weiß niemand, wo es fräst. Am meisten spricht für den Nullpunkt, der gilt.
    shop.previews.error = PreviewError("Zu lang.")
    assert _codes(shop.check()) == ["preview_failed", "tool_length_changed"]
    shop.previews.error = None
    control.tool_number, control.tool_length_mm = 2, 30.0
    assert shop.run("wcs.zero_axis", {"axis": "z", "wcs": "g54"})["status"] == "accepted"
    assert _codes(shop.check()) == []


def test_the_check_knows_what_the_spindle_of_this_machine_can_do(tmp_path: Path) -> None:
    """# SAFETY: Mit einem Ausgang nur für „ein“ bliebe sie bei M4 stehen."""
    summary = replace(FakePreviews().summary, reverse_line=2, synchronized_line=3)
    for reverse, expected in (({"output": 1}, 1), (None, 2)):
        profile = mesa_profiles.load(tmp_path, spindle__reverse=reverse)
        shop = Shop(tmp_path / str(expected), profile)
        shop.previews.summary = summary
        shop.load()
        assert _codes(shop.check()) == ["spindle_unable"] * expected


def test_the_check_knows_which_speeds_this_spindle_has(tmp_path: Path) -> None:
    """# SAFETY: Und ob gerade überhaupt eine gilt (B-197)."""
    shop = Shop(tmp_path, mesa_profiles.load(tmp_path, spindle__rpm_min=6000))
    fast, slow = SpindleSpeed(12000.0, 2), SpindleSpeed(500.0, 3)
    shop.previews.summary = replace(
        shop.previews.summary,
        slowest_speed=slow,
        fastest_speed=fast,
        spindle_speed_line=4,
        spindle_speed_feed_line=4,
    )
    shop.load()
    assert _codes(shop.check()) == ["spindle_unable", "spindle_speed_limited"]
    shop.control.rpm_word = 12000.0
    assert _codes(shop.check()) == ["spindle_speed_unset", "spindle_speed_limited"]


def test_the_check_knows_whether_the_spindle_turns_already(shop: Shop) -> None:
    """# SAFETY: Schaltet sie danach jemand aus, braucht es ein Kommando, und nach jedem ist die
    Prüfung veraltet (B-213)."""
    shop.previews.summary = replace(shop.previews.summary, spindle_off_from_start_line=3)
    shop.load()
    assert _codes(shop.check()) == ["spindle_off"]
    shop.control.spindle_direction = "forward"
    checked = shop.check()
    assert _codes(checked) == []
    shop.run("mdi.execute", {"line": "M5"})
    shop.control.activity = "idle"
    assert shop.run("program.start", start_params(checked))["reason"] == "check_outdated"


def test_a_program_that_turns_the_probe_never_starts(shop: Shop) -> None:
    """# SAFETY: Sie risse Taster und Kabel ab. Viele Programme wechseln gar kein Werkzeug."""
    shop.previews.summary = replace(FITS, turning_tools=(UsedTool(99, 2),))
    shop.control.tools = ToolsInUse((ToolData(99, 89.5, 4.0),))
    shop.control.tool_number, shop.control.tool_length_mm = 99, 89.5
    shop.load()
    checked = shop.check()
    assert "probe_in_spindle" in _codes(checked)
    assert shop.run("program.start", start_params(checked))["reason"] == "start_blocked"


def test_a_program_that_takes_the_brake_away_never_starts(shop: Shop) -> None:
    """# SAFETY: Das sagt sein Text, auch wo die Vorschau nichts davon merkt (B-198)."""
    replace_program(shop.store, "part.ngc", "G21 G90\nG1 X9 F99\nM53 P0\nM2\n")
    shop.load()
    data = shop.check()["data"]
    assert isinstance(data, dict)
    assert [(one["code"], one["line"]) for one in data["findings"]] == [("unsupported_code", 3)]


def test_only_where_the_spindle_leads_the_path_is_unknown(shop: Shop) -> None:
    """Mit G74 und G84 stimmt sie auf 0,04 mm. Trotzdem lief es ohne Überwachung des Bereichs."""
    for line, expected in (("tapping_cycle_line", True), ("tapping_line", False)):
        shop.previews.summary = replace(shop.previews.summary, **{line: 3})
        shop.load()
        (code,) = _codes(shop.check())
        shop.start(code)
        assert (shop.control.requests[-1][1]["checked_range"] is not None) == expected
        shop.previews.summary = replace(shop.previews.summary, **{line: None})
        shop.control.activity = "idle"


def test_a_program_that_begins_with_another_tool_does_not_answer_it(doubtful: Shop) -> None:
    """Es kann vor seinem ersten Wechsel enden."""
    summary = doubtful.previews.summary
    doubtful.previews.summary = replace(summary, first_tool=7)
    assert _codes(doubtful.check()) == []

    assert doubtful.start()["status"] == "accepted"
    assert _tool_confirmed(doubtful) is False


# ---- Verfolgen -----------------------------------------------------------------------------------


@pytest.fixture
def running(shop: Shop) -> Shop:
    """Ein Lauf auf einer Bahn aus zehn Durchläufen derselben beiden Zeilen."""
    shop.previews.route = [(3, 10.0, 1.0, 0.0, 0.0), (4, 10.0, 0.0, 1.0, 0.0)] * 10
    shop.load()
    assert shop.start()["status"] == "accepted"
    return shop


def test_progress_and_remaining_time_follow_the_run(running: Shop) -> None:
    """In einer Schleife sagt die Zeilennummer nichts (B-62)."""
    assert running.program["progress"] == 0.0

    running.control.program.update(line=3, travelled_mm=105.0)
    program = running.program
    assert (program["path_index"], program["progress"]) == (10, 0.525)
    assert program["remaining_seconds"] == 10.0
    assert program["remaining_paused"] is False

    running.run("override.set", {"target": "feed", "value": 20.0})
    assert running.program["remaining_seconds"] == 30.0

    running.control.activity = "program_paused"
    assert running.program["remaining_paused"] is True


def test_a_finished_run_is_complete(running: Shop) -> None:
    running.control.program.update(line=4, travelled_mm=199.0)
    assert running.program["progress"] == 0.995
    running.control.activity, running.control.program["state"] = "idle", "finished"

    program = running.program

    assert (program["progress"], program["path_index"]) == (1.0, 20)
    assert program["remaining_seconds"] is None


def test_an_aborted_run_shows_how_far_it_came(running: Shop) -> None:
    running.control.program.update(line=3, travelled_mm=105.0)
    assert running.program["progress"] == 0.525
    running.control.activity, running.control.program["state"] = "idle", "aborted"

    program = running.program

    assert (program["progress"], program["path_index"]) == (0.525, 10)


def test_a_new_run_starts_from_zero(running: Shop) -> None:
    running.control.program.update(line=4, travelled_mm=199.0)
    assert running.program["progress"] == 0.995
    running.control.activity, running.control.program["state"] = "idle", "aborted"

    assert running.start()["status"] == "accepted"

    assert running.program["progress"] == 0.0


def test_the_last_run_never_speaks_for_the_next_one(running: Shop) -> None:
    """Die Maschine fährt schon, die Antwort auf den Start ist noch unterwegs."""
    running.control.program.update(line=4, travelled_mm=200.0)
    assert running.program["path_index"] == 19
    running.control.activity, running.control.program["state"] = "idle", "finished"
    running.service.drain_events()

    running.control.program.update(state="active", line=1, travelled_mm=3.0)
    program = running.program

    assert (program["progress"], program["path_index"], program["remaining_seconds"]) == (
        None,
        None,
        None,
    )


# ---- Vorschau ------------------------------------------------------------------------------------


def test_the_preview_revision_changes_with_its_context(shop: Shop) -> None:
    """Danach lädt die Oberfläche die Vorschau neu."""
    seen = [shop.revision]

    def changed() -> bool:
        seen.append(shop.revision)
        return seen[-1] != seen[-2]

    assert not changed()
    shop.load()
    assert changed()
    shop.control.active_wcs = "g55"
    assert changed()
    shop.control.parameters_version += 1
    assert changed()
    shop.control.tool_number = 5
    assert changed()
    shop.control.tool_length_mm = 12.0
    assert changed()
    # Beim Joggen bliebe sie sonst nie stehen.
    shop.control.positions["x"] += 10.0
    assert not changed()


def test_after_a_run_the_preview_still_belongs_to_the_pointer(running: Shop) -> None:
    """Nach Stopp in Zeile 6 war nach einem Wechsel der Ansicht Zeile 4 hervorgehoben."""
    job = running.previews.jobs[-1]
    running.control.program.update(line=3, travelled_mm=105.0)
    assert running.program["path_index"] == 10
    running.control.activity, running.control.program["state"] = "idle", "aborted"
    running.control.positions["x"] += 50.0
    revision = running.revision

    asyncio.run(running.service.programs.preview())

    assert running.previews.jobs[-1] == job
    assert (running.revision, running.program["path_index"]) == (revision, 10)
    # Ändert sich der Nullpunkt, gehört eine andere Vorschau zum Programm und kein Zeiger mehr.
    running.control.parameters_version += 1
    assert running.revision != revision
    assert running.program["path_index"] is None
    asyncio.run(running.service.programs.preview())
    assert running.previews.jobs[-1] != job


def test_a_second_screen_never_points_into_an_older_preview(shop: Shop) -> None:
    """Gerät B fuhr woandershin, öffnete die Vorschau und startete. Gerät A zeigte noch die alte
    und markierte darin den ganzen Lauf über den falschen Pfad."""
    shop.load()
    asyncio.run(shop.service.programs.preview())  # A
    shop.control.positions["x"] += 10.0
    asyncio.run(shop.service.programs.preview())  # B, von der neuen Stelle aus
    revision = shop.revision

    shop.start()

    assert shop.revision != revision


def test_a_preview_overtaken_by_another_one_is_the_newer_one(shop: Shop) -> None:
    """Der Nullpunkt änderte sich, während sie rechnete."""
    shop.load()
    shop.previews.error = PreviewOutdatedError()

    async def changes() -> None:
        shop.control.active_wcs = "g55"
        if len(shop.previews.jobs) > 1:
            shop.previews.error = None

    shop.previews.meanwhile = changes
    asyncio.run(shop.service.programs.preview())

    assert [job.start.offsets.wcs for job in shop.previews.jobs] == ["g54", "g55"]


def test_during_a_run_the_preview_is_the_one_from_the_start(shop: Shop) -> None:
    """Sonst begänne sie nach einem Werkzeugwechsel mitten im Programm."""
    shop.load()
    asyncio.run(shop.service.programs.preview())
    revision = shop.revision
    shop.start()
    assert shop.revision == revision  # Dieselbe Vorschau hat die Oberfläche schon.
    job = shop.previews.jobs[-1]

    shop.control.active_wcs, shop.control.tool_number = "g57", 5
    shop.control.positions["x"] = 1.0
    assert shop.revision == revision
    asyncio.run(shop.service.programs.preview())
    assert shop.previews.jobs[-1] == job

    shop.control.activity, shop.control.program["state"] = "idle", "finished"
    assert shop.revision != revision
    # Die neue Vorschau hat andere Pfade, der alte Zeiger passt nicht mehr dazu.
    assert shop.program["path_index"] is None
    asyncio.run(shop.service.programs.preview())
    assert shop.previews.jobs[-1].start.offsets.wcs == "g57"


def test_a_start_from_another_place_has_another_preview(shop: Shop) -> None:
    """Der Zeiger zählt die Pfade der Vorschau vom Start. Die Oberfläche braucht genau diese."""
    shop.load()
    asyncio.run(shop.service.programs.preview())
    shop.control.positions["x"] += 10.0
    revision = shop.revision

    shop.start()

    assert shop.revision != revision
    assert shop.program["path_index"] == 0


def test_without_a_program_there_is_no_preview(shop: Shop) -> None:
    with pytest.raises(PreviewError) as error:
        asyncio.run(shop.service.programs.preview())

    assert error.value.reason == "not_found"


def test_a_stored_program_can_be_previewed_without_loading(shop: Shop) -> None:
    asyncio.run(shop.service.programs.preview_stored("other.ngc", 0.1))

    job = shop.previews.jobs[-1]
    assert (job.name, job.max_deviation_mm) == ("other.ngc", 0.1)
    assert shop.control.requests == []


def test_a_draft_is_not_saved_for_its_preview(shop: Shop) -> None:
    """So prüft der Editor die Syntax."""
    before = shop.store.read("other.ngc")
    asyncio.run(shop.service.programs.preview_draft("other.ngc", "G1 X5\n", 0.05))

    assert shop.previews.jobs[-1].program == b"G1 X5\n"
    assert shop.store.read("other.ngc") == before
    with pytest.raises(ProgramStoreError):
        asyncio.run(shop.service.programs.preview_draft("../other.ngc", "M2\n", 0.05))
