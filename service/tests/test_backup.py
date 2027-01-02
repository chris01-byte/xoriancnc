"""Sicherung und Zurückspielen (ADR-0033)."""

from __future__ import annotations

import io
import json
import os
import tarfile
from collections.abc import Callable
from contextlib import suppress
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from api.schemas import ApiSchemaValidator
from config.profile import MachineIdentity
from core import backup
from core.backup import (
    BackupError,
    Change,
    Origin,
    Restoration,
    backup_name,
    decide,
    fingerprint,
    finish_restore,
    unpack,
    write_backup,
)
from core.commissioning.proof import Proof
from core.machine_data import folder_of, give_another_name
from core.machine_notes import LengthReference, Notes
from core.parameter_file import ParameterFile, folder_in_memory
from core.profile_manager import ProfileStore
from core.tool_table import ToolTableStore
from core.zero_points import Known, ZeroPoints, origin_number
from xoriand.backups import stored_origin, told

_MILL = MachineIdentity("Fräse", is_simulated=False)
_ROUTER = MachineIdentity("Router", is_simulated=False)
_ORIGIN = Origin("0.15.0-a1b2c3d4", "Fräse", "mill")
_PROOF = Proof("2026-12-30T10:00:00+00:00", "AB", "gesehen", {"terminal": "in0"})


def _parameters(**changes: float) -> str:
    values = {str(number): 0.0 for number in (*range(5161, 5170), *range(5210, 5400))}
    values |= {name.removeprefix("p"): value for name, value in changes.items()}
    return "".join(f"{number}\t{value:.6f}\n" for number, value in values.items())


class Computer:
    """Der Datenordner eines Rechners."""

    def __init__(self, root: Path) -> None:
        self.root = root
        for area in ("machines", "profiles", "programs", "log"):
            (root / area).mkdir(parents=True)

    def machine(self, identity: MachineIdentity = _MILL) -> Path:
        return folder_of(identity, self.root)

    def set_up(
        self, identity: MachineIdentity = _MILL, *, x: float = 12.5, proven: bool = True
    ) -> Computer:
        folder = self.machine(identity)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "xoriancnc.var").write_text(_parameters(p5221=x, p5242=3.0), encoding="ascii")
        known = Known(ZeroPoints({origin_number(1, 0): x}))
        (folder / "xoriancnc.known").write_bytes(known.as_text())
        reference = LengthReference(-20.0, 1, "2026-12-30T10:00:00+00:00", (41.25,))
        notes = Notes("axes", proofs={"estop": _PROOF} if proven else {}, tool_in_spindle=3)
        (folder / "xoriancnc.notes").write_bytes(
            replace(notes, length_reference=reference).as_text()
        )
        ToolTableStore(folder).replace([_tool(1, 41.25)])
        return self

    def write(self, **files: str) -> Computer:
        for name, text in files.items():
            area, _, rest = name.partition("_")
            (self.root / area / rest.replace("_", ".")).write_text(text, encoding="utf-8")
        return self

    def backup(self, custom_hal: Path = Path("/missing"), origin: Origin = _ORIGIN) -> bytes:
        target = io.BytesIO()
        write_backup(self.root, target, origin, custom_hal)
        return target.getvalue()

    def check(self, content: bytes, custom_hal: Path = Path("/missing")) -> Restoration:
        return unpack(
            io.BytesIO(content), self.root, "mill", self.machine().name, custom_hal=custom_hal
        )

    def restore(self, content: bytes) -> Restoration:
        restoration = self.check(content)
        decide(self.root, _ORIGIN, restoration.plan_id)
        assert finish_restore(self.root) is not None
        return restoration

    def notes(self, identity: MachineIdentity = _MILL) -> Notes:
        notes = Notes.from_text((self.machine(identity) / "xoriancnc.notes").read_bytes())
        assert notes is not None
        return notes


def _tool(number: int, length: float) -> dict[str, object]:
    return {
        "tool": number,
        "pocket": number,
        "type": "end_mill",
        "length_mm": length,
        "diameter_mm": 6.0,
        "comment": "",
    }


