"""Laden, prüfen, starten, verfolgen: das Programm aus Sicht des Service (ADR-0026)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from core.commands import MachineCommandService
from core.machine.control import Answer, ControlUnavailableError
from core.preview.job import Extent, PreviewError, Summary, UsedTool
from core.preview.service import PreviewOutdatedError
from core.program_store import ProgramStore, ProgramStoreError
from core.state_machine import COORDINATE_SYSTEMS
from core.tool_data import AbortedChange, ToolData, ToolsInUse
from core.tool_table import ToolTableStore
from core.zero_points import FIXED_PLACES, SystemUse, ZeroPoints, origin_number, shift_number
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

FITS = Summary((Extent(0.0, 10.0), Extent(0.0, 10.0), Extent(-10.0, 0.0)))
TOO_FAR = Summary((Extent(0.0, 900.0, None, 3), *FITS.extents[1:]))
PROBES = Summary(FITS.extents, probing_line=2)


class Shop:
    """Der Kommandodienst mit nachgebildeter Maschine, Ablage und Vorschau."""

    def __init__(self, directory: Path) -> None:
        self.control = FakeMachineControl()
        self.previews = FakePreviews()
        self.store: ProgramStore = stored_programs(directory, "part.ngc", "other.ngc")
        self.service: MachineCommandService = command_service(
            self.control, programs=self.store, previews=self.previews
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

    shop.store.put("part.ngc", "M2\n")
    assert path.read_text(encoding="utf-8") == text
    shop.store.delete("part.ngc")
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

    shop.store.put("part.ngc", "M2\n")
    shop.service.programs.source_changed("part.ngc")
    shop.source_becomes("changed")
    assert shop.program["checksum"] == loaded["checksum"]

    shop.store.delete("part.ngc")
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
    shop.store.put("part.ngc", "G1 Z-50 F100\nM2\n")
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
    shop.store.put("part.ngc", "M2\n")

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
    shop.previews.meanwhile = lambda: execute(shop.service, "wcs.zero_axis", {"axis": "z"})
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
        ("wcs.zero_axis", {"axis": "z"}),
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
    shop.run("wcs.zero_axis", {"axis": "x"})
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
        shop.load()

    def loads(self, way: Way = way_in_the_system_that_holds, chooses: int = 0) -> None:
        """So fährt das geladene Programm, und dieses System wählt es selbst."""
        self.shop.previews.way, self._chooses = way, chooses

    def asks(self) -> list[object]:
        """Prüfe das Programm und nenne die Fragen."""
        system = self._chooses or COORDINATE_SYSTEMS.index(self.control.active_wcs) + 1
        never = self._shifts_changed_by_the_program()
        use = SystemUse(system, 1, self._chooses != 0, never, never, leaves_without=never)
        self.shop.previews.summary = replace(FITS, systems=(use,))
        return _codes(self.shop.check())

    def _shifts_changed_by_the_program(self) -> tuple[int, ...]:
        """Fährt es ohne die Verschiebung denselben Weg, hat es sie selbst zurückgenommen."""
        now, way = self.control.basis().zero, self.shop.previews.way
        without = {axis: now.taking([shift_number(axis)], ZeroPoints()) for axis in range(3)}
        return tuple(
            axis for axis in range(3) if without[axis] != now and way(without[axis]) == way(now)
        )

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
        """Gib eine Verschiebung ein. Danach gilt ``shift``."""
        self.types(line)
        self.control.g92 = (shift[0], shift[1], shift[2])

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


def test_a_shift_that_the_operator_wants_is_a_question_only_once(zeros: Zeros) -> None:
    """# SAFETY: G92 überlebt den Stopp und jedes Programmende. Wer damit arbeitet, sagt es einmal.
    Eine Frage, die jedes Mal kommt, liest bald niemand mehr."""
    zeros.runs()
    zeros.control.g92 = (0.0, 0.0, -8.0)
    assert zeros.asks() == ["shift_changed"]
    refused = zeros.shop.run("program.start", start_params(zeros.shop.check()))
    assert refused["reason"] == "confirmation_required"
    assert zeros.asks() == ["shift_changed"]
    zeros.runs("shift_changed")
    zeros.runs()

    zeros.control.g92 = (0.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_changed"]
    finding = zeros.shop.check()["data"]["findings"][0]  # type: ignore[index]
    assert finding["line"] == 1 and "zurückgenommen" in finding["message"]


def test_nobody_confirms_what_does_not_matter_for_the_program(zeros: Zeros) -> None:
    """# SAFETY: Ein Programm, das die Verschiebung selbst zurücknimmt, startet ohne Frage. Wird es
    wieder gestoppt, liefe das übernächste still damit los (B)."""
    zeros.runs()
    zeros.control.g92 = (0.0, 0.0, -8.0)
    zeros.loads(way_without_shift())
    zeros.runs()
    zeros.loads()
    assert zeros.asks() == ["shift_changed"]


def test_a_zero_point_set_with_a_shift_is_not_right_without_it(zeros: Zeros) -> None:
    """# SAFETY: Nach dem Stopp in „G52 X60“ in MDI genullt. Ein Bohrprogramm bohrt richtig. Das
    nächste beginnt mit „G52 X0“ und lag 60 mm daneben, ohne eine Frage (B-129)."""
    zeros.runs()
    zeros.control.g92 = (60.0, 0.0, 0.0)
    zeros.types("G10 L20 P1 X0")
    zeros.control.origin["x"] = -40.0
    zeros.runs()
    zeros.loads(way_without_shift())
    assert zeros.asks() == ["shift_changed"]
    assert "Dieses Programm nimmt sie zurück. Der Nullpunkt liegt dadurch woanders" in zeros.says()


def test_a_typed_g52_counts_from_the_zero_point_he_knows(zeros: Zeros) -> None:
    """# SAFETY: Ein Programm für Kopien wird in der zweiten gestoppt, und G54 liegt danach 45 mm
    daneben. Er tippt „G52 X60“ für sein zweites Teil. Das bohrte 45 mm daneben, ohne eine Frage."""
    zeros.runs()
    zeros.control.origin["x"] += 45.0
    zeros.types("G52 X60")
    zeros.control.g92 = (60.0, 0.0, 0.0)
    assert "origin_changed" in zeros.asks()
    findings = zeros.shop.check()["data"]["findings"]  # type: ignore[index]
    assert "G54 ist verstellt: X um 45 mm." in " ".join(one["message"] for one in findings)


@pytest.mark.parametrize("back", ["G52 X0", "G92.1"])
def test_every_typed_shift_is_one_question(zeros: Zeros, back: str) -> None:
    """Zweites Teil mit „G52 X60“, dann zurück zum ersten: je eine Frage, und dann keine mehr."""
    zeros.runs()
    for _ in range(2):
        zeros.shifts("G52 X60", 60.0, 0.0, 0.0)
        zeros.runs("shift_changed")
        zeros.runs()
        zeros.shifts(back, 0.0, 0.0, 0.0)
        zeros.runs("shift_changed")
        zeros.runs()


def test_a_typed_shift_is_a_question_in_each_vice(zeros: Zeros) -> None:
    """# SAFETY: Er arbeitet in G55, und M2 hat auf G54 zurückgestellt. „G52 X60“ meint er für das
    Teil in G55. Es zählte für G54, und dort bohrte das nächste Programm 60 mm daneben, ohne eine
    Frage (B-159)."""
    zeros.chooses("g55")
    zeros.runs()
    zeros.control.active_wcs = "g54"
    zeros.shifts("G52 X60", 60.0, 0.0, 0.0)
    zeros.loads(way_in(2), chooses=2)
    zeros.runs("shift_changed")
    zeros.runs()
    zeros.loads(way_in(1), chooses=1)
    assert zeros.asks() == ["shift_changed", "wcs_changed"]
    assert "Alles ist um X 60 mm verschoben (G52 oder G92), in jedem Koordinaten" in zeros.says()


def test_each_vice_keeps_the_shift_he_has_confirmed_there(zeros: Zeros) -> None:
    """# SAFETY: Zwei Schraubstöcke, und für jeden hat er eine eigene Verschiebung. Der Rat für den
    einen löschte die für den anderen aus dem Gedächtnis (B-159). LinuxCNC hat immer nur eine, also
    fragt der Dialog bei jedem Wechsel und nennt die richtige. Danach fragt er nach der, die er
    dafür eingibt, denn für welchen er sie meint, weiß niemand."""
    vices = {1: ("X60 Z0", (60.0, 0.0, 0.0)), 2: ("X-20 Z3", (-20.0, 0.0, 3.0))}
    zeros.asks()
    for system, (line, shift) in vices.items():
        zeros.loads(way_in(system), chooses=system)
        zeros.shifts(f"G52 {line}", *shift)
        zeros.runs("shift_changed")
    for system in (1, 2, 1):
        line, shift = vices[system]
        zeros.loads(way_in(system), chooses=system)
        assert zeros.asks() == ["shift_changed"]
        assert f"Soll sie wieder gelten, in MDI G21 G52 {line} eingeben" in zeros.says()
        zeros.shifts(f"G21 G52 {line}", *shift)
        zeros.runs("shift_changed")
        assert zeros.asks() == []


def test_measuring_with_g92_is_one_question(zeros: Zeros) -> None:
    """Zum Messen „G92 X0“ und danach „G92.1“. Dass er nur gemessen hat, sieht niemand der Zeile an.
    Der Dialog riet einmal, den richtigen Nullpunkt neu zu setzen (B-153)."""
    zeros.runs()
    zeros.shifts("G92 X0", 17.0, 0.0, 0.0)
    zeros.shifts("G92.1", 0.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_changed"]
    assert "Eingegeben oder bestätigt war eine Verschiebung um X 17 mm" in zeros.says()
    zeros.runs("shift_changed")
    assert zeros.asks() == []


def test_whoever_works_with_g92_is_asked_once_it_is_gone(zeros: Zeros) -> None:
    """# SAFETY: Er hat mit G92 genullt und fräst damit. Danach tippt er „G92.1“. Das nächste
    Programm fuhr zum alten Nullpunkt, ohne eine Frage (B-158)."""
    zeros.runs()
    zeros.shifts("G92 X0", 17.0, 0.0, 0.0)
    zeros.runs("shift_changed")
    zeros.shifts("G92.1", 0.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_changed"]
    # Auch „G52 X60“ zählt nicht von der Stelle aus, die er mit G92 genannt hat.
    zeros.shifts("G52 X60", 60.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_changed"]
    assert "galt zuletzt eine Verschiebung um X 17 mm" in zeros.says()


@pytest.mark.parametrize("measures_in", [None, "g54", "g55"])
@pytest.mark.parametrize("ends", [("G92.1",), ("G92.1", "G92.1")], ids=["once", "twice"])
def test_what_g92_1_drops_as_well_is_a_question(
    zeros: Zeros, measures_in: str | None, ends: tuple[str, ...]
) -> None:
    """# SAFETY: Er arbeitet mit „G52 X60“ am zweiten Teil, misst mit „G92 Y0“ und nimmt es zurück.
    Damit ist auch sein G52 weg, und das Programm fuhr ins erste Teil (B-158). In einem anderen
    System gemessen oder „G92.1“ zweimal getippt, fragte lange niemand (B-160)."""
    zeros.runs()
    zeros.shifts("G52 X60", 60.0, 0.0, 0.0)
    zeros.runs("shift_changed")
    if measures_in:
        zeros.chooses(measures_in)
    zeros.shifts("G92 Y0", 60.0, 17.0, 0.0)
    if measures_in:
        zeros.chooses("g54")
    for line in ends:
        zeros.shifts(line, 0.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_changed"]
    advice = "Soll die um X 60 mm gelten, in MDI G21 G52 X60 eingeben und neu prüfen."
    assert advice in zeros.says()
    # So ist es wieder richtig. Eingegeben hat er sie aber noch einmal, und auch das zählt.
    zeros.shifts("G21 G52 X60", 60.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_changed"]
    assert (
        "Für G54 galt die um X 60 mm schon, als dort zuletzt genullt oder gefräst wurde."
        in zeros.says()
    )
    zeros.runs("shift_changed")
    assert zeros.asks() == []


@pytest.mark.parametrize("cancels", [False, True])
def test_measuring_before_the_first_start_does_not_drop_his_shift(
    zeros: Zeros, cancels: bool
) -> None:
    """# SAFETY: „G52 X60 Z4“ für das zweite Teil, dann misst er etwas, und erst danach startet er
    zum ersten Mal, oder er hat den Dialog davor abgebrochen. „G92.1“ nahm auch das „G52“ mit, und
    es bohrte am ersten Teil, 4 mm zu tief, ohne eine Frage (B-161)."""
    zeros.runs()
    zeros.shifts("G52 X60 Z4", 60.0, 0.0, 4.0)
    if cancels:
        assert zeros.asks() == ["shift_changed"]
    zeros.shifts("G92 Y0", 60.0, 17.0, 4.0)
    zeros.shifts("G92.1", 0.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_changed"]
    advice = "Soll die um X 60 mm, Z 4 mm gelten, in MDI G21 G52 X60 Z4 eingeben und neu prüfen."
    assert advice in zeros.says()


def test_whoever_cleans_up_after_a_program_is_not_asked_again(zeros: Zeros) -> None:
    """Dazu rät der Dialog, und danach ist alles, wie er es kennt."""
    zeros.runs()
    zeros.control.g92 = (60.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_changed"]
    assert "Soll das nicht gelten, in MDI G92.1 eingeben und neu prüfen." in zeros.says()
    zeros.shifts("G92.1", 0.0, 0.0, 0.0)
    assert zeros.asks() == []


def test_whoever_takes_his_own_shift_back_is_asked(zeros: Zeros) -> None:
    """# SAFETY: Der Dialog zeigte „mit G92 verschoben“. Er räumt das vermeintliche G92 mit „G92.1“
    auf und startet. Damit war sein „G52 X60“ weg, und es bohrte am ersten Teil (B-165)."""
    zeros.runs()
    zeros.shifts("G52 X60", 60.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_changed"]
    zeros.shifts("G92.1", 0.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_changed"]
    assert "G52 und G92 ersetzen einander, und G92.1 nimmt beides zurück." in zeros.says()


def test_the_same_shift_typed_again_is_a_question(zeros: Zeros) -> None:
    """# SAFETY: „G52 X60“ gilt noch, während er das nächste erste Teil nullt und fräst. Für das
    zweite tippt er dieselbe Zeile. Es bohrte noch einmal im ersten Teil (B-166)."""
    zeros.runs()
    zeros.shifts("G52 X60", 60.0, 0.0, 0.0)
    zeros.types("G10 L20 P1 X0 Y0 Z0")
    zeros.runs()
    zeros.types("G52 X60")
    assert zeros.asks() == ["shift_changed"]
    assert "Der Nullpunkt liegt dort also, wo er war, und nicht noch einmal so" in zeros.says()


def test_a_program_that_cleans_up_and_parks_does_not_hide_the_shift(zeros: Zeros) -> None:
    """# SAFETY: Es fräst das zweite Teil mit „G52 X60“, räumt mit „G92.1“ auf und fährt noch zur
    Seite. Das nächste bohrte am selben Teil 60 mm daneben, ohne eine Frage (B-162)."""
    zeros.runs()
    zeros.shifts("G52 X60", 60.0, 0.0, 0.0)

    def parks(zero: ZeroPoints) -> object:
        return zero.zero_of(1), way_without_shift()(zero)

    zeros.shop.previews.way = parks
    everywhere = (0, 1, 2)
    use = SystemUse(1, 1, False, ends_without=everywhere, leaves_without=everywhere)
    zeros.shop.previews.summary = replace(FITS, systems=(use,))
    assert _codes(zeros.shop.check()) == ["shift_changed"]
    zeros.starts("shift_changed")
    zeros.control.g92 = (0.0, 0.0, 0.0)
    zeros.loads()
    assert zeros.asks() == ["shift_changed"]
    assert "Soll sie wieder gelten, in MDI G21 G52 X60 eingeben und neu prüfen." in zeros.says()


def test_the_advice_after_a_lost_answer_does_not_hide_what_else_is_gone(zeros: Zeros) -> None:
    """# SAFETY: Die Antwort auf „G92 Y0“ geht verloren, und der Dialog rät zu „G92.1“. Damit ist
    auch „G52 X60“ weg, mit dem er gefräst hat, und danach fragte niemand (B-160)."""
    zeros.runs()
    zeros.shifts("G52 X60", 60.0, 0.0, 0.0)
    zeros.runs("shift_changed")
    zeros.control.answers["mdi.execute"] = ControlUnavailableError("Probe")
    zeros.shop.run("mdi.execute", {"line": "G92 Y0"})
    zeros.control.answers.clear()
    zeros.control.g92 = (60.0, 17.0, 0.0)
    assert zeros.asks() == ["shift_changed"]
    assert "Stimmt das nicht, in MDI G92.1 oder das richtige G52 eingeben" in zeros.says()
    zeros.shifts("G92.1", 0.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_changed"]
    assert "Für G54 galt zuletzt eine Verschiebung um X 60 mm" in zeros.says()


def test_what_a_second_device_may_not_do_takes_nothing_from_the_first(zeros: Zeros) -> None:
    """# SAFETY: Ein Gerät tippt „G52 X60“, und bevor es gilt, drückt jemand am zweiten „G54“.
    LinuxCNC ist beschäftigt und lehnt ab. Danach fragte niemand mehr, wenn ein Programm die
    Verschiebung zurücknahm (B-151)."""
    zeros.asks()
    control = zeros.control
    control.finishes = set()
    zeros.types("G52 X60")
    control.answers["wcs.set_active"] = Answer("busy", begun=False)
    assert zeros.shop.run("wcs.set_active", {"wcs": "g54"})["reason"] == "busy"
    # Erst jetzt kommt sie an und läuft zu Ende.
    control.g92 = (60.0, 0.0, 0.0)
    control.finish_the_last()
    for way in (way_in_the_system_that_holds, way_without_shift()):
        zeros.loads(way)
        assert zeros.asks() == ["shift_changed"]
        assert "um X 60 mm verschoben (G52 oder G92), in jedem Koordinatensystem" in zeros.says()


def test_two_devices_never_set_something_at_the_same_moment(zeros: Zeros) -> None:
    """# SAFETY: An den Zahlen in LinuxCNC wäre nicht zu sehen, wer davon was gesetzt hat."""
    checked = start_params(zeros.shop.check())
    control, service = zeros.control, zeros.shop.service
    control.silent = {"wcs.zero_axis"}

    async def both() -> list[dict[str, object]]:
        first = asyncio.create_task(execute(service, "wcs.zero_axis", {"axis": "x"}, client="a"))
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
    assert zeros.asks() == ["shift_changed"]
    finding = zeros.shop.check()["data"]["findings"][0]  # type: ignore[index]
    assert "Ob für G54 eine Verschiebung gelten soll" in finding["message"]
    assert "Jetzt gilt X 60 mm." in finding["message"]
    # Gibt er die Zeile noch einmal ein, ist alles gut.
    zeros.control.answers.clear()
    zeros.control.finishes = {"mdi.execute"}
    zeros.types("G92.1")
    zeros.control.g92 = (0.0, 0.0, 0.0)
    assert zeros.asks() == []


