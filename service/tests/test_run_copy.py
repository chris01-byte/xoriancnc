"""Laufkopie: LinuxCNC bekommt eine Fassung, die sich nie mehr ändert (B-36)."""

from __future__ import annotations

import hashlib
import stat
import threading
from collections.abc import Callable
from pathlib import Path, PurePath

import pytest

from core.errors import CommandRejectedError
from core.run_copy import (
    CopyFolder,
    RunCopies,
    RunCopy,
    SourceWatch,
    _in_a_thread,
    for_linuxcnc,
    may_be_opened,
    may_be_started,
)

TEXT = b"G21\nG0 X1\nM2\n"


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "stored" / "part.ngc"
    path.parent.mkdir()
    path.write_bytes(TEXT)
    return path


@pytest.fixture
def copies(tmp_path: Path) -> RunCopies:
    return RunCopies(CopyFolder(tmp_path / "memory"))


def _watch(copy: RunCopy, now: list[float] | None = None) -> SourceWatch:
    """Eine, die sofort nachsieht statt nebenher."""
    time = now or [0.0]
    return SourceWatch(copy, lambda: time[0], in_background=lambda look: look())


def test_a_copy_never_changes_with_its_source(copies: RunCopies, source: Path) -> None:
    """# SAFETY: LinuxCNC liest die Datei, während es fährt."""
    copy = copies.create("part.ngc", TEXT, source)
    source.write_bytes(b"M2\n")
    source.unlink()

    assert copy.path.read_bytes() == TEXT
    assert copy.path != source
    assert copy.path.name == "part.ngc"
    assert stat.S_IMODE(copy.path.stat().st_mode) == 0o400
    assert copy.checksum == hashlib.sha256(TEXT).hexdigest()


@pytest.mark.parametrize(
    ("text", "lines"), [(b"G0\nM2\n", 2), (b"G0\nM2", 2), (b"", 1), (b"G0\x0bX\nM2\n\n", 3)]
)
def test_lines_are_counted_like_linuxcnc_does(
    copies: RunCopies, source: Path, text: bytes, lines: int
) -> None:
    assert copies.create("part.ngc", text, source).total_lines == lines


@pytest.mark.parametrize(
    ("text", "read"),
    [
        (b"\n%\nG0 X1\n%\n", b"%\n\nG0 X1\n%\n"),
        (b" \r\n\t\n % \r\nG0 X1", b" % \r\n \r\n\t\nG0 X1"),
        (b"\n%", b"%\n"),
        (b"%\nG0 X1\n%\n", None),
        (b"\nG0 X1\n%\n", None),
        (b"\n%O100\nG0 X1\n", None),
        (b"(Kopf)\n%\nG0 X1\n", None),
    ],
)
def test_linuxcnc_counts_the_lines_like_everybody_else(
    copies: RunCopies, source: Path, text: bytes, read: bytes | None
) -> None:
    """Stehen Leerzeilen vor dem ``%``, zählt es erst ab dort. Jede Meldung und die markierte Zeile
    in der Oberfläche waren dann um so viele Zeilen daneben."""
    source.write_bytes(text)
    copy = copies.create("part.ngc", text, source)

    assert copy.path.read_bytes() == for_linuxcnc(text) == (text if read is None else read)
    assert len(for_linuxcnc(text)) == len(text)
    # Verglichen und angezeigt wird trotzdem das Programm, wie es gespeichert ist.
    assert _watch(copy).state == "unchanged"
    assert copy.content == text