@pytest.fixture
def old(tmp_path: Path) -> Computer:
    """Der Rechner, von dem die Sicherung stammt."""
    computer = Computer(tmp_path / "old").set_up()
    return computer.write(
        profiles_mill_toml="a = 1\n", programs_part_ngc="M2\n", log_2026_12_jsonl="{}\n"
    )


@pytest.fixture
def new(tmp_path: Path) -> Computer:
    """Ein frischer Rechner."""
    return Computer(tmp_path / "new")


def _names(content: bytes) -> list[str]:
    with tarfile.open(fileobj=io.BytesIO(content)) as archive:
        return archive.getnames()


# ---- Sichern -------------------------------------------------------------------------------------


def test_a_backup_holds_what_somebody_has_set_up(old: Computer, tmp_path: Path) -> None:
    hal = tmp_path / "custom.hal"
    hal.write_text("net bremse\n", encoding="utf-8")
    for waste in ("profiles/.mill.toml.x.tmp", "machines/x.saving", "programs/y.new"):
        (old.root / waste).write_text("", encoding="utf-8")
    (old.machine() / "xoriancnc.open").touch()
    for other in ("access", "runtime", "backups", "restore"):
        (old.root / other).mkdir()
        (old.root / other / "secret").touch()

    content = old.backup(hal)

    folder = f"machines/{old.machine().name}"
    assert sorted(_names(content)) == sorted(
        [
            *(f"{folder}/xoriancnc.{end}" for end in ("known", "notes", "tools.json", "var")),
            *("etc/custom.hal", "log/2026.12.jsonl", "manifest.json"),
            *("profiles/mill.toml", "programs/part.ngc"),
        ]
    )
    assert _names(content)[-1] == "manifest.json"
    with tarfile.open(fileobj=io.BytesIO(content)) as archive:
        file = archive.extractfile("manifest.json")
        assert file is not None
        manifest = json.loads(file.read())
    ApiSchemaValidator().validate_backup_manifest(manifest)
    assert manifest["machine"] == "Fräse"


def test_the_name_says_which_machine_and_when() -> None:
    at = datetime(2027, 1, 2, 15, 4, 5)
    assert backup_name("Große Fräse / 2", at) == "Grosse-Fraese-2-2027-01-02-150405" + (
        ".xoriancnc.tar.gz"
    )
    assert backup_name("ß", at).startswith("ss-")
    assert backup_name("?", at).startswith("maschine-")


