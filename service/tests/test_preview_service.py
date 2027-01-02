"""Der Vorschauprozess von außen: Was auch geschieht, der Service bleibt bedienbar (B-38, P11)."""

from __future__ import annotations

import asyncio
import gc
import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, get_args

import pytest

from api.schemas import ApiSchemaValidator
from core.preview import service as service_module
from core.preview import worker
from core.preview.job import PreviewError, PreviewJob
from core.preview.service import PreviewOutdatedError, PreviewService, Purpose
from core.route import Route
from tests import preview_double

DOUBLE = str(Path(preview_double.__file__).resolve())
"""Ein echter Prozess mit echten Grenzen, nur ohne LinuxCNC darin."""


@pytest.fixture(autouse=True)
def _double_finds_its_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    """Der Prozess bekommt sonst nur die Umgebung, die er im Betrieb hat."""
    original = service_module._environment
    root = Path(__file__).resolve().parents[1]

    def with_tests(directory: Path, *, has_ini: bool) -> dict[str, str]:
        environment = original(directory, has_ini=has_ini)
        environment["PYTHONPATH"] += f"{os.pathsep}{root}"
        return environment

    monkeypatch.setattr(service_module, "_environment", with_tests)


@asynccontextmanager
async def _service(**options: Any) -> AsyncIterator[PreviewService]:
    service = PreviewService(worker=(DOUBLE,), **options)
    try:
        yield service
    finally:
        await service.close()


def _job(text: str, **options: Any) -> PreviewJob:
    return PreviewJob("part.ngc", text.encode(), **options)


async def _error(rendering: Awaitable[object]) -> PreviewError:
    with pytest.raises(PreviewError) as error:
        await rendering
    return error.value


def _run(scenario: Callable[[], Awaitable[None]]) -> None:
    asyncio.run(scenario())  # type: ignore[arg-type]


def test_a_preview_arrives_as_a_valid_document() -> None:
    async def scenario() -> None:
        async with _service() as service:
            preview = await service.render(_job("G0 X10\nG1 X20 F600\nM2\n"), "library")

            document = json.loads(preview.document.read_text(encoding="utf-8"))
            ApiSchemaValidator().validate_preview(document)
            assert document["program"] == "part.ngc"
            head = json.loads(preview.head.read_text(encoding="utf-8"))
            ApiSchemaValidator().validate_preview(head)
            assert head == {**document, "paths": []}
            assert len(Route.load(preview.route)) == len(document["paths"]) == 2
            assert preview.summary.extents[0].max_mm == pytest.approx(20.0)

    _run(scenario)


@pytest.mark.parametrize(
    ("text", "reason", "message", "line"),
    [
        ("G0 X1\nG999\nM2\n", "program_invalid", "Unknown g code", 2),
        ("CRASH\n", "internal_error", "abgestürzt (Signal 11)", None),
        ("EXIT\n", "internal_error", "abgestürzt (Exit-Code 1)", None),
        ("EAT\n", "preview_limit", "zu viel Speicher", None),
        ("HANG\n", "internal_error", "antwortet nicht", None),
        ("G0 X1\no<$(id)> call\n", "program_invalid", "gesperrt", 2),
    ],
)
def test_whatever_happens_in_there_ends_with_a_message(
    text: str, reason: str, message: str, line: int | None
) -> None:
    """Danach funktioniert die nächste Vorschau."""

    async def scenario() -> None:
        # Auf einem ausgelasteten Rechner braucht ein Prozess allein zum Anlaufen Sekunden.
        async with _service(patience_seconds=5.0 if text == "HANG\n" else 25.0) as service:
            error = await _error(service.render(_job(text), "library"))
            assert (error.reason, error.line) == (reason, line)
            assert message in str(error)

            await service.render(_job("G0 X10\nM2\n"), "library")

    _run(scenario)


