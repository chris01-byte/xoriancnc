"""Arbeitskopie der Nullpunkte im Speicher und ihre Sicherung auf der Platte."""

from __future__ import annotations

import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.machine.offsets import Offsets
from core.machine_notes import LengthReference, Notes
from core.parameter_file import ParameterFile, ParametersLostError, StoredParametersError
from core.typed_line import act_of
from core.work_place import Area, DrivenWay, Leg, Program, WorkPlace, WorkPlaces
from core.zero_history import Cause
from core.zero_points import FIXED_PLACES, SYSTEM, Act, Known, ZeroPoints, origin_number
from tests.fakes import let_him_know

NAME = "xoriancnc.var"
ORIGIN_X = origin_number(1, 0)


@pytest.fixture
def memory(tmp_path: Path) -> Path:
    """Steht für ``/dev/shm``."""
    directory = tmp_path / "shm"
    directory.mkdir()
    return directory


@pytest.fixture
def stored(tmp_path: Path) -> Path:
    """Die Datei auf der Platte, mit den Nullpunkten vom letzten Mal und der Notiz, was der Bediener
    davon kennt."""
    directory = tmp_path / "runtime"
    directory.mkdir()
    (directory / NAME).write_text(_parameters(p5221=1.0), encoding="utf-8")
    known = Known(ZeroPoints({ORIGIN_X: 1.0}))
    (directory / NAME).with_suffix(".known").write_bytes(known.as_text())
    return directory / NAME


@pytest.fixture
def link(tmp_path: Path) -> Path:
    """Der Ordner, in den LinuxCNC schreibt."""
    return tmp_path / "parameters"


def _linuxcnc_saves(link: Path, text: str) -> None:
    """LinuxCNC schreibt daneben und benennt dann um, alles über den Pfad aus der INI."""
    new = link / f"{NAME}.new"
    new.write_text(text, encoding="utf-8")
    new.replace(link / NAME)


def _start(file: ParameterFile, link: Path) -> None:
    """Die Steuerung läuft damit an und ist sofort bereit."""
    _launch(file, link)
    file.control_is_ready()


def _launch(file: ParameterFile, link: Path) -> None:
    """Was der Starter tut: Jeder Lauf bekommt seinen Ordner mit dem Stand vom letzten Mal."""
    content = file.prepare()
    shutil.rmtree(link, ignore_errors=True)
    link.mkdir()
    if content:
        (link / NAME).write_bytes(content)
    file.open(link)


def _soon(condition: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + 3.0
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.01)
    return condition()


def test_linuxcnc_works_in_memory_and_every_change_reaches_the_disk(
    memory: Path, stored: Path, link: Path
) -> None:
    file = ParameterFile(stored, memory)
    _start(file, link)

    assert (link / NAME).read_text("utf-8") == _parameters(p5221=1.0)
    assert file._valid.read_text("utf-8") == _parameters(p5221=1.0)
    assert file._valid.is_relative_to(memory)
    _linuxcnc_saves(link, _parameters(p5221=2.0))
    assert _soon(lambda: stored.read_text("utf-8") == _parameters(p5221=2.0))

    _linuxcnc_saves(link, _parameters(p5221=3.0))
    file.close()
    file.close()
    assert stored.read_text("utf-8") == _parameters(p5221=3.0)
    assert list(memory.iterdir()) == []


def test_what_the_operator_knows_outlives_a_restart(memory: Path, stored: Path, link: Path) -> None:
    """# SAFETY: Abends lässt ein gestopptes Programm alles um 8 mm verschoben stehen. Danach fragt
    am Morgen der erste Start."""
    finished: list[str] = []
    file = ParameterFile(stored, memory, lambda: (None, finished[-1] if finished else None))
    _start(file, link)
    now, act = ZeroPoints.read(file.read()), act_of("G28.1", ZeroPoints())
    known = file.zero_points.begins(act, now, frozenset())
    assert known.points[ORIGIN_X] == 1.0
    # Der Bediener setzt eine feste Stelle. Was dabei herauskommt, liest der Service von selbst.
    file.zero_points.accepted("line")
    _linuxcnc_saves(link, _parameters(p5163=-4.0, p5221=1.0))
    note = stored.with_suffix(".known")
    unclear = Known(ZeroPoints({ORIGIN_X: 1.0}), doubted=frozenset(FIXED_PLACES[28]))
    assert _soon(lambda: file.zero_points.known == unclear)
    # Dass sie zu Ende lief, sagt erst der Status. In der Datei ändert sich dabei nichts mehr.
    finished.append("line")
    expected = Known(ZeroPoints({ORIGIN_X: 1.0, FIXED_PLACES[28][2]: -4.0}))
    assert _soon(lambda: file.zero_points.known == expected)
    assert _soon(lambda: note.exists() and Known.from_text(note.read_bytes()) == expected)
    # Ab hier ist es ein Programm. Auch nach einem Ausfall kennt er, was er davor kannte.
    let_him_know(file.zero_points, expected)
    _linuxcnc_saves(link, _parameters(p5210=1.0, p5213=-8.0, p5221=2.0))
    assert _soon(lambda: b"-8.0" in stored.read_bytes())
    file.close()

    again = ParameterFile(stored, memory)
    _start(again, link)
    assert again.zero_points.known == expected
    assert again.zero_points.look(ZeroPoints.read(again.read())) == expected
    again.close()