def test_a_file_that_grows_meanwhile_does_no_harm(
    old: Computer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Das Protokoll schreibt weiter, während jemand sichert."""
    log = old.root / "log" / "2026.12.jsonl"
    fstat = os.fstat

    def growing(descriptor: int) -> os.stat_result:
        found = fstat(descriptor)
        with log.open("a", encoding="utf-8") as file:
            file.write('{"x": 1}\n')
        return found

    monkeypatch.setattr(backup.os, "fstat", growing)
    content = old.backup()
    monkeypatch.undo()

    assert old.check(content).changes == ()


# ---- Prüfen --------------------------------------------------------------------------------------


def test_on_a_new_computer_everything_comes_back(old: Computer, new: Computer) -> None:
    """Die Platte ist kaputt, der Rechner neu. Danach ist alles wie am Tag der Sicherung."""
    restoration = new.restore(old.backup())

    for area in ("profiles", "programs", "log"):
        assert _texts(new.root / area) == _texts(old.root / area)
    for file in ("xoriancnc.var", "xoriancnc.known", "xoriancnc.tools.json"):
        assert (new.machine() / file).read_bytes() == (old.machine() / file).read_bytes()
    assert restoration.proofs == "taken_over"
    assert new.notes() == replace(old.notes(), is_restored=True)
    assert not (new.root / "restore").exists()


def _texts(folder: Path) -> dict[str, str]:
    return {path.name: path.read_text("utf-8") for path in folder.iterdir()}


def test_before_anything_changes_everybody_sees_what_will(old: Computer, new: Computer) -> None:
    content = old.backup()
    new.set_up(x=99.0).write(
        profiles_mill_toml="a = 2\n", profiles_try_toml="b\n", programs_other_ngc="M2\n"
    )
    ToolTableStore(new.machine()).replace([_tool(1, 40.0), _tool(5, 1.0)])
    before = fingerprint(new.root)

    restoration = new.check(content)

    assert restoration.changes == (
        Change("profiles", (), ("mill",), ("try",)),
        Change("programs", ("part.ngc",), (), ("other.ngc",)),
        Change("zero_points", (), ("G54",), ()),
        Change("tools", (), ("T1",), ("T5",)),
    )
    assert (restoration.is_this_machine, restoration.proofs) == (True, "kept")
    assert restoration.machine == "Fräse"
    assert fingerprint(new.root) == before
    ApiSchemaValidator().validate_restore_plan(restoration.as_document())
    text = "\n".join(told(restoration))
    for part in ("„Fräse“", "Profile: anders mill; danach weg try.", "Nullpunkte: anders G54."):
        assert part in text


def test_what_is_the_same_is_no_change(old: Computer) -> None:
    restoration = old.check(old.backup())

    assert restoration.changes == ()
    assert "schon genau so" in "\n".join(told(restoration))


def test_another_machine_is_named(old: Computer, new: Computer) -> None:
    new.set_up()
    old.set_up(_ROUTER, x=5.0, proven=False)

    (zero, tools) = new.check(old.backup()).changes[2:]

    assert zero.new == ("G54 (router)", "G55 (router)")
    assert tools.new == ("T1 (router)",)


# ---- Was gilt danach? ----------------------------------------------------------------------------


def test_the_proofs_of_today_stay(old: Computer, new: Computer) -> None:
    """# SAFETY: Nachweise sagen, wie die Maschine verdrahtet ist, und nicht, wie sie es war. Nach
    dem Umbau vom Dezember gälte sonst der Endschalter vom November als geprüft."""
    content = old.backup()
    today = replace(_PROOF, at="2027-01-02T08:00:00+00:00", basis={"terminal": "in7"})
    new.set_up()
    notes = replace(new.notes(), proofs={"limit_x": today})
    (new.machine() / "xoriancnc.notes").write_bytes(notes.as_text())

    assert new.restore(content).proofs == "kept"

    assert dict(new.notes().proofs) == {"limit_x": today}


def test_another_machine_never_gets_proofs_from_a_file(old: Computer, new: Computer) -> None:
    """# SAFETY: Jemand richtet die zweite Fräse aus der Sicherung der ersten ein. An ihr hat noch
    niemand einen Not-Aus gedrückt."""
    new.set_up(_ROUTER)

    restoration = new.restore(old.backup())

    assert restoration.proofs == "missing"
    assert not new.notes().proofs
    assert "neu in Betrieb zu nehmen" in "\n".join(told(restoration))


def test_every_restored_zero_point_is_asked_about(
    old: Computer, new: Computer, tmp_path: Path
) -> None:
    """# SAFETY: Sie kann Wochen alt sein. Seither hat jemand ein anderes Teil gespannt."""
    new.restore(old.backup())
    stored = new.machine() / "xoriancnc.var"

    def start() -> ParameterFile:
        file = ParameterFile(stored, tmp_path, measured_with="axes")
        place = tmp_path / "place"
        place.mkdir(exist_ok=True)
        (place / stored.name).write_bytes(file.prepare())
        file.open(place)
        file.control_is_ready()
        return file

    first = start()
    assert set(first.zero_points.known.why.values()) == {"restored"}
    assert first.notes.now.length_reference is None
    first.close()
    assert not new.notes().is_restored
    # Die Frage bleibt, bis jemand sie beantwortet.
    second = start()
    assert set(second.zero_points.known.why.values()) == {"restored"}
    second.close()


def test_an_old_copy_in_memory_does_not_win(
    old: Computer, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """# SAFETY: Nach einem Absturz des Service liegen die letzten Nullpunkte noch im Speicher, und
    beim nächsten Start gelten sie als die neueren."""
    content = old.backup()
    old.set_up(x=77.0)
    memory = folder_in_memory(old.machine() / "xoriancnc.var")
    memory.mkdir(exist_ok=True)
    (memory / "xoriancnc.var.valid").write_text(_parameters(p5221=77.0), encoding="ascii")

    old.restore(content)

    assert not memory.exists()


def test_a_renamed_machine_keeps_both_names(old: Computer, new: Computer) -> None:
    give_another_name(_MILL, MachineIdentity("Neu", is_simulated=False), old.root)
    links = [path for path in (old.root / "machines").iterdir() if path.is_symlink()]
    assert len(links) == 1

    new.restore(old.backup())

    restored = new.root / "machines" / links[0].name
    assert restored.is_symlink()
    assert restored.resolve() == new.machine()


def test_the_log_of_today_stays(old: Computer, new: Computer) -> None:
    content = old.backup()
    new.write(log_2026_12_jsonl="heute\n", log_2027_01_jsonl="neu\n")

    new.restore(content)

    assert _texts(new.root / "log") == {"2026.12.jsonl": "heute\n", "2027.01.jsonl": "neu\n"}


def test_what_was_there_before_is_kept_and_can_come_back(old: Computer, new: Computer) -> None:
    new.set_up(x=99.0).write(profiles_mill_toml="a = 2\n")
    before = _texts(new.root / "profiles")
    restoration = new.check(old.backup())

    kept = decide(new.root, _ORIGIN, restoration.plan_id)
    note = finish_restore(new.root)

    assert note is not None and note["kept_as"] == str(kept)
    assert note["created_at"] == restoration.created_at
    assert _texts(new.root / "profiles") != before
    new.restore(kept.read_bytes())
    assert _texts(new.root / "profiles") == before


def test_only_the_last_ones_are_kept(old: Computer) -> None:
    for number in range(8):
        path = backup.keep_backup(old.root, replace(_ORIGIN, machine=f"Nummer {number}"))
        os.utime(path, (number, number))

    kept = sorted(path.name[:8] for path in (old.root / "backups").iterdir())
    assert kept == [f"Nummer-{number}" for number in range(3, 8)]


# ---- Was nie gelten darf -------------------------------------------------------------------------


def _with(content: bytes, change: Callable[[tarfile.TarFile], None] | None, cut: int = 0) -> bytes:
    """Schreibe die Sicherung noch einmal, mit etwas dazwischen, und behalte ihr Verzeichnis."""
    target = io.BytesIO()
    with (
        tarfile.open(fileobj=io.BytesIO(content)) as source,
        tarfile.open(fileobj=target, mode="w:gz") as archive,
    ):
        entries = source.getmembers()
        for entry in entries[: len(entries) - 1 - cut]:
            archive.addfile(entry, source.extractfile(entry) if entry.isreg() else None)
        if change is not None:
            change(archive)
        archive.addfile(entries[-1], source.extractfile(entries[-1]))
    return target.getvalue()


def _entry(name: str, text: bytes = b"x", link: str | None = None) -> Callable[..., None]:
    def add(archive: tarfile.TarFile) -> None:
        entry = tarfile.TarInfo(name)
        if link is not None:
            entry.type, entry.linkname = tarfile.SYMTYPE, link
            archive.addfile(entry)
        else:
            entry.size = len(text)
            archive.addfile(entry, io.BytesIO(text))

    return add


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (_entry("../../outside"), "gehört nicht"),
        (_entry("/etc/passwd"), "gehört nicht"),
        (_entry("programs/../../outside"), "hinaus"),
        (_entry("access/key.json"), "gehört nicht"),
        (_entry("profiles"), "gehört nicht"),
        (_entry("machines/x", link="../.."), "hinaus"),
        (_entry("machines/x", link=".."), "hinaus"),
        (_entry("machines/x/y", link="z"), "hinaus"),
        (_entry("profiles/x", link="mill.toml"), "hinaus"),
        (_entry("programs/part.ngc", b"G0 Z-99\n"), "zweimal"),
        (_entry("programs/extra.ngc"), "Prüfsummen"),
    ],
)
def test_nothing_in_it_leads_out_or_is_unlisted(
    old: Computer, new: Computer, change: Callable[..., None], says: str
) -> None:
    """# SAFETY: Die Datei kommt von außen, vielleicht von einem fremden Stick."""
    with pytest.raises(BackupError, match=says):
        new.check(_with(old.backup(), change))

    assert not (new.root / "restore").exists()
    assert not list(new.root.parent.glob("outside*"))