def test_dangerous_code_never_reaches_an_interpreter(monkeypatch: pytest.MonkeyPatch) -> None:
    """# SAFETY: Schon die Vorschau führte den Befehl aus (B-73)."""
    started: list[object] = []

    async def start(*arguments: object, **_: object) -> None:
        started.append(arguments)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)

    async def scenario() -> None:
        async with _service() as service:
            await _error(service.render(_job("o<$(reboot)> call\nM2\n"), "library"))

    _run(scenario)
    assert started == []


def test_the_service_answers_while_previews_run() -> None:
    """Früher stand er bis zu 9,8 s, und mit ihm jeder Stopp (B-11)."""

    async def scenario() -> None:
        async with _service(patience_seconds=2.0) as service:
            tasks = [
                asyncio.create_task(service.render(_job(f"G0 X{x}\nHANG\n"), purpose))
                for x, purpose in enumerate(get_args(Purpose))
            ]
            longest = 0.0
            while not all(task.done() for task in tasks):
                begin = time.monotonic()
                await asyncio.sleep(0.01)
                longest = max(longest, time.monotonic() - begin)
            # Wartete er selbst auf eine Vorschau, die hängt, wären es zwei Sekunden.
            assert longest < 1.5
            await asyncio.gather(*tasks, return_exceptions=True)

    _run(scenario)


def test_equal_jobs_are_only_calculated_once() -> None:
    async def scenario() -> None:
        async with _service() as service:
            starts = _count_processes(service)
            job = _job("G0 X10\nM2\n")
            first, second = await asyncio.gather(
                service.render(job, "library"), service.render(job, "library")
            )
            assert first is second is await service.render(_job("G0 X10\nM2\n"), "library")
            await service.render(_job("G0 X10\nM2\n", parameters=b"5221 1\n"), "library")
            assert len(starts) == 2

            # Auch ein Fehlschlag kostet nur einmal Zeit.
            bad = _job("G999\n")
            assert str(await _error(service.render(bad, "library"))) == str(
                await _error(service.render(bad, "library"))
            )
            assert len(starts) == 3

    _run(scenario)


def test_old_previews_leave_no_files(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_module, "_TIME_TO_READ_SECONDS", 0.0)

    async def scenario() -> None:
        async with _service() as service:
            first = await service.render(_job("G0 X0.5\nM2\n"), "library")
            for x in range(1, 8):
                await service.render(_job(f"G0 X{x}\nM2\n"), "library")
            directory = first.document.parent.parent
            await _until(lambda: not first.document.exists())
            await _until(lambda: len(list(directory.iterdir())) <= 7)
        assert not directory.exists()

    _run(scenario)


def test_the_wanted_preview_is_never_the_forgotten_one() -> None:
    """Rechnen gerade viele andere, wäre die einzige fertige sonst die erste, die geht."""

    async def scenario() -> None:
        async with _service(patience_seconds=10.0) as service:
            wanted = _job("G0 X10\nM2\n")
            await service.render(wanted, "library")
            others = [
                asyncio.create_task(service.render(_job(f"G0 X{x}\nHANG\n"), "library"))
                for x in range(8)
            ]
            await asyncio.sleep(0)
            assert (await service.render(wanted, "library")).document.exists()
            for task in others:
                task.cancel()

    _run(scenario)


def test_browsing_never_holds_up_the_operator() -> None:
    """Ein Beobachter im LAN darf Vorschauen fremder Programme abrufen, auch viele und lange."""

    async def scenario() -> None:
        async with _service(patience_seconds=8.0) as service:
            browsing = [
                asyncio.create_task(service.render(_job(f"G0 X{x}\nHANG\n"), "library"))
                for x in range(4)
            ]
            await asyncio.sleep(0.1)
            await service.render(_job("G0 X10\nM2\n"), "check")
            assert not any(task.done() for task in browsing), "Die Prüfung wartete auf sie."
            for task in browsing:
                task.cancel()

    _run(scenario)


