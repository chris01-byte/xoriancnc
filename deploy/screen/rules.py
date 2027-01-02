"""Wonach das Fenster am Rechner der Maschine entscheidet, ohne Qt, damit es sich testen lässt.

SAFETY: Without this window there is no „Stopp“ at the machine. It must come back by itself from
everything, and it must notice if nothing is to be seen although the page says it has loaded.
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final
from urllib.parse import urlsplit

_TARGET: Final = re.compile(r'content="0; url=(http://127\.0\.0\.1:\d{1,5}/#key=[\w-]+)"')
_PPM: Final = re.compile(rb"P6\s(\d{1,5})\s(\d{1,5})\s255\s")
_EMPTY_BELOW_COLOURS: Final = 24
"""So wenige Farben hat kein Bild der Oberfläche, auch nicht mit einem Dialog davor. Der Mauszeiger
allein bringt schon ein paar mit."""

WAYS_TO_DRAW: Final[Mapping[str, str]] = {
    # Alles mit der Grafikkarte, so wie es ein Browser von sich aus tut.
    "accelerated": "",
    # Die Seite zeichnet der Prozessor, und nur die 3D-Vorschau benutzt die Grafik. Ausprobiert
    # ohne Grafikkarte: Mit „--ignore-gpu-blocklist“ allein blieb der Bildschirm leer.
    "mixed": "--ignore-gpu-blocklist --disable-gpu-compositing",
    "plain": "--disable-gpu",
}
"""Arten zu zeichnen und was der Browser dazu hören muss, die beste zuerst."""


@dataclass
class DrawingMemory:
    """Welche Art zu zeichnen auf diesem Rechner geht.

    Ob eine geht, zeigt sich erst, wenn sie etwas gezeichnet hat. Das Ergebnis gilt, bis sich am
    Rechner oder am Browser etwas ändert (``computer``).
    """

    file: Path
    computer: str
    seen: dict[str, tuple[bool, bool]] = field(default_factory=dict)
    """Je Art: War die Seite zu sehen, und gab es eine 3D-Vorschau?"""

    @classmethod
    def read(cls, file: Path, computer: str) -> DrawingMemory:
        """Lies, was zuletzt ging."""
        with suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
            document = json.loads(file.read_text(encoding="utf-8"))
            if document["computer"] == computer:
                seen = {
                    str(way): (bool(page), bool(preview))
                    for way, (page, preview) in document["seen"].items()
                    if way in WAYS_TO_DRAW
                }
                return cls(file, computer, seen)
        return cls(file, computer)

    def note(self, way: str, *, page: bool, preview: bool) -> None:
        """Halte fest, was zu sehen war. Lässt es sich nicht schreiben, gilt es bis zum Ende."""
        self.seen[way] = page, preview
        document = {"computer": self.computer, "seen": self.seen}
        with suppress(OSError):
            self.file.write_text(json.dumps(document), encoding="utf-8")

    def forget(self) -> None:
        """Nichts ging. Dann beginnt es von vorn, statt beim Schlechtesten zu bleiben."""
        self.seen.clear()
        with suppress(OSError):
            self.file.unlink(missing_ok=True)

    @property
    def best(self) -> str:
        """Nenne, womit jetzt zu zeichnen ist.

        Die erste, mit der alles zu sehen war, sonst die nächste, die noch niemand versucht hat.
        Hat jede ihren Mangel, zählt vor allem die Seite: Auf ihr steht „Stopp“.
        """
        for way in WAYS_TO_DRAW:
            if self.seen.get(way, (True, True)) == (True, True):
                return way
        return max(WAYS_TO_DRAW, key=lambda way: self.seen[way])


def is_empty(picture: bytes) -> bool | None:
    """Melde, ob auf einem Bild (PPM, drei Byte je Punkt) nichts zu sehen ist. ``None``: Es ist gar
    keines."""
    head = _PPM.match(picture)
    if head is None or len(picture) - head.end() != int(head[1]) * int(head[2]) * 3:
        return None
    points = picture[head.end() :]
    colours = set(zip(points[::3], points[1::3], points[2::3], strict=True))
    return len(colours) < _EMPTY_BELOW_COLOURS


def target_in(start_page: str) -> str | None:
    """Lies aus der Startseite des Service die Adresse mit dem Zugangsschlüssel."""
    found = _TARGET.search(start_page)
    return html.unescape(found[1]) if found is not None else None


def belongs_to(address: str, target: str) -> bool:
    """Melde, ob diese Adresse zur eigenen Oberfläche gehört. Nichts anderes öffnet das Fenster."""
    wanted, own = urlsplit(address), urlsplit(target)
    try:
        return (wanted.scheme, wanted.hostname, wanted.port) == (own.scheme, own.hostname, own.port)
    except ValueError:
        return False


@dataclass
class Patience:
    """Wie lange eine Seite schweigen darf, bevor sie als eingefroren gilt.

    Nach jedem Neuladen deshalb doppelt so lange. Sonst käme ein langsamer Rechner nie ans Ende: Er
    lädt die Seite, und während sie das erste Mal zeichnet, antwortet sie nicht.
    """

    at_first_seconds: float
    at_most_seconds: float = 60.0
    calm_after_seconds: float = 60.0
    """Hat sie so lange geantwortet, gilt wieder das Erste."""
    _limit: float = 0.0
    _heard_at: float = 0.0
    _began_at: float = 0.0

    def begin(self, now: float) -> None:
        """Sie lädt. Ab hier zählt es."""
        self._limit = max(self._limit, self.at_first_seconds)
        self._heard_at = self._began_at = now

    def heard(self, now: float) -> None:
        """Sie hat geantwortet."""
        self._heard_at = now
        if now - self._began_at > self.calm_after_seconds:
            self._limit = self.at_first_seconds

    def is_over(self, now: float) -> bool:
        """Melde, ob sie zu lange schweigt. Dann bekommt sie beim nächsten Mal mehr Zeit."""
        if now - self._heard_at <= self._limit:
            return False
        self._limit = min(2 * self._limit, self.at_most_seconds)
        return True


_WAITING: Final = """<!doctype html><html lang="de"><meta charset="utf-8"><title>XorianCNC</title>
<style>
html{height:100%%;background:#10161c;color:#e8edf1;font:28px/1.5 sans-serif}
body{box-sizing:border-box;min-height:100%%;margin:0;padding:8vh 10vw;display:flex;
flex-direction:column;justify-content:center}
h1{font-size:44px;margin:0 0 1em}p{margin:0 0 1em;max-width:34em}
strong{color:#ffd24a}small{color:#9fb0bd;font-size:22px}
</style><h1>%(title)s</h1><p>%(text)s</p>
<p><strong>Anhalten lässt sich die Maschine von hier aus gerade nicht.</strong>
Im Notfall hält nur der Not-Aus sie an.</p>%(more)s</html>"""

_MORE: Final = (
    "<p><small>Das dauert ungewöhnlich lange. Mit Strg+Alt+F2 kommt ein Textbildschirm. Dort "
    "anmelden und eingeben: sudo xoriancnc status</small></p>"
)


def waiting_page(*, is_long: bool) -> str:
    """Baue die Seite, die zu sehen ist, solange der Service nicht antwortet."""
    return _WAITING % {
        "title": "Die Steuerung ist noch nicht zu erreichen",
        "text": "Das Fenster versucht es von selbst weiter. Nach dem Einschalten und bei einem "
        "Update dauert es bis zu zwei Minuten.",
        "more": _MORE if is_long else "",
    }