def test_nobody_writes_through_a_link(old: Computer, new: Computer, tmp_path: Path) -> None:
    """Erst ein Verweis, dann eine Datei dahinter: Sie landete im Ordner einer anderen Maschine."""

    def both(archive: tarfile.TarFile) -> None:
        _entry("machines/a", link="b")(archive)
        _entry("machines/a")(archive)

    with pytest.raises(BackupError):
        new.check(_with(old.backup(), both))


@pytest.mark.parametrize(
    ("damage", "says"),
    [
        (lambda content: content[: len(content) // 2], "vollständig"),
        (lambda content: _with(content, None, cut=1), "Prüfsummen"),
        (lambda _content: b"", "vollständig"),
        (lambda _content: b"irgendein Text", "vollständig"),
    ],
)
def test_half_a_backup_is_none(
    old: Computer, new: Computer, damage: Callable[[bytes], bytes], says: str
) -> None:
    """Der Stick kam zu früh heraus."""
    with pytest.raises(BackupError, match=says):
        new.check(damage(old.backup()))
    assert not (new.root / "restore").exists()


def test_a_backup_without_its_list_is_incomplete(old: Computer, new: Computer) -> None:
    target = io.BytesIO()
    with (
        tarfile.open(fileobj=io.BytesIO(old.backup())) as source,
        tarfile.open(fileobj=target, mode="w:gz") as archive,
    ):
        for entry in source.getmembers()[:-1]:
            archive.addfile(entry, source.extractfile(entry))

    with pytest.raises(BackupError, match="nicht vollständig"):
        new.check(target.getvalue())


def test_a_changed_file_makes_the_whole_backup_worthless(old: Computer, new: Computer) -> None:
    """# SAFETY: Ein Stick gibt manchmal etwas anderes zurück, und das Archiv merkt es nicht."""
    target = io.BytesIO()
    with (
        tarfile.open(fileobj=io.BytesIO(old.backup())) as source,
        tarfile.open(fileobj=target, mode="w:gz") as archive,
    ):
        for entry in source.getmembers():
            text = source.extractfile(entry).read()  # type: ignore[union-attr]
            if entry.name == "programs/part.ngc":
                text = b"M3\n"
            archive.addfile(entry, io.BytesIO(text))

    with pytest.raises(BackupError, match="beschädigt"):
        new.check(target.getvalue())


def test_nothing_comes_after_the_list(old: Computer, new: Computer) -> None:
    target = io.BytesIO()
    with (
        tarfile.open(fileobj=io.BytesIO(old.backup())) as source,
        tarfile.open(fileobj=target, mode="w:gz") as archive,
    ):
        for entry in source.getmembers():
            archive.addfile(entry, source.extractfile(entry))
        _entry("programs/late.ngc")(archive)

    with pytest.raises(BackupError, match="steht noch etwas"):
        new.check(target.getvalue())


@pytest.mark.parametrize(
    ("limit", "value"), [("_LARGEST_UNPACKED_BYTES", 100), ("_MOST_ENTRIES", 3)]
)
def test_a_backup_never_fills_the_disk(
    old: Computer, new: Computer, monkeypatch: pytest.MonkeyPatch, limit: str, value: int
) -> None:
    """Gepackt ist sie klein, ausgepackt vielleicht nicht."""
    content = old.backup()
    monkeypatch.setattr(backup, limit, value)

    with pytest.raises(BackupError, match="zu groß"):
        new.check(content)

    assert not (new.root / "restore").exists()


def test_a_backup_of_a_newer_version_is_refused(
    old: Computer, new: Computer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """# SAFETY: Was die ältere Version nicht versteht, ließe sie still weg."""
    monkeypatch.setattr(backup, "DATA_FORMAT", 2)
    content = old.backup()
    monkeypatch.undo()

    with pytest.raises(BackupError, match="neueren Version") as raised:
        new.check(content)
    assert raised.value.reason == "not_available"


def test_what_has_changed_since_the_check_counts(old: Computer, new: Computer) -> None:
    """# SAFETY: Gezeigt war etwas anderes, als jetzt verloren ginge."""
    restoration = new.check(old.backup())
    with pytest.raises(BackupError) as another:
        decide(new.root, _ORIGIN, "ein anderer Plan")
    new.write(programs_late_ngc="M2\n")
    with pytest.raises(BackupError) as changed:
        decide(new.root, _ORIGIN, restoration.plan_id)

    assert another.value.reason == changed.value.reason == "check_outdated"
    assert finish_restore(new.root) is None
    assert (new.root / "programs" / "late.ngc").exists()


def test_without_a_copy_of_today_nothing_is_replaced(
    old: Computer, new: Computer, monkeypatch: pytest.MonkeyPatch
) -> None:
    new.write(programs_late_ngc="M2\n")
    restoration = new.check(old.backup())

    def full(*_arguments: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(backup, "write_backup", full)
    with pytest.raises(BackupError, match="Die Festplatte ist voll"):
        decide(new.root, _ORIGIN, restoration.plan_id)

    assert finish_restore(new.root) is None
    assert (new.root / "programs" / "late.ngc").exists()


def test_only_checked_is_not_decided(old: Computer, new: Computer) -> None:
    new.check(old.backup())

    assert finish_restore(new.root) is None

    assert not (new.root / "profiles" / "mill.toml").exists()
    assert not (new.root / "restore").exists()


# ---- Stromausfall --------------------------------------------------------------------------------


class _PowerFailure(BaseException):
    """Der Rechner ist aus."""


@pytest.mark.parametrize("step", range(1, 30))
def test_a_power_failure_never_leaves_a_mixture(
    old: Computer, new: Computer, monkeypatch: pytest.MonkeyPatch, step: int
) -> None:
    """# SAFETY: Alte Nullpunkte zum neuen Profil wären ein Crash. Nach dem Einschalten gilt ganz
    das Alte oder ganz das Neue."""
    new.set_up(x=99.0).write(profiles_mill_toml="a = 2\n", programs_mine_ngc="M2\n")
    restoration = new.check(old.backup())
    decide(new.root, _ORIGIN, restoration.plan_id)
    left = [step]

    def counted(work: Callable[..., object]) -> Callable[..., object]:
        def do(*arguments: object, **options: object) -> object:
            left[0] -= 1
            if left[0] == 0:
                raise _PowerFailure
            return work(*arguments, **options)

        return do

    with monkeypatch.context() as patch:
        for owner, name in (
            (Path, "rename"),
            (Path, "mkdir"),
            (Path, "unlink"),
            (backup, "sync_directory"),
            (backup.shutil, "rmtree"),
        ):
            patch.setattr(owner, name, counted(getattr(owner, name)))
        with suppress(_PowerFailure):
            finish_restore(new.root)
    finish_restore(new.root)

    assert _texts(new.root / "profiles") == {"mill.toml": "a = 1\n"}
    assert _texts(new.root / "programs") == {"part.ngc": "M2\n"}
    assert (new.machine() / "xoriancnc.var").read_text("ascii") == _parameters(
        p5221=12.5, p5242=3.0
    )
    assert new.notes().is_restored
    assert not (new.root / "restore").exists()


# ---- Auf der Kommandozeile -----------------------------------------------------------------------


def test_even_a_broken_profile_can_be_saved(tmp_path: Path) -> None:
    root = tmp_path / "profiles"
    root.mkdir()
    store = ProfileStore(root, program_file=tmp_path / "sim.toml")
    assert stored_origin(store, "0.15.0") == (Origin("0.15.0", "", None), None)
