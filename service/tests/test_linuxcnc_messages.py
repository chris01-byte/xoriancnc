"""Übersetzte Meldungen von LinuxCNC."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from core.linuxcnc_messages import KNOWN_MESSAGES, in_german, with_original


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
        ("Bad character 'Q' used", "Unzulässiges Zeichen „Q“."),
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


def test_a_text_of_one_piece_carries_the_original_wording() -> None:
    assert with_original("Unknown g code used") == (
        "Diesen G-Befehl gibt es nicht. (LinuxCNC: Unknown g code used)"
    )


@pytest.mark.parametrize("wording", KNOWN_MESSAGES)
def test_every_sentence_is_complete(wording: str) -> None:
    values = {"%d": "1", "%ld": "1000000", "%c": "X", "%s": "Linear", "%.5f": "4.50000"}
    text = re.sub(r"%(\.5f|ld|[dcs])", lambda found: values[found[0]], wording)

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