def test_a_start_check_never_waits_behind_the_library() -> None:
    """Dasselbe Programm stand dort schon in der Schlange. Die Prüfung wartete mit, bis das davor
    nach 25 s aufgab."""

    async def scenario() -> None:
        async with _service(patience_seconds=8.0) as service:
            endless = asyncio.create_task(service.render(_job("G0 X5\nHANG\n"), "library"))
            await _until(lambda: len(_children()) == 1)
            job = _job("G0 X10\nM2\n")
            browsing = asyncio.create_task(service.render(job, "library"))
            await asyncio.sleep(0.05)

            checked = await service.render(job, "check")
            assert not endless.done(), "Die Prüfung wartete darauf."

            assert await browsing is checked
            await _cancel(endless)
            # Beide Plätze sind wieder frei.
            for purpose in ("library", "check"):
                await service.render(_job(f"G0 X1\nM2\n({purpose})\n"), purpose)

    _run(scenario)


def test_a_start_check_does_not_wait_for_a_shared_display() -> None:
    """Anzeige und Prüfung verlangten dasselbe. Dann kam ein Jog, und die nächste Prüfung wartete,
    bis die Anzeige zu Ende gerechnet hatte."""

    async def scenario() -> None:
        for _ in range(6):  # Welcher Platz frei blieb, war Zufall.
            async with _service(patience_seconds=30.0) as service:
                shared = _job("G0 X5\nHANG\n")
                waiting = [
                    asyncio.create_task(service.render(shared, purpose))
                    for purpose in ("display", "check")
                ]
                await _until(lambda: len(_children()) == 1)

                await service.render(_job("G0 X10\nM2\n"), "check")
                assert not any(task.done() for task in waiting), "Die Prüfung wartete darauf."
                await _cancel(*waiting)

    _run(scenario)


def test_an_overloaded_computer_gets_another_chance() -> None:
    """Der Zeitablauf galt sonst weiter, auch nach neuem Laden, bis sich die Startlage änderte."""

    async def scenario() -> None:
        async with _service(patience_seconds=0.3) as service:
            starts = _count_processes(service)
            for _ in range(2):
                await _error(service.render(_job("HANG\n"), "check"))
            assert len(starts) == 2

    _run(scenario)


def test_an_outdated_preview_ends_at_once() -> None:
    """Nach vier geänderten Nullpunkten wartete die Prüfung sonst 44 s auf ein Endlosprogramm."""

    async def scenario() -> None:
        async with _service(patience_seconds=30.0) as service:
            shown = [
                asyncio.create_task(service.render(_job("HANG\n", parameters=bytes(x)), "display"))
                for x in range(4)
            ]
            checked = asyncio.create_task(service.render(_job("G1\nHANG\n"), "check"))
            await _until(lambda: len(_children()) == 2)
            assert [task.done() for task in (*shown, checked)] == [True] * 3 + [False] * 2
            for task in shown[:3]:
                assert isinstance(task.exception(), PreviewOutdatedError)

            begin = time.monotonic()
            await service.render(_job("G0 X10\nM2\n"), "check")
            assert time.monotonic() - begin < 15.0
            assert isinstance((await asyncio.gather(checked, return_exceptions=True))[0], Exception)
            assert not shown[3].done()
            await _cancel(shown[3])

    _run(scenario)


def test_a_preview_goes_on_as_long_as_one_purpose_needs_it() -> None:
    """# SAFETY: Ein zweites Gerät, das nur schaut, darf keine Startprüfung abbrechen."""

    async def scenario() -> None:
        async with _service() as service:
            starts = _count_processes(service)
            job = _job("G0 X10\nM2\n")
            for others in (("display", "check"), ("display", "library")):
                waiting = [asyncio.create_task(service.render(job, other)) for other in others]
                await asyncio.sleep(0)
                await service.render(_job("G0 X20\nM2\n"), "display")
                first, second = await asyncio.gather(*waiting)
                assert first is second
            assert len(starts) == 2

    _run(scenario)


