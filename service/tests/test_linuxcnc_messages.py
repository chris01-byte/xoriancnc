"""Übersetzte Meldungen von LinuxCNC."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from core.linuxcnc_messages import KNOWN_MESSAGES, in_german, why_no_start, with_original


@pytest.mark.parametrize(
    ("text", "german"),
    [
        (
            "joint 0 following error",
            "Schleppfehler: Achse X ist der Vorgabe nicht schnell genug gefolgt.",
        ),
        ("joint 2 on limit switch error", "Endschalter an Achse Z ausgelöst."),
        ("joint 7 amplifier fault", "Der Antrieb der Achse mit der Nummer 7 meldet eine Störung."),
        (
            "Exceeded NEGATIVE soft limit (-120.50000) on joint 2\n",
            "Achse Z steht hinter ihrer Grenze bei -120,5 mm, Richtung minus.",
        ),
        (
            "Linear move on line 12 would exceed X's positive limit",
            "Zeile 12: Die Gerade führte über die Grenze der Achse X hinaus, Richtung plus.",
        ),
        (
            "Circular move on line 3 would exceed joint 1's negative limit",
            "Zeile 3: Der Kreisbogen führte über die Grenze der Achse Y hinaus, Richtung minus.",
        ),
        (
            "Spline move on line 3 would exceed Y's negative limit",
            "Zeile 3: Die Bewegung führte über die Grenze der Achse Y hinaus, Richtung minus.",
        ),
        # Eine MDI-Zeile hat für LinuxCNC die Nummer 0.
        ("Linear move on line 0 would exceed Z's positive limit", "MDI-Zeile: Die Gerade führte"),
        # Bis zum Zustand 14 sucht er den Schalter oder fährt von ihm weg (homing.c).
        (
            "j2 end of move in home state 7",
            "Referenzfahrt der Achse Z abgebrochen: Der Referenzschalter kam nicht.",
        ),
        (
            "j2 end of move in home state 5",
            "Referenzfahrt der Achse Z abgebrochen: Der Referenzschalter ging nicht aus.",
        ),
        ("j0 end of move in home state 10", "Referenzfahrt der Achse X abgebrochen: Der Ref"),
        # SAFETY: So etwas schreibt nur ein Programmtext. „Achse Z“ wäre eine Falle.
        ("joint -1 following error", "Schleppfehler: Achse mit der Nummer -1 ist der"),
        ("joint -4 following error", "Schleppfehler: Achse mit der Nummer -4 ist der"),
        ("Bad character 'Q' used", "Unzulässiges Zeichen „Q“."),
        # Ein „ü“ besteht aus zwei Bytes, und LinuxCNC nennt das erste davon als Zahl.
        ("Bad character '\\303' used", "Umlaute und Sonderzeichen gehen nur in Kommentaren."),
        (
            "Home switch inactive before start of backoff move j=1",
            "Referenzfahrt der Achse Y abgebrochen: Der Referenzschalter war schon wieder frei.",
        ),
        ("Unknown m code used: M77", "Den Befehl M77 gibt es nicht."),
        ("Requested tool 9 not found in the tool table", "Werkzeug T9 steht nicht in der "),
        ("Named parameter #<tiefe> not defined", "Der Parameter #<tiefe> hat keinen Wert."),
    ],
)
def test_a_known_message_is_said_in_german(text: str, german: str) -> None:
    translated = in_german(text)

    assert translated is not None
    assert translated.startswith(german)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Bitte Spannung prüfen",
        # Ein Programm kann mit MSG fast dasselbe schreiben. Es zählt nur der ganze Satz.
        "joint 0 following error, bitte prüfen",
        "Achtung: joint 0 following error",
    ],
)
def test_everything_else_stays_as_it_is(text: str) -> None:
    assert in_german(text) is None
    assert with_original(text) == f"LinuxCNC meldet: {text}"


def test_a_broken_translation_never_stops_anything(monkeypatch: pytest.MonkeyPatch) -> None:
    """# SAFETY: Eine MDI-Zeile mit ABORT und so einem Text ließ die ganze Steuerung ausfallen."""
    broken = [(re.compile("(.*)"), "{5:axis}")]
    monkeypatch.setattr("core.linuxcnc_messages._KNOWN", broken)

    assert in_german("joint 0 following error") is None
    assert with_original("joint 0") == "LinuxCNC meldet: joint 0"


def test_a_text_of_one_piece_carries_the_original_wording() -> None:
    assert with_original("Unknown g code used") == (
        "Diesen G-Befehl gibt es nicht. (LinuxCNC: Unknown g code used)"
    )


@pytest.mark.parametrize("wording", KNOWN_MESSAGES)
def test_every_sentence_is_complete(wording: str) -> None:
    values = {"%d": "1", "%ld": "1000000", "%c": "X", "%s": "Linear", "%.5f": "4.50000"}
    values["%03o"] = "303"
    text = re.sub(r"%(\.5f|ld|03o|[dcs])", lambda found: values[found[0]], wording)

    german = in_german(text)

    assert german is not None
    assert re.search(r"[{}%]", german) is None
    assert german.endswith(".")


@pytest.mark.linuxcnc
def test_linuxcnc_still_uses_these_words() -> None:
    """In einer neuen Fassung können sie anders heißen. Dann stünde wieder alles auf Englisch da."""
    folders = ("/usr/bin", "/usr/lib", "/usr/lib/linuxcnc/modules")
    names = re.compile(r"(milltask|rtapi_app|librs274\.so.*|motmod\.so|homemod\.so|tpmod\.so)")
    files = [
        path
        for folder in folders
        for path in Path(folder).glob("*")
        if names.fullmatch(path.name) and path.is_file()
    ]
    installed = b"".join(path.read_bytes() for path in files)

    missing = [wording for wording in KNOWN_MESSAGES if wording.encode() not in installed]

    assert files
    assert missing == []


@pytest.mark.parametrize(
    ("output", "reason"),
    [
        (["./xoriancnc.hal:46: Pin 'hm2_7i76e.0.7i76.0.0.input-00' does not exist"], "24 V"),
        (["x.hal:9: Pin 'hm2_7i95.0.inmux.00.input-03' does not exist"], "Die Firmware der"),
        (["x.hal:9: parameter or pin 'hm2_7i95.0.stepgen.05.steplen' not found"], "Die Firmware"),
        (["hm2_eth: ERROR: can't connect: Network is unreachable"], "keine Verbindung in das Netz"),
        # Ohne den Namen der Karte bleibt es beim Wortlaut von LinuxCNC.
        (["HAL: ERROR: function 'hm2_7i95.0.read' not found"], None),
        (["hm2_eth: discovered 7I95"], None),
        (["./xoriancnc.hal:12: Pin 'nonsense' does not exist"], None),
        # Ein Fehler in den eigenen Zeilen hat mit Spannung und Firmware nichts zu tun.
        (
            ["./custom.hal:3: Pin 'hm2_7i76e.0.7i76.0.0.output-16' does not exist"],
            "Zeile 3 in /etc",
        ),
        (
            ["./custom.hal:7: parameter or pin 'hm2_7i95.0.stepgen.00.x' not found"],
            "Zeile 7 in /etc",
        ),
        (["./custom.hal:1: Warning: File contains DOS-style line endings."], None),
        ([], None),
    ],
)
def test_what_is_behind_a_failed_start(output: list[str], reason: str | None) -> None:
    said = why_no_start(["Starting LinuxCNC...", *output, "Shutting down"])
    assert (said is None) if reason is None else (said is not None and reason in said)