def test_a_choice_that_changes_nothing_is_remembered(
    memory: Path, stored: Path, link: Path
) -> None:
    """Ein gestopptes Programm hat G55 stehen lassen, und der Bediener drückt „G55“. In der Datei
    ändert sich dabei nichts. Trotzdem darf ihn am Morgen niemand fragen, ob das stimmt."""
    stored.write_text(_parameters(p5220=2.0, p5221=1.0), encoding="utf-8")
    file = ParameterFile(stored, memory)
    _start(file, link)
    now = ZeroPoints.read(file.read())
    act = Act(2, chooses_system=True)
    assert file.zero_points.begins(act, now, frozenset()).points.system == 1
    file.zero_points.done()
    expected = Known(ZeroPoints({SYSTEM: 2.0, ORIGIN_X: 1.0}), 2)
    assert _soon(lambda: file.zero_points.known == expected)
    file.close()
    assert Known.from_text(stored.with_suffix(".known").read_bytes()) == expected


def test_a_button_that_changes_nothing_is_remembered(
    memory: Path, stored: Path, link: Path
) -> None:
    """Er drückt „X auf 0 setzen“, wo schon null ist. Weder Datei noch Status ändern sich dabei.
    Bliebe es auf der Platte unklar, fragte am Morgen der erste Start."""
    file = ParameterFile(stored, memory)
    _start(file, link)
    now = ZeroPoints.read(file.read())
    file.zero_points.begins(Act(1, places=frozenset({ORIGIN_X})), now, frozenset())
    assert _soon(lambda: not file.zero_points.is_behind)
    file.zero_points.done()
    expected = Known(ZeroPoints({ORIGIN_X: 1.0}), 1, frozenset({1}))
    assert _soon(lambda: file.zero_points.known == expected)
    file.close()
    assert Known.from_text(stored.with_suffix(".known").read_bytes()) == expected


@pytest.mark.parametrize("note", [None, b"", b"5221\t1.0\n", b"\xfc"])
def test_without_a_readable_note_nobody_knows_these_zero_points(
    memory: Path, stored: Path, link: Path, note: bytes | None
) -> None:
    """# SAFETY: Nach einem Update zählt die alte Notiz vielleicht nicht mehr. Danach galt auch als
    bekannt, was ein Programm verstellt hatte (B-164)."""
    stored.with_suffix(".known").unlink()
    if note is not None:
        stored.with_suffix(".known").write_bytes(note)
    file = ParameterFile(stored, memory)
    _start(file, link)
    known = Known.forgotten(ZeroPoints({ORIGIN_X: 1.0}))
    assert file.zero_points.known == known and ORIGIN_X in known.unclear
    file.close()
    assert Known.from_text(stored.with_suffix(".known").read_bytes()) == known


def test_where_linuxcnc_has_never_run_there_is_nothing_to_forget(
    memory: Path, tmp_path: Path, link: Path
) -> None:
    file = ParameterFile(tmp_path / "new" / NAME, memory)
    _start(file, link)
    _linuxcnc_saves(link, _parameters(p5221=5.0))
    assert _soon(lambda: file.zero_points.known == Known(ZeroPoints({ORIGIN_X: 5.0})))
    file.close()


def test_after_a_crash_there_is_something_to_forget(
    memory: Path, stored: Path, link: Path, tmp_path: Path
) -> None:
    """# SAFETY: Der Service kam nicht mehr dazu, die Nullpunkte auf die Platte zu bringen. Dann
    liegen sie noch im Speicher."""
    file = ParameterFile(stored, memory)
    _start(file, link)
    valid = file._valid.read_bytes()
    file.close()
    for path in (stored, stored.with_suffix(".known")):
        path.unlink()
    file._directory.mkdir()
    file._valid.write_bytes(valid)
    again = ParameterFile(stored, memory)
    _start(again, link)
    assert again.zero_points.known == Known.forgotten(ZeroPoints({ORIGIN_X: 1.0}))
    again.close()


