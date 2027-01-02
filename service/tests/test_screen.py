"""Wonach das Fenster am Rechner entscheidet. Das Fenster selbst prüft ``tools/screen_check.py``."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from screen.rules import (
    WAYS_TO_DRAW,
    DrawingMemory,
    Patience,
    belongs_to,
    is_empty,
    target_in,
    waiting_page,
)

from api.access_key import write_start_page

OWN = "http://127.0.0.1:8400/#key=Ab-9_z"


def test_the_window_finds_the_address_the_service_left(tmp_path: Path) -> None:
    page = write_start_page(tmp_path, "http://127.0.0.1:8400", "Ab-9_z")

    assert target_in(page.read_text("utf-8")) == OWN


@pytest.mark.parametrize(
    "text",
    [
        "",
        "<html>",
        'content="0; url=http://example.com/#key=abc"',
        'content="0; url=https://127.0.0.1:8400/#key=abc"',
        'content="0; url=http://127.0.0.1:8400/"',
    ],
)
def test_any_other_page_leads_nowhere(text: str) -> None:
    assert target_in(text) is None


@pytest.mark.parametrize(
    ("address", "belongs"),
    [
        ("http://127.0.0.1:8400/", True),
        ("http://127.0.0.1:8400/werkzeuge?x=1#y", True),
        ("http://127.0.0.1:8401/", False),
        ("https://127.0.0.1:8400/", False),
        ("http://127.0.0.1.example.com:8400/", False),
        ("http://127.0.0.1:8400@example.com/", False),
        ("http://127.0.0.1:99999/", False),
        ("file:///etc/passwd", False),
        ("", False),
    ],
)
def test_the_window_goes_nowhere_else(address: str, belongs: bool) -> None:
    assert belongs_to(address, OWN) is belongs


def _picture(*colours: tuple[int, int, int], width: int = 40, height: int = 30) -> bytes:
    points = [colours[index % len(colours)] for index in range(width * height)]
    return f"P6\n{width} {height}\n255\n".encode() + bytes(
        part for point in points for part in point
    )


def test_an_empty_screen_is_noticed() -> None:
    """SAFETY: Die Seite meldete „geladen“, und der Bildschirm blieb leer."""
    grey = [(number, number, number) for number in range(200)]

    assert is_empty(_picture((16, 22, 28))) is True
    assert is_empty(_picture(*grey[:12])) is True, "Das ist nur der Mauszeiger."
    assert is_empty(_picture(*grey)) is False


@pytest.mark.parametrize(
    "broken", [b"", b"P6\n", b"P6\n40 30\n255\n", _picture((1, 2, 3))[:-1], b"\x89PNG"]
)
def test_half_a_picture_says_nothing(broken: bytes) -> None:
    """Sonst begänne das Fenster von vorn, nur weil einmal kein Bild zustande kam."""
    assert is_empty(broken) is None


# ---- Die Art zu zeichnen -----------------------------------------------------------------------


def test_the_best_way_is_tried_first_and_kept(tmp_path: Path) -> None:
    memory = DrawingMemory.read(tmp_path / "drawing.json", "Rechner")
    assert memory.best == "accelerated"

    memory.note("accelerated", page=True, preview=True)

    assert DrawingMemory.read(tmp_path / "drawing.json", "Rechner").seen == memory.seen
    assert memory.best == "accelerated"


def test_a_way_without_a_picture_is_not_used_again(tmp_path: Path) -> None:
    """Ohne 3D-Karte gilt: Erst die nächste Art zeigt alles."""
    memory = DrawingMemory.read(tmp_path / "drawing.json", "Rechner")
    memory.note("accelerated", page=True, preview=False)
    assert memory.best == "mixed"
    memory.note("mixed", page=False, preview=False)
    assert memory.best == "plain"
    memory.note("plain", page=True, preview=False)

    # Jede hat ihren Mangel. SAFETY: Dann zählt die Seite, denn auf ihr steht „Stopp“.
    assert DrawingMemory.read(tmp_path / "drawing.json", "Rechner").best == "accelerated"


def test_another_computer_or_browser_is_tried_anew(tmp_path: Path) -> None:
    memory = DrawingMemory.read(tmp_path / "drawing.json", "Rechner")
    memory.note("accelerated", page=False, preview=False)

    assert DrawingMemory.read(tmp_path / "drawing.json", "mit neuer Karte").best == "accelerated"


def test_if_nothing_works_it_begins_anew(tmp_path: Path) -> None:
    memory = DrawingMemory.read(tmp_path / "drawing.json", "Rechner")
    for way in WAYS_TO_DRAW:
        memory.note(way, page=False, preview=False)

    memory.forget()
    memory.forget()

    assert memory.best == "accelerated"
    assert DrawingMemory.read(tmp_path / "drawing.json", "Rechner").best == "accelerated"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "[]",
        "null",
        '{"computer": "Rechner"}',
        '{"computer": "Rechner", "seen": 5}',
        '{"computer": "Rechner", "seen": {"mixed": 1}}',
    ],
)
def test_a_memory_that_nobody_can_read_is_none(tmp_path: Path, text: str) -> None:
    (tmp_path / "drawing.json").write_text(text, encoding="utf-8")

    assert DrawingMemory.read(tmp_path / "drawing.json", "Rechner").seen == {}


def test_a_way_from_another_version_is_ignored(tmp_path: Path) -> None:
    document = {"computer": "Rechner", "seen": {"von früher": [True, True], "mixed": [True, True]}}
    (tmp_path / "drawing.json").write_text(json.dumps(document), encoding="utf-8")

    assert set(DrawingMemory.read(tmp_path / "drawing.json", "Rechner").seen) == {"mixed"}


def test_without_a_place_to_write_it_still_goes_on(tmp_path: Path) -> None:
    memory = DrawingMemory.read(tmp_path / "gibt es nicht" / "drawing.json", "Rechner")

    memory.note("accelerated", page=False, preview=False)
    assert memory.best == "mixed"
    memory.forget()
    assert memory.best == "accelerated"


# ---- Geduld ------------------------------------------------------------------------------------


def test_a_silent_page_is_noticed_after_five_seconds() -> None:
    patience = Patience(5.0)
    patience.begin(100.0)
    patience.heard(103.0)

    assert not patience.is_over(108.0)
    assert patience.is_over(108.1)


def test_a_slow_computer_gets_to_the_end_at_some_point() -> None:
    """Sonst lüde er die Seite immer wieder neu, und niemand sähe je „Stopp“."""
    patience, now, needs = Patience(5.0), 0.0, 33.0

    def is_drawn_in_time() -> bool:
        nonlocal now
        began = now
        patience.begin(now)
        while now < began + needs:
            now += 1.0
            if patience.is_over(now):
                return False
        return True

    assert [is_drawn_in_time() for _ in range(5)] == [False, False, False, True, True]


def test_the_patience_has_an_end_and_shrinks_again() -> None:
    """SAFETY: Eine eingefrorene Seite darf „Stopp“ nicht minutenlang verdecken."""
    patience = Patience(5.0)
    now = 0.0
    for _ in range(20):
        patience.begin(now)
        now += 61.0
        assert patience.is_over(now)
    patience.begin(now)
    assert not patience.is_over(now + 60.0)

    patience.heard(now + 60.1)

    assert patience.is_over(now + 65.2)


# ---- Warten ------------------------------------------------------------------------------------


def test_the_waiting_page_never_promises_a_stop() -> None:
    """SAFETY: Ohne Service hält kein Knopf die Maschine an. Das muss dastehen."""
    for is_long in (False, True):
        page = waiting_page(is_long=is_long)
        assert "Anhalten lässt sich die Maschine von hier aus gerade nicht." in page
        assert "Not-Aus" in page
        assert "<button" not in page
        assert "%" not in page.replace("100%", "")
        assert ("sudo xoriancnc status" in page) is is_long


@pytest.mark.parametrize(
    ("size", "red", "expected"),
    [
        ((1280, 800), None, False),
        ((1280, 800), (1150, 8, 1272, 70), True),
        ((1920, 1080), (1720, 8, 1912, 90), True),
        # Eine rote Meldung oder ein roter Rand ist kein „Stopp“.
        ((1280, 800), (300, 8, 900, 70), False),
        ((1280, 800), (1120, 0, 1280, 20), False),
    ],
)
def test_the_check_on_a_fresh_computer_knows_the_stop_key(
    size: tuple[int, int],
    red: tuple[int, int, int, int] | None,
    expected: bool,
    repository_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SAFETY: Ein leerer Bildschirm darf die Prüfung in der virtuellen Maschine nie bestehen."""
    name, (width, height) = "installation_check", size
    spec = importlib.util.spec_from_file_location(name, repository_root / f"tools/{name}.py")
    assert spec is not None and spec.loader is not None
    check = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, check)
    spec.loader.exec_module(check)
    picture = bytearray(b"\xf0\xf2\xf4" * (width * height))
    if red is not None:
        left, top, right, bottom = red
        for row in range(top, bottom):
            start = 3 * (row * width + left)
            picture[start : start + 3 * (right - left)] = b"\xc8\x10\x20" * (right - left)

    assert check.shows_stop(b"P6\n%d %d\n255\n" % size + picture) is expected
    assert not check.shows_stop(b"")