def test_a_typing_error_is_no_reason_to_ask(zeros: Zeros) -> None:
    """Die Meldung sagt ihm, dass nichts geschehen ist. Danach darf ihn niemand fragen."""
    zeros.asks()
    zeros.control.answers["mdi.execute"] = Answer("not_executed", "Probe")
    assert zeros.shop.run("mdi.execute", {"line": "G52 X60 Y"})["status"] == "rejected"
    assert zeros.asks() == []
    # Hat LinuxCNC davor doch etwas geändert, fragt der Dialog.
    zeros.control.g92 = (60.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_changed"]


@pytest.mark.parametrize("what", ["shift", "origin"])
def test_what_he_has_stopped_he_has_not_seen(zeros: Zeros, what: str) -> None:
    """# SAFETY: Er bestätigt, das Werkzeug fährt woandershin als gedacht, und er drückt „Stopp“.
    Beim nächsten Druck auf „Start“ fuhr es ohne ein Wort wieder dorthin (B-169)."""
    if what == "shift":
        zeros.shifts("G52 X60 Z4", 60.0, 0.0, 4.0)
    else:
        zeros.runs()
        zeros.control.origin["x"] += 45.0
    zeros.loads(way_in_the_system_that_holds)
    asks, says = zeros.asks(), zeros.says()
    assert asks == ["shift_changed" if what == "shift" else "origin_changed"]
    zeros.control.finishes = set()
    for _ in range(2):
        zeros.starts(*asks)
        # Dieselbe Frage mit denselben Worten.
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
    assert "liegt in X wieder, wo er zuletzt genullt oder gefräst wurde" in zeros.says()
    assert "Im letzten Startdialog lag er noch woanders." in zeros.says()


def test_a_start_that_was_refused_at_once_takes_nothing_away(zeros: Zeros) -> None:
    """# SAFETY: Ein zweites Gerät drückt „Start“, während „G52 X60“ noch läuft."""
    checked = start_params(zeros.shop.check())
    control, revision = zeros.control, zeros.control.revision
    control.finishes = set()
    zeros.types("G52 X60")
    control.revision = revision
    control.answers["program.start"] = Answer("busy", begun=False)
    assert zeros.shop.run("program.start", checked)["reason"] == "busy"
    control.g92 = (60.0, 0.0, 0.0)
    control.finish_the_last()
    zeros.loads(way_without_shift())
    assert zeros.asks() == ["shift_changed"]
    # Er weiß, was er getippt hat. Unklar ist daran nichts.
    assert "um X 60 mm verschoben (G52 oder G92), in jedem Koordinatensystem" in zeros.says()


@pytest.mark.parametrize("zeroes", ["button", "typed line"])
def test_zeroing_in_the_other_vice_does_not_take_his_shift_back(zeros: Zeros, zeroes: str) -> None:
    """# SAFETY: In G54 bohrt er mit „G52 X60“ das zweite Teil. Ein Programm in G55 nimmt das
    zurück, und er nullt dort neu. Danach bohrte das Programm für G54 beim ersten Teil (B-148)."""
    zeros.asks()
    zeros.shifts("G52 X60", 60.0, 0.0, 0.0)
    zeros.runs("shift_changed")
    zeros.chooses("g55")
    zeros.loads(way_without_shift())
    zeros.runs("shift_changed")
    zeros.control.g92 = (0.0, 0.0, 0.0)
    if zeroes == "button":
        zeros.shop.run("wcs.zero_axis", {"axis": "x"})
    else:
        zeros.types("G10 L20 P2 X0")
    zeros.control.origin["x"] = 3.0
    zeros.loads()
    assert zeros.asks() == []
    zeros.chooses("g54")
    assert "shift_changed" in zeros.asks()
    assert "Für G54 galt zuletzt eine Verschiebung um X 60 mm" in zeros.says()


def test_a_program_that_takes_the_shift_back_says_nothing_about_the_next(zeros: Zeros) -> None:
    """# SAFETY: Sein „G52 X60“ für das zweite Teil gilt, und das Programm für das erste beginnt mit
    „G52 X0“. Er bestätigt und denkt, danach gelte es wieder. Das nächste bohrte noch einmal im
    ersten Teil (B-167). Hat er gelesen, dass keine mehr gilt, fragt auch das erste nicht mehr."""
    zeros.asks()
    zeros.shifts("G52 X60", 60.0, 0.0, 0.0)
    zeros.loads(way_without_shift())
    zeros.runs("shift_changed")
    zeros.control.g92 = (0.0, 0.0, 0.0)
    zeros.loads()
    assert zeros.asks() == ["shift_changed"]
    assert "Eingegeben oder bestätigt war eine Verschiebung um X 60 mm" in zeros.says()
    for way in (way_without_shift(), way_in_the_system_that_holds):
        zeros.loads(way)
        zeros.runs(*["shift_changed"] * (way is not way_in_the_system_that_holds))


def test_a_shift_typed_after_g92_is_the_one_the_dialog_names(zeros: Zeros) -> None:
    """# SAFETY: „G92 X0 Z0“, dann „G52 X60 Z4“, und das Programm beginnt mit „G92.1“. Der Dialog
    nannte die Beträge von G92 und verschwieg, dass 60 und 4 mm fehlen (B-160)."""
    zeros.runs()
    zeros.shifts("G92 X0 Z0", 17.0, 0.0, -2.0)
    zeros.shifts("G52 X60 Z4", 60.0, 0.0, 4.0)
    zeros.loads(way_without_shift())
    assert zeros.asks() == ["shift_changed"]
    assert "Alles ist um X 60 mm, Z 4 mm verschoben (G52 oder G92)" in zeros.says()
    assert "Dieses Programm nimmt das zurück." in zeros.says()


def test_a_confirmed_shift_is_no_question_beside_another(zeros: Zeros) -> None:
    """„G52 X60“ gilt und ist bestätigt, und ein Programm hat G54 in Y verstellt. Der Dialog fragte
    nach beidem (B-148)."""
    zeros.asks()
    zeros.shifts("G52 X60", 60.0, 0.0, 0.0)
    zeros.runs("shift_changed")
    zeros.control.origin["y"] += 7.0
    zeros.runs("origin_changed")
    assert zeros.asks() == []


def test_zeroing_where_the_display_already_shows_zero_is_a_question(zeros: Zeros) -> None:
    """# SAFETY: Ein Programm ließ „G52 X60“ stehen, und das Werkzeug steht auf der angezeigten
    Null. „G10 L20 P1 X0“ ändert dann keine Zahl, und das nächste Programm mit „G52 X0“ am Anfang
    bohrte 60 mm daneben (B-149)."""
    zeros.runs()
    zeros.control.g92 = (60.0, 0.0, 0.0)
    zeros.types("G10 L20 P1 X0")
    zeros.loads(way_without_shift())
    assert zeros.asks() == ["shift_changed"]


def test_what_a_typed_line_calculates_is_a_question(zeros: Zeros) -> None:
    """# SAFETY: „G10 L2 P1 X[#5221+60]“ rechnet mit dem, was wirklich gilt. Hat ein Programm das
    verstellt, weiß er es nicht."""
    zeros.runs()
    zeros.control.origin["x"] += 45.0
    zeros.types("G10 L2 P1 X[#5221+60]")
    zeros.control.origin["x"] += 60.0
    assert zeros.asks() == ["origin_changed"]


def test_a_skipped_line_sets_nothing(zeros: Zeros) -> None:
    """# SAFETY: „/G92.1“ überliest LinuxCNC. Die Verschiebung des Programms galt danach als
    bekannt."""
    zeros.runs()
    zeros.control.g92 = (60.0, 0.0, 0.0)
    zeros.types("/G92.1")
    assert zeros.asks() == ["shift_changed"]


def test_an_offset_to_the_side_is_a_question(zeros: Zeros) -> None:
    """# SAFETY: „G43.1 X5“ aus einem Programm gilt noch. In MDI genullt, bohrt das nächste mit
    „G43 H1“ 5 mm daneben."""
    zeros.runs()
    zeros.control.tool_side_mm = 5.0
    zeros.types("G10 L20 P1 X0")
    zeros.control.tool_side_mm = 0.0
    zeros.control.origin["x"] -= 5.0
    assert zeros.asks() == ["origin_changed"]


def test_all_three_axes_zeroed_in_a_system_choose_it(zeros: Zeros) -> None:
    """Das Programm davor lief in G55, und „M2“ stellte auf G54. Nullt er dort alle drei, meint er
    G54. Nur in Z hält er es vielleicht noch für G55."""
    zeros.shop.run("wcs.set_active", {"wcs": "g55"})
    zeros.runs()
    zeros.control.active_wcs = "g54"
    for axis, asks in (("z", ["wcs_changed"]), ("x", ["wcs_changed"]), ("y", [])):
        zeros.shop.run("wcs.zero_axis", {"axis": axis})
        assert zeros.asks() == asks


def test_a_confirmed_g92_is_a_question_wherever_it_does_not_hold(zeros: Zeros) -> None:
    """# SAFETY: Viele Programme beginnen mit „G92.1“. Wer mit „G92 X0“ genullt hat, ist sie damit
    los. In G55 gilt die Verschiebung auch, und dort hat er an sie nicht gedacht."""
    zeros.asks()
    zeros.shifts("G92 X0", 50.0, 0.0, 0.0)
    zeros.runs("shift_changed")
    zeros.loads(way_without_shift())
    assert zeros.asks() == ["shift_changed"]
    zeros.loads(way_in(2), chooses=2)
    assert zeros.asks() == ["shift_changed"]


def test_two_changes_that_cancel_each_other_are_no_question(zeros: Zeros) -> None:
    """Es fährt genau dorthin, wo der Bediener es erwartet."""
    zeros.runs()
    zeros.control.g92 = (60.0, 0.0, 0.0)
    zeros.control.origin["x"] -= 60.0
    assert zeros.asks() == []


def test_what_only_matters_together_is_asked_as_a_whole(zeros: Zeros) -> None:
    """# SAFETY: Einzeln macht hier keines einen Unterschied, beide zusammen schon."""
    zeros.runs()
    zeros.control.g92, zeros.control.origin["x"] = (60.0, 0.0, 0.0), 5.0

    # Stellt man nur eines richtig, bleibt es beim falschen Weg.
    zeros.loads(lambda zero: zero[shift_number(0)] == 60.0 or zero[origin_number(1, 0)] == 5.0)
    assert zeros.asks() == ["shift_changed", "origin_changed"]
    # Jedes für sich bringt es zurück.
    zeros.loads(lambda zero: zero[shift_number(0)] == 60.0 and zero[origin_number(1, 0)] == 5.0)
    assert zeros.asks() == ["shift_changed", "origin_changed"]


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
    zeros.control.active_wcs, zeros.control.g92 = "g55", (60.0, 0.0, 0.0)
    moved = b"%d\t-4.0\n%d\t7.0\n" % (FIXED_PLACES[28][2], origin_number(6, 0))
    zeros.control.parameters += moved
    zeros.shop.previews.error = PreviewError("Endlos.", reason="preview_limit")
    asks = ["preview_failed", "wcs_changed", "shift_changed", "origin_changed", "origin_changed"]
    for _ in range(2):
        assert _codes(zeros.shop.check()) == asks
        zeros.starts(*asks)
    zeros.shop.previews.error = None
    for system in (1, 6):
        zeros.loads(way_in(system), chooses=system)
        assert zeros.asks()[0] == "shift_changed"
    assert zeros.asks() == ["shift_changed", "origin_changed"]
    # Hat sie inzwischen jemand zurückgenommen, vermisst er sie vielleicht.
    zeros.control.g92 = (0.0, 0.0, 0.0)
    assert zeros.asks() == ["shift_changed", "origin_changed"]


def test_without_a_preview_nobody_says_where_the_program_works(zeros: Zeros) -> None:
    zeros.runs()
    zeros.types("G10 L20 P2 X0")
    zeros.shop.previews.error = PreviewError("Endlos.", reason="preview_limit")
    findings = zeros.shop.check()["data"]["findings"]  # type: ignore[index]
    text = next(one["message"] for one in findings if one["code"] == "wcs_changed")
    assert text.startswith("Wählt das Programm nicht selbst ein Koordinatensystem, arbeitet es in")


def test_the_button_takes_back_only_a_shift_that_a_program_left_behind(zeros: Zeros) -> None:
    """# SAFETY: Seine eigene wirkt auch auf das Teil in G54. Er drückt den Knopf aber in G55."""

    def clears_shift(axis: str) -> object:
        zeros.shop.run("wcs.zero_axis", {"axis": axis})
        return zeros.control.requests[-1][1]["clears_shift"]

    zeros.asks()
    zeros.shifts("G92 X0", 50.0, 0.0, 0.0)
    assert clears_shift("x") is False
    zeros.runs()
    zeros.control.g92 = (60.0, 0.0, -8.0)
    assert (clears_shift("y"), clears_shift("x"), clears_shift("z")) == (False, True, True)


def test_a_height_typed_with_the_length_of_another_tool_is_a_question(zeros: Zeros) -> None:
    """# SAFETY: Den Knopf lehnt der Maschinenprozess dann ab. In MDI geht alles, und „G43 H3“ im
    Programm führe mit T3 um den Unterschied zu tief (B-135)."""
    control = zeros.control
    control.tool_number, control.tools = 3, ToolsInUse((ToolData(3, 30.0, 6.0),))
    for length, asks in ((50.0, ["origin_changed"]), (30.0, []), (0.0, [])):
        control.tool_length_mm = length
        zeros.types("G10 L20 P1 Z0")
        control.origin["z"] -= 5.0
        assert zeros.asks() == asks, length


def test_a_height_typed_after_an_aborted_change_is_a_question(zeros: Zeros) -> None:
    """# SAFETY: LinuxCNC rechnet mit T3 und seinen 30 mm. Vielleicht steckt schon T1."""
    control = zeros.control
    control.tool_number, control.tools = 3, ToolsInUse((ToolData(3, 30.0, 6.0),))
    control.tool_length_mm = 30.0
    control.aborted_change = AbortedChange((1,), 3)
    zeros.types("G10 L20 P1 Z0")
    control.aborted_change = None
    control.origin["z"] -= 5.0
    assert zeros.asks() == ["origin_changed"]


def test_another_device_takes_no_doubt_away(zeros: Zeros) -> None:
    """# SAFETY: Es prüft in dem Augenblick, in dem am ersten jemand mit der falschen Länge nullt.
    Danach galt die Höhe als richtig."""
    control = zeros.control
    control.tool_number, control.tools = 3, ToolsInUse((ToolData(3, 30.0, 6.0),))
    control.tool_length_mm = 50.0
    zeros.types("G10 L20 P1 Z0")
    control.tool_length_mm = 30.0
    zeros.asks()
    control.origin["z"] -= 5.0
    zeros.looks()
    assert zeros.asks() == ["origin_changed"]


@pytest.mark.parametrize(
    ("line", "moves", "asks"),
    [
        ("G92 X0", "g92", ["shift_changed", "origin_changed"]),
        ("G10 L20 P1 X0", "origin", []),
        ("G10 L2 P1 X[#5221+60]", "origin", ["origin_changed"]),
    ],
)
def test_another_device_does_not_interrupt_a_typed_line(
    zeros: Zeros, line: str, moves: str, asks: list[str]
) -> None:
    """Auch was für eine Zeile es war, zählt noch, wenn die neue Zahl erst danach kommt."""
    zeros.runs()
    zeros.control.origin["x"] += 45.0
    zeros.types(line)
    zeros.asks()  # Das zweite Gerät. Starten könnte es damit nicht, der Stand ist schon veraltet.
    if moves == "g92":
        zeros.control.g92 = (17.0, 0.0, 0.0)
    else:
        zeros.control.origin["x"] += 60.0
    zeros.looks()
    assert zeros.asks() == asks
    assert "ein Programm stehen lassen" not in zeros.says()


def test_zeroing_counts_even_if_the_number_stays_the_same(zeros: Zeros) -> None:
    """# SAFETY: Ein Programm hat in Y 7 mm stehen lassen. Er nullt G55 mit „G10 L20 P2 Y0“, und die
    Zahl bleibt dabei zufällig, wie sie war. Ein Programm mit „G92.1“ fuhr dort um die Verschiebung
    daneben, ohne eine Frage."""
    zeros.runs()
    zeros.control.g92 = (0.0, -7.0, 0.0)
    zeros.loads(way_without_shift(2), chooses=2)
    zeros.runs()
    zeros.types("G10 L20 P2 Y0")
    assert zeros.asks() == ["shift_changed"]


@pytest.mark.parametrize("shift", ["G92 X0", "G52 X50"])
@pytest.mark.parametrize(
    ("line", "asks"), [("G10 L20 P1 X0", []), ("G10 L2 P1 X5", ["shift_changed"])]
)
def test_zeroing_anew_after_a_program_took_back_his_shift(
    zeros: Zeros, shift: str, line: str, asks: list[str]
) -> None:
    """Nach seiner Verschiebung läuft ein Programm mit „G92.1“. Nullt er danach mit „G10 L20“, liegt
    die Null da, wo er steht, und niemand fragt. Bei „G10 L2“ nennt er nur eine Zahl. Dass seine
    Verschiebung nicht mehr dazukommt, weiß er vielleicht nicht. Und in G55 hat er nichts
    gesetzt."""
    zeros.asks()
    zeros.shifts(shift, 50.0, 0.0, 0.0)
    zeros.loads(lambda zero: "fährt nirgends hin")
    zeros.runs()
    zeros.control.g92 = (0.0, 0.0, 0.0)
    zeros.types(line)
    zeros.control.origin["x"] = 5.0
    zeros.loads()
    assert zeros.asks() == asks
    zeros.loads(way_in(2), chooses=2)
    assert zeros.asks() == ["shift_changed", "wcs_changed"]
    assert "Eingegeben oder bestätigt war eine Verschiebung um X 50 mm" in zeros.says()


def test_two_vices_zeroed_by_hand_are_no_question(zeros: Zeros) -> None:
    """Vor jedem Lauf nullt er in G54 und in G55. Die Frage kam jedes Mal."""
    zeros.loads(way_in(1), chooses=1)
    for place in (1.0, 2.0, 3.0):
        for wcs in ("g54", "g55"):
            zeros.shop.run("wcs.set_active", {"wcs": wcs})
            zeros.shop.run("wcs.zero_axis", {"axis": "x"})
            zeros.control.origin["x"] = place
        zeros.runs()
        zeros.control.active_wcs = "g54"


def test_a_zero_point_moved_by_a_program_is_a_question(zeros: Zeros) -> None:
    """# SAFETY: „G10 L2“ bleibt nach dem Stopp und nach dem Ende (D). Wer selbst nullt, weiß es."""
    zeros.control.revision = 1
    zeros.asks()
    zeros.types("G10 L20 P1 X0")
    zeros.control.origin["x"] = 30.0
    zeros.runs()
    zeros.control.origin["x"] = 90.0
    assert zeros.asks() == ["origin_changed"]
    # Auch wer danach etwas anderes eingibt, kennt sie noch nicht.
    zeros.types("G4 P0")
    assert zeros.asks() == ["origin_changed"]
    zeros.shop.run("wcs.zero_axis", {"axis": "x"})
    assert zeros.asks() == []


def test_the_dialog_names_the_zero_point_that_the_program_chooses(zeros: Zeros) -> None:
    """Es zeigte G54, auch wenn alles in G55 läuft."""
    zeros.control.parameters = b"5220\t1.0\n5241\t7.0\n5243\t-9.5\n5250\t30.0\n"
    moment = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    zeros.control.changed_at["g55"] = moment
    zeros.loads(way_in(2), chooses=2)
    zeros.asks()
    data = zeros.shop.check()["data"]
    assert isinstance(data, dict)
    assert data["origin"] == {
        "wcs": "g55",
        "position": {"x": 7.0, "y": 0.0, "z": -9.5},
        "rotation_deg": 30.0,
        "g92_active": False,
        "changed_at": "2026-12-26T12:00:00.000Z",
    }
    zeros.loads()
    zeros.asks()
    data = zeros.shop.check()["data"]
    assert isinstance(data, dict)
    assert data["origin"]["wcs"] == "g54"


def test_the_dialog_shows_the_zero_point_in_which_the_program_cuts(zeros: Zeros) -> None:
    """# SAFETY: Es fährt in G54 nur hoch und fräst in G55. Mit der Lage von G54 vor Augen startete
    er ein Programm für den anderen Schraubstock (B-167)."""
    up, cuts = SystemUse(1, 1, is_chosen=False, cuts=False, cuts_with=()), SystemUse(2, 5, True)
    zeros.shop.previews.summary = replace(FITS, systems=(up, cuts))
    data = zeros.shop.check()["data"]
    assert isinstance(data, dict)
    assert data["origin"]["wcs"] == "g55"
    # Und genullt hat er G54. Woran der Dialog zweifelt, zeigt seine Zeile.
    zeros.shop.run("wcs.zero_axis", {"axis": "x"})
    (finding,) = zeros.shop.check()["data"]["findings"]  # type: ignore[index]
    assert (finding["code"], finding["line"]) == ("wcs_changed", 5)
    assert "Das Programm arbeitet in G55" in finding["message"]
    # Fräst es nirgends, zählt, wo es zuerst fährt.
    zeros.shop.previews.summary = replace(FITS, systems=(up, replace(up, system=2, line=5)))
    data = zeros.shop.check()["data"]
    assert isinstance(data, dict)
    assert data["origin"]["wcs"] == "g54"


@pytest.mark.parametrize("acts", ["typed line", "button"])
def test_what_the_operator_does_right_after_a_run_is_known_at_once(zeros: Zeros, acts: str) -> None:
    """Schaltet er danach aus, fragte sonst am Morgen der Dialog nach seinem eigenen Nullpunkt."""
    zeros.runs()
    if acts == "typed line":
        zeros.types("G10 L20 P1 X0")
    else:
        zeros.shop.run("wcs.zero_axis", {"axis": "x"})
    zeros.control.origin["x"] = 30.0
    zeros.looks()
    known = zeros.control.zero_points.known
    assert known is not None and known.points == zeros.control.basis().zero
    assert zeros.asks() == []


def test_what_a_line_does_not_say_is_a_question(zeros: Zeros) -> None:
    """# SAFETY: Ein Unterprogramm aus einer anderen Datei kann alles verstellen."""
    zeros.asks()
    zeros.types("o<null> call")
    zeros.control.origin["x"] = 30.0
    assert zeros.asks() == ["shift_changed", "origin_changed"]
    assert "ein Unterprogramm aufgerufen worden (M98)" in zeros.says()


def test_after_a_start_that_came_too_late_the_operator_goes_on(zeros: Zeros) -> None:
    """Der Stand ist noch derselbe wie bei der Prüfung. Trotzdem war das Nullen danach seins."""
    checked = start_params(zeros.shop.check())
    revision = zeros.control.revision
    zeros.control.answers["program.start"] = Answer("not_executed", "Probe")
    assert zeros.shop.run("program.start", checked)["status"] == "rejected"
    zeros.control.revision = revision
    zeros.types("G10 L20 P1 X0")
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
    zeros.types("G10 L2 P1 X20")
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