@pytest.mark.parametrize("linuxcnc_ends", ["before the restart", "after the restart"])
def test_after_a_crash_of_the_service_the_newer_zero_points_count(
    memory: Path,
    stored: Path,
    link: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    linuxcnc_ends: str,
) -> None:
    """# SAFETY: Ein Nullpunkt, der mit dem Service verschwindet, fährt das nächste Teil daneben
    (B-29). Beim Beenden schreibt LinuxCNC noch einmal, und dann steht darin, was es im Programm
    schon gelesen hatte. Startet der Service sofort neu, kommt das erst danach."""
    crashed = ParameterFile(stored, memory)
    _start(crashed, link)
    with monkeypatch.context() as patch:
        patch.setattr("core.parameter_file.os.fsync", _broken_disk)
        _linuxcnc_saves(link, _parameters(p5221=7.0))
        time.sleep(0.4)
    assert stored.read_text("utf-8") == _parameters(p5221=1.0)
    _die(crashed)
    if linuxcnc_ends == "before the restart":
        _linuxcnc_saves(link, _parameters(p5221=99.0))

    file, new_link = ParameterFile(stored, memory), tmp_path / "new"
    _start(file, new_link)
    if linuxcnc_ends == "after the restart":
        _linuxcnc_saves(link, _parameters(p5221=99.0))
        time.sleep(0.4)

    assert file.read() == _parameters(p5221=7.0).encode()
    assert (new_link / NAME).read_text("utf-8") == _parameters(p5221=7.0)
    assert stored.read_text("utf-8") == _parameters(p5221=7.0)
    file.close()
    assert list(memory.iterdir()) == []


