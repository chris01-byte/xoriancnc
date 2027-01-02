"""Start, Neustart und Profilwechsel im Hintergrund, mit nachgebildetem LinuxCNC."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable, Coroutine
from dataclasses import replace
from pathlib import Path

import pytest
from aiohttp import ClientSession

from api.schemas import ApiSchemaValidator
from api.status_stream import StatusWebSocketServer
from config.profile import MachineProfile, ManualHoming, load_profile
from core.commissioning.record import Commissioning, _Run
from core.configuration import default_runtime_directory
from core.errors import SimulatorRuntimeError
from core.machine_data import folder_of, measured_with
from core.machine_notes import LengthReference, Notes
from core.operation_log import LOGGER_NAME
from core.parameter_file import ParameterFile
from core.preview.service import PreviewService
from core.profile_manager import (
    ProfileActivationResult,
    ProfileManager,
    ProfileStore,
    ProfileStoreError,
)
from core.program_store import ProgramStore
from core.simulator import SimulatorRuntime
from core.tool_table import ToolTableStore
from tests import mesa_profiles
from tests.fakes import process_event, validate_event, validate_snapshot
from tests.hal import fake_linuxcnc
from tests.loop_turns import counted_turns
from tests.visitors import ACCESS_KEY
from xoriand.app import RuntimeSupervisor, _active_profile

_TOOL = {
    "tool": 1,
    "pocket": 1,
    "type": "drill",
    "length_mm": 50.0,
    "diameter_mm": 3.0,
    "comment": "",
}


def _supervisor(profile: MachineProfile, tmp_path: Path, directory: Path) -> RuntimeSupervisor:
    return RuntimeSupervisor(
        profile,
        runtime_directory=directory,
        program_store=ProgramStore(tmp_path / "programs"),
        preview_service=PreviewService(),
    )


def _tools_of(supervisor: RuntimeSupervisor) -> list[object]:
    async def ask() -> dict[str, object]:
        command = {"id": "t", "action": "tool.table.get", "params": {}}
        return await supervisor.execute(command, "test", 0.0)

    table = asyncio.run(ask())["data"]
    assert isinstance(table, dict)
    return [tool["tool"] for tool in table["tools"]]


def test_zero_points_and_tools_belong_to_the_machine(repository_root: Path, tmp_path: Path) -> None:
    """# SAFETY: Eine Kopie des Profils mit einer Änderung stand mit G54 auf 0 und ohne Werkzeug da
    (B-30). Eine andere Maschine bekam dafür mit „--runtime-directory“ die des vorigen (B-231)."""
    mill = load_profile(repository_root / "profiles" / "sim.toml")
    copy = replace(mill, runtime_name="copy")
    router = replace(copy, machine_name="Router")
    directory = tmp_path / "runtime"
    first = _supervisor(mill, tmp_path, directory)
    first._session.commands._required_tool_table_store().replace([_TOOL])

    assert _tools_of(_supervisor(copy, tmp_path, directory)) == [1]
    assert _tools_of(_supervisor(router, tmp_path, directory)) == []
    folders = {_folder(_supervisor(p, tmp_path, directory)) for p in (mill, copy, router)}
    assert len(folders) == 2
    # Die Laufordner bleiben beim Profil, und dort liegt sonst nichts.
    assert first._runtime_directory_for(copy) == directory / "copy"
    assert {folder.parent for folder in folders} == {directory / "machines"}


def _folder(supervisor: RuntimeSupervisor) -> Path:
    return supervisor._session.runtime._parameters._stored.parent


@pytest.mark.parametrize("is_configured", [True, False])
def test_the_folders_are_below_the_home_directory(
    repository_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    is_configured: bool,
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    mill = load_profile(repository_root / "profiles" / "sim.toml")
    supervisor = RuntimeSupervisor(
        mill,
        runtime_directory=tmp_path / "elsewhere" if is_configured else None,
        program_store=ProgramStore(tmp_path / "programs"),
        preview_service=PreviewService(),
    )
    data = tmp_path / ("elsewhere" if is_configured else "home/.xoriancnc")
    assert _folder(supervisor).parent == data / "machines"
    if not is_configured:
        assert supervisor._runtime_directory_for(mill) == default_runtime_directory(mill)


def test_the_first_start_takes_over_what_lies_with_the_profile(
    repository_root: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Vor LP-10 lag alles in einem Ordner je Profil."""
    mill = load_profile(repository_root / "profiles" / "sim.toml")
    directory = tmp_path / "runtime"
    ToolTableStore(directory / mill.runtime_name).replace([_TOOL])
    # Schon vor dem ersten Start sagt die Prüfung, was dann gilt.
    router = _supervisor(
        replace(mill, machine_name="Router", runtime_name="r"), tmp_path, directory
    )
    new, in_force = router.machines(mill)
    assert (new.tools, in_force.tools, in_force.name) == (1, 0, "Router")

    with caplog.at_level("INFO"):
        supervisor = _supervisor(mill, tmp_path, directory)
    assert _tools_of(supervisor) == [1]
    assert "Nullpunkte und Werkzeuge aus" in caplog.text
    assert (directory / mill.runtime_name / "xoriancnc.tools.json").exists()
    # Danach zählt nur noch der neue Ordner, auch wenn die Maschine einen anderen Namen bekommt.
    supervisor._session.commands._required_tool_table_store().replace([])
    renamed = replace(mill, machine_name="Neuer Name")
    for profile in (mill, renamed):
        assert _tools_of(_supervisor(profile, tmp_path, directory)) == []
    assert supervisor.drain_events() == []
    # Es sei denn, die alte Fassung hat danach weitergearbeitet. Das erfährt der Bediener (B-309).
    another = {**_TOOL, "tool": 2, "pocket": 2}
    ToolTableStore(directory / mill.runtime_name).replace([_TOOL, another])
    assert supervisor.machines(mill)[0].tools == 2
    again = _supervisor(mill, tmp_path, directory)
    assert _tools_of(again) == [1, 2]
    (event,) = again.drain_events()
    validate_event(event)
    assert (event["name"], event["severity"]) == ("message", "warning")
    assert "hat eine ältere Fassung der Steuerung gearbeitet" in str(event["message"])
    assert ".before-1" in str(event["message"])