def test_a_full_memory_names_the_reason_and_leaves_nothing_behind(
    copies: RunCopies, source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_arguments: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_bytes", full)

    with pytest.raises(CommandRejectedError) as raised:
        copies.create("part.ngc", TEXT, source)

    assert raised.value.reason == "internal_error"
    assert "Arbeitsspeicher" in str(raised.value.message)
    assert list((tmp_path / "memory" / "programs").iterdir()) == []


def test_only_the_loaded_copy_stays(copies: RunCopies, source: Path, tmp_path: Path) -> None:
    first = copies.create("part.ngc", TEXT, source)
    second = copies.create("part.ngc", b"M2\n", source)
    assert first.path.exists()  # Bis LinuxCNC die neue geöffnet hat, gilt die alte.

    copies.keep_only(second)

    assert [path for path in (tmp_path / "memory").rglob("*") if path.is_file()] == [second.path]


def test_a_refused_copy_goes_alone(copies: RunCopies, source: Path) -> None:
    """# SAFETY: LinuxCNC hat vielleicht gerade eine andere geöffnet, von der hier niemand weiß."""
    opened, refused = (copies.create("part.ngc", TEXT, source) for _ in range(2))

    copies.remove(refused)

    assert opened.path.exists() and not refused.path.parent.exists()


def test_a_program_with_a_blocked_command_lies_apart(tmp_path: Path) -> None:
    """# SAFETY: Der Maschinenprozess startet nichts aus diesem Ordner, gleich was der Service sagt.
    Ansehen lässt es sich trotzdem."""
    place = CopyFolder(tmp_path)

    usual, blocked = place.put("a.ngc", TEXT), place.put("b.ngc", b"o<$(reboot)> call\nM2\n")

    assert may_be_started(str(usual), place.folder)
    assert may_be_opened(str(blocked), place.folder)
    assert not may_be_started(str(blocked), place.folder)


@pytest.mark.parametrize(
    "path",
    [
        "/etc/passwd",
        "/programs",
        "/programs/../etc/passwd",
        "/programs/a1/../../etc/passwd",
        "/programs-elsewhere/a.ngc",
        "programs/a.ngc",
        "",
    ],
)
def test_linuxcnc_opens_nothing_but_copies(path: str) -> None:
    """# SAFETY: Den Pfad nennt der Service, und der ist von außen zu erreichen."""
    folder = PurePath("/programs")

    assert not may_be_opened(path, folder)
    assert not may_be_started(path, folder)


@pytest.mark.parametrize("name", ["../a.ngc", "a/b.ngc", "/etc/a.ngc", "", ".."])
def test_the_name_of_a_program_is_never_a_path(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="Kein Name"):
        CopyFolder(tmp_path / "memory").put(name, TEXT)

    assert list(tmp_path.iterdir()) == []


def test_the_status_tells_what_became_of_the_source(copies: RunCopies, source: Path) -> None:
    now = [0.0]
    watch = _watch(copies.create("part.ngc", TEXT, source), now)
    assert watch.state == "unchanged"

    source.write_bytes(b"G21\nG0 X2\nM2\n")
    assert watch.state == "unchanged"  # Es sieht nur jede Sekunde nach …
    now[0] += 1.0
    assert watch.state == "changed"

    source.write_bytes(TEXT)
    watch.look_again()  # … außer der Service hat die Datei selbst geändert.
    assert watch.state == "unchanged"

    source.unlink()
    watch.look_again()
    assert watch.state == "deleted"

    source.write_bytes(TEXT)
    watch.look_again()
    assert watch.state == "unchanged"


def test_an_untouched_source_is_not_read_again(
    copies: RunCopies, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [0.0]
    watch = _watch(copies.create("part.ngc", TEXT, source), now)
    assert watch.state == "unchanged"
    monkeypatch.setattr(Path, "read_bytes", lambda _self: pytest.fail("gelesen"))

    now[0] += 5.0
    assert watch.state == "unchanged"


def test_a_slow_disk_holds_nothing_up(copies: RunCopies, source: Path) -> None:
    """# SAFETY: Danach fragt jeder Status. Stand die Platte, stand der ganze Service, und mit ihm
    jeder Stopp (B-85)."""
    looks: list[Callable[[], None]] = []
    now = [0.0]
    copy = copies.create("part.ngc", TEXT, source)
    watch = SourceWatch(copy, lambda: now[0], in_background=looks.append)
    source.write_bytes(b"M2\n")

    assert watch.state == "unchanged"
    now[0] += 5.0
    assert (watch.state, len(looks)) == ("unchanged", 1), "die erste sucht noch"

    looks[0]()
    assert watch.state == "changed"
    assert len(looks) == 2


def test_an_unreadable_source_keeps_the_last_state(
    copies: RunCopies, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    watch = _watch(copies.create("part.ngc", TEXT, source))

    def refuse(*_: object, **__: object) -> None:
        raise PermissionError("Zugriff verweigert")

    monkeypatch.setattr(Path, "stat", refuse)

    assert watch.state == "unchanged"


def test_a_copy_does_not_print_its_text(copies: RunCopies, source: Path) -> None:
    """Sonst stünde das ganze Programm in jeder Fehlermeldung."""
    copy: RunCopy = copies.create("part.ngc", TEXT, source)

    assert "G0 X1" not in repr(copy)


def test_a_disk_that_hangs_does_not_keep_the_service_alive() -> None:
    """Nach SIGTERM wartete Python sonst auf den Thread, bis systemd ihn tötete."""
    seen: list[bool] = []
    looked = threading.Event()

    def look() -> None:
        seen.append(threading.current_thread().daemon)
        looked.set()

    _in_a_thread(look)

    assert looked.wait(5.0)
    assert seen == [True]