def test_a_full_disk_is_no_fault_of_the_program(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Und ist wieder Platz, gilt derselbe Auftrag nicht mehr als gescheitert."""

    async def scenario() -> None:
        async with _service() as service:
            job = _job("G0 X10\nM2\n")
            with monkeypatch.context() as patch:
                patch.setattr(tempfile, "tempdir", str(tmp_path / "fehlt"))
                error = await _error(service.render(job, "check"))
            assert error.reason == "internal_error"
            assert "No such file" in str(error)

            await service.render(job, "check")

    _run(scenario)


def test_a_tidied_up_folder_is_simply_made_again() -> None:
    """Ubuntu räumt nach Wochen unbenutzte Ordner aus /tmp weg."""

    async def scenario() -> None:
        async with _service() as service:
            job = _job("G0 X10\nM2\n")
            shutil.rmtree((await service.render(job, "display")).document.parent.parent)

            assert (await service.render(job, "display")).document.exists()

    _run(scenario)


def test_the_loaded_program_is_calculated_even_when_nobody_waits_any_more() -> None:
    """Die Oberfläche bricht Abfragen ab, sobald sich etwas ändert, und fragt gleich wieder."""

    async def scenario() -> None:
        async with _service() as service:
            starts = _count_processes(service)
            job = _job("G0 X10\nM2\n")
            asked = asyncio.create_task(service.render(job, "display"))
            await asyncio.sleep(0)
            await _cancel(asked)
            await service.render(job, "display")
            assert len(starts) == 1

    _run(scenario)


def test_an_abandoned_draft_frees_its_place() -> None:
    """Der Editor schickt beim Tippen einen nach dem anderen. Nach zwei endlosen wartete ein
    Zweizeiler 30 s."""

    async def scenario() -> None:
        async with _service() as service:
            for text in ("HANG\n", "HANG\nM2\n"):
                draft = asyncio.create_task(service.render(_job(text), "library"))
                await _until(lambda: bool(_children()))
                await _cancel(draft)
            begin = time.monotonic()
            await service.render(_job("G0 X10\nM2\n"), "library")
            assert time.monotonic() - begin < 15.0

    _run(scenario)


def test_a_draft_goes_on_as_long_as_one_device_waits() -> None:
    async def scenario() -> None:
        async with _service() as service:
            job = _job("G0 X10\nM2\n")
            first, second = (asyncio.create_task(service.render(job, "library")) for _ in range(2))
            await asyncio.sleep(0)
            await _cancel(first)
            assert (await second).summary.extents[0].max_mm == pytest.approx(10.0)

    _run(scenario)


@pytest.mark.parametrize("seconds", [0.0, 1.0], ids=["while it starts", "while it calculates"])
def test_a_killed_service_leaves_neither_processes_nor_files_behind(
    tmp_path: Path, seconds: float
) -> None:
    """Der neue Service startet sofort, und eine Endlosvorschau rechnete daneben 15 s weiter."""
    script = tmp_path / "service.py"
    script.write_text(
        "import asyncio, sys\n"
        "from core.preview.job import PreviewJob\n"
        "from core.preview.service import PreviewService\n"
        f"service = PreviewService(worker=({DOUBLE!r},))\n"
        "job = PreviewJob('part.ngc', b'HANG\\n')\n"
        "asyncio.run(service.render(job, 'library'))\n",
        encoding="utf-8",
    )
    root = Path(__file__).resolve().parents[1]
    environment = {
        **os.environ,
        "PYTHONPATH": f"{root / 'src'}{os.pathsep}{root}",
        "TMPDIR": str(tmp_path),
    }
    process = subprocess.Popen([sys.executable, str(script)], env=environment)

    async def scenario() -> None:
        await _until(lambda: bool(_children(process.pid)))
        (worker_pid,) = _children(process.pid)
        assert list(tmp_path.glob("xorian-preview-*"))
        await asyncio.sleep(seconds)
        process.kill()
        process.wait()
        await _until(lambda: not _runs(worker_pid))

    _run(scenario)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(tempfile, "tempdir", str(tmp_path))
        foreign = tmp_path / f"xorian-preview-{os.getpid()}-lives"
        foreign.mkdir()
        service_module._remove_leftovers()
        assert list(tmp_path.glob("xorian-preview-*")) == [foreign]


async def _cancel(*tasks: asyncio.Task[Any]) -> None:
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.parametrize("times", [1, 3])
def test_a_draft_given_up_early_leaves_no_folder(
    monkeypatch: pytest.MonkeyPatch, times: int
) -> None:
    """Der Editor bricht beim Tippen ab. Noch schrieb ein Thread, und sein Ordner blieb liegen.
    Jeder neue Entwurf bricht noch einmal ab, was schon abgebrochen ist."""
    begun, written = threading.Event(), threading.Event()
    removed_too_early: list[bool] = []
    write_job, remove = service_module._write_job, service_module._remove

    def slowly(job: PreviewJob, directory: Path) -> None:
        begun.set()
        time.sleep(0.3)
        write_job(job, directory)
        written.set()

    def watched(directory: Path) -> None:
        removed_too_early.append(not written.is_set())
        remove(directory)

    monkeypatch.setattr(service_module, "_write_job", slowly)
    monkeypatch.setattr(service_module, "_remove", watched)

    async def scenario() -> None:
        async with _service() as service:
            draft = asyncio.create_task(service.render(_job("M2\n"), "library"))
            await asyncio.to_thread(begun.wait, 5.0)
            ((_, rendering),) = service._results.items()
            await _cancel(draft)
            for _again in range(times - 1):
                await asyncio.sleep(0.03)
                rendering.task.cancel()
            await asyncio.sleep(0.5)

            assert service._directory is not None
            await _until(lambda: list(service._directory.iterdir()) == [])
            assert removed_too_early == [False]

    _run(scenario)


def test_a_result_stays_until_it_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bei vielen Aufträgen zugleich war es sofort wieder gelöscht, und die Startprüfung fand ihre
    Dateien nicht mehr."""
    assert service_module._TIME_TO_READ_SECONDS >= 10.0
    # So lange brauchen die vielen auf einem ausgelasteten Rechner allein schon.
    monkeypatch.setattr(service_module, "_TIME_TO_READ_SECONDS", 120.0)

    async def scenario() -> None:
        async with _service() as service:
            done = await service.render(_job("G0 X1\nM2\n"), "check")
            others = [_job(f"G0 X2 Y{place}\nM2\n") for place in range(12)]
            await asyncio.gather(*(service.render(job, "library") for job in others))
            # Erst eine neue Anfrage räumt auf.
            await service.render(_job("G0 X3\nM2\n"), "library")
            await asyncio.sleep(0.1)

            assert done.document.is_file()

    _run(scenario)


def test_a_failure_nobody_waits_for_makes_no_noise() -> None:
    """Jede geschlossene Seite hinterließ sonst einen Fehler samt Traceback im Protokoll."""
    noise: list[dict[str, Any]] = []

    async def scenario() -> None:
        asyncio.get_running_loop().set_exception_handler(lambda _loop, what: noise.append(what))
        async with _service() as service:
            job = _job("NAP\nG999\n")
            asking = asyncio.create_task(service.render(job, "display"))
            await _until(lambda: len(_children()) == 1)
            await _cancel(asking)
            assert "Unknown g code" in str(await _error(service.render(job, "display")))
            gc.collect()

    _run(scenario)
    assert noise == []


def test_closing_ends_every_process(tmp_path: Path) -> None:
    async def scenario() -> None:
        service = PreviewService(worker=(DOUBLE,), patience_seconds=30.0)
        task = asyncio.create_task(service.render(_job("HANG\n"), "library"))
        await _until(lambda: bool(_children()))
        children = _children()
        begin = time.monotonic()
        await service.close()
        assert time.monotonic() - begin < 10.0
        await asyncio.gather(task, return_exceptions=True)
        assert not [pid for pid in children if Path(f"/proc/{pid}").exists()]

    _run(scenario)


def test_too_fine_a_tolerance_is_refused() -> None:
    """Sonst füllte ein einziger Bogen den Speicher (B-38)."""

    async def scenario() -> None:
        async with _service() as service:
            for deviation in (0.0, 0.0049, float("nan")):
                error = await _error(
                    service.render(_job("M2\n", max_deviation_mm=deviation), "library")
                )
                assert error.reason == "invalid_params"

    _run(scenario)


# ---- Abgrenzung zum laufenden LinuxCNC -----------------------------------------------------------


def test_the_process_shares_nothing_with_a_running_linuxcnc(tmp_path: Path) -> None:
    """# SAFETY: Er darf jederzeit hart enden. Eine geteilte Sperre hielte LinuxCNC an."""
    environment = service_module._environment(tmp_path, has_ini=True)

    # Dort sucht LinuxCNC Werkzeugdaten und INI.
    assert environment["HOME"] == str(tmp_path)
    assert environment["INI_FILE_NAME"].startswith(str(tmp_path))
    assert "INI_FILE_NAME" not in service_module._environment(tmp_path, has_ini=False)
    # Meldungen von LinuxCNC werden ausgewertet, also nie übersetzt.
    assert environment["LC_ALL"] == "C.UTF-8"


def test_the_interpreter_may_not_join_the_hal(repository_root: Path) -> None:
    """# SAFETY: Er bekäme sonst die Sperre des ganzen HAL in die Hand."""
    ini = b"[EMC]\n\n[RS274NGC]\nPARAMETER_FILE = x\n\n[HAL]\n"

    assert b"[RS274NGC]\nHAL_PIN_VARS = 0\nPARAMETER_FILE" in service_module._without_hal(ini)


def test_every_limit_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    """# SAFETY: Ohne neue Prozesse kann auch ein unbekannter Weg keine Shell starten."""
    limits: dict[int, tuple[int, int]] = {}
    niceness: list[int] = []
    monkeypatch.setattr(resource, "setrlimit", lambda what, amounts: limits.update({what: amounts}))
    monkeypatch.setattr(os, "nice", niceness.append)

    worker.limit_resources()

    assert niceness == [10]
    assert limits[resource.RLIMIT_NPROC] == (0, 0)
    assert limits[resource.RLIMIT_CORE] == (0, 0)
    assert limits[resource.RLIMIT_AS][0] == 600 * 1024 * 1024
    assert 0 < limits[resource.RLIMIT_CPU][0] <= 30
    assert limits[resource.RLIMIT_FSIZE][0] < 1024**3


def _count_processes(service: PreviewService) -> list[PreviewJob]:
    """Zähle mit, welche Aufträge wirklich einen Prozess bekommen."""
    starts: list[PreviewJob] = []
    run = service._run

    async def counted(job: PreviewJob, directory: Path) -> dict[str, dict]:
        starts.append(job)
        return await run(job, directory)

    service._run = counted  # type: ignore[method-assign]
    return starts


async def _until(condition: Callable[[], bool], seconds: float = 5.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)


def _runs(pid: str) -> bool:
    """Ein beendeter Prozess kann noch als Zombie dastehen, bis ihn jemand abholt."""
    try:
        return Path(f"/proc/{pid}/stat").read_text("utf-8").rpartition(")")[2].split()[0] != "Z"
    except OSError:  # Verschwindet er beim Lesen, heißt der Fehler ProcessLookupError.
        return False


def _children(parent: int | None = None) -> list[str]:
    """Nenne die Vorschauprozesse dieses Tests oder eines anderen Service."""
    own = str(parent or os.getpid())
    children = Path(f"/proc/{own}/task/{own}/children").read_text(encoding="ascii").split()
    return [pid for pid in children if DOUBLE in _command_line(pid)]


def _command_line(pid: str) -> str:
    try:
        return Path(f"/proc/{pid}/cmdline").read_text("utf-8")
    except OSError:
        return ""