def test_a_copy_left_in_memory_never_counts_twice(
    memory: Path, stored: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Nach einem Absturz war beim nächsten Start kein Platz im Speicher. Beim Start
    danach galt wieder die Kopie von vor dem Absturz."""
    crashed = ParameterFile(stored, memory)
    _start(crashed, tmp_path / "first")
    with monkeypatch.context() as patch:
        patch.setattr("core.parameter_file.os.fsync", _broken_disk)
        _linuxcnc_saves(tmp_path / "first", _parameters(p5221=7.0))
        time.sleep(0.4)
    _die(crashed)

    with monkeypatch.context() as patch:
        patch.setattr("core.parameter_file._replace", _only_to_the_disk)
        file = ParameterFile(stored, memory)
        _start(file, tmp_path / "second")
        assert file.read() == _parameters(p5221=7.0).encode()
        _linuxcnc_saves(tmp_path / "second", _parameters(p5221=8.0))
        assert _soon(lambda: stored.read_text("utf-8") == _parameters(p5221=8.0))
        assert file.problem is not None and "voll" in file.problem
        _die(file)

    file = ParameterFile(stored, memory)
    _start(file, tmp_path / "third")
    assert file.read() == _parameters(p5221=8.0).encode()
    assert file.problem is None
    file.close()


def test_a_start_that_fails_leaves_no_copy_from_before(
    memory: Path, stored: Path, link: Path
) -> None:
    """LinuxCNC startet nicht, und inzwischen stellt jemand die Datei auf der Platte richtig."""
    crashed = ParameterFile(stored, memory)
    _start(crashed, link)
    _linuxcnc_saves(link, _parameters(p5221=2.0))
    assert _soon(lambda: crashed._valid.read_text("utf-8") == _parameters(p5221=2.0))
    _die(crashed)
    assert ParameterFile(stored, memory).prepare() == _parameters(p5221=2.0).encode()

    stored.write_text(_parameters(p5221=9.0), encoding="utf-8")

    assert ParameterFile(stored, memory).prepare() == _parameters(p5221=9.0).encode()


def _only_to_the_disk(path: Path, content: bytes, *, wait_for_the_disk: bool = False) -> None:
    """Im Speicher ist kein Platz mehr."""
    if not wait_for_the_disk:
        raise OSError(28, "Der Arbeitsspeicher ist voll")
    path.write_bytes(content)


def _broken_disk(_descriptor: int) -> None:
    raise OSError(5, "Input/output error")


def _die(file: ParameterFile) -> None:
    """Der Service ist weg, ohne aufgeräumt zu haben."""
    file._stopping.set()


@pytest.mark.parametrize("what_changes", ["the file", "the status"])
def test_a_new_zero_point_survives_a_crash_even_if_the_disk_hangs(
    memory: Path,
    stored: Path,
    link: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    what_changes: str,
) -> None:
    """# SAFETY: Der Bediener hat ihn gesetzt und sieht ihn. Bis er auf der Platte ist, kann es
    Sekunden dauern."""
    valid = [Offsets(1, (1.0, 0.0, 0.0))]
    disk = threading.Event()
    monkeypatch.setattr("core.parameter_file.os.fsync", lambda _descriptor: disk.wait(20.0))
    crashed = ParameterFile(stored, memory, lambda: (valid[0], None))
    _opened_while_the_disk_works(crashed, link, disk)
    _linuxcnc_saves(link, _parameters(p5220=1.0, p5221=1.0, p5241=3.0))
    time.sleep(0.4)  # Jetzt hängt die Sicherung.

    if what_changes == "the status":
        valid[0] = Offsets(1, (8.0, 0.0, 0.0))
    else:
        _linuxcnc_saves(link, _parameters(p5220=1.0, p5221=1.0, p5241=8.0))
    time.sleep(0.2)
    _die(crashed)
    disk.set()

    monkeypatch.undo()
    file = ParameterFile(stored, memory)
    _start(file, tmp_path / "new")
    assert (b"5221\t8" if what_changes == "the status" else b"5241\t8") in file.read()
    file.close()


def _opened_while_the_disk_works(file: ParameterFile, link: Path, disk: threading.Event) -> None:
    disk.set()
    _start(file, link)
    disk.clear()


def test_a_saved_zero_point_survives_a_power_failure_at_once(
    memory: Path, stored: Path, link: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ohne den Ordner zu sichern, stand nach dem Stromausfall bis zu 5 s lang der alte da."""
    synced: list[tuple[Path, bool]] = []
    file = ParameterFile(stored, memory)
    _start(file, link)
    monkeypatch.setattr(
        "core.parameter_file.sync_directory",
        lambda directory: synced.append((directory, b"5221\t2" in stored.read_bytes())),
    )

    _linuxcnc_saves(link, _parameters(p5221=2.0))

    assert _soon(lambda: (stored.parent, True) in synced)
    file.close()


_VALID = Offsets(2, (10.0, 20.0, -5.5), 15.0, (1.0, 0.0, 2.0))
_READ_AHEAD = {"p5220": 1.0, "p5241": 70.0, "p5250": 0.0, "p5211": 60.0, "p5221": 3.0}


@pytest.mark.parametrize("ends", ["saved", "closed"])
def test_what_linuxcnc_only_read_ahead_never_reaches_the_disk(
    memory: Path, stored: Path, link: Path, ends: str
) -> None:
    """# SAFETY: Not-Aus im Programm und danach den Rechner ausschalten: Ein nie erreichtes G92
    verschob den Nullpunkt für immer (B-90)."""
    file = ParameterFile(stored, memory, lambda: (_VALID, None))
    _start(file, link)
    _linuxcnc_saves(link, _parameters(**_READ_AHEAD))
    if ends == "saved":
        assert _soon(lambda: b"5241\t10.000000" in stored.read_bytes())
    file.close()

    saved = dict(line.split("\t") for line in stored.read_text("utf-8").splitlines())
    assert [saved[str(number)] for number in (5220, 5241, 5242, 5243, 5250)] == [
        *("2.000000", "10.000000", "20.000000", "-5.500000", "15.000000")
    ]
    assert [saved[str(number)] for number in (5210, 5211, 5212, 5213)] == [
        *("1.000000", "1.000000", "0.000000", "2.000000")
    ]
    assert saved["5221"] == "3.000000"  # Über die anderen Systeme sagt der Status nichts.


def test_the_preview_calculates_with_the_zero_points_that_count(
    memory: Path, stored: Path, link: Path
) -> None:
    file = ParameterFile(stored, memory, lambda: (_VALID, None))
    _start(file, link)
    before = file.read()
    version = file.version

    _linuxcnc_saves(link, _parameters(**_READ_AHEAD | {"p5221": 1.0}))

    assert file.read() == before
    assert (file.version, file.history.last_at("g55")) == (version, None)
    file.close()


def test_a_suspended_g92_stays_where_it_was(memory: Path, stored: Path, link: Path) -> None:
    """Nach G92.2 merkt sich LinuxCNC die Werte für G92.3."""
    file = ParameterFile(stored, memory, lambda: (Offsets(1, (1.0, 0.0, 0.0)), None))
    _start(file, link)
    suspended = _parameters(p5210=0.0, p5211=7.0, p5221=1.0, p5220=1.0)
    _linuxcnc_saves(link, suspended)
    file.close()

    assert stored.read_text("utf-8") == suspended


def test_without_a_place_in_memory_the_last_word_is_still_right(
    memory: Path, stored: Path, link: Path
) -> None:
    file = ParameterFile(stored, memory / "missing", lambda: (_VALID, None))
    _start(file, link)
    _linuxcnc_saves(link, _parameters(**_READ_AHEAD))
    file.close()

    assert b"5241\t10.000000" in stored.read_bytes()


def test_a_disk_that_is_full_loses_nothing(
    memory: Path, stored: Path, link: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = ParameterFile(stored, memory)
    _start(file, link)
    with monkeypatch.context() as patch:

        def full(_descriptor: int) -> None:
            raise OSError(28, "No space left on device")

        patch.setattr("core.parameter_file.os.fsync", full)
        _linuxcnc_saves(link, _parameters(p5221=4.0))
        file.close()
        assert stored.read_text("utf-8") == _parameters(p5221=1.0)

    again = ParameterFile(stored, memory)
    _start(again, link)
    assert stored.read_text("utf-8") == _parameters(p5221=4.0)
    again.close()


@pytest.mark.parametrize("why", ["no memory", "somebody else was faster"])
def test_without_a_place_in_memory_the_disk_has_to_do(
    memory: Path, stored: Path, link: Path, caplog: pytest.LogCaptureFixture, why: str
) -> None:
    """In ``/dev/shm`` darf jeder Benutzer schreiben. Ein untergeschobener Ordner zählt nicht."""
    file = ParameterFile(stored, memory)
    if why == "no memory":
        memory.rmdir()
    else:
        file._directory.symlink_to(stored.parent.parent)

    _start(file, link)
    _linuxcnc_saves(link, _parameters(p5221=2.0))

    assert _soon(lambda: stored.read_text("utf-8") == _parameters(p5221=2.0))
    assert "nicht zwischenspeichern" in caplog.text
    file.close()
    assert not list(stored.parent.glob("*.valid"))


@pytest.mark.parametrize("content", ["", "5161\t0.000000\n5162\t0.000000\n"])
def test_a_damaged_file_is_named_and_never_counts_as_zero(
    memory: Path, stored: Path, link: Path, content: str
) -> None:
    """# SAFETY: Fehlt ein Wert, nimmt LinuxCNC 0. Gemeldet war ein voller Arbeitsspeicher, und
    kein Neustart half."""
    stored.write_text(content, encoding="ascii")
    parameters = ParameterFile(stored, memory)

    with pytest.raises(StoredParametersError) as damaged:
        _start(parameters, link)
    parameters.close()

    assert str(stored) in str(damaged.value) and "umbenennen" in str(damaged.value)
    assert stored.read_text(encoding="ascii") == content
    assert not list(memory.rglob("run-*"))


def test_the_first_start_ever_has_no_file_yet(memory: Path, tmp_path: Path, link: Path) -> None:
    stored = tmp_path / "new" / NAME
    file = ParameterFile(stored, memory)
    _start(file, link)
    assert not (link / NAME).exists()

    _linuxcnc_saves(link, _parameters(p5221=5.0))
    file.close()

    assert stored.read_text("utf-8") == _parameters(p5221=5.0)


def test_two_machines_do_not_share_their_zero_points(memory: Path, tmp_path: Path) -> None:
    first, second = (ParameterFile(tmp_path / name / NAME, memory) for name in ("a", "b"))

    assert first._directory != second._directory


# ---- Wann hat sich welcher Nullpunkt geändert? ---------------------------------------------------


def _parameters(**changes: float) -> str:
    """Eine Parameterdatei, wie LinuxCNC sie schreibt, mit einzelnen anderen Werten."""
    values = {str(number): 0.0 for number in (*range(5161, 5170), *range(5210, 5400))}
    values |= {name.removeprefix("p"): value for name, value in changes.items()}
    return "".join(f"{number}\t{value:.6f}\n" for number, value in values.items())


def test_the_time_of_a_new_zero_point_is_known(memory: Path, stored: Path, link: Path) -> None:
    """Der Startdialog zeigt sie. G54 beginnt bei 5221, G55 bei 5241."""
    stored.write_text(_parameters(), encoding="utf-8")
    file = ParameterFile(stored, memory)
    _start(file, link)
    assert file.history.last_at("g54") is None
    before, version = datetime.now(UTC), file.version

    _linuxcnc_saves(link, _parameters(p5243=-12.5))
    file.read()  # So wartet eine Startprüfung nicht auf den nächsten Blick in die Datei.

    changed = file.history.last_at("g55")
    assert changed is not None and before <= changed.at <= datetime.now(UTC)
    assert file.history.last_at("g54") is None
    assert file.version == version + 1
    file.close()


def test_a_shift_moves_the_preview_and_no_zero_point(
    memory: Path, stored: Path, link: Path
) -> None:
    """Der Startdialog zeigt den Nullpunkt ohne sie, also auch nicht, wann sie kam."""
    stored.write_text(_parameters(), encoding="utf-8")
    file = ParameterFile(stored, memory)
    _start(file, link)
    version = file.version

    _linuxcnc_saves(link, _parameters(p5210=1.0, p5211=5.0))
    file.read()

    assert (file.version, file.history.last_at("g54")) == (version + 1, None)
    file.close()


def test_a_file_that_is_only_written_again_changes_nothing(
    memory: Path, stored: Path, link: Path
) -> None:
    """LinuxCNC schreibt sie bei jedem Wechsel der Betriebsart, auch ohne Änderung."""
    stored.write_text(_parameters(p5221=1.0), encoding="utf-8")
    file = ParameterFile(stored, memory)
    _start(file, link)
    version = file.version

    # 5220 ist das aktive System. Das steht schon im Status.
    _linuxcnc_saves(link, _parameters(p5221=1.0, p5220=2.0))
    file.read()

    assert file.version == version
    # 5161 ist die Lage von G28. Eine Bahn kann das verschieben, einen Nullpunkt nicht.
    _linuxcnc_saves(link, _parameters(p5221=1.0, p5220=2.0, p5161=9.0))
    file.read()

    assert file.version == version + 1
    assert file.history.last_at("g54") is None
    file.close()


def test_changes_are_noticed_even_when_nobody_asks(memory: Path, stored: Path, link: Path) -> None:
    """Danach lädt die Oberfläche die Vorschau neu."""
    stored.write_text(_parameters(), encoding="utf-8")
    file = ParameterFile(stored, memory)
    _start(file, link)
    version = file.version

    _linuxcnc_saves(link, _parameters(p5383=3.0))

    assert _soon(lambda: file.version == version + 1)
    assert file.history.last_at("g59.3") is not None
    file.close()


@pytest.mark.parametrize("what_fitted", ["", "5161\t0.000000\n5221\t9.0"])
def test_a_file_that_did_not_fit_into_memory_is_never_believed(
    memory: Path, stored: Path, link: Path, what_fitted: str
) -> None:
    """# SAFETY: LinuxCNC bemerkt das nicht. Geprüft wurde mit Nullpunkt 0, gefahren mit dem
    wirklichen."""
    file = ParameterFile(stored, memory)
    _start(file, link)
    version = file.version

    _linuxcnc_saves(link, what_fitted)

    with pytest.raises(ParametersLostError, match="Arbeitsspeicher"):
        file.read()
    file.close()
    assert stored.read_text("utf-8") == _parameters(p5221=1.0)
    assert file.version == version

    # Auch nach einem Absturz zählt dann, was auf der Platte steht.
    again = ParameterFile(stored, memory)
    _start(again, link)
    assert again.read() == _parameters(p5221=1.0).encode()
    again.close()


# ---- Wann jeder Nullpunkt noch einmal bestätigt wird (ADR-0030) ---------------------------------

_TABLE = WorkPlaces(
    (
        WorkPlace(
            1,
            (1.0, 2.0, 3.0, 0.0),
            (Area((1.0, 5.0), (2.0, 6.0)),),
            8.0,
            program=Program("part.ngc", "f00d"),
        ),
    ),
    (DrivenWay(Program("part.ngc", "f00d"), Leg(4, (0.0, 0.0, 9.0), (1.0, 2.0, 8.0))),),
    is_complete=True,
)
_EVERY_ORIGIN = frozenset(
    origin_number(system, axis) for system in range(1, 10) for axis in range(3)
)
_EVERY_PLACE = frozenset((*FIXED_PLACES[28], *FIXED_PLACES[30]))


def _known_after_a_start(
    stored: Path, memory: Path, link: Path, measured_with: str = "these axes"
) -> Known:
    """Starte und beende die Steuerung einmal. Zurück kommt, was der Bediener dabei kannte."""
    file = ParameterFile(stored, memory, measured_with=measured_with)
    _start(file, link)
    known = file.zero_points.look(ZeroPoints.read(file.read()))
    file.close()
    return known


def test_after_a_power_failure_every_zero_point_is_asked_about(
    memory: Path, stored: Path, link: Path
) -> None:
    """# SAFETY: Der letzte gesetzte kann fehlen, und dann führe das Programm vom vorletzten aus
    (B-29). Welcher es war, weiß niemand mehr."""
    _known_after_a_start(stored, memory, link)
    file = ParameterFile(stored, memory, measured_with="these axes")
    _start(file, link)
    assert file.zero_points.look(ZeroPoints.read(file.read())).unclear == frozenset()
    _die(file)
    shutil.rmtree(memory)  # Mit dem Strom ist auch der Arbeitsspeicher weg.
    memory.mkdir()

    known = _known_after_a_start(stored, memory, link)
    assert (known.unclear, known.doubted) == (_EVERY_ORIGIN, _EVERY_PLACE)
    assert set(known.why.values()) == {"power"}
    assert known.points[ORIGIN_X] == 1.0
    # Danach ist sie ordentlich beendet worden. Wer noch nichts bestätigt hat, bleibt im Zweifel.
    assert _known_after_a_start(stored, memory, link) == known

    file = ParameterFile(stored, memory, measured_with="these axes")
    _start(file, link)
    let_him_know(file.zero_points, Known(known.points))
    file.close()
    assert _known_after_a_start(stored, memory, link).unclear == frozenset()


@pytest.mark.parametrize("power_fails", [False, True])
def test_what_is_on_the_table_is_only_complete_with_power(
    memory: Path, stored: Path, link: Path, power_fails: bool
) -> None:
    """# SAFETY: Das letzte Teil steht vielleicht noch nicht auf der Platte. Dann käme keine Frage,
    und das nächste Programm führe hinein. Die übrigen kennt er noch."""
    file = ParameterFile(stored, memory, measured_with="these axes")
    _start(file, link)
    file.notes.change(places=_TABLE)
    file.save_now()
    _die(file)
    if power_fails:
        shutil.rmtree(memory)
        memory.mkdir()
    again = ParameterFile(stored, memory, measured_with="these axes")
    _start(again, link)
    assert again.notes.now.places == replace(_TABLE, is_complete=not power_fails)
    again.close()


def test_a_crash_of_the_service_alone_loses_no_zero_point(
    memory: Path, stored: Path, link: Path
) -> None:
    """Im Arbeitsspeicher steht dann noch alles. Eine Frage hülfe niemandem."""
    file = ParameterFile(stored, memory, measured_with="these axes")
    _start(file, link)
    _die(file)
    assert _known_after_a_start(stored, memory, link).unclear == frozenset()


def test_with_other_axes_every_zero_point_is_asked_about(
    memory: Path, stored: Path, link: Path
) -> None:
    """# SAFETY: Mit anderen Schritten je Millimeter oder einer anderen Referenz liegt jeder
    Nullpunkt woanders."""
    # Aus einer Fassung von vor LP-10 weiß niemand, welche es waren. Geändert hat sie niemand: Ein
    # Profil, das gilt, ist schreibgeschützt, und jedes hatte seine eigenen Daten.
    assert _known_after_a_start(stored, memory, link, "the first").unclear == frozenset()
    assert _known_after_a_start(stored, memory, link, "the first").unclear == frozenset()
    known = _known_after_a_start(stored, memory, link, "others")
    assert (known.unclear, known.doubted) == (_EVERY_ORIGIN, _EVERY_PLACE)
    assert set(known.why.values()) == {"axes"}
    assert _known_after_a_start(stored, memory, link, "others") == known


def test_after_an_older_version_every_zero_point_is_asked_about(
    memory: Path, stored: Path, link: Path
) -> None:
    """# SAFETY: Er ging zur alten Fassung zurück, wählte dort nur G55 und kam wieder. Danach galten
    still die Nullpunkte vom Tag des Updates (B-309)."""
    reference = LengthReference(-60.0, 0, "2026-12-30T10:00:00.000Z")
    left = Notes(
        length_reference=reference,
        toolsetter_reference=reference,
        places=_TABLE,
        is_from_older=True,
    )
    stored.with_suffix(".notes").write_bytes(left.as_text())
    # Kommt die Steuerung nicht hoch, hat noch niemand davon gehört.
    _fails_to_start(stored, memory, link, "these axes")
    file = ParameterFile(stored, memory, measured_with="these axes")
    _start(file, link)
    known = file.zero_points.look(ZeroPoints.read(file.read()))
    assert (known.unclear, known.doubted) == (_EVERY_ORIGIN, _EVERY_PLACE)
    assert set(known.why.values()) == {"older"}
    notes = file.notes.now
    assert (notes.length_reference, notes.toolsetter_reference) == (None, None)
    assert notes.places == WorkPlaces()
    file.close()
    # Danach ist es nichts Neues mehr. Wer noch nichts bestätigt hat, bleibt im Zweifel.
    kept = Notes.from_text(stored.with_suffix(".notes").read_bytes())
    assert kept is not None and not kept.is_from_older
    assert _known_after_a_start(stored, memory, link) == known


def test_nobody_is_asked_at_a_new_machine(memory: Path, tmp_path: Path, link: Path) -> None:
    """Dort hat noch niemand etwas gesetzt."""
    known = _known_after_a_start(tmp_path / "new" / NAME, memory, link)
    assert (known.unclear, known.doubted) == (frozenset(), frozenset())


def test_unreadable_notes_count_as_other_axes(memory: Path, stored: Path, link: Path) -> None:
    """# SAFETY: Womit gemessen ist, weiß dann niemand mehr."""
    _known_after_a_start(stored, memory, link)
    stored.with_suffix(".notes").write_text("{", encoding="utf-8")
    assert set(_known_after_a_start(stored, memory, link).why.values()) == {"axes"}


def _fails_to_start(stored: Path, memory: Path, link: Path, measured_with: str) -> None:
    file = ParameterFile(stored, memory, measured_with=measured_with)
    _launch(file, link)
    _linuxcnc_saves(link, _parameters(p5221=1.0))
    time.sleep(0.3)  # So oft kommt sonst alles auf die Platte.
    file.close()


def test_an_activation_that_fails_changes_nothing(memory: Path, stored: Path, link: Path) -> None:
    """# SAFETY: Danach läuft wieder das vorige Profil. Seine Bezugshöhe war weg, jeder Nullpunkt
    galt als unsicher, und zurücknehmen ließ sich nichts mehr (B-299)."""
    file = ParameterFile(stored, memory, measured_with="these axes")
    _start(file, link)
    file.history.begins(Cause("button"))
    _linuxcnc_saves(link, _parameters(p5221=1.0, p5241=2.0))
    assert _soon(lambda: file.history.last_at("g55") is not None)
    reference = LengthReference(-60.0, 0, "2026-12-30T10:00:00.000Z")
    file.notes.change(length_reference=reference, toolsetter_reference=reference, places=_TABLE)
    let_him_know(file.zero_points, Known(ZeroPoints.read(file.read())))
    file.close()

    def kept() -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in stored.parent.iterdir()}

    before = kept()
    _fails_to_start(stored, memory, link, "others")
    assert kept() == before
    again = ParameterFile(stored, memory, measured_with="these axes")
    _start(again, link)
    assert (again.notes.now.length_reference, again.notes.now.places) == (reference, _TABLE)
    assert again.notes.now.toolsetter_reference == reference
    now = ZeroPoints.read(again.read())
    assert again.zero_points.look(now).unclear == frozenset()
    change = again.history.last_at("g55")
    assert change is not None and again.history.can_be_taken_back(change, now)
    again.close()
    # Läuft sie mit den anderen Achsen, gilt davon nichts mehr.
    other = ParameterFile(stored, memory, measured_with="others")
    _start(other, link)
    assert (other.notes.now.length_reference, other.notes.now.places) == (None, WorkPlaces())
    assert other.notes.now.toolsetter_reference is None
    other.close()


@pytest.mark.parametrize("has_lost_power", [True, False])
def test_a_start_that_fails_after_a_power_failure_hides_nothing(
    memory: Path, stored: Path, link: Path, has_lost_power: bool
) -> None:
    """# SAFETY: Erst der nächste Start, der gelingt, fragt nach. Bis dahin muss es jemand wissen.
    War nur der Service weg, fehlt nichts, und niemand fragt."""
    _known_after_a_start(stored, memory, link)
    file = ParameterFile(stored, memory, measured_with="these axes")
    _start(file, link)
    _die(file)
    if has_lost_power:
        shutil.rmtree(memory)
        memory.mkdir()
    for _ in range(2):
        _fails_to_start(stored, memory, link, "these axes")
    known = _known_after_a_start(stored, memory, link)
    assert set(known.why.values()) == ({"power"} if has_lost_power else set())


def test_what_does_not_reach_the_disk_is_said(
    memory: Path, stored: Path, link: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sonst fehlte es nach dem nächsten Ausschalten, ohne dass jemand davon weiß."""

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    file = ParameterFile(stored, memory)
    _start(file, link)
    assert file.save_now() is None
    with monkeypatch.context() as patch:
        patch.setattr("core.parameter_file.os.fsync", full)
        file.notes.change(tool_in_spindle=3)
        problem = file.save_now()
        assert problem is not None and "Die Festplatte ist voll." in problem
        assert file.problem == problem
        file.close()
    assert file.save_now() is None
    assert file.problem is None


# ---- Verlauf (ADR-0030) -------------------------------------------------------------------------


def test_the_history_survives_and_ends_where_the_axes_change(
    memory: Path, stored: Path, link: Path
) -> None:
    """Der Bediener findet auch morgen noch, was er heute aus Versehen verstellt hat.

    # SAFETY: Sind die Achsen im Profil andere, meinen dieselben Zahlen eine andere Stelle."""
    file = ParameterFile(stored, memory, measured_with="these axes")
    _start(file, link)
    file.history.begins(Cause("button"))
    _linuxcnc_saves(link, _parameters(p5221=2.0))
    # Auch ohne ordentliches Ende: Er steht auf der Platte, sobald der Nullpunkt dort steht.
    assert _soon(lambda: b"button" in _bytes_of(stored.with_suffix(".history")))
    file.close()

    def last_change(measured_with: str) -> tuple[Cause, bool]:
        again = ParameterFile(stored, memory, measured_with=measured_with)
        _start(again, link)
        again.close()
        change = again.history.last_at("g54")
        assert change is not None
        return change.cause, again.history.can_be_taken_back(change, ZeroPoints({ORIGIN_X: 2.0}))

    assert last_change("these axes") == (Cause("button"), True)
    assert last_change("others") == (Cause("button"), False)


def _bytes_of(path: Path) -> bytes:
    return path.read_bytes() if path.exists() else b""


def test_a_full_memory_is_said_as_long_as_it_is_full(
    memory: Path, stored: Path, link: Path
) -> None:
    """LinuxCNC merkt es nicht. Im Verlauf fehlte sonst still, was sich gerade ändert."""
    file = ParameterFile(stored, memory)
    _start(file, link)
    assert file.problem is None
    _linuxcnc_saves(link, "5221\t9.0")
    assert _soon(lambda: file.problem is not None)
    assert "Arbeitsspeicher voll" in str(file.problem)
    _linuxcnc_saves(link, _parameters(p5221=3.0))
    assert _soon(lambda: file.problem is None)
    file.close()


def test_the_content_is_readable_before_and_after_linuxcnc_runs(
    memory: Path, tmp_path: Path, link: Path
) -> None:
    """Auch ohne laufende Steuerung soll der Editor die Syntax prüfen können."""
    stored = tmp_path / "new" / NAME
    file = ParameterFile(stored, memory)
    assert file.read() == b""

    _start(file, link)
    _linuxcnc_saves(link, _parameters(p5221=1.0))
    assert b"5221\t1.000000" in file.read()
    file.close()

    assert b"5221\t1.000000" in file.read()