def test_what_happened_before_the_start_reaches_the_screen(
    repository_root: Path, tmp_path: Path
) -> None:
    """Beides geschieht, solange der Service nicht läuft. Gehen die Nullpunkte zurück, oder blieb
    eine neue Version nicht, muss es auch wissen, wer nicht dabei war."""
    profile = load_profile(repository_root / "profiles/sim.toml")
    supervisor = _supervisor(profile, tmp_path, tmp_path / "run")

    supervisor.tell_what_is_restored(
        {"created_at": "2027-01-02T10:00:00+00:00", "kept_as": "/daten/backups/davor.tar.gz"}
    )
    supervisor.tell_that_the_update_failed("Die neue Version antwortet nicht.")

    restored, failed = supervisor.drain_events()
    for event in (restored, failed):
        validate_event(event)
        assert event["severity"] == "warning"
    assert "stammen jetzt aus der Sicherung vom 02.01.2027" in str(restored["message"])
    assert "Der Startdialog fragt nach jedem Nullpunkt" in str(restored["message"])
    assert "/daten/backups/davor.tar.gz" in str(restored["message"])
    assert failed["message"] == "Die neue Version antwortet nicht."
    assert supervisor.drain_events() == []


def test_without_its_data_the_control_does_not_start(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Sonst sähe es aus, als hätte noch nie jemand einen Nullpunkt gesetzt."""

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    mill = load_profile(repository_root / "profiles" / "sim.toml")
    directory = tmp_path / "runtime"
    ToolTableStore(directory / mill.runtime_name).replace([_TOOL])
    monkeypatch.setattr("core.machine_data.shutil.copyfile", full)
    obstacle = _supervisor(mill, tmp_path, directory)._session.profile.obstacle
    assert obstacle is not None
    assert obstacle.startswith("Nullpunkte und Werkzeuge ließen sich nicht in den neuen Ordner")
    monkeypatch.undo()
    assert _supervisor(mill, tmp_path, directory)._session.profile.obstacle is None


def test_a_placeholder_shows_the_tools_of_its_machine_and_takes_nothing_over(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: Ist offen, welches Profil gilt, springt das vom Simulator ein. Es übernähme sonst
    die Nullpunkte der echten Maschine in den Simulator."""
    real = mesa_profiles.load(tmp_path)
    directory = tmp_path / "runtime"
    ToolTableStore(directory / real.runtime_name).replace([_TOOL])
    simulator = load_profile(repository_root / "profiles" / "sim.toml")
    placeholder = replace(
        simulator, runtime_name=real.runtime_name, obstacle="?", stands_for=real.identity
    )
    assert _tools_of(_supervisor(placeholder, tmp_path, directory)) == []
    assert not (directory / "machines").exists()
    assert _tools_of(_supervisor(real, tmp_path, directory)) == [1]
    assert _tools_of(_supervisor(placeholder, tmp_path, directory)) == [1]
    assert _tools_of(_supervisor(simulator, tmp_path, directory)) == []


def test_a_restart_takes_what_has_been_corrected_meanwhile(
    repository_root: Path, tmp_path: Path
) -> None:
    """# SAFETY: „Erst die Ursache beheben, dann neu starten“ sagt der Bildschirm. Danach galten
    aber noch die alten Schritte je Millimeter (B-228)."""
    mill = load_profile(repository_root / "profiles" / "sim.toml")
    found = [replace(mill, obstacle="Es ist noch kein Profil aktiviert.")]
    supervisor = RuntimeSupervisor(
        found[0],
        runtime_directory=tmp_path / "runtime",
        program_store=ProgramStore(tmp_path / "programs"),
        preview_service=PreviewService(),
        look_again=lambda: found[-1],
    )

    async def restart() -> MachineProfile:
        command = {"id": "r", "action": "control.restart", "params": {}}
        assert (await supervisor.execute(command, "test", 0.0))["status"] == "accepted"
        while supervisor._in_transition:
            await asyncio.sleep(0.01)
        return supervisor._session.profile

    async def scenario() -> None:
        supervisor.start()
        while supervisor._in_transition:
            await asyncio.sleep(0.01)
        assert (await restart()).obstacle == "Es ist noch kein Profil aktiviert."
        found.append(replace(mill, runtime_name="corrected", obstacle="Und noch eine Warnung."))
        assert (await restart()).obstacle == "Und noch eine Warnung."
        assert supervisor.snapshot()["link"]["linuxcnc_failure"]["cause"] == (  # type: ignore[index]
            "Und noch eine Warnung."
        )

    asyncio.run(scenario())


class Plant:
    """Service samt HTTP-Server über einem nachgebildeten LinuxCNC."""

    def __init__(self, repository_root: Path, directory: Path) -> None:
        self.fake = directory / "fake"
        self.runtime = directory / "runtime"
        validator = ApiSchemaValidator()
        self.store = ProfileStore(directory / "profiles")
        self.store.initialize(repository_root / "profiles" / "sim.toml")
        self.supervisor = RuntimeSupervisor(
            load_profile(repository_root / "profiles" / "sim.toml"),
            runtime_directory=directory / "runtime",
            program_store=ProgramStore(directory / "programs"),
            preview_service=PreviewService(),
        )
        self.manager = ProfileManager(self.store, self.supervisor)
        self.server = StatusWebSocketServer(
            self.supervisor,
            validator,
            command_handler=self.supervisor,
            profile_manager=self.manager,
            program_service=self.supervisor,
            access_key=ACCESS_KEY,
            port=0,
        )
        self.status = self.supervisor.snapshot
        # Auch der Server holt Ereignisse ab. Hier stehen alle, egal wer schneller war.
        self.events: list[dict[str, object]] = []
        drain_events = self.supervisor.drain_events

        def recorded() -> list[dict[str, object]]:
            events = drain_events()
            self.events.extend(events)
            return events

        self.supervisor.drain_events = recorded  # type: ignore[method-assign]

    @property
    def event_names(self) -> list[object]:
        self.supervisor.drain_events()
        return [event["name"] for event in self.events]

    def add_profile(self, name: str) -> None:
        text = self.store.read("sim")
        self.store.put(name, text.replace('name = "Simulator"', f'name = "{name}"'))

    def activate(self, name: str) -> ProfileActivationResult:
        return self.manager.activate(name, self.store.read(name))

    async def command(self, action: str) -> dict[str, object]:
        command = {"v": 1, "type": "command", "id": action, "action": action, "params": {}}
        response = await self.supervisor.execute(command, "client", time.monotonic())
        ApiSchemaValidator().validate_command_response(response)
        return response

    async def settled(self) -> None:
        """Warte, bis die Aufsicht den nächsten Auftrag annimmt."""
        while self.supervisor._in_transition:
            await asyncio.sleep(0.01)

    async def until(self, condition: Callable[[dict], bool], seconds: float = 5.0) -> dict:
        """Warte auf einen Status. Jeder unterwegs muss den Vertrag erfüllen."""
        for _ in range(int(seconds / 0.01)):
            status = self.status()
            validate_snapshot(status)
            if condition(status):
                return status
            await asyncio.sleep(0.01)
        raise AssertionError(f"Zustand nicht erreicht: {status['link']}")


@pytest.fixture
def run(
    repository_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    no_other_linuxcnc: None,
) -> Callable[[Callable[[Plant], Coroutine[object, object, None]], str], None]:
    """Führe einen Testablauf mit laufendem Service aus und beende ihn danach geordnet."""
    executable = fake_linuxcnc.install(tmp_path / "fake")
    original = SimulatorRuntime.__init__

    def with_fake(self: SimulatorRuntime, *arguments: object, **options: object) -> None:
        original(self, *arguments, **{**options, "executable": executable})  # type: ignore[arg-type]

    monkeypatch.setattr(SimulatorRuntime, "__init__", with_fake)
    monkeypatch.setattr("core.simulator._require_linuxcnc_module", lambda: None)

    def execute(
        scenario: Callable[[Plant], Coroutine[object, object, None]],
        first_start: str = fake_linuxcnc.SERVE,
    ) -> None:
        async def main() -> None:
            fake_linuxcnc.play(tmp_path / "fake", first_start)
            plant = Plant(repository_root, tmp_path)
            await plant.server.start()
            try:
                plant.supervisor.start()
                await scenario(plant)
            finally:
                await plant.server.close()

        asyncio.run(main())

    return execute


def test_the_service_answers_while_the_control_is_starting(run) -> None:  # type: ignore[no-untyped-def]
    """Der Status zeigt starting, dann connected. Kommandos nennen den Grund der Ablehnung."""

    async def scenario(plant: Plant) -> None:
        assert plant.status()["link"]["linuxcnc"] == "starting"
        response = await plant.command("machine.enable")
        assert (response["status"], response["reason"]) == ("rejected", "control_starting")
        assert (await plant.command("control.restart"))["reason"] == "busy"

        assert plant.status()["activity"] == "starting"

        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        assert plant.status()["activity"] == "estop"
        assert (await plant.command("machine.enable"))["status"] == "accepted"
        assert plant.status()["activity"] == "idle"
        assert (await plant.command("control.restart"))["reason"] == "wrong_mode"

    run(scenario, "wait 0.3\nready\nserve")


def test_a_failure_rejects_every_command_until_the_restart(run) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: Stopp meldet nach einem Ausfall einen Fehler statt „angenommen" (B-09)."""

    async def scenario(plant: Plant) -> None:
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        status = await plant.until(lambda status: status["link"]["linuxcnc"] == "failed", 1.0)
        assert status["link"]["linuxcnc_failure"]["cause"] == "milltask hat sich beendet."
        assert status["link"]["linuxcnc_failure"]["during"] == "operation"
        assert (status["activity"], status["machine_state"]) == ("failed", "off")
        for action in ("program.stop", "machine.disable", "machine.enable"):
            response = await plant.command(action)
            assert (response["status"], response["reason"]) == ("rejected", "control_failed")
            assert "milltask hat sich beendet." in str(response["message"])
            assert "Not-Aus" in str(response["message"])
        # Was der Service allein weiß, geht weiter.
        assert (await plant.command("tool.table.get"))["status"] == "accepted"
        assert plant.event_names == ["control_failed"]

        fake_linuxcnc.play(plant.fake, fake_linuxcnc.SERVE)
        assert (await plant.command("control.restart"))["status"] == "accepted"
        assert plant.status()["link"]["linuxcnc"] == "starting"
        status = await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        assert status["link"]["linuxcnc_failure"] is None

    run(scenario, "ready\nwait 0.3\nfail milltask hat sich beendet.\nexit 4")


def test_state_changes_and_activations_reach_the_log(run, caplog) -> None:  # type: ignore[no-untyped-def]
    """Der API-Server fragt zehnmal je Sekunde nach Ereignissen. Dabei fallen Wechsel auf."""
    caplog.set_level("INFO", logger=LOGGER_NAME)

    async def scenario(plant: Plant) -> None:
        plant.add_profile("neu")
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        await asyncio.sleep(0.15)
        for action in ("machine.enable", "machine.disable"):
            await plant.command(action)
            await asyncio.sleep(0.15)
        fake_linuxcnc.play(plant.fake, "wait 0.3\nready\nserve")
        plant.activate("neu")
        await plant.until(lambda status: status["profile_activation"]["state"] == "ready")
        await asyncio.sleep(0.15)
        assert [event["message"] for event in plant.events] == ["Profil neu ist aktiv."]

    run(scenario)

    texts = [entry.getMessage() for entry in caplog.records]
    assert "Steuerung: startet → bereit" in texts
    assert "Steuerung: bereit → startet" in texts
    assert texts.index("Profil neu wird aktiviert.") < texts.index("Profil neu ist aktiv.")
    # Platzhalter einer startenden Steuerung sind keine Zustandswechsel der Maschine.
    assert [text for text in texts if text.startswith("Tätigkeit:")] == [
        "Tätigkeit: Not-Aus → Bereit",
        "Tätigkeit: Bereit → Maschine aus",
        "Tätigkeit: Maschine aus → Not-Aus",
    ]


def test_an_intended_end_does_not_look_like_a_failure_in_the_log(run, caplog) -> None:  # type: ignore[no-untyped-def]
    """Nach jedem Herunterfahren stand dort „ausgefallen“. Wer sucht, sucht dann am falschen Ort."""
    caplog.set_level("INFO", logger=LOGGER_NAME)

    async def scenario(plant: Plant) -> None:
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        plant.supervisor.drain_events()
        await plant.supervisor.close()
        plant.supervisor.drain_events()

    run(scenario)

    texts = [entry.getMessage() for entry in caplog.records]
    assert [text for text in texts if text.startswith("Steuerung:")][-1] == (
        "Steuerung: bereit → beendet"
    )


def test_health_answers_during_a_failing_start(run) -> None:  # type: ignore[no-untyped-def]
    """Health nennt die Ursache. Der Service bleibt da, statt sich zu beenden (B-24)."""

    async def scenario(plant: Plant) -> None:
        url = f"http://127.0.0.1:{plant.server.bound_port}/api/v1/health"
        async with ClientSession() as session:
            assert (await session.get(url)).status == 503
            await plant.until(lambda status: status["link"]["linuxcnc"] == "failed")
            response = await session.get(url)
            document = await response.json()
        assert response.status == 503
        assert document["cause"].startswith("LinuxCNC hat sich beim Start beendet")

    run(scenario, "broken")


def test_activation_runs_in_the_background_and_marks_the_profile(run) -> None:  # type: ignore[no-untyped-def]
    """Der Auftrag ist sofort beantwortet, aktiv ist das Profil erst nach dem Start."""

    async def scenario(plant: Plant) -> None:
        plant.add_profile("neu")
        assert plant.activate("neu").reason == "busy"  # die Steuerung startet noch
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        assert plant.status()["profile_activation"] is None

        assert plant.activate("neu").status == "accepted"

        assert plant.status()["profile_activation"]["state"] == "starting"
        assert plant.store.active_name() == "sim"
        assert plant.activate("neu").reason == "busy"
        status = await plant.until(
            lambda status: status["profile_activation"]["state"] != "starting"
        )
        assert status["profile_activation"] == {"name": "neu", "state": "ready", "message": None}
        assert status["link"]["linuxcnc"] == "connected"
        assert plant.store.active_name() == "neu"
        assert len([call for call in fake_linuxcnc.calls(plant.fake) if "start" in call]) == 2

    run(scenario)


def test_the_service_may_only_end_with_the_machine_off(run) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: Nachsehen und Sperren sind ein Schritt. Danach schaltet niemand mehr ein."""

    async def scenario(plant: Plant) -> None:
        assert not plant.supervisor.may_end_now()  # startet gerade
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        assert (await plant.command("machine.enable"))["status"] == "accepted"
        await plant.until(lambda status: status["activity"] == "idle")
        assert not plant.supervisor.may_end_now()
        assert (await plant.command("machine.disable"))["status"] == "accepted"
        await plant.until(lambda status: status["activity"] == "off")

        assert plant.supervisor.may_end_now()

        refused = await plant.command("machine.enable")
        assert (refused["reason"], refused["message"]) == (
            "control_failed",
            "Der Service endet gerade.",
        )
        # Aus dem Zurückspielen wurde nichts. Dann geht es weiter wie vorher.
        plant.supervisor.goes_on()
        assert (await plant.command("machine.enable"))["status"] == "accepted"

    run(scenario)


def test_nothing_is_activated_while_a_tool_table_is_being_saved(run) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: Zwei Profile derselben Maschine teilen sich die Tabelle. Die neue Steuerung begänne
    mit den alten Längen, und auf dem Bildschirm stünden die neuen."""

    async def scenario(plant: Plant) -> None:
        plant.add_profile("neu")
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        async with plant.supervisor._session.commands._replacing_tool_table:
            refused = plant.activate("neu")
            assert refused.reason == "busy" and "Werkzeugtabelle" in str(refused.message)
        assert plant.activate("neu").status == "accepted"
        await plant.until(lambda status: status["profile_activation"]["state"] != "starting")

    run(scenario)


def _somebody_reaches_in(plant: Plant) -> Commissioning:
    """Im Simulator gibt es keine Klemmen, also auch keine Seite dafür."""
    proofs = plant.supervisor._session.commands.setup.proofs
    proofs._run = _Run("switches", "AB", "tablet", None)
    return proofs


def test_nobody_changes_the_profile_under_somebodys_hands(run) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: Mit einem anderen Profil bedeuten die Ausgänge vielleicht etwas anderes, und die
    Spindel läuft an (B-435)."""

    async def scenario(plant: Plant) -> None:
        plant.add_profile("candidate")
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        proofs = _somebody_reaches_in(plant)

        refused = plant.activate("candidate")
        assert (refused.status, refused.reason) == ("rejected", "busy")
        assert "Ein Profil zu aktivieren geht erst, wenn dort „Prüfen beenden“" in str(
            refused.message
        )

        proofs.end("tablet", None)
        assert plant.activate("candidate").status == "accepted"
        await plant.settled()

    run(scenario)


def test_a_restart_remembers_who_reaches_in(run) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: Nach jedem Ausfall der Steuerung war die Sperre weg, und mit ihr beginnt die erste
    Seite (B-435)."""

    async def scenario(plant: Plant) -> None:
        await plant.until(lambda status: status["link"]["linuxcnc"] == "failed", 2.0)
        _somebody_reaches_in(plant)
        fake_linuxcnc.play(plant.fake, fake_linuxcnc.SERVE)
        assert (await plant.command("control.restart"))["status"] == "accepted"
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")

        refused = await plant.command("machine.enable")
        assert refused["reason"] == "busy"
        assert "Gerade prüft AB die Seite „Schalter“" in str(refused["message"])

    run(scenario, "ready\nwait 0.3\nfail milltask hat sich beendet.\nexit 4")


def test_a_profile_that_runs_but_is_not_kept_is_an_error(run) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: Beim nächsten Einschalten liefe die Maschine wieder mit dem alten."""

    async def scenario(plant: Plant) -> None:
        def is_full() -> None:
            raise ProfileStoreError("Es ist kein Platz mehr.", reason="internal_error")

        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        mill = load_profile(plant.store.path_for("sim"))
        result = plant.supervisor.activate_profile("neu", mill, is_full, pytest.fail)
        assert result.status == "accepted"
        await plant.until(lambda status: status["profile_activation"]["state"] == "ready")
        plant.supervisor.drain_events()
        assert plant.events[-1]["severity"] == "error"
        assert "ist aber nicht als aktiv vermerkt" in str(plant.events[-1]["message"])
        assert "kein Platz mehr." in str(plant.events[-1]["message"])

    run(scenario)


def test_an_activation_says_what_root_has_to_repair(  # type: ignore[no-untyped-def]
    run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sonst sucht der Bediener den Fehler im Profil, wo keiner ist."""

    def broken() -> tuple[str, ...]:
        raise SimulatorRuntimeError("/etc/xoriancnc/custom.hal muss root gehören.")

    monkeypatch.setattr("core.simulator.read_custom_hal", broken)
    mesa = mesa_profiles.load(tmp_path)

    async def scenario(plant: Plant) -> None:
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        result = plant.supervisor.activate_profile("karte", mesa, pytest.fail, pytest.fail)
        assert (result.status, result.reason) == ("rejected", "internal_error")
        assert "custom.hal muss root gehören." in str(result.message)
        assert plant.status()["link"]["linuxcnc"] == "connected"

    run(scenario)


def test_a_hanging_disk_does_not_keep_the_machine_running(run) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: Acht Anfragen, die auf die Platte warten, belegten alle Threads. Nach dem Ende des
    Service fuhr eine Achse noch 14 s und 93 mm weiter."""

    async def scenario(plant: Plant) -> None:
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        disk = threading.Event()
        waiting = [asyncio.create_task(asyncio.to_thread(disk.wait)) for _ in range(64)]
        await asyncio.sleep(0.05)
        try:
            await asyncio.wait_for(plant.supervisor.close(), 5.0)
            assert plant.supervisor._control_state != "connected"
        finally:
            disk.set()
            await asyncio.gather(*waiting)

    run(scenario)


def test_nothing_starts_as_long_as_nobody_can_tell_what_counts(  # type: ignore[no-untyped-def]
    run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Er hatte die Datei berichtigt, und sein Stick brauchte etwas länger. Nach einer
    Sekunde startete die Steuerung mit den alten Werten (B-274)."""
    monkeypatch.setattr("xoriand.app._LOOKS_AGAIN_FOR_SECONDS", 0.3)

    async def scenario(plant: Plant) -> None:
        def failed(status: dict) -> bool:
            return status["link"]["linuxcnc"] == "failed"

        await plant.until(failed)
        fake_linuxcnc.play(plant.fake, fake_linuxcnc.SERVE)
        disk = threading.Event()
        plant.supervisor._is_settled = disk.wait
        waiting = [asyncio.create_task(asyncio.to_thread(disk.wait)) for _ in range(64)]
        await asyncio.sleep(0.05)
        try:
            for _ in range(2):
                assert (await plant.command("control.restart"))["status"] == "accepted"
                await asyncio.wait_for(plant.settled(), 5.0)
                cause = (await plant.until(failed))["link"]["linuxcnc_failure"]["cause"]
                assert "Ob das Profil noch gelten soll, ließ sich nicht feststellen" in cause
                plant.supervisor._look_again = lambda: disk.wait() and pytest.fail("zu spät")
        finally:
            disk.set()
            await asyncio.gather(*waiting)
        # Antwortet sie wieder, genügt ein Druck auf dieselbe Taste.
        plant.supervisor._look_again = lambda: load_profile(plant.store.path_for("sim"))
        assert (await plant.command("control.restart"))["status"] == "accepted"
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")

    run(scenario, "ready\nwait 0.3\nfail milltask hat sich beendet.\nexit 4")


def test_a_restart_checks_the_same_as_a_start_of_the_service(run) -> None:  # type: ignore[no-untyped-def]
    """Ist die Ablage beschädigt, sagt sie es, und jemand kann ein Profil aktivieren."""

    async def scenario(plant: Plant) -> None:
        def failed(status: dict) -> bool:
            return status["link"]["linuxcnc"] == "failed"

        await plant.until(failed)
        fake_linuxcnc.play(plant.fake, fake_linuxcnc.SERVE)
        (plant.store.root / ".profiles.json").write_text("{", encoding="utf-8")
        plant.supervisor._is_settled = lambda: not plant.store.what_is_undecided(Path("x"))
        plant.supervisor._look_again = lambda: _active_profile(plant.store, Path("x"))
        assert (await plant.command("control.restart"))["status"] == "accepted"
        await plant.settled()
        cause = (await plant.until(failed))["link"]["linuxcnc_failure"]["cause"]
        assert "Welches Profil gilt, steht in" in cause and "nicht zu lesen" in cause
        assert plant.activate("sim").status == "accepted"
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")

    run(scenario, "broken")


def test_a_hanging_disk_does_not_hide_that_an_activation_has_failed(run) -> None:  # type: ignore[no-untyped-def]
    """Auch dann geht es mit dem vorherigen Profil weiter."""

    async def scenario(plant: Plant) -> None:
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        disk = threading.Event()
        fake_linuxcnc.play(plant.fake, "fail Pin fehlt.\nexit 3")
        mill = load_profile(plant.store.path_for("sim"))
        try:
            plant.supervisor.activate_profile("neu", mill, pytest.fail, disk.wait)
            await plant.until(lambda status: status["profile_activation"]["state"] == "failed")
            await plant.settled()
        finally:
            disk.set()

    run(scenario)


def test_an_activation_holds_nobody_up(run) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: LinuxCNC beenden und starten dauert Sekunden. So lange stand der Service (B-55)."""

    async def scenario(plant: Plant) -> None:
        plant.add_profile("neu")
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        async with counted_turns() as turns:

            def slowly(work: Callable[[SimulatorRuntime], None]) -> Callable[..., None]:
                return lambda runtime: (turns.wait_for_some(), work(runtime))[1]

            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(SimulatorRuntime, "stop", slowly(SimulatorRuntime.stop))
                patch.setattr(SimulatorRuntime, "start", slowly(SimulatorRuntime.start))
                assert plant.activate("neu").status == "accepted"
                await plant.until(lambda status: status["profile_activation"]["state"] == "ready")
        assert turns.went_on == [True, True]

    run(scenario)


@pytest.mark.parametrize("recovers", [True, False])
def test_a_failed_activation_reports_what_is_running_now(run, recovers: bool) -> None:  # type: ignore[no-untyped-def]
    """Beide Fälle bekommen einen zutreffenden Text, Health antwortet durchgehend (B-55)."""

    async def scenario(plant: Plant) -> None:
        plant.add_profile("neu")
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        # Der erste neue Lauf scheitert, der Rückfall je nach Testfall auch.
        fake_linuxcnc.play(plant.fake, "wait 0.2\nfail Pin fehlt.\nexit 3")
        assert plant.activate("neu").status == "accepted"
        url = f"http://127.0.0.1:{plant.server.bound_port}/api/v1/health"
        async with ClientSession() as session:
            while len(_starts(plant)) < 2:
                assert (await asyncio.wait_for(session.get(url), 5.0)).status in {200, 503}
                await asyncio.sleep(0.02)
        if recovers:
            fake_linuxcnc.play(plant.fake, fake_linuxcnc.SERVE)

        status = await plant.until(
            lambda status: status["profile_activation"]["state"] != "starting"
        )

        assert status["profile_activation"] == {
            "name": "neu",
            "state": "rolled_back" if recovers else "failed",
            "message": "Pin fehlt.",
        }
        assert status["link"]["linuxcnc"] == ("connected" if recovers else "failed")
        assert plant.store.active_name() == "sim"
        assert len(_starts(plant)) == 3
        # Jeder Ausfall steht auch in der Meldungsliste, obwohl es die Sitzung nicht mehr gibt.
        assert plant.event_names.count("control_failed") == (1 if recovers else 2)
        # SAFETY: Hat er die Ansicht schon verlassen, erfährt er nur hier, womit die Maschine läuft.
        (told,) = [event for event in plant.events if "Profil neu startet nicht" in str(event)]
        assert (told["name"], told["severity"]) == ("message", "error")
        assert "Pin fehlt." in str(told["message"])
        assert ("das vorherige läuft wieder" in str(told["message"])) is recovers

    run(scenario)


def test_after_an_obstacle_a_restart_activates_the_corrected_profile(run) -> None:  # type: ignore[no-untyped-def]
    """Davor war auch die Aktivierung des Entwurfs gescheitert. Danach stand da, das vorherige
    Profil laufe wieder, und gelaufen ist das berichtigte."""

    async def scenario(plant: Plant) -> None:
        plant.add_profile("neu")
        mill, session = load_profile(plant.store.path_for("sim")), plant.supervisor._session
        await plant.until(lambda status: status["link"]["linuxcnc"] == "failed")
        session.profile = replace(mill, obstacle="Es ist noch kein Profil aktiviert.")
        plant.supervisor._set_activation("neu", "failed", "Pin fehlt.")
        plant.supervisor._look_again = lambda: replace(mill, runtime_name="berichtigt")

        fake_linuxcnc.play(plant.fake, fake_linuxcnc.SERVE)
        assert (await plant.command("control.restart"))["status"] == "accepted"
        status = await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        assert status["profile_activation"] == {
            "name": "berichtigt",
            "state": "ready",
            "message": None,
        }
        plant.supervisor.drain_events()
        assert plant.events[-1]["message"] == "Profil berichtigt ist aktiv."

    run(scenario, "broken")


@pytest.mark.parametrize("is_settled", [True, False])
def test_a_restart_waits_until_it_is_settled_what_is_in_force(run, is_settled: bool) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: Er hat die Datei gerade berichtigt, denn die Karte antwortet nicht. „Steuerung neu
    starten“ nahm wieder die alten Werte (B-31). Steht fest, was gilt, bleibt es dabei, was auch
    immer die Ablage inzwischen nennt: Das andere hat niemand bestätigt."""

    async def scenario(plant: Plant) -> None:
        def failed(status: dict) -> bool:
            return status["link"]["linuxcnc"] == "failed"

        await plant.until(failed)
        before = plant.supervisor._session.profile
        question = replace(before, obstacle="Die Profildatei ist geändert.")
        plant.supervisor._look_again = lambda: question
        plant.supervisor._is_settled = lambda: is_settled
        fake_linuxcnc.play(plant.fake, fake_linuxcnc.SERVE)
        assert (await plant.command("control.restart"))["status"] == "accepted"
        if is_settled:
            await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
            assert plant.supervisor._session.profile == before
        else:
            cause = (await plant.until(failed))["link"]["linuxcnc_failure"]["cause"]
            assert cause == "Die Profildatei ist geändert."

    run(scenario, "broken")


def test_the_store_hears_only_of_an_activation_that_failed(run) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: Endet der Service mitten darin, muss der Vermerk stehen bleiben (B-266)."""

    async def scenario(plant: Plant) -> None:
        def begun() -> object:
            return plant.store._read_state()["activating"]

        def outcome(status: dict) -> bool:
            return status["profile_activation"]["state"] != "starting"

        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        for name in ("scheitert", "neu", "unterbrochen"):
            plant.add_profile(name)
        fake_linuxcnc.play(plant.fake, "wait 0.2\nfail Pin fehlt.\nexit 3")
        assert plant.activate("scheitert").status == "accepted"
        assert begun() == "scheitert"
        await plant.until(outcome)
        await plant.settled()
        assert (begun(), plant.store.active_name()) == (None, "sim")

        fake_linuxcnc.play(plant.fake, fake_linuxcnc.SERVE)
        assert (await plant.command("control.restart"))["status"] == "accepted"
        await plant.settled()
        assert plant.activate("neu").status == "accepted"
        await plant.until(outcome)
        await plant.settled()
        assert (begun(), plant.store.active_name()) == (None, "neu")

        fake_linuxcnc.play(plant.fake, "wait 30\nexit 0")
        assert plant.activate("unterbrochen").status == "accepted"
        await asyncio.sleep(0.1)
        await plant.supervisor.close()
        assert (begun(), plant.store.active_name()) == ("unterbrochen", "neu")

    run(scenario)


def test_a_failed_activation_leaves_everything_as_it_was(run) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: Mit anderen Achsen gälte die Bezugshöhe nicht mehr. Läuft die Steuerung aber nie
    damit, sondern wieder mit dem vorigen Profil, war sie trotzdem weg (B-299)."""

    async def scenario(plant: Plant) -> None:
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")

        def machine() -> ParameterFile:
            return plant.supervisor._session.runtime._parameters

        def on_the_disk() -> Notes:
            return ParameterFile(machine()._stored).stored_notes()

        reference = LengthReference(-60.0, 0, "2026-12-30T10:00:00.000Z")
        machine().notes.change(length_reference=reference)
        # Läuft die Steuerung, kommt alles laufend auf die Platte.
        await plant.until(lambda _: on_the_disk().length_reference == reference)
        before = on_the_disk()

        other_axes = replace(load_profile(plant.store.path_for("sim")), runtime_name="neu")
        x = replace(other_axes.axes["x"], homing=ManualHoming(12.0))
        candidate = replace(other_axes, axes={**other_axes.axes, "x": x})
        assert measured_with(candidate) != before.measured_with
        fake_linuxcnc.play(plant.fake, "wait 0.2\nfail Pin fehlt.\nexit 3")
        done = plant.supervisor.activate_profile("neu", candidate, lambda: None, lambda: None)
        assert done.status == "accepted"
        while len(_starts(plant)) < 2:
            await asyncio.sleep(0.02)
        fake_linuxcnc.play(plant.fake, fake_linuxcnc.SERVE)
        await plant.until(lambda s: s["profile_activation"]["state"] == "rolled_back")
        assert machine().notes.now == on_the_disk() == before

    run(scenario)


def test_after_a_restart_the_failed_activation_no_longer_claims_that_nothing_runs(run) -> None:  # type: ignore[no-untyped-def]
    """„Keine Steuerung ist aktiv" stünde sonst neben einer eingeschalteten Maschine."""

    async def scenario(plant: Plant) -> None:
        plant.add_profile("neu")
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        fake_linuxcnc.play(plant.fake, "fail Pin fehlt.\nexit 3")
        plant.activate("neu")
        await plant.until(lambda status: status["profile_activation"]["state"] == "failed")
        await plant.until(lambda status: status["link"]["linuxcnc"] == "failed")

        fake_linuxcnc.play(plant.fake, fake_linuxcnc.SERVE)
        assert (await plant.command("control.restart"))["status"] == "accepted"
        status = await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")

        assert status["profile_activation"] == {
            "name": "neu",
            "state": "rolled_back",
            "message": "Pin fehlt.",
        }

    run(scenario)


def test_nobody_keeps_the_tool_table_of_the_previous_machine(run) -> None:  # type: ignore[no-untyped-def]
    """Ein zweites Gerät schriebe sonst die Werkzeuge der alten in die neue."""

    async def scenario(plant: Plant) -> None:
        plant.add_profile("neu")
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        # Beide Tabellen sind die erste ihrer Maschine. Ihre Nummer allein verriete nichts.
        plant.supervisor._session.commands._required_tool_table_store().replace([_TOOL])
        other = load_profile(plant.store.path_for("neu"))
        ToolTableStore(folder_of(other.identity, plant.runtime)).replace([{**_TOOL, "tool": 2}])
        before = plant.status()

        fake_linuxcnc.play(plant.fake, "wait 0.2\nready\nserve")
        plant.activate("neu")
        await plant.until(
            lambda status: status["tool_table_checksum"] != before["tool_table_checksum"], 0.15
        )
        assert plant.supervisor.activating == "neu"

        await plant.until(lambda status: status["profile_activation"]["state"] == "ready")
        assert plant.supervisor.activating is None

    run(scenario)


def test_a_renamed_machine_keeps_her_tools(run) -> None:  # type: ignore[no-untyped-def]
    """# SAFETY: Und wer zum alten Profil zurückkehrt, findet sie auch, samt jeder Änderung."""

    async def scenario(plant: Plant) -> None:
        def tools() -> list[int]:
            store = plant.supervisor._session.commands._required_tool_table_store()
            return [tool["tool"] for tool in store.snapshot().as_document()["tools"]]  # type: ignore[index, union-attr]

        async def activate(name: str, **answer: bool) -> None:
            text = plant.store.read(name)
            confirmed = [one.id for one in plant.manager.validate(name).warnings]
            assert plant.manager.activate(name, text, confirmed, **answer).status == "accepted"
            await plant.until(
                lambda status: (
                    status["profile_activation"]
                    == {"name": name, "state": "ready", "message": None}
                )
            )

        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        plant.supervisor._session.commands._required_tool_table_store().replace([_TOOL])
        plant.add_profile("neu")
        plant.add_profile("andere")

        await activate("neu", is_the_same_machine=True)
        assert tools() == [_TOOL["tool"]]
        second = {**_TOOL, "tool": 2}
        plant.supervisor._session.commands._required_tool_table_store().replace([second])
        await activate("sim")
        assert tools() == [2]
        # Ohne diese Antwort ist es eine andere, und dort steckt noch nichts.
        await activate("andere")
        assert tools() == []

    run(scenario)


def test_messages_arrive_even_while_the_status_is_unreadable(run, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Gerade dann muss der Bediener erfahren, dass die Freigabekette abgeschaltet hat."""

    async def scenario(plant: Plant) -> None:
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")

        def unreadable(*_: object) -> None:
            raise ValueError("G59.1 kennt der Status nicht")

        monkeypatch.setattr(plant.supervisor, "snapshot", unreadable)
        monkeypatch.setattr(SimulatorRuntime, "read_state", unreadable)
        monkeypatch.setattr(SimulatorRuntime, "tool_change", property(unreadable))
        waiting = [process_event("release_lost", "Die Freigabekette hat abgeschaltet.")]
        monkeypatch.setattr(
            SimulatorRuntime, "drain_events", lambda _self: [waiting.pop()] if waiting else []
        )

        plant.supervisor.drain_events()
        assert [event["message"] for event in plant.events] == [
            "Die Freigabekette hat abgeschaltet."
        ]

    run(scenario)


def test_what_a_session_says_while_it_ends_is_never_lost(run, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Nach dem Profilwechsel fragt niemand die alte Sitzung noch einmal."""
    last_words: dict[SimulatorRuntime, dict[str, object]] = {}
    stop, drain = SimulatorRuntime.stop, SimulatorRuntime.drain_events

    def stop_and_speak(runtime: SimulatorRuntime) -> None:
        stop(runtime)
        last_words[runtime] = process_event("linuxcnc_message", "das Letzte")

    def with_last_words(runtime: SimulatorRuntime) -> list[dict[str, object]]:
        said = last_words.pop(runtime, None)
        return [*drain(runtime), *([] if said is None else [said])]

    monkeypatch.setattr(SimulatorRuntime, "stop", stop_and_speak)
    monkeypatch.setattr(SimulatorRuntime, "drain_events", with_last_words)

    async def scenario(plant: Plant) -> None:
        plant.add_profile("neu")
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        assert plant.activate("neu").status == "accepted"
        await plant.until(lambda status: status["profile_activation"]["state"] == "ready")
        plant.supervisor.drain_events()
        assert "das Letzte" in str(plant.events)

    run(scenario)


def test_a_switched_on_machine_never_loses_its_control(
    run,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """# SAFETY: Ein Profilwechsel beendete sonst eine Maschine, die vielleicht gerade fährt."""

    async def scenario(plant: Plant) -> None:
        plant.add_profile("neu")
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        await plant.command("machine.enable")

        text = plant.store.read("neu")
        with monkeypatch.context() as patch:
            # Klemmt die Platte, kam ein „Stopp“ sonst erst nach bis zu 8 s an (B-273).
            for step in ("_names", "_path_for", "_read_state", "_atomic_write"):
                patch.setattr(
                    ProfileStore, step, lambda *_, **__: pytest.fail("Die Platte klemmt.")
                )
            assert plant.manager.activate("neu", text).reason == "wrong_mode"
        await plant.command("machine.disable")
        with monkeypatch.context() as patch:
            # Hängt die Überwachung, sagt „aus" nichts mehr. Inzwischen fährt sie vielleicht.
            long_ago = time.monotonic() - 2.1
            patch.setattr(RuntimeSupervisor, "measured_at", property(lambda _self: long_ago))
            assert "lässt sich gerade nicht lesen" in str(plant.activate("neu").message)
        assert plant.activate("neu").status == "accepted"

    run(scenario)


@pytest.mark.parametrize("place", ["control", "session"])
def test_an_unexpected_error_never_leaves_the_control_starting(
    run, monkeypatch, place: str
) -> None:  # type: ignore[no-untyped-def]
    """Auch ein Fehler, mit dem niemand rechnet, endet in einem ehrlichen Zustand."""

    class LinuxCncError(Exception):
        """Entspricht ``linuxcnc.error``, einem eigenen Fehlertyp des Moduls."""

    async def scenario(plant: Plant) -> None:
        plant.add_profile("neu")
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")

        def fail(*_: object) -> None:
            raise LinuxCncError("emcStatusBuffer invalid")

        if place == "control":
            monkeypatch.setattr("core.simulator.Control", fail)
        else:
            fake_linuxcnc.play(plant.fake, "wait 0.1\nfail Pin fehlt.\nexit 3")
        assert plant.activate("neu").status == "accepted"
        if place == "session":
            monkeypatch.setattr(plant.supervisor, "_new_session", fail)

        status = await plant.until(
            lambda status: status["profile_activation"]["state"] != "starting"
        )
        assert status["profile_activation"]["state"] == "failed"
        assert status["link"]["linuxcnc"] == "failed"

    run(scenario)


def test_the_service_can_end_in_the_middle_of_a_transition(run) -> None:  # type: ignore[no-untyped-def]
    """Beim Beenden läuft nichts weiter und nichts Neues an."""

    async def scenario(plant: Plant) -> None:
        plant.add_profile("neu")
        await plant.until(lambda status: status["link"]["linuxcnc"] == "connected")
        fake_linuxcnc.play(plant.fake, "wait 0.2\nready\nserve")
        plant.activate("neu")
        while len(_starts(plant)) < 2:
            await asyncio.sleep(0.01)

        await plant.supervisor.close()

        assert len(_starts(plant)) == 2
        assert plant.status()["link"]["linuxcnc"] == "failed"

    run(scenario)


def _starts(plant: Plant) -> list[str]:
    return [call for call in fake_linuxcnc.calls(plant.fake) if call.startswith("start ")]
