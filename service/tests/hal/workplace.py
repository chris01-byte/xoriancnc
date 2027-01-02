"""Bedienplatz am echten LinuxCNC: der Kommandodienst, so benutzt wie von der Oberfläche."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable, Coroutine
from typing import Any, TypeVar

from api.schemas import ApiSchemaValidator
from core.commands import MachineCommandService
from core.preview.service import PreviewService
from core.program_store import ProgramStore
from core.state_machine import RunMode
from core.work_place import WorkPlaces
from core.zero_points import Known
from tests.fakes import let_him_know, validate_snapshot
from tests.hal.rig import Rig
from tests.overwriting import replace_program

_VALIDATOR = ApiSchemaValidator()
_T = TypeVar("_T")
_TURNS_THE_SPINDLE_ON = re.compile(r"M0*[34](?!\d)")


class Workplace:
    """Lädt, prüft, startet und verfolgt Programme. Jede Antwort muss zum Vertrag passen.

    Die Spindel hat hier einen eigenen Schalter. Schaltet ein Programm sie nie ein, tut es der
    Bediener, und die Frage danach beantwortet er selbst (``spindle_off``). Sonst fragte es bei fast
    jedem Test hier.
    """

    def __init__(self, rig: Rig) -> None:
        self.rig = rig
        self.store = ProgramStore(rig.directory / "programs")
        self.previews = PreviewService()
        self.service = MachineCommandService(
            rig.runtime, rig.profile, self.store, self.previews, rig.tool_table
        )
        self._loop = asyncio.new_event_loop()
        self._commands = 0
        self._switches_by_hand = False
        self._answered: set[str] = set()
        """Bei diesen Prüfungen hat er die Frage nach der Spindel schon beantwortet."""
        notes = rig.runtime.notes
        if notes.now.places == WorkPlaces():
            notes.change(places=WorkPlaces(is_complete=True))  # Hier liegt noch kein Teil.

    def __enter__(self) -> Workplace:
        return self

    def __exit__(self, *_: object) -> None:
        self.run(self.previews.close())
        self._loop.close()

    def run(self, coroutine: Coroutine[Any, Any, _T]) -> _T:
        """Führe etwas im Eventloop des Service aus."""
        return self._loop.run_until_complete(coroutine)

    async def execute(self, action: str, **params: object) -> dict[str, Any]:
        """Schicke ein Kommando ab und liefere die Antwort.

        Wie die Oberfläche nennt er beim Nullen das System, das gerade gilt, und beim Speichern der
        Werkzeugtabelle den Stand, den er vor sich hat.
        """
        if action == "wcs.zero_axis":
            params = {"wcs": self.rig.machine["active_wcs"], **params}
        elif action == "tool.table.update":
            params = {"based_on": self.service.snapshot()["tool_table_checksum"], **params}
        self._commands += 1
        command = {
            "v": 1,
            "type": "command",
            "id": f"c{self._commands}",
            "action": action,
            "params": params,
        }
        _VALIDATOR.validate_command_request(command)
        response = await self.service.execute(command, "test")
        _VALIDATOR.validate_command_response(response)
        return response

    def request(self, action: str, **params: object) -> dict[str, Any]:
        """Schicke ein Kommando ab und warte auf die Antwort."""
        return self.run(self.execute(action, **params))

    def accept(self, action: str, **params: object) -> dict[str, Any]:
        """Schicke ein Kommando ab, das angenommen werden muss."""
        response = self.request(action, **params)
        assert response["status"] == "accepted", f"{action}: {response}"
        return response

    def tidy_up(self) -> None:
        """Stelle die Ausgangslage her, auch für das zuletzt benutzte Nullpunktsystem."""
        self.rig.tidy_up()
        self.accept("wcs.set_active", wcs="g54")
        self.forget()
        self.rig.runtime.drain_events()

    def forget(self) -> None:
        """Tu so, als kenne der Bediener alles, was gerade gilt, und habe nichts von Hand gewählt.

        Was der Prüfstand selbst stellt, geht an der Bedienung vorbei.
        """
        runtime = self.rig.runtime
        let_him_know(runtime.zero_points, Known(runtime.basis().zero))
        runtime.notes.change(places=WorkPlaces(is_complete=True))

    def type(self, line: str) -> None:
        """Gib als Bediener eine MDI-Zeile ein und warte, bis sie ausgeführt ist."""
        self.accept("mdi.execute", line=line)
        self.rig.until("idle", 20.0)

    def load(self, text: str, name: str = "part.ngc") -> None:
        """Speichere und lade ein Programm."""
        replace_program(self.store, name, text)
        self.accept("program.load", name=name)
        self._switches_by_hand = _TURNS_THE_SPINDLE_ON.search(text) is None

    def check(self, mode: RunMode = "normal") -> dict[str, Any]:
        """Prüfe das geladene Programm und liefere das Ergebnis."""
        check = self.accept("program.check", mode=mode)["data"]
        _VALIDATOR.validate_program_check(check)
        assert isinstance(check, dict)
        if self._switches_by_hand and "spindle_off" in codes(check):
            check["findings"] = [one for one in check["findings"] if one["code"] != "spindle_off"]
            self._answered.add(check["check_id"])
        return check

    def start(self, check: dict[str, Any], *confirmed: str) -> dict[str, Any]:
        """Starte mit dieser Prüfung. Die Antwort kann auch eine Ablehnung sein.

        Wie die Oberfläche nennt es jede Frage nur einmal, auch wenn sie mehrere Werkzeuge trifft.
        """
        answered = check["check_id"] in self._answered
        return self.request(
            "program.start",
            check_id=check["check_id"],
            mode=check["mode"],
            confirmed=sorted({*confirmed, *({"spindle_off"} if answered else ())}),
        )

    def run_to_the_end(
        self, text: str, *confirmed: str, seconds: float = 30.0, mode: RunMode = "normal"
    ) -> str:
        """Lade, prüfe und starte ein Programm. Zurück kommt, wie es ausging."""
        self.load(text)
        self.rig.runtime.drain_events()
        response = self.start(self.check(mode), *confirmed)
        assert response["status"] == "accepted", response
        return self.finish(seconds)

    def finish(self, seconds: float = 30.0) -> str:
        """Warte auf das Programmende und nenne seinen Ausgang."""
        self.watch(lambda _program: self.rig.activity == "idle", seconds)
        return str(self.program["state"])

    def watch(
        self, until: Callable[[dict[str, Any]], bool], seconds: float = 30.0
    ) -> list[tuple[float, dict[str, Any]]]:
        """Verfolge den Programmteil des Status, bis ``until`` zutrifft. Zeiten zählen ab jetzt."""
        begin = time.monotonic()
        seen: list[tuple[float, dict[str, Any]]] = []
        while True:
            program = self.program
            seen.append((time.monotonic() - begin, program))
            if until(program):
                return seen
            assert seen[-1][0] < seconds, f"nach {seconds:g} s: {program}"
            self.run(asyncio.sleep(0.05))

    @property
    def program(self) -> dict[str, Any]:
        """Der Programmteil des Status, so wie ihn die Oberfläche sieht."""
        self.service.drain_events()
        snapshot = self.service.snapshot()
        validate_snapshot(snapshot)
        program = snapshot["program"]
        assert isinstance(program, dict)
        return program


def codes(check: dict[str, Any]) -> list[str]:
    """Nenne die Befunde einer Prüfung."""
    return [finding["code"] for finding in check["findings"]]
